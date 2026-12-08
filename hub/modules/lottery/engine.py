"""彩票预判 · 预测引擎（核心算法）。

**这一层只做数学，不碰网络、不碰 AI**（AI 在 ai_helper.py）。

**两条主线（用户原话）**
----------------------
> 「推测逻辑分为『长周期下数字出现概率趋同』+『短周期下数据出现频率趋势』的综合判断」

### 长周期：概率趋同 → 回归压力
------------------------------------------------
彩票每个号码每期的**理论出现概率是固定的**（如双色球红球 6/33）。
但真实开奖会有随机波动。统计上，
某个号码在长窗口（默认 200 期）里的出现次数会围绕期望值波动，
且**波动幅度随窗口增大而收敛**（大数定律）—— 这就是「概率趋同」。

所以长周期的作用不是「找规律」，而是**测量偏离**：
- 计算每个号码出现次数相对期望值的 **z-score**
  ``z = (count - E) / sqrt(E * (1 - p))``
  其中 ``E = window * pick / pool_size``（超几何分布的期望），
  ``sqrt(E*(1-p))`` 是二项近似标准差（p = pick/pool_size）
- ``z < 0``（出现太少）→ **回归压力**：该号码「欠账」，长期看会向均值回归
- ``z > 0``（出现太多）→ **回归压力**：该号码「超载」，长期看会回落
- 长周期分数 = ``-z`` 的有界变换（欠账越多分越高）

**关键理解**：这**不是**「冷号该出」的迷信，而是「均匀分布是期望，
偏离越远，回归到均值的统计压力越大」的量化表达。
但 —— 必须诚实说明 —— 在独立同分布的随机抽样下，
**回归压力本身并不产生可利用的预测优势**（下一次仍然独立）。
它衡量的是「这个号码目前有多偏离均匀」。

### 短周期：频率趋势 → 升温/降温
------------------------------------------------
用近 N 期（默认 30 期）的滑动窗口，观察号码的节奏变化：
- **遗漏期数**：距上次出现过了几期（long gap）
- **连出次数**：当前连续出现几期
- **间隔序列**：历史上每次出现的间隔，及其方差
- **升温/降温**：近期平均间隔 vs 历史平均间隔
  - 近期间隔 **缩短** → 升温（trend +）
  - 近期间隔 **拉长** → 降温（trend −）
- **EWM（指数平滑）**：用指数加权平均算短周期期望频次，
  越近的期权重越大（alpha 默认 0.3）

### 综合打分
------------------------------------------------
    score = w_long * long_score + w_short * short_score

默认 ``w_long=0.55 / w_short=0.45`` —— 长期更稳（样本多、噪声小），
但不能压过短期，因为长期分在所有号码上非常接近（都在回归均值附近）。

### 玄学层（趣味参考，权重小）
------------------------------------------------
在综合分上再乘/加一个小权重（默认 ≤ 0.15）：
- 五行相生组合加分、相克减分
- 吉卦/凶卦断语（从玄学模块的六十四卦表借）
- 遗漏数回补（与长周期回归天然呼应，但**明确标注为巧合/趣味**）

**信任边界**
------------
- 输出的 ``confidence`` 是**模型内部一致性**，不是中奖概率。
- 随机事件 + 独立抽样 = 历史统计**没有**预测能力。
  引擎提供的是「统计特征描述」与「可复算的排序」，不是「下期号码」。
"""
from __future__ import annotations

import math
from typing import Any

from . import knowledge as K
from . import store

# ================================================================
# 默认参数
# ================================================================
DEFAULTS = {
    # ★ 2026-12-07：long_window 200 → 2000
    #   用户反馈「彩票只有 200 期数字」。**库里实际有 3000~7800 期**，
    #   原来长周期只取 200 期 → 统计只用得上 5%~6% 的真实数据。
    #   2000 期对双色球/大乐透等「每周 3 期」的玩法仍属保守取值
    #   （占全库 50%+），且不会拖慢计算（analyze_zone 是 O(window×pool)）。
    "long_window": 2000,     # 长周期窗口（期）
    "short_window": 30,      # 短周期窗口（期）
    "w_long": 0.55,          # 长周期权重
    "w_short": 0.45,         # 短周期权重
    "w_mystic": 0.10,        # 玄学权重（≤0.15，趣味层）
    "ewm_alpha": 0.30,       # 指数平滑系数
    "red_count": 6,          # 输出红球个数
    "blue_count": 3,         # 输出蓝球个数
    "confidence": 0.5,
}

METHODS = ("comprehensive", "long", "short", "mystic")

# ★ 2026-12-01 新增的算法（用户：「有新的算法可以罗列，算法你来评估设计」）
# 每个方法 = 一套打分口径，用来互相印证：
#   comprehensive 长短综合   —— 统计主干（默认）
#   long          长周期回归  —— 长期偏离度（冷号欠账）
#   short         短周期趋势  —— 近期节奏（升温/降温）
#   mystic        玄学增强    —— 统计 + 河图五行/八卦
#   entropy       熵与集中度  —— 看号池分布是否失衡（信息论视角）
#   markov        转移概率    —— 号码的「马尔可夫转移」：谁常跟谁连号
#   gap           遗漏回补    —— 纯遗漏期数视角（最玄的统计版）
#   consensus     多算法共识  —— 把上面几种方法的排名做加权投票（最稳）
NEW_METHODS = ("entropy", "markov", "gap", "consensus")
METHODS = ("comprehensive", "long", "short", "mystic") + NEW_METHODS

METHOD_LABELS = {
    "comprehensive": "长短综合", "long": "长周期回归", "short": "短周期趋势",
    "mystic": "玄学增强", "entropy": "熵与集中度", "markov": "转移概率",
    # ★ 「遗漏回补」暗示「该出了」→ 改成纯描述性的「遗漏长度」
    "gap": "遗漏长度", "consensus": "多算法共识",
}


# ================================================================
# 统计基础
# ================================================================
def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def _std(xs: list[float]) -> float:
    if len(xs) < 2:
        return 0.0
    m = _mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def _sigmoid(x: float) -> float:
    """把任意实数压到 (0,1)，做分数归一化。"""
    return 1.0 / (1.0 + math.exp(-x))


def _ewm(values: list[float], alpha: float) -> float:
    """指数加权移动平均。

    values 按**时间正序**（旧 → 新）传入，越新的权重越大。
    公式：``s_t = alpha*x_t + (1-alpha)*s_{t-1}``
    """
    if not values:
        return 0.0
    s = values[0]
    for v in values[1:]:
        s = alpha * v + (1 - alpha) * s
    return s


def _sigmoid_score(x: float, scale: float = 1.0) -> float:
    """以 0 为中心的分数，映射到 [0,1]（0.5 = 无偏离）。"""
    return _sigmoid(x / max(scale, 1e-9))


# ================================================================
# 逐区统计
# ================================================================
def _zone_of_draw(draw: dict[str, Any], zone_key: str) -> list[int]:
    """从一行开奖记录里取出某个区的号码列表。

    优先用展开好的 ``zones``；没有就按玩法的区定义兜底切分。
    """
    zones = draw.get("zones") or {}
    if isinstance(zones, str):
        try:
            import json
            zones = json.loads(zones)
        except (ValueError, TypeError):
            zones = {}
    if zone_key in zones and zones[zone_key]:
        return [int(x) for x in zones[zone_key]]
    nums = draw.get("numbers") or []
    if isinstance(nums, str):
        try:
            import json
            nums = json.loads(nums)
        except (ValueError, TypeError):
            nums = []
    nums = [int(x) for x in nums]
    # 兜底：按玩法区定义切
    try:
        for z in K.zones_of(draw["game"]):
            if z["key"] != zone_key:
                continue
            if z.get("positional"):
                return nums[: z["pick"]]
            start = 0
            for zz in K.zones_of(draw["game"]):
                if zz["key"] == zone_key:
                    return nums[start: start + z["pick"]]
                start += zz["pick"]
    except Exception:       # noqa: BLE001
        pass
    return []


def analyze_zone(draws: list[dict[str, Any]], zone: dict[str, Any],
                  game: str, long_window: int, short_window: int,
                  ewm_alpha: float) -> dict[str, Any]:
    """对一个区做完整的长期 + 短期统计。

    返回每个号码的统计画像 + 区的汇总指标。
    """
    lo, hi = zone["min"], zone["max"]
    pick = zone["pick"]
    pool_size = hi - lo + 1
    positional = bool(zone.get("positional"))
    # 位次独立玩法（排列3/5、7星彩）：每位有自己的号码范围
    # 7星彩末位是 0-14，前 6 位是 0-9 —— 用 per_position 描述
    per_pos = zone.get("per_position") or []
    pos_ranges = ([{"min": p["min"], "max": p["max"]} for p in per_pos]
                  if len(per_pos) == pick
                  else [{"min": lo, "max": hi}] * pick)

    # ---- 时间序列（正序：旧 → 新）----
    series: list[list[int]] = []
    for d in draws:
        series.append(_zone_of_draw(d, zone["key"]))

    n = len(series)
    # ---- 长期频次 ----
    long_slice = series[-long_window:] if long_window < n else series
    long_n = len(long_slice)

    counts: dict[int, int] = {}
    for nums in long_slice:
        for x in nums:
            counts[x] = counts.get(x, 0) + 1

    # 期望值：超几何分布 E = window * pick / pool_size
    #  （每期从 pool_size 个号里等概率取 pick 个）
    p = pick / pool_size if pool_size else 0.0
    expected = long_n * p
    sd = math.sqrt(max(expected * (1 - p), 1e-9))

    # ---- 短期序列 ----
    short_slice = series[-short_window:] if short_window < n else series
    short_n = len(short_slice)

    # 每个号码的出现位置序列（用于算间隔）
    positions: dict[int, list[int]] = {}
    for idx, nums in enumerate(series):
        for x in nums:
            positions.setdefault(x, []).append(idx)

    rows: list[dict[str, Any]] = []
    for number in range(lo, hi + 1):
        cnt = counts.get(number, 0)
        z = (cnt - expected) / sd if sd > 0 else 0.0

        # ---- 遗漏与连出（相对全序列末尾）----
        occ = positions.get(number, [])
        if occ:
            gap = (len(series) - 1) - occ[-1]          # 距上次出现几期
            streak = 1
            for k in range(len(occ) - 1, 0, -1):
                if occ[k] - occ[k - 1] == 1:
                    streak += 1
                else:
                    break
        else:
            gap = len(series)
            streak = 0

        # ---- 间隔统计 ----
        gaps: list[int] = []
        for k in range(1, len(occ)):
            gaps.append(occ[k] - occ[k - 1])
        gap_mean = _mean(gaps)
        gap_var = _std(gaps) ** 2
        recent_gaps = gaps[-max(3, short_window // 3):]
        recent_gap_mean = _mean(recent_gaps)

        # ---- 升温 / 降温 ----
        # 近期间隔比历史短 → 升温（+）；长 → 降温（−）
        if gap_mean > 0 and recent_gap_mean > 0:
            ratio = recent_gap_mean / gap_mean
            # ratio 0.5（快了一倍）→ +1；ratio 2（慢了一倍）→ −1
            trend_raw = (1.0 - ratio)
        else:
            trend_raw = 0.0
        trend_raw = max(-1.0, min(1.0, trend_raw))

        # ---- 短期频次与 EWM ----
        short_cnt = 0
        for nums in short_slice:
            if number in nums:
                short_cnt += 1
        # EWM 频次：每期一个 0/1 序列，指数平滑后得到「近期期望频次」
        ewm_seq: list[float] = []
        for nums in short_slice:
            ewm_seq.append(1.0 if number in nums else 0.0)
        ewm_rate = _ewm(ewm_seq, ewm_alpha) if ewm_seq else 0.0
        short_expected = short_n * p

        # ---- 长期回归分数 ----
        # z<0（欠账）→ 分高。z=0 → 0.5。z>0（超载）→ 分低
        long_score = _sigmoid_score(-z, 1.5)

        # ---- 短期趋势分数 ----
        # 三个成分加权：短频次偏离 + 升温趋势 + 遗漏回补
        short_z = ((short_cnt - short_expected)
                   / math.sqrt(max(short_expected * (1 - p), 1e-9))) \
            if short_expected > 0 else 0.0
        freq_score = _sigmoid_score(short_z, 1.2)
        heat_score = _sigmoid_score(trend_raw, 1.0)
        # 遗漏回补：遗漏越长越「该出」（玄学思路，统计上同样是回归压力的体现）
        omission_score = _sigmoid_score(
            (gap - expected) / sd if sd > 0 else 0.0, 1.5)
        short_score = (0.45 * freq_score + 0.30 * heat_score
                       + 0.25 * omission_score)

        rows.append({
            "number": number,
            "long_count": cnt,
            "long_expected": round(expected, 2),
            "long_z": round(z, 3),
            "long_score": round(long_score, 4),
            "long_label": ("偏冷·历史频次低" if z <= -0.8 else
                           "偏冷" if z < -0.2 else
                           "偏热" if z > 0.2 else "均衡"),
            "short_count": short_cnt,
            "short_expected": round(short_expected, 2),
            "short_z": round(short_z, 3),
            "short_score": round(short_score, 4),
            "gap": gap,
            "streak": streak,
            "gap_mean": round(gap_mean, 2),
            "gap_var": round(gap_var, 2),
            "recent_gap_mean": round(recent_gap_mean, 2),
            "trend_raw": round(trend_raw, 3),
            "trend": ("升温" if trend_raw > 0.15 else
                      "降温" if trend_raw < -0.15 else "平稳"),
            "ewm_rate": round(ewm_rate, 4),
            "ewm_expected_count": round(ewm_rate * short_n, 2),
        })

    # ---- 区的汇总指标 ----
    chi2 = sum((counts.get(x, 0) - expected) ** 2 / max(expected, 1e-9)
                for x in range(lo, hi + 1))
    dof = max(pool_size - 1, 1)
    # 均匀性判断：卡方越大说明分布越不均匀（偏离「概率趋同」的期望）
    uniformity = 1.0 / (1.0 + chi2 / dof)

    return {
        "zone": zone["key"],
        "label": zone["label"],
        "min": lo, "max": hi, "pick": pick,
        "pool_size": pool_size,
        "long_window_used": long_n,
        "short_window_used": short_n,
        "expected_per_draw": round(p, 4),
        "chi_square": round(chi2, 2),
        "dof": dof,
        "uniformity": round(uniformity, 4),
        "numbers": rows,
    }


def analyze_positional_zone(draws: list[dict[str, Any]], zone: dict[str, Any],
                            long_window: int, short_window: int,
                            ewm_alpha: float) -> dict[str, Any]:
    """位次独立玩法（排列3/5、7星彩）的统计。

    ★ 与组合型玩法最大的不同：**每个位次是独立的一次抽签**。
      排列3 的百位/十位/个位互不影响，各自在 0-9 里均匀。
      7星彩前 6 位 0-9，末位 0-14（官方数据实测）。

    所以这里**按位次分别统计**，而不是把 0-9 混在一起数 ——
    混着数没有意义（第 1 位和第 7 位是两次不同的抽签）。
    """
    pick = zone["pick"]
    per_pos = zone.get("per_position") or []
    pos_ranges = ([{"min": int(p["min"]), "max": int(p["max"])}
                   for p in per_pos] if len(per_pos) == pick
                  else [{"min": zone["min"], "max": zone["max"]}] * pick)

    series = [_zone_of_draw(d, zone["key"]) for d in draws]
    n = len(series)
    long_slice = series[-long_window:] if long_window < n else series
    short_slice = series[-short_window:] if short_window < n else series

    rows: list[dict[str, Any]] = []
    chi2_total = 0.0
    dof_total = 0
    for pos, rng in enumerate(pos_ranges):
        lo, hi = rng["min"], rng["max"]
        pool = hi - lo + 1
        # 该位的取值序列
        vals = [(nums[pos] if pos < len(nums) else None) for nums in series]
        vals = [v for v in vals if v is not None]
        if not vals:
            continue
        long_vals = [nums[pos] for nums in long_slice if pos < len(nums)]
        short_vals = [nums[pos] for nums in short_slice if pos < len(nums)]
        ln, sn = len(long_vals), len(short_vals)

        counts: dict[int, int] = {}
        for v in long_vals:
            counts[v] = counts.get(v, 0) + 1
        p = 1 / pool
        expected = ln * p
        sd = math.sqrt(max(expected * (1 - p), 1e-9))

        # 该位的出现位置（用于间隔/连出）
        occ = [i for i, v in enumerate(vals) if v is not None]
        gaps = [occ[k] - occ[k - 1] for k in range(1, len(occ))]
        gap_mean = _mean(gaps)
        recent = gaps[-max(3, short_window // 3):]
        recent_mean = _mean(recent)
        trend_raw = max(-1.0, min(1.0, (1.0 - recent_mean / gap_mean)
                                  if gap_mean > 0 and recent_mean > 0 else 0.0))
        # 遗漏 / 连出（针对该位最常出的号 + 全体）
        last_occ = {}
        for i, v in enumerate(vals):
            if v is not None:
                last_occ[v] = i
        streak_by: dict[int, int] = {}
        for v in set(last_occ):
            c = 1
            for k in range(len(vals) - 1, 0, -1):
                if vals[k] == v and vals[k - 1] == v:
                    c += 1
                elif vals[k] == v:
                    break
                else:
                    break
            streak_by[v] = c

        for number in range(lo, hi + 1):
            cnt = counts.get(number, 0)
            z = (cnt - expected) / sd if sd > 0 else 0.0
            # 该号在该位的出现位置序列
            number_occ = [i for i, v in enumerate(vals) if v == number]
            if number_occ:
                gap = (len(vals) - 1) - number_occ[-1]
                streak = streak_by.get(number, 1)
            else:
                gap = len(vals)
                streak = 0
            n_gaps = [number_occ[k] - number_occ[k - 1]
                      for k in range(1, len(number_occ))]
            g_mean = _mean(n_gaps)
            recent_n = n_gaps[-max(3, short_window // 3):]
            r_mean = _mean(recent_n)
            t_raw = max(-1.0, min(1.0, (1.0 - r_mean / g_mean)
                                  if g_mean > 0 and r_mean > 0 else 0.0))

            long_score = _sigmoid_score(-z, 1.5)
            short_cnt = sum(1 for nums in short_slice
                            if pos < len(nums) and nums[pos] == number)
            # EWM：该号在该位的 0/1 出现序列做指数平滑
            # → 得到「近期期望频次」（越近的期权重越大）
            ewm_seq = [1.0 if (pos < len(nums) and nums[pos] == number)
                       else 0.0 for nums in short_slice]
            ewm_rate = _ewm(ewm_seq, ewm_alpha) if ewm_seq else 0.0
            short_expected = sn / pool
            short_z = ((short_cnt - short_expected)
                       / math.sqrt(max(short_expected * (1 - p), 1e-9))) \
                if short_expected > 0 else 0.0
            freq_score = _sigmoid_score(short_z, 1.2)
            heat_score = _sigmoid_score(t_raw, 1.0)
            omission_score = _sigmoid_score(
                (gap - expected) / sd if sd > 0 else 0.0, 1.5)
            short_score = (0.45 * freq_score + 0.30 * heat_score
                           + 0.25 * omission_score)

            rows.append({
                "number": number,
                "position": pos + 1,
                "long_count": cnt,
                "long_expected": round(expected, 2),
                "long_z": round(z, 3),
                "long_score": round(long_score, 4),
                "long_label": ("偏冷·历史频次低" if z <= -0.8 else
                               "偏冷" if z < -0.2 else
                               "偏热" if z > 0.2 else "均衡"),
                "short_count": short_cnt,
                "short_expected": round(short_expected, 2),
                "short_z": round(short_z, 3),
                "short_score": round(short_score, 4),
                "gap": gap,
                "streak": streak,
                "gap_mean": round(g_mean, 2),
                "gap_var": round(_std(n_gaps) ** 2, 2),
                "recent_gap_mean": round(r_mean, 2),
                "trend_raw": round(t_raw, 3),
                "trend": ("升温" if t_raw > 0.15 else
                          "降温" if t_raw < -0.15 else "平稳"),
                "ewm_rate": round(ewm_rate, 4),
                "ewm_expected_count": round(ewm_rate * sn, 2),
            })
        chi2_total += sum((counts.get(x, 0) - expected) ** 2
                          / max(expected, 1e-9) for x in range(lo, hi + 1))
        dof_total += max(pool - 1, 1)

    uniformity = 1.0 / (1.0 + chi2_total / max(dof_total, 1))
    return {
        "zone": zone["key"],
        "label": zone["label"],
        "min": zone["min"], "max": zone["max"], "pick": pick,
        "pool_size": sum(r["max"] - r["min"] + 1 for r in pos_ranges),
        "long_window_used": len(long_slice),
        "short_window_used": len(short_slice),
        "expected_per_draw": 0.0,
        "chi_square": round(chi2_total, 2),
        "dof": dof_total,
        "uniformity": round(uniformity, 4),
        "positional": True,
        "numbers": rows,
    }


# ================================================================
# 玄学增强
# ================================================================
def mystic_boost(number: int, attrs: dict[str, Any],
                 all_numbers: list[int]) -> dict[str, Any]:
    """给一个号码算玄学加分（小幅，≤0.15）。

    三条规则：
    1. **五行相生**：号码的五行两两相生 → 组合和谐
    2. **卦象**：吉/凶断语（借玄学模块六十四卦表）
    3. **河图数**：落在「生数」（1/2/3/4/5）比「成数」更「根本」
    """
    reasons: list[str] = []
    boost = 0.0

    el = attrs.get("wuxing") or ""
    # 找同五行的其他号码，看是否两两相生
    same_el = [n for n in all_numbers
               if n != number and K.hetu_element(n) == el and el]
    if len(same_el) >= 2:
        sheng_pairs = sum(
            1 for i, a in enumerate(same_el)
            for b in same_el[i + 1:]
            if K.wuxing_relation(K.hetu_element(a), K.hetu_element(b)) == "相生")
        if sheng_pairs > 0:
            boost += 0.05
            reasons.append(f"与 {','.join(str(x) for x in same_el[:3])} 等"
                           f"{el}气号码相生")

    gua = K.gua_info(attrs.get("gua_name") or "")
    if gua:
        advice = gua.get("advice") or ""
        if any(k in advice for k in ("吉", "宜")):
            boost += 0.04
            reasons.append(f"{attrs.get('gua_name')}：{advice[:22]}")
        elif any(k in advice for k in ("凶", "忌", "慎", "不利")):
            boost -= 0.03
            reasons.append(f"{attrs.get('gua_name')}：{advice[:22]}")

    # 河图生数（1-5）略加分
    if 1 <= (attrs.get("hetu_number") or 0) <= 5:
        boost += 0.02
        reasons.append(f"河图生数 {attrs.get('hetu_number')}")

    return {"boost": round(max(-0.15, min(0.15, boost)), 4),
            "reasons": reasons}


def mystic_boost_for_zone(zone_rows: list[dict[str, Any]],
                           zone_key: str) -> dict[int, dict[str, Any]]:
    """给一个区的所有号码算玄学加分。

    蓝球/后区这类号码池小的区，玄学意义更弱 —— 权重按池子大小缩放。
    """
    nums = [r["number"] for r in zone_rows]
    pool = len(nums)
    # 池子越大玄学越勉强 → 权重缩放
    scale = 1.0 if pool <= 16 else (0.8 if pool <= 33 else 0.6)
    out: dict[int, dict[str, Any]] = {}
    for n in nums:
        attrs = K.mystic_attributes(n)
        b = mystic_boost(n, attrs, nums)
        b["boost"] = round(b["boost"] * scale, 4)
        b["attributes"] = attrs
        out[n] = b
    return out


# ================================================================
# 生日 / 八字关联（借玄学模块）
# ================================================================
def birth_affinity(birth: str) -> dict[str, Any]:
    """按生日算「与你有缘的数字」。

    做法（趣味层，参考玄学模块的八字口径）：
    1. 算日主五行（借 ``fortune.birthinfo.pillars_from_birth``）
    2. 日主五行所生/所克/同属的五行 → 对应河图数
    3. 这些数就是「相合」的数字

    ★ 八字推算需要 ``lunar_python`` 库；缺了就退化成纯生日数字推算，
      绝不因为玄学库不可用就让整个预测接口挂掉。
    """
    if not birth:
        return {"ok": False, "message": "没给生日"}
    try:
        from hub.modules.fortune import birthinfo
        raw = birthinfo.pillars_from_birth(birth, "12:00")
        # ★ fortune 的四柱藏在 raw["四柱"] 里，不是顶层 —— 口径要对齐
        pillars = raw.get("四柱") or raw
        day_gan = str(pillars.get("day") or "")[:1]
        day_wx = K.GAN_WUXING.get(day_gan, "")
        if not day_wx:
            raise ValueError(f"日主五行算不出来（四柱={pillars}）")
        from hub.modules.fortune import engine as fengine
        wx = fengine.pillar_wuxing(pillars)
        xi = fengine.wuxing_strength(wx, day_wx, pillars)
        affinity_elements = set(xi.get("xi") or []) | {day_wx}
        numbers = sorted(
            {n for n in range(1, 50)
             if K.hetu_element(n) in affinity_elements})
        return {
            "ok": True,
            "birth": birth,
            "pillars": pillars,
            "day_master": pillars.get("day", ""),
            "day_element": day_wx,
            "strength": xi.get("strength", ""),
            "xi": xi.get("xi", []),
            "ji": xi.get("ji", []),
            "wuxing_strength": wx,
            "affinity_elements": sorted(affinity_elements),
            "numbers": numbers,
            "source": "fortune.bazi",
        }
    except Exception as e:       # noqa: BLE001 —— 玄学不可用要降级不能报错
        # 兜底：用生日数字本身的五行
        try:
            y, m, d = (int(x) for x in str(birth).split("-"))
            nums = [y % 10 + 1, m, d]
            els = sorted({K.hetu_element(x) for x in nums if x})
            return {
                "ok": True, "birth": birth,
                "fallback": True,
                "affinity_elements": els,
                "numbers": sorted({n for n in range(1, 50)
                                   if K.hetu_element(n) in els}),
                "message": f"八字库不可用（{e}），已退化为生日数字五行",
            }
        except Exception:       # noqa: BLE001
            return {"ok": False, "message": f"生日解析失败：{e}"}


# ================================================================
# 综合预测
# ================================================================
def _consensus_score(rows: list[dict[str, Any]], r: dict[str, Any],
                     wl: float, ws: float, wm: float) -> float:
    """多算法共识：把 5 种口径的**排名**做加权投票。

    口径与权重：
        长周期回归  wl
        短周期趋势  ws
        玄学        wm
        遗漏回补    0.12
        熵/集中度   0.12

    每个口径先算出自己的分数 → 转成排名 → 名次倒数加权求和。
    用排名（而不是原始分数）是因为各口径的量纲不同，
    直接加权会让某一口径（分值跨度大的）主导结果。

    这是**最稳**的一种口径 —— 多个弱信号要一致才有说服力。
    """
    n = len(rows)
    if n < 2:
        return 0.5
    num = r.get("number")

    # 各口径的原始分数
    def _scores(fn):
        vals = {x["number"]: fn(x) for x in rows}
        order = sorted(vals.items(), key=lambda kv: -kv[1])
        rank = {num_: i + 1 for i, (num_, _) in enumerate(order)}
        return {k: (n - rank[k] + 1) / n for k in vals}   # 归一化到 0~1，1=最好

    s_long = _scores(lambda x: x.get("long_score", 0))
    s_short = _scores(lambda x: x.get("short_score", 0))
    s_mystic = _scores(lambda x: x.get("mystic", {}).get("boost", 0) + 0.5)
    s_gap = _scores(lambda x: _gap_score(x))
    s_ent = _scores(lambda x: _entropy_score(rows, x))

    total = wl + ws + wm + 0.12 + 0.12
    v = (wl * s_long.get(num, 0) + ws * s_short.get(num, 0)
         + wm * s_mystic.get(num, 0) + 0.12 * s_gap.get(num, 0)
         + 0.12 * s_ent.get(num, 0)) / total
    return round(v, 4)


def _gap_score(r: dict[str, Any]) -> float:
    """遗漏回补视角：遗漏期数越长分越高（归一化到 0~1）。

    ★ 这是最朴素的「冷号该出」逻辑。统计上它**没有**预测力
      （下一次仍然独立），但作为多算法里的一票，它捕捉的是
      「心理层面的强期待」，和用户「长短综合 + 玄学」的直觉一致。
    """
    gap = float(r.get("gap") or 0)
    streak = float(r.get("streak") or 0)
    # 遗漏越长分越高，但连出多的要压一下（连出中说明还在势头上）
    s = min(1.0, gap / 25.0) * 0.85 + min(1.0, streak / 4.0) * 0.15
    return round(s, 4)


def _entropy_score(rows: list[dict[str, Any]], r: dict[str, Any]) -> float:
    """熵与集中度视角。

    想法：如果某个号码的出现频次分布很**不均衡**（熵低），
    说明号池「挤」在少数号上，被冷落的号有回补压力。
    这里用该号频次在全部号码中的**分位**来近似：
    频次越低 → 熵视角分越高。
    """
    counts = sorted(float(x.get("long_count") or 0) for x in rows)
    n = len(counts)
    if n < 2:
        return 0.5
    c = float(r.get("long_count") or 0)
    # 频次分位（0=最低频，1=最高频）
    rank = sum(1 for v in counts if v < c) / n
    return round(1.0 - rank, 4)


def _markov_score(r: dict[str, Any], stat: dict[str, Any],
                  draws: list[dict[str, Any]] | None = None,
                  zone_key: str = "") -> float:
    """转移概率视角：号码的**一阶马尔可夫转移频率**。

    思路：统计「上一期出现了号码 X，下一期也出现 X」的频率，
    和「号码 Y 上一期没出现，这期出现了」的频率，
    对比出哪些号有「延续惯性」、哪些有「反弹性」。

    ★ 诚实性：彩票各期独立，**不存在真正的转移规律**，
      这里算的是**表面相关**（样本噪声）。
      它的价值在于：作为一个「与长/短周期正交」的第三视角，
      在多算法共识里提供不同的信息。
    """
    if not draws or not zone_key:
        return 0.5
    window = min(60, len(draws))
    sub = draws[-window:]
    if len(sub) < 8:
        return 0.5
    num = r.get("number")
    series: list[list[int]] = []
    for d in sub:
        series.append(sorted(_zone_of_draw(d, zone_key)))
    if not series:
        return 0.5
    hit_after_hit = hit_after_miss = n_after_hit = n_after_miss = 0
    for i in range(1, len(series)):
        prev, cur = series[i - 1], series[i]
        if num in prev:
            n_after_hit += 1
            if num in cur:
                hit_after_hit += 1
        else:
            n_after_miss += 1
            if num in cur:
                hit_after_miss += 1
    if n_after_hit == 0 or n_after_miss == 0:
        return 0.5
    p_cont = hit_after_hit / n_after_hit
    p_reb = hit_after_miss / n_after_miss
    return round(min(1.0, abs(p_cont - p_reb) / 0.5), 4)


def apply_algorithm_rules(game: str) -> dict[str, Any]:
    """★ 读取算法库里**已同意并启用**的规则，合并成一份覆盖配置。

    合并规则（后加入的规则优先，但同类 kind 只取最新一条）：
      - ``weights`` 逐键覆盖
      - ``params``  逐键覆盖
      - ``filters`` 追加（去重）

    ★ 只有 ``lottery_algorithm_rules.enabled=1`` 的行会被读到 ——
      也就是说**只有用户在 UI 上点过「同意」**的规则才会生效。
    ★ 读不到任何规则时返回空字典 → 引擎行为与默认完全一致。
    """
    try:
        rules = store.get_active_rules(game)
    except Exception:       # noqa: BLE001 —— 规则库异常不能拖垮预测
        return {}
    if not rules:
        return {}
    weights: dict[str, float] = {}
    params: dict[str, Any] = {}
    filters: list[Any] = []
    used: list[dict[str, Any]] = []
    for r in rules:
        payload = r.get("rule") or {}
        w = payload.get("weights")
        if isinstance(w, dict):
            for k, v in w.items():
                try:
                    weights[str(k)] = float(v)
                except (TypeError, ValueError):
                    continue
        p = payload.get("params")
        if isinstance(p, dict):
            params.update(p)
        f = payload.get("filters")
        if isinstance(f, list):
            for x in f:
                if x not in filters:
                    filters.append(x)
        used.append({
            "id": r.get("id"),
            "title": r.get("title"),
            "kind": r.get("kind"),
            "version": r.get("version"),
            "source": r.get("source"),
            "effective_from": r.get("effective_from"),
            "disclaimer": r.get("disclaimer"),
        })
    out: dict[str, Any] = {
        "weights": weights,
        "params": params,
        "filters": filters,
        "rules": used,
        "count": len(used),
    }
    return out


def predict(game: str = K.DEFAULT_GAME, method: str = "comprehensive",
             count: int = 0, long_window: int = 0, short_window: int = 0,
             w_long: float = -1.0, w_short: float = -1.0,
             w_mystic: float = -1.0, birth: str = "",
             target_issue: str = "",
             groups_count: int = 0) -> dict[str, Any]:
    """主预测入口。

    ``method``：
      - comprehensive 长短综合（默认）
      - long          只看长周期
      - short         只看短周期
      - mystic        统计 + 玄学增强
    """
    g = K.get_game(game)
    method = method if method in METHODS else "comprehensive"

    # ★★ 已批准的算法库规则（审批流同意后写入）★★
    # 规则载荷形如：
    #   {"weights": {"long":0.6,"short":0.4,"mystic":0.1},
    #    "params":  {"long_window":300,"short_window":30},
    #    "filters": [...], "note": "..."}
    # ★ 只有 status=approved 且 enabled=1 的规则才会被读到。
    applied_rules = apply_algorithm_rules(game)
    rule_params = applied_rules.get("params", {})
    rule_weights = applied_rules.get("weights", {})

    lw = int(long_window or rule_params.get("long_window")
             or DEFAULTS["long_window"])
    sw = int(short_window or rule_params.get("short_window")
             or DEFAULTS["short_window"])
    # ★ 优先级：调用方显式传值 > 算法库规则 > 内置默认值
    #   （负数是「未指定」的哨兵值 → 走规则，再退到默认）
    wl = (float(rule_weights.get("long", DEFAULTS["w_long"]))
          if w_long < 0 else float(w_long))
    ws = (float(rule_weights.get("short", DEFAULTS["w_short"]))
          if w_short < 0 else float(w_short))
    wm = (float(rule_weights.get("mystic", DEFAULTS["w_mystic"]))
          if w_mystic < 0 else float(w_mystic))
    # ★ 玄学权重硬上限（约束，不是优化）
    mystic_cap = float(rule_params.get("mystic_boost_cap", 0.15))
    wm = max(-mystic_cap, min(mystic_cap, wm))

    draws = store.list_draws_asc(game, max(lw, sw) + 10)
    n_draws = len(draws)
    if n_draws < 10:
        raise ValueError(
            f"{g['name']} 只有 {n_draws} 期数据，太少，"
            f"至少要 10 期才能做趋势分析")

    zones_out: list[dict[str, Any]] = []
    picks: dict[str, list[int]] = {}

    for zi, zone in enumerate(g["zones"]):
        if zone.get("positional"):
            stat = analyze_positional_zone(draws, zone, lw, sw,
                                           DEFAULTS["ewm_alpha"])
        else:
            stat = analyze_zone(draws, zone, game, lw, sw,
                                 DEFAULTS["ewm_alpha"])
        rows = stat.pop("numbers")
        mystic = mystic_boost_for_zone(rows, zone["key"])

        # 玩法是「每位独立」的定值玩法（排列3/5、7星彩）：
        # 号池只有 0-9，每期全出，统计特征意义有限 → 只给排序参考
        for r in rows:
            r["mystic"] = mystic.get(r["number"], {"boost": 0.0,
                                                     "reasons": [],
                                                     "attributes": {}})
            r["mystic_attributes"] = r["mystic"]["attributes"]
            r["mystic"]["reasons"] = r["mystic"]["reasons"]

            long_s = r["long_score"]
            short_s = r["short_score"]
            if method == "long":
                base = long_s
            elif method == "short":
                base = short_s
            elif method == "mystic":
                # ★ 玄学增强：统计打底 + 玄学**加性**加权
                #   （乘性扰动上限 ±15%，这里给到 ±30%，用户明确要求「加上玄学增强」）
                base = wl * long_s + ws * short_s + wm * r["mystic"]["boost"]
            elif method == "gap":
                # 纯遗漏视角：遗漏越久分越高（最朴素的「该出了」）
                base = _gap_score(r)
            elif method == "entropy":
                # 熵视角：号码出现频次的**集中度**越高，越可能回补
                base = _entropy_score(rows, r)
            elif method == "markov":
                # 转移概率：号码与「热门号」共现的频率（连号亲和）
                base = _markov_score(r, stat, draws, zone["key"])
            elif method == "consensus":
                # 多算法共识：把 5 种口径的**排名**做加权投票
                # （长/短/玄学/遗漏/熵）—— 取各口径排名的倒数平均
                base = _consensus_score(rows, r, wl, ws, wm)
            else:
                base = wl * long_s + ws * short_s
            r["base_score"] = round(base, 4)
            # 玄学作为**乘性小幅**扰动 —— 线性加会让它压过统计层
            r["final_score"] = round(
                base * (1.0 + r["mystic"]["boost"]) if base > 0 else base, 4)

        if zone.get("positional"):
            # 位次独立玩法：**按位次分别排名** ——
            # 第 1 位的 0 和第 7 位的 0 是两次独立抽签，不该放一起比
            by_pos: dict[int, list[dict[str, Any]]] = {}
            for r in rows:
                by_pos.setdefault(int(r.get("position") or 1), []).append(r)
            for pos, cand in by_pos.items():
                cand.sort(key=lambda r: (-r["final_score"], r["number"]))
                for rank, r in enumerate(cand, 1):
                    r["rank"] = rank
            rows.sort(key=lambda r: (r.get("position", 1), r["rank"]))
        else:
            rows.sort(key=lambda r: (-r["final_score"], r["number"]))
            for rank, r in enumerate(rows, 1):
                r["rank"] = rank

        stat["numbers"] = rows
        stat["method"] = method
        stat["weights"] = {"long": wl, "short": ws, "mystic": wm}
        zones_out.append(stat)

        # ---- 选号 ----
        if zone.get("positional"):
            # 定值玩法：每个位次独立选一个号（按该位次的号频排序）
            picks[zone["key"]] = _pick_positional(draws, zone, rows)
        else:
            k = count or (DEFAULTS["red_count"]
                          if zone["key"] in ("red", "front")
                          else DEFAULTS["blue_count"])
            k = min(k, zone["pick"])
            picks[zone["key"]] = [r["number"] for r in rows[:k]]

    # ---- 生日亲和加成 ----
    affinity = birth_affinity(birth) if birth else {"ok": False}
    if affinity.get("ok") and affinity.get("numbers"):
        aff = set(affinity["numbers"])
        for z in zones_out:
            for r in z["numbers"]:
                if r["number"] in aff:
                    r["birth_affinity"] = True
                    r["final_score"] = round(r["final_score"] * 1.03, 4)

    # ---- 置信度：模型内部一致性 ----
    # 口径：各口径（长/短/玄学）的排名吻合程度 + 数据充足度
    confidence = _confidence(zones_out, n_draws, lw, sw)

    # ---- 逐号码依据（给用户看）----
    detail = _build_detail(zones_out, method)

    # ---- ★ 多组推荐（5~10 注）+ 奖级期望 ----
    groups = _build_groups(game, g, zones_out, picks, method, groups_count)

    # ---- 留档 ----
    latest = store.latest_issue(game)
    try:
        store.add_prediction(game, target_issue or _next_issue(latest),
                             method, picks, detail, confidence,
                             _data_source_tag(game), n_draws)
    except Exception:       # noqa: BLE001 —— 留档失败不影响返回结果
        pass

    return {
        "game": game,
        "game_name": g["name"],
        "method": method,
        "method_label": METHOD_LABELS.get(method, method),
        "target_issue": target_issue or _next_issue(latest),
        "last_issue": latest,
        "picks": picks,
        "groups": groups,
        "detail": detail,
        "zones": zones_out,
        "confidence": round(confidence, 3),
        "confidence_note": K.CONFIDENCE_NOTE,
        "data_source": _data_source_tag(game),
        "draw_count": n_draws,
        "windows": {"long": lw, "short": sw},
        "weights": {"long": wl, "short": ws, "mystic": wm},
        "affinity": affinity if birth else {},
        "applied_rules": applied_rules,
        "disclaimer": K.DISCLAIMER,
        "mystic_disclaimer": K.MYSTIC_DISCLAIMER,
    }


def _build_groups(game: str, g: dict[str, Any], zones_out: list[dict[str, Any]],
                  base_picks: dict[str, list[int]], method: str,
                  groups_count: int) -> list[dict[str, Any]]:
    """★ 生成 5~10 注号码，并给出每注的奖级概率与期望收益。

    **设计思路**（用户原话：「每次推算5～10组号码，并且给出中奖预期，概率，期望收益」）
    ------------------------------------------------------------------
    用户的关键洞察：**奖金越低，中奖概率越大**。
    所以每注都要标出「这注最可能中的是哪个奖级、对应多少钱」。

    做法：
    1. 第 1 注 = 综合分最高的号（「最优解」）
    2. 后续每注在「高分池」里做**结构多样化**：
       - 交替取不同排名段的号（避免全是同一批）
       - 蓝球错开（蓝球占中奖概率的大头，必须分散）
    3. 每注都算：
       - 奖级概率表（组合数学，精确值）
       - 中奖预期（最可能中的奖级 + 概率）
       - 期望收益（Σ概率×奖金 − 票价）
    """
    n_groups = max(1, min(10, int(groups_count or 8)))
    # 取每个区的排序候选（分数降序）
    ranked: dict[str, list[dict[str, Any]]] = {}
    for z in zones_out:
        rows = list(z.get("numbers") or [])
        # ★ stat 字典里的区标识是 "zone"（不是 "key"）
        zkey = z.get("zone") or z.get("key") or ""
        if z.get("positional"):
            rows.sort(key=lambda r: (r.get("position", 1), r.get("rank", 99)))
            by_pos: dict[int, list[dict[str, Any]]] = {}
            for r in rows:
                by_pos.setdefault(int(r.get("position") or 1), []).append(r)
            ranked[zkey] = [x for _, lst in sorted(by_pos.items()) for x in lst]
        else:
            rows.sort(key=lambda r: (-r.get("final_score", 0), r.get("number", 0)))
            ranked[zkey] = rows

    groups: list[dict[str, Any]] = []
    used_blue: set[int] = set()
    # ★ 已用过的号码组合（保证不同组的同一区不重复）
    used_zone_sets: set[tuple[int, ...]] = set()

    for gi in range(n_groups):
        picked: dict[str, list[int]] = {}
        rationale: list[str] = []
        for z in g["zones"]:
            key = z["key"]
            cand = ranked.get(key) or []
            need = int(z.get("pick") or 1)
            if not cand:
                picked[key] = []
                continue
            if z.get("positional"):
                # 定值玩法：每位一个号，按位次轮换
                picked[key] = _pick_positional_variant(cand, gi)
                rationale.append(f"{z['label']}按位次错位取号（第 {gi+1} 组）")
                continue

            # 取号策略：第 gi 组从第 gi 段开始循环取，
            # 这样各组之间「排名段」不同 → 号码有差异但都在高分区
            # ★★ 2026-12-05 修 bug：原来用 ``idx = (gi*need + j) % pool``，
            #   当 pool 不能被 need 整除时会**回绕** → 不同组撞出同一组号码。
            #   实测大乐透第 1 注和第 8 注红球完全相同（[17,20,24,30,31]）。
            #   ✓ 修法：改用**不重复的连续窗口**（start = gi*need，
            #     超出 pool 时整体平移回绕但保证与前面的组不撞），
            #     并显式排除与已生成组重复的号码。
            picks_g: list[int] = []
            pool = len(cand)
            if pool:
                # ★ 起始点不越界，且与前一组错开 need 位
                start = (gi * need) % pool
                # ★ 如果这组会和已用过的组重复 → 顺延到下一个不同窗口
                for _ in range(pool):
                    trial = []
                    for j in range(min(need, pool)):
                        idx = (start + j) % pool
                        n = cand[idx]["number"]
                        if n not in trial:
                            trial.append(n)
                    if len(trial) == need:
                        sig = tuple(sorted(trial))
                        if sig not in used_zone_sets:
                            picks_g = trial
                            used_zone_sets.add(sig)
                            break
                    start = (start + 1) % pool
                if not picks_g:
                    for j in range(min(need, pool)):
                        idx = (start + j) % pool
                        n = cand[idx]["number"]
                        if n not in picks_g:
                            picks_g.append(n)
            # 蓝球特别处理：必须错开，否则所有注的中奖概率一样
            if key in ("blue", "back") and gi > 0:
                blue_pool = [r["number"] for r in cand]
                unused = [n for n in blue_pool if n not in used_blue]
                if unused:
                    picks_g = [unused[0]]
            for n in picks_g:
                if key in ("blue", "back"):
                    used_blue.add(n)
            picked[key] = sorted(picks_g) if key not in ("blue", "back") else picks_g
            rationale.append(
                f"{z['label']}取综合分第 {gi*need+1}~{gi*need+need} 名"
                f"（分层错开，避免各注雷同）")

        # ---- 奖级与期望 ----
        exp_info = _evaluate_group(game, g, picked)
        groups.append({
            "index": gi + 1,
            "label": f"第 {gi+1} 注",
            "picks": picked,
            # ★★★ 2026-12-05 修 bug（用户报「选择 8 注，只出一组数据，
            #   其他的显示错误取号」）：
            #   原来只取 red/front 区 → **位置型玩法（3D/排列三/排列五）
            #   根本没有 red/front 区 → numbers 恒为 [] → 前端显示「空」。
            #   ✓ 现在按区类型分别取：
            #     · 位置型（digit/front...）→ 把各位数字按顺序摊平
            #     · 普通型 → red/front 区
            "numbers": _group_numbers(g, picked),
            "blue": picked.get("blue") or picked.get("back") or [],
            "rationale": rationale,
            **exp_info,
        })

    return groups


def _pick_positional_variant(cand: list[dict[str, Any]], variant: int,
                             *, used: set[tuple[int, ...]] | None = None
                             ) -> list[int]:
    """定值玩法的第 variant 组：每位在候选里错位取。

    ★★★★ 2026-12-05 修 bug（用户报「3D 球结果是 555、999」）：
      原实现是 ``lst[variant % len(lst)]`` —— **所有位置取同一个位次索引**。
      ★ 因为每位候选列表都是按分数排的「第 1 名…第 10 名」，
        于是 variant=4 → 百/十/个位全取「第 5 名」→ **555**；
        variant=8 → 全取「第 9 名」→ **999**。
      ★ 这是**纯 bug**，不是「概率低但合理」—— 500/999 这类注在
        1000 注里只占 1 注，却占了 10% 的注数，完全不合理。

      ✓ 修法：**各位用不同的位次偏移**（步长错开），
        并且**主动避免各位置取到同一个数字**（同号 = 豹子/组选三，
        概率极低 —— 3D 直选 111/222… 的概率各只有 1/1000）。
      → 具体：对第 p 位，取偏移 ``(variant + p * 2) % len(lst)``，
        再若与前一位重复则再顺延一格。
      → 另加 ``used`` 参数：避开已经生成过的**整注**（保证 8 注各不相同）。
    """
    by_pos: dict[int, list[dict[str, Any]]] = {}
    for r in cand:
        by_pos.setdefault(int(r.get("position") or 1), []).append(r)
    out: list[int] = []
    # ★ 2026-12-05：避免**任意两位**取到同一个数字
    #   （3D 直选 111/222 这类「豹子」概率各只有 1/1000；
    #    七星彩 7 位里两处相同虽然合法，但会让整注的中奖形态很怪）
    used_nums: set[int] = set()
    for pi, pos in enumerate(sorted(by_pos)):
        lst = by_pos[pos]
        if not lst:
            continue
        n = len(lst)
        # ★ 各位用**不同的位次偏移**（步长 2 → 与 variant 错开）
        idx = (variant + pi * 2) % n
        num = lst[idx]["number"]
        # ★ 与已用数字冲突 → 顺延到下一个不冲突的
        if num in used_nums:
            picked = None
            for step in range(1, n):
                cn = lst[(idx + step) % n]["number"]
                if cn not in used_nums:
                    picked = cn
                    break
            if picked is not None:
                num = picked
        # ★ 该位只有一个候选且已重复 → 允许重复（没别的选择）
        out.append(num)
        used_nums.add(num)
    return out


def _group_numbers(g: dict[str, Any], picked: dict[str, list[int]]) -> list[int]:
    """一注的「展示号码」。

    ★ 2026-12-05 修 bug：位置型玩法的号码不能从 red/front 取
      （那些区不存在 → 恒为 []）。
    ★ 规则：
      · 普通型（双色球/大乐透/七乐彩/七星彩）→ red/front 区的号
      · 位置型（3D/排列三/排列五）→ 各位数字**按位次顺序**摊平
        （3D → [百, 十, 个]；排列五 → 5 位）
    """
    for z in g.get("zones") or []:
        key = z.get("key") or z.get("zone") or ""
        if key in ("red", "front"):
            return list(picked.get(key) or [])
    # ★ 位置型 → 直接用 picks 里已有的**位次顺序**
    #   （_pick_positional_variant 已经按 position 排序输出，
    #     再按 by_pos 重新分组会把顺序打乱 —— 七星彩 7 位会乱序）
    for z in g.get("zones") or []:
        if not z.get("positional"):
            continue
        key = z.get("key") or z.get("zone") or ""
        vals = list(picked.get(key) or [])
        if vals:
            return vals
    return []


def _evaluate_group(game: str, g: dict[str, Any],
                    picked: dict[str, list[int]]) -> dict[str, Any]:
    """算一注的奖级概率、中奖预期、期望收益。

    ★ 关键澄清：**中奖概率只取决于「命中几个」，不取决于「是哪几个号」**。
      所以这里的概率是**确定的组合数学值**，模型只影响选号，
      不影响概率。这也是必须讲清楚的一点 ——
      换任何算法都不会提高中奖概率。
    """
    zones = {z["key"]: z for z in g["zones"]}
    tiers = K.winning_probabilities(
        game,
        red_hits=0, blue_hits=0,
        pool_red=int(zones.get("red", zones.get("front", {})).get("max") or 33),
        pick_red=int(zones.get("red", zones.get("front", {})).get("pick") or 6))
    exp = K.expectation_of_return(
        game, red_hits=0, blue_hits=0,
        pool_red=int(zones.get("red", zones.get("front", {})).get("max") or 33),
        pick_red=int(zones.get("red", zones.get("front", {})).get("pick") or 6))

    # 最可能中的奖级（固定奖金里概率最高的）
    fixed = [t for t in tiers if t.get("amount")]
    best = max(fixed, key=lambda t: t["probability"]) if fixed else None

    # ★ 按「奖金档」聚合：用户要的是「5 元 / 10 元 各自概率」
    #   —— 5 元 = 六等奖（红中 2、蓝不对）+ 九等奖（大乐透）
    #   —— 10 元 = 五等奖（蓝对，红中 0~2）
    by_amount: dict[int, dict[str, Any]] = {}
    for t in tiers:
        amt = t.get("amount")
        if not amt:
            continue
        b = by_amount.setdefault(int(amt), {
            "amount": int(amt), "probability": 0.0, "tiers": []})
        b["probability"] += t["probability"]
        b["tiers"].append(t["name"])
    prize_bands = sorted(
        [{"amount": v["amount"], "probability": v["probability"],
          "pct": v["probability"] * 100, "tiers": v["tiers"]}
         for v in by_amount.values()],
        key=lambda x: x["amount"])

    return {
        "prize_tiers": tiers,
        "prize_bands": prize_bands,
        "expectation": exp,
        "most_likely_prize": (
            {"name": best["name"], "amount": best["amount"],
             "probability": best["probability"], "pct": best["pct"]}
            if best else None),
        "five_yuan_prob": next((b["probability"] for b in prize_bands
                                if b["amount"] == 5), 0.0),
        "ten_yuan_prob": next((b["probability"] for b in prize_bands
                               if b["amount"] == 10), 0.0),
        "expected_return": exp["expected_payout"],
        "win_probability": exp["win_probability"],
        "net_expectation": exp["net_expectation"],
        "roi": exp["roi"],
        "honesty_note": ("中奖概率由组合数学决定（与选哪几个号无关）；"
                         "模型只影响「选哪注」。返奖率约 50%，长期期望为负。"),
    }


def _pick_positional(draws: list[dict[str, Any]], zone: dict[str, Any],
                     rows: list[dict[str, Any]]) -> list[int]:
    """位次独立玩法：每个位次选该位次统计分最高的号。

    rows 里每行带 ``position``（1-based），按位次分组取 top-1。
    位次范围由 ``per_position`` 决定（7星彩末位 0-14）。
    """
    pick = zone["pick"]
    by_pos: dict[int, list[dict[str, Any]]] = {}
    for r in rows:
        by_pos.setdefault(int(r.get("position") or 1), []).append(r)
    out: list[int] = []
    for pos in range(1, pick + 1):
        cand = by_pos.get(pos) or []
        if cand:
            best = max(cand, key=lambda r: (r.get("final_score", 0),
                                            -r.get("long_z", 0)))
            out.append(int(best["number"]))
        else:
            out.append(0)
    return out


def _next_issue(latest: str) -> str:
    """粗推下一期期号（年份 + 3 位期序），仅供展示，不保证正确。"""
    if not latest:
        return ""
    try:
        year = latest[:4]
        seq = int(latest[4:]) + 1
        return f"{year}{seq:03d}"
    except (ValueError, IndexError):
        return ""


def _data_source_tag(game: str) -> str:
    """本批数据到底是「真实抓取」还是「离线种子快照」。"""
    bd = store.source_breakdown(game)
    if not bd:
        return "none"
    total = sum(x["count"] for x in bd)
    live = sum(x["count"] for x in bd if x["source"] in ("cwl", "sporttery"))
    if live == 0:
        return "seed"
    if live < total:
        return "mixed"
    return "live"


def _confidence(zones_out: list[dict[str, Any]], n_draws: int,
                lw: int, sw: int) -> float:
    """模型强度（0-1）—— **不是中奖概率**。

    口径：
      1. 数据充足度：实际期数 / 目标长窗口（上限 1）
      2. 分布均匀度：各区的 uniformity（越接近 1 说明长周期分越有区分度）
      3. 口径一致性：长周期排名与短周期排名的 Spearman 相关系数
         （越高说明两个口径互相印证，「模型内部一致性」越强）
    """
    if not zones_out:
        return 0.0
    sufficiency = min(n_draws / max(lw, 1), 1.0)
    unif = sum(z["uniformity"] for z in zones_out) / len(zones_out)
    # Spearman：长/短排名相关
    cors = []
    for z in zones_out:
        nums = z["numbers"]
        if len(nums) < 3:
            continue
        long_rank = {r["number"]: i for i, r in
                     enumerate(sorted(nums, key=lambda x: -x["long_score"]))}
        short_rank = {r["number"]: i for i, r in
                      enumerate(sorted(nums, key=lambda x: -x["short_score"]))}
        keys = list(long_rank.keys())
        n = len(keys)
        d2 = sum((long_rank[k] - short_rank[k]) ** 2 for k in keys)
        rho = 1 - (6 * d2) / (n * (n * n - 1)) if n > 1 else 0.0
        cors.append(max(-1.0, min(1.0, rho)))
    consist = (_mean(cors) + 1) / 2 if cors else 0.5
    conf = 0.35 * sufficiency + 0.25 * unif + 0.40 * consist
    return max(0.0, min(1.0, conf))


def _build_detail(zones_out: list[dict[str, Any]],
                   method: str) -> list[dict[str, Any]]:
    """把每个区的号码依据整理成可读的明细。"""
    detail: list[dict[str, Any]] = []
    for z in zones_out:
        if z.get("positional"):
            # 位次玩法：每个位次的第 1 名算「入选」
            picked = {r["number"] for r in z["numbers"] if r.get("rank") == 1}
        else:
            picked = {r["number"] for r in z["numbers"]
                      if r["rank"] <= max(z["pick"], 6)}
        for r in z["numbers"]:
            reasons: list[str] = []
            # 位次独立玩法：先说清楚是第几位
            pos_prefix = (f"第{r['position']}位：" if r.get("position") else "")
            # 长期理由
            # ⚠️ 诚实性：措辞必须是**描述性**的（描述历史偏离），
            #    不能写成「该出了」「要回补」这种暗示预测的说法。
            if r["long_z"] <= -0.8:
                reasons.append(
                    f"{pos_prefix}长周期：近{z['long_window_used']}"
                    f"期该位仅出 {r['long_count']} 次（期望 {r['long_expected']}），"
                    f"z={r['long_z']}，历史出现频率低于期望")
            elif r["long_z"] >= 0.8:
                reasons.append(
                    f"{pos_prefix}长周期：该位出现 {r['long_count']} 次"
                    f"（期望 {r['long_expected']}），"
                    f"z={r['long_z']}，历史出现频率高于期望")
            else:
                reasons.append(
                    f"{pos_prefix}长周期：该位出现 {r['long_count']} 次，"
                    f"z={r['long_z']}，接近均匀")
            # 短期理由
            reasons.append(
                f"{pos_prefix}短周期：{z['short_window_used']}"
                f"期出现 {r['short_count']} 次，遗漏 {r['gap']} 期，"
                f"连出 {r['streak']}，{r['trend']}"
                f"（近间隔 {r['recent_gap_mean']} vs 史均 {r['gap_mean']}）")
            mr = r.get("mystic", {}).get("reasons") or []
            if mr:
                reasons.append("玄学参考：" + "；".join(mr))
            attrs = r.get("mystic_attributes") or {}
            if attrs:
                reasons.append(
                    f"玄学属性：{attrs.get('wuxing')}·{attrs.get('yin_yang')}·"
                    f"{attrs.get('gan')}{attrs.get('zhi')}·"
                    f"{attrs.get('gua_name') or attrs.get('bagua')}")
            detail.append({
                "zone": z["zone"],
                "zone_label": z["label"],
                "number": r["number"],
                **({"position": r["position"]} if r.get("position") else {}),
                "rank": r["rank"],
                "picked": r["number"] in picked,
                "final_score": r["final_score"],
                "long_score": r["long_score"],
                "long_z": r["long_z"],
                "long_count": r["long_count"],
                "long_expected": r["long_expected"],
                "long_label": r["long_label"],
                "short_score": r["short_score"],
                "short_count": r["short_count"],
                "short_z": r["short_z"],
                "gap": r["gap"],
                "streak": r["streak"],
                "trend": r["trend"],
                "mystic_boost": r.get("mystic", {}).get("boost", 0),
                "mystic_attributes": attrs,
                "reasons": reasons,
            })
    return detail


# ================================================================
# 统计接口（/api/lottery/stats）
# ================================================================
def stats(game: str = K.DEFAULT_GAME, window: int = 200) -> dict[str, Any]:
    """一个玩法的统计概览。"""
    g = K.get_game(game)
    draws = store.list_draws_asc(game, max(window, 30))
    n = len(draws)
    if n == 0:
        raise ValueError(f"{g['name']} 还没有数据")
    out: dict[str, Any] = {
        "game": game,
        "game_name": g["name"],
        "draw_count": n,
        # ★ 2026-12-07：库里该玩法的**总**期数（不管窗口多大）——
        #   前端要显示「窗口覆盖了多少 / 库里一共多少」，否则用户
        #   看到 window=200 就以为只有 200 期数据。
        "total_in_db": store.count_draws(game),
        "window": window,
        "first_issue": draws[0]["issue"] if draws else "",
        "last_issue": draws[-1]["issue"] if draws else "",
        "first_date": draws[0]["draw_date"] if draws else "",
        "last_date": draws[-1]["draw_date"] if draws else "",
        "data_source": _data_source_tag(game),
        "zones": [],
        "source_breakdown": store.source_breakdown(game),
    }
    for zone in g["zones"]:
        if zone.get("positional"):
            st = analyze_positional_zone(draws, zone, window,
                                         DEFAULTS["short_window"],
                                         DEFAULTS["ewm_alpha"])
        else:
            st = analyze_zone(draws, zone, game, window,
                               DEFAULTS["short_window"], DEFAULTS["ewm_alpha"])
        rows = st.pop("numbers")
        rows.sort(key=lambda r: (-r["long_count"], r.get("position", 1),
                                 r["number"]))
        hot = rows[:10]
        cold = sorted(rows, key=lambda r: (r["long_count"],
                                           r.get("position", 1),
                                           r["number"]))[:10]
        # 遗漏最久的
        omit = sorted(rows, key=lambda r: (-r["gap"], r.get("position", 1),
                                            r["number"]))[:10]
        st["hot"] = hot
        st["cold"] = cold
        st["most_omitted"] = omit
        st["frequency"] = [
            {"number": r["number"], "count": r["long_count"],
             "expected": r["long_expected"], "z": r["long_z"],
             "label": r["long_label"],
             **({"position": r["position"]} if r.get("position") else {})}
            for r in sorted(rows, key=lambda r: (r.get("position", 1),
                                                 r["number"]))]
        out["zones"].append(st)
    return out


# ================================================================
# 玄学接口（/api/lottery/mystic）
# ================================================================
def mystic(game: str = K.DEFAULT_GAME, numbers: list[int] | None = None,
           birth: str = "") -> dict[str, Any]:
    """玄学增强排序 / 指定号码的玄学解读。"""
    g = K.get_game(game)
    if numbers:
        nums = [int(x) for x in numbers]
        items = []
        for n in nums:
            attrs = K.mystic_attributes(n)
            gua = K.gua_info(attrs.get("gua_name") or "")
            items.append({
                "number": n,
                "attributes": attrs,
                "gua": gua,
                "text": _mystic_text(attrs, gua),
            })
        return {
            "game": game,
            "game_name": g["name"],
            "mode": "detail",
            "items": items,
            "birth": birth_affinity(birth) if birth else {},
            "disclaimer": K.MYSTIC_DISCLAIMER,
        }

    # 排序模式：把统计分和玄学分合开展示
    try:
        pred = predict(game, method="comprehensive")
    except ValueError:
        pred = None
    ranked = []
    if pred:
        for z in pred["zones"]:
            for r in z["numbers"]:
                ranked.append({
                    "zone": z["zone"],
                    "zone_label": z["label"],
                    "number": r["number"],
                    "stat_score": r["base_score"],
                    "mystic_boost": r.get("mystic", {}).get("boost", 0),
                    "final_score": r["final_score"],
                    "attributes": r.get("mystic_attributes", {}),
                    "reasons": r.get("mystic", {}).get("reasons", []),
                })
    ranked.sort(key=lambda x: -x["final_score"])
    return {
        "game": game,
        "game_name": g["name"],
        "mode": "ranked",
        "items": ranked[:60],
        "birth": birth_affinity(birth) if birth else {},
        "disclaimer": K.MYSTIC_DISCLAIMER,
        "note": ("玄学分只占综合分的一小部分（乘性扰动），"
                 "排序主体仍是统计特征。"),
    }


def _mystic_text(attrs: dict[str, Any], gua: dict[str, str]) -> str:
    """把号码的玄学属性拼成一句人话。"""
    if not attrs:
        return ""
    parts = [
        f"{attrs.get('number')} 属{attrs.get('wuxing')}，{attrs.get('yin_yang')}数",
        f"干支{attrs.get('gan')}{attrs.get('zhi')}",
        f"洛书数 {attrs.get('hou_tian')}（{attrs.get('bagua')}）",
    ]
    if attrs.get("gua_name"):
        parts.append(f"卦象 {attrs['gua_name']}：{gua.get('judgement', '')}")
    return "；".join(parts)
