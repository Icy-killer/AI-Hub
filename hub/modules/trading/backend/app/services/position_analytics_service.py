"""
持仓分析服务（v3.6.6）

虎哥需求：
  1. 交易台里实仓 / 虚仓**界面信息一致** —— 仓位风险、行业判断、趋势逻辑
     要用**饼状图、柱状图**呈现，而不是只有文字
  2. 持仓表要能看到**当日涨跌、成交量额**等，同时保留累计盈亏
  3. 虚拟仓要能在持仓行上直接买卖，甚至支持条件单

本服务把「实仓 / 虚仓」抽象成**同一套分析结果**，前端共用一套渲染：
    · 仓位分布（饼图）  —— 每只股票占总资产比例
    · 行业分布（柱状图）  —— 行业集中度
    · 当日盈亏（柱状图）  —— 每只股票的当日贡献
    · 累计盈亏（柱状图）  —— 每只股票的累计盈亏
    · 趋势与技术面（列表）—— 技术分 / 等级 / 建议 / 支撑压力
    · 风险指标            —— 单股上限 / 行业上限 / 总仓位

关键：实仓虚仓走**同一个函数**，只是 account_type 不同 → 界面必然一致。
"""
from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional

from sqlalchemy import select

from app.core.database import async_session_factory
from app.models.trade_position import TradePosition


class PositionAnalyticsService:
    """持仓分析（实仓虚仓共用）"""

    CONCURRENCY = 6
    PER_STOCK_TIMEOUT = 12

    async def analyze(
        self, account_type: str = "real", user_id: int = 1
    ) -> Dict[str, Any]:
        """
        返回完整的持仓分析结果（图表数据 + 表格数据）

        与 account_type 无关的部分（渲染逻辑）完全一致，
        只有数据来源不同 → 界面天然统一。
        """
        async with async_session_factory() as session:
            result = await session.execute(
                select(TradePosition).where(
                    TradePosition.quantity > 0,
                    TradePosition.account_type == account_type,
                )
            )
            positions = list(result.scalars().all())

        if not positions:
            return {
                "account_type": account_type,
                "empty": True,
                "positions": [],
                "allocation": {"items": [], "cash_ratio": 100.0},
                "sectors": {"items": [], "top": None, "limit_ratio": 40.0, "over_limit": False},
                "today_pnl": {"items": [], "total": 0.0},
                "total_pnl": {"items": [], "total": 0.0},
                "risk": {},
                "advice": {},
            }

        # ---- 行业标签（v3.6.6）----
        #   持仓表本身没有 industry 字段 → 从自选股表借（同一支股票）
        #   ★ 借不到就现查 industry_service
        industry_map = await self._industry_map([p.stock_code for p in positions])

        # ---- 基础指标（不依赖网络）----
        rows: List[Dict[str, Any]] = []
        for p in positions:
            extra = p.extra_info or {}
            quote = extra.get("quote") or {}
            mv = p.market_value or 0
            cost_total = (p.avg_cost or 0) * (p.quantity or 0)
            rows.append({
                "id": p.id,
                "stock_code": p.stock_code,
                "stock_name": extra.get("stock_name") or p.stock_code,
                "industry": (extra.get("industry") or industry_map.get(p.stock_code) or ""),
                "quantity": p.quantity or 0,
                "avg_cost": round(p.avg_cost or 0, 4),
                "current_price": round(p.current_price or 0, 4),
                "market_value": round(mv, 2),
                "cost_total": round(cost_total, 2),
                "unrealized_pnl": round(p.unrealized_pnl or 0, 2),
                "unrealized_pnl_pct": round(
                    (p.unrealized_pnl or 0) / cost_total * 100, 2
                ) if cost_total else None,
                "today_pnl": extra.get("today_pnl"),
                "today_pnl_pct": extra.get("today_pnl_pct"),
                "quote": quote,
                "is_hk": bool(extra.get("current_price_native")),
            })

        total_mv = sum(r["market_value"] for r in rows)
        total_cost = sum(r["cost_total"] for r in rows)
        total_pnl = sum(r["unrealized_pnl"] for r in rows)
        today_total = sum(r["today_pnl"] or 0 for r in rows)

        # ---- 仓位分布（饼图）----
        allocation = {
            "items": [
                {
                    "stock_code": r["stock_code"],
                    "stock_name": r["stock_name"],
                    "value": r["market_value"],
                    "ratio": round(r["market_value"] / total_mv * 100, 2) if total_mv else 0,
                }
                for r in sorted(rows, key=lambda x: -x["market_value"])
            ],
            "total": round(total_mv, 2),
        }

        # ---- 行业分布（柱状图）----
        sector_map: Dict[str, Dict[str, Any]] = {}
        for r in rows:
            sec = r["industry"] or "未分类"
            node = sector_map.setdefault(sec, {
                "sector": sec, "market_value": 0.0, "stocks": [], "pnl": 0.0,
            })
            node["market_value"] += r["market_value"]
            node["pnl"] += r["unrealized_pnl"]
            node["stocks"].append(r["stock_code"])
        sectors = sorted(sector_map.values(), key=lambda x: -x["market_value"])
        for s in sectors:
            s["market_value"] = round(s["market_value"], 2)
            s["pnl"] = round(s["pnl"], 2)
            s["stock_count"] = len(s["stocks"])
            s["ratio"] = round(s["market_value"] / total_mv * 100, 2) if total_mv else 0
        top_sec = sectors[0] if sectors else None

        # ---- 当日盈亏 / 累计盈亏（柱状图）----
        today_items = [
            {
                "stock_code": r["stock_code"], "stock_name": r["stock_name"],
                "value": r["today_pnl"] or 0,
                "pct": r["today_pnl_pct"],
                "change_pct": (r["quote"] or {}).get("change_pct"),
            }
            for r in rows
        ]
        total_items = [
            {
                "stock_code": r["stock_code"], "stock_name": r["stock_name"],
                "value": r["unrealized_pnl"], "pct": r["unrealized_pnl_pct"],
                "market_value": r["market_value"],
            }
            for r in rows
        ]

        # ---- 技术面建议（复用 screener，含趋势/支撑压力）----
        advice = await self._advice(rows)

        # ---- 风险指标 ----
        max_single = max(rows, key=lambda x: x["market_value"]) if rows else None
        risk = {
            "total_exposure": round(total_mv, 2),
            "total_cost": round(total_cost, 2),
            "total_pnl": round(total_pnl, 2),
            "total_pnl_pct": round(total_pnl / total_cost * 100, 2) if total_cost else 0,
            "today_pnl": round(today_total, 2),
            "stock_count": len(rows),
            "sector_count": len(sectors),
            "max_single": {
                "stock_code": max_single["stock_code"],
                "stock_name": max_single["stock_name"],
                "ratio": round(max_single["market_value"] / total_mv * 100, 2) if total_mv else 0,
            } if max_single else None,
            "max_single_limit": 20.0,
            "sector_limit": 40.0,
            "top_sector": top_sec,
            "sector_over_limit": bool(top_sec and top_sec["ratio"] > 40.0),
            "single_over_limit": bool(
                max_single and total_mv and max_single["market_value"] / total_mv * 100 > 20.0
            ),
        }

        return {
            "account_type": account_type,
            "empty": False,
            "positions": rows,
            "allocation": allocation,
            "sectors": {
                "items": sectors,
                "top": top_sec,
                "limit_ratio": 40.0,
                "over_limit": risk["sector_over_limit"],
            },
            "today_pnl": {"items": today_items, "total": round(today_total, 2)},
            "total_pnl": {"items": total_items, "total": round(total_pnl, 2)},
            "risk": risk,
            "advice": advice,
        }

    async def _industry_map(self, codes: List[str]) -> Dict[str, str]:
        """
        取股票所属行业

        优先级：自选股表（用户打标的行业，最准）→ industry_service 现查
        """
        out: Dict[str, str] = {}
        if not codes:
            return out
        # ① 自选股表
        try:
            from app.models.watchlist import Watchlist

            async with async_session_factory() as session:
                result = await session.execute(
                    select(Watchlist).where(Watchlist.stock_code.in_(codes))
                )
                for w in result.scalars().all():
                    if w.industry:
                        out[w.stock_code] = w.industry
        except Exception:
            pass
        # ② 现查（补齐缺的）
        missing = [c for c in codes if c not in out]
        if missing:
            try:
                from app.services.industry_service import industry_service

                sem = asyncio.Semaphore(self.CONCURRENCY)

                async def one(code: str):
                    async with sem:
                        try:
                            return code, await industry_service.get_industry(code)
                        except Exception:
                            return code, None

                for code, ind in await asyncio.gather(*[one(c) for c in missing]):
                    if ind:
                        out[code] = ind
            except Exception:
                pass
        return out

    async def _advice(self, rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        """给每只持仓算技术面建议（趋势/支撑压力/操作）"""
        from app.services.chart_analysis_service import chart_analysis_service

        sem = asyncio.Semaphore(self.CONCURRENCY)
        out: Dict[str, Dict[str, Any]] = {}

        async def one(r: Dict[str, Any]):
            async with sem:
                try:
                    data = await asyncio.wait_for(
                        chart_analysis_service.analyze(r["stock_code"]),
                        timeout=self.PER_STOCK_TIMEOUT,
                    )
                except Exception:
                    return r["stock_code"], None
                v = (data or {}).get("tech_verdict") or {}
                kl = (data or {}).get("key_levels") or {}
                return r["stock_code"], {
                    "score": v.get("score"),
                    "grade": v.get("grade"),
                    "action": v.get("action"),
                    "position_pct": v.get("position_pct"),
                    "stop_loss": v.get("stop_loss"),
                    "best": (v.get("best") or {}).get("label"),
                    "worst": (v.get("worst") or {}).get("label"),
                    "support": (kl.get("support") or {}).get("price"),
                    "resistance": (kl.get("resistance") or {}).get("price"),
                }

        results = await asyncio.gather(*[one(r) for r in rows], return_exceptions=True)
        for res in results:
            if isinstance(res, tuple) and res[1]:
                out[res[0]] = res[1]
        return out


position_analytics_service = PositionAnalyticsService()
