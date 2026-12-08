"""玄学命理 · 数据存取层。

**所有数据都在工作台统一库 `data/hub.db`**（表前缀 `fortune_`），
本模块不建第二个数据库文件。

写入用 `hub.db`，跨模块读用 `hub.db.read_only_conn()`。
"""
from __future__ import annotations

import json
from typing import Any

from hub import db

from . import paths as fp

# ---------------------------------------------------------------- 档案


def list_profiles() -> list[dict[str, Any]]:
    rows = db.query(
        "SELECT id, name, gender, birth_date, birth_time, birth_lunar, shichen, "
        "       birth_place, longitude, timezone, is_default, note, "
        "       bazi_year, bazi_month, bazi_day, bazi_hour, day_master, "
        "       day_element, strength, season, xi, ji, true_solar, source, "
        "       created_at, updated_at "
        "FROM fortune_profiles ORDER BY is_default DESC, id"
    )
    return [dict(r) for r in rows]


def default_profile() -> dict[str, Any] | None:
    row = db.query_one(
        "SELECT * FROM fortune_profiles ORDER BY is_default DESC, id LIMIT 1"
    )
    return dict(row) if row else None


def get_profile(profile_id: int) -> dict[str, Any] | None:
    row = db.query_one("SELECT * FROM fortune_profiles WHERE id=?", (profile_id,))
    return dict(row) if row else None


def create_profile(data: dict[str, Any]) -> int:
    cols = [
        "name", "gender", "birth_date", "birth_time", "birth_lunar", "shichen",
        "birth_place", "longitude", "timezone", "is_default", "note",
        "bazi_year", "bazi_month", "bazi_day", "bazi_hour", "day_master",
        "day_element", "strength", "season", "xi", "ji", "true_solar",
        "calibration", "source",
    ]
    vals = [data.get(c) for c in cols]
    sql = (f"INSERT INTO fortune_profiles ({','.join(cols)}) "
           f"VALUES ({','.join(['?'] * len(cols))})")
    return db.execute(sql, vals)


def update_profile(profile_id: int, data: dict[str, Any]) -> None:
    """只更新传入的字段（没传的保持原值）。

    全量覆盖会把 name 这类 NOT NULL 字段置空，所以按传入键过滤。
    """
    allowed = {
        "name", "gender", "birth_date", "birth_time", "birth_lunar", "shichen",
        "birth_place", "longitude", "timezone", "is_default", "note",
        "bazi_year", "bazi_month", "bazi_day", "bazi_hour", "day_master",
        "day_element", "strength", "season", "xi", "ji", "true_solar",
        "calibration",
    }
    cols = [c for c in allowed if c in data]
    if not cols:
        return
    sets = ", ".join(f"{c}=?" for c in cols)
    vals = [data[c] for c in cols] + [profile_id]
    db.execute(
        f"UPDATE fortune_profiles SET {sets}, "
        f"updated_at=datetime('now','localtime') WHERE id=?",
        vals,
    )


def set_default_profile(profile_id: int) -> None:
    db.execute("UPDATE fortune_profiles SET is_default=0 WHERE is_default=1")
    db.execute(
        "UPDATE fortune_profiles SET is_default=1, "
        "updated_at=datetime('now','localtime') WHERE id=?",
        (profile_id,),
    )


def delete_profile(profile_id: int) -> None:
    db.execute("DELETE FROM fortune_profiles WHERE id=?", (profile_id,))


# ---------------------------------------------------------------- 八字详情


def upsert_bazi(profile_id: int, data: dict[str, Any]) -> None:
    db.execute(
        "INSERT INTO fortune_bazi (profile_id, pillars, day_master, day_element, "
        "  strength, season, wuxing, wuxing_rank, dayun, dayun_start_year, "
        "  dayun_start_month, liunian, shishen, note) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(profile_id) DO UPDATE SET "
        "  pillars=excluded.pillars, day_master=excluded.day_master, "
        "  day_element=excluded.day_element, strength=excluded.strength, "
        "  season=excluded.season, wuxing=excluded.wuxing, "
        "  wuxing_rank=excluded.wuxing_rank, dayun=excluded.dayun, "
        "  dayun_start_year=excluded.dayun_start_year, "
        "  dayun_start_month=excluded.dayun_start_month, "
        "  liunian=excluded.liunian, shishen=excluded.shishen, "
        "  note=excluded.note, updated_at=datetime('now','localtime')",
        (
            profile_id,
            json.dumps(data.get("pillars", {}), ensure_ascii=False),
            data.get("day_master"),
            data.get("day_element"),
            data.get("strength"),
            data.get("season"),
            json.dumps(data.get("wuxing", {}), ensure_ascii=False),
            json.dumps(data.get("wuxing_rank", []), ensure_ascii=False),
            json.dumps(data.get("dayun", {}), ensure_ascii=False),
            data.get("dayun_start_year"),
            data.get("dayun_start_month"),
            json.dumps(data.get("liunian", []), ensure_ascii=False),
            json.dumps(data.get("shishen", {}), ensure_ascii=False),
            data.get("note"),
        ),
    )


def get_bazi(profile_id: int) -> dict[str, Any] | None:
    row = db.query_one("SELECT * FROM fortune_bazi WHERE profile_id=?", (profile_id,))
    if not row:
        return None
    d = dict(row)
    for k in ("pillars", "wuxing", "wuxing_rank", "dayun", "liunian", "shishen"):
        try:
            d[k] = json.loads(d[k]) if d.get(k) else ({} if k in ("pillars", "wuxing", "dayun", "shishen") else [])
        except (json.JSONDecodeError, TypeError):
            d[k] = {}
    return d


# ---------------------------------------------------------------- 推演结果


def save_reading(data: dict[str, Any]) -> int:
    db.execute(
        "INSERT INTO fortune_readings (profile_id, cycle, anchor_date, "
        "  period_start, period_end, period_label, total_score, strongest, "
        "  weakest, dimensions, score_detail, calendar, bazi_flow, cast, tarot, "
        "  interpretation, html, source) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(profile_id, cycle, anchor_date) DO UPDATE SET "
        "  period_start=excluded.period_start, period_end=excluded.period_end, "
        "  period_label=excluded.period_label, total_score=excluded.total_score, "
        "  strongest=excluded.strongest, weakest=excluded.weakest, "
        "  dimensions=excluded.dimensions, score_detail=excluded.score_detail, "
        "  calendar=excluded.calendar, bazi_flow=excluded.bazi_flow, "
        "  cast=excluded.cast, tarot=excluded.tarot, "
        "  interpretation=excluded.interpretation, html=excluded.html, "
        "  source=excluded.source",
        (
            data.get("profile_id"),
            data.get("cycle"),
            data.get("anchor_date"),
            data.get("period_start"),
            data.get("period_end"),
            data.get("period_label"),
            data.get("total_score"),
            data.get("strongest"),
            data.get("weakest"),
            json.dumps(data.get("dimensions", {}), ensure_ascii=False),
            json.dumps(data.get("score_detail", {}), ensure_ascii=False),
            json.dumps(data.get("calendar", {}), ensure_ascii=False),
            json.dumps(data.get("bazi_flow", {}), ensure_ascii=False),
            json.dumps(data.get("cast", {}), ensure_ascii=False),
            json.dumps(data.get("tarot", []), ensure_ascii=False),
            data.get("interpretation"),
            data.get("html"),
            data.get("source", "compute"),
        ),
    )
    row = db.query_one(
        "SELECT id FROM fortune_readings WHERE profile_id IS ? AND cycle=? AND anchor_date=?",
        (data.get("profile_id"), data.get("cycle"), data.get("anchor_date")),
    )
    return row["id"] if row else 0


def get_reading(profile_id: int | None, cycle: str, anchor_date: str) -> dict[str, Any] | None:
    row = db.query_one(
        "SELECT * FROM fortune_readings "
        "WHERE cycle=? AND anchor_date=? AND (profile_id IS ? OR profile_id=?) "
        "ORDER BY id DESC LIMIT 1",
        (cycle, anchor_date, profile_id, profile_id),
    )
    if not row:
        return None
    d = dict(row)
    for k in ("dimensions", "score_detail", "calendar", "bazi_flow", "cast", "tarot"):
        try:
            d[k] = json.loads(d[k]) if d.get(k) else {}
        except (json.JSONDecodeError, TypeError):
            d[k] = {}
    return d


def list_readings(cycle: str = "", limit: int = 60,
                  profile_id: int | None = None) -> list[dict[str, Any]]:
    sql = ("SELECT id, profile_id, cycle, anchor_date, period_start, period_end, "
           "       period_label, total_score, strongest, weakest, source, "
           "       created_at FROM fortune_readings ")
    where, params = [], []
    if cycle:
        where.append("cycle=?")
        params.append(cycle)
    if profile_id is not None:
        where.append("profile_id=?")
        params.append(profile_id)
    if where:
        sql += "WHERE " + " AND ".join(where) + " "
    sql += "ORDER BY anchor_date DESC, id DESC LIMIT ?"
    params.append(limit)
    return [dict(r) for r in db.query(sql, params)]


# ---------------------------------------------------------------- 占卜记录


def save_divination(data: dict[str, Any]) -> int:
    return db.execute(
        "INSERT INTO fortune_divinations (profile_id, system, question, query, "
        "  result, interpretation, asked_at) VALUES (?,?,?,?,?,?,?)",
        (
            data.get("profile_id"),
            data.get("system"),
            data.get("question", ""),
            json.dumps(data.get("query", {}), ensure_ascii=False),
            json.dumps(data.get("result", {}), ensure_ascii=False),
            data.get("interpretation"),
            data.get("asked_at") or _now(),
        ),
    )


def list_divinations(system: str = "", limit: int = 40,
                     profile_id: int | None = None) -> list[dict[str, Any]]:
    sql = ("SELECT id, profile_id, system, question, interpretation, asked_at "
           "FROM fortune_divinations ")
    where, params = [], []
    if system:
        where.append("system=?")
        params.append(system)
    if profile_id is not None:
        where.append("profile_id=?")
        params.append(profile_id)
    if where:
        sql += "WHERE " + " AND ".join(where) + " "
    sql += "ORDER BY asked_at DESC, id DESC LIMIT ?"
    params.append(limit)
    return [dict(r) for r in db.query(sql, params)]


def get_divination(div_id: int) -> dict[str, Any] | None:
    row = db.query_one("SELECT * FROM fortune_divinations WHERE id=?", (div_id,))
    if not row:
        return None
    d = dict(row)
    for k in ("query", "result"):
        try:
            d[k] = json.loads(d[k]) if d.get(k) else {}
        except (json.JSONDecodeError, TypeError):
            d[k] = {}
    return d


# ---------------------------------------------------------------- 每日课缓存


def save_cast(data: dict[str, Any]) -> int:
    db.execute(
        "INSERT INTO fortune_casts (cast_date, jieqi, cmonth, day_ganzhi, "
        "  hour_ganzhi, hour_used, geju, ri_ma, san_chuan, si_ke, tian_di_pan, "
        "  di_zhuan, xiaoliuren, raw) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(cast_date) DO UPDATE SET "
        "  jieqi=excluded.jieqi, cmonth=excluded.cmonth, "
        "  day_ganzhi=excluded.day_ganzhi, hour_ganzhi=excluded.hour_ganzhi, "
        "  hour_used=excluded.hour_used, geju=excluded.geju, ri_ma=excluded.ri_ma, "
        "  san_chuan=excluded.san_chuan, si_ke=excluded.si_ke, "
        "  tian_di_pan=excluded.tian_di_pan, di_zhuan=excluded.di_zhuan, "
        "  xiaoliuren=excluded.xiaoliuren, raw=excluded.raw",
        (
            data.get("cast_date"),
            data.get("jieqi"),
            data.get("cmonth"),
            data.get("day_ganzhi"),
            data.get("hour_ganzhi"),
            data.get("hour_used"),
            json.dumps(data.get("geju", []), ensure_ascii=False),
            data.get("ri_ma"),
            json.dumps(data.get("san_chuan", {}), ensure_ascii=False),
            json.dumps(data.get("si_ke", {}), ensure_ascii=False),
            json.dumps(data.get("tian_di_pan", {}), ensure_ascii=False),
            json.dumps(data.get("di_zhuan", {}), ensure_ascii=False),
            data.get("xiaoliuren"),
            json.dumps(data, ensure_ascii=False),
        ),
    )
    return 0


def list_casts(limit: int = 60) -> list[dict[str, Any]]:
    rows = db.query(
        "SELECT id, cast_date, jieqi, cmonth, day_ganzhi, hour_ganzhi, geju, "
        "       san_chuan, xiaoliuren FROM fortune_casts "
        "ORDER BY cast_date DESC LIMIT ?", (limit,))
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["geju"] = json.loads(d.get("geju") or "[]")
        except (json.JSONDecodeError, TypeError):
            d["geju"] = []
        try:
            d["san_chuan"] = json.loads(d.get("san_chuan") or "{}")
        except (json.JSONDecodeError, TypeError):
            d["san_chuan"] = {}
        out.append(d)
    return out


def _now() -> str:
    import datetime
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def delete_readings(profile_id: int) -> None:
    """删掉某命主的运势读数缓存（改了生辰后必须清，否则看到的是旧分）。"""
    db.execute("DELETE FROM fortune_readings WHERE profile_id=?", (profile_id,))


# ---------------------------------------------------------------- 八字问诊


def save_consult(data: dict[str, Any]) -> int:
    """落一条问诊记录，返回 id。

    字段与 `fortune_consults` 表一一对应（见 062_fortune_consults.sql）。
    `sections` / `context` 存 JSON 文本，读出来时自动还原成 dict/list。
    """
    cid = db.execute(
        "INSERT INTO fortune_consults (profile_id, profile_name, question, "
        "  answer, sections, context, turn, source) VALUES (?,?,?,?,?,?,?,?)",
        (
            data.get("profile_id"),
            data.get("profile_name"),
            data.get("question") or "",
            data.get("answer") or "",
            json.dumps(data.get("sections") or {}, ensure_ascii=False),
            json.dumps(data.get("context") or [], ensure_ascii=False),
            int(data.get("turn") or 1),
            data.get("source", "ai"),
        ),
    )
    return int(cid or 0)


def list_consults(profile_id: int | None = None, limit: int = 40
                  ) -> list[dict[str, Any]]:
    """问诊历史（新的在前）。

    `profile_id` 为 None 时返回全部命主的记录。
    """
    sql = ("SELECT id, profile_id, profile_name, question, answer, sections, "
           "       context, turn, source, created_at FROM fortune_consults ")
    params: list[Any] = []
    if profile_id is not None:
        sql += "WHERE profile_id=? "
        params.append(profile_id)
    sql += "ORDER BY id DESC LIMIT ?"
    params.append(limit)
    out = []
    for r in db.query(sql, params):
        d = dict(r)
        try:
            d["sections"] = json.loads(d.get("sections") or "{}")
        except (json.JSONDecodeError, TypeError):
            d["sections"] = {}
        try:
            d["context"] = json.loads(d.get("context") or "[]")
        except (json.JSONDecodeError, TypeError):
            d["context"] = []
        out.append(d)
    return out


def get_consult(consult_id: int) -> dict[str, Any] | None:
    row = db.query_one("SELECT * FROM fortune_consults WHERE id=?", (consult_id,))
    if not row:
        return None
    d = dict(row)
    for k in ("sections", "context"):
        try:
            d[k] = json.loads(d.get(k) or ("{}" if k == "sections" else "[]"))
        except (json.JSONDecodeError, TypeError):
            d[k] = {} if k == "sections" else []
    return d


def delete_consults(profile_id: int | None = None) -> int:
    """删问诊记录（传 profile_id 只删该命主；不传全删）。返回删掉的条数。"""
    if profile_id is None:
        before = db.query_one("SELECT COUNT(*) AS n FROM fortune_consults")
        n = int(before["n"]) if before else 0
        db.execute("DELETE FROM fortune_consults")
        return n
    before = db.query_one(
        "SELECT COUNT(*) AS n FROM fortune_consults WHERE profile_id=?", (profile_id,))
    n = int(before["n"]) if before else 0
    db.execute("DELETE FROM fortune_consults WHERE profile_id=?", (profile_id,))
    return n
