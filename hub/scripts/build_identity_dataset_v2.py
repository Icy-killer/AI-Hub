#!/usr/bin/env python3
"""★ 身份 LoRA 训练集 **v2**：加入新照片 + 多种子增强。

为什么需要
──────────
只用 24 张（或更少）图训 FLUX 身份 LoRA，**过拟合风险高**：
模型会把「背景 / 服装 / 光线」也当成身份特征记下来。

★ 增强策略（每张原图 → N 个变体）：
  1. **水平翻转**（★ 对身份 LoRA 尤其重要：★ 不翻 = 模型会把朝向也记成身份）
  2. **随机裁切**（不同取景 → 让模型关注脸而不是构图）
  3. **轻微色调抖动**（±3% 亮度 / ±2% 饱和度 → 抑制「光��」记忆）

★ 铁律：
  - **增强不改变身份几何** → 每张增强图的 caption 必须**重新实测**几何
    （不能直接复制原图的数值，否则 caption 与图不符 = 监督错误）
  - 翻转图的 caption 要同步改写（左右不对称描述要换边）
  - ★ 绝不生成「脸部不可见」的变体（那会教会模型「看不见脸也能是这个人」）

用法：
  .venv/bin/python hub/scripts/build_identity_dataset_v2.py \
      --out /tmp/iddataset_v2 \
      --extra /Users/jiahu/Downloads \
      --extra-glob "*.jpg" \
      --extra-dir /Users/jiahu/AI-Hub/data/outputs/imagegen/characters/xuebao \
      --extra-glob2 "17966*.jpg" \
      --variants 3
"""
from __future__ import annotations

import argparse
import json
import random
import shutil
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageEnhance

ROOT = Path("/Users/jiahu/AI-Hub")
sys.path.insert(0, str(ROOT / "hub" / "scripts"))

import face_consistency as fc  # noqa: E402

sys.path.insert(0, str(ROOT / "hub" / "scripts"))
from build_identity_dataset import (  # noqa: E402
    _describe, _anchor_reference, _strip_identity, TRIGGER)

#: ★ 母版锚点目录（12 张 REAL_XUEBAO_*）
ANCHOR_DIR = ROOT / "data/outputs/imagegen/characters/xuebao"


# ---------------------------------------------------------------- 增强

def _variants(img: Image.Image, n: int, seed: int) -> list[tuple[Image.Image, str, bool]]:
    """生成 n 个增强变体。

    返回 [(图, 变体名, 是否水平翻转)]，**第一项永远是原图**。
    """
    rng = random.Random(seed)
    out: list[tuple[Image.Image, str, bool]] = [(img.copy(), "orig", False)]
    w, h = img.size
    for i in range(n - 1):
        v = img.copy()
        # ★ 1. 水平翻转（奇数变体翻，偶数不翻 → 翻/不翻各半）
        flipped = (i % 2 == 1)
        if flipped:
            v = v.transpose(Image.FLIP_LEFT_RIGHT)
        # ★ 2. 随机裁切（保留 85%~100%，★ 且**不做人脸相关的裁切** ——
        #   裁掉脸是上一轮「遮挡样本」踩过的坑）
        if i > 0:
            r = rng.uniform(0.85, 1.0)
            cw, ch = int(w * r), int(h * r)
            x = rng.randint(0, max(0, w - cw))
            y = rng.randint(0, max(0, h - ch))
            v = v.crop((x, y, x + cw, y + ch))
        # ★ 3. 轻微色调抖动
        v = ImageEnhance.Brightness(v).enhance(rng.uniform(0.97, 1.03))
        v = ImageEnhance.Color(v).enhance(rng.uniform(0.98, 1.02))
        out.append((v, f"v{i}", flipped))
    return out


def _flip_caption(cap: str) -> str:
    """★ 水平翻转后，把 caption 里的左右方位描述对调。

    ★ 为什么要改：模型看到的像素是镜像的，★ 但 caption 还说「左边」→
      文本与图像矛盾 → 监督噪声。
    """
    pairs = [
        ("left cheek", "right cheek"), ("right cheek", "left cheek"),
        ("left eye", "right eye"), ("right eye", "left eye"),
        ("on her left", "on her right"), ("on her right", "on her left"),
        ("her left hand", "her right hand"), ("her right hand", "her left hand"),
    ]
    # ★ 先用占位符避免连锁替换
    for i, (a, b) in enumerate(pairs):
        cap = cap.replace(a, f"@@{i}@@")
    for i, (a, b) in enumerate(pairs):
        cap = cap.replace(f"@@{i}@@", b)
    return cap


# ---------------------------------------------------------------- 主流程

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="/tmp/idfilter3/kept",
                    help="已筛选的保留集")
    ap.add_argument("--extra", default="", help="额外照片目录")
    ap.add_argument("--extra-glob", default="*.jpg")
    ap.add_argument("--extra-dir", default="")
    ap.add_argument("--extra-glob2", default="")
    ap.add_argument("--out", default="/tmp/iddataset_v2")
    ap.add_argument("--variants", type=int, default=3,
                    help="每张原图生成几个变体（含原图）")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--id-min", type=float, default=0.40,
                    help="新照片的身份门槛（实测真人下限 0.5577，"
                         "但新照片里有戴帽/侧脸的，取 0.40 留余量）")
    a = ap.parse_args()

    rng = random.Random(a.seed)
    anchors = sorted(ANCHOR_DIR.glob("REAL_XUEBAO_*.jpg"))
    ref = _anchor_reference(anchors)
    print(f"母版几何参照系: {json.dumps(ref, ensure_ascii=False)}")

    # ---- 收集原图
    originals: list[tuple[Path, str]] = []   # (路径, 来源标记)
    base = Path(a.base)
    if base.exists():
        for p in sorted(base.iterdir()):
            if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
                originals.append((p, "filtered"))
    if a.extra:
        d = Path(a.extra)
        if d.exists():
            for p in sorted(d.glob(a.extra_glob)):
                originals.append((p, "downloads"))
    if a.extra_dir and a.extra_glob2:
        d = Path(a.extra_dir)
        if d.exists():
            for p in sorted(d.glob(a.extra_glob2)):
                originals.append((p, "wechat"))

    # ---- 锚点质心（身份筛选用）
    vecs = []
    for anc in anchors:
        v = fc._sface_embedding(anc)
        if v is not None:
            vecs.append(v)
    centroid = np.mean(np.stack(vecs), axis=0)
    centroid = centroid / np.linalg.norm(centroid)

    def cos(a) -> float:
        return float((a * centroid).sum() / (np.linalg.norm(a) * np.linalg.norm(centroid)))

    out_dir = Path(a.out)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)

    rows: list[dict] = []
    rejected: list[dict] = []
    seen_hash: dict[str, str] = {}

    for src, origin in originals:
        # 内容去重
        import hashlib
        h = hashlib.md5(src.read_bytes()).hexdigest()
        if h in seen_hash:
            continue
        seen_hash[h] = src.name
        v = fc._sface_embedding(src)
        if v is None:
            rejected.append({"file": src.name, "origin": origin,
                             "reason": "no_face_or_embedding"})
            continue
        id_cos = round(cos(v), 4)
        det = fc.detect_face(src)
        if det is None:
            rejected.append({"file": src.name, "origin": origin,
                             "reason": "no_face"})
            continue
        # ★ 新照片的身份门槛放宽到 0.40（实测真人下限 0.5577，
        #   但新照片里有戴帽/侧脸/远景，0.40 是「大概率同一人」的下界）
        # ★ 旧筛选集已经过 0.45 门槛，这里不再重复筛
        if origin != "filtered" and id_cos < a.id_min:
            rejected.append({"file": src.name, "origin": origin,
                             "reason": f"other_identity({id_cos})"})
            continue
        if origin == "filtered" and id_cos < 0.30:
            rejected.append({"file": src.name, "origin": origin,
                             "reason": f"low_identity({id_cos})"})
            continue

        # ★ 原 caption（只对 filtered 集有）
        cap_src = src.with_suffix(".txt")
        orig_cap = (cap_src.read_text(encoding="utf-8").strip()
                    if cap_src.exists() else "")
        scene = _strip_identity(orig_cap)

        try:
            img = Image.open(src).convert("RGB")
        except Exception:
            rejected.append({"file": src.name, "origin": origin,
                             "reason": "unreadable"})
            continue

        for variant, vname, flipped in _variants(img, a.variants, a.seed):
            # ★★ 增强图**重新实测几何** —— 不能直接抄原图数值
            tmp = out_dir / f"_tmp_{src.stem}_{vname}.jpg"
            variant.save(tmp, quality=95)
            g = fc.morphology(tmp)
            if not g.get("ok"):
                tmp.unlink(missing_ok=True)
                rejected.append({"file": f"{src.name}:{vname}",
                                 "origin": origin, "reason": "geom_failed"})
                continue
            ident = _describe(g, ref)
            cap = f"a photo of {TRIGGER}, {ident}"
            if scene:
                cap += f", {scene}"
            if flipped:
                cap = _flip_caption(cap)
            stem = f"{src.stem}_{vname}"
            (out_dir / f"{stem}.jpg").write_bytes(tmp.read_bytes())
            tmp.unlink(missing_ok=True)
            (out_dir / f"{stem}.txt").write_text(cap, encoding="utf-8")
            rows.append({
                "file": f"{stem}.jpg", "origin": origin, "variant": vname,
                "flipped": flipped, "id_cos": id_cos,
                "geom": {k: (round(float(v2), 4) if v2 is not None else None)
                         for k, v2 in g.items() if k in
                         ("face_aspect", "midface_ratio", "mouth_nose_ratio")},
                "caption": cap,
            })

    (out_dir / "dataset_report.json").write_text(json.dumps({
        "kept": rows, "rejected": rejected,
        "n_images": len(rows), "n_originals": len(seen_hash),
        "reference": ref, "id_min": a.id_min,
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n原图 {len(seen_hash)} 张 → 增强后训练图 {len(rows)} 张")
    print(f"剔除 {len(rejected)} 张：")
    for r in rejected:
        print(f"   - {r['file'][:52]:<54} {r['origin']:<10} {r['reason']}")
    print(f"\n唯一 caption 数：{len({r['caption'] for r in rows})} / {len(rows)}")
    print(f"输出：{out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
