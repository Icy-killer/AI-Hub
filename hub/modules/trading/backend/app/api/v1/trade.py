"""
交易 API 路由模块

提供委托创建、订单状态查询、撤单和持仓列表接口。
核心流程：创建委托 → 智能撮合引擎 → 更新持仓 → 返回结果。
支持限价单和市价单，T+3 复评机制在 service 层实现。

鉴权: 所有接口使用 JWT Bearer Token，用户身份从令牌解析（多用户数据隔离）。
"""

from typing import Optional

from fastapi import APIRouter, Body, Depends, Query, Path
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.trade_position import TradePosition
from app.models.user import User
from app.schemas.trade import (
    OrderCreate,
    OrderResponse,
    OrderListResponse,
    PositionResponse,
    PositionListResponse,
    PositionEntryCreate,
    PositionBatchCreate,
    PositionUpdate,
)
from app.schemas.base import APIResponse
from app.services.trade_service import TradeService


def _now_iso() -> str:
    from datetime import datetime

    return datetime.now().isoformat(timespec="seconds")


router = APIRouter(prefix="/trade", tags=["交易管理"])


@router.post(
    "/orders",
    response_model=APIResponse,
    summary="创建委托订单",
    description="提交买入/卖出委托，支持限价单和市价单（虚拟盘）",
)
async def create_order(
    order_data: OrderCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    service: TradeService = Depends(lambda: TradeService()),
) -> APIResponse:
    """
    创建委托订单

    校验逻辑：
    1. A股最小交易单位：100股（1手）；港股允许碎股（每手股数因股而异）
    2. 买入时需检查可用资金是否充足
    3. 卖出时需检查持仓数量是否足够
    """
    try:
        # 代码归一化后再判断交易单位（港股不按 100 股整手）
        std_code = TradeService._normalize_code(order_data.stock_code)
        is_hk = std_code.endswith(".HK")
        if not is_hk and order_data.quantity % 100 != 0:
            return APIResponse(
                code=400, message="A股委托数量必须是100股（1手）的整数倍", data=None
            )
        order = await service.create_order(
            user_id=current_user.id, order_data=order_data, db=db
        )
        return APIResponse(code=0, message="委托已提交", data=order)
    except Exception as e:
        return APIResponse(code=400, message=f"创建委托失败: {str(e)}", data=None)


@router.get(
    "/orders",
    response_model=APIResponse,
    summary="查询委托列表",
    description="获取当前用户的全部委托订单",
)
async def list_orders(
    limit: int = Query(50, ge=1, le=200, description="返回条数限制"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    service: TradeService = Depends(lambda: TradeService()),
) -> APIResponse:
    """查询当前用户的委托订单列表"""
    try:
        orders = await service.list_orders(user_id=current_user.id, db=db, limit=limit)
        return APIResponse(
            code=0,
            message="success",
            data=OrderListResponse(orders=orders, total=len(orders)),
        )
    except Exception as e:
        return APIResponse(code=500, message=f"获取委托列表失败: {str(e)}", data=None)


@router.get(
    "/orders/{order_id}/status",
    response_model=APIResponse,
    summary="查询订单状态",
    description="获取指定订单的实时状态和成交信息",
)
async def get_order_status(
    order_id: int = Path(..., ge=1, description="订单ID"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    service: TradeService = Depends(lambda: TradeService()),
) -> APIResponse:
    """查询订单实时状态"""
    try:
        order = await service.get_order(user_id=current_user.id, order_id=order_id, db=db)
        if not order:
            return APIResponse(code=404, message="订单不存在", data=None)
        return APIResponse(code=0, message="success", data=order)
    except Exception as e:
        return APIResponse(code=500, message=f"查询订单失败: {str(e)}", data=None)


@router.post(
    "/orders/{order_id}/cancel",
    response_model=APIResponse,
    summary="撤销委托订单",
    description="撤销待撮合状态的订单（已成交订单不可撤销）",
)
async def cancel_order(
    order_id: int = Path(..., ge=1, description="订单ID"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    service: TradeService = Depends(lambda: TradeService()),
) -> APIResponse:
    """撤销 pending 状态的委托订单"""
    try:
        order = await service.cancel_order(
            user_id=current_user.id, order_id=order_id, db=db
        )
        if not order:
            return APIResponse(code=404, message="订单不存在或无法撤销", data=None)
        return APIResponse(code=0, message="委托已撤销", data=order)
    except Exception as e:
        return APIResponse(code=400, message=f"撤销委托失败: {str(e)}", data=None)


@router.get(
    "/positions",
    response_model=APIResponse,
    summary="持仓列表",
    description="获取当前用户所有股票持仓及浮动盈亏",
)
async def get_positions(
    account_type: Optional[str] = Query(
        None, description="账户类型：real=实仓 / virtual=虚拟仓；不传=全部"
    ),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    service: TradeService = Depends(lambda: TradeService()),
) -> APIResponse:
    """
    获取持仓列表

    返回用户当前持有的所有股票仓位，包含：
    - 持有数量、平均成本价、当前市价
    - 持仓市值、浮动盈亏
    - 总持仓市值和总浮动盈亏汇总

    ★ v3.4：account_type 可分别取实仓与虚拟仓（两者独立统计）
    """
    try:
        if account_type not in (None, "", "real", "virtual"):
            account_type = None
        result = await service.get_user_positions(
            user_id=current_user.id, db=db, account_type=account_type
        )
        return APIResponse(code=0, message="success", data=result)
    except Exception as e:
        return APIResponse(code=500, message=f"获取持仓列表失败: {str(e)}", data=None)


@router.delete(
    "/orders/{order_id}",
    response_model=APIResponse,
    summary="删除委托记录",
    description="彻底删除一条委托记录（区别于撤单：撤单保留记录，删除移除记录）",
)
async def delete_order(
    order_id: int = Path(..., ge=1, description="订单ID"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    service: TradeService = Depends(lambda: TradeService()),
) -> APIResponse:
    """删除指定委托记录"""
    try:
        ok = await service.delete_order(
            user_id=current_user.id, order_id=order_id, db=db
        )
        if not ok:
            return APIResponse(code=404, message="订单不存在", data=None)
        return APIResponse(code=0, message="委托记录已删除", data={"id": order_id})
    except Exception as e:
        return APIResponse(code=500, message=f"删除委托失败: {str(e)}", data=None)


@router.delete(
    "/orders",
    response_model=APIResponse,
    summary="清空历史委托",
    description="清空所有非 pending 状态的委托记录（保留待撮合委托）",
)
async def clear_orders(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    service: TradeService = Depends(lambda: TradeService()),
) -> APIResponse:
    """清空历史委托记录"""
    try:
        result = await service.clear_orders(user_id=current_user.id, db=db)
        return APIResponse(
            code=0,
            message=f"已清空 {result['deleted']} 条历史委托",
            data=result,
        )
    except Exception as e:
        return APIResponse(code=500, message=f"清空委托失败: {str(e)}", data=None)


@router.delete(
    "/positions/{position_id}",
    response_model=APIResponse,
    summary="删除持仓记录",
    description="删除一条持仓记录（用于手动清仓后清理数据）",
)
async def delete_position(
    position_id: int = Path(..., ge=1, description="持仓ID"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    service: TradeService = Depends(lambda: TradeService()),
) -> APIResponse:
    """删除指定持仓记录"""
    try:
        ok = await service.delete_position(
            user_id=current_user.id, position_id=position_id, db=db
        )
        if not ok:
            return APIResponse(code=404, message="持仓不存在", data=None)
        return APIResponse(code=0, message="持仓记录已删除", data={"id": position_id})
    except Exception as e:
        return APIResponse(code=500, message=f"删除持仓失败: {str(e)}", data=None)


# ============================================================
# 持仓录入（v3.3）
#   · 录入已持仓（价格、股数固定，不走模拟交易撮合）
#   · 港股成本可用人民币录入（录入时锁定汇率）
# ============================================================


@router.post(
    "/positions/entry",
    response_model=APIResponse,
    summary="录入已持仓",
    description=(
        "直接录入真实账户的持仓（价格与股数固定）。"
        "港股成本可用人民币或港币录入："
        "若填人民币，系统按录入时的实时汇率折算并**锁定**，"
        "之后汇率变化不会改写你的历史成本。"
    ),
)
async def add_position_entry(
    payload: PositionEntryCreate,
    account_type: Optional[str] = Query(
        "real", description="账户类型：real=实仓 / virtual=虚拟仓"
    ),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> APIResponse:
    """录入一条已持仓

    ★ v3.6.9 修：原来**不传 account_type** → 永远进实仓
      → 虚拟仓无法手工录入持仓（模拟盘建仓只能靠委托成交）
    """
    try:
        from app.services.position_entry_service import position_entry_service

        if account_type not in (None, "", "real", "virtual"):
            account_type = "real"
        result = await position_entry_service.add_position(
            user_id=current_user.id,
            stock_code=payload.stock_code,
            quantity=payload.quantity,
            cost_price=payload.cost_price,
            cost_currency=payload.cost_currency,
            stock_name=payload.stock_name,
            note=payload.note,
            fx_rate=payload.fx_rate,
            account_type=account_type or "real",
            db=db,
        )
        return APIResponse(code=0, message=result.get("message", "录入成功"), data=result)
    except ValueError as e:
        return APIResponse(code=400, message=str(e), data=None)
    except Exception as e:
        return APIResponse(code=500, message=f"录入失败: {str(e)}", data=None)


@router.post(
    "/positions/entry/batch",
    response_model=APIResponse,
    summary="批量录入已持仓",
    description="一次录入多条持仓（适合从券商 App 复制粘贴）",
)
async def add_position_entry_batch(
    payload: PositionBatchCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> APIResponse:
    """批量录入持仓"""
    try:
        from app.services.position_entry_service import position_entry_service

        result = await position_entry_service.add_positions_batch(
            user_id=current_user.id,
            items=[it.model_dump() for it in payload.items],
            db=db,
        )
        msg = f"成功 {result['ok']} 条"
        if result["failed"]:
            msg += f"，失败 {result['failed']} 条"
        return APIResponse(code=0, message=msg, data=result)
    except Exception as e:
        return APIResponse(code=500, message=f"批量录入失败: {str(e)}", data=None)


@router.get(
    "/positions/entry/preview",
    response_model=APIResponse,
    summary="换算预览",
    description=(
        "录入前的换算预览：港股实时价（港币）→ 人民币、"
        "成本（人民币）→ 原币成本、预估盈亏比例"
    ),
)
async def preview_position_entry(
    stock_code: str = Query(..., description="股票代码"),
    cost_price: float = Query(..., gt=0, description="成本价"),
    cost_currency: str = Query("CNY", description="CNY / HKD"),
    quantity: int = Query(0, ge=0, description="股数（填了会算总市值与盈亏）"),
    fx_rate: Optional[float] = Query(None, description="指定汇率（默认取实时）"),
) -> APIResponse:
    """换算预览"""
    try:
        from app.services.position_entry_service import position_entry_service

        result = await position_entry_service.preview_conversion(
            stock_code=stock_code,
            cost_price=cost_price,
            cost_currency=cost_currency,
            quantity=quantity,
            fx_rate=fx_rate,
        )
        return APIResponse(code=0, message="success", data=result)
    except Exception as e:
        return APIResponse(code=500, message=f"预览失败: {str(e)}", data=None)


@router.put(
    "/positions/{position_id}/entry",
    response_model=APIResponse,
    summary="修改已录入持仓",
    description="修改手工录入的持仓（股数 / 成本价 / 币种）",
)
async def update_position_entry(
    position_id: int = Path(..., ge=1, description="持仓ID"),
    payload: PositionUpdate = Body(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> APIResponse:
    """修改持仓（重新换算并锁定新汇率）"""
    try:
        from app.services.position_entry_service import position_entry_service
        from app.services.fx_service import get_hkd_cny_rate, hkd_to_cny, is_hk_code

        result = await db.execute(
            select(TradePosition).where(
                TradePosition.id == position_id,
                TradePosition.user_id == current_user.id,
            )
        )
        pos = result.scalar_one_or_none()
        if pos is None:
            return APIResponse(code=404, message="持仓不存在", data=None)

        extra = dict(pos.extra_info or {})
        currency = (payload.cost_currency or pos.cost_currency or "CNY").upper()
        rate = get_hkd_cny_rate()

        if payload.quantity is not None:
            pos.quantity = payload.quantity

        if payload.cost_price is not None:
            pos.avg_cost = (
                hkd_to_cny(payload.cost_price, rate) if currency == "HKD"
                else round(payload.cost_price, 6)
            )
            pos.cost_currency = currency
            pos.cost_fx_rate = rate
            if is_hk_code(pos.stock_code):
                pos.cost_price_native = (
                    round(payload.cost_price / rate, 6) if currency == "CNY"
                    else round(payload.cost_price, 6)
                )

        if payload.note is not None:
            extra["note"] = payload.note
        extra["entry_source"] = "manual"
        extra["updated_at"] = _now_iso()
        pos.extra_info = extra

        await db.commit()
        await db.refresh(pos)

        return APIResponse(
            code=0, message="修改成功",
            data={"position": position_entry_service._to_dict(pos),
                  "fx": {"rate": round(rate, 6), "rate_text": f"1 港币 = {rate:.4f} 人民币"}},
        )
    except Exception as e:
        return APIResponse(code=500, message=f"修改失败: {str(e)}", data=None)


@router.get(
    "/account/overview",
    response_model=APIResponse,
    summary="账户总览",
    description="返回虚拟盘账户的净值、可用资金、持仓市值与当日盈亏",
)
async def account_overview(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    service: TradeService = Depends(lambda: TradeService()),
) -> APIResponse:
    """账户资产总览（驾驶舱 KPI 卡片数据源）"""
    try:
        overview = await service.get_account_overview(user_id=current_user.id, db=db)
        return APIResponse(code=0, message="success", data=overview)
    except Exception as e:
        return APIResponse(code=500, message=f"获取账户总览失败: {str(e)}", data=None)
