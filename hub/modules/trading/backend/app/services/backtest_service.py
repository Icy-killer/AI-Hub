"""
历史推演服务模块（v2.6 升级）

实现「时光机」模式：回放任意历史区间的行情数据，交由 LLM 模拟当时的决策过程，
并统计区间收益、最大回撤、关键节点等量化指标。

v2.6 升级 —— 从"单纯回放 K 线"升级为"情景推演 + 概率 + 产业链传导"：
    ① 12+ 类情景预设（周期股 / 需求暴增 / 技术突破 / 政策 / 供给冲击 / 流动性 …）
    ② 结合新闻（含董通日报）为每个情景打分 → 概率化，默认选最大概率的情景
    ③ 产业链多级传导推理（AI→算力→设备→电力→铜→用铜企业成本冲击）
    ④ 每个情景带「触发信号 / 观测指标 / 反向风险」

历史区间预设保留：2015 股灾 / 2020 疫情 / 2024 政策底 / 2018 贸易战
"""

from datetime import datetime
from typing import Optional, Dict, Any, List

from app.services.llm_engine import TaskType, dispatcher
from app.services.scenario_service import HISTORY_SCENES, SCENARIO_PRESETS, scenario_service


# 场景预设（历史区间）—— 兼容旧字段名
SCENE_PRESETS = HISTORY_SCENES


# ============================================================
# ★ v3.6.3 情景专属推演指令（SCENARIO_PLAYBOOK）
#
# 虎哥反馈：「各个场景的推演结果应该是不同的，现在非常趋同」
#
# 真根因：提示词里只给了「情景概率列表」，LLM 每次都写成同一套
#   「区间复盘 + 通用纪律」的话术 —— 因为没有任何东西要求它
#   **按不同情景换判断口径**。
#
# 修法：每个情景给一段专属的「该情景下要重点推演什么」，
#   强制 LLM 的结论里出现**该情景特有的**判断与操作。
# ============================================================
SCENARIO_PLAYBOOK: Dict[str, str] = {
    "macro_recovery": (
        "重点推演：信用扩张下的顺周期弹性 —— 该情景里应关注本标的的**经营杠杆**"
        "（营收增长如何放大到利润），是否属于顺周期受益品种。"
        "操作上强调「可以加仓但要分批」，以及涨多了别追。"
    ),
    "liquidity_crisis": (
        "重点推演：杠杆去化期的**防守性** —— 该情景里应评估本标的的流动性属性"
        "（机构持仓占比高？融资盘重？），最容易犯的错是「死扛等反弹」。"
        "操作上必须给出「先减后加」的纪律和明确的止损位。"
    ),
    "policy_turn": (
        "重点推演：政策预期差 —— 该情景里应关注本标的**是否真的在政策受益范围内**"
        "（是概念沾边还是实质受益），最容易犯的错是「炒预期不兑现」。"
        "操作上强调「预期兑现前减仓、兑现后再买」。"
    ),
    "export_shock": (
        "重点推演：外需塌方 —— 该情景里应关注本标的**海外收入占比**与客户集中度，"
        "汇率与关税的冲击路径。最容易犯的错是「用国内复苏逻辑套海外敞口标的」。"
        "操作上强调「按外需敏感度决定仓位上限」。"
    ),
    "fx_shock": (
        "重点推演：汇率异动 —— 该情景里应关注本标的**汇兑损益敞口**"
        "（出口收汇还是进口付汇），最易犯的错是「忽略汇兑侵蚀毛利」。"
        "操作上强调「汇率不利时先降仓」，并给出汇率敏感性阈值。"
    ),
    "geopolitics": (
        "重点推演：地缘冲突 —— 该情景里应关注本标的的**供应链/客户所在地缘风险**"
        "（是否在受影响区域、是否有替代方案），最容易犯的错是「赌事件快速缓和」。"
        "操作上强调「事件未明朗前不加仓，已有的先降低集中度」。"
    ),
    "cyclic_boom": (
        "重点推演：周期上行 —— 该情景里应关注本标的的**产能利用率与库存周期位置**，"
        "最容易犯的错是「在周期高点按成长股估值买」。"
        "操作上强调「景气高点分批兑现、留底仓」。"
    ),
    "demand_surge": (
        "重点推演：需求爆发 —— 该情景里应关注本标的**能否吃下增量**"
        "（产能够不够、渠道接不接受），最容易犯的错是「把一次性订单当成长性」。"
        "操作上强调「看订单落地情况决定加仓节奏」。"
    ),
    "tech_breakthrough": (
        "重点推演：技术突破 —— 该情景里应关注本标的**是否真在这条技术路线上**"
        "（有没有实质产品/专利），最容易犯的错是「蹭概念」。"
        "操作上强调「区分真受益与映射炒作」。"
    ),
    "capacity_expand": (
        "重点推演：产能扩张 —— 该情景里应关注本标的**是扩产方还是被扩产挤压方**"
        "（上游受益、中游毛利被挤），最容易犯的错是「看到扩产就当利好」。"
        "操作上必须区分自己在产业链的位置。"
    ),
    "raw_material_cost": (
        "重点推演：原材料涨价 —— 该情景里应关注**成本传导能力**"
        "（能不能提价、提价滞后多久），最容易犯的错是「毛利率还能维持」。"
        "操作上必须给出「成本上行期看提价能力的选股逻辑」。"
    ),
    "competition_intensify": (
        "重点推演：竞争加剧 —— 该情景里应关注本标的的**份额与费用率变化**，"
        "最容易犯的错是「用过去的毛利率线性外推」。"
        "操作上强调「看份额拐点，份额丢了就换人」。"
    ),
    "regulatory_shift": (
        "重点推演：监管变化 —— 该情景里应关注本标的**受监管的具体条款影响**"
        "（是准入、成本还是价格管制），最容易犯的错是「以为利好出尽是利空」。"
        "操作上强调「按条款落地节奏调整，不抢跑也不躺平」。"
    ),
    "credit_event": (
        "重点推演：信用事件 —— 该情景里应关注**交易对手与应收账款的信用风险**，"
        "最容易犯的错是「以为只是一家小公司出事」。"
        "操作上必须给出「排查自身敞口」的动作清单。"
    ),
    "ai_chain": (
        "重点推演：AI 算力传导 —— 该情景里应沿产业链定位本标的到底在**哪一级**"
        "（芯片/设备/材料/算力/应用），最容易犯的错是「把应用端当算力弹性」。"
        "操作上按传导级数给出弹性排序和兑现时点。"
    ),
    "consumption_boom": (
        "重点推演：消费刺激 —— 该情景里应关注本标的**终端动销与渠道库存**"
        "（是真实sell-out还是渠道压货），最容易犯的错是「把渠道进货当终端需求」。"
        "操作上强调「看动销数据验证，不看报表想象」。"
    ),
}


# ============================================================
# ★ v3.6.3 情景 → 收益预期/风险偏好映射
#
# 关键洞察：**同一只票、同一段历史，数字是固定的** ——
#   如果只把数字丢给 LLM，不管情景怎么选，结论必然趋同。
#   所以要让「情景」真正改变推演输入：
#     · 预期收益区间（不同情景给出不同的目标空间）
#     · 风险偏好（防守情景 → 更严的止损与更低的仓位上限）
#     · 情景下的重点观察指标
#   这样 LLM 拿到的输入本身就不同，结论自然不同。
# ============================================================
SCENARIO_OUTLOOK: Dict[str, Dict[str, Any]] = {
    "macro_recovery":      {"ret": (8, 25),  "dd": 12, "pos": 25, "focus": "社融/PMI/顺周期弹性"},
    "liquidity_crisis":    {"ret": (-30, -12),"dd": 30, "pos": 8,  "focus": "融资余额/质押/北向"},
    "policy_turn":         {"ret": (5, 22),  "dd": 16, "pos": 20, "focus": "政策落地/受益范围"},
    "export_shock":        {"ret": (-25, -8),"dd": 26, "pos": 10, "focus": "海外收入占比/关税"},
    "fx_shock":            {"ret": (-15, 3), "dd": 20, "pos": 12, "focus": "汇兑敞口/毛利率"},
    "geopolitics":         {"ret": (-22, -5),"dd": 24, "pos": 10, "focus": "供应链/客户地域"},
    "cyclic_boom":         {"ret": (15, 40), "dd": 18, "pos": 18, "focus": "产能利用率/库存"},
    "demand_surge":        {"ret": (12, 35), "dd": 15, "pos": 22, "focus": "订单/产能/渠道"},
    "tech_breakthrough":   {"ret": (18, 45), "dd": 25, "pos": 20, "focus": "技术路线/产品落地"},
    "capacity_expand":     {"ret": (-12, 8), "dd": 18, "pos": 12, "focus": "自己在产业链哪一级"},
    "raw_material_cost":   {"ret": (-18, 2), "dd": 20, "pos": 12, "focus": "成本传导/提价能力"},
    "competition_intensify":{"ret": (-20, 0), "dd": 22, "pos": 10, "focus": "份额/费用率"},
    "regulatory_shift":    {"ret": (-10, 12), "dd": 20, "pos": 12, "focus": "受哪条条款影响"},
    "credit_event":        {"ret": (-28, -10),"dd": 28, "pos": 8,  "focus": "交易对手/应收敞口"},
    "ai_chain":            {"ret": (10, 40), "dd": 28, "pos": 18, "focus": "产业链位置/兑现时点"},
    "consumption_boom":    {"ret": (10, 30), "dd": 16, "pos": 20, "focus": "终端动销/渠道库存"},
}


class BacktestService:
    """历史推演服务"""

    def __init__(self):
        self._market_service = None

    async def _get_market_service(self):
        if self._market_service is None:
            from app.services.market_service import MarketService
            self._market_service = MarketService()
        return self._market_service

    async def replay(
        self,
        stock_code: str,
        start_date: str,
        end_date: str,
        scene: Optional[str] = None,
        use_llm: bool = True,
        scenario: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        回放历史行情并生成情景推演结论

        Args:
            stock_code: 股票代码
            start_date: 起始日期 YYYY-MM-DD
            end_date: 结束日期 YYYY-MM-DD
            scene: 历史区间场景预设标识（2015/2020/2024/2018）
            use_llm: 是否调用 LLM 生成情景结论
            scenario: 情景类型 key（v2.6，默认取概率最大者）

        Returns:
            推演结果字典（含 scenarios 概率、chain 产业链、selected_scenario）
        """
        market_service = await self._get_market_service()

        # 1. 拉取区间历史行情
        history = await market_service.get_history_quotes(
            stock_code=stock_code,
            start_date=start_date,
            end_date=end_date,
            limit=1000,
        )

        # 2. 行情 + 行业 + 新闻（v2.6）
        quote = await market_service.get_quote(stock_code)
        industry = None
        try:
            from app.services.industry_service import industry_service
            industry = await industry_service.get_industry(stock_code)
        except Exception:
            pass

        news_ctx = await self._gather_news(stock_code, (quote or {}).get("stock_name"), industry)
        indicators = self._compute_indicators(history)

        if not history:
            return {
                "stock_code": stock_code,
                "stock_name": (quote or {}).get("stock_name"),
                "industry": industry,
                "start_date": start_date,
                "end_date": end_date,
                "scene": scene,
                "period_return": 0,
                "period_high": 0,
                "period_low": 0,
                "max_drawdown": 0,
                "llm_conclusion": "未取到该区间的历史行情数据，无法生成推演结论。",
                "key_points": [],
                "data_points": 0,
                "scenarios": [],
                "selected_scenario": None,
                "chain": {},
                "news": news_ctx,
            }

        # 3. 计算量化指标
        metrics = self._compute_metrics(history)

        # 4. 场景上下文
        scene_info = SCENE_PRESETS.get(scene or "", {})
        scene_name = scene_info.get("name", "自定义区间")
        scene_context = scene_info.get("context", "")

        # 5. 生成关键节点
        key_points = self._extract_key_points(history)

        # 6. v2.6：情景概率 + 产业链传导
        merged_news = list(news_ctx.get("stock_news") or [])
        for d in news_ctx.get("daily") or []:
            for it in (d.get("items") or [])[:25]:
                merged_news.append({
                    "title": it.get("title", ""),
                    "content": it.get("content", ""),
                    "date": d.get("date", ""),
                    "media": "董通日报",
                })

        themes = []
        try:
            from app.services.news_service import themes_for_keywords, themes_for_industry
            themes = [h["theme"] for h in themes_for_keywords(
                [n.get("title", "") for n in merged_news])]
            for t in themes_for_industry(industry):
                if t not in themes:
                    themes.append(t)
        except Exception:
            themes = []

        scenarios = await scenario_service.score_scenarios(
            merged_news, industry, indicators, themes
        )
        chain = await scenario_service.build_chain(merged_news, industry)

        # 默认选最大概率的情景
        selected = next(
            (s for s in scenarios if s["key"] == scenario),
            scenarios[0] if scenarios else None,
        )

        # 7. LLM 情景推演
        llm_conclusion = ""
        if use_llm:
            llm_conclusion = await self._llm_conclusion(
                stock_code=stock_code,
                metrics=metrics,
                scene_name=scene_name,
                scene_context=scene_context,
                key_points=key_points,
                start_date=start_date,
                end_date=end_date,
                selected=selected,
                scenarios=scenarios,
                chain=chain,
                news_ctx=news_ctx,
                industry=industry,
            )

        return {
            "stock_code": stock_code,
            "stock_name": (quote or {}).get("stock_name"),
            "industry": industry,
            "start_date": start_date,
            "end_date": end_date,
            "scene": scene,
            "scene_name": scene_name,
            "scene_context": scene_context,
            "data_points": len(history),
            **metrics,
            "key_points": key_points,
            "llm_conclusion": llm_conclusion,
            "scenarios": scenarios,
            "selected_scenario": selected,
            # ★ v3.6.3 把该情景的「预期与纪律」一并返回，前端直接展示
            #   （不同情景下预期收益/容忍回撤/仓位上限/重点指标都不同 → 结论不趋同）
            "scenario_outlook": (SCENARIO_OUTLOOK.get((selected or {}).get("key") or "") or None),
            "chain": chain,
            "news": news_ctx,
            "price_series": [
                {"date": str(h.get("timestamp", "")), "close": h["close"]}
                for h in history
            ],
        }

    async def _gather_news(
        self, stock_code: str, name: Optional[str], industry: Optional[str]
    ) -> Dict[str, Any]:
        """抓取新闻上下文（个股新闻 + 董通日报）"""
        try:
            from app.services.news_service import news_service
            ctx = await news_service.gather(stock_code, name, industry, with_daily=True)
            return {
                "stock_news": ctx.get("stock_news", [])[:8],
                "daily": ctx.get("daily", []),
                "daily_brief": self._format_daily(ctx.get("daily", [])),
                "total": ctx.get("total", 0),
            }
        except Exception as e:
            print(f"[Backtest] 新闻抓取失败: {e}")
            return {"stock_news": [], "daily": [], "daily_brief": "", "total": 0}

    @staticmethod
    def _format_daily(daily: List[Dict[str, Any]]) -> str:
        lines = []
        for d in daily[:2]:
            items = d.get("items") or []
            titles = [it.get("title", "") for it in items[:6] if it.get("title")]
            if titles:
                lines.append(f"[{d.get('date', '')}] " + "；".join(titles))
        return "\n".join(lines)

    @staticmethod
    def _compute_indicators(history: List[Dict[str, Any]]) -> Dict[str, Any]:
        """从历史行情算几个用于情景打分的指标"""
        closes = [h["close"] for h in history if h.get("close")]
        if len(closes) < 5:
            return {}
        rets = [
            (closes[i] - closes[i - 1]) / closes[i - 1]
            for i in range(1, len(closes)) if closes[i - 1] > 0
        ]
        vol = 0.0
        if len(rets) > 1:
            mean = sum(rets) / len(rets)
            var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
            vol = round(var ** 0.5 * (252 ** 0.5) * 100, 2)
        # 趋势判断：区间前 1/3 与后 1/3 的均值对比
        third = max(1, len(closes) // 3)
        early = sum(closes[:third]) / third
        late = sum(closes[-third:]) / third
        trend = "震荡整理"
        if late > early * 1.08:
            trend = "上行趋势"
        elif late < early * 0.92:
            trend = "下行趋势"
        return {"trend": trend, "volatility_annual": vol, "sample": len(closes)}

    def _compute_metrics(self, history: List[Dict[str, Any]]) -> Dict[str, Any]:
        """计算区间收益、最高/最低价、最大回撤"""
        closes = [h["close"] for h in history if h.get("close")]
        if not closes:
            return {
                "period_return": 0,
                "period_high": 0,
                "period_low": 0,
                "max_drawdown": 0,
                "start_close": 0,
                "end_close": 0,
                "volatility": 0,
            }

        start_close = closes[0]
        end_close = closes[-1]
        period_high = max(closes)
        period_low = min(closes)

        period_return = round((end_close - start_close) / start_close * 100, 2) if start_close else 0

        # 最大回撤
        peak = closes[0]
        max_dd = 0.0
        for c in closes:
            if c > peak:
                peak = c
            if peak > 0:
                dd = (peak - c) / peak * 100
                if dd > max_dd:
                    max_dd = dd

        # 年化波动率
        rets = [
            (closes[i] - closes[i - 1]) / closes[i - 1]
            for i in range(1, len(closes))
            if closes[i - 1] > 0
        ]
        volatility = 0.0
        if len(rets) > 1:
            mean = sum(rets) / len(rets)
            var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
            volatility = round(var ** 0.5 * (252 ** 0.5) * 100, 2)

        return {
            "period_return": period_return,
            "period_high": round(period_high, 2),
            "period_low": round(period_low, 2),
            "max_drawdown": round(max_dd, 2),
            "start_close": round(start_close, 2),
            "end_close": round(end_close, 2),
            "volatility": volatility,
        }

    def _extract_key_points(self, history: List[Dict[str, Any]]) -> List[str]:
        """提取区间内的关键节点（单日涨跌幅 Top3 + 极值）"""
        points: List[str] = []
        if len(history) < 2:
            return points

        # 最大单日涨幅 / 跌幅
        moves = []
        for i in range(1, len(history)):
            prev = history[i - 1]["close"]
            curr = history[i]["close"]
            if prev > 0:
                pct_change = (curr - prev) / prev * 100
                date = str(history[i].get("timestamp", ""))[:10]
                moves.append((pct_change, date, curr))
        if not moves:
            return points

        moves.sort(key=lambda x: x[0])
        worst = moves[0]
        best = moves[-1]
        points.append(f"最大单日跌幅 {worst[0]:.2f}%（{worst[1]}，收于 {worst[2]:.2f}）")
        points.append(f"最大单日涨幅 {best[0]:.2f}%（{best[1]}，收于 {best[2]:.2f}）")

        # 累计跌幅最大的3天
        for pct_change, date, close in moves[:3]:
            points.append(f"连续下跌段 {date} 收 {close:.2f}（{pct_change:.2f}%）")
        return points

    async def _llm_conclusion(
        self,
        stock_code: str,
        metrics: Dict[str, Any],
        scene_name: str,
        scene_context: str,
        key_points: List[str],
        start_date: str,
        end_date: str,
        selected: Optional[Dict[str, Any]] = None,
        scenarios: Optional[List[Dict[str, Any]]] = None,
        chain: Optional[Dict[str, Any]] = None,
        news_ctx: Optional[Dict[str, Any]] = None,
        industry: Optional[str] = None,
    ) -> str:
        """调用 LLM 生成情景推演结论（历史推演优先走在线深度引擎）"""
        # 情景概率文本
        # ★ v3.6.3 关键修复（虎哥反馈「各场景推演结果非常趋同」）：
        #   ① 用户选的情景必须**排第一**且一定出现在文本里（原来只给 top5，选中的常被漏掉）
        #   ② 明确写出「这是用户指定的推演情景」，避免 LLM 跑去分析最大概率那个
        #   ③ 给出该情景专属的推演要求（见 SCENARIO_PLAYBOOK），让不同情景产出不同结论
        scenario_text = ""
        if scenarios:
            ordered = list(scenarios)
            if selected and selected.get("key"):
                ordered.sort(key=lambda s: 0 if s.get("key") == selected.get("key") else 1)
            top = [s for s in ordered if s.get("matched")][:5] or ordered[:5]
            if selected and selected.get("key") and not any(
                s.get("key") == selected.get("key") for s in top
            ):
                top = [selected] + top[:4]
            scenario_text = "【情景概率（结合新闻打分）】\n"
            for s in top:
                hits = "、".join(s.get("hits") or [])[:50]
                mark = "★本次推演指定情景 " if (selected and s.get("key") == selected.get("key")) else ""
                scenario_text += (
                    f"  {mark}{s['name']}：{s['probability']}%（{s['category']}·{s['horizon']}）"
                    + (f" 命中信号：{hits}" if hits else "")
                    + f"\n    {s['desc']}\n"
                    + f"    观测指标：{'、'.join(s.get('indicators') or [])[:80]}\n"
                )

        # 产业链文本
        chain_text = ""
        if chain and chain.get("themes"):
            chain_text = f"【产业链传导判断】{chain.get('summary', '')}\n"
            for n in (chain.get("nodes") or []):
                if n.get("kind") == "cost_driver":
                    continue
                chain_text += (
                    f"  L{n.get('level')} {n.get('theme')}[{n.get('direction')}] "
                    f"受益环节：{'、'.join((n.get('upstream') or [])[:4])}｜"
                    f"受影响环节：{'、'.join((n.get('downstream') or [])[:4])}\n"
                )
            cost_nodes = [n for n in (chain.get("nodes") or []) if n.get("kind") == "cost_driver"]
            if cost_nodes:
                chain_text += "  ⚠ 成本冲击：" + "、".join(
                    n.get("label", "") for n in cost_nodes[:5]) + " 涨价会挤压中游毛利率\n"

        # 新闻文本
        news_text = ""
        if news_ctx:
            stock_news = news_ctx.get("stock_news") or []
            if stock_news:
                news_text = "【公司新闻】\n" + "\n".join(
                    f"  {n.get('date', '')[:10]} {n.get('title', '')}" for n in stock_news[:5]
                ) + "\n"
            brief = news_ctx.get("daily_brief") or ""
            if brief:
                news_text += "【市场要闻】\n" + brief + "\n"

        sel_text = ""
        playbook = ""
        outlook_text = ""
        if selected:
            key = selected.get("key") or ""
            # ★ 情景专属推演指令 —— 这是让「不同情景 → 不同结论」的关键
            playbook = SCENARIO_PLAYBOOK.get(key, "")
            # ★ 情景化的收益预期与仓位纪律 —— 让输入本身就不同（数字层面也不同）
            oc = SCENARIO_OUTLOOK.get(key)
            if oc:
                lo, hi = oc["ret"]
                outlook_text = (
                    f"【本情景下的预期与纪律】\n"
                    f"  预期区间收益: {lo}% ~ {hi}%（本情景假设下的推演目标，非历史实际）\n"
                    f"  可接受最大回撤: {oc['dd']}%（超过即视为情景判断有误）\n"
                    f"  单票仓位上限: {oc['pos']}%\n"
                    f"  本情景重点观察指标: {oc['focus']}\n"
                )
            sel_text = (
                f"【本次推演的情景】{selected['name']}（{selected['probability']}%）\n"
                f"  情景说明：{selected['desc']}\n"
                f"  驱动因子：{'、'.join(selected.get('drivers') or [])}\n"
                f"  观测指标：{'、'.join(selected.get('indicators') or [])}\n"
            )
            if playbook:
                sel_text += f"  本情景专属推演要求：{playbook}\n"

        prompt = f"""请扮演经历过多轮牛熊的资深买方基金经理，对以下标的做情景推演。

【标的】{stock_code}（{industry or '未分类行业'}）
【区间】{start_date} ~ {end_date}
【历史场景】{scene_name}
【市场背景】{scene_context or '无特别背景'}

【区间量化指标】
  区间涨跌: {metrics.get('period_return')}%
  区间最高: {metrics.get('period_high')}  区间最低: {metrics.get('period_low')}
  最大回撤: {metrics.get('max_drawdown')}%
  期初收盘: {metrics.get('start_close')}  期末收盘: {metrics.get('end_close')}
  年化波动率: {metrics.get('volatility')}%
  关键节点: {'; '.join(key_points[:4]) or '无'}

{sel_text}{outlook_text}{scenario_text}{chain_text}{news_text}
【推演要求】
1. ★★ **本次推演的情景是【{selected['name'] if selected else '默认情景'}】**，全文必须围绕这个情景展开，
   不要写成"通用复盘"，不要去分析概率最大的那个情景。
   不同情景的结论必须**明显不同**（不同的判断、不同的操作、不同的风险点）。
2. 站在当时的信息环境里，说明一个理性投资者在这个情景下会怎么做
3. 指出该区间里最容易犯的错误（追高/割肉/死扛），要**针对本情景**
4. 给出如果今天重仓该标的，应该设置什么样的止损与仓位纪律
5. 必须结合上面的【产业链传导判断】说明成本端冲击对毛利率的影响（不要只讲利好）
6. 若【情景概率】中另有概率更高的情景，你要指出"若该情景发生，策略要如何调整"
7. ★ 必须**引用【本情景下的预期与纪律】里的数字**（预期收益区间、最大回撤容忍度、仓位上限），
   并说明历史区间实际走势与该情景预期的偏离 —— 这部分因情景不同而不同
8. 结论控制在 400 字以内，分段写，不要罗列套话

直接输出推演结论正文（不要 JSON，不要 markdown 标记）。"""

        result = await dispatcher.generate(
            prompt=prompt,
            task_type=TaskType.HISTORY_REPLAY,
            temperature=0.4,
            max_tokens=1400,
        )

        if result["success"] and result["text"].strip():
            engine_tag = "本地 Qwen3.6-35B" if result["engine"] == "local" else "在线 MiniMax M3"
            return f"[{engine_tag}] {result['text'].strip()}"

        return (
            "LLM 引擎当前不可用，以下为纯量化视角的区间复盘：\n"
            f"- 区间涨跌 {metrics.get('period_return')}%，最大回撤 {metrics.get('max_drawdown')}%\n"
            f"- 期初 {metrics.get('start_close')} → 期末 {metrics.get('end_close')}\n"
            + (f"- 当前默认情景：{selected['name']}（{selected['probability']}%）\n"
               if selected else "")
            + (f"- 产业链主线：{'、'.join(chain.get('themes') or [])}\n" if chain and chain.get("themes") else "")
            + "- 建议：以区间波动率反推止损位，单票仓位不超过 20%，"
            "在回撤超过 20% 时无条件减仓"
        )
