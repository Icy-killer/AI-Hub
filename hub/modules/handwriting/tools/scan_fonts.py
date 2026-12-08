"""字体库扩展与登记。

三件事：

1. **扫描系统字体** —— `/System/Library/Fonts/`、`/Library/Fonts/`、
   `~/Library/Fonts/`，挑出中文手写 / 楷体 / 行楷类。
2. **登记开源手写体** —— 把 `assets/fonts/handwriting/` 里的字体连同
   元数据（名称、来源、风格标签、许可）写进工作台数据库。
3. **报告** —— 打印字体库清单。

用法::

    python tools/scan_fonts.py --scan-system
    python tools/scan_fonts.py --register
    python tools/scan_fonts.py --list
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

from hub.modules.handwriting import config, store  # noqa: E402

#: 系统字体目录
SYSTEM_FONT_DIRS = [
    Path("/System/Library/Fonts"),
    Path("/System/Library/Fonts/Supplemental"),
    Path("/Library/Fonts"),
    Path.home() / "Library" / "Fonts",
]

#: 名字里带这些词的，是中文手写 / 楷体 / 行楷一类的字体
HANDWRITING_HINTS = [
    "kai", "kaii", "xing", "xingkai", "xingKai", "shouxie", "shu", "wenkai",
    "lxgw", "maoken", "lian", "handwriting", "hand", "script", "cursive",
    "楷", "行", "手写", "书",
]

#: 这些是**印刷体**，可以做缺字回退，但不算手写体
PRINT_HINTS = ["hei", "song", "pingfang", "st", "hiragino", "arial", "times"]


def _family_of(path: Path) -> str:
    """读出字体的家族名。"""
    try:
        from fontTools.ttLib import TTFont

        tt = TTFont(str(path), fontNumber=0, lazy=True)
        names: dict[str, str] = {}
        for rec in tt["name"].names:
            if rec.nameID in (1, 4, 16):
                try:
                    val = rec.toUnicode()
                except Exception:  # noqa: BLE001
                    continue
                names.setdefault(str(rec.nameID), val)
        tt.close()
        return names.get("1") or names.get("16") or path.stem
    except Exception:  # noqa: BLE001
        return path.stem


def _coverage(path: Path) -> tuple[int, int]:
    """返回 (总字形数, 汉字数)。"""
    try:
        from fontTools.ttLib import TTFont

        tt = TTFont(str(path), fontNumber=0, lazy=True)
        chars: set[int] = set()
        for table in tt["cmap"].tables:
            chars.update(table.cmap.keys())
        tt.close()
        cjk = sum(1 for c in chars if 0x4E00 <= c <= 0x9FFF)
        return len(chars), cjk
    except Exception:  # noqa: BLE001
        return 0, 0


def scan_system() -> list[dict]:
    """扫描系统字体目录，挑出中文手写 / 楷体类。"""
    found: list[dict] = []
    for d in SYSTEM_FONT_DIRS:
        if not d.exists():
            continue
        for p in sorted(d.rglob("*")):
            if p.suffix.lower() not in (".ttf", ".otf", ".ttc"):
                continue
            fam = _family_of(p)
            blob = f"{p.name} {fam}".lower()
            is_hw = any(h.lower() in blob for h in HANDWRITING_HINTS)
            is_print = any(h.lower() in blob for h in PRINT_HINTS)
            glyphs, cjk = _coverage(p)
            # 只有真能写汉字的才可能是中文字体
            if cjk < 100:
                is_hw = False
            if is_hw:
                found.append({
                    "path": str(p),
                    "name": fam,
                    "family": fam,
                    "style": "手写",
                    "note": f"系统字体 · {p.parent.name}",
                    "licence": "system",
                    "source": "system",
                    "bytes": p.stat().st_size,
                    "glyphs": glyphs,
                    "cjk": cjk,
                    "tags": "系统,手写",
                })
            elif is_print and cjk >= 500:
                found.append({
                    "path": str(p),
                    "name": fam,
                    "family": fam,
                    "style": "印刷",
                    "note": f"系统印刷体 · 可作缺字回退",
                    "licence": "system",
                    "source": "system",
                    "bytes": p.stat().st_size,
                    "glyphs": glyphs,
                    "cjk": cjk,
                    "tags": "系统,印刷,回退",
                })
    return found


def register_bundled() -> int:
    """把 `assets/fonts/handwriting/` 的开源手写体登记进数据库。"""
    meta: dict[str, dict] = {}
    if config.FONT_META_FILE.exists():
        try:
            raw = json.loads(config.FONT_META_FILE.read_text(encoding="utf-8"))
            meta = raw.get("fonts", {}) or {}
        except Exception:  # noqa: BLE001
            meta = {}

    n = 0
    for p in sorted(config.FONT_DIR.iterdir()):
        if p.suffix.lower() not in (".ttf", ".otf", ".ttc"):
            continue
        info = meta.get(p.name, {})
        family = info.get("family") or _family_of(p)
        glyphs = int(info.get("glyphs") or 0)
        cjk = int(info.get("cjk") or 0)
        if not glyphs:
            glyphs, cjk = _coverage(p)
        store.upsert_font({
            "path": str(p),
            "name": info.get("note") or family or p.stem,
            "family": family,
            "style": info.get("style") or "手写",
            "note": info.get("note") or "",
            "licence": info.get("licence") or "unknown",
            "source": "bundled",
            "source_url": info.get("source") or "",
            "bytes": int(info.get("bytes") or p.stat().st_size),
            "glyphs": glyphs,
            "cjk": cjk,
            "tags": ",".join(
                t for t in [info.get("style") or "手写", "开源" if info.get("licence") == "ofl" else "个人"] if t
            ),
        })
        n += 1
    return n


def register_system() -> int:
    """把系统字体登记进数据库。"""
    n = 0
    for entry in scan_system():
        store.upsert_font(entry)
        n += 1
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan-system", action="store_true", help="扫描系统字体")
    ap.add_argument("--register", action="store_true", help="登记开源手写体")
    ap.add_argument("--register-system", action="store_true", help="登记系统字体")
    ap.add_argument("--list", action="store_true", help="列出字体库")
    args = ap.parse_args()

    if args.scan_system:
        rows = scan_system()
        hw = [r for r in rows if r["style"] == "手写"]
        pr = [r for r in rows if r["style"] == "印刷"]
        print(f"系统手写/楷体类：{len(hw)} 款")
        for r in hw:
            print(f"  · {r['name']}  ({r['cjk']} 汉字)  {r['path']}")
        print(f"\n系统印刷体（可回退）：{len(pr)} 款")
        for r in pr[:12]:
            print(f"  · {r['name']}  ({r['cjk']} 汉字)")

    if args.register:
        n = register_bundled()
        print(f"已登记开源手写体 {n} 款 → hub.db.handwriting_fonts")

    if args.register_system:
        n = register_system()
        print(f"已登记系统字体 {n} 款 → hub.db.handwriting_fonts")

    if args.list or not (args.scan_system or args.register or args.register_system):
        rows = store.list_fonts()
        by_style: dict[str, list] = {}
        for r in rows:
            by_style.setdefault(r["style"] or "其他", []).append(r)
        print(f"\n字体库共 {len(rows)} 款")
        for style, items in sorted(by_style.items()):
            print(f"\n【{style}】{len(items)} 款")
            for r in items:
                lic = "OFL" if r["licence"] == "ofl" else r["licence"]
                print(f"  · {r['name']:<28} {r['cjk']:>6} 汉字  {lic:<8} {r['source']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
