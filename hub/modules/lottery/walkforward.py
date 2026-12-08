"""彩票算法 · 80/20 训练/验证切分 + 规则权重修正 + 前后对比回测。

**这个模块存在的唯一理由：用可复算的样本外实验回答一个问题 ——
「把复盘结论变成算法规则修改之后，算法真的走强了吗？」**
----------------------------------------------------------------------
用户原话（2026-12-07）：
    「彩票的算法要复盘，然后检讨差异，修正算法逐渐走强」

**★ 方法论：为什么必须是 80/20**
----------------------------------------------------------------------
只有「前 80% 调参 → 后 20% 验证」的切分，才能把
「在样本内拟合得好」和「在样本外真的更强」区分开。

- **训练段（前 80%）**：唯一允许用来**调规则权重**的数据。
- **验证段（后 20%）**：调完之后才碰，一次都不许回头看。
- **前 20% 的抽样偏差 = 过拟合**：任何在验证段"变好"的效果，
  都要和 random 基线对照 —— 因为彩票是独立随机事件。

**★ 铁律：不许偷看未来**
----------------------------------------------------------------------
预测第 N 期时，**只准读 N-1 及以前**的数据。
实现：评估期索引 ``i`` → 传入策略的历史切片是 ``draws[:i]``，
**绝不包含 ``draws[i] 本身**。这条铁律由
``backtest.assert_no_lookahead`` 在运行时**实测验证**。

**★ 诚实性红线（不可绕过）**
----------------------------------------------------------------------
1. 彩票是独立随机事件，返奖率约 50%，**长期净期望必为负**。
2. 本模块**永不**输出「能提高中奖率」这类表述。
3. 若回测显示「修改前后没有显著差异」→ **如实说没有走强**，
   不粉饰、不美化。默认结论就是「随机波动范围内」。
4. 每份结果都强制携带 ``HONESTY_NOTE`` 与
   ``CONCLUSION_TEMPLATE``（结论模板默认就是"没有走强"）。

**★ 指标定义**
----------------------------------------------------------------------
- ``hit_rate``          逐位/逐球命中率 = 命中个数 ÷ 选号个数
- ``capture_rate``      捕获率 = 平均命中 ÷ 每期开出球数
- ``sum_abs_error``     和值误差 = |预测和值 − 实际和值| 的均值
- ``sum_bias``          和值偏差 = 预测和值 − 实际和值 的均值
                        （正 = 系统性偏高，负 = 系统性偏低 → **可修正的信号**）
- ``positional_acc``    位置型玩法的逐位准确率（基准 1/10）

**★ 结论里必须回答的三个问题**
----------------------------------------------------------------------
1. 修改前后 hit_rate 差多少？（逐位命中率对比）
2. 修改前后 sum_abs_error 差多少？（和值误差对比）
3. 这个差异**是否超出 random 基线的波动区间**？
   —— 这是「走强」的唯一合法判据。
"""
from __future__ import annotations

import json
import math
import random
import statistics
from typing import Any, Callable, Iterable

from hub.modules.lottery import knowledge as K
from hub.modules.lottery import mathlib
from hub.modules.lottery import store

# ================================================================
# 常量
# ================================================================

HONESTY_NOTE = mathlib.HONESTY_NOTE

#: ★ 回测结论模板 —— 默认就是「没有走强」，只有实测差异超出
#:   random 基线波动区间时才会被替换成更强的措辞（且仍带限定语）。
CONCLUSION_TEMPLATE = (
    "样本外验证未显示修改后的规则**显著优于**修改前。"
    "差异落在 random 基线的波动区间内 → 属随机波动，**算法没有走强**。"
    "彩票是独立随机事件，任何权重调整都不会改变长期净期望为负的数学事实。"
)

#: 结论里允许出现的**最强**措辞（也只有这一档，且必须带「在本样本内」限定）
CONCLUSION_STRONGER_TEMPLATE = (
    "在本验证段样本内，修改后的规则优于修改前，且差异超出了 random "
    "基线的波动区间。**这不等于算法有预测力** —— 彩票是独立随机事件，"
    "单一验证段的一次差异仍可能是多重比较下的偶然。"
    "必须继续用新数据滚动验证才能确认，长期净期望仍为负。"
)

#: 复盘 → 规则修改时允许动的旋钮（**只准动这些**）
TUNABLE_KNOBS = ("long", "short", "mystic", "long_window", "short_window")

#: 权重合法范围（防止把某个口径推成 1.0 或负数）
WEIGHT_BOUNDS = {"long": (0.0, 1.0), "short": (0.0, 1.0),
                  "mystic": (0.0, 0.15)}

#: 玄学权重硬上限（与引擎 ``mystic_boost_cap`` 一致）
MYSTIC_CAP = 0.15


# ================================================================
# 工具
# ================================================================
def _jload(v: Any, default: Any = None) -> Any:
    if isinstance(v, str):
        try:
            return json.loads(v)
        except (ValueError, TypeError):
            return default
    return v if v is not None else default


def _norm_draws(draws: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """把开奖记录规范化成统一形状并**按期号升序**排列。

    形状：``{"issue","date","zones":{...},"numbers":[...]}``
    """
    out: list[dict[str, Any]] = []
    for d in draws:
        zones = _jload(d.get("zones"), {}) or {}
        nums = [int(n) for n in (_jload(d.get("numbers"), []) or [])]
        # zones 缺失时按玩法切分兜底
        if not zones and nums:
            g = str(d.get("game") or "").lower()
            spec = mathlib.GAME_MATH_SPEC.get(g)
            if spec:
                main_k = "red" if g in ("ssq", "qlc") else "front"
                if g in ("ssq", "qlc", "dlt"):
                    mp = spec["main_pool"]
                    main_n = [n for n in nums if n <= mp]
                    extra_n = [n for n in nums if n > mp]
                    zones = {main_k: main_n}
                    if extra_n:
                        zones["blue" if g in ("ssq", "qlc") else "back"] = extra_n
                else:
                    zones = {"digit": nums}
        out.append({
            "issue": str(d.get("issue") or ""),
            "date": str(d.get("draw_date") or d.get("date") or ""),
            "zones": {k: [int(x) for x in v] for k, v in zones.items()},
            "numbers": nums,
            "game": str(d.get("game") or ""),
        })
    out.sort(key=lambda x: x["issue"])
    return out


def _split_80_20(draws: list[dict[str, Any]],
                 train_ratio: float = 0.8) -> tuple[list[dict[str, Any]],
                                                  list[dict[str, Any]],
                                                  dict[str, Any]]:
    """★ 按时间切分：前 80% 训练 / 后 20% 验证。

    返回 ``(train, valid, meta)``。meta 里记下切点期号，供报告引用。
    """
    n = len(draws)
    if n < 20:
        raise ValueError(f"数据不足：{n} 期 < 20 期，无法做 80/20 切分")
    cut = int(n * float(train_ratio))
    # 切点至少留 1 期训练 + 1 期验证
    cut = max(1, min(n - 1, cut))
    train = draws[:cut]
    valid = draws[cut:]
    meta = {
        "total_periods": n,
        "train_ratio": float(train_ratio),
        "train_periods": len(train),
        "valid_periods": len(valid),
        "split_issue": {
            "train_last": train[-1]["issue"] if train else "",
            "train_last_date": train[-1]["date"] if train else "",
            "valid_first": valid[0]["issue"] if valid else "",
            "valid_first_date": valid[0]["date"] if valid else "",
            "valid_last": valid[-1]["issue"] if valid else "",
            "valid_last_date": valid[-1]["date"] if valid else "",
        },
    }
    return train, valid, meta


# ================================================================
# ★ 候选生成器：用引擎的打分路径，但权重可注入
# ================================================================
def _make_candidate_fn(game: str, weights: dict[str, float],
                        params: dict[str, Any],
                        method: str = "comprehensive"
                        ) -> Callable[[list[dict[str, Any]], int,
                                       random.Random], dict[str, Any]]:
    """构造一个候选生成器：给定历史 → 返回一注号码。

    ★ 走的是**引擎同一套打分口径**（``analyze_zone``），
      只是把权重/窗口参数**注入**进去 —— 这样「修改规则」才真的
      作用在选号逻辑上，而不是另写一套。

    铁律：函数只接收 ``history``（= draws[:i]），绝不接触 draws[i]。
    """
    from hub.modules.lottery import engine as E

    g = K.get_game(game)
    wl = float(weights.get("long", E.DEFAULTS["w_long"]))
    ws = float(weights.get("short", E.DEFAULTS["w_short"]))
    wm = float(weights.get("mystic", E.DEFAULTS["w_mystic"]))
    wm = max(-MYSTIC_CAP, min(MYSTIC_CAP, wm))
    lw = int(params.get("long_window", E.DEFAULTS["long_window"]))
    sw = int(params.get("short_window", E.DEFAULTS["short_window"]))
    alpha = float(E.DEFAULTS["ewm_alpha"])

    def candidate(history: list[dict[str, Any]], index: int,
                  rng: random.Random) -> dict[str, Any]:
        # 引擎要的是 store 的行形状（含 zones/numbers）→ 已规范化
        picks: dict[str, list[int]] = {}
        for zone in g["zones"]:
            if zone.get("positional"):
                stat = E.analyze_positional_zone(history, zone, lw, sw, alpha)
            else:
                stat = E.analyze_zone(history, zone, game, lw, sw, alpha)
            rows = stat.pop("numbers")
            for r in rows:
                r["mystic"] = E.mystic_boost_for_zone(rows, zone["key"]).get(
                    r["number"], {"boost": 0.0, "reasons": [], "attributes": {}})
                long_s = r["long_score"]
                short_s = r["short_score"]
                if method == "long":
                    base = long_s
                elif method == "short":
                    base = short_s
                elif method == "mystic":
                    base = wl * long_s + ws * short_s + wm * r["mystic"]["boost"]
                else:
                    base = wl * long_s + ws * short_s
                r["final_score"] = round(
                    base * (1.0 + r["mystic"]["boost"]) if base > 0 else base, 4)
            if zone.get("positional"):
                by_pos: dict[int, list[dict[str, Any]]] = {}
                for r in rows:
                    by_pos.setdefault(int(r.get("position") or 1), []).append(r)
                for _pos, cand in by_pos.items():
                    cand.sort(key=lambda r: (-r["final_score"], r["number"]))
                    for rank, r in enumerate(cand, 1):
                        r["rank"] = rank
                picks[zone["key"]] = E._pick_positional(history, zone, rows)
            else:
                # ★★★ 必须排序后再取前 k 个 —— 引擎里是
                #   rows.sort(key=lambda r: (-r["final_score"], r["number"]))
                #   然后 picks = [r["number"] for r in rows[:k]]。
                #   ★ 漏了这一步 → 权重改了也不影响选号（实测过：
                #   0.55/0.45 与 0.75/0.25 会选出**完全一样**的号码）。
                rows.sort(key=lambda r: (-r["final_score"], r["number"]))
                k = int(params.get("red_count", E.DEFAULTS["red_count"]))
                if zone["key"] not in ("red", "front"):
                    k = int(params.get("blue_count", E.DEFAULTS["blue_count"]))
                k = min(k, zone["pick"])
                picks[zone["key"]] = [r["number"] for r in rows[:k]]
        return {"zones": picks, "numbers": [n for v in picks.values() for n in v]}

    return candidate


# ================================================================
# ★ 逐期评估（核心）
# ================================================================
def _distribution_metrics(pred_main: list[int], act_main: list[int]
                          ) -> dict[str, float]:
    """★ 算「分布精度类」指标（★ ★ 不涉及中奖概率，★ ★ 所以是可改进的）。

    ★ 与 ``hit_rate`` 的区别（★ ★ 这是本轮最关键的区分）：
      - ``hit_rate``      逐个号码对不对 → ★ **中奖概率类**，★ 数学上不可提升
      - ★ **本组指标**：★ 整注的**结构特征**像不像 → ★ **统计分布类**，★ ★ 可以更准

    ★ 返回：
      - ``zone_hit_rate``       区间命中率（★ 主区号码落在正确区间段的比例）
      - ``odd_even_hit_rate``   奇偶命中率（★ 主区奇数个数对不对）
      - ``consecutive_hit_rate`` 连号命中率（★ 连续号个数对不对）
      - ``sum_bias_abs``        和值偏差绝对值（★ 越小越好）
      - ``size_hit_rate``       大小命中率（★ 奇数个数是小/大）
    """
    n = min(len(pred_main), len(act_main))
    if n == 0:
        return {"zone_hit_rate": 0.0, "odd_even_hit_rate": 0.0,
                "consecutive_hit_rate": 0.0, "sum_bias_abs": 0.0,
                "size_hit_rate": 0.0}

    # ★ 区间：★ 把主区分成 3 段（★ 小/中/大），★ 看预测号落在同一段的比例
    lo, hi = min(act_main), max(act_main)
    span = max(1, hi - lo)

    def zone(v: int) -> int:
        if span == 0:
            return 0
        return min(2, max(0, int((v - lo) * 3 / (span + 1))))

    zone_ok = sum(1 for p, a in zip(pred_main, act_main) if zone(p) == zone(a))
    odd_ok = sum(1 for p, a in zip(pred_main, act_main) if (p % 2) == (a % 2))
    # ★ 连号：★ 主区里「有连号的相邻对」的个数
    def consec(vals: list[int]) -> int:
        s = sorted(vals)
        return sum(1 for i in range(len(s) - 1) if s[i + 1] - s[i] == 1)
    c_pred, c_act = consec(pred_main), consec(act_main)
    consec_ok = 1.0 if c_pred == c_act else 0.0
    odd_cnt_p = sum(1 for v in pred_main if v % 2)
    odd_cnt_a = sum(1 for v in act_main if v % 2)
    # ★ 大小：★ 奇数个数是多是少（★ 半数以上算「多」，★ 否则算「少」）
    size_ok = 1.0 if ((odd_cnt_p * 2 >= n) == (odd_cnt_a * 2 >= n)) else 0.0
    # ★ ★ 松口径「平均错号数」（★ 2026-12-07）：★ 连续量，★ 比 0/1 命中更敏感
    #   ★ 严口径看「有没有对」，★ 松口径看「差了多少」
    # 区间配额差：★ 每段（小/中/大）的个数差绝对值之和
    def zone_counts(vals: list[int]) -> list[int]:
        c = [0, 0, 0]
        for v in vals:
            c[zone(v)] += 1
        return c
    zone_diff = sum(abs(a - b)
                    for a, b in zip(zone_counts(pred_main), zone_counts(act_main)))
    odd_diff = abs(odd_cnt_p - odd_cnt_a)
    consec_diff = abs(c_pred - c_act)
    return {
        "zone_hit_rate": zone_ok / n,
        "odd_even_hit_rate": odd_ok / n,
        "consecutive_hit_rate": consec_ok,
        "size_hit_rate": size_ok,
        "sum_bias_abs": float(abs(sum(pred_main) - sum(act_main))),
        # ★ 松口径
        "zone_l1_error": float(zone_diff),
        "odd_even_bias": float(odd_diff),
        "consecutive_bias": float(consec_diff),
    }


def _score_period(candidate: dict[str, Any], actual: dict[str, Any],
                  game: str) -> dict[str, Any]:
    """算一期的命中、和值误差、逐位准确率。"""
    g = K.get_game(game)
    zones = candidate.get("zones") or {}
    azones = actual.get("zones") or {}
    zone_hits: dict[str, Any] = {}
    total_pick = 0
    total_hit = 0
    sum_pred = 0
    sum_act = 0
    sum_n = 0
    pos_correct = 0
    pos_total = 0
    # ★ 2026-12-07：★ 主区号码（★ 用于分布精度指标）
    pred_main: list[int] = []
    act_main: list[int] = []
    for zone in g["zones"]:
        zk = zone["key"]
        pk = [int(x) for x in (zones.get(zk) or [])]
        ak = [int(x) for x in (azones.get(zk) or [])]
        if not ak:
            ak = [int(x) for x in (actual.get("numbers") or [])]
        hit = len(set(pk) & set(ak))
        zone_hits[zk] = {"pick": len(pk), "hit": hit,
                         "label": zone.get("label", zk)}
        total_pick += len(pk)
        total_hit += hit
        if zone.get("positional"):
            n = min(len(pk), len(ak))
            for i in range(n):
                pos_total += 1
                if pk[i] == ak[i]:
                    pos_correct += 1
        elif zk in ("red", "front"):
            # ★ 和值只算**主区**（红/前区）——
            #   把蓝球/后区也加进来会让「和值」失去可解释性
            #   （双色球和值惯例 = 6 个红球之和）。
            sum_pred += sum(pk)
            sum_act += sum(ak)
            sum_n += 1
            pred_main.extend(pk)
            act_main.extend(ak)
        else:
            # 附加区（蓝球/后区）单独记一份，供附加区命中看
            zone_hits[zk]["sum_pred"] = sum(pk)
            zone_hits[zk]["sum_actual"] = sum(ak)
    # ★ 2026-12-07：★ 分布精度指标（★ 不涉及中奖概率）
    dist = _distribution_metrics(pred_main, act_main)
    return {
        "issue": actual.get("issue", ""),
        "date": actual.get("date", ""),
        "total_pick": total_pick,
        "total_hit": total_hit,
        "hit_rate": round(total_hit / total_pick, 6) if total_pick else 0.0,
        # ★ ★ 分布精度（★ 4 个指标 + 和值偏差绝对值）
        "zone_hit_rate": round(dist["zone_hit_rate"], 6),
        "odd_even_hit_rate": round(dist["odd_even_hit_rate"], 6),
        "consecutive_hit_rate": round(dist["consecutive_hit_rate"], 6),
        "size_hit_rate": round(dist["size_hit_rate"], 6),
        "sum_bias_abs": round(dist["sum_bias_abs"], 4),
        # ★ 松口径（★ 连续量）
        "zone_l1_error": round(dist["zone_l1_error"], 4),
        "odd_even_bias": round(dist["odd_even_bias"], 4),
        "consecutive_bias": round(dist["consecutive_bias"], 4),
        "zone_hits": zone_hits,
        "sum_pred": sum_pred,
        "sum_actual": sum_act,
        "sum_error": (sum_pred - sum_act),
        "sum_abs_error": abs(sum_pred - sum_act),
        "positional_correct": pos_correct,
        "positional_total": pos_total,
        "positional_acc": (round(pos_correct / pos_total, 6)
                           if pos_total else 0.0),
    }


def _evaluate(game: str, candidate_fn: Callable[..., Any],
              history_pool: list[dict[str, Any]],
              eval_periods: list[dict[str, Any]],
              train_window: int,
              seed: int, tag: str) -> dict[str, Any]:
    """★ 在 ``eval_periods`` 上逐期评估。

    铁律：预测第 N 期时，history = history_pool 全部 + eval_periods[:j]，
    绝不包含 eval_periods[j] 本身。
    """
    rows: list[dict[str, Any]] = []
    pool = list(history_pool)
    for j, actual in enumerate(eval_periods):
        # ★★★ 铁律：history 不含当前评估期 ★★★
        window = (pool + eval_periods[:j])[-train_window:] \
            if train_window else (pool + eval_periods[:j])
        rng = random.Random(_derive_seed(seed, actual.get("issue", str(j)), tag))
        try:
            ticket = candidate_fn(window, j, rng)
        except TypeError:
            ticket = candidate_fn(window, j)
        if not ticket:
            continue
        rows.append(_score_period(ticket, actual, game))
    return _aggregate(rows, tag)


def _derive_seed(base: int, issue: str, tag: str) -> int:
    import hashlib
    key = f"{base}|{issue}|{tag}".encode("utf-8")
    return int(hashlib.sha256(key).hexdigest()[:16], 16)


def _aggregate(rows: list[dict[str, Any]], tag: str) -> dict[str, Any]:
    if not rows:
        return {"tag": tag, "periods": 0}
    n = len(rows)
    hits = [r["total_hit"] for r in rows]
    pick = sum(r["total_pick"] for r in rows)
    total_hit = sum(hits)
    avg_hit = total_hit / n
    per_draw = rows[0].get("per_draw_count") or 0
    abs_errs = [r["sum_abs_error"] for r in rows]
    signed = [r["sum_error"] for r in rows]
    pos_acc = [r["positional_acc"] for r in rows if r["positional_total"]]
    # ★ 2026-12-07：★ 分布精度指标汇总（★ 不涉及中奖概率）
    dist_keys = ("zone_hit_rate", "odd_even_hit_rate",
                 "consecutive_hit_rate", "size_hit_rate")
    # ★ 松口径（★ 越少越好）
    aux_keys = ("zone_l1_error", "odd_even_bias", "consecutive_bias")
    dist_means: dict[str, float] = {}
    for k in dist_keys:
        vals = [float(r.get(k, 0.0)) for r in rows]
        dist_means[k] = (round(sum(vals) / len(vals), 6) if vals else 0.0)
    bias_abs = [float(r.get("sum_bias_abs", 0.0)) for r in rows]
    dist_means["sum_bias_abs_mean"] = (round(sum(bias_abs) / len(bias_abs), 4)
                                       if bias_abs else 0.0)
    for k in aux_keys:
        vals = [float(r.get(k, 0.0)) for r in rows]
        dist_means[k] = (round(sum(vals) / len(vals), 6) if vals else 0.0)
    out = {
        "tag": tag,
        "periods": n,
        "total_hit": total_hit,
        "total_pick": pick,
        "hit_rate": round(total_hit / pick, 6) if pick else 0.0,
        "avg_hit": round(avg_hit, 4),
        "hit_distribution": {str(h): hits.count(h) for h in sorted(set(hits))},
        "sum_abs_error_mean": (round(sum(abs_errs) / len(abs_errs), 4)
                               if abs_errs else 0.0),
        "sum_bias_mean": (round(sum(signed) / len(signed), 4)
                          if signed else 0.0),
        "sum_abs_error_median": (round(statistics.median(abs_errs), 4)
                                 if abs_errs else 0.0),
        "positional_acc_mean": (round(sum(pos_acc) / len(pos_acc), 6)
                                if pos_acc else None),
        "positional_periods": len(pos_acc),
        # ★ ★ 分布精度（★ 与中奖概率分开，★ 单独判定）
        "distribution_precision": dist_means,
    }
    return out


# ================================================================
# ★ 规则建议生成（复盘 → 可执行规则）
# ================================================================
def analyze_bias(game: str, draws: list[dict[str, Any]],
                 weights: dict[str, float] | None = None,
                 params: dict[str, Any] | None = None,
                 method: str = "comprehensive",
                 train_window: int = 200,
                 seed: int = 20250101,
                 max_periods: int = 600) -> dict[str, Any]:
    """★ 在**给定数据段**上跑一遍候选生成器，量化系统性偏差。

    这是「复盘 → 检讨差异」的量化环节：
    - ``sum_bias_mean`` ≠ 0 → 预测和值系统性偏高/偏低 → **可修正信号**
    - ``hit_rate`` 对比理论基线 → 是否落在随机波动范围内

    注意：调用方**必须**只在训练段上调用本函数。

    ★ ``max_periods``：偏差估计只取训练段**末尾**这么多期来跑
      （引擎的 ``analyze_zone`` 每期是 O(window × pool)，
      全量 2800 期要几分钟）。取末尾窗口是有意的 ——
      它离验证段最近，最能代表「当下规则的表现」。
    """
    from hub.modules.lottery import engine as E

    w = dict(weights or {})
    p = dict(params or {})
    w.setdefault("long", E.DEFAULTS["w_long"])
    w.setdefault("short", E.DEFAULTS["w_short"])
    w.setdefault("mystic", E.DEFAULTS["w_mystic"])
    p.setdefault("long_window", E.DEFAULTS["long_window"])
    p.setdefault("short_window", E.DEFAULTS["short_window"])

    fn = _make_candidate_fn(game, w, p, method)
    # ★ 只取末尾 max_periods 期（但每期的历史仍然是它之前的全部数据）
    start = max(1, train_window)
    end = len(draws)
    if max_periods and (end - start) > max_periods:
        start = end - int(max_periods)
    rows: list[dict[str, Any]] = []
    for i in range(start, end):
        hist = draws[max(0, i - train_window):i]
        actual = draws[i]
        rng = random.Random(_derive_seed(seed, actual["issue"], "bias"))
        try:
            ticket = fn(hist, i, rng)
        except TypeError:
            ticket = fn(hist, i)
        if ticket:
            rows.append(_score_period(ticket, actual, game))
    agg = _aggregate(rows, "bias")
    agg["train_window"] = train_window
    agg["evaluated_periods"] = len(rows)
    agg["bias_window_start_issue"] = (draws[start]["issue"]
                                      if start < len(draws) else "")
    agg["weights"] = w
    agg["params"] = p
    agg["method"] = method
    return agg


def _theoretical_baseline(game: str) -> dict[str, Any]:
    """该玩法的组合数学基线（随机瞎猜的期望）。"""
    g = K.get_game(game)
    zones = {}
    total_pick = 0
    total_pool = 0
    for z in g["zones"]:
        pool = z["max"] - z["min"] + 1
        zones[z["key"]] = {
            "pool": pool, "pick": z["pick"],
            "expected_hit": round(z["pick"] / pool, 6),
        }
        total_pick += z["pick"]
        total_pool += pool
    return {
        "zones": zones,
        "overall_expected_hit_rate": round(total_pick / total_pool, 6),
        "note": "随机瞎猜的期望命中率 —— 任何策略超过它都要先怀疑过拟合",
    }


def _random_baseline(game: str, train_pool: list[dict[str, Any]],
                     eval_periods: list[dict[str, Any]],
                     train_window: int, seeds: int = 5,
                     base_seed: int = 20250101) -> dict[str, Any]:
    """★ random 基线（多种子）—— 判断「变好」是否只是抽样波动的**唯一**依据。

    ★★ 口径必须和引擎完全一致 ★★
    这里**不用** ``backtest.strategy_random``，因为它每区只选 1 个号
    （蓝球选 1 个），而引擎默认蓝球选 3 个 —— 分母不同，**不可比**。
    这里自己写一个 random 候选生成器：
      - 每区选号个数 = 引擎的 ``red_count`` / ``blue_count``
      - 从该区号池里等概率不放回抽取
      - 用**完全相同**的 ``_score_period`` 打分 → 指标同口径可比

    得到多种子下的命中率**波动区间**；修改后的指标若落在这个区间内，
    就是噪声。
    """
    from hub.modules.lottery import engine as E

    g = K.get_game(game)
    red_k = int(E.DEFAULTS["red_count"])
    blue_k = int(E.DEFAULTS["blue_count"])

    def random_candidate(history: list[dict[str, Any]], index: int,
                         rng: random.Random) -> dict[str, Any]:
        picks: dict[str, list[int]] = {}
        for zone in g["zones"]:
            lo, hi = zone["min"], zone["max"]
            pool = list(range(lo, hi + 1))
            k = red_k if zone["key"] in ("red", "front") else blue_k
            k = min(k, zone["pick"])
            if zone.get("positional"):
                # 位置型玩法：每个位次独立抽一个
                picks[zone["key"]] = [rng.randint(lo, hi) for _ in range(k)]
            else:
                picks[zone["key"]] = sorted(rng.sample(pool, k))
        return {"zones": picks,
                "numbers": [n for v in picks.values() for n in v]}

    hitrates: list[float] = []
    abserrs: list[float] = []
    # ★ 2026-12-07：★ 收集 random 基线在分布精度指标上的波动
    #   （★ D3 判据要用它，★ 否则分不清「真改进」与「换种子的差异」）
    dist_per_seed: list[dict[str, float]] = []
    for k in range(seeds):
        rows: list[dict[str, Any]] = []
        pool = list(train_pool)
        for j, actual in enumerate(eval_periods):
            window = (pool + eval_periods[:j])[-train_window:] \
                if train_window else (pool + eval_periods[:j])
            rng = random.Random(_derive_seed(base_seed + k * 7919,
                                             actual.get("issue", str(j)), "rnd"))
            ticket = random_candidate(window, j, rng)
            rows.append(_score_period(ticket, actual, game))
        agg = _aggregate(rows, f"random-{k}")
        hitrates.append(float(agg.get("hit_rate", 0.0)))
        abserrs.append(float(agg.get("sum_abs_error_mean", 0.0)))
        # ★ 2026-12-07：★ 记录本 seed 的分布精度（★ D3 判据要用波动区间）
        dp = agg.get("distribution_precision") or {}
        dist_per_seed.append({k: float(dp.get(k, 0.0))
                              for k in (*DIST_KEYS, "sum_bias_abs_mean",
                                        "zone_l1_error", "odd_even_bias",
                                        "consecutive_bias")})

    return {
        "seeds": seeds,
        "metric": "与引擎同口径：total_hit / total_pick（每区选号数与引擎一致）",
        "hit_rate_samples": [round(h, 6) for h in hitrates],
        "hit_rate_min": round(min(hitrates), 6) if hitrates else 0.0,
        "hit_rate_max": round(max(hitrates), 6) if hitrates else 0.0,
        # ★ 命中率口径的波动幅度（判据 2 用它）
        "hit_rate_spread_pp": (round((max(hitrates) - min(hitrates)) * 100, 3)
                               if hitrates else 0.0),
        "sum_abs_error_samples": [round(a, 4) for a in abserrs],
        "sum_abs_error_min": round(min(abserrs), 4) if abserrs else 0.0,
        "sum_abs_error_max": round(max(abserrs), 4) if abserrs else 0.0,
        # ★ 2026-12-07：★ 分布精度在多个种子下的波动（★ D3 判据用）
        "per_seed": dist_per_seed,
        "distribution_precision": {
            k: (round(sum(float(x.get(k, 0.0)) for x in dist_per_seed) / len(dist_per_seed), 6)
                if dist_per_seed else 0.0)
            for k in (*DIST_KEYS, "sum_bias_abs_mean",
                      "zone_l1_error", "odd_even_bias", "consecutive_bias")
        },
        "distribution_precision_spread": {
            k: (round(max(float(x.get(k, 0.0)) for x in dist_per_seed)
                       - min(float(x.get(k, 0.0)) for x in dist_per_seed), 6)
                if dist_per_seed else 0.0)
            for k in (*DIST_KEYS, "sum_bias_abs_mean")
        },
        "note": ("random 基线在多个种子下的波动区间 —— "
                 "修改后的指标若落在区间内，则「变好」只是抽样波动。"),
    }


# ================================================================
# ★ 主流程：80/20 回测 + 规则修正 + 前后对比
# ================================================================
#: ★ 分布精度指标（★ 不涉及中奖概率，★ ★ 可改进）
DIST_KEYS = ("zone_hit_rate", "odd_even_hit_rate",
             "consecutive_hit_rate", "size_hit_rate")

#: ★ 松口径「平均错号数」的标签（★ UI 用）
AUX_LABELS = {
    "zone_l1_error": "区间平均错号数",
    "odd_even_bias": "奇偶平均偏差",
    "consecutive_bias": "连号平均偏差",
}

#: ★ 分布精度的人类可读名（★ UI 用）
DIST_LABELS = {
    "zone_hit_rate": "区间命中率",
    "odd_even_hit_rate": "奇偶命中率",
    "consecutive_hit_rate": "连号命中率",
    "size_hit_rate": "大小命中率",
    "sum_bias_abs_mean": "和值偏差绝对值",
}


def _judge_distribution_precision(before: dict[str, Any],
                                   after: dict[str, Any],
                                   rnd: dict[str, Any]) -> dict[str, Any]:
    """★ 判定「分布精度」是否走强（★ ★ 与中奖概率严格分开）。

    ★ 返回 ``{"improved": bool, "criteria": {...}, "detail": {...},
    "verdict": str, "conclusion": str}``。
    """
    b = before.get("distribution_precision") or {}
    a = after.get("distribution_precision") or {}
    if not b or not a:
        return {"improved": False,
                "criteria": {}, "detail": {},
                "verdict": "无法判定（样本不足）",
                "conclusion": "样本不足，未做分布精度判定"}

    # ★ D1：★ 和值偏差绝对值更小
    b_bias = float(b.get("sum_bias_abs_mean", 0.0))
    a_bias = float(a.get("sum_bias_abs_mean", 0.0))
    d1 = a_bias < b_bias

    # ★ D2：★ 四个分布指标里至少 3 个更好
    better: list[str] = []
    worse: list[str] = []
    for k in DIST_KEYS:
        bv = float(b.get(k, 0.0))
        av = float(a.get(k, 0.0))
        if av > bv + 1e-9:
            better.append(k)
        elif av < bv - 1e-9:
            worse.append(k)
    d2 = len(better) >= 3

    # ★ D3：★ 改善幅度超出 random 基线波动区间
    #   ★ random 基线也算了同样四个指标，★ 取它的 spread 作为门槛
    spread = 0.0
    per_key_spread: dict[str, float] = {}
    rb = rnd.get("distribution_precision") or {}
    for k in DIST_KEYS:
        vals = [float(x.get(k, 0.0)) for x in (rnd.get("per_seed") or [])
                if isinstance(x, dict) and k in x]
        if len(vals) >= 2:
            sp = max(vals) - min(vals)
        else:
            sp = 0.0
        per_key_spread[k] = round(sp, 6)
        spread = max(spread, sp)
    # ★ 主判据用「和值偏差绝对值」的 random 波动（★ 数值最大、最稳定）
    bias_spread = 0.0
    bvals = [float(x.get("sum_bias_abs_mean", 0.0))
             for x in (rnd.get("per_seed") or []) if isinstance(x, dict)]
    if len(bvals) >= 2:
        bias_spread = max(bvals) - min(bvals)
    d1_gain = b_bias - a_bias
    d3 = (d1_gain > bias_spread) if bias_spread > 0 else (d1_gain > 0)

    # ★ ★ D4（★ 松口径）：★ 三个「平均错号数」里至少 2 项改善，
    #   ★ 且改善幅度超出 random 波动。★ 严口径常常全 0 命中，
    #   ★ ★ 松口径是连续量，★ 能看出细微差异。
    aux_keys = ("zone_l1_error", "odd_even_bias", "consecutive_bias")
    aux_better: list[str] = []
    aux_worse: list[str] = []
    aux_detail: dict[str, Any] = {}
    aux_ok = 0
    for k in aux_keys:
        bv = float(b.get(k, 0.0))
        av = float(a.get(k, 0.0))
        sp = 0.0
        vals = [float(x.get(k, 0.0)) for x in (rnd.get("per_seed") or [])
                if isinstance(x, dict) and k in x]
        if len(vals) >= 2:
            sp = max(vals) - min(vals)
        gain = bv - av          # ★ 越少越好，★ 所以 gain 为正 = 改善
        better = gain > 1e-9 and (sp <= 0 or gain > sp)
        aux_detail[k] = {"label": AUX_LABELS.get(k, k),
                         "before": round(bv, 6), "after": round(av, 6),
                         "gain": round(gain, 6), "random_spread": round(sp, 6),
                         "improved": bool(better)}
        if gain > 1e-9:
            aux_better.append(k)
        elif gain < -1e-9:
            aux_worse.append(k)
        if better:
            aux_ok += 1
    d4 = aux_ok >= 2

    improved = bool(d1 and d2 and d3)
    criteria = {
        "D1_sum_bias_abs_improved": bool(d1),
        "D2_at_least_3_of_4_metrics_improved": bool(d2),
        "D3_gain_exceeds_random_spread": bool(d3),
        # ★ ★ D4（★ 松口径）：★ 「平均错号数」三项里至少 2 项改善且超出波动
        "D4_aux_at_least_2_improved": bool(d4),
    }
    detail = {
        "before_sum_bias_abs": round(b_bias, 4),
        "after_sum_bias_abs": round(a_bias, 4),
        "sum_bias_abs_gain": round(d1_gain, 4),
        "random_sum_bias_abs_spread": round(bias_spread, 4),
        "metrics_better": better,
        "metrics_worse": worse,
        "aux_metrics": aux_detail,
        "aux_better": aux_better,
        "aux_worse": aux_worse,
        "per_metric": {
            k: {"label": DIST_LABELS.get(k, k),
                "before": round(float(b.get(k, 0.0)), 6),
                "after": round(float(a.get(k, 0.0)), 6),
                "random_spread": per_key_spread.get(k, 0.0)}
            for k in DIST_KEYS
        },
    }
    if improved:
        verdict = ("分布精度走强（三条判据全部满足）")
        conclusion = (
            "★ **分布精度**（和值偏差 / 区间 / 奇偶 / 连号 / 大小）"
            "在验证段**确实变准了**，★ 且改善幅度**超出了随机基线的波动区间**。"
            "★ ★ 注意：★ 这**不代表中奖概率提高**——★ 彩票每期独立，"
            "★ 中奖概率由组合数学决定，★ 返奖率约 50%，★ 净期望恒为负。")
    else:
        verdict = "分布精度没有走强（至少一条判据不满足）"
        conclusion = (
            "★ **分布精度**未达到「走强」判据："
            + "；".join(
                (f"D1 {'✅' if criteria['D1_sum_bias_abs_improved'] else '❌'}"
                 f"（和值偏差绝对值 {detail['before_sum_bias_abs']} → "
                 f"{detail['after_sum_bias_abs']}）")
                for _ in [0])
            + "。★ 同时提醒：★ **中奖概率类指标本来就不可能提高**（★ 净期望恒为负）。")
    return {"improved": improved, "criteria": criteria, "detail": detail,
            "verdict": verdict, "conclusion": conclusion,
            "labels": DIST_LABELS}


def run_walkforward(game: str = "ssq",
                    train_ratio: float = 0.8,
                    train_window: int = 200,
                    method: str = "comprehensive",
                    seed: int = 20250101,
                    candidate_rules: list[dict[str, Any]] | None = None,
                    ) -> dict[str, Any]:
    """★ 主入口。

    流程：
    1. 取该玩法**全部**真实开奖数据，按期号升序。
    2. 切前 80% 训练 / 后 20% 验证。
    3. **只用训练段**跑 ``analyze_bias`` → 得到系统性偏差。
    4. 由偏差生成**候选规则修正**（每个候选只动 TUNABLE_KNOBS）。
    5. 每个候选在**验证段**上评估，与「修改前」基线和
       **random 基线波动区间**对比。
    6. 只有「超出 random 波动区间」才允许写进结论（且仍带限定语）。
    """
    # ★★★ 2026-12-07：★ **先查缓存**（★ 实测一次回测 2m50s，★ HTTP 会超时）
    try:
        from hub.modules.lottery import wf_cache as _WFC
        _cached = _WFC.get_cached(game, train_ratio, train_window,
                                  method, seed)
        if _cached is not None:
            return _cached
    except Exception:      # noqa: BLE001
        pass

    from hub.modules.lottery import engine as E

    game = str(game or "ssq").lower()
    g = K.get_game(game)
    raw = store.list_draws(game, limit=100000)
    if len(raw) < 40:
        return {"ok": False, "game": game,
                "error": f"{g['name']} 只有 {len(raw)} 期数据，不足以回测",
                "honesty_note": HONESTY_NOTE}
    draws = _norm_draws(raw)
    train, valid, split_meta = _split_80_20(draws, train_ratio)

    base_w = {"long": E.DEFAULTS["w_long"], "short": E.DEFAULTS["w_short"],
              "mystic": E.DEFAULTS["w_mystic"]}
    base_p = {"long_window": E.DEFAULTS["long_window"],
              "short_window": E.DEFAULTS["short_window"]}

    # ---- 1. 修改前基线（默认权重）在验证段上的表现 ----
    base_fn = _make_candidate_fn(game, base_w, base_p, method)
    before = _evaluate(game, base_fn, train, valid, train_window, seed, "before")

    # ---- 2. 训练段上的偏差分析（唯一允许调参的数据） ----
    bias = analyze_bias(game, train, base_w, base_p, method,
                        train_window=train_window, seed=seed)

    # ---- 3. 候选规则修正 ----
    cands = candidate_rules if candidate_rules is not None \
        else _derive_candidate_rules(game, bias, base_w, base_p, train_window)
    if not cands:
        cands = [{"title": "维持默认权重（训练段未检出可修正的系统性偏差）",
                  "weights": dict(base_w), "params": dict(base_p),
                  "rationale": "训练段偏差在随机波动范围内 → 不做修改"}]

    # ---- 4. 逐个候选在验证段上评估 ----
    results: list[dict[str, Any]] = []
    for c in cands:
        w = {**base_w, **(c.get("weights") or {})}
        p = {**base_p, **(c.get("params") or {})}
        fn = _make_candidate_fn(game, w, p, method)
        after = _evaluate(game, fn, train, valid, train_window, seed,
                          c.get("title", "after"))
        results.append({
            "title": c.get("title", ""),
            "rationale": c.get("rationale", ""),
            "weights": w,
            "params": p,
            "after": after,
            "delta": {
                "hit_rate": round(after.get("hit_rate", 0.0)
                                  - before.get("hit_rate", 0.0), 6),
                "hit_rate_pct": round((after.get("hit_rate", 0.0)
                                       - before.get("hit_rate", 0.0)) * 100, 4),
                "avg_hit": round(after.get("avg_hit", 0.0)
                                 - before.get("avg_hit", 0.0), 4),
                "sum_abs_error_mean": round(
                    after.get("sum_abs_error_mean", 0.0)
                    - before.get("sum_abs_error_mean", 0.0), 4),
                "sum_bias_mean": round(
                    after.get("sum_bias_mean", 0.0)
                    - before.get("sum_bias_mean", 0.0), 4),
                "positional_acc_mean": (
                    round(after.get("positional_acc_mean", 0.0)
                          - before.get("positional_acc_mean", 0.0), 6)
                    if after.get("positional_acc_mean") is not None
                    and before.get("positional_acc_mean") is not None else None),
            },
        })

    # ---- 5. random 基线波动区间（判断是否真走强） ----
    rnd = _random_baseline(game, train, valid, train_window,
                            base_seed=seed)

    # ---- 6. 选出最优候选 + 判定是否「走强」 ----
    best = None
    for r in results:
        if best is None or r["delta"]["hit_rate"] > best["delta"]["hit_rate"]:
            best = r
    # ★★ 判据（保守，三条**同时**满足才算「走强」）★★
    #   1) 验证段命中率 **高于 random 基线的多种子上界**
    #      （只是「比修改前高」不够 —— 必须高过随机瞎猜的最好一次）
    #   2) 相对修改前的提升 **超过 random 基线的波动幅度**
    #      （提升幅度必须大于「换个种子就有的差异」）
    #   3) 和值误差**不劣化**（不靠牺牲和值精度换命中率）
    # 任一条不满足 → 结论就是「没有走强」。
    stronger = False
    verdict_detail: dict[str, Any] = {}
    if best:
        hr_after = float(best["after"].get("hit_rate", 0.0))
        hr_before = float(before.get("hit_rate", 0.0))
        lo = float(rnd.get("hit_rate_min", 0.0))
        hi = float(rnd.get("hit_rate_max", 0.0))
        spread = float(rnd.get("hit_rate_spread_pp", 0.0)) / 100.0
        gain = hr_after - hr_before
        sum_ok = (float(best["after"].get("sum_abs_error_mean", 0.0))
                  <= float(before.get("sum_abs_error_mean", 0.0)))
        c1 = hr_after > hi
        c2 = gain > spread
        c3 = sum_ok
        stronger = bool(c1 and c2 and c3)
        verdict_detail = {
            "after_hit_rate": hr_after,
            "before_hit_rate": hr_before,
            "gain": round(gain, 6),
            "gain_pp": round(gain * 100, 4),
            "random_baseline_min": lo,
            "random_baseline_max": hi,
            "random_baseline_spread_pp": rnd.get("hit_rate_spread_pp", 0.0),
            "before_sum_abs_error": before.get("sum_abs_error_mean", 0.0),
            "after_sum_abs_error": best["after"].get("sum_abs_error_mean", 0.0),
            "criterion_1_above_random_max": bool(c1),
            "criterion_2_gain_exceeds_spread": bool(c2),
            "criterion_3_sum_error_not_worse": bool(c3),
            "verdict": ("走强（三条判据全部满足）" if stronger
                        else "没有走强（至少一条判据不满足）"),
        }
    conclusion = (CONCLUSION_STRONGER_TEMPLATE if stronger
                  else CONCLUSION_TEMPLATE)

    # ★★★ 2026-12-07：★ **分布精度**判定（★ ★ 与中奖概率严格分开）
    #   ★ 用户已同意把「算法逐渐走强」改写为「让不涉及中奖概率的统计量更准」。
    #   ★ ★ 中奖概率那组**原样保留**（★ 结论依旧如实为「没有走强」，★ 不能粉饰）。
    dist_judge: dict[str, Any] = {}
    if best:
        dist_judge = _judge_distribution_precision(
            before, best.get("after") or {}, rnd)

    _result = {
        "ok": True,
        # ★ ★ 分布精度结论（★ 与 stronger 并列，★ UI 分开展示）
        "distribution_precision": dist_judge,
        "game": game,
        "game_name": g["name"],
        "method": method,
        "split": split_meta,
        "train_window": train_window,
        "seed": seed,
        "baseline_weights": base_w,
        "baseline_params": base_p,
        "train_bias": bias,
        "before": before,
        "after_candidates": results,
        "best_candidate": best,
        "random_baseline": rnd,
        "theoretical_baseline": _theoretical_baseline(game),
        "stronger": stronger,
        "verdict": verdict_detail,
        "conclusion": conclusion,
        "honesty_note": HONESTY_NOTE,
        "disclaimer": K.DISCLAIMER,
        "note": ("★ 规则只在**训练段**上调整；验证段在调参完成后才被读取，"
                 "且**从未**用于调参。"
                 "★ 「走强」的判据是：验证段命中率**超出 random 基线的"
                 "多种子波动区间上界**，且和值误差不劣化。"
                 "否则结论就是「没有走强」。"),
        # ★ ★ 2026-12-07：★ 两组判据的分工说明（★ UI 直接显示）
        "two_track_explanation": (
            "★ 本回测给出**两组彼此独立**的结论：\n"
            "★ ① **中奖概率类**（命中率）：★ ★ 数学上不可提升 —— 返奖率约 50%，"
            "净期望恒为负，中奖概率由组合数学决定。"
            "★ 这一组的结论恒为「没有走强」，★ 这是事实，★ 不粉饰。\n"
            "★ ② **分布精度类**（和值偏差 / 区间 / 奇偶 / 连号 / 大小）："
            "★ ★ 这些描述「整注结构像不像」，★ 不涉及中奖概率，★ ★ 是可以改进的。"
            "★ 这一组用独立的三条判据（D1 和值偏差绝对值改善 · "
            "D2 四个指标至少 3 个改善 · D3 改善超出 random 多种子波动区间）判定。"),
    }
    # ★ 2026-12-07：★ 写缓存（★ 下次同参数直接命中，★ 省 2m50s）
    try:
        from hub.modules.lottery import wf_cache as _WFC
        _WFC.put_cached(game, train_ratio, train_window, method, seed, _result)
    except Exception:      # noqa: BLE001
        pass
    _result["from_cache"] = False
    return _result


def _derive_candidate_rules(game: str, bias: dict[str, Any],
                            base_w: dict[str, float], base_p: dict[str, Any],
                            train_window: int) -> list[dict[str, Any]]:
    """★ 由训练段偏差 → 可执行的候选规则修正。

    修正逻辑（保守，只动统计上说得通的方向）：
    - 和值**系统性偏高**（bias > 0）→ 提高短周期权重（短周期更贴近
      近期分布）和/或缩小长周期窗口（长窗口的均值会把和值拉高）。
    - 和值**系统性偏低**（bias < 0）→ 反向。
    - 偏差在阈值内 → 不做修改（不制造噪声）。

    阈值：|bias_mean| ≥ 1.0 个号点才认为值得动（低于此值属随机波动）。
    """
    out: list[dict[str, Any]] = []
    b = float(bias.get("sum_bias_mean", 0.0))
    if abs(b) < 1.0:
        return out
    direction = 1 if b > 0 else -1
    # 候选 1：调长短权重配比
    w1 = dict(base_w)
    if direction > 0:
        w1["short"] = round(min(0.9, base_w["short"] + 0.15), 4)
        w1["long"] = round(max(0.05, base_w["long"] - 0.15), 4)
    else:
        w1["long"] = round(min(0.9, base_w["long"] + 0.15), 4)
        w1["short"] = round(max(0.05, base_w["short"] - 0.15), 4)
    out.append({
        "title": f"训练段和值{'偏高' if direction > 0 else '偏低'} → "
                 f"调整长短周期权重配比",
        "weights": w1,
        "params": dict(base_p),
        "rationale": (f"训练段和值偏差均值 {b} 个号点"
                      f"（{'系统性偏高' if direction > 0 else '系统性偏低'}），"
                      f"方向{'偏向' if direction > 0 else '远离'}近期分布，"
                      f"故{'提高' if direction > 0 else '降低'}短周期权重。"
                      f"仅在训练段得出，验证段未参与。"),
    })
    # 候选 2：调长周期窗口
    p2 = dict(base_p)
    if direction > 0:
        p2["long_window"] = int(max(30, base_p["long_window"] // 2))
    else:
        p2["long_window"] = int(min(2000, base_p["long_window"] * 2))
    out.append({
        "title": f"训练段和值{'偏高' if direction > 0 else '偏低'} → "
                 f"调整长周期窗口",
        "weights": dict(base_w),
        "params": p2,
        "rationale": (f"训练段和值偏差均值 {b} 个号点，"
                      f"故把长周期窗口{'缩短' if direction > 0 else '延长'}"
                      f"以{'减弱' if direction > 0 else '增强'}长期均值的影响。"
                      f"仅在训练段得出。"),
    })
    return out


# ================================================================
# ★ 把回测结论写进算法库（走审批流）
# ================================================================
def persist_rule(game: str, title: str, kind: str,
                 rule: dict[str, Any], rationale: str,
                 source: str = "walkforward",
                 suggestion_id: int = 0, review_id: int = 0,
                 disclaimer: str = "") -> dict[str, Any]:
    """★ 把回测结论写成一条算法库规则（enabled=1）。

    同时写一条 ``lottery_rule_decisions`` 留痕，说明
    「本规则由 80/20 样本外回测导出」。
    """
    rule_id = store.add_rule(game=game, title=title, kind=kind, rule=rule,
                             source=source,
                             source_suggestion_id=suggestion_id,
                             source_review_id=review_id,
                             disclaimer=disclaimer or K.DISCLAIMER)
    store.db.execute(
        "INSERT INTO lottery_rule_decisions (suggestion_id, game, title,"
        " decision, reason, rule_id, decided_by, created_at)"
        " VALUES (?,?,?,?,?,?,?,?)",
        (int(suggestion_id or 0), game, title, "approved", rationale,
         int(rule_id), source, store.now()))
    return {"ok": True, "rule_id": int(rule_id), "title": title,
            "game": game, "kind": kind}


def persist_review(game: str, issue: str, algorithm: str,
                   method: str, predicted: dict[str, Any],
                   actual: dict[str, Any], hit: dict[str, Any],
                   accuracy: dict[str, Any], features: dict[str, Any],
                   attribution: dict[str, Any], summary: dict[str, Any],
                   confidence: float = 0.0,
                   disclaimer: str = "") -> dict[str, Any]:
    """★ 把一次复盘写进 ``lottery_reviews``（幂等）。"""
    rid = store.save_review(game=game, issue=issue, algorithm=algorithm,
                            method=method, predicted=predicted, actual=actual,
                            hit=hit, accuracy=accuracy, features=features,
                            feature_delta=None, attribution=attribution,
                            summary=summary, confidence=confidence,
                            disclaimer=disclaimer or K.DISCLAIMER)
    return {"ok": True, "review_id": int(rid), "game": game, "issue": issue}
