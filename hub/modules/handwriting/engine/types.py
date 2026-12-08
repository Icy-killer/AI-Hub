"""Core data types for the handwriting simulation engine.

All parameters live here so that the CLI, HTTP service and the web UI
share one serialisable schema.  Every field is JSON-friendly: primitives,
lists and dicts only.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any


# --------------------------------------------------------------------------
# Layout / typography
# --------------------------------------------------------------------------

@dataclass
class LayoutParams:
    """Page geometry and character placement."""

    # canvas
    width: int = 2480          # A4 @300dpi (2480x3508)
    height: int = 3508
    dpi: int = 300

    # margins (px, in page space)
    margin_top: int = 180
    margin_bottom: int = 180
    margin_left: int = 200
    margin_right: int = 200

    # typography
    font_size: int = 64
    line_spacing: int = 96        # baseline-to-baseline
    word_spacing: int = 4         # extra gap between characters

    # alignment: left | center | right
    align: str = "left"
    first_line_indent: int = 0    # px; 0 = no indent

    # grid mode: when the background is a grid sheet, snap characters to cells
    grid_layout: bool = False
    grid_cell_width: int = 0
    grid_cell_height: int = 0


# --------------------------------------------------------------------------
# Random jitter (sigma = standard deviation of a gaussian, in px unless noted)
# --------------------------------------------------------------------------

@dataclass
class JitterParams:
    """Gaussian perturbation applied at character / stroke / page level."""

    # character level
    line_spacing_sigma: float = 0.0     # px, vertical position of the char
    word_spacing_sigma: float = 0.0     # px, horizontal advance
    font_size_sigma: float = 0.0        # ratio of font size, e.g. 0.03 = ±3%
    char_rotate_sigma: float = 0.0      # radians, whole-character tilt

    # stroke level
    perturb_x_sigma: float = 0.0        # px, per-stroke horizontal shift
    perturb_y_sigma: float = 0.0        # px, per-stroke vertical shift
    perturb_theta_sigma: float = 0.0    # radians, per-stroke rotation

    # page level
    page_offset_sigma: float = 0.0      # px, whole page drift

    # ink appearance
    stroke_width_jitter: float = 0.0    # 0..1, ink density variation
    ink_bleed: float = 0.0              # 0..1, edge feathering

    # advanced: motion inertia (see engine.inertia)
    inertia_enabled: bool = False
    inertia_strength: float = 0.0       # 0..1
    stroke_order_penalty: float = 0.0   # 0..1, penalise implausible stroke order

    # pen pressure: the ink density varies along each stroke
    pressure_strength: float = 0.0      # 0..1

    # the writing line sags and rises across the page
    baseline_drift: float = 0.0         # px

    # the ink sinks into the paper instead of sitting on top of it
    ink_sinking: float = 0.0            # 0..1

    # how much the shape of a character varies from one instance to the next
    form_variation: float = 0.0         # 0..1

    # How much each stroke bends, as a fraction of its length.  A real pen
    # does not draw straight lines: a stroke curves as it is pulled across
    # the paper.  0.06 means the middle of the stroke is pushed aside by
    # six per cent of the stroke's length.
    curvature: float = 0.0

    # How much the ends of a stroke flick away, as a fraction of the
    # stroke's length.  This is the 甩笔 — the flick of the pen when the
    # writer lifts it.
    flick: float = 0.0

    # How much each character differs from the others, so that no two
    # characters are written in exactly the same way.
    character_variation: float = 0.0    # 0..1


# --------------------------------------------------------------------------
# Errors / corrections (真实手写会写错)
# --------------------------------------------------------------------------

@dataclass
class ErrorParams:
    """Simulate real writing mistakes."""

    miswrite_rate: float = 0.0          # 0..1 probability a character is wrong

    # how the mistake is fixed
    #   above  = rewritten slightly above-right (default, like a real person)
    #   after  = rewritten later in the flow
    rewrite_mode: str = "above"

    # strike-through style: single | double | slash | cross
    strike_style: str = "single"

    # the wrong character itself: similar | opposite | random | custom
    wrong_char_mode: str = "similar"
    custom_wrong_chars: str = ""

    # realism
    strike_width_ratio: float = 0.9     # relative to glyph height
    strike_jitter: float = 0.0          # px, wobble of the strike line


# --------------------------------------------------------------------------
# Paper / background
# --------------------------------------------------------------------------

@dataclass
class PaperParams:
    """Background sheet selection and rendering."""

    # path to an image file (png/jpg/webp).  Empty = plain white
    background_path: str = ""
    background_color: tuple[int, int, int] = (255, 255, 255)

    # transparency of the background when compositing (0..1)
    background_alpha: float = 1.0

    # guide lines drawn over the sheet (for lined paper without an image)
    line_color: tuple[int, int, int] = (120, 150, 200)
    line_width: int = 1
    line_spacing: int = 0            # px between ruled lines; 0 = none
    line_margin_top: int = 0
    line_margin_bottom: int = 0

    # vertical ruled lines (grid paper)
    vertical_line_spacing: int = 0
    vertical_margin_left: int = 0
    vertical_margin_right: int = 0


# --------------------------------------------------------------------------
# Perspective calibration (photos of paper taken at an angle)
# --------------------------------------------------------------------------

@dataclass
class PerspectiveParams:
    """Map text onto a photographed sheet."""

    enabled: bool = False

    # four corner anchors in canvas pixel space, clockwise from top-left
    anchors: list[tuple[float, float]] = field(default_factory=list)

    # horizontal line guides: each entry is a polyline in canvas space
    line_guides: list[list[tuple[float, float]]] = field(default_factory=list)

    # per-line horizontal scale correction for keystone distortion
    auto_perspective: bool = True


# --------------------------------------------------------------------------
# Ink / brush
# --------------------------------------------------------------------------

@dataclass
class InkParams:
    """Ink colour and rendering style."""

    color: tuple[int, int, int] = (25, 30, 45)
    fill: bool = True               # solid glyphs vs outline-only
    brush: str = "pen"              # pen | marker | pencil | gel


# --------------------------------------------------------------------------
# Top-level render request
# --------------------------------------------------------------------------

@dataclass
class RenderRequest:
    """Everything needed to render a document."""

    text: str = ""
    seed: int | None = None
    layout: LayoutParams = field(default_factory=LayoutParams)
    jitter: JitterParams = field(default_factory=JitterParams)
    errors: ErrorParams = field(default_factory=ErrorParams)
    paper: PaperParams = field(default_factory=PaperParams)
    perspective: PerspectiveParams = field(default_factory=PerspectiveParams)
    ink: InkParams = field(default_factory=InkParams)

    # font selection
    font_path: str = ""
    font_mix_paths: list[str] = field(default_factory=list)
    font_mix_rate: float = 0.0       # 0..1 chance of using a mixed font

    # multi-page
    page_start: int = 0
    page_count: int = 1

    # output
    output_format: str = "png"       # png | pdf
    transparent_background: bool = False

    # regions: text placed in specific boxes on the page
    regions: list["Region"] = field(default_factory=list)


@dataclass
class Region:
    """A rectangular area on a page with its own text and parameter overrides."""

    x: int = 0
    y: int = 0
    width: int = 0
    height: int = 0
    text: str = ""
    page: int = 0
    role: str = "handwriting"        # handwriting | print | role1 | role2
    font_path: str = ""
    # parameter overrides; unset (None) means "follow the global setting"
    overrides: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Region":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})
