"""
风控管理 API 路由模块

提供账户总览和风控状态查询接口。
核心逻辑：
- 单股仓位限制（默认不超过总资产的20%）
- 总持仓上限（默认不超过总资产的80%）
- 日内熔断（亏损超过10%触发，禁止新开仓）

鉴权：所有接口使用 JWT Bearer Token，用户身份从令牌解析。
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.user import User
from app.schemas.base import APIResponse
from app.services.risk_service import RiskService

router = APIRouter(prefix="/risk", tags=["风控管理"])


@router.get(
    "/account/overview",
    summary="账户总览",
    description="获取用户总资产、可用资金、持仓市值和盈亏情况",
)
async def get_account_overview(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    service: RiskService = Depends(lambda: RiskService()),
) -> APIResponse:
    """
    账户总览

    返回：总资产、可用资金、持仓市值、总盈亏、当日盈亏、持仓数量、最大回撤比例
    """
    try:
        overview = await service.get_account_overview(user_id=current_user.id, db=db)
        return APIResponse(code=0, message="success", data=overview)
    except Exception as e:
        return APIResponse(code=500, message=f"获取账户总览失败: {str(e)}", data=None)


@router.get(
    "/status",
    summary="风控状态",
    description="检查当前风控状态：是否熔断、仓位限额、日内亏损限制",
)
async def get_risk_status(
    stock_code: Optional[str] = Query(None, description="待买入股票代码（可选，用于单股仓位检查）"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    service: RiskService = Depends(lambda: RiskService()),
) -> APIResponse:
    """
    风控状态检查

    返回：熔断状态、仓位限额检查、日内亏损状态、单股仓位限制
    在创建新委托前调用此接口，确保风控合规。
    """
    try:
        status = await service.check_risk_status(
            user_id=current_user.id, stock_code=stock_code, db=db
        )
        return APIResponse(code=0, message="success", data=status)
    except Exception as e:
        return APIResponse(code=500, message=f"获取风控状态失败: {str(e)}", data=None)


@router.get(
    "/alerts",
    summary="风控告警列表",
    description="查询最近的风控告警记录",
)
async def get_risk_alerts(
    limit: int = Query(20, ge=1, le=100, description="返回条数限制"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    service: RiskService = Depends(lambda: RiskService()),
) -> APIResponse:
    """获取风控告警记录（仓位超限、日内亏损熔断等）"""
    try:
        alerts = await service.get_alerts(user_id=current_user.id, limit=limit, db=db)
        return APIResponse(code=0, message="success", data=alerts)
    except Exception as e:
        return APIResponse(code=500, message=f"获取告警列表失败: {str(e)}", data=None)
