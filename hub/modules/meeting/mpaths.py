"""会议录音模块 · 路径与常量。

**所有路径从工作台根目录推导，绝不写死绝对路径。**
整个 AI-Hub 目录可以整体搬移，模块跟着走。

    from mpaths import MODEL_ROOT, OUTPUT_DIR

模块自身在 ``~/AI-Hub/hub/modules/meeting/``，
往上两级就是工作台根 ``~/AI-Hub/``。
"""
from __future__ import annotations

import os
from pathlib import Path

# ~/AI-Hub/hub/modules/meeting/mpaths.py
#   -> parents[0] = meeting/   parents[1] = modules/   parents[2] = hub/
#   -> parents[3] = AI-Hub/   ★ 工作台根
HUB_ROOT = Path(__file__).resolve().parents[3]

# 模块自身目录
MODULE_DIR = Path(__file__).resolve().parent

# 工作台资产目录
ASSETS_DIR = HUB_ROOT / "assets"
MODELS_DIR = ASSETS_DIR / "models" / "meeting"          # 本地语音模型 / 声纹模型
ICONS_DIR = ASSETS_DIR / "icons"
BANNERS_DIR = ASSETS_DIR / "banners"

# 工作台数据目录（统一数据库在这里）
DATA_DIR = HUB_ROOT / "data"
DB_FILE = DATA_DIR / "hub.db"

# 模块工作目录：转写缓存、切片中间件、日志
WORK_DIR = HUB_ROOT / "data" / "meeting" / "_work"
LOG_DIR = HUB_ROOT / "logs"

# 会议纪要成片输出目录（HTML / Markdown / 纯文本 + 音频归档）
OUTPUT_DIR = Path(os.environ.get(
    "MEETING_OUTPUT_DIR", str(HUB_ROOT / "data" / "meeting" / "纪要")))

# 声纹库（说话人向量）
VOICEPRINT_DIR = DATA_DIR / "meeting" / "voiceprints"

# 本地语音模型根目录（faster-whisper）
MODEL_ROOT = MODELS_DIR

# 工作台统一 AI 服务地址（模块走它拿模型配置与代发请求）
HUB_BASE = os.environ.get("AIHUB_BASE_URL", "http://127.0.0.1:8900")


def ensure_dirs() -> None:
    """确保所有运行时目录存在。"""
    for d in (WORK_DIR, LOG_DIR, OUTPUT_DIR, VOICEPRINT_DIR, MODELS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def output_dir() -> str:
    """纪要输出目录（跟随 config 里的 output_dir 设置，但默认在工作台内）。"""
    return str(OUTPUT_DIR)
