"""★ PyInstaller 入口（★ 2026-12-08 · ★ v3：★ 只重定向数据目录）。

★★ ★★ 关键：★ ★ ★ 什么该重定向，★ ★ 什么不该 ★ ★ ★
-----------------------------------------------
★★ **该重定向**（★ ★ 写操作，★ ★ 安装目录只读）★★
★   · ``paths.DATA_DIR``（★ ★ 数据库、产出、日志）★★
★★ **不该重定向**（★ ★ 只读资源）★★
★   · ``paths.ROOT``（★ ★ assets / hub 代码在哪儿）★★
★   · ``paths.WEB_DIR``（★ ★ 前端静态文件）★★
★   · ``paths.MODEL_ROOT``（★ ★ 模型目录，★ ★ 用户自己配）★★

★★ ★★ 上一次（★ ★ v2）把 ``paths.ROOT`` 也改了 ★ ★
★ ⇒ ★ 结果 ``paths.ROOT / "assets" / "banners"`` 指到了用户目录
★ ⇒ ★ **启动直接崩**：``RuntimeError: Directory ... does not exist``
★ ⇒ ★ ★ 教训：★ ★ 「打包成只读」只影响**写**，★ ★ **读**必须留在安装包里 ★ ★ ★

★★ 这个文件做四件事 ★ ★
-----------------------
★ 1. ★ 把项目根塞进 ``sys.path``（★ ★ 兼容 PyInstaller 的 ``_internal`` 结构）★★
★ 2. ★ **只重定向数据目录到用户目录**（★ ★ ★ 核心）★★
★ 3. ★ 设置环境变量
★ 4. ★ 起 uvicorn
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


def _bootstrap() -> None:
    """★ ★ 把项目根加进 sys.path，★ ★ 并修好打包后的路径。

    ★ ★ ★ **打包后不能回落到源码目录** ★ ★ ★
    ★ ★ 上一版无条件把 ``/Users/jiahu/AI-Hub`` 加进 sys.path，
    ★ ★ ★ 结果打包后的应用会去读**开发机的源码**，★ ★ ★ 装到别的电脑上直接崩 ★ ★ ★
    ★ ⇒ ★ 只在**确实找不到**打包内路径时，★ ★ 才用开发目录兜底 ★ ★
    """
    here = Path(__file__).resolve()
    for cand in (here.parent, here.parent.parent,
                 here.parent / "_internal", here.parent.parent / "_internal"):
        if (cand / "hub" / "__init__.py").exists():
            sys.path.insert(0, str(cand))
            return
    # ★ ★ 兜底：★ ★ 只在开发环境（★ ★ 源码目录存在）才用 ★ ★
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
    for sub in ("data", "exports", "logs"):
        (ud / sub).mkdir(parents=True, exist_ok=True)

    # ★ ★ ★ **只改 DATA_DIR**（★ ★ ★ 别的都不动 ★ ★ ★）
    try:
        paths.DATA_DIR = ud / "data"
    except Exception as e:
        print(f"[aihub] ★ DATA_DIR 重定向失败: {e}")
        return

    os.environ["AIHUB_HOME"] = str(ud)
    os.environ["AIHUB_DATA_DIR"] = str(ud / "data")
    print(f"[aihub] 数据目录 → {paths.DATA_DIR}")
    print(f"[aihub] 资源目录 → {getattr(paths, 'ROOT', '?')}")


def main() -> int:
    _bootstrap()
    os.environ.setdefault("PYTHONUNBUFFERED", "1")
    _redirect_data()

    port = int(os.environ.get("AIHUB_PORT") or "8900")
    host = os.environ.get("AIHUB_HOST") or "127.0.0.1"

    import uvicorn
    from hub.server import app

    print(f"[aihub] 启动 http://{host}:{port}")
    uvicorn.run(app, host=host, port=port, log_level="info")
    return 0


if __name__ == "__main__":
    sys.exit(main())
