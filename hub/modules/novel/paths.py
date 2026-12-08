"""小说书写台 · 模块内路径。

**全部从 `hub.paths` 推导**，不写死绝对路径。
"""
from __future__ import annotations

from pathlib import Path

from hub import paths as hub_paths

# ~/AI-Hub/hub/modules/novel/paths.py -> ~/AI-Hub/hub/modules/novel
MODULE_DIR = Path(__file__).resolve().parent

WEB_DIR = MODULE_DIR / "web"             # 模块自己的前端页面
ASSETS_DIR = MODULE_DIR / "assets"       # 模块自己的素材（内置风格说明等）

# 运行期产物落在工作台自己的 data/ 下
DATA_DIR = hub_paths.DATA_DIR / "novel"      # ~/AI-Hub/data/novel
BOOKS_DIR = DATA_DIR / "books"               # 每本小说的目录
SAMPLES_DIR = DATA_DIR / "samples"           # 上传用于蒸馏的书（txt/epub/pdf）
COVERS_DIR = DATA_DIR / "covers"             # 封面图
EXPORTS_DIR = DATA_DIR / "exports"           # 导出的 txt / epub
WORK_DIR = DATA_DIR / "work"                 # 中间产物（分镜/草稿）

DEFAULT_PORT = 8925


def ensure_dirs() -> None:
    """确保所有运行时目录存在。"""
    for d in (DATA_DIR, BOOKS_DIR, SAMPLES_DIR, COVERS_DIR,
              EXPORTS_DIR, WORK_DIR):
        d.mkdir(parents=True, exist_ok=True)


def book_dir(slug: str) -> Path:
    """某本小说的目录。"""
    return BOOKS_DIR / slug


def ensure_book_dirs(slug: str) -> Path:
    root = book_dir(slug)
    for sub in ("chapters", "covers", "exports"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    return root
