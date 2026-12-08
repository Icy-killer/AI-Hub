"""玄学命理 · 周期报告骨架 + 事件推测（★ 2026-12-07 · 用户第 6 条）

**为什么单独一个模块**
  用户要求「日报 / 周报 / 月报 / 季报 / 年报」五份报告。
  ★ 如果照着 `reading_view()` 的样子抄 5 遍，就是 5 份重复代码，
    以后改一次口径要改 5 个地方 —— 这正是用户抱怨「排版粗糙、有空白」
    的根因（当年也是这样一行行抄出来的）。
  ⇒ 这里只写**一套骨架** `period_report()`，
    五种报告的差异**只在两处**：
      ① 时间窗口（`E.cycle_bounds` 已实现）
      ② 指标口径（采样天数 / 汇总方式 / 指标标题）

**诚实性红线（本模块所有文案都遵守）**
  · 八字是**传统文化与娱乐参考**，不是预测。
  · 所有结论用「倾向 / 倾向较强 / 需留意 / 不宜断言」等表述，
    **绝不写「必然发生」「一定会」「注定」**。
  · 事件推测每条都给**依据**（哪个宫 / 哪个十神 / 哪段大运），
    让用户能自己判断，而不是信一个黑箱结论。
"""
from __future__ import annotations

import datetime
from typing import Any

from . import engine as E

# ─────────────────────────────────────────────────────────────────────
# ① 周期口径表：★ 唯一的一处「五种报告的差异」定义
# ─────────────────────────────────────────────────────────────────────

#: 每种周期的**指标口径**。
#: - ``samples``   : 采样天数（用于说明「这个结论基于多少个样本」）
#: - ``unit``      : 分数的单位说法
#: - ``focus``     : 这一期最该看哪几个维度（按权重排序）
#: - ``action_k``  : 行动建议的动词（「今天做 / 这周做 / 本月做…」）
#: - ``title``     : 报告标题
#: - ``scope``     : 时间窗口说明
PERIOD_SPEC: dict[str, dict[str, Any]] = {
    "day": {
        "key": "day", "title": "日报", "cn": "日",
        "samples": 1, "unit": "分", "focus": ["事业", "财运", "健康"],
        "action_k": "今天", "scope": "当天",
        "granularity": "今日节律",
    },
    "week": {
        "key": "week", "title": "周报", "cn": "周",
        "samples": 7, "unit": "分", "focus": ["事业", "财运", "人际"],
        "action_k": "本周", "scope": "本周七天均值",
        "granularity": "一周节奏",
    },
    "month": {
        "key": "month", "title": "月报", "cn": "月",
        "samples": 5, "unit": "分", "focus": ["事业", "财运", "健康", "人际"],
        "action_k": "本月", "scope": "本月代表日均值",
        "granularity": "月度气候",
    },
    "quarter": {
        "key": "quarter", "title": "季报", "cn": "季",
        "samples": 6, "unit": "分", "focus": ["事业", "财运", "健康", "爱情"],
        "action_k": "本季", "scope": "本季代表日均值",
        "granularity": "季度趋势",
    },
    "year": {
        "key": "year", "title": "年报", "cn": "年",
        "samples": 10, "unit": "分", "focus": ["事业", "财运", "健康", "人际"],
        "action_k": "今年", "scope": "本年代表日均值",
        "granularity": "年度基调",
    },
}

PERIOD_ORDER = ["day", "week", "month", "quarter", "year"]


def period_spec(cycle: str) -> dict[str, Any]:
    return PERIOD_SPEC.get(cycle, PERIOD_SPEC["day"])


# ─────────────────────────────────────────────────────────────────────
# ② 事件推测：★ 大运 / 流年 / 十神 → 时间窗口
# ─────────────────────────────────────────────────────────────────────

#: 十二宫 → （宫名、该宫主管的俗事、该宫对应的十神倾向）
#: ★ 依据传统命理的「宫位」表述，用来解释「为什么这个窗口容易发生这种事」。
PALACE_INFO: dict[str, dict[str, str]] = {
    "事业宫": {
        "alias": "官禄宫",
        "topic": "职位、职级、考核、升迁与职业方向",
        "sign": "事业",
    },
    "财帛宫": {
        "alias": "财运宫",
        "topic": "收入结构、现金流、资产与经营",
        "sign": "财运",
    },
    "夫妻宫": {
        "alias": "婚姻宫",
        "topic": "亲密关系、伴侣、婚恋进展",
        "sign": "爱情",
    },
    "父母宫": {
        "alias": "长辈宫",
        "topic": "长辈、上级、靠山、学历文书",
        "sign": "人际",
    },
    "兄弟宫": {
        "alias": "手足宫",
        "topic": "同辈、兄弟姐妹、同事与合伙",
        "sign": "友谊",
    },
    "田宅宫": {
        "alias": "不动产宫",
        "topic": "居所、房产、置业与内部安全感",
        "sign": "财运",
    },
    "子女宫": {
        "alias": "子息宫",
        "topic": "晚辈、下属、创作与延续之事",
        "sign": "健康",
    },
    "福德宫": {
        "alias": "精神宫",
        "topic": "心境、兴趣、内在满足与休息质量",
        "sign": "健康",
    },
    "迁移宫": {
        "alias": "驿马宫",
        "topic": "外出、变动、迁居与远方机会",
        "sign": "人际",
    },
    "疾厄宫": {
        "alias": "健康宫",
        "topic": "身体状态、恢复节奏与作息",
        "sign": "健康",
    },
    "仆役宫": {
        "alias": "交友宫",
        "topic": "团队、下属、外部协作与人脉",
        "sign": "人际",
    },
    "命宫": {
        "alias": "本命宫",
        "topic": "整体状态与人生主轴",
        "sign": "事业",
    },
}

#: 十神 → （十神名、该十神被引动时的常见俗事倾向、倾向强度词）
#: ★ 强度词只到「倾向较强」，**不写「必」**。
SHISHEN_INFO: dict[str, dict[str, str]] = {
    "正官": {"topic": "规则、职位、责任与被考核", "tone": "倾向较强"},
    "七杀": {"topic": "压力、决断、竞争与独立承担", "tone": "倾向较强"},
    "正印": {"topic": "学习、庇护、证书与靠山", "tone": "倾向"},
    "偏印": {"topic": "转换、钻研、另辟蹊径与变故", "tone": "倾向"},
    "正财": {"topic": "稳定收入、结款与踏实的经营", "tone": "倾向"},
    "偏财": {"topic": "机会财、副业、资源调度与流动", "tone": "倾向较强"},
    "食神": {"topic": "表达、享受、作品与缓释压力", "tone": "倾向"},
    "伤官": {"topic": "表达锋芒、突破规矩与摩擦", "tone": "倾向较强"},
    "比肩": {"topic": "同伴、竞争与自我主张", "tone": "倾向"},
    "劫财": {"topic": "分夺、合伙破耗与资源分散", "tone": "倾向"},
    "日主": {"topic": "自身状态与主体性", "tone": "倾向"},
}


def _strength_word(score: float) -> str:
    """把分数映射成**不承诺**的强度词。

    ★ 红线：绝不用「一定 / 必然 / 注定」。
    """
    if score >= 78:
        return "倾向较强"
    if score >= 64:
        return "倾向"
    if score >= 52:
        return "略有倾向"
    return "信号较弱"


def _topic_from_palace(palace: str) -> dict[str, str]:
    return PALACE_INFO.get(palace, {
        "alias": palace, "topic": "整体节律", "sign": "事业",
    })


def predict_events(profile: dict[str, Any], bazi: dict[str, Any],
                   start_date: str, end_date: str,
                   max_items: int = 8) -> list[dict[str, Any]]:
    """按日期区间推「哪些时间窗口容易发生什么事」。

    ★ **只推倾向，不下断言**。每条都给依据：
      - 依据 ①：哪一段**大运**（决定十年底色）
      - 依据 ②：哪一年的**流年**（决定当年主题）
      - 依据 ③：命中**哪个宫 / 哪个十神**（决定事情类别）

    返回的每条形如::

        {"window": "2027-07 ~ 2027-09",
         "title": "事业方向的调整窗口",
         "detail": "...",
         "tone": "倾向较强",
         "basis": ["大运 庚戌（26~35 岁）", "流年 2027 丁未 · 正官", "命宫 / 事业宫"],
         "palace": "事业宫", "shishen": "正官",
         "score": 72.0}
    """
    pillars = (bazi or {}).get("pillars", {}) or {}
    if not pillars:
        return []
    day_gan = (pillars.get("day") or "")[:1]
    if not day_gan:
        return []

    try:
        y0, m0, d0 = [int(x) for x in start_date.split("-")]
        y1, m1, d1 = [int(x) for x in end_date.split("-")]
        begin = datetime.date(y0, m0, d0)
        finish = datetime.date(y1, m1, d1)
    except (ValueError, TypeError):
        return []
    if finish < begin:
        begin, finish = finish, begin
    span_days = (finish - begin).days
    if span_days <= 0:
        return []

    # ---- 大运：哪一段覆盖这个区间 ----
    dayun = (bazi or {}).get("dayun", {}) or {}
    dy_list = dayun.get("list") if isinstance(dayun, dict) else None
    dy_list = dy_list if isinstance(dy_list, list) else []

    # ---- 流年：区间内逐年 ----
    liunian = (bazi or {}).get("liunian", []) or []
    ly_by_year: dict[int, dict[str, Any]] = {}
    for x in liunian:
        try:
            ly_by_year[int(x.get("year"))] = x
        except (TypeError, ValueError):
            continue

    shishen = (bazi or {}).get("shishen", {}) or {}

    # ---- 逐月扫：每个月看「流月十神 + 宫位」 ----
    items: list[dict[str, Any]] = []
    cur = datetime.date(begin.year, begin.month, 1)
    while cur <= finish:
        # 该月的月干支 → 十神
        try:
            lunar = E.lunar_of(cur.isoformat())
            cal = E.calendar_of(cur.isoformat())
        except Exception:      # noqa: BLE001
            cur = _next_month(cur)
            continue
        month_gan = (cal.get("干支月") or "")[:1]
        ss_month = E.shishen_of(day_gan, month_gan) if month_gan else ""
        year_ss = ""
        y_item = ly_by_year.get(cur.year, {})
        if y_item:
            year_ss = str(y_item.get("shishen") or "")

        # 当前大运
        cur_dy = ""
        cur_dy_age = ""
        for d in dy_list:
            try:
                dy_year = int(d.get("year") or 0)
                dy_age = d.get("age")
            except (TypeError, ValueError):
                continue
            if dy_year and dy_year <= cur.year:
                cur_dy = str(d.get("ganzhi") or "")
                cur_dy_age = f"{dy_age} 岁" if dy_age else ""
        if not cur_dy and dy_list:
            cur_dy = str(dy_list[0].get("ganzhi") or "")

        # 该月流年干支
        year_gz = cal.get("干支年") or ""
        # 评分：月十神权重高，流年十神次之
        score = 50.0
        strong_ss = ""
        for cand, w in ((ss_month, 18.0), (year_ss, 12.0)):
            if not cand:
                continue
            if cand in ("正官", "七杀", "偏财", "伤官", "劫财"):
                score += w
                if not strong_ss:
                    strong_ss = cand
            elif cand in ("正印", "偏印", "正财", "食神", "比肩"):
                score += w * 0.55

        # 宫位：按流年十神映射到主管宫
        palace = ""
        if strong_ss:
            for pname, pinfo in PALACE_INFO.items():
                if strong_ss in ("正官", "七杀") and pname in ("事业宫", "父母宫"):
                    palace = pname
                    break
                if strong_ss in ("正财", "偏财") and pname in ("财帛宫", "田宅宫"):
                    palace = pname
                    break
                if strong_ss in ("正印", "偏印") and pname in ("父母宫", "福德宫"):
                    palace = pname
                    break
                if strong_ss in ("伤官", "食神") and pname in ("子女宫", "福德宫"):
                    palace = pname
                    break
                if strong_ss in ("比肩", "劫财") and pname in ("兄弟宫", "仆役宫"):
                    palace = pname
                    break
        if not palace:
            palace = "命宫"
        pinfo = _topic_from_palace(palace)

        ss_info = SHISHEN_INFO.get(strong_ss, {})
        topic = ss_info.get("topic") or pinfo.get("topic", "整体节律")

        # 依据（★ 每条都要有依据，不能黑箱）
        basis: list[str] = []
        if cur_dy:
            basis.append(f"大运 {cur_dy}" + (f"（{cur_dy_age}）" if cur_dy_age else ""))
        if year_gz:
            basis.append(f"流年 {cur.year} {year_gz}" +
                         (f" · {year_ss}" if year_ss else ""))
        if strong_ss:
            basis.append(f"月令 {ss_month} → 十神「{strong_ss}」")
        basis.append(f"宫位 {palace}（{pinfo.get('alias', palace)}）"
                     f"· 主管 {pinfo.get('topic', '')}")

        tone = _strength_word(score)
        if strong_ss:
            detail = (f"{pinfo.get('topic', '整体节律')}这一块，"
                      f"本月{strong_ss}之气偏旺，{topic}相关的事更可能被推到台面上。"
                      f"这属于{tone}的信号窗口，**宜提前准备，不宜当成结论**。")
        else:
            detail = (f"{pinfo.get('topic', '整体节律')}相关的事宜留意，"
                      f"本月信号平缓，属{_strength_word(score)}的一档。")

        items.append({
            "window": f"{cur.year}年{cur.month}月",
            "title": f"{palace} · {topic}",
            "detail": detail,
            "tone": tone,
            "basis": basis,
            "palace": palace,
            "shishen": strong_ss or ss_month or "—",
            "score": round(score, 1),
        })

        cur = _next_month(cur)

    # 取分数最高的 N 条；同分按时间先后
    items.sort(key=lambda x: (-x["score"], x["window"]))
    return items[:max_items]


def _next_month(d: datetime.date) -> datetime.date:
    if d.month == 12:
        return datetime.date(d.year + 1, 1, 1)
    return datetime.date(d.year, d.month + 1, 1)


# ─────────────────────────────────────────────────────────────────────
# ③ 周期报告骨架：★ 五种报告共用这一套渲染
# ─────────────────────────────────────────────────────────────────────

def summarize_period(reading: dict[str, Any], cycle: str,
                     profile: dict[str, Any]) -> dict[str, Any]:
    """把 compute_reading 的原始结果，收敛成「一期报告」的统一数据形状。

    ★ **这一层是「口径」**：日报看当天、周报看七天均值……
    差异只体现在这里算出来的 ``focus_dims`` / ``sample_note``。
    """
    spec = period_spec(cycle)
    dims: dict[str, Any] = dict(reading.get("dimensions", {}) or {})
    total = float(reading.get("total_score") or 0.0)

    # ★ 焦点维度：按「这一期的重点」排序，不改原始分数，只改呈现次序
    focus = [d for d in spec["focus"] if d in dims]
    others = [d for d in dims if d not in focus]
    focus_dims = focus + sorted(others, key=lambda x: -float(dims.get(x) or 0))

    # 最强 / 最弱
    strongest = max(dims, key=lambda k: float(dims.get(k) or 0)) if dims else "—"
    weakest = min(dims, key=lambda k: float(dims.get(k) or 0)) if dims else "—"

    # 口径说明（★ 让用户知道这一期的分数是怎么来的）
    daily = reading.get("daily") or []
    n = len(daily) if daily else spec["samples"]
    sample_note = (f"{spec['scope']} · {n} 个采样点"
                   if n != spec["samples"]
                   else f"{spec['scope']} · {spec['samples']} 个采样点")

    return {
        "spec": spec,
        "cycle": cycle,
        "dims": dims,
        "focus_dims": focus_dims,
        "total": total,
        "strongest": strongest,
        "weakest": weakest,
        "n_samples": n,
        "sample_note": sample_note,
        "daily": daily,
        "period_label": reading.get("period_label") or "",
        "period_start": reading.get("period_start") or "",
        "period_end": reading.get("period_end") or "",
        "granularity": spec["granularity"],
        "profile_name": profile.get("name") or "命主",
    }
