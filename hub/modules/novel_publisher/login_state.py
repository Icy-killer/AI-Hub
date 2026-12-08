"""小说发布工具 · 登录态检查。

★ 为什么要有这个（2026-12-04）：
  用户在**设置 → 登录中心**统一扫码登录，cookie 存在 ``data/.env``。
  但**「有 cookie」不等于「已登录」**：
    · 小红书游客态也会下发 ``web_session`` → 只看键名会**误判成已登录**
    · 知乎 / 抖音压根还没配 cookie
  → 发布前**必须**用 ``hub.site_login._verify_cookie`` 去站点探测，
    游客态就**提前提示**，不要等到发布失败才说。

★ 三态：
    ``none``    没有 cookie（去登录中心扫码）
    ``guest``   有 cookie 但是游客态（扫码没完成 / 没授权）
    ``ok``      真的登录了
"""
from __future__ import annotations

from typing import Any

from hub import credentials as CRED

#: 平台 key → 站点 cookie 名（统一存储里的名字）
SITE_OF_PLATFORM: dict[str, str] = {
    "xhs": "xhs",
    "zhihu": "zhihu",
    "douyin": "douyin",
}

#: 三态中文名
STATE_LABELS: dict[str, str] = {
    "none": "未登录",
    "guest": "游客态",
    "ok": "已登录",
}

#: 三态的说明（直接给用户看）
STATE_HINTS: dict[str, str] = {
    "none": "没有这个平台的登录态 —— 去「设置 → 登录中心」扫码登录后再发。",
    "guest": ("当前登录态是**游客态**（没真正登录），发布会被拒。"
              "去「设置 → 登录中心」重新扫码并确认授权。"),
    "ok": "",
}


async def check_site(site: str) -> dict[str, Any]:
    """检查一个站点的登录态。

    返回 ``{"state": "none|guest|ok", "label": str, "hint": str,
    "has_cookie": bool, "cookie_length": int, "message": str}``。
    """
    site = (site or "").strip().lower()
    if not site:
        return {"state": "none", "label": STATE_LABELS["none"],
                "hint": STATE_HINTS["none"], "has_cookie": False,
                "cookie_length": 0, "message": "没指定站点"}

    cookie = CRED.get_credential("cookie", site)
    if not cookie:
        return {
            "state": "none", "label": STATE_LABELS["none"],
            "hint": STATE_HINTS["none"],
            "has_cookie": False, "cookie_length": 0,
            "message": f"没有 {site} 的登录态（先在设置 → 登录中心扫码）",
        }

    # ★ 去站点探测（游客态会在这里被识别出来）
    try:
        from hub import site_login as L
        verified = await L._verify_cookie(site, cookie)
        ok = bool(verified.get("ok"))
        msg = str(verified.get("message") or "")
    except Exception as exc:  # noqa: BLE001
        # ★ 探测不了 ≠ 未登录（网络问题不该阻断发布）
        ok = True
        msg = f"（探测登录态时出错：{exc}，按已登录处理）"

    state = "ok" if ok else "guest"
    return {
        "state": state,
        "label": STATE_LABELS[state],
        "hint": "" if ok else (msg or STATE_HINTS["guest"]),
        "has_cookie": True,
        "cookie_length": len(cookie),
        "message": msg or (STATE_LABELS[state]),
        "site_name": CRED.SITES.get(site, {}).get("name", site),
    }


async def check_platform(platform: str) -> dict[str, Any]:
    """按发布任务的平台查登录态。"""
    site = SITE_OF_PLATFORM.get(platform, platform)
    res = await check_site(site)
    res["platform"] = platform
    return res


async def check_all() -> dict[str, Any]:
    """一次查三个平台（前端任务列表页用）。"""
    out: dict[str, Any] = {}
    for p in ("xhs", "zhihu", "douyin"):
        out[p] = await check_platform(p)
    return out
