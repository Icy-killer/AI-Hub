"""
AI 交易建议服务（v3.6.8）

虎哥需求：
「看看能不能搞一个 AI 操作建议，每次打开 AI 都可以根据虚拟仓、自选股、新闻、行情等建议买卖，
  我可以一键同意或者拒绝，这样的话就可以很快虚拟操作起来」

设计要点：
  ① **多源融合**：虚拟仓持仓 + 自选股池 + 情报新闻 + 实时行情 + 技术面评分
  ② **建议可执行**：每条建议带 direction / quantity / price / reason / confidence
  ③ **一键同意/拒绝**：前端点「同意」→ 服务直接生成委托 → 虚拟仓成交
  ④ **不烧额度**：默认走**规则引擎**（技术分 + 舆情 + 仓位），
     只有用户主动点「AI 深度解读」才调 LLM（慢、贵）
  ⑤ **幂等**：同一条建议只能执行一次（靠 fingerprint 去重）

为什么要规则优先：
  「每次打开就能用」意味着必须秒回。LLM 一次推理要 30~180 秒，
  每次开页面都等 3 分钟是不可用的。所以：
    - 默认：规则引擎（< 2 秒），给结构化建议
    - 可选：LLM 深度解读（用户点击后异步跑），补充文字解读
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select

from app.core.database import async_session_factory
from app.models.intelligence_event import IntelligenceEvent
from app.models.trade_position import TradePosition
from app.models.watchlist import Watchlist
from app.services.trade_context_service import TradeContextService


# ==================== 常量 ====================

# 建议类型
ACTION_BUY = "buy"            # 建议买入（开仓 / 加仓）
ACTION_ADD = "add"            # 加仓
ACTION_HOLD = "hold"          # 持有 / 观望
ACTION_REDUCE = "reduce"      # 减仓
ACTION_SELL = "sell"          # 清仓

ACTION_LABEL = {
    ACTION_BUY: "买入",
    ACTION_ADD: "加仓",
    ACTION_HOLD: "持有",
    ACTION_REDUCE: "减仓",
    ACTION_SELL: "卖出",
}

# 单票最大仓位占比（与风控一致）
MAX_SINGLE_WEIGHT = 0.20
# 虚拟仓空仓时的**默认虚拟本金**（用于算建议数量，避免算出荒谬股数）
DEFAULT_VIRTUAL_CAPITAL = 200000.0
# 最多给几条建议（避免刷屏）
MAX_SUGGESTIONS = 8
# 建议有效期（秒）—— 过期后不能一键执行
SUGGESTION_TTL = 1800


class AITradeAdvisorService:
    """AI 交易建议：多源融合 → 结构化可执行建议"""

    def __init__(self) -> None:
        # ★★ 2026-12-06：★ 近期交易上下文（★ 让建议与「之前的交易」关联）
        self._ctx = TradeContextService()
        self.CONCURRENCY = 6
        # 建议缓存：fingerprint → suggestion
        self._suggestions: Dict[str, Dict[str, Any]] = {}
        # 已执行的 fingerprint（幂等）
        self._executed: Dict[str, Dict[str, Any]] = {}
        # position_advice 索引（stock_code → 建议，含支撑压力/止损）
        self._advice_map: Dict[str, Dict[str, Any]] = {}

    # ==================== 主入口 ====================

    async def advise(
        self,
        user_id: int,
        account_type: str = "virtual",
        max_items: int = MAX_SUGGESTIONS,
        include_watchlist: bool = True,
    ) -> Dict[str, Any]:
        """
        生成 AI 交易建议

        Args:
            user_id: 用户 ID
            account_type: real / virtual（建议只针对虚拟仓，实仓给参考）
            include_watchlist: 是否把自选股池里的机会也纳入

        Returns:
            {
              "suggestions": [...],
              "summary": {...},
              "generated_at": "...",
              "elapsed_ms": 1234
            }
        """
        t0 = time.time()

        # ① 并行取四路数据
        positions_task = self._get_positions(user_id, account_type)
        watchlist_task = self._get_watchlist(user_id) if include_watchlist else self._empty()
        news_task = self._get_recent_news(limit=40)
        score_task = self._get_screener_scores()
        advice_task = self._get_position_advice(account_type)

        # ★★ 2026-12-06：★ 近期交易上下文（★ 冷却窗口 + 关联标注）
        ctx_task = self._ctx.snapshot(user_id, account_type)

        positions, watchlist, news, scores, advice, ctx = await asyncio.gather(
            positions_task, watchlist_task, news_task, score_task, advice_task, ctx_task,
            return_exceptions=True,
        )
        if not isinstance(ctx, dict):
            ctx = {"actions": [], "cooldown": {}, "counts": {}, "total": 0}
        self._cooldown = {
            tuple(k.split("|", 1)): v
            for k, v in (ctx.get("cooldown") or {}).items()
            if "|" in k
        }
        # ★ gather(return_exceptions=True) 会把异常对象塞进来 → 必须按类型过滤
        positions = [x for x in (positions if isinstance(positions, list) else [])
                     if isinstance(x, dict) and x.get("stock_code")]
        watchlist = [x for x in (watchlist if isinstance(watchlist, list) else [])
                     if isinstance(x, dict) and x.get("stock_code")]
        news = news if isinstance(news, list) else []
        scores = scores if isinstance(scores, dict) else {}
        # 持仓建议索引（支撑压力/止损/目标区间）
        self._advice_map = {
            i.get("stock_code"): i for i in (advice or [])
            if isinstance(i, dict) and i.get("stock_code")
        }

        # ② 行情快照（所有相关标的）
        #   ★ positions / watchlist 都是 dict → 必须用 ["stock_code"] 取键，不能用属性
        codes = sorted(
            {p["stock_code"] for p in positions} | {w["stock_code"] for w in watchlist}
        )
        quotes = await self._get_quotes(codes)

        # ③ 补中文名（持仓 extra_info 里没有 → 从行情 quote 里取）
        #   ★ 模拟成交建的持仓以前不存 stock_name → 建议里只能显示编码
        for pos in positions:
            if pos.get("stock_name") == pos.get("stock_code"):
                q = quotes.get(pos.get("stock_code")) or {}
                if q.get("stock_name"):
                    pos["stock_name"] = q["stock_name"]

        # ④ 新闻情感 → 按标的聚合
        news_by_code = self._group_news(news)

        # ④ 逐只生成建议
        suggestions: List[Dict[str, Any]] = []

        # 4.1 持仓股：先判断是否该减/卖/持
        for pos in positions:
            sug = self._advise_position(pos, quotes.get(pos["stock_code"]), news_by_code, scores, positions)
            if sug:
                suggestions.append(sug)

        # 4.2 自选股里的机会：技术分高 + 有舆情催化 + 当前没持仓
        held = {p["stock_code"] for p in positions}
        if include_watchlist:
            for w in watchlist:
                if w["stock_code"] in held:
                    continue
                sug = self._advise_candidate(w, quotes.get(w["stock_code"]), news_by_code, scores, positions)
                if sug:
                    suggestions.append(sug)

        # ★★★ 2026-12-06：★ **冷却窗口过滤**（★ 根治「高频次无效买卖」）
        #   · 刚买过 → 不再建议买（★ 冷却 buy 30 分钟 / sell 15 分钟）
        #   · 但**不直接丢掉** → ★ 改成「持有观察」并说明原因
        #     （★ 用户要看到「为什么没给买建议」，★ 而不是建议凭空消失）
        cooled: List[Dict[str, Any]] = []
        kept: List[Dict[str, Any]] = []
        for sg in suggestions:
            sg = self._ctx.annotate(sg, self._cooldown)
            if sg.get("action_adjust"):
                cooled.append(sg)
            else:
                kept.append(sg)
        # ★ 被冷却的 → 降级成 hold（★ 保留在列表里，★ 标注原因）
        for sg in cooled:
            sg["action"] = ACTION_HOLD
            sg["action_label"] = ACTION_LABEL.get(ACTION_HOLD, "持有/观望")
            sg["action_original"] = sg["context"].get("last_action")
            sg["executable"] = False
            sg["quantity"] = 0
        suggestions = kept + cooled

        # ⑤ 排序：置信度优先 + 紧迫度加权
        suggestions.sort(key=lambda x: -(x.get("confidence", 0) * 100 + x.get("urgency", 0)))
        suggestions = suggestions[:max_items]

        # ⑥ 附加指纹（幂等键）
        for s in suggestions:
            s["fingerprint"] = self._fingerprint(s)
            s["expires_at"] = int(time.time()) + SUGGESTION_TTL
            self._suggestions[s["fingerprint"]] = s

        elapsed = int((time.time() - t0) * 1000)

        return {
            "suggestions": suggestions,
            "summary": self._summary(positions, suggestions, news, scores),
            "account_type": account_type,
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "elapsed_ms": elapsed,
            "data_sources": {
                "positions": len(positions),
                "watchlist": len(watchlist),
                "news": len(news),
                "quotes": len(quotes),
                "scores": len(scores.get("items") or []),
            },
            # ★★ 2026-12-06：★ 交易上下文（★ 让前端能展示「与之前交易的关联」）
            "trade_context": {
                "total": ctx.get("total", 0),
                "counts": ctx.get("counts", {}),
                "cooldown_buy_seconds": ctx.get("cooldown_buy_seconds"),
                "cooldown_sell_seconds": ctx.get("cooldown_sell_seconds"),
                "recent": [
                    {
                        "stock_code": a.get("stock_code"),
                        "action": a.get("action"),
                        "quantity": a.get("quantity"),
                        "price": a.get("price"),
                    }
                    for a in (ctx.get("actions") or [])[:8]
                ],
            },
        }

    # ==================== 数据采集 ====================

    async def _empty(self):
        return []

    async def _get_positions(self, user_id: int, account_type: str) -> List[Dict[str, Any]]:
        """持仓
        ★ 优先按 user_id 取；取不到就退回「该账户类型的全部持仓」
          （本地单用户应用里 user_id 可能因迁移变过）
        """
        async with async_session_factory() as session:
            result = await session.execute(
                select(TradePosition).where(
                    TradePosition.user_id == user_id,
                    TradePosition.quantity > 0,
                    TradePosition.account_type == account_type,
                )
            )
            positions = list(result.scalars().all())
            if not positions:
                result = await session.execute(
                    select(TradePosition).where(
                        TradePosition.quantity > 0,
                        TradePosition.account_type == account_type,
                    )
                )
                positions = list(result.scalars().all())

        out = []
        for p in positions:
            extra = p.extra_info or {}
            # ★ unrealized_pnl_pct **不是数据库字段**（算出来的）→ 用 getattr 取 + 现算兜底
            pnl_pct = getattr(p, "unrealized_pnl_pct", None)
            if pnl_pct is None and p.avg_cost:
                try:
                    pnl_pct = round((p.current_price - p.avg_cost) / p.avg_cost * 100, 2)
                except Exception:
                    pnl_pct = None
            out.append({
                "id": p.id,
                "stock_code": p.stock_code,
                # ★ v3.6.8 中文名兜底：extra_info 里没有就从行情 quote 里取
                #   （模拟成交建的持仓以前没存 stock_name → 建议里显示成编码）
                "stock_name": (extra.get("stock_name")
                               or (extra.get("quote") or {}).get("stock_name")
                               or p.stock_code),
                "quantity": p.quantity,
                "avg_cost": p.avg_cost,
                "current_price": p.current_price,
                "market_value": p.market_value,
                "unrealized_pnl": p.unrealized_pnl,
                "unrealized_pnl_pct": pnl_pct,
                "today_pnl": extra.get("today_pnl"),
                "today_pnl_pct": extra.get("today_pnl_pct"),
                "quote": extra.get("quote") or {},
            })
        return out

    async def _get_watchlist(self, user_id: int) -> List[Dict[str, Any]]:
        """自选股池
        ★ 不按 user_id 过滤：本地单用户应用里 user_id 可能因数据迁移变过
          （users 表里同时存在 4/'tiger' 和 16/'jiahu'）
          → 按 user_id 过滤会拿到空列表。建议引擎不该因这个拿不到数据。
        """
        async with async_session_factory() as session:
            result = await session.execute(select(Watchlist))
            items = list(result.scalars().all())
        return [
            {
                "id": w.id,
                "stock_code": w.stock_code,
                "stock_name": w.stock_name or w.stock_code,
                "industry": w.industry or "",
            }
            for w in items
        ]

    async def _get_recent_news(self, limit: int = 40) -> List[Dict[str, Any]]:
        """最近的高影响情报（按影响分排序）"""
        try:
            async with async_session_factory() as session:
                result = await session.execute(
                    select(IntelligenceEvent)
                    .order_by(IntelligenceEvent.id.desc())
                    .limit(limit * 2)
                )
                events = list(result.scalars().all())
        except Exception:
            return []

        out = []
        for e in events:
            content = e.content or {}
            related = content.get("related_stocks") or []
            out.append({
                "id": e.id,
                "title": e.title,
                "summary": (content.get("summary") or "")[:120],
                "sentiment": e.sentiment_score,
                "impact": e.impact_score,
                "related_stocks": related,
                "created_at": str(e.created_at or ""),
            })
        # 影响分高的排前面
        out.sort(key=lambda x: -(x.get("impact") or 0))
        return out[:limit]

    async def _get_screener_scores(self) -> Dict[str, Any]:
        """自选股技术评分（走缓存，秒回）"""
        try:
            from app.services.screener_service import screener_service
            return await screener_service.rank()
        except Exception:
            return {"items": []}

    async def _get_position_advice(self, account_type: str) -> List[Dict[str, Any]]:
        """持仓操作建议（技术分 + 支撑压力 + 止损 + 目标区间）"""
        try:
            from app.services.screener_service import screener_service
            return await screener_service.position_advice(account_type=account_type)
        except Exception:
            return []

    async def _get_quotes(self, codes: List[str]) -> Dict[str, Dict[str, Any]]:
        """批量取实时行情"""
        if not codes:
            return {}
        try:
            from app.services.market_service import MarketService
            ms = MarketService()
        except Exception:
            return {}

        sem = asyncio.Semaphore(self.CONCURRENCY)
        out: Dict[str, Dict[str, Any]] = {}

        async def one(code: str):
            async with sem:
                try:
                    q = await ms.get_quote(code)
                    return code, q
                except Exception:
                    return code, None

        for code, q in await asyncio.gather(*[one(c) for c in codes]):
            if q:
                out[code] = q
        return out

    # ==================== 规则引擎 ====================

    def _group_news(
        self, news: List[Dict[str, Any]]
    ) -> Dict[str, List[Dict[str, Any]]]:
        """新闻按关联标的聚合"""
        out: Dict[str, List[Dict[str, Any]]] = {}
        for n in news:
            for code in (n.get("related_stocks") or []):
                out.setdefault(code, []).append(n)
        return out

    def _score_map(self, scores: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        """自选股评分索引
        ★ rank() 的 items **没有** support/resistance/stop_loss 字段
          （那是 position_advice 才有的）→ 用 .get() 取，缺就是 None
        """
        items = scores.get("items") or []
        return {i.get("stock_code"): i for i in items if isinstance(i, dict) and i.get("stock_code")}

    def _advise_position(
        self,
        pos: Dict[str, Any],
        quote: Optional[Dict[str, Any]],
        news_by_code: Dict[str, List[Dict[str, Any]]],
        scores: Dict[str, Any],
        all_positions: List[Dict[str, Any]],
    ) -> Optional[Dict[str, Any]]:
        """给持仓股出建议：减仓 / 清仓 / 持有 / 加仓"""
        code = pos["stock_code"]
        name = pos["stock_name"]
        price = self._f((quote or {}).get("close") or (quote or {}).get("price")) \
            or self._f(pos.get("current_price"))
        if not price:
            return None

        # ★ 持仓建议优先用 position_advice（它有 support/resistance/stop_loss/target）
        #   rank() 的 items 只有 score/grade/action/stop_loss，没有支撑压力
        tech = dict(self._score_map(scores).get(code) or {})
        pa = self._advice_map.get(code) or {}
        if pa:
            for k, v in pa.items():
                if tech.get(k) is None and v is not None:
                    tech[k] = v
        # ★ 全部转 float（rank() 的 stop_loss 可能是字符串 → 直接比较会 TypeError）
        tech_score = self._f(tech.get("score"))
        grade = tech.get("grade") or ""
        action_text = tech.get("action") or ""
        support = self._f(tech.get("support"))
        resistance = self._f(tech.get("resistance"))
        stop_loss = self._f(tech.get("stop_loss"))
        target_low = self._f(tech.get("target_low"))
        target_high = self._f(tech.get("target_high"))

        chg = self._f((quote or {}).get("change_pct"))
        pnl_pct = self._f(pos.get("unrealized_pnl_pct"))
        news = news_by_code.get(code) or []
        news_sent = self._news_sentiment(news)

        # 当前仓位占比
        total_mv = sum((p.get("market_value") or 0) for p in all_positions) or 1
        weight = (pos.get("market_value") or 0) / total_mv

        reasons: List[str] = []
        urgency = 0
        action = ACTION_HOLD
        confidence = 0.5

        # ① 硬止损：跌破 2×ATR 止损位 或 大幅浮亏 → 减仓/清仓
        if stop_loss and price < stop_loss:
            action = ACTION_SELL if (pnl_pct or 0) < -8 else ACTION_REDUCE
            reasons.append(f"现价 {price:.2f} 已跌破止损位 {stop_loss:.2f}（技术面判定破位）")
            urgency = 95
            confidence = 0.82
        elif pnl_pct is not None and pnl_pct <= -12:
            action = ACTION_REDUCE
            reasons.append(f"浮亏 {pnl_pct:.1f}%，超过 -12% 纪律线")
            urgency = 80
            confidence = 0.75
        # ② 止盈：接近压力位 → 减仓落袋
        elif resistance and price >= resistance * 0.98:
            action = ACTION_REDUCE
            reasons.append(f"现价 {price:.2f} 已逼近压力位 {resistance:.2f}（60 日关键位），建议部分落袋")
            urgency = 70
            confidence = 0.72
        # ③ 仓位过重 → 强制降到上限
        elif weight > MAX_SINGLE_WEIGHT:
            action = ACTION_REDUCE
            reasons.append(f"单票占比 {weight:.1%} 超过 {MAX_SINGLE_WEIGHT:.0%} 上限，需降到上限内")
            urgency = 75
            confidence = 0.78
        # ④ 明确的技术面卖出信号
        elif action_text in ("减仓", "卖出", "逢反弹减仓"):
            action = ACTION_SELL if action_text == "卖出" else ACTION_REDUCE
            reasons.append(f"技术面给出「{action_text}」（技术分 {tech_score if tech_score is not None else '—'}）")
            urgency = 65
            confidence = 0.68
        # ⑤ 技术面强 + 有利好新闻 → 加仓
        elif tech_score is not None and tech_score >= 65 and news_sent > 0.1:
            action = ACTION_ADD
            reasons.append(f"技术分 {tech_score}（{grade}）+ 舆情偏正面（{news_sent:+.2f}）")
            urgency = 55
            confidence = 0.7
        # ⑥ 技术面强但没仓位 → 加仓
        elif tech_score is not None and tech_score >= 72 and weight < MAX_SINGLE_WEIGHT * 0.6:
            action = ACTION_ADD
            reasons.append(f"技术分 {tech_score}（{grade}），当前仓位仅 {weight:.1%}，仍有加仓空间")
            urgency = 50
            confidence = 0.66
        # ⑦ 大跌 + 负面新闻 → 风险提示
        elif chg is not None and chg <= -4:
            action = ACTION_REDUCE
            reasons.append(f"当日大跌 {chg:.2f}%，建议降低敞口")
            urgency = 60
            confidence = 0.62
        else:
            reasons.append(f"技术分 {tech_score if tech_score is not None else '—'}（{grade or '—'}），"
                           f"现价 {price:.2f}，浮盈亏 {pnl_pct if pnl_pct is not None else '—'}%，维持持有")
            urgency = 20
            confidence = 0.55

        # 追加信息型理由
        if news:
            reasons.append(f"相关情报 {len(news)} 条（情感 {news_sent:+.2f}）：{news[0].get('title', '')[:36]}")
        if chg is not None:
            reasons.append(f"当日涨跌 {chg:+.2f}%")
        if support and resistance:
            reasons.append(f"技术区间 {support:.2f} ~ {resistance:.2f}")

        # 建议数量
        qty = self._suggest_qty(action, pos, quote, total_mv, all_positions)

        return {
            "action": action,
            "action_label": ACTION_LABEL.get(action, action),
            "stock_code": code,
            "stock_name": name,
            "current_price": round(price, 3),
            "quantity": qty,
            "confidence": round(confidence, 2),
            "urgency": urgency,
            "reasons": reasons,
            "source": "position",
            "tech_score": tech_score,
            "grade": grade,
            "support": support,
            "resistance": resistance,
            "stop_loss": stop_loss,
            "target_low": target_low,
            "target_high": target_high,
            "weight": round(weight, 4),
            "change_pct": chg,
            "pnl_pct": pnl_pct,
            "news_count": len(news),
            "news_sentiment": round(news_sent, 3),
            "executable": action in (ACTION_BUY, ACTION_ADD, ACTION_REDUCE, ACTION_SELL) and qty > 0,
        }

    def _advise_candidate(
        self,
        w: Dict[str, Any],
        quote: Optional[Dict[str, Any]],
        news_by_code: Dict[str, List[Dict[str, Any]]],
        scores: Dict[str, Any],
        all_positions: List[Dict[str, Any]],
    ) -> Optional[Dict[str, Any]]:
        """给自选股里的机会出建议：买入 / 观望"""
        code = w["stock_code"]
        tech = self._score_map(scores).get(code)
        if not tech:
            return None
        tech_score = self._f(tech.get("score"))
        if tech_score is None or tech_score < 68:
            return None  # 技术分不够不给建议，避免刷屏

        price = self._f((quote or {}).get("close") or (quote or {}).get("price"))
        if not price:
            return None

        news = news_by_code.get(code) or []
        news_sent = self._news_sentiment(news)
        chg = self._f((quote or {}).get("change_pct"))

        total_mv = sum((p.get("market_value") or 0) for p in all_positions) or 1
        # 新标的当前没有持仓 → 仓位占比为 0
        weight = 0.0

        reasons = [f"自选股技术分 {tech_score}（{tech.get('grade') or ''}），{tech.get('action') or ''}"]
        if tech.get("action"):
            reasons.append(f"技术面建议：{tech['action']}")
        if news:
            reasons.append(f"催化情报 {len(news)} 条（情感 {news_sent:+.2f}）：{news[0].get('title', '')[:36]}")
        if chg is not None:
            reasons.append(f"当日涨跌 {chg:+.2f}%")
        sup = self._f(tech.get("support"))
        res = self._f(tech.get("resistance"))
        if sup and res:
            reasons.append(f"技术区间 {sup:.2f} ~ {res:.2f}")

        confidence = 0.5 + (tech_score - 68) / 100 + max(0.0, news_sent) * 0.3
        confidence = min(0.9, max(0.4, confidence))

        # 建议买入数量（按总资产的 5% 起，上限 10%）
        # ★ 虚仓还没有底仓时 total_mv 会很小 → 用一个**默认虚拟本金**兜底
        #   否则会算出「10000 股」这种荒谬数量
        base_mv = total_mv if total_mv > 10000 else DEFAULT_VIRTUAL_CAPITAL
        qty = int(max(100, (base_mv * 0.05) / price / 100) * 100)
        # 上限：不超过 base_mv 的 10%
        qty = min(qty, int((base_mv * 0.10) / price / 100) * 100 or 100)
        # 单笔不超过 1000 股（避免误操作）
        qty = min(qty, 1000)

        return {
            "action": ACTION_BUY,
            "action_label": ACTION_LABEL[ACTION_BUY],
            "stock_code": code,
            "stock_name": w.get("stock_name") or code,
            "industry": w.get("industry") or "",
            "current_price": round(price, 3),
            "quantity": qty,
            "confidence": round(confidence, 2),
            "urgency": 40 + int((tech_score - 68) * 1.2),
            "reasons": reasons,
            "source": "watchlist",
            "tech_score": tech_score,
            "grade": tech.get("grade") or "",
            "support": sup,
            "resistance": res,
            "stop_loss": self._f(tech.get("stop_loss")),
            "weight": round(weight, 4),
            "change_pct": chg,
            "pnl_pct": None,
            "news_count": len(news),
            "news_sentiment": round(news_sent, 3),
            "executable": True,
        }

    # ==================== 工具 ====================

    def _f(self, v) -> Optional[float]:
        """安全转 float
        ★ rank() 返回的 stop_loss 可能是**字符串**（`or ""` 兜底）
          → 直接比较会 TypeError: '<' not supported between 'float' and 'str'
        """
        if v is None or v == "":
            return None
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    def _news_sentiment(self, news: List[Dict[str, Any]]) -> float:
        """新闻情感加权均值"""
        if not news:
            return 0.0
        total_w = 0.0
        total_s = 0.0
        for n in news:
            w = max(0.1, float(n.get("impact") or 0.5))
            total_w += w
            total_s += w * float(n.get("sentiment") or 0.0)
        return round(total_s / total_w, 3) if total_w else 0.0

    def _suggest_qty(
        self,
        action: str,
        pos: Dict[str, Any],
        quote: Optional[Dict[str, Any]],
        total_mv: float,
        all_positions: List[Dict[str, Any]],
    ) -> int:
        """建议操作数量"""
        price = self._f((quote or {}).get("close") or (quote or {}).get("price")) \
            or self._f(pos.get("current_price"))
        if not price or price <= 0:
            return 0
        held = pos.get("quantity") or 0

        if action == ACTION_SELL:
            return held
        if action == ACTION_REDUCE:
            # 减一半
            return max(100, int(held * 0.5 / 100) * 100) if held >= 200 else held
        if action == ACTION_ADD:
            # 加仓不超过单票上限（total_mv 太小时用默认虚拟本金兜底）
            base_mv = total_mv if total_mv > 10000 else DEFAULT_VIRTUAL_CAPITAL
            cap_value = base_mv * MAX_SINGLE_WEIGHT
            cur_value = pos.get("market_value") or 0
            room = max(0.0, cap_value - cur_value)
            return max(0, int(room / price / 100) * 100)
        return 0

    def _fingerprint(self, s: Dict[str, Any]) -> str:
        """建议指纹（幂等键）"""
        raw = f"{s.get('action')}|{s.get('stock_code')}|{s.get('quantity')}|{s.get('current_price')}"
        return hashlib.md5(raw.encode("utf-8")).hexdigest()[:16]

    def _summary(
        self,
        positions: List[Dict[str, Any]],
        suggestions: List[Dict[str, Any]],
        news: List[Dict[str, Any]],
        scores: Dict[str, Any],
    ) -> Dict[str, Any]:
        """汇总"""
        buy = sum(1 for s in suggestions if s["action"] in (ACTION_BUY, ACTION_ADD))
        sell = sum(1 for s in suggestions if s["action"] in (ACTION_REDUCE, ACTION_SELL))
        hold = sum(1 for s in suggestions if s["action"] == ACTION_HOLD)
        total_mv = sum((p.get("market_value") or 0) for p in positions)
        total_pnl = sum((p.get("unrealized_pnl") or 0) for p in positions)
        today_pnl = sum((p.get("today_pnl") or 0) for p in positions or [])
        items = scores.get("items") or []
        strong = sum(1 for i in items if (i.get("score") or 0) >= 70)
        return {
            "total": len(suggestions),
            "buy": buy,
            "sell": sell,
            "hold": hold,
            "position_count": len(positions),
            "total_market_value": round(total_mv, 2),
            "total_pnl": round(total_pnl, 2),
            "today_pnl": round(today_pnl, 2),
            "news_count": len(news),
            "watchlist_count": len(items),
            "strong_count": strong,
            "market_note": self._market_note(items),
        }

    def _market_note(self, scores_items: List[Dict[str, Any]]) -> str:
        """大盘/池子状态一句话"""
        if not scores_items:
            return "暂无评分数据"
        avg = sum((i.get("score") or 0) for i in scores_items) / len(scores_items)
        strong = sum(1 for i in scores_items if (i.get("score") or 0) >= 70)
        weak = sum(1 for i in scores_items if (i.get("score") or 0) < 45)
        n = len(scores_items)
        if avg >= 60:
            tone = "整体偏强"
        elif avg >= 48:
            tone = "中性震荡"
        else:
            tone = "整体偏弱"
        return f"股池 {n} 只 · 均分 {avg:.1f} · 强 {strong} / 弱 {weak} → {tone}"

    # ==================== 执行（一键同意） ====================

    async def execute(
        self,
        user_id: int,
        fingerprint: str,
        account_type: str = "virtual",
    ) -> Dict[str, Any]:
        """
        同意一条建议 → 直接生成委托（虚拟仓成交）
        """
        sug = self._suggestions.get(fingerprint)
        if not sug:
            # 可能是刷新后重新生成的 → 从已执行记录里找
            rec = self._executed.get(fingerprint)
            if rec:
                return {"code": 0, "message": "该建议已执行过（幂等保护）", "data": rec}
            return {"code": 404, "message": "建议已过期，请刷新 AI 建议", "data": None}

        if fingerprint in self._executed:
            return {"code": 0, "message": "该建议已执行过（幂等保护）", "data": self._executed[fingerprint]}

        if sug.get("expires_at", 0) < time.time():
            return {"code": 400, "message": "建议已过期，请刷新", "data": None}

        action = sug["action"]
        if action == ACTION_HOLD:
            return {"code": 400, "message": "「持有」类建议无需执行", "data": None}
        if not sug.get("executable"):
            return {"code": 400, "message": "该建议不可执行（数量为 0）", "data": None}

        # 构造委托
        from app.models.trade_order import OrderDirection
        from app.schemas.trade import OrderCreate
        from app.services.trade_service import TradeService

        direction = OrderDirection.BUY if action in (ACTION_BUY, ACTION_ADD) else OrderDirection.SELL
        payload = OrderCreate(
            stock_code=sug["stock_code"],
            direction=direction,
            quantity=sug["quantity"],
            price=sug.get("current_price"),
            strategy_name=f"AI建议#{sug['action_label']}",
        )
        ts = TradeService()
        try:
            res = await ts.create_order(user_id=user_id, order_data=payload)
        except Exception as e:
            return {"code": 500, "message": f"下单失败：{e}", "data": None}

        order_id = None
        if isinstance(res, dict):
            order_id = res.get("id") or res.get("order_id") or (res.get("data") or {}).get("id")

        rec = {
            "order_id": order_id,
            "stock_code": sug["stock_code"],
            "stock_name": sug.get("stock_name"),
            "action": action,
            "action_label": sug.get("action_label"),
            "quantity": sug.get("quantity"),
            "price": sug.get("current_price"),
            "executed_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        self._executed[fingerprint] = rec
        sug["executed"] = True
        sug["order_id"] = order_id
        return {"code": 0, "message": f"已执行：{sug.get('action_label')} {sug.get('stock_name')} {sug.get('quantity')}股", "data": rec}

    async def reject(self, fingerprint: str) -> Dict[str, Any]:
        """拒绝一条建议（记下来，不重复提示）"""
        sug = self._suggestions.get(fingerprint)
        if sug:
            sug["rejected"] = True
        self._executed[fingerprint] = {
            "rejected": True,
            "executed_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        return {"code": 0, "message": "已忽略该建议", "data": None}

    def status(self) -> Dict[str, Any]:
        return {
            "suggestions": len(self._suggestions),
            "executed": len(self._executed),
        }


ai_trade_advisor = AITradeAdvisorService()
