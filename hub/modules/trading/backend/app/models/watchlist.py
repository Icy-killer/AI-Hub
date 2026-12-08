"""
自选股管理模块 - 数据库模型

定义 watchlists 表，存储用户自定义关注的股票列表。
支持按行业分类、记录成本价和持仓数量等投资分析维度。
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import (
    Column,
    Integer,
    String,
    Float,
    DateTime,
    ForeignKey,
    Index,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.core.database import Base
from app.core.table_prefix import tbl


class Watchlist(Base):
    """用户自选股表

    字段说明:
        id: 主键ID
        user_id: 关联用户ID (外键)
        stock_code: 股票代码，格式如 '600519.SH' / '00700.HK' / 'AAPL'
        stock_name: 股票名称（辅助展示）
        industry: 行业分类标签，便于板块分析
        cost_basis: 持仓成本价（可选，用于盈亏计算）
        quantity: 当前持仓数量（A股以手为单位，1手=100股）
        created_at: 创建时间戳

    索引策略:
        - idx_watchlist_user: 加速用户维度的自选股查询
        - idx_watchlist_code: 加速股票代码唯一性校验
    """

    __tablename__ = tbl("watchlists")

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(
        Integer,
        ForeignKey(tbl("users") + ".id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="关联用户ID",
    )
    stock_code = Column(
        String(20),
        nullable=False,
        comment="股票代码 (6位A股/5位港股/ticker美股)",
    )
    stock_name = Column(
        String(100),
        nullable=True,
        comment="股票名称",
    )
    industry = Column(
        String(50),
        nullable=True,
        comment="行业分类 (如: 白酒/半导体/新能源)",
    )
    cost_basis = Column(
        Float,
        nullable=True,
        comment="持仓成本价",
    )
    quantity = Column(
        Integer,
        default=0,
        nullable=False,
        comment="持仓数量 (股)",
    )
    created_at = Column(
        DateTime,
        default=datetime.utcnow,
        nullable=False,
        comment="创建时间",
    )

    # ==================== 关系映射 ====================
    user = relationship("User", back_populates="watchlists")

    # ==================== 索引与约束 ====================
    __table_args__ = (
        # 同一用户不可重复添加同一只股票
        UniqueConstraint("user_id", "stock_code", name="uq_watchlist_user_code"),
        Index("idx_watchlist_user_code", "user_id", "stock_code"),
    )

    def __repr__(self) -> str:
        return f"<Watchlist(id={self.id}, code={self.stock_code}, name={self.stock_name})>"
