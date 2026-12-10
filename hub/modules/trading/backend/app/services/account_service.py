"""
💰 双账户服务（v3.4）—— 实仓 vs 虚拟仓

虎哥的需求：
    驾驶舱分开看「虚拟账户」和「实际账户」（单独录入的就是实仓）；
    虚拟账户金额可以设置、有重置按钮；交易台也分开实仓和虚拟仓。

核心设计：
    ┌─────────────────────┬──────────────────────┐
    │  虚拟账户（纸上）    │  实际账户（真金白银）  │
    ├─────────────────────┼──────────────────────┤
    │ 虚拟持仓 virtual    │ 实仓 real（手工录入）  │
    │ 虚拟现金 simulated  │ 实盘现金 real_cash    │
    │ 初始资金 100 万      │ 本金基数 real_base    │
    │ 可设置 / 可重置      │ 由用户自己填真实数据   │
    └─────────────────────┴──────────────────────┘

★ 为什么要分：
    虚拟盘的浮盈浮亏是「纸上」的，跟你真实账户的钱没关系。
    混在一起看会误导 —— 比如纸上赚了 10%，实际账户在亏钱，
    驾驶舱一个大数字会让人以为真实收益。
    分开后：虚拟账户练手（可重置），实际账户看真钱（不可重置）。

★ 实仓持仓来自「录入已持仓」（entry_source=manual，account_type=real），
   与虚拟交易产生的持仓互不干扰 —— 同一只票可以两边都有。
"""
from typing import Any, Dict, Optional

from sqlalchemy import select

from app.core.database import async_session_factory
from app.models.trade_order import TradeOrder
from app.models.trade_position import TradePosition
from app.models.user import User

# 虚拟账户默认初始资金
DEFAULT_VIRTUAL_CAPITAL = 1_000_000.0


class AccountService:
    """实仓 / 虚拟仓 双账户服务"""

    async def _load(self, session, user_id: int):
        user = await session.get(User, user_id)
        if not user:
            raise ValueError(f"用户 {user_id} 不存在")
        return user

    async def _positions_of(self, session, user_id: int, account_type: str):
        result = await session.execute(
            select(TradePosition).where(
                TradePosition.user_id == user_id,
                TradePosition.quantity > 0,
                TradePosition.account_type == account_type,
            )
        )
        return list(result.scalars().all())

    async def _refresh_prices(self, session, positions):
        """实时刷新现价（港股折人民币）+ ★ 当日盈亏 ★

        ★ 2026-12-10：★ 驾驶舱「价值仓」要同时显示 **当日盈亏** 与 **浮动盈亏** ★
        原来这里只刷现价与 unrealized_pnl（累计），
        而 today_pnl 只有 trade_service.refresh_prices 那条路会算 ——
        于是驾驶舱拿不到当日盈亏，实仓/虚仓的当日口径也不一致。
        ⇒ 这里补上**与 trade_service 完全一致**的算法：
            当日盈亏 = (现价 - 昨收) × 数量（人民币口径，港股按实时汇率折算）
        """
        if not positions:
            return
        from app.services.market_service import MarketService
        from app.services.fx_service import get_hkd_cny_rate, is_hk_code

        market = MarketService()
        try:
            fx = get_hkd_cny_rate()
        except Exception:
            fx = None

        for p in positions:
            try:
                quote = await market.get_quote(p.stock_code)
            except Exception:
                continue
            if not quote:
                continue
            raw = quote.get("close")
            if raw is None:
                continue
            price_cny = raw * fx if (fx and is_hk_code(p.stock_code)) else raw
            p.current_price = round(price_cny, 6)
            p.market_value = round(price_cny * p.quantity, 2)
            # ★ 浮动盈亏 = **累计**（从成本算到现在）
            p.unrealized_pnl = round((price_cny - p.avg_cost) * p.quantity, 2)
            extra = dict(p.extra_info or {})
            if is_hk_code(p.stock_code):
                extra["current_price_native"] = raw
                extra["native_currency"] = "HKD"
                extra["fx_rate_current"] = round(fx, 6) if fx else None

            # ★ ★ ★ 当日盈亏 = (现价 - 昨收) × 数量 ★ ★ ★
            #   prev_close 可能缺失（港股行情源有时不给）→ 退而用 change_pct 反推
            prev_close = quote.get("prev_close") or quote.get("pre_close")
            if not prev_close:
                change_pct = quote.get("change_pct")
                close = quote.get("close")
                if change_pct is not None and close is not None:
                    try:
                        prev_close = float(close) / (1 + float(change_pct) / 100.0)
                    except (TypeError, ValueError, ZeroDivisionError):
                        prev_close = None
            if prev_close:
                prev_cny = float(prev_close) * (fx if is_hk_code(p.stock_code) else 1.0)
                extra["today_pnl"] = round((price_cny - prev_cny) * p.quantity, 2)
                extra["today_pnl_pct"] = (
                    round((price_cny - prev_cny) / prev_cny * 100, 2) if prev_cny else None
                )
            else:
                extra["today_pnl"] = None
                extra["today_pnl_pct"] = None
            p.extra_info = extra

    def _summarize(self, positions) -> Dict[str, Any]:
        """汇总一个账户的资产/盈亏。

        ★ 2026-12-10：★ 明确区分两种盈亏 ★
            unrealized_pnl = **浮动盈亏（累计）** —— 从成本算到现价
            today_pnl      = **当日盈亏**         —— 只算今天这一段
        两者口径不同，不能混用；前端价值仓要**分开显示**。
        """
        mv = round(sum((p.market_value or 0) for p in positions), 2)
        pnl = round(sum((p.unrealized_pnl or 0) for p in positions), 2)
        cost_total = round(sum((p.avg_cost or 0) * p.quantity for p in positions), 2)

        # ★ 当日盈亏：extra_info.today_pnl（由 _refresh_prices 算好）
        today_total = 0.0
        today_known = 0
        today_pct_base = 0.0
        for p in positions:
            extra = p.extra_info or {}
            t = extra.get("today_pnl")
            if t is None:
                continue
            today_total += float(t)
            today_known += 1
            # 昨收市值 = 昨收 × 数量（人民币）→ 当日盈亏率的分母
            quote = extra.get("quote") or {}
            prev_close = quote.get("prev_close")
            if prev_close:
                today_pct_base += float(prev_close) * (p.quantity or 0)

        return {
            "position_count": len(positions),
            "market_value": mv,
            # ★ 浮动盈亏（累计）
            "unrealized_pnl": pnl,
            "unrealized_pnl_pct": round(pnl / cost_total * 100, 2) if cost_total else 0,
            # ★ 当日盈亏（今天这一段）
            "today_pnl": round(today_total, 2),
            "today_pnl_pct": (
                round(today_total / today_pct_base * 100, 2) if today_pct_base else 0
            ),
            # ★ 有多少只票拿到了当日行情（没有的 today_pnl 是 None）
            "today_known": today_known,
            "today_unknown": len(positions) - today_known,
            "cost_total": cost_total,
        }

    async def get_dual_overview(
        self, user_id: int, db=None,
    ) -> Dict[str, Any]:
        """
        双账户总览（驾驶舱用）

        返回：
            {"virtual": {...}, "real": {...}}
        """
        if db is not None:
            return await self._overview_with(db, user_id)

        async with async_session_factory() as session:
            return await self._overview_with(session, user_id)

    async def _overview_with(self, session, user_id: int) -> Dict[str, Any]:
        user = await self._load(session, user_id)

        # ---------- 虚拟账户 ----------
        vpos = await self._positions_of(session, user_id, "virtual")
        await self._refresh_prices(session, vpos)
        vsum = self._summarize(vpos)
        v_cash = round(user.simulated_capital or 0, 2)
        v_asset = round(v_cash + vsum["market_value"], 2)
        v_initial = DEFAULT_VIRTUAL_CAPITAL
        v_ret = round((v_asset - v_initial) / v_initial * 100, 2) if v_initial else 0

        # ---------- 实际账户 ----------
        rpos = await self._positions_of(session, user_id, "real")
        await self._refresh_prices(session, rpos)
        rsum = self._summarize(rpos)
        r_cash = round(user.real_cash or 0, 2)
        r_asset = round(r_cash + rsum["market_value"], 2)
        r_base = round(user.real_capital_base or 0, 2)
        r_ret = round((r_asset - r_base) / r_base * 100, 2) if r_base else 0

        await session.commit()

        return {
            "virtual": {
                "label": "虚拟账户",
                "desc": "纸上交易 · 可随时重置",
                "available_cash": v_cash,
                "market_value": vsum["market_value"],
                "total_asset": v_asset,
                # ★ 浮动盈亏（累计）★★ ★ ★
                "unrealized_pnl": vsum["unrealized_pnl"],
                "unrealized_pnl_pct": vsum["unrealized_pnl_pct"],
                # ★ 当日盈亏（今天）★★ ★ ★
                "today_pnl": vsum["today_pnl"],
                "today_pnl_pct": vsum["today_pnl_pct"],
                "today_known": vsum["today_known"],
                "today_unknown": vsum["today_unknown"],
                "position_count": vsum["position_count"],
                "cost_total": vsum["cost_total"],
                "position_ratio": round(vsum["market_value"] / v_asset * 100, 2) if v_asset else 0,
                "cash_ratio": round(v_cash / v_asset * 100, 2) if v_asset else 0,
                "initial_capital": v_initial,
                "total_return": round(v_asset - v_initial, 2),
                "total_return_pct": v_ret,
                "resettable": True,
            },
            "real": {
                "label": "实际账户",
                "desc": "真实持仓 · 由你录入",
                "available_cash": r_cash,
                "market_value": rsum["market_value"],
                "total_asset": r_asset,
                # ★ 浮动盈亏（累计）★★ ★ ★
                "unrealized_pnl": rsum["unrealized_pnl"],
                "unrealized_pnl_pct": rsum["unrealized_pnl_pct"],
                # ★ 当日盈亏（今天）★★ ★ ★
                "today_pnl": rsum["today_pnl"],
                "today_pnl_pct": rsum["today_pnl_pct"],
                "today_known": rsum["today_known"],
                "today_unknown": rsum["today_unknown"],
                "position_count": rsum["position_count"],
                "cost_total": rsum["cost_total"],
                "position_ratio": round(rsum["market_value"] / r_asset * 100, 2) if r_asset else 0,
                "cash_ratio": round(r_cash / r_asset * 100, 2) if r_asset else 0,
                "initial_capital": r_base,
                "total_return": round(r_asset - r_base, 2),
                "total_return_pct": r_ret,
                "resettable": False,
                "configured": bool(r_base or r_cash or rsum["position_count"]),
            },
        }

    # ==================== 虚拟账户设置 ====================
    async def set_virtual_capital(
        self, user_id: int, capital: float, db=None,
    ) -> Dict[str, Any]:
        """设置虚拟账户初始资金（保留现有持仓，只改现金基数）"""
        if capital is None or capital <= 0:
            raise ValueError("初始资金必须大于 0")
        if db is not None:
            return await self._set_virtual_with(db, user_id, capital)
        async with async_session_factory() as session:
            return await self._set_virtual_with(session, user_id, capital)

    async def _set_virtual_with(self, session, user_id, capital) -> Dict[str, Any]:
        user = await self._load(session, user_id)
        user.simulated_capital = round(float(capital), 2)
        await session.commit()
        return {
            "available_cash": user.simulated_capital,
            "initial_capital": DEFAULT_VIRTUAL_CAPITAL,
            "message": f"虚拟账户初始资金已设为 {user.simulated_capital:,.2f} 元",
        }

    async def reset_virtual_account(
        self, user_id: int, keep_positions: bool = False, db=None,
    ) -> Dict[str, Any]:
        """
        重置虚拟账户

        · 现金恢复 100 万
        · 清空虚拟持仓（keep_positions=True 则保留）
        · 保留交易记录（历史可查）
        """
        if db is not None:
            return await self._reset_with(db, user_id, keep_positions)
        async with async_session_factory() as session:
            return await self._reset_with(session, user_id, keep_positions)

    async def _reset_with(self, session, user_id, keep_positions) -> Dict[str, Any]:
        user = await self._load(session, user_id)
        user.simulated_capital = DEFAULT_VIRTUAL_CAPITAL

        removed = 0
        if not keep_positions:
            result = await session.execute(
                select(TradePosition).where(
                    TradePosition.user_id == user_id,
                    TradePosition.account_type == "virtual",
                )
            )
            rows = list(result.scalars().all())
            for r in rows:
                await session.delete(r)
                removed += 1

        await session.commit()
        msg = f"虚拟账户已重置：现金恢复 {DEFAULT_VIRTUAL_CAPITAL:,.0f} 元"
        if not keep_positions:
            msg += f"，清空 {removed} 条虚拟持仓"
        return {
            "message": msg,
            "removed_positions": removed,
            "available_cash": DEFAULT_VIRTUAL_CAPITAL,
        }

    # ==================== 实际账户设置 ====================
    async def set_real_account(
        self, user_id: int, cash: Optional[float] = None,
        capital_base: Optional[float] = None, db=None,
    ) -> Dict[str, Any]:
        """设置实际账户的现金与本金基数"""
        if db is not None:
            return await self._set_real_with(db, user_id, cash, capital_base)
        async with async_session_factory() as session:
            return await self._set_real_with(session, user_id, cash, capital_base)

    async def _set_real_with(self, session, user_id, cash, capital_base) -> Dict[str, Any]:
        user = await self._load(session, user_id)
        if cash is not None:
            if cash < 0:
                raise ValueError("现金不能为负")
            user.real_cash = round(float(cash), 2)
        if capital_base is not None:
            if capital_base < 0:
                raise ValueError("本金基数不能为负")
            user.real_capital_base = round(float(capital_base), 2)
        await session.commit()
        return {
            "real_cash": user.real_cash,
            "real_capital_base": user.real_capital_base,
            "message": "实际账户已更新",
        }


account_service = AccountService()
