"""出行游玩 · AI 能力。

**分工**
------
时间窗匹配、车辆选择、地点排序 → ``engine.py`` 的规则（确定、可复算）
方案点评、换一批备选、行程贴士 → 这里

**信任边界**：AI 只给建议，不直接改地点库和方案。
"""
from __future__ import annotations

import json
import json as _json
from typing import Any, AsyncIterator

from hub import ai_service

from hub.modules.travel import knowledge as K


class TravelAIError(Exception):
    """AI 调用失败，message 写给人看。"""


# ================================================================
# ★ 2026-12-02：从数据库读回来的 plan 的字段形态适配
# ------------------------------------------------------------
#   engine.create_plan 存进 travel_plans 时：
#     · companions → "贾虎、王如雪"（逗号连起来的**字符串**）
#     · timeline  → JSON 字符串（store._row 会解析成 list）
#   而 analyze_plan / comment_plan 原以为 companions 一直是 list[dict]
#   → AttributeError: 'str' object has no attribute 'get' → 端点 500。
#
#   这里统一成「两种形态都能吃」。
# ================================================================
def _plan_companions(raw: Any) -> list[dict[str, Any]]:
    """同行人：兼容 list[dict] / "甲、乙" 字符串。"""
    import re as _re
    if isinstance(raw, list):
        return [c for c in raw if isinstance(c, dict)]
    if isinstance(raw, str) and raw.strip():
        return [{"name": n.strip()}
                for n in _re.split(r"[、,，;；]", raw) if n.strip()]
    return []


def _plan_timeline(raw: Any) -> list[dict[str, Any]]:
    """时间线：兼容 list[dict] / JSON 字符串。"""
    import json as _json
    if isinstance(raw, list):
        return [it for it in raw if isinstance(it, dict)]
    if isinstance(raw, str) and raw.strip():
        try:
            v = _json.loads(raw)
            return [it for it in v if isinstance(it, dict)] if isinstance(v, list) else []
        except (ValueError, TypeError):
            return []
    return []


def _mark_ai_used(d: dict[str, Any]) -> dict[str, Any]:
    """★ 2026-12-02 修：``ai_used`` 永远是 False 的假报。

    实测（8921 端口实测）：``hub.ai_service.chat`` 成功时返回的 dict 里
    **没有** ``ai_used`` 这个键（只有 text/provider/model/degraded/error），
    而出行模块各处写的是 ``bool(r.get("ai_used"))`` → 恒为 False。

    后果：报告明明是模型写的，却带着 ``ai_used: False`` +
    ``fallback_reason: "模型不可用"`` 返回 —— **用户被告知 AI 没工作，
    这是诚实性红线级别的假信息**。

    正确的判据：``ai_service.chat`` 失败会抛异常，失败不会走到这里；
    所以「拿到了非空文本」就等于「模型确实产出了内容」。
    ``degraded=True`` 表示降级到了备用引擎 —— 那也算模型产出，
    但要单独标出来给用户看（不装作首选引擎出的）。
    """
    if "ai_used" not in d:
        d["ai_used"] = bool(str(d.get("text") or "").strip())
    if d.get("ai_used") and d.get("degraded"):
        d["fallback_reason"] = (
            f"已降级到备用引擎 {d.get('provider') or ''} "
            f"{d.get('model') or ''}".strip())
    return d


async def _chat(messages: list[dict[str, str]], *, temperature: float = 0.6,
                max_tokens: int = 1400) -> dict[str, Any]:
    """走统一层（``hub.ai_service``）：统一 provider 路由 / 重试 / 超时。

    ★ 外部函数签名一律不变 —— 这里只是把底层换掉。
      档案上下文由统一层按需注入（各模块的 ``ask`` 走 ``chat_with_profile``）。
    """
    try:
        d = await ai_service.chat(
            messages,
            temperature=temperature,
            max_tokens=max(max_tokens, 3200),
        )
    except ai_service.AIServiceError as e:
        raise TravelAIError(str(e)) from e
    reason = ai_service.empty_text_error(d)
    if reason:
        raise TravelAIError(reason)
    return _mark_ai_used(d)


async def _chat_profile(messages: list[dict[str, str]], *, temperature: float = 0.6,
                        max_tokens: int = 1400) -> dict[str, Any]:
    """带个人档案的对话。

    ★ 「问答」这类开放式对话最适合注入档案 —— 模型才知道用户的
      出行偏好、忌口、预算、忌讳的早场。分析类（点评/推荐）用 ``_chat``
      就好，免得档案干扰规则性输出。
    """
    try:
        d = await ai_service.chat_with_profile(
            messages,
            temperature=temperature,
            max_tokens=max(max_tokens, 3200),
        )
    except ai_service.AIServiceError as e:
        raise TravelAIError(str(e)) from e
    reason = ai_service.empty_text_error(d)
    if reason:
        raise TravelAIError(reason)
    return _mark_ai_used(d)


# ================================================================
# 1. 方案点评
# ================================================================
_COMMENT_SYSTEM = """你是一位懂生活质量的行程策划师，服务对象是一位 34 岁的制造业管理者，
他喜欢「数据 > 感性」、简洁直接、结果导向，讨厌浮夸说教。

给定一套已经排好的出行方案（同行人 + 时间线 + 地点），请点评：
1. **一句话结论**：这套方案行不行，好在哪、差在哪
2. **行程节奏**：时间安排合不合理，有没有太赶或太闲的地方
3. **针对每个人**：分别说这句安排对他/她合不合适（结合关系和偏好）
4. **两个改进建议**：具体、可执行（改时间 / 换地方 / 加一项 / 减一项）
5. **一个贴心提醒**：容易被忽略的细节（停车、预约、天气、穿着、带什么）

要求：口语化中文、短句、不用 emoji 堆砌、每个判断都有依据（引用时间/费用/地点）。
不要虚构方案里没有的信息。
"""


async def comment_plan(plan: dict[str, Any], cons: dict[str, Any]) -> dict[str, Any]:
    ctx = {
        "目标": (plan.get("goal") or {}).get("name"),
        "同行人": [{"姓名": c.get("name"), "关系": c.get("relation"),
                  "偏好": c.get("interests"), "节奏": c.get("pace"),
                  "忌口": c.get("dietary")}
                 for c in _plan_companions(plan.get("companions"))],
        "用车": (plan.get("vehicle") or {}).get("name"),
        "用车规则": (plan.get("vehicle") or {}).get("notes"),
        "总费用": plan.get("total_cost"),
        "总车程分钟": plan.get("total_drive_min"),
        "时间线": [
            {"时间": it.get("start_at"), "地点": it.get("title"),
             "品类": it.get("category"), "停留分钟": it.get("duration_min"),
             "车程分钟": it.get("drive_min"), "为什么": it.get("why")}
            for it in _plan_timeline(plan.get("timeline"))
        ],
        "注意事项": plan.get("warnings", []),
        "合并约束": {"节奏": cons.get("pace"), "预算档": cons.get("budget"),
                 "忌口": cons.get("dietary"), "体力上限": cons.get("energy_limit"),
                 "有小孩": cons.get("has_child"), "有长辈": cons.get("has_elder")},
    }
    try:
        res = await _chat([
            {"role": "system", "content": _COMMENT_SYSTEM},
            {"role": "user", "content": "方案：\n"
             + json.dumps(ctx, ensure_ascii=False, indent=1)
             + "\n\n请点评。"},
        ], temperature=0.6, max_tokens=1500)
    except TravelAIError as e:
        raise TravelAIError(str(e))
    return {"text": res.get("text", ""),
            "provider": res.get("provider", ""),
            "model": res.get("model", "")}


# ================================================================
# 2. 备选推荐
# ================================================================
_ALT_SYSTEM = """你是一位珠三角生活通。给定地点清单（名称、品类、人均、评分、车程、标签），
请挑选最合适的几处并说明理由。

要求：
- 按「这次出行想要什么」排序，不要平铺
- 每个推荐给一句话理由，要结合具体数据（人均/车程/评分/标签）
- 最后给一句话总结这次该怎么玩
- 不要推荐清单之外的地点，不要虚构信息
"""


async def suggest_alternatives(places: list[dict[str, Any]],
                               context: dict[str, Any]) -> dict[str, Any]:
    ctx = {
        "这次想玩什么": context.get("goal_name"),
        "同行人": context.get("companions"),
        "时段": context.get("window"),
        "地点清单": [
            {"名称": p.get("name"), "品类": p.get("category"),
             "人均": p.get("avg_cost"), "评分": p.get("score"),
             "车程分钟": p.get("drive_min"), "距离km": p.get("distance_km"),
             "标签": p.get("tags"), "适合": p.get("suitable_for")}
            for p in places
        ],
    }
    try:
        res = await _chat([
            {"role": "system", "content": _ALT_SYSTEM},
            {"role": "user", "content": "情况：\n"
             + json.dumps(ctx, ensure_ascii=False, indent=1)
             + "\n\n请推荐。"},
        ], temperature=0.7, max_tokens=1100)
    except TravelAIError as e:
        raise TravelAIError(str(e))
    return {"text": res.get("text", ""),
            "provider": res.get("provider", ""),
            "model": res.get("model", "")}


# ================================================================
# 3. 问答
# ================================================================
_ASK_SYSTEM = """你是出行助理，回答要**结合这个家庭真实的偏好和地点库**，
不要泛泛而谈。回答简短、具体、可执行。

**数据边界**：只能引用给到的数据。地点库里没有的地方不要编造，
需要就说「地点库里还没有这个地方，可以先去采集」。
"""


async def ask(question: str, context: dict[str, Any]) -> dict[str, Any]:
    q = str(question or "").strip()
    if not q:
        raise TravelAIError("问题不能为空")
    try:
        res = await _chat_profile([
            {"role": "system", "content": _ASK_SYSTEM},
            {"role": "user", "content": "我的情况：\n"
             + json.dumps(context, ensure_ascii=False, indent=1)
             + f"\n\n问题：{q}"},
        ], temperature=0.6, max_tokens=1100)
    except TravelAIError as e:
        raise TravelAIError(str(e))
    return {"answer": res.get("text", ""),
            "provider": res.get("provider", ""),
            "model": res.get("model", "")}

async def ask_stream(question: str, context: dict[str, Any]
                     ) -> AsyncIterator[str]:
    """★ 流式问答（逐段文本）。

    ★ 签名与 ``ask`` 对齐 —— 前端换成流式时，只要把调用点
      从 ``ask`` 换成 ``ask_stream`` 即可。
    """
    q = str(question or "").strip()
    if not q:
        raise TravelAIError("问题不能为空")
    try:
        it = ai_service.stream_with_profile(
            [{"role": "system", "content": _ASK_SYSTEM},
             {"role": "user", "content": "我的情况：\n"
              + json.dumps(context, ensure_ascii=False, indent=1)
              + f"\n\n问题：{q}"}],
            temperature=0.6, max_tokens=3200)
        async for piece in it:
            yield piece
    except ai_service.AIServiceError as e:
        raise TravelAIError(str(e)) from e


# ============================================================
# ★ 深度方案分析（2026-12-01）
# ============================================================
# 用户原话：
# > 「每次都是调动模型来分析并且给出方案」
# > 「无论是景点、餐厅等，都要真实和详尽的」
#
# 现有 comment_plan 只是「点评」。这里加**深度分析**：
# 把 天气 + 同伴约束 + 时间线 + 地点真实数据 一起交给模型，
# 要它输出**结构化的**方案解读（含每站推荐理由、风险提示、备选）。

_DEEP_SYSTEM = """你是一位珠三角出行规划师，为一个家庭/朋友小团体做**详细到可以直接照着走**的方案。

我会给你：
- 出行目标与日期
- 天气（逐日：天气、气温、降水概率）
- 同伴（关系、偏好、节奏、忌口、有无小孩/长辈）
- 行程时间线（每站：时间、地点、品类、停留时长、车程、原始理由）
- 地点真实数据（名称、品类、人均、评分、电话、营业时间、地址、来源）

请输出**结构化 JSON**，不要 markdown 代码块外的解释：

{
  "verdict": "一句话结论：这个方案行不行，最大亮点是什么，最大问题是什么",
  "score": 78,
  "highlights": [
    {"title": "亮点标题", "detail": "具体说明，要引用真实数据（人均/车程/天气/评分）"}
  ],
  "risks": [
    {"level": "high|medium|low", "title": "风险标题", "detail": "具体说明 + 怎么应对"}
  ],
  "day_plans": [
    {
      "date": "2026-12-06",
      "weather": "小雨 18~24°C",
      "theme": "这一天的主题",
      "timeline": [
        {"time": "09:30", "place": "地点名", "category": "品类",
         "why": "为什么去这、为什么这个点去（结合天气/路况/同伴）",
         "stay": "90分钟", "cost": "人均120元", "tip": "现场提示（停车/预约/带娃注意）",
         "source": "数据来源"}
      ]
    }
  ],
  "tips": ["给出行人的具体提示，每条都要可执行"],
  "alternatives": [{"name": "备选地点", "why": "为什么要备着它"}]
}

要求：
1. **必须基于我给的数据**，不要虚构地点、评分、营业时间。
2. 天气不好（下雨/太热/太冷）时，**要调整安排**（室内替代/缩短户外/改时段），
   并说清楚为什么这么调。
3. 有小孩/长辈时，节奏、午休、卫生间、停车都要照顾到。
4. `tip` 要具体到「几点到、停哪、先做什么」这种颗粒度。
5. 风险要真的指出问题，不要写「注意安全」这种废话。
6. 数据里没有的信息就写「未提供」，**不要猜**。
"""


async def analyze_plan(plan: dict[str, Any], cons: dict[str, Any],
                       weather: dict[str, Any] | None = None,
                       places_detail: list[dict[str, Any]] | None = None
                       ) -> dict[str, Any]:
    """★ 深度方案分析 —— 调模型做**详细到能照着走**的方案解读。

    返回 ``{"data": {...结构化...}, "text": "..."}``。
    """
    import json as _json
    ctx = {
        "目标": (plan.get("goal") or {}).get("name"),
        "日期": plan.get("date_from"),
        "天数": plan.get("days"),
        "用车": (plan.get("vehicle") or {}).get("name"),
        "总费用": plan.get("total_cost"),
        "总车程分钟": plan.get("total_drive_min"),
        "总车程公里": plan.get("total_drive_km"),
        "天气": weather or {},
        "同伴": [{"姓名": c.get("name"), "关系": c.get("relation"),
                "偏好": c.get("interests"), "节奏": c.get("pace"),
                "忌口": c.get("dietary"),
                "体力上限": c.get("energy_limit")}
               for c in _plan_companions(plan.get("companions"))],
        "合并约束": {"节奏": cons.get("pace"), "预算档": cons.get("budget"),
                 "忌口": cons.get("dietary"), "体力上限": cons.get("energy_limit"),
                 "有小孩": cons.get("has_child"), "有长辈": cons.get("has_elder")},
        "时间线": [
            {"时间": it.get("start_at"), "地点": it.get("title"),
             "品类": it.get("category"), "停留分钟": it.get("duration_min"),
             "车程分钟": it.get("drive_min"), "原始理由": it.get("why"),
             "人均": it.get("avg_cost"), "地址": it.get("address"),
             "电话": it.get("phone"), "评分": it.get("rating"),
             "来源": it.get("source")}
            for it in _plan_timeline(plan.get("timeline"))
        ],
        "地点明细": places_detail or [],
        "原始提示": plan.get("warnings", []),
    }
    try:
        res = await _chat_profile([
            {"role": "system", "content": _DEEP_SYSTEM},
            {"role": "user", "content": "请分析这个出行方案：\n"
             + _json.dumps(ctx, ensure_ascii=False, indent=1)},
        ], temperature=0.45, max_tokens=4000)
    except TravelAIError:
        raise
    text = str(res.get("text") or "")
    data = _extract_json_obj(text)
    return {
        "data": data or {},
        "text": text,
        "provider": res.get("provider", ""),
        "model": res.get("model", ""),
    }


def _extract_json_obj(text: str) -> dict[str, Any]:
    """从模型输出里抽出第一个 JSON 对象（容错：可能带 markdown 围栏）。"""
    import json as _json
    import re as _re
    t = (text or "").strip()
    t = _re.sub(r"^```(?:json)?\s*", "", t)
    t = _re.sub(r"\s*```$", "", t)
    # 找第一个 { 到配对的 }
    start = t.find("{")
    if start < 0:
        return {}
    depth = 0
    for i in range(start, len(t)):
        if t[i] == "{":
            depth += 1
        elif t[i] == "}":
            depth -= 1
            if depth == 0:
                try:
                    return _json.loads(t[start:i + 1])
                except ValueError:
                    return {}
    return {}


# ================================================================
# ★ v12（2026-12-02）从零生成详细方案 —— 用户明确要求
# > 「不要地点库，每一次都是走 AI 去生成方案，详细精准」
# ================================================================

_FULL_PLAN_SYSTEM = """你是一位珠三角出行规划师，为一个家庭/朋友小团体做**详细到可以直接照着走**的方案。

我会给你：
- 出行目标（名称、时长、节奏、是否要开车、是否过夜）
- 出发日期与逐日天气
- 同伴（关系、年龄、偏好、忌口、有无小孩/长辈）
- 可用地点清单（名称、品类、人均、评分、车程、地址、电话、营业时间）
- 用户偏好画像

请输出一份**完整可执行的行程**，结构化 JSON，不要 markdown 代码块外的解释：

{
  "title": "方案标题（具体，比如「顺德亲子一日：顺德＋容桂博物馆」而不是「周末出游」）",
  "summary": "2-3 句话说清这趟怎么走、核心看点在哪",
  "days": [
    {
      "date": "2026-12-06",
      "weekday": "周六",
      "weather": "多云 18~24°C 降水 10%",
      "theme": "这一天的主题（一句话）",
      "timeline": [
        {
          "time": "09:00",
          "end_time": "10:30",
          "place": "地点名（**必须是给定清单里的真实地点**）",
          "category": "景点/餐饮/咖啡/商场/休闲",
          "why": "为什么去这里、为什么这个点去（结合天气/路况/同伴构成/营业时间，要具体）",
          "stay": "90分钟",
          "cost": "人均 120 元",
          "drive": "车程 25 分钟",
          "tip": "现场提示：停车怎么停、要不要预约、带娃注意什么、几点人少",
          "meal": "早餐/午餐/晚餐/加餐（没有就空字符串）"
        }
      ],
      "total_cost": "人均约 480 元",
      "total_drive": "全程车程 70 分钟"
    }
  ],
  "budget": {
    "total": "人均约 520 元",
    "breakdown": ["餐饮 320 元", "门票 100 元", "油费/停车 60 元", "其他 40 元"]
  },
  "packing": ["带娃必备：备用衣物、湿巾、零食", "充电宝、纸巾"],
  "tips": [
    "带 3 岁孩子出门，午休要安排在车里或安静场所",
    "顺德本地人都知道 11 点后热门餐厅要等位，建议 11:30 前到"
  ],
  "alternatives": [
    {"name": "备选方案名", "why": "什么情况下改用它（下雨/太累/想省钱）"}
  ]
}

★ 硬要求：
1. **地点必须来自我给的清单**，不许编造店名、地址、电话、评分。
2. ★ **同一个地点只出现一次**（清单里有的地点不要重复排）。
   想再去同一个地方，就在 why 里写"顺路再经过"，但不要单独开一站。
3. 每站都要有**具体的 why**（至少 20 字），写清"为什么是这里/为什么这个时间"。
3. 每站都要有**现场 tip**（至少 15 字），要真的有用，不能是"注意安全"这种废话。
4. 时间线要留出**休息与缓冲**（带孩子尤其要），不要排得满满当当。
5. 天气不好（下雨/极端高温）要主动调整，把户外项目换成室内。
6. 费用按**人均**给，列清楚构成。
7. 一天至少 3 站、一天最多 6 站；跨天的安排要考虑过夜地点。
"""


async def generate_full_plan(goal: dict[str, Any],
                            companions: list[dict[str, Any]],
                            weather: list[dict[str, Any]],
                            places: list[dict[str, Any]],
                            prefs: dict[str, Any],
                            city: str = "佛山",
                            date_from: str = "",
                            days: int = 1) -> dict[str, Any]:
    """★ 从零生成一份详细可执行的行程（不依赖规则引擎的模板拼接）。"""
    ctx = {
        "city": city,
        "date_from": date_from,
        "days": days,
        "goal": goal,
        "companions": companions,
        "weather": weather,
        "preferences": prefs,
        "available_places": places[:120],
    }
    r = await _chat_profile(
        [{"role": "system", "content": _FULL_PLAN_SYSTEM},
         {"role": "user", "content": "请规划这趟出行：\n"
          + _json.dumps(ctx, ensure_ascii=False, indent=1)}],
        temperature=0.65,
        # ★ 2026-12-02：给足 max_tokens —— 完整行程很长，
        #   截断 → JSON 残缺 → 解析失败（和 report_v2 同一个坑）。
        max_tokens=max(6000, 3000 * max(1, int(days or 1))),
    )
    text = str(r.get("text") or "")
    data = _extract_json_obj(text)
    # ★ 2026-12-02：模型偶尔返回 JSON **数组**而不是对象 →
    #   旧代码 `data["ok"] = True` 会 TypeError；
    #   `if not data` 也漏判「非空列表」。
    if not isinstance(data, dict) or not data:
        return {"ok": False,
                "error": ("模型返回的不是方案对象（JSON 结构不对）"
                          if not isinstance(data, dict)
                          else "模型没有返回可解析的 JSON"),
                "raw": text[:400]}
    data["ok"] = True
    data["ai_used"] = bool(r.get("ai_used"))
    if not r.get("ai_used"):
        data["fallback_reason"] = r.get("fallback_reason") or "模型不可用"
    _postprocess(data, date_from)
    return data


_WEEKDAY_CN = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def _postprocess(data: dict[str, Any], date_from: str = "") -> None:
    """★ 后处理：不指望模型自己算对。

    实测两个问题（2026-12-02）：
      1. **同一地点重复出现**（清晖园排了两次）—— 模型会重复用清单里的地点。
      2. **星期几算错**（2026-12-12 是周六，模型写"周四"）。

    这里做**去重**（同地点的重复站合并成一段更长的时间）和**星期校正**
    （按 date 字段重算，不信模型写的）。
    """
    import datetime as _dt

    # ── 1. 星期校正 ──
    base = None
    if date_from:
        try:
            base = _dt.date.fromisoformat(str(date_from)[:10])
        except Exception:       # noqa: BLE001
            base = None

    for i, dy in enumerate(data.get("days") or []):
        d = str(dy.get("date") or "")[:10]
        day = None
        try:
            day = _dt.date.fromisoformat(d) if d else None
        except Exception:       # noqa: BLE001
            day = None
        if day is None and base is not None:
            day = base + _dt.timedelta(days=i)
            dy["date"] = day.isoformat()
        if day is not None:
            dy["weekday"] = _WEEKDAY_CN[day.weekday()]

        # ── 2. 同地点去重 ──
        tl = dy.get("timeline") or []
        merged: list[dict[str, Any]] = []
        by_place: dict[str, dict[str, Any]] = {}
        for it in tl:
            key = str(it.get("place") or "").strip()
            if not key:
                merged.append(it)
                continue
            if key in by_place:
                prev = by_place[key]
                # 延长前一段的时间，把后一段的 why/tip 并进去
                if it.get("end_time"):
                    prev["end_time"] = it["end_time"]
                if it.get("stay"):
                    prev["stay"] = it.get("stay")
                if it.get("why"):
                    prev["why"] = (str(prev.get("why") or "").rstrip("。")
                                   + "；" + str(it.get("why")).lstrip("。")).strip("；")
                if it.get("tip"):
                    prev["tip"] = (str(prev.get("tip") or "").rstrip("。")
                                   + " " + str(it.get("tip"))).strip()
                prev["_merged"] = int(prev.get("_merged") or 1) + 1
                continue
            it = dict(it)
            it["_merged"] = 1
            by_place[key] = it
            merged.append(it)
        dy["timeline"] = merged
    data["days"] = data.get("days") or []


# ================================================================
# ★ v2（2026-12-02）报告用对话
# ================================================================
async def chat_report(system: str, user: str,
                      temperature: float = 0.65,
                      max_tokens: int = 8000) -> dict[str, Any]:
    """v2 报告生成用的对话（带个人档案）。

    ★ 2026-12-02 修：**max_tokens 截断导致 JSON 解析失败**。

      实测（8921）：两日游报告几乎必挂。
        - 旧代码这里**没传 max_tokens** → 用默认值 1400 → 被抬到 3200
        - 两日游的中文报告实测 7000 字符 ≈ 4000~6000 token
        - → 模型输出**在 JSON 中间被截断**
        - → ``_extract_json_obj`` 抠不出完整对象
        - → 旧代码 ``data["ok"] = True`` 直接 TypeError → 端点 502

      现在给足预算（默认 8000），并按天数再放大。
      同时保留 report_v2 的兜底 —— 万一还是截断，也只是降级，不是 502。
    """
    r = await _chat_profile(
        [{"role": "system", "content": system},
         {"role": "user", "content": user}],
        temperature=temperature,
        max_tokens=max_tokens,
    )
    return {"text": r.get("text") or "",
            "ai_used": r.get("ai_used", False),
            "fallback_reason": r.get("fallback_reason", "")}
