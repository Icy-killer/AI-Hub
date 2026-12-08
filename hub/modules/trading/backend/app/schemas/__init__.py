"""
Pydantic Schema 统一导出模块

集中导入并重新导出所有 schema，方便其他模块通过 app.schemas 统一访问。
"""

from app.schemas.base import (
    BaseModel,
    PaginationParams,
    APIResponse,
    ErrorResponse,
    OrderDirection,
    OrderStatus,
    SourceType,
)

from app.schemas.user import UserCreate, UserLogin, UserResponse, UserUpdate
from app.schemas.market import StockQuoteResponse, StockQuoteBatchResponse, BatchQuoteRequest
from app.schemas.trade import (
    OrderCreate,
    OrderResponse,
    OrderListResponse,
    PositionResponse,
    PositionListResponse,
)
from app.schemas.llm import (
    DimensionScores,
    LLMAnalyzeRequest,
    LLMDecisionResponse,
    LLMDecisionListResponse,
    DeductionRequest,
)
from app.schemas.intelligence import (
    IntelligenceEventResponse,
    IntelligenceEventListResponse,
    IntelligenceConfigUpdate,
    IntelligenceConfigResponse,
)
from app.schemas.risk import (
    AccountOverviewResponse,
    RiskStatusResponse,
    RiskAlertResponse,
)

__all__ = [
    # Base
    "BaseModel",
    "PaginationParams",
    "APIResponse",
    "ErrorResponse",
    "OrderDirection",
    "OrderStatus",
    "SourceType",
    # User
    "UserCreate",
    "UserLogin",
    "UserResponse",
    "UserUpdate",
    # Market
    "StockQuoteResponse",
    "StockQuoteBatchResponse",
    "BatchQuoteRequest",
    # Trade
    "OrderCreate",
    "OrderResponse",
    "OrderListResponse",
    "PositionResponse",
    "PositionListResponse",
    # LLM
    "DimensionScores",
    "LLMAnalyzeRequest",
    "LLMDecisionResponse",
    "LLMDecisionListResponse",
    "DeductionRequest",
    # Intelligence
    "IntelligenceEventResponse",
    "IntelligenceEventListResponse",
    "IntelligenceConfigUpdate",
    "IntelligenceConfigResponse",
    # Risk
    "AccountOverviewResponse",
    "RiskStatusResponse",
    "RiskAlertResponse",
]
