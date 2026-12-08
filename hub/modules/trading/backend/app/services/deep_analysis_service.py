"""
深度分析服务模块

把 analysis_framework 的方法论落成可执行的量化打分，
并驱动大模型产出"多维、有图、有结论、有反面证据"的深度研判。

核心链路：
    行情/历史K线 → 量化指标计算 → 框架化评分（9维）
    → 组装结构化数据包 → LLM 双引擎深度推理
    → 输出决策 + 置信度 + 风险信号 + 反面证据 + 图表数据

评分原则：
    - 有数据才算分，无数据标记"数据不足"并给中性分
    - 每个维度输出"得分 + 依据 + 风险提示"三元组
    - 综合分按框架权重加权
"""

from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session_factory
from app.models.llm_decision import LLMDecision
from app.schemas.base import SourceType
from app.services.analysis_framework import (
    ANALYSIS_DIMENSIONS_V2,
    FINANCIAL_HEALTH_SIGNALS,
    MOAT_TYPES,
    PE_DECOMPOSITION,
    RISK_CATEGORIES,
    select_valuation_methods,
)
from app.services.llm_engine import TaskType, dispatcher


class DeepAnalysisService:
    """深度分析服务"""

    def __init__(self):
        self._market_service = None

    async def _get_market_service(self):
        if self._market_service is None:
            from app.services.market_service import MarketService
            self._market_service = MarketService()
        return self._market_service

        # ==================== 主流程 ====================
    async def analyze(
        self,
        stock_code: str,
        user_id: Optional[int] = None,
        force_engine: Optional[str] = None,
        use_cache: bool = True,
    ) -> Optional[Dict[str, Any]]:
        """
        完整深度分析流程

        Returns:
            {
                "stock_code", "quote", "indicators", "dimension_scores",
                "dimension_details", "charts", "risk_signals",
                "valuation_methods", "decision", "confidence",
                "reasoning", "opposite_evidence", "engine", "round_number"
            }
        """
        market_service = await self._get_market_service()

        # ★ v3.2 进度跟踪：开始打点（前端轮询 /analysis/progress/{code} 可见）
        from app.services.analysis_cache_service import progress_tracker

        progress_tracker.start(user_id, stock_code, force_engine or "auto")

        # 0. 行业分类（用于产业链传导推理）
        industry = None
        try:
            from app.services.industry_service import industry_service
            industry = await industry_service.get_industry(stock_code)
        except Exception:
            industry = None

        # 1. 拉取行情与历史K线
        quote = await market_service.get_quote(stock_code)
        history = await market_service.get_history_quotes(stock_code, limit=250)
        if not quote and not history:
            progress_tracker.finish(user_id, stock_code, ok=False, error="未取到行情数据")
            return None
        progress_tracker.advance(user_id, stock_code, "market",
                                 f"{len(history)} 根K线 · 现价 {quote.get('close') if quote else '—'}")

        # ★ v3.2 缓存命中检查（放在拿到行情之后 —— 需要数据指纹判断是否过期）
        if use_cache:
            try:
                from app.services.analysis_cache_service import (
                    analysis_cache,
                    data_fingerprint,
                )

                fp = data_fingerprint(history, quote)
                cache_key = analysis_cache.make_key(user_id, stock_code, force_engine or "auto", fp)
                hit = await analysis_cache.get(cache_key)
                if hit:
                    payload = dict(hit["payload"])
                    payload["cached"] = True
                    payload["cache_age_seconds"] = hit["age_seconds"]
                    payload["cache_ttl_seconds"] = analysis_cache.ttl
                    progress_tracker.finish(user_id, stock_code, ok=True, cached=True)
                    print(f"[DeepAnalysis] {stock_code} 命中缓存（{hit['age_seconds']}s 前），跳过 AI 推理")
                    return payload
            except Exception as e:
                print(f"[DeepAnalysis] 缓存读取失败（不影响研判）: {e}")

        # 2. 计算技术指标与派生指标
        indicators = self._compute_indicators(history, quote)
        progress_tracker.advance(user_id, stock_code, "indicators",
                                 f"{len(indicators)} 项指标")

        # 2.5 数据质量评估（复权状态 / 样本量 / 异常缺口）
        data_quality = self._assess_data_quality(history)

        # 2.6 财报三表（估值/基本面/财务健康/护城河 四维的数据源）
        #      A 股走新浪三表，港股走东方财富港股 F10（统一入口自动路由）
        fundamentals = None
        try:
            from app.services.fundamentals_service import get_fundamentals_any
            price = quote.get("close") if quote else None
            fundamentals = await get_fundamentals_any(
                stock_code, current_price=price, with_peers=True
            )
        except Exception as e:
            print(f"[DeepAnalysis] 财报接入失败: {e}")
        progress_tracker.advance(user_id, stock_code, "fundamentals",
                                 "已获取" if fundamentals else "未获取（降级）")

        # 3. 框架化评分（9维）
        dim_scores, dim_details = self._score_dimensions(
            indicators, history, quote, data_quality, fundamentals
        )
        progress_tracker.advance(user_id, stock_code, "dimensions",
                                 f"{len(dim_scores)} 维评分")

        # 4. 风险信号扫描
        risk_signals = self._scan_risk_signals(indicators)

        # 4.5 财报风险并入总风险清单
        if fundamentals:
            for sig in ((fundamentals.get("health") or {}).get("signals") or []):
                risk_signals.append({
                    "signal": f"{sig.get('signal')}（财报）",
                    "level": sig.get("level", "info"),
                    "basis": sig.get("basis", ""),
                    "category": sig.get("category", "财务"),
                    "source": "财报三表",
                })
            for note in ((fundamentals.get("quality") or {}).get("notes") or []):
                risk_signals.append({
                    "signal": note,
                    "level": "info",
                    "basis": "行业特性说明",
                    "category": "行业",
                    "source": "财报三表",
                })

        # 5. 估值方法推荐
        # 行业信息补进 fundamentals（供估值方法匹配使用）
        if fundamentals is not None and industry:
            fundamentals.setdefault("industry", industry)
        valuation_methods = self._recommend_valuation_methods(indicators, fundamentals, industry)
        progress_tracker.advance(user_id, stock_code, "risks",
                                 f"{len(risk_signals)} 个风险信号 · {len(valuation_methods)} 种估值方法")

        # 6. 图表数据
        charts = self._build_charts(history, indicators, dim_scores)
        if fundamentals:
            charts.update(fundamentals.get("charts") or {})

        # 7. 情报聚合
        intel = await self._gather_intelligence(stock_code)

        # 7.5 公司新闻 + 产业链传导（v2.6）
        # 这是"深度研判"区别于"分析室"的核心：不止看图，还要看新闻与产业联动
        news_ctx = await self._gather_news_context(
            stock_code, (quote or {}).get("stock_name"), industry
        )
        progress_tracker.advance(user_id, stock_code, "news",
                                 f"{(news_ctx or {}).get('total', 0)} 条新闻")

        # 8. LLM 深度推理
        progress_tracker.advance(user_id, stock_code, "llm", "等待 AI 推理…")
        llm_out = await self._llm_reasoning(
            stock_code=stock_code,
            quote=quote,
            indicators=indicators,
            dim_scores=dim_scores,
            dim_details=dim_details,
            risk_signals=risk_signals,
            valuation_methods=valuation_methods,
            intel=intel,
            data_quality=data_quality,
            fundamentals=fundamentals,
            force_engine=force_engine,
            news_ctx=news_ctx,
        )
        progress_tracker.advance(user_id, stock_code, "llm",
                                 f"引擎 {llm_out.get('engine') or '—'} · 置信度 "
                                 f"{round(float(llm_out.get('confidence', 0)) * 100, 1)}%")

        # 9. 置信度修正
        confidence, correction = await self._adjust_confidence(
            raw=llm_out.get("confidence", 0.5),
            history=history,
            indicators=indicators,
            dim_scores=dim_scores,
        )

        # 10. 落库
        round_no = await self._current_round(stock_code)
        record = LLMDecision(
            user_id=user_id,
            stock_code=stock_code,
            round_number=round_no + 1,
            dimension_scores=dim_scores,
            decision=llm_out.get("decision", "hold"),
            confidence=confidence,
            reasoning=llm_out.get("reasoning", {}),
            opposite_evidence=llm_out.get("opposite_evidence", ""),
            engine=llm_out.get("engine"),
        )
        async with async_session_factory() as session:
            session.add(record)
            await session.commit()
            await session.refresh(record)

        result = {
            "id": record.id,
            "stock_code": stock_code,
            "round_number": record.round_number,
            "quote": quote,
            "stock_name": (quote or {}).get("stock_name"),
            "current_price": (quote or {}).get("close"),
            "change_pct": (quote or {}).get("change_pct"),
            "indicators": indicators,
            "dimension_scores": dim_scores,
            "dimension_details": dim_details,
            "dimension_labels": {k: v["name"] for k, v in ANALYSIS_DIMENSIONS_V2.items()},
            "dimension_weights": {k: v["weight"] for k, v in ANALYSIS_DIMENSIONS_V2.items()},
            "weighted_score": self._weighted_score(dim_scores),
            "risk_signals": risk_signals,
            "data_quality": data_quality,
            "fundamentals": fundamentals,
            "valuation_methods": valuation_methods,
            "charts": charts,
            "intelligence": intel,
            "news": {
                "industry": news_ctx.get("industry"),
                "stock_news": news_ctx.get("stock_news", [])[:8],
                "daily_brief": news_ctx.get("daily_brief", ""),
                "chain": news_ctx.get("chain", {}),
                "total": news_ctx.get("total", 0),
            },
            "decision": record.decision,
            "confidence": confidence,
            "raw_confidence": round(float(llm_out.get("confidence", 0.5)), 4),
            "confidence_correction": correction,
            "reasoning": llm_out.get("reasoning", {}),
            "opposite_evidence": llm_out.get("opposite_evidence", ""),
            "engine": llm_out.get("engine"),
            "fallback": llm_out.get("fallback", False),
            "attempts": llm_out.get("attempts", []),
            "created_at": record.created_at,
            "cached": False,
        }

        # ★ v3.2：写入研判缓存（同一只票 + 同一份数据 → 30 分钟内秒回，不烧额度）
        try:
            from app.services.analysis_cache_service import (
                analysis_cache,
                data_fingerprint,
            )

            fp = data_fingerprint(history, quote)
            cache_key = analysis_cache.make_key(user_id, stock_code, force_engine or "auto", fp)
            await analysis_cache.set(cache_key, result, meta={
                "stock_code": stock_code,
                "engine": llm_out.get("engine"),
                "decision": record.decision,
            })
        except Exception as e:
            print(f"[DeepAnalysis] 缓存写入失败（不影响结果）: {e}")

        progress_tracker.finish(user_id, stock_code, ok=True)
        return result

    # ==================== 指标计算 ====================
    def _compute_indicators(
        self, history: List[Dict[str, Any]], quote: Optional[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """计算全套量化指标"""
        ind: Dict[str, Any] = {
            "data_points": len(history),
            "ma5": None, "ma10": None, "ma20": None, "ma60": None,
            "macd": None, "macd_signal": None, "macd_hist": None,
            "rsi14": None, "atr": None, "atr_pct": None,
            "boll_upper": None, "boll_mid": None, "boll_lower": None,
            "volatility_annual": None, "max_drawdown_60d": None,
            "return_5d": None, "return_20d": None, "return_60d": None,
            "beta_vs_market": None,
            "ma_alignment": "数据不足",
            "trend": "数据不足",
            "vol_state": "数据不足",
            "volume_state": "数据不足",
            "pe_ttm": None, "pb": None, "ps": None,
            "turnover_rate": None,
        }

        if not history:
            if quote:
                ind["current_price"] = quote.get("close")
                ind["change_pct"] = quote.get("change_pct")
            return ind

        closes = [h["close"] for h in history]
        highs = [h.get("high") or h["close"] for h in history]
        lows = [h.get("low") or h["close"] for h in history]
        vols = [h.get("volume") or 0 for h in history]

        # 均线
        for n, key in ((5, "ma5"), (10, "ma10"), (20, "ma20"), (60, "ma60")):
            if len(closes) >= n:
                ind[key] = round(sum(closes[-n:]) / n, 3)

        # MACD (12,26,9)
        if len(closes) >= 26:
            ema12 = self._ema(closes, 12)
            ema26 = self._ema(closes, 26)
            dif = [a - b for a, b in zip(ema12, ema26)]
            dea = self._ema(dif, 9)
            ind["macd"] = round(dif[-1], 4)
            ind["macd_signal"] = round(dea[-1], 4)
            ind["macd_hist"] = round((dif[-1] - dea[-1]) * 2, 4)

        # RSI(14)
        if len(closes) >= 15:
            ind["rsi14"] = round(self._rsi(closes, 14), 2)

        # ATR(14)
        if len(closes) >= 15:
            trs = []
            for i in range(1, len(closes)):
                tr = max(
                    highs[i] - lows[i],
                    abs(highs[i] - closes[i - 1]),
                    abs(lows[i] - closes[i - 1]),
                )
                trs.append(tr)
            atr = sum(trs[-14:]) / min(14, len(trs))
            ind["atr"] = round(atr, 3)
            ind["atr_pct"] = round(atr / closes[-1] * 100, 2) if closes[-1] else None

        # 布林带 (20, 2σ)
        if len(closes) >= 20:
            win = closes[-20:]
            mid = sum(win) / 20
            var = sum((c - mid) ** 2 for c in win) / 20
            sd = var ** 0.5
            ind["boll_mid"] = round(mid, 3)
            ind["boll_upper"] = round(mid + 2 * sd, 3)
            ind["boll_lower"] = round(mid - 2 * sd, 3)

        # 年化波动率
        if len(closes) >= 20:
            rets = [
                (closes[i] - closes[i - 1]) / closes[i - 1]
                for i in range(1, len(closes))
                if closes[i - 1] > 0
            ]
            if len(rets) > 1:
                mean = sum(rets) / len(rets)
                var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
                ind["volatility_annual"] = round(var ** 0.5 * (252 ** 0.5) * 100, 2)

        # 最大回撤（近60日）
        if len(closes) >= 20:
            win = closes[-60:]
            peak = win[0]
            mdd = 0.0
            for c in win:
                peak = max(peak, c)
                if peak > 0:
                    mdd = max(mdd, (peak - c) / peak * 100)
            ind["max_drawdown_60d"] = round(mdd, 2)

        # 区间收益
        for n, key in ((5, "return_5d"), (20, "return_20d"), (60, "return_60d")):
            if len(closes) > n and closes[-n - 1] > 0:
                ind[key] = round((closes[-1] - closes[-n - 1]) / closes[-n - 1] * 100, 2)

        # 均线排列
        if ind["ma5"] and ind["ma10"] and ind["ma20"]:
            if ind["ma5"] > ind["ma10"] > ind["ma20"]:
                ind["ma_alignment"] = "多头排列"
                ind["trend"] = "上升趋势"
            elif ind["ma5"] < ind["ma10"] < ind["ma20"]:
                ind["ma_alignment"] = "空头排列"
                ind["trend"] = "下降趋势"
            else:
                ind["ma_alignment"] = "均线纠缠"
                ind["trend"] = "震荡整理"

        # 波动状态
        if ind["atr_pct"] is not None:
            if ind["atr_pct"] < 2:
                ind["vol_state"] = "低波动"
            elif ind["atr_pct"] < 4:
                ind["vol_state"] = "中等波动"
            else:
                ind["vol_state"] = "高波动"

        # 量能状态
        if len(vols) >= 20 and sum(vols[-20:]) > 0:
            recent = sum(vols[-3:]) / 3
            base = sum(vols[-20:]) / 20
            ratio = recent / base if base else 1
            ind["volume_ratio"] = round(ratio, 2)
            if ratio > 1.5:
                ind["volume_state"] = "显著放量"
            elif ratio > 1.1:
                ind["volume_state"] = "温和放量"
            elif ratio < 0.8:
                ind["volume_state"] = "明显缩量"
            else:
                ind["volume_state"] = "量能平稳"

        if quote:
            ind["current_price"] = quote.get("close")
            ind["change_pct"] = quote.get("change_pct")
            ind["prev_close"] = quote.get("prev_close")
            ind["amount"] = quote.get("amount")
            if quote.get("close") and quote.get("prev_close"):
                ind["intraday_range"] = round(
                    (quote.get("high", 0) - quote.get("low", 0)) / quote["close"] * 100, 2
                )

        return ind

    @staticmethod
    def _ema(values: List[float], period: int) -> List[float]:
        """指数移动平均"""
        if len(values) < period:
            return [sum(values) / len(values)] * len(values)
        k = 2 / (period + 1)
        ema = [sum(values[:period]) / period]
        for v in values[period:]:
            ema.append(v * k + ema[-1] * (1 - k))
        return ema

    @staticmethod
    def _rsi(closes: List[float], period: int = 14) -> float:
        """相对强弱指标"""
        gains, losses = [], []
        for i in range(1, len(closes)):
            d = closes[i] - closes[i - 1]
            gains.append(max(d, 0))
            losses.append(max(-d, 0))
        if len(gains) < period:
            return 50.0
        ag = sum(gains[-period:]) / period
        al = sum(losses[-period:]) / period
        if al == 0:
            return 100.0
        rs = ag / al
        return 100 - (100 / (1 + rs))

    # ==================== 数据质量评估 ====================
    def _assess_data_quality(self, history: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        评估K线数据质量

        这是"结论要准"的关键：AI 必须知道自己的输入数据可不可信。
        重点检查：
            1. 复权状态（qfq 前复权 / none 未复权）
            2. 是否存在除权缺口（未复权数据在除权日会算出假信号）
            3. 样本量是否够支撑 MA60 / 年化波动率
        """
        if not history:
            return {
                "level": "insufficient", "label": "数据不足",
                "adjust": None, "sample_count": 0,
                "has_adjust_gap": False, "notes": ["无K线数据"],
                "penalty": 0.5,
            }

        adjust = history[0].get("adjust")
        source = history[0].get("source")
        sample = len(history)
        gaps = [x for x in history if x.get("adjust_warning")]

        notes: List[str] = []
        penalty = 1.0

        if adjust == "qfq":
            adj_label = "前复权（数据可信）"
            level = "good"
        elif adjust == "none":
            adj_label = "未复权（除权日指标可能失真）"
            notes.append("数据源未复权，若区间跨越除权日，技术指标不可信")
            level = "medium"
            penalty = 0.9
        else:
            adj_label = "未知"
            level = "medium"
            penalty = 0.92

        if gaps:
            notes.append(f"检测到 {len(gaps)} 处疑似除权缺口")
            level = "poor"
            penalty = 0.75

        if sample < 60:
            notes.append(f"样本仅 {sample} 根，MA60/60日回撤/年化波动率不可靠")
            level = "poor" if level != "poor" else level
            penalty = min(penalty, 0.75)
        elif sample < 120:
            notes.append(f"样本 {sample} 根，年化波动率按半年样本折算存在偏差")
            penalty = min(penalty, 0.9)

        if not notes:
            notes.append(f"{sample} 根前复权K线，数据质量良好")

        return {
            "level": level,
            "label": adj_label,
            "adjust": adjust,
            "source": source,
            "sample_count": sample,
            "has_adjust_gap": bool(gaps),
            "notes": notes,
            "penalty": penalty,
        }

    # ==================== 9维框架化评分 ====================
    def _score_dimensions(
        self,
        ind: Dict[str, Any],
        history: List[Dict[str, Any]],
        quote: Optional[Dict[str, Any]],
        data_quality: Optional[Dict[str, Any]] = None,
        fundamentals: Optional[Dict[str, Any]] = None,
    ):
        """
        按框架给 9 个维度打分

        Returns:
            (scores: {dim: 0-10}, details: {dim: {score, basis, risks, data_status}})
        """
        scores: Dict[str, float] = {}
        details: Dict[str, Dict[str, Any]] = {}

        def put(dim: str, score: float, basis: List[str], risks: List[str], status: str = "有数据"):
            scores[dim] = round(max(0.0, min(10.0, score)), 1)
            details[dim] = {
                "name": ANALYSIS_DIMENSIONS_V2[dim]["name"],
                "score": scores[dim],
                "weight": ANALYSIS_DIMENSIONS_V2[dim]["weight"],
                "basis": basis,
                "risks": risks,
                "data_status": status,
                "sub_items": ANALYSIS_DIMENSIONS_V2[dim]["sub_items"],
            }

        has_hist = len(history) >= 30
        status = "有数据" if has_hist else "数据不足"

        # ---------- 技术面 ----------
        if has_hist:
            s = 5.0
            basis, risks = [], []
            if ind["ma_alignment"] == "多头排列":
                s += 2.0; basis.append(f"均线多头排列（MA5={ind['ma5']} > MA10={ind['ma10']} > MA20={ind['ma20']}）")
            elif ind["ma_alignment"] == "空头排列":
                s -= 2.0; risks.append("均线空头排列，趋势向下")
            else:
                s += 0.0; basis.append("均线纠缠，方向未明")

            if ind.get("macd_hist") is not None:
                if ind["macd_hist"] > 0:
                    s += 0.8; basis.append(f"MACD 柱状 {ind['macd_hist']} > 0，动能偏多")
                else:
                    s -= 0.8; risks.append(f"MACD 柱状 {ind['macd_hist']} < 0，动能偏空")

            if ind.get("rsi14") is not None:
                r = ind["rsi14"]
                if 45 <= r <= 65:
                    s += 0.6; basis.append(f"RSI14 = {r}，处于健康区间")
                elif r > 75:
                    s -= 1.0; risks.append(f"RSI14 = {r}，超买区")
                elif r < 25:
                    s -= 0.3; risks.append(f"RSI14 = {r}，超卖但趋势可能继续下行")

            if ind.get("vol_state") == "高波动":
                s -= 0.5; risks.append(f"波动率偏高（ATR {ind.get('atr_pct')}%）")
            elif ind.get("vol_state") == "低波动":
                s += 0.4; basis.append("低波动环境")

            if ind.get("volume_state") == "显著放量":
                if (ind.get("return_5d") or 0) > 0:
                    s += 0.7; basis.append("放量上涨，资金进场")
                else:
                    s -= 0.7; risks.append("放量下跌，警惕出货")

            if ind.get("return_20d") is not None:
                basis.append(f"近20日收益 {ind['return_20d']}%")
            if ind.get("max_drawdown_60d") is not None:
                risks.append(f"近60日最大回撤 {ind['max_drawdown_60d']}%")

            # 数据质量惩罚：未复权/样本不足 → 技术面结论可信度打折
            dq = data_quality or {}
            penalty = dq.get("penalty", 1.0)
            if penalty < 1.0:
                s = s * penalty
                risks.extend(dq.get("notes", [])[:1])

            put("technical", s, basis, risks, status)
        else:
            put("technical", 5.0, ["历史K线不足，技术面暂按中性"], ["无法计算均线/MACD/RSI"], "数据不足")

        # ---------- 估值面（财报驱动） ----------
        s, basis, risks = 5.0, [], []
        fund = fundamentals or {}
        val = fund.get("valuation") or {}
        if val:
            pe = val.get("pe_ttm")
            pb = val.get("pb")
            ps = val.get("ps")
            peg = val.get("peg")

            if pe:
                if pe < 15:
                    s += 2.5; basis.append(f"PE(TTM) {pe} 处于低位，估值安全边际充足")
                elif pe < 30:
                    s += 1.5; basis.append(f"PE(TTM) {pe}，估值处于合理偏低区间")
                elif pe < 50:
                    basis.append(f"PE(TTM) {pe}，估值中性")
                elif pe < 80:
                    s -= 1.5; risks.append(f"PE(TTM) {pe} 偏高，安全边际有限")
                else:
                    s -= 2.5; risks.append(f"PE(TTM) {pe} 处于历史高位区")
            if pb:
                if pb < 1:
                    s += 1.5; basis.append(f"PB {pb}，破净状态（需确认资产质量）")
                elif pb < 3:
                    s += 0.6; basis.append(f"PB {pb}，估值不高")
                elif pb > 8:
                    s -= 1.2; risks.append(f"PB {pb} 偏高")
            if ps and ps < 2:
                s += 0.4; basis.append(f"PS {ps}，以营收计估值便宜")
            if peg:
                if peg < 0.8:
                    s += 1.5; basis.append(f"PEG {peg} < 1，成长与估值匹配度高")
                elif peg < 1.2:
                    s += 0.8; basis.append(f"PEG {peg}，成长与估值基本匹配")
                elif peg > 2:
                    s -= 1.5; risks.append(f"PEG {peg} > 2，估值明显透支成长")
            dy = val.get("dividend_yield")
            if dy and dy >= 4:
                s += 1.0; basis.append(f"股息率 {dy}%，现金回报可观")
            elif dy and dy >= 2:
                s += 0.5; basis.append(f"股息率 {dy}%")
            ev = val.get("ev_ebitda_approx")
            if ev and ev < 10:
                s += 0.8; basis.append(f"EV/EBITDA {ev}（近似），跨杠杆口径仍便宜")

            peer = fund.get("peer_benchmark") or {}
            if peer.get("roe_median") and (fund.get("profitability") or {}).get("roe"):
                my_roe = fund["profitability"]["roe"]
                diff = my_roe - peer["roe_median"]
                if diff > 3:
                    s += 0.8; basis.append(f"ROE {my_roe}% 高于同业中位数 {peer['roe_median']}%，质量溢价合理")
                elif diff < -3:
                    s -= 0.8; risks.append(f"ROE {my_roe}% 低于同业中位数 {peer['roe_median']}%")

            methods = val.get("applicable_methods") or []
            if methods:
                basis.append(f"适用估值方法：{'、'.join(methods)}（按公司特征匹配）")
        else:
            risks.append("未接入财报三表，PE/PB/PS 分位与安全边际无法量化")
        put("valuation", s, basis, risks, "有财报" if val else "待财报数据")

        # ---------- 基本面（杜邦拆解驱动） ----------
        s, basis, risks = 5.0, [], []
        prof = fund.get("profitability") or {}
        grow = fund.get("growth") or {}
        dup = fund.get("dupont") or {}
        if prof:
            ry, py = grow.get("revenue_yoy"), grow.get("profit_yoy")
            if ry is not None:
                if ry > 20:
                    s += 2.0; basis.append(f"营收 TTM 同比 +{ry}%，处于高速增长通道")
                elif ry > 10:
                    s += 1.2; basis.append(f"营收 TTM 同比 +{ry}%，稳健增长")
                elif ry > 0:
                    s += 0.5; basis.append(f"营收 TTM 同比 +{ry}%")
                elif ry > -10:
                    s -= 0.5; risks.append(f"营收 TTM 同比 {ry}%，增长放缓")
                else:
                    s -= 1.5; risks.append(f"营收 TTM 同比 {ry}%，收入端承压")
            if py is not None:
                if py > 20:
                    s += 1.5; basis.append(f"净利润 TTM 同比 +{py}%，利润端弹性好")
                elif py > 10:
                    s += 0.8; basis.append(f"净利润 TTM 同比 +{py}%")
                elif py < 0:
                    s -= 1.0; risks.append(f"净利润 TTM 同比 {py}%，利润下滑")

            roe = prof.get("roe")
            if roe is not None:
                if prof.get("roe_unreliable"):
                    # 小基数放大：不给高分，改为提示改看 ROIC / 现金流
                    s += 0.0
                    basis.append(f"ROE {roe}% 系小基数放大（权益乘数 {dup.get('equity_multiplier')}），不作为高资本回报采信")
                    risks.append("ROE 受极小净资产放大，真实盈利能力需看 ROIC 与经营现金流")
                elif roe >= 20:
                    s += 1.5; basis.append(f"ROE {roe}%，资本回报优秀")
                elif roe >= 12:
                    s += 0.8; basis.append(f"ROE {roe}%，资本回报良好")
                elif roe < 5:
                    s -= 1.2; risks.append(f"ROE {roe}%，资本回报偏弱")
            gm = prof.get("gross_margin")
            if gm is not None:
                if gm >= 40:
                    s += 0.8; basis.append(f"毛利率 {gm}%，具备定价权")
                elif gm >= 25:
                    s += 0.4; basis.append(f"毛利率 {gm}%")
            if dup.get("roe") is not None and dup.get("net_margin") is not None:
                basis.append(
                    f"杜邦拆解：ROE {dup['roe']}% = 净利率 {dup['net_margin']}% × "
                    f"总资产周转 {dup.get('asset_turnover')} × 权益乘数 {dup.get('equity_multiplier')}")
                if dup.get("asset_turnover") is not None and dup["asset_turnover"] < 0.3:
                    risks.append("总资产周转率偏低，资产效率是 ROE 的主要拖累")
            c2p = (fund.get("quality") or {}).get("cash_to_profit")
            if c2p is not None:
                if c2p >= 1.0:
                    s += 0.8; basis.append(f"净现比 {c2p}，利润全部转化为现金")
                elif c2p < 0.7:
                    s -= 1.0; risks.append(f"净现比 {c2p}，利润现金含量不足")
        else:
            if has_hist:
                basis.append("价格端表现可作业绩弱代理，但营收/净利增速未接入")
            risks.append("杜邦 ROE 拆解与现金流含金量待财报数据补齐")
        put("fundamental", s, basis, risks, "有财报" if prof else "部分数据")

        # ---------- 财务健康（财报三表 13 项信号） ----------
        health = fund.get("health") or {}
        if health:
            s = max(0.0, min(10.0, health.get("score", 5) / 10.0))
            basis = [f"财务健康度 {health.get('score')}/100（{health.get('level')}），"
                     f"扫描 {health.get('signal_count', 0)} 项信号（严重 {health.get('critical_count', 0)} 项）"]
            risks = []
            for sig in (health.get("signals") or [])[:4]:
                risks.append(f"[{sig.get('level')}] {sig.get('signal')}：{sig.get('basis')}")
            for note in ((fund.get("quality") or {}).get("notes") or []):
                basis.append(f"ⓘ {note}")
        else:
            s, basis, risks = 5.0, [], []
            basis.append(f"已配置 {len(FINANCIAL_HEALTH_SIGNALS)} 项财务健康危险信号扫描规则")
            risks.append("应收账款/经营现金流/关联交易需财报数据才能判定")
        put("quality", s, basis, risks, "有财报" if health else "待财报数据")

        # ---------- 护城河（晨星框架 + 同业对标） ----------
        moat = fund.get("moat") or {}
        if moat and moat.get("score") is not None:
            s = max(0.0, min(10.0, moat["score"] / 10.0))
            basis = [f"护城河评分 {moat['score']}/100 —— {moat.get('level')}（{moat.get('type')}）"]
            for e in (moat.get("evidence") or [])[:4]:
                basis.append(f"• {e}")
            risks = []
            if moat["score"] < 60:
                risks.append("护城河评分偏低，长期超额收益难以持续")
        else:
            s, basis, risks = 5.0, [], []
            basis.append(f"护城河五类框架：{'、'.join(MOAT_TYPES.keys())}")
            risks.append("毛利率对标与份额变化需同业数据")
        put("moat", s, basis, risks, "有财报" if moat.get("score") is not None else "待同业数据")

        # ---------- 资金面 ----------
        s, basis, risks = 5.0, [], []
        if quote:
            amt = quote.get("amount")
            if amt:
                basis.append(f"成交额 {(amt/1e8):.2f} 亿元")
            if (quote.get("change_pct") or 0) > 0 and amt:
                s += 1.0; basis.append("价涨量增，资金流入特征")
            elif (quote.get("change_pct") or 0) < 0 and amt:
                s -= 1.0; risks.append("价跌量增，资金流出特征")
        basis.append("北向/主力净流入需接入资金流接口")
        put("fund_flow", s, basis, risks, "部分数据")

        # ---------- 情绪面 ----------
        put("sentiment", 5.0, ["新闻舆情与研报评级待情报采集器接入"], ["情绪数据缺失"], "待接入")

        # ---------- 政策面 ----------
        put("policy", 5.0, ["政策资讯待采集"], ["政策催化与监管风险未评估"], "待接入")

        # ---------- 大盘环境 ----------
        s, basis, risks = 5.0, [], []
        if ind.get("return_20d") is not None:
            basis.append(f"个股20日 {ind['return_20d']}%")
        risks.append("指数趋势与市场宽度需结合大盘数据判断")
        put("market", s, basis, risks, "待大盘数据")

        return scores, details

    def _weighted_score(self, scores: Dict[str, float]) -> float:
        """按框架权重计算综合分"""
        total = 0.0
        for dim, cfg in ANALYSIS_DIMENSIONS_V2.items():
            total += scores.get(dim, 5.0) * cfg["weight"]
        return round(total, 2)

    # ==================== 风险信号扫描 ====================
    def _scan_risk_signals(self, ind: Dict[str, Any]) -> List[Dict[str, Any]]:
        """基于现有指标扫描可判定的风险信号"""
        signals: List[Dict[str, Any]] = []

        if ind.get("atr_pct") and ind["atr_pct"] > 6:
            signals.append({
                "category": "市场风险",
                "level": "warning",
                "signal": f"日均振幅 {ind['atr_pct']}%，波动显著偏高",
                "basis": "ATR(14) 占价格比重",
                "source": "技术指标",
            })

        if ind.get("rsi14") and ind["rsi14"] > 75:
            signals.append({
                "category": "市场风险",
                "level": "warning",
                "signal": f"RSI14 = {ind['rsi14']}，短线超买",
                "basis": "相对强弱指标",
                "source": "技术指标",
            })

        if ind.get("max_drawdown_60d") and ind["max_drawdown_60d"] > 30:
            signals.append({
                "category": "市场风险",
                "level": "critical",
                "signal": f"近60日最大回撤 {ind['max_drawdown_60d']}%，趋势受损",
                "basis": "区间峰值回撤",
                "source": "技术指标",
            })

        if ind.get("ma_alignment") == "空头排列":
            signals.append({
                "category": "市场风险",
                "level": "warning",
                "signal": "均线空头排列，趋势向下",
                "basis": "MA5 < MA10 < MA20",
                "source": "技术指标",
            })

        if ind.get("volume_state") == "显著放量" and (ind.get("return_5d") or 0) < 0:
            signals.append({
                "category": "公司风险",
                "level": "warning",
                "signal": "放量下跌，警惕资金出逃",
                "basis": f"近5日 {ind.get('return_5d')}%，量比 {ind.get('volume_ratio')}",
                "source": "量价关系",
            })

        # 框架内置但数据不足的信号，显式列出
        for key, cfg in list(FINANCIAL_HEALTH_SIGNALS.items())[:5]:
            signals.append({
                "category": "公司风险",
                "level": "pending",
                "signal": f"[待查] {cfg['name']}",
                "basis": f"判定阈值：{cfg['threshold']}",
                "source": cfg["source"],
            })

        return signals

    def _recommend_valuation_methods(
        self,
        ind: Dict[str, Any],
        fundamentals: Optional[Dict[str, Any]] = None,
        industry: Optional[str] = None,
    ) -> List[Dict[str, str]]:
        """
        按公司特征推荐适用估值方法

        特征来源：技术指标（周期性 / 成长性）+ 财报三表（分红 / 资产结构 / 行业属性）
        港股走东方财富 F10，A 股走新浪三表，字段口径一致
        """
        chars = {
            "profit_positive": True,
            "cyclical": "stable",
            "asset_heavy": False,
            "has_dividend": False,
            "is_financial": False,
            "is_natural_resource": False,
            "is_monopoly": False,
        }
        if ind.get("volatility_annual") and ind["volatility_annual"] > 45:
            chars["cyclical"] = "cyclical"
        if (ind.get("return_20d") or 0) > 15:
            chars["cyclical"] = "growth"

        # ---- 财报特征补充（A 股 / 港股通用） ----
        fund = fundamentals or {}
        val = fund.get("valuation") or {}
        prof = fund.get("profitability") or {}
        qual = fund.get("quality") or {}
        growth = fund.get("growth") or {}

        # 分红能力 → DDM 适用
        dy = val.get("dividend_yield")
        payout = val.get("dividend_payout")
        if (dy is not None and dy >= 1.5) or (payout is not None and payout >= 20):
            chars["has_dividend"] = True

        # 盈利是否为正
        if (prof.get("roe") is not None and prof.get("roe") < 0) or \
           (growth.get("profit_yoy") is not None and growth.get("net_profit_ttm") is not None
                and growth.get("net_profit_ttm") < 0):
            chars["profit_positive"] = False

        # 资产密集度：低周转且低资本回报才是重资产
        # （高现金/大额投资的成长股周转率也低，不能据此判为重资产）
        at = (fund.get("dupont") or {}).get("asset_turnover")
        roic = prof.get("roic")
        if at is not None and at < 0.5 and (roic is None or roic < 10):
            chars["asset_heavy"] = True

        # 成长性（净利润增速高 → PEG）
        pyoy = growth.get("profit_yoy")
        if pyoy is not None and pyoy >= 25 and chars["cyclical"] != "cyclical":
            chars["cyclical"] = "growth"

        # 行业属性
        industry = industry or fund.get("industry") or ""
        if any(k in industry for k in ("银行", "保险", "证券", "多元金融")):
            chars["is_financial"] = True
        if any(k in industry for k in ("煤炭", "石油石化", "有色金属", "矿业", "能源")):
            chars["is_natural_resource"] = True
        # 垄断/公用事业特征：高毛利 + 低资本周转 + 高负债
        if (prof.get("gross_margin") or 0) >= 55 and (qual.get("debt_ratio") or 0) >= 45:
            chars["is_monopoly"] = True

        return select_valuation_methods(chars)

    # ==================== 图表数据 ====================
    def _build_charts(
        self,
        history: List[Dict[str, Any]],
        ind: Dict[str, Any],
        dim_scores: Dict[str, float],
        key_levels: Dict[str, Any] = None,
    ) -> Dict[str, Any]:
        """构建前端图表所需的全部数据"""
        charts: Dict[str, Any] = {}

        # K线 + 均线 + 布林带
        kline = []
        for h in history[-120:]:
            kline.append([
                str(h.get("timestamp", ""))[:10],
                h.get("open", 0), h.get("close", 0),
                h.get("low", 0), h.get("high", 0),
                h.get("volume", 0),
            ])
        charts["kline"] = {
            "type": "candlestick",
            "data": kline,
            "ma": {
                "ma5": self._rolling_ma([h["close"] for h in history[-120:]], 5),
                "ma10": self._rolling_ma([h["close"] for h in history[-120:]], 10),
                "ma20": self._rolling_ma([h["close"] for h in history[-120:]], 20),
            },
            "boll": {
                "upper": self._rolling_ma([h["close"] for h in history[-120:]], 20, 2),
                "mid": self._rolling_ma([h["close"] for h in history[-120:]], 20),
                "lower": self._rolling_ma([h["close"] for h in history[-120:]], 20, -2),
            },
        }

        # 雷达（9维）
        charts["radar"] = {
            "type": "radar",
            "dimensions": [
                {"name": ANALYSIS_DIMENSIONS_V2[d]["name"], "value": v,
                 "weight": ANALYSIS_DIMENSIONS_V2[d]["weight"]}
                for d, v in dim_scores.items()
            ],
        }

        # 收益曲线（累计）
        cum = []
        base = history[0]["close"] if history else 0
        for h in history[-120:]:
            cum.append(round((h["close"] - base) / base * 100, 2) if base else 0)
        charts["cumulative_return"] = {
            "type": "line",
            "dates": [str(h.get("timestamp", ""))[:10] for h in history[-120:]],
            "values": cum,
        }

        # ★ v3.4 价格位置图（替换难懂的「累计收益曲线」）
        #   原来那条线只是「相对区间首日涨了多少%」，没有坐标含义，
        #   用户看不出是涨是跌、是贵还是便宜。
        #   现在直接画**股价本身** + 均线 + 支撑压力带 + 成本参考线，
        #   一眼能看出：现在在什么价位、支撑在哪、压力在哪、我的成本贵不贵。
        _tail = history[-120:]
        _closes = [h.get("close") or 0 for h in _tail]
        _vols = [h.get("volume") or 0 for h in _tail]
        charts["price_position"] = {
            "type": "price_position",
            "dates": [str(h.get("timestamp", ""))[:10] for h in _tail],
            "close": _closes,
            "ma20": self._rolling_ma(_closes, 20),
            "ma60": self._rolling_ma(_closes, 60),
            "volume": _vols,
            "current": _closes[-1] if _closes else 0,
            "high": max(_closes) if _closes else 0,
            "low": min(_closes) if _closes else 0,
            "support": (key_levels or {}).get("support", {}).get("price")
            if isinstance(key_levels, dict) else None,
            "resistance": (key_levels or {}).get("resistance", {}).get("price")
            if isinstance(key_levels, dict) else None,
        }

        # 成交量
        charts["volume"] = {
            "type": "bar",
            "dates": [str(h.get("timestamp", ""))[:10] for h in history[-60:]],
            "values": [h.get("volume", 0) for h in history[-60:]],
            "ma5": self._rolling_ma([h.get("volume", 0) for h in history[-60:]], 5),
        }

        # 估值分位（若有 PE 历史）
        charts["valuation_band"] = {
            "type": "band",
            "current_pe": ind.get("pe_ttm"),
            "percentile": ind.get("pe_percentile"),
            "bands": {"pe": [10, 15, 20, 25, 30, 35], "pb": [1, 2, 3, 4, 5, 6]},
            "note": "需接入历史 PE 分位序列后填充实际点位",
        }

        # 风险雷达
        charts["risk_matrix"] = {
            "type": "matrix",
            "categories": list(RISK_CATEGORIES.keys()),
            "items": [
                {"category": k, "signals": v}
                for k, v in RISK_CATEGORIES.items()
            ],
        }

        # P/E 三段拆解
        charts["pe_decomposition"] = {
            "type": "pe_stack",
            "formula": PE_DECOMPOSITION["formula"],
            "components": list(PE_DECOMPOSITION["components"].keys()),
            "unseen_factors": [f["name"] for f in PE_DECOMPOSITION["unseen_factors"]],
        }

        return charts

    @staticmethod
    def _rolling_ma(values: List[float], period: int, mult: float = 1.0) -> List[float]:
        """滚动均值（可乘以标准差倍数得到布林带）"""
        out = []
        for i in range(len(values)):
            if i < period - 1:
                out.append(None)
                continue
            win = values[i - period + 1: i + 1]
            mid = sum(win) / period
            if mult == 1.0:
                out.append(round(mid, 3))
            else:
                var = sum((v - mid) ** 2 for v in win) / period
                out.append(round(mid + mult * var ** 0.5, 3))
        return out

    # ==================== 情报聚合 ====================
    async def _gather_news_context(
        self, stock_code: str, stock_name: Optional[str], industry: Optional[str]
    ) -> Dict[str, Any]:
        """
        汇总新闻上下文：公司新闻 + 董通日报 + 产业链传导

        这是"深度研判"与"分析室（看图）"的核心差异：
        分析室回答「图形上现在是什么形态」，深度研判回答
        「公司最近发生了什么、所在产业链在往哪个方向传导、这对股价意味着什么」。
        """
        try:
            from app.services.news_service import news_service
            ctx = await news_service.gather(
                stock_code, stock_name, industry, with_daily=True
            )
            # 产业链传导统一用 scenario_service.build_chain（与历史推演同一套结构）
            chain = {}
            try:
                from app.services.scenario_service import scenario_service
                merged = list(ctx.get("stock_news") or [])
                for dd in ctx.get("daily") or []:
                    for it in (dd.get("items") or [])[:25]:
                        merged.append({
                            "title": it.get("title", ""),
                            "content": it.get("content", ""),
                            "date": dd.get("date", ""),
                            "media": "董通日报",
                        })
                chain = await scenario_service.build_chain(merged, industry)
            except Exception as e:
                print(f"[DeepAnalysis] 产业链传导失败: {e}")
                chain = ctx.get("chain", {}) or {}

            return {
                "stock_news": ctx.get("stock_news", [])[:8],
                "daily_brief": self._format_daily_brief(ctx.get("daily", [])),
                "chain": chain,
                "industry": industry,
                "total": ctx.get("total", 0),
            }
        except Exception as e:
            print(f"[DeepAnalysis] 新闻上下文抓取失败: {e}")
            return {"stock_news": [], "daily_brief": "", "chain": {}, "industry": industry, "total": 0}

    @staticmethod
    def _format_daily_brief(daily: List[Dict[str, Any]]) -> str:
        """把董通日报压缩成 prompt 片段（只取要闻标题 + 关键判断）"""
        if not daily:
            return ""
        lines: List[str] = []
        for d in daily[:2]:
            items = d.get("items", []) or []
            titles = [it.get("title", "") for it in items[:8] if it.get("title")]
            if titles:
                lines.append(f"[{d.get('date', '')}] " + "；".join(titles[:6]))
        return "\n".join(lines)

    async def _gather_intelligence(self, stock_code: str) -> List[Dict[str, Any]]:
        try:
            from app.models.intelligence_event import IntelligenceEvent

            async with async_session_factory() as session:
                cutoff = datetime.now() - timedelta(hours=72)
                result = await session.execute(
                    select(IntelligenceEvent)
                    .where(
                        IntelligenceEvent.created_at >= cutoff,
                        IntelligenceEvent.impact_score >= 5.0,
                    )
                    .order_by(IntelligenceEvent.created_at.desc())
                    .limit(15)
                )
                events = result.scalars().all()
                return [
                    {
                        "title": e.title,
                        "source_type": e.source_type.value
                        if isinstance(e.source_type, SourceType) else e.source_type,
                        "sentiment": e.sentiment_score,
                        "impact": e.impact_score,
                        "time": str(e.created_at),
                    }
                    for e in events
                ]
        except Exception:
            return []

    # ==================== LLM 深度推理 ====================
    async def _llm_reasoning(
        self,
        stock_code: str,
        quote: Optional[Dict[str, Any]],
        indicators: Dict[str, Any],
        dim_scores: Dict[str, float],
        dim_details: Dict[str, Dict[str, Any]],
        risk_signals: List[Dict[str, Any]],
        valuation_methods: List[Dict[str, str]],
        intel: List[Dict[str, Any]],
        data_quality: Optional[Dict[str, Any]] = None,
        fundamentals: Optional[Dict[str, Any]] = None,
        force_engine: Optional[str] = None,
        news_ctx: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """组装结构化数据包 → LLM 深度推理"""
        prompt = self._build_deep_prompt(
            stock_code, quote, indicators, dim_scores, dim_details,
            risk_signals, valuation_methods, intel, data_quality, fundamentals,
            news_ctx,
        )

        result = await dispatcher.generate_json(
            prompt=prompt,
            task_type=TaskType.DEEP_ANALYSIS,
            temperature=0.2,
            max_tokens=2600,
            force_engine=force_engine,
            fallback_value=None,
        )

        if not result["success"] or result.get("json") is None:
            fb = self._rule_fallback(dim_scores, indicators)
            fb["engine"] = "rule_engine"
            fb["fallback"] = True
            fb["attempts"] = result.get("attempts", [])
            fb["error"] = result.get("error") or result.get("parse_error")
            return fb

        d = result["json"]
        decision = d.get("decision", "hold")
        if decision not in ("buy", "sell", "hold"):
            decision = "hold"

        conf = d.get("confidence", 0.5)
        try:
            conf = float(conf)
        except (TypeError, ValueError):
            conf = 0.5
        if conf > 1:
            conf = conf / 100

        reasoning = d.get("reasoning", {})
        if isinstance(reasoning, str):
            reasoning = {"summary": reasoning}
        if not isinstance(reasoning, dict):
            reasoning = {"summary": str(reasoning)}
        # 部分解析时补齐缺失结构
        reasoning.setdefault("summary", "（解析异常，仅提取到部分结论）")
        reasoning.setdefault("dimension_analysis", {})
        reasoning.setdefault("risks", [])
        reasoning.setdefault("trading_plan", {})
        reasoning.setdefault("key_factors", [])

        return {
            "decision": decision,
            "confidence": max(0.0, min(conf, 1.0)),
            "reasoning": reasoning,
            "opposite_evidence": d.get("opposite_evidence", ""),
            "engine": result.get("engine"),
            "fallback": result.get("fallback", False) or result.get("partial", False),
            "attempts": result.get("attempts", []),
            "parse_error": result.get("parse_error"),
        }

    def _build_deep_prompt(
        self, stock_code, quote, ind, dim_scores, dim_details,
        risk_signals, valuation_methods, intel, data_quality=None, fundamentals=None,
        news_ctx=None,
    ) -> str:
        """构建深度分析提示词

        设计要点（性能）：
            本地 35B 模型对超长 prompt 敏感（每多 1000 字符约多 15 秒）。
            因此把指标压成紧凑行、把 9 维依据各取 2 条，控制在 ~2000 字符内。
        """

        # 指标部分（紧凑行）
        LAB = {
            "ma5": "MA5", "ma10": "MA10", "ma20": "MA20", "ma60": "MA60",
            "macd_hist": "MACD柱", "rsi14": "RSI14", "atr_pct": "ATR%",
            "boll_upper": "布林上", "boll_lower": "布林下",
            "volatility_annual": "年化波动%", "max_drawdown_60d": "60日回撤%",
            "return_5d": "5日%", "return_20d": "20日%", "return_60d": "60日%",
            "volume_ratio": "量比", "ma_alignment": "均线排列", "trend": "趋势",
            "vol_state": "波动", "volume_state": "量能", "data_points": "K线数",
        }
        skip = {"current_price", "change_pct", "prev_close", "amount", "intraday_range"}
        parts = [
            f"{LAB.get(k, k)}={v}"
            for k, v in ind.items()
            if v is not None and k not in skip
        ]
        ind_line = "  ".join(parts)

        # 维度部分（每维取 1 条依据 + 1 条风险）
        dim_lines = []
        for d, cfg in dim_details.items():
            basis = (cfg["basis"][0] if cfg["basis"] else "数据不足")
            risk = (cfg["risks"][0] if cfg["risks"] else "")
            dim_lines.append(
                f"  {cfg['name']}({cfg['score']}/10,{cfg['data_status']}): {basis}"
                + (f" | 风险:{risk}" if risk else "")
            )
        dims_text = "\n".join(dim_lines)

        # 风险信号（取前4条）
        risk_text = "；".join(
            f"[{r['level']}]{r['signal']}"
            for r in risk_signals[:4]
        ) or "无"

        val_text = "、".join(v["method"] for v in valuation_methods) or "无"

        intel_text = "；".join(
            f"{e['title']}(影响{e['impact']})" for e in intel[:4]
        ) or "无重大事件"

        # 数据质量（让 AI 知道输入可信度）
        dq = data_quality or {}
        dq_text = (
            f"{dq.get('label', '未知')}；样本 {dq.get('sample_count', 0)} 根；"
            f"{'；'.join(dq.get('notes', [])[:2])}"
        )

        quote_str = ""
        if quote:
            quote_str = (
                f"现价{quote.get('close')}({quote.get('change_pct')}%) "
                f"开{quote.get('open')} 高{quote.get('high')} 低{quote.get('low')} "
                f"昨收{quote.get('prev_close')}\n"
            )

        # 财报三表（估值/基本面/财务健康/护城河 四维的硬数据）
        fund_text = self._format_fundamentals(fundamentals)

        # 公司新闻 + 董通日报 + 产业链传导（v2.6）
        news_text = self._format_news_ctx(news_ctx)

        return f"""你是15年经验的A股买方基金经理，为投委会写标的**深度推演**。

【★ 本节定位】★ 这是**推演导向**的输出 —— 重点是**推理链**：
★ 从数据 → 依据 → 假设 → 结论，一条链走下来，让人能复核每一步。
★ 只要「是什么」（当前偏强偏弱、关键位置、全部技术指标）请用**分析室**，
★ 那边的速览不消耗你的推理额度。

【标的】{stock_code}
{quote_str}
【技术指标】{ind_line}

【9维评分与依据】
{dims_text}

{fund_text}
{news_text}
【风险信号】{risk_text}
【推荐估值方法】{val_text}
【近72h情报】{intel_text}
【数据质量】{dq_text}

【输出要求】
1. summary 写核心判断（80字内）—— 这是**结论**，推理过程放 dimension_analysis
2. dimension_analysis 逐维写1句（必须用下面 dimension_analysis 里的9个维度名作key）；
   其中"估值面""基本面""财务健康""护城河"四维必须引用上面财报三表里的真实数字，不要空泛
   ★ 每维都要写清「**依据 → 推论**」两个环节（★ 例：ROE 12% 且连续 4 季回落
   ★ → 盈利质量边际转弱 → 不支持当前估值），★ 不要只写评分复述
3. risks 3条，每条含 risk/trigger/action
   ★ 每条要给出**触发条件**（★ 「若 X 成立则 Y 失效」），★ 这是推演链的最后一环
4. trading_plan 给出 position_pct/entry_low/entry_high/stop_loss/target/holding_period/exit_condition
5. opposite_evidence 写反面证据（50字内）—— ★ 必须站在**对立面**给出，
   ★ 即「如果我错了，最可能错在哪」；★ 不要写成同义的正面补充
6. 若上面给了【公司新闻】和【产业链传导】，必须在"基本面"或"政策面"里点出新闻驱动的方向，
   并在 risks 里提示产业链反向传导的成本冲击（不要只说利好）
7. key_factors 写**支撑本次结论的关键事实**（★ 从上面数据里挑，★ 不要写空泛的"技术面良好"）

严格按此JSON输出（不要markdown代码块，不要额外文字）：
{{"decision":"buy|sell|hold","confidence":0.xx,"reasoning":{{"summary":"","dimension_analysis":{{"技术面":"","估值面":"","基本面":"","财务健康":"","护城河":"","资金面":"","情绪面":"","政策面":"","大盘环境":""}},"risks":[{{"risk":"","trigger":"","action":""}}],"trading_plan":{{"position_pct":20,"entry_low":0,"entry_high":0,"stop_loss":0,"target":0,"holding_period":"","exit_condition":""}},"key_factors":["",""]}},"opposite_evidence":""}}"""

    @staticmethod
    def _format_news_ctx(news_ctx: Optional[Dict[str, Any]]) -> str:
        """把新闻上下文压缩成 prompt 片段"""
        if not news_ctx:
            return ""
        parts: List[str] = []

        industry = news_ctx.get("industry")
        if industry:
            parts.append(f"【行业分类】{industry}")

        stock_news = news_ctx.get("stock_news") or []
        if stock_news:
            titles = []
            for n in stock_news[:6]:
                t = n.get("title", "")
                d = (n.get("date") or "")[:10]
                titles.append(f"{d} {t}" if d else t)
            parts.append("【公司新闻】\n" + "\n".join(titles))

        brief = news_ctx.get("daily_brief") or ""
        if brief:
            parts.append("【市场要闻（董通日报·每日全网交叉验证）】\n" + brief)

        chain = news_ctx.get("chain") or {}
        chain_lines = []
        for c in (chain.get("chain") or []):
            chain_lines.append(
                f"L{c.get('level')} {c.get('theme')}[{c.get('direction')}] "
                f"信号:{'、'.join(c.get('signal') or [])[:60]} → "
                f"影响环节:{'、'.join((c.get('targets') or [])[:6])}"
            )
            logic = c.get("logic")
            if logic:
                chain_lines.append(f"   传导逻辑: {logic}")
        for cp in (chain.get("cost_pressure") or []):
            chain_lines.append(
                f"⚠ 成本冲击[{cp.get('theme')}]: {cp.get('note')}"
            )
        if chain_lines:
            parts.append("【产业链传导推理】\n" + "\n".join(chain_lines))

        if not parts:
            return ""
        return "\n".join(parts) + "\n"

    def _format_fundamentals(self, fundamentals: Optional[Dict[str, Any]]) -> str:
        """把财报数据包压缩成 prompt 片段（控制长度，精炼但保留关键数字）"""
        if not fundamentals:
            return "【财报三表】未接入（估值/基本面/财务健康/护城河四维仅作定性判断）\n"

        val = fundamentals.get("valuation") or {}
        prof = fundamentals.get("profitability") or {}
        grow = fundamentals.get("growth") or {}
        qual = fundamentals.get("quality") or {}
        dup = fundamentals.get("dupont") or {}
        health = fundamentals.get("health") or {}
        moat = fundamentals.get("moat") or {}
        peer = fundamentals.get("peer_benchmark") or {}

        lines = [f"【财报三表】报告期 {fundamentals.get('report_period_label', '未知')}"]
        if fundamentals.get("currency"):
            lines[0] += f"（{fundamentals['currency']}）"
        if fundamentals.get("market") == "港股":
            lines[0] += " · 数据源 东方财富港股 F10"

        # 估值
        val_bits = []
        for key, label in [("pe_ttm", "PE(TTM)"), ("pb", "PB"), ("ps", "PS"),
                           ("peg", "PEG"), ("dividend_yield", "股息率%"),
                           ("ev_ebitda_approx", "EV/EBITDA"), ("market_cap_yi", "市值(亿)")]:
            v = val.get(key)
            if v is not None:
                val_bits.append(f"{label} {v}")
        if val.get("pe_level"):
            val_bits.append(f"估值水平 {val['pe_level']}")
        if val.get("applicable_methods"):
            val_bits.append(f"适用方法 {'/'.join(val['applicable_methods'])}")
        if val_bits:
            lines.append(f"  估值：{' | '.join(val_bits)}")

        # 盈利与成长
        prof_bits = []
        if grow.get("revenue_ttm"):
            prof_bits.append(f"营收TTM {grow['revenue_ttm']/1e8:.0f}亿(同比{grow.get('revenue_yoy')}%)")
        if grow.get("net_profit_ttm"):
            prof_bits.append(f"净利TTM {grow['net_profit_ttm']/1e8:.0f}亿(同比{grow.get('profit_yoy')}%)")
        if prof.get("gross_margin") is not None:
            prof_bits.append(f"毛利率 {prof['gross_margin']}%")
        if prof.get("net_margin") is not None:
            prof_bits.append(f"净利率 {prof['net_margin']}%")
        if prof.get("roe") is not None:
            prof_bits.append(f"ROE {prof['roe']}%")
        if prof.get("roa") is not None:
            prof_bits.append(f"ROA {prof['roa']}%")
        if prof.get("roic") is not None:
            prof_bits.append(f"ROIC {prof['roic']}%")
        if prof_bits:
            lines.append(f"  盈利：{' | '.join(prof_bits)}")

        # 杜邦
        if dup.get("roe") is not None:
            lines.append(
                f"  杜邦：ROE {dup['roe']}% = 净利率 {dup.get('net_margin')}% × "
                f"总资产周转 {dup.get('asset_turnover')} × 权益乘数 {dup.get('equity_multiplier')}")

        # 财务质量
        q_bits = []
        for key, label in [("debt_ratio", "资产负债率%"), ("current_ratio", "流动比率"),
                           ("quick_ratio", "速动比率"), ("ar_days", "应收天数"),
                           ("inventory_days", "存货天数"), ("cash_to_profit", "净现比"),
                           ("sales_cash_ratio", "收现比")]:
            v = qual.get(key)
            if v is not None:
                q_bits.append(f"{label} {v}")
        if q_bits:
            lines.append(f"  质量：{' | '.join(q_bits)}")

        # 同业对标
        if peer:
            peer_bits = []
            for key, label in [("operating_margin_median", "同业营业利润率中位"),
                               ("net_margin_median", "同业净利率中位"),
                               ("roe_median", "同业ROE中位"),
                               ("debt_ratio_median", "同业负债率中位")]:
                v = peer.get(key)
                if v is not None:
                    peer_bits.append(f"{label} {v}")
            lines.append(f"  同业对标（{peer.get('industry')}，{peer.get('peer_count')}家）："
                         + (" | ".join(peer_bits) if peer_bits else "数据不足"))

        # 财务健康
        if health:
            lines.append(f"  财务健康：{health.get('score')}/100（{health.get('level')}）")
            for sig in (health.get("signals") or [])[:4]:
                lines.append(f"    · [{sig.get('level')}] {sig.get('signal')}：{sig.get('basis')}")

        # 护城河
        if moat and moat.get("score") is not None:
            lines.append(f"  护城河：{moat['score']}/100 {moat.get('level')}（{moat.get('type')}）")
            for e in (moat.get("evidence") or [])[:3]:
                lines.append(f"    · {e}")

        return "\n".join(lines) + "\n"

    # ==================== 置信度修正 ====================
    async def _adjust_confidence(
        self,
        raw: float,
        history: List[Dict[str, Any]],
        indicators: Dict[str, Any],
        dim_scores: Dict[str, float],
    ):
        """置信度四因子修正"""
        base = min(max(raw, 0.0), 1.0) * 100

        # 1) 数据完整性
        data_factor = min(len(history) / 60, 1.0) if history else 0.2
        data_factor = max(data_factor, 0.2)

        # 2) 波动惩罚
        vol_factor = 1.0
        atr_pct = indicators.get("atr_pct")
        if atr_pct:
            if atr_pct > 6:
                vol_factor = 0.72
            elif atr_pct > 4:
                vol_factor = 0.85
            elif atr_pct < 2:
                vol_factor = 1.05

        # 3) 评分共识（分歧大 → 打折）
        values = list(dim_scores.values())
        spread = max(values) - min(values) if values else 0
        consensus = 1.0 if spread <= 3 else max(0.65, 1 - (spread - 3) * 0.06)

        # 4) 维度数据完整度（有"数据不足"的维度越多越不 confident）
        pending_dims = sum(
            1 for d in dim_scores if d in ("sentiment", "policy", "quality", "moat")
        )
        coverage = max(0.5, 1 - pending_dims * 0.09)

        correction = data_factor * vol_factor * consensus * coverage
        final = round(min(max(base * correction, 0.0), 100.0), 1)

        return final, {
            "base": round(base, 1),
            "data_factor": round(data_factor, 3),
            "volatility_factor": round(vol_factor, 3),
            "consensus_factor": round(consensus, 3),
            "coverage_factor": round(coverage, 3),
            "correction": round(correction, 3),
            "final": final,
            "note": "缺失数据越多（情绪/政策/财务健康/护城河），置信度折扣越重",
        }

    def _rule_fallback(self, dim_scores, indicators) -> Dict[str, Any]:
        """规则引擎兜底"""
        weighted = self._weighted_score(dim_scores)
        if weighted >= 7.0:
            decision, confidence = "buy", 0.6
        elif weighted <= 4.2:
            decision, confidence = "sell", 0.56
        else:
            decision, confidence = "hold", 0.46

        return {
            "decision": decision,
            "confidence": confidence,
            "reasoning": {
                "summary": f"LLM 引擎不可用，按 9 维框架量化评分（加权 {weighted}/10）输出中性决策",
                "dimension_analysis": {
                    "技术面": f"趋势{indicators.get('trend', '数据不足')}，MA排列{indicators.get('ma_alignment', '数据不足')}",
                    "估值面": "需接入 PE/PB 分位与可比公司数据",
                    "基本面": "需接入财报三表",
                    "财务健康": "需接入应收账款/经营现金流/关联交易数据",
                    "护城河": "需接入同业毛利率与份额数据",
                    "资金面": "需接入北向与主力资金流",
                    "情绪面": "需接入舆情采集",
                    "政策面": "需接入政策资讯",
                    "大盘环境": "需接入指数宽度数据",
                },
                "risks": [
                    {"risk": "缺少消息面与政策定性判断",
                     "trigger": "突发利好/利空",
                     "action": "降低仓位，等待数据补齐"}
                ],
                "trading_plan": {
                    "position_pct": 10,
                    "entry_low": 0,
                    "entry_high": 0,
                    "stop_loss": 0,
                    "target": 0,
                    "holding_period": "数据不足，不建议据此建仓",
                    "exit_condition": "数据补齐后重新评估",
                },
                "key_factors": [f"9 维加权综合分 {weighted}/10"],
            },
            "opposite_evidence": "规则引擎无法评估政策催化与突发事件，可能错过非线性机会",
        }

    async def _current_round(self, stock_code: str) -> int:
        try:
            async with async_session_factory() as session:
                result = await session.execute(
                    select(func.max(LLMDecision.round_number)).where(
                        LLMDecision.stock_code == stock_code
                    )
                )
                mx = result.scalar_one_or_none()
                return mx if mx else 0
        except Exception:
            return 0
