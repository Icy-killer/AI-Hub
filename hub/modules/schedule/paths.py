"""个人行程日历 · 模块内路径。

**全部从 `hub.paths` 推导**，不写死绝对路径。

★ 加载工作台的 ``data/.env``（密钥的唯一存放处）。
  不加载的话 ``hub.ai`` 拿不到 MINIMAX_CN_API_KEY，会静默降级到
  本机 LM Studio（单次 60–150 秒，解析口述基本不现实）。
  「已有的环境变量优先」，所以外部传入的仍然说了算。
"""
from __future__ import annotations

from pathlib import Path

from hub import paths as hub_paths

hub_paths.load_env()

# ~/AI-Hub/hub/modules/schedule/paths.py -> ~/AI-Hub/hub/modules/schedule
MODULE_DIR = Path(__file__).resolve().parent

DATA_DIR = hub_paths.DATA_DIR / "schedule"     # ~/AI-Hub/data/schedule
UPLOAD_DIR = DATA_DIR / "uploads"             # 用户上传的截图
CACHE_DIR = DATA_DIR / "cache"                # AI 解析结果缓存

for _d in (DATA_DIR, UPLOAD_DIR, CACHE_DIR):
    _d.mkdir(parents=True, exist_ok=True)
