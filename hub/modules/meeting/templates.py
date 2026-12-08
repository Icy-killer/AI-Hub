#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""会议类型模板：不同会议类型出不同的纪要结构与侧重点。

四种模板
--------
decision 决策会 —— 重点在"拍板了什么、谁拍的、什么条件"
review   评审会 —— 重点在"方案比对了什么、结论、改进项"
weekly   周会   —— 重点在"进展、卡点、下周计划"
retro    复盘会 —— 重点在"目标 vs 结果、原因、教训、改进"

每个模板控制四件事：
1. LLM 提示词的侧重说明（让摘要按该类型的重点组织）
2. 渲染时显示哪些区块（重点信息/模块/结论/待办/风险的取舍）
3. 区块标题措辞（"拍板结论" vs "评审结论" vs "本周进展"…）
4. 图表类型偏好（决策会偏对比，评审会偏雷达/双轴，周会偏进度，复盘偏趋势）
"""

TEMPLATES = {
    "decision": {
        "label": "决策会",
        "emoji": "⚖️",
        "desc": "拍板了什么 · 谁拍的 · 什么条件",
        "focus": (
            "这是一次**决策会议**。请重点提炼：\n"
            "1. 最终拍板了哪些结论（每条要明确、可执行）\n"
            "2. 每条结论的责任人与执行条件\n"
            "3. 尚未拍板、需要下次定的问题\n"
            "4. 关键数字与底线（如目标值、预算、时间节点）"
        ),
        "sections": ["metrics", "key_points", "decisions", "todos", "risks"],
        "labels": {
            "key_points": "决策要点",
            "decisions": "拍板结论",
            "todos": "执行清单",
            "risks": "前置条件与风险",
            "modules": "议题拆解",
        },
        "charts": ["compare", "stats", "gauge", "column", "logic"],
        "order": ["metrics", "key_points", "decisions", "todos", "risks", "modules", "charts"],
    },
    "review": {
        "label": "评审会",
        "emoji": "🔍",
        "desc": "方案比对了什么 · 结论 · 改进项",
        "focus": (
            "这是一次**评审会议**。请重点提炼：\n"
            "1. 评审了哪些方案/版本，对比维度是什么\n"
            "2. 评审结论与评分/评级\n"
            "3. 各方案的优势与问题（要具体，不要泛泛）\n"
            "4. 需要修改的改进项与责任分工\n"
            "5. 各维度打分（如有）"
        ),
        "sections": ["metrics", "key_points", "compare", "modules", "todos", "risks"],
        "labels": {
            "key_points": "评审要点",
            "decisions": "评审结论",
            "todos": "改进项",
            "risks": "遗留问题",
            "modules": "评审维度",
        },
        "charts": ["compare", "radar", "dual", "stats", "matrix"],
        "order": ["metrics", "key_points", "compare", "modules", "todos", "risks", "charts"],
    },
    "weekly": {
        "label": "周会",
        "emoji": "📅",
        "desc": "进展 · 卡点 · 下周计划",
        "focus": (
            "这是一次**周会/例会**。请重点提炼：\n"
            "1. 上周/本期各板块进展到哪（用数字说话）\n"
            "2. 出现的卡点与阻碍（要具体到人和事）\n"
            "3. 下周计划与时间节点\n"
            "4. 需要跨部门协同的事项\n"
            "5. 各项完成率/达成度"
        ),
        "sections": ["metrics", "key_points", "modules", "todos", "decisions", "risks"],
        "labels": {
            "key_points": "进展要点",
            "decisions": "本期结论",
            "todos": "下周计划",
            "risks": "卡点与阻碍",
            "modules": "板块进展",
        },
        "charts": ["timeline", "gauge", "column", "bar", "flow", "stats"],
        "order": ["metrics", "key_points", "modules", "todos", "decisions", "risks", "charts"],
    },
    "retro": {
        "label": "复盘会",
        "emoji": "🔄",
        "desc": "目标 vs 结果 · 原因 · 教训 · 改进",
        "focus": (
            "这是一次**复盘会议**。请重点提炼：\n"
            "1. 原定目标与实际结果的对比（差距要有数字）\n"
            "2. 差距产生的根本原因（分主观/客观）\n"
            "3. 做得好的地方，经验是什么\n"
            "4. 踩的坑，教训是什么\n"
            "5. 下一步改进动作与验证方式"
        ),
        "sections": ["metrics", "key_points", "compare", "modules", "todos", "risks"],
        "labels": {
            "key_points": "复盘要点",
            "decisions": "经验总结",
            "todos": "改进动作",
            "risks": "根本原因",
            "modules": "目标 vs 结果",
        },
        "charts": ["dual", "line", "radar", "compare", "stats", "column"],
        "order": ["metrics", "key_points", "compare", "modules", "todos", "risks", "charts"],
    },
    "project": {
        "label": "立项会",
        "emoji": "🚀",
        "desc": "为什么做 · 值不值得做 · 怎么立项",
        "focus": (
            "这是一次**立项会议**。请重点提炼：\n"
            "1. 立项背景与要解决的问题（不做什么会怎样）\n"
            "2. 目标与范围（做什么、不做什么、成功标准是什么）\n"
            "3. 投入与产出（费用、资源、人力、预计收益与回收周期）\n"
            "4. 与现有产品/项目的关系（替代、并存、冲突）\n"
            "5. 需要的支持与前置条件\n"
            "6. 是否通过、什么条件下通过、谁负责推进"
        ),
        "sections": ["metrics", "key_points", "compare", "modules", "todos", "risks"],
        "labels": {
            "key_points": "立项要点",
            "decisions": "立项结论",
            "todos": "推进动作",
            "risks": "前置条件与风险",
            "modules": "范围与目标",
        },
        "charts": ["compare", "radar", "dual", "stats", "gantt", "flow"],
        "order": ["metrics", "key_points", "compare", "modules", "decisions", "todos",
                  "risks", "charts"],
    },
    "visit": {
        "label": "客户拜访",
        "emoji": "🤝",
        "desc": "客户是谁 · 需求什么 · 顾虑与机会",
        "focus": (
            "这是一次**客户拜访**（经销商/大客户/零售客户）的沟通复盘。请重点提炼：\n"
            "1. 客户背景：是谁、规模、渠道层级、合作历史\n"
            "2. 客户明确提出的需求与关注点（原话优先）\n"
            "3. 客户的顾虑、异议与购买障碍（他担心什么）\n"
            "4. 竞品在他的地盘上的表现与客户评价\n"
            "5. 我方给出的承诺、报价、政策与后续动作\n"
            "6. 机会点判断：能推进什么、大概能做什么量\n"
            "7. 风险：客户流失预警、价格倒挂、竞品挖角等"
        ),
        "sections": ["metrics", "key_points", "qa", "quotes", "modules", "todos", "risks"],
        "labels": {
            "key_points": "拜访要点",
            "decisions": "当场敲定",
            "todos": "跟进动作",
            "risks": "客户顾虑与风险",
            "modules": "客户画像与需求",
        },
        "charts": ["column", "stats", "compare", "gauge", "radar"],
        "order": ["metrics", "key_points", "qa", "quotes", "modules", "decisions",
                  "todos", "risks", "charts"],
    },
    "channel": {
        "label": "渠道会议",
        "emoji": "🏪",
        "desc": "渠道政策 · 价盘 · 门店动销",
        "focus": (
            "这是一次**渠道会议**（经销商/代理商/渠道商大会）。请重点提炼：\n"
            "1. 渠道政策与资源分配（返利、点位、费用包怎么给）\n"
            "2. 价盘与控价要求（最低价、串货、跨区怎么管）\n"
            "3. 渠道的诉求与反馈（要什么资源、有什么抱怨）\n"
            "4. 门店/终端动销情况（铺货、动销、单店产出、库存）\n"
            "5. 达成情况与差距（目标 vs 实际）\n"
            "6. 后续政策调整方向与时间点"
        ),
        "sections": ["metrics", "key_points", "compare", "modules", "todos", "risks"],
        "labels": {
            "key_points": "渠道要点",
            "decisions": "政策结论",
            "todos": "政策落地动作",
            "risks": "渠道风险",
            "modules": "渠道问题诊断",
        },
        "charts": ["column", "line", "donut", "stats", "gauge", "compare"],
        "order": ["metrics", "key_points", "compare", "modules", "decisions", "todos",
                  "risks", "charts"],
    },
}

ORDER = ["decision", "review", "weekly", "retro", "project", "visit", "channel"]

# 自动识别（关键词 → 模板）
AUTO_HINTS = [
    ("decision", ["拍板", "决策", "定了", "拍定", "决议", "批准", "确定方案",
                  "最终方案", "签批"]),
    ("review", ["评审", "评估", "打分", "评分", "对比方案", "选型", "对比一下",
                "哪个更好", "论证", "答辩"]),
    ("weekly", ["周会", "例会", "本周", "上周", "这周", "下周", "进度同步",
                "例行", "站会", "周报"]),
    ("retro", ["复盘", "回顾", "总结一下", "问题出在哪", "经验教训", "改进", "反思",
               "下次怎么避免"]),
    ("project", ["立项", "立项会", "为什么要做", "值不值得做", "商业计划", "可行性",
                 "项目启动", "立项评审", "投入产出", "ROI测算", "要不要做这个"]),
    ("visit", ["客户拜访", "拜访客户", "客户反馈", "经销商来访", "客户需求",
               "客户顾虑", "走访终端", "拜访经销商", "客户投诉", "客户关系",
               "客户", "经销商", "走访", "大客户", "客户现场"]),
    ("channel", ["渠道会议", "经销商大会", "渠道政策", "价盘", "控价", "渠道商",
                 "代理商会议", "渠道沟通", "返利政策", "门店动销", "分销政策",
                 "经销商", "代理商", "渠道", "分销", "网点", "终端动销"]),
]


def get(t):
    """取模板；未知类型回落到 decision。"""
    return TEMPLATES.get(t) or TEMPLATES["decision"]


def detect(text, meeting_type=""):
    """从会议类型字段或关键词自动判断模板。"""
    mt = (meeting_type or "").strip()
    for k in TEMPLATES:
        if mt == k or TEMPLATES[k]["label"] in mt:
            return k
    # meeting_type 是自由文本时按关键词匹配
    for k, words in AUTO_HINTS:
        if any(w in mt for w in words):
            return k
    t = text or ""
    best, score = "decision", 0
    for k, words in AUTO_HINTS:
        s = sum(1 for w in words if w in t)
        if s > score:
            best, score = k, s
    return best


def llm_section(t, text=""):
    """给 LLM 的模板说明。"""
    tpl = get(t)
    out = ["【会议类型：%s】%s" % (tpl["label"], tpl["focus"])]
    out.append("【本次侧重】" + "；".join(
        "%s=%s" % (k, v) for k, v in tpl["labels"].items()))
    return "\n".join(out)


def render_labels(t):
    """渲染时用的区块标题。"""
    return get(t)["labels"]
