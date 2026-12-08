#!/usr/bin/env python3
"""全维度对比：生成图 vs 真人（多指标 + 差距百分比）"""
import json, os, subprocess, sys, statistics as st

B = os.path.dirname(os.path.abspath(__file__))
CV = "/Users/jiahu/WorkBuddy/2026-10-26-08-36-38/ai-image/ComfyUI/.venv/bin/python"

# 关键判别力强的指标（区间窄 = 判别力强）
KEYS = [
    ("face_quant", "lower_lip_thick", "下唇厚度"),
    ("face_quant", "upper_lip_thick", "上唇厚度"),
    ("face_quant", "lip_thickness_ratio", "下/上唇比"),
    ("face_quant", "mouth_h", "嘴高"),
    ("face_quant", "philtrum_len", "人中长"),
    ("face_quant", "mentolabial", "颏唇沟"),
    ("face_quant", "ea_trait_index", "东亚特征指数"),
    ("face_quant", "mouth_corner_y", "嘴角上下"),
    ("face_quant", "cupid_bow", "唇珠凸起"),
    ("face_quant", "thirds_mid", "中庭比"),
    ("face_quant", "thirds_upper", "上庭比"),
    ("face_quant", "thirds_lower", "下庭比"),
    ("face_quant", "eye_L_aspect", "眼高宽比"),
    ("face_quant", "eye_spacing_ratio", "眼距比"),
    ("face_quant", "brow_thickness", "眉厚"),
    ("face_quant", "brow_y_diff", "眉眼距"),
    ("face_quant", "nose_w", "鼻宽"),
    ("face_quant", "nostril_w", "鼻孔宽"),
    ("face_quant", "nasofrontal_angle", "鼻额角"),
    ("face_quant", "jaw_to_cheek", "颌颊比"),
    ("face_quant", "cheekbone_w", "颧宽"),
    ("face_quant", "chin_width", "下巴宽"),
    ("face_quant", "face_taper", "脸锥度"),
    ("face_quant", "symmetry_score", "对称性"),
    ("extra_metrics", "alar_w", "鼻翼宽"),
    ("extra_metrics", "mouth_w", "嘴宽"),
    ("extra_metrics", "chin_w", "下巴宽(轮廓)"),
    ("extra_metrics", "chin_roundness", "下巴圆度"),
    ("extra_metrics", "jaw_over_cheek", "下颌/颊宽"),
    ("extra_metrics", "hair_curl", "头发卷度"),
    ("extra_metrics", "hair_edge_wave_R", "头发波浪"),
    ("eye_nose_quant", "crease_L_grad", "双眼皮(左)"),
    ("eye_nose_quant", "crease_R_grad", "双眼皮(右)"),
    ("eye_nose_quant", "nose_width", "鼻宽(眼鼻)"),
    ("eye_nose_quant", "nose_len", "鼻长"),
    ("eye_nose_quant", "alar_over_eyedist", "鼻翼/眼距"),
]


def load(tool, files):
    r = subprocess.run([CV, f"{B}/{tool}.py", "--json"] + files, capture_output=True, text=True)
    try:
        return {os.path.basename(d["_file"]): d for d in json.loads(r.stdout)}
    except Exception:
        return {}


def main():
    real_files = (sorted(__import__("glob").glob(f"{B}/photos_new/*.jpg"))
                  + sorted(__import__("glob").glob(f"{B}/photos_real/REAL_XUEBAO_*.jpg"))
                  + sorted(__import__("glob").glob(f"{B}/photos/雪宝形象档案-照片*.jpg")))
    gen_files = sys.argv[1:]
    if not gen_files:
        print("用法: python3 full_compare.py 生成图..."); return 1

    data = {}
    for tool in ("face_quant", "extra_metrics", "eye_nose_quant"):
        data[tool] = load(tool, real_files + gen_files)

    real_name = lambda f: f
    print(f"{'指标':<16}{'真人均值':>10}{'真人区间':>22}{'生成均值':>10}{'偏离':>9}  判定")
    print("-" * 84)
    bad = []
    for tool, key, label in KEYS:
        rv = [d[key] for d in data[tool].values()
              if os.path.basename(d.get("_file", "")) in [os.path.basename(f) for f in real_files] and key in d]
        gv = [d[key] for d in data[tool].values()
              if os.path.basename(d.get("_file", "")) in [os.path.basename(f) for f in gen_files] and key in d]
        if not rv or not gv:
            continue
        rm, gm = st.mean(rv), st.mean(gv)
        lo, hi = min(rv), max(rv)
        inside = lo <= gm <= hi
        dev = (gm - rm) / max(abs(rm), 1e-9)
        if not inside:
            bad.append((abs(dev), label, rm, gm, lo, hi))
        flag = "✅" if inside else ("⛔偏小" if gm < lo else "⛔偏大")
        print(f"{label:<16}{rm:>10.4f}   [{lo:.3f},{hi:.3f}]{gm:>10.4f}{dev:>+9.1%}  {flag}")
    print()
    if bad:
        bad.sort(reverse=True)
        print("⛔ 超出真人范围（按偏离排序）:")
        for dev, label, rm, gm, lo, hi in bad:
            print(f"   {label:<14} 目标区间[{lo:.4f},{hi:.4f}] 均值{rm:.4f} → 实测{gm:.4f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
