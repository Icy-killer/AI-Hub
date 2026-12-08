"""植物看台 · AI 能力。

**铁律三：模型走工作台。** 本模块不读任何 ``*_API_KEY``，
统一从 ``hub.ai`` 拿引擎配置与对话能力。

三种用法：
    - 报告分析：``hub.ai.chat`` 生成整段养花报告
    - 养护咨询：``hub.ai.chat`` 回答单个养护问题
    - 智能识别：``hub.ai.vision`` 带图片识别植物 + 土壤

如果工作台的 AI 引擎都没起，``chat`` 会抛 ``AIError``，
调用方负责把错误转成用户能看懂的提示（而不是静默失败）。
"""
from __future__ import annotations

import json
import re
from typing import Any, AsyncIterator

from hub import ai as hub_ai
from hub import ai_service
from hub.modules.plant import care as care_mod
from hub.modules.plant import store, weather


class PlantAIError(Exception):
    """AI 调用失败，message 写给人看。"""


async def _chat(messages: list[dict[str, str]], *, temperature: float = 0.7,
                max_tokens: int | None = None) -> dict[str, Any]:
    try:
        d = await ai_service.chat(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )
    except ai_service.AIServiceError as e:
        raise PlantAIError(str(e)) from e
    return d


async def _vision(prompt: str, images: list[dict[str, Any]], *,
                  system: str = "", temperature: float = 0.3,
                  max_tokens: int | None = 1600) -> dict[str, Any]:
    """带图片的一次调用（走统一层，统一层会注入个人档案）。"""
    try:
        d = await ai_service.vision(
            prompt, images,
            system_prompt=system,
            temperature=temperature,
            max_tokens=max_tokens,
        )
    except ai_service.AIServiceError as e:
        raise PlantAIError(str(e)) from e
    return d



async def generate_report(period: str) -> dict[str, Any]:
    """生成一期养花报告：先算统计，再让 LLM 写分析。"""
    start_on, end_on = store.period_bounds(period)
    stats = store.build_report_stats(start_on, end_on)

    prompt = store.report_prompt(period, start_on, end_on, stats)
    result = await _chat(
        [
            {"role": "system",
             "content": "你是一位严谨的园艺师，说话具体、可执行，从不空谈。"},
            {"role": "user", "content": prompt},
        ],
        temperature=0.6,
        max_tokens=1600,
    )

    rid = store.create_report(
        period=period,
        start_on=start_on,
        end_on=end_on,
        stats=stats,
        analysis=result.get("text", ""),
        provider=result.get("provider", ""),
        model=result.get("model", ""),
    )
    report = store.get_report(rid)
    report["ai"] = {
        "provider": result.get("provider"),
        "model": result.get("model"),
        "degraded": result.get("degraded"),
        "latency_ms": result.get("latency_ms"),
    }
    return report


async def consult(question: str, specimen_id: int | None = None,
                   knowledge: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """养护咨询：可带上植物档案与知识卡做上下文。"""
    if not question.strip():
        raise PlantAIError("问题不能为空")

    ctx: list[str] = []
    if specimen_id:
        sp = store.get_specimen(specimen_id)
        if sp:
            ctx.append(
                f"当前咨询的植物档案：{sp['name']}（{sp['species'] or '品种未知'}），"
                f"类别{sp['category']}，状态{sp['status']}，位置{sp['location'] or '未填'}，"
                f"光照需求{sp['light'] or '未填'}，浇水周期{sp['water_freq']}天，"
                f"备注：{sp['note'] or '无'}"
            )
    if knowledge:
        ctx.append("知识库参考资料：")
        for k in knowledge[:4]:
            ctx.append(f"- 《{k['title']}》：{(k['body'] or '')[:300]}")

    sys_prompt = (
        "你是「植物看台」的养护顾问。基于给出的资料，用简体中文回答，"
        "给出具体可执行的步骤（浇多少、放哪、多久一次）。"
        "资料里没有的信息不要编造；不确定就说明不确定。"
    )
    if knowledge:
        sys_prompt += (
            "\n重要：优先依据下面的「知识库参考资料」回答，"
            "并把其中的要点融进你的建议里，不要只复述标题。"
        )
    user = "\n\n".join(ctx + [f"用户问题：{question}"]) if ctx else f"用户问题：{question}"

    result = await _chat(
        [{"role": "system", "content": sys_prompt},
         {"role": "user", "content": user}],
        temperature=0.6,
        max_tokens=1200,
    )
    return {
        "answer": result.get("text", ""),
        "provider": result.get("provider"),
        "model": result.get("model"),
        "degraded": result.get("degraded"),
        "latency_ms": result.get("latency_ms"),
    }


async def analyze_photo_advice(symptoms: str, level: str = "健康",
                               specimen_id: int | None = None) -> str:
    """给健康观察生成一段建议（照片识别接口预留）。"""
    sp = store.get_specimen(specimen_id) if specimen_id else None
    who = f"{sp['name']}（{sp['species']}）" if sp else "这株植物"
    prompt = (
        f"{who} 的健康等级被评为「{level}」，症状：{symptoms or '未描述'}。"
        "请给出 3 条以内的具体处理建议，每条一句话，按优先级排序。"
    )
    result = await _chat(
        [{"role": "system", "content": "你是植物医生，只给可执行的具体建议，不超过 3 条。"},
         {"role": "user", "content": prompt}],
        temperature=0.5,
        max_tokens=400,
    )
    return result.get("text", "")


async def health_snapshot() -> list[dict[str, Any]]:
    """AI 引擎健康状况（前端展示用）。"""
    try:
        return await hub_ai.ai.health()
    except Exception as e:      # noqa: BLE001
        return [{"id": "-", "label": "工作台 AI 层", "healthy": False, "message": str(e)}]


# ================================================================
# ★ 智能诊断（2026-11-30）：本地规则先筛，AI 再给方案
# ================================================================
# 用户反馈「对病虫害的治理缺失」「建议太机械化，引入 AI 引擎」。
#
# 设计：**本地知识库负责「确定的部分」，AI 负责「因地制宜的部分」**。
#   1. 先用本地病虫害库匹配症状 → 命中就给确定的处理步骤（这部分**不让模型编**）
#   2. 再把品种习性 + 栽培方式 + 生育期 + 天气 + 命中结果一起交给模型，
#      让它针对**这株植物、这个阶段、这个天气**给具体建议
#   3. 模型只允许在「补充说明」里自由发挥，具体步骤以本地库为准

def _pest_context(pest_keys: list[str]) -> str:
    """把本地病虫害库拼成给模型看的「确定性依据」。"""
    from . import knowledge_data as K
    blocks = []
    for k in pest_keys:
        p = K.pest_detail(k)
        if not p:
            continue
        blocks.append(
            f"【{p['name']}·{p['severity']}】\n"
            f"病因：{p['cause']}\n"
            f"处理：{'；'.join(p['steps'])}\n"
            f"预防：{'；'.join(p['prevent'])}\n"
            f"用药：{p['medicine']}"
        )
    return "\n\n".join(blocks)


async def smart_diagnose(
    symptoms: str,
    specimen_id: int | None = None,
    photo: dict[str, Any] | None = None,
    address: str = "",
) -> dict[str, Any]:
    """智能诊断：症状描述（可选照片）→ 病因判断 + 处理方案。

    返回：
        {"local_matches": [...],   本地库命中的病虫害（确定）
         "ai_text": "...",         AI 的针对性建议
         "confidence": "高/中/低",
         "tips": [...]}
    """
    from . import knowledge_data as K

    text = (symptoms or "").strip()
    sp = store.get_specimen(specimen_id) if specimen_id else None

    # ---- ① 本地规则先筛 ----
    local = []
    if text:
        for h in K.match_pests(text):
            detail = K.pest_detail(h["key"]) or {}
            local.append({
                "key": h["key"],
                "name": h["name"],
                "severity": h["severity"],
                "score": h["score"],
                "cause": detail.get("cause", ""),
                "steps": detail.get("steps", []),
                "prevent": detail.get("prevent", []),
                "medicine": detail.get("medicine", ""),
                "signs": detail.get("signs", []),
            })

    # ---- ② 收集上下文 ----
    ctx_parts: list[str] = []
    if sp:
        traits, _ = care_mod.find_traits(sp)
        ctx_parts.append(
            f"植物：{sp.get('name') or '这株植物'}"
            + (f"（{sp.get('species')}）" if sp.get("species") else "")
            + f"；品种库匹配「{traits.get('matched')}」"
        )
        cult = sp.get("cultivation") or traits.get("cultivation") or "土培"
        ctx_parts.append(f"栽培方式：{cult}")
        stages = traits.get("stages") or []
        if stages:
            ctx_parts.append(f"生育期：{stages[0]}")
        if traits.get("pollination"):
            ctx_parts.append(f"授粉要点：{traits['pollination']}")
        if traits.get("fruit_tip"):
            ctx_parts.append(f"结果/采收要点：{traits['fruit_tip']}")
    if address:
        ctx_parts.append(f"所在地：{address}")

    wtext = ""
    try:
        w = await _weather_async(address or (store.get_profile() or {}).get("address", ""))
        if w and w.get("ok"):
            wtext = w.get("text") or ""
            ctx_parts.append(f"当地天气：{wtext}")
    except Exception:       # noqa: BLE001
        pass

    pest_ctx = _pest_context([m["key"] for m in local])
    if pest_ctx:
        ctx_parts.append("已确认的病虫害（按标准方案处理，不要改）：\n" + pest_ctx)

    # ---- ③ 交给 AI ----
    system = (
        "你是一位有多年经验的植物医生 + 园艺师，给的是**阳台/室内盆栽**的建议。\n"
        "要求：\n"
        "1. 先给一句结论：这株植物现在最可能是什么问题、严重吗（严重/需处理/可观察）。\n"
        "2. 再给 3~5 条**可执行**的动作，按优先级排序，每条一句话说清「做什么 + 怎么做」。\n"
        "3. 特别结合给定的**生育期**（结果期/采收期/花期等）、**栽培方式**、**当地天气**给针对性提醒。\n"
        "4. 严禁编造药品；用药只能引用「已确认的病虫害」里列出的药名和剂量说明。\n"
        "5. 用中文，口语一点，不要客套话，直接说事。"
    )
    user = (
        (f"症状描述：{text}\n" if text else "用户没有写症状，只拍了照片。\n")
        + ("\n".join(ctx_parts) if ctx_parts else "")
        + "\n\n请给诊断结论和具体处理建议。"
    )

    if photo:
        images = [photo]
        ai_text = (await _vision(user, images, system=system,
                                  temperature=0.4, max_tokens=900)).get("text", "")
    else:
        ai_text = (await _chat([{"role": "system", "content": system},
                                {"role": "user", "content": user}],
                               temperature=0.5, max_tokens=900)).get("text", "")

    # ---- ④ 汇总 ----
    tips: list[str] = []
    for m in local:
        for s in (m.get("steps") or [])[:3]:
            tips.append(s)
    if not tips:
        tips = ["先补充更具体的症状描述（哪个部位、什么样子、最近有没有变化）"]

    confidence = "高" if local else ("中" if text else "低")
    return {
        "local_matches": local,
        "ai_text": ai_text,
        "confidence": confidence,
        "tips": tips,
        "weather_text": wtext,
        "specimen": ({"id": sp.get("id"), "name": sp.get("name")} if sp else None),
    }


# ================================================================
# ★ 智能录入：上传照片 → 识别植物 + 土壤 → 结合天气给养护建议
# ================================================================

# 识别结果的字段与默认值（前端表单自动填充用）
RECOGNIZE_FIELDS = (
    "plant_name", "scientific_name", "family", "confidence",
    "soil_status", "pot_type", "light_advice",
    "water_freq_days", "fert_freq_days", "humidity_need",
    "diseases", "location_advice", "recognize_note",
)

# 字段 → 数据库列
RECOGNIZE_TO_COLUMN = {
    "plant_name": "plant_name",
    "scientific_name": "scientific_name",
    "family": "family",
    "confidence": "confidence",
    "soil_status": "soil_status",
    "pot_type": "pot_type",
    "light_advice": "light_advice",
    "water_freq_days": "water_freq_days",
    "fert_freq_days": "fert_freq_days",
    "humidity_need": "humidity_need",
    "diseases": "diseases",
    "location_advice": "location_advice",
    "recognize_note": "recognize_note",
}

# 识别结果的分类建议（关键词 → 花园类别）
_CATEGORY_HINTS = (
    ("多肉", "芦荟", "仙人掌", "景天", "玉露", "桃蛋"),
    ("香草", "薄荷", "罗勒", "迷迭香", "百里香"),
    ("水生", "睡莲", "莲花", "水培"),
    ("开花", "月季", "茉莉", "杜鹃", "兰花", "茶花", "栀子"),
    ("蕨类", "肾蕨", "铁线蕨", "鹿角蕨", "波士顿蕨"),
)
_CATEGORY_OF = {
    "多肉": "多肉", "香草": "香草", "水生": "水生",
    "开花": "开花", "蕨类": "蕨类",
}


def _guess_category(text: str) -> str:
    """从识别到的文字里猜一个花园类别。"""
    for keys in _CATEGORY_HINTS:
        for key in keys:
            if key in text:
                return _CATEGORY_OF[key]
    return "观叶"


def _extract_json(text: str) -> dict[str, Any]:
    """从模型返回里抠出 JSON 对象。

    模型有时会包 ```json 代码块，有时会前后带说明文字，这里都兜住。
    """
    if not text:
        return {}
    t = text.strip()

    # 1) ```json ... ``` 代码块
    m = re.search(r"```(?:json)?\s*(.+?)\s*```", t, re.S)
    if m:
        t = m.group(1).strip()

    # 2) 第一个 { 到最后一个 }
    start = t.find("{")
    end = t.rfind("}")
    if start >= 0 and end > start:
        t = t[start:end + 1]

    try:
        obj = json.loads(t)
        return obj if isinstance(obj, dict) else {}
    except (json.JSONDecodeError, ValueError):
        pass

    # 3) 逐个字段抠（模型 JSON 有语法错时的兜底）
    out: dict[str, Any] = {}
    for k in RECOGNIZE_FIELDS:
        mm = re.search(rf'"{k}"\s*:\s*"([^"]*)"', t)
        if mm:
            out[k] = mm.group(1)
        else:
            mm = re.search(rf'"{k}"\s*:\s*(-?[\d.]+)', t)
            if mm:
                try:
                    out[k] = float(mm.group(1)) if "." in mm.group(1) else int(mm.group(1))
                except ValueError:
                    pass
    return out


def _coerce_int(v: Any, default: int = 0) -> int:
    try:
        n = int(float(v))
    except (TypeError, ValueError):
        return default
    return n if n > 0 else default


def _coerce_float(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _normalize_recognition(raw: dict[str, Any]) -> dict[str, Any]:
    """把模型返回的 JSON 规整成固定结构。"""
    out: dict[str, Any] = {
        "plant_name": str(raw.get("植物名") or raw.get("plant_name") or "").strip(),
        "scientific_name": str(raw.get("学名") or raw.get("scientific_name") or "").strip(),
        "family": str(raw.get("科属") or raw.get("family") or "").strip(),
        "confidence": 0.0,
        "soil_status": str(raw.get("土壤状态") or raw.get("soil_status") or "").strip(),
        "pot_type": str(raw.get("花盆类型") or raw.get("pot_type") or "").strip(),
        "light_advice": str(raw.get("光照建议") or raw.get("light_advice") or "").strip(),
        "water_freq_days": 0,
        "fert_freq_days": 0,
        "humidity_need": str(raw.get("湿度要求") or raw.get("humidity_need") or "").strip(),
        "diseases": str(raw.get("常见病害") or raw.get("diseases") or "").strip(),
        "location_advice": str(raw.get("位置建议") or raw.get("摆放位置建议")
                              or raw.get("location_advice") or "").strip(),
        "recognize_note": str(raw.get("识别说明") or raw.get("recognize_note") or "").strip(),
    }
    conf = raw.get("置信度", raw.get("confidence", 0))
    c = _coerce_float(conf, 0.0)
    if c > 1.0:                       # 模型给的是百分数
        c = c / 100.0
    out["confidence"] = round(max(0.0, min(1.0, c)), 2)
    out["water_freq_days"] = _coerce_int(
        raw.get("浇水频率_天", raw.get("water_freq_days", 0)), 0)
    out["fert_freq_days"] = _coerce_int(
        raw.get("施肥频率_天", raw.get("fert_freq_days", 0)), 0)
    return out


RECOGNIZE_PROMPT = """你是一位资深园艺师 + 植物分类学家。用户上传了一张植物照片，你要看图识别。

请**只输出一个 JSON 对象**，不要任何解释文字、不要 markdown 代码块。字段如下：

{
  "植物名": "中文常用名，如 龟背竹",
  "学名": "拉丁学名，如 Monstera deliciosa；不确定就留空字符串",
  "科属": "科 + 属，如 天南星科龟背竹属；不确定就留空字符串",
  "置信度": 0.0 到 1.0 之间的数字，表示你有多确定这个品种",
  "土壤状态": "从照片能看出的盆土状态：颜色深浅、干湿程度、有无霉斑/结块/白化盐析",
  "花盆类型": "从照片看出的容器：陶土盆/塑料盆/陶瓷盆/水泥盆/水培玻璃瓶等；看不出写 看不清",
  "光照建议": "这株植物适合的光照条件与摆放位置，如 明亮散射光，避开正午直晒",
  "浇水频率_天": 整数。建议浇水间隔天数（如 7）。拿不准就给该植物的通用值。
  "施肥频率_天": 整数。建议施肥间隔天数（如 30）。拿不准就给通用值。
  "湿度要求": "环境湿度要求，如 60%以上",
  "常见病害": "这株植物常见的病虫害，逗号分隔",
  "位置建议": "结合现有光照条件建议放在哪，如 客厅东窗边，离窗 1 米",
  "识别说明": "一两句话说明你怎么判断的、看不清的地方是什么"
}

要求：
- 照片看不清就诚实写「看不清」，不要瞎猜。
- 浇水/施肥频率给的是**普通家庭环境**下的参考值。
- 所有内容用简体中文。"""


async def recognize_plant(
    image_bytes: bytes,
    media_type: str = "image/png",
    address: str = "",
    latitude: float | None = None,
    longitude: float | None = None,
    photo_name: str = "",
) -> dict[str, Any]:
    """★ 智能录入的核心：一张照片 → 识别结果 + 针对性养护建议。

    返回：
        {
          "ok": True,
          "recognition": {...},          # 规整后的识别结果
          "weather": {...} | {},         # 天气快照
          "weather_text": "当前 6.8℃…",
          "suggestion": "整体建议文字",
          "provider": "...", "model": "...",
          "degraded": False,
          "recognition_id": 12,          # 已存进 plant_ai_recognitions
        }

    **降级**：LLM 挂了不会卡住录入 —— 返回 ok=False，
    调用方让用户手工填，给通用建议。
    """
    if not image_bytes:
        raise PlantAIError("没有图片")

    # ---- 1. 天气（先拿，识别提示词里要用） ----
    w: dict[str, Any] = {}
    if address.strip() or (latitude is not None and longitude is not None):
        w = await _weather_async(address, latitude, longitude)
    wtext = weather.weather_summary(w) if w.get("ok") else ""

    # ---- 2. 视觉识别 ----
    prompt = RECOGNIZE_PROMPT
    if wtext:
        prompt += (
            f"\n\n【用户所在地当前天气】{wtext}\n"
            "请在「位置建议」和「浇水频率_天」里体现当地气候："
            "潮湿多雨的地方浇水频率要放宽，干燥寒冷的地方要收紧。"
        )
    else:
        prompt += (
            "\n\n【注意】这次没拿到用户所在地天气，"
            "请按普通家庭环境的通用值给建议。"
        )

    try:
        result = await _vision(
            prompt,
            [{"data": image_bytes, "media_type": media_type}],
            system="你是资深园艺师与植物分类学家，判断准确，说话具体。",
            temperature=0.3,
            max_tokens=1600,
        )
    except PlantAIError as e:
        raise PlantAIError(f"AI 识别失败：{e}") from e

    raw_text = result.get("text", "")
    raw_obj = _extract_json(raw_text)
    rec = _normalize_recognition(raw_obj)

    if not rec["plant_name"] and not rec["scientific_name"]:
        raise PlantAIError("没能从图片里识别出植物，请换一张更清晰的照片")

    # ★ 模型经常用「看不清」这类话兜底 —— 那不叫识别成功，
    #   当成失败处理，前端会退到「手工选品种 + 照样算方案」。
    _BAD_NAMES = ("看不清", "无法判断", "无法识别", "未知", "不确定", "没有",
                  "无", "不明", "not sure", "unknown", "无法")
    nm = str(rec.get("plant_name") or "").strip().lower()
    if (not nm) or any(b in nm for b in _BAD_NAMES) or \
            float(rec.get("confidence") or 0) < 0.2:
        raise PlantAIError(
            "照片里没辨认出植物（可能是背景太杂或植物太远）—— "
            "换一张整株清晰的，或直接手工选品种，养护方案照样会算")

    # ---- 3. 补默认值 ----
    if not rec["water_freq_days"]:
        rec["water_freq_days"] = 7
    if not rec["fert_freq_days"]:
        rec["fert_freq_days"] = 30
    if not rec["light_advice"]:
        rec["light_advice"] = "明亮散射光"
    if not rec["humidity_need"]:
        rec["humidity_need"] = "50%以上"

    # 类别建议
    blob = f"{rec['plant_name']} {rec['scientific_name']} {rec['family']}"
    rec["category"] = _guess_category(blob)

    # ---- 4. 整体建议文字 ----
    suggestion = await _build_suggestion(rec, wtext)

    # ---- 5. 存识别记录 ----
    rid = store.create_recognition({
        "photo": photo_name,
        "plant_name": rec["plant_name"],
        "scientific_name": rec["scientific_name"],
        "family": rec["family"],
        "confidence": rec["confidence"],
        "soil_status": rec["soil_status"],
        "pot_type": rec["pot_type"],
        "light_advice": rec["light_advice"],
        "water_freq_days": rec["water_freq_days"],
        "fert_freq_days": rec["fert_freq_days"],
        "humidity_need": rec["humidity_need"],
        "diseases": rec["diseases"],
        "location_advice": rec["location_advice"],
        "recognize_note": rec["recognize_note"],
        "weather": weather.to_json_text(w),
        "address_used": address,
        "suggestion": suggestion,
        "raw": raw_text[:4000],
        "provider": result.get("provider", ""),
        "model": result.get("model", ""),
        "degraded": 1 if result.get("degraded") else 0,
    })

    return {
        "ok": True,
        "recognition_id": rid,
        "recognition": rec,
        "weather": w if w.get("ok") else {},
        "weather_text": wtext,
        "suggestion": suggestion,
        "provider": result.get("provider"),
        "model": result.get("model"),
        "degraded": bool(result.get("degraded")),
    }


async def _weather_async(address: str, latitude: float | None,
                         longitude: float | None) -> dict[str, Any]:
    """天气查询放到线程里跑，别阻塞事件循环。"""
    import anyio
    try:
        return await anyio.to_thread.run_sync(
            lambda: weather.fetch_weather(address, latitude, longitude))
    except Exception:      # noqa: BLE001
        return {"ok": False, "error": "天气查询失败"}


async def _build_suggestion(rec: dict[str, Any], wtext: str) -> str:
    """把识别结果 + 天气整合成一段针对性的养护建议。"""
    if not wtext:
        # 没天气：只讲植物本身
        prompt = (
            f"植物：{rec['plant_name']}"
            f"（学名 {rec['scientific_name'] or '未知'}，{rec['family'] or '科属未知'}）\n"
            f"土壤：{rec['soil_status'] or '未看出'}；花盆：{rec['pot_type'] or '未看出'}\n"
            f"建议光照：{rec['light_advice']}；建议浇水间隔：{rec['water_freq_days']} 天；"
            f"建议施肥间隔：{rec['fert_freq_days']} 天；湿度要求：{rec['humidity_need']}；"
            f"常见病害：{rec['diseases'] or '无'}\n\n"
            "请写 3-5 条**具体可执行**的中文养护要点（每条一行，"
            "用「- 」开头），覆盖：浇水怎么做、放在哪、什么时候施肥、"
            "现在要留意什么病害。"
        )
    else:
        prompt = (
            f"植物：{rec['plant_name']}"
            f"（学名 {rec['scientific_name'] or '未知'}，{rec['family'] or '科属未知'}）\n"
            f"土壤：{rec['soil_status'] or '未看出'}；花盆：{rec['pot_type'] or '未看出'}\n"
            f"【用户所在地天气】{wtext}\n"
            f"建议光照：{rec['light_advice']}；建议浇水间隔：{rec['water_freq_days']} 天；"
            f"建议施肥间隔：{rec['fert_freq_days']} 天；湿度要求：{rec['humidity_need']}；"
            f"常见病害：{rec['diseases'] or '无'}\n\n"
            "请写 4-6 条**针对当地天气**的中文养护要点（每条一行，"
            "用「- 」开头）。必须明确结合上面的温度、湿度、降水、"
            "日照来调整浇水和摆放（例如潮湿多雨要延后浇水、"
            "干燥寒冷要减少浇水并挪到避风处）。"
        )
    try:
        result = await _chat(
            [{"role": "system",
              "content": "你是资深园艺师，给的建议具体到天数、位置、动作，不要空话。"},
             {"role": "user", "content": prompt}],
            temperature=0.5,
            max_tokens=700,
        )
        return result.get("text", "")
    except PlantAIError:
        # 建议文字失败不影响识别结果
        return ""


# ================================================================
# 养护顾问（带植物上下文 + 天气）
# ================================================================

QUICK_QUESTIONS = (
    "这株多久浇一次水？",
    "叶子发黄怎么办？",
    "现在该放在什么位置？",
    "多久施一次肥？",
    "这个季节要注意什么？",
)


async def consult_with_context(question: str, specimen_id: int | None = None,
                                address: str = "") -> dict[str, Any]:
    """首页顾问：带上当前植物的档案 + 当地天气，回答更有针对性。"""
    base = await consult(question, specimen_id, None)

    # 天气单独注入
    if address.strip():
        w = await _weather_async(address, None, None)
        if w.get("ok"):
            wtext = weather.weather_summary(w)
            try:
                extra = await _chat(
                    [{"role": "system",
                      "content": "你是资深园艺师，结合当地天气补充一句具体提醒，不超过 3 句。"},
                     {"role": "user",
                      "content": f"用户问题：{question}\n当地天气：{wtext}\n\n"
                                 "请针对这个天气补充一句可执行的提醒"
                                 "（比如降温要搬离窗边、雨天别浇透水）。"}],
                    temperature=0.5, max_tokens=300)
                base["answer"] = (base.get("answer", "") + "\n\n"
                                  f"**结合当地天气**（{wtext}）：\n"
                                  + (extra.get("text", "") or ""))
            except PlantAIError:
                pass
            base["weather"] = w
            base["weather_text"] = wtext
    return base

async def consult_stream(question: str, specimen_id: int | None = None,
                         knowledge: list[dict[str, Any]] | None = None
                         ) -> AsyncIterator[str]:
    """★ 流式养护咨询（逐段文本）。签名与 ``consult`` 对齐。"""
    if not str(question or "").strip():
        raise PlantAIError("问题不能为空")
    ctx: list[str] = []
    if specimen_id:
        sp = store.get_specimen(specimen_id)
        if sp:
            ctx.append(
                f"当前咨询的植物档案：{sp['name']}（{sp['species'] or '品种未知'}），"
                f"类别{sp['category']}，状态{sp['status']}，位置{sp['location'] or '未填'}，"
                f"光照需求{sp['light'] or '未填'}，浇水周期{sp['water_freq']}天，"
                f"备注：{sp['note'] or '无'}")
    if knowledge:
        ctx.append("知识库参考资料：")
        for k in knowledge[:4]:
            ctx.append(f"- 《{k['title']}》：{(k['body'] or '')[:300]}")
    sys_prompt = (
        "你是「植物看台」的养护顾问。基于给出的资料，用简体中文回答，"
        "给出具体可执行的步骤（浇多少、放哪、多久一次）。"
        "资料里没有的信息不要编造；不确定就说明不确定。")
    user = "\n\n".join(ctx + [f"用户问题：{question}"]) if ctx else f"用户问题：{question}"
    try:
        it = ai_service.stream_with_profile(
            [{"role": "system", "content": sys_prompt},
             {"role": "user", "content": user}],
            temperature=0.5, max_tokens=3200)
        async for piece in it:
            yield piece
    except ai_service.AIServiceError as e:
        raise PlantAIError(str(e)) from e
