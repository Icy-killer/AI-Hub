"""文档美化 · 路径。

★ 必须 ``hub_paths.load_env()`` —— 不加载的话 ``hub.ai`` 拿不到
  MINIMAX_CN_API_KEY，会静默降级到本机 LM Studio（单次 60-150 秒）。
"""
from __future__ import annotations

from pathlib import Path

from hub import paths as hub_paths

hub_paths.load_env()

MODULE_DIR = Path(__file__).resolve().parent
DATA_DIR = hub_paths.DATA_DIR / "docbeautify"

# 上传原件
UPLOAD_DIR = DATA_DIR / "uploads"
# 生成的成品
OUTPUT_DIR = DATA_DIR / "outputs"
# AI 检验的截图（缩略图 / 原图）
SHOTS_DIR = DATA_DIR / "shots"
THUMB_DIR = SHOTS_DIR / "thumbs"
# 中间产物（渲染 PDF、抽出的图等）
WORK_DIR = DATA_DIR / "work"

for _d in (DATA_DIR, UPLOAD_DIR, OUTPUT_DIR, SHOTS_DIR, THUMB_DIR, WORK_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# 上传大小上限（字节）—— 20MB
MAX_UPLOAD_BYTES = 20 * 1024 * 1024

# 支持的输入扩展名
ALLOWED_INPUT_EXT = (".pptx", ".docx", ".xlsx", ".txt", ".md", ".csv")

# 端口（8900-8923 已被占用）
PORT = 8924
