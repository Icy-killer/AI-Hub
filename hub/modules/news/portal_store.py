"""新闻讯息 · **信息门户**数据存取层（关注 + AI 剖析缓存）。

★ 为什么单独一个文件而不是塞进 `store.py`：
  `store.py` 是「报纸期数」那套（news_issues / news_items / news_sources /
  news_hotlist / news_runs）的存取，**结构稳定、字段固定**；
  门户是 2026-12-10 新加的**信息门户**形态，字段还会长
  （关注维度、AI 剖析的段落切分…）。
  分开放，两套模型互不污染 —— 以后门户要重构也动不到报纸链路。

★ 数据仍然在工作台统一库 `data/hub.db`（表前缀 `news_`），不建第二个库。

表：
    news_subscriptions —— 关注（订阅）
        kind='section' 按类目 / 'source' 按来源 / 'keyword' 按关键词
    news_analyses      —— AI 大白话剖析缓存（item_id 唯一 ⇒ 不重复分析）
"""
from __future__ import annotations

import json
from typing import Any

from hub import db

# ★ 门户的「类目」定义 —— 直接复用 `sources_map.py` 里的 section 归属，
#   不重造一套分类体系。
#   key 是门户内部用的稳定 id，label 是给用户看的名字。
#   ★ order 决定门户导航里的排列顺序（和报纸版面顺序一致）。
CATEGORIES: list[dict[str, Any]] = [
    {"key": "headline", "label": "头条", "icon": "★", "order": 0},
    {"key": "china",    "label": "国内", "icon": "◈", "order": 1},
    {"key": "world",    "label": "国际", "icon": "◇", "order": 2},
    {"key": "tech",     "label": "科技", "icon": "✦", "order": 3},
    {"key": "finance",  "label": "财经", "icon": "▲", "order": 4},
    {"key": "life",     "label": "生活", "icon": "●", "order": 5},
]

# section → 门户类目 key 的映射。
#   报纸里有一批「非新闻正文」的 section（figures/market/method/brief…），
#   它们是版面辅助块（数字卡 / 行情条 / 方法论），门户里归到「数据速览」这个
#   附加类目，不跟真正的新闻混在一起。
_SECTION_TO_CATEGORY = {
    "headline": "headline",
    "china": "china",
    "world": "china",       # ★ 旧 section 名是 intl
    "intl": "world",
    "tech": "tech",
    "ai": "tech",
    "finance": "finance",
    "life": "life",
    "industry": "finance",
    "local": "china",
    "affairs": "china",
    "secondary": "life",
    # 版面辅助块
    "figures": "figures",
    "market": "figures",
    "method": "figures",
    "brief": "figures",
    "wire": "china",
    "focus": "china",
}

# 辅助类目（数据速览）—— 不在导航主位，单独一块
EXTRA_CATEGORIES: list[dict[str, Any]] = [
    {"key": "figures", "label": "数据速览", "icon": "▤", "order": 9},
]

ALL_CATEGORIES = CATEGORIES + EXTRA_CATEGORIES

_CATEGORY_LABEL = {c["key"]: c["label"] for c in ALL_CATEGORIES}
_CATEGORY_ORDER = {c["key"]: c["order"] for c in ALL_CATEGORIES}


def category_of_section(section: str) -> str:
    """section → 门户类目 key。认不出来的归「国内」。"""
    return _SECTION_TO_CATEGORY.get((section or "").strip(), "china")


def category_label(key: str) -> str:
    return _CATEGORY_LABEL.get(key, key)


# ---------------------------------------------------------------- 关注（订阅）


def list_subscriptions(enabled_only: bool = False) -> list[dict[str, Any]]:
    """列出全部关注。"""
    sql = ("SELECT * FROM news_subscriptions ")
    if enabled_only:
        sql += "WHERE enabled=1 "
    sql += "ORDER BY kind, target"
    return [dict(r) for r in db.query(sql)]


def get_subscription(kind: str, target: str) -> dict[str, Any] | None:
    row = db.query_one(
        "SELECT * FROM news_subscriptions WHERE kind=? AND target=?",
        (kind, target))
    return dict(row) if row else None


def subscribe(kind: str, target: str, *,
              display_name: str = "", push_home: bool = False) -> dict[str, Any]:
    """关注（幂等）。同一个 (kind, target) 重复调用只是重新启用。"""
    target = str(target or "").strip()
    if not target:
        raise ValueError("target 不能为空")
    kind = str(kind or "section").strip()
    if kind not in ("section", "source", "keyword"):
        raise ValueError(f"未知关注维度：{kind}")
    display = display_name or target
    db.execute(
        "INSERT INTO news_subscriptions (kind, target, display_name, enabled, "
        "push_home) VALUES (?,?,?,1,?) "
        "ON CONFLICT(kind, target) DO UPDATE SET "
        "  enabled=1, display_name=excluded.display_name, "
        "  push_home=excluded.push_home, "
        "  updated_at=datetime('now','localtime')",
        (kind, target, display, 1 if push_home else 0))
    return get_subscription(kind, target) or {}


def unsubscribe(kind: str, target: str) -> bool:
    """取消关注（删掉订阅记录）。"""
    n = db.execute(
        "DELETE FROM news_subscriptions WHERE kind=? AND target=?",
        (kind, target))
    return n > 0


def set_subscription_enabled(kind: str, target: str, enabled: bool) -> bool:
    n = db.execute(
        "UPDATE news_subscriptions SET enabled=?, "
        "updated_at=datetime('now','localtime') WHERE kind=? AND target=?",
        (1 if enabled else 0, kind, target))
    return n > 0


def subscribed_targets(kind: str) -> set[str]:
    """已启用的关注目标集合（用于筛选）。"""
    rows = db.query(
        "SELECT target FROM news_subscriptions WHERE kind=? AND enabled=1", (kind,))
    return {r["target"] for r in rows}


def mark_hit(kind: str, target: str) -> None:
    """命中计数 +1（用于「我的关注」排序与展示）。"""
    db.execute(
        "UPDATE news_subscriptions SET hit_count=hit_count+1, "
        "last_hit_at=datetime('now','localtime') WHERE kind=? AND target=?",
        (kind, target))


# ---------------------------------------------------------------- AI 剖析缓存


def get_analysis(item_id: int) -> dict[str, Any] | None:
    """取某条新闻的剖析缓存。没有返回 None。"""
    row = db.query_one(
        "SELECT item_id, title, meaning, life, work, text, provider, model, "
        "       elapsed_ms, cached, created_at "
        "FROM news_analyses WHERE item_id=?", (item_id,))
    if not row:
        return None
    d = dict(row)
    d["cached"] = int(d.get("cached") or 0)
    return d


def save_analysis(item_id: int, *, title: str = "", meaning: str = "",
                  life: str = "", work: str = "", text: str = "",
                  provider: str = "", model: str = "",
                  elapsed_ms: int = 0) -> dict[str, Any]:
    """写入（或覆盖）剖析结果。"""
    db.execute(
        "INSERT INTO news_analyses (item_id, title, meaning, life, work, text, "
        "provider, model, elapsed_ms, cached) VALUES (?,?,?,?,?,?,?,?,?,0) "
        "ON CONFLICT(item_id) DO UPDATE SET "
        "  title=excluded.title, meaning=excluded.meaning, life=excluded.life, "
        "  work=excluded.work, text=excluded.text, provider=excluded.provider, "
        "  model=excluded.model, elapsed_ms=excluded.elapsed_ms, cached=0, "
        "  created_at=datetime('now','localtime')",
        (item_id, title, meaning, life, work, text, provider, model, elapsed_ms))
    return get_analysis(item_id) or {}


def analyses_count() -> int:
    row = db.query_one("SELECT COUNT(*) AS n FROM news_analyses")
    return int(row["n"]) if row else 0


# ---------------------------------------------------------------- 门户 feed


def portal_feed(*, category: str = "", limit: int = 60,
                offset: int = 0, source: str = "",
                query: str = "") -> list[dict[str, Any]]:
    """门户新闻流。

    ★ 取**所有期**的条目（不只是最新一期）——门户是「信息聚合」，
      不是「一期报纸」。按发布时间倒序（没时间的用条目 id 倒序兜底）。

    ★ 分类过滤用的是 `news_items.section`，门户类目与 section 的映射
      在 `_SECTION_TO_CATEGORY` 里；SQL 里做不了映射，所以先按 section
      集合过滤，再在 Python 侧兜底映射一次。
    """
    sql = (
        "SELECT i.id, i.issue_id, i.section, i.slot, i.kicker, i.title, "
        "       i.subtitle, i.body, i.observation, i.note, i.source_text, "
        "       i.source_links, i.image_file, i.image_caption, i.url, "
        "       i.created_at, s.header_date, s.issue_no "
        "FROM news_items i "
        "JOIN news_issues s ON s.id = i.issue_id "
    )
    params: list[Any] = []
    wheres: list[str] = []
    if category and category != "all":
        secs = [k for k, v in _SECTION_TO_CATEGORY.items() if v == category]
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
        sql += "WHERE " + " AND ".join(wheres) + " "
    sql += ("ORDER BY COALESCE(s.header_date,'') DESC, i.issue_id DESC, "
            "i.id DESC, i.slot ASC ")
    sql += "LIMIT ? OFFSET ?"
    params.extend([int(limit), int(offset)])
    rows = db.query(sql, params)
    out: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        raw = d.get("source_links")
        if raw:
            try:
                d["source_links"] = json.loads(raw)
            except (TypeError, json.JSONDecodeError):
                d["source_links"] = []
        else:
            d["source_links"] = []
        d["category"] = category_of_section(d.get("section") or "")
        d["category_label"] = category_label(d["category"])
        d["source_site"] = _site_of_item(d)
        out.append(d)
    return out


def _site_of_item(item: dict[str, Any]) -> str:
    """从条目的来源行里抠出站点名（如「澎湃新闻」）。"""
    txt = (item.get("source_text") or "").strip()
    if not txt:
        links = item.get("source_links") or []
        if links:
            return str(links[0].get("label") or "")
        return ""
    # 形如「来源：[官] 中国证监会（中国经济网转新华社）2026-11-22 ｜ ...」
    for part in txt.replace("｜", "|").split("|"):
        part = part.strip()
        if not part:
            continue
        part = part.replace("来源：", "").replace("来源:", "").strip()
        # 去掉分级前缀 [官] [权威] [二手]
        while part.startswith("[") and "]" in part:
            part = part[part.index("]") + 1:].strip()
        if not part:
            continue
        # 去掉尾部日期
        import re as _re
        part = _re.sub(r"\s*\d{4}-\d{2}-\d{2}.*$", "", part).strip()
        if part:
            return part
    return ""


def feed_counts() -> dict[str, int]:
    """每个类目各有多少条（导航上的角标）。"""
    rows = db.query(
        "SELECT section, COUNT(*) AS n FROM news_items GROUP BY section")
    raw = {r["section"]: int(r["n"]) for r in rows}
    out: dict[str, int] = {}
    for c in ALL_CATEGORIES:
        out[c["key"]] = 0
    for sec, n in raw.items():
        key = category_of_section(sec)
        out[key] = out.get(key, 0) + n
    return out


def ticker_items(limit: int = 14) -> list[dict[str, Any]]:
    """顶部滚动词条 —— 挑最新的、有正文的条目当快讯。"""
    rows = db.query(
        "SELECT i.id, i.title, i.source_text, i.url, s.header_date "
        "FROM news_items i JOIN news_issues s ON s.id=i.issue_id "
        "WHERE length(COALESCE(i.body,'')) > 40 AND i.section NOT IN "
        "('figures','market','method','brief') "
        "ORDER BY s.header_date DESC, i.issue_id DESC, i.id DESC LIMIT ?",
        (int(limit),))
    return [dict(r) for r in rows]


def followed_feed(limit: int = 60) -> list[dict[str, Any]]:
    """「我的关注」流 —— 按已启用的关注维度筛条目。

    ★ 关注维度三种：
      section —— 条目的 section 命中
      source  —— 条目的来源行/链接命中
      keyword —— 标题/正文包含关键词
    """
    subs = list_subscriptions(enabled_only=True)
    if not subs:
        return []
    sec_targets = {s["target"] for s in subs if s["kind"] == "section"}
    src_targets = {s["target"] for s in subs if s["kind"] == "source"}
    kw_targets = [s["target"] for s in subs if s["kind"] == "keyword" and s["target"]]
    if not (sec_targets or src_targets or kw_targets):
        return []

    sql = (
        "SELECT i.id, i.issue_id, i.section, i.slot, i.kicker, i.title, "
        "       i.subtitle, i.body, i.observation, i.note, i.source_text, "
        "       i.source_links, i.image_file, i.image_caption, i.url, "
        "       i.created_at, s.header_date, s.issue_no "
        "FROM news_items i JOIN news_issues s ON s.id=i.issue_id "
    )
    params: list[Any] = []
    ors: list[str] = []
    if sec_targets:
        # ★ 关注的是「门户类目」，section 那边要做映射 ⇒ 展开成 section 集合
        secs: set[str] = set()
        for t in sec_targets:
            for k, v in _SECTION_TO_CATEGORY.items():
                if v == t or k == t:
                    secs.add(k)
        if secs:
            ors.append("i.section IN (%s)" % ",".join("?" * len(secs)))
            params.extend(sorted(secs))
    if src_targets:
        sub = []
        for t in src_targets:
            sub.append("(i.source_text LIKE ? OR i.url LIKE ?)")
            params.extend([f"%{t}%", f"%{t}%"])
        ors.append("(" + " OR ".join(sub) + ")")
    if kw_targets:
        sub = []
        for t in kw_targets:
            sub.append("(i.title LIKE ? OR i.body LIKE ?)")
            params.extend([f"%{t}%", f"%{t}%"])
        ors.append("(" + " OR ".join(sub) + ")")
    sql += "WHERE " + " OR ".join(ors) + " "
    sql += ("ORDER BY COALESCE(s.header_date,'') DESC, i.issue_id DESC, "
            "i.id DESC, i.slot ASC LIMIT ?")
    params.append(int(limit))
    rows = db.query(sql, params)
    out = []
    for r in rows:
        d = dict(r)
        raw = d.get("source_links")
        if raw:
            try:
                d["source_links"] = json.loads(raw)
            except (TypeError, json.JSONDecodeError):
                d["source_links"] = []
        else:
            d["source_links"] = []
        d["category"] = category_of_section(d.get("section") or "")
        d["category_label"] = category_label(d["category"])
        d["source_site"] = _site_of_item(d)
        out.append(d)
    return out


def portal_stats() -> dict[str, Any]:
    """门户头部的小统计。"""
    def one(sql: str) -> int:
        r = db.query_one(sql)
        return int(r[0]) if r else 0
    return {
        "articles": one("SELECT COUNT(*) FROM news_items"),
        "issues": one("SELECT COUNT(*) FROM news_issues"),
        "sources": one("SELECT COUNT(DISTINCT site) FROM news_sources"),
        "subscriptions": one("SELECT COUNT(*) FROM news_subscriptions "
                             "WHERE enabled=1"),
        "analyses": one("SELECT COUNT(*) FROM news_analyses"),
    }


def source_list(limit: int = 40) -> list[dict[str, Any]]:
    """可选的来源清单（给「来源筛选」下拉用）。

    ★ 优先从 `news_sources` 表统计（真实抓到的站点），
      再补上 `sources_map.py` 登记但本期没抓到的源。
    """
    rows = db.query(
        "SELECT site, COUNT(*) AS n FROM news_sources "
        "WHERE site IS NOT NULL AND site<>'' "
        "GROUP BY site ORDER BY n DESC LIMIT ?", (int(limit),))
    out = [{"name": r["site"], "count": int(r["n"])} for r in rows]

    # ★ 补登记但本期没出现的（用户仍可能想按它们筛）
    seen = {o["name"] for o in out}
    try:
        from hub.modules.news.sources_map import describe
        for d in describe():
            if d["name"] not in seen:
                out.append({"name": d["name"], "count": 0})
    except Exception:                   # noqa: BLE001
        pass
    return out
