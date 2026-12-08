#!/usr/bin/env python3
"""★ 汇总所有轮次的三指标对比表（重测用）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import face_consistency as fc  # noqa: E402

REF = Path("/Users/jiahu/AI-Hub/data/outputs/imagegen/characters/xuebao/"
           "REAL_XUEBAO_19_简约_20261023.jpg")

# 真人基准（同一个人的 13 张母版互比）
REAL_FLOOR_SFACE = 0.41
REAL_FLOOR_PIXEL = 17.0


def main() -> int:
    base = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/iter_out")
    tags = sorted([p.name for p in base.iterdir() if p.is_dir()])
    rows = []
    for t in tags:
        png = base / t / f"{t}.png"
        if not png.exists():
            continue
        m = fc.compare(REF, png)
        rows.append((t, m))
    rows.sort(key=lambda r: -(r[1].get("perceptual_similarity") or 0))
    print(f"{'轮次':18}{'像素分':>8}{'SFace':>9}{'形态Δ%':>9}"
          f"{'脸宽/图宽':>11}{'置信度':>8}")
    print("-" * 62)
    for t, m in rows:
        cand = Path(m["cand"])
        try:
            import cv2
            img = cv2.imread(str(cand))
            h, w = img.shape[:2]
            det = fc._yunet()
            det.setInputSize((w, h))
            _, faces = det.detect(img)
            fw = max(faces, key=lambda f: f[2] * f[3])[2] / w
        except Exception:
            fw = float("nan")
        print(f"{t:18}{m['similarity_score']:>8}{str(m.get('perceptual_similarity')):>9}"
              f"{str(m.get('morph_avg_pct')):>9}{fw:>11.3f}"
              f"{str(m.get('cand_face_conf')):>8}")
    print()
    print(f"★ 真人基准（同一人不同照片）：SFace ≥ {REAL_FLOOR_SFACE}，"
          f"像素分 {REAL_FLOOR_PIXEL}~49")
    return 0


if __name__ == "__main__":
    sys.exit(main())
