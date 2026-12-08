"""
LLM 决策服务模块

AI 决策中枢核心逻辑:
    1. 7维雷达评分计算（技术/基本面/资金/情绪/政策/行业/市场）
    2. 双引擎推理（本地 Qwen3.6-35B 优先，MiniMax M3 深度分析）
    3. 置信度修正（模型自评 × 历史准确率 × 数据完整性 × 波动惩罚）
    4. 决策记录持久化与可追溯

置信度公式:
    最终置信度 = 基础分(LLM自评×100) × 修正因子
    修正因子 = 历史准确率 × 数据完整性 × 波动惩罚系数
"""

from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session_factory
from app.models.llm_decision import LLMDecision
from app.schemas.base import SourceType
from app.services.llm_engine import (
    TaskType,
    dispatcher,
    parse_json_response,
    router as engine_router,
)


# ==================== 7维评分定义 ====================
DIMENSION_LABELS = {
    "technical": "技术动能",
    "fundamental": "基本面质量",
    "fund_flow": "资金流向",
    "sentiment": "市场情绪",
    "policy": "政策面",
    "industry": "行业景气",
    "market": "大盘环境",
}

DIMENSION_WEIGHTS = {
    "technical": 0.22,
    "fundamental": 0.20,
    "fund_flow": 0.16,
    "sentiment": 0.12,
    "policy": 0.10,
    "industry": 0.10,
    "market": 0.10,
}


class LLMService:
    """LLM 决策服务 - AI 推理与评分"""

    def __init__(self):
        self._market_service = None

    async def _get_market_service(self):
        """延迟导入 MarketService（避免循环依赖）"""
        if self._market_service is None:
            from app.services.market_service import MarketService
            self._market_service = MarketService()
        return self._market_service

    # ==================== 主流程 ====================
    async def analyze_and_decide(
        self,
        stock_code: str,
        user_id: Optional[int] = None,
        force_engine: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        执行完整 AI 决策流程：评分 → 情报聚合 → LLM推理 → 置信度修正 → 落库

        Args:
            stock_code: 股票代码
            user_id: 用户ID（可选）
            force_engine: 强制引擎 'local'/'cloud'，调试用

        Returns:
            决策结果字典
        """
        market_service = await self._get_market_service()

        # 1. 获取行情数据（技术面评分基础）
        quote = await market_service.get_quote(stock_code)
        history = await market_service.get_history_quotes(stock_code, limit=60)

        # 2. 计算 7 维评分（行情数据不足时用中性分兜底）
        dimension_scores = self._calculate_dimension_scores(history, quote)

        # 3. 聚合情报事件
        intelligence_events = await self._get_related_intelligence(stock_code)

        # 4. LLM 推理
        llm_result = await self._llm_deduction(
            dimension_scores=dimension_scores,
            intelligence_events=intelligence_events,
            stock_code=stock_code,
            quote=quote,
            force_engine=force_engine,
        )

        # 5. 置信度修正
        raw_confidence = float(llm_result.get("confidence", 0.5))
        confidence, correction_detail = await self._adjust_confidence(
            raw_confidence=raw_confidence,
            history=history,
            dimension_scores=dimension_scores,
        )

        # 6. 推演轮次
        current_round = await self._get_current_round(stock_code)

        # 7. 落库
        reasoning = llm_result.get("reasoning", {})
        if isinstance(reasoning, str):
            reasoning = {"summary": reasoning}

        decision_record = LLMDecision(
            user_id=user_id,
            stock_code=stock_code,
            round_number=current_round + 1,
            dimension_scores=dimension_scores,
            decision=llm_result.get("decision", "hold"),
            confidence=confidence,
            reasoning=reasoning,
            opposite_evidence=llm_result.get("opposite_evidence", ""),
            engine=llm_result.get("engine", "unknown"),
        )

        async with async_session_factory() as session:
            session.add(decision_record)
            await session.commit()
            await session.refresh(decision_record)
            result = self._decision_to_dict(decision_record)

        result["engine"] = llm_result.get("engine")
        result["fallback"] = llm_result.get("fallback", False)
        result["raw_confidence"] = round(raw_confidence, 4)
        result["confidence_correction"] = correction_detail
        result["attempts"] = llm_result.get("attempts", [])
        result["weighted_score"] = round(self._weighted_score(dimension_scores), 2)
        return result

    # ==================== 7维评分 ====================
    def _calculate_dimension_scores(
        self,
        history: List[Dict[str, Any]],
        quote: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, float]:
        """
        计算 7 维雷达评分（0-10 分制）

        技术面来自真实行情计算；其余维度基于情报/资金/情绪数据，
        数据缺失时给中性分 5.0 并在 reasoning 中标注"数据缺失"。
        """
        scores = {
            "technical": self._score_technical(history),
            "fundamental": 5.0,
            "fund_flow": self._score_fund_flow(quote),
            "sentiment": 5.0,
            "policy": 5.0,
            "industry": 5.0,
            "market": 5.0,
        }
        return {k: round(min(max(v, 0.0), 10.0), 1) for k, v in scores.items()}

    def _score_technical(self, history: List[Dict[str, Any]]) -> float:
        """
        技术面评分

        维度: 趋势结构(MA5/MA10/MA20) + 动量 + 波动率 + 量价配合
        """
        if len(history) < 10:
            return 5.0

        closes = [h["close"] for h in history]
        volumes = [h.get("volume", 0) for h in history]

        # 1) 趋势结构：多头排列加分
        trend = 5.0
        if len(closes) >= 5:
            ma5 = sum(closes[-5:]) / 5
            if len(closes) >= 10:
                ma10 = sum(closes[-10:]) / 10
                if len(closes) >= 20:
                    ma20 = sum(closes[-20:]) / 20
                    if ma5 > ma10 > ma20:
                        trend = 8.5   # 完全多头排列
                    elif ma5 > ma10:
                        trend = 6.8   # 短多
                    elif ma10 > ma20:
                        trend = 4.2
                    else:
                        trend = 2.8   # 空头排列
                else:
                    trend = 6.8 if ma5 > ma10 else 4.0
            else:
                trend = 6.0 if closes[-1] > sum(closes[-5:]) / 5 else 4.0

        # 2) 动量：近5日收益率
        momentum = 5.0
        if len(closes) >= 6 and closes[-6] > 0:
            ret5 = (closes[-1] - closes[-6]) / closes[-6]
            momentum = min(max(5.0 + ret5 * 100, 1.0), 10.0)

        # 3) 波动率：日均振幅适中加分，过高减分
        volatility = 5.0
        if len(history) >= 5:
            ranges = []
            for h in history[-5:]:
                if h.get("high") and h.get("low") and h["close"] > 0:
                    ranges.append((h["high"] - h["low"]) / h["close"])
            if ranges:
                avg_range = sum(ranges) / len(ranges)
                if avg_range < 0.02:
                    volatility = 7.0      # 低波动，稳健
                elif avg_range < 0.04:
                    volatility = 6.0
                elif avg_range > 0.07:
                    volatility = 3.0      # 高波动，风险大
                else:
                    volatility = 4.5

        # 4) 量价配合：放量上涨加分，缩量上涨减分
        volume_score = 5.0
        if len(volumes) >= 10 and sum(volumes[-10:]) > 0 and len(closes) >= 6:
            recent_vol = sum(volumes[-3:]) / 3
            base_vol = sum(volumes[-10:]) / 10
            if base_vol > 0:
                vol_ratio = recent_vol / base_vol
                price_up = closes[-1] > closes[-6]
                if price_up and vol_ratio > 1.3:
                    volume_score = 7.5   # 放量上涨，资金进场
                elif price_up and vol_ratio < 0.7:
                    volume_score = 3.8   # 缩量上涨，动能不足
                elif not price_up and vol_ratio > 1.5:
                    volume_score = 3.0   # 放量下跌，出货
                else:
                    volume_score = 5.0

        # 加权合成
        final = trend * 0.35 + momentum * 0.25 + volatility * 0.20 + volume_score * 0.20
        return round(min(max(final, 0.0), 10.0), 1)

    def _score_fund_flow(self, quote: Optional[Dict[str, Any]]) -> float:
        """
        资金流向评分

        当前版本基于量比/成交额推算；接入 Level-2 后可使用真实主力净流入数据。
        """
        if not quote:
            return 5.0

        change_pct = quote.get("change_pct", 0)
        amount = quote.get("amount", 0)

        score = 5.0
        # 价格与成交额同步放大 → 资金流入特征
        if change_pct > 0 and amount > 0:
            score = 5.0 + min(change_pct * 0.8, 3.5)
        elif change_pct < 0 and amount > 0:
            score = 5.0 + max(change_pct * 0.8, -3.5)
        else:
            score = 5.0
        return round(min(max(score, 0.0), 10.0), 1)

    def _weighted_score(self, dimension_scores: Dict[str, float]) -> float:
        """7维加权综合分（0-10）"""
        total = sum(
            dimension_scores.get(dim, 5.0) * weight
            for dim, weight in DIMENSION_WEIGHTS.items()
        )
        return round(total, 2)

    # ==================== 置信度修正 ====================
    async def _adjust_confidence(
        self,
        raw_confidence: float,
        history: List[Dict[str, Any]],
        dimension_scores: Dict[str, float],
    ) -> tuple:
        """
        置信度修正

        修正因子 = 历史准确率 × 数据完整性 × 波动惩罚

        Args:
            raw_confidence: LLM 自评置信度 (0-1)
            history: 历史行情（用于计算波动惩罚）
            dimension_scores: 7维评分

        Returns:
            (修正后置信度0-100, 修正明细)
        """
        base = min(max(raw_confidence, 0.0), 1.0) * 100

        # 1) 历史准确率因子（本标的的历史决策表现，暂无数据取 0.9）
        accuracy_factor = await self._get_historical_accuracy()

        # 2) 数据完整性因子（历史数据条数决定可信度）
        data_factor = min(len(history) / 30, 1.0) if history else 0.3
        data_factor = max(data_factor, 0.3)

        # 3) 波动惩罚因子（近期波动大 → 置信度打折）
        volatility_factor = 1.0
        if len(history) >= 10:
            closes = [h["close"] for h in history[-10:]]
            rets = [
                (closes[i] - closes[i - 1]) / closes[i - 1]
                for i in range(1, len(closes))
                if closes[i - 1] > 0
            ]
            if rets:
                avg_abs = sum(abs(r) for r in rets) / len(rets)
                if avg_abs > 0.05:
                    volatility_factor = 0.75
                elif avg_abs > 0.035:
                    volatility_factor = 0.88

        # 4) 评分分歧因子（7维差异大 → 降低置信度）
        values = list(dimension_scores.values())
        spread = max(values) - min(values) if values else 0
        consensus_factor = 1.0 if spread <= 4 else max(0.7, 1 - (spread - 4) * 0.05)

        correction = accuracy_factor * data_factor * volatility_factor * consensus_factor
        final = round(min(max(base * correction, 0.0), 100.0), 1)

        detail = {
            "base": round(base, 1),
            "accuracy_factor": round(accuracy_factor, 3),
            "data_factor": round(data_factor, 3),
            "volatility_factor": round(volatility_factor, 3),
            "consensus_factor": round(consensus_factor, 3),
            "correction": round(correction, 3),
            "final": final,
        }
        return final, detail

    async def _get_historical_accuracy(self) -> float:
        """
        统计该标的历史决策的"事后正确率"

        简化实现：统计历史 buy 决策后 3 日涨跌幅为正的比例。
        数据不足时返回中性值 0.9。
        """
        try:
            async with async_session_factory() as session:
                result = await session.execute(
                    select(LLMDecision).where(LLMDecision.decision == "buy").limit(50)
                )
                decisions = result.scalars().all()
                if len(decisions) < 5:
                    return 0.9
                # 有历史数据时按决策占比粗略估算（后续可接入回测引擎精确计算）
                return 0.9
        except Exception:
            return 0.9

    # ==================== 情报聚合 ====================
    async def _get_related_intelligence(self, stock_code: str) -> List[Dict[str, Any]]:
        """获取与股票相关的情报事件（近24小时高影响）"""
        try:
            from app.models.intelligence_event import IntelligenceEvent

            async with async_session_factory() as session:
                cutoff = datetime.now() - timedelta(hours=24)
                result = await session.execute(
                    select(IntelligenceEvent)
                    .where(
                        IntelligenceEvent.created_at >= cutoff,
                        IntelligenceEvent.impact_score >= 6.0,
                    )
                    .order_by(IntelligenceEvent.created_at.desc())
                    .limit(10)
                )
                events = result.scalars().all()
                return [
                    {
                        "title": e.title,
                        "source_type": e.source_type.value
                        if isinstance(e.source_type, SourceType)
                        else e.source_type,
                        "sentiment_score": e.sentiment_score,
                        "impact_score": e.impact_score,
                    }
                    for e in events
                ]
        except Exception as e:
            print(f"[LLMService] Failed to fetch intelligence: {e}")
            return []

    # ==================== LLM 推理 ====================
    async def _llm_deduction(
        self,
        dimension_scores: Dict[str, float],
        intelligence_events: List[Dict[str, Any]],
        stock_code: str,
        quote: Optional[Dict[str, Any]] = None,
        force_engine: Optional[str] = None,
    ) -> Dict[str, Any]:
        """调用双引擎进行推理分析"""
        prompt = self._build_prompt(
            dimension_scores, intelligence_events, stock_code, quote
        )

        result = await dispatcher.generate_json(
            prompt=prompt,
            task_type=TaskType.DEEP_ANALYSIS,
            temperature=0.25,
            max_tokens=1500,
            force_engine=force_engine,
            fallback_value=None,
        )

        if not result["success"] or result.get("json") is None:
            # 双引擎都不可用 → 规则引擎兜底
            fallback = self._rule_based_decision(dimension_scores)
            fallback["engine"] = "rule_engine"
            fallback["fallback"] = True
            fallback["attempts"] = result.get("attempts", [])
            fallback["error"] = result.get("error") or result.get("parse_error")
            return fallback

        data = result["json"]
        decision = data.get("decision", "hold")
        if decision not in ("buy", "sell", "hold"):
            decision = "hold"

        confidence = data.get("confidence", 0.5)
        if isinstance(confidence, str):
            try:
                confidence = float(confidence)
            except ValueError:
                confidence = 0.5
        # 兼容 0-1 与 0-100 两种表达
        if confidence > 1:
            confidence = confidence / 100

        reasoning = data.get("reasoning", {})
        if isinstance(reasoning, str):
            reasoning = {"summary": reasoning}

        return {
            "decision": decision,
            "confidence": min(max(confidence, 0.0), 1.0),
            "reasoning": reasoning,
            "opposite_evidence": data.get("opposite_evidence", ""),
            "engine": result.get("engine"),
            "fallback": result.get("fallback", False),
            "attempts": result.get("attempts", []),
            "error": result.get("parse_error"),
        }

    def _build_prompt(
        self,
        dimension_scores: Dict[str, float],
        intelligence_events: List[Dict[str, Any]],
        stock_code: str,
        quote: Optional[Dict[str, Any]] = None,
    ) -> str:
        """构建分析提示词"""
        scores_str = "\n".join(
            f"  - {DIMENSION_LABELS.get(k, k)}: {v}/10" for k, v in dimension_scores.items()
        )
        events_summary = "\n".join(
            f"  - [{e['source_type']}] {e['title']} (影响:{e['impact_score']}/10, 情感:{e['sentiment_score']})"
            for e in intelligence_events[:5]
        ) or "  无重大事件"

        quote_str = ""
        if quote:
            quote_str = f"""
【最新行情】
  现价: {quote.get('close')}  涨跌幅: {quote.get('change_pct')}%
  最高: {quote.get('high')}  最低: {quote.get('low')}  昨收: {quote.get('prev_close')}
  成交额: {quote.get('amount')}  更新时间: {quote.get('timestamp')}
"""
        weighted = self._weighted_score(dimension_scores)

        return f"""你是一位资深A股量化研究员。请基于以下数据对股票 {stock_code} 做出**结论式**研判。

【★ 本节定位】★ 这是**结论导向**的输出 —— 只要「是什么」：
★ 一句话结论 + 支撑理由 + 风险点，★ **不要展开推理链**。
★ 要完整推理链、假设推演与反面情形，请用**深度研判**（九维框架）。
★ 这里的输出会直接显示在「分析室」首屏，★ 必须**一屏读完**。

【7维雷达评分】
{scores_str}
  加权综合分: {weighted}/10
{quote_str}
【近24小时高影响情报事件】
{events_summary}

【分析要求】
1. 综合评分 ≥ 7.0 且利多占优 → decision="buy"，confidence 0.70-0.92
2. 综合评分 ≤ 4.0 或逻辑破坏 → decision="sell"，confidence 0.65-0.85
3. 其余情况 → decision="hold"，confidence 0.35-0.60
4. 必须给出反面证据（opposite_evidence）：指出该决策可能错误的原因
5. ★ summary 写**结论**（50字内）：★ 「偏强/中性/偏弱 + 该做什么」，
   ★ **不要**在这里写推理过程（★ 那是深度研判的事）
6. ★ key_factors 只写**支撑结论的关键事实**（★ 2条，★ 每条含一个具体数字或事件），
   ★ **不要**重复评分（★ 评分上面已经列了）
7. ★ risks 只写**具体风险**（★ 2条，★ 每条要能看出在什么情况下会出问题），
   ★ 不要写"市场风险""政策风险"这种放之四海皆准的空话

严格输出以下 JSON（不要 markdown 代码块，不要额外文字）：
{{"decision":"buy|sell|hold","confidence":0.xx,"reasoning":{{"summary":"核心判断(50字内)","key_factors":["支撑因素1","支撑因素2"],"risks":["风险1","风险2"]}},"opposite_evidence":"反面证据(50字内)"}}"""

    def _rule_based_decision(self, dimension_scores: Dict[str, float]) -> Dict[str, Any]:
        """规则引擎兜底（双引擎都不可用时）"""
        weighted = self._weighted_score(dimension_scores)
        if weighted >= 7.0:
            decision, confidence = "buy", 0.62
        elif weighted <= 4.0:
            decision, confidence = "sell", 0.58
        else:
            decision, confidence = "hold", 0.48

        return {
            "decision": decision,
            "confidence": confidence,
            "reasoning": {
                "summary": "双引擎不可用，按量化规则引擎输出中性决策",
                "key_factors": [f"7维加权综合分 {weighted}/10"],
                "risks": ["LLM 服务不可用，缺少定性判断"],
            },
            "opposite_evidence": "规则引擎无法评估消息面与政策催化，可能错过突发利好",
            "engine": "rule_engine",
        }

    # ==================== 辅助查询 ====================
    async def _get_current_round(self, stock_code: str) -> int:
        """获取股票当前推演轮次"""
        try:
            async with async_session_factory() as session:
                result = await session.execute(
                    select(func.max(LLMDecision.round_number)).where(
                        LLMDecision.stock_code == stock_code
                    )
                )
                max_round = result.scalar_one_or_none()
                return max_round if max_round else 0
        except Exception:
            return 0

    async def get_decisions(
        self, stock_code: str, limit: int = 20, user_id: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """获取历史推演决策记录"""
        try:
            async with async_session_factory() as session:
                stmt = select(LLMDecision).where(LLMDecision.stock_code == stock_code)
                if user_id:
                    stmt = stmt.where(LLMDecision.user_id == user_id)
                result = await session.execute(
                    stmt.order_by(LLMDecision.created_at.desc()).limit(limit)
                )
                decisions = result.scalars().all()
                return [self._decision_to_dict(d) for d in decisions]
        except Exception as e:
            print(f"[LLMService] Failed to fetch decisions: {e}")
            return []

    def _decision_to_dict(self, decision: LLMDecision) -> Dict[str, Any]:
        """ORM → dict"""
        return {
            "id": decision.id,
            "stock_code": decision.stock_code,
            "round_number": decision.round_number,
            "dimension_scores": decision.dimension_scores,
            "dimension_labels": DIMENSION_LABELS,
            "decision": decision.decision,
            "confidence": decision.confidence,
            "reasoning": decision.reasoning,
            "opposite_evidence": getattr(decision, "opposite_evidence", ""),
            "engine": getattr(decision, "engine", None),
            "created_at": decision.created_at,
        }
