"""
委托订单模型模块

记录用户的所有交易委托，包括买入/卖出方向、数量、价格、状态和关联策略。
支持订单全生命周期追踪：pending（待撮合）→ filled（已成交）/ cancelled（已撤销）。
"""

from datetime import datetime
from typing import Optional, Dict

from sqlalchemy import String, Float, Integer, DateTime, Enum, JSON, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.table_prefix import tbl
import enum


class OrderDirection(str, enum.Enum):
    """委托方向枚举"""
    BUY = "buy"      # 买入
    SELL = "sell"    # 卖出


class OrderStatus(str, enum.Enum):
    """订单状态枚举"""
    PENDING = "pending"   # 待撮合（已提交，等待成交）
    FILLED = "filled"     # 已成交（全部成交）
    PARTIAL_FILL = "partial_fill"  # 部分成交
    CANCELLED = "cancelled"       # 已撤销


class TradeOrder(Base):
    """委托订单表 - 记录交易委托详情"""

    __tablename__ = tbl("trade_orders")

    # ==================== 基础字段 ====================
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主键ID")

    # ==================== 关联用户 ====================
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey(tbl("users") + ".id", ondelete="CASCADE"), nullable=False, index=True, comment="所属用户ID"
    )

    # ==================== 交易标的 ====================
    stock_code: Mapped[str] = mapped_column(String(20), nullable=False, comment="股票代码")

    # ==================== 委托信息 ====================
    direction: Mapped[OrderDirection] = mapped_column(Enum(OrderDirection), nullable=False, comment="买卖方向")
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, comment="委托数量（股）")
    price: Mapped[float] = mapped_column(Float, nullable=True, comment="委托价格（元，None=市价单）")

    # ==================== 委托类型 ====================
    order_type: Mapped[str] = mapped_column(
        String(12), default="limit", nullable=False, comment="委托类型：limit限价/market市价"
    )

    # ==================== 状态字段 ====================
    status: Mapped[OrderStatus] = mapped_column(
        Enum(OrderStatus),
        default=OrderStatus.PENDING,
        nullable=False,
        index=True,
        comment="订单状态"
    )

    # ==================== 成交信息 ====================
    filled_quantity: Mapped[int] = mapped_column(Integer, default=0, comment="已成交数量（股）")
    filled_price: Mapped[Optional[float]] = mapped_column(Float, comment="平均成交价（元）")
    commission: Mapped[Optional[float]] = mapped_column(Float, comment="手续费（元）")

    # ==================== 策略关联 ====================
    strategy_name: Mapped[Optional[str]] = mapped_column(
        String(50), comment="触发策略名称（如：smart_filter_v1, llm_deduction_v1）"
    )

    # ==================== 扩展信息 ====================
    extra_info: Mapped[Dict] = mapped_column(JSON, default=dict, comment="额外信息 {signal_source, reason, etc.}")

    # ==================== 时间戳 ====================
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, comment="创建时间")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间"
    )

    # ==================== 关系映射 ====================
    user: Mapped["User"] = relationship("User", back_populates="orders")

    def __repr__(self):
        return f"<TradeOrder(id={self.id}, code={self.stock_code}, dir={self.direction.value}, status={self.status.value})>"


# 延迟导入修复（避免循环引用）
from app.models.user import User  # noqa: E402
