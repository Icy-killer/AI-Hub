"""植物看台 · 模块内路径。

**全部从 `hub.paths` 推导**，不写死绝对路径。
"""
from __future__ import annotations

from pathlib import Path

from hub import paths as hub_paths

# ~/AI-Hub/hub/modules/plant/paths.py -> ~/AI-Hub/hub/modules/plant
MODULE_DIR = Path(__file__).resolve().parent

WEB_DIR = MODULE_DIR / "web"             # 模块自己的前端页面
ASSETS_DIR = MODULE_DIR / "assets"       # 模块自己的素材（图标等）

# 运行期产物：照片上传落在工作台自己的 data/ 下
DATA_DIR = hub_paths.DATA_DIR / "plant"      # ~/AI-Hub/data/plant
UPLOAD_DIR = DATA_DIR / "uploads"            # 健康观察 / 日记的照片
SHOTS_DIR = DATA_DIR / "shots"               # 截图

DEFAULT_PORT = 8918


def ensure_dirs() -> None:
    for d in (DATA_DIR, UPLOAD_DIR, SHOTS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def upload_path(name: str) -> Path:
    """把上传文件名解析成安全的绝对路径（挡住 ../ 穿越）。"""
    safe = Path(name).name
    return UPLOAD_DIR / safe
