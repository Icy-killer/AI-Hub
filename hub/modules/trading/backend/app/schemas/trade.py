"""
交易相关 Pydantic Schema

用于委托创建、订单状态查询和持仓列表的请求验证与响应序列化。
"""

from datetime import datetime
from typing import Optional, List

from pydantic import Field

from app.schemas.base import BaseModel, OrderDirection, OrderStatus


class OrderCreate(BaseModel):
    """创建委托请求 schema"""

    stock_code: str = Field(..., description="股票代码")
    direction: OrderDirection = Field(..., description="买卖方向：buy/sell")
    quantity: int = Field(..., gt=0, description="委托数量（股，必须>0且为100的整数倍）")
    price: Optional[float] = Field(default=None, description="委托价格（元，None=市价单）")
    strategy_name: Optional[str] = Field(
        default=None,
        max_length=50,
        description="触发策略名称"
    )


class OrderResponse(BaseModel):
    """订单响应 schema"""

    id: int
    user_id: int
    stock_code: str
    direction: OrderDirection
    quantity: int
    price: Optional[float]
    status: OrderStatus
    filled_quantity: int
    filled_price: Optional[float]
    commission: Optional[float]
    strategy_name: Optional[str]
    created_at: datetime
    updated_at: Optional[datetime]

    class Config:
        from_attributes = True


class OrderListResponse(BaseModel):
    """订单列表响应 schema"""

    orders: List[OrderResponse]
    total: int


class PositionEntryCreate(BaseModel):
    """持仓录入请求（v3.3）"""

    stock_code: str = Field(
        ...,
        description="股票代码（港股可写 00700 / 00700.HK / hk00700，自动归一化）",
        examples=["600519.SH", "00700.HK"],
    )
    quantity: int = Field(..., gt=0, description="持有股数（固定，不随模拟交易变动）")
    cost_price: float = Field(..., gt=0, description="成本价（按 cost_currency 计）")
    cost_currency: str = Field(
        "CNY",
        description="成本币种：CNY（人民币，默认）/ HKD（港币）",
    )
    stock_name: Optional[str] = Field(None, description="股票名称（不填自动获取）")
    note: Optional[str] = Field(None, description="备注")
    fx_rate: Optional[float] = Field(
        None,
        description="指定汇率（不填则取实时汇率并锁定；1 原币 = ? 人民币）",
    )


class PositionBatchEntry(BaseModel):
    """批量录入单项"""

    stock_code: str = Field(..., description="股票代码")
    quantity: int = Field(..., gt=0, description="股数")
    cost_price: float = Field(..., gt=0, description="成本价")
    cost_currency: str = Field("CNY", description="CNY / HKD")
    stock_name: Optional[str] = None
    note: Optional[str] = None


class PositionBatchCreate(BaseModel):
    """批量录入请求"""

    items: List[PositionBatchEntry] = Field(..., description="待录入的持仓列表")


class PositionUpdate(BaseModel):
    """持仓修改请求（v3.3）"""

    quantity: Optional[int] = Field(None, gt=0, description="股数")
    cost_price: Optional[float] = Field(None, gt=0, description="成本价")
    cost_currency: Optional[str] = Field(None, description="CNY / HKD")
    note: Optional[str] = Field(None, description="备注")


class PositionResponse(BaseModel):
    """持仓响应 schema"""

    id: int
    user_id: int
    stock_code: str
    quantity: int
    avg_cost: float
    current_price: Optional[float]
    market_value: Optional[float]
    unrealized_pnl: float
    updated_at: datetime

    class Config:
        from_attributes = True


class PositionListResponse(BaseModel):
    """持仓列表响应 schema"""

    positions: List[PositionResponse]
    total: int
    total_market_value: Optional[float] = Field(default=None, description="总持仓市值")
    total_unrealized_pnl: Optional[float] = Field(default=None, description="总浮动盈亏")
