"""PPTX 输出验收 —— 检测「文字超框 / 元素重叠 / 出血」。

★ 2026-12-03 用户反馈：
> 「生成的 PPT 不仅图片布局不行，文字超屏幕、重叠的一大把，
> 说明整个文档的能力很差，而且输出前没有 AI 做校验，这肯定不行的」

★ 本模块是**几何验收**（不是 AI 判断）：
  在 PPTX 的 slide 坐标系里，检查每个形状是否越界、是否互相重叠。
  → 比「让 AI 看一眼」可靠（能量化、能定位到具体形状）。

用法：
    .venv/bin/python -m hub.modules.docbeautify.pptx_audit <pptx路径>
    .venv/bin/python -m hub.modules.docbeautify.pptx_audit <pptx> --json
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any


def _emu_to_pt(v: int | None) -> float:
    if v is None:
        return 0.0
    return float(v) / 12700.0        # 1pt = 12700 EMU


def _shape_box(sh: Any) -> tuple[float, float, float, float] | None:
    try:
        return (_emu_to_pt(sh.left), _emu_to_pt(sh.top),
                _emu_to_pt(sh.width), _emu_to_pt(sh.height))
    except Exception:
        return None


def _overlap_area(a: tuple[float, float, float, float],
                  b: tuple[float, float, float, float]) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = min(ax + aw, bx + bw) - max(ax, bx)
    iy = min(ay + ah, by + bh) - max(ay, by)
    if ix <= 0 or iy <= 0:
        return 0.0
    return ix * iy


def audit_pptx(path: str) -> dict[str, Any]:
    """检查一个 pptx 文件的几何问题。"""
    try:
        from pptx import Presentation
    except ImportError:
        return {"ok": False, "error": "python-pptx 未安装"}

    try:
        prs = Presentation(path)
    except Exception as exc:
        return {"ok": False, "error": f"打不开：{exc}"}

    slide_w = _emu_to_pt(prs.slide_width)
    slide_h = _emu_to_pt(prs.slide_height)
    report: dict[str, Any] = {
        "ok": True,
        "file": path,
        "slide_size_pt": [round(slide_w, 1), round(slide_h, 1)],
        "slides": [],
        "total_out_of_bounds": 0,
        "total_overlaps": 0,
        "total_text_overflow": 0,
    }

    for idx, slide in enumerate(prs.slides, start=1):
        s_rep: dict[str, Any] = {
            "index": idx, "out_of_bounds": [], "overlaps": [],
            "text_overflow": [], "shapes": 0,
        }
        boxes: list[tuple[Any, tuple[float, float, float, float], str]] = []

        for sh in slide.shapes:
            s_rep["shapes"] += 1
            box = _shape_box(sh)
            if not box:
                continue
            x, y, w, h = box
            label = ""
            try:
                if sh.has_text_frame:
                    label = (sh.text_frame.text or "").strip().replace("\n", " ")[:28]
            except Exception:
                pass
            boxes.append((sh, box, label))

            # ---- ① 出界（超出 slide 边界）----
            if x < -1 or y < -1 or (x + w) > slide_w + 1 or (y + h) > slide_h + 1:
                over = []
                if x < -1:
                    over.append(f"左越界 {abs(x):.0f}pt")
                if y < -1:
                    over.append(f"上越界 {abs(y):.0f}pt")
                if (x + w) > slide_w + 1:
                    over.append(f"右越界 {(x + w - slide_w):.0f}pt")
                if (y + h) > slide_h + 1:
                    over.append(f"下越界 {(y + h - slide_h):.0f}pt")
                s_rep["out_of_bounds"].append({
                    "label": label or sh.shape_type,
                    "box": [round(v, 1) for v in box],
                    "over": over,
                })

            # ---- ② 文字溢出（文字量远超框子）----
            try:
                if sh.has_text_frame and label:
                    tf = sh.text_frame
                    # 估算：字符数 × 字号 vs 框面积
                    total_chars = len(label)
                    sizes = []
                    for para in tf.paragraphs:
                        for run in para.runs:
                            if run.font.size:
                                sizes.append(run.font.size.pt)
                    fs = max(sizes) if sizes else 14.0
                    # 一行能放多少个中文字（按字号估算），共几行
                    per_line = max(1, int((w * 72) / fs))
                    need_lines = (total_chars + per_line - 1) // per_line
                    need_h = need_lines * fs * 1.45
                    if need_h > h * 1.25 and need_h - h > 6:
                        s_rep["text_overflow"].append({
                            "label": label,
                            "chars": total_chars,
                            "font_pt": round(fs, 1),
                            "box_h_pt": round(h, 1),
                            "need_h_pt": round(need_h, 1),
                        })
            except Exception:
                pass

        # ---- ③ 文字块之间重叠（只查有文字的）----
        text_boxes = [(sh, bx, lb) for sh, bx, lb in boxes if lb]
        for i in range(len(text_boxes)):
            for j in range(i + 1, len(text_boxes)):
                a_box = text_boxes[i][1]
                b_box = text_boxes[j][1]
                inter = _overlap_area(a_box, b_box)
                if inter <= 0:
                    continue
                smaller = min(a_box[2] * a_box[3], b_box[2] * b_box[3])
                if smaller <= 0:
                    continue
                if inter / smaller > 0.30:
                    s_rep["overlaps"].append({
                        "a": text_boxes[i][2], "b": text_boxes[j][2],
                        "overlap_pct": round(inter / smaller * 100),
                    })

        s_rep["out_of_bounds_count"] = len(s_rep["out_of_bounds"])
        s_rep["overlaps_count"] = len(s_rep["overlaps"])
        s_rep["text_overflow_count"] = len(s_rep["text_overflow"])
        report["total_out_of_bounds"] += s_rep["out_of_bounds_count"]
        report["total_overlaps"] += s_rep["overlaps_count"]
        report["total_text_overflow"] += s_rep["text_overflow_count"]
        report["slides"].append(s_rep)

    report["pass"] = (report["total_out_of_bounds"] == 0
                      and report["total_overlaps"] == 0
                      and report["total_text_overflow"] == 0)
    return report


def format_report(rep: dict[str, Any]) -> str:
    if not rep.get("ok"):
        return f"❌ {rep.get('error')}"
    lines = [
        f"📄 {rep['file']}",
        f"   画布 {rep['slide_size_pt'][0]}×{rep['slide_size_pt'][1]}pt · "
        f"{len(rep['slides'])} 页",
        f"   出界 {rep['total_out_of_bounds']} · 重叠 {rep['total_overlaps']} · "
        f"文字溢出 {rep['total_text_overflow']}",
    ]
    for s in rep["slides"]:
        if not (s["out_of_bounds_count"] or s["overlaps_count"] or s["text_overflow_count"]):
            continue
        lines.append(f"   第 {s['index']} 页：")
        for o in s["out_of_bounds"][:4]:
            lines.append(f"      出界「{o['label']}」 {'、'.join(o['over'])}")
        for o in s["overlaps"][:4]:
            lines.append(f"      重叠「{o['a']}」×「{o['b']}」 {o['overlap_pct']}%")
        for o in s["text_overflow"][:4]:
            lines.append(f"      溢出「{o['label']}」{o['chars']}字@{o['font_pt']}pt "
                         f"需 {o['need_h_pt']}pt / 只有 {o['box_h_pt']}pt")
    lines.append("   " + ("✅ 通过" if rep["pass"] else "❌ 有问题"))
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="PPTX 几何验收")
    ap.add_argument("path")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    rep = audit_pptx(args.path)
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print(format_report(rep))
    return 0 if rep.get("pass") else 1


if __name__ == "__main__":
    sys.exit(main())
