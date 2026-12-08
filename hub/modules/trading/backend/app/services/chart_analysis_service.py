"""
图表技术分析服务（v2.6.1）

定位：**分析师看图的工作台**
    分析室 = 看图 → 这只票现在是什么形态、处在什么位置、支撑阻力在哪、有没有背离

与深度研判的分工：
    分析室（图表工作台）—— 不调 LLM，秒级返回，纯技术面深度分析
    深度研判（投研中枢）  —— 调 LLM，新闻 + 财报 + 估值 + 产业链

提供比 `/analysis/technical` 更细的图表分析：
    1. 多周期均线（MA5/10/20/60/120/250）
    2. 支撑阻力位（自动识别近期高低点、均线支撑、成交密集区）
    3. 形态识别（双底/双顶/头肩/三角形/旗形/突破/破位）
    4. 背离检测（MACD / RSI 与价格背离）
    5. 量价关系（价升量增 / 价升量缩 / 价跌量增 / 价跌量缩）
    6. 布林带位置、KDJ、威廉指标、CCI、OBV
    7. 关键位置表（当前价距各支撑阻力位的百分比）
"""

from typing import Any, Dict, List, Optional, Tuple

from app.services.deep_analysis_service import DeepAnalysisService


class ChartAnalysisService:
    """图表技术分析"""

    def __init__(self):
        self._deep = DeepAnalysisService()
        self._market = None

    async def _get_market_service(self):
        if self._market is None:
            from app.services.market_service import MarketService
            self._market = MarketService()
        return self._market

    async def analyze(
        self, stock_code: str, period_days: int = 250
    ) -> Optional[Dict[str, Any]]:
        """完整图表技术分析"""
        market = await self._get_market_service()
        quote = await market.get_quote(stock_code)
        history = await market.get_history_quotes(stock_code, limit=period_days)
        if not history:
            return None

        closes = [h["close"] for h in history]
        highs = [h.get("high") or h["close"] for h in history]
        lows = [h.get("low") or h["close"] for h in history]
        vols = [h.get("volume") or 0 for h in history]
        dates = [str(h.get("timestamp", ""))[:10] for h in history]

        cur = (quote or {}).get("close") or closes[-1]

        # ① 多周期均线
        mas = {f"ma{n}": (round(sum(closes[-n:]) / n, 3) if len(closes) >= n else None)
               for n in (5, 10, 20, 30, 60, 120, 250)}

        # ② 核心指标（复用深度研判的指标计算，保证口径一致）
        indicators = self._deep._compute_indicators(history, quote)

        # ③ 支撑阻力
        support_resistance = self._detect_support_resistance(closes, highs, lows, mas, cur)

        # ④ 形态识别
        patterns = self._detect_patterns(closes, highs, lows, vols, mas)

        # ⑤ 背离检测
        divergence = self._detect_divergence(closes, history)

        # ⑥ 量价关系
        volume_price = self._analyze_volume_price(closes, vols, indicators)

        # ⑦ 补充指标
        extra = self._compute_extra_indicators(closes, highs, lows, vols, cur)

        # ⑧ 位置评估（当前价在区间中的位置）
        position = self._analyze_position(cur, closes, highs, lows, mas)

        # ⑨ 交易参考（支撑阻力汇总）
        key_levels = self._key_levels(support_resistance, mas, cur)

        # ⑩ 图表数据（复用深研判的图表构造）
        dim_scores, _ = self._deep._score_dimensions(indicators, history, quote)
        charts = self._deep._build_charts(history, indicators, dim_scores, key_levels)

        # ⑪ 技术面 7 维评分（驾驶舱雷达）
        tech_scores = self._tech_scores(
            indicators, mas, patterns, divergence, volume_price, position
        )

        return {
            "stock_code": stock_code,
            "stock_name": (quote or {}).get("stock_name"),
            "quote": quote,
            "industry": None,
            "data_points": len(history),
            "period_days": period_days,
            "indicators": {**indicators, **mas, **extra},
            "moving_averages": mas,
            "support_resistance": support_resistance,
            "key_levels": key_levels,
            "patterns": patterns,
            "divergence": divergence,
            "volume_price": volume_price,
            "position": position,
            "tech_scores": tech_scores,
            "tech_verdict": self._tech_verdict(tech_scores, indicators, position, key_levels),
            "charts": charts,
            "dimension_scores": dim_scores,
            "date_range": {"start": dates[0] if dates else "", "end": dates[-1] if dates else ""},
        }

    # ==================== 支撑阻力 ====================
    @staticmethod
    def _detect_support_resistance(
        closes: List[float], highs: List[float], lows: List[float],
        mas: Dict[str, Optional[float]], cur: float
    ) -> Dict[str, Any]:
        """
        自动识别支撑与阻力

        方法：
            1. 近期摆动高低点（局部极值聚类）
            2. 整数关口（如 100 / 500 / 1000 的整数倍）
            3. 均线支撑/压力
            4. 区间高低点
        """
        supports: List[Dict[str, Any]] = []
        resistances: List[Dict[str, Any]] = []

        # ① 局部极值（左右各 5 根）
        win = 5
        pivots_high: List[Tuple[int, float]] = []
        pivots_low: List[Tuple[int, float]] = []
        for i in range(win, len(closes) - win):
            window_h = highs[i - win:i + win + 1]
            window_l = lows[i - win:i + win + 1]
            if highs[i] == max(window_h) and window_h.count(highs[i]) == 1:
                pivots_high.append((i, highs[i]))
            if lows[i] == min(window_l) and window_l.count(lows[i]) == 1:
                pivots_low.append((i, lows[i]))

        # 聚类（±2% 内视为同一价位）
        def _cluster(points: List[Tuple[int, float]]) -> List[Dict[str, Any]]:
            if not points:
                return []
            points = sorted(points, key=lambda x: -x[1])
            groups: List[List[Tuple[int, float]]] = []
            for idx, price in points:
                placed = False
                for g in groups:
                    ref = g[0][1]
                    if abs(price - ref) / max(ref, 0.01) <= 0.02:
                        g.append((idx, price))
                        placed = True
                        break
                if not placed:
                    groups.append([(idx, price)])
            out = []
            for g in groups:
                prices = [p for _, p in g]
                touches = len(g)
                out.append({
                    "price": round(sum(prices) / len(prices), 3),
                    "touches": touches,
                    "last_index": max(i for i, _ in g),
                    "strength": min(3, touches),
                })
            return sorted(out, key=lambda x: -x["strength"])

        res_pivots = [x for x in _cluster(pivots_high) if x["price"] > cur]
        sup_pivots = [x for x in _cluster(pivots_low) if x["price"] < cur]

        for p in res_pivots[:4]:
            resistances.append({
                "price": p["price"], "type": "摆动高点", "touches": p["touches"],
                "strength": p["strength"], "distance_pct": round((p["price"] / cur - 1) * 100, 2) if cur else None,
            })
        for p in sup_pivots[:4]:
            supports.append({
                "price": p["price"], "type": "摆动低点", "touches": p["touches"],
                "strength": p["strength"], "distance_pct": round((cur / p["price"] - 1) * 100, 2) if p["price"] else None,
            })

        # ② 均线支撑压力
        for name, label in (("ma5", "MA5"), ("ma10", "MA10"), ("ma20", "MA20"),
                            ("ma60", "MA60"), ("ma120", "MA120"), ("ma250", "MA250")):
            v = mas.get(name)
            if not v:
                continue
            item = {
                "price": v, "type": f"{label} 均线", "touches": 0, "strength": 2,
                "distance_pct": round((cur / v - 1) * 100, 2) if v else None,
            }
            if v < cur:
                supports.append(item)
            else:
                resistances.append(item)

        # ③ 整数关口
        if cur > 0:
            for mult in (10, 50, 100, 500, 1000):
                step = cur / mult
                base = round(cur / step) * step
                for cand in (base - step, base + step):
                    if cand <= 0:
                        continue
                    dist = abs(cand / cur - 1) * 100
                    if dist > 0.3 and dist < 6:
                        item = {
                            "price": round(cand, 2), "type": "整数关口",
                            "touches": 0, "strength": 1,
                            "distance_pct": round((cand / cur - 1) * 100, 2),
                        }
                        (resistances if cand > cur else supports).append(item)

        # ④ 区间高低
        if highs:
            hi = max(highs); lo = min(lows)
            resistances.append({
                "price": round(hi, 3), "type": "区间最高", "touches": 0, "strength": 3,
                "distance_pct": round((hi / cur - 1) * 100, 2) if cur else None,
            })
            supports.append({
                "price": round(lo, 3), "type": "区间最低", "touches": 0, "strength": 3,
                "distance_pct": round((cur / lo - 1) * 100, 2) if lo else None,
            })

        supports.sort(key=lambda x: abs(x["distance_pct"] or 999))
        resistances.sort(key=lambda x: abs(x["distance_pct"] or 999))
        return {
            "supports": supports[:6],
            "resistances": resistances[:6],
            "nearest_support": supports[0] if supports else None,
            "nearest_resistance": resistances[0] if resistances else None,
        }

    # ==================== 形态识别 ====================
    @staticmethod
    def _detect_patterns(
        closes: List[float], highs: List[float], lows: List[float],
        vols: List[float], mas: Dict[str, Optional[float]]
    ) -> List[Dict[str, Any]]:
        """常见 K 线形态识别"""
        out: List[Dict[str, Any]] = []
        n = len(closes)
        if n < 30:
            return out

        # ① 均线多头/空头排列
        ma5, ma10, ma20, ma60 = (mas.get(k) for k in ("ma5", "ma10", "ma20", "ma60"))
        if all(x is not None for x in (ma5, ma10, ma20, ma60)):
            if ma5 > ma10 > ma20 > ma60:
                out.append({"name": "均线多头排列", "bias": "看多", "desc": "MA5>MA10>MA20>MA60，短中期趋势向上",
                            "strength": "强"})
            elif ma5 < ma10 < ma20 < ma60:
                out.append({"name": "均线空头排列", "bias": "看空", "desc": "MA5<MA10<MA20<MA60，短中期趋势向下",
                            "strength": "强"})
            else:
                out.append({"name": "均线纠缠", "bias": "中性", "desc": "均线交织，方向未明，等待突破",
                            "strength": "中"})

        # ② 双底 / 双顶
        seg = closes[-60:] if n >= 60 else closes
        seg_l = lows[-60:] if n >= 60 else lows
        seg_h = highs[-60:] if n >= 60 else highs
        if len(seg_l) >= 40:
            mid = len(seg_l) // 2
            l1, l2 = min(seg_l[:mid]), min(seg_l[mid:])
            h1, h2 = max(seg_h[:mid]), max(seg_h[mid:])
            if l1 > 0 and abs(l1 - l2) / max(l1, l2) < 0.03:
                out.append({"name": "双底形态", "bias": "看多",
                            "desc": f"两个低点 {l1:.2f} / {l2:.2f} 基本持平，颈线 {max(seg_h[mid:]):.2f} 突破可确认反转",
                            "strength": "中"})
            if h1 > 0 and abs(h1 - h2) / max(h1, h2) < 0.03:
                out.append({"name": "双顶形态", "bias": "看空",
                            "desc": f"两个高点 {h1:.2f} / {h2:.2f} 基本持平，跌破 {min(seg_l[mid:]):.2f} 确认反转",
                            "strength": "中"})

        # ③ 突破 / 破位（近 20 日新高/新低）
        recent_h = max(highs[-20:]) if n >= 20 else max(highs)
        recent_l = min(lows[-20:]) if n >= 20 else min(lows)
        cur = closes[-1]
        if cur >= recent_h - 1e-6:
            out.append({"name": "突破 20 日新高", "bias": "看多",
                        "desc": f"收盘 {cur:.2f} 站上 20 日高点 {recent_h:.2f}，趋势转强",
                        "strength": "强"})
        if cur <= recent_l + 1e-6:
            out.append({"name": "跌破 20 日新低", "bias": "看空",
                        "desc": f"收盘 {cur:.2f} 跌破 20 日低点 {recent_l:.2f}，趋势转弱",
                        "strength": "强"})

        # ④ 头肩顶 / 头肩底
        if len(seg_l) >= 50:
            third = len(seg_l) // 3
            l1, l2, l3 = min(seg_l[:third]), min(seg_l[third:2 * third]), min(seg_l[2 * third:])
            if l2 < l1 and l2 < l3 and abs(l1 - l3) / max(l1, l3) < 0.08:
                out.append({"name": "头肩底形态", "bias": "看多",
                            "desc": f"中间低点 {l2:.2f} 低于两侧 {l1:.2f}/{l3:.2f}，突破颈线可确认",
                            "strength": "中"})
            h1, h2, h3 = max(seg_h[:third]), max(seg_h[third:2 * third]), max(seg_h[2 * third:])
            if h2 > h1 and h2 > h3 and abs(h1 - h3) / max(h1, h3) < 0.08:
                out.append({"name": "头肩顶形态", "bias": "看空",
                            "desc": f"中间高点 {h2:.2f} 高于两侧 {h1:.2f}/{h3:.2f}，跌破颈线确认",
                            "strength": "中"})

        # ⑤ 缩量整理 / 放量突破（配合量能）
        if n >= 20 and vols[-1] > 0:
            avg_v = sum(vols[-20:-1]) / max(1, len(vols[-20:-1]))
            vr = vols[-1] / avg_v if avg_v else 1
            if vr >= 1.8:
                out.append({"name": "放量", "bias": "中性",
                            "desc": f"今日量能是 20 日均量的 {vr:.2f} 倍，放量需结合方向判断",
                            "strength": "强"})
            elif vr <= 0.6:
                out.append({"name": "缩量", "bias": "中性",
                            "desc": f"今日量能仅为 20 日均量的 {vr:.2f} 倍，缩量整理待变盘",
                            "strength": "中"})

        # ⑥ 连续涨跌
        up_streak = 0
        for i in range(len(closes) - 1, 0, -1):
            if closes[i] > closes[i - 1]:
                up_streak += 1
            else:
                break
        down_streak = 0
        for i in range(len(closes) - 1, 0, -1):
            if closes[i] < closes[i - 1]:
                down_streak += 1
            else:
                break
        if up_streak >= 4:
            out.append({"name": f"连涨 {up_streak} 日", "bias": "看多",
                        "desc": f"连续 {up_streak} 个交易日收涨，短期动能强但超买风险上升",
                        "strength": "强"})
        if down_streak >= 4:
            out.append({"name": f"连跌 {down_streak} 日", "bias": "看空",
                        "desc": f"连续 {down_streak} 个交易日收跌，弱势明显，注意超跌反弹",
                        "strength": "强"})

        return out

    # ==================== 背离检测 ====================
    @staticmethod
    def _detect_divergence(closes: List[float], history: List[Dict[str, Any]]) -> Dict[str, Any]:
        """MACD / RSI 与价格背离"""
        out: Dict[str, Any] = {}
        if len(closes) < 60:
            return {"macd": None, "rsi": None, "summary": "样本不足，无法判断背离"}

        # MACD 序列
        def _ema(vals: List[float], n: int) -> List[float]:
            k = 2 / (n + 1)
            ema = [vals[0]]
            for v in vals[1:]:
                ema.append(v * k + ema[-1] * (1 - k))
            return ema

        ema12 = _ema(closes, 12)
        ema26 = _ema(closes, 26)
        dif = [a - b for a, b in zip(ema12, ema26)]
        dea = _ema(dif, 9)
        hist = [(a - b) * 2 for a, b in zip(dif, dea)]
        # 与 closes 对齐（EMA 序列与原序列等长，此处做防御性裁剪）
        length = min(len(hist), len(closes))
        hist = hist[-length:]
        closes_aligned = closes[-length:]

        def _check(series: List[float], label: str) -> Optional[Dict[str, Any]]:
            # 找两个显著的峰/谷
            win = 15
            peaks: List[Tuple[int, float]] = []
            troughs: List[Tuple[int, float]] = []
            for i in range(win, len(series) - win):
                w = series[i - win:i + win + 1]
                if series[i] == max(w) and w.count(series[i]) == 1:
                    peaks.append((i, series[i]))
                if series[i] == min(w) and w.count(series[i]) == 1:
                    troughs.append((i, series[i]))
            if len(peaks) >= 2:
                (p1, _), (p2, _) = peaks[-2], peaks[-1]
                c1, c2 = closes_aligned[p1], closes_aligned[p2]
                if c2 > c1 and series[p2] < series[p1]:
                    return {"type": "顶背离", "direction": "看空",
                            "desc": f"价格新高（{c1:.2f}→{c2:.2f}）但 {label} 走低（{series[p1]:.2f}→{series[p2]:.2f}）",
                            "warn": True}
                if c2 < c1 and series[p2] > series[p1]:
                    return {"type": "底背离", "direction": "看多",
                            "desc": f"价格新低（{c1:.2f}→{c2:.2f}）但 {label} 抬高（{series[p1]:.2f}→{series[p2]:.2f}）",
                            "warn": False}
            if len(troughs) >= 2:
                (t1, _), (t2, _) = troughs[-2], troughs[-1]
                c1, c2 = closes_aligned[t1], closes_aligned[t2]
                if c2 < c1 and series[t2] > series[t1]:
                    return {"type": "底背离", "direction": "看多",
                            "desc": f"价格新低（{c1:.2f}→{c2:.2f}）但 {label} 抬高（{series[t1]:.2f}→{series[t2]:.2f}）",
                            "warn": False}
                if c2 > c1 and series[t2] < series[t1]:
                    return {"type": "顶背离", "direction": "看空",
                            "desc": f"价格新高（{c1:.2f}→{c2:.2f}）但 {label} 走低（{series[t1]:.2f}→{series[t2]:.2f}）",
                            "warn": True}
            return None

        macd_div = _check(hist, "MACD 柱")
        out["macd"] = macd_div
        out["summary"] = macd_div["desc"] if macd_div else "未检测到明显 MACD 背离"
        return out

    # ==================== 量价关系 ====================
    @staticmethod
    def _analyze_volume_price(
        closes: List[float], vols: List[float], indicators: Dict[str, Any]
    ) -> Dict[str, Any]:
        """量价配合度分析"""
        if len(closes) < 20 or not vols[-1]:
            return {"state": "数据不足", "desc": "样本不足", "ratio": None}

        avg_v5 = sum(vols[-5:]) / 5
        avg_v20 = sum(vols[-20:]) / 20 if len(vols) >= 20 else avg_v5
        ratio5 = vols[-1] / avg_v5 if avg_v5 else 1
        ratio20 = vols[-1] / avg_v20 if avg_v20 else 1

        price_chg = (closes[-1] / closes[-2] - 1) * 100 if len(closes) >= 2 else 0
        price_5d = (closes[-1] / closes[-6] - 1) * 100 if len(closes) >= 6 else 0

        if price_chg > 0.3 and ratio5 > 1.2:
            state, desc = "价升量增", "量价配合良好，上涨有资金支撑"
        elif price_chg > 0.3 and ratio5 < 0.8:
            state, desc = "价升量缩", "上涨缩量，动能不足，追高需谨慎"
        elif price_chg < -0.3 and ratio5 > 1.2:
            state, desc = "价跌量增", "放量下跌，抛压沉重，注意风险"
        elif price_chg < -0.3 and ratio5 < 0.8:
            state, desc = "价跌量缩", "缩量回调，抛压不重，可观察支撑"
        else:
            state, desc = "量价平稳", "多空力量均衡"

        return {
            "state": state,
            "desc": desc,
            "ratio": round(ratio5, 2),
            "ratio20": round(ratio20, 2),
            "price_chg": round(price_chg, 2),
            "price_5d": round(price_5d, 2),
            "vol_state": indicators.get("volume_state"),
        }

    # ==================== 补充指标 ====================
    @staticmethod
    def _compute_extra_indicators(
        closes: List[float], highs: List[float], lows: List[float],
        vols: List[float], cur: float
    ) -> Dict[str, Any]:
        """KDJ / 威廉 / CCI / OBV / 乖离率"""
        out: Dict[str, Any] = {}
        n = len(closes)
        if n < 20:
            return out

        # KDJ (9,3,3)
        k = d = 50.0
        for i in range(max(0, n - 60), n):
            start = max(0, i - 8)
            hh = max(highs[start:i + 1])
            ll = min(lows[start:i + 1])
            rsv = ((closes[i] - ll) / (hh - ll) * 100) if hh > ll else 50
            k = (2 * k + rsv) / 3
            d = (2 * d + k) / 3
        out["kdj_k"] = round(k, 2)
        out["kdj_d"] = round(d, 2)
        out["kdj_j"] = round(3 * k - 2 * d, 2)

        # 威廉指标 %R (14)
        if n >= 14:
            hh = max(highs[-14:]); ll = min(lows[-14:])
            out["williams_r"] = round((hh - closes[-1]) / (hh - ll) * -100, 2) if hh > ll else -50

        # CCI (14)
        if n >= 14:
            tp = [(highs[i] + lows[i] + closes[i]) / 3 for i in range(n - 14, n)]
            ma = sum(tp) / 14
            md = sum(abs(x - ma) for x in tp) / 14
            out["cci14"] = round((tp[-1] - ma) / (0.015 * md), 2) if md else 0

        # OBV
        obv = 0
        for i in range(1, n):
            if closes[i] > closes[i - 1]:
                obv += vols[i]
            elif closes[i] < closes[i - 1]:
                obv -= vols[i]
        out["obv"] = obv

        # 乖离率（BIAS）
        for n_days in (6, 12, 24):
            if n >= n_days:
                ma = sum(closes[-n_days:]) / n_days
                out[f"bias{n_days}"] = round((closes[-1] / ma - 1) * 100, 2) if ma else 0

        return out

    # ==================== 位置评估 ====================
    @staticmethod
    def _analyze_position(
        cur: float, closes: List[float], highs: List[float], lows: List[float],
        mas: Dict[str, Optional[float]]
    ) -> Dict[str, Any]:
        """当前价在区间中的位置"""
        hi = max(highs); lo = min(lows)
        rng = hi - lo
        pos_pct = (cur - lo) / rng * 100 if rng > 0 else 50
        # 近 60 日位置
        h60 = max(highs[-60:]) if len(highs) >= 60 else hi
        l60 = min(lows[-60:]) if len(lows) >= 60 else lo
        r60 = h60 - l60
        pos60 = (cur - l60) / r60 * 100 if r60 > 0 else 50

        zone = "区间中位"
        if pos_pct >= 80:
            zone = "区间高位（注意超买）"
        elif pos_pct >= 60:
            zone = "区间偏上"
        elif pos_pct <= 20:
            zone = "区间低位（关注超跌机会）"
        elif pos_pct <= 40:
            zone = "区间偏下"

        above = [k for k, v in mas.items() if v and cur > v]
        below = [k for k, v in mas.items() if v and cur < v]

        return {
            "position_pct": round(pos_pct, 1),
            "position_60d_pct": round(pos60, 1),
            "zone": zone,
            "period_high": round(hi, 3),
            "period_low": round(lo, 3),
            "above_ma": above,
            "below_ma": below,
            "desc": f"当前价 {cur:.2f} 处于区间 {pos_pct:.0f}% 分位（{zone}）",
        }

    # ==================== 技术面 7 维评分 ====================
    def _tech_verdict(
        self,
        tech_scores: List[Dict[str, Any]],
        indicators: Dict[str, Any],
        position: Dict[str, Any],
        key_levels: Dict[str, Any] = None,
    ) -> Dict[str, Any]:
        """
        技术面总评（v3.4）

        虎哥反馈：驾驶舱「技术面速览」只有 7 维雷达，看不出总分与该怎么做。
        这里给一个：
            · 总分（0-100 加权）
            · 等级（强/偏强/中性/偏弱/弱）
            · 总建议操作（加仓/持有/观望/减仓/清仓）
            · 关键依据（最强维度 + 最弱维度）
            · 操作纪律（建议仓位、止损参考、观察要点）
        """
        if not tech_scores:
            return {}

        # 权重：趋势与动量最重要（决定方向），位置与波动次之（决定空间与风险）
        weights = {
            "trend": 0.22, "momentum": 0.20, "position": 0.14, "volume_price": 0.16,
            "pattern": 0.10, "divergence": 0.10, "volatility": 0.08,
        }
        total_w = sum(weights.get(s.get("key"), 0.08) for s in tech_scores) or 1.0
        raw = sum(
            float(s.get("score") or 0) * weights.get(s.get("key"), 0.08)
            for s in tech_scores
        )
        score = round(raw / total_w * 10, 1)          # 0-100
        if score > 100:
            score = 100.0

        # 等级 + 建议操作
        if score >= 75:
            grade, action = "强", "可积极买入 / 加仓"
        elif score >= 62:
            grade, action = "偏强", "可分批建仓 / 持有"
        elif score >= 45:
            grade, action = "中性", "观望为主，等待方向明确"
        elif score >= 32:
            grade, action = "偏弱", "逢反弹减仓，不加仓"
        else:
            grade, action = "弱", "规避或清仓离场"

        # 最强 / 最弱维度
        ordered = sorted(tech_scores, key=lambda s: float(s.get("score") or 0), reverse=True)
        best = ordered[0]
        worst = ordered[-1]
        basis = {
            k: v.get("basis") for k, v in
            {s.get("key"): s for s in tech_scores}.items() if v.get("basis")
        }

        # 操作纪律
        cur = position.get("current_price") or indicators.get("close")
        # ★ 支撑/压力在 key_levels 里（support.price / resistance.price）
        kl = key_levels or position.get("key_levels") or {}
        support = kl.get("support") or {}
        resistance = kl.get("resistance") or {}
        support_px = support.get("price") if isinstance(support, dict) else support
        resistance_px = resistance.get("price") if isinstance(resistance, dict) else resistance
        # ATR 字段名是 atr（不是 atr14）
        atr = indicators.get("atr") or indicators.get("atr14")

        # 建议仓位：分数越高仓位越重
        pos_pct = round(min(80, max(0, (score - 40) * 1.5)), 0)
        stop_loss = ""
        if cur and atr:
            # 2 倍 ATR 止损
            stop_loss = f"{max(0, float(cur) - 2 * float(atr)):.2f}"
        elif support_px:
            stop_loss = f"{float(support_px) * 0.98:.2f}"

        key_levels = []
        if support_px:
            key_levels.append(f"支撑 {float(support_px):.2f}")
        if resistance_px:
            key_levels.append(f"压力 {float(resistance_px):.2f}")

        return {
            "score": score,
            "grade": grade,
            "action": action,
            "position_pct": pos_pct,
            "stop_loss": stop_loss,
            "key_levels": key_levels,
            "best": {"key": best.get("key"), "label": best.get("label"),
                     "score": best.get("score"), "basis": best.get("basis")},
            "worst": {"key": worst.get("key"), "label": worst.get("label"),
                      "score": worst.get("score"), "basis": worst.get("basis")},
            "basis": basis,
            "summary": (
                f"技术面总分 {score:.0f}/100（{grade}）→ {action}。"
                f"最强：{best.get('label')} {best.get('score')}；"
                f"最弱：{worst.get('label')} {worst.get('score')}。"
            ),
        }

    def _tech_scores(
        self,
        indicators: Dict[str, Any],
        mas: Dict[str, Optional[float]],
        patterns: List[Dict[str, Any]],
        divergence: Dict[str, Any],
        volume_price: Dict[str, Any],
        position: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """
        基于真实技术指标打 7 维技术面分（0-10），驱动驾驶舱雷达图

        维度：趋势 / 动量 / 位置 / 量价 / 形态 / 背离 / 波动
        每维返回 {key, label, score, basis}
        """
        out: List[Dict[str, Any]] = []

        def add(key: str, label: str, score: float, basis: str) -> None:
            out.append({
                "key": key, "label": label,
                "score": round(max(0.0, min(10.0, score)), 1),
                "basis": basis,
            })

        # ① 趋势：均线排列 + 趋势方向
        align = str(indicators.get("ma_alignment") or "")
        trend = str(indicators.get("trend") or "")
        s = 5.0
        if "多头" in align:
            s += 2.4
        elif "空头" in align:
            s -= 2.4
        elif "纠缠" in align or "交叉" in align:
            s += 0.4
        if "上升" in trend or "上涨" in trend or "多头" in trend:
            s += 1.6
        elif "下降" in trend or "下跌" in trend or "空头" in trend:
            s -= 1.6
        add("trend", "趋势", s, f"{align or '排列未知'} · {trend or '方向未知'}")

        # ② 动量：RSI 区间 + MACD 柱
        rsi = indicators.get("rsi14")
        hist = indicators.get("macd_hist")
        s = 5.0
        rsi_txt = "RSI 缺失"
        if rsi is not None:
            rsi = float(rsi)
            rsi_txt = f"RSI14 {rsi:.1f}"
            if 45 <= rsi <= 68:
                s += 1.8
            elif 30 <= rsi < 45:
                s += 0.9
            elif 68 < rsi <= 78:
                s -= 0.8
            elif rsi > 78:
                s -= 1.9
            else:
                s -= 0.9
        macd_txt = ""
        if hist is not None:
            hist = float(hist)
            macd_txt = f" · MACD柱 {hist:+.3f}"
            s += 1.2 if hist > 0 else -1.2
        add("momentum", "动量", s, rsi_txt + macd_txt)

        # ③ 位置：区间分位（30-70 最舒适）
        pct = position.get("position_pct")
        s = 5.0
        pos_txt = str(position.get("desc") or "位置未知")
        if pct is not None:
            pct = float(pct)
            if 30 <= pct <= 70:
                s += 2.0
            elif 70 < pct <= 85:
                s += 0.3
            elif pct > 85:
                s -= 1.4
            elif 15 <= pct < 30:
                s += 0.5
            else:
                s -= 1.2
        add("position", "位置", s, pos_txt)

        # ④ 量价
        state = str(volume_price.get("state") or "")
        s = 5.0
        if "价升量增" in state:
            s += 3.0
        elif "价跌量缩" in state:
            s += 1.4
        elif "价升量缩" in state:
            s -= 1.2
        elif "价跌量增" in state:
            s -= 3.0
        add("volume_price", "量价", s, str(volume_price.get("desc") or "量价关系不明"))

        # ⑤ 形态
        bull = sum(1 for p in patterns if p.get("bias") == "看多")
        bear = sum(1 for p in patterns if p.get("bias") == "看空")
        s = 5.0 + (bull - bear) * 1.5
        names = "、".join(p.get("name", "") for p in patterns[:3]) or "未识别到显著形态"
        add("pattern", "形态", s, names)

        # ⑥ 背离
        dtype = str(divergence.get("type") or "")
        s = 5.0
        if "底背离" in dtype:
            s += 3.2
        elif "顶背离" in dtype:
            s -= 3.2
        add("divergence", "背离", s, str(divergence.get("summary") or "未检测到明显背离"))

        # ⑦ 波动：ATR% 适中最佳，过高过低都扣
        atr_pct = indicators.get("atr_pct")
        s = 5.0
        atr_txt = "ATR 缺失"
        if atr_pct is not None:
            atr_pct = float(atr_pct)
            atr_txt = f"ATR {atr_pct:.2f}%"
            if 1.5 <= atr_pct <= 4.0:
                s += 2.0
            elif 4.0 < atr_pct <= 6.0:
                s += 0.4
            elif atr_pct > 6.0:
                s -= 1.6
            elif atr_pct < 1.5:
                s -= 0.8
        add("volatility", "波动", s, atr_txt)

        return out

    # ==================== 关键位置汇总 ====================
    @staticmethod
    def _key_levels(
        sr: Dict[str, Any], mas: Dict[str, Optional[float]], cur: float
    ) -> Dict[str, Any]:
        """汇总最近支撑与压力，供前端一键展示"""
        sup = sr.get("nearest_support")
        res = sr.get("nearest_resistance")
        risk = None
        reward = None
        if sup and res and cur:
            risk = round((cur - sup["price"]) / cur * 100, 2)
            reward = round((res["price"] - cur) / cur * 100, 2)
        return {
            "support": sup,
            "resistance": res,
            "risk_pct": risk,
            "reward_pct": reward,
            "rr_ratio": round(reward / risk, 2) if risk and reward and risk > 0 else None,
            "suggestion": (
                f"最近支撑 {sup['price']}（-{risk}%），最近压力 {res['price']}（+{reward}%）"
                if sup and res else "关键位置待确认"
            ),
        }


chart_analysis_service = ChartAnalysisService()
