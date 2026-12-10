"""
炒股策略 · FastAPI 主入口（迁入贾虎 AI 工作台版）

启动方式（工作台里由 supervisor 拉起）：
    uvicorn main:app --host 0.0.0.0 --port 8910

API 文档：
    Swagger UI: http://127.0.0.1:8910/docs
    ReDoc:      http://127.0.0.1:8910/redoc

★ 迁入工作台后的三点：
    1. 数据在工作台统一库 ``~/AI-Hub/data/hub.db``，本模块的表带
       ``trading_`` 前缀。
    2. 模型配置与密钥**不在本模块**，统一由工作台下发
       （见 ``app/services/hub_ai.py``）。
    3. 端口 8910（工作台分配）。
"""

import os
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.core.database import init_db
from app.core.cache import init_cache


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    # ==================== 启动阶段 ====================
    print("=" * 60)
    print(f"  {settings.APP_NAME} 启动中...")
    print("=" * 60)

    try:
        await init_db()
        print("[DB] Database tables initialized")
    except Exception as e:
        print(f"[DB] Warning: Database initialization failed: {e}")

    # ★ v3.4.1 自动备份 + 启动自检
    #   每次启动先给当前库做一份一致性快照（SQLite backup API），
    #   万一用户误清数据，可以从 backups/ 回滚。
    #
    # ★★ 迁入工作台后必须**放到线程里跑**：工作台统一库 hub.db 有几十 MB，
    #   同步 sqlite3 备份会**阻塞事件循环**，导致后面的
    #   「向工作台拉模型配置」HTTP 请求超时失败。
    import asyncio as _asyncio

    try:
        from app.services.backup_service import backup_service

        # backup() 内部已把重活放到线程里跑，不阻塞事件循环
        bk = await backup_service.backup(tag="auto")
        if bk.get("ok"):
            print(f"[Backup] {bk['message']}")
        hc = backup_service.health_check()
        if hc.get("empty") and hc.get("backups"):
            print(f"[Backup] ⚠️  {hc['hint']}")
    except Exception as e:
        print(f"[Backup] Warning: 自动备份失败（不影响启动）: {e}")

    try:
        await init_cache()
        print("[Cache] Redis connected")
    except Exception as e:
        print(f"[Cache] Warning: Redis connection failed: {e}")

    # ★ 从工作台同步统一模型配置（模型只由工作台一处维护）
    #   本模块**不持有任何密钥**：引擎地址/模型名从工作台取，
    #   真正的请求由工作台代发（POST /api/ai/chat）。
    #   工作台不可用时静默降级（不影响启动，只是 AI 功能不可用）。
    try:
        from app.services.llm_engine import dispatcher

        ok = False
        # ★ 重试 3 次：刚启动时工作台可能正忙（探活其它 provider），
        #   单次失败不代表工作台不可用。
        for attempt in range(3):
            ok = await dispatcher.sync_from_hub()
            if ok:
                break
            if attempt < 2:
                print(f"[AI] 工作台暂未响应，第 {attempt + 2} 次重试…")
                await _asyncio.sleep(1.5)
        if ok:
            print(f"[AI] 模型配置已从工作台同步（{dispatcher.local_engine.source}）")
        else:
            print("[AI] 工作台未响应，AI 功能暂不可用（不影响其它功能）")
    except Exception as e:
        print(f"[AI] Warning: 工作台同步失败（不影响启动）: {e}")

    # ==================== 后台预热股票符号表 ====================
    # 目的：首次搜索不用等 5-10 秒建索引。
    # 走磁盘快照时秒开；无快照时后台线程构建，不阻塞服务启动。
    import asyncio as _asyncio

    async def _warmup_symbols():
        try:
            from app.services.search_service import symbol_service
            await symbol_service.warmup()
        except Exception as e:
            print(f"[Warmup] Warning: symbol warmup failed: {e}")

    _asyncio.create_task(_warmup_symbols())

    # 行业映射预热（新增自选股时直接带行业标签，不让用户等）
    async def _warmup_industry():
        try:
            from app.services.industry_service import industry_service
            await industry_service.get_map()
        except Exception as e:
            print(f"[Warmup] Warning: industry warmup failed: {e}")

    _asyncio.create_task(_warmup_industry())

    # ★ v3.6.6 启动条件单监控（后台每 15 秒扫一遍）
    try:
        from app.services.conditional_order_service import conditional_order_service
        await conditional_order_service.start()
    except Exception as e:
        print(f"[条件单] 启动失败（不影响服务）：{e}")

    # ★ v3.4 情报采集器：驾驶舱「实时事件流」之前永远是空的，
    #   因为根本没人往 intelligence_events 灌数据。这里启动后台采集任务。
    async def _start_collector():
        try:
            from app.services.intelligence_collector import intelligence_collector

            intelligence_collector.start(interval=300)
        except Exception as e:
            print(f"[Collector] 启动失败（不影响服务）：{e}")

    _asyncio.create_task(_start_collector())

    yield  # 应用运行中...

    # ==================== 关闭阶段 ====================
    print("\n" + "=" * 60)
    print(f"  {settings.APP_NAME} 正在关闭...")
    print("=" * 60)

    # 停止情报采集
    try:
        from app.services.intelligence_collector import intelligence_collector

        await intelligence_collector.stop()
    except Exception:
        pass

    # ★ v3.6.6 停止条件单监控
    try:
        from app.services.conditional_order_service import conditional_order_service

        await conditional_order_service.stop()
    except Exception:
        pass


# ==================== FastAPI 应用实例 ====================
app = FastAPI(
    title=settings.APP_NAME,
    description="AI-Trader Pro 量化交易平台 - AI驱动的智能化股票交易决策系统",
    version="1.0.0-mvp",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

# ==================== CORS 中间件 ====================
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 开发环境允许所有来源，生产环境改为具体域名
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ==================== 健康检查接口 ====================
@app.get(
    "/health",
    tags=["系统"],
    summary="健康检查",
    description="返回应用运行状态，用于负载均衡器健康探测",
)
async def health_check():
    """
    健康检查端点

    返回应用当前运行状态。负载均衡器和容器编排系统（如 Kubernetes）
    会使用此接口进行健康探测。
    """
    return {
        "status": "healthy",
        "version": "1.0.0-mvp",
        "environment": "development" if settings.DEBUG else "production",
    }


# ==================== API 路由注册 ====================
from app.api.v1 import (
    export,
    auth, market, trade, llm, intelligence, risk, watchlist, backtest, analysis, search,
    fundamentals, meta,
)
from app.api.v1 import settings as settings_api
from app.api.v1 import account as account_api
from app.api.v1 import llm_providers as llm_providers_api
from app.api.v1 import backup as backup_api
from app.api.v1 import screener as screener_api
from app.api.v1 import conditional_orders as conditional_orders_api
from app.api.v1 import ai_advisor as ai_advisor_api
from app.api.v1 import chip as chip_api

app.include_router(auth.router, prefix=settings.API_PREFIX)
app.include_router(market.router, prefix=settings.API_PREFIX)
app.include_router(trade.router, prefix=settings.API_PREFIX)
app.include_router(llm.router, prefix=settings.API_PREFIX)
app.include_router(intelligence.router, prefix=settings.API_PREFIX)
app.include_router(risk.router, prefix=settings.API_PREFIX)
app.include_router(watchlist.router, prefix=settings.API_PREFIX)
app.include_router(backtest.router, prefix=settings.API_PREFIX)
app.include_router(analysis.router, prefix=settings.API_PREFIX)
app.include_router(export.router, prefix=settings.API_PREFIX)
app.include_router(fundamentals.router, prefix=settings.API_PREFIX)
app.include_router(meta.router, prefix=settings.API_PREFIX)
app.include_router(settings_api.router, prefix=settings.API_PREFIX)
app.include_router(account_api.router, prefix=settings.API_PREFIX)
app.include_router(llm_providers_api.router, prefix=settings.API_PREFIX)
app.include_router(backup_api.router, prefix=settings.API_PREFIX)
app.include_router(screener_api.router, prefix=settings.API_PREFIX)
app.include_router(conditional_orders_api.router, prefix=settings.API_PREFIX + "/conditional-orders")
app.include_router(ai_advisor_api.router, prefix=settings.API_PREFIX + "/ai-advisor")
# ★ ★ ★ 2026-12-10：★ ★ ★ 筹码分布 + 龙虎榜 ★ ★ ★
app.include_router(chip_api.router, prefix=settings.API_PREFIX)


# ==================== 前端静态托管（打包成 APP 后单端口访问） ====================
# ⚠️ 不能用 app.mount("/", StaticFiles(...))：
#    Starlette 匹配规则里 Mount("/") 返回 FULL 匹配，会**抢先**接管所有请求，
#    导致 /api/v1/* 全部 404（新版 FastAPI 的 include_router 是懒加载的 _IncludedRouter，
#    只返回 PARTIAL 匹配，排在后面的 Mount 反而先命中）。
#    → 改用 ASGI 中间件精确分流：非 API 路径走静态资源，API 路径原样透传。
class StaticFrontendMiddleware:
    """非 API 路径 → 前端静态资源；API 路径 → 原样透传给路由"""

    # ★ 这些前缀必须透传，否则会被静态资源接管 → 404。
    #   /llm/health 是注册在根路径的系统接口（见下方 @app.get("/llm/health")），
    #   漏了它会导致前端的「LLM 引擎状态」面板永远拿不到数据。
    API_PREFIXES = ("/api", "/health", "/docs", "/redoc", "/openapi.json", "/llm/health")

    def __init__(self, app, static_dir):
        from fastapi.staticfiles import StaticFiles
        self.app = app
        self.static_dir = static_dir
        self.static_app = StaticFiles(directory=str(static_dir), html=True)

    # ★ ★ ★ 2026-12-10 修：★ ★ ★ **兼容 PyInstaller 的「嵌套目录」布局** ★ ★ ★
    # ★ ★ ★ 打包后每个静态文件都会变成 **同名目录**，★ ★ ★ 真正的文件在目录里面：
    #     web/index.html/index.html
    #     web/v5-core.css/v5-core.css
    # ★ ★ ★ Starlette 的 StaticFiles **只认「同名目录里的那个文件」**（/index.html 可以），
    # ★ ★ ★ 但 **目录根**（/）不会去找 ⇒ GET / 直接 404。★★ ★ ★
    # ★ ★ ★ 所以这里手工把 / 映射到 index.html，★★ ★ ★ 并对静态文件做「目录穿透」。★★ ★ ★
    def _resolve_nested(self, path: str):
        """返回可直接读取的真实文件路径，或 None（表示按普通方式处理）。"""
        from pathlib import Path

        base = Path(self.static_dir)
        if path in ("", "/"):
            cand = base / "index.html"
            if cand.is_dir() and (cand / "index.html").is_file():
                return cand / "index.html"
            return None
        # 相对路径逐段走；任何一段是目录 ⇒ 在它里面找**下一段同名文件**
        rel = path.lstrip("/")
        if not rel:
            return None
        try:
            cur = base
            parts = [p for p in rel.split("/") if p and p != "."]
            for i, part in enumerate(parts):
                if part == "..":
                    return None
                cand = cur / part
                if cand.is_file():
                    # ★ 走到最后一段之前就是文件 ⇒ 不该发生，但保险起见继续 ★
                    cur = cand
                    continue
                if not cand.is_dir():
                    return None
                # ★ ★ ★ cand 是目录：★ ★ ★
                #   · 如果它是**最后一段** ⇒ 找同名文件穿透（index.html 那种）★★ ★
                #   · 否则 ⇒ 它是**前缀目录**（assets/、vendor/ 那种）★★ ★
                #     ⇒ 下一段就在它里面，**直接进去**，★ ★ ★ 不要求目录名重复 ★ ★
                if i == len(parts) - 1:
                    found = self._find_same_name(cand, part)
                    if found is not None:
                        return found
                    return None
                cur = cand
            if cur.is_file():
                return cur
        except OSError:
            return None
        return None

    @staticmethod
    def _find_same_name(directory, name, depth: int = 3):
        """
        在 ``directory`` 里找名为 ``name`` 的文件（★ ★ ★ 支持多层嵌套 ★ ★ ★）

        PyInstaller 的嵌套布局有两种深度：
          · ``web/index.html/index.html``      （1 层）
          · ``assets/bg-trader.jpg/bg-trader.jpg``（1 层，但前缀目录也变了）
        有时还会更深，所以递归找。
        """
        from pathlib import Path

        direct = Path(directory) / name
        if direct.is_file():
            return direct
        if depth <= 0:
            return None
        try:
            for child in sorted(Path(directory).iterdir()):
                if child.is_dir():
                    found = StaticFrontendMiddleware._find_same_name(child, name, depth - 1)
                    if found is not None:
                        return found
        except OSError:
            return None
        return None

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            path = scope.get("path", "/")
            # startswith 会误伤同前缀的静态文件名（如 /apiary.js），
            # 这里要求「完全相等」或「前缀 + 斜杠」才算 API 路径。
            is_api = any(
                path == p or path.startswith(p.rstrip("/") + "/")
                for p in self.API_PREFIXES
            )
            if not is_api:
                # ★ ★ ★ 先试「嵌套目录穿透」★★ ★ ★
                real = self._resolve_nested(path)
                if real is not None:
                    from starlette.responses import FileResponse
                    await FileResponse(str(real))(scope, receive, send)
                    return
                await self.static_app(scope, receive, send)
                return
        await self.app(scope, receive, send)


def _mount_frontend() -> None:
    try:
        from app.core.paths import web_dir, ensure_dirs, seed_builtin_data
        ensure_dirs()
        n = seed_builtin_data()
        if n:
            print(f"[Main] 已释放内置种子数据 {n} 个文件")

        web = web_dir()
        if not web.exists() or not (web / "index.html").exists():
            # ★ ★ ★ 2026-12-10 修：★ ★ ★ **不要静默 return** ★ ★ ★
            # ★ ★ ★ 以前这里直接 return，★ ★ ★ 静态中间件没挂上，★ ★ ★
            # ★ ★ ★ 用户看到的就是「服务起不来 / 页面 404」，★ ★ ★ 一点线索都没有。★★ ★ ★
            # ★ ★ ★ ⇒ 现在**大声报出来**，★ ★ ★ 让人一眼看出是资源没打进来。★★ ★
            print(f"[Main] ★ 前端资源缺失：{web} 下没有 index.html ★")
            print(f"[Main] ★ 该目录是否存在：{web.exists()} ★")
            print(f"[Main] ★ ⇒ 静态页面无法访问（GET / 会 404），请检查打包是否带上了 frontend/src ★")
            return
        app.add_middleware(StaticFrontendMiddleware, static_dir=web)
        print(f"[Main] 前端静态资源已挂载：{web}")
    except Exception as e:
        print(f"[Main] 前端挂载失败（不影响 API 使用）：{e}")


_mount_frontend()
app.include_router(search.router, prefix=settings.API_PREFIX)


# ==================== LLM 双引擎状态 ====================
@app.get(
    "/llm/health",
    tags=["系统"],
    summary="LLM 双引擎健康检查",
    description="查看本地 Qwen3.6-35B 与在线 MiniMax M3 的可用状态与调用统计",
)
async def llm_health():
    """返回 LLM 双引擎状态快照（用于前端「我的」页展示）"""
    from app.services.llm_engine import dispatcher

    return await dispatcher.health_check()


# ==================== 全局异常处理 ====================
@app.exception_handler(Exception)
async def global_exception_handler(request, exc: Exception):
    """
    全局异常处理器

    捕获所有未处理的异常，返回统一的错误响应格式。
    生产环境应隐藏详细错误信息，仅记录日志。
    """
    import traceback

    print(f"\n[ERROR] {request.method} {request.url.path}: {exc}")
    print(traceback.format_exc())
    print()

    # 必须返回 JSONResponse，FastAPI 不接受裸 dict 作为异常响应
    return JSONResponse(
        status_code=500,
        content={
            "code": 500,
            "message": "Internal Server Error" if not settings.DEBUG else str(exc),
            "details": str(exc) if settings.DEBUG else None,
        },
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        # ★ 迁入工作台后固定用 8910（工作台分配的端口，避开其它模块）
        port=int(os.environ.get("TQ_PORT", "8910")),
        reload=settings.DEBUG,
        log_level="debug" if settings.DEBUG else "info",
    )
