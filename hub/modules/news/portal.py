"""新闻讯息 · **信息门户**（服务端渲染 + API）。

★ 定位（2026-12-10 大改版）：
  原来的产出是「一张 A3 报纸」（`render.py` / `compose.py` 那套）——
  打开就是一张报纸，看完就没了。
  现在的目标是「**信息门户网站**」：
    - 顶部**滚动词条**（跑马灯快讯）
    - 左侧**新闻流**（按类目组织，可点进文章页）
    - 右侧**新闻剖析**栏（鼠标选中某条 ⇒ AI 实时用大白话解释）
    - **导航**（类目切换 / 搜索 / 来源筛选）
    - **关注**（订阅类目或来源，持续跟进；状态落 `news_subscriptions`）

★ 报纸版式**一点没动**（`render.py` / `compose.py` / `templates/a3-landscape.css`
  全部保留）—— 门户是**新入口**，报纸降级为「导出/分享」功能：
  门户右上角的「导出本期报纸」按钮直接跳 `/report/<date>`。

★ 路由（都挂在同一个 8912 服务上）：
    GET  /portal                     门户首页（信息门户）
    GET  /portal/                     同上
    GET  /portal/article/<id>        文章详情页
    GET  /api/portal/feed            新闻流 JSON
    GET  /api/portal/ticker          滚动词条 JSON
    GET  /api/portal/categories      类目 + 计数 + 订阅态
    GET  /api/portal/subscriptions   关注列表
    POST /api/portal/subscribe       关注 / 取消关注
    GET  /api/portal/analyze/<id>    ★ AI 大白话剖析（带缓存）
    GET  /api/portal/stats           门户统计
"""
from __future__ import annotations

import html as H
import json
import re
import threading
import time
from pathlib import Path
from typing import Any

from hub import db
from hub.modules.news import portal_ai, portal_store
from hub.modules.news.sources_map import describe as describe_sources

# ---------------------------------------------------------------- 页面骨架

# ★ 门户头部要引的 v5 视觉层（令牌 / 主题 / 核心 / 交互动效 / 粒子）
_V5_HEAD = (
    '<link rel="stylesheet" href="/v5-tokens.css?v=77">\n'
    '<link rel="stylesheet" href="/v5-themes.css?v=77">\n'
    '<link rel="stylesheet" href="/v5-core.css?v=77">\n'
    '<link rel="stylesheet" href="/v5-flat.css?v=77">\n'
    '<link rel="stylesheet" href="/v5-motion.css?v=77">\n'
    '<link rel="stylesheet" href="/portal.css?v=3">\n'
)

_V5_SCRIPTS = (
    '<script src="/v5-icons.js?v=77"></script>\n'
    '<script src="/v5-particles.js?v=1"></script>\n'
    '<script src="/v5-theme.js?v=11"></script>\n'
    '<script src="/v5-motion.js?v=1"></script>\n'
    '<script src="/v5-motion-boot.js?v=1"></script>\n'
)

# ★ 门户专用的氛围层：底色用 news 模块的品牌色
_PORTAL_BACKDROP = (
    '<div class="v5-backdrop"></div>\n'
    '<div class="v5-grid"></div>\n'
    '<div class="v5-vignette"></div>\n'
    "<script>\n"
    "(function(){\n"
    "  var bd=document.querySelector('.v5-backdrop');\n"
    "  if(!bd) return;\n"
    "  bd.style.setProperty('--v5-bg','url(\"/assets/bg-news.jpg\")');\n"
    "  bd.style.backgroundImage='url(\"/assets/bg-news.jpg\")';\n"
    "  bd.style.setProperty('--v5-scrim','0.62');\n"
    "  bd.style.setProperty('--v5-bright','0.86');\n"
    "  bd.style.setProperty('--v5-sat','0.68');\n"
    "  document.body.classList.add('v5-on');\n"
    "})();\n"
    "</script>\n"
)


def _page(title: str, body: str, *, extra_head: str = "",
          extra_script: str = "") -> str:
    """包一层门户页面外壳。"""
    return f"""<!DOCTYPE html><html lang="zh-CN" data-module="news" data-theme="dark">
<head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{H.escape(title)}</title>
{_V5_HEAD}
{extra_head}
</head>
<body class="portal-root">
{_PORTAL_BACKDROP}
{body}
{_V5_SCRIPTS}
{extra_script}
</body></html>"""


# ---------------------------------------------------------------- 首页

def render_portal(*, category: str = "all", query: str = "",
                  source: str = "") -> str:
    """渲染门户首页 HTML。

    ★ 首屏用**服务端直出**（不靠 JS 拉一次才出内容）——
      用户打开就有东西看，JS 只负责后续的增量更新与交互。
    """
    counts = portal_store.feed_counts()
    cats = portal_store.ALL_CATEGORIES
    subs = portal_store.list_subscriptions(enabled_only=True)
    sub_keys = {(s["kind"], s["target"]) for s in subs}

    if category == "followed":
        items = portal_store.followed_feed(limit=60)
    else:
        items = portal_store.portal_feed(category=category, limit=60,
                                         source=source, query=query)

    ticker = portal_store.ticker_items(16)

    # ---- 导航 tab ----
    tabs: list[str] = []
    all_count = sum(counts.get(c["key"], 0) for c in cats)
    tabs.append(_tab_html("all", "全部", "◈", all_count, "all", category,
                           sub_keys))
    for c in cats:
        tabs.append(_tab_html(c["key"], c["label"], c["icon"],
                               counts.get(c["key"], 0), c["key"], category,
                               sub_keys))
    # ★ 「我的关注」tab
    tabs.append(_tab_html("followed", "我的关注", "★", len(subs), "followed",
                           category, sub_keys))

    # ---- 滚动词条（★ 内容两份并排，CSS 位移 -50% 无缝循环）----
    tk_html = ""
    if ticker:
        one = "".join(
            '<a class="tk" href="/portal/article/{i}">'
            '<span class="dot"></span>'
            '<span>{t}</span>'
            '<span class="src">{s}</span></a>'.format(
                i=H.escape(str(t.get("id"))),
                t=H.escape((t.get("title") or "")[:56]),
                s=H.escape((t.get("header_date") or "")))
            for t in ticker)
        tk_html = (
            '<div class="p-ticker" id="p-ticker">'
            '<div class="lbl">快讯</div>'
            f'<div class="track"><div class="track-inner">{one}</div>'
            f'<div class="track-inner" aria-hidden="true">{one}</div></div>'
            '</div>')

    # ---- 来源筛选下拉（★ 复用 news_sources 的真实站点名）----
    src_options = ""
    for s in portal_store.source_list():
        sel = " selected" if s["name"] == source else ""
        cnt = f'（{s["count"]}）' if s["count"] else ""
        src_options += (f'<option value="{H.escape(s["name"])}"{sel}>'
                        f'{H.escape(s["name"])}{cnt}</option>')

    # ---- 新闻流条目 ----
    item_html = ""
    for it in items:
        item_html += _item_html(it)

    if not item_html:
        item_html = ('<div class="p-empty">这个类目下还没有内容。'
                     '换个类目试试，或者去「报纸」翻历史期次。</div>')

    # ---- 右侧剖析面板 ----
    # ---- 右侧剖析面板 ----
    # ★ 「滚动新闻」：一条**竖向自动滚动**的新闻条列。
    #   和顶部的横向跑马灯（滚动词条）是两种东西：
    #     · 滚动词条 = 横向 marquee，快讯级，一行滚过
    #     · 滚动新闻 = 竖向自动上滚的标题列，标题级，可点进文章
    #   ★ 两边都用 CSS animation + hover 暂停（不做 JS 定时器重建 DOM）。
    scroll_items = ""
    hot_items = portal_store.portal_feed(category="", limit=40)
    # ★ 排除版面辅助块（数字卡/行情条），它们不是「新闻标题」
    hot_items = [h for h in hot_items
                 if h.get("section") not in ("figures", "market", "method")]
    for h in hot_items[:22]:
        scroll_items += (
            f'<a class="p-scroll-row" href="/portal/article/{h["id"]}">'
            f'<span class="d">{H.escape(h.get("header_date") or "")[-5:]}</span>'
            f'<span class="t">{H.escape(h.get("title") or "")}</span>'
            f'<span class="s">{H.escape(h.get("source_site") or "")}</span>'
            f'</a>')
    if not scroll_items:
        scroll_items = '<div class="p-scroll-row empty">暂无</div>'

    side = f"""
<aside class="p-side">
  <div class="p-panel">
    <div class="p-panel-head">
      <h3>新闻剖析</h3>
      <span class="tag">鼠标移到新闻上 → 实时 AI 解读</span>
    </div>
    <div class="p-an-wait" id="p-an-wait">把鼠标移到左边任意一条新闻上，
      这里会用大白话告诉你
      <br>它意味着什么、对生活和工作有什么影响
      <span class="dots"></span></div>
    <div class="p-an-err" id="p-an-err" style="display:none"></div>
    <div class="p-an-body" id="p-an-body" style="display:none">
      <h4 class="p-an-title" id="p-an-title"></h4>
      <div class="p-an-src" id="p-an-src"></div>
    </div>
    <div class="p-an-hist" id="p-an-hist"></div>
  </div>

  <!-- ★ 滚动新闻：竖向自动上滚的标题列（hover 暂停） -->
  <div class="p-panel p-scroll-panel">
    <div class="p-panel-head">
      <h3>滚动新闻</h3>
      <span class="tag">自动滚动 · 悬停暂停</span>
    </div>
    <div class="p-scroll" id="p-scroll">
      <!-- ★ 内容两份并排（一份 aria-hidden），整体上移 -50% ⇒ 无缝循环 -->
      <div class="p-scroll-track">
        {scroll_items}
        <div aria-hidden="true">{scroll_items}</div>
      </div>
    </div>
  </div>
</aside>"""

    body = f"""
<header class="p-top">
  <div class="p-top-row">
    <a class="p-brand" href="/portal">
      <span class="mark">资讯门户</span>
      <span class="en">NEWS PORTAL</span>
      <span class="badge">实时</span>
    </a>
    <div class="p-search">
      <span class="ico">⌕</span>
      <input id="p-search-input" type="search" autocomplete="off"
             placeholder="搜索标题 / 正文 / 来源…"
             value="{H.escape(query)}">
      <button class="clear" id="p-search-clear" title="清空">✕</button>
    </div>
    <div class="p-actions">
      <label class="p-srcsel">
        <span class="lb">来源</span>
        <select id="p-source-select" title="按新闻来源筛选">
          <option value="">全部来源</option>
          {src_options}
        </select>
      </label>
      <button class="p-star" id="p-src-star" data-kind="source"
              data-target="{H.escape(source or "")}"
              title="关注这个来源，持续跟进">☆</button>
      <a class="p-btn" href="/history">📚 历史期次</a>
      <a class="p-btn primary" href="{_latest_report_url()}">🖨 导出本期报纸</a>
    </div>
  </div>
  <nav class="p-nav">{''.join(tabs)}</nav>
  {tk_html}
</header>

<main class="p-main">
  <section class="p-col-main">
    <div class="p-sec-head">
      <h2 id="p-feed-title">{_feed_title(category)}</h2>
      <span class="meta" id="p-feed-count">{len(items)} 条</span>
      <span class="live"><span class="pulse"></span> 每 45 秒增量刷新</span>
    </div>
    <div class="p-feed" id="p-feed">{item_html}</div>
  </section>
  {side}
</main>

<footer class="p-foot">
  <span>新闻讯息 · 信息门户</span>
  <a href="/">报纸版式</a>
  <a href="/history">历史期次</a>
  <a href="/api/portal/stats">门户统计</a>
  <a href="/api/registry">来源登记表</a>
</footer>"""

    cfg = json.dumps({
        "api": "/api/portal",
        "category": category,
    }, ensure_ascii=False)

    extra_script = (
        f'<script>window.NEWS_PORTAL = {cfg};</script>\n'
        '<script src="/portal.js?v=3"></script>')

    return _page("资讯门户 · 新闻讯息", body, extra_script=extra_script)


def _tab_html(key: str, label: str, icon: str, count: int, target: str,
              current: str, sub_keys: set[tuple[str, str]]) -> str:
    """一个导航 tab。

    ★ 每个**类目** tab 后面跟一颗「关注星」——
      点它就能订阅这个类目（订阅状态落 news_subscriptions 表）。
      ★ 「全部」和「我的关注」是视图，不是类目 ⇒ 不给星。
    """
    on = " on" if target == current else ""
    star = ""
    if target not in ("all", "followed"):
        subscribed = ("section", target) in sub_keys
        star = (f'<button class="p-star{" on" if subscribed else ""}" '
                f'data-kind="section" data-target="{H.escape(target)}" '
                f'title="{"已关注这个类目（点击取消）" if subscribed else "关注这个类目，持续跟进"}">'
                f'{"★" if subscribed else "☆"}</button>')
    return (f'<span class="p-tab-wrap">'
            f'<button class="p-tab{on}" data-cat="{H.escape(target)}" '
            f'data-title="{H.escape(label)}">'
            f'<span class="ic">{icon}</span>'
            f'<span>{H.escape(label)}</span>'
            f'<span class="cnt">{count}</span></button>'
            f'{star}</span>')


def _item_html(it: dict[str, Any]) -> str:
    """一条新闻的 HTML（服务端直出用；前端更新走 JS 的 itemNode）。"""
    sub = ""
    if it.get("subtitle"):
        sub = f'<p class="p-item-sub">{H.escape(it["subtitle"])}</p>'
    src_tag = ""
    if it.get("source_text"):
        first = str(it["source_text"]).split("｜")[0].strip()
        src_tag = f'<span class="tag">{H.escape(first[:26])}</span>'
    return f"""
<article class="p-item" data-id="{H.escape(str(it["id"]))}">
  <div class="p-item-side">
    <span class="p-item-date">{H.escape(it.get("header_date") or "")}</span>
    <span class="p-item-cat">{H.escape(it.get("category_label") or "")}</span>
  </div>
  <div class="p-item-main">
    <h3 class="p-item-title">{H.escape(it.get("title") or "")}</h3>
    {sub}
    <div class="p-item-foot">
      <span class="src">{H.escape(it.get("source_site") or "来源未知")}</span>
      {src_tag}
      <a class="read" href="/portal/article/{H.escape(str(it["id"]))}">阅读全文 →</a>
    </div>
  </div>
</article>"""


def _feed_title(category: str) -> str:
    if category == "all":
        return "全部新闻"
    if category == "followed":
        return "我的关注"
    return portal_store.category_label(category)


def _latest_report_url() -> str:
    row = db.query_one(
        "SELECT header_date FROM news_issues WHERE status='published' "
        "ORDER BY header_date DESC, id DESC LIMIT 1")
    if row and row["header_date"]:
        return f"/report/{row['header_date']}"
    return "/history"


# ---------------------------------------------------------------- 文章详情页

def render_article(item_id: int) -> str | None:
    """文章详情页 HTML。"""
    row = db.query_one(
        "SELECT i.*, s.header_date, s.issue_no, s.title AS issue_title "
        "FROM news_items i JOIN news_issues s ON s.id=i.issue_id "
        "WHERE i.id=?", (item_id,))
    if not row:
        return None
    it = dict(row)
    try:
        links = json.loads(it.get("source_links") or "[]")
    except (TypeError, json.JSONDecodeError):
        links = []

    # ---- 相关条目（同 section，最多 6 条）----
    rel_rows = db.query(
        "SELECT i.id, i.title FROM news_items i "
        "WHERE i.section=? AND i.id<>? ORDER BY i.id DESC LIMIT 6",
        (it.get("section"), item_id))
    rel = "".join(
        f'<a class="r" href="/portal/article/{r["id"]}">'
        f'{H.escape(r["title"])}</a>' for r in rel_rows)

    links_html = ""
    if links:
        items = "".join(
            f'<div><a href="{H.escape(str(l.get("url") or ""))}" '
            f'target="_blank" rel="noopener">'
            f'{H.escape(str(l.get("label") or l.get("url") or ""))}</a></div>'
            for l in links if l.get("url"))
        if items:
            links_html = f'<div class="links"><strong>原文链接</strong>{items}</div>'
    elif it.get("url"):
        links_html = (f'<div class="links"><strong>原文链接</strong>'
                      f'<a href="{H.escape(it["url"])}" target="_blank" '
                      f'rel="noopener">{H.escape(it["url"])}</a></div>')

    body_text = H.escape(it.get("body") or "")
    paras = "".join(f"<p>{p}</p>" for p in re.split(r"\n\s*\n", body_text)
                    if p.strip()) or f"<p>{body_text}</p>"

    obs = ""
    if it.get("observation"):
        obs = (f'<div class="obs"><div class="h">观察</div>'
               f'{H.escape(it["observation"])}</div>')

    cat = portal_store.category_of_section(it.get("section") or "")
    body = f"""
<header class="p-top"><div class="p-top-row">
  <a class="p-brand" href="/portal">
    <span class="mark">资讯门户</span><span class="en">NEWS PORTAL</span>
  </a>
  <div class="p-actions">
    <a class="p-btn" href="/portal">← 回到新闻流</a>
    <a class="p-btn" href="/report/{H.escape(it.get("header_date") or "")}">
      🖨 看当期报纸</a>
  </div>
</div></header>

<main class="p-article">
  <a class="back" href="/portal?cat={H.escape(cat)}">← 返回{portal_store.category_label(cat)}</a>
  <h1>{H.escape(it.get("title") or "")}</h1>
  {f'<div class="sub">{H.escape(it["subtitle"])}</div>' if it.get("subtitle") else ''}
  <div class="meta">
    <span>{H.escape(it.get("header_date") or "")}</span>
    <span>·</span>
    <span>{H.escape(portal_store.category_label(cat))}</span>
    {f'<span>·</span><span>{H.escape(it.get("source_text") or "")}</span>' if it.get("source_text") else ''}
  </div>
  <div class="body">{paras}</div>
  {obs}
  {links_html}
  {f'<div class="rel"><h4>相关阅读</h4>{rel}</div>' if rel else ''}
</main>"""

    extra_script = (
        '<script>window.NEWS_PORTAL = '
        '{"api":"/api/portal","category":"'
        + H.escape(cat) + '"};</script>\n'
        '<script src="/portal.js?v=3"></script>')
    return _page((it.get("title") or "文章") + " · 资讯门户", body,
                 extra_script=extra_script)


# ---------------------------------------------------------------- API

# ★ 分析请求的**进程内锁**：
#   同一时刻只跑一个 AI 分析请求（本地/云端都别并发打爆）。
#   ★ 命中缓存的直接返回，不占锁。
_ANALYSIS_LOCK = threading.Semaphore(2)
# ★ 正在跑的分析：item_id → 结果（避免同一批条目并发算两次）
_ANALYSIS_INFLIGHT: dict[int, threading.Event] = {}


def api_feed(q: dict[str, list[str]]) -> dict[str, Any]:
    """新闻流 JSON。"""
    def one(k: str, d: str = "") -> str:
        return (q.get(k) or [d])[0]

    category = one("category", "all")
    source = one("source", "")
    query = one("q", "")
    try:
        limit = max(1, min(120, int(one("limit", "60"))))
    except ValueError:
        limit = 60
    try:
        offset = max(0, int(one("offset", "0")))
    except ValueError:
        offset = 0

    if category == "followed":
        items = portal_store.followed_feed(limit=limit)
        total = len(items)
    else:
        items = portal_store.portal_feed(category=category, limit=limit,
                                         offset=offset, source=source,
                                         query=query)
        total = portal_store.portal_feed(category=category, limit=1,
                                         source=source, query=query)
        total = _count_feed(category, source, query)
    return {"ok": True, "items": items, "total": total,
            "category": category, "limit": limit, "offset": offset}


def _count_feed(category: str, source: str, query: str) -> int:
    """feed 总数（比拉全量便宜）。"""
    sql = ("SELECT COUNT(*) AS n FROM news_items i "
           "JOIN news_issues s ON s.id=i.issue_id ")
    wheres: list[str] = []
    params: list[Any] = []
    if category and category != "all":
        secs = [k for k, v in portal_store._SECTION_TO_CATEGORY.items()
                if v == category]
        if category == "world":
            secs = ["world", "intl"]
        if secs:
            wheres.append("i.section IN (%s)" % ",".join("?" * len(secs)))
            params.extend(secs)
    if source:
        wheres.append("(i.source_text LIKE ? OR i.url LIKE ?)")
        params.extend([f"%{source}%", f"%{source}%"])
    if query:
        wheres.append("(i.title LIKE ? OR i.body LIKE ? OR i.subtitle LIKE ?)")
        params.extend([f"%{query}%"] * 3)
    if wheres:
        sql += "WHERE " + " AND ".join(wheres)
    row = db.query_one(sql, params)
    return int(row["n"]) if row else 0


def api_ticker() -> dict[str, Any]:
    """滚动词条 JSON。

    ★ 优先用 `news_hotlist`（现成的热榜快照 = 天然的快讯源），
      不够再补最近的要闻条目。
    """
    items: list[dict[str, Any]] = []
    dates = portal_store.db.query(
        "SELECT DISTINCT captured_date FROM news_hotlist "
        "ORDER BY captured_date DESC LIMIT 1")
    if dates:
        date = dates[0]["captured_date"]
        rows = db.query(
            "SELECT platform, position, title, url, heat FROM news_hotlist "
            "WHERE captured_date=? ORDER BY platform, position LIMIT 24",
            (date,))
        for r in rows:
            items.append({
                "id": f"{date}-{r['platform']}-{r['position']}",
                "title": r["title"],
                "url": r["url"],
                "heat": r["heat"],
                "platform": r["platform"],
                "source_site": "微博热搜" if r["platform"] == "weibo" else "知乎热榜",
                "header_date": date,
            })
    if len(items) < 8:
        for t in portal_store.ticker_items(20):
            items.append({
                "id": t["id"], "title": t["title"], "url": t.get("url"),
                "source_site": "要闻", "header_date": t.get("header_date"),
            })
    return {"ok": True, "items": items[:24]}


def api_categories() -> dict[str, Any]:
    counts = portal_store.feed_counts()
    subs = portal_store.list_subscriptions(enabled_only=True)
    sub_keys = {(s["kind"], s["target"]) for s in subs}
    cats = []
    for c in portal_store.ALL_CATEGORIES:
        cats.append({"key": c["key"], "label": c["label"], "icon": c["icon"],
                     "count": counts.get(c["key"], 0),
                     "subscribed": ("section", c["key"]) in sub_keys})
    return {"ok": True, "categories": cats,
            "sources": portal_store.source_list(),
            "subscriptions": [{"kind": s["kind"], "target": s["target"],
                               "label": s.get("display_name") or s["target"]}
                              for s in subs]}


def api_subscriptions() -> dict[str, Any]:
    subs = portal_store.list_subscriptions()
    return {"ok": True, "subscriptions": subs}


def api_subscribe(payload: dict[str, Any]) -> dict[str, Any]:
    """关注 / 取消关注。

    ★ payload：{"kind":"section"|"source"|"keyword", "target":"科技",
                 "enabled":true|false, "display_name":"", "push_home":false}
    """
    kind = str(payload.get("kind") or "section")
    target = str(payload.get("target") or "").strip()
    if not target:
        return {"ok": False, "error": "target 不能为空"}
    enabled = payload.get("enabled")
    if enabled is None:
        enabled = True
    try:
        if enabled:
            sub = portal_store.subscribe(
                kind, target,
                display_name=str(payload.get("display_name") or ""),
                push_home=bool(payload.get("push_home")))
        else:
            portal_store.set_subscription_enabled(kind, target, False)
            sub = portal_store.get_subscription(kind, target) or {}
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "enabled": bool(enabled), "subscription": sub}


def api_analyze(item_id: int, *, force: bool = False) -> dict[str, Any]:
    """★ AI 大白话剖析（带缓存）。

    ★ 命中 `news_analyses` 表 ⇒ 直接返回（毫秒级）。
    ★ 未命中 ⇒ 调 AI，落库，下次直接命中。
    """
    row = db.query_one(
        "SELECT i.*, s.header_date FROM news_items i "
        "JOIN news_issues s ON s.id=i.issue_id WHERE i.id=?", (item_id,))
    if not row:
        return {"ok": False, "error": "条目不存在"}
    item = dict(row)

    if not force:
        cached = portal_store.get_analysis(item_id)
        if cached:
            return {
                "ok": True, "cached": True,
                "id": item_id,
                "title": cached.get("title") or item.get("title"),
                "source_site": portal_store._site_of_item(item),
                "header_date": item.get("header_date"),
                "meaning": cached.get("meaning") or "",
                "life": cached.get("life") or "",
                "work": cached.get("work") or "",
                "text": cached.get("text") or "",
                "elapsed_ms": cached.get("elapsed_ms") or 0,
                "provider": cached.get("provider") or "",
                "model": cached.get("model") or "",
            }

    # ★ 同一个 item 别并发算两次
    ev = _ANALYSIS_INFLIGHT.get(item_id)
    if ev is not None:
        ev.wait(timeout=40)
        again = portal_store.get_analysis(item_id)
        if again:
            return {"ok": True, "cached": True, "id": item_id,
                    "title": again.get("title") or item.get("title"),
                    "source_site": portal_store._site_of_item(item),
                    "header_date": item.get("header_date"),
                    "meaning": again.get("meaning") or "",
                    "life": again.get("life") or "",
                    "work": again.get("work") or "",
                    "text": again.get("text") or "",
                    "elapsed_ms": again.get("elapsed_ms") or 0}

    my_ev = threading.Event()
    _ANALYSIS_INFLIGHT[item_id] = my_ev
    try:
        with _ANALYSIS_LOCK:
            res = portal_ai.analyze_sync(item, timeout=25.0)
        if not res.get("ok"):
            return {"ok": False, "error": res.get("error") or "分析失败",
                    "elapsed_ms": res.get("elapsed_ms")}
        portal_store.save_analysis(
            item_id,
            title=item.get("title") or "",
            meaning=res.get("meaning") or "",
            life=res.get("life") or "",
            work=res.get("work") or "",
            text=res.get("text") or "",
            provider=res.get("provider") or "",
            model=res.get("model") or "",
            elapsed_ms=int(res.get("elapsed_ms") or 0))
        return {
            "ok": True, "cached": False, "id": item_id,
            "title": item.get("title") or "",
            "source_site": portal_store._site_of_item(item),
            "header_date": item.get("header_date"),
            "meaning": res.get("meaning") or "",
            "life": res.get("life") or "",
            "work": res.get("work") or "",
            "text": res.get("text") or "",
            "elapsed_ms": res.get("elapsed_ms") or 0,
            "provider": res.get("provider") or "",
            "model": res.get("model") or "",
        }
    finally:
        _ANALYSIS_INFLIGHT.pop(item_id, None)
        my_ev.set()


def api_stats() -> dict[str, Any]:
    return {"ok": True, "stats": portal_store.portal_stats(),
            "categories": portal_store.feed_counts()}
