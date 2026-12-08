"""
LLM 决策 API 路由模块

提供 AI 决策中枢的核心接口：7维雷达评分 + LLM推演。
调用链路：行情数据 → 情报事件 → 7维评分 → LLM推理 → 决策输出。
支持本地 Ollama 和云端 API 双路由。
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query, Path

from app.schemas.llm import (
    LLMDecisionResponse,
    LLMDecisionListResponse,
)
from app.schemas.base import APIResponse
from app.services.llm_service import LLMService

router = APIRouter(prefix="/llm", tags=["AI决策中枢"])


@router.post(
    "/analyze/{stock_code}",
    response_model=APIResponse[LLMDecisionResponse],
    summary="7维雷达评分 + AI决策",
    description="对指定股票进行7维度评分，并由LLM生成交易决策（买入/卖出/持有）",
)
async def analyze_stock(
    stock_code: str = Path(..., description="股票代码"),
    user_id: int = Query(None, description="用户ID（可选，用于个性化策略）"),
    engine: str = Query(
        None,
        description="强制指定引擎：local(本地Qwen3.6-35B) / cloud(在线MiniMax M3)，留空则自动路由",
    ),
    service: LLMService = Depends(lambda: LLMService()),
) -> APIResponse:
    """
    AI 决策分析

    - **stock_code**: 股票代码
    - **engine**: 强制引擎（调试用），默认按任务类型智能路由

    完整流程：
    1. 获取该股票最近的历史行情数据（用于技术面评分）
    2. 采集相关情报事件（资金流向、新闻、公告等）
    3. 计算7维雷达评分：
       - 技术面：趋势、动量、波动率、成交量
       - 基本面：PE/PB/ROE/营收增速
       - 资金面：北向资金净流入、主力资金流向
       - 情绪面：新闻舆情情感分析
       - 政策面：行业政策利好/利空
       - 行业面：板块热度、产业链地位
       - 市场面：大盘趋势、风险偏好
    4. LLM 综合评分生成决策（buy/sell/hold）+ 置信度 + 推理链 + 反面证据
    5. 置信度修正（历史准确率 × 数据完整性 × 波动惩罚 × 评分共识）

    返回结果会保存到 llm_decisions 表，用于策略复盘。
    """
    try:
        decision = await service.analyze_and_decide(
            stock_code=stock_code, user_id=user_id, force_engine=engine
        )
        if not decision:
            return APIResponse(
                code=400,
                message=f"无法对 {stock_code} 生成决策（数据不足）",
                data=None,
            )
        return APIResponse(code=0, message="AI决策已生成", data=decision)
    except Exception as e:
        return APIResponse(code=500, message=f"AI分析失败: {str(e)}", data=None)


@router.get(
    "/engine/status",
    summary="LLM 双引擎状态",
    description="查看本地 Qwen3.6-35B 与在线 MiniMax M3 的可用状态、调用统计与成本",
)
async def engine_status():
    """返回双引擎健康检查与用量统计（前端「我的」页展示）"""
    from app.services.llm_engine import dispatcher

    return await dispatcher.health_check()


@router.get(
    "/deduction/{stock_code}",
    response_model=APIResponse[LLMDecisionListResponse],
    summary="获取推演记录列表",
    description="查询指定股票的所有历史推演决策记录",
)
async def get_deductions(
    stock_code: str = Path(..., description="股票代码"),
    limit: int = Query(20, ge=1, le=100, description="返回条数限制"),
    service: LLMService = Depends(lambda: LLMService()),
) -> APIResponse:
    """
    获取历史推演记录

    - **stock_code**: 股票代码
    - **limit**: 返回条数（默认20，最大100）

    返回该股票的所有 AI 决策记录，按时间倒序排列。
    用于策略复盘、模型迭代和回测分析。
    """
    try:
        decisions = await service.get_decisions(stock_code=stock_code, limit=limit)
        return APIResponse(
            code=0,
            message="success",
            data=LLMDecisionListResponse(decisions=decisions, total=len(decisions)),
        )
    except Exception as e:
        return APIResponse(code=500, message=f"获取推演记录失败: {str(e)}", data=None)


@router.post(
    "/deduction/run",
    response_model=APIResponse[LLMDecisionResponse],
    summary="执行一轮新的推演",
    description="手动触发指定股票的新一轮 LLM 推演（自动递增轮次）",
)
async def run_deduction(
    stock_code: str = Query(..., description="股票代码"),
    user_id: int = Query(None, description="用户ID"),
    service: LLMService = Depends(lambda: LLMService()),
) -> APIResponse:
    """
    手动触发推演

    - **stock_code**: 股票代码

    在现有自动轮询基础上，允许用户手动触发一次额外的推演。
    系统会自动递增 round_number。
    """
    try:
        decision = await service.analyze_and_decide(stock_code=stock_code, user_id=user_id)
        if not decision:
            return APIResponse(code=400, message="推演失败，数据不足", data=None)
        return APIResponse(code=0, message="推演完成", data=decision)
    except Exception as e:
        return APIResponse(code=500, message=f"推演失败: {str(e)}", data=None)
