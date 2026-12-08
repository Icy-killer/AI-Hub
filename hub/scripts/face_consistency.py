#!/usr/bin/env python3
"""★ 出图一致性比对（截图重叠 + 像素差 + 人脸相似度）

用户诉求：「一定要出图和标准人物一致的图片，这部分至少迭代 10 次才行，
每次做出来图片后你自己截图重叠比对一下」

用法：
  .venv/bin/python hub/scripts/face_consistency.py --ref <母版图> --cand <生成图> [--out /tmp/cmp.png]
  .venv/bin/python hub/scripts/face_consistency.py --ref <母版图> --dir /tmp/iter_out/   # 批量比对

产出：
  1. 重叠图（母版半透明叠在生成图上，偏移对齐后的最佳叠加）
  2. 像素差热力图
  3. 数值指标：整体 SSIM-like 相关、人脸区域相似度、差分占比
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

import numpy as np  # noqa: E402  ★ SFace 参考坐标要用

try:
    import numpy as np
except Exception:      # noqa: BLE001
    np = None

# ★ 人脸检测（OpenCV YuNet，官方 ONNX）
_YUNET = None
# ★ 脚本在 hub/scripts/ → 项目根是 parents[2]
_YUNET_PATH = (Path(__file__).resolve().parents[2] / "assets" / "face_models"
               / "face_detection_yunet_2023mar.onnx")


def _yunet():
    """★ 懒加载 YuNet 人脸检测器。"""
    global _YUNET
    if _YUNET is not None:
        return _YUNET
    if not _YUNET_PATH.exists():
        return None
    try:
        import cv2  # noqa: F401
        d = cv2.FaceDetectorYN.create(str(_YUNET_PATH), "", (320, 320), 0.6, 0.3, 5000)
        _YUNET = d
    except Exception:
        _YUNET = False   # 标记为不可用
    return _YUNET or None


# ★★ 感知相似度：OpenCV FaceRecognizerSF（SFace）
#   —— 余弦相似度，回答的是「**是不是同一个人**」，而不是「像素像不像」。
#   ★ 业界经验值：同一人不同照片通常 0.30~0.60；不同人 < 0.20。
_SFACE = None
_SFACE_PATH = (Path(__file__).resolve().parents[2] / "assets" / "face_models"
               / "face_recognition_sface_2021dec.onnx")
# ★ SFace 的 5 点参考坐标（112x112）
_SFACE_REF = np.array([[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366],
                        [41.5493, 92.3655], [70.7299, 92.2041]], dtype=np.float32)


def _sface():
    """★ 懒加载 SFace 人脸识别器。"""
    global _SFACE
    if _SFACE is not None:
        return _SFACE
    if not _SFACE_PATH.exists():
        return None
    try:
        import cv2
        # ★ OpenCV 5.x 的 create() 签名要求 backend_id 是**整数**
        #   （4.x 可以传字符串 "SFace"，5.x 会报 Bad argument）
        # ★★ OpenCV 5.1 **移除了 cv2.dnn.DNN_BACKEND_ONNX** 常量
        #   → 用它构造会抛 AttributeError（不是 TypeError！）
        #   → 原来的 except TypeError 接不住 → 整个创建失败 → 感知指标永远 None。
        # ✓ 改成：先试两参构造（各版本都支持），失败再退回带 backend 的形式。
        try:
            _SFACE = cv2.FaceRecognizerSF.create(str(_SFACE_PATH), "")
        except Exception:
            try:
                _SFACE = cv2.FaceRecognizerSF.create(
                    str(_SFACE_PATH), "", "SFace")
            except Exception:
                _SFACE = False
    except Exception:
        _SFACE = False
    return _SFACE or None


def _sface_embedding(path: Path):
    """返回 SFace 特征向量（128 维 L2 归一化），失败返回 None。"""
    rec = _sface()
    if not rec:
        return None
    try:
        import cv2
        img = cv2.imread(str(path))
        if img is None:
            return None
        h, w = img.shape[:2]
        det = _yunet()
        if not det:
            return None
        det.setInputSize((w, h))
        _, faces = det.detect(img)
        if faces is None or len(faces) == 0:
            return None
        # ★★ OpenCV 5.1 的 FaceRecognizerSF.alignCrop 只接受 YuNet 的
        #   **5 点关键点**（不是矩形框），且本机该方法签名与旧版不同
        #   → 实测传入矩形框会直接失败（embedding 返回 None）。
        # ✓ 正确做法：自己用 5 点关键点做仿射变换，对齐到 SFace 的参考坐标。
        import numpy as np
        rows = np.asarray(faces).reshape(-1, 15)
        # ★ 每行 = [x,y,w,h, 右眼x,右眼y, 左眼x,左眼y, 鼻x,鼻y,
        #          左嘴角x,左嘴角y, 右嘴角x,右嘴角y, 置信度]
        best = rows[int(np.argmax(rows[:, 2] * rows[:, 3]))]
        src = best[4:14].reshape(5, 1, 2).astype(np.float32)
        M, _ = cv2.estimateAffinePartial2D(
            src, _SFACE_REF.reshape(5, 1, 2),
            method=cv2.RANSAC, ransacReprojThreshold=3.0)
        if M is None:
            return None
        aligned = cv2.warpAffine(img, M, (112, 112), borderValue=0.0)
        feat = rec.feature(aligned)
        if feat is None or len(feat) == 0:
            return None
        return feat.reshape(-1).astype("float32")
    except Exception:
        return None


def _sface_cos(ref_path: Path, cand_path: Path):
    """★ 感知相似度：两张图人脸特征向量的余弦相似度。

    返回 (cosine, ref_ok, cand_ok)；任一边检不到脸 → (None, ...)。
    """
    fr = _sface_embedding(ref_path)
    fc = _sface_embedding(cand_path)
    if fr is None or fc is None:
        return None, fr is not None, fc is not None
    denom = float((fr * fr).sum() ** 0.5 * (fc * fc).sum() ** 0.5)
    if denom <= 0:
        return None, True, True
    return round(float((fr * fc).sum() / denom), 4), True, True


# ★★ 形态指标：纯几何比例，对姿态/光线/发型更鲁棒
#   ★ 这 4 个比例正是角色 prompt 里锁死的特征：
#     1. 脸型长宽比   face_aspect   (小 = 宽脸)
#     2. 眼距/脸宽    eye_span_ratio
#     3. 眼-鼻距/鼻-下巴距  midface_ratio
#     4. 嘴宽/鼻宽    mouth_nose_ratio
def _landmarks(path: Path):
    """返回 YuNet 5 点关键点 + 置信度。"""
    det = _yunet()
    if not det:
        return None, 0.0
    try:
        import cv2
        img = cv2.imread(str(path))
        if img is None:
            return None, 0.0
        h, w = img.shape[:2]
        det.setInputSize((w, h))
        _, faces = det.detect(img)
        if faces is None or len(faces) == 0:
            return None, 0.0
        best = max(faces, key=lambda f: f[2] * f[3])
        lm = best[4:14].reshape(5, 2).astype("float64")
        return lm, float(best[-1])
    except Exception:
        return None, 0.0


def morphology(path: Path) -> dict:
    """从 5 点关键点算 4 个形态比例。检不到脸返回 {'ok': False}。

    ★ YuNet 5 点顺序：0=右眼 1=左眼 2=鼻尖 3=右嘴角 4=左嘴角
      —— **没有下巴点和鼻翼点**，所以下巴高度只能用「嘴角往下」的经验系数估。
      ⚠️ 所有分母都要有下限（face_w 的 25%），否则一次角度偏斜就会炸出
         几千个百分点的假偏差（实测踩过：5732%）。
    """
    lm, conf = _landmarks(path)
    if lm is None:
        return {"ok": False, "conf": 0.0}
    r_eye, l_eye, nose, r_mouth, l_mouth = lm
    face_w = abs(l_eye[0] - r_eye[0])
    if face_w <= 1:
        return {"ok": False, "conf": round(conf, 3)}
    eye_y = (r_eye[1] + l_eye[1]) / 2
    nose_y = nose[1]
    mouth_y = (r_mouth[1] + l_mouth[1]) / 2
    mouth_w = abs(l_mouth[0] - r_mouth[0])
    # ★ 下巴高度：嘴角到下巴 ≈ 0.55 × (嘴到鼻的距离 + 鼻到眼的距离) 的经验值
    #   用「眼→嘴」总长度的 0.35 倍作为嘴→下巴，这样对姿态更稳
    eye_mouth = max(mouth_y - eye_y, 1.0)
    chin_y = mouth_y + eye_mouth * 0.35
    # ★ 鼻宽：YuNet 不给鼻翼，用「鼻尖到眼中点的横向距离」×0.62 近似，
    #   并给下限（face_w 的 12%），避免侧脸时炸掉
    nose_w = max(abs(nose[0] - (r_eye[0] + l_eye[0]) / 2) * 0.62, face_w * 0.12)
    face_h = max(chin_y - eye_y, face_w * 0.5)
    eye_nose = max(nose_y - eye_y, face_h * 0.05)
    nose_chin = max(chin_y - nose_y, face_h * 0.08)
    return {
        "ok": True,
        "conf": round(conf, 3),
        # 1. 脸型长宽比（宽脸 → 宽/高 大）
        "face_aspect": round(face_w / face_h, 4),
        # 2. 眼距 / 脸宽（恒为 1，作为尺度归一的基准）
        "eye_span_ratio": 1.0,
        # 3. 眼-鼻距 / 鼻-下巴距（比值大 = 上庭短、下庭长）
        "midface_ratio": round(eye_nose / nose_chin, 4),
        # 4. 嘴宽 / 鼻宽
        "mouth_nose_ratio": round(mouth_w / nose_w, 4),
    }


def morphology_delta(ref_path: Path, cand_path: Path) -> dict:
    """形态比例偏差：母版 vs 生成图，逐项相对偏差 + 平均。"""
    r = morphology(ref_path)
    c = morphology(cand_path)
    # ★ eye_span_ratio 恒为 1（尺度归一基准），不参与偏差统计
    keys = ("face_aspect", "midface_ratio", "mouth_nose_ratio")
    if not r.get("ok") or not c.get("ok"):
        return {"ok": False, "ref": r, "cand": c, "avg_pct": None}
    deltas = {}
    pcts = []
    for k in keys:
        rv, cv = r[k], c[k]
        d = cv - rv
        pct = abs(d) / max(abs(rv), 1e-6) * 100
        deltas[k] = {"ref": rv, "cand": cv, "delta": round(d, 4),
                     "pct": round(pct, 2)}
        pcts.append(pct)
    return {"ok": True, "deltas": deltas,
            "avg_pct": round(sum(pcts) / len(pcts), 2),
            "max_pct": round(max(pcts), 2)}



def detect_face(path: Path):
    """★ 检测最大的人脸，返回 (x, y, w, h, conf)；检不到返回 None。"""
    det = _yunet()
    if not det:
        return None
    try:
        import cv2
        img = cv2.imread(str(path))
        if img is None:
            return None
        h, w = img.shape[:2]
        det.setInputSize((w, h))
        _, faces = det.detect(img)
        if faces is None or len(faces) == 0:
            return None
        best = max(faces, key=lambda f: f[2] * f[3])
        return (int(best[0]), int(best[1]), int(best[2]), int(best[3]), float(best[14]))
    except Exception:
        return None

# ★ 人脸区域大致比例（人像图里脸部大致在中央偏上）
FACE_BOX = (0.28, 0.10, 0.72, 0.58)


def _prep(path: Path, size: int = 512) -> Image.Image:
    im = Image.open(path).convert("RGB")
    # ★ 中心裁切成正方形（避免宽高比影响比对）
    w, h = im.size
    s = min(w, h)
    im = im.crop(((w - s) // 2, (h - s) // 2, (w - s) // 2 + s, (h - s) // 2 + s))
    return im.resize((size, size), Image.LANCZOS)


def _prep_full(path: Path, size: int = 512) -> Image.Image:
    """★ 整幅图缩放（不裁切）—— 用于人脸区域定位。"""
    im = Image.open(path).convert("RGB")
    return im.resize((size, size), Image.LANCZOS)


def _crop_face(im: Image.Image) -> Image.Image:
    w, h = im.size
    box = (int(w * FACE_BOX[0]), int(h * FACE_BOX[1]),
           int(w * FACE_BOX[2]), int(h * FACE_BOX[3]))
    return im.crop(box)


def _best_offset(ref: Image.Image, cand: Image.Image, max_shift: int = 24):
    """★ 找最佳对齐偏移（人脸位置可能略有偏差）"""
    small_r = ref.resize((128, 128), Image.LANCZOS).convert("L")
    small_c = cand.resize((128, 128), Image.LANCZOS).convert("L")
    best = (0, 0)
    best_score = -1.0
    for dx in range(-max_shift, max_shift + 1, 3):
        for dy in range(-max_shift, max_shift + 1, 3):
            shifted = ImageChops.offset(small_c, dx, dy)
            # 归一化互相关
            import math
            rp = list(small_r.tobytes())
            cp = list(shifted.tobytes())
            rm = sum(rp) / len(rp)
            cm = sum(cp) / len(cp)
            num = sum((a - rm) * (b - cm) for a, b in zip(rp, cp))
            den = math.sqrt(sum((a - rm) ** 2 for a in rp) * sum((b - cm) ** 2 for b in cp))
            score = num / den if den else 0.0
            if score > best_score:
                best_score = score
                best = (dx, dy)
    return best, best_score


def _locate_self(im: Image.Image):
    """★ 在图里定位「最像自己」的区域（多尺度自匹配）→ 当作人脸框。

    ★ 母版是 900x1200 竖版、生成图可能方形 —— 固定比例裁剪必然错位。
    ★ 自匹配法：找一个框，使它与整图的直方图相关最大、且有足够细节
      → 经验上就是「主体/人脸」所在。
    """
    import math
    W, H = im.size

    def hist_of(x):
        h = x.convert("L").histogram()
        tot = sum(h) or 1
        return [v / tot for v in h]

    full_h = hist_of(im)

    best = (0, 0, W, H)
    best_score = -1.0
    for fw in [int(W * f) for f in (0.16, 0.22, 0.28, 0.34, 0.42, 0.50)]:
        fh = int(fw * 1.3)
        if fw >= W or fh >= H:
            continue
        for fx in range(0, W - fw + 1, max(8, fw // 5)):
            for fy in range(0, H - fh + 1, max(8, fh // 5)):
                box = im.crop((fx, fy, fx + fw, fy + fh))
                hb = hist_of(box)
                num = sum((a - 1 / 256) * (b - 1 / 256) for a, b in zip(full_h, hb))
                den = math.sqrt(sum((a - 1 / 256) ** 2 for a in full_h) *
                               sum((b - 1 / 256) ** 2 for b in hb))
                sc = num / den if den else 0.0
                # ★ 细节度惩罚：纯色块（背景）不算
                g = box.convert("L")
                px = list(g.tobytes())
                mn, mx = min(px), max(px)
                detail = (mx - mn) / 255.0
                score = sc * (0.5 + 0.5 * detail)
                if score > best_score:
                    best_score = score
                    best = (fx, fy, fw, fh)
    return best, best_score


def _best_face_box(im: Image.Image, probe: Image.Image, ref_path: Path):
    """★ 在候选图里搜一个「像母版人脸」的框。

    ★ 母版是竖版 900x1200、生成图可能是方形 1024x1024 —— 构图/脸的大小/位置都不同。
    ★ 固定比例裁剪必然对不上 → 分数失真。
    ★ ✓ 这里做**多尺度滑窗搜索**：在候选图上找与母版人脸最匹配的框
      （综合像素相关 + 灰度直方图相关），返回 (x, y, w, h)。
    """
    import math
    W, H = im.size
    # 母版人脸区域（从母版自身裁出的脸）
    face_ref = probe

    def hist(im):
        h = im.convert("L").histogram()
        tot = sum(h) or 1
        return [x / tot for x in h]

    hr = hist(face_ref)
    probe_small = probe.convert("L").resize((64, 64), Image.LANCZOS)

    best = (0, 0, W, H)
    best_score = -1.0
    # ★ 脸框尺寸范围：占画面 14% ~ 46%
    for fw in [int(W * f) for f in (0.14, 0.20, 0.26, 0.32, 0.40, 0.46)]:
        fh = int(fw * 1.25)
        if fw >= W or fh >= H:
            continue
        for fx in range(0, W - fw + 1, max(6, fw // 6)):
            for fy in range(0, H - fh + 1, max(6, fh // 6)):
                box = im.crop((fx, fy, fx + fw, fy + fh)).resize((64, 64), Image.LANCZOS)
                hc = hist(box)
                num = sum((a - 1 / 256) * (b - 1 / 256) for a, b in zip(hr, hc))
                den = math.sqrt(sum((a - 1 / 256) ** 2 for a in hr) *
                               sum((b - 1 / 256) ** 2 for b in hc))
                hs = num / den if den else 0.0
                # ★ 再加像素级相关
                bp = list(box.tobytes())
                pp = list(probe_small.tobytes())
                bm = sum(bp) / len(bp); pm = sum(pp) / len(pp)
                n2 = sum((a - bm) * (b - pm) for a, b in zip(bp, pp))
                d2 = math.sqrt(sum((a - bm) ** 2 for a in bp) * sum((b - pm) ** 2 for b in pp))
                px = n2 / d2 if d2 else 0.0
                score = hs * 0.5 + px * 0.5
                if score > best_score:
                    best_score = score
                    best = (fx, fy, fw, fh)
    return best, best_score


def compare(ref_path: Path, cand_path: Path, out_path: Path | None = None) -> dict:
    ref_full = _prep_full(ref_path)
    cand_full = _prep_full(cand_path)

    # ★★★ 用**真的人脸检测**（YuNet）定位两边的人脸
    #   —— 母版 900x1200 竖版、生成图 1024x1024 方形，脸的位置/大小完全不同
    #   —— 固定比例裁剪和自匹配都不可靠（实测自比对只有 67 分）
    ref_face_det = detect_face(ref_path)
    cand_face_det = detect_face(cand_path)

    if ref_face_det and cand_face_det:
        rx, ry, rw2, rh2, rconf = ref_face_det
        bx, by, bw, bh, bconf = cand_face_det
        # ★ 人脸框往外扩一点（YuNet 只框五官，额头/下巴在外面）
        pad_r = int(rw2 * 0.35); pad_c = int(bw * 0.35)
        r_full_px = Image.open(ref_path).convert("RGB")
        c_full_px = Image.open(cand_path).convert("RGB")
        rw_full, rh_full = r_full_px.size
        cw_full, ch_full = c_full_px.size
        rx = max(0, rx - pad_r); ry = max(0, ry - int(rh2 * 0.5))
        rw2 = min(rw_full - rx, rw2 + pad_r * 2); rh2 = min(rh_full - ry, int(rh2 * 2.0))
        bx = max(0, bx - pad_c); by = max(0, by - int(bh * 0.35))
        bw = min(cw_full - bx, bw + pad_c * 2); bh = min(ch_full - by, int(bh * 1.7))
        ref_face = r_full_px.crop((rx, ry, rx + rw2, ry + rh2)).resize((256, 256), Image.LANCZOS)
        cand_face = c_full_px.crop((bx, by, bx + bw, by + bh)).resize((256, 256), Image.LANCZOS)
        locate_score = 1.0
        det_mode = "yunet"
    else:
        # ★ 兜底：检不到就用固定比例
        (rx, ry, rw2, rh2), _ = _locate_self(ref_full)
        ref_face = ref_full.crop((rx, ry, rx + rw2, ry + rh2)).resize((256, 256), Image.LANCZOS)
        (bx, by, bw, bh), locate_score = _best_face_box(cand_full, ref_face, ref_path)
        cand_face = cand_full.crop((bx, by, bx + bw, by + bh)).resize((256, 256), Image.LANCZOS)
        det_mode = "fallback"

    # ★ 整图（对齐后）用于重叠图展示
    ref = _prep(ref_path)
    cand = _prep(cand_path)
    (dx, dy), ncc = _best_offset(ref, cand)
    aligned = ImageChops.offset(cand, dx, dy)

    # ---- 1) 重叠图：★ 人脸框对齐后 50% 叠加（这样才看得出「像不像」） ----
    ov_face = Image.blend(cand_face, ref_face, 0.5)
    overlay = Image.blend(aligned, ref, 0.5)
    # 标出偏移
    dr = ImageDraw.Draw(overlay)
    dr.rectangle((0, 0, aligned.size[0] - 1, aligned.size[1] - 1), outline=(120, 120, 120), width=2)
    dr.text((8, 8), f"offset dx={dx} dy={dy} ncc={ncc:.3f}", fill=(255, 255, 255))

    # ---- 2) 差分热力图 ----
    diff = ImageChops.difference(aligned, ref).convert("L")
    diff = diff.filter(ImageFilter.GaussianBlur(1.2))
    heat = diff.point(lambda v: min(255, int(v * 2.2)))

    # ---- 3) 指标 ----
    diff_px = list(diff.tobytes())
    n = len(diff_px)
    mean_diff = sum(diff_px) / n
    high_ratio = sum(1 for v in diff_px if v > 48) / n      # 明显不同的像素占比

    # 人脸区域（★ 用定位出来的框，不是固定比例）
    fr = ref_face
    fc = cand_face
    fd = ImageChops.difference(fc, fr).convert("L")
    fpx = list(fd.tobytes())
    face_mean = sum(fpx) / len(fpx)
    face_high = sum(1 for v in fpx if v > 48) / len(fpx)

    # 人脸区结构相似（灰度直方图相关）
    import math
    def _hist(im):
        h = im.convert("L").histogram()
        tot = sum(h) or 1
        return [x / tot for x in h]
    hr, hc = _hist(fr), _hist(fc)
    num = sum((a - 1 / 256) * (b - 1 / 256) for a, b in zip(hr, hc))
    den = math.sqrt(sum((a - 1 / 256) ** 2 for a in hr) * sum((b - 1 / 256) ** 2 for b in hc))
    face_hist_corr = num / den if den else 0.0

    if out_path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        # ★ 三联图：人脸对齐版 | 整图重叠 | 差分热力
        canvas = Image.new("RGB", (512 * 3, 512), (24, 24, 24))
        canvas.paste(ref_face.resize((512, 512), Image.LANCZOS), (0, 0))
        canvas.paste(ov_face.resize((512, 512), Image.LANCZOS), (512, 0))
        canvas.paste(heat.convert("RGB"), (1024, 0))
        dr2 = ImageDraw.Draw(canvas)
        for i, label in enumerate(("FACE (ref)", "FACE overlap 50%", "DIFF HEAT")):
            dr2.text((i * 512 + 10, 490), label, fill=(230, 230, 230))
        canvas.save(out_path)

    # ---- 4) ★★ 感知相似度（SFace 余弦）+ 形态比例偏差 ----
    #   ★ 像素分只是「像素级相似度」；同一个人不同照片像素分能差到 17~87。
    #   感知分回答「是不是同一个人」，形态分回答「五官比例对不对」。
    sface_cos, sface_ref_ok, sface_cand_ok = _sface_cos(ref_path, cand_path)
    morph = morphology_delta(ref_path, cand_path)

    return {
        "ref": str(ref_path),
        "cand": str(cand_path),
        "offset": [dx, dy],
        "ncc_aligned": round(ncc, 4),
        "overall_mean_diff": round(mean_diff, 2),
        "overall_high_diff_ratio": round(high_ratio, 4),
        "face_mean_diff": round(face_mean, 2),
        "face_high_diff_ratio": round(face_high, 4),
        "face_hist_corr": round(face_hist_corr, 4),
        "face_box_in_cand": [bx, by, bw, bh],
        "face_box_in_ref": [rx, ry, rw2, rh2],
        "face_locate_score": round(locate_score, 4),
        "detect_mode": det_mode,
        "ref_face_conf": round(ref_face_det[4], 3) if ref_face_det else None,
        "cand_face_conf": round(cand_face_det[4], 3) if cand_face_det else None,
        # ★ 综合分：0~100（越高越像）—— **像素级**，只作辅助
        "similarity_score": round(max(0.0, min(100.0,
            (1 - min(1.0, face_high)) * 60 + max(0.0, face_hist_corr) * 40)), 1),
        # ★★ 感知相似度：SFace 余弦（同一人不同照片通常 0.30~0.60）
        "perceptual_similarity": sface_cos,
        "sface_ref_ok": sface_ref_ok,
        "sface_cand_ok": sface_cand_ok,
        # ★★ 形态比例偏差（%）：4 项平均，≤12% 视为形态一致
        "morph_avg_pct": morph.get("avg_pct"),
        "morph_max_pct": morph.get("max_pct"),
        "morph_deltas": morph.get("deltas"),
        "out": str(out_path) if out_path else "",
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", required=True)
    ap.add_argument("--cand")
    ap.add_argument("--dir", help="批量：目录下所有 png 都与 ref 比")
    ap.add_argument("--out", default="/tmp/face_cmp.png")
    ap.add_argument("--json", default="")
    a = ap.parse_args()

    ref = Path(a.ref)
    if not ref.exists():
        print(f"参考图不存在：{ref}")
        return 1

    results = []
    if a.dir:
        d = Path(a.dir)
        # ★ 支持 jpg/jpeg/png/webp
        cands = sorted([q for ext in ("*.png", "*.jpg", "*.jpeg", "*.webp")
                        for q in d.glob(ext)])
        if not cands:
            print(f"目录里没有 png：{d}")
            return 1
        for c in cands:
            out = d / f"cmp_{c.stem}.png"
            r = compare(ref, c, out)
            results.append(r)
            print(f"  {c.name:34} 分 {r['similarity_score']:>5} | 人脸差 {r['face_mean_diff']:>6} "
                  f"| 高差异 {r['face_high_diff_ratio']*100:>5.1f}% | 偏移 {r['offset']}")
    else:
        if not a.cand:
            print("需要 --cand 或 --dir")
            return 1
        r = compare(ref, Path(a.cand), Path(a.out))
        results.append(r)
        print(json.dumps(r, ensure_ascii=False, indent=2))

    if a.json:
        Path(a.json).write_text(json.dumps(results, ensure_ascii=False, indent=2),
                                 encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
