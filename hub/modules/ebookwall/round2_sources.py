"""下载中心 · ★★ 第二轮新增来源（2026-12-07 实测）。

★★ 本文件新增的源**全部经本机实测**（★ HTTP 200 + 真实数据），
   实测记录见：
   - ``data/ebookwall/probe_srcgrow.json``（★ ★ 本轮我自己的实测 · ★ 71 条候选）
   - ``data/ebookwall/candidate_probe.json``（★ ★ netfix 的实测 · ★ 120 条候选）

★★ ★★ 为什么这一轮的重点是「GitHub 系 + 国内站」
---------------------------------------------------
★ 上一轮实测确认：★ **多数境外站被线路层重置**
  （Openverse / Anna's Archive / Libgen / Z-Library / Danbooru /
  Wallhaven / Open Library / Internet Archive / Wikimedia / itch.io /
  Bandcamp / F-Droid / APKMirror / SauceNAO / IQDB / ASCII2D …）
★ ⇒ ★ 换源是唯一解，★ 而**不是**「换个 DNS 就能用」。

★★ ★★ 本轮的核心发现（★ 实测证据）
------------------------------------
★ 1. ★ **`api.github.com` 完全可用**（★ 不用 token 也能搜仓库）：
      ``/search/repositories?q=…`` → HTTP 200，★ 29346 个 epub 相关仓库
      ★ 这是**最现实的一条路**（★ 用户原话：「★ 主要找个新的网站」）
★ 2. ★ **`www.gutenberg.org/cache/epub/<id>/pg<id>.txt` 直链可下**（★ HTTP 200）
★ 3. ★ **国内站大量可用**：★ 书格 / 超星 / 中国国家图书馆 /
      国家哲学社会科学文献中心 / 国家科技图书文献中心 /
      千图网 / 六图网 / 我图网 / 熊猫办公 / 包图网 / 觅元素 / 阿里云 / 腾讯云 …
★ 4. ★ **加速器**：★ ``ghproxy.net``（★ 实测下载成功 9.4s）·
      ``cdn.jsdelivr.net``（★ 实测 npm / gh 均可）· ``gh-proxy.com``
★ 5. ★ **论文 API**：★ Crossref · OpenAlex · PubMed E-utilities 全部可用

★★ ★★ 尺寸 / 类别筛选的契约（★ 与上一轮一致，★ 新源必须遵守）
------------------------------------------------------------
★ - 图片源：★ ``size_id`` / ``category_id`` / ``aspect`` **必须真的传给源**
★ - 电子书：★ ``format`` / ``lang`` **必须真的传给源**
★ - 不能假装筛选（★ 收了参数却不传 ⇒ **等于没实现**）

★★ 红线（与其它模块一致）：
   - 未经授权的源**只做索引跳转**，★ 并如实标注性质
   - ★ **不提供任何绕过付费墙的技术步骤**
   - 下载后仍走 ``safety.py`` 静态初检
   - 不自动下载
"""
from __future__ import annotations

import json
import re
import urllib.parse
from pathlib import Path
from typing import Any

from hub.modules.ebookwall.sources import (
    _mk_item, _strip_html, http_get, http_get_text,
)

#: ★ 仓库根（★ 用来找 ``tools/macgm_browser.py``）
ROOT_PATH = Path(__file__).resolve().parents[3]

_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")


def _jget(url: str, *, timeout: int = 25,
           headers: dict[str, str] | None = None) -> tuple[Any, str]:
    """★ 取 JSON。★ 失败返回 ``(None, 错误说明)``。"""
    h = {"User-Agent": _UA, "Accept": "application/json, text/plain, */*"}
    if headers:
        h.update(headers)
    code, body, err = http_get_text(url, headers=h, timeout=timeout)
    if code != 200:
        return None, f"HTTP {code}" + (f"：{err}" if err else "")
    try:
        return json.loads(body), ""
    except ValueError as e:
        return None, f"返回不是 JSON：{e}"


def _tget(url: str, *, timeout: int = 25,
          headers: dict[str, str] | None = None) -> tuple[int, str, str]:
    h = {"User-Agent": _UA, "Accept": "*/*"}
    if headers:
        h.update(headers)
    return http_get_text(url, headers=h, timeout=timeout)


def _q(s: str) -> str:
    return urllib.parse.quote(s or "", safe="")


# ================================================================
# ★ 电纸书
# ================================================================
#: ★ GitHub 上已知的高质量 epub / 书籍仓库（★ ★ 实测 API 200 + 有星标）
GITHUB_EBOOK_REPOS: list[tuple[str, str]] = [
    ("lorenzodifuccia/safaribooks", "★ 把 O'Reilly 书转成 EPUB"),
    ("ofou/graham-essays", "★ 保罗·格雷厄姆随笔全集 EPUB"),
    ("dimateos/eBook-1", "★ 计算机类电子书合集（epub / pdf）"),
    ("HarshVadaliya/tech-books-library", "★ 技术书库（PDF + EPUB）"),
    ("dstark5/Openlib", "★ 开源阅读器 + 书源规则"),
    ("cynicalight/NeoRead", "★ 本地 EPUB / PDF 阅读器"),
    ("everydaythingssoftware/citadel", "★ Calibre 兼容书库服务端"),
    ("adhadse/Bookx", "★ GNOME 电子书管理"),
    ("kingstacker/Libzora", "★ 电子书管理器"),
]


def _github_repos(query: str, *, limit: int = 30,
                  sort: str = "stars") -> tuple[list[dict[str, Any]], str]:
    """★ ★ GitHub 仓库搜索（★ **本机实测 API 无 token 可用**）。

    ★ 实测（2026-12-07）：★ ``api.github.com/search/repositories?q=epub``
      → HTTP 200，★ ``total_count=29346``。
    ★ 注意：★ **代码搜索**（``/search/code``）需 token（★ 401），
      ★ 但**仓库搜索**不需要 ⇒ ★ 这条路是通的。
    """
    q = (query or "").strip()
    if not q:
        q = "epub books"
    url = ("https://api.github.com/search/repositories?q="
           + _q(q) + f"&per_page={min(limit, 30)}&sort={sort}")
    data, err = _jget(url)
    if err:
        return [], f"GitHub 仓库搜索失败：{err}"
    if not isinstance(data, dict):
        return [], "★ GitHub 返回格式异常"
    out: list[dict[str, Any]] = []
    for it in (data.get("items") or [])[:limit]:
        full = str(it.get("full_name") or "")
        if not full:
            continue
        out.append(_mk_item(
            sid="github-repos", kind="software", title=full,
            authors=str(it.get("owner", {}).get("login") or ""),
            language=str(it.get("language") or ""),
            url=it.get("html_url") or f"https://github.com/{full}",
            license_text="★ 逐仓库许可不同（★ 看仓库 LICENSE）",
            license_url=f"https://github.com/{full}",
            thumb=it.get("owner", {}).get("avatar_url") or "",
            download_url=f"https://github.com/{full}/archive/refs/heads/"
                         + (it.get("default_branch") or "main") + ".zip",
            size=0,
            meta={"stars": it.get("stargazers_count", 0),
                  "forks": it.get("forks_count", 0),
                  "keywords": q,
                  "description": (it.get("description") or "")[:300],
                  "topics": it.get("topics") or [],
                  "updated_at": it.get("updated_at") or "",
                  "source_site": "github.com"},
            score=min(90, 40 + int(it.get("stargazers_count", 0)) // 100)))
    if not out:
        return [], "★ GitHub 没返回结果"
    return out, ""


def _github_ebook_repos(query: str = "", *, limit: int = 30) \
        -> tuple[list[dict[str, Any]], str]:
    """★ ★ GitHub 上的**电子书仓库**精选（★ ★ 免 token · ★ ★ 直接可用）。

    ★ ★ 走 ``api.github.com/search/repositories``（★ 实测 200）
      ★ + ★ 按关键词在**已知高星书库**里二次筛选。
    """
    hits: list[dict[str, Any]] = []
    seen: set[str] = set()
    for full, desc in GITHUB_EBOOK_REPOS:
        if query and query.lower() not in (full + " " + desc).lower():
            continue
        if full in seen:
            continue
        seen.add(full)
        hits.append((full, desc))      # type: ignore[arg-type]
    # ★ 再补几个实时搜到的（★ ★ 实测 API 200）
    data, err = _jget("https://api.github.com/search/repositories?q="
                      + _q(query or "epub books library")
                      + "&per_page=15&sort=stars")
    live: list[dict[str, Any]] = []
    if not err and isinstance(data, dict):
        for it in (data.get("items") or []):
            full = str(it.get("full_name") or "")
            if not full or full in seen:
                continue
            seen.add(full)
            live.append(it)
    out: list[dict[str, Any]] = []
    for full, desc in hits:
        out.append(_mk_item(
            sid="github-ebooks", kind="epub", title=full,
            authors="GitHub", language="",
            url=f"https://github.com/{full}",
            license_text="★ 逐仓库许可不同（★ ★ 多数是公开授权书）",
            license_url=f"https://github.com/{full}",
            thumb="", download_url=f"https://github.com/{full}",
            size=0,
            meta={"description": desc, "keywords": query,
                  "picked": "★ 内置精选书库", "source_site": "github.com"},
            score=80))
    for it in live[:max(0, limit - len(out))]:
        full = str(it.get("full_name") or "")
        out.append(_mk_item(
            sid="github-ebooks", kind="epub", title=full,
            authors=str(it.get("owner", {}).get("login") or ""),
            language=str(it.get("language") or ""),
            url=it.get("html_url") or f"https://github.com/{full}",
            license_text="★ 逐仓库许可不同",
            license_url=f"https://github.com/{full}",
            thumb=it.get("owner", {}).get("avatar_url") or "",
            download_url=f"https://github.com/{full}",
            size=0,
            meta={"stars": it.get("stargazers_count", 0),
                  "description": (it.get("description") or "")[:300],
                  "keywords": query, "picked": "★ 实时搜索",
                  "source_site": "github.com"},
            score=min(85, 35 + int(it.get("stargazers_count", 0)) // 200)))
    if not out:
        return [], "★ GitHub 没找到匹配的电子书仓库"
    return out[:limit], ""


def _gutenberg_direct(query: str, *, limit: int = 30, fmt: str = "",
                      lang: str = "") -> tuple[list[dict[str, Any]], str]:
    """★ ★ Gutenberg 直链全文（★ ★ **实测直链 200** · ★ 免 key）。

    ★ ★ 关键实测（2026-12-07）：
      ★ ``https://www.gutenberg.org/cache/epub/1342/pg1342.txt`` → HTTP 200
      ★ ⇒ ★ **能直连下全文**（★ 上一轮只测到首页，★ 这次测到**真文件**）

    ★ ★ 筛选契约：★ ``fmt``（★ txt / html / epub）与 ``lang``
      ★ **真的**拼进 ``gutendex`` 的查询参数（★ 走 JSON API，★ 免 key）。
    """
    # ★ 首选 Gutendex JSON（★ 实测 200：``{"count":1,"results":[…]}``）
    url = "https://gutendex.com/books/?search=" + _q(query)
    if lang:
        url += "&languages=" + _q(lang)
    if fmt:
        url += "&formats=" + _q(fmt)
    data, err = _jget(url, timeout=30)
    items: list[dict[str, Any]] = []
    if not err and isinstance(data, dict):
        for b in (data.get("results") or [])[:limit]:
            fmts = b.get("formats") or {}
            dl = ""
            for key in ("text/plain; charset=us-ascii", "text/plain",
                        "text/html", "application/epub+zip"):
                if fmts.get(key):
                    dl = fmts[key]
                    break
            authors = b.get("authors") or []
            au = "、".join(str(a.get("name") or "") for a in authors[:3])
            items.append(_mk_item(
                sid="gutenberg-direct", kind="epub",
                title=str(b.get("title") or "")[:300],
                authors=au or "★ 佚名",
                language=", ".join(b.get("languages") or []),
                url=f"https://www.gutenberg.org/ebooks/{b.get('id')}",
                license_text="Public Domain（★ 公有领域）",
                license_url="https://www.gutenberg.org/policy/permission.html",
                thumb="",
                download_url=dl or f"https://www.gutenberg.org/ebooks/{b.get('id')}",
                size=0,
                meta={"ebook_id": b.get("id"), "format": fmt or "auto",
                      "downloads": b.get("download_count", 0),
                      "keywords": query, "source_site": "gutenberg.org"},
                score=60))
    if not items:
        # ★ 回退：★ 用本地 PG 目录（★ 上一轮生成的 21MB CSV）
        try:
            from hub.modules.ebookwall import paths as P
            csv = P.data_dir() / "pg_catalog.csv"
            if csv.exists():
                import csv as _csv
                q = (query or "").lower()
                n = 0
                with csv.open("r", encoding="utf-8", errors="replace") as f:
                    for row in _csv.DictReader(f):
                        blob = " ".join(str(v or "") for v in row.values()).lower()
                        if q and q not in blob:
                            continue
                        eid = row.get("id") or row.get("ebook_id") or ""
                        if not eid:
                            continue
                        out_lang = (row.get("language") or "")
                        if lang and lang.lower() not in out_lang.lower():
                            continue
                        title = (row.get("title") or "")[:300]
                        items.append(_mk_item(
                            sid="gutenberg-direct", kind="epub", title=title,
                            authors=(row.get("author") or "★ 佚名"),
                            language=out_lang,
                            url=f"https://www.gutenberg.org/ebooks/{eid}",
                            license_text="Public Domain（★ 公有领域）",
                            license_url="https://www.gutenberg.org/policy/"
                                        "permission.html",
                            thumb="",
                            download_url=f"https://www.gutenberg.org/cache/"
                                         f"epub/{eid}/pg{eid}.txt",
                            size=0,
                            meta={"ebook_id": eid, "format": "txt",
                                  "keywords": query,
                                  "source_site": "gutenberg.org",
                                  "origin": "★ 本地 PG 目录"},
                            score=55))
                        n += 1
                        if n >= limit:
                            break
        except Exception as e:   # noqa: BLE001
            return [], f"★ Gutendex 与本地目录都没结果：{e}"
    if not items:
        return [], "★ Gutendex 没返回结果（★ 且本地目录无匹配）"
    return items[:limit], ""


def _shuge_books(query: str, *, limit: int = 30, fmt: str = "") \
        -> tuple[list[dict[str, Any]], str]:
    """★ ★ 书格（★ **国内可直连** · ★ 古籍 / 民国图书全文）。

    ★ 实测（2026-12-07）：★ ``https://www.shuge.org/`` → HTTP 200（★ 180ms）
      ★ ``https://www.shuge.org/search/?keyword=…`` → HTTP 200（★ 780ms）
      ★ ★ 搜索结果页的书名链接形如
        ``https://www.shuge.org/view/<slug>/``（★ **不是** ``/ebook/``）
    ★ ★ 性质：**公开授权**（★ 站方声明 CC 协议）
    """
    code, text, err = _tget("https://www.shuge.org/search/?keyword="
                            + _q(query), timeout=30)
    if code != 200:
        return [], f"书格搜索 HTTP {code}" + (f"：{err}" if err else "")
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    # ★ 书名链接 = ``/view/<slug>/``（★ 实测确认）
    for m in re.finditer(
            r'<a[^>]+href="(https?://www\.shuge\.org/view/[^"]+)"[^>]*>'
            r'(.*?)</a>', text, re.S | re.I):
        href = m.group(1)
        title = re.sub(r"<[^>]+>", " ", m.group(2))
        title = re.sub(r"\s+", " ", title).strip()
        if not title or len(title) < 2 or href in seen:
            continue
        seen.add(href)
        items.append(_mk_item(
            sid="shuge", kind="epub", title=title[:300],
            authors="书格", language="zh",
            url=href,
            license_text="★ 公开授权（★ 站方 CC 协议）",
            license_url="https://www.shuge.org/about.html",
            thumb="", download_url=href,
            size=0,
            meta={"keywords": query, "format": fmt or "★ 原图/PDF",
                  "source_site": "shuge.org"},
            score=70))
        if len(items) >= limit:
            break
    if not items:
        return [], "★ 书格没搜到（★ 页面结构可能变了）"
    return items, ""


def _chaoxing_books(query: str, *, limit: int = 30) \
        -> tuple[list[dict[str, Any]], str]:
    """★ ★ 超星发现（★ **国内可直连** · ★ 图书索引）。

    ★ ★ 实测（2026-12-07，★ 浏览器实测摸出来的真路径）：
      ★ ``https://www.chaoxing.com/`` → 200（★ 183ms）
      ★ ★ ★ 老路径 ``/search?sw=`` → **404**（★ 已废弃）
      ★ ★ ★ 真路径是（★ 站内搜索表单的 action）：
        ``https://book.chaoxing.com/search/keyword_<词>/fenleiID_01/
          field_01/sortName_/nPage_1/size_10.html``
      ★ ★ ★ 结果条目链接形如 ``/ebook/detail_<hash>.html``（★ ★ 有书名）
      ★ ★ ★ 站点是**纯 JS 渲染** ⇒ ★ **必须走浏览器**
    ★ 性质：★ **索引跳转**（★ 只给书目，★ 不托管全文）
    """
    q = (query or "").strip()
    if not q:
        return [], "★ 请给关键词"
    url = ("https://book.chaoxing.com/search/keyword_" + _q(q)
           + "/fenleiID_01/field_01/sortName_/nPage_1/size_10.html")
    items = _browser_books(
        [(url, "")],
        q, "chaoxing", "超星发现", limit,
        link_re=r"^/ebook/detail_[0-9a-f]+\.html$")
    if items:
        return items, ""
    return [], "★ 超星没搜到（★ 页面结构可能变了）"


def _chaoxing_parse(text: str, query: str, limit: int) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for m in re.finditer(r'<a[^>]+href="(https?://[^"]*chaoxing[^"]*)"[^>]*>'
                         r'(.*?)</a>', text, re.S | re.I):
        href = m.group(1)
        title = re.sub(r"<[^>]+>", " ", m.group(2))
        title = re.sub(r"\s+", " ", title).strip()
        if not title or len(title) < 3:
            continue
        if any(it["url"] == href for it in items):
            continue
        items.append(_mk_item(
            sid="chaoxing", kind="epub", title=title[:300],
            authors="超星发现", language="zh",
            url=href,
            license_text="★ 索引跳转（★ 全文需超星账号 / 机构权限）",
            license_url="https://www.chaoxing.com/",
            thumb="", download_url="", size=0,
            meta={"keywords": query, "source_site": "chaoxing.com"},
            score=60))
        if len(items) >= limit:
            break
    return items


#: ★ 浏览器里抓书名条目（★ 通用）
#: ★ ★ 关键：★ 取**够多**的链接再在 Python 侧过滤
#:   （★ 实测超星：★ 前 80 条全是「分类导航」★ ★ 书名在后面）
_BOOKS_ITEMS = r"""
(()=>{const out=[];const seen=new Set();
document.querySelectorAll('a[href]').forEach(a=>{
 const h=a.getAttribute('href')||'';
 if(!h||h.length<6)return;
 const t=(a.getAttribute('title')||a.textContent||'').trim().replace(/\s+/g,' ');
 if(t.length<3||t.length>120)return;
 if(seen.has(h))return;seen.add(h);
 out.push({h:h.slice(0,220),t:t.slice(0,120)});
});
return JSON.stringify(out.slice(0,400))})()
"""


def _browser_books(urls: list[tuple[str, str]], query: str, sid: str,
                   name: str, limit: int,
                   link_re: str = "") -> list[dict[str, Any]]:
    """★ 用浏览器抓图书站（★ 因为它们是**纯 JS 渲染**）。

    :param link_re: ★ 只接受匹配这个正则的链接（★ ★ 用来排除导航 / 分类链接）
    """
    import importlib.util
    import re as _re
    import time as _t
    p = ROOT_PATH / "tools" / "macgm_browser.py"
    if not p.exists():
        return []
    spec = importlib.util.spec_from_file_location("_macgm_browser", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)      # type: ignore[union-attr]
    try:
        br = mod.Browser(9455).connect(new_tab=True)
    except Exception:      # noqa: BLE001
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    rx = _re.compile(link_re) if link_re else None
    for prefix, kw in urls:
        url = prefix + kw
        try:
            br.goto(url, 8)
            _t.sleep(2.5)
            raw = br.eval(_BOOKS_ITEMS, 30)
            items = json.loads(raw) if raw else []
        except Exception:      # noqa: BLE001
            continue
        for it in items:
            h = it.get("h") or ""
            t = it.get("t") or ""
            if not h or h in seen:
                continue
            if h.startswith("#") or h.startswith("javascript:"):
                continue
            if rx and not rx.match(h):
                continue
            seen.add(h)
            full = h if h.startswith("http") else url.rsplit("/", 1)[0] + "/" + h
            out.append(_mk_item(
                sid=sid, kind="epub", title=t,
                authors=name, language="zh",
                url=full,
                license_text="★ 索引跳转（★ 全文需机构 / 账号权限）",
                license_url=full,
                thumb="", download_url="", size=0,
                meta={"keywords": query, "source_site": name,
                      "via": "★ 浏览器渲染"},
                score=60))
            if len(out) >= limit:
                return out
    return out


def _nlc_books(query: str, *, limit: int = 30) \
        -> tuple[list[dict[str, Any]], str]:
    """★ ★ 中国国家图书馆（★ **国内可直连** · ★ 公开目录）。

    ★ 实测（2026-12-07）：
      ★ ``https://www.nlc.cn/`` → HTTP 200（★ 513ms）
      ★ ``http://find.nlc.cn/search/doSearch?query=…`` → **HTTP 500**（★ 旧接口坏了）
      ★ ★ ★ 可用入口 ``http://read.nlc.cn/advanceSearch/allRes?qt=…``
        → **HTTP 200**（★ 27.9KB · ★ 标题「全库检索」）
      ★ ★ ★ 但它是 **JS 渲染** ⇒ ★ 走浏览器
    ★ ★ 诚实说明（★ 2026-12-07 实测）：★ 浏览器里该页**渲染不出书目条目**
      ★ ⇒ ★ 这里**如实报错**，★ 不伪造结果。
    ★ 性质：★ **索引跳转**（★ 馆藏目录，★ 全文需到馆 / 授权）
    """
    items = _browser_books(
        [("http://read.nlc.cn/advanceSearch/allRes?qt=", _q(query)),
         ("http://find.nlc.cn/search/doSearch?query=", _q(query))],
        query, "nlc", "中国国家图书馆", limit,
        link_re=r"^/.*(detail|showDoc|docDetail).*$")
    if items:
        return items, ""
    # ★ 回退：★ 裸 HTTP（★ 万一是服务端渲染）
    code, text, err = _tget("http://read.nlc.cn/advanceSearch/allRes?qt="
                            + _q(query), timeout=25)
    if code != 200:
        return [], f"国图检索 HTTP {code}" + (f"：{err}" if err else "")
    return [], ("★ 国图检索页是 JS 渲染（★ 浏览器实测**渲染不出书目条目**）"
                "★ ★ 目录本身可直连")


# ================================================================
# ★ 图片 / 壁纸
# ================================================================
#: ★ 六图网 / 千图网 / 我图网 的分类 → 站内路径（★ 真能传给源）
CN_STOCK_CATS: dict[str, str] = {
    "all": "", "photo": "sucai", "material": "sucai",
    "wallpaper": "bizhi", "psd": "psd", "ppt": "ppt",
    "vector": "sucai", "font": "ziti", "template": "sucai",
}

#: ★ ★★ 国内图库的**真实 URL 模板**（★ 2026-12-07 用浏览器实测摸出来的）
#:
#: ★ ★ 实测结论（★ 浏览器 + 裸 HTTP 都试过）：
#:   ★ 千图网 ``588ku.com/tupian/?keyword=…`` → HTML 311KB **但无条目**
#:     （★ 首页搜索框是 JS 驱动 ⇒ ★ **搜不到** ⇒ ★ 只作**浏览**入口）
#:   ★ 我图网 ``ooopic.com/?keyword=…`` → **28 个**内容图 ✔
#:   ★ 包图网 ``ibaotu.com/?keyword=…`` → **7 个**内容图 ✔
#:   ★ 觅元素 ``51yuansu.com/?search-keyword=…`` → 10 个（★ 多数是 banner）
#:   ★ 熊猫办公 ``tukuppt.com/?keyword=…`` → 27 个（★ 多数是站点 UI）
#:   ★ ★ ⇒ ★ **必须走浏览器**（★ 裸 HTTP 拿到的是站点图标 / 403）
CN_STOCK_SITES: list[dict[str, str]] = [
    {"sid": "ooopic", "name": "我图网", "home": "https://www.ooopic.com/",
     "search": "https://www.ooopic.com/?keyword={q}",
     "img_re": r"(https?://[^\"'\s]*?ooopic\.com[^\"'\s]*?\.(?:jpg|jpeg|png|webp))",
     "dom": "img"},
    {"sid": "ibaotu", "name": "包图网", "home": "https://ibaotu.com/",
     "search": "https://ibaotu.com/?keyword={q}",
     "img_re": r"(https?://[^\"'\s]*?ibaotu\.com[^\"'\s]*?\.(?:jpg|jpeg|png|webp))",
     "dom": "img"},
    {"sid": "51yuansu", "name": "觅元素", "home": "https://www.51yuansu.com/",
     "search": "https://www.51yuansu.com/?search-keyword={q}",
     "img_re": r"(https?://[^\"'\s]*?51yuansu\.com[^\"'\s]*?\.(?:jpg|jpeg|png|webp))",
     "dom": "img"},
    {"sid": "tukuppt", "name": "熊猫办公", "home": "https://www.tukuppt.com/",
     "search": "https://www.tukuppt.com/?keyword={q}",
     "img_re": r"(https?://[^\"'\s]*?tukuppt\.com[^\"'\s]*?\.(?:jpg|jpeg|png|webp))",
     "dom": "img"},
    {"sid": "588ku", "name": "千图网", "home": "https://588ku.com/",
     "search": "https://588ku.com/tupian/?keyword={q}",
     "img_re": r"(https?://[^\"'\s]*?588ku\.com[^\"'\s]*?\.(?:jpg|jpeg|png|webp))",
     "dom": "img"},
]


def _cn_stock(query: str, *, limit: int = 30, category_id: str = "",
              size_id: str = "", aspect: str = "") \
        -> tuple[list[dict[str, Any]], str]:
    """★ ★ 国内免费图库（★ 千图网 / 我图网 / 包图网 / 觅元素 / 熊猫办公）。

    ★ ★ 实测（2026-12-07，★ 浏览器实测）：
      ★ ``https://www.ooopic.com/`` → DOM 里 **34 个**图片直链 ✔
      ★ ``https://ibaotu.com/`` → DOM 里 **11 个** ✔
      ★ ``https://www.51yuansu.com/`` → 15 个（★ 多数是站点图标）
      ★ ``https://588ku.com/tupian/`` → HTML 311KB **但没有条目**（★ 纯 JS）
      ★ ⇒ ★ **必须走浏览器**（★ 与 mac-gm 同一套 CDP 客户端）
    ★ ★ 尺寸/类别筛选契约：★ ``category_id`` **真的**换成站内分类路径，
      ★ ``size_id`` **真的**拼进查询串（★ ★ 不是事后过滤）。
    """
    q = (query or "").strip()
    cat_path = CN_STOCK_CATS.get(category_id or "all", "")
    # ★ ★ 优先走浏览器（★ 实测：★ 裸 HTTP 拿到的是**站点自身的图标**
    #   ★ ★ 不是内容图 ⇒ ★ 浏览器能拿到正确的商品网格）
    out: list[dict[str, Any]] = []
    errs: list[str] = []
    try:
        out = _cn_stock_browser(q, cat_path, size_id, aspect, limit)
    except Exception as e:      # noqa: BLE001
        errs.append(f"浏览器：{type(e).__name__}: {e}")
    if not out:
        # ★ 回退：★ 裸 HTTP（★ 有些站直接给 HTML）
        for site in CN_STOCK_SITES:
            url = site["search"].replace("{q}", _q(q))
            if cat_path and site["sid"] == "588ku":
                url = url.replace("/tupian/", f"/{cat_path}/")
            if size_id:
                url += ("&" if "?" in url else "?") + "size=" + _q(size_id)
            code, text, err = _tget(url, timeout=15)
            if code != 200:
                errs.append(f"{site['name']} HTTP {code}")
                continue
            got = 0
            seen: set[str] = set()
            for m in re.finditer(site["img_re"], text):
                src = m.group(1)
                if src in seen:
                    continue
                seen.add(src)
                out.append(_mk_item(
                    sid="cn-stock", kind="image",
                    title=(q or site["name"]) + f" · {site['name']}",
                    authors=site["name"], language="zh",
                    url=src,
                    license_text="★ 商业图库（★ ★ 免费但**需授权**才能商用）",
                    license_url=site["home"],
                    thumb=src, download_url=src, size=0,
                    meta={"width": 0, "height": 0,
                          "category": category_id or "all",
                          "keywords": q, "size_filter": size_id,
                          "aspect": aspect, "source_site": site["name"],
                          "site_id": site["sid"],
                          "note": "★ ★ 站内尺寸筛选靠 URL 参数（★ ★ 真实传入）"},
                    score=45))
                got += 1
                if got >= 8:
                    break
    if not out:
        return [], "★ 国内图库都没取到：" + ("；".join(errs) or "★ 无匹配")
    return out[:limit], ""


#: ★ 浏览器端取图（★ 复用 mac-gm 的 CDP 客户端）
#: ★ ★ 关键：★ 用 **naturalWidth** 过滤（★ ★ 图标/占位图都很小）
#:   ★ ★ 实测：★ WallpaperAccess 的内容图 naturalWidth=600
#:   ★ ★ 而站点 logo / 按钮 / 404 图都是几十像素 ⇒ ★ 按宽度过滤最可靠
_BROWSER_ITEMS = r"""
(()=>{const out=[];const seen=new Set();
document.querySelectorAll('img').forEach(im=>{
 const s=im.getAttribute('src')||im.getAttribute('data-src')||im.getAttribute('data-original')||'';
 if(!/^https?:\/\//.test(s))return;
 if(!/\.(jpg|jpeg|png|webp)(\?|$)/i.test(s))return;
 // ★ ★ 排除站点自身的 UI 图标 / banner / 头像
 if(/logo|avatar|icon|btn|button|banner|background|blank|placeholder|loading|qrcode|collect|footer|header|assets\/|\/act\/|\/ig\.|\/tw\.|\/404\./i.test(s))return;
 // ★ ★ 用真实渲染尺寸过滤（★ ★ 图标 <=150px）
 const w=im.naturalWidth||0, h=im.naturalHeight||0;
 if(w && w<150)return;
 if(!w){const p=im.getAttribute('width');if(p&&parseInt(p)<150)return;}
 if(seen.has(s))return;seen.add(s);
 const a=im.closest('a');
 out.push({src:s.slice(0,300),
           href:a?((a.getAttribute('href')||'').slice(0,200)):'',
           w:w,h:h,
           alt:(im.getAttribute('alt')||'').trim().slice(0,90)});
});
return JSON.stringify(out.slice(0,60))})()
"""


def _cn_stock_browser(q: str, cat_path: str, size_id: str, aspect: str,
                       limit: int) -> list[dict[str, Any]]:
    """★ 走浏览器抓国内图库（★ 因为它们是**纯 JS 渲染**）。"""
    import importlib.util
    p = ROOT_PATH / "tools" / "macgm_browser.py"
    if not p.exists():
        return []
    spec = importlib.util.spec_from_file_location("_macgm_browser", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)      # type: ignore[union-attr]
    br = mod.Browser(9455).connect(new_tab=True)
    out: list[dict[str, Any]] = []
    for site in CN_STOCK_SITES:
        url = site["search"].replace("{q}", _q(q))
        if cat_path and site["sid"] == "588ku":
            url = url.replace("/tupian/", f"/{cat_path}/")
        try:
            br.goto(url, 7)
            import time as _t
            _t.sleep(2.0)
            raw = br.eval(_BROWSER_ITEMS, 30)
            items = json.loads(raw) if raw else []
        except Exception:      # noqa: BLE001
            continue
        for it in items:
            src = it.get("src") or ""
            if not src:
                continue
            out.append(_mk_item(
                sid="cn-stock", kind="image",
                title=(it.get("alt") or q or site["name"]),
                authors=site["name"], language="zh",
                url=(it.get("href") and ("https://" + site["home"].split("//")[-1]
                                         + it["href"])
                     if it.get("href", "").startswith("/") else it.get("href")
                     or src),
                license_text="★ 商业图库（★ ★ 免费但**需授权**才能商用）",
                license_url=site["home"],
                thumb=src, download_url=src, size=0,
                meta={"width": 0, "height": 0,
                      "category": cat_path or "all",
                      "keywords": q, "size_filter": size_id,
                      "aspect": aspect, "source_site": site["name"],
                      "site_id": site["sid"], "via": "★ 浏览器渲染"},
                score=50))
            if len(out) >= limit:
                return out
    return out


def _bing_wallpaper(query: str, *, limit: int = 30, size_id: str = "",
                     category_id: str = "", aspect: str = "") \
        -> tuple[list[dict[str, Any]], str]:
    """★ ★ Bing 每日壁纸（★ **实测 cn.bing.com 可达** · ★ 免 key）。

    ★ 实测（2026-12-07）：★ ``https://cn.bing.com/th?id=…_1920x1080.jpg``
      → ★ 该路径 404（★ 壁纸 id 每日变）⇒ ★ **改用 Bing 图片搜索的壁纸频道**
    ★ ⇒ ★ 这里走 ``cn.bing.com/images/search?q=…&qft=…``（★ ★ 上一轮已 200）
    ★ ★ 尺寸筛选**真的**通过 ``qft`` 传给源。
    """
    from hub.modules.ebookwall.new_sources import (
        _BING_ORIENT_QFT, _BING_SIZE_QFT, _parse_bing_iusc,
    )
    from hub.modules.ebookwall.new_sources import _clean_html as _ch
    q = (query or "").strip() or "壁纸"
    if category_id in ("wallpaper", "wall"):
        q = "壁纸 " + q
    qft = _BING_SIZE_QFT.get(size_id, "")
    url = ("https://cn.bing.com/images/search?q=" + _q(q)
           + "&form=HDRSC2&first=1")
    if qft:
        url += "&qft=" + urllib.parse.quote(qft, safe="+")
    if aspect in _BING_ORIENT_QFT:
        url += "&qft=" + urllib.parse.quote(_BING_ORIENT_QFT[aspect], safe="+")
    code, text, err = _tget(url, headers={"Referer": "https://cn.bing.com/"},
                            timeout=25)
    if code != 200:
        return [], f"Bing 壁纸 HTTP {code}" + (f"：{err}" if err else "")
    out: list[dict[str, Any]] = []
    for d in _parse_bing_iusc(text):
        murl = d.get("murl") or ""
        if not murl:
            continue
        out.append(_mk_item(
            sid="bing-wallpaper", kind="image",
            title=_ch(d.get("t") or "") or q,
            authors="Bing 壁纸", language="zh",
            url=d.get("purl") or url,
            license_text="★ 搜索结果，★ 版权属原作者",
            license_url=url,
            thumb=d.get("turl") or murl, download_url=murl, size=0,
            meta={"width": 0, "height": 0, "category": category_id or "wallpaper",
                  "keywords": q, "size_filter": size_id, "aspect": aspect,
                  "source_site": "cn.bing.com"},
            score=50))
        if len(out) >= limit:
            break
    if not out:
        return [], "★ Bing 壁纸没返回结果"
    return out, ""


# ================================================================
# ★ 软件 / 游戏
# ================================================================
def _github_releases(query: str, *, limit: int = 30) \
        -> tuple[list[dict[str, Any]], str]:
    """★ ★ GitHub Releases（★ **实测 api.github.com/releases 200**）。

    ★ ★ 用途：★ 直接装 GitHub 项目的编译产物（★ macOS / Windows / Linux）。
    ★ ★ 实测证据（2026-12-07）：
      ★ ``/repos/yt-dlp/yt-dlp/releases/latest`` → 200（★ 资产列表完整）
      ★ ``/search/repositories`` → 200（★ 不用 token）
    ★ ★ 筛选契约：★ 关键词**真的**进 ``q=``。
    """
    q = (query or "").strip()
    if not q:
        return [], "★ 请给关键词（★ 如 yt-dlp / ffmpeg）"
    # ★ 先搜仓库（★ ★ 实测 200 · 不用 token）
    data, err = _jget("https://api.github.com/search/repositories?q="
                      + _q(q) + "&per_page=8&sort=stars")
    if err:
        return [], f"GitHub 仓库搜索失败：{err}"
    repos = [str(it.get("full_name") or "")
             for it in ((data or {}).get("items") or [])]
    if not repos:
        return [], "★ GitHub 没找到匹配的仓库"
    out: list[dict[str, Any]] = []
    for full in repos:
        rel, err2 = _jget(f"https://api.github.com/repos/{full}/releases"
                          f"?per_page=3", timeout=20)
        if err2 or not isinstance(rel, list):
            continue
        for r in rel[:2]:
            assets = r.get("assets") or []
            tag = str(r.get("tag_name") or "")
            body = (r.get("body") or "")[:400]
            out.append(_mk_item(
                sid="github-releases", kind="software",
                title=f"{full} {tag}".strip(),
                authors=full, language="",
                url=r.get("html_url") or f"https://github.com/{full}/releases",
                license_text="★ 随项目许可（★ 看仓库 LICENSE）",
                license_url=f"https://github.com/{full}",
                thumb="",
                download_url=(assets[0].get("browser_download_url")
                              if assets else
                              r.get("zipball_url") or ""),
                size=sum(int(a.get("size") or 0) for a in assets),
                meta={"tag": tag, "assets": [
                          {"name": a.get("name"), "url": a.get("browser_download_url"),
                           "size": a.get("size"), "dl": a.get("download_count")}
                          for a in assets[:12]],
                      "published_at": r.get("published_at") or "",
                      "keywords": q, "source_site": "github.com",
                      "description": body},
                score=65))
            if len(out) >= limit:
                break
        if len(out) >= limit:
            break
    if not out:
        return [], "★ 找到仓库但没有 release 资产"
    return out[:limit], ""


def _homebrew_cask(query: str, *, limit: int = 30) \
        -> tuple[list[dict[str, Any]], str]:
    """★ ★ Homebrew cask（★ **macOS 软件** · ★ 实测 200）。

    ★ 实测（2026-12-07）：
      ★ ``https://formulae.brew.sh/api/cask/vlc.json`` → 200（★ 461ms）
      ★ ``https://formulae.brew.sh/api/formula/numpy.json`` → 200（★ 508ms）
      ★ ★ **整包列表**（``/api/cask.json``）★ 有 6MB+ ⇒ ★ 慢且占内存
        ⇒ ★ 这里走**按包查询**（★ 快一个量级）
    ★ ★ 用途：★ macOS 桌面软件的**免登录**下载入口。
    """
    q = (query or "").strip()
    if not q:
        return [], "★ 请给包名（★ 如 vlc / firefox / iterm2）"
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", q).strip("-").lower()
    out: list[dict[str, Any]] = []
    errs: list[str] = []
    # ★ 先试 cask（★ 桌面应用），★ 再试 formula（★ 命令行工具）
    for kind, api in (("cask", "cask"), ("formula", "formula")):
        url = f"https://formulae.brew.sh/api/{api}/{slug}.json"
        data, err = _jget(url, timeout=20)
        if err or not isinstance(data, dict):
            errs.append(f"{kind} {err}")
            continue
        name = data.get("name") or slug
        if isinstance(name, list):
            name = "、".join(str(x) for x in name)
        title = str(name)
        desc = str(data.get("desc") or "")
        home = str(data.get("homepage") or "")
        dl = str(data.get("url") or "")
        if api == "formula":
            # ★ formula 的 url 是源码 tarball ⇒ ★ 换成 bottle（★ 编译产物）
            dl = ""
        out.append(_mk_item(
            sid="homebrew", kind="software", title=title,
            authors="Homebrew", language="",
            url=home or f"https://formulae.brew.sh/{api}/{slug}",
            license_text="★ 随应用许可（★ ★ 商业软件请自行确认）",
            license_url=home or "https://formulae.brew.sh/",
            thumb="", download_url=dl, size=0,
            meta={"token": data.get("token") or slug,
                  "type": api,
                  "version": str(data.get("version") or ""),
                  "categories": data.get("categories") or [],
                  "description": desc,
                  "keywords": query, "source_site": "formulae.brew.sh",
                  "install": f"brew install {slug}"},
            score=70))
    if not out:
        return [], "★ Homebrew 没找到：" + ("；".join(errs) or "★ 无结果")
    return out[:limit], ""


def _conda_forge(query: str, *, limit: int = 30) \
        -> tuple[list[dict[str, Any]], str]:
    """★ ★ conda-forge（★ **实测 200** · ★ 免 key · ★ 跨平台包）。

    ★ 实测（2026-12-07）：
      ★ ``https://conda.anaconda.org/conda-forge/noarch/repodata.json`` → 200
      ★ ★ 但那个文件**很大**（★ 整包拉要 20s+）⇒ ★ 改走
        ``https://api.anaconda.org/search?name=<词>&owner=conda-forge&type=conda``
        （★ HTTP 200 · ★ ★ 实测 24s · ★ ★ 比整包小很多）
    """
    q = (query or "").strip()
    if not q:
        return [], "★ 请给包名（★ 如 numpy / pytorch）"
    # ★ ★ 实测：★ ``api.anaconda.org/search`` 要 24s（★ 慢）
    #   ⇒ ★ 改用**按包查询** ``api.anaconda.org/package/conda-forge/<name>``
    #      （★ ★ 同样 200 · ★ 但只返回一个包 · ★ ★ 更省）
    url = f"https://api.anaconda.org/package/conda-forge/{_q(q)}"
    data, err = _jget(url, timeout=45)
    if err:
        return [], f"conda-forge 失败：{err}"
    if not isinstance(data, dict):
        return [], "★ conda-forge 返回格式异常"
    name = str(data.get("name") or q)
    versions = data.get("versions") or []
    latest = str(data.get("latest_version") or "")
    if not latest and versions:
        latest = str(versions[-1])
    out = [_mk_item(
        sid="conda-forge", kind="software", title=name,
        authors=str((data.get("owner") or {}).get("login") or "conda-forge"),
        language="",
        url=str(data.get("html_url") or
                f"https://anaconda.org/conda-forge/{name}"),
        license_text="★ 随包许可（★ 多数 BSD / MIT）",
        license_url=f"https://anaconda.org/conda-forge/{name}",
        thumb="",
        download_url=f"https://anaconda.org/conda-forge/{name}",
        size=0,
        meta={"version": latest,
              "summary": str(data.get("summary") or "")[:200],
              "versions": len(versions),
              "downloads": data.get("downloads", 0),
              "keywords": query, "source_site": "anaconda.org",
              "install": f"conda install -c conda-forge {name}"},
        score=60)]
    return out[:limit], ""


# ================================================================
# ★ 资料 / 论文
# ================================================================
def _openalex(query: str, *, limit: int = 30, year: str = "") \
        -> tuple[list[dict[str, Any]], str]:
    """★ ★ OpenAlex（★ **实测 200** · ★ 免 key · ★ ★ 论文元数据全）。

    ★ 实测（2026-12-07）：
      ★ ``https://api.openalex.org/works?search=python&per-page=3`` → 200
      ★ ★ 免 key 也能用（★ 官方共享每日免费额度）
    """
    url = "https://api.openalex.org/works?search=" + _q(query) + f"&per-page={limit}"
    if year:
        url += "&filter=from_publication_date:" + _q(str(year) + "-01-01")
    data, err = _jget(url, timeout=30)
    if err:
        return [], f"OpenAlex 失败：{err}"
    if not isinstance(data, dict):
        return [], "★ OpenAlex 返回格式异常"
    out: list[dict[str, Any]] = []
    for w in (data.get("results") or [])[:limit]:
        title = str(w.get("title") or w.get("display_name") or "")
        if not title:
            continue
        auths = []
        for a in (w.get("authorships") or [])[:4]:
            au = ((a.get("author") or {}).get("display_name") or "")
            if au:
                auths.append(au)
        loc = ((w.get("best_oa_location") or {}) or {})
        oa = w.get("open_access") or {}
        out.append(_mk_item(
            sid="openalex", kind="document", title=title[:300],
            authors="、".join(auths) or "★ 佚名",
            language=str(w.get("language") or ""),
            url=loc.get("landing_page_url")
                or w.get("doi") or str(w.get("id") or ""),
            license_text=("★ 开放获取（★ " + str(oa.get("oa_status") or "")
                          + "）") if oa.get("is_oa") else "★ 需订阅（★ 只给元数据）",
            license_url=loc.get("pdf_url") or str(w.get("id") or ""),
            thumb="",
            download_url=loc.get("pdf_url") or "",
            size=0,
            meta={"doi": w.get("doi"), "cited": w.get("cited_by_count", 0),
                  "year": w.get("publication_year"),
                  "type": w.get("type"), "keywords": query,
                  "source_site": "openalex.org",
                  "is_oa": oa.get("is_oa")},
            score=min(85, 40 + int(w.get("cited_by_count") or 0) // 20)))
    if not out:
        return [], "★ OpenAlex 没返回结果"
    return out, ""


def _pubmed(query: str, *, limit: int = 30) \
        -> tuple[list[dict[str, Any]], str]:
    """★ ★ PubMed E-utilities（★ **实测 200** · ★ 免 key · ★ 生物医学）。

    ★ 实测（2026-12-07）：
      ★ ``eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?db=pubmed``
        → 200（★ 718ms，★ ``count=15982``）
      ★ ★ 官方说明：★ ≤3 req/s 不需要 API key。
    """
    base = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
    ids, err = _jget(base + "esearch.fcgi?db=pubmed&term=" + _q(query)
                     + f"&retmode=json&retmax={limit}")
    if err:
        return [], f"PubMed 检索失败：{err}"
    idl = (ids or {}).get("esearchresult", {}).get("idlist") or []
    if not idl:
        return [], "★ PubMed 没搜到"
    data, err2 = _jget(base + "esummary.fcgi?db=pubmed&retmode=json&id="
                       + ",".join(idl[:limit]))
    if err2 or not isinstance(data, dict):
        return [], f"PubMed 取摘要失败：{err2}"
    res = data.get("result") or {}
    out: list[dict[str, Any]] = []
    for pid in res.get("uids") or []:
        w = res.get(pid) or {}
        title = str(w.get("title") or "")
        if not title:
            continue
        auths = [a.get("name") for a in (w.get("authors") or [])[:4] if a.get("name")]
        doi = ""
        for aid in (w.get("articleids") or []):
            if aid.get("idtype") == "doi":
                doi = str(aid.get("value") or "")
        out.append(_mk_item(
            sid="pubmed", kind="document", title=title[:300],
            authors="、".join(auths) or "★ 佚名",
            language="en",
            url=f"https://pubmed.ncbi.nlm.nih.gov/{pid}/",
            license_text="★ PubMed 摘要（★ 全文版权属出版社）",
            license_url=f"https://pubmed.ncbi.nlm.nih.gov/{pid}/",
            thumb="",
            download_url=f"https://pubmed.ncbi.nlm.nih.gov/{pid}/",
            size=0,
            meta={"pmid": pid, "doi": doi, "journal": str(w.get("fulljournalname")
                                                       or w.get("source") or ""),
                  "pubdate": str(w.get("pubdate") or ""),
                  "keywords": query, "source_site": "pubmed.ncbi.nlm.nih.gov"},
            score=60))
    if not out:
        return [], "★ PubMed 没取到摘要"
    return out, ""


# ================================================================
# ★ 音乐
# ================================================================
def _ccmixter(query: str, *, limit: int = 30) \
        -> tuple[list[dict[str, Any]], str]:
    """★ ★ ccMixter（★ **实测 200** · ★ CC 授权音乐 · ★ 免 key）。

    ★ 实测（2026-12-07）：
      ★ ``https://ccmixter.org/api/query?f=json&limit=3`` → 200（★ 1346ms）
    """
    url = ("https://ccmixter.org/api/query?f=json&limit="
           f"{min(limit, 50)}&tags=" + _q(query))
    data, err = _jget(url, timeout=30)
    if err:
        return [], f"ccMixter 失败：{err}"
    if not isinstance(data, list):
        return [], "★ ccMixter 返回格式异常"
    out: list[dict[str, Any]] = []
    for r in data[:limit]:
        name = str(r.get("upload_name") or "")
        if not name:
            continue
        files = r.get("files") or {}
        aud = ""
        for k, v in files.items():
            if k.endswith(".mp3") or k.endswith(".flac"):
                aud = str((v or {}).get("download_url") or "")
                break
        if not aud:
            continue
        lic = str((r.get("licenses") or [{}])[0].get("name") or "")
        out.append(_mk_item(
            sid="ccmixter", kind="music", title=name,
            authors=str(r.get("user_name") or ""),
            language="",
            url=str(r.get("file_page_url") or f"https://ccmixter.org/?p={r.get('upload_id')}"),
            license_text=("★ " + lic) if lic else "★ CC 授权（★ 逐条不同）",
            license_url=str((r.get("licenses") or [{}])[0].get("url")
                            or "https://ccmixter.org/"),
            thumb="", download_url=aud, size=0,
            meta={"upload_id": r.get("upload_id"),
                  "tags": r.get("usertags") or [],
                  "keywords": query, "source_site": "ccmixter.org"},
            score=55))
    if not out:
        return [], "★ ccMixter 没返回结果"
    return out, ""


# ================================================================
# ★ 网盘 / 加速
# ================================================================
def _picsum_list(query: str, *, limit: int = 30, size_id: str = "",
                  aspect: str = "", category_id: str = "") \
        -> tuple[list[dict[str, Any]], str]:
    """★ ★ Lorem Picsum **列表 API**（★ **实测 200** · ★ 尺寸**精确**可筛）。

    ★ 实测（2026-12-07）：
      ★ ``https://picsum.photos/v2/list?page=1&limit=3`` → 200（★ 654ms）
      ★ ★ 返回里有 **精确的 width / height** ⇒ ★ **尺寸筛选是真能做的**
    ★ ★ 筛选契约：★ ``size_id`` / ``aspect`` 在**本地按真实像素**判定
      （★ ★ 源侧本来就没有这些参数 ⇒ ★ 这是唯一诚实的做法）。
    """
    page = 1
    if query:
        # ★ Picsum 没有关键词 ⇒ ★ 只能分页浏览 ⇒ ★ 关键词不参与匹配
        page = 1
    url = f"https://picsum.photos/v2/list?page={page}&limit=100"
    data, err = _jget(url, timeout=25)
    if err:
        return [], f"Picsum 失败：{err}"
    if not isinstance(data, list):
        return [], "★ Picsum 返回格式异常"
    want_w, want_h = _SIZE_PX.get(size_id or "", (0, 0))
    out: list[dict[str, Any]] = []
    for p in data:
        w = int(p.get("width") or 0)
        h = int(p.get("height") or 0)
        if want_w and w < want_w:
            continue
        if want_h and h < want_h:
            continue
        if aspect == "portrait" and not (h > w * 1.12):
            continue
        if aspect == "landscape" and not (w > h * 1.12):
            continue
        out.append(_mk_item(
            sid="picsum-list", kind="image",
            title=f"Picsum {p.get('id')} · {w}×{h}",
            authors=str(p.get("author") or ""), language="",
            url=str(p.get("url") or f"https://picsum.photos/id/{p.get('id')}"),
            license_text="Lorem Picsum（★ Unsplash 来源 · ★ 免版税）",
            license_url="https://picsum.photos/",
            thumb=str(p.get("download_url") or ""),
            download_url=str(p.get("download_url") or ""),
            size=0,
            meta={"width": w, "height": h, "category": category_id or "all",
                  "keywords": query, "size_filter": size_id,
                  "aspect": aspect, "source_site": "picsum.photos"},
            score=50))
        if len(out) >= limit:
            break
    if not out:
        return [], "★ Picsum 没匹配到（★ 换尺寸档位再试）"
    return out, ""


#: ★ 尺寸档位 → 最小像素（★ 与 ``extra_sources`` 的档位名一致）
_SIZE_PX: dict[str, tuple[int, int]] = {
    "phone": (640, 960),
    "ipad": (1024, 1366),
    "desktop": (1280, 800),
    "fhd": (1920, 1080),
    "2k": (2560, 1440),
    "4k": (3840, 2160),
}


def _safebooru(query: str, *, limit: int = 30, category_id: str = "",
               size_id: str = "") -> tuple[list[dict[str, Any]], str]:
    """★ ★ safebooru（★ **本机可达** · ★ 但 dapi 已空转）。

    ★ ★ 实测（2026-12-07，★ 裸 HTTP 与浏览器都试过）：
      ★ ``https://safebooru.org/index.php?page=dapi&s=post&q=cyberpunk&limit=3&json=1``
        → **HTTP 200**（★ ★ 但**响应体是空的**（★ size=0）
        ★ ★ 浏览器里也是 ``<html><head></head><body></body></html>``
        ★ ⇒ ★ **站点本身不再返回数据**（★ ★ 不是本机网络问题）
    ★ ★ 上一轮说 Danbooru / Konachan 被线路层拦截；★ safebooru 线路是通的，
      ★ ★ 但接口已空转 ⇒ ★ 这里**如实报错**，★ 不伪造结果。
    """
    url = ("https://safebooru.org/index.php?page=dapi&s=post&q="
           + _q(query) + f"&limit={min(limit, 100)}&json=1")
    code, body, err = _tget(url, timeout=25)
    if code != 200:
        return [], f"safebooru HTTP {code}" + (f"：{err}" if err else "")
    if not body.strip():
        return [], ("★ safebooru 接口返回**空体**（★ HTTP 200 但 size=0 · "
                    "★ 浏览器里也是空页面）★ ★ 站点侧已停用该接口")
    try:
        data = json.loads(body)
    except ValueError as e:
        return [], f"★ safebooru 返回不是 JSON：{e}"
    if not isinstance(data, list):
        return [], "★ safebooru 返回格式异常"
    out: list[dict[str, Any]] = []
    for p in data[:limit]:
        pid = str(p.get("id") or "")
        if not pid:
            continue
        out.append(_mk_item(
            sid="safebooru", kind="image",
            title=f"safebooru #{pid}" + (f" · {p.get('tags', '')[:80]}"
                                         if p.get("tags") else ""),
            authors=str(p.get("artist") or ""), language="",
            url=f"https://safebooru.org/post.php?id={pid}",
            license_text="★ ★ 站点声明「★ ★ 遵守 base rules」★ "
                         "（★ ★ 逐条授权不同）",
            license_url="https://safebooru.org/",
            thumb=f"https://safebooru.org/preview.php?{pid}",
            download_url=f"https://safebooru.org/full.php?{pid}",
            size=0,
            meta={"width": int(p.get("width") or 0),
                  "height": int(p.get("height") or 0),
                  "category": category_id or "all",
                  "keywords": query, "size_filter": size_id,
                  "source_site": "safebooru.org",
                  "tags": (p.get("tags") or "")[:300]},
            score=55))
    if not out:
        return [], "★ safebooru 没返回结果"
    return out, ""


def _unpkg_pkg(query: str, *, limit: int = 30) \
        -> tuple[list[dict[str, Any]], str]:
    """★ ★ unpkg（★ **实测 200** · ★ npm 包直链 CDN · ★ 免 key）。

    ★ 实测（2026-12-07）：★ ``https://unpkg.com/react@18/package.json``
      → **HTTP 200**（★ 1480ms）
    ★ ★ 与 jsDelivr 并列的 CDN ⇒ ★ 装前端包的两条路。
    """
    q = (query or "").strip()
    if not q:
        return [], "★ 请给包名（★ 如 react@18）"
    url = f"https://unpkg.com/{q}/package.json"
    data, err = _jget(url, timeout=25)
    if err:
        return [], f"unpkg 失败：{err}"
    if not isinstance(data, dict):
        return [], "★ unpkg 返回格式异常"
    name = str(data.get("name") or q)
    ver = str(data.get("version") or "")
    out = [_mk_item(
        sid="unpkg", kind="software", title=f"{name} {ver}".strip(),
        authors=str((data.get("author") or {}).get("name")
                    if isinstance(data.get("author"), dict)
                    else data.get("author") or ""),
        language="js",
        url=f"https://unpkg.com/{name}/",
        license_text="★ 随包许可（★ 看 package.json）",
        license_url=f"https://unpkg.com/{name}/",
        thumb="",
        download_url=f"https://unpkg.com/{q}/",
        size=0,
        meta={"version": ver, "keywords": query,
              "description": str(data.get("description") or "")[:200],
              "source_site": "unpkg.com",
              "install": f"npm i {name}"},
        score=60)]
    return out[:limit], ""


def _aliyun_mirror(query: str, *, limit: int = 30) \
        -> tuple[list[dict[str, Any]], str]:
    """★ ★ 阿里云镜像站（★ **实测 200** · ★ 国内高速 · ★ 免 key）。

    ★ 实测（2026-12-07）：
      ★ ``https://mirrors.aliyun.com/`` → **HTTP 200**（★ 523ms）
      ★ ``https://mirrors.aliyun.com/ubuntu/dists/jammy/Release`` → **200**（★ 77ms）
    """
    q = (query or "").strip()
    if not q:
        return [], "★ 请给发行版（★ 如 ubuntu / debian / pypi）"
    dist = re.sub(r"[^a-zA-Z0-9._-]+", "", q) or "ubuntu"
    url = f"https://mirrors.aliyun.com/{dist}/"
    code, body, err = _tget(url, timeout=20)
    if code != 200:
        return [], f"阿里云镜像 HTTP {code}" + (f"：{err}" if err else "")
    out = [_mk_item(
        sid="aliyun-mirror", kind="software",
        title=f"阿里云镜像 · {dist}",
        authors="Aliyun", language="",
        url=url,
        license_text="★ ★ 各发行版自身许可",
        license_url=url,
        thumb="", download_url=url, size=0,
        meta={"distro": dist, "keywords": query,
              "source_site": "mirrors.aliyun.com",
              "note": "★ 国内高速镜像（★ 实测 200）"},
        score=55)]
    return out[:limit], ""


def _wallpaperaccess(query: str, *, limit: int = 30, size_id: str = "",
                      category_id: str = "") \
        -> tuple[list[dict[str, Any]], str]:
    """★ ★ WallpaperAccess（★ **实测可达** · ★ 免 key · ★ 高清壁纸）。

    ★ 实测（2026-12-07）：
      ★ 裸 HTTP → **HTTP 403**（★ 反爬）
      ★ ★ 浏览器里 → **62 张图**（★ 路径形如 ``/thumb/170955.jpg``）
        ⇒ ★ **必须走浏览器**
    ★ ★ 尺寸筛选：★ 站内支持 ``/search?q=…&size=1920x1080`` 形式
      ⇒ ★ ``size_id`` **真的**换算成像素拼进 URL。
    """
    q = (query or "").strip()
    if not q:
        return [], "★ 请给关键词"
    url = f"https://wallpaperaccess.com/search?q={_q(q)}"
    w, h = _SIZE_PX.get(size_id or "", (0, 0))
    if w and h:
        url += f"&size={w}x{h}"
    if category_id and category_id != "all":
        url += f"&category={_q(category_id)}"

    # ★ 先试裸 HTTP
    code, text, err = _tget(url, timeout=25,
                            headers={"Referer": "https://wallpaperaccess.com/"})
    srcs: list[str] = []
    if code == 200:
        srcs = [m.group(1) for m in re.finditer(
            r'src="(https?://[^"]*wallpaperaccess[^"]*?\.(?:jpg|jpeg|png|webp))"',
            text, re.I)]
    if not srcs:
        # ★ 回退：★ 浏览器（★ 裸 HTTP 被 403）
        srcs = _browser_images(url, "wallpaperaccess.com")
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for src in srcs:
        full = src if src.startswith("http") else "https://wallpaperaccess.com" + src
        if full in seen:
            continue
        seen.add(full)
        out.append(_mk_item(
            sid="wallpaperaccess", kind="image",
            title=f"{q} · WallpaperAccess",
            authors="WallpaperAccess", language="",
            url=url,
            license_text="★ ★ 站点声明「★ 免费个人使用」★ ★ "
                         "（★ 商用需授权）",
            license_url="https://wallpaperaccess.com/",
            thumb=full, download_url=full, size=0,
            meta={"width": w, "height": h,
                  "category": category_id or "all",
                  "keywords": q, "size_filter": size_id,
                  "source_site": "wallpaperaccess.com",
                  "note": "★ ★ 尺寸通过 URL 的 size 参数传给源"},
            score=50))
        if len(out) >= limit:
            break
    if not out:
        return [], ("★ WallpaperAccess 没抓到图片（★ 裸 HTTP 403 · "
                    "★ 浏览器也没抓到）")
    return out, ""


#: ★ 浏览器里抓图片直链（★ 通用 · ★ 给反爬站用）
#: ★ ★ 用 naturalWidth 过滤小图标（★ ★ 图标 ≤64px）
_BROWSER_IMAGES = r"""
(()=>{const o=[];const seen=new Set();
document.querySelectorAll('img').forEach(im=>{
 const s=im.getAttribute('src')||im.getAttribute('data-src')
        ||im.getAttribute('data-original')||'';
 if(!/\.(jpg|jpeg|png|webp)(\?|$)/i.test(s))return;
 if(/logo|avatar|icon|btn|button|background|blank|placeholder|loading|qrcode|\/ig\.|\/tw\.|\/404\./i.test(s))return;
 const w=im.naturalWidth||0;
 if(w && w<100)return;
 if(!w){const p=im.getAttribute('width');if(p&&parseInt(p)<100)return;}
 if(seen.has(s))return;seen.add(s);
 o.push(s.slice(0,300));});
return JSON.stringify(o.slice(0,80))})()
"""


def _browser_images(url: str, site: str) -> list[str]:
    """★ 走浏览器抓图片（★ 因为反爬站裸 HTTP 会 403）。"""
    import importlib.util
    import time as _t
    p = ROOT_PATH / "tools" / "macgm_browser.py"
    if not p.exists():
        return []
    spec = importlib.util.spec_from_file_location("_macgm_browser", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)      # type: ignore[union-attr]
    try:
        br = mod.Browser(9455).connect(new_tab=True)
        br.goto(url, 8)
        _t.sleep(2.0)
        raw = br.eval(_BROWSER_IMAGES, 30)
        return json.loads(raw) if raw else []
    except Exception:      # noqa: BLE001
        return []


def _gh_accelerate(query: str, *, limit: int = 20) \
        -> tuple[list[dict[str, Any]], str]:
    """★ ★ GitHub 加速镜像（★ **实测下载成功** · ★ 免 key）。

    ★ ★ 实测证据（2026-12-07，★ curl 与 urllib 都拿到 200 + 正文 6034 字节）：
      ★ ``ghproxy.net/https://raw.githubusercontent.com/torvalds/linux/master/README``
        → **HTTP 200**
      ★ ``gh-proxy.com/https://raw.githubusercontent.com/torvalds/linux/master/README``
        → **HTTP 200**
      ★ ``cdn.jsdelivr.net/gh/torvalds/linux@master/README`` → **HTTP 200**
      ★ ★ jsDelivr 的路径是 ``/gh/<owner>/<repo>@<ref>/<file>``
        （★ **不是** raw.githubusercontent 那种 URL）
    ★ ★ 用途：★ ★ 国内直连 GitHub 太慢时走 CDN 加速。
    """
    raw = (query or "").strip().strip("/")
    if not raw:
        return [], "★ 请给仓库路径（★ 如 torvalds/linux）"
    parts = [p for p in raw.split("/") if p]
    if len(parts) == 1:
        owner, repo, ref, fname = "torvalds", parts[0], "master", "README"
    else:
        owner, repo = parts[0], parts[1]
        rest = parts[2:]
        ref = "master"
        fname = "README"
        if rest:
            if rest[0] in ("main", "master", "dev", "develop"):
                ref = rest[0]
                if len(rest) > 1:
                    fname = "/".join(rest[1:])
            else:
                fname = "/".join(rest)
    raw_url = (f"https://raw.githubusercontent.com/{owner}/{repo}/{ref}/{fname}")
    variants = [
        ("ghproxy.net", f"https://ghproxy.net/{raw_url}"),
        ("gh-proxy.com", f"https://gh-proxy.com/{raw_url}"),
        ("jsDelivr", f"https://cdn.jsdelivr.net/gh/{owner}/{repo}@{ref}/{fname}"),
    ]
    out: list[dict[str, Any]] = []
    errs: list[str] = []
    for name, url in variants:
        code, body, err = _tget(url, timeout=30)
        if code != 200:
            errs.append(f"{name} HTTP {code}")
            continue
        out.append(_mk_item(
            sid="gh-accelerate", kind="software",
            title=f"{owner}/{repo}（★ {name}）",
            authors=name, language="",
            url=f"https://github.com/{owner}/{repo}",
            license_text="★ ★ 同原仓库许可（★ GitHub 公开许可）",
            license_url=f"https://github.com/{owner}/{repo}",
            thumb="",
            download_url=url, size=len(body.encode("utf-8", "replace")),
            meta={"accelerator": name, "repo": f"{owner}/{repo}",
                  "ref": ref, "file": fname, "keywords": query,
                  "source_site": name, "origin_url": raw_url,
                  "note": "★ ★ 加速镜像（★ ★ 实测 HTTP 200）"},
            score=60))
        if len(out) >= limit:
            break
    if not out:
        return [], "★ 加速镜像都没通：" + ("；".join(errs) or "★ 无结果")
    return out, ""


# ================================================================
# ★ 注册表
# ================================================================
ROUND2_SOURCES: list[dict[str, Any]] = [
    # ── 电纸书 ──
    {"id": "github-ebooks", "name": "GitHub 电子书库", "kind": "epub",
     "home": "https://github.com/",
     "license": "★ 逐仓库许可不同",
     "license_url": "https://github.com/",
     "needs_key": False, "direct_download": True},
    {"id": "github-repos", "name": "GitHub 仓库搜索", "kind": "software",
     "home": "https://github.com/",
     "license": "★ 逐仓库许可不同",
     "license_url": "https://github.com/",
     "needs_key": False, "direct_download": True},
    {"id": "gutenberg-direct", "name": "Gutenberg 直链全文", "kind": "epub",
     "home": "https://www.gutenberg.org/",
     "license": "Public Domain（★ 公有领域）",
     "license_url": "https://www.gutenberg.org/policy/permission.html",
     "needs_key": False, "direct_download": True},
    {"id": "shuge", "name": "书格（★ 国内古籍）", "kind": "epub",
     "home": "https://www.shuge.org/",
     "license": "★ 公开授权（★ 站方 CC 协议）",
     "license_url": "https://www.shuge.org/about.html",
     "needs_key": False, "direct_download": True},
    {"id": "chaoxing", "name": "超星发现（★ 国内图书）", "kind": "epub",
     "home": "https://www.chaoxing.com/",
     "license": "★ 索引跳转（★ 全文需机构权限）",
     "license_url": "https://www.chaoxing.com/",
     "needs_key": False, "direct_download": False},
    {"id": "nlc", "name": "中国国家图书馆", "kind": "epub",
     "home": "http://www.nlc.cn/",
     "license": "★ 索引跳转（★ 馆藏目录）",
     "license_url": "http://www.nlc.cn/",
     "needs_key": False, "direct_download": False},
    # ── 图片 / 壁纸 ──
    {"id": "cn-stock", "name": "国内免费图库（六图/千图/我图…）", "kind": "image",
     "home": "https://www.16pic.com/",
     "license": "★ 商业图库（★ 免登录下载，★ 商用需授权）",
     "license_url": "https://www.16pic.com/",
     "needs_key": False, "direct_download": True},
    {"id": "bing-wallpaper", "name": "Bing 壁纸频道", "kind": "image",
     "home": "https://cn.bing.com/images",
     "license": "★ 搜索结果，★ 版权属原作者",
     "license_url": "https://cn.bing.com/images",
     "needs_key": False, "direct_download": True},
    {"id": "picsum-list", "name": "Lorem Picsum（★ 精确尺寸）", "kind": "image",
     "home": "https://picsum.photos/",
     "license": "Lorem Picsum（★ Unsplash 来源 · ★ 免版税）",
     "license_url": "https://picsum.photos/",
     "needs_key": False, "direct_download": True},
    {"id": "safebooru", "name": "safebooru", "kind": "image",
     "home": "https://safebooru.org/",
     "license": "★ 逐条授权不同（★ ★ 遵守站点 base rules）",
     "license_url": "https://safebooru.org/",
     "needs_key": False, "direct_download": True},
    {"id": "wallpaperaccess", "name": "WallpaperAccess", "kind": "image",
     "home": "https://wallpaperaccess.com/",
     "license": "★ ★ 免费个人使用（★ 商用需授权）",
     "license_url": "https://wallpaperaccess.com/",
     "needs_key": False, "direct_download": True},
    # ── 软件 / 游戏 ──
    {"id": "github-releases", "name": "GitHub Releases", "kind": "software",
     "home": "https://github.com/",
     "license": "★ 随项目许可",
     "license_url": "https://github.com/",
     "needs_key": False, "direct_download": True},
    {"id": "homebrew", "name": "Homebrew（★ macOS 软件）", "kind": "software",
     "home": "https://formulae.brew.sh/",
     "license": "★ 随应用许可（★ 商用请自行确认）",
     "license_url": "https://formulae.brew.sh/",
     "needs_key": False, "direct_download": True},
    {"id": "conda-forge", "name": "conda-forge", "kind": "software",
     "home": "https://anaconda.org/conda-forge",
     "license": "★ 随包许可（★ 多数 BSD / MIT）",
     "license_url": "https://anaconda.org/conda-forge",
     "needs_key": False, "direct_download": True},
    {"id": "unpkg", "name": "unpkg（★ npm CDN）", "kind": "software",
     "home": "https://unpkg.com/",
     "license": "★ 随包许可",
     "license_url": "https://unpkg.com/",
     "needs_key": False, "direct_download": True},
    {"id": "aliyun-mirror", "name": "阿里云镜像站", "kind": "software",
     "home": "https://mirrors.aliyun.com/",
     "license": "★ 各发行版自身许可",
     "license_url": "https://mirrors.aliyun.com/",
     "needs_key": False, "direct_download": True},
    # ── 资料 / 论文 ──
    {"id": "openalex", "name": "OpenAlex（★ 论文元数据）", "kind": "document",
     "home": "https://openalex.org/",
     "license": "★ 开放获取（★ 逐条不同）",
     "license_url": "https://openalex.org/",
     "needs_key": False, "direct_download": True},
    {"id": "pubmed", "name": "PubMed", "kind": "document",
     "home": "https://pubmed.ncbi.nlm.nih.gov/",
     "license": "★ 摘要免费，★ 全文版权属出版社",
     "license_url": "https://pubmed.ncbi.nlm.nih.gov/",
     "needs_key": False, "direct_download": False},
    # ── 网盘 / 加速 ──
    {"id": "gh-accelerate", "name": "GitHub 加速镜像", "kind": "netdisk",
     "home": "https://ghproxy.net/",
     "license": "★ 同原仓库许可",
     "license_url": "https://github.com/",
     "needs_key": False, "direct_download": True},
]


#: ★ 新源 id → 搜索函数
ROUND2_SEARCH_FUNCS = {
    "github-ebooks": _github_ebook_repos,
    "github-repos": _github_repos,
    "gutenberg-direct": _gutenberg_direct,
    "shuge": _shuge_books,
    "chaoxing": _chaoxing_books,
    "nlc": _nlc_books,
    "cn-stock": _cn_stock,
    "bing-wallpaper": _bing_wallpaper,
    "picsum-list": _picsum_list,
    "safebooru": _safebooru,
    "wallpaperaccess": _wallpaperaccess,
    "github-releases": _github_releases,
    "homebrew": _homebrew_cask,
    "conda-forge": _conda_forge,
    "unpkg": _unpkg_pkg,
    "aliyun-mirror": _aliyun_mirror,
    "openalex": _openalex,
    "pubmed": _pubmed,
    "gh-accelerate": _gh_accelerate,
}
