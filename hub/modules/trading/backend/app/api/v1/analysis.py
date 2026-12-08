"""
深度分析 API 路由模块

提供基于 9 维框架的深度研判接口，含全量指标、图表数据、风险信号。
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query, Path

from app.core.security import get_current_user
from app.models.user import User
from app.schemas.base import APIResponse
from app.services.deep_analysis_service import DeepAnalysisService
from app.services.analysis_framework import build_full_framework

router = APIRouter(prefix="/analysis", tags=["深度分析"])


@router.get(
    "/framework",
    summary="分析方法论框架",
    description="返回估值适用边界、财务健康信号清单、护城河分类、PE拆解等完整方法论",
)
async def get_framework() -> APIResponse:
    """
    返回完整分析框架

    包含：估值方法适用矩阵、财务健康危险信号、会计操纵十三招、
    护城河五类、PE三段拆解、杜邦公式、成长性生命周期、管理层三维、
    风险分类、9维评分定义
    """
    return APIResponse(code=0, message="success", data=build_full_framework())


@router.post(
    "/deep/{stock_code}",
    summary="深度研判（9维框架 + 全量图表）",
    description="拉取行情与K线，计算全量技术指标，9维框架化评分，LLM深度推理，输出决策/风险/操作纪律/图表数据",
)
async def deep_analyze(
    stock_code: str = Path(..., description="股票代码"),
    engine: Optional[str] = Query(
        None, description="强制引擎：local/cloud，留空智能路由"
    ),
    no_cache: bool = Query(
        False, description="跳过缓存强制重新研判（会消耗 AI 额度）"
    ),
    current_user: User = Depends(get_current_user),
    service: DeepAnalysisService = Depends(lambda: DeepAnalysisService()),
) -> APIResponse:
    """
    深度分析主接口

    相比 /llm/analyze 的增强：
    - 9 维框架化评分（技术/估值/基本面/财务健康/护城河/资金/情绪/政策/大盘）
    - 全量技术指标（MA/MACD/RSI/ATR/布林/年化波动/回撤/量比）
    - 风险信号扫描（基于《财务诡计》危险信号清单）
    - 估值方法自动匹配（DCF/PE/PB/EV-EBITDA/PEG/DDM/NAV）
    - 6 组图表数据（K线+均线+布林、9维雷达、累计收益、成交量、估值带、PE拆解）
    - LLM 输出「9维拆解 + 风险清单 + 操作纪律」
    """
    try:
        result = await service.analyze(
            stock_code=stock_code,
            user_id=current_user.id,
            force_engine=engine,
            use_cache=not no_cache,
        )
        if not result:
            return APIResponse(code=404, message=f"未取到 {stock_code} 的行情数据", data=None)
        msg = "深度分析完成（缓存命中）" if result.get("cached") else "深度分析完成"
        return APIResponse(code=0, message=msg, data=result)
    except Exception as e:
        return APIResponse(code=500, message=f"深度分析失败: {str(e)}", data=None)


@router.get(
    "/progress/{stock_code}",
    summary="研判进度",
    description=(
        "返回该标的当前/最近一次深度研判的阶段进度"
        "（拉行情 / 算指标 / 读财报 / 九维评分 / 扫风险 / 汇新闻 / AI推理 / 出报告）"
    ),
)
async def deep_progress(
    stock_code: str = Path(..., description="股票代码"),
    current_user: User = Depends(get_current_user),
) -> APIResponse:
    """研判进度查询（前端在等待时轮询这个接口）"""
    from app.services.analysis_cache_service import progress_tracker

    info = progress_tracker.get(current_user.id, stock_code)
    if not info:
        return APIResponse(code=0, message="无进行中的研判", data={
            "stock_code": stock_code,
            "done": True,
            "idle": True,
            "stages": [{"key": k, "label": v} for k, v in __import__(
                "app.services.analysis_cache_service", fromlist=["STAGES"]).STAGES],
        })
    return APIResponse(code=0, message="success", data=info)


@router.get(
    "/cache/stats",
    summary="研判缓存统计",
    description="返回研判缓存的条目数与 TTL",
)
async def cache_stats(
    current_user: User = Depends(get_current_user),
) -> APIResponse:
    from app.services.analysis_cache_service import analysis_cache

    return APIResponse(code=0, message="success", data=await analysis_cache.stats())


@router.post(
    "/cache/clear",
    summary="清空研判缓存",
    description="清空所有研判缓存结果（下次研判会重新调用 AI）",
)
async def cache_clear(
    current_user: User = Depends(get_current_user),
) -> APIResponse:
    from app.services.analysis_cache_service import analysis_cache

    n = await analysis_cache.clear()
    return APIResponse(code=0, message=f"已清空 {n} 条研判缓存", data={"cleared": n})


@router.get(
    "/chart/{stock_code}",
    response_model=APIResponse,
    summary="图表技术分析（分析室专用，不调 LLM）",
    description=(
        "分析师看图工作台：多周期均线 + 支撑阻力位 + 形态识别 + 背离检测 + "
        "量价关系 + 布林位置 + KDJ/CCI/OBV 等，秒级返回"
    ),
)
async def chart_analysis(
    stock_code: str = Path(..., description="股票代码"),
    period: int = Query(250, ge=60, le=500, description="分析样本交易日数"),
) -> APIResponse:
    """图表技术分析（分析室主接口）"""
    try:
        from app.services.chart_analysis_service import chart_analysis_service

        result = await chart_analysis_service.analyze(stock_code, period_days=period)
        if not result:
            return APIResponse(code=404, message=f"未取到 {stock_code} 的行情数据", data=None)
        return APIResponse(code=0, message="success", data=result)
    except Exception as e:
        return APIResponse(code=500, message=f"图表分析失败: {str(e)}", data=None)


@router.get(
    "/technical/{stock_code}",
    summary="纯技术指标（不调用LLM）",
    description="仅计算技术指标与框架化评分，适合高频刷新与图表渲染",
)
async def technical_analysis(
    stock_code: str = Path(..., description="股票代码"),
    service: DeepAnalysisService = Depends(lambda: DeepAnalysisService()),
) -> APIResponse:
    """轻量级技术面分析（秒级返回，不消耗 LLM 额度）"""
    try:
        market_service = await service._get_market_service()
        quote = await market_service.get_quote(stock_code)
        history = await market_service.get_history_quotes(stock_code, limit=250)
        indicators = service._compute_indicators(history, quote)
        scores, details = service._score_dimensions(indicators, history, quote)
        return APIResponse(
            code=0,
            message="success",
            data={
                "stock_code": stock_code,
                "quote": quote,
                "indicators": indicators,
                "dimension_scores": scores,
                "dimension_details": details,
                "weighted_score": service._weighted_score(scores),
                "charts": service._build_charts(history, indicators, scores),
            },
        )
    except Exception as e:
        return APIResponse(code=500, message=f"技术分析失败: {str(e)}", data=None)
