"""
统一路径解析（迁入贾虎 AI 工作台版）

★ 迁入工作台后的路径约定：
   - **数据**：工作台统一库 ``~/AI-Hub/data/hub.db``（与其它模块共用，
     本模块的表带 ``trading_`` 前缀）。
   - **模块私有可写数据**（导出、日志、备份）：
     ``~/AI-Hub/hub/modules/trading/data/``。
   - **前端静态资源**：``~/AI-Hub/hub/modules/trading/frontend/src/``。

   所有路径都从 ``hub.paths`` 推导，**不写死绝对路径**。

   本模块是「工作台里的一个模块」，所以优先用工作台自己的
   ``hub.paths``；只有在脱离工作台单独跑（比如桌面版残留）时才退回
   原来的用户数据目录。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import List


def _is_frozen() -> bool:
    """是否运行在 PyInstaller 打包环境"""
    return bool(getattr(sys, "frozen", False))


def _hub_paths():
    """拿到工作台的 hub.paths 模块（能找到就返回，找不到返回 None）。"""
    if os.environ.get("AIHUB_DISABLE_HUB_PATHS"):
        return None
    try:
        # 本文件在 ~/AI-Hub/hub/modules/trading/backend/app/core/paths.py
        # → 上溯 5 层到 ~/AI-Hub → 加 hub/
        here = Path(__file__).resolve()
        for parent in here.parents:
            cand = parent / "hub" / "paths.py"
            if cand.is_file():
                root = parent
                if str(root) not in sys.path:
                    sys.path.insert(0, str(root))
                from hub import paths as _hp   # type: ignore

                return _hp
    except Exception:
        pass
    return None


def app_dir() -> Path:
    """应用根目录（打包后为 .app/Contents/Resources）"""
    env = os.environ.get("TQ_APP_DIR")
    if env:
        return Path(env)
    if _is_frozen():
        # PyInstaller onedir：sys._MeIPASS 即 Resources 目录
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    # 开发模式：本模块根目录（hub/modules/trading）
    return Path(__file__).resolve().parent.parent.parent.parent


def data_dir() -> Path:
    """
    可写数据目录（导出 / 日志 / 备份 / 快照）。

    ★ 迁入工作台后：模块私有数据放 ``hub/modules/trading/data/``，
      **不写进工作台的 data/ 目录**（那里只有 hub.db 和 .env）。
    """
    env = os.environ.get("TQ_DATA_DIR")
    if env:
        p = Path(env)
    elif _is_frozen():
        p = Path.home() / "Library" / "Application Support" / "老虎炒股"
    else:
        p = app_dir() / "data"
    try:
        p.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    return p


def _resource_dir(name: str) -> Path:
    """
    定位随包资源目录（web / seed）

    打包后资源位置随 PyInstaller 版本与 bundle 结构而变：
      · onedir 模式      → sys._MEIPASS/<name>
      · macOS .app 模式  → Contents/Resources/<name> 或 Contents/Frameworks/<name>
    所以这里做多路径探测，取第一个存在的。
    """
    candidates: List[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / name)
    try:
        exe_dir = Path(sys.executable).resolve().parent
        candidates += [
            exe_dir / name,
            exe_dir.parent / "Resources" / name,
            exe_dir.parent / "Frameworks" / name,
            exe_dir.parent.parent / "Resources" / name,
            exe_dir.parent.parent / "Frameworks" / name,
            exe_dir.parent.parent.parent / "Resources" / name,
            exe_dir.parent.parent.parent / "Frameworks" / name,
        ]
    except Exception:
        pass
    for c in candidates:
        try:
            if c.exists():
                return c
        except Exception:
            continue
    return candidates[0] if candidates else Path(name)


def _bundle_roots() -> List[Path]:
    """
    ★ ★ ★ 打包版的 **bundle 根目录**候选（就是含 ``hub/`` 的那一层）★★ ★

    ★ ★ ★ 跟 ``_resource_dir`` 的区别：★ ★ ★
    ★ ★ ★ 那个函数找的是 **bundle 根级**的某个子目录（``web`` / ``seed``），★★ ★
    ★ ★ ★ 这个找的是 **bundle 根本身**，★★ ★ ★ 用来拼 ``hub/modules/<id>``。★★ ★
    """
    out: List[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        out.append(Path(meipass))
    try:
        exe_dir = Path(sys.executable).resolve().parent
        out += [
            exe_dir,
            exe_dir / "_internal",
            exe_dir.parent / "Resources",
            exe_dir.parent / "Resources" / "backend" / "_internal",
            exe_dir.parent / "Frameworks",
        ]
    except Exception:
        pass
    # 去重但保持顺序
    seen = set()
    uniq: List[Path] = []
    for p in out:
        s = str(p)
        if s not in seen:
            seen.add(s)
            uniq.append(p)
    return uniq


def _module_dir() -> Path:
    """
    ★ ★ ★ 本模块的根目录（``hub/modules/trading``）★★ ★

    ★ ★ ★ 打包版（PyInstaller）必须走**模块相对**定位，★★ ★
    不能像以前那样用 ``_resource_dir("web")`` 去 bundle 根目录找 ``web/``：
      · ``_resource_dir("web")`` 只会探测 ``<bundle>/web``、``<exe_dir>/web`` 等
        **bundle 根级别**的路径，★ ★ ★ 而本模块的前端在
        ``<bundle>/hub/modules/trading/frontend/src/``，★★ ★ ★ 压根不在那儿 ⇒
      · 它会退回 ``candidates[0]``（**一个不存在的路径**）★★ ★
        ⇒ ``main.py`` 的 ``_mount_frontend()`` 看到没有 index.html 就**静默 return** ★ ★
        ⇒ 静态中间件**根本没挂上** ⇒ ``GET /`` 404 ⇒ ★ ★ 「服务起不来」★★ ★

    ★ ★ ★ 所以这里改成跟其它模块一致的做法：★ ★ ★ **从本文件上溯**到模块根。★★ ★
    """
    # ① 打包版：★★ ★ __file__ 在 PYZ 归档里，★★ ★ 上溯拿不到真实路径 ⇒
    #    改从 **bundle 根**（``_internal/``）拼：★ ★ ★ _internal/hub/modules/trading ★ ★ ★
    if _is_frozen():
        for base in _bundle_roots():
            cand = base / "hub" / "modules" / "trading"
            if cand.is_dir():
                return cand

    # ② 开发版：backend/app/core/paths.py → 上溯 = 模块根（hub/modules/trading）
    here = Path(__file__).resolve()
    for parent in here.parents:
        # 认得这个目录才算数（模块根下应有 backend/ 或 frontend/）
        if (parent / "backend").is_dir() or (parent / "frontend").is_dir():
            return parent
    return here.parent.parent.parent.parent


def web_dir() -> Path:
    """
    前端静态资源目录（**真正放 index.html 的那个目录**）

    ★ ★ ★ 本模块的前端页面在 ``frontend/src/``（index.html 在那儿），★★ ★
    ★ ★ ★ 而 ``web/`` 只是**共享的 CSS/JS**，**没有 index.html** ⇒ ★ ★
    ★ ★ ★ 以前打包版解析到 ``web/``，静态挂载直接失效。★★ ★
    """
    env = os.environ.get("TQ_WEB_DIR")
    if env:
        return Path(env)

    mod = _module_dir()
    # ① 模块自己的 frontend/src —— index.html 在这儿
    cand = mod / "frontend" / "src"
    if (cand / "index.html").exists():
        return cand
    # ② 兜底：有些构建把前端平铺到 web/
    cand = mod / "web"
    if (cand / "index.html").exists():
        return cand
    # ③ 再兜底：bundle 根级别的 web/（老布局）
    cand = _resource_dir("web")
    if (cand / "index.html").exists():
        return cand
    # 都没有 ⇒ 返回最可能的那个（调用方会检查 index.html 并给出明确报错）
    return mod / "frontend" / "src"


def hub_db_path() -> Path:
    """
    工作台统一数据库的位置（hub.db）。

    ★ ★ ★ 2026-12-10 修：★ ★ ★ **打包版以前读的是老的独立库** ★ ★ ★
    打包版里模块服务是**独立进程**，★ ★ ★ 拿不到 hub.paths 的数据目录重定向，★★ ★ ★
    于是 ``_hub_paths()`` 找不到 hub/paths.py（它在 PYZ 归档里），★ ★ ★
    ``hub.DB_FILE`` 又是在导入时算的**旧常量**，★★ ★ ★
    ⇒ 退回 ``data_dir()/hub.db`` = ``老虎炒股/ai_trader.db``（★ ★ ★ 老的独立库 ★ ★ ★）
    ⇒ 那个库里的表还是**迁移前的旧表名**（``watchlists`` / ``trade_positions``），★★ ★ ★
    而本模块现在读的是 ``trading_*`` 前缀的新表 ⇒ ★ ★ ★ **查出来全是空的**。★★ ★ ★
    ⇒ 用户看到「自选股、持仓全没了」。★★ ★ ★

    ★ ★ ★ 现在优先用工作台告诉我们的路径：★★ ★ ★
      ① 环境变量 ``AIHUB_DB_FILE``（★ ★ ★ 工作台在拉起模块进程时设的 ★ ★ ★）
      ② 环境变量 ``AIHUB_DATA_DIR`` + ``hub.db``
      ③ 退回工作台的 ``hub.paths``（★ ★ ★ 开发版走这条 ★ ★ ★）
      ④ 最后才退回模块自己的 ``data_dir()``
    """
    env_db = os.environ.get("AIHUB_DB_FILE", "").strip()
    if env_db:
        return Path(env_db)

    env_data = os.environ.get("AIHUB_DATA_DIR", "").strip()
    if env_data:
        return Path(env_data) / "hub.db"

    hp = _hub_paths()
    if hp is not None:
        # ★ ★ ★ 用 DATA_DIR 而不是 DB_FILE：★ ★ ★
        # ★ ★ ★ DATA_DIR 是运行时值（重定向会改），DB_FILE 是导入时的旧常量。★★ ★
        try:
            return Path(hp.DATA_DIR) / "hub.db"
        except Exception:
            return Path(hp.DB_FILE)
    return data_dir() / "hub.db"


def ensure_dirs() -> None:
    """确保所有子目录存在"""
    d = data_dir()
    for sub in ("", "dongtong", "logs", "exports"):
        try:
            (d / sub).mkdir(parents=True, exist_ok=True)
        except Exception:
            pass


def seed_builtin_data() -> int:
    """
    首次运行：把 APP 内置的符号表快照 / 董通日报释放到用户数据目录（不覆盖已有）

    打包后内置资源在 sys._MEIPASS/seed；开发模式无需（本来就在 data/）。
    返回释放的文件数。
    """
    if not _is_frozen():
        return 0
    src = _resource_dir("seed")
    if not src.exists():
        return 0
    dst = data_dir()
    count = 0

    # 董通日报
    s_dir = src / "dongtong"
    d_dir = dst / "dongtong"
    if s_dir.exists():
        try:
            d_dir.mkdir(parents=True, exist_ok=True)
            for f in s_dir.iterdir():
                if f.is_file() and not (d_dir / f.name).exists():
                    (d_dir / f.name).write_bytes(f.read_bytes())
                    count += 1
        except Exception:
            pass

    # 符号表 / 行业快照（大文件，省一次全量拉取）
    for name in ("symbols_snapshot.json", "industry_snapshot.json"):
        f = src / name
        if f.exists() and not (dst / name).exists():
            try:
                (dst / name).write_bytes(f.read_bytes())
                count += 1
            except Exception:
                pass
    return count
