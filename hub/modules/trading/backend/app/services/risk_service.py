"""
风控服务模块

负责账户监控、仓位限额检查和日内熔断逻辑。
核心功能：
1. 账户总览：总资产、可用资金、持仓市值、盈亏统计
2. 风控状态检查：是否熔断、仓位超限、单股仓位限制
3. 风控告警记录

设计思路：
- 单股仓位上限：默认不超过总资产的 20%（可通过配置调整）
- 总持仓上限：默认不超过总资产的 80%（保留至少20%现金缓冲）
- 日内熔断：当日亏损超过总资产的 10%，禁止新开仓
"""

from typing import Optional, Dict, Any, List

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session_factory
from app.models.trade_position import TradePosition
from app.models.trade_order import TradeOrder, OrderStatus
from app.models.user import User
from app.core.config import settings

# 单行业最大占比上限（占总资产）—— 超过说明「分散幻觉」：多只票但同一赛道
SECTOR_CONCENTRATION_LIMIT = 0.40


class RiskService:
    """风控服务 - 账户监控与熔断逻辑"""

    def __init__(self):
        self._market_service = None  # Lazy import

    async def _get_market_service(self):
        """延迟导入 MarketService（避免循环依赖）"""
        if self._market_service is None:
            from app.services.market_service import MarketService
            self._market_service = MarketService()
        return self._market_service

    async def get_account_overview(self, user_id: int, db=None) -> Dict[str, Any]:
        """
        获取账户总览信息

        Args:
            user_id: 用户ID

        Returns:
            包含总资产、可用资金、持仓市值等汇总数据
        """
        if db is not None:
            return await self._overview_with_session(db, user_id)

        async with async_session_factory() as session:
            return await self._overview_with_session(session, user_id)

    async def _overview_with_session(self, session, user_id: int) -> Dict[str, Any]:
        """使用给定会话计算账户总览"""
        if True:
            # 1. 查询用户信息
            user = await session.get(User, user_id)
            if not user:
                raise ValueError(f"用户 {user_id} 不存在")

            # 2. 获取所有持仓
            result = await session.execute(
                select(TradePosition).where(
                    TradePosition.user_id == user_id,
                    TradePosition.quantity > 0,
                )
            )
            positions = result.scalars().all()

            # 3. 计算汇总数据
            total_market_value = 0.0
            total_unrealized_pnl = 0.0
            position_count = len(positions)

            for pos in positions:
                # 更新当前市价（如果可用）
                if pos.current_price and pos.current_price > 0:
                    current_price = pos.current_price
                else:
                    # 从行情服务获取最新价格
                    market_service = await self._get_market_service()
                    quote = await market_service.get_quote(pos.stock_code)
                    if quote:
                        current_price = quote["close"]
                        pos.current_price = current_price
                        pos.market_value = pos.quantity * current_price
                        pos.unrealized_pnl = TradePosition.calc_unrealized_pnl(
                            pos.quantity, current_price, pos.avg_cost
                        )
                    else:
                        current_price = pos.current_price or pos.avg_cost

                market_val = pos.quantity * current_price if current_price > 0 else 0
                pnl = TradePosition.calc_unrealized_pnl(pos.quantity, current_price, pos.avg_cost)

                total_market_value += market_val
                total_unrealized_pnl += pnl

            # 4. 计算总资产和盈亏
            total_capital = user.simulated_capital + total_market_value
            total_pnl = total_unrealized_pnl - abs(total_unrealized_pnl) if total_unrealized_pnl < 0 else total_unrealized_pnl
            daily_pnl = await self._get_daily_pnl(user_id)

            # 5. 计算最大回撤（简化版）
            drawdown_ratio = self._calc_drawdown(total_capital, user.simulated_capital)

            return {
                "user_id": user_id,
                "total_capital": round(total_capital, 2),
                "simulated_capital": round(user.simulated_capital, 2),
                "market_value": round(total_market_value, 2),
                "total_pnl": round(total_pnl, 2),
                "daily_pnl": round(daily_pnl, 2) if daily_pnl else None,
                "position_count": position_count,
                "drawdown_ratio": round(drawdown_ratio, 2) if drawdown_ratio else None,
            }

    async def check_risk_status(
        self,
        user_id: int,
        db=None,
        stock_code: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        风控状态检查

        Args:
            user_id: 用户ID
            stock_code: 待买入股票代码（可选，用于单股仓位检查）

        Returns:
            包含熔断状态、仓位限额等检查结果
        """
        if db is not None:
            return await self._risk_status_with_session(db, user_id, stock_code)

        async with async_session_factory() as session:
            return await self._risk_status_with_session(session, user_id, stock_code)

    async def _risk_status_with_session(self, session, user_id: int, stock_code=None) -> Dict[str, Any]:
        """使用给定会话检查风控状态"""
        if True:
            user = await session.get(User, user_id)
            if not user:
                raise ValueError(f"用户 {user_id} 不存在")

            # 1. 获取持仓信息
            result = await session.execute(
                select(TradePosition).where(
                    TradePosition.user_id == user_id,
                    TradePosition.quantity > 0,
                )
            )
            positions = result.scalars().all()

            total_market_value = sum(p.market_value or p.quantity * p.avg_cost for p in positions)
            total_capital = user.simulated_capital + total_market_value

            # 2. 日内亏损检查（熔断）
            daily_pnl = await self._get_daily_pnl(user_id)
            daily_loss_ratio = (daily_pnl / total_capital * 100) if total_capital > 0 else 0
            is_halted_by_daily_loss = daily_loss_ratio <= -settings.MAX_DAILY_LOSS_RATIO * 100

            # 3. 总持仓敞口检查
            exposure_ratio = total_market_value / total_capital if total_capital > 0 else 0
            is_halted_by_exposure = exposure_ratio >= settings.MAX_TOTAL_EXPOSURE

            # 4. 综合熔断状态
            is_trading_halted = is_halted_by_daily_loss or is_halted_by_exposure
            halt_reason = None
            if is_halted_by_daily_loss:
                halt_reason = f"日内亏损 {daily_loss_ratio:.2f}%，超过阈值 {-settings.MAX_DAILY_LOSS_RATIO * 100:.0f}%"
            elif is_halted_by_exposure:
                halt_reason = f"总持仓敞口 {exposure_ratio:.1%}，超过上限 {settings.MAX_TOTAL_EXPOSURE:.0%}"

            # 5. 单股仓位检查（如果指定了股票）
            single_stock_limit_info = None
            if stock_code:
                for pos in positions:
                    if pos.stock_code == stock_code and pos.quantity > 0:
                        position_value = pos.market_value or (pos.quantity * pos.avg_cost)
                        ratio = position_value / total_capital if total_capital > 0 else 0
                        single_stock_limit_info = {
                            "stock_code": stock_code,
                            "position_value": round(position_value, 2),
                            "ratio": round(ratio, 4),
                            "limit_ratio": settings.DEFAULT_MAX_POSITION_RATIO,
                            "is_over_limit": ratio > settings.DEFAULT_MAX_POSITION_RATIO,
                        }
                        break

            # 5.5 实际单股最大占比（不指定股票时也给 —— 前端风控面板要用）
            #     ★ 之前只返回「上限 20%」，前端误当成实际值显示 → 假告警
            actual_max_single = None
            actual_max_code = None
            for pos in positions:
                if (pos.quantity or 0) <= 0:
                    continue
                pv = pos.market_value or (pos.quantity * pos.avg_cost) or 0
                r = pv / total_capital if total_capital > 0 else 0
                if actual_max_single is None or r > actual_max_single:
                    actual_max_single = r
                    actual_max_code = pos.stock_code
            actual_max_single_info = None
            if actual_max_single is not None:
                actual_max_single_info = {
                    "stock_code": actual_max_code,
                    "ratio": round(actual_max_single, 4),
                    "limit_ratio": settings.DEFAULT_MAX_POSITION_RATIO,
                    "is_over_limit": actual_max_single > settings.DEFAULT_MAX_POSITION_RATIO,
                }

            # 6. 行业集中度（v3.2 补齐 —— 之前是空 dict）
            #    把持仓按行业聚合，算出每个行业占总资产的比例
            #    单一行业占比过高 = 押注单一赛道，分散风险不足
            sector_concentration = await self._calc_sector_concentration(
                positions, total_capital
            )

            return {
                "is_trading_halted": is_trading_halted,
                "halt_reason": halt_reason,
                "position_limits": {
                    "single_stock_ratio": round(settings.DEFAULT_MAX_POSITION_RATIO, 4),
                    "total_exposure": round(exposure_ratio, 4),
                    "sector_concentration": sector_concentration,
                },
                "daily_loss": {
                    "daily_pnl": round(daily_pnl, 2) if daily_pnl else None,
                    "daily_loss_ratio": round(daily_loss_ratio, 2),
                    "halt_threshold": -settings.MAX_DAILY_LOSS_RATIO * 100,
                },
                "single_stock_limit": single_stock_limit_info,
                "actual_max_single": actual_max_single_info,
            }

    async def _calc_sector_concentration(
        self,
        positions: list,
        total_capital: float,
    ) -> Dict[str, Any]:
        """
        行业集中度（v3.2 补齐）

        把持仓按行业聚合，算出：
            · 每个行业的市值与占总资产比例
            · 占比最高的行业（集中度风险来源）
            · 是否超过单行业上限（默认 40%）

        ★ 为什么重要：
            10 只股票看起来分散，但如果 8 只都是同一个行业（白酒/银行/半导体），
            那本质上是一笔押注 —— 行业系统性下跌时会一起亏。
            单股 20% 上限挡不住这种「分散幻觉」。
        """
        if not positions:
            return {
                "by_sector": [],
                "top_sector": None,
                "top_ratio": 0.0,
                "limit_ratio": SECTOR_CONCENTRATION_LIMIT,
                "is_over_limit": False,
                "sector_count": 0,
            }

        # 行业标签：优先用持仓表里存的，取不到就用 industry_service 现查
        sector_of: Dict[str, str] = {}
        need_lookup = []
        for p in positions:
            ind = getattr(p, "industry", None)
            if ind:
                sector_of[p.stock_code] = ind
            else:
                need_lookup.append(p.stock_code)

        if need_lookup:
            try:
                from app.services.industry_service import industry_service

                for code in need_lookup:
                    try:
                        ind = await industry_service.get_industry(code)
                        if ind:
                            sector_of[code] = ind
                    except Exception:
                        continue
            except Exception:
                pass

        agg: Dict[str, Dict[str, Any]] = {}
        for p in positions:
            value = p.market_value or (p.quantity * p.avg_cost) or 0
            sector = sector_of.get(p.stock_code) or "未分类"
            node = agg.setdefault(sector, {"sector": sector, "market_value": 0.0, "stocks": []})
            node["market_value"] += value
            node["stocks"].append(p.stock_code)

        total_mv = sum(v["market_value"] for v in agg.values())
        for v in agg.values():
            v["market_value"] = round(v["market_value"], 2)
            v["ratio_of_assets"] = round(v["market_value"] / total_capital, 4) if total_capital > 0 else 0
            v["ratio_of_positions"] = round(v["market_value"] / total_mv, 4) if total_mv > 0 else 0
            v["stock_count"] = len(v["stocks"])

        sectors = sorted(agg.values(), key=lambda x: x["market_value"], reverse=True)
        top = sectors[0] if sectors else None
        top_ratio = top["ratio_of_assets"] if top else 0.0

        return {
            "by_sector": sectors,
            "top_sector": top["sector"] if top else None,
            "top_ratio": top_ratio,
            "limit_ratio": SECTOR_CONCENTRATION_LIMIT,
            "is_over_limit": top_ratio > SECTOR_CONCENTRATION_LIMIT,
            "sector_count": len(sectors),
        }

    async def _get_daily_pnl(self, user_id: int) -> Optional[float]:
        """计算当日盈亏（基于当日成交记录）"""
        from datetime import datetime, timedelta

        try:
            async with async_session_factory() as session:
                # 查询今日已成交订单
                today_start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
                result = await session.execute(
                    select(TradeOrder).where(
                        TradeOrder.user_id == user_id,
                        TradeOrder.status == OrderStatus.FILLED,
                        TradeOrder.created_at >= today_start,
                    )
                )
                orders = result.scalars().all()

                # 计算当日成交盈亏（简化版：买入为支出，卖出为收入）
                daily_buy_total = 0.0
                daily_sell_total = 0.0
                for order in orders:
                    if order.direction.value == "buy":
                        daily_buy_total += order.filled_price * order.filled_quantity if order.filled_price else 0
                    elif order.direction.value == "sell":
                        daily_sell_total += order.filled_price * order.filled_quantity if order.filled_price else 0

                return daily_sell_total - daily_buy_total
        except Exception as e:
            print(f"[RiskService] Failed to calculate daily PnL: {e}")
            return None

    def _calc_drawdown(self, current_value: float, peak_value: float) -> Optional[float]:
        """
        计算回撤比例

        Args:
            current_value: 当前价值
            peak_value: 历史最高价值

        Returns:
            回撤比例（0-1），或 None（无回撤时）
        """
        if peak_value <= 0 or current_value >= peak_value:
            return None
        return (peak_value - current_value) / peak_value

    async def get_alerts(
        self,
        user_id: int,
        db=None,
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        """获取风控告警记录（简化版：从订单和持仓推断）"""
        alerts = []

        try:
            if db is not None:
                return await self._alerts_with_session(db, user_id, limit)

            async with async_session_factory() as session:
                return await self._alerts_with_session(session, user_id, limit)
        except Exception as e:
            print(f"[RiskService] Failed to get alerts: {e}")
            return alerts[:limit]

    async def _alerts_with_session(self, session, user_id: int, limit: int) -> List[Dict[str, Any]]:
        """使用给定会话查询风控告警"""
        alerts = []
        try:
            # 查询用户信息
            user = await session.get(User, user_id)
            if not user:
                return alerts

            # 获取持仓
            result = await session.execute(
                select(TradePosition).where(
                    TradePosition.user_id == user_id,
                    TradePosition.quantity > 0,
                )
            )
            positions = result.scalars().all()

            total_market_value = sum(
                p.market_value or p.quantity * p.avg_cost for p in positions
            )
            total_capital = user.simulated_capital + total_market_value

            # 检查单股仓位超限
            for pos in positions:
                position_value = pos.market_value or (pos.quantity * pos.avg_cost)
                ratio = position_value / total_capital if total_capital > 0 else 0
                if ratio > settings.DEFAULT_MAX_POSITION_RATIO:
                    alerts.append({
                        "alert_type": "position",
                        "severity": "critical" if ratio > 0.3 else "warning",
                        "message": (
                            f"{pos.stock_code} 仓位占比 {ratio:.1%}，"
                            f"超过限制 {settings.DEFAULT_MAX_POSITION_RATIO:.0%}"
                        ),
                        "triggered_at": datetime.now(),
                    })

            # 检查日内亏损熔断
            daily_pnl = await self._get_daily_pnl(user_id)
            if daily_pnl and total_capital > 0:
                loss_ratio = abs(daily_pnl) / total_capital
                if loss_ratio >= settings.MAX_DAILY_LOSS_RATIO:
                    alerts.append({
                        "alert_type": "daily_loss",
                        "severity": "critical",
                        "message": f"日内亏损 {daily_pnl:.2f} 元（{loss_ratio:.1%}），触发熔断",
                        "triggered_at": datetime.now(),
                    })
        except Exception as e:
            print(f"[RiskService] Failed to get alerts: {e}")

        return alerts[:limit]
