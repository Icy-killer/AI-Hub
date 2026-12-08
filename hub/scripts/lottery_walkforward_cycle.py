#!/usr/bin/env python3
"""★ 彩票算法复盘闭环：一键跑 80/20 样本外回测 → 写复盘 → 写算法库 → 写决策留痕。

用法：
    .venv/bin/python hub/scripts/lottery_walkforward_cycle.py            # 全部玩法
    .venv/bin/python hub/scripts/lottery_walkforward_cycle.py ssq dlt    # 指定玩法

★ 诚实性红线：
  - 只用**真实开奖数据**（``lottery_draws``），绝不生成任何假期号。
  - 规则只在**训练段**上调整；验证段调完才读，一次都不回头。
  - 结论只允许两种：「样本内走强（三条判据全过）」或「没有走强」。
  - 绝不宣称能提高中奖率；每条记录都带负期望声明。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

_HUB_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_HUB_ROOT) not in sys.path:
    sys.path.insert(0, str(_HUB_ROOT))

from hub.modules.lottery import knowledge as K      # noqa: E402
from hub.modules.lottery import review as review_mod  # noqa: E402
from hub.modules.lottery import store                # noqa: E402
from hub.modules.lottery import walkforward as wf    # noqa: E402


def run_one(game: str, apply_rule: bool = True) -> dict:
    """跑一个玩法的完整闭环。"""
    print(f"\n{'=' * 68}")
    print(f"玩法：{game} · {K.get_game(game)['name']}")
    print("=" * 68)

    res = wf.run_walkforward(game=game, train_ratio=0.8, train_window=200)
    if not res.get("ok"):
        print("  跳过：", res.get("error"))
        return res

    split = res["split"]
    si = split["split_issue"]
    print(f"  切分：训练 {split['train_periods']} 期"
          f"（截至 {si['train_last']} {si['train_last_date']}）"
          f" → 验证 {split['valid_periods']} 期"
          f"（{si['valid_first']} {si['valid_first_date']} 起）")
    print(f"  训练段偏差：和值偏差均值 "
          f"{res['train_bias']['sum_bias_mean']} · "
          f"命中率 {res['train_bias']['hit_rate']}")

    before = res["before"]
    rnd = res["random_baseline"]
    print(f"  ★ 修改前（默认权重）：逐位命中率 {before['hit_rate']:.6f}"
          f" · 和值误差均值 {before['sum_abs_error_mean']}"
          f" · 和值偏差 {before['sum_bias_mean']}")
    print(f"  ★ random 基线（{rnd['seeds']} 种子，同口径）："
          f"{rnd['hit_rate_min']:.6f} ~ {rnd['hit_rate_max']:.6f}"
          f"（波动 {rnd['hit_rate_spread_pp']} pp）")

    best = res.get("best_candidate")
    if best:
        after = best["after"]
        print(f"  ★ 修改后（{best['title']}）："
              f"逐位命中率 {after['hit_rate']:.6f}"
              f" · 和值误差均值 {after['sum_abs_error_mean']}"
              f" · 和值偏差 {after['sum_bias_mean']}")
        print(f"    Δ命中率 {best['delta']['hit_rate_pct']:+.4f} pp · "
              f"Δ和值误差 {best['delta']['sum_abs_error_mean']:+.4f} · "
              f"Δ和值偏差 {best['delta']['sum_bias_mean']:+.4f}")

    v = res.get("verdict") or {}
    print(f"  ★ 判据：")
    print(f"      1) 高于 random 基线上界：{v.get('criterion_1_above_random_max')}"
          f"  ({v.get('after_hit_rate')} vs {v.get('random_baseline_max')})")
    print(f"      2) 提升幅度 > 基线波动：{v.get('criterion_2_gain_exceeds_spread')}"
          f"  (增益 {v.get('gain_pp')} pp vs 波动 "
          f"{v.get('random_baseline_spread_pp')} pp)")
    print(f"      3) 和值误差不劣化：{v.get('criterion_3_sum_error_not_worse')}")
    print(f"  ★ 结论：{v.get('verdict')}")
    print(f"  ★ {res['conclusion']}")

    out: dict = {"game": game, "verdict": v.get("verdict"),
                  "stronger": res.get("stronger"),
                  "before": before, "after": (best or {}).get("after"),
                  "random_baseline": rnd, "split": split,
                  "verdict_detail": v}

    # ---- 写复盘记录（lottery_reviews）----
    # 用**验证段最后一期**的实际开奖 + 引擎在该期的预测做复盘
    try:
        rev = review_mod.review(game=game, issue=si["valid_last"])
        if rev.get("ok"):
            rid = wf.persist_review(
                game=game, issue=si["valid_last"],
                algorithm=f"walkforward-{res['stronger'] and 'stronger' or 'not-stronger'}",
                method=res["method"],
                predicted=rev.get("predicted") or {},
                actual=rev.get("actual") or {},
                hit=rev.get("hit") or {},
                accuracy=rev.get("accuracy") or {},
                features=rev.get("features") or {},
                attribution=rev.get("attribution") or {},
                summary={
                    "walkforward": True,
                    "split": split,
                    "before": before,
                    "best_after": (best or {}).get("after"),
                    "random_baseline": rnd,
                    "verdict": v,
                    "stronger": res.get("stronger"),
                    "conclusion": res["conclusion"],
                },
                confidence=float(rev.get("confidence") or 0.0),
                disclaimer=review_mod.REVIEW_DISCLAIMER)
            out["review_id"] = rid["review_id"]
            print(f"  ✓ 复盘已入库 lottery_reviews id={rid['review_id']}")
        else:
            print(f"  - 复盘跳过：{rev.get('error')}")
    except Exception as e:                       # noqa: BLE001
        print(f"  - 复盘写入失败：{e}")

    # ---- 写算法库规则 + 决策留痕 ----
    if apply_rule and best:
        rule = {"weights": {k: v for k, v in best["weights"].items()},
                "params": {k: v for k, v in best["params"].items()},
                "filters": [],
                "note": ("由 80/20 样本外 walk-forward 回测导出。"
                         f"训练 {split['train_periods']} 期调参，"
                         f"验证 {split['valid_periods']} 期评估。"
                         f"结论：{v.get('verdict')}"),
                "evidence": {
                    "before_hit_rate": before["hit_rate"],
                    "after_hit_rate": best["after"].get("hit_rate"),
                    "before_sum_abs_error": before["sum_abs_error_mean"],
                    "after_sum_abs_error": best["after"].get("sum_abs_error_mean"),
                    "random_baseline_min": rnd["hit_rate_min"],
                    "random_baseline_max": rnd["hit_rate_max"],
                    "verdict": v,
                }}
        rationale = (
            f"【样本外回测导出】训练段 {split['train_periods']} 期"
            f"（截至 {si['train_last']}）测得和值偏差 "
            f"{res['train_bias']['sum_bias_mean']}，据此调整权重；"
            f"在**未参与调参**的验证段 {split['valid_periods']} 期上，"
            f"逐位命中率 {before['hit_rate']:.6f} → "
            f"{best['after'].get('hit_rate', 0):.6f}"
            f"（{best['delta']['hit_rate_pct']:+.4f} pp），"
            f"和值误差均值 {before['sum_abs_error_mean']} → "
            f"{best['after'].get('sum_abs_error_mean')}。"
            f"random 基线同口径波动区间 "
            f"{rnd['hit_rate_min']:.6f} ~ {rnd['hit_rate_max']:.6f}。"
            f"结论：{v.get('verdict')}。"
            f"★ 该规则不改变彩票的负期望本质，只调整排序口径。")
        try:
            r = wf.persist_rule(game=game, title=best["title"],
                                kind="param", rule=rule,
                                rationale=rationale,
                                source="walkforward",
                                review_id=int(out.get("review_id") or 0))
            out["rule_id"] = r["rule_id"]
            print(f"  ✓ 算法库已写入 lottery_algorithm_rules "
                  f"id={r['rule_id']}（决策留痕 lottery_rule_decisions）")
        except Exception as e:                   # noqa: BLE001
            print(f"  - 算法库写入失败：{e}")

    return out


def main() -> int:
    games = sys.argv[1:] or list(K.GAMES.keys())
    results = []
    for g in games:
        try:
            results.append(run_one(g))
        except Exception as e:                   # noqa: BLE001
            print(f"  !! {g} 失败：{e}")
            results.append({"game": g, "error": str(e)})
    print(f"\n{'=' * 68}")
    print("汇总")
    print("=" * 68)
    for r in results:
        if r.get("error"):
            print(f"  {r['game']:5} 失败：{r['error']}")
            continue
        v = r.get("verdict") or ""
        b = r.get("before") or {}
        a = r.get("after") or {}
        print(f"  {r['game']:5} 命中率 {b.get('hit_rate', 0):.6f} → "
              f"{a.get('hit_rate', 0):.6f} | "
              f"和值误差 {b.get('sum_abs_error_mean', 0)} → "
              f"{a.get('sum_abs_error_mean', 0)} | {v}")
    n_strong = sum(1 for r in results if r.get("stronger"))
    print(f"\n  ★ 判定为「样本内走强」的玩法：{n_strong} / {len(results)}")
    print("  ★ 彩票数学期望恒为负，任何规则调整都不会改变这一点。")
    out = Path("/Users/jiahu/AI-Hub/data/lottery_walkforward_report.json")
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"  报告已写入 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
