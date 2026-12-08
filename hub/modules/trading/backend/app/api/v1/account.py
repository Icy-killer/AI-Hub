"""
💰 双账户 API（v3.4）—— 虚拟账户 vs 实际账户

    GET  /api/v1/account/dual          双账户总览（驾驶舱）
    POST /api/v1/account/virtual       设置虚拟账户初始资金
    POST /api/v1/account/virtual/reset 重置虚拟账户
    POST /api/v1/account/real          设置实际账户（现金 + 本金基数）
"""

from typing import Optional

from fastapi import APIRouter, Body, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.user import User
from app.schemas.base import APIResponse
from app.services.account_service import account_service

router = APIRouter(prefix="/account", tags=["双账户管理"])


class VirtualCapitalUpdate(BaseModel):
    """虚拟账户资金设置"""

    capital: float = Field(..., gt=0, description="虚拟账户初始资金（元）")


class VirtualResetRequest(BaseModel):
    """虚拟账户重置"""

    keep_positions: bool = Field(False, description="是否保留虚拟持仓（默认清空）")


class RealAccountUpdate(BaseModel):
    """实际账户设置"""

    cash: Optional[float] = Field(None, ge=0, description="实际账户现金（元）")
    capital_base: Optional[float] = Field(
        None, ge=0, description="实际账户本金基数（元，用于算收益率）"
    )


@router.get(
    "/dual",
    response_model=APIResponse,
    summary="双账户总览",
    description="分别返回虚拟账户（纸上交易）与实际账户（真实持仓）的资产/盈亏/仓位",
)
async def get_dual_overview(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> APIResponse:
    try:
        data = await account_service.get_dual_overview(current_user.id, db=db)
        return APIResponse(code=0, message="success", data=data)
    except Exception as e:
        return APIResponse(code=500, message=f"获取双账户总览失败: {str(e)}", data=None)


@router.post(
    "/virtual",
    response_model=APIResponse,
    summary="设置虚拟账户初始资金",
    description="调整虚拟账户的可用现金（保留现有虚拟持仓）",
)
async def set_virtual_capital(
    payload: VirtualCapitalUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> APIResponse:
    try:
        data = await account_service.set_virtual_capital(
            current_user.id, payload.capital, db=db
        )
        return APIResponse(code=0, message=data.get("message", "已设置"), data=data)
    except ValueError as e:
        return APIResponse(code=400, message=str(e), data=None)
    except Exception as e:
        return APIResponse(code=500, message=f"设置失败: {str(e)}", data=None)


@router.post(
    "/virtual/reset",
    response_model=APIResponse,
    summary="重置虚拟账户",
    description="现金恢复 100 万、清空虚拟持仓（可选择保留持仓），交易记录保留",
)
async def reset_virtual_account(
    payload: VirtualResetRequest = Body(default=VirtualResetRequest()),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> APIResponse:
    try:
        data = await account_service.reset_virtual_account(
            current_user.id, keep_positions=payload.keep_positions, db=db
        )
        return APIResponse(code=0, message=data.get("message", "已重置"), data=data)
    except Exception as e:
        return APIResponse(code=500, message=f"重置失败: {str(e)}", data=None)


@router.post(
    "/real",
    response_model=APIResponse,
    summary="设置实际账户",
    description="填写真实券商账户的可用现金与本金基数（用于计算实际收益率）",
)
async def set_real_account(
    payload: RealAccountUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> APIResponse:
    try:
        data = await account_service.set_real_account(
            current_user.id, cash=payload.cash,
            capital_base=payload.capital_base, db=db,
        )
        return APIResponse(code=0, message=data.get("message", "已更新"), data=data)
    except ValueError as e:
        return APIResponse(code=400, message=str(e), data=None)
    except Exception as e:
        return APIResponse(code=500, message=f"设置失败: {str(e)}", data=None)
