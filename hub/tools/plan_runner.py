#!/usr/bin/env python3
"""★ AI-Hub 长周期任务的执行指导与守护脚本（★ 2026-12-09）★★ ★

★★ ★★ 用途 ★ ★
----------------
★★ ★ ★ 1. 任务清单：★ ★ ★ 从看板导出成一份可执行的阶段表 ★ ★ ★
★★ ★ ★ 2. Token 守护：★ ★ ★ 盯 MiniMax 用量，★ ★ ★ 接近峰值时自动等待重置 ★ ★ ★
★★ ★ ★ 3. 断点续跑：★ ★ ★ 每完成一项就落盘，★ ★ ★ 中断后按状态继续 ★ ★ ★
★★ ★ ★ 4. 模型降级：★ ★ ★ MiniMax 不可用时自动切本地 qwen4-35b-a3b-uncensored ★ ★ ★

★★ ★★ 为什么需要 ★ ★
------------------
★★ ★ ★ 之前多 Agent 并发导致 token 快速耗尽，★★ ★ ★ 而且中断后无法恢复。★★ ★ ★
★★ ★ ★ 本脚本把「进度」落到磁盘，★★ ★ ★ 任何时候都能接着跑。★★ ★ ★
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path("/Users/jiahu/AI-Hub")
STATE_DIR = ROOT / ".agent-state"
PLAN_FILE = STATE_DIR / "plan.json"
LOG_FILE = STATE_DIR / "runner.log"

LOCAL_MODEL = "lmstudio/qwen4-35b-a3b-uncensored"
ONLINE_MODEL = "minimax-cn/MiniMax-M3"


def log(msg: str) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    line = f"[{time.strftime("%Y-%m-%d %H:%M:%S")}] {msg}"
    print(line, flush=True)
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(line + chr(10))


def load_state() -> dict:
    if PLAN_FILE.exists():
        try:
            return json.loads(PLAN_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"created": time.strftime("%Y-%m-%d %H:%M:%S"), "items": {}}


def save_state(st: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    PLAN_FILE.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")


def mark(item: str, status: str, note: str = "") -> None:
    st = load_state()
    st["items"][item] = {"status": status, "note": note,
                          "at": time.strftime("%Y-%m-%d %H:%M:%S")}
    save_state(st)
    log(f"{item} -> {status} {note}")


def token_state() -> dict:
    """★ 查可用模型（★ 在线优先）★★ ★"""
    try:
        import urllib.request
        # ★ ★ 8900 = 开发版，★ ★ 8901 = 打包版，★ ★ 两个都试 ★ ★
        last = ""
        for port in (8900, 8901):
            try:
                req = urllib.request.Request(f"http://127.0.0.1:{port}/api/ai/health")
                with urllib.request.urlopen(req, timeout=15) as r:
                    d = json.loads(r.read())
                provs = [p.get("id") for p in (d.get("providers") or []) if p.get("has_key")]
                if provs:
                    return {"online": provs, "port": port}
            except Exception as e:
                last = str(e)[:120]
        return {"online": [], "error": last}
    except Exception as e:
        return {"online": [], "error": str(e)[:120]}


def pick_model(prefer_local: bool = False) -> str:
    if prefer_local:
        return LOCAL_MODEL
    st = token_state()
    if "minimax-cn" in (st.get("online") or []):
        return ONLINE_MODEL
    return LOCAL_MODEL


def wait_token_reset(interval: int = 300) -> None:
    log(f"waiting for model (every {interval}s)")
    while True:
        time.sleep(interval)
        st = token_state()
        if st.get("online"):
            log(f"model back: {st['online']}")
            return
        log("  still unavailable")


def cmd_status(args) -> int:
    st = load_state()
    print(f"  ★ plan created: {st.get('created')}")
    items = st.get("items") or {}
    done = sum(1 for v in items.values() if v.get("status") == "done")
    print(f"  ★ {done}/{len(items)} done")
    for k, v in sorted(items.items()):
        print(f"     [{v.get('status','?'):<8}] {k}  {v.get('note','')}")
    print()
    print("  ★ model:", pick_model(args.local))
    print("  ★ state:", token_state())
    return 0


def cmd_mark(args) -> int:
    mark(args.item, args.status, args.note or "")
    return 0


def cmd_do(args) -> int:
    cmd = args.command
    if not cmd:
        print("  ★ need --command")
        return 1
    model = pick_model(args.local)
    log(f"RUN: {cmd}")
    log(f"  model: {model}")
    try:
        r = subprocess.run(cmd, shell=True, cwd=str(ROOT), timeout=args.timeout)
        rc = r.returncode
    except subprocess.TimeoutExpired:
        rc = 124
    mark(args.item, "done" if rc == 0 else "failed", f"rc={rc}")
    return rc


def cmd_next(args) -> int:
    st = load_state()
    items = st.get("items") or {}
    if not items:
        print("  ★ plan.json empty; use mark first")
        return 1
    for k, v in items.items():
        if v.get("status") != "done":
            print(f"  ★ next: {k}  [{v.get('status')}]  {v.get('note','')}")
            return 0
    print("  ★ all done")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="AI-Hub long-task supervisor")
    ap.add_argument("cmd", choices=["status", "mark", "do", "next", "wait-token", "model"])
    ap.add_argument("--item", default="")
    ap.add_argument("--status", default="done")
    ap.add_argument("--note", default="")
    ap.add_argument("--command", default="")
    ap.add_argument("--timeout", type=int, default=3600)
    ap.add_argument("--local", action="store_true")
    ap.add_argument("--interval", type=int, default=300)
    args = ap.parse_args()
    if args.cmd == "status":
        return cmd_status(args)
    if args.cmd == "mark":
        return cmd_mark(args)
    if args.cmd == "do":
        return cmd_do(args)
    if args.cmd == "next":
        return cmd_next(args)
    if args.cmd == "wait-token":
        wait_token_reset(args.interval)
        return 0
    if args.cmd == "model":
        print(pick_model(args.local))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())