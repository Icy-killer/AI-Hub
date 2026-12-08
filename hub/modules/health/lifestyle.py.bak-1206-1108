"""健康医疗 · ★ 生活化总览（四象限）。

**为什么要有这一层**
------------------
用户原话：

    「给出的总览更多是用药，比如睡觉、饮食、运动之类更加平缓有效
      生活化的方式没有」

所以总览不再主打「用药」，而是**四象限 + 用药**：

    ① 睡眠   时长 / 作息规律（对比档案里的工作时间）
    ② 饮食   饮水 / 嘌呤·钾·钠 / 少油少盐
    ③ 运动   步数 / 运动量 / 久坐 / 每周目标
    ④ 情绪与压力
    ⑤ 用药（第五项，不是主角）

**原则：每条建议必须可执行**
--------------------------
「注意休息」「适当运动」这种废话一律禁止。规则层给出的每条建议
都必须带**数字、频次或时段**，否则不写进结果里。

**信任边界**
------------
- 四象限的**分数与结论由规则算**（基于真实记录 + 指南阈值）
- AI 只负责把结论说清楚，不改分数
- 缺数据时明确说「还没有记录」，并给出**最小可行记录动作**
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from typing import Any

from hub.modules.health import store

# ================================================================
# 1. 指标定义（连续记录的 key）
# ================================================================
#: key → (显示名, 单位, 达标下限, 达标上限, 日志里的默认来源说明)
LOG_METRIC_SPECS: dict[str, tuple[str, str, float, float, str]] = {
    "weight":      ("体重", "kg", 0, 0, "晨起空腹、如厕后"),
    "waist":       ("腰围", "cm", 0, 90, "脐水平、自然呼气末"),
    "bmi":         ("BMI", "", 18.5, 23.9, "体重 ÷ 身高²"),
    "sbp":         ("收缩压", "mmHg", 90, 139, "静坐 5 分钟后"),
    "dbp":         ("舒张压", "mmHg", 60, 89, "静坐 5 分钟后"),
    "sleep_hours": ("睡眠时长", "h", 7, 9, "躺下到醒来的实际时长"),
    "bed_time":    ("入睡时间", "", 0, 0, "23:30 前入睡记为 23.5"),
    "steps":       ("步数", "步", 8000, 15000, "手机自带计步"),
    "exercise_min": ("运动时长", "min", 30, 150, "中等强度累计"),
    "water_ml":    ("饮水量", "ml", 1500, 3500, "高尿酸目标 ≥2000"),
    "sodium_mg":   ("钠摄入", "mg", 0, 2000, "约等于食盐克数 × 2000"),
    "kcal_in":     ("摄入热量", "kcal", 0, 0, "按饮食记录累计"),
    "mood":        ("情绪状态", "分", 3, 5, "1 很差 → 5 很好"),
    "stress":      ("压力水平", "分", 0, 3, "0 无压力 → 3 极高"),
    "resting_hr":  ("静息心率", "次/分", 55, 85, "晨起未起床时"),
}

#: 四象限定义
QUADRANTS: list[dict[str, Any]] = [
    {"key": "sleep", "name": "睡眠", "emoji": "🌙",
     "desc": "时长 · 规律性 · 恢复感"},
    {"key": "diet", "name": "饮食", "emoji": "🥗",
     "desc": "饮水 · 钠 · 嘌呤 · 热量"},
    {"key": "activity", "name": "运动", "emoji": "🏃",
     "desc": "步数 · 运动量 · 久坐"},
    {"key": "mood", "name": "情绪与压力", "emoji": "🧘",
     "desc": "情绪分 · 压力分 · 恢复"},
]


def metric_name(key: str) -> str:
    spec = LOG_METRIC_SPECS.get(key)
    return spec[0] if spec else key


def metric_unit(key: str) -> str:
    spec = LOG_METRIC_SPECS.get(key)
    return spec[1] if spec else ""


# ================================================================
# 2. 合并体检指标与连续记录
# ================================================================
def merged_series(member_id: int) -> dict[str, list[dict[str, Any]]]:
    """把「体检指标」与「连续记录」合并成同一条时间轴。

    ★ 这是用户要求的「持续记录关键人信息」的落点：
      体重可以在体检里出现，也可以在每天的日志里出现 ——
      合起来才是完整曲线。

    体检指标 → code（bmi / ua / ldl …）
    日志指标 → metric_key（weight / sleep_hours / steps …）
    两边都能落到同一个 key 上（体重/BMI），按日期去重合并。
    """
    out: dict[str, list[dict[str, Any]]] = {}

    # ---- 体检指标 ----
    for m in store.list_metrics(member_id):
        code = str(m.get("code") or "")
        if not code:
            continue
        val = float(m.get("value") or 0)
        if not val:
            continue
        out.setdefault(code, []).append({
            "date": str(m.get("date") or ""),
            "value": val,
            "unit": m.get("unit") or "",
            "flag": m.get("flag") or "normal",
            "ref_low": float(m.get("ref_low") or 0),
            "ref_high": float(m.get("ref_high") or 0),
            "ref_text": m.get("ref_text") or "",
            "source": "exam",
            "name": m.get("name") or metric_name(code),
        })

    # ---- 连续记录 ----
    for lg in store.list_metric_logs(member_id):
        key = str(lg.get("metric_key") or "")
        if not key:
            continue
        val = float(lg.get("value") or 0)
        out.setdefault(key, []).append({
            "date": str(lg.get("measured_at") or "")[:10],
            "value": val,
            "unit": lg.get("unit") or metric_unit(key),
            "flag": "normal",
            "ref_low": 0.0,
            "ref_high": 0.0,
            "ref_text": "",
            "source": lg.get("source") or "manual",
            "note": lg.get("note") or "",
            "name": metric_name(key),
        })

    # ---- 按日期排序 + 同日去重（日志优先，它更细）----
    for k in list(out):
        rows = sorted(out[k], key=lambda r: str(r["date"]))
        dedup: dict[str, dict[str, Any]] = {}
        for r in rows:
            dedup[str(r["date"])] = r     # 后写入的覆盖 → 日志覆盖体检
        out[k] = [dedup[d] for d in sorted(dedup)]
    return out


def latest_of(series: dict[str, list[dict[str, Any]]],
              key: str) -> dict[str, Any] | None:
    rows = series.get(key) or []
    return rows[-1] if rows else None


def series_stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """一条序列的统计：最新、均值、变化、区间。

    ★ **速率用「近 90 天窗口」算**，不是全序列：
      体重这类指标既有体检点（一年一次）又有每日记录，
      全序列斜率会被三年前的体检值拉平，得出「速率几乎为零」的错误结论。
      真实的管理场景看的是**当前趋势**。
    """
    if not rows:
        return {}
    vals = [float(r["value"]) for r in rows]
    last = rows[-1]
    first = rows[0]
    n = len(vals)
    avg = sum(vals) / n

    # ---- 速率窗口：近 90 天（不足则用全序列）----
    win = [r for r in rows if str(r["date"])[:10] >= _cutoff(90)]
    if len(win) < 2:
        win = rows
    w_first, w_last = win[0], win[-1]
    w_span = _days_between(str(w_first["date"]), str(w_last["date"]))
    if w_span <= 0:
        w_span = max(1, len(win) - 1)
    slope = (float(w_last["value"]) - float(w_first["value"])) / w_span
    slope_week = slope * 7

    return {
        "count": n,
        "latest": last,
        "first": first,
        "avg": round(avg, 2),
        "min": min(vals),
        "max": max(vals),
        "delta": round(vals[-1] - vals[0], 2),
        # 近期窗口的变化（用于速率判断）
        "recent_delta": round(float(w_last["value"]) - float(w_first["value"]), 2),
        "recent_days": w_span,
        "slope_per_day": round(slope, 4),
        "slope_per_week": round(slope_week, 3),
        "days_span": _days_between(str(first["date"]), str(last["date"])),
    }


def _cutoff(days: int) -> str:
    return (date.today() - timedelta(days=days)).isoformat()


def _days_between(a: str, b: str) -> int:
    try:
        d1 = datetime.strptime(a[:10], "%Y-%m-%d").date()
        d2 = datetime.strptime(b[:10], "%Y-%m-%d").date()
        return max(0, (d2 - d1).days)
    except (ValueError, TypeError):
        return 0


def _recent(rows: list[dict[str, Any]], days: int = 7) -> list[dict[str, Any]]:
    """最近 N 天的记录。"""
    if not rows:
        return []
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    out = [r for r in rows if str(r["date"])[:10] >= cutoff]
    return out or rows[-1:]


# ================================================================
# 3. 四象限计算
# ================================================================
def lifestyle_overview(member_id: int) -> dict[str, Any]:
    """★ 四象限生活化总览（睡眠 / 饮食 / 运动 / 情绪）+ 用药。"""
    series = merged_series(member_id)
    member = store.get_member(member_id) or {}
    meds = store.list_medications(member_id)
    meals = store.list_meals(member_id)

    quads = [
        _sleep_quadrant(series, member),
        _diet_quadrant(series, meals, member),
        _activity_quadrant(series, member),
        _mood_quadrant(series),
    ]

    # 整体达标分（四个象限的平均）
    scored = [q for q in quads if q["score"] > 0]
    overall = round(sum(q["score"] for q in scored) / len(scored), 1) if scored else 0

    return {
        "member_id": member_id,
        "member": member,
        "quadrants": quads,
        "overall_score": overall,
        "overall_label": _overall_label(overall),
        "medication": _med_quadrant(meds),
        "series_keys": sorted(series.keys()),
        "recorded_days": len({str(r["date"])[:10]
                              for rows in series.values() for r in rows}),
    }


def _overall_label(score: float) -> str:
    if score >= 85:
        return "🟢 生活方式状态良好"
    if score >= 70:
        return "🟡 生活方式基本达标，有 1-2 项待补"
    if score >= 50:
        return "🟠 生活方式有明确短板"
    if score > 0:
        return "🔴 生活方式记录不足，先从最小动作开始"
    return "⚪️ 还没有生活记录"


# ---------------- ① 睡眠 ----------------
def _sleep_quadrant(series: dict[str, list[dict[str, Any]]],
                    member: dict[str, Any]) -> dict[str, Any]:
    rows = series.get("sleep_hours") or []
    st = series_stats(rows)
    recent7 = _recent(rows, 7)
    bed = series.get("bed_time") or []

    score = 0.0
    actions: list[str] = []
    details: dict[str, Any] = {}

    if st:
        avg = st["avg"]
        details["平均时长"] = f"{avg} h"
        details["最近一次"] = f"{st['latest']['value']} h（{st['latest']['date']}）"
        details["记录天数"] = f"{st['count']} 天"
        # 达标分：7-9h 得满分，6-7 或 9-10 给部分分，<6 或 >10 给低分
        if 7 <= avg <= 9:
            score = 100.0
            actions.append(f"✅ 睡眠时长稳定在 {avg} h，已达标 —— 保持入睡时点不变"
                           f"（这是你代谢和血压稳定的底座）")
        elif 6 <= avg < 7:
            score = 65.0
            need = round(7 - avg, 1)
            actions.append(f"⏰ 平均只睡 {avg} h，差 {need} h。"
                           f"**今晚先做一件事：把入睡时间提前 30 分钟**，"
                           f"连续 3 天；不是一步到位，是挪 30 分钟")
        elif avg < 6:
            score = 30.0
            actions.append(f"🔴 平均 {avg} h 属于严重不足（<6 h 会独立升高血压、"
                           f"降低胰岛素敏感性、减少夜间尿酸排泄）。"
                           f"**优先级：先睡够 6 小时，再谈其他**")
        elif 9 <= avg <= 10:
            score = 70.0
            actions.append(f"⚠️ 平均 {avg} h 偏长。卧床超过 8.5 h 会降低睡眠效率，"
                           f"也提示可能存在睡眠呼吸暂停（打鼾 + 白天嗜睡）—— "
                           f"有的话做一次多导睡眠监测")
        else:
            score = 45.0
            actions.append(f"⚠️ 平均 {avg} h 过长，先查打鼾/日间嗜睡，"
                           f"排除睡眠呼吸暂停后再谈时长")

        # 作息规律性
        if len(bed) >= 3:
            times = [float(r["value"]) for r in bed[-7:]]
            spread = max(times) - min(times)
            details["入睡时点波动"] = f"{spread:.1f} 小时"
            if spread > 1.5:
                score = min(score, 55.0)
                actions.append(f"📅 入睡时点波动 {spread:.1f} h —— "
                               f"**规律性比时长更影响代谢**。"
                               f"固定起床时间（如 06:30），倒推 8 小时入睡，"
                               f"连续 4 周，入睡会自然前移")
            elif spread <= 0.5:
                details["作息"] = "规律（波动 ≤30 分钟）"
            else:
                actions.append(f"📅 入睡时点波动 {spread:.1f} h，"
                               f"目标控制在 30 分钟内")
        else:
            details["作息规律"] = "未记录入睡时间"

        # 连续天数
        if len(recent7) >= 5:
            details["近 7 天记录"] = f"{len(recent7)}/7 天"
        else:
            actions.append(f"📝 近 7 天只记了 {len(recent7)} 天睡眠。"
                           f"每天记「入睡时间 + 起床时间」两个数字，"
                           f"两周就能看出你的作息规律")
    else:
        score = 0.0
        actions.append("🌙 还没有睡眠记录。**今天先记一个数字：昨晚睡了几个小时？**"
                       "睡前 1 小时不看手机")
        details["提示"] = "睡眠是代谢、血压、尿酸的共同上游，投入产出比最高"

    return _pack("sleep", "🌙", "睡眠", score, actions, details, rows)


# ---------------- ② 饮食 ----------------
def _diet_quadrant(series: dict[str, list[dict[str, Any]]],
                   meals: list[dict[str, Any]],
                   member: dict[str, Any]) -> dict[str, Any]:
    water = series.get("water_ml") or []
    sodium = series.get("sodium_mg") or []
    kcal_in = series.get("kcal_in") or []
    st_water = series_stats(water)
    st_na = series_stats(sodium)

    score = 0.0
    actions: list[str] = []
    details: dict[str, Any] = {}
    sub_scores: list[float] = []

    # ---- 饮水 ----
    if st_water:
        avg = st_water["avg"]
        details["日均饮水"] = f"{avg:.0f} ml"
        target = 2000 if _has_ua_high(member) else 1500
        if avg >= target:
            sub_scores.append(100.0)
            actions.append(f"💧 日均 {avg:.0f} ml，已达 {target} ml 目标 —— "
                           f"保持；尿酸高的话每日尿量 >2000 ml 是最有效的降尿酸动作")
        elif avg >= target * 0.8:
            sub_scores.append(70.0)
            actions.append(f"💧 日均 {avg:.0f} ml，离 {target} ml 差 "
                           f"{target - avg:.0f} ml —— "
                           f"每小时喝 150-200 ml，分 8-9 次，别一次猛灌")
        else:
            sub_scores.append(35.0)
            actions.append(f"💧 日均只有 {avg:.0f} ml，明显不足。"
                           f"加 1 瓶 500 ml + 午餐晚餐各 1 杯，"
                           f"把目标设成 {target} ml")
    else:
        details["饮水"] = "未记录"
        actions.append("💧 还没有饮水记录。**先定一个数字：今天喝够 1500 ml**"
                       "（高尿酸目标 2000-3000 ml）")

    # ---- 钠 / 盐 ----
    if st_na:
        avg = st_na["avg"]
        details["日均钠"] = f"{avg:.0f} mg（约盐 {avg / 2000:.1f} g）"
        if avg <= 2000:
            sub_scores.append(100.0)
            actions.append(f"🧂 日均钠 {avg:.0f} mg（盐 {avg/2000:.1f} g），"
                           f"已控制在 WHO 建议的 5 g 以内")
        elif avg <= 3000:
            sub_scores.append(65.0)
            actions.append(f"🧂 日均钠 {avg:.0f} mg（盐 {avg/2000:.1f} g），"
                           f"超 WHO 上限 5 g 盐。"
                           f"隐形盐先砍三样：酱油/蚝油、咸菜腊肉、"
                           f"方便面与挂面 —— 光这三样就够减 2-3 g")
        else:
            sub_scores.append(30.0)
            actions.append(f"🔴 日均钠 {avg:.0f} mg（盐 {avg/2000:.1f} g），"
                           f"明显超限。钠高会**同时**升血压、"
                           f"升尿酸、造成水钠潴留让体重假性上升 —— "
                           f"限盐是三合一收益的动作")
    else:
        details["钠摄入"] = "未记录"

    # ---- 热量摄入（从餐食记录累计）----
    if kcal_in:
        st_k = series_stats(kcal_in)
        details["日均摄入"] = f"{st_k['avg']:.0f} kcal"
        sub_scores.append(70.0)
        actions.append(f"🍚 日均摄入 {st_k['avg']:.0f} kcal。"
                       f"若目标是减重，先算缺口 500-750 kcal/日 —— "
                       f"不用精确到克，控制在「比现在少一顿主食」这个量级")
    elif meals:
        today = date.today().isoformat()
        today_meals = [m for m in meals if str(m.get("eaten_at"))[:10] == today]
        if today_meals:
            k = sum(float(m.get("kcal") or 0) for m in today_meals)
            details["今日摄入"] = f"{k:.0f} kcal（{len(today_meals)} 餐）"
            sub_scores.append(75.0)
            actions.append(f"🍚 今日已记录 {len(today_meals)} 餐，共 {k:.0f} kcal。"
                           f"继续用「拍照识别」补齐 —— "
                           f"连续记 3 天就能看出你的热量分布")
        else:
            details["今日摄入"] = "未记录"
            actions.append("🍚 今天还没有饮食记录。"
                           "**用「拍照识别」拍一餐**，30 秒记完")
    else:
        details["饮食记录"] = "未记录"
        actions.append("🍚 还没有饮食记录。"
                       "**最小动作：每餐拍一张照**（用「拍照识别」模式），"
                       "不需要手算热量")

    # ---- 嘌呤/钾提示（结合档案）----
    chronic = str(member.get("chronic") or "")
    ua_high = _has_ua_high(member)
    # ★ 安全红线：先把「档案过敏/忌口」算出来，后面的每条饮食建议都要过一遍
    con = allergy_constraints(member)
    if ua_high or "尿酸" in chronic or "痛风" in chronic:
        actions.append("🍖 尿酸偏高：**避开**动物内脏、浓肉汤/火锅汤、"
                       "贝类海鲜、啤酒白酒、含果糖饮料；"
                       "**不用忌**蔬菜、豆制品、低脂奶、鸡蛋（2019 中国指南已更正）")
        sub_scores.append(70.0)
    if "脂肪肝" in chronic or "血脂" in chronic:
        actions.append("🥬 脂肪肝/血脂异常：饱和脂肪 <7% 总能量、零油炸、"
                       "零反式脂肪；每周深海鱼 2 次；"
                       "烹饪方式优先蒸/煮/凉拌，避免红烧糖醋")
    if not ua_high and "脂肪肝" not in chronic:
        actions.append("🥗 基础饮食框架：每餐先吃菜和蛋白、后吃主食；"
                       "主食换一半全谷杂豆；每天一份豆类或燕麦；"
                       "原味坚果 30 g/日；零含糖饮料")

    # ★★ 安全红线（2026-12-02）：上面几条里写了「深海鱼」「豆类或燕麦」
    #   「坚果」等具体食物 —— 必须按档案的过敏/忌口过滤，否则会让用户照着做而过敏。
    if con.get("active"):
        actions = [_filter_recommendation(a, con) for a in actions]
        actions.append("🚫 **过敏/忌口（按档案自动生效）**：已排除 "
                       + "、".join(con["hits"])
                       + "。若档案已过时，请到「家庭成员」里更新，"
                         "系统每次都会按最新档案重算。")
    elif con.get("unknown"):
        actions.append("ℹ️ 档案里过敏/忌口**未记录** —— 有过敏史请先到"
                       "「家庭成员」里补上，之后所有饮食建议都会自动避开。")

    if sub_scores:
        score = sum(sub_scores) / len(sub_scores)
    else:
        score = 0.0

    return _pack("diet", "🥗", "饮食", score, actions, details, water + sodium)


# ---------------- ③ 运动 ----------------
def _activity_quadrant(series: dict[str, list[dict[str, Any]]],
                       member: dict[str, Any]) -> dict[str, Any]:
    steps = series.get("steps") or []
    exmin = series.get("exercise_min") or []
    weight = series.get("weight") or []
    st_steps = series_stats(steps)
    st_ex = series_stats(exmin)
    st_w = series_stats(weight)

    score = 0.0
    actions: list[str] = []
    details: dict[str, Any] = {}
    sub: list[float] = []

    if st_steps:
        avg = st_steps["avg"]
        details["日均步数"] = f"{avg:.0f} 步"
        if avg >= 10000:
            sub.append(100.0)
            actions.append(f"🚶 日均 {avg:.0f} 步，已超过 10000 步目标 —— "
                           f"这是对代谢最划算的一块投入，保持")
        elif avg >= 8000:
            sub.append(85.0)
            actions.append(f"🚶 日均 {avg:.0f} 步，已达 8000 步底线，"
                           f"再往上加 2000 步（午饭后一圈）就到 10000")
        elif avg >= 5000:
            sub.append(60.0)
            actions.append(f"🚶 日均 {avg:.0f} 步，低于 8000 步目标。"
                           f"**加法不是「多跑」而是「多走」**："
                           f"午饭前 + 晚饭后各 10 分钟，一天多 2000-3000 步，"
                           f"成本最低")
        else:
            sub.append(30.0)
            actions.append(f"🚶 日均只有 {avg:.0f} 步 —— 久坐办公的典型值。"
                           f"从 4000 提到 8000 步，比每天多跑 3 km 更持久。"
                           f"**先设一个物理提醒：每小时起来走 3 分钟**")
    else:
        details["步数"] = "未记录"
        actions.append("🚶 还没有步数记录。手机自带的计步就够 —— "
                       "**今天先记一个数字**")

    if st_ex:
        avg = st_ex["avg"]
        details["日均运动"] = f"{avg:.0f} 分钟"
        if avg >= 30:
            sub.append(90.0)
            actions.append(f"🏃 日均运动 {avg:.0f} 分钟，"
                           f"已满足 WHO 每周 150 分钟的量")
        else:
            sub.append(50.0)
            actions.append(f"🏃 日均运动只有 {avg:.0f} 分钟。"
                           f"目标 30 分钟/次 × 5 天/周。"
                           f"**先从低冲击的做起**：快走 / 游泳 / 椭圆机")
    else:
        details["运动时长"] = "未记录"

    # ---- 体重变化（健身教练的核心）----
    if st_w:
        wk = st_w.get("slope_per_week", 0.0)
        # 显示用「近期窗口」的变化，而不是跨越四年的体检点
        details["体重变化"] = (f"{st_w['latest']['value']} kg"
                              f"（近 {st_w.get('recent_days', 0)} 天 "
                              f"{st_w.get('recent_delta', 0):+.1f} kg）")
        if st_w["count"] >= 2 and st_w.get("recent_days", 0) >= 14:
            pct = (wk / max(st_w["latest"]["value"], 1)) * 100
            details["减重速率"] = f"{wk:+.2f} kg/周（约体重的 {pct:+.2f}%）"
            # ★ 安全区间：每周减当前体重的 0.5%-1%（pct 是负数）
            if -1.0 <= pct <= -0.5:
                sub.append(100.0)
                actions.append(f"⚖️ 减重速率 {wk:+.2f} kg/周（体重的 {pct:.2f}%），"
                               f"**正好落在安全区间 0.5-1%/周** —— "
                               f"这个速度掉的是脂肪不是肌肉，保持")
            elif -1.5 <= pct < -1.0:
                sub.append(72.0)
                actions.append(f"⚖️ 减重速率 {wk:+.2f} kg/周（体重的 {pct:.2f}%），"
                               f"略快于安全区间（上限 1%）。"
                               f"**慢一点**：太快会掉肌肉、并可能诱发痛风"
                               f"与胆结石")
            elif pct < -1.5:
                sub.append(38.0)
                actions.append(f"🔴 减重速率 {wk:+.2f} kg/周（体重的 {pct:.2f}%），"
                               f"**过快**。每周控制在体重的 0.5-1%"
                               f"（约 0.5-1 kg）—— 超过这个速度，"
                               f"胆结石与痛风风险明显上升")
            elif pct > 0.5:
                sub.append(48.0)
                actions.append(f"⚖️ 体重在上升（{wk:+.2f} kg/周）。"
                               f"先查三件事：睡眠、饮水量、钠摄入"
                               f"（水钠潴留会让体重假性上升）")
            elif pct > -0.5:
                sub.append(78.0)
                actions.append(f"⚖️ 体重基本持平（{wk:+.2f} kg/周，"
                               f"体重的 {pct:.2f}%）—— "
                               f"平台期先查睡眠/水分/钠，不是代谢停摆。"
                               f"想把速度提到安全区间（每周 0.5-1%），"
                               f"每天缺口加 250-500 kcal 就够")
        else:
            actions.append(f"⚖️ 体重已记录 {st_w['count']} 次，"
                           f"但跨度不足 2 周，还看不出速率 —— "
                           f"**连续记到下周**再看趋势")

    # ---- 久坐提醒（结合档案里的工作性质）----
    life = str(member.get("lifestyle") or "")
    if "久坐" in life or "办公" in life:
        actions.append("🪑 久坐是独立风险：连续静坐 >30 分钟即影响下肢血流与"
                       "胰岛素敏感性。**每小时打断 1-3 分钟** —— "
                       "接水、上楼梯、站着接电话")
    # ---- 禁忌提醒（合并疾病）----
    chronic = str(member.get("chronic") or "")
    if "尿酸" in chronic or "高尿酸" in chronic:
        actions.append("❌ 运动禁忌：**避开剧烈无氧力竭训练**"
                       "（乳酸竞争性抑制尿酸排泄，可诱发痛风）；"
                       "避开快速跑/跳绳/跳跃（膝踝冲击）")
    if "颈椎" in chronic or "椎间盘" in chronic:
        actions.append("❌ 运动禁忌：避开大重量憋气、杠铃颈后推举、倒立、"
                       "轴向负重（颈椎间盘突出）。**首选**：快走、游泳、"
                       "椭圆机、八段锦")

    if sub:
        score = sum(sub) / len(sub)
    else:
        score = 0.0

    return _pack("activity", "🏃", "运动", score, actions, details,
                 steps + exmin + weight)


# ---------------- ④ 情绪与压力 ----------------
def _mood_quadrant(series: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    mood = series.get("mood") or []
    stress = series.get("stress") or []
    st_m = series_stats(mood)
    st_s = series_stats(stress)

    score = 0.0
    actions: list[str] = []
    details: dict[str, Any] = {}
    sub: list[float] = []

    if st_m:
        avg = st_m["avg"]
        details["情绪均分"] = f"{avg:.1f} / 5"
        if avg >= 4:
            sub.append(100.0)
            actions.append(f"😊 近 7 天情绪均分 {avg:.1f}/5，状态稳定")
        elif avg >= 3:
            sub.append(70.0)
            actions.append(f"😐 情绪均分 {avg:.1f}/5，有波动。"
                           f"具体做法：每天 10 分钟呼吸放松"
                           f"（4 秒吸 - 7 秒呼 × 10 轮），"
                           f"或傍晚快走 20 分钟")
        else:
            sub.append(35.0)
            actions.append(f"😔 情绪均分 {avg:.1f}/5，偏低。"
                           f"持续 2 周以上要重视 —— "
                           f"安排一次非工作的社交（每周 ≥1 次），"
                           f"并明确一件「非工作成就」")
    else:
        details["情绪"] = "未记录"

    if st_s:
        avg = st_s["avg"]
        details["压力均分"] = f"{avg:.1f} / 3"
        if avg <= 1:
            sub.append(100.0)
            actions.append(f"😌 压力均分 {avg:.1f}/3，压力可控")
        elif avg <= 2:
            sub.append(65.0)
            actions.append(f"😰 压力均分 {avg:.1f}/3，偏高。"
                           f"压力会通过皮质醇升高血糖与血压 —— "
                           f"**优先砍睡眠债和会议密度**，而不是「放松一下」")
        else:
            sub.append(30.0)
            actions.append(f"🔴 压力均分 {avg:.1f}/3，持续高压力状态。"
                           f"高压力 + 睡眠差 = 血糖和血压双重恶化，"
                           f"这是代谢问题里最被低估的一环")
    else:
        details["压力"] = "未记录"

    if not st_m and not st_s:
        actions.append("🧘 还没有情绪/压力记录。"
                       "每天两个数字（情绪 1-5、压力 0-3），"
                       "30 秒 —— 情绪往往才是很多指标异常的源头")

    if sub:
        score = sum(sub) / len(sub)
    else:
        score = 0.0

    return _pack("mood", "🧘", "情绪与压力", score, actions, details,
                 mood + stress)


# ---------------- ⑤ 用药（第五项）----------------
def _med_quadrant(meds: list[dict[str, Any]]) -> dict[str, Any]:
    active = [m for m in meds if str(m.get("status")) == "active"]
    planned = [m for m in meds if str(m.get("status")) == "planned"]
    stopped = [m for m in meds if str(m.get("status")) == "stopped"]
    actions: list[str] = []
    details = {
        "在用": len(active), "计划中": len(planned), "已停": len(stopped),
    }
    score = 0.0
    if meds:
        score = 80.0
        for m in active[:3]:
            pre = m.get("precheck") or ""
            actions.append(f"💊 {m.get('name')}（{m.get('dose') or '剂量待确认'}）"
                           + (f" —— ⚠️ 用药前必查：{pre}" if pre else ""))
        if not active and planned:
            actions.append(f"💊 有 {len(planned)} 个计划中的用药但尚未开始 —— "
                           f"开始前先确认「用药前必查项」是否已完成")
        if not meds:
            actions.append("💊 当前无用药记录")
    else:
        actions.append("💊 没有用药记录 —— 这在「生活方式干预为主」的前提下"
                       "是好事，不是缺项")
    return _pack("medication", "💊", "用药", score, actions, details, [])


def _pack(key: str, emoji: str, name: str, score: float,
          actions: list[str], details: dict[str, Any],
          rows: list[dict[str, Any]]) -> dict[str, Any]:
    """把一个象限打包成统一结构。"""
    return {
        "key": key,
        "emoji": emoji,
        "name": name,
        "score": round(score, 1),
        "level": ("good" if score >= 85 else "mid" if score >= 60 else
                  "bad" if score > 0 else "none"),
        "actions": actions,
        "details": details,
        "data_points": len(rows),
        "has_data": bool(rows),
    }


def _has_ua_high(member: dict[str, Any]) -> bool:
    chronic = str(member.get("chronic") or "")
    return "尿酸" in chronic or "痛风" in chronic


# ================================================================
# 4b. ★ 安全红线：过敏 / 忌口约束引擎
# ------------------------------------------------------------
# 为什么必须有这一层（2026-12-02 审计发现）：
#   档案里有 `allergies` 字段，也注入了 AI 上下文，
#   但**规则层给出的饮食建议是静态文本**，完全不查档案：
#     · 脂肪肝/血脂异常 → 「每周深海鱼 2 次」
#     · 基础框架       → 「每天一份豆类或燕麦」「原味坚果 30 g/日」
#   如果成员档案写着「海鲜过敏」「花生过敏」「乳糖不耐受」，
#   这条建议**直接违反档案约束** —— 这是安全红线，不是文案问题。
#
# 做法：把「推荐 → 过敏原」的映射写成数据，
#   命中档案里的过敏/忌口时，改写成安全的替代说法（而不是删掉整条建议）。
#   宁可少说一句，也不能让用户照着做而过敏。
#
# 边界：
#   · 只处理**食物类**过敏/忌口；药物类过敏（青霉素等）由药师角色处理。
#   · 档案写「未记录」→ 一律当作「没有约束」，不臆造。
#   · 命中时在建议里显式写出「已按档案排除 XXX」，让用户知道系统读了档案。
# ================================================================

#: 过敏原关键词 → 命中后要避开的具体食物（用短语，便于做子串判断）
#: ⚠️ 复合食物必须列全（深海鱼/低脂奶/酸奶…）——
#:    否则短词（鱼/奶）会先命中复合词中间，把「深海鱼」改成「深海鸡胸肉」。
ALLERGY_FOOD_MAP: dict[str, tuple[str, ...]] = {
    "海鲜": ("海鲜", "贝类", "贝壳", "鱼", "虾", "蟹", "牡蛎", "扇贝",
             "深海鱼", "三文鱼", "鲈鱼", "带鱼", "鳕鱼", "沙丁鱼",
             # ★ 复合词（原文里就是这么写的）：单列出来才能整词替换，
             #   否则「贝壳海鲜」会被拆成两次替换。
             "贝壳海鲜", "贝类海鲜"),
    "鱼": ("鱼", "深海鱼", "三文鱼", "鲈鱼", "带鱼", "鳕鱼", "沙丁鱼"),
    "虾": ("虾", "虾仁"),
    "蟹": ("蟹",),
    "贝": ("贝类", "贝壳", "牡蛎", "扇贝", "蛤蜊"),
    "花生": ("花生", "坚果"),
    "坚果": ("坚果", "花生", "核桃", "杏仁", "腰果", "榛子", "开心果"),
    "豆制品": ("豆制品", "豆腐", "豆浆", "腐竹", "豆干"),
    "豆类": ("豆类", "黄豆", "红豆", "绿豆", "鹰嘴豆"),
    "牛奶": ("牛奶", "乳制品", "奶酪", "酸奶", "黄油", "低脂奶", "牛奶制品"),
    "乳制品": ("牛奶", "乳制品", "奶酪", "酸奶", "黄油", "低脂奶"),
    "乳糖不耐受": ("牛奶", "乳制品", "奶酪", "酸奶", "黄油", "低脂奶"),
    "鸡蛋": ("鸡蛋", "蛋清", "蛋黄", "水煮蛋"),
    "蛋": ("鸡蛋", "蛋清", "蛋黄"),
    "麸质": ("麸质", "小麦", "面粉", "燕麦", "面食"),
    "小麦": ("小麦", "面粉", "面食", "挂面", "方便面"),
    "牛肉": ("牛肉", "牛排", "红烧牛肉"),
    "羊肉": ("羊肉",),
    "猪肉": ("猪肉", "五花肉", "猪油"),
    "芒果": ("芒果",),
    "草莓": ("草莓",),
    "海鲜类": ("海鲜", "贝类", "鱼", "虾", "蟹"),
    "巧克力": ("巧克力",),
    "酒精": ("啤酒", "白酒", "红酒", "酒精", "饮酒"),
}

#: 出现这些词说明档案里的过敏信息**没有具体内容** → 不做约束
#: ⚠️ 这里不能放「、」「/」—— 多个过敏原本来就是用顿号/斜杠并列的
#:    （例：「花生过敏、牛奶不耐受」），放进去会整条漏判。
_NO_CONSTRAINT_MARKERS = ("未记录", "没有", "不详", "待补充", "待核实",
                          "无特殊", "暂无", "不知道", "无过敏", "均无", "－")


def _allergy_text(member: dict[str, Any]) -> str:
    """取档案里的过敏 + 忌口文本。

    两种形状都要支持：
      · store 的原始成员 dict —— 英文键 `allergies` / `avoid`
      · engine.member_context() 的上下文 dict —— 中文键「过敏史」
    """
    parts = [str(member.get("allergies") or ""),
             str(member.get("avoid") or ""),
             str(member.get("过敏史") or ""),
             str(member.get("忌口") or "")]
    return " ".join(p for p in parts if p)


def _is_unrecorded(text: str) -> bool:
    """档案写着「未记录 / 无 / 待补充」→ 不当作有约束。"""
    if not text.strip():
        return True
    for m in _NO_CONSTRAINT_MARKERS:
        if m in text:
            return True
    return False


def allergy_constraints(member: dict[str, Any]) -> dict[str, Any]:
    """解析档案里的食物过敏 / 忌口。

    返回::

        {
          "active": bool,          # 是否有可执行的约束
          "raw": str,              # 原始档案文本
          "hits": [关键词, ...],    # 命中的过敏原类别
          "banned": [食物短语,...], # 需要避开的具体食物
          "unknown": bool,         # 档案写着「未记录」→ 需提示核实
        }
    """
    raw = _allergy_text(member)
    if _is_unrecorded(raw):
        return {"active": False, "raw": raw, "hits": [], "banned": [],
                "unknown": True}
    hits: list[str] = []
    banned: list[str] = []
    for key, foods in ALLERGY_FOOD_MAP.items():
        if key in raw:
            hits.append(key)
            for f in foods:
                if f not in banned:
                    banned.append(f)
    return {"active": bool(hits), "raw": raw, "hits": hits,
            "banned": banned, "unknown": False}


#: 具体食物 → 等价替代（营养学上说得通的替代品）
_FOOD_SUBSTITUTE: dict[str, str] = {
    "深海鱼": "鸡胸肉/瘦牛肉",
    "三文鱼": "鸡胸肉/瘦牛肉",
    "鲈鱼": "鸡胸肉/瘦牛肉",
    "带鱼": "鸡胸肉/瘦牛肉",
    "鳕鱼": "鸡胸肉/瘦牛肉",
    "鱼": "鸡胸肉/瘦牛肉",
    "虾": "鸡胸肉/瘦牛肉",
    "蟹": "鸡胸肉/瘦牛肉",
    "牡蛎": "鸡胸肉/瘦牛肉",
    "扇贝": "鸡胸肉/瘦牛肉",
    "蛤蜊": "鸡胸肉/瘦牛肉",
    "贝类": "鸡胸肉/瘦牛肉",
    "贝壳": "鸡胸肉/瘦牛肉",
    "海鲜": "鸡胸肉/瘦牛肉",
    # ★ 复合词：必须单列，否则「贝壳海鲜」会被拆成「贝壳」+「海鲜」
    #   两次替换 → 「鸡胸肉/瘦牛肉鸡胸肉/瘦牛肉」。
    "贝壳海鲜": "鸡胸肉/瘦牛肉",
    "贝类海鲜": "鸡胸肉/瘦牛肉",
    "壳海鲜": "鸡胸肉/瘦牛肉",
    "海鲜鱼": "鸡胸肉/瘦牛肉",
    "坚果": "南瓜子/亚麻籽",
    "花生": "南瓜子/亚麻籽",
    "核桃": "南瓜子/亚麻籽",
    "杏仁": "南瓜子/亚麻籽",
    "腰果": "南瓜子/亚麻籽",
    "榛子": "南瓜子/亚麻籽",
    "开心果": "南瓜子/亚麻籽",
    "豆制品": "低脂奶/鸡蛋白",
    "豆腐": "低脂奶/鸡蛋白",
    "豆浆": "低脂奶/鸡蛋白",
    "腐竹": "低脂奶/鸡蛋白",
    "豆干": "低脂奶/鸡蛋白",
    "豆类": "低脂奶/鸡蛋白",
    "黄豆": "低脂奶/鸡蛋白",
    "红豆": "低脂奶/鸡蛋白",
    "绿豆": "低脂奶/鸡蛋白",
    "鹰嘴豆": "低脂奶/鸡蛋白",
    "牛奶": "无乳糖奶（确认不过敏）",
    "乳制品": "无乳糖奶（确认不过敏）",
    "奶酪": "无乳糖奶酪",
    "酸奶": "无乳糖酸奶",
    "低脂奶": "无乳糖低脂奶",
    "黄油": "橄榄油（少量）",
    "鸡蛋": "鸡蛋白",
    "蛋清": "鸡蛋白",
    "蛋黄": "蛋白粉",
    "水煮蛋": "鸡蛋白",
    "麸质": "藜麦/糙米",
    "小麦": "藜麦/糙米",
    "面粉": "藜麦粉/糙米粉",
    "燕麦": "藜麦/糙米",
    "面食": "藜麦/糙米",
    "挂面": "藜麦面",
    "方便面": "藜麦面 + 蔬菜汤底",
    "啤酒": "无酒精饮品",
    "白酒": "无酒精饮品",
    "红酒": "无酒精饮品",
    "饮酒": "无酒精饮品",
    "酒精": "无酒精饮品",
    "芒果": "苹果/梨",
    "草莓": "苹果/梨",
    "巧克力": "可可含量低的黑巧（确认不过敏）",
    "牛肉": "鸡肉/瘦猪肉",
    "羊肉": "鸡肉/瘦猪肉",
    "猪肉": "鸡肉/瘦牛肉",
    "五花肉": "鸡胸肉",
    "猪油": "橄榄油（少量）",
}


def _filter_recommendation(text: str, con: dict[str, Any]) -> str:
    """把一条推荐里违反档案过敏原的**食物**改掉。

    只替换**具体食物短语**（如「深海鱼」→「鸡胸肉/瘦牛肉」），
    不动句子的其余部分 —— 建议的量、频次、理由都保留。

    ★ 单遍扫描 + 位置记账（不能简单 str.replace 循环）：
      「贝壳海鲜」同时含「贝壳」和「海鲜」，
      循环 replace 会替换两次 → 「鸡胸肉/瘦牛肉鸡胸肉/瘦牛肉」。
      这里先把匹配到的区间标记为已占用，再统一拼回去。
    """
    if not con.get("active"):
        return text
    banned = [f for f in con.get("banned", []) if f in text]
    if not banned:
        return text
    # 长词优先：同一位置先匹配长的
    banned.sort(key=len, reverse=True)
    taken: list[tuple[int, int, str]] = []   # (start, end, replacement)
    for food in banned:
        sub = _FOOD_SUBSTITUTE.get(food)
        if not sub:
            continue
        start = 0
        while True:
            i = text.find(food, start)
            if i < 0:
                break
            j = i + len(food)
            # 已被别的（更长的）词占用的区间 → 跳过
            if any(not (j <= a or i >= b) for a, b, _ in taken):
                start = j
                continue
            taken.append((i, j, sub))
            start = j
    if not taken:
        return text
    taken.sort(key=lambda t: t[0])
    out: list[str] = []
    cur = 0
    for a, b, sub in taken:
        out.append(text[cur:a])
        out.append(sub)
        cur = b
    out.append(text[cur:])
    return "".join(out)


def _allergy_note(con: dict[str, Any]) -> str:
    """命中时加一句「已按档案排除」，让用户知道系统读了档案。"""
    if not con.get("active"):
        return ""
    return ("· ⚠️ 已按档案过敏/忌口自动排除：" + "、".join(con["hits"]) + "。")


# ================================================================
# 4. 体重计划（健身教练核心）
# ================================================================
def weight_plan(member_id: int) -> dict[str, Any]:
    """算目标体重 + 安全减重速率 + 每周热量缺口。"""
    member = store.get_member(member_id) or {}
    series = merged_series(member_id)
    w_rows = series.get("weight") or []
    st = series_stats(w_rows)

    height = float(member.get("height_cm") or 0)
    weight = st["latest"]["value"] if st else float(member.get("weight_kg") or 0)
    if not weight:
        return {"ok": False, "message": "还没有体重记录"}

    # 目标 BMI 24（中国标准上限）
    target_bmi = 24.0
    target_weight = round(target_bmi * (height / 100) ** 2, 1) if height else 0
    to_lose = round(weight - target_weight, 1) if target_weight else 0

    # BMR（Mifflin-St Jeor）
    age = _age(member.get("birthday"))
    if str(member.get("gender")) == "女":
        bmr = 10 * weight + 6.25 * height - 5 * age - 161
    else:
        bmr = 10 * weight + 6.25 * height - 5 * age + 5
    bmr = round(bmr)

    weekly_lo = round(weight * 0.005, 2)   # 0.5%/周
    weekly_hi = round(weight * 0.01, 2)    # 1%/周
    kcal_deficit = 550                      # 对应约 0.5 kg/周

    weeks_low = int(to_lose / weekly_hi) if weekly_hi else 0
    weeks_high = int(to_lose / weekly_lo) if weekly_lo else 0

    # 当前速率
    current_weekly = st.get("slope_per_week", 0.0) if st else 0.0
    pct = (current_weekly / weight * 100) if weight else 0.0
    if st and st["count"] >= 2 and st["days_span"] >= 14:
        if -1.0 <= pct <= -0.5:
            rate_state = "on_track"
            rate_note = (f"当前速率 {current_weekly:+.2f} kg/周"
                         f"（体重的 {pct:.2f}%），在安全区间内 —— 保持")
        elif pct < -1.0:
            rate_state = "too_fast"
            rate_note = (f"当前速率 {current_weekly:+.2f} kg/周"
                         f"（体值的 {pct:.2f}%），**过快** —— "
                         f"每周控制在 {weekly_lo}-{weekly_hi} kg，"
                         f"否则胆结石与痛风风险上升")
        elif pct > 0.5:
            rate_state = "gaining"
            rate_note = (f"当前体重在上升（{current_weekly:+.2f} kg/周）—— "
                         f"先查睡眠/饮水/钠（潴水），再谈缺口")
        else:
            rate_state = "plateau"
            rate_note = (f"当前速率 {current_weekly:+.2f} kg/周"
                         f"（体重的 {pct:.2f}%），偏慢 —— "
                         f"查睡眠、水分、钠、实际摄入；"
                         f"要提到安全区间，每天缺口加 250-500 kcal")
    else:
        rate_state = "unknown"
        rate_note = "记录不足 2 周，还算不出速率"

    return {
        "ok": True,
        "current_weight": weight,
        "height_cm": height,
        "bmi": round(weight / (height / 100) ** 2, 1) if height else 0,
        "target_bmi": target_bmi,
        "target_weight": target_weight,
        "to_lose": to_lose,
        "weekly_range_kg": [weekly_lo, weekly_hi],
        "weekly_range_pct": [0.5, 1.0],
        "kcal_deficit": kcal_deficit,
        "bmr": bmr,
        "tdee_estimate": round(bmr * 1.35),
        "weeks_estimate": [weeks_low, weeks_high],
        "rate_state": rate_state,
        "rate_note": rate_note,
        "current_weekly": current_weekly,
        "series": w_rows[-30:],
        "note": "安全减脂速率 = 每周减当前体重的 0.5-1%。"
                "更快会流失瘦体重，并可能诱发痛风与胆结石。",
    }


def _age(birthday: Any) -> int:
    try:
        b = datetime.strptime(str(birthday)[:10], "%Y-%m-%d").date()
        return date.today().year - b.year - ((date.today().month, date.today().day)
                                             < (b.month, b.day))
    except (ValueError, TypeError):
        return 35


# ================================================================
# 5. 小倍数图表数据（每指标一张独立小图）
# ================================================================
def small_multiples(member_id: int, limit: int = 12) -> list[dict[str, Any]]:
    """★ 每个指标一张独立小图的数据。

    用户原话：「趋势的图表分析非常的不直观，真实都是单纯堆积」——
    多条线挤一张图看不清。所以拆成一张图一个指标。
    """
    series = merged_series(member_id)
    # 优先级：异常指标优先，其次数据点多的
    out: list[dict[str, Any]] = []
    for code, rows in series.items():
        if len(rows) < 2:
            continue
        vals = [float(r["value"]) for r in rows]
        ref_lo = min([float(r.get("ref_low") or 0) for r in rows] or [0])
        ref_hi = max([float(r.get("ref_high") or 0) for r in rows] or [0])
        abnormal = sum(1 for r in rows
                       if r.get("flag") and r["flag"] != "normal")
        if ref_lo == 0 and ref_hi == 0:
            # 日志指标：用规格的达标区间
            spec = LOG_METRIC_SPECS.get(code)
            if spec:
                ref_lo, ref_hi = spec[2], spec[3]
        out.append({
            "code": code,
            "name": rows[-1].get("name") or metric_name(code),
            "unit": rows[-1].get("unit") or metric_unit(code),
            "points": [{"date": r["date"], "value": r["value"],
                        "flag": r.get("flag") or "normal",
                        "source": r.get("source")} for r in rows],
            "ref_low": ref_lo,
            "ref_high": ref_hi,
            "abnormal_count": abnormal,
            "min": min(vals),
            "max": max(vals),
            "latest": rows[-1]["value"],
            "latest_date": rows[-1]["date"],
            "has_ref": bool(ref_lo or ref_hi),
        })

    # 排序：有参考区间的（体检指标）优先 → 异常多的 → 数据多的
    out.sort(key=lambda x: (0 if x["has_ref"] else 1,
                            -x["abnormal_count"],
                            -len(x["points"])))
    return out[:limit]
