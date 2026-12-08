"""
用户相关 Pydantic Schema

用于用户注册、登录和账户信息的请求验证与响应序列化。
"""

from datetime import datetime
from typing import Optional, Dict

from pydantic import Field, EmailStr

from app.schemas.base import BaseModel


class UserCreate(BaseModel):
    """用户创建请求 schema"""

    username: str = Field(..., min_length=3, max_length=50, description="用户名（3-50字符）")
    password: str = Field(..., min_length=6, max_length=128, description="密码（至少6位）")
    email: Optional[EmailStr] = Field(default=None, description="邮箱（可选）")
    risk_profile: Dict = Field(
        default_factory=dict,
        description="风险偏好配置 {conservative/moderate/aggressive, max_drawdown, preferred_sectors}"
    )


class UserLogin(BaseModel):
    """用户登录请求 schema"""

    username: str = Field(..., description="用户名")
    password: str = Field(..., description="密码")


class UserResponse(BaseModel):
    """用户响应 schema"""

    id: int
    username: str
    risk_profile: Dict
    simulated_capital: float
    created_at: datetime

    class Config:
        from_attributes = True


class UserUpdate(BaseModel):
    """用户信息更新请求 schema（部分更新）"""

    risk_profile: Optional[Dict] = Field(default=None, description="更新风险偏好")
    simulated_capital: Optional[float] = Field(default=None, ge=0, description="调整模拟资金")
