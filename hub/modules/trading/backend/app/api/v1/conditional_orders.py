"""
条件单 API（v3.6.6）

虚拟仓的条件单：预设触发条件 → 命中后自动委托。
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.core.security import get_current_user
from app.models.user import User
from app.schemas.base import APIResponse
from app.services.conditional_order_service import conditional_order_service

router = APIRouter()


class ConditionalOrderCreate(BaseModel):
    """创建条件单"""
    stock_code: str = Field(..., description="股票代码")
    direction: str = Field(..., description="方向：buy=买入 / sell=卖出")
    quantity: int = Field(..., gt=0, description="数量（股）")
    condition_type: str = Field(
        ..., description="条件类型：price_above / price_below / change_up / change_down"
    )
    trigger_value: float = Field(..., description="触发值（价格或涨跌幅%）")
    limit_price: Optional[float] = Field(None, description="触发后的委托价（留空=按触发价）")
    stock_name: Optional[str] = Field(None, description="股票名称")
    expires_days: Optional[int] = Field(30, description="有效天数（留空=永久）")
    note: Optional[str] = Field(None, description="备注")


@router.get(
    "/",
    response_model=APIResponse,
    summary="条件单列表",
    description="列出当前用户的所有条件单（可按状态过滤）",
)
async def list_conditional_orders(
    status: Optional[str] = Query(None, description="状态过滤：pending/triggered/..."),
    current_user: User = Depends(get_current_user),
) -> APIResponse:
    items = await conditional_order_service.list(current_user.id, status=status)
    return APIResponse(code=0, message="success", data={"items": items, "total": len(items)})


@router.post(
    "/",
    response_model=APIResponse,
    summary="创建条件单",
    description=(
        "预设触发条件，命中后自动生成普通委托。\\n"
        "条件类型：\\n"
        "  · price_above  价格 ≥ X → 常用于止盈\\n"
        "  · price_below  价格 ≤ Y → 常用于止损\\n"
        "  · change_up    当日涨幅 ≥ N% → 常用于冲高卖出\\n"
        "  · change_down  当日跌幅 ≥ N% → 常用于杀跌买入"
    ),
)
async def create_conditional_order(
    body: ConditionalOrderCreate,
    current_user: User = Depends(get_current_user),
) -> APIResponse:
    result = await conditional_order_service.create(
        user_id=current_user.id,
        stock_code=body.stock_code,
        direction=body.direction,
        quantity=body.quantity,
        condition_type=body.condition_type,
        trigger_value=body.trigger_value,
        limit_price=body.limit_price,
        stock_name=body.stock_name,
        expires_days=body.expires_days,
        note=body.note,
    )
    return APIResponse(
        code=0 if result.get("ok") else 400,
        message=result.get("message", ""),
        data=result.get("data"),
    )


@router.delete(
    "/{order_id}",
    response_model=APIResponse,
    summary="撤销条件单",
    description="撤销一条监控中的条件单",
)
async def cancel_conditional_order(
    order_id: int,
    current_user: User = Depends(get_current_user),
) -> APIResponse:
    result = await conditional_order_service.cancel(current_user.id, order_id)
    return APIResponse(
        code=0 if result.get("ok") else 400,
        message=result.get("message", ""),
        data=result.get("data"),
    )


@router.post(
    "/scan",
    response_model=APIResponse,
    summary="立即扫描一轮",
    description="手动触发一次条件单扫描（测试用；正常情况后台每 15 秒自动扫）",
)
async def scan_conditional_orders(
    current_user: User = Depends(get_current_user),
) -> APIResponse:
    result = await conditional_order_service.check_once()
    return APIResponse(code=0, message="success", data=result)
