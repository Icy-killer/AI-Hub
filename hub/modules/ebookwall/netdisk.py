"""下载中心 · ★ **网盘资源**适配器（mac-gm.com / 移花接木）。

★★ 这个源是**用户明确提供**的站点 —— 账号由用户自己给出。
   ★ 本模块**只读**：登录 → 读目录 → 解出网盘链接 + 提取码。
   ★ **不注册、不下单、不支付、不改站内任何数据**。

★★ ★★ 网盘链接的取回链路（★ 2026-12-07 实测走通）
--------------------------------------------------
    1. ★ **浏览器**打开登录页（★ 见下面的「为什么必须用浏览器」）
    2. ★ 用**页面里那张**验证码图的 src 取图（★ 验证码**绑 session**）
    3. ★ **云端视觉 OCR** 读验证码（qwen-vl-ocr / qwen3.5-ocr）
    4. ★ **用页面里真实的 <form> 提交**（★ 带上 FORM_HASH + session）
    5. 打开详情页 → 取 ``bd_url`` 令牌
    6. 取**下载验证码**（4 位数字，★ 也是 session 绑定的）
    7. ★ 在**页面上下文**里 POST ``/index.php?u=panload-index``
       → ``{"err":0,"down_pan":...,"pan_code":"e6st"}``
    8. 打开 ``down_pan`` 跳转页 → 落到**真实网盘地址**（★ 如百度网盘）

★★ ★★ 为什么必须用浏览器（★ 实测踩过的坑）
------------------------------------------
   ★ 直接用 urllib / curl 打 ``www.mac-gm.com`` —— ★ **会被直接拒连**
     （ERR_CONNECTION_REFUSED，★ 浏览器同一个网址却是好的）。
   ⇒ ★ 所以**所有请求都走同一个浏览器标签页**的 ``fetch()``：
     ★ 同源、★ 带完整浏览器指纹、★ 带 session。
   ★ 另：★ 验证码与登录接口都**绑 session** ⇒ ★ 裸 fetch 裸 URL 会返回
     「失败！请刷新再试！」/「验证码格式不正确！」，
     ★ 必须在**页面上下文**里用同一套 cookie 提交。

★★ 安全与诚实红线
------------------
   - ★ **凭据只在本机内存流转**（★ 从环境变量读，★ 不写进源码、不写进日志）
   - ★ **只把验证码图片发给 OCR 模型** —— ★ 绝不外传账号密码 / Cookie
   - ★ Cookie 由浏览器自己管（★ 不导出明文 Cookie 文件）
   - ★ **不自动下载** —— ★ 本模块只负责**拿到地址与提取码**，
     ★ 真正下载仍要用户在下载中心里点
   - ★ 该站是**积分制**（★ 标「未经授权 / 需账号」）
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from hub.modules.ebookwall import paths as P
from hub.modules.ebookwall.sources import _mk_item

BASE = "https://www.mac-gm.com"

#: ★ 站点分类（★ 与 sitemap / 导航一致）
CATEGORIES: dict[str, str] = {
    "ACT": "动作游戏", "RGP": "角色扮演", "Sandbox": "开放世界",
    "SIM": "模拟经营", "SPG": "体育竞技", "RTS": "即时战略",
    "SLG": "策略战棋", "RAC": "赛车飞行", "PZL": "冒险解谜",
    "FPS": "射击游戏", "TAB": "休闲益智", "LAVEGAME": "恋爱养成",
    "PS": "图形设计", "GB": "办公效率", "SPBJ": "视频音频",
    "TOOLSS": "工具软件", "xttools": "系统软件", "FZ": "辅助软件",
    "education": "学习教育", "apptool": "应用程序", "Financial": "金融理财",
    "Photography": "摄影修图", "art": "艺术素材", "SVIP": "会员专享",
    "macgames": "Mac 游戏", "tools": "Mac 软件",
}

#: ★ 目录缓存（★ 由 ``tools/macgm_crawl.py`` 生成）
_CATALOG_FILE = P.data_dir() / "macgm_catalog.json"

#: ★ 网盘信息缓存（★ 避免反复打站点 —— ★ 站点会因高频请求直接拒连）
_PAN_CACHE_FILE = P.data_dir() / "macgm_pan_cache.json"
_PAN_CACHE: dict[str, dict[str, Any]] = {}
_PAN_CACHE_TTL = 86400.0        # ★ 缓存 1 天

#: ★ 浏览器会话（★ 复用，★ 避免反复登录）
_BROWSER: Any = None
_BROWSER_TS = 0.0
_BROWSER_TTL = 1800.0          # ★ 30 分钟


# ================================================================
# 账号（★ 只从环境变量读）
# ================================================================
def account() -> tuple[str, str]:
    """取账号密码（★ 从环境变量，★ 没有就返回空串）。

    ★ 会顺带加载工作台的 ``data/.env``（★ 那是工作台指定的密钥存放处，
    ★ 权限 600，★ 不进备份）。
    """
    try:
        from hub import paths as hub_paths
        hub_paths.load_env()
    except Exception:      # noqa: BLE001
        pass
    return (os.environ.get("MACGM_USER", "").strip(),
            os.environ.get("MACGM_PASS", "").strip())


def has_account() -> bool:
    u, p = account()
    return bool(u and p)


# ================================================================
# 浏览器会话
# ================================================================
def _browser_module() -> Any:
    """加载 ``tools/macgm_browser.py``（★ 单点实现）。"""
    try:
        from tools import macgm_browser            # type: ignore
        return macgm_browser
    except Exception:      # noqa: BLE001
        pass
    try:
        import importlib.util
        p = Path(__file__).resolve().parents[3] / "tools" / "macgm_browser.py"
        spec = importlib.util.spec_from_file_location("_macgm_browser", p)
        mod = importlib.util.module_from_spec(spec)      # type: ignore
        assert spec and spec.loader
        spec.loader.exec_module(mod)
        return mod
    except Exception:      # noqa: BLE001
        return None


def get_browser(*, force: bool = False, port: int = 9455
                ) -> tuple[Any, bool, str]:
    """★ 拿到一个已登录的浏览器会话。返回 ``(浏览器, ok, 说明)``。

    ★ ★ 标签页被关掉时（★ Broken pipe）⇒ ★ **自动重连一次**。
    """
    global _BROWSER, _BROWSER_TS
    mod = _browser_module()
    if mod is None:
        return None, False, "浏览器助手不可用（tools/macgm_browser.py 缺失）"
    now = time.time()
    if _BROWSER is not None and not force and (now - _BROWSER_TS) < _BROWSER_TTL:
        return _BROWSER, True, "复用浏览器会话"
    u, p = account()
    if not u or not p:
        return None, False, ("未配置账号：★ 请设置环境变量 "
                             "MACGM_USER / MACGM_PASS")
    last_err = ""
    for attempt in range(2):
        try:
            br, ok, msg = mod.login(u, p, verbose=False, port=port)
        except Exception as e:      # noqa: BLE001
            last_err = f"{type(e).__name__}: {e}"
            br, ok, msg = None, False, last_err
        if ok:
            _BROWSER, _BROWSER_TS = br, now
            return br, True, msg
        last_err = msg
        if "Broken pipe" in str(msg) or "标签" in str(msg):
            # ★ 标签页没了 ⇒ ★ 重来一次
            _BROWSER = None
            continue
        break
    return None, False, f"登录失败：{last_err}"


def login_state() -> dict[str, Any]:
    """★ 看当前是不是已登录（★ 给 UI 显示）。

    ★ ★ 注意：★ 查登录状态会**用浏览器标签页**，★ 标签页被关掉会
    抛 "Broken pipe" ⇒ ★ 这里**如实报错但不让整个查询失败**。
    """
    base: dict[str, Any] = {"logged_in": False,
                            "has_account": has_account()}
    br, ok, msg = get_browser()
    if not ok:
        base["message"] = msg
        return base
    try:
        br.goto(BASE + "/member/", 6)
        txt = str(br.eval("document.body.innerText") or "")
    except Exception as e:      # noqa: BLE001
        base["message"] = f"浏览器会话不可用：{type(e).__name__}"
        return base
    logged = ("退出" in txt) or ("会员权益" in txt and "用户名" in txt)
    base["logged_in"] = logged
    base["message"] = "已登录" if logged else "未登录"
    # ★ 积分
    m = re.search(r"(\d+)\s*积分", txt)
    if m:
        base["points"] = m.group(1)
    m = re.search(r"(免积分[^\s|]{0,12}会员|永久会员|包月会员|包年会员)", txt)
    if m:
        base["vip"] = m.group(1)
    return base


# ================================================================
# 目录缓存（★ 本地读，★ 不打站点）
# ================================================================
def load_catalog() -> dict[str, list[dict[str, Any]]]:
    """★ 读本地目录缓存。返回 ``{分类: [条目]}``。"""
    try:
        raw = json.loads(_CATALOG_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    cats = raw.get("categories")
    if not isinstance(cats, dict):
        return {}
    out: dict[str, list[dict[str, Any]]] = {}
    for k, v in cats.items():
        if isinstance(v, list):
            out[k] = [x for x in v if isinstance(x, dict)]
    return out


def catalog_info() -> dict[str, Any]:
    """★ 目录缓存的概况（★ 给 UI 显示）。"""
    cats = load_catalog()
    total = sum(len(v) for v in cats.values())
    return {
        "total": total,
        "categories": len(cats),
        "file": str(_CATALOG_FILE),
        "exists": _CATALOG_FILE.is_file(),
        "by_category": {k: len(v) for k, v in cats.items()},
        "labels": CATEGORIES,
    }


def search(query: str, *, limit: int = 30,
           category: str = "") -> tuple[list[dict[str, Any]], str]:
    """★ 在 mac-gm 目录里搜索（★ 走本地缓存，★ 不打站点）。

    ★ 没缓存时返回空 + 一句人话说明（★ 不假装有结果）。
    """
    cats = load_catalog()
    if not cats:
        return [], ("本地目录缓存还没有 —— ★ 请先跑一次 "
                   "tools/macgm_crawl.py 生成缓存")
    q = (query or "").strip().lower()
    out: list[dict[str, Any]] = []
    keys = [category] if category and category in cats else list(cats.keys())
    for c in keys:
        for r in cats.get(c, []):
            title = str(r.get("title") or "").strip()
            if not title:
                continue
            if q and q not in title.lower():
                continue
            out.append({
                "cat": c, "cat_label": CATEGORIES.get(c, r.get("cat_label") or c),
                "id": str(r.get("href", "")).split("/")[-1].replace(".html", ""),
                "href": r.get("href", ""), "url": r.get("url", ""),
                "title": title, "thumb": r.get("thumb", ""),
            })
            if len(out) >= limit:
                return out, ""
    return out, ""


# ================================================================
# 详情 + 网盘解析
# ================================================================
def detail(item: dict[str, Any]) -> dict[str, Any]:
    """★ 取详情页信息（★ 分类 / 发布时间 / 积分 / 摘要 / 封面）。"""
    out: dict[str, Any] = dict(item)
    out["summary"] = ""
    out["points"] = 0
    out["published"] = ""
    br, ok, _msg = get_browser()
    if not ok:
        return out
    url = item.get("url") or (BASE + item.get("href", ""))
    try:
        br.goto(url, 6)
        html = str(br.eval("document.documentElement.outerHTML") or "")
        txt = str(br.eval("document.body.innerText") or "")
    except Exception:      # noqa: BLE001
        return out
    m = re.search(r"<title>(.*?)</title>", html, re.S)
    if m:
        out["title"] = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", m.group(1))).strip()
    m = re.search(r"(\d+)\s*积分", txt)
    if m:
        out["points"] = int(m.group(1))
    m = re.search(r"发布：(\d{4}-\d\d-\d\d)", txt)
    if m:
        out["published"] = m.group(1)
    m = re.search(r"分类：Mac游戏分类\s*(.*?)\s*发布", txt, re.S)
    if m:
        out["cat_label"] = re.sub(r"\s+", " ", m.group(1)).strip()
    # 封面
    m = re.search(r'<meta[^>]+property="og:image"[^>]+content="([^"]+)"', html)
    if m:
        out["thumb"] = m.group(1)
    out["has_bd_url"] = "bd_url" in html
    return out


def _load_pan_cache() -> None:
    global _PAN_CACHE
    if _PAN_CACHE:
        return
    try:
        raw = json.loads(_PAN_CACHE_FILE.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            _PAN_CACHE = raw
    except (OSError, ValueError):
        _PAN_CACHE = {}


def _save_pan_cache() -> None:
    try:
        P.ensure_dirs()
        _PAN_CACHE_FILE.write_text(
            json.dumps(_PAN_CACHE, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def resolve_pan(item: dict[str, Any], *, port: int = 9455
                ) -> tuple[dict[str, Any], str]:
    """★ 取网盘直链 + 提取码。

    返回 ``({"pan_url","pan_code","zip_code","pan_host","jump_url"}, 错误)``
    ★ 没取到就返回空 dict（★ 不伪造）。

    ★ 带**本地缓存**（★ 1 天）—— ★ 站点对高频请求会直接拒连。
    """
    url = item.get("url") or (BASE + item.get("href", ""))
    _load_pan_cache()
    cached = _PAN_CACHE.get(url)
    if cached and (time.time() - float(cached.get("at") or 0)) < _PAN_CACHE_TTL:
        out = {k: v for k, v in cached.items() if k != "at"}
        out["cached"] = True
        return out, ""

    br, ok, msg = get_browser(port=port)
    if not ok:
        return {}, msg
    mod = _browser_module()
    if mod is None:
        return {}, "浏览器助手不可用"

    # 1) 详情页 → bd_url 令牌
    try:
        br.goto(url, 7)
        html = str(br.eval("document.documentElement.outerHTML") or "")
    except Exception as e:      # noqa: BLE001
        return {}, f"打不开详情页：{e}"
    # ★★★ 2026-12-07 修复：★ bd_url 是 **jQuery attr**，★ 不在 outerHTML 文本里
    #   ★ 旧写法 re.search(r'bd_url="([^"]+)"', html) ★ ★ 永远匹配不到
    #   ★ ⇒ ★ 改为**在页面上下文里直接问 DOM**（★ 对原生属性与 JS 设置的属性都成立）
    tok = ""
    try:
        tok = str(br.eval(
            "(document.querySelector('[bd_url]')||{}).getAttribute"
            "?document.querySelector('[bd_url]').getAttribute('bd_url'):''"
        ) or "")
    except Exception:      # noqa: BLE001
        tok = ""
    if not tok:
        # ★ 兜底：★ 有些页面可能写成 value="..." 或 data-bd_url
        for pat in (r'bd_url\s*=\s*["\']([^"\']+)["\']',
                    r'data-bd_url\s*=\s*["\']([^"\']+)["\']',
                    r'value\s*=\s*["\']([^"\']+)["\'][^>]*bd_url'):
            m = re.search(pat, html)
            if m:
                tok = m.group(1)
                break
    if not tok:
        return {}, ("该条目没有可解析的网盘入口"
                   "（可能是未购买 / 积分不足，★ 或页面结构已变）")
    tok = tok.strip()

    # 2) 下载验证码（★ 4 位数字，★ session 绑定 ⇒ 必须在页面上下文取）
    dc_url = (f"{BASE}/index.php?u=public-verify-name-down_code-r-"
              f"{round(time.time(), 3)}")
    try:
        b64 = br.eval(
            "(async()=>{try{const r=await fetch(" + json.dumps(dc_url)
            + ",{credentials:'include'});const b=await r.arrayBuffer();"
            "const u=new Uint8Array(b);let s='';"
            "for(let i=0;i<u.length;i++)s+=String.fromCharCode(u[i]);"
            "return btoa(s);}catch(e){return '';}})()")
    except Exception as e:      # noqa: BLE001
        return {}, f"取不到下载验证码：{e}"
    if not b64:
        return {}, "取不到下载验证码"
    import base64
    try:
        img = base64.b64decode(b64)
    except Exception:      # noqa: BLE001
        return {}, "下载验证码数据异常"
    cap = mod.solve_captcha(img)
    if not cap:
        return {}, "下载验证码没识别出来"

    # 3) 在**页面上下文**里换取网盘信息
    panload = BASE + "/index.php?u=panload-index"
    try:
        res = br.eval(
            "(async()=>{try{const r=await fetch(" + json.dumps(panload)
            + ",{method:'POST',headers:{'Content-Type':"
              "'application/x-www-form-urlencoded'},"
            "body:'id='+encodeURIComponent(" + json.dumps(tok)
            + ")+'&code='+encodeURIComponent(" + json.dumps(cap)
            + "),credentials:'include'});return await r.text();}"
              "catch(e){return String(e);}})()")
    except Exception as e:      # noqa: BLE001
        return {}, f"换取网盘信息失败：{e}"
    try:
        d = json.loads(str(res or "").strip())
    except (ValueError, TypeError):
        return {}, f"站点返回异常：{str(res or '')[:120]}"
    if d.get("err"):
        return {}, f"站点拒绝：{d.get('msg') or '未知原因'}"
    jump = d.get("down_pan") or ""
    if not jump:
        return {}, "站点没返回网盘地址"
    jump_url = BASE + jump if jump.startswith("/") else jump

    # 4) 打开跳转页 → 落到真实网盘地址
    pan_url = ""
    pan_host = ""
    try:
        br.goto(jump_url, 6)
        final = str(br.eval("location.href") or "")
        if final.startswith("http"):
            pan_url = final
        # ★ 百度网盘：★ share_uk → /s/1xxxx
        if not pan_url:
            ukm = br.eval(
                "(()=>{const m=document.body.innerHTML.match("
                "/share_uk:\\\"(\\d+)\\\"/);return m?m[1]:''})()")
            if ukm:
                pan_url = "https://pan.baidu.com/s/1" + str(ukm)
    except Exception:      # noqa: BLE001
        pass
    if pan_url:
        for h, label in (("pan.baidu.com", "百度网盘"),
                         ("aliyundrive.com", "阿里云盘"),
                         ("123pan.com", "123云盘"),
                         ("quark.cn", "夸克网盘"),
                         ("lanzou.com", "蓝奏云"),
                         ("cloud189.cn", "天翼云盘"),
                         ("ctfile.com", "城通网盘"),
                         ("115.com", "115网盘"),
                         ("mega.nz", "MEGA")):
            if h in pan_url:
                pan_host = label
                break
    out = {
        "pan_url": pan_url or jump_url,
        "pan_code": d.get("pan_code") or "",
        "zip_code": d.get("pan_zipma") or "",
        "jump_url": jump_url,
        "pan_host": pan_host or "站点跳转页",
        "resolved": bool(pan_url),
    }
    _PAN_CACHE[url] = {**out, "at": time.time()}
    _save_pan_cache()
    return out, ""


def to_items(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """把内部条目转成下载中心统一的结果格式。"""
    out: list[dict[str, Any]] = []
    for r in rows:
        out.append(_mk_item(
            sid="macgm", kind="game",
            title=r.get("title") or "未命名",
            authors="mac-gm.com（移花接木）",
            language="zh",
            url=r.get("url") or "",
            license_text="积分制资源（★ 未经授权 / 需账号）",
            license_url="https://www.mac-gm.com/faq/",
            thumb=r.get("thumb") or "",
            download_url="",          # ★ 网盘直链要另外解析
            size=0,
            meta={
                "category": r.get("cat_label") or "Mac 游戏",
                "platform": "macOS",
                "license_tag": "paid",
                "journal": "mac-gm.com",
                "points": r.get("points", 0),
                "published": r.get("published", ""),
                "summary": r.get("summary", ""),
                "cat": r.get("cat", ""),
                "item_id": r.get("id", ""),
                "netdisk": True,
            },
            score=0,
        ))
    return out


if __name__ == "__main__":
    print("mac-gm 适配器自测")
    info = catalog_info()
    print(f"  目录缓存: {info['total']} 条 / {info['categories']} 个分类")
    print(f"  账号已配置: {has_account()}")
    rows, err = search("剑星", limit=5)
    print(f"  搜索「剑星」→ {len(rows)} 条  err={err!r}")
    for r in rows[:5]:
        print("   -", r["title"][:50], "|", r["cat_label"])
    if rows:
        d = detail(rows[0])
        print("  详情:", {k: d.get(k) for k in ("title", "cat_label", "points")})
        pan, perr = resolve_pan(rows[0])
        print("  网盘:", pan, "| err:", perr)
