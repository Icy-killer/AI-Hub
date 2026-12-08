"""家庭理财系统 · 数据存取层。

统一库 ``data/hub.db``，表前缀 ``finance_``。
"""
from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any

from hub import db

# ================================================================
# 通用
# ================================================================


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def this_month() -> str:
    return date.today().strftime("%Y-%m")


def _as_bool(v: Any) -> bool:
    """把各种形态的真假值转成 bool。

    ★ 2026-12-02 修 bug：前端表单的 select 传的是**字符串**，
      `<select><option value="0">` → JSON 里是 "0"，
      而 Python 里 "0" 是**非空字符串 → truthy**，
      于是 `1 if payload.get("is_stable") else 0` 把 "0" 存成了 1
      （用户选「浮动收入」，存进去变成「稳定收入」）。

      这不是前端的问题 —— 后端本来就不该假设收到的值是 int。
    """
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v != 0
    if isinstance(v, str):
        return v.strip().lower() not in ("", "0", "false", "no", "off", "none")
    return bool(v)


def _row(r: Any) -> dict[str, Any]:
    d = dict(r)
    for k in ("is_stable", "is_fixed", "is_necessary", "is_auto",
              "is_primary", "accepted"):
        if k in d:
            d[k] = bool(d.get(k))
    if "data" in d and isinstance(d["data"], str):
        try:
            d["data"] = json.loads(d["data"])
        except (ValueError, TypeError):
            d["data"] = {}
    return d


# ================================================================
# 家庭成员
# ================================================================
MEMBER_FIELDS = ("name", "relation", "birthday", "phone", "note",
                 "monthly_free", "savings_ratio", "is_primary", "status")


def list_members(active_only: bool = True) -> list[dict[str, Any]]:
    sql = "SELECT * FROM finance_members"
    if active_only:
        # 空 status 视为 active（历史数据兜底）
        sql += " WHERE status='active' OR status IS NULL OR status=''"
    sql += " ORDER BY is_primary DESC, id"
    return [_row(r) for r in db.query(sql)]


def get_member(mid: int) -> dict[str, Any] | None:
    rows = db.query("SELECT * FROM finance_members WHERE id=?", (mid,))
    return _row(rows[0]) if rows else None


def upsert_member(data: dict[str, Any]) -> int:
    now_ = now()
    name = str(data.get("name") or "").strip()
    if not name:
        raise ValueError("姓名不能为空")
    rows = db.query("SELECT id FROM finance_members WHERE name=?", (name,))
    payload = {k: data.get(k, "") for k in MEMBER_FIELDS}
    payload["name"] = name
    payload["monthly_free"] = float(payload.get("monthly_free") or 0)
    payload["savings_ratio"] = float(payload.get("savings_ratio") or 0)
    payload["is_primary"] = 1 if _as_bool(payload.get("is_primary")) else 0
    # status 兜底：空串会写进库，导致 status='active' 查不出来
    if not str(payload.get("status") or "").strip():
        payload["status"] = "active"
    if rows:
        mid = int(rows[0]["id"])
        sets = ", ".join(f"{k}=?" for k in payload)
        db.execute(f"UPDATE finance_members SET {sets}, updated_at=? WHERE id=?",
                   (*payload.values(), now_, mid))
        return mid
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(f"INSERT INTO finance_members ({cols}, created_at, updated_at)"
               f" VALUES ({marks}, ?, ?)",
               (*payload.values(), now_, now_))
    row = db.query_one("SELECT id FROM finance_members WHERE name=?", (name,))
    return int(row["id"])


def delete_member(mid: int) -> None:
    db.execute("DELETE FROM finance_members WHERE id=?", (mid,))


# ================================================================
# 收入
# ================================================================
INCOME_FIELDS = ("month", "member_id", "source", "amount",
                 "is_stable", "note")


def list_income(month: str = "") -> list[dict[str, Any]]:
    if month:
        rows = db.query("SELECT * FROM finance_income WHERE month=?"
                        " ORDER BY is_stable DESC, amount DESC", (month,))
    else:
        rows = db.query("SELECT * FROM finance_income ORDER BY month DESC, amount DESC")
    return [_row(r) for r in rows]


def add_income(data: dict[str, Any]) -> int:
    now_ = now()
    payload = {k: data.get(k, "") for k in INCOME_FIELDS}
    payload["month"] = payload.get("month") or this_month()
    payload["amount"] = float(payload.get("amount") or 0)
    payload["is_stable"] = 1 if _as_bool(payload.get("is_stable")) else 0
    # member_id 为空 → NULL（外键约束不接受空串）
    if not payload.get("member_id"):
        payload["member_id"] = None
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(f"INSERT INTO finance_income ({cols}, created_at, updated_at)"
               f" VALUES ({marks}, ?, ?)", (*payload.values(), now_, now_))
    row = db.query_one("SELECT id FROM finance_income ORDER BY id DESC LIMIT 1")
    return int(row["id"])


def delete_income(iid: int) -> None:
    db.execute("DELETE FROM finance_income WHERE id=?", (iid,))


# ================================================================
# 支出
# ================================================================
EXPENSE_FIELDS = ("month", "member_id", "category", "item", "amount",
                  "is_fixed", "is_necessary", "note")


def list_expense(month: str = "", category: str = "") -> list[dict[str, Any]]:
    sql = "SELECT * FROM finance_expense WHERE 1=1"
    params: list[Any] = []
    if month:
        sql += " AND month=?"
        params.append(month)
    if category:
        sql += " AND category=?"
        params.append(category)
    sql += " ORDER BY amount DESC, id DESC"
    return [_row(r) for r in db.query(sql, tuple(params))]


def add_expense(data: dict[str, Any]) -> int:
    now_ = now()
    payload = {k: data.get(k, "") for k in EXPENSE_FIELDS}
    payload["month"] = payload.get("month") or this_month()
    payload["category"] = payload.get("category") or "其他"
    payload["amount"] = float(payload.get("amount") or 0)
    payload["is_fixed"] = 1 if _as_bool(payload.get("is_fixed")) else 0
    payload["is_necessary"] = 1 if payload.get("is_necessary", True) else 0
    if not payload.get("member_id"):
        payload["member_id"] = None
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(f"INSERT INTO finance_expense ({cols}, created_at, updated_at)"
               f" VALUES ({marks}, ?, ?)", (*payload.values(), now_, now_))
    row = db.query_one("SELECT id FROM finance_expense ORDER BY id DESC LIMIT 1")
    return int(row["id"])


def delete_expense(eid: int) -> None:
    db.execute("DELETE FROM finance_expense WHERE id=?", (eid,))


# ================================================================
# 预算
# ================================================================
BUDGET_FIELDS = ("month", "category", "member_id", "amount",
                 "is_auto", "rule_name", "note")


def list_budget(month: str = "") -> list[dict[str, Any]]:
    if month:
        rows = db.query("SELECT * FROM finance_budget WHERE month=? ORDER BY id",
                        (month,))
    else:
        rows = db.query("SELECT * FROM finance_budget ORDER BY month DESC, id")
    return [_row(r) for r in rows]


def upsert_budget(data: dict[str, Any]) -> int:
    now_ = now()
    month = str(data.get("month") or this_month())
    category = str(data.get("category") or "")
    member_id = data.get("member_id") or 0
    payload = {k: data.get(k, "") for k in BUDGET_FIELDS}
    payload["month"] = month
    payload["category"] = category
    payload["member_id"] = member_id
    payload["amount"] = float(payload.get("amount") or 0)
    payload["is_auto"] = 1 if _as_bool(payload.get("is_auto")) else 0
    if not payload.get("member_id"):
        payload["member_id"] = None
    rows = db.query("SELECT id FROM finance_budget WHERE month=? AND category=?"
                    " AND (member_id=? OR member_id IS NULL)",
                    (month, category, member_id))
    if rows:
        bid = int(rows[0]["id"])
        sets = ", ".join(f"{k}=?" for k in payload)
        db.execute(f"UPDATE finance_budget SET {sets}, updated_at=? WHERE id=?",
                   (*payload.values(), now_, bid))
        return bid
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(f"INSERT INTO finance_budget ({cols}, created_at, updated_at)"
               f" VALUES ({marks}, ?, ?)", (*payload.values(), now_, now_))
    row = db.query_one("SELECT id FROM finance_budget WHERE month=? AND category=?"
                       " AND (member_id=? OR member_id IS NULL)",
                       (month, category, member_id))
    return int(row["id"])


def delete_budget(bid: int) -> None:
    db.execute("DELETE FROM finance_budget WHERE id=?", (bid,))


# ================================================================
# 资产
# ================================================================
ASSET_FIELDS = ("category", "name", "amount", "currency", "fx_rate",
                 "cost_basis", "daily_change", "note", "source")


def list_assets() -> list[dict[str, Any]]:
    return [_row(r) for r in db.query(
        "SELECT * FROM finance_asset ORDER BY category, amount DESC")]


def upsert_asset(data: dict[str, Any]) -> int:
    now_ = now()
    payload = {k: data.get(k, "") for k in ASSET_FIELDS}
    payload["category"] = str(payload.get("category") or "现金")
    payload["amount"] = float(payload.get("amount") or 0)
    payload["fx_rate"] = float(payload.get("fx_rate") or 1.0)
    payload["cost_basis"] = float(payload.get("cost_basis") or 0)
    payload["daily_change"] = float(payload.get("daily_change") or 0)
    name = str(payload.get("name") or "")
    rows = db.query("SELECT id FROM finance_asset WHERE category=? AND name=?",
                    (payload["category"], name))
    if rows:
        aid = int(rows[0]["id"])
        sets = ", ".join(f"{k}=?" for k in payload)
        db.execute(f"UPDATE finance_asset SET {sets}, updated_at=? WHERE id=?",
                   (*payload.values(), now_, aid))
        return aid
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(f"INSERT INTO finance_asset ({cols}, created_at, updated_at)"
               f" VALUES ({marks}, ?, ?)", (*payload.values(), now_, now_))
    row = db.query_one("SELECT id FROM finance_asset WHERE category=? AND name=?",
                       (payload["category"], name))
    return int(row["id"])


def delete_asset(aid: int) -> None:
    db.execute("DELETE FROM finance_asset WHERE id=?", (aid,))


def total_assets() -> float:
    r = db.query_one("SELECT COALESCE(SUM(amount*fx_rate),0) t FROM finance_asset")
    return float(r["t"] or 0)


# ================================================================
# 配置
# ================================================================
def list_allocation(month: str = "") -> list[dict[str, Any]]:
    m = month or this_month()
    rows = db.query("SELECT * FROM finance_allocation WHERE month=? ORDER BY id",
                    (m,))
    return [_row(r) for r in rows]


def upsert_allocation(month: str, rows: list[dict[str, Any]]) -> None:
    now_ = now()
    for r in rows:
        payload = {
            "month": month,
            "category": r.get("category", ""),
            "target_pct": float(r.get("target_pct") or 0),
            "current_pct": float(r.get("current_pct") or 0),
            "target_amount": float(r.get("target_amount") or 0),
            "current_amount": float(r.get("current_amount") or 0),
            "drift": float(r.get("drift") or 0),
            "action": r.get("action", ""),
            "reason": r.get("reason", ""),
        }
        old = db.query_one("SELECT id FROM finance_allocation WHERE month=?"
                           " AND category=?", (month, payload["category"]))
        if old:
            sets = ", ".join(f"{k}=?" for k in payload)
            db.execute(f"UPDATE finance_allocation SET {sets}, updated_at=?"
                       " WHERE id=?", (*payload.values(), now_, int(old["id"])))
        else:
            cols = ", ".join(payload)
            marks = ", ".join("?" for _ in payload)
            db.execute(f"INSERT INTO finance_allocation ({cols}, created_at,"
                       f" updated_at) VALUES ({marks}, ?, ?)",
                       (*payload.values(), now_, now_))


# ================================================================
# 绩效
# ================================================================
def list_performance() -> list[dict[str, Any]]:
    return [_row(r) for r in db.query(
        "SELECT * FROM finance_performance ORDER BY month")]


def upsert_performance(month: str, data: dict[str, Any]) -> None:
    now_ = now()
    payload = {
        "month": month,
        "total_value": float(data.get("total_value") or 0),
        "invested": float(data.get("invested") or 0),
        "pnl": float(data.get("pnl") or 0),
        "return_pct": float(data.get("return_pct") or 0),
        "cumulative_return": float(data.get("cumulative_return") or 0),
        "annualized": float(data.get("annualized") or 0),
        "benchmark": float(data.get("benchmark") or 0),
        "note": data.get("note", ""),
    }
    old = db.query_one("SELECT id FROM finance_performance WHERE month=?", (month,))
    if old:
        sets = ", ".join(f"{k}=?" for k in payload)
        db.execute(f"UPDATE finance_performance SET {sets}, updated_at=? WHERE id=?",
                   (*payload.values(), now_, int(old["id"])))
    else:
        cols = ", ".join(payload)
        marks = ", ".join("?" for _ in payload)
        db.execute(f"INSERT INTO finance_performance ({cols}, created_at, updated_at)"
                   f" VALUES ({marks}, ?, ?)", (*payload.values(), now_, now_))


# ================================================================
# 目标
# ================================================================
GOAL_FIELDS = ("name", "kind", "target_amount", "current_amount",
               "target_date", "annual_rate", "status", "note")


def list_goals(status: str = "") -> list[dict[str, Any]]:
    if status:
        rows = db.query("SELECT * FROM finance_goals WHERE status=?", (status,))
    else:
        rows = db.query("SELECT * FROM finance_goals ORDER BY id")
    return [_row(r) for r in rows]


def upsert_goal(data: dict[str, Any]) -> int:
    now_ = now()
    payload = {k: data.get(k, "") for k in GOAL_FIELDS}
    payload["name"] = str(payload.get("name") or "").strip()
    if not payload["name"]:
        raise ValueError("目标名不能为空")
    payload["target_amount"] = float(payload.get("target_amount") or 0)
    payload["current_amount"] = float(payload.get("current_amount") or 0)
    payload["annual_rate"] = float(payload.get("annual_rate") or 0)
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(f"INSERT INTO finance_goals ({cols}, created_at, updated_at)"
               f" VALUES ({marks}, ?, ?)", (*payload.values(), now_, now_))
    row = db.query_one("SELECT id FROM finance_goals ORDER BY id DESC LIMIT 1")
    return int(row["id"])


def delete_goal(gid: int) -> None:
    db.execute("DELETE FROM finance_goals WHERE id=?", (gid,))


# ================================================================
# 沉淀
# ================================================================
def list_savings(month: str = "") -> list[dict[str, Any]]:
    if month:
        rows = db.query("SELECT * FROM finance_savings WHERE month=?", (month,))
    else:
        rows = db.query("SELECT * FROM finance_savings ORDER BY month")
    return [_row(r) for r in rows]


def upsert_savings(month: str, data: dict[str, Any]) -> None:
    now_ = now()
    payload = {
        "month": month,
        "income": float(data.get("income") or 0),
        "expense": float(data.get("expense") or 0),
        "free_allocated": float(data.get("free_allocated") or 0),
        "net_saved": float(data.get("net_saved") or 0),
        "invested": float(data.get("invested") or 0),
    }
    old = db.query_one("SELECT id FROM finance_savings WHERE month=?", (month,))
    if old:
        sets = ", ".join(f"{k}=?" for k in payload)
        db.execute(f"UPDATE finance_savings SET {sets}, updated_at=? WHERE id=?",
                   (*payload.values(), now_, int(old["id"])))
    else:
        cols = ", ".join(payload)
        marks = ", ".join("?" for _ in payload)
        db.execute(f"INSERT INTO finance_savings ({cols}, created_at, updated_at)"
                   f" VALUES ({marks}, ?, ?)", (*payload.values(), now_, now_))


# ================================================================
# AI 建议
# ================================================================
def add_advice(month: str, kind: str, title: str, body: str,
               data: dict[str, Any] | None = None,
               provider: str = "", model: str = "") -> int:
    now_ = now()
    db.execute("INSERT INTO finance_advice (month, kind, title, body, data,"
               " provider, model, created_at) VALUES (?,?,?,?,?,?,?,?)",
               (month, kind, title, body,
                json.dumps(data or {}, ensure_ascii=False), provider, model, now_))
    row = db.query_one("SELECT id FROM finance_advice ORDER BY id DESC LIMIT 1")
    return int(row["id"])


def list_advice(month: str = "", limit: int = 30) -> list[dict[str, Any]]:
    if month:
        rows = db.query("SELECT * FROM finance_advice WHERE month=?"
                        " ORDER BY id DESC LIMIT ?", (month, limit))
    else:
        rows = db.query("SELECT * FROM finance_advice ORDER BY id DESC LIMIT ?",
                        (limit,))
    return [_row(r) for r in rows]


def accept_advice(aid: int, accepted: bool = True) -> None:
    db.execute("UPDATE finance_advice SET accepted=? WHERE id=?",
               (1 if accepted else 0, aid))
