"""
📊 财报基本面 API

    GET /api/v1/fundamentals/{stock_code}      完整财报数据包
    GET /api/v1/fundamentals/{stock_code}/valuation   仅估值
    GET /api/v1/fundamentals/{stock_code}/health      仅财务健康信号
    GET /api/v1/fundamentals/{stock_code}/moat        仅护城河评估
"""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query
from fastapi import Depends as Depends_

from app.schemas.base import APIResponse
from app.services.fundamentals_service import fundamentals_service, get_fundamentals_any
from app.services.market_service import MarketService

router = APIRouter(prefix="/fundamentals", tags=["财报基本面"])


def _market_service() -> MarketService:
    return MarketService()


@router.get(
    "/{stock_code}",
    response_model=APIResponse,
    summary="获取完整财报基本面数据包",
    description="基于财报三表（利润表/资产负债表/现金流量表）+ 同花顺财务指标，"
                "输出 TTM 化盈利、估值、杜邦拆解、财务健康信号、护城河评估与同业对标",
)
async def get_fundamentals(
    stock_code: str,
    price: Optional[float] = Query(None, description="当前价（不传则自动取实时行情）"),
    with_peers: bool = Query(True, description="是否做同业横向对标"),
    service: MarketService = Depends_(_market_service),
) -> APIResponse:
    try:
        current_price = price
        if current_price is None:
            quote = await service.get_quote(stock_code)
            current_price = quote.get("close") if quote else None

        data = await get_fundamentals_any(
            stock_code, current_price=current_price, with_peers=with_peers
        )
        if not data:
            return APIResponse(
                code=404,
                message=f"未找到 {stock_code} 的财报数据",
                data=None,
            )
        return APIResponse(code=0, message="success", data=data)
    except Exception as e:
        return APIResponse(code=500, message=f"财报获取失败: {str(e)}", data=None)


@router.get(
    "/{stock_code}/valuation",
    response_model=APIResponse,
    summary="仅估值数据",
)
async def get_valuation(
    stock_code: str,
    price: Optional[float] = Query(None),
) -> APIResponse:
    try:
        data = await get_fundamentals_any(stock_code, current_price=price)
        if not data:
            return APIResponse(code=404, message="未找到财报数据", data=None)
        return APIResponse(code=0, message="success", data={
            "valuation": data.get("valuation"),
            "growth": data.get("growth"),
            "dupont": data.get("dupont"),
            "peer_benchmark": data.get("peer_benchmark"),
        })
    except Exception as e:
        return APIResponse(code=500, message=f"获取失败: {str(e)}", data=None)


@router.get(
    "/{stock_code}/health",
    response_model=APIResponse,
    summary="仅财务健康信号扫描",
)
async def get_health(stock_code: str) -> APIResponse:
    try:
        data = await get_fundamentals_any(stock_code)
        if not data:
            return APIResponse(code=404, message="未找到财报数据", data=None)
        return APIResponse(code=0, message="success", data={
            "health": data.get("health"),
            "quality": data.get("quality"),
            "report_period": data.get("report_period_label"),
        })
    except Exception as e:
        return APIResponse(code=500, message=f"获取失败: {str(e)}", data=None)


@router.get(
    "/{stock_code}/moat",
    response_model=APIResponse,
    summary="仅护城河评估",
)
async def get_moat(stock_code: str) -> APIResponse:
    try:
        data = await get_fundamentals_any(stock_code, with_peers=True)
        if not data:
            return APIResponse(code=404, message="未找到财报数据", data=None)
        return APIResponse(code=0, message="success", data={
            "moat": data.get("moat"),
            "peer_benchmark": data.get("peer_benchmark"),
            "peers": data.get("peers"),
        })
    except Exception as e:
        return APIResponse(code=500, message=f"获取失败: {str(e)}", data=None)
