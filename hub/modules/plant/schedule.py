"""植物看台 · 养护日程展开器（★ 把「今天的方案」变成「未来 N 天的待办」）。

用户原话：
    「要根据我录入的植物情况，灵活生成养护计划（浇水、施肥、换土、除虫等），
      然后写入看台日历，搭建看台待办，我每天搞定了会打卡记录的」

所以这个模块只干一件事：**把 care.compute_plan 算出来的东西，摊平成一条条
带日期、带依据的待办**。

★★ 设计铁律（避免两套逻辑打架）：
    1. **不重新实现任何计算**。浇水间隔、施肥间隔、换盆窗口、病虫害、
       喷雾需求 —— 全部来自 ``care.compute_plan`` 的输出。
       本模块只做「日历排布」这一件纯机械的事：第几天该做什么。
    2. **每个任务都带「为什么」**（``why``）。用户要能看懂为什么今天要浇它。
    3. **幂等**。同一个 (specimen_id, kind, planned_on) 只应该有一条任务。
       重复生成 → 已存在的更新（刷新依据），不存在的才新增。

任务类型（``kind``）：
    浇水 / 施肥 / 换盆 / 除虫 / 喷雾 / 修剪 / 检查 / 其它

    ★ 前端按 kind 决定图标和颜色，所以这里用**固定词表**，
      不要临时造词（前端 iconKind() 认不出来的会退化成默认图标）。
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any

from . import care

# ================================================================
# 1. 常量
# ================================================================

#: 任务类型词表 —— 与 store.TASK_KINDS 对齐（前端按这个渲染图标）
SCHEDULE_KINDS = (
    "浇水", "施肥", "换盆", "除虫", "喷雾", "修剪", "检查", "松土", "观察", "其它",
    # ★★ 2026-12-06 新增（★ 自动待办更丰富）
    "转盆", "擦叶", "采收", "授粉", "通风", "挪位", "防寒", "换水",
    "营养液", "拍照", "查根", "支撑", "采种", "提醒",
)

#: 每种任务对应的**养护记录类型**（打卡时写进 plant_care_logs.type）
#: ★ 必须是 store.CARE_TYPES 里的词，否则养护记录会变成孤儿。
KIND_TO_CARE_TYPE = {
    "浇水": "浇水",
    "施肥": "施肥",
    "换盆": "换盆",
    "除虫": "喷药",
    "喷雾": "其它",
    "修剪": "修剪",
    "检查": "其它",
    "松土": "松土",
    "观察": "其它",
    "其它": "其它",
    # ★★ 2026-12-06 新增
    "转盆": "其它", "擦叶": "其它", "采收": "其它", "授粉": "其它",
    "通风": "其它", "挪位": "其它", "防寒": "其它", "换水": "浇水",
    "营养液": "施肥", "拍照": "其它", "查根": "其它", "支撑": "其它",
    "采种": "其它", "提醒": "其它",
}

#: 任务的默认时长（分钟）—— 用于给前端估算「今天大概要花多久」
KIND_MINUTES = {
    "浇水": 5, "施肥": 10, "换盆": 45, "除虫": 20,
    "喷雾": 5, "修剪": 15, "检查": 5, "松土": 5, "观察": 5, "其它": 5,
    # ★★ 2026-12-06 新增
    "转盆": 3, "擦叶": 5, "采收": 10, "授粉": 5, "通风": 2, "挪位": 3,
    "防寒": 15, "换水": 5, "营养液": 5, "拍照": 2, "查根": 10,
    "支撑": 10, "采种": 5, "提醒": 1,
}

#: 一年内最多排几次换盆（换盆是低频动作，别把日历刷满）
MAX_REPOT_PER_YEAR = 1

#: 一年内最多排几次「除虫/病虫害检查」（预防性巡检，每季一次足够）
MAX_PEST_PER_YEAR = 4


def _parse_date(v: Any) -> date | None:
    s = str(v or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d"):
        try:
            return datetime.strptime(s[:19], fmt).date()
        except ValueError:
            continue
    return None


def _why(*parts: Any) -> str:
    """把依据拼成一句人能读的话（去掉空的）。"""
    out: list[str] = []
    for p in parts:
        s = str(p or "").strip()
        if s and s not in out:
            out.append(s)
    return "；".join(out)


def _first_reasons(reasons: Any, limit: int = 2) -> str:
    """取 water_reasons / fert_reasons 的前 N 条当依据。"""
    if not reasons:
        return ""
    if isinstance(reasons, str):
        return reasons
    items = [str(r) for r in reasons if str(r or "").strip()]
    return "；".join(items[:limit])


def _clean(text: Any) -> str:
    """去掉依据文案里的 markdown 残留。

    ★ 为什么要清：``care.py`` 的 stage_focus / fruit_tip 是给 LLM 看的
      Markdown（含 ``**加粗**``），直接落进待办备注，前端就会显示出
      裸的星号。任务备注是给人看的，不是给模型看的。
    """
    s = str(text or "")
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)      # **加粗** → 加粗
    s = re.sub(r"^#{1,6}\s*", "", s)                 # ### 标题 → 标题
    s = s.replace("`", "")
    return s.strip()


def _clean_all(items: Any, limit: int = 3) -> list[str]:
    if not items:
        return []
    out: list[str] = []
    for it in items:
        c = _clean(it)
        if c and c not in out:
            out.append(c)
        if len(out) >= limit:
            break
    return out


def _water_how_for(traits: dict[str, Any], species: str) -> str:
    """★ 给一条浇水待办配一句「具体怎么浇」（★ 2026-12-07）。

    ★ 为什么单独要这个：
      「距上次浇水已 8 天，该浇了」是**算式**，不是**建议**。
      同样的数字对多肉和绿萝意味着完全相反的事：
        多肉 → 宁干勿湿，8 天不浇是对的
        绿萝 → 8 天没水已经渴了
      所以浇水待办必须带**该物种的操作口径**。
    """
    from .advisor import SPECIES_NOTES, _WATER_HOW

    cat = str(traits.get("category") or "其它")
    how = str((SPECIES_NOTES.get(species) or {}).get("water") or "")
    base = _WATER_HOW.get(cat, _WATER_HOW.get("其它", ""))
    if how and base and how not in base:
        return f"{how}"
    return base


# ================================================================
# 2. 核心：从 CarePlan 展开日程
# ================================================================

def build_schedule(specimen: dict[str, Any], days: int = 30,
                   weather: dict[str, Any] | None = None,
                   today: date | None = None,
                   include_milestones: bool = True) -> list[dict[str, Any]]:
    """把这株植物的养护方案展开成未来 ``days`` 天的待办清单。

    ★ **完全不重算**：所有间隔、窗口、风险都取自 ``care.compute_plan``。

    返回的每一项：
        {
          "specimen_id": int,
          "plant_name": str,
          "kind": str,          # 浇水/施肥/换盆/除虫/喷雾/修剪/检查
          "title": str,         # 标题（给用户看）
          "planned_on": str,    # YYYY-MM-DD
          "why": str,           # 为什么（依据，来自 CarePlan）
          "note": str,          # 补充说明
          "basis": str,         # 方案依据摘要（可追溯）
          "urgent": bool,       # 今天就该做且已逾期
          "minutes": int,       # 预计耗时
        }
    """
    d = today or date.today()
    days = max(1, min(180, int(days or 30)))

    plan = care.compute_plan(specimen, weather, today=d)
    sid = int(specimen.get("id") or 0)
    name = str(specimen.get("name") or "这株植物")

    water_days = int(plan.get("water_days") or 7)
    fert_days = int(plan.get("fert_days") or 0)
    water_reasons = _first_reasons(plan.get("water_reasons"))
    fert_reasons = _first_reasons(plan.get("fert_reasons"))
    basis = _why(*(plan.get("basis") or []))

    out: list[dict[str, Any]] = []

    def add(kind: str, offset: int, title: str, why: str,
            note: str = "", urgent: bool = False, minutes: int = 0,
            milestone: bool = False) -> None:
        out.append({
            "specimen_id": sid,
            "plant_name": name,
            "kind": kind,
            "title": title,
            "planned_on": (d + timedelta(days=offset)).isoformat(),
            "offset": offset,
            "why": why,
            "note": note,
            "basis": basis,
            "urgent": urgent,
            "minutes": minutes or KIND_MINUTES.get(kind, 5),
            "milestone": milestone,
            "beyond_window": offset > days,
        })

    # ---------------- ① 浇水 ----------------
    # 什么时候该浇？从「上次浇水那天」往后推 water_days。
    # 上次浇水 = specimen.last_watered；没有记录就用今天（今天先浇一次）。
    #
    # ★★ 2026-12-07：★ 依据里补上**物种需求区间**。
    #   原来只写「距上次浇水已 N 天，该浇了」—— 换个植物这句话一模一样，
    #   用户说「太机械」。现在写清楚「它的需求是 X~Y 天」，
    #   并且按 species 给**具体怎么浇**。
    traits, _trait_src = care.find_traits(specimen)
    _base_days = int(traits.get("base_days") or water_days)
    _need_lo = max(1, int(_base_days * 0.75))
    _need_hi = max(_need_lo + 1, int(_base_days * 1.25))
    _species = str(traits.get("matched") or "")
    _water_how = _water_how_for(traits, _species)

    last_w = _parse_date(specimen.get("last_watered"))
    if last_w is None:
        # 没有历史记录 → 今天排一次「建立基线」的浇水，之后按间隔排
        add("浇水", 0, f"{name} · 浇水",
            _why(_clean(plan.get("water_hint")),
                 f"{_species} 的需求是 {_need_lo}~{_need_hi} 天"
                 f"（今天按 {water_days} 天算）",
                 _water_how),
            note=str(plan.get("water_action") or ""),
            urgent=True)
        base_water = d
    else:
        base_water = last_w

    # 找出从 base_water 之后、窗口内每一个该浇水的日子
    k = 1
    while True:
        target = base_water + timedelta(days=water_days * k)
        offset = (target - d).days
        if offset > days:
            break
        if offset < 0:
            k += 1
            continue
        due_in = water_days * k
        why = _why(
            f"{_species} 的需求是 {_need_lo}~{_need_hi} 天",
            f"距上次浇水已 {due_in} 天（今天这一轮算第 {k} 次）",
            water_reasons,
            _water_how)
        add("浇水", offset, f"{name} · 浇水", why,
            note=str(plan.get("water_action") or ""),
            urgent=(offset == 0))
        k += 1

    # ---------------- ② 施肥 ----------------
    # 窗口内可能跨越季节边界（今天是 12 月，再过 40 天就是 2 月，
    # 冬季停肥 → 开春恢复施肥）。所以**不能只看今天的 fert_days**，
    # 要把窗口里每个月都算一遍，取每个月的施肥间隔。
    #
    # ★ 每月的方案仍然是 care.compute_plan 算出来的 —— 只是换了「今天」，
    #   季节因子因此会跟着变。逻辑仍然只有一套。
    fert_sched = _fert_timeline(specimen, d, days, weather)
    for item in fert_sched:
        add("施肥", item["offset"],
            f"{name} · 施肥（{item['fert_type'] or '均衡肥'}）",
            item["why"], note=item["note"])
    if include_milestones and not fert_sched:
        # ★ 当前停肥季（冬季/低温/高温）→ 窗口里没有施肥。
        #   把**恢复施肥的第一天**作为远期里程碑排出去 —— 用户能提前知道
        #   「什么时候该开始施肥了」，而不是日历上凭空少一类。
        far = _fert_timeline(specimen, d, 365, weather, first_only=True)
        for item in far:
            add("施肥", item["offset"],
                f"{name} · 施肥（{item['fert_type'] or '均衡肥'}）",
                item["why"], note=item["note"], milestone=True)

    # ---------------- ★★ 2.9 丰富的自动待办（★ 2026-12-06）
    #   care.build_auto_tasks() 按 **品种档案 + 季节 + 阶段 + 栽培方式**
    #   推导出 8~14 类养护事项（★ 浇水/施肥之外还有喷雾/转盆/修剪/松土/
    #   擦叶/巡检/采收/授粉/通风/挪位/防寒/换水/营养液/拍照/查根/支撑…）
    #   ★ 每一类都有「为什么」，★ 用户看得懂就愿意做。
    #
    # ★ 幂等：★ kind + planned_on 唯一（★ 见 add() 的调用方），★ 重复生成不会翻倍
    _auto = plan.get("auto_tasks") or []
    _seen_auto: set[tuple[str, str]] = set()
    for _t in _auto:
        _kind = str(_t.get("kind") or "其它")
        # ★ 与已有浇水/施肥重复的跳过（★ 那两类 schedule 里已经排过了）
        if _kind in ("浇水", "施肥"):
            continue
        _off = 0
        try:
            _off = max(0, (date.fromisoformat(str(_t.get("due") or d.isoformat()))
                           - d).days)
        except Exception:
            _off = 0
        _pk = (_kind, (d + timedelta(days=_off)).isoformat())
        if _pk in _seen_auto:
            continue
        _seen_auto.add(_pk)
        # ★★★ 标题拼接（★ 2026-12-07 修「兰花 · 兰花」这种重复标题）
        #   care.build_auto_tasks() 的 title 形如「喷雾 · 富贵竹」
        #   → **前半段是动作、后半段是植物名**。
        #   ★ 原来取的是 ``split('·')[-1]``（后半段 = 植物名）
        #     → 拼出来是「富贵竹 · 富贵竹」，日历上一堆重复名。
        #   ★ 现在取**前半段**（动作），拿不到就退回 kind。
        _raw = str(_t.get("title") or "").strip()
        _act = ""
        if "·" in _raw:
            _act = _raw.split("·")[0].strip()
        elif _raw:
            _act = _raw
        if not _act:
            _act = _kind
        add(_kind, _off, f"{name} · {_act}",
            str(_t.get("why") or ""), note="自动生成",
            urgent=(_off == 0 and str(_t.get("pri")) == "high"))

    # ---------------- ③ 换盆 / 换土 ----------------
    # 依据 plan.repot + plan.repot_reason：
    #   「现在（X 月）就适合换盆」 → 窗口内排一次
    #   「等 X 月前后再换盆」     → 排到那个月的窗口
    #
    # ★ 同样要跨月看：12 月说「等 4 月」，但如果窗口是 120 天，
    #   4 月就在窗口里 → 必须排出来，否则用户永远看不到换盆待办。
    repot = str(plan.get("repot") or "")
    repot_reason = str(plan.get("repot_reason") or "")
    if repot:
        target_off = _repot_offset(d, repot, days)
        if target_off is not None:
            add("换盆", target_off, f"{name} · 换盆换土", _clean(repot_reason),
                note=_clean(repot), minutes=KIND_MINUTES["换盆"])
        elif include_milestones:
            # ★ 窗口够不到换盆月（如 12 月说「等 4 月」，窗口只有 30 天）
            #   → 把「下一次换盆」作为**远期里程碑**排出去，日期是真的。
            far = _repot_offset(d, repot, 365)
            if far is not None:
                add("换盆", far, f"{name} · 换盆换土（下一个换盆窗口）",
                    _clean(repot_reason), note=_clean(repot),
                    minutes=KIND_MINUTES["换盆"], milestone=True)

    # ---------------- ④ 除虫 / 病虫害 ----------------
    # plan.pest_warnings 有内容 → 排「检查 + 处理」。
    # 间隔按季度（90 天）一次，避免每天刷一条。
    pest_warnings = plan.get("pest_warnings") or []
    pest_advice = plan.get("pest_advice") or []
    if pest_warnings:
        names = "、".join(str(w.get("name") or "") for w in pest_warnings[:3])
        detail = ""
        if pest_advice:
            first = pest_advice[0]
            steps = _clean_all(first.get("steps"), 3)
            if steps:
                detail = "处理步骤：" + "；".join(steps)
        prevent = _clean_all(pest_advice[0].get("prevent"), 2) if pest_advice else []
        why = _why(f"该品种常见：{names}",
                    ("预防要点：" + "；".join(prevent)) if prevent else "")
        # 每年最多 MAX_PEST_PER_YEAR 次：按 90 天一次铺开
        for idx, off in enumerate(range(3, days + 1, 90)):
            if idx >= MAX_PEST_PER_YEAR:
                break
            add("除虫", off, f"{name} · 病虫害检查与处理",
                _why(why, "按季度巡检一次，早发现早处理"),
                note=detail, minutes=KIND_MINUTES["除虫"])

    # ---------------- ⑤ 喷雾（叶面喷水） ----------------
    # plan.spray=True → 湿度不够，需要叶面喷水。
    if bool(plan.get("spray")):
        adv = str(plan.get("humidity_advice") or "")
        why = _why(_clean(plan.get("humidity_need")), _clean(adv),
                    "叶面喷水提高局部湿度")
        # 喷雾是高频动作，但不该天天刷 → 每 3 天一次
        for off in range(0, days + 1, 3):
            add("喷雾", off, f"{name} · 叶面喷水", why,
                note=str(plan.get("humidity_need") or ""),
                urgent=(off == 0))

    # ---------------- ⑥ 风险巡检（检查） ----------------
    # plan.risks 有「低」级别的品种常见问题 → 每周翻一次叶背/盆土
    risks = plan.get("risks") or []
    trait_risk = next((r for r in risks
                       if str(r.get("level") or "") == "低" and r.get("todo")), None)
    if trait_risk:
        why = _why(_clean(trait_risk.get("title")), _clean(trait_risk.get("why")))
        todo = _clean(trait_risk.get("todo"))
        for off in range(2, days + 1, 7):
            add("检查", off, f"{name} · 病虫害巡检", why, note=todo)

    # ---------------- ⑦ 修剪 ----------------
    # traits 里没有明确的「修剪周期」字段，但生长季观叶/开花类需要定期掐顶。
    # ★ 这里只对**开花类**与**采收类**排修剪（它们掐尖会影响花果），
    #   观叶类不硬塞修剪任务，避免日程里全是噪音。
    if plan.get("is_harvest") or plan.get("is_fruit") or plan.get("category") == "开花":
        extra = _why(_clean(plan.get("stage_focus")), _clean(plan.get("stage_tip")),
                     _clean(plan.get("fruit_tip")))
        if not extra:
            extra = "生长季定期掐尖整形，去掉徒长枝"
        for off in range(7, days + 1, 21):
            add("修剪", off, f"{name} · 修剪整形", extra)

    # ---------------- 排序 & 去重 ----------------
    out.sort(key=lambda x: (x["planned_on"], x["kind"], x["specimen_id"]))

    seen: set[tuple[int, str, str]] = set()
    uniq: list[dict[str, Any]] = []
    for item in out:
        key = (item["specimen_id"], item["kind"], item["planned_on"])
        if key in seen:
            continue
        seen.add(key)
        uniq.append(item)
    return uniq


def _fert_timeline(specimen: dict[str, Any], d: date, days: int,
                   weather: dict[str, Any] | None,
                   first_only: bool = False) -> list[dict[str, Any]]:
    """★ 施肥时间轴 —— **逐月**重算方案，取窗口内每个月的施肥间隔。

    ★ 为什么必须逐月：
        ``compute_plan`` 里「是否生长季」直接决定 ``fert_days``：
          · 冬季 / 低温 / 高温 → ``fert_days = 0``（停肥）
          · 生长季 → ``fert_days = 基准 × 季节系数``
        今天是 12 月（停肥），窗口往后跨到 2~4 月就恢复施肥了。
        只看今天的话，30 天窗口里一条施肥任务都不会有 ——
        用户看到的日历就少了「施肥」这一类。

    ★ 但每一月的方案**仍然是 compute_plan 算的**（只是把「今天」换成那个月），
      所以季节因子、天气因子、停肥判定全都一致，没有第二套逻辑。
    """
    out: list[dict[str, Any]] = []
    last_f = _parse_date(specimen.get("last_fertilized"))

    # 枚举窗口覆盖的每个月
    months: list[date] = []
    cur = d.replace(day=1)
    end = d + timedelta(days=days)
    while cur <= end:
        months.append(cur)
        cur = (cur.replace(day=28) + timedelta(days=4)).replace(day=1)

    # ★ 单条连续链：cursor 记录「上一次该施肥的日子」。
    #   每个月只提供**间隔**（那一个月的 fert_days），但日期是接着上次往下推的。
    #   —— 这样 3 月底施过肥，4 月的第一ferture 就从 3 月底继续推，
    #   不会在月初又「重新起算」一次（那会在 3/31 和 4/01 连着排两条）。
    cursor = last_f
    done = False
    for m in months:
        if done:
            break
        try:
            mp = care.compute_plan(specimen, weather, today=m)
        except Exception:      # noqa: BLE001
            continue
        fd = int(mp.get("fert_days") or 0)
        if fd <= 0:
            # 停肥月 → 什么都不排（停肥本身不是待办）
            # ★ 但 cursor 不动：停肥期间「上次施肥」仍然是停肥前那次。
            continue

        if cursor is None:
            # 从来没施过肥 → 以窗口内第一个生长月的月初为起点
            base = m
            cursor = base - timedelta(days=fd)
        else:
            base = cursor

        # 从 base 往后每 fd 天一次，落在「这个月」内的算这个月的
        k = 1
        while True:
            target = base + timedelta(days=fd * k)
            if target.month != m.month or target.year != m.year:
                break
            offset = (target - d).days
            if offset < 0 or offset > days:
                break
            why = _why(_first_reasons(mp.get("fert_reasons"), 2),
                       f"距上次施肥已 {fd * k} 天")
            out.append({
                "offset": offset,
                "why": why,
                "note": _clean(mp.get("fert_action")),
                "fert_type": _clean(mp.get("fert_type")),
            })
            cursor = target
            k += 1
            if first_only:
                # ★ 只要「恢复施肥的第一天」→ 连外层月份循环一起停。
                #   （只 break 内层 while 的话，外层 for 还会继续往下走，
                #    结果每个生长月都排一条 —— 里程碑就变成一整年的施肥清单了。）
                done = True
                break
    return out


def _repot_offset(d: date, repot: str, days: int) -> int | None:
    """从 ``plan.repot`` 文案里算出「第几天该换盆」。

    文案有两种：
      · 「现在（3 月）就适合换盆」 → 当前窗口 → 排今天
      · 「等 3 月前后再换盆」     → 排到 3 月

    排不进窗口（超出 days）就返回 None（不排）。
    """
    m = re.search(r"(\d{1,2})\s*月", repot or "")
    if not m:
        return None
    month = int(m.group(1))
    if month < 1 or month > 12:
        return None
    now = "现在" in (repot or "")
    if now:
        # 当月窗口 → 排最近的一个可行日（今天或今天之后）
        return 0
    # 目标月份：换盆窗口是「前后」→ 取当月 15 号左右更安全
    year = d.year if month >= d.month else d.year + 1
    try:
        target = date(year, month, 15)
    except ValueError:
        return None
    offset = (target - d).days
    if offset < 0 or offset > days:
        return None
    return offset


def schedule_summary(items: list[dict[str, Any]]) -> dict[str, Any]:
    """给前端预览用的一行统计。"""
    by_kind: dict[str, int] = {}
    for it in items:
        by_kind[it["kind"]] = by_kind.get(it["kind"], 0) + 1
    days: dict[str, int] = {}
    for it in items:
        days[it["planned_on"]] = days.get(it["planned_on"], 0) + 1
    return {
        "total": len(items),
        "by_kind": by_kind,
        "days": len(days),
        "first_on": min(days) if days else "",
        "last_on": max(days) if days else "",
    }
