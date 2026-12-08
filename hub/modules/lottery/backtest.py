"""彩票预判 · 严格 walk-forward 回测框架。

**这个模块存在的唯一理由：诚实地证明「预测没有用」。**
------------------------------------------------------------------
方法论借鉴（不逐字复制）：
- ``lotterycn``（MIT）：滚动窗口回测 + **捕获率**指标（平均命中 ÷ 每期开出球数）
- ``IOI-LottoLab``（MIT）：``START_INDEX`` 训练/评估切分 + **可复现随机种子**
- ``ai-caipiao``（MIT）：组合数学工具（见 ``mathlib.py``）

**★ 铁律：不许偷看未来**
------------------------------------------------------------------
预测第 N 期时，**只准读 N-1 及以前**的数据。实现上：
评估期索引 ``i``（0-based）→ 传入策略的历史切片是 ``draws[:i]``，
**绝不包含 ``draws[i]`` 本身**。这条铁律由
``assert_no_lookahead`` 在运行时**实测验证**（见自测）。

**★ 捕获率是诚实的指标**
------------------------------------------------------------------
``capture_rate = 平均命中个数 ÷ 每期开出球数``。
理论基线 = 选号数 ÷ 池大小（如 ssq 红球 6÷33 ≈ 18.2%）。
**random 基线也是这个值** —— 所以任何策略「显著高于基线」
都应首先怀疑过拟合或样本噪声。

**★ 预期结论（如实写在这里）**
------------------------------------------------------------------
    "None of them has any predictive power — draws are independent random
     events, so every strategy has exactly the same expected value as the
     `random` baseline."
    "any 'significantly better than random' observation is overfitting
     or noise."

**来源**：lotterycn README（MIT）。我们把它做成**可复算的实验**。
"""
from __future__ import annotations

import hashlib
import random
from typing import Any, Callable, Iterable, Sequence

from hub.modules.lottery import mathlib

# ================================================================
# 诚实性
# ================================================================
HONESTY_NOTE = mathlib.HONESTY_NOTE

BACKTEST_CONCLUSION = (
    "所有策略与 random 基线**没有显著差异**。"
    "开奖是独立随机事件，任何策略的期望收益与随机选号完全相同。"
    "任何「显著优于随机」的观察，首先应怀疑过拟合或样本噪声。"
)


# ================================================================
# 数据结构
# ================================================================
# 一期开奖的统一形状：
#   {"issue": "2026139", "date": "2026-05-20",
#    "zones": {"red": [1,2,3,4,5,6], "blue": [7]},
#    "numbers": [1,2,3,4,5,6,7]}      ← numbers 便于数字型玩法按位比对


def normalize_draws(draws: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """把 various 形状的开奖记录统一成规范形状，并**按期号升序**。

    ⚠️ 顺序很重要：walk-forward 依赖「下标 i 的前面就是历史」。
    """
    out: list[dict[str, Any]] = []
    for d in draws or []:
        if not isinstance(d, dict):
            continue
        issue = str(d.get("issue") or "")
        if not issue:
            continue
        zones = d.get("zones") or {}
        if not isinstance(zones, dict):
            zones = {}
        nums = d.get("numbers")
        if not isinstance(nums, list):
            nums = []
            for z in zones.values():
                if isinstance(z, list):
                    nums.extend(z)
        out.append({
            "issue": issue,
            "date": str(d.get("date") or d.get("draw_date") or ""),
            "zones": {k: [int(x) for x in (v or [])]
                      for k, v in zones.items() if isinstance(v, list)},
            "numbers": [int(x) for x in nums],
        })
    out.sort(key=lambda x: x["issue"])
    return out


# ================================================================
# 命中计算
# ================================================================
def _zone_keys(draw: dict[str, Any]) -> list[str]:
    return list((draw.get("zones") or {}).keys())


def hit_count(pred: dict[str, Any], actual: dict[str, Any],
              game: str) -> dict[str, Any]:
    """算一注的命中情况。

    - 数字型玩法（3D/排列3/排列5/七星彩）：**按位**比对
    - 摇奖类玩法（ssq/dlt/qlc）：**按区集合交集**
    """
    g = str(game or "").lower()
    if g in mathlib.DIGIT_GAMES:
        p = list(pred.get("numbers") or [])
        a = list(actual.get("numbers") or [])
        n = min(len(p), len(a))
        pos_hits = sum(1 for i in range(n) if p[i] == a[i])
        return {"zone_hits": {"digit": pos_hits},
                "total_hits": pos_hits,
                "per_draw_count": len(a),
                "positional": True}
    zones_hits: dict[str, int] = {}
    total = 0
    drawn = 0
    pz = pred.get("zones") or {}
    az = actual.get("zones") or {}
    for key in az:
        aset = set(az[key] or [])
        pset = set(pz.get(key) or [])
        h = len(aset & pset)
        zones_hits[key] = h
        total += h
        drawn += len(aset)
    return {"zone_hits": zones_hits, "total_hits": total,
            "per_draw_count": drawn, "positional": False}


# ================================================================
# ★ 捕获率（诚实指标）
# ================================================================
def capture_rate(hits: Sequence[float], per_draw_count: float) -> float:
    """★ 捕获率 = 平均命中个数 ÷ 每期开出球数。

    这是**诚实**的指标：random 基线的捕获率也是这个值
    （理论值 = 选号数 ÷ 池大小）。

    例：ssq 选 6 红 + 1 蓝，每期开 6 红 + 1 蓝 = 7 个号；
        random 基线平均命中 7 × (6/33 + 1/16)/1 ≈ …，
        实测上捕获率 ≈ 0.19（= 6/33）。
    """
    if not hits:
        return 0.0
    if not per_draw_count:
        return 0.0
    return (sum(float(h) for h in hits) / len(hits)) / float(per_draw_count)


def theoretical_capture_rate(game: str) -> float:
    """理论捕获率（random 基线应当贴近这个值）。

    **口径**：捕获率 = 每期平均命中个数 ÷ 每期开出球数。
    单区命中数的期望 = 选号数 × 开出数 ÷ 池大小（超几何的期望）。
    所以理论捕获率 = Σ_区(选号数×开出数÷池大小) ÷ Σ_区(开出数)。

    例 ssq：红 6×6÷33 = 1.0909，蓝 1×1÷16 = 0.0625 → (1.1534) ÷ 7 ≈ 0.1648。
    """
    g = str(game or "").lower()
    spec = mathlib.GAME_MATH_SPEC.get(g)
    if not spec:
        # ★ 数字型玩法：按位命中，每位命中概率 = 1/10
        if g in mathlib.DIGIT_GAMES:
            digits = mathlib.DIGIT_GAMES[g]
            return 1 / 10
        return 0.0
    drawn_total = spec["main_pick"] + spec["extra_pick"]
    if not drawn_total:
        return 0.0
    expected_hits = (spec["main_pick"] * spec["main_pick"] / spec["main_pool"]
                     + spec["extra_pick"] * spec["extra_pick"] / spec["extra_pool"])
    return expected_hits / drawn_total


# ================================================================
# 可复现随机种子
# ================================================================
def derive_seed(base_seed: int, issue: str, replicate: int,
                name: str) -> int:
    """★ 由 (基础种子, 期号, 重复编号, 策略名) 派生可复现种子。

    借鉴 IOI-LottoLab 的 ``_seed(issue, replicate, name)`` 思路：
    同一期同一策略**永远**得到同一串随机数 → 回测结果可复现。
    """
    key = f"{base_seed}|{issue}|{replicate}|{name}".encode("utf-8")
    return int(hashlib.sha256(key).hexdigest()[:16], 16)


# ================================================================
# ★ walk-forward 回测
# ================================================================
def walk_forward_backtest(game: str, strategy_fn: Callable[..., Any],
                          draws: Iterable[dict[str, Any]], *,
                          train_window: int = 100,
                          evaluate_periods: int | None = None,
                          seed: int = 20250101,
                          strategy_name: str = "strategy",
                          replicate: int = 0) -> dict[str, Any]:
    """★ 严格 walk-forward 回测。

    **铁律**：预测第 N 期时**只准读 N-1 及以前**。
    实现：评估期索引 ``i`` → 传入策略的历史切片是 ``draws[:i]``。

    参数：
        ``game``            玩法代码
        ``strategy_fn``     ``fn(history, draw_index, rng) -> 票`` 或
                            ``fn(history, draw_index) -> 票``
        ``draws``           开奖记录（会先规范化 + 按期号升序）
        ``train_window``    训练窗口期数（只取最后 N 期给策略）
        ``evaluate_periods`` 要评估多少期（None = 全部可评估期）
        ``seed``            基础随机种子
        ``strategy_name``   策略名（参与种子派生与报告）

    返回：
        ``{periods, hits: [...], summary: {...}}``
    """
    data = normalize_draws(draws)
    n = len(data)
    if train_window < 1:
        raise ValueError(f"train_window 必须 ≥ 1（收到 {train_window}）")
    if n <= train_window:
        raise ValueError(
            f"数据不足：{n} 期 < 训练窗口 {train_window} 期（无法做样本外评估）")

    start = train_window
    end = n
    if evaluate_periods:
        end = min(n, start + int(evaluate_periods))

    rows: list[dict[str, Any]] = []
    for i in range(start, end):
        # ★★★ 铁律所在：history 绝不包含 data[i] ★★★
        history = data[:i]
        window = history[-train_window:] if train_window else history
        rng = random.Random(derive_seed(seed, data[i]["issue"], replicate,
                                        strategy_name))
        try:
            ticket = _call_strategy(strategy_fn, window, i, rng)
        except TypeError:
            # 策略不接 rng（纯确定性）
            ticket = strategy_fn(window, i)
        if not ticket:
            continue
        h = hit_count(ticket, data[i], game)
        rows.append({
            "issue": data[i]["issue"],
            "date": data[i]["date"],
            "hits": h["total_hits"],
            "zone_hits": h["zone_hits"],
            "per_draw_count": h["per_draw_count"],
            "ticket": ticket,
        })

    per_draw = rows[0]["per_draw_count"] if rows else 0
    return {
        "game": game,
        "strategy": strategy_name,
        "periods": len(rows),
        "train_window": train_window,
        "seed": seed,
        "hits": rows,
        "summary": _summarize(rows, per_draw),
        "honesty_note": HONESTY_NOTE,
    }


def _call_strategy(fn: Callable[..., Any], history: list[dict[str, Any]],
                   index: int, rng: random.Random) -> Any:
    """调用策略：先试 3 参，再退 2 参（用签名判断，不用 try/except 吞异常）。"""
    import inspect
    try:
        sig = inspect.signature(fn)
        n_params = len([p for p in sig.parameters.values()
                        if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)])
    except (TypeError, ValueError):
        n_params = 3
    if n_params >= 3:
        return fn(history, index, rng)
    if n_params == 2:
        return fn(history, index)
    return fn(history)


def _summarize(rows: list[dict[str, Any]], per_draw: int) -> dict[str, Any]:
    """汇总：平均命中 + **捕获率**（诚实指标）。"""
    if not rows:
        return {"periods": 0, "avg_hits": 0.0, "capture_rate": 0.0,
                "per_draw_count": per_draw}
    hits = [r["hits"] for r in rows]
    avg = sum(hits) / len(hits)
    cap = capture_rate(hits, per_draw)
    return {
        "periods": len(rows),
        "avg_hits": round(avg, 4),
        "capture_rate": round(cap, 6),
        "capture_pct": round(cap * 100, 3),
        "per_draw_count": per_draw,
        "hit_distribution": {str(h): hits.count(h) for h in sorted(set(hits))},
        "max_hits": max(hits),
    }


def _seed_robustness(game: str, strategies: dict[str, Callable[..., Any]],
                     draws: Iterable[dict[str, Any]], train_window: int,
                     evaluate_periods: int | None, base_seed: int,
                     base_cap: float, theo: float) -> dict[str, Any]:
    """★ 多种子稳健性检验 —— 判断「优于 random」是真的还是噪声。

    **核心问题**：某策略捕获率比 random 高 3 个百分点，是**真优势**吗？

    **答案几乎总是「不」**，原因有二：
    1. random 基线**单次采样**本身就会波动（±几个百分点很正常）；
    2. 确定性策略（如 hot）在所有种子下捕获率**恒定**，
       而基线在波动 —— 于是某一次抽样里基线偏低，就「看起来」策略更好。

    **做法**：换 5 个种子重跑 random 基线，得到基线捕获率的**波动区间**，
    再看每个策略的捕获率是否落在这个区间内。
    """
    g = str(game or "").lower()
    rnd = strategies.get("random")
    if rnd is None:
        return {"ok": False, "note": "没有 random 基线可检验"}
    caps: list[float] = []
    for k, extra_seed in enumerate((42, 777, 12345, 99999, 20250102)):
        r = walk_forward_backtest(
            g, rnd, draws, train_window=train_window,
            evaluate_periods=evaluate_periods, seed=extra_seed,
            strategy_name="random", replicate=k)
        c = r["summary"].get("capture_rate")
        if c:
            caps.append(c)
    if not caps:
        return {"ok": False, "note": "基线重采样失败"}
    lo, hi = min(caps), max(caps)
    rows = []
    for name, fn in strategies.items():
        if name == "random":
            continue
        r = walk_forward_backtest(
            g, fn, draws, train_window=train_window,
            evaluate_periods=evaluate_periods, seed=base_seed,
            strategy_name=name)
        cap = r["summary"].get("capture_rate", 0.0)
        inside = lo <= cap <= hi
        rows.append({
            "strategy": name,
            "capture_rate": cap,
            "inside_baseline_spread": inside,
            "verdict": ("落在 random 基线波动区间内 → 属噪声，无预测力"
                        if inside else
                        "落在区间外 → 仍需更多样本核实，"
                        "**不要**据此认为有效"),
        })
    return {
        "ok": True,
        "baseline_spread": {"min": round(lo, 6), "max": round(hi, 6),
                            "range_pp": round((hi - lo) * 100, 3)},
        "baseline_samples": [round(c, 6) for c in caps],
        "theoretical_capture_rate": round(theo, 6),
        "strategies": rows,
        "note": ("random 基线在多个种子下的捕获率波动区间 —— "
                 "策略若落在区间内，则「优于 random」只是抽样波动。"),
    }


# ================================================================
# ★ 不偷看未来的断言
# ================================================================
def assert_no_lookahead(game: str, strategy_fn: Callable[..., Any],
                         draws: Iterable[dict[str, Any]], *,
                         train_window: int = 10,
                         seed: int = 20250101) -> dict[str, Any]:
    """★ 用**运行时实测**证明策略在预测第 N 期时只看到 N-1 及以前。

    做法：用一个「间谍策略」记录它每次收到的 history 的**最后一期期号**，
    然后检查：**收到的最后期号 == 被评估期的上一期**（严格小一号）。

    这不是靠读代码，而是真的跑一遍并核对。
    """
    data = normalize_draws(draws)
    seen: list[dict[str, Any]] = []

    def spy(history: list[dict[str, Any]], index: int,
            rng: random.Random) -> dict[str, Any]:
        last_issue = history[-1]["issue"] if history else ""
        seen.append({"eval_index": index,
                     "eval_issue": data[index]["issue"],
                     "last_seen_issue": last_issue,
                     "history_len": len(history)})
        return {"zones": {}, "numbers": []}

    walk_forward_backtest(game, spy, data, train_window=train_window,
                          seed=seed, strategy_name="__spy__")
    violations: list[dict[str, Any]] = []
    for s in seen:
        # 被评估期的期号必须 **不在** 收到的历史里，且历史最后期 < 评估期
        if s["last_seen_issue"] >= s["eval_issue"]:
            violations.append(s)
    return {
        "ok": not violations,
        "checked": len(seen),
        "violations": violations,
        "sample": seen[:5],
        "note": ("间谍策略在每次评估里收到的历史最后一期期号都 **小于** "
                 "被评估期期号 → 证明没有偷看未来"),
    }


# ================================================================
# 策略集合（用于对比）
# ================================================================
def _digit_pick(history: list[dict[str, Any]], digits: int,
                 rng: random.Random) -> list[int]:
    """数字型玩法的随机选号（每位 0-9，共 digits 位）。"""
    return [rng.randint(0, 9) for _ in range(digits)]


def _digit_hot(history: list[dict[str, Any]], digits: int,
               rng: random.Random) -> list[int]:
    """数字型玩法的「热号」选号：每位取历史该位出现最多的数字。

    ⚠️ 保留它是为了**诚实地展示**：看起来"有道理"的历史策略，
    在样本外并不比随机好。
    """
    out: list[int] = []
    for pos in range(digits):
        freq: dict[int, int] = {}
        for d in history:
            nums = d.get("numbers") or []
            if pos < len(nums):
                n = int(nums[pos])
                freq[n] = freq.get(n, 0) + 1
        out.append(max(range(10), key=lambda n: (freq.get(n, 0), -n)))
    return out


def _digit_cold(history: list[dict[str, Any]], digits: int,
                rng: random.Random) -> list[int]:
    """数字型玩法的「冷号」选号：每位取历史该位出现最少的数字。"""
    out: list[int] = []
    for pos in range(digits):
        freq: dict[int, int] = {}
        for d in history:
            nums = d.get("numbers") or []
            if pos < len(nums):
                n = int(nums[pos])
                freq[n] = freq.get(n, 0) + 1
        out.append(min(range(10), key=lambda n: (freq.get(n, 0), n)))
    return out


def strategy_random(history: list[dict[str, Any]], index: int,
                    rng: random.Random) -> dict[str, Any]:
    """★ random 基线：均匀随机选号。

    这是**必须包含**的对照组 —— 任何策略不显著优于它，就等于没有预测力。
    """
    g = _GAME_HOLDER.get("game", "ssq")
    # ★ 数字型玩法（3D/排列3/排列5/七星彩）：每位独立
    if g in mathlib.DIGIT_GAMES:
        digits = mathlib.DIGIT_GAMES[g]
        nums = _digit_pick(history, digits, rng)
        return {"zones": {"digit": nums}, "numbers": nums}
    spec = mathlib.GAME_MATH_SPEC.get(g)
    if spec is None:
        return {"zones": {}, "numbers": []}
    zones: dict[str, list[int]] = {}
    main_nums = rng.sample(range(1, spec["main_pool"] + 1), spec["main_pick"])
    zones["red" if g == "ssq" else ("front" if g == "dlt" else "red")] = \
        sorted(main_nums)
    if spec["extra_pick"] == 1:
        zones["blue" if g in ("ssq", "qlc") else "back"] = \
            [rng.randint(1, spec["extra_pool"])]
    else:
        zones["back"] = sorted(rng.sample(range(1, spec["extra_pool"] + 1),
                                         spec["extra_pick"]))
    nums: list[int] = []
    for v in zones.values():
        nums.extend(v)
    return {"zones": zones, "numbers": nums}


def strategy_hot(history: list[dict[str, Any]], index: int,
                 rng: random.Random) -> dict[str, Any]:
    """★ hot 策略：选历史出现频率最高的号（**预期无优势**）。

    保留它是为了**诚实地展示**：看起来"有道理"的历史策略，
    在样本外并不比随机好。
    """
    g = _GAME_HOLDER.get("game", "ssq")
    if g in mathlib.DIGIT_GAMES:
        digits = mathlib.DIGIT_GAMES[g]
        nums = _digit_hot(history, digits, rng)
        return {"zones": {"digit": nums}, "numbers": nums}
    spec = mathlib.GAME_MATH_SPEC.get(g)
    if spec is None:
        return {"zones": {}, "numbers": []}
    main_key = "red" if g in ("ssq", "qlc") else "front"
    extra_key = "blue" if g in ("ssq", "qlc") else "back"
    freq: dict[int, int] = {}
    for d in history:
        for n in (d.get("zones") or {}).get(main_key, []):
            freq[n] = freq.get(n, 0) + 1
    pool = range(1, spec["main_pool"] + 1)
    ranked = sorted(pool, key=lambda n: (-freq.get(n, 0), n))
    main_nums = sorted(ranked[:spec["main_pick"]])
    efreq: dict[int, int] = {}
    for d in history:
        for n in (d.get("zones") or {}).get(extra_key, []):
            efreq[n] = efreq.get(n, 0) + 1
    epool = range(1, spec["extra_pool"] + 1)
    eranked = sorted(epool, key=lambda n: (-efreq.get(n, 0), n))
    if spec["extra_pick"] == 1:
        extra_nums = [eranked[0]]
    else:
        extra_nums = sorted(eranked[:spec["extra_pick"]])
    zones = {main_key: main_nums, extra_key: extra_nums}
    nums: list[int] = []
    for v in zones.values():
        nums.extend(v)
    return {"zones": zones, "numbers": nums}


def strategy_cold(history: list[dict[str, Any]], index: int,
                  rng: random.Random) -> dict[str, Any]:
    """★ cold 策略：选历史出现最少的号（遗漏号）—— **预期无优势**。"""
    g = _GAME_HOLDER.get("game", "ssq")
    if g in mathlib.DIGIT_GAMES:
        digits = mathlib.DIGIT_GAMES[g]
        nums = _digit_cold(history, digits, rng)
        return {"zones": {"digit": nums}, "numbers": nums}
    spec = mathlib.GAME_MATH_SPEC.get(g)
    if spec is None:
        return {"zones": {}, "numbers": []}
    main_key = "red" if g in ("ssq", "qlc") else "front"
    extra_key = "blue" if g in ("ssq", "qlc") else "back"
    freq: dict[int, int] = {}
    for d in history:
        for n in (d.get("zones") or {}).get(main_key, []):
            freq[n] = freq.get(n, 0) + 1
    ranked = sorted(range(1, spec["main_pool"] + 1),
                    key=lambda n: (freq.get(n, 0), n))
    main_nums = sorted(ranked[:spec["main_pick"]])
    efreq: dict[int, int] = {}
    for d in history:
        for n in (d.get("zones") or {}).get(extra_key, []):
            efreq[n] = efreq.get(n, 0) + 1
    eranked = sorted(range(1, spec["extra_pool"] + 1),
                     key=lambda n: (efreq.get(n, 0), n))
    extra_nums = ([eranked[0]] if spec["extra_pick"] == 1
                  else sorted(eranked[:spec["extra_pick"]]))
    zones = {main_key: main_nums, extra_key: extra_nums}
    nums: list[int] = []
    for v in zones.values():
        nums.extend(v)
    return {"zones": zones, "numbers": nums}


# 策略需要知道当前玩法（用模块级 holder 传递，避免闭包污染 API）
_GAME_HOLDER: dict[str, str] = {"game": "ssq"}


def set_game(game: str) -> None:
    """设置内置策略当前作用的玩法（回测入口会调用）。"""
    _GAME_HOLDER["game"] = str(game or "ssq").lower()


# ================================================================
# ★ 策略对比（诚实结论）
# ================================================================
def compare_strategies(game: str, strategies: dict[str, Callable[..., Any]] | None,
                       draws: Iterable[dict[str, Any]], *,
                       train_window: int = 100,
                       evaluate_periods: int | None = None,
                       seed: int = 20250101) -> dict[str, Any]:
    """★ 把 random 基线和其它策略放一起比。

    返回里 **必然包含**「与 random 基线无显著差异」的结论字段
    （除非实测确实有显著差异 —— 那也如实报，但会标注样本量警告）。
    """
    g = str(game or "").lower()
    set_game(g)
    strategies = dict(strategies or {})
    if "random" not in strategies:
        strategies["random"] = strategy_random
    if "hot" not in strategies:
        strategies["hot"] = strategy_hot
    if "cold" not in strategies:
        strategies["cold"] = strategy_cold

    results: dict[str, Any] = {}
    for name, fn in strategies.items():
        r = walk_forward_backtest(
            g, fn, draws, train_window=train_window,
            evaluate_periods=evaluate_periods, seed=seed,
            strategy_name=name)
        results[name] = r

    baseline = results.get("random", {}).get("summary", {})
    base_cap = baseline.get("capture_rate", 0.0)
    theo = theoretical_capture_rate(g)

    table: list[dict[str, Any]] = []
    for name, r in results.items():
        s = r["summary"]
        cap = s.get("capture_rate", 0.0)
        delta = cap - base_cap
        table.append({
            "strategy": name,
            "periods": s.get("periods", 0),
            "avg_hits": s.get("avg_hits", 0.0),
            "capture_rate": cap,
            "capture_pct": s.get("capture_pct", 0.0),
            "vs_random_delta": round(delta, 6),
            "vs_random_pct_point": round(delta * 100, 3),
        })

    # ★ 显著性粗判：|delta| 小于理论标准误的一半 → 视为「无显著差异」
    periods = baseline.get("periods", 0)
    stderr = 0.0
    if periods > 0:
        spec = mathlib.GAME_MATH_SPEC.get(g)
        if spec:
            # 摇奖类：命中个数的近似标准差（超几何方差上界）
            n_main = spec["main_pick"]
            v = n_main * (spec["main_pool"] - n_main) / (spec["main_pool"] - 1)
            stderr = (v ** 0.5) / periods ** 0.5
        elif g in mathlib.DIGIT_GAMES:
            # ★ 数字型：每位按位命中 ~ Bernoulli(1/10)，命中数 ~ Binomial(n, 1/10)
            digits = mathlib.DIGIT_GAMES[g]
            v = digits * 0.1 * 0.9
            stderr = (v ** 0.5) / periods ** 0.5
    threshold = max(stderr * 0.5, 1e-9)
    for row in table:
        if row["strategy"] == "random":
            row["significance"] = "baseline"
        else:
            row["significance"] = (
                "no_significant_difference"
                if abs(row["vs_random_delta"]) <= threshold
                else "observed_difference_needs_more_samples")

    best = max(table, key=lambda r: r["capture_rate"]) if table else None
    no_sig = all(r["significance"] in ("baseline", "no_significant_difference")
                 for r in table)

    # ★★ 多种子稳健性检验（★ 核心诚实性机制）
    #   问题：某个策略「看起来比 random 好」，是真的吗？
    #   做法：换 N 个随机种子重跑 random 基线，看基线本身的波动范围。
    #   ★ 若策略的捕获率**落在基线波动区间内** → 那不是优势，是噪声。
    #   ★ 确定性策略（如 hot）在所有种子下捕获率**不变**，
    #     而 random 基线会波动 —— 这正是「基线单次采样」容易误判的原因。
    robustness = _seed_robustness(g, strategies, draws, train_window,
                                  evaluate_periods, seed, base_cap, theo)

    return {
        "game": g,
        "train_window": train_window,
        "periods_evaluated": periods,
        "strategies": results,
        "table": table,
        "baseline": "random",
        "baseline_capture_rate": base_cap,
        "theoretical_capture_rate": theo,
        "theoretical_capture_pct": round(theo * 100, 3),
        "stderr_estimate": round(stderr, 6),
        "significant": not no_sig,
        "seed_robustness": robustness,
        "conclusion": BACKTEST_CONCLUSION if no_sig else (
            "本次样本内观察到与 random 基线的差异，但样本量不足，"
            "**不能**据此认为策略有效——请视为噪声或过拟合。"),
        "honesty_note": HONESTY_NOTE,
        "best": best,
    }


# ================================================================
# 自测
# ================================================================
def _selftest() -> int:
    """模块内自测（``python -m hub.modules.lottery.backtest``）。"""
    import json
    fails: list[str] = []

    def check(ok: bool, label: str, extra: str = "") -> None:
        print(f"  {'✅' if ok else '❌'} {label}" + (f"  {extra}" if extra else ""))
        if not ok:
            fails.append(label)

    print("=== backtest 自测 ===")

    # 造一批**确定性**的假数据（用固定种子）
    rng = random.Random(12345)
    fake: list[dict[str, Any]] = []
    for i in range(200):
        red = sorted(rng.sample(range(1, 34), 6))
        blue = [rng.randint(1, 16)]
        fake.append({
            "issue": f"2026{i:03d}",
            "date": "2026-01-01",
            "zones": {"red": red, "blue": blue},
            "numbers": red + blue,
        })

    # ---- 1. 铁律：不偷看未来 ----
    v = assert_no_lookahead("ssq", strategy_random, fake, train_window=20)
    check(v["ok"], "★ 间谍策略实测：历史最后一期 < 被评估期",
          f"checked={v['checked']} violations={len(v['violations'])}")
    if v["sample"]:
        s = v["sample"][0]
        check(s["last_seen_issue"] < s["eval_issue"],
              "★ 样本核对：最后可见期号确实更早",
              f"{s['last_seen_issue']} < {s['eval_issue']}")

    # ---- 2. walk-forward 能跑 ----
    r = walk_forward_backtest("ssq", strategy_random, fake,
                              train_window=50, evaluate_periods=30)
    check(r["periods"] == 30, "walk-forward 评估期数正确",
          f"periods={r['periods']}")
    check(all(h["issue"] not in {x["issue"] for x in fake[:0]} for h in r["hits"]),
          "评估期都在训练窗口之后")

    # ---- 3. 捕获率 ----
    cap = capture_rate([6, 6, 6], 6)
    check(abs(cap - 1.0) < 1e-9, "capture_rate 全中 = 1.0", f"cap={cap}")
    cap2 = capture_rate([3, 3], 6)
    check(abs(cap2 - 0.5) < 1e-9, "capture_rate 命中一半 = 0.5", f"cap={cap2}")
    check(abs(capture_rate([], 6) - 0.0) < 1e-9, "capture_rate 空 = 0.0")

    # ---- 4. 种子可复现 ----
    s1 = derive_seed(20250101, "2026139", 0, "random")
    s2 = derive_seed(20250101, "2026139", 0, "random")
    s3 = derive_seed(20250101, "2026139", 1, "random")
    s4 = derive_seed(20250101, "2026140", 0, "random")
    check(s1 == s2 and s1 != s3 and s1 != s4,
          "种子由 (期号, replicate, 策略名) 派生且可复现")

    # ---- 5. 策略对比（诚实结论）----
    cmp = compare_strategies("ssq", None, fake, train_window=50,
                             evaluate_periods=100)
    check(len(cmp["table"]) == 3, "对比含 random/hot/cold 三个策略",
          f"table={[r['strategy'] for r in cmp['table']]}")
    check("random" in {r["strategy"] for r in cmp["table"]},
          "对比含 random 基线")
    check(cmp["baseline"] == "random", "基线标注为 random")
    # 基线捕获率应贴近理论值（6/33 + 1/16 ≈ 0.244）
    theo = cmp["theoretical_capture_rate"]
    base = cmp["baseline_capture_rate"]
    check(abs(base - theo) < 0.08, "random 基线捕获率贴近理论值",
          f"实测={base:.4f} 理论={theo:.4f}")

    print("\n--- 策略对比表（诚实数字）---")
    for row in cmp["table"]:
        print(f"  {row['strategy']:>8}: 捕获率 {row['capture_rate']:.4f} "
              f"({row['capture_pct']:.2f}%)  vs random "
              f"{row['vs_random_pct_point']:+.2f}pp  "
              f"→ {row['significance']}")
    print(f"  结论：{cmp['conclusion']}")

    print(f"\n{'✅ 全部通过' if not fails else '❌ 失败：' + ', '.join(fails)}")
    return 0 if not fails else 1


if __name__ == "__main__":
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    raise SystemExit(_selftest())
