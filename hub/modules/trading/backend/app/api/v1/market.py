"""
行情数据 API 路由模块

提供实时行情查询和批量行情接口。
数据来源：Tushare Pro / AKShare / Wind（通过 market_service 抽象层获取）
缓存策略：Redis 5秒 TTL，降低 API 调用频率。
"""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from app.schemas.market import StockQuoteResponse, StockQuoteBatchResponse, BatchQuoteRequest
from app.schemas.base import APIResponse, ErrorResponse
from app.services.market_service import MarketService

router = APIRouter(prefix="/market", tags=["行情数据"])


# 注意：/quote/history 必须定义在 /quote/{stock_code} 之前，
# 否则 "history" 会被当成股票代码匹配掉。
@router.get(
    "/quote/history",
    response_model=APIResponse[List[StockQuoteResponse]],
    summary="获取历史行情",
    description="查询指定股票在一段时间内的历史 K 线数据",
)
async def get_history_quotes(
    stock_code: str = Query(..., description="股票代码"),
    start_date: str = Query(None, description="开始日期 YYYY-MM-DD"),
    end_date: str = Query(None, description="结束日期 YYYY-MM-DD"),
    limit: int = Query(100, ge=1, le=1000, description="返回条数限制"),
    service: MarketService = Depends(lambda: MarketService()),
) -> APIResponse:
    """
    获取历史行情 K 线数据

    - **stock_code**: 股票代码
    - **start_date**: 开始日期（可选）
    - **end_date**: 结束日期（可选）
    - **limit**: 返回条数限制（默认100，最大1000）

    返回指定时间段内的 OHLCV 数据，按时间正序排列。用于技术指标计算和图表展示。
    """
    try:
        quotes = await service.get_history_quotes(
            stock_code=stock_code,
            start_date=start_date,
            end_date=end_date,
            limit=limit,
        )
        return APIResponse(code=0, message="success", data=quotes)
    except Exception as e:
        return APIResponse(code=500, message=f"获取历史行情失败: {str(e)}", data=None)


@router.get(
    "/quote/{stock_code}",
    response_model=APIResponse[StockQuoteResponse],
    summary="获取单只股票实时行情",
    description="查询指定股票的最近一条行情记录（OHLCV）",
)
async def get_quote(
    stock_code: str,
    service: MarketService = Depends(lambda: MarketService()),
) -> APIResponse:
    """
    获取单只股票实时行情

    - **stock_code**: 股票代码，如 '600519.SH'（沪市）或 '000001.SZ'（深市）

    返回该股票的最近一条 OHLCV 记录，包含开盘价、最高价、最低价、收盘价和成交量。
    优先从 Redis 缓存读取（TTL=5秒），缓存未命中时调用数据源 API。
    """
    try:
        quote = await service.get_quote(stock_code)
        if not quote:
            return APIResponse(
                code=404,
                message=f"未找到股票 {stock_code} 的行情数据",
                data=None,
            )
        return APIResponse(code=0, message="success", data=quote)
    except Exception as e:
        return APIResponse(code=500, message=f"获取行情失败: {str(e)}", data=None)


@router.post(
    "/quotes/batch",
    response_model=APIResponse[StockQuoteBatchResponse],
    summary="批量获取行情",
    description="一次性查询多只股票的行情数据",
)
async def get_batch_quotes(
    request: BatchQuoteRequest,
    service: MarketService = Depends(lambda: MarketService()),
) -> APIResponse:
    """
    批量获取股票行情

    - **stock_codes**: 股票代码列表（最多50个）

    返回多只股票的最近行情记录。适用于自选股列表、板块行情展示等场景。
    """
    try:
        quotes = await service.get_batch_quotes(request.stock_codes)
        return APIResponse(
            code=0,
            message="success",
            data=StockQuoteBatchResponse(quotes=quotes, total=len(quotes)),
        )
    except Exception as e:
        return APIResponse(code=500, message=f"批量获取行情失败: {str(e)}", data=None)


# 注：/quote/history 已提前定义于 /quote/{stock_code} 之前（避免路径冲突）


@router.get(
    "/intraday",
    response_model=APIResponse,
    summary="★ 当天分时行情（分钟级）",
    description=(
        "取一只票**当天**的分钟级分时数据（价格 + 均价线 + 逐分钟成交量）。"
        "A 股走东财分钟线，港股走腾讯分时；东财限流时自动降级腾讯。"
    ),
)
async def get_intraday_quotes(
    stock_code: str = Query(..., description="股票代码，如 600519.SH / 00700.HK"),
    period: str = Query("1", description="分钟周期：1 / 5 / 15 / 30 / 60"),
    limit: int = Query(500, ge=10, le=1000, description="返回条数上限"),
) -> APIResponse:
    """★ 当天分时（★ 子项 5：交易台要看「当天不同时间下的 K 图」）★"""
    try:
        from app.services.intraday_service import intraday_service

        data = await intraday_service.get_intraday(
            stock_code, period=period, limit=limit
        )
        if not data.get("ok"):
            return APIResponse(code=502, message=data.get("error") or "分时数据不可用", data=data)
        return APIResponse(code=0, message="success", data=data)
    except Exception as e:
        return APIResponse(code=500, message=f"获取分时失败: {str(e)[:160]}", data=None)


@router.get(
    "/indices",
    response_model=APIResponse,
    summary="大盘指数行情",
    description="获取上证/深证/创业板/科创50/恒生等主要指数实时点位与涨跌幅",
)
async def get_indices(
    codes: Optional[str] = Query(
        None, description="指数代码列表（逗号分隔的新浪格式），留空取默认集合"
    ),
) -> APIResponse:
    """
    获取大盘指数实时行情

    返回格式：[{index_code, index_name, current, change, change_pct, ...}]
    前端「大盘监控」面板使用该接口做实时刷新。
    """
    from app.services.index_service import IndexService

    try:
        code_list = [c.strip() for c in codes.split(",") if c.strip()] if codes else None
        indices = await IndexService().get_indices(code_list)
        return APIResponse(
            code=0,
            message="success",
            data={"indices": indices, "total": len(indices)},
        )
    except Exception as e:
        return APIResponse(code=500, message=f"获取指数行情失败: {str(e)}", data=None)
