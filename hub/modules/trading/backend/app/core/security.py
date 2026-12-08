"""
安全认证模块

提供密码哈希、JWT 令牌签发与校验、FastAPI 当前用户依赖注入。

密码哈希说明：
    直接使用 bcrypt 库（不经过 passlib），规避 passlib 1.7.4 与
    bcrypt>=4.1 的 `__about__` 兼容问题；同时对超长密码做 72 字节截断。
"""

from datetime import datetime, timedelta, timezone
from typing import Optional

import bcrypt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.models.user import User

# bcrypt 只处理前 72 字节
BCRYPT_MAX_BYTES = 72


def _prepare_password(password: str) -> bytes:
    """把密码编码为字节并截断到 bcrypt 长度上限"""
    return password.encode("utf-8")[:BCRYPT_MAX_BYTES]


def hash_password(password: str) -> str:
    """明文密码 → bcrypt 哈希（返回 str 便于入库）"""
    return bcrypt.hashpw(_prepare_password(password), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """校验明文密码与哈希是否匹配"""
    if not hashed_password:
        return False
    try:
        return bcrypt.checkpw(_prepare_password(plain_password), hashed_password.encode("utf-8"))
    except (ValueError, TypeError):
        return False


oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl=f"{settings.API_PREFIX}/auth/login",
    auto_error=False,  # 单用户模式下允许不传 token
)


# ==================== JWT 令牌 ====================
def create_access_token(
    subject: str,
    expires_delta: Optional[timedelta] = None,
    extra_claims: Optional[dict] = None,
) -> str:
    """
    签发 JWT 访问令牌

    Args:
        subject: 令牌主体（user_id）
        expires_delta: 过期时长，默认取配置值
        extra_claims: 附加声明

    Returns:
        编码后的 JWT 字符串
    """
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    payload = {
        "sub": str(subject),
        "exp": expire,
        "iat": datetime.now(timezone.utc),
        **(extra_claims or {}),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


async def _get_or_create_local_user(db: AsyncSession) -> User:
    """
    本地单用户模式：获取（或创建）默认用户

    这是个人版炒股系统的默认身份 —— 虎哥本人在本机使用，
    无需注册登录，数据全部归属同一个账户。
    """
    username = settings.LOCAL_DEFAULT_USERNAME
    result = await db.execute(select(User).where(User.username == username))
    user = result.scalar_one_or_none()
    if user is not None:
        return user

    # 创建默认用户（100 万模拟本金）
    user = User(
        username=username,
        hashed_password=hash_password("local"),
        email=f"{username}@local",
        simulated_capital=settings.DEFAULT_SIMULATED_CAPITAL,
        risk_profile={"level": "moderate"},
    )
    db.add(user)
    try:
        await db.commit()
    except IntegrityError:
        # ★ 并发竞态：多个请求同时首次进入，各自都查不到用户 → 都去插入 →
        #   后到的撞上 UNIQUE(username) 约束。
        #   这里回滚并重新查询（另一个请求已经建好了），不能直接把异常抛给前端。
        await db.rollback()
        result = await db.execute(select(User).where(User.username == username))
        user = result.scalar_one_or_none()
        if user is not None:
            return user
        raise
    await db.refresh(user)
    print(f"[Auth] 本地单用户模式：已创建默认用户 {username} (id={user.id})")
    return user


async def get_current_user(
    token: Optional[str] = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    """
    FastAPI 依赖：解析当前用户

    本地单用户模式（默认开启）：
        完全免登录 —— 无 token / token 无效时自动使用默认用户，
        所有自选股、持仓、委托、AI 推演记录都归属该账户。

    多用户模式（LOCAL_SINGLE_USER_MODE=False）：
        沿用标准 JWT 校验，token 缺失或无效抛 401。
    """
    # ---------- 本地单用户模式 ----------
    if settings.LOCAL_SINGLE_USER_MODE:
        if token:
            try:
                payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
                subject = payload.get("sub")
                if subject is not None:
                    if str(subject).isdigit():
                        user = await db.get(User, int(subject))
                    else:
                        res = await db.execute(select(User).where(User.username == str(subject)))
                        user = res.scalar_one_or_none()
                    if user is not None:
                        return user
            except JWTError:
                pass  # token 无效 → 落到默认用户
        return await _get_or_create_local_user(db)

    # ---------- 标准多用户模式 ----------
    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="登录状态无效或已过期，请重新登录",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if not token:
        raise credentials_error
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        subject = payload.get("sub")
        if subject is None:
            raise credentials_error
    except JWTError:
        raise credentials_error

    # 优先按 user_id 解析，回退到 username
    if str(subject).isdigit():
        user = await db.get(User, int(subject))
    else:
        result = await db.execute(select(User).where(User.username == str(subject)))
        user = result.scalar_one_or_none()

    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    return user
