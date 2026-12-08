"""彩票预判 · 组合数学库（mathlib）。

**这一层是纯数学，没有预测。**
------------------------------------------------------------------
本模块只做四件**可复算、可证明**的事：

1. ``calc_bet_count``   —— 复式/胆拖/追加的**精确注数与票价**（``math.comb``）
2. ``digit_sum_bets``   —— 数字型玩法的**和值包号**注数（根治「逐位取号」）
3. ``rotation_matrix``  —— **贪心集合覆盖**的缩水矩阵（保证「中 N 保 M」）
4. ``shrink``           —— 组合过滤（和值/跨度/奇偶/连号/杀号）

**方法论来源（借鉴，不逐字复制）**
----------------------------------
- ``ai-caipiao``（MIT）：组合数学 + 贪心集合覆盖 + 组合过滤的**思路**
- ``lotterycn``（MIT）：滚动窗口回测 + 捕获率指标（见 ``backtest.py``）
- ``IOI-LottoLab``（MIT）：开奖前锁定台账 + 可复现随机种子（见 ``store.py``）

**⚠️ 诚实性（必须遵守）**
----------------------------------
本模块产出的一切都是**数学事实**（注数、组合数、覆盖保证），
**不是**中奖概率预测。彩票开奖是独立随机事件，
任何选号方法的中奖概率**完全相同** —— 见 ``HONESTY_NOTE``。

**★ 3D 的「和值包号」为什么重要**
----------------------------------
用户报过「3D 球结果是 555、999」—— 那是「每位独立取同一个位次」的
错误思路。**正解是按和值包号**：和值 13 覆盖 75 注具体号码，
一次买下「和值=13」这个**事件**下的全部组合。
和值包号是**组合数学的集合覆盖**，不是逐位猜测。
"""
from __future__ import annotations

import itertools
from math import comb
from typing import Any, Iterable

from hub.modules.lottery import knowledge as K

# ================================================================
# 诚实性文案（全模块共用）
# ================================================================
HONESTY_NOTE = (
    "所有策略的期望收益与随机选号完全相同（返奖率约 50%，净期望为负）。"
    "历史频率不改变下一期的概率。本工具只做组合数学计算和统计分析，"
    "不提高中奖概率。请理性购彩。"
)

# 短版（用于表格行 / 摘要）
HONESTY_NOTE_SHORT = "组合数学计算，非中奖概率预测。期望收益恒为负，请理性购彩。"


# ================================================================
# 彩种 → (主区选几个, 主区池大小, 副区选几个, 副区池大小, 票价)
# ================================================================
# ssq : 红 6/33 + 蓝 1/16，单注 2 元
# dlt : 前 5/35 + 后 2/12，单注 2 元（追加 3 元）
# qlc : 基本号 7/30 + 特别号 1/30，单注 2 元
# 数字型（3d/pl3/pl5）：每位 0-9，直选 2 元
GAME_MATH_SPEC: dict[str, dict[str, Any]] = {
    "ssq": {"main_pick": 6, "main_pool": 33, "extra_pick": 1,
            "extra_pool": 16, "price": 2, "additional_price": 2,
            "main_label": "红球", "extra_label": "蓝球"},
    "dlt": {"main_pick": 5, "main_pool": 35, "extra_pick": 2,
            "extra_pool": 12, "price": 2, "additional_price": 3,
            "main_label": "前区", "extra_label": "后区"},
    "qlc": {"main_pick": 7, "main_pool": 30, "extra_pick": 1,
            "extra_pool": 30, "price": 2, "additional_price": 2,
            "main_label": "基本号", "extra_label": "特别号"},
}

DIGIT_GAMES = {"3d": 3, "pl3": 3, "pl5": 5, "qxc": 7}

# 数字型玩法的直选位次数（每位 0-9）→ 全组合数 10^n
DIGIT_TOTAL_COMBO = {"3d": 1000, "pl3": 1000, "pl5": 100000, "qxc": 10000000}

# 数字型玩法：和值范围 0..9*n
def digit_sum_range(digits: int) -> range:
    """某位数的和值可能取值范围（0 .. 9*位数）。"""
    return range(0, 9 * digits + 1)


# ★ 和值 → 有多少个具体号码组合
#   三位数（百十个 0-9）：和值 s 的组合数 = 把 s 分成 3 个 0..9 的方案数
#   这就是**组合数学的定值**（stars and bars 带上界修正）。
#   用 DP 算，避免 3 重循环。
def _digit_sum_counts(digits: int) -> dict[int, int]:
    """``{和值: 组合数}``，用 DP 递推（等价于多重集合计数）。

    令 ``dp[k][s]`` = 用 k 个 0..9 的数字凑出和值 s 的方案数。
    递推：``dp[k][s] = sum(dp[k-1][s-d] for d in 0..9)``。
    """
    dp: dict[int, int] = {0: 1}          # 用 0 个数字凑出和值 0 的方案数 = 1
    for _ in range(digits):
        nxt: dict[int, int] = {}
        for s, c in dp.items():
            for d in range(10):
                nxt[s + d] = nxt.get(s + d, 0) + c
        dp = nxt
    return dp


# 缓存（每个位数算一次）
_SUM_COUNT_CACHE: dict[int, dict[int, int]] = {}


def sum_counts_for(digits: int) -> dict[int, int]:
    """``{和值: 组合数}``（带缓存）。"""
    if digits not in _SUM_COUNT_CACHE:
        _SUM_COUNT_CACHE[digits] = _digit_sum_counts(digits)
    return _SUM_COUNT_CACHE[digits]


# ================================================================
# 1. 复式/胆拖/追加注数
# ================================================================
def calc_bet_count(game: str, main_count: int = 0, dan_count: int = 0,
                   extra_count: int = 0, extra_dan: int = 0,
                   additional: bool = False, mode: str = "direct",
                   sum_values: Iterable[int] | None = None) -> dict[str, Any]:
    """★ 复式/胆拖/追加的**精确注数与票价**。

    口径说明（★ 与官方「复式/胆拖」规则一致）：
    - **复式**：主区选 ``main_count`` 个号 → 注数 = C(main_count, 选几个)
    - **胆拖**：主区有 ``dan_count`` 个胆码 + ``main_count`` 个拖码
      → 注数 = C(main_count, 选几个 - dan_count)
    - 副区同理（``extra_dan`` 为副区胆码数）
    - **追加**（仅大乐透）：主票 2 元 + 追加票 3 元 = 5 元/注

    参数命名沿用「胆拖 = 主区胆码 + 主区拖码」的口径：
    ``main_count`` = 主区**拖码**数（或复式时的全部选号数），
    ``dan_count`` = 主区**胆码**数。

    返回：
        ``{bets, unit_price_cny, total_cost_cny, breakdown, ...}``
    """
    g = str(game or "").lower()
    mode = str(mode or "direct").lower()

    if g in DIGIT_GAMES:
        return _digit_bet_count(g, mode, sum_values)

    spec = GAME_MATH_SPEC.get(g)
    if not spec:
        raise ValueError(
            f"不支持的彩种：{game}（支持：{', '.join(GAME_MATH_SPEC)} "
            f"及数字型 {', '.join(DIGIT_GAMES)}）")

    main_pick = spec["main_pick"]
    extra_pick = spec["extra_pick"]
    need_main = main_pick - int(dan_count or 0)
    need_extra = extra_pick - int(extra_dan or 0)

    breakdown: dict[str, Any] = {}

    # ---- 主区 ----
    if need_main < 0:
        raise ValueError(f"{spec['main_label']}胆码数超过玩法要求（{main_pick} 个）")
    if main_count < need_main:
        raise ValueError(
            f"{spec['main_label']}至少需选满 {need_main} 个号码"
            f"（{main_pick} 选 − {dan_count} 胆）")
    main_combos = comb(int(main_count), need_main)
    breakdown[spec["main_label"]] = {
        "dan": int(dan_count or 0),
        "tuo": int(main_count),
        "need": need_main,
        "combinations": main_combos,
        "formula": f"C({main_count},{need_main})",
    }

    # ---- 副区 ----
    if extra_count < need_extra:
        raise ValueError(
            f"{spec['extra_label']}至少需选满 {need_extra} 个号码")
    extra_combos = comb(int(extra_count), need_extra)
    breakdown[spec["extra_label"]] = {
        "dan": int(extra_dan or 0),
        "tuo": int(extra_count),
        "need": need_extra,
        "combinations": extra_combos,
        "formula": f"C({extra_count},{need_extra})",
    }

    bets = main_combos * extra_combos
    unit = spec["additional_price"] if additional else spec["price"]
    total = bets * unit

    out: dict[str, Any] = {
        "game": g,
        "mode": "compound",
        "bets": bets,
        "unit_price_cny": unit,
        "total_cost_cny": total,
        "breakdown": breakdown,
        "additional": bool(additional),
        "note": ("含追加投注（大乐透每注 2+3=5 元）" if additional else
                 f"{spec['main_label']}{main_pick}+{spec['extra_label']}{extra_pick} 复式/胆拖"),
        "honesty_note": HONESTY_NOTE_SHORT,
    }
    return out


def _digit_bet_count(game: str, mode: str,
                     sum_values: Iterable[int] | None) -> dict[str, Any]:
    """数字型玩法（3D/排列3/排列5）的注数。

    - ``mode="direct"`` 直选：每位各 1 个号 → 1 注
    - ``mode="sum"``   和值包号：给定和值集合 → 该集合覆盖的全部组合数
    - ``mode="group"`` 组选：给定号码集合 → 直选/组三/组六的组合数
    """
    digits = DIGIT_GAMES[game]
    total_combo = DIGIT_TOTAL_COMBO[game]
    counts = sum_counts_for(digits)
    max_sum = 9 * digits

    if mode == "sum":
        vals = sorted({int(v) for v in (sum_values or [])})
        if not vals:
            raise ValueError(f"和值包号模式请提供 0–{max_sum} 的和值列表")
        bad = [v for v in vals if v < 0 or v > max_sum]
        if bad:
            raise ValueError(f"和值超出范围 0–{max_sum}：{bad}")
        per_sum = {v: counts.get(v, 0) for v in vals}
        bets = sum(per_sum.values())
        return {
            "game": game, "mode": "sum",
            "bets": bets,
            "unit_price_cny": 2,
            "total_cost_cny": bets * 2,
            "per_sum": per_sum,
            "sum_values": vals,
            "covered_percent": round(bets / total_combo * 100, 2),
            "total_combos": total_combo,
            "breakdown": {"sum": per_sum},
            "note": (f"和值包号：覆盖 {bets}/{total_combo} 个具体号码组合"
                     f"（{bets / total_combo * 100:.2f}%）"),
            "honesty_note": HONESTY_NOTE_SHORT,
        }

    if mode == "group":
        # 组选：号码集合里取 3 个（3D/排列3）
        pool = int(sum_values or 0) or 0
        raise ValueError("组选请用 shrink()/bet-planner 的号码集合接口")
    if mode != "direct":
        raise ValueError(f"未知模式：{mode}（支持 direct/sum）")

    bets = 1
    return {
        "game": game, "mode": "direct",
        "bets": bets,
        "unit_price_cny": 2,
        "total_cost_cny": bets * 2,
        "total_combos": total_combo,
        "breakdown": {"direct": {"bets": 1, "note": "直选：每位各 1 个号"}},
        "note": "直选 1 注",
        "honesty_note": HONESTY_NOTE_SHORT,
    }


# ================================================================
# 2. 和值包号（3D/排列三 的正解）
# ================================================================
def digit_sum_bets(sum_values: Iterable[int], digits: int = 3) -> dict[str, Any]:
    """★ 和值包号：给定和值集合 → 有多少注。

    **这是根治「3D 出 555/999」的关键。**

    三位数（百十个各 0-9）共有 1000 个具体组合。
    和值 13 对应的组合有 75 个 —— 买这 75 注就**覆盖了「和值=13」这个事件**，
    而不是靠「逐位猜三个数」。

    同一个和值下的多个具体号码**中奖概率完全相同**（这是数学事实）：
    和值 13 → 75/1000 = 7.5% 的中奖概率。

    参数：
        ``sum_values`` 和值集合（0..9*digits）
        ``digits``     位数（3=三位数，5=五位数）

    返回：
        ``{bets, per_sum, total_combos, covered_percent, ...}``
    """
    digits = int(digits or 3)
    if digits not in DIGIT_GAMES.values():
        raise ValueError(f"不支持的位数：{digits}")
    counts = sum_counts_for(digits)
    max_sum = 9 * digits
    total_combo = DIGIT_TOTAL_COMBO[
        next(k for k, v in DIGIT_GAMES.items() if v == digits)]

    vals = sorted({int(v) for v in (sum_values or [])})
    if not vals:
        raise ValueError(f"请提供和值列表（0–{max_sum}）")
    bad = [v for v in vals if v < 0 or v > max_sum]
    if bad:
        raise ValueError(f"和值超出范围 0–{max_sum}：{bad}")

    per_sum = {v: counts.get(v, 0) for v in vals}
    bets = sum(per_sum.values())
    return {
        "digits": digits,
        "sum_values": vals,
        "per_sum": per_sum,
        "bets": bets,
        "unit_price_cny": 2,
        "total_cost_cny": bets * 2,
        "total_combos": total_combo,
        "covered_percent": round(bets / total_combo * 100, 4),
        "missing_sums": [s for s in range(max_sum + 1)
                         if counts.get(s, 0) and s not in per_sum],
        "note": (f"和值包号：{len(vals)} 个和值覆盖 {bets}/{total_combo} "
                 f"个具体号码组合"),
        "honesty_note": HONESTY_NOTE_SHORT,
    }


def all_digit_sums(digits: int = 3) -> dict[int, int]:
    """全部和值 → 组合数（用于「所有和值合计 = 1000 注」的验算）。"""
    counts = sum_counts_for(digits)
    return {s: counts.get(s, 0) for s in range(9 * digits + 1)}


# ================================================================
# 3. 旋转矩阵（贪心集合覆盖）
# ================================================================
# 缩水矩阵的「保底」规格：从中 N 个号，必须保证至少命中 M 个。
MATRIX_SPECS: dict[str, dict[str, Any]] = {
    "ssq_6_5": {"game": "ssq", "pick": 6, "guarantee": 5,
                "name": "双色球 中6保5", "pool_max": 33, "pool_min": 7},
    "ssq_6_4": {"game": "ssq", "pick": 6, "guarantee": 4,
                "name": "双色球 中6保4", "pool_max": 33, "pool_min": 7},
    "ssq_6_3": {"game": "ssq", "pick": 6, "guarantee": 3,
                "name": "双色球 中6保3", "pool_max": 33, "pool_min": 7},
    "dlt_5_4": {"game": "dlt", "pick": 5, "guarantee": 4,
                "name": "大乐透 中5保4", "pool_max": 35, "pool_min": 6},
    "dlt_5_3": {"game": "dlt", "pick": 5, "guarantee": 3,
                "name": "大乐透 中5保3", "pool_max": 35, "pool_min": 6},
}


def rotation_matrix(game: str, pick: int, guarantee: int,
                    balls: Iterable[int]) -> dict[str, Any]:
    """★ 缩水矩阵：贪心集合覆盖，保证「中 N 保 M」。

    **保证的含义（数学事实）**：设候选号池为 ``balls``（大小 k），
    若开奖的 N 个号**全部落在候选池里**，那么矩阵里**必定有一注**
    与这 N 个号的交集 ≥ M。

    算法（借鉴 ai-caipiao 的贪心集合覆盖思路，自己实现）：
    1. 枚举全部 C(k, N) 个组合作为「候选票」
    2. 全部 C(k, M) 个子集作为「需要覆盖的目标」
    3. 反复选「覆盖最多未覆盖目标」的那一注，直到覆盖完

    复杂度：候选池大时组合枚举会爆炸，故限制 ``pool_max``。
    """
    g = str(game or "").lower()
    clean = sorted({int(x) for x in balls})
    if not clean:
        raise ValueError("候选号码不能为空")
    if len(clean) != len(set(clean)):
        raise ValueError("候选号码有重复")
    if any(x < 1 for x in clean):
        raise ValueError("候选号码必须为正整数")

    spec = None
    for s in MATRIX_SPECS.values():
        if s["game"] == g and s["pick"] == int(pick) and s["guarantee"] == int(guarantee):
            spec = s
            break
    if not spec:
        raise ValueError(
            f"没有「{g} 中{pick}保{guarantee}」的规格；"
            f"可选：{', '.join(MATRIX_SPECS)}")

    pool_max = spec["pool_max"]
    if len(clean) > pool_max:
        raise ValueError(f"候选号码超过计算上限 {pool_max} 个")
    if len(clean) < int(pick):
        raise ValueError(f"候选号码数量需大于 {pick} 个才能构建缩水矩阵")
    if int(guarantee) > int(pick):
        raise ValueError("保底数不能大于选号数")

    all_tickets = list(itertools.combinations(clean, int(pick)))
    uncovered = set(itertools.combinations(clean, int(guarantee)))
    total_targets = len(uncovered)

    # 预索引：每注票覆盖哪些 M 子集
    ticket_covers = [
        (t, set(itertools.combinations(t, int(guarantee))))
        for t in all_tickets
    ]

    selected: list[list[int]] = []
    while uncovered:
        best_ticket = None
        best_cov: set = set()
        for t, cov in ticket_covers:
            hit = cov & uncovered
            if len(hit) > len(best_cov):
                best_cov = hit
                best_ticket = t
        if not best_ticket or not best_cov:
            break
        selected.append(list(best_ticket))
        uncovered -= best_cov

    full_count = len(all_tickets)
    saved = round((1 - len(selected) / full_count) * 100, 2) if full_count else 0.0
    return {
        "game": g,
        "name": spec["name"],
        "pick": int(pick),
        "guarantee": int(guarantee),
        "candidates": clean,
        "full_combo_count": full_count,
        "matrix_count": len(selected),
        "saved_percent": saved,
        "covered_targets": total_targets - len(uncovered),
        "total_targets": total_targets,
        "fully_covered": len(uncovered) == 0,
        "tickets": selected,
        "guarantee_text": (
            f"候选池 {len(clean)} 个号中任意 {pick} 个，"
            f"矩阵 {len(selected)} 注里必有一注命中 ≥ {guarantee} 个"),
        "honesty_note": HONESTY_NOTE_SHORT,
    }


def verify_rotation_matrix(result: dict[str, Any]) -> dict[str, Any]:
    """★ 穷举验证：矩阵是否**真的**保证「中 N 保 M」。

    对候选池里**每一个** N 元组合，检查矩阵里是否有一注交集 ≥ M。
    这是数学事实的直接检验，不是估计。
    """
    cand = list(result.get("candidates") or [])
    tickets = [set(t) for t in (result.get("tickets") or [])]
    pick = int(result.get("pick") or 0)
    guarantee = int(result.get("guarantee") or 0)
    if not tickets:
        return {"ok": False, "checked": 0, "violations": [],
                "note": "矩阵为空，无法验证"}
    violations: list[dict[str, Any]] = []
    checked = 0
    for combo in itertools.combinations(cand, pick):
        checked += 1
        cs = set(combo)
        best = 0
        for t in tickets:
            best = max(best, len(cs & t))
        if best < guarantee:
            violations.append({"combo": list(combo), "best_hit": best})
    return {
        "ok": not violations,
        "checked": checked,
        "violations": violations[:20],
        "violation_count": len(violations),
        "note": ("穷举全部 C(%d,%d)=%d 个组合，全部满足保证" % (
            len(cand), pick, checked) if not violations else "存在反例"),
    }


# ================================================================
# 4. 组合过滤（和值/跨度/奇偶/连号/杀号）
# ================================================================
def shrink(game: str, balls: Iterable[int], filters: dict[str, Any] | None = None
           ) -> dict[str, Any]:
    """★ 组合过滤：把候选号的全部组合按统计条件筛一遍。

    ``filters`` 支持的键：
    - ``sum_min`` / ``sum_max``  和值区间
    - ``span_min`` / ``span_max``  跨度（最大 − 最小）
    - ``odd_counts``  允许的奇数个数集合，如 ``[2, 4]``
    - ``max_consec``  最多几个连号
    - ``exclude``     杀号（直接剔除）

    ⚠️ **诚实性**：过滤只改变「买哪些组合」，
    **不改变任何一注的中奖概率**（概率只取决于命中几个，不取决于哪几个）。
    """
    filters = dict(filters or {})
    g = str(game or "").lower()

    if g in DIGIT_GAMES:
        pick = DIGIT_GAMES[g]
        # 数字型：每位独立 → 这里对「数字集合」做选号（每位 1 个）
        pool = sorted({int(x) for x in balls})
        if len(pool) < pick:
            raise ValueError(f"号码不足 {pick} 个")
        raw = list(itertools.combinations(pool, pick))
    else:
        spec = GAME_MATH_SPEC.get(g)
        if not spec:
            raise ValueError(f"不支持的彩种：{game}")
        pick = spec["main_pick"]
        exclude = {int(x) for x in (filters.get("exclude") or [])}
        pool = sorted({int(x) for x in balls if int(x) not in exclude})
        if len(pool) < pick:
            raise ValueError(f"排除杀号后剩余号码不足 {pick} 个")
        if len(pool) > 18:
            raise ValueError(f"候选号码过多（{len(pool)} 个），组合数会爆炸；请裁剪到 18 个以内")
        raw = list(itertools.combinations(pool, pick))

    sum_min = filters.get("sum_min")
    sum_max = filters.get("sum_max")
    span_min = filters.get("span_min")
    span_max = filters.get("span_max")
    allowed_odd = set(filters["odd_counts"]) if filters.get("odd_counts") else None
    max_consec = filters.get("max_consec")
    exclude = {int(x) for x in (filters.get("exclude") or [])}
    if exclude:
        raw = [c for c in raw if not (set(c) & exclude)]

    kept: list[list[int]] = []
    for c in raw:
        s = sum(c)
        sp = c[-1] - c[0]
        odd = sum(1 for x in c if x % 2 == 1)
        consec = sum(1 for a, b in zip(c, c[1:]) if b - a == 1)
        if sum_min is not None and s < int(sum_min):
            continue
        if sum_max is not None and s > int(sum_max):
            continue
        if span_min is not None and sp < int(span_min):
            continue
        if span_max is not None and sp > int(span_max):
            continue
        if allowed_odd is not None and odd not in allowed_odd:
            continue
        if max_consec is not None and consec > int(max_consec):
            continue
        kept.append(list(c))

    rate = round((1 - len(kept) / len(raw)) * 100, 2) if raw else 0.0
    return {
        "game": g,
        "pool": sorted(set(pool)),
        "pick": pick,
        "raw_count": len(raw),
        "kept_count": len(kept),
        "filter_rate_percent": rate,
        "combinations": kept,
        "samples": kept[:20],
        "filters_applied": {k: v for k, v in filters.items() if v not in (None, [], {})},
        "note": ("过滤只改变「买哪些组合」，不改变任何一注的中奖概率——"
                 "概率只取决于命中几个，不取决于哪几个"),
        "honesty_note": HONESTY_NOTE_SHORT,
    }


# ================================================================
# 单注概率与期望（数学事实）
# ================================================================
def single_ticket_probability(game: str) -> dict[str, Any]:
    """单注中**任意奖级**的精确概率（组合数学，不是预测）。"""
    g = str(game or "").lower()
    if g == "ssq":
        from math import comb as _c
        p1 = 1 / (_c(33, 6) * 16)
        p_any = p1 + (6 / (_c(33, 6) * 16)) * 2 + 15 * 200 / (_c(33, 6) * 16) \
            + 15 * 3000 / (_c(33, 6) * 16)
        # 精确重算（用官方奖级条件）
        p_any = _ssq_any_prize_prob()
        return {"game": g, "top_prize_probability": p1,
                "any_prize_probability": p_any,
                "one_in": round(1 / p1, 2),
                "note": "组合数学精确值（与选哪几个号无关）"}
    if g == "dlt":
        from math import comb as _c
        p1 = 1 / (_c(35, 5) * _c(12, 2))
        return {"game": g, "top_prize_probability": p1,
                "any_prize_probability": _dlt_any_prize_prob(),
                "one_in": round(1 / p1, 2),
                "note": "组合数学精确值（与选哪几个号无关）"}
    if g in DIGIT_GAMES:
        total = DIGIT_TOTAL_COMBO[g]
        return {"game": g, "top_prize_probability": 1 / total,
                "any_prize_probability": 1 / total,
                "one_in": total,
                "note": "直选全中的精确概率"}
    spec = GAME_MATH_SPEC.get(g)
    if not spec:
        return {"game": g, "note": "该玩法未定义"}
    from math import comb as _c
    p1 = 1 / (_c(spec["main_pool"], spec["main_pick"])
              * _c(spec["extra_pool"], spec["extra_pick"]))
    return {"game": g, "top_prize_probability": p1,
            "any_prize_probability": p1, "one_in": round(1 / p1, 2),
            "note": "组合数学精确值"}


def _ssq_any_prize_prob() -> float:
    """双色球单注中任意奖级的精确概率。"""
    from math import comb as _c
    total = _c(33, 6) * 16
    p_blue = 1 / 16
    # 红中 6 且蓝对 → 一等；红中 6 蓝错 → 二等
    p = (1 / _c(33, 6)) * p_blue + (1 / _c(33, 6)) * (15 / 16)
    # 三等：红中 5 且蓝对
    p += 6 / _c(33, 6) * p_blue
    # 四等：红中 4 且蓝对
    p += 15 / _c(33, 6) * p_blue
    # 五等：红中 0/1/2 且蓝对
    p += (1 + 6 + 15) / _c(33, 6) * p_blue
    # 六等：红中 2 且蓝错
    p += 15 / _c(33, 6) * (15 / 16)
    return p


def _dlt_any_prize_prob() -> float:
    """大乐透单注中任意奖级的精确概率。"""
    from math import comb as _c
    f = _c(35, 5)
    b = _c(12, 2)
    p = 0.0
    # 前区命中数 × 后区命中数 → 奖级
    for fh in range(6):
        pf = _c(5, fh) * _c(30, 5 - fh) / f
        for bh in range(3):
            pb = _c(2, bh) * _c(10, 2 - bh) / b
            if fh >= 2 or (fh == 3 and bh >= 1) or (fh == 4 and bh >= 0):
                # 命中任一奖级（九等奖起）
                if fh >= 2:
                    p += pf * pb
    return p


# ================================================================
# 自测
# ================================================================
def _selftest() -> int:
    """模块内自测（``python -m hub.modules.lottery.mathlib``）。"""
    fails: list[str] = []

    def check(ok: bool, label: str, extra: str = "") -> None:
        print(f"  {'✅' if ok else '❌'} {label}" + (f"  {extra}" if extra else ""))
        if not ok:
            fails.append(label)

    print("=== mathlib 自测 ===")

    # ---- 1. calc_bet_count ----
    r = calc_bet_count("ssq", main_count=7, dan_count=0, extra_count=1)
    check(r["bets"] == 7, "ssq 选 7 红 1 蓝 = 7 注",
          f"bets={r['bets']} (= C(7,6)=7)")
    r = calc_bet_count("ssq", main_count=6, dan_count=0, extra_count=1)
    check(r["bets"] == 1, "ssq 选 6 红 1 蓝 = 1 注", f"bets={r['bets']}")
    r = calc_bet_count("dlt", main_count=6, dan_count=0, extra_count=2)
    check(r["bets"] == 6, "dlt 选 6 前 2 后 = 6 注",
          f"bets={r['bets']} (= C(6,5)*C(2,2)=6)")
    r = calc_bet_count("dlt", main_count=8, dan_count=1, extra_count=3)
    check(r["bets"] == comb(8, 4) * comb(3, 2), "dlt 胆拖 1+8/3+3 注数正确",
          f"bets={r['bets']} (= C(8,4)*C(3,2)={comb(8,4) * comb(3, 2)})")
    r = calc_bet_count("dlt", main_count=6, dan_count=0, extra_count=2,
                        additional=True)
    check(r["unit_price_cny"] == 3 and r["total_cost_cny"] == 18,
          "dlt 追加 = 3 元/注", f"unit={r['unit_price_cny']} total={r['total_cost_cny']}")

    # ---- 2. digit_sum_bets ----
    r = digit_sum_bets([0], digits=3)
    check(r["per_sum"][0] == 1, "3D 和值 0 = 1 注", f"per_sum[0]={r['per_sum'][0]}")
    r = digit_sum_bets([13], digits=3)
    check(r["per_sum"][13] == 75, "3D 和值 13 = 75 注", f"per_sum[13]={r['per_sum'][13]}")
    alls = all_digit_sums(3)
    check(sum(alls.values()) == 1000, "3D 所有和值合计 = 1000 注",
          f"sum={sum(alls.values())}")
    check(alls[27] == 1 and alls[0] == 1, "3D 和值 0 与 27 各 1 注")

    # ---- 3. rotation_matrix + 穷举验证 ----
    m = rotation_matrix("ssq", 6, 5, [1, 4, 7, 11, 15, 19, 22, 26, 30])
    v = verify_rotation_matrix(m)
    check(v["ok"], "ssq 中6保5 矩阵穷举验证通过",
          f"checked={v['checked']} matrix={m['matrix_count']}/{m['full_combo_count']}")
    m2 = rotation_matrix("dlt", 5, 4, [1, 5, 9, 13, 17, 21, 25, 29, 33])
    v2 = verify_rotation_matrix(m2)
    check(v2["ok"], "dlt 中5保4 矩阵穷举验证通过",
          f"checked={v2['checked']} matrix={m2['matrix_count']}")

    # ---- 4. shrink ----
    s = shrink("ssq", [1, 2, 3, 4, 5, 6, 7, 8], {"sum_min": 20, "sum_max": 30})
    ok = all(20 <= sum(c) <= 30 for c in s["combinations"])
    check(ok and s["kept_count"] < s["raw_count"], "shrink 和值区间生效",
          f"kept={s['kept_count']}/{s['raw_count']}")
    s2 = shrink("ssq", [1, 2, 3, 4, 5, 6, 7, 8], {"odd_counts": [3]})
    ok2 = all(sum(1 for x in c if x % 2 == 1) == 3 for c in s2["combinations"])
    check(ok2, "shrink 奇数个数约束生效", f"kept={s2['kept_count']}/{s2['raw_count']}")
    s3 = shrink("ssq", [1, 2, 3, 4, 5, 6, 7, 8], {"exclude": [7, 8]})
    check(7 not in s3["pool"] and 8 not in s3["pool"], "shrink 杀号生效",
          f"pool={s3['pool']}")

    # ---- 5. 概率 ----
    p = single_ticket_probability("ssq")
    check(abs(p["top_prize_probability"] - 1 / (comb(33, 6) * 16)) < 1e-18,
          "ssq 一等奖概率 = 1/(C(33,6)*16)",
          f"one_in={p['one_in']}")

    print(f"\n{'✅ 全部通过' if not fails else '❌ 失败：' + ', '.join(fails)}")
    return 0 if not fails else 1


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[3]))
    raise SystemExit(_selftest())
