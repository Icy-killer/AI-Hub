#!/usr/bin/env python3
"""★★ 新旧身份 LoRA 的 **A/B 对照实验**（≥5 seed）。

为什么要专门的对照脚本
──────────────────────
上一轮 25 轮迭代最大的教训：**单 seed 的 SFace 分数是噪声**
（r22 单次 0.2920，同配置换 seed 掉到 0.0458 —— 差 6.4 倍）。
⇒ 所有「有没有走强」的判断都必须用**同 seed 集、同提示词、同尺寸**的均值 ± 标准差。

本脚本对**同一组 seed**依次跑：
  A. 旧 LoRA（xuebao_best.safetensors）—— 上一轮的通用特征 LoRA
  B. 新 LoRA（xuebao_id_lora.safetensors）—— 本轮训的身份 LoRA
  C. 旧 LoRA **不传参考图**（纯 LoRA）—— 「LoRA 有没有记住这个人」的证据
  D. 新 LoRA **不传参考图**（纯 LoRA）—— ★★ 关键指标

产出：
  /tmp/idab/<tag>/ab_result.json   —— 每个配置的均值 ± sd
  /tmp/idab/<tag>/*.png             —— 全部产物图

用法：
  .venv/bin/python hub/scripts/face_lora_ab.py --tag r1 \
      --new-lora xuebao_id_lora.safetensors \
      --seeds 20261205,987654,424242,13579,24680
"""
from __future__ import annotations

import argparse
import json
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

OLD_LORA = "xuebao_best.safetensors"


def gen(body: dict) -> dict:
    req = urllib.request.Request(
        API, data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=3600) as r:
        return json.loads(r.read().decode("utf-8"))


def run_config(name: str, seeds: list[int], opts: dict,
               out_dir: Path) -> dict:
    """跑一个配置（多个 seed），返回统计。"""
    rows = []
    for sd in seeds:
        body = {
            "mode": "character", "character_id": "xuebao",
            "scene": opts.get("scene", "studio"),
            "use_ref": opts.get("use_ref", True),
            "use_uso": opts.get("use_uso", False),
            "steps": opts.get("steps", 25), "cfg": opts.get("cfg", 1.0),
            "seed": sd, "width": opts.get("width", 832),
            "height": opts.get("height", 1216),
            "ip_scale": opts.get("ip_scale", 0.65),
            "lora_strength": opts.get("lora_strength", 1.0),
        }
        if opts.get("lora_file"):
            body["lora_file"] = opts["lora_file"]
        t0 = time.time()
        try:
            r = gen(body)
        except Exception as exc:      # noqa: BLE001
            print(f"  [{name}] seed {sd} 失败：{exc}", flush=True)
            continue
        src = Path(str(r.get("file_path") or ""))
        if not src.exists():
            print(f"  [{name}] seed {sd} 没产出", flush=True)
            continue
        dest = out_dir / f"{name}_s{sd}.png"
        shutil.copy2(src, dest)
        m = fc.compare(REF, dest)
        rows.append(m)
        print(f"  [{name}] seed {sd}: SFace {m['perceptual_similarity']:>7} "
              f"| 像素 {m['similarity_score']:>5} | 形态Δ {m['morph_avg_pct']:>5}% "
              f"| {time.time()-t0:.0f}s", flush=True)
    sf = [r["perceptual_similarity"] for r in rows
          if r.get("perceptual_similarity") is not None]
    px = [r["similarity_score"] for r in rows]
    mg = [r["morph_avg_pct"] for r in rows if r.get("morph_avg_pct") is not None]
    out = {
        "config": name, "n": len(rows),
        "sface_mean": round(statistics.mean(sf), 4) if sf else None,
        "sface_stdev": round(statistics.stdev(sf), 4) if len(sf) > 1 else None,
        "sface_min": round(min(sf), 4) if sf else None,
        "sface_max": round(max(sf), 4) if sf else None,
        "sface_all": sf,
        "pixel_mean": round(statistics.mean(px), 2) if px else None,
        "morph_mean": round(statistics.mean(mg), 2) if mg else None,
        "opts": {k: v for k, v in opts.items() if k != "use_uso"},
    }
    print(f"  → [{name}] SFace {out['sface_mean']} ± {out['sface_stdev']} "
          f"(n={out['n']})  像素 {out['pixel_mean']}", flush=True)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="r1")
    ap.add_argument("--new-lora", default="xuebao_id_lora.safetensors")
    ap.add_argument("--old-lora", default=OLD_LORA)
    ap.add_argument("--seeds", default="20261205,987654,424242,13579,24680")
    ap.add_argument("--steps", type=int, default=25)
    ap.add_argument("--width", type=int, default=832)
    ap.add_argument("--height", type=int, default=1216)
    ap.add_argument("--ip-scale", type=float, default=0.65)
    ap.add_argument("--out", default="/tmp/idab")
    ap.add_argument("--skip", default="", help="跳过某些配置（逗号分隔）")
    a = ap.parse_args()

    seeds = [int(s) for s in a.seeds.split(",") if s.strip()]
    out_dir = Path(a.out) / a.tag
    out_dir.mkdir(parents=True, exist_ok=True)
    skip = {s.strip() for s in a.skip.split(",") if s.strip()}

    common = {"steps": a.steps, "width": a.width, "height": a.height,
              "ip_scale": a.ip_scale}

    configs: list[tuple[str, dict]] = [
        # A. 旧 LoRA + 参考图（上一轮的最好配置）
        ("A_old_ref", {**common, "use_ref": True, "lora_file": a.old_lora}),
        # B. 新 LoRA + 参考图
        ("B_new_ref", {**common, "use_ref": True, "lora_file": a.new_lora}),
        # C. 旧 LoRA 纯 LoRA（不传参考图）—— 上一轮实测 0.1541 ± 0.0115
        ("C_old_pure", {**common, "use_ref": False, "lora_file": a.old_lora}),
        # D. 新 LoRA 纯 LoRA（不传参考图）—— ★「LoRA 记住了这个人」的证据
        ("D_new_pure", {**common, "use_ref": False, "lora_file": a.new_lora}),
    ]

    results = []
    for name, opts in configs:
        if name in skip:
            print(f"跳过 {name}")
            continue
        print(f"=== {name} ===", flush=True)
        results.append(run_config(name, seeds, opts, out_dir))
        (out_dir / "ab_result.json").write_text(
            json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n" + "=" * 72)
    print(f"{'配置':<14}{'n':>3}{'SFace 均值':>13}{'标准差':>9}"
          f"{'像素':>8}{'形态Δ%':>9}")
    print("-" * 72)
    for r in results:
        print(f"{r['config']:<14}{r['n']:>3}"
              f"{str(r['sface_mean']):>13}{str(r['sface_stdev']):>9}"
              f"{str(r['pixel_mean']):>8}{str(r['morph_mean']):>9}")
    print("-" * 72)

    # ★ 判定
    by = {r["config"]: r for r in results}
    base_old_ref = by.get("A_old_ref")
    base_old_pure = by.get("C_old_pure")
    new_ref = by.get("B_new_ref")
    new_pure = by.get("D_new_pure")

    verdict: dict = {}
    if base_old_ref and new_ref:
        thr = (base_old_ref["sface_mean"] or 0) + (base_old_ref["sface_stdev"] or 0)
        delta = (new_ref["sface_mean"] or 0) - (base_old_ref["sface_mean"] or 0)
        verdict["new_ref_vs_old_ref"] = {
            "old": base_old_ref["sface_mean"], "new": new_ref["sface_mean"],
            "delta": round(delta, 4),
            "threshold_old_mean_plus_1sd": round(thr, 4),
            "passed": (new_ref["sface_mean"] or 0) >= thr,
            "target_0_30": (new_ref["sface_mean"] or 0) >= 0.30,
        }
    if base_old_pure and new_pure:
        verdict["new_pure_vs_old_pure"] = {
            "old": base_old_pure["sface_mean"], "new": new_pure["sface_mean"],
            "delta": round((new_pure["sface_mean"] or 0)
                           - (base_old_pure["sface_mean"] or 0), 4),
            "improved": (new_pure["sface_mean"] or 0) > (base_old_pure["sface_mean"] or 0),
        }
    (out_dir / "ab_verdict.json").write_text(
        json.dumps(verdict, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n★ 判定：")
    print(json.dumps(verdict, ensure_ascii=False, indent=2))
    print(f"\n产物：{out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
