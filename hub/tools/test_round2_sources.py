#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ 逐个实测第二轮新源（★ 每个源单独进程 + 硬超时）。

★ 为什么单独跑：★ 某个源卡住时（★ 网络慢 / 被限流），
  ★ **不能**让整批测试挂掉 ⇒ ★ 一个源一个子进程，★ 超了就 kill。
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PY = str(ROOT / ".venv" / "bin" / "python")

CASES = [
    ("github-ebooks", {"query": "epub books"}),
    ("github-repos", {"query": "wallpaper 4k"}),
    ("gutenberg-direct", {"query": "python", "fmt": "txt"}),
    ("shuge", {"query": "红楼梦"}),
    ("chaoxing", {"query": "红楼梦"}),
    ("nlc", {"query": "红楼梦"}),
    ("cn-stock", {"query": "风景", "category_id": "wallpaper"}),
    ("bing-wallpaper", {"query": "风景", "size_id": "desktop"}),
    ("picsum-list", {"query": "", "size_id": "fhd", "aspect": "landscape"}),
    ("safebooru", {"query": "cyberpunk"}),
    ("wallpaperaccess", {"query": "cyberpunk", "size_id": "fhd"}),
    ("homebrew", {"query": "vlc"}),
    ("conda-forge", {"query": "numpy"}),
    ("unpkg", {"query": "react@18"}),
    ("aliyun-mirror", {"query": "ubuntu"}),
    ("openalex", {"query": "machine learning"}),
    ("pubmed", {"query": "crispr"}),
    ("gh-accelerate", {"query": "torvalds/linux"}),
]

CHILD = r'''
import json, sys
sys.path.insert(0, %r)
from hub.modules.ebookwall import round2_sources as R2
sid = sys.argv[1]
kw = json.loads(sys.argv[2])
fn = R2.ROUND2_SEARCH_FUNCS[sid]
items, err = fn(**kw, limit=6)
print(json.dumps({
    "n": len(items),
    "err": err,
    "items": [{"t": it.get("title"), "u": it.get("url"),
               "d": it.get("download_url"), "s": it.get("source")}
              for it in items[:3]],
}, ensure_ascii=False))
''' % str(ROOT)


def main() -> int:
    results = []
    for sid, kw in CASES:
        cmd = [PY, "-c", CHILD, sid, json.dumps(kw)]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=70,
                               cwd=str(ROOT))
            out = (p.stdout or "").strip().splitlines()
            last = out[-1] if out else ""
            d = json.loads(last) if last.startswith("{") else {
                "n": 0, "err": (p.stderr or "no output")[-200:], "items": []}
        except subprocess.TimeoutExpired:
            d = {"n": 0, "err": "★ 超时 70s", "items": []}
        except Exception as e:      # noqa: BLE001
            d = {"n": 0, "err": f"{type(e).__name__}: {e}", "items": []}
        results.append({"source": sid, "kw": kw, **d})
        mark = "OK " if d.get("n") else "FAIL"
        print(f"{mark} {sid:<18} n={d.get('n', 0):<3} "
              f"{str(d.get('err'))[:70]}")
        for it in (d.get("items") or [])[:2]:
            print(f"      · {str(it.get('t'))[:60]}")
            print(f"        dl={str(it.get('d'))[:88]}")
        sys.stdout.flush()
    out = ROOT / "data" / "ebookwall" / "round2_source_test.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"\n★ 已写入 {out}")
    ok = sum(1 for r in results if r.get("n"))
    print(f"★ 可用 {ok} / {len(results)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
