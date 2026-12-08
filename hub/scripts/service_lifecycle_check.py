#!/usr/bin/env python3
"""工作台 · 服务启停/重启/修复 全链路自检。

覆盖 2026-11-30 用户反馈的三个真问题：
  1. 服务「加载不了」（起不来 / 端口对不上）
  2. 工作台重启后留下孤儿进程，端口占着却显示「已停止」
  3. 启停/重启/修复的动作不完整，失败也没有原因

用法：
    ~/AI-Hub/.venv/bin/python hub/scripts/service_lifecycle_check.py
"""
from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from hub.supervisor import pids_on_port, proc_cmdline  # noqa: E402

BASE = "http://127.0.0.1:8900"
FAILS: list[str] = []
PASSES = 0


def log(ok: bool, label: str, extra: str = "") -> bool:
    global PASSES
    if ok:
        PASSES += 1
    else:
        FAILS.append(label + (f" —— {extra}" if extra else ""))
    print(f"  {'✅' if ok else '❌'} {label}" + (f"  {extra}" if extra else ""))
    return ok


def api(path: str, method: str = "GET", body: dict | None = None,
        timeout: float = 90.0) -> dict:
    url = BASE + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        return {"_http_error": e.code, "_body": e.read().decode()[:300]}
    except Exception as e:            # noqa: BLE001
        return {"_error": str(e)}


def section(title: str) -> None:
    print(f"\n【{title}】")


def main() -> int:
    print("=" * 58)
    print("工作台 · 服务启停/重启/修复 自检")
    print("=" * 58)

    # ---------------------------------------------------------- 0 前置
    section("0 前置：工作台可达")
    st = api("/api/status")
    if not st.get("apps"):
        print(f"❌ 工作台没响应：{st}")
        return 1
    log(True, f"工作台在线，{len(st['apps'])} 个应用")

    apps = {a["id"]: a for a in st["apps"]}
    services = [a for a in st["apps"] if a.get("kind") == "service"]

    # ---------------------------------------------------------- 1 端口反查
    section("1 端口反查（pids_on_port）")
    for a in services:
        port = a.get("port")
        if not port:
            continue
        pids = pids_on_port(port)
        if a["state"] == "running":
            log(bool(pids), f"{a['name']} 端口 {port} 能查到占用进程",
                f"pids={pids[:3]}")
        else:
            log(not pids, f"{a['name']} 端口 {port} 确实没人占",
                f"pids={pids[:3]}")

    # ---------------------------------------------------------- 2 诊断
    section("2 诊断接口（为什么起不来）")
    for a in services:
        d = api(f"/api/apps/{a['id']}/diagnose")
        ok = "app" in d and "command" in d and "blockers" in d
        log(ok, f"{a['name']} 能出诊断",
            "" if ok else json.dumps(d, ensure_ascii=False)[:140])
        if not ok:
            continue
        # 诊断里给出的命令必须真的存在
        cmd = d.get("command") or []
        if cmd:
            entry = cmd[0]
            exists = Path(entry).exists() if entry.startswith("/") else True
            log(exists, f"{a['name']} 启动命令的入口存在",
                f"{entry}")
        # 占着端口的进程必须被列出来
        port = a.get("port")
        if port and a["state"] == "running":
            pids = pids_on_port(port)
            listed = {b["pid"] for b in d.get("blockers", [])}
            log(set(pids).issubset(listed),
                f"{a['name']} 诊断里列出了所有占用端口的进程",
                f"实际{pids} vs 列出{sorted(listed)}")

    # ---------------------------------------------------------- 3 停止
    section("3 停止（按端口识别，不认「是不是我启的」）")
    target = next((a for a in services if a["id"] == "handwriting"), None)
    if target is None:
        log(False, "找不到 仿手写稿")
    else:
        before = pids_on_port(target["port"])
        r = api(f"/api/apps/{target['id']}/stop", "POST", {})
        log(r.get("state") in ("stopped", "failed"),
            f"停止后状态 = {r.get('state')}",
            str(r.get("message"))[:80])
        time.sleep(1.0)
        after = pids_on_port(target["port"])
        log(not after, "端口上的进程真的没了",
            f"停前{before[:3]} → 停后{after[:3]}")
        log(not r.get("message") or "不是工作台启动" not in r.get("message", ""),
            "不再因为「不是工作台启动的」而拒绝停止",
            str(r.get("message"))[:80])

    # ---------------------------------------------------------- 4 启动
    section("4 启动")
    r = api(f"/api/apps/{target['id']}/start", "POST", {})
    log(r.get("state") == "running",
        f"启动后状态 = {r.get('state')}",
        str(r.get("message"))[:100])
    # 必须真的能打开
    url = f"http://127.0.0.1:{target['port']}/api/health"
    try:
        with urllib.request.urlopen(url, timeout=6) as resp:
            log(resp.status == 200, "健康接口可访问", f"HTTP {resp.status}")
    except Exception as e:            # noqa: BLE001
        log(False, "健康接口可访问", str(e)[:80])

    # ---------------------------------------------------------- 5 幂等
    section("5 幂等：已在运行时再点启动")
    r2 = api(f"/api/apps/{target['id']}/start", "POST", {})
    log(r2.get("state") == "running", "重复启动仍返回 running",
        str(r2.get("message"))[:80])

    # ---------------------------------------------------------- 6 重启
    section("6 重启")
    pid_before = pids_on_port(target["port"])
    r3 = api(f"/api/apps/{target['id']}/restart", "POST", {})
    log(r3.get("state") == "running",
        f"重启后状态 = {r3.get('state')}",
        str(r3.get("message"))[:100])
    time.sleep(1.0)
    pid_after = pids_on_port(target["port"])
    log(bool(pid_after) and pid_after != pid_before,
        "重启后换成了新进程",
        f"{pid_before[:2]} → {pid_after[:2]}")

    # ---------------------------------------------------------- 7 修复
    section("7 修复（自愈）")
    r4 = api(f"/api/apps/{target['id']}/repair", "POST", {})
    log(r4.get("state") == "running",
        f"修复后状态 = {r4.get('state')}",
        str(r4.get("message"))[:100])

    # 制造故障：端口被「别的程序」占着 → 修复应该能清掉
    section("8 修复：端口被别的程序占着")
    api(f"/api/apps/{target['id']}/stop", "POST", {})
    time.sleep(1.0)
    import subprocess
    # ★ 关键：占位进程必须**另起一个进程组**（start_new_session=True）。
    #   否则它和本脚本同组，脚本后面的 kill 会连带把脚本自己也带走
    #   （实测整个自检进程收到 SIGTERM 直接消失）。
    squatter = subprocess.Popen(
        ["python3", "-c",
         "import socket,time;s=socket.socket();"
         "s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);"
         f"s.bind(('127.0.0.1',{target['port']}));s.listen(5);time.sleep(120)"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True)
    time.sleep(1.2)
    occupied = pids_on_port(target["port"])
    log(bool(occupied), f"端口被占住了 (pid {occupied[:2]})")
    r5 = api(f"/api/apps/{target['id']}/repair", "POST", {})
    log(r5.get("state") == "running",
        f"修复把占位的进程清掉并拉起了服务 = {r5.get('state')}",
        str(r5.get("message"))[:120])
    try:
        squatter.kill()
    except Exception:
        pass
    time.sleep(0.8)

    # ---------------------------------------------------------- 9 一键全启
    section("9 一键全启（并发）")
    t0 = time.time()
    r6 = api("/api/apps/start-all", "POST", {})
    dt = time.time() - t0
    apps_out = r6.get("apps") or []
    log(len(apps_out) > 0, f"全启返回 {len(apps_out)} 个结果")
    running = [a for a in apps_out if a.get("state") == "running"]
    log(len(running) >= len(apps_out) - 1,
        f"{len(running)}/{len(apps_out)} 个在跑",
        f"耗时 {dt:.1f}s")
    log(dt < 60, f"并发启动没超时（{dt:.1f}s，串行会要几分钟）")

    # ---------------------------------------------------------- 10 全局终检
    section("10 终检：所有服务都在跑")
    st2 = api("/api/status")
    bad = [a for a in st2.get("apps", [])
           if a.get("kind") == "service" and a.get("state") != "running"]
    log(not bad, "所有服务都在 running",
        ", ".join(f"{a['name']}={a['state']}" for a in bad))

    # ---------------------------------------------------------- 汇总
    print("\n" + "=" * 58)
    if FAILS:
        print(f"❌ {len(FAILS)} 项失败（共 {PASSES + len(FAILS)} 项）")
        for f in FAILS:
            print(f"   - {f}")
        return 1
    print(f"✅ 全部通过（{PASSES} 项）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
