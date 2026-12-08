"""
风控相关 Pydantic Schema

用于账户总览和风控状态的请求验证与响应序列化。
"""

from datetime import datetime
from typing import Optional, List, Dict, Any

from pydantic import Field

from app.schemas.base import BaseModel


class AccountOverviewResponse(BaseModel):
    """账户总览响应 schema"""

    user_id: int
    total_capital: float = Field(..., description="总资产（模拟资金 + 持仓市值）")
    simulated_capital: float = Field(..., description="可用模拟资金（元）")
    market_value: float = Field(..., description="持仓总市值（元）")
    total_pnl: float = Field(..., description="总盈亏（元）")
    daily_pnl: Optional[float] = Field(default=None, description="当日盈亏（元）")
    position_count: int = Field(..., description="持仓数量")
    drawdown_ratio: Optional[float] = Field(default=None, description="最大回撤比例（%）")


class RiskStatusResponse(BaseModel):
    """风控状态响应 schema"""

    is_trading_halted: bool = Field(..., description="是否已熔断（禁止新开仓）")
    halt_reason: Optional[str] = Field(default=None, description="熔断原因")

    # 仓位限额检查
    position_limits: Dict = Field(
        default_factory=dict,
        description="仓位限额检查结果 {single_stock_ratio, total_exposure, sector_concentration}"
    )

    # 日内亏损检查
    daily_loss: Dict = Field(
        default_factory=dict,
        description="日内亏损状态 {daily_pnl, daily_loss_ratio, halt_threshold}"
    )

    # 单股仓位检查
    single_stock_limit: Optional[Dict] = Field(
        default=None,
        description="单股仓位限制 {stock_code, ratio, limit_ratio, is_over_limit}"
    )


class RiskAlertResponse(BaseModel):
    """风控告警响应 schema"""

    alert_type: str = Field(..., description="告警类型：position/daily_loss/exposure")
    severity: str = Field(..., description="严重级别：warning/critical")
    message: str = Field(..., description="告警信息")
    triggered_at: datetime = Field(..., description="触发时间")
