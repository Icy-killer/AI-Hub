"""
行情相关 Pydantic Schema

用于实时行情查询的响应序列化。
兼容多数据源字段：实时行情（新浪）不落库时没有 id/amplitude 等字段，
因此这些字段均为可选。
"""

from datetime import datetime
from typing import Optional, List

from pydantic import Field

from app.schemas.base import BaseModel


class StockQuoteResponse(BaseModel):
    """单只股票行情响应 schema"""

    id: Optional[int] = Field(default=None, description="数据库记录ID（实时数据未落库时为空）")
    stock_code: str = Field(..., description="股票代码")
    stock_name: Optional[str] = Field(default=None, description="股票名称")
    open: float = Field(..., description="开盘价（元）")
    high: float = Field(..., description="最高价（元）")
    low: float = Field(..., description="最低价（元）")
    close: float = Field(..., description="当前价/收盘价（元）")
    prev_close: Optional[float] = Field(default=None, description="昨收价（元）")
    change: Optional[float] = Field(default=None, description="涨跌额（元）")
    change_pct: Optional[float] = Field(default=None, description="涨跌幅（%）")
    volume: int = Field(default=0, description="成交量（股）")
    amount: Optional[float] = Field(default=None, description="成交额（元）")
    timestamp: Optional[datetime] = Field(default=None, description="数据时间戳")
    amplitude: Optional[float] = Field(default=None, description="振幅（%）")
    turnover_rate: Optional[float] = Field(default=None, description="换手率（%）")
    source: Optional[str] = Field(default=None, description="数据来源（sina/akshare/tencent/db）")
    # 复权标记与数据质量提示（历史 K 线接口使用，下游据此判断指标可信度）
    adjust: Optional[str] = Field(default=None, description="复权方式：qfq 前复权 / none 不复权")
    adjust_warning: Optional[str] = Field(default=None, description="数据质量提示（如疑似除权缺口）")

    class Config:
        from_attributes = True


class StockQuoteBatchResponse(BaseModel):
    """批量行情响应 schema"""

    quotes: List[StockQuoteResponse] = Field(default_factory=list, description="行情数据列表")
    total: int = Field(default=0, description="总数")


class BatchQuoteRequest(BaseModel):
    """批量行情请求 schema"""

    stock_codes: List[str] = Field(
        ...,
        min_length=1,
        max_length=50,
        description="股票代码列表（最多50个）",
    )


class IndexQuoteResponse(BaseModel):
    """大盘指数行情响应"""

    index_code: str = Field(..., description="指数代码")
    index_name: str = Field(..., description="指数名称")
    current: float = Field(..., description="当前点位")
    change: float = Field(default=0, description="涨跌点")
    change_pct: float = Field(default=0, description="涨跌幅（%）")
    timestamp: Optional[datetime] = Field(default=None, description="时间戳")


class IndexBatchResponse(BaseModel):
    """大盘指数批量响应"""

    indices: List[IndexQuoteResponse] = Field(default_factory=list, description="指数列表")
    timestamp: Optional[datetime] = Field(default=None, description="更新时间")
