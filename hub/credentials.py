"""贾虎 AI 工作台 · 统一凭据存储（登录 Cookie + 模型 API 密钥）。

★ 为什么要这个模块（2026-12-04）：
  用户要求「cookie 和模型 API 都保存在一起」，并且「提供给全量的服务去用」。
  现状是**分散**的：
    - 模型 API 密钥 → ``data/.env``（``MINIMAX_API_KEY`` 等）
    - 小红书 Cookie → ``hub_settings`` 表的 ``travel.xhs_cookie``（明文 JSON）
  → 统一到一处，且**全站服务都能读**。

★ 三层设计：
  1. **存储层** —— ``data/.env``（与模型 API 同一文件）
     ★ 明文可读 → 对用户透明、备份能带走、别的工具也能用
     ★ 文件权限强制 600
  2. **访问层** —— ``get_credential()`` / ``set_credential()`` / ``list_credentials()``
     ★ **按需解密**（见下），但**默认明文存 .env**（可读性优先）
  3. **消费层** —— ``get_site_cookie(site)`` 给各模块用
     ★ 兼容旧的 ``hub_settings`` 里的 ``travel.xhs_cookie``（自动迁移）

★ 命名规范：
  - 模型 API：``APIKEY_<PROVIDER>``（如 ``APIKEY_MINIMAX``）
  - 网站 Cookie：``COOKIE_<SITE>``（如 ``COOKIE_XHS``）
  → 用前缀区分，``list_credentials()`` 能按前缀分类列出。
"""
from __future__ import annotations

import json
import os
import re
import stat
import threading
from pathlib import Path
from typing import Any

from hub import db
from hub import paths as hub_paths

_LOCK = threading.RLock()

#: 凭据前缀 → 分类
PREFIX_CLOUD = "CLOUD_"
PREFIX_API = "APIKEY_"
PREFIX_COOKIE = "COOKIE_"

#: 已知网站 → 中文名 + 登录页（扫码用）
SITES: dict[str, dict[str, Any]] = {
    "xhs": {
        "name": "小红书",
        "login_url": "https://www.xiaohongshu.com/explore",
        "home": "https://www.xiaohongshu.com",
        "cookie_hint": "web_session / webId",
        "note": "出行模块的小红书笔记检索、笔记采集都靠它",
    },
    "weibo": {
        "name": "微博",
        "login_url": "https://weibo.com/login.php",
        # ★ 2026-12-07：★ 微博的二维码是**扫码 tab 运行时生成**的
        "login_extra": {"method": "weibo_sso", "wait": 4000},
        "home": "https://weibo.com",
        "cookie_hint": "SUB / SUBP",
        "note": "热搜、话题、博文采集",
    },
    "baidu": {
        "login_extra": {"wait": 2000},
        "name": "百度",
        "login_url": "https://www.baidu.com",
        "home": "https://www.baidu.com",
        "cookie_hint": "BAIDUID / BDUSS",
        "note": "贴吧、百家号内容检索",
    },
    "zhihu": {
        # ★ 2026-12-07：★ 知乎二维码在**跨域污染的 canvas** 里
        #   （★ DOM 层面拿不到，★ 必须走 CDP 截图 + zxing 解码）
        "login_extra": {"qr_selectors": [".Qrcode-img", ".Qrcode-content"], "tainted_canvas": True},
        "name": "知乎",
        "login_url": "https://www.zhihu.com/signin",
        "home": "https://www.zhihu.com",
        "cookie_hint": "z_c0 / __zse_ck",
        "note": "问答、专栏检索与采集",
    },
    "douyin": {
        # ★ 2026-12-07：★ 抖音要先点「登录」弹窗
        "login_extra": {"clicks": ["登录", "二维码登录", "扫码登录"], "rounds": 4,
                     "qr_selectors": ["[class*=qrcode]", "[class*=QrCode]", "[class*=QRCode]",
                                      "[class*=scan-code]", "[class*=login-scan]", "[class*=Qrcode]"],
                     "wait": 4000},
        "name": "抖音",
        "login_url": "https://www.douyin.com",
        "home": "https://www.douyin.com",
        "cookie_hint": "sessionid / ttwid",
        "note": "视频、话题采集",
    },
    "bilibili": {
        "name": "哔哩哔哩",
        "login_url": "https://passport.bilibili.com/login",
        "home": "https://www.bilibili.com",
        "cookie_hint": "SESSDATA / bili_jct / DedeUserID",
        "note": "视频、专栏、弹幕检索",
    },
    "wechat": {
        "name": "微信公众平台",
        "login_url": "https://mp.weixin.qq.com",
        "home": "https://mp.weixin.qq.com",
        "cookie_hint": "sessionid / uin",
        "note": "公众号文章检索与采集",
    },
    "taobao": {
        "login_extra": {"clicks": ["密码登录"], "wait": 2500},
        "name": "淘宝",
        "login_url": "https://login.taobao.com",
        "home": "https://www.taobao.com",
        "cookie_hint": "cookie2 / _tb_token_ / tracknick",
        "note": "商品、价格检索",
    },
    "jd": {
        "name": "京东",
        "login_url": "https://passport.jd.com/new/login.aspx",
        "home": "https://www.jd.com",
        "cookie_hint": "pt_key / pt_pin",
        "note": "商品、价格检索",
    },
    "qidian": {
        # ★ 2026-12-07：★ 起点的二维码在**微信 qrconnect iframe** 里
        "login_extra": {"method": "official_api", "wait": 1000},
        "name": "起点中文网",
        "login_url": "https://passport.qidian.com",
        "home": "https://www.qidian.com",
        "cookie_hint": "qduid / QDGS",
        "note": "小说榜单、作品信息检索",
    },
    "meituan": {
        # ★ 2026-12-07：★ 美团首页没有登录入口；★ passport.meituan.com 在 headless 下
        #   **整页空白**（★ 实测 0 元素）→ ★ 改用 i.meituan.com 的扫码登录页
        # ★ 2026-12-07：★ 实测：★ passport.meituan.com 已 404（★ 域名已下线），
        #   现在的网页版登录入口是 **e.meituan.com** → ★ 自动跳
        #   ecom.meituan.com/bizaccount/login.html（★ 实测二维码可解码）
        "login_extra": {"url": "https://e.meituan.com/", "clicks": ["扫码登录", "美团APP扫码登录"],
                     "wait": 3500,
                     "qr_selectors": [".qrcode", ".qr-code", "[class*=qrcode]", "[class*=QRcode]"]},
        "name": "美团",
        "login_url": "https://www.meituan.com",
        "home": "https://www.meituan.com",
        "cookie_hint": "token / mtUserId",
        "note": "本地生活、商家信息检索",
    },
    "guanfang": {
        "name": "官方号/公众号",
        "login_url": "https://mp.weixin.qq.com",
        "home": "https://mp.weixin.qq.com",
        "cookie_hint": "sessionid",
        "note": "与微信公众平台同源",
    },
}


# ────────────────────────────────────────────── .env 读写

def env_path() -> Path:
    return hub_paths.ENV_FILE


def _read_env_text() -> str:
    p = env_path()
    if not p.is_file():
        return ""
    return p.read_text(encoding="utf-8", errors="replace")


def _write_env_text(text: str) -> None:
    p = env_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    try:
        # ★ 凭据文件必须是 600（只有本人可读）
        os.chmod(p, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass


def _parse_env(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("export "):
            s = s[7:].strip()
        if "=" not in s:
            continue
        k, v = s.split("=", 1)
        k = k.strip()
        v = v.strip()
        # 去掉可能的引号
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        out[k] = v
    return out


def _format_env(items: dict[str, str], *, order: list[str] | None = None) -> str:
    lines: list[str] = []
    keys = order if order else sorted(items.keys())
    for k in keys:
        if k in items:
            lines.append(f"{k}={items[k]}")
    # 其余（不在 order 里的）也带上
    for k in sorted(items.keys()):
        if order and k not in order:
            lines.append(f"{k}={items[k]}")
    return "\n".join(lines) + "\n"


#: 旧命名的模型密钥（没有 APIKEY_ 前缀）
_API_KEY_SUFFIXES = ("_API_KEY", "_APIKEY", "_KEY")


def _looks_like_api_key(key: str) -> bool:
    """判断这个 env 键是不是模型 API 密钥（兼容旧命名）。"""
    k = (key or "").upper()
    if k.startswith(PREFIX_COOKIE) or k.startswith(PREFIX_API):
        return False
    return k.endswith(_API_KEY_SUFFIXES) or k in (
        "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "DEEPSEEK_API_KEY")


def get_env_all() -> dict[str, str]:
    """读出 ``data/.env`` 全部键值（★ 含密钥，调用方要小心）。"""
    with _LOCK:
        return _parse_env(_read_env_text())


def set_env_value(key: str, value: str) -> None:
    """写一个键到 ``data/.env``（保留其它键与顺序）。"""
    with _LOCK:
        text = _read_env_text()
        items = _parse_env(text)
        order = list(items.keys())
        items[key] = value
        _write_env_text(_format_env(items, order=order))


def delete_env_value(key: str) -> bool:
    with _LOCK:
        text = _read_env_text()
        items = _parse_env(text)
        if key not in items:
            return False
        del items[key]
        _write_env_text(_format_env(items))
        return True


# ────────────────────────────────────────────── 凭据 API

def credential_key(kind: str, name: str) -> str:
    """``('cookie','xhs')`` → ``COOKIE_XHS``；``('api','minimax')`` → ``APIKEY_MINIMAX``。"""
    k = (kind or "").strip().lower()
    n = re.sub(r"[^A-Za-z0-9]+", "_", (name or "").strip()).upper().strip("_")
    if not n:
        raise ValueError("凭据名不能为空")
    if k in ("cookie", "cookies"):
        return PREFIX_COOKIE + n
    if k in ("api", "apikey", "key"):
        return PREFIX_API + n
    if k in ("cloud", "storage", "drive"):
        return PREFIX_CLOUD + n
    raise ValueError(f"未知的凭据类型：{kind}")


def get_credential(kind: str, name: str, default: str = "") -> str:
    """取一个凭据的值。

    ★ 兼容旧数据：``travel.xhs_cookie`` 还在 ``hub_settings`` 里时会读它
      （首次读取后自动迁移到 .env）。
    """
    key = credential_key(kind, name)
    val = get_env_all().get(key, "")
    if val:
        return val
    # ★ 兼容：出行模块的小红书 cookie 旧位置
    if kind in ("cookie", "cookies") and name.lower() == "xhs":
        row = db.query_one(
            "SELECT value FROM hub_settings WHERE key='travel.xhs_cookie'")
        if row and row["value"]:
            old = row["value"].strip()
            # 旧值可能是 JSON 字符串
            if old.startswith('"') and old.endswith('"'):
                try:
                    old = json.loads(old)
                except (TypeError, ValueError):
                    pass
            if old:
                set_credential(kind, name, old)
                return old
    return default


def set_credential(kind: str, name: str, value: str) -> str:
    """保存一个凭据。返回存储键。"""
    key = credential_key(kind, name)
    set_env_value(key, value or "")
    return key


def delete_credential(kind: str, name: str) -> bool:
    key = credential_key(kind, name)
    ok = delete_env_value(key)
    # 顺带清旧位置的
    if kind in ("cookie", "cookies") and name.lower() == "xhs":
        try:
            db.set_setting("travel.xhs_cookie", "")
        except Exception:  # noqa: BLE001
            pass
    return ok


def get_site_cookie(site: str, default: str = "") -> str:
    """★ 给各模块用：小红书/微博/… 的 cookie。"""
    return get_credential("cookie", site, default)


def list_credentials() -> list[dict[str, Any]]:
    """列出全部凭据（★ **不含明文**，只给长度和来源）。"""
    items = get_env_all()
    out: list[dict[str, Any]] = []
    for k, v in sorted(items.items()):
        if k.startswith(PREFIX_COOKIE):
            kind, name = "cookie", k[len(PREFIX_COOKIE):]
            out.append({
                "kind": kind, "name": name, "key": k,
                "label": SITES.get(name.lower(), {}).get("name", name),
                "has_value": bool(v), "length": len(v),
                "source": "env",
            })
        elif k.startswith(PREFIX_API):
            kind, name = "api", k[len(PREFIX_API):]
            out.append({
                "kind": kind, "name": name, "key": k, "label": name,
                "has_value": bool(v), "length": len(v), "source": "env",
            })
        elif _looks_like_api_key(k):
            # ★ 兼容**旧的模型密钥命名**（没有 APIKEY_ 前缀）：
            #   MINIMAX_API_KEY / MINIMAX_CN_API_KEY / BAILIAN_API_KEY …
            #   → 否则「模型 API 密钥」区会是空的，用户以为没配。
            out.append({
                "kind": "api", "name": k, "key": k, "label": k,
                "has_value": bool(v), "length": len(v), "source": "env",
            })
    # 旧的（还在 hub_settings 里的）
    try:
        row = db.query_one(
            "SELECT value FROM hub_settings WHERE key='travel.xhs_cookie'")
        # ★ db.set_setting 用 json.dumps 存值 → 空值存的是 '""'（长度 2），
        #   直接判 len>0 会把「已清空」误报成「有值」。
        #   → 解 JSON 后再判。
        if row:
            raw = str(row["value"] or "").strip()
            if raw and raw not in ('""', "null", "None", "''"):
                try:
                    decoded = json.loads(raw)
                except (TypeError, ValueError):
                    decoded = raw
                if decoded:
                    out.append({
                        "kind": "cookie", "name": "XHS",
                        "key": "travel.xhs_cookie",
                        "label": "小红书", "has_value": True,
                        "length": len(str(decoded)),
                        "source": "legacy_settings",
                    })
    except Exception:  # noqa: BLE001
        pass
    return out


def clear_all(kind: str | None = None) -> dict[str, Any]:
    """一键清除登录信息（★ 可按类型清：cookie / api / 全部）。

    ★ 「清除登录信息」默认只清 **cookie**（网站登录态），
      模型 API 密钥是另一回事 —— 要单独清，避免误删要钱的配置。
    """
    removed: list[str] = []
    with _LOCK:
        items = _parse_env(_read_env_text())
        keep: dict[str, str] = {}
        for k, v in items.items():
            hit = False
            if kind in (None, "", "all"):
                hit = k.startswith(PREFIX_COOKIE) or k.startswith(PREFIX_API)
            elif kind in ("cookie", "cookies"):
                hit = k.startswith(PREFIX_COOKIE)
            elif kind in ("api", "apikey", "key"):
                # ★ 兼容旧命名（MINIMAX_API_KEY 等）——不然「清除模型密钥」清不掉
                hit = k.startswith(PREFIX_API) or _looks_like_api_key(k)
            if hit:
                removed.append(k)
            else:
                keep[k] = v
        _write_env_text(_format_env(keep))
    # 旧的
    if kind in (None, "", "all", "cookie", "cookies"):
        try:
            db.set_setting("travel.xhs_cookie", "")
        except Exception:  # noqa: BLE001
            pass
    return {"ok": True, "removed": removed, "count": len(removed)}


def site_status() -> list[dict[str, Any]]:
    """各站点的登录状态（给设置页画列表）。"""
    out = []
    for key, meta in SITES.items():
        ck = get_credential("cookie", key)
        out.append({
            "key": key,
            "name": meta.get("name", key),
            "login_url": meta.get("login_url", ""),
            "cookie_hint": meta.get("cookie_hint", ""),
            "note": meta.get("note", ""),
            "logged_in": bool(ck),
            "cookie_length": len(ck),
        })
    return out
