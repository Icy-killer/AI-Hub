"""玄学命理 · 新信息架构的渲染层（★ 2026-12-07 · 用户第 6 条）

**新信息架构**（★ 用户原话：「有设置（录入我的八字信息），有日报、周报、
月报、季报、年报，然后有事件推测等等」）::

    玄学命理
    ├─ 设置      录入我的八字信息 → 存盘 → 后续所有报告都用它
    ├─ 日报      今天
    ├─ 周报      本周
    ├─ 月报      本月
    ├─ 季报      本季
    ├─ 年报      今年
    ├─ 事件推测  按日期区间推「哪些时间窗口容易发生什么事」
    ├─ 命盘      大运 / 流年 / 十神 / 用神
    ├─ 课象·牌象（六术占卜）
    └─ 六维运势 / AI 详细解读 / 走势与热力

**设计要点**
  ★ 日/周/月/季/年**共用一套骨架**（`period_report()`），
    差异只在时间窗口 + 指标口径（口径表在 `periods.PERIOD_SPEC`）。
  ★ 每份报告开头都有一句**结论**，然后才是分维度展开 ——
    「一屏只讲一件事」。
  ★ 诚实性：所有结论用「倾向 / 倾向较强 / 需留意」，
    页脚固定挂**传统文化与娱乐参考**的声明；AI 解读明确标「AI 生成」。
"""
from __future__ import annotations

from typing import Any

from . import engine as E
from . import periods as P
from .render import DIM_ADVICE, esc, _fmt_num, _num, _band

# ★ 页面统一的诚实性声明（★ 每份报告、每个页脚都挂一遍）
DISCLAIMER = (
    "八字命理属**传统文化与娱乐参考**，"
    "本站所有结论均为基于传统命理框架的<b>倾向性推测</b>，"
    "不构成对未来的预测，也不构成任何决策依据。"
    "涉及健康、法律、财务的重大决定，请以专业机构的意见为准。"
)


def _period_tabs(current: str, date_str: str, pid: str = "") -> str:
    """五种报告的切换条（★ 共用一套，不写 5 份）。"""
    items = []
    for k in P.PERIOD_ORDER:
        spec = P.period_spec(k)
        on = " on" if k == current else ""
        q = f"?cycle={k}&amp;date={esc(date_str)}"
        if pid:
            q += f"&amp;pid={esc(pid)}"
        items.append(
            f'<a class="ptab{on}" href="{q}" '
            f'aria-current="{"page" if k == current else "false"}">'
            f'{esc(spec["title"])}</a>')
    return ('<nav class="period-tabs" aria-label="报告周期">'
            + "".join(items) + "</nav>")


def _verdict_line(total: float, strongest: str, weakest: str,
                  sv: float, wv: float, action_k: str) -> tuple[str, str]:
    """把分数翻译成一句**定性**结论（★ 不承诺结果）。

    返回 ``(headline, sub)``。
    """
    if total >= 82:
        head = "大吉 · 这一期整体顺畅"
        sub = "各项都在高位，适合把重要事项往前推"
    elif total >= 70:
        head = "小吉 · 这一期主项有托底"
        sub = "推进节奏正常，重要的事可以照计划走"
    elif total >= 58:
        head = "平 · 这一期按计划走就好"
        sub = "没有明显强弱之分，守住节奏比抢时间重要"
    elif total >= 46:
        head = "小滞 · 这一期宜收不宜开"
        sub = "把手上事情收尾，比开新局更划算"
    else:
        head = "滞 · 这一期宜守不宜攻"
        sub = "少决断、多核对，别下重注"
    detail = (f"{strongest} {_fmt_num(sv)} 分相对最强"
              f"（{DIM_ADVICE.get(strongest, ('', '', ''))[0]}），"
              f"{weakest} {_fmt_num(wv)} 分相对偏弱"
              f"（{DIM_ADVICE.get(weakest, ('', '', ''))[2]}）")
    return head, f"{sub}。{detail}"


def _dim_rows(dims: dict[str, Any], focus_dims: list[str]) -> str:
    """六维逐项（★ 一屏只讲一件事 → 按重点排序，重点加标记）。"""
    rows = []
    for i, d in enumerate(focus_dims):
        v = float(dims.get(d) or 0)
        cls, word, _ = _band(E.band_of(v))
        adv = DIM_ADVICE.get(d, ("", "", ""))
        if v >= 70:
            tip = adv[0]
        elif v >= 55:
            tip = adv[1]
        else:
            tip = adv[2]
        mark = '<span class="dim-focus">本期重点</span>' if i < 3 else ""
        bar = min(100, max(0, int(v)))
        rows.append(
            f'<li class="dim-item">'
            f'<div class="dim-top"><span class="dim-name">{esc(d)}</span>'
            f'<span class="dim-score {cls}">{_fmt_num(v)}</span>'
            f'<span class="dim-word">{esc(word)}</span>{mark}</div>'
            f'<div class="dim-bar"><span style="width:{bar}%"></span></div>'
            f'<div class="dim-tip">{esc(tip)}</div>'
            f'</li>')
    return ('<ul class="dim-items">' + "".join(rows) + "</ul>")


def _daily_strip(daily: list[dict[str, Any]], cycle: str) -> str:
    """周期内的每日分数条（★ 日报就是 1 根，周报 7 根……）。"""
    if not daily:
        return ""
    cells = []
    for d in daily:
        t = float(d.get("total") or 0)
        cls, word, _ = _band(E.band_of(t))
        ds = str(d.get("date") or "")
        mm = ds[5:] if len(ds) >= 10 else ds
        cells.append(
            f'<li class="dcell"><span class="dv {cls}">{_fmt_num(t, 0)}</span>'
            f'<span class="dk">{esc(mm)}</span>'
            f'<span class="dw">{esc(word)}</span></li>')
    return '<ul class="daily-strip">' + "".join(cells) + "</ul>"


def period_report(reading: dict[str, Any], profile: dict[str, Any],
                  cycle: str, date_str: str,
                  pid: str = "",
                  bazi: dict[str, Any] | None = None) -> str:
    """★ **五种报告共用的渲染骨架**。

    参数：
      reading : ``compute_reading()`` 的结果（引擎已算好分数）
      profile : 命主档案（**设置页录入的那份**）
      cycle   : day / week / month / quarter / year
      bazi    : 命盘档案（★ 事件推测要靠它的大运/流年/十神）
    """
    from . import charts as C

    spec = P.period_spec(cycle)
    s = P.summarize_period(reading, cycle, profile)

    if not reading or not s["dims"]:
        return (_period_tabs(cycle, date_str, pid)
                + '<div class="glass card"><div class="empty">'
                '<div class="empty-title">这一期还没有推演结果</div>'
                '<div class="empty-desc">通常是命主档案缺少生辰信息。'
                '先到「设置」录入生辰，保存后所有报告都会自动重算。</div>'
                '<div class="empty-actions">'
                '<button onclick="location.href=\'/settings\'">去录入生辰</button>'
                '</div></div></div>')

    total = s["total"]
    cls, word, _ = _band(E.band_of(total))
    head, sub = _verdict_line(total, s["strongest"], s["weakest"],
                               float(s["dims"].get(s["strongest"]) or 0),
                               float(s["dims"].get(s["weakest"]) or 0),
                               spec["action_k"])

    cal = reading.get("calendar", {}) or {}
    bf = reading.get("bazi_flow", {}) or {}
    cur_dy = bf.get("当前大运") or {}
    ln = bf.get("流年") or {}

    chips = [
        f'<span class="pill ink">{esc(cal.get("干支年") or "")}年</span>',
        f'<span class="pill ink">大运 {esc(cur_dy.get("ganzhi") or "未起运")}</span>',
        f'<span class="pill">流年 {esc(ln.get("ganzhi") or "—")} · '
        f'{esc(ln.get("shishen") or "—")}</span>',
        f'<span class="pill">{esc(s["sample_note"])}</span>',
    ]

    # ---- 结论 hero（★ 一屏先给结论） ----
    hero = f"""
<div class="hero period-hero">
  <div class="period-head">
    <div class="eyebrow">{esc(spec["title"])} · {esc(s["period_label"] or date_str)}
      · {esc(s["profile_name"])} · {esc(s["granularity"])}</div>
    <div class="verdict">{esc(head)}</div>
    <p class="verdict-sub">{esc(sub)}</p>
    <div class="hero-chips">{"".join(chips)}</div>
  </div>
  <div class="hero-right">
    {C.score_gauge(total, E.band_of(total), "综合分")}
    <div class="tiny">口径：{esc(s["sample_note"])}</div>
  </div>
</div>"""

    # ---- 六维（★ 按本期重点排序） ----
    dims_block = f"""
<div class="glass card">
  <div class="card-h"><h2>六维运势</h2>
    <span class="tag">{esc(s["sample_note"])}</span></div>
  <div class="card-b">
    {_dim_rows(s["dims"], s["focus_dims"])}
  </div>
</div>"""

    # ---- 周期内每日/每周分值（★ 日报就是当天一根） ----
    strip_block = ""
    if cycle != "day" and s["daily"]:
        strip_block = f"""
<div class="glass card">
  <div class="card-h"><h2>{esc(spec["scope"])}分值</h2>
    <span class="tag">{len(s["daily"])} 个采样点</span></div>
  <div class="card-b">{_daily_strip(s["daily"], cycle)}</div>
</div>"""

    # ---- 事件窗口（★ 本期内的「需要注意的时间点」） ----
    event_block = ""
    bz = bazi or {}
    if not bz.get("pillars"):
        # 退路：从 reading 的 bazi_flow 里凑出四柱（★ 至少能算出月十神）
        bf0 = reading.get("bazi_flow", {}) or {}
        bz = {"pillars": bf0.get("本命四柱", {}) or {},
              "dayun": bf0.get("大运", {}) or {}}
    if bz.get("pillars"):
        try:
            evs = P.predict_events(profile, bz,
                                   s["period_start"] or date_str,
                                   s["period_end"] or date_str, max_items=4)
        except Exception as e:      # noqa: BLE001
            import traceback
            traceback.print_exc()
            evs = []
    if evs:
        items = "".join(
            f'<li class="ev-item"><div class="ev-top">'
            f'<span class="ev-win">{esc(e["window"])}</span>'
            f'<span class="ev-tone">{esc(e["tone"])}</span></div>'
            f'<div class="ev-title">{esc(e["title"])}</div>'
            f'<div class="ev-detail">{esc(e["detail"])}</div>'
            f'<div class="ev-basis">依据：{esc("；".join(e["basis"]))}</div>'
            f'</li>' for e in evs)
        event_block = f"""
<div class="glass card">
  <div class="card-h"><h2>本期需要注意的时间点</h2>
    <span class="tag">倾向性推测 · 每条附依据</span></div>
  <div class="card-b"><ul class="ev-list">{items}</ul></div>
</div>"""

    # ---- AI 解读（★ 明确标「AI 生成」） ----
    interp = reading.get("interpretation") or ""
    interp_key = reading.get("interp_key") or ""
    interp_block = ""
    if interp:
        interp_block = (f'<div class="glass card"><div class="card-h">'
                        f'<h2>AI 详细解读</h2>'
                        f'<span class="tag">AI 生成 · 仅供参考</span></div>'
                        f'<div class="card-b"><div class="interp-body">'
                        f'{esc(interp)}</div></div></div>')
    elif interp_key:
        interp_block = (f'<div class="glass card"><div class="card-h">'
                        f'<h2>AI 详细解读</h2>'
                        f'<span class="tag">AI 生成 · 生成中</span></div>'
                        f'<div class="card-b">'
                        f'<div class="interp pending" data-key="{esc(interp_key)}" '
                        f'data-url="/api/interpretation" data-label="AI 详细解读">'
                        f'<div class="interp-loading">正在生成…</div></div>'
                        f'</div></div>')

    # ---- 免责声明（★ 固定挂） ----
    disclaimer = f"""
<div class="disclaimer" role="note">
  <div class="disc-title">关于本报告</div>
  <div class="disc-body">{DISCLAIMER}</div>
</div>"""

    nav = ('<div class="sec-nav" role="navigation" aria-label="报告内导航">'
           f'<a class="sec-nav-i" href="#rp-conclusion">结论</a>'
           f'<a class="sec-nav-i" href="#rp-dims">六维</a>'
           f'<a class="sec-nav-i" href="#rp-strip">分值</a>'
           f'<a class="sec-nav-i" href="#rp-events">时间点</a>'
           f'<a class="sec-nav-i" href="#rp-interp">AI 解读</a>'
           '</div>')

    return f"""
{_period_tabs(cycle, date_str, pid)}
{nav}
<div class="section" id="rp-conclusion">{hero}</div>
<div class="section" id="rp-dims">{dims_block}</div>
<div class="section" id="rp-strip">{strip_block}</div>
<div class="section" id="rp-events">{event_block}</div>
<div class="section" id="rp-interp">{interp_block}</div>
{disclaimer}
"""


# ─────────────────────────────────────────────────────────────────────
# 设置页：★ 录入八字信息 → 存盘 → 后续所有报告都用它
# ─────────────────────────────────────────────────────────────────────

def settings_view(profile: dict[str, Any], bazi: dict[str, Any] | None,
                  profiles: list[dict[str, Any]] | None = None,
                  recompute: dict[str, Any] | None = None,
                  new_profile: bool = False,
                  saved: bool = False) -> str:
    """★ 「设置」页 —— 录入我的八字信息。

    ★ 必须真能用：表单 POST 到 ``/api/profile`` → 落 ``hub.db``
      的 ``fortune_profiles`` + ``fortune_bazi`` 两张表 →
      之后所有报告都读它。
    """
    profiles = profiles or []
    profile = profile or {}

    # ---- 命主切换 ----
    chips = []
    for p in profiles:
        on = " on" if (not new_profile and profile
                      and p.get("id") == profile.get("id")) else ""
        star = "（默认）" if p.get("is_default") else ""
        chips.append(f'<a class="chip{on}" href="/settings?pid={p.get("id")}">'
                     f'{esc(p.get("name"))}{esc(star)}</a>')
    chips.append('<a class="chip new" href="/settings?new=1">＋ 新建命主</a>')
    switcher = f'<div class="chips set-chips">{"".join(chips)}</div>'

    if not profile and not new_profile:
        return switcher + f"""
<div class="glass card set-card">
  <div class="empty">
    <div class="empty-title">还没有录入八字信息</div>
    <div class="empty-desc">
      录一次生辰，之后的<b>日报 / 周报 / 月报 / 季报 / 年报</b>、
      <b>事件推测</b>、<b>命盘</b>都会自动按这份档案推算。<br>
      需要：阳历出生年月日、出生时辰、性别、出生地（用于真太阳时校正）。
    </div>
    <div class="empty-actions">
      <button onclick="location.href='/settings?new=1'">现在录入</button>
    </div>
  </div>
</div>
{_disclaimer_block()}"""

    pillars = (bazi or {}).get("pillars", {}) or {}
    pid = profile.get("id") or 0
    this_year = 2026

    # ---- 已录入信息的回显 ----
    summary = ""
    if pillars:
        rows = []
        for k, label in (("year", "年柱"), ("month", "月柱"),
                         ("day", "日柱"), ("hour", "时柱")):
            v = pillars.get(k) or ""
            if not v:
                continue
            rows.append(
                f'<div class="pillar"><div class="pos">{esc(label)}</div>'
                f'<div class="gz"><span class="g">{esc(v[0])}</span>'
                f'{esc(v[1:])}</div>'
                f'<div class="wx">{esc(E.GAN_WX.get(v[0], ""))} · '
                f'{esc(E.ZHI_WX.get(v[1:], ""))}</div></div>')
        summary = f"""
<div class="glass card set-card">
  <div class="card-h"><h2>当前命盘</h2>
    <span class="tag">{esc(profile.get("name") or "命主")} · 已存盘</span></div>
  <div class="card-b">
    <div class="grid cols4" style="gap:10px">{"".join(rows)}</div>
    <div class="set-facts">
      <span class="pill good">喜 {esc((profile.get("xi") or "—").replace(",", "、"))}</span>
      <span class="pill bad">忌 {esc((profile.get("ji") or "—").replace(",", "、"))}</span>
      <span class="pill">日主 {esc(profile.get("day_master") or "—")}</span>
      <span class="pill">{esc(profile.get("strength") or "旺衰待定")}</span>
    </div>
    <div class="set-actions">
      <a class="btn" href="/bazi">查看完整命盘</a>
      <a class="btn ghost" href="/settings?new=1">录入另一位命主</a>
    </div>
  </div>
</div>"""

    saved_banner = ('<div class="banner ok" role="status">'
                    '已保存并重算：四柱、大运、流年已更新，'
                    '所有报告都会用这份档案。</div>') if saved else ""

    # ---- 录入表单 ----
    gender = profile.get("gender") or "男"
    form = f"""
<div class="glass card set-card">
  <div class="card-h"><h2>录入八字信息</h2>
    <span class="tag">{'新建命主' if new_profile else '编辑当前命主'}</span></div>
  <div class="card-b">
    {saved_banner}
    <form class="formbox set-form" method="post" action="/api/profile">
      <input type="hidden" name="id" value="{esc(pid)}">
      <div class="form-grid">
        <label class="fld">
          <span class="fk">姓名 / 称呼</span>
          <input class="inp" name="name" value="{esc(profile.get('name') or '')}"
                 placeholder="如 贾虎" maxlength="24" required>
        </label>
        <label class="fld">
          <span class="fk">性别</span>
          <select class="inp" name="gender">
            <option value="男"{' selected' if gender == '男' else ''}>男</option>
            <option value="女"{' selected' if gender == '女' else ''}>女</option>
          </select>
        </label>
        <label class="fld">
          <span class="fk">阳历出生日期</span>
          <input class="inp" type="date" name="birth_date"
                 value="{esc(profile.get('birth_date') or '')}" required>
        </label>
        <label class="fld">
          <span class="fk">出生时辰</span>
          <select class="inp" name="birth_time">
            {_shichen_options(profile.get('birth_time') or '')}
          </select>
        </label>
        <label class="fld">
          <span class="fk">出生地（用于真太阳时）</span>
          <input class="inp" name="birth_place"
                 value="{esc(profile.get('birth_place') or '')}"
                 placeholder="如 广东 佛山" maxlength="48">
        </label>
        <label class="fld">
          <span class="fk">备注</span>
          <input class="inp" name="note" value="{esc(profile.get('note') or '')}"
                 placeholder="可留空" maxlength="120">
        </label>
      </div>
      <div class="fld fld-check">
        <label class="chk">
          <input type="checkbox" name="true_solar" value="1"
                 {'checked' if profile.get('true_solar') in (1, '1', True, 'true') else ''}>
          <span>按出生地做真太阳时校正（推荐，影响时柱）</span>
        </label>
      </div>
      <div class="save-row">
        <button type="submit" class="btn" id="save">保存并重算八字</button>
        <span class="hint">保存后会立即推算四柱、十神、五行、大运与流年，
          并覆盖所有周期报告。</span>
      </div>
    </form>
  </div>
</div>"""

    return switcher + summary + form + _disclaimer_block()


def _shichen_options(cur: str) -> str:
    """十二时辰下拉（★ 时辰直接决定时柱）。"""
    names = ["23:00-00:59 子", "01:00-02:59 丑", "03:00-04:59 寅",
             "05:00-06:59 卯", "07:00-08:59 辰", "09:00-10:59 巳",
             "11:00-12:59 午", "13:00-14:59 未", "15:00-16:59 申",
             "17:00-18:59 酉", "19:00-20:59 戌", "21:00-22:59 亥"]
    out = []
    for n in names:
        hh = n[:5]
        sel = " selected" if cur[:5] == hh else ""
        out.append(f'<option value="{hh}"{sel}>{esc(n)}</option>')
    return "".join(out)


def _disclaimer_block() -> str:
    return f"""
<div class="disclaimer" role="note">
  <div class="disc-title">关于本站内容</div>
  <div class="disc-body">{DISCLAIMER}</div>
</div>"""


# ─────────────────────────────────────────────────────────────────────
# 事件推测页
# ─────────────────────────────────────────────────────────────────────

def events_view(profile: dict[str, Any], bazi: dict[str, Any] | None,
                start_date: str, end_date: str,
                items: list[dict[str, Any]] | None = None) -> str:
    """★ 「事件推测」页 —— 给定日期区间，推「哪些时间窗口容易发生什么事」。

    ★ 每条给**依据**：哪个宫、哪个十神、哪段大运、哪个流年。
    """
    items = items or []
    bazi = bazi or {}

    if items:
        rows = []
        for e in items:
            basis = "".join(f'<li>{esc(b)}</li>' for b in e.get("basis", []))
            rows.append(
                f'<li class="ev-item ev-card">'
                f'<div class="ev-top">'
                f'<span class="ev-win">{esc(e.get("window", ""))}</span>'
                f'<span class="ev-tone">{esc(e.get("tone", ""))}</span>'
                f'<span class="ev-score">{_fmt_num(e.get("score", 0), 0)}</span>'
                f'</div>'
                f'<div class="ev-title">{esc(e.get("title", ""))}</div>'
                f'<div class="ev-detail">{esc(e.get("detail", ""))}</div>'
                f'<div class="ev-basis"><span class="ev-basis-k">依据</span>'
                f'<ul>{basis}</ul></div>'
                f'</li>')
        body = '<ul class="ev-list ev-list-full">' + "".join(rows) + "</ul>"
    else:
        body = ('<div class="empty"><div class="empty-title">'
                '这个区间没有可推的窗口</div>'
                '<div class="empty-desc">先到「设置」录入生辰，'
                '再回来按日期区间推事件窗口。</div>'
                '<div class="empty-actions">'
                '<button onclick="location.href=\'/settings\'">去录入生辰</button>'
                '</div></div>')

    pillars = bazi.get("pillars", {}) or {}
    dm = profile.get("day_master") or ""
    chips = []
    if pillars:
        chips.append(f'<span class="pill ink">日主 {esc(dm or "—")}</span>')
        chips.append(f'<span class="pill">{esc(profile.get("strength") or "旺衰待定")}</span>')
        chips.append(f'<span class="pill">喜 {esc((profile.get("xi") or "—").replace(",", "、"))}</span>')

    return f"""
<div class="glass card">
  <div class="card-h"><h2>事件推测</h2>
    <span class="tag">倾向性推测 · 每条附依据</span></div>
  <div class="card-b">
    <p class="ev-intro">
      下面按你给的日期区间，从<b>大运底色</b>、<b>流年主题</b>、
      <b>月令十神</b>与<b>宫位</b>四个角度，推算「哪些时间窗口
      更容易遇到某一类事」。<br>
      ★ 这是基于传统命理框架的<b>倾向性推测</b>，不是预测；
      每一条都列了依据，请自行判断是否对应。
    </p>
    <form class="ev-form" method="get" action="/events">
      <label class="fld">
        <span class="fk">起始日期</span>
        <input class="inp" type="date" name="start" value="{esc(start_date)}">
      </label>
      <label class="fld">
        <span class="fk">结束日期</span>
        <input class="inp" type="date" name="end" value="{esc(end_date)}">
      </label>
      <div class="fld">
        <span class="fk">&nbsp;</span>
        <button class="btn" type="submit">推算这个区间</button>
      </div>
    </form>
    <div class="set-facts">{"".join(chips)}</div>
  </div>
</div>

<div class="glass card">
  <div class="card-h"><h2>推算结果</h2>
    <span class="tag">{esc(start_date)} ~ {esc(end_date)}</span></div>
  <div class="card-b">{body}</div>
</div>
{_disclaimer_block()}"""
