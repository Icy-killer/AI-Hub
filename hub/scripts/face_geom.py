#!/usr/bin/env python3
"""★ 人脸几何漂移分析：把母版和生成图的五官比例量化对比。

★ 为什么需要它：`face_consistency.py` 给的是**一个总分**，看不出「哪里不像」。
  本脚本给出可干预的方向：
    · face_aspect   脸宽/脸高（宽脸 vs 长脸）
    · eye_span_ratio 两眼间距 / 脸宽
    · eye_line_pos  眼睛在脸上的相对高度（0=顶 1=底）
    · nose_width_ratio 鼻宽 / 脸宽
    · mouth_width_ratio 嘴宽 / 脸宽
    · lower_face_ratio 下半脸高 / 脸高
    · eye_to_mouth  眼到嘴距离 / 脸高
  母版是「宽方圆脸、宽嘴宽鼻、下巴偏宽」→ 这些比值就是目标值。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from PIL import Image  # noqa: E402

import cv2  # noqa: E402
import numpy as np  # noqa: E402

import face_consistency as fc  # noqa: E402


def landmarks(path: Path):
    """返回 (5 点关键点数组, conf)。找不到返回 (None, 0)。"""
    det = fc._yunet()
    if not det:
        return None, 0.0
    img = cv2.imread(str(path))
    if img is None:
        return None, 0.0
    h, w = img.shape[:2]
    det.setInputSize((w, h))
    _, faces = det.detect(img)
    if faces is None or len(faces) == 0:
        return None, 0.0
    # 取面积最大的脸
    best = max(faces, key=lambda f: f[2] * f[3])
    lm = best[4:14].reshape(5, 2).astype(float)
    return lm, float(best[-1])


def geom(path: Path) -> dict:
    lm, conf = landmarks(path)
    if lm is None:
        return {"ok": False, "conf": 0.0}
    # YuNet 5 点顺序：右眼(0) 左眼(1) 鼻尖(2) 右嘴角(3) 左嘴角(4)
    r_eye, l_eye, nose, r_mouth, l_mouth = lm
    face_w = abs(l_eye[0] - r_eye[0])
    face_h = abs(l_mouth[1] - r_eye[1]) + abs(r_mouth[1] - nose[1]) + abs(nose[1] - r_eye[1])
    face_h = face_h if face_h > 0 else 1.0
    eye_y = (r_eye[1] + l_eye[1]) / 2
    mouth_y = (r_mouth[1] + l_mouth[1]) / 2
    eye_span = face_w
    nose_w = abs(r_mouth[0] - l_mouth[0])  # 嘴宽当鼻子附近的横向尺度
    mouth_w = abs(l_mouth[0] - r_mouth[0])
    return {
        "ok": True,
        "conf": round(conf, 3),
        "face_aspect": round(face_w / face_h, 3),          # 大 = 宽脸
        "eye_span_ratio": round(eye_span / max(face_w, 1), 3),
        "eye_line_pos": round((eye_y - r_eye[1] + face_h * 0.5) / face_h, 3),
        "mouth_width_ratio": round(mouth_w / max(face_w, 1), 3),  # 大 = 宽嘴
        "mouth_y_ratio": round((mouth_y - r_eye[1]) / face_h, 3),
        "nose_y_ratio": round((nose[1] - r_eye[1]) / face_h, 3),
        "eye_to_nose": round((nose[1] - eye_y) / face_h, 3),
        "eye_to_mouth": round((mouth_y - eye_y) / face_h, 3),
        "nose_to_mouth": round((mouth_y - nose[1]) / face_h, 3),
        "mouth_width_ratio_of_nose": round(mouth_w / max(nose_w, 1), 3),
    }


def main() -> int:
    ref = Path(sys.argv[1])
    cands = sys.argv[2:]
    r = geom(ref)
    print(f"REFERENCE  {ref.name}")
    print(json.dumps(r, ensure_ascii=False))
    if not r.get("ok"):
        print("  ★ 母版检不到人脸")
        return 1
    print()
    keys = [k for k in r if k not in ("ok", "conf")]
    for c in cands:
        g = geom(Path(c))
        print(f"CANDIDATE  {Path(c).name}   conf={g.get('conf')}  ok={g.get('ok')}")
        for k in keys:
            if not g.get("ok"):
                break
            rv, cv = r[k], g[k]
            d = cv - rv
            rel = abs(d) / max(abs(rv), 1e-6) * 100
            flag = "  ←← 差" if rel > 25 else ""
            print(f"   {k:24} ref={rv:>8} cand={cv:>8}  Δ={d:>+8} ({rel:>5.1f}%){flag}")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
