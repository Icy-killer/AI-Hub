"""玄学命理 · 模块内路径。

**全部从 `hub.paths` 推导**，不写死绝对路径。

原项目（只读，保留不动）：
    ~/WorkBuddy/AI综合办公台/projects/玄学推测
"""
from __future__ import annotations

from pathlib import Path

from hub import paths as hub_paths

# ★ 加载工作台的 data/.env（密钥的唯一存放处）。
#   不加载的话 hub.ai 拿不到 MINIMAX_CN_API_KEY，
#   会静默降级到本机 LM Studio（单次 60–150 秒）。
#   「已有的环境变量优先」，所以外部传入的仍然说了算。
hub_paths.load_env()

# ~/AI-Hub/hub/modules/fortune/paths.py -> ~/AI-Hub/hub/modules/fortune
MODULE_DIR = Path(__file__).resolve().parent

ASSETS_DIR = MODULE_DIR / "assets"          # 牌库等素材
TEMPLATES_DIR = MODULE_DIR / "templates"     # HTML 模板
SCRIPTS_DIR = MODULE_DIR / "scripts"         # 导入/维护脚本

# 运行期产物：落在工作台自己的 data/ 下，不污染原项目
DATA_DIR = hub_paths.DATA_DIR / "fortune"        # ~/AI-Hub/data/fortune
CAST_CACHE_DIR = DATA_DIR / "daily_cast"         # 每日大六壬课缓存
OUTPUT_DIR = DATA_DIR / "output"                 # 渲染出的 HTML 产物
SHOTS_DIR = DATA_DIR / "shots"                   # 截图

# 原项目（只读，用于首次导入）
LEGACY_ROOT = Path.home() / "WorkBuddy" / "AI综合办公台" / "projects" / "玄学推测"
LEGACY_PROJ = LEGACY_ROOT / "proj"
LEGACY_META = LEGACY_PROJ / "_meta"
LEGACY_OUTPUT = LEGACY_PROJ / "output" / "2026"


def ensure_dirs() -> None:
    for d in (DATA_DIR, CAST_CACHE_DIR, OUTPUT_DIR, SHOTS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def tarot_deck_path() -> Path:
    return ASSETS_DIR / "tarot_deck.json"


def tarot_cn_path() -> Path:
    return ASSETS_DIR / "tarot_cn.json"
