"""小说发布工具 · 模块内路径。

**全部从 `hub.paths` 推导**，不写死绝对路径。
"""
from __future__ import annotations

from pathlib import Path

from hub import paths as hub_paths

# ~/AI-Hub/hub/modules/novel_publisher/paths.py -> 模块根
MODULE_DIR = Path(__file__).resolve().parent

WEB_DIR = MODULE_DIR / "web"             # 模块自己的前端页面
ASSETS_DIR = MODULE_DIR / "assets"       # 模块自己的素材

# 运行期产物落在工作台自己的 data/ 下
DATA_DIR = hub_paths.DATA_DIR / "novel_publisher"
TASKS_DIR = DATA_DIR / "tasks"           # 每个发布任务一个目录
COVERS_DIR = DATA_DIR / "covers"         # 封面图
SUMMARY_DIR = DATA_DIR / "summary"       # 摘要漫画图
VIDEOS_DIR = DATA_DIR / "videos"         # 视频产物
MUSIC_DIR = DATA_DIR / "music"           # 配乐
PREVIEW_DIR = DATA_DIR / "preview"       # 预览页
WORK_DIR = DATA_DIR / "work"             # 中间产物（分镜草案、文案草稿）

DEFAULT_PORT = 8926

# ── 兄弟服务端口（用于跨模块调用）────────────────────────
NOVEL_PORT = 8925          # 小说书写台（连贯性复查）
IMAGEGEN_PORT = 8916       # 本机生图
MANJU_PORT = 8917          # 本地漫剧


def ensure_dirs() -> None:
    """确保所有运行时目录存在。"""
    for d in (DATA_DIR, TASKS_DIR, COVERS_DIR, SUMMARY_DIR, VIDEOS_DIR,
              MUSIC_DIR, PREVIEW_DIR, WORK_DIR):
        d.mkdir(parents=True, exist_ok=True)


def task_dir(task_id: int) -> Path:
    """某个发布任务的目录。"""
    return TASKS_DIR / f"task-{task_id}"


def ensure_task_dirs(task_id: int) -> Path:
    root = task_dir(task_id)
    for sub in ("", "covers", "summary", "video", "preview", "work"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    return root
