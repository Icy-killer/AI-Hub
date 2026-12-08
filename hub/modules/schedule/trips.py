"""个人行程 · 出差识别 + 天气着装 + 攻略（2026-12-06）。

**用户原话**
> 「对有可能出差的行程，还要单独罗列出来，结合目的地天气，进行着装建议、
>   行程建议；未来我还可以输入机票、高铁等信息，对应的攻略也要丰富进去」

**怎么判定「可能出差」**（三个信号，命中任一即入候选）
----------------------------------------------------
1. **关键词**：标题/备注/地点里出现 出差/航班/高铁/火车/动车/酒店/机场/车站/机票…
2. **多日行程**：start~end 跨度超过 20 小时（或全天事件跨天）
3. **目的地 ≠ 常驻城市**：location/title 里提取出城市名，且与设置里的
   ``schedule.home_city``（默认「青岛」）不同

候选再按「目的地相同 + 日期相邻 ≤2 天」**聚成一段出差**，
每段带：日期范围、关联事件、票务、真实天气（open-meteo）、着装建议。

**诚实性**
--------
- 天气来自 open-meteo 真实 API，``fetched_at`` 一路透传到前端
- AI 生成的着装/行程/攻略建议存 ``schedule_trip_advice`` 表并标 ``ai=1``，
  前端打「AI 建议」徽标；规则版建议永远在（AI 挂了也有得看）
- 城市提取是**词表 + 正则**，提不出来就不硬猜（trip 只有关键词信号也成立）
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timedelta
from typing import Any

from hub.modules.schedule import dedupe, store, weather

# ================================================================
# 城市词表（出差目的地提取用 —— 常见商务城市，提不出来不硬猜）
# ================================================================

_CITIES = [
    "北京", "上海", "广州", "深圳", "杭州", "南京", "苏州", "成都", "重庆",
    "武汉", "西安", "郑州", "长沙", "合肥", "济南", "青岛", "烟台", "潍坊",
    "临沂", "淄博", "威海", "天津", "大连", "沈阳", "哈尔滨", "长春",
    "福州", "厦门", "泉州", "南昌", "昆明", "贵阳", "南宁", "海口",
    "石家庄", "太原", "兰州", "西宁", "银川", "乌鲁木齐", "呼和浩特",
    "宁波", "温州", "无锡", "常州", "南通", "徐州", "东莞", "佛山", "珠海",
    "中山", "惠州", "嘉兴", "金华", "台州", "绍兴", "扬州", "泰州", "芜湖",
    "绵阳", "洛阳", "唐山", "保定", "洛阳", "桂林", "三亚", "珠海",
]

#: 出差关键词（标题/备注/地点命中即算信号）
TRIP_KEYWORDS = ("出差", "航班", "机票", "高铁", "火车", "动车", "酒店",
                 "机场", "车站", "入住", "退房", "差旅", "拜访客户", "驻场")

#: 常驻城市设置键（hub_settings，默认青岛）
HOME_CITY_KEY = "schedule.home_city"


def home_city() -> str:
    """常驻城市（★ 目的地 ≠ 常驻城市才算出差信号）。

    ★ 默认「佛山」——★ 用户实际常驻地（★ 出行模块也在佛山）。
      改法：``hub_settings`` 里写 ``schedule.home_city = 深圳``。
    """
    from hub import db
    return str(db.get_setting(HOME_CITY_KEY, "") or "").strip() or "佛山"


def _extract_city(text: str) -> str:
    """从一段文本里提取城市名（取最先出现的）。"""
    best_pos, best = len(text or "") + 1, ""
    for c in _CITIES:
        p = (text or "").find(c)
        if p >= 0 and p < best_pos:
            best_pos, best = p, c
    return best


def _parse_day(s: str) -> date | None:
    s = str(s or "")[:10]
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


# ================================================================
# 识别 + 聚合
# ================================================================

def detect_trips(events: list[dict[str, Any]] | None = None,
                 days_ahead: int = 45) -> list[dict[str, Any]]:
    """从事件里识别出差段。返回按开始日期排序的 trip 列表（未带天气）。"""
    if events is None:
        events = store.list_events(limit=800)
    home = home_city()
    today = date.today()

    cands: list[dict[str, Any]] = []
    for e in events:
        if e.get("status") not in ("active", ""):
            continue
        title = str(e.get("title") or "")
        note = str(e.get("note") or "")
        loc = str(e.get("location") or "")
        blob = f"{title} {note} {loc}"

        # ★ 节假日 / 休假类事件**不算出差**
        #   （★ 实测「元旦（休）」2027-01-01~01-03 被识别成 3 天出差）
        if any(k in title for k in ("休", "假期", "法定", "节", "调休", "年假")) \
                and not any(k in blob for k in ("出差", "航班", "高铁", "机票", "机场", "车站")):
            continue

        signals: list[str] = []
        kw_hits = [k for k in TRIP_KEYWORDS if k in blob]
        if kw_hits:
            signals.append("关键词：" + "/".join(kw_hits[:3]))

        # 多日行程：有明确 end 且跨度 >20h，或全天事件跨天
        sd = _parse_day(str(e.get("start_at") or ""))
        ed = _parse_day(str(e.get("end_at") or ""))
        if sd and ed and (ed - sd).days >= 1:
            # ★ 信号是**单个事件**的跨度（★ 段落总天数由聚合后另算）
            signals.append(f"单条跨 {(ed - sd).days + 1} 天")

        # 目的地城市：location 优先，其次标题/备注；≠ 常驻城市才算信号
        dest = _extract_city(loc) or _extract_city(title) or _extract_city(note)
        if dest and dest != home:
            signals.append(f"目的地 {dest}（常驻 {home}）")

        # 时间窗：只看今天前后 days_ahead 天内的（历史出差没意义）
        day = sd or _parse_day(str(e.get("due_at") or ""))
        if not day or day < today - timedelta(days=3) \
                or day > today + timedelta(days=days_ahead):
            continue
        if not signals:
            continue
        cands.append({"ev": e, "signals": signals, "dest": dest, "day": day,
                      "end_day": (ed or day)})

    # ---- 聚合成段：同目的地 + 日期相邻 ≤2 天 ----
    cands.sort(key=lambda c: (c["dest"] or "zz", c["day"]))
    trips: list[dict[str, Any]] = []
    for c in cands:
        placed = False
        for t in trips:
            if t["dest"] == c["dest"] and \
                    abs((c["day"] - t["end"]).days) <= 2 \
                    and abs(((c.get("end_day") or c["day"]) - t["end"]).days) <= 2:
                t["events"].append(c["ev"])
                t["start"] = min(t["start"], c["day"])
                t["end"] = max(t["end"], c.get("end_day") or c["day"])
                for s in c["signals"]:
                    if s not in t["signals"]:
                        t["signals"].append(s)
                placed = True
                break
        if not placed:
            trips.append({
                "dest": c["dest"] or "",
                "start": c["day"], "end": c.get("end_day") or c["day"],
                "events": [c["ev"]], "signals": list(c["signals"]),
            })

    # 没提出城市的候选（纯关键词/多日）→ 各自成段，dest 留空
    out = []
    for t in trips:
        ev_ids = sorted({int(e["id"]) for e in t["events"]})
        real_days = (t["end"] - t["start"]).days + 1
        # ★ 信号里的天数改成**聚合后的真实天数**（★ 否则文本与实际不符）
        sig = []
        for sgn in t["signals"]:
            if sgn.startswith("多日（"):
                sig.append(f"单条跨 {real_days} 天")
            else:
                sig.append(sgn)
        # ★ 段落本身跨多天 → 补一条总览信号
        if real_days >= 2:
            sig.insert(0, f"整段 {real_days} 天")
        out.append({
            "dest": t["dest"],
            "start": t["start"].isoformat(),
            "end": t["end"].isoformat(),
            "days": real_days,
            "signals": sig,
            "event_ids": ev_ids,
            "events": [dict(e) for e in sorted(
                t["events"], key=lambda x: str(x.get("start_at") or ""))],
        })
    out.sort(key=lambda x: x["start"])
    return out


# ================================================================
# 票务（schedule_tickets 表）
# ================================================================

def list_tickets(event_id: int = 0, dest: str = "", date_from: str = "",
                 limit: int = 100) -> list[dict[str, Any]]:
    from hub import db
    sql = "SELECT * FROM schedule_tickets WHERE 1=1"
    params: list[Any] = []
    if event_id:
        sql += " AND event_id=?"
        params.append(event_id)
    if dest:
        sql += " AND (dest_city=? OR to_station LIKE ? OR from_station LIKE ?)"
        params.extend([dest, f"%{dest}%", f"%{dest}%"])
    if date_from:
        sql += " AND date>=?"
        params.append(date_from[:10])
    sql += " ORDER BY date ASC, dep_time ASC LIMIT ?"
    params.append(limit)
    return [dict(r) for r in db.query(sql, tuple(params))]


def upsert_ticket(data: dict[str, Any], tid: int | None = None) -> int:
    from hub import db
    fields = ("kind", "number", "carrier", "date", "dep_time", "arr_time",
              "from_station", "to_station", "seat", "event_id",
              "dest_city", "note")
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    vals = {k: data.get(k, "") for k in fields}
    vals["kind"] = "train" if str(vals.get("kind")) == "train" else "flight"
    vals["event_id"] = int(data.get("event_id") or 0)
    if tid:
        sets = ", ".join(f"{k}=?" for k in fields)
        return db.execute(
            f"UPDATE schedule_tickets SET {sets}, updated_at=? WHERE id=?",
            tuple(vals[k] for k in fields) + (now, tid)) or int(tid)
    cols = ", ".join(fields)
    ph = ", ".join(["?"] * len(fields))
    return db.execute(
        f"INSERT INTO schedule_tickets ({cols}, created_at, updated_at) "
        f"VALUES ({ph}, ?, ?)",
        tuple(vals[k] for k in fields) + (now, now))


def delete_ticket(tid: int) -> None:
    from hub import db
    db.execute("DELETE FROM schedule_tickets WHERE id=?", (tid,))


def get_ticket(tid: int) -> dict[str, Any] | None:
    from hub import db
    r = db.query_one("SELECT * FROM schedule_tickets WHERE id=?", (tid,))
    return dict(r) if r else None


# ================================================================
# AI 建议（着装 / 行程 / 攻略）—— 存表，标 ai=1
# ================================================================

_ADVICE_TABLE_DDL = """
CREATE TABLE IF NOT EXISTS schedule_trip_advice (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_key   TEXT NOT NULL,          -- dest|start|end 的哈希（稳定键）
    kind       TEXT DEFAULT 'dress',   -- dress 着装+行程 / guide 票务攻略
    ticket_id  INTEGER DEFAULT 0,      -- kind=guide 时对应的票
    content    TEXT DEFAULT '',        -- AI 生成的正文
    model      TEXT DEFAULT '',
    ai         INTEGER DEFAULT 1,      -- 1 = AI 生成（前端打徽标）
    created_at TEXT NOT NULL
)
"""


_TICKET_TABLE_DDL = """
CREATE TABLE IF NOT EXISTS schedule_tickets (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    kind         TEXT DEFAULT 'flight',   -- flight 机票 / train 高铁
    number       TEXT DEFAULT '',          -- ★ 航班号 / 车次（★ 字段名与读写一致）
    date         TEXT DEFAULT '',          -- ★ 出发日期 YYYY-MM-DD
    dep_time     TEXT DEFAULT '',          -- ★ 出发时间 HH:MM
    arr_time     TEXT DEFAULT '',          -- ★ 到达时间 HH:MM
    from_station TEXT DEFAULT '',          -- ★ 出发地
    to_station   TEXT DEFAULT '',          -- ★ 到达地
    seat         TEXT DEFAULT '',
    event_id     INTEGER DEFAULT 0,
    dest_city    TEXT DEFAULT '',          -- ★ 目的地城市
    carrier      TEXT DEFAULT '',
    note         TEXT DEFAULT '',
    created_at   TEXT NOT NULL
);
"""


def ensure_tables() -> None:
    """建表（★ 幂等）+ **迁移旧结构**。

    ★ 坑：``CREATE TABLE IF NOT EXISTS`` **不会改已有表的结构**。
      早期版本建的 ``schedule_tickets`` 用的是另一套列名，
      → 之后读写就报 ``no such column: date``。
    ⇒ 这里检查实际列，★ 缺哪列补哪列（★ 用 ALTER TABLE ADD COLUMN，★ 不丢数据）。
    """
    from hub import db
    for stmt in (_TICKET_TABLE_DDL + _ADVICE_TABLE_DDL).strip().split(";"):
        if stmt.strip():
            db.execute(stmt.strip())
    # ★ 迁移：★ 补齐缺失列
    try:
        have = {r["name"] for r in db.query("PRAGMA table_info(schedule_tickets)")}
    except Exception:
        have = set()
    if have:
        want = {
            "kind": "TEXT DEFAULT 'flight'", "number": "TEXT DEFAULT ''",
            "date": "TEXT DEFAULT ''", "dep_time": "TEXT DEFAULT ''",
            "arr_time": "TEXT DEFAULT ''", "from_station": "TEXT DEFAULT ''",
            "to_station": "TEXT DEFAULT ''", "seat": "TEXT DEFAULT ''",
            "event_id": "INTEGER DEFAULT 0", "dest_city": "TEXT DEFAULT ''",
            "carrier": "TEXT DEFAULT ''", "note": "TEXT DEFAULT ''",
        }
        for col, decl in want.items():
            if col not in have:
                try:
                    db.execute(f"ALTER TABLE schedule_tickets ADD COLUMN {col} {decl}")
                except Exception:
                    pass


def _advice_key(dest: str, start: str, end: str) -> str:
    return hashlib.sha1(f"{dest}|{start}|{end}".encode()).hexdigest()[:16]


def save_advice(trip_key: str, kind: str, content: str, model: str = "",
                ticket_id: int = 0) -> int:
    from hub import db
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return db.execute(
        "INSERT INTO schedule_trip_advice (trip_key, kind, ticket_id, content, "
        "model, ai, created_at) VALUES (?,?,?,?,?,?,?)",
        (trip_key, kind, int(ticket_id), content[:6000], model[:80], 1, now))


def get_advice(trip_key: str, kind: str = "", ticket_id: int | None = None
               ) -> dict[str, Any] | None:
    from hub import db
    sql = "SELECT * FROM schedule_trip_advice WHERE trip_key=?"
    params: list[Any] = [trip_key]
    if kind:
        sql += " AND kind=?"
        params.append(kind)
    if ticket_id is not None:
        sql += " AND ticket_id=?"
        params.append(ticket_id)
    sql += " ORDER BY id DESC LIMIT 1"
    r = db.query_one(sql, tuple(params))
    return dict(r) if r else None


# ================================================================
# 组装完整 trip（带天气 + 票务 + 建议）
# ================================================================

def build_trip_view(with_weather: bool = True, days_ahead: int = 45
                    ) -> dict[str, Any]:
    """出差视图的数据源：识别 → 每段挂天气/票/建议。"""
    trips = detect_trips(days_ahead=days_ahead)
    today = date.today().isoformat()
    out = []
    for t in trips:
        dest = t["dest"] or ""
        # 票务：按目的地或关联事件挂
        ev_ids = set(t["event_ids"])
        tickets = [tk for tk in list_tickets(dest=dest, date_from=t["start"], limit=50)
                   if (not dest or True)]
        # 再按事件 id 补（票可能没填目的地但挂了 event_id）
        have = {int(tk["id"]) for tk in tickets}
        for eid in ev_ids:
            for tk in list_tickets(event_id=eid, limit=20):
                if int(tk["id"]) not in have:
                    tickets.append(tk)
                    have.add(int(tk["id"]))
        tickets.sort(key=lambda x: (str(x.get("date") or ""), str(x.get("dep_time") or "")))

        wx: dict[str, Any] = {}
        if with_weather and dest:
            # 只取未来（过去的天 API 也给，但前端只展示相关段）
            wx = weather.forecast(dest, t["start"], t["end"])

        key = _advice_key(dest, t["start"], t["end"])
        advice = get_advice(key, "dress")
        # ★ 攻略按「票」存（key = 城市|票面日期）—— 逐张票找最新一条
        guide_content = ""
        for tk in tickets:
            tcity = _extract_city(str(tk.get("dest_city") or "")
                                  or str(tk.get("to_station") or "")) or dest
            g = get_advice(_advice_key(tcity, str(tk.get("date") or "")[:10], ""),
                           "guide", ticket_id=int(tk.get("id") or 0))
            if g and str(g.get("content") or "").strip():
                guide_content = str(g["content"])
                break
        out.append({**t, "tickets": tickets, "weather": wx,
                    "advice": advice, "is_past": t["end"] < today,
                    # ★ 前端 trips.js 读的字段名（扁平字符串）
                    "dress_advice": str((advice or {}).get("content") or ""),
                    "guide_advice": guide_content,
                    "detect_reason": "；".join(t["signals"])[:120],
                    "kind": "trip"})
    # 未来的排前面，过去的沉底
    out.sort(key=lambda x: (x["is_past"], x["start"]))
    return {"trips": out, "home_city": home_city(),
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}


# ================================================================
# AI 生成：着装 + 行程建议 / 票务攻略
# ================================================================

async def generate_dress_advice(trip: dict[str, Any], force: bool = False
                                ) -> dict[str, Any]:
    """AI 结合真实天气给出装 + 行程建议（存表，标 AI）。"""
    from hub.modules.schedule import ai_helper

    dest = trip.get("dest") or "目的地"
    wx = trip.get("weather") or {}
    days = wx.get("days") or []
    if not days:
        return {"ok": False, "message": wx.get("error") or "没有天气数据，先抓天气"}

    key = _advice_key(dest, trip["start"], trip["end"])
    if not force:
        old = get_advice(key, "dress")
        if old:
            return {"ok": True, "advice": old, "cached": True}

    wx_lines = "\n".join(
        f"- {d['date']}：{d.get('desc') or '?'}，{d.get('tmin')}~{d.get('tmax')}°C，"
        f"降雨概率 {d.get('pop')}%" for d in days)
    ev_lines = "\n".join(
        f"- {e.get('start_at', '')[:16]} {e.get('title', '')}"
        + (f"（{e.get('location')}）" if e.get("location") else "")
        for e in (trip.get("events") or [])[:12])
    tk_lines = "\n".join(
        f"- {'航班' if t.get('kind') == 'flight' else '高铁'} {t.get('number')} "
        f"{t.get('date')} {t.get('dep_time')}→{t.get('arr_time')} "
        f"{t.get('from_station')}→{t.get('to_station')}"
        for t in (trip.get("tickets") or [])[:6])

    prompt = (
        f"我要去{dest}出差，日期 {trip['start']} 至 {trip['end']}"
        f"（共 {trip.get('days')} 天）。\n\n"
        f"**目的地逐日天气**（open-meteo 真实数据）：\n{wx_lines}\n\n"
        f"**已排的事件**：\n{ev_lines or '（暂无）'}\n\n"
        + (f"**票务**：\n{tk_lines}\n\n" if tk_lines else "")
        + "请给出两部分建议，用 Markdown：\n"
        "## 着装建议\n按天给（哪天穿什么、要不要带伞/正装）。\n"
        "## 行程建议\n到达/离开时间怎么安排、会议日留足提前量、"
        "当地交通提示。总共不超过 350 字，具体、可执行，不要空话。")
    try:
        res = await ai_helper._chat(
            [{"role": "system", "content": "你是资深出差助理，熟悉国内城市的天气与通勤。"},
             {"role": "user", "content": prompt}],
            temperature=0.4, max_tokens=1600)
    except ai_helper.ScheduleAIError as e:
        return {"ok": False, "message": str(e)}
    mid = save_advice(key, "dress", str(res.get("text") or ""),
                      model=str(res.get("model") or ""))
    advice = get_advice(key, "dress") or {}
    advice["id"] = mid
    return {"ok": True, "advice": advice}


async def generate_ticket_guide(ticket: dict[str, Any], trip: dict[str, Any] | None = None,
                                force: bool = False) -> dict[str, Any]:
    """票务攻略：从机场/车站怎么进城 + 着装 + 当地提示（AI，标 AI）。"""
    from hub.modules.schedule import ai_helper

    tid = int(ticket.get("id") or 0)
    dest = str(ticket.get("dest_city") or ticket.get("to_station") or "")
    # 目的地城市：票面 → trip → 提取
    city = _extract_city(dest) or (trip or {}).get("dest") or ""
    if not city:
        return {"ok": False, "message": "认不出目的地城市（票面和行程里都没有）"}

    key = _advice_key(city, str(ticket.get("date") or ""), "")
    gkey = f"guide:{tid}"
    if not force:
        old = get_advice(key, "guide", ticket_id=tid)
        if old:
            return {"ok": True, "advice": old, "cached": True}

    wx = weather.forecast(city, str(ticket.get("date") or "")[:10],
                          str(ticket.get("date") or "")[:10])
    wx_lines = ""
    for d in (wx.get("days") or []):
        wx_lines = (f"{d['date']}：{d.get('desc')}，{d.get('tmin')}~{d.get('tmax')}°C，"
                    f"降雨概率 {d.get('pop')}%")

    is_train = str(ticket.get("kind")) == "train"
    hub_name = ("高铁站/火车站" if is_train else "机场")
    prompt = (
        f"我坐{'高铁' if is_train else '航班'}去{city}：\n"
        f"- {hub_name}：{ticket.get('from_station') or '?'} → "
        f"{ticket.get('to_station') or city}\n"
        f"- 日期时间：{ticket.get('date')} "
        f"{ticket.get('dep_time') or '?'} 出发，{ticket.get('arr_time') or '?'} 到达\n"
        + (f"- 座位/车厢：{ticket.get('seat')}\n" if ticket.get("seat") else "")
        + (f"\n**{city}当天天气**（open-meteo）：{wx_lines}\n" if wx_lines else "")
        + "\n请生成一份**落地攻略**，Markdown，不超过 300 字：\n"
        f"1. **从{hub_name}怎么进城**：{city}主要枢纽到市区的交通方式与大致耗时\n"
        "2. **着装**：按当天温度给一句具体的\n"
        "3. **当地提示**：2~3 条实用提醒（打车/支付/时段拥堵之类）\n"
        "写你确实知道的，不确定就说不确定，不要编造具体票价时刻表。")
    try:
        res = await ai_helper._chat(
            [{"role": "system", "content": f"你是熟悉中国城市的出行助理。"},
             {"role": "user", "content": prompt}],
            temperature=0.4, max_tokens=1400)
    except ai_helper.ScheduleAIError as e:
        return {"ok": False, "message": str(e)}
    save_advice(key, "guide", str(res.get("text") or ""),
                model=str(res.get("model") or ""), ticket_id=tid)
    advice = get_advice(key, "guide", ticket_id=tid) or {}
    return {"ok": True, "advice": advice}


# ================================================================
# 事件打标（is_trip / dest_city 写回 schedule_events）
# ================================================================

def mark_trip_events(trips: list[dict[str, Any]] | None = None) -> int:
    """把识别出的出差段写回事件的 is_trip/dest_city 字段。返回打标数。"""
    if trips is None:
        trips = detect_trips()
    n = 0
    for t in trips:
        for e in (t.get("events") or []):
            eid = int(e.get("id") or 0)
            if not eid:
                continue
            cur = store.get_event(eid) or {}
            if str(cur.get("dest_city") or "") == t["dest"] and \
                    bool(cur.get("is_trip")) == (bool(t["dest"]) or True):
                # 已经标过且一致 → 跳过（幂等）
                if int(cur.get("is_trip") or 0) == 1:
                    continue
            store.upsert_event({"is_trip": 1, "dest_city": t["dest"]}, eid)
            n += 1
    return n