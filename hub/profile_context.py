"""贾虎 AI 工作台 · 档案 → prompt 上下文。

**这一层干什么**
----------------
把 ``hub.profile`` 里那份「我是谁」翻译成一段**注入 system prompt** 的文本。

为什么不直接把整个 dict 丢给模型？
  1. dict 的 JSON 形态对模型不友好（键名是英文、值可能是空串）
  2. 空字段会浪费 token，也会让模型以为「用户没填 = 没有」
  3. 模型需要**明确的指令**才会在建议里考虑这些约束
     （比如「对海鲜过敏」要变成「推荐时必须排除」）

所以这里做三件事：
  1. 只保留有值的字段（跳过空串/None/空 dict）
  2. 翻译成自然语言 + 结构化要点
  3. 结尾给模型一条**强约束**，让它必须考虑这些信息

**缓存**
--------
档案基本不变（用户只在设置页改），但每次对话都要读库 + 拼字符串。
这里做一层带 TTL 的进程内缓存 —— 单人使用，10 秒足够新鲜。
"""
from __future__ import annotations

import json
import time
from typing import Any

from . import profile as profile_mod

#: 缓存 TTL（秒）
_CACHE_TTL = 10.0

_cache: dict[str, Any] = {"key": None, "at": 0.0, "value": ""}


def _cache_key(profile_id: int) -> str:
    """缓存键：档案内容变了 key 就变。

    用「档案 + 记忆」的摘要当 key —— 记忆随时会增删，
    只按 id 缓存会导致改了记忆但上下文还是旧的。
    """
    p = profile_mod.get_profile(profile_id)
    mems = profile_mod.list_memories(profile_id=profile_id)
    payload = {
        "p": {k: p.get(k) for k in (
            "nickname", "gender", "birth_date", "height_cm", "weight_kg",
            "occupation", "city", "work_schedule",
            "preferences", "health_focus", "travel_style",
            "finance_profile", "memory_notes")},
        "m": [(m.get("id"), m.get("domain"), m.get("content"),
               m.get("confidence")) for m in mems],
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def build_profile_context(profile_id: int = profile_mod.DEFAULT_PROFILE_ID,
                          *, max_chars: int = 2400) -> str:
    """生成档案上下文文本（可注入 system prompt）。

    ★ 返回空字符串表示「还没填档案」—— 那就不注入，
      免得在 prompt 里塞一堆「用户没填身高体重」的噪音。
    """
    key = _cache_key(profile_id)
    now = time.time()
    if (_cache["key"] == key
            and now - float(_cache["at"]) < _CACHE_TTL):
        return str(_cache["value"])

    text = _render(profile_id, max_chars=max_chars)
    _cache["key"] = key
    _cache["at"] = now
    _cache["value"] = text
    return text


def invalidate_cache() -> None:
    """档案改了之后手动清缓存（保险起见）。"""
    _cache["key"] = None
    _cache["at"] = 0.0
    _cache["value"] = ""


# ---------------------------------------------------------------- 渲染

def _fmt_kv(label: str, value: Any) -> str | None:
    """一个「标签：值」行。空值返回 None。"""
    if value is None:
        return None
    if isinstance(value, str):
        v = value.strip()
        if not v:
            return None
        return f"- {label}：{v}"
    if isinstance(value, (int, float)):
        return f"- {label}：{value}"
    if isinstance(value, (list, tuple)):
        items = [str(x).strip() for x in value if str(x).strip()]
        if not items:
            return None
        return f"- {label}：{'、'.join(items)}"
    if isinstance(value, dict):
        items = [f"{k}={v}" for k, v in value.items()
                 if str(v).strip() not in ("", "None", "null")]
        if not items:
            return None
        return f"- {label}：{'；'.join(items)}"
    return None


def _render(profile_id: int, *, max_chars: int = 2400) -> str:
    p = profile_mod.get_profile(profile_id)
    mems = profile_mod.list_memories(profile_id=profile_id)

    lines: list[str] = []

    # ---- 基本信息 ----
    basic: list[str] = []
    if p.get("nickname"):
        basic.append(f"- 称呼：{p['nickname']}")
    if p.get("gender"):
        basic.append(f"- 性别：{p['gender']}")
    if p.get("birth_date"):
        age = _age(p["birth_date"])
        basic.append(f"- 出生日期：{p['birth_date']}"
                     + (f"（约 {age} 岁）" if age else ""))
    if p.get("height_cm"):
        basic.append(f"- 身高：{p['height_cm']} cm")
    if p.get("weight_kg"):
        basic.append(f"- 体重：{p['weight_kg']} kg")
    if p.get("occupation"):
        basic.append(f"- 职业：{p['occupation']}")
    if p.get("city"):
        basic.append(f"- 所在城市：{p['city']}")
    if p.get("work_schedule"):
        basic.append(f"- 工作时间：{p['work_schedule']}")
    if basic:
        lines.append("【基本信息】")
        lines.extend(basic)
        lines.append("")

    # ---- 偏好（结构化 + 自由补充）----
    for key, label in (("preferences", "日常偏好"),
                       ("health_focus", "健康关注"),
                       ("travel_style", "出行风格"),
                       ("finance_profile", "财务画像")):
        blob = p.get(key) or {}
        if not isinstance(blob, dict):
            blob = {"说明": blob}
        rows = []
        for k, v in blob.items():
            line = _fmt_kv(str(k), v)
            if line:
                rows.append(line)
        if rows:
            lines.append(f"【{label}】")
            lines.extend(rows)
            lines.append("")

    # ---- 长期记忆 ----
    mem_lines: list[str] = []
    for m in mems:
        dom = m.get("domain") or "general"
        content = str(m.get("content") or "").strip()
        if not content:
            continue
        mem_lines.append(f"- [{_DOM_LABEL.get(dom, dom)}] {content}")
    if mem_lines:
        lines.append("【长期记忆（跨模块累积，务必遵守）】")
        lines.extend(mem_lines)
        lines.append("")

    if not lines:
        return ""

    # ---- 强约束 ----
    lines.append(
        "【档案使用规则】以上是用户的真实档案。"
        "回答和建议必须结合这些信息："
        "① 涉及过敏/忌口/禁忌的，绝对不能建议违反的项；"
        "② 涉及时间安排的，考虑用户的工作时间和作息；"
        "③ 涉及金额/投入的，考虑用户的预算和风险偏好；"
        "④ 档案里没有的信息不要编造，需要时明确说明「档案里没有这一项」。"
    )
    text = "\n".join(lines).strip()
    if len(text) > max_chars:
        text = text[:max_chars] + "\n（档案较长，已截断）"
    return text


_DOM_LABEL = {
    "health": "健康",
    "travel": "出行",
    "finance": "财务",
    "schedule": "日程",
    "lottery": "彩票",
    "plant": "植物",
    "news": "资讯",
    "general": "通用",
}


def _age(birth_date: str) -> int | None:
    """从出生日期算周岁。算不出返回 None。"""
    import datetime as _dt
    try:
        bd = _dt.date.fromisoformat(str(birth_date)[:10])
    except (ValueError, TypeError):
        return None
    today = _dt.date.today()
    return today.year - bd.year - ((today.month, today.day) < (bd.month, bd.day))
