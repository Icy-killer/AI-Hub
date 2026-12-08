#!/usr/bin/env python3
"""彩票历史数据合并 + 期数统计（2026-12-06）。

用户诉求：「各个玩法追加不低于 3000 期的数据进来」。

现状（合并前）
--------------
``lottery_draws_archive`` 里已经有 **33362 期真实开奖记录**
（来自中国福彩官网 / 中国体彩官网 / 500彩票网），
但 ``lottery_draws``（引擎读的运行表）只有 1000~1210 期。
★ 所以第一步不是「去网上再抓一遍」，而是**把已经抓回来的底稿合并进运行表**。

本脚本做两件事
--------------
1. ``merge`` —— 把归档表幂等合并进运行表：
   - 按 ``(game, issue)`` 去重（``UNIQUE(game, issue)`` 保证）
   - **不覆盖**已有的非空数据（运行表里的 source 优先级更高时保留）
   - 同步展开 ``lottery_draw_numbers``（引擎按位/按区统计依赖它）
2. ``stats`` —— 打印每个玩法的期数表：合并前/合并后 vs 3000 目标。

用法
----
```bash
cd ~/AI-Hub && .venv/bin/python hub/scripts/lottery_merge_history.py stats
cd ~/AI-Hub && .venv/bin/python hub/scripts/lottery_merge_history.py merge
cd ~/AI-Hub && .venv/bin/python hub/scripts/lottery_merge_history.py stats
```
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hub import db                                  # noqa: E402
from hub.modules.lottery import knowledge as K      # noqa: E402
from hub.modules.lottery import store              # noqa: E402

#: 用户目标：每个玩法 ≥ 3000 期
TARGET = 3000


def _jload(v, default):
    if isinstance(v, str):
        try:
            return json.loads(v)
        except (ValueError, TypeError):
            return default
    return v if v is not None else default


def count_table(table: str) -> dict[str, int]:
    """每个玩法在指定表里的期数。"""
    rows = db.query(f"SELECT game, COUNT(*) c FROM {table} GROUP BY game")
    return {str(r["game"]): int(r["c"]) for r in rows}


def bounds(table: str) -> dict[str, dict[str, str]]:
    rows = db.query(
        f"SELECT game, MIN(issue) lo, MAX(issue) hi FROM {table} GROUP BY game")
    return {str(r["game"]): {"from": str(r["lo"]), "to": str(r["hi"])}
            for r in rows}


def print_stats(title: str = "期数统计") -> None:
    draws = count_table("lottery_draws")
    arch = count_table("lottery_draws_archive")
    dbounds = bounds("lottery_draws")
    abounds = bounds("lottery_draws_archive")
    union = count_table("lottery_draws_union") if _table_exists(
        "lottery_draws_union") else {}

    print("=" * 78)
    print(title)
    print("=" * 78)
    print(f"{'玩法':<10}{'运行表':>8}{'归档表':>9}{'并集':>7}"
          f"{'目标':>7}{'差距':>7}  状态")
    print("-" * 78)
    total_gap = 0
    short_list: list[str] = []
    for code in K.GAMES:
        name = K.GAMES[code]["name"]
        d = draws.get(code, 0)
        a = arch.get(code, 0)
        u = union.get(code, max(d, a))
        gap = max(0, TARGET - u)
        total_gap += gap
        ok = "达标" if u >= TARGET else f"缺 {gap} 期"
        if u < TARGET:
            short_list.append(f"{name}({code}): 现有 {u} / 目标 {TARGET}")
        db_ = dbounds.get(code, {})
        ab = abounds.get(code, {})
        print(f"{name:<10}{d:>8}{a:>9}{u:>7}{TARGET:>7}{gap:>7}  {ok}")
    print("-" * 78)
    print(f"{'合计':<10}{sum(draws.values()):>8}{sum(arch.values()):>9}"
          f"{sum(union.values()) if union else sum(max(draws.get(c, 0), arch.get(c, 0)) for c in K.GAMES):>7}")
    print()
    for code in K.GAMES:
        name = K.GAMES[code]["name"]
        db_ = dbounds.get(code, {})
        ab = abounds.get(code, {})
        print(f"  {name}({code}): 运行表 {db_.get('from','-')}~{db_.get('to','-')}"
              f"  | 归档表 {ab.get('from','-')}~{ab.get('to','-')}")
    if short_list:
        print()
        print("未达标玩法：")
        for s in short_list:
            print(f"  - {s}")
    else:
        print()
        print("★ 全部玩法均已达标（≥3000 期）。")
    return short_list


def _table_exists(name: str) -> bool:
    row = db.query_one(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,))
    return row is not None


def merge(dry_run: bool = False) -> dict:
    """★ 幂等合并：归档表 → 运行表。

    语义：
    - ``(game, issue)`` 已在运行表 → **跳过**（运行表的数据更新、来源更权威）
    - 归档表有、运行表没有 → 插入运行表
    - 每期都同步展开 ``lottery_draw_numbers``
    """
    if dry_run:
        print("[dry-run] 不会写库")
    stats: dict[str, dict[str, int]] = {}
    rows = db.query(
        "SELECT a.game, a.issue, a.draw_date, a.numbers, a.zones, a.pool,"
        " a.sales, a.source, a.source_url,"
        " (SELECT COUNT(*) FROM lottery_draws d"
        "  WHERE d.game=a.game AND d.issue=a.issue) AS exists_in_draws"
        " FROM lottery_draws_archive a ORDER BY a.game, a.issue")
    for r in rows:
        game = str(r["game"])
        issue = str(r["issue"])
        st = stats.setdefault(game, {"inserted": 0, "skipped": 0,
                                     "numbers": 0})
        if int(r["exists_in_draws"] or 0) > 0:
            st["skipped"] += 1
            continue
        st["inserted"] += 1
        if dry_run:
            continue
        nums = [int(n) for n in (_jload(r["numbers"], []) or [])]
        zones = _jload(r["zones"], {})
        if not zones and nums:
            # 没有 zones 的老数据：按玩法区定义切
            zones = _fallback_zones(game, nums)
        store.upsert_draw(
            game=game, issue=issue,
            draw_date=str(r["draw_date"] or ""),
            numbers=nums, zones=zones,
            pool=float(r["pool"] or 0), sales=float(r["sales"] or 0),
            source=str(r["source"] or ""),
            source_url=str(r["source_url"] or ""),
        )
        st["numbers"] += len(nums)
    return stats


def _fallback_zones(game: str, nums: list[int]) -> dict[str, list[int]]:
    """没有 zones 的归档行 → 按玩法的区定义切分号码。"""
    try:
        g = K.get_game(game)
    except Exception:       # noqa: BLE001
        return {}
    zones = g.get("zones") or []
    if not zones:
        return {}
    out: dict[str, list[int]] = {}
    idx = 0
    for z in zones:
        take = int(z.get("pick") or 1)
        out[str(z["key"])] = [int(x) for x in nums[idx:idx + take]]
        idx += take
    return out


def rebuild_numbers() -> int:
    """重建 ``lottery_draw_numbers``（引擎按区/按位统计依赖它）。

    先清空再全量重建 —— 保证与运行表的号码完全一致。
    """
    if _table_exists("lottery_draw_numbers"):
        db.execute("DELETE FROM lottery_draw_numbers")
    n = 0
    rows = db.query("SELECT game, issue, draw_date, numbers, zones"
                    " FROM lottery_draws ORDER BY game, issue")
    for r in rows:
        game = str(r["game"])
        zones = _jload(r["zones"], {})
        if not zones:
            zones = _fallback_zones(game, [int(x) for x in
                                            (_jload(r["numbers"], []) or [])])
        if not zones:
            continue
        pos = 0
        for zk in sorted(zones.keys()):
            for num in zones.get(zk, []):
                db.execute(
                    "INSERT OR IGNORE INTO lottery_draw_numbers"
                    " (game, issue, draw_date, zone, number, position)"
                    " VALUES (?,?,?,?,?,?)",
                    (game, str(r["issue"]), str(r["draw_date"] or ""),
                     zk, int(num), pos))
                pos += 1
                n += 1
    return n


def main() -> None:
    cmd = (sys.argv[1] if len(sys.argv) > 1 else "stats").lower()
    if cmd == "stats":
        print_stats("合并前 · 各玩法期数")
    elif cmd == "merge":
        print("★ 开始合并归档 → 运行表（幂等）…")
        st = merge(dry_run=False)
        print("-" * 60)
        for game, s in sorted(st.items()):
            name = K.GAMES.get(game, {}).get("name", game)
            print(f"  {name}({game}): 新增 {s['inserted']} 期，"
                  f"跳过已存在 {s['skipped']} 期")
        print(f"  展开号码行：重建 {rebuild_numbers()} 行")
        print("-" * 60)
        print_stats("合并后 · 各玩法期数")
    elif cmd == "merge-dry":
        st = merge(dry_run=True)
        for game, s in sorted(st.items()):
            print(f"  {game}: 将新增 {s['inserted']} 期，"
                  f"跳过 {s['skipped']} 期")
    elif cmd == "rebuild-numbers":
        print(f"重建 lottery_draw_numbers：{rebuild_numbers()} 行")
    else:
        print(__doc__)
        sys.exit(1)


if __name__ == "__main__":
    main()
