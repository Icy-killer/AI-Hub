# -*- coding: utf-8 -*-
"""★ 云备份：存储适配层（★ 2026-12-10）★★ ★

★★ ★★ 设计 ★ ★
------------------
★★ ★ ★ 用户的网盘**会过期**（★ ★ ★ 阿里云盘 OAuth token 失效就是活例子）★★ ★ ★
★★ ★ ★ 所以工作台**不能**绑死某一个网盘，★★ ★ ★
★★ ★ ★ ⇒ ★ ★ ★ ★ ★ 做成**适配层**：★★ ★ ★ ★ ★
★★ ★ ★ · alist   —— ★ ★ ★ AList 聚合（★ ★ ★ 用户本机已有，★★ ★ ★ ★ ★ 一次挂载所有网盘）★★ ★ ★ ★ ★
★★ ★ ★ · webdav  —— ★ ★ ★ 任意 WebDAV（★ ★ ★ 坚果云 / Nextcloud / NAS）★★ ★ ★ ★ ★
★★ ★ ★ · local   —— ★ ★ ★ 本地目录（★ ★ ★ NAS 挂载点 / 外置盘）★★ ★ ★ ★ ★
★★ ★ ★ · s3      —— ★ ★ ★ S3 兼容（★ ★ ★ 预留）★★ ★ ★ ★ ★
"""
from __future__ import annotations

import json
import shutil
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from hub import credentials as CR

#: 默认远端目录（★ ★ ★ **相对某个已挂载的存储**，★ ★ ★ 不是 AList 根目录）★★ ★
DEFAULT_REMOTE_DIR = "/AI-Hub-备份"

#: ★ ★ ★ AList 的路径必须落在某个**已挂载存储**下面，★★ ★ ★
#: ★ ★ ★ 否则一律报 ``failed get storage: storage not found``。★★ ★ ★
#: ★ ★ ★ 所以真正用的是「<挂载点>/AI-Hub-备份」。★ ★ ★
DEFAULT_REMOTE_SUBDIR = "AI-Hub-备份"

#: ★ ★ ★ AList 单次上传分片大小（★ ★ ★ 网盘驱动对大文件更稳，★ ★ ★ 默认 4MB）★★ ★
CHUNK_SIZE = 4 * 1024 * 1024

#: ★ AList 上传时读写的块大小（★ ★ ★ 避免一次性把整个文件塞进内存）★★ ★
READ_BLOCK = 1024 * 1024


def _cred(name: str, default: str = "") -> str:
    try:
        return CR.get_credential("cloud", name, default)
    except Exception:
        return default


def _set_cred(name: str, value: str) -> None:
    try:
        CR.set_credential("cloud", name, value or "")
    except Exception:
        pass


def _del_cred(name: str) -> None:
    try:
        CR.delete_credential("cloud", name)
    except Exception:
        pass


# ═══════════════════════════════════════════════════════ 后端清单

def _alist_storages() -> list:
    """★ 列出 AList 的存储（★ ★ ★ 管理员 token 才看得到）★★ ★

    ★ ★ ★ 注意：★ ★ ★ ``/api/admin/storage/list`` 是 **GET** 路由，★★ ★ ★
    ★ ★ ★ 用 POST 调会撞到 404（★ ★ ★ 返回 HTML）。★★ ★ ★
    """
    d = _alist_call_get("/api/admin/storage/list")
    if d.get("code") != 200:
        return []
    out = []
    for s in (d.get("data") or {}).get("content") or []:
        if s.get("disabled"):
            continue
        st = str(s.get("status") or "")
        ok = (st == "work")
        out.append({"mount_path": s.get("mount_path") or "/",
                    "driver": s.get("driver") or "",
                    "status": st, "work": ok})
    return out


def _alist_remote_dir() -> str:
    """★ ★ ★ 算出「真正能用的」远端目录 ★ ★ ★

    ★ ★ ★ AList 的所有路径都必须落在某个**已挂载存储**下面，★★ ★ ★
    ★ ★ ★ 根目录 ``/AI-Hub-备份`` 会报 ``storage not found``。★★ ★ ★
    ★ ★ ★ ⇒ ★ ★ ★ 这里挑一个**状态正常**的存储挂载点，★★ ★ ★
    ★ ★ ★ ★ ★ 拼成 ``<挂载点>/AI-Hub-备份``。★★ ★ ★
    ★ ★ ★ 优先用用户自己指定的（``CLOUD_ALIST_DIR``），★ ★ ★ ★ ★ 否则自动选。★★ ★ ★
    """
    custom = _cred("alist_dir").strip()
    if custom:
        return custom if custom.startswith("/") else "/" + custom
    for st in _alist_storages():
        if st.get("work"):
            mp = st["mount_path"].rstrip("/")
            return f"{mp}/{DEFAULT_REMOTE_SUBDIR}"
    # ★ ★ ★ 全都坏了：★ ★ ★ 还是给个默认，★ ★ ★ 让上层报真实错误 ★ ★ ★
    return DEFAULT_REMOTE_DIR


def _alist_mkdir(path: str) -> None:
    """★ 在远端建目录（★ ★ ★ 忽略「已存在」★ ★ ★）"""
    if not path or path == "/":
        return
    parent = path.rstrip("/").rsplit("/", 1)[0]
    if parent and parent != "/":
        _alist_call("/api/fs/mkdir", {"path": parent})
    _alist_call("/api/fs/mkdir", {"path": path})


def list_backends() -> list:
    """列出可用的后端（已配置的才算可用）

    ★ ★ ★ 注意：★ ★ ★ 以前这里是「没配地址就不出现在列表里」，
    ★ ★ ★ 导致用户在设置页**看不到任何可选项**（★ ★ ★ 没法第一次配置）★★ ★ ★
    ★ ★ ★ ⇒ ★ ★ ★ 现在**永远列出全部后端**，用 configured 标记是否配好。★ ★ ★
    """
    alist_url = _cred("alist_url")
    dav_url = _cred("webdav_url")
    local_dir = _cred("local_dir")
    s3_ep = _cred("s3_endpoint")
    return [
        {"id": "alist", "label": "AList 聚合",
         "hint": "一次挂载百度/阿里/夸克等所有网盘",
         "configured": bool(alist_url and _cred("alist_token")),
         "base": alist_url},
        {"id": "webdav", "label": "WebDAV",
         "hint": "坚果云 / Nextcloud / NAS",
         "configured": bool(dav_url and _cred("webdav_user")),
         "base": dav_url},
        {"id": "local", "label": "本地目录 / NAS",
         "hint": "挂载点或外置盘",
         "configured": bool(local_dir),
         "base": local_dir},
        {"id": "s3", "label": "S3 兼容", "hint": "对象存储（预留）",
         "configured": bool(s3_ep and _cred("s3_access_key")),
         "base": s3_ep},
    ]


def get_config(backend: str) -> dict:
    """★ 回显配置（★ **不回显密码/token 明文**，★ 只回显「有没有」）★★ ★"""
    if backend == "alist":
        return {
            "url": _cred("alist_url"),
            "username": _cred("alist_username"),
            "token": "",
            "password": "",
            "dir": _cred("alist_dir"),
            "has_token": bool(_cred("alist_token")),
            "has_password": bool(_cred("alist_password")),
        }
    if backend == "webdav":
        return {
            "url": _cred("webdav_url"),
            "username": _cred("webdav_user"),
            "password": "",
            "has_password": bool(_cred("webdav_password")),
        }
    if backend == "local":
        return {"path": _cred("local_dir")}
    if backend == "s3":
        return {
            "endpoint": _cred("s3_endpoint"),
            "bucket": _cred("s3_bucket"),
            "access_key": "",
            "secret_key": "",
            "has_secret": bool(_cred("s3_secret_key")),
        }
    return {}


def configure(backend: str, params: dict) -> dict:
    """配置一个后端（凭据写 credentials，不回显明文）"""
    p = params or {}
    if backend == "alist":
        url = str(p.get("url") or "").strip().rstrip("/")
        if url:
            _set_cred("alist_url", url)
        # ★ 用户名/密码：★ 传了就更新，★ 没传就**保留原值**（★ 前端不回显密码，★
        # ★ ★ ★ 空提交不能把密码擦掉）★★ ★ ★
        if p.get("username"):
            _set_cred("alist_username", str(p["username"]).strip())
        if p.get("password"):
            _set_cred("alist_password", str(p["password"]))
        if p.get("token"):
            _set_cred("alist_token", str(p["token"]).strip())
        # ★ ★ ★ 远端目录（★ ★ ★ 必须落在某个已挂载存储下面，★ ★ ★
        # ★ ★ ★ ★ ★ 留空 = 自动挑一个状态正常的挂载点）★★ ★ ★
        if "dir" in p:
            _set_cred("alist_dir", str(p.get("dir") or "").strip())
    elif backend == "webdav":
        url = str(p.get("url") or "").strip().rstrip("/")
        if url:
            _set_cred("webdav_url", url)
        if p.get("username"):
            _set_cred("webdav_user", str(p["username"]).strip())
        if p.get("password"):
            _set_cred("webdav_password", str(p["password"]))
    elif backend == "local":
        path = str(p.get("path") or "").strip()
        if path:
            _set_cred("local_dir", path)
    elif backend == "s3":
        for k, name in (("endpoint", "s3_endpoint"), ("bucket", "s3_bucket"),
                        ("access_key", "s3_access_key"), ("secret_key", "s3_secret_key")):
            if p.get(k):
                _set_cred(name, str(p[k]).strip())
    else:
        raise ValueError(f"未知后端：{backend}")
    return {"ok": True, "backend": backend, "backends": list_backends(),
            "config": get_config(backend)}


def probe(backend: str) -> dict:
    """测一下能不能连通（顺便列出远端目录）"""
    try:
        if backend == "alist":
            return _alist_list(_alist_remote_dir())
        if backend == "webdav":
            return _webdav_list(DEFAULT_REMOTE_DIR)
        if backend == "local":
            return _local_list(DEFAULT_REMOTE_DIR)
        if backend == "s3":
            return {"ok": False, "error": "S3 后端还没接"}
        return {"ok": False, "error": f"未知后端：{backend}"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:200]}"}


# ------------------------------------------------------------------ AList

def _alist_headers() -> dict:
    h = {"Content-Type": "application/json"}
    tok = _cred("alist_token")
    if tok:
        h["Authorization"] = tok
    return h


def _alist_login() -> bool:
    """用用户名密码换 token（token 过期时自动重登）

    ★ ★ ★ 2026-12-10 修：★ ★ ★
    ★ ★ ★ 原来只在 token **为空**时才登录。★ ★ ★
    ★ ★ ★ 但 AList 的 token 有 48 小时有效期，★ ★ ★
    ★ ★ ★ 过期后 token 还在文件里 ⇒ 每次调用都 401，★ ★ ★
    ★ ★ ★ 而 `_alist_login()` 看到 token 非空就返回 True，★ ★ ★
    ★ ★ ★ ⇒ **永远重登不了**（★ ★ ★ 这是「token is invalidated」的真正原因）★★ ★ ★
    ★ ★ ★ ⇒ ★ ★ ★ 现在：★ ★ ★ 401 时强制清掉 token 再重登。★ ★ ★
    """
    if _cred("alist_token"):
        return True
    return _alist_do_login()


def _alist_do_login() -> bool:
    """★ ★ ★ 真正跑一次登录（★ ★ ★ 用用户名密码换 token）★★ ★"""
    url = _cred("alist_url")
    user = _cred("alist_username")
    pw = _cred("alist_password")
    if not (url and user and pw):
        return False
    body = json.dumps({"username": user, "password": pw}).encode()
    req = urllib.request.Request(url + "/api/auth/login", data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            d = json.loads(r.read())
        tok = (d.get("data") or {}).get("token") or ""
        if tok:
            _set_cred("alist_token", tok)
            return True
    except urllib.error.HTTPError as e:
        body_txt = e.read().decode("utf-8", "replace")[:200]
        print(f"[cloud_backup] AList 登录失败 HTTP {e.code}: {body_txt}")
    except Exception as e:  # noqa: BLE001
        print(f"[cloud_backup] AList 登录异常：{type(e).__name__}: {str(e)[:120]}")
    return False


def _alist_call_get(path: str) -> dict:
    """★ ★ ★ 调 AList 的 **GET** JSON 接口（★ ★ ★ token 失效同样自动重登）★★ ★"""
    url = _cred("alist_url")
    if not url:
        return {"code": 500, "message": "没配 AList 地址"}
    req = urllib.request.Request(url + path, method="GET")
    for k, v in _alist_headers().items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return {"code": e.code, "message": e.read().decode("utf-8", "replace")[:200]}
    except Exception as e:  # noqa: BLE001
        return {"code": 500, "message": f"{type(e).__name__}: {str(e)[:160]}"}
    try:
        d = json.loads(raw)
    except Exception:  # noqa: BLE001
        return {"code": 500, "message": raw[:200]}
    if d.get("code") == 401:
        _del_cred("alist_token")
        if _alist_do_login():
            return _alist_call_get(path)
    return d


def _alist_call(path: str, payload: dict, *, retry_auth: bool = True) -> dict:
    """★ ★ ★ 调 AList 的 JSON API（★ ★ ★ token 失效自动重登一次）★★ ★

    ★ ★ ★ ★ 2026-12-10 修（★ ★ ★ 关键坑）：★★ ★ ★
    ★ ★ ★ AList 对「token 失效」返回的是 **HTTP 200** + body 里的
    ★ ★ ★ ``{"code":401,"message":"token is invalidated"}`` ★ ★ ★
    ★ ★ ★ ⇒ ★ ★ ★ **不是** HTTP 401 状态码！★★ ★ ★
    ★ ★ ★ ⇒ ★ ★ ★ 只在 HTTPError 里判 401 是**永远等不到**的，★★ ★ ★
    ★ ★ ★ ★ ★ token 过期 ⇒ 每次调用都失败，★ ★ ★ ★ ★ 而且**永远重登不了**。★★ ★ ★
    ★ ★ ★ ⇒ ★ ★ ★ 现在**两条路都判**：★ ★ ★ ★ ★ HTTP 401（保险）★★ ★ ★
    ★ ★ ★ ★ ★ + body 里的 code=401（★ ★ ★ 真正会走到的那条路）★★ ★ ★
    """
    url = _cred("alist_url")
    if not url:
        return {"code": 500, "message": "没配 AList 地址"}
    req = urllib.request.Request(url + path, data=json.dumps(payload).encode(), method="POST")
    for k, v in _alist_headers().items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")[:200]
        # ★ ★ ★ HTTP 401（★ ★ ★ 保险路径）★★ ★
        if e.code == 401 and retry_auth:
            print("[cloud_backup] AList token 失效(HTTP401)，重新登录后重试")
            _del_cred("alist_token")
            if _alist_do_login():
                return _alist_call(path, payload, retry_auth=False)
        return {"code": e.code, "message": raw}
    except Exception as e:  # noqa: BLE001
        return {"code": 500, "message": f"{type(e).__name__}: {str(e)[:160]}"}

    try:
        d = json.loads(raw)
    except Exception:  # noqa: BLE001
        return {"code": 500, "message": raw[:200]}
    # ★ ★ ★ body 里的 code=401（★ ★ ★ AList 的真实失效姿势）★★ ★
    if d.get("code") == 401 and retry_auth:
        print("[cloud_backup] AList token 失效(body401)，重新登录后重试")
        _del_cred("alist_token")
        if _alist_do_login():
            return _alist_call(path, payload, retry_auth=False)
    return d


def _alist_list(path: str) -> dict:
    if not _alist_login():
        return {"ok": False, "error": "AList 未登录（配 token 或用户名密码）"}
    d = _alist_call("/api/fs/list", {"path": path, "password": "", "page": 1, "per_page": 100})
    if d.get("code") != 200:
        msg = str(d.get("message") or "")
        # ★ 目录不存在：★ 当成「空目录」而不是报错（★ ★ ★ 第一次备份时还没建目录）★★ ★
        if "not found" in msg.lower() or "object not found" in msg.lower():
            return {"ok": True, "path": path, "items": []}
        return {"ok": False, "error": msg[:200]}
    content = (d.get("data") or {}).get("content") or []
    items = [{"name": c.get("name"), "size": c.get("size"),
              "is_dir": bool(c.get("is_dir")),
              "modified": c.get("modified")} for c in content]
    return {"ok": True, "path": path, "items": items}


# ------------------------------------------------------------------ WebDAV

def _dav_headers() -> dict:
    h = {}
    user = _cred("webdav_user")
    pw = _cred("webdav_password")
    if user:
        import base64
        tok = base64.b64encode(f"{user}:{pw}".encode()).decode()
        h["Authorization"] = "Basic " + tok
    return h


def _webdav_list(path: str) -> dict:
    base = _cred("webdav_url")
    if not base:
        return {"ok": False, "error": "没配 WebDAV 地址"}
    url = base + path
    req = urllib.request.Request(url, method="PROPFIND")
    req.add_header("Depth", "1")
    for k, v in _dav_headers().items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return {"ok": False, "error": f"HTTP {e.code}"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:120]}"}
    import re
    items = []
    last = urllib.parse.unquote(path.rstrip("/").split("/")[-1])
    for m in re.finditer(r"<[A-Za-z]*:?href>([^<]+)</[A-Za-z]*:?href>", body):
        href = m.group(1)
        name = urllib.parse.unquote(href.rstrip("/").split("/")[-1])
        if name and name != last:
            items.append({"name": name})
    return {"ok": True, "path": path, "items": items}


# ------------------------------------------------------------------ 本地

def _local_list(path: str) -> dict:
    root = _cred("local_dir")
    if not root:
        return {"ok": False, "error": "没配本地目录"}
    p = Path(root) / path.lstrip("/")
    if not p.exists():
        p.mkdir(parents=True, exist_ok=True)
    items = []
    try:
        for c in sorted(p.iterdir()):
            items.append({"name": c.name,
                          "size": c.stat().st_size if c.is_file() else 0,
                          "is_dir": c.is_dir(),
                          "modified": c.stat().st_mtime})
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)[:160]}
    return {"ok": True, "path": path, "items": items}


# ------------------------------------------------------------------ 上传

def upload(backend: str, local_path: str, remote_name: str = "") -> dict:
    """上传一个本地文件到云端"""
    lp = Path(local_path)
    if not lp.is_file():
        return {"ok": False, "error": f"本地文件不存在：{local_path}"}
    name = remote_name or lp.name
    if backend == "alist":
        return _alist_upload(lp, name)
    if backend == "webdav":
        return _webdav_upload(lp, name)
    if backend == "local":
        return _local_upload(lp, name)
    return {"ok": False, "error": f"未知后端：{backend}"}


def _local_upload(lp: Path, name: str) -> dict:
    root = _cred("local_dir")
    if not root:
        return {"ok": False, "error": "没配本地目录"}
    d = Path(root) / DEFAULT_REMOTE_DIR.lstrip("/")
    d.mkdir(parents=True, exist_ok=True)
    dst = d / name
    shutil.copy2(lp, dst)
    return {"ok": True, "remote": str(dst), "size": dst.stat().st_size}


def _webdav_upload(lp: Path, name: str) -> dict:
    base = _cred("webdav_url")
    if not base:
        return {"ok": False, "error": "没配 WebDAV 地址"}
    d = base + DEFAULT_REMOTE_DIR
    req = urllib.request.Request(d, method="MKCOL")
    for k, v in _dav_headers().items():
        req.add_header(k, v)
    try:
        urllib.request.urlopen(req, timeout=30)
    except Exception:
        pass
    url = d.rstrip("/") + "/" + urllib.parse.quote(name)
    req = urllib.request.Request(url, data=lp.read_bytes(), method="PUT")
    req.add_header("Content-Type", "application/octet-stream")
    for k, v in _dav_headers().items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=3600) as r:
            return {"ok": True, "remote": url, "status": r.status}
    except urllib.error.HTTPError as e:
        return {"ok": False, "error": f"HTTP {e.code}"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:150]}"}


def _alist_upload(lp: Path, name: str) -> dict:
    """★ ★ ★ AList 上传（PUT /api/fs/put）★★ ★

    ★ ★ ★ ★ 2026-12-10 修（★ ★ ★ 两个真 bug）：★★ ★ ★
    ★ ★ ★ ① **方法是 POST** ⇒ ★ ★ ★ AList v3.66 的上传路由是
    ★ ★ ★    ``g.PUT("/put", ...)`` ★ ★ ★ ⇒ ★ ★ ★ 用 POST 会撞到前端页面
    ★ ★ ★    （返回 **HTML**，★ ★ ★ 而不是一个 JSON 错误码）★★ ★ ★
    ★ ★ ★    ⇒ ★ ★ ★ 改成 **PUT** ★ ★ ★
    ★ ★ ★ ② ``lp.read_bytes()`` ★ ★ ★ **整个文件一次性读进内存**。
    ★ ★ ★    备份包动辄几百 MB ⇒ 内存爆掉 / Broken pipe。★★ ★ ★
    ★ ★ ★    ⇒ ★ ★ ★ 改成分块产出（★ ★ ★ Content-Length 照给总长）★★ ★ ★
    """
    if not _alist_login():
        return {"ok": False, "error": "AList 未登录（配 token 或用户名密码）"}
    url = _cred("alist_url")
    if not url:
        return {"ok": False, "error": "没配 AList 地址"}
    target_dir = _alist_remote_dir()
    target = target_dir.rstrip("/") + "/" + name

    # ★ ★ ★ 先确保目录存在（★ ★ ★ 忽略「已存在」的错）★★ ★
    _alist_mkdir(target_dir)

    size = lp.stat().st_size

    def _body():
        """★ ★ ★ 分块产出文件内容（★ ★ ★ 避免 read_bytes 一次读满内存）★★ ★"""
        with lp.open("rb") as fh:
            while True:
                block = fh.read(READ_BLOCK)
                if not block:
                    break
                yield block

    req = urllib.request.Request(url + "/api/fs/put", data=_body(), method="PUT")
    req.add_header("File-Path", urllib.parse.quote(target, safe=""))
    req.add_header("As-Task", "false")
    req.add_header("Content-Type", "application/octet-stream")
    req.add_header("Content-Length", str(size))
    tok = _cred("alist_token")
    if tok:
        req.add_header("Authorization", tok)
    try:
        with urllib.request.urlopen(req, timeout=7200) as r:
            raw = r.read().decode("utf-8", "replace")
        # ★ ★ ★ AList 偶尔会回 HTML（★ ★ ★ 路由不对时）★★ ★ ★
        if not raw.strip().startswith("{"):
            return {"ok": False, "error": f"AList 返回非 JSON（HTTP {r.status}）：{raw[:120]}"}
        d = json.loads(raw)
        if d.get("code") == 200:
            return {"ok": True, "remote": target, "size": size}
        # ★ ★ ★ 401：★ ★ ★ token 过期，★ ★ ★ 重登后重试一次 ★ ★ ★
        if d.get("code") == 401:
            _del_cred("alist_token")
            if _alist_do_login():
                return _alist_upload(lp, name)
        return {"ok": False, "error": str(d.get("message") or raw)[:200]}
    except urllib.error.HTTPError as e:
        if e.code == 401:
            _del_cred("alist_token")
            if _alist_do_login():
                return _alist_upload(lp, name)
        return {"ok": False, "error": f"HTTP {e.code}"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:150]}"}


# ------------------------------------------------------------------ 下载

def download(backend: str, remote_name: str, dest: str) -> dict:
    """从云端下载一个文件到本地

    ★ ★ ★ 2026-12-10 修（★ ★ ★ 三个真 bug）：★★ ★ ★
    ★ ★ ★ ① AList 分支**根本没实现**（★ ★ ★ 直接返回「待接」★ ★ ★）★★ ★ ★
    ★ ★ ★ ② WebDAV 的 ``for`` 循环**缩进错位**，★ ★ ★ 跑到 if 块外面去了
    ★ ★ ★    ⇒ ★ ★ ★ 非 webdav 后端会 ``UnboundLocalError: req`` ★ ★ ★
    ★ ★ ★ ③ AList 原来想走 WebDAV 通道，★ ★ ★ 但 AList 的 WebDAV 端口没开 ★ ★ ★
    ★ ★ ★ ⇒ ★ ★ ★ 现在 AList 直接走 ``/api/fs/get``（★ ★ ★ 拿直链再流式下载）★★ ★ ★
    """
    dest_p = Path(dest)
    dest_p.parent.mkdir(parents=True, exist_ok=True)

    if backend == "local":
        root = _cred("local_dir")
        if not root:
            return {"ok": False, "error": "没配本地目录"}
        src = Path(root) / DEFAULT_REMOTE_DIR.lstrip("/") / remote_name
        if not src.is_file():
            return {"ok": False, "error": f"远端没有这个文件：{remote_name}"}
        shutil.copy2(src, dest_p)
        return {"ok": True, "path": str(dest_p), "size": dest_p.stat().st_size}

    if backend == "webdav":
        base = _cred("webdav_url")
        if not base:
            return {"ok": False, "error": "没配 WebDAV 地址"}
        url = base + DEFAULT_REMOTE_DIR.rstrip("/") + "/" + urllib.parse.quote(remote_name)
        req = urllib.request.Request(url, method="GET")
        for k, v in _dav_headers().items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=3600) as r:
                with dest_p.open("wb") as out:
                    shutil.copyfileobj(r, out, READ_BLOCK)
            return {"ok": True, "path": str(dest_p), "size": dest_p.stat().st_size}
        except urllib.error.HTTPError as e:
            return {"ok": False, "error": f"HTTP {e.code}"}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:150]}"}

    if backend == "alist":
        return _alist_download(remote_name, dest_p)

    return {"ok": False, "error": f"未知后端：{backend}"}


def _alist_download(remote_name: str, dest_p: Path) -> dict:
    """★ ★ ★ AList 下载：★ ★ ★ 先拿直链（/api/fs/get）★ ★ ★ 再流式落盘 ★ ★ ★"""
    if not _alist_login():
        return {"ok": False, "error": "AList 未登录（配 token 或用户名密码）"}
    url = _cred("alist_url")
    path = _alist_remote_dir().rstrip("/") + "/" + remote_name
    d = _alist_call("/api/fs/get", {"path": path, "password": ""})
    if d.get("code") != 200:
        return {"ok": False, "error": str(d.get("message") or "")[:200]}
    raw = (d.get("data") or {}).get("raw_url") or ""
    if not raw:
        return {"ok": False, "error": "AList 没给下载直链"}
    # ★ ★ ★ 直链是带签名的完整 URL，★ ★ ★ **不能**再 urlencode 整个 ★ ★ ★
    req = urllib.request.Request(raw, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=3600) as r:
            with dest_p.open("wb") as out:
                shutil.copyfileobj(r, out, READ_BLOCK)
        return {"ok": True, "path": str(dest_p), "size": dest_p.stat().st_size}
    except urllib.error.HTTPError as e:
        return {"ok": False, "error": f"HTTP {e.code}"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:150]}"}


# ------------------------------------------------------------------ 删除

def delete(backend: str, remote_name: str) -> dict:
    """★ ★ ★ 删除云端的一个备份文件（★ ★ ★ 2026-12-10 新增）★★ ★"""
    if backend == "alist":
        if not _alist_login():
            return {"ok": False, "error": "AList 未登录"}
        dir_path = _alist_remote_dir().rstrip("/")
        d = _alist_call("/api/fs/remove", {"dir": dir_path,
                                           "names": [remote_name]})
        if d.get("code") == 200:
            return {"ok": True, "removed": remote_name}
        return {"ok": False, "error": str(d.get("message") or "")[:200]}
    if backend == "local":
        root = _cred("local_dir")
        if not root:
            return {"ok": False, "error": "没配本地目录"}
        p = Path(root) / DEFAULT_REMOTE_DIR.lstrip("/") / remote_name
        if not p.exists():
            return {"ok": False, "error": f"远端没有这个文件：{remote_name}"}
        p.unlink()
        return {"ok": True, "removed": remote_name}
    if backend == "webdav":
        base = _cred("webdav_url")
        if not base:
            return {"ok": False, "error": "没配 WebDAV 地址"}
        url = base + DEFAULT_REMOTE_DIR.rstrip("/") + "/" + urllib.parse.quote(remote_name)
        req = urllib.request.Request(url, method="DELETE")
        for k, v in _dav_headers().items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=60):
                return {"ok": True, "removed": remote_name}
        except urllib.error.HTTPError as e:
            return {"ok": False, "error": f"HTTP {e.code}"}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:120]}"}
    return {"ok": False, "error": f"未知后端：{backend}"}


def list_files(backend: str) -> dict:
    """列出云端备份文件"""
    if backend == "alist":
        return _alist_list(_alist_remote_dir())
    if backend == "webdav":
        return _webdav_list(DEFAULT_REMOTE_DIR)
    if backend == "local":
        return _local_list(DEFAULT_REMOTE_DIR)
    return {"ok": False, "error": f"未知后端：{backend}"}
