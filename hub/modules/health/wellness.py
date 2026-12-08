"""健康医疗 · ★ 康养方案（吃饭 + 运动）与快捷录入。

**为什么要有这一层**
------------------
用户原话：

    「健康总览、趋势指标就是一个事情，怎么加上一个日常吃饭、运动的
      康养方案和跟进，包括让我更快捷的录入体重、血压等信息」

所以这里补三块：
    ① **康养方案** —— 基于 `health_members` + 最近 metrics/log 生成
       「每日饮食建议（早/午/晚/加餐）」+「运动建议（类型/时长/强度/频率）」
    ② **落地跟进** —— 方案落 `health_plans` / `health_meals` / `health_tasks`，
       打卡复用 tasks 机制（status: pending → done）
    ③ **快捷录入** —— 体重 / 血压 / 心率 / 体温，一步输入即存，
       并支持批量补录历史

**原则：数据驱动，不编造**
------------------------
- 每条建议都必须能指回**真实数据**（指标值 / 记录条数 / 档案字段）
- 没有数据 → 明说「还没有记录」，给最小可行动作，**不填假数字**
- 数值**不诊断**：超范围只写「建议复查 / 咨询医生」，不下结论

**信任边界**
------------
- 饮食/运动建议来自**规则层**（阈值来自公开指南口径）
- AI 只负责把结论说成人话（见 server 的 /api/overview/ai-summary）
- 药物相关内容**只记录与提醒**，不给剂量建议
- 所有输出统一带「AI 建议，仅供参考，不构成医疗诊断」
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from typing import Any

from hub.modules.health import store

# ================================================================
# 1. 快捷录入 —— 支持的指标
# ================================================================
#: 快捷录入条上直接能填的 4 个指标 + 血压（2 个数值合成一条记录）
#: key → (显示名, 单位, 录入提示, 录入姿势/时间提示)
QUICK_ENTRY_SPECS: dict[str, tuple[str, str, str, str]] = {
    "weight":     ("体重", "kg", "晨起空腹、如厕后称", "固定在晨起空腹、如厕后测，波动才有可比性"),
    "sbp":        ("收缩压", "mmHg", "静坐 5 分钟后测", "安静坐 5 分钟、上臂与心脏同高再测"),
    "dbp":        ("舒张压", "mmHg", "与收缩压同一次量", "和收缩压同一次测量，不要分开测"),
    "resting_hr": ("心率", "次/分", "静息 5 分钟后数", "静坐 5 分钟后再数，避免刚运动完"),
    "temp":       ("体温", "℃", "腋下测 5 分钟", "固定同一时段测，才有可比性"),
}

#: 血压是一个「组合录入」—— 一次填两个值，写两条 log
BLOOD_PRESSURE = ("sbp", "dbp")

#: 录入提示（不诊断，只提醒测量条件）
ENTRY_TIPS: list[str] = [
    "体重固定在晨起空腹、如厕后称，波动才有可比性",
    "血压安静坐 5 分钟、上臂与心脏同高再测，同一次量收缩压和舒张压",
    "心率静坐 5 分钟后再数，避免刚运动完",
    "体温固定同一时段测（建议晨起）",
]

#: 各指标的录入区间提示（**只提示是否需要复查，不下诊断**）
#: key → (提醒下限, 提醒上限, 超范围的温和提示)
RANGE_HINTS: dict[str, tuple[float, float, str]] = {
    "weight":     (0, 0, ""),          # 体重没有通用上下限 → 不提示
    "sbp":        (90, 139, "这个值偏高，建议隔几天在同样条件下复测一次；"
                             "若持续偏高请咨询医生"),
    "dbp":        (60, 89,  "这个值偏高，建议隔几天在同样条件下复测一次；"
                             "若持续偏高请咨询医生"),
    "resting_hr": (55, 85,  "这个值偏高或偏低，建议在安静状态下复测；"
                             "若持续偏离请咨询医生"),
    "temp":       (36.0, 37.3, "这个体温偏高或偏低，建议复测；"
                                "若持续异常请咨询医生"),
}

#: 免责声明（**所有前端展示的地方都要带**）
DISCLAIMER = "AI 建议，仅供参考，不构成医疗诊断"


# ================================================================
# 2. 内部工具
# ================================================================
def _today() -> str:
    return date.today().isoformat()


def _num(x: Any) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def _member(member_id: int) -> dict[str, Any]:
    return store.get_member(member_id) or {}


def _recent_logs(member_id: int, days: int = 30) -> list[dict[str, Any]]:
    """最近 N 天的连续记录（倒序）。"""
    since = (date.today() - timedelta(days=days)).isoformat()
    rows = store.list_metric_logs(member_id, "", since, _today())
    return list(reversed(rows))


def _latest_by_key(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """从（倒序）记录里取每个 key 的最新一条。"""
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        k = str(r.get("metric_key") or "")
        if k and k not in out:
            out[k] = r
    return out


def _history_by_key(rows: list[dict[str, Any]]) -> dict[str, list[float]]:
    """每个 key 的历史数值序列（时间正序）。"""
    out: dict[str, list[float]] = {}
    for r in reversed(rows):
        k = str(r.get("metric_key") or "")
        if not k:
            continue
        out.setdefault(k, []).append(_num(r.get("value")))
    return out


def _evidence(pool: dict[str, list[float]], key: str) -> dict[str, Any]:
    """给建议挂上「数据依据」—— 建议必须能指回真实记录。"""
    vals = pool.get(key) or []
    if not vals:
        return {"key": key, "count": 0, "note": "还没有记录"}
    return {
        "key": key,
        "count": len(vals),
        "latest": vals[-1],
        "avg": round(sum(vals) / len(vals), 1),
        "min": min(vals),
        "max": max(vals),
    }


# ================================================================
# 3. 饮食建议（早 / 午 / 晚 / 加餐）
# ================================================================
#: 饮食侧要看的真实指标 → 触发哪条规则
def _diet_rules(member: dict[str, Any],
                pool: dict[str, list[float]],
                latest: dict[str, dict[str, Any]],
                chronic: str) -> list[dict[str, Any]]:
    """从真实数据里推出饮食规则。**每条都带 reason（数据依据）**。"""
    rules: list[dict[str, Any]] = []

    # 体重 / BMI —— 决定总量
    w = pool.get("weight") or []
    if w:
        last = w[-1]
        if last >= 24:
            rules.append({
                "id": "calorie_cut",
                "why": "最近记录的体重 %.1f kg（%d 次记录）" % (last, len(w)),
                "meals": ["早餐", "午餐", "晚餐"],
                "advice": "每餐主食减到平时的三分之二，先减量不减蛋白",
            })
        elif last and last < 0:
            pass
    else:
        rules.append({
            "id": "calorie_unknown",
            "why": "还没有体重记录",
            "meals": ["早餐", "午餐", "晚餐", "加餐"],
            "advice": "先记一次体重，再定每天的量；现在按「一半主食 + 一份蛋白 + 两拳蔬菜」吃",
        })

    # 血压 —— 减钠
    sbp = pool.get("sbp") or []
    if sbp and sbp[-1] >= 140:
        rules.append({
            "id": "low_sodium",
            "why": "最近记录的收缩压 %.0f mmHg（%d 次记录）" % (sbp[-1], len(sbp)),
            "meals": ["早餐", "午餐", "晚餐"],
            "advice": "每天食盐控制在 5 g 以内：腌菜、酱料、加工肉先减",
        })

    # 尿酸 —— 限嘌呤
    ua = pool.get("ua") or []
    if ua and ua[-1] >= 420:
        rules.append({
            "id": "low_purine",
            "why": "最近记录的尿酸 %.0f μmol/L（%d 次记录）" % (ua[-1], len(ua)),
            "meals": ["早餐", "午餐", "晚餐", "加餐"],
            "advice": "动物内脏、浓汤、啤酒先停；奶、蛋、豆制品正常吃",
        })

    # 饮水 / 钠 —— 来自连续记录
    water = pool.get("water_ml") or []
    if water:
        avg = sum(water) / len(water)
        if avg < 1500:
            rules.append({
                "id": "more_water",
                "why": "最近日均饮水 %.0f ml（%d 次记录）" % (avg, len(water)),
                "meals": ["早餐", "午餐", "晚餐", "加餐"],
                "advice": "每餐前喝 300 ml 温水，全天凑够 1500 ml",
            })
    sodium = pool.get("sodium_mg") or []
    if sodium:
        avg_s = sum(sodium) / len(sodium)
        if avg_s > 2000:
            rules.append({
                "id": "less_sodium",
                "why": "最近日均钠摄入 %.0f mg（%d 次记录）" % (avg_s, len(sodium)),
                "meals": ["早餐", "午餐", "晚餐"],
                "advice": "把酱油换成醋、汤汁不泡饭；加工食品看钠含量",
            })

    # 慢性病 —— 只按档案里已填写的字段，不猜
    if chronic:
        for c in [x.strip() for x in chronic.replace("，", ",").split(",") if x.strip()]:
            if "糖尿病" in c or "血糖" in c:
                rules.append({
                    "id": "steady_sugar",
                    "why": "档案里记录的慢性病：%s" % c,
                    "meals": ["早餐", "午餐", "晚餐", "加餐"],
                    "advice": "主食粗细搭配、不喝含糖饮料；餐后走 10 分钟",
                })
            elif "高血压" in c or "血压" in c:
                rules.append({
                    "id": "dpotassium",
                    "why": "档案里记录的慢性病：%s" % c,
                    "meals": ["早餐", "午餐", "晚餐"],
                    "advice": "多吃深色蔬菜补钾，少吃腌制品",
                })
            elif "血脂" in c or "高脂" in c:
                rules.append({
                    "id": "low_fat",
                    "why": "档案里记录的慢性病：%s" % c,
                    "meals": ["早餐", "午餐", "晚餐"],
                    "advice": "换成蒸煮炖、每周吃 2 次深海鱼",
                })
    return rules


#: 四餐模板 —— 规则不命中时的基础骨架
MEAL_TEMPLATE: list[dict[str, Any]] = [
    {"meal_type": "早餐", "base": "1 个鸡蛋 + 1 杯牛奶/无糖豆浆 + 1 份全麦主食 + 1 份水果",
     "kcal": 400},
    {"meal_type": "午餐", "base": "1 掌心瘦肉或鱼 + 1 拳米饭 + 2 拳蔬菜",
     "kcal": 550},
    {"meal_type": "晚餐", "base": "1 掌心蛋白 + 1 拳薯类/杂粮 + 2 拳蔬菜",
     "kcal": 450},
    {"meal_type": "加餐", "base": "1 份水果 或 1 小把原味坚果（不饿就不用加）",
     "kcal": 150},
]


def build_diet_plan(member_id: int) -> dict[str, Any]:
    """★ 生成每日饮食建议（早/午/晚/加餐），数据驱动。"""
    member = _member(member_id)
    rows = _recent_logs(member_id, 30)
    pool = _history_by_key(rows)
    latest = _latest_by_key(rows)
    chronic = str(member.get("chronic") or "")

    rules = _diet_rules(member, pool, latest, chronic)

    # 每餐把命中的规则叠加到模板上
    by_meal: dict[str, list[dict[str, Any]]] = {}
    for r in rules:
        for mt in r["meals"]:
            by_meal.setdefault(mt, []).append(r)

    meals: list[dict[str, Any]] = []
    for tpl in MEAL_TEMPLATE:
        hit = by_meal.get(tpl["meal_type"], [])
        lines = [tpl["base"]]
        for r in hit:
            lines.append(r["advice"])
        meals.append({
            "meal_type": tpl["meal_type"],
            "suggestion": "；".join(lines),
            "kcal": tpl["kcal"],
            "reasons": [{"id": r["id"], "why": r["why"]} for r in hit],
        })

    # 今日总热量（按体重粗算，只在有体重时给）
    kcal_total = sum(m["kcal"] for m in meals)
    w = pool.get("weight") or []
    if w:
        kcal_total = int(w[-1] * 25)

    return {
        "member_id": member_id,
        "meals": meals,
        "kcal_total": kcal_total,
        "rules": [{"id": r["id"], "why": r["why"], "advice": r["advice"]} for r in rules],
        "evidence": {
            "weight": _evidence(pool, "weight"),
            "sbp": _evidence(pool, "sbp"),
            "ua": _evidence(pool, "ua"),
            "water_ml": _evidence(pool, "water_ml"),
            "sodium_mg": _evidence(pool, "sodium_mg"),
            "chronic": chronic or "（档案未填慢性病）",
            "log_days": len({str(r.get("measured_at") or "")[:10] for r in rows}),
        },
        "disclaimer": DISCLAIMER,
    }


# ================================================================
# 4. 运动建议（类型 / 时长 / 强度 / 频率）
# ================================================================
#: 强度定义（用「能说话但不能唱歌」这类可自测的描述，不给医学分级）
INTENSITY_LEVELS = [
    {"key": "light", "name": "轻", "test": "能正常唱歌，不觉得累",
     "hr": "不用刻意加速，心率不明显上升"},
    {"key": "moderate", "name": "中等", "test": "能说话但不能唱歌",
     "hr": "微微出汗，说话开始变短"},
    {"key": "vigorous", "name": "偏强", "test": "说不出完整句子",
     "hr": "呼吸明显加快"},
]


def _activity_rules(member: dict[str, Any],
                    pool: dict[str, list[float]],
                    chronic: str) -> list[dict[str, Any]]:
    rules: list[dict[str, Any]] = []

    steps = pool.get("steps") or []
    if steps:
        avg = sum(steps) / len(steps)
        if avg < 4000:
            rules.append({
                "id": "step_base",
                "why": "最近日均步数 %.0f 步（%d 次记录）" % (avg, len(steps)),
                "exercise": "每天快走 20 分钟（可拆成 2 次 10 分钟），目标先到 6000 步",
                "minutes": 20, "intensity": "light", "times": 1,
            })
        elif avg < 8000:
            rules.append({
                "id": "step_more",
                "why": "最近日均步数 %.0f 步（%d 次记录），离 8000 步还差一段"
                       % (avg, len(steps)),
                "exercise": "每天快走 30 分钟，目标 8000 步",
                "minutes": 30, "intensity": "moderate", "times": 1,
            })
        else:
            rules.append({
                "id": "step_keep",
                "why": "最近日均步数 %.0f 步（%d 次记录），已达标" % (avg, len(steps)),
                "exercise": "保持每天 8000 步以上；每周加 2 次力量练习",
                "minutes": 30, "intensity": "moderate", "times": 7,
            })
    else:
        rules.append({
            "id": "step_unknown",
            "why": "还没有步数记录",
            "exercise": "先从每天 20 分钟快走开始；先记一次步数再调整",
            "minutes": 20, "intensity": "light", "times": 7,
        })

    ex = pool.get("exercise_min") or []
    if ex:
        avg = sum(ex) / len(ex)
        rules.append({
            "id": "exercise_log",
            "why": "最近日均运动 %.0f 分钟（%d 次记录）" % (avg, len(ex)),
            "exercise": "按最近的中等强度运动时长再往上加 5 分钟，或多 1 次",
            "minutes": int(avg) + 5, "intensity": "moderate", "times": 3,
        })

    # 慢性病 —— 只提示「先问医生」，不给运动处方
    if chronic:
        for c in [x.strip() for x in chronic.replace("，", ",").split(",") if x.strip()]:
            rules.append({
                "id": "chronic_check",
                "why": "档案里记录的慢性病：%s" % c,
                "exercise": "开始规律运动前，先咨询你的医生适合的强度和项目",
                "minutes": 0, "intensity": "light", "times": 0,
                "caution": True,
            })
    return rules


def build_exercise_plan(member_id: int) -> dict[str, Any]:
    """★ 生成运动建议（类型 / 时长 / 强度 / 频率）。"""
    member = _member(member_id)
    rows = _recent_logs(member_id, 30)
    pool = _history_by_key(rows)
    chronic = str(member.get("chronic") or "")

    rules = _activity_rules(member, pool, chronic)
    main = [r for r in rules if not r.get("caution") and r.get("minutes")]
    cautions = [r for r in rules if r.get("caution")]

    minutes = max([r["minutes"] for r in main], default=20)
    intensity = "moderate" if any(r.get("intensity") == "moderate" for r in main) else "light"
    times = max([r.get("times", 1) for r in main], default=7)
    level = next((x for x in INTENSITY_LEVELS if x["key"] == intensity), INTENSITY_LEVELS[0])

    return {
        "member_id": member_id,
        "exercise": {
            "type": "快走（可换成慢跑、游泳、骑行）",
            "minutes": minutes,
            "intensity": intensity,
            "intensity_name": level["name"],
            "intensity_test": level["test"],
            "times_per_week": times,
            "summary": "每次 %d 分钟 · 强度「%s」· 每周 %d 次"
                       % (minutes, level["name"], times),
        },
        "rules": [{"id": r["id"], "why": r["why"], "exercise": r["exercise"]}
                  for r in rules],
        "cautions": [{"id": r["id"], "why": r["why"], "advice": r["exercise"]}
                     for r in cautions],
        "evidence": {
            "steps": _evidence(pool, "steps"),
            "exercise_min": _evidence(pool, "exercise_min"),
            "sleep_hours": _evidence(pool, "sleep_hours"),
            "chronic": chronic or "（档案未填慢性病）",
        },
        "disclaimer": DISCLAIMER,
    }


# ================================================================
# 5. 康养方案（合并视图）
# ================================================================
def build_wellness_plan(member_id: int) -> dict[str, Any]:
    """★ 康养方案：吃饭 + 运动 + 跟进清单。"""
    member = _member(member_id)
    diet = build_diet_plan(member_id)
    ex = build_exercise_plan(member_id)

    # 跟进清单 —— 复用 tasks 机制（health_tasks.category = 饮食 / 运动）
    followups: list[dict[str, Any]] = []
    for m in diet["meals"]:
        followups.append({
            "title": "%s：%s" % (m["meal_type"], m["suggestion"].split("；")[0]),
            "category": "饮食",
            "why": "；".join(r["why"] for r in m["reasons"]) or "每日基础饮食结构",
        })
    followups.append({
        "title": "运动 %d 分钟 · %s" % (ex["exercise"]["minutes"], ex["exercise"]["type"]),
        "category": "运动",
        "why": "；".join(r["why"] for r in ex["rules"]) or "每周基础活动量",
    })
    followups.append({
        "title": "记录今天的体重与血压",
        "category": "其他",
        "why": "有记录才能调整方案",
    })

    return {
        "member_id": member_id,
        "member": {"name": member.get("name", ""),
                   "relation": member.get("relation", ""),
                   "age": _age(member.get("birthday"))},
        "diet": diet,
        "exercise": ex,
        "followups": followups,
        "generated_on": _today(),
        "disclaimer": DISCLAIMER,
    }


def _age(birthday: Any) -> int:
    try:
        b = datetime.strptime(str(birthday)[:10], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return 0
    return date.today().year - b.year - ((date.today().month, date.today().day)
                                         < (b.month, b.day))


# ================================================================
# 6. 落地：写入 meals / tasks / plans
# ================================================================
def apply_wellness_plan(member_id: int, with_meals: bool = True,
                        with_tasks: bool = True,
                        with_plan: bool = True) -> dict[str, Any]:
    """★ 把康养方案落到库里（可打卡跟进）。

    - meals  → health_meals（当天的饮食建议，作为「今日餐单」）
    - tasks  → health_tasks（跟进打卡项，status=pending）
    - plans  → health_plans（方案本体，含证据）
    """
    plan = build_wellness_plan(member_id)
    out: dict[str, Any] = {"meal_ids": [], "task_ids": [], "plan_id": 0}

    # ★★★ 2026-12-06：★ 幂等保护（★ 之前每次点「生成今日打卡项」都新增一份）
    #   今天已经有康养餐单 / 打卡项 / 方案 → ★ 跳过对应部分，★ 不重复写。
    #   ★ 前端会显示「今天已生成过（跳过重复）」，★ 用户知道发生了什么。
    today = _today()
    _skip: dict[str, bool] = {"meals": False, "tasks": False, "plan": False}

    if with_meals:
        try:
            _today_meals = store.list_meals(member_id, today, today)
        except Exception:
            _today_meals = []
        if _today_meals:
            _skip["meals"] = True
            out["meal_ids"] = [int(m.get("id") or 0) for m in _today_meals]

    if with_tasks:
        # ★ 按**康养方案的标题特征**匹配（★ why 里没有「康养」二字，★ 不能靠它）
        #   康养 followups 的标题特征：早餐/午餐/晚餐/加餐/运动/记录今天的体重
        _WL_TITLES = ("早餐：", "午餐：", "晚餐：", "加餐：", "运动 ")
        try:
            _today_tasks = [
                t for t in store.list_tasks(member_id)
                if str(t.get("due_at") or "")[:10] == today
                and (str(t.get("title") or "").startswith(_WL_TITLES)
                     or str(t.get("title") or "").find("记录今天的体重") >= 0)]
        except Exception:
            _today_tasks = []
        if _today_tasks:
            _skip["tasks"] = True
            out["task_ids"] = [int(t.get("id") or 0) for t in _today_tasks]

    if with_plan:
        try:
            _plans = store.list_plans(member_id)
        except Exception:
            _plans = []
        _hit = next((pl for pl in _plans
                     if str(pl.get("title") or "").startswith("康养方案")), None)
        if _hit:
            _skip["plan"] = True
            out["plan_id"] = int(_hit.get("id") or 0)

    out["skipped"] = {k: v for k, v in _skip.items() if v}
    out["skipped_hint"] = ("今天已生成过康养方案，"
                           "已跳过重复部分（★ 未新增记录）") if any(_skip.values()) else ""

    if with_meals and not _skip["meals"]:
        for m in plan["diet"]["meals"]:
            mid = store.add_meal(member_id, {
                "eaten_at": _today(),
                "meal_type": m["meal_type"],
                "description": m["suggestion"],
                "foods": [],
                "kcal": m["kcal"],
                "protein": 0, "carb": 0, "fat": 0,
                "confidence": "",
                "note": "康养方案生成（AI 建议，仅供参考，不构成医疗诊断）",
            })
            out["meal_ids"].append(mid)

    if with_tasks and not _skip["tasks"]:
        due = _today()
        for f in plan["followups"]:
            tid = store.upsert_task(member_id, {
                "title": f["title"],
                "category": f["category"],
                "due_at": due,
                "tier": "P2",
                "department": "",
                "why": f["why"],
                "status": "pending",
                "result": "",
            })
            out["task_ids"].append(tid)

    if with_plan and not _skip["plan"]:
        pid = store.upsert_plan(member_id, {
            "title": "康养方案 · %s" % (plan["member"]["name"] or "本人"),
            "tier": "LIFETIME",
            "risk_level": "",
            "summary": "吃饭：%s ｜ 运动：%s" % (
                "；".join(m["suggestion"].split("；")[0] for m in plan["diet"]["meals"]),
                plan["exercise"]["exercise"]["summary"]),
            "actions": plan["followups"],
            "evidence": {
                "diet": plan["diet"]["evidence"],
                "exercise": plan["exercise"]["evidence"],
                "disclaimer": DISCLAIMER,
            },
        })
        out["plan_id"] = pid

    out["plan"] = plan
    return out


# ================================================================
# 7. 快捷录入（一步输入即存）
# ================================================================
def _hint_for(key: str, value: float) -> str:
    """超范围只提示「建议复查/咨询医生」，**不下结论**。"""
    spec = RANGE_HINTS.get(key)
    if not spec:
        return ""
    lo, hi, msg = spec
    if not lo and not hi:
        return ""
    if (lo and value < lo) or (hi and value > hi):
        return msg
    return ""


def quick_entry(member_id: int, data: dict[str, Any]) -> dict[str, Any]:
    """★ 快捷录入：体重 / 血压 / 心率 / 体温，一步输入即存。

    支持：
      - 单条：{"weight": 62.5}
      - 血压：{"sbp": 128, "dbp": 82} → 写两条 log
      - 批量：{"items": [{"date": "2026-12-01", "weight": 63.1}, ...]}
    """
    items_in = data.get("items")
    if isinstance(items_in, list) and items_in:
        written: list[dict[str, Any]] = []
        for it in items_in:
            if not isinstance(it, dict):
                continue
            res = _quick_entry_one(member_id, it)
            written.extend(res["written"])
        return {"ok": True, "written": written,
                "count": len(written), "disclaimer": DISCLAIMER}

    res = _quick_entry_one(member_id, data)
    return {"ok": True, "written": res["written"],
            "count": len(res["written"]),
            "hints": res["hints"], "disclaimer": DISCLAIMER}


def _quick_entry_one(member_id: int, data: dict[str, Any]) -> dict[str, Any]:
    """写一条（或一组）连续指标。"""
    measured_at = str(data.get("date") or data.get("measured_at")
                      or _today())[:16]
    source = str(data.get("source") or "manual")
    note = str(data.get("note") or "")
    written: list[dict[str, Any]] = []
    hints: list[str] = []

    for key, (name, unit, _hint, tip) in QUICK_ENTRY_SPECS.items():
        if key not in data:
            continue
        raw = data.get(key)
        if raw is None or raw == "":
            continue
        try:
            value = float(raw)
        except (TypeError, ValueError):
            continue
        if value == 0 and key != "temp":
            continue
        lid = store.add_metric_log(member_id, {
            "metric_key": key,
            "value": value,
            "unit": unit,
            "measured_at": measured_at,
            "source": source,
            "note": note or tip,
        })
        written.append({"id": lid, "key": key, "name": name,
                        "value": value, "unit": unit,
                        "measured_at": measured_at})
        h = _hint_for(key, value)
        if h:
            hints.append({"key": key, "name": name, "value": value,
                          "unit": unit, "hint": h})

    return {"written": written, "hints": hints}


def quick_entry_specs() -> dict[str, Any]:
    """前端快捷录入条要用的元信息。"""
    return {
        "specs": [
            {"key": k, "name": v[0], "unit": v[1], "placeholder": v[2], "tip": v[3]}
            for k, v in QUICK_ENTRY_SPECS.items()
        ],
        "tips": ENTRY_TIPS,
        "blood_pressure": list(BLOOD_PRESSURE),
        "disclaimer": DISCLAIMER,
    }


# ================================================================
# 8. 健康总览（趋势合并进同一张卡）—— AI 解读摘要的数据侧
# ================================================================
def overview_facts(member_id: int) -> dict[str, Any]:
    """★ 喂给 AI 解读的**真实事实包**（只放真实记录，不放结论）。

    AI 拿到这些数字后写「人话」；不在这个包里出现的东西，AI 不该编。
    """
    member = _member(member_id)
    rows = _recent_logs(member_id, 30)
    pool = _history_by_key(rows)
    latest = _latest_by_key(rows)

    facts: dict[str, Any] = {
        "member": {
            "name": member.get("name", ""),
            "relation": member.get("relation", ""),
            "gender": member.get("gender", ""),
            "age": _age(member.get("birthday")),
            "height_cm": _num(member.get("height_cm")),
            "chronic": member.get("chronic", ""),
            "allergies": member.get("allergies", ""),
        },
        "log_days": len({str(r.get("measured_at") or "")[:10] for r in rows}),
        "metrics": {},
    }
    for key in ("weight", "sbp", "dbp", "resting_hr", "sleep_hours",
                "steps", "water_ml", "exercise_min", "waist"):
        ev = _evidence(pool, key)
        if ev.get("count"):
            ev["name"] = QUICK_ENTRY_SPECS.get(key, ("", ""))[0] or key
            if key in QUICK_ENTRY_SPECS:
                ev["unit"] = QUICK_ENTRY_SPECS[key][1]
            facts["metrics"][key] = ev

    # 体检指标（health_metrics）里最近一年的异常项
    try:
        mets = store.list_metrics(member_id)
    except Exception:      # noqa: BLE001
        mets = []
    abnormal = []
    for m in mets:
        if m.get("flag") and m["flag"] != "normal":
            abnormal.append({"name": m.get("name"), "value": m.get("value"),
                             "unit": m.get("unit"), "date": m.get("date"),
                             "flag": m.get("flag"),
                             "ref": "%s ~ %s" % (m.get("ref_low"), m.get("ref_high"))})
    facts["abnormal_exam_metrics"] = abnormal[:20]
    facts["exam_count"] = len(mets)
    return facts
