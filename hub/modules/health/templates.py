"""健康医疗 · ★ 标准回复模板。

**用户诉求**
------------
    「需要提前设计几套标准回复模板，一定要精准，易读」

**为什么要模板**
--------------
医疗回答如果每次都让模型自由发挥，会有三个问题：

1. **结论位置不固定** —— 用户要翻到最后才看到答案
2. **信息密度不均** —— 有的回答 200 字有的 500 字，且都在堆同样的信息
3. **红旗不前置** —— 危险信息被埋在第 4 段

所以定死结构。**模板要写进 prompt**（不只是前端渲染），
让 AI 按这个结构产出 —— 前端只是把结构化结果渲染成卡片。

**五套模板**
------------
=== T1 · 问诊答复（默认）===
    1. 结论先行（一句话 + 严重度标签）
    2. 依据（数据 + 指南出处）
    3. 行动（今天做 / 这周做 / 长期做）
    4. 红旗提示（什么时候必须就医）
    5. 生活方式（睡眠/饮食/运动的具体做法）

=== T2 · 指标解读 ===
    1. 这项指标是什么
    2. 你的值 + 参考范围 + 异常程度
    3. 为什么偏高/偏低（结合档案）
    4. 需要做什么 / 什么时候复查
    5. 生活方式配合

=== T3 · 生活方式处方 ===
    1. 目标（可量化）
    2. 今天做（具体到时间点）
    3. 这周做（次数 + 时长）
    4. 长期（3 个月以上）
    5. 怎么量效果（怎么记录 + 看什么数）

=== T4 · 用药核对 ===
    1. 能不能吃（明确 yes/no）
    2. 依据（药理 + 指南 + 你的档案）
    3. 用药前必查项（安全门）
    4. 禁忌与相互作用
    5. 怎么吃（时间 + 漏服怎么办 + 疗程）

=== T5 · 红旗急救 ===
    1. 立即做什么（0-1 小时）
    2. 去哪（科室 + 带上什么）
    3. 什么情况叫救护车
    4. 为什么这样判断
    5. 等待期间不要做什么
"""
from __future__ import annotations

import json
import re
from typing import Any

# ================================================================
# 模板定义
# ================================================================
#: 每套模板：key → (名称, 适用场景, 系统提示词补充, 用户提示词结构)
TEMPLATES: dict[str, dict[str, Any]] = {
    "consult": {
        "name": "问诊答复",
        "scenario": "默认。用户描述症状、疑问或健康困惑时用这套。",
        "sections": ["结论", "依据", "行动", "红旗提示", "生活方式"],
        "system_extra": (
            "你必须**严格按下面 5 段结构**输出，每段用 `## ` 开头作为标题，"
            "顺序不得改变：\n"
            "## 结论 —— 一句话说清结论，句首带严重度标签"
            "（【正常】/【轻度异常】/【中度异常】/【需就医】/【紧急】）。"
            "不许铺垫、不许复述问题。\n"
            "## 依据 —— 列出你用到的具体数值和指南出处，"
            "每条一行，格式 `- 指标名 数值（单位）—— 参考范围 —— 来源`。\n"
            "## 行动 —— 分三小节：`### 今天`、`### 这周`、`### 长期`，"
            "每条都要可执行（带数字、频次或时段）。没有内容的小节写「无」。\n"
            "## 红旗提示 —— 列出这个情况下必须立刻就医的信号。"
            "确实没有就写「本次未触发红旗信号」，但**不要省略这一段**。\n"
            "## 生活方式 —— 睡眠/饮食/运动三条线各给一条具体做法"
            "（带数字）。没有数据支撑的部分要说明依据。\n"
            "末尾固定加一行：`> 本建议不构成处方，须由门诊医生面诊后决定。`"),
    },
    "metric": {
        "name": "指标解读",
        "scenario": "解读某个具体指标（体重、尿酸、血压…）时用这套。",
        "sections": ["这项指标是什么", "你的值", "为什么", "要做什么", "生活方式配合"],
        "system_extra": (
            "你必须**严格按下面 5 段结构**输出，每段用 `## ` 开头：\n"
            "## 这项指标是什么 —— 2-3 句，说清它反映什么生理状态、"
            "为什么要测它（带指南或教科书级出处）。\n"
            "## 你的值 —— 给出最新值、参考范围、超出幅度（百分比）、"
            "以及历年变化（列出每年数值）。\n"
            "## 为什么 —— 结合档案（年龄、性别、体重、慢病、用药、生活方式）"
            "解释可能原因，按可能性排序，每条给出「怎么验证」。\n"
            "## 要做什么 —— 分「要做的检查」和「要改的事」，"
            "每条带时间点与科室。\n"
            "## 生活方式配合 —— 睡眠/饮食/运动各一条具体做法。\n"
            "末尾固定加一行：`> 本建议不构成处方，须由门诊医生面诊后决定。`"),
    },
    "lifestyle": {
        "name": "生活方式处方",
        "scenario": "体重管理、减脂、运动、睡眠改善时用这套。",
        "sections": ["目标", "今天做", "这周做", "长期", "怎么量效果"],
        "system_extra": (
            "你必须**严格按下面 5 段结构**输出，每段用 `## ` 开头：\n"
            "## 目标 —— 给出 1-3 个**可量化**目标（体重 kg、腰围 cm、"
            "心率区间、步数、睡眠时长），写清目标值与截止时间。\n"
            "## 今天做 —— 具体到时间点的动作清单，每条写清「几点、做什么、多久」。\n"
            "## 这周做 —— 给出次数、时长、强度、注意事项，含**要避开的动作**。\n"
            "## 长期 —— 3 个月以上的结构（阶段划分 + 每阶段检查点）。\n"
            "## 怎么量效果 —— 记录什么（哪几个数字）、"
            "多久记一次、看什么趋势（周移动平均，不是单日）。\n"
            "**禁止**写「多运动、注意休息、均衡饮食、保持心情舒畅」"
            "这类没有数字的废话。\n"
            "末尾固定加一行：`> 本建议不构成处方，须由门诊医生面诊后决定。`"),
    },
    # ★ 2026-12-04 新增：健身教练专用模板 —— 训练计划必须有这 6 段
    "training": {
        "name": "训练计划",
        "scenario": "问「怎么练 XX」「训练计划」「增肌」「用多大量」时用这套。",
        "sections": ["目标", "频率", "强度", "动作", "进阶", "热身与整理", "记录与安全"],
        "system_extra": (
            "你必须**严格按下面 7 段结构**输出，每段用 `## ` 开头，"
            "顺序不得改变：\n"
            "## 目标 —— 1-3 个可量化目标（每周频次、单次时长、"
            "目标重量或次数、目标围度/体重），写清周期。\n"
            "## 频率 —— **每周练几次、哪几天、同一肌群间隔多久**。\n"
            "## 强度 —— 用 RPE（主观用力度 1-10）或 %1RM 说明，"
            "**明确写「每组留几次余力」**；给心率区间时写出公式。\n"
            "## 动作 —— 动作表：动作名 | 组数×次数 | 休息 | 要点。"
            "**必须含热身动作与要避开的动作**。\n"
            "## 进阶 —— **什么条件下加重量/加次数/升级动作**"
            "（给出可判定的条件，如「当前重量能标准完成 12 次」）。\n"
            "## 热身与整理 —— 热身几步、几分钟；整理几步、几分钟。\n"
            "## 记录与安全 —— 每次记什么；**列出必须立即停止训练就医的信号**；"
            "有档案禁忌（尿酸/血压/关节）时点明要避开什么。\n"
            "**禁止**写「多练、循序渐进、坚持就是胜利」这类没有数字的废话 —— "
            "每一项都要有次数、组数、重量、次数、时长或周次。\n"
            "末尾固定加一行：`> 本建议不构成处方，须由门诊医生面诊后决定。`"),
    },
    "medication": {
        "name": "用药核对",
        "scenario": "能不能吃这个药、剂量、相互作用、用药前要查什么时用这套。",
        "sections": ["能不能吃", "依据", "用药前必查", "禁忌与相互作用", "怎么吃"],
        "system_extra": (
            "你必须**严格按下面 5 段结构**输出，每段用 `## ` 开头：\n"
            "## 能不能吃 —— 明确回答「可以 / 不可以 / 需要医生确认」，"
            "一句话，不要模糊表述。\n"
            "## 依据 —— 药理机制 + 指南出处 + 用户的具体档案"
            "（过敏史、肝肾功能、同服药物）。\n"
            "## 用药前必查 —— 列出必须先做的检查项（如别嘌醇需 HLA-B*5801、"
            "他汀需肝功+CK）。**没有必查项就写「无」**，不要编。\n"
            "## 禁忌与相互作用 —— 列出禁用情况与常见相互作用"
            "（含酒精、食物、特定药物）。\n"
            "## 怎么吃 —— 时间、频次、饭前饭后、漏服怎么办、疗程、"
            "以及要盯的副作用。\n"
            "**剂量只能引用给定的 skill 原文，不得凭记忆给出具体剂量数字。**\n"
            "末尾固定加一行：`> 本建议不构成处方，须由门诊医生面诊后决定。`"),
    },
    "emergency": {
        "name": "红旗急救",
        "scenario": "命中红旗症状时用这套 —— 结论必须前置且极其简短。",
        "sections": ["立即做什么", "去哪", "叫救护车", "为什么", "等待期间不要做"],
        "system_extra": (
            "你必须**严格按下面 5 段结构**输出，每段用 `## ` 开头，"
            "**整体不超过 250 字** —— 急救场景下冗长就是伤害：\n"
            "## 立即做什么 —— 0-1 小时内的动作，每条一行。\n"
            "## 去哪 —— 科室名称 + 要带的东西（病历/正在吃的药/过敏信息）。\n"
            "## 叫救护车 —— 明确列出必须叫 120 的情形。\n"
            "## 为什么 —— 一到两句说明判断依据，不要展开。\n"
            "## 等待期间不要做 —— 明确列出禁忌动作。\n"
            "**不要**给任何自我用药建议。"),
    },
}

#: 默认模板
DEFAULT_TEMPLATE = "consult"

#: 关键词 → 模板（自动选择）
TEMPLATE_HINTS: list[tuple[str, list[str]]] = [
    ("emergency", ["胸痛", "胸闷", "气短", "呼吸困难", "晕厥", "黑便", "呕血",
                   "偏瘫", "言语不清", "大出血", "剧烈头痛", "意识不清"]),
    ("medication", ["能不能吃", "能吃吗", "副作用", "相互作用", "禁忌", "剂量",
                    "怎么吃", "开什么药", "处方", "漏服", "停药", "换药",
                    "抗生素", "他汀", "别嘌醇", "非布司他", "二甲双胍"]),
    # ★ 2026-12-04：训练类问题优先用「训练计划」模板
    ("training", ["怎么练", "练背", "练胸", "练腿", "练肩", "练手臂", "腹肌",
                  "核心", "增肌", "力量训练", "抗阻训练", "无氧", "深蹲",
                  "硬拉", "卧推", "引体", "俯卧撑", "训练计划", "训练量",
                  "组数", "进阶", "分化训练", "体态", "圆肩", "驼背",
                  "哑铃", "杠铃", "器械训练", "配速", "体能", "自测",
                  "运动量够", "有氧怎么做", "拉伸怎么做", "热身"]),
    ("lifestyle", ["减重", "减肥", "减脂", "运动处方", "跑步", "健身",
                   "体重管理", "BMI", "腰围", "睡眠", "作息", "熬夜",
                   "步数", "久坐", "拉伸"]),
    ("metric", ["指标", "偏高", "偏低", "多少", "怎么看", "解读", "数值",
                "参考范围", "正常吗", "要紧吗"]),
]


def pick_template(question: str, role_key: str = "") -> str:
    """按问题内容自动选模板。"""
    q = (question or "").lower()
    for key, words in TEMPLATE_HINTS:
        for w in words:
            if w.lower() in q:
                return key
    # 角色也影响选择
    if role_key == "pharmacist":
        return "medication"
    if role_key == "coach":
        return "lifestyle"
    return DEFAULT_TEMPLATE


def template_block(key: str = "") -> str:
    """给 prompt 用的模板指令块。"""
    key = key or DEFAULT_TEMPLATE
    tpl = TEMPLATES.get(key) or TEMPLATES[DEFAULT_TEMPLATE]
    parts = [
        "【★ 标准回复模板 · " + tpl["name"] + "】",
        "适用：" + tpl["scenario"],
        "必须输出的段落（顺序不可变）：" + " / ".join(tpl["sections"]),
        tpl["system_extra"],
    ]
    return "\n".join(parts)


def template_meta() -> list[dict[str, Any]]:
    """给前端展示的模板清单。"""
    return [{"key": k, "name": v["name"], "scenario": v["scenario"],
             "sections": v["sections"]} for k, v in TEMPLATES.items()]


# ================================================================
# 结构化输出（给前端渲染卡片）
# ================================================================
def parse_structured(text: str, template_key: str = "") -> dict[str, Any]:
    """把 AI 的 `## 标题` 结构化文本解析成 JSON（前端渲染卡片用）。

    同时**尝试抽取图表建议** —— 如果文中出现了「指标 + 数值 + 年份」
    的形式，或者出现了 ````json`` 代码块，就抽成图表配置。
    """
    sections: list[dict[str, str]] = []
    charts: list[dict[str, Any]] = []
    if not text:
        return {"sections": sections, "charts": charts, "raw": ""}

    # ---- 抽取 JSON 代码块里的图表 ----
    charts = _extract_charts(text)

    # ---- 切 `## ` 段 ----
    lines = text.split("\n")
    cur_title = ""
    cur_lines: list[str] = []
    for ln in lines:
        s = ln.strip()
        if s.startswith("## ") or s.startswith("### "):
            if cur_title or cur_lines:
                sections.append({"title": cur_title or "正文",
                                 "body": "\n".join(cur_lines).strip()})
            cur_title = s.lstrip("#").strip()
            cur_lines = []
        else:
            cur_lines.append(ln)
    if cur_title or cur_lines:
        sections.append({"title": cur_title or "正文",
                         "body": "\n".join(cur_lines).strip()})

    # 去掉空的
    sections = [s for s in sections if s["title"] and s["body"]]

    # ---- 结论先行：把第一段的结论提出来单独给 ----
    conclusion = ""
    severity = ""
    for s in sections:
        if s["title"] in ("结论", "能不能吃", "立即做什么"):
            conclusion = _first_sentence(s["body"])
            break
    # ★ 兜底：AI 常把结论写成「## 正文」前的导语，或直接以结论句开篇
    if not conclusion:
        head = next((s for s in sections
                     if s["title"] in ("正文", "概述", "回答")), None)
        if head:
            body = re.sub(r"^\s*(先说结论|结论|总结)[：:。]\s*", "", head["body"])
            para = body.split("\n\n")[0].strip()
            if para and len(para) < 400:
                conclusion = para.split("\n")[0].strip()
    if not conclusion and sections:
        para = sections[0]["body"].split("\n\n")[0].strip()
        if para and len(para) < 400:
            conclusion = para.split("\n")[0].strip()

    severity = _severity_of(conclusion) or _severity_of(text)

    return {
        "sections": sections,
        "charts": charts,
        "conclusion": conclusion,
        "severity": severity,
        "raw": text,
    }


def _first_sentence(body: str) -> str:
    for ln in body.split("\n"):
        ln = ln.strip()
        if not ln:
            continue
        ln = re_sub_bold(ln)
        # 去掉列表符号
        ln = ln.lstrip("-*· ").strip()
        return ln
    return ""


def re_sub_bold(s: str) -> str:
    return s.replace("**", "").replace("`", "")


def _severity_of(text: str) -> str:
    """从文字里认严重度。

    ★ 不只认「【中度异常】」这种括号标签 —— 真实回答里更常见的是
    「属于需要尽快干预的中高风险人群」「建议尽快就医」这类自然语言。
    """
    t = text or ""
    # ① 显式标签（优先级最高）
    for label, key in (("紧急", "emergency"), ("需就医", "see_doctor"),
                       ("中度异常", "moderate"), ("轻度异常", "mild"),
                       ("正常", "normal")):
        if label in t:
            return key
    # ② 自然语言线索
    if any(w in t for w in ("立即就医", "急诊", "尽快就医", "立刻就医",
                            "高风险", "紧急")):
        return "emergency" if any(w in t for w in ("急诊", "立即就医", "立刻就医")) \
            else "see_doctor"
    if any(w in t for w in ("需要干预", "尽快干预", "中高风险", "中度异常",
                            "建议面诊", "需门诊", "建议就诊")):
        return "moderate"
    if any(w in t for w in ("轻度异常", "轻度偏高", "略微", "关注", "尚可")):
        return "mild"
    if any(w in t for w in ("正常范围", "未见异常", "完全正常", "都在正常")):
        return "normal"
    return ""


def _extract_charts(text: str) -> list[dict[str, Any]]:
    """从文本里抽图表配置。

    支持两种形式：
    1. ```json {...}``` 代码块（AI 明确给的图表）
    2. 「尿酸 440 μmol/L（参考 208-428）2023-06-01」这种紧凑表格行
    """
    charts: list[dict[str, Any]] = []

    # ---- 形式 1：JSON 代码块 ----
    import re
    for m in re.finditer(r"```json\s*(\{[\s\S]*?\})\s*```", text or ""):
        try:
            obj = json.loads(m.group(1))
        except (ValueError, TypeError):
            continue
        if isinstance(obj, dict) and obj.get("type") == "chart":
            charts.append(obj)
        elif isinstance(obj, dict) and obj.get("series"):
            charts.append(obj)

    # ---- 形式 2：紧凑行「名称 数值 单位（参考 ...） 日期」----
    for ln in (text or "").split("\n"):
        s = ln.strip()
        if not s or s.startswith("#"):
            continue
        m = re.match(
            r"^[-*·]?\s*([一-龥A-Za-z][一-龥A-Za-z0-9（）()·]{1,14})\s+"
            r"(-?\d+(?:\.\d+)?)\s*([a-zA-Zμ%/³²·]*)\s*"
            r"[（(]?参考\s*([\d.\-~]+)[）)]?\s*(.*)$", s)
        if not m:
            continue
        name, val, unit, ref, rest = m.groups()
        if not name or not val:
            continue
        dt = ""
        dm = re.search(r"(20\d{2}[-/]\d{1,2}[-/]\d{1,2})", rest)
        if dm:
            dt = dm.group(1).replace("/", "-")
            if len(dt) == 8:
                dt = f"{dt[:4]}-{dt[5:7]}-{dt[8:10]}"
        lo = hi = 0.0
        if "-" in ref:
            try:
                a, b = ref.split("-")[:2]
                lo, hi = float(a), float(b)
            except ValueError:
                pass
        charts.append({
            "type": "chart",
            "title": f"{name}走势",
            "x": [dt] if dt else [],
            "series": [{"name": name, "data": [float(val)]}],
            "unit": unit or "",
            "ref_low": lo,
            "ref_high": hi,
        })
    return charts
