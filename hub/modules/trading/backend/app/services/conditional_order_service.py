"""
条件单服务（v3.6.6）

虎哥需求：虚拟仓要能在持仓行上直接买卖，甚至支持条件单。

实现：
    · CRUD：创建 / 列表 / 撤销
    · 监控器：后台每 N 秒扫一遍 pending 条件单
      命中条件 → 自动生成普通委托 → 状态转 triggered
    · 到期未触发 → expired

★ 只对**虚拟仓**生效（实仓是真实资金，不能自动下单）
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import select, update

from app.core.database import async_session_factory
from app.models.conditional_order import (
    ConditionalOrder,
    ConditionStatus,
    ConditionType,
)


class ConditionalOrderService:
    """条件单管理 + 自动监控"""

    def __init__(self):
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._interval = 15          # 扫描间隔（秒）

    # ==================== CRUD ====================
    async def create(
        self,
        user_id: int,
        stock_code: str,
        direction: str,
        quantity: int,
        condition_type: str,
        trigger_value: float,
        limit_price: Optional[float] = None,
        stock_name: Optional[str] = None,
        expires_days: Optional[int] = 30,
        note: Optional[str] = None,
    ) -> Dict[str, Any]:
        """创建条件单"""
        if condition_type not in {
            ConditionType.PRICE_ABOVE.value,
            ConditionType.PRICE_BELOW.value,
            ConditionType.CHANGE_UP.value,
            ConditionType.CHANGE_DOWN.value,
        }:
            return {"ok": False, "message": "不支持的条件类型"}
        if direction not in ("buy", "sell"):
            return {"ok": False, "message": "方向只能是 buy 或 sell"}
        if quantity <= 0:
            return {"ok": False, "message": "数量必须大于 0"}
        if condition_type in ("price_above", "price_below") and trigger_value <= 0:
            return {"ok": False, "message": "触发价格必须大于 0"}

        expires_at = (
            datetime.now() + timedelta(days=expires_days) if expires_days else None
        )
        async with async_session_factory() as session:
            row = ConditionalOrder(
                user_id=user_id,
                stock_code=stock_code,
                stock_name=stock_name,
                direction=direction,
                quantity=quantity,
                condition_type=condition_type,
                trigger_value=trigger_value,
                limit_price=limit_price,
                status=ConditionStatus.PENDING.value,
                expires_at=expires_at,
                note=note,
            )
            session.add(row)
            await session.commit()
            await session.refresh(row)
            return {"ok": True, "message": "条件单已创建", "data": self._to_dict(row)}

    async def list(self, user_id: int, status: Optional[str] = None) -> List[Dict[str, Any]]:
        """列出条件单"""
        async with async_session_factory() as session:
            q = select(ConditionalOrder).where(ConditionalOrder.user_id == user_id)
            if status:
                q = q.where(ConditionalOrder.status == status)
            result = await session.execute(q.order_by(ConditionalOrder.id.desc()))
            return [self._to_dict(r) for r in result.scalars().all()]

    async def cancel(self, user_id: int, order_id: int) -> Dict[str, Any]:
        """撤销条件单"""
        async with async_session_factory() as session:
            result = await session.execute(
                select(ConditionalOrder).where(
                    ConditionalOrder.id == order_id,
                    ConditionalOrder.user_id == user_id,
                )
            )
            row = result.scalar_one_or_none()
            if not row:
                return {"ok": False, "message": "条件单不存在"}
            if row.status != ConditionStatus.PENDING.value:
                return {"ok": False, "message": f"该条件单已{row.status}，无法撤销"}
            row.status = ConditionStatus.CANCELLED.value
            await session.commit()
            return {"ok": True, "message": "条件单已撤销"}

    # ==================== 监控 ====================
    async def check_once(self) -> Dict[str, Any]:
        """扫描一轮 pending 条件单（可被外部定时调用）"""
        checked = triggered = expired = 0
        async with async_session_factory() as session:
            result = await session.execute(
                select(ConditionalOrder).where(
                    ConditionalOrder.status == ConditionStatus.PENDING.value
                )
            )
            rows = list(result.scalars().all())

        if not rows:
            return {"checked": 0, "triggered": 0, "expired": 0}

        # 批量取行情（一次拿多个，避免逐个请求）
        codes = sorted({r.stock_code for r in rows})
        quotes = await self._batch_quotes(codes)

        for row in rows:
            checked += 1
            q = quotes.get(row.stock_code)
            if not q:
                continue
            # 过期检查
            if row.expires_at and row.expires_at < datetime.now():
                async with async_session_factory() as session:
                    await session.execute(
                        update(ConditionalOrder)
                        .where(ConditionalOrder.id == row.id)
                        .values(status=ConditionStatus.EXPIRED.value)
                    )
                    await session.commit()
                expired += 1
                continue

            hit = self._match(row, q)
            if not hit:
                continue

            price = q.get("close")
            try:
                order_id = await self._place_order(row, price)
            except Exception:
                order_id = None
            async with async_session_factory() as session:
                await session.execute(
                    update(ConditionalOrder)
                    .where(ConditionalOrder.id == row.id)
                    .values(
                        status=ConditionStatus.TRIGGERED.value,
                        triggered_at=datetime.now(),
                        triggered_price=price,
                        order_id=order_id,
                    )
                )
                await session.commit()
            triggered += 1

        return {"checked": checked, "triggered": triggered, "expired": expired}

    @staticmethod
    def _match(row: ConditionalOrder, q: Dict[str, Any]) -> bool:
        """判断条件是否命中"""
        price = q.get("close")
        if price is None:
            return False
        tv = row.trigger_value
        ct = row.condition_type
        if ct == ConditionType.PRICE_ABOVE.value:
            return price >= tv
        if ct == ConditionType.PRICE_BELOW.value:
            return price <= tv
        chg = q.get("change_pct")
        if chg is None:
            return False
        if ct == ConditionType.CHANGE_UP.value:
            return chg >= tv
        if ct == ConditionType.CHANGE_DOWN.value:
            return chg <= tv
        return False

    async def _place_order(self, row: ConditionalOrder, price: Optional[float]) -> Optional[int]:
        """条件触发 → 生成普通委托（走 trade_service.create_order）"""
        from app.services.trade_service import TradeService
        from app.models.trade_order import OrderDirection
        from app.schemas.trade import OrderCreate

        ts = TradeService()
        price_val = row.limit_price or price
        if not price_val:
            return None
        payload = OrderCreate(
            stock_code=row.stock_code,
            direction=OrderDirection.BUY if row.direction == "buy" else OrderDirection.SELL,
            quantity=row.quantity,
            price=price_val,
            strategy_name=f"条件单#{row.id}",
        )
        res = await ts.create_order(user_id=row.user_id, order_data=payload)
        if isinstance(res, dict):
            return res.get("id") or res.get("order_id") or (res.get("data") or {}).get("id")
        return None

    async def _batch_quotes(self, codes: List[str]) -> Dict[str, Dict[str, Any]]:
        """批量取行情"""
        out: Dict[str, Dict[str, Any]] = {}
        try:
            # ★ MarketService 是类，不是模块级单例（必须实例化）
            from app.services.market_service import MarketService

            ms = MarketService()
            sem = asyncio.Semaphore(6)

            async def one(code: str):
                async with sem:
                    try:
                        return code, await ms.get_quote(code)
                    except Exception:
                        return code, None

            for code, q in await asyncio.gather(*[one(c) for c in codes]):
                if q:
                    out[code] = q
        except Exception:
            pass
        return out

    # ==================== 后台循环 ====================
    async def start(self):
        """启动监控（挂 lifespan）"""
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._loop())
        print("[条件单] 监控已启动（每 15 秒扫描一次）")

    async def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
            self._task = None
        print("[条件单] 监控已停止")

    async def _loop(self):
        await asyncio.sleep(20)     # 启动后稍等，避免与启动期写入冲突
        while self._running:
            try:
                r = await self.check_once()
                if r.get("triggered") or r.get("expired"):
                    print(f"[条件单] 扫描 {r['checked']} 条 → 触发 {r['triggered']} · 过期 {r['expired']}")
            except Exception as e:
                print(f"[条件单] 扫描异常（不影响服务）：{e}")
            await asyncio.sleep(self._interval)

    # ==================== 序列化 ====================
    @staticmethod
    def _to_dict(row: ConditionalOrder) -> Dict[str, Any]:
        return {
            "id": row.id,
            "stock_code": row.stock_code,
            "stock_name": row.stock_name or row.stock_code,
            "direction": row.direction,
            "quantity": row.quantity,
            "condition_type": row.condition_type,
            "condition_label": {
                "price_above": f"价格 ≥ {row.trigger_value}",
                "price_below": f"价格 ≤ {row.trigger_value}",
                "change_up": f"当日涨幅 ≥ {row.trigger_value}%",
                "change_down": f"当日跌幅 ≥ {row.trigger_value}%",
            }.get(row.condition_type, row.condition_type),
            "trigger_value": row.trigger_value,
            "limit_price": row.limit_price,
            "status": row.status,
            "status_label": {
                "pending": "监控中", "triggered": "已触发", "filled": "已成交",
                "cancelled": "已撤销", "expired": "已过期",
            }.get(row.status, row.status),
            "triggered_at": row.triggered_at.isoformat() if row.triggered_at else None,
            "triggered_price": row.triggered_price,
            "order_id": row.order_id,
            "note": row.note,
            "expires_at": row.expires_at.isoformat() if row.expires_at else None,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }


conditional_order_service = ConditionalOrderService()
