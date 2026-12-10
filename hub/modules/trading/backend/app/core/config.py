"""
应用配置管理模块（迁入贾虎 AI 工作台版）

★ 迁入工作台后的三点变化：

1. **数据库 = 工作台统一库** ``~/AI-Hub/data/hub.db``
   本模块的表都带 ``trading_`` 前缀（见 ``app/core/table_prefix.py``），
   与其它模块共用同一个库文件，但互不撞名。

2. **模型配置不再从本模块的 .env 读**
   铁律 3：模块不许自己读 ``*_API_KEY`` / ``*_MODEL`` / ``*_BASE_URL``。
   模型统一由工作台维护，模块通过 ``app/services/hub_ai.py`` 走
   ``GET 8900/api/ai/runtime`` + ``POST 8900/api/ai/chat``。

   本文件里保留的 ``LOCAL_LLM_*`` / ``MINIMAX_*`` 字段**只是占位默认值**，
   不再从任何 .env 文件读取（``env_file`` 已置空）。
   本模块**不持有任何密钥**——密钥只在工作台的 ``data/.env``。

3. **.env 候选路径彻底去掉**
   原先会扫 ``~/Library/Application Support/老虎炒股/.env``，
   那里存着明文 MiniMax 密钥。迁入工作台后本模块**不再读那个文件**。
"""

from pydantic_settings import BaseSettings
from typing import Optional
import os
import sys
from pathlib import Path


def _is_frozen() -> bool:
    """是否打包成 APP（PyInstaller）"""
    return bool(getattr(sys, "frozen", False))


def _hub_paths():
    """拿到工作台的 hub.paths 模块（能找到就返回，找不到返回 None）。"""
    if os.environ.get("AIHUB_DISABLE_HUB_PATHS"):
        return None
    try:
        here = Path(__file__).resolve()
        for parent in here.parents:
            cand = parent / "hub" / "paths.py"
            if cand.is_file():
                root = parent
                if str(root) not in sys.path:
                    sys.path.insert(0, str(root))
                from hub import paths as _hp   # type: ignore

                return _hp
    except Exception:
        pass
    return None


def _default_db_url() -> str:
    """
    数据库路径：迁入工作台后统一指向 **工作台的统一库** ``hub.db``。

    ★ ★ ★ 2026-12-10 修：★ ★ ★ **打包版也要用统一库** ★ ★ ★
    以前这里写的是「桌面版（打包成 APP）仍留在原处、仍用自己的库」，★★ ★ ★
    ★ ★ ★ 但**安装版本身就是工作台**！★★ ★ ★
    ★ ★ ★ 它跑的是同一个工作台、同一份数据，★★ ★ ★
    ★ ★ ★ 却连到老库 ``ai_trader.db``（表名还是迁移前的 ``watchlists``）★★ ★ ★
    ⇒ 新代码读 ``trading_*`` 表 ⇒ **查出来全是空的** ⇒ ★ ★ 「数据没了」★★ ★ ★

    ★ ★ ★ 现在的优先级：★★ ★ ★
      ① ``TQ_DB_URL``（显式指定，最优先）★★ ★ ★
      ② ``AIHUB_DB_FILE``（★ ★ ★ 工作台拉起模块进程时给的统一库路径 ★ ★ ★）
      ③ ``AIHUB_DATA_DIR`` + ``hub.db``
      ④ 工作台的 ``hub.paths``（开发版）★★ ★ ★
      ⑤ 兜底到模块自己的 ``data_dir()``
    """
    env_url = os.environ.get("TQ_DB_URL")
    if env_url:
        return env_url

    # ★ ★ ★ 2026-12-10：★ ★ ★ 工作台直接告诉我们统一库在哪 ★ ★ ★
    # ★ ★ ★ 打包版尤其重要：★ ★ ★ 它是独立进程，★ ★ ★ 拿不到 hub.paths 的重定向。★★ ★ ★
    env_db = os.environ.get("AIHUB_DB_FILE", "").strip()
    if env_db:
        return f"sqlite+aiosqlite:///{env_db}"
    env_data = os.environ.get("AIHUB_DATA_DIR", "").strip()
    if env_data:
        return f"sqlite+aiosqlite:///{os.path.join(env_data, 'hub.db')}"

    hp = _hub_paths()
    if hp is not None:
        try:
            return f"sqlite+aiosqlite:///{Path(hp.DATA_DIR) / 'hub.db'}"
        except Exception:
            return f"sqlite+aiosqlite:///{hp.DB_FILE}"

    data_dir = os.environ.get("TQ_DATA_DIR")
    if not data_dir and _is_frozen():
        # 打包模式：兜底到用户数据目录（绝不落在 cwd）
        data_dir = str(Path.home() / "Library" / "Application Support" / "老虎炒股")
    if data_dir:
        return f"sqlite+aiosqlite:///{os.path.join(data_dir, 'ai_trader.db')}"
    return "sqlite+aiosqlite:///./ai_trader.db"


def _default_db_url_sync() -> str:
    env_url = os.environ.get("TQ_DB_URL_SYNC")
    if env_url:
        return env_url

    # ★ ★ ★ 2026-12-10：★ ★ ★ 与异步版保持同一套优先级 ★ ★ ★
    env_db = os.environ.get("AIHUB_DB_FILE", "").strip()
    if env_db:
        return f"sqlite:///{env_db}"
    env_data = os.environ.get("AIHUB_DATA_DIR", "").strip()
    if env_data:
        return f"sqlite:///{os.path.join(env_data, 'hub.db')}"

    hp = _hub_paths()
    if hp is not None:
        try:
            return f"sqlite:///{Path(hp.DATA_DIR) / 'hub.db'}"
        except Exception:
            return f"sqlite:///{hp.DB_FILE}"

    data_dir = os.environ.get("TQ_DATA_DIR")
    if not data_dir and _is_frozen():
        data_dir = str(Path.home() / "Library" / "Application Support" / "老虎炒股")
    if data_dir:
        return f"sqlite:///{os.path.join(data_dir, 'ai_trader.db')}"
    return "sqlite:///./ai_trader.db"


class Settings(BaseSettings):
    # ==================== 应用基础配置 ====================
    APP_NAME: str = "炒股策略"
    DEBUG: bool = True
    API_PREFIX: str = "/api/v1"

    # ==================== 数据库配置 ====================
    # 工作台统一库（表带 trading_ 前缀）
    DATABASE_URL: str = _default_db_url()
    DATABASE_URL_SYNC: str = _default_db_url_sync()

    # ==================== Redis 缓存配置 ====================
    REDIS_URL: str = "redis://localhost:6379/0"
    REDIS_ENABLED: bool = False  # 无 Redis 时自动降级到内存缓存

    # ==================== JWT 认证配置 ====================
    SECRET_KEY: str = "ai-trader-pro-dev-secret-key-change-in-production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 天

    # ==================== 本地单用户模式 ====================
    LOCAL_SINGLE_USER_MODE: bool = True
    LOCAL_DEFAULT_USERNAME: str = "tiger"
    DEFAULT_SIMULATED_CAPITAL: float = 1000000.0

    # ==================== LLM 引擎配置 ====================
    # ★★ 铁律 3：模型配置**只由工作台维护**，本模块不读任何 .env，
    #    也不持有任何密钥。下面的字段只是**占位默认值**，
    #    真实配置在运行时由 ``app/services/hub_ai.py`` 从工作台拉取。
    #
    #    工作台地址（模块拿模型配置 + 代发对话）
    AIHUB_BASE_URL: str = os.environ.get("AIHUB_BASE_URL", "http://127.0.0.1:8900")

    # --- 本地引擎占位（实际由工作台下发）---
    LOCAL_LLM_PROVIDER: str = "openai_compatible"  # ollama | openai_compatible
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    LOCAL_MODEL_NAME: str = ""
    LOCAL_LLM_BASE_URL: str = ""
    LOCAL_LLM_MODEL: str = ""
    LOCAL_LLM_API_KEY: Optional[str] = None
    LOCAL_MODEL_ENABLED: bool = True
    LOCAL_TIMEOUT: float = 180.0

    # --- 在线引擎占位（实际由工作台下发）---
    MINIMAX_ENGINES: Optional[str] = None
    MINIMAX_GROUP_ID: Optional[str] = None
    MINIMAX_API_URL: str = ""
    MINIMAX_MODEL: str = ""
    CLOUD_TIMEOUT: float = 120.0

    # --- 路由策略 ---
    # auto: 本地优先，失败降级在线 | local: 仅本地 | cloud: 仅在线
    LLM_ROUTING_MODE: str = "auto"

    # ==================== 行情数据源配置 ====================
    MARKET_DATA_SOURCE: str = "akshare"
    AKSHARE_TIMEOUT: float = 15.0
    QUOTE_CACHE_TTL: int = 5  # 行情缓存秒数
    MOCK_MODE: bool = False  # 数据源不可用时是否返回模拟数据

    # ==================== 风控参数 ====================
    DEFAULT_MAX_POSITION_RATIO: float = 0.2  # 单只股票最大仓位比例 20%
    MAX_DAILY_LOSS_RATIO: float = 0.1  # 日内最大亏损比例 10%（熔断阈值）
    MAX_TOTAL_EXPOSURE: float = 0.8  # 总持仓上限占总资产比例 80%
    COMMISSION_RATE: float = 0.00025  # 佣金费率（万2.5）
    STAMP_TAX_RATE: float = 0.0005  # 印花税率（卖出单向收取）

    class Config:
        # ★★ env_file = None —— 本模块**不再读任何 .env 文件**。
        #   铁律 3：密钥只存工作台的 data/.env，模块只通过
        #   hub.ai / hub_ai 拿「引擎配置 + 代发对话」。
        #   （旧版本会扫 ~/Library/Application Support/老虎炒股/.env，
        #    那里有明文 MiniMax 密钥 —— 迁入工作台时已彻底切断。）
        env_file = None
        case_sensitive = True
        extra = "ignore"


def reload_settings() -> "Settings":
    """重新加载配置（保留旧接口，迁入工作台后不再需要动态 env_file）"""
    try:
        Settings.model_config["env_file"] = None
    except Exception:
        try:
            Settings.Config.env_file = None
        except Exception:
            pass
    return Settings()


# ---------- 读取配置（带容错） ----------
def _load_settings():
    try:
        return Settings()
    except Exception as e:
        print(f"[Config] ⚠️ 配置解析失败（{e}），已忽略使用默认配置启动")
        try:
            class _SafeSettings(Settings):
                class Config:
                    env_file = None
                    case_sensitive = True
                    extra = "ignore"

            return _SafeSettings()
        except Exception:
            return Settings.model_construct()  # 兜底：纯默认


# 全局配置实例（单例模式）
settings = _load_settings()


# ---------- 强制把数据库指向工作台统一库 ----------
# ★ 迁入工作台后，工作台里的服务进程一律用工作台的统一库 hub.db。
# ★ ★ ★ 2026-12-10 修：★ ★ ★ **打包版也必须用统一库** ★ ★ ★
# ★ ★ ★ 以前这里写着「桌面版（打包）走原用户数据目录，不受影响」，★★ ★ ★
# ★ ★ ★ 但**安装版就是工作台**，★★ ★ ★ 它连到老库（表名还是迁移前的）⇒
# ★ ★ ★ 新代码读 trading_* 表 ⇒ **自选股/持仓全空** ⇒ ★ ★ 「数据没了」★★ ★ ★
# ★ ★ ★ 现在统一走「环境变量 → 工作台 hub.paths → 兜底」这条链，★ ★ ★
# ★ ★ ★ 打包版靠环境变量（AIHUB_DB_FILE）拿到统一库位置。★★ ★ ★
if not os.environ.get("TQ_DATA_DIR") and not os.environ.get("TQ_DB_URL"):
    env_db = os.environ.get("AIHUB_DB_FILE", "").strip()
    env_data = os.environ.get("AIHUB_DATA_DIR", "").strip()
    if env_db:
        settings.DATABASE_URL = f"sqlite+aiosqlite:///{env_db}"
        settings.DATABASE_URL_SYNC = f"sqlite:///{env_db}"
    elif env_data:
        _db = os.path.join(env_data, "hub.db")
        settings.DATABASE_URL = f"sqlite+aiosqlite:///{_db}"
        settings.DATABASE_URL_SYNC = f"sqlite:///{_db}"
    else:
        hp = _hub_paths()
        if hp is not None:
            try:
                _db = str(Path(hp.DATA_DIR) / "hub.db")
            except Exception:
                _db = str(hp.DB_FILE)
            settings.DATABASE_URL = f"sqlite+aiosqlite:///{_db}"
            settings.DATABASE_URL_SYNC = f"sqlite:///{_db}"
