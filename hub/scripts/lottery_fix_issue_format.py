#!/usr/bin/env python
"""修复历史归档里**期号格式不一致**导致的重复行。

**问题**
------
同一期开奖，不同源的期号写法不一样：

    体彩官方：大乐透 ``07001``（5 位）
    500彩票网：大乐透 ``2007001``（7 位）

2026-12-05 首次回填时没做归一化，导致同一期被当成两条记录
（``UNIQUE(game, issue)`` 拦不住，因为 issue 字符串本来就不同），
期数虚高、统计口径失真。

**修法**
------
1. 用开奖日期的年份 + 期号后 3 位 → 统一成 7 位 ``YYYYNNN``；
2. 同一 ``(game, 归一化期号)`` 有多行时：
   - **优先保留官方源**（cwl > sporttery > 500com）的数据；
   - 用另一来源补齐对方没有的字段（奖池/销售额/奖级结算）；
   - 删掉多余的行。
3. 结算表 ``lottery_settlements`` 同步归一化 issue。

用法::

    .venv/bin/python hub/scripts/lottery_fix_issue_format.py [--dry-run]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from hub import db                                          # noqa: E402
from hub.modules.lottery.fetcher import normalize_issue      # noqa: E402

# 官方源优先级（数字小的更权威）
SOURCE_RANK = {"cwl": 0, "sporttery": 1, "500com": 2}


def main() -> None:
    dry = "--dry-run" in sys.argv
    print(f"{'（试运行，不写库）' if dry else '开始修复'}")

    rows = db.query(
        "SELECT id, game, issue, draw_date, numbers, zones, pool, sales,"
        " source, source_url FROM lottery_draws_archive")
    by_key: dict[tuple[str, str], list[dict]] = {}
    changed = 0
    for r in rows:
        raw = str(r["issue"] or "")
        if len(raw) == 7 and raw.isdigit():
            continue        # 已经是规范格式
        new_issue = normalize_issue(raw, str(r["draw_date"] or ""))
        if not new_issue or new_issue == raw:
            continue
        by_key.setdefault((r["game"], new_issue), []).append(dict(r))
        changed += 1

    if not changed:
        print("  没有需要归一化的期号。")
        return

    print(f"  发现 {changed} 条非 7 位期号，涉及 "
          f"{len(by_key)} 个 (彩种, 期号) 组。")

    merged = 0
    removed = 0
    for (game, issue), group in by_key.items():
        # 组里既有规范格式的已有行，也有待改的
        existing = db.query(
            "SELECT id, game, issue, draw_date, numbers, zones, pool, sales,"
            " source, source_url FROM lottery_draws_archive"
            " WHERE game=? AND issue=?", (game, issue))
        all_rows = [dict(r) for r in existing] + group
        # 按源权威度排序，官方源优先
        all_rows.sort(key=lambda x: SOURCE_RANK.get(str(x.get("source") or ""), 9))
        best = all_rows[0]
        # 用其它源补齐 best 缺���字段
        merged_fields = {
            "pool": float(best.get("pool") or 0),
            "sales": float(best.get("sales") or 0),
            "draw_date": str(best.get("draw_date") or ""),
            "numbers": str(best.get("numbers") or "[]"),
            "zones": str(best.get("zones") or "{}"),
        }
        for other in all_rows[1:]:
            for k in ("pool", "sales"):
                if not merged_fields[k] and other.get(k):
                    merged_fields[k] = float(other[k])
            if not merged_fields["draw_date"] and other.get("draw_date"):
                merged_fields["draw_date"] = str(other["draw_date"])
        if not dry:
            db.execute(
                "UPDATE lottery_draws_archive SET draw_date=?, numbers=?,"
                " zones=?, pool=?, sales=? WHERE game=? AND issue=?",
                (merged_fields["draw_date"], merged_fields["numbers"],
                 merged_fields["zones"], merged_fields["pool"],
                 merged_fields["sales"], game, issue))
            # 删掉同组里多余的旧期号行
            for r in all_rows:
                if str(r.get("issue")) != issue:
                    db.execute("DELETE FROM lottery_draws_archive WHERE id=?",
                               (r["id"],))
                    removed += 1
        merged += 1

    # 结算表同步归一化
    fixed_settle = 0
    for r in db.query("SELECT id, game, issue FROM lottery_settlements"):
        raw = str(r["issue"] or "")
        if len(raw) == 7 and raw.isdigit():
            continue
        # 结算表没有日期，用 20xx 补世纪（这些是体彩源的老期号）
        new_issue = normalize_issue(raw, "20" + raw[:2] + "-01-01")
        if not new_issue or new_issue == raw:
            continue
        if not dry:
            db.execute("UPDATE lottery_settlements SET issue=? WHERE id=?",
                       (new_issue, r["id"]))
        fixed_settle += 1

    print(f"  归一化期号组：{merged}")
    print(f"  删除重复行：{removed}")
    print(f"  结算表归一化：{fixed_settle}")
    if dry:
        print("  （试运行，未写库）")
    else:
        # 最终自检：不该再有重复
        dup = db.query_one(
            "SELECT COUNT(*) c FROM (SELECT game, issue, draw_date"
            " FROM lottery_draws_archive GROUP BY game, issue"
            " HAVING COUNT(*)>1)")["c"]
        print(f"  自检：重复 (game,issue) 行数 = {dup}")


if __name__ == "__main__":
    main()
