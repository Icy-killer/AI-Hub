#!/usr/bin/env python3
"""mac-gm.com 目录**全量爬虫**（★ 2026-12-07 新版）。

★★ 与旧版 ``tools/macgm_crawl.py`` 的区别（★ 旧版踩过的坑）
--------------------------------------------------------
★ 旧版每翻一页都 ``Page.navigate``（★ **重新导航站点首页会触发频次封禁**，
  ★ 熬了 10 分钟才恢复）⇒ ★ 新版**在同一个标签页里用 ``fetch()`` 翻页**，
  ★ **不重新导航**。
★ 旧版结果只写 JSON（★ 爬一半挂掉 ⇒ 从头再来）⇒ ★ 新版**边爬边写 JSONL**
  （★ 每条一行、★ 追加、★ 每行 flush）⇒ ★ **断点续爬**。
★ 旧版每页间隔 1.2s ⇒ ★ 新版**最小间隔 2.5s**（★ 每分类之间额外多歇）。
★ 旧版遇到 403 会硬冲 ⇒ ★ 新版**立即停 + 冷却 10 分钟**（★ 不硬冲）。

★★ 用法
--------
    # 全量爬（★ 后台跑）
    .venv/bin/python -u hub/modules/ebookwall/macgm_crawl.py --all

    # ★ 断点续爬（★ 直接再跑一次同一条命令即可）
    .venv/bin/python -u hub/modules/ebookwall/macgm_crawl.py --all

    # ★ 只爬某几个分类
    .venv/bin/python -u hub/modules/ebookwall/macgm_crawl.py --cats ACT,RGP

★★ 输出
--------
    data/ebookwall/macgm_catalog.jsonl   ← ★ 边爬边写（★ 断点续爬的锚）
    data/ebookwall/macgm_catalog.json    ← ★ 最终产物（★ 格式与旧版一致）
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
    MACGM_CATEGORIES, MACGM_CATEGORY_LABELS,
)

BASE = "https://www.mac-gm.com"

#: ★ 最小翻页间隔（★ 秒）—— ★ **不许低于 2.5**
MIN_DELAY = 2.5
#: ★ 每个分类之间的额外歇息（★ 秒）—— ★ 比翻页更久
CATEGORY_COOLDOWN = 12.0
#: ★ 被拒（403/429）后的冷却（★ 秒）
BLOCK_COOLDOWN = 600.0

JSONL = P.data_dir() / "macgm_catalog.jsonl"
CATALOG = P.data_dir() / "macgm_catalog.json"
STATE = P.data_dir() / "macgm_crawl_state.json"

ALL_CATS: list[str] = list(MACGM_CATEGORIES.keys())


# ================================================================
# ★ 浏览器会话（★ 复用 tools/macgm_browser.py 的极简 CDP 客户端）
# ================================================================
def _load_browser():
    try:
        from tools import macgm_browser          # type: ignore
        return macgm_browser
    except Exception:      # noqa: BLE001
        pass
    # ★ 退路：★ 从 checkout 根目录的 tools/ 里按路径加载
    import importlib.util
    p = ROOT / "tools" / "macgm_browser.py"
    if not p.exists():
        raise RuntimeError(f"找不到浏览器助手：{p}")
    spec = importlib.util.spec_from_file_location("_macgm_browser", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)      # type: ignore[union-attr]
    return mod


# ================================================================
# ★ 页面内解析（★ 用 DOMParser 解析原始 HTML —— ★ 不依赖 JS 渲染）
# ================================================================
#: ★ 在页面里 fetch + 解析 + 返回条目。
#:
#: ★ 关键点（★ 2026-12-07 实测）：
#:   - 分类页**原始 HTML 里就有全部条目**（ACT 首页 50 个详情链接）
#:   - ⇒ ★ **不需要** JS 渲染 ⇒ ★ **不需要** Page.navigate ⇒ ★ 不触发封禁
#:   - ★ 但页面上还有**「最近下载」侧栏**（★ `UL.scroll-box`），
#:     那些是 ``Aka**** 下载了：xxx`` 形式 ⇒ ★ **不是商品标题**
#:     ⇒ ★ 只取**商品网格**里的 ``img[src*="/upload/products/"]``，
#:       ★ 它的 ``alt`` 就是规范标题。
#:   - 详情链接形如 ``/ACT/5236.html`` ⇒ ★ 用它做**去重键**
FETCH_PARSE = r"""
(async()=>{
 const url=__URL__;
 try{
  const r=await fetch(url,{credentials:'include'});
  const st=r.status;
  const t=await r.text();
  const d=new DOMParser().parseFromString(t,'text/html');
  const seen=new Set();const out=[];
  // ★ 商品网格：★ 只认带 /upload/products/ 封面图的卡片
  d.querySelectorAll('img[src*="/upload/products/"]').forEach(im=>{
   const lk=im.closest('a');if(!lk)return;
   const h=lk.getAttribute('href')||'';
   if(!/^\/[A-Za-z0-9_]+\/\d+\.html$/.test(h))return;
   if(seen.has(h))return;seen.add(h);
   const alt=(im.getAttribute('alt')||'').trim();
   const ttl=alt||(lk.getAttribute('title')||'').trim()
             ||(lk.textContent||'').trim();
   out.push({t:ttl.slice(0,300),h:h,
             img:(im.getAttribute('src')||'')});
  });
  // ★ 页码（★ 从分页控件里抓最大页）
  let mx=1;
  d.querySelectorAll('a[href*="page_"]').forEach(x=>{
   const m=/page_(\d+)\.html/.exec(x.getAttribute('href')||'');
   if(m){const n=parseInt(m[1]);if(n>mx)mx=n;}
  });
  const ind=t.match(/(\d+)\s*\/\s*(\d+)\s*页/);
  if(ind){const n=parseInt(ind[2]);if(n>mx)mx=n;}
  return JSON.stringify({ok:r.ok,status:st,items:out,maxpage:mx,len:t.length});
 }catch(e){return JSON.stringify({ok:false,status:0,err:String(e),items:[]})}
})()
"""


def _fetch_page(br, url: str, timeout: int = 60) -> dict[str, Any]:
    """★ 在标签页里 fetch 一个页面并解析。"""
    expr = FETCH_PARSE.replace("__URL__", json.dumps(url))
    raw = br.eval(expr, timeout)
    if not raw:
        return {"ok": False, "status": 0, "items": [], "maxpage": 1,
                "err": "eval 没返回"}
    try:
        return json.loads(raw)
    except ValueError:
        return {"ok": False, "status": 0, "items": [], "maxpage": 1,
                "err": "返回不是 JSON"}


def _norm_href(h: str) -> str:
    """★ 详情页 URL 归一（★ 站点有 ``?`` 参数差异）。

    ★ 归一规则：★ 只保留 ``/分类/数字.html``（★ 丢掉 query / fragment）。
    """
    h = (h or "").split("?", 1)[0].split("#", 1)[0]
    return h.rstrip("/")


#: ★ 侧栏「谁下载了」前缀（★ 形如 ``Aka**** 下载了：``）
_NOISE_RE = re.compile(r"^\s*[\w\-\u4e00-\u9fff*\s]{1,20}?下载了[：:]\s*")


def _clean_title(t: str) -> str:
    """★ 清掉标题里的噪声（★ 侧栏文案 / 尾部积分）。

    ★ 只在**看起来像噪声**时才动（★ 不然会把正常标题改坏）。
    """
    t = (t or "").strip()
    if not t:
        return t
    t2 = _NOISE_RE.sub("", t)
    # ★ 尾部「15积分」这种（★ 正文标题不会带）
    t2 = re.sub(r"\s*\d+\s*积分\s*$", "", t2).strip()
    return t2 or t


# ================================================================
# ★ 断点续爬
# ================================================================
def load_done() -> tuple[set[str], set[str]]:
    """★ 读 JSONL ⇒ ★ 返回（已抓到的详情 URL 集合, 已完成的页码标记集合）。"""
    done_urls: set[str] = set()
    done_pages: set[str] = set()
    if not JSONL.exists():
        return done_urls, done_pages
    with JSONL.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue          # ★ 半行（★ 崩溃时）→ 跳过
            if d.get("_page"):
                done_pages.add(str(d["_page"]))
            u = d.get("href")
            if u:
                done_urls.add(u)
    return done_urls, done_pages


def read_state() -> dict[str, Any]:
    if STATE.exists():
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except Exception:      # noqa: BLE001
            return {}
    return {}


def write_state(st: dict[str, Any]) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=1),
                     encoding="utf-8")


# ================================================================
# ★ 主流程
# ================================================================
def crawl(cats: list[str], *, port: int = 9455, delay: float = MIN_DELAY,
          cat_delay: float = CATEGORY_COOLDOWN, max_pages: int = 0,
          verbose: bool = True, log=print) -> dict[str, Any]:
    """★ 爬目录（★ 断点续爬）。"""
    br_mod = _load_browser()
    br = br_mod.Browser(port).connect(new_tab=True)

    # ★ 在一个普通页面里执行同源 fetch（★ 站点同源即可）
    br.goto(BASE + "/macgames/", 6)

    done_urls, done_pages = load_done()
    st = read_state()
    st.setdefault("started_at", time.strftime("%Y-%m-%d %H:%M:%S"))
    st.setdefault("cats", {})

    JSONL.parent.mkdir(parents=True, exist_ok=True)
    # ★ 追加模式（★ 断点续爬的关键）
    lf = JSONL.open("a", encoding="utf-8")

    t_start = time.time()
    new_rows = 0
    total_rows = len(done_urls)
    blocked = False

    try:
        for ci, cat in enumerate(cats):
            if cat in st["cats"] and st["cats"][cat].get("done") \
                    and st["cats"][cat].get("pages_done") \
                    >= st["cats"][cat].get("maxpage", 0):
                log(f"★ {cat}: 已完成（★ 跳过）")
                continue

            # ★ 第一页：★ 拿总页数
            first = _fetch_page(br, f"{BASE}/{cat}/")
            if not first.get("ok") or first.get("status") in (403, 429):
                log(f"★ {cat}: 第一页被拒（status={first.get('status')}）"
                    f" ★ 冷却 {BLOCK_COOLDOWN:.0f}s")
                st["cats"][cat] = {"blocked": True, "at": time.strftime("%H:%M:%S")}
                write_state(st)
                time.sleep(BLOCK_COOLDOWN)
                blocked = True
                continue

            maxpage = int(first.get("maxpage") or 1)
            if maxpage <= 1:
                # ★ 没有分页 ⇒ ★ 可能这个分类是空分类
                maxpage = 1
            st["cats"][cat] = {"maxpage": maxpage, "pages_done": 0,
                               "started": time.strftime("%H:%M:%S")}
            write_state(st)
            if verbose:
                log(f"★ {cat}: 共 {maxpage} 页")

            for p in range(1, maxpage + 1):
                if max_pages and p > max_pages:
                    log(f"  ★ {cat}: 到 --pages 上限（{max_pages}）")
                    break
                page_key = f"{cat}#{p}"
                if page_key in done_pages:
                    st["cats"][cat]["pages_done"] = p
                    continue

                if p == 1:
                    res = first
                else:
                    url = f"{BASE}/{cat}/page_{p}.html"
                    res = _fetch_page(br, url)
                    if not res.get("ok") or res.get("status") in (403, 429):
                        log(f"  ★ {cat} p{p}: 被拒（status={res.get('status')}）"
                            f" ★ 冷却 {BLOCK_COOLDOWN:.0f}s 后停")
                        st["cats"][cat].update({"blocked": True,
                                                "blocked_at_page": p})
                        write_state(st)
                        time.sleep(BLOCK_COOLDOWN)
                        blocked = True
                        break
                    time.sleep(delay)       # ★ ★ 翻页间隔

                items = res.get("items") or []
                catdir = (cat or "").strip("/")
                wrote = 0
                for it in items:
                    h = _norm_href(it.get("h", ""))
                    if not h or h in done_urls:
                        continue
                    done_urls.add(h)
                    img = it.get("img") or ""
                    if img.startswith("/"):
                        # ★ 站点有些封面路径是 ``/../upload/...``（★ 多余的上一级）
                        img = BASE + "/" + img.lstrip("/")
                        img = img.replace("/../", "/")
                    # ★ 统一去掉查询串
                    img = img.split("?", 1)[0]
                    row = {
                        "title": _clean_title(it.get("t") or ""),
                        "href": h,
                        "url": BASE + h,
                        "thumb": img,
                        "cat": h.strip("/").split("/")[0],
                        "cat_label": MACGM_CATEGORY_LABELS.get(
                            h.strip("/").split("/")[0], ""),
                    }
                    lf.write(json.dumps(row, ensure_ascii=False) + "\n")
                    wrote += 1
                    new_rows += 1
                lf.write(json.dumps({"_page": page_key,
                                     "_n": wrote,
                                     "_t": time.time()}) + "\n")
                lf.flush()             # ★ ★ 每页 flush ⇒ ★ 断点安全
                os.fsync(lf.fileno())
                done_pages.add(page_key)
                st["cats"][cat]["pages_done"] = p
                st["cats"][cat]["count"] = st["cats"][cat].get("count", 0) + wrote
                write_state(st)
                if verbose and (wrote or p % 10 == 0):
                    log(f"  {cat} p{p}/{maxpage}: +{wrote}"
                        f"（总 {total_rows + new_rows}）"
                        f" ★ {time.time() - t_start:.0f}s")

            if st["cats"][cat].get("blocked"):
                break
            # ★ 分类之间多歇（★ 别硬冲）
            time.sleep(cat_delay)
    finally:
        try:
            lf.flush()
            lf.close()
        except Exception:      # noqa: BLE001
            pass

    st["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    st["total"] = len(done_urls)
    st["new"] = new_rows
    st["elapsed_s"] = int(time.time() - t_start)
    st["blocked"] = blocked
    write_state(st)

    # ★ 转成最终 catalog（★ 格式与旧版一致）
    build_catalog()
    return {"total": len(done_urls), "new": new_rows,
            "elapsed_s": int(time.time() - t_start), "blocked": blocked,
            "state": st}


def build_catalog() -> dict[str, Any]:
    """★ JSONL → ``macgm_catalog.json``（★ **格式与旧版完全一致**）。"""
    cats: dict[str, list[dict[str, Any]]] = {}
    seen: set[str] = set()
    if JSONL.exists():
        with JSONL.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or '"_page"' in line[:12]:
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                h = d.get("href")
                if not h or h in seen:
                    continue
                seen.add(h)
                c = d.get("cat") or h.strip("/").split("/")[0]
                cats.setdefault(c, []).append(d)
    total = sum(len(v) for v in cats.values())
    CATALOG.parent.mkdir(parents=True, exist_ok=True)
    CATALOG.write_text(json.dumps({
        "crawled_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "total": total,
        "categories": cats,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"total": total, "categories": len(cats)}


def main() -> int:
    ap = argparse.ArgumentParser(description="爬 mac-gm.com 全站目录")
    ap.add_argument("--cats", default="")
    ap.add_argument("--all", action="store_true",
                    help="★ 爬全部分类")
    ap.add_argument("--pages", type=int, default=0,
                    help="★ 每个分类最多爬几页（★ 0 = 不限）")
    ap.add_argument("--port", type=int, default=9455)
    ap.add_argument("--delay", type=float, default=MIN_DELAY)
    ap.add_argument("--cat-delay", type=float, default=CATEGORY_COOLDOWN)
    ap.add_argument("--build-only", action="store_true",
                    help="★ 只把 JSONL 转成 JSON（★ 不爬）")
    args = ap.parse_args()

    if args.build_only:
        r = build_catalog()
        print(f"★ 已转成 {CATALOG}：{r['total']} 条 / {r['categories']} 分类")
        return 0

    cats = ([c.strip() for c in args.cats.split(",") if c.strip()]
            if args.cats else list(ALL_CATS))
    print(f"★ 爬 {len(cats)} 个分类（★ 间隔 {args.delay}s · ★ 分类间 {args.cat_delay}s）")
    res = crawl(cats, port=args.port, delay=args.delay,
                cat_delay=args.cat_delay, max_pages=args.pages)
    print(f"★ 完成：共 {res['total']} 条（★ 本次新增 {res['new']}）"
          f" ★ 耗时 {res['elapsed_s']}s"
          + ("  ★ **中途被限流冷却**" if res["blocked"] else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
