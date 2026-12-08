#!/usr/bin/env python3
"""★ 验证「一键全部完成」（批量打卡）的性能与正确性。

★ 为什么有这个脚本（★ 2026-12-07）：
    用户报「植物看台里面一键处理无法执行，有错误」。
    根因：``hub.db.execute()`` 每条语句开一个连接、各自 commit；
    ``check_in_task()`` 一条待办要走 5 次写
    → 「一键全部完成」317 条 = **1585 个独立事务**
    → 实测 305 条耗时 **369 秒**，并发时第 2293 条抛
       ``sqlite3.OperationalError: database is locked``
       （堆栈 store.py:512 → store.py:433 → hub/db.py:119）。

    修法：``store.check_in_batch()`` 共用一个连接 + 一个事务。

用法：
    .venv/bin/python hub/scripts/check_plant_batch.py          # 干跑，不写库
    .venv/bin/python hub/scripts/check_plant_batch.py --apply  # 真跑（会改数据）
"""
from __future__ import annotations

import sys
import threading
import time
import traceback
from datetime import date

sys.path.insert(0, "/Users/jiahu/AI-Hub")

from hub.modules.plant import store  # noqa: E402

APPLY = "--apply" in sys.argv

# ---------------------------------------------------------------- 取待办
pend = [int(t["id"]) for t in store.list_tasks() if t.get("status") == "待办"]
print(f"待办 {len(pend)} 条  （apply={APPLY}）")

if not pend:
    print("没有待办，退出")
    raise SystemExit(0)

# ---------------------------------------------------------------- 并发读
stop = False
read_errs: list[str] = []


def reader() -> None:
    """模拟前端每几秒轮询 /api/tasks（并发读会撞写事务的锁）。"""
    while not stop:
        try:
            store.list_tasks()
            store.list_specimens()
        except Exception as e:      # noqa: BLE001
            read_errs.append(f"{type(e).__name__}: {e}")
        time.sleep(0.0005)


threads = [threading.Thread(target=reader) for _ in range(4)]
for t in threads:
    t.start()
time.sleep(0.05)

# ---------------------------------------------------------------- 跑批量
t0 = time.time()
if APPLY:
    r = store.check_in_batch(pend)
    dt = time.time() - t0
    print(f"check_in_batch: 完成 {r['count']} 条 / 跳过 {len(r['skipped'])} 条"
          f" / 失败 {len(r['failed'])} 条，耗时 {dt:.2f}s")
    for f in r["failed"][:5]:
        print("  失败:", f)
else:
    # 干跑：只跑逻辑不写库 → 用一个会被回滚的事务
    from hub import db
    conn = db.get_conn()
    tx = store._Tx()
    tx.conn = conn
    n = 0
    for tid in pend:
        try:
            res = store.check_in_task(tid, tx=tx)
            if res.get("ok"):
                n += 1
        except Exception:      # noqa: BLE001
            traceback.print_exc()
            break
    conn.rollback()
    conn.close()
    dt = time.time() - t0
    print(f"干跑（不提交）: {n} 条，耗时 {dt:.2f}s")

stop = True
for t in threads:
    t.join()

print(f"并发读错误 {len(read_errs)} 条 {read_errs[:2]}")

# ---------------------------------------------------------------- 对照
print()
print("=== 对照：旧路径（逐条 check_in_task，每条 5 个事务）===")
if APPLY:
    # 全部已完成了 —— 用 undo 还原几条做对照
    probe = pend[:3]
    for tid in probe:
        try:
            store.undo_check_in(tid)
        except Exception:      # noqa: BLE001
            pass
    t0 = time.time()
    for tid in probe:
        store.check_in_task(tid)
    dt = time.time() - t0
    print(f"旧路径 {len(probe)} 条耗时 {dt:.2f}s "
          f"（单条 {dt / max(1, len(probe)):.2f}s）")
    print(f"→ 推算 317 条 = {dt / max(1, len(probe)) * 317:.0f}s")
    for tid in probe:
        try:
            store.undo_check_in(tid)
        except Exception:      # noqa: BLE001
            pass
else:
    print("（干跑模式跳过）")
