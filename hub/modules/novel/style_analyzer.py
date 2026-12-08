"""小说书写台 · 风格分析（文风指纹 + 蒸馏）。

★ 设计目标（2026-12-04）：
  用户上传一本书（txt/epub）或给一个链接 → 读进来 → **蒸馏出可复用的文风**，
  再用这个风格写新内容。

★ 三层输出：
  1. **统计指纹 fingerprint** —— 客观可测的数值特征（句长分布、对话比、段落长度…）
     → 这些是**不会撒谎**的部分，可复现、可对比。
  2. **风格说明书 guidelines** —— 让 LLM 读样章后总结的「怎么写」的说明
     → 这部分靠 LLM，但**必须被统计指纹约束/校验**（见 verify_guidelines）。
  3. **防泄漏** —— 蒸馏只产出「怎么写」，**绝不产出「写了什么」**
     → 蒸馏结果里不能出现原文的句子、专有名词、情节。
     → 写作时也不把原文塞进上下文，只给风格说明书。
"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

# ── 客观统计特征 ─────────────────────────────────────────

#: AI 腔常见标记（分「强信号」和「弱信号」）
AI_MARKERS_STRONG = [
    "不禁让人", "不禁让人想起", "这一瞬间", "这一幕", "仿佛命运",
    "空气仿佛凝固", "莫名的", "说不出的", "深邃的眼神", "嘴角勾起",
    "一抹弧度", "瞳孔骤然收缩", "心脏漏跳", "空气都变得",
    "仿佛整个世界都", "命运的齿轮", "一切都是命中注定",
    "仿佛被什么东西", "难以言喻的", "无法言说的",
]

AI_MARKERS_WEAK = [
    "仿佛", "似乎", "宛如", "犹如", "缓缓地", "淡淡地说", "轻声说道",
    "沉默片刻", "嘴角微扬", "眼神深邃", "心中五味杂陈",
    "时间仿佛静止", "画面定格", "情绪翻涌",
]

#: 句号密度 —— AI 生成的文本容易「每句都完整」，逗号/分号少
#: 英文 AI 味常见：em-dash 多、句长方差大
AI_MARKERS_EN = [
    "delve", "tapestry", "testament to", "in the realm of",
    "it is important to note", "a symphony of", "navigating the",
    "underscores", "showcases", "leverage",
]


def _split_sentences(text: str) -> list[str]:
    """中英混排分句。"""
    parts = re.split(r"(?<=[。！？!?])|(?<=\.)\s+(?=[A-Z\"'])", text or "")
    return [p.strip() for p in parts if p and p.strip()]


def _split_paragraphs(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", text or "") if p.strip()]


def _stats(nums: list[int]) -> dict[str, float]:
    if not nums:
        return {"mean": 0.0, "median": 0.0, "std": 0.0,
                "p10": 0.0, "p90": 0.0, "min": 0.0, "max": 0.0}
    s = sorted(nums)
    n = len(s)
    mean = sum(s) / n
    var = sum((x - mean) ** 2 for x in s) / n
    med = s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2
    return {
        "mean": round(mean, 2),
        "median": round(float(med), 2),
        "std": round(math.sqrt(var), 2),
        "p10": round(float(s[int(n * 0.1)]), 2),
        "p90": round(float(s[int(n * 0.9)]), 2),
        "min": float(s[0]), "max": float(s[-1]),
    }


def analyze_text(text: str) -> dict[str, Any]:
    """算出一段文本的**客观文风指纹**（不依赖 LLM，可复现）。"""
    text = text or ""
    if not text.strip():
        return {}

    chars = len(text)
    cjk = sum(1 for ch in text if "一" <= ch <= "鿿")
    latin = len(re.findall(r"[A-Za-z]+", text))
    digits = sum(1 for ch in text if ch.isdigit())

    sents = _split_sentences(text)
    paras = _split_paragraphs(text)
    sent_lens = [len(s) for s in sents]
    para_lens = [len(p) for p in paras]

    # 对话：中文引号内的内容 / 英文引号
    dialogues = re.findall(r"[“\"]([^“”\"]{2,200})[”\"]", text)
    dialogue_chars = sum(len(d) for d in dialogues)

    # 段落以引号开头（对话段）的比例
    dlg_paras = sum(1 for p in paras if p.startswith(("“", '"', "「")))
    dlg_para_ratio = dlg_paras / len(paras) if paras else 0.0

    # 修辞密度：比喻/排比标记
    metaphor = len(re.findall(r"[，。；]?像[^，。！？]{1,12}[，。！？]?",
                               text))
    simile_marks = len(re.findall(r"仿佛|如同|好像|宛如|犹如|好似", text))

    # 标点分布
    punct = Counter(ch for ch in text if ch in "，。！？；：、…—,.!?;:")
    total_punct = sum(punct.values()) or 1

    # 常用虚词/连接词（叙述习惯）
    connectives = Counter()
    for w in ["但是", "然而", "于是", "因为", "所以", "只是", "却", "也",
              "才", "就", "又", "已经", "仍然", "仿佛", "似乎"]:
        connectives[w] = text.count(w)

    # 英文 AI 味词
    en_ai = sum(text.lower().count(m) for m in AI_MARKERS_EN)

    return {
        "chars": chars,
        "cjk_ratio": round(cjk / max(1, chars), 4),
        "latin_words": latin,
        "digit_ratio": round(digits / max(1, chars), 4),
        "sentence": _stats(sent_lens),
        "paragraph": _stats(para_lens),
        "sentence_count": len(sents),
        "paragraph_count": len(paras),
        "avg_sent_per_para": round(len(sents) / max(1, len(paras)), 2),
        "dialogue_ratio": round(dialogue_chars / max(1, chars), 4),
        "dialogue_para_ratio": round(dlg_para_ratio, 4),
        "simile_density": round(simile_marks / max(1, chars / 1000), 2),
        "punct_per_100": round(total_punct / max(1, chars / 100), 2),
        "punct_dist": {k: round(v / total_punct, 4)
                       for k, v in punct.most_common(8)},
        "connectives": {k: v for k, v in connectives.most_common(10)},
        "ai_marker_hits": {m: text.count(m)
                           for m in AI_MARKERS_STRONG if text.count(m)},
        "ai_marker_weak_hits": {m: text.count(m)
                                for m in AI_MARKERS_WEAK if text.count(m)},
        "en_ai_hits": en_ai,
    }


# ── AI 味评分 ───────────────────────────────────────────

def ai_score(text: str, fingerprint: dict[str, Any] | None = None) -> dict[str, Any]:
    """给一段文本打「AI 味」分数（0-100，越高越像 AI）。

    ★ 不用 LLM —— 纯统计，可复现、可解释。
    ★ 指标：
      1. AI 套话命中（强信号权重高）
      2. 弱信号密度
      3. 句长方差（AI 文本方差偏大 —— 「长短交替」的机械感）
      4. 段首句式重复度（AI 爱用同款开头）
      5. 逗号密度（AI 逗号少、句号多）
      6. 英文 AI 词
    """
    text = text or ""
    if not text.strip():
        return {"score": 0.0, "signals": [], "detail": {}}

    signals: list[dict[str, Any]] = []
    score = 0.0

    strong_hits = [(m, text.count(m)) for m in AI_MARKERS_STRONG
                   if text.count(m)]
    strong_total = sum(c for _, c in strong_hits)
    if strong_total:
        pts = min(34.0, strong_total * 7.0)
        score += pts
        signals.append({"kind": "cliche", "weight": round(pts, 1),
                        "hits": strong_hits,
                        "note": "命中 AI 套话模板"})

    weak_hits = [(m, text.count(m)) for m in AI_MARKERS_WEAK if text.count(m)]
    weak_total = sum(c for _, c in weak_hits)
    if weak_total:
        pts = min(20.0, weak_total * 1.6)
        score += pts
        signals.append({"kind": "hedge", "weight": round(pts, 1),
                        "hits": weak_hits[:8],
                        "note": "过多「仿佛/似乎/缓缓」这类模糊修饰"})

    # 句长方差（机械的长短交替）
    sents = _split_sentences(text)
    if len(sents) >= 8:
        lens = [len(s) for s in sents]
        mean = sum(lens) / len(lens)
        std = math.sqrt(sum((x - mean) ** 2 for x in lens) / len(lens))
        cv = std / max(1.0, mean)
        if cv > 0.72:
            pts = min(16.0, (cv - 0.72) * 22)
            score += pts
            signals.append({"kind": "variance", "weight": round(pts, 1),
                            "note": f"句长波动系数 {cv:.2f} 偏高（长短交替过于刻意）"})

    # 段首重复度
    paras = _split_paragraphs(text)
    if len(paras) >= 6:
        heads = Counter(p[:4] for p in paras)
        top, cnt = heads.most_common(1)[0]
        if cnt >= 4 and cnt / len(paras) > 0.2:
            pts = min(14.0, (cnt / len(paras)) * 40)
            score += pts
            signals.append({"kind": "parallel_open",
                            "weight": round(pts, 1),
                            "note": f"有 {cnt} 个段落以「{top}」开头（句式重复）"})

    # 逗号密度（AI 句号偏多、逗号偏少）
    if len(text) > 200:
        comma = text.count("，") + text.count(",")
        period = text.count("。") + text.count(".") + text.count("！") \
            + text.count("！") + text.count("?")
        ratio = comma / max(1, comma + period)
        if ratio < 0.42:
            pts = min(12.0, (0.42 - ratio) * 60)
            score += pts
            signals.append({"kind": "comma_low", "weight": round(pts, 1),
                            "note": f"逗号占比 {ratio:.2f} 偏低（句子过于完整独立）"})

    # 英文 AI 词
    low = text.lower()
    en_hits = [(m, low.count(m)) for m in AI_MARKERS_EN if low.count(m)]
    if en_hits:
        pts = min(12.0, sum(c for _, c in en_hits) * 4.0)
        score += pts
        signals.append({"kind": "en_ai", "weight": round(pts, 1),
                        "hits": en_hits, "note": "命中英文 AI 高频词"})

    return {
        "score": round(min(100.0, score), 1),
        "signals": signals,
        "detail": {"chars": len(text),
                   "sentences": len(sents), "paragraphs": len(paras)},
    }


# ── 蒸馏 ─────────────────────────────────────────────────

def pick_samples(text: str, max_chars: int = 12000) -> str:
    """从原文里挑**有代表性**的样章片段给 LLM 读。

    ★ 为什么要「挑」而不是截前 N 字：
      开头常有目录/版权/楔子，不像正文；中间更能代表真实文风。
    ★ 采样策略：均匀取若干段（跳过最短的段，多半是章节标题）。
    """
    paras = _split_paragraphs(text)
    if not paras:
        return text[:max_chars]
    body = [p for p in paras if len(p) >= 60]
    if not body:
        body = paras
    budget = max_chars
    picked: list[str] = []
    step = max(1, len(body) // 12)
    for i in range(0, len(body), step):
        chunk = body[i]
        if sum(len(x) for x in picked) + len(chunk) > budget:
            break
        picked.append(chunk)
    if not picked:
        picked = body[:2]
    return "\n\n".join(picked)[:max_chars]


def extract_content(text: str) -> str:
    """去掉明显的非正文（目录、版权、章节编号行），给统计用。"""
    lines = []
    for line in (text or "").splitlines():
        s = line.strip()
        if not s:
            continue
        # 纯章节号 / 目录行 / 页码
        if re.fullmatch(r"[第0-9一二三四五六七八九十百千]+[章节回卷篇].{0,30}", s):
            continue
        if re.fullmatch(r"(目录|序[章言]?|前言|后记|尾声|番外|作者的话|版权|"
                        r"©|本书由.{0,20}整理|扫码|关注.{0,10}公众号).{0,40}", s):
            continue
        if re.fullmatch(r"[-—–=·•\.\s]{3,}", s):
            continue
        if re.fullmatch(r"\d{1,4}", s):
            continue
        lines.append(line)
    return "\n".join(lines)


def verify_guidelines(guidelines: dict[str, Any],
                      fingerprint: dict[str, Any]) -> list[str]:
    """检查 LLM 给的风格说明书**是否和统计特征对得上**。

    ★ 为什么要这一步：
      LLM 读样章后可能写出「多用长句」这类和实际统计相反的话
      → 写作时会把风格带歪。
      → 所以拿客观数据去**校验**，对不上就标出来（让人知道哪条不可信）。
    """
    warns: list[str] = []
    if not fingerprint:
        return warns
    g = guidelines or {}
    sent_mean = (fingerprint.get("sentence") or {}).get("mean", 0)
    dlg = fingerprint.get("dialogue_ratio", 0)

    txt = " ".join(str(v) for v in g.values())
    if sent_mean:
        if sent_mean < 16 and re.search(r"长句|长复句|复合句", txt):
            warns.append(f"说明书说「长句为主」，但实际平均句长只有 {sent_mean} 字")
        if sent_mean > 24 and re.search(r"短句为主|极短句", txt):
            warns.append(f"说明书说「短句为主」，但实际平均句长有 {sent_mean} 字")
    if dlg < 0.08 and re.search(r"对话多|对话占比高|对白密集", txt):
        warns.append(f"说明书说「对话密集」，但实际对话只占 {dlg:.1%}")
    if dlg > 0.35 and re.search(r"对话少|少用对话|几乎不.*对话", txt):
        warns.append(f"说明书说「对话少」，但实际对话占 {dlg:.1%}")
    return warns


def build_fingerprint_prompt(sample: str, fingerprint: dict[str, Any]) -> str:
    """给 LLM 的蒸馏提示词（★ 强调只学「怎么写」，不学「写了什么」）。"""
    s = fingerprint.get("sentence") or {}
    p = fingerprint.get("paragraph") or {}
    return f"""下面是一本小说的**若干片段**，以及从全书统计出的客观特征。

请蒸馏出这本小说的**文风**（how it writes），**不要**总结它的**内容**（what it writes）。

★ 硬性要求：
1. **绝对不要**引用、改写、复述原文里的任何句子、专有名词、人物名、地名、情节。
2. 只描述**可复用的写作手法**：句式节奏、人称、视角距离、词汇层级、
   对话比例、段落长度、转折方式、细节密度、叙述温度、标点习惯。
3. 输出**能直接喂给写作模型**的操作性描述（写「多用短句，句长 12-18 字」，
   不要写「语言优美」这种没法执行的形容）。
4. 每条都尽量和下面的统计数字对得上；对不上就以统计为准。
5. 最后给一节「**要避开的写法**」—— 这本书刻意不用的技巧（AI 腔模板、
   华丽堆砌等）。

【统计特征】
- 平均句长 {s.get('mean')} 字（中位 {s.get('median')}，p10 {s.get('p10')}，p90 {s.get('p90')}）
- 句长标准差 {s.get('std')}
- 平均段长 {p.get('mean')} 字；平均每段 {fingerprint.get('avg_sent_per_para')} 句
- 对话占比 {fingerprint.get('dialogue_ratio'):.1%}；对话段占比 {fingerprint.get('dialogue_ratio',0) and fingerprint.get('dialogue_para_ratio',0):.1%}
- 比喻密度（每千字）{fingerprint.get('simile_density')}
- 标点密度（每百字）{fingerprint.get('punct_per_100')}
- 常用连接词 {fingerprint.get('connectives')}

【样章片段】
{sample[:8000]}

请按以下 JSON 输出（不要 markdown 代码块以外的解释）：
{{
  "narrative_voice": "人称 + 视角距离 + 叙述者是否全知",
  "sentence": "句式节奏与长度特征",
  "diction": "词汇层级与偏好",
  "rhythm": "段落与推进方式",
  "dialogue": "对话特点",
  "detail": "细节密度与取材偏好",
  "emotional": "情绪处理方式（直写还是靠细节）",
  "punctuation": "标点与停顿习惯",
  "forbidden": ["本书刻意不用的写法", "..."],
  "one_line": "一句话概括这个文风（给写作模型当总纲）"
}}"""
