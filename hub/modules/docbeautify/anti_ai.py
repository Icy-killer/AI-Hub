"""文档美化 · 反 AI 痕迹 skill。

★ 不只是「标出来」，要**真的改写**。两条腿走路：
  1. **规则清洗**（本文件，纯本地、确定性）—— 禁词替换、套话句式拆解、
     空洞形容词清理、排比打散、段落长度切分。
  2. **AI 改写**（``ai_helper.py``）—— 让模型按对象/风格重写，
     再用本文件的规则做**二次清洗**，保证 AI 不会又写出新套话。

**打分**：0-100，越高越像人写的。起始 100，每命中一条扣分。

**黑名单**
----------
第一类：企业黑话（"赋能""抓手""闭环"…）
第二类：空洞形容词（"显著提升""全面优化"…）
第三类：AI 味句式（"首先/其次/最后"三段式、"不仅…而且…"、"通过…从而…"…）
"""
from __future__ import annotations

import re
from typing import Any

# ================================================================
# 一、禁词黑名单
# ================================================================
# 企业黑话 —— 直接换成人话
JARGON_BLACKLIST: dict[str, str] = {
    "赋能": "提供支持",
    "抓手": "具体做法",
    "闭环": "完整流程",
    "颗粒度": "细致程度",
    "打法": "做法",
    "组合拳": "几项措施一起上",
    "全方位": "各个方向",
    "多维度": "多个角度",
    "深耕": "长期做",
    "聚焦发力": "集中力量做",
    "跑通": "走通",
    "拉通": "打通",
    "沉淀": "积累",
    "心智": "印象",
    "势能": "势头",
    "抓手点": "具体做法",
    "底层逻辑": "根本原因",
    "顶层设计": "整体规划",
    "方法论沉淀": "经验总结",
    "价值链": "上下游",
    "护城河": "长期优势",
    "生态": "合作体系",
    "协同效应": "互相配合的效果",
    "一体化": "合并做",
    "全链路": "从头到尾",
    "数字化转型": "把业务搬到系统里",
    
    "靶向": "针对",
    "精准施策": "按具体办法做",
    "提质增效": "提高效率",
    "降本增效": "降低成本提高效率",
    "双效": "效率和效果",
    
    "落地": "做起来",
    
    "复盘": "回顾总结",
    "势": "趋势",
    "打造": "建立",
    "聚焦": "集中精力做",
    "助力": "帮助",
    "驱动": "推动",
    "引领": "带动",
    "彰显": "显示",
    "致力于": "想做",
    "匠心": "用心",
    "新篇章": "新阶段",
    "重要抓手": "关键做法",
    "一体化推进": "一起推进",
    "双轮驱动": "两手一起做",
    "优化提升": "改进",
    "全面提升": "改进",
    "显著提升": "有明显提升",
    "有效提升": "有提升",
    "强力推进": "大力推进",
    "扎实推进": "稳步推进",
    "持续深化": "继续深入",
    "系统性推进": "整体推进",
    "闭环管理": "全过程管理",
    "矩阵式": "多方面的",
    "生态圈": "合作网络",
}

# 空洞形容词 —— 直接删
EMPTY_ADJ: list[str] = [
    "显著", "全面", "深刻", "极大", "充分", "大力", "积极", "广泛", "全面性",
    "系统性", "整体性", "战略性", "前瞻性", "引领性", "示范性", "创新性",
    "卓有成效", "成效显著", "效果明显", "提升明显", "明显改善", "持续向好",
    "再上新台阶", "质的飞跃", "迈上新台阶",
]

# ================================================================
# 二、句式去模板化
# ================================================================
# 三段式连接词：删掉或换成自然停顿
TRIAD_CONNECTORS = ["首先", "其次", "再次", "最后", "然后", "接着", "其次是"]

# 模板句式（正则 → 替换）。命中的整句重写。
TEMPLATE_PATTERNS: list[tuple[str, str]] = [
    # 不仅…而且…
    (r"不仅([^，。；]{1,40})[，,]?\s*而且([^，。；]{1,40})", r"\1，\2"),
    (r"不但([^，。；]{1,40})[，,]?\s*还([^，。；]{1,40})", r"\1，\2"),
    # 通过…从而…
    (r"通过([^，。；]{1,40})[，,]?\s*从而([^，。；]{1,40})", r"\1，\2"),
    # 「……的实现」→ 「……」
    (r"(的?实现)(?=[，。；])", ""),
    # 「在……的过程中」→ 「做……时」
    (r"在([^，。；]{1,30})的过程中", r"做\1时"),
    # 「对……进行……」→「改/做……」
    (r"对([^，。；]{1,30})进行了?([一-龥]{2,8})", r"\2\1"),
    # 「具有……性」形容词尾巴
    (r"具有([^，。；]{1,20})性(?=[，。；])", r"有\1"),
    # 「进一步」软化词
    (r"进一步(提升|加强|优化|完善|推进|落实)", r"\1"),
    # 「有效」「切实」「扎实」副词
    (r"(?:有效|切实|扎实|持续|大力|积极)地", ""),
    # 「值得注意的(是|的是)」→「注意」
    (r"值得注意(?:的)?(?:是|的是)", "注意"),
    # 「我们」自指 → 空
    (r"(?:我们|我方|本公司)(?=将|要|会|应该|需要)", "团队"),
]

# AI 味排比：连续三个结构相似的短句
PARALLEL_MARKERS = ["一是", "二是", "三是", "四是", "其一", "其二", "其三"]

# ================================================================
# 三、正文规则
# ================================================================
MAX_SENTENCE_CHARS = 62      # 单句超过就断
MAX_PARA_CHARS = 180         # 单段超过就拆
MIN_PARA_CHARS = 4           # 太短的段直接并到下一段

# ================================================================
# 四、规则清洗（主函数）
# ================================================================
def clean_text(text: str) -> tuple[str, list[str]]:
    """规则清洗一段文字。

    返回 ``(清洗后文本, 命中记录)``。命中记录每条是
    ``{"type": "...", "find": "...", "repl": "...", "before": "...", "after": "..."}``。
    """
    if not text:
        return "", []
    hits: list[dict[str, Any]] = []
    out = text

    # ---- 1. 禁词替换 ----
    for bad, good in JARGON_BLACKLIST.items():
        if bad in out:
            n = out.count(bad)
            out = out.replace(bad, good)
            hits.append({"type": "jargon", "find": bad, "repl": good, "count": n})

    # ---- 2. 空洞形容词删除 ----
    for adj in EMPTY_ADJ:
        if adj in out:
            n = out.count(adj)
            out = out.replace(adj, "")
            hits.append({"type": "empty_adj", "find": adj, "repl": "", "count": n})

    # ---- 3. 模板句式 ----
    for pat, rep in TEMPLATE_PATTERNS:
        new = re.sub(pat, rep, out)
        if new != out:
            hits.append({"type": "pattern", "find": pat, "repl": rep,
                         "before": out[:80], "after": new[:80]})
            out = new

    # ---- 4. 三段式连接词打散 ----
    for i, conn in enumerate(TRIAD_CONNECTORS):
        # 「首先，」「首先。」开头 → 直接删
        out = re.sub(rf"^{conn}[，,、]?\s*", "", out)
        out = re.sub(rf"{conn}[，,]\s*", "", out)
    if re.search(r"^(首先|其次|最后)", out):
        hits.append({"type": "triad", "find": "首先/其次/最后", "repl": "直接陈述",
                     "before": out[:60], "after": out[:60]})

    # ---- 5. AI 味排比打散（「一是…二是…三是…」→ 换连接词）----
    m_par = re.search(r"一是.{1,80}?二是.{1,80}?三是.{1,80}", out, re.S)
    if m_par:
        body = m_par.group(0)
        body = body.replace("二是", "其次").replace("三是", "另外")
        out = out[:m_par.start()] + body + out[m_par.end():]
        hits.append({"type": "parallel", "find": "一是/二是/三是", "repl": "分散连接词",
                     "before": m_par.group(0)[:80], "after": body[:80]})

    # ---- 6. 空洞形容词堆砌：「……的……的……」----
    out = re.sub(r"(?:的[^，。；\s]{2,8}){3,}", "", out)

    # ---- 7. 句子过长 → 断句 ----
    out = _split_long_sentences(out, hits)

    # ---- 8. 多余标点 / 全角空格 ----
    out = re.sub(r"[，,]{2,}", "，", out)
    out = re.sub(r"。。+", "。", out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    out = re.sub(r"^[\s、，,]+", "", out)

    return out.strip(), hits


def _split_long_sentences(text: str, hits: list[dict[str, Any]]) -> str:
    """把超长的句子在合理位置断开（逗号 → 句号）。"""
    parts = re.split(r"(?<=[。！？!?])", text)
    out: list[str] = []
    changed = False
    for p in parts:
        if len(p) <= MAX_SENTENCE_CHARS:
            out.append(p)
            continue
        # 在中段逗号处切
        body = p.rstrip("。！？!?")
        tail = p[len(body):]
        mid = len(body) // 2
        best = -1
        for i, ch in enumerate(body):
            if ch in "，,、；;" and i > mid * 0.4:
                best = i
                break
        if best < 0:
            best = mid
        a = body[:best].rstrip("，,、；; ")
        b = body[best:].lstrip("，,、；; ")
        if a and b:
            out.append(f"{a}。{b}{tail}")
            changed = True
        else:
            out.append(p)
    if changed:
        hits.append({"type": "long_sentence", "find": f"> {MAX_SENTENCE_CHARS} 字",
                     "repl": "断句", "before": text[:80],
                     "after": "".join(out)[:80]})
    return "".join(out)


def clean_paragraphs(paras: list[str]) -> tuple[list[str], list[dict[str, Any]]]:
    """对一串段落做规则清洗，并处理段落长度。"""
    all_hits: list[dict[str, Any]] = []
    out: list[str] = []
    for p in paras:
        c, hits = clean_text(p)
        for h in hits:
            h = dict(h)
            h["before"] = p[:120]
            h["after"] = c[:120]
            all_hits.append(h)
        c = c.strip()
        if not c:
            continue
        # 过长段落拆成两段
        if len(c) > MAX_PARA_CHARS:
            mid = c.rfind("。", 0, MAX_PARA_CHARS)
            if mid > 40:
                out.append(c[:mid + 1].strip())
                out.append(c[mid + 1:].strip())
                continue
        # 太短段落并入下一段
        if out and len(out[-1]) < MIN_PARA_CHARS:
            out[-1] = (out[-1] + c).strip()
            continue
        out.append(c)
    return out, all_hits


# ================================================================
# 五、AI 味打分
# ================================================================
def score_text(text: str) -> tuple[int, list[dict[str, Any]]]:
    """AI 味检测打分（0-100，越高越像人写的）。

    返回 ``(分数, 命中列表)``。
    """
    if not text or not text.strip():
        return 100, []
    t = text
    hits: list[dict[str, Any]] = []
    score = 100.0

    # 禁词
    for bad in JARGON_BLACKLIST:
        n = t.count(bad)
        if n:
            score -= min(12, 3 * n)
            hits.append({"type": "jargon", "word": bad, "count": n,
                         "advice": _advice_for(bad)})
    # 空洞形容词
    for adj in EMPTY_ADJ:
        n = t.count(adj)
        if n:
            score -= min(8, 2 * n)
            hits.append({"type": "empty_adj", "word": adj, "count": n,
                         "advice": "换成具体数字或删掉"})
    # 三段式
    for conn in TRIAD_CONNECTORS:
        if re.search(rf"(?:^|[。；\n]){conn}", t):
            score -= 4
            hits.append({"type": "triad", "word": conn, "count": 1,
                         "advice": "去掉顺序词，直接说事"})
    # 模板句式
    for pat, _rep in TEMPLATE_PATTERNS:
        m = re.search(pat, t)
        if m:
            score -= 3
            hits.append({"type": "pattern", "word": m.group(0)[:24], "count": 1,
                         "advice": "拆成两个短句"})
    # 排比
    if sum(1 for mk in PARALLEL_MARKERS if mk in t) >= 3:
        score -= 5
        hits.append({"type": "parallel", "word": "一是/二是/三是", "count": 3,
                     "advice": "换成不同结构的句子"})
    # 空洞：有形容词但没数字
    has_adj = any(a in t for a in EMPTY_ADJ)
    has_num = bool(re.search(r"\d", t))
    if has_adj and not has_num:
        score -= 6
        hits.append({"type": "vague", "word": "形容词无数字支撑", "count": 1,
                     "advice": "补具体数字：「提升明显」→「提升 12.3%」"})
    # 段落过长
    long_paras = [p for p in t.split("\n") if len(p) > MAX_PARA_CHARS]
    if long_paras:
        score -= min(8, 2 * len(long_paras))
        hits.append({"type": "long_para", "word": f"{len(long_paras)} 段超 {MAX_PARA_CHARS} 字",
                     "count": len(long_paras), "advice": "拆成 2-3 段"})
    # 句子过长
    sents = [s for s in re.split(r"[。！？!?]", t) if len(s) > MAX_SENTENCE_CHARS]
    if sents:
        score -= min(8, 2 * len(sents))
        hits.append({"type": "long_sentence", "word": f"{len(sents)} 句超 {MAX_SENTENCE_CHARS} 字",
                     "count": len(sents), "advice": "断成短句"})

    score = max(0.0, min(100.0, score))
    return int(round(score)), hits


def _advice_for(bad: str) -> str:
    good = JARGON_BLACKLIST.get(bad, "")
    if good:
        return f"「{bad}」→「{good}」"
    return "换成具体说法"


def build_report(score: int, hits: list[dict[str, Any]]) -> str:
    """生成人类可读的检测报告。"""
    if score >= 85:
        grade = "很干净"
    elif score >= 70:
        grade = "基本干净"
    elif score >= 50:
        grade = "还有 AI 味"
    else:
        grade = "AI 味重"

    lines = [f"AI 味评分：{score} / 100（{grade}）", ""]
    if not hits:
        lines.append("没有命中黑名单词和模板句式。")
        return "\n".join(lines)
    lines.append(f"命中 {len(hits)} 类问题：")
    seen: set[tuple[str, str]] = set()
    for h in hits:
        key = (h.get("type", ""), h.get("word", ""))
        if key in seen:
            continue
        seen.add(key)
        lines.append(f"  · [{h.get('type')}] 「{h.get('word')}」×{h.get('count', 1)}"
                     f" —— {h.get('advice', '')}")
    return "\n".join(lines)


# ================================================================
# 六、提示词（给 AI 改写用）
# ================================================================
ANTI_AI_SYSTEM = """你是一个中文写作编辑，专门把「AI 味」的公文/汇报稿改成像人写的。

硬规则（必须全部遵守）：
1. 禁用这些词，一个都不能出现：赋能、抓手、闭环、颗粒度、打法、组合拳、全方位、
   多维度、深耕、聚焦发力、跑通、拉通、沉淀、心智、势能、底层逻辑、顶层设计、
   护城河、生态、协同效应、一体化、全链路、数字化转型、靶向、精准施策、提质增效、
   降本增效、落地、复盘、打造、聚焦、助力、驱动、引领、彰显、致力于、匠心、新篇章。
2. 不要用「首先/其次/最后」三段式，不要用「不仅…而且…」「通过…从而…」，
   不要「一是/二是/三是」排比。
3. 不要空洞形容词（显著、全面、深刻、极大、充分、大力、深刻…）。要数字就写具体数字。
4. 单句不超过 40 字，单段不超过 120 字。多用短句，句子之间直接断开。
5. 不许用 emoji，不许用「总而言之」「综上所述」「值得注意的是」这类收尾套话。
6. 不许编造原文里没有的事实、数字、人名。只能重组和改写，不能新增信息。
7. 保留原文里出现的具体数字、单位、人名、日期，一个都不能改错。

输出要求：直接给改写后的正文，不要解释，不要标题，不要 markdown 标记。"""


def anti_ai_prompt(text: str, audience: str, style_name: str) -> str:
    """给 AI 的改写指令。"""
    from .knowledge import AUDIENCE_SUMMARIES
    aud = AUDIENCE_SUMMARIES.get(audience, "")
    return (
        f"【读者】{aud}\n"
        f"【风格】{style_name}\n"
        f"\n【原文】\n{text}\n\n"
        f"请按上面的硬规则改写这段文字。保持信息量不变，语言改成人写的。"
    )
