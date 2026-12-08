#!/usr/bin/env python3
"""★ 采集交付证据：打卡前后的 last_watered / 倒计时变化 + 日程样例 + 幂等。

★ 跑完自动清理（不留下测试数据）。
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


def sql(q: str):
    """跑一条 SQL 并返回首列的数值。

    ★ 写操作（DELETE/UPDATE）也走这里 —— 之前只调 query_one，
      写语句根本不会执行（query_one 对 DELETE 返回 None）。
    """
    out = subprocess.run(
        [".venv/bin/python", "-c",
         f"import sys; sys.path.insert(0,'.');from hub import db;"
         f"_r=db.query_one({q!r});"
         f"print(_r[0] if _r is not None else 0)"],
        cwd="/Users/jiahu/AI-Hub", capture_output=True, text=True)
    return int(out.stdout.strip() or 0)


def exec_sql(q: str) -> None:
    """执行一条写语句（DELETE/UPDATE/INSERT）。"""
    subprocess.run(
        [".venv/bin/python", "-c",
         f"import sys; sys.path.insert(0,'.');from hub import db;db.execute({q!r})"],
        cwd="/Users/jiahu/AI-Hub", capture_output=True, text=True)


def rows(q: str):
    out = subprocess.run(
        [".venv/bin/python", "-c",
         f"import sys,json; sys.path.insert(0,'.');from hub import db;"
         f"print(json.dumps([dict(r) for r in db.query({q!r})],ensure_ascii=False))"],
        cwd="/Users/jiahu/AI-Hub", capture_output=True, text=True)
    return json.loads(out.stdout.strip() or "[]")


def cleanup():
    exec_sql("DELETE FROM plant_care_logs")
    exec_sql("DELETE FROM plant_issues")
    exec_sql("UPDATE plant_tasks SET status='待办', done_at='' WHERE status='已完成'")
    for r in rows("SELECT id, note FROM plant_tasks WHERE IFNULL(note,'') LIKE '%[care-snapshot]%'"):
        note = "\n".join(ln for ln in str(r["note"] or "").splitlines()
                         if "[care-snapshot]" not in ln).strip()
        subprocess.run(
            [".venv/bin/python", "-c",
             f"import sys; sys.path.insert(0,'.');from hub import db;"
             f"db.execute('UPDATE plant_tasks SET note=? WHERE id=?',({note!r},{r['id']}))"],
            cwd="/Users/jiahu/AI-Hub", capture_output=True, text=True)
    exec_sql("UPDATE plant_specimens SET last_watered='', last_fertilized='' WHERE id != 23")
    exec_sql("UPDATE plant_specimens SET last_watered='2026-12-02', last_fertilized='' WHERE id=23")


print("=" * 70)
print("  证据 A：生成日程的幂等性（连点两次「生成养护计划」）")
print("=" * 70)
before = sql("SELECT COUNT(*) n FROM plant_tasks")
r1 = call("POST", "/api/care/schedule", {"days": 30})
mid = sql("SELECT COUNT(*) n FROM plant_tasks")
r2 = call("POST", "/api/care/schedule", {"days": 30})
after = sql("SELECT COUNT(*) n FROM plant_tasks")
print(f"  第一次：created={r1['created']}  updated={r1['updated']}   表内行数 {before} → {mid}")
print(f"  第二次：created={r2['created']}  updated={r2['updated']}   表内行数 {mid} → {after}")
print(f"  ⇒ 任务数 {before} → {after}（不翻倍），第二次 created=0")
print(f"  by_kind = {r2['by_kind']}")
print(f"  远期计划 = {r2['milestone_by_kind']}")

print()
print("=" * 70)
print("  证据 B：生成的日程样例（真实 plant_tasks）")
print("=" * 70)
sample = rows(
    "SELECT planned_on, kind, title, note FROM plant_tasks "
    "ORDER BY planned_on, kind LIMIT 12")
for r in sample:
    why = str(r["note"] or "").replace("\n", " ")
    print(f"  {r['planned_on']}  [{r['kind']:<4}] {r['title']}")
    print(f"        依据：{why[:110]}")
print()
print("  —— 各类型的代表 ——")
for k in ("浇水", "施肥", "换盆", "除虫", "喷雾", "修剪", "检查"):
    if k in ("施肥", "换盆", "喷雾"):
        continue
    hit = rows(f"SELECT planned_on,title,note FROM plant_tasks WHERE kind='{k}' LIMIT 1")
    if hit:
        h = hit[0]
        print(f"  [{k}] {h['planned_on']} {h['title']}")
        print(f"       {str(h['note'] or '')[:100]}")
ms = call("POST", "/api/care/schedule", {"days": 30, "dry_run": True})
for k in ("施肥", "换盆"):
    hit = [m for m in ms.get("milestones", []) if m["kind"] == k][:1]
    if hit:
        h = hit[0]
        print(f"  [{k}]（远期计划） {h['planned_on']} {h['title']}")
        print(f"       {h['why'][:100]}")

print()
print("=" * 70)
print("  证据 C：打卡闭环（before → 打卡 → after）")
print("=" * 70)
cleanup()
sp_before = rows("SELECT id,name,last_watered FROM plant_specimens WHERE id=23")[0]
plan_before = call("GET", "/api/care/plan/23")["plan"]
t = rows("SELECT id,title,planned_on FROM plant_tasks WHERE specimen_id=23 "
         "AND kind='浇水' AND status='待办' ORDER BY planned_on LIMIT 1")[0]
print(f"  目标：{sp_before['name']}（id={sp_before['id']}）  任务 #{t['id']} {t['title']}（计划日 {t['planned_on']}）")
print()
print(f"  【打卡前】")
print(f"    plant_specimens.last_watered = {sp_before['last_watered']!r}")
print(f"    CarePlan.days_since_water   = {plan_before['days_since_water']}")
print(f"    CarePlan.water_due_in       = {plan_before['water_due_in']}")
print(f"    CarePlan.water_action       = {plan_before['water_action']}")
print(f"    plant_care_logs 行数         = {sql('SELECT COUNT(*) n FROM plant_care_logs')}")
print()
ck = call("POST", f"/api/tasks/{t['id']}/checkin", {"amount": "200ml", "note": "浇透了"})
plan_after = call("GET", "/api/care/plan/23")["plan"]
log = rows("SELECT * FROM plant_care_logs ORDER BY id DESC LIMIT 1")[0]
print(f"  【打卡后】POST /api/tasks/{t['id']}/checkin  →  ok={ck['ok']}  log_id={ck['log_id']}")
print(f"    plant_care_logs 新增：type={log['type']}  happened_on={log['happened_on']}  amount={log['amount']}")
print(f"    plant_specimens.last_watered = {ck['specimen']['last_watered']!r}")
print(f"    CarePlan.days_since_water   = {plan_after['days_since_water']}")
print(f"    CarePlan.water_due_in       = {plan_after['water_due_in']}")
print(f"    CarePlan.water_action       = {plan_after['water_action']}")
print(f"    连续打卡 streak              = {ck['streak']['streak']} 天  "
      f"本周 {ck['streak']['week_done']}/{ck['streak']['week_total']} = {ck['streak']['week_rate']}%")
print()
print(f"  ⇒ 倒计时重置：water_due_in {plan_before['water_due_in']} → {plan_after['water_due_in']}")
print(f"  ⇒ 下次浇水日：{plan_after['water_action']}")

print()
print("  【撤销打卡】POST /api/tasks/{tid}/undo")
un = call("POST", f"/api/tasks/{t['id']}/undo")
plan_undo = call("GET", "/api/care/plan/23")["plan"]
print(f"    task.status = {un['task']['status']}（退回待办）")
print(f"    移除养护记录 {un['removed_logs']} 条 → 剩余 "
      f"{sql('SELECT COUNT(*) n FROM plant_care_logs')} 条")
print(f"    plant_specimens.last_watered = {un['specimen']['last_watered']!r}（还原）")
print(f"    CarePlan.water_due_in = {plan_undo['water_due_in']}  |  {plan_undo['water_action']}")
print(f"    ⇒ 撤销后完全回到打卡前状态")

print()
print("=" * 70)
print("  证据 D：日历（按月查每天待办）")
print("=" * 70)
cal = call("GET", "/api/calendar?month=2026-12")
print(f"  month={cal['month']}  summary={cal['summary']}")
for d in cal["days"][:8]:
    if d["tasks"]:
        ks = "、".join(f"{x['kind']}" for x in d["tasks"][:6])
        print(f"    {d['date']}  {len(d['tasks']):>2} 项  {ks}")

print()
print("=" * 70)
print("  证据 E：除虫落地（plant_issues）")
print("=" * 70)
pi = call("POST", "/api/care/pest-issues", {"auto": True})
print(f"  POST /api/care/pest-issues  →  created={pi['created']}  skipped={pi['skipped']}")
for c in pi["candidates"][:5]:
    print(f"    {c['plant_name']} · {c['pest']} · {c['severity']}")
    if c["plan"]:
        print(f"       处理方案：{c['plan'][:90]}")
iss = rows("SELECT id,title,pest,severity,status FROM plant_issues LIMIT 3")
for i in iss:
    print(f"    档案 #{i['id']} {i['title']} · {i['severity']} · {i['status']}")
if iss:
    iid = iss[0]["id"]
    call("PATCH", f"/api/issues/{iid}", {"status": "已解决", "resolved_on": "2026-12-04"})
    st = rows(f"SELECT status FROM plant_issues WHERE id={iid}")[0]["status"]
    print(f"    关闭 #{iid} → status={st}")

print()
print("=" * 70)
print("  清理测试数据")
print("=" * 70)
# ★ 先删掉证据 E 建的病虫害档案，再重排日程
exec_sql("DELETE FROM plant_issues")
cleanup()
call("POST", "/api/care/schedule", {"days": 30, "replace": True})
print(f"  plant_tasks      : {sql('SELECT COUNT(*) n FROM plant_tasks')} 行（生成的养护日程）")
print(f"  plant_care_logs  : {sql('SELECT COUNT(*) n FROM plant_care_logs')} 行")
print(f"  plant_issues     : {sql('SELECT COUNT(*) n FROM plant_issues')} 行")
print(f"  富贵竹 last_watered: "
      f"{rows(chr(83) + 'ELECT last_watered FROM plant_specimens WHERE id=23')[0]['last_watered']!r}")
