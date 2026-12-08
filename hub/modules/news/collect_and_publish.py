#!/usr/bin/env python3
"""新闻讯息 · 采集 + 出报一条龙。

流程：
    1. 采集：聚合站 newsnow（25 站）+ 历史存档热榜（知乎/微博）
    2. 组底稿：`compose.build_content()` → `data/news/content-<date>.json`
    3. 采配图：`fetch_images.build()` → 从报道原文抓 `og:image`（抓不到就跳过）
    4. 出报：`pipeline.generate()` → 渲染 A3 多版 HTML → 存库 → 落盘

用法：
    ~/AI-Hub/.venv/bin/python -m hub.modules.news.collect_and_publish
    ~/AI-Hub/.venv/bin/python -m hub.modules.news.collect_and_publish --date 2026-11-26
    ~/AI-Hub/.venv/bin/python -m hub.modules.news.collect_and_publish --no-hot   # 跳过需渲染的热榜
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    __package__ = "hub.modules.news"

from hub.modules.news import collector, compose, paths, store   # noqa: E402
from hub.modules.news.pipeline import generate                 # noqa: E402


def _issue_no(date: str) -> str:
    """期号：按年内第几天算，和历史「第 41 期」保持同一种口径。"""
    try:
        d = _dt.date.fromisoformat(date)
        return f"第 {d.timetuple().tm_yday} 期"
    except ValueError:
        return ""


def main() -> int:
    ap = argparse.ArgumentParser(description="新闻讯息 · 采集 + 出报")
    ap.add_argument("--date", default="")
    ap.add_argument("--no-enrich", action="store_true",
                    help="跳过回源补摘要（快，但稿条只有标题）")
    ap.add_argument("--no-hot", action="store_true",
                    help="跳过需要 Playwright 渲染的历史存档热榜")
    ap.add_argument("--limit", type=int, default=collector.PER_SOURCE_LIMIT,
                    help="每站最多取几条")
    ap.add_argument("--no-images", action="store_true",
                    help="跳过配图采集（用兜底素材池）")
    args = ap.parse_args()

    date = args.date or _dt.date.today().isoformat()
    paths.ensure_dirs()

    print(f"\n=== 新闻讯息 · 采集 {date} ===\n")

    # ── ① 聚合站采集 ──
    print("① 聚合站（newsnow）")
    rows = collector.collect_aggr_all(limit=args.limit)
    print(f"   合计 {len(rows)} 条")

    # ★ 回源补摘要 —— 聚合站大部分条目只有标题，没有正文摘要，
    #   抓原文页的 meta description 补上（用户反馈「很多都只是标题」）
    if not args.no_enrich:
        print("   ↻ 回源补摘要…")
        t0 = time.time()
        n = collector.enrich_summaries(rows)
        print(f"   ✅ 补到 {n} 条摘要（{time.time() - t0:.0f}s）")
    else:
        print("   ↻ 跳过补摘要（--no-enrich）")

    # ── ② 历史存档热榜（知乎 + 微博）──
    hot: dict[str, list] = {"weibo": [], "zhihu": []}
    if args.no_hot:
        print("\n② 历史存档热榜：跳过（--no-hot）")
    else:
        print("\n② 历史存档热榜（知乎 + 微博）")
        hot = collector.collect_hot(date)

    # ── ③ 组底稿 ──
    print("\n③ 组底稿")
    content = compose.build_content(
        rows, header_date=date, hot=hot, issue_no=_issue_no(date))
    content_path = paths.DATA_DIR / f"content-{date}.json"
    content_path.write_text(
        json.dumps(content, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"   底稿 {content_path}")

    sec_counts = {k: len(content.get(k) or [])
                  for k in ("china", "tech", "finance", "intl", "life")}
    print(f"   栏目：{sec_counts}")

    # ── ③' 采配图（真实新闻分享图；抓不到自动回落到素材池）──
    if args.no_images:
        print("\n   配图：跳过（--no-images）")
    else:
        print("\n   配图（抓报道原文的分享图）")
        try:
            from hub.modules.news import fetch_images
            imgs = fetch_images.build(date)
            print(f"   ✅ 配图 {len(imgs['images'])} 张")
        except Exception as e:          # noqa: BLE001
            print(f"   ⚠️  配图采集失败（不影响出报）：{e}")

    # ── ④ 热榜入库存 ──
    if any(hot.get(p) for p in hot):
        for plat in ("weibo", "zhihu"):
            store.replace_hotlist(date, plat, hot.get(plat, []), None)

    # ── ⑤ 出报 ──
    print("\n④ 出报")
    try:
        res = generate(date, hot_n=15, note=f"采集 {date} · 聚合站 {len(rows)} 条")
    except Exception as e:              # noqa: BLE001
        print(f"   ❌ 出报失败：{e}", file=sys.stderr)
        return 1

    print(f"   ✅ 期号 {res.get('date')} · 条目 {res.get('items')} · "
          f"来源 {res.get('sources')} · 热榜 {res.get('hot')}")
    print(f"   HTML {res.get('html_path')} "
          f"({res.get('html_bytes', 0)/1024:.1f} KB)")

    st = store.stats()
    print(f"\n=== 库存 ===\n  期数 {st['issues']} · 条目 {st['items']} · "
          f"来源 {st['sources']} · 热榜 {st['hotlist']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
