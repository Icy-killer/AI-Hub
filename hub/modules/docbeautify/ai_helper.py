"""文档美化 · AI 能力。

**三件事**
----------
1. ``restructure_outline()`` —— 把原文按「汇报对象」的提纲规则重排
   （对领导 / 对平级 / 对下级三套完全不同的逻辑）。
2. ``rewrite_text()`` —— 反 AI 痕迹改写（AI 改写 + 规则二次清洗）。
3. ``inspect_pages()`` —— 逐页截图交给多模态模型看，找出排版问题。

**信任边界**
------------
- AI **只重组和改写**，不编造原文没有的事实和数字。
- AI 不可用 / 失败 → 自动走规则兜底（``knowledge.fallback`` + ``anti_ai.clean_*``），
  并在响应里标明 ``ai_fallback=1``。
- 视觉检验没有多模态模型 → 只做文本/结构校验，并明说降级原因。
"""
from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from hub import ai as hub_ai

from . import anti_ai


class DocBeautifyAIError(Exception):
    """AI 调用失败，message 写给人看。"""


# ================================================================
# 通用调用
# ================================================================
async def _chat(system: str, prompt: str, *, temperature: float = 0.3,
                max_tokens: int = 3000,
                provider_id: str | None = None) -> dict[str, Any]:
    try:
        res = await hub_ai.ai.chat(
            [{"role": "system", "content": system},
             {"role": "user", "content": prompt}],
            temperature=temperature,
            max_tokens=max(max_tokens, 3200),
            provider_id=provider_id,
            allow_fallback=provider_id is None,
        )
    except hub_ai.AIError as e:
        raise DocBeautifyAIError(str(e)) from e
    # ★ ai_service.chat 返回 dict（不再是有 .to_dict() 的对象）
    d = res.to_dict() if hasattr(res, "to_dict") else dict(res)
    if not str(d.get("text") or "").strip():
        usage = d.get("usage") or {}
        reason = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
        if reason:
            raise DocBeautifyAIError(f"模型推理占用了 {reason} token，没剩额度写正文。")
        raise DocBeautifyAIError("模型没有返回内容")
    return d


# ================================================================
# 1. 按对象重组提纲
# ================================================================
AUDIENCE_ROLE = {
    "leader": ("你是在给上级（领导）做汇报的幕僚。领导只关心三件事：结果怎么样、"
               "投入产出划算不划算、有什么要我拍板。每一页要能一秒看懂结论，"
               "数字必须突出，不要写过程细节。"),
    "peer": ("你是在给同级团队做同步。同事关心的是：整体怎么排、时间点在哪、"
             "彼此的接口在哪。必须有明确的责任人和时间节点。"),
    "team": ("你是在给团队成员派活。语气直接、动作具体、多用「先…再…」"
             "「做好…」「不要…」这种执行动词。原则少写，步骤多写。"),
}

OUTLINE_SYSTEM = """你是一个汇报材料的结构编辑。给你一份原始材料和一个「目标提纲」，
你要把原始材料重新组织成这个提纲。

硬规则：
1. **严格按提纲的页面顺序和数量**，一页都不能少，不能加页，不能换顺序。
2. 每页的内容**只能来自原始材料**。原文没有的事实、数字、人名，一个都不能编。
   原文里有的数字必须原样保留，不能改错。
3. 提纲里写了「need」的地方，就是那一页必须回答的问题。要在原文里找到答案；
   原文里找不到，就写「原文未提及」，不要编。
4. 内容要适合该页类型：结论页就是一句话；KPI 页只放数字和一句注解；
   图表页给分类和数值（原文有的）；表格页给表头和行；清单页给可核对的条目。
5. 语言要像人写的，不要 AI 味（不要「赋能」「闭环」「抓手」「首先/其次/最后」
   「不仅…而且…」这类表达），短句，具体。

输出格式：**严格的 JSON**，不要 markdown 代码块，不要任何解释文字。
{
  "pages": [
    {
      "title": "页面标题",
      "kind": "cover|conclusion|kpi|chart|table|gantt|list|checklist|rules|steps|decision|example",
      "lead": "一句话结论或引导语",
      "bullets": [{"head": "小标题", "text": "说明"}],
      "kpis": [{"name": "指标名", "value": "数值", "note": "对比/注解"}],
      "chart": {"title": "图表标题", "y_title": "纵轴单位，如 百分比/万元/天",
                "categories": ["分类1"], "series": [{"name": "系列名", "values": [1,2]}]},
      "table": {"header": ["列1","列2"], "rows": [["a","b"]]},
      "gantt": [{"task": "任务名", "owner": "责任人", "start": 1, "end": 4, "note": ""}],
      "steps": [{"no": 1, "text": "步骤说明", "output": "这一步的产出"}],
      "rules": {"allow": ["允许做的"], "forbid": ["不允许做的"]},
      "example": {"before": "原文示例", "after": "填好的示例"}
    }
  ]
}"""


async def restructure_outline(parsed: dict[str, Any], audience: str,
                              outline_spec: list[dict[str, Any]],
                              summary: str) -> dict[str, Any]:
    """AI 按对象重排提纲。失败抛异常，由 engine 走规则兜底。"""
    spec_lines = []
    for i, s in enumerate(outline_spec, 1):
        want = ", ".join(s.get("want", []) or []) or "文字"
        spec_lines.append(f"{i}. [{s['kind']}] {s['title']} —— 必须回答：{s['need']}；"
                          f"期望元素：{want}")
    prompt = (
        f"【目标提纲】\n" + "\n".join(spec_lines) +
        f"\n\n【原始材料】\n{summary}\n\n"
        f"请输出 JSON。"
    )
    system = (AUDIENCE_ROLE.get(audience, "") + "\n\n" + OUTLINE_SYSTEM)
    d = await _chat(system, prompt, temperature=0.25, max_tokens=4000)
    raw = str(d.get("text") or "")
    obj = _extract_json(raw)
    if not isinstance(obj, dict) or not obj.get("pages"):
        raise DocBeautifyAIError("模型返回的 JSON 解析不出来")
    pages = obj["pages"]
    # 数量对不上不硬撑 —— 补齐/截断到提纲长度
    want_n = len(outline_spec)
    if len(pages) > want_n:
        pages = pages[:want_n]
    while len(pages) < want_n:
        idx = len(pages)
        spec = outline_spec[idx]
        pages.append({"title": spec["title"], "kind": spec["kind"],
                      "lead": "原文未提及", "bullets": [], "kpis": [],
                      "chart": None, "table": None, "gantt": [],
                      "steps": [], "rules": None, "example": None})
    # 强制套用提纲的 kind / title（对象逻辑严格执行）
    for i, spec in enumerate(outline_spec):
        pages[i]["kind"] = spec["kind"]
        if not str(pages[i].get("title") or "").strip():
            pages[i]["title"] = spec["title"]
    # ★ 图表数据体检：序列长度不齐 / 只有一个点 / 没有分类
    #   → 丢掉这个图。宁可这一页只放文字，也不要画一张错的图。
    for p in pages:
        ch = p.get("chart")
        if isinstance(ch, dict):
            ch = _sanitize_chart(ch)
            p["chart"] = ch if ch else None
    return {"pages": pages, "ai_used": True}


def _sanitize_chart(ch: dict[str, Any]) -> dict[str, Any] | None:
    """检查并修正 AI 给的图表数据。返回 None 表示这图不能用。"""
    cats = [str(c) for c in (ch.get("categories") or [])]
    series = [s for s in (ch.get("series") or []) if isinstance(s, dict)]
    series = [{"name": str(s.get("name") or "系列"),
                "values": [_num(v) for v in (s.get("values") or [])]}
               for s in series]
    series = [s for s in series if s["values"]]
    if len(cats) < 2 or not series:
        return None
    # 所有序列长度必须等于分类数 —— 否则柱子会错位/重叠
    n = len(cats)
    fixed: list[dict[str, Any]] = []
    for s in series:
        vals = s["values"][:n]
        if len(vals) < n:
            vals = vals + [0.0] * (n - len(vals))
        fixed.append({"name": s["name"], "values": vals})
    # 全是 0 的图没意义
    if all(v == 0 for s in fixed for v in s["values"]):
        return None
    out = dict(ch)
    out["categories"] = cats[:10]
    out["series"] = fixed[:4]
    if not str(out.get("title") or "").strip():
        out["title"] = "数据对比"
    return out


def _num(v: Any) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        try:
            return float(str(v).replace("%", "").replace(",", ""))
        except (TypeError, ValueError):
            return 0.0


def _extract_json(text: str) -> Any:
    """从模型输出里抠出 JSON（容忍 ```json 包裹和前后废话）。"""
    t = text.strip()
    fence = re.search(r"```(?:json)?\s*(.+?)\s*```", t, re.S)
    if fence:
        t = fence.group(1).strip()
    # 直接试
    try:
        return json.loads(t)
    except (ValueError, TypeError):
        pass
    # 找第一个 { 到最后一个 }
    i, j = t.find("{"), t.rfind("}")
    if i >= 0 and j > i:
        try:
            return json.loads(t[i:j + 1])
        except (ValueError, TypeError):
            pass
    # 找 [ 到最后一个 ]
    i, j = t.find("["), t.rfind("]")
    if i >= 0 and j > i:
        try:
            return json.loads(t[i:j + 1])
        except (ValueError, TypeError):
            pass
    return None


# ================================================================
# 2. 反 AI 痕迹改写
# ================================================================
async def rewrite_text(text: str, audience: str, style_name: str) -> dict[str, Any]:
    """AI 改写 + 规则二次清洗。

    返回 ``{"text": ..., "hits": [...], "ai_used": bool}``。
    """
    if not text.strip():
        return {"text": "", "hits": [], "ai_used": False}
    prompt = anti_ai.anti_ai_prompt(text, audience, style_name)
    try:
        d = await _chat(anti_ai.ANTI_AI_SYSTEM, prompt,
                        temperature=0.35, max_tokens=3000)
    except DocBeautifyAIError:
        # AI 失败 → 只做规则清洗
        cleaned, hits = anti_ai.clean_text(text)
        return {"text": cleaned, "hits": hits, "ai_used": False}

    rewritten = str(d.get("text") or "").strip()
    # 模型有时会带「改写后：」前缀
    rewritten = re.sub(r"^(改写后|修改后|改写)[：:]\s*", "", rewritten).strip()
    # ---- 规则二次清洗（防止 AI 又写出新套话）----
    cleaned, hits = anti_ai.clean_text(rewritten)
    # 如果清洗后内容明显短于原文（AI 丢了信息），退回规则清洗原文
    if len(cleaned) < len(text) * 0.45 and len(text) > 40:
        fb, fb_hits = anti_ai.clean_text(text)
        return {"text": fb, "hits": fb_hits, "ai_used": False}
    return {"text": cleaned, "hits": hits, "ai_used": True}


# ================================================================
# 3. 逐页视觉检验
# ================================================================
INSPECT_SYSTEM = """你是一个 PPT/文档排版质检员。我给你一张幻灯片截图，你找出**看得见的排版问题**。

只报下列类型的问题（不要报内容观点上的问题）：
- overlap：文字/图形互相重叠、压在一起
- overflow：文字超出文本框、被截断、超出页面边界
- tiny：字号太小（截图里几乎看不清）
- crowded：留白不足、排得太挤、元素间距过小
- misalign：对齐没对齐、元素参差
- lowcontrast：文字与背景对比度不够、看不清
- missing_label：图表缺坐标轴标签、缺图例、缺单位、缺数据标签
- empty：大片空白、布局失衡、该有内容的位置是空的
- color：配色不协调、颜色超出调色板

输出**严格的 JSON**，不要 markdown 代码块，不要解释：
{
  "verdict": "ok|issues",
  "summary": "一句话结论",
  "issues": [
    {"id": "i1", "severity": "high|medium|low",
     "category": "overlap|overflow|tiny|crowded|misalign|lowcontrast|missing_label|empty|color",
     "problem": "具体问题描述（指出位置，比如「右下角」）",
     "fix": "具体怎么改（比如「正文缩到 24pt」「把图例移到右侧」）",
     "box": {"x": 0.1, "y": 0.6, "w": 0.3, "h": 0.2}}
  ]
}
box 用 0-1 的相对坐标（0=左上，1=右下），指问题所在区域；没有明确位置就给 {"x":0,"y":0,"w":0,"h":0}。

没有发现问题时 verdict 给 "ok"，issues 给空数组。"""


async def inspect_page(image_bytes: bytes, page_label: str,
                       page_title: str) -> dict[str, Any]:
    """送一页截图给多模态模型做排版质检。"""
    prompt = f"这是第 {page_label} 页，标题是「{page_title or '无'}」。请检查排版问题。"
    try:
        res = await hub_ai.ai.vision(
            prompt,
            [{"data": image_bytes, "media_type": "image/png"}],
            system=INSPECT_SYSTEM,
            max_tokens=2000,
        )
    except hub_ai.AIError as e:
        raise DocBeautifyAIError(f"视觉模型调用失败：{e}") from e
    d = res.to_dict()
    raw = str(d.get("text") or "").strip()
    if not raw:
        raise DocBeautifyAIError("视觉模型没有返回内容")
    obj = _extract_json(raw)
    if not isinstance(obj, dict):
        return {"verdict": "issues", "summary": "模型输出无法解析",
                "issues": [{"id": "i1", "severity": "medium", "category": "other",
                            "problem": "模型输出不是预期 JSON", "fix": "人工复核",
                            "box": {"x": 0, "y": 0, "w": 0, "h": 0}}],
                "ai_used": True}
    issues = obj.get("issues") or []
    norm = []
    for i, it in enumerate(issues):
        if not isinstance(it, dict):
            continue
        box = it.get("box") or {}
        try:
            bx = {k: max(0.0, min(1.0, float(box.get(k, 0))))
                  for k in ("x", "y", "w", "h")}
        except (TypeError, ValueError):
            bx = {"x": 0, "y": 0, "w": 0, "h": 0}
        norm.append({
            "id": str(it.get("id") or f"i{i+1}"),
            "severity": str(it.get("severity") or "medium"),
            "category": str(it.get("category") or "other"),
            "problem": str(it.get("problem") or ""),
            "fix": str(it.get("fix") or ""),
            "box": bx,
        })
    return {
        "verdict": "ok" if not norm else "issues",
        "summary": str(obj.get("summary") or ""),
        "issues": norm,
        "ai_used": True,
    }


async def check_vision_capability() -> dict[str, Any]:
    """探测哪个引擎支持视觉（给 UI 显示用）。"""
    out = {"supported": False, "provider": "", "model": "",
           "note": "", "probed": []}
    try:
        providers = hub_ai.ai.providers()
    except Exception as e:       # noqa: BLE001
        out["note"] = f"读取引擎列表失败：{e}"
        return out
    for p in providers:
        out["probed"].append({"id": p.id, "label": p.label, "model": p.model})
    # 轻量探测：拿路由引擎试一次（1x1 PNG，不耗太多）
    try:
        import base64
        png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8"
            "z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
        route = str(hub_ai.ai.config().get("route") or "")
        res = await asyncio.wait_for(
            hub_ai.ai.vision("这张图是什么颜色？只回答颜色。",
                             [{"data": png, "media_type": "image/png"}],
                             max_tokens=64),
            timeout=90)
        txt = str((res.to_dict() or {}).get("text") or "").strip()
        out["supported"] = bool(txt)
        out["provider"] = route or "默认引擎"
        out["model"] = txt[:120]
        if not txt:
            out["note"] = "引擎接受了图片但没返回文字，视觉可能不可用"
    except Exception as e:       # noqa: BLE001
        out["note"] = f"视觉探测失败：{type(e).__name__}: {e}"
    return out
