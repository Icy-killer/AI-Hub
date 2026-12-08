"""玄学命理 · 详细解答生成。

**两层结构**：
  1. **确定性骨架**（`_facts` 系列）—— 数字、卦名、爻辞、干支、牌义
     全部来自本地算法与静态表，**同输入同结果**，绝不经过模型。
  2. **AI 润色**（`hub.ai.chat()`）—— 把骨架写成通顺的中文解读。
     AI 只负责措辞，**不允许改数字**；AI 挂了直接返回骨架，功能不降。

异步：`_JOBS` 里的后台任务生成完把文案写进 `fortune_interpretations`，
前端轮询 `/api/interpretation?...` 取。同一个 key 有缓存就不重复生成。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import threading
import time
from typing import Any

from hub import ai as hub_ai

from . import divinations as D
from . import engine as E
from . import store

# ---------------------------------------------------------------- 任务表

# key -> {"status": pending|done|error, "text": str, "error": str}
_JOBS: dict[str, dict[str, Any]] = {}
_JOBS_LOCK = threading.Lock()
_THREADPOOL: list[threading.Thread] = []

SYSTEM_PROMPT = (
    "你是精通八字、六爻、梅花易数、六壬、塔罗与西洋占星的中文命理顾问。"
    "回答务实、具体、有依据，像一个靠谱的老师在讲。"
    "绝不编造数字、卦名、牌名、干支或日期——给定的事实就是全部依据。"
)


# ---------------------------------------------------------------- 缓存键


def cache_key(kind: str, payload: Any, profile_id: Any = None) -> str:
    """解读缓存键：同样的输入永远命中同一份文案。"""
    raw = json.dumps({"kind": kind, "payload": payload,
                      "pid": profile_id}, ensure_ascii=False, sort_keys=True)
    return f"{kind}:{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:20]}"


def get_cached(key: str) -> str:
    """从库里取已生成的解读。"""
    try:
        row = db_query_one(
            "SELECT text FROM fortune_interpretations WHERE key=?", (key,))
    except asyncio.TimeoutError:
        print(f"[玄学] AI 超时（★ {timeout:.0f}s）", flush=True)
        return ""
    except Exception as e:      # noqa: BLE001
        print(f"[玄学] AI 调用失败：{type(e).__name__}: {e}", flush=True)
        return ""
    return (row or {}).get("text") or ""


def db_query_one(sql: str, params: tuple = ()) -> dict[str, Any] | None:
    from hub import db
    try:
        row = db.query_one(sql, params)
    except Exception:      # noqa: BLE001
        return None
    return dict(row) if row else None


def save_cached(key: str, text: str, kind: str = "", meta: Any = None) -> None:
    """写入解读缓存。"""
    from hub import db
    try:
        db.execute(
            "INSERT INTO fortune_interpretations (key, kind, text, meta, "
            "  created_at) VALUES (?,?,?,?,datetime('now','localtime')) "
            "ON CONFLICT(key) DO UPDATE SET text=excluded.text, "
            "  meta=excluded.meta",
            (key, kind, text, json.dumps(meta or {}, ensure_ascii=False)),
        )
    except Exception:      # noqa: BLE001
        pass


# ---------------------------------------------------------------- 异步调度


def job_state(key: str) -> dict[str, Any]:
    with _JOBS_LOCK:
        return dict(_JOBS.get(key) or {"status": "idle"})


def start_job(key: str, kind: str, builder: Any, profile: dict[str, Any] | None = None,
              meta: Any = None) -> dict[str, Any]:
    """启动一个后台解读任务（幂等：已在跑或已完成就直接返回）。"""
    with _JOBS_LOCK:
        cur = _JOBS.get(key)
        if cur and cur.get("status") in ("pending", "done"):
            return dict(cur)

        # 先查库
        cached = get_cached(key)
        if cached:
            _JOBS[key] = {"status": "done", "text": cached, "error": ""}
            return dict(_JOBS[key])

        _JOBS[key] = {"status": "pending", "text": "", "error": ""}

    t = threading.Thread(target=_run_job, args=(key, kind, builder, profile, meta),
                         daemon=True)
    t.start()
    _THREADPOOL.append(t)
    return {"status": "pending", "text": "", "error": ""}


def _run_job(key: str, kind: str, builder: Any, profile: dict[str, Any] | None,
             meta: Any) -> None:
    try:
        facts, prompt = builder(profile or {})
        text = await_ai(prompt)
        final = text or facts
        save_cached(key, final, kind, meta)
        with _JOBS_LOCK:
            # ★ ★ ★ 2026-12-08：★ ★ ★ AI 没生成时，★ ★ ★ **明确告诉用户** ★ ★ ★
            # ★ ★ ★ （★ ★ ★ 原来静默用 facts 顶上，★ ★ ★ 用户以为 AI 答了）★★ ★ ★
            _JOBS[key] = {
                "status": "done", "text": final,
                "error": "" if text else "（★ AI 未生成，★ ★ 此处为确定性分析）",
            }
    except Exception as e:      # noqa: BLE001
        with _JOBS_LOCK:
            _JOBS[key] = {"status": "error", "text": "", "error": str(e)}


def await_ai(prompt: str, timeout: float = 45.0) -> str:
    """在工作台统一模型层跑一次对话（同步封装）。

    ★ ★ ★ 2026-12-08：★ ★ ★ 超时从 170s 降到 **45s** ★ ★ ★
    ★ ★ ★ 原因：★ ★ ★ 用户反馈「★ ★ AI 推测一直显示等待 10～60 秒，★ ★ ★
    ★ ★ ★ ★ ★ 无反应」★★ ★ ★ ★ ★
    ★ ★ ★ 170 秒太长，★ ★ ★ 用户以为卡死了。★ ★ ★
    """
    """在工作台统一模型层跑一次对话（同步封装）。"""
    try:
        res = asyncio.run(asyncio.wait_for(_chat(prompt), timeout=timeout))
        return (res or "").strip()
    except Exception:      # noqa: BLE001
        return ""


async def _chat(prompt: str) -> str:
    result = await hub_ai.ai.chat(
        [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        temperature=0.7,
        max_tokens=2400,
    )
    return result.text or ""


# ---------------------------------------------------------------- 运势解读


def reading_facts(reading: dict[str, Any]) -> str:
    """周期运势的确定性事实骨架（含六维逐项说明）。"""
    dims = reading.get("dimensions", {}) or {}
    detail = reading.get("score_detail", {}) or {}
    lines = [
        f"【周期】{reading.get('period_label')}（{reading.get('cycle')}），"
        f"{reading.get('period_start')} 至 {reading.get('period_end')}",
        f"【综合分】{reading.get('total_score')} 分，"
        f"{E.band_of(reading.get('total_score') or 0)}档；"
        f"最强 {reading.get('strongest')}，最弱 {reading.get('weakest')}",
        "",
        "【六维逐项】",
    ]
    for d in E.DIMS:
        v = dims.get(d, 0)
        det = detail.get(d, {}) or {}
        parts = []
        for k, label in (("结构底分", "命局底分"), ("周期分", "周期修正"),
                         ("课象分", "六壬课象"), ("牌象微调", "塔罗牌象"),
                         ("日历微调", "历法微调")):
            if det.get(k) not in (None, ""):
                parts.append(f"{label}{det.get(k)}")
        lines.append(f"  {d}：{v} 分（" + "、".join(parts) + "）")

    cal = reading.get("calendar", {}) or {}
    if cal:
        lines += [
            "",
            "【历法】",
            f"{cal.get('干支年')}年 {cal.get('干支月')}月 {cal.get('干支日')}日，"
            f"{cal.get('农历')}，{cal.get('节气')}，{cal.get('建除')}日，"
            f"值神{cal.get('值神')}（{cal.get('值神吉凶')}），"
            f"冲{cal.get('chong')}煞{cal.get('sha')}",
            f"宜：{'、'.join(cal.get('yi') or [])}",
            f"忌：{'、'.join(cal.get('ji') or [])}",
        ]
    bf = reading.get("bazi_flow", {}) or {}
    if bf:
        lines += ["", "【命局与大运】"]
        pillars = bf.get("本命四柱") or {}
        lines.append(f"本命四柱：{pillars.get('year')} {pillars.get('month')} "
                     f"{pillars.get('day')} {pillars.get('hour')}；日主 {bf.get('日主')}")
        cd = bf.get("当前大运") or {}
        if cd:
            lines.append(f"当前大运：{cd.get('ganzhi')}（{cd.get('start')}–"
                         f"{cd.get('end')}），十神 {cd.get('shishen') or '—'}")
        ln = bf.get("流年") or {}
        if ln:
            lines.append(f"流年：{ln.get('year')} {ln.get('ganzhi')}，"
                         f"十神 {ln.get('shishen') or '—'}")
    cast = reading.get("cast", {}) or {}
    if cast:
        sc = cast.get("san_chuan", {}) or {}
        tr = []
        for k in ("初傳", "中傳", "末傳"):
            v = sc.get(k)
            if v:
                p = list(v) + ["", "", "", ""]
                tr.append(f"{k} {p[0]}·{p[1]}·{p[2]}")
        lines += ["", "【大六壬课】",
                  f"课体：{'、'.join(cast.get('geju') or []) or '不显'}；"
                  f"日马 {cast.get('ri_ma') or '—'}",
                  f"三传：{' → '.join(tr) or '—'}",
                  f"小六壬简断：{cast.get('xiaoliuren_brief', '')}"]
    tarot = reading.get("tarot") or []
    if tarot:
        lines += ["", "【塔罗牌象】"]
        for c in tarot:
            lines.append(f"  {c.get('cn_name') or c.get('name')}"
                         f"{'（逆位）' if c.get('reversed') else '（正位）'}："
                         f"{c.get('cn_action') or c.get('cn_meaning') or ''}")
    return "\n".join(lines)


def reading_prompt(facts: str) -> str:
    return (
        "请为下面这份运势推演写一份**详细中文解答**。\n"
        "结构要求（用小标题分段）：\n"
        "1.「总体判断」—— 这个周期的基调，说明综合分为什么是这个档；\n"
        "2.「六维逐项说明」—— **每一维都要单独说清楚为什么是这个分**"
        "（结合命局底分、周期修正、课象、牌象、日历），"
        "指出哪一维最值得发力、哪一维要收敛；\n"
        "3.「大运流年配合」—— 当前大运与流年对这一周期的影响；\n"
        "4.「宜做 / 忌做」—— 具体到动作，各 2–3 条。\n"
        "要求：400–700 字；中文；口语化但有依据；"
        "不要用 markdown 的 # 标题和 - 列表符号，用「」小标题和自然段；"
        "不要编造任何数字、干支、日期。\n\n"
        f"事实：\n{facts}\n"
    )


def build_reading_job(reading: dict[str, Any], profile: dict[str, Any]):
    def builder(_prof: dict[str, Any]):
        facts = reading_facts(reading)
        return facts, reading_prompt(facts)
    return builder


# ---------------------------------------------------------------- 占卜解读


def divination_facts(system: str, r: dict[str, Any],
                     profile: dict[str, Any] | None = None) -> str:
    """占卜的确定性事实骨架（每种体系单独组织）。"""
    lines: list[str] = []
    if profile:
        pillars = {k: profile.get(k) or "" for k in
                   ("bazi_year", "bazi_month", "bazi_day", "bazi_hour")}
        pillars = {k: v for k, v in pillars.items() if v}
        if pillars.get("bazi_day"):
            lines.append(f"命主八字：{pillars.get('bazi_year', '')} "
                         f"{pillars.get('bazi_month', '')} "
                         f"{pillars.get('bazi_day', '')} "
                         f"{pillars.get('bazi_hour', '')}，"
                         f"日主{pillars['bazi_day'][0]}，"
                         f"{profile.get('strength') or ''}，"
                         f"喜{profile.get('xi') or '—'}忌{profile.get('ji') or '—'}")
    q = r.get("question") or ""
    if q:
        lines.append(f"所问：{q}")

    if system == "bagua":
        b = r.get("本卦", {}) or {}
        c = r.get("变卦", {}) or {}
        lines += [
            "", "【起卦过程】",
            f"起卦方式：{r.get('method')}，所用数字 {r.get('numbers')}",
            f"上卦 {b.get('上卦')}（{b.get('上卦象')}，{b.get('上卦五行')}，"
            f"后天数 {b.get('上卦数')}）；"
            f"下卦 {b.get('下卦')}（{b.get('下卦象')}，{b.get('下卦五行')}，"
            f"后天数 {b.get('下卦数')}）",
            f"动爻：{r.get('moving_yao_name')}（第 {r.get('moving_yao')} 爻）",
            "", "【本卦】",
            f"卦名：{b.get('name')}（{r.get('卦宫')}）",
            f"卦辞：{b.get('卦辞')}",
            f"象辞：{b.get('象辞')}",
            f"先天卦：{b.get('先天卦')}",
            f"六爻（自下而上）：{'、'.join(b.get('六爻') or [])}",
            "", "【变卦与互卦】",
            f"变卦：{c.get('name')}（上{c.get('上卦')}下{c.get('下卦')}，"
            f"上{c.get('上卦五行')}下{c.get('下卦五行')}）",
            f"互卦：{r.get('互卦')}",
            f"五行生克 —— 本卦：{r.get('五行生克', {}).get('本卦')}；"
            f"变卦：{r.get('五行生克', {}).get('变卦')}",
        ]
    elif system == "yijing":
        lines += [
            "", "【起卦过程】",
            f"所用数字：{r.get('numbers')}（单数取上卦、双数取下卦，"
            f"两数之和取动爻）",
            "", "【本卦】",
            f"卦名：{r.get('本卦')}（{r.get('卦宫')}，{r.get('卦序')}）",
            f"上卦 {r.get('上卦')} · 下卦 {r.get('下卦')}",
            f"卦辞：{r.get('卦辞')}",
            f"象辞：{r.get('象辞')}",
            f"大象：{r.get('大象')}",
            "", "【逐爻】",
        ]
        for y in r.get("六爻", []) or []:
            mark = "（动爻）" if y.get("动") else ""
            lines.append(f"  {y.get('位')}·{y.get('阴阳')}{mark}")
        lines += [
            "", "【变卦】",
            f"{r.get('动爻')}动，变{r.get('变卦')}",
            f"变卦卦辞：{r.get('变卦卦辞')}",
        ]
    elif system == "liuren":
        sg = r.get("三宫", {}) or {}
        lines += [
            "", "【起课过程】",
            f"起课时间：{r.get('日期') or r.get('date')}，节气 {r.get('节气')}，"
            f"农历{r.get('农历月')}",
            f"日干支 {r.get('日干支')} 日 · 时干支 {r.get('时干支')} 时",
            f"课体格局：{'、'.join(r.get('格局') or []) or '不显'}；"
            f"日马 {r.get('日马') or '—'}",
            "", "【三宫】",
        ]
        for k, v in sg.items():
            lines.append(f"  {k}：{v.get('干支')} · 天将{v.get('天将')} · "
                         f"六亲{v.get('六亲')}")
        si_ke = r.get("四课") or []
        if si_ke:
            lines += ["", "【四课】"]
            for c in si_ke:
                lines.append(f"  {c.get('课')}：{c.get('内容')}")
        lines += ["", "【三传】"]
        for t in r.get("三传", []) or []:
            lines.append(f"  {t.get('位')}：{t.get('地支')} · 天将{t.get('天将')} · "
                         f"六亲{t.get('六亲')} · 遁干{t.get('遁干') or '—'}")
            if t.get("含义"):
                lines.append(f"      含义：{t.get('含义')}")
        lines += ["", "【小六壬简断】", r.get("小六壬简断", "")]
    elif system == "meihua":
        ti = r.get("体用生克", {}) or {}
        det = r.get("起卦明细", {}) or {}
        lines += [
            "", "【起卦过程】",
            f"起卦方式：{r.get('起卦')}",
            "计算过程：" + "、".join(f"{k} {v}" for k, v in det.items()),
            "", "【卦象】",
            f"本卦 {r.get('本卦')}；互卦 {r.get('互卦')}；变卦 {r.get('变卦')}；"
            f"动爻 {r.get('动爻')}",
            f"卦辞：{r.get('卦辞')}",
            f"象辞：{r.get('象辞')}",
            "", "【体用】",
            f"体卦：{(r.get('体卦') or {}).get('卦')}"
            f"（{(r.get('体卦') or {}).get('五行')}，"
            f"{(r.get('体卦') or {}).get('象')}）—— 自身、不动之卦",
            f"用卦：{(r.get('用卦') or {}).get('卦')}"
            f"（{(r.get('用卦') or {}).get('五行')}，"
            f"{(r.get('用卦') or {}).get('象')}）—— 所问之事、动之卦",
            "", "【体用生克】",
            f"关系：{ti.get('关系')}；吉凶：{ti.get('吉凶')}",
            f"结论：{ti.get('结论')}",
            f"释义：{ti.get('释义')}",
        ]
    elif system == "tarot":
        lines += ["", "【牌阵】", f"牌阵：{r.get('牌阵')}"]
        for p in r.get("牌位", []) or []:
            lines += [
                "", f"  ▸ {p.get('位置')}：{p.get('牌')}（{p.get('正逆位')}，"
                f"{p.get('花色')}）",
                f"      关键词：{'、'.join(p.get('关键词') or [])}",
                f"      牌意：{p.get('牌意', '')}",
                f"      提示：{p.get('提示', '')}",
            ]
        lines += [
            "", "【牌阵统计】",
            f"主导花色：{r.get('主导元素')}；逆位 {r.get('逆位数')} 张；"
            f"抽牌种子 {r.get('抽牌种子')}",
        ]
    elif system == "astro":
        sg = r.get("太阳星座", {}) or {}
        lines += [
            "", "【本命星座】",
            f"太阳星座：{sg.get('name')}（{sg.get('element')}象，"
            f"{sg.get('date')}，守护星{sg.get('ruler')}）",
            f"关键词：{'、'.join(sg.get('keywords') or [])}",
            f"上升星座：{(r.get('上升星座') or {}).get('name')}；"
            f"天顶星座：{(r.get('天顶星座') or {}).get('name')}",
            f"元素强弱：{'、'.join(f'{k}{v}' for k, v in (r.get('五行强弱') or {}).items())}",
            "", "【日月五星落座】",
        ]
        for p in r.get("日月五星", []) or []:
            lines.append(f"  {p.get('行星')}落{p.get('落座')}"
                         f"（{p.get('元素')}象，守护{p.get('守护星')}）："
                         f"{p.get('解读')}")
        lines += ["", "【十二宫主星】"]
        for h in r.get("宫位", []) or []:
            lines.append(f"  {h.get('宫')}：{h.get('宫主星')} —— {h.get('领域')}")
        ap = r.get("相位") or []
        if ap:
            lines += ["", "【相位】"]
            for a in ap:
                lines.append(f"  {a.get('关系')}：{a.get('角度')} {a.get('相位')}")
    return "\n".join(lines)


DIVINATION_PROMPTS = {
    "bagua": (
        "请为这次**八卦占卜**写一份详细中文解答。结构（用「」小标题分段）：\n"
        "1.「卦象怎么来的」—— 把起卦数字怎么变成上下卦、动爻讲清楚；\n"
        "2.「本卦的意思」—— 卦辞、象辞怎么解，说的到底是什么处境；\n"
        "3.「动爻与变卦」—— 动爻代表什么，变卦说明事情会往哪走；\n"
        "4.「用神与忌神」—— 结合命主八字，判断这次该看哪个五行、"
        "哪个五行是忌神，说清「用神在哪、忌神在哪、为什么」；\n"
        "5.「断语与建议」—— 吉凶倾向 + 具体该做什么、该避什么。\n"
        "要求：400–700 字；不要 markdown 标题和列表符号；不要编造数字。"),
    "yijing": (
        "请为这次**易经占卜**写一份详细中文解答。结构（用「」小标题分段）：\n"
        "1.「起卦与卦体」—— 数字怎么起出本卦、上下卦是什么；\n"
        "2.「卦辞逐句解」—— 逐句解释卦辞原文的意思；\n"
        "3.「象辞与大象」—— 象辞讲的道理；\n"
        "4.「逐爻爻辞」—— **每一爻单独一句解释**，并说明哪一爻是动爻、"
        "动在哪一爻为什么关键；\n"
        "5.「变卦」—— 变卦代表事情的发展方向；\n"
        "6.「用神忌神与断语」—— 结合命主八字定用神、忌神，"
        "给出吉凶倾向和具体建议。\n"
        "要求：450–800 字；不要 markdown 标题和列表符号；不要编造卦辞原文。"),
    "liuren": (
        "请为这次**大六壬 / 小六壬课**写一份详细中文解答。结构（用「」小标题分段）：\n"
        "1.「起课依据」—— 为什么用这个日、这个时起课，节气与农历月如何定盘；\n"
        "2.「四课」—— 逐课解释每一课取什么、代表什么事；\n"
        "3.「三传」—— **逐传解释**（初传、中传、末传各一段），"
        "说明事情怎么一步步发展；\n"
        "4.「天将与六神」—— 贵人、青龙、朱雀、六合、勾陈、螣蛇各主什么，"
        "本课临了哪个意味着什么；\n"
        "5.「断事」—— 综合三传与课体给吉凶倾向和具体建议。\n"
        "要求：450–800 字；不要 markdown 标题和列表符号；不要编造干支。"),
    "meihua": (
        "请为这次**梅花易数**写一份详细中文解答。结构（用「」小标题分段）：\n"
        "1.「起卦过程」—— 把起卦方式与计算过程讲一遍，说明为什么这么起；\n"
        "2.「卦象」—— 本卦、互卦、变卦分别说什么；\n"
        "3.「体卦」—— 体代表自己，为什么体为己身；\n"
        "4.「用卦」—— 用代表所问之事；\n"
        "5.「体用生克逐层推理」—— **分步推理**：先说体用各自的五行，"
        "再说谁生谁、谁克谁，再说这一层推导出什么，"
        "再推到互卦变卦的趋势，逐层给出结论；\n"
        "6.「断语」—— 吉凶倾向 + 具体建议。\n"
        "要求：450–800 字；不要 markdown 标题和列表符号；不要编造卦名。"),
    "tarot": (
        "请为这次**塔罗占卜**写一份详细中文解答。结构（用「」小标题分段）：\n"
        "1.「牌阵怎么读」—— 这个牌阵每个位置代表什么；\n"
        "2.「逐张牌义」—— **每一张牌单独一段**：正位还是逆位、"
        "这张牌的含义、在当前位置代表什么；\n"
        "3.「综合解读」—— 把几张牌连起来看，串成一条叙事线，"
        "说出整体能量走向；\n"
        "4.「行动建议」—— 具体该做什么、该注意什么。\n"
        "要求：450–800 字；不要 markdown 标题和列表符号；不要编造牌名。"),
    "astro": (
        "请为这次**星象星座**推演写一份详细中文解答。结构（用「」小标题分段）：\n"
        "1.「太阳星座」—— 太阳星座的核心特质、对性格的影响；\n"
        "2.「上升与天顶」—— 上升看外在表现与给人的第一印象，"
        "天顶看事业方向与社会成就，说明这一组合的性格落差；\n"
        "3.「日月五星」—— **逐颗讲**：落座、守护星、"
        "这一配置对性格与运势的具体影响；\n"
        "4.「十二宫」—— 挑与所问最相关的几个宫位展开，"
        "说明宫主星把能量带向哪里；\n"
        "5.「相位关系」—— 相位如何放大或中和某些倾向；\n"
        "6.「运势提示」—— 对性格与运势的总结与建议。\n"
        "要求：450–800 字；不要 markdown 标题和列表符号；不要编造星座名。"),
}


def divination_prompt(system: str, facts: str) -> str:
    tmpl = DIVINATION_PROMPTS.get(
        system, "请为这次占卜写一份详细中文解答，300–600 字，分段并给出建议。")
    return (f"{tmpl}\n\n"
            "只依据下面事实，不要编造任何卦名、牌名、干支、数字、日期。\n\n"
            f"事实：\n{facts}\n")


def build_divination_job(system: str, result: dict[str, Any],
                         profile: dict[str, Any] | None = None):
    def builder(prof: dict[str, Any]):
        facts = divination_facts(system, result, prof)
        return facts, divination_prompt(system, facts)
    return builder
