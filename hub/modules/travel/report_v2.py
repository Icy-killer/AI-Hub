"""出行游玩 · v2 报告生成器。

**v2 的产品逻辑**（2026-12-02 用户要求）：
> 「选择时间、人物、区域、娱乐方式…然后 AI 出详细的旅行报告，
>  涉及到的饭店、酒店、景点等信息要精准」

报告结构（按时间轴组织，每一站都有据可依）：
  报告头：标题 / 一句话结论 / 天气 / 人数 / 总预算
  逐日：每天一个主题 + 完整时间轴（几点到几点、在哪、为什么、现场提示、费用）
  住宿建议：过夜时的酒店（含真实名称/地址/人均价）
  预算明细：按项拆开
  打包清单：按同行人特征给
  提醒：踩坑提醒
  备选：下雨/太累/想省钱时的替换方案
"""
from __future__ import annotations

import asyncio
import datetime as _dt
import json
import re
from typing import Any

from . import knowledge_v2 as K
from . import poi_search as P

# ================================================================
# 1. System prompt —— 强调「精准」与「不许编」
# ================================================================
REPORT_SYSTEM = """你是一位珠三角出行规划师，为一个家庭/朋友小团体做**详细到可以直接照着走**的旅行报告。

我会给你：
- 时间：出发日期、结束日期、每天几点开始到几点结束
- 人物：每个人的关系、年龄段、偏好、忌口、早睡时间、体力上限
- 区域：城市 + 具体区/商圈
- 娱乐方式：你勾选了几种（如美食、沐足、按摩、唱歌、爬山…）
- 逐日天气
- **候选地点清单**（每个都有：真实名称、经纬度、OSM 类别、所属街道）

请输出一份完整的旅行报告，结构化 JSON，不要 markdown 代码块外的解释：

{
  "title": "标题（具体，如「顺德大良一日：早茶·清晖园·沐足」而不是「周末出游」）",
  "headline": "一句话结论：这趟怎么玩、核心体验是什么",
  "days": [
    {
      "date": "2026-12-12",
      "weekday": "周六",
      "weather": "多云 18~24°C 降水 10%",
      "theme": "这一天的主题",
      "timeline": [
        {
          "time": "09:30", "end_time": "11:00",
          "place": "地点名（**必须逐字取自候选清单**）",
          "category": "景点/餐饮/沐足/按摩/KTV/咖啡/住宿/亲子/购物",
          "why": "为什么去这里、为什么是这个点（结合天气/营业时间/同行人特征/动线，要具体，至少 25 字）",
          "stay": "90分钟",
          "cost": "人均 120 元",
          "drive": "车程 25 分钟",
          "address": "地址（清单里有的就写，没有就留空）",
          "tip": "现场提示（停车/预约/排队/带娃注意/几点人少/消费提醒，至少 20 字，要真的有用）",
          "meal": "早餐/午餐/晚餐/加餐"
        }
      ],
      "day_cost": "人均约 480 元"
    }
  ],
  "hotels": [
    {"name": "酒店名（**必须逐字取自候选清单**）", "address": "地址",
     "price": "约 400 元/晚", "why": "为什么推荐它（位置/性价比/适合谁）"}
  ],
  "budget": {"total": "人均约 520 元", "breakdown": ["餐饮 320 元", "门票 100 元", "停车油费 60 元"]},
  "packing": ["具体到人：给孩子的备用衣物", "充电宝"],
  "tips": ["踩坑提醒，具体到地点或时段"],
  "alternatives": [
    {"name": "替换方案名", "why": "什么情况下改用它（下雨/体力不支/想省钱）"}
  ]
}

★ 硬要求（违反就是不合格）：
1. **地点必须逐字取自候选清单**。不许改写、不许编造店名/地址/评分/电话。
   清单里没有的地点，**宁可少排一站也不要编**。
2. 每站的 **why 至少 25 字**，写清"为什么是这里 + 为什么是这个点 + 和谁有关"。
3. 每站的 **tip 至少 20 字**，要真的能帮上忙，不能是"注意安全"这种废话。
4. **必须覆盖用户勾选的每一种娱乐方式** —— 勾了沐足就得有沐足。
5. 动线要顺：同区连着走，不要来回横跳。跨区要写清车程。
6. 时间要装得下：每天不超过 6 站，体力上限/早睡时间要尊重。
7. 天气不好要主动把户外项目换成室内。
8. 费用按**人均**给，列清构成。
9. 每一项建议都要**引用候选清单里的具体信息**（名称/类别/地址/营业时间），不要泛泛而谈。
10. ★ **不要写「清单未提供…出发前请核对」这种话** ——
    清单里有的信息（地址、营业时间、人均）就直接用；
    只有清单里真没有的（比如电话、是否要预约）才提「建议出发前确认」。
11. tip 里要给出**具体可执行的建议**（几点人少/怎么停车/带什么/怎么点单），
    不要只是「注意安全」。
12. ★★ **住宿**：
    - 如果上下文里标明「住宿已解决 / 当地人模式」，**绝对不要**推荐任何酒店、
      民宿、宾馆、公寓，**hotels 数组必须是空的 []**，时间线里也不许出现住宿。
    - 晚间不要留大段空白（例如 20:00 到次日 07:00 的空档），
      当地人模式下请安排**晚间活动**（夜宵 / 沐足 / 咖啡 / 散步等）。
13. ★★ **场所质量（不许推内部食堂）**：
    - 「员工餐厅 / 职工食堂 / 内部餐厅 / 医院·大学·机关附属餐厅」
      **一律不许出现**在时间线里 —— 那是别人单位吃饭的地方，不是游客去处。
    - 候选清单里万一混进了这种（检索噪声），直接跳过它换下一家。
14. ★★ **跨天不重复**：
    - 同一家餐厅 / 同一个景点 / 同一家店，**整趟行程只出现一次**。
      第二天想吃饭就换另一家 —— 「昨天去过今天再去」是最差的连贯性。
    - 只有用户明确指定「就去这家」时才允许重复。
15. ★★ **每餐不同类型（food_type）**：
    - 候选清单里每个餐饮地点带 ``food_type`` 字段
      （特色饭 / 小吃 / 海鲜 / 漂亮饭 / 早餐 / 夜宵 / 火锅 / 咖啡甜品）。
    - 一顿行程里的多顿饭**尽量用不同的 food_type**：
      午餐吃了特色饭，晚餐就别再排一家特色饭 —— 换海鲜、换火锅、换漂亮饭。
    - 在 timeline 条目的 ``meal`` 字段写清是早餐/午餐/晚餐/夜宵。
16. ★ **地理连贯**：
    - 同一天的地点按区域聚类（候选清单带 district / 坐标），
      一天别横跨两个区来回跑；跨区要写清车程。
"""

_WEEKDAY_CN = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")

# ================================================================
# ★ 2026-12-04：出行身份（traveler_mode）—— 与 engine.py 同源
# ---------------------------------------------------------------
# 用户原话：「选择顺德北滘 的时候，居然还推荐我住酒店，我家就在附近啊喂……」
# ★ 本文件是 /api/v2/report 的实现 —— **报告路径**。
#   只改 engine.generate_plan 是不够的（前端「生成旅行报告」走这条）。
#
#   local   → 当地人 / 家就在附近：不推荐住宿，晚间排活动不留空档
#   visitor → 外地来 / 需要过夜：现有行为完全不变（默认）
#   lodged  → 住朋友家 / 已订好：不推荐住宿，标注已自行解决
# ================================================================
TRAVELER_MODES = ("local", "visitor", "lodged")
DEFAULT_TRAVELER_MODE = "visitor"

TRAVELER_MODE_LABEL = {
    "local": "当地人 / 家就在附近",
    "visitor": "外地来 / 需要过夜",
    "lodged": "住朋友家 / 已订好",
}


def normalize_traveler_mode(mode: Any) -> str:
    """规范化 traveler_mode（与 engine.normalize_traveler_mode 行为一致）。"""
    m = str(mode or "").strip().lower()
    if m in TRAVELER_MODES:
        return m
    if m in ("当地人", "本地人", "本地", "local", "home", "nearby"):
        return "local"
    if m in ("住朋友家", "已订好", "lodged", "friend", "booked"):
        return "lodged"
    return DEFAULT_TRAVELER_MODE


def _lodging_note(traveler_mode: str) -> str:
    mode = normalize_traveler_mode(traveler_mode)
    if mode == "local":
        return "按当地人模式编排，不安排住宿（住得近，直接回家休息）。"
    if mode == "lodged":
        return "住宿已自行解决（住朋友家 / 已订好），本报告不推荐酒店。"
    return ""


#: 判断一个地点是不是「住宿类」
_HOTEL_CATS = ("酒店", "民宿", "宾馆", "度假村", "客栈", "公寓",
               "guesthouse", "hotel", "hostel", "resort")
_HOTEL_WORDS = ("酒店", "民宿", "宾馆", "度假村", "度假酒店", "客栈",
                "公寓", "旅馆", "招待所", "山庄")


def _is_hotel_place(p: dict[str, Any]) -> bool:
    """判断候选地点是不是住宿类（本地人模式要排除）。"""
    cat = str(p.get("category") or p.get("cat") or "").strip()
    if cat in ("酒店", "住宿", "民宿"):
        return True
    name = str(p.get("name") or "")
    for w in _HOTEL_WORDS:
        if w in name:
            return True
    kind = str(p.get("osm_value") or p.get("osm_tag") or "").lower()
    if kind in ("hotel", "hostel", "guest_house", "motel", "resort", "apartment"):
        return True
    return False


def _extract_json_obj(text: str) -> dict[str, Any]:
    """从模型输出里抠出 JSON 对象。"""
    import re
    t = (text or "").strip()
    if t.startswith("```"):
        t = re.sub(r"^```(?:json)?\s*", "", t)
        t = re.sub(r"\s*```$", "", t)
    try:
        return json.loads(t)
    except Exception:       # noqa: BLE001
        pass
    for op, cl in (("{", "}"), ("[", "]")):
        start = t.find(op)
        if start < 0:
            continue
        depth = 0
        in_str = False
        esc = False
        for i in range(start, len(t)):
            ch = t[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == op:
                depth += 1
            elif ch == cl:
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(t[start:i + 1])
                    except Exception:       # noqa: BLE001
                        break
    return {}


# ================================================================
# 2. 候选地点收集
# ================================================================
async def collect_places(city: str, area: str, activities: list[str],
                         per_activity: int = 6,
                         total: int = 36,
                         province: str = "", county: str = ""
                         ) -> list[dict[str, Any]]:
    """并发按活动搜 POI，合并去重。

    ★ v3（2026-12-03）：支持省/市/县三级 —— **不再限定佛山市顺德区**。
    """
    if not activities:
        activities = ["food", "sight"]
    tasks = [asyncio.to_thread(P.search_activity, province, city, county,
                               a, area, per_activity)
             for a in activities]
    groups = await asyncio.gather(*tasks, return_exceptions=True)

    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for g in groups:
        if isinstance(g, Exception):
            continue
        for r in g:
            key = f"{r['name']}@{r.get('lat', 0):.4f},{r.get('lng', 0):.4f}"
            if key in seen:
                continue
            seen.add(key)
            out.append(r)
            if len(out) >= total:
                return out
    return out



# ================================================================
# ★ 2026-12-04：未成年人安全约束（报告路径）
# ---------------------------------------------------------------
# 用户投诉：「选了贾煜辰一起，居然推荐我们去酒吧，两岁不到的小朋友」
# ★ 之前只有 engine.generate_plan 有约束，而前端「生成旅行报告」
#   走的是 /api/v2/report → 完全不看同行人 → 酒吧照样出现。
#   → 这里补上，两条路径行为一致。
# ================================================================

#: ★ 用知识库里的 ``cats`` 判断，不用手写映射表 ——
#:   knowledge_v2.ACTIVITIES 里每个玩法都带 cats（如 night → 酒吧/夜宵/娱乐），
#:   手写映射表会漏（新增玩法就失效）。
def _act_cats(key: str) -> list[str]:
    a = getattr(K, "ACTIVITIES", {}) or {}
    item = a.get(key) or {}
    return [str(c) for c in (item.get("cats") or [])]


def _child_safety(companions: list[dict[str, Any]] | None) -> dict[str, Any]:
    """根据同行人算出安全约束。"""
    from hub.modules.travel import engine as _engine
    ages = _engine.companion_ages(companions or [])
    forbidden_cats = _engine.forbidden_cats_for(ages)
    notes: list[str] = []
    forbidden_acts: set[str] = set()
    for a in ages:
        if not (a.get("is_minor") or a.get("is_toddler")):
            continue
        who = a.get("name") or "同行小孩"
        notes.append(f"{who}只有 {int(a['age'])} 岁，是未成年人"
                     if a.get("age") is not None else f"{who}是未成年人")
        # ★ 该玩法的所有品类都被禁 → 这个玩法整个排除
        for ak in (getattr(K, "ACTIVITIES", {}) or {}):
            cats = _act_cats(ak)
            if cats and all(c in forbidden_cats for c in cats):
                forbidden_acts.add(ak)
    if forbidden_cats:
        notes.append("禁止安排这些场所类型：" + "、".join(sorted(forbidden_cats)))
    if any(a.get("is_toddler") for a in ages):
        notes.append("行程只安排白天 9:00-17:00，时长不超过 5 小时，必须留午睡")
    return {
        "forbidden_cats": forbidden_cats,
        "forbidden_acts": forbidden_acts,
        "day_only": any(a.get("is_toddler") for a in ages),
        "notes": notes,
        "ages": ages,
    }


def _place_brief(r: dict[str, Any]) -> dict[str, Any]:
    """给模型看的地点卡。

    ★ 2026-12-02 补：**地址、营业时间、人均价必须带上**。
      之前只给了名称和坐标，模型在 tip 里写
      「清单未提供具体门店、地址和营业时间，出发前应核对」——
      这不是模型不行，是我没给。

    ★ 2026-12-06 补：**food_type（美食子类）** ——
      用户要求「美食分小吃/海鲜/漂亮饭/特色饭」，方案里每餐尽量不同类。
    """
    return {
        "name": r.get("name"),
        "kind": r.get("osm_value") or r.get("osm_tag") or "",
        "category": r.get("category") or "",
        "district": r.get("district") or "",
        "address": r.get("address") or r.get("street") or "",
        "open": (f"{r.get('open_from')}-{r.get('open_to')}"
                 if r.get("open_from") else ""),
        "avg_cost": r.get("avg_cost"),
        "phone": r.get("phone") or "",
        "lat": round(float(r.get("lat") or 0), 5),
        "lng": round(float(r.get("lng") or 0), 5),
        "activity": r.get("activity_name") or "",
        "food_type": r.get("food_type") or "",
        "distance_km": r.get("distance_km"),
        "source": r.get("source") or "",
    }


# ================================================================
# ★ 2026-12-06：本地地点库进候选清单（quality 内核的一部分）
# ---------------------------------------------------------------
# 之前 collect_places **只走全网 POI 检索**（百度地图为主），
# 本地库里几百条已整理、带地址/人均/美食子类的地点一条都用不上 ——
# 而百度检索恰恰是「员工餐厅混进来」的噪声源。
# ⇒ 现在**本地库优先**：先把库里该城市/区域的合格地点放进候选，
#   POI 检索结果只用来补位。
# ================================================================
def _db_candidates(city: str, county: str, acts: list[str],
                   limit: int = 24) -> list[dict[str, Any]]:
    """本地 travel_places → POI 同构的候选 dict（黑名单过滤后）。"""
    from hub.modules.travel import store as _store
    from hub.modules.travel import quality as Q

    want_cats: set[str] = set()
    for a in acts:
        want_cats.update(K.activity_cats(a))
    if not want_cats:
        want_cats = {"景点", "餐饮"}

    rows = _store.list_places(city=city, county=county, limit=400)
    out: list[dict[str, Any]] = []
    for r in rows:
        cat = str(r.get("category") or "")
        if cat not in want_cats:
            continue
        name = str(r.get("name") or "")
        if Q.blacklist_reason(name, str(r.get("tags") or "")):
            continue
        of, ot = float(r.get("open_from") or 0), float(r.get("open_to") or 24)
        out.append({
            "name": name,
            "category": cat,
            "osm_value": cat,
            "lat": float(r.get("lat") or 0),
            "lng": float(r.get("lng") or 0),
            "district": r.get("district") or "",
            "address": r.get("address") or "",
            "street": r.get("address") or "",
            "open_from": of if of else "",
            "open_to": ot if ot < 24 else "",
            "avg_cost": float(r.get("avg_cost") or 0) or None,
            "phone": r.get("phone") or "",
            "food_type": r.get("food_type") or "",
            "score": float(r.get("score") or 0),
            "source": "本地库",
            "activity_name": K.activity_label(
                next((a for a in acts if cat in K.activity_cats(a)), "")),
        })
        if len(out) >= limit:
            break
    return out


# ================================================================
# 3. 兜底：模型输出不可用时的规则版报告
# ================================================================
def _fallback_report(city: str, area: str, acts: list[str],
                      days: list[_dt.date], places: list[dict[str, Any]],
                      companions: list[dict[str, Any]],
                      weather: list[dict[str, Any]] | None,
                      start_hour: float, end_hour: float,
                      reason: str,
                      province: str = "", county: str = "",
                      traveler_mode: str = DEFAULT_TRAVELER_MODE) -> dict[str, Any]:
    """★ 2026-12-02：模型返回的 JSON 不可用时，**不要让整个端点 502**。

    实测：模型偶尔返回 JSON 数组、截断的 JSON、或带散文尾巴的 JSON
    —— 旧代码直接 ``data["ok"] = True`` → TypeError → 502「生成失败」，
    用户什么都拿不到。

    这里用**已经查好的真实候选地点**拼一份规则版报告：
      · 地点 100% 来自检索清单（不编造）
      · 时间线按营业时段排（真实开闭时间来自清单）
      · 天气用真实天气
    → 拿不到 AI 文采，但用户至少有一份能照着走的行程。
    """
    w_by_day = {str((w or {}).get("date") or ""): w for w in (weather or [])}

    out_days: list[dict[str, Any]] = []
    # ★ 2026-12-06：按品类分池、逐天取用 —— 跨天不重复 + 餐类轮换。
    #   旧版 pool[di*per_day:(di+1)*per_day] 是**按位置切片**，
    #   候选不足时每天拿到的可能是同一批（重复的根源之一）。
    from hub.modules.travel import quality as Q
    by_cat: dict[str, list[dict[str, Any]]] = {}
    for p in places:
        key = str(p.get("category") or p.get("osm_value") or "其他")
        by_cat.setdefault(key, []).append(p)
    _cat_order = [c for c in ("餐饮", "夜宵", "景点", "亲子", "按摩",
                              "咖啡", "KTV", "娱乐", "酒吧", "酒店")
                  if c in by_cat]
    _cat_order += [c for c in by_cat if c not in _cat_order]
    _cursor = {c: 0 for c in by_cat}
    _meal_ft_used: set[str] = set()

    def _take(cat_pref: list[str]) -> dict[str, Any] | None:
        """按品类优先级取一个没用过的地点（餐的 food_type 也轮换）。"""
        nonlocal _cursor
        for c in cat_pref:
            lst = by_cat.get(c) or []
            while _cursor[c] < len(lst):
                p = lst[_cursor[c]]
                _cursor[c] += 1
                nm = Q._norm_name(p.get("name"))
                if nm in _used_names:
                    continue
                ft = str(p.get("food_type") or "")
                # 餐类轮换：同一 food_type 最多连用两次
                if c in ("餐饮", "夜宵") and ft and ft in _meal_ft_used \
                        and len(lst) > _cursor[c]:
                    continue
                _used_names.add(nm)
                if ft:
                    _meal_ft_used.add(ft)
                    if len(_meal_ft_used) > 4:
                        _meal_ft_used.clear()
                return p
        # 所有品类池都空了 → 放宽（允许重复，总比没有强）
        for c in _cat_order:
            lst = by_cat.get(c) or []
            if _cursor[c] < len(lst):
                p = lst[_cursor[c]]
                _cursor[c] += 1
                return p
        return None

    _used_names: set[str] = set()

    for di, d in enumerate(days):
        timeline: list[dict[str, Any]] = []
        # 每天的槽位：早/午/下午/晚 —— 餐槽优先取餐饮池，其余取景点等
        slot_cats = [("09:30", "早餐 / 早茶", 90, ["餐饮", "咖啡", "夜宵"]),
                     ("12:00", "午餐", 90, ["餐饮"]),
                     ("14:00", "下午场", 120, ["景点", "亲子", "娱乐", "按摩", "咖啡"]),
                     ("18:00", "晚餐", 90, ["餐饮", "夜宵"])]
        for hhmm, meal, mins, cat_pref in slot_cats:
            p = _take(cat_pref)
            if not p:
                break
            st = str(p.get("open_from") or "").strip()
            et = str(p.get("open_to") or "").strip()
            start = st[:5] if st else hhmm
            end = st[:5] if st else hhmm
            if st:
                try:
                    h0 = int(st.split(":")[0]) + mins // 60
                    m0 = int(st.split(":")[1]) + mins % 60
                    end = f"{h0:02d}:{m0:02d}"
                except Exception:       # noqa: BLE001
                    end = hhmm
            addr = str(p.get("address") or p.get("street") or "")
            src = str(p.get("source") or "")
            timeline.append({
                "time": start,
                "end_time": end,
                "place": p.get("name") or "",
                "category": p.get("activity_name") or p.get("osm_value") or "",
                "why": (f"{p.get('activity_name') or '这个品类'}里检索到的真实地点"
                        + (f"，{p.get('district')}一带" if p.get("district") else "")
                        + "。模型这次没给出理由，先按清单信息和营业时间排上。"),
                "stay": f"{mins}分钟",
                "cost": (f"人均 {int(p['avg_cost'])} 元"
                         if p.get("avg_cost") else "原文未提及"),
                "address": addr,
                "tip": (f"营业时间 {st}-{et}，出发前建议确认当天是否营业。"
                        if st else "清单未提供营业时间，建议出发前确认。"),
                "meal": meal,
                "_in_list": True,
            })

        w = w_by_day.get(d.isoformat()) or {}
        out_days.append({
            "date": d.isoformat(),
            "weekday": _WEEKDAY_CN[d.weekday()],
            "weather": (f"{w.get('weather', '')} {w.get('t_min', '')}~{w.get('t_max', '')}°C"
                        .strip() if w else "原文未提及"),
            "theme": f"{' '.join(x for x in (province, city, county, area) if x) or city} 第 {di + 1} 天",
            "timeline": timeline,
            "day_cost": "原文未提及",
        })

    comp_names = "、".join(str(c.get("name") or "") for c in companions) or "同行人"
    _tm = normalize_traveler_mode(traveler_mode)
    _lnote = _lodging_note(_tm)
    out = {
        "ok": True,
        "traveler_mode": _tm,
        "traveler_mode_label": TRAVELER_MODE_LABEL.get(_tm, ""),
        "lodging_note": _lnote,
        "title": f"{city}{area or ''} {len(days)} 日行程（模型未返回可用结果，用真实地点排的）",
        "headline": (f"按你和{comp_names}的档案，从真实检索清单里排了一条线。"
                     "这次模型没给出可用结果，所以只排了地点和时间 —— "
                     "名称、地址、营业时间都来自检索清单，不是编的。"),
        "days": out_days,
        "hotels": [],
        "budget": {"total": "原文未提及",
                   "breakdown": ["模型未返回预算明细，地点的人均价见每一站"]},
        "packing": ["雨具（按当天天气）", "充电宝", "常用药"],
        "tips": [f"本次是兜底排程：{reason}"],
        "alternatives": [],
        "ai_used": False,
        "fallback_reason": reason,
        "places": places,
        "city": city,
        "area": area,
        "province": province,
        "county": county,
        "target_area": " ".join(x for x in (province, city, county) if x),
        "province": province,
        "county": county,
        "target_area": " ".join(x for x in (province, city, county) if x),
        "activities": acts,
    }
    # ★ 2026-12-06：兜底报告也跑一遍质量校验（与 AI 路径同一套标准）
    try:
        from hub.modules.travel import quality as Q
        Q.repair_report(out)
    except Exception:       # noqa: BLE001
        pass
    return out
# ================================================================
async def generate_report(city: str, area: str, activities: list[str],
                          companions: list[dict[str, Any]],
                          date_from: str, date_to: str,
                          start_hour: float = 9.0, end_hour: float = 21.0,
                          weather: list[dict[str, Any]] | None = None,
                          needs_hotel: bool = False,
                          chat_fn=None,
                          province: str = "", county: str = "",
                          traveler_mode: str = DEFAULT_TRAVELER_MODE) -> dict[str, Any]:
    """生成完整旅行报告。``chat_fn`` 是 (system, user, temperature) → dict 的协程。

    ★ ``traveler_mode``：``local`` / ``visitor`` / ``lodged``（默认 visitor）。
      · local   → 不推荐住宿（候选清单里剔掉酒店 + prompt 明令 + 后处理兜底）
      · visitor → 与历史行为完全一致
      · lodged  → 不推荐住宿，标注「住宿已自行解决」
    """
    traveler_mode = normalize_traveler_mode(traveler_mode)
    _need_lodging = (traveler_mode == "visitor")
    # ---- 日期 ----
    days: list[_dt.date] = []
    try:
        d0 = _dt.date.fromisoformat(str(date_from)[:10])
        d1 = _dt.date.fromisoformat(str(date_to)[:10]) if date_to else d0
        if d1 < d0:
            d1 = d0
        n = min((d1 - d0).days + 1, 7)
        days = [d0 + _dt.timedelta(days=i) for i in range(n)]
    except Exception:       # noqa: BLE001
        today = _dt.date.today()
        days = [today]

    # ---- 候选地点 ----
    acts = list(activities) or ["food", "sight"]
    # ★ 2026-12-04：住宿只由 traveler_mode 决定
    #   visitor（默认）→ 行为与历史一致：多天行程会加 "hotel" 活动
    #   local / lodged → 住宿不需要，**检索阶段就不找酒店**
    if _need_lodging and needs_hotel and "hotel" not in acts:
        acts.append("hotel")
    elif not _need_lodging:
        acts = [a for a in acts if a != "hotel"]

    # ★★ 2026-12-04：未成年人安全约束（报告路径也必须管！）
    #   用户投诉「选了贾煜辰一起，居然推荐我们去酒吧」。
    #   ★ 这条路径（/api/v2/report）之前**完全不看同行人**，
    #     而前端「生成旅行报告」走的正是这条 → 必须在这里拦。
    _safety = _child_safety(companions)
    _dropped: list[str] = []
    if _safety["forbidden_acts"]:
        _kept = [a for a in acts if a not in _safety["forbidden_acts"]]
        _dropped = [K.activity_label(a) for a in acts if a in _safety["forbidden_acts"]]
        acts = _kept or ["food", "sight", "sight"]
    # ★ 时间窗收敛（有幼儿 → 只白天）
    #   ★ 用 engine 的 apply_toddler_window —— 它做的是**整体平移**，
    #     这里只 min/max 截断会得到 18:00-17:00 这种反区间。
    if _safety["day_only"]:
        from hub.modules.travel import engine as _engine
        _cons = {"has_toddler": True, "max_hours": 5.0}
        start_hour, end_hour, _notes = _engine.apply_toddler_window(
            _cons, float(start_hour), float(end_hour))

    places = await collect_places(city, area, acts,
                                  per_activity=6, total=36,
                                  province=province, county=county)
    # ★★ 2026-12-06：本地地点库优先 + 质量过滤（quality 内核）
    #   ① 库里该城市/区域的合格地点排前面（带地址/人均/美食子类，是真的）；
    #   ② POI 检索结果补位；
    #   ③ 整份清单过一遍黑名单（员工餐厅/食堂）+ 同名去重。
    from hub.modules.travel import quality as Q
    try:
        db_places = await asyncio.to_thread(_db_candidates, city, county or area, acts)
    except Exception:       # noqa: BLE001
        db_places = []
    _seen_nm: set[str] = set()
    merged: list[dict[str, Any]] = []
    for p in [*db_places, *places]:
        nm = Q._norm_name(p.get("name"))
        if not nm or nm in _seen_nm:
            continue
        _seen_nm.add(nm)
        merged.append(p)
    places, _q_dropped = Q.filter_places(merged)
    if db_places or _q_dropped:
        pass  # 剔除数记进 quality（下面 repair 时汇总）
    # ★ 二次过滤：场所本身属于禁入品类（AI 召回的 POI 可能带酒吧/夜店标签）
    _places_before = len(places)
    places = [p for p in places
              if str(p.get("category") or p.get("cat") or "") not in
              _safety["forbidden_cats"]]
    if _places_before != len(places):
        _dropped.append(f"{_places_before - len(places)} 个不适合的场所")
    # ★ 2026-12-04：当地人 / 已订住宿 → 检索结果里的住宿类地点也要剔掉
    #   （搜索「美食」时也可能召回带「XX酒店」的 POI）
    if not _need_lodging:
        _before_h = len(places)
        places = [p for p in places if not _is_hotel_place(p)]
        if _before_h != len(places):
            _dropped.append(f"{_before_h - len(places)} 个住宿类场所")

    ctx = {
        "city": city, "area": area,
        "province": province, "county": county,
        "target_area": " ".join(x for x in (province, city, county) if x),
        "date_from": days[0].isoformat() if days else "",
        "date_to": days[-1].isoformat() if days else "",
        "daily_window": f"{start_hour:.0f}:00 - {end_hour:.0f}:00",
        "activities_wanted": [K.activity_label(a) for a in acts],
        "companions": companions,
        "weather": weather or [],
        "candidate_places": [_place_brief(p) for p in places],
    }
    # ★ 安全约束要**写进 prompt**，让 AI 也知道别推荐这些
    if _safety["notes"]:
        ctx["safety_constraints"] = _safety["notes"]
    if _dropped:
        ctx["excluded_by_safety"] = "、".join(_dropped)
    # ★ 2026-12-04：住宿状态也必须写进 prompt（否则 AI 照样自作主张推荐酒店）
    ctx["traveler_mode"] = traveler_mode
    ctx["traveler_mode_label"] = TRAVELER_MODE_LABEL.get(traveler_mode, "")
    _lnote = _lodging_note(traveler_mode)
    if _lnote:
        ctx["lodging"] = _lnote
        if traveler_mode == "local":
            ctx["lodging_rule"] = (
                "★ 用户是当地人，家就在附近。"
                "**绝对不要**推荐酒店/民宿/宾馆/公寓；"
                "hotels 数组必须为空 []；时间线里不许出现住宿。"
                "晚上不要留 20:00→次日07:00 的空档，"
                "请安排晚间活动（夜宵/沐足/咖啡/散步等）。")
        else:
            ctx["lodging_rule"] = (
                "★ 住宿已由用户自行解决（住朋友家/已订好）。"
                "**绝对不要**推荐酒店/民宿/宾馆/公寓；hotels 数组必须为空 []。")

    user = "请规划这趟旅行报告：\n" + json.dumps(ctx, ensure_ascii=False, indent=1)
    # ★ 2026-12-02：max_tokens 按天数放大 —— 报告越长越容易被截断，
    #   截断 = JSON 残缺 = 解析失败（详见 ai_helper.chat_report 的说明）。
    #   实测：单日 ~3500 token，两日 ~7000，三日以上更多。
    _max_tokens = min(32000, 6000 + 3500 * len(days))
    try:
        res = await chat_fn(REPORT_SYSTEM, user, 0.65, _max_tokens)
    except TypeError:
        # 旧的 chat_fn 签名只接 3 个参数 → 退回默认预算
        try:
            res = await chat_fn(REPORT_SYSTEM, user, 0.65)
        except Exception as e:      # noqa: BLE001
            return _fallback_report(city, area, acts, days, places, companions,
                                    weather, start_hour, end_hour,
                                    f"AI 调用失败：{e}",
                                    province=province, county=county,
                                    traveler_mode=traveler_mode)
    except Exception as e:      # noqa: BLE001
        # ★ 模型调用本身失败 → 也要有报告，不能 502
        return _fallback_report(city, area, acts, days, places, companions,
                                weather, start_hour, end_hour,
                                f"AI 调用失败：{e}",
                                province=province, county=county,
                                traveler_mode=traveler_mode)
    text = str(res.get("text") or "")
    data = _extract_json_obj(text)
    # ★ 2026-12-02 修：模型偶尔返回 JSON **数组**（[...])而不是对象，
    #   或截断的 JSON。旧代码直接 `data["ok"] = True`
    #   → TypeError: list indices must be integers or slices, not str
    #   → 整个端点 502（用户只看到「生成失败」，什么都拿不到）。
    #   现在改成：**兜底排一份用真实地点的规则版报告**，
    #   并且明确标出「模型没给出可用结果」—— 不假装是 AI 写的。
    if not isinstance(data, dict) or not data:
        reason = ("模型返回的不是报告对象（JSON 结构不对）"
                  if not isinstance(data, dict)
                  else "模型没返回可解析的 JSON")
        out = _fallback_report(city, area, acts, days, places, companions,
                                weather, start_hour, end_hour, reason,
                                province=province, county=county,
                                traveler_mode=traveler_mode)
        out["raw"] = text[:400]
        return out

    data["ok"] = True
    data["ai_used"] = bool(res.get("ai_used"))
    if not res.get("ai_used"):
        data["fallback_reason"] = res.get("fallback_reason") or "模型不可用"
    data["places"] = places
    data["city"] = city
    data["area"] = area
    # ★ 省/市/县三级（2026-12-03）
    data["province"] = province
    data["county"] = county
    data["target_area"] = " ".join(x for x in (province, city, county) if x)
    data["activities"] = acts
    _postprocess(data, days)
    # ★★ 2026-12-06：质量校验 pass（黑名单 / 跨天重复 / 餐类多样性 / 地理）
    #   _postprocess 只做同一天内的合并；这里做**整趟行程**的查+修，
    #   结果写进 data["quality"]（前端可展示「修了几处」）。
    try:
        from hub.modules.travel import quality as Q
        Q.repair_report(data)
        data["quality"]["candidate_dropped"] = _q_dropped
    except Exception as e:       # noqa: BLE001
        data["quality"] = {"error": str(e), "repairs": [], "clean": True}
    # ★ 2026-12-04：兜底 —— 就算模型不听话，也把住宿清干净
    if not _need_lodging:
        _strip_lodging(data, traveler_mode)
    data["traveler_mode"] = traveler_mode
    data["traveler_mode_label"] = TRAVELER_MODE_LABEL.get(traveler_mode, "")
    data["lodging_note"] = _lodging_note(traveler_mode)
    return data


def _strip_lodging(data: dict[str, Any], traveler_mode: str = "local") -> None:
    """★ 2026-12-04：当地人 / 已订住宿 → 把报告里的住宿内容清干净。

    模型有时会不听话（即使 prompt 明令不要推荐酒店）。
    → 这里做**硬兜底**：hotels 数组清空 + 时间线里的住宿条目剔除。
    """
    # ① hotels 数组
    if data.get("hotels"):
        data["hotels"] = []
    # ② 时间线里的住宿条目
    for dy in (data.get("days") or []):
        tl = dy.get("timeline") or []
        kept = []
        for it in tl:
            cat = str(it.get("category") or "")
            place = str(it.get("place") or "")
            if cat in ("酒店", "住宿", "民宿") or any(w in place for w in _HOTEL_WORDS):
                continue
            kept.append(it)
        dy["timeline"] = kept
    # ③ 顶部说明
    note = _lodging_note(traveler_mode)
    if note:
        hl = str(data.get("headline") or "")
        if note not in hl:
            data["headline"] = (hl + " " + note).strip()


def _postprocess(data: dict[str, Any],
                  days: list[_dt.date]) -> None:
    """★ 后处理：不指望模型自己算对。

    实测两个问题（2026-12-02）：
      1. 同一地点重复出现
      2. 星期几算错（2026-12-12 是周六，模型写"周四"）
    """
    valid = {str(p.get("name")) for p in (data.get("places") or [])}

    for i, dy in enumerate(data.get("days") or []):
        # 星期校正
        d = str(dy.get("date") or "")[:10]
        try:
            day = _dt.date.fromisoformat(d)
        except Exception:       # noqa: BLE001
            day = days[i] if i < len(days) else None
        if day is not None:
            dy["date"] = day.isoformat()
            dy["weekday"] = _WEEKDAY_CN[day.weekday()]

        # 同地点去重（合并相邻的同地点段）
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

        # 标注是否来自候选清单（模型编了就打标）
        for it in merged:
            it["_in_list"] = (str(it.get("place")) in valid) if valid else True
            # ★ 清掉模型爱说的「清单未提供…出发前请核对」——
            #   清单里的地址/营业时间已经给了，这种话只会让用户白操心。
            for fld in ("why", "tip"):
                txt = str(it.get(fld) or "")
                for pat in (
                    r"[；;，,]?\s*清单未(提供|列)[^。；]*[。；]?",
                    r"[；;，,]?\s*清单里(没有|未)[^。；]*[。；]?",
                    r"[；;，,]?\s*出发前(应|需)(核对|确认)[^。；]*[。；]?",
                    r"[；;，,]?\s*因清单未[^。；]*[。；]?",
                ):
                    txt = re.sub(pat, "", txt)
                it[fld] = txt.strip("；;，,。 ")
        dy["timeline"] = merged
    data["days"] = data.get("days") or []
