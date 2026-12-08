#!/usr/bin/env python3
"""痣位置聚合分析"""
import json, subprocess, glob, collections, os, sys
B = os.path.dirname(os.path.abspath(__file__))
CV = "/Users/jiahu/WorkBuddy/2026-10-26-08-36-38/ai-image/ComfyUI/.venv/bin/python"
files = sorted(glob.glob(f"{B}/photos_real/REAL_XUEBAO_*.jpg")) + sorted(glob.glob(f"{B}/photos_new/*.jpg"))
r = subprocess.run([CV, f"{B}/face_quant.py", "--json"] + files, capture_output=True, text=True)
try:
    rows = json.loads(r.stdout)
except Exception:
    print("JSON 解析失败:", r.stdout[:200], r.stderr[-300:]); sys.exit(1)
agg = collections.defaultdict(list)
for row in rows:
    for x, y, a in (row.get("moles") or []):
        if a < 3 or a > 250: continue
        if abs(x) > 0.32 or y < 0.15 or y > 0.88: continue
        agg[(round(x*10)/10, round(y*10)/10)].append((row["_file"], a))
print("=== 痣的聚集位置（相对脸框 x/y，左负右正、上0下1）===")
for (x, y), v in sorted(agg.items(), key=lambda kv: -len(kv[1])):
    print(f"  ({x:+.1f},{y:.1f})  命中 {len(v)} 张  面积 {[a for _, a in v]}")
    for f, a in v: print(f"       {f}  a={a}")
