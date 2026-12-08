"""
LLM 决策相关 Pydantic Schema

用于 AI 决策中枢的 7 维雷达评分和推演记录的请求验证与响应序列化。

置信度口径：统一使用 0-100 分制（与前端展示一致）。
"""

from datetime import datetime
from typing import Optional, List, Dict, Any

from pydantic import Field

from app.schemas.base import BaseModel


class DimensionScores(BaseModel):
    """7维雷达评分 schema"""

    technical: float = Field(default=5.0, ge=0.0, le=10.0, description="技术面评分（0-10）")
    fundamental: float = Field(default=5.0, ge=0.0, le=10.0, description="基本面评分（0-10）")
    fund_flow: float = Field(default=5.0, ge=0.0, le=10.0, description="资金面评分（0-10）")
    sentiment: float = Field(default=5.0, ge=0.0, le=10.0, description="情绪面评分（0-10）")
    policy: float = Field(default=5.0, ge=0.0, le=10.0, description="政策面评分（0-10）")
    industry: float = Field(default=5.0, ge=0.0, le=10.0, description="行业面评分（0-10）")
    market: float = Field(default=5.0, ge=0.0, le=10.0, description="市场面评分（0-10）")


class LLMAnalyzeRequest(BaseModel):
    """LLM 分析请求 schema"""

    stock_code: str = Field(..., description="股票代码")
    engine: Optional[str] = Field(
        default=None, description="强制引擎：local/cloud，留空自动路由"
    )


class LLMDecisionResponse(BaseModel):
    """LLM 决策响应 schema"""

    id: Optional[int] = Field(default=None, description="记录ID")
    stock_code: str = Field(default="", description="股票代码")
    round_number: int = Field(default=1, description="推演轮次")
    dimension_scores: Dict[str, float] = Field(
        default_factory=dict, description="7维雷达评分（0-10）"
    )
    dimension_labels: Optional[Dict[str, str]] = Field(
        default=None, description="维度中文标签"
    )
    decision: str = Field(default="hold", description="决策：buy/sell/hold")
    confidence: float = Field(default=0.0, ge=0.0, le=100.0, description="置信度（0-100）")
    raw_confidence: Optional[float] = Field(default=None, description="LLM 原始置信度")
    confidence_correction: Optional[Dict[str, Any]] = Field(
        default=None, description="置信度修正明细"
    )
    weighted_score: Optional[float] = Field(default=None, description="7维加权综合分（0-10）")
    reasoning: Dict[str, Any] = Field(default_factory=dict, description="推理链")
    opposite_evidence: Optional[str] = Field(default=None, description="反面证据")
    engine: Optional[str] = Field(default=None, description="使用的推理引擎")
    fallback: Optional[bool] = Field(default=None, description="是否发生引擎降级")
    attempts: Optional[List[Dict[str, Any]]] = Field(default=None, description="引擎尝试记录")
    created_at: Optional[datetime] = Field(default=None, description="创建时间")

    class Config:
        from_attributes = True


class LLMDecisionListResponse(BaseModel):
    """LLM 决策列表响应 schema"""

    decisions: List[LLMDecisionResponse] = Field(default_factory=list)
    total: int = Field(default=0)


class DeductionRequest(BaseModel):
    """推演请求 schema"""

    stock_code: str = Field(..., description="股票代码")
    round_number: int = Field(default=1, ge=1, description="推演轮次")
    engine: Optional[str] = Field(default=None, description="强制引擎")
