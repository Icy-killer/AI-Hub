"""
⭐ 自选股技术评分榜 API（v3.6.0）

    GET /api/v1/screener/ranking?limit=0&force=false
        自选股技术面评分排名（limit=0 表示全部）
    POST /api/v1/screener/refresh
        强制重算（忽略缓存）
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.user import User
from app.schemas.base import APIResponse
from app.services.screener_service import screener_service
from app.services.position_analytics_service import position_analytics_service

router = APIRouter(prefix="/screener", tags=["自选股评分榜"])


@router.get(
    "/ranking",
    response_model=APIResponse,
    summary="自选股技术评分排名",
    description=(
        "对全部自选股计算技术面 7 维加权总分并排名。"
        "结果缓存 30 分钟（盘中数据变化慢），force=true 可强制重算。"
    ),
)
async def get_ranking(
    limit: int = Query(0, ge=0, le=500, description="返回前 N 名，0=全部"),
    force: bool = Query(False, description="true=忽略缓存重算"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> APIResponse:
    try:
        data = await screener_service.rank(limit=limit, force=force)
        return APIResponse(code=0, message="success", data=data)
    except Exception as e:
        return APIResponse(code=500, message=f"评分排名计算失败: {str(e)}", data=None)


@router.post(
    "/refresh",
    response_model=APIResponse,
    summary="强制重算评分排名",
)
async def refresh_ranking(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> APIResponse:
    try:
        data = await screener_service.rank(limit=0, force=True)
        return APIResponse(code=0, message="已重算", data=data)
    except Exception as e:
        return APIResponse(code=500, message=f"重算失败: {str(e)}", data=None)

@router.get(
    "/positions",
    response_model=APIResponse,
    summary="持仓建议与目标价",
    description=(
        "给每只持仓返回：技术面总分/等级、操作建议、目标价区间（支撑~压力）、"
        "止损位、到目标位的空间。可用于排序观察。"
    ),
)
async def position_advice(
    account_type: str = Query("real", description="账户类型：real=实仓 / virtual=虚拟仓"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> APIResponse:
    try:
        items = await screener_service.position_advice(account_type=account_type)
        return APIResponse(code=0, message="success", data={"items": items, "total": len(items)})
    except Exception as e:
        return APIResponse(code=500, message=f"持仓建议计算失败: {str(e)}", data=None)

@router.get(
    "/analytics",
    response_model=APIResponse,
    summary="持仓分析（实仓虚仓共用）",
    description=(
        "实仓与虚拟仓**共用同一套结构**（只有数据不同，界面完全一致）。\n"
        "返回：仓位分布饼图 / 行业分布柱状图 / 当日盈亏柱状图 / 累计盈亏柱状图 / "
        "风险指标 / 技术面建议。"
    ),
)
async def position_analytics(
    account_type: str = Query("real", description="账户类型：real=实仓 / virtual=虚拟仓"),
    current_user: User = Depends(get_current_user),
) -> APIResponse:
    try:
        data = await position_analytics_service.analyze(
            account_type=account_type, user_id=current_user.id
        )
        return APIResponse(code=0, message="success", data=data)
    except Exception as e:
        return APIResponse(code=500, message=f"持仓分析失败: {str(e)}", data=None)
