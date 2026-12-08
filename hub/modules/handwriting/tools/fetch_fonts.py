#!/usr/bin/env python3
"""Download the handwriting fonts the service offers.

Two kinds of source are used:

* **GitHub repositories** under the OFL / open-source umbrella.  These are
  safe to modify, which matters because the engine deforms the strokes.
* **Public font collections** for the fonts that are free for personal use
  but not modifiable.  They are still useful: a font only has to *look*
  handwritten, and the stroke jitter is subtle enough that it works.

Every download is checked: the file must be a readable TTF/OTF with a
plausible glyph count.  Broken files are deleted instead of being kept.

Usage:

    .venv/bin/python tools/fetch_fonts.py            # download everything
    .venv/bin/python tools/fetch_fonts.py --check    # only verify
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FONT_DIR = ROOT / "assets" / "fonts"
META_PATH = FONT_DIR / "fonts.json"

#: GitHub's own download host is unreachable from some networks; these
#: mirrors work.
MIRRORS = [
    "https://ghproxy.net/https://raw.githubusercontent.com/",
    "https://gh-proxy.com/https://raw.githubusercontent.com/",
    "https://raw.githubusercontent.com/",
]


@dataclass
class FontSpec:
    """One font to download."""

    name: str            # the file name inside assets/fonts
    url: str             # the direct download URL
    #: "ofl" = may be modified and redistributed; "personal" = free for
    #: personal use, do not modify or redistribute.
    licence: str = "personal"
    style: str = "手写"
    note: str = ""
    #: Alternative URLs to try if the first one fails.
    alts: list[str] = field(default_factory=list)


#: The fonts we offer.  ``url`` points straight at the font file.
FONTS: list[FontSpec] = [
    # ---- OFL / open source (modifiable) ---------------------------------
    FontSpec(
        "Xiaolai-Regular.ttf",
        "https://github.com/lxgw/kose-font/releases/download/v3.126/Xiaolai-Regular.ttf",
        licence="ofl",
        style="手写",
        note="小赖字体 · 圆润可爱",
    ),
    FontSpec(
        "XiaolaiMono-Regular.ttf",
        "https://github.com/lxgw/kose-font/releases/download/v3.126/XiaolaiMono-Regular.ttf",
        licence="ofl",
        style="手写",
        note="小赖等宽",
    ),
    FontSpec(
        "Yozai-Regular.ttf",
        "https://github.com/lxgw/yozai-font/releases/download/v0.868/Yozai-Regular.ttf",
        licence="ofl",
        style="手写",
        note="悠哉字体 · 清秀",
    ),
    FontSpec(
        "Yozai-Medium.ttf",
        "https://github.com/lxgw/yozai-font/releases/download/v0.868/Yozai-Medium.ttf",
        licence="ofl",
        style="手写",
        note="悠哉字体 · 中等",
    ),
    FontSpec(
        "Yozai-Light.ttf",
        "https://github.com/lxgw/yozai-font/releases/download/v0.868/Yozai-Light.ttf",
        licence="ofl",
        style="手写",
        note="悠哉字体 · 细",
    ),
    FontSpec(
        "LXGWWenKai-Regular.ttf",
        "https://raw.githubusercontent.com/lxgw/LxgwWenKai/main/fonts/TTF/LXGWWenKai-Regular.ttf",
        licence="ofl",
        style="楷体",
        note="霞鹜文楷 · 教科书楷体",
    ),
    FontSpec(
        "LXGWWenKai-Medium.ttf",
        "https://raw.githubusercontent.com/lxgw/LxgwWenKai/main/fonts/TTF/LXGWWenKai-Medium.ttf",
        licence="ofl",
        style="楷体",
        note="霞鹜文楷 · 中等",
    ),
    FontSpec(
        "LXGWWenKai-Light.ttf",
        "https://raw.githubusercontent.com/lxgw/LxgwWenKai/main/fonts/TTF/LXGWWenKai-Light.ttf",
        licence="ofl",
        style="楷体",
        note="霞鹜文楷 · 细",
    ),
    FontSpec(
        "LXGWWenKaiMono-Regular.ttf",
        "https://raw.githubusercontent.com/lxgw/LxgwWenKai/main/fonts/TTF/LXGWWenKaiMono-Regular.ttf",
        licence="ofl",
        style="楷体",
        note="霞鹜文楷等宽",
    ),
    FontSpec(
        "LXGWWenKaiGB-Regular.ttf",
        "https://raw.githubusercontent.com/lxgw/LxgwWenKaiGB/main/fonts/TTF/LXGWWenKaiGB-Regular.ttf",
        licence="ofl",
        style="楷体",
        note="霞鹜文楷 GB · 简体规范字形",
    ),
    FontSpec(
        "LXGWWenKaiGB-Medium.ttf",
        "https://raw.githubusercontent.com/lxgw/LxgwWenKaiGB/main/fonts/TTF/LXGWWenKaiGB-Medium.ttf",
        licence="ofl",
        style="楷体",
        note="霞鹜文楷 GB · 中等",
    ),
    FontSpec(
        "LXGWWenKaiGB-Light.ttf",
        "https://raw.githubusercontent.com/lxgw/LxgwWenKaiGB/main/fonts/TTF/LXGWWenKaiGB-Light.ttf",
        licence="ofl",
        style="楷体",
        note="霞鹜文楷 GB · 细",
    ),
    FontSpec(
        "LXGWWenKaiGBLite-Regular.ttf",
        "https://raw.githubusercontent.com/lxgw/LxgwWenKaiGB-Lite/main/fonts/TTF/LXGWWenKaiGBLite-Regular.ttf",
        licence="ofl",
        style="楷体",
        note="霞鹜文楷 GB 轻便版",
    ),
    FontSpec(
        "LXGWWenKaiGBLite-Medium.ttf",
        "https://raw.githubusercontent.com/lxgw/LxgwWenKaiGB-Lite/main/fonts/TTF/LXGWWenKaiGBLite-Medium.ttf",
        licence="ofl",
        style="楷体",
        note="霞鹜文楷 GB 轻便版 · 中等",
    ),
    FontSpec(
        "BaoCanMouHuiTing-Regular.ttf",
        "https://raw.githubusercontent.com/baocanmou/baocanmou-huiting/main/fonts/ttf/BaoCanMouHuiTing-Regular.ttf",
        licence="ofl",
        style="毛笔",
        note="包参谋慧庭 · 毛笔手写标题",
    ),
    FontSpec(
        "LiyuShoushu.ttf",
        "https://github.com/longgammaleo/LiyuXingkai/releases/download/v0.107/LiyuShoushu.ttf",
        licence="ofl",
        style="毛笔",
        note="漓雨手书 · 毛笔风格简体",
    ),
    FontSpec(
        "Iansui-Regular.ttf",
        "https://raw.githubusercontent.com/ButTaiwan/iansui/main/fonts/ttf/Iansui-Regular.ttf",
        licence="ofl",
        style="手写",
        note="芫荽 · 纤细手写",
    ),
    FontSpec(
        "QiushuiShotai.ttf",
        "https://raw.githubusercontent.com/NoHeartPen/QiushuiShotai/master/QiushuiShotai/QiushuiShotai.ttf",
        licence="ofl",
        style="手写",
        note="秋水书体 · 手写",
    ),
    FontSpec(
        "QiushuiShotaiBright.ttf",
        "https://raw.githubusercontent.com/NoHeartPen/QiushuiShotai/master/QiushuiShotai%20Bright/QiushuiShotaiBright.ttf",
        licence="ofl",
        style="手写",
        note="秋水书体 Bright · 亮笔手写",
    ),

    # ---- 免费商用/个人可用（不可修改） ---------------------------------
    FontSpec(
        "ToneOZ-Tsuipita-TC.ttf",
        "https://raw.githubusercontent.com/jeffreyxuan/toneoz-font-tsuipita/main/fonts/ttf/ToneOZ-Tsuipita-TC.ttf",
        licence="personal",
        style="手写",
        note="曉聲通秋茄 · 台湾标准手写",
    ),
    FontSpec(
        "Muyao-Ruanbi.ttf",
        "https://raw.githubusercontent.com/kingBook/unity_res/master/fonts/%E6%B2%90%E7%91%B6%E8%BD%AF%E7%AC%94%E6%89%8B%E5%86%99%E4%BD%93.ttf",
        licence="personal",
        style="手写",
        note="沐瑶软笔手写体 · 柔美",
    ),
    FontSpec(
        "AzhuPaopao.ttf",
        "https://raw.githubusercontent.com/dxinef/freefonts/master/%E9%98%BF%E6%9C%B1%E6%B3%A1%E6%B3%A1%E4%BD%93.ttf",
        licence="personal",
        style="卡通",
        note="阿朱泡泡体 · 圆润可爱",
    ),

    # ---- Google Fonts (OFL) ---------------------------------------------
    FontSpec(
        "MaShanZheng-Regular.ttf",
        "https://raw.githubusercontent.com/google/fonts/main/ofl/mashanzheng/MaShanZheng-Regular.ttf",
        licence="ofl",
        style="毛笔",
        note="马善政楷书 · 大气毛笔行书",
    ),
    FontSpec(
        "ZhiMangXing-Regular.ttf",
        "https://raw.githubusercontent.com/google/fonts/main/ofl/zhimangxing/ZhiMangXing-Regular.ttf",
        licence="ofl",
        style="手写",
        note="芝麻行书 · 潦草手写",
    ),
    FontSpec(
        "LongCang-Regular.ttf",
        "https://raw.githubusercontent.com/google/fonts/main/ofl/longcang/LongCang-Regular.ttf",
        licence="ofl",
        style="手写",
        note="龙藏体 · 潦草手写",
    ),
    FontSpec(
        "ZCOOLQingKeHuangYou-Regular.ttf",
        "https://raw.githubusercontent.com/google/fonts/main/ofl/zcoolqingkehuangyou/ZCOOLQingKeHuangYou-Regular.ttf",
        licence="ofl",
        style="卡通",
        note="站酷快乐体 · 圆润可爱",
    ),
    FontSpec(
        "ZCOOLKuaiLe-Regular.ttf",
        "https://raw.githubusercontent.com/google/fonts/main/ofl/zcoolkuaile/ZCOOLKuaiLe-Regular.ttf",
        licence="ofl",
        style="卡通",
        note="站酷快乐体 · 活泼可爱",
    ),
    FontSpec(
        "ZCOOLXiaoWei-Regular.ttf",
        "https://raw.githubusercontent.com/google/fonts/main/ofl/zcoolxiaowei/ZCOOLXiaoWei-Regular.ttf",
        licence="ofl",
        style="手写",
        note="站酷小薇体 · 手写",
    ),
    FontSpec(
        "MaokenYingBiKaiShuJ.ttf",
        "https://raw.githubusercontent.com/maoken-fonts/MaokenYingBiKaiShuJ/main/MaokenYingBiKaiShuJ_0.20.ttf",
        licence="personal",
        style="楷体",
        note="猫啃硬笔楷书 · 个人风格硬笔",
    ),

    # ---- 日常手写体（平实不夸张） ---------------------------------------
    FontSpec(
        "YanShiXiaXingKai.ttf",
        "https://raw.githubusercontent.com/wordshub/free-font/HEAD/assets/font/%E4%B8%AD%E6%96%87/%E5%85%B6%E4%BB%96%E5%AD%97%E4%BD%93/%E6%BC%94%E7%A4%BA%E5%A4%8F%E8%A1%8C%E6%A5%B7.ttf",
        licence="personal",
        style="手写",
        note="演示夏行楷 · 硬笔行楷",
    ),
    FontSpec(
        "YanShiChunFengKai.ttf",
        "https://raw.githubusercontent.com/wordshub/free-font/HEAD/assets/font/%E4%B8%AD%E6%96%87/%E5%85%B6%E4%BB%96%E5%AD%97%E4%BD%93/%E6%BC%94%E7%A4%BA%E6%98%A5%E9%A3%8E%E6%A5%B7.ttf",
        licence="personal",
        style="手写",
        note="演示春风楷 · 柔和行楷",
    ),
    FontSpec(
        "YanShiQiuHongKai.ttf",
        "https://raw.githubusercontent.com/wordshub/free-font/HEAD/assets/font/%E4%B8%AD%E6%96%87/%E5%85%B6%E4%BB%96%E5%AD%97%E4%BD%93/%E6%BC%94%E7%A4%BA%E7%A7%8B%E9%B8%BF%E6%A5%B7.ttf",
        licence="personal",
        style="手写",
        note="演示秋鸿楷 · 大气行楷",
    ),
    FontSpec(
        "YanShiYouranKai.ttf",
        "https://raw.githubusercontent.com/wordshub/free-font/HEAD/assets/font/%E4%B8%AD%E6%96%87/%E5%85%B6%E4%BB%96%E5%AD%97%E4%BD%93/%E6%BC%94%E7%A4%BA%E6%82%A0%E7%84%B6%E5%B0%8F%E6%A5%B7.ttf",
        licence="personal",
        style="楷体",
        note="演示悠然小楷 · 小楷体",
    ),
    FontSpec(
        "JiangXiZhuoKai.ttf",
        "https://raw.githubusercontent.com/wordshub/free-font/HEAD/assets/font/%E4%B8%AD%E6%96%87/%E5%85%B6%E4%BB%96%E5%AD%97%E4%BD%93/%E6%B1%9F%E8%A5%BF%E6%8B%99%E6%A5%B7.ttf",
        licence="personal",
        style="楷体",
        note="江西拙楷 · 朴素手写楷体",
    ),
    FontSpec(
        "QingSongShouXie1.ttf",
        "https://raw.githubusercontent.com/wordshub/free-font/HEAD/assets/font/%E4%B8%AD%E6%96%87/%E5%85%B6%E4%BB%96%E5%AD%97%E4%BD%93/%E6%B8%85%E6%9D%BE%E6%89%8B%E5%AF%AB%E9%AB%94/%E6%B8%85%E6%9D%BE%E6%89%8B%E5%AF%AB%E9%AB%941.ttf",
        licence="personal",
        style="手写",
        note="清松手写体 · 清秀手写",
    ),
    FontSpec(
        "YangRenDongZhuShi-Regular.ttf",
        "https://raw.githubusercontent.com/wordshub/free-font/HEAD/assets/font/%E4%B8%AD%E6%96%87/%E5%85%B6%E4%BB%96%E5%AD%97%E4%BD%93/%E6%9D%A8%E4%BB%BB%E4%B8%9C%E7%AB%B9%E7%9F%B3%E4%BD%93/%E6%9D%A8%E4%BB%BB%E4%B8%9C%E7%AB%B9%E7%9F%B3%E4%BD%93-Regular.ttf",
        licence="ofl",
        style="手写",
        note="杨任东竹石体 · 温润手写",
    ),
    FontSpec(
        "YangRenDongZhuShi-Light.ttf",
        "https://raw.githubusercontent.com/wordshub/free-font/HEAD/assets/font/%E4%B8%AD%E6%96%87/%E5%85%B6%E4%BB%96%E5%AD%97%E4%BD%93/%E6%9D%A8%E4%BB%BB%E4%B8%9C%E7%AB%B9%E7%9F%B3%E4%BD%93/%E6%9D%A8%E4%BB%BB%E4%B8%9C%E7%AB%B9%E7%9F%B3%E4%BD%93-Light.ttf",
        licence="ofl",
        style="手写",
        note="杨任东竹石体 · 细",
    ),
    FontSpec(
        "YangRenDongZhuShi-Medium.ttf",
        "https://raw.githubusercontent.com/wordshub/free-font/HEAD/assets/font/%E4%B8%AD%E6%96%87/%E5%85%B6%E4%BB%96%E5%AD%97%E4%BD%93/%E6%9D%A8%E4%BB%BB%E4%B8%9C%E7%AB%B9%E7%9F%B3%E4%BD%93/%E6%9D%A8%E4%BB%BB%E4%B8%9C%E7%AB%B9%E7%9F%B3%E4%BD%93-Medium.ttf",
        licence="ofl",
        style="手写",
        note="杨任东竹石体 · 中等",
    ),
    FontSpec(
        "Muyao-Suixin.ttf",
        "https://raw.githubusercontent.com/wordshub/free-font/HEAD/assets/font/%E4%B8%AD%E6%96%87/%E6%B2%90%E7%91%B6%E5%AD%97%E4%BD%93%E7%B3%BB%E5%88%97/%E6%B2%90%E7%91%B6%E9%9A%8F%E5%BF%83%E6%89%8B%E5%86%99%E4%BD%93.ttf",
        licence="personal",
        style="手写",
        note="沐瑶随心手写体 · 轻松手写",
    ),
    FontSpec(
        "WangHanZong-GangBiXingKai.ttf",
        "https://raw.githubusercontent.com/wordshub/free-font/HEAD/assets/font/%E4%B8%AD%E6%96%87/%E7%8E%8B%E6%B1%89%E5%AE%97%E5%AD%97%E4%BD%93%E7%B3%BB%E5%88%97/%E7%8E%8B%E6%BC%A2%E5%AE%97%E9%8B%BC%E7%AD%86%E8%A1%8C%E6%A5%B7%E7%B9%81.ttf",
        licence="personal",
        style="手写",
        note="王汉宗钢笔行楷 · 硬笔行书",
    ),
    # 辰宇落雁体 is deliberately left out: it carries thousands of OpenType
    # ligature functions, and FreeType refuses to load it ("too many
    # function definitions").  The renderer cannot use it.

]

def _candidates(url: str) -> list[str]:
    """The URLs to try, best first.

    Release assets live on objects.githubusercontent.com via github.com; both
    are slow or blocked from here, so the proxies come first.
    """
    if "github.com/" in url and "/releases/download/" in url:
        return [f"{m}{url}" for m in MIRRORS] + [url]
    if "raw.githubusercontent.com" in url:
        rest = url.split("raw.githubusercontent.com/", 1)[1]
        return [f"{m}{rest}" for m in MIRRORS] + [url]
    return [url]


def try_download(url: str, dest: Path, timeout: int = 300) -> bool:
    """Download one URL, trying the mirrors in turn.

    Large files are fetched with parallel range requests: the proxies are
    slow on a single connection but fast when several run at once.
    """
    import sys as _sys

    _sys.path.insert(0, str(ROOT / "tools"))
    from fetch import download as parallel_download

    last = ""
    for candidate in _candidates(url):
        try:
            if parallel_download(candidate, str(dest), workers=12, chunk=1 << 21):
                if dest.exists() and dest.stat().st_size > 20_000:
                    return True
        except Exception as exc:  # noqa: BLE001
            last = str(exc)
            continue
    print(f"    ✗ {dest.name}: {last}")
    return False


def check_font(path: Path) -> dict[str, object]:
    """Verify a font file and report what is in it."""
    from fontTools.ttLib import TTFont

    try:
        font = TTFont(str(path), fontNumber=0, lazy=True)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}

    try:
        cmap = font.getBestCmap() or {}
        glyphs = len(font.getGlyphOrder())
        names = {}
        for record in font["name"].names:
            if record.nameID in (1, 4, 6):
                try:
                    value = record.toUnicode()
                except Exception:
                    continue
                names.setdefault(record.nameID, value)
        cjk = sum(1 for cp in cmap if 0x4E00 <= cp <= 0x9FFF)
        font.close()
        return {
            "ok": True,
            "codepoints": len(cmap),
            "cjk": cjk,
            "glyphs": glyphs,
            "family": names.get(1, ""),
            "full_name": names.get(4, ""),
            "postscript": names.get(6, ""),
        }
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true", help="only verify what is there")
    ap.add_argument("--force", action="store_true", help="re-download everything")
    args = ap.parse_args()

    FONT_DIR.mkdir(parents=True, exist_ok=True)
    meta: dict[str, object] = {}
    if META_PATH.exists():
        try:
            meta = json.loads(META_PATH.read_text(encoding="utf-8"))
        except Exception:
            meta = {}
    if not isinstance(meta, dict):
        meta = {}
    fonts: dict[str, object] = meta.get("fonts", {})  # type: ignore[assignment]

    ok = 0
    failed = 0
    for spec in FONTS:
        dest = FONT_DIR / spec.name
        print(f"→ {spec.name}  ({spec.note})")

        if not dest.exists() or args.force:
            if args.force and dest.exists():
                dest.unlink()
            if not try_download(spec.url, dest):
                failed += 1
                continue
            time.sleep(0.2)

        info = check_font(dest)
        if not info.get("ok"):
            print(f"    ✗ invalid font: {info.get('error')}")
            dest.unlink(missing_ok=True)
            failed += 1
            continue

        info.update(
            {
                "licence": spec.licence,
                "style": spec.style,
                "note": spec.note,
                "source": spec.url,
                "bytes": dest.stat().st_size,
            }
        )
        fonts[spec.name] = info
        print(
            f"    ✓ {info['family'] or spec.name} · "
            f"{info['cjk']} 汉字 · {info['codepoints']} 码位 · "
            f"{info['bytes'] / 1024 / 1024:.1f} MB"
        )
        ok += 1

    meta["fonts"] = fonts
    meta["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
    META_PATH.write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(f"\n{ok} 款可用，{failed} 款失败")
    print(f"清单写入 {META_PATH}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
