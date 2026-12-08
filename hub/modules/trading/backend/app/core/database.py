"""
数据库连接与会话管理模块

提供 SQLAlchemy 异步引擎和会话工厂，支持依赖注入。
数据库类型通过 settings.DATABASE_URL 自动识别：
    - SQLite (开发)      → sqlite+aiosqlite://
    - PostgreSQL (生产)  → postgresql+asyncpg://
"""

import os
from pathlib import Path

from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy import event

from app.core.config import settings


def _normalize_db_url(url: str) -> str:
    """把常见 URL 规范化为 SQLAlchemy 异步驱动格式"""
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+asyncpg://", 1)
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+asyncpg://", 1)
    if url.startswith("sqlite://") and "+aiosqlite" not in url:
        return url.replace("sqlite://", "sqlite+aiosqlite://", 1)
    return url


DB_URL = _normalize_db_url(settings.DATABASE_URL)

# SQLite 需要允许跨线程使用（FastAPI 线程池场景）
if DB_URL.startswith("sqlite"):
    engine = create_async_engine(
        DB_URL,
        echo=settings.DEBUG,
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine.sync_engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, connection_record):
        """开启 WAL 模式提升并发读写性能"""
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        # ★ v3.4：加 busy_timeout
        #   SQLite 同一时刻只允许一个写事务。情报采集器在后台写库时，
        #   前端的写入请求会撞上 → 默认行为是立刻报 "database is locked"，
        #   设了 busy_timeout 就会等待锁释放（最多 10 秒）而不是直接失败/挂死。
        cursor.execute("PRAGMA busy_timeout=10000")
        cursor.close()
else:
    engine = create_async_engine(
        DB_URL,
        echo=settings.DEBUG,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=20,
    )

# ==================== 会话工厂配置 ====================
async_session_factory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,  # 提交后不刷新对象状态
)


# ==================== 基类定义 ====================
class Base(DeclarativeBase):
    """所有 ORM 模型的基础类"""

    pass


# ==================== 依赖注入函数 ====================
async def get_db() -> AsyncSession:
    """
    FastAPI 依赖注入：为每个请求提供独立的数据库会话。

    Usage:
        @router.get("/items")
        async def read_items(db: AsyncSession = Depends(get_db)):
            ...
    """
    session = async_session_factory()
    try:
        yield session
    finally:
        await session.close()


async def init_db():
    """初始化数据库表结构（首次启动时调用）"""
    import app.models  # noqa: F401 确保所有模型被导入
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # ★ create_all 不会给已有表加列 → 跑一遍补列迁移
        try:
            from app.core.migrations import run_migrations

            await run_migrations(conn)
        except Exception as e:
            print(f"[Migration] 迁移执行失败（不影响启动）：{e}")
