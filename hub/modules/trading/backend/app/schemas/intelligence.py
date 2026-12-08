"""
情报相关 Pydantic Schema

用于情报事件流和采集配置的请求验证与响应序列化。
"""

from datetime import datetime
from typing import Optional, List, Dict

from pydantic import Field

from app.schemas.base import BaseModel, SourceType


class IntelligenceEventResponse(BaseModel):
    """情报事件响应 schema"""

    id: int
    source_type: SourceType
    title: str
    content: Dict
    sentiment_score: Optional[float]
    impact_score: Optional[float]
    created_at: datetime

    class Config:
        from_attributes = True


class IntelligenceEventListResponse(BaseModel):
    """情报事件列表响应 schema"""

    events: List[IntelligenceEventResponse]
    total: int


class IntelligenceConfigUpdate(BaseModel):
    """采集配置更新 schema"""

    enabled_sources: Optional[List[SourceType]] = Field(
        default=None,
        description="启用的数据源类型列表"
    )
    fetch_interval_minutes: Optional[int] = Field(
        default=None,
        ge=1,
        le=60,
        description="采集间隔（分钟，1-60）"
    )


class IntelligenceConfigResponse(BaseModel):
    """采集配置响应 schema"""

    enabled_sources: List[SourceType]
    fetch_interval_minutes: int
    last_fetch_time: Optional[datetime] = None
