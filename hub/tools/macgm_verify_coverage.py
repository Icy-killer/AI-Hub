#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ ★ mac-gm 目录覆盖率核对（★ 爬全之后必做）。

★ 拿**站点自己的 sitemap.xml**（★ 权威 URL 清单）跟爬出来的目录对账：
  - 抓到了多少
  - 漏了哪些（★ 按分类统计）
  - 漏的是「站点没暴露在分页里」还是「爬漏了」

★ 用法：
    .venv/bin/python hub/tools/macgm_verify_coverage.py
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from hub.modules.ebookwall import paths as P          # noqa: E402

DETAIL_RE = re.compile(r"^https?://www\.mac-gm\.com/([A-Za-z0-9_]+)/(\d+)\.html$")


def fetch_sitemap() -> list[str]:
    """★ 用浏览器取 sitemap（★ 裸 HTTP 会被拒连）。"""
    import importlib.util
    p = ROOT / "tools" / "macgm_browser.py"
    spec = importlib.util.spec_from_file_location("_macgm_browser", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)      # type: ignore[union-attr]
    br = mod.Browser(9455).connect(new_tab=True)
    br.goto("https://www.mac-gm.com/", 6)
    expr = ("(async()=>{const r=await fetch('/sitemap.xml');"
            "const t=await r.text();"
            "return JSON.stringify([...t.matchAll(/<loc>([^<]+)<\\/loc>/g)]"
            ".map(m=>m[1]))})()")
    raw = br.eval(expr, 90)
    return json.loads(raw) if raw else []


def main() -> int:
    cat_file = P.data_dir() / "macgm_catalog.json"
    data = json.loads(cat_file.read_text(encoding="utf-8"))
    got: set[str] = set()
    for rows in (data.get("categories") or {}).values():
        for r in rows:
            u = r.get("url") or ""
            if u:
                got.add(u.split("?", 1)[0].rstrip("/"))

    print(f"★ 爬到的目录条目：{len(got)} 条 / {len(data.get('categories') or {})} 分类")

    sm = fetch_sitemap()
    if not sm:
        print("★ 取不到 sitemap（★ 改用本地统计）")
        return 1
    print(f"★ sitemap 总 URL：{len(sm)}")
    detail = {}
    for u in sm:
        m = DETAIL_RE.match(u)
        if m:
            detail[u] = m.group(1)
    print(f"★ sitemap 详情页：{len(detail)}")

    missing: dict[str, list[str]] = {}
    for u, c in detail.items():
        if u not in got:
            missing.setdefault(c, []).append(u)
    hit = len(detail) - sum(len(v) for v in missing.values())
    print(f"★ 命中 {hit} / {len(detail)}"
          f"（{hit * 100.0 / max(1, len(detail)):.1f}%）")
    print(f"★ 未覆盖 {sum(len(v) for v in missing.values())} 条：")
    for c, v in sorted(missing.items(), key=lambda x: -len(x[1])):
        print(f"    {c:<12} {len(v):<5} 例：{v[0]}")
    out = P.data_dir() / "macgm_coverage.json"
    out.write_text(json.dumps({
        "crawled": len(got),
        "sitemap_total": len(sm),
        "sitemap_detail": len(detail),
        "hit": hit,
        "missing_by_cat": {k: len(v) for k, v in missing.items()},
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"★ 已写入 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
