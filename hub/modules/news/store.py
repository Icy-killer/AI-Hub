"""新闻讯息 · 数据存取层。

**所有数据都在工作台统一库 `data/hub.db`**（表前缀 `news_`），
本模块不建第二个数据库文件。

写入用 `hub.db`，跨模块读用 `hub.db.read_only_conn()`。
"""
from __future__ import annotations

import json
from typing import Any, Iterable

from hub import db

# ---------------------------------------------------------------- 读


def latest_issue() -> dict[str, Any] | None:
    """最新一期已发布的日报（元数据，不含 html 正文）。"""
    row = db.query_one(
        "SELECT id, issue_no, header_date, window, title, subtitle, source_count, "
        "       html_bytes, png_path, png_bytes, layout, status, created_at "
        "FROM news_issues WHERE status='published' "
        "ORDER BY header_date DESC, id DESC LIMIT 1"
    )
    return dict(row) if row else None


def issue_html(issue_id: int) -> str | None:
    row = db.query_one("SELECT html FROM news_issues WHERE id=?", (issue_id,))
    return row["html"] if row else None


def issue_by_date(header_date: str) -> dict[str, Any] | None:
    row = db.query_one(
        "SELECT id, issue_no, header_date, window, title, subtitle, source_count, "
        "       html_bytes, png_path, png_bytes, layout, status, created_at "
        "FROM news_issues WHERE header_date=?", (header_date,)
    )
    return dict(row) if row else None


def list_issues(limit: int = 60) -> list[dict[str, Any]]:
    rows = db.query(
        "SELECT id, issue_no, header_date, window, title, subtitle, source_count, "
        "       html_bytes, png_path, png_bytes, layout, status, created_at "
        "FROM news_issues ORDER BY header_date DESC, id DESC LIMIT ?",
        (limit,),
    )
    return [dict(r) for r in rows]


def items_of(issue_id: int, section: str | None = None) -> list[dict[str, Any]]:
    if section:
        rows = db.query(
            "SELECT * FROM news_items WHERE issue_id=? AND section=? "
            "ORDER BY slot", (issue_id, section))
    else:
        rows = db.query(
            "SELECT * FROM news_items WHERE issue_id=? "
            "ORDER BY section, slot", (issue_id,))
    return [_item_to_dict(r) for r in rows]


def _item_to_dict(row: Any) -> dict[str, Any]:
    d = dict(row)
    raw = d.get("source_links")
    if raw:
        try:
            d["source_links"] = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            d["source_links"] = []
    else:
        d["source_links"] = []
    return d


def sources_of(issue_id: int) -> list[dict[str, Any]]:
    rows = db.query(
        "SELECT site, grade, title, url, section, published_at "
        "FROM news_sources WHERE issue_id=? ORDER BY id", (issue_id,))
    return [dict(r) for r in rows]


def all_sources(limit: int = 500) -> list[dict[str, Any]]:
    rows = db.query(
        "SELECT s.site, s.grade, s.title, s.url, s.section, s.published_at, "
        "       i.header_date "
        "FROM news_sources s LEFT JOIN news_issues i ON i.id=s.issue_id "
        "ORDER BY i.header_date DESC, s.id DESC LIMIT ?", (limit,))
    return [dict(r) for r in rows]


def hotlist_of(captured_date: str, platform: str | None = None) -> list[dict[str, Any]]:
    if platform:
        rows = db.query(
            "SELECT platform, position, title, url, heat, heat_num "
            "FROM news_hotlist WHERE captured_date=? AND platform=? "
            "ORDER BY position", (captured_date, platform))
    else:
        rows = db.query(
            "SELECT platform, position, title, url, heat, heat_num "
            "FROM news_hotlist WHERE captured_date=? "
            "ORDER BY platform, position", (captured_date,))
    return [dict(r) for r in rows]


def hotlist_dates(limit: int = 30) -> list[str]:
    rows = db.query(
        "SELECT DISTINCT captured_date FROM news_hotlist "
        "ORDER BY captured_date DESC LIMIT ?", (limit,))
    return [r["captured_date"] for r in rows]


# ---------------------------------------------------------------- 写


def upsert_issue(
    *,
    header_date: str,
    title: str,
    html: str,
    issue_no: str = "",
    window: str = "",
    subtitle: str = "",
    source_count: int = 0,
    png_path: str = "",
    png_bytes: int = 0,
    layout: str = "a3-landscape",
    status: str = "published",
) -> int:
    """写入一期日报（同一报头日覆盖）。返回 issue_id。"""
    html_bytes = len(html.encode("utf-8"))
    existing = db.query_one(
        "SELECT id FROM news_issues WHERE header_date=?", (header_date,))
    if existing:
        db.execute(
            "UPDATE news_issues SET issue_no=?, window=?, title=?, subtitle=?, "
            "source_count=?, html=?, html_bytes=?, png_path=?, png_bytes=?, "
            "layout=?, status=?, updated_at=datetime('now','localtime') "
            "WHERE id=?",
            (issue_no, window, title, subtitle, source_count, html, html_bytes,
             png_path, png_bytes, layout, status, existing["id"]),
        )
        return int(existing["id"])
    return db.execute(
        "INSERT INTO news_issues (issue_no, header_date, window, title, subtitle, "
        "source_count, html, html_bytes, png_path, png_bytes, layout, status) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (issue_no, header_date, window, title, subtitle, source_count, html,
         html_bytes, png_path, png_bytes, layout, status),
    )


def replace_items(issue_id: int, items: Iterable[dict[str, Any]]) -> int:
    """整期替换条目（先清后插，保证幂等）。"""
    db.execute("DELETE FROM news_items WHERE issue_id=?", (issue_id,))
    rows = []
    for it in items:
        links = it.get("source_links") or []
        rows.append((
            issue_id,
            str(it.get("section") or ""),
            int(it.get("slot") or 0),
            it.get("kicker") or "",
            str(it.get("title") or ""),
            it.get("subtitle") or "",
            it.get("body") or "",
            it.get("observation") or "",
            it.get("note") or "",
            it.get("source_text") or "",
            json.dumps(links, ensure_ascii=False) if links else "",
            it.get("image_file") or "",
            it.get("image_caption") or "",
            it.get("url") or "",
        ))
    if rows:
        db.execute_many(
            "INSERT INTO news_items (issue_id, section, slot, kicker, title, "
            "subtitle, body, observation, note, source_text, source_links, "
            "image_file, image_caption, url) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    return len(rows)


def replace_sources(issue_id: int, sources: Iterable[dict[str, Any]]) -> int:
    db.execute("DELETE FROM news_sources WHERE issue_id=?", (issue_id,))
    rows = []
    for s in sources:
        rows.append((
            issue_id,
            str(s.get("site") or ""),
            s.get("grade") or "",
            s.get("title") or "",
            str(s.get("url") or ""),
            s.get("section") or "",
            s.get("published_at") or "",
        ))
    if rows:
        db.execute_many(
            "INSERT OR IGNORE INTO news_sources (issue_id, site, grade, title, "
            "url, section, published_at) VALUES (?,?,?,?,?,?,?)", rows)
    return len(rows)


def replace_hotlist(captured_date: str,
                    platform: str,
                    entries: Iterable[dict[str, Any]],
                    issue_id: int | None = None) -> int:
    db.execute(
        "DELETE FROM news_hotlist WHERE captured_date=? AND platform=?",
        (captured_date, platform))
    rows = []
    for e in entries:
        rows.append((
            issue_id,
            captured_date,
            platform,
            int(e.get("position") or 0),
            str(e.get("title") or ""),
            e.get("url") or "",
            e.get("heat") or "",
            e.get("heat_num"),
        ))
    if rows:
        db.execute_many(
            "INSERT INTO news_hotlist (issue_id, captured_date, platform, position, "
            "title, url, heat, heat_num) VALUES (?,?,?,?,?,?,?,?)", rows)
    return len(rows)


def start_run() -> int:
    return db.execute("INSERT INTO news_runs (status) VALUES ('running')")


def finish_run(run_id: int, *, status: str = "ok", issue_id: int | None = None,
                items_count: int = 0, hot_count: int = 0, sources_count: int = 0,
                ai_provider: str = "", ai_model: str = "",
                error: str = "", note: str = "") -> None:
    db.execute(
        "UPDATE news_runs SET finished_at=datetime('now','localtime'), status=?, "
        "issue_id=?, items_count=?, hot_count=?, sources_count=?, ai_provider=?, "
        "ai_model=?, error=?, note=? WHERE id=?",
        (status, issue_id, items_count, hot_count, sources_count, ai_provider,
         ai_model, error, note, run_id))


def recent_runs(limit: int = 20) -> list[dict[str, Any]]:
    rows = db.query(
        "SELECT * FROM news_runs ORDER BY id DESC LIMIT ?", (limit,))
    return [dict(r) for r in rows]


# ---------------------------------------------------------------- 统计


def stats() -> dict[str, Any]:
    def one(sql: str, args: tuple = ()) -> int:
        r = db.query_one(sql, args)
        return int(r[0]) if r else 0

    return {
        "issues": one("SELECT COUNT(*) FROM news_issues"),
        "items": one("SELECT COUNT(*) FROM news_items"),
        "sources": one("SELECT COUNT(*) FROM news_sources"),
        "hotlist": one("SELECT COUNT(*) FROM news_hotlist"),
        "runs": one("SELECT COUNT(*) FROM news_runs"),
        "latest_date": (db.query_one(
            "SELECT MAX(header_date) AS d FROM news_issues") or {"d": None})["d"],
    }
