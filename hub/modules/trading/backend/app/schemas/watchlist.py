"""
自选股相关 Schema

定义自选股的创建、更新、列表响应数据结构。
"""

from typing import Optional, List
from datetime import datetime

from pydantic import Field

from app.schemas.base import BaseModel


class WatchlistCreateRequest(BaseModel):
    """添加自选股请求"""

    stock_code: str = Field(
        ...,
        min_length=2,
        max_length=20,
        description="股票代码，如 600519.SH / 00700.HK / AAPL",
    )
    stock_name: Optional[str] = Field(default=None, max_length=100, description="股票名称")
    industry: Optional[str] = Field(default=None, max_length=50, description="行业分类")
    cost_basis: Optional[float] = Field(default=None, gt=0, description="持仓成本价")
    quantity: int = Field(default=0, ge=0, description="持仓数量（股）")


class WatchlistUpdateRequest(BaseModel):
    """更新自选股请求"""

    stock_name: Optional[str] = Field(default=None, max_length=100)
    industry: Optional[str] = Field(default=None, max_length=50)
    cost_basis: Optional[float] = Field(default=None, gt=0)
    quantity: Optional[int] = Field(default=None, ge=0)


class WatchlistResponse(BaseModel):
    """自选股响应"""

    id: int = Field(..., description="自选股ID")
    user_id: int = Field(..., description="所属用户ID")
    stock_code: str = Field(..., description="股票代码")
    stock_name: Optional[str] = Field(default=None, description="股票名称")
    industry: Optional[str] = Field(default=None, description="行业分类")
    cost_basis: Optional[float] = Field(default=None, description="持仓成本价")
    quantity: int = Field(default=0, description="持仓数量（股）")
    created_at: Optional[datetime] = Field(default=None, description="添加时间")

    # 实时行情字段（列表接口填充）
    current_price: Optional[float] = Field(default=None, description="当前价")
    change_pct: Optional[float] = Field(default=None, description="涨跌幅(%)")
    market_value: Optional[float] = Field(default=None, description="持仓市值")
    unrealized_pnl: Optional[float] = Field(default=None, description="浮动盈亏")
    unrealized_pnl_pct: Optional[float] = Field(default=None, description="浮动盈亏比例(%)")


class WatchlistListResponse(BaseModel):
    """自选股列表响应"""

    items: List[WatchlistResponse] = Field(default_factory=list, description="自选股列表")
    total: int = Field(default=0, description="总数")
