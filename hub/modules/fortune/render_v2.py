"""★ 玄学命理 V2.0 UI（★ 2026-12-07）。

★★ 用户诉求（★ ★ 原文）
----------------------
★ 「玄学命理还是不行，★ ★ 这样，★ ★ **你保留当前的内容，★ 从头到尾设计 V2.0 的 UI**，
★ ★ 要求标签页（★ 日报、周报、月报、季报、年报、问事、测运、录八字★）
★ ★ **在左侧从上到下**，★ ★ **然后点击标签页后右侧显示内容**，
★ ★ **各个报表的内容要丰富，★ 图表详细，★ 设计感高端**」

★★ 设计决策
------------
★ 1. ★ **保留 V1.0 不动**（★ backup 在 ``fortune.bak-1207-1557``）★★
★    ★ ⇒ ★ V2.0 是**新的一套**，★ ★ 挂在 ``/v2`` 路径下
★ 2. ★ **单页应用**（★ ★ 一个入口 + 左侧竖排标签 + 右侧内容区）
★    ★ ⇒ ★ 标签切换走 AJAX 局部渲染，★ ★ **不整页刷新**
★ 3. ★ **左侧 8 个标签**（★ ★ 严格按用户给的顺序）：
★    ★ 日报 → 周报 → 月报 → 季报 → 年报 → 问事 → 测运 → 录八字
★ 4. ★ **报表内容要丰富**（★ ★ 复用现有 ``render_period.period_report`` 的数据骨架，
★    ★ ★ 但**换一套更强的布局**，★ ★ 加更多图表）
★ 5. ★ **设计感高端**：★ ★ 素白扁平 + 精确排版 + 克制配色，★ ★ **无拟物/光晕/渐变/重投影**

★★ 设计铁律（★ ★ 全项目通用，★ ★ 不许破）
------------------------------------
★   - ★ 纯扁平 + 素白，★ ★ iPhone 6S 风格
★   - ★ **无拟物 / 无光晕 / 无渐变 / 无重投影 / 无毛玻璃**
★   - ★ **零 emoji**（★ ★ 用 SVG 图标或纯文字）
★   - ★ 正文 ≥ 14px，★ ★ 辅助文字 ≥ 12px
★   - ★ 文字对比度 ≥ 4.5:1，★ ★ 大字 ≥ 3:1
★   - ★ 配色跟随共享层 ``--ui-*`` 令牌，★ ★ 明暗自动切换
"""
from __future__ import annotations

from typing import Any

from . import charts as C
from . import engine as E
from . import periods as P
from . import render_period as RP
from . import render_v2_report as R2R
from . import store
from .render import esc

# ══════════════════════════════════════════════════════════════════════
#  左侧标签（★ ★ 严格按用户给的顺序）
# ══════════════════════════════════════════════════════════════════════

  # ★ ★ ★ 2026-12-08：★ ★ 「测运」并入「问事」（★ ★ 用户：★ ★ 「测运和问事是一个事情」）★★ ★ ★
  # ★ ★ ★ ⇒ ★ 标签从 8 个减到 **7 个** ★ ★ ★
  # ★ ★ ★ ★ 问事页现在**自带起卦方式选择**（★ ★ 默认不占卜）★★ ★ ★
TABS: list[dict[str, str]] = [
    {"key": "day", "label": "日报", "hint": "今日运势", "icon": "sun"},
    {"key": "week", "label": "周报", "hint": "本周七天", "icon": "calendar"},
    {"key": "month", "label": "月报", "hint": "本月节奏", "icon": "grid4"},
    {"key": "quarter", "label": "季报", "hint": "三个月势", "icon": "layers"},
    {"key": "year", "label": "年报", "hint": "年度总览", "icon": "compass"},
    {"key": "consult", "label": "问事", "hint": "提问 · 可起卦 · AI 详解", "icon": "chat"},
    {"key": "bazi", "label": "录八字", "hint": "生辰命盘", "icon": "notebook"},
]

TAB_KEYS = [t["key"] for t in TABS]


# ══════════════════════════════════════════════════════════════════════
#  工具
# ══════════════════════════════════════════════════════════════════════

def _num(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default








# ══════════════════════════════════════════════════════════════════════
#  外壳（★ ★ 左侧竖排标签 + 右侧内容区）
# ══════════════════════════════════════════════════════════════════════

def shell(active: str, content: str, profile_name: str = "",
          date_str: str = "") -> str:
    """V2.0 的整页外壳。"""
    active = active if active in TAB_KEYS else "day"

    nav_items = []
    for t in TABS:
        on = " is-on" if t["key"] == active else ""
        nav_items.append(
            f'<button class="v2-tab{on}" data-tab="{t["key"]}" '
            f'role="tab" aria-selected="{"true" if on else "false"}">'
            f'<span class="v2-tab-ico" data-ico="{t["icon"]}"></span>'
            f'<span class="v2-tab-txt">'
            f'<span class="v2-tab-label">{t["label"]}</span>'
            f'<span class="v2-tab-hint">{t["hint"]}</span>'
            f'</span>'
            f'</button>')

    return f"""<!doctype html>
<html lang="zh-CN" data-module="fortune" data-theme="light" data-v2="1">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>玄学命理 V2 · 贾虎 AI 工作台</title>
<link rel="stylesheet" href="/v5-tokens.css?v=77">
<link rel="stylesheet" href="/v5-themes.css?v=77">
<link rel="stylesheet" href="/v5-core.css?v=77">
<link rel="stylesheet" href="/v5-flat.css?v=77">
<link rel="stylesheet" href="/v5-motion.css?v=77">
<link rel="stylesheet" href="/v5-icons.js?v=15">
<link rel="stylesheet" href="/fortune.css?v=27">
<link rel="stylesheet" href="/fortune-v2.css?v=1">
</head>
<body class="v5-on v5-paper v2-body">
<div class="v2-shell">

  <!-- ═══ 左侧：竖排标签 ═══ -->
  <aside class="v2-side">
    <div class="v2-brand">
      <div class="v2-brand-mark">玄</div>
      <div class="v2-brand-txt">
        <div class="v2-brand-title">玄学命理</div>
        <div class="v2-brand-sub">贾虎 AI 工作台</div>
      </div>
    </div>

    <nav class="v2-nav" role="tablist" aria-label="命理功能">
      {"".join(nav_items)}
    </nav>

    <div class="v2-side-foot">
      <div class="v2-foot-row">
        <span class="v2-foot-k">命主</span>
        <span class="v2-foot-v">{esc(profile_name or "未录入")}</span>
      </div>
      <div class="v2-foot-row">
        <span class="v2-foot-k">基准日</span>
        <span class="v2-foot-v">{esc(date_str)}</span>
      </div>
      <a class="v2-foot-link" href="/v2">V2.0 界面</a>
      <a class="v2-foot-link" href="/">V1.0 经典版</a>
      <a class="v2-foot-link" href="/">返回工作台</a>
    </div>
  </aside>

  <!-- ═══ 右侧：内容区 ═══ -->
  <main class="v2-main" id="v2Main" role="tabpanel">
    <div class="v2-loading" id="v2Loading"><span class="v2-spin"></span>载入中</div>
    <div class="v2-content" id="v2Content">{content}</div>
  </main>

</div>

<script src="/v5-icons.js?v=77"></script>
<script src="/v5-theme.js?v=9"></script>
<script src="/v5-particles.js?v=1"></script>
<!-- ★ ★ V1.0 内容的交互脚本（★ ★ 内容保留，★ ★ 交互也要跟上）
     ★ v5-consult.js  ★ ★ 问诊的提问/流式解读
     ★ v5-ai.js        ★ ★ AI 解读面板
     ★ v5-motion.js    ★ ★ 动效层 -->
<script src="/v5-ai.js?v=1"></script>
<script src="/v5-consult.js?v=5"></script>
<script src="/v5-motion.js?v=1"></script>
<script src="/v5-motion-boot.js?v=1"></script>
<script>
/* ★ ★ V2.0 站点根（★ ★ 让 V1.0 内容块的跳转留在 V2，★ ★ 不跳回 V1.0） */
window.__FORTUNE_BASE__ = '/v2';

/* ---------- 标签切换（★ ★ 局部渲染，★ ★ 不整页刷新） ---------- */
const V2 = {{ tabs: {TAB_KEYS!r}, active: {active!r} }};

function v2Icon(box) {{
  if (!box || !box.getAttribute) return;
  const key = box.getAttribute('data-ico') || 'dot';
  const svg = window.iconSvg ? window.iconSvg(key, 16) : '';
  if (svg) box.innerHTML = svg;
}}

/* ★ 把容器里的内联 <script> 重新执行一遍
   ★ （innerHTML 注入的 script 不会执行，★ ★ 必须换成新节点） */
function v2RunScripts(scope) {{
  const list = scope.querySelectorAll('script');
  for (let i = 0; i < list.length; i++) {{
    const old = list[i];
    if (old.src) continue;                 // ★ 外部脚本已在 head 里加载过
    const s = document.createElement('script');
    s.textContent = old.textContent;
    old.parentNode.replaceChild(s, old);
  }}
}}

function v2Go(key, push) {{
  if (!V2.tabs.includes(key)) return;
  V2.active = key;
  // ★ 标签态
  document.querySelectorAll('.v2-tab').forEach(b => {{
    const on = b.dataset.tab === key;
    b.classList.toggle('is-on', on);
    b.setAttribute('aria-selected', on ? 'true' : 'false');
  }});
  const main = document.getElementById('v2Main');
  const loading = document.getElementById('v2Loading');
  main.setAttribute('aria-busy', 'true');
  loading.classList.add('is-on');
  const url = '/v2/api/pane?key=' + encodeURIComponent(key);
  fetch(url, {{headers: {{'Accept': 'text/html'}}}})
    .then(r => r.text())
    .then(html => {{
      const box = document.getElementById('v2Content');
      box.innerHTML = html;
      // ★★★ 2026-12-07：★ ★ **重执行内联脚本**（★ ★ innerHTML 不会执行 script）
      //   ★ V1.0 的内容块（★ 测运表单 / 录八字 / 问诊）★ ★ 交互都在内联 script 里
      v2RunScripts(box);
      // ★ ★ ★ 2026-12-08 修：★ ★ ★ 问事页的 JS 初始化 ★ ★ ★
      // ★ ★ ★ v5-consult.js 靠 ``fortune:view-loaded`` 事件绑定，★ ★ ★
      // ★ ★ ★ 而且它找的是 ``#root``（★ ★ V1 的页面骨架）★★ ★ ★
      // ★ ★ ★ ⇒ ★ V2 的 ``#v2Content`` 里它**绑不上**，★ ★ ★
      // ★ ★ ★ ⇒ ★ 点「发送」没反应，★ ★ ★ 页面一直显示「等待 10~60 秒」★★ ★ ★
      // ★ ★ ★ ⇒ ★ 这里在注入后**手动触发初始化** ★ ★ ★
      if (key === 'consult') {{
        try {{
          if (box.querySelector('#fc-question')) {{
            box.dispatchEvent(new CustomEvent('fortune:view-loaded',
              {{ detail: {{ view: 'consult' }}, bubbles: true }}));
          }}
        }} catch (e) {{ console.warn('[v2] 问事初始化失败', e); }}
      }}
      if (push) history.pushState({{v2key: key}}, '', '/v2/' + key);
      window.scrollTo({{top: 0, behavior: 'instant'}});
    }})
    .catch(e => {{
      document.getElementById('v2Content').innerHTML =
        '<div class="v2-err">载入失败：' + String(e && e.message || e) + '</div>';
    }})
    .finally(() => {{
      loading.classList.remove('is-on');
      main.removeAttribute('aria-busy');
    }});
}}

document.addEventListener('DOMContentLoaded', () => {{
  document.querySelectorAll('.v2-tab').forEach(b => {{
    b.addEventListener('click', () => v2Go(b.dataset.tab, true));
  }});
  document.querySelectorAll('[data-ico]').forEach(el => v2Icon(el));
  // ★ 首次进入某个标签时，★ V1.0 内容块里的内联脚本要执行
  v2RunScripts(document.getElementById('v2Content'));
  window.addEventListener('popstate', ev => {{
    const k = (ev.state && ev.state.v2key) || V2.active;
    v2Go(k, false);
  }});
}});
</script>
</body>
</html>"""


# ══════════════════════════════════════════════════════════════════════
#  报表主体（★ ★ 日/周/月/季/年 共用骨架，★ ★ 按周期给不同图表）
# ══════════════════════════════════════════════════════════════════════

def period_body(reading: dict[str, Any], profile: dict[str, Any],
                cycle: str, date_str: str,
                pid: str = "",
                bazi: dict[str, Any] | None = None) -> str:
    """★ ★ 五种周期报告（★ ★ 实现见 render_v2_report.py，★ ★ 文字为主、图表为辅）。"""
    return R2R.period_body(reading, profile, cycle, date_str,
                           pid=pid, bazi=bazi)




# ══════════════════════════════════════════════════════════════════════
#  录八字（★ ★ 复用 V1.0 的 bazi_view，★ ★ 内容一点不丢）
# ══════════════════════════════════════════════════════════════════════

def bazi_body(profile: dict[str, Any], bazi: dict[str, Any] | None,
              date_str: str = "") -> str:
    """「录八字」标签页。"""
    from . import render as R

    profiles = store.list_profiles() if _has_store() else []
    inner = R.bazi_view(profile or {}, bazi, profiles=profiles)
    return f"""
<section class="v2-sec v2-v1wrap">
  <div class="v2-sec-h"><h2>生辰命盘</h2>
    <span class="v2-sec-note">录入阳历年月日时与出生地，★ 自动推算四柱、十神、五行与大运</span></div>
  {inner}
</section>"""


# ══════════════════════════════════════════════════════════════════════
#  测运（★ ★ 复用 V1.0 的 divine_view，★ ★ 内容一点不丢）
# ══════════════════════════════════════════════════════════════════════

def divine_body(date_str: str = "",
                results: list[dict[str, Any]] | None = None,
                system: str = "bagua", question: str = "",
                numbers: str = "", spread: str = "three",
                method: str = "time") -> str:
    """「测运」标签页。"""
    from . import divinations as D
    from . import render as R

    results = results or []
    inner = R.divine_view(results, system, question, date_str,
                          numbers, spread, method)

    # ---- 六术对照表（★ ★ 让人知道每种方法算什么、怎么算）----
    sys_rows = []
    for k, meta in D.SYSTEMS.items():
        on = " is-on" if k == system else ""
        sys_rows.append(
            f'<tr class="v2-sys-row{on}">'
            f'<td class="v2-td-name">{esc(meta.get("cn") or k)}</td>'
            f'<td class="v2-td-note">{esc(meta.get("desc") or "")}</td>'
            f'<td><span class="v2-tag-mini">{"当前" if on else ""}</span></td>'
            f'</tr>')

    # ---- 塔罗牌阵结构（★ ★ 牌阵位次一览）----
    spread_rows = []
    for k, v in D.TAROT_SPREADS.items():
        on = " is-on" if k == spread else ""
        pos = v.get("positions") or []
        chips = "".join(f'<span class="v2-chip v2-chip-quiet">{esc(x)}</span>'
                        for x in pos[:10])
        spread_rows.append(
            f'<div class="v2-spread{on}">'
            f'<div class="v2-spread-h">'
            f'<span class="v2-spread-name">{esc(v.get("name") or k)}</span>'
            f'<span class="v2-spread-n">{v.get("count", len(pos))} 张</span>'
            f'</div>'
            f'<div class="v2-spread-pos">{chips}</div>'
            f'</div>')

    # ---- 卦象结构示意（★ ★ 画出六爻与动爻）----
    hex_block = ""
    if results:
        r0 = results[0] if isinstance(results[0], dict) else {}
        bagua = str(r0.get("本卦") or r0.get("bagua") or "")
        low = str(r0.get("下卦") or r0.get("lower") or "")
        changed = str(r0.get("变卦") or r0.get("changed") or "")
        moving = r0.get("动爻") or r0.get("moving") or 0
        try:
            moving = int(moving)
        except (TypeError, ValueError):
            moving = 0
        if bagua or low:
            try:
                hex_block = f"""
<section class="v2-sec">
  <div class="v2-sec-h"><h2>卦象结构</h2>
    <span class="v2-sec-note">本卦、动爻与变卦</span></div>
  <div class="v2-chart-1">{C.hexagram(bagua, low=low, moving=moving, changed=changed)}</div>
</section>"""
            except Exception:      # noqa: BLE001
                hex_block = ""

    guide = f"""
<section class="v2-sec">
  <div class="v2-sec-h"><h2>六术对照</h2>
    <span class="v2-sec-note">同一件事可以用不同术数交叉验证</span></div>
  <div class="v2-table-wrap">
    <table class="v2-table">
      <thead><tr><th>术数</th><th>算什么</th><th></th></tr></thead>
      <tbody>{''.join(sys_rows)}</tbody>
    </table>
  </div>
</section>

<section class="v2-sec">
  <div class="v2-sec-h"><h2>塔罗牌阵</h2>
    <span class="v2-sec-note">选中的牌阵会决定抽牌张数与位次含义</span></div>
  <div class="v2-spread-grid">{''.join(spread_rows)}</div>
</section>"""

    return f"""
<section class="v2-sec v2-v1wrap">
  <div class="v2-sec-h"><h2>起卦占测</h2>
    <span class="v2-sec-note">八卦 / 六爻 / 塔罗，★ 起卦与展示分离，★ 刷新不会重复起卦</span></div>
  {inner}
</section>
{hex_block}
{guide}"""


# ══════════════════════════════════════════════════════════════════════
#  问事（★ ★ 复用 V1.0 的 consult_view，★ ★ 内容一点不丢）
# ══════════════════════════════════════════════════════════════════════

def consult_body(profile: dict[str, Any],
                 reading: dict[str, Any] | None = None,
                 date_str: str = "",
                 bazi: dict[str, Any] | None = None,
    records: list[dict[str, Any]] | None = None,
    system: str = "none",
    cast_results: list[dict[str, Any]] | None = None,
    question: str = "") -> str:
    """★ ★ 「问事」标签页（★ ★ 2026-12-08：★ ★ 起卦已并入这里）★ ★

    ★ ★ ★ 用户原话：★ ★ 「测运和问事是一个事情，★ ★ 就是我问问题，★ ★
    ★ ★ ★ ★ 给一些信息，★ ★ ★ 然后算一算」★ ★ ★
    ★ ★ ★ ⇒ ★ 这里是**唯一入口**：★ ★ ★
    ★ ★ ★   提问 → （可选）起卦 → AI 解读 ★ ★ ★
    """
    from . import render as R
    from . import divinations as D

    profiles = store.list_profiles() if _has_store() else []
    inner = R.consult_view(profile or {}, bazi, profiles=profiles,
                           records=records or [])

    # ---- ★ ★ 起卦方式选择器（★ ★ 2026-12-08 新增）★ ★ ----
    # ★ ★ ★ 默认「不占卜」→ ★ ★ 只按命盘与流年算 ★ ★ ★
    # ★ ★ ★ 选了才起卦，★ ★ ★ 卦象作为**补充信息**喂给 AI ★ ★ ★
    _SYS_ORDER = ["none", "bagua", "yijing", "liuren", "meihua", "tarot"]
    opts = []
    for k in _SYS_ORDER:
        if k == "none":
            label = "不占卜"
            hint = "只按命盘、大运与流年算"
        else:
            meta = D.SYSTEMS.get(k) or {}
            label = str(meta.get("cn") or k)
            hint = str(meta.get("desc") or "")
        on = " is-on" if k == (system or "none") else ""
        opts.append(
            f'<button type="button" class="v2-sys-pick{on}" '
            f'data-v2-sys="{esc(k)}" title="{esc(hint)}">'
            f'<span class="v2-sys-pick-t">{esc(label)}</span>'
            f'<span class="v2-sys-pick-d">{esc(hint[:16])}</span>'
            f'</button>')
    sys_picker = (
        '<div class="v2-sys-picker" data-v2-sys-picker>' + "".join(opts) + '</div>')

    # ---- 已起卦时的卦象摘要（★ ★ 选了下并已出结果）★ ★ ----
    cast_block = ""
    if cast_results:
        r0 = cast_results[0] if isinstance(cast_results[0], dict) else {}
        bagua = str(r0.get("本卦") or r0.get("bagua") or "")
        changed = str(r0.get("变卦") or r0.get("changed") or "")
        low = str(r0.get("下卦") or r0.get("lower") or "")
        up = str(r0.get("上卦") or r0.get("upper") or "")
        moving = r0.get("动爻") or r0.get("moving") or 0
        try:
            moving = int(moving)
        except (TypeError, ValueError):
            moving = 0
        chips = []
        for label, val in (("本卦", bagua), ("变卦", changed),
                           ("上卦", up), ("下卦", low)):
            if val:
                chips.append(f'<span class="v2-chip">{esc(label)} {esc(val)}</span>')
        if moving:
            chips.append(f'<span class="v2-chip">动爻 {moving}</span>')
        if chips:
            cast_block = f"""
  <section class="v2-sec">
    <div class="v2-sec-h"><h2>本次卦象</h2>
      <span class="v2-sec-note">★ 已并入本次问事的依据</span></div>
    <div class="v2-chip-wrap">{"".join(chips)}</div>
  </section>"""

    # ---- 解读维度说明（★ ★ 让人知道会得到什么）----
    dims = [
        ("结论", "这一问的吉凶定调，★ 给明确的判断而不是模棱两可"),
        ("依据", "★ 落到命盘上的具体位置：★ 哪个宫、★ 哪一运、★ 哪个流年"),
        ("建议", "可执行的行动，★ 分「该做」与「不宜做」两侧"),
        ("提醒", "★ 变数与时间窗：★ 哪几个月是关口，★ 哪几个月可以缓"),
    ]
    dim_cards = "".join(
        f'<div class="v2-dim"><div class="v2-dim-top">'
        f'<span class="v2-dim-name">{esc(t)}</span></div>'
        f'<div class="v2-dim-foot" style="margin-top:2px">{esc(d)}</div></div>'
        for t, d in dims)

    # ---- 示例问题（★ ★ 给可直接点的入口）----
    samples = [
        "今年换工作是否合适？",
        "这段合作值得继续吗？",
        "身体上的反复需要注意什么？",
        "下半年的财务安排怎么打算？",
    ]
    sample_btns = "".join(
        f'<button class="v2-sample" data-q="{esc(q)}">{esc(q)}</button>'
        for q in samples)

    guide = f"""
<section class="v2-sec">
  <div class="v2-sec-h"><h2>解读维度</h2>
    <span class="v2-sec-note">每一问固定给出这四块，★ 不含糊其辞</span></div>
  <div class="v2-dim-grid">{dim_cards}</div>
</section>

<section class="v2-sec">
  <div class="v2-sec-h"><h2>示例问题</h2>
    <span class="v2-sec-note">点一下直接填进提问框</span></div>
  <div class="v2-sample-wrap">{sample_btns}</div>
</section>"""

    return f"""
<section class="v2-sec v2-v1wrap">
  <div class="v2-sec-h"><h2>问一件事</h2>
    <span class="v2-sec-note">★ 提问 → （★ 可选）起卦 → AI 给结论</span></div>
  <div class="v2-sys-row-wrap">
    <div class="v2-sys-row-title">要不要起卦？</div>
    {sys_picker}
  </div>
  {inner}
</section>
{cast_block}
{guide}"""


def _has_store() -> bool:
    """★ store 导入失败时不致命（★ ★ 便于单元测试）。"""
    try:
        from . import store as _st
        return hasattr(_st, "list_profiles")
    except Exception:      # noqa: BLE001
        return False
