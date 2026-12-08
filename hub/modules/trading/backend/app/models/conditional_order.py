"""
条件单模型（v3.6.6）

虎哥需求：虚拟仓要能在持仓行上直接买卖，甚至支持条件单。

条件单 = 预设触发条件 + 触发后自动委托：
    · 价格触发：涨到 X 元自动卖出 / 跌到 Y 元自动买入
    · 涨跌幅触发：当日涨 N% 自动卖出 / 跌 N% 自动买入

与普通委托的区别：
    普通委托  → 提交后立即进入撮合队列
    条件单  → 挂起等待触发，命中后自动转成普通委托

状态流转：
    pending（监控中）→ triggered（已触发）→ filled（已成交）
                     → cancelled（已撤销）→ expired（已过期）
"""
from datetime import datetime
from typing import Optional

from sqlalchemy import String, Float, Integer, DateTime, Enum, JSON, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.table_prefix import tbl
import enum


class ConditionType(str, enum.Enum):
    """条件类型"""
    PRICE_ABOVE = "price_above"    # 价格 >= X
    PRICE_BELOW = "price_below"    # 价格 <= Y
    CHANGE_UP = "change_up"        # 当日涨幅 >= N%
    CHANGE_DOWN = "change_down"    # 当日跌幅 >= N%


class ConditionStatus(str, enum.Enum):
    """条件单状态"""
    PENDING = "pending"      # 监控中
    TRIGGERED = "triggered"  # 已触发（已转成普通委托）
    FILLED = "filled"        # 已成交
    CANCELLED = "cancelled"  # 已撤销
    EXPIRED = "expired"      # 已过期


class ConditionalOrder(Base):
    """条件单表"""

    __tablename__ = tbl("conditional_orders")

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主键ID")

    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey(tbl("users") + ".id", ondelete="CASCADE"), nullable=False, index=True, comment="所属用户ID"
    )

    # ==================== 标的与方向 ====================
    stock_code: Mapped[str] = mapped_column(String(20), nullable=False, index=True, comment="股票代码")
    stock_name: Mapped[Optional[str]] = mapped_column(String(40), comment="股票名称")
    direction: Mapped[str] = mapped_column(String(8), nullable=False, comment="方向：buy/sell")
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, comment="数量（股）")

    # ==================== 触发条件 ====================
    condition_type: Mapped[str] = mapped_column(
        String(24), nullable=False, comment="条件类型：price_above/price_below/change_up/change_down"
    )
    trigger_value: Mapped[float] = mapped_column(Float, nullable=False, comment="触发值（价格或涨跌幅%）")
    limit_price: Mapped[Optional[float]] = mapped_column(Float, comment="触发后的委托价格（留空=市价）")

    # ==================== 状态 ====================
    status: Mapped[str] = mapped_column(
        String(16), default="pending", nullable=False, index=True, comment="状态"
    )
    triggered_at: Mapped[Optional[datetime]] = mapped_column(DateTime, comment="触发时间")
    triggered_price: Mapped[Optional[float]] = mapped_column(Float, comment="触发时的价格")
    order_id: Mapped[Optional[int]] = mapped_column(Integer, comment="触发后生成的委托ID")
    note: Mapped[Optional[str]] = mapped_column(Text, comment="备注")

    # ==================== 有效期 ====================
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime, comment="过期时间（留空=永久）")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now, nullable=False, comment="创建时间"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now, onupdate=datetime.now, nullable=False, comment="更新时间"
    )

    extra_info: Mapped[Optional[dict]] = mapped_column(JSON, comment="扩展信息")
