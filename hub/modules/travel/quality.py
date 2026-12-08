"""出行游玩 · 方案质量内核（2026-12-06）。

**用户原话（需求真源）**：
> 「出行游玩现在还是有 BUG，比如我刚刚出的方案，居然让我去
>   佛山市第一人民医院员工餐厅？？？然后反复让我去大门公饭店吃饭，
>   说明整个方案的连贯性、逻辑性非常差」

两个实锤 bug：
1. **内部食堂混进推荐** —— 「佛山市第一人民医院员工餐厅」是百度地图
   搜「餐厅」时召回的 POI（source=baidu_map, category=其他），
   检索/候选清单没有质量过滤，AI 拿到什么就推什么。
2. **同一家店反复出现** —— 「大门公饭店·传统顺德菜」在多天行程里重复。
   report_v2._postprocess 只做**同一天内**的同地点合并，跨天不去重。

本模块提供三层防线：
  A. **入口过滤**（filter_places）—— 候选清单进 prompt 之前就剔掉黑名单；
  B. **提示词规则**（report_v2.REPORT_SYSTEM 里写明）—— 让 AI 也知道；
  C. **生成后校验 pass**（validate_report + repair_report）——
     查重、查黑名单、查餐类多样性、查地理离散度，不合格就修补。

★ 诚实性：校验结果写进 ``data["quality"]``，前端/报告可以展示
  「修了几处、剔了哪些」—— 不假装 AI 一次就对。
"""
from __future__ import annotations

import math
import re
from typing import Any

# ================================================================
# 1. 黑名单（内部食堂 / 员工餐厅 / 机构饭堂）
# ================================================================
#: 名称命中即剔除的正则（不区分大小写）。
#: ★ 注意别误伤：「大排档」「饭店」「酒楼」都是正常业态；
#:   「大门公饭店」的问题不是黑名单而是跨天重复。
BLACKLIST_PATTERNS: list[str] = [
    r"员工餐厅", r"职工食堂", r"员工食堂", r"内部食堂", r"内部餐厅",
    r"机关食堂", r"单位食堂", r"医院餐厅", r"大学食堂", r"学院食堂",
    r"学校食堂", r"食堂$", r"饭堂$",          # 「XX饭堂」多为机构/厂区
    r"职工饭堂", r"员工饭堂", r"接待餐厅",     # 内部接待性质
]

_BLACKLIST_RE = re.compile(
    "|".join(f"(?:{p})" for p in BLACKLIST_PATTERNS), re.IGNORECASE)


def blacklist_reason(name: str, tags: str = "", note: str = "") -> str:
    """名称/标签命中黑名单 → 返回原因串；没命中 → 空串。"""
    hay = f"{name} {tags}"
    m = _BLACKLIST_RE.search(hay)
    if m:
        return f"内部食堂类（命中「{m.group(0)}」）"
    # ★ 地址里带「大学/学院/医院/政府」+ 名字像食堂的，也拦一道
    low = str(name or "")
    if re.search(r"(大学|学院|中学|小学|医院|政府|机关|大厦|公司|集团)", low) \
            and re.search(r"(餐厅|饭堂|食堂|饮食部|餐部)$", low):
        return "机构附属餐厅"
    return ""


def is_blacklisted(name: str, tags: str = "", note: str = "") -> bool:
    return bool(blacklist_reason(name, tags, note))


# ================================================================
# 2. 美食子类（food_type）—— 小吃/海鲜/漂亮饭/特色饭/早餐/夜宵…
# ================================================================
#: 规范子类顺序（方案生成时按这个轮着来，别全是同一种）
FOOD_TYPES: list[str] = ["特色饭", "小吃", "海鲜", "漂亮饭",
                         "早餐", "夜宵", "火锅", "咖啡甜品"]

#: 关键词 → food_type（给老数据回填 + 种子数据兜底用）。
#: ★ 顺序即优先级：先匹配到的赢。
FOOD_TYPE_KEYWORDS: list[tuple[str, str]] = [
    ("海鲜", "海鲜"), ("鱼生", "海鲜"), ("镬气粥", "海鲜"),
    ("早茶", "早餐"), ("点心", "早餐"), ("肠粉", "早餐"), ("粥", "早餐"),
    ("夜宵", "夜宵"), ("大排档", "夜宵"), ("烧烤", "夜宵"), ("夜市", "夜宵"),
    ("糖水", "咖啡甜品"), ("甜品", "咖啡甜品"), ("咖啡", "咖啡甜品"),
    ("下午茶", "咖啡甜品"), ("烘焙", "咖啡甜品"),
    ("火锅", "火锅"), ("打边炉", "火锅"), ("牛肉火锅", "火锅"),
    ("小吃", "小吃"), ("粉", "小吃"), ("面", "小吃"), ("云吞", "小吃"),
    ("烧腊", "小吃"), ("煲仔饭", "小吃"), ("肠", "小吃"),
    ("网红", "漂亮饭"), ("拍照", "漂亮饭"), ("花园餐厅", "漂亮饭"),
    ("私房菜", "特色饭"), ("顺德菜", "特色饭"), ("粤菜", "特色饭"),
    ("烧鹅", "特色饭"), ("酒楼", "特色饭"), ("饭店", "特色饭"),
    ("餐厅", "特色饭"), ("酒家", "特色饭"),
]


def guess_food_type(name: str, tags: str = "", category: str = "") -> str:
    """名称+标签 → 美食子类（非餐饮类返回空串）。"""
    cat = str(category or "")
    if cat and cat not in ("餐饮", "夜宵", "咖啡", "其他"):
        # 景点/KTV/按摩之类 —— 只有名字里明显是吃的才给分类
        pass
    hay = f"{name} {tags}"
    for kw, ft in FOOD_TYPE_KEYWORDS:
        if kw in hay:
            return ft
    if cat in ("餐饮",):
        return "特色饭"
    if cat == "夜宵":
        return "夜宵"
    if cat == "咖啡":
        return "咖啡甜品"
    return ""


# ================================================================
# 3. 入口过滤：候选清单质量过滤
# ================================================================
def filter_places(places: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """候选清单 → (过滤后, 剔除数)。

    ★ 在 report_v2.collect_places / engine.pick_places 的入口调用：
      黑名单（员工餐厅/食堂）+ 空名 + 明显噪声。
    """
    out: list[dict[str, Any]] = []
    dropped = 0
    seen: set[str] = set()
    for p in places or []:
        name = str(p.get("name") or "").strip()
        if not name or len(name) < 2:
            dropped += 1
            continue
        key = re.sub(r"[\s·・]+", "", name).lower()
        if key in seen:
            dropped += 1
            continue
        seen.add(key)
        tags = str(p.get("tags") or p.get("osm_value") or "")
        if blacklist_reason(name, tags):
            dropped += 1
            continue
        out.append(p)
    return out, dropped


# ================================================================
# 4. 生成后校验 pass
# ================================================================
def _norm_name(s: str) -> str:
    """店名归一化（去空格/间隔号/分店后缀差异做宽松比较）。"""
    n = re.sub(r"[\s·・\-—_]+", "", str(s or ""))
    return n.lower()


def _hhmm_to_h(s: Any) -> float:
    t = str(s or "")
    m = re.match(r"(\d{1,2}):(\d{2})", t)
    if not m:
        return -1.0
    return int(m.group(1)) + int(m.group(2)) / 60.0


def _haversine(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = (math.sin(dp / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2)
    return r * 2 * math.asin(math.sqrt(a))


#: 单日地理离散度告警阈值（km）—— 超过说明一天在横跳
GEO_SPREAD_KM = 18.0


def validate_report(data: dict[str, Any]) -> dict[str, Any]:
    """对生成完的报告跑一遍质量校验，返回问题清单（只查不修）。

    检查项：
      · blacklist   —— 时间线里出现员工餐厅/食堂类
      · dup_cross   —— 同一地点跨天重复
      · meal_type   —— 多餐同 food_type（全是特色饭之类）
      · geo_spread  —— 单日地点离散度过大（有坐标才查）
      · not_in_list —— 地点不在候选清单里（模型编的嫌疑）
    """
    coord: dict[str, tuple[float, float]] = {}
    ftype: dict[str, str] = {}
    for p in (data.get("places") or []):
        nm = _norm_name(p.get("name"))
        try:
            la, ln = float(p.get("lat") or 0), float(p.get("lng") or 0)
        except (TypeError, ValueError):
            la = ln = 0.0
        if la and ln:
            coord[nm] = (la, ln)
        ft = str(p.get("food_type") or "")
        if ft:
            ftype[nm] = ft

    issues: list[dict[str, Any]] = []
    seen_names: dict[str, tuple[int, int]] = {}   # norm -> (day_idx, item_idx)
    meal_types: list[tuple[int, str]] = []        # (day_idx, food_type)

    for di, dy in enumerate(data.get("days") or []):
        pts: list[tuple[float, float]] = []
        for ii, it in enumerate(dy.get("timeline") or []):
            raw = str(it.get("place") or it.get("title") or "")
            nm = _norm_name(raw)
            if not nm:
                continue
            # ① 黑名单
            reason = blacklist_reason(raw, str(it.get("tags") or ""))
            if reason:
                issues.append({"kind": "blacklist", "day": di + 1,
                               "place": raw, "detail": reason})
            # ② 跨天重复
            if nm in seen_names:
                pd_, pi_ = seen_names[nm]
                if pd_ != di:
                    issues.append({"kind": "dup_cross", "day": di + 1,
                                   "place": raw,
                                   "detail": f"与第{pd_ + 1}天重复"})
            else:
                seen_names[nm] = (di, ii)
            # ③ 餐类收集
            meal = str(it.get("meal") or "")
            cat = str(it.get("category") or "")
            if meal or cat in ("餐饮", "夜宵"):
                ft = ftype.get(nm) or guess_food_type(raw, category=cat)
                if ft:
                    meal_types.append((di, ft))
            # ④ 坐标收集（地理离散度）
            if nm in coord:
                pts.append(coord[nm])
            # ⑤ 不在候选清单
            if it.get("_in_list") is False:
                issues.append({"kind": "not_in_list", "day": di + 1,
                               "place": raw, "detail": "不在候选清单"})
        # 单日离散度：最远点对距离
        if len(pts) >= 3:
            spread = 0.0
            for i in range(len(pts)):
                for j in range(i + 1, len(pts)):
                    spread = max(spread, _haversine(
                        pts[i][0], pts[i][1], pts[j][0], pts[j][1]))
            if spread > GEO_SPREAD_KM:
                issues.append({"kind": "geo_spread", "day": di + 1,
                               "place": "", "detail": f"单日跨度约 {spread:.0f} km"})

    # ③ 餐类多样性：同一 food_type 出现 ≥3 次才算问题（两三次正常）
    from collections import Counter
    cnt = Counter(ft for _, ft in meal_types)
    for ft, n in cnt.items():
        if n >= 3:
            issues.append({"kind": "meal_type", "day": 0, "place": "",
                           "detail": f"「{ft}」类餐出现 {n} 次，建议换类型"})

    # ★ 2026-12-06 修：★ 返回里**缺 ok 字段**（★ 调用方 server.py 的
    #   `/api/v2/report/quality` 直接把整个 dict 返回给前端，
    #   ★ 前端读 report.ok 判断「有没有问题」→ ★ 拿到 undefined，
    #   ★ 于是永远走「通过」分支，★ 问题被静默吞掉）。
    # ⇒ ★ ok = 没有问题才算 True。
    return {"ok": not issues,
            "issues": issues,
            "summary": dict(Counter(i["kind"] for i in issues))}


# ================================================================
# 5. 修补 pass（validate 之后调用）
# ================================================================
def _candidate_pool(data: dict[str, Any]) -> list[dict[str, Any]]:
    """候选清单 → 可替换池（带归一化名 + food_type）。"""
    pool = []
    for p in (data.get("places") or []):
        nm = str(p.get("name") or "")
        if not nm or blacklist_reason(nm, str(p.get("tags") or "")):
            continue
        q = dict(p)
        q["_nm"] = _norm_name(nm)
        pool.append(q)
    return pool


def repair_report(data: dict[str, Any],
                  max_repairs: int = 8) -> dict[str, Any]:
    """校验 + 修补：返回 ``{"validated":…, "repairs":[…], "quality":…}``。

    修补策略（按问题类型）：
      · blacklist / dup_cross → 从候选池里找一个**没用过、没黑名单、
        （餐的话）food_type 不同**的同类地点替换；找不到就删掉该站。
      · meal_type 重复 → 把靠后的同类型餐换成不同类型的候选。
    ★ 只动 timeline，不动候选清单本身 —— 修补是最后防线，
      入口过滤（filter_places）才是第一道。
    """
    validated = validate_report(data)
    repairs: list[dict[str, Any]] = []
    pool = _candidate_pool(data)

    used: set[str] = set()          # 已用过的归一化名
    for dy in data.get("days") or []:
        for it in dy.get("timeline") or []:
            used.add(_norm_name(it.get("place") or it.get("title")))

    def _pick_replacement(day_i: int, item: dict[str, Any],
                          avoid_types: set[str]) -> dict[str, Any] | None:
        cat = str(item.get("category") or "")
        meal = str(item.get("meal") or "")
        is_meal = bool(meal) or cat in ("餐饮", "夜宵")
        cur_ft = ""
        nm0 = _norm_name(item.get("place") or item.get("title"))
        for p in pool:
            if p["_nm"] == nm0:
                cur_ft = str(p.get("food_type") or "")
                break
        avoid = set(avoid_types) | ({cur_ft} if cur_ft else set())
        # 同类别（或同为餐）的候选里挑
        for p in pool:
            if p["_nm"] in used:
                continue
            pc = str(p.get("category") or p.get("osm_value") or "")
            if is_meal:
                ft = str(p.get("food_type") or "")
                if not ft or ft in avoid:
                    continue
                # 候选得真的是吃的（餐饮/夜宵类，或 food_type 非空）
                if pc and pc not in ("餐饮", "夜宵", "咖啡", "其他") \
                        and not ft:
                    continue
            else:
                if cat and pc and pc != cat and pc != "其他":
                    # 允许「其他」类候选（百度 POI 大多没细分类）
                    pass
            return p
        return None

    n = 0
    for di, dy in enumerate(data.get("days") or []):
        tl = dy.get("timeline") or []
        day_meal_types: list[str] = []
        new_tl: list[dict[str, Any]] = []
        for it in tl:
            raw = str(it.get("place") or it.get("title") or "")
            nm = _norm_name(raw)
            bad_kind = ""
            detail = ""
            # 该条目自身的问题
            if blacklist_reason(raw):
                bad_kind, detail = "blacklist", blacklist_reason(raw)
            else:
                for iss in validated["issues"]:
                    if iss["kind"] == "dup_cross" and _norm_name(iss["place"]) == nm \
                            and iss["day"] == di + 1:
                        bad_kind, detail = "dup_cross", str(iss.get("detail"))
                        break
            meal = str(it.get("meal") or "")
            cat = str(it.get("category") or "")
            is_meal = bool(meal) or cat in ("餐饮", "夜宵")

            # 餐类重复：这顿是餐、且本天已出现过同 food_type ≥2 次
            if not bad_kind and is_meal and n < max_repairs:
                ft = ""
                for p in pool:
                    if p["_nm"] == nm:
                        ft = str(p.get("food_type") or "")
                        break
                if ft and day_meal_types.count(ft) >= 2:
                    bad_kind = "meal_type"
                    detail = f"「{ft}」类当天已出现 {day_meal_types.count(ft)} 次"

            if bad_kind and n < max_repairs:
                avoid = set(day_meal_types) if is_meal else set()
                rep = _pick_replacement(di, it, avoid)
                if rep:
                    new_it = dict(it)
                    new_it["place"] = str(rep.get("name") or "")
                    new_it["_replaced_from"] = raw
                    new_it["_in_list"] = True
                    # why/tip 里可能写着旧店名 → 清掉让 AI 字段自然失效，
                    # 保留原 why（地址等仍参考），加一句替换说明
                    if not str(new_it.get("why") or ""):
                        new_it["why"] = "质量校验替换：避免重复/内部食堂类场所。"
                    it = new_it
                    nm = _norm_name(it["place"])
                    used.add(nm)
                    n += 1
                    repairs.append({"kind": bad_kind, "day": di + 1,
                                    "from": raw, "to": it["place"],
                                    "detail": detail})
                else:
                    # 没有替换 → 删站（黑名单/重复优先删）
                    if bad_kind in ("blacklist", "dup_cross"):
                        n += 1
                        repairs.append({"kind": bad_kind, "day": di + 1,
                                        "from": raw, "to": "",
                                        "detail": (detail or "") + "（无替换，删除）"})
                        continue
            new_tl.append(it)
            if str(it.get("meal") or "") or str(it.get("category") or "") in ("餐饮", "夜宵"):
                ft = ""
                for p in pool:
                    if p["_nm"] == _norm_name(it.get("place")):
                        ft = str(p.get("food_type") or "")
                        break
                if not ft:
                    ft = guess_food_type(str(it.get("place") or ""),
                                         category=str(it.get("category") or ""))
                if ft:
                    day_meal_types.append(ft)
        dy["timeline"] = new_tl

    # 修补后复验
    revalidated = validate_report(data)
    quality = {
        "issues_before": validated,
        "repairs": repairs,
        "repair_count": len(repairs),
        "issues_after": revalidated,
        "clean": not revalidated["issues"],
    }
    data["quality"] = quality
    return {"validated": validated, "repairs": repairs, "quality": quality}