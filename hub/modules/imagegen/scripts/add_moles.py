#!/usr/bin/env python3
"""程序化添加雪宝的痣（位置/大小/深浅按真人实测参数）

真人基准（N08 + N02 两张互相印证）：
  右眉心  相对 (+0.20, 0.29)   面积 127-497 px   深浅比 0.17-0.42
  下巴左  相对 (-0.16, 0.73)   面积  68-440 px   深浅比 0.05-0.24
  左颊    相对 (-0.29, 0.33)   面积 513 px       深浅比 0.14
  右颊    相对 (+0.29, 0.35)   面积  15 px       (N01)

用法：
  python3 add_moles.py --in 图.png --out 结果.png
  python3 add_moles.py --in 图.png --out 结果.png --moles "brow:1,chin:1,cheek_l:1"
  python3 add_moles.py --in 图.png --out 结果.png --scale 1.2   # 痣更大
"""
from __future__ import annotations

import argparse
import os
import sys

import cv2
import numpy as np

# 真人基准：(相对x, 相对y, 相对面积系数, 深浅比)
# 面积系数 = 像素面积 / 脸宽²
# (锚点索引, 偏移x, 偏移y, 面积系数, 深浅比) —— 偏移单位 = 脸宽(两颊关键点距离)
# 真人实测（N01-N08 + 形象档案 10 张，锚点偏移在多张间高度一致）
MOLE_SPECS = {
    "brow":    (336,  0.020,  0.010, 0.0013, 0.81),  # 右眉心（主痣，8/10 命中）
    "chin":    (152, -0.300,  0.220, 0.0012, 0.79),  # 下巴左侧（5/10 命中，面积最大）
    "cheek_l": (327,  0.115, -0.075, 0.0009, 0.80),  # 左颊（9/10 命中）
    "cheek_r": (361,  0.018,  0.000, 0.0005, 0.85),  # 右颊（小）
}


def face_box(path):
    import mediapipe as mp
    from mediapipe.tasks.python import vision
    from mediapipe.tasks.python.core.base_options import BaseOptions

    lm = vision.FaceLandmarker.create_from_options(
        vision.FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=os.path.expanduser("~/.mediapipe/models/face_landmarker.task")),
            running_mode=vision.RunningMode.IMAGE, num_faces=1))
    img = cv2.imread(path)
    h, w = img.shape[:2]
    mpimg = mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    res = lm.detect(mpimg)
    if not res.face_landmarks:
        return None
    L = res.face_landmarks[0]
    xs = [p.x * w for p in L]
    ys = [p.y * h for p in L]
    return img, min(xs), max(xs), min(ys), max(ys)


def draw_mole(img, cx, cy, radius, depth_ratio):
    """画一颗柔和的痣：暗核 + 柔和边缘（避免死黑点）"""
    h, w = img.shape[:2]
    x0, y0 = int(cx - radius * 2.2), int(cy - radius * 2.2)
    x1, y1 = int(cx + radius * 2.2), int(cy + radius * 2.2)
    if x0 < 0 or y0 < 0 or x1 >= w or y1 >= h:
        return
    # 周围皮肤基色
    ring = img[max(0, y0):y1, max(0, x0):x1]
    if ring.size == 0:
        return
    skin = np.median(ring.reshape(-1, 3), axis=0)
    # 痣色：比皮肤暗 depth_ratio，并偏褐
    mole_col = skin * depth_ratio
    mole_col[2] = min(255, mole_col[2] * 1.15)   # B 通道略高 = 偏暖褐
    mole_col[0] = mole_col[0] * 0.92              # R 略低 = 偏褐

    yy, xx = np.mgrid[y0:y1, x0:x1]
    d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    # 核心实、边缘羽化
    alpha = np.clip(1.0 - (d / radius), 0, 1) ** 0.65
    alpha = alpha * (d <= radius * 1.9)
    region = img[y0:y1, x0:x1].astype(np.float32)
    out = region * (1 - alpha[..., None]) + np.array(mole_col, np.float32) * alpha[..., None]
    img[y0:y1, x0:x1] = np.clip(out, 0, 255).astype(np.uint8)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--moles", default="brow:1,chin:1", help="位置:数量，逗号分隔")
    ap.add_argument("--scale", type=float, default=0.75, help="痣大小倍率（真人 3-8px）")
    ap.add_argument("--depth", type=float, default=1.0, help="深浅倍率（1.0=真人实测 0.78-0.84；0.8=更浅）")
    args = ap.parse_args()

    fb = face_box(args.inp)
    if fb is None:
        print("未检出人脸"); return 1
    img, x0, x1, y0, y1 = fb
    fw = x1 - x0
    fh = y1 - y0

    # 关键点（像素坐标）+ 脸宽（两颊关键点 234/454 距离）
    import mediapipe as mp
    from mediapipe.tasks.python import vision
    from mediapipe.tasks.python.core.base_options import BaseOptions
    lm = vision.FaceLandmarker.create_from_options(
        vision.FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=os.path.expanduser("~/.mediapipe/models/face_landmarker.task")),
            running_mode=vision.RunningMode.IMAGE, num_faces=1))
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    res = lm.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb))
    L = res.face_landmarks[0]
    face_w = abs(L[454].x - L[234].x) * img.shape[1]

    for spec in args.moles.split(","):
        spec = spec.strip()
        if ":" in spec:
            name, cnt = spec.split(":")
            cnt = int(cnt)
        else:
            name, cnt = spec, 1
        if name not in MOLE_SPECS:
            print(f"未知位置 {name}"); continue
        anchor, dx, dy, area_coef, depth = MOLE_SPECS[name]
        ax, ay = L[anchor].x * img.shape[1], L[anchor].y * img.shape[0]
        cx = ax + dx * face_w
        cy = ay + dy * face_w
        radius = max(1.0, np.sqrt(area_coef * face_w * face_w) / 2 * args.scale)
        for i in range(cnt):
            jitter = 0 if i == 0 else (i * 0.012 * fw)
            draw_mole(img, cx + jitter, cy, radius, min(0.97, depth * args.depth))
        print(f"  ✓ {name} ×{cnt}  位置=({cx:.0f},{cy:.0f}) 半径={radius:.1f}px 深浅={depth*args.depth:.2f}")

    cv2.imwrite(args.out, img)
    print(f"[moles] 完成 -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
