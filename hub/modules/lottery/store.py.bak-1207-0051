"""彩票预判 · 数据存取层。

统一库 ``data/hub.db``，表前缀 ``lottery_``。

**为什么号码要拆两张表**
----------------------
``lottery_draws.numbers`` 存 JSON 数组是为了**原样保留**官方返回的顺序
（排列3/5、七星彩的位序有意义）。但「哪些期开过 07」这种查询不能靠
``LIKE '%07%'`` —— 那样会误命中 17、27、70。所以另开
``lottery_draw_numbers`` 展开表做精确检索。
"""
from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any

from hub import db


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today() -> str:
    return date.today().isoformat()


def _row(r: Any) -> dict[str, Any]:
    """把一行转成 dict，并把 JSON 字段解回来。"""
    d = dict(r)
    for k in ("numbers", "picks", "detail"):
        if k in d and isinstance(d.get(k), str) and d[k]:
            try:
                d[k] = json.loads(d[k])
            except (ValueError, TypeError):
                d[k] = [] if k != "detail" else []
        elif k in d and d.get(k) is None:
            d[k] = []
    if "zones" in d and isinstance(d.get("zones"), str) and d["zones"]:
        try:
            d["zones"] = json.loads(d["zones"])
        except (ValueError, TypeError):
            d["zones"] = {}
    elif "zones" in d and d.get("zones") is None:
        d["zones"] = {}
    return d


# ================================================================
# 开奖记录
# ================================================================

def upsert_draw(game: str, issue: str, draw_date: str, numbers: list[int],
                zones: dict[str, list[int]] | None = None,
                pool: float = 0.0, sales: float = 0.0,
                source: str = "", source_url: str = "") -> int:
    """写入/更新一期开奖。

    用 ``INSERT ... ON CONFLICT DO UPDATE`` —— 同一个 (game, issue)
    重复抓取（增量同步）不该报唯一键冲突。
    """
    now_ = now()
    nums = [int(n) for n in (numbers or [])]
    zones = zones or {}
    db.execute(
        "INSERT INTO lottery_draws (game, issue, draw_date, numbers, zones,"
        " pool, sales, source, source_url, created_at, updated_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?)"
        " ON CONFLICT(game, issue) DO UPDATE SET"
        "  draw_date=excluded.draw_date, numbers=excluded.numbers,"
        "  zones=excluded.zones, pool=excluded.pool, sales=excluded.sales,"
        "  source=excluded.source, source_url=excluded.source_url,"
        "  updated_at=excluded.updated_at",
        (game, issue, draw_date, json.dumps(nums),
         json.dumps(zones, ensure_ascii=False),
         float(pool or 0), float(sales or 0),
         source, source_url, now_, now_))
    # 展开号码（先删后插，保证重抓后不残留旧号码）
    db.execute("DELETE FROM lottery_draw_numbers WHERE game=? AND issue=?",
               (game, issue))
    pos = 0
    for zone in sorted(zones.keys()):
        for n in zones.get(zone, []):
            db.execute(
                "INSERT OR IGNORE INTO lottery_draw_numbers"
                " (game, issue, draw_date, zone, number, position)"
                " VALUES (?,?,?,?,?,?)",
                (game, issue, draw_date, zone, int(n), pos))
            pos += 1
    # 没有 zones 时（理论不该发生），把 numbers 当作一区兜底
    if not zones and nums:
        for i, n in enumerate(nums):
            db.execute(
                "INSERT OR IGNORE INTO lottery_draw_numbers"
                " (game, issue, draw_date, zone, number, position)"
                " VALUES (?,?,?,?,?,?)",
                (game, issue, draw_date, "main", int(n), i))
    row = db.query_one("SELECT id FROM lottery_draws WHERE game=? AND issue=?",
                       (game, issue))
    return int(row["id"]) if row else 0


def get_draw(game: str, issue: str) -> dict[str, Any] | None:
    rows = db.query("SELECT * FROM lottery_draws WHERE game=? AND issue=?",
                     (game, issue))
    return _row(rows[0]) if rows else None


def list_draws(game: str = "", limit: int = 200, date_from: str = "",
               date_to: str = "", issue: str = "") -> list[dict[str, Any]]:
    """按玩法/期号/日期区间查开奖记录（期号倒序 = 最近的在前）。"""
    sql = "SELECT * FROM lottery_draws WHERE 1=1"
    params: list[Any] = []
    if game:
        sql += " AND game=?"
        params.append(game)
    if issue:
        sql += " AND issue=?"
        params.append(issue)
    if date_from:
        sql += " AND draw_date>=?"
        params.append(date_from)
    if date_to:
        sql += " AND draw_date<=?"
        params.append(date_to)
    sql += " ORDER BY issue DESC, id DESC LIMIT ?"
    params.append(int(limit))
    return [_row(r) for r in db.query(sql, tuple(params))]


def list_draws_asc(game: str, limit: int = 200) -> list[dict[str, Any]]:
    """按期号**正序**取最近 N 期 —— 引擎算时间序列用这个方向。

    先用倒序 + LIMIT 取最近 N 期，再在 Python 里翻正，
    避免 SQLite 里写子查询排序。
    """
    rows = list_draws(game, limit=limit)
    return list(reversed(rows))


def count_draws(game: str = "") -> int:
    if game:
        row = db.query_one("SELECT COUNT(*) c FROM lottery_draws WHERE game=?",
                           (game,))
    else:
        row = db.query_one("SELECT COUNT(*) c FROM lottery_draws")
    return int(row["c"]) if row else 0


def draws_with_number(game: str, number: int, zone: str = "",
                      limit: int = 100) -> list[dict[str, Any]]:
    """查「某号码在哪些期开过」—— 号码维度的检索入口。

    走 ``lottery_draw_numbers`` 展开表精确匹配，不用 LIKE 扫 JSON。
    """
    sql = ("SELECT d.* FROM lottery_draws d"
           " JOIN lottery_draw_numbers n"
           "   ON n.game=d.game AND n.issue=d.issue"
           " WHERE n.game=? AND n.number=?")
    params: list[Any] = [game, int(number)]
    if zone:
        sql += " AND n.zone=?"
        params.append(zone)
    sql += " GROUP BY d.id ORDER BY d.issue DESC LIMIT ?"
    params.append(int(limit))
    return [_row(r) for r in db.query(sql, tuple(params))]


def source_breakdown(game: str = "") -> list[dict[str, Any]]:
    """数据来源分布 —— 用来告诉用户「这批数据是真是假」。"""
    if game:
        rows = db.query(
            "SELECT source, COUNT(*) c FROM lottery_draws WHERE game=?"
            " GROUP BY source ORDER BY c DESC", (game,))
    else:
        rows = db.query(
            "SELECT source, COUNT(*) c FROM lottery_draws"
            " GROUP BY source ORDER BY c DESC")
    return [{"source": r["source"], "count": int(r["c"])} for r in rows]


def latest_issue(game: str) -> str:
    row = db.query_one("SELECT issue FROM lottery_draws WHERE game=?"
                       " ORDER BY issue DESC LIMIT 1", (game,))
    return str(row["issue"]) if row else ""


# ================================================================
# 预测留档
# ================================================================

def add_prediction(game: str, target_issue: str, method: str,
                   picks: dict[str, list[int]], detail: list[dict[str, Any]],
                   confidence: float, data_source: str,
                   draw_count: int) -> int:
    now_ = now()
    db.execute(
        "INSERT INTO lottery_predictions (game, target_issue, method, picks,"
        " detail, confidence, data_source, draw_count, created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        (game, target_issue, method,
         json.dumps(picks, ensure_ascii=False),
         json.dumps(detail, ensure_ascii=False),
         float(confidence), data_source, int(draw_count), now_))
    row = db.query_one("SELECT id FROM lottery_predictions ORDER BY id DESC LIMIT 1")
    return int(row["id"]) if row else 0


def list_predictions(game: str = "", limit: int = 50) -> list[dict[str, Any]]:
    sql = "SELECT * FROM lottery_predictions WHERE 1=1"
    params: list[Any] = []
    if game:
        sql += " AND game=?"
        params.append(game)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(int(limit))
    return [_row(r) for r in db.query(sql, tuple(params))]


# ================================================================
# ★ 预测台账（开奖前锁定，借鉴 IOI-LottoLab 的 audit 思路）
# ================================================================
#
# **为什么要有台账**
# ------------------
# 「预测」如果不留痕，就没法检验。于是有了「预测留档」；
# 但留档仍可能被事后修改 —— 所以这里加一道**硬约束**：
#
#   **同一期同一算法的首次预测不可覆盖。**
#
# 实现：``UNIQUE(game, target_issue, algorithm)`` + ``INSERT OR IGNORE``。
# 重复提交 → ``rowcount == 0`` → 返回 False（拒绝），**不静默改写历史**。
#
# **⚠️ 这张表不承诺预测有效**
# 它只是让「有没有效」能被长期、可复现、**样本外**地检验 ——
# 而检验结果大概率是「与随机无显著差异」。台账的价值在于**诚实**。

def lock_prediction(game: str, target_issue: str, algorithm: str,
                    tickets: list[dict[str, Any]],
                    params: dict[str, Any] | None = None) -> bool:
    """★ 锁定一次预测（**首次不可覆盖**）。

    返回：
        ``True``  = 锁定成功（这是该期该算法的首次预测）
        ``False`` = 被拒（该期该算法已有预测，**不覆盖**）

    ``tickets`` 存完整票组（每注的选号），``params`` 存**冻结的算法参数**。

    ⚠️ 实现说明：``db.execute`` 返回的是 ``lastrowid``，
    对 ``INSERT OR IGNORE`` 被忽略的行它会返回**上一条**的 id，
    无法区分「插入成功」与「被忽略」。所以这里**先查后插**，
    靠 ``UNIQUE`` 约束兜底（并发下仍由数据库保证唯一）。
    """
    game = str(game or "").lower()
    target_issue = str(target_issue or "")
    algorithm = str(algorithm or "")
    if not game or not target_issue or not algorithm:
        raise ValueError("game / target_issue / algorithm 都不能为空")
    if not tickets:
        raise ValueError("票组不能为空")

    # ★ 先查：已存在 → 直接拒绝（不覆盖）
    existing = db.query_one(
        "SELECT id FROM lottery_prediction_ledger"
        " WHERE game=? AND target_issue=? AND algorithm=?",
        (game, target_issue, algorithm))
    if existing:
        return False

    db.execute(
        "INSERT OR IGNORE INTO lottery_prediction_ledger"
        " (game, target_issue, algorithm, params_json, tickets_json, created_at)"
        " VALUES (?,?,?,?,?,?)",
        (game, target_issue, algorithm,
         json.dumps(params or {}, ensure_ascii=False),
         json.dumps(tickets, ensure_ascii=False),
         now()))
    # ★ 再查：确认插进去的 id 就是这一行（否则视为被拒）
    row = db.query_one(
        "SELECT id, created_at FROM lottery_prediction_ledger"
        " WHERE game=? AND target_issue=? AND algorithm=?",
        (game, target_issue, algorithm))
    if not row:
        return False
    return True


def settle_prediction(game: str, target_issue: str,
                      result: dict[str, Any]) -> int:
    """★ 开奖后结算：写入命中情况与奖级。

    返回结算的条数（0 表示没有待结算的台账）。
    """
    game = str(game or "").lower()
    target_issue = str(target_issue or "")
    rows = db.query(
        "SELECT id FROM lottery_prediction_ledger"
        " WHERE game=? AND target_issue=? AND settled_at IS NULL",
        (game, target_issue))
    if not rows:
        return 0
    payload = json.dumps(result, ensure_ascii=False)
    ts = now()
    n = 0
    for r in rows:
        db.execute(
            "UPDATE lottery_prediction_ledger SET settled_at=?, result_json=?"
            " WHERE id=? AND settled_at IS NULL",
            (ts, payload, int(r["id"])))
        n += 1
    return n


def list_ledger(game: str = "", target_issue: str = "",
                algorithm: str = "", limit: int = 50
                ) -> list[dict[str, Any]]:
    """★ 查台账（已锁定 / 已结算）。"""
    sql = ("SELECT * FROM lottery_prediction_ledger WHERE 1=1")
    params: list[Any] = []
    if game:
        sql += " AND game=?"
        params.append(game)
    if target_issue:
        sql += " AND target_issue=?"
        params.append(target_issue)
    if algorithm:
        sql += " AND algorithm=?"
        params.append(algorithm)
    sql += " ORDER BY target_issue DESC, id DESC LIMIT ?"
    params.append(int(limit))
    out = []
    for r in db.query(sql, tuple(params)):
        d = dict(r)
        for k in ("params_json", "tickets_json", "result_json"):
            v = d.get(k)
            if isinstance(v, str) and v:
                try:
                    d[k.replace("_json", "")] = json.loads(v)
                except (ValueError, TypeError):
                    pass
        d["settled"] = bool(d.get("settled_at"))
        out.append(d)
    return out


def pending_ledger(game: str = "", limit: int = 50
                   ) -> list[dict[str, Any]]:
    """待结算的台账（等开奖）。"""
    sql = ("SELECT * FROM lottery_prediction_ledger"
           " WHERE settled_at IS NULL")
    params: list[Any] = []
    if game:
        sql += " AND game=?"
        params.append(game)
    sql += " ORDER BY target_issue DESC, id DESC LIMIT ?"
    params.append(int(limit))
    out = []
    for r in db.query(sql, tuple(params)):
        d = dict(r)
        for k in ("params_json", "tickets_json", "result_json"):
            v = d.get(k)
            if isinstance(v, str) and v:
                try:
                    d[k.replace("_json", "")] = json.loads(v)
                except (ValueError, TypeError):
                    pass
        d["settled"] = False
        out.append(d)
    return out


# ================================================================
# 玄学映射
# ================================================================

def list_mystic_map(scope: str = "") -> list[dict[str, Any]]:
    sql = "SELECT * FROM lottery_mystic_map WHERE 1=1"
    params: list[Any] = []
    if scope:
        sql += " AND scope=?"
        params.append(scope)
    sql += " ORDER BY scope, number"
    return [dict(r) for r in db.query(sql, tuple(params))]


def upsert_mystic_map(data: dict[str, Any]) -> int:
    number = int(data.get("number") or 0)
    scope = str(data.get("scope") or "universal")
    payload = {
        "number": number,
        "scope": scope,
        "wuxing": str(data.get("wuxing") or ""),
        "yin_yang": str(data.get("yin_yang") or ""),
        "gan": str(data.get("gan") or ""),
        "zhi": str(data.get("zhi") or ""),
        "bagua": str(data.get("bagua") or ""),
        "hou_tian": int(data.get("hou_tian") or 0),
        "xian_tian": int(data.get("xian_tian") or 0),
        "gua_name": str(data.get("gua_name") or ""),
        "gua_judge": str(data.get("gua_judge") or ""),
        "gua_advice": str(data.get("gua_advice") or ""),
        "weight": float(data.get("weight") or 1.0),
        "note": str(data.get("note") or ""),
    }
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(
        f"INSERT INTO lottery_mystic_map ({cols}) VALUES ({marks})"
        f" ON CONFLICT(number, scope) DO UPDATE SET"
        f" {', '.join(f'{k}=excluded.{k}' for k in payload if k not in ('number', 'scope'))}",
        tuple(payload.values()))
    row = db.query_one(
        "SELECT id FROM lottery_mystic_map WHERE number=? AND scope=?",
        (number, scope))
    return int(row["id"]) if row else 0


# ================================================================
# 抓取日志
# ================================================================

def add_fetch_log(game: str, ok: bool, rows: int, source: str, url: str,
                  message: str = "", elapsed_ms: int = 0) -> int:
    db.execute(
        "INSERT INTO lottery_fetch_log (game, ok, rows, source, url, message,"
        " elapsed_ms, created_at) VALUES (?,?,?,?,?,?,?,?)",
        (game, 1 if ok else 0, int(rows), source, url, message,
         int(elapsed_ms), now()))
    row = db.query_one("SELECT id FROM lottery_fetch_log ORDER BY id DESC LIMIT 1")
    return int(row["id"]) if row else 0


def list_fetch_log(game: str = "", limit: int = 20) -> list[dict[str, Any]]:
    sql = "SELECT * FROM lottery_fetch_log WHERE 1=1"
    params: list[Any] = []
    if game:
        sql += " AND game=?"
        params.append(game)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(int(limit))
    return [dict(r) for r in db.query(sql, tuple(params))]


# ================================================================
# ★ 历史归档（2026-12-05 新增）
# ================================================================
#
# **为什么要归档表而不是直接用 lottery_draws**
# ------------------------------------------------
# ``lottery_draws`` 是**运行态**：引擎读它，种子数据会写它，
# 抓取会覆盖它的 source 字段。它只有 200 多期 —— 因为它只装
# "引擎当前需要的窗口"。
#
# ``lottery_draws_archive`` 是**底稿**：只增不删，
# 永远保留「这一期当时是从哪个源抓的、原始号码是什么」。
# 用户要「把历史的数据都沉淀回来，用做数据库」—— 这张表就是那个数据库。
#
# 两张表**不互斥**：回填时同��写入，保证引擎随时能用上新数据。


def upsert_archive(game: str, issue: str, draw_date: str,
                   numbers: list[int], zones: dict[str, list[int]] | None = None,
                   pool: float = 0.0, sales: float = 0.0,
                   source: str = "", source_url: str = "") -> int:
    """写入/更新一条历史归档。

    与 ``upsert_draw`` 同样的 ON CONFLICT 语义 —— 重复回填同一期
    应该是**更新**（比如换了源、拿到了更全的奖级数据），而不是报错。
    """
    now_ = now()
    nums = [int(n) for n in (numbers or [])]
    zones = zones or {}
    db.execute(
        "INSERT INTO lottery_draws_archive"
        " (game, issue, draw_date, numbers, zones, pool, sales, source,"
        "  source_url, fetched_at, created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?)"
        " ON CONFLICT(game, issue) DO UPDATE SET"
        "  draw_date=excluded.draw_date, numbers=excluded.numbers,"
        "  zones=excluded.zones, pool=excluded.pool, sales=excluded.sales,"
        "  source=excluded.source, source_url=excluded.source_url,"
        "  fetched_at=excluded.fetched_at",
        (game, issue, draw_date, json.dumps(nums),
         json.dumps(zones, ensure_ascii=False),
         float(pool or 0), float(sales or 0),
         source, source_url, now_, now_))
    row = db.query_one(
        "SELECT id FROM lottery_draws_archive WHERE game=? AND issue=?",
        (game, issue))
    return int(row["id"]) if row else 0


def count_archive(game: str = "") -> int:
    """归档表里的期数。"""
    if game:
        row = db.query_one(
            "SELECT COUNT(*) c FROM lottery_draws_archive WHERE game=?", (game,))
    else:
        row = db.query_one("SELECT COUNT(*) c FROM lottery_draws_archive")
    return int(row["c"]) if row else 0


def archive_source_breakdown(game: str = "") -> list[dict[str, Any]]:
    """归档数据的来源分布 —— 回答「这批数据是谁给的」。"""
    if game:
        rows = db.query(
            "SELECT source, COUNT(*) c FROM lottery_draws_archive WHERE game=?"
            " GROUP BY source ORDER BY c DESC", (game,))
    else:
        rows = db.query(
            "SELECT source, COUNT(*) c FROM lottery_draws_archive"
            " GROUP BY source ORDER BY c DESC")
    return [{"source": r["source"], "count": int(r["c"])} for r in rows]


def archive_bounds(game: str) -> dict[str, Any]:
    """归档的期号/日期边界 —— 用来判断「还想往前抓多少」。"""
    row = db.query_one(
        "SELECT MIN(issue) oldest_issue, MAX(issue) newest_issue,"
        " MIN(draw_date) oldest_date, MAX(draw_date) newest_date"
        " FROM lottery_draws_archive WHERE game=?", (game,))
    if not row:
        return {"oldest_issue": "", "newest_issue": "",
                "oldest_date": "", "newest_date": "", "count": 0}
    return {
        "oldest_issue": str(row["oldest_issue"] or ""),
        "newest_issue": str(row["newest_issue"] or ""),
        "oldest_date": str(row["oldest_date"] or ""),
        "newest_date": str(row["newest_date"] or ""),
        "count": count_archive(game),
    }


def list_archive(game: str = "", limit: int = 200, offset: int = 0,
                 order: str = "desc") -> list[dict[str, Any]]:
    """列归档开奖（期号排序）。``order`` = asc/desc。"""
    sql = "SELECT * FROM lottery_draws_archive WHERE 1=1"
    params: list[Any] = []
    if game:
        sql += " AND game=?"
        params.append(game)
    sql += " ORDER BY issue %s, id %s LIMIT ? OFFSET ?" % (
        "ASC" if order == "asc" else "DESC",
        "ASC" if order == "asc" else "DESC")
    params.append(int(limit))
    params.append(int(offset))
    return [_row(r) for r in db.query(sql, tuple(params))]


def get_archive(game: str, issue: str) -> dict[str, Any] | None:
    rows = db.query(
        "SELECT * FROM lottery_draws_archive WHERE game=? AND issue=?",
        (game, issue))
    return _row(rows[0]) if rows else None


# ================================================================
# ★ 玩法中奖结算（2026-12-05 新增）
# ================================================================


def upsert_settlement(game: str, issue: str, play_type: str,
                      tier: str = "", hit_count: int | None = None,
                      prize_amount: int | None = None,
                      stake_count: int | None = None,
                      total_prize: int | None = None,
                      probability: float = 0.0, source: str = "",
                      note: str = "") -> int:
    """写入一条「某期某玩法/奖级」的中奖情况。

    ``UNIQUE(game, issue, play_type)`` —— 同一期同一玩法只留一条，
    重复抓取时用新数据覆盖（源可能补齐了注数）。
    """
    now_ = now()
    db.execute(
        "INSERT INTO lottery_settlements"
        " (game, issue, play_type, tier, hit_count, prize_amount,"
        "  stake_count, total_prize, probability, source, note, created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)"
        " ON CONFLICT(game, issue, play_type) DO UPDATE SET"
        "  tier=excluded.tier, hit_count=excluded.hit_count,"
        "  prize_amount=excluded.prize_amount,"
        "  stake_count=excluded.stake_count,"
        "  total_prize=excluded.total_prize,"
        "  probability=excluded.probability, source=excluded.source,"
        "  note=excluded.note",
        (game, issue, play_type, tier or "",
         None if hit_count is None else int(hit_count),
         None if prize_amount is None else int(prize_amount),
         None if stake_count is None else int(stake_count),
         None if total_prize is None else int(total_prize),
         float(probability or 0.0), source, note, now_))
    row = db.query_one(
        "SELECT id FROM lottery_settlements"
        " WHERE game=? AND issue=? AND play_type=?",
        (game, issue, play_type))
    return int(row["id"]) if row else 0


def count_settlements(game: str = "") -> int:
    if game:
        row = db.query_one(
            "SELECT COUNT(*) c FROM lottery_settlements WHERE game=?", (game,))
    else:
        row = db.query_one("SELECT COUNT(*) c FROM lottery_settlements")
    return int(row["c"]) if row else 0


def list_settlements(game: str = "", issue: str = "",
                     play_type: str = "", limit: int = 100,
                     offset: int = 0) -> list[dict[str, Any]]:
    """查中奖结算记录。"""
    sql = "SELECT * FROM lottery_settlements WHERE 1=1"
    params: list[Any] = []
    if game:
        sql += " AND game=?"
        params.append(game)
    if issue:
        sql += " AND issue=?"
        params.append(issue)
    if play_type:
        sql += " AND play_type=?"
        params.append(play_type)
    sql += " ORDER BY issue DESC, id ASC LIMIT ? OFFSET ?"
    params.append(int(limit))
    params.append(int(offset))
    return [dict(r) for r in db.query(sql, tuple(params))]


def settlement_play_type_breakdown(game: str) -> list[dict[str, Any]]:
    """每种玩法/奖级沉淀了多少期 —— 回答「玩法覆盖度」。"""
    if game:
        rows = db.query(
            "SELECT play_type, COUNT(*) c FROM lottery_settlements WHERE game=?"
            " GROUP BY play_type ORDER BY c DESC", (game,))
    else:
        rows = db.query(
            "SELECT play_type, COUNT(*) c FROM lottery_settlements"
            " GROUP BY play_type ORDER BY c DESC")
    return [{"play_type": r["play_type"], "count": int(r["c"])} for r in rows]


# ================================================================
# ★ 抓取进度（断点续抓）
# ================================================================


def get_fetch_state(game: str) -> dict[str, Any]:
    """取某彩种的抓取进度（没有就返回一个空的）。"""
    row = db.query_one("SELECT * FROM lottery_fetch_state WHERE game=?",
                       (game,))
    if not row:
        return {"game": game, "last_issue": "", "last_fetched_at": "",
                "total_fetched": 0, "status": "idle", "last_error": "",
                "updated_at": ""}
    return dict(row)


def upsert_fetch_state(game: str, last_issue: str = "",
                       total_fetched: int | None = None,
                       status: str = "", last_error: str = "") -> None:
    """更新抓取进度。

    ``last_issue`` / ``total_fetched`` 传 None 表示**不覆盖**原值
    （增量更新语义）。
    """
    cur = get_fetch_state(game)
    li = last_issue if last_issue else cur.get("last_issue", "")
    tf = cur.get("total_fetched", 0) if total_fetched is None else int(total_fetched)
    st = status or cur.get("status", "idle")
    le = last_error if last_error else ("" if status in ("ok", "idle")
                                        else cur.get("last_error", ""))
    db.execute(
        "INSERT INTO lottery_fetch_state"
        " (game, last_issue, last_fetched_at, total_fetched, status,"
        "  last_error, updated_at)"
        " VALUES (?,?,?,?,?,?,?)"
        " ON CONFLICT(game) DO UPDATE SET"
        "  last_issue=excluded.last_issue,"
        "  last_fetched_at=excluded.last_fetched_at,"
        "  total_fetched=excluded.total_fetched,"
        "  status=excluded.status, last_error=excluded.last_error,"
        "  updated_at=excluded.updated_at",
        (game, li or "", now(), int(tf or 0), st, le or "", now()))


def list_fetch_states() -> list[dict[str, Any]]:
    rows = db.query("SELECT * FROM lottery_fetch_state ORDER BY game")
    return [dict(r) for r in rows]


# ================================================================
# ★ 抓取失败明细（单期失败不中断整批，失败留痕）
# ================================================================


def add_fetch_failure(game: str, issue: str, source: str = "",
                      reason: str = "", attempts: int = 0) -> int:
    db.execute(
        "INSERT INTO lottery_fetch_failures"
        " (game, issue, source, reason, attempts, created_at)"
        " VALUES (?,?,?,?,?,?)"
        " ON CONFLICT(game, issue, source) DO UPDATE SET"
        "  reason=excluded.reason, attempts=excluded.attempts,"
        "  created_at=excluded.created_at",
        (game, issue, source or "", reason or "", int(attempts or 0), now()))
    row = db.query_one(
        "SELECT id FROM lottery_fetch_failures"
        " WHERE game=? AND issue=? AND source=?",
        (game, issue, source or ""))
    return int(row["id"]) if row else 0


def clear_fetch_failure(game: str, issue: str, source: str = "") -> None:
    """某期抓成功了 → 把之前的失败记录清掉（重试后成功的路径）。"""
    db.execute(
        "DELETE FROM lottery_fetch_failures WHERE game=? AND issue=?"
        " AND source=?", (game, issue, source or ""))


def list_fetch_failures(game: str = "", limit: int = 100) -> list[dict[str, Any]]:
    sql = "SELECT * FROM lottery_fetch_failures WHERE 1=1"
    params: list[Any] = []
    if game:
        sql += " AND game=?"
        params.append(game)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(int(limit))
    return [dict(r) for r in db.query(sql, tuple(params))]


def count_fetch_failures(game: str = "") -> int:
    if game:
        row = db.query_one(
            "SELECT COUNT(*) c FROM lottery_fetch_failures WHERE game=?", (game,))
    else:
        row = db.query_one("SELECT COUNT(*) c FROM lottery_fetch_failures")
    return int(row["c"]) if row else 0


# ================================================================
# ★ 开票复盘（2026-12-06）
# ================================================================
#
# 复盘 = 「上次测算」与「实际开奖」的逐项比对快照。
# 落库是为了**可复核**：任何一条复盘都能回看当时依据了什么。

def save_review(game: str, issue: str, prediction_id: int = 0,
                algorithm: str = "", method: str = "",
                predicted: dict[str, Any] | None = None,
                actual: dict[str, Any] | None = None,
                hit: dict[str, Any] | None = None,
                accuracy: dict[str, Any] | None = None,
                features: dict[str, Any] | None = None,
                feature_delta: dict[str, Any] | None = None,
                attribution: dict[str, Any] | None = None,
                summary: dict[str, Any] | None = None,
                confidence: float = 0.0, disclaimer: str = "") -> int:
    """写入一条复盘（幂等：同 game+issue+algorithm 覆盖更新）。"""
    now_ = now()
    # ★ features 与 feature_delta 合并存进 features_json
    #   （表里只有 features_json 一列；差值单独放 _delta 键里）
    feat_blob = dict(features or {})
    if feature_delta:
        feat_blob["_delta"] = feature_delta
    db.execute(
        "INSERT INTO lottery_reviews (game, issue, prediction_id, algorithm,"
        " method, predicted_json, actual_json, hit_json, accuracy_json,"
        " features_json, attribution_json, summary_json, confidence,"
        " disclaimer, created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
        " ON CONFLICT(game, issue, algorithm) DO UPDATE SET"
        "  prediction_id=excluded.prediction_id, method=excluded.method,"
        "  predicted_json=excluded.predicted_json,"
        "  actual_json=excluded.actual_json, hit_json=excluded.hit_json,"
        "  accuracy_json=excluded.accuracy_json,"
        "  features_json=excluded.features_json,"
        "  attribution_json=excluded.attribution_json,"
        "  summary_json=excluded.summary_json,"
        "  confidence=excluded.confidence, disclaimer=excluded.disclaimer",
        (game, issue, int(prediction_id or 0), algorithm or "", method or "",
         json.dumps(predicted or {}, ensure_ascii=False),
         json.dumps(actual or {}, ensure_ascii=False),
         json.dumps(hit or {}, ensure_ascii=False),
         json.dumps(accuracy or {}, ensure_ascii=False),
         json.dumps(feat_blob, ensure_ascii=False),
         json.dumps(attribution or {}, ensure_ascii=False),
         json.dumps(summary or {}, ensure_ascii=False),
         float(confidence or 0.0), disclaimer or "", now_))
    row = db.query_one("SELECT id FROM lottery_reviews WHERE game=? AND issue=?"
                       " AND algorithm=?", (game, issue, algorithm or ""))
    return int(row["id"]) if row else 0


def list_reviews(game: str = "", limit: int = 50) -> list[dict[str, Any]]:
    sql = "SELECT * FROM lottery_reviews WHERE 1=1"
    params: list[Any] = []
    if game:
        sql += " AND game=?"
        params.append(game)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(int(limit))
    out: list[dict[str, Any]] = []
    for r in db.query(sql, tuple(params)):
        d = dict(r)
        for k in ("predicted_json", "actual_json", "hit_json", "accuracy_json",
                  "features_json", "attribution_json", "summary_json"):
            d[k.replace("_json", "")] = _jload(d.get(k), {})
        out.append(d)
    return out


def get_review(game: str, issue: str) -> dict[str, Any] | None:
    rows = list_reviews(game, limit=200)
    for r in rows:
        if str(r.get("issue")) == issue:
            return r
    return None


def count_reviews(game: str = "") -> int:
    if game:
        row = db.query_one("SELECT COUNT(*) c FROM lottery_reviews WHERE game=?",
                           (game,))
    else:
        row = db.query_one("SELECT COUNT(*) c FROM lottery_reviews")
    return int(row["c"]) if row else 0


# ================================================================
# ★ 算法建议 + 审批流（2026-12-06）
# ================================================================

def add_suggestion(game: str, title: str, kind: str = "algorithm_logic",
                   change: dict[str, Any] | None = None,
                   evidence: dict[str, Any] | None = None,
                   risk_text: str = "", disclaimer: str = "",
                   review_id: int = 0, source: str = "ai") -> int:
    """★ 新增一条**待审**建议（**不自动生效**）。"""
    db.execute(
        "INSERT INTO lottery_algorithm_suggestions (game, title, kind,"
        " change_json, evidence_json, risk_text, disclaimer, status,"
        " review_id, source, created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (game or "", title or "", kind or "algorithm_logic",
         json.dumps(change or {}, ensure_ascii=False),
         json.dumps(evidence or {}, ensure_ascii=False),
         risk_text or "", disclaimer or "", "pending",
         int(review_id or 0), source or "ai", now()))
    row = db.query_one("SELECT id FROM lottery_algorithm_suggestions"
                       " ORDER BY id DESC LIMIT 1")
    return int(row["id"]) if row else 0


def list_suggestions(game: str = "", status: str = "", limit: int = 50
                     ) -> list[dict[str, Any]]:
    sql = "SELECT * FROM lottery_algorithm_suggestions WHERE 1=1"
    params: list[Any] = []
    if game:
        sql += " AND (game=? OR game='')"
        params.append(game)
    if status:
        sql += " AND status=?"
        params.append(status)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(int(limit))
    out: list[dict[str, Any]] = []
    for r in db.query(sql, tuple(params)):
        d = dict(r)
        d["change"] = _jload(d.get("change_json"), {})
        d["evidence"] = _jload(d.get("evidence_json"), {})
        out.append(d)
    return out


def get_suggestion(sid: int) -> dict[str, Any] | None:
    row = db.query_one("SELECT * FROM lottery_algorithm_suggestions WHERE id=?",
                       (int(sid),))
    if not row:
        return None
    d = dict(row)
    d["change"] = _jload(d.get("change_json"), {})
    d["evidence"] = _jload(d.get("evidence_json"), {})
    return d


def decide_suggestion(sid: int, decision: str, reason: str = "",
                      decided_by: str = "ui") -> dict[str, Any]:
    """★ 审批：同意 / 拒绝。

    同意 → 写入算法库（lottery_algorithm_rules），并让引擎用上。
    拒绝 → 记录拒绝原因，不写算法库。
    """
    sug = get_suggestion(sid)
    if not sug:
        raise ValueError(f"建议 {sid} 不存在")
    if sug.get("status") != "pending":
        raise ValueError(f"建议 {sid} 已处理过（当前状态 {sug.get('status')}）")
    decision = decision if decision in ("approved", "rejected") else "rejected"

    rule_id = 0
    if decision == "approved":
        rule_id = add_rule(
            game=str(sug.get("game") or ""),
            title=str(sug.get("title") or ""),
            kind=str(sug.get("kind") or "algorithm_logic"),
            rule=_jload(sug.get("change_json"), {}),
            source=str(sug.get("source") or "ai"),
            source_suggestion_id=int(sid),
            source_review_id=int(sug.get("review_id") or 0),
            disclaimer=str(sug.get("disclaimer") or ""),
        )
    db.execute(
        "UPDATE lottery_algorithm_suggestions SET status=?, decided_at=?,"
        " decided_by=?, reject_reason=?, rule_id=? WHERE id=?",
        (decision, now(), decided_by or "ui", reason or "", rule_id, int(sid)))
    db.execute(
        "INSERT INTO lottery_rule_decisions (suggestion_id, game, title,"
        " decision, reason, rule_id, decided_by, created_at)"
        " VALUES (?,?,?,?,?,?,?,?)",
        (int(sid), str(sug.get("game") or ""), str(sug.get("title") or ""),
         decision, reason or "", rule_id, decided_by or "ui", now()))
    return {
        "ok": True,
        "suggestion_id": int(sid),
        "decision": decision,
        "reason": reason or "",
        "rule_id": rule_id,
        "suggestion": get_suggestion(sid),
    }


def add_rule(game: str, title: str, kind: str = "algorithm_logic",
             rule: dict[str, Any] | None = None, source: str = "ai",
             source_suggestion_id: int = 0, source_review_id: int = 0,
             disclaimer: str = "") -> int:
    """★ 写入算法库（版本化）。

    版本号按同一 (game, kind) 已有规则数递增：v1.0 / v1.1 / …
    """
    row = db.query_one(
        "SELECT COUNT(*) c FROM lottery_algorithm_rules WHERE game=? AND kind=?",
        (game or "", kind or ""))
    n = int(row["c"]) if row else 0
    version = f"v1.{n}"
    now_ = now()
    db.execute(
        "INSERT INTO lottery_algorithm_rules (game, title, kind, version,"
        " rule_json, source, source_suggestion_id, source_review_id,"
        " disclaimer, enabled, effective_from, created_at, updated_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (game or "", title or "", kind or "algorithm_logic", version,
         json.dumps(rule or {}, ensure_ascii=False), source or "ai",
         int(source_suggestion_id or 0), int(source_review_id or 0),
         disclaimer or "", 1, now_, now_, now_))
    r = db.query_one("SELECT id FROM lottery_algorithm_rules ORDER BY id DESC"
                     " LIMIT 1")
    return int(r["id"]) if r else 0


def list_rules(game: str = "", enabled_only: bool = False,
                limit: int = 50) -> list[dict[str, Any]]:
    sql = "SELECT * FROM lottery_algorithm_rules WHERE 1=1"
    params: list[Any] = []
    if game:
        sql += " AND (game=? OR game='')"
        params.append(game)
    if enabled_only:
        sql += " AND enabled=1"
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(int(limit))
    out: list[dict[str, Any]] = []
    for r in db.query(sql, tuple(params)):
        d = dict(r)
        d["rule"] = _jload(d.get("rule_json"), {})
        out.append(d)
    return out


def get_active_rules(game: str) -> list[dict[str, Any]]:
    """★ 引擎用的规则：同 (game|通用) 取**最新启用**的一条 per kind。"""
    rules = list_rules(game, enabled_only=True, limit=100)
    best: dict[str, dict[str, Any]] = {}
    for r in rules:
        k = str(r.get("kind") or "algorithm_logic")
        cur = best.get(k)
        if cur is None or str(r.get("effective_from") or "") > str(
                cur.get("effective_from") or ""):
            best[k] = r
    return list(best.values())


def set_rule_enabled(rule_id: int, enabled: bool) -> bool:
    db.execute("UPDATE lottery_algorithm_rules SET enabled=?, updated_at=?"
               " WHERE id=?", (1 if enabled else 0, now(), int(rule_id)))
    return True


def list_decisions(limit: int = 50) -> list[dict[str, Any]]:
    return [dict(r) for r in db.query(
        "SELECT * FROM lottery_rule_decisions ORDER BY id DESC LIMIT ?",
        (int(limit),))]


def _jload(v: Any, default: Any) -> Any:
    """本地 JSON 解包（避免依赖 store._row 的字段白名单）。"""
    if isinstance(v, str):
        try:
            return json.loads(v)
        except (ValueError, TypeError):
            return default
    return v if v is not None else default
