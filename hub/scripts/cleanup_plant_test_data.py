#!/usr/bin/env python3
"""★ 清理验收过程中产生的测试数据。

★ 清理原则：
  · **打卡记录**（plant_care_logs）→ 全清（原本 0 行）
  · **测试病虫害档案**（plant_issues）→ 全清（原本 0 行）
  · **打卡快照残留**（任务 note 里的 [care-snapshot] 行）→ 清掉
  · **已完成的任务** → 退回「待办」
  · **档案的 last_watered / last_fertilized** → 恢复原值
    （富贵竹 = 2026-12-02；其余原本就是空）
  · **plant_tasks 里的自动日程** → 保留
    （这是「生成养护计划」功能的正常产物，不是测试垃圾；
      验收第 1 条要求 plant_tasks 有真实数据）
"""
from __future__ import annotations

import sys

sys.path.insert(0, "/Users/jiahu/AI-Hub")

from hub import db  # noqa: E402

SNAP = "[care-snapshot]"

print("=== 清理前 ===")
for t in ("plant_tasks", "plant_care_logs", "plant_issues"):
    print(f"  {t}: {db.query_one(f'SELECT COUNT(*) n FROM {t}')['n']} 行")

# 1. 养护记录全清
db.execute("DELETE FROM plant_care_logs")

# 2. 病虫害档案全清（测试时批量建的）
db.execute("DELETE FROM plant_issues")

# 3. 任务：退回已完成 + 清快照
rows = db.query("SELECT id, note FROM plant_tasks WHERE status='已完成' "
                "OR IFNULL(note,'') LIKE ?", (f"%{SNAP}%",))
for r in rows:
    note = str(r["note"] or "")
    cleaned = "\n".join(ln for ln in note.splitlines()
                        if SNAP not in ln).strip()
    db.execute("UPDATE plant_tasks SET status='待办', done_at='', note=? WHERE id=?",
               (cleaned, r["id"]))
print(f"  退回/清理任务: {len(rows)} 条")

# 4. 档案的 last_watered / last_fertilized 恢复原值
#    （只有富贵竹原本有记录：2026-12-02；其余原本是空）
db.execute("UPDATE plant_specimens SET last_watered='', last_fertilized='' "
           "WHERE id != 23")
db.execute("UPDATE plant_specimens SET last_watered='2026-12-02', "
           "last_fertilized='' WHERE id=23")

print("\n=== 清理后 ===")
for t in ("plant_tasks", "plant_care_logs", "plant_issues", "plant_specimens"):
    print(f"  {t}: {db.query_one(f'SELECT COUNT(*) n FROM {t}')['n']} 行")

print("\n=== 档案最近记录 ===")
for r in db.query("SELECT id,name,last_watered,last_fertilized FROM plant_specimens "
                  "WHERE last_watered!='' OR last_fertilized!=''"):
    print("  ", dict(r))

print("\n=== 任务按类型 ===")
for r in db.query("SELECT kind, COUNT(*) n FROM plant_tasks GROUP BY kind ORDER BY n DESC"):
    print(f"  {r['kind']}: {r['n']}")

snap_left = db.query_one(
    "SELECT COUNT(*) n FROM plant_tasks WHERE IFNULL(note,'') LIKE ?",
    (f"%{SNAP}%",))
print(f"\n快照残留: {snap_left['n']} 条")
done = db.query_one("SELECT COUNT(*) n FROM plant_tasks WHERE status='已完成'")
print(f"已完成任务: {done['n']} 条")
