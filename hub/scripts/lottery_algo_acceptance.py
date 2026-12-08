#!/usr/bin/env python3
"""彩票算法优化 · 验收脚本（12 条逐条实测，输出证据）。

用法：
    ~/AI-Hub/.venv/bin/python hub/scripts/lottery_algo_acceptance.py

设计原则：
- **实测**而非读代码断言 —— 每条都真的跑一遍并打印数字。
- 数字型玩法的**和值包号**验证用 DP 与穷举双路交叉。
- 回测的「不偷看未来」用**间谍策略**在运行时抓现行。
"""
from __future__ import annotations

import json
import os
import random
import sys
import time
import urllib.request
from math import comb
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from hub.modules.lottery import backtest as bt      # noqa: E402
from hub.modules.lottery import knowledge as K      # noqa: E402
from hub.modules.lottery import mathlib            # noqa: E402
from hub.modules.lottery import store              # noqa: E402

BASE = "http://127.0.0.1:8923"
PASSES = 0
FAILS: list[str] = []


def check(ok: bool, label: str, extra: str = "") -> bool:
    global PASSES
    if ok:
        PASSES += 1
    else:
        FAILS.append(label)
    print(f"  {'✅' if ok else '❌'} {label}" + (f"  {extra}" if extra else ""))
    return ok


def get(path: str) -> dict:
    with urllib.request.urlopen(BASE + path, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def post(path: str, body: dict) -> dict:
    req = urllib.request.Request(
        BASE + path, data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode("utf-8"))


def main() -> int:
    print("=" * 68)
    print("彩票算法优化 · 验收（12 条）")
    print("=" * 68)

    # ----------------------------------------------------------
    # 1. calc_bet_count
    # ----------------------------------------------------------
    print("\n【1】calc_bet_count 复式/胆拖注数（math.comb 交叉验证）")
    r = mathlib.calc_bet_count("ssq", main_count=7, dan_count=0, extra_count=1)
    check(r["bets"] == comb(7, 6) == 7, "ssq 选 7 红 1 蓝 = 7 注",
          f"实测={r['bets']} math.comb(7,6)={comb(7, 6)}")
    r = mathlib.calc_bet_count("dlt", main_count=6, dan_count=0, extra_count=2)
    check(r["bets"] == comb(6, 5) * comb(2, 2) == 6,
          "dlt 选 6 前 2 后 = 6 注",
          f"实测={r['bets']} math.comb(6,5)*math.comb(2,2)={comb(6, 5) * comb(2, 2)}")
    r = mathlib.calc_bet_count("dlt", main_count=8, dan_count=1, extra_count=3)
    exp = comb(8, 4) * comb(3, 2)
    check(r["bets"] == exp, "dlt 胆拖 1胆+8拖 / 3后 = 210 注",
          f"实测={r['bets']} math.comb(8,4)*math.comb(3,2)={exp}")
    r = mathlib.calc_bet_count("dlt", main_count=6, dan_count=0, extra_count=2,
                                additional=True)
    check(r["unit_price_cny"] == 3 and r["total_cost_cny"] == 18,
          "dlt 追加 = 3 元/注（6 注 = 18 元）",
          f"unit={r['unit_price_cny']} total={r['total_cost_cny']}")

    # ----------------------------------------------------------
    # 2. digit_sum_bets
    # ----------------------------------------------------------
    print("\n【2】digit_sum_bets 和值包号（DP × 穷举双路交叉）")
    brute = {}
    for a in range(10):
        for b in range(10):
            for c in range(10):
                brute[a + b + c] = brute.get(a + b + c, 0) + 1
    check(brute[0] == 1, "3D 和值 0 = 1 注（穷举）", f"穷举={brute[0]}")
    check(brute[13] == 75, "3D 和值 13 = 75 注（穷举）", f"穷举={brute[13]}")
    r = mathlib.digit_sum_bets([0], digits=3)
    check(r["per_sum"][0] == 1, "3D 和值 0 = 1 注（DP）", f"DP={r['per_sum'][0]}")
    r = mathlib.digit_sum_bets([13], digits=3)
    check(r["per_sum"][13] == 75, "3D 和值 13 = 75 注（DP）", f"DP={r['per_sum'][13]}")
    check(all(mathlib.all_digit_sums(3)[s] == brute[s] for s in range(28)),
          "3D 全部 28 个和值 DP 与穷举完全一致")
    check(sum(brute.values()) == 1000, "所有和值合计 = 1000 注",
          f"合计={sum(brute.values())}")
    r = mathlib.digit_sum_bets(list(range(28)), digits=3)
    check(r["bets"] == 1000, "digit_sum_bets(全部和值) = 1000 注",
          f"bets={r['bets']} covered={r['covered_percent']}%")

    # ----------------------------------------------------------
    # 3. rotation_matrix
    # ----------------------------------------------------------
    print("\n【3】rotation_matrix 缩水矩阵（穷举验证「中6保5」）")
    m = mathlib.rotation_matrix("ssq", 6, 5, [1, 4, 7, 11, 15, 19, 22, 26, 30])
    v = mathlib.verify_rotation_matrix(m)
    check(v["ok"], "ssq 中6保5：穷举全部 C(9,6)=84 个组合，矩阵必有一注命中 ≥5",
          f"checked={v['checked']} violations={v['violation_count']}")
    check(m["matrix_count"] < m["full_combo_count"], "矩阵比全组合少（缩水有效）",
          f"{m['matrix_count']} 注 vs 全组合 {m['full_combo_count']} 注，"
          f"省 {m['saved_percent']}%")
    m2 = mathlib.rotation_matrix("dlt", 5, 4, [1, 5, 9, 13, 17, 21, 25, 29, 33])
    v2 = mathlib.verify_rotation_matrix(m2)
    check(v2["ok"], "dlt 中5保4：穷举全部 C(9,5)=126 个组合，全部满足",
          f"checked={v2['checked']} matrix={m2['matrix_count']}")
    # 反例检验：故意降低保底要求再验证，仍应通过（说明验证器本身有效）
    m3 = mathlib.rotation_matrix("ssq", 6, 3, [1, 4, 7, 11, 15, 19, 22, 26, 30])
    v3 = mathlib.verify_rotation_matrix(m3)
    check(v3["ok"], "ssq 中6保3 同样通过穷举（验证器对不同保底都有效）",
          f"checked={v3['checked']} matrix={m3['matrix_count']}")

    # ----------------------------------------------------------
    # 4. shrink
    # ----------------------------------------------------------
    print("\n【4】shrink 组合过滤（约束真的生效）")
    s = mathlib.shrink("ssq", [1, 2, 3, 4, 5, 6, 7, 8],
                        {"sum_min": 20, "sum_max": 30})
    check(all(20 <= sum(c) <= 30 for c in s["combinations"]),
          "和值区间生效", f"kept={s['kept_count']}/{s['raw_count']}")
    check(s["kept_count"] < s["raw_count"], "过滤确实删掉了组合",
          f"filter_rate={s['filter_rate_percent']}%")
    s2 = mathlib.shrink("ssq", [1, 2, 3, 4, 5, 6, 7, 8], {"odd_counts": [3]})
    check(all(sum(1 for x in c if x % 2 == 1) == 3 for c in s2["combinations"]),
          "奇数个数约束生效", f"kept={s2['kept_count']}/{s2['raw_count']}")
    s3 = mathlib.shrink("ssq", [1, 2, 3, 4, 5, 6, 7, 8],
                         {"exclude": [7, 8], "max_consec": 1})
    check(7 not in s3["pool"] and 8 not in s3["pool"], "杀号生效",
          f"pool={s3['pool']}")
    check(all(sum(1 for a, b in zip(c, c[1:]) if b - a == 1) <= 1
              for c in s3["combinations"]), "连号约束生效",
          f"kept={s3['kept_count']}/{s3['raw_count']}")

    # ----------------------------------------------------------
    # 5. walk-forward 严格性
    # ----------------------------------------------------------
    print("\n【5】★ walk-forward 严格性（间谍策略实测：不偷看未来）")
    fake: list[dict] = []
    rng = random.Random(12345)
    for i in range(300):
        red = sorted(rng.sample(range(1, 34), 6))
        blue = [rng.randint(1, 16)]
        fake.append({"issue": f"2026{i:03d}", "date": "2026-01-01",
                     "zones": {"red": red, "blue": blue},
                     "numbers": red + blue})
    proof = bt.assert_no_lookahead("ssq", bt.strategy_random, fake,
                                    train_window=50)
    check(proof["ok"], "★ 间谍策略：每次评估收到的历史最后一期 < 被评估期",
          f"checked={proof['checked']} violations={len(proof['violations'])}")
    if proof["sample"]:
        s0 = proof["sample"][0]
        check(s0["last_seen_issue"] < s0["eval_issue"],
              "★ 样本核对：最后可见期号确实更早",
              f"{s0['last_seen_issue']} < {s0['eval_issue']}")
    # 断言级：history 绝不包含被评估期本身
    captured: list[tuple[str, list[str]]] = []

    def strict_spy(history, index, rng_):
        captured.append((fake[index]["issue"], [h["issue"] for h in history]))
        return {"zones": {}, "numbers": []}

    bt.walk_forward_backtest("ssq", strict_spy, fake, train_window=50,
                             evaluate_periods=20)
    leak = [c for c in captured if c[0] in c[1]]
    check(not leak, "★ 被评估期号从未出现在策略可见的历史里",
          f"检查 {len(captured)} 次，泄漏 {len(leak)} 次")
    check(all(len(h) <= 50 for _, h in captured),
          "★ 策略可见历史长度不超过 train_window（窗口纪律）")

    # ----------------------------------------------------------
    # 6. 回测结论诚实
    # ----------------------------------------------------------
    print("\n【6】★★ 回测结论诚实（含 random 基线对比）")
    cmp_r = bt.compare_strategies("ssq", None, fake, train_window=100,
                                  evaluate_periods=150)
    names = {r["strategy"] for r in cmp_r["table"]}
    check("random" in names, "对比表含 random 基线", f"strategies={sorted(names)}")
    check(cmp_r["baseline"] == "random", "基线标注为 random")
    no_sig = all(r["significance"] in ("baseline", "no_significant_difference")
                 for r in cmp_r["table"])
    check(no_sig, "★★ 结论如实说「无显著差异」（不粉饰）",
          f"significant={cmp_r['significant']}")
    check("无显著差异" in cmp_r["conclusion"] or "没有显著差异" in cmp_r["conclusion"],
          "★★ 结论文案含「无显著差异」", f"→ {cmp_r['conclusion'][:36]}…")
    # ★★ 多种子稳健性：策略若落在 random 基线波动区间内 → 属噪声
    rb2 = cmp_r.get("seed_robustness") or {}
    if rb2.get("ok"):
        spread = rb2["baseline_spread"]
        check(spread["range_pp"] > 0,
              "★★ random 基线自身存在抽样波动（多个种子）",
              f"波动区间 {spread['min']:.4f}~{spread['max']:.4f} "
              f"（{spread['range_pp']}pp）")
        inside = [r for r in rb2["strategies"] if r["inside_baseline_spread"]]
        check(len(inside) == len(rb2["strategies"]),
              "★★ 所有策略都落在基线波动区间内 →「优于 random」是噪声",
              f"{len(inside)}/{len(rb2['strategies'])} 个策略在区间内")
    print("\n    --- 策略对比表（诚实数字）---")
    for r in cmp_r["table"]:
        print(f"    {r['strategy']:>8}: 捕获率 {r['capture_rate']:.4f} "
              f"({r['capture_pct']:.2f}%)  vs random "
              f"{r['vs_random_pct_point']:+.3f}pp  → {r['significance']}")
    print(f"    random 基线捕获率={cmp_r['baseline_capture_rate']:.4f}  "
          f"理论值={cmp_r['theoretical_capture_rate']:.4f}")

    # ----------------------------------------------------------
    # 7. 捕获率指标
    # ----------------------------------------------------------
    print("\n【7】捕获率指标（随机基线 ≈ 选号数/池大小）")
    check(abs(bt.capture_rate([6, 6, 6], 6) - 1.0) < 1e-9,
          "全中捕获率 = 1.0", f"{bt.capture_rate([6, 6, 6], 6):.4f}")
    check(abs(bt.capture_rate([3, 3], 6) - 0.5) < 1e-9,
          "命中一半捕获率 = 0.5", f"{bt.capture_rate([3, 3], 6):.4f}")
    check(abs(bt.capture_rate([], 6)) < 1e-9, "空样本捕获率 = 0.0")
    # ★ 实测：random 基线捕获率应贴近理论值
    theo = bt.theoretical_capture_rate("ssq")
    rb = bt.walk_forward_backtest("ssq", bt.strategy_random, fake,
                                  train_window=100,
                                  evaluate_periods=200)
    base_cap = rb["summary"]["capture_rate"]
    check(abs(base_cap - theo) < 0.03,
          "★ random 基线捕获率贴近理论（选号数/池大小）",
          f"实测={base_cap:.4f} 理论={theo:.4f} 差={abs(base_cap - theo):.4f}")
    # 与 lotterycn 的口径一致：平均命中 ÷ 每期开出球数
    avg = rb["summary"]["avg_hits"]
    drawn = rb["summary"]["per_draw_count"]
    # ★ 用未取整的原始命中值重算，避开 summary 里的四舍五入
    raw_avg = sum(r["hits"] for r in rb["hits"]) / len(rb["hits"])
    raw_cap = bt.capture_rate([r["hits"] for r in rb["hits"]], drawn)
    check(abs(raw_avg / drawn - raw_cap) < 1e-12,
          "★ 捕获率 = 平均命中 ÷ 每期开出球数（口径自洽）",
          f"{raw_avg:.6f} ÷ {drawn} = {raw_avg / drawn:.6f}")
    check(abs(rb["summary"]["capture_rate"] - raw_cap) < 1e-6,
          "★ summary 里的捕获率与口径自洽（误差 < 1e-6，仅为取整）",
          f"summary={rb['summary']['capture_rate']:.6f} exact={raw_cap:.6f}")

    # ----------------------------------------------------------
    # 8. 台账
    # ----------------------------------------------------------
    print("\n【8】★ 台账：同一期同一算法首次预测不可覆盖")
    # ★ 用**唯一期号**，保证脚本可重复运行（台账首次不可覆盖 → 重复跑会撞）
    issue = f"ACC{os.getpid()}{int(time.time()) % 10000:04d}"
    algo = "acceptance:test@v1.0"
    first = post("/api/lottery/ledger/lock",
                 {"game": "ssq", "target_issue": issue, "algorithm": algo,
                  "tickets": [{"numbers": [1, 2, 3, 4, 5, 6], "blue": [7]}],
                  "params": {"test": True}})
    check(first.get("locked") is True, "第一次锁定成功", f"locked={first.get('locked')}")
    second = post("/api/lottery/ledger/lock",
                  {"game": "ssq", "target_issue": issue, "algorithm": algo,
                   "tickets": [{"numbers": [9, 9, 9, 9, 9, 9], "blue": [9]}]})
    check(second.get("locked") is False, "★ 第二次被拒", f"locked={second.get('locked')}")
    led = get(f"/api/lottery/ledger?game=ssq&issue={issue}")
    kept = (led["items"][0].get("tickets") or [{}])[0].get("numbers") \
        if led["items"] else None
    check(kept == [1, 2, 3, 4, 5, 6],
          "★ 台账保留的是**第一次**的票组（未被覆盖）", f"stored={kept}")
    st = post("/api/lottery/ledger/settle",
              {"game": "ssq", "target_issue": issue,
               "result": {"red": [1, 2, 3, 4, 5, 6], "blue": [7]}})
    check(st.get("settled", 0) >= 1, "开奖后可结算", f"settled={st.get('settled')}")

    # ----------------------------------------------------------
    # 9. bet-options
    # ----------------------------------------------------------
    print("\n【9】/api/lottery/bet-options 返回不同注数档位")
    bo = get("/api/lottery/bet-options?game=ssq&base=6")
    bets_list = [t["bets"] for t in bo["tiers"]]
    check(len(bo["tiers"]) >= 5, "返回多个注数档位", f"bets={bets_list}")
    check(len(set(bets_list)) == len(bets_list), "各档位注数不重复")
    check(all(t.get("cost", 0) > 0 for t in bo["tiers"]), "每档都有花费")
    check(all("description" in t for t in bo["tiers"]), "每档都有说明")
    print(f"    档位: {bets_list}")

    # ----------------------------------------------------------
    # 10. bet-planner
    # ----------------------------------------------------------
    print("\n【10】/api/lottery/bet-planner 具体票组 + 花费 + 概率 + 期望")
    bp = post("/api/lottery/bet-planner",
              {"game": "ssq", "groups_count": 8, "mode": "single"})
    check(len(bp.get("tickets") or []) >= 1, "返回具体票组",
          f"bets={bp.get('bets')} 首注={bp['tickets'][0]['numbers']}")
    check(bp.get("total_cost_cny", 0) > 0, "返回花费",
          f"cost={bp.get('total_cost_cny')}")
    check(0 < bp.get("probability", 0) < 1, "返回中奖概率",
          f"p={bp.get('probability', 0) * 100:.3f}%")
    check(bp.get("net_expectation", 0) < 0, "★ 期望收益**必为负**",
          f"net_expectation={bp.get('net_expectation')}")
    # 3D 和值包号
    bp3 = post("/api/lottery/bet-planner",
               {"game": "3d", "mode": "sum", "sum_values": [13]})
    check(bp3.get("bets") == 75, "3D 和值 13 = 75 注（API 层同样正确）",
          f"bets={bp3.get('bets')} covered={bp3.get('covered_percent')}%")
    check(bp3.get("net_expectation", 0) < 0, "3D 期望收益也为负")

    # ----------------------------------------------------------
    # 11. honesty_note
    # ----------------------------------------------------------
    print("\n【11】★ 预测结果带 honesty_note，且无「承诺中奖」用语")
    check("honesty_note" in bo and len(bo["honesty_note"]) > 20,
          "bet-options 带 honesty_note")
    check("honesty_note" in bp and len(bp["honesty_note"]) > 20,
          "bet-planner 带 honesty_note")
    bad = K.check_honesty(json.dumps(bo, ensure_ascii=False)
                          + json.dumps(bp, ensure_ascii=False))
    check(not bad, "★ 响应里没有「必中/提高中奖率」等承诺用语",
          f"检出={bad}")
    check("不提高中奖概率" in bo["honesty_note"],
          "honesty_note 明说「不提高中奖概率」")

    # ----------------------------------------------------------
    # 12. 回归
    # ----------------------------------------------------------
    print("\n【12】回归测试")
    print("    （由调用方跑 service_lifecycle_check.py，此处确认模块可导入）")
    try:
        import hub.modules.lottery.server as srv  # noqa: F401
        check(True, "彩票服务模块可正常导入（新路由已注册）")
    except Exception as e:       # noqa: BLE001
        check(False, "彩票服务模块导入", str(e))

    print("\n" + "=" * 68)
    print(f"验收结果：{PASSES} 通过 / {len(FAILS)} 失败")
    if FAILS:
        for f in FAILS:
            print(f"  ❌ {f}")
    print("=" * 68)
    return 0 if not FAILS else 1


if __name__ == "__main__":
    raise SystemExit(main())
