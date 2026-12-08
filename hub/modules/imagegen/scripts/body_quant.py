#!/usr/bin/env python3
"""身体比例量化：MediaPipe Pose（33 点骨骼）

输出：头身比、腿长占比、肩腰比、臂长比、绝对尺寸推断（以头高为尺）
用法：
  python3 body_quant.py 照片...
  python3 body_quant.py --profile 目录/
"""
from __future__ import annotations

import glob
import json
import math
import os
import sys

import cv2
import mediapipe as mp
import numpy as np

MODEL = os.path.expanduser("~/.mediapipe/models/pose_landmarker_lite.task")

# Pose landmark 索引
IDX = {
    "nose": 0, "eye_l": 2, "eye_r": 5,
    "ear_l": 7, "ear_r": 8, "mouth_l": 9, "mouth_r": 10,
    "shoulder_l": 11, "shoulder_r": 12,
    "elbow_l": 13, "elbow_r": 14,
    "wrist_l": 15, "wrist_r": 16,
    "hip_l": 23, "hip_r": 24,
    "knee_l": 25, "knee_r": 26,
    "ankle_l": 27, "ankle_r": 28,
    "heel_l": 29, "heel_r": 30,
    "foot_l": 31, "foot_r": 32,
}


def measure(path, pose):
    img = cv2.imread(path)
    if img is None:
        return None
    h, w = img.shape[:2]
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    mpimg = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
    res = pose.detect(mpimg)
    if not res.pose_landmarks:
        return {"file": os.path.basename(path), "found": False}

    L = res.pose_landmarks[0]
    P = {k: (L[v].x * w, L[v].y * h) for k, v in IDX.items()}
    vis = {k: L[IDX[k]].visibility for k in IDX}

    def d(a, b):
        return math.dist(P[a], P[b])

    M = {"file": os.path.basename(path), "found": True, "imgW": w, "imgH": h}

    # 可见性检查
    key_pts = ["shoulder_l", "shoulder_r", "hip_l", "hip_r", "knee_l", "knee_r",
               "ankle_l", "ankle_r", "nose", "eye_l", "eye_r"]
    if min(vis[k] for k in key_pts) < 0.3:
        M["low_confidence"] = True
        return M

    # 头高：耳到下巴用眼-下巴；用 nose→chin 估计
    # MediaPipe 没有 chin，用肩宽/下巴的经验比
    shoulder_w = d("shoulder_l", "shoulder_r")
    # 头高 ≈ 鼻到下巴距离 * 3.4；用眼到肩的距离近似
    eye_y = (P["eye_l"][1] + P["eye_r"][1]) / 2
    head_top = P["ear_l"][1] if vis["ear_l"] > 0.3 else eye_y - shoulder_w * 0.12
    chin_y = eye_y + shoulder_w * 0.30
    head_h = max(1.0, chin_y - head_top)
    M["head_h_px"] = round(head_h, 1)
    M["shoulder_w_px"] = round(shoulder_w, 1)
    M["shoulder_in_heads"] = round(shoulder_w / head_h, 3)   # 肩宽/头高 ≈ 1.6-2.0

    # 身高：头顶到脚底
    foot_y = max(P["foot_l"][1], P["foot_r"][1], P["ankle_l"][1], P["ankle_r"][1])
    total_h = foot_y - head_top
    M["total_h_px"] = round(total_h, 1)
    M["heads_tall"] = round(total_h / head_h, 2)

    # 三段比例
    shoulder_y = (P["shoulder_l"][1] + P["shoulder_r"][1]) / 2
    hip_y = (P["hip_l"][1] + P["hip_r"][1]) / 2
    M["leg_ratio"] = round((foot_y - hip_y) / total_h, 3)      # 腿长/总高
    M["torso_ratio"] = round((hip_y - head_top) / total_h, 3)
    M["hip_y_ratio"] = round((hip_y - head_top) / total_h, 3)   # 胯位（黄金分割≈0.62）

    # 腰臀（用髋宽）
    hip_w = d("hip_l", "hip_r")
    M["hip_w_px"] = round(hip_w, 1)
    M["waist_hip_ratio"] = round(shoulder_w / hip_w, 3)        # 肩胯比
    M["shoulder_head_ratio"] = round(shoulder_w / head_h, 3)

    # 手臂
    if vis["wrist_l"] > 0.3 and vis["elbow_l"] > 0.3:
        arm = d("shoulder_l", "elbow_l") + d("elbow_l", "wrist_l")
        M["arm_in_heads"] = round(arm / head_h, 3)
    # 腿分段
    if vis["knee_l"] > 0.3:
        M["thigh_in_heads"] = round(d("hip_l", "knee_l") / head_h, 3)
        M["calf_in_heads"] = round(d("knee_l", "ankle_l") / head_h, 3)

    # 绝对尺寸推断：以头高 ≈ 230mm（东亚女性平均头长）
    HEAD_MM = 230.0
    M["est_height_mm"] = round(M["heads_tall"] * HEAD_MM)
    M["est_head_w_mm"] = round(shoulder_w / head_h * HEAD_MM)
    M["est_shoulder_w_mm"] = round(M["shoulder_in_heads"] * HEAD_MM)
    M["est_hip_w_mm"] = round(hip_w / head_h * HEAD_MM)
    M["mm_per_px"] = round(HEAD_MM / head_h, 3)
    return M


def main():
    from mediapipe.tasks.python import vision
    from mediapipe.tasks.python.core.base_options import BaseOptions
    pose = vision.PoseLandmarker.create_from_options(
        vision.PoseLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=MODEL),
            running_mode=vision.RunningMode.IMAGE,
            num_poses=1,
        )
    )
    files = []
    for a in sys.argv[1:]:
        files += sorted(glob.glob(a)) if any(c in a for c in "*?") else [a]
    rows = []
    for p in files:
        try:
            m = measure(p, pose)
            if m:
                rows.append(m)
                print(json.dumps(m, ensure_ascii=False))
        except Exception as e:
            print(json.dumps({"file": p, "err": str(e)}, ensure_ascii=False))

    # 汇总
    ok = [r for r in rows if r.get("found") and not r.get("low_confidence")]
    if ok:
        print("\n=== 均值 ===", file=sys.stderr)
        for k in ("heads_tall", "leg_ratio", "torso_ratio", "hip_y_ratio",
                  "shoulder_in_heads", "waist_hip_ratio", "est_height_mm",
                  "arm_in_heads", "thigh_in_heads"):
            v = [r[k] for r in ok if k in r]
            if v:
                print(f"  {k:<22} {np.mean(v):.3f}  [{min(v):.3f},{max(v):.3f}]  n={len(v)}",
                      file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
