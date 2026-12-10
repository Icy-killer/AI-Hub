"""
自选股服务模块

负责自选股的增删改查，以及批量行情聚合。
用户在"我的"页录入关注标的，系统维护行业分类、成本价、持仓数量，
并实时计算市值与浮动盈亏。
"""

import asyncio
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


def _decode_escaped(s):
    """★ ★ ★ 把 "\\uXXXX" 形式的**字面量**还原成真正的中文 ★ ★ ★

    ★ 历史遗留问题（2026-12-10）：★ 腾讯 smartbox 对退市/ST 股票返回的
      名字是**已经转义过的字面量**（"\\u9000\\u5e02\\u4e2d\\u660c"），
      以前被原样存进 stock_name ⇒ 用户在自选股里看到**代码型错误** ★ ★ ★
    ★ 这里做**读取时的兜底**（★ 写入侧也已在 search_service 修过 ★）
    """
    if not s or not isinstance(s, str) or "\\u" not in s:
        return s
    try:
        import json as _json
        return _json.loads(f'"{s}"')
    except Exception:
        return s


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
            # ★ ★ ★ 2026-12-10 修：★ 修掉历史遗留的**转义名字** ★ ★ ★
            #   腾讯 smartbox 对退市/ST 股返回的是字面量 "\u9000\u5e02..."，
            #   以前被原样存进 stock_name ⇒ 自选股里显示成代码型错误 ★ ★ ★
            #   ⇒ 这里在**读取时**顺手还原（★ 并顺手修库 ★）
            item.stock_name = _decode_escaped(item.stock_name)
            item.industry = _decode_escaped(item.industry)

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
        """        # 查重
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

    async def add_watchlist_batch(
        self,
        user_id: int,
        requests: List[WatchlistCreateRequest],
        db: AsyncSession,
        on_exist: str = "skip",
    ) -> Dict[str, Any]:
        """★ 2026-12-10 批量添加自选股（★ 龙虎榜勾选 → 一次录入）★

        虎哥需求：「自选股的股池录入对近期的龙虎榜进行建议，
        我可以选择甚至意见框选就录入」
        ⇒ 前端勾选若干只龙虎榜标的 → 一次 POST → 这里批量入库。

        设计要点：
            · **不逐条 await 行情**（那会非常慢）⇒ 名称/行业留空时**入库后再异步补**
            · 已存在的按 on_exist 处理：skip（默认）/ overwrite
            · 单条失败不中断整批，失败原因逐条返回
        """
        added: List[Dict[str, Any]] = []
        skipped: List[Dict[str, Any]] = []
        failed: List[Dict[str, Any]] = []

        if not requests:
            return {"ok": 0, "skipped": 0, "failed": 0,
                    "added": [], "skipped_items": [], "failed_items": []}

        # ★ 先把已存在的查出来（一次查询，不要 N 次）
        codes = [r.stock_code.upper() for r in requests]
        result = await db.execute(
            select(Watchlist).where(
                Watchlist.user_id == user_id,
                Watchlist.stock_code.in_(codes),
            )
        )
        existing = {w.stock_code: w for w in result.scalars().all()}

        pending: List[WatchlistCreateRequest] = []
        for req in requests:
            code = req.stock_code.upper()
            old = existing.get(code)
            if old is not None:
                if on_exist == "overwrite":
                    # ★ 覆盖：只改名称与行业（不动成本与数量）★★ ★ ★
                    changed = False
                    if req.stock_name and old.stock_name != req.stock_name:
                        old.stock_name = req.stock_name
                        changed = True
                    if req.industry and old.industry != req.industry:
                        old.industry = req.industry
                        changed = True
                    if changed:
                        added.append({"stock_code": code, "stock_name": old.stock_name,
                                      "updated": True})
                    else:
                        skipped.append({"stock_code": code, "reason": "已存在"})
                else:
                    skipped.append({"stock_code": code, "reason": "已存在"})
                continue
            pending.append(req)

        for req in pending:
            try:
                item = Watchlist(
                    user_id=user_id,
                    stock_code=req.stock_code.upper(),
                    stock_name=req.stock_name,
                    industry=req.industry,
                    cost_basis=req.cost_basis,
                    quantity=req.quantity,
                )
                db.add(item)
                await db.flush()
                added.append({
                    "stock_code": item.stock_code,
                    "stock_name": item.stock_name,
                    "updated": False,
                })
            except Exception as e:      # noqa: BLE001
                failed.append({"stock_code": req.stock_code, "reason": str(e)[:120]})

        await db.commit()

        # ★ ★ ★ 入库后再补名称与行业（★ 一次批量的行情/行业查询，不在写入路径里阻塞）★★ ★ ★
        need_name = [a["stock_code"] for a in added
                     if not a.get("stock_name") and not a.get("updated")]
        if need_name:
            try:
                market_service = await self._get_market_service()
                quotes = await market_service.get_batch_quotes(need_name)
                qmap = {q.get("stock_code"): q for q in (quotes or [])}
                for a in added:
                    if a.get("updated"):
                        continue
                    q = qmap.get(a["stock_code"])
                    if q and q.get("stock_name"):
                        a["stock_name"] = q["stock_name"]
            except Exception:      # noqa: BLE001
                pass

        # ★ ★ ★ 2026-12-10 修：★ 批量录入也要**自动打行业标签** ★ ★ ★
        #   原来只补名称 ⇒ 龙虎榜批量录入的票在股池里全是「未分类」★★ ★ ★
        #   ⇒ 用户看到的股池行业列全是空的（★ 而单条 add_watchlist 是有行业的 ★）
        #   ★ 与单条录入口径保持一致：★ 用户没填行业时自动识别 ★
        need_ind = [a["stock_code"] for a in added
                    if not a.get("updated") and not a.get("industry")]
        if need_ind:
            try:
                from app.services.industry_service import industry_service

                sem = asyncio.Semaphore(6)

                async def _one(code: str):
                    async with sem:
                        try:
                            return code, await industry_service.get_industry(code)
                        except Exception:
                            return code, None

                for code, ind in await asyncio.gather(*[_one(c) for c in need_ind]):
                    if not ind:
                        continue
                    for a in added:
                        if a.get("stock_code") == code:
                            a["industry"] = ind
                            break
            except Exception:      # noqa: BLE001
                pass

        # ★ 把补到的名称与行业**写回数据库**（★ 不然只是返回值里有，库里还是空 ★）
        if need_name or need_ind:
            try:
                for a in added:
                    if a.get("updated"):
                        continue
                    code = a.get("stock_code")
                    if not code:
                        continue
                    item = await db.execute(
                        select(Watchlist).where(
                            Watchlist.user_id == user_id,
                            Watchlist.stock_code == code,
                        )
                    )
                    w = item.scalar_one_or_none()
                    if not w:
                        continue
                    if a.get("stock_name") and not w.stock_name:
                        w.stock_name = a["stock_name"]
                    if a.get("industry") and not w.industry:
                        w.industry = a["industry"]
                await db.commit()
            except Exception:      # noqa: BLE001
                pass

        return {
            "ok": len(added),
            "skipped": len(skipped),
            "failed": len(failed),
            "added": added,
            "skipped_items": skipped,
            "failed_items": failed,
        }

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
