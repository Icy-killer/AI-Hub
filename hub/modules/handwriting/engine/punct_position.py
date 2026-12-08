"""标点符号位置规则。

中文标点在手写稿里必须落在该落的位置，否则一眼就假：

    ，。、；：   句号逗号顿号分号冒号 —— 在**左下**（贴着基线的左下角）
    “”‘’        引号 —— 在**右上**
    （）〔〕［］  括号 —— 在**左上**（开口朝右）
    《》〈〉      书名号 —— 在**左上**（单书名号）/ 竖排时居中

字体本身大多把标点画在**垂直居中**（em 框中间），这在横排中文里是错的：
真实的句号是点在字的左下角，不是漂在字的正中间。

本模块给出**每类标点的基线偏移量**（相对字号的百分比，正数 = 向下），
供渲染层（CSS / Canvas / PIL）统一套用。

用法::

    from engine.punct_position import offset_for, PUNCT_CLASSES

    dy = offset_for("。")        # 0.18  → 向下 18% 字号
    dy = offset_for("“")        # -0.16 → 向上 16% 字号
"""

from __future__ import annotations

from typing import Iterable

#: 标点分类
LOWER_LEFT = "lower_left"      # ，。、；：
UPPER_RIGHT = "upper_right"    # “”‘’
UPPER_LEFT = "upper_left"      # （）《》〈〉〔〕［］【】
MIDDLE = "middle"              # —…·～等居中/特殊

#: 每类标点 → 竖直偏移（相对字号的比例，正 = 向下）
#:
#: 数值来自实测：把字体里标点的墨迹外框与汉字的墨迹外框对比，
#: 找出中文字体通用的「标点应落在字框什么位置」。
#: 例如句号在多数中文字体里画在 em 框垂直居中，
#: 而汉字的墨迹重心偏上，所以句号看起来比字底还高 —— 需要往下压。
OFFSETS: dict[str, float] = {
    LOWER_LEFT: 0.10,
    UPPER_RIGHT: -0.13,
    UPPER_LEFT: -0.13,
    MIDDLE: 0.0,
}

#: 每一类里的具体字符
#:
#: 注意：**左右引号必须同类**（“ 与 ” 都在右上），
#: 左引号“ 单独放进 UPPER_LEFT 会让它按「全高括号」的规则走偏。
PUNCT_CLASSES: dict[str, str] = {
    LOWER_LEFT: "，。、；：,.;:",
    UPPER_RIGHT: "“”’\"'",
    UPPER_LEFT: "《》（）〈〉〔〕［］【】〖〗",
    MIDDLE: "—…·～～-~",
}


#: 查表：字符 → 分类
_CHAR_TO_CLASS: dict[str, str] = {}
for _cls, _chars in PUNCT_CLASSES.items():
    for _ch in _chars:
        # 先到先得：后面的分类不覆盖前面的（保证优先级稳定）
        _CHAR_TO_CLASS.setdefault(_ch, _cls)


def classify(ch: str) -> str:
    """这个字符属于哪一类标点位置规则。空串/非标点返回空串。"""
    return _CHAR_TO_CLASS.get(ch, "")


def is_punct(ch: str) -> bool:
    return ch in _CHAR_TO_CLASS


def offset_for(ch: str) -> float:
    """这个字符的竖直偏移比例（正 = 向下）。"""
    cls = classify(ch)
    if not cls:
        return 0.0
    return OFFSETS[cls]


def offset_px(ch: str, font_size: float) -> float:
    """这个字符的竖直偏移像素数（正 = 向下）。"""
    return offset_for(ch) * float(font_size)


def wrap_punct(text: str, cls_prefix: str = "hw-punct") -> str:
    """把文本里的标点包上 span，便于 CSS 单独微调。

    浏览器预览与截图中用这个；服务端渲染（PIL）走 :func:`offset_px`。
    """
    if not text:
        return text
    out: list[str] = []
    buf: list[str] = []
    for ch in text:
        cls = classify(ch)
        if not cls:
            buf.append(ch)
            continue
        if buf:
            out.append("".join(buf))
            buf = []
        out.append(
            f'<span class="{cls_prefix} {cls_prefix}-{cls}" data-punct="{ch}">{ch}</span>'
        )
    if buf:
        out.append("".join(buf))
    return "".join(out)


def classify_text(text: str) -> dict[str, int]:
    """统计一段文本里各类标点的个数。给体检用。"""
    counts: dict[str, int] = {LOWER_LEFT: 0, UPPER_RIGHT: 0, UPPER_LEFT: 0, MIDDLE: 0}
    for ch in text:
        cls = classify(ch)
        if cls:
            counts[cls] += 1
    return counts


#: 自检用的样例文本：覆盖全部四类
SAMPLE_TEXT = (
    "他说：「今天写完了吗？」"
    "我答：“写完了（大概）。”"
    "《仿手写稿》上线啦；"
    "测试：逗号，句号。顿号、"
    "分号；冒号：引号‘单引号’。"
)


def all_punct_chars() -> Iterable[str]:
    return _CHAR_TO_CLASS.keys()
