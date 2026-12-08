"""会议录音模块 · 工作台统一数据库读写层。

模块的**真源**仍是 ``_meta/*.data.json``（换版式不用重跑 LLM，快），
但每次落盘都会**同步写入工作台统一数据库** ``data/hub.db``：

    meeting_sessions     会议主表
    meeting_transcripts  转写分段
    meeting_highlights   提炼要点
    meeting_speakers     说话人 / 声纹

这样工作台层面就能统一查询所有会议数据，模块行为也不变。

用法：
    from store import save_session

    save_session(base, data, html_path="", md_path="", txt_path="", audio_path="")
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any

import mpaths

# 从工作台根导入 hub.db
HUB_ROOT = mpaths.HUB_ROOT
if str(HUB_ROOT) not in sys.path:
    sys.path.insert(0, str(HUB_ROOT))

from hub import db   # noqa: E402


SESSION_COLS = [
    "base", "title", "meta_date", "meeting_type", "topic", "summary",
    "asr_provider", "asr_model", "style", "variant", "duration_sec",
    "speaker_count", "html_path", "md_path", "txt_path", "audio_path",
    "payload_json", "transcript_text", "star", "pin", "tags", "note",
    "source", "archived", "trashed",
]


def _safe_name(s: str) -> str:
    s = re.sub(r'[\\/:*?"<>|]+', "-", str(s or "")).strip()
    return re.sub(r"\s+", " ", s)[:80] or "会议纪要"


def _doc_base(data: dict, meta_date: str = "") -> str:
    date = (data.get("meta_date") or meta_date or "")
    date = re.sub(r"[^\d\-]", "", str(date))[:10]
    return "%s %s" % (date, _safe_name(data.get("title") or "会议纪要"))


def _asr_info(data: dict) -> tuple[str, str]:
    extra = str(data.get("_meta_extra") or "")
    if "MiniMax" in extra:
        return "minimax", "asr-1.0"
    if "Whisper" in extra or "whisper" in extra:
        return "local", "faster-whisper"
    return "", ""


def _segments_of(data: dict) -> list[dict]:
    return [s for s in (data.get("_segments") or []) if isinstance(s, dict)]


def _speaker_rows(data: dict, session_id: int) -> list[tuple]:
    """从转写分段推导说话人（权重 = 发言字数占比）。"""
    segs = _segments_of(data)
    if not segs:
        return []
    chars: dict[str, int] = {}
    labels: dict[str, str] = {}
    for s in segs:
        sp = str(s.get("speaker") or "").strip()
        if not sp:
            continue
        chars[sp] = chars.get(sp, 0) + len(str(s.get("text") or ""))
        lb = s.get("speaker_labeled")
        is_labeled = bool(lb) if isinstance(lb, bool) \
            else str(lb).lower() in ("true", "1", "yes")
        if is_labeled and not sp.startswith("S"):
            labels[sp] = sp
    total = sum(chars.values()) or 1
    rows = []
    for sp, n in sorted(chars.items(), key=lambda kv: -kv[1]):
        rows.append((
            session_id, sp, labels.get(sp, ""),
            round(n / total, 4), 0, "[]", "", "", 0, "[]", 0.0, 0, "module",
        ))
    return rows


def _highlight_rows(data: dict, session_id: int) -> list[tuple]:
    rows: list[dict] = []

    def add(kind, group, title, content="", owner="", deadline="",
            priority="", label="", value=None, unit="", note=""):
        rows.append({"kind": kind, "group_name": group, "title": title,
                     "content": content, "owner": owner, "deadline": deadline,
                     "priority": priority, "label": label, "value": value,
                     "unit": unit, "note": note})

    def _num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    # ── parts：LLM 的动态内容块（最新结构，信息最全）──
    for part in (data.get("parts") or []):
        if not isinstance(part, dict):
            continue
        pname = str(part.get("name") or "")
        pnote = str(part.get("note") or "")
        if pnote:
            add("part", pname, pname, content=pnote)
        for b in (part.get("blocks") or []):
            if not isinstance(b, dict):
                continue
            btype = str(b.get("type") or "")
            btitle = str(b.get("title") or "")
            if btype == "metrics":
                for it in (b.get("items") or []):
                    if isinstance(it, dict):
                        add("metric", pname, btitle,
                            label=str(it.get("label") or ""),
                            value=_num(it.get("value")),
                            unit=str(it.get("unit") or ""),
                            note=str(it.get("note") or ""))
            elif btype == "text":
                add("text", pname, btitle, content=str(b.get("body") or ""))
            elif btype == "points":
                for it in (b.get("items") or []):
                    add("point", pname, btitle, content=str(it))
            elif btype == "table":
                for row in (b.get("rows") or []):
                    add("table", pname, btitle,
                        content=json.dumps(row, ensure_ascii=False))
            elif btype == "timeline":
                for it in (b.get("items") or []):
                    if isinstance(it, dict):
                        add("timeline", pname, btitle,
                            content=str(it.get("title") or it.get("text") or ""),
                            deadline=str(it.get("date") or it.get("time") or ""))
                    else:
                        add("timeline", pname, btitle, content=str(it))
            elif btype == "todo":
                for it in (b.get("items") or []):
                    if isinstance(it, dict):
                        add("todo", pname, btitle,
                            content=str(it.get("task") or it.get("text") or ""),
                            owner=str(it.get("owner") or ""),
                            deadline=str(it.get("deadline") or ""),
                            priority=str(it.get("priority") or ""))
            elif btype == "decision":
                for it in (b.get("items") or []):
                    if isinstance(it, dict):
                        add("decision", pname, btitle,
                            content=str(it.get("content") or it.get("text") or ""),
                            owner=str(it.get("owner") or ""))
                    else:
                        add("decision", pname, btitle, content=str(it))
            elif btype == "highlight":
                for it in (b.get("items") or []):
                    add("highlight", pname, btitle, content=str(it))
            else:
                if b.get("body"):
                    add(btype or "block", pname, btitle,
                        content=str(b.get("body") or ""))

    for k in (data.get("key_points") or []):
        add("key_point", "", "", content=str(k))
    for d in (data.get("decisions") or []):
        if isinstance(d, dict):
            add("decision", "", "", content=str(d.get("content") or ""),
                owner=str(d.get("owner") or ""))
        else:
            add("decision", "", "", content=str(d))
    for t in (data.get("todos") or []):
        if isinstance(t, dict):
            add("todo", "", str(t.get("task") or ""),
                content=str(t.get("task") or ""),
                owner=str(t.get("owner") or ""),
                deadline=str(t.get("deadline") or ""),
                priority=str(t.get("priority") or ""))
        else:
            add("todo", "", "", content=str(t))
    for r in (data.get("risks") or []):
        add("risk", "", "", content=str(r))
    for m in (data.get("metrics") or []):
        if isinstance(m, dict):
            add("metric", "", str(m.get("label") or ""),
                label=str(m.get("label") or ""), value=_num(m.get("value")),
                unit=str(m.get("unit") or ""), note=str(m.get("note") or ""))
    for mo in (data.get("modules") or []):
        if isinstance(mo, dict):
            name = str(mo.get("name") or "")
            for item in (mo.get("items") or []):
                add("module", name, "", content=str(item))
    for tl in (data.get("timeline") or []):
        if isinstance(tl, dict):
            add("timeline", "", str(tl.get("milestone") or ""),
                content=str(tl.get("milestone") or ""),
                deadline=str(tl.get("date") or ""))
    for dg in (data.get("diagrams") or []):
        if not isinstance(dg, dict):
            continue
        title = str(dg.get("title") or "")
        for it in (dg.get("items") or []):
            if isinstance(it, dict):
                add("diagram", title, "", label=str(it.get("label") or ""),
                    value=_num(it.get("value")), unit=str(it.get("unit") or ""),
                    note=str(it.get("note") or ""))
        for st in (dg.get("steps") or []):
            if isinstance(st, dict):
                add("diagram", title, "", label=str(st.get("label") or ""),
                    note=str(st.get("text") or st.get("value") or ""))
    for b in (data.get("blocks") or []):
        if isinstance(b, dict):
            add("block", str(b.get("type") or ""), str(b.get("title") or ""),
                content=json.dumps(b, ensure_ascii=False))

    out = []
    for i, r in enumerate(rows):
        out.append((session_id, r["kind"], r["group_name"], i, r["title"],
                    r["content"], r["owner"], r["deadline"], r["priority"],
                    r["label"], r["value"], r["unit"], r["note"]))
    return out


def save_session(base: str, data: dict, *, html_path: str = "", md_path: str = "",
                 txt_path: str = "", audio_path: str = "",
                 trashed: bool = False) -> int:
    """把一份纪要写入工作台统一数据库。返回 session_id。

    ★ 幂等：同一 base 覆盖更新（先删子表再插）。
    """
    base = _safe_name(base)
    segs = _segments_of(data)
    dur = 0.0
    spk = set()
    for s in segs:
        try:
            dur = max(dur, float(s.get("end") or 0))
        except (TypeError, ValueError):
            pass
        v = str(s.get("speaker") or "")
        if v:
            spk.add(v)

    asr_provider, asr_model = _asr_info(data)
    meta_date = str(data.get("meta_date") or "")
    if not meta_date:
        m = re.match(r"(\d{4}-\d{2}-\d{2})", base)
        meta_date = m.group(1) if m else ""

    payload = {k: v for k, v in data.items() if not k.startswith("_transcript")}
    payload["_meta_extra"] = data.get("_meta_extra", "")
    payload["_style"] = data.get("_style", "")
    payload["_variant"] = data.get("_variant", 0)

    # 转写全文：优先 data 里的，其次 txt 文件（模块把转写文本落在 .txt）
    transcript_text = str(data.get("_transcript_text") or "")
    if not transcript_text and txt_path:
        try:
            tp = Path(txt_path)
            if tp.exists() and tp.is_file():
                transcript_text = tp.read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
    if not transcript_text:
        # 兜底：把分段拼起来
        segs0 = _segments_of(data)
        if segs0:
            transcript_text = "".join(
                str(s.get("text") or "") for s in segs0)

    sess = {
        "base": base,
        "title": str(data.get("title") or base),
        "meta_date": meta_date,
        "meeting_type": str(data.get("meeting_type") or ""),
        "topic": str(data.get("topic") or ""),
        "summary": str(data.get("summary") or ""),
        "asr_provider": asr_provider,
        "asr_model": asr_model,
        "style": str(data.get("_style") or ""),
        "variant": int(data.get("_variant") or 0),
        "duration_sec": dur,
        "speaker_count": len(spk),
        "html_path": html_path,
        "md_path": md_path,
        "txt_path": txt_path,
        "audio_path": audio_path,
        "payload_json": json.dumps(payload, ensure_ascii=False),
        "transcript_text": transcript_text,
        "star": 0, "pin": 0, "tags": "", "note": "",
        "source": "module",
        "archived": 0,
        "trashed": 1 if trashed else 0,
    }

    try:
        db.migrate(verbose=False)
    except Exception:
        pass

    # 星标/置顶/标签沿用库里已有的（模块的 library.json 是另一份真源）
    old = db.query_one("SELECT star, pin, tags, note FROM meeting_sessions WHERE base=?",
                       (base,))
    if old:
        sess["star"] = old["star"]
        sess["pin"] = old["pin"]
        sess["tags"] = old["tags"]
        sess["note"] = old["note"]

    sql = ("INSERT INTO meeting_sessions (%s) VALUES (%s) "
           "ON CONFLICT(base) DO UPDATE SET %s"
           % (", ".join(SESSION_COLS),
              ", ".join("?" * len(SESSION_COLS)),
              ", ".join("%s=excluded.%s" % (c, c) for c in SESSION_COLS if c != "base")))
    row = db.query_one("SELECT id FROM meeting_sessions WHERE base=?", (base,))
    if row:
        db.execute(sql, [sess.get(c) for c in SESSION_COLS])
        sid = int(row["id"])
    else:
        sid = db.execute(sql, [sess.get(c) for c in SESSION_COLS])

    # 子表：先清后插
    db.execute("DELETE FROM meeting_transcripts WHERE session_id=?", (sid,))
    trows = []
    for i, s in enumerate(segs):
        sp = str(s.get("speaker") or "")
        lb = s.get("speaker_labeled")
        is_labeled = bool(lb) if isinstance(lb, bool) \
            else str(lb).lower() in ("true", "1", "yes")
        speaker_name = sp if (is_labeled and not sp.startswith("S")) else ""
        trows.append((sid, i, float(s.get("start") or 0), float(s.get("end") or 0),
                      sp, speaker_name, str(s.get("text") or "")))
    if trows:
        db.execute_many(
            "INSERT INTO meeting_transcripts "
            "(session_id, seq, start_sec, end_sec, speaker, speaker_name, text) "
            "VALUES (?,?,?,?,?,?,?)", trows)

    db.execute("DELETE FROM meeting_highlights WHERE session_id=?", (sid,))
    hrows = _highlight_rows(data, sid)
    if hrows:
        db.execute_many(
            "INSERT INTO meeting_highlights "
            "(session_id, kind, group_name, ord, title, content, owner, "
            " deadline, priority, label, value, unit, note) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", hrows)

    # 说话人：已有 viewpoints 的保留（来自 people.json），只补缺的
    have = db.query_one("SELECT COUNT(*) n FROM meeting_speakers WHERE session_id=?",
                        (sid,))
    if not have or not have["n"]:
        srows = _speaker_rows(data, sid)
        if srows:
            db.execute_many(
                "INSERT INTO meeting_speakers "
                "(session_id, speaker, name, weight, viewpoint_count, viewpoints, "
                " evidence, engine, embed_dim, vectors, radius, sample_count, source) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", srows)

    return sid


# ===========================================================================
# ★★ 实时转写（边录边转写）运行态
# ---------------------------------------------------------------------------
# 数据形状：
#   {
#     "<recording_id>": {
#        "recording_id": "...",
#        "segments": [{"idx":0, "text":"...", "start":0.0, "end":150.0,
#                      "speakers": [...], "duration":150.0, "at":1700000000}],
#        "version": 3,
#        "base": "2026-12-05 会议纪要",
#        "meta": "会议主题；参会人",
#        "created_at": 1700000000,
#        "updated_at": 1700000000
#     }
#   }
# ★ 「覆盖」语义：segments 按 idx 建索引，重提交同一 idx = 替换该段，
#   不是追加。因此 cumulative_text 是「全部最新段落拼接」，
#   天然没有重复累加。
# ===========================================================================

LIVE_STATE_DIR = HUB_ROOT / "data" / "meeting" / "_live"
LIVE_STATE_FILE = LIVE_STATE_DIR / "live_state.json"

_LIVE_LOCK = threading.RLock()


def _live_state_path() -> Path:
    LIVE_STATE_DIR.mkdir(parents=True, exist_ok=True)
    return LIVE_STATE_FILE


def _load_live_state() -> dict:
    try:
        p = _live_state_path()
        if not p.exists():
            return {}
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_live_state(state: dict) -> bool:
    try:
        p = _live_state_path()
        tmp = str(p) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=1)
        os.replace(tmp, str(p))
        return True
    except Exception:
        return False


def live_get(recording_id: str) -> dict | None:
    """读某次录音的实时转写运行态（不存在返回 None）。"""
    rid = str(recording_id or "").strip()
    if not rid:
        return None
    with _LIVE_LOCK:
        st = _load_live_state()
    return st.get(rid)


def live_list() -> list[dict]:
    """列出全部实时转写运行态（按更新时间倒序）。"""
    with _LIVE_LOCK:
        st = _load_live_state()
    out = []
    for rid, v in st.items():
        if isinstance(v, dict):
            out.append(v)
    out.sort(key=lambda x: float(x.get("updated_at") or 0), reverse=True)
    return out


def live_upsert_segment(recording_id: str, chunk_index: int, text: str,
                        *, segments: list | None = None, duration: float = 0.0,
                        meta: str = "", base: str = "") -> dict:
    """写入/覆盖一段转写结果，返回该 recording 的**完整**运行态。

    ★ 覆盖：同一个 chunk_index 再次提交 → 替换该段（不追加）。
    ★ version 每次实际发生变化都 +1，前端据此判断「有新内容」。
    """
    rid = str(recording_id or "").strip()
    if not rid:
        raise ValueError("recording_id 不能为空")
    try:
        idx = int(chunk_index)
    except Exception:
        idx = 0
    now = time.time()
    with _LIVE_LOCK:
        st = _load_live_state()
        rec = st.get(rid)
        if not isinstance(rec, dict):
            rec = {"recording_id": rid, "segments": [], "version": 0,
                   "base": "", "meta": "", "created_at": now}
        segs = rec.get("segments")
        if not isinstance(segs, list):
            segs = []
        by_idx = {int(s.get("idx") or 0): s for s in segs
                  if isinstance(s, dict)}
        old = by_idx.get(idx)
        new_seg = {
            "idx": idx,
            "text": str(text or ""),
            "start": (old or {}).get("start", 0.0),
            "end": (old or {}).get("end", 0.0),
            "duration": float(duration or 0),
            "at": now,
        }
        if segments:
            # 段落级明细（带说话人 / 时间戳）
            new_seg["segments"] = segments
        by_idx[idx] = new_seg
        ordered = [by_idx[k] for k in sorted(by_idx.keys())]
        changed = (not old) or (str(old.get("text") or "") != new_seg["text"])
        if changed:
            rec["version"] = int(rec.get("version") or 0) + 1
        rec["segments"] = ordered
        rec["updated_at"] = now
        if meta:
            rec["meta"] = str(meta)
        if base:
            rec["base"] = str(base)
        st[rid] = rec
        _save_live_state(st)
        return dict(rec)


def live_set_base(recording_id: str, base: str, version: int | None = None) -> dict:
    """只更新 base（纪要文件名），不动段落。"""
    rid = str(recording_id or "").strip()
    if not rid:
        raise ValueError("recording_id 不能为空")
    now = time.time()
    with _LIVE_LOCK:
        st = _load_live_state()
        rec = st.get(rid)
        if not isinstance(rec, dict):
            rec = {"recording_id": rid, "segments": [], "version": 0,
                   "base": "", "meta": "", "created_at": now}
        rec["base"] = str(base or "")
        if version is not None:
            rec["version"] = int(version)
        rec["updated_at"] = now
        st[rid] = rec
        _save_live_state(st)
        return dict(rec)


def live_total_text(recording_id: str) -> str:
    """累计转写文本 = 全部最新段落拼接（覆盖语义，不重复）。"""
    rec = live_get(recording_id)
    if not rec:
        return ""
    parts = []
    for s in rec.get("segments") or []:
        t = str((s or {}).get("text") or "").strip()
        if t:
            parts.append(t)
    return "\n".join(parts)


def live_delete(recording_id: str) -> bool:
    rid = str(recording_id or "").strip()
    if not rid:
        return False
    with _LIVE_LOCK:
        st = _load_live_state()
        if rid not in st:
            return False
        st.pop(rid, None)
        _save_live_state(st)
    return True


def delete_session(base: str) -> None:
    """删掉一场会议（子表靠外键级联）。"""
    db.execute("DELETE FROM meeting_sessions WHERE base=?", (base,))


def list_sessions(limit: int = 200) -> list[dict]:
    rows = db.query(
        "SELECT id, base, title, meta_date, meeting_type, speaker_count, "
        "duration_sec, star, pin, tags, trashed, source "
        "FROM meeting_sessions ORDER BY COALESCE(meta_date, base) DESC LIMIT ?",
        (limit,))
    return [dict(r) for r in rows]


def get_session(base: str) -> dict | None:
    r = db.query_one("SELECT * FROM meeting_sessions WHERE base=?", (base,))
    return dict(r) if r else None
