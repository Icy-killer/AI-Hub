"""贾虎 AI 工作台 · 路径与常量。

所有路径由本文件位置推导，**不写死绝对路径**，整个目录可整体搬移。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# ~/AI-Hub/hub/paths.py -> ~/AI-Hub
HUB_DIR = Path(__file__).resolve().parent
ROOT = HUB_DIR.parent

# ★ ★ ★ 2026-12-09：★ ★ ★ registry.yaml 打包后可能是**目录** ★ ★ ★
# ★ ★ ★ （★ ★ ★ PyInstaller 把它收成目录，★ ★ ★ 里面才是真正的文件）★★ ★ ★
# ★ ★ ★ ⇒ ★ ★ ★ 这里给一个**能解析的路径**，★ ★ ★ ★ ★ 由 registry.py 兜底 ★ ★ ★ ★ ★
_REG = ROOT / "registry.yaml"
if _REG.is_dir():
    _inner = _REG / "registry.yaml"
    REGISTRY_FILE = _inner if _inner.exists() else _REG
else:
    REGISTRY_FILE = _REG
DATA_DIR = ROOT / "data"
DB_FILE = DATA_DIR / "hub.db"
ENV_FILE = DATA_DIR / ".env"        # 工作台的环境变量（密钥只存这里，不进备份）
LOG_DIR = ROOT / "logs"
BACKUP_DIR = ROOT / "backups"
# ★ 2026-12-02 修：原来指向 ROOT/"modules"（~/AI-Hub/modules）——
#   **这个目录根本不存在**！模块源码实际在 ROOT/"hub"/"modules"。
#   后果：备份的 include_modules=True 是个**空操作**，
#   打包出来的包里一个模块源码都没有（实测 239 项里 235 项是 assets，modules/ 目录 0 项），
#   换台机器还原 → 模块全部丢失。
MODULES_DIR = ROOT / "hub" / "modules"
# 模块自带的静态资源（每个模块目录下的 assets/）
MODULES_ASSETS_DIR = ROOT / "hub" / "assets"
APPS_DIR = ROOT / "apps"
MIGRATIONS_DIR = HUB_DIR / "migrations"
WEB_DIR = HUB_DIR / "web"
BIN_DIR = ROOT / "bin"

# 工作台自身端口：避开所有已知被占用端口
# 8000 AI-Trader / 8188 ComfyUI / 1235 LM Studio
# 8777 旧AI生成控制台 / 8790 会议录音 / 8791 手写 / 8793 玄学 / 8801 旧办公台
HUB_PORT = int(os.environ.get("AIHUB_PORT", "8900"))
HUB_HOST = os.environ.get("AIHUB_HOST", "127.0.0.1")

# 单个服务日志上限，超过滚动
MAX_LOG_BYTES = 5 * 1024 * 1024


def ensure_dirs() -> None:
    """确保所有运行时目录存在。"""
    for d in (DATA_DIR, LOG_DIR, BACKUP_DIR, MODULES_DIR, APPS_DIR, MIGRATIONS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def load_env() -> None:
    """加载工作台的 ``data/.env`` 到环境变量。

    **已有的环境变量优先**（外部传入的更可信）。
    密钥只存这里 —— 各模块不各自存一份。
    """
    if not ENV_FILE.exists():
        return
    try:
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v
    except OSError:
        pass


def venv_python() -> str:
    """工作台自身使用的 Python 解释器。"""
    cand = ROOT / ".venv" / "bin" / "python"
    if cand.exists():
        return str(cand)
    return sys.executable
