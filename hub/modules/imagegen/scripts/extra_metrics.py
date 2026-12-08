#!/usr/bin/env python3
"""补充精确指标：下颌角角度 / 下巴形状 / 嘴角外扩 / 发丝波浪度"""
import os, sys, math, glob, json
import cv2, numpy as np, mediapipe as mp
from mediapipe.tasks.python import vision
from mediapipe.tasks.python.core.base_options import BaseOptions

MODEL = os.path.expanduser("~/.mediapipe/models/face_landmarker.task")
lm = vision.FaceLandmarker.create_from_options(
    vision.FaceLandmarkerOptions(base_options=BaseOptions(model_asset_path=MODEL),
                                  running_mode=vision.RunningMode.IMAGE, num_faces=1))

OVAL=[10,338,297,332,284,251,389,356,454,323,361,288,397,365,379,378,400,377,152,148,176,149,150,136,172,58,132,93,234,127,162,21,54,103,67,109]
LIP_OUT=[61,146,91,181,84,17,314,405,321,375,291,409,270,269,267,0,37,39,40,185]

def ang(p,q,r):
    v1=(p[0]-q[0],p[1]-q[1]); v2=(r[0]-q[0],r[1]-q[1])
    n1=math.hypot(*v1); n2=math.hypot(*v2)
    if n1==0 or n2==0: return 0.0
    c=max(-1,min(1,(v1[0]*v2[0]+v1[1]*v2[1])/(n1*n2)))
    return math.degrees(math.acos(c))

def measure(path):
    img=cv2.imread(path)
    if img is None: return None
    h,w=img.shape[:2]
    mpimg=mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(img,cv2.COLOR_BGR2RGB))
    res=lm.detect(mpimg)
    if not res.face_landmarks: return None
    L=res.face_landmarks[0]
    P=np.array([[p.x*w,p.y*h] for p in L], float)
    xs=[p.x*w for p in L]; ys=[p.y*h for p in L]
    x0,x1,y0,y1=min(xs),max(xs),min(ys),max(ys)
    # ⭐ 脸宽用两颊关键点(234/454)距离，比 min/max 稳（头发会干扰 min/max）
    fw=abs(L[454].x-L[234].x)*w
    fh=max(y1-y0, fw*1.15)
    M={"file":os.path.basename(path), "face_w_key":round(fw,1)}
    # ---- 下颌角角度（左右）----
    for side,(jl,jr,chin) in {"L":(172,234,152),"R":(397,454,152)}.items():
        try:
            M[f"jaw_angle_{side}"]=round(ang(P[jl],P[jr],P[chin]),1)
        except: pass
    # 下颌宽度 vs 颧骨宽度
    jaw=[P[i] for i in OVAL if P[i,1] > y1-fh*0.28]
    chk=[P[i] for i in OVAL if y0+fh*0.30 < P[i,1] < y0+fh*0.55]
    if jaw and chk:
        M["jaw_w"]=round((max(p[0] for p in jaw)-min(p[0] for p in jaw))/fw,4)
        M["cheek_w"]=round((max(p[0] for p in chk)-min(p[0] for p in chk))/fw,4)
        M["jaw_over_cheek"]=round(M["jaw_w"]/M["cheek_w"],4)
    # 下巴：用 faceContour 的真实下颌轮廓点（更准，不受脸框影响）
    chin_region=[]
    for i in range(len(P)):
        # MediaPipe faceContour 是第 36-311 号点的子集，用轮廓下半部分
        pass
    # 用 face_oval 中接近底部的点 + 152(下巴尖) 附近邻域
    bottom = sorted(OVAL, key=lambda i: -P[i,1])[:10]
    chin_region=[P[i] for i in bottom]
    if chin_region:
        cxs=[p[0] for p in chin_region]
        M["chin_w"]=round((max(cxs)-min(cxs))/fw,4)
        M["chin_w_over_face"]=round(M["chin_w"],4)
        # 底部曲率：拟合圆
        pts=np.array(chin_region)
        try:
            A=np.c_[2*pts[:,0],2*pts[:,1],np.ones(len(pts))]
            b=(pts**2).sum(axis=1)
            sol=np.linalg.lstsq(A,b,rcond=None)[0]
            cx,cy=sol[0],sol[1]; r=math.sqrt(max(sol[2]+cx*cx+cy*cy,0))
            M["chin_roundness"]=round(r/fw,4)   # 越大越圆
        except: pass
    # 下巴尖度：轮廓最低点到两侧的距离比
    low=min((P[i] for i in OVAL), key=lambda p:p[1])
    M["chin_y_rel"]=round((low[1]-y0)/fh,4)
    # ---- 嘴角：外扩方向与上扬角 ----
    lip=[P[i] for i in LIP_OUT]
    l=min(lip,key=lambda p:p[0]); r=max(lip,key=lambda p:p[0])
    mx=(l[0]+r[0])/2; my=(l[1]+r[1])/2
    M["mouth_corner_y"]=round(((l[1]+r[1])/2 - np.mean([p[1] for p in lip]))/(np.max([p[1] for p in lip])-np.min([p[1] for p in lip])+1e-9),4)
    M["mouth_width"]=round((r[0]-l[0])/fw,4)
    # 嘴角切线角：嘴角处唇线的走向
    M["corner_angle_L"]=round(ang(l, P[91], P[61]),1)
    M["corner_angle_R"]=round(ang(r, P[405], P[314]),1)
    # 嘴角是否超出脸颊连线
    M["mouth_over_face"]=round(M["mouth_width"],4)
    # ---- 发丝波浪度：头发区域的边缘起伏 ----
    gray=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)
    # 头发掩膜：脸框外侧
    hm=np.zeros((h,w),np.uint8)
    pts=np.array([[x0-fw*0.35,y0-fh*0.25],[x1+fw*0.35,y0-fh*0.25],
                  [x1+fw*0.45,y1+fh*0.6],[x0-fw*0.45,y1+fh*0.6]],np.int32)
    cv2.fillPoly(hm,[pts.reshape(-1,1,2)],255)
    face_m=np.zeros((h,w),np.uint8)
    cv2.fillPoly(face_m,[np.array(OVAL,np.int32).reshape(-1,1,2)],255)
    hm=cv2.bitwise_and(hm,255-face_m)
    # 发丝走向：Sobel 方向直方图
    gx=cv2.Sobel(gray,cv2.CV_32F,1,0,ksize=5); gy=cv2.Sobel(gray,cv2.CV_32F,0,1,ksize=5)
    mag=np.sqrt(gx*gx+gy*gy); direc=np.arctan2(gy,gx)
    sel=mag>60
    if sel.sum()>1000:
        dirs=direc[sel]; mags=mag[sel]
        # 方向方差越小 = 越顺直；越大 = 越卷
        M["hair_dir_variance"]=round(float(np.var(dirs)),4)
        M["hair_curl"]=round(float(np.std(dirs))/math.pi,4)
    # 头发轮廓起伏（脸颊外缘的波浪）：取脸左右外侧轮廓的 y 序列二阶差
    for side,idxs in {"L":[234,227,137,177,215,138,135,169,170,140],
                      "R":[454,447,264,368,301,298,333,299,300,276]}.items():
        ys=[P[i,1] for i in idxs]
        if len(ys)>4:
            d2=[ys[i-1]-2*ys[i]+ys[i+1] for i in range(1,len(ys)-1)]
            M[f"hair_edge_wave_{side}"]=round(float(np.std(d2))/fh,5)
    return M

files=[]
for a in sys.argv[1:]:
    files += sorted(glob.glob(a)) if any(c in a for c in "*?") else [a]
for p in files:
    m=measure(p)
    if m: print(json.dumps(m,ensure_ascii=False))
