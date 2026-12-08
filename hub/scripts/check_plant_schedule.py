#!/usr/bin/env python3
"""离线验证 schedule.build_schedule（不写库）。"""
from __future__ import annotations

import sys
from collections import Counter
from datetime import date

sys.path.insert(0, "/Users/jiahu/AI-Hub")

from hub.modules.plant import care, schedule, store  # noqa: E402

sps = store.list_specimens()
print(f"标本 {len(sps)} 株")

all_items = []
for sp in sps:
    items = schedule.build_schedule(sp, days=30, weather=None,
                                    today=date.today())
    all_items.extend(items)
    kinds = Counter(i["kind"] for i in items)
    print(f"  {sp['name']:<14} {len(items):>3} 项  {dict(kinds)}")

print()
print("合计", len(all_items), "项")
print("按类型:", dict(Counter(i["kind"] for i in all_items)))
print("覆盖天数:", len({i['planned_on'] for i in all_items}))

print()
print("=== 样例（前 14 条） ===")
for i in all_items[:14]:
    print(f"  {i['planned_on']}  [{i['kind']:<4}] {i['title']}")
    print(f"        依据: {i['why'][:100]}")

print()
print("=== 除虫/换盆/喷雾/修剪/检查 样例 ===")
for k in ("换盆", "除虫", "喷雾", "修剪", "检查", "施肥"):
    ex = [i for i in all_items if i["kind"] == k]
    if ex:
        e = ex[0]
        print(f"  [{k}] {e['planned_on']} {e['title']}")
        print(f"        {e['why'][:110]}")
    else:
        print(f"  [{k}] —— 无")

# 幂等键检查
keys = Counter((i["specimen_id"], i["kind"], i["planned_on"]) for i in all_items)
dups = {k: v for k, v in keys.items() if v > 1}
print()
print("幂等键重复:", len(dups), dups if dups else "(无)")
