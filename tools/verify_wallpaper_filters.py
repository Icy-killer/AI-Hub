#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""★ 壁纸筛选维度**实测**验证（★ 尺寸 / 类别 / 排序 / 比例）。

★★ 验收标准：
   - 尺寸筛选：★ 返回结果的**真实像素**要真的落在目标档位
   - 类别筛选：★ 类别词要**真的传进源**（★ 看 URL / 结果相关性）
   - 比例筛选：★ 返回图的宽高比要真的匹配
   - 排序：★ random / latest 要真的改变顺序
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hub.modules.ebookwall import new_sources as NS   # noqa: E402

TARGETS = {"fhd": (1920, 1080), "qhd": (2560, 1440),
           "4k": (3840, 2160), "5k": (5120, 2880),
           "phone": (1080, 1920), "ipad": (2048, 2732)}


def probe_sizes(sid: str, query: str, size_id: str, limit: int = 20) -> dict:
    items, err = NS.search_source(sid, query, limit=limit,
                                   filters={"size_id": size_id})
    got = []
    for it in items[:14]:
        w, h = NS.measure_image_size(it["download_url"])
        if w:
            got.append((w, h))
    tw, th = TARGETS.get(size_id, (0, 0))
    ok = [x for x in got if x[0] >= tw * 0.85 and x[1] >= th * 0.85] if tw else got
    return {"source": sid, "size_id": size_id, "n": len(items),
            "measured": got[:8], "pass": len(ok), "of": len(got),
            "err": err[:60]}


def main() -> int:
    print("=" * 72)
    print("★ 尺寸筛选实测（★ 下载图头量真实像素）")
    print("=" * 72)
    for sid in ("sogou-images", "so-images", "bing-cn-images", "picsum"):
        for size_id in ("fhd", "4k", "phone"):
            r = probe_sizes(sid, "cyberpunk", size_id)
            print(f"  [{r['source']:16s}] {r['size_id']:6s} "
                  f"返回 {r['n']:3d} 条 · 实测 {r['of']:2d} 张中 "
                  f"★ 达标 {r['pass']:2d} 张")
            if r["measured"]:
                print(f"       像素 {r['measured']}")
            if r["err"]:
                print(f"       err {r['err']}")

    print()
    print("=" * 72)
    print("★ 类别筛选实测（★ 类别词是否真的进 URL）")
    print("=" * 72)
    for cat in ("nature", "anime", "space", "city", "fantasy"):
        items, err = NS.search_source("bing-cn-images", "wallpaper", limit=8,
                                       filters={"category_id": cat})
        print(f"  {cat:10s} → {len(items):3d} 条  err={err[:44]}")
        for it in items[:2]:
            print(f"      {it['title'][:58]}")

    print()
    print("=" * 72)
    print("★ 比例筛选实测")
    print("=" * 72)
    for aspect in ("landscape", "portrait", "square"):
        items, err = NS.search_source("sogou-images", "wallpaper", limit=16,
                                       filters={"aspect": aspect})
        items = NS.filter_by_real_size(items, "", aspect, probe=12)
        got = []
        for it in items[:12]:
            w, h = NS.measure_image_size(it["download_url"])
            if w:
                got.append((w, h, NS._orientation(w, h)))
        matched = sum(1 for x in got if x[2] == aspect)
        print(f"  {aspect:10s} → 过滤后 {len(items):3d} 条 · 实测 "
              f"{len(got):2d} 张中 ★ 匹配 {matched:2d} 张")
        if got:
            print(f"       {got[:5]}")

    print()
    print("=" * 72)
    print("★ 排序实测")
    print("=" * 72)
    for sort_id in ("popular", "latest", "random"):
        items, err = NS.search_source("picsum", "wallpaper", limit=8,
                                       filters={"sort_id": sort_id})
        print(f"  {sort_id:8s} → {len(items):3d} 条 · 前 3 id "
              f"{[i['meta'].get('width') for i in items[:3]]} "
              f"{[i['title'][:18] for i in items[:3]]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
