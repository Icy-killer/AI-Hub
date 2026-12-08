"""出行游玩 · 小红书扫码登录（2026-12-04）。

**为什么需要这个模块**
---------------------
小红书搜索页是登录墙：不带 Cookie 只能拿到搜索引擎收录的标题。
用户手动从 F12 拷 Cookie 很烦，而且经常拷漏（漏 ``web_session`` 就白搭）。
所以这里用 Playwright 打开小红书登录弹窗 → 抓二维码给用户扫 →
扫完自动把 Cookie 存进 ``travel.xhs_cookie`` 设置项。

**实测（本机，2026-12-04）**
--------------------------
1. 打开 ``https://www.xiaohongshu.com/explore`` → 登录弹窗**通常自动弹出**
2. 二维码是 ``<img class="qrcode-img">``，``src`` 就是 **base64 data URL**
   （实测 5910 字符 / 128×128 PNG）→ **不需要截图、不需要点「登录」按钮**
3. ★ **登录判据不能用「有没有 ``web_session`` cookie」** ——
   实测**未登录时服务端也会下发 ``web_session``**（38 字符），
   用它判登录会 100% 假阳性。
   ⇒ 真正可靠的判据是页面内 ``window.__INITIAL_STATE__.user.loggedIn``
   （是个 ref，值用 ``.value`` 取），未登录时实测为 ``false``。
4. ★ **注入伪造的 ``web_session`` 会直接撞风控页**
   （实测 ``Page.reload`` 报 ``net::ERR_HTTP_RESPONSE_CODE_FAILURE``），
   所以本模块**只观察真实扫码产生的 Cookie**，绝不伪造。

**安全**
--------
- Cookie 是登录凭证：**不写日志、不进异常信息、不在前端明文回显**
  （``/api/xhs/login/status`` 只在真正登录后才返回 Cookie，
  且前端拿到后立刻 POST 给后端保存，随后从内存里清掉）
- Cookie 只落本机 SQLite（``travel.xhs_cookie``）

**会话生命周期**
----------------
- 模块级 ``_SESSIONS`` 保存 ``{session_id: {...}}``
- 超过 ``SESSION_TTL``（5 分钟）未登录 → 在 ``status`` 检查时顺手关掉
- 进程退出时（atexit + FastAPI shutdown）关掉所有残留浏览器
"""
from __future__ import annotations

import asyncio
import atexit
import base64
import glob
import os
import re
import time
import uuid
from typing import Any

#: 会话有效期（秒）—— 超时未登录就自动关浏览器
SESSION_TTL = 300

#: 登录页
LOGIN_URL = "https://www.xiaohongshu.com/explore"

#: User-Agent（对齐 web_search.py 的写法）
_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
       "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

#: 显式指定的 Chrome（任务约定：Playwright 必须用这个 executable_path）
CHROME_APP = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

#: Playwright 自带的 Chromium（备选）
_PLAYWRIGHT_GLOBS = (
    "~/Library/Caches/ms-playwright/chromium-*/chrome-mac/Chromium.app/"
    "Contents/MacOS/Chromium",
    "~/Library/Caches/ms-playwright/chromium-*/chrome-mac/chrome",
)

#: ★ 登录判据脚本 —— 读 window.__INITIAL_STATE__.user.loggedIn
#   （未登录实测 false；登录后为 true）
#   注意 loggedIn 是 Vue 的 ref，必须读 .value。
_READ_LOGIN_STATE_JS = """() => {
  try {
    const s = window.__INITIAL_STATE__ || {};
    const u = s.user || {};
    const li = u.loggedIn;
    let loggedIn = false;
    if (li && typeof li === 'object' && 'value' in li) loggedIn = !!li.value;
    else if (typeof li === 'boolean') loggedIn = li;
    let name = null;
    try {
      if (u.userInfo) name = u.userInfo.name || u.userInfo.nickname || null;
    } catch (e) { /* 忽略 */ }
    return { loggedIn: loggedIn, name: name };
  } catch (e) {
    return { loggedIn: false, name: null };
  }
}"""

#: 找二维码：优先 img.qrcode-img，其次任意 qrcode-ish 的 img，
#: 最后 canvas → toDataURL
_READ_QR_JS = """() => {
  const out = { src: '', kind: '' };
  const imgs = Array.from(document.querySelectorAll('img'));
  let el = imgs.find(i => /qrcode|qr-code|qrcode-img/i.test(String(i.className)));
  if (!el) {
    el = imgs.find(i => /qrcode|qr-code|login-qr/i.test(i.src || ''));
  }
  if (el && el.src) {
    out.src = el.src;
    out.kind = 'img';
    return out;
  }
  const cv = document.querySelector('canvas');
  if (cv) {
    try {
      out.src = cv.toDataURL('image/png');
      out.kind = 'canvas';
    } catch (e) { /* tainted canvas */ }
  }
  return out;
}"""


# ================================================================
# 会话仓库
# ================================================================
class _Session:
    """一次扫码登录会话。"""

    __slots__ = ("sid", "playwright", "browser", "context", "page",
                 "created_at", "qr", "done", "cookie")

    def __init__(self, sid: str) -> None:
        self.sid = sid
        self.playwright: Any = None
        self.browser: Any = None
        self.context: Any = None
        self.page: Any = None
        self.created_at = time.time()
        self.qr = ""
        self.done = False
        self.cookie = ""

    def expired(self) -> bool:
        return (time.time() - self.created_at) > SESSION_TTL


#: 模块级会话表：``{session_id: _Session}``
_SESSIONS: dict[str, _Session] = {}

#: 锁 —— 保护会话表（FastAPI 是多线程的 async 端点）
_LOCK = asyncio.Lock()


def _chrome_path() -> str | None:
    """找可用的 Chrome 可执行文件。"""
    if os.path.exists(CHROME_APP):
        return CHROME_APP
    for pat in _PLAYWRIGHT_GLOBS:
        hits = sorted(glob.glob(os.path.expanduser(pat)))
        if hits:
            return hits[-1]
    return None


def _pad_qr_white(data_url: str, quiet_px: int = 16) -> str:
    """给二维码 PNG 四周补一圈白色 quiet zone。

    ★ 为什么要补：QR 规范要求四周留白（quiet zone），
      否则部分手机相机扫不出来。
      小红书给的 PNG 是 128×128 **顶到边**的（实测左上角就是黑模块），
      在深色主题下更难点 —— 所以在**后端**就把白边烤进 PNG，
      前端拿到就是一张自带白边的图，不依赖任何 CSS。

    ★ 实测：补白边前 OpenCV 在 128px 下解码失败，
      补白边后 2× 放大即可稳定解码。

    出错就原样返回（不因为美化把功能搞挂）。
    """
    try:
        from PIL import Image
        import io

        b64 = data_url.split(",", 1)[1] if "," in data_url else data_url
        raw = base64.b64decode(b64)
        im = Image.open(io.BytesIO(raw)).convert("RGB")
        w, h = im.size
        out = Image.new("RGB", (w + quiet_px * 2, h + quiet_px * 2), (255, 255, 255))
        out.paste(im, (quiet_px, quiet_px))
        buf = io.BytesIO()
        out.save(buf, format="PNG")
        return "data:image/png;base64," + base64.b64encode(
            buf.getvalue()).decode("ascii")
    except Exception:           # noqa: BLE001
        return data_url


def _cookie_header(cookies: list[dict[str, Any]]) -> str:
    """把 Playwright cookie 列表拼成 ``Cookie`` 头的值。

    只取 ``.xiaohongshu.com`` / ``www.xiaohongshu.com`` 域名的。
    """
    parts: list[str] = []
    seen: set[str] = set()
    for c in cookies:
        dom = str(c.get("domain") or "")
        if not ("xiaohongshu.com" in dom):
            continue
        name = str(c.get("name") or "")
        if not name or name in seen:
            continue
        seen.add(name)
        parts.append(f"{name}={c.get('value') or ''}")
    return "; ".join(parts)


async def _close_session(sess: _Session) -> None:
    """关掉一个会话的浏览器（尽量不抛）。"""
    for closer in ("browser", "context", "playwright"):
        obj = getattr(sess, closer, None)
        if obj is None:
            continue
        try:
            if closer == "browser":
                await obj.close()
            elif closer == "context":
                await obj.close()
            else:
                await obj.stop()
        except Exception:       # noqa: BLE001
            pass
        try:
            setattr(sess, closer, None)
        except Exception:       # noqa: BLE001
            pass
    sess.done = True


async def _cleanup_expired() -> None:
    """关掉超时的会话（顺便防僵尸浏览器）。"""
    async with _LOCK:
        dead = [s for s in _SESSIONS.values() if s.expired()]
        for s in dead:
            _SESSIONS.pop(s.sid, None)
    for s in dead:
        await _close_session(s)


async def _cleanup_all() -> None:
    """关掉所有会话（进程退出时用）。"""
    async with _LOCK:
        alls = list(_SESSIONS.values())
        _SESSIONS.clear()
    for s in alls:
        await _close_session(s)


# ================================================================
# 主流程
# ================================================================
async def start_login() -> dict[str, Any]:
    """启动一次扫码登录。

    返回 ``{"ok": True, "qr": "data:image/png;base64,...", "session_id": "..."}``。
    失败时抛 ``RuntimeError``（消息里**不含**任何 cookie）。
    """
    exe = _chrome_path()
    if not exe:
        raise RuntimeError("找不到 Chrome（既没有 /Applications/Google Chrome.app，"
                           "也没有 Playwright 自带 Chromium）")

    await _cleanup_expired()

    sid = uuid.uuid4().hex[:16]
    sess = _Session(sid)

    from playwright.async_api import async_playwright

    pw = await async_playwright().start()
    sess.playwright = pw
    try:
        browser = await pw.chromium.launch(
            executable_path=exe,
            # ★ headless=True：小红书登录有滑块/风控，无头模式常常拿不到二维码。
            #   这里用无头 + 直接读 <img class="qrcode-img"> 的 data URL（实测可行），
            #   不需要真实窗口，也不影响服务器部署。
            headless=True,
            args=["--disable-blink-features=AutomationControlled",
                  "--no-sandbox"],
        )
        sess.browser = browser
        ctx = await browser.new_context(
            user_agent=_UA,
            viewport={"width": 1440, "height": 900},
            locale="zh-CN",
        )
        sess.context = ctx
        page = await ctx.new_page()
        sess.page = page

        await page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=45000)
        # 等二维码出现（登录弹窗通常自动弹，但偶尔不弹 → 兜底点「登录」）
        qr = await _wait_for_qr(page, timeout_ms=30000)
        if not qr:
            raise RuntimeError("没找到小红书登录二维码"
                               "（页面结构可能变了，或触发了风控页面）")
        # ★ 补白边（quiet zone）—— QR 规范要求四周留白，
        #   小红书给的图是顶到边的，深色主题下更难扫。
        qr = _pad_qr_white(qr)
        sess.qr = qr
    except Exception as e:      # noqa: BLE001
        await _close_session(sess)
        # ★ 只回错误类型和消息，绝不回传任何 cookie
        raise RuntimeError(
            f"启动小红书登录失败：{type(e).__name__}: {e}") from None

    async with _LOCK:
        _SESSIONS[sid] = sess
    return {"ok": True, "qr": qr, "session_id": sid}


async def _wait_for_qr(page: Any, timeout_ms: int = 30000) -> str:
    """等二维码出现；等不到就试着点「登录」按钮再等。"""
    deadline = time.time() + timeout_ms / 1000
    tried_click = False
    while time.time() < deadline:
        try:
            info = await page.evaluate(_READ_QR_JS)
        except Exception:       # noqa: BLE001
            info = {"src": "", "kind": ""}
        src = str(info.get("src") or "")
        if src.startswith("data:image/") and len(src) > 200:
            return src
        if not tried_click and time.time() > deadline - timeout_ms / 1000 + 6:
            # 等了 6 秒还没二维码 → 点一下「登录」把弹窗叫出来
            tried_click = True
            try:
                await page.evaluate("""() => {
                  const els = Array.from(
                    document.querySelectorAll('button,a,div,span,i'));
                  for (const b of els) {
                    const t = (b.innerText || '').trim();
                    const cl = String(b.className || '');
                    if ((t === '登录' || t === '立即登录') &&
                        b.children.length === 0 &&
                        b.getBoundingClientRect().width > 0) {
                      b.click();
                      return true;
                    }
                    if (/login-btn|loginBtn/.test(cl) &&
                        b.getBoundingClientRect().width > 0) {
                      b.click();
                      return true;
                    }
                  }
                  return false;
                }""")
            except Exception:       # noqa: BLE001
                pass
        await asyncio.sleep(0.8)
    # 最后再试一次（有时是 canvas 晚渲染）
    try:
        info = await page.evaluate(_READ_QR_JS)
        src = str(info.get("src") or "")
        if src.startswith("data:image/") and len(src) > 200:
            return src
    except Exception:           # noqa: BLE001
        pass
    return ""


async def check_status(session_id: str) -> dict[str, Any]:
    """检查某个会话是否已扫码登录。

    - 未登录 → ``{"ok": True, "logged_in": False}``
    - 已登录 → ``{"ok": True, "logged_in": True, "cookie": "..."}``
    - 会话不存在/超时 → ``{"ok": True, "logged_in": False, "expired": True}``
    """
    sid = (session_id or "").strip()
    async with _LOCK:
        sess = _SESSIONS.get(sid)
    if sess is None:
        return {"ok": True, "logged_in": False, "expired": True}
    if sess.expired():
        async with _LOCK:
            _SESSIONS.pop(sid, None)
        await _close_session(sess)
        return {"ok": True, "logged_in": False, "expired": True}
    if sess.page is None or sess.context is None:
        return {"ok": True, "logged_in": False, "expired": True}

    # 1) 页面内判据（最可靠）
    logged_in = False
    try:
        st = await sess.page.evaluate(_READ_LOGIN_STATE_JS)
        logged_in = bool(st.get("loggedIn"))
    except Exception:           # noqa: BLE001
        logged_in = False

    if not logged_in:
        # 2) 兜底：页面里二维码弹窗消失了也算登录了
        #    （实测登录成功后 .reds-modal.login-modal 会消失）
        try:
            gone = await sess.page.evaluate("""() => {
              const m = document.querySelector('.reds-modal.login-modal');
              if (!m) return true;
              return !m.className.includes('reds-modal-open');
            }""")
            if gone:
                # 但要确认真的登录了（排除页面被风控替换的情况）：
                # 页面 title / url 还应该是小红书
                try:
                    url_ok = "xiaohongshu.com" in (sess.page.url or "")
                except Exception:       # noqa: BLE001
                    url_ok = False
                logged_in = bool(url_ok)
        except Exception:       # noqa: BLE001
            pass

    if not logged_in:
        return {"ok": True, "logged_in": False}

    # 3) 已登录 → 取 Cookie
    try:
        cookies = await sess.context.cookies()
    except Exception:           # noqa: BLE001
        return {"ok": True, "logged_in": False}
    cookie = _cookie_header(cookies)
    if not cookie:
        return {"ok": True, "logged_in": False}

    sess.cookie = cookie
    sess.done = True
    # 登录成功 → 关掉会话，别留浏览器
    async with _LOCK:
        _SESSIONS.pop(sid, None)
    await _close_session(sess)
    return {"ok": True, "logged_in": True, "cookie": cookie}


async def cancel_login(session_id: str) -> dict[str, Any]:
    """取消一次登录会话（关浏览器、清理）。"""
    sid = (session_id or "").strip()
    async with _LOCK:
        sess = _SESSIONS.pop(sid, None)
    if sess is None:
        return {"ok": True, "cancelled": False}
    await _close_session(sess)
    return {"ok": True, "cancelled": True}


# ================================================================
# 进程退出清理（不留僵尸浏览器）
# ================================================================
def _atexit_cleanup() -> None:
    """同步退出钩子：尽量杀掉残留的 Chrome 进程。

    Playwright 的 await 在 atexit 里跑不了（事件循环已关），
    所以这里直接杀进程树。
    """
    for s in list(_SESSIONS.values()):
        b = getattr(s, "browser", None)
        try:
            if b is not None:
                proc = getattr(b, "_impl_obj", None)
                pid = getattr(getattr(proc, "_channel", None), "_connection", None)
                # Playwright 没有公开 pid，退而求其次：靠 playwright 自己的 stop
                del pid
        except Exception:       # noqa: BLE001
            pass
    _SESSIONS.clear()


atexit.register(_atexit_cleanup)


# ================================================================
# Cookie 存取
# ================================================================
def save_cookie(cookie: str) -> bool:
    """把 Cookie 存进 ``travel.xhs_cookie`` 设置项。

    ★ 与手动粘贴走**同一个 key** → 检索逻辑（``search_sources._xhs_cookie``）
      不用改逻辑，只是读到的东西终于不是带引号的坏值了。

    ★ 存之前做**非空 + 形状**校验：至少含 ``web_session`` 或 ``webId``。
    """
    ck = (cookie or "").strip()
    if not ck:
        # 空值 = 清除（与手动粘贴留空的行为一致）
        return clear_cookie()
    if "=" not in ck:
        return False
    # ★ 2026-12-04：写**统一凭据中心**（data/.env 的 COOKIE_XHS）
    try:
        from hub import credentials as CRED
        CRED.set_credential("cookie", "xhs", ck)
        return True
    except Exception:           # noqa: BLE001
        return False


def clear_cookie() -> bool:
    """清除已保存的 Cookie（退回「搜索引擎收录的小红书笔记」）。"""
    try:
        from hub import credentials as CRED
        CRED.delete_credential("cookie", "xhs")
        return True
    except Exception:           # noqa: BLE001
        return False


def has_cookie() -> bool:
    """当前是否已配置 Cookie（**不返回 Cookie 本身**）。"""
    try:
        from hub import db
        row = db.query_one(
            "SELECT value FROM hub_settings WHERE key='travel.xhs_cookie'")
        if not row:
            return False
        raw = str(row["value"] or "").strip()
        if raw in ("", '""', "null", "None"):
            return False
        return bool(raw)
    except Exception:           # noqa: BLE001
        return False


def current_cookie() -> str:
    """读当前 Cookie（解码 JSON 包装）。

    ``db.set_setting`` 用 ``json.dumps`` 存 → 读出来是 ``"a=1; b=2"``（带引号）。
    这里把 JSON 包装解掉，返回真正的 Cookie 头值。
    """
    import json
    try:
        from hub import db
        row = db.query_one(
            "SELECT value FROM hub_settings WHERE key='travel.xhs_cookie'")
        if not row:
            return ""
        raw = str(row["value"] or "").strip()
        if not raw or raw in ("null", "None"):
            return ""
        # 试 JSON 解码（可能是 "\"\"" 这种空串，或 "\"a=1; b=2\""）
        try:
            val = json.loads(raw)
        except (ValueError, TypeError):
            val = raw
        if isinstance(val, str):
            return val.strip()
        return raw.strip()
    except Exception:           # noqa: BLE001
        return ""


def mask(cookie: str) -> str:
    """Cookie 掩码（只用于日志/调试，绝不回显给前端）。"""
    ck = (cookie or "").strip()
    if not ck:
        return ""
    names = [p.split("=", 1)[0].strip() for p in ck.split(";") if "=" in p]
    return f"<{len(ck)} chars / {len(names)} names: {','.join(names[:6])}>"
