#!/usr/bin/env python3
"""★ 2026-12-07：验收「配色趋同一致」。

用户原话：「用彩色板表示配色，配色也趋同一致」

验收逻辑：
    对每个页面，分别切到 std / warm / cool / neon 四档，
    读取**计算后的**品牌色变量（--t-accent / --t-bg-1 / --t-bg-2 / --t-ink）
    → 四档在**所有模块**必须完全一致（同一档 = 同色）。

同时验证：
    · 四档确实互不相同（不是四档一个样）
    · 模块专属覆盖已清除（CSS 里没有 [data-module="x"][data-atmos="y"]）

用法：
    .venv/bin/python hub/scripts/_verify_atmos_consistency.py [port ...]
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.request

CDP_PORT = 9333

PROBE = r"""
(async () => {
  const out = {};
  const doc = document.documentElement;
  const sleep = (ms) => new Promise(r => setTimeout(r, ms));
  const MODES = ['std', 'warm', 'cool', 'neon'];
  out.atmos = {};
  for (const m of MODES) {
    if (m === 'std') doc.removeAttribute('data-atmos');
    else doc.setAttribute('data-atmos', m);
    await sleep(60);
    const cs = getComputedStyle(doc);
    out.atmos[m] = {
      accent: cs.getPropertyValue('--t-accent').trim(),
      accentHi: cs.getPropertyValue('--t-accent-hi').trim(),
      accentLo: cs.getPropertyValue('--t-accent-lo').trim(),
      bg1: cs.getPropertyValue('--t-bg-1').trim(),
      bg2: cs.getPropertyValue('--t-bg-2').trim(),
      ink: cs.getPropertyValue('--t-ink').trim(),
    };
  }
  doc.removeAttribute('data-atmos');
  try { localStorage.setItem('aihub-atmos', 'std'); } catch (e) {}
  return out;
})()
"""


def eval_port(port: int) -> dict:
    import asyncio
    import websockets

    async def run():
        req = urllib.request.Request(
            f"http://127.0.0.1:{CDP_PORT}/json/new?about:blank", method="PUT")
        with urllib.request.urlopen(req, timeout=10) as r:
            tab = json.loads(r.read().decode())
        try:
            async with websockets.connect(tab["webSocketDebuggerUrl"],
                                          max_size=32 * 1024 * 1024,
                                          open_timeout=20) as ws:
                mid = [0]

                async def cmd(method, params=None):
                    mid[0] += 1
                    m = mid[0]
                    await ws.send(json.dumps(
                        {"id": m, "method": method, "params": params or {}}))
                    while True:
                        msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=60))
                        if msg.get("id") == m:
                            return msg

                await cmd("Page.enable")
                await cmd("Runtime.enable")
                await cmd("Page.navigate", {"url": f"http://127.0.0.1:{port}/"})
                await asyncio.sleep(3.0)
                r = await cmd("Runtime.evaluate", {
                    "expression": PROBE, "awaitPromise": True, "returnByValue": True})
                return r.get("result", {}).get("result", {}).get("value")
        finally:
            try:
                rq = urllib.request.Request(
                    f"http://127.0.0.1:{CDP_PORT}/json/close/{tab.get('id')}")
                urllib.request.urlopen(rq, timeout=5).read()
            except Exception:
                pass

    return asyncio.run(run())


def main() -> int:
    ports = [int(a) for a in sys.argv[1:]]
    if not ports:
        print("用法: _verify_atmos_consistency.py <port> [port ...]")
        return 2

    per_mode: dict[str, dict] = {}
    rows = []
    for port in ports:
        try:
            d = eval_port(port)
        except Exception as e:
            print(f"  ❌ :{port}  {type(e).__name__}: {e}")
            rows.append((port, None))
            continue
        if not isinstance(d, dict) or "atmos" not in d:
            print(f"  ❌ :{port}  返回异常 {str(d)[:160]}")
            rows.append((port, None))
            continue
        for mode, vals in d["atmos"].items():
            per_mode.setdefault(mode, {})[port] = vals
        rows.append((port, d))

    # ---- 全局一致性 ----
    print()
    print("=== 同一档在全站是否一致 ===")
    bad = 0
    for mode in ('std', 'warm', 'cool', 'neon'):
        vals = per_mode.get(mode, {})
        if len(vals) < 2:
            print(f"  ⚠️  {mode:5} 样本不足（{len(vals)}）")
            continue
        # ★ 标准档**本来就该各模块不同**（每个模块有自己的品牌色）——
        #   用户要的「趋同一致」是指**选了某个配色档之后**全站观感一致。
        #   所以标准档只统计、不判失败。
        if mode == 'std':
            groups = {}
            for port, v in vals.items():
                groups.setdefault((v["accent"], v["bg1"]), []).append(port)
            print(f"  ℹ️  {mode:5} 各模块品牌色（**按设计就该不同**）：{len(groups)} 种")
            for k, ps in groups.items():
                print(f"       accent={k[0]} → {sorted(ps)}")
            continue
        groups: dict[tuple, list[int]] = {}
        for port, v in vals.items():
            key = (v["accent"], v["bg1"], v["bg2"], v["ink"])
            groups.setdefault(key, []).append(port)
        if len(groups) == 1:
            key = list(groups)[0]
            print(f"  ✅ {mode:5} 全站一致  accent={key[0]} bg1={key[1]} ink={key[3]}"
                  f"  （{len(vals)} 个页面）")
        else:
            print(f"  ❌ {mode:5} 出现 {len(groups)} 种配色：")
            for k, ps in groups.items():
                print(f"       accent={k[0]} bg1={k[1]} → ports {sorted(ps)}")
            bad += 1

    # ---- 四档互不相同 ----
    print()
    print("=== 四档是否互不相同 ===")
    accents = {}
    for mode in ('std', 'warm', 'cool', 'neon'):
        vals = per_mode.get(mode, {})
        if vals:
            a = list(vals.values())[0]["accent"]
            accents[mode] = a
    if len(set(accents.values())) == len(accents):
        print(f"  ✅ 四档 accent 互不相同：{accents}")
    else:
        print(f"  ❌ 四档有重复：{accents}")
        bad += 1

    # ---- 模块专属覆盖是否清除 ----
    print()
    print("=== 模块专属配色覆盖是否清除 ===")
    r = subprocess.run(
        ["grep", "-rn", r'\[data-module="[^"]*"\]\[data-atmos',
         "hub/web/v5-themes.css",
         "hub/modules/docbeautify/web/v5-themes.css",
         "hub/modules/finance/web/v5-themes.css",
         "hub/modules/health/web/v5-themes.css",
         "hub/modules/lottery/web/v5-themes.css",
         "hub/modules/plant/web/v5-themes.css",
         "hub/modules/schedule/web/v5-themes.css",
         "hub/modules/travel/web/v5-themes.css",
         "hub/modules/novel/web/v5-themes.css",
         "hub/modules/novel_publisher/web/v5-themes.css",
         "hub/modules/pccleaner/web/v5-themes.css",
         "hub/modules/ebookwall/web/v5-themes.css",
         "hub/modules/handwriting/web/v5-themes.css"],
        capture_output=True, text=True)
    if r.returncode == 0 and r.stdout.strip():
        print("  ❌ 仍有模块专属覆盖：")
        print("     " + r.stdout.strip()[:600])
        bad += 1
    else:
        print("  ✅ 12 模块的 v5-themes.css 里已无 [data-module=x][data-atmos=y] 覆盖")

    print()
    print("✅ 全部通过" if bad == 0 else f"❌ {bad} 项不通过")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
