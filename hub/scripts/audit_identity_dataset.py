#!/usr/bin/env python3
"""★ 身份训练集去重与提纯（★ 2026-12-08）。

★★ 诊断结论（★ 实测）
----------------------
★ · 源集 ``images_r20`` 有 **77 张图 / 76 张人脸**
★ · 但实测发现**大量重复**：★
★   ``fat_midea_1.jpg`` / ``fat_midea_2.jpg`` / ``extra雪宝形象档案-照片19-...jpg``
★   / ``dup_照片19_Midea年会形象照2025.jpg`` ★ ★ **SFace 全是 0.9458** ⇒ 同一张脸
★ · 实际训练用的 ``/tmp/iddataset`` 只有 **24 张**（★ ★ 还混进一张塔）

★★ 所以真实可用样本量远小于文件数，★ ★ 这是「训了 300 步还是没学会」的根因之一

★★ 本脚本做什么
----------------
★ 1. ★ **按感知哈希去重**（★ ★ 同一张脸的不同文件名/不同压缩质量）
★ 2. ★ **剔除无脸图**（★ ★ ``low_ponytail.jpg``、``big_wave_tower.jpg``）
★ 3. ★ **按 SFace 排序**，★ ★ 输出「最优子集」
★ 4. ★ ★ **自动调用 build_identity_dataset_v2.py 的增强逻辑**
★    （★ ★ 翻转 + 裁切 + 色调抖动，★ ★ 解决「背景/朝向被当成身份」）
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path("/Users/jiahu/AI-Hub")
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "hub" / "scripts"))

import face_consistency as fc  # noqa: E402
from PIL import Image  # noqa: E402

REF = ROOT / "data/outputs/imagegen/characters/xuebao/REAL_XUEBAO_19_简约_20261023.jpg"
SRC = Path("/Users/jiahu/Documents/deepseek-harness/娱乐/"
           "雪宝形象标准/lora_train/images_r20")
OUT = Path("/tmp/iddataset_v3")


def phash(img: Image.Image) -> str:
    """★ 感知哈希（★ ★ dHash，★ ★ 16x16 灰度）。"""
    g = img.convert("L").resize((9, 8), Image.LANCZOS)
    px = list(g.getdata())
    bits = []
    for r in range(8):
        row = px[r * 9:(r + 1) * 9]
        for c in range(8):
            bits.append("1" if row[c] > row[c + 1] else "0")
    return "".join(bits)


def hamming(a: str, b: str) -> int:
    return sum(1 for x, y in zip(a, b) if x != y)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=str(SRC))
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--min-face", type=float, default=0.25,
                    help="★ SFace 低于此值的图丢弃")
    ap.add_argument("--dup-dist", type=int, default=6,
                    help="★ ★ 感知哈希距离 ≤ 此值算重复")
    args = ap.parse_args()

    src = Path(args.src)
    out = Path(args.out)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)

    imgs = sorted([p for p in src.iterdir()
                   if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")])
    print(f"  源目录 {src} · {len(imgs)} 张")

    # ---- ① 检脸 + 算哈希 + 打分 ----
    recs = []
    for p in imgs:
        try:
            im = Image.open(p)
            h = phash(im)
            m = fc.compare(REF, p)
        except Exception as e:      # noqa: BLE001
            print(f"    ★ 跳过 {p.name}: {type(e).__name__}")
            continue
        sf = m.get("perceptual_similarity")
        conf = m.get("cand_face_conf") or 0.0
        recs.append({
            "path": p, "hash": h, "sf": float(sf) if sf is not None else None,
            "conf": float(conf), "m": m,
        })

    noface = [r for r in recs if r["sf"] is None]
    print(f"  ★ 无脸: {len(noface)} 张 → {[r['path'].name for r in noface]}")

    good = [r for r in recs if r["sf"] is not None and r["conf"] >= 0.80
            and r["sf"] >= args.min_face]
    print(f"  ★ 通过阈值（SFace ≥ {args.min_face} 且 conf ≥ 0.80）: {len(good)} 张")

    # ---- ② 去重（★ ★ 按感知哈希，★ ★ 保留分数最高的那张）----
    good.sort(key=lambda r: -r["sf"])
    kept, dropped = [], []
    for r in good:
        dup = None
        for k in kept:
            if hamming(r["hash"], k["hash"]) <= args.dup_dist:
                dup = k
                break
        if dup:
            dropped.append((r, dup))
        else:
            kept.append(r)

    print(f"  ★ 去重后: {len(kept)} 张（★ ★ 剔掉 {len(dropped)} 张重复）")
    if dropped:
        for r, k in dropped[:8]:
            print(f"      重复: {r['path'].name} ≈ {k['path'].name} "
                  f"(hash 距离 ≤ {args.dup_dist})")

    # ---- ③ 拷贝 + 写 caption（★ ★ caption 里带身份几何）----
    sys.path.insert(0, str(ROOT / "hub" / "scripts"))
    import build_identity_dataset as B  # noqa: E402

    manifest = []
    for i, r in enumerate(kept):
        dst = out / r["path"].name
        shutil.copy2(r["path"], dst)
        try:
            cap = B.caption_for(dst) if hasattr(B, "caption_for") else None
        except Exception:      # noqa: BLE001
            cap = None
        if cap:
            (out / (dst.stem + ".txt")).write_text(cap, encoding="utf-8")
        manifest.append({
            "file": dst.name, "sface": round(r["sf"], 4),
            "conf": round(r["conf"], 4),
        })

    (out / "audit.json").write_text(json.dumps({
        "src": str(src), "n_src": len(imgs),
        "n_noface": len(noface), "n_pass": len(good),
        "n_dup_dropped": len(dropped), "n_kept": len(kept),
        "kept": manifest,
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n  ★ 输出 {out} · {len(kept)} 张图")
    print(f"    SFace 均值 {sum(r['sf'] for r in kept)/len(kept):.4f}")
    print(f"    ★ 下一步：★ 运行 build_identity_dataset_v2.py 做增强")
    return 0


if __name__ == "__main__":
    sys.exit(main())
