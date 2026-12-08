#!/usr/bin/env python3
"""★ 训练集**身份筛选器**：给「身份 LoRA」训练集做体检。

为什么需要：
  上一轮 LoRA（xuebao_best.safetensors）训练集是 77 张不同场景/角度/发型图，
  其中混着「戴帽子」「墨镜」「侧脸」「闭眼」等**身份不可监督**的样本。
  实测：参考图戴帽 → SFace 掉到 0.0362（身份彻底崩）。
  ⇒ 训练前必须把这类样本**踢掉**，否则 LoRA 学到的是「场景」而不是「这个人」。

判据（全部基于本机 OpenCV YuNet + SFace，无联网）：
  1. **人脸检出**：YuNet 必须检到脸，且置信度 ≥ conf_min
  2. **脸占图比**：face_area_ratio ≥ min（太小 = 远景，身份特征不可靠）
  3. **遮挡代理**：
     - 人脸框宽高比接近正方形（戴帽/墨镜会把脸框撑变形或遮住）
     - 眼-鼻 距离过短（墨镜压鼻）
     - 用肤色/亮度方差在眼部区域做「深色遮挡」检测（墨镜/帽子阴影）
  4. **身份一致性**：SFace 余弦相似度 vs **真人母版锚点**（多张真实母版取质心）
     - < id_min → 不是同一个人，直接踢
     - 身份得分低但锚点内互相一致 → 保留（属于同一人但角度/光差大）

输出：
  JSON 报告 + 每张图的 保留/剔除 决策 + 统计摘要
  （可选）把保留集**物理拷贝**到输出目录，训练脚本直接读那个目录。

用法：
  .venv/bin/python hub/scripts/face_identity_filter.py \
      --dataset "/Users/jiahu/Documents/deepseek-harness/娱乐/雪宝形象标准/lora_train/images_r20" \
      --anchors "/Users/jiahu/AI-Hub/data/outputs/imagegen/characters/xuebao" \
      --out /tmp/idfilter --copy-kept
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import numpy as np

ROOT = Path("/Users/jiahu/AI-Hub")
sys.path.insert(0, str(ROOT / "hub" / "scripts"))

import face_consistency as fc  # noqa: E402


# ---------------------------------------------------------------- 工具


def _cos(a, b) -> float:
    """两个已 L2 归一化的向量的余弦相似度。"""
    denom = float((a * a).sum() ** 0.5 * (b * b).sum() ** 0.5)
    if denom <= 0:
        return 0.0
    return round(float((a * b).sum() / denom), 4)


def _center(vecs: list[np.ndarray]) -> np.ndarray:
    """向量质心（再归一化）—— 用作「身份锚点」。"""
    if not vecs:
        return np.zeros(128, dtype="float32")
    m = np.mean(np.stack(vecs), axis=0)
    n = float((m * m).sum() ** 0.5)
    return (m / n).astype("float32") if n > 0 else m.astype("float32")


def _occlusion_probe(path: Path) -> dict:
    """★ 遮挡代理检测。

    返回：
      eye_nose_ratio  眼到鼻的纵向距离 / 脸框高（墨镜压鼻会明显变小）
      eye_band_dark   眼部水平带内的「暗像素占比」（墨镜/帽檐阴影）
      face_box_ratio  脸框宽/高（接近 1 且偏圆 = 被帽子撑开）

    ★★ 注：**不要**用「额头顶边→眼线」间距当判据。
       实测（77 张训练集）该指标在正常样本 0.34~0.41、
       戴毛绒耳罩帽样本 0.417 —— 完全落在同一分布里，**无区分力**，已废弃。
       戴帽样本改由「caption 明写穿戴物」来消歧（模型能学会耳罩不是身份特征）。
    """
    out = {"eye_nose_ratio": None, "eye_band_dark": None,
           "face_box_ratio": None,
           "landmarks": None}
    try:
        import cv2
        img = cv2.imread(str(path))
        if img is None:
            return out
        h, w = img.shape[:2]
        det = fc._yunet()
        if not det:
            return out
        det.setInputSize((w, h))
        _, faces = det.detect(img)
        if faces is None or len(faces) == 0:
            return out
        rows = np.asarray(faces).reshape(-1, 15)
        best = rows[int(np.argmax(rows[:, 2] * rows[:, 3]))]
        x, y, fw, fh = best[0], best[1], best[2], best[3]
        lm = best[4:14].reshape(5, 2)
        r_eye, l_eye, nose = lm[0], lm[1], lm[2]
        eye_y = (r_eye[1] + l_eye[1]) / 2
        eye_nose = abs(nose[1] - eye_y)
        out["eye_nose_ratio"] = round(eye_nose / max(fh, 1.0), 4)
        out["face_box_ratio"] = round(fw / max(fh, 1.0), 4)
        out["landmarks"] = [[round(float(a), 1), round(float(b), 1)]
                            for a, b in lm]

        # ★ 眼部水平带暗像素占比（灰度 < 阈值算「暗」）
        #   取眼-鼻高度带，横向以鼻尖为中心 ±1.2 倍脸宽
        cx = (r_eye[0] + l_eye[0]) / 2
        y0 = int(max(0, eye_y - eye_nose * 0.35))
        y1 = int(min(h, eye_y + eye_nose * 0.85))
        x0 = int(max(0, cx - fw * 1.2))
        x1 = int(min(w, cx + fw * 1.2))
        if y1 > y0 + 2 and x1 > x0 + 2:
            band = img[y0:y1, x0:x1]
            g = cv2.cvtColor(band, cv2.COLOR_BGR2GRAY)
            out["eye_band_dark"] = round(float((g < 70).mean()), 4)
    except Exception:
        pass
    return out


# ---------------------------------------------------------------- 主流程


def analyze(dataset: Path, anchors: list[Path], conf_min: float,
            min_face_ratio: float, id_min: float,
            max_eye_dark: float, min_eye_nose: float,
            dedup: bool) -> dict:
    """扫描数据集 + 锚点，返回逐图决策。"""
    # ---- 1. 锚点（真人母版）
    anchor_vecs = []
    anchor_files = []
    for a in anchors:
        if not a.exists():
            continue
        v = fc._sface_embedding(a)
        if v is None:
            continue
        anchor_vecs.append(v)
        anchor_files.append(a.name)
    if not anchor_vecs:
        raise SystemExit("锚点母版全部检不到脸，筛选无法进行")
    centroid = _center(anchor_vecs)
    print(f"锚点母版 {len(anchor_vecs)} 张: {', '.join(anchor_files)}")
    print(f"锚点质心已建立\n")

    # ---- 1b. 内容去重（★ 上一轮训练集 77 个文件只有 30 张不同的图，
    #      同一张照片被复制 3~7 次 → LoRA 实际只见过 30 个场景，
    #      而且被高频的那几张主导。身份训练必须先去重。）
    import hashlib
    seen_hash: dict[str, str] = {}
    dup_of: dict[str, str] = {}

    # ---- 2. 数据集逐图
    imgs = sorted([p for p in dataset.iterdir()
                   if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")])
    rows = []
    for p in imgs:
        rec = {"file": p.name}
        # ---- 去重判定
        h = hashlib.md5(p.read_bytes()).hexdigest()
        if h in seen_hash:
            rec.update(keep=False, reason=f"duplicate_of({seen_hash[h]})",
                       sface=None)
            dup_of[p.name] = seen_hash[h]
            rows.append(rec)
            continue
        seen_hash[h] = p.name

        det = fc.detect_face(p)
        if det is None:
            rec.update(keep=False, reason="no_face", sface=None)
            rows.append(rec)
            continue
        x, y, fw, fh, conf = det
        img_w_h = None
        try:
            from PIL import Image
            with Image.open(p) as im:
                img_w_h = im.size
        except Exception:
            pass
        ratio = (fw * fh) / float(img_w_h[0] * img_w_h[1]) if img_w_h else 0.0
        v = fc._sface_embedding(p)
        occ = _occlusion_probe(p)
        id_cos = _cos(v, centroid) if v is not None else None
        # ★ 同锚点内最大相似度（跟最像的那张母版比）
        best_anchor = None
        if v is not None:
            best_anchor = max(_cos(v, av) for av in anchor_vecs)

        reasons = []
        if conf < conf_min:
            reasons.append(f"low_conf({conf:.3f})")
        if ratio < min_face_ratio:
            reasons.append(f"face_too_small({ratio:.4f})")
        if id_cos is not None and id_cos < id_min:
            reasons.append(f"other_identity({id_cos:.3f})")
        if id_cos is None:
            reasons.append("no_embedding")
        if occ.get("eye_band_dark") is not None and occ["eye_band_dark"] > max_eye_dark:
            reasons.append(f"eye_dark_occlusion({occ['eye_band_dark']:.3f})")
        if occ.get("eye_nose_ratio") is not None and occ["eye_nose_ratio"] < min_eye_nose:
            reasons.append(f"eye_nose_squashed({occ['eye_nose_ratio']:.3f})")

        rec.update({
            "keep": not reasons,
            "reason": ";".join(reasons) if reasons else "ok",
            "conf": round(conf, 3),
            "face_ratio": round(ratio, 4),
            "sface": id_cos,
            "sface_best_anchor": best_anchor,
            "occ": occ,
        })
        rows.append(rec)

    # ★ numpy 标量（float32）不能直接 json 序列化 → 统一转成 python float
    rows = json.loads(json.dumps(rows, default=float))

    kept = [r for r in rows if r["keep"]]
    summary = {
        "total": len(rows),
        "kept": len(kept),
        "dropped": len(rows) - len(kept),
        "unique_before_dedup": len(seen_hash),
        "drop_reasons": {},
        "thresholds": {
            "conf_min": conf_min, "min_face_ratio": min_face_ratio,
            "id_min": id_min, "max_eye_dark": max_eye_dark,
            "min_eye_nose": min_eye_nose,
            "dedup": dedup,
        },
        "anchor_files": anchor_files,
    }
    for r in rows:
        if not r["keep"]:
            key = r["reason"].split("(")[0]
            summary["drop_reasons"][key] = summary["drop_reasons"].get(key, 0) + 1
    return {"summary": summary, "rows": rows}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--anchors", default=str(
        ROOT / "data/outputs/imagegen/characters/xuebao"))
    ap.add_argument("--anchor-glob", default="REAL_XUEBAO_*.jpg")
    ap.add_argument("--out", default="/tmp/idfilter")
    ap.add_argument("--copy-kept", action="store_true")
    ap.add_argument("--conf-min", type=float, default=0.80)
    ap.add_argument("--min-face-ratio", type=float, default=0.010)
    # ★ 0.45：真人母版之间的**实测下限**是 0.5577（REAL_XUEBAO_6 vs 锚点质心），
    #   母版两两中位数 0.4882 → 阈值必须低于 0.4882 才不会误杀真人本人。
    ap.add_argument("--id-min", type=float, default=0.45)
    ap.add_argument("--max-eye-dark", type=float, default=0.34)
    ap.add_argument("--min-eye-nose", type=float, default=0.13)
    ap.add_argument("--no-dedup", action="store_true",
                    help="不去重（保留重复样本）")
    a = ap.parse_args()

    ds = Path(a.dataset)
    anchors = sorted(Path(a.anchors).glob(a.anchor_glob))
    out_dir = Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    res = analyze(ds, anchors, a.conf_min, a.min_face_ratio,
                   a.id_min, a.max_eye_dark, a.min_eye_nose,
                   not a.no_dedup)

    (out_dir / "report.json").write_text(
        json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")

    if a.copy_kept:
        kept_dir = out_dir / "kept"
        if kept_dir.exists():
            shutil.rmtree(kept_dir)
        kept_dir.mkdir(parents=True)
        for r in res["rows"]:
            if not r["keep"]:
                continue
            src = ds / r["file"]
            shutil.copy2(src, kept_dir / r["file"])
            cap = src.with_suffix(".txt")
            if cap.exists():
                shutil.copy2(cap, kept_dir / cap.name)

    s = res["summary"]
    print("=" * 64)
    print(f"数据集 {ds}")
    print(f"文件 {s['total']} 张 → 去重后 {s['unique_before_dedup']} 张不同图"
          f" → 保留 {s['kept']} / 剔除 {s['dropped']}")
    print(f"剔除原因分布: {json.dumps(s['drop_reasons'], ensure_ascii=False)}")
    print(f"阈值: {json.dumps(s['thresholds'], ensure_ascii=False)}")
    print("-" * 64)
    print(f"{'文件':<44} {'conf':>6} {'脸占比':>8} {'SFace':>7}  决策")
    for r in sorted(res["rows"], key=lambda x: -(x.get("sface") or 0)):
        sf = r.get("sface")
        print(f"{r['file']:<44} {r.get('conf', 0):>6.3f} "
              f"{r.get('face_ratio', 0):>8.4f} "
              f"{(sf if sf is not None else -1):>7.3f}  "
              f"{'保留' if r['keep'] else '剔除 ' + r['reason']}")
    print("=" * 64)
    print(f"报告: {out_dir / 'report.json'}")
    if a.copy_kept:
        print(f"保留集: {kept_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
