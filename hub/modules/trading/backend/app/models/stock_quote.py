"""
行情数据模型模块

存储历史实时行情 OHLCV 数据，用于技术指标计算和策略回测。
每条记录代表一个完整 K 线周期的开盘价、最高价、最低价、收盘价和成交量。
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import String, Float, DateTime, Integer, Index
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.table_prefix import tbl


class StockQuote(Base):
    """行情数据表 - 存储 OHLCV K线数据"""

    __tablename__ = tbl("stock_quotes")

    # ==================== 基础字段 ====================
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主键ID")

    # stock_code 使用标准化格式：如 '600519.SH'（沪市）或 '000001.SZ'（深市）
    stock_code: Mapped[str] = mapped_column(String(20), index=True, nullable=False, comment="股票代码")

    # ==================== OHLCV 字段 ====================
    open: Mapped[float] = mapped_column(Float, nullable=False, comment="开盘价（元）")
    high: Mapped[float] = mapped_column(Float, nullable=False, comment="最高价（元）")
    low: Mapped[float] = mapped_column(Float, nullable=False, comment="最低价（元）")
    close: Mapped[float] = mapped_column(Float, nullable=False, comment="收盘价（元）")
    volume: Mapped[int] = mapped_column(Integer, nullable=False, comment="成交量（股）")

    # ==================== 时间戳 ====================
    timestamp: Mapped[datetime] = mapped_column(DateTime, index=True, nullable=False, comment="数据时间戳")

    # ==================== 扩展字段 ====================
    amplitude: Mapped[Optional[float]] = mapped_column(Float, comment="振幅（%）")
    turnover_rate: Mapped[Optional[float]] = mapped_column(Float, comment="换手率（%）")
    amount: Mapped[Optional[float]] = mapped_column(Float, comment="成交额（元）")

    # ==================== 索引优化 ====================
    __table_args__ = (
        Index("idx_stock_time", "stock_code", "timestamp"),  # 复合索引加速按股票+时间查询
    )

    def __repr__(self):
        return f"<StockQuote(code={self.stock_code}, time={self.timestamp}, close={self.close})>"
