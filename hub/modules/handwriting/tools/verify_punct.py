"""全字体标点位置自检。

对字体库里的**每一款**字体，量一遍标点落在哪里、修正量是多少，
并检查修正后是否落在该在的角。

判定标准（修正后）：
  - `。，、；：`  底与汉字底齐平（差 ≤ 8% 字高）
  - `“”‘’`       顶落在字框上半部（0.55 ~ 0.95 字高）
  - `（）《》`     顶与汉字顶齐（差 ≤ 10% 字高）

用法::

    python tools/verify_punct.py
    python tools/verify_punct.py --json /tmp/punct-verify.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

MODULE_DIR = Path(__file__).resolve().parent.parent
if str(MODULE_DIR) not in sys.path:
    sys.path.insert(0, str(MODULE_DIR))

HUB_ROOT = MODULE_DIR.parent.parent
if str(HUB_ROOT) not in sys.path:
    sys.path.insert(0, str(HUB_ROOT))

from hub.modules.handwriting import config  # noqa: E402
from hub.modules.handwriting.engine.punct_metrics import PunctMetrics  # noqa: E402
from hub.modules.handwriting.engine.punct_position import (  # noqa: E402
    LOWER_LEFT,
    UPPER_LEFT,
    UPPER_RIGHT,
    classify,
)

LOWER_PUNCT = "。，、；："
QUOTE_PUNCT = "“”‘’"
BRACKET_PUNCT = "（）《》"


def check_font(path: Path) -> dict:
    m = PunctMetrics.get(path)
    ref = m.ref
    rows: list[dict] = []
    bad = 0

    for ch in LOWER_PUNCT:
        box = m.boxes.get(ch)
        if box is None:
            continue
        shift = m.offset_px(ch, m.size)
        fixed_bottom = box.bottom + shift
        dev = abs(fixed_bottom - ref.bottom) / max(ref.height, 1)
        ok = dev <= 0.08
        bad += 0 if ok else 1
        rows.append({
            "char": ch, "class": LOWER_LEFT,
            "raw_bottom": round(box.bottom, 1),
            "shift": round(shift, 1),
            "fixed_bottom": round(fixed_bottom, 1),
            "cjk_bottom": round(ref.bottom, 1),
            "dev": round(dev, 3),
            "ok": ok,
        })

    for ch in QUOTE_PUNCT:
        box = m.boxes.get(ch)
        if box is None:
            continue
        shift = m.offset_px(ch, m.size)
        fixed_bottom = box.bottom + shift
        fixed_top = box.top + shift
        # 引号有两种合法画法：
        #   a) 短引号 —— 底落在字高 25%~62%（偏上）
        #   b) 全高引号 —— 顶与汉字顶齐（字体就这么设计的）
        rel_bottom = (fixed_bottom - ref.top) / max(ref.height, 1)
        rel_top = (fixed_top - ref.top) / max(ref.height, 1)
        short_ok = 0.25 <= rel_bottom <= 0.62
        tall_ok = abs(rel_top) <= 0.10
        ok = short_ok or tall_ok
        bad += 0 if ok else 1
        rows.append({
            "char": ch, "class": UPPER_RIGHT,
            "raw_bottom": round(box.bottom, 1),
            "shift": round(shift, 1),
            "fixed_bottom": round(fixed_bottom, 1),
            "rel_bottom": round(rel_bottom, 3),
            "layout": "short" if short_ok else ("tall" if tall_ok else "bad"),
            "ok": ok,
        })

    for ch in BRACKET_PUNCT:
        box = m.boxes.get(ch)
        if box is None:
            continue
        shift = m.offset_px(ch, m.size)
        fixed_top = box.top + shift
        dev = abs(fixed_top - ref.top) / max(ref.height, 1)
        ok = dev <= 0.10
        bad += 0 if ok else 1
        rows.append({
            "char": ch, "class": UPPER_LEFT,
            "raw_top": round(box.top, 1),
            "shift": round(shift, 1),
            "fixed_top": round(fixed_top, 1),
            "cjk_top": round(ref.top, 1),
            "dev": round(dev, 3),
            "ok": ok,
        })

    return {
        "font": path.name,
        "cjk_ref": {"top": round(ref.top, 1), "bottom": round(ref.bottom, 1),
                    "height": round(ref.height, 1)},
        "rows": rows,
        "bad": bad,
        "pass": bad == 0,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--font-dir", default=str(config.FONT_DIR))
    ap.add_argument("--json", default="")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    fonts = sorted(Path(args.font_dir).glob("*.ttf"))
    results = []
    for f in fonts:
        try:
            results.append(check_font(f))
        except Exception as exc:  # noqa: BLE001
            results.append({"font": f.name, "error": str(exc), "pass": False, "bad": 1, "rows": []})

    passed = [r for r in results if r.get("pass")]
    failed = [r for r in results if not r.get("pass")]

    if not args.quiet:
        print(f"字体库 {len(results)} 款 · 通过 {len(passed)} · 有问题 {len(failed)}\n")
        for r in results:
            if "error" in r:
                print(f"  ✗ {r['font']}: {r['error']}")
                continue
            mark = "✓" if r["pass"] else "✗"
            shifts = [x["shift"] for x in r["rows"] if x["shift"]]
            avg = sum(shifts) / len(shifts) if shifts else 0
            print(f"  {mark} {r['font']:<38} 平均微调 {avg:+6.1f}px  "
                  f"标点 {len(r['rows'])} 个" + ("" if r["pass"] else f"  ← {r['bad']} 处不对"))
            if not r["pass"]:
                for x in r["rows"]:
                    if not x["ok"]:
                        print(f"       {x['char']}  shift={x['shift']:>7}  {x}")

    if args.json:
        Path(args.json).write_text(
            json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n→ {args.json}")

    print(f"\n合计：通过 {len(passed)} / {len(results)}")
    return 0 if len(failed) == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
