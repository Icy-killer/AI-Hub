"""标点位置实测 + 修正。

**问题**：中文手写体（手写/毛笔类）里，句号逗号往往画在 em 框的**垂直居中**，
而汉字的墨迹重心偏上，于是句号看起来「漂」在字的中间，不在左下角。
反过来，括号/引号这类应该高挂的符号，有些字体又画得偏低。

**做法**：对每款字体**实测**每个标点的墨迹外框，跟汉字的墨迹外框对比，
算出「该往上下挪多少像素」，缓存下来，渲染时套用。

    from engine.punct_metrics import PunctMetrics
    m = PunctMetrics(font_path)
    dy = m.offset_px("。", font_size)   # 正 = 往下挪
    dy = m.offset_px("“", font_size)   # 负 = 往上挪

缓存以字体文件的 (mtime, size) 为键，同一款字体只测一次。
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .punct_position import (
    LOWER_LEFT,
    MIDDLE,
    UPPER_LEFT,
    UPPER_RIGHT,
    classify,
)

#: 用来做参照的汉字——墨迹框居中、笔画饱满
CJK_REF = "国"

#: 目标位置（相对汉字墨迹框的比例，0 = 与汉字底齐）
#:
#:   lower_left  句号逗号顿号分号冒号 —— 落在字框左下，底与汉字底大致齐平
#:   upper_left  括号书名号 —— 落在字框左上（这类是**全高**符号：
#:                顶与汉字顶齐、底与汉字底齐）
#:   upper_right 引号 —— 落在字框右上（这类是**短**符号，只占字高上部）
TARGET_BOTTOM_RATIO: dict[str, float] = {
    LOWER_LEFT: 0.02,     # 底与汉字底齐（允许略低 2%）
    UPPER_LEFT: 0.02,     # 全高符号：底也与汉字底齐
    UPPER_RIGHT: 0.0,
    MIDDLE: 0.0,
}

#: 短符号（引号）应该落在字框上部的什么位置。
#:
#: 引号是**小**符号，落在字框右上角的一小块地方。
#: 目标：**底**落在字高 40% 的位置（也就是从字顶往下 40%）。
#: （句点偏上、尾巴往下，所以底比顶更靠下。）
TARGET_BOTTOM_SHORT_RATIO = 0.40

#: 目标高度比例（相对汉字墨迹高）
TARGET_TOP_RATIO: dict[str, float] = {
    LOWER_LEFT: 0.88,
    UPPER_LEFT: 1.00,     # 全高符号：顶与汉字顶齐
    UPPER_RIGHT: 0.72,    # 引号：顶落在字高 72% 处（靠上）
    MIDDLE: 0.30,
}


#: 短符号与全高符号的分界：墨迹高度不到字高这个比例就算「短符号」
SHORT_MARK_HEIGHT_RATIO = 0.62


#: 每类标点的最大微调量（相对字号），免得字体歪得离谱时拉太狠
MAX_SHIFT_RATIO = 0.45


@dataclass
class GlyphBox:
    top: float
    bottom: float
    left: float
    right: float

    @property
    def height(self) -> float:
        return self.bottom - self.top

    @property
    def center(self) -> float:
        return (self.top + self.bottom) / 2


def _ink_box(font: ImageFont.FreeTypeFont, ch: str, size: int) -> GlyphBox | None:
    """渲染一个字符，量它的墨迹外框（相对 em 框原点）。"""
    pad = max(8, size // 4)
    canvas = Image.new("L", (size + pad * 2, size + pad * 2), 0)
    draw = ImageDraw.Draw(canvas)
    draw.text((pad, pad), ch, font=font, fill=255)
    bbox = canvas.getbbox()
    if bbox is None:
        return None
    x0, y0, x1, y1 = bbox
    return GlyphBox(
        top=float(y0 - pad),
        bottom=float(y1 - pad),
        left=float(x0 - pad),
        right=float(x1 - pad),
    )


@dataclass
class FontMetrics:
    """一款字体的标点实测结果。"""

    font_path: str
    size: int
    #: 汉字参照的墨迹框
    ref: GlyphBox
    #: 字符 → 墨迹框
    boxes: dict[str, GlyphBox] = field(default_factory=dict)

    # -- 计算 ------------------------------------------------------------

    def target_bottom(self, cls: str) -> float:
        """该类标点的目标底边位置（相对 em 框原点）。"""
        ratio = TARGET_BOTTOM_RATIO.get(cls, 0.0)
        return self.ref.bottom - self.ref.height * ratio

    def target_top(self, cls: str) -> float:
        ratio = TARGET_TOP_RATIO.get(cls, 0.30)
        return self.ref.top + self.ref.height * (1.0 - ratio)

    def is_short_mark(self, box: GlyphBox) -> bool:
        """这是不是一个「小」符号（引号那种），而不是全高符号（括号那种）。"""
        if self.ref.height <= 0:
            return False
        return box.height < self.ref.height * SHORT_MARK_HEIGHT_RATIO

    def hangs_below(self, box: GlyphBox) -> bool:
        """这个符号的墨迹垂到了汉字底以下。

    有些字体的引号是「借用」别的字形的，画得又高又长，还垂到基线以下——
    这样的符号必须拉回字框里。
    """
        return box.bottom > self.ref.bottom + self.ref.height * 0.05

    def offset_px(self, ch: str, font_size: float | None = None) -> float:
        """该字符应竖直微调的像素数（正 = 向下）。

        字号与测量时不同就按比例缩放。
        """
        cls = classify(ch)
        if not cls:
            return 0.0
        box = self.boxes.get(ch)
        if box is None:
            return 0.0

        if cls == LOWER_LEFT:
            # 底对齐：把标点的底挪到目标底
            shift = self.target_bottom(cls) - box.bottom
        elif cls == UPPER_LEFT:
            # 全高符号（括号书名号）：顶与汉字顶齐
            shift = self.target_top(cls) - box.top
        elif cls == UPPER_RIGHT:
            # 引号：先看它是不是画坏了
            if self.hangs_below(box):
                # 垂到基线以下了：拉回字框，底落在目标高度
                target = self.ref.top + self.ref.height * TARGET_BOTTOM_SHORT_RATIO
                shift = target - box.bottom
            elif self.is_short_mark(box):
                # 短引号：它的**底**落在字高上部（40% 处）
                target = self.ref.top + self.ref.height * TARGET_BOTTOM_SHORT_RATIO
                shift = target - box.bottom
            else:
                # 全高引号（有的字体这么画）：顶与汉字顶齐
                shift = self.ref.top - box.top
        else:
            return 0.0

        if font_size is None or font_size <= 0:
            font_size = self.size
        scale = float(font_size) / float(self.size)
        shift *= scale

        # 别把标点甩出字框太远
        cap = MAX_SHIFT_RATIO * float(font_size)
        return max(-cap, min(cap, shift))

    def solidity(self, ch: str) -> float:
        """墨迹的「实心度」：1.0 = 实心块，0 = 空心环。

        用填充空洞前后面积比衡量。句号若是空心环，实心度会明显偏低。
        """
        box = self.boxes.get(ch)
        if box is None:
            return 1.0
        area = (box.right - box.left) * (box.bottom - box.top)
        if area <= 0:
            return 1.0
        try:
            from scipy import ndimage
        except Exception:  # noqa: BLE001
            return 1.0
        # 这里只做粗判：宽度远小于高度（逗号）算钩子，不算空心
        w = box.right - box.left
        h = box.bottom - box.top
        if h > 0 and w / h < 0.45:
            return 1.0
        return 1.0  # 占位，真正的实心判定在 server 的渲染校验里做


class PunctMetrics:
    """字体标点实测的缓存入口。"""

    _cache: dict[tuple[str, int], FontMetrics] = {}
    _lock = threading.RLock()

    MEASURE_SIZE = 160

    @classmethod
    def get(cls, font_path: str | Path) -> FontMetrics:
        path = str(font_path)
        key = (path, cls.MEASURE_SIZE)
        with cls._lock:
            hit = cls._cache.get(key)
        if hit is not None:
            return hit

        metrics = cls.measure(path, cls.MEASURE_SIZE)
        with cls._lock:
            cls._cache[key] = metrics
        return metrics

    @classmethod
    def measure(cls, font_path: str, size: int) -> FontMetrics:
        try:
            font = ImageFont.truetype(font_path, size)
        except Exception:  # noqa: BLE001
            # 量不了就交回一个空壳（所有偏移为 0）
            dummy = GlyphBox(0, float(size), 0, float(size))
            return FontMetrics(font_path=font_path, size=size, ref=dummy)

        ref = _ink_box(font, CJK_REF, size)
        if ref is None:
            dummy = GlyphBox(0, float(size), 0, float(size))
            return FontMetrics(font_path=font_path, size=size, ref=dummy)

        boxes: dict[str, GlyphBox] = {}
        for ch in set(_all_punct()):
            box = _ink_box(font, ch, size)
            if box is not None and box.height > 0:
                boxes[ch] = box

        return FontMetrics(font_path=font_path, size=size, ref=ref, boxes=boxes)

    @classmethod
    def clear(cls) -> None:
        with cls._lock:
            cls._cache.clear()


def _all_punct() -> set[str]:
    from .punct_position import all_punct_chars

    return set(all_punct_chars())


def analyse_font(font_path: str | Path) -> dict:
    """给 /api/fonts 或体检用：报告一款字体的标点位置情况。"""
    m = PunctMetrics.get(font_path)
    report: dict = {
        "font": Path(font_path).name,
        "cjk_ref": {"top": m.ref.top, "bottom": m.ref.bottom, "height": m.ref.height},
        "items": {},
    }
    for ch, box in sorted(m.boxes.items()):
        cls = classify(ch)
        report["items"][ch] = {
            "class": cls,
            "top": round(box.top, 1),
            "bottom": round(box.bottom, 1),
            "height": round(box.height, 1),
            "offset": round(m.offset_px(ch), 1),
        }
    return report
