"""玄学命理 · HTML 渲染（纯服务端渲染 + 零外链，单文件可直接双击）。

**v3「宣纸墨朱」**——用户明确不喜欢 v2 的深紫渐变，整屏重做：

  配色   宣纸米白底 + 焦墨字 + 朱砂点睛（详见 theme.py 的设计理由）
  排版   顶部先给「一句话结论」，再逐层展开；每块图表独立成图、留白足够
  图表   16 个纯 SVG 图表，全部跟随新主题、尺寸加大、带标题/图例/数值
  表单   八字录入「填生辰 → 保存 → 自动重算四柱/大运/流年」，
         加了「以手工四柱为准」开关 + 保存中状态 + 保存成功提示

页面信息架构：
  运势推演  结论 hero → 关键数 → 六维雷达(独立大图) + 六维逐项说明
            → AI 详解(显眼) → 走势曲线 + 月度热力图 → 命盘三图
            → 大运/流年 → 万年历 + 大六壬 + 塔罗
  六术占卜  起卦表单 → 结果 hero(摘要 + 置信度) → 卦象大图 + 细节
            → 依据逐条 → AI 详解
  八字档案  四柱命盘 hero → 档案表单(可折叠) → 重算对照 → 五行三图
            → 十神力量 → 大运双轴 + 大运表 → 流年表
"""
from __future__ import annotations

import html
from typing import Any

from . import engine as E
from . import divinations as D
from . import theme as T

# ---- 兼容旧引用（其它脚本 / 历史代码用过这些名字）----
ACCENT = T.ACCENT
ACCENT_2 = T.ACCENT_2
INK = T.INK
INK_2 = T.INK_2
INK_3 = T.INK_3
WUXING_COLORS = T.WUXING_COLORS
BAND_COLORS = T.BAND_COLORS

# 内联 SVG favicon（朱砂印）
FAVICON = (
    "%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E"
    "%3Crect x='2' y='2' width='28' height='28' rx='7' fill='%23B23A2E'/%3E"
    "%3Ccircle cx='16' cy='16' r='9' fill='none' stroke='%23FBF7EE' stroke-width='1.6'/%3E"
    "%3Cpath d='M16 7v9l6 4' stroke='%23FBF7EE' stroke-width='1.8' fill='none' "
    "stroke-linecap='round'/%3E%3C/svg%3E"
)

FONT_SERIF = ('"Songti SC","STSong","Noto Serif SC","Source Han Serif SC",'
              '"Times New Roman",serif')
FONT_SANS = ('-apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB",'
             '"Microsoft YaHei",sans-serif')

# ★ 2026-12-04 页面级版本标识。
#   用户报「改了样式却看不到」→ 十有八九是浏览器缓存。
#   这里把版本号同时打进三处，用户一眼能确认是不是新版：
#     ① 页脚右下角的「v 2026-12-04.4」文字
#     ② fortune.css?v=N 的 N（改了 CSS 就 bump）
#     ③ <meta name="fortune-version">（自动化脚本可读）
#   ★ 改任何**样式或结构**之后，务必把下面两个常量一起 bump。
UI_VERSION = "2026-12-07.1"
CSS_VERSION = 27   # ★ 2026-12-07：可读性收口层（★ 正文 14px 地板 / 次要色压深 / 零 emoji）
PRINT_VERSION = 1
SHARED_VERSION = 77

# ★ 2026-12-07：周期报告快捷入口（★ 日/周/月/季/年 共用一套骨架）。
#   在 render.py 里写死这一小段，避免 render_period ← render 循环 import。
_PERIOD_QUICK_NAV = (
    '<a class="pq-i" href="/report?cycle=day">日报</a>'
    '<a class="pq-i" href="/report?cycle=week">周报</a>'
    '<a class="pq-i" href="/report?cycle=month">月报</a>'
    '<a class="pq-i" href="/report?cycle=quarter">季报</a>'
    '<a class="pq-i" href="/report?cycle=year">年报</a>'
)


# ---------------------------------------------------------------- 数字格式化
def _fmt_num(v: Any, digits: int = 1) -> str:
    """分数/百分比的统一格式化 —— 61.5 / 61.50 不再混排。

    ★ 2026-12-04：原来 KPI 直接吐 `total`（可能是 int 61 或 float 61.5），
      六维分数用 `{v:.0f}`（64），五行用 `{:.1f}%`（21.6%）→ 同一屏里
      小数位数不一致，数字列左右跳。这里统一：分数 1 位小数、
      整数分数不带小数点（61.5 保留、64 → 64.0 去掉 .0）。
    """
    try:
        f = float(v)
    except (TypeError, ValueError):
        return "—"
    if abs(f - round(f)) < 0.05:
        return str(int(round(f)))
    return f"{f:.{digits}f}"


# ---------------------------------------------------------------- 样式

# ★ 2026-12-04：模块样式已外置到 web/fortune.css。
#
#   原来这里内联了 53KB 的 CSS，叠了 4~5 代（v4 宣纸拟物 → v6 iOS 暗色
#   → v7 浅色覆盖层），靠 !important 互相压制。现在收敛成**单代**
#   浅色扁平样式表，外置到静态文件并带 ?v= 版本号 —— 顺手解决
#   「内联 CSS 没有版本号 → 改了不起 → 用户看到旧样式」的老问题。
CSS = ""


def esc(s: Any) -> str:
    return html.escape(str(s if s is not None else ""))


def _num(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _pct(v: Any, digits: int = 1) -> str:
    """0–1 的小数 → 百分比文本；非数字返回 —。"""
    try:
        return f"{float(v) * 100:.{digits}f}%"
    except (TypeError, ValueError):
        return "—"


def _pct_1(v: Any) -> str:
    """百分比但去掉无意义的 .0（17.0% → 17%，17.1% 保留）。"""
    try:
        f = float(v) * 100
    except (TypeError, ValueError):
        return "—"
    if abs(f - round(f)) < 0.05:
        return f"{int(round(f))}%"
    return f"{f:.1f}%"


def _sgn(v: Any) -> str:
    """带符号的整数显示：+8 / -5 / 0。"""
    n = _num(v)
    if abs(n) < 0.05:
        return "0"
    return f"{n:+.0f}" if abs(n - round(n)) < 0.05 else f"{n:+.1f}"


def _band(band: str) -> tuple[str, str, str]:
    """档位 → (css 类, 一个字, 一句话语气)。"""
    return {
        "好": ("band-good", "顺", "顺"),
        "中": ("band-mid", "平", "平"),
        "差": ("band-bad", "滞", "滞"),
    }.get(band, ("band-mid", "平", "平"))


# ================================================================
# 本命定性结论（★ 2026-11-30：把「描述」升级成「判断」）
# ================================================================
# 之前 hero 上只写「乙木 日主 · 身弱 · 月令胎」——
# 这是在**复述命盘**，不是在给结论。用户看完不知道「所以呢」。
# 现在给一条**明确到能照着做**的定性：
#   定性（三档） + 格局取向 + 该走哪条路 + 该躲什么

#: 身强身弱 → 三档定性
_STRENGTH_VERDICT: dict[str, tuple[str, str, str, str]] = {
    # key: (定档名, 一句话定性, 该走的路, 该躲的)
    "身强": ("格局清朗", "本气有余，是能扛事、能自己定局的命",
             "宜主动出击、开创局面，别再等人给机会",
             "忌再叠加同类助力（过犹不及）"),
    "中和": ("格局平衡", "强弱相当，遇事能进能退，是走长线的命",
             "宜稳扎稳打、按部就班，靠积累取胜",
             "忌大起大落式操作"),
    "身弱": ("格局偏弱", "本气不足，是借势成事、靠外力托举的命",
             "宜借平台、借贵人、借势，稳住基本盘再说",
             "忌独扛、忌硬碰硬、忌高杠杆"),
}


def fate_verdict(dm: str, de: str, strength: str, xi: str, ji: str,
                 shishen: dict[str, Any] | None = None,
                 dayun_ganzhi: str = "") -> tuple[str, str, str, str]:
    """生成本命定性结论。

    返回 (定档名, 一句话定性, 该走的路, 该躲的)。
    数据不足时退化成中性表述，不硬编。
    """
    st = str(strength or "").strip()
    bucket = _STRENGTH_VERDICT.get(st)
    if bucket is None:
        # 认不出来就按「中和」处理，但要说明依据不足
        return ("格局待定", f"{dm or ''}{de or ''}日主，旺衰依据不足，暂按中和论",
                "先补全生辰与出生地，拿到准确喜忌再定取舍", "暂不宜下大判断")

    name, oneline, road, avoid = bucket

    # 喜用神是最强的行动信号：把它并进「该走的路」
    xi_txt = "、".join(x for x in str(xi or "").replace(",", "、").split() if x)
    if xi_txt:
        road = f"{road}；把力气压在「{xi_txt}」上"

    ji_txt = "、".join(x for x in str(ji or "").replace(",", "、").split() if x)
    if ji_txt:
        avoid = f"{avoid}；尽量避开「{ji_txt}」"

    # 十神里最突出的一个 → 性格/命局特征
    ss = shishen or {}
    notable = ""
    for key in ("月干", "年干", "时干"):
        v = str(ss.get(key) or "")
        if v and v not in ("日主",):
            notable = v
            break
    if notable:
        oneline = f"{oneline}（{notable}透干）"

    if dayun_ganzhi:
        oneline = f"{oneline}；当前大运 {dayun_ganzhi}"

    return name, oneline, road, avoid


# 六维的「该怎么办」——说人话，不给分数就完事
DIM_ADVICE: dict[str, tuple[str, str, str]] = {
    # dim: (强时该做, 中时, 弱时别做)
    "事业": ("适合推进关键事项、汇报拍板、把卡住的事推过线",
             "常规推进即可，别硬开新战场",
             "别强行拍板，先补齐材料、把口径对齐"),
    "财运": ("适合谈钱、结款、定价，该收的账去收",
             "收支按计划走，不追高不冒进",
             "不宜大额出手、不宜借钱给人，先守住现金流"),
    "健康": ("状态在线，可以安排运动或把体检查了",
             "作息照旧，别熬夜",
             "容易累或睡不好，早点收工，别硬扛"),
    "爱情": ("适合表达、约见、把话说明白",
             "顺其自然，别翻旧账",
             "别在情绪上做决定，话到嘴边先停三秒"),
    "友谊": ("适合叙旧、找人帮忙、组个局",
             "普通来往就好",
             "少掺和别人的事，别当传话的中间人"),
    "人际": ("适合露脸、争取资源、当面沟通",
             "保持礼貌距离",
             "少说多听，别在会上抢话、别替人担保"),
}


# ---------------------------------------------------------------- 异步解读

# 解读面板轮询脚本（运势页 / 占卜页共用）
INTERP_JS = r"""
(function(){
  var timer = null;
  function fmt(txt){
    if (!txt) return '';
    var escd = txt.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
    return escd.split(/\n+/).map(function(line){
      var t = line.trim();
      if (!t) return '';
      var m = t.match(/^[「\[]?([^「」\[\]]{2,14})[」\]]?[:：]?$/);
      if (m) return '<p class="interp-sub">'+m[1]+'</p>';
      return '<p>'+t+'</p>';
    }).join('');
  }
  function poll(el){
    var key = el.getAttribute('data-key');
    var url = el.getAttribute('data-url');
    if (!key || !url) return;
    fetch(url + (url.indexOf('?') >= 0 ? '&' : '?') + 'key=' + encodeURIComponent(key))
      .then(function(r){return r.json()})
      .then(function(j){
        if (j.status === 'done'){
          el.classList.remove('pending');
          el.innerHTML = '<h4>' + (el.getAttribute('data-label') || '详细解答')
            + '<span style="margin-left:auto;font-size:10px;font-weight:400;color:#8B8173">AI · '
            + (j.provider || '工作台模型') + '</span></h4>'
            + '<div class="body">' + fmt(j.text) + '</div>';
          if (timer) { clearTimeout(timer); timer = null; }
          return;
        }
        if (j.status === 'error'){
          el.classList.remove('pending');
          el.innerHTML = '<h4>' + (el.getAttribute('data-label') || '详细解答')
            + '</h4><div class="interp-err">解读生成失败：' + (j.error || '未知错误')
            + '。稍后刷新可重试。</div>';
          if (timer) { clearTimeout(timer); timer = null; }
          return;
        }
        timer = setTimeout(function(){ poll(el); }, 2500);
      })
      .catch(function(){
        timer = setTimeout(function(){ poll(el); }, 5000);
      });
  }
  window.__startPoll = function(){
    if (timer) { clearTimeout(timer); timer = null; }
    document.querySelectorAll('.interp[data-key]').forEach(function(el){
      if (el.getAttribute('data-done') === '1') return;
      poll(el);
    });
  };
  window.__startPoll();
})();
"""


def _interp_html(text: str) -> str:
    """把 AI 文案转成段落（「小标题」单独成行并染色）。"""
    out = []
    for line in str(text or "").splitlines():
        t = line.strip()
        if not t:
            continue
        # ★ 2026-12-04：改用 class，颜色走 --f-accent-text（随主题）
        if len(t) <= 16 and t[-1:] in "：:" :
            out.append(f'<p class="interp-sub">{esc(t)}</p>')
        elif len(t) <= 14 and ("「" in t or t.endswith("」")):
            out.append(f'<p class="interp-sub">{esc(t.strip("「」"))}</p>')
        else:
            out.append(f"<p>{esc(t)}</p>")
    return "".join(out)


def interp_panel(key: str, url: str, label: str = "详细解答",
                 text: str = "", done: bool = False) -> str:
    """异步解读面板。

    `text` 非空 = 已有文案，直接渲染（不再轮询）。
    `text` 为空 = 面板显示「生成中」，前端轮询 `url` 取。
    """
    if text:
        return (f'<div class="interp" data-done="1">'
                f'<h4>{esc(label)}</h4>'
                f'<div class="body">{_interp_html(text)}</div></div>')
    return (f'<div class="interp pending" data-key="{esc(key)}" data-url="{esc(url)}" '
            f'data-label="{esc(label)}" data-done="0">'
            f'<span class="spin v5-spin"></span>'
            f'<span>正在生成 AI 详细解读…（本机模型或工作台模型，通常 10–60 秒）</span>'
            f'</div>')


# ---------------------------------------------------------------- 页面骨架

def page(title: str, body: str, active: str = "reading") -> str:
    return f"""<!DOCTYPE html>
<html lang="zh-CN" data-module="fortune" data-theme="light">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)} · 玄学命理</title>
<!-- ★★ 2026-12-04 页面级缓存破除 ★★
     症状：改了 HTML/CSS，刷新后用户看到的还是旧版（白字标题）。
     原因：整页 HTML 是**动态生成**的（render.py 的 page()），浏览器
           对同一个 URL 会复用缓存副本；而且内联 <style> 没有版本号。
     对策（三管齐下）：
       ① meta no-store / no-cache / must-revalidate —— 告诉浏览器
          这个页面**永不**从缓存取（HTTP 头已有 no-store，meta 双保险）。
       ② 所有 CSS/JS 带 ?v=N 版本号 —— 改样式就 bump，URL 变了必然重取。
       ③ 页脚显示「v {UI_VERSION}」—— 用户一眼看出是不是新版。
     ★ 只加 meta 和改版本号，<body> 结构与页签条**一律不动**。 -->
<meta http-equiv="Cache-Control" content="no-store, no-cache, must-revalidate, max-age=0">
<meta http-equiv="Pragma" content="no-cache">
<meta http-equiv="Expires" content="0">
<meta name="fortune-version" content="{UI_VERSION}">
<link rel="icon" href="data:image/svg+xml,{FAVICON}">
<link rel="stylesheet" href="/v5-tokens.css?v={SHARED_VERSION}">
<link rel="stylesheet" href="/v5-themes.css?v={SHARED_VERSION}">
<link rel="stylesheet" href="/v5-core.css?v={SHARED_VERSION}">
<link rel="stylesheet" href="/v5-flat.css?v={SHARED_VERSION}">
<!-- ★ 2026-12-05 统一交互动效层 —— 必须在 v5-flat.css 之后：
     扁平覆盖层会重置 transform/transition，先加载会被打回 -->
<link rel="stylesheet" href="/v5-motion.css?v=77">
<link rel="stylesheet" href="/fortune.css?v={CSS_VERSION}">
<!-- 打印样式：media="print" —— 只在打印/存 PDF 时才下载，screen 不浪费带宽 -->
<link rel="stylesheet" href="/fortune-print.css?v={PRINT_VERSION}" media="print">
<script>
/* ★★★ 2026-12-07：★ 站点根前缀（★ ★ 让 V2.0 里的跳转留在 V2，★ ★ 不跳回 V1.0）
     ★ V1.0 里是 ''（★ ★ 行为完全不变），★ ★ V2.0 里是 '/v2' */
window.__FORTUNE_BASE__ = (location.pathname.indexOf('/v2/') === 0) ? '/v2' : '';
</script>
<script>
/* ★ 2026-12-06：★ 页面级脚本
/* ★ 2026-12-04 主题策略：玄学命理**默认浅色**，按钮仍可切暗色。
   v5-theme.js 的 current() 读全局 localStorage['aihub-theme'] ——
   用户在别的模块切过暗色，这里一打开就是深色（用户说的「居然还是深色」）。
   → 改用模块自有 key；没在本模块选过就强制 light。 */
(function(){{
  try {{
    var k = 'aihub-theme-fortune';
    var v = localStorage.getItem(k);
    document.documentElement.setAttribute('data-theme',
      (v === 'dark' || v === 'light') ? v : 'light');
  }} catch (e) {{
    document.documentElement.setAttribute('data-theme', 'light');
  }}
}})();
</script>
</head>
<body data-module="fortune">
<div class="v5-backdrop"></div>
<div class="v5-grid"></div>
<div class="v5-vignette"></div>
<div class="v5-glow"></div>
<div class="wrap">
  <header class="top">
    <div class="seal">玄<br>學</div>
    <div>
      <h1>玄学命理<span class="dot"> · </span>{esc(title)}</h1>
      <div class="sub">贾虎 AI 工作台 · 干支推算 · 六术占卜 · 统一数据</div>
    </div>
    <div class="spacer"></div>
    <!-- ★ 2026-12-07 统一「外观」按钮组（☾/☀ + 彩色板 + 粒子）
         —— v5-theme.js 在 DOMContentLoaded 时把它展开成三个并排小图标按钮 -->
    <span data-v5-appearance="fortune"></span>
    <div class="sub" id="stamp"></div>
  </header>
  <div class="tabs" role="tablist" aria-label="视图切换">
    <div class="tab {'on' if active=='reading' else ''}" role="tab" data-view="reading"
         aria-selected="{'true' if active=='reading' else 'false'}">运势推演</div>
    <div class="tab {'on' if active=='settings' else ''}" role="tab" data-view="settings"
         aria-selected="{'true' if active=='settings' else 'false'}">设置</div>
    <div class="tab {'on' if active=='events' else ''}" role="tab" data-view="events"
         aria-selected="{'true' if active=='events' else 'false'}">事件推测</div>
    <div class="tab {'on' if active=='divine' else ''}" role="tab" data-view="divine"
         aria-selected="{'true' if active=='divine' else 'false'}">六术占卜</div>
    <div class="tab {'on' if active=='bazi' else ''}" role="tab" data-view="bazi"
         aria-selected="{'true' if active=='bazi' else 'false'}">命盘</div>
    <div class="tab {'on' if active=='history' else ''}" role="tab" data-view="history"
         aria-selected="{'true' if active=='history' else 'false'}">历史推演</div>
    <div class="tab {'on' if active=='consult' else ''}" role="tab" data-view="consult"
         aria-selected="{'true' if active=='consult' else 'false'}">八字问诊</div>
  </div>
  <!-- ★ 2026-12-07 周期报告快捷入口（★ 日/周/月/季/年 共用一套骨架） -->
  <div class="period-quick" role="navigation" aria-label="周期报告">
    <span class="pq-label">周期报告</span>
    {_PERIOD_QUICK_NAV}
  </div>
  <div id="root">{body}</div>
</div>
<!-- ★ 扁平 SVG 图标必须先于 v5-theme.js 加载（后者依赖全局 iconSvg） -->
<script src="/v5-icons.js?v=77"></script>
<!-- ★ 2026-12-07 页面粒子背景引擎（8 种效果 + 关闭）：单 canvas 固定层，rAF + 时间增量，尊重 prefers-reduced-motion -->
<script src="/v5-particles.js?v=1"></script>
<script src="/v5-theme.js?v=4"></script>
<!-- ★ 共享层「流式 AI 组件」（V5AI.stream / V5AI.render）——
     八字问诊优先复用它（自带断线重试）；v5-consult.js 里另有兜底实现，
     两者都能工作。 -->
<script src="/v5-ai.js?v=1"></script>
<script src="/v5-consult.js?v=4"></script>
<!-- ★ 2026-12-05 统一交互动效层（window.V5Motion）—— 按钮按下涟漪 / 进度条纹 / 状态脉冲 -->
<script src="/v5-motion.js?v=1"></script>
<!-- ★ 2026-12-05 列表进场接线（全站共用一份，把各模块列表接上 v5-rise 交错淡入） -->
<script src="/v5-motion-boot.js?v=1"></script>
<script>
/* 把主题选择写进**模块自有** key（不污染全局 aihub-theme），
   这样别的模块切暗色不会把玄学命理带暗。 */
(function(){{
  var KEY = 'aihub-theme-fortune';
  try {{
    var v = document.documentElement.getAttribute('data-theme');
    if (v === 'dark' || v === 'light') localStorage.setItem(KEY, v);
  }} catch (e) {{}}
  document.addEventListener('themechange', function(e){{
    var m = (e.detail && e.detail.mode) || '';
    if (m !== 'dark' && m !== 'light') return;
    try {{ localStorage.setItem(KEY, m); }} catch (err) {{}}
  }});
}})();
</script>
<script>{INTERP_JS}</script>
<script>
/* ================================================================
   玄学命理 · 视图切换（2026-12-04 整改）
   ------------------------------------------------------------
   原来的问题：
     · fetch 无 loading、无失败兜底 → 切页签时白屏 / 静默失败
     · 把 location.search 原样带到新视图 → 切到占卜页会带着
       上一页的 query（比如上次的起卦参数）
     · location.hash 与当前页签一致时仍会 t.click()，
       触发一次多余的 fetch 覆盖服务端已渲染的内容 → 首屏闪一下
   现在：
     · 切换中显示骨架 + 顶部进度条；失败显示可重试的错误条
     · 切换时清掉上一个视图的 query（只保留通用参数）
     · hash 与当前页签一致时不再重复加载
     · 页签状态用 aria-selected 表达，键盘 ← → 可切换
   ================================================================ */
(function () {{
  var root = document.getElementById('root');
  var TABS = ['reading', 'settings', 'events', 'divine', 'bazi', 'history', 'consult'];
  var current = '{active}';
  var busy = false;

  function progress(on) {{
    var p = document.getElementById('v5-fortune-progress');
    if (!p) {{
      p = document.createElement('div');
      p.id = 'v5-fortune-progress';
      p.setAttribute('data-fortune-progress', '');
      document.body.appendChild(p);
    }}
    p.classList.toggle('on', !!on);
  }}

  /* ★ 把容器里的内联 <script> 重新执行一遍（innerHTML 不执行脚本） */
  function runScripts(scope) {{
    var list = scope.querySelectorAll('script');
    for (var i = 0; i < list.length; i++) {{
      var old = list[i];
      if (!old.src) {{
        var s = document.createElement('script');
        s.textContent = old.textContent;
        old.parentNode.replaceChild(s, old);
      }}
    }}
  }}

  function skeleton() {{
    return '<div class="fortune-skeleton" aria-busy="true" aria-live="polite">'
      + '<div class="sk-row"></div><div class="sk-row"></div><div class="sk-row"></div>'
      + '<span class="sk-tip">正在载入…</span></div>';
  }}

  function errorBox(msg) {{
    return '<div class="banner err" role="alert">载入失败：' + msg
      + '<button class="ghost sk-retry" type="button" style="margin-left:auto">重试</button></div>';
  }}

  function setTab(view) {{
    TABS.forEach(function (v) {{
      var el = document.querySelector('.tab[data-view="' + v + '"]');
      if (!el) return;
      var on = (v === view);
      el.classList.toggle('on', on);
      el.setAttribute('aria-selected', on ? 'true' : 'false');
    }});
  }}

  function load(view) {{
    if (busy) return;
    busy = true;
    current = view;
    setTab(view);
    progress(true);
    root.innerHTML = skeleton();

    /* ★ 只带通用参数，不带上一个视图的 query */
    var keep = new URLSearchParams();
    var sp = new URLSearchParams(location.search);
    ['pid', 'cycle'].forEach(function (k) {{
      if (sp.get(k)) keep.set(k, sp.get(k));
    }});
    var qs = keep.toString();
    var url = '/api/view?view=' + encodeURIComponent(view) + (qs ? '&' + qs : '');

    fetch(url, {{ headers: {{ 'Accept': 'text/html' }} }})
      .then(function (r) {{
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.text();
      }})
      .then(function (h) {{
        root.innerHTML = h;
        /* ★ 2026-12-04 关键修复：innerHTML 注入的 <script>**不会执行**
           （HTML 规范如此）→ 视图里的「起卦」「保存并重算」等监听器
           全部绑不上，按钮点了没反应。
           → 把片段里的 script 逐个用 createElement 重新插一遍，
             保证执行顺序（文档顺序）与原来一致。 */
        runScripts(root);
        progress(false);
        busy = false;
        root.dispatchEvent(new CustomEvent('fortune:view-loaded', {{ detail: {{ view: view }} }}));
        if (window.__startPoll) window.__startPoll();
        window.scrollTo({{ top: 0, behavior: 'smooth' }});
      }})
      .catch(function (err) {{
        busy = false;
        progress(false);
        root.innerHTML = errorBox((err && err.message) || '网络异常');
        var btn = root.querySelector('.sk-retry');
        if (btn) btn.addEventListener('click', function () {{ load(view); }});
      }});
  }}

  document.querySelectorAll('.tab[data-view]').forEach(function (t) {{
    t.setAttribute('tabindex', '0');
    t.addEventListener('click', function () {{
      if (t.dataset.view === current) return;
      location.hash = t.dataset.view;
      load(t.dataset.view);
    }});
    t.addEventListener('keydown', function (e) {{
      if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return;
      e.preventDefault();
      var i = TABS.indexOf(t.dataset.view);
      var j = (i + (e.key === 'ArrowRight' ? 1 : TABS.length - 1)) % TABS.length;
      var nxt = document.querySelector('.tab[data-view="' + TABS[j] + '"]');
      if (nxt) {{ nxt.focus(); nxt.click(); }}
    }});
  }});

  /* ★ hash 与当前页签一致时**不重复加载**（原来会白闪一下） */
  if (location.hash) {{
    var v = location.hash.slice(1);
    if (TABS.indexOf(v) >= 0 && v !== current) load(v);
  }}

  /* 浏览器前进/后退 */
  window.addEventListener('hashchange', function () {{
    var v = location.hash.slice(1);
    if (TABS.indexOf(v) >= 0 && v !== current) load(v);
  }});
}})();
</script>
</script>
<!-- v5 · 氛围大图 -->
<script>
(function () {{
  var bd = document.querySelector('.v5-backdrop');
  if (!bd) return;
  var bg = '/assets/bg-fortune.jpg';
  bd.style.setProperty('--v5-bg', 'url("' + bg + '")');
  bd.style.backgroundImage = 'url("' + bg + '")';
  bd.style.setProperty('--v5-scrim', '0.34');
  bd.style.setProperty('--v5-bright', '0.92');
  bd.style.setProperty('--v5-sat', '0.76');
  document.body.classList.add('v5-on');
  document.body.classList.add('v5-paper');
  var img = new Image();
  img.onload = function () {{ bd.classList.add('v5-bg-ready'); }};
  img.src = bg;
}})();
</script>
<!-- ★ 版本标识：用户一眼能看出自己看的是不是新版 -->
<div class="fortune-version" aria-label="页面版本">玄学命理 · v {UI_VERSION}</div>
</body>
</html>"""


def _section(title: str, tag: str = "", body: str = "") -> str:
    # ★ 2026-12-04：<h2> 补上 id（供 aria / 锚点用），并把标签语义化，
    #   让「页面大标题 -> 区块标题 -> 卡片小节标题」三级在 DOM 上也成立。
    t = f'<span class="tag">{tag}</span>' if tag else ""
    return (f'<div class="section-h"><h2 id="sec-{esc(title)}">{esc(title)}</h2>'
            f'{t}</div>{body}')


def _card(title: str, tag: str, body: str, style: str = "") -> str:
    t = f'<span class="tag">{tag}</span>' if tag else ""
    st = f' style="{style}"' if style else ""
    return (f'<div class="glass card"{st}>'
            f'<div class="card-h"><h2>{title}</h2>{t}</div>{body}</div>')


def _near_years(liunian: list[dict[str, Any]], year: int | None,
                span: int = 8) -> list[dict[str, Any]]:
    """流年窗口：只取当前年前后 `span` 年（原始列表是 1900–2100，画图必须裁）。"""
    if not liunian:
        return []
    y = year or 0
    near = [x for x in liunian if abs(_num(x.get("year")) - y) <= span]
    if len(near) < 5:
        near = sorted(liunian, key=lambda x: _num(x.get("year")))[:2 * span]
    return sorted(near, key=lambda x: _num(x.get("year")))


def _tarot_cards(tarot: list[dict[str, Any]]) -> str:
    out = []
    for c in tarot or []:
        rev = "逆位" if c.get("reversed") else "正位"
        cn = c.get("cn_name") or c.get("name")
        kws = c.get("cn_keywords") or c.get("keywords") or []
        meaning = c.get("cn_action") or c.get("cn_meaning") or c.get("meaning", "")
        out.append(
            f'<div class="cardpos" style="margin-bottom:10px">'
            f'<div class="ph">{esc(rev)}</div>'
            f'<div class="pn">{esc(cn)}</div>'
            f'<div class="pk">'
            + "".join(f'<span class="pill ink">{esc(k)}</span>' for k in kws[:4]) +
            f'</div><div class="pm" style="margin-top:8px">{esc(meaning)}</div></div>')
    return "".join(out)


# ---------------------------------------------------------------- 运势页

def reading_view(r: dict[str, Any], profile: dict[str, Any],
                 cycles: list[dict[str, Any]], current: str,
                 date_str: str) -> str:
    from . import charts as C

    if not r:
        return ('<div class="glass card"><div class="empty">'
                '<div class="empty-title">这个周期还没有推演结果</div>'
                '<div class="empty-desc">通常是命主档案缺少生辰信息，'
                '或该周期的排盘还没算出来。<br>'
                '补全生辰后会自动重算四柱、大运与流年。</div>'
                '<div class="empty-actions">'
                '<button onclick="location.href=\'/bazi?new=1\'">新建命主档案</button>'
                '<button class="ghost" onclick="location.reload()">重新推算</button>'
                '</div></div></div>')

    dims = r.get("dimensions", {}) or {}
    total = r.get("total_score")
    band = E.band_of(_num(total))
    cls, word, tone = _band(band)
    cal = r.get("calendar", {}) or {}
    bf = r.get("bazi_flow", {}) or {}
    pillars = bf.get("本命四柱", {}) or {}
    dayun = bf.get("大运", {}) or {}
    cur_dy = bf.get("当前大运") or {}
    ln = bf.get("流年") or {}
    cast = r.get("cast", {}) or {}
    detail = r.get("score_detail", {}) or {}
    year_now = int(str(date_str)[:4]) if date_str else 0

    xi_s = profile.get("xi") or ""
    ji_s = profile.get("ji") or ""
    wx = (r.get("wuxing") or {}) or {}
    if not wx and pillars.get("day"):
        wx = E.pillar_wuxing(pillars)

    strongest = r.get("strongest") or (max(dims, key=dims.get) if dims else "—")
    weakest = r.get("weakest") or (min(dims, key=dims.get) if dims else "—")
    sv = _num(dims.get(strongest))
    wv = _num(dims.get(weakest))

    # ---- 结论（不用滚屏就能看到）----
    # ★ v4：结论改成「先给一句话定性，再给两个最强/最弱」——
    #   原来只说「事业 90 分最强，财运 73 分偏弱」，看完不知道今天到底行不行。
    #   现在第一句直接回答「今天顺不顺 / 该冲还是该守」。
    tv = _num(total)
    if tv >= 82:
        headline = "大吉 · 今天值得推一把"
        headline_sub = "各项都在高位，该做的趁着势头做"
    elif tv >= 70:
        headline = "小吉 · 今天整体顺畅"
        headline_sub = "主项有托底，放心推进"
    elif tv >= 58:
        headline = "平 · 今天守成就好"
        headline_sub = "没有明显强弱，按计划走"
    elif tv >= 46:
        headline = "小滞 · 今天别开新战场"
        headline_sub = "把手上事情收尾比开新局重要"
    else:
        headline = "滞 · 今天宜守不宜攻"
        headline_sub = "少决断、多核对，别下重注"

    adv_s = DIM_ADVICE.get(str(strongest), ("", "", ""))
    adv_w = DIM_ADVICE.get(str(weakest), ("", "", ""))
    do_txt = adv_s[0] if sv >= 70 else (adv_s[1] if sv >= 55 else adv_s[2])
    avoid_txt = (adv_w[2] if wv < 60
                 else f"不必在「{weakest}」上额外用力，顺手就好")
    verdict = f'<em>{esc(headline)}</em>'
    sub = (f'<b>{esc(headline_sub)}</b>——{esc(strongest)} <em>{_fmt_num(sv)}</em> 分最强'
           f'（{esc(do_txt)}），{esc(weakest)} {_fmt_num(wv)} 分偏弱（{esc(avoid_txt)}）')

    # ★ 2026-11-30：把「宜 / 忌」单独拎成两行，比塞在一句话里更有力。
    #   原来 do_txt / avoid_txt 被塞进 verdict-sub 的括号里，
    #   读起来像补充说明；拆出来之后一眼就能看到「今天该做什么、别做什么」。
    xi_txt = "、".join(x for x in str(xi_s or "").replace(",", "、").split() if x)
    ji_txt = "、".join(x for x in str(ji_s or "").replace(",", "、").split() if x)
    do_line = do_txt
    if xi_txt:
        do_line = f"{do_txt}；借「{xi_txt}」之力"
    dont_line = avoid_txt
    if ji_txt:
        dont_line = f"{avoid_txt}；避开「{ji_txt}」"

    hero_chips = [
        f'<span class="pill ink">{esc(cal.get("干支年"))}年 '
        f'{esc(cal.get("干支月"))}月 {esc(cal.get("干支日"))}日</span>',
        f'<span class="pill ink">农历 {esc(cal.get("农历"))}</span>',
        f'<span class="pill">大运 {esc(cur_dy.get("ganzhi") or "未起运")}</span>',
        f'<span class="pill">流年 {esc(ln.get("ganzhi") or "—")} · '
        f'{esc(ln.get("shishen") or "—")}</span>',
    ]
    hero = f"""
<div class="hero">
  <div>
    <div class="eyebrow">{esc(E.CYCLE_CN.get(current, current))}运 ·
      {esc(r.get("period_label") or date_str)} · {esc(profile.get("name") or "命主")}</div>
    <div class="verdict">{verdict}</div>
    <p class="verdict-sub">{sub}</p>
    <div class="fate-acts">
      <div class="fate-act do">
        <span class="act-k">宜</span>
        <span class="act-v">{esc(do_line)}</span>
      </div>
      <div class="fate-act dont">
        <span class="act-k">忌</span>
        <span class="act-v">{esc(dont_line)}</span>
      </div>
    </div>
    <div class="hero-chips">{"".join(hero_chips)}</div>
  </div>
  <div class="hero-right">
    {C.score_gauge(total, band, "综合分")}
    <div class="tiny">加权：事业/财运/健康 各 20%、爱情/人际 各 15%、友谊 10%</div>
  </div>
</div>"""

    # ---- 周期切换 ----
    tabs = '<div class="tabs">' + "".join(
        f'<div class="tab{" on" if c["key"] == current else ""}" '
        f'onclick="location.href=\'/reading?cycle={c["key"]}&amp;date={esc(date_str)}\'">'
        f'{esc(c["label"])}</div>' for c in cycles) + "</div>"

    # ---- 四个关键数 ----
    kpis = f"""
<div class="grid cols4" style="margin-bottom:6px">
  <div class="glass card kpi"><div class="v {cls}">{_fmt_num(total)}</div>
    <div class="k">综合分</div></div>
  <div class="glass card kpi"><div class="v band-good">{_fmt_num(sv)}</div>
    <div class="k">最强 · {esc(strongest)}</div></div>
  <div class="glass card kpi"><div class="v band-bad">{_fmt_num(wv)}</div>
    <div class="k">最弱 · {esc(weakest)}</div></div>
  <div class="glass card kpi"><div class="v big" style="font-size:22px">
    {esc(cur_dy.get("ganzhi") or "—")}</div>
    <div class="k">当前大运 · {esc(cur_dy.get("start") or "")}–{esc(cur_dy.get("end") or "")}</div></div>
</div>"""

    # ---- 六维：雷达独立大图 ----
    radar_html = C.radar(dims)
    breakdown = C.score_breakdown(detail, dims)
    rank = sorted(dims.items(), key=lambda x: -_num(x[1]))
    dim_cards = []
    for i, d in enumerate(E.DIMS):
        v = _num(dims.get(d))
        det = detail.get(d, {}) or {}
        adv = DIM_ADVICE.get(d, ("", "", ""))
        tip = adv[0] if v >= 70 else (adv[1] if v >= 50 else adv[2])
        why = (f"底分 {det.get('结构底分', '—')}　周期 {_sgn(det.get('周期分'))}　"
               f"课象 {_sgn(det.get('课象分'))}　牌象 {_sgn(det.get('牌象微调'))}　"
               f"日历 {_sgn(det.get('日历微调'))}")
        pos = [k for k, _ in rank].index(d) + 1 if d in [k for k, _ in rank] else i + 1
        dim_cards.append(f"""
<div class="dimcard">
  <div class="dimrow"><span class="nm">{esc(d)}</span>
    <span class="bar{' qing' if v >= 85 else (' ji' if v >= 70 else (' zhong' if v >= 55 else ' jin'))}">
      <i style="width:{max(3, min(100, v)):.0f}%"></i></span>
    <span class="sc">{_fmt_num(v)}</span></div>
  <div class="rank">六维第 {pos} 强</div>
  <div class="why">{esc(why)}</div>
  <div class="tip">{esc(tip)}</div>
</div>""")

    six_section = _section(
        "六维运势",
        f'加权综合 <b>{_fmt_num(total)}</b> · {esc(band)}档 · 满分 100',
        # ★ v4：雷达与六张分数卡**并排**，不再让 560px 的雷达独占通栏。
        #   原来雷达单独占一张全宽卡 → 图摊在中间一小团、四周全空，
        #   看起来就是「图表压缩在一起」。
        f'<div class="dims-layout">'
        f'<div class="glass card radar-card">{radar_html}</div>'
        f'<div class="dims-list">{"".join(dim_cards)}</div>'
        f'</div>'
        f'<div class="glass card" style="margin-top:16px">{breakdown}</div>')

    # ---- AI 详解（显眼）----
    interp = r.get("interpretation") or ""
    interp_key = r.get("interp_key") or ""
    if interp or interp_key:
        body = interp_panel(interp_key, "/api/interpretation", "AI 详细解读", interp)
    else:
        body = ('<div class="interp"><h4>AI 详细解读</h4><div class="body">'
                '<p>本次只做了<b>确定性算分</b>（不调模型），所以没有 AI 文案。'
                '刷新页面会后台生成一段解读。</p></div></div>')
    ai_section = _section("AI 详细解读", "先看结论，再看展开", body)

    # ---- 走势 ----
    trend = r.get("trend") or r.get("daily") or []
    trend_title = ("未来 30 天走势" if current == "day" else f"{r.get('period_label','')}内每日走势")
    trend_html = C.daily_curve(trend, trend_title) if trend else ""
    monthly = r.get("monthly") or []
    heat_html = C.month_heatmap(monthly) if monthly else ""
    trend_section = _section(
        "走势与热力",
        f'{len(trend)} 个采样点' + (f' · 12 个月 × 6 维' if monthly else ""),
        f'<div class="glass card" style="margin-bottom:16px">{trend_html}</div>'
        + (f'<div class="glass card">{heat_html}</div>' if heat_html else ""))

    # ---- 命盘 & 大运 / 流年 ----
    _POS_CN = {"year": "年", "month": "月", "day": "日", "hour": "时"}
    pillar_mini = "".join(
        f'<div class="pillar"><div class="pos">{esc(_POS_CN.get(k, k))}柱</div>'
        f'<div class="gz"><span class="g">{esc(v[0])}</span>{esc(v[1:])}</div>'
        f'<div class="wx">{esc(E.GAN_WX.get(v[0], ""))} · '
        f'{esc(E.ZHI_WX.get(v[1:], ""))}</div></div>'
        for k, v in pillars.items() if v)
    liunian_all = r.get("liunian") or []
    near = _near_years(liunian_all, year_now)
    dual = C.dayun_liunian_dual(dayun.get("list") or [], near, year_now,
                                xi_s, ji_s, profile.get("day_element") or "")
    gz_bars = C.gan_zhi_bars(near, xi_s, ji_s, "流年干支力量（近 %d 年）" % len(near))
    mingpan = _section(
        "命盘 · 大运 · 流年",
        f'日主 {esc(strongest and profile.get("day_master") or "")}'
        f'{esc(profile.get("day_element") or "")} · {esc(profile.get("strength") or "")}',
        f'<div class="mingpan-2col" style="margin-bottom:16px">'
        f'<div class="glass card"><div class="card-h"><h2>本命四柱</h2>'
        f'<span class="tag">喜 {esc(xi_s.replace(",", "、") or "—")}</span></div>'
        f'<div class="grid cols4" style="gap:10px">{pillar_mini}</div>'
        f'<div class="divider"></div>'
        f'<div class="kv"><span class="k">当前大运</span><span>'
        f'{esc(cur_dy.get("ganzhi") or "—")}（{esc(cur_dy.get("start") or "")}–'
        f'{esc(cur_dy.get("end") or "")}）· {esc(cur_dy.get("shishen") or "")}</span></div>'
        f'<div class="kv"><span class="k">流年</span><span>{esc(ln.get("year") or "")} 年 '
        f'{esc(ln.get("ganzhi") or "")} · {esc(ln.get("shishen") or "")}</span></div>'
        f'<div class="kv"><span class="k">喜忌</span><span>喜 '
        f'<b class="ac">{esc(xi_s.replace(",", "、") or "—")}</b> · 忌 '
        f'<b>{esc(ji_s.replace(",", "、") or "—")}</b></span></div></div>'
        f'<div class="glass card"><div class="card-h"><h2>今日万年历</h2>'
        f'<span class="tag">{esc(cal.get("节气") or "")}</span></div>'
        f'<div class="calendar">'
        f'<div class="kv"><span class="k">干支</span><span><b>{esc(cal.get("干支年"))}</b>年 '
        f'<b>{esc(cal.get("干支月"))}</b>月 <b>{esc(cal.get("干支日"))}</b>日</span></div>'
        f'<div class="kv"><span class="k">节气</span><span>{esc(cal.get("节气"))} → '
        f'{esc(cal.get("下一节气"))}（还有 {esc(cal.get("距下一节气天"))} 天）</span></div>'
        f'<div class="kv"><span class="k">建除</span><span>{esc(cal.get("建除"))} · 值神 '
        f'{esc(cal.get("值神"))}（{esc(cal.get("值神吉凶"))}）</span></div>'
        f'<div class="kv"><span class="k">冲煞</span><span>冲{esc(cal.get("chong"))} 煞'
        f'{esc(cal.get("sha"))}</span></div>'
        f'<div class="kv"><span class="k">星宿</span><span>{esc(cal.get("星宿"))} · 月相 '
        f'{esc(cal.get("月相"))}</span></div>'
        f'<div class="kv"><span class="k">方位</span><span>财神 {esc(cal.get("财神方位"))} · '
        f'喜神 {esc(cal.get("喜神方位"))} · 福神 {esc(cal.get("福神方位"))}</span></div>'
        f'<div class="divider"></div>'
        f'<div class="yi-ji">'
        f'<div><label>宜</label><div>'
        + "".join(f'<span class="pill good">{esc(x)}</span>'
                  for x in (cal.get("yi") or [])[:6]) +
        f'</div></div><div><label>忌</label><div>'
        + "".join(f'<span class="pill bad">{esc(x)}</span>'
                  for x in (cal.get("ji") or [])[:6])
        + f'</div></div></div></div></div></div>'
        f'<div class="glass card" style="margin-bottom:16px">{dual}</div>'
        f'<div class="glass card">{gz_bars}</div>')

    # ---- 大六壬 + 塔罗 ----
    sc = cast.get("san_chuan", {}) or {}
    trans = []
    for k in ("初傳", "中傳", "末傳"):
        v = sc.get(k)
        if not v:
            continue
        parts = list(v) + ["", "", "", ""]
        trans.append(f'<div class="kv"><span class="k">{esc(k)}</span>'
                     f'<span>{esc(parts[0])} · {esc(parts[1])} · {esc(parts[2])}</span></div>')
    tarot = r.get("tarot") or []
    cast_card = _card(
        "大六壬课", esc(cast.get("jieqi") or ""),
        f'<div class="kv"><span class="k">起课</span><span>'
        f'{esc(cast.get("day_ganzhi"))}日 {esc(cast.get("hour_ganzhi"))}时 · '
        f'农历{esc(cast.get("cmonth"))}</span></div>'
        f'<div class="kv"><span class="k">课体</span><span>'
        f'{"、".join(cast.get("geju", []) or []) or "不显"}</span></div>'
        f'<div class="divider"></div>{"".join(trans) or "<div class=\"empty\">无三传</div>"}'
        f'<div class="note good"><h4>小六壬简断</h4>'
        f'{esc(cast.get("xiaoliuren_brief", ""))}</div>')
    tarot_card = _card(
        "塔罗牌象", f"{len(tarot)} 张",
        _tarot_cards(tarot) or '<div class="empty">本次未抽牌</div>')
    extra_section = _section(
        "课象 · 牌象",
        "算分时这两块已按权重计入「课象分 / 牌象微调」",
        f'<div class="grid cols2">{cast_card}{tarot_card}</div>')

    # ---- 今日速览（★ 2026-12-06）：★ 首屏 4 条要点，★ 不用往下滚
    #   用户：★「日报的排版也很粗糙，很多地方都是空白的，要彻底大修」
    #   → ★ 首屏给「一句话结论 + 最强/最弱 + 宜忌 + 时辰」四条，★ 后面才是详图
    digest_items = []
    # ① 一句话结论
    digest_items.append({
        "k": "今日结论", "v": headline, "s": headline_sub,
        "cls": "good" if tv >= 70 else ("bad" if tv < 50 else "warn"),
    })
    # ② 最强维度 + 该做什么
    digest_items.append({
        "k": "最强 · " + str(strongest), "v": f"{_fmt_num(sv)} 分",
        "s": do_txt, "cls": "good",
    })
    # ③ 最弱维度 + 该避什么
    digest_items.append({
        "k": "最弱 · " + str(weakest), "v": f"{_fmt_num(wv)} 分",
        "s": avoid_txt, "cls": "bad" if wv < 55 else "warn",
    })
    # ④ 宜 / 忌（取万年历的）
    _yi = list(cal.get("yi") or [])[:3]
    _ji = list(cal.get("ji") or [])[:3]
    digest_items.append({
        "k": "宜 / 忌",
        "v": ("、".join(_yi) or "—") if _yi else "—",
        "s": ("忌 " + "、".join(_ji)) if _ji else "无特殊忌讳",
        "cls": "",
    })
    digest = '<div class="digest">' + "".join(
        '<div class="digest-i {cls}"><div class="d-k">{k}</div>'
        '<div class="d-v {cls}">{v}</div><div class="d-s">{s}</div></div>'.format(
            cls=d.get("cls", ""), k=esc(d.get("k", "")), v=esc(d.get("v", "")),
            s=esc(d.get("s", "")))
        for d in digest_items) + '</div>'

    # ---- 区块锚点导航（★ 2026-12-06）----
    #   日报有 8 个大区块、★ 近 7000px 高，★ 没有导航就得一直滚。
    #   ★ 锚点用 _section 里已经写好的 id="sec-<标题>"。
    _anchor_items = [
        ("六维运势", "sec-六维运势"),
        ("AI 详细解读", "sec-AI 详细解读"),
        ("走势与热力", "sec-走势与热力"),
        ("命盘 · 大运 · 流年", "sec-命盘 · 大运 · 流年"),
        ("课象 · 牌象", "sec-课象 · 牌象"),
    ]
    anchors = ('<div class="sec-nav">' + "".join(
        f'<a class="sec-nav-i" href="#{esc(aid)}">{esc(label)}</a>'
        for label, aid in _anchor_items) + '</div>')

    return f"""{hero}{tabs}{anchors}{digest}{kpis}{six_section}{ai_section}{trend_section}{mingpan}{extra_section}"""


# ---------------------------------------------------------------- 占卜置信度

def _divine_confidence(r: dict[str, Any]) -> tuple[float, str, list[str]]:
    """算「象的清晰度」（0–100），确定性：只看结果内容，不看随机。

    逻辑：象越单刀直入（动爻得中、体用关系明确、逆位少、课体不杂）分越高；
    象多解（动爻在初/上、体用相克、逆位多、课体杂）分越低。
    """
    system = r.get("system") or ""
    score = 60.0
    why: list[str] = []

    if system == "bagua":
        b = r.get("本卦") or {}
        gk = str((r.get("五行生克") or {}).get("本卦") or "")
        mv = int(_num(r.get("moving_yao")))
        score = 62
        if mv in (2, 5):
            score += 7
            why.append(f"动爻在{mv}爻（得中），象意集中")
        elif mv in (1, 6):
            score -= 7
            why.append(f"动爻在{mv}爻（初/上，位偏），象意两头摆")
        if "克上" in gk:
            score += 6
            why.append("本卦「下克上」，事有明确阻力点")
        elif "生" in gk:
            score += 4
            why.append("本卦上下相生，卦气顺")
        if "阻力" in gk or "耗" in gk:
            score -= 5
            why.append("卦气有耗泄，事需借力")
        if (r.get("变卦") or {}).get("name"):
            score += 5
            why.append("有变卦可看终局，前后两段清楚")
        if not b.get("卦辞"):
            score -= 5
    elif system == "yijing":
        score = 60
        mv = _moving_index(r.get("动爻", ""))
        if mv in (2, 5):
            score += 7
            why.append(f"动爻{mv}位得中")
        elif mv in (1, 6):
            score -= 6
            why.append("动爻在初/上，事情还在边角")
        if r.get("变卦"):
            score += 5
            why.append("有变卦，能看出走向")
        if r.get("大象"):
            score += 4
            why.append("大象辞明确，可直接对号")
    elif system == "meihua":
        ti = r.get("体用生克") or {}
        rel = str(ti.get("关系") or "")
        score = 58
        if "比和" in rel:
            score += 14
            why.append("体用比和，象最直")
        elif "用生体" in rel:
            score += 12
            why.append("用生体，外力来助，结论偏正面")
        elif "体克用" in rel:
            score += 5
            why.append("体克用，虽费力但可控")
        elif "体生用" in rel:
            score -= 8
            why.append("体生用，泄气，投入大于回报")
        elif "用克体" in rel:
            score -= 14
            why.append("用克体，逆势，宜退不宜进")
        if r.get("变卦"):
            score += 5
            why.append("有变卦，可看后续")
    elif system == "liuren":
        score = 56
        tr = r.get("三传") or []
        if len(tr) >= 3:
            score += 10
            why.append("三传齐全，事有始中终三段")
        ge = r.get("格局") or []
        if len(ge) <= 2:
            score += 6
            why.append(f"课体 {('、'.join(ge) or '简')}，不杂")
        else:
            score -= 4
            why.append(f"课体 {len(ge)} 格并见，象有交叉")
        if r.get("降级"):
            score -= 12
            why.append("本课为降级推算，精度打折")
    elif system == "tarot":
        score = 60
        rev = int(_num(r.get("逆位数")))
        if rev == 0:
            score += 12
            why.append("全正位，牌意一致")
        elif rev == 1:
            score += 4
            why.append("一张逆位，提示一处卡点")
        elif rev >= 3:
            score -= 10
            why.append(f"{rev} 张逆位，阻力分散")
        el = r.get("元素统计") or {}
        if el:
            mx = max(_num(v) for v in el.values()) if el else 0
            tot = sum(_num(v) for v in el.values()) or 1
            if mx / tot >= 0.5:
                score += 6
                why.append(f"主导元素 {r.get('主导元素') or ''} 过半，主题集中")
    elif system == "astro":
        score = 62
        asp = r.get("相位") or []
        score += min(8, len(asp) * 1.5)
        if asp:
            why.append(f"取到 {len(asp)} 组主要相位")
        else:
            why.append("只取到落座，相位不足")

    # 有明确提问加一点（所问越具体，象越容易落到一处）
    if str(r.get("question") or "").strip():
        score += 3
        why.append("有明确所问，解读可落在具体事上")
    else:
        score -= 3
        why.append("未填所问，只能给泛象")

    score = max(5.0, min(98.0, score))
    label = ("象意明确" if score >= 78 else
             "象较明确" if score >= 62 else
             "象有歧义" if score >= 46 else "象多解，宜再问")
    return round(score, 0), label, why


# ---------------------------------------------------------------- 占卜页

def divine_view(results: list[dict[str, Any]], system: str,
                question: str, date_str: str,
                numbers: str, spread: str, method: str) -> str:
    sys_cards = "".join(
        f'<div class="tab{" on" if k == system else ""}" data-sys="{esc(k)}">'
        f'{esc(meta["cn"])}</div>' for k, meta in D.SYSTEMS.items())
    opts = "".join(
        f'<option value="{k}"{" selected" if k == spread else ""}>{esc(v["name"])}</option>'
        for k, v in D.TAROT_SPREADS.items())
    cur_meta = D.SYSTEMS.get(system, {})
    form = f"""
<div class="glass card" style="margin-bottom:20px">
  <div class="card-h"><h2>发起占卜</h2>
    <span class="tag">确定性算法 · 同输入同结果</span></div>
  <div class="tabs" style="margin-bottom:14px">{sys_cards}</div>
  <div class="formrow">
    <label style="flex:0 0 44px">所问</label>
    <input id="q" value="{esc(question)}" placeholder="例如：下个月该不该接这个项目"
      style="flex:1;min-width:240px">
  </div>
  <div class="formrow">
    <label style="flex:0 0 44px">日期</label>
    <input id="d" type="date" value="{esc(date_str)}" style="width:158px">
    <label style="flex:0 0 44px">数字</label>
    <input id="n" value="{esc(numbers)}" placeholder="两个数字，空则按日期起卦"
      style="width:196px">
    <label style="flex:0 0 44px">牌阵</label>
    <select id="s" style="width:158px">{opts}</select>
    <label style="flex:0 0 44px">起卦</label>
    <select id="m" style="width:118px">
      <option value="time"{" selected" if method == "time" else ""}>时间起卦</option>
      <option value="number"{" selected" if method == "number" else ""}>数字起卦</option>
    </select>
    <button id="go" type="button">起 卦</button>
  </div>
  <div class="divine-status" id="divine-status" role="status" aria-live="polite" hidden></div>
  <div class="hint">当前体系 <b>{esc(cur_meta.get("cn", system))}</b>：
    {esc(cur_meta.get("desc", ""))}<br>
    数字起卦：第一个数取上卦、第二个数取下卦，和取动爻；
    时间起卦：年支序+月+日 取上卦，再加时支序取下卦与动爻。</div>
</div>
<script>
/* ★ 2026-12-04 整改：起卦流程的状态反馈 + 参数不残留 */
(function(){{
  var SYS = '{esc(system)}';   /* ★ 2026-12-04：原来漏了引号 → ReferenceError: bagua is not defined */
  var btn = document.getElementById('go');
  var statusEl = document.getElementById('divine-status');

  /* 只带白名单参数 —— 不残留 go=1，也不带上一个视图的 query */
  function collect(sys){{
    var p = new URLSearchParams();
    p.set('system', sys);
    p.set('q', document.getElementById('q').value || '');
    p.set('date', document.getElementById('d').value || '');
    p.set('numbers', document.getElementById('n').value || '');
    p.set('spread', document.getElementById('s').value || '');
    p.set('method', document.getElementById('m').value || '');
    return p;
  }}

  function setStatus(txt, kind){{
    if (!statusEl) return;
    statusEl.textContent = txt || '';
    statusEl.className = 'divine-status' + (kind ? ' ' + kind : '');
    statusEl.hidden = !txt;
  }}

  function setBusy(on){{
    if (!btn) return;
    btn.disabled = !!on;
    btn.textContent = on ? '起卦中…' : '起 卦';
    btn.classList.toggle('is-busy', !!on);
    document.querySelectorAll('[data-sys]').forEach(function(b){{ b.classList.toggle('is-busy', !!on); }});
  }}

  function cast(sys){{
    if (btn && btn.disabled) return;
    setBusy(true);
    setStatus('正在起卦并生成解读，请稍候…', 'busy');
    var p = collect(sys);
    p.set('go', '1');
    /* ★ 2026-12-04：一次起卦只打一次请求。
       原来这里先 fetch('/divine?...go=1')，拿到页面后又
       location.replace('/divine?...go=1') —— **go=1 被请求了两次**，
       服务端起了两卦、落了两条库记录（实测 id 465/466 同秒同题）。
       → 只发一次请求，用 location.replace 整页跳到服务端的 302 目标。
       location.replace 不新增历史记录，用户点「后退」不会被这一卦卡住；
       服务端 302 会把 go=1 换成 cast=<id>，地址栏干净、刷新不会重复起卦。 */
    location.replace(window.__FORTUNE_BASE__ + '/divine?' + p.toString());
  }}

  /* 体系小页签：只切换体系并高亮，**不立即起卦**
     （原来点一下就写一条起卦记录，误触即入库） */
  document.querySelectorAll('[data-sys]').forEach(function(b){{
    b.addEventListener('click', function(){{
      document.querySelectorAll('[data-sys]').forEach(function(x){{ x.classList.remove('on'); }});
      b.classList.add('on');
      SYS = b.dataset.sys;
      setStatus('已选「' + b.textContent.trim() + '」，点「起卦」开始', 'info');
    }});
  }});

  if (btn) btn.addEventListener('click', function(){{
    var on = document.querySelector('[data-sys].on');
    cast(on ? on.dataset.sys : SYS);
  }});
}})();
</script>
"""

    body = form
    for r in results:
        body += _divination_card(r)
    if not results:
        cards = "".join(
            f'<div class="cardpos"><div class="ph">{esc(m["cn"])}</div>'
            f'<div class="pm">{esc(m.get("desc", ""))}</div></div>'
            for m in D.SYSTEMS.values())
        body += ('<div class="glass card"><div class="card-h"><h2>六术各算什么</h2>'
                 '<span class="tag">选一个体系，填所问，点「起卦」</span></div>'
                 f'<div class="grid cols3">{cards}</div></div>')
    return body


def _divination_card(r: dict[str, Any]) -> str:
    from . import charts as C

    if r.get("error"):
        return (f'<div class="glass card" style="margin-bottom:20px">'
                f'<div class="banner err">「{esc(r.get("system_cn"))}」起卦失败：'
                f'{esc(r.get("error"))}</div></div>')

    sysname = r.get("system_cn", r.get("system", ""))
    interp = r.get("interpretation") or ""
    interp_key = r.get("interp_key") or ""
    summary = r.get("摘要") or ""
    chart_html = ""
    body = ""
    basis = ""

    conf, conf_label, conf_why = _divine_confidence(r)

    if r.get("system") == "bagua":
        b = r.get("本卦", {}) or {}
        c = r.get("变卦", {}) or {}
        chart_html = C.hexagram(b.get("上卦", ""), b.get("下卦", ""),
                                int(_num(r.get("moving_yao"))),
                                (c.get("上卦") or "") + (c.get("下卦") or ""),
                                "卦象（动爻已朱标）")
        body = f"""
<div class="grid cols3" style="margin-bottom:14px">
  <div class="cardpos"><div class="ph">本卦</div><div class="pn">{esc(b.get("name"))}</div>
    <div class="pm">上{esc(b.get("上卦"))}{esc(b.get("上卦象"))} · 下{esc(b.get("下卦"))}{esc(b.get("下卦象"))}</div>
    <div class="pk"><span class="pill">上 {esc(b.get("上卦五行"))}</span>
      <span class="pill">下 {esc(b.get("下卦五行"))}</span>
      <span class="pill ink">{esc(b.get("先天卦"))}</span></div>
    <div class="pm" style="margin-top:8px">卦辞：{esc(b.get("卦辞"))}</div></div>
  <div class="cardpos"><div class="ph">互卦 / 变卦</div>
    <div class="pn">{esc(r.get("互卦"))} → {esc(c.get("name"))}</div>
    <div class="pm">动爻：{esc(r.get("moving_yao_name"))}</div>
    <div class="pk"><span class="pill ink">{esc(r.get("卦宫"))}</span></div>
    <div class="pm" style="margin-top:8px">本卦五行：{esc((r.get("五行生克") or {}).get("本卦"))}<br>
      变卦五行：{esc((r.get("五行生克") or {}).get("变卦"))}</div></div>
  <div class="cardpos"><div class="ph">起卦</div><div class="pn">{esc(r.get("method"))}</div>
    <div class="pm">数字 {esc(r.get("numbers"))}</div>
    <div class="pm" style="margin-top:8px">上卦数 {esc(b.get("上卦数"))} ·
      下卦数 {esc(b.get("下卦数"))} · 动爻 {esc(r.get("moving_yao"))}</div></div>
</div>
<div class="yaoline">
  {"".join(f'<div class="yao"><span class="sym {"yang" if x == "阳" else "yin"}">{"━" if x == "阳" else "╋"}</span><span class="pos">第 {i + 1} 爻</span><span class="txt">{"◀ 动爻" if (i + 1) == int(_num(r.get("moving_yao"))) else ""}</span></div>' for i, x in enumerate(b.get("六爻", []) or []))}
</div>
<div class="note good"><h4>象辞</h4>{esc(b.get("象辞"))}</div>
<div class="note"><h4>建议</h4>{esc(b.get("建议"))}</div>
"""
        basis = (f'断卦依据：本卦「{esc(b.get("name"))}」{esc(b.get("卦辞"))}；'
                 f'动{esc(r.get("moving_yao_name"))}，变{esc(c.get("name"))}；'
                 f'{esc((r.get("五行生克") or {}).get("本卦"))}，'
                 f'{esc((r.get("五行生克") or {}).get("变卦"))}。')

    elif r.get("system") == "yijing":
        up, low = _trigram_of_hex(r.get("本卦", ""))
        cup, clow = _trigram_of_hex(r.get("变卦", ""))
        chart_html = C.hexagram(up, low, _moving_index(r.get("动爻", "")),
                                cup + clow, "卦象（动爻已朱标）")
        body = f"""
<div class="grid cols3" style="margin-bottom:14px">
  <div class="cardpos"><div class="ph">本卦</div><div class="pn">{esc(r.get("本卦"))}</div>
    <div class="pm">上{esc(r.get("上卦"))} · 下{esc(r.get("下卦"))}</div>
    <div class="pk"><span class="pill">{esc(r.get("卦宫"))}</span>
      <span class="pill ink">第 {esc(r.get("卦序"))} 卦</span></div>
    <div class="pm" style="margin-top:8px">卦辞：{esc(r.get("卦辞"))}</div></div>
  <div class="cardpos"><div class="ph">动爻 / 变卦</div>
    <div class="pn">{esc(r.get("动爻"))} 动 → {esc(r.get("变卦"))}</div>
    <div class="pm">变卦卦辞：{esc(r.get("变卦卦辞"))}</div></div>
  <div class="cardpos"><div class="ph">起卦</div><div class="pn">数字 {esc(r.get("numbers"))}</div>
    <div class="pm">动爻按两数之和取六余，余零作六</div></div>
</div>
<div class="yaoline">
  {"".join(f'<div class="yao"><span class="sym {"yang" if y["阴阳"] == "阳" else "yin"}">{"━" if y["阴阳"] == "阳" else "╋"}</span><span class="pos">{esc(y["位"])}</span><span class="txt">{"◀ 动" if y.get("动") else ""}</span></div>' for y in (r.get("六爻") or []))}
</div>
<div class="note good"><h4>大象</h4>{esc(r.get("象辞"))}</div>
"""
        basis = (f'断卦依据：本卦「{esc(r.get("本卦"))}」{esc(r.get("卦辞"))}，'
                 f'{esc(r.get("动爻"))}动变「{esc(r.get("变卦"))}」；'
                 f'大象「{esc(r.get("大象"))}」。')

    elif r.get("system") == "liuren":
        sg = r.get("三宫", {}) or {}
        tr = r.get("三传", []) or []
        body = f"""
<div class="grid cols2" style="margin-bottom:14px">
  <div class="cardpos"><div class="ph">起课</div>
    <div class="pn">{esc(r.get("节气"))} · {esc(r.get("日干支"))}日 {esc(r.get("时干支"))}时</div>
    <div class="pm">农历{esc(r.get("农历月"))} · 课体
      {"、".join(r.get("格局", []) or []) or "不显"} · 日马 {esc(r.get("日马") or "—")}</div>
    {"".join(f'<div class="kv" style="margin-top:8px"><span class="k">{esc(k)}</span><span>{esc(v.get("干支"))} · {esc(v.get("天将"))} · {esc(v.get("六亲"))}</span></div>' for k, v in sg.items())}</div>
  <div class="cardpos"><div class="ph">三传</div>
    {"".join(f'<div class="kv"><span class="k">{esc(t.get("位"))}</span><span>{esc(t.get("地支"))} · {esc(t.get("天将"))} · {esc(t.get("六亲"))}</span></div><div class="tiny" style="margin:-3px 0 8px 76px">{esc(t.get("含义"))}</div>' for t in tr)}</div>
</div>
<div class="note good"><h4>小六壬简断</h4>{esc(r.get("小六壬简断"))}</div>
"""
        basis = (f'断课依据：{esc(r.get("日干支"))}日{esc(r.get("时干支"))}时起课，'
                 f'课体 {"、".join(r.get("格局", []) or []) or "不显"}，'
                 f'三传 {esc(" → ".join(str(t.get("地支")) for t in tr))}。')

    elif r.get("system") == "meihua":
        ti = r.get("体用生克", {}) or {}
        body_el = (r.get("体卦") or {}).get("五行", "")
        use_el = (r.get("用卦") or {}).get("五行", "")
        good = ti.get("吉凶") != "凶"
        chart_html = C.ti_yong_graph(
            (r.get("体卦") or {}).get("卦", ""), (r.get("用卦") or {}).get("卦", ""),
            body_el, use_el, ti.get("关系", ""), good, "体用生克关系图")
        body = f"""
<div class="grid cols3" style="margin-bottom:14px">
  <div class="cardpos"><div class="ph">本卦 / 互卦</div>
    <div class="pn">{esc(r.get("本卦"))}</div>
    <div class="pm">互卦 {esc(r.get("互卦"))} · 变卦 {esc(r.get("变卦"))}</div>
    <div class="pk"><span class="pill">动爻 {esc(r.get("动爻"))}</span></div></div>
  <div class="cardpos"><div class="ph">体卦 · 自身</div>
    <div class="pn">{esc((r.get("体卦") or {}).get("卦"))}（{esc(body_el)}）</div>
    <div class="pm">体为不动之卦，代表自己这一方</div></div>
  <div class="cardpos"><div class="ph">用卦 · 所问</div>
    <div class="pn">{esc((r.get("用卦") or {}).get("卦"))}（{esc(use_el)}）</div>
    <div class="pm">用为动之卦，代表所问之事</div></div>
</div>
<div class="note {'good' if ti.get('吉凶') == '吉' else ('warn' if ti.get('吉凶') == '凶' else '')}">
  <h4>体用生克 · {esc(ti.get("关系"))} · {esc(ti.get("吉凶"))}</h4>
  {esc(ti.get("结论"))}<br>{esc(ti.get("释义"))}</div>
<div class="tiny">起卦：{esc(r.get("起卦"))}</div>
"""
        basis = (f'断卦依据：体{esc(body_el)}、用{esc(use_el)}，'
                 f'{esc(ti.get("关系"))}（{esc(ti.get("吉凶"))}）。')

    elif r.get("system") == "tarot":
        chart_html = C.tarot_spread(r.get("牌位", []) or [], "牌阵分布")
        body = f"""
<div class="grid cols3" style="margin-bottom:14px">
  {"".join(f'<div class="cardpos"><div class="ph">{esc(p.get("位置"))}</div><div class="pn">{esc(p.get("牌"))}</div><div class="tiny">{esc(p.get("正逆位"))} · {esc(p.get("花色"))}</div><div class="pk">{"".join(f"<span class=pill ink>{esc(k)}</span>" for k in (p.get("关键词") or [])[:4])}</div><div class="pm" style="margin-top:8px">{esc(p.get("提示"))}</div></div>' for p in (r.get("牌位") or []))}
</div>
<div class="kv"><span class="k">牌阵</span><span>{esc(r.get("牌阵"))} · 主导元素
  {esc(r.get("主导元素"))} · 逆位 {esc(r.get("逆位数"))} 张</span></div>
<div class="tiny">抽牌种子：{esc(r.get("抽牌种子"))}（同种子同牌，可复现）</div>
"""
        basis = (f'断牌依据：{esc("；".join(str(p.get("位置")) + "·" + str(p.get("牌")) + str(p.get("正逆位")) for p in (r.get("牌位") or [])))}。')

    elif r.get("system") == "astro":
        body = f"""
<div class="grid cols3" style="margin-bottom:14px">
  <div class="cardpos"><div class="ph">太阳星座</div>
    <div class="pn">{esc((r.get("太阳星座") or {}).get("name"))}</div>
    <div class="pm">{esc((r.get("太阳星座") or {}).get("element"))}象 ·
      {esc((r.get("太阳星座") or {}).get("ruler"))}守护</div>
    <div class="pk">{"".join(f"<span class=pill ink>{esc(k)}</span>" for k in ((r.get("太阳星座") or {}).get("keywords") or []))}</div></div>
  <div class="cardpos"><div class="ph">上升 / 天顶</div>
    <div class="pn">{esc((r.get("上升星座") or {}).get("name"))} · {esc((r.get("天顶星座") or {}).get("name"))}</div>
    <div class="pm">上升看外在表现，天顶看事业方向</div></div>
  <div class="cardpos"><div class="ph">五行强弱</div>
    <div class="pn">{" · ".join(f"{k}{v}" for k, v in (r.get("五行强弱") or {}).items())}</div>
    <div class="pm">本命{esc((r.get("太阳星座") or {}).get("element"))}象为主调</div></div>
</div>
<div class="grid cols2">
  <div class="cardpos"><div class="ph">日月五星</div>
    {"".join(f'<div class="kv"><span class="k">{esc(p.get("行星"))}</span><span>{esc(p.get("落座"))} · {esc(p.get("解读"))}</span></div>' for p in (r.get("日月五星") or []))}</div>
  <div class="cardpos"><div class="ph">十二宫</div>
    <table><tbody>{"".join(f'<tr><td>{esc(h.get("宫"))}</td><td>{esc(h.get("宫主星"))}</td><td class="muted">{esc(h.get("领域"))}</td></tr>' for h in (r.get("宫位") or []))}</tbody></table></div>
</div>
"""
        basis = f'断象依据：太阳{esc((r.get("太阳星座") or {}).get("name"))}、上升{esc((r.get("上升星座") or {}).get("name"))}。'

    interp_html = (interp_panel(interp_key, "/api/interpretation", "AI 详细解读", interp)
                   if (interp or interp_key) else "")

    return f"""
<div class="hero hero-divine">
  <div>
    <div class="eyebrow">{esc(sysname)} · {esc(r.get("date"))} · {esc(r.get("method") or r.get("牌阵") or r.get("起卦") or "")}</div>
    <div class="fate-head">
      <span class="fate-grade">{esc(r.get("定档") or "中平")}</span>
      <span class="fate-line" style="margin:0">{esc(r.get("断语") or summary or "（本次无摘要）")}</span>
    </div>
    <p class="verdict-sub">{basis}</p>
    <div class="hero-chips">
      <span class="pill">所问：{esc(r.get("question") or "未指定")}</span>
      <span class="pill ink">确定性算法 · 同输入同结果</span>
    </div>
  </div>
  <div class="hero-right">{C.confidence_meter(conf, conf_label, conf_why)}</div>
</div>
<div class="grid cols2" style="margin-bottom:20px;align-items:start">
  <div class="glass card"><div class="card-h"><h2>象</h2>
    <span class="tag">图上每一个标都能对上文字</span></div>
    {chart_html or '<div class="empty">这个体系没有图形</div>'}</div>
  <div class="glass card"><div class="card-h"><h2>断</h2>
    <span class="tag">逐项拆开</span></div>{body}</div>
</div>
{interp_html}
<div style="height:20px"></div>
"""


def _trigram_of_hex(hex_name: str) -> tuple[str, str]:
    """从六十四卦名反推 (上卦, 下卦)。

    卦名首字 = 上卦之象，次字 = 下卦之象；纯卦是「X为Y」。
    """
    from .divinations import BAGUA_NATURE, _HEX_INDEX
    inv_nature = {v: k for k, v in BAGUA_NATURE.items()}
    name = str(hex_name or "").replace("卦", "")
    if not name:
        return "", ""
    if len(name) == 3 and name[1] == "为":
        tri = name[0]
        return tri, tri
    if len(name) >= 2:
        up = inv_nature.get(name[0])
        low = inv_nature.get(name[1])
        if up and low:
            return up, low
    for (u, lo), nm in _HEX_INDEX.items():
        if nm == name:
            return u, lo
    return "", ""


def _moving_index(yao_name: str) -> int:
    """爻名（初爻 / 上爻…）→ 序号（1–6）。"""
    m = {"初": 1, "二": 2, "三": 3, "四": 4, "五": 5, "上": 6}
    s = str(yao_name or "")
    for k, v in m.items():
        if k in s:
            return v
    return 0


# ---------------------------------------------------------------- 八字档案页

def _shishen_counts(pillars: dict[str, str], dayun: dict[str, Any] | None,
                    liunian: list[dict[str, Any]], year_now: int) -> dict[str, float]:
    """十神力量：本命四柱（干 1.0 / 支藏 0.6）+ 当前大运 + 近 3 年流年。"""
    dm = (pillars.get("day") or "")[:1]
    out: dict[str, float] = {}

    def add(name: str, w: float) -> None:
        if not name:
            return
        out[name] = round(out.get(name, 0.0) + w, 2)

    for pos in ("year", "month", "hour"):
        p = str(pillars.get(pos) or "")
        if len(p) >= 2:
            add(E.shishen_of(dm, p[0]), 1.0)
            for h in E.ZHI_HIDE.get(p[1], []):
                add(E.shishen_of(dm, h), 0.6)
    dp = str(pillars.get("day") or "")
    if len(dp) >= 2:
        for h in E.ZHI_HIDE.get(dp[1], []):
            add(E.shishen_of(dm, h), 0.8)
    for item in (dayun or {}).get("list", []) or []:
        s, e = item.get("start"), item.get("end")
        if s and e and year_now and s <= year_now <= e:
            add(E.shishen_of(dm, str(item.get("ganzhi") or "")[:1]), 2.0)
    for x in liunian:
        if year_now and abs(_num(x.get("year")) - year_now) <= 2 and dm:
            add(str(x.get("shishen") or ""), 0.5)
    return out


def bazi_view(profile: dict[str, Any], bazi: dict[str, Any] | None,
              profiles: list[dict[str, Any]] | None = None,
              recompute: dict[str, Any] | None = None,
              new_profile: bool = False) -> str:
    from . import charts as C

    profiles = profiles or []
    profile = profile or {}

    # ---- 命主切换 ----
    chips = []
    for p in profiles:
        on = " on" if (not new_profile and profile and p.get("id") == profile.get("id")) else ""
        star = " ★" if p.get("is_default") else ""
        chips.append(f'<div class="chip{on}" data-pid="{p.get("id")}">'
                     f'{esc(p.get("name"))}{esc(star)}</div>')
    chips.append('<div class="chip new" id="newp">＋ 新建命主</div>')
    switcher = f'<div class="chips">{"".join(chips)}</div>'

    if not profile and not new_profile:
        return switcher + ('<div class="glass card"><div class="empty">'
                           '<div class="empty-title">还没有命主档案</div>'
                           '<div class="empty-desc">命盘需要生辰（阳历年月日时）'
                           '与出生地来定真太阳时。<br>'
                           '填完会自动推算四柱、十神、五行与大运流年。</div>'
                           '<div class="empty-actions">'
                           '<button onclick="location.href=\'/bazi?new=1\'">新建命主</button>'
                           '</div></div></div>')

    pillars = (bazi or {}).get("pillars", {}) or {}
    wx = (bazi or {}).get("wuxing", {}) or {}
    rank = (bazi or {}).get("wuxing_rank", []) or []
    dayun = (bazi or {}).get("dayun", {}) or {}
    liunian = (bazi or {}).get("liunian", []) or []
    shishen = (bazi or {}).get("shishen", {}) or {}
    detail = (bazi or {}).get("wuxing_detail", {}) or {}
    if not detail and pillars.get("day"):
        # fortune_bazi 表没有 wuxing_detail 列 → 按本命四柱现算一份（确定性、很快）
        try:
            _wx0 = wx or E.pillar_wuxing(pillars)
            _de0 = ((bazi or {}).get("day_element")
                    or profile.get("day_element")
                    or E.GAN_WX.get(str(pillars.get("day") or "")[:1], ""))
            detail = E.wuxing_strength(_wx0, _de0, pillars).get("detail") or {}
        except Exception:       # noqa: BLE001
            detail = {}
    strength = (bazi or {}).get("strength", "") or profile.get("strength", "")
    dm = (bazi or {}).get("day_master", "") or profile.get("day_master", "")
    de = (bazi or {}).get("day_element", "") or profile.get("day_element", "")
    xi_s = profile.get("xi") or ""
    ji_s = profile.get("ji") or ""
    pid = profile.get("id") or 0
    this_year = int(__import__("datetime").date.today().year)

    # ---- hero：四柱 + 日主 ----
    if pillars:
        pillar_html = "".join(
            f'<div class="pillar"><div class="pos">{"年柱月柱日柱時柱"[("year","month","day","hour").index(k) * 2:("year","month","day","hour").index(k) * 2 + 2]}</div>'
            f'<div class="gz"><span class="g">{esc(v[0])}</span>{esc(v[1:])}</div>'
            f'<div class="wx">{esc(E.GAN_WX.get(v[0], ""))} · {esc(E.ZHI_WX.get(v[1:], ""))}</div>'
            f'<div class="ss">{esc(shishen.get({"year": "年干", "month": "月干", "hour": "时干"}.get(k, ""), "") if k != "day" else "日主")}</div>'
            f'<div class="hide">{esc("、".join(E.ZHI_HIDE.get(v[1:], []) or []))}</div></div>'
            for k, v in pillars.items() if v)

        # ★ 2026-11-30：hero 的结论改成**定性判断**，不是复述命盘。
        #   原来只有「乙木 日主 · 身弱 · 月令胎」—— 这是描述，不是结论。
        #   现在给出四段：定档 / 一句话定性 / 该走的路 / 该躲的，
        #   并且把喜忌神直接写进行动建议里。
        cur_dy_hero = ""
        _dy0 = dayun.get("list") or []
        if isinstance(_dy0, list):
            for _d in _dy0:
                if int(_d.get("age") or 0) >= 0 and int(_d.get("year") or 0) <= this_year:
                    cur_dy_hero = str(_d.get("ganzhi") or "")
                    break
            if not cur_dy_hero and _dy0:
                cur_dy_hero = str(_dy0[0].get("ganzhi") or "")
        v_name, v_line, v_road, v_avoid = fate_verdict(
            dm, de, strength, xi_s, ji_s, shishen, cur_dy_hero)

        hero = f"""
<div class="hero hero-bazi">
  <div>
    <div class="eyebrow">本命命盘 · {esc(profile.get("name") or "命主")} ·
      {esc(profile.get("gender") or "")}命</div>
    <div class="fate-head">
      <span class="fate-grade">{esc(v_name)}</span>
      <span class="fate-dm">{esc(dm)}{esc(de)}日主</span>
      <span class="fate-tag">{esc(strength or "旺衰待定")}</span>
      <span class="fate-tag">月令{esc((bazi or {}).get("season") or "—")}</span>
    </div>
    <p class="fate-line">{esc(v_line)}</p>
    <div class="fate-acts">
      <div class="fate-act do">
        <span class="act-k">宜</span>
        <span class="act-v">{esc(v_road)}</span>
      </div>
      <div class="fate-act dont">
        <span class="act-k">忌</span>
        <span class="act-v">{esc(v_avoid)}</span>
      </div>
    </div>
    <div class="grid cols4" style="gap:10px">{pillar_html}</div>
  </div>
  <div class="hero-right" style="gap:10px">
    <div style="display:flex;gap:8px;flex-wrap:wrap;justify-content:center">
      <span class="pill good">喜 {esc(xi_s.replace(",", "、") or "—")}</span>
      <span class="pill bad">忌 {esc(ji_s.replace(",", " ") or "—")}</span>
    </div>
    <div class="tiny" style="text-align:center;line-height:1.8">
      最旺 <b>{esc("、".join(rank[:2])) or "—"}</b><br>
      起运 {esc(dayun.get("start_age") or "—")} 岁 ·
      {esc(dayun.get("direction") or "")}<br>
      {esc(profile.get("birth_lunar") or "（未填生辰）")}
    </div>
  </div>
</div>"""

    # ---- 录入表单（JS 用占位符替换，避免 f-string 大括号地狱）----
    ts_sel = "1" if (profile.get("true_solar") or True) else "0"
    manual_checked = " checked" if (pillars and not profile.get("birth_date")) else ""
    form_tpl = """
<div class="glass formbox editbar" id="formbox" style="margin-bottom:18px">
  <div class="banner ok" id="savedbanner" style="display:none">
    ✓ 已保存并重算：四柱 / 五行旺衰 / 喜用忌神 / 大运 / 流年 都按新填的生辰更新了。
  </div>
  <div class="banner err" id="errbanner" style="display:none"></div>
  <details class="formbox" __OPEN__ open>
    <summary>八字信息录入 <span class="summary-hint">
      · 填生辰 → 保存 → 自动重算四柱 / 大运 / 流年</span>
      <span class="edit-badge">修改档案</span></summary>
    <div class="body">
      <div class="formrow">
        <label style="flex:0 0 44px">姓名</label>
        <input id="p_name" value="__NAME__" style="width:120px">
        <label style="flex:0 0 44px">性别</label>
        <select id="p_gender" style="width:78px">
          <option value="男"__SEL_M__>男</option>
          <option value="女"__SEL_F__>女</option>
        </select>
        <label style="flex:0 0 60px">默认命主</label>
        <input id="p_def" type="checkbox"__DEF__>
        <span class="tiny">（多命主时可指定默认）</span>
      </div>
      <div class="formrow">
        <label style="flex:0 0 44px">阳历</label>
        <input id="p_bd" type="date" value="__BD__" style="width:158px">
        <label style="flex:0 0 44px">时辰</label>
        <input id="p_bt" type="time" value="__BT__" style="width:112px">
        <label style="flex:0 0 52px">出生地</label>
        <input id="p_bp" value="__BP__" placeholder="如：浙江省杭州市，或直接填经度 120.15"
          style="flex:1;min-width:240px">
        <label style="flex:0 0 66px">真太阳时</label>
        <select id="p_ts" style="width:88px">
          <option value="1"__TS1__>校正</option>
          <option value="0"__TS0__>不校正</option>
        </select>
      </div>
      <div class="formrow">
        <label style="flex:0 0 44px">农历</label>
        <input id="p_bl" value="__BL__" placeholder="填阳历后自动生成" style="width:210px">
        <label style="flex:0 0 44px">备注</label>
        <input id="p_note" value="__NOTE__" style="flex:1;min-width:160px">
      </div>
      <div class="formrow">
        <label style="flex:0 0 44px">四柱</label>
        <input id="p_by" value="__BY__" placeholder="年柱" style="width:78px">
        <input id="p_bm" value="__BM__" placeholder="月柱" style="width:78px">
        <input id="p_bd2" value="__BD2__" placeholder="日柱" style="width:78px">
        <input id="p_bh" value="__BH__" placeholder="时柱" style="width:78px">
        <label style="flex:0 0 auto;display:flex;align-items:center;gap:7px;cursor:pointer">
          <input id="p_manual" type="checkbox"__MANUAL__>
          <span class="tiny">以手工四柱为准（不按生辰重推）</span></label>
      </div>
      <div class="formrow save-row">
        <button id="save">保存并重算</button>
        <button id="preview" class="ghost">先试算（不保存）</button>
        <span class="tiny" id="saveresult"></span>
      </div>
      <div class="hint">
        · 填<b>阳历出生日期 + 时辰 + 出生地</b> → 按<b>节气换月</b>推四柱，
          并做<b>真太阳时校正</b>（经度时差 + 均时差）定时辰；<br>
        · 保存后<b>自动重算</b>四柱 / 五行旺衰 / 喜用忌神 / 大运（起运岁数 + 顺逆排）/ 流年，
          并按原档案大运做<b>逐项对照</b>；<br>
        · 想保留手工录的四柱不被生辰覆盖，勾上「以手工四柱为准」；<br>
        · 多命主（自己、家人）用上方标签切换。
      </div>
      <div id="pv" style="margin-top:10px"></div>
    </div>
  </details>
</div>
<script>
(function(){
  var PID = __PID__;
  function v(id){ var e = document.getElementById(id); return e ? e.value : ''; }
  function ck(id){ var e = document.getElementById(id); return e ? e.checked : false; }
  function collect(){
    return {
      profile_id: PID,
      name: v('p_name') || '命主',
      gender: v('p_gender'),
      is_default: ck('p_def') ? 1 : 0,
      birth_date: v('p_bd'),
      birth_time: v('p_bt'),
      birth_place: v('p_bp'),
      birth_lunar: v('p_bl'),
      true_solar: v('p_ts') === '1',
      manual_pillars: ck('p_manual') ? 1 : 0,
      bazi_year: v('p_by'),
      bazi_month: v('p_bm'),
      bazi_day: v('p_bd2'),
      bazi_hour: v('p_bh'),
      note: v('p_note')
    };
  }
  function showErr(msg){
    var b = document.getElementById('errbanner');
    b.style.display = 'flex'; b.textContent = '✗ ' + msg;
  }
  var btn = document.getElementById('save');
  btn.addEventListener('click', function(){
    var data = collect();
    if (!data.birth_date && !data.bazi_day) {
      showErr('请至少填阳历出生日期，或手工填日柱');
      return;
    }
    btn.disabled = true;
    var old = btn.textContent;
    btn.textContent = '保存中…';
    document.getElementById('saveresult').textContent = '正在保存并重算四柱 / 大运 / 流年…';
    fetch('/api/profile', {method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify(data)})
      .then(function(r){ return r.json(); })
      .then(function(j){
        btn.disabled = false; btn.textContent = old;
        if (!j.ok) {
          document.getElementById('saveresult').textContent = '';
          showErr(j.error || '保存失败');
          return;
        }
        document.getElementById('saveresult').textContent = '保存成功，正在刷新…';
        var q = '?pid=' + (j.profile_id || PID) + '&saved=1';
        location.href = window.__FORTUNE_BASE__ + '/bazi' + q;
      })
      .catch(function(e){
        btn.disabled = false; btn.textContent = old;
        document.getElementById('saveresult').textContent = '';
        showErr('网络错误：' + e);
      });
  });
  document.getElementById('preview').addEventListener('click', function(){
    var data = collect();
    if (!data.birth_date) { showErr('试算需要先填阳历出生日期'); return; }
    var el = document.getElementById('pv');
    el.innerHTML = '<div class="interp pending"><span class="spin v5-spin"></span>' +
      '<span>正在试算…</span></div>';
    fetch('/api/recompute', {method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify(data)})
      .then(function(r){ return r.json(); })
      .then(function(j){
        if (!j.ok) {
          el.innerHTML = '<div class="banner err">试算失败：' + (j.error || '') + '</div>';
          return;
        }
        var d = j.recompute || {};
        var c = d['对照'] || {};
        var p4 = d['四柱'] || {};
        var ok = c['一致'];
        var dif = (c['差异'] || []).map(function(x){ return '<li>' + x + '</li>'; }).join('');
        el.innerHTML = '<div class="interp"><h4>试算结果 · ' +
          (ok ? '<span class="pill good">与原档案大运一致</span>'
              : '<span class="pill bad">与原档案有差异</span>') +
          '</h4><div class="body">' +
          '<p>四柱：' + ['year','month','day','hour'].map(function(k){
              return p4[k] ? '<b>' + p4[k] + '</b>' : ''; }).filter(Boolean).join(' ') + '</p>' +
          '<p>旺衰：' + (d['旺衰'] || '') + ' · 月令 ' + (d['月令'] || '') +
          ' · 喜 ' + (d['喜用'] || []).join('、') + ' · 忌 ' + (d['忌神'] || []).join('、') + '</p>' +
          '<p>真太阳时：' + ((d['真太阳时'] || {})['真太阳时'] || '—') +
          ' · 农历 ' + (d['农历'] || '—') + ' · 时辰 ' + (d['时辰'] || '—') + '</p>' +
          '<p>大运：' + ((d['大运'] || {})['direction'] || '') + ' · 起运 ' +
          ((d['大运'] || {})['start_age']) + ' 岁 · 参考节 ' +
          ((d['大运'] || {})['jieqi_ref'] || '—') + '</p>' +
          (ok ? '<p>✓ 四柱、五行、喜忌、大运逐项与原档案一致，算法相符。</p>'
              : '<ul style="margin:4px 0 0 16px">' + dif + '</ul>') +
          '</div></div>';
      })
      .catch(function(e){
        el.innerHTML = '<div class="banner err">试算失败：' + e + '</div>';
      });
  });
  document.querySelectorAll('[data-pid]').forEach(function(t){
    t.addEventListener('click', function(){ location.href = window.__FORTUNE_BASE__ + '/bazi?pid=' + t.dataset.pid; });
  });
  var np = document.getElementById('newp');
  if (np) np.addEventListener('click', function(){ location.href = window.__FORTUNE_BASE__ + '/bazi?new=1'; });
  if (/(^|[?&])saved=1/.test(location.search)) {
    var b = document.getElementById('savedbanner');
    if (b) b.style.display = 'flex';
  }
})();
</script>
"""
    have_birth = bool(profile.get("birth_date") or new_profile)
    form = (form_tpl
            .replace("__OPEN__", "open")
            .replace("__PID__", str(pid))
            .replace("__NAME__", esc(profile.get("name") or "命主"))
            .replace("__SEL_M__", " selected" if (profile.get("gender") or "男") == "男" else "")
            .replace("__SEL_F__", " selected" if profile.get("gender") == "女" else "")
            .replace("__DEF__", " checked" if profile.get("is_default") or new_profile else "")
            .replace("__BD__", esc(profile.get("birth_date") or ""))
            .replace("__BT__", esc(profile.get("birth_time") or ""))
            .replace("__BP__", esc(profile.get("birth_place") or ""))
            .replace("__BL__", esc(profile.get("birth_lunar") or ""))
            .replace("__NOTE__", esc(profile.get("note") or ""))
            .replace("__TS1__", " selected" if profile.get("true_solar") or not profile.get("id") else "")
            .replace("__TS0__", " selected" if profile.get("id") and not profile.get("true_solar") else "")
            .replace("__BY__", esc(profile.get("bazi_year") or pillars.get("year") or ""))
            .replace("__BM__", esc(profile.get("bazi_month") or pillars.get("month") or ""))
            .replace("__BD2__", esc(profile.get("bazi_day") or pillars.get("day") or ""))
            .replace("__BH__", esc(profile.get("bazi_hour") or pillars.get("hour") or ""))
            .replace("__MANUAL__", manual_checked))

    if not pillars:
        return switcher + form + (
            '<div class="glass card"><div class="card-h"><h2>还没有命盘</h2>'
            '<span class="tag">填了生辰并保存，这里就会出现四柱 / 五行 / 大运 / 流年</span>'
            '</div><div class="empty">示例：阳历 1991-12-24 22:30，出生地「江苏南京」，'
            '保存后自动推出四柱并画出 16 张图里的八字部分。</div></div>')

    # ---- 重算对照 ----
    recompute_html = ""
    if recompute:
        cmpx = recompute.get("对照", {}) or {}
        ts = recompute.get("真太阳时", {}) or {}
        ok = cmpx.get("一致")
        badge = ('<span class="pill good">与原档案大运一致</span>' if ok
                 else '<span class="pill bad">与原档案有差异</span>')
        p4 = recompute.get("四柱") or {}
        diff_html = (f'<div class="tiny">四柱、五行旺衰、喜用忌神、大运（干支序列 + 起运岁数 + '
                     f'起止年份）逐项核对一致，说明算法与原档案相符。</div>' if ok else
                     f'<ul class="tiny" style="margin:6px 0 0 18px">'
                     + "".join(f'<li>{esc(x)}</li>' for x in (cmpx.get("差异") or []))
                     + '</ul>')
        recompute_html = f"""
<div class="glass card" style="margin-bottom:18px">
  <div class="card-h"><h2>按生辰重算的对照</h2>{badge}</div>
  <div class="grid cols4" style="gap:10px;margin-bottom:14px">
    {"".join(f'<div class="pillar"><div class="pos">{esc(k)}柱</div><div class="gz"><span class="g">{esc(str(v)[0])}</span>{esc(str(v)[1:])}</div></div>' for k, v in p4.items())}
  </div>
  <div class="kv"><span class="k">旺衰</span><span>{esc(recompute.get("旺衰"))} · 月令
    {esc(recompute.get("月令"))} · 喜 {"、".join(recompute.get("喜用") or []) or "—"} ·
    忌 {"、".join(recompute.get("忌神") or []) or "—"}</span></div>
  <div class="kv"><span class="k">真太阳时</span><span>{esc(ts.get("真太阳时") or "—")}
    <span class="muted">（{esc(ts.get("说明") or "")}）</span></span></div>
  <div class="kv"><span class="k">农历</span><span>{esc(recompute.get("农历") or "—")} ·
    时辰 {esc(recompute.get("时辰") or "—")}</span></div>
  <div class="kv"><span class="k">大运</span><span>
    {esc((recompute.get("大运") or {}).get("direction"))} · 起运
    {esc((recompute.get("大运") or {}).get("start_age"))} 岁
    （参考节 {esc((recompute.get("大运") or {}).get("jieqi_ref") or "—")}）</span></div>
  {diff_html}
</div>"""

    # ---- 五行三图 ----
    donut = C.wuxing_donut(wx, xi_s, ji_s, "本命五行分布") if wx else ""
    bars = C.wuxing_bars(wx, xi_s, ji_s, "五行强弱（喜用 / 忌神）") if wx else ""
    cycle = C.wuxing_cycle(wx, xi_s, ji_s, de,
                           "五行生克关系（谁生我、我克谁）") if wx else ""
    wx_html = "".join(
        f'<div class="dimrow"><span class="nm">{esc(k)}</span>'
        f'<span class="bar"><i style="width:{max(3, wx.get(k, 0) * 100 * 2.2):.0f}%"></i></span>'
        f'<span class="sc">{_fmt_num(wx.get(k, 0) * 100)}%</span></div>'
        for k in ["木", "火", "土", "金", "水"])

    wuxing_section = _section(
        "五行 · 旺衰 · 喜忌",
        f'帮身 {_pct(detail.get("帮身"))} · 耗身 {_pct(detail.get("耗身"))}',
        f'<div class="grid cols2" style="margin-bottom:16px">'
        f'<div class="glass card">{donut}</div>'
        f'<div class="glass card">{bars}</div></div>'
        # ★ v4：生克循环图与十神力量图并排，不再各占一整行
        f'<div class="grid cols2" style="margin-bottom:16px">'
        f'<div class="glass card">{cycle}</div>'
        # ★ 2026-12-04 排版整改：旺衰明细原来把「五行百分比条」和
        #   「十神四宫格」上下堆在一张半宽卡里 → 信息密度过高、挤成一团。
        #   → 卡内改成**左右分栏**：左「五行占比」五条，右「十神分类」四格，
        #     两栏各自独立留白，扫描路径从「上下找」变成「左右看」。
        f'<div class="glass card"><div class="card-h"><h2>旺衰明细</h2>'
        f'<span class="tag">五行占比 · 十神分类</span></div>'
        f'<div class="wx-split">'
        f'<div class="wx-split-col">'
        f'<div class="wx-split-t">五行占比</div>'
        f'<div class="wx-bars">{wx_html}</div>'
        f'</div>'
        f'<div class="wx-split-col">'
        f'<div class="wx-split-t">十神分类</div>'
        f'<div class="grid cols2 wx-ss-grid">'
        f'<div class="kpi wx-ss"><div class="v">'
        f'{_pct_1(detail.get("同类(比劫)"))}</div><div class="k">比劫</div></div>'
        f'<div class="kpi wx-ss"><div class="v">'
        f'{_pct_1(detail.get("印"))}</div><div class="k">印</div></div>'
        f'<div class="kpi wx-ss"><div class="v">'
        f'{_pct_1(detail.get("食伤"))}</div><div class="k">食伤</div></div>'
        f'<div class="kpi wx-ss"><div class="v">'
        f'{_pct_1(detail.get("官杀"))}</div><div class="k">官杀</div></div>'
        f'</div></div></div></div></div>')

    # ---- 十神 ----
    # （十神图放到「十神」那一节渲染，但要等 gz_bars 算出来才能并排，
    #   所以这里只先算 counts，section 挪到 gz_bars 之后。）
    counts = _shishen_counts(pillars, dayun, liunian, this_year)
    ss_chart = C.shishen_bars(counts, "十神力量分布（本命 + 当前大运 + 近 3 年流年）") if counts else ""

    # ---- 大运 / 流年 ----
    near = _near_years(liunian, this_year, span=7)
    favor = C.liunian_favor(liunian, xi_s, ji_s, de)
    try:
        birth_year = (int(str(profile.get("birth_date"))[:4]) if profile.get("birth_date")
                      else int(dayun.get("start_year") or 0) - int(dayun.get("start_age") or 0))
    except Exception:       # noqa: BLE001
        birth_year = 0

    def _favor_at(age: int):
        return favor.get(birth_year + int(age)) if birth_year else None

    dy_curve = C.dayun_curve(dayun.get("list") or [], this_year, _favor_at)
    dual = C.dayun_liunian_dual(dayun.get("list") or [], near, this_year, xi_s, ji_s, de)
    gz_bars = C.gan_zhi_bars(near, xi_s, ji_s, f"流年干支力量（近 {len(near)} 年）") if near else ""

    shishen_section = _section(
        "十神",
        f'年{esc(shishen.get("年干"))} · 月{esc(shishen.get("月干"))} · '
        f'时{esc(shishen.get("时干"))} · 日支藏干{"、".join(shishen.get("日支藏干") or []) or "—"}',
        # ★ v4：十神图与流年干支图并排 → 少一屏、图不再孤零零
        f'<div class="grid cols2">'
        f'<div class="glass card">{ss_chart}</div>'
        f'<div class="glass card">{gz_bars}</div></div>')

    dy_rows = "".join(
        f'<tr{" class=\"row-now\"" if (x.get("start") and x.get("end") and x["start"] <= this_year <= x["end"]) else ""}>'
        f'<td>{esc(x.get("ganzhi"))}</td><td>{esc(x.get("start"))}–{esc(x.get("end"))}</td>'
        f'<td>{esc(x.get("age_start"))}–{esc(x.get("age_end"))}</td>'
        f'<td>{esc(x.get("shishen") or "—")}</td>'
        f'<td>{"◀ 当前" if (x.get("start") and x.get("end") and x["start"] <= this_year <= x["end"]) else ""}</td></tr>'
        for x in (dayun.get("list") or []))

    ln_rows = "".join(
        f'<tr{" class=\"row-now\"" if x.get("year") == this_year else ""}>'
        f'<td>{esc(x.get("year"))}</td><td>{esc(x.get("ganzhi"))}</td>'
        f'<td>{esc(x.get("shishen"))}</td>'
        f'<td>{esc(x.get("stem_wx"))} / {esc(x.get("branch_wx"))}</td></tr>'
        for x in near)

    dayun_section = _section(
        "大运 · 流年",
        f'{esc(dayun.get("direction"))} · 起运 {esc(dayun.get("start_age"))} 岁',
        # ★ v4：曲线图两两并排，不再一张一张单独占满通栏
        #   （原来每张图独占一整行 → 页面极长、图在中间空着）。
        f'<div class="grid cols2" style="margin-bottom:16px">'
        f'<div class="glass card">{dy_curve}</div>'
        f'<div class="glass card">{dual}</div></div>'
        + f'<div class="grid cols2">'
        f'<div class="glass card"><div class="card-h"><h2>大运（后天）</h2>'
        f'<span class="tag">{esc(dayun.get("direction"))} · 起运 {esc(dayun.get("start_age"))} 岁'
        f'</span></div><div class="tbl-wrap"><table><thead><tr><th>大运</th><th>年份</th><th>年龄</th>'
        f'<th>十神</th><th></th></tr></thead><tbody>{dy_rows}</tbody></table></div></div>'
        f'<div class="glass card"><div class="card-h"><h2>流年</h2>'
        f'<span class="tag">近 {len(near)} 年</span></div>'
        f'<div class="tbl-wrap"><table><thead><tr><th>年份</th><th>干支</th><th>十神</th><th>干/支五行</th>'
        f'</tr></thead><tbody>{ln_rows}</tbody></table></div></div></div>')

    head = hero if pillars else ""
    return (switcher + head + form + recompute_html + wuxing_section + shishen_section
            + dayun_section)


# ---------------------------------------------------------------- 历史页

def history_view(rows: list[dict[str, Any]], cycles: list[dict[str, Any]],
                 current: str) -> str:
    from . import charts as C

    tabs = '<div class="tabs">' + "".join(
        f'<div class="tab{" on" if c["key"] == current else ""}" '
        f'onclick="location.href=\'/history?cycle={c["key"]}\'">'
        f'{esc(c["label"])}</div>' for c in cycles) + "</div>"

    if not rows:
        return tabs + ('<div class="glass card"><div class="empty">'
                       '<div class="empty-title">这个周期还没有历史记录</div>'
                       '<div class="empty-desc">每次推演都会自动存档，'
                       '这里按周期汇总成走势。<br>先去「运势推演」算几次就有数据了。</div>'
                       '<div class="empty-actions">'
                       '<button onclick="location.href=\'/#reading\'">去运势推演</button>'
                       '</div></div></div>')

    series = [{"date": str(r.get("anchor_date") or ""),
               "total": _num(r.get("total_score"))} for r in rows][::-1]
    curve = C.daily_curve(series, f"{E.CYCLE_CN.get(current, current)}运历史走势")
    body = []
    for r in rows:
        total = r.get("total_score")
        band = E.band_of(_num(total))
        cls, word, _ = _band(band)
        body.append(
            f'<tr><td>{esc(r.get("anchor_date"))}</td>'
            f'<td class="{cls}" style="font-weight:800;font-variant-numeric:tabular-nums">'
            f'{total if total is not None else "—"}</td>'
            f'<td><span class="pill ink">{esc(band)}</span></td>'
            f'<td>{esc(r.get("strongest") or "—")}</td>'
            f'<td>{esc(r.get("weakest") or "—")}</td>'
            f'<td class="muted">{esc(r.get("period_label") or "")}</td>'
            f'<td class="muted">{esc(r.get("source"))}</td></tr>')

    return tabs + f"""
<div class="glass card" style="margin-bottom:16px">{curve}</div>
<div class="glass card">
  <div class="card-h"><h2>历史推演</h2>
    <span class="tag">共 {len(rows)} 条记录</span></div>
  <div class="tbl-wrap"><table><thead><tr><th>日期</th><th>综合</th><th>档</th><th>最强</th><th>最弱</th>
    <th>周期</th><th>来源</th></tr></thead>
  <tbody>{"".join(body)}</tbody></table></div>
</div>
"""


# ---------------------------------------------------------------- 八字问诊

#: 示例问题（点击即填入）—— 娱乐 / 传统文化参考性质
CONSULT_SAMPLES = [
    "结合我的八字，算一下我适不适合摸鱼回家",
    "我今年适合换工作吗？",
    "这段感情该不该继续？",
    "今年适合投资吗？",
    "什么时候适合要孩子？",
]

CONSULT_DISCLAIMER = (
    "本栏目为传统文化解读与娱乐参考，不构成任何决策依据。"
    "涉及健康、婚姻、投资、重大人生决策，请以专业意见为准。"
)


def consult_view(profile: dict[str, Any],
                 bazi: dict[str, Any] | None = None,
                 profiles: list[dict[str, Any]] | None = None,
                 records: list[dict[str, Any]] | None = None) -> str:
    """「八字问诊」专栏。

    结构：命主切换 + 提问区（示例问题）+ 诊断结果区（结论/依据/建议/提醒）
          + 历史问诊 + 免责说明。
    ★ 前端交互与流式渲染都在 `templates/v5-consult.js` 里。
    """
    from . import ai_helper as CA

    profiles = profiles or []
    profile = profile or {}
    records = records or []

    # ---- 命主切换 ----
    chips = []
    for p in profiles:
        on = " on" if profile and p.get("id") == profile.get("id") else ""
        star = " ★" if p.get("is_default") else ""
        chips.append(f'<div class="chip{on}" data-fc-pid="{p.get("id")}">'
                     f'{esc(p.get("name"))}{esc(star)}</div>')
    switcher = ""
    if chips:
        switcher = ('<div class="chips fc-chips" role="group" '
                    'aria-label="选择命主">' + "".join(chips) + "</div>")

    # ---- 命盘摘要（让用户看到 AI 读的是哪张盘） ----
    pillars = (bazi or {}).get("pillars") or {}
    if pillars:
        pz = " ".join(
            f'<span class="fc-pz"><b>{esc(pillars[k])}</b>'
            f'<i>{esc(label)}</i></span>'
            for k, label in (("year", "年柱"), ("month", "月柱"),
                             ("day", "日柱"), ("hour", "时柱"))
            if pillars.get(k))
        dm = (bazi or {}).get("day_master") or profile.get("day_master") or ""
        de = (bazi or {}).get("day_element") or profile.get("day_element") or ""
        st = (bazi or {}).get("strength") or profile.get("strength") or ""
        xi = profile.get("xi") or ""
        ji = profile.get("ji") or ""
        summary = f"""
<div class="fc-summary">
  <div class="fc-pillars">{pz}</div>
  <div class="fc-meta">
    <span class="fc-tag">日主 {esc(dm)}{esc(de)}</span>
    <span class="fc-tag">{esc(st or "旺衰待定")}</span>
    <span class="fc-tag">喜 {esc(xi.replace(",", "、") or "—")}</span>
    <span class="fc-tag">忌 {esc(ji.replace(",", "、") or "—")}</span>
  </div>
</div>"""
    else:
        summary = """
<div class="fc-summary fc-summary-empty">
  <div class="fc-tag fc-tag-warn">还没有该命主的完整八字档案</div>
  <div class="fc-note">问诊会按通用传统命理口径解读；想更贴合，请先到「八字档案」页补全生辰。</div>
</div>"""

    # ---- 示例问题 ----
    samples = "".join(
        f'<button class="fc-sample" type="button" data-fc-sample="{esc(q)}">'
        f'{esc(q)}</button>' for q in CONSULT_SAMPLES)

    # ---- 历史问诊 ----
    hist_html = '<div class="fc-empty">还没有问诊记录。上面问第一个问题吧。</div>'
    if records:
        rows = []
        for r in records[:20]:
            sec = r.get("sections") or {}
            if not isinstance(sec, dict):
                sec = {}
            conc = str(sec.get("conclusion") or "")[:90]
            rows.append(
                f'<div class="fc-hist-item" data-fc-cid="{r.get("id")}">'
                f'<div class="fc-hist-q">{esc(r.get("question") or "")}</div>'
                f'<div class="fc-hist-a">{esc(conc or "（无摘要）")}</div>'
                f'<div class="fc-hist-t">{esc(r.get("created_at") or "")}</div>'
                f'<button class="fc-ghost fc-hist-export" type="button" '
                f'data-fc-cid="{r.get("id")}">导出</button>'
                f'</div>')
        hist_html = "".join(rows)

    return f"""
{switcher}
<div class="glass card fc-consult">
  <div class="card-h">
    <h2>八字问诊</h2>
    <span class="tag">结合你的八字 · 实时诊断</span>
  </div>

  {summary}

  <div class="fc-ask">
    <label class="fc-label" for="fc-question">想问什么</label>
    <div class="fc-ask-row">
      <textarea id="fc-question" class="fc-input" rows="3"
        placeholder="例如：结合我的八字，算一下我适不适合摸鱼回家"
        data-fc-pid="{esc(profile.get("id") or 0)}"></textarea>
      <button class="fc-send" id="fc-send" type="button">问诊</button>
    </div>
    <div class="fc-samples">
      <span class="fc-samples-label">试试：</span>
      {samples}
    </div>
    <div class="fc-disclaimer" role="note">{esc(CONSULT_DISCLAIMER)}</div>
  </div>

  <div class="fc-result" id="fc-result" aria-live="polite">
    <div class="fc-stage" id="fc-stage" hidden></div>
    <div class="fc-sections" id="fc-sections"></div>
  </div>

  <div class="fc-actions" id="fc-actions" hidden>
    <button class="fc-ghost" id="fc-export-md" type="button">导出 Markdown</button>
    <button class="fc-ghost" id="fc-export-html" type="button">导出 HTML</button>
    <button class="fc-ghost" id="fc-export-all" type="button">导出全部记录</button>
  </div>
</div>

<div class="glass card fc-history">
  <div class="card-h">
    <h2>问诊历史</h2>
    <span class="tag">共 {len(records)} 条</span>
  </div>
  <div class="fc-hist" id="fc-hist">{hist_html}</div>
</div>
"""
