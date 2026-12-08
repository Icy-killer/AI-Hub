"""出行游玩 · 方案引擎。

**核心：把「人 + 时间窗 + 目标」变成一条能执行的时间线。**

匹配链
------
1. **人员 → 约束**
   - 忌口 → 餐饮品类筛选（不吃辣 → 避开川湘菜馆）
   - 节奏（慢/中/快）→ 一天排几个点
   - 体力上限 → 单日总时长上限
   - 兴趣 → 品类加权
   - 关系组合 → 适合的品类（情侣 / 亲子 / 朋友）
2. **时间窗 → 品类白名单**
   「18:00-22:00」只能出 按摩 / KTV / 酒吧 / 夜宵 / 娱乐 / 餐饮，
   博物馆和早市直接出局。
3. **目标 → 骨架**
   2 日游 = 出发 → 景点 → 午餐 → 景点 → 晚餐 → 入住 → 次日 景点 → 午餐 → 返程
   夜间娱乐 = 晚餐 → 按摩/KTV → 夜宵
4. **出行工具 → 硬约束**
   极氪 7X（市内/近郊，续航 500km）vs 问界 M9（长途，1200km）
   —— 选错车直接否决方案，不是「建议」。
5. **地点库 → 具体场所**
   按品类 + 城市 + 时间窗 + 车程 + 评分排序取。

**为什么规则不用 AI**
-------------------
时间窗匹配是**可验证的布尔逻辑** —— 规则能给出确定答案且可解释。
AI 用来做「方案点评」和「换一批备选」这类需要品味的事。
"""
from __future__ import annotations

import json
import math
import re
from datetime import date, datetime, timedelta
from typing import Any

from hub.modules.travel import knowledge as K
from hub.modules.travel import quality as Q
from hub.modules.travel import store

# ================================================================
# 1. 人员约束
# ================================================================


def companion_constraints(companions: list[dict[str, Any]],
                        child_mode: str = "auto") -> dict[str, Any]:
    """把多个人合并成一组约束。

    合并规则（取最保守的）：
      - 忌口：谁的忌口都算忌口
      - 节奏：取最慢的（有人要慢就得慢）
      - 体力：取最小的
      - 预算：取最高的（要迁就就迁就贵的）
      - 兴趣：求交集优先，不交集就并集
    """
    if not companions:
        return {"pace": "中", "budget": "中", "dietary": [], "interests": [],
                "energy_limit": 0, "relations": [], "names": [],
                "has_child": False, "has_elder": False, "couple": False,
                # ★ 2026-12-04：年龄感知相关字段
                "ages": [], "minors": [], "toddlers": [],
                "forbidden_cats": set(), "has_minor": False, "has_toddler": False,
                # ★ 幼儿专属约束
                "max_hours": 0.0, "day_only": False, "need_nap": False}

    dietary: list[str] = []
    interests: list[str] = []
    relations: list[str] = []
    names: list[str] = []
    pace_rank = {"慢": 0, "中": 1, "快": 2}
    budget_rank = {"实惠": 0, "中": 1, "高档": 2}
    paces = ["中"]
    budgets = ["中"]
    energy = 0.0

    for c in companions:
        names.append(str(c.get("name") or ""))
        rel = str(c.get("relation") or "")
        if rel:
            relations.append(rel)
        d = str(c.get("dietary") or "").strip()
        if d:
            dietary.append(d)
        its = [x.strip() for x in str(c.get("interests") or "").split(",") if x.strip()]
        interests.extend(its)
        paces.append(str(c.get("pace") or "中"))
        budgets.append(str(c.get("budget_level") or "中"))
        e = float(c.get("energy_limit") or 0)
        if e > 0:
            energy = e if energy == 0 else min(energy, e)

    has_child = any("女儿" in r or "儿子" in r or "星宝" in n or "亲子" in r
                    for r, n in zip(relations, names))
    has_elder = any("母亲" in r or "父亲" in r or "长辈" in r for r in relations)
    couple = (len(companions) == 2
              and any(r in ("妻子", "丈夫", "老婆", "老公") for r in relations))

    # ★ 2026-12-04：年龄感知 + 未成年人禁入品类
    #   （用户投诉「带 2 岁女儿去酒吧」—— 只判断 has_child 不够）
    ages = companion_ages(companions)
    forbidden = forbidden_cats_for(ages)
    minors = [a for a in ages if a.get("is_minor")]
    toddlers = [a for a in ages if a.get("is_toddler")]

    # ★ 2026-12-04：幼儿专属约束
    #   带学龄前（<6 岁）→ 行程 ≤ 半天、只安排白天、必须留午睡
    #   child_mode: "auto"（按年龄自动）/ "on"（强制开）/ "off"（强制关）
    mode = str(child_mode or "auto").lower()
    if mode == "on":
        toddlers = toddlers or [{"name": "同行小孩", "age": 3, "is_toddler": True}]
        minors = minors or list(toddlers)
        forbidden = forbidden | TODDLER_FORBIDDEN_CATS
    elif mode == "off":
        toddlers = []
        minors = []
        forbidden = set()
    max_hours = 0.0
    day_only = False
    need_nap = False
    if toddlers:
        need_nap = True
        day_only = True
        # 体力上限优先取同行人里最严的；没有就按学龄前默认 4.5h
        max_hours = min([a.get("age", 99) for a in ages if a.get("is_toddler")]) and \
            max(3.0, 6.0 - min([a.get("age", 99) for a in ages if a.get("is_toddler")]))
        if not energy:
            energy = 4.5

    return {
        "pace": min(paces, key=lambda p: pace_rank.get(p, 1)),
        "budget": max(budgets, key=lambda b: budget_rank.get(b, 1)),
        "dietary": dietary,
        "interests": list(dict.fromkeys(interests)),
        "energy_limit": energy,
        "relations": relations,
        "names": names,
        "has_child": has_child or bool(minors),
        "has_elder": has_elder,
        "couple": couple,
        # ★ 年龄信息
        "ages": ages,
        "minors": minors,
        "toddlers": toddlers,
        "forbidden_cats": forbidden,
        "has_minor": bool(minors),
        "has_toddler": bool(toddlers),
        # ★ 幼儿专属
        "max_hours": max_hours,
        "day_only": day_only,
        "need_nap": need_nap,
        "child_mode": mode,
        # ★ 前端要显示「几岁」→ 同行人卡片上加年龄徽标
        "people": [
            {
                "name": a.get("name"),
                "relation": a.get("relation"),
                "age": a.get("age"),
                "age_text": (f"{int(a['age'])} 岁"
                             if a.get("age") is not None else ""),
                "is_minor": bool(a.get("is_minor")),
                "is_toddler": bool(a.get("is_toddler")),
            }
            for a in ages
        ],
    }


# ================================================================
# ★ 2026-12-04：未成年人安全约束
# ---------------------------------------------------------------
# 用户反馈（真实案例）：
# > 「当我选择了贾煜辰一起，居然推荐我们去酒吧，
# >   两岁不到的小朋友，我带她去酒吧？？？方案极其荒谬。」
#
# 根因：`has_child` 只判断「有没有小孩」，**完全不看年龄**；
#      而且「通用规则」那段会放行任何品类。
#
# 修法：
#   1. 从 notes 里解析出生日期（数据里本来就有：「2024-12-29 生，不足 2 岁」）
#   2. 算出每个人的年龄 → 标 `is_minor`（<18）/ `is_toddler`（<6）
#   3. **硬禁清单**：未成年人 / 学龄前 → 这些品类一律不推
#   4. 有幼儿时，行程长度、时段也要收敛（半天内、不选太吵的地方）
# ================================================================

#: ★ 未成年人 / 学龄前**绝对不推荐**的品类
#:   （酒吧 / 夜店 / KTV 成人场 / 按摩 / 沐足 —— 都不适合小孩）
MINOR_FORBIDDEN_CATS = {
    "酒吧", "夜宵", "按摩", "沐足", "KTV", "娱乐", "夜生活",
}

#: ★ 学龄前（<6 岁）额外排除
TODDLER_FORBIDDEN_CATS = {
    "酒吧", "夜宵", "按摩", "沐足", "KTV", "娱乐", "夜生活",
    "购物", "电竞", "桌游",
}

#: 从 notes 里抠出生日期 → (年, 月, 日)
_BIRTH_RE = re.compile(
    r"((?:19|20)\d{2})\s*[-/年]\s*(\d{1,2})\s*[-/月]\s*(\d{1,2})")


def _parse_birth(notes: str) -> tuple[int, int, int] | None:
    """从 notes 文本里解析出生日期。

    数据里长这样：「星宝｜2024-12-29 生，不足 2 岁」「1992-01-03 生｜…」
    """
    m = _BIRTH_RE.search(str(notes or ""))
    if not m:
        return None
    try:
        return int(m.group(1)), int(m.group(2)), int(m.group(3))
    except ValueError:
        return None


def _age_from_birth(birth: tuple[int, int, int] | None,
                     today: tuple[int, int, int] | None = None) -> float | None:
    """按年-月-日算周岁（含月份差）。"""
    if not birth:
        return None
    y, m, d = birth
    if not today:
        import datetime as _dt
        t = _dt.date.today()
        today = (t.year, t.month, t.day)
    ty, tm, td = today
    age = ty - y
    if (tm, td) < (m, d):
        age -= 1
    return float(age)


def companion_ages(companions: list[dict[str, Any]],
                   today: tuple[int, int, int] | None = None) -> list[dict[str, Any]]:
    """给每个同行人算年龄（从 notes 的出生日期）。"""
    out: list[dict[str, Any]] = []
    for c in companions or []:
        b = _parse_birth(c.get("notes") or "")
        age = _age_from_birth(b, today)
        out.append({
            "id": c.get("id"),
            "name": c.get("name"),
            "relation": c.get("relation"),
            "birth": b,
            "age": age,
            "is_minor": (age is not None and age < 18),
            "is_toddler": (age is not None and age < 6),
        })
    return out


def forbidden_cats_for(ages: list[dict[str, Any]]) -> set[str]:
    """根据在场人员，算出**绝对禁止**的品类。"""
    bad: set[str] = set()
    for a in ages:
        if a.get("is_minor"):
            bad |= MINOR_FORBIDDEN_CATS
        if a.get("is_toddler"):
            bad |= TODDLER_FORBIDDEN_CATS
    return bad




# ================================================================
# ★ 2026-12-04：幼儿时间窗 / 时长收敛
# ================================================================

#: 带学龄前小孩 → 建议的时间窗（避免 18:00 后的夜生活）
TODDLER_DAY_START = 9.0
TODDLER_DAY_END = 17.0

#: 带学龄前小孩 → 建议的午休时段（不安排活动）
TODDLER_NAP_START = 13.0
TODDLER_NAP_END = 15.0


def apply_toddler_window(cons: dict[str, Any], t0: float, t1: float
                         ) -> tuple[float, float, list[str]]:
    """★ 带学龄前小孩时，收敛时间窗。

    返回 ``(start_hour, end_hour, 说明列表)``：
      - 「只白天」→ 结束时间不晚于 17:00
      - 「半天」→ 总时长不超过 5 小时
    """
    notes: list[str] = []
    if not cons.get("has_toddler"):
        return t0, t1, notes

    # ★ 整个窗口**挪进白天**（不是简单截断）——
    #   夜间目标 18:00-22:00 截断会变成 18:00-17:00（反了）或者 18:00-19:00（还在晚上）。
    #   正确做法：把窗口整体平移到白天的可用时段里。
    if t1 > TODDLER_DAY_END or t0 < TODDLER_DAY_START:
        span = min(t1 - t0, TODDLER_DAY_END - TODDLER_DAY_START)
        if span <= 0:
            span = 1.0
        # 优先保持原来的开始点（但不超过 17:00）
        new_t0 = min(t0, TODDLER_DAY_END - span)
        new_t0 = max(new_t0, TODDLER_DAY_START)
        if new_t0 != t0 or new_t0 + span != t1:
            notes.append(
                f"🧸 带学龄前小孩，已把时段挪到白天 "
                f"{int(new_t0)}:00-{int(new_t0 + span)}:00（避免夜生活）")
        t0, t1 = new_t0, new_t0 + span
    if t0 < TODDLER_DAY_START:
        t0 = TODDLER_DAY_START
        notes.append(f"🧸 带学龄前小孩，开始时间不早于 {int(TODDLER_DAY_START)}:00")
    if t1 > TODDLER_DAY_END:
        t1 = TODDLER_DAY_END
        notes.append(f"🧸 带学龄前小孩，结束时间不晚于 {int(TODDLER_DAY_END)}:00")

    cap = float(cons.get("max_hours") or 5.0)
    if (t1 - t0) > cap:
        t1 = t0 + cap
        notes.append(f"🧸 带学龄前小孩，行程压缩到 {cap:g} 小时以内（要留午睡）")

    return t0, t1, notes


def suitable_categories(cons: dict[str, Any]) -> list[str]:
    """根据人员关系，算出适合的品类。"""
    out: list[str] = []
    # ★ 2026-12-04：**未成年人 / 学龄前禁入品类直接排除**
    #   （带 2 岁小孩不能出现酒吧 / 按摩 / 夜宵 / KTV）
    forbidden = cons.get("forbidden_cats") or set()
    for cat in K.CATEGORY_ORDER:
        if cat in forbidden:
            continue
        meta = K.CATEGORIES[cat]
        tags = meta["for"]
        ok = False
        if cons.get("has_child"):
            if "亲子" in tags:
                ok = True
            # 带娃的话「慢」节奏的更适合
            elif cons.get("pace") == "慢" and meta["pace"] in ("慢", "中"):
                ok = True
        if cons.get("has_elder"):
            if meta["pace"] == "慢":
                ok = True
        if cons.get("couple"):
            if any(t in tags for t in ("情侣", "独处")):
                ok = True
        if not ok:
            # 通用规则：兴趣命中 或 通用品类
            for it in cons.get("interests", []):
                it_map = {
                    "自驾": "景点", "美食": "餐饮", "音乐": "KTV",
                    "唱歌": "KTV", "按摩": "按摩", "放松": "按摩",
                    "夜生活": "酒吧", "酒": "酒吧", "购物": "购物",
                    "自然": "景点", "亲子": "亲子", "运动": "运动",
                    "咖啡": "咖啡", "夜宵": "夜宵", "放松": "咖啡",
                    "电竞": "娱乐", "桌游": "娱乐",
                }
                if it_map.get(it) == cat:
                    ok = True
                    break
        if not ok:
            # 没特殊约束时给通用品类
            if not cons.get("has_child") and not cons.get("has_elder") \
                    and not cons.get("couple"):
                ok = True
            elif meta["for"].find("通用") >= 0:
                ok = True
        if ok and cat not in out:
            out.append(cat)
    return out


# ================================================================
# 2. 出行工具选择
# ================================================================


def pick_vehicle(goal: dict[str, Any], cons: dict[str, Any],
                 places: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
    """选车 —— 严格按 IMA 的规则，不猜。

    - 市内 / 近郊 → 极氪 7X
    - 长途 → 问界 M9
    - 短程代步 → 台铃
    """
    vehicles = store.list_vehicles()
    if not vehicles:
        return None
    needs_car = bool(goal.get("needs_car"))
    if not needs_car:
        # 不需要车 → 找非 car 的（台铃/公共交通）
        for v in vehicles:
            if v.get("kind") != "car":
                return v
        return None

    # 估算最远的一站
    max_km = 0.0
    if places:
        max_km = max((float(p.get("distance_km") or 0) for p in places), default=0.0)
    days = int(goal.get("days") or 1)

    # 先按「用途」匹配
    long_trip = days > 1 or max_km > 200
    want = "长途" if long_trip else ("市内/近郊" if max_km <= 150 else "近郊")
    for v in vehicles:
        uf = str(v.get("use_for") or "")
        if want in uf:
            # 还要检查续航够不够
            reach = float(v.get("max_trip_km") or 0)
            if reach and max_km > reach:
                continue
            return v
    # 退而求其次：任何能到得了的车
    for v in vehicles:
        reach = float(v.get("max_trip_km") or 0)
        if not reach or max_km <= reach:
            return v
    return vehicles[0]


# ================================================================
# 3. 地点匹配
# ================================================================


def _place_hours(p: dict[str, Any]) -> tuple[float, float]:
    """地点的营业时段（库里写了就用，没写用品类默认）。"""
    f = float(p.get("open_from") or 0)
    t = float(p.get("open_to") or 0)
    if f == 0 and t == 0:
        return K.hours_for(str(p.get("category") or ""))
    return (f, t)


def _open_in_window(p: dict[str, Any], start: float, end: float) -> bool:
    """地点在 [start, end] 窗口内是否开门。

    规则：营业时段与窗口有 **至少 30 分钟**交集就算开门。
    ★ 营业时段可能跨夜（KTV 14:00→26:00），所以要在
      -24 / 0 / +24 三个平移上分别算交集。
    ★ 单位统一：**start/end 和营业时段都是「小时」**，
      need 也是小时（30 分钟 = 0.5 小时）。之前把分钟当小时比，
      导致交集永远不够。
    """
    f, t = _place_hours(p)
    dur = p.get("duration_min") or K.CATEGORIES.get(
        str(p.get("category") or ""), {}).get("duration", 90)
    need = min(float(dur), 60) / 60.0     # 分钟 → 小时
    for base in (-24.0, 0.0, 24.0):
        pf = f + base
        pt = t + base
        lo = max(pf, start)
        hi = min(pt, end)
        if hi - lo >= need:
            return True
    return False


def _diet_ok(p: dict[str, Any], dietary: list[str]) -> tuple[bool, str]:
    """忌口检查 —— 看地点标签/说明里有没有踩雷。"""
    if not dietary:
        return True, ""
    blob = " ".join(str(p.get(k) or "") for k in
                    ("tags", "note", "name", "category")).lower()
    for d in dietary:
        dlow = d.lower()
        # 「不吃辣」→ 避开 辣/川/湘/麻辣
        if any(x in dlow for x in ("不吃辣", "忌辣", "不吃麻")):
            for bad in ("川菜", "湘菜", "麻辣", "火锅", "辣"):
                if bad in blob:
                    return False, f"和「{d}」冲突（{bad}）"
        if "素食" in dlow:
            if any(x in blob for x in ("牛", "猪", "鸡", "羊", "海鲜", "烧烤")):
                return False, f"和「{d}」冲突"
        if "不吃牛" in dlow or "忌牛" in dlow:
            if "牛" in blob:
                return False, f"和「{d}」冲突"
    return True, ""


def score_place(p: dict[str, Any], cons: dict[str, Any],
                window: tuple[float, float],
                used_ids: set[int], is_meal: bool = False) -> float:
    """给一个地点打分，分高的先排。"""
    score = float(p.get("score") or 0) * 3.0

    # 兴趣命中
    tags = str(p.get("tags") or "")
    for it in cons.get("interests", []):
        if it and it in tags:
            score += 12
    # 节奏匹配
    if str(p.get("best_pace") or "") == cons.get("pace"):
        score += 8
    # 关系匹配
    suitable = str(p.get("suitable_for") or "")
    for rel, tag in (("妻子", "情侣"), ("丈夫", "情侣"), ("女儿", "亲子"),
                     ("儿子", "亲子"), ("母亲", "长辈")):
        if rel in cons.get("relations", []) and tag in suitable:
            score += 10
    # ★ 正餐要挑正经馆子，别拿甜品店当午饭
    if is_meal:
        if any(x in tags for x in ("甜品", "小吃", "下午茶", "糖水")):
            score -= 25
        if any(x in tags for x in ("正餐", "粤菜", "私房菜", "火锅",
                                  "烧鹅", "早茶", "牛肉")):
            score += 18
        # 人均太低撑不起正餐
        if 0 < float(p.get("avg_cost") or 0) < 60:
            score -= 10
    # 车程越短越好
    drive = float(p.get("drive_min") or 0)
    if drive > 0:
        score -= drive / 6.0
        if drive > K.MAX_DRIVE_MIN:
            score -= 40
    # 评分高的优先
    score += float(p.get("score") or 0)
    # 用过的降权
    if p.get("id") in used_ids:
        score -= 50
    # 预算匹配
    cost = float(p.get("avg_cost") or 0)
    if cons.get("budget") == "实惠" and cost > 200:
        score -= 15
    if cons.get("budget") == "高档" and cost < 80:
        score -= 5
    return score


def pick_places(cats: list[str], cons: dict[str, Any],
                window: tuple[float, float], city: str = "佛山",
                limit: int = 12, is_meal: bool = False,
                avoid_food_types: set[str] | None = None) -> list[dict[str, Any]]:
    """从地点库里挑适配的场所。

    ★ 2026-12-06（quality 内核）：
      · 入口过一遍黑名单 —— 「佛山市第一人民医院员工餐厅」这种
        内部食堂不再进候选（用户实锤 bug）。
      · ``avoid_food_types``：餐类轮换 —— 这趟已经吃过「特色饭」，
        下一顿就别再排特色饭（同类型降权而不是硬排除，池子小也能用）。
    """
    out: list[dict[str, Any]] = []
    used: set[int] = set()
    pool_raw = store.list_places(limit=600)
    pool, _dropped = Q.filter_places(pool_raw)
    avoid_ft = {str(x) for x in (avoid_food_types or set())}
    for cat in cats:
        cands = [p for p in pool if str(p.get("category")) == cat]
        if not cands:
            continue
        scored = []
        for p in cands:
            if not _open_in_window(p, window[0], window[1]):
                continue
            ok, why = _diet_ok(p, cons.get("dietary", []))
            if not ok:
                continue
            s = score_place(p, cons, window, used, is_meal)
            # ★ 餐类轮换降权
            if avoid_ft and str(p.get("food_type") or "") in avoid_ft:
                s -= 30
            scored.append((s, p))
        scored.sort(key=lambda x: x[0], reverse=True)
        for _, p in scored[:max(2, limit // max(len(cats), 1))]:
            used.add(int(p["id"]))
            out.append(p)
    return out


# ================================================================
# 4. 时间线生成
# ================================================================


# ================================================================
# ★ 2026-12-04：出行身份（traveler_mode）
# ---------------------------------------------------------------
# 用户原话：「选择顺德北滘 的时候，居然还推荐我住酒店，我家就在附近啊喂……」
# ★ 之前整个模块没有「用户是不是本地人 / 住哪 / 要不要过夜」这个概念，
#   过夜是无条件塞一个酒店 → 本地人被推荐酒店是必然结果。
#
#   local   → 当地人 / 家就在附近：不安排住宿，晚间改成「晚间活动」，
#             行程密度更高（当天多塞点），不留下 11 小时的空档。
#   visitor → 外地来 / 需要过夜：现有行为**完全不变**（默认值，兼容老数据）。
#   lodged  → 住朋友家 / 已订好：不安排住宿，标注「住宿已自行解决」。
# ================================================================
TRAVELER_MODES = ("local", "visitor", "lodged")
DEFAULT_TRAVELER_MODE = "visitor"

TRAVELER_MODE_LABEL = {
    "local": "当地人 / 家就在附近",
    "visitor": "外地来 / 需要过夜",
    "lodged": "住朋友家 / 已订好",
}

#: 这些模式**不安排住宿**
NO_LODGING_MODES = ("local", "lodged")


def normalize_traveler_mode(mode: Any) -> str:
    """把外部传进来的 traveler_mode 规范化成三态之一。"""
    m = str(mode or "").strip().lower()
    if m in TRAVELER_MODES:
        return m
    # 容错：接受一些中文/近义写法
    if m in ("当地人", "本地人", "本地", "local", "home", "nearby"):
        return "local"
    if m in ("住朋友家", "已订好", "lodged", "friend", "booked"):
        return "lodged"
    return DEFAULT_TRAVELER_MODE


def _fmt(h: float) -> str:
    hh = int(h) % 24
    mm = int(round((h - int(h)) * 60))
    if mm == 60:
        hh, mm = (hh + 1) % 24, 0
    return f"{hh:02d}:{mm:02d}"


def _day_label(d: date) -> str:
    wd = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"][d.weekday()]
    return f"{d.month}月{d.day}日 {wd}"


def build_timeline(goal: dict[str, Any], cons: dict[str, Any],
                   vehicle: dict[str, Any] | None,
                   days: int, date_from: str,
                   traveler_mode: str = DEFAULT_TRAVELER_MODE) -> dict[str, Any]:
    """按目标骨架排出时间线。

    ★ ``traveler_mode``：local / visitor / lodged（见 TRAVELER_MODES）。
      · local   → 不插酒店，晚间排「晚间活动」，当天多排 1-2 个点
      · visitor → 与历史行为完全一致
      · lodged  → 不插酒店
    """
    traveler_mode = normalize_traveler_mode(traveler_mode)
    need_lodging = traveler_mode == "visitor"
    start_d = datetime.fromisoformat(date_from).date() if date_from else date.today()
    city = "佛山"
    pace = cons.get("pace", "中")
    slots = K.PACE_SLOTS.get(pace, 4)

    # 时间窗
    t0 = float(goal.get("start_hour") or 8.0)
    t1 = float(goal.get("end_hour") or 22.0)
    if t1 <= t0:
        t1 += 24
    # ★ 2026-12-04：带学龄前小孩 → 收敛时间窗（不排夜生活、总时长封顶）
    t0, t1, _toddler_notes = apply_toddler_window(cons, t0, t1)

    # 目标里的品类 → 实际品类
    # ★ goal['categories'] 有两种形态：
    #   1) 品类名列表（"KTV,餐饮,酒吧"）—— 优先按这个顺序
    #   2) 分组名列表（"play,food"）—— 老数据
    raw_cats = [g.strip() for g in str(goal.get("categories") or "").split(",") if g.strip()]
    allowed = K.categories_for_window(t0, t1)
    suit = suitable_categories(cons)

    if any(c in K.CATEGORIES for c in raw_cats):
        # 形态 1：直接就是品类，按给定顺序
        ordered = [c for c in raw_cats
                   if c in allowed and c in suit and c != "酒店"]
        for c in allowed:
            if c in suit and c not in ordered and c != "酒店":
                ordered.append(c)
    else:
        # 形态 2：分组
        groups = raw_cats
        cat_candidates = [c for c in allowed if c in suit]
        if not cat_candidates:
            cat_candidates = allowed or K.CATEGORY_ORDER
        ordered = []
        for g in groups:
            for c in cat_candidates:
                if K.GROUP_OF.get(c) == g and c not in ordered:
                    ordered.append(c)
        for c in cat_candidates:
            if c not in ordered:
                ordered.append(c)

    timeline: list[dict[str, Any]] = []
    day_items: list[dict[str, Any]] = []
    total_cost = 0.0
    total_drive = 0
    total_km = 0.0
    used_ids: set[int] = set()
    hotel_added = False
    used_titles: set[str] = set()
    # ★ 2026-12-06：餐类轮换 —— 这趟吃过的 food_type，下一顿降权
    used_meal_types: set[str] = set()

    for d in range(days):
        cur = t0 if d == 0 else 9.0
        limit = t1 if d == 0 else 20.0
        if d > 0:
            cur, limit = 9.0, 20.0
        items: list[dict[str, Any]] = []
        # 这一天要排几个点
        n_slots = slots if d == 0 else max(2, slots - 1)
        # ★ 2026-12-04：当地人 → 住得近、当天可以多塞 1-2 个点
        if traveler_mode == "local":
            n_slots += 2
            # ★ 当地人晚上有安排 → 白天**提前收工**，把 18:00 之后留给晚间活动
            #   （原来把 limit 往后延，结果白天一路排到 20:30，
            #     晚间活动没时间落位 → 又变成「没有晚间安排」）
            limit = max(t0 + 1.0, limit - 2.5) if d == 0 else 17.5
        # 每天至少一顿饭
        meal_done = False

        while len(items) < n_slots and cur < limit:
            # 找下一个合适的品类
            want = None
            for c in ordered:
                if c in ("酒店",):
                    continue
                if c in ("餐饮", "夜宵") and meal_done:
                    continue
                if not _slot_open(c, cur):
                    continue
                # ★ 晚上刚开始，先吃饭再玩 —— 夜宵类不能当第一站
                if c == "夜宵" and not meal_done:
                    continue
                want = c
                break
            if want is None:
                # 没有合适的了 → 看看是不是该吃饭
                if not meal_done and _slot_open("餐饮", cur):
                    want = "餐饮"
                else:
                    break
            if want in ("餐饮", "夜宵"):
                meal_done = True

            places = pick_places([want], cons, (cur, min(cur + 3, limit)),
                                  city, limit=6,
                                  is_meal=(want in ("餐饮", "夜宵")),
                                  avoid_food_types=used_meal_types)
            # ★ 同一趟行程里同一个地方不重复出现（第二天也换新的）
            places = [p for p in places
                      if int(p["id"]) not in used_ids
                      and str(p.get("name") or "") not in used_titles]
            if not places:
                # 这个品类没库 → 跳过，继续找下一个
                ordered = [c for c in ordered if c != want] or ordered
                if not ordered:
                    break
                continue
            p = places[0]
            meta = K.CATEGORIES.get(want, {})
            dur = int(p.get("duration_min") or meta.get("duration", 90))
            drive = int(p.get("drive_min") or 0)
            cost = float(p.get("avg_cost") or meta.get("cost", 100)) * max(1, len(cons))
            start_at = cur + (drive / 60.0 if drive else 0)
            items.append({
                "seq": len(items) + 1,
                "day": d + 1,
                "day_label": _day_label(start_d + timedelta(days=d)),
                "place_id": p.get("id"),
                "title": p.get("name"),
                "category": want,
                "icon": meta.get("icon", ""),
                "start_at": _fmt(start_at),
                "end_at": _fmt(start_at + dur / 60.0),
                "duration_min": dur,
                "drive_min": drive,
                "distance_km": float(p.get("distance_km") or 0),
                "cost": round(cost, 2),
                "score": float(p.get("score") or 0),
                "address": p.get("address", ""),
                "district": p.get("district", ""),
                "why": _why_for(p, want, cons, meta),
                "booking_needed": bool(p.get("booking_needed")),
            })
            used_ids.add(int(p["id"]))
            used_titles.add(str(p.get("name") or ""))
            if want in ("餐饮", "夜宵"):
                _ft = str(p.get("food_type") or "")
                if _ft:
                    used_meal_types.add(_ft)
            total_cost += cost
            total_drive += drive
            total_km += float(p.get("distance_km") or 0)
            cur = start_at + dur / 60.0 + (drive / 60.0)

            # 中途加个饭
            if not meal_done and cur > 11.5 and cur < 14.0:
                mplaces = pick_places(["餐饮"], cons, (cur, cur + 2), city, limit=4,
                                  is_meal=True, avoid_food_types=used_meal_types)
                mplaces = [x for x in mplaces
                           if int(x["id"]) not in used_ids
                           and str(x.get("name") or "") not in used_titles]
                if mplaces:
                    mp = mplaces[0]
                    mmeta = K.CATEGORIES["餐饮"]
                    mcost = float(mp.get("avg_cost") or mmeta["cost"]) * max(1, len(cons))
                    items.append({
                        "seq": len(items) + 1, "day": d + 1,
                        "day_label": _day_label(start_d + timedelta(days=d)),
                        "place_id": mp.get("id"), "title": mp.get("name"),
                        "category": "餐饮", "icon": mmeta["icon"],
                        "start_at": _fmt(cur), "end_at": _fmt(cur + 1.5),
                        "duration_min": 90, "drive_min": int(mp.get("drive_min") or 0),
                        "distance_km": float(mp.get("distance_km") or 0),
                        "cost": round(mcost, 2), "score": float(mp.get("score") or 0),
                        "address": mp.get("address", ""), "district": mp.get("district", ""),
                        "why": _why_for(mp, "餐饮", cons, mmeta),
                        "booking_needed": bool(mp.get("booking_needed")),
                    })
                    used_ids.add(int(mp["id"]))
                    used_titles.add(str(mp.get("name") or ""))
                    _ftm = str(mp.get("food_type") or "")
                    if _ftm:
                        used_meal_types.add(_ftm)
                    total_cost += mcost
                    total_drive += int(mp.get("drive_min") or 0)
                    total_km += float(mp.get("distance_km") or 0)
                    cur += 1.5
                    meal_done = True
            elif not meal_done and cur >= 17.5:
                mplaces = pick_places(["餐饮"], cons, (cur, min(cur + 2, limit)), city,
                                  limit=4, is_meal=True,
                                  avoid_food_types=used_meal_types)
                mplaces = [x for x in mplaces
                           if int(x["id"]) not in used_ids
                           and str(x.get("name") or "") not in used_titles]
                if mplaces:
                    mp = mplaces[0]
                    mmeta = K.CATEGORIES["餐饮"]
                    mcost = float(mp.get("avg_cost") or mmeta["cost"]) * max(1, len(cons))
                    items.append({
                        "seq": len(items) + 1, "day": d + 1,
                        "day_label": _day_label(start_d + timedelta(days=d)),
                        "place_id": mp.get("id"), "title": mp.get("name"),
                        "category": "餐饮", "icon": mmeta["icon"],
                        "start_at": _fmt(cur), "end_at": _fmt(cur + 1.5),
                        "duration_min": 90, "drive_min": int(mp.get("drive_min") or 0),
                        "distance_km": float(mp.get("distance_km") or 0),
                        "cost": round(mcost, 2), "score": float(mp.get("score") or 0),
                        "address": mp.get("address", ""), "district": mp.get("district", ""),
                        "why": _why_for(mp, "餐饮", cons, mmeta),
                        "booking_needed": bool(mp.get("booking_needed")),
                    })
                    used_ids.add(int(mp["id"]))
                    used_titles.add(str(mp.get("name") or ""))
                    _ftm = str(mp.get("food_type") or "")
                    if _ftm:
                        used_meal_types.add(_ftm)
                    total_cost += mcost
                    total_drive += int(mp.get("drive_min") or 0)
                    total_km += float(mp.get("distance_km") or 0)
                    cur += 1.5
                    meal_done = True

        # ★ 过夜 / 住宿
        # ------------------------------------------------------------
        # ★ 2026-12-04：按 traveler_mode 分支（见 TRAVELER_MODES）
        #   · visitor → 现有行为：过夜塞一个酒店（唯一会插酒店的分支）
        #   · local   → 不插酒店；晚间改成「晚间活动」，不留 11 小时空档
        #   · lodged  → 不插酒店（住宿已自行解决）
        if d < days - 1 and not hotel_added:
            if need_lodging:
                hplaces = pick_places(["酒店"], cons, (t0, t1), city, limit=4)
                if hplaces:
                    hp = hplaces[0]
                    hmeta = K.CATEGORIES["酒店"]
                    hcost = float(hp.get("avg_cost") or hmeta["cost"])
                    items.append({
                        "seq": len(items) + 1, "day": d + 1,
                        "day_label": _day_label(start_d + timedelta(days=d)),
                        "place_id": hp.get("id"), "title": hp.get("name"),
                        "category": "酒店", "icon": hmeta["icon"],
                        "start_at": _fmt(max(cur, 20.0)),
                        "end_at": _fmt(max(cur, 20.0) + 11),
                        "duration_min": 660, "drive_min": int(hp.get("drive_min") or 0),
                        "distance_km": float(hp.get("distance_km") or 0),
                        "cost": round(hcost, 2), "score": float(hp.get("score") or 0),
                        "address": hp.get("address", ""), "district": hp.get("district", ""),
                        "why": _hotel_why(hp, items),
                        "booking_needed": True,
                    })
                    total_cost += hcost
                    hotel_added = True
            elif traveler_mode == "local":
                # ★ 当地人：晚上不回家住酒店，而是继续玩 → 排「晚间活动」
                # ★ 晚间活动用**独立的晚间窗口**（18:30 → 当天 end_hour+1），
                #   不受白天提前收工后的 limit 影响。
                # ★ 起点用「最后一站的结束时间」而不是运行中的 cur ——
                #   cur 包含了回程车程，会把起点推到 20:30 之后，
                #   结果晚间活动又排不进去（实测踩过）。
                _ev_start = 18.5
                if items:
                    _last_end = items[-1].get("end_at")
                    try:
                        _eh, _em = str(_last_end or "").split(":")
                        _ev_start = float(_eh) + float(_em) / 60.0
                    except Exception:       # noqa: BLE001
                        _ev_start = 18.5
                    # 最后一站结束太晚（超过 21 点）就别硬排了
                    if _ev_start > 21.0:
                        _ev_start = 21.0
                _ev_limit = (t1 + 1.0) if d == 0 else 22.0
                if _ev_limit <= _ev_start + 0.5:
                    _ev_limit = _ev_start + 2.5
                _ev = _evening_items(
                    d + 1, start_d, cons, city, _ev_start, _ev_limit,
                    used_ids, used_titles, timeline)
                items.extend(_ev)
                # ★ 只累加**本次新增**的（否则多天会重复计数）
                for _it in _ev:
                    total_cost += float(_it.get("cost") or 0)
                    total_drive += int(_it.get("drive_min") or 0)
                    total_km += float(_it.get("distance_km") or 0)

        day_items.extend(items)

    timeline = day_items
    # 统一重排 seq（晚间活动是后追加的，序号会乱）
    for i, it in enumerate(timeline):
        it["seq"] = i + 1
    return {
        "timeline": timeline,
        "total_cost": round(total_cost, 2),
        "total_drive_min": total_drive,
        "total_drive_km": round(total_km, 1),
        "vehicle": (vehicle or {}).get("name", ""),
        "days": days,
        "traveler_mode": traveler_mode,
    }


def _evening_items(day_no: int, start_d: date, cons: dict[str, Any],
                    city: str, cur: float, limit: float,
                    used_ids: set[int], used_titles: set[str],
                    timeline: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """★ 当地人模式的「晚间活动」—— 替代原本 11 小时的过夜空档。

    用户住附近，晚上照样有安排（夜宵 / 沐足 / 散步 / 咖啡…），
    而不是给行程留一段 20:00→次日 07:00 的空白。
    """
    out: list[dict[str, Any]] = []
    # 晚上能玩的品类：夜宵 / 酒吧 / 咖啡 / 沐足 / 按摩 / 娱乐 …
    night_cats = [c for c in ("夜宵", "酒吧", "咖啡", "沐足", "按摩",
                              "娱乐", "购物")
                  if c in K.CATEGORIES]
    if not night_cats:
        return out
    t = max(cur, 18.5)
    # 最多排 2 站晚间活动，别把晚上排满
    for _ in range(2):
        if t >= limit - 0.5:
            break
        placed = False
        for cat in night_cats:
            if not _slot_open(cat, t):
                continue
            places = pick_places([cat], cons, (t, min(t + 2.5, limit)),
                                  city, limit=6,
                                  is_meal=(cat == "夜宵"))
            places = [p for p in places
                      if int(p["id"]) not in used_ids
                      and str(p.get("name") or "") not in used_titles]
            if not places:
                continue
            p = places[0]
            meta = K.CATEGORIES.get(cat, {})
            dur = float(p.get("duration_min") or meta.get("duration") or 90)
            cost = float(p.get("avg_cost") or meta.get("cost") or 0)
            out.append({
                "seq": 0, "day": day_no,
                "day_label": _day_label(start_d + timedelta(days=day_no - 1)),
                "place_id": p.get("id"), "title": p.get("name"),
                "category": "晚间活动", "icon": meta.get("icon", ""),
                "start_at": _fmt(t), "end_at": _fmt(t + dur / 60.0),
                "duration_min": int(dur), "drive_min": int(p.get("drive_min") or 0),
                "distance_km": float(p.get("distance_km") or 0),
                "cost": round(cost, 2), "score": float(p.get("score") or 0),
                "address": p.get("address", ""), "district": p.get("district", ""),
                "why": ("当地人模式：住得近，晚上不用赶酒店，"
                        + _why_for(p, cat, cons, meta)),
                "booking_needed": bool(p.get("booking_needed")),
            })
            used_ids.add(int(p["id"]))
            used_titles.add(str(p.get("name") or ""))
            t += dur / 60.0 + float(p.get("drive_min") or 0) / 60.0
            placed = True
            break
        if not placed:
            break
    # seq 由 build_timeline 结尾统一重排，这里先占位
    for it in out:
        it["seq"] = 0
    return out


def _hotel_why(hp: dict[str, Any], prior_items: list[dict[str, Any]]) -> str:
    """★ 2026-12-04：酒店的 why 必须**跟实际地点挂钩**。

    之前是硬编码的「过夜落脚点。选山顶民宿方向（你们偏好约 500/晚）。」
    —— 跟真实酒店名/地址/距离完全无关，说了等于没说。

    现在按真实信息生成：
      · 离当天最后一个点多远 / 车程多久
      · 酒店真实地址、评分、人均价
    """
    name = str(hp.get("name") or "这家酒店")
    bits: list[str] = []

    # ① 跟当天最后一站的关系（位置贴合）
    last = None
    for it in reversed(prior_items or []):
        if str(it.get("category") or "") not in ("酒店", "晚间活动"):
            last = it
            break
    if last:
        lname = str(last.get("title") or "最后一站")
        ldrive = int(last.get("drive_min") or 0)
        ldist = float(last.get("distance_km") or 0)
        if ldrive:
            bits.append("离「%s」车程 %d 分钟" % (lname, ldrive))
        elif ldist:
            bits.append("离「%s」约 %.1f 公里" % (lname, ldist))
        else:
            bits.append("就在「%s」附近" % lname)

    # ② 酒店自身信息
    addr = str(hp.get("address") or "").strip()
    if addr:
        bits.append("地址 %s" % addr)
    score = float(hp.get("score") or 0)
    if score >= 4.0:
        bits.append("评分 %.1f" % score)
    cost = float(hp.get("avg_cost") or 0)
    if cost:
        bits.append("约 %.0f 元/晚" % cost)

    if not bits:
        bits.append("过夜落脚点")
    return "%s｜%s" % (name, " · ".join(bits[:4]))


def _slot_open(cat: str, hour: float) -> bool:
    """这个品类在某个钟点开不开。"""
    f, t = K.hours_for(cat)
    h = hour % 24
    for base in (0.0, 24.0):
        pf, pt = f + base, t + base
        if pf <= h < pt:
            return True
    return False


def _why_for(p: dict[str, Any], cat: str, cons: dict[str, Any],
             meta: dict[str, Any]) -> str:
    """为什么安排这一站 —— 逐条对上人员偏好。"""
    bits: list[str] = []
    tags = str(p.get("tags") or "")
    for it in cons.get("interests", []):
        if it and it in tags:
            bits.append(f"命中「{it}」")
    suitable = str(p.get("suitable_for") or "")
    if cons.get("couple") and "情侣" in suitable:
        bits.append("适合两个人")
    if cons.get("has_child") and "亲子" in suitable:
        bits.append("适合带孩子")
    if cons.get("has_elder") and "长辈" in suitable:
        bits.append("长辈也坐得住")
    if cons.get("pace") == "慢" and meta.get("pace") == "慢":
        bits.append("节奏慢，不赶")
    if float(p.get("drive_min") or 0) <= 20:
        bits.append(f"车程只要 {int(float(p.get('drive_min') or 0))} 分钟")
    if float(p.get("score") or 0) >= 4.5:
        bits.append(f"评分 {p.get('score')}")
    if not bits:
        bits.append(meta.get("desc", "").split("。")[0])
    return " · ".join(bits[:3])


# ================================================================
# 5. 对外主入口
# ================================================================


def generate_plan(companion_ids: list[int], goal_id: int,
                  date_from: str = "", city: str = "佛山",
                  save: bool = True,
                  child_mode: str = "auto",
                  traveler_mode: str = DEFAULT_TRAVELER_MODE) -> dict[str, Any]:
    """★ 主入口：选人 + 选目标 → 出方案。

    ``traveler_mode``：``local`` / ``visitor`` / ``lodged``（默认 visitor）。
    """
    traveler_mode = normalize_traveler_mode(traveler_mode)
    goal = store.get_goal(goal_id)
    if not goal:
        raise ValueError("找不到这个目标")

    comps: list[dict[str, Any]] = []
    for cid in companion_ids:
        c = store.get_companion(int(cid))
        if c:
            comps.append(c)
    if not comps:
        raise ValueError("至少要选一个人")

    cons = companion_constraints(comps, child_mode=child_mode)
    days = int(goal.get("days") or 1)

    # 先粗选一批点，用来定车
    rough = pick_places([c for c in K.CATEGORY_ORDER
                          if K.GROUP_OF.get(c) in str(goal.get("categories") or "")],
                         cons, (float(goal.get("start_hour") or 8),
                                float(goal.get("end_hour") or 22)),
                         city, limit=20)
    vehicle = pick_vehicle(goal, cons, rough)

    if not date_from:
        date_from = date.today().isoformat()
        # 周末目标 → 默认下周六
        if "周末" in str(goal.get("name") or ""):
            d = date.today()
            days_ahead = (5 - d.weekday()) % 7 or 7
            date_from = (d + timedelta(days=days_ahead)).isoformat()

    built = build_timeline(goal, cons, vehicle, days, date_from,
                           traveler_mode=traveler_mode)

    names = "、".join(str(c.get("name")) for c in comps)
    title = f"{goal.get('name')} · {names}"
    summary = _summary(goal, cons, vehicle, built, traveler_mode)

    result = {
        "ok": True,
        "title": title,
        "goal": goal,
        "companions": comps,
        "constraints": cons,
        "vehicle": vehicle,
        "timeline": built["timeline"],
        "total_cost": built["total_cost"],
        "total_drive_min": built["total_drive_min"],
        "total_drive_km": built["total_drive_km"],
        "summary": summary,
        "date_from": date_from,
        "days": days,
        "traveler_mode": traveler_mode,
        "traveler_mode_label": TRAVELER_MODE_LABEL.get(traveler_mode, ""),
        "lodging_note": _lodging_note(traveler_mode),
        "warnings": _warnings(goal, cons, vehicle, built),
    }

    if save:
        plan_id = store.create_plan({
            "title": title,
            "goal_id": goal_id,
            "date_from": date_from,
            "date_to": (datetime.fromisoformat(date_from).date()
                        + timedelta(days=days - 1)).isoformat(),
            "companions": ",".join(str(c.get("name")) for c in comps),
            "vehicle_id": (vehicle or {}).get("id"),
            "timeline": built["timeline"],
            "total_cost": built["total_cost"],
            "total_drive_km": built["total_drive_km"],
            "total_drive_min": built["total_drive_min"],
            "summary": summary,
            "status": "draft",
        })
        for it in built["timeline"]:
            store.add_plan_item(plan_id, it)
        result["plan_id"] = plan_id
    return result


def _lodging_note(traveler_mode: str) -> str:
    """住宿安排说明（直接给用户看的一句话）。"""
    mode = normalize_traveler_mode(traveler_mode)
    if mode == "local":
        return "按当地人模式编排，不安排住宿（住得近，直接回家休息）。"
    if mode == "lodged":
        return "住宿已自行解决（住朋友家 / 已订好），本方案不安排酒店。"
    return ""


def _summary(goal: dict[str, Any], cons: dict[str, Any],
             vehicle: dict[str, Any] | None, built: dict[str, Any],
             traveler_mode: str = DEFAULT_TRAVELER_MODE) -> str:
    who = "、".join(cons.get("names", []))
    vname = (vehicle or {}).get("name") or "不需开车"
    cats = []
    for it in built["timeline"]:
        if it["category"] not in cats:
            cats.append(it["category"])
    note = _lodging_note(traveler_mode)
    tail = ("｜" + note) if note else ""
    return (f"{goal.get('name')}｜{who}｜{vname}｜"
            f"{len(built['timeline'])} 个安排｜"
            f"约 {built['total_drive_min']} 分钟车程｜"
            f"人均预算约 {built['total_cost'] / max(len(cons.get('names') or [1]), 1):,.0f} 元｜"
            f"品类：{'、'.join(cats)}{tail}")


def _warnings(goal: dict[str, Any], cons: dict[str, Any],
              vehicle: dict[str, Any] | None, built: dict[str, Any]) -> list[str]:
    """方案的注意事项 —— 主动提醒，别等踩坑。"""
    out: list[str] = []
    if vehicle and goal.get("needs_car"):
        reach = float(vehicle.get("max_trip_km") or 0)
        far = float(built.get("total_drive_km") or 0)
        if reach and far > reach:
            out.append(f"⚠️ 总里程 {far:.0f}km 超出 {vehicle.get('name')} 的建议单程 {reach:.0f}km")
        if not vehicle.get("seats") or int(vehicle.get("seats")) < len(cons.get("names") or []):
            out.append(f"⚠️ {vehicle.get('name')} 只有 {vehicle.get('seats')} 座，"
                       f"同行 {len(cons.get('names') or [])} 人可能坐不下")
    if cons.get("energy_limit") and built["timeline"]:
        total_h = sum(int(i.get("duration_min") or 0) for i in built["timeline"]) / 60
        if total_h > float(cons["energy_limit"]):
            out.append(f"⚠️ 安排总时长 {total_h:.1f}h 超过体力上限 {cons['energy_limit']}h")
    if cons.get("dietary"):
        out.append(f"🍽️ 已避开忌口：{'、'.join(cons['dietary'])}")
    if cons.get("has_child"):
        out.append("🧸 带娃：已排午休与亲子项目")
    # ★ 2026-12-04：把「为什么这样安排」明确告诉用户
    if cons.get("forbidden_cats"):
        names = "、".join(sorted(cons["forbidden_cats"]))
        who = "、".join([a["name"] for a in (cons.get("toddlers") or [])]) or "同行小孩"
        out.append(f"🚫 已为 {who} 排除不适合的场所类型：{names}")
    if cons.get("day_only"):
        who = "、".join([a["name"] for a in (cons.get("toddlers") or [])]) or "同行小孩"
        out.append(f"☀️ 已为 {who} 把行程安排在白天（9:00-17:00），不排夜生活")
    if cons.get("max_hours"):
        out.append(f"⏱️ 行程控制在 {cons['max_hours']:g} 小时内，留出午睡时间")
    if not built["timeline"]:
        out.append("⚠️ 地点库里没有匹配的场所 —— 先去「地点库」补充或爬取")
    # ★ 2026-12-04：住宿状态明确告诉用户
    _tm = normalize_traveler_mode(built.get("traveler_mode")
                                  or DEFAULT_TRAVELER_MODE)
    if _tm == "local":
        out.append("🏠 按当地人模式编排，不安排住宿（住得近，直接回家休息）")
    elif _tm == "lodged":
        out.append("🏠 住宿已自行解决（住朋友家 / 已订好），不安排酒店")
    for it in built["timeline"]:
        if it.get("booking_needed"):
            out.append(f"📌 「{it['title']}」建议提前订位")
    return out


# ================================================================
# 6. 备选（换一批）
# ================================================================


def alternatives(goal_id: int, companion_ids: list[int],
                 exclude: list[int] | None = None,
                 limit: int = 8) -> list[dict[str, Any]]:
    """给这个目标再找几个备选场所。"""
    goal = store.get_goal(goal_id)
    if not goal:
        return []
    comps = [store.get_companion(int(c)) for c in companion_ids]
    comps = [c for c in comps if c]
    cons = companion_constraints(comps)
    groups = [g.strip() for g in str(goal.get("categories") or "").split(",") if g.strip()]
    cats = [c for c in K.CATEGORY_ORDER if K.GROUP_OF.get(c) in groups]
    if not cats:
        cats = K.CATEGORY_ORDER
    win = (float(goal.get("start_hour") or 8), float(goal.get("end_hour") or 22))
    picks = pick_places(cats, cons, win, "佛山", limit=limit * 2)
    ex = set(exclude or [])
    out = []
    for p in picks:
        if int(p["id"]) in ex:
            continue
        meta = K.CATEGORIES.get(str(p.get("category")), {})
        out.append({
            "id": p["id"], "name": p["name"], "category": p.get("category"),
            "icon": meta.get("icon", ""), "avg_cost": p.get("avg_cost"),
            "score": p.get("score"), "address": p.get("address", ""),
            "district": p.get("district", ""),
            "drive_min": p.get("drive_min"), "distance_km": p.get("distance_km"),
            "why": _why_for(p, str(p.get("category")), cons, meta),
        })
        if len(out) >= limit:
            break
    return out
