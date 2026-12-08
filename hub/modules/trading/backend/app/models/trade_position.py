"""
持仓模型模块

记录用户当前持有的所有股票仓位，包含成本价、现价和浮动盈亏。
每次成交后自动更新：买入增加持仓，卖出减少持仓（持仓为0时删除记录）。
"""

from datetime import datetime
from typing import Optional, Dict

from sqlalchemy import String, Float, Integer, DateTime, ForeignKey, JSON, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.table_prefix import tbl


class TradePosition(Base):
    """持仓表 - 记录用户当前股票仓位"""

    __tablename__ = tbl("trade_positions")

    # ==================== 基础字段 ====================
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主键ID")

    # ==================== 关联用户 ====================
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey(tbl("users") + ".id", ondelete="CASCADE"), nullable=False, index=True, comment="所属用户ID"
    )

    # ==================== 持仓标的 ====================
    stock_code: Mapped[str] = mapped_column(String(20), nullable=False, comment="股票代码")

    # ==================== 仓位信息 ====================
    quantity: Mapped[int] = mapped_column(Integer, default=0, nullable=False, comment="持有数量（股）")
    avg_cost: Mapped[float] = mapped_column(Float, default=0.0, comment="平均成本价（人民币元）")
    current_price: Mapped[Optional[float]] = mapped_column(Float, comment="当前市价（人民币元，定时更新）")
    market_value: Mapped[Optional[float]] = mapped_column(Float, comment="市值（元 = quantity * current_price）")

    # ==================== 成本币种与汇率（v3.3）================
    # ★ 虎哥的实际用法：港股成本按**人民币**录入（券商 App 的换算成本），
    #   但行情是港币 → 必须换算才能算盈亏。
    #   所以要记住三件事：
    #     cost_currency     成本记的什么币（CNY / HKD）
    #     cost_fx_rate      **录入时锁定**的汇率（1 HKD = ? CNY）
    #     cost_price_native 原币种下的成本价（港币时用）
    #   ★ 为什么锁定汇率：汇率一变历史成本就被改写 → 盈亏跟着变，用户会看到假盈亏。
    cost_currency: Mapped[str] = mapped_column(
        String(8), default="CNY", nullable=False, comment="成本币种：CNY/HKD"
    )
    cost_fx_rate: Mapped[Optional[float]] = mapped_column(
        Float, comment="录入时锁定的汇率（1 原币 = ? 人民币）"
    )
    cost_price_native: Mapped[Optional[float]] = mapped_column(
        Float, comment="原币种成本价（如港币成本）"
    )

    # ==================== 账户归属（v3.4）================
    # ★ 实仓 vs 虚拟仓分离：
    #   real    = 用户手工录入的真实持仓（券商账户里的实际仓位）
    #   virtual = 模拟交易产生的持仓（纸上账户）
    #   两者独立统计：驾驶舱/交易台各自独立展示，资金互不干扰。
    account_type: Mapped[str] = mapped_column(
        String(10), default="virtual", nullable=False, index=True,
        comment="账户归属：real=实仓 / virtual=虚拟仓"
    )

    # ==================== 盈亏计算 ====================
    unrealized_pnl: Mapped[float] = mapped_column(Float, default=0.0, comment="浮动盈亏（元 = (current_price - avg_cost) * quantity）")

    # ==================== 时间戳 ====================
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, comment="最后更新时间"
    )

    # ==================== 扩展信息 ====================
    extra_info: Mapped[Dict] = mapped_column(JSON, default=dict, comment="额外信息")

    # ==================== 唯一约束 ====================
    __table_args__ = (
        # ★ v3.6.6 唯一约束必须**包含 account_type**
        #   原来只有 (user_id, stock_code) → 同一只票在实仓和虚拟仓各有一条时，
        #   插入第二条会撞 UNIQUE 约束（批量录入报 IntegrityError）。
        #   v3.4 引入实仓/虚仓分离后，同一只票两边都该能持有 → 约束要带上账户类型。
        UniqueConstraint(
            "user_id", "stock_code", "account_type", name="uq_user_stock_account_position"
        ),
    )

    # ==================== 关系映射 ====================
    user: Mapped["User"] = relationship("User", back_populates="positions")

    @property
    def is_empty(self) -> bool:
        """判断仓位是否为空（用于清理）"""
        return self.quantity <= 0

    @staticmethod
    def calc_unrealized_pnl(quantity: int, current_price: float, avg_cost: float) -> float:
        """计算浮动盈亏：(现价 - 成本价) * 数量"""
        return (current_price - avg_cost) * quantity

    def __repr__(self):
        return f"<TradePosition(user={self.user_id}, code={self.stock_code}, qty={self.quantity})>"


# 延迟导入修复（避免循环引用）
from app.models.user import User  # noqa: E402
