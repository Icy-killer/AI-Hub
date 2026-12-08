"""
自选股服务模块

负责自选股的增删改查，以及批量行情聚合。
用户在"我的"页录入关注标的，系统维护行业分类、成本价、持仓数量，
并实时计算市值与浮动盈亏。
"""

from datetime import datetime
from typing import Optional, List, Dict, Any

from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.watchlist import Watchlist
from app.schemas.watchlist import (
    WatchlistCreateRequest,
    WatchlistUpdateRequest,
    WatchlistResponse,
)
from app.services.market_service import MarketService


class WatchlistService:
    """自选股管理服务"""

    def __init__(self):
        self._market_service: Optional[MarketService] = None

    async def _get_market_service(self) -> MarketService:
        """延迟导入避免循环依赖"""
        if self._market_service is None:
            self._market_service = MarketService()
        return self._market_service

    async def list_watchlist(
        self, user_id: int, db: AsyncSession, with_quote: bool = True
    ) -> List[WatchlistResponse]:
        """
        获取用户自选股列表

        Args:
            user_id: 用户ID
            db: 数据库会话
            with_quote: 是否附带实时行情与盈亏计算
        """
        result = await db.execute(
            select(Watchlist)
            .where(Watchlist.user_id == user_id)
            .order_by(Watchlist.created_at.desc())
        )
        items = result.scalars().all()

        responses = [WatchlistResponse.model_validate(i) for i in items]

        if with_quote and responses:
            await self._enrich_with_quotes(responses)
        return responses

    async def _enrich_with_quotes(self, items: List[WatchlistResponse]):
        """批量拉取行情并计算市值、浮动盈亏"""
        market_service = await self._get_market_service()
        codes = [i.stock_code for i in items]
        quotes = await market_service.get_batch_quotes(codes)
        quote_map = {q.get("stock_code", ""): q for q in quotes}

        for item in items:
            # 兼容代码格式差异（市场后缀大小写）
            quote = quote_map.get(item.stock_code) or quote_map.get(item.stock_code.upper())
            if not quote:
                continue
            item.current_price = quote.get("close")
            item.change_pct = quote.get("change_pct")
            if quote.get("stock_name") and not item.stock_name:
                item.stock_name = quote.get("stock_name")
            if item.current_price and item.quantity:
                item.market_value = round(item.current_price * item.quantity, 2)
                if item.cost_basis:
                    pnl = round((item.current_price - item.cost_basis) * item.quantity, 2)
                    item.unrealized_pnl = pnl
                    if item.cost_basis > 0:
                        item.unrealized_pnl_pct = round(
                            (item.current_price - item.cost_basis) / item.cost_basis * 100, 2
                        )

    async def add_watchlist(
        self, user_id: int, request: WatchlistCreateRequest, db: AsyncSession
    ) -> WatchlistResponse:
        """
        添加自选股

        Raises:
            ValueError: 该股票已在自选股中
        """
        # 查重
        existing = await db.execute(
            select(Watchlist).where(
                Watchlist.user_id == user_id,
                Watchlist.stock_code == request.stock_code,
            )
        )
        if existing.scalar_one_or_none():
            raise ValueError(f"{request.stock_code} 已在自选股列表中")

        # 自动补全股票名称
        stock_name = request.stock_name
        if not stock_name:
            market_service = await self._get_market_service()
            quote = await market_service.get_quote(request.stock_code)
            stock_name = (quote or {}).get("stock_name")

        # ★ 自动打行业标签（用户没填时才自动识别，不覆盖手工填的）
        industry = request.industry
        if not industry:
            try:
                from app.services.industry_service import industry_service
                industry = await industry_service.get_industry(request.stock_code)
            except Exception as e:
                print(f"[WatchlistService] 行业识别失败: {e}")
                industry = None

        item = Watchlist(
            user_id=user_id,
            stock_code=request.stock_code.upper(),
            stock_name=stock_name,
            industry=industry,
            cost_basis=request.cost_basis,
            quantity=request.quantity,
        )
        db.add(item)
        await db.commit()
        await db.refresh(item)

        result = WatchlistResponse.model_validate(item)
        if not result.stock_name:
            market_service = await self._get_market_service()
            quote = await market_service.get_quote(item.stock_code)
            if quote:
                result.stock_name = quote.get("stock_name")
        return result

    async def update_watchlist(
        self, item_id: int, user_id: int, request: WatchlistUpdateRequest, db: AsyncSession
    ) -> Optional[WatchlistResponse]:
        """更新自选股信息（行业/成本价/持仓数量）"""
        item = await db.execute(
            select(Watchlist).where(Watchlist.id == item_id, Watchlist.user_id == user_id)
        )
        obj = item.scalar_one_or_none()
        if not obj:
            return None

        if request.stock_name is not None:
            obj.stock_name = request.stock_name
        if request.industry is not None:
            obj.industry = request.industry
        if request.cost_basis is not None:
            obj.cost_basis = request.cost_basis
        if request.quantity is not None:
            obj.quantity = request.quantity

        await db.commit()
        await db.refresh(obj)
        return WatchlistResponse.model_validate(obj)

    async def remove_watchlist(self, item_id: int, user_id: int, db: AsyncSession) -> bool:
        """删除自选股"""
        result = await db.execute(
            delete(Watchlist).where(Watchlist.id == item_id, Watchlist.user_id == user_id)
        )
        await db.commit()
        return result.rowcount > 0

    async def get_industry_summary(
        self, user_id: int, db: AsyncSession
    ) -> List[Dict[str, Any]]:
        """
        自选股行业分布统计

        用于自选股页面的行业分布图表。
        """
        result = await db.execute(
            select(Watchlist).where(Watchlist.user_id == user_id)
        )
        items = result.scalars().all()

        buckets: Dict[str, Dict[str, Any]] = {}
        for i in items:
            key = i.industry or "未分类"
            if key not in buckets:
                buckets[key] = {"industry": key, "count": 0, "quantity": 0}
            buckets[key]["count"] += 1
            buckets[key]["quantity"] += i.quantity or 0

        return sorted(buckets.values(), key=lambda x: x["count"], reverse=True)
