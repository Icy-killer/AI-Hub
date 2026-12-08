"""小说书写台 · AI 能力层。

全部走工作台统一层 ``hub.ai_service``（本模块不持密钥）。

★ 三条铁律：
  1. **AI 只写「怎么写」，不写「写什么」** —— 蒸馏风格时禁止引用原文。
  2. **人物设定是唯一真源** —— 每次写作都带上完整人物卡，不靠模型记忆。
  3. **校验要有据** —— 角色 AI 校验必须给出**具体位置 + 具体问题 + 具体改法**，
     不能只说「建议加强一致性」。
"""
from __future__ import annotations

import json
import re
from typing import Any

from hub import ai_service

from . import craft
from . import leak_guard as LG
from . import style_analyzer as SA


async def _chat(system: str, user: str, *, temperature: float = 0.7,
                max_tokens: int = 4000) -> str:
    """调工作台 AI，返回纯文本。失败抛异常。"""
    r = await ai_service.chat(
        [{"role": "system", "content": system},
         {"role": "user", "content": user}],
        temperature=temperature, max_tokens=max_tokens)
    text = (r.get("text") or "").strip()
    if not text:
        err = r.get("error") or "模型没有返回内容"
        raise RuntimeError(f"AI 调用失败：{err}")
    return text


def _json_from(text: str) -> Any:
    """从模型输出里抠 JSON（模型常带 markdown 围栏或前后废话）。"""
    t = (text or "").strip()
    if t.startswith("```"):
        t = re.sub(r"^```[a-zA-Z]*\n?", "", t)
        t = re.sub(r"\n?```$", "", t).strip()
    # 直接试
    try:
        return json.loads(t)
    except (TypeError, ValueError):
        pass
    # 找第一个 { 或 [ 到最后一个配对
    for op, cl in (("{", "}"), ("[", "]")):
        i = t.find(op)
        j = t.rfind(cl)
        if i >= 0 and j > i:
            try:
                return json.loads(t[i:j + 1])
            except (TypeError, ValueError):
                continue
    raise ValueError(f"模型输出不是合法 JSON：{t[:200]}")


#: 人物卡 JSON 结构（★ 放普通字符串里，不进 f-string —— 否则 { } 全要转义）
_PROTAGONIST_SCHEMA = """{
  "name": "人物名",
  "role": "主角/配角/对手",
  "pov": true,
  "age": 0,
  "identity": "身份",
  "appearance": ["外形特征1", "特征2", "..."],
  "speech": "说话方式",
  "habits": ["日常习惯"],
  "flaw": "身体或性格小毛病",
  "secret": "不肯说的秘密",
  "carries": "随身物品",
  "wants": "他想要什么",
  "fears": "他害怕什么",
  "contradiction": "内在矛盾",
  "why_involved": "与主线的关系",
  "arc": "从开始到结束的转变",
  "relations": [{"name": "名字", "relation": "关系", "note": "备注"}]
}"""

# ────────────────────────────────────────────── 1. 人物补全

PROTAGONIST_SYSTEM = """你是资深小说作者兼人物设计师，擅长把粗略的人物设定扩写成可信、具体、有血肉的人物卡。

你的输出会被**后续所有写作步骤当作唯一真源**，所以必须：
- 具体到可写（外貌有可描写的细节、性格有可观察的行为、动机有内在逻辑）
- 内部自洽（背景、动机、能力、软肋互不矛盾）
- 不要空泛形容词堆砌（「坚强」「勇敢」要落到具体行为上）"""


async def enrich_protagonist(book: dict[str, Any]) -> dict[str, Any]:
    """把用户给的粗略人物设定补全成完整人物卡。"""
    raw = str(book.get("protagonist") or "").strip()
    if not raw:
        raise ValueError("还没填主人公设定")

    prompt = f"""书名：{book.get('title') or '（未定）'}
类型：{book.get('genre') or '（未定）'}
主题：{book.get('theme') or '（未定）'}
梗概：{book.get('logline') or '（未定）'}
剧情：{book.get('plot') or '（未定）'}
转折点：{json.dumps(book.get('turning_points') or [], ensure_ascii=False)}
伏笔：{json.dumps(book.get('foreshadows') or [], ensure_ascii=False)}

用户给的**粗略人物设定**：
{raw}

请把它补全成一份可直接用于写作的人物卡。

★ 硬性要求：
1. **不要推翻用户已经写明的设定**（名字、身份、核心动机必须保留）。
2. 补全的是**能让读者相信的细节**：外形（挑 3-5 个可反复描写的特征）、
   说话方式（口癖、句长、习惯）、一个日常习惯、一个身体小毛病、
   一个不肯说的秘密、一件随身物品。
3. 补全**内在矛盾**（想要什么 vs 害怕什么）——这是人物有张力的关键。
4. 补全**与主线的关系**（他为什么卷进这件事）。
5. 如果用户给的是多人，分别建卡，并标注谁是视角人物。

输出 JSON：
%SCHEMA%"""

    prompt = prompt.replace("%SCHEMA%", _PROTAGONIST_SCHEMA)
    text = await _chat(PROTAGONIST_SYSTEM, prompt, temperature=0.75,
                       max_tokens=4000)
    data = _json_from(text)
    if isinstance(data, dict):
        chars = data.get("characters")
        if isinstance(chars, list) and chars:
            return {"characters": chars, "raw": data}
        return {"characters": [data], "raw": {}}
    if isinstance(data, list):
        return {"characters": data, "raw": {}}
    raise ValueError("人物补全结果无法解析")


# ────────────────────────────────────────────── 2. 风格蒸馏

DISTILL_SYSTEM = """你是文风分析专家。你要把一本小说的**写法**提炼成可复用的风格说明书。

★ 铁律：**只提炼「怎么写」，绝不提炼「写了什么」**。
- 禁止引用、改写、复述原文的任何句子
- 禁止出现原文的人物名、地名、专有名词、情节
- 你的输出会被当作**写作指令**注入另一个模型，所以必须可执行"""


async def distill_style(sample: str, fingerprint: dict[str, Any]) -> dict[str, Any]:
    """把样章 + 统计指纹蒸馏成风格说明书。"""
    prompt = SA.build_fingerprint_prompt(sample, fingerprint)
    text = await _chat(DISTILL_SYSTEM, prompt, temperature=0.4, max_tokens=3000)
    data = _json_from(text)
    if not isinstance(data, dict):
        raise ValueError("蒸馏结果不是对象")
    warns = SA.verify_guidelines(data, fingerprint)
    if warns:
        data["_verify_warnings"] = warns
    return data


# ────────────────────────────────────────────── 3. 写作

WRITE_SYSTEM = f"""你是一位小说作者。你按给定的**风格说明书**和**人物卡**写正文。

★ 硬性要求：
1. **严格遵守风格说明书**（句长、节奏、视角、对话比例、标点习惯）。
2. **人物必须与人物卡一致** —— 姓名、外形、口癖、动机都不能变。
3. **不要写任何解释性、总结性、说明性的句子**（不要"这一段想表达的是…"）。
4. **不要出现 AI 腔**：不用"不禁让人""仿佛命运""这一幕""空气仿佛凝固"这类套话。
5. **正文里不要出现**章节编号、"第X章"以外的元信息、作者旁白。
6. 只输出正文，不要任何前后说明。

【写作技法库（照着做）】
{craft.build_style_kit()}"""


def _style_block(style: dict[str, Any] | None) -> str:
    if not style:
        return "（未指定风格，用平实克制的现代中文）"
    g = style.get("guidelines") or {}
    if isinstance(g, str):
        try:
            g = json.loads(g)
        except (TypeError, ValueError):
            g = {"风格": g}
    lines = []
    labels = {
        "narrative_voice": "叙述视角与人称",
        "sentence": "句式与节奏",
        "diction": "用词",
        "rhythm": "段落与推进",
        "dialogue": "对话",
        "detail": "细节",
        "emotional": "情绪处理",
        "punctuation": "标点停顿",
        "one_line": "总纲",
    }
    for k, label in labels.items():
        if g.get(k):
            lines.append(f"- {label}：{g[k]}")
    forb = g.get("forbidden")
    if isinstance(forb, list) and forb:
        lines.append("- **要避开的写法**："
                     + "；".join(str(x) for x in forb))
    return "\n".join(lines) or "（未指定风格）"


def _chars_block(book: dict[str, Any]) -> str:
    cai = book.get("protagonist_ai") or {}
    chars = cai.get("characters") if isinstance(cai, dict) else cai
    if not chars:
        return f"（用户原始设定）{book.get('protagonist') or ''}"
    out = []
    for c in chars:
        if not isinstance(c, dict):
            continue
        lines = [f"【{c.get('name', '?')}】"
                 + (f"（{c.get('role', '')}）" if c.get("role") else "")]
        for k, label in (("identity", "身份"), ("age", "年龄"),
                         ("appearance", "外形"), ("speech", "说话方式"),
                         ("habits", "习惯"), ("flaw", "小毛病"),
                         ("secret", "秘密"), ("carries", "随身物"),
                         ("wants", "想要"), ("fears", "害怕"),
                         ("contradiction", "内在矛盾"),
                         ("why_involved", "与主线关系"), ("arc", "人物弧光")):
            v = c.get(k)
            if not v:
                continue
            if isinstance(v, list):
                v = "；".join(str(x) for x in v)
            lines.append(f"  - {label}：{v}")
        rel = c.get("relations")
        if isinstance(rel, list) and rel:
            lines.append("  - 关系："
                         + "；".join(f"{r.get('name')}({r.get('relation')})"
                                     for r in rel if isinstance(r, dict)))
        out.append("\n".join(lines))
    return "\n\n".join(out) or "（无）"


def _continuity_block(book: dict[str, Any], chapters: list[dict[str, Any]],
                      upto: int) -> str:
    """前文摘要（供衔接用）——★ 只给**摘要**，不给全文（防上下文爆掉 + 防抄袭）。"""
    prev = [c for c in chapters if int(c.get("chapter_index") or 0) < upto]
    if not prev:
        return "（这是第一章，没有前文）"
    out = []
    for c in prev[-6:]:
        cont = c.get("continuity") or {}
        summ = c.get("summary") or ""
        out.append(f"第{c.get('chapter_index')}章 {c.get('title') or ''}"
                   f"：{summ}")
        if isinstance(cont, dict):
            if cont.get("events"):
                out.append(f"  发生：{cont['events']}")
            if cont.get("state"):
                out.append(f"  收尾状态：{cont['state']}")
            if cont.get("open_threads"):
                out.append(f"  未收的线：{cont['open_threads']}")
    return "\n".join(out)


async def write_chapter(book: dict[str, Any], chapters: list[dict[str, Any]],
                         idx: int, *, words: int = 2000,
                         style: dict[str, Any] | None = None,
                         outline: str = "") -> dict[str, Any]:
    """写一章。返回 {content, summary, continuity}。

    ★ ``outline`` 是这一章的写作大纲（可选，用户/大纲阶段定）。
    """
    tp = book.get("turning_points") or []
    fs = book.get("foreshadows") or []
    rs = book.get("resolutions") or []

    prompt = f"""【这一章要做什么】
{outline or "（未指定，请根据下面的整体设定自然推进）"}

【全书设定】
书名：{book.get('title')}
类型：{book.get('genre')}
主题：{book.get('theme')}
梗概：{book.get('logline')}
主线剧情：{book.get('plot')}
转折点：{json.dumps(tp, ensure_ascii=False)}
伏笔：{json.dumps(fs, ensure_ascii=False)}
解伏笔：{json.dumps(rs, ensure_ascii=False)}

【人物卡（唯一真源，不能改）】
{_chars_block(book)}

【前文衔接】
{_continuity_block(book, chapters, idx)}

【风格说明书（严格遵守）】
{_style_block(style)}

【本章要求】
- 这是第 {idx} 章
- 目标篇幅约 **{words} 字**（±15%，不要刻意凑字数）
- 开头不要「上回说到」式的承接套话，直接进入场景
- 结尾留一点余味或推进，不要写「未完待续」

只输出本章正文。"""

    content = await _chat(WRITE_SYSTEM, prompt, temperature=0.85,
                           max_tokens=min(8000, max(1200, words * 3)))
    content = _clean_prose(content)

    # ★★ 防泄漏自检：用的是**蒸馏来源的那本书**（蒸馏风格时记了 sample_path）。
    #   如果新章和那本书有长串重合 → 说明模型抄了原文，要提示重写。
    leak = None
    src_path = (style or {}).get("sample_path") or ""
    if src_path:
        try:
            from hub.modules.novel import reader as RD
            src_text = RD.read_any(src_path, max_chars=200_000)
            leak = LG.check_chapter(content, src_text)
        except Exception:  # noqa: BLE001
            leak = None

    summary, continuity = await summarize_chapter(book, content, idx)
    # ★ 标题**不带**"第N章"前缀 —— 章节标题在界面里会统一加前缀，
    #   这里再带一次会变成「第1章 第1章」（角色 AI 校验会指出来）。
    return {"content": content, "summary": summary, "continuity": continuity,
            "title": "", "leak_check": leak}


def _clean_prose(text: str) -> str:
    """去掉模型爱加的元信息（章节标题、说明、markdown 围栏）。"""
    t = (text or "").strip()
    t = re.sub(r"^```[a-zA-Z]*\n?", "", t)
    t = re.sub(r"\n?```$", "", t).strip()
    lines = [ln for ln in t.splitlines()]
    # 去掉开头的「第X章 标题」「标题：xxx」这类独立行
    while lines and (not lines[0].strip()
                     or re.match(r"^\s*(第[0-9一二三四五六七八九十百千]+[章节回卷篇]"
                                 r"[\s：:、·—-]*.{0,40})\s*$", lines[0])
                     or re.match(r"^\s*(楔子|序章|尾声|番外)\s*$", lines[0])):
        lines.pop(0)
    return "\n".join(lines).strip()


SUMMARY_SYSTEM = """你是小说编辑。读完一章正文，输出 JSON：
{{
  "summary": "本章梗概（3-5 句，讲清楚发生了什么）",
  "events": ["本章发生的关键事件"],
  "state": "本章结束时的状态（人物在哪、知道什么、情绪如何）",
  "open_threads": ["本章埋下但还没收的线"],
  "new_threads": ["本章新埋的伏笔"]
}}"""


async def summarize_chapter(book: dict[str, Any], content: str,
                             idx: int) -> tuple[str, dict[str, Any]]:
    """读完一章，产出摘要 + 衔接状态（供下一章用）。"""
    if not content.strip():
        return "", {}
    prompt = f"""第 {idx} 章正文：

{content[:12000]}

请输出 JSON（只要 JSON）。"""
    try:
        text = await _chat(SUMMARY_SYSTEM, prompt, temperature=0.3, max_tokens=1200)
        data = _json_from(text)
    except Exception:
        return content[:150], {}
    if not isinstance(data, dict):
        return content[:150], {}
    cont = {k: data.get(k) for k in ("events", "state", "open_threads",
                                    "new_threads") if data.get(k)}
    return str(data.get("summary") or ""), cont


# ────────────────────────────────────────────── 4. 角色 AI 校验

REVIEW_SYSTEM = f"""你是**角色审校员**，专门检查小说的一致性问题。你像一个严格的责编一样看稿。

★ 你只报告**具体、可定位、可修改**的问题。
  ✗ 反例：「人物性格前后不一致」「建议加强细节描写」
  ✓ 正例：「第 2 章开头写『他左手拿伞』，但第 5 章写『他右手把伞递给小陈』，
           同一时间伞在左手，此处应为右手」

★ 严重度分三档：
  - error   —— 事实矛盾（人物特征/时间线/道具/称谓前后冲突）
  - warning —— 可疑但可能是有意为之（节奏突变、伏笔无交代）
  - tip     —— 风格建议（AI 腔、节奏、描写）

★ 每条必须给出：
  - where：问题在第几章哪一段（引用不超过 20 字）
  - what：问题是什么
  - fix：怎么改（给出改写建议或方向）
  - basis：依据是什么（对照人物卡/前文哪一处）

输出 JSON：
{{
  "score": 0,
  "summary": "总体判断（2-3 句）",
  "issues": [
    {{"severity":"error","layer":"continuity",
      "where":"第2章 第3段","quote":"不超过30字的原文",
      "what":"...","fix":"...","basis":"..."}}
  ],
  "character_accuracy": 0,
  "continuity": 0,
  "foreshadow_coverage": 0
}}

★ **layer 只能取这些值之一**（每条 issue 必须标一个）：
  - `plot`       剧情逻辑（前提不够 / 决定没触发 / 局面没变化）
  - `character`  人物一致性（行为不像这个人 / 目标突变 / 情绪跳变）
  - `continuity` 前后衔接（时间线 / 道具位置 / 称谓 / 伤病恢复 / 忘事）
  - `voice`      人物声音（台词可对调 / 句式雷同 / 角色替作者解释设定）
  - `scene`      场面落实（结尾与开头没变 / 只说不做 / 没有压强后果）
  - `ai_voice`   AI 味（空泛总结 / 氛围套话 / 解释腔 / 句长过于整齐）

★ **where 必须能定位**：写「第N章 第M段」或「第N章 开头/结尾/某处」。
  ★ 定位不到具体章节位置的问题**不要报**（书写台要按位置重写）。
★ **quote** 填问题所在处的原文片段（≤30 字），不要留空。"""


async def review_book(book: dict[str, Any],
                       chapters: list[dict[str, Any]],
                       mechanical_issues: list[dict[str, Any]] | None = None
                       ) -> dict[str, Any]:
    """角色 AI 校验全书（衔接度 + 人物准确度 + 伏笔覆盖）。

    ★ ``mechanical_issues``（2026-12-04 新增）：
      传入 ``consistency.run_checks()`` 的机械检查结果，让 LLM **复核**：
        - 机械检查**会不会误报**（比如「502室」和「503室」其实是两个地方）
        - 机械检查**漏了什么**
        - 补充**只有 LLM 能发现**的问题：人物声音、场面落实、情绪逻辑
      LLM 可以否决机械发现（``{"reject": "<issue_key>", "reason": "..."}``），
      否决后该条被标 ``status="false_positive"``，不再计入问题数。
    """
    if not chapters:
        raise ValueError("还没有章节可以校验")

    # 只给摘要 + 关键片段，控上下文
    parts = []
    for c in chapters:
        idx = c.get("chapter_index")
        content = str(c.get("content") or "")
        # 每章给摘要 + 开头 800 字 + 结尾 500 字（矛盾通常在首尾衔接）
        head = content[:800]
        tail = content[-500:] if len(content) > 1300 else ""
        parts.append(f"### 第{idx}章 {c.get('title') or ''}\n"
                     f"梗概：{c.get('summary') or ''}\n"
                     f"开头：{head}\n"
                     + (f"结尾：{tail}\n" if tail else ""))

    # ★ 机械发现 → 给 LLM 复核（附 issue_key 供否决）
    mech_block = ""
    if mechanical_issues:
        lines = []
        for it in mechanical_issues:
            lines.append(
                f"- key={it.get('issue_key') or ''} "
                f"[{it.get('severity')}/{it.get('layer')}] "
                f"{it.get('where') or ''} "
                f"「{(it.get('quote') or '')[:30]}」 "
                f"问题：{it.get('what') or ''} "
                f"依据：{(it.get('basis') or '')[:60]}")
        mech_block = ("\n【机械检查已发现的候选问题（请逐条复核）】\n"
                      + "\n".join(lines)
                      + "\n★ 对每一条，判断它是**真问题**还是**误报**。"
                        "若是误报，在 issues 里加一条 "
                        "{\"reject\": \"<上面的 key>\", "
                        "\"reason\": \"为什么是误报\"}。"
                        "若是真问题，你可以在 issues 里补充更准确的 fix。\n")

    prompt = f"""【人物卡（校验基准）】
{_chars_block(book)}

【全书设定】
类型：{book.get('genre')}
梗概：{book.get('logline')}
主线：{book.get('plot')}
转折点：{json.dumps(book.get('turning_points') or [], ensure_ascii=False)}
伏笔：{json.dumps(book.get('foreshadows') or [], ensure_ascii=False)}
解伏笔：{json.dumps(book.get('resolutions') or [], ensure_ascii=False)}

【章节内容（节选）】
{chr(10).join(parts)}
{mech_block}
{craft.build_layer_digest()}

请校验。score 用 0-100。
★ 每条 issue 必须指出**卡在哪一层**（用 where 或 what 标出层次）。
★ **只报「可定位」的问题** —— 必须能指到具体章节和具体位置。
★ 机械检查没覆盖、但你能看出来的（人物声音雷同 / 场面没有落实 /
  情绪跳变太快 / 已知信息被无理由遗忘），请补上。"""

    text = await _chat(REVIEW_SYSTEM, prompt, temperature=0.3, max_tokens=5000)
    data = _json_from(text)
    if not isinstance(data, dict):
        raise ValueError("校验结果无法解析")
    data.setdefault("issues", [])
    # ★ 只保留**可定位**的问题 —— 定位不到的对书写台没用
    #   （用户要按「第N章 第M段」去重新修正那一章）。
    kept = []
    for it in data["issues"]:
        if not isinstance(it, dict):
            continue
        where = str(it.get("where") or "").strip()
        if not where or not re.search(r"第\s*\d+\s*章", where):
            continue
        kept.append(it)
    data["issues"] = kept
    # ★ 把机械层信息带回（服务端合并用）
    data["mechanical_issues"] = list(mechanical_issues or [])
    return data


# ────────────────────────────────────────────── 4b. 章节重写（修连贯性）

REVISE_SYSTEM = f"""你是小说作者兼审校员。你的任务：**重写一章**，修掉这一章里
被指出的连贯性问题，同时**保持这一章原本的情节、人物、语气和篇幅**。

★ 铁律：
  1. **只改被点名的问题** —— 不要顺手重写整章，不要改剧情走向。
  2. **保留人物卡里的一切**（姓名、外形、口癖、动机）。
  3. **保持文风一致** —— 用和原文同样的句长、节奏、对白比例。
  4. 修完后这一章要**读起来完全自然** —— 不能出现"为了修错误而改"的痕迹
     （比如不能写"（此处应为502室）"这种注释）。
  5. 篇幅与原文相当（±20%）。
  6. **不要**在正文里加任何解释、注释、说明。

【写作技法库（照着做）】
{craft.build_style_kit()}

★ 输出 JSON：
{{
  "content": "重写后的这一章正文",
  "changes": [{{"issue_key": "...", "before": "...", "after": "...", "why": "..."}}],
  "fixed": ["<已修掉的问题描述>"],
  "unfixed": [{{"issue_key": "...", "why": "为什么没改"}}]
}}"""


async def revise_chapter(book: dict[str, Any],
                         chapters: list[dict[str, Any]],
                         chapter_index: int,
                         issues: list[dict[str, Any]],
                         *,
                         style: dict[str, Any] | None = None) -> dict[str, Any]:
    """按问题清单重写指定章（**只动这一章**）。

    返回 ``{content, changes, fixed, unfixed, original, chapter_index}``。
    ★ **不写库** —— 由调用方决定是否 apply。
    """
    if not chapters:
        raise ValueError("还没有章节")
    target = next((c for c in chapters
                   if int(c.get("chapter_index") or 0) == int(chapter_index)), None)
    if not target:
        raise ValueError(f"找不到第 {chapter_index} 章")
    original = str(target.get("content") or "")
    if not original.strip():
        raise ValueError(f"第 {chapter_index} 章还没有正文")

    # 只保留**属于这一章**的问题
    mine = []
    for it in issues or []:
        where = str(it.get("where") or "")
        m = re.search(r"第\s*(\d+)\s*章", where)
        if not m:
            continue
        if int(m.group(1)) != int(chapter_index):
            continue
        mine.append(it)
    if not mine:
        raise ValueError(
            f"第 {chapter_index} 章没有问题清单可修（给的问题不在这一章）")

    # 前文/后文衔接（供保持一致）
    prev = [c for c in chapters if int(c.get("chapter_index") or 0) < chapter_index]
    nxt = [c for c in chapters if int(c.get("chapter_index") or 0) > chapter_index]

    def _brief(cs: list[dict[str, Any]], n: int = 2) -> str:
        out = []
        for c in cs[-n:]:
            out.append(f"第{c.get('chapter_index')}章 {c.get('title') or ''}："
                       f"{c.get('summary') or (str(c.get('content') or '')[:120])}")
        return "\n".join(out) or "（无）"

    iss_lines = []
    for it in mine:
        iss_lines.append(
            f"- [{it.get('severity', 'warning')}/{it.get('layer', 'continuity')}] "
            f"位置：{it.get('where') or ''}\n"
            f"  原文：「{(it.get('quote') or '')[:40]}」\n"
            f"  问题：{it.get('what') or ''}\n"
            f"  依据：{(it.get('basis') or '')[:150]}\n"
            f"  建议改法：{it.get('fix') or ''}")
    iss_block = "\n".join(iss_lines)

    style_block = _style_block(style or
                               {"guidelines": book.get("style_distilled") or {}})

    prompt = f"""【这一章要修的问题清单】
{iss_block}

【人物卡（不能改人物）】
{_chars_block(book)}

【全书设定】
书名：{book.get('title')}
主线：{book.get('plot')}
伏笔：{json.dumps(book.get('foreshadows') or [], ensure_ascii=False)}
解伏笔：{json.dumps(book.get('resolutions') or [], ensure_ascii=False)}

【前文衔接（保持一致）】
{_brief(prev)}

【后文衔接（保持一致）】
{_brief(nxt, 2)}

【风格说明书（保持这个文风）】
{style_block}

【这一章的原文（要基于它重写）】
{original}

请重写这一章，逐条修掉上面的问题。
★ **只动被点名的地方**，其余段落尽量原样保留。
★ 输出 JSON。"""

    text = await _chat(REVISE_SYSTEM, prompt, temperature=0.5,
                       max_tokens=min(8000, max(1500, len(original) * 3)))
    data = _json_from(text)
    if not isinstance(data, dict):
        raise ValueError("重写结果无法解析")
    content = str(data.get("content") or "").strip()
    if not content:
        raise ValueError("重写结果正文为空")
    content = _clean_prose(content)
    return {
        "chapter_index": int(chapter_index),
        "chapter_id": target.get("id"),
        "content": content,
        "original": original,
        "changes": data.get("changes") or [],
        "fixed": data.get("fixed") or [],
        "unfixed": data.get("unfixed") or [],
    }


# ────────────────────────────────────────────── 5. 去 AI 味

DEAI_SYSTEM = f"""你是文字编辑，任务是**去掉 AI 腔**，让人工写出来的味道更明显。

★ 改写原则（重要）：
1. **不要改变情节、信息量、人物行为** —— 只改表达。
2. **保留原意和语气**，不要把平淡改成华丽，也不要反之。
3. 具体的替换：
   - 删掉套话（"不禁让人…""仿佛…""这一幕""空气仿佛凝固"）
   - 把抽象情绪改成**具体动作/身体反应/物象**
   - 把"他感到很难过"改成"他把杯子放回原处，手指在杯沿停了一下"
   - 拆掉过长句，砍掉多余的修饰和副词
   - 段落首句不要都用同一种句式
   - 少用"缓缓地""淡淡地说""轻声说道"这类表演性副词
4. 保留作者的**个人腔调**（那是人的痕迹，不要磨平）。
5. ★ 如果某句本来就很好，**原样保留** —— 不要为了改而改。

【改写技法库（往这个方向改）】
{craft.build_style_kit()}

★ 输出 JSON：
{{
  "content": "改写后的全文",
  "changes": [{{"before":"...","after":"...","why":"..."}}],
  "score_before": 0,
  "score_after": 0
}}"""


async def de_ai(book: dict[str, Any], chapters: list[dict[str, Any]],
                *, skip_below: float = 6.0) -> dict[str, Any]:
    """对全书做去 AI 味处理。返回逐章结果 + 分数变化。

    ★★ **skip_below**（2026-12-04）：
      原文本来就干净时（比如 AI 味只有 4.7 分），硬让模型改一遍
      **反而更差**（实测 4.7 → 5.2 —— 改写后逗号更多，触发 `comma_low`）。
      → 分数低于阈值的章节**原样保留**，只报告不改。

    ★★ 改完更差也**不采用**（保留原文）—— 去 AI 味不能把干净的文字改脏。
    """
    out: list[dict[str, Any]] = []
    for c in chapters:
        content = str(c.get("content") or "")
        if not content.strip():
            continue
        before = SA.ai_score(content)
        if before["score"] < skip_below:
            out.append({
                "chapter_index": c.get("chapter_index"),
                "chapter_id": c.get("id"),
                "content": content, "changes": [],
                "score_before": before["score"],
                "score_after": before["score"],
                "signals_before": before["signals"],
                "signals_after": before["signals"],
                "skipped": True,
                "skip_reason": f"AI 味只有 {before['score']} 分，已经够干净，保持原样",
            })
            continue
        prompt = f"""【风格说明书（改写时保持这个文风）】
{_style_block({'guidelines': book.get('style_distilled') or {}})}

【人物卡（不要改人物）】
{_chars_block(book)}

【原文】
{content}

请去 AI 味。"""
        text = await _chat(DEAI_SYSTEM, prompt, temperature=0.6,
                           max_tokens=min(8000, max(1200, len(content) * 3)))
        try:
            data = _json_from(text)
        except ValueError:
            continue
        new_content = str(data.get("content") or "").strip()
        if not new_content:
            continue
        after = SA.ai_score(new_content)
        if after["score"] > before["score"]:
            out.append({
                "chapter_index": c.get("chapter_index"),
                "chapter_id": c.get("id"),
                "content": content, "changes": [],
                "score_before": before["score"],
                "score_after": before["score"],
                "signals_before": before["signals"],
                "signals_after": after["signals"],
                "skipped": True,
                "skip_reason": (f"改写后 AI 味反而升高"
                                f"（{before['score']} → {after['score']}），保留原文"),
            })
            continue
        out.append({
            "chapter_index": c.get("chapter_index"),
            "chapter_id": c.get("id"),
            "content": new_content,
            "changes": data.get("changes") or [],
            "score_before": before["score"],
            "score_after": after["score"],
            "signals_before": before["signals"],
            "signals_after": after["signals"],
            "skipped": False,
        })
    return {"chapters": out}
