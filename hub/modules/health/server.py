"""健康医疗 · 服务入口。

端口 8922。

**四块内容**
----------
1. **医疗团队对话** —— 多角色路由 + skill 检索 + 红旗扫描 + 档案注入
2. **健康档案** —— 成员、指标时序、体检报告
3. **诊断方案** —— 基于真实指标的分层方案（规则生成，可复算）
4. **知识库** —— skill（带指南出处）、红旗症状、用药与随访

**信任边界**
------------
- 医学知识只来自 skill（有出处），AI 只负责组织语言
- 诊断结论由规则给出，AI 不下诊断
- 红旗症状每轮扫描，命中即前置就医警示
"""
from __future__ import annotations

import json
import sys
import time
import uuid
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from fastapi import Body, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

from hub.modules.health import ai_helper, docparse, engine
from hub.modules.health import knowledge as K
from hub.modules.health import lifestyle as LS
from hub.modules.health import paths as health_paths  # noqa: F401
from hub.modules.health import store
from hub.modules.health import templates as TPL
from hub.modules.health import wellness

APP_NAME = "健康医疗"
VERSION = "v1.0"

HERE = Path(__file__).resolve().parent
WEB_DIR = HERE / "web"

app = FastAPI(title=APP_NAME, version=VERSION)


@app.get("/health")
def health() -> dict[str, Any]:
    try:
        return {"status": "healthy", "app": APP_NAME, "version": VERSION,
                "stats": {"members": len(store.list_members()),
                          "skills": len(store.list_skills()),
                          "roles": len(store.list_roles()),
                          "red_flags": len(store.list_red_flags())}}
    except Exception as e:       # noqa: BLE001
        return {"status": "degraded", "app": APP_NAME, "version": VERSION,
                "error": str(e)}


# ================================================================
# 元信息
# ================================================================
@app.get("/api/meta")
def api_meta() -> dict[str, Any]:
    return {
        "roles": store.list_roles(),
        "skills": [{"code": s["code"], "name": s["name"],
                    "category": s["category"], "summary": s.get("summary", ""),
                    "evidence": s.get("evidence_level", ""),
                    "guideline": s.get("guideline", ""),
                    "warning": s.get("warning", ""),
                    "keywords": s.get("keywords", "")}
                   for s in store.list_skills()],
        "red_flags": store.list_red_flags(),
        "categories": sorted({s["category"] for s in store.list_skills()}),
        "members": store.list_members(),
    }


# ================================================================
# 成员
# ================================================================
@app.get("/api/members")
def api_members() -> dict[str, Any]:
    out = []
    for m in store.list_members():
        mid = int(m["id"])
        latest = store.latest_metrics(mid)
        abnormal = [d for d in latest.values()
                    if d.get("flag") and d.get("flag") != "normal"]
        out.append({**m, "metric_count": len(store.list_metrics(mid)),
                    "abnormal_count": len(abnormal),
                    "exam_count": len(store.list_exams(mid))})
    return {"items": out}


@app.post("/api/members")
def api_upsert_member(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        mid = store.upsert_member(data)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "id": mid, "items": store.list_members()}


@app.delete("/api/members/{mid}")
def api_delete_member(mid: int) -> dict[str, Any]:
    store.delete_member(mid)
    return {"ok": True}


# ================================================================
# 指标
# ================================================================
@app.get("/api/metrics")
def api_metrics(member_id: int, code: str = "", category: str = "",
                 date_from: str = "", date_to: str = "") -> dict[str, Any]:
    items = store.list_metrics(member_id, code, category, date_from, date_to)
    return {"items": items}


@app.post("/api/metrics")
def api_add_metric(member_id: int, data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        mid = store.add_metric(member_id, data)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "id": mid,
            "items": store.list_metrics(member_id)}


@app.get("/api/metrics/trend")
def api_trend(member_id: int, code: str) -> dict[str, Any]:
    rows = store.list_metrics(member_id, code)
    return {"items": rows,
            "latest": rows[-1] if rows else None,
            "abnormal_years": sum(
                1 for r in rows
                if (r.get("ref_high") and float(r["value"]) > float(r["ref_high"]))
                or (r.get("ref_low") and float(r["value"]) < float(r["ref_low"]))),
            "years": len({str(r["date"])[:4] for r in rows})}


@app.get("/api/exams")
def api_exams(member_id: int = 0) -> dict[str, Any]:
    return {"items": store.list_exams(member_id)}


# ================================================================
# 风险评估 / 诊断方案
# ================================================================
@app.get("/api/assessment")
def api_assessment(member_id: int) -> dict[str, Any]:
    return engine.assess(member_id)


@app.get("/api/team")
def api_team(member_id: int) -> dict[str, Any]:
    """医疗团队对某人的会诊摘要（各角色一句话观点）。"""
    return engine.team_summary(member_id)


@app.post("/api/team/route")
def api_team_route(data: dict[str, Any] = Body(...)):
    """★ 2026-12-03：问一句话 → 自动决定该拉哪几个角色会诊。

    用户反馈「最核心的沟通交流和问题陈列被忽略」——
    原来让用户自己勾选角色（首屏 543px 全是「谁来答」）是负担。
    → 改成 AI 自动分流，用户不用管。

    body: ``{"question": "...", "role_key": ""}``
    """
    q = str((data or {}).get("question") or "").strip()
    explicit = str((data or {}).get("role_key") or "").strip()
    if not q and not explicit:
        raise HTTPException(status_code=400, detail="缺 question")
    try:
        r = engine.route_team(q, explicit)
    except Exception as exc:                       # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc)[:160]) from exc
    roles = {x["key"]: x for x in engine.store.list_roles()}
    team = []
    for k in r.get("team") or []:
        if k in roles:
            team.append({
                "key": k,
                "name": roles[k].get("name", k),
                "emoji": roles[k].get("emoji", ""),
                "title": roles[k].get("title", ""),
                "reason": (r.get("reasons") or {}).get(k, ""),
                "primary": k == r.get("primary"),
            })
    return {"ok": True, "primary": r.get("primary", ""),
            "team": team, "reasons": r.get("reasons") or {}}


@app.post("/api/plan/generate")
def api_generate_plan(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    member_id = int(data.get("member_id") or 0)
    if not member_id:
        raise HTTPException(status_code=400, detail="缺 member_id")
    try:
        return engine.generate_plan(member_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/plans")
def api_plans(member_id: int = 0) -> dict[str, Any]:
    return {"items": store.list_plans(member_id)}


@app.delete("/api/plans/{pid}")
def api_delete_plan(pid: int) -> dict[str, Any]:
    store.delete_plan(pid)
    return {"ok": True}


# ================================================================
# 会话
# ================================================================
@app.post("/api/chat")
async def api_chat(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """一轮医疗团队会诊。"""
    question = str(data.get("question") or "").strip()
    if not question:
        raise HTTPException(status_code=400, detail="问题不能为空")
    member_id = int(data.get("member_id") or 0)
    if not member_id:
        members = store.list_members()
        if not members:
            raise HTTPException(status_code=400, detail="还没有健康档案")
        member_id = int(members[0]["id"])
    session_id = str(data.get("session_id") or uuid.uuid4().hex[:12])
    try:
        r = await engine.consult(session_id, member_id, question,
                                 str(data.get("role") or ""),
                                 use_ai=bool(data.get("use_ai", True)))
    except Exception as e:       # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(e))
    r["session_id"] = session_id
    r["member_id"] = member_id
    return r


# ================================================================
# ★ 流式问诊（SSE）
# ================================================================
#
# 用户明确要求「AI 问诊不是流式输出」—— 这里是修的地方。
#
# 协议与工作台一致：text/event-stream，每行 `data: {json}`
#   {"type":"delta","text":"增量文字"}
#   {"type":"done","latency_ms":123}
#   {"type":"error","message":"人话错误"}
#
# ★ 为什么流式要重做一遍「路由 / skill 检索 / 红旗扫描」：
#   非流式的 `engine.consult` 是一次性算完再返回。流式下我们先把
#   **确定性的部分**（红旗、skill、档案）算好 —— 这些是规则层的确定性
#   结论，必须先给用户看（红旗预警要前置），然后再把 AI 的文字流出来。

def _sse_line(payload: dict[str, Any]) -> str:
    """把一条事件序列化成 SSE 行。"""
    return "data: " + json.dumps(payload, ensure_ascii=False) + "\n\n"


@app.post("/api/chat/stream")
async def api_chat_stream(data: dict[str, Any] = Body(...)):
    """★ 流式医疗团队会诊。"""
    question = str(data.get("question") or "").strip()
    if not question:
        raise HTTPException(status_code=400, detail="问题不能为空")

    member_id = int(data.get("member_id") or 0)
    if not member_id:
        members = store.list_members()
        if not members:
            raise HTTPException(status_code=400, detail="还没有健康档案")
        member_id = int(members[0]["id"])

    session_id = str(data.get("session_id") or uuid.uuid4().hex[:12])
    role_key = str(data.get("role") or "")
    use_ai = bool(data.get("use_ai", True))

    t0 = time.perf_counter()

    async def gen():
        try:
            role = engine.route_role(question, role_key)
            skills = K.match_skills(question, limit=4)
            red_flags = K.match_red_flags(question)
            # ★ 2026-12-04：按需注入 —— 只给与本次问题相关的档案子集
            ctx_full = engine.member_context(member_id)
            ctx = engine._relevant_ctx(ctx_full, question, role.get("key", ""))
            session_ctx = engine._session_context_for(session_id, question,
                                                      member_id)
            followups = engine.pending_followups(member_id)
            reminder = engine.reminder_teaser(member_id)
            # ★ 多角色会诊
            team_info = engine.route_team(question, role_key)
            raw_team = list(team_info.get("team") or [role.get("key", "advisor")])
            if role.get("key") not in raw_team:
                raw_team.insert(0, role.get("key"))
            team_keys = engine._relevant_team(question, raw_team,
                                              role.get("key", "advisor"))
            for k in team_keys:
                if k == role.get("key"):
                    continue
                for s in K.match_skills(question, limit=2):
                    if s["code"] not in [x["code"] for x in skills]:
                        sk = next((x for x in K.SKILLS
                                   if x["code"] == s["code"]), None)
                        if sk is not None:
                            skills.append(sk)
            skills = skills[:6]

            # ★ 标准回复模板（写进 prompt）
            tpl_key = TPL.pick_template(question, role.get("key", ""))
            if red_flags:
                tpl_key = "emergency"

            skill_text = "\n\n".join(K.skill_content_text(s) for s in skills)
            rf_text = ""
            if red_flags:
                rf_text = "\n\n".join(
                    f"🚨 {r['symptom']} → 可能 {r['points_to']} → {r['department']}"
                    for r in red_flags)

            system = engine._team_system(team_keys, role.get("key", "advisor"))

            # ---- ★ 第 1 段：先流确定性的结论（红旗 + 指标计算）----
            #    用户要求「先看到关键结论」—— 这些是规则层算出来的，
            #    不等 AI。
            banner = ""
            if red_flags:
                banner = "🚨 **红旗症状预警**\n\n"
                for r in red_flags:
                    banner += (f"- **{r['symptom']}**\n"
                               f"  → 可能指向：{r['points_to']}\n"
                               f"  → 请立即前往：**{r['department']}**\n"
                               f"  → 不要等下次体检\n")
                banner += "\n"
                yield _sse_line({"type": "delta", "text": banner})

            # ---- ★ 第 2 段：确定性的数据快照（结论先行的一部分）----
            snapshot = _deterministic_snapshot(member_id, question, red_flags)
            if snapshot:
                yield _sse_line({"type": "snapshot", "data": snapshot})

            # ★ 2026-12-02：累积流式输出。
            #   原来存历史时 reply 传的是空串 —— 历史里全是「有问无答」，
            #   点回旧会话看不到任何回复内容。这里边流边攒，
            #   存的时候用完整文本。
            reply_parts: list[str] = []
            if not use_ai:
                reply = engine._rule_reply(role, skills, red_flags, ctx, question)
                reply_parts.append(reply)
                yield _sse_line({"type": "delta", "text": reply})
                provider = model = "rules"
            else:
                prompt = engine._build_prompt(question, ctx, skill_text,
                                              rf_text, skills, tpl_key,
                                              session_ctx=session_ctx,
                                              followups=followups,
                                              reminder=reminder,
                                              team=team_keys,
                                              primary=role.get("key", "advisor"))
                provider = model = ""
                got = False
                try:
                    async for piece in ai_helper.chat_stream(system, prompt):
                        if not piece:
                            continue
                        got = True
                        reply_parts.append(piece)
                        yield _sse_line({"type": "delta", "text": piece})
                except ai_helper.HealthAIError as e:
                    fallback = (f"⚠️ AI 暂时不可用（{e}）。"
                                f"以下是规则库的兜底回答：\n\n"
                                + engine._rule_reply(role, skills, red_flags,
                                                    ctx, question))
                    reply_parts.append(fallback)
                    yield _sse_line({"type": "delta", "text": fallback})
                    provider = model = "rules"
                if not got:
                    provider = model = "rules"

            # ---- 存进历史（和非流式一致）----
            needs_human = bool(red_flags) or engine._needs_human(question, skills)
            reply_all = banner + "".join(reply_parts)
            try:
                store.add_chat(session_id, member_id, role.get("key", "advisor"),
                               role.get("name", ""), question, reply_all,
                               [{"code": s["code"], "name": s["name"]}
                                for s in skills], provider, model, needs_human)
            except Exception:      # noqa: BLE001 — 存历史失败不影响输出
                pass

            yield _sse_line({
                "type": "done",
                "session_id": session_id,
                "member_id": member_id,
                "role": {"key": role.get("key"), "name": role.get("name"),
                         "emoji": role.get("emoji"), "title": role.get("title")},
                "team": [{"key": k,
                          "name": (store.get_role(k) or {}).get("name", k),
                          "emoji": (store.get_role(k) or {}).get("emoji", ""),
                          "title": (store.get_role(k) or {}).get("title", ""),
                          "reason": (team_info.get("reasons") or {}).get(k, "")}
                         for k in team_keys],
                "template": {"key": tpl_key,
                             "name": (TPL.TEMPLATES.get(tpl_key) or {}).get("name", "")},
                "skills_used": [{"code": s["code"], "name": s["name"],
                                 "category": s["category"],
                                 "evidence": s.get("evidence_level", ""),
                                 "guideline": s.get("guideline", ""),
                                 "warning": s.get("warning", "")}
                                for s in skills],
                "red_flags": red_flags,
                "needs_human": needs_human,
                "provider": provider,
                "model": model,
                "session_ctx": {
                    "is_followup": session_ctx.get("is_followup", False),
                    "turns": session_ctx.get("turns", []),
                    "last_conclusion": session_ctx.get("last_conclusion", ""),
                },
                "followups": followups,
                "reminders": engine.due_reminders(member_id),
                "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            })
        except Exception as e:      # noqa: BLE001
            yield _sse_line({"type": "error",
                             "message": f"问诊失败：{type(e).__name__}: {e}"})

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ================================================================
# ★★★ 分阶段流式问诊（2026-12-04 重做）
# ---------------------------------------------------------------
# 用户诉求：「整个诊断应该是流式的」——而且不是"一行行蹦字"，
# 而是**看得见的进度**：正在读指标 → 正在匹配指南 → 正在生成方案。
#
# 与 /api/chat/stream 的区别：
#   /api/chat/stream   只吐 delta（正文），阶段是隐含的
#   /api/consult/stream **多一层 stage 事件**，前端可以把「正在
#                      做什么」显式渲染成进度条/阶段文案
#
# 事件协议（text/event-stream，每行 `data: {json}`）：
#   {"type":"stage","stage":"reading","text":"正在读取你的体检指标…"}
#   {"type":"snapshot","data":{...}}          规则层确定性快照
#   {"type":"delta","text":"增量文字"}
#   {"type":"done", ...结构化分区...}
#   {"type":"error","message":"人话错误"}
#
# ★ 不改动已有路由 —— 这是**新增**的独立入口。
# ================================================================

#: 阶段 id → 前端展示文案
_CONSULT_STAGES = [
    ("reading", "正在读取你的体检指标…"),
    ("matching", "正在匹配相关指南与红旗症状…"),
    ("generating", "正在生成方案…"),
]


@app.post("/api/consult/stream")
async def api_consult_stream(data: dict[str, Any] = Body(...)):
    """★ 分阶段流式问诊。"""
    question = str(data.get("question") or "").strip()
    if not question:
        raise HTTPException(status_code=400, detail="问题不能为空")

    member_id = int(data.get("member_id") or 0)
    if not member_id:
        members = store.list_members()
        if not members:
            raise HTTPException(status_code=400, detail="还没有健康档案")
        member_id = int(members[0]["id"])

    session_id = str(data.get("session_id") or uuid.uuid4().hex[:12])
    role_key = str(data.get("role") or "")
    use_ai = bool(data.get("use_ai", True))

    t0 = time.perf_counter()

    async def gen():
        try:
            # ---- 阶段 1：读取指标 ----
            yield _sse_line({"type": "stage", "stage": "reading",
                             "text": _CONSULT_STAGES[0][1]})
            role = engine.route_role(question, role_key)
            ctx_full = engine.member_context(member_id)
            # ★ 2026-12-04：按需注入
            ctx = engine._relevant_ctx(ctx_full, question, role.get("key", ""))
            session_ctx = engine._session_context_for(session_id, question,
                                                      member_id)
            followups = engine.pending_followups(member_id)
            reminder = engine.reminder_teaser(member_id)
            # ★ 多角色会诊
            team_info = engine.route_team(question, role_key)
            raw_team = list(team_info.get("team") or [role.get("key", "advisor")])
            if role.get("key") not in raw_team:
                raw_team.insert(0, role.get("key"))
            team_keys = engine._relevant_team(question, raw_team,
                                              role.get("key", "advisor"))
            for k in team_keys:
                if k == role.get("key"):
                    continue
                for s in K.match_skills(question, limit=2):
                    if s["code"] not in [x["code"] for x in skills]:
                        sk = next((x for x in K.SKILLS
                                   if x["code"] == s["code"]), None)
                        if sk is not None:
                            skills.append(sk)
            skills = skills[:6]

            # ---- 阶段 2：匹配指南 / 红旗 ----
            yield _sse_line({"type": "stage", "stage": "matching",
                             "text": _CONSULT_STAGES[1][1]})
            skills = K.match_skills(question, limit=4)
            red_flags = K.match_red_flags(question)

            tpl_key = TPL.pick_template(question, role.get("key", ""))
            if red_flags:
                tpl_key = "emergency"

            skill_text = "\n\n".join(K.skill_content_text(s) for s in skills)
            rf_text = ""
            if red_flags:
                rf_text = "\n\n".join(
                    f"- {r['symptom']} → 可能 {r['points_to']} → {r['department']}"
                    for r in red_flags)

            # 规则层的确定性快照 —— 不等 AI，先给用户看
            snapshot = _deterministic_snapshot(member_id, question, red_flags)
            if snapshot:
                yield _sse_line({"type": "snapshot", "data": snapshot})

            # ---- 阶段 3：生成方案 ----
            yield _sse_line({"type": "stage", "stage": "generating",
                             "text": _CONSULT_STAGES[2][1]})

            system = engine._team_system(team_keys, role.get("key", "advisor"))

            reply_parts: list[str] = []
            provider = model = ""

            if not use_ai:
                reply = engine._rule_reply(role, skills, red_flags, ctx, question)
                reply_parts.append(reply)
                yield _sse_line({"type": "delta", "text": reply})
                provider = model = "rules"
            else:
                prompt = engine._build_prompt(question, ctx, skill_text,
                                              rf_text, skills, tpl_key,
                                              session_ctx=session_ctx,
                                              followups=followups,
                                              reminder=reminder,
                                              team=team_keys,
                                              primary=role.get("key", "advisor"))
                got = False
                try:
                    async for piece in ai_helper.chat_stream(system, prompt):
                        if not piece:
                            continue
                        got = True
                        reply_parts.append(piece)
                        yield _sse_line({"type": "delta", "text": piece})
                except ai_helper.HealthAIError as e:
                    fallback = (f"AI 暂时不可用（{e}）。"
                                f"以下是规则库的兜底回答：\n\n"
                                + engine._rule_reply(role, skills, red_flags,
                                                    ctx, question))
                    reply_parts.append(fallback)
                    yield _sse_line({"type": "delta", "text": fallback})
                    provider = model = "rules"
                if not got:
                    provider = model = "rules"

            # ---- 存进历史（与非流式一致）----
            needs_human = bool(red_flags) or engine._needs_human(question, skills)
            reply_all = "".join(reply_parts)
            try:
                store.add_chat(session_id, member_id, role.get("key", "advisor"),
                               role.get("name", ""), question, reply_all,
                               [{"code": s["code"], "name": s["name"]}
                                for s in skills], provider, model, needs_human)
            except Exception:      # noqa: BLE001 — 存历史失败不影响输出
                pass

            yield _sse_line({
                "type": "done",
                "session_id": session_id,
                "member_id": member_id,
                "role": {"key": role.get("key"), "name": role.get("name"),
                         "emoji": role.get("emoji"), "title": role.get("title")},
                "team": [{"key": k,
                          "name": (store.get_role(k) or {}).get("name", k),
                          "emoji": (store.get_role(k) or {}).get("emoji", ""),
                          "title": (store.get_role(k) or {}).get("title", ""),
                          "reason": (team_info.get("reasons") or {}).get(k, "")}
                         for k in team_keys],
                "template": {"key": tpl_key,
                             "name": (TPL.TEMPLATES.get(tpl_key) or {}).get("name", "")},
                "skills_used": [{"code": s["code"], "name": s["name"],
                                 "category": s["category"],
                                 "evidence": s.get("evidence_level", ""),
                                 "guideline": s.get("guideline", ""),
                                 "warning": s.get("warning", "")}
                                for s in skills],
                "red_flags": red_flags,
                "needs_human": needs_human,
                "provider": provider,
                "model": model,
                "session_ctx": {
                    "is_followup": session_ctx.get("is_followup", False),
                    "turns": session_ctx.get("turns", []),
                    "last_conclusion": session_ctx.get("last_conclusion", ""),
                },
                "followups": followups,
                "reminders": engine.due_reminders(member_id),
                "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            })
        except Exception as e:      # noqa: BLE001
            yield _sse_line({"type": "error",
                             "message": f"问诊失败：{type(e).__name__}: {e}"})

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


def _deterministic_snapshot(member_id: int, question: str,
                             red_flags: list[dict[str, Any]]) -> dict[str, Any]:
    """★ 规则层算出的「数据快照」—— 不等 AI，先给用户看。

    内容：命中红旗 + 与问题相关的关键指标 + 生活化四象限的分数。
    """
    snap: dict[str, Any] = {"red_flags": len(red_flags), "metrics": [],
                             "quadrants": []}
    # 关键指标：优先取与问题相关的
    series = LS.merged_series(member_id)
    q = question or ""
    rel = [c for c in series if c.lower() in q.lower() or
           any(w.lower() in q.lower() for w in _METRIC_WORDS.get(c, []))]
    codes = rel[:4] if rel else [c for c in ("bmi", "ua", "ldl", "sbp")
                                 if c in series][:4]
    for c in codes:
        rows = series.get(c) or []
        if not rows:
            continue
        st = LS.series_stats(rows)
        last = rows[-1]
        snap["metrics"].append({
            "code": c,
            "name": last.get("name") or c,
            "value": last.get("value"),
            "unit": last.get("unit") or "",
            "date": last.get("date"),
            "ref_low": st.get("min", 0) if False else 0,
            "flag": last.get("flag") or "normal",
            "trend": st.get("slope_per_week", 0),
        })
    try:
        ov = LS.lifestyle_overview(member_id)
        snap["quadrants"] = [
            {"key": x["key"], "name": x["name"], "emoji": x["emoji"],
             "score": x["score"], "level": x["level"]}
            for x in ov.get("quadrants", [])]
        snap["overall"] = ov.get("overall_label")
    except Exception:      # noqa: BLE001
        pass
    return snap


#: 指标 code → 中文关键词（用于把问题里的词匹配到指标）
_METRIC_WORDS = {
    "bmi": ["bmi", "体重指数", "肥胖"],
    "weight": ["体重", "称重"],
    "waist": ["腰围"],
    "ua": ["尿酸", "痛风"],
    "ldl": ["低密度", "ldl"],
    "hdl": ["高密度", "hdl"],
    "tc": ["总胆固醇", "胆固醇"],
    "tg": ["甘油三酯", "triglyceride"],
    "glu": ["血糖", "糖"],
    "hba1c": ["糖化"],
    "sbp": ["血压", "收缩压"],
    "dbp": ["舒张压"],
    "alt": ["转氨酶", "肝"],
    "ast": ["转氨酶", "肝"],
    "plt": ["血小板"],
    "sleep_hours": ["睡眠", "睡"],
    "steps": ["步数", "走"],
    "hr": ["心率"],
}


@app.get("/api/chat/history")
def api_chat_history(session_id: str = "", member_id: int = 0) -> dict[str, Any]:
    """★ 2026-12-02：原来只有传 session_id 才能查，空的返回空数组 ——
    这条路由等于「只有外壳没有内容」（孤儿路由）。
    现在：
      · 传 session_id → 该会话的全部问答（点回旧会话时用）
      · 不传 session_id → 返回**会话列表**（历史会话侧栏用）
    """
    if session_id:
        return {"items": store.list_chats(session_id), "mode": "session"}
    return {"items": store.list_chat_sessions(member_id),
            "mode": "sessions"}


# ================================================================
# 知识库
# ================================================================
@app.get("/api/skills")
def api_skills(category: str = "", keyword: str = "") -> dict[str, Any]:
    items = store.list_skills(category)
    if keyword:
        k = keyword.lower()
        items = [s for s in items
                 if k in str(s.get("name", "")).lower()
                 or k in str(s.get("summary", "")).lower()
                 or k in str(s.get("keywords", "")).lower()
                 or k in str(s.get("content", "")).lower()]
    return {"items": items}


@app.get("/api/skills/{code}")
def api_skill(code: str) -> dict[str, Any]:
    s = store.get_skill(code)
    if not s:
        raise HTTPException(status_code=404, detail="找不到这个 skill")
    return s


@app.get("/api/red-flags")
def api_red_flags() -> dict[str, Any]:
    return {"items": store.list_red_flags()}


# ================================================================
# 用药 / 随访 / 处方
# ================================================================
@app.get("/api/medications")
def api_medications(member_id: int = 0) -> dict[str, Any]:
    return {"items": store.list_medications(member_id)}


@app.post("/api/medications")
def api_upsert_medication(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    member_id = int(data.get("member_id") or 0)
    if not member_id:
        raise HTTPException(status_code=400, detail="缺 member_id")
    try:
        mid = store.upsert_medication(member_id, data)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "id": mid,
            "items": store.list_medications(member_id)}


@app.patch("/api/medications/{mid}")
def api_update_medication(mid: int, data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    store.update_medication(mid, data)
    return {"ok": True}


@app.get("/api/tasks")
def api_tasks(member_id: int = 0, status: str = "") -> dict[str, Any]:
    return {"items": store.list_tasks(member_id, status)}


@app.post("/api/tasks")
def api_upsert_task(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    member_id = int(data.get("member_id") or 0)
    if not member_id:
        raise HTTPException(status_code=400, detail="缺 member_id")
    try:
        tid = store.upsert_task(member_id, data)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "id": tid, "items": store.list_tasks(member_id)}


@app.patch("/api/tasks/{tid}")
def api_update_task(tid: int, data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    store.update_task(tid, data)
    return {"ok": True}


@app.get("/api/prescriptions")
def api_prescriptions(member_id: int = 0) -> dict[str, Any]:
    return {"items": store.list_prescriptions(member_id)}


# ================================================================
# ★ 生活化总览（四象限 + 用药）
# ================================================================
@app.get("/api/lifestyle")
def api_lifestyle(member_id: int) -> dict[str, Any]:
    """★ 四象限生活化总览：睡眠 / 饮食 / 运动 / 情绪 + 用药。"""
    return LS.lifestyle_overview(member_id)


@app.get("/api/lifestyle/weight-plan")
def api_weight_plan(member_id: int) -> dict[str, Any]:
    """健身教练的核心：目标体重 + 安全减重速率 + 热量缺口。"""
    return LS.weight_plan(member_id)


@app.get("/api/small-multiples")
def api_small_multiples(member_id: int, limit: int = 12) -> dict[str, Any]:
    """★ 小倍数图表数据 —— 每个指标一张独立小图。"""
    return {"items": LS.small_multiples(member_id, limit=limit)}


@app.get("/api/metric-series")
def api_metric_series(member_id: int, code: str) -> dict[str, Any]:
    """单个指标的完整序列（体检 + 手动记录合并）。"""
    series = LS.merged_series(member_id)
    rows = series.get(code) or []
    if not rows:
        raise HTTPException(status_code=404, detail="没有这个指标的数据")
    st = LS.series_stats(rows)
    return {"code": code, "name": rows[-1].get("name"),
            "unit": rows[-1].get("unit"),
            "items": rows, "stats": st}


# ================================================================
# ★ 连续指标日志（手动记录）
# ================================================================
@app.get("/api/metrics/log")
def api_metric_logs(member_id: int, key: str = "",
                     date_from: str = "", date_to: str = "") -> dict[str, Any]:
    items = store.list_metric_logs(member_id, key, date_from, date_to)
    return {"items": items, "count": len(items),
            "specs": [{"key": k, "name": v[0], "unit": v[1],
                       "low": v[2], "high": v[3], "hint": v[4]}
                      for k, v in LS.LOG_METRIC_SPECS.items()]}


@app.post("/api/metrics/log")
def api_add_metric_log(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """★ 记一条连续指标（体重 / 睡眠 / 步数 / 血压…）。"""
    member_id = int(data.get("member_id") or 0)
    if not member_id:
        raise HTTPException(status_code=400, detail="缺 member_id")
    key = str(data.get("metric_key") or "").strip()
    if key not in LS.LOG_METRIC_SPECS:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的指标 {key!r}。可用：{'、'.join(LS.LOG_METRIC_SPECS)}")
    try:
        lid = store.add_metric_log(member_id, data)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "id": lid,
            "items": store.list_metric_logs(member_id, key)}


@app.delete("/api/metrics/log/{lid}")
def api_delete_metric_log(lid: int) -> dict[str, Any]:
    store.delete_metric_log(lid)
    return {"ok": True}


# ================================================================
# ★ 上传的医疗资料（病历 / 体检报告）
# ================================================================
@app.get("/api/documents")
def api_documents(member_id: int = 0) -> dict[str, Any]:
    items = store.list_documents(member_id)
    return {"items": items, "doc_types": docparse.DOC_TYPES}


@app.post("/api/documents/upload")
async def api_upload_document(
    file: UploadFile = File(...),
    member_id: int = Form(1),
    doc_type: str = Form("体检报告"),
    title: str = Form(""),
) -> dict[str, Any]:
    """★ 上传病历 / 体检报告（图片 / PDF / 文本）。"""
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="文件是空的")
    if len(data) > docparse.MAX_SIZE:
        raise HTTPException(
            status_code=400,
            detail=f"文件太大（{len(data)/1024/1024:.1f} MB），上限 20 MB")
    mime = file.content_type or (docparse.mimetypes.guess_type(
        file.filename or "")[0] or "application/octet-stream")
    if mime not in docparse.ALLOWED_MIME:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的文件类型 {mime}。"
                   f"支持：图片（png/jpg/webp）、PDF、纯文本")
    saved = docparse.save_upload(data, file.filename or "upload", mime, member_id)
    doc_id = store.add_document(member_id, {
        "doc_type": doc_type or "其他",
        "title": title or (file.filename or "未命名资料"),
        "file_name": saved["file_name"],
        "file_path": saved["file_path"],
        "mime": saved["mime"],
        "size": saved["size"],
        "status": "new",
    })
    return {"ok": True, "id": doc_id, "doc": store.get_document(doc_id)}


@app.post("/api/documents/{doc_id}/parse")
async def api_parse_document(doc_id: int) -> dict[str, Any]:
    """★ 用多模态 AI 解析资料 → 结构化指标 → 直接进总览。"""
    try:
        return await docparse.parse_document(doc_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:       # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"解析失败：{e}")


@app.get("/api/documents/{doc_id}")
def api_document(doc_id: int) -> dict[str, Any]:
    d = store.get_document(doc_id)
    if not d:
        raise HTTPException(status_code=404, detail="找不到这份资料")
    return d


@app.delete("/api/documents/{doc_id}")
def api_delete_document(doc_id: int) -> dict[str, Any]:
    store.delete_document(doc_id)
    return {"ok": True}


# ================================================================
# ★ 拍照识别实物卡路里
# ================================================================
@app.post("/api/food/photo")
async def api_food_photo(
    file: UploadFile = File(...),
    member_id: int = Form(1),
    description: str = Form(""),
    save: str = Form("1"),
) -> dict[str, Any]:
    """★ 拍照识别食物 + 估算热量/蛋白/碳水/脂肪。

    ``save=1`` 会把结果写进 ``health_meals`` 并同步一条热量到指标日志。
    """
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="没有收到图片")
    mime = file.content_type or "image/jpeg"
    try:
        result = await docparse.analyze_photo(data, mime, member_id, description)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:       # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"识别失败：{e}")

    if str(save) == "1":
        saved = docparse.save_photo(data, file.filename or "meal.jpg", mime,
                                    member_id)
        meal_id = store.add_meal(member_id, {
            "eaten_at": store.today(),
            "meal_type": result["meal_type"],
            "description": description or "（拍照识别）",
            "photo_path": saved["photo_path"],
            "foods": result["foods"],
            "kcal": result["total_kcal"],
            "protein": result["total_protein"],
            "carb": result["total_carb"],
            "fat": result["total_fat"],
            "confidence": result["confidence"],
            "note": result.get("notes", ""),
        })
        # 同步一条当日热量到指标日志（这样饮食象限有数据）
        today_kcal = sum(float(m.get("kcal") or 0)
                         for m in store.list_meals(member_id)
                         if str(m.get("eaten_at"))[:10] == store.today())
        store.add_metric_log(member_id, {
            "metric_key": "kcal_in",
            "value": today_kcal,
            "unit": "kcal",
            "measured_at": store.today(),
            "source": "photo",
            "note": f"来自拍照识别（{result['meal_type']}）",
        })
        result["meal_id"] = meal_id
    return {"ok": True, **result}


@app.get("/api/meals")
def api_meals(member_id: int, date_from: str = "",
              date_to: str = "") -> dict[str, Any]:
    return {"items": store.list_meals(member_id, date_from, date_to)}


@app.delete("/api/meals/{meal_id}")
def api_delete_meal(meal_id: int) -> dict[str, Any]:
    store.delete_meal(meal_id)
    return {"ok": True}


# ================================================================
# ★ 标准回复模板
# ================================================================
@app.get("/api/templates")
def api_templates() -> dict[str, Any]:
    """几套标准回复模板（给前端展示与选择）。"""
    return {"items": TPL.template_meta()}


# ================================================================
# ★★ 2026-12-04：跟进与提醒（新增路由，不改现有路由签名）
# ---------------------------------------------------------------
# 用户原话：「跟进性也很差，也不能主动提醒」
#
# 设计：
#   · 跟进项 / 复查任务复用已有的 `health_tasks` 表（不新建表）
#   · 提醒 = 到期 / 逾期 / 临近的 pending 任务
#   · 每条提醒带**明确的行动按钮**（记录体重 / 标记完成 / 延期）
# ================================================================

@app.get("/api/reminders")
def api_reminders(member_id: int = 0, days_ahead: int = 7) -> dict[str, Any]:
    """★ 到期提醒卡片（模块首页显示）。

    返回 ``{"items": [...], "count": n, "overdue": n}``。
    每条 item 带 ``urgency``（overdue / due / soon）与 ``actions``。
    """
    if not member_id:
        members = store.list_members()
        if not members:
            return {"items": [], "count": 0, "overdue": 0}
        member_id = int(members[0]["id"])
    items = engine.due_reminders(member_id, days_ahead=days_ahead)
    return {
        "items": items,
        "count": len(items),
        "overdue": len([i for i in items if i["urgency"] == "overdue"]),
        # ★ 顶部通用按钮（每条提醒里也有各自的 actions）
        "actions": ["记录今天体重", "标记已完成", "延期"],
    }


@app.get("/api/followups")
def api_followups(member_id: int = 0, status: str = "") -> dict[str, Any]:
    """★ 跟进项列表（会诊后生成的「上次让你做的事」）。"""
    if not member_id:
        members = store.list_members()
        if not members:
            return {"items": []}
        member_id = int(members[0]["id"])
    items = store.list_tasks(member_id, status=status) if status \
        else store.list_tasks(member_id)
    return {"items": items}


@app.post("/api/followups")
def api_add_followup(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """★ 手动加一条跟进项。"""
    member_id = int(data.get("member_id") or 0)
    if not member_id:
        raise HTTPException(status_code=400, detail="缺 member_id")
    title = str(data.get("title") or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="跟进标题不能为空")
    payload = {
        "title": title,
        "category": str(data.get("category") or "随访"),
        "due_at": str(data.get("due_at") or ""),
        "tier": str(data.get("tier") or "P1"),
        "department": str(data.get("department") or ""),
        "why": str(data.get("why") or ""),
        "status": str(data.get("status") or "pending"),
        "result": str(data.get("result") or ""),
    }
    try:
        tid = store.upsert_task(member_id, payload)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "id": tid}


@app.patch("/api/followups/{tid}")
def api_update_followup(tid: int, data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """★ 标记完成 / 延期 / 记录结果。

    body: ``{"status": "done"|"pending"|"skipped", "due_at": "YYYY-MM-DD",
    "result": "..."}``
    """
    store.update_task(tid, data)
    return {"ok": True}


@app.post("/api/reminders/{tid}/action")
def api_reminder_action(tid: int, data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """★ 提醒卡片的行动按钮 —— 一个入口做三件事。

    body:
      · ``{"action": "record_weight", "member_id": 17, "value": 91.2}``
        → 记一条体重到 health_metrics_log（源=reminder），并把这条跟进标记完成
      · ``{"action": "complete", "result": "已查，尿酸 460"}``
        → 标记完成
      · ``{"action": "postpone", "days": 7}``
        → 延期 N 天
    """
    action = str(data.get("action") or "").strip()
    if action == "complete":
        store.mark_followup_done(tid, str(data.get("result") or "已完成"))
        return {"ok": True, "action": action}
    if action == "postpone":
        days = int(data.get("days") or 7)
        store.postpone_followup(tid, days, str(data.get("result") or ""))
        return {"ok": True, "action": action, "days": days}
    if action == "record_weight":
        member_id = int(data.get("member_id") or 0)
        value = float(data.get("value") or 0)
        if not member_id or not value:
            raise HTTPException(status_code=400,
                                detail="记体重需要 member_id 和 value")
        from datetime import date as _date
        lid = store.add_metric_log(member_id, {
            "metric_key": "weight",
            "value": value,
            "unit": "kg",
            "measured_at": str(data.get("measured_at")
                               or _date.today().isoformat()),
            "source": "reminder",
            "note": str(data.get("note") or "来自提醒卡片"),
        })
        store.mark_followup_done(tid, "已记录体重 %s kg" % value)
        return {"ok": True, "action": action, "log_id": lid, "value": value}
    raise HTTPException(status_code=400,
                        detail="未知 action：%s（可用 complete/postpone/"
                               "record_weight）" % action)


@app.get("/api/session-context")
def api_session_context(session_id: str, question: str = "") -> dict[str, Any]:
    """★ 会话上下文（多轮连贯性）—— 前端可用来显示「上文摘要」。"""
    if not session_id:
        return {"turns": [], "is_followup": False}
    ctx = engine._session_context_for(session_id, question)
    return ctx


# ================================================================
# ★ 健康总览（合并「总览」与「趋势」—— 用户说「就是一个事情」）
# ---------------------------------------------------------------
# 设计：/api/overview 一次返回
#   ① facts        —— 规则层算出的真实事实（确定性）
#   ② ai_summary   —— AI 解读（说人话，标「AI 解读」）
#   ③ trend        —— 趋势图数据（原来在独立 tab 里，现在内嵌）
#   ④ wellness     —— 康养方案（吃饭 + 运动）
# → 前端只有**一个**「健康总览」入口，趋势作为它的内嵌分段。
# ================================================================
@app.get("/api/overview")
def api_overview(member_id: int = 0, limit: int = 12) -> dict[str, Any]:
    """★ 健康总览 —— 合并原「健康总览」+「指标趋势」。"""
    if not member_id:
        members = store.list_members()
        if not members:
            raise HTTPException(status_code=400, detail="还没有健康档案")
        member_id = int(members[0]["id"])
    facts = wellness.overview_facts(member_id)
    lifestyle = LS.lifestyle_overview(member_id)
    wplan = LS.weight_plan(member_id)
    plan_rows = wellness.build_wellness_plan(member_id)
    return {
        "member_id": member_id,
        "facts": facts,
        "lifestyle": lifestyle,
        "weight_plan": wplan,
        "wellness": plan_rows,
        "trend": {"items": LS.small_multiples(member_id, limit=limit)},
        "disclaimer": wellness.DISCLAIMER,
    }


_OVERVIEW_SYSTEM = """你是一名健康管理助理，负责把用户的**真实健康记录**读成一句人话。

**严格规则**
1. 只能使用用户消息里给出的事实包（facts）。**绝对不要编造**没出现的数字、时间或结论。
2. **不下诊断**。异常值只能说「建议复查 / 咨询医生」，不能说「你患有 XX 病」。
3. **不给药物剂量建议**。
4. 如果记录不足，就直说「记录还太少，补充 X 就能看出变化」。

**输出格式（严格用这三个小标题，不要别的）**
## 一句话
（不超过 40 字，读者第一眼能懂的整体状态）

## 值得注意
（1~3 条，每条一行，以「- 」开头。异常只写「建议复查/咨询医生」）

## 接下来做什么
（1~3 条，每条一行，以「- 」开头，全部是用户今天就能做的小动作）

**语言**：口语、具体、不用术语。中文。"""


@app.post("/api/overview/ai-summary")
async def api_overview_ai_summary(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """★ AI 解读 —— 读最近的真实数据说人话（标注「AI 解读」）。

    ★ 失败不阻塞页面：返回 ok=False + 规则层摘要，前端照样能看。
    """
    member_id = int(data.get("member_id") or 0)
    if not member_id:
        members = store.list_members()
        if not members:
            raise HTTPException(status_code=400, detail="还没有健康档案")
        member_id = int(members[0]["id"])
    facts = wellness.overview_facts(member_id)
    prompt = ("以下是这位用户的真实健康记录事实包（JSON）：\n\n"
              + json.dumps(facts, ensure_ascii=False, indent=1)
              + "\n\n请按要求输出三段解读。")
    try:
        d = await ai_helper.chat(_OVERVIEW_SYSTEM, prompt,
                                 temperature=0.3, max_tokens=900)
        text = str(d.get("text") or "").strip()
    except Exception as e:       # noqa: BLE001
        return {"ok": False, "error": str(e), "summary": "",
                "disclaimer": wellness.DISCLAIMER}
    if not text:
        return {"ok": False, "error": "AI 没有返回内容", "summary": "",
                "disclaimer": wellness.DISCLAIMER}
    return {"ok": True, "summary": text,
            "model": d.get("model", ""), "provider": d.get("provider", ""),
            "disclaimer": wellness.DISCLAIMER}


# ================================================================
# ★ 康养方案（吃饭 + 运动 + 跟进打卡）
# ================================================================
@app.get("/api/wellness")
def api_wellness(member_id: int = 0) -> dict[str, Any]:
    """★ 康养方案 —— 每日饮食建议 + 运动建议 + 跟进清单。"""
    if not member_id:
        members = store.list_members()
        if not members:
            raise HTTPException(status_code=400, detail="还没有健康档案")
        member_id = int(members[0]["id"])
    return wellness.build_wellness_plan(member_id)


@app.post("/api/wellness/apply")
def api_wellness_apply(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """★ 把康养方案落库（meals / tasks / plans），可打卡跟进。"""
    member_id = int(data.get("member_id") or 0)
    if not member_id:
        members = store.list_members()
        if not members:
            raise HTTPException(status_code=400, detail="还没有健康档案")
        member_id = int(members[0]["id"])
    try:
        out = wellness.apply_wellness_plan(
            member_id,
            with_meals=bool(data.get("with_meals", True)),
            with_tasks=bool(data.get("with_tasks", True)),
            with_plan=bool(data.get("with_plan", True)),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    out["ok"] = True
    out["disclaimer"] = wellness.DISCLAIMER
    return out


# ================================================================
# ★ 快捷录入（一步输入即存 + 批量补录）
# ================================================================
@app.get("/api/quick-entry/specs")
def api_quick_entry_specs() -> dict[str, Any]:
    """快捷录入条要用的元信息（指标 / 提示 / 姿势提醒）。"""
    return wellness.quick_entry_specs()


@app.post("/api/quick-entry")
def api_quick_entry(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """★ 快捷录入：体重 / 血压 / 心率 / 体温，一步输入即存。

    ★ 只存用户录入的数据 —— 不生成、不补全任何历史。
    """
    member_id = int(data.get("member_id") or 0)
    if not member_id:
        members = store.list_members()
        if not members:
            raise HTTPException(status_code=400, detail="还没有健康档案")
        member_id = int(members[0]["id"])
    out = wellness.quick_entry(member_id, data)
    out["member_id"] = member_id
    return out


# ================================================================
# 静态
# ================================================================
if WEB_DIR.exists():
    app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")





def _resolve_port(default: int) -> int:
    """★ ★ 决定本模块用哪个端口（★ ★ 2026-12-08）★★ ★

    ★ ★ ★ 优先级：★ ★ ★
    ★ ★ ★ · argv 里的 ``--port N``（★ ★ ★ supervisor 传进来的）★★★ ★ ★
    ★ ★ ★ · ``AIHUB_PORT_OFFSET``（★ ★ ★ 桌面版整体偏移，★ ★ ★ 避免和开发版撞）★★★ ★ ★
    ★ ★ ★ · 模块默认端口 ★ ★ ★
    """
    import os
    import sys as _sys
    argv = list(_sys.argv)
    for i, a in enumerate(argv):
        if a == "--port" and i + 1 < len(argv):
            try:
                return int(argv[i + 1])
            except ValueError:
                break
        if a.startswith("--port="):
            try:
                return int(a.split("=", 1)[1])
            except ValueError:
                break
    try:
        off = int(os.environ.get("AIHUB_PORT_OFFSET", "0") or 0)
    except ValueError:
        off = 0
    if off:
        return default + off
    return default


def main() -> None:
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=_resolve_port(8922),
                   log_level="warning")


if __name__ == "__main__":
    main()
