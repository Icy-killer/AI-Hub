"""新闻讯息 · 模块内路径。

**全部从 `hub.paths` 推导**，不写死绝对路径。
"""
from __future__ import annotations

from pathlib import Path

from hub import paths as hub_paths

# ~/AI-Hub/hub/modules/news/paths.py -> ~/AI-Hub/hub/modules/news
MODULE_DIR = Path(__file__).resolve().parent

ASSETS_DIR = MODULE_DIR / "assets"          # 素材（配图、底稿 JSON）
IMAGES_DIR = ASSETS_DIR / "images"           # 配图
LEGACY_DIR = ASSETS_DIR / "legacy"           # 迁入的历史产物
SCRIPTS_DIR = MODULE_DIR / "scripts"
SRC_DIR = MODULE_DIR / "src"

# 运行期产物：落在工作台自己的 data/ 下，不污染原项目
DATA_DIR = hub_paths.DATA_DIR / "news"        # ~/AI-Hub/data/news
ISSUES_DIR = DATA_DIR / "issues"              # 每期日报的 HTML
SHOTS_DIR = DATA_DIR / "shots"                # 长图 PNG
TEMPLATE_DIR = MODULE_DIR / "templates"       # 版式模板


def ensure_dirs() -> None:
    for d in (DATA_DIR, ISSUES_DIR, SHOTS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def issue_html_path(header_date: str) -> Path:
    return ISSUES_DIR / f"day-{header_date}.html"


def issue_png_path(header_date: str) -> Path:
    return SHOTS_DIR / f"day-{header_date}.png"


def legacy_output_dir() -> Path:
    """原项目的历史产物目录（只读，用于首次导入）。"""
    return Path.home() / "WorkBuddy" / "AI综合办公台" / "assets" / "news" / "output" / "2026"
