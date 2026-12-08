#!/usr/bin/env python3
"""★ 人物一致性迭代器：出图 + 重叠比对，一条命令跑完一轮。

用法:
  .venv/bin/python hub/scripts/iter_face.py <标签> '<json 参数>'

参数 json 支持:
  scene, use_uso, steps, cfg, seed, width, height, ip_scale, extra,
  prompt_override (直接覆盖整条正向提示词), negative_override (覆盖负向),
  ref_ids (指定参考图 id 列表)

产出:
  /tmp/iter_out/<标签>/<标签>.png     —— 生成图
  /tmp/iter_out/<标签>/cmp_*.png      —— 三联比对图
  stdout                                —— JSON 指标 + 一行摘要
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path("/Users/jiahu/AI-Hub")
sys.path.insert(0, str(ROOT))

REF = ROOT / "data/outputs/imagegen/characters/xuebao/REAL_XUEBAO_19_简约_20261023.jpg"
API = "http://127.0.0.1:8916/api/generate"
SEED = 20261205  # ★ 固定 seed —— 公平比参数


def _post(url: str, payload: dict, timeout: float = 1800.0) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def main() -> int:
    tag = sys.argv[1] if len(sys.argv) > 1 else "iter"
    opts = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    out_dir = Path(f"/tmp/iter_out/{tag}")
    out_dir.mkdir(parents=True, exist_ok=True)

    body: dict = {
        "mode": "character",
        "character_id": "xuebao",
        "scene": opts.get("scene", "studio"),
        "use_ref": True,
        "use_uso": opts.get("use_uso", False),
        "steps": opts.get("steps", 25),
        "cfg": opts.get("cfg", 1.0),
        "seed": opts.get("seed", SEED),
        "width": opts.get("width", 1024),
        "height": opts.get("height", 1024),
    }
    # ★ 先套默认值，再用 opts 覆盖（opts 里的 use_ref:false 必须能生效）
    for k in ("extra", "ip_scale", "prompt_override", "negative_override",
              "ref_ids", "expression", "outfit", "guidance", "uso_strength",
              "uso_ref_id", "lora_strength", "layered_prompt", "ip_face_crop",
              "use_ref", "use_uso"):
        if k in opts and opts[k] is not None:
            body[k] = opts[k]

    t0 = time.time()
    try:
        r = _post(API, body)
    except Exception as e:      # noqa: BLE001
        print(json.dumps({"tag": tag, "ok": False, "error": str(e)[:400]},
                         ensure_ascii=False))
        return 1
    wall = time.time() - t0

    src = Path(str(r.get("file_path") or ""))
    if not src.exists():
        print(json.dumps({"tag": tag, "ok": False, "error": "没有产出文件",
                          "resp": {k: v for k, v in r.items() if k != "prompt"}},
                         ensure_ascii=False))
        return 1
    dest = out_dir / f"{tag}.png"
    shutil.copy2(src, dest)

    # ---- 比对 ----
    sys.path.insert(0, str(ROOT / "hub" / "scripts"))
    import face_consistency as fc
    cmp_path = out_dir / f"cmp_{tag}.png"
    m = fc.compare(REF, dest, cmp_path)

    summary = {
        "tag": tag,
        "ok": True,
        "wall_s": round(wall, 1),
        "file": str(dest),
        "cmp": str(cmp_path),
        "similarity_score": m["similarity_score"],
        "perceptual_similarity": m.get("perceptual_similarity"),
        "morph_avg_pct": m.get("morph_avg_pct"),
        "morph_max_pct": m.get("morph_max_pct"),
        "face_mean_diff": m["face_mean_diff"],
        "face_high_diff_ratio": m["face_high_diff_ratio"],
        "face_hist_corr": m["face_hist_corr"],
        "detect_mode": m.get("detect_mode"),
        "ref_face_conf": m.get("ref_face_conf"),
        "cand_face_conf": m.get("cand_face_conf"),
        "face_box_in_ref": m.get("face_box_in_ref"),
        "face_box_in_cand": m.get("face_box_in_cand"),
        "opts": {k: v for k, v in opts.items() if k != "prompt_override"},
        "prompt": r.get("prompt", "")[:400],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
