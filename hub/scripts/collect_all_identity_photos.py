#!/usr/bin/env python3
"""★ 汇总所有雪宝照片源 → 去重 → 身份打分（★ 2026-12-08）。

★★ 背景
--------
★ 实测：★ ``images_r20`` 的 77 张去重后只剩 **28 张不同的脸**
★ ⇒ ★ ★ **一个角色实际只有 28 张不同姿态**，★ ★ 训身份 LoRA 太少
★ ⇒ ★ 所以要**把所有 r 系列（r3~r21，★ ★ 18 个目录）★ ★ + Downloads** 全部汇总去重

★ ★ 注意：★ ★ 不同 r 系列的图**内容可能不同**（★ ★ 不只是同一批的不同压缩）★★
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path("/Users/jiahu/AI-Hub")
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "hub" / "scripts"))

import face_consistency as fc  # noqa: E402
from PIL import Image  # noqa: E402

BASE = Path("/Users/jiahu/Documents/deepseek-harness/娱乐/雪宝形象标准/lora_train")
REF = ROOT / "data/outputs/imagegen/characters/xuebao/REAL_XUEBAO_19_简约_20261023.jpg"


def phash(img: Image.Image) -> str:
    g = img.convert("L").resize((9, 8), Image.LANCZOS)
    px = list(g.getdata())
    bits = []
    for r in range(8):
        row = px[r * 9:(r + 1) * 9]
        for c in range(8):
            bits.append("1" if row[c] > row[c + 1] else "0")
    return "".join(bits)


def ham(a: str, b: str) -> int:
    return sum(1 for x, y in zip(a, b) if x != y)


def collect(dirs: list[Path]) -> list[Path]:
    seen: set[str] = set()
    out: list[Path] = []
    for d in dirs:
        if not d.exists():
            continue
        for p in sorted(d.iterdir()):
            if p.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
                continue
            key = f"{p.name}:{p.stat().st_size}"
            if key in seen:
                continue
            seen.add(key)
            out.append(p)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/tmp/iddataset_v4")
    ap.add_argument("--dup-dist", type=int, default=6)
    ap.add_argument("--min-face", type=float, default=0.25)
    args = ap.parse_args()

    dirs = sorted(BASE.glob("images_r*"))
    extra = Path.home() / "Downloads"
    if extra.exists():
        dirs.append(extra)
    print(f"  ★ 扫描 {len(dirs)} 个目录")

    files = collect(dirs)
    print(f"  ★ 候选 {len(files)} 张（★ ★ 同名同大小已先去了一层）")

    # ---- 哈希 + 打分 ----
    recs = []
    noface = []
    for p in files:
        try:
            im = Image.open(p)
            h = phash(im)
            m = fc.compare(REF, p)
        except Exception:
            continue
        sf = m.get("perceptual_similarity")
        conf = float(m.get("cand_face_conf") or 0.0)
        if sf is None:
            noface.append(p.name)
            continue
        recs.append({"p": p, "h": h, "sf": float(sf), "conf": conf})

    print(f"  ★ 无脸 {len(noface)} 张")
    ok = [r for r in recs if r["conf"] >= 0.80 and r["sf"] >= args.min_face]
    print(f"  ★ 通过阈值 {len(ok)} 张")

    ok.sort(key=lambda r: -r["sf"])
    kept, dropped = [], []
    for r in ok:
        dup = next((k for k in kept if ham(r["h"], k["h"]) <= args.dup_dist), None)
        if dup:
            dropped.append((r, dup))
        else:
            kept.append(r)

    print(f"  ★ ★ 去重后 {len(kept)} 张不同的脸（★ ★ 剔掉 {len(dropped)} 张重复）")
    print(f"    SFace 均值 {sum(r['sf'] for r in kept)/len(kept):.4f} "
          f"· 最高 {kept[0]['sf']:.4f} · 最低 {kept[-1]['sf']:.4f}")

    out = Path(args.out)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    for i, r in enumerate(kept):
        dst = out / f"{i:03d}_{r['p'].name}"
        try:
            shutil.copy2(r["p"], dst)
        except Exception:
            continue
    (out / "audit.json").write_text(json.dumps({
        "n_dirs": len(dirs), "n_candidates": len(files),
        "n_noface": len(noface), "n_pass": len(ok),
        "n_dup_dropped": len(dropped), "n_unique": len(kept),
        "sface_mean": round(sum(r["sf"] for r in kept) / len(kept), 4),
        "kept": [{"file": r["p"].name, "sface": round(r["sf"], 4),
                   "conf": round(r["conf"], 4)} for r in kept],
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n  ★ 输出 {out} · {len(kept)} 张")
    return 0


if __name__ == "__main__":
    sys.exit(main())
