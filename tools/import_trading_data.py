#!/usr/bin/env python3
"""
炒股策略模块 · 老库数据导入工具

把 AI-Trader 的老库（``~/Library/Application Support/老虎炒股/ai_trader.db``）
里的 10 张表**完整导入**工作台统一库 ``~/AI-Hub/data/hub.db`` 的
``trading_*`` 表。

用法::

    ~/AI-Hub/.venv/bin/python ~/AI-Hub/tools/import_trading_data.py            # 先干跑看看
    ~/AI-Hub/.venv/bin/python ~/AI-Hub/tools/import_trading_data.py --apply    # 真导入

设计要点：
  - **干跑优先**：默认只报告，不写库。确认无误再加 ``--apply``。
  - **幂等**：目标表先按 id 清空再插入，重复跑不会产生重复行。
  - **老库只读**：用 ``file:...?mode=ro`` 挂载，物理上写不了老库。
  - **表名映射**：逻辑名 → ``trading_`` 前缀的新表。
  - **列名对齐**：只搬两边都有的列（老库缺列 → 用默认值）。
  - **校验**：导入后逐表对比条数，并抽查几行内容是否一致。
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any

# --- 让脚本能 import hub ---
HUB_ROOT = Path(__file__).resolve().parent.parent
if str(HUB_ROOT) not in sys.path:
    sys.path.insert(0, str(HUB_ROOT))

from hub import db as hub_db          # noqa: E402
from hub import paths as hub_paths    # noqa: E402

# 老库位置（迁移后仍保留在原处，桌面版还在用）
OLD_DB = Path.home() / "Library" / "Application Support" / "老虎炒股" / "ai_trader.db"

# 逻辑表名 → 新表名
TABLES: list[str] = [
    "users",
    "trade_positions",
    "trade_orders",
    "watchlists",
    "llm_decisions",
    "llm_providers",
    "stock_quotes",
    "app_settings",
    "conditional_orders",
    "intelligence_events",
]

PREFIX = "trading_"


def new_table(logical: str) -> str:
    return f"{PREFIX}{logical}"


def open_old() -> sqlite3.Connection | None:
    if not OLD_DB.exists():
        return None
    conn = sqlite3.connect(f"file:{OLD_DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def table_exists(conn: sqlite3.Connection, name: str) -> bool:
    r = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return r is not None


def columns_of(conn: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in conn.execute(f'PRAGMA table_info("{table}")').fetchall()]


def fetch_all(conn: sqlite3.Connection, table: str) -> list[sqlite3.Row]:
    return conn.execute(f'SELECT * FROM "{table}"').fetchall()


def plan_import(old: sqlite3.Connection, new: sqlite3.Connection) -> list[dict[str, Any]]:
    """算出每张表要搬什么。"""
    plan: list[dict[str, Any]] = []
    for logical in TABLES:
        src = logical
        dst = new_table(logical)
        src_rows = fetch_all(old, src) if table_exists(old, src) else []
        src_cols = columns_of(old, src) if table_exists(old, src) else []
        dst_cols = columns_of(new, dst) if table_exists(new, dst) else []
        common = [c for c in src_cols if c in dst_cols]
        missing = [c for c in src_cols if c not in dst_cols]
        plan.append({
            "logical": logical,
            "src": src,
            "dst": dst,
            "src_rows": len(src_rows),
            "dst_rows": len(fetch_all(new, dst)) if dst_cols else 0,
            "common_cols": common,
            "missing_cols": missing,
            "dst_cols": dst_cols,
        })
    return plan


def do_import(old: sqlite3.Connection, plan: list[dict[str, Any]]) -> dict[str, Any]:
    """执行导入（清空目标表 → 逐行插入）。"""
    result: dict[str, Any] = {"tables": [], "errors": []}
    conn = hub_db.get_conn()
    try:
        conn.execute("PRAGMA foreign_keys=OFF")
        for item in plan:
            logical = item["logical"]
            dst = item["dst"]
            if not item["dst_cols"]:
                result["errors"].append(f"{logical}: 目标表不存在（先跑 migrate）")
                continue
            if not item["src_rows"]:
                # 源表空 → 只清空目标（保持一致）
                conn.execute(f'DELETE FROM "{dst}"')
                result["tables"].append({
                    "logical": logical, "dst": dst,
                    "src_rows": 0, "imported": 0, "cleared": True,
                })
                continue

            src_rows = fetch_all(old, logical)
            cols = item["common_cols"]
            if not cols:
                result["errors"].append(f"{logical}: 没有可对齐的列")
                continue

            conn.execute(f'DELETE FROM "{dst}"')
            ph = ", ".join("?" for _ in cols)
            col_sql = ", ".join(f'"{c}"' for c in cols)
            rows = [tuple(r[c] for c in cols) for r in src_rows]
            conn.executemany(
                f'INSERT INTO "{dst}" ({col_sql}) VALUES ({ph})', rows)
            result["tables"].append({
                "logical": logical, "dst": dst,
                "src_rows": len(src_rows), "imported": len(rows),
                "cleared": False,
                "missing_cols": item["missing_cols"],
            })
        conn.commit()
        conn.execute("PRAGMA foreign_keys=ON")
    except Exception as e:
        conn.rollback()
        result["errors"].append(f"导入失败（已回滚）：{e}")
    finally:
        conn.close()
    return result


def verify(plan: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """逐表对比条数。"""
    out = []
    for item in plan:
        dst = item["dst"]
        if not item["dst_cols"]:
            out.append({**item, "after": -1, "match": False})
            continue
        rows = hub_db.query(f'SELECT COUNT(*) AS n FROM "{dst}"')
        after = rows[0]["n"] if rows else -1
        out.append({
            "logical": item["logical"],
            "src": item["src"],
            "dst": dst,
            "before": item["dst_rows"],
            "src_rows": item["src_rows"],
            "after": after,
            "match": after == item["src_rows"],
            "missing_cols": item["missing_cols"],
        })
    return out


def spot_check(plan: list[dict[str, Any]], limit: int = 3) -> list[dict[str, Any]]:
    """抽查几行内容是否一致（逐列比对）。"""
    old = open_old()
    if old is None:
        return []
    out = []
    new = hub_db.get_conn()
    try:
        for item in plan:
            logical = item["logical"]
            dst = item["dst"]
            if not item["src_rows"] or not item["dst_cols"]:
                continue
            cols = item["common_cols"]
            src_rows = fetch_all(old, logical)[:limit]
            for r in src_rows:
                pk = r["id"] if "id" in cols else None
                if pk is None:
                    continue
                q = new.execute(
                    f'SELECT * FROM "{dst}" WHERE id = ?', (pk,)).fetchone()
                if q is None:
                    out.append({"table": dst, "id": pk, "ok": False,
                                "note": "目标表里找不到这行"})
                    continue
                diffs = []
                for c in cols:
                    a = r[c]
                    b = q[c]
                    if a is None and b is None:
                        continue
                    if str(a) != str(b):
                        diffs.append({"col": c, "old": a, "new": b})
                out.append({
                    "table": dst, "id": pk,
                    "ok": not diffs,
                    "checked_cols": len(cols),
                    "diffs": diffs[:5],
                })
    finally:
        new.close()
        old.close()
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="炒股策略 · 老库数据导入工作台")
    ap.add_argument("--apply", action="store_true",
                    help="真正写入（默认干跑：只报告不写）")
    args = ap.parse_args()

    print("=" * 62)
    print("炒股策略 · 老库数据导入工作台")
    print("=" * 62)
    print(f"老库：{OLD_DB}")
    print(f"新库：{hub_paths.DB_FILE}")
    print()

    if not OLD_DB.exists():
        print(f"❌ 找不到老库：{OLD_DB}")
        return 2

    # 先确保表结构在
    applied = hub_db.migrate(verbose=False)
    if applied:
        print(f"[迁移] 已应用：{', '.join(applied)}")

    old = open_old()
    if old is None:
        print(f"❌ 打不开老库：{OLD_DB}")
        return 2

    new = hub_db.get_conn()
    try:
        plan = plan_import(old, new)
    finally:
        new.close()

    print("— 导入计划 —")
    print(f"{'逻辑表':<24}{'源表':<24}{'目标表':<28}{'源条数':>8}{'现目标':>8}")
    for it in plan:
        print(f"{it['logical']:<24}{it['src']:<24}{it['dst']:<28}"
              f"{it['src_rows']:>8}{it['dst_rows']:>8}"
              + (f"  ⚠ 缺列 {it['missing_cols']}" if it["missing_cols"] else ""))

    if not args.apply:
        print()
        print("（干跑模式，未写库。确认无误后加 --apply 执行）")
        old.close()
        return 0

    print()
    print("— 执行导入 —")
    res = do_import(old, plan)
    old.close()

    for t in res["tables"]:
        print(f"  ✅ {t['logical']:<24} 源 {t['src_rows']:>7} → 导入 {t['imported']:>7}"
              + (f"  ⚠ 缺列 {t['missing_cols']}" if t.get("missing_cols") else ""))
    for e in res["errors"]:
        print(f"  ❌ {e}")
    if res["errors"]:
        print()
        print("⚠️  有错误，导入结果可能不完整")
        return 1

    print()
    print("— 校验（条数） —")
    ok = True
    for v in verify(plan):
        flag = "✅" if v["match"] else "❌"
        if not v["match"]:
            ok = False
        print(f"  {flag} {v['logical']:<24} 源 {v['src_rows']:>7} → 新 {v['after']:>7}")

    print()
    print("— 校验（抽查内容） —")
    sc = spot_check(plan)
    bad = [s for s in sc if not s["ok"]]
    for s in sc:
        flag = "✅" if s["ok"] else "❌"
        extra = "" if s["ok"] else f"  {s.get('diffs') or s.get('note')}"
        print(f"  {flag} {s['table']:<28} id={s['id']:<6} 比对 {s['checked_cols']} 列{extra}")
    if not sc:
        print("  （无数据可抽查）")

    print()
    print("=" * 62)
    if ok and not bad:
        print("✅ 导入完成，条数与内容全部一致")
        print("=" * 62)
        return 0
    print("⚠️  导入完成但存在不一致，请检查上面的 ❌ 项")
    print("=" * 62)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
