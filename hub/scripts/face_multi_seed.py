#!/usr/bin/env python3
"""★ 多 seed 复测：判断某个参数组合是**真提升**还是**seed 运气**。

用法:
  .venv/bin/python hub/scripts/face_multi_seed.py <标签> '<json 参数>' '<seed1,seed2,seed3>'

每个 seed 出一张图 + 三项指标，最后给均值和标准差。
★ 单 seed 的 SFace 方差很大（实测同一配置换 seed 能从 0.29 掉到 0.05），
  所以**只有均值**才说明问题。
"""
from __future__ import annotations

import json
import os
import shutil
import statistics
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path("/Users/jiahu/AI-Hub")
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "hub" / "scripts"))

import face_consistency as fc  # noqa: E402

REF = ROOT / "data/outputs/imagegen/characters/xuebao/REAL_XUEBAO_19_简约_20261023.jpg"
API = "http://127.0.0.1:8916/api/generate"


def gen(body: dict) -> dict:
    req = urllib.request.Request(
        API, data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=1800) as r:
        return json.loads(r.read().decode("utf-8"))


def main() -> int:
    tag = sys.argv[1]
    opts = json.loads(sys.argv[2])
    seeds = [int(s) for s in (sys.argv[3] if len(sys.argv) > 3
                              else "20261205,987654,424242").split(",")]
    out_dir = Path(f"/tmp/iter_out/{tag}")
    out_dir.mkdir(parents=True, exist_ok=True)

    results = []
    for sd in seeds:
        body = {
            "mode": "character", "character_id": "xuebao",
            "scene": opts.get("scene", "studio"),
            "use_ref": opts.get("use_ref", True),
            "use_uso": opts.get("use_uso", False),
            "steps": opts.get("steps", 25), "cfg": opts.get("cfg", 1.0),
            "seed": sd, "width": opts.get("width", 832),
            "height": opts.get("height", 1216),
        }
        for k in ("extra", "ip_scale", "prompt_override", "negative_override",
                  "ref_ids", "expression", "outfit", "uso_strength",
                  "uso_ref_id", "lora_strength", "ip_face_crop",
                  # ★★ 2026-12-07：支持**指定角色 LoRA 文件**（A/B 新旧 LoRA）
                  "lora_file", "character_id", "tier"):
            if k in opts and opts[k] is not None:
                body[k] = opts[k]
        t0 = time.time()
        try:
            r = gen(body)
        except Exception as e:      # noqa: BLE001
            print(f"  seed {sd} 失败: {e}")
            continue
        src = Path(str(r.get("file_path") or ""))
        if not src.exists():
            print(f"  seed {sd} 没产出")
            continue
        dest = out_dir / f"{tag}_s{sd}.png"
        shutil.copy2(src, dest)
        m = fc.compare(REF, dest)
        results.append(m)
        print(f"  seed {sd}: 像素 {m['similarity_score']:>5} | "
              f"SFace {m['perceptual_similarity']:>7} | "
              f"形态Δ {m['morph_avg_pct']:>5}% | conf {m['cand_face_conf']}")

    if not results:
        print("没有成功的结果")
        return 1
    sf = [r["perceptual_similarity"] for r in results if r["perceptual_similarity"] is not None]
    px = [r["similarity_score"] for r in results]
    mg = [r["morph_avg_pct"] for r in results if r["morph_avg_pct"] is not None]
    summary = {
        "tag": tag, "opts": opts, "n": len(results),
        "sface_mean": round(statistics.mean(sf), 4) if sf else None,
        "sface_stdev": round(statistics.stdev(sf), 4) if len(sf) > 1 else None,
        "sface_min": round(min(sf), 4) if sf else None,
        "sface_max": round(max(sf), 4) if sf else None,
        "pixel_mean": round(statistics.mean(px), 2),
        "morph_mean": round(statistics.mean(mg), 2) if mg else None,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    (out_dir / "multiseed.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
