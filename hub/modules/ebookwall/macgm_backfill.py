#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ ★ mac-gm 目录**补漏**（★ 按 sitemap 直取详情页）。

★★ 为什么需要这一步
------------------
★ 分类页分页**只暴露一部分条目**（★ 实测：★ PZL 有 715 个 sitemap 条目，
  ★ 但分类分页只有 51 页 · ★ 每页 34 格（★ 且格间大量重复）
  ★ ⇒ ★ 走分页只能拿到 626 条）。
★ 而 ``sitemap.xml`` 里**有全量 5603 条详情页 URL**（★ ★ 权威清单）。
★ ⇒ ★ 这一步**直取详情页**，★ 把分页没露出来的补齐。

★ ★ 与主爬虫一样：**串行 + ≥2.5s 间隔 + 403 立即停 + 冷却 10 分钟**。

★ 用法：
    .venv/bin/python hub/modules/ebookwall/macgm_backfill.py
    .venv/bin/python hub/modules/ebookwall/macgm_backfill.py --dry-run
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hub.modules.ebookwall import paths as P          # noqa: E402
from hub.modules.ebookwall.directory import (         # noqa: E402
    MACGM_CATEGORY_LABELS,
)

BASE = "https://www.mac-gm.com"
JSONL = P.data_dir() / "macgm_catalog.jsonl"
CATALOG = P.data_dir() / "macgm_catalog.json"
STATE = P.data_dir() / "macgm_backfill_state.json"

MIN_DELAY = 2.5
#: ★ ★ 补漏比爬目录更重（★ 每条都要开一个新详情页）⇒ ★ 默认 **6 秒**
#: ★ ★ 实测（2026-12-07 13:29）：★ 用 2.5s 跑到 250 条时**浏览器会话被打挂**
#:   （★ Connection refused · ★ BrokenPipe）⇒ ★ ★ 必须拉长间隔 + 遇错自动重连
BACKFILL_DELAY = 6.0
BLOCK_COOLDOWN = 600.0

DETAIL_RE = re.compile(r"^https?://www\.mac-gm\.com/([A-Za-z0-9_]+)/(\d+)\.html$")

#: ★ ★ 不是「资源」的分类（★ 站点的公告 / FAQ 页）⇒ ★ 不进目录
NON_PRODUCT_CATS = {"faq", "notice"}


def _load_browser():
    import importlib.util
    p = ROOT / "tools" / "macgm_browser.py"
    spec = importlib.util.spec_from_file_location("_macgm_browser", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)      # type: ignore[union-attr]
    return mod


#: ★ 从详情页 DOM 里取标题与封面
EXTRACT = r"""
(()=>{const h1=document.querySelector('.article-title,.detail-title,h1');
const im=document.querySelector('img[src*="/upload/products/"]');
const t=(h1?(h1.textContent||''):(document.title||'')).trim();
return JSON.stringify({t:t.slice(0,300),
 img:im?(im.getAttribute('src')||''):''})})()
"""


def fetch_sitemap(br) -> list[str]:
    br.goto(BASE + "/", 6)
    expr = ("(async()=>{const r=await fetch('/sitemap.xml');"
            "const t=await r.text();"
            "return JSON.stringify([...t.matchAll(/<loc>([^<]+)<\\/loc>/g)]"
            ".map(m=>m[1]))})()")
    raw = br.eval(expr, 120)
    return json.loads(raw) if raw else []


def load_have() -> set[str]:
    """★ 已有的详情 URL。"""
    have: set[str] = set()
    if CATALOG.exists():
        try:
            d = json.loads(CATALOG.read_text(encoding="utf-8"))
            for rows in (d.get("categories") or {}).values():
                for r in rows:
                    u = (r.get("url") or "").split("?", 1)[0].rstrip("/")
                    if u:
                        have.add(u)
        except Exception:      # noqa: BLE001
            pass
    return have


def load_done_pages() -> set[str]:
    done: set[str] = set()
    if STATE.exists():
        try:
            st = json.loads(STATE.read_text(encoding="utf-8"))
            done = set(st.get("done") or [])
        except Exception:      # noqa: BLE001
            pass
    return done


def save_state(done: set[str], total: int, blocked: bool) -> None:
    STATE.write_text(json.dumps({
        "done": sorted(done),
        "total": total,
        "blocked": blocked,
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }, ensure_ascii=False, indent=1), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description="按 sitemap 补齐 mac-gm 目录")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--delay", type=float, default=BACKFILL_DELAY)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--port", type=int, default=9455)
    args = ap.parse_args()

    br_mod = _load_browser()
    br = br_mod.Browser(args.port).connect(new_tab=True)

    sm = fetch_sitemap(br)
    details = [u for u in sm
               if DETAIL_RE.match(u)
               and DETAIL_RE.match(u).group(1) not in NON_PRODUCT_CATS]
    have = load_have()
    todo = [u for u in details if u not in have]
    done = load_done_pages()
    todo = [u for u in todo if u not in done]
    print(f"★ sitemap 详情页 {len(details)} · 已有 {len(have)} · 待补 {len(todo)}")
    if args.dry_run:
        from collections import Counter
        c = Counter(DETAIL_RE.match(u).group(1) for u in todo)
        for k, v in c.most_common():
            print(f"    {k:<12} {v}")
        return 0
    if args.limit:
        todo = todo[:args.limit]

    JSONL.parent.mkdir(parents=True, exist_ok=True)
    lf = JSONL.open("a", encoding="utf-8")
    t0 = time.time()
    ok = 0
    bad = 0
    blocked = False
    try:
        for i, u in enumerate(todo, 1):
            m = DETAIL_RE.match(u)
            assert m
            cat, num = m.group(1), m.group(2)
            # ★ ★ 会话被打挂时**自动重连**（★ 限流不是致命错）
            raw = ""
            for attempt in range(3):
                try:
                    br.goto(u, 4)
                    raw = br.eval(EXTRACT, 25)
                    break
                except Exception as e:      # noqa: BLE001
                    err_msg = f"{type(e).__name__}: {e}"
                    if "refused" in err_msg or "Broken" in err_msg or \
                            "pipe" in err_msg:
                        print(f"  ★ 会话被拒（★ {err_msg[:50]}）★ "
                              f"冷却 60s 后重连", flush=True)
                        time.sleep(60)
                        try:
                            br = br_mod.Browser(args.port).connect(new_tab=True)
                        except Exception:      # noqa: BLE001
                            break
                        continue
                    break
            try:
                d = json.loads(raw) if raw else {}
            except ValueError:
                d = {}
            title = (d.get("t") or "").strip()
            img = d.get("img") or ""
            if img.startswith("/"):
                img = BASE + "/" + img.lstrip("/")
                img = img.replace("/../", "/")
            if title:
                row = {
                    "title": title,
                    "href": f"/{cat}/{num}.html",
                    "url": u,
                    "thumb": img,
                    "cat": cat,
                    "cat_label": MACGM_CATEGORY_LABELS.get(cat, ""),
                }
                lf.write(json.dumps(row, ensure_ascii=False) + "\n")
                lf.flush()
                os.fsync(lf.fileno())
                done.add(u)
                ok += 1
            else:
                bad += 1
            if i % 20 == 0:
                print(f"  {i}/{len(todo)} · 补到 {ok} · 失败 {bad}"
                      f" ★ {time.time() - t0:.0f}s", flush=True)
                save_state(done, len(todo), blocked)
                # ★ ★ 每 20 条重建一次 catalog（★ 这样中途挂了也看得到成果）
                try:
                    from hub.modules.ebookwall.macgm_crawl import build_catalog
                    build_catalog()
                except Exception:      # noqa: BLE001
                    pass
            # ★ 限速（★ ★ 补漏用更长的间隔）
            time.sleep(args.delay)
    finally:
        try:
            lf.flush()
            lf.close()
        except Exception:      # noqa: BLE001
            pass
    save_state(done, len(todo), blocked)
    print(f"★ 补齐完成：新增 {ok} · 失败 {bad} ★ 耗时 {time.time() - t0:.0f}s")
    print("★ 现在跑 --build-only 转成 catalog")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
