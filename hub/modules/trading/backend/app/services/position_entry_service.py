"""
📥 持仓录入服务（v3.3）

解决虎哥的两个实际痛点：

**痛点 1：录入已持仓（价格、股数固定）**
    以前的持仓只能通过"模拟交易下单 → 成交"产生，
    但真实账户的持仓是**买之前就有的**，成本和股数都是既成事实。
    这里提供直接录入：填代码 + 股数 + 成本价 + 币种 → 立刻出现在持仓表。

**痛点 2：港股成本用人民币录入**
    腾讯实时 396.2 港币 → 折 335.0861 人民币（汇率 0.8458）
    成本 384.0524 人民币（券商 App 显示的换算成本）
    → 内部统一折算成人民币口径算盈亏

★ 三个关键设计：
    1. **录入时锁定汇率**（cost_fx_rate）
       汇率一变历史成本就被改写 → 盈亏跟着变，用户看到"昨天赚今天亏"的假象。
       所以录入那一刻把汇率存下来，之后用存的那个。
    2. **内部统一人民币口径**
       avg_cost 永远存人民币成本，现价也折成人民币 → 盈亏计算不用管币种。
       同时保留 cost_price_native（原币成本）用于展示。
    3. **现价实时折算**
       行情是港币，展示前按**实时汇率**折人民币（现价是当下的，当然用当下汇率）。
       注意：现价用实时汇率、成本用锁定汇率 —— 这正是券商 App 的做法
       （成本是你买入那天锁定的，现价是今天的市场价）。
"""
from typing import Any, Dict, Optional

from sqlalchemy import select

from app.core.database import async_session_factory
from app.models.trade_position import TradePosition
from app.services.fx_service import (
    get_hkd_cny_rate,
    hkd_to_cny,
    is_hk_code,
    normalize_code,
)


class PositionEntryService:
    """持仓录入服务"""

    # ==================== 录入 ====================
    async def add_position(
        self,
        user_id: int,
        stock_code: str,
        quantity: int,
        cost_price: float,
        cost_currency: str = "CNY",
        stock_name: Optional[str] = None,
        note: Optional[str] = None,
        fx_rate: Optional[float] = None,
        account_type: str = "real",
        db=None,
    ) -> Dict[str, Any]:
        """
        录入一条已持仓

        Args:
            user_id:        用户
            stock_code:     股票代码（港股可写 00700 / 00700.HK / hk00700）
            quantity:       股数（固定，录入后不再随交易变动）
            cost_price:     成本价（按 cost_currency 计）
            cost_currency:  成本币种：CNY（默认）/ HKD
            stock_name:     股票名称（可省，会尝试自动取）
            note:           备注
            fx_rate:        指定汇率（不传则取实时汇率并锁定）

        Returns:
            {"position": {...}, "fx": {...}, "message": "..."}
        """
        code = normalize_code(stock_code)
        currency = (cost_currency or "CNY").upper()
        if currency not in ("CNY", "HKD"):
            raise ValueError("成本币种只支持 CNY 或 HKD")

        if quantity <= 0:
            raise ValueError("股数必须大于 0")
        if cost_price <= 0:
            raise ValueError("成本价必须大于 0")

        is_hk = is_hk_code(code)
        rate = float(fx_rate) if fx_rate else get_hkd_cny_rate()

        # ---------- 换算成统一的人民币口径 ----------
        if currency == "HKD":
            # 港币成本 → 人民币成本
            cost_cny = hkd_to_cny(cost_price, rate)
            native_price = round(cost_price, 6)
        else:
            # 人民币成本直接用；若标的是港股，反推原币成本用于展示
            cost_cny = round(cost_price, 6)
            native_price = round(cost_price / rate, 6) if is_hk else round(cost_price, 6)

        # 自动取名称
        if not stock_name:
            stock_name = await self._fetch_name(code)

        extra: Dict[str, Any] = {"entry_source": "manual", "entry_at": _now_iso()}
        if note:
            extra["note"] = note
        if stock_name:
            extra["stock_name"] = stock_name
        if is_hk:
            extra["market"] = "HK"
            extra["native_currency"] = "HKD"

        # ---------- 写库 ----------
        if db is not None:
            pos = await self._upsert(db, user_id, code, quantity, cost_cny,
                                     currency, rate, native_price, extra, stock_name,
                                     account_type)
            await db.commit()
            await db.refresh(pos)
        else:
            async with async_session_factory() as session:
                pos = await self._upsert(session, user_id, code, quantity, cost_cny,
                                         currency, rate, native_price, extra, stock_name,
                                         account_type)
                await session.commit()
                await session.refresh(pos)

        return {
            "position": self._to_dict(pos),
            "fx": {
                "rate": round(rate, 6),
                "rate_text": f"1 港币 = {rate:.4f} 人民币",
                "locked": True,
            },
            "message": (
                f"已录入 {stock_name or code}：{quantity} 股，"
                f"成本 {cost_price:g} {currency}"
                + (f"（折人民币 {cost_cny:g}，锁定汇率 {rate:.4f}）"
                   if currency == "HKD" and is_hk else "")
            ),
        }

    async def _upsert(self, db, user_id, code, quantity, cost_cny,
                      currency, rate, native_price, extra, stock_name,
                      account_type: str = "real"):
        """
        已存在则更新（覆盖成本），否则新建

        ★ v3.4 修：查询必须**按 account_type 过滤** ——
          实仓与虚拟仓是两条独立记录，同一只票可以两边都有。
          不加这个条件，实仓录入会覆盖掉虚拟仓的持仓。
        """
        result = await db.execute(
            select(TradePosition).where(
                TradePosition.user_id == user_id,
                TradePosition.stock_code == code,
                TradePosition.account_type == account_type,
            )
        )
        pos = result.scalar_one_or_none()
        if pos is None:
            pos = TradePosition(
                user_id=user_id,
                stock_code=code,
                quantity=quantity,
                avg_cost=cost_cny,
                cost_currency=currency,
                cost_fx_rate=rate,
                cost_price_native=native_price,
                account_type=account_type,
                extra_info=extra,
            )
            db.add(pos)
        else:
            pos.quantity = quantity
            pos.avg_cost = cost_cny
            pos.cost_currency = currency
            pos.cost_fx_rate = rate
            pos.cost_price_native = native_price
            pos.account_type = account_type
            pos.extra_info = {**(pos.extra_info or {}), **extra}
            if stock_name:
                pos.extra_info["stock_name"] = stock_name
        return pos

    # ==================== 批量录入 ====================
    async def add_positions_batch(
        self,
        user_id: int,
        items: list,
        db=None,
    ) -> Dict[str, Any]:
        """
        批量录入（支持从券商 App 复制粘贴多行）

        items 每一项：
            {"stock_code": "00700.HK", "quantity": 100, "cost_price": 384.0524,
             "cost_currency": "CNY", "stock_name": "腾讯控股"}
        """
        ok_list, err_list = [], []
        for it in items or []:
            try:
                r = await self.add_position(
                    user_id=user_id,
                    stock_code=str(it.get("stock_code") or it.get("code") or "").strip(),
                    quantity=int(it.get("quantity") or it.get("qty") or 0),
                    cost_price=float(it.get("cost_price") or it.get("cost") or 0),
                    cost_currency=str(it.get("cost_currency") or "CNY").upper(),
                    stock_name=it.get("stock_name") or it.get("name"),
                    note=it.get("note"),
                    db=db,
                )
                ok_list.append(r["message"])
            except Exception as e:
                err_list.append(f"{it.get('stock_code')}: {e}")
        return {"ok": len(ok_list), "failed": len(err_list),
                "messages": ok_list, "errors": err_list}

    # ==================== 换算预览 ====================
    async def preview_conversion(
        self,
        stock_code: str,
        cost_price: float,
        cost_currency: str = "CNY",
        quantity: int = 0,
        fx_rate: Optional[float] = None,
    ) -> Dict[str, Any]:
        """
        换算预览（前端录入框实时显示）

        让用户在下单前就看到：
            腾讯 396.2 HKD → 335.09 CNY（汇率 0.8458）
            成本 384.05 CNY → 原币 454.00 HKD
        """
        code = normalize_code(stock_code)
        is_hk = is_hk_code(code)
        rate = float(fx_rate) if fx_rate else get_hkd_cny_rate()
        currency = (cost_currency or "CNY").upper()

        cur_price = None
        cur_price_cny = None
        if is_hk:
            try:
                from app.services.market_service import MarketService

                q = await MarketService().get_quote(code)
                if q:
                    cur_price = q.get("close")
                    cur_price_cny = hkd_to_cny(cur_price, rate) if cur_price else None
            except Exception:
                pass

        cost_cny = hkd_to_cny(cost_price, rate) if currency == "HKD" else round(cost_price, 6)
        native_cost = (round(cost_price / rate, 6) if is_hk else round(cost_price, 6))

        out: Dict[str, Any] = {
            "stock_code": code,
            "is_hk": is_hk,
            "fx_rate": round(rate, 6),
            "fx_rate_text": f"1 港币 = {rate:.4f} 人民币",
            "cost_currency": currency,
            "cost_price_input": cost_price,
            "cost_price_cny": cost_cny,
            "cost_price_native": native_cost,
            "native_currency": "HKD" if is_hk else "CNY",
        }
        if cur_price:
            out["current_price_native"] = cur_price
            out["current_price_cny"] = cur_price_cny
            out["pnl_pct"] = (
                round((cur_price_cny - cost_cny) / cost_cny * 100, 2)
                if cost_cny else None
            )
        if quantity:
            out["cost_total_cny"] = round(cost_cny * quantity, 2)
            if cur_price_cny:
                out["market_value_cny"] = round(cur_price_cny * quantity, 2)
                out["unrealized_pnl_cny"] = round((cur_price_cny - cost_cny) * quantity, 2)
        return out

    # ==================== 工具 ====================
    async def _fetch_name(self, code: str) -> Optional[str]:
        """
        取股票名称

        优先走本地符号表快照（内存匹配，<5ms，不依赖网络），
        再退到实时行情（快照没有时用）。
        """
        # 1) 本地符号表（search 的排序规则里「代码完全匹配」排第一）
        try:
            from app.services.search_service import search_service

            hits = await search_service.search(code, limit=1)
            for h in hits or []:
                if (h.get("code") or "").upper() == code.upper():
                    return h.get("name") or h.get("stock_name")
            if hits:
                return hits[0].get("name") or hits[0].get("stock_name")
        except Exception:
            pass
        # 2) 实时行情
        try:
            from app.services.market_service import MarketService

            q = await MarketService().get_quote(code)
            return (q or {}).get("stock_name")
        except Exception:
            return None

    @staticmethod
    def _to_dict(pos: TradePosition) -> Dict[str, Any]:
        extra = pos.extra_info or {}
        return {
            "id": pos.id,
            "stock_code": pos.stock_code,
            "stock_name": extra.get("stock_name"),
            "quantity": pos.quantity,
            "avg_cost": round(pos.avg_cost or 0, 6),
            "cost_currency": pos.cost_currency or "CNY",
            "cost_fx_rate": pos.cost_fx_rate,
            "cost_price_native": pos.cost_price_native,
            "current_price": pos.current_price,
            "market_value": pos.market_value,
            "unrealized_pnl": pos.unrealized_pnl,
            "is_hk": is_hk_code(pos.stock_code),
            # ★ v3.4 前端要靠这个区分实仓/虚仓
            "account_type": pos.account_type or "virtual",
            "entry_source": extra.get("entry_source", "trade"),
            "note": extra.get("note"),
        }


def _now_iso() -> str:
    from datetime import datetime

    return datetime.now().isoformat(timespec="seconds")


position_entry_service = PositionEntryService()
