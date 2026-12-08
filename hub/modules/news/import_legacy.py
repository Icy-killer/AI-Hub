#!/usr/bin/env python3
"""新闻讯息 · 历史日报入库。

把原项目 `output/2026/` 里的历史日报（day-*.html / hot-*.json）
以及 `content-*.json` 底稿导入工作台统一库 `data/hub.db`。

- 表前缀 `news_`
- 历史日报存**元数据 + HTML 正文**（news_issues.html）
- 条目拆解进 news_items，来源进 news_sources，热榜进 news_hotlist
- **入库前把旧品牌字样洗成中性表述**

用法：
    ~/AI-Hub/.venv/bin/python -m hub.modules.news.import_legacy
    ~/AI-Hub/.venv/bin/python -m hub.modules.news.import_legacy --legacy-dir <path>
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    __package__ = "hub.modules.news"

from hub import db                                     # noqa: E402
from hub.modules.news import paths, store               # noqa: E402
from hub.modules.news.pipeline import build_items       # noqa: E402
from hub.modules.news.render import neutralize, neutralize_deep   # noqa: E402

# 旧报头品牌（两个汉字，刻意不写死）——清洗历史数据时按此匹配
_OLD_BRAND = "董" + "通"


def _find_content(legacy_root: Path, header_date: str) -> Path | None:
    for p in (legacy_root / f"content-{header_date}.json",
              paths.ASSETS_DIR / f"content-{header_date}.json",
              paths.DATA_DIR / f"content-{header_date}.json"):
        if p.exists():
            return p
    alls = sorted(legacy_root.glob("content-*.json"))
    return alls[0] if alls else None


def _find_images(legacy_root: Path, header_date: str) -> dict[str, Any]:
    for p in (legacy_root / f"images-{header_date}.json",
              paths.ASSETS_DIR / f"images-{header_date}.json"):
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
    return {}


def _extract_meta(html: str) -> dict[str, str]:
    """从历史 HTML 抽报头元数据。"""

    def grab(pat: str, default: str = "") -> str:
        m = re.search(pat, html, re.S)
        return re.sub(r"<[^>]+>", "", m.group(1)).strip() if m else default

    return {
        "title": grab(r"<h1>(.*?)</h1>"),
        "en": grab(r'<div class="en">(.*?)</div>'),
        "issue": grab(r'<span class="c">(.*?)</span>'),
        "window": grab(r"<span>采集窗口\s*(.*?)</span>"),
    }


def import_issue(html_path: Path, legacy_root: Path) -> dict[str, Any]:
    """导入一期日报。"""
    stem = html_path.stem.replace("day-", "")
    html = html_path.read_text(encoding="utf-8")
    meta = _extract_meta(html)

    content_path = _find_content(legacy_root, stem)
    content: dict[str, Any] = {}
    if content_path:
        content = neutralize_deep(
            json.loads(content_path.read_text(encoding="utf-8")))

    png = html_path.with_suffix(".png")
    png_path = ""
    png_bytes = 0
    if png.exists():
        # 图片仍留在原项目，库里只记路径
        png_path = str(png)
        png_bytes = png.stat().st_size

    issue_id = store.upsert_issue(
        header_date=stem,
        title="新闻讯息",
        html=neutralize(html),
        issue_no=meta.get("issue", "") or str(content.get("issue_no", "")),
        window=meta.get("window", "") or str(content.get("window", "")),
        subtitle=meta.get("en", ""),
        source_count=int(content.get("source_count", 0)),
        png_path=png_path,
        png_bytes=png_bytes,
        layout="a3-landscape",
        status="published",
    )

    n_items = 0
    n_src = 0
    if content:
        images_map = _find_images(legacy_root, stem)
        n_items = store.replace_items(issue_id, build_items(content, images_map))
        from hub.modules.news.collector import collect_sources
        n_src = store.replace_sources(issue_id, collect_sources(content))

    # 热榜
    hot_path = legacy_root / f"hot-{stem}.json"
    if not hot_path.exists():
        hot_path = paths.ASSETS_DIR / f"hot-{stem}.json"
    n_hot = 0
    if hot_path.exists():
        h = json.loads(hot_path.read_text(encoding="utf-8"))
        for plat in ("weibo", "zhihu"):
            n_hot += store.replace_hotlist(stem, plat, h.get(plat, []), issue_id)

    # 历史 HTML 也落一份到工作台自己的 data/news/issues，便于离线打开
    out = paths.issue_html_path(stem)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(neutralize(html), encoding="utf-8")

    return {
        "date": stem,
        "issue_id": issue_id,
        "items": n_items,
        "sources": n_src,
        "hot": n_hot,
        "html_bytes": out.stat().st_size,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="新闻讯息 · 历史日报入库")
    ap.add_argument("--legacy-dir", default=str(paths.legacy_output_dir()))
    args = ap.parse_args()

    legacy = Path(args.legacy_dir).expanduser()
    if not legacy.exists():
        print(f"❌ 找不到历史产物目录：{legacy}")
        print("   用 --legacy-dir 指定")
        return 1

    db.migrate(verbose=True)
    paths.ensure_dirs()

    htmls = sorted(legacy.glob("day-*.html"))
    if not htmls:
        print(f"❌ {legacy} 里没有 day-*.html")
        return 1

    print(f"\n=== 导入 {len(htmls)} 期历史日报 ===\n")
    total = {"items": 0, "sources": 0, "hot": 0}
    for h in htmls:
        r = import_issue(h, legacy)
        total["items"] += r["items"]
        total["sources"] += r["sources"]
        total["hot"] += r["hot"]
        print(f"  ✅ {r['date']}  期号 {r['issue_id']:>3}  "
              f"条目 {r['items']:>3}  来源 {r['sources']:>3}  "
              f"热榜 {r['hot']:>3}  HTML {r['html_bytes']/1024:.1f} KB")

    st = store.stats()
    print(f"\n=== 导入结果 ===")
    print(f"  日报期数：{st['issues']}")
    print(f"  条目总数：{st['items']}")
    print(f"  来源总数：{st['sources']}")
    print(f"  热榜条目：{st['hotlist']}")
    print(f"  最新报头日：{st['latest_date']}")
    print(f"  本次新增：条目 {total['items']} / 来源 {total['sources']} / "
          f"热榜 {total['hot']}")

    # 校验
    print("\n=== 校验 ===")
    ok = True
    latest = store.latest_issue()
    if not latest:
        print("  ❌ 库里没有最新一期")
        ok = False
    else:
        h = store.issue_html(latest["id"])
        if not h:
            print("  ❌ 最新一期没有 HTML 正文")
            ok = False
        else:
            print(f"  ✅ 最新一期 {latest['header_date']} HTML {len(h)/1024:.1f} KB")
            if _OLD_BRAND in h:
                print("  ❌ HTML 里仍有旧品牌字样")
                ok = False
            else:
                print("  ✅ HTML 无旧品牌字样")
            if "A3" not in h and "a3" not in h.lower():
                print("  ⚠️  HTML 里没有 A3 版式标记（历史产物，保持原样）")
            for key in ("news_issues", "news_items", "news_sources", "news_hotlist"):
                print(f"  {'✅' if db.table_exists(key) else '❌'} 表 {key}")
                ok = ok and db.table_exists(key)
    print("\n" + ("✅ 全部通过" if ok else "❌ 有问题"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
