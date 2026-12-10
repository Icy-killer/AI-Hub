"""
筹码分布 + 龙虎榜 API（2026-12-10）

    GET /api/v1/chip/{stock_code}     一只票的筹码分布 + 动态判断
    GET /api/v1/chip-panel/{code}     筹码 + 行业（深度研判用）
    GET /api/v1/dragon-tiger         近期龙虎榜
    GET /api/v1/dragon-tiger/suggest 自选股录入建议

数据源：AKShare → 东方财富（东财对单 IP 有限流，★ 服务里有本地快照降级）。
"""

from typing import Any, Dict

from fastapi import APIRouter, Query

from app.services import chip_service as CS

router = APIRouter(prefix="", tags=["筹码与龙虎榜"])


@router.get("/chip/{stock_code}", summary="筹码分布与动态")
async def get_chip(stock_code: str, force: bool = Query(False)) -> Dict[str, Any]:
    """★ ★ ★ 拿一只票的筹码分布（★ ★ ★ CYQ：获利比例/成本价/集中度）+ 动态判断 ★ ★ ★"""
    return await CS.get_chip(stock_code, force=force)


@router.get("/chip-panel/{stock_code}", summary="筹码 + 行业（深度研判用）")
async def get_chip_panel(stock_code: str, force: bool = Query(False)) -> Dict[str, Any]:
    """★ ★ ★ 深度研判用：★ ★ ★ 筹码动态 + 所属行业 ★ ★ ★"""
    return await CS.get_chip_panel(stock_code, force=force)


@router.get("/dragon-tiger", summary="近期龙虎榜")
async def get_dragon_tiger(
    start_date: str = Query("", description="YYYYMMDD"),
    end_date: str = Query("", description="YYYYMMDD"),
    limit: int = Query(60, ge=1, le=300),
) -> Dict[str, Any]:
    """★ ★ ★ 近期龙虎榜（含净买额、换手率、上榜后表现、建议分）★★ ★ ★"""
    return await CS.get_lhb(start_date=start_date, end_date=end_date, limit=limit)


@router.get("/dragon-tiger/suggest", summary="自选股录入建议")
async def get_dragon_tiger_suggest(limit: int = Query(20, ge=1, le=100)) -> Dict[str, Any]:
    """★ ★ ★ 自选股录入时给的「近期龙虎榜建议」★★ ★ ★"""
    return await CS.get_lhb_suggest(limit=limit)
