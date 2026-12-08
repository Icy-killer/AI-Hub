#!/usr/bin/env python
"""彩票历史数据回填脚本（命令行入口）。

用法::

    .venv/bin/python hub/scripts/lottery_backfill.py                 # 全部彩种
    .venv/bin/python hub/scripts/lottery_backfill.py ssq             # 指定彩种
    .venv/bin/python hub/scripts/lottery_backfill.py ssq 03001 26139  # 指定期号区间
    .venv/bin/python hub/scripts/lottery_backfill.py --stats         # 只看现状

★ **诚实性**：这个脚本只写**真正抓到**的数据。抓不到就如实报失败，
  绝不为了凑「10000 期」造数据。每个彩种的**最大可得期数**见
  ``fetcher.SOURCE_LIMITS`` —— 那不是抓取能力的限制，是历史本身就这么长。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from hub.modules.lottery import fetcher, store          # noqa: E402


def show_stats() -> None:
    """打印各彩种的沉淀现状。"""
    print(f"{'彩种':<6}{'归档期数':>10}{'结算条数':>10}  {'期号区间':<20}来源")
    print("-" * 84)
    total = 0
    for g in fetcher.K.GAMES:
        b = store.archive_bounds(g)
        srcs = ", ".join(f"{s['source']}×{s['count']}"
                         for s in store.archive_source_breakdown(g))
        print(f"{g:<6}{b['count']:>10}{store.count_settlements(g):>10}  "
              f"{b['oldest_issue']}~{b['newest_issue']:<12}{srcs}")
        total += b["count"]
    print("-" * 84)
    print(f"{'合计':<6}{total:>10}{store.count_settlements():>10}")
    print()
    print("★ 各彩种最大可得期数（历史本身的长度，不是抓取上限）：")
    for g, lim in fetcher.SOURCE_LIMITS.items():
        have = store.count_archive(g)
        print(f"  {g:<5} 已有 {have:>5} / 可得 {lim['total']:>5}"
              f"  {'✔ 已抓满' if have >= lim['total'] else '（还有缺口）'}")
        print(f"        {lim['note']}")
    print()
    print(f"  七个彩种历史合计约 {fetcher.TOTAL_AVAILABLE} 期。")
    print("  ★ 用户期望的「每个彩种 10000 期打底」**不可能达成** ——")
    print("    原因不是技术限制，而是这几个彩种本身就没有 10000 期历史：")
    print("    排列3/5 每日一期，从 2004 年至今也只有约 7800 期。")
    failures = store.list_fetch_failures("", 20)
    if failures:
        print()
        print(f"失败明细（{store.count_fetch_failures()} 条）：")
        for f in failures:
            print(f"  {f['game']} {f['issue']} [{f['source']}] {f['reason'][:90]}")


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    if "--stats" in sys.argv[1:]:
        show_stats()
        return
    if not args:
        results = fetcher.backfill_all()
    else:
        game = args[0]
        frm = args[1] if len(args) > 1 else ""
        to = args[2] if len(args) > 2 else ""
        results = [fetcher.backfill_game(game, frm, to)]
    for r in results:
        r.pop("failed_issues", None)
        print(json.dumps(r, ensure_ascii=False, indent=1))
    print()
    show_stats()


if __name__ == "__main__":
    main()
