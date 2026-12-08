#!/usr/bin/env python3
"""造/清 测试数据（chart-fix-a 验收用）。

★ 为什么要造数据：
  finance 的「收支趋势」「净资产曲线」两个图在库里没有数据时是**空状态**，
  不渲染 canvas → 验收脚本采不到它们 → 整改效果没被验证到。

★ 结束时必须清理（--clean），不能把测试数据留在用户库里。

用法：
    .venv/bin/python hub/scripts/chart_test_data.py seed
    .venv/bin/python hub/scripts/chart_test_data.py clean
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

FIN = "http://127.0.0.1:8920"
HEALTH = "http://127.0.0.1:8922"

TAG = "__chartfix_test__"


def req(method: str, url: str, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    r = urllib.request.Request(url, data=data, method=method,
                               headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=15) as resp:
        body = resp.read().decode()
    try:
        return json.loads(body)
    except Exception:
        return body


def seed():
    """造 6 个月的收支 + 6 个月净值快照（让 chIncome / chNetWorth 有数据）。"""
    created = {"income": [], "expense": [], "snapshots": []}
    months = ["2026-07", "2026-08", "2026-09", "2026-10", "2026-11", "2026-12"]
    for i, m in enumerate(months):
        r = req("POST", f"{FIN}/api/income", {
            "month": m, "category": "工资", "item": f"{TAG}_薪{i}",
            "amount": 20000 + i * 1500, "is_stable": True, "note": TAG,
        })
        created["income"].append(r.get("id"))
        r = req("POST", f"{FIN}/api/expense", {
            "month": m, "category": "餐饮", "item": f"{TAG}_吃{i}",
            "amount": 6000 + i * 300, "is_fixed": False, "note": TAG,
        })
        created["expense"].append(r.get("id"))
    for m in months:
        req("POST", f"{FIN}/api/snapshot", {"month": m})
        created["snapshots"].append(m)
    out = ROOT / "logs" / "chart_test_data.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(created, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"✅ 造了 {len(created['income'])} 收入 + {len(created['expense'])} 支出 "
          f"+ {len(created['snapshots'])} 快照 → {out}")


def clean():
    """按 TAG 删掉所有测试数据。"""
    out = ROOT / "logs" / "chart_test_data.json"
    ids = {"income": [], "expense": []}
    if out.exists():
        try:
            ids = json.loads(out.read_text(encoding="utf-8"))
        except Exception:
            pass
    n = 0
    for iid in ids.get("income", []):
        if iid is None:
            continue
        try:
            req("DELETE", f"{FIN}/api/income/{iid}")
            n += 1
        except Exception as e:
            print(f"  ⚠️ 删收入 {iid} 失败: {e}")
    for eid in ids.get("expense", []):
        if eid is None:
            continue
        try:
            req("DELETE", f"{FIN}/api/expense/{eid}")
            n += 1
        except Exception as e:
            print(f"  ⚠️ 删支出 {eid} 失败: {e}")
    # 兜底：按 note=TAG 再扫一遍（万一 ids 文件丢了）
    try:
        for m in ("2026-07", "2026-08", "2026-09", "2026-10", "2026-11", "2026-12"):
            for it in req("GET", f"{FIN}/api/income?month={m}").get("items", []):
                if TAG in str(it.get("note", "")):
                    req("DELETE", f"{FIN}/api/income/{it['id']}")
                    n += 1
            for it in req("GET", f"{FIN}/api/expense?month={m}").get("items", []):
                if TAG in str(it.get("note", "")):
                    req("DELETE", f"{FIN}/api/expense/{it['id']}")
                    n += 1
    except Exception as e:
        print(f"  ⚠️ 兜底清理失败: {e}")
    # 快照（finance_performance）—— 没有 note 标记，按造数时的月份删
    try:
        import sqlite3
        db = sqlite3.connect(str(ROOT / "data" / "hub.db"))
        months = ("2026-07", "2026-08", "2026-09", "2026-10", "2026-11", "2026-12")
        q = ",".join("?" * len(months))
        cur = db.execute(f"DELETE FROM finance_performance WHERE month IN ({q})", months)
        n += cur.rowcount
        db.commit()
        db.close()
    except Exception as e:
        print(f"  ⚠️ 删净值快照失败: {e}")
    if out.exists():
        out.unlink()
    print(f"✅ 清理了 {n} 条测试数据")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "seed"
    if cmd == "seed":
        seed()
    elif cmd == "clean":
        clean()
    else:
        raise SystemExit(f"未知命令: {cmd}")
