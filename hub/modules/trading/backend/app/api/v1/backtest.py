"""
历史推演 API 路由模块

提供「时光机」模式接口：回放任意历史区间的行情并生成情景推演结论。

v2.6 新增：
    /scenarios              情景预设库（12+ 类，含驱动因子与观测指标）
    /scenarios/estimate     基于新闻的情景概率预估（不跑回测，快速）
    /chain                  产业链传导推理（不跑回测，快速）
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.schemas.base import APIResponse
from app.services.backtest_service import SCENE_PRESETS, BacktestService
from app.services.scenario_service import SCENARIO_PRESETS, scenario_service

router = APIRouter(prefix="/backtest", tags=["历史推演"])


class ReplayRequest(BaseModel):
    """历史推演请求"""

    stock_code: str = Field(..., description="股票代码")
    start_date: str = Field(..., description="起始日期 YYYY-MM-DD")
    end_date: str = Field(..., description="结束日期 YYYY-MM-DD")
    scene: Optional[str] = Field(default=None, description="历史区间场景预设标识")
    use_llm: bool = Field(default=True, description="是否调用 LLM 生成情景结论")
    scenario: Optional[str] = Field(
        default=None, description="指定情景 key；留空则自动选概率最大者"
    )


class ScenarioEstimateRequest(BaseModel):
    """情景概率预估请求（不跑历史回测）"""

    stock_code: str = Field(..., description="股票代码")


@router.get(
    "/scenes",
    response_model=APIResponse,
    summary="历史区间场景预设列表",
    description="返回内置的历史区间场景（2015股灾/2020疫情/2024政策底/2018贸易战）",
)
async def list_scenes() -> APIResponse:
    """列出所有内置历史区间场景预设"""
    scenes = [
        {
            "key": key,
            "name": info["name"],
            "start": info["start"],
            "end": info["end"],
            "context": info["context"],
        }
        for key, info in SCENE_PRESETS.items()
    ]
    return APIResponse(code=0, message="success", data=scenes)


@router.get(
    "/scenarios",
    response_model=APIResponse,
    summary="情景预设库（v2.6）",
    description=(
        "返回 12+ 类情景预设：宏观复苏/流动性危机/政策转向/出口冲击/汇率异动/地缘冲击/"
        "周期上行/需求暴增/技术突破/产能扩张/原材料成本冲击/竞争加剧/监管转向/"
        "信用事件/AI 算力链/消费刺激。每个情景带驱动因子、观测指标与观察窗口。"
    ),
)
async def list_scenarios() -> APIResponse:
    """列出所有情景预设"""
    items = [
        {
            "key": key,
            "name": cfg["name"],
            "category": cfg["category"],
            "desc": cfg["desc"],
            "drivers": cfg["drivers"],
            "indicators": cfg["indicators"],
            "horizon": cfg["horizon"],
            "keywords": cfg["keywords"][:8],
        }
        for key, cfg in SCENARIO_PRESETS.items()
    ]
    # 按类别分组
    cats: dict = {}
    for it in items:
        cats.setdefault(it["category"], []).append(it)
    return APIResponse(
        code=0,
        message="success",
        data={"items": items, "total": len(items), "by_category": cats},
    )


@router.post(
    "/scenarios/estimate",
    response_model=APIResponse,
    summary="情景概率预估（快速，不跑历史回测）",
    description=(
        "结合个股新闻 + 董通日报 + 行业分类，为 16 类情景打分并归一化为概率，"
        "默认返回概率最大的情景。用于推演前先看「当前最可能发生什么」。"
    ),
)
async def estimate_scenarios(
    request: ScenarioEstimateRequest,
    service: BacktestService = Depends(lambda: BacktestService()),
) -> APIResponse:
    """基于新闻的情景概率预估"""
    try:
        from app.services.industry_service import industry_service
        from app.services.market_service import MarketService

        industry = await industry_service.get_industry(request.stock_code)
        quote = await MarketService().get_quote(request.stock_code)
        name = (quote or {}).get("stock_name")

        news_ctx = await service._gather_news(request.stock_code, name, industry)

        merged = list(news_ctx.get("stock_news") or [])
        for d in news_ctx.get("daily") or []:
            for it in (d.get("items") or [])[:25]:
                merged.append({
                    "title": it.get("title", ""),
                    "content": it.get("content", ""),
                    "date": d.get("date", ""),
                    "media": "董通日报",
                })

        try:
            from app.services.news_service import themes_for_keywords, themes_for_industry
            themes = [h["theme"] for h in themes_for_keywords(
                [n.get("title", "") for n in merged])]
            for t in themes_for_industry(industry):
                if t not in themes:
                    themes.append(t)
        except Exception:
            themes = []

        scenarios = await scenario_service.score_scenarios(merged, industry, None, themes)
        chain = await scenario_service.build_chain(merged, industry)

        return APIResponse(
            code=0,
            message="success",
            data={
                "stock_code": request.stock_code,
                "stock_name": name,
                "industry": industry,
                "scenarios": scenarios,
                "selected": scenarios[0] if scenarios else None,
                "chain": chain,
                "news_count": len(merged),
            },
        )
    except Exception as e:
        return APIResponse(code=500, message=f"情景预估失败: {str(e)}", data=None)


@router.post(
    "/chain",
    response_model=APIResponse,
    summary="产业链传导推理（快速）",
    description=(
        "基于新闻做产业链多级传导推理：AI 需求 → 算力硬件 → 设备 → 电力 → "
        "原材料（铜）→ 用铜企业成本端冲击。返回受益环节与成本冲击清单。"
    ),
)
async def build_chain(
    request: ScenarioEstimateRequest,
    service: BacktestService = Depends(lambda: BacktestService()),
) -> APIResponse:
    """产业链传导推理"""
    try:
        from app.services.industry_service import industry_service
        from app.services.market_service import MarketService

        industry = await industry_service.get_industry(request.stock_code)
        quote = await MarketService().get_quote(request.stock_code)
        name = (quote or {}).get("stock_name")

        news_ctx = await service._gather_news(request.stock_code, name, industry)
        merged = list(news_ctx.get("stock_news") or [])
        for d in news_ctx.get("daily") or []:
            for it in (d.get("items") or [])[:25]:
                merged.append({
                    "title": it.get("title", ""),
                    "content": it.get("content", ""),
                    "date": d.get("date", ""),
                    "media": "董通日报",
                })

        chain = await scenario_service.build_chain(merged, industry)
        return APIResponse(code=0, message="success", data=chain)
    except Exception as e:
        return APIResponse(code=500, message=f"产业链推理失败: {str(e)}", data=None)


@router.post(
    "/replay",
    response_model=APIResponse,
    summary="历史情景推演",
    description=(
        "回放指定区间的历史行情，结合新闻给出情景概率与产业链传导，"
        "由 LLM 模拟当时的决策过程并给出复盘结论"
    ),
)
async def run_replay(
    request: ReplayRequest,
    service: BacktestService = Depends(lambda: BacktestService()),
) -> APIResponse:
    """
    执行历史推演

    流程：
        1. 拉取区间历史行情 + 实时行情 + 行业分类
        2. 抓取个股新闻 + 董通日报
        3. 计算区间涨跌、最大回撤、年化波动率、趋势
        4. 提取关键节点（最大单日涨跌、连续下跌段）
        5. 基于新闻为 16 类情景打分 → 概率化 → 默认选最大概率
        6. 构建产业链多级传导（受益环节 + 成本冲击）
        7. 交由 LLM 生成情景推演结论
    """
    try:
        result = await service.replay(
            stock_code=request.stock_code,
            start_date=request.start_date,
            end_date=request.end_date,
            scene=request.scene,
            use_llm=request.use_llm,
            scenario=request.scenario,
        )
        return APIResponse(code=0, message="推演完成", data=result)
    except Exception as e:
        return APIResponse(code=500, message=f"推演失败: {str(e)}", data=None)
