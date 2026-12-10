# -*- coding: utf-8 -*-
"""★ 云备份：存储适配层（★ 2026-12-10）★ ★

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

#: 默认远端目录
DEFAULT_REMOTE_DIR = "/AI-Hub-备份"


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


def list_backends() -> list:
    """列出可用的后端（已配置的才算可用）"""
    out = []
    alist_url = _cred("alist_url")
    if alist_url:
        out.append({"id": "alist", "label": "AList 聚合",
                    "hint": "一次挂载百度/阿里/夸克等所有网盘",
                    "configured": bool(_cred("alist_token")),
                    "base": alist_url})
    dav_url = _cred("webdav_url")
    if dav_url:
        out.append({"id": "webdav", "label": "WebDAV",
                    "hint": "坚果云 / Nextcloud / NAS",
                    "configured": bool(_cred("webdav_user")),
                    "base": dav_url})
    local_dir = _cred("local_dir")
    if local_dir:
        out.append({"id": "local", "label": "本地目录 / NAS",
                    "hint": "挂载点或外置盘",
                    "configured": True, "base": local_dir})
    s3_ep = _cred("s3_endpoint")
    if s3_ep:
        out.append({"id": "s3", "label": "S3 兼容", "hint": "对象存储（预留）",
                    "configured": bool(_cred("s3_access_key")), "base": s3_ep})
    return out


def configure(backend: str, params: dict) -> dict:
    """配置一个后端（凭据写 credentials，不回显明文）"""
    p = params or {}
    if backend == "alist":
        _set_cred("alist_url", str(p.get("url") or "").rstrip("/"))
        if p.get("token"):
            _set_cred("alist_token", str(p["token"]))
        if p.get("password"):
            _set_cred("alist_password", str(p["password"]))
        _set_cred("alist_username", str(p.get("username") or ""))
    elif backend == "webdav":
        _set_cred("webdav_url", str(p.get("url") or "").rstrip("/"))
        _set_cred("webdav_user", str(p.get("username") or ""))
        if p.get("password"):
            _set_cred("webdav_password", str(p["password"]))
    elif backend == "local":
        _set_cred("local_dir", str(p.get("path") or ""))
    elif backend == "s3":
        _set_cred("s3_endpoint", str(p.get("endpoint") or ""))
        _set_cred("s3_bucket", str(p.get("bucket") or ""))
        _set_cred("s3_access_key", str(p.get("access_key") or ""))
        _set_cred("s3_secret_key", str(p.get("secret_key") or ""))
    else:
        raise ValueError(f"未知后端：{backend}")
    return {"ok": True, "backend": backend, "backends": list_backends()}


def probe(backend: str) -> dict:
    """测一下能不能连通（顺便列出远端目录）"""
    try:
        if backend == "alist":
            return _alist_list(DEFAULT_REMOTE_DIR)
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
    """用用户名密码换 token（token 过期时自动重登）"""
    if _cred("alist_token"):
        return True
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
    except Exception:
        pass
    return False


def _alist_call(path: str, payload: dict) -> dict:
    url = _cred("alist_url")
    if not url:
        return {"code": 500, "message": "没配 AList 地址"}
    req = urllib.request.Request(url + path, data=json.dumps(payload).encode(), method="POST")
    for k, v in _alist_headers().items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:200]
        return {"code": e.code, "message": body}
    except Exception as e:  # noqa: BLE001
        return {"code": 500, "message": f"{type(e).__name__}: {str(e)[:160]}"}


def _alist_list(path: str) -> dict:
    if not _alist_login():
        return {"ok": False, "error": "AList 未登录（配 token 或用户名密码）"}
    d = _alist_call("/api/fs/list", {"path": path, "password": "", "page": 1, "per_page": 50})
    if d.get("code") != 200:
        return {"ok": False, "error": str(d.get("message") or "")[:200]}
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
    except Exception as e:  # noqa: BLE401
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
    """AList 上传（/api/fs/put）"""
    if not _alist_login():
        return {"ok": False, "error": "AList 未登录"}
    url = _cred("alist_url")
    target = DEFAULT_REMOTE_DIR.rstrip("/") + "/" + name
    _alist_call("/api/fs/mkdir", {"path": DEFAULT_REMOTE_DIR.rstrip("/")})
    size = lp.stat().st_size
    req = urllib.request.Request(url + "/api/fs/put", data=lp.read_bytes(), method="POST")
    req.add_header("File-Path", urllib.parse.quote(target, safe=""))
    req.add_header("As-Task", "false")
    req.add_header("Content-Type", "application/octet-stream")
    tok = _cred("alist_token")
    if tok:
        req.add_header("Authorization", tok)
    try:
        with urllib.request.urlopen(req, timeout=3600) as r:
            body = r.read().decode("utf-8", "replace")
        d = json.loads(body) if body.strip().startswith("{") else {}
        if d.get("code") == 200:
            return {"ok": True, "remote": target, "size": size}
        return {"ok": False, "error": str(d.get("message") or body)[:200]}
    except urllib.error.HTTPError as e:
        return {"ok": False, "error": f"HTTP {e.code}"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:150]}"}


# ------------------------------------------------------------------ 下载

def download(backend: str, remote_name: str, dest: str) -> dict:
    """从云端下载一个文件到本地"""
    dest_p = Path(dest)
    dest_p.parent.mkdir(parents=True, exist_ok=True)
    if backend == "local":
        root = _cred("local_dir")
        src = Path(root) / DEFAULT_REMOTE_DIR.lstrip("/") / remote_name
        if not src.is_file():
            return {"ok": False, "error": f"远端没有这个文件：{remote_name}"}
        shutil.copy2(src, dest_p)
        return {"ok": True, "path": str(dest_p), "size": dest_p.stat().st_size}
    if backend == "webdav":
        base = _cred("webdav_url")
        url = base + DEFAULT_REMOTE_DIR.rstrip("/") + "/" + urllib.parse.quote(remote_name)
        req = urllib.request.Request(url, method="GET")
    for k, v in _dav_headers().items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=3600) as r:
            data = r.read()
        dest_p.write_bytes(data)
        return {"ok": True, "path": str(dest_p), "size": len(data)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:150]}"}
    if backend == "alist":
        return {"ok": False, "error": "AList 下载待接（可用 WebDAV 通道）"}
    return {"ok": False, "error": f"未知后端：{backend}"}


def list_files(backend: str) -> dict:
    """列出云端备份文件"""
    if backend == "alist":
        return _alist_list(DEFAULT_REMOTE_DIR)
    if backend == "webdav":
        return _webdav_list(DEFAULT_REMOTE_DIR)
    if backend == "local":
        return _local_list(DEFAULT_REMOTE_DIR)
    return {"ok": False, "error": f"未知后端：{backend}"}
