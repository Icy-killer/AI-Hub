"""手写模拟器本地服务 —— engine package."""

from .core import FontRegistry, Stroke, extract_strokes, render_ink
from .layout import LayoutEngine
from .page import PageRenderer
from .types import (
    ErrorParams,
    InkParams,
    JitterParams,
    LayoutParams,
    PaperParams,
    PerspectiveParams,
    Region,
    RenderRequest,
)

__all__ = [
    "FontRegistry",
    "Stroke",
    "extract_strokes",
    "render_ink",
    "LayoutEngine",
    "PageRenderer",
    "ErrorParams",
    "InkParams",
    "JitterParams",
    "LayoutParams",
    "PaperParams",
    "PerspectiveParams",
    "Region",
    "RenderRequest",
]
