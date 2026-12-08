"""健康医疗 · 医疗团队引擎。

**一个对话是怎么变成「医疗团队会诊」的**
----------------------------------------
1. **路由**：先看用户问的是什么类型 → 决定主答角色
   - 症状/不舒服 → 健康顾问（先问诊）
   - 指标/体检报告/诊断 → 主诊医师
   - 药/能不能吃/相互作用 → 临床药师
   - 怎么做/怎么测/随访 → 专科护士
   - 吃什么/食补/减重餐 → 注册营养师
2. **检索 skill**：关键词命中 → 把**有出处的原文**喂给模型，
   不是让它现编医学知识。
3. **红旗扫描**：每一轮都跑 —— 这是安全网，命中就在最前面插一段警示。
4. **档案注入**：该成员的基础信息 + 最近指标 + 慢性病 + 过敏史，
   让回答是「针对你的」。
5. **需要面诊标记**：涉及处方药、诊断结论、影像 → 标记 ``needs_human``。

**为什么不让模型自由发挥**
------------------------
医疗不能靠模型记忆。skill 里的每条都有指南出处和剂量，
模型只负责「组织语言」和「结合档案」，**知识来自 skill**。
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from typing import Any

from hub.modules.health import knowledge as K
from hub.modules.health import lifestyle as LS
from hub.modules.health import store
from hub.modules.health import templates as TPL

# ================================================================
# 1. 角色路由
# ================================================================
#: 触发词 → 角色 key
ROUTE_RULES: list[tuple[str, list[str]]] = [
    # ★ 运动教练（体重管理 / 运动 / 睡眠）—— 用户明确要的第 6 个角色
    ("coach", ["体重", "减肥", "减重", "减脂", "胖", "瘦了", "bmi", "腰围",
               "运动", "锻炼", "跑步", "快走", "健身", "力量", "抗阻",
               "步数", "久坐", "运动量", "体重管理", "体重变化",
               "睡眠", "睡觉", "作息", "熬夜", "生物钟", "睡不好", "失眠",
               "拉伸", "热身", "运动处方", "增肌", "塑形",
               # ★ 2026-12-04 补强：教练必须真的能被「怎么练」类问题命中
               "怎么练", "训练", "训练计划", "训练量", "力量训练", "无氧",
               "有氧", "组数", "次数", "深蹲", "硬拉", "卧推", "推举",
               "引体", "引体向上", "俯卧撑", "平板支撑", "卷腹", "腹肌",
               "核心", "哑铃", "杠铃", "器械", "龙门架", "体态", "圆肩",
               "驼背", "含胸", "骨盆前倾", "肩宽", "背阔肌", "胸肌", "臀肌",
               "腿部", "手臂", "背部", "肩部", "胸部", "柔韧", "灵活性",
               "自重", "俯身", "划船", "箭步蹲", "臀桥", "波比", "hiit",
               "间歇", "配速", "最大心率", "靶心率", "体能", "自测",
               "肌酸", "补剂", "蛋白粉", "运动量够不够"]),
    ("pharmacist", ["吃什么药", "能吃吗", "能不能吃", "可以吃", "副作用",
                    "相互作用", "禁忌", "剂量", "怎么吃", "抗生素", "他汀",
                    "别嘌醇", "二甲双胍", "漏服", "停药", "开什么药", "处方",
                    "这个药", "这药", "吃药", "用药", "配药", "服用"]),
    ("nutritionist", ["吃什么", "饮食", "食谱", "食补", "药膳", "汤", "粥",
                      "减重餐", "热量", "蛋白", "怎么吃才能", "忌口",
                      "补什么", "补气血", "能喝酒吗", "喝什么"]),
    ("nurse", ["怎么测", "怎么量", "怎么记录", "每天做", "随访", "复查",
               "在家", "监测", "多久复查"]),
    ("physician", ["诊断", "严重吗", "风险", "指标", "体检报告", "异常",
                   "偏高", "偏低", "什么病", "什么原因", "要紧吗",
                   "治疗", "方案", "要不要吃药", "脂肪肝", "尿酸", "血脂",
                   "幽门螺杆菌", "幽门螺杆菌", "结节", "息肉"]),
    ("advisor", ["怎么办", "要注意", "注意什么", "日常", "护理", "介绍",
                 "什么意思", "科普", "健康吗"]),
    # ★ 2026-12-03：药名 → 药师（比「能不能吃」更硬的信号）
    ("pharmacist", ["二甲双胍", "他汀", "别嘌醇", "阿卡波糖", "胰岛素",
                    "氨氯地平", "缬沙坦", "阿司匹林", "蒙脱石散",
                    "奥美拉唑", "左氧氟沙星", "布洛芬"]),
]

#: 症状描述 → 顾问（问诊）
_SYMPTOM_WORDS = ["不舒服", "难受", "疼", "痛", "痒", "头晕", "头痛", "发烧",
                  "咳嗽", "恶心", "呕吐", "腹泻", "便秘", "乏力", "累",
                  "失眠", "睡不着", "心慌", "浮肿", "麻木", "出血", "怕冷",
                  "怕热", "没胃口", "体重下降", "体重上升"]




# ================================================================
# ★ 2026-12-03：多角色会诊路由（智能分流）
# ---------------------------------------------------------------
# 用户反馈：「最核心的沟通交流和问题陈列，现在反倒是被忽略了」
# → 让用户自己勾选角色是**负担**（首屏 543px 全是「谁来答」）。
# → 改成：**AI 自动判断该拉哪几个角色**，用户不用管。
#
# 设计：
#   1. 关键词打分 → 每个角色算一个分数（主答 + 辅助）
#   2. 主答角色**一定**入选（它是这次的核心回答者）
#   3. 辅助角色只在**分数达到阈值**时加入（避免全员出动）
#   4. 返回建议的**原因**，前端显示「已自动安排：主诊医师 + 临床药师」
# ================================================================

#: 辅助角色入选阈值（分数 ≥ 这个值才加入会诊）
#: ★ 每个命中词 3 分 → 6 分 = 命中 2 个词
_ASSIST_THRESHOLD = 6

#: 加第二位辅助角色需要更高的分（9 分 = 命中 3 个词）
_ASSIST_STRONG = 9

#: 各角色的「关联角色」—— 某类问题天然需要谁搭伙
#: （主答角色 → 建议一起拉的辅助角色）
_ROLE_PARTNERS: dict[str, list[str]] = {
    "physician": ["advisor"],        # 诊断 → 顾问讲明白
    "pharmacist": ["physician"],      # 用药 → 医师定方向
    "nutritionist": ["coach"],        # 吃 → 运动配合
    "coach": ["nutritionist"],        # 动 → 吃配合
    "nurse": ["advisor"],
    "advisor": [],
}

#: 红旗症状 → 必须加入的角色（急症场景，顾问 + 医师一起上）
_RED_FLAG_ROLES = ("advisor", "physician")

#: ★ 2026-12-03：这些症状**必须**让主诊医师加入
#:   （光给顾问不够 —— 要排除器质性病因）
_RED_FLAG_SYMPTOMS = (
    "心慌", "胸闷", "气短", "晕厥", "抽搐", "意识不清",
    "剧烈头痛", "呕血", "便血", "咯血", "视物模糊", "说话不清",
    "一侧无力", "言语不清", "持续高热",
)


def route_team(text: str, explicit: str = "") -> dict[str, Any]:
    """★ 2026-12-03：判断这一轮该由**哪几个角色**一起答。

    返回::

        {
          "primary": "physician",        # 主答角色 key
          "team": ["physician", "advisor"],  # 全部参与的角色 key
          "reasons": {"physician": "命中「尿酸/要紧吗」"},
        }

    ★ 比老的 `route_role()` 多了「会诊组」的概念。
    ★ 老函数保留（多处以 role_key 单选为主），这里给前端用。
    """
    roles = {r["key"]: r for r in store.list_roles()}
    t = (text or "").lower()

    # ---- ① 用户显式指定 → 就用他指定的 ----
    if explicit and explicit in roles:
        return {"primary": explicit, "team": [explicit], "reasons": {}}

    # ---- ② 关键词打分 ----
    scores: dict[str, int] = {}
    hits: dict[str, list[str]] = {}
    for key, words in ROUTE_RULES:
        sc = 0
        got: list[str] = []
        for w in words:
            if w.lower() in t:
                sc += 3
                got.append(w)
        if sc:
            scores[key] = sc
            hits[key] = got

    # 症状词 → 顾问（先问诊）
    # ★ 2026-12-04：症状只作为**候选**，不再额外 +4 分压过其它角色。
    #   原来 +4 会让「今天头疼吃什么药」路由到 advisor（4 > 3），
    #   把明确的用药问题交给顾问 —— 既低效又不安全。
    has_symptom = any(w in t for w in _SYMPTOM_WORDS)

    # ---- 红旗症状（心慌/胸闷/气短…）→ 医师必须加入 ----
    #   ★ 2026-12-03：这段**必须在 `if not scores` 之前** ——
    #     「最近老是胸闷气短是怎么回事？」一个 ROUTE_RULES 词都没命中
    #     → scores 为空 → 提前 return → 红旗医师被漏掉。
    red_flag_hit = [w for w in _RED_FLAG_SYMPTOMS if w in t]

    if not scores:
        if red_flag_hit:
            return {"primary": "advisor",
                    "team": ["advisor", "physician"],
                    "reasons": {
                        "advisor": "先问清楚症状",
                        "physician": "有需排查器质性病因的症状（%s）"
                                     % "、".join(red_flag_hit[:2]),
                    }}
        return {"primary": "advisor", "team": ["advisor"],
                "reasons": {"advisor": "默认由健康顾问先接住"}}

    # ---- ③ 主答 = 分数最高 ----
    best = max(scores, key=lambda k: scores[k])
    # ★ 只有在**没有任何明确的专业信号**时，症状才优先给顾问。
    #   「今天头疼吃什么药」有明确的用药信号 → 药师主答（顾问作为辅助）。
    _SPECIALIST_SIGNAL = ("pharmacist", "nutritionist", "coach", "nurse")
    # ★ 阈值 = 命中 1 个词（3 分）即算「有明确的专业信号」。
    #   「今天头疼吃什么药」→ pharmacist 命中「吃什么药」→ 药师主答，
    #   顾问作为辅助（问清细节），而不是抢主答。
    if has_symptom and not any(k in scores and scores[k] >= 3
                               for k in _SPECIALIST_SIGNAL):
        best = "advisor"

    team: list[str] = [best]
    reasons: dict[str, str] = {
        best: ("命中「%s」" % "、".join(hits[best][:3])) if hits.get(best)
              else "主诊角色",
    }

    # ---- ③·a 症状类 → 顾问作为**辅助**加入（问清细节，但不改主答）----
    if has_symptom and "advisor" in roles and "advisor" not in team:
        if len(team) < 3:
            team.append("advisor")
            reasons["advisor"] = "有症状描述，先问清细节"

    # ---- ③·b 红旗症状类 → 主诊医师必须加入 ----
    #   「失眠 + 心慌」「胸闷气短」这类，光给顾问不够 ——
    #   要排除器质性病因，得医师上。
    if red_flag_hit and "physician" in roles and "physician" not in team:
        team.insert(1, "physician")
        reasons["physician"] = "有需排查器质性病因的症状（%s）" \
                               % "、".join(red_flag_hit[:2])

    # ---- ④ 辅助角色：分数达阈值 + 关联角色 ----
    # 辅助角色按分数从高到低，最多加 2 位
    _assist_added = 0
    for key, sc in sorted(scores.items(), key=lambda x: -x[1]):
        if key == best:
            continue
        need = _ASSIST_THRESHOLD if _assist_added == 0 else _ASSIST_STRONG
        if sc < need:
            continue
        if key in team:
            continue
        team.append(key)
        reasons[key] = "同时命中「%s」" % "、".join(hits[key][:2])
        _assist_added += 1
        if _assist_added >= 2:
            break
    for partner in _ROLE_PARTNERS.get(best, []):
        if partner in roles and partner not in team:
            team.append(partner)
            reasons[partner] = "%s 的搭档" % roles[best].get("name", best)

    # ---- ⑤ 最多 3 位（太多就没人看得完）----
    if len(team) > 3:
        keep = team[:3]
        for k in team[3:]:
            reasons.pop(k, None)
        team = keep

    return {"primary": best, "team": team, "reasons": reasons}


def route_role(text: str, explicit: str = "") -> dict[str, Any]:
    """决定这一轮由谁主答。"""
    roles = {r["key"]: r for r in store.list_roles()}
    if explicit and explicit in roles:
        return roles[explicit]
    t = (text or "").lower()
    # 症状优先给顾问（先问诊）
    for w in _SYMPTOM_WORDS:
        if w in t:
            return roles.get("advisor", {})
    # 关键词打分
    best, best_score = "advisor", 0
    for key, words in ROUTE_RULES:
        score = sum(3 for w in words if w.lower() in t)
        if score > best_score:
            best, best_score = key, score
    return roles.get(best, {})


# ================================================================
# 2. 档案注入
# ================================================================
def member_context(member_id: int) -> dict[str, Any]:
    """把成员档案 + 最近指标打包成给 AI 的上下文。"""
    m = store.get_member(member_id)
    if not m:
        return {}
    latest = store.latest_metrics(member_id)
    exams = store.list_exams(member_id)

    # 异常指标（flag != normal）
    abnormal = []
    for code, d in latest.items():
        if d.get("flag") and d.get("flag") != "normal":
            abnormal.append({
                "指标": d.get("name"), "值": f"{d.get('value')} {d.get('unit')}",
                "参考": d.get("ref_text") or _ref_text(d),
                "状态": d.get("flag"), "日期": d.get("date"),
            })

    # ★ 生活化四象限（睡眠 / 饮食 / 运动 / 情绪）—— 让 AI 的建议落在日常
    lifestyle = {}
    try:
        ov = LS.lifestyle_overview(member_id)
        lifestyle = {
            "整体": ov.get("overall_label"),
            "四象限": [{
                "维度": q["name"],
                "达标分": q["score"],
                "关键数据": q["details"],
                "可执行建议": q["actions"][:4],
            } for q in ov.get("quadrants", [])],
        }
        wp = LS.weight_plan(member_id)
        if wp.get("ok"):
            lifestyle["体重计划"] = {
                "当前": f"{wp['current_weight']} kg（BMI {wp['bmi']}）",
                "目标": f"{wp['target_weight']} kg（BMI {wp['target_bmi']}）",
                "需减": f"{wp['to_lose']} kg",
                "安全速率": f"每周 {wp['weekly_range_kg'][0]}-{wp['weekly_range_kg'][1]} kg"
                            f"（体重的 0.5%-1%）",
                "预计": f"{wp['weeks_estimate'][0]}-{wp['weeks_estimate'][1]} 周",
                "当前速率": wp["rate_note"],
            }
    except Exception:      # noqa: BLE001 — 生活化算不出来不该拖垮问诊
        lifestyle = {}

    return {
        "姓名": m.get("name"), "关系": m.get("relation"),
        "性别": m.get("gender"), "出生": m.get("birthday"),
        "身高cm": m.get("height_cm"), "体重kg": m.get("weight_kg"),
        "血型": m.get("blood_type"),
        "过敏史": m.get("allergies") or "未记录（用药前必须主动核实）",
        "慢性病": m.get("chronic"),
        "手术史": m.get("surgeries"),
        "家族史": m.get("family_history"),
        "正在服用的药": m.get("meds_current"),
        "生活方式": m.get("lifestyle"),
        "最近异常指标": abnormal,
        "体检记录": [{"日期": e.get("date"), "结论": e.get("conclusion")}
                     for e in exams[:6]],
        "★生活化四象限": lifestyle,
    }


def _ref_text(d: dict[str, Any]) -> str:
    lo, hi = d.get("ref_low"), d.get("ref_high")
    if lo and hi:
        return f"{lo}-{hi} {d.get('unit','')}"
    return d.get("ref_text") or "—"


# ================================================================
# 2·b ★★ 档案按需注入（相关性筛选）
# ---------------------------------------------------------------
# 用户原话：「无论分析什么都调出来我的一些基础情况做陈列
#   （比如肥胖、高尿酸等），真正有效和有意义的太少了」
#
# 根因：`_build_prompt` 把**整个健康档案** json.dumps 进 prompt
#   → 模型每次都从「你的肥胖、高尿酸」开始复述
#   → 用户感觉「没新东西」
#
# 修法：按「问题关键词 × 角色」挑**子集**。
#   · 问「跑步膝盖疼」→ 只给体重/最近运动/骨关节相关异常
#                      → **不给尿酸、不给血脂**
#   · 问「尿酸高怎么办」→ 只给尿酸/肾功能/近期用药/生活方式
#                      → **不给血脂、不给 BMI**
#   · 问「怎么练背」→ 给身高体重/BMI/伤病史/运动记录
#                      → **不给尿酸、不给血脂**
#
# ★ 硬约束：**过敏史 + 正在服用的药**始终给（用药安全）。
# ================================================================

#: 档案字段 → 该字段与哪些主题词相关（命中任一即保留）
_FIELD_TOPICS: dict[str, tuple[str, ...]] = {
    "体重kg": ("体重", "减肥", "减重", "减脂", "胖", "瘦", "bmi", "腰围",
               "运动", "训练", "增肌", "塑形", "热量", "饮食", "营养",
               "体态", "跑", "走", "骑", "游", "练", "拉伸", "热身"),
    "身高cm": ("身高", "bmi", "体重", "减肥", "增肌", "训练", "运动", "营养"),
    "慢性病": ("糖尿病", "高血压", "高血脂", "血脂", "脂肪肝", "尿酸", "痛风",
               "甲状腺", "肾病", "心脏病", "关节", "腰", "膝", "颈椎", "腰围",
               "减肥", "减重", "运动", "训练", "跑", "指标", "偏高", "偏低",
               "异常", "诊断", "体检", "复查", "什么病", "要紧"),
    "手术史": ("术后", "手术", "恢复", "康复", "训练", "运动", "关节",
               "腰", "膝", "跑步", "伤", "锻炼"),
    "家族史": ("遗传", "家族", "风险", "筛查", "什么病", "遗传病"),
    "生活方式": ("睡", "作息", "熬夜", "饮食", "喝酒", "酒", "烟", "运动",
                 "久坐", "步数", "喝水", "钠", "盐", "减重", "减肥", "体重",
                 "作息", "压力", "情绪", "疲劳"),
    "★生活化四象限": ("睡", "作息", "饮食", "运动", "久坐", "步数", "情绪",
                       "压力", "训练", "跑步", "体重", "减重", "减脂", "恢复"),
    "最近异常指标": ("指标", "偏高", "偏低", "异常", "体检", "复查", "尿酸",
                     "血脂", "血糖", "血压", "肝", "肾", "尿酸", "痛风",
                     "关节", "膝盖", "腰", "颈椎", "运动", "跑步", "训练",
                     "受伤", "体重", "bmi", "脂肪肝", "什么病", "要紧吗",
                     "严重", "病因", "原因", "检查", "诊断", "风险"),
    "体检记录": ("体检", "报告", "指标", "异常", "偏高", "偏低", "什么病",
                 "诊断", "复查", "结果", "严重", "原因", "病因"),
    "正在服用的药": ("药", "用药", "服用", "吃", "剂量", "副作用", "禁忌",
                     "相互作用", "停药", "换药", "处方", "能不能吃",
                     "吃什么药", "漏服", "抗", "他汀", "别嘌醇", "二甲双胍",
                     "降压", "降脂", "降尿酸", "运动", "训练", "受伤", "痛",
                     "肿", "不适"),
    "过敏史": (),      # ★ 始终给（用药安全），见 _ALWAYS_FIELDS
    "血型": ("输血", "手术", "住院", "献血", "贫血"),
    "性别": ("减重", "减肥", "热量", "营养", "蛋白", "训练", "增肌",
             "体脂", "骨密度", "更年期", "激素", "代谢", "痛风", "尿酸"),
    "出生": ("年龄", "老年", "骨质", "骨密度", "代谢", "减重", "热量",
             "训练", "运动", "剂量", "肾功能"),
    "姓名": (),        # ★ 始终给（称呼）
    "关系": (),        # ★ 始终给
}

#: ★ 始终保留的字段（安全 + 称呼）
_ALWAYS_FIELDS = ("姓名", "关系", "过敏史", "正在服用的药")

#: 角色 → 它关心的话题词（命中任一 → 保留更多档案）
_ROLE_TOPICS: dict[str, tuple[str, ...]] = {
    "physician": ("指标", "偏高", "偏低", "异常", "诊断", "体检", "报告",
                  "什么病", "病因", "原因", "要紧", "严重", "风险", "复查",
                  "治疗", "方案", "要不要吃药", "检查", "疾病", "血压",
                  "血糖", "血脂", "尿酸", "肝", "肾", "癌", "结节", "肿",
                  "感染", "炎", "痛", "疼", "不舒服", "症状"),
    "pharmacist": ("药", "用药", "吃", "服用", "剂量", "副作用", "禁忌",
                   "相互作用", "停药", "换药", "处方", "能不能吃", "漏服",
                   "开什么药", "抗", "他汀", "别嘌醇", "二甲双胍", "抗生素",
                   "补剂", "保健品", "中药", "针", "输液"),
    "nutritionist": ("吃", "饮食", "食谱", "食补", "药膳", "汤", "粥", "热量",
                     "蛋白", "忌口", "补什么", "喝什么", "能喝酒吗", "减肥",
                     "减重", "减脂", "体重", "bmi", "瘦", "胖", "血脂",
                     "尿酸", "血糖", "脂肪肝", "营养", "维生素", "蛋白粉"),
    "coach": ("运动", "锻炼", "训练", "健身", "跑步", "快走", "力量", "抗阻",
              "拉伸", "热身", "体态", "受伤", "膝", "腰", "肩", "颈", "关节",
              "增肌", "塑形", "减脂", "减重", "体重", "bmi", "胖", "瘦",
              "步数", "久坐", "运动量", "有氧", "无氧", "柔韧", "恢复",
              "心率", "配速", "深蹲", "硬拉", "卧推", "引体", "俯卧撑"),
    "nurse": ("怎么测", "怎么量", "怎么记录", "每天做", "监测", "在家",
              "随访", "复查", "多久", "居家", "记录", "测量", "血压计",
              "血糖仪", "腰围", "体重秤"),
    "advisor": ("怎么办", "要注意", "注意什么", "日常", "护理", "科普",
                "什么意思", "健康吗", "介绍", "为什么", "怎么回事"),
}

#: 指标名关键词 → 主题（用于「最近异常指标」的逐条筛选）
_METRIC_TOPICS: dict[str, tuple[str, ...]] = {
    "尿酸": ("尿酸", "痛风", "风湿", "嘌呤", "酒", "饮食", "体重", "减重",
             "减肥", "运动", "训练", "嘌呤"),
    "血糖": ("血糖", "糖", "糖尿", "胰岛素", "饮食", "体重", "减重",
             "减肥", "运动", "训练", "碳水"),
    "糖化": ("血糖", "糖", "糖尿", "饮食", "体重", "运动"),
    "血脂": ("血脂", "胆固醇", "甘油三酯", "hdl", "ldl", "饮食", "体重",
             "减重", "减肥", "运动", "训练", "脂肪肝"),
    "胆固醇": ("血脂", "胆固醇", "饮食", "体重", "运动", "减重"),
    "甘油三酯": ("血脂", "甘油三酯", "饮食", "体重", "减重", "运动"),
    "低密度": ("血脂", "ldl", "饮食", "他汀", "药物", "体重", "运动"),
    "高密度": ("血脂", "hdl", "运动", "有氧", "体重"),
    "血压": ("血压", "高血压", "头晕", "心慌", "盐", "钠", "运动", "训练",
             "体重", "减重", "睡眠", "心率"),
    "收缩压": ("血压", "盐", "钠", "运动", "体重", "睡眠"),
    "舒张压": ("血压", "盐", "钠", "运动", "体重", "睡眠"),
    "心率": ("心率", "运动", "训练", "跑步", "有氧", "心慌", "头晕", "睡眠"),
    "谷丙转氨酶": ("肝", "转氨酶", "脂肪肝", "药物", "喝酒", "饮食", "体重"),
    "谷草转氨酶": ("肝", "转氨酶", "脂肪肝", "药物", "喝酒", "饮食", "体重"),
    "肝": ("肝", "脂肪肝", "转氨酶", "喝酒", "饮食", "体重", "药物"),
    "肌酐": ("肾", "肾功能", "肌酐", "尿酸", "饮食", "药物", "血压"),
    "尿素": ("肾", "肾功能", "尿酸", "饮食", "药物"),
    "同型半胱氨酸": ("同型", "hcy", "叶酸", "b12", "心血管", "饮食"),
    "血小板": ("血小板", "血常规", "血栓", "感染", "药物"),
    "血红蛋白": ("贫血", "血红蛋白", "疲劳", "乏力", "头晕", "饮食"),
    "bmi": ("bmi", "体重", "胖", "瘦", "减肥", "减重", "减脂", "训练",
            "运动", "营养", "腰围"),
    "体重": ("体重", "胖", "瘦", "减肥", "减重", "减脂", "训练", "运动",
             "营养", "腰围", "热量"),
    "尿酸 ": ("尿酸",),
}


def _blob(text: Any) -> str:
    """把任意档案片段拍平成一行小写文本，用于关键词匹配。"""
    if text is None:
        return ""
    if isinstance(text, (list, tuple)):
        return " ".join(_blob(x) for x in text)
    if isinstance(text, dict):
        return " ".join(f"{k} {_blob(v)}" for k, v in text.items())
    return str(text)


#: ★ 指标相关性的**直接问法映射** —— 问「尿酸」就该给尿酸，问「膝盖」就不给。
#: 只有「问题里直接点名的指标/器官/疾病」才给对应异常项。
_DIRECT_METRIC_MAP: dict[str, tuple[str, ...]] = {
    "尿酸": ("尿酸", "ua", "痛风", "嘌呤", "嘌呤", "风湿"),
    "痛风": ("尿酸", "ua", "痛风", "嘌呤"),
    "血糖": ("血糖", "glu", "hba1c", "糖化", "糖尿", "胰岛素"),
    "糖尿": ("血糖", "glu", "hba1c", "糖化", "糖尿", "胰岛素"),
    "血脂": ("tc", "tg", "hdl", "ldl", "胆固醇", "甘油三酯", "血脂", "低密度",
             "高密度", "脂蛋白"),
    "胆固醇": ("tc", "ldl", "hdl", "胆固醇", "血脂"),
    "甘油三酯": ("tg", "甘油三酯", "血脂"),
    "血压": ("sbp", "dbp", "血压", "高血压", "收缩压", "舒张压"),
    "高��压": ("sbp", "dbp", "血压", "高血压"),
    "血压偏高": ("sbp", "dbp", "血压", "收缩压", "舒张压"),
    "肝": ("alt", "ast", "肝", "转氨酶", "脂肪肝", "肝功"),
    "脂肪肝": ("alt", "ast", "肝", "转氨酶", "脂肪肝", "b超", "腹部"),
    "肾": ("肌酐", "尿素", "肾", "肾功能", "ua", "尿酸"),
    "血小板": ("plt", "血小板", "血常规"),
    "心率": ("hr", "心率", "心跳"),
    "心慌": ("hr", "心率", "心跳", "心慌", "心电图"),
    "胸口": ("心电图", "心脏彩超"),
    "胸闷": ("心电图", "心脏彩超"),
    "心慌": ("心电图", "心脏彩超", "hr", "心率"),
    "肺": ("胸部低剂量ct", "肺", "结节"),
    "结节": ("胸部低剂量ct", "肺", "结节"),
    "ct": ("胸部低剂量ct",),
    "心电图": ("心电图",),
    "心脏彩超": ("心脏彩超",),
    "胃": ("hp", "幽门螺杆菌", "胃", "胃镜", "c13"),
    "幽门螺杆菌": ("hp", "幽门螺杆菌", "胃", "c13", "胃镜"),
    "hp": ("hp", "幽门螺杆菌", "胃", "c13", "胃镜"),
    "颈": ("颈椎", "mri", "颈椎mri"),
    "颈椎": ("颈椎mri", "颈椎"),
    "腰": ("腰围", "腰椎"),
    "膝盖": ("膝", "关节"),
    "膝": ("膝", "关节"),
    "关节": ("关节", "膝", "肩", "踝", "髋", "腕"),
    "肩": ("肩",),
    "踝": ("踝",),
    "骨头": ("骨密度",),
    "骨": ("骨密度",),
    "体重": ("bmi", "体重", "腰围", "体质指数"),
    "胖": ("bmi", "体重", "腰围", "体质指数"),
    "瘦": ("bmi", "体重", "腰围", "体质指数"),
    "bmi": ("bmi", "体重", "腰围", "体质指数", "体质指数"),
    "腰围": ("腰围", "bmi", "体重"),
    "肥胖": ("bmi", "体重", "腰围", "体质指数"),
    "睡眠": ("睡眠",),
    "失眠": ("睡眠",),
    "睡不着": ("睡眠",),
    "打鼾": ("睡眠",),
    "疲劳": ("血红蛋白", "肝", "alt", "ast", "睡眠", "甲状腺"),
    "贫血": ("血红蛋白", "血常规"),
    "同型半胱氨酸": ("hcy", "同型"),
    "hcy": ("hcy", "同型"),
    "幽门": ("hp", "幽门螺杆菌", "胃", "c13"),
    "口腔": ("口腔", "牙"),
    "牙": ("口腔", "牙"),
    "咽喉": ("耳鼻喉", "咽", "喉"),
    "咽": ("耳鼻喉", "咽", "喉"),
    "耳": ("耳鼻喉", "耳"),
    "头": ("头颅mri", "头颅"),
    "头颅": ("头颅mri", "头颅"),
    "核磁": ("mri",),
    "mri": ("mri",),
    "体检": (),      # ★ 「体检」= 泛问 → 不做指标特化（见下）
    "报告": (),
    "指标": (),
    "异常": (),
    "偏高": (),
    "偏低": (),
    "复查": (),
    "检查": (),
    "什么病": (),
    "要紧": (),
    "严重": (),
    "诊断": (),
    "风险": (),
    "病因": (),
    "原因": (),
    "治疗": (),
    "方案": (),
    "要做什么": (),
    "怎么办": (),
    "要注意": (),
    "注意什么": (),
    "日常": (),
    "护理": (),
    "介绍": (),
    "什么意思": (),
    "健康吗": (),
    "运动": ("bmi", "体重", "腰围"),   # 运动相关 → 体重/BMI 有用
    "训练": ("bmi", "体重", "腰围"),
    "健身": ("bmi", "体重", "腰围"),
    "跑步": ("bmi", "体重", "腰围"),
    "锻炼": ("bmi", "体重", "腰围"),
    "增肌": ("bmi", "体重"),
    "减脂": ("bmi", "体重", "腰围"),
    "减肥": ("bmi", "体重", "腰围"),
    "减重": ("bmi", "weight", "腰围", "体质指数"),
    "怎么练": ("bmi", "体重", "腰围"),
    "拉伸": (),
    "体态": (),
    "受伤": (),
    "发热": ("plt", "血常规", "肝", "alt", "ast"),
    "发烧": ("plt", "血常规", "肝", "alt", "ast"),
    "咳嗽": (),
    "头晕": ("sbp", "dbp", "血压", "hr", "心率", "血红蛋白", "血糖", "glu"),
    "头痛": ("头颅", "mri", "sbp", "dbp", "血压"),
    "乏力": ("血红蛋白", "肝", "alt", "ast", "睡眠", "甲状腺", "血糖", "glu"),
    "累": ("血红蛋白", "肝", "alt", "ast", "睡眠", "甲状腺", "血糖", "glu"),
}


def _metric_relevant(item: dict[str, Any], q_topics: set[str],
                      q_words: set[str]) -> bool:
    """★ 一条异常指标是否与本次问题相关。

    ★ 判定**以问题为主**（角色不参与）：
      1. 指标名/结论里出现了问题里点名的东西 → 相关
      2. 问题里点名了某个器官/疾病，而指标属于那个系统 → 相关
      3. 泛问（「体检」「指标」「偏高」）→ **不给任何具体异常项**
         （那正是「陈列」的来源 —— 泛问就不该靠陈列回答）
    """
    blob = _blob(item).lower()
    name = str(item.get("指标") or "").lower()

    # ① 问题直接点名了这条指标（尿酸、血压、BMI…）
    for direct in _DIRECT_METRIC_MAP:
        if direct in q_words and direct in blob:
            return True

    # ② 指标属于问题点名的系统
    for direct, keys in _DIRECT_METRIC_MAP.items():
        if direct not in q_words:
            continue
        if not keys:
            continue
        for k in keys:
            if k in name or k in blob:
                return True

    return False


def _relevant_ctx(ctx: dict[str, Any], question: str,
                  role_key: str = "") -> dict[str, Any]:
    """★ 按问题 + 角色挑档案子集 —— 只给**与本次问题相关**的字段。

    ★ 规则：
      1. **过敏史 / 正在服用的药** 始终给（用药安全红线）。
      2. 姓名 / 关系 始终给（称呼）。
      3. 其余字段：字段主题词 ∩ (问题主题词 ∪ 角色主题词) 才保留。
      4. **「最近异常指标」逐条筛**：只留与问题相关的异常项。
      5. 一个子集都没命中时 → 只给「始终字段 + 空态说明」，
         **绝不**退化成「全量档案」。
    """
    if not ctx:
        return {}
    q = (question or "").lower()
    # ★ 问题主题 = 问题里出现的所有已知主题词（**问题主导**）
    q_topics: set[str] = set()
    for kws in list(_FIELD_TOPICS.values()) + list(_ROLE_TOPICS.values()):
        for kw in kws:
            if kw.lower() in q:
                q_topics.add(kw)
    # ★ 问题里出现的**直接词**（用于指标筛选）
    q_words: set[str] = set()
    for w in _DIRECT_METRIC_MAP:
        if w in q:
            q_words.add(w)
    # 问题里的字词（短词，2-4 字），用于指标名直接匹配
    q_words |= {w for w in re.findall(r"[\u4e00-\u9fa5a-zA-Z]{2,6}", q)
                if w in _DIRECT_METRIC_MAP}
    # 角色主题（**只影响档案字段**，不影响指标筛选）
    r_topics: set[str] = set(_ROLE_TOPICS.get(role_key or "", ()))
    # ★ 字段相关性 = 问题主题 ∪ 角色主题
    active = q_topics | r_topics

    out: dict[str, Any] = {}
    for key, val in ctx.items():
        if key in _ALWAYS_FIELDS:
            out[key] = val
            continue
        topics = _FIELD_TOPICS.get(key)
        if topics is None:
            # 未登记的字段 → 默认**不给**（宁缺毋滥，避免新的陈列源）
            continue
        if key == "最近异常指标":
            items = val if isinstance(val, list) else []
            keep = [i for i in items if _metric_relevant(i, q_topics, q_words)]
            if keep:
                out[key] = keep
            continue
        if topics and (set(topics) & active):
            out[key] = val
            continue
        # 字段文本里直接出现了问题关键词 → 也算相关
        if _blob(val).lower() and any(kw.lower() in _blob(val).lower()
                                      for kw in q_topics):
            out[key] = val
    return out


def _team_keys(question: str, explicit: str = "") -> list[str]:
    """会诊组里有哪些角色（用于放宽档案相关性）。"""
    try:
        t = route_team(question, explicit)
    except Exception:      # noqa: BLE001
        return []
    return list(t.get("team") or [])


def _relevant_team(question: str, team: list[str],
                   primary: str = "") -> list[str]:
    """★ 判断会诊组里**哪些角色真的会参与作答**。

    根因：`route_team` 会给「怎么练背」也带上 nutritionist（教练的固定搭档），
         于是所有问题都被当成「多人会诊」→ 输出结构塌成 3 段，
         丢了「## 依据」「## 生活方式」这些分区。
    修法：**队友必须与问题有专业相关性**才算参与。
         - 「怎么练背」：营养师（吃）不相关 → 只教练答 → 单角色结构
         - 「怎么减肥」：营养师（吃/热量）相关 → 双角色 → 多人结构
    """
    q = (question or "").lower()
    q_topics: set[str] = set()
    for kws in list(_FIELD_TOPICS.values()) + list(_ROLE_TOPICS.values()):
        for kw in kws:
            if kw.lower() in q:
                q_topics.add(kw)
    if not q_topics:
        # 泛问 → 只让主答角色答（泛问最需要聚焦，不是更需要多人）
        return [primary] if primary else list(team[:1])
    out = [primary] if primary else []
    for k in team:
        if k in out:
            continue
        topics = set(_ROLE_TOPICS.get(k, ()))
        # ★ 顾问只在**确实有症状描述**时参与（问诊）；
        #   「尿酸高怎么办」是指标解读，不是症状 → 顾问不参与 → 保持单角色结构。
        if k == "advisor":
            if any(w in q for w in _SYMPTOM_WORDS):
                out.append(k)
            continue
        # 该角色的专业主题 与 问题主题 有交集 → 相关
        if topics & q_topics:
            out.append(k)
    return out or ([primary] if primary else list(team[:1]))


def _team_system(team: list[str], primary: str,
                 roles: dict[str, dict[str, Any]] | None = None) -> str:
    """★ 多角色会诊的 system prompt —— 让队友**真的参与作答**。

    之前：只用主答角色的 system_prompt，队友只是元数据 → AI 不知道它们在。
    现在：把每个角色的职责写清楚，并要求**分段作答**。
    """
    roles = roles or {r["key"]: r for r in store.list_roles()}
    if not team or len(team) <= 1:
        return (roles.get(primary, {}).get("system_prompt")
                or "你是一名严谨的医疗团队成员，回答要基于给定的 skill 原文和档案。")
    parts = []
    for k in team:
        r = roles.get(k, {})
        name = r.get("name") or k
        duty = r.get("duties") or ""
        scope = r.get("scope") or ""
        parts.append(
            "【%s · %s】\n职责：%s\n边界：%s"
            % (name, r.get("title") or "", duty, scope))
    head = ("你是医疗团队的一次**联合会诊**。本次由以下角色共同回答：\n\n"
            + "\n\n".join(parts)
            + "\n\n【★ 多人会诊的作答规则】\n"
            "1. **先由主答角色（%s）给总纲结论**，一句话说清核心判断。\n"
            "2. 然后**每个角色用 `### <角色名>` 作为小标题分段作答**，"
            "各自只讲自己专业范围内的事 —— 不要互相重复。\n"
            "3. **同一件事不要两个角色各说一遍**："
            "教练讲「怎么动」，营养师讲「怎么吃」，"
            "医师讲「需不需要查/治」，药师讲「用药注意什么」。\n"
            "4. 最后用 `## 行动` 汇总**合并后的**行动清单（去重、带数字、带时间点）。\n"
            "5. 各角色的边界依然生效 —— 不越界开药、不下诊断结论。\n"
            "6. 结尾固定加一行：`> 本建议不构成处方，须由门诊医生面诊后决定。`"
            % (roles.get(primary, {}).get("name") or primary))
    return head


def _merge_ctx(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """合并两个档案子集（取并集，列表去重）。"""
    out = dict(a or {})
    for k, v in (b or {}).items():
        if k not in out:
            out[k] = v
        elif isinstance(out[k], list) and isinstance(v, list):
            seen = {json.dumps(x, ensure_ascii=False, sort_keys=True)
                    for x in out[k]}
            for x in v:
                key = json.dumps(x, ensure_ascii=False, sort_keys=True)
                if key not in seen:
                    out[k].append(x)
                    seen.add(key)
    return out


def _ctx_is_thin(ctx: dict[str, Any]) -> bool:
    """子集是否「几乎没有信息」——用来决定要不要在 prompt 里说明。"""
    keys = set(ctx) - set(_ALWAYS_FIELDS) - {"姓名", "关系"}
    return not keys


# ================================================================
# 2·c ★ 会话上下文（连贯性）
# ---------------------------------------------------------------
# 用户原话：「连贯性不强，跟进性也很差」
#
# 之前每次 `consult()` 是**独立**的 —— 用户问「我尿酸高怎么办」，
# 下一句问「那运动呢？」，AI 根本不知道上文说了什么。
#
# 修法：同 `session_id` 的最近 N 轮（问题 + 结论摘要）带上。
#   ★ 上下文给**精简版** —— 不是把历史全文再塞一遍（那又是新的「陈列」）。
# ================================================================

#: 带进上下文的轮数
CONTEXT_TURNS = 4

#: 追问判定词（出现即视为「追问」）
_FOLLOWUP_WORDS = ("那", "然后", "还有呢", "接着", "再说", "另外",
                   "上面说", "刚才说", "你说的", "这个方案", "这个计划",
                   "接下来", "怎么做", "具体点", "详细", "为什么这样",
                   "运动呢", "饮食呢", "睡眠呢")


def _summarize_reply(reply: str, limit: int = 220) -> str:
    """把上一轮回答压成一段**结论摘要**（不是全文复述）。"""
    if not reply:
        return ""
    text = str(reply)
    # 去掉红旗横幅
    if "🚨 **红旗症状预警**" in text:
        text = text.split("🚨 **红旗症状预警**", 1)[-1]
    # 优先取「## 结论」段
    concl = ""
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("## ") and "结论" in s:
            continue
        if concl or (s.startswith("## ") and not concl):
            if s.startswith("## ") and not concl:
                continue
            concl += s
        if len(concl) > limit:
            break
    if not concl:
        concl = " ".join(x.strip() for x in text.splitlines()
                         if x.strip() and not x.strip().startswith("#"))
    concl = concl.strip()
    if len(concl) > limit:
        concl = concl[:limit].rstrip() + "…"
    return concl


def _is_followup(question: str, history: list[dict[str, Any]]) -> bool:
    """这是新问题还是追问上文？"""
    q = (question or "").strip()
    if not history:
        return False
    if len(q) <= 12 and any(w in q for w in ("那", "呢", "还有", "然后")):
        return True
    if any(w in q for w in _FOLLOWUP_WORDS):
        return True
    # 问题里出现「上面/刚才/这个方案/你说的」→ 明确追问
    if any(w in q for w in ("上面", "刚才", "你说的", "这个方案", "这个计划",
                            "前面", "之前")):
        return True
    return False


def session_context(session_id: str, member_id: int = 0,
                    turns: int = CONTEXT_TURNS) -> dict[str, Any]:
    """取最近 N 轮（问题 + 结论摘要）作为连贯性上下文。"""
    if not session_id:
        return {"turns": [], "is_followup": False, "last_conclusion": "",
                "last_question": "", "last_role": ""}
    try:
        rows = store.list_chats(session_id, limit=200)
    except Exception:      # noqa: BLE001 — 上下文读不到不该拖垮问诊
        rows = []
    # ★ 只要**本轮之前**的（最后一条是上一次问诊，也可能就是刚才那条）
    rows = [r for r in rows if str(r.get("user_msg") or "").strip()]
    # 同一 session 里可能混了不同成员 → 只取本次成员的
    if member_id:
        same = [r for r in rows if int(r.get("member_id") or 0) == int(member_id)]
        if same:
            rows = same
    recent = rows[-turns:]
    out_turns = []
    for r in recent:
        out_turns.append({
            "问": str(r.get("user_msg") or "")[:120],
            "结论": _summarize_reply(str(r.get("reply") or "")),
            "角色": str(r.get("role_name") or ""),
            "时间": str(r.get("created_at") or ""),
        })
    last = recent[-1] if recent else {}
    return {
        "turns": out_turns,
        "is_followup": _is_followup(question=last.get("user_msg") or "", history=recent)
                       if False else False,   # ← 占位，下面用真正的 question 覆盖
        "last_conclusion": _summarize_reply(str(last.get("reply") or "")),
        "last_question": str(last.get("user_msg") or "")[:120],
        "last_role": str(last.get("role_name") or ""),
    }


def _session_context_for(session_id: str, question: str, member_id: int = 0,
                          turns: int = CONTEXT_TURNS) -> dict[str, Any]:
    """session_context 的最终版（带 is_followup 判定）。"""
    ctxd = session_context(session_id, member_id, turns)
    ctxd["is_followup"] = _is_followup(question, [
        {"user_msg": t["问"]} for t in ctxd["turns"]])
    return ctxd


# ================================================================
# 2·d ★ 跟进项（follow-up）
# ---------------------------------------------------------------
# 用户原话：「跟进性也很差」
#
# 修法：会诊给出「行动」后 → 落一条 `health_tasks` 跟进项
#   （title=要做什么 / due_at=复查或复查时间点 / why=为什么）
#   → 下次会诊时**主动**带上：「上次让你做的 X，做了吗？结果如何？」
# ================================================================

#: 会诊后**默认**落一条跟进项（没有明确行动时的兜底）
DEFAULT_FOLLOWUP_DAYS = 14


def _extract_actions(reply: str, skills: list[dict[str, Any]],
                     role_key: str) -> list[dict[str, Any]]:
    """从回答里抽出「要做的事」——用来生成跟进项。

    ★ 只抽**用户自己能做**的事（不抽「去医院」—— 那是另一类任务，
      由方案/任务表管）。抽不出来就返回空，由调用方兜底。
    """
    acts: list[dict[str, Any]] = []
    text = str(reply or "")
    # 优先抓「### 今天」「### 这周」小节里的条目
    lines = text.splitlines()
    in_action = False
    for ln in lines:
        s = ln.strip()
        if s.startswith("## "):
            in_action = ("行动" in s or "今天" in s or "这周" in s
                         or "要做" in s or "目标" in s)
            continue
        if s.startswith("### "):
            in_action = True
            continue
        if not in_action or not s:
            continue
        if not (s.startswith("-") or s.startswith("*") or s.startswith("数字")
                or re.match(r"^\d+[.、)]", s)):
            continue
        body = re.sub(r"^[-*]\s*|^\d+[.、)]\s*", "", s).strip()
        if not body:
            continue
        # 排除纯「去医院」类
        if any(w in body for w in ("立即前往", "急诊", "叫救护车", "120")):
            continue
        title = _clean_action(body)
        if not title:
            continue
        acts.append({"title": title[:80], "detail": body[:300]})
    return acts[:4]


def _clean_action(text: str) -> str:
    """★ 把一条 markdown 行动项清洗成**可读的短标题**。

    之前的 bug：直接把 `**体重：91.3 kg → 86.5–88.0 kg**，按每周下降…`
    整句塞进 title → 跟进项标题变成一坨。
    现在：去 markdown 标记 → 取第一个可读的短句 → 限长。
    """
    t = str(text or "").strip()
    # 去 markdown 表格行
    if t.startswith("|") or set(t) <= set("|-: "):
        return ""
    # 去行内 markdown
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", t)
    t = re.sub(r"\*(.+?)\*", r"\1", t)
    t = re.sub(r"`(.+?)`", r"\1", t)
    t = re.sub(r"^[-–—•\u2022]\s*", "", t)
    t = re.sub(r"^\d+[.、)]\s*", "", t)
    t = t.strip()
    if not t:
        return ""
    # 取第一句（按中英文句读）
    m = re.split(r"(?<=[。！？；])|(?<=[.!?;])\s", t, maxsplit=1)
    first = (m[0] if m else t).strip()
    # 太短（如「好」「对」）→ 跳过
    if len(first) < 4:
        return ""
    # ★ 长度上限 26 字 —— 跟进项标题要在提醒卡片上一行显示完
    if len(first) > 26:
        # 优先在逗号/顿号/分号处断开，保留前半句
        cut = -1
        for sep in ("，", ",", "；", ";", "、", "——", " "):
            pos = first.rfind(sep, 4, 26)
            if pos > cut:
                cut = pos
        if cut > 6:
            first = first[:cut]
        else:
            first = first[:26]
        first = first.rstrip("，,、；; ") + "…"
    return first


def _followup_due_days(text: str, default: int = DEFAULT_FOLLOWUP_DAYS) -> int:
    """从回答里找复查/随访间隔（周 → 天）。找不到用默认。

    ★ 优先级：具体复查时间 > 阶段计划 > 默认。
      「3 个月后复查尿酸」→ 90 天（这是真正的复查时间点）
      「4 周内建立每周快走」→ 28 天（阶段计划的第一个节点）
      「每周 150 分钟」→ 默认 14 天（没有明确时间点）
    """
    t = str(text or "")
    # ① 明确的复查/随访时间点（优先）
    for pat, mult in ((r"(\d+)\s*个?月后复查", 30),
                      (r"复查.*?(\d+)\s*个?月", 30),
                      (r"(\d+)\s*周后复查", 7),
                      (r"复查.*?(\d+)\s*周", 7),
                      (r"(\d+)\s*天后复查", 1),
                      (r"复查.*?(\d+)\s*天", 1)):
        m = re.search(pat, t)
        if m:
            try:
                return max(1, int(m.group(1)) * mult)
            except ValueError:
                pass
    # ② 阶段计划的第一个节点（「4 周内」「12 周内」）
    m = re.search(r"(\d+)\s*个?月内", t)
    if m:
        try:
            return max(7, int(m.group(1)) * 30)
        except ValueError:
            pass
    m = re.search(r"(\d+)\s*周内", t)
    if m:
        try:
            return max(7, int(m.group(1)) * 7)
        except ValueError:
            pass
    # ③ 泛化的时间单位
    m = re.search(r"(\d+)\s*个?月后", t)
    if m:
        try:
            return max(7, int(m.group(1)) * 30)
        except ValueError:
            pass
    m = re.search(r"(\d+)\s*周后", t)
    if m:
        try:
            return max(1, int(m.group(1)) * 7)
        except ValueError:
            pass
    m = re.search(r"(\d+)\s*天后", t)
    if m:
        try:
            return max(1, int(m.group(1)))
        except ValueError:
            pass
    return default


def _create_followups(member_id: int, reply: str, question: str,
                      role_key: str, skills: list[dict[str, Any]],
                      session_id: str = "") -> list[dict[str, Any]]:
    """会诊后生成跟进项（写进 health_tasks）。返回新建的跟进项列表。"""
    if not member_id:
        return []
    acts = _extract_actions(reply, skills, role_key)
    if not acts:
        # 兜底：给一条「按上面方案执行 + 记录」的跟进
        acts = [{"title": "按本次建议执行并记录结果",
                 "detail": "按本次给出的方案执行，记录执行情况与感受。"}]
    days = _followup_due_days(reply)
    due = (date.today() + timedelta(days=days)).isoformat()
    created: list[dict[str, Any]] = []
    for a in acts[:3]:
        try:
            tid = store.upsert_task(member_id, {
                "title": a["title"][:120],
                "category": "随访",
                "due_at": due,
                "tier": "P1",
                "department": "",
                "why": "来自会诊：%s" % (question or "")[:120],
                "status": "pending",
                "result": "",
            })
            created.append({"id": tid, "title": a["title"][:120],
                            "due_at": due, "detail": a["detail"]})
        except Exception:      # noqa: BLE001 — 跟进写失败不该让整次问诊失败
            continue
    return created


def pending_followups(member_id: int, limit: int = 5) -> list[dict[str, Any]]:
    """待办的跟进项（下次会诊时主动带上）。"""
    if not member_id:
        return []
    try:
        tasks = store.list_tasks(member_id, status="pending")
    except Exception:      # noqa: BLE001
        return []
    out = []
    for t in tasks:
        out.append({
            "id": t.get("id"),
            "title": str(t.get("title") or ""),
            "due_at": str(t.get("due_at") or ""),
            "category": str(t.get("category") or ""),
            "why": str(t.get("why") or "")[:160],
        })
    return out[:limit]


def due_reminders(member_id: int, days_ahead: int = 7) -> list[dict[str, Any]]:
    """★ 到期/即将到期的提醒（用于模块首页的提醒卡片）。

    返回带 `urgency` 字段的列表：
      overdue（已过期未做）/ due（今天到期）/ soon（days_ahead 内到期）
    """
    if not member_id:
        return []
    today = date.today()
    horizon = (today + timedelta(days=days_ahead)).isoformat()
    today_s = today.isoformat()
    try:
        tasks = store.list_tasks(member_id, status="pending")
    except Exception:      # noqa: BLE001
        return []
    out = []
    for t in tasks:
        due = str(t.get("due_at") or "")
        if not due:
            continue
        if due < today_s:
            urgency = "overdue"
        elif due == today_s:
            urgency = "due"
        elif due <= horizon:
            urgency = "soon"
        else:
            continue
        days = 0
        try:
            days = (date.fromisoformat(due[:10]) - today).days
        except ValueError:
            days = 0
        out.append({
            "id": t.get("id"),
            "title": str(t.get("title") or ""),
            "due_at": due,
            "urgency": urgency,
            "days_left": days,
            "category": str(t.get("category") or ""),
            "department": str(t.get("department") or ""),
            "why": str(t.get("why") or "")[:200],
            # ★ 明确的行动按钮（前端直接照这个渲染，点 POST /api/reminders/{id}/action）
            "actions": [
                {"key": "record_weight", "label": "记录今天体重",
                 "endpoint": "/api/reminders/%s/action" % t.get("id"),
                 "method": "POST",
                 "body": {"action": "record_weight",
                          "member_id": int(member_id or 0), "value": 0}},
                {"key": "complete", "label": "标记已完成",
                 "endpoint": "/api/reminders/%s/action" % t.get("id"),
                 "method": "POST",
                 "body": {"action": "complete", "result": ""}},
                {"key": "postpone", "label": "延期",
                 "endpoint": "/api/reminders/%s/action" % t.get("id"),
                 "method": "POST",
                 "body": {"action": "postpone", "days": 7}},
            ],
        })
    order = {"overdue": 0, "due": 1, "soon": 2}
    out.sort(key=lambda x: (order.get(x["urgency"], 3), x["due_at"]))
    return out


def reminder_teaser(member_id: int, limit: int = 3) -> str:
    """提醒的**一句话**摘要（用于会诊开场主动提及）。"""
    rs = due_reminders(member_id)
    if not rs:
        return ""
    bits = []
    for r in rs[:limit]:
        if r["urgency"] == "overdue":
            bits.append("「%s」（已逾期 %d 天）" % (r["title"][:40],
                                                 abs(r["days_left"])))
        elif r["urgency"] == "due":
            bits.append("「%s」（今天到期）" % r["title"][:40])
        else:
            bits.append("「%s」（%d 天后）" % (r["title"][:40], r["days_left"]))
    return "；".join(bits)


# ================================================================
# 3. 会诊（核心）
# ================================================================
async def consult(session_id: str, member_id: int, question: str,
                  role_key: str = "", use_ai: bool = True,
                  template_key: str = "") -> dict[str, Any]:
    """一轮医疗团队会诊。"""
    from hub.modules.health import ai_helper

    role = route_role(question, role_key)
    skills = K.match_skills(question, limit=4)
    red_flags = K.match_red_flags(question)
    ctx = member_context(member_id)

    # ★★ 2026-12-04：档案按需注入 —— 只把**与本次问题相关**的子集给 AI。
    #   整份档案塞进去 → 模型每次从「你的肥胖、高尿酸」开始复述 → 用户觉得没新东西。
    role_key_ = role.get("key", "advisor")
    relevant = _relevant_ctx(ctx, question, role_key_)
    # ★ 会诊组（多角色）—— 但**只保留真正相关的角色**
    team_info = route_team(question, role_key)
    raw_team = list(team_info.get("team") or [role_key_])
    if role_key_ not in raw_team:
        raw_team.insert(0, role_key_)
    team_keys = _relevant_team(question, raw_team, role_key_)
    # ★ 会诊组里若有其它角色，也算一个主题来源（多角色会诊要看更宽一点）
    if len(team_keys) > 1:
        for k in team_keys:
            relevant = _merge_ctx(relevant,
                                  _relevant_ctx(ctx, question, k))
    # ★ 队友角色的 skill 也要检索 —— 否则「怎么减肥」只有教练的 skill，
    #   营养师答不出「怎么吃」
    for k in team_keys:
        if k == role_key_:
            continue
        for s in K.match_skills(question, limit=2):
            if s["code"] not in [x["code"] for x in skills]:
                sk = K.SKILLS and next((x for x in K.SKILLS
                                        if x["code"] == s["code"]), None)
                if sk is not None:
                    skills.append(sk)
    skills = skills[:6]

    # ★ 连贯性：同 session 最近 N 轮
    session_ctx = _session_context_for(session_id, question, member_id)
    # ★ 跟进项：上次让你做的
    followups = pending_followups(member_id)
    # ★ 到期提醒
    reminder = reminder_teaser(member_id)

    # ★ 选标准回复模板（红旗 → emergency，用药 → medication，其余按内容选）
    tpl_key = template_key or TPL.pick_template(question, role.get("key", ""))
    if red_flags:
        tpl_key = "emergency"

    # skill 原文（有出处）
    skill_text = "\n\n".join(K.skill_content_text(s) for s in skills)
    # 也带上红旗规则
    rf_text = ""
    if red_flags:
        rf_text = "\n\n".join(
            f"🚨 {r['symptom']} → 可能 {r['points_to']} → {r['department']}"
            for r in red_flags)

    system = _team_system(team_keys, role_key_)

    if not use_ai:
        reply = _rule_reply(role, skills, red_flags, relevant, question)
        provider = model = "rules"
    else:
        prompt = _build_prompt(question, relevant, skill_text, rf_text, skills,
                               tpl_key,
                               session_ctx=session_ctx,
                               followups=followups,
                               reminder=reminder,
                               team=team_keys,
                               primary=role_key_)
        try:
            r = await ai_helper.chat(system, prompt)
            reply = r.get("text", "")
            provider = r.get("provider", "")
            model = r.get("model", "")
        except ai_helper.HealthAIError as e:
            reply = f"⚠️ AI 暂时不可用（{e}）。以下是规则库的兜底回答：\n\n" + \
                    _rule_reply(role, skills, red_flags, relevant, question)
            provider = model = "rules"

    # 红旗前置：命中红旗就在最前面插警示
    banner = ""
    if red_flags:
        banner = "🚨 **红旗症状预警**\n\n"
        for r in red_flags:
            banner += (f"- **{r['symptom']}**\n"
                       f"  → 可能指向：{r['points_to']}\n"
                       f"  → 请立即前往：**{r['department']}**\n"
                       f"  → 不要等下次体检\n")
        banner += "\n"

    needs_human = bool(red_flags) or _needs_human(question, skills)

    cid = store.add_chat(session_id, member_id, role.get("key", "advisor"),
                          role.get("name", ""), question,
                          banner + reply,
                          [s["code"] for s in skills],
                          provider, model, needs_human)

    # ★ 结构化（前端渲染卡片 + 图表）
    structured = TPL.parse_structured(reply, tpl_key)

    # ★★ 跟进项生成（2026-12-04）
    #   会诊给出行动后 → 落一条 health_tasks 跟进项
    #   → 下次会诊自动带上「上次让你做的，做了吗？」
    new_followups: list[dict[str, Any]] = []
    try:
        new_followups = _create_followups(member_id, reply, question,
                                          role_key_, skills, session_id)
    except Exception:      # noqa: BLE001 — 跟进写失败不该让问诊失败
        new_followups = []

    return {
        "ok": True,
        "session_ctx": {"is_followup": session_ctx.get("is_followup", False),
                        "turns": session_ctx.get("turns", []),
                        "last_conclusion": session_ctx.get("last_conclusion", "")},
        "followups": followups,
        "new_followups": new_followups,
        "reminders": due_reminders(member_id),
        "chat_id": cid,
        "role": {"key": role.get("key"), "name": role.get("name"),
                 "emoji": role.get("emoji"), "title": role.get("title"),
                 "duties": role.get("duties"), "scope": role.get("scope")},
        "team": [{"key": k,
                  "name": (store.get_role(k) or {}).get("name", k),
                  "emoji": (store.get_role(k) or {}).get("emoji", ""),
                  "title": (store.get_role(k) or {}).get("title", ""),
                  "reason": (team_info.get("reasons") or {}).get(k, "")}
                 for k in team_keys],
        "reply": banner + reply,
        "template": {"key": tpl_key,
                     "name": (TPL.TEMPLATES.get(tpl_key) or {}).get("name", "")},
        "structured": structured,
        "skills_used": [{"code": s["code"], "name": s["name"],
                         "category": s["category"],
                         "evidence": s.get("evidence_level", ""),
                         "guideline": s.get("guideline", ""),
                         "warning": s.get("warning", "")}
                        for s in skills],
        "red_flags": red_flags,
        "needs_human": needs_human,
        "provider": provider,
        "model": model,
    }


def _build_prompt(question: str, ctx: dict[str, Any], skill_text: str,
                  rf_text: str, skills: list[dict[str, Any]],
                  template_key: str = "",
                  session_ctx: dict[str, Any] | None = None,
                  followups: list[dict[str, Any]] | None = None,
                  reminder: str = "",
                  team: list[str] | None = None,
                  primary: str = "") -> str:
    parts = []
    if ctx:
        parts.append(
            "【我的健康档案（仅与本次问题相关的部分）】\n"
            + json.dumps(ctx, ensure_ascii=False, indent=1))
    if skill_text:
        parts.append("【医学知识库（以下内容有指南出处，请据此作答，不要凭记忆补充剂量）】\n"
                     + skill_text)
    if rf_text:
        parts.append("【🚨 本次对话命中的红旗症状，必须在回答最前面提示就医】\n" + rf_text)
    parts.append(f"【我的问题】\n{question}")
    # ★ 标准回复模板（写进 prompt，不只是前端渲染）
    if team and len(team) > 1:
        # 多角色 → 单一角色的严格分段会互相打架（两个角色都要「## 结论」）
        parts.append(
            "【★ 多人会诊的输出结构】\n"
            "1. `## 结论` —— 主答角色给的一句话总判断（1-3 句）。\n"
            "2. `### <角色名>` —— 每个参与角色各一段，"
            "只讲自己专业范围内的内容，不重复。\n"
            "3. `## 行动` —— 合并后的行动清单（去重、带数字、带时间点）。\n"
            "4. `## 红旗提示` —— 什么情况要立刻就医（没有就写「本次未触发红旗信号」）。\n"
            "5. `> 本建议不构成处方，须由门诊医生面诊后决定。`\n"
            "★ **不要**给每个角色都套一遍完整的 5 段模板 —— "
            "那样会变成重复的陈列。")
    else:
        parts.append(TPL.template_block(template_key))
    # ★★ 「不要陈列」的硬指令（2026-12-04）
    #   用户原话：「无论分析什么都调出来我的一些基础情况做陈列
    #   （比如肥胖、高尿酸等），真正有效和有意义的太少了」
    #   → 档案只给**子集**还不够 —— 模型仍可能把子集当开场白复述一遍。
    #   → 所以要在 prompt 里**明确禁止复述**。
    parts.append(
        "【★ 回答要求 —— 最重要的一条在第 0 条】\n"
        "0. **用户已经知道自己的基础情况，绝对不要复述档案。**\n"
        "   · 档案里的每一项（肥胖、尿酸高、血脂高等）**用户自己清楚**，"
        "你复述一遍对他没有任何价值，只会显得在「陈列」。\n"
        "   · **只回答用户问的那一件事。**如果档案里某个数据和本次问题无关，"
        "**一个字都不要提** —— 不要「顺便一提」「另外你还有XX问题」。\n"
        "   · 只有当某个档案数据**直接决定**你给出的建议时才引用它"
        "（例如问「尿酸高怎么办」，可以引用尿酸值，因为它是这条建议的依据）。\n"
        "   · 不要用「根据你的档案」「你的情况是……」开头。直接给结论。\n"
        "0-b. **知识库里的「条件性禁忌」不要乱套。**\n"
        "   知识库原文里有很多「高尿酸者应避免…」「高血压者需先…」"
        "这类**条件句**。\n"
        "   · 只有当**档案里本次给了该指标**（或上文该问题正在讨论它）"
        "**且它与本次问题真的相关**时，才可以引用这条条件句。\n"
        "   · 档案没给这个指标 → **直接忽略这条条件句**，不要凭常识套上去"
        "（例如问「怎么练背」，档案没给尿酸，就不要写「高尿酸者应避免力竭」）。\n"
        "   · 档案给了但与本次问题无关 → 同样不提（仍受第 0 条约束）。\n"
        "1. 先给结论，再给依据（引用本次用到的具体数值），再给动作\n"
        "2. 用到的每条医学结论后面用括号标出处（如「中国血脂管理指南 2023」）\n"
        "3. 涉及用药必须写清「用药前必查项」和「禁忌」，"
        "并写明「请咨询医生/药师，不要自行停药或改药」\n"
        "4. 简洁、直接、数据支撑，不说套话\n"
        "5. 结尾一行注明：本建议不构成处方，须由门诊医生面诊后决定")

    # ★ 连贯性：把上文带进来
    if session_ctx and session_ctx.get("turns"):
        turns = session_ctx["turns"]
        lines = []
        for i, t in enumerate(turns, 1):
            lines.append(
                "第 %d 轮 · 我问：%s\n"
                "        你给的结论：%s"
                % (i, t.get("问", ""), t.get("结论", "") or "（无）"))
        if session_ctx.get("is_followup"):
            head = ("【★ 上文对话（这是**追问**，请接上文回答）】\n"
                    "用户上一轮问的是：「%s」\n"
                    "你上一轮给的结论是：「%s」\n"
                    "**这一轮用户在追问同一件事** —— 必须显式承接上文："
                    "用「按你上面说的…」/「接着上次…」的句式把上下文接上，"
                    "**不要重新从零开始讲一遍**。\n"
                    % (session_ctx.get("last_question", ""),
                       session_ctx.get("last_conclusion", "")))
        else:
            head = ("【上文对话（供参考）】\n"
                    "用户之前问过：「%s」\n"
                    "如果本轮与它无关，**就不要提它**；"
                    "如果相关，可以引用上面的结论。\n"
                    % session_ctx.get("last_question", ""))
        parts.append(head + "\n".join(lines))

    # ★ 跟进：主动问「上次让你做的，做了吗？」
    if followups:
        items = "\n".join(
            "· %s（%s 到期）" % (f.get("title", "")[:80], f.get("due_at", ""))
            for f in followups[:4])
        parts.append(
            "【★ 跟进 —— 上次给你的建议，现在要问一下进展】\n"
            + items + "\n"
            "**在回答末尾（或开头）主动问一句**："
            "「上次让你做的『%s』，做了吗？结果怎么样？」（不要生硬罗列）"
            "\n如果这次的问题正好和其中某条相关，"
            "**结合用户这次的反馈一起回答**，不要说「你上次没做」。"
            % (followups[0].get("title", "")[:40] if followups else ""))

    # ★ 主动提醒：到期/逾期的复查随访
    if reminder:
        parts.append(
            "【⏰ 到期提醒 —— 请在回答里主动提一句】\n"
            + reminder + "\n"
            "**在回答开头用一句话提一下**（如「对了，你上次的复查到期了 —— "
            "记得去查」），但**不要因此偏离用户问的那件事**，"
            "提完就回到正题。")

    # ★★★ 安全红线（2026-12-02 审计新增）
    #   知识库原文里写死了「深海鱼每周 2 次」「坚果 30 g」「豆制品」等具体食物，
    #   而档案里的过敏/忌口只是**数据**，模型不一定会主动避开。
    #   → 这里把约束升级成**硬指令**，并显式点名要排除的食物。
    con = LS.allergy_constraints(ctx or {})
    if con.get("active"):
        parts.append(
            "【🚫 过敏 / 忌口硬约束 —— 必须遵守，优先级高于上面的知识库原文】\n"
            "档案记录的过敏/忌口：" + con["raw"] + "\n"
            "以下食物**一律不得推荐、不得提及为可食用**："
            + "、".join(con["banned"]) + "\n"
            "· 知识库原文里若出现上述食物，请**替换成同等营养的替代品**"
            "（如深海鱼 → 鸡胸肉/瘦牛肉；坚果 → 无坚果的种子或鱼油补充剂；"
            "豆制品 → 低脂奶或鸡蛋白），并保留原有的量与频次。\n"
            "· 回答里必须写一句已按档案排除上述过敏原。")
    elif con.get("unknown"):
        parts.append(
            "【ℹ️ 过敏史未记录】档案里过敏史写着「未记录」——"
            "涉及饮食/用药时必须先提醒对方主动核实，"
            "不要假设「没有过敏」。")
    return "\n\n".join(parts)


def _rule_reply(role: dict[str, Any], skills: list[dict[str, Any]],
                red_flags: list[dict[str, Any]], ctx: dict[str, Any],
                question: str) -> str:
    """无 AI 时的兜底（也能给出有用的内容）。"""
    lines = []
    if red_flags:
        lines.append("🚨 命中红旗症状，建议立即就医。")
    # ★★ 安全红线（2026-12-02）：这是 **AI 不可用时的兜底路径**，
    #   恰恰是用户最需要「照着做就出事」风险的时候 —— 所以知识库原文
    #   里的具体食物必须先按档案过敏/忌口过滤，不能原样吐出来。
    con = LS.allergy_constraints(ctx or {})
    if skills:
        lines.append(f"根据你的问题，相关的知识条目：\n")
        for s in skills:
            lines.append(f"**{s['name']}**（{s.get('evidence_level','')}）")
            for c in s.get("content", [])[:3]:
                txt = str(c.get("text", ""))[:200]
                if con.get("active"):
                    txt = LS._filter_recommendation(txt, con)
                lines.append(f"- {c['title']}：{txt}")
            if s.get("warning"):
                lines.append(f"⚠️ {s['warning']}")
            lines.append("")
        if con.get("active"):
            lines.append("🚫 **已按档案过敏/忌口自动排除：" + "、".join(con["hits"])
                         + "** —— 上述条目里涉及这些成分的部分已替换为替代品。")
        elif con.get("unknown"):
            lines.append("ℹ️ 档案过敏史未记录 —— 涉及饮食/用药前请主动核实。")
    else:
        lines.append("这个问题我暂时没有匹配到知识库条目。\n"
                     "建议：① 描述具体症状和时间；② 或者做一次体检拿到指标后我再帮你解读。")
    lines.append("\n本建议不构成处方，须由门诊医生面诊后决定。")
    return "\n".join(lines)


def _needs_human(question: str, skills: list[dict[str, Any]]) -> bool:
    """是否建议面诊。"""
    q = question or ""
    if any(k in q for k in ("开药", "处方", "吃什么药", "能吃吗", "剂量",
                            "停药", "换药", "加药")):
        return True
    if any(k in q for k in ("诊断", "是不是", "什么病", "严重吗", "要紧吗")):
        return True
    if any(s.get("category") == "用药" for s in skills):
        return True
    return False


# ================================================================
# 4. 风险评估（基于指标）
# ================================================================
#: code → (显示名, 单位, 参考下限, 参考上限, 偏高flag, 偏低flag)
INDICATOR_SPECS: dict[str, tuple[str, str, float, float, str, str]] = {
    "bmi":        ("BMI", "", 18.5, 23.9, "high", ""),
    "weight":     ("体重", "kg", 0, 0, "", ""),
    "sbp":        ("收缩压", "mmHg", 90, 139, "high", "low"),
    "dbp":        ("舒张压", "mmHg", 60, 89, "high", "low"),
    "tc":         ("总胆固醇", "mmol/L", 0, 5.2, "high", ""),
    "tg":         ("甘油三酯", "mmol/L", 0, 1.7, "high", ""),
    "hdl":        ("高密度脂蛋白", "mmol/L", 1.04, 99, "", "low"),
    "ldl":        ("低密度脂蛋白", "mmol/L", 0, 3.37, "high", ""),
    "glu":        ("空腹血糖", "mmol/L", 3.9, 6.11, "high", "low"),
    "hba1c":      ("糖化血红蛋白", "%", 4.0, 6.0, "high", "low"),
    "ua":         ("尿酸", "μmol/L", 208, 428, "high", "low"),
    "alt":        ("谷丙转氨酶", "U/L", 0, 50, "high", ""),
    "ast":        ("谷草转氨酶", "U/L", 0, 40, "high", ""),
    "plt":        ("血小板", "×10⁹/L", 125, 350, "high", "low"),
    "hr":         ("心率", "次/分", 60, 100, "high", "low"),
    "hcy":        ("同型半胱氨酸", "μmol/L", 0, 15, "high", ""),
}

#: 连续 N 年超标 = 累积风险（不是单年异常）
STICKY_YEARS = 3


def assess(member_id: int) -> dict[str, Any]:
    """基于指标做风险评估 —— 找「持续异常」和「组合异常」。"""
    metrics = store.list_metrics(member_id)
    by_code: dict[str, list[dict[str, Any]]] = {}
    for m in metrics:
        by_code.setdefault(str(m["code"]), []).append(m)

    findings: list[dict[str, Any]] = []
    for code, rows in by_code.items():
        spec = INDICATOR_SPECS.get(code)
        vals = [r for r in rows if r.get("value")]
        if len(vals) < 2:
            continue
        # 按年份去重（同一年多条取最后一条）
        by_year: dict[str, dict[str, Any]] = {}
        for r in sorted(vals, key=lambda x: str(x["date"])):
            by_year[str(r["date"])[:4]] = r
        series = [by_year[y] for y in sorted(by_year)]
        years = len(series)
        abnormal_years = 0
        for r in series:
            v = float(r.get("value") or 0)
            lo, hi = float(r.get("ref_low") or 0), float(r.get("ref_high") or 0)
            if (hi and v > hi) or (lo and v < lo):
                abnormal_years += 1
        if not abnormal_years:
            continue
        last = series[-1]
        v = float(last.get("value") or 0)
        lo, hi = float(last.get("ref_low") or 0), float(last.get("ref_high") or 0)
        if hi and v > hi:
            direction = "偏高"
            pct = (v / hi - 1) * 100 if hi else 0
        elif lo and v < lo:
            direction = "偏低"
            pct = (lo - v) / lo * 100 if lo else 0
        else:
            continue
        sticky = abnormal_years >= STICKY_YEARS and years >= STICKY_YEARS
        findings.append({
            "code": code,
            "name": last.get("name"),
            "value": v,
            "unit": last.get("unit"),
            "ref": last.get("ref_text") or f"{lo}-{hi}",
            "direction": direction,
            "over_pct": round(pct, 1),
            "years": years,
            "abnormal_years": abnormal_years,
            "sticky": sticky,
            "series": [{"date": r.get("date"), "value": r.get("value"),
                        "flag": r.get("flag")} for r in series],
            "severity": ("high" if sticky or pct > 20 else
                         "mid" if pct > 5 else "low"),
        })

    findings.sort(key=lambda f: ({"high": 0, "mid": 1, "low": 2}[f["severity"]],
                                  -f["abnormal_years"]))

    # 组合识别：代谢综合征
    codes = {f["code"]: f for f in findings}
    ms_hits = []
    if "tg" in codes:
        ms_hits.append("TG 偏高")
    if "hdl" in codes:
        ms_hits.append("HDL 偏低")
    if "bmi" in codes:
        ms_hits.append("BMI 偏高（腹型肥胖）")
    if "ua" in codes:
        ms_hits.append("尿酸偏高")
    ms_established = len(ms_hits) >= 3

    high = [f for f in findings if f["severity"] == "high"]
    risk = "high" if (len(high) >= 3 or ms_established) else \
           "mid" if findings else "low"

    return {
        "member_id": member_id,
        "risk_level": risk,
        "risk_label": {"high": "🟠 中高风险", "mid": "🟡 中低风险",
                       "low": "🟢 低风险"}[risk],
        "findings": findings,
        "sticky_count": len([f for f in findings if f["sticky"]]),
        "metabolic_syndrome": {
            "established": ms_established,
            "hits": ms_hits,
            "note": "已满足代谢综合征诊断标准（3 项及以上）"
                    if ms_established else "未满足代谢综合征的 3 项门槛",
        },
        "summary": _assess_summary(findings, risk, ms_established),
    }


def _assess_summary(findings: list[dict[str, Any]], risk: str,
                    ms: bool) -> str:
    if not findings:
        return "没有发现异常指标。"
    sticky = [f for f in findings if f["sticky"]]
    parts = []
    if ms:
        parts.append("⚠️ 已满足代谢综合征诊断标准（3 项及以上），"
                     "这是当前最核心的问题。")
    if sticky:
        names = "、".join(f"{f['name']}" for f in sticky[:5])
        parts.append(f"📌 {len(sticky)} 项指标连续 3 年以上超标：{names}"
                     f" —— 累积效应在累积，不能再「观察」。")
    others = [f for f in findings if not f["sticky"]][:3]
    if others:
        names = "、".join(f"{f['name']}" for f in others)
        parts.append(f"其他异常：{names}。")
    return " ".join(parts)


# ================================================================
# 5. 诊断方案生成（分层）
# ================================================================
def generate_plan(member_id: int, tier: str = "") -> dict[str, Any]:
    """按指标 + skill 生成分层诊断方案。"""
    m = store.get_member(member_id)
    if not m:
        raise ValueError("找不到这个人")
    a = assess(member_id)
    ctx = member_context(member_id)

    # 现有方案（避免重复）
    existing = store.list_plans(member_id)

    actions: list[dict[str, Any]] = []

    def add(tier_: str, title: str, why: str, dept: str, check: str = "",
            skill: str = ""):
        actions.append({"tier": tier_, "title": title, "why": why,
                        "department": dept, "check": check, "skill": skill})

    # ---- P0 · 幽门螺杆菌（依据 skill + 档案）----
    hp_code = _latest_code(member_id, "hp_c13")
    if hp_code and str(hp_code.get("value")) not in ("", "0"):
        add("P0", "幽门螺杆菌根除治疗（14 天四联/双联方案）",
            "C13 呼气持续阳性，且 2025 年胃镜病理已确诊慢性萎缩性胃炎 —— "
            "Hp 是 WHO Ⅰ 类致癌物，处于胃癌前病变链的关键节点，越早越可逆。",
            "消化内科", "C13/C14 呼气试验（停 PPI ≥2 周、停抗生素/铋剂 ≥4 周）；"
                        "确认青霉素过敏史", "hp_eradication")
        add("P0", "配偶（及同住成年家人）同查 Hp，阳性者同治",
            "家庭成员共同治疗根除率显著更高、复发率更低；家中分餐用公筷公勺。",
            "消化内科", "呼气试验或粪便抗原", "hp_eradication")
        add("P0", "同步洗牙（龈上洁治）",
            "牙结石 + 牙龈炎是口腔 Hp 储库，不处理会显著增加根除后复发率。",
            "口腔科", "建议在 Hp 根除开始前后 1 个月内完成", "hp_eradication")

    # ---- P0/P1 · 血脂 + 代谢综合征 ----
    ldl = _latest_code(member_id, "ldl")
    if ldl and float(ldl.get("value") or 0) > 3.37:
        target = "<2.6 mmol/L（中危）；若合并风险增强因素按高危 <1.8"
        add("P0", "补齐从未测过的三项基线：ApoB、Lp(a)、OGTT+胰岛素释放",
            f"LDL-C {ldl.get('value')} 已连续多年高于参考上限 3.37。"
            f"Lp(a) 一生只需查一次；≥500 mg/L 直接进入风险增强因素，"
            f"决定按中危还是高危管理。空腹血糖正常但餐后可能异常，"
            f"OGTT 才能查出糖尿病前期并算 HOMA-IR。",
            "内分泌科", "ApoB、Lp(a) 血检；OGTT 口服葡萄糖耐量+胰岛素释放试验",
            "metabolic_syndrome")
        add("P1", "制定减重目标并执行",
            "减重是唯一能同时改善血脂、TG、HDL、尿酸、脂肪肝、血糖、血压、血小板的"
            "一项干预。6 个月减 5-7 kg，12 个月减 9-10 kg 至 BMI <28。"
            "速度控制在每月 0.5-1.5 kg —— 太快会诱发痛风发作和胆结石。",
            "内分泌科 / 营养科", "每次复诊测体重、腰围；目标腰围 <90 cm",
            "metabolic_syndrome")

    # ---- P1 · 高尿酸 ----
    ua = _latest_code(member_id, "ua")
    if ua and float(ua.get("value") or 0) > 428:
        v = float(ua["value"])
        need_drug = v >= 540 or (v >= 480 and _has_comorbidity(ctx))
        add("P1", "高尿酸血症：生活方式干预" +
            ("（已达用药指征，需评估药物）" if need_drug else "（现阶段未达用药阈值）"),
            f"尿酸 {v} μmol/L 多年超标。按 2019 中国指南："
            f"起始降尿酸药需 ≥540，或 ≥480 且合并肥胖/脂代谢异常/尿酸性肾石病等；"
            f"他目前未达阈值，先做生活方式干预，控制目标 <420（伴合并症力争 <360）。"
            f"有泌尿系结石史，建议查 24 小时尿尿酸 + 尿 pH 明确结石性质。",
            "风湿免疫科 / 内分泌科",
            "⚠️ 若要用药：汉族人群用别嘌醇前必须查 HLA-B*5801，或选非布司他；"
            "每年至少复查尿酸 2-3 次", "hyperuricemia")

    # ---- P1 · 脂肪肝 ----
    if _has_text_metric(member_id, "us_abdomen", "脂肪肝"):
        add("P1", "肝脏弹性成像 FibroScan（E 值 + CAP）",
            "脂肪肝已持续多年，但 ALT/AST 四年正常 —— 肝酶正常 ≠ 没有纤维化。"
            "必须靠肝弹性成像定性：单纯性 vs 脂肪性肝炎决定预后。",
            "消化内科", "FibroScan；每年复查肝脏超声 + 肝弹性 + 肝功能",
            "fatty_liver")

    # ---- P1 · 血小板 ----
    plt = _latest_code(member_id, "plt")
    if plt and float(plt.get("value") or 0) > 350:
        add("P1", "血小板增多病因筛查（先治 Hp + 减重，再查）",
            f"血小板 {plt.get('value')} ×10⁹/L 多年偏高但未达 450。"
            f"多为反应性（肥胖、慢性炎症、隐匿感染 —— 他的 Hp 感染就是合理解释之一）。"
            f"顺序不要跳：① 先根除 Hp + 开始减重 ② 查铁蛋白/铁代谢、CRP、血常规涂片 "
            f"③ 3 个月后复查血常规 ④ 若仍 >450 或持续上升 → 血液科加查 JAK2/CALR。",
            "血液科", "铁蛋白 + 铁代谢、CRP、血常规涂片；3 个月复查血常规",
            "metabolic_syndrome")

    # ---- P2 · 胆囊息肉 ----
    if _has_text_metric(member_id, "us_abdomen", "胆囊"):
        add("P2", "肝胆彩超（每半年一次）",
            "胆囊多发息肉样病变，最大 8 mm 且与去年同尺寸、未增大 —— "
            "按 2021 共识 6-9 mm 属每半年复查一档。目前无手术指征，"
            "不需要做增强 MRI 或提前切胆囊。",
            "肝胆外科 / 体检中心", "半年一次肝胆彩超；出现右上腹不适及时就诊",
            "gallbladder_polyp")

    # ---- P2 · 肺结节 ----
    if _has_text_metric(member_id, "ct_chest", "结节"):
        add("P2", "低剂量胸部 CT（明年一次）",
            "右肺上叶 2mm 实性结节，不吸烟、无肿瘤史、无家族史 → 极低危，"
            "低于几乎所有指南的常规随访门槛。建议明年体检时做一次用于对比，"
            "无变化则可延长至每 2 年一次。不需要 PET-CT、增强 CT 或活检。",
            "体检中心 / 呼吸科", "2027 年体检时做；保存好 2026 年 CT 胶片/DICOM 供对比",
            "lung_nodule")

    # ---- P2 · 颈椎 ----
    if _has_text_metric(member_id, "mri_cervical", "椎间盘") or \
            _has_text_metric(member_id, "mri_cervical", "颈椎"):
        add("P2", "颈椎姿势管理与日常训练",
            "颈 5/6 椎间盘轻度突出 + 生理曲度变直 + 轻度骨质增生，"
            "无椎管狭窄、无脊髓受压。与久坐低头直接相关。"
            "避免轴向负重与颈部后伸动作；每 30-45 分钟起身活动。",
            "骨科 / 康复科", "每日收下巴 + 颈深屈肌训练 5-10 分钟；"
                              "连续伏案不超过 45 分钟", "wellness_routine")

    # ---- P2 · 口腔 ----
    add("P2", "口腔科处理：洗牙 + 智齿评估",
        "牙结石 + 牙龈炎需清理（同时是口腔 Hp 储库）；"
        "智齿无功能，择期拔除，非紧急。",
        "口腔科", "与 Hp 根除同期做", "metabolic_syndrome")

    # ---- 长期 · 生活方式 ----
    add("LIFETIME", "戒酒 3 个月（第一优先）",
        "酒对脂肪肝、TG、尿酸、Hp 胃黏膜四项全部负向。"
        "戒酒 3 个月，之后每周 ≤2 次、每次 ≤1 个标准杯。"
        "应酬场景：优先清蒸白灼凉拌炖，避开红烧糖醋油炸；用白水或无糖苏打水代酒。",
        "—", "目标：3 个月零饮酒", "food_therapy")

    # ---- ★ 体重管理（用教练算出的真实数字，不写死）----
    try:
        wp = LS.weight_plan(member_id)
    except Exception:      # noqa: BLE001
        wp = {}
    if wp.get("ok"):
        lo, hi = wp["weekly_range_kg"]
        add("LIFETIME", f"减重目标：{wp['current_weight']} → {wp['target_weight']} kg"
                        f"（约 {wp['weeks_estimate'][0]}–{wp['weeks_estimate'][1]} 周）",
            f"当前 BMI {wp['bmi']}，目标 BMI {wp['target_bmi']}，需减 {wp['to_lose']} kg。"
            f"**安全速率是每周减当前体重的 0.5%-1%（即 {lo}–{hi} kg）** —— "
            f"更快会流失瘦体重，并可能诱发痛风与胆结石。"
            f"每日热量缺口 {wp['kcal_deficit']} kcal 对应约每周 0.5 kg，"
            f"不要用极端节食抢进度。{wp['rate_note']}",
            "营养科 / 运动医学", "每周固定晨起空腹称重 + 每 2 周测腰围；"
                                "看 4 周移动平均线的方向，不看单日数字",
            "weight_management")

    add("LIFETIME", "饮食结构处方",
        "1800-1900 kcal/日（按其基础代谢与活动量计算）；蛋白 90-112 g/日；"
        "膳食纤维 25-30 g/日，其中可溶性纤维 5-10 g/日；植物固醇 2 g/日；"
        "坚果 30 g/日（原味）；饱和脂肪 <7% 总能量；反式脂肪 0；"
        "深海鱼每周 2 次；零含糖饮料、零添加糖、零油炸；"
        "主食换全谷物杂豆；每餐先吃菜和蛋白、后吃主食。",
        "营养科", "每日记录热量与蛋白摄入", "food_therapy")
    add("LIFETIME", "限盐 <5 g/日（升血压 + 升尿酸 + 水钠潴留三合一）",
        "WHO 建议每日食盐 <5 g，当前人均约 9-10 g。限盐是**降低血压最有效的"
        "单一生活方式干预** —— 每减 1 g 钠/日，收缩压约降 1-2 mmHg。"
        "且高钠会减少尿酸排泄、造成水钠潴留让体重假性上升（也是平台期的常见原因）。"
        "隐形盐大户：酱油/蚝油、咸菜腊肉、方便面汤包、挂面、话梅。"
        "替代：柠檬、香醋、黑胡椒、葱姜蒜、咖喱。",
        "营养科", "用限盐勺（每日 5 g ≈ 一啤酒瓶盖）；外食涮烫后过温水、蘸料少放",
        "hydration_sodium")
    add("LIFETIME", "睡眠：7-8 小时 + 入睡时点波动 ≤30 分钟",
        "睡眠是代谢、血压、尿酸的**共同上游** —— 长期不足会独立造成"
        "胰岛素敏感性下降、交感张力升高、尿酸排泄减少（夜间尿酸浓缩是"
        "痛风急性发作最常见的诱因）。"
        "**规律性优先于时长**：固定起床时间倒推 8 小时入睡，"
        "起床后 30 分钟内接触自然光 10-15 分钟（重置生物钟最有效的单一动作）。"
        "睡前 90 分钟固定流程：T-90 结束屏幕、T-60 热水澡、T-30 调暗灯光并"
        "写 3 行清空、T-15 侧卧 20-22℃。"
        "打鼾 + 白天嗜睡 → 高度提示睡眠呼吸暂停，需做多导睡眠监测。",
        "—", "每天记录入睡时间 + 起床时间 + 主观精神状态 1-5 分，连记 14 天",
        "sleep_circadian")
    add("LIFETIME", "运动方案（避开他的禁忌）",
        "有氧每周 150-300 min（心率 116-140）；抗阻每周 2-3 次；"
        "颈部训练每日 5-10 min；每日步数 8000-10000；"
        "**每 30 分钟起身活动 1-3 分钟**（久坐的独立危害，"
        "连续静坐 >30 分钟即影响下肢血流与胰岛素敏感性）。"
        "❌ 避开：跑步/跳绳/跳跃（93 kg 对膝踝冲击大）、"
        "大重量憋气/杠铃颈后推举/倒立（颈 5/6 突出）、"
        "剧烈无氧力竭训练（尿酸高，可诱发痛风）。首选游泳、快走、椭圆机、八段锦。"
        "运动前后各补水 300-500 ml。",
        "运动医学 / 康复科", "运动前后各补水 300-500 ml；"
                            "高尿酸者运动后充分补水、避免剧烈无氧",
        "exercise_safety")
    add("LIFETIME", "睡眠与压力管理",
        "23:00 前入睡 7-8 小时，睡前 1 小时不看手机；"
        "每周 ≥1 次运动 + 1 次非工作社交。"
        "熬夜直接加重胰岛素抵抗和血脂异常，对高压节奏的管理岗尤其致命。"
        "高压力 + 睡眠差 = 血糖与血压双重恶化 —— "
        "这是代谢问题里最被低估的一环。",
        "—", "每日记录入睡时间；每周 ≥1 次非工作的社交", "wellness_routine")

    # 生成方案
    if not actions:
        return {"ok": False, "message": "没有可生成的方案 —— 档案里还没有指标数据"}

    tier_order = ["P0", "P1", "P2", "LIFETIME"]
    title_map = {"P0": "P0 · 立即行动（0-4 周）",
                 "P1": "P1 · 3 个月内",
                 "P2": "P2 · 6-12 个月",
                 "LIFETIME": "长期 · 生活方式处方"}
    grouped: list[dict[str, Any]] = []
    for t in tier_order:
        items = [a for a in actions if a["tier"] == t]
        if items:
            grouped.append({"tier": t, "title": title_map[t], "items": items})

    summary = (f"共 {len(actions)} 条动作，分为 "
               f"{'、'.join(g['title'] for g in grouped)}。"
               f"风险定级：{a['risk_label']}。")

    plan_id = store.upsert_plan(member_id, {
        "title": f"{m.get('name')} · 健康管理方案",
        "tier": "P0" if any(g["tier"] == "P0" for g in grouped) else "P1",
        "risk_level": a["risk_level"],
        "summary": summary,
        "actions": actions,
        "evidence": {"assessment": a["summary"],
                     "findings": a["findings"],
                     "metabolic_syndrome": a["metabolic_syndrome"]},
    })

    # 同步生成随访任务
    for act in actions:
        if act["tier"] in ("P0", "P1", "P2"):
            store.upsert_task(member_id, {
                "title": act["title"],
                "category": "检查" if act["check"] else "其他",
                "due_at": _due_for(act["tier"]),
                "tier": act["tier"],
                "department": act["department"],
                "why": act["why"],
                "status": "pending",
            })

    return {"ok": True, "plan_id": plan_id, "grouped": grouped,
            "assessment": a, "summary": summary, "actions": actions}


def _due_for(tier: str) -> str:
    d = date.today()
    if tier == "P0":
        return (d + timedelta(days=28)).isoformat()
    if tier == "P1":
        return (d + timedelta(days=90)).isoformat()
    return (d + timedelta(days=180)).isoformat()


def _latest_code(member_id: int, code: str) -> dict[str, Any] | None:
    rows = store.list_metrics(member_id, code)
    return rows[-1] if rows else None


def _has_comorbidity(ctx: dict[str, Any]) -> bool:
    """是否有代谢综合征的合并症（决定降尿酸药的指征）。"""
    blob = " ".join(str(ctx.get(k) or "") for k in
                    ("最近异常指标", "慢性病")).lower()
    return any(w in blob for w in ("bmi", "tg", "血糖", "血压", "肥胖",
                                   "脂肪肝", "结石"))


def _has_text_metric(member_id: int, code: str, keyword: str) -> bool:
    rows = store.list_metrics(member_id, code)
    for r in rows:
        if keyword in str(r.get("text_value") or "") or \
                keyword in str(r.get("note") or ""):
            return True
    return False


# ================================================================
# 6. 会诊摘要（多人一起看）
# ================================================================
def team_summary(member_id: int) -> dict[str, Any]:
    """把整个团队对某人的「会诊结论」汇总。"""
    m = store.get_member(member_id)
    if not m:
        return {}
    a = assess(member_id)
    roles = store.list_roles()
    tasks = store.list_tasks(member_id)
    meds = store.list_medications(member_id)
    plans = store.list_plans(member_id)

    # 各角色的一句话观点（规则版，不调 AI）
    views = []
    for r in roles:
        views.append({
            "role": r["name"], "emoji": r["emoji"], "title": r["title"],
            "duties": r["duties"],
            "view": _role_view(r["key"], a, ctx_ := member_context(member_id),
                                member_id=member_id),
        })
    return {
        "member": m,
        "assessment": a,
        "roles": views,
        "pending_tasks": [t for t in tasks if t.get("status") == "pending"],
        "medications": meds,
        "plans": plans,
    }


def _role_view(key: str, a: dict[str, Any], ctx: dict[str, Any],
               member_id: int = 0) -> str:
    codes = {f["code"]: f for f in a.get("findings", [])}
    if key == "advisor":
        if a["summary"]:
            return "档案梳理完毕。" + a["summary"]
        return "档案里还没有指标，先做一次体检。"
    if key == "physician":
        if a["metabolic_syndrome"]["established"]:
            hits = "、".join(a["metabolic_syndrome"]["hits"])
            return (f"已满足代谢综合征诊断标准（{hits}）。"
                    f"最核心的问题是胰岛素抵抗。"
                    f"优先处理幽门螺杆菌与血脂，这两条都可干预且越早越好。")
        if a["findings"]:
            return (f"共 {len(a['findings'])} 项指标异常，"
                    f"{a['sticky_count']} 项连续多年超标。建议按 P0/P1 分层处理。")
        return "目前没有明确异常。"
    if key == "pharmacist":
        bits = []
        if ctx.get("过敏史") and "未记录" in str(ctx.get("过敏史")):
            bits.append("⚠️ 过敏史未记录 —— 用药前必须主动核实")
        if "ldl" in codes:
            bits.append("启动他汀前必须查肝功能 + CK 基线")
        if "ua" in codes:
            bits.append("若要用降尿酸药：汉族人群用别嘌醇前必须查 HLA-B*5801，"
                        "或直接选非布司他")
        if "hp_c13" in codes or _has_text_metric_safe(ctx, "hp"):
            bits.append("四联期间绝对禁酒；停药满 4 周再查呼气试验，"
                        "复查前停 PPI ≥2 周")
        return "；".join(bits) if bits else "当前无需特殊用药关注。"
    if key == "nurse":
        return ("居家必做三项：① 晨起空腹测腰围（脐水平，自然呼气末）"
                "② 早晚各测一次血压，连续 7 天记录，排除隐匿性高血压 "
                "③ 每日体重。运动避开跑步跳跃与剧烈无氧（尿酸高会诱发痛风）。")
    if key == "nutritionist":
        bits = []
        if "bmi" in codes:
            w = float(codes["bmi"].get("value") or 0)
            bits.append(f"BMI {w}：目标 1800-1900 kcal/日，蛋白 90-112 g/日，"
                        f"纤维 25-30 g/日")
        if "ua" in codes:
            bits.append("降尿酸忌：动物内脏、浓肉汤/老火汤、贝壳海鲜、啤酒白酒、"
                        "含果糖饮料；每日饮水 2000-3000 ml；"
                        "不必限制蔬菜和豆制品（2019 指南）")
        if "tc" in codes or "ldl" in codes:
            bits.append("降 LDL：全谷物+杂豆、每天一份燕麦或豆类、"
                        "坚果 30 g 原味、深海鱼每周 2 次")
        # ★★ 安全红线（2026-12-02）：营养师给的「深海鱼/坚果/豆类」必须按
        #   档案的过敏/忌口过滤 —— 档案写「海鲜过敏」却建议吃深海鱼 = 安全事故。
        member = store.get_member(member_id) or {}
        con = LS.allergy_constraints(member)
        if con.get("active"):
            bits = [LS._filter_recommendation(b, con) for b in bits]
            bits.append("🚫 已按档案过敏/忌口自动排除："
                        + "、".join(con["hits"])
                        + "（档案过敏史若有更新，请同步「家庭成员」）")
        elif con.get("unknown"):
            bits.append("ℹ️ 档案过敏史未记录 —— 用药/饮食前请主动核实")
        return "；".join(bits) if bits else "当前无特殊饮食禁忌。"
    if key == "coach":
        # ★ 运动教练视角：体重管理 + 运动处方 + 生活方式
        bits = []
        try:
            wp = LS.weight_plan(member_id)
        except Exception:      # noqa: BLE001
            wp = {}
        if wp.get("ok"):
            rate = wp.get("current_weekly", 0)
            bits.append(f"体重 {wp['current_weight']} kg（BMI {wp['bmi']}）→ "
                        f"目标 {wp['target_weight']} kg，还差 {wp['to_lose']} kg；"
                        f"安全速率每周 {wp['weekly_range_kg'][0]}-"
                        f"{wp['weekly_range_kg'][1]} kg（体重的 0.5-1%）")
            if wp.get("rate_state") == "too_fast":
                bits.append("⚠️ 当前减重速度偏快，慢一点更安全")
            elif wp.get("rate_state") == "plateau":
                bits.append("当前处于平台期 —— 先查睡眠/水分/钠，不是代谢停摆")
        else:
            bits.append("还没有体重记录 —— 先每天记一次晨起体重，两周就能看出速率")
        bits.append("运动：每周 150 分钟中等强度有氧 + 2-3 次抗阻，"
                    "每日 8000-10000 步；尿酸高避开剧烈无氧，"
                    "颈椎问题避开大重量憋气与颈后推举")
        bits.append("生活方式：睡眠 7-8 小时且入睡时点波动 ≤30 分钟；"
                    "久坐每小时打断 1-3 分钟；限盐 <5 g/日")
        return "；".join(bits)
    return ""


def _has_text_metric_safe(ctx: dict[str, Any], kw: str) -> bool:
    blob = json.dumps(ctx, ensure_ascii=False).lower()
    return kw.lower() in blob
