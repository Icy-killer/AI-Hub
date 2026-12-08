"""
AI 交易建议 API（v3.6.8）

GET  /api/v1/ai-advisor/suggestions?account_type=virtual
     → 生成建议（多源融合：虚拟仓 + 自选股 + 新闻 + 行情 + 技术评分）

POST /api/v1/ai-advisor/execute   {fingerprint}
     → 一键同意 → 自动生成委托（虚拟仓成交）

POST /api/v1/ai-advisor/reject    {fingerprint}
     → 一键拒绝（不再提示）

GET  /api/v1/ai-advisor/status
     → 状态
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.core.security import get_current_user
from app.models.user import User
from app.schemas.base import APIResponse
from app.services.ai_trade_advisor_service import ai_trade_advisor

router = APIRouter()


class ExecuteRequest(BaseModel):
    fingerprint: str = Field(..., description="建议指纹（幂等键）")


@router.get(
    "/suggestions",
    response_model=APIResponse,
    summary="AI 交易建议（多源融合）",
    description=(
        "根据 **虚拟仓持仓 + 自选股池 + 情报新闻 + 实时行情 + 技术面评分** 融合出"
        "可执行的买卖建议。每条建议带 direction/quantity/price/reasons/confidence，"
        "前端可一键同意（自动下单）或拒绝。\n\n"
        "默认走**规则引擎**（秒回、不烧额度）；LLM 深度解读为可选的异步增强。"
    ),
)
async def get_suggestions(
    account_type: str = Query("virtual", description="账户类型：virtual / real"),
    max_items: int = Query(8, ge=1, le=20, description="最多返回几条"),
    include_watchlist: bool = Query(True, description="是否纳入自选股机会"),
    current_user: User = Depends(get_current_user),
) -> APIResponse:
    try:
        data = await ai_trade_advisor.advise(
            user_id=current_user.id,
            account_type=account_type,
            max_items=max_items,
            include_watchlist=include_watchlist,
        )
        return APIResponse(code=0, message="success", data=data)
    except Exception as e:
        import traceback
        traceback.print_exc()
        return APIResponse(code=500, message=f"AI 建议生成失败: {str(e)}", data=None)


@router.post(
    "/execute",
    response_model=APIResponse,
    summary="一键同意建议 → 自动下单",
)
async def execute_suggestion(
    payload: ExecuteRequest,
    account_type: str = Query("virtual"),
    current_user: User = Depends(get_current_user),
) -> APIResponse:
    res = await ai_trade_advisor.execute(
        user_id=current_user.id,
        fingerprint=payload.fingerprint,
        account_type=account_type,
    )
    return APIResponse(code=res.get("code", 0), message=res.get("message", ""), data=res.get("data"))


@router.post(
    "/reject",
    response_model=APIResponse,
    summary="一键拒绝建议",
)
async def reject_suggestion(
    payload: ExecuteRequest,
    current_user: User = Depends(get_current_user),
) -> APIResponse:
    res = await ai_trade_advisor.reject(payload.fingerprint)
    return APIResponse(code=res.get("code", 0), message=res.get("message", ""), data=res.get("data"))


@router.get("/status", response_model=APIResponse, summary="AI 建议服务状态")
async def advisor_status(
    current_user: User = Depends(get_current_user),
) -> APIResponse:
    return APIResponse(code=0, message="success", data=ai_trade_advisor.status())
