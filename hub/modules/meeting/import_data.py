#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""会议录音 · 老数据导入工作台统一数据库。

把老项目（~/Documents/会议纪要 等）的全部数据导入 ``data/hub.db``：

    会议纪要/_meta/*.data.json   → meeting_sessions + meeting_transcripts + meeting_highlights
    会议纪要/_meta/*.people.json → meeting_speakers
    会议纪要/_meta/library.json  → meeting_sessions 的 star/pin/tags/note
    会议纪要/_trash/*            → meeting_sessions（trashed=1）
    MeetingRecorder/voiceprints  → meeting_speakers（全局声纹人）
    模块内置 dictionary.py        → meeting_terms

用法：
    ~/AI-Hub/.venv/bin/python -m hub.modules.meeting.import_data --dry-run
    ~/AI-Hub/.venv/bin/python -m hub.modules.meeting.import_data

★ 不删任何源文件，只读。
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import sys
from pathlib import Path

# 让 `python hub/modules/meeting/import_data.py` 直接跑
sys.path.insert(0, str(Path(__file__).resolve().parent))

HUB_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(HUB_ROOT))

from hub import db                                    # noqa: E402
from hub.modules.meeting import mpaths                # noqa: E402


# ------------------------------------------------------------ 老数据源

LEGACY_OUTPUT_DIRS = [
    Path.home() / "Documents" / "会议纪要",
    Path.home() / "Library" / "Application Support" / "MeetingRecorder" / "会议纪要",
]
LEGACY_VOICEPRINT_DIR = (
    Path.home() / "Library" / "Application Support" / "MeetingRecorder" / "voiceprints"
)


def _legacy_output_dir() -> Path | None:
    for d in LEGACY_OUTPUT_DIRS:
        if d.exists():
            return d
    return None


def _read_json(path: Path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


# ------------------------------------------------------------ 采集


def collect_sessions() -> list[dict]:
    """扫描老输出目录，收集所有会议（含回收站）。"""
    out: list[dict] = []
    root = _legacy_output_dir()
    if not root:
        return out

    flags = _read_json(root / "_meta" / "library.json") or {}

    # 正常区
    for meta_file in sorted(glob.glob(str(root / "_meta" / "*.data.json"))):
        data = _read_json(Path(meta_file))
        if not isinstance(data, dict):
            continue
        base = Path(meta_file).name[:-len(".data.json")]
        out.append(_make_session(base, data, root, flags, trashed=False))

    # 回收站
    trash = root / "_trash"
    if trash.exists():
        for meta_file in sorted(glob.glob(str(trash / "*.data.json"))):
            data = _read_json(Path(meta_file))
            if not isinstance(data, dict):
                continue
            base = Path(meta_file).name[:-len(".data.json")]
            out.append(_make_session(base, data, trash, flags, trashed=True))

    return out


def _make_session(base: str, data: dict, root: Path,
                  flags: dict, *, trashed: bool) -> dict:
    fl = flags.get(base) or {}
    html = root / (base + ".html")
    md = root / (base + ".md")
    txt = root / (base + ".txt")
    audio = root / "audio" / (base + ".webm")
    if not audio.exists():
        cands = list((root / "audio").glob(base + ".*")) if (root / "audio").exists() else []
        audio = cands[0] if cands else Path("")
    people = _read_json(root / "_meta" / (base + ".people.json")) \
        or _read_json(root / (base + ".people.json")) or {}

    segs = data.get("_segments") or []
    dur = 0.0
    speakers = set()
    for s in segs:
        try:
            dur = max(dur, float(s.get("end") or 0))
        except (TypeError, ValueError):
            pass
        sp = str(s.get("speaker") or "")
        if sp:
            speakers.add(sp)

    asr_extra = str(data.get("_meta_extra") or "")
    asr_provider = ""
    asr_model = ""
    if "MiniMax" in asr_extra:
        asr_provider = "minimax"
        asr_model = "asr-1.0"
    elif "Whisper" in asr_extra or "whisper" in asr_extra:
        asr_provider = "local"
        asr_model = "faster-whisper"

    # 会议日期：优先 meta_date，缺失时从文件名主干开头取（YYYY-MM-DD）
    meta_date = str(data.get("meta_date") or "")
    if not meta_date:
        m = re.match(r"(\d{4}-\d{2}-\d{2})", base)
        meta_date = m.group(1) if m else ""

    return {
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
        "speaker_count": len(speakers),
        "html_path": str(html) if html.exists() else "",
        "md_path": str(md) if md.exists() else "",
        "txt_path": str(txt) if txt.exists() else "",
        "audio_path": str(audio) if str(audio) else "",
        "payload_json": json.dumps(data, ensure_ascii=False),
        "transcript_text": str(data.get("_transcript_text") or ""),
        "star": 1 if fl.get("star") else 0,
        "pin": 1 if fl.get("pin") else 0,
        "tags": ",".join(fl.get("tags") or []),
        "note": str(fl.get("note") or ""),
        "source": "legacy",
        "archived": 0,
        "trashed": 1 if trashed else 0,
        "_segments": segs,
        "_people": people,
        "_data": data,
    }


def collect_highlights(data: dict) -> list[dict]:
    """把一份纪要里的所有提炼内容拆成 highlights 行。

    复用 store 的解析逻辑（parts/blocks 动态内容块 + 扁平结构），
    保证「导入的老数据」和「模块新生成的」在库里长得一样。
    """
    import store as store_mod
    rows = store_mod._highlight_rows(data, 0)
    out = []
    for r in rows:
        out.append({
            "kind": r[1], "group_name": r[2], "ord": r[3], "title": r[4],
            "content": r[5], "owner": r[6], "deadline": r[7],
            "priority": r[8], "label": r[9], "value": r[10],
            "unit": r[11], "note": r[12],
        })
    return out


def _legacy_collect_highlights(data: dict) -> list[dict]:
    """（旧实现，保留作参考）"""
    # 第二套结构（blocks / parts）—— 有就一起收
    for i, b in enumerate(data.get("blocks") or []):
        if isinstance(b, dict):
            add("block", str(b.get("type") or ""), str(b.get("title") or ""),
                content=json.dumps(b, ensure_ascii=False))
    for i, p in enumerate(data.get("parts") or []):
        if isinstance(p, dict):
            add("part", str(p.get("type") or ""), str(p.get("title") or ""),
                content=json.dumps(p, ensure_ascii=False))

    for i, r in enumerate(rows):
        r["ord"] = i
    return rows


def collect_voiceprints() -> list[dict]:
    """读老项目的声纹库（全局人，session_id = NULL）。"""
    out: list[dict] = []
    if not LEGACY_VOICEPRINT_DIR.exists():
        return out
    for f in sorted(LEGACY_VOICEPRINT_DIR.glob("*.json")):
        if f.name.startswith("_"):
            continue
        rec = _read_json(f)
        if not isinstance(rec, dict):
            continue
        vectors = rec.get("vectors")
        if isinstance(vectors, dict):
            # {engine: [vec, ...]}
            for eng, vecs in vectors.items():
                out.append({
                    "name": str(rec.get("name") or f.stem),
                    "engine": str(eng),
                    "embed_dim": len(vecs[0]) if vecs and isinstance(vecs[0], list) else 0,
                    "vectors": json.dumps(vecs),
                    "radius": float(rec.get("radius") or 0),
                    "sample_count": len(vecs) if isinstance(vecs, list) else 0,
                })
        elif isinstance(vectors, list):
            out.append({
                "name": str(rec.get("name") or f.stem),
                "engine": str(rec.get("engine") or ""),
                "embed_dim": len(vectors[0]) if vectors and isinstance(vectors[0], list) else 0,
                "vectors": json.dumps(vectors),
                "radius": float(rec.get("radius") or 0),
                "sample_count": len(vectors),
            })
    return out


def collect_terms() -> list[dict]:
    """读模块内置词典（专业词典 + 地名）。"""
    try:
        import dictionary
    except Exception:
        return []
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    try:
        groups = dictionary.BUILTIN_GROUPS
    except Exception:
        groups = {}
    try:
        builtin = dictionary.builtin_terms()
    except Exception:
        builtin = []

    # BUILTIN_GROUPS: {组名: [词, ...]}
    for gname, words in (groups or {}).items():
        for w in words or []:
            w = str(w).strip()
            if not w or (w, gname) in seen:
                continue
            seen.add((w, gname))
            out.append({"term": w, "group_name": str(gname), "category": "内置"})

    # builtin_terms() 返回扁平列表（没分组信息的补进「通用」组）
    for w in builtin or []:
        w = str(w).strip()
        if not w:
            continue
        if any(r["term"] == w for r in out):
            continue
        seen.add((w, "通用"))
        out.append({"term": w, "group_name": "通用", "category": "内置"})
    return out


# ------------------------------------------------------------ 写入

SESSION_COLS = [
    "base", "title", "meta_date", "meeting_type", "topic", "summary",
    "asr_provider", "asr_model", "style", "variant", "duration_sec",
    "speaker_count", "html_path", "md_path", "txt_path", "audio_path",
    "payload_json", "transcript_text", "star", "pin", "tags", "note",
    "source", "archived", "trashed",
]


def upsert_session(sess: dict) -> int:
    sql = ("INSERT INTO meeting_sessions (%s) VALUES (%s) "
           "ON CONFLICT(base) DO UPDATE SET %s"
           % (", ".join(SESSION_COLS),
              ", ".join("?" * len(SESSION_COLS)),
              ", ".join("%s=excluded.%s" % (c, c) for c in SESSION_COLS if c != "base")))
    vals = [sess.get(c) for c in SESSION_COLS]
    row = db.query_one("SELECT id FROM meeting_sessions WHERE base=?", (sess["base"],))
    if row:
        db.execute(sql, vals)
        return int(row["id"])
    return db.execute(sql, vals)


def import_all(dry_run: bool = False) -> dict:
    stats = {
        "sessions": 0, "transcripts": 0, "highlights": 0,
        "speakers": 0, "terms": 0, "skipped": 0,
    }

    sessions = collect_sessions()
    highlights_all: list[tuple[dict, list[dict]]] = []
    speakers_all: list[tuple[dict, list[dict]]] = []

    for s in sessions:
        stats["sessions"] += 1
        hl = collect_highlights(s["_data"])
        highlights_all.append((s, hl))
        stats["highlights"] += len(hl)
        people = s.get("_people") or {}
        sps = people.get("speakers") or []
        speakers_all.append((s, sps))
        stats["speakers"] += len(sps)
        stats["transcripts"] += len(s.get("_segments") or [])

    voiceprints = collect_voiceprints()
    terms = collect_terms()
    stats["speakers"] += len(voiceprints)
    stats["terms"] += len(terms)

    if dry_run:
        return {"stats": stats, "dry_run": True}

    # ── 写入 ──
    for s in sessions:
        sid = upsert_session(s)
        s["_id"] = sid

        # 转写分段：先清后插，保证幂等
        db.execute("DELETE FROM meeting_transcripts WHERE session_id=?", (sid,))
        seg_rows = []
        for i, seg in enumerate(s.get("_segments") or []):
            sp = str(seg.get("speaker") or "")
            labeled = seg.get("speaker_labeled")
            # 老数据里 speaker_labeled 是布尔「是否已标名」，
            # speaker 在已标名时直接就是人名（如「虎哥」），未标名时是 S1/S2
            is_labeled = bool(labeled) if isinstance(labeled, bool) \
                else str(labeled).lower() in ("true", "1", "yes")
            if is_labeled and sp and not sp.startswith("S"):
                speaker, speaker_name = sp, sp
            else:
                speaker, speaker_name = sp, ""
            seg_rows.append((
                sid, i,
                float(seg.get("start") or 0), float(seg.get("end") or 0),
                speaker, speaker_name,
                str(seg.get("text") or ""),
            ))
        if seg_rows:
            db.execute_many(
                "INSERT INTO meeting_transcripts "
                "(session_id, seq, start_sec, end_sec, speaker, speaker_name, text) "
                "VALUES (?,?,?,?,?,?,?)", seg_rows)

        # 提炼要点
        db.execute("DELETE FROM meeting_highlights WHERE session_id=?", (sid,))
        hl_rows = []
        for h in highlights_all:
            if h[0] is not s:
                continue
            for r in h[1]:
                hl_rows.append((
                    sid, r["kind"], r["group_name"], r["ord"], r["title"],
                    r["content"], r["owner"], r["deadline"], r["priority"],
                    r["label"], r["value"], r["unit"], r["note"],
                ))
        if hl_rows:
            db.execute_many(
                "INSERT INTO meeting_highlights "
                "(session_id, kind, group_name, ord, title, content, owner, "
                " deadline, priority, label, value, unit, note) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", hl_rows)

        # 说话人观点
        db.execute("DELETE FROM meeting_speakers WHERE session_id=?", (sid,))
        sp_rows = []
        # people.json 里 S1/S2 → 真人名 的映射，回填到转写分段
        name_by_speaker = {}
        for sp in (s.get("_people") or {}).get("speakers") or []:
            sp_rows.append((
                sid, str(sp.get("speaker") or ""), str(sp.get("name") or ""),
                float(sp.get("weight") or 0), len(sp.get("viewpoints") or []),
                json.dumps(sp.get("viewpoints") or [], ensure_ascii=False),
                str(sp.get("evidence") or ""), "legacy",
            ))
            if sp.get("speaker"):
                name_by_speaker[str(sp["speaker"])] = str(sp.get("name") or "")
        if sp_rows:
            db.execute_many(
                "INSERT INTO meeting_speakers "
                "(session_id, speaker, name, weight, viewpoint_count, viewpoints, "
                " evidence, source) VALUES (?,?,?,?,?,?,?,?)", sp_rows)
        if name_by_speaker:
            for srow in db.query(
                    "SELECT id, speaker, speaker_name FROM meeting_transcripts "
                    "WHERE session_id=?", (sid,)):
                nm = name_by_speaker.get(srow["speaker"] or "")
                if nm and not srow["speaker_name"]:
                    db.execute("UPDATE meeting_transcripts SET speaker_name=? "
                               "WHERE id=?", (nm, srow["id"]))

    # 全局声纹库（session_id = NULL）
    db.execute("DELETE FROM meeting_speakers WHERE session_id IS NULL")
    vp_rows = []
    for v in voiceprints:
        vp_rows.append((
            None, "", v["name"], 0.0, 0, "[]", "",
            v["engine"], v["embed_dim"], v["vectors"],
            v["radius"], v["sample_count"], "legacy",
        ))
    if vp_rows:
        db.execute_many(
            "INSERT INTO meeting_speakers "
            "(session_id, speaker, name, weight, viewpoint_count, viewpoints, "
            " evidence, engine, embed_dim, vectors, radius, sample_count, source) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", vp_rows)

    # 词典
    db.execute("DELETE FROM meeting_terms WHERE source='builtin'")
    t_rows = [(t["term"], t["group_name"], t["category"], "builtin")
              for t in terms]
    if t_rows:
        db.execute_many(
            "INSERT OR IGNORE INTO meeting_terms (term, group_name, category, source) "
            "VALUES (?,?,?,?)", t_rows)

    db.log_event(
        f"会议录音：导入老数据 —— {stats['sessions']} 场会议、"
        f"{stats['transcripts']} 段转写、{stats['highlights']} 条要点、"
        f"{stats['speakers']} 位说话人、{stats['terms']} 个词条",
        category="meeting")

    return {"stats": stats, "dry_run": False}


def copy_legacy_files() -> dict:
    """把老项目的纪要产物（HTML/MD/TXT/音频）**复制**到工作台输出目录。

    ★ 只复制，不删、不移动 —— 原目录一个字节都不动。
    复制后模块前端就能在「纪要库」里看到全部老会议。
    """
    root = _legacy_output_dir()
    out = {"minutes": 0, "audio": 0, "skipped": 0}
    if not root:
        return out
    dst_root = mpaths.OUTPUT_DIR
    dst_root.mkdir(parents=True, exist_ok=True)

    def _copy(src: Path, dst: Path) -> bool:
        if not src.exists() or not src.is_file():
            return False
        if dst.exists() and dst.stat().st_size == src.stat().st_size:
            return False
        try:
            shutil.copy2(src, dst)
            return True
        except OSError:
            return False

    for src_dir, tag in ((root, ""), (root / "_trash", "")):
        if not src_dir.exists():
            continue
        for f in src_dir.iterdir():
            if not f.is_file():
                continue
            if f.suffix in (".html", ".md", ".txt"):
                if _copy(f, dst_root / f.name):
                    out["minutes"] += 1
                else:
                    out["skipped"] += 1
            elif f.suffix == ".json" and (src_dir / "_meta").exists():
                pass
        # _meta 下的结构化数据
        meta_dir = src_dir / "_meta"
        if meta_dir.exists():
            (dst_root / "_meta").mkdir(parents=True, exist_ok=True)
            for f in meta_dir.iterdir():
                if f.is_file() and f.suffix == ".json":
                    if _copy(f, dst_root / "_meta" / f.name):
                        out["minutes"] += 1
                    else:
                        out["skipped"] += 1

    # 音频归档
    audio_src = root / "audio"
    if audio_src.exists():
        dst_audio = dst_root / "audio"
        dst_audio.mkdir(parents=True, exist_ok=True)
        for f in audio_src.iterdir():
            if f.is_file() and f.suffix.lower() in (
                    ".webm", ".m4a", ".wav", ".mp3", ".aiff", ".ogg", ".flac", ".aac"):
                if _copy(f, dst_audio / f.name):
                    out["audio"] += 1
                else:
                    out["skipped"] += 1
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="导入会议录音老数据到工作台统一数据库")
    ap.add_argument("--dry-run", action="store_true", help="只统计不写库")
    ap.add_argument("--no-files", action="store_true", help="不复制纪要产物文件")
    args = ap.parse_args()

    db.migrate(verbose=True)
    res = import_all(dry_run=args.dry_run)
    st = res["stats"]

    files = {"minutes": 0, "audio": 0, "skipped": 0}
    if not args.dry_run and not args.no_files:
        files = copy_legacy_files()

    print("")
    print("=== 导入结果%s ===" % ("（dry-run，未写库）" if res["dry_run"] else ""))
    print(f"  meeting_sessions    : {st['sessions']}")
    print(f"  meeting_transcripts : {st['transcripts']}")
    print(f"  meeting_highlights  : {st['highlights']}")
    print(f"  meeting_speakers    : {st['speakers']}")
    print(f"  meeting_terms       : {st['terms']}")
    if files:
        print(f"  纪要文件(HTML/MD/TXT): {files['minutes']}")
        print(f"  音频归档            : {files['audio']}")

    if not res["dry_run"]:
        print("")
        print("=== 库内实际条数 ===")
        for t in ("meeting_sessions", "meeting_transcripts", "meeting_highlights",
                  "meeting_speakers", "meeting_terms"):
            n = db.query_one(f"SELECT COUNT(*) AS n FROM {t}")
            print(f"  {t:22s}: {n['n']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
