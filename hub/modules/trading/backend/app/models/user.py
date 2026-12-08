"""
用户模型模块

存储平台用户基本信息、风险偏好和模拟资金账户。
支持多用户隔离，为每个用户独立管理持仓、自选股和交易记录。
"""

from datetime import datetime
from typing import Optional, Dict

from sqlalchemy import String, Integer, Float, DateTime, JSON, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.table_prefix import tbl


class User(Base):
    """用户表 - 存储平台账户信息"""

    __tablename__ = tbl("users")

    # ==================== 基础字段 ====================
    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True, comment="主键ID"
    )
    username: Mapped[str] = mapped_column(
        String(50), unique=True, index=True, nullable=False, comment="用户名"
    )
    email: Mapped[Optional[str]] = mapped_column(
        String(120), nullable=True, comment="邮箱"
    )
    # bcrypt 哈希后的密码，绝不存储明文
    hashed_password: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, comment="密码哈希(bcrypt)"
    )

    # ==================== 风险偏好配置 ====================
    # risk_profile 使用 JSON 存储，支持灵活的风险评估维度
    # 示例: {"level": "moderate", "max_drawdown": 0.15, "preferred_sectors": ["白酒"]}
    risk_profile: Mapped[Dict] = mapped_column(
        JSON, default=dict, comment="风险偏好配置"
    )

    # ==================== 模拟资金账户（虚拟仓）===================
    simulated_capital: Mapped[float] = mapped_column(
        Float, default=1000000.0, comment="初始模拟资金（元）"
    )

    # ==================== 真实账户（实仓）===================
    # ★ v3.4：驾驶舱/交易台拆成「虚拟账户」与「实际账户」两个独立视图。
    #   实仓 = 用户手工录入的真实持仓（entry_source=manual）；
    #   实盘现金 = 用户在真实券商账户里的可用资金（自己填）。
    #   两者完全独立，互不影响 —— 虚拟仓的盈亏不污染实盘判断。
    real_cash: Mapped[float] = mapped_column(
        Float, default=0.0, comment="实际账户现金（元，用户自行填写）"
    )
    real_capital_base: Mapped[float] = mapped_column(
        Float, default=0.0, comment="实际账户本金基数（元，用于算总资产与收益率）"
    )

    # ==================== 时间戳 ====================
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, comment="注册时间"
    )

    # ==================== 关系映射 ====================
    # lazy="selectin" 避免 N+1 查询问题
    positions: Mapped[list["TradePosition"]] = relationship(
        "TradePosition", back_populates="user", lazy="selectin", cascade="all, delete-orphan"
    )
    orders: Mapped[list["TradeOrder"]] = relationship(
        "TradeOrder", back_populates="user", lazy="selectin", cascade="all, delete-orphan"
    )
    watchlists: Mapped[list["Watchlist"]] = relationship(
        "Watchlist", back_populates="user", lazy="selectin", cascade="all, delete-orphan"
    )

    def __repr__(self):
        return f"<User(id={self.id}, username='{self.username}', capital={self.simulated_capital})>"
