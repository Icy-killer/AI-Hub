"""仿手写稿 · 模块路径与常量。

**所有路径由 `hub.paths` 推导**，不写死绝对路径，整个工作台可整体搬移。

    from hub.modules.handwriting import config
    config.FONT_DIR
"""
from __future__ import annotations

import sys
from pathlib import Path

# ~/AI-Hub/hub/modules/handwriting/config.py -> ~/AI-Hub
MODULE_DIR = Path(__file__).resolve().parent
HUB_DIR = MODULE_DIR.parent.parent
ROOT = HUB_DIR.parent

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hub import paths  # noqa: E402

#: 字体库：工作台共享资产目录（可被别的模块复用）
FONT_DIR = paths.ROOT / "assets" / "fonts" / "handwriting"

#: 纸张库：模块私有资产
PAPER_DIR = MODULE_DIR / "assets" / "papers"

#: 前端
WEB_DIR = MODULE_DIR / "web"

#: 运行时目录（上传 / 输出）
UPLOAD_DIR = paths.DATA_DIR / "handwriting" / "uploads"
OUTPUT_DIR = paths.DATA_DIR / "handwriting" / "outputs"

#: 字体元数据（名称、来源、风格标签）——与 hub.db 的 handwriting_fonts 同步
FONT_META_FILE = FONT_DIR / "fonts.json"

#: 默认端口
DEFAULT_PORT = 8914


def ensure_dirs() -> None:
    for d in (FONT_DIR, PAPER_DIR, UPLOAD_DIR, OUTPUT_DIR):
        d.mkdir(parents=True, exist_ok=True)
