"""健康医疗 · 数据存取层。

统一库 ``data/hub.db``，表前缀 ``health_``。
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
    d = dict(r)
    for k in ("is_active", "needs_human", "accepted"):
        if k in d:
            d[k] = bool(d.get(k))
    for k in ("content", "actions", "evidence", "skills_used", "key_findings"):
        if k in d and isinstance(d.get(k), str) and d[k]:
            try:
                d[k] = json.loads(d[k])
            except (ValueError, TypeError):
                d[k] = [] if k != "evidence" else {}
        elif k in d and d.get(k) is None:
            d[k] = [] if k != "evidence" else {}
    return d


# ================================================================
# 成员
# ================================================================
MEMBER_FIELDS = ("name", "relation", "gender", "birthday", "height_cm",
                 "weight_kg", "blood_type", "allergies", "chronic", "surgeries",
                 "family_history", "meds_current", "lifestyle", "source", "note")


def list_members() -> list[dict[str, Any]]:
    return [_row(r) for r in db.query(
        "SELECT * FROM health_members ORDER BY id")]


def get_member(mid: int) -> dict[str, Any] | None:
    rows = db.query("SELECT * FROM health_members WHERE id=?", (mid,))
    return _row(rows[0]) if rows else None


def upsert_member(data: dict[str, Any]) -> int:
    now_ = now()
    name = str(data.get("name") or "").strip()
    if not name:
        raise ValueError("姓名不能为空")
    payload = {k: data.get(k, "") for k in MEMBER_FIELDS}
    payload["name"] = name
    payload["height_cm"] = float(payload.get("height_cm") or 0)
    payload["weight_kg"] = float(payload.get("weight_kg") or 0)
    rows = db.query("SELECT id FROM health_members WHERE name=?", (name,))
    if rows:
        mid = int(rows[0]["id"])
        sets = ", ".join(f"{k}=?" for k in payload)
        db.execute(f"UPDATE health_members SET {sets}, updated_at=? WHERE id=?",
                   (*payload.values(), now_, mid))
        return mid
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(f"INSERT INTO health_members ({cols}, created_at, updated_at)"
               f" VALUES ({marks}, ?, ?)", (*payload.values(), now_, now_))
    row = db.query_one("SELECT id FROM health_members WHERE name=?", (name,))
    return int(row["id"])


def delete_member(mid: int) -> None:
    """删成员，并清掉所有挂在它下面的记录。

    ★ 2026-12-02：原来只 DELETE health_members 一行。
      库里只有 health_metrics / health_exams / health_medications /
      health_tasks 这几张表建了外键（ON DELETE CASCADE），
      **health_metrics_log / health_meals / health_documents 没建外键** ——
      删成员后这些记录会变成孤儿（member_id 指向一个不存在的人），
      在「连续记录」「饮食记录」「病历资料」里会串到别人身上。

      现在前端有了删除成员入口（DELETE /api/members/{mid}），
      这条路径会真的被走到 —— 必须补齐清理。
    """
    # 先删没有外键级联的表
    for tbl in ("health_metrics_log", "health_meals", "health_documents",
                "health_chats", "health_plans", "health_prescriptions"):
        try:
            db.execute(f"DELETE FROM {tbl} WHERE member_id=?", (mid,))
        except Exception:       # noqa: BLE001 — 表不存在就跳过
            pass
    # 有外键级联的表交给外键处理
    db.execute("DELETE FROM health_members WHERE id=?", (mid,))


# ================================================================
# 指标
# ================================================================
METRIC_FIELDS = ("date", "category", "code", "name", "value", "text_value",
                 "unit", "ref_low", "ref_high", "ref_text", "flag", "note", "source")


def list_metrics(member_id: int, code: str = "", category: str = "",
                 date_from: str = "", date_to: str = "") -> list[dict[str, Any]]:
    sql = "SELECT * FROM health_metrics WHERE member_id=?"
    params: list[Any] = [member_id]
    if code:
        sql += " AND code=?"
        params.append(code)
    if category:
        sql += " AND category=?"
        params.append(category)
    if date_from:
        sql += " AND date>=?"
        params.append(date_from)
    if date_to:
        sql += " AND date<=?"
        params.append(date_to)
    sql += " ORDER BY code, date"
    return [_row(r) for r in db.query(sql, tuple(params))]


def add_metric(member_id: int, data: dict[str, Any]) -> int:
    now_ = now()
    payload = {k: data.get(k, "") for k in METRIC_FIELDS}
    payload["date"] = payload.get("date") or today()
    payload["code"] = str(payload.get("code") or "").strip()
    payload["name"] = str(payload.get("name") or "").strip()
    if not payload["code"] or not payload["name"]:
        raise ValueError("指标代码和名称不能为空")
    for k in ("value", "ref_low", "ref_high"):
        payload[k] = float(payload.get(k) or 0)
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(f"INSERT INTO health_metrics (member_id, {cols}, created_at)"
               f" VALUES (?, {marks}, ?)", (member_id, *payload.values(), now_))
    row = db.query_one("SELECT id FROM health_metrics ORDER BY id DESC LIMIT 1")
    return int(row["id"])


def metric_trend(member_id: int, code: str) -> list[dict[str, Any]]:
    """一个指标的时序。"""
    return list_metrics(member_id, code)


def latest_metrics(member_id: int) -> dict[str, dict[str, Any]]:
    """每人每个指标的最近一次值。"""
    rows = db.query(
        "SELECT m.* FROM health_metrics m JOIN ("
        "  SELECT code, MAX(date) md FROM health_metrics"
        "  WHERE member_id=? GROUP BY code) t"
        " ON m.code=t.code AND m.date=t.md"
        " WHERE m.member_id=?", (member_id, member_id))
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        d = _row(r)
        out.setdefault(str(d["code"]), d)
    return out


# ================================================================
# 体检报告
# ================================================================
def list_exams(member_id: int = 0) -> list[dict[str, Any]]:
    if member_id:
        rows = db.query("SELECT * FROM health_exams WHERE member_id=?"
                        " ORDER BY date DESC", (member_id,))
    else:
        rows = db.query("SELECT * FROM health_exams ORDER BY date DESC")
    return [_row(r) for r in rows]


def upsert_exam(member_id: int, data: dict[str, Any]) -> int:
    now_ = now()
    payload = {
        "date": str(data.get("date") or today()),
        "hospital": data.get("hospital", ""),
        "conclusion": data.get("conclusion", ""),
        "key_findings": json.dumps(data.get("key_findings") or [],
                                   ensure_ascii=False),
        "source_ref": data.get("source_ref", ""),
    }
    old = db.query_one("SELECT id FROM health_exams WHERE member_id=? AND date=?",
                       (member_id, payload["date"]))
    if old:
        sets = ", ".join(f"{k}=?" for k in payload)
        db.execute(f"UPDATE health_exams SET {sets}, created_at=? WHERE id=?",
                   (*payload.values(), now_, int(old["id"])))
        return int(old["id"])
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(f"INSERT INTO health_exams (member_id, {cols}, created_at)"
               f" VALUES (?, {marks}, ?)", (member_id, *payload.values(), now_))
    row = db.query_one("SELECT id FROM health_exams WHERE member_id=? AND date=?",
                       (member_id, payload["date"]))
    return int(row["id"])


# ================================================================
# ★ 上传的医疗资料（病历 / 体检报告 / 化验单 / 影像报告）
# ================================================================
DOC_FIELDS = ("doc_type", "title", "file_name", "file_path", "mime", "size",
              "ocr_text", "parsed", "status")


def list_documents(member_id: int = 0) -> list[dict[str, Any]]:
    if member_id:
        rows = db.query("SELECT * FROM health_documents WHERE member_id=?"
                        " ORDER BY id DESC", (member_id,))
    else:
        rows = db.query("SELECT * FROM health_documents ORDER BY id DESC")
    out = []
    for r in rows:
        d = _row(r)
        # parsed 是 JSON 字符串
        try:
            d["parsed"] = json.loads(d.get("parsed") or "{}")
        except (ValueError, TypeError):
            d["parsed"] = {}
        if not isinstance(d["parsed"], dict):
            d["parsed"] = {"raw": d["parsed"]}
        out.append(d)
    return out


def get_document(doc_id: int) -> dict[str, Any] | None:
    row = db.query_one("SELECT * FROM health_documents WHERE id=?", (doc_id,))
    if not row:
        return None
    d = _row(row)
    try:
        d["parsed"] = json.loads(d.get("parsed") or "{}")
    except (ValueError, TypeError):
        d["parsed"] = {}
    if not isinstance(d["parsed"], dict):
        d["parsed"] = {"raw": d["parsed"]}
    return d


def add_document(member_id: int, data: dict[str, Any]) -> int:
    now_ = now()
    payload = {k: data.get(k, "") for k in DOC_FIELDS}
    payload["size"] = int(payload.get("size") or 0)
    payload["status"] = payload.get("status") or "new"
    payload["parsed"] = json.dumps(data.get("parsed") or {},
                                   ensure_ascii=False)
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(f"INSERT INTO health_documents (member_id, {cols}, created_at,"
               f" updated_at) VALUES (?, {marks}, ?, ?)",
               (member_id, *payload.values(), now_, now_))
    row = db.query_one("SELECT id FROM health_documents ORDER BY id DESC LIMIT 1")
    return int(row["id"])


def update_document(doc_id: int, data: dict[str, Any]) -> None:
    """更新文档（解析结果回填 / 标记已复核）。"""
    sets: list[str] = []
    params: list[Any] = []
    for k in DOC_FIELDS:
        if k not in data:
            continue
        v = data[k]
        if k == "parsed":
            v = json.dumps(v or {}, ensure_ascii=False)
        elif k == "size":
            v = int(v or 0)
        sets.append(f"{k}=?")
        params.append(v)
    if not sets:
        return
    sets.append("updated_at=?")
    params.append(now())
    params.append(doc_id)
    db.execute(f"UPDATE health_documents SET {', '.join(sets)} WHERE id=?",
               tuple(params))


def delete_document(doc_id: int) -> None:
    db.execute("DELETE FROM health_documents WHERE id=?", (doc_id,))


# ================================================================
# ★ 连续指标日志（手动记录 / 拍照识别 / 设备同步）
# ================================================================
LOG_FIELDS = ("metric_key", "value", "unit", "measured_at", "source", "note")


def list_metric_logs(member_id: int, key: str = "", date_from: str = "",
                      date_to: str = "") -> list[dict[str, Any]]:
    sql = "SELECT * FROM health_metrics_log WHERE member_id=?"
    params: list[Any] = [member_id]
    if key:
        sql += " AND metric_key=?"
        params.append(key)
    if date_from:
        sql += " AND measured_at>=?"
        params.append(date_from)
    if date_to:
        sql += " AND measured_at<=?"
        params.append(date_to)
    sql += " ORDER BY measured_at, id"
    return [_row(r) for r in db.query(sql, tuple(params))]


def add_metric_log(member_id: int, data: dict[str, Any]) -> int:
    now_ = now()
    payload = {k: data.get(k, "") for k in LOG_FIELDS}
    payload["metric_key"] = str(payload.get("metric_key") or "").strip()
    if not payload["metric_key"]:
        raise ValueError("指标 key 不能为空")
    payload["value"] = float(payload.get("value") or 0)
    payload["measured_at"] = str(payload.get("measured_at") or today())[:16]
    payload["source"] = payload.get("source") or "manual"
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(f"INSERT INTO health_metrics_log (member_id, {cols}, created_at,"
               f" updated_at) VALUES (?, {marks}, ?, ?)",
               (member_id, *payload.values(), now_, now_))
    row = db.query_one("SELECT id FROM health_metrics_log ORDER BY id DESC LIMIT 1")
    return int(row["id"])


def delete_metric_log(log_id: int) -> None:
    db.execute("DELETE FROM health_metrics_log WHERE id=?", (log_id,))


def latest_metric_logs(member_id: int) -> dict[str, dict[str, Any]]:
    """每人每个日志指标的最近一次值。"""
    rows = db.query(
        "SELECT l.* FROM health_metrics_log l JOIN ("
        "  SELECT metric_key, MAX(measured_at) md FROM health_metrics_log"
        "  WHERE member_id=? GROUP BY metric_key) t"
        " ON l.metric_key=t.metric_key AND l.measured_at=t.md"
        " WHERE l.member_id=?", (member_id, member_id))
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        d = _row(r)
        out.setdefault(str(d["metric_key"]), d)
    return out


# ================================================================
# ★ 饮食记录（拍照识别实物卡路里）
# ================================================================
MEAL_FIELDS = ("eaten_at", "meal_type", "description", "photo_path",
               "foods", "kcal", "protein", "carb", "fat", "confidence", "note")


def list_meals(member_id: int, date_from: str = "",
               date_to: str = "") -> list[dict[str, Any]]:
    sql = "SELECT * FROM health_meals WHERE member_id=?"
    params: list[Any] = [member_id]
    if date_from:
        sql += " AND eaten_at>=?"
        params.append(date_from)
    if date_to:
        sql += " AND eaten_at<=?"
        params.append(date_to)
    sql += " ORDER BY eaten_at DESC, id DESC"
    out = []
    for r in db.query(sql, tuple(params)):
        d = _row(r)
        try:
            d["foods"] = json.loads(d.get("foods") or "[]")
        except (ValueError, TypeError):
            d["foods"] = []
        out.append(d)
    return out


def add_meal(member_id: int, data: dict[str, Any]) -> int:
    now_ = now()
    payload = {k: data.get(k, "") for k in MEAL_FIELDS}
    payload["eaten_at"] = str(payload.get("eaten_at") or today())[:10]
    payload["foods"] = json.dumps(data.get("foods") or [], ensure_ascii=False)
    for k in ("kcal", "protein", "carb", "fat"):
        payload[k] = float(payload.get(k) or 0)
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(f"INSERT INTO health_meals (member_id, {cols}, created_at,"
               f" updated_at) VALUES (?, {marks}, ?, ?)",
               (member_id, *payload.values(), now_, now_))
    row = db.query_one("SELECT id FROM health_meals ORDER BY id DESC LIMIT 1")
    return int(row["id"])


def delete_meal(meal_id: int) -> None:
    db.execute("DELETE FROM health_meals WHERE id=?", (meal_id,))


# ================================================================
# ★ 生活方式每日快照（睡眠/饮食/运动/情绪 四象限）
# ================================================================
def upsert_daily_lifestyle(member_id: int, day: str, quadrant: str,
                           score: float, payload: dict[str, Any]) -> int:
    now_ = now()
    blob = json.dumps(payload or {}, ensure_ascii=False)
    old = db.query_one(
        "SELECT id FROM health_daily_lifestyle"
        " WHERE member_id=? AND day=? AND quadrant=?",
        (member_id, day, quadrant))
    if old:
        db.execute("UPDATE health_daily_lifestyle SET score=?, payload=?,"
                   " updated_at=? WHERE id=?",
                   (float(score), blob, now_, int(old["id"])))
        return int(old["id"])
    db.execute("INSERT INTO health_daily_lifestyle (member_id, day, quadrant,"
               " score, payload, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
               (member_id, day, quadrant, float(score), blob, now_, now_))
    row = db.query_one("SELECT id FROM health_daily_lifestyle ORDER BY id DESC"
                       " LIMIT 1")
    return int(row["id"])


def list_daily_lifestyle(member_id: int, days: int = 14) -> list[dict[str, Any]]:
    rows = db.query("SELECT * FROM health_daily_lifestyle WHERE member_id=?"
                    " ORDER BY day DESC, quadrant LIMIT ?",
                    (member_id, max(1, int(days)) * 4))
    out = []
    for r in rows:
        d = _row(r)
        try:
            d["payload"] = json.loads(d.get("payload") or "{}")
        except (ValueError, TypeError):
            d["payload"] = {}
        out.append(d)
    return out


# ================================================================
# 角色
# ================================================================
def list_roles() -> list[dict[str, Any]]:
    return [_row(r) for r in db.query(
        "SELECT * FROM health_roles ORDER BY sort, id")]


def get_role(key: str) -> dict[str, Any] | None:
    rows = db.query("SELECT * FROM health_roles WHERE key=?", (key,))
    return _row(rows[0]) if rows else None


def upsert_role(data: dict[str, Any]) -> int:
    now_ = now()
    key = str(data.get("key") or "").strip()
    if not key:
        raise ValueError("角色 key 不能为空")
    payload = {k: data.get(k, "") for k in
               ("key", "name", "emoji", "title", "duties", "scope",
                "system_prompt", "sort", "is_active")}
    payload["sort"] = int(payload.get("sort") or 0)
    # ★ 缺失或空串都要当成「启用」—— 否则 is_active=1 的过滤会查不出来
    _ia = payload.get("is_active")
    payload["is_active"] = 0 if _ia in (0, False, "0", "false", "False") else 1
    rows = db.query("SELECT id FROM health_roles WHERE key=?", (key,))
    if rows:
        rid = int(rows[0]["id"])
        sets = ", ".join(f"{k}=?" for k in payload)
        db.execute(f"UPDATE health_roles SET {sets}, created_at=? WHERE id=?",
                   (*payload.values(), now_, rid))
        return rid
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(f"INSERT INTO health_roles ({cols}, created_at) VALUES ({marks}, ?)",
               (*payload.values(), now_))
    row = db.query_one("SELECT id FROM health_roles WHERE key=?", (key,))
    return int(row["id"])


# ================================================================
# Skill
# ================================================================
SKILL_FIELDS = ("code", "name", "category", "role_key", "summary", "content",
                "keywords", "evidence_level", "guideline", "warning", "sort",
                "is_active")


def list_skills(category: str = "", active_only: bool = True) -> list[dict[str, Any]]:
    sql = "SELECT * FROM health_skills"
    params: list[Any] = []
    if category:
        sql += " WHERE category=?"
        params.append(category)
    elif active_only:
        sql += " WHERE is_active=1"
    sql += " ORDER BY sort, id"
    return [_row(r) for r in db.query(sql, tuple(params))]


def get_skill(code: str) -> dict[str, Any] | None:
    rows = db.query("SELECT * FROM health_skills WHERE code=?", (code,))
    return _row(rows[0]) if rows else None


def upsert_skill(data: dict[str, Any]) -> int:
    now_ = now()
    code = str(data.get("code") or "").strip()
    if not code:
        raise ValueError("skill code 不能为空")
    payload = {k: data.get(k, "") for k in SKILL_FIELDS}
    payload["code"] = code
    payload["sort"] = int(payload.get("sort") or 0)
    # ★ 缺失或空串都要当成「启用」—— 否则 is_active=1 的过滤会查不出来
    _ia = payload.get("is_active")
    payload["is_active"] = 0 if _ia in (0, False, "0", "false", "False") else 1
    if isinstance(payload.get("content"), (list, dict)):
        payload["content"] = json.dumps(payload["content"], ensure_ascii=False)
    rows = db.query("SELECT id FROM health_skills WHERE code=?", (code,))
    if rows:
        sid = int(rows[0]["id"])
        sets = ", ".join(f"{k}=?" for k in payload)
        db.execute(f"UPDATE health_skills SET {sets}, updated_at=? WHERE id=?",
                   (*payload.values(), now_, sid))
        return sid
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(f"INSERT INTO health_skills ({cols}, created_at, updated_at)"
               f" VALUES ({marks}, ?, ?)", (*payload.values(), now_, now_))
    row = db.query_one("SELECT id FROM health_skills WHERE code=?", (code,))
    return int(row["id"])


# ================================================================
# 对话
# ================================================================
def add_chat(session_id: str, member_id: int, role_key: str, role_name: str,
              user_msg: str, reply: str, skills_used: list[str] | None = None,
              provider: str = "", model: str = "",
              needs_human: bool = False) -> int:
    now_ = now()
    db.execute("INSERT INTO health_chats (session_id, member_id, role_key,"
               " role_name, user_msg, reply, skills_used, provider, model,"
               " needs_human, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
               (session_id, member_id, role_key, role_name, user_msg, reply,
                json.dumps(skills_used or [], ensure_ascii=False),
                provider, model, 1 if needs_human else 0, now_))
    row = db.query_one("SELECT id FROM health_chats ORDER BY id DESC LIMIT 1")
    return int(row["id"])


def list_chats(session_id: str, limit: int = 100) -> list[dict[str, Any]]:
    return [_row(r) for r in db.query(
        "SELECT * FROM health_chats WHERE session_id=? ORDER BY id LIMIT ?",
        (session_id, limit))]


def list_chat_sessions(member_id: int = 0, limit: int = 50) -> list[dict[str, Any]]:
    """★ 2026-12-02：列出历史会话（按 session 聚合）。

    之前只有 ``list_chats(session_id)`` —— 必须先知道 session_id 才能查，
    所以「历史会话列表」这个功能没法做（孤儿路由 GET /api/chat/history
    只能传 session_id，空的返回空数组）。
    现在按 session 聚合出：会话 id / 成员 / 首条问题 / 条数 / 最后活跃时间。
    """
    sql = ("SELECT session_id, member_id, role_key, role_name,"
           " COUNT(*) AS n,"
           " MIN(created_at) AS first_at,"
           " MAX(created_at) AS last_at"
           " FROM health_chats")
    params: list[Any] = []
    if member_id:
        sql += " WHERE member_id=?"
        params.append(member_id)
    sql += " GROUP BY session_id ORDER BY MAX(created_at) DESC LIMIT ?"
    params.append(limit)
    rows = db.query(sql, params)
    out: list[dict[str, Any]] = []
    for r in rows:
        d = _row(r)
        # 首条用户提问 = 会话标题
        first = db.query_one(
            "SELECT user_msg FROM health_chats WHERE session_id=? AND user_msg<>''"
            " ORDER BY id LIMIT 1", (d["session_id"],))
        title = ""
        if first:
            # db.query_one 返回 sqlite3.Row，用 _row 转成 dict 再取键
            title = str((_row(first) or {}).get("user_msg") or "")
        d["title"] = (title or "（无标题）")[:60]
        out.append(d)
    return out


# ================================================================
# 诊断方案
# ================================================================
def list_plans(member_id: int = 0) -> list[dict[str, Any]]:
    if member_id:
        rows = db.query("SELECT * FROM health_plans WHERE member_id=?"
                        " ORDER BY id DESC", (member_id,))
    else:
        rows = db.query("SELECT * FROM health_plans ORDER BY id DESC")
    return [_row(r) for r in rows]


def upsert_plan(member_id: int, data: dict[str, Any]) -> int:
    now_ = now()
    payload = {
        "title": str(data.get("title") or "").strip(),
        "tier": data.get("tier", "P1"),
        "risk_level": data.get("risk_level", ""),
        "summary": data.get("summary", ""),
        "actions": json.dumps(data.get("actions") or [], ensure_ascii=False),
        "evidence": json.dumps(data.get("evidence") or {}, ensure_ascii=False),
    }
    if not payload["title"]:
        raise ValueError("方案标题不能为空")
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(f"INSERT INTO health_plans (member_id, {cols}, created_at, updated_at)"
               f" VALUES (?, {marks}, ?, ?)", (member_id, *payload.values(), now_, now_))
    row = db.query_one("SELECT id FROM health_plans ORDER BY id DESC LIMIT 1")
    return int(row["id"])


def delete_plan(pid: int) -> None:
    db.execute("DELETE FROM health_plans WHERE id=?", (pid,))


# ================================================================
# 用药
# ================================================================
MED_FIELDS = ("name", "purpose", "dose", "duration", "started_at", "ended_at",
              "status", "interaction", "precheck", "note")


def list_medications(member_id: int = 0) -> list[dict[str, Any]]:
    if member_id:
        rows = db.query("SELECT * FROM health_medications WHERE member_id=?"
                        " ORDER BY id DESC", (member_id,))
    else:
        rows = db.query("SELECT * FROM health_medications ORDER BY id DESC")
    return [_row(r) for r in rows]


def upsert_medication(member_id: int, data: dict[str, Any]) -> int:
    now_ = now()
    payload = {k: data.get(k, "") for k in MED_FIELDS}
    payload["name"] = str(payload.get("name") or "").strip()
    if not payload["name"]:
        raise ValueError("药名不能为空")
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(f"INSERT INTO health_medications (member_id, {cols}, created_at,"
               f" updated_at) VALUES (?, {marks}, ?, ?)",
               (member_id, *payload.values(), now_, now_))
    row = db.query_one("SELECT id FROM health_medications ORDER BY id DESC LIMIT 1")
    return int(row["id"])


def update_medication(mid: int, data: dict[str, Any]) -> None:
    payload = {k: data.get(k) for k in MED_FIELDS if k in data}
    if not payload:
        return
    sets = ", ".join(f"{k}=?" for k in payload)
    db.execute(f"UPDATE health_medications SET {sets}, updated_at=? WHERE id=?",
               (*payload.values(), now(), mid))


# ================================================================
# 红旗
# ================================================================
def list_red_flags() -> list[dict[str, Any]]:
    return [_row(r) for r in db.query(
        "SELECT * FROM health_red_flags WHERE is_active=1 ORDER BY id")]


def upsert_red_flag(data: dict[str, Any]) -> int:
    now_ = now()
    payload = {k: data.get(k, "") for k in
               ("symptom", "points_to", "department", "urgency", "note",
                "keywords", "is_active")}
    payload["symptom"] = str(payload.get("symptom") or "").strip()
    if not payload["symptom"]:
        raise ValueError("症状不能为空")
    # ★ 缺失或空串都要当成「启用」—— 否则 is_active=1 的过滤会查不出来
    _ia = payload.get("is_active")
    payload["is_active"] = 0 if _ia in (0, False, "0", "false", "False") else 1
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(f"INSERT INTO health_red_flags ({cols}, created_at) VALUES ({marks}, ?)",
               (*payload.values(), now_))
    row = db.query_one("SELECT id FROM health_red_flags ORDER BY id DESC LIMIT 1")
    return int(row["id"])


# ================================================================
# 随访任务
# ================================================================
TASK_FIELDS = ("title", "category", "due_at", "tier", "department", "why",
                "status", "result")


def list_tasks(member_id: int = 0, status: str = "") -> list[dict[str, Any]]:
    sql = "SELECT * FROM health_tasks WHERE 1=1"
    params: list[Any] = []
    if member_id:
        sql += " AND member_id=?"
        params.append(member_id)
    if status:
        sql += " AND status=?"
        params.append(status)
    sql += " ORDER BY status, due_at"
    return [_row(r) for r in db.query(sql, tuple(params))]


def upsert_task(member_id: int, data: dict[str, Any]) -> int:
    now_ = now()
    payload = {k: data.get(k, "") for k in TASK_FIELDS}
    payload["title"] = str(payload.get("title") or "").strip()
    if not payload["title"]:
        raise ValueError("任务标题不能为空")
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(f"INSERT INTO health_tasks (member_id, {cols}, created_at, updated_at)"
               f" VALUES (?, {marks}, ?, ?)", (member_id, *payload.values(), now_, now_))
    row = db.query_one("SELECT id FROM health_tasks ORDER BY id DESC LIMIT 1")
    return int(row["id"])


def update_task(tid: int, data: dict[str, Any]) -> None:
    payload = {k: data.get(k) for k in TASK_FIELDS if k in data}
    if not payload:
        return
    sets = ", ".join(f"{k}=?" for k in payload)
    db.execute(f"UPDATE health_tasks SET {sets}, updated_at=? WHERE id=?",
               (*payload.values(), now(), tid))


# ================================================================
# ★ 2026-12-04：跟进 / 提醒的存储层辅助
# ---------------------------------------------------------------
# 用户原话：「跟进性也很差，也不能主动提醒」
#
# 设计：**不新建表** —— 复用已有的 health_tasks
#   （title=要做什么 / due_at=时间点 / why=为什么 / status / result）
#   → 会诊后写跟进项 → 下次会诊自动带上 → 到期变成提醒卡片
# ================================================================

def list_followups(member_id: int = 0, status: str = "pending",
                   limit: int = 50) -> list[dict[str, Any]]:
    """跟进项列表（默认只看未完成的）。"""
    sql = "SELECT * FROM health_tasks WHERE 1=1"
    params: list[Any] = []
    if member_id:
        sql += " AND member_id=?"
        params.append(member_id)
    if status:
        sql += " AND status=?"
        params.append(status)
    sql += " ORDER BY due_at, id LIMIT ?"
    params.append(limit)
    return [_row(r) for r in db.query(sql, tuple(params))]


def mark_followup_done(tid: int, result: str = "") -> None:
    """标记完成（可写结果）。"""
    update_task(tid, {"status": "done", "result": result or "已完成"})


def postpone_followup(tid: int, days: int = 7, result: str = "") -> None:
    """延期 N 天（到期日顺延）。"""
    from datetime import date, timedelta
    try:
        row = db.query_one("SELECT due_at FROM health_tasks WHERE id=?", (tid,))
        base = date.today()
        if row is not None:
            raw = str((_row(row) or {}).get("due_at") or "")[:10]
            try:
                base = date.fromisoformat(raw)
            except ValueError:
                pass
        new_due = (base + timedelta(days=max(1, int(days)))).isoformat()
    except Exception:      # noqa: BLE001
        new_due = ""
    payload: dict[str, Any] = {"status": "pending"}
    if new_due:
        payload["due_at"] = new_due
    if result:
        payload["result"] = result
    update_task(tid, payload)


def due_tasks(member_id: int = 0, days_ahead: int = 7) -> list[dict[str, Any]]:
    """到期 / 逾期 / 临近的未完成任务（提醒卡片数据源）。"""
    from datetime import date, timedelta
    today = date.today()
    horizon = (today + timedelta(days=max(0, days_ahead))).isoformat()
    tasks = list_followups(member_id, status="pending", limit=200)
    out = []
    for t in tasks:
        due = str(t.get("due_at") or "")[:10]
        if not due:
            continue
        if due > horizon:
            continue
        try:
            days = (date.fromisoformat(due) - today).days
        except ValueError:
            continue
        d = dict(t)
        d["days_left"] = days
        d["urgency"] = "overdue" if days < 0 else ("due" if days == 0 else "soon")
        out.append(d)
    order = {"overdue": 0, "due": 1, "soon": 2}
    out.sort(key=lambda x: (order[x["urgency"]], x.get("due_at") or ""))
    return out


# ================================================================
# 生活方式处方
# ================================================================
RX_FIELDS = ("dimension", "target", "target_value", "current_value", "unit",
             "detail", "skill_code", "status")


def list_prescriptions(member_id: int = 0) -> list[dict[str, Any]]:
    if member_id:
        rows = db.query("SELECT * FROM health_prescriptions WHERE member_id=?"
                        " ORDER BY id", (member_id,))
    else:
        rows = db.query("SELECT * FROM health_prescriptions ORDER BY id")
    return [_row(r) for r in rows]


def upsert_prescription(member_id: int, data: dict[str, Any]) -> int:
    now_ = now()
    payload = {k: data.get(k, "") for k in RX_FIELDS}
    payload["dimension"] = str(payload.get("dimension") or "").strip()
    if not payload["dimension"]:
        raise ValueError("维度不能为空")
    for k in ("target_value", "current_value"):
        payload[k] = float(payload.get(k) or 0)
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(f"INSERT INTO health_prescriptions (member_id, {cols}, created_at,"
               f" updated_at) VALUES (?, {marks}, ?, ?)",
               (member_id, *payload.values(), now_, now_))
    row = db.query_one("SELECT id FROM health_prescriptions ORDER BY id DESC LIMIT 1")
    return int(row["id"])
