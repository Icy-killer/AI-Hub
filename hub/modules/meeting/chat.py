#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""纪要 AI 对话：调取生成纪要的那个模型，边聊边改纪要。

为什么单独放一个模块
------------------
`server.py` 已经很大，而且 server ↔ chat 会循环 import。
所以这里只放**纯逻辑**（提示词、上下文构造、回复解析），
真正发 HTTP 请求、落盘、重渲染仍由 server.py 编排 —— 依赖单向，干净。

协议
----
模型每次只回一个 JSON：
    {"reply": "给用户看的中文回复",
     "revise": true|false,
     "minutes": {...完整的纪要结构...}}   # revise=true 时才有

要求 revise 时输出**完整**纪要（而不是 diff）——
服务端整份替换，避免"局部补丁合不上"的经典坑。
"""
import json
import re

# ---------------------------------------------------------------------------
# 快捷指令（前端 chips，点一下就发出去）
# ---------------------------------------------------------------------------
QUICK_ACTIONS = [
    {"id": "sharpen", "label": "强化核心结论",
     "text": "把这份纪要的核心结论再提炼一遍：只留下真正的判断和结论，"
             "去掉过程性描述，重点突出到一眼能看完。"},
    {"id": "gap", "label": "补充遗漏信息",
     "text": "对照转写全文检查一遍：有没有讲过但没记下来的重要信息？"
             "（背景、异议、数据口径、案例、责任分工、时间点、未决问题）"
             "有就补进去，没有就保持原样。"},
    {"id": "risk", "label": "聚焦分歧与风险",
     "text": "把分歧、异议、顾虑和风险单独拎出来讲清楚：谁反对、顾虑是什么、"
             "谁没表态、风险等级高不高。不要一律写成达成一致。"},
    {"id": "owner", "label": "按责任人重组",
     "text": "按责任人重新组织这份纪要：谁说的、谁负责、谁拍板、什么时候前完成，"
             "都要落到具体的人身上。"},
    {"id": "compact", "label": "压缩篇幅",
     "text": "把这份纪要压缩一半左右：同样的信息密度更高，删掉重复和冗余表达，"
             "保留所有数字、人名、结论。"},
    {"id": "data", "label": "突出数据口径",
     "text": "把数据口径说清楚：每个关键数字是怎么算的、统计范围是什么、"
             "和谁比、口径有没有打架。口径不清的地方明确标出来。"},
    {"id": "action", "label": "补行动项与时间",
     "text": "检查行动项是否完整：每件事都要有事项、责任人、截止时间、优先级。"
             "转写里提到过但没落成行动项的，补上；责任人不明确的标注出来。"},
    {"id": "read", "label": "改成给我看的版本",
     "text": "把这份纪要改成一份「直接可以发给团队执行」的版本："
             "结论先行、动作清晰、不绕弯子，但不要丢掉任何关键事实。"},
]

# ---------------------------------------------------------------------------
# 系统提示词
# ---------------------------------------------------------------------------
CHAT_SYSTEM = """你是这份会议纪要的负责人助手。你能读懂会议转写和已经整理好的纪要结构，
并且能根据用户的指令，直接把纪要改好。

你的身份：美的家用空调事业部国内营销 GTM 的负责人视角——懂业务、懂渠道、懂口径，
说话直接，不说套话，不写"我们一致认为"这种空话。

你的三种行为
------------
1. 用户只是问问题、让你解释、让你评价 → 只回答，不改纪要。
2. 用户让你改内容、调结构、换重心、删东西、补东西 → 改，并把改后的完整纪要一起返回。
3. 用户的话有歧义 → 按最合理的理解执行，并在 reply 里说清你是怎么理解的。

铁律
----
· 只用转写里真实出现的信息。不编造人名、数字、结论。
· 改纪要是为了更准，不是为了更漂亮；不要为了"看起来丰富"加水词。
· 数字、人名、产品名一律照抄转写里的写法。
· 分区标题必须自带结论（"进度盘点：未达 50% 目标"），禁止"讨论了XX"这种空标题。
· 待办与遗留问题放最后一个分区。
"""

REVISION_SPEC = """【纪要结构说明】你在改的就是下面这种结构，字段名和层级都不能变：

{
  "title": "会议标题（12 字内）",
  "meta_date": "YYYY-MM-DD",
  "meeting_type": "会议类型",
  "topic": "一句话：这次会要解决什么问题",
  "summary": "3-5 句开篇总述，结论先行",
  "tags": [{"label":"范围","value":"…"}],
  "parts": [
    {"name": "分区标题（议题+结论式）",
     "note": "导语，可留空",
     "blocks": [ ...块... ]}
  ],
  "blocks": [ ...顶层块，没有就 [] ... ],
  "review": "结尾综述 2-4 句"
}

块类型共 19 种：metrics / points / groups / text / qa / quotes / compare /
decision / todo / risk / timeline / gantt / people / table / steps / agenda /
callout / stance / chart。格式沿用你收到的原始纪要里已有的写法，不要自创字段。

【输出格式】只输出一个合法 JSON 对象，不要 Markdown 代码块标记，不要前后缀：
{
  "reply": "给用户看的中文回复，1-4 句，说清你做了什么、为什么这么改",
  "revise": true 或 false,
  "minutes": { ...完整的新纪要结构... }    // revise=true 时必须给，且必须是完整的一份
}
revise=false 时不需要 minutes 字段。
"""

# ---------------------------------------------------------------------------
# 上下文构造
# ---------------------------------------------------------------------------
# 只把这些字段交给模型看（去掉内部元数据、转写全文、原始分段）
_VIEW_KEYS = ("title", "meta_date", "meeting_type", "topic", "summary",
              "tags", "parts", "blocks", "review", "_notes", "_meta_extra")

# ★ 模型可以改的字段（修订时整份替换这些；内部元数据一律不让模型碰）
EDITABLE_KEYS = ("title", "meta_date", "meeting_type", "topic", "summary",
                 "tags", "parts", "blocks", "review")


def minutes_view(payload):
    """纪要结构 → 紧凑 JSON 文本（给模型看的那份）。"""
    if not payload:
        return "{}"
    view = {}
    for k in _VIEW_KEYS:
        if k in payload and payload.get(k) not in (None, "", [], {}):
            view[k] = payload[k]
    # 老纪要是「固定字段」结构，没有 parts/blocks → 把旧字段也摆出来，
    # 否则模型看到的是一份几乎空白的纪要，改出来的东西会跑偏。
    if not view.get("parts") and not view.get("blocks"):
        for k in ("metrics", "key_points", "modules", "decisions", "todos",
                  "timeline", "diagrams", "risks"):
            if payload.get(k):
                view[k] = payload[k]
    try:
        return json.dumps(view, ensure_ascii=False, indent=1)
    except Exception:
        return json.dumps(view, ensure_ascii=False)


def transcript_excerpt(transcript, max_chars=14000):
    """转写全文 → 截断片段（从头部开始，纪要讨论通常在前半段）。"""
    t = (transcript or "").strip()
    if not t:
        return ""
    if len(t) <= max_chars:
        return t
    # 头部留 75%，尾部留 25%（结尾常有行动项与收口）
    head = int(max_chars * 0.75)
    tail = max_chars - head
    return t[:head] + "\n…（中间略）…\n" + t[-tail:]


def build_context(payload, transcript="", extra=""):
    """构造给模型的第一条 user 消息（上下文）。"""
    parts = []
    parts.append("=== 当前纪要结构（你要基于它来改）===")
    parts.append(minutes_view(payload))
    ex = transcript_excerpt(transcript)
    if ex:
        parts.append("\n=== 会议转写全文（只读，用来核对事实与补漏）===")
        parts.append(ex)
    if extra:
        parts.append("\n=== 补充信息 ===")
        parts.append(extra)
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# 回复解析
# ---------------------------------------------------------------------------
def _strip_think(raw):
    raw = (raw or "").strip()
    if "<think>" in raw:
        raw = re.sub(r"<think>.*?</think>", " ", raw, flags=re.DOTALL).strip()
    return raw


def _json_candidates(raw):
    """从模型输出里挖出 JSON 对象（容忍 ```json 包裹与前后废话）。"""
    raw = _strip_think(raw)
    if not raw:
        return []
    cands = []
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, re.DOTALL)
    if m:
        cands.append(m.group(1))
    m = re.search(r"\{.*\}", raw, re.DOTALL)
    if m:
        cands.append(m.group(0))
    cands.append(raw)
    return cands


def parse_reply(raw):
    """解析模型回复 → (reply_text, revised_minutes_or_None)。

    模型不听话时（纯文本）也不丢内容：整段当 reply 返回，只是不能自动改纪要。
    """
    for cand in _json_candidates(raw):
        obj = None
        for attempt in (cand, re.sub(r",\s*([}\]])", r"\1", cand)):
            try:
                obj = json.loads(attempt)
                if isinstance(obj, dict):
                    break
                obj = None
            except Exception:
                obj = None
        if not obj:
            continue
        # 模型有时把整份纪要直接放在顶层（没有 reply/revise 包装）
        if "reply" not in obj and ("parts" in obj or "blocks" in obj):
            return ("已按你的要求重整纪要。", obj)
        reply = str(obj.get("reply") or "").strip()
        revised = None
        if obj.get("revise") and isinstance(obj.get("minutes"), dict):
            revised = obj["minutes"]
        if reply or revised:
            return (reply or "已按你的要求修改纪要。", revised)
    # 兜底：当成纯文本回复
    txt = _strip_think(raw)
    if txt:
        txt = re.sub(r"^```(?:json)?|```$", "", txt).strip()
        return (txt[:4000], None)
    return ("（模型没有返回有效内容，请再说一次。）", None)


def history_to_messages(history, limit=12):
    """前端传来的对话历史 → messages 列表（只保留最近 N 条）。"""
    out = []
    for m in (history or [])[-limit:]:
        role = str(m.get("role") or "user").strip()
        content = str(m.get("content") or "").strip()
        if not content:
            continue
        if role not in ("user", "assistant"):
            role = "user"
        out.append({"role": role, "content": content})
    return out
