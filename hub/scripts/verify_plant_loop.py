#!/usr/bin/env python3
"""★ 养护闭环端到端验收（打真实 HTTP 接口）。

覆盖验收项：
  1. 生成日程 → plant_tasks 有真实数据
  2. 任务类型多样（浇水/施肥/换盆/除虫/喷雾…）
  3. 幂等：连续生成两次，任务数不翻倍
  4. 打卡闭环：care_logs 有记录 + last_watered 更新 + 倒计时重置
  5. 撤销打卡：能改回
  6. 日历：按月能查到每天的待办
  7. 除虫落地：plant_issues 能创建/关闭
  8. 连续打卡天数 / 完成率能显示
"""
from __future__ import annotations

import json
import subprocess
import sys
import urllib.request

BASE = "http://127.0.0.1:8918"


def call(method: str, path: str, body: dict | None = None):
    url = BASE + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def sql(query: str):
    out = subprocess.run(
        [".venv/bin/python", "-c",
         f"import sys; sys.path.insert(0,'.');from hub import db;"
         f"r=db.query_one({query!r});print(r['n'] if r else 0)"],
        cwd="/Users/jiahu/AI-Hub", capture_output=True, text=True)
    return int(out.stdout.strip() or 0)


def row(query: str):
    out = subprocess.run(
        [".venv/bin/python", "-c",
         f"import sys,json; sys.path.insert(0,'.');from hub import db;"
         f"r=db.query_one({query!r});print(json.dumps(dict(r) if r else {{}},ensure_ascii=False))"],
        cwd="/Users/jiahu/AI-Hub", capture_output=True, text=True)
    return json.loads(out.stdout.strip() or "{}")


def hr(t):
    print("\n" + "=" * 62)
    print("  " + t)
    print("=" * 62)


PASS, FAIL = [], []


def check(name: str, ok: bool, detail: str = ""):
    (PASS if ok else FAIL).append(name)
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"  — {detail}" if detail else ""))


hr("0. 清理上一轮测试痕迹")
sql("DELETE FROM plant_care_logs")
sql("UPDATE plant_tasks SET status='待办', done_at='' WHERE status='已完成'")
sql("UPDATE plant_specimens SET last_watered='2026-12-02', last_fertilized='' WHERE id=23")
print("  已重置")

hr("1. 生成日程")
r1 = call("POST", "/api/care/schedule", {"days": 30})
print(f"  created={r1['created']} updated={r1['updated']} total={r1['total']}")
print(f"  by_kind={r1['by_kind']}")
print(f"  milestone_by_kind={r1['milestone_by_kind']}")
n_tasks = sql("SELECT COUNT(*) n FROM plant_tasks")
check("1.1 plant_tasks 有真实数据", n_tasks > 0, f"{n_tasks} 行")

hr("2. 任务类型多样")
kinds = set(r1["by_kind"]) | set(r1["milestone_by_kind"])
print(f"  全部类型: {sorted(kinds)}")
for k in ("浇水", "施肥", "换盆", "除虫"):
    check(f"2.x 含「{k}」", k in kinds)

hr("3. 幂等：再生成一次")
before = sql("SELECT COUNT(*) n FROM plant_tasks")
r2 = call("POST", "/api/care/schedule", {"days": 30})
after = sql("SELECT COUNT(*) n FROM plant_tasks")
print(f"  第一次: created={r2['created']} updated={r2['updated']}")
print(f"  行数 {before} → {after}")
check("3.1 任务数不翻倍", after == before, f"{before} → {after}")
check("3.2 第二次不新建", r2["created"] == 0, f"created={r2['created']}")

hr("4. 打卡闭环")
sp = row("SELECT * FROM plant_specimens WHERE id=23")
print(f"  打卡前 last_watered = {sp['last_watered']!r}")
plan = call("GET", "/api/care/plan/23")["plan"]
print(f"  打卡前 water_due_in = {plan['water_due_in']} | {plan['water_action']}")

tid = None
trow = row("SELECT * FROM plant_tasks WHERE specimen_id=23 AND kind='浇水' "
            "AND status='待办' ORDER BY planned_on LIMIT 1")
tid = trow.get("id")
print(f"  打卡任务 id={tid} {trow.get('title')} {trow.get('planned_on')}")
ck = call("POST", f"/api/tasks/{tid}/checkin", {"amount": "200ml", "note": "浇透了"})
print(f"  log_id={ck['log_id']} task.status={ck['task']['status']} done_at={ck['task']['done_at']}")
print(f"  打卡后 last_watered = {ck['specimen']['last_watered']!r}")
n_logs = sql("SELECT COUNT(*) n FROM plant_care_logs")
check("4.1 care_logs 有记录", n_logs > 0, f"{n_logs} 行")
lg = row("SELECT * FROM plant_care_logs ORDER BY id DESC LIMIT 1")
print(f"    记录: type={lg.get('type')} happened_on={lg.get('happened_on')} amount={lg.get('amount')}")
check("4.2 last_watered 更新", ck["specimen"]["last_watered"] != "2026-12-02",
      f"→ {ck['specimen']['last_watered']!r}")
plan2 = call("GET", "/api/care/plan/23")["plan"]
print(f"  打卡后 water_due_in = {plan2['water_due_in']} | {plan2['water_action']}")
# 打卡前可能是 None（从没记过浇水）→ 打卡后必须有具体倒计时
before_due = plan["water_due_in"]
if before_due is None:
    check("4.3 下次浇水倒计时重置",
          plan2["water_due_in"] is not None and plan2["water_due_in"] > 0,
          f"None → {plan2['water_due_in']}")
else:
    check("4.3 下次浇水倒计时重置",
          plan2["water_due_in"] is not None and plan2["water_due_in"] >= before_due,
          f"{before_due} → {plan2['water_due_in']}")

hr("5. 撤销打卡")
un = call("POST", f"/api/tasks/{tid}/undo")
print(f"  task.status={un['task']['status']} removed_logs={un['removed_logs']}")
print(f"  撤销后 last_watered = {un['specimen']['last_watered']!r}")
check("5.1 任务退回待办", un["task"]["status"] == "待办")
n_logs2 = sql("SELECT COUNT(*) n FROM plant_care_logs")
check("5.2 养护记录已撤销", n_logs2 == n_logs - 1, f"{n_logs} → {n_logs2}")
check("5.3 last_watered 恢复", un["specimen"]["last_watered"] == "2026-12-02",
      f"→ {un['specimen']['last_watered']!r}")

hr("6. 日历")
cal = call("GET", "/api/calendar?month=2026-12")
print(f"  month={cal['month']} days={len(cal['days'])} summary={cal['summary']}")
nonnull = [d for d in cal["days"] if d["tasks"]]
print(f"  有待办的日期数: {len(nonnull)}")
for d in nonnull[:5]:
    print(f"    {d['date']}: {len(d['tasks'])} 项 — "
          + "、".join(f"{t['kind']}" for t in d["tasks"][:4]))
check("6.1 日历按月返回每天待办", len(nonnull) > 0, f"{len(nonnull)} 天有待办")
check("6.2 有 summary 统计", cal["summary"]["total"] > 0, str(cal["summary"]))

hr("7. 除虫落地：plant_issues")
pi = call("POST", "/api/care/pest-issues", {"auto": True})
print(f"  created={pi['created']} skipped={pi['skipped']}")
for c in pi["candidates"][:4]:
    print(f"    {c['plant_name']} · {c['pest']} · {c['severity']} · exists={c['exists']}")
n_iss = sql("SELECT COUNT(*) n FROM plant_issues")
check("7.1 plant_issues 被创建", n_iss > 0, f"{n_iss} 行")
pi2 = call("POST", "/api/care/pest-issues", {"auto": True})
print(f"  再来一次: created={pi2['created']} skipped={pi2['skipped']}  (幂等)")
check("7.2 幂等（不重复建）", pi2["created"] == 0, f"created={pi2['created']}")
if n_iss:
    iid = row("SELECT id FROM plant_issues ORDER BY id DESC LIMIT 1")["id"]
    r = call("PATCH", f"/api/issues/{iid}", {"status": "已解决", "resolved_on": "2026-12-04"})
    st = row(f"SELECT status FROM plant_issues WHERE id={iid}")
    print(f"  关闭 issue {iid}: status={st.get('status')}")
    check("7.3 档案可关闭", st.get("status") == "已解决")

hr("8. 连续打卡天数 / 完成率")
call("POST", f"/api/tasks/{tid}/checkin", {"amount": "150ml"})
st = call("GET", "/api/care/streak")
print(f"  streak={st['streak']} best={st['best']} total_days={st['total_days']}")
print(f"  week {st['week_done']}/{st['week_total']} = {st['week_rate']}%")
check("8.1 连续天数能显示", st["streak"] >= 1, f"streak={st['streak']}")
check("8.2 本周完成率能显示", st["week_total"] > 0, f"{st['week_rate']}%")
call("POST", f"/api/tasks/{tid}/undo")

hr("结果")
print(f"  PASS {len(PASS)} / FAIL {len(FAIL)}")
if FAIL:
    print("  失败项: " + "、".join(FAIL))
sys.exit(1 if FAIL else 0)
