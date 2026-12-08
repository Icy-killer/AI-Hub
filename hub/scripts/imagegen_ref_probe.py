#!/usr/bin/env python3
"""★ 本地生图「参考照片作图」实测：证明参考图**到底有没有进模型**。

方法（可量化，不靠「看图」）：
  1. 取一张**真实人脸母版**（当参考）
  2. 用同一提示词、同一种子，跑 N 组：
       A. 带参考图（use_ref=true）
       B. 不带参考图（use_ref=false）  ← 对照组
  3. 每张产物用 OpenCV SFace 算**感知相似度**（余弦）
     —— 这是「是不是同一个人」的客观指标
  4. 报告 A 组的相似度均值 vs B 组：
       - 若 A ≈ B → 参考图**没起作用**（没进模型 / 权重太低）
       - 若 A 明显 > B → 参考图确实起作用

★ 不依赖视觉模型 —— 全部用数值指标。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

_HUB = Path("/Users/jiahu/AI-Hub")
sys.path.insert(0, str(_HUB))

MODELS = _HUB / "assets" / "face_models"
_DET = None
_REC = None


def _models():
    global _DET, _REC
    if _DET is None:
        _DET = cv2.FaceDetectorYN.create(
            str(MODELS / "face_detection_yunet_2023mar.onnx"), "", (320, 320),
            0.6, 0.3, 5000)
    if _REC is None:
        _REC = cv2.FaceRecognizerSF.create(
            str(MODELS / "face_recognition_sface_2021dec.onnx"), "")
    return _DET, _REC


def face_embed(path: str):
    """返回 (embedding, 检测框) 或 (None, None)。"""
    img = cv2.imread(str(path))
    if img is None:
        return None, None
    det, rec = _models()
    h, w = img.shape[:2]
    det.setInputSize((w, h))
    _, faces = det.detect(img)
    if faces is None or len(faces) == 0:
        return None, None
    # 取面积最大的脸
    areas = [(f[2] * f[3]) for f in faces]
    f = faces[int(np.argmax(areas))]
    try:
        aligned = rec.alignCrop(img, f)
        emb = rec.feature(aligned)
        emb = emb / (np.linalg.norm(emb) + 1e-9)
        return emb, [int(x) for x in f[:4]]
    except Exception:
        return None, None


def cosine(a, b) -> float:
    if a is None or b is None:
        return -1.0
    return float(np.dot(a, b))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", required=True, help="参考母版图")
    ap.add_argument("--character", required=True, help="角色 id")
    ap.add_argument("--tier", default="standard")
    ap.add_argument("--ip-scale", type=float, default=0.85)
    ap.add_argument("--face-crop", action="store_true")
    ap.add_argument("--runs", type=int, default=2)
    ap.add_argument("--seed", type=int, default=20250101)
    ap.add_argument("--out", default="/tmp/imagegen_ref_probe.json")
    args = ap.parse_args()

    import urllib.request

    base = "http://127.0.0.1:8916"

    def post(path, body):
        req = urllib.request.Request(
            base + path, data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=1800) as r:
            return json.loads(r.read().decode("utf-8"))

    ref_emb, ref_box = face_embed(args.ref)
    print(f"参考母版：{args.ref}")
    print(f"  人脸检测：{'OK 框=' + str(ref_box) if ref_emb is not None else '★ 检不到人脸'}")
    if ref_emb is None:
        print("  ★ 参考图里没有人脸 → 无法算相似度（也说明 IP-Adapter 学不到身份）")

    results = {"ref": args.ref, "ref_face_found": ref_emb is not None,
               "character": args.character, "tier": args.tier,
               "ip_scale": args.ip_scale, "face_crop": args.face_crop,
               "runs": [], "start": time.time()}

    for i in range(args.runs):
        seed = args.seed + i * 100
        for label, use_ref in (("with_ref", True), ("no_ref", False)):
            body = {
                "mode": "character",
                "character_id": args.character,
                "tier": args.tier,
                "use_ref": use_ref,
                "use_uso": False,
                "ip_scale": args.ip_scale,
                "ip_face_crop": bool(args.face_crop),
                "layered_prompt": True,
                "seed": seed,
                "width": 1024,
                "height": 1024,
            }
            t0 = time.time()
            try:
                r = post("/api/generate", body)
            except Exception as e:
                print(f"  [{label} seed={seed}] 失败：{e}")
                continue
            out = r.get("file_path") or r.get("output_path") or r.get("path") or ""
            if not out:
                # 从 preview_url 找文件（/media/<mode>/<name>）
                pv = str(r.get("preview_url") or "")
                out = str(_HUB / "data" / "outputs" / pv.lstrip("/")) \
                    if pv else ""
            emb, box = face_embed(out) if out and Path(out).exists() else (None, None)
            sim = cosine(ref_emb, emb)
            rec = {
                "label": label, "seed": seed, "output": out,
                "preview_url": r.get("preview_url", ""),
                "ref_names": r.get("ref_names") or [],
                "duration_ms": r.get("duration_ms"),
                "face_found": emb is not None,
                "similarity": round(sim, 4) if sim >= 0 else None,
                "engine": r.get("engine") or r.get("workflow_id") or "",
            }
            results["runs"].append(rec)
            print(f"  [{label} seed={seed}] {rec['duration_ms']}ms "
                  f"face={'Y' if emb is not None else 'N'} "
                  f"sim={rec['similarity']} ref_names={rec['ref_names']}")

    with_ref = [r["similarity"] for r in results["runs"]
                if r["label"] == "with_ref" and r["similarity"] is not None]
    no_ref = [r["similarity"] for r in results["runs"]
              if r["label"] == "no_ref" and r["similarity"] is not None]
    results["mean_with_ref"] = round(sum(with_ref) / len(with_ref), 4) if with_ref else None
    results["mean_no_ref"] = round(sum(no_ref) / len(no_ref), 4) if no_ref else None
    results["delta"] = (round(results["mean_with_ref"] - results["mean_no_ref"], 4)
                        if (results["mean_with_ref"] is not None
                            and results["mean_no_ref"] is not None) else None)
    results["elapsed_s"] = round(time.time() - results["start"], 1)
    results["interpretation"] = (
        "参考图起作用（带参考 > 不带参考）" if results["delta"] and results["delta"] > 0.02
        else "★ 参考图**没起作用**（带参考 ≈ 不带参考）"
        if results["delta"] is not None else "样本不足，无法判定")
    Path(args.out).write_text(json.dumps(results, ensure_ascii=False, indent=2),
                               encoding="utf-8")
    print(f"\n=== 结论 ===")
    print(f"  带参考图 均值相似度：{results['mean_with_ref']}")
    print(f"  不带参考 均值相似度：{results['mean_no_ref']}")
    print(f"  差值：{results['delta']}")
    print(f"  {results['interpretation']}")
    print(f"  明细写入 {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
