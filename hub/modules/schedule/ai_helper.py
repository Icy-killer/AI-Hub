"""个人行程日历 · AI 能力（解析口述 / 截图 / 生成每日简报）。

**铁律：模型走工作台。**
本模块不读任何 ``*_API_KEY``，统一从 ``hub.ai`` 拿引擎与对话能力。

**AI 只做「只有 AI 能做」的事**
--------------------------
``smart.py`` 里的准备项、提醒、关联都是**规则**推的 —— 稳定、可复现、可解释。
AI 用在三个规则做不了的地方：

1. **解析口述/截图**（「明天下午三点跟老张碰个面，记得带方案」→ 结构化事件）
   这需要理解自然语言和图片，规则做不了。
2. **生成每日简报**（把今天/本周的事讲成一段人话，而不是罗列条目）
3. **补齐上下文**（会议要准备什么 —— 规则给模板，AI 给「这次具体是什么」）

**信任边界**
------------
AI 解析出来的日期/时间会**标注为「AI 推断」**，并且不会直接覆盖用户已有条目。
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from typing import Any, AsyncIterator

from hub import ai as hub_ai
from hub import ai_service


class ScheduleAIError(Exception):
    """AI 调用失败，message 写给人看。"""


#: 结构化任务（解析 JSON）优先用这些模型 —— 它们不吃 token 做 reasoning，
#: 输出 JSON 又稳又快。本地默认那个 qwen3.6-35b 是推理模型，
#: 几百 token 全花在 reasoning 上，正文容易空。
_STRUCTURED_MODELS = ("deepseek-v4-flash", "qwen3-9b", "gpt-4o-mini",
                      "deepseek-chat", "qwen3-8b")


async def _pick_structured_model() -> str:
    """找一个适合结构化输出的模型名；找不到就返回空（用工作台默认）。

    ★ 本地 LM Studio 的模型不一定已加载（`deepseek-v4-flash-0731` 就没加载，
      强行指定会 400）。所以这里必须**先探活再选**，探不通就退回默认模型。
    """
    # 本地 LM Studio 的模型列表最全，优先从那儿挑
    for pid in ("lmstudio", "local"):
        try:
            models = await hub_ai.ai.list_models(pid)
        except Exception:      # noqa: BLE001
            continue
        names = []
        for m in (models or []):
            if isinstance(m, dict):
                names.append(str(m.get("id") or m.get("name") or ""))
            else:
                names.append(str(m))
        for mid in _STRUCTURED_MODELS:
            for n in names:
                if n == mid or n.startswith(mid):
                    return n
    return ""


async def _model_works(model: str) -> bool:
    """探一下这个模型能不能真的跑起来（LM Studio 的模型可能没加载）。"""
    if not model:
        return False
    try:
        res = await hub_ai.ai.chat(
            [{"role": "user", "content": "回复两个字：可用"}],
            model=model, temperature=0.0, max_tokens=64)
        return bool(str(res.to_dict().get("text") or "").strip())
    except Exception:      # noqa: BLE001
        return False


async def _chat(messages: list[dict[str, str]], *, temperature: float = 0.4,
                max_tokens: int = 1200, structured: bool = False) -> dict[str, Any]:
    """调工作台的对话引擎。

    ★ 2026-11-30 修正：本地跑的是 **推理模型**（qwen3.6-35b 这类），
      它会先花几百 token 写 reasoning，再写正文。
      max_tokens 给小了 → token 全被 reasoning 吃掉 → 正文是空的。
      所以这里给足预算（默认 3200），并检查是不是「只有 reasoning 没有正文」。
    """
    kwargs: dict[str, Any] = {
        "temperature": temperature,
        "max_tokens": max(max_tokens, 3200),
    }
    if structured:
        mid = await _pick_structured_model()
        # ★ 探活：本地模型可能列出来了但没加载，指定它会直接 400。
        #   探不通就退回工作台默认路由，绝不因为选模型把整个功能搞挂。
        if mid and await _model_works(mid):
            kwargs["model"] = mid
    try:
        res = await ai_service.chat(messages, **kwargs)
    except ai_service.AIServiceError as e:
        raise ScheduleAIError(str(e)) from e
    # ★ ai_service.chat 现在直接返回 dict（不再是有 .to_dict() 的对象），
    #   两种形态都兼容一下 —— 免得统一层一改就整片崩。
    d = res.to_dict() if hasattr(res, "to_dict") else dict(res)
    if not str(d.get("text") or "").strip():
        usage = d.get("usage") or {}
        reason = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
        # 正文空 + 有 reasoning → 是 token 不够，不是模型坏了
        if reason:
            raise ScheduleAIError(
                f"模型推理占用了 {reason} token，没剩额度写正文。"
                f"请换用非推理模型，或调高 max_tokens。")
        raise ScheduleAIError("模型没有返回内容")
    return d


async def _vision(prompt: str, images: list[dict[str, Any]], *,
                  system: str = "", temperature: float = 0.2,
                  max_tokens: int = 1600) -> dict[str, Any]:
    """带图片的一次调用（走统一层，统一层会注入个人档案）。"""
    try:
        d = await ai_service.vision(
            prompt, images,
            system_prompt=system,
            temperature=temperature,
            max_tokens=max(max_tokens, 3200),
        )
    except ai_service.AIServiceError as e:
        raise ScheduleAIError(str(e)) from e
    if not str(d.get("text") or "").strip():
        raise ScheduleAIError("模型没有返回内容（视觉解析）")
    return d


# ================================================================
# 1. 解析口述 / 截图 → 结构化事件
# ================================================================

_PARSE_SYSTEM = """你是一个日程解析器。用户会用自然语言或给你一张截图（聊天记录、
白板照片、便签、会议纪要截图），里面包含要做的事。

请把它们解析成 JSON 数组，每个元素是一个事件：
{
  "title": "事件/待办标题（简短，用动词开头）",
  "kind": "event" 或 "todo",
  "start_at": "2026-12-01T15:00" 或 "" （没有明确时间就空字符串）,
  "end_at": "2026-12-01T16:00" 或 "",
  "due_at": "2026-12-03" 或 "" （待办的截止日，没有就空字符串）,
  "location": "地点" 或 "",
  "owner": "负责人" 或 "",
  "priority": "高" / "中" / "低",
  "note": "补充说明（可空）",
  "people": ["提到的人名"],
  "confidence": 0.0 到 1.0
}

规则：
1. 只输出 JSON 数组，不要任何解释文字、不要 markdown 代码块。
2. 「今天/明天/后天/下周三」等相对时间，换算成绝对时间（基于 {today}）。
3. 拿不准时间就留空，不要瞎猜。
4. 截图里如果有多个事项，逐条拆开。
5. 语气词、寒暄、表情符号不要进 title。
6. 如果内容里提到了会议名称、议程、需要的材料，放进 note。
"""


def _extract_json(text: str) -> list[dict[str, Any]]:
    """从模型输出里抠出 JSON 数组。"""
    t = (text or "").strip()
    if not t:
        return []
    t = re.sub(r"^```(?:json)?|```$", "", t, flags=re.M).strip()
    # 直接是数组
    m = re.search(r"\[.*\]", t, re.S)
    if m:
        try:
            v = json.loads(m.group(0))
            return v if isinstance(v, list) else []
        except ValueError:
            pass
    # 退化：抓对象
    m = re.search(r"\{.*\}", t, re.S)
    if m:
        try:
            v = json.loads(m.group(0))
            return v if isinstance(v, list) else [v]
        except ValueError:
            pass
    return []


def _normalize(item: dict[str, Any]) -> dict[str, Any]:
    """把模型输出规范成内部结构。"""
    kind = str(item.get("kind") or "").strip()
    if kind not in ("event", "todo"):
        # 有明确开始时间 → 行程；否则 → 待办
        kind = "event" if str(item.get("start_at") or "").strip() else "todo"

    def _iso(v: Any) -> str:
        s = str(v or "").strip()
        if not s:
            return ""
        s = s.replace(" ", "T")
        s = re.sub(r"(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2}):\d+", r"\1T\2:\3", s)
        if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
            return s
        if re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", s):
            return s
        return ""

    return {
        "title": str(item.get("title") or "").strip()[:120],
        "kind": kind,
        "start_at": _iso(item.get("start_at")),
        "end_at": _iso(item.get("end_at")),
        "due_at": _iso(item.get("due_at"))[:10],
        "location": str(item.get("location") or "").strip()[:120],
        "owner": str(item.get("owner") or "").strip()[:60],
        "priority": (str(item.get("priority") or "中").strip() or "中"),
        "note": str(item.get("note") or "").strip()[:800],
        "people": [str(x).strip() for x in (item.get("people") or [])
                   if str(x).strip()][:10],
        "confidence": float(item.get("confidence") or 0.6),
    }


async def parse_input(text: str = "", image: dict[str, Any] | None = None,
                      today: date | None = None) -> dict[str, Any]:
    """把口述/截图解析成事件列表。

    返回 {"items": [...], "raw": "...", "provider": "...", "model": "..."}
    """
    today = today or date.today()
    system = _PARSE_SYSTEM.replace("{today}", today.isoformat())

    parts: list[str] = []
    if text.strip():
        parts.append("以下是用户口述/输入的内容：\n" + text.strip())
    if image:
        parts.append("请同时看这张图片里的日程与待办信息。")
    if not parts:
        return {"items": [], "raw": "", "provider": "", "model": ""}

    prompt = "\n\n".join(parts) + "\n\n现在输出 JSON 数组。"

    if image:
        res = await _vision(prompt, [image], system=system)
    else:
        res = await _chat([{"role": "system", "content": system},
                           {"role": "user", "content": prompt}],
                          temperature=0.2, max_tokens=1400, structured=True)

    raw = res.get("text", "")
    items = [_normalize(x) for x in _extract_json(raw)]
    items = [x for x in items if x["title"]]
    return {
        "items": items,
        "raw": raw,
        "provider": res.get("provider", ""),
        "model": res.get("model", ""),
    }


# ================================================================
# 2. 每日简报
# ================================================================

async def daily_briefing(events: list[dict[str, Any]],
                         todos: list[dict[str, Any]],
                         focus: list[dict[str, Any]],
                         conflicts: list[dict[str, Any]],
                         weather: str = "",
                         now: datetime | None = None) -> dict[str, Any]:
    """把今天的事讲成一段人话（而不是罗列条目）。"""
    now = now or datetime.now()
    if not events and not todos:
        return {"text": "今天没有安排。可以安心做点自己的事。",
                "provider": "", "model": ""}

    lines: list[str] = []
    lines.append(f"今天是 {now.strftime('%m月%d日')} {['周一','周二','周三','周四','周五','周六','周日'][now.weekday()]}。")
    if weather:
        lines.append(f"天气：{weather}。")

    if focus:
        lines.append("")
        lines.append("**今天最该做的**：")
        for f in focus[:3]:
            lines.append(f"- {f.get('title')}（{f.get('why')}）")

    if events:
        lines.append("")
        lines.append("**日程**：")
        for e in events[:6]:
            t = str(e.get("start_at") or "")[11:16]
            loc = f" @ {e['location']}" if e.get("location") else ""
            lines.append(f"- {t} {e.get('title')}{loc}")

    if todos:
        lines.append("")
        lines.append("**待办**：")
        for td in todos[:6]:
            due = f"（{td['due_at']} 截止）" if td.get("due_at") else ""
            who = f"〔{td['owner']}〕" if td.get("owner") else ""
            lines.append(f"- {td.get('title')}{who}{due}")

    if conflicts:
        lines.append("")
        lines.append("**注意：有时间冲突**")
        for c in conflicts[:3]:
            lines.append(f"- {c.get('a_title')} 与 {c.get('b_title')} 撞了")

    prompt = "\n".join(lines)
    system = ("你是我的日程助理。把下面的结构化信息写成一段**自然、简短**的中文简报，"
              "不要罗列成流水账，要点出「最要紧的一件事」和「有什么风险」。"
              "150 字以内，口语化。")
    res = await _chat([{"role": "system", "content": system},
                       {"role": "user", "content": prompt}],
                      temperature=0.5, max_tokens=400)
    return {
        "text": res.get("text", "").strip(),
        "provider": res.get("provider", ""),
        "model": res.get("model", ""),
    }


async def daily_briefing_stream(events: list[dict[str, Any]],
                                todos: list[dict[str, Any]],
                                focus: list[dict[str, Any]],
                                conflicts: list[dict[str, Any]],
                                weather: str = "",
                                now: datetime | None = None
                                ) -> AsyncIterator[str]:
    """★ 流式版每日简报（2026-12-04）。

    ★ 为什么要有流式版：
      原来的 ``daily_briefing`` 是一次性返回 → 前端要等 5~10 秒白屏，
      用户只看到「AI 正在梳理…」，很容易以为功能坏了 / 骗人的。
      → 逐段吐字，用户从第一秒就在看内容。

    与 ``daily_briefing`` 的 prompt 完全一致（同一个「说得准」的口径）。
    """
    now = now or datetime.now()
    if not events and not todos:
        yield "今天没有安排。可以安心做点自己的事。"
        return

    lines: list[str] = []
    lines.append(f"今天是 {now.strftime('%m月%d日')} "
                 f"{['周一','周二','周三','周四','周五','周六','周日'][now.weekday()]}。")
    if weather:
        lines.append(f"天气：{weather}。")

    if focus:
        lines.append("")
        lines.append("**今天最该做的**：")
        for f in focus[:3]:
            lines.append(f"- {f.get('title')}（{f.get('why')}）")

    if events:
        lines.append("")
        lines.append("**日程**：")
        for e in events[:6]:
            t = str(e.get("start_at") or "")[11:16]
            loc = f" @ {e['location']}" if e.get("location") else ""
            lines.append(f"- {t} {e.get('title')}{loc}")

    if todos:
        lines.append("")
        lines.append("**待办**：")
        for td in todos[:6]:
            due = f"（{td['due_at']} 截止）" if td.get("due_at") else ""
            who = f"〔{td['owner']}〕" if td.get("owner") else ""
            lines.append(f"- {td.get('title')}{who}{due}")

    if conflicts:
        lines.append("")
        lines.append("**注意：有时间冲突**")
        for c in conflicts[:3]:
            lines.append(f"- {c.get('a_title')} 与 {c.get('b_title')} 撞了")

    prompt = "\n".join(lines)
    system = ("你是我的日程助理。把下面的结构化信息写成一段**自然、简短**的中文简报，"
              "不要罗列成流水账，要点出「最要紧的一件事」和「有什么风险」。"
              "150 字以内，口语化。")
    try:
        it = ai_service.stream_with_profile(
            [{"role": "system", "content": system},
             {"role": "user", "content": prompt}],
            temperature=0.5, max_tokens=400)
        async for piece in it:
            if piece:
                yield piece
    except ai_service.AIServiceError as e:
        raise ScheduleAIError(str(e)) from e


# ================================================================
# 3. 会议准备项：AI 补充「这次具体是什么」
# ================================================================

async def enrich_prep(event_title: str, context: str = "",
                      base_items: list[dict[str, str]] | None = None
                      ) -> list[dict[str, str]]:
    """规则给模板，AI 给「这次具体要准备什么」。

    失败就返回原模板（不阻断）。
    """
    base_items = base_items or []
    if not base_items:
        return base_items
    ctx = (context or "")[:1200]
    system = ("你是会务助理。根据会议标题和背景，把「准备项」改写成针对**这一次会议**的具体清单，"
              "每条一句话，说清「准备什么 + 为什么这次需要」。最多 5 条。"
              "只输出 JSON 数组，每项 {\"item\": \"...\", \"why\": \"...\"}。")
    prompt = (f"会议标题：{event_title}\n"
              + (f"会议背景：{ctx}\n" if ctx else "")
              + f"\n通用准备项（请据此具体化）：\n"
              + "\n".join(f"- {b['item']}" for b in base_items))
    try:
        res = await _chat([{"role": "system", "content": system},
                           {"role": "user", "content": prompt}],
                          temperature=0.4, max_tokens=700)
        items = _extract_json(res.get("text", ""))
        out = []
        for it in items[:5]:
            if isinstance(it, dict) and it.get("item"):
                out.append({"item": str(it["item"])[:120],
                            "why": str(it.get("why") or "")[:120]})
        return out or base_items
    except ScheduleAIError:
        return base_items

async def ask_stream(question: str, context: dict[str, Any]
                     ) -> AsyncIterator[str]:
    """★ 流式问答（逐段文本）。签名与 ``ask`` 对齐。"""
    q = str(question or "").strip()
    if not q:
        raise ScheduleAIError("问题不能为空")
    system = ("你是我的日程助理，回答要**结合我真实的日程和待办**，"
              "不要泛泛而谈。回答简短、具体、可执行。")
    try:
        it = ai_service.stream_with_profile(
            [{"role": "system", "content": system},
             {"role": "user", "content": "我的日程：\n"
              + json.dumps(context, ensure_ascii=False, indent=1)
              + f"\n\n问题：{q}"}],
            temperature=0.4, max_tokens=3200)
        async for piece in it:
            yield piece
    except ai_service.AIServiceError as e:
        raise ScheduleAIError(str(e)) from e


# ============================================================
# ★ AI 行程管家（2026-12-01）
# ============================================================

def _prep_text(e: dict[str, Any]) -> str:
    """会前准备的可读文本。

    ★ prep_items 存的是**字典**（{"item": "...", "why": "..."}），
      不是字符串列表 —— 直接 join 会抛 TypeError。
      这里兼容两种形态（旧的纯字符串列表也要能读）。
    """
    items = e.get("prep_items") or []
    out: list[str] = []
    for it in items:
        if isinstance(it, dict):
            txt = str(it.get("item") or it.get("text") or "").strip()
        else:
            txt = str(it or "").strip()
        if txt:
            out.append(txt)
    return "、".join(out)


_ADVISE_SYSTEM = """你是一位帮我打理行程的私人助理，名字叫「小历」。
用户是贾虎，制造业管理者，日程很满，最讨厌被会议和临时事项打乱节奏。

我会给你：
- 今天的日程（时间、标题、地点、会前准备）
- 本周待办
- 已知冲突（时间重叠）
- 用户这次特别关注的点（focus）

请给出**可执行**的整改建议。每条建议必须包含：
- `title` 一句话说明要改什么
- `why` 为什么（结合具体的时间/地点/待办，不要空话）
- `action` 只能是这些之一：
    reschedule（改期） / add_prep（补会前准备） / add_todo（加待办）
    / add_reminder（加提醒） / split（把一个长会拆成两段）
- `payload` 具体的参数：
    reschedule → {new_start: "2026-12-02T10:00", reason: "..."}
    add_prep    → {text: "带上 M30 样机"}
    add_todo    → {title: "...", due_at: "...", priority: "高"}
    add_reminder→ {title: "...", start_at: "..."}
    split       → {first_end: "...", second_start: "...", second_end: "...",
                     second_title: "..."}
- `event_id` 相关事件的 id（改期/补准备/拆分时必填）

要求：
1. **最多 3 条**，按重要性排序，宁缺毋滥。
2. 每条都要指向**具体的时间点或具体的事**，不要泛泛而谈。
3. 如果日程没有明显问题，就返回空数组（不要硬凑建议）—— 这比乱建议好。
4. 不要输出 markdown 以外的格式，用 JSON 数组。

输出格式：
[{"title":"...","why":"...","action":"...","event_id":12,"payload":{...}}]
"""

_ADVISE_USER = """今天的日程：
{today}

本周待办：
{todos}

已知冲突：
{conflicts}

用户特别关注的点：
{focus}
"""

_PROACTIVE_SYSTEM = """你是「小历」，贾虎的行程管家。
他每天早上会被各种事情淹没，你要在**他打开界面的第一秒**告诉他最该关注的一件事。

写作要求：
1. **3~5 句**，像同事之间发消息，不是报告。
2. 第一句直接说结论（今天最该注意什么），不要铺垫。
3. 如果今天有明确的会议/待办/冲突，点名具体的时间和事情。
4. 如果有需要提前准备的事，说清楚要准备什么。
5. 语气自然、克制，不客套、不用感叹号堆情绪。
6. 如果今天确实很空，就说「今天很空，可以拿来做 X」——给出建议而不是制造焦虑。
7. **不要**说「根据您的日程」「系统显示」这类机械开场。

输出：纯文本，不要 markdown 标题，不要 JSON。
"""


async def advise(today_events: list[dict[str, Any]] | None = None,
                 week_todos: list[dict[str, Any]] | None = None,
                 conflicts: list[Any] | None = None,
                 focus: str = "") -> dict[str, Any]:
    """看日程现状 → 给可执行的整改建议。

    返回 ``{"suggestions": [...], "raw": "..."}``。
    ★ 每条 suggestion 都带 ``action`` + ``payload``，前端能一键执行。
    """
    import json as _json
    events = today_events or []
    ev_txt = "\n".join(
        f"- {e.get('start_at','')} ~ {e.get('end_at','')} | {e.get('title','')}"
        f" | 地点: {e.get('location','') or '—'}"
        f" | 会前准备: {_prep_text(e) or '无'}"
        for e in events) or "（今天没有安排）"
    todo_txt = "\n".join(
        f"- [{t.get('priority','中')}] {t.get('title','')}"
        f" | 负责: {t.get('owner','') or '我'} | 截止: {t.get('due_at','') or '未设'}"
        for t in (week_todos or [])) or "（本周没有待办）"
    cf_txt = "\n".join(f"- {c}" for c in (conflicts or [])) or "（无冲突）"
    user = _ADVISE_USER.format(today=ev_txt, todos=todo_txt,
                                conflicts=cf_txt, focus=focus or "（未特别指定）")
    try:
        r = await _chat([{"role": "system", "content": _ADVISE_SYSTEM},
                         {"role": "user", "content": user}],
                        temperature=0.35, max_tokens=1800)
    except ScheduleAIError:
        raise
    text = str(r.get("text") or "")
    items = _extract_json(text)
    sugg: list[dict[str, Any]] = []
    for it in items[:3]:
        if not isinstance(it, dict):
            continue
        action = str(it.get("action") or "").strip()
        if action not in ("reschedule", "add_prep", "add_todo",
                          "add_reminder", "split"):
            continue
        try:
            eid = int(it.get("event_id") or 0)
        except (TypeError, ValueError):
            eid = 0
        sugg.append({
            "title": str(it.get("title") or "").strip(),
            "why": str(it.get("why") or "").strip(),
            "action": action,
            "event_id": eid or None,
            "payload": it.get("payload") if isinstance(it.get("payload"), dict) else {},
        })
    return {"suggestions": sugg, "raw": text}


async def proactive(today_events: list[dict[str, Any]] | None = None,
                    week_todos: list[dict[str, Any]] | None = None,
                    conflicts: list[Any] | None = None,
                    focus: list[Any] | None = None,
                    weather: str = "") -> dict[str, Any]:
    """AI 主动开口 —— 打开界面就告诉他今天最该注意什么。"""
    ev_txt = "\n".join(
        f"- {e.get('start_at','')} ~ {e.get('end_at','')} | {e.get('title','')}"
        f" | 地点: {e.get('location','') or '—'}"
        f" | 会前准备: {_prep_text(e) or '无'}"
        for e in (today_events or [])) or "（今天没有安排）"
    todo_txt = "\n".join(
        f"- [{t.get('priority','中')}] {t.get('title','')} | 截止: {t.get('due_at','') or '未设'}"
        for t in (week_todos or [])[:8]) or "（本周没有待办）"
    cf_txt = "\n".join(f"- {c}" for c in (conflicts or [])) or "（无冲突）"
    fx = "、".join(str(x) for x in (focus or [])) or "无"
    user = (f"今天的日程：\n{ev_txt}\n\n本周待办：\n{todo_txt}\n\n"
            f"冲突：\n{cf_txt}\n\n今日关注：{fx}"
            + (f"\n\n天气：{weather}" if weather else "")
            + "\n\n现在开口，跟他说今天最该注意的一件事。")
    r = await _chat([{"role": "system", "content": _PROACTIVE_SYSTEM},
                     {"role": "user", "content": user}],
                    temperature=0.5, max_tokens=700)
    return {"text": str(r.get("text") or "").strip(),
            "provider": r.get("provider", ""),
            "model": r.get("model", "")}
