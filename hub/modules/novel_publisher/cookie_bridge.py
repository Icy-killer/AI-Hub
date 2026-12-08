"""小说发布工具 · 统一 cookie → 发布浏览器的桥接。

★ 为什么需要这个（2026-12-04）：
  用户在**设置 → 登录中心**统一扫码登录，cookie 存在 ``data/.env`` 的
  ``COOKIE_XHS`` / ``COOKIE_ZHIHU`` / ``COOKIE_DOUYIN``。
  但本机的小红书发布 skill（``xiaohongshu-skills``）用的是**它自己的
  Chrome profile**（``~/Google/Chrome/XiaohongshuProfiles/<账号>``），
  **读不到**我们统一存的 cookie。
  → 两边不通 → 用户在登录中心扫了码，发布时还是提示「未登录」。

★ 解法：**通过 CDP 注入 cookie**（``Network.setCookie``），
  不碰 Chrome 的加密 Cookie 文件（那条路要动 keychain，脆且脏）。

★ 注入时机：**浏览器启动之后、导航到目标站之前**。
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from hub import credentials as CRED

#: 各站点 → 域名（CDP 注入要用 domain/path）
SITE_DOMAINS: dict[str, list[str]] = {
    "xhs": ["xiaohongshu.com", ".xiaohongshu.com", "xhscdn.com"],
    "zhihu": ["zhihu.com", ".zhihu.com", "zhimg.com"],
    "douyin": ["douyin.com", ".douyin.com", "byteimg.com"],
    "bilibili": ["bilibili.com", ".bilibili.com"],
    "weibo": ["weibo.com", ".weibo.com"],
    "baidu": ["baidu.com", ".baidu.com"],
}

#: 各站点 → 注入时用的**规范 origin**（★ 关键，见下）
#
# ★★ 为什么用 ``url`` 而不是 ``domain``：
#   ``Network.setCookie`` 传 ``domain`` 时，Chrome 会按「host-only cookie」
#   处理 —— cookie 只对该精确 host 生效，且**会被站点自己的同名 cookie 覆盖**。
#   实测：小红书的 ``web_session`` 用 domain 注入后，CDP 回报 success，
#   但 ``Network.getCookies`` 里**根本看不到它** → 注入"成功"了却没用。
#   传 ``url``（完整 origin）时，Chrome 按标准 Cookie 语义落盘，
#   带上 domain 属性 → 立刻能读回，站点也认。
SITE_ORIGINS: dict[str, list[str]] = {
    "xhs": [
        "https://www.xiaohongshu.com/",
        "https://creator.xiaohongshu.com/",
        "https://www.xiaohongshu.com/explore",
    ],
    "zhihu": [
        "https://www.zhihu.com/",
        "https://zhihu.com/",
    ],
    "douyin": [
        "https://www.douyin.com/",
        "https://creator.douyin.com/",
    ],
    "bilibili": ["https://www.bilibili.com/"],
    "weibo": ["https://weibo.com/"],
    "baidu": ["https://www.baidu.com/"],
}


def parse_cookie_header(header: str) -> list[dict[str, str]]:
    """把 ``a=1; b=2`` 解析成 cookie 列表。"""
    out: list[dict[str, str]] = []
    for part in (header or "").split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        name, _, value = part.partition("=")
        name = name.strip()
        if not name:
            continue
        out.append({"name": name, "value": value.strip()})
    return out


def _cdp_call(ws_url: str, method: str, params: dict[str, Any],
              timeout: float = 10.0) -> dict[str, Any]:
    """在已连接的 CDP 页面上调用一个方法（用 websocket）。"""
    # ★ 用 websockets.sync.client（★ 和本机 xiaohongshu-skills 的
    #   cdp_publish.py 用同一个库 —— 那个库本机已装，别再引 websocket-client）
    try:
        import websockets.sync.client as ws_client
    except ImportError:
        return {"ok": False, "error": "没装 websockets"}
    try:
        with ws_client.connect(ws_url, open_timeout=timeout) as ws:
            msg_id = 1
            ws.send(json.dumps({"id": msg_id, "method": method,
                                "params": params}))
            while True:
                raw = ws.recv(timeout=timeout)
                data = json.loads(raw)
                if data.get("id") == msg_id:
                    return {"ok": True, "result": data.get("result")}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)[:120]}


def _http_json(url: str, timeout: float = 5.0) -> Any:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", errors="replace"))
    except Exception:  # noqa: BLE001
        return None


def inject_cookie_to_browser(site: str, *, cdp_port: int = 9222,
                              page_ws: str | None = None) -> dict[str, Any]:
    """把统一存储的 cookie 注入到已打开的 Chrome。

    ★ 需要 Chrome 已经用 ``--remote-debugging-port=9222`` 启动（skill 的
      ``chrome_launcher.py`` 就是这么做的）。
    ★ 返回 ``{"ok": bool, "injected": n, "message": str}``。
    """
    site = (site or "").strip().lower()
    header = CRED.get_credential("cookie", site)
    if not header:
        return {"ok": False, "injected": 0,
                "message": f"没有 {site} 的登录态（先在设置 → 登录中心扫码）"}

    cookies = parse_cookie_header(header)
    if not cookies:
        return {"ok": False, "injected": 0, "message": "cookie 解析失败"}

    domains = SITE_DOMAINS.get(site, [site + ".com"])
    origins = SITE_ORIGINS.get(site, [f"https://{site}.com/"])

    # 找页面 target
    ws_url = page_ws
    if not ws_url:
        targets = _http_json(f"http://127.0.0.1:{cdp_port}/json/list")
        if not targets:
            return {"ok": False, "injected": 0,
                    "message": f"连不上 Chrome 调试端口 {cdp_port}"
                               "（先启动发布浏览器）"}
        # 优先选非扩展页
        cand = [t for t in targets
                if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
        if not cand:
            return {"ok": False, "injected": 0, "message": "没找到可用的页面"}
        ws_url = cand[0]["webSocketDebuggerUrl"]

    injected = 0
    failed: list[str] = []
    last_err = ""
    for c in cookies:
        # ★ 顺序很重要：
        #   1) 先用**带点的 domain**（.xiaohongshu.com）—— domain-wide，
        #      覆盖所有子域（www. / creator.）。实测小红书的 web_session
        #      只有这样才落盘并对 creator 生效。
        #   2) 再用 url 注入（host-only，标准语义）。
        #   3) 最后用不带点的 domain 兜底（host-only）。
        #      → 之前只用不带点的 domain，CDP 回报 success 但 cookie 根本没落盘，
        #        注入"成功"了却没用（web_session 读不回来）。
        ok = False
        for dom in domains:
            if not dom.startswith("."):
                continue
            r = _cdp_call(ws_url, "Network.setCookie", {
                "name": c["name"], "value": c["value"],
                "domain": dom, "path": "/", "secure": True,
            })
            if r.get("ok") and r.get("result", {}).get("success") is not False:
                ok = True
                break
            last_err = str(r.get("error") or r.get("result") or "")[:80]
        if not ok:
            for origin in origins:
                r = _cdp_call(ws_url, "Network.setCookie", {
                    "name": c["name"], "value": c["value"],
                    "url": origin, "path": "/", "secure": True,
                })
                if r.get("ok") and r.get("result", {}).get("success") is not False:
                    ok = True
                    break
                last_err = str(r.get("error") or r.get("result") or "")[:80]
        if not ok:
            for dom in domains:
                r = _cdp_call(ws_url, "Network.setCookie", {
                    "name": c["name"], "value": c["value"],
                    "domain": dom, "path": "/", "secure": True,
                })
                if r.get("ok") and r.get("result", {}).get("success") is not False:
                    ok = True
                    break
                last_err = str(r.get("error") or r.get("result") or "")[:80]
        if ok:
            injected += 1
        else:
            failed.append(c["name"])

    # ★ 校验：注入完要能**读回来**才算数
    #   （只传 domain 时 CDP 会回报 success，但 cookie 其实没落盘）
    verified = _verify_injected(ws_url, site, [c["name"] for c in cookies])

    msg = (f"已注入 {injected} 个 cookie 到 {site}"
           if injected else f"注入失败：{last_err}")
    if failed:
        msg += f"（{len(failed)} 个失败：{', '.join(failed[:6])}）"
    if verified.get("missing"):
        msg += (f" —— 注意 {len(verified['missing'])} 个没落盘："
                f"{', '.join(verified['missing'][:6])}")
    return {"ok": injected > 0, "injected": injected, "message": msg,
            "verified": verified}


def _verify_injected(ws_url: str, site: str,
                     names: list[str]) -> dict[str, Any]:
    """★ 注入后回读校验：哪些 cookie 真的落盘了。"""
    origins = SITE_ORIGINS.get(site, [f"https://{site}.com/"])
    found: set[str] = set()
    for origin in origins:
        r = _cdp_call(ws_url, "Network.getCookies", {"urls": [origin]})
        if not r.get("ok"):
            continue
        for c in (r.get("result") or {}).get("cookies", []):
            found.add(str(c.get("name")))
    missing = [n for n in names if n not in found]
    return {"ok": not missing, "found": len(found), "missing": missing}


def browser_login_state(site: str, *, cdp_port: int = 9222) -> dict[str, Any]:
    """看浏览器里这个站点的登录态（读 cookie 列表，不回传明文）。"""
    targets = _http_json(f"http://127.0.0.1:{cdp_port}/json/list")
    if not targets:
        return {"ok": False, "logged_in": False, "count": 0,
                "message": f"连不上 Chrome 调试端口 {cdp_port}"}
    doms = SITE_DOMAINS.get(site, [site + ".com"])
    total = 0
    for t in targets:
        if t.get("type") != "page" or not t.get("webSocketDebuggerUrl"):
            continue
        r = _cdp_call(t["webSocketDebuggerUrl"], "Network.getCookies", {})
        if not r.get("ok"):
            continue
        for c in (r.get("result") or {}).get("cookies", []):
            if any(c.get("domain", "").endswith(d.lstrip("."))
                   for d in doms):
                total += 1
    return {"ok": True, "logged_in": total > 0, "count": total,
            "message": f"浏览器里有 {total} 个 {site} cookie"}
