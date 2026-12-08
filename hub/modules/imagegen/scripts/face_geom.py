#!/usr/bin/env python3
"""人脸几何一致性检测（macOS Vision，零依赖）

用途：从真人原照里自动筛出「不是同一个人」的样本，避免污染 LoRA 训练集。

原理：
1. Vision 检测每张图里的人脸框 + 68 点几何特征
2. 用可比的特征（脸宽高比、下巴宽度、眼距、眼宽、嘴宽、脸长等）算归一化向量
3. 两两算欧氏距离 → 距离过大 = 不是同一个人（角度/表情造成的偏差在阈值内）

用法：
  python3 face_geom.py photos/雪宝形象档案-照片*.jpg
  python3 face_geom.py --ref photos/照片10.jpg --photos photos/   # 以某张为基准筛异常
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys

SWIFT_SRC = r'''
import Foundation
import Vision
import AppKit

let paths = CommandLine.arguments.dropFirst()
for path in paths {
    guard let img = NSImage(contentsOfFile: path),
          let tiff = img.tiffRepresentation,
          let bmp = NSBitmapImageRep(data: tiff),
          let cg = bmp.cgImage else {
        print("{\"file\":\"\(path)\",\"error\":\"load\"}"); continue
    }
    let req = VNDetectFaceLandmarksRequest()
    let handler = VNImageRequestHandler(cgImage: cg, options: [:])
    do {
        try handler.perform([req])
        guard let obs = req.results, !obs.isEmpty else {
            print("{\"file\":\"\(path)\",\"faces\":[]}"); continue
        }
        var faces: [[String: Any]] = []
        for o in obs {
            let bb = o.boundingBox
            var pts: [[String: Double]] = []
            var regions: [[String: Any]] = []
            if let lm = o.landmarks {
                func add(_ name: String, _ r: VNFaceLandmarkRegion2D?) {
                    guard let r = r else { return }
                    let np = r.normalizedPoints
                    let count = r.pointCount
                    var arr: [[Double]] = []
                    if count > 0 {
                        for i in 0..<count {
                            arr.append([Double(np[i].x), Double(np[i].y)])
                        }
                    }
                    regions.append(["name": name, "pts": arr])
                }
                add("leftEye", lm.leftEye)
                add("rightEye", lm.rightEye)
                add("leftEyebrow", lm.leftEyebrow)
                add("rightEyebrow", lm.rightEyebrow)
                add("noseCrest", lm.noseCrest)
                add("nose", lm.nose)
                add("outerLips", lm.outerLips)
                add("innerLips", lm.innerLips)
            }
            faces.append([
                "x": Double(bb.origin.x), "y": Double(bb.origin.y),
                "w": Double(bb.width), "h": Double(bb.height),
                "yaw": Double(o.yaw ?? 0), "roll": Double(o.roll ?? 0),
                "regions": regions
            ])
        }
        let d: [String: Any] = ["file": path, "faces": faces]
        if let j = try? JSONSerialization.data(withJSONObject: d),
           let s = String(data: j, encoding: .utf8) {
            print(s)
        }
    } catch {
        print("{\"file\":\"\(path)\",\"error\":\"\(error)\"}")
    }
}
'''


def run_vision(paths: list[str]) -> dict:
    """调用 swift 脚本做人脸检测"""
    swift_path = "/tmp/_face_geom_swift.swift"
    with open(swift_path, "w") as f:
        f.write(SWIFT_SRC)
    try:
        r = subprocess.run(["swift", swift_path] + paths, capture_output=True, text=True, timeout=300)
    except FileNotFoundError:
        print("⚠️ swift 不可用，跳过检测", file=sys.stderr)
        return {}
    out = {}
    for line in r.stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        out[d.get("file", "")] = d
    if r.stderr.strip():
        print("[swift stderr]", r.stderr.strip()[:300], file=sys.stderr)
    return out


def face_vector(face: dict) -> list[float] | None:
    """从人脸框 + 关键点算归一化几何特征（与图片尺寸/位置无关）"""
    bb_w, bb_h = face["w"], face["h"]
    if bb_w <= 0 or bb_h <= 0:
        return None

    regions = {r["name"]: r["pts"] for r in face.get("regions", [])}
    if not regions:
        return [bb_w / bb_h]

    def cen(name):
        ps = regions.get(name) or []
        if not ps:
            return None
        return (sum(p[0] for p in ps) / len(ps), sum(p[1] for p in ps) / len(ps))

    def span(name):
        ps = regions.get(name) or []
        if not ps:
            return None
        return max(p[0] for p in ps) - min(p[0] for p in ps)

    le, re = cen("leftEye"), cen("rightEye")
    lb, rb = cen("leftEyebrow"), cen("rightEyebrow")
    lips = cen("outerLips")
    nose = cen("noseCrest") or cen("nose")

    feats = [bb_w / bb_h]
    if not (le and re and lips):
        return feats

    eye_dist = abs(le[0] - re[0]) or 1e-6
    eye_y = (le[1] + re[1]) / 2.0
    lip_y = lips[1]
    # Vision 坐标 y 向下；脸框原点在左下 → 换算成"从上往下"
    chin_y = bb_h  # 脸框底
    brow_y = ((lb[1] if lb else eye_y) + (rb[1] if rb else eye_y)) / 2.0

    feats += [
        eye_dist / bb_w,                       # 眼距/脸宽
        (abs(lb[0] - rb[0]) / bb_w) if (lb and rb) else 0.0,   # 眉距/脸宽
        abs(brow_y - eye_y) / bb_h,            # 眉-眼距
        abs(eye_y - lip_y) / bb_h,             # 眼-唇距
        (chin_y - lip_y) / bb_h,               # 下巴长度
        (span("leftEye") or 0.0) / eye_dist,   # 单眼宽/眼距
        (span("outerLips") or 0.0) / eye_dist, # 嘴宽/眼距
        (span("leftEyebrow") or 0.0) / eye_dist,
    ]
    if nose:
        feats.append(abs(nose[1] - eye_y) / bb_h)  # 眼-鼻距
    else:
        feats.append(0.0)
    return feats


def dist(a: list[float], b: list[float]) -> float:
    n = min(len(a), len(b))
    return sum((a[i] - b[i]) ** 2 for i in range(n)) ** 0.5 / (n ** 0.5)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--ref", default=None, help="基准图路径")
    ap.add_argument("--threshold", type=float, default=0.16, help="与基准的最大几何距离")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    files: list[str] = []
    for p in args.paths:
        if os.path.isdir(p):
            files += sorted(glob.glob(os.path.join(p, "*.jpg")) + glob.glob(os.path.join(p, "*.jpeg")) + glob.glob(os.path.join(p, "*.png")))
        else:
            files.append(p)
    files = [f for f in files if "雪宝形象档案" in f or "REAL" in f or True]
    if not files:
        print("没有找到文件")
        return 1

    det = run_vision(files)
    vectors: dict[str, list[float]] = {}
    for f, d in det.items():
        faces = d.get("faces") or []
        if not faces:
            continue
        # 取面积最大的脸
        best = max(faces, key=lambda x: x["w"] * x["h"])
        v = face_vector(best)
        if v:
            vectors[f] = v

    if args.json:
        print(json.dumps({"vectors": vectors}, ensure_ascii=False, indent=1))
        return 0

    ref = args.ref or (files[0] if files else None)
    ref_v = vectors.get(ref)

    print(f"{'文件':<46} {'脸宽高比':>8} {'与基准距离':>10}  判定")
    print("-" * 82)
    outliers = []
    for f in files:
        v = vectors.get(f)
        if not v:
            continue
        name = os.path.basename(f)
        if ref_v:
            d = dist(v, ref_v)
            ok = d <= args.threshold
            if not ok:
                outliers.append((name, d))
            print(f"{name:<46} {v[0]:>8.3f} {d:>10.4f}  {'✅' if ok else '⚠️ 不一致'}")
        else:
            print(f"{name:<46} {v[0]:>8.3f} {'-':>10}  (无基准)")

    if outliers:
        print("\n⚠️ 与基准差异过大，建议排除：")
        for n, d in outliers:
            print(f"   - {n}  (距离 {d:.4f})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
