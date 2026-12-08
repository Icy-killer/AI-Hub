"""家庭理财系统 · 路径。

★ 必须 ``hub_paths.load_env()`` —— 不加载的话 ``hub.ai`` 拿不到
  MINIMAX_CN_API_KEY，会静默降级到本机 LM Studio（单次 60-150 秒）。
"""
from __future__ import annotations

from pathlib import Path

from hub import paths as hub_paths

hub_paths.load_env()

MODULE_DIR = Path(__file__).resolve().parent
DATA_DIR = hub_paths.DATA_DIR / "finance"
CACHE_DIR = DATA_DIR / "cache"

for _d in (DATA_DIR, CACHE_DIR):
    _d.mkdir(parents=True, exist_ok=True)
