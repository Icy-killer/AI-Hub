"""★ PyInstaller 入口（★ 2026-12-08 · ★ v4：★ 首次启动导入配置）。

★★ ★★ 关键：★ ★ ★ 配置要进**数据库**，★ ★ ★ 不是文件 ★ ★ ★
----------------------------------------------
★★ ★ 后端读 AI 配置走 ``db.get_setting("ai")``（★ ★ SQLite 的 hub_settings 表）★★
★★ ★ ★ 光把 settings.json 拷到用户目录**没用** ★ ★ ★（★ ★ 我犯过这个错）★★
★★ ⇒ ★ 首次启动时：★ ★ 把安装包里的 settings.json **导入数据库** ★ ★

★★ ★★ 顺便：★ ★ 把 API key 写进用户目录的密钥文件 ★ ★
--------------------------------------
★★ 后端取 key 的顺序（★ ★ ``hub/ai.py::ProviderConfig.api_key``）★★：
★★   1. ★ ★ ``os.environ[api_key_env]`` ★ ★（★ ★ Electron 主进程已设）★★
★★   2. ★ ★ ``~/.clawpilot/<name>`` ★ ★
★★   3. ★ ★ ★ **本模块新增**：★★ ★ ★ ``<用户数据目录>/keys/<ENV_NAME>`` ★ ★ ★
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def _bootstrap() -> None:
    """★ ★ 把项目根加进 sys.path，★ ★ 并修好打包后的路径。"""
    here = Path(__file__).resolve()
    for cand in (here.parent, here.parent.parent,
                 here.parent / "_internal", here.parent.parent / "_internal"):
        if (cand / "hub" / "__init__.py").exists():
            sys.path.insert(0, str(cand))
            return
    src_root = Path("/Users/jiahu/AI-Hub")
    if (src_root / "hub" / "__init__.py").exists():
        sys.path.insert(0, str(src_root))


def user_data_dir() -> Path:
    """★ ★ 用户数据目录（★ ★ 跨平台）★ ★"""
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    elif os.name == "nt":
        base = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    return base / "AI-Hub"


def _redirect_data() -> None:
    """★ ★ ★ 只把**数据目录**指到用户目录 ★ ★ ★

    ★ ★ 资源（assets / web）★ ★ **留在安装包里** ★ ★（★ ★ 那里是只读的，★ ★ 但只读没问题）★★
    """
    try:
        from hub import paths
    except Exception:
        return

    ud = user_data_dir()
    ud.mkdir(parents=True, exist_ok=True)
    for sub in ("data", "exports", "logs", "keys"):
        (ud / sub).mkdir(parents=True, exist_ok=True)

    try:
        paths.DATA_DIR = ud / "data"
    except Exception as e:
        print(f"[aihub] ★ DATA_DIR 重定向失败: {e}")
        return

    os.environ["AIHUB_HOME"] = str(ud)
    os.environ["AIHUB_DATA_DIR"] = str(ud / "data")
    print(f"[aihub] 数据目录 → {paths.DATA_DIR}")


def _import_config() -> None:
    """★ ★ ★ 首次启动：★ ★ 把安装包里的配置导入数据库 ★ ★ ★

    ★ ★ 只在**数据库里还没有 ``ai`` 配置**时导入，★ ★
    ★ ★ ★ 避免覆盖用户后来在设置页改的东西 ★ ★
    """
    # ★ ★ 找安装包里的 settings.json ★ ★
    here = Path(__file__).resolve()
    cands = [
        here.parent / "config" / "settings.json",          # ★ _internal/config/
        here.parent.parent / "config" / "settings.json",
        here.parent.parent.parent / "backend" / "config" / "settings.json",
        Path("/Applications/AI-Hub.app/Contents/Resources/backend/config/settings.json"),
    ]
    src = next((c for c in cands if c.exists()), None)
    if not src:
        print("[aihub] 没找到安装包里的 settings.json（★ 跳过导入）")
        return

    try:
        from hub import db
    except Exception as e:
        print(f"[aihub] ★ 导入配置失败（★ db 不可用）: {e}")
        return

    # ★ ★ 已有配置就不覆盖 ★ ★
    try:
        cur = db.get_setting("ai", None)
    except Exception:
        cur = None
    if cur:
        # ★ ★ 但**补上缺失的 provider**（★ ★ 升级场景）★★
        pass

    try:
        data = json.loads(src.read_text(encoding="utf-8"))
        settings = data.get("settings") or {}
    except Exception as e:
        print(f"[aihub] ★ 读 settings.json 失败: {e}")
        return

    imported = []
    for k, v in settings.items():
        if k in ("ai", "ai.default_provider"):
            try:
                if db.get_setting(k, None) in (None, ""):
                    db.set_setting(k, v)
                    imported.append(k)
            except Exception as e:
                print(f"[aihub] ★ 导入 {k} 失败: {e}")
        else:
            # ★ ★ 偏好类设置：★ ★ 已有就不覆盖 ★ ★
            try:
                if db.get_setting(k, None) in (None, ""):
                    db.set_setting(k, v)
                    imported.append(k)
            except Exception:
                pass
    if imported:
        print(f"[aihub] 已导入配置：{', '.join(imported)}")

    # ★ ★ ★ **把 key 写进用户目录的密钥文件** ★ ★ ★
    # ★ ★ 后端的 api_key 兜底会找 ``<数据目录>/keys/<ENV>`` ★ ★
    ud = user_data_dir()
    key_dir = ud / "keys"
    key_dir.mkdir(parents=True, exist_ok=True)
    ai = settings.get("ai")
    if isinstance(ai, str):
        try:
            ai = json.loads(ai)
        except Exception:
            ai = None
    if isinstance(ai, dict):
        for p in ai.get("providers") or []:
            env_name = p.get("api_key_env")
            key = p.get("api_key")
            if not env_name or not key:
                continue
            try:
                (key_dir / env_name).write_text(key, encoding="utf-8")
                os.environ.setdefault(env_name, key)
            except OSError:
                pass


def main() -> int:
    _bootstrap()
    os.environ.setdefault("PYTHONUNBUFFERED", "1")
    _redirect_data()

    port = int(os.environ.get("AIHUB_PORT") or "8900")
    host = os.environ.get("AIHUB_HOST") or "127.0.0.1"

    import uvicorn
    from hub.server import app

    # ★ ★ ★ 配置导入**必须等建表完成** ★ ★ ★
    # ★ ★ 上一版在 uvicorn.run 之前同步跑，★ ★ ★ 那时 hub_settings 表还没建 ★ ★ ★
    # ★ ★ ⇒ ★ get_setting 直接抛「no such table」，★ ★ ★ 配置写不进去 ★ ★ ★
    # ★ ★ ⇒ ★ 改成挂到 FastAPI 的 startup 钩子（★ ★ 建表迁移都在那之后）★★ ★ ★
    @app.on_event("startup")
    async def _import_settings_after_migrate() -> None:
        try:
            _import_config()
        except Exception as e:      # noqa: BLE001
            print(f"[aihub] ★ 导入配置失败: {e}")

    print(f"[aihub] 启动 http://{host}:{port}")
    uvicorn.run(app, host=host, port=port, log_level="info")
    return 0


if __name__ == "__main__":
    sys.exit(main())
