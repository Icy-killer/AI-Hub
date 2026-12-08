"""仿手写稿 · 本地 HTTP 服务。

运行在 127.0.0.1。接口：

    GET  /api/health          服务状态
    GET  /api/fonts           可用的手写字体库
    GET  /api/fonts/{id}      单款字体详情
    GET  /api/papers          可用的纸张背景
    POST /api/render          渲染一页 -> PNG（预览或完整）
    POST /api/render/pdf      渲染整个文档 -> PDF
    POST /api/docx            从 .docx 抽取文本与结构
    POST /api/font/extract    从照片建立个人笔迹字体
    GET  /                    网页界面

数据全部落在工作台统一数据库 `hub.db`（见 store.py）。
"""

from __future__ import annotations

import io
import json
import os
import shutil
import sys
import tempfile
import time
import traceback
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

# --- 工作台路径：全部由 hub.paths 推导 -------------------------------------
HUB_ROOT = Path(__file__).resolve().parents[3]
if str(HUB_ROOT) not in sys.path:
    sys.path.insert(0, str(HUB_ROOT))

from hub.modules.handwriting import config, store  # noqa: E402
from hub.modules.handwriting.engine.core import FontRegistry  # noqa: E402
from hub.modules.handwriting.engine.page import PageRenderer  # noqa: E402
from hub.modules.handwriting.engine.types import (  # noqa: E402
    ErrorParams,
    InkParams,
    JitterParams,
    LayoutParams,
    PaperParams,
    PerspectiveParams,
    Region,
    RenderRequest,
)

ASSETS = config.MODULE_DIR / "assets"
FONT_DIR = config.FONT_DIR
PAPER_DIR = config.PAPER_DIR
WEB_DIR = config.WEB_DIR
UPLOAD_DIR = config.UPLOAD_DIR
OUTPUT_DIR = config.OUTPUT_DIR

config.ensure_dirs()

app = FastAPI(title="仿手写稿 · 本地服务", version="2.0.0")



# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _default_font() -> str:
    """Pick the best available handwriting font."""
    for name in ("Xiaolai-Regular.ttf", "Yozai-Regular.ttf"):
        p = FONT_DIR / name
        if p.exists():
            return str(p)
    for p in sorted(FONT_DIR.glob("*.ttf")):
        return str(p)
    return ""


def _print_font() -> str:
    """A print font used to fill characters the handwriting font lacks."""
    for p in (
        Path("/System/Library/Fonts/STHeiti Medium.ttc"),
        Path("/System/Library/Fonts/Hiragino Sans GB.ttc"),
        Path("/Library/Fonts/Arial Unicode.ttf"),
    ):
        if p.exists():
            return str(p)
    return ""


_registry = FontRegistry(fallback_path=_print_font())


def _build_request(payload: dict[str, Any]) -> RenderRequest:
    """Build a RenderRequest from a JSON payload, tolerating partial data."""
    def section(name: str, cls):
        raw = payload.get(name) or {}
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in raw.items() if k in known})

    req = RenderRequest(
        text=payload.get("text", "") or "",
        seed=payload.get("seed"),
        layout=section("layout", LayoutParams),
        jitter=section("jitter", JitterParams),
        errors=section("errors", ErrorParams),
        paper=section("paper", PaperParams),
        perspective=section("perspective", PerspectiveParams),
        ink=section("ink", InkParams),
        font_path=payload.get("font_path") or _default_font(),
        font_mix_paths=payload.get("font_mix_paths") or [],
        font_mix_rate=float(payload.get("font_mix_rate") or 0.0),
        page_start=int(payload.get("page_start") or 0),
        page_count=int(payload.get("page_count") or 1),
        output_format=payload.get("output_format") or "png",
        transparent_background=bool(payload.get("transparent_background")),
    )
    regions = []
    for r in payload.get("regions") or []:
        try:
            regions.append(Region.from_dict(r))
        except Exception:
            continue
    req.regions = regions
    return req


def _render_pages(req: RenderRequest, max_pages: int = 30):
    """Render every page of the request, yielding PIL images."""
    renderer = PageRenderer(_registry, req)
    seed = req.seed if req.seed is not None else int(time.time()) % 10_000_000

    # Split the text into pages by measuring how much fits on one page.
    engine_pages = _paginate(req, renderer)
    pages = []
    for i, chunk in enumerate(engine_pages):
        if i >= max_pages:
            break
        pages.append(
            renderer.render(
                chunk,
                seed=seed,
                page_index=i,
                layout=req.layout,
                jitter=req.jitter,
                errors=req.errors,
                paper=req.paper,
                perspective=req.perspective,
                ink=req.ink,
                font_path=req.font_path,
            )
        )
    return pages, seed


def _paginate(req: RenderRequest, renderer: PageRenderer) -> list[str]:
    """Split text into per-page chunks using the layout engine."""
    from engine.layout import LayoutEngine

    import random

    lay = req.layout
    usable_h = lay.height - lay.margin_top - lay.margin_bottom
    if usable_h <= 0:
        return [req.text]
    lines_per_page = max(1, usable_h // max(1, lay.line_spacing))

    engine = LayoutEngine(
        registry=_registry,
        layout=lay,
        jitter=req.jitter,
        font_path=req.font_path,
        font_mix_paths=req.font_mix_paths,
        font_mix_rate=req.font_mix_rate,
        fallback_font_path=_registry.fallback_path,
    )
    rnd = random.Random(0)
    all_lines = engine._break_lines(req.text)
    pages = []
    for i in range(0, len(all_lines), lines_per_page):
        chunk = all_lines[i:i + lines_per_page]
        pages.append("\n".join("".join(c) for c in chunk))
    return pages or [""]


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------

@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> Response:
    """The browser asks for this on its own, so we answer it."""
    icon = WEB_DIR / "favicon.png"
    if icon.exists():
        return Response(icon.read_bytes(), media_type="image/png")
    return Response(status_code=204)


@app.get("/api/health")
def health() -> dict[str, Any]:
    """服务状态 + 工作台数据库里的统计。"""
    db_stats: dict[str, Any] = {}
    try:
        db_stats = store.stats()
    except Exception as exc:  # noqa: BLE001
        db_stats = {"error": str(exc)}
    return {
        "ok": True,
        "version": app.version,
        "name": "仿手写稿",
        "fonts": len(list(FONT_DIR.glob("*.ttf"))) if FONT_DIR.exists() else 0,
        "papers": len(list(PAPER_DIR.glob("*.png"))) if PAPER_DIR.exists() else 0,
        "default_font": _default_font(),
        "db": db_stats,
    }


def _font_metadata() -> dict[str, dict[str, Any]]:
    """字体元数据（名称 / 来源 / 风格 / 许可）。

    优先读工作台数据库 `handwriting_fonts`；库里没有再回落到
    `assets/fonts/handwriting/fonts.json`。
    """
    out: dict[str, dict[str, Any]] = {}
    try:
        for row in store.list_fonts():
            name = Path(row["path"]).name
            out[name] = {
                "family": row.get("family") or "",
                "note": row.get("note") or "",
                "style": row.get("style") or "",
                "licence": row.get("licence") or "unknown",
                "source": row.get("source") or "",
                "source_url": row.get("source_url") or "",
                "tags": row.get("tags") or "",
                "is_personal": row.get("is_personal"),
            }
    except Exception:  # noqa: BLE001
        out = {}

    if not out:
        path = config.FONT_META_FILE
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            fonts = data.get("fonts", {})
            if isinstance(fonts, dict):
                out = fonts
        except Exception:  # noqa: BLE001
            out = {}
    return out


@app.get("/api/fonts")
def fonts() -> list[dict[str, Any]]:
    """字体库清单。数据来自工作台统一数据库。"""
    out: list[dict[str, Any]] = []
    meta = _font_metadata()

    # 数据库里的字体（工作台登记过的）
    db_paths: set[str] = set()
    try:
        for row in store.list_fonts():
            p = Path(row["path"])
            db_paths.add(str(p))
            entry = {
                "id": row.get("id"),
                "name": row.get("name") or p.stem,
                "path": str(p),
                "family": row.get("family") or p.stem,
                "note": row.get("note", ""),
                "style": row.get("style", ""),
                "licence": row.get("licence", "unknown"),
                "source": row.get("source", ""),
                "source_url": row.get("source_url", ""),
                "tags": row.get("tags", ""),
                "is_personal": row.get("is_personal", 0),
                "exists": p.exists(),
            }
            out.append(entry)
    except Exception:  # noqa: BLE001
        out = []

    # 目录里还没登记的字体（直接扫盘补上）
    if FONT_DIR.exists():
        for p in sorted(FONT_DIR.iterdir()):
            if p.suffix.lower() not in (".ttf", ".otf", ".ttc"):
                continue
            if str(p) in db_paths:
                continue
            info = meta.get(p.name, {})
            entry = {
                "id": None,
                "name": info.get("note") or info.get("family") or p.stem,
                "path": str(p),
                "family": info.get("family") or p.stem,
                "note": info.get("note", ""),
                "style": info.get("style", ""),
                "licence": info.get("licence", "unknown"),
                "source": info.get("source", "") or "bundled",
                "source_url": info.get("source", ""),
                "tags": info.get("style", ""),
                "is_personal": 0,
                "exists": True,
            }
            out.append(entry)

    # 补上覆盖率
    for entry in out:
        if entry.get("glyphs"):
            continue
        try:
            cov = _registry.coverage(entry["path"])
            entry["glyphs"] = len(cov)
            entry["cjk"] = sum(1 for c in cov if 0x4E00 <= c <= 0x9FFF)
        except Exception:  # noqa: BLE001
            entry["glyphs"] = 0
            entry["cjk"] = 0

    # OFL 字体优先（可修改，安全默认）
    out.sort(key=lambda e: (e["licence"] != "ofl", e.get("style") or "", e.get("family") or ""))
    return out


@app.get("/api/punct/check")
def punct_check(font: str = "") -> dict[str, Any]:
    """检查一款字体的标点位置，并给出修正后的实测图。

    这是**实测**接口：把标点渲染出来，量它的墨迹落在哪里，
    跟汉字的墨迹框对比，给出「该在哪个角」与「实际在哪儿」。
    """
    from hub.modules.handwriting.engine.punct_metrics import PunctMetrics
    from hub.modules.handwriting.engine.punct_position import (
        LOWER_LEFT,
        UPPER_LEFT,
        UPPER_RIGHT,
        classify,
    )

    font_path = font or _default_font()
    if not font_path or not Path(font_path).exists():
        raise HTTPException(status_code=400, detail="字体不存在")

    metrics = PunctMetrics.get(font_path)
    ref = metrics.ref

    what = {
        LOWER_LEFT: "应落在字框左下",
        UPPER_RIGHT: "应落在字框右上",
        UPPER_LEFT: "应落在字框左上",
    }

    items: list[dict[str, Any]] = []
    for ch in "。，、；：“”（）《》":
        cls = classify(ch)
        if not cls:
            continue
        box = metrics.boxes.get(ch)
        if box is None:
            continue
        shift = metrics.offset_px(ch, 100.0)
        # 修正后（+shift）墨迹底相对汉字底的高度
        fixed_bottom = box.bottom + shift
        fixed_top = box.top + shift

        if cls == LOWER_LEFT:
            # 底与汉字底齐平 → 修正后 bottom ≈ ref.bottom
            dev = abs(fixed_bottom - ref.bottom) / max(ref.height, 1)
            value = f"底距汉字底 {fixed_bottom - ref.bottom:+.0f}px"
            status = "ok" if dev <= 0.08 else "warn"
        elif cls == UPPER_RIGHT:
            # 引号有两种合法画法：短引号（底在字高上部）/ 全高引号（顶与汉字顶齐）
            rel_bottom = (fixed_bottom - ref.top) / max(ref.height, 1)
            rel_top = (fixed_top - ref.top) / max(ref.height, 1)
            short_ok = 0.25 <= rel_bottom <= 0.62
            tall_ok = abs(rel_top) <= 0.10
            dev = 0.0 if (short_ok or tall_ok) else 1.0
            value = (
                f"底距汉字顶 {rel_bottom:.0%}"
                + ("（短引号）" if short_ok else
                   "（全高引号）" if tall_ok else "")
            )
            status = "ok" if (short_ok or tall_ok) else "warn"
        else:
            dev = abs(fixed_top - metrics.target_top(cls)) / max(ref.height, 1)
            value = f"顶距汉字顶 {fixed_top - ref.top:+.0f}px"
            status = "ok" if dev <= 0.10 else "warn"

        items.append({
            "char": ch,
            "class": cls,
            "what": what.get(cls, ""),
            "value": value,
            "status": status,
            "shift": round(shift, 1),
            "raw_bottom": round(box.bottom, 1),
            "raw_top": round(box.top, 1),
        })

    # 句号实心检查：渲染句号，看墨迹是不是空心环
    period_solid, period_note = _period_solidity(font_path)

    # 出图：修正前 / 修正后对照
    image = _punct_sample_image(font_path)
    if image:
        image = f"/api/output/{image}"

    family = Path(font_path).name
    return {
        "font": font_path,
        "font_name": family,
        "items": items,
        "period_solid": period_solid,
        "period_note": period_note,
        "image": image,
        "verdict": "pass" if all(i["status"] == "ok" for i in items) else "adjusted",
        "cjk_ref": {"top": round(ref.top, 1), "bottom": round(ref.bottom, 1)},
    }


def _period_solidity(font_path: str) -> tuple[bool, str]:
    """句号是实心还是空心环。

    空心环的墨迹外框里有洞：把洞填上之后面积会明显变大。
    实心点的填充前后面积几乎一样。
    """
    try:
        import numpy as np
        from PIL import Image, ImageDraw, ImageFont
        from scipy import ndimage
    except Exception as exc:  # noqa: BLE001
        return True, f"无法检查：{exc}"

    size = 160
    try:
        font = ImageFont.truetype(font_path, size)
    except Exception:  # noqa: BLE001
        return True, "字体无法加载"

    canvas = Image.new("L", (size * 2, size * 2), 0)
    ImageDraw.Draw(canvas).text((size // 2, size // 2), "。", font=font, fill=255)
    bbox = canvas.getbbox()
    if bbox is None:
        return True, "句号未渲染"

    crop = np.array(canvas.crop(bbox)) > 0
    filled = ndimage.binary_fill_holes(crop)
    hole_ratio = float((filled & ~crop).sum()) / max(int(crop.sum()), 1)

    if hole_ratio > 0.18:
        return False, f"空心环（洞占墨迹 {hole_ratio:.0%}）—— 渲染时会重绘为实心"
    return True, f"实心（洞占墨迹 {hole_ratio:.0%}）"


def _punct_sample_image(font_path: str) -> str:
    """出对照图：**修正前** / **修正后** 上下两栏。

    图里画出汉字的墨迹框（浅框）与标点的墨迹（深色），
    直观看出标点落在字框的哪个角。
    """
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception:  # noqa: BLE001
        return ""

    from hub.modules.handwriting.engine.punct_metrics import PunctMetrics
    from hub.modules.handwriting.engine.punct_position import classify

    out_dir = config.OUTPUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"punct_{int(time.time() * 1000)}.png"

    size = 84
    sample = "国。话，标《引“"

    try:
        font = ImageFont.truetype(font_path, size)
    except Exception:  # noqa: BLE001
        return ""

    metrics = PunctMetrics.get(font_path)
    ref = metrics.ref
    scale = size / max(metrics.size, 1)

    # 标注文字用系统黑体（PIL 自带字体没有汉字）
    label_font = None
    for cand in (
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
    ):
        if Path(cand).exists():
            try:
                label_font = ImageFont.truetype(cand, 17)
                break
            except Exception:  # noqa: BLE001
                continue

    pad_x = 24
    pad_y = 34
    col_w = len(sample) * size + pad_x * 2
    bar_h = size + pad_y + 26

    img = Image.new("RGB", (col_w, bar_h * 2 + 10), (255, 255, 255))
    d = ImageDraw.Draw(img)

    for row, mode in enumerate(("before", "after")):
        y0 = row * (bar_h + 10)
        d.rectangle([0, y0, col_w, y0 + bar_h], fill=(255, 255, 255))
        label = "修正前（字体原样）" if mode == "before" else "修正后（按实测值对齐）"
        if label_font:
            d.text((pad_x, y0 + 8), label, font=label_font, fill=(60, 70, 95))
        # 汉字的墨迹框
        ref_top = y0 + pad_y + ref.top * scale
        ref_bottom = y0 + pad_y + ref.bottom * scale
        d.rectangle([pad_x, ref_top, pad_x + size, ref_bottom],
                    outline=(205, 214, 232))
        # 汉字底基线
        d.line([pad_x, ref_bottom, col_w - pad_x, ref_bottom],
               fill=(225, 150, 150))
        if label_font:
            d.text((col_w - pad_x - 62, ref_bottom - 14), "汉字底",
                   font=label_font, fill=(200, 120, 120))

        x = pad_x
        for ch in sample:
            shift = 0
            if mode == "after":
                shift = metrics.offset_px(ch, size)
            d.text((x, y0 + pad_y + shift), ch, font=font, fill=(24, 30, 46))
            if classify(ch) and shift:
                # 微调量：绿线标出移动后的位置
                d.line([x, y0 + pad_y + shift, x + size, y0 + pad_y + shift],
                       fill=(110, 190, 140))
            x += size

    img.save(path)
    return path.name



@app.get("/api/history")
def history(limit: int = 30) -> dict[str, Any]:
    """使用记录：任务流水 + 会话。数据在工作台统一数据库里。"""
    try:
        return {
            "tasks": store.list_tasks(limit),
            "sessions": store.list_sessions(limit),
            "stats": store.stats(),
        }
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/templates")
def templates() -> list[dict[str, Any]]:
    """稿纸 / 试卷模板清单（工作台数据库）。"""
    try:
        return store.list_templates()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/papers")
def papers() -> list[dict[str, Any]]:
    out = []
    if PAPER_DIR.exists():
        for p in sorted(PAPER_DIR.glob("*.png")):
            try:
                from PIL import Image

                with Image.open(p) as im:
                    w, h = im.size
            except Exception:
                w = h = 0
            out.append({"name": p.stem, "path": str(p), "width": w, "height": h})
    return out

@app.get("/api/paper")
def paper_image(path: str) -> Response:
    """Serve a paper background image for the preview thumbnail."""
    p = Path(path).resolve()
    try:
        p.relative_to(PAPER_DIR.resolve())
    except ValueError:
        raise HTTPException(status_code=403, detail="path outside the papers directory")
    if not p.exists():
        raise HTTPException(status_code=404, detail="paper not found")
    return FileResponse(str(p), media_type="image/png")


@app.post("/api/pdf/background")
async def pdf_background(file: UploadFile = File(...), dpi: int = Form(200)) -> dict[str, Any]:
    """Rasterise a PDF into page images usable as paper backgrounds.

    This is how you fill in a printed exam paper or lab report: upload the
    PDF, then draw handwriting into the boxes.
    """
    import pypdfium2 as pdfium

    data = await file.read()
    src = UPLOAD_DIR / f"pdf_{int(time.time() * 1000)}.pdf"
    src.write_bytes(data)

    out_dir = UPLOAD_DIR / f"pdfpages_{int(time.time() * 1000)}"
    out_dir.mkdir(parents=True, exist_ok=True)

    try:
        pdf = pdfium.PdfDocument(str(src))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"cannot open PDF: {exc}") from exc

    pages = []
    for i in range(len(pdf)):
        page = pdf[i]
        bitmap = page.render(scale=dpi / 72)
        img = bitmap.to_pil().convert("RGB")
        path = out_dir / f"page{i + 1}.png"
        img.save(path)
        pages.append({"index": i, "path": str(path), "width": img.width, "height": img.height})
        page.close()
    pdf.close()

    return {"pages": pages, "count": len(pages), "dpi": dpi}


@app.get("/api/synth/status")
def synth_status() -> dict[str, Any]:
    """How many characters can be composed out of radicals."""
    from engine.synth import _TABLE_PARTS

    return {
        "composable": len(_TABLE_PARTS),
        "note": "缺字会优先用同一套手写字体的部件拼出来，其次回退到印刷体",
    }


@app.post("/api/synth/preview")
def synth_preview(payload: dict[str, Any]) -> Response:
    """Render the composed glyph of a character, for inspection."""
    from engine.synth import synthesize_glyph

    char = str(payload.get("char", ""))[:1]
    font_path = str(payload.get("font_path") or _default_font())
    if not char:
        raise HTTPException(status_code=400, detail="char is required")

    img = synthesize_glyph(char, font_path, size=256)
    if img is None:
        raise HTTPException(status_code=404, detail="this character cannot be composed")

    import io

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return Response(buf.getvalue(), media_type="image/png")


@app.post("/api/guides/detect")
async def detect_guides(
    file: UploadFile = File(...),
    axis: str = Form("horizontal"),
    min_contrast: float = Form(0.12),
) -> dict[str, Any]:
    """Find the ruled lines of a photographed sheet.

    The returned polylines can be fed straight back into the render request
    as ``perspective.line_guides``, and the handwriting will then follow
    the lines.
    """
    from engine.guides import detect_ruled_lines

    data = await file.read()
    src = UPLOAD_DIR / f"guides_{int(time.time() * 1000)}.png"
    src.write_bytes(data)

    from PIL import Image

    try:
        img = Image.open(src).convert("RGB")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"cannot read image: {exc}") from exc

    guides = detect_ruled_lines(
        img, axis=axis, min_contrast=min_contrast
    )
    return {
        "count": len(guides),
        "guides": [
            {"points": [[float(x), float(y)] for x, y in g.points]}
            for g in guides
        ],
    }


def _record_render(
    req: RenderRequest,
    seed: int,
    duration: float,
    kind: str = "render",
    output: str = "",
    pages: int = 1,
) -> None:
    """把一次渲染记进工作台数据库（不阻塞主流程，失败也不影响渲染）。"""
    try:
        store.record_task({
            "kind": kind,
            "text": req.text[:400],
            "chars": len(req.text),
            "font": Path(req.font_path).name if req.font_path else "",
            "paper": Path(req.paper.background_path).name
            if req.paper.background_path else "",
            "seed": seed,
            "pages": pages,
            "params": json.dumps(
                {
                    "layout": asdict(req.layout),
                    "jitter": asdict(req.jitter),
                    "errors": asdict(req.errors),
                    "ink": asdict(req.ink),
                    "font_mix": req.font_mix_paths,
                    "font_mix_rate": req.font_mix_rate,
                },
                ensure_ascii=False,
            ),
            "output": output,
            "duration_ms": int(duration * 1000),
            "status": "ok",
        })
    except Exception:  # noqa: BLE001
        pass


@app.post("/api/render")
def render(payload: dict[str, Any]) -> Response:
    """Render one page and return a PNG."""
    t0 = time.time()
    try:
        req = _build_request(payload)
        renderer = PageRenderer(_registry, req)
        seed = req.seed if req.seed is not None else int(time.time()) % 10_000_000

        # A preview renders only the first page.
        page_text = req.text
        if not req.text and req.regions:
            page_text = ""

        img = renderer.render(
            page_text,
            seed=seed,
            page_index=req.page_start,
            layout=req.layout,
            jitter=req.jitter,
            errors=req.errors,
            paper=req.paper,
            perspective=req.perspective,
            ink=req.ink,
            font_path=req.font_path,
        )
        # Regions are drawn on top of the base page.
        if req.regions:
            img = _draw_regions(img, req, seed)

        buf = io.BytesIO()
        img.save(buf, format="PNG")

        # 记一条任务到工作台数据库
        _record_render(req, seed, time.time() - t0, "render")

        return Response(
            content=buf.getvalue(),
            media_type="image/png",
            headers={"X-Seed": str(seed)},
        )
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _draw_regions(img, req: RenderRequest, seed: int):
    """Render text placed in explicit boxes on the page."""
    from PIL import Image, ImageDraw

    from engine.layout import LayoutEngine

    import random

    result = img.convert("RGBA")
    for region in req.regions:
        if region.page != req.page_start:
            continue
        if not region.text.strip():
            continue

        font_path = region.font_path or req.font_path
        lay = req.layout
        # Region-local layout: the box becomes the text column.
        region_layout = LayoutParams(
            width=region.width,
            height=region.height,
            dpi=lay.dpi,
            margin_top=0,
            margin_bottom=0,
            margin_left=0,
            margin_right=0,
            font_size=int(region.overrides.get("font_size", lay.font_size)),
            line_spacing=int(region.overrides.get("line_spacing", lay.line_spacing)),
            word_spacing=lay.word_spacing,
            align=region.overrides.get("align", lay.align),
            first_line_indent=int(
                region.overrides.get("first_line_indent", 0)
            ),
        )
        region_jitter = req.jitter
        if region.role == "print":
            region_jitter = JitterParams()

        engine = LayoutEngine(
            registry=_registry,
            layout=region_layout,
            jitter=region_jitter,
            font_path=font_path,
            font_mix_paths=req.font_mix_paths,
            font_mix_rate=req.font_mix_rate,
            fallback_font_path=_registry.fallback_path,
        )
        rnd = random.Random(seed + region.x + region.y)
        lines = engine.layout_text(region.text, rnd)

        overlay = Image.new("RGBA", result.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        color = (*req.ink.color, 255)
        for line in lines:
            for p in line.placements:
                if p.char.isspace():
                    continue
                font = _registry.load(p.font_path, p.size)
                draw.text(
                    (region.x + p.x, region.y + p.y),
                    p.char,
                    fill=color,
                    font=font,
                )
        result.alpha_composite(overlay)
    return result


@app.post("/api/render/pdf")
def render_pdf(payload: dict[str, Any]) -> Response:
    """Render a whole document to a 300 DPI image-based PDF."""
    try:
        req = _build_request(payload)
        pages, seed = _render_pages(req)
        if not pages:
            raise HTTPException(status_code=400, detail="nothing to render")

        try:
            import img2pdf

            converted = []
            for p in pages:
                b = io.BytesIO()
                p.convert("RGB").save(b, format="PNG")
                converted.append(b.getvalue())
            data = img2pdf.convert(
                converted,
                layout_fun=img2pdf.get_layout_fun(
                    (img2pdf.in_to_pt(req.layout.width),
                     img2pdf.in_to_pt(req.layout.height))
                ),
            )
            media = "application/pdf"
        except Exception:
            data = _simple_pdf(pages, req.layout)
            media = "application/pdf"

        return Response(
            content=data,
            media_type=media,
            headers={
                "X-Seed": str(seed),
                "Content-Disposition": 'inline; filename="handwriting.pdf"',
            },
        )
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _simple_pdf(pages, layout: LayoutParams) -> bytes:
    """Minimal fallback PDF writer (one image per page)."""
    from PIL import Image

    out = io.BytesIO()
    images = []
    for p in pages:
        b = io.BytesIO()
        p.convert("RGB").save(b, format="JPEG", quality=92)
        images.append(b.getvalue())

    objects: list[bytes] = []

    def add(obj: bytes) -> int:
        objects.append(obj)
        return len(objects)

    n_pages = len(images)
    font_obj = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    pages_obj_id = len(objects) + 1
    objects.append(b"")  # placeholder for the Pages tree

    kids = []
    for img in images:
        stream_id = len(objects) + 1
        objects.append(b"")  # placeholder for the image stream
        content_id = len(objects) + 1
        content = (
            f"q {layout.width} 0 0 {layout.height} 0 0 cm /Im0 Do Q".encode()
        )
        objects.append(
            b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n"
            + content + b"\nendstream"
        )
        page_id = len(objects) + 1
        objects.append(
            (
                f"<< /Type /Page /Parent {pages_obj_id} 0 R "
                f"/MediaBox [0 0 {layout.width} {layout.height}] "
                f"/Resources << /XObject << /Im0 {stream_id} 0 R >> >> "
                f"/Contents {content_id} 0 R >>"
            ).encode()
        )
        kids.append(page_id)

    objects[pages_obj_id - 1] = (
        f"<< /Type /Pages /Count {n_pages} /Kids "
        f"[{' '.join(f'{k} 0 R' for k in kids)}] >>"
    ).encode()

    # Patch the image XObjects now that we know their ids.
    # (each image object was allocated right before its content stream)
    img_index = 0
    for i, obj in enumerate(objects):
        if obj == b"" and img_index < len(images):
            objects[i] = (
                b"<< /Type /XObject /Subtype /Image /Width "
                + str(layout.width).encode()
                + b" /Height " + str(layout.height).encode()
                + b" /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode"
                b" /Length " + str(len(images[img_index])).encode() + b" >>\nstream\n"
                + images[img_index] + b"\nendstream"
            )
            img_index += 1

    out.write(b"%PDF-1.4\n")
    offsets = [0]
    for i, obj in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")

    xref_pos = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n".encode())
    out.write(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n"
        f"{xref_pos}\n%%EOF\n".encode()
    )
    return out.getvalue()


@app.post("/api/docx")
async def docx(file: UploadFile = File(...)) -> dict[str, Any]:
    """Extract text and structure from a .docx, plus fill-in regions."""
    from engine.docx import layout_regions, parse_docx

    try:
        data = await file.read()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail="could not read upload") from exc

    path = UPLOAD_DIR / f"upload_{int(time.time() * 1000)}.docx"
    path.write_bytes(data)

    try:
        content = parse_docx(path)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=400,
            detail=f"could not parse docx: {exc}",
        ) from exc

    # Lay the fill-in regions out on a default A4 page.
    layout_regions(
        content.regions,
        page_width=2480,
        page_height=3508,
        margin_left=200,
        margin_top=200,
        columns=1,
        row_height=170,
    )

    result = content.to_dict()
    result["regions"] = [r.to_dict() for r in content.regions]
    return result


@app.post("/api/handwriting/recognise")
async def handwriting_recognise(
    file: UploadFile = File(...),
    sensitivity: float = Form(0.5),
) -> dict[str, Any]:
    """Read a photo of handwriting and locate every character.

    This does not need a printed grid: the writing can be on any paper.
    The recognition is done locally by RapidOCR, so nothing leaves the
    machine.
    """
    from engine.handwriting import recognise_photo, render_debug

    data = await file.read()
    src = UPLOAD_DIR / f"handwriting_{int(time.time() * 1000)}.png"
    src.write_bytes(data)

    from PIL import Image

    try:
        img = Image.open(src).convert("RGB")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=400, detail=f"cannot read the image: {exc}"
        ) from exc

    result = recognise_photo(img, sensitivity=sensitivity)

    if not result.lines and result.warnings:
        raise HTTPException(status_code=422, detail=result.warnings[0])

    # A picture with the characters marked, so the user can check.
    debug_path = UPLOAD_DIR / f"handwriting_debug_{int(time.time() * 1000)}.png"
    render_debug(img, result, str(debug_path))

    return {
        "lines": [
            {
                "text": line.text,
                "confidence": line.confidence,
                "chars": [
                    {
                        "char": c.char,
                        "x0": c.x0, "y0": c.y0,
                        "x1": c.x1, "y1": c.y1,
                    }
                    for c in line.chars
                ],
            }
            for line in result.lines
        ],
        "count": len(result.chars),
        "metrics": result.metrics.as_dict(),
        "debug_image": str(debug_path),
        "warnings": result.warnings,
    }


@app.post("/api/handwriting/build")
async def handwriting_build(
    file: UploadFile = File(...),
    family_name: str = Form("我的笔迹"),
    sensitivity: float = Form(0.5),
    smooth: float = Form(0.0018),
    install: bool = Form(True),
) -> dict[str, Any]:
    """Build a TrueType font from a photo of handwriting."""
    sys_path = str(config.MODULE_DIR / "tools")
    import sys as _sys

    if sys_path not in _sys.path:
        _sys.path.insert(0, sys_path)

    from make_my_font import build_font  # type: ignore
    from engine.handwriting import recognise_photo

    data = await file.read()
    src = UPLOAD_DIR / f"handwriting_{int(time.time() * 1000)}.png"
    src.write_bytes(data)

    from PIL import Image

    try:
        img = Image.open(src).convert("RGB")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=400, detail=f"cannot read the image: {exc}"
        ) from exc

    result = recognise_photo(img, sensitivity=sensitivity)
    if not result.lines:
        raise HTTPException(
            status_code=422,
            detail=(result.warnings or ["no writing was found in the photo"])[0],
        )

    # The font's file name comes from the family name.
    safe = "".join(
        c for c in family_name if c.isalnum() or c in "-_"
    ) or "MyHand"
    out = FONT_DIR / f"{safe}.ttf"

    try:
        info = build_font(
            result, img, out,
            family_name=family_name,
            smooth=smooth,
        )
    except SystemExit as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    # Make it available straight away.
    if install:
        try:
            _registry._cache.clear()  # noqa: SLF001
        except Exception:
            pass

    return {
        "glyphs": info["glyphs"],
        "chars": info["chars"],
        "skipped": [
            {"char": c, "reason": r} for c, r in info["skipped"]
        ],
        "path": str(out),
        "family": family_name,
        "lines": [line.text for line in result.lines],
    }


@app.post("/api/font/extract")
async def font_extract(
    file: UploadFile = File(...),
    rows: int = Form(10),
    cols: int = Form(10),
    template: str = Form(""),
) -> dict[str, Any]:
    """Build a personal handwriting font from a photo of a filled grid."""
    sys_path = str(config.MODULE_DIR / "tools")
    import sys as _sys

    if sys_path not in _sys.path:
        _sys.path.insert(0, sys_path)

    from extract_glyphs import (  # type: ignore
        assign_from_template,
        binarize,
        extract_glyphs,
    )

    data = await file.read()
    src = UPLOAD_DIR / f"glyphs_{int(time.time() * 1000)}.png"
    src.write_bytes(data)

    from PIL import Image

    img = Image.open(src).convert("L")
    mask = binarize(img)

    chars = [c for c in template if not c.isspace()]
    if not chars:
        raise HTTPException(
            status_code=400,
            detail="template is required: list the characters in reading order",
        )
    if len(chars) != rows * cols:
        raise HTTPException(
            status_code=400,
            detail=f"template has {len(chars)} characters but grid is {rows}x{cols}",
        )

    cells = assign_from_template(img, template, rows, cols, mask)
    out_dir = UPLOAD_DIR / f"glyphs_{int(time.time() * 1000)}"
    written, problems = extract_glyphs(img, cells, out_dir)

    return {
        "written": written,
        "total": len(cells),
        "problems": [{"char": c, "reason": r} for c, r in problems],
        "glyph_dir": str(out_dir),
    }


# ---------------------------------------------------------------------------
# Static web UI
# ---------------------------------------------------------------------------

if WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

# 产物目录（标点实测图、渲染输出）——只读挂载
if OUTPUT_DIR.exists():
    app.mount("/api/output", StaticFiles(directory=str(OUTPUT_DIR)), name="output")


@app.get("/")
def index() -> FileResponse:
    page = WEB_DIR / "index.html"
    if page.exists():
        return FileResponse(str(page))
    return JSONResponse({"error": "web UI not found"}, status_code=404)


from docx import Document  # noqa: E402  (imported late to keep startup fast)
