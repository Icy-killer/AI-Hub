#!/usr/bin/env python3
"""扫描所有素材的耳朵可见度 + 提取耳型参数"""
import cv2, numpy as np, mediapipe as mp, os, glob, sys, json
from mediapipe.tasks.python import vision
from mediapipe.tasks.python.core.base_options import BaseOptions

B = os.path.dirname(os.path.abspath(__file__))
lm = vision.FaceLandmarker.create_from_options(
    vision.FaceLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=os.path.expanduser("~/.mediapipe/models/face_landmarker.task")),
        running_mode=vision.RunningMode.IMAGE, num_faces=1))

EAR = {"人物右耳": [234, 227, 137, 177, 215, 138, 135, 169, 170, 140, 127],
       "人物左耳": [454, 447, 264, 368, 301, 298, 333, 299, 300, 276, 356]}


def skin_ratio(patch):
    b, g, r = patch[:, :, 0].astype(int), patch[:, :, 1].astype(int), patch[:, :, 2].astype(int)
    m = ((r > 90) & (g > 38) & (b > 18) & ((r - np.maximum(g, b)) > 14) & (np.abs(r - g) > 12))
    return float(m.mean())


def scan(path):
    img = cv2.imread(path)
    if img is None:
        return None
    h, w = img.shape[:2]
    r = lm.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(img, cv2.COLOR_BGR2RGB)))
    if not r.face_landmarks:
        return None
    L = r.face_landmarks[0]
    xs = [q.x * w for q in L]
    fw = max(xs) - min(xs)
    out = {"file": os.path.basename(path), "face_w": fw}
    for nm, idxs in EAR.items():
        pts = [(L[i].x * w, L[i].y * h) for i in idxs]
        cx = sum(p[0] for p in pts) / len(pts)
        cy = sum(p[1] for p in pts) / len(pts)
        side = 1 if "右" in nm else -1
        ex = cx + side * fw * 0.105
        R = int(fw * 0.075)
        x0, y0 = int(max(0, ex - R)), int(max(0, cy - R))
        x1, y1 = int(min(w, ex + R)), int(min(h, cy + R))
        if x1 <= x0 or y1 <= y0:
            continue
        patch = img[y0:y1, x0:x1]
        if patch.size == 0:
            continue
        sr = skin_ratio(patch)
        out[nm] = {"skin": round(sr, 3),
                   "vis": round(sr, 3),
                   "pos": (round(ex / fw, 3), round(cy / fw, 3)),
                   "h_over_fw": round((y1 - y0) / fw, 3)}
    return out


if __name__ == "__main__":
    files = []
    for a in sys.argv[1:]:
        files += sorted(glob.glob(a)) if any(c in a for c in "*?") else [a]
    for p in files:
        try:
            m = scan(p)
        except Exception as e:
            continue
        if not m:
            continue
        vis = [m[k]["vis"] for k in EAR if k in m]
        if vis and max(vis) > 0.40:
            print(f"✓ {m['file']:<44} " + "  ".join(
                f"{k}:vis={m[k]['vis']:.2f} h/fw={m[k]['h_over_fw']:.3f} pos={m[k]['pos']}" for k in EAR if k in m))
