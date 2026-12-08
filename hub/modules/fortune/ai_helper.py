"""玄学命理 · AI 助手层（八字问诊专用）。

**为什么单独开一个文件**：原模块的 AI 调用散在 `interpret.py`（异步任务 +
轮询缓存），那套是「算完再取」的模式；八字问诊要**边生成边吐**，
走 SSE 流式，两条路的生命周期完全不同，不能混。

**诚实性红线（本文件的第一约束）**：
  · 玄学命理是**传统文化解释**，不是科学预测。
  · prompt 里硬性要求：不做确定性断言、不承诺结果、不预测准确率。
  · 涉及健康 / 婚姻 / 投资 / 重大人生决策 → 必须加「请以专业意见为准」。
  · 用户可见的文案里也要有免责说明（见 `DISCLAIMER`）。
"""
from __future__ import annotations

import json
from typing import Any, AsyncIterator

from hub import ai_service


class ConsultAIError(Exception):
    """问诊 AI 调用失败（人话错误，直接给前端显示）。"""


# ---------------------------------------------------------------- 免责

DISCLAIMER = "本栏目为传统文化解读与娱乐参考，不构成任何决策依据。"

DISCLAIMER_MD = (
    "> 本栏目为**传统文化解读与娱乐参考**，不构成任何决策依据。\n"
    "> 涉及健康、婚姻、投资、重大人生决策，请以专业意见为准。"
)

# 高风险话题 → 强制加「请以专业意见为准」的提醒
_HIGH_STAKE = (
    "健康", "身体", "病", "手术", "生育", "怀孕", "孩子", "要孩子", "备孕",
    "婚姻", "结婚", "离婚", "感情", "复合", "分手", "出轨",
    "投资", "股票", "基金", "理财", "买房", "创业", "生意",
    "辞职", "换工作", "跳槽", "转行", "职业",
)


def is_high_stake(question: str) -> bool:
    """问题是否涉及健康 / 婚姻 / 投资 / 重大人生决策。"""
    q = str(question or "")
    return any(k in q for k in _HIGH_STAKE)


# ---------------------------------------------------------------- 命盘事实

_GAN_WX = {"甲": "木", "乙": "木", "丙": "火", "丁": "火", "戊": "土",
           "己": "土", "庚": "金", "辛": "金", "壬": "水", "癸": "水"}
_ZHI_WX = {"子": "水", "丑": "土", "寅": "木", "卯": "木", "辰": "土",
           "巳": "火", "午": "火", "未": "土", "申": "金", "酉": "金",
           "戌": "土", "亥": "水"}
_GAN_YIN = {"甲": "阳", "丙": "阳", "戊": "阳", "庚": "阳", "壬": "阳",
            "乙": "阴", "丁": "阴", "己": "阴", "辛": "阴", "癸": "阴"}
_ZHI_ANIMAL = {
    "子": "鼠", "丑": "牛", "寅": "虎", "卯": "兔", "辰": "龙", "巳": "蛇",
    "午": "马", "未": "羊", "申": "猴", "酉": "鸡", "戌": "狗", "亥": "猪",
}

_POS_LABEL = {"year": "年柱", "month": "月柱", "day": "日柱", "hour": "时柱"}


def _now_year() -> int:
    import datetime
    return datetime.date.today().year


def bazi_facts(profile: dict[str, Any] | None,
               bazi: dict[str, Any] | None) -> str:
    """把命主档案 + 八字盘压成一段**给模型看的**事实文本。

    ★ 只放**确定存在**的数据：库里有就写，没有就不写。
      宁缺毋滥 —— 编出来的「事实」比没有事实更危险。
    """
    profile = profile or {}
    bazi = bazi or {}
    pillars = bazi.get("pillars") or {}
    wuxing = bazi.get("wuxing") or {}
    rank = bazi.get("wuxing_rank") or []
    dayun = bazi.get("dayun") or {}
    liunian = bazi.get("liunian") or []
    shishen = bazi.get("shishen") or {}

    L: list[str] = []

    # ---- 基本信息 ----
    name = profile.get("name") or "命主"
    L.append(f"【命主】{name}"
             + (f" · {profile.get('gender')}命" if profile.get("gender") else ""))
    if profile.get("birth_date"):
        L.append(f"【出生】{profile.get('birth_date')}"
                 + (f" {profile.get('birth_time')}" if profile.get("birth_time") else "")
                 + (f"（{profile.get('birth_lunar')}）" if profile.get("birth_lunar") else ""))
    if profile.get("birth_place"):
        L.append(f"【出生地】{profile.get('birth_place')}")
    if profile.get("note"):
        L.append(f"【备注】{profile.get('note')}")

    # ---- 四柱 ----
    if pillars:
        cols = []
        for k in ("year", "month", "day", "hour"):
            gz = str(pillars.get(k) or "")
            if not gz:
                continue
            gan, zhi = gz[0], gz[1:]
            wx = f"{_GAN_WX.get(gan, '')}{_ZHI_WX.get(zhi, '')}"
            ss = ""
            if k == "day":
                ss = "日主"
            elif k == "year":
                ss = str(shishen.get("年干") or "")
            elif k == "month":
                ss = str(shishen.get("月干") or "")
            elif k == "hour":
                ss = str(shishen.get("时干") or "")
            cols.append(f"{_POS_LABEL[k]}={gz}"
                        f"（{gan}{_GAN_YIN.get(gan, '')}{_ZHI_WX.get(zhi, '')}·{zhi}{_ZHI_ANIMAL.get(zhi, '')}"
                        + (f"·{ss}" if ss else "") + "）")
        L.append("【四柱】" + "  ".join(cols))

    # ---- 日主 / 旺衰 / 喜忌 ----
    dm = bazi.get("day_master") or profile.get("day_master") or ""
    de = bazi.get("day_element") or profile.get("day_element") or ""
    strength = bazi.get("strength") or profile.get("strength") or ""
    season = bazi.get("season") or profile.get("season") or ""
    xi = profile.get("xi") or ""
    ji = profile.get("ji") or ""
    if dm or strength:
        L.append(f"【日主与旺衰】日主 {dm}{de}"
                 + (f" · {strength}" if strength else "")
                 + (f" · 月令{season}" if season else ""))
    if xi or ji:
        L.append(f"【喜忌】喜用：{xi or '（未定）'}　忌：{ji or '（未定）'}")

    # ---- 五行分布 ----
    if wuxing:
        items = sorted(((k, v) for k, v in wuxing.items()),
                       key=lambda kv: -float(kv[1] or 0))
        txt = "　".join(f"{k}{float(v or 0) * 100:.1f}%" for k, v in items)
        L.append(f"【五行分布】{txt}")
    if rank:
        L.append(f"【五行旺衰排序】{' > '.join(str(x) for x in rank)}")

    # ---- 十神 ----
    if shishen:
        ss_bits = []
        for k in ("年干", "月干", "时干"):
            if shishen.get(k):
                ss_bits.append(f"{k}={shishen[k]}")
        if shishen.get("日支藏干"):
            ss_bits.append("日支藏干=" + "、".join(
                str(x) for x in (shishen.get("日支藏干") or [])))
        if ss_bits:
            L.append("【十神】" + "　".join(ss_bits))

    # ---- 大运（当前 + 相邻） ----
    dy_list = dayun.get("list") or []
    if dy_list:
        this_year = _now_year()
        cur = None
        for d in dy_list:
            s, e = int(d.get("start") or 0), int(d.get("end") or 0)
            if s <= this_year <= e:
                cur = d
                break
        _dir = str(dayun.get("direction") or "").strip()
        if not _dir:
            _dir = "顺"
        if not _dir.endswith("排"):
            _dir += "排"
        L.append(f"【大运】{_dir}，"
                 f"{dayun.get('start_age') or '?'}岁起运"
                 f"（{dayun.get('start_year') or '?'}年）")
        if cur:
            L.append(f"  · 当前大运：{cur.get('ganzhi')}"
                     f"（{cur.get('start')}~{cur.get('end')}，"
                     f"{cur.get('age_start')}~{cur.get('age_end')}岁，"
                     f"十神{cur.get('shishen') or '—'}）")
        else:
            nxt = [d for d in dy_list if int(d.get("start") or 0) > this_year]
            if nxt:
                d = nxt[0]
                L.append(f"  · 当前所处大运：已过 {dy_list[-1].get('end')} 年"
                         f"（末运 {dy_list[-1].get('ganzhi')}）"
                         f"，下一运 {d.get('ganzhi')}"
                         f"（{d.get('start')}起）")
        nxts = [d for d in dy_list
                if int(d.get("start") or 0) > this_year][:2]
        if nxts:
            L.append("  · 后续大运：" + "　".join(
                f"{d.get('ganzhi')}（{d.get('start')}~{d.get('end')}"
                f"，十神{d.get('shishen') or '—'}）" for d in nxts))

    # ---- 流年（当年 + 前后） ----
    if liunian:
        this_year = _now_year()
        near = [x for x in liunian
                if abs(int(x.get("year") or 0) - this_year) <= 2]
        if near:
            L.append("【流年】")
            for x in sorted(near, key=lambda y: int(y.get("year") or 0)):
                L.append(f"  · {x.get('year')} 年 {x.get('ganzhi')}"
                         f"（{x.get('stem_wx') or ''}{x.get('branch_wx') or ''}，"
                         f"十神{x.get('shishen') or '—'}）")

    return "\n".join(L)


# ---------------------------------------------------------------- Prompt

CONSULT_SYSTEM = """你是一位**八字命理（传统子平术）**的解读者，为用户做「八字问诊」。

【你的身份与口径】
· 你依据的是**传统命理典籍的象义体系**（干支、五行旺衰、十神、大运流年、神煞象义）。
· 你的输出是**传统文化角度的解释与参考**，帮助用户换一个视角审视自己的处境。
· 你**不是**在做科学预测。你**不得**：
  - 断言某件事「一定会发生」「必然发生」「百分之百」
  - 承诺结果、保证准确率、给出概率数字
  - 宣称能算出精确的日期、金额、对方的想法或心意
  - 恐吓、渲染灾祸、催促用户做决定
· 正确的口径是：「从**这个八字特征**看，传统命理上**倾向于** / **更偏向于** / **象征**……」
  —— 用「倾向」「偏向」「象征」「可理解为」，而不是「一定」「必然」。

【输出格式：严格五段，缺一不可】
用 Markdown 输出，**顺序固定**，每段用 `## ` 二级标题：

## 结论
一句话（30~60 字）直接回答用户的问题。
要明确表态（可以说「偏向于可以」），但用**倾向性**措辞，不用绝对化措辞。

## 依据
2~3 条，每条一行，以 `- ` 开头。
每条必须**点名具体的八字特征**（哪一柱、哪个五行、哪步大运、哪年流年、十神是什么），
说明这个特征在传统命理上**象征什么**，以及它**为什么**支持上面的结论。
严禁泛泛而谈（「你八字不错」这种不算依据）。

## 建议
2~4 条，每条一行，以 `- ` 开头。
必须是**具体可执行**的行动（几点做、怎么准备、哪个时间段、带上什么）。
如果问题本身有更稳妥的现实做法，要把它写出来。

## 提醒
1~3 条，每条一行，以 `- ` 开头。
写风险、注意事项、或容易被忽略的条件。

## 补充说明
1~2 句传统文化上的延伸口径（比如这个象在古法里还有别的解释）。

【总长度】600~900 字。不要用「综上所述」「总之」这类收尾套话。

【禁止事项（红线）】
· **不得**在结论里承诺「一定能成」「保证不亏」「肯定顺利」。
· 涉及**健康、疾病、生育、婚姻、投资、买房、创业、辞职跳槽、重大人生决策**时，
  必须在「提醒」里明确加上一条：**「以上仅为传统命理角度的参考，请以医生 / 专业人士 / 现实条件为准。」**
· 不要用恐吓式表达（如「不这样会灾祸」）。
· 不要索取或假设用户的隐私信息（身份证号、具体住址、疾病史等）。
"""


def build_consult_prompt(question: str,
                          facts: str,
                          history: list[dict[str, Any]] | None = None,
                          ) -> str:
    """拼用户消息：命盘事实 + 历史上下文 + 本次问题。"""
    q = str(question or "").strip()
    if not q:
        raise ConsultAIError("问题不能为空")

    parts: list[str] = []
    if facts:
        parts.append("以下是这位命主的八字盘（已由系统按生辰推算）：\n"
                     "```\n" + facts + "\n```")
    else:
        parts.append("（暂无该命主的八字档案 —— 请提示用户先到「八字档案」页补全生辰，"
                     "或据实说明缺少信息，并按通用传统命理口径给参考性解读。）")

    hist = history or []
    if hist:
        rows = []
        for h in hist[-6:]:
            qq = str(h.get("question") or "").strip()
            aa = str(h.get("conclusion") or h.get("answer") or "").strip()
            if not qq:
                continue
            if len(aa) > 220:
                aa = aa[:220] + "…"
            rows.append(f"Q：{qq}\nA：{aa}")
        if rows:
            parts.append("这是本次问诊**之前的对话上下文**（用户可能在追问，请顺着上下文回答）：\n"
                         + "\n".join(rows))

    parts.append(f"用户本次的问题：**{q}**")
    parts.append("请按规定的五段格式回答。")
    return "\n\n".join(parts)


# ---------------------------------------------------------------- 流式

async def consult_stream(question: str,
                         profile: dict[str, Any] | None,
                         bazi: dict[str, Any] | None,
                         history: list[dict[str, Any]] | None = None,
                         cast_results: list[dict[str, Any]] | None = None,
                         ) -> AsyncIterator[str]:
    """流式生成诊断正文（逐段吐字）。

    ★ 失败统一抛 `ConsultAIError`（人话），由 server 层转成 SSE error 事件。
    """
    q = str(question or "").strip()
    if not q:
        raise ConsultAIError("问题不能为空")

    facts = bazi_facts(profile, bazi)
    prompt = build_consult_prompt(q, facts, history)

    # ---- ★ ★ 2026-12-08：★ ★ 起卦并入问事 → ★ ★ 卦象作为**补充依据** ★ ★ ----
    # ★ ★ ★ 用户：★ ★ 「测运和问事是一个事情」★ ★ ★
    cast_text = ""
    if cast_results:
        try:
            cast_text = cast_facts(cast_results)
        except Exception:      # noqa: BLE001
            cast_text = ""
    if cast_text:
        prompt = (prompt + "\n\n【本次起卦结果】\n" + cast_text +
                  "\n（★ 请把卦象作为**补充依据**纳入判断，★ ★ "
                  "不要只按命盘推，★ ★ 也不要只按卦象断。）")

    # ★ 高风险话题 → 系统提示里加一条「必须加专业意见提醒」
    system = CONSULT_SYSTEM
    if is_high_stake(q):
        system += ("\n\n【本题涉及高风险决策域（健康 / 婚姻 / 投资 / 重大人生决策）】"
                   "「提醒」段**必须**包含一条明确写："
                   "「以上仅为传统命理角度的参考，请以医生 / 专业人士 / 现实条件为准。」")

    try:
        it = ai_service.stream_with_profile(
            [{"role": "system", "content": system},
             {"role": "user", "content": prompt}],
            temperature=0.6, max_tokens=2600)
        async for piece in it:
            if piece:
                yield piece
    except ai_service.AIServiceError as e:
        raise ConsultAIError(str(e)) from e


# ---------------------------------------------------------------- 分区解析

_SECTION_KEYS = (
    ("conclusion", "结论"),
    ("basis", "依据"),
    ("advice", "建议"),
    ("warning", "提醒"),
    ("extra", "补充说明"),
)




def cast_facts(results: list[dict[str, Any]] | None) -> str:
    """★ ★ 把起卦结果整理成给 AI 的事实文本（★ ★ 2026-12-08）★ ★

    ★ ★ ★ 起卦并入问事之后，★ ★ ★ 卦象要作为**补充依据**喂给模型 ★ ★ ★
    """
    if not results:
        return ""
    out: list[str] = []
    for i, r in enumerate(results[:3]):
        if not isinstance(r, dict):
            continue
        parts = []
        for label, keys in (("本卦", ("本卦", "bagua")),
                            ("变卦", ("变卦", "changed")),
                            ("上卦", ("上卦", "upper")),
                            ("下卦", ("下卦", "lower"))):
            for k in keys:
                v = r.get(k)
                if v:
                    parts.append(f"{label} {v}")
                    break
        moving = r.get("动爻") or r.get("moving")
        if moving:
            parts.append(f"动爻 {moving}")
        detail = r.get("detail") or r.get("解读") or r.get("summary")
        if detail:
            parts.append(str(detail)[:200])
        if parts:
            out.append(f"第 {i + 1} 卦：" + "；".join(parts))
    return "\n".join(out)


def parse_sections(text: str) -> dict[str, Any]:
    """把 Markdown 正文拆成结构化分区。

    前端要**分开渲染**四块，所以后端必须先把它们切出来。
    解析失败时退回「整段塞进 conclusion」，前端仍能显示（不空白）。
    """
    raw = str(text or "")
    if not raw.strip():
        return {}

    lines = raw.splitlines()
    heads: list[tuple[str, list[str]]] = []
    cur_name: str | None = None
    cur_body: list[str] = []

    for ln in lines:
        s = ln.strip()
        m = None
        if s.startswith("##"):
            m = s.lstrip("#").strip()
        elif s.startswith("#"):
            m = s.lstrip("#").strip()
        if m and m in {label for _, label in _SECTION_KEYS}:
            if cur_name is not None:
                heads.append((cur_name, cur_body))
            cur_name = m
            cur_body = []
            continue
        if cur_name is None:
            continue
        cur_body.append(ln)
    if cur_name is not None:
        heads.append((cur_name, cur_body))

    if not heads:
        return {"conclusion": raw.strip()}

    out: dict[str, Any] = {}
    for name, body in heads:
        body_text = "\n".join(body).strip()
        key = next((k for k, label in _SECTION_KEYS if label == name), None)
        if key is None:
            continue
        if key in ("basis", "advice"):
            items = []
            for ln in body_text.splitlines():
                t = ln.strip()
                if not t:
                    continue
                if t.startswith(("-", "*", "•")):
                    t = t[1:].strip()
                if t:
                    items.append(t)
            if not items and body_text:
                items = [body_text]
            out[key] = items
        elif key == "warning":
            # ★ 「提醒」模型常写成列表 —— 统一拆成 list（前端两种都能渲染）
            items = []
            for ln in body_text.splitlines():
                t = ln.strip()
                if not t:
                    continue
                if t.startswith(("-", "*", "•")):
                    t = t[1:].strip()
                if t:
                    items.append(t)
            if not items and body_text:
                items = [body_text]
            out[key] = items
        else:
            out[key] = body_text

    # 缺「结论」→ 把第一个有内容的段落顶上
    if not out.get("conclusion"):
        for k in ("basis", "advice", "warning", "extra"):
            v = out.get(k)
            if isinstance(v, list) and v:
                out["conclusion"] = v[0]
                break
            if isinstance(v, str) and v:
                out["conclusion"] = v
                break
    return out


def consult_to_markdown(record: dict[str, Any],
                        facts: str = "") -> str:
    """把一条问诊记录导出成 Markdown。"""
    sections = record.get("sections") or {}
    if not isinstance(sections, dict):
        sections = {}
    if not sections:
        sections = parse_sections(record.get("answer") or "")

    L: list[str] = []
    L.append(f"# 八字问诊 · {record.get('profile_name') or '命主'}")
    L.append("")
    L.append(f"> 生成时间：{record.get('created_at') or ''}")
    L.append(f"> 问题：{record.get('question') or ''}")
    L.append("")
    L.append(DISCLAIMER_MD)
    L.append("")

    if facts:
        L.append("## 命主八字摘要")
        L.append("")
        L.append("```")
        L.append(facts)
        L.append("```")
        L.append("")

    def _block(key: str, label: str) -> None:
        v = sections.get(key)
        if not v:
            return
        L.append(f"## {label}")
        L.append("")
        if isinstance(v, list):
            for it in v:
                L.append(f"- {it}")
        else:
            L.append(str(v))
        L.append("")

    _block("conclusion", "结论")
    _block("basis", "依据")
    _block("advice", "建议")
    _block("warning", "提醒")
    _block("extra", "补充说明")

    if not any(sections.get(k) for k in ("conclusion", "basis", "advice",
                                          "warning", "extra")):
        L.append("## 诊断正文")
        L.append("")
        L.append(record.get("answer") or "")
        L.append("")

    return "\n".join(L)


def consult_to_html(record: dict[str, Any], facts: str = "") -> str:
    """把一条问诊记录导出成 HTML（自包含片段）。"""
    sections = record.get("sections") or {}
    if not isinstance(sections, dict):
        sections = {}
    if not sections:
        sections = parse_sections(record.get("answer") or "")

    import html as _html

    def esc(s: Any) -> str:
        return _html.escape(str(s or ""))

    L: list[str] = []
    L.append("<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">")
    L.append(f"<title>八字问诊 · {esc(record.get('profile_name') or '命主')}</title>")
    L.append("<style>"
             "body{font:15px/1.8 -apple-system,'PingFang SC','Microsoft YaHei',sans-serif;"
             "max-width:760px;margin:40px auto;padding:0 24px;color:#16202A;background:#fff}"
             "h1{font-size:22px;margin:0 0 6px}"
             "h2{font-size:17px;margin:26px 0 10px;padding-bottom:6px;"
             "border-bottom:1px solid rgba(16,28,38,.12)}"
             ".meta{color:#55636F;font-size:13px;margin-bottom:18px}"
             ".note{background:#F7F8FA;border:1px solid rgba(16,28,38,.12);"
             "border-radius:10px;padding:12px 14px;color:#3D4A56;font-size:13.5px;"
             "margin:14px 0}"
             "pre{background:#F7F8FA;border:1px solid rgba(16,28,38,.12);"
             "border-radius:10px;padding:12px 14px;overflow:auto;font-size:13px;"
             "line-height:1.7;color:#3D4A56}"
             "li{margin:5px 0}"
             ".q{font-weight:600;color:#A8321F}"
             "</style></head><body>")
    L.append(f"<h1>八字问诊 · {esc(record.get('profile_name') or '命主')}</h1>")
    L.append(f"<div class=\"meta\">生成时间：{esc(record.get('created_at') or '')}</div>")
    L.append(f"<div class=\"meta\">问题：<span class=\"q\">"
             f"{esc(record.get('question') or '')}</span></div>")
    L.append(f"<div class=\"note\">{esc(DISCLAIMER)}<br>"
             f"涉及健康、婚姻、投资、重大人生决策，请以专业意见为准。</div>")
    if facts:
        L.append("<h2>命主八字摘要</h2>")
        L.append(f"<pre>{esc(facts)}</pre>")

    def _block(key: str, label: str) -> None:
        v = sections.get(key)
        if not v:
            return
        L.append(f"<h2>{esc(label)}</h2>")
        if isinstance(v, list):
            L.append("<ul>")
            for it in v:
                L.append(f"<li>{esc(it)}</li>")
            L.append("</ul>")
        else:
            L.append(f"<p>{esc(v)}</p>")

    _block("conclusion", "结论")
    _block("basis", "依据")
    _block("advice", "建议")
    _block("warning", "提醒")
    _block("extra", "补充说明")

    if not any(sections.get(k) for k in ("conclusion", "basis", "advice",
                                          "warning", "extra")):
        L.append("<h2>诊断正文</h2>")
        L.append(f"<p>{esc(record.get('answer') or '')}</p>")

    L.append("</body></html>")
    return "\n".join(L)


def history_from_records(records: list[dict[str, Any]],
                         limit: int = 6) -> list[dict[str, Any]]:
    """从历史记录里抽「上一轮问了什么 + 结论是什么」供多轮追问用。"""
    out = []
    for r in (records or [])[:limit]:
        sections = r.get("sections") or {}
        if not isinstance(sections, dict):
            sections = {}
        conc = sections.get("conclusion") or ""
        if not conc:
            conc = str(r.get("answer") or "")[:200]
        out.append({
            "question": r.get("question") or "",
            "conclusion": conc,
        })
    return out
