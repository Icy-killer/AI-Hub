"""工作台 · 通用网站扫码登录（多站点）。

★ 为什么需要（2026-12-04）：
  用户要求「在设置里面把微博、百度、小红书、知乎、抖音等类似的网站都选择一下账号登录，
  点击后就提示扫码，扫码完毕就能保存 cookie 后续自动登录，提供给全量的服务去用」。
  → 之前只有小红书一个站点有扫码（``hub/modules/travel/xhs_login.py``），
    而且 cookie 存在 ``hub_settings`` 表里，和模型 API 密钥**不在一处**。
  → 本模块做**通用版**：任何站点都能扫码，cookie 统一存 ``data/.env``。

★ 实现要点：
  1. **headless + 直接读二维码图片的 data URL**（沿用小红书实测可行的做法）
     → 不需要真实窗口，不影响服务器部署
  2. **二维码补白边**（QR 规范要求四周留白，扫码器才认）
  3. **扫描页面上的登录成功标志**（URL 跳转 / DOM 变化 / cookie 出现），
     而不是死等固定秒数
  4. ★ **绝不把 cookie 写进日志或错误消息**
"""
from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from typing import Any

from hub import credentials as CRED

try:
    from hub import qr_codec as _QC
except Exception:  # noqa: BLE001
    _QC = None

_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
       "AppleWebKit/537.36 (KHTML, like Gecko) "
       "Chrome/124.0.0.0 Safari/537.36")

_LOCK = asyncio.Lock()
_SESSIONS: dict[str, dict[str, Any]] = {}

#: 各站点的「登录成功」判定
_SUCCESS_RULES: dict[str, dict[str, Any]] = {
    "xhs": {
        "cookie_keys": ["web_session", "webId"],
        "url_ok": r"xiaohongshu\.com/(?!login)",
        "dom_ok": ["#user-info", ".user-info", ".channel", "[class*=user-avatar]"],
    },
    "weibo": {
        "cookie_keys": ["SUB", "SUBP", "SSOLoginState"],
        "url_ok": r"weibo\.com/(?!login)",
        "dom_ok": [".usercard", "#nav_user", ".avatar"],
    },
    "baidu": {
        "cookie_keys": ["BAIDUID", "BDUSS"],
        "url_ok": r"baidu\.com/(?!passport)",
        "dom_ok": [".vUser", "#u1", ".userinfo"],
    },
    "zhihu": {
        "cookie_keys": ["z_c0", "__zse_ck"],
        "url_ok": r"zhihu\.com/(?!signin)",
        "dom_ok": [".AppHeader-profile", ".Avatar", ".UserAvatar"],
    },
    "douyin": {
        "cookie_keys": ["sessionid", "sessionid_ss", "ttwid"],
        "url_ok": r"douyin\.com/(?!login)",
        "dom_ok": [".user-info", "[data-e2e=user-info]"],
    },
    "bilibili": {
        "cookie_keys": ["SESSDATA", "bili_jct", "DedeUserID"],
        "url_ok": r"bilibili\.com/(?!passport)",
        "dom_ok": [".header-avatar-wrap", ".face", "#nav_userinfo"],
    },
    "wechat": {
        "cookie_keys": ["sessionid", "uin"],
        "url_ok": r"mp\.weixin\.qq\.com/cgi-bin/home",
        "dom_ok": [".weui-desktop-account__nickname", ".account_info"],
    },
    "taobao": {
        "cookie_keys": ["cookie2", "_tb_token_", "tracknick"],
        "url_ok": r"taobao\.com/(?!login)",
        "dom_ok": [".account", "#accountInfo"],
    },
    "jd": {
        "cookie_keys": ["pt_key", "pt_pin"],
        "url_ok": r"jd\.com/(?!passport)",
        "dom_ok": [".nickname", "#logininfo"],
    },
    "qidian": {
        "cookie_keys": ["qduid", "QDGS", "newstatisticUUID"],
        "url_ok": r"qidian\.com/(?!passport)",
        "dom_ok": [".user-info", ".setNick"],
    },
    "meituan": {
        "cookie_keys": ["token", "mtUserId", "lxu"],
        "url_ok": r"meituan\.com/(?!login)",
        "dom_ok": [".user-name", ".mt-user"],
    },
}


def _chrome_path() -> str | None:
    import os
    for p in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              "/Applications/Chromium.app/Contents/MacOS/Chromium",
              "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"):
        if os.path.isfile(p):
            return p
    return None


def _pad_qr_white(data_url: str, quiet_px: int = 16) -> str:
    """给二维码补白边（QR 规范要求四周留白）。"""
    import base64
    import io

    try:
        from PIL import Image
    except ImportError:
        return data_url
    m = re.match(r"data:image/(png|jpeg|jpg);base64,(.*)", data_url or "")
    if not m:
        return data_url
    try:
        raw = base64.b64decode(m.group(2))
        im = Image.open(io.BytesIO(raw)).convert("RGB")
        w, h = im.size
        canvas = Image.new("RGB", (w + quiet_px * 2, h + quiet_px * 2), "white")
        canvas.paste(im, (quiet_px, quiet_px))
        buf = io.BytesIO()
        canvas.save(buf, format="PNG")
        return ("data:image/png;base64,"
                + base64.b64encode(buf.getvalue()).decode("ascii"))
    except Exception:  # noqa: BLE001
        return data_url


async def _close_session(sess: dict[str, Any]) -> None:
    for key in ("context", "browser", "playwright"):
        obj = sess.get(key)
        if obj is None:
            continue
        try:
            if key == "playwright":
                await obj.stop()
            elif key == "browser":
                await obj.close()
            else:
                await obj.close()
        except Exception:  # noqa: BLE001
            pass
        sess[key] = None


async def _cleanup_expired(ttl: float = 600) -> None:
    now = time.time()
    dead = [k for k, v in _SESSIONS.items()
            if now - v.get("started", 0) > ttl]
    for k in dead:
        await _close_session(_SESSIONS.pop(k, {}) or {})


def _is_valid_qr(data_url: str) -> bool:
    """判断这张图**是不是二维码**（★ 防止抓到 banner/logo）。

    ★ 实测踩过的坑：小红书登录页上除了二维码，还有横幅图和 logo，
      它们的 ``src`` 也是 ``data:image/...`` → 兜底选择器会抓到它们
      （实测抓到过 237×128 的横幅）。
      → 用三个条件判定：
        1. **接近正方形**（宽高比 0.85~1.15）
        2. **暗像素占比**在 15%~60%（二维码黑白分明）
        3. **三个 finder pattern**（左上/右上/左下的黑框）都在
    """
    import base64
    import io

    try:
        from PIL import Image
    except ImportError:
        return True          # 没 PIL 就跳过校验（宁可放过）
    m = re.match(r"data:image/(png|jpeg|jpg);base64,(.*)", data_url or "")
    if not m:
        return False
    try:
        raw = base64.b64decode(m.group(2))
        im = Image.open(io.BytesIO(raw)).convert("L")
    except Exception:  # noqa: BLE001
        return False
    w, h = im.size
    if w < 80 or h < 80:
        return False
    if not (0.85 <= w / max(1, h) <= 1.15):
        return False
    data = list(im.getdata())
    dark = sum(1 for v in data if v < 80) / max(1, len(data))
    if not (0.12 <= dark <= 0.62):
        return False
    px = im.load()

    def finder(x0: int, y0: int) -> bool:
        if x0 + 7 > w or y0 + 7 > h:
            return False
        if px[x0 + 3, y0 + 3] > 100:
            return False
        return all(px[x0 + i, y0] <= 100 and px[x0, y0 + i] <= 100
                   for i in range(7))

    # ★ 补白边后 QR 内容有偏移 → 扫一段范围
    for off in range(0, min(30, w // 4)):
        if (finder(off, off) and finder(w - 7 - off, off)
                and finder(off, h - 7 - off)):
            return True
    return False


# ★★ 2026-12-07 重写二维码发现器
# ★ 为什么重写（★ 实测 12 个站，只有小红书能出码）：
#   微博   → goto 期间 context 被销毁（★ 需要更宽松的等待 + 重试 goto）
#   知乎   → 二维码在**无 class 的 canvas** 里（★ 原选择器只认 .qrcode canvas）
#   抖音   → 同上（★ 另有 178x178 的 data URL 图）
#   起点   → 二维码在 **iframe**（微信 qrconnect）里（★ 原逻辑完全不处理 iframe）
#   美团   → 要先点「扫码登录」才出现（★ 原逻辑不点）
#   淘宝/京东 → goto 45s 超时（★ 需要降级等待 + 更长超时）
# ⇒ 下面是**通用发现器**：★ 全扫 canvas（不看 class）+ 递归 iframe + 网络 URL 转 data URL。
_QR_JS = r"""() => {
  const out = [];
  const seen = new Set();
  function push(kind, data, w, h) {
    if (!data || typeof data !== 'string') return;
    if (data.length < 200) return;
    const key = kind + '|' + data.slice(0, 80) + '|' + data.length;
    if (seen.has(key)) return;
    seen.add(key);
    out.push({kind, data, w: w|0, h: h|0});
  }
  // ---- ① 所有 canvas（★ 不看 class）----
  document.querySelectorAll('canvas').forEach(c => {
    const w = c.width, h = c.height;
    if (w < 60 || h < 60) return;
    try { const d = c.toDataURL('image/png'); push('canvas', d, w, h); } catch (e) {}
  });
  // ---- ② 所有 img（★ data URL 直接收；网络 URL 交给后端抓）----
  document.querySelectorAll('img').forEach(el => {
    const s = el.src || '';
    const w = el.naturalWidth || el.width || 0;
    const h = el.naturalHeight || el.height || 0;
    if (w < 60 || h < 60) return;
    if (s.startsWith('data:image')) push('img', s, w, h);
    else if (/qr|qrcode|scan|erweima|ewm|login/i.test(s + ' ' + el.className + ' ' + el.id)) {
      push('img-url', s, w, h);
    }
  });
  // ---- ③ SVG 里的二维码（★ 很多站用 <svg> 画）----
  document.querySelectorAll('svg').forEach(sv => {
    const r = sv.getBoundingClientRect();
    if (r.width < 80 || r.height < 80) return;
    try {
      const xml = new XMLSerializer().serializeToString(sv);
      const d = 'data:image/svg+xml;base64,' + btoa(unescape(encodeURIComponent(xml)));
      push('svg', d, Math.round(r.width), Math.round(r.height));
    } catch (e) {}
  });
  return out;
}"""


# ★★ 2026-12-07：★ 二维码发现器改为「**CDP 截图 + zxing 解码**」
# ★ 起因（★ 实测）：★ 知乎的二维码 canvas 被**跨域污染**，
#   DOM 层面（toDataURL/getImageData）**永远拿不到**；
#   且它的码是**浅灰低对比**（★ 极值 111~255），★ zxing 直接解会失败。
# ⇒ 走浏览器**合成器**截图（★ 不受污染影响）+ **autocontrast/阈值**多路解码。
_QR_BOX_JS_TMPL = r"""() => {
  const EXTRA = __EXTRA__;
  const out = [];
  const seen = new Set();
  function add(el, why) {
    const r = el.getBoundingClientRect();
    if (!r || r.width < 55 || r.height < 55) return;
    if (r.width > 600 || r.height > 600) return;
    const ratio = r.width / Math.max(1, r.height);
    if (ratio < 0.78 || ratio > 1.28) return;
    const key = Math.round(r.x) + '_' + Math.round(r.y) + '_' + Math.round(r.width);
    if (seen.has(key)) return;
    seen.add(key);
    out.push({x: r.x + r.width/2, y: r.y + r.height/2,
              w: r.width, h: r.height, why,
              tag: el.tagName, cls: String(el.className||'').slice(0,60)});
  }
  // ★ 站点专属容器（★ 优先）
  for (const sel of EXTRA) {
    try { document.querySelectorAll(sel).forEach(el => add(el, 'extra')); } catch (e) {}
  }
  // ★ 优先：名字像二维码的元素
  document.querySelectorAll(
    '[class*=qr i],[class*=Qr i],[class*=QR i],[class*=scan i],[class*=Scan i],' +
    '[class*=erweima i],[class*=ewm i],[class*=code i],[class*=barcode i],canvas'
  ).forEach(el => add(el, 'named'));
  // ★ 其次：正方形的图片
  document.querySelectorAll('img').forEach(el => add(el, 'img'));
  // ★ 再次：正方形的容器（★ 二维码是背景图或子元素）
  document.querySelectorAll('div,span,a').forEach(el => {
    const r = el.getBoundingClientRect();
    if (!r || r.width < 90 || r.height < 90) return;
    if (r.width > 320 || r.height > 320) return;
    const ratio = r.width / Math.max(1, r.height);
    if (ratio < 0.85 || ratio > 1.18) return;
    const st = getComputedStyle(el);
    if (st.backgroundImage && st.backgroundImage.indexOf('url') >= 0) add(el, 'bg');
  });
  return out;
}"""


# ★★ 2026-12-07：★ 微博的官方扫码方案
# ★ 为什么不能用 DOM 抓：★ 新版微博登录页（weibo.com/newlogin）的登录框
#   **整块是图片渲染**（★ 页面上「扫码登录/登录」文本节点数 = 0），
#   DOM 层面根本找不到二维码。
# ⇒ ★ 走微博官方 SSO 脚本 ``i.sso.sina.com.cn/js/qrcode_login_v2.js``：
#   1. ★ 在页面里加载该脚本（★ 暴露 ``window.SINA_QRCODE_LOGIN``）
#   2. ★ ``set({entry:'miniblog'})`` → ``getQRcode(cb)`` → cb 里拿到
#      ``data.image``（★ 官方二维码图片 URL）和 ``data.qrid``
#   3. ★ 把图片插进页面 → **元素截图**（★ 走合成器，★ 不受污染影响）
#   4. ★ zxing + autocontrast 解码验证（★ 微博码带 logo 遮挡 + 低对比）
_WEIBO_QR_JS = r"""async () => {
  if (!window.SINA_QRCODE_LOGIN) {
    await new Promise((ok, no) => {
      const s = document.createElement('script');
      s.src = 'https://i.sso.sina.com.cn/js/qrcode_login_v2.js';
      s.onload = ok; s.onerror = no;
      document.head.appendChild(s);
    });
  }
  const M = window.SINA_QRCODE_LOGIN;
  if (!M) return {err: 'no SINA_QRCODE_LOGIN'};
  M.set({entry: 'miniblog', returntype: 'json', alt: 'json',
         onLogin: function(){}, onFailure: function(){}});
  const out = {};
  await new Promise((resolve) => {
    const t = setTimeout(resolve, 25000);
    M.getQRcode(function (img) {
      clearTimeout(t);
      out.imgUrl = img && img.data && img.data.image;
      out.qrid   = img && img.data && img.data.qrid;
      resolve();
    });
  });
  if (!out.imgUrl) return {err: 'no image url'};
  const im = new Image();
  im.src = out.imgUrl;
  im.id = 'dsh_wb_qr';
  im.style.cssText = 'position:fixed;left:10px;top:10px;width:400px;height:400px;'
                   + 'z-index:2147483647;background:#fff';
  document.body.appendChild(im);
  await new Promise((r2) => { im.onload = r2; im.onerror = r2; setTimeout(r2, 9000); });
  out.loaded = !!(im.complete && im.naturalWidth > 0);
  out.natural = im.naturalWidth + 'x' + im.naturalHeight;
  return out;
}"""


async def _weibo_official_qr(page: Any) -> str:
    """★ 走微博官方 SSO 脚本拿二维码（★ 2026-12-07 新增）。"""
    if _QC is None or not _QC.available():
        return ""
    try:
        info = await page.evaluate(_WEIBO_QR_JS)
    except Exception:  # noqa: BLE001
        return ""
    if not info or not info.get("imgUrl"):
        return ""
    try:
        el = page.locator("#dsh_wb_qr").first
        if not await el.count():
            return ""
        raw = await el.screenshot(type="png")
    except Exception:  # noqa: BLE001
        return ""
    if not raw:
        return ""
    import base64 as _b64
    return "data:image/png;base64," + _b64.b64encode(raw).decode()


# ★★ 2026-12-07：★ 「官方 API 直出二维码」的站点
# ★ 起因：★ 起点中文网的登录框在 **0×0 的 iframe** 里（★ 微信 qrconnect），
#   DOM 层面完全抓不到；但它自己有个公开接口直接返回 base64 PNG：
#   ``https://ptlogin.yuewen.com/login/qrcode`` → ``{"code":0,"data":{"image":"data:image/png;base64,..."}}``
# ⇒ ★ 这类站点**根本不需要浏览器**，★ 直接 HTTP 调 + 校验解码即可。
_OFFICIAL_QR_APIS: dict[str, dict[str, Any]] = {
    "qidian": {
        "image": "https://ptlogin.yuewen.com/login/qrcode",
        "params": {"callback": "cb", "appId": "10", "areaId": "1", "source": "",
                   "returnurl": "https://passport.qidian.com/"},
        "referer": "https://passport.qidian.com/",
    },
}


async def _official_api_qr(site: str) -> str:
    """★ 走站点官方接口拿二维码（★ 2026-12-07 新增）。"""
    cfg = _OFFICIAL_QR_APIS.get(site)
    if not cfg:
        return ""
    import urllib.parse
    import urllib.request

    url = cfg["image"] + "?" + urllib.parse.urlencode(cfg["params"])
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": _UA, "Referer": cfg.get("referer", "")})
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read()
        data = json.loads(raw.decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001
        return ""
    img = (data.get("data") or {}).get("image") or ""
    if not img.startswith("data:image"):
        return ""
    # ★ ★ 校验能解码（★ 避免把坏图发给用户）
    if _QC is not None and _QC.available() and not _QC.decode_dataurl(img):
        return ""
    return img


async def _find_qr(page: Any, timeout_ms: int = 30000,
                   extra_selectors: list[str] | None = None) -> str:
    """★ 在页面上找二维码（★ CDP 截图 + zxing 解码）。"""
    if _QC is None or not _QC.available():
        return ""
    deadline = time.time() + timeout_ms / 1000
    cdp = None
    try:
        cdp = await page.context.new_cdp_session(page)
    except Exception:  # noqa: BLE001
        cdp = None

    tried: set[str] = set()
    while time.time() < deadline:
        try:
            js = _QR_BOX_JS_TMPL.replace(
                "__EXTRA__", json.dumps(extra_selectors or [], ensure_ascii=False))
            boxes = await page.evaluate(js)
        except Exception:  # noqa: BLE001
            boxes = []
        for bx in (boxes or [])[:60]:
            key = f"{bx['x']:.0f},{bx['y']:.0f},{bx['w']:.0f}"
            if key in tried:
                continue
            tried.add(key)
            raw = b""
            if cdp is not None:
                raw = await _QC.capture_element(cdp, {
                    "x": bx["x"] - bx["w"] / 2, "y": bx["y"] - bx["h"] / 2,
                    "width": bx["w"], "height": bx["h"],
                })
            if not raw:
                continue
            text = _QC.decode_bytes(raw)
            if text:
                import base64 as _b64
                return "data:image/png;base64," + _b64.b64encode(raw).decode()

        # ★★ 2026-12-07：★ **网络图片 URL** 也要试
        #   ★ 微博的二维码就是 <img src="https://wx3.sinaimg.cn/...jpg">（★ 133x133）
        #   ★ DOM 截图会被缩放/圆角/遮罩影响，★ 直接抓原图解更稳。
        try:
            srcs = await page.evaluate(
                """() => Array.from(document.querySelectorAll('img')).map(i => i.currentSrc || i.src)
                    .filter(s => s && /^https?:/.test(s) && /sinaimg|sina\\.com|qr|code/i.test(s))""")
        except Exception:  # noqa: BLE001
            srcs = []
        for u in (srcs or [])[:12]:
            if u in tried:
                continue
            tried.add(u)
            raw = await _fetch_image_bytes(u)
            if not raw:
                continue
            if _QC.decode_bytes(raw):
                import base64 as _b64
                return "data:image/png;base64," + _b64.b64encode(raw).decode()
        # ★ 没找到 → 试着点「扫码登录」把二维码唤出来
        await _click_login_if_needed(page)
        await asyncio.sleep(0.7)
    if cdp is not None:
        try:
            await cdp.detach()
        except Exception:  # noqa: BLE001
            pass
    return ""


async def _fetch_image_bytes(url: str) -> bytes:
    """★ 抓网络图片的原始字节（★ 带 UA + Referer，★ 有些站要防盗链）。"""
    import urllib.request

    for referer in ("", "https://weibo.com/", "https://passport.qidian.com/"):
        try:
            hdrs = {"User-Agent": _UA}
            if referer:
                hdrs["Referer"] = referer
            req = urllib.request.Request(url, headers=hdrs)
            with urllib.request.urlopen(req, timeout=15) as r:
                raw = r.read(8 * 1024 * 1024)
            ct = (r.headers.get("Content-Type") or "").lower()
            if ct and not ct.startswith("image/"):
                continue
            # ★ 魔数判断（★ 别用字节字面量）
            if raw[:4] == b"\x89PNG" or raw[:3] == b"\xff\xd8\xff" or raw[:6] == b"GIF89a":
                return raw
                return raw
        except Exception:  # noqa: BLE001
            continue
    return b""


async def _find_qr_in_frames(page: Any, timeout_ms: int = 12000,
                          extra_selectors: list[str] | None = None) -> str:
    """★ 递归进所有 iframe 找二维码（★ 起点在微信 qrconnect iframe 里）。

    ★ 注意：★ CDP 的 clip 坐标是**相对于整个页面**的，★ 所以 iframe 里的
      元素要先加上 iframe 自身的 offset，★ 再截。
    """
    deadline = time.time() + timeout_ms / 1000
    cdp = None
    try:
        cdp = await page.context.new_cdp_session(page)
    except Exception:  # noqa: BLE001
        cdp = None
    while time.time() < deadline:
        try:
            frames = page.frames
        except Exception:  # noqa: BLE001
            frames = []
        for fr in frames:
            if fr == page.main_frame:
                continue
            try:
                off = await fr.evaluate("""() => {
                  try {
                    const r = document.documentElement.getBoundingClientRect();
                    return {x: r.x, y: r.y};
                  } catch (e) { return {x:0, y:0}; }
                }""")
                js = _QR_BOX_JS_TMPL.replace(
                    "__EXTRA__", json.dumps(extra_selectors or [], ensure_ascii=False))
                boxes = await fr.evaluate(js)
            except Exception:  # noqa: BLE001
                continue
            for bx in (boxes or [])[:30]:
                raw = b""
                if cdp is not None:
                    raw = await _QC.capture_element(cdp, {
                        "x": bx["x"] + off["x"] - bx["w"] / 2,
                        "y": bx["y"] + off["y"] - bx["h"] / 2,
                        "width": bx["w"], "height": bx["h"],
                    })
                if not raw:
                    continue
                text = _QC.decode_bytes(raw)
                if text:
                    import base64 as _b64
                    return "data:image/png;base64," + _b64.b64encode(raw).decode()
        await asyncio.sleep(0.8)
    if cdp is not None:
        try:
            await cdp.detach()
        except Exception:  # noqa: BLE001
            pass
    return ""


async def _click_login_if_needed(page: Any, texts: list[str] | None = None) -> None:
    """★ 登录弹窗没自动弹时，★ 点一下「登录 / 扫码登录」。

    ★ 2026-12-07：★ 之前用 ``text=登录`` 会命中**祖先容器**（★ 抖音顶栏那个
      「投稿登录」大容器，★ 点了等于没点）→ ★ 现在改成：
      1. ★ 优先精确文本匹配（``text="扫码登录"`` 走 exact）
      2. ★ 过滤掉**含多个子节点的大容器**（★ 只点叶子节点）
      3. ★ 排除「退出/注销/已登录」这类词
    """
    cands = list(texts or []) + ["扫码登录", "登录", "立即登录"]
    # ★ 排除词（★ 避免点到「退出登录」）
    bad = ("退出", "注销", "已登录", "个人中心", "我的")
    for txt in cands:
        for exact in (True, False):
            try:
                sel = f'text="{txt}"' if exact else f'text={txt}'
                loc = page.locator(sel)
                cnt = await loc.count()
                if cnt == 0:
                    continue
                for i in range(min(cnt, 6)):
                    el = loc.nth(i)
                    try:
                        if not await el.is_visible():
                            continue
                        inner = (await el.inner_text() or "").strip()
                        # ★ 叶子节点判定（★ 文本要和目标几乎一样）
                        if len(inner) > len(txt) + 4:
                            continue
                        if any(b in inner for b in bad):
                            continue
                        await el.click(timeout=2500)
                        await asyncio.sleep(0.8)
                        return
                    except Exception:  # noqa: BLE001
                        continue
            except Exception:  # noqa: BLE001
                continue


def _cookies_to_header(cookies: list[dict[str, Any]]) -> str:
    return "; ".join(f"{c.get('name')}={c.get('value')}"
                     for c in cookies or [] if c.get("name"))


def _success(site: str, url: str, cookies: list[dict[str, Any]],
             dom_ok: bool) -> tuple[bool, str]:
    """判断是否登录成功。返回 (是否成功, 命中的 cookie 名)。"""
    rules = _SUCCESS_RULES.get(site.lower(), {})
    names = {c.get("name") for c in cookies or []}
    for key in rules.get("cookie_keys", []):
        if key in names:
            val = next((c.get("value") for c in cookies if c.get("name") == key), "")
            if val and val not in ("", "null", "undefined", "-1"):
                return True, key
    pat = rules.get("url_ok")
    if pat and re.search(pat, url or ""):
        return True, "url"
    if dom_ok:
        return True, "dom"
    return False, ""


#: 各站点的「登录态探测」配置
#: ★ 判据优先级（实测踩过的坑）：
#:   小红书在**游客态**也会下发 ``web_session`` cookie，
#:   只看「cookie 里有没有这个键」会**误判成已登录**。
#:   实测游客态的 ``__INITIAL_STATE__.user`` 是
#:   ``{"loggedIn": false, "userInfo": {"guest": true, ...}}``。
#:   → 所以判据必须是「**loggedIn 为 true 且 guest 为 false**」。
_VERIFY_API: dict[str, dict[str, Any]] = {
    "xhs": {
        "url": "https://www.xiaohongshu.com/explore",
        "mode": "initial_state",
        "logged_marker": '"loggedIn":true',
        "guest_marker": '"guest":true',
    },
    "weibo": {
        "url": "https://weibo.com/ajax/statuses/mymblog?uid=0&page=1&feature=0",
        "mode": "json",
        "logged_keys": ["screen_name", "user"],
        "guest_means": ["请先登录", "未登录", "login"],
    },
    "zhihu": {
        "url": "https://www.zhihu.com/api/v4/me",
        "mode": "json",
        "logged_keys": ["id", "name"],
        "guest_means": ["未登录", "用户不存在"],
    },
    "bilibili": {
        "url": "https://api.bilibili.com/x/web-interface/nav",
        "mode": "json",
        "logged_keys": ["uname", "mid"],
        "guest_means": ["未登录"],
    },
    "douyin": {
        "url": "https://www.douyin.com/aweme/v1/web/user/profile/self/",
        "mode": "json",
        "logged_keys": ["user", "nickname"],
        "guest_means": ["未登录"],
    },
}


async def _verify_cookie(site: str, header: str) -> dict[str, Any]:
    """拿 cookie 去站点探测，确认**真的登录了**（而不是游客态）。

    ★ 返回 ``{"ok": bool, "message": str}``。
    ★ 探测失败（网络问题）时**不阻断** —— 只在明确判定「未登录」时才拒绝。
    """
    rule = _VERIFY_API.get(site.lower())
    if not rule:
        return {"ok": True, "message": ""}
    import urllib.error
    import urllib.request

    req = urllib.request.Request(
        rule["url"], headers={"Cookie": header, "User-Agent": _UA,
                              "Referer": rule["url"]})
    try:
        with urllib.request.urlopen(req, timeout=12) as r:
            body = r.read(200_000).decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return {"ok": False, "message": f"这个登录态无效（HTTP {e.code}）"}
        return {"ok": True, "message": ""}   # 探测不了就不阻断
    except Exception:  # noqa: BLE001
        return {"ok": True, "message": ""}

    mode = rule.get("mode", "json")
    if mode == "initial_state":
        # ★ 页面内嵌的初始状态里有明确的 loggedIn / guest
        lm = rule.get("logged_marker")
        gm = rule.get("guest_marker")
        if gm and gm in body:
            return {"ok": False,
                    "message": "还没真正登录（站点返回的是游客态）"
                                "—— 请在手机端扫码并确认授权"}
        if lm and lm in body:
            return {"ok": True, "message": ""}
        return {"ok": False,
                "message": "无法确认登录状态（页面结构可能变了），"
                            "可改用「手动粘贴 Cookie」"}

    # 明确判定「未登录」
    for marker in rule.get("guest_means", []):
        if marker and marker in body:
            return {"ok": False,
                    "message": f"还没真正登录（站点返回「{marker}」）—— 请在手机端确认授权"}
    # 命中登录字段 → 登录成功
    for key in rule.get("logged_keys", []):
        if f'"{key}"' in body:
            return {"ok": True, "message": ""}
    return {"ok": True, "message": ""}


async def start_login(site: str) -> dict[str, Any]:
    """启动一次扫码登录。

    返回 ``{"ok": True, "qr": "data:image/png;base64,...", "session_id": "..."}``。
    """
    site = (site or "").strip().lower()
    meta = CRED.SITES.get(site)
    if not meta:
        raise ValueError(f"不支持的网站：{site}")

    exe = _chrome_path()
    if not exe:
        raise RuntimeError("找不到 Chrome（装 Chrome 后即可扫码登录）")

    await _cleanup_expired()

    sid = uuid.uuid4().hex[:16]
    sess: dict[str, Any] = {"sid": sid, "site": site, "started": time.time()}

    from playwright.async_api import async_playwright

    pw = await async_playwright().start()
    sess["playwright"] = pw
    try:
        browser = await pw.chromium.launch(
            executable_path=exe,
            # ★ headless=True：这些站点登录都有滑块/风控，
            #   有头模式在服务器上没法用；无头 + 直接读二维码 data URL 实测可行。
            headless=True,
            args=["--disable-blink-features=AutomationControlled",
                  "--no-sandbox", "--disable-dev-shm-usage"],
        )
        sess["browser"] = browser
        ctx = await browser.new_context(
            user_agent=_UA,
            viewport={"width": 1440, "height": 900},
            locale="zh-CN",
        )
        sess["context"] = ctx
        page = await ctx.new_page()
        sess["page"] = page

        # ★ 2026-12-07：★ goto 更宽松（★ 淘宝/京东实测 45s 超时，★ 微博会中途
        #   销毁 execution context）→ ★ 先用 domcontentloaded + 60s，★ 失败再退到
        #   commit（★ 不等子资源），★ 最后再退到「只等主文档」。
        # ★ 2026-12-07：★ 站点专属策略（★ login_extra）
        extra = meta.get("login_extra") or {}
        url = extra.get("url") or meta["login_url"]
        qr_selectors = list(extra.get("qr_selectors") or [])
        nav_ok = False
        for wait, tmo in (("domcontentloaded", 60000), ("commit", 45000),
                          ("commit", 30000)):
            try:
                await page.goto(url, wait_until=wait, timeout=tmo)
                nav_ok = True
                break
            except Exception as exc:  # noqa: BLE001
                last_nav_err = exc
        if not nav_ok:
            # ★ 连主文档都打不开 → ★ 如实报错（★ 不假装成功）
            try:
                await page.goto(url, wait_until="commit", timeout=30000)
                nav_ok = True
            except Exception as exc:  # noqa: BLE001
                raise RuntimeError(
                    f"打不开{meta.get('name')}登录页：{type(exc).__name__}: {exc}")
        # ★ 等页面自己把二维码画出来（★ 很多站是 JS 异步渲染）
        try:
            await page.wait_for_timeout(2500)
        except Exception:  # noqa: BLE001
            pass

        # ★ 站点专属：★ 先点该点的 tab（★ 很多站的二维码是点开才渲染）
        # ★ 站点专属：★ 先按 CSS 选择器点（★ 有些站的按钮没有稳定文本）
        for sel in (extra.get("click_selectors") or []):
            try:
                el = page.locator(sel).first
                if await el.count() and await el.is_visible():
                    await el.click(timeout=3000)
                    await asyncio.sleep(float(extra.get("wait") or 3000) / 1000)
            except Exception:  # noqa: BLE001
                continue

        for txt in (extra.get("clicks") or []):
            try:
                el = page.locator(f'text="{txt}"').first
                if await el.count() and await el.is_visible():
                    inner = (await el.inner_text() or "").strip()
                    if len(inner) <= len(txt) + 4:
                        await el.click(timeout=3000)
                        await asyncio.sleep(float(extra.get("wait") or 3000) / 1000)
                        continue
            except Exception:  # noqa: BLE001
                pass
            # ★ 退回到通用点击器
            await _click_login_if_needed(page, [txt])
            await asyncio.sleep(float(extra.get("wait") or 3000) / 1000)

        # ★ 站点专属的「官方 API 方案」（★ 微博 / 起点）
        qr = ""
        if extra.get("method") == "weibo_sso":
            qr = await _weibo_official_qr(page)
        elif extra.get("method") == "official_api":
            qr = await _official_api_qr(site)

        if not qr:
            # ★ 2026-12-07：★ 抖音这类站的登录弹窗**渲染很慢**（★ 实测时好时坏）
            #   → ★ 改成**多轮**：★ 每轮都重新点一次「登录」再找，★ 最多 N 轮。
            rounds = int(extra.get("rounds") or 3)
            for ri in range(rounds):
                if ri > 0:
                    # ★ 重新点一次（★ 弹窗可能开了一半）
                    try:
                        el = page.locator('text="登录"').first
                        if await el.count() and await el.is_visible():
                            inner = (await el.inner_text() or "").strip()
                            if len(inner) <= 4:
                                await el.click(timeout=2500)
                    except Exception:  # noqa: BLE001
                        pass
                    await asyncio.sleep(2.5)
                qr = await _find_qr(page, timeout_ms=18000,
                                    extra_selectors=qr_selectors)
                if qr:
                    break
                await _click_login_if_needed(page)
                qr = await _find_qr(page, timeout_ms=18000,
                                    extra_selectors=qr_selectors)
                if qr:
                    break

        if not qr and (extra.get("frames") or True):
            # ★★★ 2026-12-07：★ **递归进 iframe** 找二维码
            #   ★ 起点中文网的二维码在 **微信 qrconnect iframe** 里，
            #   ★ 原逻辑只看主文档 → ★ 永远找不到。
            qr = await _find_qr_in_frames(page, timeout_ms=15000,
                                         extra_selectors=qr_selectors)
        if not qr:
            raise RuntimeError(
                f"没找到{meta.get('name')}的登录二维码"
                f"（页面结构变了，或触发了风控/需要验证码）")
        sess["qr"] = _pad_qr_white(qr)
    except Exception as exc:  # noqa: BLE001
        await _close_session(sess)
        # ★ 只回错误类型和消息，绝不回传任何 cookie
        raise RuntimeError(f"启动{meta.get('name')}登录失败："
                           f"{type(exc).__name__}: {exc}") from None

    async with _LOCK:
        _SESSIONS[sid] = sess
    return {"ok": True, "qr": sess["qr"], "session_id": sid,
            "site": site, "site_name": meta.get("name")}


async def check_status(session_id: str) -> dict[str, Any]:
    """查扫码进度；扫成功就**保存 cookie** 并返回。"""
    sess = _SESSIONS.get(session_id)
    if not sess:
        return {"ok": False, "status": "expired",
                "message": "登录会话已过期，请重新点一次扫码"}

    site = sess["site"]
    page = sess.get("page")
    if page is None:
        return {"ok": False, "status": "expired", "message": "浏览器已关闭"}

    try:
        cookies = await page.context.cookies()
    except Exception:  # noqa: BLE001
        cookies = []

    url = ""
    try:
        url = page.url
    except Exception:  # noqa: BLE001
        pass

    dom_ok = False
    try:
        rules = _SUCCESS_RULES.get(site, {})
        for sel in rules.get("dom_ok", []):
            if await page.locator(sel).count() > 0:
                dom_ok = True
                break
    except Exception:  # noqa: BLE001
        pass

    ok, hit = _success(site, url, cookies, dom_ok)
    if not ok:
        # 还没扫完
        waited = int(time.time() - sess.get("started", time.time()))
        return {"ok": False, "status": "waiting",
                "message": f"等待扫码…（已 {waited} 秒）"}

    header = _cookies_to_header(cookies)
    if not header:
        return {"ok": False, "status": "waiting",
                "message": "还没拿到登录态，请完成扫码并确认授权"}

    # ★★ 保存前**验证登录态是否真的有效**。
    #   实测踩过的坑：小红书在**游客态**也会下发 ``web_session``，
    #   只看「cookie 里有没有这个键」会**误判成已登录** → 把游客 cookie 存进去，
    #   后面检索照样没数据，用户还以为登录成功了。
    #   → 拿这个 cookie 去站点探测登录接口，必须返回「已登录」才算数。
    verified = await _verify_cookie(site, header)
    if not verified.get("ok"):
        return {"ok": False, "status": "waiting",
                "message": verified.get("message")
                or "扫码还没完成，或这个登录态是游客态（没有账号权限）"}

    # ★ 保存到统一的凭据存储（data/.env，与模型 API 同一处）
    try:
        CRED.set_credential("cookie", site, header)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "status": "failed",
                "message": f"保存登录态失败：{exc}"}

    await _close_session(sess)
    _SESSIONS.pop(session_id, None)
    return {"ok": True, "status": "done",
            "site": site, "site_name": CRED.SITES.get(site, {}).get("name"),
            "message": f"已保存{CRED.SITES.get(site, {}).get('name')}登录态",
            "cookie_length": len(header), "hit": hit,
            "cookie_names": sorted({c.get("name") for c in cookies
                                    if c.get("name")})[:12]}


async def cancel_login(session_id: str) -> dict[str, Any]:
    sess = _SESSIONS.pop(session_id, None)
    if not sess:
        return {"ok": True, "message": "会话本来就不存在"}
    await _close_session(sess)
    return {"ok": True, "message": "已取消"}


async def cleanup_all() -> None:
    async with _LOCK:
        for sid in list(_SESSIONS.keys()):
            await _close_session(_SESSIONS.pop(sid, {}) or {})


async def set_cookie_manually(site: str, cookie: str) -> dict[str, Any]:
    """手动粘贴 cookie（扫码失败时的兜底）。"""
    site = (site or "").strip().lower()
    if site not in CRED.SITES:
        raise ValueError(f"不支持的网站：{site}")
    ck = (cookie or "").strip()
    if "=" not in ck:
        raise ValueError("这不像 cookie（应该有 name=value 的形式）")
    CRED.set_credential("cookie", site, ck)
    return {"ok": True, "site": site, "length": len(ck)}
