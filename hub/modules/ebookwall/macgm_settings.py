#!/usr/bin/env python3
"""下载中心 · ★ mac-gm **账号与目录设置**（★ 工作台设置项）。

★★ 为什么要有这个
------------------
★ 之前 mac-gm 的账号写在 ``data/.env``（★ 权限 600），
★ 目录靠命令行手动跑爬虫 ⇒ ★ **用户改不了**。
★ ⇒ ★ 这一层把它变成**工作台设置项**：
  - 账号：★ 输入框 + 「保存」+「重新登录」
  - 目录：★ 「重新爬取」+ **进度显示**（★ 后台跑，★ 不阻塞 UI）

★★ ★★ 安全红线（★ 不可协商）
---------------------------
  - ★ **API 返回里绝不回显明文密码**（★ 只回显 ``••••`` + 长度）
  - ★ 密码**只写** ``data/.env``（★ 权限 600）★ **代码里绝不出现明文**
  - ★ 爬虫进程**只读**环境变量 ⇒ ★ 不把密码塞进命令行（★ ps 可见）
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hub.modules.ebookwall import paths as P          # noqa: E402

#: ★ 凭据文件（★ 与工作台的 ``data/.env`` 同一个）
ENV_FILE = P.data_dir().parent / ".env"

#: ★ 爬虫状态文件
CRAWL_STATE = P.data_dir() / "macgm_crawl_state.json"
BACKFILL_STATE = P.data_dir() / "macgm_backfill_state.json"
CATALOG = P.data_dir() / "macgm_catalog.json"

#: ★ 后台爬虫的锁（★ 只允许一个）
_crawl_lock = threading.Lock()
_crawl_thread: threading.Thread | None = None
_crawl_log: list[str] = []
_crawl_started_at: float = 0.0


# ================================================================
# ★ 凭据读写（★ 密码永不回显）
# ================================================================
def _read_env() -> dict[str, str]:
    """★ 读 ``data/.env``（★ 只取 KEY=VALUE 行）。"""
    out: dict[str, str] = {}
    if not ENV_FILE.exists():
        return out
    try:
        for line in ENV_FILE.read_text(encoding="utf-8",
                                      errors="replace").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    except Exception:      # noqa: BLE001
        pass
    return out


def _write_env(pairs: dict[str, str]) -> None:
    """★ 写 ``data/.env``（★ **保留其它行** · ★ 权限 600）。"""
    ENV_FILE.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    if ENV_FILE.exists():
        lines = ENV_FILE.read_text(encoding="utf-8",
                                   errors="replace").splitlines()
    keys = set(pairs)
    out: list[str] = []
    seen: set[str] = set()
    for line in lines:
        m = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=", line)
        if m and m.group(1) in keys:
            if m.group(1) in seen:
                continue
            seen.add(m.group(1))
            out.append(f"{m.group(1)}={pairs[m.group(1)]}")
            continue
        out.append(line)
    for k, v in pairs.items():
        if k not in seen:
            out.append(f"{k}={v}")
    ENV_FILE.write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")
    try:
        os.chmod(ENV_FILE, 0o600)
    except Exception:      # noqa: BLE001
        pass


def account_info() -> dict[str, Any]:
    """★ 账号状态（★ ★ **绝不回显明文密码**）。"""
    env = _read_env()
    user = env.get("MACGM_USER", "") or os.environ.get("MACGM_USER", "")
    pwd = env.get("MACGM_PASS", "") or os.environ.get("MACGM_PASS", "")
    return {
        "user": user,
        # ★ ★ 只回显掩码 + 长度，★ 不回显明文
        "password_masked": ("•" * min(8, len(pwd)) if pwd else ""),
        "password_len": len(pwd),
        "has_password": bool(pwd),
        "has_account": bool(user and pwd),
        "env_file": str(ENV_FILE),
        "env_exists": ENV_FILE.exists(),
        "env_perm": (oct(ENV_FILE.stat().st_mode & 0o777)
                     if ENV_FILE.exists() else ""),
    }


def save_account(user: str, password: str) -> dict[str, Any]:
    """★ 保存账号（★ 密码留空 ⇒ **不改**）。

    ★ 返回里**不含**明文密码。
    """
    user = (user or "").strip()
    password = password or ""
    env = _read_env()
    cur_user = env.get("MACGM_USER", "")
    cur_pwd = env.get("MACGM_PASS", "")
    if not user:
        user = cur_user
    if not password:
        password = cur_pwd
    if not user or not password:
        raise ValueError("★ 用户名与密码都要填（★ 或只填要改的那一项）")
    _write_env({"MACGM_USER": user, "MACGM_PASS": password})
    # ★ ★ 同步到当前进程的环境变量（★ 让后续调用能直接用）
    os.environ["MACGM_USER"] = user
    os.environ["MACGM_PASS"] = password
    return account_info()


def relogin() -> dict[str, Any]:
    """★ 「重新登录」（★ 走浏览器 + 验证码 OCR）。"""
    from hub.modules.ebookwall import netdisk as ND
    try:
        br, ok, msg = ND.login(ND.get_credentials()[0], ND.get_credentials()[1])
    except Exception as e:      # noqa: BLE001
        return {"ok": False, "message": f"★ 登录失败：{type(e).__name__}: {e}"}
    return {"ok": bool(ok), "message": msg,
            "logged_in": bool(ok)}


# ================================================================
# ★ 目录状态
# ================================================================
def catalog_status() -> dict[str, Any]:
    """★ 目录状态（★ 条数 / 分类数 / 爬取时间 / 补漏进度）。"""
    info: dict[str, Any] = {
        "catalog_file": str(CATALOG),
        "exists": CATALOG.is_file(),
        "total": 0,
        "categories": 0,
        "crawled_at": "",
        "backfill_total": 0,
        "backfill_done": 0,
        "crawl": _crawl_progress(),
    }
    if CATALOG.is_file():
        try:
            d = json.loads(CATALOG.read_text(encoding="utf-8"))
            info["total"] = int(d.get("total") or 0)
            info["categories"] = len(d.get("categories") or {})
            info["crawled_at"] = str(d.get("crawled_at") or "")
        except Exception:      # noqa: BLE001
            pass
    if BACKFILL_STATE.is_file():
        try:
            st = json.loads(BACKFILL_STATE.read_text(encoding="utf-8"))
            done = st.get("done") or []
            info["backfill_total"] = int(st.get("total") or 0)
            info["backfill_done"] = len(done)
        except Exception:      # noqa: BLE001
            pass
    return info


def _crawl_progress() -> dict[str, Any]:
    """★ 爬虫进度（★ 从状态文件 + 内存日志算）。"""
    prog: dict[str, Any] = {
        "running": bool(_crawl_thread and _crawl_thread.is_alive()),
        "started_at": _crawl_started_at,
        "elapsed_s": int(time.time() - _crawl_started_at) if _crawl_started_at else 0,
        "log": list(_crawl_log[-40:]),
        "cats_done": 0,
        "cats_total": 0,
        "pages_done": 0,
        "pages_total": 0,
    }
    if CRAWL_STATE.is_file():
        try:
            st = json.loads(CRAWL_STATE.read_text(encoding="utf-8"))
            cats = st.get("cats") or {}
            prog["cats_total"] = len(cats)
            prog["cats_done"] = sum(
                1 for v in cats.values()
                if v.get("done") or int(v.get("pages_done") or 0)
                >= int(v.get("maxpage") or 1))
            prog["pages_done"] = sum(
                int(v.get("pages_done") or 0) for v in cats.values())
            prog["pages_total"] = sum(
                int(v.get("maxpage") or 0) for v in cats.values())
            prog["total"] = st.get("total", 0)
            prog["elapsed_s"] = st.get("elapsed_s", prog["elapsed_s"])
            prog["started_at"] = st.get("started_at", "")
            prog["blocked"] = st.get("blocked", False)
        except Exception:      # noqa: BLE001
            pass
    return prog


def _log(msg: str) -> None:
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    _crawl_log.append(line)
    if len(_crawl_log) > 400:
        del _crawl_log[:-200]


def start_crawl(*, mode: str = "all", delay: float = 2.5,
                pages: int = 0) -> dict[str, Any]:
    """★ 「重新爬取」（★ ★ **后台跑** · ★ 不阻塞 UI）。

    :param mode: ``all`` = 全部分类；``backfill`` = 只补 sitemap 漏的
    """
    global _crawl_thread, _crawl_started_at
    with _crawl_lock:
        if _crawl_thread and _crawl_thread.is_alive():
            return {"ok": False,
                    "message": "★ 已有爬虫在跑（★ 等它结束再点）",
                    "progress": _crawl_progress()}
        _crawl_log.clear()
        _crawl_started_at = time.time()
        script = ("hub/modules/ebookwall/macgm_crawl.py" if mode == "all"
                  else "hub/modules/ebookwall/macgm_backfill.py")
        cmd = [sys.executable, "-u", script]
        if mode == "all":
            cmd += ["--delay", str(delay)]
            if pages:
                cmd += ["--pages", str(pages)]
        else:
            cmd += ["--delay", str(delay)]
        _log(f"★ 启动：{' '.join(cmd[1:])}")
        env = dict(os.environ)
        # ★ ★ 凭据走环境变量（★ **不进命令行** ⇒ ps 看不到）
        cred = _read_env()
        if cred.get("MACGM_USER"):
            env["MACGM_USER"] = cred["MACGM_USER"]
        if cred.get("MACGM_PASS"):
            env["MACGM_PASS"] = cred["MACGM_PASS"]

        def _run() -> None:
            try:
                p = subprocess.Popen(cmd, cwd=str(ROOT), env=env,
                                     stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT,
                                     text=True, bufsize=1)
                assert p.stdout is not None
                for line in p.stdout:
                    line = line.rstrip()
                    if line:
                        _log(line)
                p.wait()
                _log(f"★ 进程结束（★ 退出码 {p.returncode}）")
            except Exception as e:      # noqa: BLE001
                _log(f"★ 爬虫出错：{type(e).__name__}: {e}")

        _crawl_thread = threading.Thread(target=_run, daemon=True,
                                         name="macgm-crawl")
        _crawl_thread.start()
        return {"ok": True, "message": "★ 已开始（★ 后台跑）",
                "progress": _crawl_progress()}


def crawl_progress() -> dict[str, Any]:
    """★ 轮询进度（★ UI 定时调）。"""
    return _crawl_progress()


def build_catalog() -> dict[str, Any]:
    """★ 把 JSONL 转成最终 catalog（★ 爬完手动点一次也行）。"""
    sys.path.insert(0, str(ROOT))
    from hub.modules.ebookwall.macgm_crawl import build_catalog as _bc
    return _bc()
