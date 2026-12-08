#!/usr/bin/env python3
"""★ 闭环终检：打卡 → 重新生成日程 → 未来任务真的变了。

这是最关键的一环：
    打卡改了 last_watered → 下次算出的浇水间隔基准变了
    → 重新生成的日程里，后续浇水任务的**日期**应该跟着挪。

跑完自动清理。
"""
from __future__ import annotations

import json
import subprocess
import sys
import urllib.request

BASE = "http://127.0.0.1:8918"


def call(method: str, path: str, body: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if data:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read().decode())


def rows(q: str):
    out = subprocess.run(
        [".venv/bin/python", "-c",
         f"import sys,json; sys.path.insert(0,'.');from hub import db;"
         f"print(json.dumps([dict(r) for r in db.query({q!r})],ensure_ascii=False))"],
        cwd="/Users/jiahu/AI-Hub", capture_output=True, text=True)
    return json.loads(out.stdout.strip() or "[]")


def exec_sql(q: str):
    subprocess.run(
        [".venv/bin/python", "-c",
         f"import sys; sys.path.insert(0,'.');from hub import db;db.execute({q!r})"],
        cwd="/Users/jiahu/AI-Hub", capture_output=True, text=True)


def water_dates(sid: int) -> list[str]:
    return [r["planned_on"] for r in rows(
        f"SELECT planned_on FROM plant_tasks WHERE specimen_id={sid} "
        f"AND kind='浇水' ORDER BY planned_on")]


print("=" * 68)
print("  闭环终检：打卡 → 重算 → 后续浇水日期是否跟着挪")
print("=" * 68)

exec_sql("DELETE FROM plant_care_logs")
exec_sql("UPDATE plant_tasks SET status='待办', done_at='' WHERE status='已完成'")
exec_sql("UPDATE plant_specimens SET last_watered='2026-12-02', last_fertilized='' WHERE id=23")

# 清掉快照
for r in rows("SELECT id, note FROM plant_tasks WHERE IFNULL(note,'') LIKE '%[care-snapshot]%'"):
    note = "\n".join(ln for ln in str(r["note"] or "").splitlines()
                     if "[care-snapshot]" not in ln).strip()
    exec_sql(f"UPDATE plant_tasks SET note='{note}' WHERE id={r['id']}")

call("POST", "/api/care/schedule", {"days": 30, "replace": True})
d0 = water_dates(23)
plan0 = call("GET", "/api/care/plan/23")["plan"]
print(f"\n  【打卡前】")
print(f"    last_watered   = {rows('SELECT last_watered FROM plant_specimens WHERE id=23')[0]['last_watered']!r}")
print(f"    water_days     = {plan0['water_days']}")
print(f"    water_due_in   = {plan0['water_due_in']}   {plan0['water_action']}")
print(f"    未来浇水日期   = {d0[:6]}")

# 打卡
t = rows("SELECT id,title FROM plant_tasks WHERE specimen_id=23 AND kind='浇水' "
         "AND status='待办' ORDER BY planned_on LIMIT 1")[0]
ck = call("POST", f"/api/tasks/{t['id']}/checkin", {"amount": "200ml"})
plan1 = call("GET", "/api/care/plan/23")["plan"]
print(f"\n  【打卡后】(task #{t['id']} {t['title']})")
print(f"    last_watered   = {ck['specimen']['last_watered']!r}   ← 写回了")
print(f"    water_days     = {plan1['water_days']}")
print(f"    water_due_in   = {plan1['water_due_in']}   {plan1['water_action']}   ← 倒计时重置")
print(f"    care_logs      = {len(rows('SELECT * FROM plant_care_logs'))} 条   ← 养护记录落库")

# 重新生成日程（模拟用户次日点「生成养护计划」）
call("POST", "/api/care/schedule", {"days": 30, "replace": True})
d1 = water_dates(23)
print(f"\n  【重新生成日程后】")
print(f"    未来浇水日期   = {d1[:6]}")
changed = d0 != d1
print(f"\n  ⇒ 日程是否随打卡变化：{'★是（闭环成立）' if changed else '否'}")

# 撤销 → 恢复
un = call("POST", f"/api/tasks/{t['id']}/undo")
call("POST", "/api/care/schedule", {"days": 30, "replace": True})
d2 = water_dates(23)
plan2 = call("GET", "/api/care/plan/23")["plan"]
print(f"\n  【撤销打卡后】")
print(f"    last_watered   = {un['specimen']['last_watered']!r}")
print(f"    water_due_in   = {plan2['water_due_in']}   {plan2['water_action']}")
print(f"    未来浇水日期   = {d2[:6]}")
print(f"    ⇒ 撤销后日程{'完全还原' if d2 == d0 else '★未还原'}")

# 清理
exec_sql("DELETE FROM plant_care_logs")
exec_sql("DELETE FROM plant_issues")
exec_sql("UPDATE plant_tasks SET status='待办', done_at='' WHERE status='已完成'")
for r in rows("SELECT id, note FROM plant_tasks WHERE IFNULL(note,'') LIKE '%[care-snapshot]%'"):
    note = "\n".join(ln for ln in str(r["note"] or "").splitlines()
                     if "[care-snapshot]" not in ln).strip()
    exec_sql(f"UPDATE plant_tasks SET note='{note}' WHERE id={r['id']}")
exec_sql("UPDATE plant_specimens SET last_watered='', last_fertilized='' WHERE id != 23")
exec_sql("UPDATE plant_specimens SET last_watered='2026-12-02', last_fertilized='' WHERE id=23")
call("POST", "/api/care/schedule", {"days": 30, "replace": True})

print(f"\n  【清理完成】")
print(f"    plant_tasks={len(rows('SELECT * FROM plant_tasks'))}  "
      f"care_logs={len(rows('SELECT * FROM plant_care_logs'))}  "
      f"issues={len(rows('SELECT * FROM plant_issues'))}")
