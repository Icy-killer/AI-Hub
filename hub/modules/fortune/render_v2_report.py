"""★ 玄学命理 V2.0：★ 报告内容重做（★ 2026-12-08）。

★★ 用户反馈（★ ★ 原文）
----------------------
★ 「输出的内容现在确实图表太多了，★ ★ **文字就没有了**，★ ★ 这样也不行」
★ 「★ ★ **最重要的是日、周、月、季、年的汇报内容要逐渐加多**，★ ★
★ ★ 毕竟年报是一年的情况，★ ★ **信息量要充足**」

★★ 设计原则（★ ★ 这一版的核心）
--------------------------------
★ 1. ★ **文字优先，图表为辅**：★ ★ 每页图表**最多 3 个**，★ ★ 其余全给文字
★ 2. ★ **内容量逐级递增**：★ ★ 日 < 周 < 月 < 季 < 年
★    ★ 日报：★ ★ 结论 + 六维 + 一天的分述 + 1 个图
★    ★ 周报：★ ★ + 七日逐日 + 宜忌 + 2 个图
★    ★ 月报：★ ★ + 本月分段 + 事件推测 + 2 个图
★    ★ 季报：★ ★ + 季度三阶段 + 大运流年 + 3 个图
★    ★ 年报：★ ★ + **十二个月逐月细述** + 大运全览 + 全年维度走势 + 3 个图
★ 3. ★ **每页都有「说法」**：★ ★ 不是只有分数，★ ★ 要有可读的段落

★★ 数据来源（★ ★ 全部现成，★ ★ 不另造引擎）
------------------------------------------
★ · ``reading["daily"]``      ★ ★ 逐日/逐月采样（★ ★ 年报 13 个采样点）
★ · ``reading["calendar"]``   ★ ★ 宜忌 / 值神 / 吉神凶煞 / 喜神方位 / 下一节气
★ · ``reading["bazi_flow"]``  ★ ★ 大运 / 当前大运 / 流年 / 流月 / 流日 / 十神
★ · ``reading["score_detail"]`` ★ ★ 六维分数构成
★ · ``P.predict_events(...)`` ★ ★ 事件推测
★ · ``P.summarize_period(...)`` ★ ★ 口径与焦点维度
"""
from __future__ import annotations

import datetime
from typing import Any

from . import charts as C
from . import engine as E
from . import periods as P
from . import render_period as RP
from . import render_v2_narrative as NAR
from .render import esc

# ══════════════════════════════════════════════════════════════════════
#  文字素材：★ ★ 把分数翻译成「说法」
# ══════════════════════════════════════════════════════════════════════

_DIM_TIPS: dict[str, str] = {
    "事业": "工作上的推进力、机会密度与外部支持度",
    "财运": "收入结构、现金流与资源调度",
    "感情": "亲密关系的稳定度与表达顺畅度",
    "健康": "体能、恢复力与作息稳定度",
    "人际": "协作顺畅度、助力来源与沟通成本",
    "学业": "专注度、吸收力与应试/项目表现",
    "爱情": "亲密关系的稳定度与表达顺畅度",
    "友谊": "朋辈支持与人际回馈",
}


def _band_meta(score: float) -> tuple[str, str, str]:
    """→ (档位, 判语, 色调 key)。"""
    band = E.band_of(score)
    m = {
        "大吉": ("大吉", "顺势而为，诸事可成", "ok"),
        "吉": ("吉", "稳中有进，可以推进", "ok"),
        "小吉": ("小吉", "小有助力，谨慎乐观", "ok"),
        "平": ("平", "波澜不惊，宜守", "muted"),
        "小凶": ("小凶", "阻力偏大，宜缓", "warn"),
        "凶": ("凶", "诸事不顺，宜退", "err"),
    }
    return m.get(band, ("平", "波澜不惊，宜守", "muted"))


def _dim_label(d: str) -> str:
    return {"爱情": "感情", "友谊": "人际"}.get(d, d)


def _score_phrase(score: float) -> str:
    """★ 把分数变成一句可读的判断（★ ★ 不是「75 分」，★ ★ 是「有推力但不稳」）。"""
    s = float(score)
    if s >= 85:
        return "力量充足，是可以主动出击的状态"
    if s >= 72:
        return "偏顺，机会多于阻力，值得争取"
    if s >= 62:
        return "平稳偏顺，稳扎稳打即可见效"
    if s >= 52:
        return "中平，不主动出击也不会有实质损失"
    if s >= 42:
        return "偏弱，容易出现拖延与反复，宜提前准备"
    if s >= 32:
        return "阻力明显，强行推进性价比低"
    return "明显不顺，宜守宜缓，不宜开新局"


def _dim_advice(d: str, score: float, strong: str, weak: str) -> str:
    """★ 单个维度的具体说法。"""
    label = _dim_label(d)
    s = float(score)
    tip = _DIM_TIPS.get(d, "整体状态")
    if s >= 72:
        return f"{label}方面{_score_phrase(s)}。{tip}都在顺位，可以把主要精力压在这里。"
    if s >= 55:
        return f"{label}方面{_score_phrase(s)}。{tip}尚可，★ 按既定节奏推进即可，不必大改动。"
    if s >= 45:
        return f"{label}方面{_score_phrase(s)}。{tip}是这一期的薄弱处，★ 不必强求，★ ★ 但要避免在这上面做加注。"
    return (f"{label}方面{_score_phrase(s)}。这一期的主要压力来自这里，★ ★ "
            f"建议把标准放低一点，★ ★ 守住既有的、不开新的。")


def _period_advice(spec: dict[str, Any], s: dict[str, Any],
                    dims: dict[str, Any]) -> list[tuple[str, str]]:
    """★ 返回 [(小标题, 段落)] ★ ★ 给这一期的整体说法。"""
    strong = s.get("strongest") or ""
    weak = s.get("weakest") or ""
    total = float(s.get("total") or 0)
    scope = spec.get("scope") or "本期"
    out: list[tuple[str, str]] = []

    # ---- 总体判断 ----
    band, word, _ = _band_meta(total)
    out.append(("总体判断",
                f"本期综合 {total:.0f} 分，落��「{band}」档，{word}。"
                f"口径是{scope}，共 {s.get('n_samples', 0)} 个采样点。"
                f"整体来看，{'这是一个可以主动做事的窗口' if total >= 62 else '这是一个宜守不宜攻的窗口'}，"
                f"最值得投入的是{_dim_label(strong)}，"
                f"最该避免在{_dim_label(weak)}上追加成本。"))

    # ---- 强弱两极 ----
    if strong and weak and dims:
        sv = float(dims.get(strong) or 0)
        wv = float(dims.get(weak) or 0)
        out.append(("强弱分布",
                    f"最强的是{_dim_label(strong)}（{sv:.0f} 分），"
                    f"最弱的是{_dim_label(weak)}（{wv:.0f} 分），"
                    f"两者相差 {sv - wv:.0f} 分。"
                    f"这个落差意味着：★ ★ 把资源往{_dim_label(strong)}倾斜是有效动作，"
                    f"而在{_dim_label(weak)}上投入同等精力只会放大损耗。"))

    # ---- 节奏建议 ----
    k = spec.get("action_k") or "推进"
    out.append((f"{spec.get('title', '本期')}节奏",
                f"这一期的重点在「{k}」。"
                f"{_dim_advice(strong, float(dims.get(strong) or 0), strong, weak) if strong else ''}"
                f"与之相对，★ ★ {_dim_advice(weak, float(dims.get(weak) or 0), strong, weak) if weak else ''}"))

    # ---- 口径提醒 ----
    out.append(("口径说明",
                f"{s.get('sample_note', '')}。"
                f"分数来自确定性计算（干支、五行、十神、大运流年的量化），★ ★ 不是随机数，"
                f"同一命主在同一时点的结果可以复现；"
                f"但它不包含你个人的实际选择，★ ★ ★ 所以只能当参考，★ ★ 不能当依据。"))
    return out


def _daily_rows(reading: dict[str, Any]) -> list[dict[str, Any]]:
    """★ 从 daily 里取出逐日数据（★ ★ 已按时间排序）。"""
    rows = []
    for d in (reading.get("daily") or []):
        rows.append({
            "date": d.get("date") or "",
            "total": float(d.get("total") or 0),
            "scores": d.get("scores") or {},
            "detail": d.get("detail") or {},
            "calendar": d.get("calendar") or {},
        })
    return rows


def _cal_summary(cal: dict[str, Any]) -> dict[str, str]:
    """★ 从 calendar 里挑出可读的几项。"""
    if not cal:
        return {}
    out = {}
    yi = cal.get("yi")
    if yi:
        out["宜"] = "、".join(yi) if isinstance(yi, list) else str(yi)
    ji = cal.get("ji")
    if ji:
        out["忌"] = "、".join(ji) if isinstance(ji, list) else str(ji)
    if cal.get("值神"):
        out["值神"] = f"{cal.get('值神')}（{cal.get('值神吉凶') or '吉凶未评'}）"
    if cal.get("喜神方位"):
        out["喜神方位"] = str(cal.get("喜神方位"))
    if cal.get("下一节气"):
        out["下一节气"] = str(cal.get("下一节气"))
    if cal.get("农历"):
        out["农历"] = str(cal.get("农历"))
    if cal.get("冲"):
        out["冲煞"] = f"{cal.get('冲')} · {cal.get('煞') or ''}".strip(" ·")
    return out


# ══════════════════════════════════════════════════════════════════════
#  主体
# ══════════════════════════════════════════════════════════════════════

def period_body(reading: dict[str, Any], profile: dict[str, Any],
                cycle: str, date_str: str,
                pid: str = "",
                bazi: dict[str, Any] | None = None) -> str:
    """五种周期报告的 V2.0 渲染（★ ★ 文字为主、★ ★ 图表为辅、★ ★ 逐级加多）。"""
    spec = P.period_spec(cycle)
    s = P.summarize_period(reading, cycle, profile)

    if not reading or not s.get("dims"):
        return (f'<div class="v2-empty">'
                f'<div class="v2-empty-t">这一期还没有推演结果</div>'
                f'<div class="v2-empty-d">通常是命主档案缺少生辰信息。'
                f'先到「录八字」录入生辰，保存后所有报告都会自动重算。</div>'
                f'<button class="v2-btn v2-btn-primary" '
                f'onclick="v2Go(\'bazi\', true)">去录八字</button>'
                f'</div>')

    total = float(s.get("total") or 0)
    band, word, tone = _band_meta(total)
    dims: dict[str, Any] = s.get("dims") or {}
    focus: list[str] = s.get("focus_dims") or []
    cal = reading.get("calendar", {}) or {}
    bf = reading.get("bazi_flow", {}) or {}
    cur_dy = bf.get("当前大运") or {}
    ln = bf.get("流年") or {}

    # ══════════════ ① Hero ══════════════
    hero = f"""
<section class="v2-hero">
  <div class="v2-hero-l">
    <div class="v2-eyebrow">{esc(spec["title"])} · {esc(s.get("period_label") or date_str)}</div>
    <h1 class="v2-hero-title">{esc(band)} · {esc(word)}</h1>
    <p class="v2-hero-sub">{esc(_hero_sub(spec, s, dims, total))}</p>
    <div class="v2-chips">
      <span class="v2-chip v2-chip-solid">{esc(cal.get("干支年") or "")}年 {esc(ln.get("ganzhi") or "")}</span>
      <span class="v2-chip">大运 {esc(cur_dy.get("ganzhi") or "未起运")} · {esc(cur_dy.get("shishen") or "")}</span>
      <span class="v2-chip">流年十神 {esc(ln.get("shishen") or "—")}</span>
      <span class="v2-chip v2-chip-quiet">{esc(s.get("sample_note") or "")}</span>
    </div>
  </div>
  <div class="v2-hero-r">
    {C.score_gauge(total, E.band_of(total), "综合分")}
    <div class="v2-hero-score">
      <span class="v2-score-num">{total:.0f}</span>
      <span class="v2-score-band">{esc(band)}</span>
    </div>
  </div>
</section>"""

    # ══════════════ ② 整体说法（★ ★ 文字主体）══════════════
    advice = _period_advice(spec, s, dims)
    advice_html = "".join(
        f'<div class="v2-txt-item"><div class="v2-txt-k">{esc(k)}</div>'
        f'<div class="v2-txt-v">{esc(v)}</div></div>'
        for k, v in advice)
    # ★ ★ ★ 2026-12-09：★ ★ ★ 盘面推演层（★ ★ 借鉴 heige 的 12 步骨架）★★ ★ ★
    # ★ ★ ★ ★ ★ 目的：★ ★ ★ ★ ★ 让结论从**真实盘面**长出来，★★ ★ ★ ★ ★
    # ★ ★ ★ ★ ★ 而不是从分数分档来（★ ★ ★ ★ ★ 那是「波澜不惊」的根因）。★★★ ★ ★ ★ ★ ★
    paipan_block = ""
    try:
        from hub.modules.fortune import paipan_layers as PL
        paipan_block = PL.render_paipan_layers(reading, cycle, date_str, bazi)
    except Exception as _pe:
        import traceback as _tb
        print("[paipan] 渲染失败:", _pe)
        _tb.print_exc()
        paipan_block = ""

    advice_block = f"""
<section class="v2-sec">
  <div class="v2-sec-h"><h2>本期判断</h2>
    <span class="v2-sec-note">{esc(spec["scope"])} · {esc(s.get("granularity") or "")}</span></div>
  <div class="v2-txt-list">{advice_html}</div>
</section>"""

    # ══════════════ ③ 六维卡片 ══════════════
    dim_cards = []
    for d, v in dims.items():
        sc = float(v)
        c = _band_meta(sc)
        on = d in focus
        dim_cards.append(f"""
<div class="v2-dim{' v2-dim-focus' if on else ''}">
  <div class="v2-dim-top">
    <span class="v2-dim-name">{esc(_dim_label(d))}</span>
    <span class="v2-dim-score">{sc:.0f}</span>
  </div>
  <div class="v2-bar"><span style="width:{max(0,min(100,sc)):.1f}%"></span></div>
  <div class="v2-dim-foot">{esc(_score_phrase(sc))}</div>
</div>""")
    dims_block = f"""
<section class="v2-sec">
  <div class="v2-sec-h"><h2>六维运势</h2>
    <span class="v2-sec-note">★ 金色边框为本期重点维度</span></div>
  <div class="v2-dim-grid">{''.join(dim_cards)}</div>
</section>"""

    # ══════════════ ④ 分维度细说（★ ★ 每期都有）══════════════
    dim_detail_items = []
    for d in focus:
        sc = float(dims.get(d) or 0)
        det = (reading.get("score_detail") or {}).get(d) or {}
        extra = ""
        if isinstance(det, dict) and det:
            bits = []
            for k, v in list(det.items())[:4]:
                if isinstance(v, (int, float)):
                    bits.append(f"{esc(k)} {v:+.0f}")
            if bits:
                extra = f"（构成：{' · '.join(bits)}）"
        dim_detail_items.append(
            f'<div class="v2-txt-item">'
            f'<div class="v2-txt-k">{esc(_dim_label(d))} {sc:.0f}</div>'
            f'<div class="v2-txt-v">{esc(_dim_advice(d, sc, s.get("strongest") or "", s.get("weakest") or ""))}'
            f'{extra}</div></div>')
    dim_detail = f"""
<section class="v2-sec">
  <div class="v2-sec-h"><h2>分维度细说</h2>
    <span class="v2-sec-note">按本期重点排序</span></div>
  <div class="v2-txt-list">{''.join(dim_detail_items)}</div>
</section>"""

    # ══════════════ ⑤ 逐期细分（★ ★ 内容量的主要来源）══════════════
    daily = _daily_rows(reading)
    narrative_block = _narrative_block(reading, profile, cycle, daily, s)

    # ══════════════ ⑥ 历法宜忌（★ ★ 日/周必有）══════════════
    cal_block = _calendar_block(reading, cal, cycle)

    # ══════════════ ⑦ 大运流年（★ ★ 季/年必有）══════════════
    dy_block = _dayun_block(reading, bf)

    # ══════════════ ⑧ 事件推测 ══════════════
    events_block = _events_block(profile, bazi or {}, reading, cycle)

    # ══════════════ ⑨ 图表（★ ★ 克制：★ ★ 最多 3 个）══════════════
    charts_block = _period_charts(reading, s, dims, cycle, bazi)

    # ══════════════ ⑩ 明细表（★ ★ 放最后）══════════════
    detail_rows = []
    for d in sorted(dims, key=lambda x: -float(dims.get(x) or 0)):
        sc = float(dims.get(d) or 0)
        c = _band_meta(sc)
        detail_rows.append(
            f"<tr><td class=\"v2-td-name\">{esc(_dim_label(d))}</td>"
            f"<td><div class=\"v2-bar v2-bar-sm\">"
            f"<span style=\"width:{max(0,min(100,sc)):.1f}%\"></span></div></td>"
            f"<td class=\"v2-td-num\">{sc:.1f}</td>"
            f"<td class=\"v2-td-band\">{esc(c[0])}</td>"
            f"<td class=\"v2-td-note\">{esc(c[1])}</td></tr>")
    detail = f"""
<section class="v2-sec">
  <div class="v2-sec-h"><h2>分项明细</h2>
    <span class="v2-sec-note">按分数排序，供逐项查阅</span></div>
  <div class="v2-table-wrap">
    <table class="v2-table">
      <thead><tr><th>维度</th><th>走势</th><th>分数</th><th>档位</th><th>判语</th></tr></thead>
      <tbody>{''.join(detail_rows)}</tbody>
    </table>
  </div>
</section>"""

    disclaimer = f"""
<div class="v2-note">
  <div class="v2-note-t">关于本报告</div>
  <div class="v2-note-d">{esc(_disclaimer_text())}</div>
</div>"""

    return (hero + advice_block + paipan_block + dims_block + dim_detail
            + narrative_block + cal_block + dy_block
            + events_block + charts_block + detail + disclaimer)


# ══════════════════════════════════════════════════════════════════════
#  各区块
# ══════════════════════════════════════════════════════════════════════

def _hero_sub(spec: dict[str, Any], s: dict[str, Any],
              dims: dict[str, Any], total: float) -> str:
    strong = s.get("strongest") or ""
    weak = s.get("weakest") or ""
    if not strong:
        return "本期没有可用的维度数据，请先录入生辰。"
    sv = float(dims.get(strong) or 0)
    wv = float(dims.get(weak) or 0)
    if total >= 62:
        base = "这是一个可以主动做事的窗口"
    elif total >= 45:
        base = "这是一个稳中求进的窗口"
    else:
        base = "这是一个宜守不宜攻的窗口"
    return (f"{base}：把主要精力压到{_dim_label(strong)}（{sv:.0f} 分），"
            f"在{_dim_label(weak)}（{wv:.0f} 分）上少投入、别加注。")




def _segment(daily: list[dict[str, Any]],
             cycle: str) -> list[tuple[str, float, float, float, int]]:
    """★ 把采样点聚成分段。"""
    if not daily:
        return []

    if cycle == "week":
        # ★ 一周：★ ★ 前后中三段
        n = len(daily)
        parts = [("前半周", daily[:max(1, n // 3)]),
                 ("中段", daily[max(1, n // 3):max(2, 2 * n // 3)]),
                 ("后半周", daily[max(2, 2 * n // 3):])]
    elif cycle == "month":
        parts = [("上旬", daily[:max(1, len(daily) // 3)]),
                 ("中旬", daily[max(1, len(daily) // 3):max(2, 2 * len(daily) // 3)]),
                 ("下旬", daily[max(2, 2 * len(daily) // 3):])]
    else:
        # ★ ★ 季/年：★ ★ 按自然月分组（★ ★ 用日期取月份）
        buckets: dict[str, list[dict[str, Any]]] = {}
        for d in daily:
            ds = str(d.get("date") or "")
            m = ds[5:7] if len(ds) >= 7 else ""
            key = f"{int(m)}月" if m.isdigit() else "本期"
            buckets.setdefault(key, []).append(d)
        parts = [(k, v) for k, v in sorted(buckets.items())]

    out = []
    for name, items in parts:
        if not items:
            continue
        vals = [float(x.get("total") or 0) for x in items]
        out.append((name, sum(vals) / len(vals), max(vals), min(vals), len(vals)))
    return out


def _segment_phrase(avg: float, spread: float) -> str:
    """★ 分段的一句话判断。"""
    if spread >= 18:
        vol = "波动很大，★ ★ 说明这段里的外部扰动多，★ ★ 别把某一天的结果当成整体趋势"
    elif spread >= 10:
        vol = "有一定起伏，★ ★ 挑强势的日子做重要的事更划算"
    else:
        vol = "走势平稳，★ ★ 保持常态节奏即可"
    if avg >= 68:
        tone = "整体是顺的"
    elif avg >= 55:
        tone = "偏顺但没有明显红利"
    elif avg >= 45:
        tone = "偏弱"
    else:
        tone = "明显偏弱"
    return f"这段{tone}，{vol}。"


def _calendar_block(reading: dict[str, Any], cal: dict[str, Any],
                    cycle: str) -> str:
    """★ 历法宜忌（★ ★ 日/周最有价值）。"""
    if cycle not in ("day", "week"):
        return ""
    summ = _cal_summary(cal)
    if not summ:
        return ""
    boxes = []
    for k, v in summ.items():
        cls = ""
        if k == "宜":
            cls = "v2-good"
        elif k == "忌":
            cls = "v2-bad"
        boxes.append(f"""
<div class="v2-cal-box">
  <div class="v2-cal-k">{esc(k)}</div>
  <div class="v2-cal-v"><span class="{cls}">{esc(v)}</span></div>
</div>""")
    return f"""
<section class="v2-sec">
  <div class="v2-sec-h"><h2>历法宜忌</h2>
    <span class="v2-sec-note">★ 择日参考，★ ★ 不替代实际判断</span></div>
  <div class="v2-cal-grid">{''.join(boxes)}</div>
</section>"""


def _dayun_block(reading: dict[str, Any], bf: dict[str, Any]) -> str:
    """★ 大运流年（★ ★ 季/年必看）。"""
    dy = bf.get("大运") or {}
    cur = bf.get("当前大运") or {}
    ln = bf.get("流年") or {}
    lst = dy.get("list") or []
    if not lst and not ln:
        return ""

    items = []
    if cur:
        items.append(("当前大运",
                      f"{cur.get('ganzhi')}（{cur.get('age_start')}–{cur.get('age_end')} 岁，"
                      f"{cur.get('start')}–{cur.get('end')} 年），十神为{cur.get('shishen')}。"
                      f"大运{dy.get('direction', '')}，{dy.get('start_age', '')} 岁起运。"
                      f"★ ★ 这一步大运覆盖了你当前的主要运势底色，★ ★ "
                      f"所有周期报告都要放在这个底色上读。"))
    if ln:
        items.append(("本流年",
                      f"{ln.get('year')} 年 {ln.get('ganzhi')}，"
                      f"天干属{ln.get('stem_wx', '—')}、地支属{ln.get('branch_wx', '—')}，"
                      f"流年十神为 {ln.get('shishen', '—')}。"))
    if bf.get("流月"):
        items.append(("本月流月", f"当前流月干支为 {bf.get('流月')}，"
                          f"十神 {bf.get('流月十神', '—')}。"))
    if bf.get("流日"):
        items.append(("当日流日", f"当前流日干支为 {bf.get('流日')}，"
                          f"十神 {bf.get('流日十神', '—')}。"))

    # ★ ★ 大运一览（★ ★ 只在季/年给，★ ★ 日/周给就太重了）
    if lst and len(lst) >= 4:
        rows = "".join(
            f'<tr><td class="v2-td-name">{esc(d.get("ganzhi"))}</td>'
            f'<td class="v2-td-num">{d.get("age_start")}–{d.get("age_end")}</td>'
            f'<td class="v2-td-note">{d.get("start")}–{d.get("end")}</td>'
            f'<td class="v2-td-band">{esc(d.get("shishen") or "")}</td></tr>'
            for d in lst)
        items_html = "".join(
            f'<div class="v2-txt-item"><div class="v2-txt-k">{esc(k)}</div>'
            f'<div class="v2-txt-v">{esc(v)}</div></div>'
            for k, v in items)
        return f"""
<section class="v2-sec">
  <div class="v2-sec-h"><h2>大运流年</h2>
    <span class="v2-sec-note">★ ★ 周期分数的背景盘</span></div>
  <div class="v2-txt-list">{items_html}</div>
  <div class="v2-table-wrap" style="margin-top:20px">
    <table class="v2-table">
      <thead><tr><th>大运</th><th>年龄</th><th>年份</th><th>十神</th></tr></thead>
      <tbody>{rows}</tbody>
    </table>
  </div>
</section>"""

    items_html = "".join(
        f'<div class="v2-txt-item"><div class="v2-txt-k">{esc(k)}</div>'
        f'<div class="v2-txt-v">{esc(v)}</div></div>'
        for k, v in items)
    return f"""
<section class="v2-sec">
  <div class="v2-sec-h"><h2>大运流年</h2>
    <span class="v2-sec-note">★ ★ 周期分数的背景盘</span></div>
  <div class="v2-txt-list">{items_html}</div>
</section>"""


def _events_block(profile: dict[str, Any], bazi: dict[str, Any],
                   reading: dict[str, Any], cycle: str) -> str:
    """★ 事件推测（★ ★ 月/季/年给）。"""
    if cycle not in ("month", "quarter", "year"):
        return ""
    try:
        evs = P.predict_events(profile, bazi, reading, cycle) or []
    except Exception:      # noqa: BLE001
        evs = []
    if not evs:
        return ""
    cards = []
    for e in evs[:8]:
        cards.append(f"""
<div class="v2-event">
  <div class="v2-event-head">
    <span class="v2-event-palace">{esc(e.get("宫位") or e.get("palace") or "")}</span>
    <span class="v2-event-when">{esc(e.get("时间") or e.get("when") or "")}</span>
  </div>
  <div class="v2-event-title">{esc(e.get("标题") or e.get("title") or "")}</div>
  <div class="v2-event-desc">{esc(e.get("描述") or e.get("desc") or "")}</div>
</div>""")
    return f"""
<section class="v2-sec">
  <div class="v2-sec-h"><h2>事件推测</h2>
    <span class="v2-sec-note">依据宫位与流年推演，★ 仅供参考</span></div>
  <div class="v2-event-grid">{''.join(cards)}</div>
</section>"""


def _period_charts(reading: dict[str, Any], s: dict[str, Any],
                   dims: dict[str, Any], cycle: str,
                   bazi: dict[str, Any] | None) -> str:
    """★ ★ 图表：★ ★ 克制（★ ★ 最多 3 个，★ ★ 其余全给文字）。"""
    parts: list[str] = []
    daily = reading.get("daily") or []
    monthly = reading.get("monthly") or []
    dayun = reading.get("dayun") or []
    liunian = reading.get("liunian") or []

    def sec(title: str, note: str, body: str, cap: str = "") -> str:
        cap_html = f'<div class="v2-figcap">{esc(cap)}</div>' if cap else ""
        return f"""
<section class="v2-sec">
  <div class="v2-sec-h"><h2>{esc(title)}</h2>
    <span class="v2-sec-note">{esc(note)}</span></div>
  <div class="v2-chart-1">{body}</div>
  {cap_html}
</section>"""

    # ★ ① 雷达（★ 所有周期都有，★ ★ 它最概括）
    try:
        parts.append(sec("六维雷达", "外圈为满分基准",
                         C.radar(dims),
                         "六个方向的相对强弱；★ ★ 形状越均衡越稳，★ ★ 单点突出说明机会或压力集中在一处。"))
    except Exception:      # noqa: BLE001
        pass

    # ★ ② 分数构成（★ 所有周期都有）
    detail = reading.get("score_detail") or {}
    if detail:
        try:
            parts.append(sec("分数构成", "总分由下列各项加权得出",
                             C.score_breakdown(detail, dims),
                             "★ 每一条是这一期分数被拉高或拉低的具体原因；★ ★ 短板比长板更值得关注。"))
        except Exception:      # noqa: BLE001
            pass

    # ★ ③ 周期专属（★ ★ 按周期换，★ ★ 不堆图）
    if cycle == "day" and daily:
        try:
            parts.append(sec("日内节律", "分时辰的起伏",
                             C.daily_curve(daily),
                             "★ 一天之中也有高低，★ ★ 重要的事放在高分时段做。"))
        except Exception:      # noqa: BLE001
            pass

    if cycle == "week" and daily:
        try:
            parts.append(sec("七日走势", "逐日分数曲线",
                             C.daily_curve(daily),
                             "★ 找出一周里的高点与低谷，★ ★ 把不可逆的事避开低谷。"))
        except Exception:      # noqa: BLE001
            pass

    if cycle == "month":
        if monthly:
            try:
                parts.append(sec("月度热力", "颜色深浅代表当日强弱",
                                 C.month_heatmap(monthly),
                                 "★ 整月的强弱分布，★ ★ 连续偏淡的区域要提前准备。"))
            except Exception:      # noqa: BLE001
                pass
        else:
            try:
                parts.append(sec("本月逐日", "每日分数曲线",
                                 C.daily_curve(daily),
                                 "★ 本月每日强弱，★ ★ 连续的低点区就是需要预留缓冲的地方。"))
            except Exception:      # noqa: BLE001
                pass

    if cycle == "quarter":
        if dayun:
            try:
                parts.append(sec("大运曲线", "十年一步的大运走势",
                                 C.dayun_curve(dayun),
                                 "★ 当前大运在整条曲线上的位置，★ ★ 判断这一季的起伏是大势还是偶发。"))
            except Exception:      # noqa: BLE001
                pass
        elif daily:
            try:
                parts.append(sec("本季逐日", "每日分数曲线",
                                 C.daily_curve(daily),
                                 "★ 本季内的日度强弱，★ ★ 能看出波动主要来自哪一段。"))
            except Exception:      # noqa: BLE001
                pass

    if cycle == "year":
        if dayun:
            try:
                parts.append(sec("大运与流年叠加", "上层十年大运，★ 下层逐年流年",
                                 C.dayun_liunian_dual(dayun, liunian) if liunian
                                 else C.dayun_curve(dayun),
                                 "★ 全年的起伏要放进大运里看：★ ★ 顺的大运里的小回落不必紧张，★ ★ 逆的大运里的小反弹也别当成转机。"))
            except Exception:      # noqa: BLE001
                pass
        elif daily:
            try:
                parts.append(sec("全年逐月", "各月采样点分数",
                                 C.daily_curve(daily),
                                 "★ 全年月度强弱，★ ★ 一年之中真正决定成败的是两三个月的窗口。"))
            except Exception:      # noqa: BLE001
                pass

    # ★ ★ 图表上限（★ ★ 用户明确说「图表太多了，★ ★ 文字就没有了」★★）
    # ★ ★ ★ 仪表盘不算（★ ★ 它在 hero 里，★ ★ 是总分而非分析图）
    # ★ ★ ★ 正文图表最多 **2 个**，★ ★ 其余篇幅全部给文字
    parts = parts[:2]
    return "".join(parts)


def _disclaimer_text() -> str:
    """★ 免责声明（★ ★ 诚实性红线：★ ★ 每份报告都挂）。"""
    try:
        raw = RP._disclaimer_block()
    except Exception:      # noqa: BLE001
        raw = ""
    import re
    txt = re.sub(r"<[^>]+>", " ", raw or "")
    txt = re.sub(r"\s+", " ", txt).strip()
    if txt:
        return txt[:260]
    return ("本报告由确定性规则引擎基于生辰八字计算得出，"
            "分数反映的是干支、五行、十神与大运流年的相对关系，"
            "不构成任何形式的决策依据。")


def _narrative_block(reading: dict[str, Any], profile: dict[str, Any],
                     cycle: str, daily: list[dict[str, Any]],
                     s: dict[str, Any]) -> str:
    """★ ★ 逐期细述（★ ★ 内容量的主要来源，★ ★ 日 < 周 < 月 < 季 < 年）★★"""
    if not daily:
        return ""

    # ══════════════ 日报：★ 今日要点 ══════════════
    if cycle == "day":
        d0 = daily[0]
        scores = d0.get("scores") or {}
        items = []
        for k, v in (scores.items() if isinstance(scores, dict) else []):
            try:
                sv = float(v)
            except (TypeError, ValueError):
                continue
            items.append((k, sv))
        items.sort(key=lambda x: -x[1])
        rows = []
        for k, sv in items:
            rows.append(
                f'<div class="v2-txt-item">'
                f'<div class="v2-txt-k">{esc(_dim_label(k))} {sv:.0f}</div>'
                f'<div class="v2-txt-v">{esc(_dim_advice(k, sv, s.get("strongest") or "", s.get("weakest") or ""))}</div>'
                f'</div>')
        cal = d0.get("calendar") or {}
        extra = _cal_summary(cal)
        if extra:
            rows.append(
                f'<div class="v2-txt-item"><div class="v2-txt-k">今日提醒</div>'
                f'<div class="v2-txt-v">今日值神为 <strong>{esc(extra.get("值神", "—"))}</strong>，'
                f'宜 {esc(extra.get("宜", "—"))}，忌 {esc(extra.get("忌", "—"))}。'
                f'下一节气在 {esc(extra.get("下一节气", "—"))}。'
                f'★ ★ 这些只说明「时间上顺不顺」，★ ★ 真正决定结果的仍是你的行动质量。</div></div>')
        if not rows:
            return ""
        return f"""
<section class="v2-sec">
  <div class="v2-sec-h"><h2>今日逐项</h2>
    <span class="v2-sec-note">★ 按分数排序，★ ★ 强项先做</span></div>
  <div class="v2-txt-list">{''.join(rows)}</div>
</section>"""

    # ══════════════ 周报：★ 七日逐日 ══════════════
    if cycle == "week":
        rows = []
        for d in daily:
            ds = str(d.get("date") or "")
            md = ds[5:] if len(ds) >= 10 else ds
            wd = _weekday_cn(ds)
            tv = float(d.get("total") or 0)
            b, _, _ = _band_meta(tv)
            top = _day_scores_text(d.get("scores") or {})
            rows.append(
                f'<div class="v2-txt-item">'
                f'<div class="v2-txt-k">{esc(md)} {esc(wd)}</div>'
                f'<div class="v2-txt-v">{tv:.0f} 分 · {esc(b)}。'
                f'{esc(_score_phrase(tv))}。'
                f'{esc(_day_hint(tv))}{top}</div></div>')
        hi = max(daily, key=lambda x: float(x.get("total") or 0))
        lo = min(daily, key=lambda x: float(x.get("total") or 0))
        summary = (
            f'本周最高点是 <strong>{esc(str(hi.get("date") or "")[5:])}</strong>'
            f'（{float(hi.get("total") or 0):.0f} 分），'
            f'最低点是 <strong>{esc(str(lo.get("date") or "")[5:])}</strong>'
            f'（{float(lo.get("total") or 0):.0f} 分），'
            f'波幅 {float(hi.get("total") or 0) - float(lo.get("total") or 0):.0f} 分。'
            f'★ ★ 把不可逆的事安排在高分那天，★ ★ 低分那天留给可推迟的杂事。')
        return f"""
<section class="v2-sec">
  <div class="v2-sec-h"><h2>七日逐日</h2>
    <span class="v2-sec-note">★ 每天的强弱与适合做的事</span></div>
  <div class="v2-txt-list">{''.join(rows)}</div>
</section>
<section class="v2-sec">
  <div class="v2-sec-h"><h2>本周节奏</h2>
    <span class="v2-sec-note">★ 高低点与安排建议</span></div>
  <p class="v2-prose">{summary}</p>
</section>"""

    # ══════════════ 月报：★ 上中下旬 + 高低点 ══════════════
    if cycle == "month":
        segs = NAR.month_narrative_items(reading, profile)
        cards = []
        for sg in segs:
            cards.append(f"""
<div class="v2-phase-card">
  <div class="v2-phase-h">
    <span class="v2-phase-t">{esc(sg["name"])}</span>
    <span class="v2-phase-s">{sg["avg"]:.0f} · {esc(sg["band"])}</span>
  </div>
  <div class="v2-phase-d">{sg["n"]} 个采样点，★ ★ 最高 {sg["hi"]:.0f}、最低 {sg["lo"]:.0f}。
{esc(sg["text"])}</div>
</div>""")
        # ★ 逐日简表（★ ★ 紧凑，★ ★ 把篇幅让给分析文字）
        day_cells = []
        for d in daily:
            ds = str(d.get("date") or "")
            md = ds[8:] if len(ds) >= 10 else ds
            tv = float(d.get("total") or 0)
            b, _, _ = _band_meta(tv)
            day_cells.append(
                f'<tr><td class="v2-td-name">{esc(md)}</td>'
                f'<td class="v2-td-num">{tv:.0f}</td>'
                f'<td class="v2-td-band">{esc(b)}</td>'
                f'<td class="v2-td-note">{esc(_day_hint(tv))}</td></tr>')

        # ★ ★ 关键日（★ ★ 最高 3 天 + 最低 3 天）
        ordered = sorted(daily, key=lambda x: float(x.get("total") or 0))
        lows = ordered[:3]
        highs = list(reversed(ordered[-3:]))
        key_rows = []
        for label, group in (("高点", highs), ("低点", lows)):
            for d in group:
                ds = str(d.get("date") or "")
                md = ds[5:] if len(ds) >= 10 else ds
                tv = float(d.get("total") or 0)
                top = _day_scores_text(d.get("scores") or {})
                key_rows.append(
                    f'<div class="v2-txt-item">'
                    f'<div class="v2-txt-k">{esc(label)}<br>'
                    f'<span style="font-weight:400;color:var(--v2-ink-3)">{esc(md)}</span></div>'
                    f'<div class="v2-txt-v">{tv:.0f} 分。{esc(_day_hint(tv))}{top}</div>'
                    f'</div>')

        # ★ ★ 旬小结（★ ★ 每月分四段，★ ★ 比三段更细）
        wk = _month_quarters(daily)
        wk_cards = "".join(
            f'<div class="v2-phase-card">'
            f'<div class="v2-phase-h"><span class="v2-phase-t">{esc(name)}</span>'
            f'<span class="v2-phase-s">{avg:.0f} · {esc(_band_meta(avg)[0])}</span></div>'
            f'<div class="v2-phase-d">{esc(_segment_phrase(avg, hi - lo))}</div>'
            f'</div>' for name, avg, hi, lo in wk)

        vals_all = [float(x.get("total") or 0) for x in daily]
        avg_all = sum(vals_all) / len(vals_all) if vals_all else 0
        trend = _trend_text(vals_all)

        return f"""
<section class="v2-sec">
  <div class="v2-sec-h"><h2>本月分段</h2>
    <span class="v2-sec-note">★ 上中下旬的强弱与策略</span></div>
  <div class="v2-phase">{''.join(cards)}</div>
</section>
<section class="v2-sec">
  <div class="v2-sec-h"><h2>四个旬的节奏</h2>
    <span class="v2-sec-note">★ 把本月切成四段，★ ★ 比三段更能看出转折点</span></div>
  <div class="v2-phase">{wk_cards}</div>
</section>
<section class="v2-sec">
  <div class="v2-sec-h"><h2>本月关键日</h2>
    <span class="v2-sec-note">★ 最高的 3 天与最低的 3 天</span></div>
  <div class="v2-txt-list">{''.join(key_rows)}</div>
</section>
<section class="v2-sec">
  <div class="v2-sec-h"><h2>本月总评</h2>
    <span class="v2-sec-note">★ {len(daily)} 天的均值与走向</span></div>
  <p class="v2-prose">本月平均 <strong>{avg_all:.0f}</strong> 分，
落在 <strong>{esc(_band_meta(avg_all)[0])}</strong> 档。{esc(trend)}
★ ★ 从关键日看，本月的机会集中在少数几天，★ ★ 而这些天的共同点是
★ ★ 六维中至少有一项明显高于其余；★ ★ 抓住这种「单点突出」的日子，
★ ★ 比在平摊的普通日里使劲更有效。</p>
</section>
<section class="v2-sec">
  <div class="v2-sec-h"><h2>本月逐日</h2>
    <span class="v2-sec-note">★ 全部 {len(daily)} 天</span></div>
  <div class="v2-table-wrap">
    <table class="v2-table">
      <thead><tr><th>日期</th><th>分数</th><th>档位</th><th>适合做的事</th></tr></thead>
      <tbody>{''.join(day_cells)}</tbody>
    </table>
  </div>
</section>"""

    # ══════════════ 季报：★ 本季逐月 ══════════════
    if cycle == "quarter":
        year = _year_of(daily)
        months = NAR.monthly_narrative(year, reading, profile)
        cur_m = _month_of(daily)
        # ★ 按月分组的采样点（★ ★ 供逐月 × 六维对比用）
        by_month: dict[int, list[dict[str, Any]]] = {}
        for _d in daily:
            _ds = str(_d.get("date") or "")
            if len(_ds) >= 7 and _ds[5:7].isdigit():
                by_month.setdefault(int(_ds[5:7]), []).append(_d)
        # ★ 本季 = 当前月往前推 2 个月
        q_months = [(cur_m - 2 + i) % 12 + 1 for i in range(3)]
        sel = [m for m in months if m["month"] in q_months]
        cards = []
        for m in sel:
            cards.append(f"""
<div class="v2-phase-card">
  <div class="v2-phase-h">
    <span class="v2-phase-t">{esc(m["name"])}</span>
    <span class="v2-phase-s">{m["avg"]:.0f} · {esc(m["band"])}</span>
  </div>
  <div class="v2-phase-d">
    {esc(m["sample_note"])}
    {('，★ ★ 采样日 ' + esc('、'.join(m["dates"]))) if m["dates"] else ''}。
{esc(m["text"])}</div>
</div>""")
        # ★ 本季逐日
        day_rows = []
        for d in daily:
            ds = str(d.get("date") or "")
            md = ds[5:] if len(ds) >= 10 else ds
            tv = float(d.get("total") or 0)
            b, _, _ = _band_meta(tv)
            top = _day_scores_text(d.get("scores") or {})
            day_rows.append(
                f'<div class="v2-txt-item"><div class="v2-txt-k">{esc(md)}</div>'
                f'<div class="v2-txt-v">{tv:.0f} · {esc(b)}。{esc(_day_hint(tv))}'
                f'{top}</div></div>')
        # ★ 本季评分走势总结
        vals = [float(x.get("total") or 0) for x in daily]
        avg = sum(vals) / len(vals) if vals else 0
        hi = max(vals) if vals else 0
        lo = min(vals) if vals else 0
        trend = _trend_text(vals)
        # ★ ★ 全年对照（★ ★ 季报独有，★ ★ 月报与年报都不需要）
        def _mrow(m: dict[str, Any]) -> str:
            cls = "v2-sys-row is-on" if m["month"] in q_months else ""
            return (f'<tr class="{cls}">'
            f'<td class="v2-td-name">{esc(m["name"])}</td>'
            f'<td class="v2-td-num">{m["avg"]:.0f}</td>'
            f'<td class="v2-td-band">{esc(m["band"])}</td>'
                    f'<td class="v2-td-note">{esc(m["text"][:34])}…</td></tr>')
        all_rows = "".join(_mrow(m) for m in months)
        hi_m = max(months, key=lambda x: x["avg"]) if months else None
        lo_m = min(months, key=lambda x: x["avg"]) if months else None
        q_avg = (sum(m["avg"] for m in sel) / len(sel)) if sel else 0
        rank = ""
        if months and sel:
            order = sorted(months, key=lambda x: -x["avg"])
            names = [m["name"] for m in order]
            pos = [names.index(m["name"]) for m in sel if m["name"] in names]
            if pos:
                rank = (f'本季三个月在全年里排在第 {min(pos)+1} 到第 {max(pos)+1} 位'
                        f'（★ 共 12 个月）。')
        year_view = (
            f'把本季放回全年看：★ 全年最强的是 <strong>{esc(hi_m["name"]) if hi_m else "—"}</strong>'
            f'（{hi_m["avg"]:.0f} 分），★ 最弱的是 <strong>{esc(lo_m["name"]) if lo_m else "—"}</strong>'
            f'（{lo_m["avg"]:.0f} 分）；★ 本季平均 <strong>{q_avg:.0f}</strong> 分。'
            f'{rank}'
            + (f'★ ★ 本季不是全年高点，★ ★ 真正的发力窗口在{esc(hi_m["name"])}，'
               f'★ ★ 但现在要做的是为它做准备。' if hi_m and q_avg < hi_m["avg"] - 4 else
               f'★ ★ 本季处在全年相对有利的区间，★ ★ 可以适度进取。')
        )

        # ★ ★ 逐月 × 六维对比表（★ ★ 季报独有）
        dim_names = list((reading.get("dimensions") or {}).keys()) or []
        cmp_rows = ""
        if dim_names:
            head = "".join(f'<th>{esc(_dim_label(d))}</th>' for d in dim_names)
            body_rows = ""
            for m in sel:
                tds = ""
                for d in dim_names:
                    # ★ ★ 用该月采样点的均值（★ 没有则用全年均值）
                    items = by_month.get(m["month"]) or []
                    vals = []
                    for it in items:
                        sc = it.get("scores") or {}
                        if isinstance(sc, dict) and d in sc:
                            try:
                                vals.append(float(sc[d]))
                            except (TypeError, ValueError):
                                pass
                    v = sum(vals) / len(vals) if vals else 0
                    tds += f'<td class="v2-td-num">{v:.0f}</td>' if vals else '<td class="v2-td-note">—</td>'
                body_rows += (f'<tr><td class="v2-td-name">{esc(m["name"])}</td>'
                              f'{tds}</tr>')
            cmp_rows = f"""
  <div class="v2-table-wrap" style="margin-top:18px">
    <table class="v2-table">
      <thead><tr><th>月份</th>{head}</tr></thead>
      <tbody>{body_rows}</tbody>
    </table>
  </div>"""

        # ★ ★ 后三季度展望（★ ★ 基于全年十二个月）
        after = [m for m in months if m["month"] in _next_quarters(cur_m)]
        if after:
            after_rows = "".join(
                f'<tr><td class="v2-td-name">{esc(m["name"])}</td>'
                f'<td class="v2-td-num">{m["avg"]:.0f}</td>'
                f'<td class="v2-td-band">{esc(m["band"])}</td>'
                f'<td class="v2-td-note">{esc(m["text"][:40])}…</td></tr>'
                for m in after)
            after_avg = sum(m["avg"] for m in after) / len(after)
            outlook = (
                f'接下来三个月的均值约 <strong>{after_avg:.0f}</strong> 分。'
                + (f'其中 <strong>{esc(max(after, key=lambda x: x["avg"])["name"])}</strong> 相对最好，'
                   f'是下一阶段最值得等的窗口。' if after else "")
                + f'★ ★ 本季剩下的时间先把该做的做完，★ ★ 真正需要押注的是后面这几个月。')
            after_block = f"""
<section class="v2-sec">
  <div class="v2-sec-h"><h2>后三季度展望</h2>
    <span class="v2-sec-note">★ ★ 接下来几个月的大致强弱</span></div>
  <p class="v2-prose">{outlook}</p>
  <div class="v2-table-wrap" style="margin-top:16px">
    <table class="v2-table">
      <thead><tr><th>月份</th><th>分数</th><th>档位</th><th>判断</th></tr></thead>
      <tbody>{after_rows}</tbody>
    </table>
  </div>
</section>"""
        else:
            after_block = ""

        return f"""
<section class="v2-sec">
  <div class="v2-sec-h"><h2>本季逐月</h2>
    <span class="v2-sec-note">★ 三个月分别的强弱与策略</span></div>
  <div class="v2-phase">{''.join(cards)}</div>
  {cmp_rows}
</section>
{after_block}
<section class="v2-sec">
  <div class="v2-sec-h"><h2>本季在全年中的位置</h2>
    <span class="v2-sec-note">★ ★ 十二个月对照，★ ★ 当前季度已高亮</span></div>
  <p class="v2-prose">{year_view}</p>
  <div class="v2-table-wrap" style="margin-top:18px">
    <table class="v2-table">
      <thead><tr><th>月份</th><th>分数</th><th>档位</th><th>判断</th></tr></thead>
      <tbody>{all_rows}</tbody>
    </table>
  </div>
</section>
<section class="v2-sec">
  <div class="v2-sec-h"><h2>本季走势</h2>
    <span class="v2-sec-note">★ {len(daily)} 个采样点</span></div>
  <p class="v2-prose">本季平均 <strong>{avg:.0f}</strong> 分，落在 <strong>{esc(_band_meta(avg)[0])}</strong> 档。
最高 {hi:.0f}、最低 {lo:.0f}，★ ★ 波幅 {hi - lo:.0f} 分。{esc(trend)}</p>
</section>
<section class="v2-sec">
  <div class="v2-sec-h"><h2>本季逐日</h2>
    <span class="v2-sec-note">★ 全部 {len(daily)} 个采样日</span></div>
  <div class="v2-txt-list">{''.join(day_rows)}</div>
</section>"""

    # ══════════════ 年报：★ ★ 十二个月逐一细述 ══════════════
    if cycle == "year":
        year = _year_of(daily)
        months = NAR.monthly_narrative(year, reading, profile)
        rows = []
        for m in months:
            dates = ("，★ ★ 采样日 " + esc("、".join(m["dates"]))) if m["dates"] else \
                    "，★ 本月无直接采样，★ ★ 此处参考全年均值"
            rows.append(
                f'<div class="v2-txt-item">'
                f'<div class="v2-txt-k">{esc(m["name"])}<br>'
                f'<span style="font-weight:400;color:var(--v2-ink-3)">'
                f'{m["avg"]:.0f} · {esc(m["band"])}</span></div>'
                f'<div class="v2-txt-v">{esc(m["text"])}{dates}。</div>'
                f'</div>')

        vals = [float(x.get("total") or 0) for x in daily]
        avg = sum(vals) / len(vals) if vals else 0
        hi_m = max(months, key=lambda x: x["avg"]) if months else None
        lo_m = min(months, key=lambda x: x["avg"]) if months else None
        strong_n = sum(1 for m in months if m["avg"] >= 60)
        weak_n = sum(1 for m in months if m["avg"] < 50)

        overview = (
            f'全年平均 <strong>{avg:.0f}</strong> 分，落在 <strong>{esc(_band_meta(avg)[0])}</strong> 档，'
            f'采样 {len(vals)} 个点。'
            + (f'最强的一个月是 <strong>{esc(hi_m["name"])}</strong>（{hi_m["avg"]:.0f} 分），'
               f'最弱的是 <strong>{esc(lo_m["name"])}</strong>（{lo_m["avg"]:.0f} 分），'
               f'两者相差 {hi_m["avg"] - lo_m["avg"]:.0f} 分。' if hi_m and lo_m else "")
            + f'全年有 <strong>{strong_n}</strong> 个月在 60 分以上（可主动进取），'
            f'<strong>{weak_n}</strong> 个月在 50 分以下（宜守）。'
            f'★ ★ 一年真正决定成败的通常就是那么两三个窗口，'
            f'★ ★ 上面十二个月里，★ ★ 分数最高的那一两个月就是你的主战场。')

        # ★ 全年逐日采样点清单
        day_rows = []
        for d in daily:
            ds = str(d.get("date") or "")
            md = ds[5:] if len(ds) >= 10 else ds
            tv = float(d.get("total") or 0)
            b, _, _ = _band_meta(tv)
            top = _day_scores_text(d.get("scores") or {})
            day_rows.append(
                f'<div class="v2-txt-item"><div class="v2-txt-k">{esc(md)}</div>'
                f'<div class="v2-txt-v">{tv:.0f} · {esc(b)}。{esc(_day_hint(tv))}'
                f'{top}</div></div>')

        return f"""
<section class="v2-sec">
  <div class="v2-sec-h"><h2>年度总览</h2>
    <span class="v2-sec-note">★ {esc(str(year))} 年 · {len(vals)} 个采样点</span></div>
  <p class="v2-prose">{overview}</p>
</section>
<section class="v2-sec">
  <div class="v2-sec-h"><h2>十二个月逐月细述</h2>
    <span class="v2-sec-note">★ ★ 全年最详细的一段</span></div>
  <div class="v2-txt-list">{''.join(rows)}</div>
</section>
<section class="v2-sec">
  <div class="v2-sec-h"><h2>全年采样点</h2>
    <span class="v2-sec-note">★ 每个采样日的分数与强弱方向</span></div>
  <div class="v2-txt-list">{''.join(day_rows)}</div>
</section>"""

    return ""


def _weekday_cn(ds: str) -> str:
    """★ 日期 → 星期几（★ ★ 从日期算，★ ★ 不依赖别的）。"""
    try:
        d = datetime.date.fromisoformat(ds)
    except (TypeError, ValueError):
        return ""
    return "周" + "一二三四五六日"[d.weekday()]


def _day_hint(score: float) -> str:
    """★ 单日的一句建议。"""
    s = float(score)
    if s >= 72:
        return "★ ★ 适合推进重要事项。"
    if s >= 60:
        return "状态不错，按计划走即可。"
    if s >= 50:
        return "平实的一天，★ 做好常规动作。"
    if s >= 42:
        return "偏闷，★ 减少社交与临时决策。"
    return "★ ★ 低沉，★ 宜静不宜动。"


def _trend_text(vals: list[float]) -> str:
    """★ 走势方向的一句话。"""
    if len(vals) < 3:
        return "采样点偏少，★ 趋势仅供参考。"
    head = sum(vals[:len(vals) // 2]) / (len(vals) // 2 or 1)
    tail = sum(vals[len(vals) // 2:]) / (len(vals) - len(vals) // 2 or 1)
    d = tail - head
    if d > 6:
        return "★ ★ 整体是往上走的，★ ★ 后半段明显好于前半段，★ ★ 说明底子在转好。"
    if d > 2:
        return "★ 略微向上，★ 势头在慢慢转好。"
    if d < -6:
        return "★ ★ 整体在往下走，★ ★ 后半段弱于前半段，★ ★ 今年下半年要更保守。"
    if d < -2:
        return "★ 略有回落，★ 后面要提前准备。"
    return "★ 全程基本走平，★ ★ 没有大起大落，★ ★ 这在命理上是好事：★ ★ 说明底子稳。"


def _year_of(daily: list[dict[str, Any]]) -> int:
    for d in daily:
        ds = str(d.get("date") or "")
        if len(ds) >= 4 and ds[:4].isdigit():
            return int(ds[:4])
    return 2026


def _month_of(daily: list[dict[str, Any]]) -> int:
    for d in daily:
        ds = str(d.get("date") or "")
        if len(ds) >= 7 and ds[5:7].isdigit():
            return int(ds[5:7])
    return 12


def _day_scores_text(scores: dict[str, Any]) -> str:
    """★ 某日六维中最强与最弱的两个维度（★ ★ 带分数与一句话）。"""
    if not isinstance(scores, dict) or not scores:
        return ""
    items = []
    for k, v in scores.items():
        try:
            items.append((k, float(v)))
        except (TypeError, ValueError):
            continue
    if not items:
        return ""
    items.sort(key=lambda x: -x[1])
    top = items[0]
    bottom = items[-1]
    parts = []
    parts.append(f'当日最强是 <strong>{esc(_dim_label(top[0]))}</strong>'
                 f'（{top[1]:.0f} 分，{esc(_score_phrase(top[1]))}）')
    if len(items) > 1 and bottom[1] < top[1] - 4:
        parts.append(f'最弱是 <strong>{esc(_dim_label(bottom[0]))}</strong>'
                     f'（{bottom[1]:.0f} 分，{esc(_score_phrase(bottom[1]))}）')
    return "；".join(parts) + "。"


def _month_quarters(daily: list[dict[str, Any]]) -> list[tuple[str, float, float, float]]:
    """★ 把一个月切成四段（★ ★ 上旬/中旬/下旬/月末）。"""
    if not daily:
        return []
    n = len(daily)
    bounds = [(0, max(1, n // 4)),
              (max(1, n // 4), max(2, n // 2)),
              (max(2, n // 2), max(3, 3 * n // 4)),
              (max(3, 3 * n // 4), n)]
    names = ["第一旬", "第二旬", "第三旬", "第四旬"]
    out = []
    for (a, b), name in zip(bounds, names):
        items = daily[a:b]
        if not items:
            continue
        vals = [float(x.get("total") or 0) for x in items]
        out.append((name, sum(vals) / len(vals), max(vals), min(vals)))
    return out


def _next_quarters(cur_m: int) -> list[int]:
    """★ 当前月之后的三个自然月（★ ★ 跨年处理）。"""
    return [((cur_m - 1 + i) % 12) + 1 for i in range(1, 4)]
