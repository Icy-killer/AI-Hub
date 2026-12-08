"""
认证相关 Schema

定义注册、登录、令牌响应的数据结构。
"""

from typing import Optional
from datetime import datetime

from pydantic import Field, field_validator

from app.schemas.base import BaseModel


class UserRegisterRequest(BaseModel):
    """用户注册请求"""

    username: str = Field(..., min_length=2, max_length=50, description="用户名")
    password: str = Field(..., min_length=6, max_length=128, description="密码（至少6位）")
    email: Optional[str] = Field(default=None, description="邮箱")
    simulated_capital: float = Field(
        default=1_000_000.0,
        gt=0,
        le=1_000_000_000,
        description="初始模拟资金（元），默认100万",
    )
    risk_profile: Optional[str] = Field(
        default="moderate",
        description="风险偏好: conservative/moderate/aggressive",
    )

    @field_validator("password")
    @classmethod
    def validate_password_strength(cls, v: str) -> str:
        """密码强度校验：必须同时包含字母和数字"""
        if not any(c.isalpha() for c in v):
            raise ValueError("密码必须包含字母")
        if not any(c.isdigit() for c in v):
            raise ValueError("密码必须包含数字")
        return v


class UserLoginRequest(BaseModel):
    """用户登录请求"""

    username: str = Field(..., description="用户名")
    password: str = Field(..., description="密码")


class TokenResponse(BaseModel):
    """令牌响应"""

    access_token: str = Field(..., description="JWT 访问令牌")
    token_type: str = Field(default="bearer", description="令牌类型")
    expires_in: int = Field(..., description="有效期（秒）")
    user: Optional["UserResponse"] = Field(default=None, description="用户信息")


class UserResponse(BaseModel):
    """用户信息响应"""

    id: int = Field(..., description="用户ID")
    username: str = Field(..., description="用户名")
    email: Optional[str] = Field(default=None, description="邮箱")
    simulated_capital: float = Field(..., description="模拟资金")
    risk_profile: Optional[dict] = Field(default=None, description="风险偏好配置")
    created_at: Optional[datetime] = Field(default=None, description="注册时间")


TokenResponse.model_rebuild()
