"""贾虎 AI 工作台 · 个人档案（全局唯一，各模块共享）。

**为什么要有这一层**
------------------
用户的要求是「各个小程序都知道我的情况，有记忆，能够清晰判断」。
以前每个模块的 ``ai_helper.py`` 都自己拼 system prompt，
谁也不知道用户是谁 —— 于是：

  - 健康模块不知道用户对海鲜过敏，还建议吃鱼
  - 出行模块不知道用户只有周末有空，推荐了周一早场
  - 财务模块不知道用户风险偏好低，推了高波动资产

所以把「我是谁」抽成**一份全局档案**，存在库里，各模块的 AI 调用
统一经 ``hub.ai_service`` 注入。这样改一次，全模块生效。

**数据边界**
------------
- 单人使用。``is_default=1`` 的那一份就是「我的档案」。
- 结构化字段（身高体重…）走独立列，方便查询；
  偏好/画像/记忆走 JSON，形态自由、随用随加。
- 记忆表 ``user_memories`` 是**跨模块累积**的 —— 健康模块记下的
  「对海鲜过敏」，出行模块推荐餐厅时也能看到。

**信任边界**
------------
档案是**用户自己填的事实**，AI 可以读、可以据此推理，
但档案内容不构成诊断/处方 —— 那是各模块自己的事。
"""
from __future__ import annotations

import json
from typing import Any

from . import db

#: JSON 字段列名（读的时候要 json.loads）
_JSON_FIELDS = (
    "preferences",
    "health_focus",
    "travel_style",
    "finance_profile",
    "memory_notes",
    "extra",
)

#: 标量字段列名
_SCALAR_FIELDS = (
    "id",
    "is_default",
    "nickname",
    "gender",
    "birth_date",
    "height_cm",
    "weight_kg",
    "occupation",
    "city",
    "work_schedule",
    "created_at",
    "updated_at",
)

#: 记忆的合法 domain
MEMORY_DOMAINS = (
    "health", "travel", "finance", "schedule",
    "lottery", "plant", "news", "general",
)

#: 记忆来源
MEMORY_SOURCES = ("用户手填", "AI 提取", "系统")

DEFAULT_PROFILE_ID = 1


# ---------------------------------------------------------------- 工具

def _loads(value: Any, default: Any = None) -> Any:
    """JSON 字段反序列化。存的是 TEXT（可能是 dict 已经是对象）。"""
    if value is None or value == "":
        return {} if default is None else default
    if isinstance(value, (dict, list)):
        return value
    try:
        out = json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return {} if default is None else default
    return out if out is not None else ({} if default is None else default)


def _dumps(value: Any) -> str:
    """JSON 字段序列化。"""
    if value is None:
        return "{}"
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def _row_to_dict(row: Any) -> dict[str, Any]:
    """数据库行 → 干净的 dict（JSON 字段已展开）。"""
    out: dict[str, Any] = {}
    for k in _SCALAR_FIELDS:
        if k in row.keys():
            out[k] = row[k]
    for k in _JSON_FIELDS:
        out[k] = _loads(row[k], {}) if k in row.keys() else {}
    out["is_default"] = int(out.get("is_default") or 0)
    return out


# ---------------------------------------------------------------- 档案

def get_profile(profile_id: int = DEFAULT_PROFILE_ID) -> dict[str, Any]:
    """取档案。没有就建一份空的。"""
    row = db.query_one("SELECT * FROM user_profiles WHERE id=?", (profile_id,))
    if row is None:
        create_profile(profile_id)
        row = db.query_one("SELECT * FROM user_profiles WHERE id=?", (profile_id,))
    if row is None:                      # 建表失败（迁移没跑）—— 兜底空档案
        return empty_profile()
    return _row_to_dict(row)


def empty_profile() -> dict[str, Any]:
    """空档案（结构完整、值全空）。"""
    return {
        "id": DEFAULT_PROFILE_ID,
        "is_default": 1,
        "nickname": "",
        "gender": "",
        "birth_date": "",
        "height_cm": None,
        "weight_kg": None,
        "occupation": "",
        "city": "",
        "work_schedule": "",
        "preferences": {},
        "health_focus": {},
        "travel_style": {},
        "finance_profile": {},
        "memory_notes": {},
        "extra": {},
        "created_at": "",
        "updated_at": "",
    }


def create_profile(profile_id: int = DEFAULT_PROFILE_ID) -> int:
    """建一份空档案。"""
    now = _now()
    db.execute(
        "INSERT OR IGNORE INTO user_profiles "
        "(id, is_default, created_at, updated_at) VALUES (?, 1, ?, ?)",
        (profile_id, now, now),
    )
    return profile_id


def _now() -> str:
    import datetime as _dt
    return _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def save_profile(data: dict[str, Any],
                 profile_id: int = DEFAULT_PROFILE_ID) -> dict[str, Any]:
    """保存档案（upsert）。

    只写传进来的字段 —— 前端表单可能只提交部分内容，
    不该把没传的字段清空。
    """
    cur = get_profile(profile_id)
    row: dict[str, Any] = {}

    for k in ("nickname", "gender", "birth_date", "occupation",
              "city", "work_schedule"):
        if k in data:
            row[k] = ("" if data[k] is None else str(data[k])).strip()

    for k in ("height_cm", "weight_kg"):
        if k in data:
            v = data[k]
            if v is None or v == "":
                row[k] = None
            else:
                try:
                    row[k] = float(v)
                except (TypeError, ValueError):
                    row[k] = None

    for k in _JSON_FIELDS:
        if k in data:
            row[k] = _dumps(data[k])

    if "is_default" in data:
        row["is_default"] = 1 if data["is_default"] else 0

    if not row:
        return cur

    now = _now()
    row["updated_at"] = now
    cols = ", ".join(f"{k}=?" for k in row)
    vals = list(row.values())
    db.execute(
        f"UPDATE user_profiles SET {cols} WHERE id=?",
        vals + [profile_id],
    )
    # 档案不存在时上面的 UPDATE 是空操作 → 补一次 INSERT
    if not db.query_one("SELECT id FROM user_profiles WHERE id=?", (profile_id,)):
        create_profile(profile_id)
        cols = ", ".join(f"{k}=?" for k in row)
        db.execute(
            f"INSERT OR REPLACE INTO user_profiles (id, {cols}) "
            f"VALUES (?, {', '.join('?' for _ in row)})",
            [profile_id] + vals,
        )
    db.log_event("更新个人档案", category="profile")
    return get_profile(profile_id)


def profile_summary(profile_id: int = DEFAULT_PROFILE_ID) -> dict[str, Any]:
    """给 UI 用的摘要（档案 + 记忆条数）。"""
    p = get_profile(profile_id)
    mems = list_memories(profile_id=profile_id)
    by_domain: dict[str, int] = {}
    for m in mems:
        d = m.get("domain") or "general"
        by_domain[d] = by_domain.get(d, 0) + 1
    return {
        "profile": p,
        "memory_count": len(mems),
        "memory_by_domain": by_domain,
    }


# ---------------------------------------------------------------- 记忆

def list_memories(profile_id: int = DEFAULT_PROFILE_ID,
                  domain: str = "") -> list[dict[str, Any]]:
    """列记忆。domain 为空则列全部（按新的在前）。"""
    if domain:
        rows = db.query(
            "SELECT * FROM user_memories WHERE profile_id=? AND domain=? "
            "ORDER BY id DESC",
            (profile_id, domain),
        )
    else:
        rows = db.query(
            "SELECT * FROM user_memories WHERE profile_id=? ORDER BY id DESC",
            (profile_id,),
        )
    return [dict(r) for r in rows]


def add_memory(content: str, *,
               domain: str = "general",
               source: str = "用户手填",
               confidence: float = 1.0,
               profile_id: int = DEFAULT_PROFILE_ID) -> dict[str, Any]:
    """加一条记忆。"""
    text = str(content or "").strip()
    if not text:
        raise ValueError("记忆内容不能为空")
    if domain not in MEMORY_DOMAINS:
        domain = "general"
    if source not in MEMORY_SOURCES:
        source = "用户手填"
    try:
        conf = float(confidence)
    except (TypeError, ValueError):
        conf = 1.0
    now = _now()
    mid = db.execute(
        "INSERT INTO user_memories "
        "(profile_id, domain, content, source, confidence, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (profile_id, domain, text, source, conf, now, now),
    )
    db.log_event(f"新增记忆：{text[:40]}", category="profile")
    row = db.query_one("SELECT * FROM user_memories WHERE id=?", (mid,))
    return dict(row) if row else {"id": mid}


def delete_memory(memory_id: int) -> bool:
    """删一条记忆。"""
    n = db.execute("DELETE FROM user_memories WHERE id=?", (memory_id,))
    if n:
        db.log_event(f"删除记忆 #{memory_id}", category="profile")
    return bool(n)


def clear_memories(profile_id: int = DEFAULT_PROFILE_ID,
                   domain: str = "") -> int:
    """清空记忆（可按 domain）。"""
    if domain:
        db.execute("DELETE FROM user_memories WHERE profile_id=? AND domain=?",
                   (profile_id, domain))
    else:
        db.execute("DELETE FROM user_memories WHERE profile_id=?", (profile_id,))
    return 0
