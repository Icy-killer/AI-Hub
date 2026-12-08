"""
通用 Pydantic Schema 模块

定义所有 API schema 的公共基类和响应包装器。
使用 BaseModel 作为所有 schema 的基础，统一配置行为。
"""

from typing import Optional, Any, Generic, TypeVar
from datetime import datetime
from enum import Enum as PyEnum

from pydantic import BaseModel as PydanticBaseModel, Field, ConfigDict
from pydantic.functional_serializers import field_serializer

# 泛型参数：APIResponse[T] 中的 T
T = TypeVar("T")


class BaseModel(PydanticBaseModel):
    """通用基类：禁用修改实例、忽略额外字段"""

    model_config = ConfigDict(
        from_attributes=True,  # 允许从 ORM 对象构建
        validate_assignment=True,  # 赋值时验证
        extra="ignore",  # 忽略未声明的字段
    )


class PaginationParams(BaseModel):
    """分页参数通用 schema"""

    page: int = Field(default=1, ge=1, description="页码")
    page_size: int = Field(default=20, ge=1, le=100, description="每页数量（最大100）")


class APIResponse(BaseModel, Generic[T]):
    """通用 API 响应包装器（支持泛型 data 字段）"""

    code: int = Field(default=0, description="错误码（0=成功，非0=失败）")
    message: str = Field(default="success", description="响应消息")
    data: Optional[T] = Field(default=None, description="响应数据")


class ErrorResponse(BaseModel):
    """错误响应 schema"""

    code: int = Field(..., description="错误码")
    message: str = Field(..., description="错误描述")
    details: Optional[Any] = Field(default=None, description="详细错误信息")


# ==================== 枚举类型定义 ====================

class OrderDirection(str, PyEnum):
    BUY = "buy"
    SELL = "sell"


class OrderStatus(str, PyEnum):
    PENDING = "pending"
    FILLED = "filled"
    PARTIAL_FILL = "partial_fill"
    CANCELLED = "cancelled"


class SourceType(str, PyEnum):
    MACRO = "macro"
    NEWS = "news"
    ANNOUNCEMENT = "announcement"
    FLOW = "fund_flow"
    TECH_SIGNAL = "tech_signal"
