"""
自选股管理 API 路由模块

提供自选股的增删改查、行业分布统计接口。
所有接口需登录认证，按用户隔离数据。
"""

from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.user import User
from app.schemas.base import APIResponse
from app.schemas.watchlist import (
    WatchlistCreateRequest,
    WatchlistBatchCreateRequest,
    WatchlistListResponse,
    WatchlistResponse,
    WatchlistUpdateRequest,
)
from app.services.watchlist_service import WatchlistService

router = APIRouter(prefix="/watchlist", tags=["自选股"])


def _service() -> WatchlistService:
    return WatchlistService()


@router.get(
    "",
    response_model=APIResponse,
    summary="获取自选股列表",
    description="返回当前用户全部自选股，附带实时行情、持仓市值与浮动盈亏",
)
async def list_watchlist(
    with_quote: bool = True,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    service: WatchlistService = Depends(_service),
) -> APIResponse:
    """
    查询自选股列表

    - **with_quote**: 是否拉取实时行情（默认开启，关闭可提升响应速度）
    """
    items = await service.list_watchlist(current_user.id, db, with_quote=with_quote)
    return APIResponse(
        code=0,
        message="success",
        data=WatchlistListResponse(items=items, total=len(items)),
    )


@router.post(
    "",
    response_model=APIResponse,
    summary="添加自选股",
    description="录入一只关注标的，可指定行业分类、成本价与持仓数量",
)
async def add_watchlist(
    request: WatchlistCreateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    service: WatchlistService = Depends(_service),
) -> APIResponse:
    """
    添加自选股

    股票名称留空时系统会自动从行情源补全。同一标的不可重复添加。
    """
    try:
        item = await service.add_watchlist(current_user.id, request, db)
        return APIResponse(code=0, message="添加成功", data=item)
    except ValueError as e:
        return APIResponse(code=409, message=str(e), data=None)


@router.post(
    "/batch",
    response_model=APIResponse,
    summary="★ 批量添加自选股（龙虎榜勾选录入）",
    description=(
        "一次添加多条自选股。★ 配合「近期龙虎榜建议」使用："
        "前端勾选若干只 → 一次提交 → 批量入库。"
        "已存在的按 on_exist 处理（skip 跳过 / overwrite 覆盖名称与行业）。"
    ),
)
async def add_watchlist_batch(
    payload: WatchlistBatchCreateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    service: WatchlistService = Depends(_service),
) -> APIResponse:
    """★ 批量添加自选股 —— 龙虎榜勾选后一次录入 ★"""
    try:
        result = await service.add_watchlist_batch(
            user_id=current_user.id,
            requests=list(payload.items),
            db=db,
            on_exist=payload.on_exist,
        )
        msg = f"已录入 {result['ok']} 只"
        if result["skipped"]:
            msg += f"，跳过 {result['skipped']} 只（已在股池）"
        if result["failed"]:
            msg += f"，失败 {result['failed']} 只"
        return APIResponse(code=0, message=msg, data=result)
    except Exception as e:
        return APIResponse(code=500, message=f"批量录入失败: {str(e)[:160]}", data=None)


@router.put(
    "/{item_id}",
    response_model=APIResponse,
    summary="更新自选股",
    description="修改自选股的行业分类、成本价或持仓数量",
)
async def update_watchlist(
    item_id: int,
    request: WatchlistUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    service: WatchlistService = Depends(_service),
) -> APIResponse:
    """更新自选股信息"""
    item = await service.update_watchlist(item_id, current_user.id, request, db)
    if not item:
        return APIResponse(code=404, message="自选股不存在或无权操作", data=None)
    return APIResponse(code=0, message="更新成功", data=item)


@router.delete(
    "/{item_id}",
    response_model=APIResponse,
    summary="删除自选股",
    description="从自选股列表中移除指定标的",
)
async def remove_watchlist(
    item_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    service: WatchlistService = Depends(_service),
) -> APIResponse:
    """删除自选股"""
    ok = await service.remove_watchlist(item_id, current_user.id, db)
    if not ok:
        return APIResponse(code=404, message="自选股不存在或无权操作", data=None)
    return APIResponse(code=0, message="删除成功", data={"id": item_id})


@router.get(
    "/industry-summary",
    response_model=APIResponse,
    summary="自选股行业分布",
    description="统计自选股的行业分类分布，用于行业集中度分析",
)
async def industry_summary(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    service: WatchlistService = Depends(_service),
) -> APIResponse:
    """获取自选股行业分布统计"""
    summary = await service.get_industry_summary(current_user.id, db)
    return APIResponse(code=0, message="success", data=summary)


@router.post(
    "/fill-industry",
    response_model=APIResponse,
    summary="批量回填自选股行业分类",
    description="为行业为空的存量自选股自动补齐行业标签（A股 + 港股）",
)
async def fill_industry(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> APIResponse:
    """批量回填行业分类"""
    try:
        from app.services.industry_service import industry_service

        result = await industry_service.batch_fill(current_user.id, db)
        return APIResponse(
            code=0,
            message=f"已回填 {result['filled']}/{result['total']} 只自选股的行业分类",
            data=result,
        )
    except Exception as e:
        return APIResponse(code=500, message=f"行业回填失败: {str(e)}", data=None)
