"""植物看台 · 数据访问层。

所有读写都走工作台统一库 ``~/AI-Hub/data/hub.db`` 的 ``plant_*`` 表。
本模块**不持有**自己的数据库文件（模块迁移规范 · 铁律二）。

AI 调用走工作台统一模型层 ``hub.ai``（铁律三）：本模块不碰任何密钥。
"""
from __future__ import annotations

import json
import time
from datetime import date, datetime, timedelta
from typing import Any, Sequence

from hub import db
from hub.modules.plant import paths

# ---------------------------------------------------------------- 常量

HEALTH_LEVELS = ("健康", "亚健康", "病态")
STATUSES = ("健康", "亚健康", "病态", "休眠")
CARE_TYPES = ("浇水", "施肥", "换盆", "修剪", "喷药", "松土", "其它")
# ★★ 2026-12-06：★ 自动待办更丰富 → ★ kind 扩到 22 类
#   ★ 新增：转盆 / 擦叶 / 采收 / 授粉 / 通风 / 挪位 / 防寒 / 换水
#          营养液 / 拍照 / 查根 / 支撑 / 采种 / 提醒 / 除草
TASK_KINDS = ("浇水", "施肥", "换盆", "修剪", "喷药", "松土", "观察", "其它",
             "除虫", "喷雾", "检查",
             "转盆", "擦叶", "采收", "授粉", "通风", "挪位", "防寒", "换水",
             "营养液", "拍照", "查根", "支撑", "采种", "提醒")
TASK_STATUSES = ("待办", "已完成", "已跳过")
ISSUE_STATUSES = ("待处理", "处理中", "已解决")
KNOWLEDGE_CATEGORIES = ("基础", "光照", "浇水", "土壤", "施肥", "病虫", "繁殖", "其它")


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today() -> str:
    return date.today().isoformat()


def _rows(sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    return [dict(r) for r in db.query(sql, params)]


def _row(sql: str, params: tuple = ()) -> dict[str, Any] | None:
    r = db.query_one(sql, params)
    return dict(r) if r else None


# ================================================================
# 0. ★★ 事务层（★ 2026-12-07 · 「一键处理」报错的根因修复）
# ================================================================
# ★★ 为什么需要这一层
#   ``hub.db.execute()`` **每条语句都开一个新连接、各自 commit**。
#   而 ``check_in_task()`` 一条待办要走 5 次写：
#       complete_task → 写快照 → INSERT 养护记录 → UPDATE last_watered
#       → UPDATE updated_at
#   → 「一键全部完成」317 条 = **1585 次独立事务**。
#
#   实测（hub/scripts/check_plant_batch.py）：
#       305 条待办、单线程 = **369 秒**（1.2 秒/条）
#       并发轮询时第 2293 条直接抛
#       ``sqlite3.OperationalError: database is locked``
#       （堆栈：store.py:512 → store.py:433 → hub/db.py:119）
#
#   → 这就是用户说的「一键处理无法执行，有错误」。
#
# ★ 修法：批量场景下**共用一个连接 + 一个事务**。
#   单条打卡（``check_in_task``）走新事务（保证原子性），
#   批量打卡（``check_in_batch``）走**一个连接、一次 commit**。

class _Tx:
    """★ 一个事务作用域：共用一个连接，全部写完只 commit 一次。

    用法::

        with _Tx() as tx:
            tx.execute(sql, params)

    ★ 为什么自己拿连接而不是用 ``db.execute()``：
      ``db.execute()`` 每次都 ``_connect()`` + ``commit()`` + ``close()``，
      一条待办 5 次写 = 5 个事务 = 5 次 fsync → 又慢又容易撞锁。
    """

    __slots__ = ("conn", "ok", "_lock_held")

    def __init__(self) -> None:
        self.conn: Any = None
        self.ok = False
        self._lock_held = False

    def __enter__(self) -> "_Tx":
        # ★ 用 db 自己的锁，避免和 db.execute() 抢同一把锁时死锁。
        #   ★★ 必须持有它：db.execute() 是「每语句一个事务」，
        #   如果批量事务期间另一个线程（Web 请求）插进来 db.execute()，
        #   SQLite 会因为两个写事务重叠而抛 ``database is locked``。
        #   持有同一把锁 → 批量事务期间别的写排队等，不撞锁。
        self._lock_held = True
        db._lock.acquire()          # type: ignore[attr-defined]
        try:
            self.conn = db.get_conn()
        except Exception:
            db._lock.release()       # type: ignore[attr-defined]
            self._lock_held = False
            raise
        return self

    def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        cur = self.conn.execute(sql, params)
        return cur.lastrowid or 0

    def query(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def query_one(self, sql: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
        r = self.conn.execute(sql, params).fetchone()
        return dict(r) if r else None

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        try:
            if exc_type is None:
                self.conn.commit()
                self.ok = True
            else:
                self.conn.rollback()
        finally:
            try:
                self.conn.close()
            except Exception:       # noqa: BLE001
                pass
            if self._lock_held:
                try:
                    db._lock.release()   # type: ignore[attr-defined]
                except Exception:       # noqa: BLE001
                    pass
                self._lock_held = False
        return False


# ================================================================
# 1. 植物档案（植物花园）
# ================================================================

SPEC_FIELDS = (
    "name", "species", "category", "purchase_date", "location", "light",
    "water_freq", "fert_freq", "status", "height_cm", "pot_size", "note", "photo",
    "last_watered", "last_fertilized", "ai_recog_id",
    # 2026-11-30 新增：栽培方式 / 栽培目标 / 病虫害
    "cultivation", "growth_goal", "pests",
)


def list_specimens(status: str = "", q: str = "") -> list[dict[str, Any]]:
    sql = (
        "SELECT s.*, "
        "  (SELECT COUNT(*) FROM plant_health_observations h WHERE h.specimen_id=s.id) AS health_count, "
        "  (SELECT COUNT(*) FROM plant_diaries d WHERE d.specimen_id=s.id) AS diary_count, "
        "  (SELECT COUNT(*) FROM plant_care_logs c WHERE c.specimen_id=s.id) AS care_count, "
        "  (SELECT MAX(h.observed_on) FROM plant_health_observations h WHERE h.specimen_id=s.id) AS last_checked, "
        "  (SELECT h.score FROM plant_health_observations h WHERE h.specimen_id=s.id "
        "     ORDER BY h.observed_on DESC, h.id DESC LIMIT 1) AS last_score "
        "FROM plant_specimens s WHERE s.archived=0"
    )
    params: list[Any] = []
    if status:
        sql += " AND s.status=?"
        params.append(status)
    if q:
        sql += " AND (s.name LIKE ? OR s.species LIKE ? OR s.note LIKE ?)"
        params.extend([f"%{q}%", f"%{q}%", f"%{q}%"])
    sql += " ORDER BY s.id"
    return _rows(sql, tuple(params))


def get_specimen(sid: int) -> dict[str, Any] | None:
    return _row("SELECT * FROM plant_specimens WHERE id=?", (sid,))


def create_specimen(data: dict[str, Any]) -> int:
    payload = {k: data.get(k, "") for k in SPEC_FIELDS}
    payload["water_freq"] = int(data.get("water_freq") or 7)
    payload["fert_freq"] = int(data.get("fert_freq") or 0)
    payload["height_cm"] = float(data.get("height_cm") or 0)
    payload["ai_recog_id"] = int(data.get("ai_recog_id") or 0)
    payload["status"] = data.get("status") or "健康"
    cols = ", ".join(SPEC_FIELDS)
    ph = ", ".join(["?"] * len(SPEC_FIELDS))
    return db.execute(
        f"INSERT INTO plant_specimens ({cols}, created_at, updated_at) "
        f"VALUES ({ph}, ?, ?)",
        tuple(payload[f] for f in SPEC_FIELDS) + (now(), now()),
    )


def update_specimen(sid: int, data: dict[str, Any]) -> list[str]:
    """更新一株植物。**返回真正变化的字段名**。

    ★ 为什么要返回变化字段：以前这里是「静默 UPDATE」，
    前端拿不到「到底存进去了没有」，一旦某字段被漏处理，用户只会看到
    「保存了但没变」—— 这次就把它变成可验证的：调用方拿 changed 和自己
    提交的字段比对，不一致就直接报给用户，而不是假装成功。
    """
    before = get_specimen(sid) or {}
    sets, params = [], []
    for k in SPEC_FIELDS:
        if k in data:
            sets.append(f"{k}=?")
            params.append(data[k])
    if not sets:
        return []
    sets.append("updated_at=?")
    params.append(now())
    params.append(sid)
    db.execute(f"UPDATE plant_specimens SET {', '.join(sets)} WHERE id=?", tuple(params))

    after = get_specimen(sid) or {}
    changed: list[str] = []

    def _same(a: Any, b: Any) -> bool:
        if a is None and b is None:
            return True
        if isinstance(a, (int, float)) or isinstance(b, (int, float)):
            try:
                return abs(float(a or 0) - float(b or 0)) < 1e-9
            except (TypeError, ValueError):
                pass
        return str(a if a is not None else "") == str(b if b is not None else "")

    for k in SPEC_FIELDS:
        if k in data and not _same(before.get(k), after.get(k)):
            changed.append(k)
    return changed


def delete_specimen(sid: int) -> None:
    """删除一株植物（**级联**：相关记录一并删除）。"""
    db.execute("DELETE FROM plant_specimens WHERE id=?", (sid,))


# 会被级联删除的子表（顺序无关，都是按 specimen_id 删）
CASCADE_TABLES = (
    ("plant_care_logs", "养护记录"),
    ("plant_health_observations", "健康观察"),
    ("plant_diaries", "成长日记"),
    ("plant_tasks", "养护待办"),
    ("plant_issues", "问题记录"),
)


def cascade_impact(sid: int) -> dict[str, Any]:
    """删除这株植物会连带删掉多少条记录（给用户看的影响提示）。"""
    out: dict[str, Any] = {}
    total = 0
    for table, label in CASCADE_TABLES:
        n = db.query_one(f"SELECT COUNT(*) AS n FROM {table} WHERE specimen_id=?",
                         (sid,))
        cnt = n["n"] if n else 0
        out[table] = cnt
        out[f"{table}_label"] = label
        total += cnt
    rec = db.query_one(
        "SELECT COUNT(*) AS n FROM plant_ai_recognitions WHERE specimen_id=?",
        (sid,))
    out["plant_ai_recognitions"] = rec["n"] if rec else 0
    out["total"] = total
    return out


def delete_specimen_cascade(sid: int) -> dict[str, Any]:
    """级联删除一株植物及其全部关联记录。返回影响统计。"""
    impact = cascade_impact(sid)
    for table, _label in CASCADE_TABLES:
        db.execute(f"DELETE FROM {table} WHERE specimen_id=?", (sid,))
    db.execute("DELETE FROM plant_ai_recognitions WHERE specimen_id=?", (sid,))
    db.execute("DELETE FROM plant_specimens WHERE id=?", (sid,))
    return impact


def specimen_stats() -> dict[str, Any]:
    total = db.query_one("SELECT COUNT(*) AS n FROM plant_specimens WHERE archived=0")
    healthy = db.query_one(
        "SELECT COUNT(*) AS n FROM plant_specimens WHERE archived=0 AND status='健康'")
    sub = db.query_one(
        "SELECT COUNT(*) AS n FROM plant_specimens WHERE archived=0 AND status='亚健康'")
    sick = db.query_one(
        "SELECT COUNT(*) AS n FROM plant_specimens WHERE archived=0 AND status='病态'")
    return {
        "total": (total["n"] if total else 0),
        "healthy": (healthy["n"] if healthy else 0),
        "subhealthy": (sub["n"] if sub else 0),
        "sick": (sick["n"] if sick else 0),
    }


# ================================================================
# 2. 养护记录
# ================================================================

def list_care_logs(specimen_id: int | None = None, limit: int = 200) -> list[dict[str, Any]]:
    if specimen_id:
        return _rows(
            "SELECT c.*, s.name AS specimen_name FROM plant_care_logs c "
            "LEFT JOIN plant_specimens s ON s.id=c.specimen_id "
            "WHERE c.specimen_id=? ORDER BY c.happened_on DESC, c.id DESC LIMIT ?",
            (specimen_id, limit),
        )
    return _rows(
        "SELECT c.*, s.name AS specimen_name FROM plant_care_logs c "
        "LEFT JOIN plant_specimens s ON s.id=c.specimen_id "
        "ORDER BY c.happened_on DESC, c.id DESC LIMIT ?",
        (limit,),
    )


def create_care_log(data: dict[str, Any]) -> int:
    sid = data.get("specimen_id") or None
    kind = data.get("type") or "浇水"
    happened = data.get("happened_on") or today()
    rid = db.execute(
        "INSERT INTO plant_care_logs (specimen_id, type, happened_on, amount, note, created_at) "
        "VALUES (?,?,?,?,?,?)",
        (sid, kind, happened, data.get("amount", ""), data.get("note", ""), now()),
    )
    # 顺手更新档案里的「最近一次」
    if sid:
        col = "last_watered" if kind == "浇水" else (
            "last_fertilized" if kind == "施肥" else None)
        if col:
            db.execute(
                f"UPDATE plant_specimens SET {col}=?, updated_at=? WHERE id=?",
                (happened, now(), sid),
            )
        db.execute("UPDATE plant_specimens SET updated_at=? WHERE id=?", (now(), sid))
    return rid


def delete_care_log(cid: int) -> None:
    db.execute("DELETE FROM plant_care_logs WHERE id=?", (cid,))


# ================================================================
# 3. 健康观察
# ================================================================

def list_health(specimen_id: int | None = None, limit: int = 200) -> list[dict[str, Any]]:
    if specimen_id:
        return _rows(
            "SELECT h.*, s.name AS specimen_name FROM plant_health_observations h "
            "LEFT JOIN plant_specimens s ON s.id=h.specimen_id "
            "WHERE h.specimen_id=? ORDER BY h.observed_on DESC, h.id DESC LIMIT ?",
            (specimen_id, limit),
        )
    return _rows(
        "SELECT h.*, s.name AS specimen_name FROM plant_health_observations h "
        "LEFT JOIN plant_specimens s ON s.id=h.specimen_id "
        "ORDER BY h.observed_on DESC, h.id DESC LIMIT ?",
        (limit,),
    )


def create_health(data: dict[str, Any]) -> int:
    sid = data.get("specimen_id") or None
    level = data.get("level") or "健康"
    score = int(data.get("score") or 100)
    observed = data.get("observed_on") or today()
    rid = db.execute(
        "INSERT INTO plant_health_observations "
        "(specimen_id, observed_on, level, score, symptoms, photo, advice, created_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (sid, observed, level, score, data.get("symptoms", ""),
         data.get("photo", ""), data.get("advice", ""), now()),
    )
    # 观察结果回写档案状态
    if sid:
        db.execute(
            "UPDATE plant_specimens SET status=?, updated_at=? WHERE id=?",
            (level, now(), sid),
        )
    return rid


def delete_health(hid: int) -> None:
    db.execute("DELETE FROM plant_health_observations WHERE id=?", (hid,))


# ================================================================
# 4. 成长日记
# ================================================================

def list_diaries(specimen_id: int | None = None, limit: int = 200) -> list[dict[str, Any]]:
    if specimen_id:
        return _rows(
            "SELECT d.*, s.name AS specimen_name FROM plant_diaries d "
            "LEFT JOIN plant_specimens s ON s.id=d.specimen_id "
            "WHERE d.specimen_id=? ORDER BY d.written_on DESC, d.id DESC LIMIT ?",
            (specimen_id, limit),
        )
    return _rows(
        "SELECT d.*, s.name AS specimen_name FROM plant_diaries d "
        "LEFT JOIN plant_specimens s ON s.id=d.specimen_id "
        "ORDER BY d.written_on DESC, d.id DESC LIMIT ?",
        (limit,),
    )


def create_diary(data: dict[str, Any]) -> int:
    return db.execute(
        "INSERT INTO plant_diaries (specimen_id, written_on, title, body, photo, mood, created_at) "
        "VALUES (?,?,?,?,?,?,?)",
        (data.get("specimen_id") or None,
         data.get("written_on") or today(),
         data.get("title", ""), data.get("body", ""),
         data.get("photo", ""), data.get("mood", ""), now()),
    )


def delete_diary(did: int) -> None:
    db.execute("DELETE FROM plant_diaries WHERE id=?", (did,))


# ================================================================
# 5. 待办 / 养护日历
# ================================================================

def list_tasks(start: str = "", end: str = "", status: str = "") -> list[dict[str, Any]]:
    sql = ("SELECT t.*, s.name AS specimen_name FROM plant_tasks t "
           "LEFT JOIN plant_specimens s ON s.id=t.specimen_id WHERE 1=1")
    params: list[Any] = []
    if start:
        sql += " AND t.planned_on>=?"
        params.append(start)
    if end:
        sql += " AND t.planned_on<=?"
        params.append(end)
    if status:
        sql += " AND t.status=?"
        params.append(status)
    sql += " ORDER BY t.planned_on, t.id"
    return _rows(sql, tuple(params))


def create_task(data: dict[str, Any]) -> int:
    return db.execute(
        "INSERT INTO plant_tasks (specimen_id, title, kind, planned_on, status, note, created_at) "
        "VALUES (?,?,?,?,?,?,?)",
        (data.get("specimen_id") or None,
         data.get("title", "未命名待办"),
         data.get("kind") or "浇水",
         data.get("planned_on") or today(),
         data.get("status") or "待办",
         data.get("note", ""), now()),
    )


def find_task(tid: int) -> dict[str, Any] | None:
    """取一条待办（含植物名）。"""
    return _row(
        "SELECT t.*, s.name AS specimen_name FROM plant_tasks t "
        "LEFT JOIN plant_specimens s ON s.id=t.specimen_id WHERE t.id=?", (tid,))


def update_task(tid: int, data: dict[str, Any]) -> None:
    sets, params = [], []
    for k in ("title", "kind", "planned_on", "status", "note", "specimen_id", "done_at"):
        if k in data:
            sets.append(f"{k}=?")
            params.append(data[k])
    if not sets:
        return
    params.append(tid)
    db.execute(f"UPDATE plant_tasks SET {', '.join(sets)} WHERE id=?", tuple(params))


def upsert_task(data: dict[str, Any]) -> tuple[int, bool]:
    """★ 幂等写入一条待办。返回 (task_id, 是否新建)。

    幂等键：``(specimen_id, kind, planned_on)``。

    ★ 为什么这样定键：日程是「算出来的」，用户可能天天点「生成养护计划」。
      如果每次都 INSERT，同一天会堆出三条一样的「龟背竹 · 浇水」，
      日历会烂掉。所以：
        · 已存在且**未完成** → 更新标题/依据（刷新方案），不算新建
        · 已存在且**已完成**  → 保留（用户打过卡了，别覆盖成待办）
        · 不存在              → 新建
    """
    sid = data.get("specimen_id") or None
    kind = data.get("kind") or "浇水"
    planned = data.get("planned_on") or today()
    title = data.get("title") or "未命名待办"
    note = data.get("note") or ""

    existing = _row(
        "SELECT id, status FROM plant_tasks "
        "WHERE IFNULL(specimen_id,0)=? AND kind=? AND planned_on=? "
        "ORDER BY id LIMIT 1",
        (int(sid or 0), kind, planned))
    if existing:
        if existing.get("status") == "已完成":
            return int(existing["id"]), False
        # ★ 保留可能存在的打卡快照（[care-snapshot] 行）——
        #   重新生成日程不应该把「打卡前的原值」冲掉，
        #   否则用户打卡 → 又点了一次生成 → 再撤销，就还原不回去了。
        old_note = str((_row("SELECT note FROM plant_tasks WHERE id=?",
                             (existing["id"],)) or {}).get("note") or "")
        keep = [ln for ln in old_note.splitlines() if SNAP_MARK in ln]
        merged = note
        if keep:
            merged = (note + "\n" + "\n".join(keep)).strip() if note else "\n".join(keep)
        db.execute(
            "UPDATE plant_tasks SET title=?, note=? WHERE id=?",
            (title, merged, existing["id"]))
        return int(existing["id"]), False

    tid = create_task({
        "specimen_id": sid, "title": title, "kind": kind,
        "planned_on": planned, "status": "待办", "note": note,
    })
    return tid, True


def complete_task(tid: int, status: str = "已完成") -> None:
    db.execute(
        "UPDATE plant_tasks SET status=?, done_at=? WHERE id=?",
        (status, now(), tid),
    )


# ================================================================
# 5.1 ★★ 打卡闭环 —— 打卡时同时写养护记录 + 回写档案
# ================================================================

#: 任务类型 → 养护记录类型。必须落在 CARE_TYPES 里。
_TASK_CARE_TYPE = {
    "浇水": "浇水",
    "施肥": "施肥",
    "换盆": "换盆",
    "修剪": "修剪",
    "喷药": "喷药",
    "除虫": "喷药",
    "喷雾": "其它",
    "松土": "松土",
    "检查": "其它",
    "观察": "其它",
    "其它": "其它",
}


#: 打卡时把档案原值快照进任务 note 的标记
SNAP_MARK = "[care-snapshot]"


def _read_snapshot(note: str, col: str) -> str | None:
    """从任务 note 的快照里读回某个字段的原值。读不到返回 None。"""
    if not col:
        return None
    for line in str(note or "").splitlines():
        if SNAP_MARK not in line:
            continue
        body = line.split(SNAP_MARK, 1)[1].strip()
        if body.startswith(col + "="):
            return body[len(col) + 1:].strip()
    return None


def check_in_task(tid: int, amount: str = "", note: str = "",
                  happened_on: str = "", tx: "_Tx | None" = None) -> dict[str, Any]:
    """★ 打卡：完成任务 + 写养护记录 + 回写档案的「最近一次」。

    这是整个闭环的关键一环：
        完成待办  →  写 plant_care_logs  →  更新 last_watered / last_fertilized
                                          →  下次 compute_plan 的
                                             「距上次浇水 N 天」才算得准

    ★ 不做回写的话，档案里的 last_watered 永远停在旧日期，
      计划会一直说「今天该浇了」—— 用户打多少次卡都没用。

    ★★ ``tx`` 参数（★ 2026-12-07 新增）：
       传一个事务对象 → 所有写都走那一个连接（批量打卡用）。
       不传 → 走 ``db.execute()``（每条语句一个事务，行为不变）。

    返回 {ok, task, log_id, specimen, streak, undone}
    """
    # ★ 写操作统一走这个闭包：有 tx 用 tx，没有就退回 db.execute
    def _w(sql: str, params: tuple = ()) -> int:
        if tx is not None:
            return tx.execute(sql, params)
        return db.execute(sql, params)

    def _r(sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        if tx is not None:
            return tx.query(sql, params)
        return _rows(sql, params)

    def _r1(sql: str, params: tuple = ()) -> dict[str, Any] | None:
        if tx is not None:
            return tx.query_one(sql, params)
        return _row(sql, params)

    task = _r1(
        "SELECT t.*, s.name AS specimen_name FROM plant_tasks t "
        "LEFT JOIN plant_specimens s ON s.id=t.specimen_id WHERE t.id=?", (tid,))
    if not task:
        return {"ok": False, "error": "找不到这条待办"}

    sid = task.get("specimen_id")
    kind = str(task.get("kind") or "其它")
    care_type = _TASK_CARE_TYPE.get(kind, "其它")
    # ★ 打卡日期默认取**今天**，不是任务的 planned_on。
    #   原因：planned_on 可能是**未来**日期（比如今天 12/04，
    #   提前把 12/07 的浇水任务打了卡）。若把 last_watered 写成 12/07，
    #   compute_plan 会判定「记录日期在未来 → 当成没记过」，
    #   water_due_in 直接变 None —— 倒计时反而丢了，比不打卡还糟。
    #   「我今天真的浇了水」→ 记录今天，这才符合「打卡记录」的语义。
    happened = happened_on or today()

    # 幂等：已完成的任务再打一次卡，不重复写养护记录
    if task.get("status") == "已完成":
        return {"ok": True, "task": task, "log_id": 0, "already": True,
                "specimen": _r1("SELECT * FROM plant_specimens WHERE id=?",
                                (int(sid),)) if sid else None,
                "streak": checkin_streak(tx=tx)}

    # ① 任务标记完成
    _w("UPDATE plant_tasks SET status=?, done_at=? WHERE id=?",
       ("已完成", now(), tid))

    # ② ★ 快照档案原值 —— 撤销打卡时要**精确还原**它。
    #    （不能靠「删掉日志后再找上一条」：那条可能就是唯一一条，
    #      还原结果会是空串，比撤销前更糟。）
    #    ★★★ 必须在写养护记录**之前**取快照 ——
    #       create_care_log() 会顺手把 last_watered 改成今天，
    #       取晚了快照到的是「已经被改过的值」，撤销就还原不回去了。
    prev_col = ""
    prev_val = ""
    if sid:
        prev_col = ("last_watered" if care_type == "浇水" else
                    "last_fertilized" if care_type == "施肥" else "")
        if prev_col:
            prev = _r1("SELECT * FROM plant_specimens WHERE id=?", (int(sid),)) or {}
            prev_val = str(prev.get(prev_col) or "")
    snap = f"[care-snapshot] {prev_col}={prev_val}"
    # ★ 先清掉可能存在的旧快照再写新的 —— 否则同一条任务反复打卡会
    #   叠出多行 [care-snapshot]，读取时只会认到最后一行（可能不是最新的）。
    base_note = "\n".join(
        ln for ln in str(task.get("note") or "").splitlines()
        if SNAP_MARK not in ln).strip()
    _w("UPDATE plant_tasks SET note=? WHERE id=?",
       (f"{base_note}\n{snap}" if base_note else snap, tid))

    # ③ 写养护记录
    log_id = 0
    if sid:
        log_id = _w(
            "INSERT INTO plant_care_logs (specimen_id, type, happened_on, amount, note, created_at) "
            "VALUES (?,?,?,?,?,?)",
            (sid, care_type, happened, amount or "",
             note or f"打卡完成：{task.get('title') or ''}", now()),
        )
        # ④ 回写档案的「最近一次」（浇水/施肥）
        col = ("last_watered" if care_type == "浇水" else
               "last_fertilized" if care_type == "施肥" else "")
        if col:
            _w(f"UPDATE plant_specimens SET {col}=?, updated_at=? WHERE id=?",
               (happened, now(), sid))

    # ⑤ 回写档案（换盆/修剪等不写档案字段的类型也更新 updated_at）
    specimen = None
    if sid:
        _w("UPDATE plant_specimens SET updated_at=? WHERE id=?", (now(), sid))
        specimen = _r1("SELECT * FROM plant_specimens WHERE id=?", (int(sid),))

    return {"ok": True,
            "task": _r1("SELECT t.*, s.name AS specimen_name FROM plant_tasks t "
                        "LEFT JOIN plant_specimens s ON s.id=t.specimen_id "
                        "WHERE t.id=?", (tid,)),
            "log_id": log_id,
            "specimen": specimen,
            "streak": checkin_streak(tx=tx)}


def check_in_batch(tids: Sequence[int]) -> dict[str, Any]:
    """★★ 批量打卡（「一键全部完成」）—— **一个连接、一个事务**。

    ★★ 这是「一键处理无法执行，有错误」的修复点：
       原来逐条走 ``check_in_task()`` → 每条 5 次 ``db.execute()``
       → 305 条 = 1525 个独立事务 → 369 秒 + ``database is locked``。

    ★ 现在：全部写在一个事务里，最后 commit 一次 → **秒级完成**。

    ★ 单条失败**不回滚整批**（用户要的是「能完成大部分」而不是「全崩」）：
      失败的那条记进 ``failed``，其余照常提交。
      → 实现方式：每条单独包一层 savepoint。
    """
    done: list[int] = []
    failed: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    t0 = time.time()

    try:
        with _Tx() as tx:
            for tid in tids:
                try:
                    tx.execute("SAVEPOINT one_task")
                    r = check_in_task(int(tid), tx=tx)
                    if r.get("ok"):
                        if r.get("already"):
                            skipped.append({"id": int(tid), "reason": "已经完成过了"})
                        else:
                            done.append(int(tid))
                        tx.execute("RELEASE one_task")
                    else:
                        tx.execute("ROLLBACK TO one_task")
                        tx.execute("RELEASE one_task")
                        failed.append({"id": int(tid),
                                       "error": r.get("error") or "失败"})
                except Exception as e:      # noqa: BLE001
                    try:
                        tx.execute("ROLLBACK TO one_task")
                        tx.execute("RELEASE one_task")
                    except Exception:       # noqa: BLE001
                        pass
                    failed.append({"id": int(tid), "error": f"{type(e).__name__}: {e}"})
            # ★ 全部写完，一次 commit
            tx.conn.commit()
            tx.ok = True
    except Exception as e:      # noqa: BLE001
        failed.append({"id": 0, "error": f"批量提交失败：{type(e).__name__}: {e}"})

    return {
        "ok": True,
        "count": len(done),
        "done": done,
        "skipped": skipped,
        "failed": failed,
        "elapsed": round(time.time() - t0, 2),
    }


def undo_check_in(tid: int) -> dict[str, Any]:
    """★ 撤销打卡：把任务退回「待办」，并撤销它写下的那条养护记录。

    ★ 为什么撤销也要回写档案：打卡时把 last_watered 改成了今天，
      撤销后必须**恢复成上一条记录的时间**，否则「下次该浇」会凭空多出 30 天。
    """
    task = find_task(tid)
    if not task:
        return {"ok": False, "error": "找不到这条待办"}
    if task.get("status") != "已完成":
        return {"ok": True, "task": task, "undone": False,
                "streak": checkin_streak()}

    sid = task.get("specimen_id")
    kind = str(task.get("kind") or "其它")
    care_type = _TASK_CARE_TYPE.get(kind, "其它")
    done_at = str(task.get("done_at") or "")
    done_day = done_at[:10]

    # 找这条任务打卡时写下的养护记录（时间最接近 done_at 的那一条）
    removed = 0
    if sid:
        rows = _rows(
            "SELECT id, happened_on FROM plant_care_logs "
            "WHERE specimen_id=? AND type=? "
            "  AND IFNULL(note,'') LIKE ? "
            "ORDER BY id DESC LIMIT 1",
            (sid, care_type, f"%{task.get('title') or ''}%"))
        if not rows:
            # 退回按「打卡当天 + 类型」找
            rows = _rows(
                "SELECT id, happened_on FROM plant_care_logs "
                "WHERE specimen_id=? AND type=? AND happened_on>=? "
                "ORDER BY id DESC LIMIT 1",
                (sid, care_type, done_day or task.get("planned_on") or ""))
        if rows:
            db.execute("DELETE FROM plant_care_logs WHERE id=?", (rows[0]["id"],))
            removed = 1

    # 任务退回待办
    db.execute("UPDATE plant_tasks SET status='待办', done_at='' WHERE id=?", (tid,))

    # ★ 回写档案的 last_watered / last_fertilized —— 恢复成**打卡前的原值**。
    #   优先从任务 note 里的快照读（精确）；快照没有再退回「找上一条日志」。
    if sid:
        col = "last_watered" if care_type == "浇水" else (
            "last_fertilized" if care_type == "施肥" else None)
        snap_val = _read_snapshot(str(task.get("note") or ""), col)
        if col:
            if snap_val is None:
                prev = _row(
                    f"SELECT happened_on FROM plant_care_logs "
                    f"WHERE specimen_id=? AND type=? "
                    f"ORDER BY happened_on DESC, id DESC LIMIT 1",
                    (sid, care_type))
                snap_val = str(prev["happened_on"]) if prev else ""
            db.execute(
                f"UPDATE plant_specimens SET {col}=?, updated_at=? WHERE id=?",
                (snap_val, now(), sid))
        else:
            db.execute("UPDATE plant_specimens SET updated_at=? WHERE id=?",
                       (now(), sid))

    # 清掉快照（避免同一条任务重复打卡时快照叠加）
    if task.get("note"):
        cleaned = "\n".join(
            ln for ln in str(task["note"]).splitlines()
            if SNAP_MARK not in ln).strip()
        db.execute("UPDATE plant_tasks SET note=? WHERE id=?", (cleaned, tid))

    return {"ok": True, "task": find_task(tid), "removed_logs": removed,
            "specimen": get_specimen(int(sid)) if sid else None,
            "streak": checkin_streak()}


def checkin_streak(tx: "_Tx | None" = None) -> dict[str, Any]:
    """★ 打卡激励数据：连续打卡天数 + 本周完成率。

    「连续」的定义：**有完成记录的那一天算一天**。
    口径：以 done_at 的日期为准，往回数连续的自然日；
    今天还没打卡但昨天打了 → 连续天数仍然是昨天为止的连续值
    （不惩罚「今天还没做」）。

    ★ ``tx`` 参数：批量打卡时复用同一个连接读（省一次建连）。
    """
    sql = ("SELECT DISTINCT substr(done_at,1,10) AS d FROM plant_tasks "
           "WHERE status='已完成' AND IFNULL(done_at,'')!=''")
    rows = tx.query(sql) if tx is not None else _rows(sql)
    days = sorted({str(r["d"]) for r in rows if r["d"]})
    if not days:
        return {"streak": 0, "best": 0, "total_days": 0,
                "week_done": 0, "week_total": 0, "week_rate": 0,
                "today_done": False, "last_day": ""}

    day_set = set(days)
    d0 = date.fromisoformat(days[-1])

    # 从最后一天往回数连续
    streak = 0
    cur = d0
    while cur.isoformat() in day_set:
        streak += 1
        cur -= timedelta(days=1)
    best = streak
    # 最长连续（扫一遍全序列）
    run = 0
    prev: date | None = None
    for ds in days:
        cd = date.fromisoformat(ds)
        if prev is not None and (cd - prev).days == 1:
            run += 1
        else:
            run = 1
        best = max(best, run)
        prev = cd

    # 本周（周一~周日）
    today_d = date.today()
    wstart = today_d - timedelta(days=today_d.weekday())
    wend = wstart + timedelta(days=6)
    week_total = _count(
        "SELECT COUNT(*) AS n FROM plant_tasks "
        "WHERE planned_on BETWEEN ? AND ?", (wstart.isoformat(), wend.isoformat()))
    week_done = _count(
        "SELECT COUNT(*) AS n FROM plant_tasks "
        "WHERE status='已完成' AND substr(done_at,1,10) BETWEEN ? AND ?",
        (wstart.isoformat(), wend.isoformat()))
    rate = round(week_done * 100.0 / week_total) if week_total else 0

    return {
        "streak": streak,
        "best": best,
        "total_days": len(days),
        "week_done": week_done,
        "week_total": week_total,
        "week_rate": rate,
        "today_done": today_d.isoformat() in day_set,
        "last_day": days[-1],
    }


def _count(sql: str, params: tuple = ()) -> int:
    """跑一条 COUNT 查询，返回整数。

    ★ 注意：``db.query_one`` 返回的是 ``sqlite3.Row``，**没有 .get()**
      （dict 才有）。所以这里只能用下标访问。
    """
    r = db.query_one(sql, params)
    if not r:
        return 0
    try:
        return int(r["n"])
    except (IndexError, KeyError, TypeError, ValueError):
        return 0


def delete_task(tid: int) -> None:
    db.execute("DELETE FROM plant_tasks WHERE id=?", (tid,))


def today_tasks() -> list[dict[str, Any]]:
    return list_tasks(start=today(), end=today())


def overdue_tasks() -> list[dict[str, Any]]:
    return _rows(
        "SELECT t.*, s.name AS specimen_name FROM plant_tasks t "
        "LEFT JOIN plant_specimens s ON s.id=t.specimen_id "
        "WHERE t.status='待办' AND t.planned_on < ? ORDER BY t.planned_on",
        (today(),),
    )


# ================================================================
# 6. 问题记录
# ================================================================

def list_issues(status: str = "") -> list[dict[str, Any]]:
    sql = ("SELECT i.*, s.name AS specimen_name FROM plant_issues i "
           "LEFT JOIN plant_specimens s ON s.id=i.specimen_id WHERE 1=1")
    params: list[Any] = []
    if status:
        sql += " AND i.status=?"
        params.append(status)
    sql += " ORDER BY CASE i.status WHEN '待处理' THEN 0 WHEN '处理中' THEN 1 ELSE 2 END, i.id DESC"
    return _rows(sql, tuple(params))


def create_issue(data: dict[str, Any]) -> int:
    return db.execute(
        "INSERT INTO plant_issues (specimen_id, title, pest, part, severity, symptom, "
        "plan, status, photo, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (data.get("specimen_id") or None,
         data.get("title", "未命名问题"),
         data.get("pest", ""), data.get("part", ""),
         data.get("severity") or "轻微",
         data.get("symptom", ""), data.get("plan", ""),
         data.get("status") or "待处理",
         data.get("photo", ""), now(), now()),
    )


def update_issue(iid: int, data: dict[str, Any]) -> None:
    sets, params = [], []
    for k in ("title", "pest", "part", "severity", "symptom", "plan", "status",
              "photo", "specimen_id", "resolved_on"):
        if k in data:
            sets.append(f"{k}=?")
            params.append(data[k])
    if not sets:
        return
    sets.append("updated_at=?")
    params.append(now())
    params.append(iid)
    db.execute(f"UPDATE plant_issues SET {', '.join(sets)} WHERE id=?", tuple(params))


def delete_issue(iid: int) -> None:
    db.execute("DELETE FROM plant_issues WHERE id=?", (iid,))


# ================================================================
# 7. 知识卡
# ================================================================

def list_knowledge(q: str = "", category: str = "") -> list[dict[str, Any]]:
    sql = "SELECT * FROM plant_knowledge WHERE 1=1"
    params: list[Any] = []
    if q:
        sql += " AND (title LIKE ? OR body LIKE ? OR tags LIKE ?)"
        params.extend([f"%{q}%", f"%{q}%", f"%{q}%"])
    if category:
        sql += " AND category=?"
        params.append(category)
    sql += " ORDER BY id DESC"
    return _rows(sql, tuple(params))


def get_knowledge(kid: int) -> dict[str, Any] | None:
    return _row("SELECT * FROM plant_knowledge WHERE id=?", (kid,))


def create_knowledge(data: dict[str, Any]) -> int:
    return db.execute(
        "INSERT INTO plant_knowledge (title, category, body, tags, source, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?)",
        (data.get("title", "未命名知识卡"),
         data.get("category") or "基础",
         data.get("body", ""), data.get("tags", ""),
         data.get("source", ""), now(), now()),
    )


def update_knowledge(kid: int, data: dict[str, Any]) -> None:
    sets, params = [], []
    for k in ("title", "category", "body", "tags", "source"):
        if k in data:
            sets.append(f"{k}=?")
            params.append(data[k])
    if not sets:
        return
    sets.append("updated_at=?")
    params.append(now())
    params.append(kid)
    db.execute(f"UPDATE plant_knowledge SET {', '.join(sets)} WHERE id=?", tuple(params))


def delete_knowledge(kid: int) -> None:
    db.execute("DELETE FROM plant_knowledge WHERE id=?", (kid,))


# ================================================================
# 8. 养花报告
# ================================================================

def list_reports(limit: int = 30) -> list[dict[str, Any]]:
    out = _rows(
        "SELECT * FROM plant_reports ORDER BY created_at DESC LIMIT ?", (limit,))
    for r in out:
        try:
            r["stats"] = json.loads(r.get("stats") or "{}")
        except (json.JSONDecodeError, TypeError):
            r["stats"] = {}
    return out


def get_report(rid: int) -> dict[str, Any] | None:
    r = _row("SELECT * FROM plant_reports WHERE id=?", (rid,))
    if r:
        try:
            r["stats"] = json.loads(r.get("stats") or "{}")
        except (json.JSONDecodeError, TypeError):
            r["stats"] = {}
    return r


def create_report(period: str, start_on: str, end_on: str,
                  stats: dict[str, Any], analysis: str = "",
                  provider: str = "", model: str = "") -> int:
    return db.execute(
        "INSERT INTO plant_reports (period, start_on, end_on, stats, analysis, provider, model, created_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (period, start_on, end_on, json.dumps(stats, ensure_ascii=False),
         analysis, provider, model, now()),
    )


def delete_report(rid: int) -> None:
    db.execute("DELETE FROM plant_reports WHERE id=?", (rid,))


def period_bounds(period: str) -> tuple[str, str]:
    """周期 → (起, 止)。"""
    today_d = date.today()
    if period == "本周":
        start = today_d - timedelta(days=today_d.weekday())
        return start.isoformat(), today_d.isoformat()
    if period == "本月":
        start = today_d.replace(day=1)
        return start.isoformat(), today_d.isoformat()
    if period == "最近30天":
        return (today_d - timedelta(days=29)).isoformat(), today_d.isoformat()
    if period == "最近90天":
        return (today_d - timedelta(days=89)).isoformat(), today_d.isoformat()
    if period == "今年":
        return today_d.replace(month=1, day=1).isoformat(), today_d.isoformat()
    # 默认：最近30天
    return (today_d - timedelta(days=29)).isoformat(), today_d.isoformat()


PERIODS = ("本周", "本月", "最近30天", "最近90天", "今年")


def build_report_stats(start_on: str, end_on: str) -> dict[str, Any]:
    """汇总周期内的养护数据（纯统计，不含 AI）。"""
    p = (start_on, end_on)

    care_by_type = _rows(
        "SELECT type, COUNT(*) AS n FROM plant_care_logs "
        "WHERE happened_on BETWEEN ? AND ? GROUP BY type", p)
    care_total = sum(r["n"] for r in care_by_type)

    health = _rows(
        "SELECT level, COUNT(*) AS n FROM plant_health_observations "
        "WHERE observed_on BETWEEN ? AND ? GROUP BY level", p)
    health_total = sum(r["n"] for r in health)
    avg_score = db.query_one(
        "SELECT AVG(score) AS s FROM plant_health_observations "
        "WHERE observed_on BETWEEN ? AND ?", p)

    diaries = db.query_one(
        "SELECT COUNT(*) AS n FROM plant_diaries WHERE written_on BETWEEN ? AND ?", p)
    issues_opened = db.query_one(
        "SELECT COUNT(*) AS n FROM plant_issues "
        "WHERE date(created_at) BETWEEN ? AND ?", p)
    issues_resolved = db.query_one(
        "SELECT COUNT(*) AS n FROM plant_issues "
        "WHERE resolved_on BETWEEN ? AND ? AND resolved_on != ''", p)
    tasks_done = db.query_one(
        "SELECT COUNT(*) AS n FROM plant_tasks "
        "WHERE status='已完成' AND date(done_at) BETWEEN ? AND ?", p)
    tasks_pending = db.query_one(
        "SELECT COUNT(*) AS n FROM plant_tasks WHERE status='待办'")

    by_specimen = _rows(
        "SELECT s.name AS name, s.status AS status, "
        "  (SELECT COUNT(*) FROM plant_care_logs c "
        "     WHERE c.specimen_id=s.id AND c.happened_on BETWEEN ? AND ?) AS care, "
        "  (SELECT COUNT(*) FROM plant_health_observations h "
        "     WHERE h.specimen_id=s.id AND h.observed_on BETWEEN ? AND ?) AS health "
        "FROM plant_specimens s WHERE s.archived=0 ORDER BY care DESC, health DESC",
        (start_on, end_on, start_on, end_on),
    )

    return {
        "start_on": start_on,
        "end_on": end_on,
        "specimen_total": specimen_stats()["total"],
        "care_total": care_total,
        "care_by_type": {r["type"]: r["n"] for r in care_by_type},
        "health_total": health_total,
        "health_by_level": {r["level"]: r["n"] for r in health},
        "avg_score": round(avg_score["s"] or 0, 1),
        "diary_count": diaries["n"] if diaries else 0,
        "issues_opened": issues_opened["n"] if issues_opened else 0,
        "issues_resolved": issues_resolved["n"] if issues_resolved else 0,
        "tasks_done": tasks_done["n"] if tasks_done else 0,
        "tasks_pending": tasks_pending["n"] if tasks_pending else 0,
        "by_specimen": by_specimen,
    }


def report_prompt(period: str, start_on: str, end_on: str,
                  stats: dict[str, Any]) -> str:
    """把统计拼成给 LLM 的提示词。"""
    lines = [
        f"你是一位资深园艺师，正在为用户的「植物看台」写一份{period}养护报告（"
        f"{start_on} 至 {end_on}）。",
        "",
        "以下是这段周期的统计事实，请只用这些事实做判断，不要编造：",
        f"- 在养植物总数：{stats.get('specimen_total', 0)} 株",
        f"- 养护动作合计：{stats.get('care_total', 0)} 次",
        f"  · 分类：{stats.get('care_by_type')}",
        f"- 健康观察 {stats.get('health_total', 0)} 次，"
        f"平均健康分 {stats.get('avg_score', 0)}/100",
        f"  · 等级分布：{stats.get('health_by_level')}",
        f"- 成长日记 {stats.get('diary_count', 0)} 篇",
        f"- 新增问题 {stats.get('issues_opened', 0)} 个，"
        f"已解决 {stats.get('issues_resolved', 0)} 个",
        f"- 完成待办 {stats.get('tasks_done', 0)} 项，"
        f"当前待办 {stats.get('tasks_pending', 0)} 项",
        "",
        "各株表现（名称 / 状态 / 养护次数 / 观察次数）：",
    ]
    for s in stats.get("by_specimen", []):
        lines.append(f"  · {s['name']} / {s['status']} / {s['care']} 次 / {s['health']} 次")
    lines += [
        "",
        "请输出一份中文报告，结构如下（用 Markdown，不要写客套话）：",
        "1. **一句话总评** —— 这段时间整体养护状况。",
        "2. **值得表扬的** —— 哪些做得好的，点名具体植物。",
        "3. **需要改进的** —— 点出具体植物和具体问题，给出可执行的改进动作。",
        "4. **下阶段养护建议** —— 3 条以内，按优先级排。",
        "",
        "要求：所有结论必须能对应到上面的统计事实；没有数据的不要编。",
    ]
    return "\n".join(lines)


# ================================================================
# 9. 用户档案（住址 / 气候偏好）
# ================================================================

PROFILE_FIELDS = (
    "name", "address", "city", "latitude", "longitude",
    "climate", "care_style", "watering_style", "note",
)


def get_profile() -> dict[str, Any] | None:
    """取用户档案（单行，取最新一条）。"""
    return _row("SELECT * FROM plant_profiles ORDER BY id DESC LIMIT 1")


def save_profile(data: dict[str, Any]) -> int:
    """新增或更新用户档案（只保留一条）。

    ★ 2026-11-30 修「位置写入无法保存」的根因：
      原来这里用 ``{k: data.get(k, "") for k in PROFILE_FIELDS}``，
      **请求体里没带的字段一律被写成空串**。
      前端改住址时只 PUT 了 ``{"address": ...}``，
      于是 name / city / care_style 全被冲成空 —— 看起来就是
      「保存了之后档案里的东西全没了」。

      现在改成**合并语义**：请求体里出现的字段才覆盖，
      没出现的字段保留原值。只有显式传空串才算「用户要清空它」。
    """
    existing = get_profile()
    payload: dict[str, Any] = {}
    for k in PROFILE_FIELDS:
        if k in data:
            payload[k] = data.get(k, "")
        elif existing:
            payload[k] = existing.get(k, "")
        else:
            payload[k] = ""

    for k in ("latitude", "longitude"):
        try:
            payload[k] = float(payload.get(k) or 0)
        except (TypeError, ValueError):
            payload[k] = 0.0

    existing = get_profile()
    if existing:
        sets = ", ".join(f"{k}=?" for k in PROFILE_FIELDS)
        db.execute(
            f"UPDATE plant_profiles SET {sets}, updated_at=? WHERE id=?",
            tuple(payload[k] for k in PROFILE_FIELDS) + (now(), existing["id"]),
        )
        return int(existing["id"])

    cols = ", ".join(PROFILE_FIELDS)
    ph = ", ".join(["?"] * len(PROFILE_FIELDS))
    return db.execute(
        f"INSERT INTO plant_profiles ({cols}, created_at, updated_at) "
        f"VALUES ({ph}, ?, ?)",
        tuple(payload[k] for k in PROFILE_FIELDS) + (now(), now()),
    )


# ================================================================
# 10. AI 识别记录
# ================================================================

RECOGNITION_FIELDS = (
    "specimen_id", "photo", "plant_name", "scientific_name", "family",
    "confidence", "soil_status", "pot_type", "light_advice",
    "water_freq_days", "fert_freq_days", "humidity_need", "diseases",
    "location_advice", "recognize_note", "weather", "address_used",
    "suggestion", "raw", "provider", "model", "degraded",
)


def create_recognition(data: dict[str, Any]) -> int:
    payload = {k: data.get(k, "") for k in RECOGNITION_FIELDS}
    payload["specimen_id"] = data.get("specimen_id") or None
    payload["confidence"] = float(data.get("confidence") or 0)
    payload["water_freq_days"] = int(data.get("water_freq_days") or 0)
    payload["fert_freq_days"] = int(data.get("fert_freq_days") or 0)
    payload["degraded"] = 1 if data.get("degraded") else 0
    cols = ", ".join(RECOGNITION_FIELDS)
    ph = ", ".join(["?"] * len(RECOGNITION_FIELDS))
    return db.execute(
        f"INSERT INTO plant_ai_recognitions ({cols}, created_at) "
        f"VALUES ({ph}, ?)",
        tuple(payload[k] for k in RECOGNITION_FIELDS) + (now(),),
    )


def get_recognition(rid: int) -> dict[str, Any] | None:
    return _row("SELECT * FROM plant_ai_recognitions WHERE id=?", (rid,))


def list_recognitions(specimen_id: int | None = None,
                      limit: int = 30) -> list[dict[str, Any]]:
    if specimen_id:
        return _rows(
            "SELECT * FROM plant_ai_recognitions WHERE specimen_id=? "
            "ORDER BY id DESC LIMIT ?", (specimen_id, limit))
    return _rows(
        "SELECT * FROM plant_ai_recognitions ORDER BY id DESC LIMIT ?", (limit,))


def link_recognition_to_specimen(rid: int, sid: int) -> None:
    """把识别记录挂到植物档案上。"""
    db.execute("UPDATE plant_ai_recognitions SET specimen_id=? WHERE id=?",
               (sid, rid))
    db.execute("UPDATE plant_specimens SET ai_recog_id=?, updated_at=? WHERE id=?",
               (rid, now(), sid))


# ================================================================
# 概览
# ================================================================

def overview() -> dict[str, Any]:
    st = specimen_stats()
    return {
        "stats": st,
        "streak": checkin_streak(),
        "today_tasks": today_tasks(),
        "overdue": overdue_tasks(),
        "recent_care": list_care_logs(limit=6),
        "recent_health": list_health(limit=6),
        "recent_diaries": list_diaries(limit=4),
        "open_issues": [i for i in list_issues() if i["status"] != "已解决"][:5],
        "reports": list_reports(limit=5),
        "profile": get_profile() or {},
    }
