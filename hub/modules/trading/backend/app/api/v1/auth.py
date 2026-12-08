"""
用户认证 API 路由模块

提供注册、登录、当前用户信息查询接口。
采用 JWT 无状态认证，密码使用 bcrypt 哈希存储。
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.security import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from app.models.user import User
from app.schemas.auth import (
    TokenResponse,
    UserLoginRequest,
    UserRegisterRequest,
    UserResponse,
)
from app.schemas.base import APIResponse

router = APIRouter(prefix="/auth", tags=["用户认证"])


@router.post(
    "/register",
    response_model=APIResponse,
    summary="用户注册",
    description="创建新账户，可指定初始模拟资金与风险偏好",
)
async def register(
    request: UserRegisterRequest,
    db: AsyncSession = Depends(get_db),
) -> APIResponse:
    """
    注册新用户

    校验用户名唯一性后创建账户，密码经 bcrypt 哈希后存储。
    注册成功后直接返回令牌，用户无需二次登录。
    """
    # 用户名查重
    result = await db.execute(select(User).where(User.username == request.username))
    if result.scalar_one_or_none():
        return APIResponse(code=409, message=f"用户名 '{request.username}' 已存在", data=None)

    user = User(
        username=request.username,
        email=request.email,
        simulated_capital=request.simulated_capital,
        risk_profile={"level": request.risk_profile},
    )
    # 密码哈希存储（用户表增加 hashed_password 字段）
    user.hashed_password = hash_password(request.password)

    db.add(user)
    await db.commit()
    await db.refresh(user)

    token = create_access_token(
        subject=str(user.id),
        extra_claims={"username": user.username},
    )
    return APIResponse(
        code=0,
        message="注册成功",
        data=TokenResponse(
            access_token=token,
            token_type="bearer",
            expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            user=UserResponse.model_validate(user),
        ),
    )


@router.post(
    "/login",
    response_model=APIResponse,
    summary="用户登录",
    description="使用用户名密码登录，返回 JWT 访问令牌",
)
async def login(
    request: UserLoginRequest,
    db: AsyncSession = Depends(get_db),
) -> APIResponse:
    """
    用户登录

    校验凭证成功后签发 JWT。密码错误与用户不存在返回同一提示，
    避免用户名枚举攻击。
    """
    result = await db.execute(select(User).where(User.username == request.username))
    user = result.scalar_one_or_none()

    if user is None or not verify_password(request.password, getattr(user, "hashed_password", "")):
        return APIResponse(code=401, message="用户名或密码错误", data=None)

    token = create_access_token(
        subject=str(user.id),
        extra_claims={"username": user.username},
    )
    return APIResponse(
        code=0,
        message="登录成功",
        data=TokenResponse(
            access_token=token,
            token_type="bearer",
            expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            user=UserResponse.model_validate(user),
        ),
    )


@router.get(
    "/me",
    response_model=APIResponse,
    summary="获取当前用户信息",
    description="返回当前登录用户的账户详情与模拟资金状况",
)
async def get_me(current_user: User = Depends(get_current_user)) -> APIResponse:
    """查询当前登录用户的完整信息"""
    return APIResponse(code=0, message="success", data=UserResponse.model_validate(current_user))
