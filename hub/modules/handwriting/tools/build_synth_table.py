#!/usr/bin/env python3
"""Build the component table used by ``engine/synth.py``.

The table says how each character can be composed from simpler parts.  We
derive it from the Unicode Cangjie codes, which describe a character's
structure:

* a 2-letter code  -> left-right structure
* a 3-letter code  -> top-bottom structure
* repeated letters -> the same part twice

The Cangjie letter is then resolved to a character the handwriting font
actually has, so the composed glyph is made of real strokes of the same
hand.

Usage:

    .venv/bin/python tools/build_synth_table.py \
        --cangjie /tmp/cangjie.json --out engine/synth_data.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core import FontRegistry  # noqa: E402

#: Cangjie letters that stand for a whole character rather than a radical.
#: These are the ones we prefer, because they are ordinary characters that
#: the handwriting font is guaranteed to have.
LETTER_TO_CHAR: dict[str, str] = {
    "A": "日", "B": "月", "C": "金", "D": "木", "E": "水", "F": "火",
    "G": "土", "H": "竹", "I": "戈", "J": "十", "K": "大", "L": "中",
    "M": "一", "N": "弓", "O": "人", "P": "心", "Q": "手", "R": "口",
    "S": "尸", "T": "廿", "U": "山", "V": "女", "W": "田", "X": "難",
    "Y": "卜", "Z": "重",
}

#: Characters that are built from the same part twice.
REPEATABLE = {
    "林": "木", "森": "木", "众": "人", "品": "口", "晶": "日",
    "磊": "石", "畾": "田", "骉": "马", "羴": "羊", "淼": "水",
    "焱": "火", "垚": "土", "犇": "牛", "鑫": "金", "珏": "玉",
}



#: Cangjie's enclosure letters and what they mean structurally.
#:
#: A four- or five-letter code wraps an inner component in one or two
#: enclosures.  We map them onto characters the font is likely to have.
ENCLOSURES = {
    "Y": "辶",   # left/bottom sweep
    "T": "凵",   # bottom enclosure
    "U": "冂",   # top enclosure
    "L": "囗",   # full enclosure
    "S": "尸",   # top-left enclosure
    "Q": "扌",   # left hand
    "P": "忄",   # heart
}


def _split_code(code: str, have) -> tuple[list[str] | None, str]:
    """Split a Cangjie code into its components.

    Returns ``(parts, structure)`` or ``(None, "")`` when the code cannot be
    resolved to characters the font has.
    """
    letters = code.upper()

    if len(letters) == 2:
        parts = [LETTER_TO_CHAR.get(l) for l in letters]
        if any(p is None or not have(p) for p in parts):
            return None, ""
        return list(parts), "lr"

    if len(letters) == 3:
        parts = [LETTER_TO_CHAR.get(l) for l in letters]
        if any(p is None or not have(p) for p in parts):
            return None, ""
        return list(parts), "tb"

    if len(letters) == 4:
        # The commonest shape is: enclosure + inner-left + inner-right + bottom
        # e.g. YJMY = a left sweep around a 十 over a 人.
        outer = ENCLOSURES.get(letters[0])
        inner = [LETTER_TO_CHAR.get(letters[1]), LETTER_TO_CHAR.get(letters[2])]
        bottom = ENCLOSURES.get(letters[3], LETTER_TO_CHAR.get(letters[3]))
        if outer is None or bottom is None:
            return None, ""
        if any(p is None or not have(p) for p in inner):
            return None, ""
        if not have(outer) or not have(bottom):
            return None, ""
        return [outer, inner[0], inner[1], bottom], "enclose"

    if len(letters) == 5:
        outer = ENCLOSURES.get(letters[0])
        inner = [
            LETTER_TO_CHAR.get(letters[1]),
            LETTER_TO_CHAR.get(letters[2]),
            LETTER_TO_CHAR.get(letters[3]),
        ]
        bottom = ENCLOSURES.get(letters[4], LETTER_TO_CHAR.get(letters[4]))
        if outer is None or bottom is None:
            return None, ""
        if any(p is None or not have(p) for p in inner):
            return None, ""
        if not have(outer) or not have(bottom):
            return None, ""
        return [outer, inner[0], inner[1], inner[2], bottom], "enclose"

    return None, ""


def build(
    cangjie_path: Path,
    font_path: str,
    out_path: Path,
) -> dict[str, object]:
    data = json.loads(cangjie_path.read_text(encoding="utf-8"))
    cangjie = {int(k): v for k, v in data["cangjie"].items()}

    reg = FontRegistry()
    coverage = reg.coverage(font_path)
    if not coverage:
        raise SystemExit(f"cannot read the font {font_path}")

    def have(ch: str) -> bool:
        return bool(ch) and ord(ch) in coverage

    table: dict[str, list[str]] = {}
    structures: dict[str, str] = {}
    skipped = 0

    for cp, code in cangjie.items():
        ch = chr(cp)
        # Only keep characters the font does *not* have: those are the ones
        # we may need to compose.
        if cp in coverage:
            continue
        if not code or not code.isalpha() or len(code) > 5:
            skipped += 1
            continue

        parts, structure = _split_code(code, have)
        if parts is None:
            skipped += 1
            continue

        # A part must be a real character, not the same as the whole thing.
        if any(p == ch for p in parts):
            skipped += 1
            continue

        table[ch] = parts
        structures[ch] = structure

    print(f"composable characters: {len(table)}")
    print(f"skipped: {skipped}")

    payload = {
        "parts": table,
        "structures": structures,
        "repeatable": REPEATABLE,
    }
    out_path.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    size = out_path.stat().st_size
    print(f"wrote {out_path} ({size / 1024:.0f} KB)")
    return payload


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cangjie", required=True, help="the cangjie.json file")
    ap.add_argument(
        "--font",
        default=str(ROOT / "assets" / "fonts" / "Xiaolai-Regular.ttf"),
    )
    ap.add_argument(
        "--out", default=str(ROOT / "engine" / "synth_data.json")
    )
    args = ap.parse_args()

    build(Path(args.cangjie), args.font, Path(args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
