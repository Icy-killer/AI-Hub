"""小说书写台 · 数据层。

数据在工作台统一库 ``data/hub.db`` 的 ``novel_*`` 表。
"""
from __future__ import annotations

import json
import re
import unicodedata
from typing import Any

from hub import db

# 流水线阶段（与用户描述的流程一一对应）
STAGE_ORDER = ["outline", "characters", "writing", "review", "deai", "export"]

STAGE_NAMES = {
    "outline": "大纲与设定",
    "characters": "人物补全",
    "writing": "正文写作",
    "review": "角色校验",
    "deai": "去 AI 味",
    "export": "导出成书",
}

# 书的流程阶段（比 STAGE_ORDER 细一点）
BOOK_STATUS = {
    "draft": "草稿",
    "outlining": "设定中",
    "writing": "写作中",
    "reviewing": "校验中",
    "polishing": "润色中",
    "done": "已完成",
    "failed": "失败",
}


def _loads(raw: Any, default: Any = None) -> Any:
    if raw in (None, ""):
        return default if default is not None else []
    if isinstance(raw, (list, dict)):
        return raw
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default if default is not None else []


def _dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)


def slugify(text: str) -> str:
    """标题 → 目录名（保留中文，去掉危险字符）。"""
    s = unicodedata.normalize("NFKC", str(text or "")).strip()
    s = re.sub(r"[^\w一-鿿-]+", "-", s, flags=re.UNICODE)
    s = re.sub(r"-{2,}", "-", s).strip("-")
    return s[:48] or "novel"


def unique_slug(base: str) -> str:
    slug = slugify(base)
    n = 2
    while db.query_one("SELECT id FROM novel_books WHERE slug=?", (slug,)):
        slug = f"{slugify(base)}-{n}"
        n += 1
    return slug


# ──────────────────────────────────────────────────────── 风格库

BUILTIN_STYLES: list[dict[str, Any]] = [
    {
        "key": "plain_realism",
        "name": "朴素现实",
        "description": "平实叙述，重细节与白描，克制不煽情。像《活着》那种语气。",
        "guidelines": {
            "narrative_voice": "第三人称限知视角，跟着一个人物走，不全知",
            "sentence": "短句为主（平均 12-20 字），少用长复句；动词具体，不用抽象名词",
            "diction": "日常词汇，避免书面语和成语堆砌；用「的」而不是「地/得」 overuse",
            "rhythm": "段落 2-4 行；动作与对话交替推进；不写「他感到…」而写他做了什么",
            "dialogue": "对话短，符合人物身份和处境；不加过多提示语",
            "emotional": "情绪靠动作和细节带出，不直接命名情绪",
            "forbidden": ["仿佛命运", "不禁让人", "这一幕", "这一瞬间", "空气仿佛凝固",
                          "莫名的", "说不出的", "深邃的眼神", "嘴角勾起一抹弧度"],
        },
    },
    {
        "key": "suspense_tight",
        "name": "紧凑悬疑",
        "description": "短句推进，信息受控，读者永远比人物多知道一点。",
        "guidelines": {
            "narrative_voice": "第三人称限知，严格贴着主角的认知边界",
            "sentence": "大量短句和断句；段落很短（一两句一段）；多用动词",
            "diction": "具体、冷静；避免形容词堆砌",
            "rhythm": "每 2-3 段推进一个新信息；结尾留钩子",
            "dialogue": "对话带潜台词，不解释已知信息",
            "emotional": "冷处理，越危险越平静",
            "forbidden": ["突然他明白了", "一切都是命中注定", "真相大白",
                          "空气仿佛凝固", "莫名的恐惧"],
        },
    },
    {
        "key": "warm_healing",
        "name": "温暖治愈",
        "description": "柔和细腻，日常里的小确幸，适合慢节奏。",
        "guidelines": {
            "narrative_voice": "第三人称或第一人称，语气贴近",
            "sentence": "中长句为主（18-28 字），节奏舒缓",
            "diction": "柔和、生活化；善用具体的感官细节（气味、声音、温度）",
            "rhythm": "段落 3-5 行；场景切换处留白",
            "dialogue": "轻松，有生活气息，允许玩笑",
            "emotional": "温和直接，可以点明情绪但要具体",
            "forbidden": ["不禁心头一暖", "岁月静好", "仿佛全世界都温柔了"],
        },
    },
    {
        "key": "hard_sf",
        "name": "硬核科幻",
        "description": "概念先行，逻辑严密，术语准确，不含糊。",
        "guidelines": {
            "narrative_voice": "第三人称，视角清晰",
            "sentence": "陈述句为主，长句用于解释逻辑，短句用于转折",
            "diction": "准确；专有名词保持一致，不含糊其辞",
            "rhythm": "按「问题 → 假设 → 验证 → 后果」推进",
            "dialogue": "专业但不卖弄",
            "emotional": "情绪服从逻辑链",
            "forbidden": ["科幻感十足", "未来感", "科技感爆棚", "不禁让人遐想"],
        },
    },
    {
        "key": "romance_gentle",
        "name": "细腻言情",
        "description": "情绪流动细腻，节奏偏慢，重视关系变化。",
        "guidelines": {
            "narrative_voice": "第三人称限知，或双线第一人称",
            "sentence": "中长句；善用短句制造停顿",
            "diction": "偏感性但不滥情；避免过度堆砌比喻",
            "rhythm": "一节一个小转折；场景感强",
            "dialogue": "试探、欲言又止；潜台词多",
            "emotional": "允许直接写情绪，但要具体到身体反应",
            "forbidden": ["心脏漏跳一拍", "空气都变得甜腻", "他心中泛起涟漪"],
        },
    },
    {
        "key": "web_serial",
        "name": "网文节奏",
        "description": "短段落、快节奏、强钩子，适合长连载。",
        "guidelines": {
            "narrative_voice": "第三人称贴近主角",
            "sentence": "极短句为主；一段 1-3 行",
            "diction": "通俗、爽点明确；少用生僻词",
            "rhythm": "每章一个小高潮，章末必留钩子",
            "dialogue": "推进剧情，对话占比高",
            "emotional": "情绪外放但不过火",
            "forbidden": ["欲言又止了许久", "空气仿佛凝固", "突然他明白了"],
        },
    },
]


def seed_builtin_styles() -> int:
    """把内置风格预设写进库（幂等）。"""
    n = 0
    for s in BUILTIN_STYLES:
        existing = db.query_one(
            "SELECT id FROM novel_styles WHERE key=?", (s["key"],))
        if existing:
            continue
        db.execute(
            """INSERT INTO novel_styles
                 (key, name, kind, description, guidelines, builtin)
               VALUES (?,?,?,?,?,1)""",
            (s["key"], s["name"], "preset", s.get("description", ""),
             _dumps(s.get("guidelines", {}))))
        n += 1
    return n


def list_styles() -> list[dict[str, Any]]:
    rows = db.query("SELECT * FROM novel_styles ORDER BY builtin DESC, id ASC")
    out = []
    for r in rows:
        d = dict(r)
        d["guidelines"] = _loads(d.get("guidelines"), {})
        d["fingerprint"] = _loads(d.get("fingerprint"), {})
        out.append(d)
    return out


def get_style(key: str) -> dict[str, Any] | None:
    r = db.query_one("SELECT * FROM novel_styles WHERE key=?", (key,))
    if not r:
        return None
    d = dict(r)
    d["guidelines"] = _loads(d.get("guidelines"), {})
    d["fingerprint"] = _loads(d.get("fingerprint"), {})
    return d


def upsert_style(key: str, name: str, kind: str, *,
                 description: str = "", guidelines: Any = None,
                 fingerprint: Any = None, sample_source: str = "",
                 sample_path: str = "", word_count: int = 0) -> int:
    gid = db.execute(
        """INSERT INTO novel_styles
             (key, name, kind, description, fingerprint, guidelines,
              sample_source, sample_path, word_count, builtin)
           VALUES (?,?,?,?,?,?,?,?,?,0)
           ON CONFLICT(key) DO UPDATE SET
             name=excluded.name, kind=excluded.kind,
             description=excluded.description,
             fingerprint=excluded.fingerprint,
             guidelines=excluded.guidelines,
             sample_source=excluded.sample_source,
             sample_path=excluded.sample_path,
             word_count=excluded.word_count,
             updated_at=datetime('now','localtime')""",
        (key, name, kind, description, _dumps(fingerprint or {}),
         _dumps(guidelines or {}), sample_source, sample_path, word_count))
    # ★ ON CONFLICT 走 UPDATE 时 lastrowid=0 → 查回真实 id
    row = db.query_one("SELECT id FROM novel_styles WHERE key=?", (key,))
    return int(row["id"]) if row else int(gid or 0)


# ──────────────────────────────────────────────────────── 小说

def create_book(payload: dict[str, Any]) -> dict[str, Any]:
    title = str(payload.get("title") or "").strip()
    if not title:
        raise ValueError("请先给小说起个标题")
    slug = unique_slug(payload.get("slug") or title)
    progress = {k: False for k in STAGE_ORDER}
    pid = db.execute(
        """INSERT INTO novel_books
             (slug, title, genre, logline, theme, protagonist, protagonist_ai,
              plot, turning_points, foreshadows, resolutions,
              style_id, style_distilled, target_words, status, stage,
              progress, source_root, note)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,'draft','outline',?,?,?)""",
        (slug, title, payload.get("genre") or None,
         payload.get("logline") or None, payload.get("theme") or None,
         payload.get("protagonist") or None, None,
         payload.get("plot") or None,
         _dumps(payload.get("turning_points") or []),
         _dumps(payload.get("foreshadows") or []),
         _dumps(payload.get("resolutions") or []),
         payload.get("style_id") or None, None,
         int(payload.get("target_words") or 0),
         _dumps(progress), payload.get("source_root") or None,
         payload.get("note") or None))
    return get_book_by_id(pid) or {}


def _row_to_book(r: Any) -> dict[str, Any]:
    d = dict(r)
    d["turning_points"] = _loads(d.get("turning_points"), [])
    d["foreshadows"] = _loads(d.get("foreshadows"), [])
    d["resolutions"] = _loads(d.get("resolutions"), [])
    d["progress"] = _loads(d.get("progress"), {})
    d["protagonist_ai"] = _loads(d.get("protagonist_ai"), {})
    d["style_distilled"] = _loads(d.get("style_distilled"), {})
    return d


def get_book(slug: str) -> dict[str, Any] | None:
    r = db.query_one("SELECT * FROM novel_books WHERE slug=?", (slug,))
    return _row_to_book(r) if r else None


def get_book_by_id(bid: int) -> dict[str, Any] | None:
    r = db.query_one("SELECT * FROM novel_books WHERE id=?", (bid,))
    return _row_to_book(r) if r else None


def list_books() -> list[dict[str, Any]]:
    return [_row_to_book(r) for r in
            db.query("SELECT * FROM novel_books ORDER BY updated_at DESC")]


def update_book(slug: str, payload: dict[str, Any]) -> dict[str, Any] | None:
    book = get_book(slug)
    if not book:
        return None
    fields: list[str] = []
    vals: list[Any] = []
    simple = ("title", "genre", "logline", "theme", "protagonist", "plot",
              "style_id", "status", "stage", "cover_path", "epub_path",
              "txt_path", "note")
    for k in simple:
        if k in payload:
            fields.append(f"{k}=?")
            vals.append(payload[k])
    for k in ("turning_points", "foreshadows", "resolutions", "progress"):
        if k in payload:
            fields.append(f"{k}=?")
            vals.append(_dumps(payload[k]))
    if "protagonist_ai" in payload:
        fields.append("protagonist_ai=?")
        vals.append(_dumps(payload["protagonist_ai"]))
    if "style_distilled" in payload:
        fields.append("style_distilled=?")
        vals.append(_dumps(payload["style_distilled"]))
    if "target_words" in payload:
        fields.append("target_words=?")
        vals.append(int(payload["target_words"] or 0))
    if not fields:
        return book
    fields.append("updated_at=datetime('now','localtime')")
    vals.append(slug)
    db.execute(f"UPDATE novel_books SET {', '.join(fields)} WHERE slug=?", vals)
    return get_book(slug)


def delete_book(slug: str) -> bool:
    b = get_book(slug)
    if not b:
        return False
    db.execute("DELETE FROM novel_reviews WHERE book_id=?", (b["id"],))
    db.execute("DELETE FROM novel_chapters WHERE book_id=?", (b["id"],))
    db.execute("DELETE FROM novel_books WHERE slug=?", (slug,))
    return True


# ──────────────────────────────────────────────────────── 章节

def list_chapters(book_id: int) -> list[dict[str, Any]]:
    rows = db.query(
        "SELECT * FROM novel_chapters WHERE book_id=? ORDER BY chapter_index",
        (book_id,))
    out = []
    for r in rows:
        d = dict(r)
        d["review_notes"] = _loads(d.get("review_notes"), [])
        d["continuity"] = _loads(d.get("continuity"), {})
        out.append(d)
    return out


def get_chapter(cid: int) -> dict[str, Any] | None:
    r = db.query_one("SELECT * FROM novel_chapters WHERE id=?", (cid,))
    if not r:
        return None
    d = dict(r)
    d["review_notes"] = _loads(d.get("review_notes"), [])
    d["continuity"] = _loads(d.get("continuity"), {})
    return d


def upsert_chapter(book_id: int, idx: int, payload: dict[str, Any]) -> int:
    """写入/更新一章。

    ★★ **部分更新保护**（2026-12-04 修的真 bug）：
      原来 ON CONFLICT 分支是 `content=excluded.content` ——
      于是「只更新 review_notes」的调用（payload 里没有 content）
      会把**正文清成 NULL**！校验写回意见时正文就消失了。
      → 所有字段都用 `COALESCE(excluded.x, 现有值)`：
        - 传了 None → 保留原值（视为「没改」）
        - 传了空字符串 → **视为「清空」**（显式传 "" 才是清空）
    """
    content = payload.get("content")
    if content is None:
        words = None
    else:
        words = count_words(content)
    db.execute(
        """INSERT INTO novel_chapters
             (book_id, chapter_index, title, summary, content, word_count,
              status, review_notes, continuity)
           VALUES (?,?,?,?,?,?,COALESCE(?,'draft'),?,?)
           ON CONFLICT(book_id, chapter_index) DO UPDATE SET
             title=COALESCE(excluded.title, novel_chapters.title),
             summary=COALESCE(excluded.summary, novel_chapters.summary),
             content=COALESCE(excluded.content, novel_chapters.content),
             word_count=COALESCE(excluded.word_count, novel_chapters.word_count),
             status=COALESCE(excluded.status, novel_chapters.status),
             review_notes=COALESCE(excluded.review_notes, novel_chapters.review_notes),
             continuity=COALESCE(excluded.continuity, novel_chapters.continuity),
             updated_at=datetime('now','localtime')""",
        (book_id, idx, payload.get("title"), payload.get("summary"),
         content, words, payload.get("status"),
         _dumps(payload.get("review_notes")) if "review_notes" in payload else None,
         _dumps(payload.get("continuity")) if "continuity" in payload else None))
    # ★★ 关键：不能直接用 db.execute 的返回值当 id ——
    #   ON CONFLICT 走 UPDATE 分支时，sqlite 的 lastrowid 是 **0**，
    #   于是 get_chapter(0) 拿不到东西（写入其实成功了，只是 id 丢了）。
    #   → 按 (book_id, chapter_index) 查回真实 id。
    row = db.query_one(
        "SELECT id FROM novel_chapters WHERE book_id=? AND chapter_index=?",
        (book_id, idx))
    cid = int(row["id"]) if row else 0
    # 同步书的字数/章数
    total = db.query_one(
        "SELECT COALESCE(SUM(word_count),0) w, COUNT(*) c "
        "FROM novel_chapters WHERE book_id=?", (book_id,))
    db.execute(
        "UPDATE novel_books SET word_count=?, chapter_count=?, "
        "updated_at=datetime('now','localtime') WHERE id=?",
        (int(total["w"] or 0), int(total["c"] or 0), book_id))
    return cid


def delete_chapter(cid: int) -> bool:
    r = db.query_one("SELECT book_id FROM novel_chapters WHERE id=?", (cid,))
    if not r:
        return False
    db.execute("DELETE FROM novel_chapters WHERE id=?", (cid,))
    bid = int(r["book_id"])
    total = db.query_one(
        "SELECT COALESCE(SUM(word_count),0) w, COUNT(*) c "
        "FROM novel_chapters WHERE book_id=?", (bid,))
    db.execute(
        "UPDATE novel_books SET word_count=?, chapter_count=? WHERE id=?",
        (int(total["w"] or 0), int(total["c"] or 0), bid))
    return True


def count_words(text: str | None) -> int:
    """中英混排字数：汉字按字算，英文按词算。"""
    if not text:
        return 0
    s = str(text)
    cjk = sum(1 for ch in s if "一" <= ch <= "鿿")
    latin = len(re.findall(r"[A-Za-z0-9]+", s))
    return cjk + latin


# ──────────────────────────────────────────────────────── 质检

def add_review(book_id: int, kind: str, *, chapter_id: int | None = None,
               score: float | None = None, summary: str = "",
               issues: Any = None, before_ai: float | None = None,
               after_ai: float | None = None,
               chapter_index: int | None = None) -> int:
    rid = db.execute(
        """INSERT INTO novel_reviews
             (book_id, chapter_id, chapter_index, kind, score, summary,
              issues, before_ai, after_ai)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (book_id, chapter_id, chapter_index, kind, score, summary,
         _dumps(issues or []), before_ai, after_ai))
    return int(rid)


def list_reviews(book_id: int, kind: str | None = None,
                 chapter_id: int | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM novel_reviews WHERE book_id=?"
    vals: list[Any] = [book_id]
    if kind:
        sql += " AND kind=?"
        vals.append(kind)
    if chapter_id is not None:
        sql += " AND chapter_id=?"
        vals.append(chapter_id)
    sql += " ORDER BY id DESC"
    out = []
    for r in db.query(sql, vals):
        d = dict(r)
        d["issues"] = _loads(d.get("issues"), [])
        out.append(d)
    return out


# ───────────────────────────────────── 质检：连贯性（结构化标签）

#: 连贯性问题的层次（★ craft.REVIEW_LAYERS 的 key + 机械检查新增层）
ISSUE_LAYERS = ("plot", "character", "continuity", "voice", "scene",
                "ai_voice", "timeline", "entity", "number", "foreshadow")

#: 严重度
ISSUE_SEVERITIES = ("error", "warning", "tip")


def normalize_issue(it: dict[str, Any]) -> dict[str, Any]:
    """把一条 issue 规整成统一结构（带结构化标签）。

    保证每条 issue 都有：
      severity / layer / where / quote / conflict_with / what / fix /
      basis / auto_fixable
    ★ 这是「打标 + 回传」的基础 —— 前端和 LLM 都依赖这套字段。
    """
    d = dict(it or {})
    sev = str(d.get("severity") or "warning").lower()
    if sev not in ISSUE_SEVERITIES:
        sev = "warning"
    layer = str(d.get("layer") or "continuity").lower()
    if layer not in ISSUE_LAYERS:
        layer = "continuity"
    out = {
        "severity": sev,
        "layer": layer,
        "where": str(d.get("where") or ""),
        "quote": str(d.get("quote") or "")[:30],
        "conflict_with": str(d.get("conflict_with") or ""),
        "what": str(d.get("what") or ""),
        "fix": str(d.get("fix") or ""),
        "basis": str(d.get("basis") or ""),
        "auto_fixable": bool(d.get("auto_fixable")),
        "status": str(d.get("status") or "open"),
    }
    if d.get("auto_fix"):
        out["auto_fix"] = d["auto_fix"]
    if d.get("issue_key"):
        out["issue_key"] = str(d["issue_key"])
    if d.get("source"):
        out["source"] = str(d["source"])
    if d.get("reject_reason"):
        out["reject_reason"] = str(d["reject_reason"])
    return out


def normalize_issues(items: Any) -> list[dict[str, Any]]:
    """批量规整 issue。"""
    if not items:
        return []
    return [normalize_issue(x) for x in items if isinstance(x, dict)]


def add_consistency_review(book_id: int, *,
                            issues: Any = None, summary: str = "",
                            score: float | None = None,
                            chapter_id: int | None = None,
                            kind: str = "consistency") -> int:
    """写一条连贯性复查记录（``kind='consistency'``）。"""
    return add_review(book_id, kind, chapter_id=chapter_id, score=score,
                      summary=summary, issues=normalize_issues(issues))


def latest_consistency(book_id: int) -> dict[str, Any] | None:
    """取最近一次连贯性复查。"""
    rows = db.query(
        "SELECT * FROM novel_reviews WHERE book_id=? AND kind='consistency' "
        "ORDER BY id DESC LIMIT 1", (book_id,))
    if not rows:
        return None
    d = dict(rows[0])
    d["issues"] = normalize_issues(_loads(d.get("issues"), []))
    return d


def merge_chapter_issues(book_id: int,
                          issues: list[dict[str, Any]]) -> dict[int, list[dict[str, Any]]]:
    """把 issue 按章拆开，写回各章的 ``review_notes``。

    ★ 只写**本章的**问题，不动其它章的 review_notes。
    返回 ``{chapter_index: [issue, ...]}``。
    """
    out: dict[int, list[dict[str, Any]]] = {}
    for it in normalize_issues(issues):
        where = it.get("where") or ""
        m = re.search(r"第\s*(\d+)\s*章", where)
        if not m:
            continue
        idx = int(m.group(1))
        out.setdefault(idx, []).append(it)
    for idx, items in out.items():
        upsert_chapter(book_id, idx, {"review_notes": items})
    return out


def apply_auto_fixes(book_id: int, chapters: list[dict[str, Any]],
                      issues: list[dict[str, Any]]) -> dict[str, Any]:
    """一键修正：应用 ``auto_fixable`` 且给出 from → to 的机械问题。

    ★ 只改**明确给出 from → to** 的替换，且要求 from 串**在正文里存在**。
    ★ **全局替换**：别名统一（「老王」→「王师傅」）和数值修正（503室→502室）
      是**全书级**的 —— 只改被点名的那一章会留下同样的错在别的章。
      → 所以同一条 auto_fix 会应用到**所有含该串的章节**。
    ★ 每次替换都记下 before/after，供前端展示与撤销。
    """
    applied: list[dict[str, Any]] = []
    # ★ 全局替换表：src → dst（同一个 src 只取第一条，避免互相覆盖）
    repl: dict[str, str] = {}
    for it in normalize_issues(issues):
        if not it.get("auto_fixable"):
            continue
        af = it.get("auto_fix") or {}
        src = str(af.get("from") or "")
        dst = str(af.get("to") or "")
        if not src or not dst or src == dst:
            continue
        # ★ 别名统一要**全字匹配**，避免把「老王」当子串替换掉「老王开」
        if src not in repl:
            repl[src] = dst
            applied.append({"from": src, "to": dst,
                            "what": it.get("what"), "where": it.get("where")})

    changed: list[dict[str, Any]] = []
    for ch in chapters:
        idx = int(ch.get("chapter_index") or 0)
        content = str(ch.get("content") or "")
        if not content:
            continue
        new = content
        hits: list[str] = []
        for src, dst in repl.items():
            if src in new:
                new = new.replace(src, dst)
                hits.append(f"{src}→{dst}")
        if new != content:
            upsert_chapter(book_id, idx, {"content": new})
            changed.append({"chapter_index": idx, "before": content,
                            "after": new, "replaced": hits})
    return {"applied": applied, "changed": changed,
            "count": len(applied), "chapters_changed": len(changed),
            "replacements": [{"from": k, "to": v} for k, v in repl.items()]}


# ──────────────────────────────────────────────────────── 蒸馏任务

def create_distill(payload: dict[str, Any]) -> int:
    did = db.execute(
        """INSERT INTO novel_distills
             (style_key, source_kind, source_name, source_path, source_url,
              status, step, message)
           VALUES (?,?,?,?,?,?,?,?)""",
        (payload.get("style_key"), payload.get("source_kind") or "file",
         payload.get("source_name"), payload.get("source_path"),
         payload.get("source_url"), payload.get("status") or "running",
         payload.get("step") or "读入", payload.get("message")))
    return int(did)


def update_distill(did: int, **fields: Any) -> None:
    if not fields:
        return
    # ★ dict/list 要序列化成 JSON 文本 —— sqlite 不接受 dict 绑定
    vals: list[Any] = []
    for k, v in fields.items():
        if isinstance(v, (dict, list, tuple)):
            vals.append(_dumps(v))
        else:
            vals.append(v)
    sets = ", ".join(f"{k}=?" for k in fields)
    db.execute(f"UPDATE novel_distills SET {sets} WHERE id=?", vals + [did])


def get_distill(did: int) -> dict[str, Any] | None:
    r = db.query_one("SELECT * FROM novel_distills WHERE id=?", (did,))
    if not r:
        return None
    d = dict(r)
    d["fingerprint"] = _loads(d.get("fingerprint"), {})
    d["guidelines"] = _loads(d.get("guidelines"), {})
    return d


def list_distills(limit: int = 20) -> list[dict[str, Any]]:
    out = []
    for r in db.query("SELECT * FROM novel_distills ORDER BY id DESC LIMIT ?",
                      (limit,)):
        d = dict(r)
        d["fingerprint"] = _loads(d.get("fingerprint"), {})
        d["guidelines"] = _loads(d.get("guidelines"), {})
        out.append(d)
    return out
