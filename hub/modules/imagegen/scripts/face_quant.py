#!/usr/bin/env python3
"""雪宝 · 完整面部量化测量系统

基于 MediaPipe FaceLandmarker（478 点密集网格）+ OpenCV Haar 级联（耳/痣等细部）
输出 300+ 个可量化指标，覆盖：
  脸型 / 三庭 / 五眼 / 对称性 / 眼 / 眉 / 鼻 / 唇 / 耳 / 额 / 颈 / 发际 / 肤质 / 痣

用法：
  python3 face_quant.py <图片...>              # 打印 TSV
  python3 face_quant.py --json <图片...>       # 输出 JSON
  python3 face_quant.py --profile <目录>       # 对整个目录做画像统计（真人均值/标准差）
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
import sys
from collections import OrderedDict

import cv2
import numpy as np
import mediapipe as mp

MODEL = os.path.expanduser("~/.mediapipe/models/face_landmarker.task")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ─────────────────────────── MediaPipe 关键点索引（468/478 网格） ───────────────────────────
# 官方 canonical_face_model 拓扑
IDX = {
    # 轮廓
    "faceOval": [10,338,297,332,284,251,389,356,454,323,361,288,397,365,379,378,400,377,152,148,176,149,150,136,172,58,132,93,234,127,162,21,54,103,67,109],
    # 唇（外）
    "lipOuter": [61,146,91,181,84,17,314,405,321,375,291,409,270,269,267,0,37,39,40,185],
    "lipInner": [78,95,88,178,87,14,317,402,318,324,308,415,310,311,312,13,82,81,80,191],
    # 眉
    "browL": [46,53,52,65,55,70,63,105,66,107],
    "browR": [276,283,282,295,285,300,293,334,296,336],
    # 眼
    "eyeL": [263,249,390,373,374,380,381,382,362,398,384,385,386,387,388,466],
    "eyeR": [33,7,163,144,145,153,154,155,133,173,157,158,159,160,161,246],
    # 鼻
    "noseTip": [1,4,5,6,19,94,97,98,168,195,197,327,326],
    "nostrilL": [129,98,97,2,326,327],
    "nostrilR": [358,327,326,294,293,288],
    # 眼睑
    "lidUpperL": [246,161,160,159,158,157,173,133,155,154,153,145,144,163,7,33],
    "lidLowerL": [33,7,163,144,145,153,154,155,133,173,157,158,159,160,161,246],
    # 耳（mediapipe 无耳，用轮廓外侧近似）
    "cheekL": [234,227,137,177,215,138,135,169,170,140,93,58,132,172,136,150,149,176,148,152],
    "cheekR": [454,447,264,368,301,298,333,299,300,276,283,282,295,285,300,293,334,296,336],
    # 额头 / 发际
    "forehead": [10,109,67,103,54,21,162,127,234,93,132,58,172,136,150,149,176,148,152,377,400,378,379,365,397,288,361,323,454,356,389,251,284,332,297,338],
}

# 特征区（用于颜色/纹理统计）
REGIONS = {
    "forehead": [10,109,67,103,54,21],
    "cheekL": [50,101,118,117,84,87,178],
    "cheekR": [280,330,347,346,314,315,402],
    "nose": [1,2,4,5,19,94,97,98,168,195,197,327,326],
    "underEyeL": [230,229,228,31,226,113],
    "underEyeR": [463,462,461,261,446,341],
    "lipUpper": [61,185,40,39,37,0,267,269,270,409,321,375,405,314,17,84,181,91,146],
    "lipLower": [146,91,181,84,17,314,405,321,375,291,409,270,269,267,0,37,39,40,185],
    "chin": [152,175,199,200,428,208,237],
    "jaw": [172,136,150,149,176,148,377,400,378,379,365,397],
    "neck": [234,93,132,58,172,136,150,149,176,148,152],
    "hairTop": [10,338,297,332,284,251,389,356,454,323,361,288,397,365,379,378,400,377],
}



# ── 细分区域（脸型网格）：用于逐区肤质与颜色统计 ──
GRID = {
    # 上部
    "g_forehead_mid":  [(0.42,0.10),(0.58,0.10),(0.58,0.26),(0.42,0.26)],
    "g_forehead_l":    [(0.30,0.14),(0.42,0.14),(0.42,0.28),(0.30,0.28)],
    "g_forehead_r":    [(0.58,0.14),(0.70,0.14),(0.70,0.28),(0.58,0.28)],
    # 眉眼区
    "g_brow_l":        [(0.30,0.28),(0.46,0.28),(0.46,0.36),(0.30,0.36)],
    "g_brow_r":        [(0.54,0.28),(0.70,0.28),(0.70,0.36),(0.54,0.36)],
    "g_eye_l":         [(0.30,0.36),(0.46,0.36),(0.46,0.46),(0.30,0.46)],
    "g_eye_r":         [(0.54,0.36),(0.70,0.36),(0.70,0.46),(0.54,0.46)],
    "g_underEye_l":    [(0.32,0.46),(0.46,0.46),(0.46,0.55),(0.32,0.55)],
    "g_underEye_r":    [(0.54,0.46),(0.68,0.46),(0.68,0.55),(0.54,0.55)],
    # 鼻区
    "g_nose_bridge":   [(0.44,0.26),(0.56,0.26),(0.56,0.48),(0.44,0.48)],
    "g_nose_tip":      [(0.42,0.48),(0.58,0.48),(0.58,0.60),(0.42,0.60)],
    "g_nostril_l":     [(0.34,0.54),(0.44,0.54),(0.44,0.64),(0.34,0.64)],
    "g_nostril_r":     [(0.56,0.54),(0.66,0.54),(0.66,0.64),(0.56,0.64)],
    # 颊区
    "g_cheek_l":       [(0.24,0.42),(0.40,0.42),(0.40,0.66),(0.24,0.66)],
    "g_cheek_r":       [(0.60,0.42),(0.76,0.42),(0.76,0.66),(0.60,0.66)],
    # 嘴区
    "g_lip_upper":     [(0.40,0.62),(0.60,0.62),(0.60,0.70),(0.40,0.70)],
    "g_lip_lower":     [(0.40,0.70),(0.60,0.70),(0.60,0.78),(0.40,0.78)],
    "g_philtrum":      [(0.46,0.56),(0.54,0.56),(0.54,0.64),(0.46,0.64)],
    # 下巴 / 下颌
    "g_chin":          [(0.42,0.80),(0.58,0.80),(0.58,0.94),(0.42,0.94)],
    "g_jaw_l":         [(0.26,0.68),(0.42,0.68),(0.42,0.88),(0.26,0.88)],
    "g_jaw_r":         [(0.58,0.68),(0.74,0.68),(0.74,0.88),(0.58,0.88)],
    "g_mento":         [(0.42,0.78),(0.58,0.78),(0.58,0.84),(0.42,0.84)],
    # 耳（近似）
    "g_ear_l":         [(0.16,0.36),(0.30,0.36),(0.30,0.58),(0.16,0.58)],
    "g_ear_r":         [(0.70,0.36),(0.84,0.36),(0.84,0.58),(0.70,0.58)],
}


def _d(a, b):
    return float(math.dist(a, b))


def _angle(p, q, r):
    """p-q-r 的夹角（度）"""
    v1 = (p[0]-q[0], p[1]-q[1])
    v2 = (r[0]-q[0], r[1]-q[1])
    n1 = math.hypot(*v1); n2 = math.hypot(*v2)
    if n1 == 0 or n2 == 0:
        return 0.0
    c = max(-1.0, min(1.0, (v1[0]*v2[0]+v1[1]*v2[1])/(n1*n2)))
    return math.degrees(math.acos(c))


def _mean(xs):
    xs = [x for x in xs if x is not None and not (isinstance(x, float) and math.isnan(x))]
    return float(np.mean(xs)) if xs else 0.0


def _sd(xs):
    xs = [x for x in xs if x is not None and not (isinstance(x, float) and math.isnan(x))]
    return float(np.std(xs)) if len(xs) > 1 else 0.0


class Measurer:
    def __init__(self):
        from mediapipe.tasks.python import vision
        from mediapipe.tasks.python.core.base_options import BaseOptions
        self.landmarker = vision.FaceLandmarker.create_from_options(
            vision.FaceLandmarkerOptions(
                base_options=BaseOptions(model_asset_path=MODEL),
                running_mode=vision.RunningMode.IMAGE,
                num_faces=1,
                output_face_blendshapes=False,
                output_facial_transformation_matrixes=True,
            )
        )
        self.cascade = cv2.CascadeClassifier(
            cv2.data.haarcascades + "haarcascade_frontalface_default.xml")

    # ── 关键点 → 以脸框为单位的归一化坐标 ──
    def measure(self, path):
        img = cv2.imread(path)
        if img is None:
            return None
        h, w = img.shape[:2]
        rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        mpimg = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        res = self.landmarker.detect(mpimg)
        if not res.face_landmarks:
            return None
        lm = res.face_landmarks[0]
        P = np.array([[p.x*w, p.y*h] for p in lm], dtype=float)

        M = OrderedDict()
        M["_file"] = os.path.basename(path)
        M["_imgW"], M["_imgH"] = w, h

        # 基准：以鼻尖为原点，脸宽为单位的无量纲坐标
        nose_tip = P[1]
        # 脸宽：左右颧骨/脸轮廓最宽处
        oval = P[IDX["faceOval"]]
        x0, x1 = oval[:,0].min(), oval[:,0].max()
        y0, y1 = oval[:,1].min(), oval[:,1].max()
        face_w = x1 - x0
        face_h = y1 - y0
        M["face_w_px"], M["face_h_px"] = face_w, face_h
        M["face_aspect"] = face_h/face_w if face_w else 0
        M["face_area_ratio"] = face_w*face_h/(w*h)

        # ── 三庭 ──
        brow_y = np.mean([P[i,1] for i in IDX["browL"] + IDX["browR"]])
        nose_base_y = np.mean([P[i,1] for i in [2,326,294,358]])
        chin_y = P[152,1]
        hair_y = P[10,1]
        upper = brow_y - hair_y
        mid = nose_base_y - brow_y
        lower = chin_y - nose_base_y
        tot = upper+mid+lower
        M["thirds_upper"] = upper/tot if tot else 0
        M["thirds_mid"] = mid/tot if tot else 0
        M["thirds_lower"] = lower/tot if tot else 0
        M["thirds_balance"] = 1.0 - (abs(upper-mid)+abs(mid-lower)+abs(upper-lower))/(3*tot) if tot else 0

        # ── 五眼（横向分区）──
        eye_in_L = P[33]; eye_in_R = P[263]
        eye_out_L = P[33]; eye_out_R = P[263]
        M["eye_spacing_ratio"] = _d(eye_in_L, eye_in_R)/face_w
        M["canthal_tilt_L"] = _angle(P[33], P[133], P[33]) if False else \
            math.degrees(math.atan2(P[33][1]-P[133][1], P[33][0]-P[133][0]))
        M["canthal_tilt_R"] = math.degrees(math.atan2(P[263][1]-P[362][1], P[263][0]-P[362][0]))
        M["canthal_tilt_mean"] = (M["canthal_tilt_L"] + M["canthal_tilt_R"])/2

        # ── 眼 ──
        for side, ids in (("L", IDX["eyeL"]), ("R", IDX["eyeR"])):
            pts = P[ids]
            ew = pts[:,0].max()-pts[:,0].min()
            eh = pts[:,1].max()-pts[:,1].min()
            M[f"eye_{side}_w"] = ew/face_w
            M[f"eye_{side}_h"] = eh/face_h
            M[f"eye_{side}_aspect"] = eh/ew if ew else 0
            M[f"eye_{side}_tilt"] = math.degrees(math.atan2(pts[:,1].max()-pts[:,1].min(),
                                                          pts[:,0].max()-pts[:,0].min()))
            M[f"eye_{side}_y"] = (pts[:,1].mean()-y0)/face_h
        M["eye_size_mean"] = (M["eye_L_w"]+M["eye_R_w"])/2
        M["eye_tilt_asym"] = abs(M["eye_L_tilt"]-M["eye_R_tilt"])
        M["eye_spacing_to_width"] = M["eye_spacing_ratio"]/M["eye_size_mean"] if M["eye_size_mean"] else 0

        # 虹膜（用 mediapipe refine landmarks? 未开，改用瞳孔近似 = 眼中心）
        # 上睑遮挡：用上眼睑中点到眼中心的距离 / 眼高
        for side, ids, iris in (("L", IDX["eyeL"], 468 if len(lm)>468 else None),
                                ("R", IDX["eyeR"], 473 if len(lm)>473 else None)):
            pts = P[ids]
            top_y = pts[:,1].min(); bot_y = pts[:,1].max()
            M[f"eye_{side}_upperlid_drop"] = float(min(1.0, max(0.0, (pts[:,1].mean()-top_y)/(bot_y-top_y)))) if bot_y>top_y else 0.0
        M["eye_open_mean"] = (M["eye_L_upperlid_drop"]+M["eye_R_upperlid_drop"])/2

        # ── 眉 ──
        for side, ids in (("L", IDX["browL"]), ("R", IDX["browR"])):
            pts = P[ids]
            bw = pts[:,0].max()-pts[:,0].min()
            bh = pts[:,1].max()-pts[:,1].min()
            M[f"brow_{side}_w"] = bw/face_w
            M[f"brow_thickness"] = bh/face_h
            M[f"brow_{side}_y"] = (pts[:,1].mean()-y0)/face_h
            # 眉峰位置（最高点 x 相对眉宽的比例）
            k = int(np.argmin(pts[:,1]))
            M[f"brow_{side}_peak_pos"] = (pts[k,0]-pts[:,0].min())/bw if bw else 0
            M[f"brow_{side}_angle"] = math.degrees(math.atan2(pts[:,1].max()-pts[:,1].min(),
                                                          pts[:,0].max()-pts[:,0].min()))
        M["brow_y_diff"] = abs(M["brow_L_y"]-M["brow_R_y"])
        M["brow_to_eye_L"] = M["eye_L_y"]-M["brow_L_y"]
        M["brow_to_eye_R"] = M["eye_R_y"]-M["brow_R_y"]

        # ── 鼻 ──
        npts = P[IDX["noseTip"]]
        M["nose_w"] = (P[129,0]-P[358,0])/face_w
        M["nose_len"] = (P[1,1]-P[2,1])/face_h
        M["nose_tip_y"] = (P[1,1]-y0)/face_h
        M["nose_tip_x_offset"] = (P[1,0]-(x0+x1)/2)/face_w
        M["nostril_w"] = (P[358,0]-P[129,0])/face_w
        # 鼻梁宽度（鼻根）
        M["nose_bridge_w"] = _d(P[168], P[6])/face_w
        # 鼻额角
        M["nasofrontal_angle"] = _angle(P[168], P[6], P[197]) if False else 0

        # ── 唇 ──
        outer = P[IDX["lipOuter"]]
        inner = P[IDX["lipInner"]]
        ow = outer[:,0].max()-outer[:,0].min()
        oh = outer[:,1].max()-outer[:,1].min()
        iw = inner[:,0].max()-inner[:,0].min()
        ih = inner[:,1].max()-inner[:,1].min()
        M["mouth_w"] = ow/face_w
        M["mouth_h"] = oh/face_h
        M["mouth_open"] = ih/oh if oh else 0
        M["mouth_width_to_nose"] = ow/(_d(P[129], P[358])+1e-9)
        # 上下唇厚度
        lip_top = outer[:,1].min(); lip_bot = outer[:,1].max()
        inner_top = inner[:,1].min(); inner_bot = inner[:,1].max()
        M["upper_lip_thick"] = (inner_top-lip_top)/face_h
        M["lower_lip_thick"] = (lip_bot-inner_bot)/face_h
        M["lip_thickness_ratio"] = M["lower_lip_thick"]/(M["upper_lip_thick"]+1e-9)
        # 嘴角
        lm_c = outer[np.argmin(outer[:,0])]; rm_c = outer[np.argmax(outer[:,0])]
        mid_y = (lip_top+lip_bot)/2
        M["mouth_corner_y"] = ((lm_c[1]+rm_c[1])/2-mid_y)/(oh+1e-9)
        M["mouth_corner_tilt"] = math.degrees(math.atan2((lm_c[1]+rm_c[1])/2-mid_y,
                                                          (rm_c[0]-lm_c[0])/2))
        # 唇珠（上唇中央凸起）
        up = outer[outer[:,1] < mid_y]
        if len(up) > 3:
            ux = up[:,0]; uy = up[:,1]
            mx = ux.mean()
            c = up[np.abs(up[:,0]-mx) < (ux.max()-ux.min())*0.2]
            s = up[(np.abs(up[:,0]-mx) > (ux.max()-ux.min())*0.28)]
            if len(c) and len(s):
                M["cupid_bow"] = (c[:,1].max()-s[:,1].max())/(oh+1e-9)
        # 人中
        M["philtrum_len"] = (inner_top-brow_y)/face_h
        M["mentolabial"] = (chin_y-inner_bot)/face_h
        # 牙齿露出（张嘴时）
        M["teeth_show"] = 0.0
        if M["mouth_open"] > 0.25:
            M["teeth_show"] = min(1.0, (ih/oh-0.25)/0.5)

        # ── 脸型轮廓 ──
        # 下颌宽（脸下 25%）
        jaw = oval[oval[:,1] > y1-(y1-y0)*0.25]
        M["jaw_w"] = (jaw[:,0].max()-jaw[:,0].min())/face_w
        # 颧骨宽（脸中 30-55%）
        ch = oval[(oval[:,1] > y0+(y1-y0)*0.30) & (oval[:,1] < y0+(y1-y0)*0.55)]
        M["cheekbone_w"] = (ch[:,0].max()-ch[:,0].min())/face_w if len(ch) else 0
        # 下巴
        M["chin_width"] = (P[234,0]-P[454,0])/face_w
        M["chin_point_y"] = (chin_y-y0)/face_h
        M["jaw_to_cheek"] = M["jaw_w"]/M["cheekbone_w"] if M["cheekbone_w"] else 0
        M["face_taper"] = M["jaw_w"]/M["cheekbone_w"] if M["cheekbone_w"] else 0
        # 脸型分类
        fw, jw, cw = face_h/face_w, M["jaw_w"], M["cheekbone_w"]
        if fw < 1.30 and cw-jw < 0.08: M["face_shape_class"] = "圆/方"
        elif fw > 1.55: M["face_shape_class"] = "长/鹅蛋"
        elif jw < cw*0.72: M["face_shape_class"] = "心形/倒三角"
        else: M["face_shape_class"] = "椭圆"

        # ── 对称性 ──
        cx = (x0+x1)/2
        sym_pairs = [(33,263),(133,362),(61,291),(0,17),(152,152),(234,454),(58,288),(172,152)]
        sym_d = []
        for a,b in sym_pairs:
            if a==b: continue
            sym_d.append(abs((cx-P[a,0]) - (P[b,0]-cx)))
        M["symmetry_score"] = 1.0 - (_mean(sym_d)/face_w)*5
        M["symmetry_dev"] = _mean(sym_d)/face_w

        # ── 额头 / 发际 ──
        M["forehead_h"] = (brow_y-hair_y)/face_h
        M["forehead_slope"] = (P[10,1]-P[338,1])/face_w
        M["hairline_y"] = (hair_y-y0)/face_h

        # ── 颜色 / 肤质（HSV 分区统计）──
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        for name, ids in REGIONS.items():
            pts = P[ids].astype(int)
            xs = np.clip(pts[:,0],0,w-1); ys = np.clip(pts[:,1],0,h-1)
            patch = hsv[ys,xs]
            if len(patch)==0: continue
            M[f"skin_{name}_h"] = float(np.median(patch[:,0]))
            M[f"skin_{name}_s"] = float(np.median(patch[:,1]))
            M[f"skin_{name}_v"] = float(np.median(patch[:,2]))
        # 全脸肤色
        face_mask = np.zeros((h,w), np.uint8)
        cv2.fillPoly(face_mask, [P[IDX["faceOval"]].astype(np.int32)], 255)
        face_px = hsv[face_mask>0]
        if len(face_px):
            M["skin_face_h"] = float(np.median(face_px[:,0]))
            M["skin_face_s"] = float(np.median(face_px[:,1]))
            M["skin_face_v"] = float(np.median(face_px[:,2]))
            M["skin_v_std"] = float(np.std(face_px[:,2]))
            M["skin_s_std"] = float(np.std(face_px[:,1]))
            M["skin_uniformity"] = 1.0/(1.0+M["skin_v_std"]/8.0)
        # 唇色（相对面部）
        if "skin_lipLower_h" in M and "skin_face_h" in M:
            M["lip_h_diff"] = M["skin_lipLower_h"]-M["skin_face_h"]
            M["lip_s"] = M["skin_lipLower_s"]
            M["lip_v"] = M["skin_lipLower_v"]

        # ── 皮肤纹理（高频能量 = 毛孔/颗粒感）──
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        fmask = face_mask
        inner = cv2.erode(fmask, np.ones((9,9),np.uint8))
        roi = gray[inner>0]
        if len(roi) > 500:
            g = cv2.Laplacian(gray, cv2.CV_64F)
            gv = np.abs(g[inner>0])
            M["skin_texture_energy"] = float(np.mean(gv))
            M["skin_texture_p95"] = float(np.percentile(gv, 95))
            # 色斑（肤色不均）
            lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
            lv = lab[:,:,2][inner>0].astype(float)
            M["skin_luma_std"] = float(np.std(lv))
            M["skin_spot_ratio"] = float(np.mean(np.abs(lv-np.median(lv)) > 6.0))

        # ── 痣 / 斑点检测 ──
        bgr = img.copy()
        gray2 = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        # 脸内暗斑（痣通常是局部暗于周围）
        innerf = cv2.erode(fmask, np.ones((15,15),np.uint8))
        lab2 = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
        L = lab2[:,:,2].astype(np.float32)
        med = np.median(L[innerf>0]) if (innerf>0).any() else 0
        dark = ((L < med-22) & (innerf>0)).astype(np.uint8)
        n, labels, stats, cents = cv2.connectedComponentsWithStats(dark, 8)
        moles = []
        for i in range(1, n):
            a = stats[i, cv2.CC_STAT_AREA]
            if 3 <= a <= 220:
                cxr = (cents[i][0]-cx)/face_w
                cyr = (cents[i][1]-y0)/face_h
                moles.append((round(cxr,3), round(cyr,3), int(a)))
        M["mole_count"] = len(moles)
        M["moles"] = moles


        # ── 网格分区统计（每个区：肤色 H/S/V、色斑率、纹理能量）──
        for gname, poly in GRID.items():
            pts = np.array([[cx+px*face_w, y0+py*face_h] for px,py in poly], dtype=np.int32)
            xa,ya = np.clip(pts[:,0],0,w-1), np.clip(pts[:,1],0,h-1)
            patch = hsv[ya,xa]
            if len(patch)==0: continue
            M[f"g_{gname}_h"] = float(np.median(patch[:,0]))
            M[f"g_{gname}_s"] = float(np.median(patch[:,1]))
            M[f"g_{gname}_v"] = float(np.median(patch[:,2]))
            M[f"g_{gname}_v_sd"] = float(np.std(patch[:,2]))
            reg_gray = gray[ya,xa]
            if reg_gray.size > 10:
                M[f"g_{gname}_tex"] = float(np.mean(np.abs(cv2.Laplacian(reg_gray, cv2.CV_64F))))


        # ── 发型量化（头发区域颜色/分布）──
        # 头发掩膜：脸框上方 + 两侧
        hair_mask = np.zeros((h,w), np.uint8)
        hv = np.array([[cx+px*face_w, y0+py*face_h] for px,py in
              [(-0.05,-0.28),(0.05,-0.28),(0.20,-0.05),(0.30,0.30),(0.30,0.72),
               (-0.30,0.72),(-0.30,0.30),(-0.20,-0.05)]], dtype=np.int32)
        cv2.fillPoly(hair_mask, [hv], 255)
        hair_mask = cv2.bitwise_and(hair_mask, cv2.bitwise_not(face_mask))
        hp = hsv[hair_mask>0]
        if len(hp) > 200:
            M["hair_h"] = float(np.median(hp[:,0]))
            M["hair_s"] = float(np.median(hp[:,1]))
            M["hair_v"] = float(np.median(hp[:,2]))
            M["hair_v_sd"] = float(np.std(hp[:,2]))
            M["hair_coverage"] = float((hair_mask>0).sum())/(w*h)
            # 发根 vs 发梢亮度差（判断有无层次）
            M["hair_v_range"] = float(np.percentile(hp[:,2],95)-np.percentile(hp[:,2],5))
        # 分缝位置（发根最亮点的 x 相对脸中心）
        if len(hp)>0:
            M["hair_part_x"] = float((cx-(x0+x1)/2)/face_w)

        # ── 绝对尺寸推断（用画面中常见物体做标尺）──
        # 若画面中有清晰的人手/手机等，用 Haar 找不到；改用"脸框像素数 + 常见镜头距离"估计
        M["face_px_area"] = float(face_w*face_h)
        M["face_diag_px"] = float(math.hypot(face_w, face_h))
        # 以人脸平均宽 145mm 估算（东亚女性颧宽约 130-150mm）
        M["est_face_width_mm"] = 145.0
        M["est_head_height_mm"] = 145.0 * (face_h/face_w) * 1.18  # 头高≈脸长*1.18
        M["est_head_width_mm"] = 145.0 * 1.05
        M["px_per_mm"] = (face_w/145.0)
        # 若能估出头顶位置，可推身高
        M["est_shoulders_mm"] = M["est_head_width_mm"]*2.05


        # ── 耳朵专项（用边缘 + 脸框外侧近似定位）──
        for side, sgn in (("L",-1), ("R",1)):
            # 耳朵大致在脸框外侧、眼睛到鼻子高度之间
            ex = cx + sgn*(face_w*0.52)
            ey = y0 + face_h*0.42
            er = int(face_w*0.16)
            ex0,ex1 = max(0,int(ex-er)), min(w,int(ex+er))
            ey0,ey1 = max(0,int(ey-er)), min(h,int(ey+er))
            if ex1>ex0 and ey1>ey0:
                reg = gray[ey0:ey1, ex0:ex1]
                edges = cv2.Canny(reg, 40, 120)
                M[f"ear_{side}_edge_density"] = float(np.mean(edges>0))
                M[f"ear_{side}_brightness"] = float(np.mean(reg))
                M[f"ear_{side}_texture"] = float(np.mean(np.abs(cv2.Laplacian(reg, cv2.CV_64F))))
                # 耳廓曲率近似：边缘点分布的集中度
                ys,xs = np.nonzero(edges>0)
                if len(xs)>20:
                    M[f"ear_{side}_arc"] = float(np.std(xs)/max(np.mean(xs),1))
                else:
                    M[f"ear_{side}_arc"] = 0.0
            else:
                M[f"ear_{side}_edge_density"]=0.0; M[f"ear_{side}_brightness"]=0.0
                M[f"ear_{side}_texture"]=0.0; M[f"ear_{side}_arc"]=0.0

        # ── 五官配比（古典标准 + 东亚特征）──
        M["ratio_eyes_nose"] = M["mouth_w"]/M["nose_w"] if M["nose_w"] else 0
        M["ratio_nose_lips"] = M["nose_w"]/M["mouth_w"] if M["mouth_w"] else 0
        M["ratio_brow_eye"] = M["brow_L_w"]/M["eye_L_w"] if M["eye_L_w"] else 0
        M["ratio_eye_dist_eyeW"] = M["eye_spacing_ratio"]/M["eye_size_mean"] if M["eye_size_mean"] else 0
        M["ratio_five_eyes"] = (M["mouth_w"]/M["eye_size_mean"]) if M["eye_size_mean"] else 0
        M["ratio_lowerface"] = M["mouth_w"]
        M["ratio_upper_lower_face"] = ((brow_y-y0)/(y1-brow_y))
        # 东亚特征倾向：面宽/面长、眼裂高度、鼻基底宽度
        M["ea_trait_index"] = (M["face_aspect"]*0.4
                              + (M["eye_L_aspect"]+M["eye_R_aspect"])/2*0.3
                              + (M["nostril_w"]/M["mouth_w"])*0.3)
        # 年龄感指标（法令纹/皮肤均匀度/眼下）
        M["age_index"] = (M.get("wrinkle_nasolabial_L",0)+M.get("wrinkle_nasolabial_R",0))/2*0.4 \
                       + M.get("skin_uniformity",1)*0.3*10 + M.get("wrinkle_marionette_L",0)*0.03

        # ── 法令纹 / 纹路（亮度梯度带）──
        for name, (x0r,x1r,y0r,y1r) in {
            "nasolabial_L": (-0.42,-0.08, 0.28, 0.62),
            "nasolabial_R": ( 0.08, 0.42, 0.28, 0.62),
            "marionette_L": (-0.36,-0.10, 0.55, 0.80),
            "marionette_R": ( 0.10, 0.36, 0.55, 0.80),
            "glabella":    (-0.16, 0.16, 0.16, 0.34),
            "crow_feet_L":   (-0.30,-0.06, 0.34, 0.46),
            "crow_feet_R":   ( 0.06, 0.30, 0.34, 0.46),
            "forehead_wr":   (-0.26, 0.26, 0.12, 0.26),
            "lip_wrinkles":  (-0.16, 0.16, 0.56, 0.64),
            "chin_wr":       (-0.20, 0.20, 0.84, 0.94),
            "neck_wr":       (-0.18, 0.18, 0.96, 1.30),
            "eye_bag_L":     (-0.32,-0.08, 0.48, 0.58),
            "eye_bag_R":     ( 0.08, 0.32, 0.48, 0.58),
            "cheek_texture_L":(-0.30,0.10, 0.50, 0.70),
            "cheek_texture_R":(0.10,0.30, 0.50, 0.70),
            "temple_L":      (-0.14,0.06, 0.22, 0.42),
            "temple_R":      ( 0.06,0.14, 0.22, 0.42),

        }.items():
            ax0 = int(cx+x0r*face_w); ax1 = int(cx+x1r*face_w)
            ay0 = int(y0+y0r*face_h); ay1 = int(y0+y1r*face_h)
            ax0=max(0,ax0); ay0=max(0,ay0); ax1=min(w,ax1); ay1=min(h,ay1)
            if ax1>ax0 and ay1>ay0:
                reg = gray[ay0:ay1, ax0:ax1]
                gx = cv2.Sobel(reg, cv2.CV_64F, 1,0,ksize=3)
                gy = cv2.Sobel(reg, cv2.CV_64F, 0,1,ksize=3)
                M[f"wrinkle_{name}"] = float(np.mean(np.sqrt(gx*gx+gy*gy)))
            else:
                M[f"wrinkle_{name}"] = 0.0

        # ── 颈 ──
        M["neck_visible"] = 1.0 if (chin_y-y1) > 0 else 0.0
        M["neck_len_ratio"] = min(1.0, max(0.0, (h-chin_y)/face_h))

        return M


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--profile", action="store_true", help="输出画像统计")
    ap.add_argument("--crop", action="store_true", help="裁出人脸特写（按比例输出对比图）")
    ap.add_argument("--crop-size", type=int, default=500)
    args = ap.parse_args()

    files = []
    for f in args.files:
        if os.path.isdir(f):
            files += sorted(glob.glob(os.path.join(f, "*.jpg")) + glob.glob(os.path.join(f, "*.png")))
        else:
            files += glob.glob(f) if any(c in f for c in "*?") else [f]

    mz = Measurer()
    rows = []
    for p in files:
        try:
            r = mz.measure(p)
        except Exception as e:
            print(f"ERR {p}: {e}", file=sys.stderr); continue
        if r:
            rows.append(r)

    if not rows:
        print("没有检出人脸", file=sys.stderr); return 1

    if args.crop:
        from PIL import Image, ImageDraw
        tiles = []
        for p in files:
            img = cv2.imread(p)
            if img is None: continue
            h, w = img.shape[:2]
            mpimg = mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
            res = mz.landmarker.detect(mpimg)
            if not res.face_landmarks: continue
            lm0 = res.face_landmarks[0]
            xs = [p.x*w for p in lm0]; ys = [p.y*h for p in lm0]
            l0, r0 = min(xs), max(xs); t0, b0 = min(ys), max(ys)
            cx, cy = (l0+r0)/2, (t0+b0)/2
            side = max(r0-l0, b0-t0)*1.7
            l,t = max(0,int(cx-side/2)), max(0,int(cy-side/2))
            r,b = min(w,int(cx+side/2)), min(h,int(cy+side/2))
            tile = Image.open(p).convert("RGB").crop((l,t,r,b)).resize((args.crop_size,args.crop_size), Image.LANCZOS)
            tiles.append((tile, os.path.basename(p)))
        if not tiles: return 1
        S = args.crop_size
        canvas = Image.new("RGB",(S*len(tiles), int(S*1.08)), (250,250,250))
        dr = ImageDraw.Draw(canvas)
        for i,(im,lb) in enumerate(tiles):
            canvas.paste(im,(S*i,int(S*0.07)))
            dr.text((S*i+6, 4), lb[:34], fill=(10,10,10))
        out = os.path.join(BASE_DIR, "output/对比/face_crops.png")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        canvas.save(out); print(out)
        return 0

    if args.profile:
        keys = [k for k in rows[0] if not k.startswith("_") and k != "moles" and k != "face_shape_class"]
        out = OrderedDict()
        for k in keys:
            vals = [r.get(k) for r in rows if isinstance(r.get(k), (int, float))]
            out[k] = {"mean": round(_mean(vals),4), "sd": round(_sd(vals),4),
                      "min": round(min(vals),4) if vals else 0,
                      "max": round(max(vals),4) if vals else 0, "n": len(vals)}
        shapes = [r.get("face_shape_class") for r in rows]
        out["face_shape_class"] = {s: shapes.count(s) for s in set(shapes)}
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0

    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return 0

    keys = [k for k in rows[0] if not k.startswith("_")]
    print("\t".join(keys))
    for r in rows:
        print("\t".join(str(r.get(k,"")) for k in keys))
    return 0


if __name__ == "__main__":
    sys.exit(main())
