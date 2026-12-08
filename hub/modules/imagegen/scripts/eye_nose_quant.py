#!/usr/bin/env python3
"""眼皮（双眼皮/单眼皮）+ 鼻子比例量化"""
import os, sys, math, glob, json
import cv2, numpy as np, mediapipe as mp
from mediapipe.tasks.python import vision
from mediapipe.tasks.python.core.base_options import BaseOptions

MODEL = os.path.expanduser("~/.mediapipe/models/face_landmarker.task")
lm = vision.FaceLandmarker.create_from_options(
    vision.FaceLandmarkerOptions(base_options=BaseOptions(model_asset_path=MODEL),
                                  running_mode=vision.RunningMode.IMAGE, num_faces=1))
# 眼睛轮廓 16 点（每眼）
EYE_L = [33,7,163,144,145,153,154,155,133,173,157,158,159,160,161,246]
EYE_R = [362,382,381,380,374,373,390,249,263,466,388,387,386,385,387,398]
# 鼻：鼻梁/鼻头/鼻翼/鼻孔
NOSE_TIP=1; NOSE_BOT=2; NOSE_L=98; NOSE_R=327; NOSE_BRIDGE=168; NOSE_BOT_R=97
ALAR_L=129; ALAR_R=358; ALAR_TOP_L=49; ALAR_TOP_R=279
# 眉
BROW_L=[70,63,105,66,107]; BROW_R=[300,293,334,296,336]

def measure(path):
    img=cv2.imread(path)
    if img is None: return None
    h,w=img.shape[:2]
    mpimg=mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(img,cv2.COLOR_BGR2RGB))
    res=lm.detect(mpimg)
    if not res.face_landmarks: return None
    L=res.face_landmarks[0]
    P=np.array([[p.x*w,p.y*h] for p in L],float)
    xs=[p.x*w for p in L]; ys=[p.y*h for p in L]
    x0,x1,y0,y1=min(xs),max(xs),min(ys),max(ys)
    fw=x1-x0; fh=y1-y0
    M={"file":os.path.basename(path)}
    gray=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)

    def eye_metrics(tag, idxs, side):
        pts=P[idxs]
        ew=pts[:,0].max()-pts[:,0].min(); eh=pts[:,1].max()-pts[:,1].min()
        # 上睑：上眼睑线（index 1-4, 6-8 区域）vs 下睑
        # MediaPipe 眼轮廓：0=外眦,1=上睑中,2=上睑内,3=内眦,4=下睑内,5=下睑中,6=下睑外,7=外眦上
        top=[pts[1][1],pts[2][1],pts[7][1]]
        bot=[pts[4][1],pts[5][1],pts[6][1]]
        top_y=min(top); bot_y=max(bot)
        iris_y=P[468][1] if 468 < len(P) else (top_y+bot_y)/2
        # 虹膜被上睑遮挡比例 = (上睑下缘 - 虹膜上缘)/虹膜直径
        M[f"eye_{side}_w"]=round(ew/fw,4)
        M[f"eye_{side}_h"]=round(eh/fw,4)
        M[f"eye_{side}_aspect"]=round(eh/ew,4) if ew>0 else 0
        # 眼裂垂直位置（相对脸高）
        M[f"eye_{side}_y"]=round(((top_y+bot_y)/2-y0)/fh,4)
        # 双眼皮褶皱：在上睑上方 2-8% 脸高处找一条水平暗带
        cy=int((top_y+bot_y)/2)
        halfw=int(ew*0.35)
        cxx=int(pts[1][0])
        band=gray[max(0,cy-int(ew*0.30)):cy-int(ew*0.06), max(0,cxx-halfw):min(w,cxx+halfw)]
        if band.size>20:
            rowmean=band.mean(axis=1)
            # 找梯度峰（双眼皮褶 = 一条暗线）
            grad=np.abs(np.diff(rowmean))
            M[f"crease_{side}_grad"]=round(float(grad.max()),2)
            M[f"crease_{side}_depth"]=round(float(rowmean.min()),1)
            M[f"crease_{side}_relpos"]=round(float(np.argmax(grad))/max(band.shape[0],1),3)
        # 上睑下垂（遮蔽虹膜比例）
        M[f"upperlid_cover_{side}"]=round(float((iris_y-top_y)/max(bot_y-top_y,1e-9)),4)

    eye_metrics("L", EYE_L, "L")
    eye_metrics("R", EYE_R, "R")

    # 鼻
    tip=P[NOSE_TIP]; bot=P[NOSE_BOT]
    alar_l=P[ALAR_L]; alar_r=P[ALAR_R]
    nose_w=alar_r[0]-alar_l[0]
    nose_len=bot[1]-tip[1]
    M["nose_width"]=round(nose_w/fw,4)
    M["nose_len"]=round(nose_len/fh,4)
    M["nose_w_over_len"]=round(nose_w/nose_len,4) if nose_len>0 else 0
    M["nose_tip_y"]=round((tip[1]-y0)/fh,4)
    M["nose_tip_x_off"]=round((tip[0]-(x0+x1)/2)/fw,4)
    # 鼻头宽度/鼻宽
    M["nose_tip_w"]=round((max(tip[0],P[98][0]) - min(tip[0],P[327][0]))/fw,4)
    # 鼻梁宽（鼻根到鼻头的距离）
    M["nose_bridge_len"]=round((tip[1]-P[NOSE_BRIDGE][1])/fh,4)
    # 鼻翼间距/眼间距
    M["alar_over_eyedist"]=round(nose_w/(P[EYE_L][1][0]-P[EYE_R][1][0]) if False else nose_w/(P[33][0]-P[362][0]),4)
    # 鼻长/脸高
    M["nose_len_over_faceh"]=round(nose_len/fh,4)
    return M

files=[]
for a in sys.argv[1:]:
    files += sorted(glob.glob(a)) if any(c in a for c in "*?") else [a]
for p in files:
    m=measure(p)
    if m: print(json.dumps(m,ensure_ascii=False))
