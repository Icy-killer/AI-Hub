"""
交易服务模块

负责委托订单的创建、撮合、撤销和持仓管理。
核心流程：
1. 校验：资金充足性（买入）、持仓充足性（卖出）、交易单位合法性
2. 模拟撮合：根据当前市价判断是否成交
3. 更新持仓：成交后更新 TradePosition 表，扣减/增加可用资金

设计要点：
- 虚拟盘与实盘完全隔离，仅操作 simulated_capital
- 资金模型：simulated_capital 作为"总资产"锚点，可用资金 = 总资产 - 持仓市值
- 手续费：佣金万2.5 + 卖出印花税万5（符合 A股规则）
- T+3 复评机制在 llm_service 的推演层实现
"""

from datetime import datetime
from typing import Optional, Dict, Any, List

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.config import settings
from app.models.trade_order import TradeOrder, OrderDirection, OrderStatus
from app.models.trade_position import TradePosition
from app.models.user import User
from app.schemas.trade import OrderCreate


def _num(v) -> Optional[float]:
    """安全转 float（行情字段可能是 str / None / '—'）"""
    try:
        if v is None or v == "" or v == "-":
            return None
        return round(float(v), 4)
    except (TypeError, ValueError):
        return None


class TradeService:
    """交易服务 - 委托撮合与持仓管理"""

    def __init__(self):
        self._market_service = None  # Lazy import to avoid circular dependency

    async def _get_market_service(self):
        """延迟导入 MarketService（避免循环依赖）"""
        if self._market_service is None:
            from app.services.market_service import MarketService
            self._market_service = MarketService()
        return self._market_service

    # ==================== 委托管理 ====================
    async def create_order(
        self,
        user_id: int,
        order_data: OrderCreate,
        db: Optional[AsyncSession] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        创建委托订单并尝试撮合

        Args:
            user_id: 用户ID
            order_data: 委托数据
            db: 外部传入的数据库会话（可选，缺省则自建）

        Returns:
            撮合后的订单信息
        """
        if db is not None:
            return await self._create_order_with_session(db, user_id, order_data)

        from app.core.database import async_session_factory

        async with async_session_factory() as session:
            return await self._create_order_with_session(session, user_id, order_data)

    async def _create_order_with_session(
        self, session: AsyncSession, user_id: int, order_data: OrderCreate
    ) -> Dict[str, Any]:
        """使用给定会话创建订单（核心逻辑）"""
        # 1. 检查用户
        user = await session.get(User, user_id)
        if not user:
            raise ValueError(f"用户 {user_id} 不存在")

        # 1.5 代码归一化（支持 600519 / 00700 / hk00700 等任意写法）
        stock_code = self._normalize_code(order_data.stock_code)

        # 2. 交易单位校验：A股 100 股整数倍；港股允许碎股（每手股数因股而异）
        is_hk = stock_code.endswith(".HK")
        if not is_hk and order_data.quantity % 100 != 0:
            raise ValueError("A股委托数量必须是100股（1手）的整数倍")
        if is_hk and order_data.quantity <= 0:
            raise ValueError("委托数量必须大于0")
        if order_data.quantity <= 0:
            raise ValueError("委托数量必须大于0")

        # 3. 获取当前市价
        market_service = await self._get_market_service()
        quote = await market_service.get_quote(stock_code)
        if not quote:
            raise ValueError(f"无法获取股票 {stock_code} 的行情数据")

        current_price = quote["close"]

        # 4. 计算可用资金（simulated_capital 即为可用现金）
        positions = await self._get_all_positions(session, user_id)
        available_cash = user.simulated_capital

        # 5. 方向相关校验
        if order_data.direction == OrderDirection.BUY:
            required_funds = order_data.quantity * (order_data.price or current_price)
            required_funds *= 1 + settings.COMMISSION_RATE  # 预留手续费
            if available_cash < required_funds:
                raise ValueError(
                    f"可用资金不足：需要 {required_funds:,.2f} 元，可用 {available_cash:,.2f} 元"
                )

        elif order_data.direction == OrderDirection.SELL:
            position = await self._get_position(session, user_id, stock_code)
            held = position.quantity if position else 0
            if held < order_data.quantity:
                raise ValueError(f"持仓不足：持有 {held} 股，委托 {order_data.quantity} 股")

        # 6. 创建订单记录
        order = TradeOrder(
            user_id=user_id,
            stock_code=stock_code,
            direction=order_data.direction,
            quantity=order_data.quantity,
            price=order_data.price,
            order_type=getattr(order_data, "order_type", "limit"),
            strategy_name=order_data.strategy_name,
            status=OrderStatus.PENDING,
        )
        session.add(order)
        await session.flush()  # 获取 order.id

        # 7. 模拟撮合
        await self._match_order(session, order, current_price, quote)

        # 8. 提交事务
        await session.commit()
        await session.refresh(order)

        return self._order_to_dict(order)

    async def _match_order(
        self,
        session: AsyncSession,
        order: TradeOrder,
        current_price: float,
        quote: Optional[Dict[str, Any]] = None,
    ) -> TradeOrder:
        """
        模拟撮合订单

        撮合规则：
        - 市价单（price=None）：立即以当前市价成交
        - 限价买单：委托价 >= 当前市价 → 成交
        - 限价卖单：委托价 <= 当前市价 → 成交
        - 其余情况：保持 pending，等待触价
        """
        is_market_order = order.price is None

        should_fill = False
        if is_market_order:
            should_fill = True
        elif order.direction == OrderDirection.BUY:
            should_fill = order.price >= current_price
        elif order.direction == OrderDirection.SELL:
            should_fill = order.price <= current_price

        if not should_fill:
            return order

        # 成交价：市价单用市价，限价单用委托价
        fill_price = current_price if is_market_order else order.price

        # 计算费用：佣金（双向）+ 印花税（卖出单向）
        # ★ v3.3：港股费用要按**人民币**算（资金是人民币口径）
        gross = fill_price * order.quantity
        fee_currency = "CNY"
        try:
            from app.services.fx_service import get_hkd_cny_rate, is_hk_code

            if is_hk_code(order.stock_code):
                fee_rate = get_hkd_cny_rate()
                gross = gross * fee_rate
                fee_currency = "CNY"
        except Exception:
            pass
        commission = gross * settings.COMMISSION_RATE
        stamp_tax = gross * settings.STAMP_TAX_RATE if order.direction == OrderDirection.SELL else 0.0

        order.status = OrderStatus.FILLED
        order.filled_quantity = order.quantity
        order.filled_price = fill_price
        order.commission = round(commission + stamp_tax, 4)

        # 更新持仓与资金
        await self._update_position(session, order, fill_price, commission + stamp_tax)
        return order

    async def _update_position(
        self,
        session: AsyncSession,
        order: TradeOrder,
        fill_price: float,
        fee: float,
    ):
        """
        更新持仓与账户资金（成交后调用）

        买入：加仓，重算平均成本，扣除资金
        卖出：减仓，释放资金
        """
        user_id = order.user_id
        stock_code = order.stock_code
        direction = order.direction
        quantity = order.filled_quantity
        price = order.filled_price or 0.0

        position = await self._get_position(session, user_id, stock_code)

        # ★ v3.3：口径统一 —— avg_cost 存**人民币**成本。
        #   港股委托/成交价是港币 → 必须折成人民币再入账，
        #   否则与手工录入的人民币成本混在一起，盈亏就错了。
        price_cny = price
        cost_currency = "CNY"
        fx_rate = None
        try:
            from app.services.fx_service import get_hkd_cny_rate, is_hk_code

            if is_hk_code(stock_code):
                fx_rate = get_hkd_cny_rate()
                price_cny = round(price * fx_rate, 6)
        except Exception:
            pass

        if not position:
            if direction == OrderDirection.BUY:
                extra: Dict[str, Any] = {"entry_source": "trade"}
                # ★★ v3.6.8 建仓时记下中文股票名
                #   原来只存 entry_source → 模拟成交生成的持仓没有 stock_name
                #   → 前端只能显示编码（如「600519.SH」而不是「贵州茅台」）
                #   行情接口的 quote 里就带 stock_name（新浪源返回中文名）
                try:
                    from app.services.market_service import MarketService

                    _q = await MarketService().get_quote(stock_code)
                    if _q and _q.get("stock_name"):
                        extra["stock_name"] = _q["stock_name"]
                except Exception:
                    pass
                if fx_rate:
                    extra["native_currency"] = "HKD"
                    extra["current_price_native"] = price
                    extra["fx_rate_current"] = round(fx_rate, 6)
                position = TradePosition(
                    user_id=user_id,
                    stock_code=stock_code,
                    quantity=quantity,
                    avg_cost=price_cny,
                    current_price=price_cny,
                    market_value=quantity * price_cny,
                    unrealized_pnl=0.0,
                    cost_currency=cost_currency,
                    cost_fx_rate=fx_rate,
                    extra_info=extra,
                )
                session.add(position)
        elif direction == OrderDirection.BUY:
            # 加仓：计算新的平均成本（不含手续费，费用单独从资金扣除）
            total_cost = position.avg_cost * position.quantity + price_cny * quantity
            new_quantity = position.quantity + quantity
            position.avg_cost = total_cost / new_quantity if new_quantity > 0 else 0
            position.quantity = new_quantity
            position.market_value = new_quantity * price_cny
            position.unrealized_pnl = round((price_cny - position.avg_cost) * new_quantity, 4)
            if fx_rate:
                position.cost_fx_rate = fx_rate
        elif direction == OrderDirection.SELL:
            # 减仓：直接减少持仓
            position.quantity -= quantity
            if position.is_empty:
                await session.delete(position)
            else:
                position.current_price = price_cny
                position.market_value = position.quantity * price_cny
                position.unrealized_pnl = round((price_cny - position.avg_cost) * position.quantity, 4)

        # ==================== 资金模型 ====================
        # user.simulated_capital 存储「可用现金」（人民币口径）。
        #   总资产 = 可用现金 + 持仓市值
        #   买入 → 现金减少，持仓市值增加（总资产仅因手续费微降）
        #   卖出 → 现金增加，持仓市值减少
        # ★ v3.3：港股必须用 price_cny（人民币），
        #   否则现金按港币扣、持仓市值按人民币算 → 总资产凭空漂移。
        user = await session.get(User, user_id)
        if user:
            amount_cny = price_cny * quantity
            if direction == OrderDirection.BUY:
                user.simulated_capital -= (amount_cny + fee)
            else:
                user.simulated_capital += (amount_cny - fee)
            user.simulated_capital = round(user.simulated_capital, 2)

    # ==================== 查询 ====================
    async def list_orders(
        self, user_id: int, db: Optional[AsyncSession] = None, limit: int = 50
    ) -> List[Dict[str, Any]]:
        """查询用户的委托订单列表"""
        if db is not None:
            return await self._list_orders_with_session(db, user_id, limit)

        from app.core.database import async_session_factory

        async with async_session_factory() as session:
            return await self._list_orders_with_session(session, user_id, limit)

    async def _list_orders_with_session(
        self, session: AsyncSession, user_id: int, limit: int
    ) -> List[Dict[str, Any]]:
        result = await session.execute(
            select(TradeOrder)
            .where(TradeOrder.user_id == user_id)
            .order_by(TradeOrder.created_at.desc())
            .limit(limit)
        )
        orders = result.scalars().all()
        return [self._order_to_dict(o) for o in orders]

    async def get_order(
        self, user_id: int, order_id: int, db: Optional[AsyncSession] = None
    ) -> Optional[Dict[str, Any]]:
        """查询订单状态"""
        if db is not None:
            return await self._get_order_with_session(db, user_id, order_id)

        from app.core.database import async_session_factory

        async with async_session_factory() as session:
            return await self._get_order_with_session(session, user_id, order_id)

    async def _get_order_with_session(
        self, session: AsyncSession, user_id: int, order_id: int
    ) -> Optional[Dict[str, Any]]:
        order = await session.get(TradeOrder, order_id)
        if not order or order.user_id != user_id:
            return None
        return self._order_to_dict(order)

    async def get_user_positions(
        self, user_id: int, db: Optional[AsyncSession] = None,
        account_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        获取用户持仓列表及汇总信息

        持仓的现价会被实时行情刷新。
        ★ v3.4：account_type 可指定 'real'/'virtual'，None = 全部。
        """
        if db is not None:
            return await self._positions_with_session(db, user_id, account_type)

        from app.core.database import async_session_factory

        async with async_session_factory() as session:
            return await self._positions_with_session(session, user_id, account_type)

    async def _positions_with_session(
        self, session: AsyncSession, user_id: int,
        account_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        positions = await self._get_all_positions(session, user_id, account_type)

        # 实时刷新现价
        # ★ v3.3：口径统一 —— avg_cost 存的是**人民币**成本，
        #   但港股行情是**港币**。直接赋值会算出错的盈亏
        #   （396.2 港币 - 384.05 人民币 = +12.15，实际应是 335.09 - 384.05 = -48.96）。
        #   所以港股现价要按**实时汇率**折成人民币再算
        #   （成本用锁定汇率、现价用实时汇率 —— 与券商 App 口径一致）。
        market_service = await self._get_market_service()
        fx_rate = None
        try:
            from app.services.fx_service import get_hkd_cny_rate, is_hk_code

            fx_rate = get_hkd_cny_rate()
        except Exception:
            fx_rate = None

        for p in positions:
            quote = await market_service.get_quote(p.stock_code)
            if not quote:
                continue
            raw_price = quote.get("close")
            if raw_price is None:
                continue
            price_cny = raw_price
            if fx_rate and is_hk_code(p.stock_code):
                price_cny = raw_price * fx_rate
            p.current_price = round(price_cny, 6)
            p.market_value = round(price_cny * p.quantity, 2)
            p.unrealized_pnl = round((price_cny - p.avg_cost) * p.quantity, 2)
            # 原币现价放进 extra_info（前端展示「港币价 / 人民币价」）
            extra = dict(p.extra_info or {})
            # ★★ v3.6.8 补中文股票名
            #   老持仓（v3.6.8 之前建的）extra_info 里没有 stock_name
            #   → 前端只能显示编码 → 这里刷价时顺手补上（行情 quote 里带中文名）
            if not extra.get("stock_name") and quote.get("stock_name"):
                extra["stock_name"] = quote["stock_name"]
            if is_hk_code(p.stock_code):
                extra["current_price_native"] = raw_price
                extra["native_currency"] = "HKD"
                extra["fx_rate_current"] = round(fx_rate, 6) if fx_rate else None

            # ★★ v3.6.6 当日行情快照（虎哥需求：持仓表要能看到当日涨跌/成交量额）
            #   quote 里的字段来自行情源，直接存进 extra_info 供前端渲染
            extra["quote"] = {
                # ★ v3.6.8 中文名也放进快照（前端虚仓表直接读它）
                "stock_name": quote.get("stock_name") or extra.get("stock_name") or "",
                "open": _num(quote.get("open")),
                "high": _num(quote.get("high")),
                "low": _num(quote.get("low")),
                "prev_close": _num(quote.get("prev_close") or quote.get("pre_close")),
                "change": _num(quote.get("change")),
                "change_pct": _num(quote.get("change_pct")),
                "volume": _num(quote.get("volume")),
                "amount": _num(quote.get("amount")),
                "turnover_rate": _num(quote.get("turnover_rate")),
                "amplitude": _num(quote.get("amplitude")),
                "source": quote.get("source") or "",
            }
            # 当日盈亏 = (现价 - 昨收) × 数量（人民币口径）
            prev_close = extra["quote"].get("prev_close")
            if prev_close:
                prev_cny = float(prev_close) * (fx_rate if is_hk_code(p.stock_code) else 1.0)
                extra["today_pnl"] = round((price_cny - prev_cny) * p.quantity, 2)
                extra["today_pnl_pct"] = round((price_cny - prev_cny) / prev_cny * 100, 2) if prev_cny else None
            else:
                extra["today_pnl"] = None
                extra["today_pnl_pct"] = None
            p.extra_info = extra
        await session.commit()

        total_market_value = round(sum((p.market_value or 0) for p in positions), 2)
        total_unrealized_pnl = round(sum((p.unrealized_pnl or 0) for p in positions), 2)

        items = []
        for p in positions:
            d = self._position_to_dict(p)
            d["unrealized_pnl_pct"] = (
                round((p.current_price - p.avg_cost) / p.avg_cost * 100, 2)
                if p.avg_cost and p.current_price
                else None
            )
            items.append(d)

        return {
            "positions": items,
            "total": len(items),
            "total_market_value": total_market_value,
            "total_unrealized_pnl": total_unrealized_pnl,
        }

    async def get_account_overview(
        self, user_id: int, db: Optional[AsyncSession] = None
    ) -> Dict[str, Any]:
        """
        账户总览（驾驶舱 KPI 数据源）

        返回：总资产、可用资金、持仓市值、浮动盈亏、仓位比例
        """
        if db is not None:
            return await self._overview_with_session(db, user_id)

        from app.core.database import async_session_factory

        async with async_session_factory() as session:
            return await self._overview_with_session(session, user_id)

    async def _overview_with_session(
        self, session: AsyncSession, user_id: int
    ) -> Dict[str, Any]:
        user = await session.get(User, user_id)
        if not user:
            raise ValueError(f"用户 {user_id} 不存在")

        positions_data = await self._positions_with_session(session, user_id)
        market_value = positions_data["total_market_value"]
        # 资金模型：simulated_capital = 可用现金；总资产 = 现金 + 持仓市值
        available_cash = round(user.simulated_capital, 2)
        total_asset = round(available_cash + market_value, 2)

        return {
            "total_asset": total_asset,
            "available_cash": available_cash,
            "market_value": market_value,
            "unrealized_pnl": positions_data["total_unrealized_pnl"],
            "position_ratio": round(market_value / total_asset * 100, 2) if total_asset else 0,
            "cash_ratio": round(available_cash / total_asset * 100, 2) if total_asset else 0,
            "position_count": positions_data["total"],
            "initial_capital": 1_000_000.0,
            "total_return_pct": round(
                (total_asset - 1_000_000.0) / 1_000_000.0 * 100, 2
            ),
            "total_return": round(total_asset - 1_000_000.0, 2),
        }

    async def cancel_order(
        self, user_id: int, order_id: int, db: Optional[AsyncSession] = None
    ) -> Optional[Dict[str, Any]]:
        """撤销订单（仅 pending 状态可撤销）"""
        if db is not None:
            return await self._cancel_with_session(db, user_id, order_id)

        from app.core.database import async_session_factory

        async with async_session_factory() as session:
            return await self._cancel_with_session(session, user_id, order_id)

    async def _cancel_with_session(
        self, session: AsyncSession, user_id: int, order_id: int
    ) -> Optional[Dict[str, Any]]:
        order = await session.get(TradeOrder, order_id)
        if not order or order.user_id != user_id:
            return None
        if order.status != OrderStatus.PENDING:
            raise ValueError(f"订单状态为 {order.status.value}，无法撤销")
        order.status = OrderStatus.CANCELLED
        await session.commit()
        await session.refresh(order)
        return self._order_to_dict(order)

    async def delete_order(
        self, user_id: int, order_id: int, db: Optional[AsyncSession] = None
    ) -> bool:
        """
        删除委托记录（彻底移除，不再出现在历史记录里）

        与「撤单」的区别：
            撤单 —— 只把 pending 改成 cancelled，记录仍在
            删除 —— 从表里删掉，用于清理历史噪音
        """
        if db is not None:
            return await self._delete_with_session(db, user_id, order_id)

        from app.core.database import async_session_factory

        async with async_session_factory() as session:
            return await self._delete_with_session(session, user_id, order_id)

    async def _delete_with_session(
        self, session: AsyncSession, user_id: int, order_id: int
    ) -> bool:
        order = await session.get(TradeOrder, order_id)
        if not order or order.user_id != user_id:
            return False
        await session.delete(order)
        await session.commit()
        return True

    async def clear_orders(
        self, user_id: int, db: Optional[AsyncSession] = None
    ) -> Dict[str, Any]:
        """清空历史委托记录（保留 pending 委托，避免误删未成交单）"""
        if db is not None:
            return await self._clear_with_session(db, user_id)

        from app.core.database import async_session_factory

        async with async_session_factory() as session:
            return await self._clear_with_session(session, user_id)

    async def _clear_with_session(
        self, session: AsyncSession, user_id: int
    ) -> Dict[str, Any]:
        result = await session.execute(
            select(TradeOrder).where(
                TradeOrder.user_id == user_id,
                TradeOrder.status != OrderStatus.PENDING,
            )
        )
        items = result.scalars().all()
        count = len(items)
        for o in items:
            await session.delete(o)
        await session.commit()
        return {"deleted": count}

    async def delete_position(
        self, user_id: int, position_id: int, db: Optional[AsyncSession] = None
    ) -> bool:
        """删除持仓记录（手动清仓后清理）"""
        if db is not None:
            return await self._delete_position_with_session(db, user_id, position_id)

        from app.core.database import async_session_factory

        async with async_session_factory() as session:
            return await self._delete_position_with_session(session, user_id, position_id)

    async def _delete_position_with_session(
        self, session: AsyncSession, user_id: int, position_id: int
    ) -> bool:
        position = await session.get(TradePosition, position_id)
        if not position or position.user_id != user_id:
            return False
        await session.delete(position)
        await session.commit()
        return True

    # ==================== 辅助方法 ====================
    @staticmethod
    def _normalize_code(raw: str) -> str:
        """代码归一化：支持 600519 / 600519.SH / sh600519 / 00700 / hk00700"""
        from app.services.search_service import normalize_code

        std, prefix = normalize_code(raw)
        if not std:
            return (raw or "").strip().upper()
        return std

    async def _get_position(
        self, session: AsyncSession, user_id: int, stock_code: str,
        account_type: str = "virtual",
    ) -> Optional[TradePosition]:
        """
        获取指定用户的股票持仓

        ★ v3.4：按账户类型过滤 —— 实仓与虚拟仓是**两条独立记录**，
           同一只票可以同时持有实仓和虚拟仓，互不干扰。
        """
        result = await session.execute(
            select(TradePosition).where(
                TradePosition.user_id == user_id,
                TradePosition.stock_code == stock_code,
                TradePosition.account_type == account_type,
            )
        )
        return result.scalar_one_or_none()

    async def _get_all_positions(
        self, session: AsyncSession, user_id: int,
        account_type: Optional[str] = None,
    ) -> List[TradePosition]:
        """
        获取用户全部非空持仓

        account_type=None → 返回全部（实仓 + 虚拟仓）
        account_type='real'/'virtual' → 只返回对应类型
        """
        stmt = select(TradePosition).where(
            TradePosition.user_id == user_id,
            TradePosition.quantity > 0,
        )
        if account_type:
            stmt = stmt.where(TradePosition.account_type == account_type)
        result = await session.execute(stmt)
        return list(result.scalars().all())

    def _order_to_dict(self, order: TradeOrder) -> Dict[str, Any]:
        """订单 ORM → dict"""
        return {
            "id": order.id,
            "user_id": order.user_id,
            "stock_code": order.stock_code,
            "direction": order.direction.value
            if isinstance(order.direction, OrderDirection)
            else order.direction,
            "quantity": order.quantity,
            "price": order.price,
            "order_type": getattr(order, "order_type", "limit"),
            "status": order.status.value
            if isinstance(order.status, OrderStatus)
            else order.status,
            "filled_quantity": order.filled_quantity,
            "filled_price": order.filled_price,
            "commission": order.commission,
            "strategy_name": order.strategy_name,
            "created_at": order.created_at,
            "updated_at": order.updated_at,
        }

    def _position_to_dict(self, position: TradePosition) -> Dict[str, Any]:
        """持仓 ORM → dict"""
        extra = position.extra_info or {}
        try:
            from app.services.fx_service import is_hk_code

            is_hk = is_hk_code(position.stock_code)
        except Exception:
            is_hk = False
        return {
            "id": position.id,
            "user_id": position.user_id,
            "stock_code": position.stock_code,
            "stock_name": extra.get("stock_name") or getattr(position, "stock_name", None),
            "quantity": position.quantity,
            "avg_cost": position.avg_cost,
            "current_price": position.current_price,
            "market_value": position.market_value,
            "unrealized_pnl": position.unrealized_pnl,
            # ★ v3.3：成本币种与锁定汇率（港股人民币成本录入要用）
            "cost_currency": position.cost_currency or "CNY",
            "cost_fx_rate": position.cost_fx_rate,
            "cost_price_native": position.cost_price_native,
            "is_hk": is_hk,
            # ★ v3.4：账户归属（real=实仓 / virtual=虚拟仓），前端 Tab 统计靠它
            "account_type": position.account_type or "virtual",
            "current_price_native": extra.get("current_price_native"),
            "native_currency": extra.get("native_currency"),
            "fx_rate_current": extra.get("fx_rate_current"),
            "entry_source": extra.get("entry_source", "trade"),
            "note": extra.get("note"),
            # ★★ v3.6.6 当日行情快照（前端持仓表用）
            "quote": extra.get("quote") or {},
            "today_pnl": extra.get("today_pnl"),
            "today_pnl_pct": extra.get("today_pnl_pct"),
            "updated_at": position.updated_at,
        }
