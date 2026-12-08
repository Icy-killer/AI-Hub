"""个人行程日历 · 智能引擎（关联 / 准备项 / 提醒）。

**这是整个模块的「智能」所在**
-----------------------------
用户要的不是「把日程列出来」，而是：
  · 「开会前帮我准备个 PPT」
  · 「智能提醒」
  · 「智能关联」

所以这里做三件事，**全部有可解释的依据**（每条建议都能说清为什么）：

1. **准备项推断（prep）**
   从会议标题/议题/纪要要点里判断「开会前要准备什么」。
   例：「发布会」→ PPT+样机+演讲稿；「评审」→ 评审材料+数据；「复盘」→ 复盘材料
   → 产出 ``prep_items``（准备项清单）

2. **关联推断（link）**
   把「会前要准备的事」和「会议」连起来：
     prep   —— 要为这件事先准备（开会前做 PPT）
     follow —— 这件事之后要接着做（会后发纪要）
   依据来自**待办内容里提到的会议名**（如「柜机新品会前」）+
   **待办与会议的关键词重合度**。

3. **提醒推断（remind）**
   依据事件的性质决定提前量与提醒理由：
     出发型（有地点）→ 出发前提醒 + 预留路程
     高优先级 → 提前更久
     准备项多 → 提前更多（要留出做 PPT 的时间）
     待办（无时间）→ 按截止日提醒

**为什么不用 AI 做这些**
----------------------
这三类推断都有**确定的规则**（关键字 + 优先级 + 距今时间）。
规则给出的是**稳定、可复现、可解释**的结果；
交给模型会得到「每次建议都不一样」的结果，反而不可信。
AI 用在**别的地方**（见 ``ai_helper.py``：解析口述/截图、生成每日简报）。

**冲突检测**
------------
同一时段有两件事 → 标出来；会议和「要准备的事」时间打架 → 提前预警。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

# ================================================================
# 1. 准备项推断
# ================================================================

#: 会议类型关键词 → 准备项模板
#: （触发词, 准备项列表, 说明）
PREP_RULES: list[tuple[tuple[str, ...], list[str], str]] = [
    (("发布会", "keynote", "发布", "新品上市", "上市"),
     ["PPT：发布会主视觉 + 核心卖点", "样机/演示设备（提前通电、插电测试）",
      "演讲稿（15 分钟版 + 30 分钟版）", "媒体 Q&A 口径与敏感问题预案",
      "背景板/展台物料", "到场名单与座位"],
     "对外发布的会，准备项最重：物料、样机、口径都要齐"),
    (("评审", "评审会", "立项", "复盘", "汇报", "报告"),
     ["汇报 PPT（含结论页与数据页）", "支撑数据（Excel/看板链接）",
      "问题清单与预案（每条问题配一个回答）", "需要拍板的事项与选项",
      "会议纪要模板（当场记录结论）"],
     "评审/汇报类会，重点是「结论 + 数据 + 拍板项」"),
    (("经营分析", "经营会", "月度", "季度", "业绩", "gtm", "分析会"),
     ["经营数据看板（提前更新到最新）", "问题清单与归因",
      "结构/资源调整建议", "下阶段动作与责任人", "各部门进展回顾"],
     "经营分析会，要的是「数据 + 归因 + 动作」"),
    (("周会", "例会", "站会", "早会", "例会"),
     ["上周进展（进展/阻塞/需要支持）", "本周计划", "待决策事项清单"],
     "例会要的是「进展 + 计划 + 需要拍板的」"),
    (("需求", "方案", "设计", "产品"),
     ["需求文档 / 方案说明", "原型或效果图", "技术/成本评估",
      "待决策的问题清单"],
     "方案类会，带文档和原型，别只带嘴"),
    (("谈判", "商务", "客户", "供应商"),
     ["谈判目标与底线", "对方背景与过往合作记录", "报价/条款对比表",
      "让步空间与授权范围"],
     "谈判会，底线和授权要先想清楚"),
    (("招聘", "面试", "评审"),
     ["简历与面试评价表", "面试验收标准", "后续流程安排"],
     "面试类会，重点是「统一评价口径」"),
    (("团建", "聚餐", "年会", "活动"),
     ["地点与人数确认", "物料/礼品", "流程与时间安排"],
     "非正式会也要有人跟"),
]

#: 通用准备项（任何会议都适用）
GENERIC_PREP = ["会议议程与目标（一句话写清这次要定什么）",
                "相关材料提前发出（至少提前 1 天）"]


def infer_prep(title: str, topic: str = "", summary: str = "",
               context: str = "") -> list[dict[str, str]]:
    """从会议信息推断「开会前要准备什么」。

    返回 [{"item": "...", "why": "..."}]。
    """
    blob = " ".join([title or "", topic or "", summary or "", context or ""]).lower()
    out: list[dict[str, str]] = []
    seen: set[str] = set()

    for keys, items, why in PREP_RULES:
        if not any(k.lower() in blob for k in keys):
            continue
        for it in items:
            if it not in seen:
                seen.add(it)
                out.append({"item": it, "why": why})
        break        # 只命中一条规则（最具体的优先，规则按特异度排序）

    if not out:
        out.append({"item": GENERIC_PREP[0], "why": "通用准备项"})
        seen.add(GENERIC_PREP[0])
    for g in GENERIC_PREP:
        if g not in seen:
            seen.add(g)
            out.append({"item": g, "why": "通用准备项"})

    # 议题里明确提到的材料（"PPT"、"样机"、"数据"…）优先提到最前
    def _prio(p: dict[str, str]) -> int:
        t = p["item"]
        for i, kw in enumerate(("ppt", "演示", "样机", "数据", "材料", "报告", "口径")):
            if kw in t.lower():
                return i
        return 9
    out.sort(key=_prio)
    return out


# ================================================================
# 2. 提醒推断
# ================================================================

#: 地点关键词 → 路程分钟（估算）
_TRAVEL_MIN: list[tuple[tuple[str, ...], int]] = [
    (("机场", "航站楼", "t1", "t2", "t3"), 90),
    (("高铁站", "火车站", "动车站"), 45),
    (("客户现场", "工厂", "仓库", "门店"), 60),
    (("总部", "公司", "办公室"), 25),
    (("商场", "超市", "餐厅", "饭店", "咖啡"), 25),
]


def _travel_minutes(location: str) -> int:
    loc = (location or "").lower()
    for keys, mins in _TRAVEL_MIN:
        if any(k in loc for k in keys):
            return mins
    if loc:
        return 30
    return 0


def infer_reminders(ev: dict[str, Any], prep_count: int = 0,
                     now: datetime | None = None) -> list[dict[str, Any]]:
    """给一个事件算提醒。

    返回 [{"fire_at": ISO, "offset_min": 分钟, "reason": "...", "kind": "pre"}]
    """
    now = now or datetime.now()
    out: list[dict[str, Any]] = []

    start_raw = str(ev.get("start_at") or "")
    if not start_raw:
        # 没有时间（待办）：按截止日提醒
        due = str(ev.get("deadline") or "")
        if due:
            for h, reason in ((9 * 60, "当天早上"), (18 * 60, "下班前再确认一次")):
                try:
                    d = datetime.fromisoformat(due) if "T" in due \
                        else datetime.fromisoformat(due + "T09:00")
                except ValueError:
                    continue
                fire = d.replace(hour=h // 60, minute=h % 60)
                if fire > now:
                    out.append({"fire_at": fire.isoformat(timespec="minutes"),
                                "offset_min": 0, "reason": f"待办截止日 · {reason}",
                                "kind": "due"})
        return out

    try:
        start = datetime.fromisoformat(start_raw)
    except ValueError:
        return out

    # ① 出发提醒（有地点 → 预留路程）
    travel = _travel_minutes(str(ev.get("location") or ""))
    if travel:
        fire = start - timedelta(minutes=travel)
        if fire > now:
            out.append({
                "fire_at": fire.isoformat(timespec="minutes"),
                "offset_min": travel,
                "reason": f"出发提醒：去「{ev.get('location')}」约需 {travel} 分钟",
                "kind": "pre",
            })

    # ② 准备提醒（准备项越多 → 越早）
    if prep_count:
        # 每个准备项给 40 分钟，再封顶
        mins = min(24 * 60, prep_count * 40)
        mins = max(60, mins)
        fire = start - timedelta(minutes=mins)
        if fire > now:
            out.append({
                "fire_at": fire.isoformat(timespec="minutes"),
                "offset_min": mins,
                "reason": f"准备提醒：有 {prep_count} 项会前准备（按每项 40 分钟估）",
                "kind": "pre",
            })

    # ③ 高优先级 → 提前 2 小时再看一眼
    if str(ev.get("priority")) == "高":
        fire = start - timedelta(hours=2)
        if fire > now:
            out.append({
                "fire_at": fire.isoformat(timespec="minutes"),
                "offset_min": 120,
                "reason": "高优先级：提前 2 小时过一遍材料",
                "kind": "pre",
            })

    # ④ 无地点无准备项 → 临开始 15 分钟
    if not out:
        fire = start - timedelta(minutes=15)
        if fire > now:
            out.append({
                "fire_at": fire.isoformat(timespec="minutes"),
                "offset_min": 15,
                "reason": "临近开始",
                "kind": "pre",
            })

    out.sort(key=lambda x: x["fire_at"])
    return out


# ================================================================
# 3. 关联推断
# ================================================================

#: 会后要做的事
FOLLOWUP_RULES: list[tuple[tuple[str, ...], list[str], str]] = [
    (("发布会", "上市"),
     ["会后通稿/新闻稿", "媒体素材回收", "销售物料下发", "舆情监测（24h）"],
     "发布会后要收口：通稿、物料、舆情"),
    (("评审", "立项", "方案"),
     ["评审结论纪要（含拍板结论）", "任务拆解到人", "技术方案排期"],
     "评审结束要落结论、拆任务"),
    (("周会", "例会", "站会"),
     ["会议纪要", "待办分发与跟办", "下周一进展检查"],
     "例会固定产出纪要 + 待办分发"),
    (("经营分析", "经营会"),
     ["分析结论与资源调整方案", "下阶段动作清单", "数据跟踪机制"],
     "经营会要落到调整方案"),
    (("谈判", "商务"),
     ["商务纪要（条款确认）", "合同/订单跟进", "交付要求同步"],
     "谈完要落条款"),
]

#: 待办内容里出现的「会议名」→ 关联到对应的日程
#: ★ 2026-11-30 修正：原来的正则太贪婪，会把「在月底精英分析会上讨论」
#:   里的「在月底精英分析会」整段当成会名，导致匹配不到任何真实日程。
#:   现在改成：**先剥掉常见前缀动词/介词**，再取会名。
_MEETING_PREFIX = ("在", "于", "到", "参加", "出席", "参与", "召开", "筹备",
                   "组织", "准备", "跟进", "配合", "支持", "完成", "输出",
                   "同步", "汇报", "梳理", "牵头", "负责", "安排", "确认",
                   "落实", "推进", "启动", "预热", "对齐", "复盘", "评审")


def _extract_meeting_ref(text: str) -> str:
    """从一句话里抽出「会议名」。

    例：
        「与GTM盘点风尊三当前销售情况…柜机新品会前」 → 柜机新品会
        「在月底精英分析会上讨论…」                → 月底精英分析会
        「组织业务、营销、企划前置会」              → 前置会（太泛，不给）
    """
    t = (text or "").strip()
    # 找「XX会/会议/发布会」+ 前后关系词
    m = re.search(
        r"([一-龥A-Za-z0-9]{2,16}?(?:发布会|会议|洽谈会|沟通会|周会|例会|站会|分析会|评审会|复盘会|汇报会|前置会|复盘|评审|发布会|会))"
        r"(?=[前前后上之后以内里]|$|[，。；、\s])",
        t)
    if not m:
        return ""
    ref = m.group(1)
    # 剥掉前缀动词残留
    changed = True
    while changed:
        changed = False
        for p in _MEETING_PREFIX:
            if ref.startswith(p) and len(ref) > len(p) + 1:
                ref = ref[len(p):]
                changed = True
    # 太泛的名字不要（避免乱关联）
    if len(ref) < 3 or ref in ("会议", "会", "前置会", "周会", "例会", "站会"):
        return ""
    return ref


def infer_links(events: list[dict[str, Any]],
                todos: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """推断事件之间的关联。

    两类：
      1. **prep**   待办说「XX会前要做 Y」→ 关联到 XX 会（待办 → 会）
      2. **follow** 会议是「发布会/评审」→ 自动补几条「会后要做的事」

    ★ 2026-11-30 修正：待办的目标「会」不一定在本模块里 ——
      系统日历里大部分条目本身就是**待办**（「[待办] M30 发布会样机出样」），
      所以「会」要同时在 event 和 todo 里找，不能只看 kind='event'。

    返回 [{"from_id":, "to_id":, "kind":, "reason":, "confidence":}]
    """
    links: list[dict[str, Any]] = []
    # 「会」的候选：事件 + 系统日历里的待办（很多会议是以待办形式记的）
    meetings = [e for e in events
                if (e.get("kind") == "event"
                    or "会" in str(e.get("title") or "")
                    or "发布" in str(e.get("title") or "")
                    or "评审" in str(e.get("title") or "")
                    or "会议" in str(e.get("title") or ""))]
    # 去掉明显是纯待办的（没有会议字样的系统待办）
    meetings = [m for m in meetings if _looks_like_meeting(m)]

    for td in todos:
        content = str(td.get("content") or td.get("title") or "")
        ref = str(td.get("meeting_ref") or "")
        if not ref:
            ref = _extract_meeting_ref(content)
        if not ref:
            continue
        for ev in meetings:
            if ev.get("id") == td.get("id"):
                continue          # 别自己关联自己
            title = str(ev.get("title") or "")
            if ref and ref in title:
                links.append({
                    "from_id": td.get("id"),
                    "to_id": ev.get("id"),
                    "kind": "prep",
                    "reason": f"待办「{content[:18]}」要在「{title[:18]}」之前完成",
                    "confidence": 0.85,
                })
                break
            core = re.sub(r"[（(].*?[)）]|[\[\]【】]", "", title)[:6]
            if len(core) >= 3 and core in content and core != ref:
                links.append({
                    "from_id": td.get("id"),
                    "to_id": ev.get("id"),
                    "kind": "prep",
                    "reason": f"待办内容与「{title[:18]}」直接相关",
                    "confidence": 0.6,
                })
                break

    # ---- 会议 → 会后事项（follow）----
    # 只给**真正的会**配会后事项：
    #   系统日历里「[待办] 12/8 发布会 keynote 定稿」这种是**会前的活**，
    #   不是会本身，给它配「会后通稿」是错的。
    for ev in meetings:
        title = str(ev.get("title") or "")
        blob = title.lower()
        is_meeting_itself = (
            ev.get("kind") == "event"
            or bool(re.search(r"(发布会|评审会|复盘会|周会|例会|站会|"
                              r"经营分析会|会议|汇报会)(?![前前后]|前|后)", title))
        )
        if not is_meeting_itself:
            continue
        for keys, items, why in FOLLOWUP_RULES:
            if not any(k.lower() in blob for k in keys):
                continue
            for it in items:
                links.append({
                    "from_id": ev.get("id"),
                    "to_id": None,          # None = 还没建出来的待办
                    "kind": "follow",
                    "reason": why,
                    "confidence": 0.7,
                    "title": f"【会后】{title[:14]} · {it}",
                    "content": it,
                })
            break

    return links


#: 标题里含这些词 → 像一场「会」
_MEETING_WORDS = ("会", "发布会", "评审", "复盘", "汇报", "会议", "洽谈",
                  "沟通会", "周会", "例会", "站会", "发布会")


def _looks_like_meeting(ev: dict[str, Any]) -> bool:
    """这条记录像不像「一场会」（而不是一个纯待办）。"""
    title = str(ev.get("title") or "")
    if not title:
        return False
    if ev.get("kind") == "event":
        return True
    # 系统日历待办：标题里有会议词，且不是「XX前/后」的依赖项
    if any(w in title for w in _MEETING_WORDS):
        if re.search(r"(会|会议|发布会)前|会后", title):
            return False
        return True
    return False


# ================================================================
# 4. 冲突检测
# ================================================================

def detect_conflicts(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """找出时间打架的两件事。

    ★ 2026-11-30 修正：**全日待办不算冲突**。
      macOS 日历把所有「全天/无时间」的待办都塞在 09:00~09:15 这个占位时段，
      如果照单全收，一天有十几个待办就会报出几十条「冲突」——
      全是噪音。真正的冲突只有两种：
        1. 两件**都带地点**的事撞在一起（真撞了）
        2. 一件带地点的事和一件**有时间的事**撞在一起
    """
    out: list[dict[str, Any]] = []
    timed = []
    for e in events:
        s = str(e.get("start_at") or "")
        en = str(e.get("end_at") or "")
        if not s:
            continue
        # 占位性质的待办（系统日历的 09:00~09:15）→ 不算冲突
        if _is_placeholder_slot(e):
            continue
        try:
            st = datetime.fromisoformat(s)
        except ValueError:
            continue
        et = st
        if en:
            try:
                et = datetime.fromisoformat(en)
            except ValueError:
                pass
        if et <= st:
            et = st + timedelta(minutes=30)
        timed.append((st, et, e))

    timed.sort(key=lambda x: x[0])
    for i in range(len(timed)):
        for j in range(i + 1, len(timed)):
            if timed[j][0] >= timed[i][1]:
                break
            a, b = timed[i][2], timed[j][2]
            # 两者都没地点 → 大概率只是同一天的事，不算真冲突
            if not a.get("location") and not b.get("location"):
                continue
            out.append({
                "a_id": a.get("id"),
                "b_id": b.get("id"),
                "a_title": a.get("title"),
                "b_title": b.get("title"),
                "at": timed[j][0].isoformat(timespec="minutes"),
                "severity": "高" if timed[j][0] < timed[i][1] else "中",
            })
    return out


def _is_placeholder_slot(e: dict[str, Any]) -> bool:
    """这条是不是「系统日历给全天待办用的 09:00 占位」。"""
    if e.get("kind") != "todo":
        return False
    if e.get("location"):
        return False
    s = str(e.get("start_at") or "")
    en = str(e.get("end_at") or "")
    if len(s) < 16:
        return False
    # 09:00 开始、15 分钟内结束 → 占位
    if s[11:16] not in ("09:00", "08:59", "00:00"):
        return False
    if en and len(en) >= 16:
        try:
            st = datetime.fromisoformat(s)
            et = datetime.fromisoformat(en)
            if (et - st) > timedelta(minutes=20):
                return False
        except ValueError:
            pass
    return True


# ================================================================
# 5. 今日聚焦：今天最该做什么
# ================================================================

def focus_for_today(events: list[dict[str, Any]], todos: list[dict[str, Any]],
                    now: datetime | None = None,
                    limit: int = 5) -> list[dict[str, Any]]:
    """今天最该做的几件事（按「紧急 × 重要」排）。

    - 会议：越近越靠前；有准备项的额外加权
    - 待办：今天到期 > 已过期 > 本周到期
    """
    now = now or datetime.now()
    today = now.date()
    scored: list[tuple[float, dict[str, Any]]] = []

    for e in events:
        # ★ 不只 kind='event'：系统日历里的待办也带时间，
        #   它们同样是「今天要做的事」。
        if e.get("kind") not in ("event", "todo"):
            continue
        s = str(e.get("start_at") or "")
        if not s:
            continue
        try:
            st = datetime.fromisoformat(s)
        except ValueError:
            continue
        if st.date() != today:
            continue
        mins = (st - now).total_seconds() / 60
        score = 100 - min(80, mins / 3)      # 越近分越高
        if e.get("priority") == "高":
            score += 25
        if e.get("prep_count"):
            score += 10
        # 全天待办的 09:00 占位 → 权重降一档（它们只是「今天要办」，没有先后）
        if _is_placeholder_slot(e):
            score -= 30
        scored.append((score, {
            "kind": "event" if e.get("kind") == "event" else "todo",
            "id": e.get("id"), "title": e.get("title"),
            "at": st.strftime("%H:%M"), "why": _focus_why_event(e, st, now),
        }))

    for t in todos:
        if t.get("status") != "active":
            continue
        due = str(t.get("deadline") or "")
        if not due:
            continue
        try:
            d = date.fromisoformat(due[:10])
        except ValueError:
            continue
        delta = (d - today).days
        if delta > 7:
            continue
        score = 60 - delta * 8
        if delta < 0:
            score += 30                       # 过期了 → 顶上来
        elif delta == 0:
            score += 20
        if t.get("priority") == "高":
            score += 15
        # 有准备项的（= 有会要开）→ 往前排，因为它是「准备 + 开会」的组合
        if t.get("prep_count"):
            score += 12
        # 系统日历的「全天待办」占位（09:00~09:15）→ 权重降一档，
        # 它们只是「今天要办」，但彼此没有先后，不该霸占焦点位。
        if _is_placeholder_slot(t):
            score -= 22
        scored.append((score, {
            "kind": "todo", "id": t.get("id"),
            "title": t.get("title") or t.get("content") or "",
            "at": due[:10], "why": _focus_why_todo(t, delta),
        }))

    scored.sort(key=lambda x: -x[0])
    return [x[1] for x in scored[:limit]]


def _focus_why_event(e: dict[str, Any], st: datetime, now: datetime) -> str:
    bits = []
    mins = int((st - now).total_seconds() / 60)
    if mins <= 0:
        bits.append("正在进行")
    elif mins < 60:
        bits.append(f"{mins} 分钟后开始")
    else:
        bits.append(f"{st.strftime('%H:%M')} 开始")
    if e.get("location"):
        bits.append(str(e["location"]))
    if e.get("prep_count"):
        bits.append(f"有 {e['prep_count']} 项会前准备")
    return " · ".join(bits)


def _focus_why_todo(t: dict[str, Any], delta: int) -> str:
    if delta < 0:
        return f"已过期 {-delta} 天"
    if delta == 0:
        return "今天到期"
    if delta == 1:
        return "明天到期"
    return f"{delta} 天后到期"
