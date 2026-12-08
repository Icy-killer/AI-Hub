"""出一张「标点位置修正后」的整页手写稿，作为交付证据。

用当前字体渲染一段含各类标点的中文，肉眼可见：
  - 句号/逗号落在**左下**
  - 引号落在**右上**
  - 括号/书名号落在**左上**
  - 句号是**实心**的点，不是空心环

用法::

    python tools/render_evidence.py --font Yozai-Regular.ttf --out /tmp/evidence.png
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

MODULE_DIR = Path(__file__).resolve().parent.parent
HUB_ROOT = MODULE_DIR.parent.parent
if str(HUB_ROOT) not in sys.path:
    sys.path.insert(0, str(HUB_ROOT))

from hub.modules.handwriting import config  # noqa: E402
from hub.modules.handwriting.engine.core import FontRegistry  # noqa: E402
from hub.modules.handwriting.engine.page import PageRenderer  # noqa: E402
from hub.modules.handwriting.engine.types import (  # noqa: E402
    InkParams,
    JitterParams,
    LayoutParams,
    PaperParams,
    RenderRequest,
)

TEXT = (
    "他说：「今天写完了吗？」我答：“写完了（大概）。”\n"
    "《仿手写稿》上线啦；语文、数学、英语，都写完了。\n"
    "真是太好了——这份手稿，看着就像我自己写的。"
)

#: 印刷体回退（字体缺字时用）
PRINT_FONTS = [
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--font", default="Yozai-Regular.ttf")
    ap.add_argument("--out", default=str(HUB_ROOT / "logs" / "handwriting-evidence.png"))
    ap.add_argument("--seed", type=int, default=20261126)
    ap.add_argument("--text", default=TEXT)
    args = ap.parse_args()

    font_path = config.FONT_DIR / args.font
    if not font_path.exists():
        print(f"字体不存在：{font_path}")
        return 1

    fallback = next((p for p in PRINT_FONTS if Path(p).exists()), "")
    registry = FontRegistry(fallback_path=fallback)

    req = RenderRequest(
        text=args.text,
        seed=args.seed,
        layout=LayoutParams(
            width=2480, height=1400, dpi=300,
            margin_top=140, margin_bottom=140,
            margin_left=160, margin_right=160,
            font_size=68, line_spacing=118,
        ),
        jitter=JitterParams(
            line_spacing_sigma=2.0,
            word_spacing_sigma=1.6,
            font_size_sigma=0.018,
            char_rotate_sigma=0.016,
            perturb_x_sigma=1.1,
            perturb_y_sigma=1.1,
            perturb_theta_sigma=0.012,
            curvature=0.035,
            flick=0.018,
            form_variation=0.045,
            stroke_width_jitter=0.18,
            ink_bleed=0.12,
            inertia_enabled=True,
            inertia_strength=0.28,
            pressure_strength=0.38,
            baseline_drift=3.0,
            ink_sinking=0.22,
        ),
        paper=PaperParams(),
        ink=InkParams(color=(26, 32, 48), brush="pen"),
        font_path=str(font_path),
    )

    renderer = PageRenderer(registry, req)
    img = renderer.render(
        req.text,
        seed=req.seed,
        page_index=0,
        layout=req.layout,
        jitter=req.jitter,
        errors=req.errors,
        paper=req.paper,
        perspective=req.perspective,
        ink=req.ink,
        font_path=req.font_path,
    )

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    print(f"字体：{font_path.name}")
    print(f"已保存：{out}  ({img.width}×{img.height})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
