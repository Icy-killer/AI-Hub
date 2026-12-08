"""End-to-end tests for the handwriting engine.

Run with:  .venv/bin/python -m pytest tests/ -v
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core import FontRegistry, extract_strokes  # noqa: E402
from engine.layout import LayoutEngine  # noqa: E402
from engine.page import PageRenderer  # noqa: E402
from engine.types import (  # noqa: E402
    ErrorParams,
    InkParams,
    JitterParams,
    LayoutParams,
    PaperParams,
    RenderRequest,
)

# 字体搬到工作台共享资产目录了，路径从 config 推导
try:
    from hub.modules.handwriting import config as _hw_config
    FONT = _hw_config.FONT_DIR / "Xiaolai-Regular.ttf"
except Exception:  # noqa: BLE001
    FONT = ROOT / "assets" / "fonts" / "Xiaolai-Regular.ttf"
FALLBACK = "/System/Library/Fonts/STHeiti Medium.ttc"

pytestmark = pytest.mark.skipif(
    not FONT.exists(), reason="handwriting font not installed"
)


@pytest.fixture(scope="module")
def registry() -> FontRegistry:
    return FontRegistry(fallback_path=FALLBACK)


def make_request(**overrides) -> RenderRequest:
    req = RenderRequest(
        text="我能吞下玻璃而不伤身体。今天天气不错。",
        seed=42,
        font_path=str(FONT),
        layout=LayoutParams(
            width=900,
            height=400,
            font_size=48,
            line_spacing=72,
            margin_top=50,
            margin_bottom=50,
            margin_left=60,
            margin_right=60,
        ),
        jitter=JitterParams(
            perturb_x_sigma=1.0,
            perturb_y_sigma=1.0,
            perturb_theta_sigma=0.01,
            line_spacing_sigma=1.5,
            word_spacing_sigma=1.0,
        ),
        ink=InkParams(),
    )
    for k, v in overrides.items():
        setattr(req, k, v)
    return req


# ---------------------------------------------------------------------------
# Font registry
# ---------------------------------------------------------------------------

def test_font_coverage(registry: FontRegistry) -> None:
    cov = registry.coverage(str(FONT))
    assert len(cov) > 20000, "expected a broad CJK coverage"
    cjk = [c for c in cov if 0x4E00 <= c <= 0x9FFF]
    assert len(cjk) > 9000, "expected thousands of CJK glyphs"


def test_missing_chars_are_detected(registry: FontRegistry) -> None:
    # A private-use codepoint will not be in any font.
    missing = registry.missing(str(FONT), "你好")
    assert "" in missing
    assert "你" not in missing


# ---------------------------------------------------------------------------
# Stroke extraction
# ---------------------------------------------------------------------------

def test_stroke_extraction_splits_characters(registry: FontRegistry) -> None:
    from PIL import ImageDraw, ImageFont

    font = ImageFont.truetype(str(FONT), 96)
    mask = Image.new("1", (400, 160), 0)
    draw = ImageDraw.Draw(mask)
    draw.text((10, 10), "天", fill=1, font=font)

    strokes = extract_strokes(np.array(mask, dtype=bool))
    assert len(strokes) >= 1, "the glyph must produce at least one stroke"
    for s in strokes:
        assert len(s.xs) > 0
        assert s.xs.max() < 400 and s.ys.max() < 160


def test_stroke_extraction_empty() -> None:
    assert extract_strokes(np.zeros((50, 50), dtype=bool)) == []


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------

def test_line_breaking_respects_margins(registry: FontRegistry) -> None:
    lay = LayoutParams(
        width=900, height=400, font_size=48, line_spacing=72,
        margin_left=60, margin_right=60,
    )
    eng = LayoutEngine(registry, lay, JitterParams(), str(FONT))
    lines = eng._break_lines("我能吞下玻璃而不伤身体。今天天气不错，适合写手写作业。")
    assert len(lines) >= 2, "the text must wrap"
    for line in lines:
        w = eng._line_width(line, str(FONT), 48)
        # A line may exceed the margin by at most one punctuation mark.
        assert w <= (900 - 120) + 48, f"line too wide: {w}"


def test_closing_punctuation_does_not_start_a_line(registry: FontRegistry) -> None:
    lay = LayoutParams(
        width=600, height=400, font_size=48, line_spacing=72,
        margin_left=60, margin_right=60,
    )
    eng = LayoutEngine(registry, lay, JitterParams(), str(FONT))
    lines = eng._break_lines("测试文字内容测试文字内容测试文字内容。")
    for line in lines[1:]:
        assert line[0] not in "，。、；：？！）】》」』”’…·"


def test_layout_places_characters_in_order(registry: FontRegistry) -> None:
    import random

    lay = LayoutParams(width=900, height=400, font_size=48, line_spacing=72)
    eng = LayoutEngine(registry, lay, JitterParams(), str(FONT))
    lines = eng.layout_text("天地玄黄", random.Random(1))
    placed = [p.char for line in lines for p in line.placements]
    assert placed == list("天地玄黄")


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

def test_render_produces_ink(registry: FontRegistry) -> None:
    req = make_request()
    img = PageRenderer(registry, req).render(req.text, seed=42)
    arr = np.array(img.convert("L"))
    ink = (arr < 128).sum()
    assert ink > 500, f"expected visible ink, got {ink}"


def test_render_is_deterministic(registry: FontRegistry) -> None:
    req = make_request()
    r = PageRenderer(registry, req)
    a = np.array(r.render(req.text, seed=42).convert("L"))
    b = np.array(r.render(req.text, seed=42).convert("L"))
    assert np.array_equal(a, b), "same seed must give identical output"


def test_different_seed_gives_different_output(registry: FontRegistry) -> None:
    req = make_request()
    r = PageRenderer(registry, req)
    a = np.array(r.render(req.text, seed=1).convert("L"))
    b = np.array(r.render(req.text, seed=2).convert("L"))
    assert not np.array_equal(a, b), "different seeds must differ"


def test_text_stays_inside_the_margins(registry: FontRegistry) -> None:
    req = make_request()
    img = PageRenderer(registry, req).render(req.text, seed=42)
    arr = np.array(img.convert("L"))
    cols = np.nonzero((arr < 140).any(axis=0))[0]
    assert cols.min() >= req.layout.margin_left - 20
    assert cols.max() <= req.layout.width - req.layout.margin_right + 20


def test_jitter_changes_the_output(registry: FontRegistry) -> None:
    plain = make_request(jitter=JitterParams())
    wobbly = make_request(
        jitter=JitterParams(perturb_x_sigma=2.0, perturb_y_sigma=2.0,
                            perturb_theta_sigma=0.02)
    )
    a = np.array(
        PageRenderer(registry, plain).render(plain.text, seed=42).convert("L")
    )
    b = np.array(
        PageRenderer(registry, wobbly).render(wobbly.text, seed=42).convert("L")
    )
    assert not np.array_equal(a, b), "jitter must change the rendering"


def test_miswrite_adds_strike_marks(registry: FontRegistry) -> None:
    clean = make_request(errors=ErrorParams(miswrite_rate=0.0))
    messy = make_request(errors=ErrorParams(miswrite_rate=0.25, strike_style="single"))
    a = np.array(
        PageRenderer(registry, clean).render(clean.text, seed=42).convert("L")
    )
    b = np.array(
        PageRenderer(registry, messy).render(messy.text, seed=42).convert("L")
    )
    assert not np.array_equal(a, b), "mistakes must change the rendering"


def test_paper_background_is_used(registry: FontRegistry) -> None:
    paper = ROOT / "assets" / "papers" / "A4-grid-red.png"  # 纸张仍在模块 assets 下
    if not paper.exists():
        pytest.skip("paper backgrounds not generated")
    req = make_request(
        paper=PaperParams(background_path=str(paper)),
        layout=LayoutParams(width=2480, height=3508, font_size=96, line_spacing=150,
                            margin_top=300, margin_bottom=300,
                            margin_left=320, margin_right=320),
    )
    img = PageRenderer(registry, req).render(req.text, seed=42)
    arr = np.array(img.convert("RGB"))
    # The red grid must be present in the background.
    red = ((arr[:, :, 0].astype(int) - arr[:, :, 2].astype(int)) > 25).sum()
    assert red > 1000, "expected the red grid to show through"


def test_transparent_background(registry: FontRegistry) -> None:
    req = make_request(transparent_background=True)
    img = PageRenderer(registry, req).render(req.text, seed=42)
    arr = np.array(img.convert("RGBA"))
    assert arr[:, :, 3].min() == 0, "the corners must stay transparent"
    assert arr[:, :, 3].max() > 0, "the ink must be visible"


def test_advanced_effects_do_not_break_the_page(registry: FontRegistry) -> None:
    req = make_request(
        jitter=JitterParams(
            perturb_x_sigma=1.5, perturb_y_sigma=1.5, perturb_theta_sigma=0.012,
            baseline_drift=6, pressure_strength=0.6, ink_bleed=0.3,
            ink_sinking=0.4, stroke_width_jitter=0.3,
            inertia_enabled=True, inertia_strength=0.4,
        )
    )
    img = PageRenderer(registry, req).render(req.text, seed=42)
    arr = np.array(img.convert("L"))
    ink = (arr < 128).sum()
    assert ink > 500, "the text must still be there"
    # The strokes must not have flown apart: the ink should stay within a
    # sensible band of the text area.
    rows = np.nonzero((arr < 140).any(axis=1))[0]
    assert rows.max() < req.layout.height


# ---------------------------------------------------------------------------
# Personal handwriting font
# ---------------------------------------------------------------------------

def test_extract_glyphs_and_build_font(tmp_path: Path) -> None:
    """The full personal-handwriting pipeline, on a synthetic grid."""
    sys.path.insert(0, str(ROOT / "tools"))
    from extract_glyphs import assign_from_template, binarize, extract_glyphs
    from build_font import build_font

    import random

    chars = list("天地玄黄宇宙洪荒日月盈昃辰宿列张寒来暑往秋收冬藏闰余成岁律吕调阳云腾致雨露结为霜")[:40]
    rows, cols = 4, 10
    cell = 100
    W, H = cols * cell, rows * cell

    img = Image.new("L", (W, H), 250)
    from PIL import ImageDraw, ImageFont

    draw = ImageDraw.Draw(img)
    for c in range(cols + 1):
        draw.line([(c * cell, 0), (c * cell, H)], fill=180, width=2)
    for r in range(rows + 1):
        draw.line([(0, r * cell), (W, r * cell)], fill=180, width=2)

    rnd = random.Random(7)
    f = ImageFont.truetype(str(FONT), 70)
    for i, ch in enumerate(chars):
        r, c = divmod(i, cols)
        bb = f.getbbox(ch)
        x = c * cell + (cell - (bb[2] - bb[0])) // 2 + rnd.randint(-4, 4)
        y = r * cell + (cell - (bb[3] - bb[1])) // 2 + rnd.randint(-4, 4)
        draw.text((x, y), ch, fill=25, font=f)

    mask = binarize(img)
    cells = assign_from_template(img, "".join(chars), rows, cols, mask)
    written, problems = extract_glyphs(img, cells, tmp_path / "glyphs")
    assert written == len(chars), f"problems: {problems}"

    result = build_font(tmp_path / "glyphs", tmp_path / "mine.ttf", "我的笔迹")
    assert result["glyphs"] == len(chars)

    # The font must render the characters back.
    made = ImageFont.truetype(str(tmp_path / "mine.ttf"), 64)
    out = Image.new("L", (len(chars) * 70, 90), 255)
    d = ImageDraw.Draw(out)
    for i, ch in enumerate(chars):
        d.text((i * 70 + 4, 8), ch, fill=0, font=made)
    arr = np.array(out)
    assert (arr < 128).sum() > len(chars) * 50, "the font must render ink"


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------

def test_service_health_and_render() -> None:
    """Smoke test the HTTP service in-process."""
    fastapi_testclient = pytest.importorskip("fastapi.testclient")
    from server.app import app

    client = fastapi_testclient.TestClient(app)

    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["ok"] is True

    r = client.get("/api/fonts")
    assert r.status_code == 200
    assert len(r.json()) >= 1

    r = client.post(
        "/api/render",
        json={
            "text": "测试文本",
            "seed": 1,
            "font_path": str(FONT),
            "layout": {"width": 600, "height": 300, "font_size": 40},
        },
    )
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"
    img = Image.open(__import__("io").BytesIO(r.content))
    assert img.size == (600, 300)


# ---------------------------------------------------------------------------
# Line guides
# ---------------------------------------------------------------------------

def test_detect_ruled_lines() -> None:
    """The ruled lines of a lined sheet must be found."""
    from engine.guides import detect_ruled_lines

    img = Image.new("RGB", (1200, 800), (250, 248, 242))
    from PIL import ImageDraw

    draw = ImageDraw.Draw(img)
    for y in range(100, 720, 90):
        draw.line([(40, y), (1160, y)], fill=(200, 205, 225), width=2)

    guides = detect_ruled_lines(img, axis="horizontal")
    assert len(guides) >= 5, f"expected several rules, got {len(guides)}"
    ys = sorted(g.curve[0][1] for g in guides)
    # The rules are evenly spaced.
    gaps = [ys[i + 1] - ys[i] for i in range(len(ys) - 1)]
    assert all(abs(g - 90) < 12 for g in gaps), f"unexpected spacing: {gaps}"


def test_line_guide_curve_and_slope() -> None:
    from engine.guides import LineGuide

    guide = LineGuide(points=[(0, 100), (100, 110), (200, 100)])
    assert guide.curve
    # The curve passes through the middle of the marked points.
    assert abs(guide.y_at(100) - 110) < 3
    # The slope is near zero at the ends of a symmetric bump.
    assert abs(guide.slope_at(100)) < 0.05


def test_render_follows_the_guides(registry: FontRegistry) -> None:
    """The writing must land on the ruled lines."""
    from engine.guides import LineGuide

    guides = [
        LineGuide(points=[(0, 200), (900, 200)]),
        LineGuide(points=[(0, 300), (900, 300)]),
    ]
    polys = [[list(p) for p in g.points] for g in guides]

    req = make_request(
        text="我能吞下玻璃",
        layout=LayoutParams(
            width=900, height=400, font_size=48, line_spacing=100,
            margin_top=140, margin_bottom=0, margin_left=60, margin_right=60,
        ),
    )
    req.perspective.line_guides = polys

    img = PageRenderer(registry, req).render(req.text, seed=42)
    arr = np.array(img.convert("L"))
    rows = np.nonzero((arr < 140).any(axis=1))[0]
    assert len(rows) > 0
    # The ink must sit near the guides (200 and 300), not at the margin.
    assert rows.min() > 130, f"the text did not follow the guides: {rows.min()}"


# ---------------------------------------------------------------------------
# Glyph synthesis
# ---------------------------------------------------------------------------

def test_missing_characters_are_found(registry: FontRegistry) -> None:
    from engine.synth import missing_characters

    missing = missing_characters("你好世界", str(FONT), registry)
    assert missing == [], f"the font should cover common characters: {missing}"


def test_decompose_uses_the_generated_table() -> None:
    from engine.synth import decompose

    # A character from the CJK Extension B block, outside the font's range.
    spec = decompose("\U00020005")
    assert spec is not None, "the extension character should be decomposable"
    assert spec.structure in ("lr", "tb", "enclose")
    assert len(spec.parts) >= 2


def test_synthesize_glyph_produces_ink(registry: FontRegistry) -> None:
    from engine.synth import synthesize_glyph

    img = synthesize_glyph("\U00020005", str(FONT), size=256, registry=registry)
    assert img is not None, "the glyph should be composable"
    arr = np.array(img)
    assert arr.max() > 0, "the composed glyph must have ink"
    # It must be a square em box.
    assert img.size == (256, 256)


def test_synthesized_character_appears_in_the_render(registry: FontRegistry) -> None:
    """A missing character must be written, not left blank."""
    text = "测试\U00020005字符"
    req = make_request(text=text)
    img = PageRenderer(registry, req).render(text, seed=42)
    arr = np.array(img.convert("L"))
    ink = (arr < 140).sum()
    assert ink > 1500, f"expected more ink, got {ink}"


def test_unsynthesizable_character_falls_back(registry: FontRegistry) -> None:
    """A character that cannot be composed still gets drawn (print font)."""
    text = "\U0010FFFF"
    req = make_request(text=text)
    img = PageRenderer(registry, req).render(text, seed=42)
    arr = np.array(img.convert("L"))
    # The print fallback draws a box or the character; either way there is
    # something on the page and the page does not crash.
    assert img.size == (req.layout.width, req.layout.height)


# ---------------------------------------------------------------------------
# Personal handwriting font
# ---------------------------------------------------------------------------

def _write_handwriting_photo(path: Path, lines: list[str]) -> None:
    """A photo-like image of handwriting, for the tests."""
    import random

    from PIL import ImageDraw, ImageFont

    font = ImageFont.truetype(str(FONT), 90)
    width = 1300
    height = 140 + 210 * len(lines) + 120
    img = Image.new("L", (width, height), 248)
    draw = ImageDraw.Draw(img)

    y = 140
    for text in lines:
        draw.text((90, y), text, fill=30, font=font)
        y += 210
    # The paper's ruled lines.
    for ly in range(230, height, 210):
        draw.line([(40, ly), (width - 40, ly)], fill=205, width=2)

    # Make it look like a photo: uneven light and a little noise.
    arr = np.array(img).astype(np.float32)
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    nx, ny = xx / (width - 1), yy / (height - 1)
    light = 1.0 + 0.12 * np.exp(-((nx - 0.35) ** 2 + (ny - 0.25) ** 2) / 0.4)
    arr = arr * light + np.random.default_rng(3).normal(0, 5, arr.shape)
    Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "L").convert("RGB").save(path)


def test_handwriting_recognition_finds_the_characters(tmp_path: Path) -> None:
    """The writing in a photo must be recognised and located."""
    pytest.importorskip("rapidocr_onnxruntime")
    from engine.handwriting import recognise_photo

    photo = tmp_path / "photo.png"
    _write_handwriting_photo(photo, ["今天天气不错", "写完作业就回家"])

    result = recognise_photo(Image.open(photo).convert("RGB"))
    assert not result.warnings, result.warnings
    assert len(result.lines) == 2, f"expected 2 lines, got {len(result.lines)}"

    # Every recognised character must have a box that holds some ink.
    for box in result.chars:
        assert box.char
        assert box.width > 4 and box.height > 4, f"{box.char} has no size"


def test_handwriting_split_matches_the_recognised_text(tmp_path: Path) -> None:
    """The characters we cut out must be the ones that were read."""
    pytest.importorskip("rapidocr_onnxruntime")
    from engine.handwriting import recognise_photo

    photo = tmp_path / "photo.png"
    _write_handwriting_photo(photo, ["今天天气不错"])

    result = recognise_photo(Image.open(photo).convert("RGB"))
    for line in result.lines:
        expected = "".join(c for c in line.text if not c.isspace())
        got = "".join(c.char for c in line.chars)
        assert got == expected, f"{got!r} != {expected!r}"


def test_baseline_is_measured_per_line(tmp_path: Path) -> None:
    """Each line of writing has its own baseline."""
    pytest.importorskip("rapidocr_onnxruntime")
    from engine.handwriting import recognise_photo

    photo = tmp_path / "photo.png"
    _write_handwriting_photo(photo, ["今天天气不错", "写完作业就回家"])

    result = recognise_photo(Image.open(photo).convert("RGB"))
    baselines = result.metrics.baselines
    assert len(baselines) >= 2, baselines
    # The second line's baseline must be well below the first one's.
    values = sorted(baselines.values())
    assert values[-1] - values[0] > 100, baselines


def test_build_font_from_a_photo(tmp_path: Path) -> None:
    """The whole pipeline: photo → recognisable font."""
    pytest.importorskip("rapidocr_onnxruntime")
    import sys

    sys.path.insert(0, str(ROOT / "tools"))
    from make_my_font import build_font
    from engine.handwriting import recognise_photo

    photo = tmp_path / "photo.png"
    _write_handwriting_photo(photo, ["今天天气不错", "写完作业就回家"])

    img = Image.open(photo).convert("RGB")
    result = recognise_photo(img)
    out = tmp_path / "mine.ttf"
    info = build_font(result, img, out, family_name="测试")

    assert info["glyphs"] >= 8, info
    assert out.exists() and out.stat().st_size > 2000

    # The font must load and render the characters it has.
    font = ImageFont.truetype(str(out), 64)
    for ch in info["chars"][:5]:
        tile = Image.new("L", (90, 90), 255)
        ImageDraw.Draw(tile).text((5, 5), ch, fill=0, font=font)
        arr = np.array(tile)
        assert (arr < 128).sum() > 30, f"{ch} rendered empty"


def test_contour_winding_keeps_the_holes(registry: FontRegistry) -> None:
    """A character with a hole must not come out as a solid block."""
    sys_path = str(ROOT / "tools")
    import sys

    if sys_path not in sys.path:
        sys.path.insert(0, sys_path)
    from make_my_font import trace_outline

    # A ring: an outline with a hole in the middle.
    mask = np.zeros((60, 60), dtype=bool)
    mask[10:50, 10:50] = True
    mask[20:40, 20:40] = False

    contours = trace_outline(mask)
    assert len(contours) == 2, f"expected an outer contour and a hole: {contours}"
    holes = [is_hole for _, is_hole in contours]
    assert True in holes and False in holes, holes


def test_character_tilt_is_applied(registry: FontRegistry) -> None:
    """Each character must lean on its own, not stand perfectly upright."""
    from engine.layout import LayoutEngine

    req = make_request()
    eng = LayoutEngine(
        registry=registry,
        layout=req.layout,
        jitter=JitterParams(char_rotate_sigma=0.09),
        font_path=str(FONT),
    )
    lines = eng.layout_text("今天天气不错", __import__("random").Random(1))
    angles = [p.angle for line in lines for p in line.placements]
    assert angles, "no characters were placed"
    # Not all zero: the characters really do lean.
    assert any(abs(a) > 0.001 for a in angles), angles
    # And they differ from each other.
    assert len({round(a, 4) for a in angles}) > 1, angles


def test_no_tilt_keeps_characters_upright(registry: FontRegistry) -> None:
    """With the tilt off, the characters stay upright."""
    from engine.layout import LayoutEngine

    req = make_request()
    eng = LayoutEngine(
        registry=registry,
        layout=req.layout,
        jitter=JitterParams(),
        font_path=str(FONT),
    )
    lines = eng.layout_text("今天天气不错", __import__("random").Random(1))
    angles = [p.angle for line in lines for p in line.placements]
    assert all(a == 0.0 for a in angles), angles


def test_tilt_changes_the_render(registry: FontRegistry) -> None:
    """The tilt must reach the picture."""
    flat = make_request(
        jitter=JitterParams(perturb_x_sigma=1.0, perturb_y_sigma=1.0),
    )
    tilted = make_request(
        jitter=JitterParams(
            perturb_x_sigma=1.0, perturb_y_sigma=1.0, char_rotate_sigma=0.12,
        ),
    )
    a = np.array(
        PageRenderer(registry, flat).render(flat.text, seed=42).convert("L")
    )
    b = np.array(
        PageRenderer(registry, tilted).render(tilted.text, seed=42).convert("L")
    )
    assert not np.array_equal(a, b), "the tilt must change the rendering"


# ---------------------------------------------------------------------------
# The web interface, checked in a real browser
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def live_server(tmp_path_factory):
    """The service, running for the duration of this module."""
    import socket
    import subprocess
    import sys
    import time
    import urllib.request

    port = 8778
    root = ROOT
    env = dict(os.environ)
    # 服务要 import hub 包，所以 PYTHONPATH 里要有工作台根目录
    # ROOT = <hub>/modules/handwriting -> 上三层才是 AI-Hub
    hub_root = str(ROOT.parent.parent.parent)
    env["PYTHONPATH"] = f"{root}{os.pathsep}{hub_root}"

    proc = subprocess.Popen(
        [
            sys.executable, "-m", "uvicorn", "server.app:app",
            "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning",
        ],
        cwd=str(root), env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    url = f"http://127.0.0.1:{port}"
    for _ in range(80):
        try:
            with urllib.request.urlopen(f"{url}/api/health", timeout=2) as r:
                if r.status == 200:
                    break
        except Exception:
            time.sleep(0.25)
    else:
        proc.terminate()
        raise RuntimeError("the service did not start")

    yield url

    proc.terminate()
    try:
        proc.wait(timeout=5)
    except Exception:
        proc.kill()


def test_the_web_interface_loads(live_server: str, tmp_path: Path) -> None:
    """The page must load without a JavaScript error, and show the fonts.

    A missing function used to break the whole page: the server answered
    every request, but the interface never drew a single font.
    """
    sys_path = str(ROOT / "tools")
    import sys

    if sys_path not in sys.path:
        sys.path.insert(0, sys_path)
    from check_ui import find_chrome

    if not find_chrome():
        pytest.skip("no Chrome on this machine")

    from check_ui import check

    shot = tmp_path / "ui.png"
    assert check(live_server, shot, timeout=6.0) == 0, "the interface check failed"
    assert shot.exists() and shot.stat().st_size > 1000


# ---------------------------------------------------------------------------
# The punctuation
# ---------------------------------------------------------------------------

def test_the_period_is_solid_ink_not_a_ring() -> None:
    """A period is a blob of ink, not the hollow ring the fonts draw."""
    import random

    from engine.punctuation import _is_solid, fix_punctuation

    # A hollow ring, like the fonts draw it.
    mask = np.zeros((30, 30), dtype=bool)
    yy, xx = np.mgrid[0:30, 0:30]
    dist = np.hypot(xx - 15, yy - 15)
    mask |= (dist <= 8) & (dist >= 4)

    assert not _is_solid(mask), "the test ring should have a hole"

    fixed = fix_punctuation(mask, "。", weight=3.0, rnd=random.Random(1))
    assert _is_solid(fixed), "the period must end up solid"
    assert fixed.sum() > mask.sum(), "the period should have more ink"


def test_the_period_shape_varies() -> None:
    """Two periods must not be the same shape."""
    import random

    from engine.punctuation import dot_mask

    mask = np.zeros((40, 40), dtype=bool)
    yy, xx = np.mgrid[0:40, 0:40]
    dist = np.hypot(xx - 20, yy - 20)
    mask |= (dist <= 9) & (dist >= 5)

    shapes = []
    for seed in range(6):
        out = dot_mask(mask, 3.0, random.Random(seed))
        assert out is not None
        shapes.append(out.sum())

    # The sizes should differ from one another.
    assert len(set(shapes)) > 1, shapes


def test_the_period_is_not_too_round() -> None:
    """A dot made by a pen is lumpy, not a circle."""
    import random

    from engine.punctuation import dot_mask

    mask = np.zeros((40, 40), dtype=bool)
    yy, xx = np.mgrid[0:40, 0:40]
    dist = np.hypot(xx - 20, yy - 20)
    mask |= (dist <= 9) & (dist >= 5)

    roundness = []
    for seed in range(8):
        out = dot_mask(mask, 3.0, random.Random(seed))
        ys, xs = np.nonzero(out)
        h = ys.max() - ys.min() + 1
        w = xs.max() - xs.min() + 1
        circle = np.pi * (h / 2) * (w / 2)
        roundness.append(out.sum() / circle)

    # A perfect circle would be 1.0; a pen's dot is well under that.
    assert min(roundness) < 0.95, roundness


def test_the_dotted_punctuation_gets_solid_dots() -> None:
    """The dots of ！？；： must be solid as well."""
    import random

    from engine.punctuation import fix_punctuation

    # A bar with a hollow ring under it: an exclamation mark.
    mask = np.zeros((60, 30), dtype=bool)
    mask[5:30, 13:17] = True
    yy, xx = np.mgrid[0:60, 0:30]
    dist = np.hypot(xx - 15, yy - 45)
    mask |= (dist <= 6) & (dist >= 3)

    fixed = fix_punctuation(mask, "！", weight=3.0, rnd=random.Random(1))
    # The ring must have been filled in.
    assert fixed.sum() > mask.sum(), (fixed.sum(), mask.sum())


def test_the_punctuation_ends_up_solid_in_the_render(registry: FontRegistry) -> None:
    """The whole page: the periods must be blobs of ink."""
    from scipy import ndimage

    text = "一。二。三。"
    req = make_request(text=text)
    img = PageRenderer(registry, req).render(text, seed=3).convert("L")
    ink = np.array(img) < 140

    labels, n = ndimage.label(ink, structure=np.ones((3, 3), dtype=bool))
    dots = 0
    for i in range(1, n + 1):
        ys, xs = np.nonzero(labels == i)
        h = ys.max() - ys.min() + 1
        w = xs.max() - xs.min() + 1
        if 4 <= h <= 24 and 4 <= w <= 24 and len(xs) < 400:
            # A solid dot: filling the holes adds almost nothing.
            filled = ndimage.binary_fill_holes(labels == i)
            if filled.sum() <= (labels == i).sum() * 1.15:
                dots += 1

    assert dots >= 3, f"only {dots} solid periods in the render"


# ---------------------------------------------------------------------------
# Curved strokes, flicks and per-character form
# ---------------------------------------------------------------------------

def test_the_curvature_bends_the_stroke() -> None:
    """A stroke must actually curve, not just move about."""
    import random

    from engine.core import Stroke, perturb_stroke

    # A straight horizontal line of pixels.
    xs = np.arange(0, 60, dtype=np.float64)
    ys = np.zeros(60, dtype=np.float64)
    stroke = Stroke(xs.astype(int), ys.astype(int), 0)

    flat = perturb_stroke(
        stroke, random.Random(1), 0.0, 0.0, 0.0, (0.0, 0.0)
    )
    bent = perturb_stroke(
        stroke, random.Random(1), 0.0, 0.0, 0.0, (0.0, 0.0),
        curvature=0.15,
    )

    # The bent stroke must not be a straight line any more.
    assert np.std(bent[1]) > 0.5, "the stroke did not bend"
    assert np.std(flat[1]) < 0.01


def test_the_flick_moves_the_end_of_the_stroke() -> None:
    """The flick must lift the end of the stroke away."""
    import random

    from engine.core import Stroke, perturb_stroke

    # A stroke with some thickness, so that it has a skeleton to work
    # with: a one-pixel line has nothing to bend.
    xs = np.arange(0, 60, dtype=np.float64)
    ys = np.tile([0.0, 1.0, 2.0, 1.0], 15)
    stroke = Stroke(xs.astype(int), ys.astype(int), 0)

    plain = perturb_stroke(
        stroke, random.Random(2), 0.0, 0.0, 0.0, (0.0, 0.0)
    )
    flicked = perturb_stroke(
        stroke, random.Random(2), 0.0, 0.0, 0.0, (0.0, 0.0),
        flick=0.25,
    )

    # The end of the stroke must have moved.
    move = np.hypot(
        flicked[0][-1] - plain[0][-1], flicked[1][-1] - plain[1][-1]
    )
    assert move > 1.0, f"the end only moved {move:.2f}px"


def test_the_same_character_looks_different_each_time(registry: FontRegistry) -> None:
    """Writing the same character twice must not give the same shape."""
    text = "我我我我我我我我"
    plain = make_request(text=text, jitter=JitterParams())
    varied = make_request(text=text, jitter=JitterParams(form_variation=0.1))

    a = np.array(
        PageRenderer(registry, plain).render(text, seed=11).convert("L")
    )
    b = np.array(
        PageRenderer(registry, varied).render(text, seed=11).convert("L")
    )
    assert not np.array_equal(a, b), "the form variation changed nothing"


def test_the_form_variation_keeps_the_characters_on_the_line(
    registry: FontRegistry,
) -> None:
    """Squashing a character must not move it off the baseline."""
    from scipy import ndimage

    text = "我我我"
    req = make_request(text=text, jitter=JitterParams(form_variation=0.12))
    img = PageRenderer(registry, req).render(text, seed=5).convert("L")
    ink = np.array(img) < 140

    labels, n = ndimage.label(ink, structure=np.ones((3, 3), dtype=bool))
    bottoms = []
    for i in range(1, n + 1):
        ys, xs = np.nonzero(labels == i)
        if len(xs) > 60:
            bottoms.append(ys.max())

    assert len(bottoms) >= 3, bottoms
    # The bottoms must all be within a few pixels of each other.
    assert max(bottoms) - min(bottoms) < 12, bottoms


def test_the_punctuation_sits_on_the_baseline(registry: FontRegistry) -> None:
    """The period must be at the bottom of the line, not floating above.

    Some fonts draw the period several pixels below the line where the
    characters stand.  The engine has to put it back on the line.
    """
    from scipy import ndimage

    text = "一。二。"
    req = make_request(text=text)
    img = PageRenderer(registry, req).render(text, seed=8).convert("L")
    ink = np.array(img) < 140

    labels, n = ndimage.label(ink, structure=np.ones((3, 3), dtype=bool))
    blobs = []
    for i in range(1, n + 1):
        ys, xs = np.nonzero(labels == i)
        blobs.append((int(xs.min()), int(ys.max())))

    blobs.sort()
    assert len(blobs) >= 3, blobs

    # The first blob is the bar of 一, and the second is the period that
    # follows it.  They must be level with each other.
    first_bar = blobs[0][1]
    period = blobs[1][1]
    assert abs(period - first_bar) < 12, (
        f"the period at {period} is not level with the bar at {first_bar}"
    )
