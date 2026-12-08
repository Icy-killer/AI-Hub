#!/usr/bin/env python3
"""三庭精确测量：用解剖关键点，不用发际线估算

上庭 = 眉峰(105/334) → 眼(上睑 159/386)
中庭 = 眼(下睑 145/374) → 鼻底(2)
下庭 = 鼻底(2) → 下巴(152)
脸宽 = 两颊(234/454)
"""
import cv2, numpy as np, mediapipe as mp, os, sys, glob, json
from mediapipe.tasks.python import vision
from mediapipe.tasks.python.core.base_options import BaseOptions

lm = vision.FaceLandmarker.create_from_options(
    vision.FaceLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=os.path.expanduser("~/.mediapipe/models/face_landmarker.task")),
        running_mode=vision.RunningMode.IMAGE, num_faces=1))

def measure(path):
    img = cv2.imread(path)
    if img is None: return None
    h, w = img.shape[:2]
    r = lm.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(img, cv2.COLOR_BGR2RGB)))
    if not r.face_landmarks: return None
    L = r.face_landmarks[0]
    P = np.array([[q.x*w, q.y*h] for q in L], float)
    fw = abs(L[454].x - L[234].x) * w
    brow = (L[105].y + L[334].y) / 2 * h
    eye  = (L[159].y + L[386].y) / 2 * h     # 上睑
    low  = (L[145].y + L[374].y) / 2 * h     # 下睑
    nose = L[2].y * h                        # 鼻底
    chin = L[152].y * h
    up = (eye - brow) / fw
    mid = (nose - low) / fw
    low_ = (chin - nose) / fw
    tot = up + mid + low_
    return {"file": os.path.basename(path),
            "upper": round(up, 4), "mid": round(mid, 4), "lower": round(low_, 4),
            "mid_ratio": round(mid/tot, 4), "lower_ratio": round(low_/tot, 4),
            "face_w_h": round(fw/(chin-brow), 4),
            "mouth_w": round((P[291][0]-P[61][0])/fw, 4)}

if __name__ == "__main__":
    files = []
    for a in sys.argv[1:]:
        files += sorted(glob.glob(a)) if any(c in a for c in "*?") else [a]
    for p in files:
        m = measure(p)
        if m: print(json.dumps(m, ensure_ascii=False))
