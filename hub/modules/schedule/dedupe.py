"""个人行程 · 多源去重管道（2026-12-06）。

**用户原话**
> 「个人行程里面有很多重复的行程，实际上各种信息源获取的可能是同一件事
>   情，所以记录进去的时候要尝试比对去重」

**为什么 uid 去重不够**
----------------------
uid 只能挡住**同一个来源**的重复（日历同步两次、纪要导入两次）。
但「系统日历里的会议」和「会议纪要里抽出的待办」是**两条不同的 uid**，
说的却是同一件事 → 库里出现双胞胎。

**判定同一事件的三个信号**（加权打分）
------------------------------------
1. 标题归一化相似度（去日期前缀/标点/全半角后 SequenceMatcher + 包含加分）
2. 时间窗口重叠（定时事件 ±90 分钟算重叠；全天/待办按同一天算）
3. 地点 / 参与人线索（token 交集）

分数 ≥ ``MERGE_THRESHOLD`` 判为同一事件 → **不插入新行**，而是：
- 把更丰富的字段补进保留的那条（location/note/people/owner 空→填）
- ``sources`` 列累加来源 → 前端显示「来自 N 个信息源」徽标
- 写一条 ``schedule_merges`` 记录（含被合并方的完整 payload + 理由 + 分数）
  → UI 可见、**可撤销**（撤销 = 按 payload 重新插回一条 active 事件）

**幂等**
------
同一批数据同步两次：第二次进来时，重复方要么命中 uid（老逻辑跳过），
要么再次匹配到保留方 —— 此时先查 ``schedule_merges`` 里是否已有
「同 kept_id + 同 dup_hash」的未撤销记录 → 有就只计 skipped，不再写。

**诚实性**
--------
- 每条合并都带 reason（哪个信号命中、分数多少）→ UI 可解释
- 误判可撤销：undo 后原事件按 payload 插回（uid 加 ``:u<merge_id>`` 后缀防再撞）
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from typing import Any

# ================================================================
# 标题归一化
# ================================================================

#: 标题里常见的「日期前缀」—— 去重时先剥掉，避免「3月5日 xxx」和「xxx」判不出同一件事
_DATE_PREFIX_RE = re.compile(
    r"^\s*[【\[]?\s*"
    r"(?:\d{4}\s*[/年.\-]\s*\d{1,2}\s*[/月.\-]\s*\d{1,2}\s*日?"
    r"|\d{1,2}\s*[/月.]\s*\d{1,2}\s*[日号]?"
    r"|\d{1,2}\.\d{1,2}"
    r")\s*[】\]]?\s*"
)

#: 无信息量的修饰词（去重比对时忽略）
_NOISE_RE = re.compile(
    r"(【会后】|【会前】|（续）|\(续\)|[「」『』《》【】\[\]（）()\-"
    r"·、，,。.：:；;！!？?~～\s]+)"
)


# ================================================================
# 建表（★ 幂等）
# ================================================================
_MERGE_TABLE_DDL = """
CREATE TABLE IF NOT EXISTS schedule_merges (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    kept_id      INTEGER NOT NULL,
    dup_hash     TEXT NOT NULL,
    kept_title   TEXT DEFAULT '',
    dup_title    TEXT DEFAULT '',
    reason       TEXT DEFAULT '',
    score        REAL DEFAULT 0,
    payload_json TEXT DEFAULT '{}',
    status       TEXT DEFAULT 'merged',   -- merged / undone
    created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sched_merges_kept ON schedule_merges(kept_id);
CREATE INDEX IF NOT EXISTS idx_sched_merges_hash ON schedule_merges(dup_hash);
"""


def ensure_tables() -> None:
    """建表（★ 幂等，★ 每次启动调一次）。"""
    from hub import db
    for stmt in _MERGE_TABLE_DDL.strip().split(";"):
        if stmt.strip():
            db.execute(stmt.strip())


def normalize_title(title: str) -> str:
    """标题归一化：全角→半角、小写、剥日期前缀、去标点空白。"""
    s = unicodedata.normalize("NFKC", str(title or ""))
    s = s.lower()
    # 日期前缀可能叠两层（「3月5日 批产」）—— 剥到没有为止
    for _ in range(3):
        new = _DATE_PREFIX_RE.sub("", s)
        if new == s:
            break
        s = new
    s = _NOISE_RE.sub("", s)
    return s.strip()


def title_similarity(a: str, b: str) -> float:
    """归一化标题相似度 0~1。

    SequenceMatcher 对中文长标题偏保守 → 加「包含加分」：
    短标题完全落在长标题里且长度差不大时，视为高度相似。
    """
    na, nb = normalize_title(a), normalize_title(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    base = SequenceMatcher(None, na, nb).ratio()
    # 包含关系：短的几乎是长的的子串 → 强信号
    short, long_ = (na, nb) if len(na) <= len(nb) else (nb, na)
    if len(short) >= 4 and short in long_ and len(long_) - len(short) <= max(8, len(short)):
        base = max(base, 0.92)
    return base


# ================================================================
# 时间窗口
# ================================================================

def _parse_dt(s: str) -> datetime | None:
    s = str(s or "").strip().replace(" ", "T")
    if not s:
        return None
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:len(fmt) + 6], fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(s[:19])
    except ValueError:
        return None


def _day_of(ev: dict[str, Any]) -> str:
    """事件落在哪一天（start_at 优先，待办看 due_at）。"""
    sa = str(ev.get("start_at") or "")
    if sa and sa[:10] != "1970-01-01":
        return sa[:10]
    due = str(ev.get("due_at") or "")
    return due[:10] if due else ""


def time_score(a: dict[str, Any], b: dict[str, Any]) -> tuple[float, str]:
    """时间重叠打分。返回 (分数 0~1, 理由)。

    - 两边都有明确时刻 → 区间相交（或相差 ≤90 分钟）算重叠
    - 全天 / 待办（无真实时刻）→ 同一天算重叠，差一天算弱重叠
    """
    da, db_ = _day_of(a), _day_of(b)
    if not da or not db_:
        return 0.4, "有一方没有时间"      # 没时间不算反对票，给中性分
    sa, sb = _parse_dt(str(a.get("start_at") or "")), _parse_dt(str(b.get("start_at") or ""))
    ea = _parse_dt(str(a.get("end_at") or "")) or sa
    eb = _parse_dt(str(b.get("end_at") or "")) or sb

    # 全天事件 / 待办占位（09:00 是系统日历塞的假时刻）→ 按天比
    all_day_a = bool(a.get("all_day")) or a.get("kind") == "todo"
    all_day_b = bool(b.get("all_day")) or b.get("kind") == "todo"
    if all_day_a and all_day_b:
        if da == db_:
            return 1.0, f"同一天（{da}）"
        try:
            gap = abs((date.fromisoformat(da) - date.fromisoformat(db_)).days)
        except ValueError:
            return 0.4, "日期解析失败"
        if gap <= 1:
            return 0.7, f"相差 {gap} 天"
        if gap <= 3:
            return 0.45, f"相差 {gap} 天（弱）"
        return 0.0, f"相差 {gap} 天"

    # 有真实时刻 → 区间比较
    if sa and sb and ea and eb:
        overlap = min(ea, eb) - max(sa, sb)
        tol = timedelta(minutes=90)
        if overlap >= timedelta(0):
            return 1.0, "时间区间重叠"
        if -overlap <= tol:
            return 0.85, f"相差不到 90 分钟（{int(-overlap.total_seconds() // 60)} 分）"
        if da == db_:
            return 0.5, "同一天但时段不重叠"
        return 0.0, f"不同天（{da} vs {db_}）"
    if da == db_:
        return 0.6, "同一天"
    return 0.2, "日期不同"


# ================================================================
# 地点 / 参与人线索
# ================================================================

_TOKEN_RE = re.compile(r"[A-Za-z0-9]+|[\u4e00-\u9fff]{2,}")

#: 地点比对时的停用词（「会议室」「办公室」这类谁都有）
_LOC_STOP = {"会议室", "办公室", "公司", "楼下", "线上", "腾讯会议", "钉钉"}


def _tokens(s: str) -> set[str]:
    return {t for t in _TOKEN_RE.findall(str(s or "").lower()) if len(t) >= 2}


def aux_score(a: dict[str, Any], b: dict[str, Any]) -> tuple[float, str]:
    """地点 + 参与人线索打分。"""
    hits: list[str] = []
    la = _tokens(a.get("location")) - _LOC_STOP
    lb = _tokens(b.get("location")) - _LOC_STOP
    if la and lb:
        inter = la & lb
        if inter:
            hits.append("地点同：" + "/".join(sorted(inter)[:3]))
    pa = _tokens(a.get("people") or a.get("owner"))
    pb = _tokens(b.get("people") or b.get("owner"))
    if pa and pb:
        inter = pa & pb
        if inter:
            hits.append("人员同：" + "/".join(sorted(inter)[:3]))
    if not hits:
        return 0.5, "无地点/人员线索"     # 中性：不反对也不加分
    return min(1.0, 0.6 + 0.2 * len(hits)), "；".join(hits)


# ================================================================
# 综合判定
# ================================================================

#: 判为同一事件的分数线（标题权重最大）
MERGE_THRESHOLD = 0.78

#: ★ 合并的**硬条件**：★ 标题完全一致时，★ 必须有「时间证据」或「强线索证据」
#:   否则「不同会议里的同名待办」（★ 如多个会议都有「两款产品一览」）
#:   会被误判成重复 → ★ 白白丢数据。
#:   时间分 ≥0.9（★ 同一天）或 线索分 ≥0.8（★ 同人员+同地点）才放行。
NEED_TIME_SCORE = 0.90
NEED_AUX_SCORE = 0.80

W_TITLE, W_TIME, W_AUX = 0.55, 0.30, 0.15


def compare_parts(candidate: dict[str, Any], existing: dict[str, Any]
                  ) -> tuple[float, str, float, float, float]:
    """★ 返回 (总分, 理由, 标题分, 时间分, 线索分)。"""
    ts = title_similarity(str(candidate.get("title") or ""),
                          str(existing.get("title") or ""))
    tm, tm_why = time_score(candidate, existing)
    ax, ax_why = aux_score(candidate, existing)
    score = W_TITLE * ts + W_TIME * tm + W_AUX * ax
    why = (f"标题 {ts:.2f} · 时间 {tm:.2f}（{tm_why}）· 线索 {ax:.2f}（{ax_why}）")
    return score, why, ts, tm, ax


def compare(candidate: dict[str, Any], existing: dict[str, Any]
            ) -> tuple[float, str]:
    """两个事件是否同一件事。返回 (分数, 可解释理由)。"""
    score, why, _ts, _tm, _ax = compare_parts(candidate, existing)
    return score, why


def dup_hash(payload: dict[str, Any]) -> str:
    """被合并方的稳定指纹（幂等用：同一条重复数据第二次进来不再写 merges）。"""
    raw = "|".join([
        normalize_title(str(payload.get("title") or "")),
        _day_of(payload),
        str(payload.get("source") or ""),
    ])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def find_duplicate(candidate: dict[str, Any],
                   candidates_pool: list[dict[str, Any]]
                   ) -> tuple[dict[str, Any] | None, float, str]:
    """在候选池里找与 candidate 最像的 active 事件。

    返回 (最佳匹配或 None, 分数, 理由)。低于阈值返回 None。
    ★ 标题先过一道粗筛（归一化后至少有一个 2 字以上公共 token 或相似度>0.5），
      避免拿时间分把「同一天两件不相干的事」错判成重复。
    """
    best: dict[str, Any] | None = None
    best_score = 0.0
    best_why = ""
    ct = normalize_title(str(candidate.get("title") or ""))
    c_tokens = _tokens(ct)
    for ev in candidates_pool:
        if int(ev.get("id") or 0) == int(candidate.get("id") or -1):
            continue
        et = normalize_title(str(ev.get("title") or ""))
        # 粗筛：标题毫无交集且相似度低 → 跳过（时间分再高也不该合）
        e_tokens = _tokens(et)
        rough = SequenceMatcher(None, ct, et).ratio() if (ct and et) else 0.0
        if rough < 0.45 and not (c_tokens & e_tokens):
            continue
        score, why, ts, tm, ax = compare_parts(candidate, ev)
        # ★ 硬条件：标题相似度不能太低（防止「同一天 + 同地点」的两件不相干的事被合）
        if ts < 0.5:
            continue
        # ★★★ 2026-12-06：★ 加「证据硬条件」
        #   标题完全一样（ts ≥ 0.95）时，★ 光靠标题**不足以**判定重复 ——
        #   实测多个不同会议里都有「两款产品一览」「待明确」这类**同名待办**，
        #   合���会白丢数据。
        #   ⇒ 必须再有「时间证据」（同一天/时间重叠）或「强线索证据」（同人员+同地点）。
        if ts >= 0.95 and tm < NEED_TIME_SCORE and ax < NEED_AUX_SCORE:
            continue
        if score > best_score:
            best, best_score, best_why = ev, score, why
    if best is not None and best_score >= MERGE_THRESHOLD:
        return best, best_score, best_why
    return None, best_score, best_why


# ================================================================
# 候选池：写入前从哪里找「可能撞的那几条」
# ================================================================

def candidate_pool(store_mod: Any, day: str, span: int = 3) -> list[dict[str, Any]]:
    """取 day ±span 天内的 active 事件作为去重候选。

    ★ 直接查库（start_at 或 due_at 落在窗口内），不用 store.list_events ——
      后者的 start 过滤会把「无时间待办」全放进来，池子太大又没意义。
    """
    from hub import db
    d = _parse_day(day) if (day := str(day or "")[:10]) else None
    if not d:
        return []
    lo = (d - timedelta(days=span)).isoformat()
    hi = (d + timedelta(days=span)).isoformat()
    rows = db.query(
        "SELECT * FROM schedule_events WHERE status='active' AND ("
        "(start_at >= ? AND start_at <= ?)"
        " OR (due_at >= ? AND due_at <= ?)) LIMIT 400",
        (lo, hi + "T99", lo, hi + "T99"))
    return [dict(r) for r in rows]


def _parse_day(s: str):
    try:
        from datetime import date as _d
        return _d.fromisoformat(str(s)[:10])
    except ValueError:
        return None


# ================================================================
# 合并执行（写库）—— store 提供基础读写，这里编排
# ================================================================

def merge_into(store_mod: Any, kept: dict[str, Any], candidate: dict[str, Any],
               score: float, why: str) -> dict[str, Any]:
    """把 candidate 合并进 kept（不插新事件行）。

    - kept 字段空 → 用 candidate 补（location/note/people/owner/end_at）
    - sources 累加来源标签
    - schedule_merges 记一条（payload 全存 → 可撤销）
    返回 {"merged": bool, "merge_id": int|0, "reason": str}。
    """
    from hub import db

    kept_id = int(kept["id"])
    dh = dup_hash(candidate)

    # ★ 幂等：这条重复数据之前已经合并过（且没被撤销）→ 只计数不重写
    prev = db.query_one(
        "SELECT id FROM schedule_merges WHERE kept_id=? AND dup_hash=? "
        "AND status='merged' LIMIT 1", (kept_id, dh))
    if prev:
        return {"merged": False, "merge_id": int(prev["id"]),
                "reason": why + "（此前已合并过，跳过）"}

    # ---- kept 字段补全（只填空的）----
    upd: dict[str, Any] = {}
    for k in ("location", "note", "people", "owner", "end_at"):
        if not str(kept.get(k) or "").strip() and str(candidate.get(k) or "").strip():
            upd[k] = candidate[k]

    # ---- sources 累加 ----
    srcs: list[str] = []
    raw = kept.get("sources")
    if isinstance(raw, str) and raw:
        try:
            srcs = json.loads(raw)
        except (ValueError, TypeError):
            srcs = [x for x in re.split(r"[,，]", raw) if x]
    elif isinstance(raw, list):
        srcs = list(raw)
    kept_src = str(kept.get("source") or "")
    cand_src = str(candidate.get("source") or "")
    if kept_src and kept_src not in srcs:
        srcs.append(kept_src)
    if cand_src and cand_src not in srcs:
        srcs.append(cand_src)
    upd["sources"] = json.dumps(srcs, ensure_ascii=False)

    if upd:
        store_mod.upsert_event(upd, kept_id)

    # ---- 合并记录（可撤销）----
    payload = {k: candidate.get(k, "") for k in (
        "uid", "title", "note", "location", "start_at", "end_at", "all_day",
        "kind", "priority", "owner", "source", "source_ref", "tags",
        "due_at", "people")}
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    merge_id = db.execute(
        "INSERT INTO schedule_merges (kept_id, dup_hash, kept_title, dup_title, "
        "reason, score, payload_json, status, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (kept_id, dh, str(kept.get("title") or "")[:200],
         str(candidate.get("title") or "")[:200], why[:400], round(score, 3),
         json.dumps(payload, ensure_ascii=False), "merged", now))
    return {"merged": True, "merge_id": int(merge_id), "reason": why}


def undo_merge(store_mod: Any, merge_id: int) -> dict[str, Any]:
    """撤销一次合并：被合并方按 payload 插回一条 active 事件。"""
    from hub import db

    row = db.query_one("SELECT * FROM schedule_merges WHERE id=?", (merge_id,))
    if not row:
        return {"ok": False, "message": "找不到这条合并记录"}
    if str(row["status"]) != "merged":
        return {"ok": False, "message": "这条已经撤销过了"}
    payload = json.loads(str(row["payload_json"] or "{}"))
    # uid 加后缀防再撞（撤销后它自己就是一条独立事件）
    base_uid = str(payload.get("uid") or "")
    payload["uid"] = f"{base_uid}:u{merge_id}" if base_uid else ""
    payload["status"] = "active"
    eid = store_mod.upsert_event(payload)
    db.execute("UPDATE schedule_merges SET status='undone' WHERE id=?", (merge_id,))
    return {"ok": True, "event_id": eid, "title": row["dup_title"]}


def list_merges(limit: int = 50, status: str = "") -> list[dict[str, Any]]:
    from hub import db
    sql = ("SELECT m.*, e.title AS kept_now_title FROM schedule_merges m "
           "LEFT JOIN schedule_events e ON e.id = m.kept_id")
    params: list[Any] = []
    if status:
        sql += " WHERE m.status=?"
        params.append(status)
    sql += " ORDER BY m.id DESC LIMIT ?"
    params.append(limit)
    out = []
    for r in db.query(sql, tuple(params)):
        d = dict(r)
        try:
            d["payload"] = json.loads(str(d.pop("payload_json", "") or "{}"))
        except (ValueError, TypeError):
            d["payload"] = {}
        out.append(d)
    return out


# ================================================================
# 存量数据体检（只读，不改）—— 「现在库里到底有多少疑似重复」
# ================================================================

def scan_duplicates(store_mod: Any, limit: int = 800) -> list[dict[str, Any]]:
    """扫一遍 active 事件，找出所有「疑似同一件事」的配对（不合并，只报告）。"""
    evs = [e for e in store_mod.list_events(limit=limit)
           if e.get("status") == "active"]
    pairs: list[dict[str, Any]] = []
    # 按天分桶减少两两比较
    buckets: dict[str, list[dict[str, Any]]] = {}
    for e in evs:
        d = _day_of(e)
        if not d:
            continue
        try:
            base = date.fromisoformat(d)
        except ValueError:
            continue
        for off in (-1, 0, 1):
            buckets.setdefault((base + timedelta(days=off)).isoformat(), []).append(e)
    seen: set[tuple[int, int]] = set()
    for day_evs in buckets.values():
        for i in range(len(day_evs)):
            for j in range(i + 1, len(day_evs)):
                a, b = day_evs[i], day_evs[j]
                key = (min(int(a["id"]), int(b["id"])), max(int(a["id"]), int(b["id"])))
                if key in seen:
                    continue
                seen.add(key)
                score, why = compare(a, b)
                ts = title_similarity(str(a.get("title") or ""), str(b.get("title") or ""))
                if score >= MERGE_THRESHOLD and ts >= 0.5:
                    pairs.append({"a": a, "b": b, "score": round(score, 3), "why": why})
    pairs.sort(key=lambda p: -p["score"])
    return pairs[:60]