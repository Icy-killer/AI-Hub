#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""各风格的 CSS 覆盖层与结构变换。

每个风格提供两项：
  css      —— 追加在基础 CSS 之后的覆盖样式（改配色/密度/圆角/阴影）
  layout   —— 可选的结构变换函数，对渲染中间产物做增删（改内容编排）

结构分工：
  classic  经典纪要  —— 原样，不改
  report   汇报分页  —— 把内容切成「页」，每页 = 标题 + 图/文，可直接转 PPT
  analysis 数据洞察  —— 图表铺满、文字压缩，图表卡加手绘质感
  brief    精要摘要  —— 文字为主，重点加粗高亮，图表收窄
  apple    极简质感  —— 大留白圆角、克制配色
"""

# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------
def _vars(v):
    return "\n".join("  %s:%s;" % (k, x) for k, x in v.items())


# ---------------------------------------------------------------------------
# classic —— 默认，无覆盖
# ---------------------------------------------------------------------------
CLASSIC_CSS = ""


# ---------------------------------------------------------------------------
# report —— 汇报分页：每页一主题，有图有文
# ---------------------------------------------------------------------------
REPORT_CSS = """
/* ===== 汇报分页版式 ===== */
body{padding:0 0 40px}
.wrap{max-width:1240px}
.page{background:#fff;border:1px solid var(--line);border-radius:16px;
 padding:30px 34px 26px;margin:0 auto 16px;box-shadow:0 2px 10px rgba(20,30,50,.06);
 page-break-inside:avoid;break-inside:avoid;position:relative;overflow:hidden}
.page:after{content:"";position:absolute;left:0;top:0;width:100%;height:4px;
 background:linear-gradient(90deg,var(--blue),var(--blue-2) 55%,transparent)}
.page-hd{display:flex;align-items:flex-end;gap:12px;margin-bottom:16px;
 padding-bottom:12px;border-bottom:1px solid var(--line)}
.page-hd .pn{font-size:12px;font-weight:800;color:#fff;background:var(--blue);
 border-radius:6px;padding:3px 10px;letter-spacing:.5px;flex:none}
.page-hd h2{margin:0;font-size:20px;font-weight:800;color:var(--ink);letter-spacing:.2px}
.page-hd .sub{margin-left:auto;font-size:12px;color:var(--muted);text-align:right;
 max-width:44%;line-height:1.5}
.page-bd{display:grid;grid-template-columns:1.15fr .85fr;gap:18px;align-items:start}
.page-bd.one{grid-template-columns:1fr}
.page-bd .chart{min-height:280px;background:#FCFDFF}
/* 流程节点不被拉伸 —— 卡片高度由内容决定，多余空间留在底部 */
.page-bd .chart .flow{align-items:flex-start}
.page-bd .chart .flow .st{min-height:78px;padding:16px 12px 16px 16px}
.page-bd .chart .flow .st span{padding-left:6px}
/* 页眉已显示图表标题 → 卡内标题降级为小字，避免重复 */
.page-bd .chart .ct{font-size:11px;color:var(--muted);font-weight:600;
 letter-spacing:.06em;border-bottom:1px dashed var(--line);padding-bottom:8px;
 margin-bottom:12px;text-transform:uppercase}
.page-bd .chart .ct i{font-size:12px;opacity:.7}
.page-tx{display:flex;flex-direction:column;gap:11px}
.ptx-t{font-size:12px;font-weight:800;color:var(--blue);letter-spacing:1.4px}
.ptx-l{font-size:13.5px;color:var(--sub);line-height:1.72;padding-left:13px;
 border-left:2.5px solid var(--blue-line);position:relative}
.ptx-l:before{content:"";position:absolute;left:-2.5px;top:8px;width:2.5px;height:16px;
 background:var(--blue);border-radius:2px}
.ptx-k{font-size:14px;font-weight:700;color:var(--ink);line-height:1.62}
.ptx-h{font-size:13px;font-weight:800;color:var(--ink);margin:0 0 2px;
 display:flex;align-items:center;gap:6px}
.ptx-h:before{content:"";width:4px;height:14px;background:var(--red);border-radius:2px}
.ptx-ul{margin:0;padding-left:17px;font-size:13px;color:var(--sub);line-height:1.78}
.page-ft{margin-top:14px;padding-top:9px;border-top:1px dashed var(--line);
 font-size:11.5px;color:var(--muted);display:flex;justify-content:space-between}
/* 汇报版隐藏：转写折叠、页脚工具条 */
section.blk,footer.ft,.hd,.lede,.metrics{display:none}
.tb{display:none}
/* ── 页面类型：每类有自己的编排，避免重复堆砌 ── */
/* 封面 */
.pgt-cover .page-hd{border-bottom:none;padding-bottom:14px;margin-bottom:0;
 display:block;position:relative}
.pgt-cover .page-hd .pn{display:none}
.pgt-cover .page-hd h2{font-size:32px;letter-spacing:-.8px;line-height:1.2;margin-bottom:8px}
.pgt-cover .page-hd .sub{position:static;max-width:100%;text-align:left;margin:0;
 font-size:12.5px;padding-top:10px;border-top:1px solid var(--line);display:block}
.pgt-cover:before{content:"";position:absolute;inset:0;
 background:linear-gradient(135deg,rgba(0,91,172,.05),transparent 55%);pointer-events:none}
.pgt-cover .page-bd{padding-top:20px}
.pgt-cover .ptx-k{font-size:18px;font-weight:700;color:var(--ink);line-height:1.5;
 margin-bottom:12px;letter-spacing:-.2px}
.pgt-cover .ptx-l{font-size:14.5px;line-height:1.76;border-left-width:3px}
.pg-metrics{grid-template-columns:repeat(4,1fr);margin-top:24px!important}
.pg-metrics .metric{border-top:3px solid var(--blue);padding:14px 16px}
/* 大图独占 */
.pgt-hero .chart{min-height:300px;background:#FCFDFF}
.pgt-hero .chart .cb{justify-content:center}
.pgt-hero .flow .st{min-height:80px;padding:14px 12px 14px 16px}
/* 图上文下 */
.pgt-stack .chart{min-height:190px}
.pgt-stack .flow .st{min-height:74px;padding:12px 10px 12px 14px}
.pgt-stack .chart .cb{justify-content:center}
.pg-below{margin-top:16px;padding-top:14px;border-top:1px dashed var(--line)}
.pg-below .ptx-l{border-left-color:var(--blue-2)}
/* 图 + 侧栏 */
.pgt-split .chart{min-height:280px}
.pgt-split .chart .cb{justify-content:center}
.pg-kpi{margin-top:14px;padding:12px 14px;background:var(--blue-soft);border-radius:10px;
 border-left:3px solid var(--blue)}
.pg-kpi b{display:block;font-size:26px;font-weight:800;color:var(--blue);
 font-variant-numeric:tabular-nums;line-height:1.1}
.pg-kpi span{font-size:12.5px;color:var(--sub)}
/* 图 + 底部要点条 */
.pgt-band .chart{min-height:200px}
.pgt-band .flow .st{min-height:74px;padding:12px 10px 12px 14px}
.pgt-band .chart .cb{justify-content:center}
.pg-band-tx{margin-top:14px;padding-top:13px;border-top:2px solid var(--blue-line)}
.pg-band-tx .ptx-l{border-left-width:3px;font-size:14.5px}
/* 窄图两两并排（横向并列） */
.pg-duo{display:grid;grid-template-columns:1fr 1fr;gap:16px;align-items:stretch}
.pg-duo .chart{min-height:250px;background:#FCFDFF}
.pg-duo .chart .cb{justify-content:center}
.pg-solo .chart{min-height:250px;background:#FCFDFF}
.pg-solo .chart .cb{justify-content:center}
.pg-duo+.pg-below,.pg-solo+.pg-below{margin-top:16px}
/* 内容少的页不留大片空白 */
.pgt-cards .pg-card{min-height:0}
.pgt-mods .pg-mod{min-height:0}
/* 合并页：两个区块并排塞进一页 */
.pg-blocks{display:flex;flex-direction:column;gap:22px}
.pg-block h4{margin:0 0 12px;font-size:13.5px;font-weight:800;color:var(--blue);
 letter-spacing:.04em;display:flex;align-items:center;gap:8px}
.pg-block h4:before{content:"";width:3px;height:15px;background:var(--blue);
 border-radius:2px;flex:none}
.pg-block+.pg-block{padding-top:20px;border-top:1px dashed var(--line)}
.pg-block .pg-cards{grid-template-columns:1fr 1fr}
.pg-block .pg-mods{grid-template-columns:1fr 1fr}
.pg-block table.td th{background:#F2F6FB}
/* 新版：内容块直接落在页里（块驱动分页） */
.pg-blk{min-width:0;font-size:14px}
.pg-blk .kps{grid-template-columns:1fr 1fr}
.pg-blk .mods{grid-template-columns:1fr}
.pg-blk .metrics{grid-template-columns:repeat(3,1fr)}
.pg-blk .risks{grid-template-columns:1fr}
.pg-blk .people{grid-template-columns:1fr 1fr}
.pg-blk table.td th{background:#F2F6FB}
.pg-blk .tl{font-size:13.5px}
.pg-blk .btext p{font-size:14px}
.pg-duo .pg-blk{min-width:0}
/* 卡片网格 */
.pg-cards{display:grid;grid-template-columns:repeat(2,1fr);gap:13px}
.pg-card{background:#FAFCFF;border:1px solid var(--line);border-radius:12px;padding:16px 18px;
 display:flex;gap:13px;align-items:flex-start;position:relative}
.pg-card:before{content:"";position:absolute;left:0;top:14px;bottom:14px;width:3px;
 background:var(--blue);border-radius:0 3px 3px 0}
.pg-idx{font-size:11px;font-weight:800;color:var(--blue);background:var(--blue-soft);
 border-radius:6px;padding:3px 7px;flex:none;letter-spacing:.5px}
.pg-card-tx{font-size:14.5px;color:var(--ink);line-height:1.65}
.pg-cards.risk .pg-card{background:#FEF7F8;border-color:var(--red-line)}
.pg-cards.risk .pg-card:before{background:var(--red)}
.pg-cards.risk .pg-idx{color:var(--red);background:var(--red-soft)}
.pg-cards.risk .pg-card-tx{color:#7A2A34}
/* 双栏模块 */
.pg-mods{display:grid;grid-template-columns:1fr 1fr;gap:14px}
.pg-mod{border:1px solid var(--line);border-left:3px solid var(--red);border-radius:0 12px 12px 0;
 padding:16px 18px;background:#FCFDFF}
.pg-mod h3{margin:0 0 11px;font-size:15px;font-weight:800;display:flex;align-items:center;
 gap:8px;color:var(--ink)}
.pg-mod h3 .mic{color:var(--red);font-size:11px}
.pg-mod h3 em{margin-left:auto;font-style:normal;font-size:11px;color:var(--muted);
 background:var(--chip);border-radius:20px;padding:2px 9px}
.pg-mod ul{margin:0;padding-left:17px;font-size:13.5px;color:var(--sub);line-height:1.75}
/* 待办表 */
.pg-todo table.td th{background:#F2F6FB}
.pg-todo table.td td.task{font-size:14px}
@media print{
 .page{margin:0;border:0;border-radius:0;box-shadow:none;page-break-after:always}
 body{padding:0}
}
"""


# ---------------------------------------------------------------------------
# analysis —— 数据洞察：图表优先，文字极简
# ---------------------------------------------------------------------------
ANALYSIS_CSS = """
/* ===== 数据洞察版式 ===== */
:root{
 --bg:#F7F8FA; --card:#FFFFFF; --ink:#111418; --sub:#3D4550; --muted:#8B94A1;
 --blue:#1F6FEB; --blue-2:#4C8FF5; --blue-soft:#EDF3FE; --blue-line:#C9DCF8;
 --red:#D9483B; --red-soft:#FDF1F0; --red-line:#F5CFCB;
 --amber:#B8860B; --amber-soft:#FFF8E9; --amber-line:#F2E1B8;
 --line:#E4E8ED; --chip:#EFF2F6;
 --surface:#FAFBFD; --surface-2:#F7F8FA; --track:#EAEEF4;
 --pri-high:#8A5A12; --pri-high-2:#B8813A; --pri-high-bg:#FAF3E5; --pri-high-line:#EADAB9;
 --pri-mid:#B07A1C;  --pri-mid-2:#D0A055;  --pri-mid-bg:#FCF6EA;  --pri-mid-line:#EEDFC6;
 --pri-low:#CBAE7A; --pri-low-ink: #4A3410;  --pri-low-2:#DDC79C;  --pri-low-bg:#FDFAF4;  --pri-low-line:#F1E7D3;
 --danger:#C0392B; --danger-bg:#FBEDEB; --danger-line:#F0CFC9;
 --warn:#B8791A;    --warn-bg:#FBF3E4;    --warn-line:#EDDDBB;
 --ok:#1E7A4D;      --ok-bg:#EBF6F0;      --ok-line:#C4E3D1;
 --info:#2C6FA8;    --info-bg:#EBF2F9;    --info-line:#C9DCEF;
 --on-accent:#FFFFFF;
}
body{padding:22px 16px 60px;font-size:14px}
.wrap{max-width:1220px}
.hd{background:#111418;border-radius:14px;padding:22px 30px 20px;
 box-shadow:0 8px 24px rgba(10,14,20,.18)}
.hd h1{font-size:27px;letter-spacing:-.4px}
.hd:after{display:none}
.lede{background:#fff;border:none;border-left:none;border-top:3px solid var(--blue);
 border-radius:0 10px 10px 0;padding:13px 18px}
.lede p{font-size:14.5px;color:var(--sub)}
section.blk{background:transparent;border:none;box-shadow:none;padding:0;margin:0 0 22px}
h2.sec{font-size:13px;color:var(--muted);text-transform:uppercase;letter-spacing:1.6px;
 margin-bottom:10px;font-weight:800}
h2.sec .no{display:none}
.charts{grid-template-columns:1fr 1fr;gap:14px}
.chart{background:#fff;border:1px solid var(--line);border-radius:16px;padding:16px 18px 18px;
 min-height:280px;box-shadow:0 2px 8px rgba(20,30,50,.05)}
.chart .ct{font-size:12px;color:var(--ink);border-bottom:1px solid var(--line);
 padding-bottom:9px;margin-bottom:13px}
.chart .ct i{font-size:15px}
/* 手绘感：轻微旋转 + 虚线感边框 */
.chart .st,.chart .branch,.chart .q,.chart .cmpc{
 border-radius:14px 9px 13px 8px;border-width:1.5px}
.flow .st{border-style:solid;box-shadow:1px 2px 0 rgba(31,111,235,.10)}
.flow .st:nth-child(odd){transform:rotate(-.35deg)}
.flow .st:nth-child(even){transform:rotate(.3deg)}
.branch{border-top-width:2.5px}
.tl .ti:before{box-shadow:0 0 0 3px #fff}
.kps{grid-template-columns:repeat(auto-fill,minmax(200px,1fr))}
.kp{background:#fff;border:1px solid var(--line);border-radius:12px;padding:11px 14px 11px 30px;
 box-shadow:0 1px 3px rgba(20,30,50,.04)}
/* ── 数据洞察专属：图表铺满 + 标签条 ── */
.ak-chips{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 20px;padding:0 0 16px;
 border-bottom:1px solid var(--line)}
.ak-chip{display:inline-flex;align-items:center;gap:6px;background:#fff;
 border:1px solid var(--line);border-left:3px solid var(--blue);border-radius:8px;
 padding:7px 13px 7px 12px;font-size:13px;color:var(--ink);line-height:1.45;
 box-shadow:0 1px 2px rgba(20,30,50,.04)}
.ak-chip:before{content:"";width:5px;height:5px;border-radius:50%;background:var(--blue);
 flex:none}
.ak-charts{display:grid;grid-template-columns:1fr 1fr;gap:16px;align-items:start}
.ak-charts .chart{min-height:300px;position:relative;display:flex;flex-direction:column}
.ak-charts .chart .cb{flex:1 1 auto;justify-content:center}
.ak-charts .flow .st{min-height:84px;padding:16px 12px 16px 16px}
.ak-charts .chart.wide{grid-column:1 / -1;min-height:240px}
.ak-charts .chart .ct{font-size:13px;color:var(--ink);font-weight:700;
 border-bottom:1px solid var(--line);padding-bottom:11px;margin-bottom:16px;
 letter-spacing:.01em;display:flex;align-items:center;gap:8px}
.ak-charts .chart .ct:before{content:"";width:4px;height:15px;background:var(--blue);
 border-radius:2px;flex:none}
.ak-charts .chart .ct i{font-size:16px;margin-right:2px}
.ak-charts .chart .ct:after{content:attr(data-no);margin-left:auto;font-size:11px;
 font-weight:800;color:var(--muted);background:var(--chip);border-radius:20px;
 padding:2px 9px;letter-spacing:.4px}
.risk{border-radius:12px}
.mod{border-left-width:3px;border-radius:0 12px 12px 0}
@media(max-width:760px){.charts{grid-template-columns:1fr}
 .ak-charts{grid-template-columns:1fr}}
"""

# ---------------------------------------------------------------------------
# brief —— 精要摘要：文字为主，重点加粗高亮
# ---------------------------------------------------------------------------
BRIEF_CSS = """
/* ===== 精要摘要版式 ===== */
:root{
 --bg:#FBFBFD; --card:#FFFFFF; --ink:#1A1A1A; --sub:#3A424E; --muted:#8A93A0;
 --blue:#005BAC; --blue-2:#0A7FD6; --blue-soft:#F0F6FD; --blue-line:#CFE3F6;
 --red:#C8102E; --red-soft:#FDF2F3; --red-line:#F2CFD4;
 --green:#1E8A4C; --green-soft:#EFFAF3; --green-line:#C6E9D4;
 --amber:#B26A00; --amber-soft:#FFF8EC; --amber-line:#F2E0C0;
 --line:#E6E9EE; --chip:#F0F3F7;
 --surface:#FAFBFD; --surface-2:#F7F8FA; --track:#EAEEF4;
 --pri-high:#8A5A12; --pri-high-2:#B8813A; --pri-high-bg:#FAF3E5; --pri-high-line:#EADAB9;
 --pri-mid:#B07A1C;  --pri-mid-2:#D0A055;  --pri-mid-bg:#FCF6EA;  --pri-mid-line:#EEDFC6;
 --pri-low:#CBAE7A; --pri-low-ink: #4A3410;  --pri-low-2:#DDC79C;  --pri-low-bg:#FDFAF4;  --pri-low-line:#F1E7D3;
 --danger:#C0392B; --danger-bg:#FBEDEB; --danger-line:#F0CFC9;
 --warn:#B8791A;    --warn-bg:#FBF3E4;    --warn-line:#EDDDBB;
 --ok:#1E7A4D;      --ok-bg:#EBF6F0;      --ok-line:#C4E3D1;
 --info:#2C6FA8;    --info-bg:#EBF2F9;    --info-line:#C9DCEF;
 --on-accent:#FFFFFF;
}
body{padding:24px 16px 60px;font-size:15.5px;line-height:1.78}
.wrap{max-width:960px}
.hd{background:#fff;border:1px solid var(--line);border-left:6px solid var(--blue);
 border-radius:6px 14px 14px 6px;color:var(--ink);padding:22px 28px;box-shadow:none;
 margin-bottom:14px}
.hd:after{display:none}
.hd .kicker{color:var(--blue);opacity:1;font-size:11px;letter-spacing:2.2px}
.hd h1{font-size:28px;letter-spacing:-.3px;color:var(--ink);font-weight:800}
.hd .metabar span{background:var(--chip);border-color:var(--line);color:var(--sub)}
.lede{background:var(--blue-soft);border:1px solid var(--blue-line);border-radius:12px;
 padding:16px 22px}
.lede .lab{color:var(--blue)}
.lede p{font-size:16.5px;line-height:1.8;color:var(--ink)}
/* 重点加粗高亮 */
.lede p b,.kp b,.dec b,.risk b,.tl .ti .m b,ul.mdet li b{color:var(--red);font-weight:800}
.lede p mark,.kp mark{background:#FFF0B3;color:inherit;padding:0 3px;border-radius:3px;
 font-weight:700}
section.blk{padding:20px 24px;margin-bottom:14px}
h2.sec{font-size:16px}
.kps{grid-template-columns:1fr}
.kp{background:#fff;border:1px solid var(--line);border-left:3px solid var(--blue);
 border-radius:4px 10px 10px 4px;padding:12px 16px 12px 30px;font-size:15px;line-height:1.75}
.kp:before{background:var(--blue);width:6px;height:6px;top:19px}
.charts{grid-template-columns:1fr}
.chart{min-height:auto;padding:14px 16px}
.dec{background:var(--ok-bg);border:1px solid var(--ok-line);border-left:3px solid var(--ok);
 font-size:15px;line-height:1.72}
.mod{background:#fff;border-left-width:3px}
ul.mdet li{font-size:14px;line-height:1.7}
.risk{font-size:14.5px;line-height:1.72}
.metrics{grid-template-columns:repeat(auto-fit,minmax(150px,1fr))}
.metric .v{font-size:26px}
/* ── 精要摘要专属：正文直排（大量文字） ── */
.br-sec{background:#fff}
.br-text{font-size:16px;line-height:1.92;color:var(--ink);max-width:74ch}
.br-lead{margin:0 0 14px;padding-left:16px;border-left:2px solid var(--blue-line)}
.br-lead:last-child{margin-bottom:0}
.br-h3{margin:26px 0 12px;font-size:14px;font-weight:800;color:var(--blue);
 letter-spacing:.05em;display:flex;align-items:center;gap:9px}
.br-h3:first-child{margin-top:0}
.br-h3:before{content:"";width:14px;height:2px;background:var(--blue);border-radius:2px}
.br-item{margin:0 0 10px;padding-left:26px;position:relative;color:#2A313C;
 font-size:15.5px;line-height:1.82}
.br-item:before{content:"";position:absolute;left:6px;top:13px;width:5px;height:5px;
 border-radius:50%;background:var(--blue);opacity:.55}
.chart .ct{font-size:12.5px}
.tl .ti{padding-bottom:13px}
.tl .ti .d{font-size:12.5px}
.tl .ti .m{font-size:13px}
"""


# ---------------------------------------------------------------------------
# apple —— 极简质感：大留白、圆角、克制配色
# ---------------------------------------------------------------------------
APPLE_CSS = """
/* ===== 极简质感版式（Apple 风） ===== */
:root{
 --bg:#FFFFFF; --card:#FFFFFF; --ink:#1D1D1F; --sub:#424245; --muted:#86868B;
 --blue:#0071E3; --blue-2:#2997FF; --blue-soft:#F5F5F7; --blue-line:#D2D2D7;
 --red:#D70015; --red-soft:#FFF5F5; --red-line:#FFD6D9;
 --green:#1D8A4E; --green-soft:#F1FAF4; --green-line:#C8E8D5;
 --amber:#B25000; --amber-soft:#FFF8ED; --amber-line:#F5DCB8;
 --line:#E8E8ED; --chip:#F5F5F7;
 --surface:#F5F5F7; --surface-2:#FAFAFC; --track:#E8E8ED;
 --pri-high:#2C2C2E; --pri-high-2:#4A4A4C; --pri-high-bg:#EFEFF1; --pri-high-line:#DEDEE2;
 --pri-mid:#7C7C81;  --pri-mid-2:#9A9AA0;  --pri-mid-bg:#F4F4F6;  --pri-mid-line:#E4E4E8;
 --pri-low:#B4B4B9;  --pri-low-2:#D0D0D5;  --pri-low-bg:#FAFAFC;  --pri-low-line:#EDEDF0;
 --danger:#3A3A3C; --danger-bg:#EFEFF1; --danger-line:#DEDEE2;
 --warn:#8E8E93;   --warn-bg:#F4F4F6;   --warn-line:#E4E4E8;
 --ok:#3A3A3C;     --ok-bg:#F4F4F6;     --ok-line:#E4E4E8;
 --info:#3A3A3C;   --info-bg:#EFEFF1;   --info-line:#DEDEE2;
 --on-accent:#FFFFFF;
}
body{padding:0 0 72px;font-size:16px;line-height:1.62;
 background:#fff;font-family:-apple-system,BlinkMacSystemFont,"SF Pro Display",
 "SF Pro Text","PingFang SC","Helvetica Neue",Helvetica,Arial,sans-serif;
 -webkit-font-smoothing:antialiased;letter-spacing:-.01em}
.wrap{max-width:1080px}
.hd{background:#fff;border:none;border-radius:0;padding:74px 8px 44px;margin-bottom:0;
 box-shadow:none;overflow:visible;text-align:center}
.hd:after{display:none}
.hd .kicker{color:var(--muted);opacity:1;font-size:12px;letter-spacing:.16em;
 font-weight:600;text-transform:uppercase}
.hd h1{font-size:46px;line-height:1.08;letter-spacing:-.028em;font-weight:700;
 color:var(--ink);margin-top:14px}
.hd .metabar{justify-content:center;margin-top:20px}
.hd .metabar span{background:var(--chip);border:none;color:var(--sub);font-size:13px;
 padding:6px 15px;border-radius:980px}
section.blk{background:transparent;border:none;border-radius:0;box-shadow:none;
 padding:0;margin:0 0 62px}
h2.sec{font-size:32px;font-weight:700;letter-spacing:-.022em;color:var(--ink);
 margin:0 0 22px;justify-content:flex-start;gap:10px}
h2.sec .no{background:none;color:var(--muted);width:auto;height:auto;font-size:17px;
 letter-spacing:.02em}
h2.sec .no:before{content:"— ";color:var(--blue)}
h2.sec .cnt{margin-left:auto;font-size:13px;color:var(--muted);font-weight:400}
.lede{background:var(--chip);border:none;border-radius:20px;padding:30px 34px;
 margin-bottom:54px;text-align:center}
.lede .lab{display:none}
.lede p{font-size:21px;line-height:1.58;color:var(--ink);font-weight:500;letter-spacing:-.014em}
.metrics{gap:14px;margin-bottom:54px}
.metric{background:var(--chip);border:none;border-radius:20px;padding:26px 24px;
 text-align:center}
.metric .v{font-size:42px;letter-spacing:-.03em;color:var(--ink)}
.metric .l{font-size:15px;color:var(--sub);font-weight:500;margin-top:7px}
.metric .n{font-size:13px}
.kps{grid-template-columns:1fr 1fr;gap:16px}
.kp{background:var(--chip);border:none;border-radius:18px;padding:20px 22px 20px 24px;
 font-size:15.5px;line-height:1.6;color:var(--ink)}
.kp:before{display:none}
.charts{gap:18px}
.chart{background:var(--chip);border:none;border-radius:22px;padding:24px 26px 26px;
 min-height:250px}
.chart .ct{font-size:14px;color:var(--muted);font-weight:600;border-bottom:none;
 padding-bottom:0;margin-bottom:14px;letter-spacing:.01em}
.chart .ct i{font-size:17px}
.mods{gap:16px}
.mod{background:var(--chip);border:none;border-radius:20px;padding:24px 26px}
.mod h3{font-size:18px;border-bottom:none;padding-bottom:0;margin-bottom:14px;
 font-weight:600;letter-spacing:-.014em}
.mod h3 .mic{display:none}
.mod h3 em{background:#fff;font-size:12px}
ul.mdet li{background:rgba(255,255,255,.72);border:none;border-radius:12px;
 padding:11px 14px 11px 32px;font-size:14.5px}
ul.mdet li .mdot{background:var(--blue);opacity:.9;top:16px}
.decs{gap:12px}
.dec{background:var(--ok-bg);border:none;border-radius:18px;padding:18px 22px;
 font-size:15.5px;line-height:1.62}
.dec .ck{color:var(--ok)}
.risks{gap:14px}
.risk{background:var(--danger-bg);border:none;border-radius:18px;padding:18px 22px;
 font-size:15px;line-height:1.62}
table.td{font-size:15px}
table.td th{background:var(--chip);border-bottom:1px solid var(--line);font-weight:600;
 font-size:13.5px;padding:12px 14px}
table.td td{padding:12px 14px;border-bottom:1px solid var(--line)}
.tb{background:rgba(255,255,255,.72);backdrop-filter:saturate(180%) blur(20px);
 border:none;border-radius:980px;box-shadow:0 4px 20px rgba(0,0,0,.12);padding:6px}
.tb button{padding:9px 14px}
footer.ft{font-size:12.5px;margin-top:50px;color:var(--muted)}
/* ── 极简原则：报头之下全部中性化，不出现彩色块与图标 ── */
body .chart .ct i{display:none}                    /* 去掉图表图标 */
body .chart .ct{color:var(--muted);font-weight:600;letter-spacing:.02em}
body .mod h3 .mic{display:none}                    /* 去掉模块菱形图标 */
body .kp:before{display:none}
body .ul.mdet li .mdot,
body ul.mdet li .mdot{display:none}
body .tl .ti:before{background:#fff;border:3px solid var(--muted)}
body .tl .ti.hot:before{border-color:var(--ink);box-shadow:none}
body .tl .ti .d{color:var(--muted);font-weight:600}
body .flow .st{background:#fff;border-color:var(--line)}
body .flow .st b{background:var(--ink)}
body .flow .ar{color:var(--muted)}
body .cmpc.l{background:var(--chip);border-color:var(--line)}
body .cmpc.r{background:var(--chip);border-color:var(--line)}
body .cmpc h4{color:var(--ink)}
body .branch{border-top-color:var(--muted)}
body .logic .root{background:var(--ink)}
body .chline .cn{background:var(--ink)}
body .chline .chn:nth-child(n+2) .cn{background:#6E6E73}
body .chline .chn:nth-child(n+4) .cn{background:#A1A1A6}
body .gauge .gf{background:var(--ink)}
body .gauge.hot .gf{background:#8E8E93}
body .gauge .gv{color:var(--ink)}
body .gauge.hot .gv{color:var(--muted)}
body .bar .bf{background:var(--ink)}
body .bar .bv{color:var(--ink)}
body .q{border-color:var(--line);background:#fff}
body .q.q1{background:var(--danger-bg);border-color:var(--danger-line)}
body .q.q2{background:var(--info-bg);border-color:var(--info-line)}
body .q.q3{background:var(--warn-bg);border-color:var(--warn-line)}
body .q.q4{background:#fff}
body .q .qh{color:var(--ink)}
body .q.q1 .qh{color:var(--danger)}body .q.q2 .qh{color:var(--info)}
body .q.q3 .qh{color:var(--warn)}body .q.q4 .qh{color:var(--muted)}
body .dec{background:var(--ok-bg);border-color:var(--ok-line)}
body .dec .ck{color:var(--ok)}
body .risk{background:var(--danger-bg);border-color:var(--danger-line);color:var(--ink)}
body .gantt .gbar{background:var(--ink) !important}
body .gantt .gbar.p-高{background:var(--pri-high) !important}
body .gantt .gbar.p-中{background:var(--pri-mid) !important}
body .gantt .gbar.p-低{background:var(--pri-low) !important}
body .p-高{background:var(--pri-high-bg);border-color:var(--pri-high-line);color:var(--pri-high)}
body .p-中{background:var(--pri-mid-bg);border-color:var(--pri-mid-line);color:var(--pri-mid)}
body .p-低{background:var(--pri-low-bg);border-color:var(--pri-low-line);color:var(--pri-low)}
body .metric .v{color:var(--ink)}
body h2.sec .no{background:none;color:var(--muted);font-weight:500}
body h2.sec .no:before{content:"— ";color:var(--muted)}
body .ln-line{stroke:var(--ink)}body .ln-dot{stroke:var(--ink)}body .ln-lg{fill:var(--ink)}
body .ln-line.c2{stroke:#8E8E93}body .ln-dot.c2{stroke:#8E8E93}body .ln-lg.c2{fill:#8E8E93}
body .col-bar{background:var(--ink)}
body .dg-seg.c1{--sg:var(--ink)}body .dg-seg.c2{--sg:#8E8E93}
body .dg-dot{background:var(--ink)}body .dg-dot.c2{background:#8E8E93}
body .sk-box{stroke:var(--ink)}body .sk-edge{stroke:#AEAEB2}
@media(max-width:760px){.kps{grid-template-columns:1fr}.hd h1{font-size:34px}
 .lede p{font-size:18px}}
"""


# ---------------------------------------------------------------------------
# dark —— 深色夜幕：深色护眼，高对比数据，适合投屏
# ---------------------------------------------------------------------------
DARK_CSS = """
/* ===== 深色夜幕版式 ===== */
:root{
 --bg:#0E1116; --card:#161B23; --ink:#E8ECF2; --sub:#A8B3C4; --muted:#6C7889;
 --blue:#4C9AFF; --blue-2:#74B4FF; --blue-soft:#1A2333; --blue-line:#2A3852;
 --red:#FF6B6B; --red-soft:#2A1A1D; --red-line:#4A2830;
 --green:#3DD68C; --green-soft:#15291F; --green-line:#214534;
 --amber:#F5B942; --amber-soft:#2A2314; --amber-line:#4A3D1E;
 --line:#242B36; --chip:#1E242E;
 --surface:#161B23; --surface-2:#1A212C; --track:#222A36;
 --pri-high:#2E6FB5; --pri-high-2:#4F93DB; --pri-high-bg:#16243A; --pri-high-line:#2A4266;
 --pri-mid:#4F93DB;  --pri-mid-2:#7FB4E8;  --pri-mid-bg:#182A44;  --pri-mid-line:#2E4A70;
 --pri-low:#7FB4E8; --pri-low-ink: #0E2E52;  --pri-low-2:#A8CDF0;  --pri-low-bg:#1C2C40;  --pri-low-line:#2E4260;
 --danger:#E2574C; --danger-bg:#2A1A18; --danger-line:#4A2A26;
 --warn:#E0A94A;   --warn-bg:#282116;   --warn-line:#463A1E;
 --ok:#4FD08C;     --ok-bg:#16281E;     --ok-line:#234634;
 --info:#5AA9F5;   --info-bg:#16243A;   --info-line:#24395C;
 --on-accent:#0E1116;
}
body{background:var(--bg);color:var(--ink);padding:24px 16px 60px;font-size:15px}
.wrap{max-width:1180px}
.hd{background:linear-gradient(135deg,#1B2331 0%,#131922 60%,#0E1116 100%);
 border:1px solid var(--line);border-radius:16px;padding:24px 30px 22px;box-shadow:none}
.hd:after{background:radial-gradient(circle,rgba(76,154,255,.16),transparent 70%)}
.hd h1{font-size:27px;letter-spacing:-.4px}
.hd .metabar span{background:rgba(255,255,255,.05);border:1px solid var(--line);color:var(--sub)}
.lede{background:var(--card);border:1px solid var(--line);border-left:3px solid var(--blue);
 border-radius:4px 12px 12px 4px}
.lede .lab{color:var(--blue)}
.metrics{gap:12px}
.metric{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 18px;
 border-top:none;position:relative;overflow:hidden}
.metric:before{content:"";position:absolute;left:0;top:0;bottom:0;width:3px;
 background:linear-gradient(180deg,var(--blue),var(--blue-2))}
.metric .v{color:var(--blue)}
.metric .l{color:var(--ink)}
.metric .n{color:var(--muted)}
section.blk{background:transparent;border:none;box-shadow:none;padding:0;margin-bottom:26px}
h2.sec{color:var(--ink);font-size:16px;padding-bottom:10px;border-bottom:1px solid var(--line)}
h2.sec .no{background:var(--blue);color:#0E1116}
h2.sec .cnt{color:var(--muted)}
.kps{grid-template-columns:repeat(auto-fill,minmax(250px,1fr))}
.kp{background:var(--card);border:1px solid var(--line);border-radius:10px;color:var(--ink)}
.kp:before{background:var(--blue)}
.charts{gap:14px}
.chart{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px 18px 18px;
 min-height:260px;box-shadow:none}
.chart .ct{color:var(--blue-2);border-bottom-color:var(--line)}
.chart .ct i{color:var(--blue)}
.flow .st{background:#1A212C;border-color:var(--blue-line);box-shadow:none}
.flow .st b{background:var(--blue)}
.flow .ar{color:var(--blue)}
.tl:before{background:linear-gradient(180deg,var(--blue),var(--blue-line))}
.tl .ti:before{background:#161B23;border-color:var(--blue)}
.tl .ti.hot:before{border-color:var(--red);box-shadow:0 0 0 4px rgba(255,107,107,.12)}
.cmpc{background:#1A212C;border-color:var(--line)}
.cmpc.l{background:#152232;border-color:var(--blue-line)}
.cmpc.r{background:#241A1C;border-color:var(--red-line)}
.cmpc h4{color:var(--ink);border-bottom-color:var(--line)}
.branch{background:#1A212C;border-color:var(--line);border-top-color:var(--blue-2)}
.branch .nd{color:var(--ink)}
.chline .cn{background:var(--blue);color:#0E1116;box-shadow:0 0 0 3px #161B23}
.chline .chn:nth-child(n+2) .cn{background:var(--blue-2)}
.chline .chn:nth-child(n+4) .cn{background:#5A6B80}
.chline .chn:before{background:linear-gradient(180deg,var(--blue-line),#1A212C)}
.gauge .gt{background:#222A36}
.gauge .gf{background:linear-gradient(90deg,var(--blue),var(--blue-2))}
.gauge .gv{color:var(--blue)}
.gauge.hot .gv{color:var(--red)}
.q{background:#1A212C;border-color:var(--line)}
.q ul,.branch ul{color:var(--sub)}
.q.q1{background:var(--danger-bg);border-color:var(--danger-line)}.q.q1 .qh{color:var(--danger)}
.q.q2{background:var(--info-bg);border-color:var(--info-line)}.q.q2 .qh{color:var(--info)}
.q.q3{background:var(--warn-bg);border-color:var(--warn-line)}.q.q3 .qh{color:var(--warn)}
.bar .bt{background:#222A36}
.bar .bv{color:var(--blue)}
.mod{background:#1A212C;border-color:var(--line);border-left-color:var(--red)}
.mod h3{color:var(--ink);border-bottom-color:var(--line)}
ul.mdet li{background:#1A212C;border-color:var(--line);color:var(--sub)}
.dec{background:var(--ok-bg);border-color:var(--ok-line);color:var(--ink)}
.dec .ck{color:var(--ok)}
.risk{background:var(--danger-bg);border-color:var(--danger-line);color:var(--danger)}
table.td th{background:#1A212C;color:var(--ink);border-bottom-color:var(--line)}
table.td td{border-bottom-color:var(--line);color:var(--sub)}
table.td td.task{color:var(--ink)}
.pill{background:#222A36;border-color:var(--line);color:var(--sub)}
.p-高{background:var(--pri-high-bg);border-color:var(--pri-high-line);color:var(--pri-high)}
.p-中{background:var(--pri-mid-bg);border-color:var(--pri-mid-line);color:var(--pri-mid)}
.p-低{background:var(--pri-low-bg);border-color:var(--pri-low-line);color:var(--pri-low)}
.gantt .gtrack{background:#222A36}
.gantt .grow{border-bottom-color:var(--line)}
.gantt .gt{color:var(--ink)}
.tb{background:rgba(30,36,46,.92);backdrop-filter:blur(20px);border:1px solid var(--line)}
.tb button{color:var(--sub)}
.tb button:hover{background:rgba(76,154,255,.16);color:var(--blue-2)}
.notice{background:#241F14;border-color:var(--amber-line);color:#F0C97A}
@media print{body{background:#fff}}
"""


# ---------------------------------------------------------------------------
# magazine —— 杂志编排：大标题 + 栏式，像商业杂志内页
# ---------------------------------------------------------------------------
MAGAZINE_CSS = """
/* ===== 杂志编排版式 ===== */
:root{
 --bg:#FBFAF7; --card:#FFFFFF; --ink:#111111; --sub:#3A3A3A; --muted:#8C8C8C;
 --blue:#1A1A1A; --blue-2:#4A4A4A; --blue-soft:#F0EEE8; --blue-line:#DEDBD2;
 --red:#C1272D; --red-soft:#FBEDED; --red-line:#EFC9CB;
 --green:#1F6F4A; --green-soft:#EAF5EF; --green-line:#C3E0D0;
 --amber:#A8760E; --amber-soft:#FBF3E4; --amber-line:#EAD9B4;
 --line:#E5E2DA;
 --surface:#FFFFFF; --surface-2:#F6F4EE; --track:#EDEAE3;
 --pri-high:#1A1A1A; --pri-high-2:#383838; --pri-high-bg:#F2F0EA; --pri-high-line:#D8D4CA;
 --pri-mid:#585857;  --pri-mid-2:#6E6E6C;  --pri-mid-bg:#F6F4EE;  --pri-mid-line:#DFDBD1;
 --pri-low:#9A9A97; --pri-low-ink: #3A3A38;  --pri-low-2:#B2B2AE;  --pri-low-bg:#FAF9F5;  --pri-low-line:#E6E2D9;
 --danger:#1A1A1A; --danger-bg:#F2F0EA; --danger-line:#D8D4CA;
 --warn:#6B6B6B;   --warn-bg:#F6F4EE;   --warn-line:#DFDBD1;
 --ok:#1A1A1A;     --ok-bg:#F2F0EA;     --ok-line:#D8D4CA;
 --info:#4A4A4A;   --info-bg:#F6F4EE;   --info-line:#DFDBD1;
 --on-accent:#FFFFFF;
}
body{padding:0 0 70px;font-size:16px;line-height:1.7;background:var(--bg)}
.wrap{max-width:1120px}
/* 报头 */
.hd{background:#fff;border:none;border-radius:0;padding:52px 40px 26px;box-shadow:none;
 border-bottom:3px double #111;text-align:center;position:relative}
.hd:after{display:none}
.hd .kicker{color:#8A8A8A;opacity:1;font-size:12px;letter-spacing:.34em;
 font-weight:700;text-transform:uppercase}
.hd h1{font-size:46px;line-height:1.06;letter-spacing:-.03em;font-weight:800;color:#111;
 margin-top:16px;font-family:"Songti SC","SimSun",Georgia,serif}
.hd .metabar{justify-content:center;margin-top:22px;padding-top:16px;border-top:1px solid var(--line)}
.hd .metabar span{background:transparent;border:none;border-right:1px solid var(--line);
 border-radius:0;color:var(--muted);font-size:12px;letter-spacing:.06em;padding:0 14px}
.hd .metabar span:last-child{border-right:none}
/* 导语：杂志式大引文 */
.lede{background:transparent;border:none;border-radius:0;padding:30px 0 24px;
 border-bottom:1px solid var(--line);margin-bottom:38px}
.lede .lab{color:#6B6B6B;font-size:12px;letter-spacing:.24em;font-weight:700;
 border-bottom:2px solid #1A1A1A;display:inline-block;padding-bottom:4px;margin-bottom:16px}
.lede p{font-size:19px;line-height:1.68;color:#1A1A1A;font-weight:400;
 font-family:"Songti SC","SimSun",Georgia,serif}
.lede p:first-of-type b{color:#1A1A1A}
.metrics{gap:0;margin-bottom:40px;border-top:1px solid #111;border-bottom:1px solid #111}
.metric{background:transparent;border:none;border-radius:0;padding:20px 18px;
 border-top:none;border-left:1px solid var(--line)}
.metric:first-child{border-left:none}
.metric:before{display:none}
.metric .v{font-size:38px;color:#1A1A1A;font-family:Georgia,"Times New Roman",serif;
 letter-spacing:-.02em;font-weight:700}
.metric .l{font-size:13px;color:var(--sub);margin-top:6px;font-weight:600}
.metric .n{font-size:11.5px;color:var(--muted)}
/* 栏目：大写小标题 + 细线 */
section.blk{background:transparent;border:none;border-radius:0;box-shadow:none;
 padding:0;margin:0 0 42px}
h2.sec{font-size:13px;color:#111;letter-spacing:.24em;text-transform:uppercase;font-weight:700;
 padding-bottom:10px;border-bottom:2px solid #111;margin-bottom:22px}
h2.sec .no{background:none;color:#6B6B6B;width:auto;height:auto;font-size:13px;
 letter-spacing:.24em;margin-right:2px}
h2.sec .no:before{content:""}
h2.sec .cnt{color:var(--muted);font-weight:400;letter-spacing:.06em}
.kps{grid-template-columns:1fr 1fr;gap:0}
.kp{background:transparent;border:none;border-bottom:1px solid var(--line);
 border-left:2px solid #111;border-radius:0;padding:14px 16px 14px 18px;color:#1A1A1A;
 font-size:15px}
.kp:before{display:none}
.charts{gap:22px}
.chart{background:transparent;border:none;border-radius:0;padding:0 0 20px;
 border-bottom:1px solid var(--line);min-height:auto}
.chart .ct{color:#6B6B6B;border-bottom:none;padding-bottom:8px;margin-bottom:14px;
 font-size:11.5px;letter-spacing:.2em;text-transform:uppercase}
.chart .ct i{font-size:12px}
.flow .st{background:#fff;border:1px solid #1A1A1A;border-radius:0;box-shadow:2px 2px 0 #D8D5CC}
.flow .st b{background:#1A1A1A}
.flow .ar{color:#6B6B6B}
.tl:before{background:#1A1A1A}
.tl .ti:before{background:#fff;border:2px solid #1A1A1A}
.tl .ti.hot:before{border-color:#1A1A1A;box-shadow:none}
.tl .ti .d{color:#6B6B6B}
.cmpc{background:#fff;border:1px solid #C9C5BB;border-radius:0}
.cmpc.l{background:#fff;border-color:#C9C5BB}
.cmpc.r{background:#FAF7F4;border-color:#D8D2C8}
.cmpc h4{border-bottom:1px solid #C9C5BB}
.branch{background:#fff;border:1px solid #C9C5BB;border-top:2px solid #1A1A1A;border-radius:0}
.chline .cn{background:#1A1A1A;color:#fff;box-shadow:none}
.chline .chn:nth-child(n+2) .cn{background:#6B6B6B}
.chline .chn:nth-child(n+4) .cn{background:#A8A8A8}
.gauge .gt{background:#EDEAE3;border-radius:0}
.gauge .gf{background:#1A1A1A;border-radius:0}
.gauge .gv{color:#1A1A1A}
.q{background:#fff;border:1px solid #C9C5BB;border-radius:0}
.bar .bt{background:#EDEAE3;border-radius:0}
.bar .bf{background:#1A1A1A;border-radius:0}
.bar .bv{color:#1A1A1A}
.mod{background:#fff;border:1px solid #C9C5BB;border-left:2px solid #1A1A1A;border-radius:0;
 padding:16px 18px}
.mod h3{border-bottom:1px solid #C9C5BB}
.mod h3 .mic{color:#6B6B6B}
ul.mdet li{background:#fff;border:1px solid var(--line);border-radius:0}
.dec{background:var(--ok-bg);border:1px solid var(--ok-line);border-left:2px solid var(--ok);
 border-radius:0}
.dec .ck{color:var(--ok)}
.risk{background:var(--danger-bg);border:1px solid var(--danger-line);border-radius:0;
 border-left:2px solid var(--danger)}
table.td th{background:#EDEAE3;color:#1A1A1A;border-radius:0;font-weight:700}
table.td th:first-child,.table.td th:last-child{border-radius:0}
.pill{border-radius:0}
.p-高{background:var(--pri-high-bg) !important;border-color:var(--pri-high-line) !important;color:var(--pri-high) !important}
.p-中{background:var(--pri-mid-bg) !important;border-color:var(--pri-mid-line) !important;color:var(--pri-mid) !important}
.p-低{background:var(--pri-low-bg) !important;border-color:var(--pri-low-line) !important;color:var(--pri-low) !important}
.gantt .gtrack{background:#EDEAE3;border-radius:0}
.gantt .gbar{background:#1A1A1A !important;border-radius:0}
.gantt .gbar.p-高{background:var(--pri-high) !important}
.gantt .gbar.p-中{background:var(--pri-mid) !important}
.gantt .gbar.p-低{background:var(--pri-low) !important}
.ln-line{stroke:#1A1A1A}.ln-dot{stroke:#1A1A1A}.ln-lg{fill:#1A1A1A}
.ln-line.c2{stroke:#6B6B6B}.ln-dot.c2{stroke:#6B6B6B}.ln-lg.c2{fill:#6B6B6B}
.col-bar{background:#1A1A1A}
.dg-seg.c1{--sg:#1A1A1A}.dg-seg.c2{--sg:#8A8A8A}
.dg-dot{background:#1A1A1A}.dg-dot.c2{background:#8A8A8A}
.sk-box{stroke:#1A1A1A}.sk-edge{stroke:#A8A8A8}
.tb{background:#111;border-radius:0;box-shadow:none}
.tb button{color:#fff}
.tb button:hover{background:#333;color:#fff}
footer.ft{border-top:3px double #111;padding-top:16px;color:var(--muted)}
@media(max-width:760px){.kps{grid-template-columns:1fr}.hd h1{font-size:32px}
 .lede p{font-size:17px}.metric{border-left:none;border-top:1px solid var(--line)}}
"""


# ---------------------------------------------------------------------------
# premium —— 高级排版：青蓝克制、章节编号、全横向并列图形
#   参考微信 AI 录音笔纪要的视觉语言：
#   主色只有青蓝一个（+浅青同色系），警示用红，其余全是黑与灰。
#   章节用 Part 1 / 1-1 两级编号，图形一律横向并列，不做竖向堆叠。
# ---------------------------------------------------------------------------
PREMIUM_CSS = """
/* ===== 高级排版版式 ===== */
:root{
 --bg:#FFFFFF; --card:#FFFFFF; --ink:#14181C; --sub:#4A5158; --muted:#8A929B;
 --blue:#0F7C86; --blue-2:#3FA3AC; --blue-soft:#EAF4F5; --blue-line:#C9E3E6;
 --red:#C4362F; --red-soft:#FCEFEF; --red-line:#F2CFCF;
 --green:#1F7A52; --green-soft:#EDF6F1; --green-line:#C7E4D6;
 --amber:#B07A16; --amber-soft:#FBF5E9; --amber-line:#EADCBC;
 --line:#E6EAEC; --chip:#F2F5F6;
 --surface:#FAFBFB; --surface-2:#F5F7F8; --track:#EDF1F3;
 --pri-high:#0A5A63; --pri-high-2:#127C87; --pri-high-bg:#E5F1F2; --pri-high-line:#BFDDE0;
 --pri-mid:#0F7C86;  --pri-mid-2:#3FA3AC;  --pri-mid-bg:#EAF4F5;  --pri-mid-line:#C9E3E6;
 --pri-low:#7FB6BB; --pri-low-ink: #164A50;  --pri-low-2:#A8CED2;  --pri-low-bg:#F2F8F8;  --pri-low-line:#DCEDEF;
 --danger:#B03A3A; --danger-bg:#FBEDEC; --danger-line:#EFD2D0;
 --warn:#9A7420;   --warn-bg:#FAF5E9;   --warn-line:#EADFC6;
 --ok:#1F6F4A;     --ok-bg:#EDF5F1;     --ok-line:#C9E0D5;
 --info:#0F7C86;   --info-bg:#EAF4F5;   --info-line:#C9E3E6;
 --on-accent:#FFFFFF;
}
body{padding:0 0 80px;font-size:15.5px;line-height:1.72;background:#fff;
 color:var(--ink)}
.wrap{max-width:1160px}
/* ── 报头 ── */
.hd{background:#fff;border:none;border-radius:0;padding:54px 4px 22px;box-shadow:none;
 border-bottom:1px solid var(--line)}
.hd:after{display:none}
.hd .kicker{color:var(--blue);opacity:1;font-size:12.5px;font-weight:700;letter-spacing:.06em}
.hd h1{font-size:40px;line-height:1.15;letter-spacing:-.028em;font-weight:800;color:var(--ink);
 margin-top:12px}
.hd .metabar{justify-content:flex-start;margin-top:18px;gap:8px;flex-wrap:wrap}
.hd .metabar span{background:var(--blue-soft);border:1px solid var(--blue-line);
 color:var(--blue);font-size:12px;border-radius:20px;padding:5px 14px;font-weight:600}
/* ── 导语 ── */
.lede{background:#fff;border:none;border-left:none;border-radius:0;padding:22px 0 20px;
 margin-bottom:30px;border-bottom:1px solid var(--line)}
.lede .lab{color:var(--blue);font-size:11.5px;font-weight:800;letter-spacing:.18em;
 margin-bottom:9px}
.lede p{font-size:16.5px;line-height:1.78;color:var(--ink);font-weight:400;max-width:78ch}
.lede p b{color:var(--blue);font-weight:700}
/* ── 指标 ── */
.metrics{grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin-bottom:34px}
.metric{background:var(--surface);border:1px solid var(--line);border-radius:12px;
 padding:16px 18px;border-top:3px solid var(--blue)}
.metric .v{font-size:27px;color:var(--ink);font-weight:800;letter-spacing:-.02em}
.metric .v small{font-size:14px;font-weight:700;color:var(--muted)}
.metric .l{font-size:12.5px;color:var(--sub);margin-top:5px;font-weight:600}
.metric .n{font-size:11.5px;color:var(--muted)}
/* ── 章节：Part N + N-M 编号 ── */
section.blk{background:#fff;border:1px solid var(--line);border-radius:14px;
 padding:22px 26px 24px;margin-bottom:20px;box-shadow:0 1px 2px rgba(20,30,40,.03)}
h2.sec{font-size:17px;color:var(--ink);font-weight:800;letter-spacing:-.01em;
 margin-bottom:18px;display:flex;align-items:baseline;gap:11px;
 padding-bottom:13px;border-bottom:1px solid var(--line)}
h2.sec .no{background:none;color:var(--blue);width:auto;height:auto;font-size:11.5px;
 font-weight:800;letter-spacing:.1em;flex:none;
 border:1px solid var(--blue-line);background:var(--blue-soft);border-radius:6px;
 padding:3px 9px;align-self:center}
h2.sec .cnt{margin-left:auto;font-size:12px;color:var(--muted);font-weight:500}
/* ── 重点信息：横向并列小卡 ── */
/* 议题胶囊（横向并列） */
.pm-chips{display:flex;flex-wrap:wrap;gap:9px;margin:0 0 26px}
.pm-chip{display:inline-flex;align-items:center;gap:7px;background:var(--blue-soft);
 border:1px solid var(--blue-line);border-radius:20px;padding:7px 15px 7px 12px;
 font-size:13.5px;color:var(--blue);font-weight:600;line-height:1.45}
.pm-chip:before{content:"◉";font-size:9px;opacity:.75}
.kps{grid-template-columns:repeat(auto-fill,minmax(268px,1fr));gap:11px}
.kp{background:var(--surface);border:1px solid var(--line);border-radius:11px;
 padding:14px 16px 14px 17px;font-size:14.5px;color:var(--ink);line-height:1.62;
 position:relative}
.kp:before{content:"";position:absolute;left:0;top:13px;bottom:13px;width:3px;
 background:var(--blue);border-radius:0 3px 3px 0}
.kp:before,.kp{background-clip:padding-box}
.kp:hover{background:var(--blue-soft);border-color:var(--blue-line)}
/* ── 图表 ── */
.charts{grid-template-columns:1fr 1fr;gap:16px;align-items:start}
.chart{background:var(--surface);border:1px solid var(--line);border-radius:13px;
 padding:17px 19px 19px;min-height:250px}
.chart.wide{grid-column:1 / -1;min-height:200px}
.chart .ct{font-size:13px;color:var(--ink);font-weight:700;margin-bottom:14px;
 display:flex;align-items:center;gap:8px;flex:none;padding-bottom:9px;
 border-bottom:1px solid var(--line)}
.chart .ct i{font-style:normal;font-size:14px;color:var(--blue)}
.chart .cb{flex:1 1 auto;display:flex;flex-direction:column;justify-content:center}
/* 卡片套嵌：图表内再一层浅底子卡（参考设计的关键层次） */
.chart .cb>.bars,.chart .cb>.gauges,.chart .cb>.cols,.chart .cb>.donut,
.chart .cb>.tl,.chart .cb>.flow,.chart .cb>.cmp,.chart .cb>.logic,
.chart .cb>.mtx,.chart .cb>.chline,.chart .cb>.linesvg,.chart .cb>.sketch{
 background:#fff;border:1px solid var(--line);border-radius:11px;padding:15px 16px;
 margin:0}
.chart .cb>.linesvg,.chart .cb>.sketch{background:#fff;border:1px solid var(--line);
 padding:12px 14px}
.chart .cb>.flow{background:#fff;border:1px solid var(--line)}
.chart .cb>.cmp{background:#fff;border:1px solid var(--line)}
/* 横向条形图（参考设计的主图形） */
.bars{display:flex;flex-direction:column;gap:15px}
.bar{display:grid;grid-template-columns:104px 1fr 78px;align-items:center;gap:12px}
.bar .bl{color:var(--ink);text-align:right;font-weight:600;font-size:13px}
.bar .bt{height:26px;border-radius:5px;background:var(--track);overflow:hidden}
.bar .bf{height:100%;border-radius:5px;background:var(--blue)}
.bar .bv{font-weight:700;color:var(--blue);font-variant-numeric:tabular-nums;font-size:13px}
.bar.hot .bf{background:var(--red)}
.bar.hot .bv{color:var(--red)}
/* 流程：横向并列 */
.flow{display:flex;flex-wrap:wrap;align-items:stretch;gap:0}
.flow .st{background:#fff;border:1px solid var(--blue-line);border-radius:9px;
 padding:14px 13px 14px 16px;font-size:13.5px;color:var(--ink);line-height:1.5;
 display:flex;align-items:center;min-height:72px;flex:1 1 0;min-width:104px;
 position:relative}
.flow .st b{position:absolute;left:0;top:0;bottom:0;width:3px;background:var(--blue);
 border-radius:9px 0 0 9px}
.flow .ar{display:flex;align-items:center;color:var(--blue);font-size:16px;padding:0 7px;
 flex:none;font-weight:700}
/* 对照：左右并列 */
.cmp{display:grid;grid-template-columns:1fr 1fr;gap:14px}
.cmpc{border-radius:11px;padding:15px 16px;border:1px solid var(--line);background:#fff}
.cmpc.l{background:var(--blue-soft);border-color:var(--blue-line)}
.cmpc.r{background:var(--red-soft);border-color:var(--red-line)}
.cmpc h4{margin:0 0 10px;font-size:13.5px;font-weight:800;color:var(--ink);
 padding-bottom:8px;border-bottom:1px solid var(--line)}
.cmpc.l h4{color:var(--blue)}.cmpc.r h4{color:var(--red)}
.cmpc ul{margin:0;padding-left:17px;font-size:13.5px;color:var(--sub);line-height:1.75}
/* 逻辑树：横向并列 */
.logic .root{display:inline-block;background:var(--blue);color:#fff;border-radius:8px;
 padding:8px 18px;font-weight:700;font-size:13.5px;margin-bottom:14px}
.branches{display:grid;grid-template-columns:repeat(auto-fit,minmax(158px,1fr));gap:12px}
.branch{background:#fff;border:1px solid var(--line);border-top:3px solid var(--blue);
 border-radius:0 0 9px 9px;padding:13px 14px;min-height:62px}
.branch .nd{font-size:13.5px;font-weight:800;color:var(--ink);margin-bottom:6px}
.branch ul{margin:0;padding-left:15px;font-size:12.8px;color:var(--sub);line-height:1.6}
/* 刻度 */
.gauge .gt{height:14px;border-radius:4px;background:var(--track);overflow:hidden}
.gauge .gf{height:100%;border-radius:4px;background:var(--blue)}
.gauge.hot .gf{background:var(--red)}
.gauge .gv{color:var(--blue);font-weight:800}
.gauge.hot .gv{color:var(--red)}
/* 矩阵 */
.q{border-radius:11px;padding:14px 15px;border:1px solid var(--line);background:#fff}
.q .qh{font-size:13px;font-weight:800;margin-bottom:9px;color:var(--ink)}
.q.q1{background:var(--danger-bg);border-color:var(--danger-line)}.q.q1 .qh{color:var(--danger)}
.q.q2{background:var(--info-bg);border-color:var(--info-line)}.q.q2 .qh{color:var(--info)}
.q.q3{background:var(--warn-bg);border-color:var(--warn-line)}.q.q3 .qh{color:var(--warn)}
.q.q4{background:var(--surface-2)}.q.q4 .qh{color:var(--muted)}
.q ul{margin:0;padding-left:15px;font-size:13px;color:var(--sub);line-height:1.7}
/* 依赖链 */
.chline .cn{background:var(--blue);color:#fff;box-shadow:0 0 0 3px #fff}
.chline .chn:before{background:linear-gradient(180deg,var(--blue-line),var(--line))}
.chline .chn:nth-child(n+2) .cn{background:var(--blue-2)}
.chline .chn:nth-child(n+4) .cn{background:#9BB4B7}
/* 模块 */
.mod{border:1px solid var(--line);border-left:3px solid var(--blue);border-radius:0 11px 11px 0;
 padding:15px 17px;background:var(--surface)}
.mod h3{font-size:14.5px;border-bottom:1px solid var(--line)}
/* 两级编号 Part N / N-M */
.pm-no{display:inline-flex;align-items:center;justify-content:center;
 font-size:11px;font-weight:800;color:var(--blue);background:var(--blue-soft);
 border:1px solid var(--blue-line);border-radius:5px;padding:2px 7px;flex:none;
 letter-spacing:.04em}
.mod h3 .mic{color:var(--blue);opacity:.8}
ul.mdet li{background:#fff;border:1px solid var(--line);border-radius:8px;color:var(--sub)}
ul.mdet li .mdot{background:var(--blue);opacity:.6}
/* 决策 */
.dec{background:var(--ok-bg);border:1px solid var(--ok-line);border-left:3px solid var(--ok);
 border-radius:0 10px 10px 0;font-size:14.5px;color:var(--ink)}
.dec .ck{color:var(--ok)}
/* 风险 */
.risk{background:var(--danger-bg);border:1px solid var(--danger-line);border-left:3px solid var(--danger);
 border-radius:0 10px 10px 0;font-size:14px;color:var(--danger)}
/* 待办 */
.gantt .gtrack{background:var(--track);border-radius:5px}
.gantt .gbar{background:var(--pri-low);border-radius:5px}
.gantt .gbar.p-高{background:var(--pri-high)}
.gantt .gbar.p-中{background:var(--pri-mid)}
.gantt .gbar.p-低{background:#8A929B}
.gantt .glabel{color:#fff}
/* 表格 */
table.td th{background:var(--surface-2);color:var(--ink);font-weight:700;border-radius:0;
 border-bottom:1px solid var(--line)}
table.td th:first-child{border-radius:8px 0 0 8px}
table.td th:last-child{border-radius:0 8px 8px 0}
table.td td{border-bottom:1px solid var(--line);color:var(--sub)}
table.td td.task{color:var(--ink);font-weight:600}
/* 图表配色同步 */
.ln-line{stroke:var(--blue)}.ln-dot{stroke:var(--blue)}.ln-lg{fill:var(--blue)}
.ln-line.c2{stroke:var(--blue-2)}.ln-dot.c2{stroke:var(--blue-2)}.ln-lg.c2{fill:var(--blue-2)}
.col-bar{background:linear-gradient(180deg,var(--blue-2),var(--blue))}
.dg-seg.c1{--sg:var(--blue)}.dg-seg.c2{--sg:var(--blue-2)}
.dg-seg.c3{--sg:#7FB6BB}.dg-seg.c4{--sg:#B3D3D6}.dg-seg.c5{--sg:#DCEBEC}
.dg-dot{background:var(--blue)}.dg-dot.c2{background:var(--blue-2)}
.dg-dot.c3{background:#7FB6BB}.dg-dot.c4{background:#B3D3D6}.dg-dot.c5{background:#DCEBEC}
.dg-ring{background:transparent}
.sk-box{stroke:var(--blue)}
.tb{background:rgba(255,255,255,.94);backdrop-filter:blur(18px);
 border:1px solid var(--line);border-radius:20px}
footer.ft{font-size:12px;color:var(--muted);margin-top:34px}
@media(max-width:760px){.charts{grid-template-columns:1fr}}
@media print{
 body{padding:0}
 section.blk{break-inside:avoid;box-shadow:none}
 .tb{display:none!important}
}
"""



# ---------------------------------------------------------------------------
# cyber —— 科技炫彩（赛博朋克）：霓虹青紫、深空底、辉光描边
# ---------------------------------------------------------------------------
CYBER_CSS = """
:root{
 --bg:#060A14; --card:#0B1220; --ink:#E6F4FF; --sub:#9DB6D2; --muted:#63799B;
 --blue:#00E5FF; --blue-2:#B14BFF; --blue-soft:rgba(0,229,255,.07);
 --blue-line:rgba(0,229,255,.30);
 --red:#FF2E88; --red-soft:rgba(255,46,136,.08); --red-line:rgba(255,46,136,.38);
 --amber:#FFB020; --amber-soft:rgba(255,176,32,.08); --amber-line:rgba(255,176,32,.38);
 --green:#3DFFAB; --green-soft:rgba(61,255,171,.08); --green-line:rgba(61,255,171,.34);
 --line:rgba(0,229,255,.16); --chip:rgba(0,229,255,.07);
 --surface:#080E1A; --surface-2:#0C1424; --track:rgba(0,229,255,.12);
 --pri-high:#00E5FF; --pri-high-2:#4DD8FF; --pri-high-bg:rgba(0,229,255,.10);
 --pri-high-line:rgba(0,229,255,.42);
 --pri-mid:#B14BFF;  --pri-mid-2:#D07BFF;  --pri-mid-bg:rgba(177,75,255,.10);
 --pri-mid-line:rgba(177,75,255,.40);
 --pri-low:#FF2E88;  --pri-low-2:#FF6BAE;  --pri-low-bg:rgba(255,46,136,.09);
 --pri-low-line:rgba(255,46,136,.36); --pri-low-ink:#FFB9D6;
 --danger:#FF2E88; --danger-bg:rgba(255,46,136,.08); --danger-line:rgba(255,46,136,.38);
 --warn:#FFB020;    --warn-bg:rgba(255,176,32,.08);  --warn-line:rgba(255,176,32,.38);
 --ok:#3DFFAB;      --ok-bg:rgba(61,255,171,.08);    --ok-line:rgba(61,255,171,.34);
 --info:#00E5FF;    --info-bg:rgba(0,229,255,.07);    --info-line:rgba(0,229,255,.32);
 --on-accent:#04121C;
}
body{
 background:
  radial-gradient(1100px 600px at 12% -8%, rgba(177,75,255,.16), transparent 60%),
  radial-gradient(900px 520px at 92% 4%, rgba(0,229,255,.14), transparent 62%),
  repeating-linear-gradient(0deg, rgba(0,229,255,.045) 0 1px, transparent 1px 46px),
  repeating-linear-gradient(90deg, rgba(0,229,255,.045) 0 1px, transparent 1px 46px),
  var(--bg);
 color:var(--ink);
}
.wrap{max-width:1160px}
.hd{background:linear-gradient(135deg,rgba(0,229,255,.16),rgba(177,75,255,.14) 55%,rgba(255,46,136,.10));
 border:1px solid rgba(0,229,255,.34);border-radius:6px;
 box-shadow:0 0 0 1px rgba(0,229,255,.08), 0 12px 44px rgba(0,229,255,.16);
 padding:22px 30px}
.hd:after{background:radial-gradient(circle,rgba(0,229,255,.20),transparent 68%);
 right:-90px;top:-100px;width:320px;height:320px}
.hd .kicker{color:#7DEBFF;letter-spacing:3.4px;opacity:.9}
.hd h1{font-size:27px;letter-spacing:.6px;
 text-shadow:0 0 18px rgba(0,229,255,.45)}
.hd .metabar span{background:rgba(0,229,255,.08);border-color:rgba(0,229,255,.34);
 color:#BFF3FF}
section.blk{background:var(--card);border:1px solid rgba(0,229,255,.20);border-radius:6px;
 padding:16px 20px;box-shadow:0 0 0 1px rgba(0,229,255,.05), 0 10px 30px rgba(0,0,0,.42)}
h2.sec{color:var(--blue);letter-spacing:1.1px;text-shadow:0 0 14px rgba(0,229,255,.35)}
h2.sec .no{background:linear-gradient(135deg,#00E5FF,#B14BFF);color:#04121C;border-radius:3px;
 box-shadow:0 0 14px rgba(0,229,255,.45)}
h2.sec .cnt{color:var(--muted)}
.lede{background:rgba(0,229,255,.05);border-color:rgba(0,229,255,.24);
 border-left-color:var(--blue);border-radius:4px}
.lede .lab{color:#7DEBFF;letter-spacing:2.2px}
.metric{background:var(--surface);border-color:rgba(0,229,255,.20);border-top:2px solid var(--blue);
 border-radius:6px}
.metric .v{color:#5BEBFF;text-shadow:0 0 16px rgba(0,229,255,.40)}
.kp{background:rgba(0,229,255,.05);border:1px solid rgba(0,229,255,.18);
 border-left:3px solid var(--blue);border-radius:3px;color:var(--ink)}
.kp:before{background:var(--blue);box-shadow:0 0 10px rgba(0,229,255,.75)}
.kp-tag{background:rgba(177,75,255,.14);border-color:rgba(177,75,255,.42);color:#D9B0FF}
.mod{background:var(--surface);border-color:rgba(0,229,255,.18);border-left-color:var(--blue);
 border-radius:2px 6px 6px 2px}
.mod h3{border-bottom-color:rgba(0,229,255,.16)}
.mod h3 .mic{color:var(--blue-2)}
ul.mdet li{background:rgba(0,229,255,.035);border-color:rgba(0,229,255,.14);color:var(--sub)}
ul.mdet li .mdot{background:var(--blue-2);box-shadow:0 0 8px rgba(177,75,255,.7)}
.chart{background:var(--surface);border-color:rgba(0,229,255,.18);border-radius:6px}
.chart .ct{color:#7DEBFF;border-bottom-color:rgba(0,229,255,.16)}
.chart .ct i{filter:drop-shadow(0 0 6px rgba(0,229,255,.6))}
.dec{background:rgba(61,255,171,.07);border-color:rgba(61,255,171,.30);border-radius:4px}
.dec .ck{color:var(--ok);text-shadow:0 0 10px rgba(61,255,171,.6)}
.risk{background:rgba(255,46,136,.07);border-color:rgba(255,46,136,.34);color:#FFC9DE;
 border-radius:4px}
.stance{background:rgba(0,229,255,.06);border-color:rgba(0,229,255,.26);border-radius:4px}
.stance.warn{background:rgba(255,176,32,.07);border-color:rgba(255,176,32,.32)}
.stance.danger{background:rgba(255,46,136,.07);border-color:rgba(255,46,136,.34)}
.cmpc{background:var(--surface);border-color:rgba(0,229,255,.20);border-radius:4px}
.cmpc.l{background:rgba(0,229,255,.06);border-color:rgba(0,229,255,.30)}
.cmpc.r{background:rgba(177,75,255,.07);border-color:rgba(177,75,255,.32)}
.q{background:var(--surface);border-color:rgba(0,229,255,.18);border-radius:4px}
.q.q1{background:rgba(255,46,136,.08);border-color:rgba(255,46,136,.32)}
.q.q2{background:rgba(0,229,255,.06);border-color:rgba(0,229,255,.30)}
.q.q3{background:rgba(255,176,32,.07);border-color:rgba(255,176,32,.32)}
table.td th{background:rgba(0,229,255,.08);color:#7DEBFF;border-bottom-color:rgba(0,229,255,.24)}
table.td td{border-bottom-color:rgba(0,229,255,.12)}
.pill.p-高{background:rgba(0,229,255,.12);color:#5BEBFF;border-color:rgba(0,229,255,.42)}
.pill.p-中{background:rgba(177,75,255,.12);color:#D9B0FF;border-color:rgba(177,75,255,.40)}
.pill.p-低{background:rgba(255,46,136,.10);color:#FF9FC8;border-color:rgba(255,46,136,.36)}
.mtags span{background:rgba(0,229,255,.06);border-color:rgba(0,229,255,.26);color:#BFF3FF;
 border-radius:3px}
.mtags span b{color:#7DEBFF}
.pblk{border-color:rgba(0,229,255,.22)}
.phd{border-bottom-color:rgba(0,229,255,.22)}
.phd .pno{background:linear-gradient(135deg,#00E5FF,#B14BFF);color:#04121C;border-radius:3px;
 box-shadow:0 0 14px rgba(0,229,255,.42);letter-spacing:2.4px}
.phd .pname{color:#E6F4FF;text-shadow:0 0 16px rgba(0,229,255,.30)}
.psec h3.pst{color:#7DEBFF}
.psec h3.pst:before{background:linear-gradient(180deg,#00E5FF,#B14BFF);box-shadow:0 0 10px rgba(0,229,255,.55)}
.psec h3.pst .pcnt{background:rgba(0,229,255,.08);color:#7DEBFF}
.pnote{color:var(--muted)}
.revblk{border-left-color:var(--blue-2);box-shadow:0 0 0 1px rgba(177,75,255,.08), 0 10px 30px rgba(177,75,255,.14)}
.gantt .gbar.p-高{background:linear-gradient(90deg,#00E5FF,#4DD8FF)}
.gantt .gbar.p-中{background:linear-gradient(90deg,#B14BFF,#D07BFF)}
.gantt .gbar.p-低{background:linear-gradient(90deg,#FF2E88,#FF6BAE)}
.gantt .gtrack{background:rgba(0,229,255,.10)}
.gantt .gt{color:var(--ink)}
.gantt .gdue{color:#5BEBFF}
.tl:before{background:linear-gradient(180deg,#00E5FF,#B14BFF)}
.tl .ti:before{border-color:var(--blue);box-shadow:0 0 0 3px rgba(0,229,255,.16)}
.tl .ti .d{color:#5BEBFF}
.people .person{background:var(--surface);border-color:rgba(0,229,255,.18);border-radius:4px}
.ps-支持{background:rgba(61,255,171,.10);color:#3DFFAB;border-color:rgba(61,255,171,.34)}
.ps-反对{background:rgba(255,46,136,.10);color:#FF2E88;border-color:rgba(255,46,136,.34)}
.ps-待定{background:rgba(255,176,32,.10);color:#FFB020;border-color:rgba(255,176,32,.34)}
.agenda .ag{background:var(--surface);border-color:rgba(0,229,255,.16);border-radius:4px}
.ag .an{background:rgba(177,75,255,.16);color:#D9B0FF}
.quote{background:rgba(0,229,255,.05);border-left-color:var(--blue);border-radius:0 4px 4px 0}
.qa{background:var(--surface);border-color:rgba(0,229,255,.16);border-radius:4px}
.qa .who{background:rgba(177,75,255,.12);border-color:rgba(177,75,255,.36);color:#D9B0FF}
.ln-line{stroke:var(--blue);filter:drop-shadow(0 0 5px rgba(0,229,255,.5))}
.ln-dot{stroke:var(--blue);filter:drop-shadow(0 0 6px rgba(0,229,255,.65))}
.col-bar{background:linear-gradient(180deg,#4DD8FF,#00E5FF)}
.dg-ring{filter:drop-shadow(0 0 10px rgba(0,229,255,.35))}
.cnmapsvg path{stroke:#0B1220}
.cnmapsvg .mp-ln{fill:#E6F4FF}
.cnmapsvg .mp-lv{fill:#9DB6D2}
.cnmapsvg .mp-ln,.cnmapsvg .mp-lv{stroke:var(--card)}
.tb{background:rgba(11,18,32,.96);border-color:rgba(0,229,255,.30);
 box-shadow:0 8px 30px rgba(0,229,255,.18)}
.tb button{color:#9DB6D2}
.tb button:hover{background:rgba(0,229,255,.10);color:#5BEBFF}
footer.ft{color:var(--muted);letter-spacing:.6px}
"""




# ===========================================================================
# 组件 CSS 层（各风格共用）—— 高级组件的结构与排版
# ===========================================================================
# 硬约束（用户审美）：
#   · 零渐变 / 零光晕 / 零重投影 / 零毛玻璃
#   · 纯扁平；亮色系纯白底，深色系纯平深底
#   · 文字一律用文字版令牌 --ui-text / --ui-text-2 / --ui-text-3 /
#     --ui-accent-text / --ui-ok-text / --ui-warn-text
#   · 零 emoji（图标一律内联 SVG）
COMPONENT_CSS = """
/* ========================================================================
   ★ ★ ★ 2026-12-10：★ ★ ★ **排版一致性「槽位（gutter）」规则** ★ ★ ★
   —— 根因：★ 「开篇块（核心结论 cmp-tldr / 关键指标 cmp-kpi）」是**裸 div**，
   ——      没有 section.blk 的那层盒子 ⇒ 它们的**内容框左边界**和后面
   ——      section.blk 的内容框左边界对不上（★ 实测 classic：★ kpi 差 21px ★）。
   ——      ⇒ 用户看到「第一二行宽度和后面的行不一样」。
   —— 修法：★ ★ ★ 引入一个全局「槽位」变量 --ui-gutter，★ ★ ★
   ——      ★ 所有顶层内容行（抬头 / 标签 / 导语 / 指标 / 章节）统一用它 ★ ★ ★
   ——      ⇒ 内容框左右边界必然一致，★ 换任何版式都一致 ★
   ======================================================================== */
:root{--ui-gutter:21px}

/* ---------- 图标 ---------- */
.ci{vertical-align:-2px;flex:none}
.ci-h{color:var(--ui-accent-text)}
.ci-m{color:var(--ui-accent-text)}
.ci-s{color:var(--ui-text-3)}
.ci-s.ci{opacity:.9}

/* ---------- 组件标题栏 ---------- */
.cmp-blk .chead{display:flex;align-items:center;gap:8px;margin-bottom:12px;
 padding-bottom:9px;border-bottom:1px solid var(--line)}
.cmp-blk .chead .ci{width:15px;height:15px}
.cmp-blk .chead .ctit{font-size:14px;font-weight:800;color:var(--ui-text);letter-spacing:.2px}
.cmp-blk .chead .ccnt{margin-left:auto;font-size:12px;font-weight:600;color:var(--ui-text-3)}
.cmp-blk .chead .cbadge{margin-left:auto;font-size:11.5px;font-weight:700;color:var(--ui-accent-text);
 background:var(--ui-accent-soft);border-radius:20px;padding:2px 9px}
.cmp-blk .chead .cno{display:inline-flex;align-items:center;justify-content:center;
 min-width:22px;height:22px;padding:0 6px;border-radius:6px;background:var(--ui-accent);
 color:var(--ui-text-inv);font-size:12px;font-weight:800;flex:none}
.cmp-blk .chead .cno+.ci{margin-left:2px}

/* ---------- 关键指标条（KPI） ---------- */
.cmp-kpi{display:grid;grid-template-columns:repeat(auto-fit,minmax(168px,1fr));gap:10px;
 margin-bottom:12px}
.cmp-kpi .kpi-c{background:var(--ui-surface);border:1px solid var(--ui-line);
 border-radius:12px;padding:13px 16px 12px;border-top:3px solid var(--ui-accent);
 display:flex;flex-direction:column;justify-content:flex-start;min-height:84px}
.cmp-kpi .vwrap{display:flex;align-items:baseline;gap:4px;flex-wrap:wrap}
.cmp-kpi .v{font-size:26px;font-weight:800;color:var(--ui-accent-text);line-height:1.12;
 letter-spacing:-.4px;font-variant-numeric:tabular-nums}
.cmp-kpi .v-empty{color:var(--ui-text-3)}
.cmp-kpi .u{font-size:12.5px;font-weight:700;color:var(--ui-text-2)}
.cmp-kpi .k{font-size:12.5px;font-weight:700;color:var(--ui-text-2);margin-top:5px;line-height:1.4}
.cmp-kpi .n{font-size:11.5px;color:var(--ui-text-3);margin-top:3px;line-height:1.45}

/* ---------- 摘要导语（TL;DR） ---------- */
.cmp-tldr{background:var(--ui-surface);border:1px solid var(--ui-line);
 border-left:4px solid var(--ui-accent);border-radius:4px 12px 12px 4px;
 padding:14px 18px;margin-bottom:12px}
.cmp-tldr .tl-lab{display:flex;align-items:center;gap:7px;font-size:11.5px;font-weight:800;
 letter-spacing:1.4px;color:var(--ui-accent-text);margin-bottom:7px}
.cmp-tldr .tl-lab span{letter-spacing:.2px;font-weight:700}
.cmp-tldr .tl-q{margin:0 0 6px;font-size:15px;font-weight:700;color:var(--ui-text);line-height:1.6}
.cmp-tldr .tl-a{margin:0;font-size:14px;color:var(--ui-text-2);line-height:1.72}
.cmp-tldr .tl-a+.tl-a{margin-top:6px}

/* ---------- 决策卡片 ---------- */
.cmp-dec-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:10px}
.cmp-dec{display:flex;gap:10px;background:var(--ui-surface);border:1px solid var(--ui-line);
 border-radius:11px;padding:12px 14px}
.cmp-dec .dc-mark{width:26px;height:26px;border-radius:8px;background:var(--ui-ok-soft);
 color:var(--ui-ok-text);display:flex;align-items:center;justify-content:center;flex:none}
.cmp-dec .dc-mark .ci{width:15px;height:15px}
.cmp-dec .dc-body{min-width:0;flex:1}
.cmp-dec .dc-t{margin:0;font-size:14px;font-weight:600;color:var(--ui-text);line-height:1.6}
.cmp-dec .dc-meta{display:flex;flex-wrap:wrap;gap:6px 14px;margin-top:7px}
.cmp-dec .dm{display:inline-flex;align-items:center;gap:5px;font-size:12px;color:var(--ui-text-2)}
.cmp-dec .dm .dl{color:var(--ui-text-3)}

/* ---------- 待办卡片 ---------- */
.cmp-todo-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(272px,1fr));gap:10px}
.cmp-todo{background:var(--ui-surface);border:1px solid var(--ui-line);border-radius:11px;
 padding:11px 14px;position:relative;display:flex;flex-direction:column;gap:7px}
.cmp-todo .pri{position:absolute;right:12px;top:11px;font-size:11px;font-weight:800;
 border-radius:20px;padding:2px 9px;letter-spacing:.3px}
.cmp-todo .pri.p-高{background:var(--ui-danger-soft);color:var(--ui-danger-text)}
.cmp-todo .pri.p-中{background:var(--ui-warn-soft);color:var(--ui-warn-text)}
.cmp-todo .pri.p-低{background:var(--ui-surface-2);color:var(--ui-text-2)}
.cmp-todo .tt{margin:0;padding-right:52px;font-size:13.5px;font-weight:600;color:var(--ui-text);
 line-height:1.58}
.cmp-todo .tm-row{display:flex;flex-wrap:wrap;gap:6px 14px;margin-top:auto}
.cmp-todo .tm{display:inline-flex;align-items:center;gap:5px;font-size:12px;color:var(--ui-text-3)}

/* ---------- 时间轴 ---------- */
.cmp-timeline{list-style:none;margin:0;padding:0 0 0 26px;position:relative}
.cmp-timeline:before{content:"";position:absolute;left:6px;top:10px;bottom:10px;width:2px;
 background:var(--ui-line)}
.cmp-timeline .tl-i{position:relative;padding:0 0 16px}
.cmp-timeline .tl-i:last-child{padding-bottom:0}
.cmp-timeline .tl-dot{position:absolute;left:-25px;top:4px;width:11px;height:11px;
 border-radius:50%;background:var(--ui-surface);border:3px solid var(--ui-accent)}
.cmp-timeline .tl-when{font-size:12.5px;font-weight:800;color:var(--ui-accent-text);
 letter-spacing:.2px;margin-bottom:2px}
.cmp-timeline .tl-what{display:flex;flex-wrap:wrap;align-items:baseline;gap:8px}
.cmp-timeline .tl-ms{font-size:14px;color:var(--ui-text);font-weight:600;line-height:1.55}
.cmp-timeline .tl-meta{display:flex;flex-wrap:wrap;gap:6px 14px;margin-top:4px;width:100%}
.cmp-timeline .tm{display:inline-flex;align-items:center;gap:5px;font-size:12px;color:var(--ui-text-3)}
.cmp-timeline .tn{font-size:12px;color:var(--ui-text-3)}

/* ---------- 对比矩阵 ---------- */
.cmp-cmp{display:flex;flex-direction:column;gap:12px}
.cmp-matrix{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.cmp-side{background:var(--ui-surface);border:1px solid var(--ui-line);border-radius:12px;
 padding:13px 15px}
.cmp-side.s-a{border-top:3px solid var(--ui-accent)}
.cmp-side.s-b{border-top:3px solid var(--ui-accent-2)}
.cmp-side .s-tag{font-size:11px;font-weight:800;letter-spacing:1.4px;color:var(--ui-text-3);
 margin-bottom:5px}
.cmp-side.s-a .s-tag{color:var(--ui-accent-text)}
.cmp-side.s-b .s-tag{color:var(--ui-accent-2-text)}
.cmp-side .s-name{font-size:14px;font-weight:800;color:var(--ui-text);margin-bottom:9px;
 line-height:1.45}
.cmp-side .s-list{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:6px}
.cmp-side .s-list li{position:relative;padding-left:15px;font-size:13px;color:var(--ui-text-2);
 line-height:1.55}
.cmp-side .s-list li:before{content:"";position:absolute;left:2px;top:8px;width:5px;height:5px;
 border-radius:2px;background:var(--ui-accent);transform:rotate(45deg)}
.cmp-side.s-b .s-list li:before{background:var(--ui-accent-2)}
@media(max-width:640px){.cmp-matrix{grid-template-columns:1fr}}

/* ---------- 优先级矩阵（四象限） ---------- */
.cmp-matrix-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:10px}
.cmp-matrix-grid .mx-c{background:var(--ui-surface);border:1px solid var(--ui-line);
 border-radius:11px;padding:12px 13px}
.cmp-matrix-grid .mx-q{font-size:12.5px;font-weight:800;color:var(--ui-text);margin-bottom:8px}
.cmp-matrix-grid .mx-list{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:5px}
.cmp-matrix-grid .mx-list li{font-size:12.5px;color:var(--ui-text-2);line-height:1.5;
 padding-left:12px;position:relative}
.cmp-matrix-grid .mx-list li:before{content:"";position:absolute;left:1px;top:7px;width:4px;
 height:4px;border-radius:50%;background:var(--ui-accent)}

/* ---------- 流程链 ---------- */
.cmp-flow{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:8px;counter-reset:fc}
.cmp-flow .fc-n{display:flex;align-items:center;gap:8px;background:var(--ui-surface);
 border:1px solid var(--ui-line);border-radius:10px;padding:9px 13px;flex:1 1 150px;min-width:0}
.cmp-flow .fc-i{width:21px;height:21px;border-radius:7px;background:var(--ui-accent);
 color:var(--ui-text-inv);font-size:11.5px;font-weight:800;display:flex;align-items:center;
 justify-content:center;flex:none}
.cmp-flow .fc-t{font-size:13px;font-weight:600;color:var(--ui-text);line-height:1.45}

/* ---------- 步骤 ---------- */
.cmp-steps{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:7px}
.cmp-steps li{display:flex;align-items:flex-start;gap:10px;background:var(--ui-surface);
 border:1px solid var(--ui-line);border-radius:10px;padding:10px 13px}
.cmp-steps .sp-i{width:22px;height:22px;border-radius:7px;background:var(--ui-accent-soft);
 color:var(--ui-accent-text);font-size:12px;font-weight:800;display:flex;align-items:center;
 justify-content:center;flex:none}
.cmp-steps .sp-t{font-size:13.5px;color:var(--ui-text);line-height:1.55}

/* ---------- 风险与卡点 ---------- */
.cmp-risk{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:8px}
.cmp-risk .rk-i{display:flex;gap:10px;background:var(--ui-surface);border:1px solid var(--ui-line);
 border-radius:11px;padding:11px 13px;border-left:3px solid var(--ui-text-3)}
.cmp-risk .rk-i.lv-高{border-left-color:var(--ui-danger)}
.cmp-risk .rk-i.lv-中{border-left-color:var(--ui-warn)}
.cmp-risk .rk-i.lv-低{border-left-color:var(--ui-ok)}
.cmp-risk .rk-ic{width:24px;height:24px;border-radius:8px;background:var(--ui-surface-2);
 color:var(--ui-text-3);display:flex;align-items:center;justify-content:center;flex:none}
.cmp-risk .rk-i.lv-高 .rk-ic{background:var(--ui-danger-soft);color:var(--ui-danger-text)}
.cmp-risk .rk-i.lv-中 .rk-ic{background:var(--ui-warn-soft);color:var(--ui-warn-text)}
.cmp-risk .rk-i.lv-低 .rk-ic{background:var(--ui-ok-soft);color:var(--ui-ok-text)}
.cmp-risk .rk-ic .ci{width:15px;height:15px}
.cmp-risk .rk-b{flex:1;min-width:0}
.cmp-risk .rk-t{margin:0;font-size:13.5px;color:var(--ui-text);line-height:1.58}
.cmp-risk .rk-m{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-top:6px}
.cmp-risk .rv{font-size:11px;font-weight:800;border-radius:20px;padding:1px 9px}
.cmp-risk .rv.lv-高{background:var(--ui-danger-soft);color:var(--ui-danger-text)}
.cmp-risk .rv.lv-中{background:var(--ui-warn-soft);color:var(--ui-warn-text)}
.cmp-risk .rv.lv-低{background:var(--ui-ok-soft);color:var(--ui-ok-text)}
.cmp-risk .ro{display:inline-flex;align-items:center;gap:5px;font-size:12px;color:var(--ui-text-3)}

/* ---------- 问答 ---------- */
.cmp-qa{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:10px}
.cmp-qa .qa-i{background:var(--ui-surface);border:1px solid var(--ui-line);border-radius:12px;
 padding:12px 15px}
.cmp-qa .qa-row{display:flex;gap:10px}
.cmp-qa .qa-row.a{margin-top:10px;padding-top:10px;border-top:1px dashed var(--ui-line)}
.cmp-qa .q-tag{width:22px;height:22px;border-radius:7px;background:var(--ui-accent-soft);
 color:var(--ui-accent-text);font-size:12px;font-weight:800;display:flex;align-items:center;
 justify-content:center;flex:none}
.cmp-qa .qa-row.a .q-tag{background:var(--ui-ok-soft);color:var(--ui-ok-text)}
.cmp-qa .q-b{flex:1;min-width:0}
.cmp-qa .q-t{margin:0;font-size:13.5px;color:var(--ui-text);line-height:1.6}
.cmp-qa .qa-row.a .q-t{color:var(--ui-text-2)}
.cmp-qa .q-who{display:inline-block;margin-top:5px;font-size:12px;font-weight:700;
 color:var(--ui-text-3)}

/* ---------- 关键原话 ---------- */
.cmp-quotes{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:10px}
.cmp-quote{margin:0;background:var(--ui-surface);border:1px solid var(--ui-line);
 border-left:3px solid var(--ui-accent);border-radius:4px 11px 11px 4px;padding:13px 16px}
.cmp-quote p{margin:0;font-size:14px;color:var(--ui-text);line-height:1.66;font-weight:500}
.cmp-quote cite{display:block;margin-top:7px;font-style:normal;font-size:12px;
 color:var(--ui-text-3);font-weight:600}

/* ---------- 议题与结论 ---------- */
.cmp-agenda{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:8px}
.cmp-agenda .ag-i{display:flex;gap:10px;align-items:flex-start}
.cmp-agenda .ag-n{width:7px;height:7px;border-radius:2px;background:var(--ui-accent);
 transform:rotate(45deg);margin-top:8px;flex:none}
.cmp-agenda .ag-b{flex:1;min-width:0;display:flex;flex-wrap:wrap;align-items:baseline;gap:8px}
.cmp-agenda .ag-t{font-size:13.5px;font-weight:700;color:var(--ui-text);line-height:1.55}
.cmp-agenda .ag-r{font-size:13px;color:var(--ui-text-2);line-height:1.55}
.cmp-agenda .ag-o{display:inline-flex;align-items:center;gap:5px;font-size:12px;
 color:var(--ui-text-3)}

/* ---------- 参会人 ---------- */
.cmp-people{list-style:none;margin:0;padding:0;display:grid;
 grid-template-columns:repeat(auto-fill,minmax(216px,1fr));gap:8px}
.cmp-people .pp-i{display:flex;align-items:center;gap:9px;background:var(--ui-surface);
 border:1px solid var(--ui-line);border-radius:10px;padding:9px 12px;min-width:0}
.cmp-people .pp-av{width:28px;height:28px;border-radius:9px;background:var(--ui-accent-soft);
 color:var(--ui-accent-text);font-size:13px;font-weight:800;display:flex;align-items:center;
 justify-content:center;flex:none}
.cmp-people .pp-nm{font-size:13.5px;font-weight:700;color:var(--ui-text);white-space:nowrap;
 overflow:hidden;text-overflow:ellipsis}
.cmp-people .pp-r{font-size:12px;color:var(--ui-text-3);white-space:nowrap;overflow:hidden;
 text-overflow:ellipsis}
.cmp-people .pp-s{margin-left:auto;font-size:11px;font-weight:800;border-radius:20px;
 padding:1px 8px;background:var(--ui-surface-2);color:var(--ui-text-2);white-space:nowrap;
 flex:none}

/* ---------- 明细表 ---------- */
.cmp-tables{display:flex;flex-direction:column;gap:10px;overflow-x:auto}
.cmp-table{width:100%;border-collapse:collapse;font-size:13px}
.cmp-table th{text-align:left;font-size:12px;font-weight:800;color:var(--ui-text-2);
 padding:8px 12px;border-bottom:2px solid var(--ui-line);white-space:nowrap}
.cmp-table td{padding:9px 12px;color:var(--ui-text-2);border-bottom:1px solid var(--ui-line);
 line-height:1.5;vertical-align:top}
.cmp-table tr:last-child td{border-bottom:none}

/* ---------- 共识与分歧 ---------- */
.cmp-groups{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:10px}
.cmp-groups .gp-c{background:var(--ui-surface);border:1px solid var(--ui-line);border-radius:11px;
 padding:12px 14px}
.cmp-groups .gp-n{font-size:13px;font-weight:800;color:var(--ui-text);margin-bottom:8px}
.cmp-groups .gp-l{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:6px}
.cmp-groups .gp-l li{font-size:12.5px;color:var(--ui-text-2);line-height:1.55;padding-left:14px;
 position:relative}
.cmp-groups .gp-l li:before{content:"";position:absolute;left:2px;top:7px;width:4px;height:4px;
 border-radius:50%;background:var(--ui-accent)}

/* ---------- 要点提示 ---------- */
.cmp-callout{display:flex;flex-direction:column;gap:7px}
.cmp-callout .co-i{background:var(--ui-accent-soft);border:1px solid var(--ui-accent-line);
 border-radius:10px;padding:11px 14px;font-size:13.5px;color:var(--ui-text);line-height:1.6}

/* ---------- 通用：抬头（各风格覆盖） ---------- */
.hd-top{display:flex;align-items:center;gap:8px}
.hd .kicker{font-size:11.5px;letter-spacing:2.4px;font-weight:700}
.hd .lede-q{margin:0 0 6px;font-size:15px;font-weight:700;color:var(--ui-text);line-height:1.6}

/* ========================================================================
   ★ ★ ★ 2026-12-10：★ ★ ★ **顶层内容行「槽位统一」** ★ ★ ★
   —— 说明：★ 本块只是**兜底默认值**；★ ★ ★
   ——   真正的对齐由 render.py 里 JS `alignDocGutter` 统一完成
   ——   （★ 它会按每种版式的 section.blk 实际内容框，★ 动态算出基准并套用到
   ——     所有顶层行：★ 抬头 / 标签 / ★ ★ ★ 核心结论 cmp-tldr ★ ★ ★ /
   ——     ★ ★ ★ 关键指标 cmp-kpi ★ ★ ★ / 章节块）★★ ★ ★
   —— 本块保证 **没有 JS 时**（★ 打印 / 邮件客户端 / 部分阅读器）★ 也不会参差 ★ ★ ★
   ======================================================================== */
/* ★ 章节块：★ 内容框 = wrap.L + 20(padding) + 1(border) = wrap.L + 21 ★ */
section.blk{padding-left:20px;padding-right:20px}
/* ★ 导语（核心结论）：★ 左边框 4px + 左内边距 17px = 21px，★ 与章节块同槽 ★ */
.cmp-tldr{padding-left:17px;padding-right:20px}
/* ★ 指标卡条：★ 卡片外框贴齐 .wrap 两侧（与 section.blk 同宽）★★ ★ ★ */
.cmp-kpi{padding-left:0;padding-right:0;margin-left:0;margin-right:0}
/* ★ 标签行：★ 无边框，★ 直接给 21px 槽位 ★ */
.mtags{padding-left:21px;padding-right:21px}

/* ---------- 打印 ---------- */
@media print{
 .tb{display:none !important}
 body{background:#fff !important;padding:0 !important}
 .wrap{max-width:100% !important}
 section.blk,.cmp-kpi .kpi-c,.cmp-dec,.cmp-todo,.cmp-timeline .tl-i,
 .cmp-risk .rk-i,.cmp-qa .qa-i,.cmp-quote,.cmp-side,.cmp-flow .fc-n{
  break-inside:avoid;page-break-inside:avoid}
 .cmp-blk .chead{break-after:avoid;page-break-after:avoid}
 .charts .chart{break-inside:avoid;page-break-inside:avoid}
 .hd{break-after:avoid;page-break-after:avoid}
}
"""



# ===========================================================================
# 文字版令牌桥接
# ===========================================================================
# 纪要 HTML 是独立文档（导出后单文件可看），不加载 v5-tokens.css，
# 所以这里自带一套 --ui-* 文字版令牌（值与共享层一致）：
#   --ui-text / --ui-text-2 / --ui-text-3 / --ui-text-4
#   --ui-accent-text / --ui-ok-text / --ui-warn-text / --ui-danger-text
# 亮色系用深墨，深色系（dark / cyber）用浅墨 —— 对比度都按正文标准 ≥4.5:1。
TOKEN_CSS = """
:root{
 /* —— 亮色（默认）—— */
 --ui-text:#16202A;      /* ≥14.5:1 */
 --ui-text-2:#3D4A56;    /* ≥ 8.0:1 */
 --ui-text-3:#55636F;    /* ≥ 5.4:1 */
 --ui-text-4:#5F6B76;    /* ≥ 4.8:1 */
 --ui-accent-text:#0B4F86;
 --ui-accent:#0B5FA8;
 --ui-accent-2:#0E7A6E;
 --ui-accent-2-text:#0B6558;
 --ui-accent-soft:#EEF4FB;
 --ui-accent-line:#C9DCF0;
 --ui-accent-2-soft:#E9F5F2;
 --ui-accent-2-line:#BFDED8;
 --ui-surface:#FFFFFF;
 --ui-surface-2:#F4F6F9;
 --ui-line:#DDE3EA;
 --ui-line-2:#C8D2DC;
 --ui-ok-text:#1B7A52;
 --ui-ok-soft:#EAF7F1;
 --ui-ok:#1B7A52;
 --ui-warn-text:#8A5E12;
 --ui-warn-soft:#FDF4E6;
 --ui-warn:#8A5E12;
 --ui-danger-text:#A8321F;
 --ui-danger-soft:#FCEDEB;
 --ui-danger:#A8321F;
 --ui-text-inv:#FFFFFF;
 --ui-bg:#F4F5F7;
 --ui-card:#FFFFFF;
}
"""


# ===========================================================================
# 各风格的视觉语言
# ===========================================================================
# 每种风格 = 一套自己的排版规则（密度 / 圆角 / 分隔 / 强调方式）。
# 硬约束：零渐变、零光晕、零重投影、零毛玻璃。

CLASSIC_LANG = """
/* ===== 经典纪要：稳重 · 章节卡片 · 强分隔线 ===== */
body.vd-classic{--ui-accent:#0B5FA8;--ui-accent-text:#0B4F86;--ui-accent-soft:#EEF4FB;
 --ui-accent-line:#C9DCF0;--ui-accent-2:#0E7A6E;--ui-accent-2-text:#0B6558}
body.vd-classic .wrap{max-width:1140px}
body.vd-classic .hd{background:#0B4F86;border-radius:12px;padding:20px 28px 18px;
 border-bottom:4px solid #0B5FA8}
body.vd-classic .hd .hd-top{gap:9px}
body.vd-classic .hd .kicker{color:#BFD9F2}
body.vd-classic .hd h1{color:#FFFFFF}
body.vd-classic .hd .metabar span{background:rgba(255,255,255,.14);
 border:1px solid rgba(255,255,255,.24);color:#EAF2FA}
body.vd-classic .cl-blk{background:#FFFFFF;border:1px solid var(--ui-line);
 border-radius:10px;padding:16px 20px;margin-bottom:12px}
body.vd-classic .cl-head{display:flex;align-items:center;gap:9px;margin-bottom:13px;
 padding-bottom:10px;border-bottom:2px solid var(--ui-line)}
body.vd-classic .cl-head .cl-no{width:24px;height:24px;border-radius:5px;
 background:var(--ui-accent);color:#FFFFFF;font-size:12px;font-weight:800;
 display:flex;align-items:center;justify-content:center;flex:none}
body.vd-classic .cl-head .cl-tit{font-size:15px;font-weight:800;color:var(--ui-text);
 letter-spacing:.3px;margin:0}
body.vd-classic .cl-head .cl-cnt{margin-left:auto;font-size:12px;font-weight:700;
 color:var(--ui-text-3)}
body.vd-classic .cl-tldr{background:#F7FAFD;border:1px solid var(--ui-line);
 border-left:5px solid var(--ui-accent);border-radius:4px 10px 10px 4px;
 padding:14px 18px;margin-bottom:12px}
body.vd-classic .cl-tldr .cl-lab{display:flex;align-items:center;gap:7px;
 font-size:11.5px;font-weight:800;letter-spacing:1.5px;color:var(--ui-accent-text);
 margin-bottom:7px}
body.vd-classic .cl-tldr .cl-q{margin:0 0 6px;font-size:15.5px;font-weight:700;
 color:var(--ui-text);line-height:1.62}
body.vd-classic .cl-tldr .cl-a{margin:0;font-size:14px;color:var(--ui-text-2);line-height:1.72}
body.vd-classic .cl-kpi-row{display:grid;grid-template-columns:repeat(auto-fit,minmax(178px,1fr));
 gap:10px;margin-bottom:12px}
body.vd-classic .cl-kpi{background:#FFFFFF;border:1px solid var(--ui-line);
 border-top:3px solid var(--ui-accent);border-radius:8px;padding:13px 16px 12px}
body.vd-classic .cl-vw{display:flex;align-items:baseline;gap:4px;flex-wrap:wrap}
body.vd-classic .cl-v{font-size:26px;font-weight:800;color:var(--ui-accent-text);
 line-height:1.14;letter-spacing:-.4px;font-variant-numeric:tabular-nums}
body.vd-classic .cl-u{font-size:12.5px;font-weight:700;color:var(--ui-text-2)}
body.vd-classic .cl-k{font-size:12.5px;font-weight:700;color:var(--ui-text-2);margin-top:5px}
body.vd-classic .cl-n{font-size:11.5px;color:var(--ui-text-3);margin-top:3px}
body.vd-classic .cl-dec-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));
 gap:10px}
body.vd-classic .cl-dec{display:flex;gap:10px;background:#FBFCFD;border:1px solid var(--ui-line);
 border-radius:8px;padding:12px 14px}
body.vd-classic .cl-dc-mark{width:26px;height:26px;border-radius:7px;
 background:var(--ui-ok-soft);color:var(--ui-ok-text);display:flex;align-items:center;
 justify-content:center;flex:none}
body.vd-classic .cl-dc-body{flex:1;min-width:0}
body.vd-classic .cl-dc-t{margin:0;font-size:14px;font-weight:600;color:var(--ui-text);line-height:1.6}
body.vd-classic .cl-dc-meta{display:flex;flex-wrap:wrap;gap:5px 14px;margin-top:7px}
body.vd-classic .cl-dm{display:inline-flex;align-items:center;gap:5px;font-size:12px;
 color:var(--ui-text-2)}
body.vd-classic .cl-dl{color:var(--ui-text-3)}
body.vd-classic .cl-todo-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(272px,1fr));
 gap:10px}
body.vd-classic .cl-todo{background:#FBFCFD;border:1px solid var(--ui-line);border-radius:8px;
 padding:11px 14px;position:relative}
body.vd-classic .cl-pri{position:absolute;right:12px;top:11px;font-size:11px;font-weight:800;
 border-radius:20px;padding:2px 9px}
body.vd-classic .cl-pri.p-高{background:var(--ui-danger-soft);color:var(--ui-danger-text)}
body.vd-classic .cl-pri.p-中{background:var(--ui-warn-soft);color:var(--ui-warn-text)}
body.vd-classic .cl-pri.p-低{background:var(--ui-surface-2);color:var(--ui-text-2)}
body.vd-classic .cl-tt{margin:0;padding-right:52px;font-size:13.5px;font-weight:600;
 color:var(--ui-text);line-height:1.58}
body.vd-classic .cl-tm-row{display:flex;flex-wrap:wrap;gap:5px 14px;margin-top:7px}
body.vd-classic .cl-tm{display:inline-flex;align-items:center;gap:5px;font-size:12px;
 color:var(--ui-text-3)}
body.vd-classic .cl-timeline{list-style:none;margin:0;padding:0 0 0 26px;position:relative}
body.vd-classic .cl-timeline:before{content:"";position:absolute;left:6px;top:10px;bottom:10px;
 width:2px;background:var(--ui-accent-line)}
body.vd-classic .cl-tl-i{position:relative;padding:0 0 16px}
body.vd-classic .cl-tl-i:last-child{padding-bottom:0}
body.vd-classic .cl-tl-dot{position:absolute;left:-25px;top:4px;width:11px;height:11px;
 border-radius:50%;background:#FFFFFF;border:3px solid var(--ui-accent)}
body.vd-classic .cl-tl-when{font-size:12.5px;font-weight:800;color:var(--ui-accent-text);
 margin-bottom:2px}
body.vd-classic .cl-tl-what{display:flex;flex-wrap:wrap;align-items:baseline;gap:8px}
body.vd-classic .cl-tl-ms{font-size:14px;color:var(--ui-text);font-weight:600;line-height:1.55}
body.vd-classic .cl-tl-meta{display:flex;flex-wrap:wrap;gap:5px 14px;margin-top:4px;width:100%}
body.vd-classic .cl-risk{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:8px}
body.vd-classic .cl-rk-i{display:flex;gap:10px;background:#FBFCFD;border:1px solid var(--ui-line);
 border-left:3px solid var(--ui-text-3);border-radius:6px;padding:11px 13px}
body.vd-classic .cl-rk-i.lv-高{border-left-color:var(--ui-danger)}
body.vd-classic .cl-rk-i.lv-中{border-left-color:var(--ui-warn)}
body.vd-classic .cl-rk-i.lv-低{border-left-color:var(--ui-ok)}
body.vd-classic .cl-rk-ic{width:24px;height:24px;border-radius:6px;background:var(--ui-surface-2);
 color:var(--ui-text-3);display:flex;align-items:center;justify-content:center;flex:none}
body.vd-classic .cl-rk-i.lv-高 .cl-rk-ic{background:var(--ui-danger-soft);color:var(--ui-danger-text)}
body.vd-classic .cl-rk-i.lv-中 .cl-rk-ic{background:var(--ui-warn-soft);color:var(--ui-warn-text)}
body.vd-classic .cl-rk-i.lv-低 .cl-rk-ic{background:var(--ui-ok-soft);color:var(--ui-ok-text)}
body.vd-classic .cl-rk-b{flex:1;min-width:0}
body.vd-classic .cl-rk-t{margin:0;font-size:13.5px;color:var(--ui-text);line-height:1.58}
body.vd-classic .cl-rk-m{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-top:6px}
body.vd-classic .cl-rv{font-size:11px;font-weight:800;border-radius:20px;padding:1px 9px}
body.vd-classic .cl-rv.lv-高{background:var(--ui-danger-soft);color:var(--ui-danger-text)}
body.vd-classic .cl-rv.lv-中{background:var(--ui-warn-soft);color:var(--ui-warn-text)}
body.vd-classic .cl-rv.lv-低{background:var(--ui-ok-soft);color:var(--ui-ok-text)}
body.vd-classic .cl-ro{display:inline-flex;align-items:center;gap:5px;font-size:12px;
 color:var(--ui-text-3)}
body.vd-classic .cl-cmp{display:flex;flex-direction:column;gap:12px}
body.vd-classic .cl-matrix{display:grid;grid-template-columns:1fr 1fr;gap:12px}
body.vd-classic .cl-side{background:#FBFCFD;border:1px solid var(--ui-line);border-radius:8px;
 padding:13px 15px}
body.vd-classic .cl-side.s-a{border-top:3px solid var(--ui-accent)}
body.vd-classic .cl-side.s-b{border-top:3px solid var(--ui-accent-2)}
body.vd-classic .cl-s-tag{font-size:11px;font-weight:800;letter-spacing:1.4px;
 color:var(--ui-text-3);margin-bottom:5px}
body.vd-classic .cl-side.s-a .cl-s-tag{color:var(--ui-accent-text)}
body.vd-classic .cl-side.s-b .cl-s-tag{color:var(--ui-accent-2-text)}
body.vd-classic .cl-s-name{font-size:14px;font-weight:800;color:var(--ui-text);margin-bottom:9px}
body.vd-classic .cl-s-list{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:6px}
body.vd-classic .cl-s-list li{position:relative;padding-left:15px;font-size:13px;
 color:var(--ui-text-2);line-height:1.55}
body.vd-classic .cl-s-list li:before{content:"";position:absolute;left:2px;top:8px;width:5px;
 height:5px;border-radius:2px;background:var(--ui-accent);transform:rotate(45deg)}
body.vd-classic .cl-side.s-b .cl-s-list li:before{background:var(--ui-accent-2)}
body.vd-classic .cl-qa{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:10px}
body.vd-classic .cl-qa-i{background:#FBFCFD;border:1px solid var(--ui-line);border-radius:8px;
 padding:12px 15px}
body.vd-classic .cl-qa-row{display:flex;gap:10px}
body.vd-classic .cl-qa-row.cl-a{margin-top:10px;padding-top:10px;
 border-top:1px dashed var(--ui-line)}
body.vd-classic .cl-q-tag{width:22px;height:22px;border-radius:6px;background:var(--ui-accent-soft);
 color:var(--ui-accent-text);font-size:12px;font-weight:800;display:flex;align-items:center;
 justify-content:center;flex:none}
body.vd-classic .cl-qa-row.cl-a .cl-q-tag{background:var(--ui-ok-soft);color:var(--ui-ok-text)}
body.vd-classic .cl-q-b{flex:1;min-width:0}
body.vd-classic .cl-q-t{margin:0;font-size:13.5px;color:var(--ui-text);line-height:1.6}
body.vd-classic .cl-qa-row.cl-a .cl-q-t{color:var(--ui-text-2)}
body.vd-classic .cl-q-who{display:inline-block;margin-top:5px;font-size:12px;font-weight:700;
 color:var(--ui-text-3)}
body.vd-classic .cl-quotes{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));
 gap:10px}
body.vd-classic .cl-quote{margin:0;background:#FBFCFD;border:1px solid var(--ui-line);
 border-left:3px solid var(--ui-accent);border-radius:4px 8px 8px 4px;padding:13px 16px}
body.vd-classic .cl-quote p{margin:0;font-size:14px;color:var(--ui-text);line-height:1.66;
 font-weight:500}
body.vd-classic .cl-quote cite{display:block;margin-top:7px;font-style:normal;font-size:12px;
 color:var(--ui-text-3);font-weight:600}
body.vd-classic .cl-agenda{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:8px}
body.vd-classic .cl-ag-i{display:flex;gap:10px;align-items:flex-start}
body.vd-classic .cl-ag-n{width:7px;height:7px;border-radius:2px;background:var(--ui-accent);
 transform:rotate(45deg);margin-top:8px;flex:none}
body.vd-classic .cl-ag-b{flex:1;min-width:0;display:flex;flex-wrap:wrap;align-items:baseline;
 gap:8px}
body.vd-classic .cl-ag-t{font-size:13.5px;font-weight:700;color:var(--ui-text)}
body.vd-classic .cl-ag-r{font-size:13px;color:var(--ui-text-2)}
body.vd-classic .cl-ag-o{display:inline-flex;align-items:center;gap:5px;font-size:12px;
 color:var(--ui-text-3)}
body.vd-classic .cl-people{list-style:none;margin:0;padding:0;display:grid;
 grid-template-columns:repeat(auto-fill,minmax(216px,1fr));gap:8px}
body.vd-classic .cl-pp-i{display:flex;align-items:center;gap:9px;background:#FBFCFD;
 border:1px solid var(--ui-line);border-radius:8px;padding:9px 12px;min-width:0}
body.vd-classic .cl-pp-av{width:28px;height:28px;border-radius:7px;background:var(--ui-accent-soft);
 color:var(--ui-accent-text);font-size:13px;font-weight:800;display:flex;align-items:center;
 justify-content:center;flex:none}
body.vd-classic .cl-pp-nm{font-size:13.5px;font-weight:700;color:var(--ui-text);white-space:nowrap;
 overflow:hidden;text-overflow:ellipsis}
body.vd-classic .cl-pp-r{font-size:12px;color:var(--ui-text-3);white-space:nowrap;overflow:hidden;
 text-overflow:ellipsis}
body.vd-classic .cl-pp-s{margin-left:auto;font-size:11px;font-weight:800;border-radius:20px;
 padding:1px 8px;background:var(--ui-surface-2);color:var(--ui-text-2);white-space:nowrap;flex:none}
body.vd-classic .cl-matrix-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));
 gap:10px}
body.vd-classic .cl-mx-c{background:#FBFCFD;border:1px solid var(--ui-line);border-radius:8px;
 padding:12px 13px}
body.vd-classic .cl-mx-q{font-size:12.5px;font-weight:800;color:var(--ui-text);margin-bottom:8px}
body.vd-classic .cl-mx-list{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:5px}
body.vd-classic .cl-mx-list li{font-size:12.5px;color:var(--ui-text-2);line-height:1.5;
 padding-left:12px;position:relative}
body.vd-classic .cl-mx-list li:before{content:"";position:absolute;left:1px;top:7px;width:4px;
 height:4px;border-radius:50%;background:var(--ui-accent)}
body.vd-classic .cl-flow{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:8px}
body.vd-classic .cl-fc-n{display:flex;align-items:center;gap:8px;background:#FBFCFD;
 border:1px solid var(--ui-line);border-radius:8px;padding:9px 13px;flex:1 1 150px;min-width:0}
body.vd-classic .cl-fc-i{width:21px;height:21px;border-radius:6px;background:var(--ui-accent);
 color:#FFFFFF;font-size:11.5px;font-weight:800;display:flex;align-items:center;
 justify-content:center;flex:none}
body.vd-classic .cl-fc-t{font-size:13px;font-weight:600;color:var(--ui-text);line-height:1.45}
body.vd-classic .cl-steps{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:7px}
body.vd-classic .cl-steps li{display:flex;align-items:flex-start;gap:10px;background:#FBFCFD;
 border:1px solid var(--ui-line);border-radius:8px;padding:10px 13px}
body.vd-classic .cl-sp-i{width:22px;height:22px;border-radius:6px;background:var(--ui-accent-soft);
 color:var(--ui-accent-text);font-size:12px;font-weight:800;display:flex;align-items:center;
 justify-content:center;flex:none}
body.vd-classic .cl-sp-t{font-size:13.5px;color:var(--ui-text);line-height:1.55}
body.vd-classic .cl-groups{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));
 gap:10px}
body.vd-classic .cl-gp-c{background:#FBFCFD;border:1px solid var(--ui-line);border-radius:8px;
 padding:12px 14px}
body.vd-classic .cl-gp-n{font-size:13px;font-weight:800;color:var(--ui-text);margin-bottom:8px}
body.vd-classic .cl-gp-l{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:6px}
body.vd-classic .cl-gp-l li{font-size:12.5px;color:var(--ui-text-2);line-height:1.55;
 padding-left:14px;position:relative}
body.vd-classic .cl-gp-l li:before{content:"";position:absolute;left:2px;top:7px;width:4px;
 height:4px;border-radius:50%;background:var(--ui-accent)}
body.vd-classic .cl-tables{display:flex;flex-direction:column;gap:10px;overflow-x:auto}
body.vd-classic .cl-table{width:100%;border-collapse:collapse;font-size:13px}
body.vd-classic .cl-table th{text-align:left;font-size:12px;font-weight:800;color:var(--ui-text-2);
 padding:8px 12px;border-bottom:2px solid var(--ui-line);white-space:nowrap}
body.vd-classic .cl-table td{padding:9px 12px;color:var(--ui-text-2);border-bottom:1px solid var(--ui-line);
 line-height:1.5;vertical-align:top}
body.vd-classic .cl-table tr:last-child td{border-bottom:none}
body.vd-classic .cl-points{display:grid;grid-template-columns:repeat(auto-fill,minmax(238px,1fr));
 gap:8px}
body.vd-classic .cl-pt-i{background:var(--ui-accent-soft);border-radius:7px;padding:9px 13px;
 font-size:13.5px;color:var(--ui-text);line-height:1.55}
body.vd-classic .cl-mods{display:grid;grid-template-columns:repeat(auto-fit,minmax(310px,1fr));
 gap:12px}
body.vd-classic .cl-mod{border:1px solid var(--ui-line);border-left:3px solid var(--ui-accent);
 border-radius:0 8px 8px 0;padding:13px 16px;background:#FBFCFD}
body.vd-classic .cl-mod-h{font-size:14px;font-weight:800;color:var(--ui-text);margin-bottom:9px;
 padding-bottom:8px;border-bottom:1px dashed var(--ui-line)}
body.vd-classic .cl-mod-l{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:6px}
body.vd-classic .cl-mod-l li{font-size:13px;color:var(--ui-text-2);line-height:1.55;
 padding-left:14px;position:relative}
body.vd-classic .cl-mod-l li:before{content:"";position:absolute;left:2px;top:7px;width:5px;
 height:5px;border-radius:50%;background:var(--ui-accent);opacity:.6}
body.vd-classic .cl-charts{display:grid;grid-template-columns:1fr 1fr;gap:12px;align-items:start}
body.vd-classic .cl-charts .chart.wide{grid-column:1 / -1}
body.vd-classic .cl-review .cl-rv-p{margin:0;font-size:14px;color:var(--ui-text-2);line-height:1.72}
body.vd-classic .cl-review .cl-rv-p+.cl-rv-p{margin-top:7px}
body.vd-classic .cl-tags{display:flex;flex-wrap:wrap;gap:7px;margin-bottom:12px}
body.vd-classic .cl-tag{background:#FFFFFF;border:1px solid var(--ui-line);border-radius:20px;
 padding:3px 12px;font-size:12.5px;color:var(--ui-text-2)}
body.vd-classic .cl-tag b{color:var(--ui-accent-text);font-weight:700;margin-right:5px}
body.vd-classic .ft{color:var(--ui-text-3);letter-spacing:.6px;text-align:center;
 padding:18px 0 4px;font-size:12.5px}
@media(max-width:760px){body.vd-classic .cl-charts,
 body.vd-classic .cl-matrix{grid-template-columns:1fr}}
"""



# ---------------------------------------------------------------------------
# 汇报分页：结构化 —— 封面 + 目录 + 主题页
# ---------------------------------------------------------------------------
REPORT_LANG = """
body.vd-report{--ui-accent:#0B5FA8;--ui-accent-text:#0B4F86;--ui-accent-soft:#EEF4FB;
 --ui-accent-line:#C9DCF0;--ui-accent-2:#0E7A6E;--ui-accent-2-text:#0B6558}
body.vd-report .wrap{max-width:1200px}
/* ★ ★ ★ 2026-12-10 修 bug：★ ★ ★
   —— 根因：★ 汇报分页版式（render.py 的 report 路径）用 .page 做「一页一卡」，
   ——      但 .page 的样式**只存在于 style_css.py 里的 REPORT_CSS（★ 已废弃、没被引用 ★）**，
   ——      ★ ★ ★ REPORT_LANG 里根本没有 .page 规则 ★ ★ ★
   ——      ⇒ 页面上 **没有任何内边距和边框**，
   ——      ⇒ 「页」和「抬头」的内容左边界差 1px（边框），★ ★ ★
   ——      ⇒ 而且页与页之间没有卡片感，★ ★ ★ 看着像一坨 ★ ★ ★
   —— 修法：★ ★ ★ 把 .page 的盒子样式补进 REPORT_LANG ★ ★ ★
   —— ★ ★ ★ 顺带把「页内文字」和「抬头文字」对齐到同一条槽位 ★ ★ ★ */
body.vd-report .page{background:#FFFFFF;border:1px solid var(--ui-line);border-radius:14px;
 padding:26px 28px 24px;margin:0 auto 16px;position:relative;overflow:hidden}
body.vd-report .page:after{content:"";position:absolute;left:0;top:0;width:100%;height:4px;
 background:var(--ui-accent);opacity:.85}
body.vd-report .page-hd{display:flex;align-items:flex-end;gap:12px;margin-bottom:16px;
 padding-bottom:12px;border-bottom:1px solid var(--ui-line)}
body.vd-report .page-hd .pn{font-size:12px;font-weight:800;color:#fff;background:var(--ui-accent);
 border-radius:6px;padding:3px 10px;letter-spacing:.5px;flex:none}
body.vd-report .page-hd h2{margin:0;font-size:20px;font-weight:800;color:var(--ui-text);letter-spacing:.2px}
body.vd-report .page-hd .sub{margin-left:auto;font-size:12px;color:var(--ui-text-3);text-align:right;
 max-width:44%;line-height:1.5}
body.vd-report .page-bd{display:grid;grid-template-columns:1.15fr .85fr;gap:18px;align-items:start}
body.vd-report .page-bd.one{grid-template-columns:1fr}
body.vd-report .page-ft{margin-top:14px;padding-top:9px;border-top:1px dashed var(--ui-line);
 font-size:11.5px;color:var(--ui-text-3)}
body.vd-report .hd{background:#FFFFFF;border:1px solid var(--ui-line);border-radius:12px;
 padding:22px 30px 20px;border-top:5px solid var(--ui-accent);border-bottom:1px solid var(--ui-line)}
body.vd-report .hd .hd-top{gap:9px}
body.vd-report .hd .kicker{color:var(--ui-accent-text)}
body.vd-report .hd h1{color:var(--ui-text)}
body.vd-report .hd .metabar span{background:var(--ui-surface-2);border:1px solid var(--ui-line);
 color:var(--ui-text-2);border-radius:5px}
body.vd-report .rp-toc{list-style:none;margin:0;padding:0;display:grid;
 grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:8px}
body.vd-report .rp-toc-i{display:flex;align-items:center;gap:11px;padding:10px 14px;
 border:1px solid var(--ui-line);border-radius:7px;background:#FFFFFF}
body.vd-report .rp-toc-n{font-size:12px;font-weight:800;color:var(--ui-accent-text);
 font-variant-numeric:tabular-nums;flex:none}
body.vd-report .rp-toc-t{font-size:13.5px;font-weight:600;color:var(--ui-text);line-height:1.45}
body.vd-report .rp-blk .rp-head{display:flex;align-items:center;gap:9px;margin-bottom:12px;
 padding-bottom:9px;border-bottom:2px solid var(--ui-line)}
body.vd-report .rp-blk .rp-no{width:23px;height:23px;border-radius:5px;background:var(--ui-accent);
 color:#FFFFFF;font-size:12px;font-weight:800;display:flex;align-items:center;
 justify-content:center;flex:none}
body.vd-report .rp-blk .rp-tit{font-size:14.5px;font-weight:800;color:var(--ui-text);margin:0}
body.vd-report .rp-blk .rp-cnt{margin-left:auto;font-size:12px;font-weight:700;color:var(--ui-text-3)}
body.vd-report .rp-kpi-row{display:grid;grid-template-columns:repeat(4,1fr);gap:1px;
 background:var(--ui-line);border:1px solid var(--ui-line);border-radius:8px;overflow:hidden;
 margin-bottom:12px}
body.vd-report .rp-kpi{background:#FFFFFF;padding:14px 16px}
body.vd-report .rp-vw{display:flex;align-items:baseline;gap:4px}
body.vd-report .rp-v{font-size:24px;font-weight:800;color:var(--ui-accent-text);
 font-variant-numeric:tabular-nums}
body.vd-report .rp-u{font-size:12px;font-weight:700;color:var(--ui-text-2)}
body.vd-report .rp-k{font-size:12.5px;font-weight:700;color:var(--ui-text-2);margin-top:4px}
body.vd-report .rp-n{font-size:11.5px;color:var(--ui-text-3);margin-top:2px}
body.vd-report .rp-agenda{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:7px}
body.vd-report .rp-ag-i{display:flex;gap:11px;align-items:flex-start;padding:9px 0;
 border-bottom:1px solid var(--ui-line)}
body.vd-report .rp-ag-i:last-child{border-bottom:none}
body.vd-report .rp-ag-n{width:6px;height:6px;border-radius:50%;background:var(--ui-accent);
 margin-top:8px;flex:none}
body.vd-report .rp-ag-b{flex:1;min-width:0;display:flex;flex-wrap:wrap;gap:8px;align-items:baseline}
body.vd-report .rp-ag-t{font-size:13.5px;font-weight:700;color:var(--ui-text)}
body.vd-report .rp-ag-r{font-size:13px;color:var(--ui-text-2)}
body.vd-report .rp-ag-o{display:inline-flex;align-items:center;gap:4px;font-size:12px;
 color:var(--ui-text-3)}
body.vd-report .rp-dec-grid{display:flex;flex-direction:column;gap:8px}
body.vd-report .rp-dec{display:flex;gap:10px;padding:11px 13px;border:1px solid var(--ui-line);
 border-radius:7px;background:#FFFFFF}
body.vd-report .rp-dc-mark{width:24px;height:24px;border-radius:5px;background:var(--ui-ok-soft);
 color:var(--ui-ok-text);display:flex;align-items:center;justify-content:center;flex:none}
body.vd-report .rp-dc-body{flex:1;min-width:0}
body.vd-report .rp-dc-t{margin:0;font-size:13.5px;font-weight:600;color:var(--ui-text);line-height:1.6}
body.vd-report .rp-dc-meta{display:flex;flex-wrap:wrap;gap:5px 14px;margin-top:6px}
body.vd-report .rp-dm{display:inline-flex;align-items:center;gap:5px;font-size:12px;
 color:var(--ui-text-2)}
body.vd-report .rp-dl{color:var(--ui-text-3)}
body.vd-report .rp-todo-grid{display:grid;grid-template-columns:repeat(2,1fr);gap:1px;
 background:var(--ui-line);border:1px solid var(--ui-line);border-radius:7px;overflow:hidden}
body.vd-report .rp-todo{background:#FFFFFF;padding:12px 14px;position:relative}
body.vd-report .rp-pri{position:absolute;right:12px;top:11px;font-size:11px;font-weight:800;
 border-radius:20px;padding:1px 9px}
body.vd-report .rp-pri.p-高{background:var(--ui-danger-soft);color:var(--ui-danger-text)}
body.vd-report .rp-pri.p-中{background:var(--ui-warn-soft);color:var(--ui-warn-text)}
body.vd-report .rp-pri.p-低{background:var(--ui-surface-2);color:var(--ui-text-2)}
body.vd-report .rp-tt{margin:0;padding-right:50px;font-size:13px;font-weight:600;color:var(--ui-text);
 line-height:1.55}
body.vd-report .rp-tm-row{display:flex;flex-wrap:wrap;gap:4px 12px;margin-top:6px}
body.vd-report .rp-tm{display:inline-flex;align-items:center;gap:4px;font-size:12px;
 color:var(--ui-text-3)}
body.vd-report .rp-timeline{list-style:none;margin:0;padding:0;display:grid;
 grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px}
body.vd-report .rp-tl-i{position:relative;padding-top:16px}
body.vd-report .rp-tl-i:before{content:"";position:absolute;left:0;right:0;top:5px;height:2px;
 background:var(--ui-line)}
body.vd-report .rp-tl-dot{position:absolute;left:0;top:0;width:11px;height:11px;border-radius:50%;
 background:#FFFFFF;border:3px solid var(--ui-accent)}
body.vd-report .rp-tl-when{font-size:12.5px;font-weight:800;color:var(--ui-accent-text);margin-bottom:3px}
body.vd-report .rp-tl-what{display:flex;flex-wrap:wrap;gap:6px;align-items:baseline}
body.vd-report .rp-tl-ms{font-size:13px;color:var(--ui-text);font-weight:600;line-height:1.5}
body.vd-report .rp-tl-meta{display:flex;flex-wrap:wrap;gap:4px 12px;margin-top:4px;width:100%}
body.vd-report .rp-risk{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:7px}
body.vd-report .rp-rk-i{display:flex;gap:10px;padding:10px 12px;border:1px solid var(--ui-line);
 border-left:3px solid var(--ui-text-3);border-radius:6px;background:#FFFFFF}
body.vd-report .rp-rk-i.lv-高{border-left-color:var(--ui-danger)}
body.vd-report .rp-rk-i.lv-中{border-left-color:var(--ui-warn)}
body.vd-report .rp-rk-i.lv-低{border-left-color:var(--ui-ok)}
body.vd-report .rp-rk-ic{width:22px;height:22px;border-radius:5px;background:var(--ui-surface-2);
 color:var(--ui-text-3);display:flex;align-items:center;justify-content:center;flex:none}
body.vd-report .rp-rk-i.lv-高 .rp-rk-ic{background:var(--ui-danger-soft);color:var(--ui-danger-text)}
body.vd-report .rp-rk-i.lv-中 .rp-rk-ic{background:var(--ui-warn-soft);color:var(--ui-warn-text)}
body.vd-report .rp-rk-b{flex:1;min-width:0}
body.vd-report .rp-rk-t{margin:0;font-size:13px;color:var(--ui-text);line-height:1.55}
body.vd-report .rp-rk-m{display:flex;flex-wrap:wrap;gap:8px;margin-top:5px;align-items:center}
body.vd-report .rp-rv{font-size:11px;font-weight:800;border-radius:20px;padding:1px 8px}
body.vd-report .rp-rv.lv-高{background:var(--ui-danger-soft);color:var(--ui-danger-text)}
body.vd-report .rp-rv.lv-中{background:var(--ui-warn-soft);color:var(--ui-warn-text)}
body.vd-report .rp-rv.lv-低{background:var(--ui-ok-soft);color:var(--ui-ok-text)}
body.vd-report .rp-ro{display:inline-flex;align-items:center;gap:4px;font-size:12px;
 color:var(--ui-text-3)}
body.vd-report .rp-cmp{display:flex;flex-direction:column;gap:10px}
body.vd-report .rp-matrix{display:grid;grid-template-columns:1fr 1fr;gap:10px}
body.vd-report .rp-side{border:1px solid var(--ui-line);border-radius:7px;padding:12px 14px;
 background:#FFFFFF}
body.vd-report .rp-side.s-a{border-top:3px solid var(--ui-accent)}
body.vd-report .rp-side.s-b{border-top:3px solid var(--ui-accent-2)}
body.vd-report .rp-s-tag{font-size:11px;font-weight:800;letter-spacing:1.3px;color:var(--ui-text-3);
 margin-bottom:4px}
body.vd-report .rp-side.s-a .rp-s-tag{color:var(--ui-accent-text)}
body.vd-report .rp-side.s-b .rp-s-tag{color:var(--ui-accent-2-text)}
body.vd-report .rp-s-name{font-size:13.5px;font-weight:800;color:var(--ui-text);margin-bottom:8px}
body.vd-report .rp-s-list{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:5px}
body.vd-report .rp-s-list li{font-size:12.5px;color:var(--ui-text-2);line-height:1.5;
 padding-left:14px;position:relative}
body.vd-report .rp-s-list li:before{content:"";position:absolute;left:2px;top:7px;width:5px;
 height:5px;border-radius:50%;background:var(--ui-accent)}
body.vd-report .rp-side.s-b .rp-s-list li:before{background:var(--ui-accent-2)}
body.vd-report .rp-flow{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:7px}
body.vd-report .rp-fc-n{display:flex;align-items:center;gap:7px;padding:8px 12px;
 border:1px solid var(--ui-line);border-radius:6px;background:#FFFFFF;flex:1 1 140px;min-width:0}
body.vd-report .rp-fc-i{width:20px;height:20px;border-radius:5px;background:var(--ui-accent);
 color:#FFFFFF;font-size:11px;font-weight:800;display:flex;align-items:center;justify-content:center;
 flex:none}
body.vd-report .rp-fc-t{font-size:12.5px;font-weight:600;color:var(--ui-text);line-height:1.45}
body.vd-report .rp-steps{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:6px}
body.vd-report .rp-steps li{display:flex;gap:9px;align-items:flex-start;padding:9px 12px;
 border:1px solid var(--ui-line);border-radius:6px;background:#FFFFFF}
body.vd-report .rp-sp-i{width:21px;height:21px;border-radius:5px;background:var(--ui-accent-soft);
 color:var(--ui-accent-text);font-size:12px;font-weight:800;display:flex;align-items:center;
 justify-content:center;flex:none}
body.vd-report .rp-sp-t{font-size:13px;color:var(--ui-text);line-height:1.55}
body.vd-report .rp-qa{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:8px}
body.vd-report .rp-qa-i{padding:11px 13px;border:1px solid var(--ui-line);border-radius:7px;
 background:#FFFFFF}
body.vd-report .rp-qa-row{display:flex;gap:9px}
body.vd-report .rp-qa-row.rp-a{margin-top:9px;padding-top:9px;border-top:1px dashed var(--ui-line)}
body.vd-report .rp-q-tag{width:21px;height:21px;border-radius:5px;background:var(--ui-accent-soft);
 color:var(--ui-accent-text);font-size:11.5px;font-weight:800;display:flex;align-items:center;
 justify-content:center;flex:none}
body.vd-report .rp-qa-row.rp-a .rp-q-tag{background:var(--ui-ok-soft);color:var(--ui-ok-text)}
body.vd-report .rp-q-b{flex:1;min-width:0}
body.vd-report .rp-q-t{margin:0;font-size:13px;color:var(--ui-text);line-height:1.55}
body.vd-report .rp-q-who{display:inline-block;margin-top:4px;font-size:11.5px;font-weight:700;
 color:var(--ui-text-3)}
body.vd-report .rp-groups{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));
 gap:9px}
body.vd-report .rp-gp-c{padding:11px 13px;border:1px solid var(--ui-line);border-radius:7px;
 background:#FFFFFF}
body.vd-report .rp-gp-n{font-size:12.5px;font-weight:800;color:var(--ui-text);margin-bottom:7px}
body.vd-report .rp-gp-l{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:5px}
body.vd-report .rp-gp-l li{font-size:12.5px;color:var(--ui-text-2);line-height:1.5;padding-left:13px;
 position:relative}
body.vd-report .rp-gp-l li:before{content:"";position:absolute;left:2px;top:7px;width:4px;height:4px;
 border-radius:50%;background:var(--ui-accent)}
body.vd-report .rp-tables{display:flex;flex-direction:column;gap:9px;overflow-x:auto}
body.vd-report .rp-table{width:100%;border-collapse:collapse;font-size:12.5px}
body.vd-report .rp-table th{text-align:left;font-size:11.5px;font-weight:800;color:var(--ui-text-2);
 padding:7px 11px;border-bottom:2px solid var(--ui-line);white-space:nowrap}
body.vd-report .rp-table td{padding:8px 11px;color:var(--ui-text-2);border-bottom:1px solid var(--ui-line);
 line-height:1.45;vertical-align:top}
body.vd-report .rp-table tr:last-child td{border-bottom:none}
body.vd-report .rp-matrix-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));
 gap:9px}
body.vd-report .rp-mx-c{padding:11px 12px;border:1px solid var(--ui-line);border-radius:7px;
 background:#FFFFFF}
body.vd-report .rp-mx-q{font-size:12px;font-weight:800;color:var(--ui-text);margin-bottom:7px}
body.vd-report .rp-mx-list{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:4px}
body.vd-report .rp-mx-list li{font-size:12px;color:var(--ui-text-2);line-height:1.45;padding-left:11px;
 position:relative}
body.vd-report .rp-mx-list li:before{content:"";position:absolute;left:1px;top:7px;width:4px;height:4px;
 border-radius:50%;background:var(--ui-accent)}
body.vd-report .rp-people{list-style:none;margin:0;padding:0;display:grid;
 grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:7px}
body.vd-report .rp-pp-i{display:flex;align-items:center;gap:8px;padding:8px 11px;
 border:1px solid var(--ui-line);border-radius:6px;background:#FFFFFF;min-width:0}
body.vd-report .rp-pp-av{width:26px;height:26px;border-radius:6px;background:var(--ui-accent-soft);
 color:var(--ui-accent-text);font-size:12px;font-weight:800;display:flex;align-items:center;
 justify-content:center;flex:none}
body.vd-report .rp-pp-nm{font-size:13px;font-weight:700;color:var(--ui-text);white-space:nowrap;
 overflow:hidden;text-overflow:ellipsis}
body.vd-report .rp-pp-r{font-size:11.5px;color:var(--ui-text-3);white-space:nowrap;overflow:hidden;
 text-overflow:ellipsis}
body.vd-report .rp-pp-s{margin-left:auto;font-size:11px;font-weight:800;border-radius:20px;
 padding:1px 8px;background:var(--ui-surface-2);color:var(--ui-text-2);white-space:nowrap;flex:none}
body.vd-report .rp-review .rp-rv-p{margin:0;font-size:13.5px;color:var(--ui-text-2);line-height:1.7}
body.vd-report .rp-review .rp-rv-p+.rp-rv-p{margin-top:6px}
body.vd-report .rp-quotes{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));
 gap:9px}
body.vd-report .rp-quote{margin:0;padding:12px 15px;border:1px solid var(--ui-line);
 border-left:3px solid var(--ui-accent);border-radius:4px 7px 7px 4px;background:#FFFFFF}
body.vd-report .rp-quote p{margin:0;font-size:13.5px;color:var(--ui-text);line-height:1.62}
body.vd-report .rp-quote cite{display:block;margin-top:6px;font-style:normal;font-size:11.5px;
 color:var(--ui-text-3);font-weight:600}
body.vd-report .rp-callout .rp-co-i{background:var(--ui-accent-soft);border:1px solid var(--ui-accent-line);
 border-radius:7px;padding:10px 13px;font-size:13px;color:var(--ui-text);line-height:1.6}
body.vd-report .rp-callout{display:flex;flex-direction:column;gap:6px}
body.vd-report .ft{color:var(--ui-text-3);text-align:center;padding:18px 0 4px;font-size:12.5px}
@media(max-width:760px){body.vd-report .rp-kpi-row,body.vd-report .rp-todo-grid{
 grid-template-columns:1fr 1fr}body.vd-report .rp-matrix{grid-template-columns:1fr}}
"""

# ---------------------------------------------------------------------------
# 数据洞察：数据感 —— 仪表 + 并排矩阵 + 图表优先
# ---------------------------------------------------------------------------
ANALYSIS_LANG = """
body.vd-analysis{--ui-accent:#0F6E8C;--ui-accent-text:#0A5670;--ui-accent-soft:#EAF4F8;
 --ui-accent-line:#C2DEE9;--ui-accent-2:#8A4A9E;--ui-accent-2-text:#6C387E;
 --ui-accent-2-soft:#F5EDF8;--ui-accent-2-line:#DCC8E6}
body.vd-analysis .wrap{max-width:1240px}
body.vd-analysis .hd{background:#0A5670;border-radius:0;border-bottom:3px solid #0F6E8C;
 padding:18px 28px 16px}
body.vd-analysis .hd .hd-top{gap:9px}
body.vd-analysis .hd .kicker{color:#A8D4E4}
body.vd-analysis .hd h1{color:#FFFFFF}
body.vd-analysis .hd .metabar span{background:rgba(255,255,255,.13);
 border:1px solid rgba(255,255,255,.22);color:#DCEDF4}
body.vd-analysis .an-kpi-row{display:grid;grid-template-columns:repeat(auto-fit,minmax(172px,1fr));
 gap:1px;background:var(--ui-line);border:1px solid var(--ui-line);border-radius:9px;
 overflow:hidden;margin-bottom:14px}
body.vd-analysis .an-kpi{background:#FFFFFF;padding:13px 16px 12px;position:relative;
 display:flex;flex-direction:column}
body.vd-analysis .an-idx{font-size:10.5px;font-weight:800;color:var(--ui-text-4);
 font-variant-numeric:tabular-nums;letter-spacing:.5px;margin-bottom:4px}
body.vd-analysis .an-vw{display:flex;align-items:baseline;gap:4px;flex-wrap:wrap}
body.vd-analysis .an-v{font-size:30px;font-weight:800;color:var(--ui-accent-text);line-height:1.06;
 letter-spacing:-1px;font-variant-numeric:tabular-nums}
body.vd-analysis .an-u{font-size:12.5px;font-weight:700;color:var(--ui-text-2)}
body.vd-analysis .an-k{font-size:12px;font-weight:700;color:var(--ui-text-2);margin-top:5px}
body.vd-analysis .an-n{font-size:11.5px;color:var(--ui-text-3);margin-top:2px}
body.vd-analysis .an-charts{display:grid;grid-template-columns:1fr 1fr;gap:12px;align-items:start;
 margin-bottom:14px}
body.vd-analysis .an-charts .chart.wide{grid-column:1 / -1}
body.vd-analysis .an-blk{background:#FFFFFF;border:1px solid var(--ui-line);border-radius:9px;
 padding:15px 18px;margin-bottom:12px}
body.vd-analysis .an-head{display:flex;align-items:center;gap:9px;margin-bottom:12px;
 padding-bottom:9px;border-bottom:1px solid var(--ui-line)}
body.vd-analysis .an-head .an-no{font-size:11px;font-weight:800;color:var(--ui-text-4);
 font-variant-numeric:tabular-nums;letter-spacing:.6px}
body.vd-analysis .an-head .an-tit{font-size:14px;font-weight:800;color:var(--ui-text);margin:0;
 letter-spacing:.2px}
body.vd-analysis .an-head .an-cnt{margin-left:auto;font-size:11.5px;font-weight:700;
 color:var(--ui-text-3)}
body.vd-analysis .an-cmp{display:flex;flex-direction:column;gap:10px}
body.vd-analysis .an-matrix{display:grid;grid-template-columns:1fr 1fr;gap:10px}
body.vd-analysis .an-side{background:#FAFCFD;border:1px solid var(--ui-line);border-radius:8px;
 padding:12px 14px}
body.vd-analysis .an-side.s-a{border-top:3px solid var(--ui-accent)}
body.vd-analysis .an-side.s-b{border-top:3px solid var(--ui-accent-2)}
body.vd-analysis .an-s-tag{font-size:10.5px;font-weight:800;letter-spacing:1.4px;color:var(--ui-text-4);
 margin-bottom:4px}
body.vd-analysis .an-side.s-a .an-s-tag{color:var(--ui-accent-text)}
body.vd-analysis .an-side.s-b .an-s-tag{color:var(--ui-accent-2-text)}
body.vd-analysis .an-s-name{font-size:13.5px;font-weight:800;color:var(--ui-text);margin-bottom:8px;
 line-height:1.42}
body.vd-analysis .an-s-list{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:5px}
body.vd-analysis .an-s-list li{font-size:12.5px;color:var(--ui-text-2);line-height:1.5;
 padding-left:14px;position:relative}
body.vd-analysis .an-s-list li:before{content:"";position:absolute;left:2px;top:7px;width:5px;
 height:5px;border-radius:50%;background:var(--ui-accent)}
body.vd-analysis .an-side.s-b .an-s-list li:before{background:var(--ui-accent-2)}
body.vd-analysis .an-matrix-grid{display:grid;grid-template-columns:repeat(2,1fr);gap:1px;
 background:var(--ui-line);border:1px solid var(--ui-line);border-radius:8px;overflow:hidden}
body.vd-analysis .an-mx-c{background:#FFFFFF;padding:12px 14px}
body.vd-analysis .an-mx-q{font-size:12px;font-weight:800;color:var(--ui-text);margin-bottom:7px;
 display:flex;align-items:center;gap:7px}
body.vd-analysis .an-mx-q:before{content:"";width:4px;height:14px;border-radius:2px;
 background:var(--ui-accent);flex:none}
body.vd-analysis .an-mx-list{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:5px}
body.vd-analysis .an-mx-list li{font-size:12.5px;color:var(--ui-text-2);line-height:1.5;
 padding-left:13px;position:relative}
body.vd-analysis .an-mx-list li:before{content:"";position:absolute;left:2px;top:7px;width:4px;
 height:4px;border-radius:50%;background:var(--ui-text-4)}
body.vd-analysis .an-flow{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:8px}
body.vd-analysis .an-fc-n{display:flex;align-items:center;gap:8px;padding:9px 13px;
 border:1px solid var(--ui-line);border-radius:8px;background:#FAFCFD;flex:1 1 140px;min-width:0}
body.vd-analysis .an-fc-i{width:22px;height:22px;border-radius:6px;background:var(--ui-accent);
 color:#FFFFFF;font-size:11px;font-weight:800;display:flex;align-items:center;justify-content:center;
 flex:none;font-variant-numeric:tabular-nums}
body.vd-analysis .an-fc-t{font-size:12.5px;font-weight:600;color:var(--ui-text);line-height:1.42}
body.vd-analysis .an-timeline{list-style:none;margin:0;padding:0;display:grid;
 grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}
body.vd-analysis .an-tl-i{position:relative;padding-top:15px}
body.vd-analysis .an-tl-i:before{content:"";position:absolute;left:0;right:0;top:4px;height:1px;
 background:var(--ui-line)}
body.vd-analysis .an-tl-dot{position:absolute;left:0;top:0;width:9px;height:9px;border-radius:50%;
 background:var(--ui-accent)}
body.vd-analysis .an-tl-when{font-size:11.5px;font-weight:800;color:var(--ui-accent-text);
 font-variant-numeric:tabular-nums;margin-bottom:3px}
body.vd-analysis .an-tl-what{display:flex;flex-wrap:wrap;gap:6px;align-items:baseline}
body.vd-analysis .an-tl-ms{font-size:12.5px;color:var(--ui-text);font-weight:600;line-height:1.45}
body.vd-analysis .an-tl-meta{display:flex;flex-wrap:wrap;gap:4px 12px;margin-top:3px;width:100%}
body.vd-analysis .an-tm{display:inline-flex;align-items:center;gap:4px;font-size:11.5px;
 color:var(--ui-text-3)}
body.vd-analysis .an-dec-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));
 gap:10px}
body.vd-analysis .an-dec{display:flex;gap:9px;padding:11px 13px;border:1px solid var(--ui-line);
 border-radius:8px;background:#FAFCFD}
body.vd-analysis .an-dc-mark{width:22px;height:22px;border-radius:6px;background:var(--ui-ok-soft);
 color:var(--ui-ok-text);display:flex;align-items:center;justify-content:center;flex:none}
body.vd-analysis .an-dc-body{flex:1;min-width:0}
body.vd-analysis .an-dc-t{margin:0;font-size:13px;font-weight:600;color:var(--ui-text);line-height:1.55}
body.vd-analysis .an-dc-meta{display:flex;flex-wrap:wrap;gap:4px 12px;margin-top:6px}
body.vd-analysis .an-dm{display:inline-flex;align-items:center;gap:4px;font-size:11.5px;
 color:var(--ui-text-2)}
body.vd-analysis .an-dl{color:var(--ui-text-3)}
body.vd-analysis .an-risk{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:7px}
body.vd-analysis .an-rk-i{display:flex;gap:9px;padding:10px 12px;border:1px solid var(--ui-line);
 border-left:3px solid var(--ui-text-4);border-radius:6px;background:#FAFCFD}
body.vd-analysis .an-rk-i.lv-高{border-left-color:var(--ui-danger)}
body.vd-analysis .an-rk-i.lv-中{border-left-color:var(--ui-warn)}
body.vd-analysis .an-rk-i.lv-低{border-left-color:var(--ui-ok)}
body.vd-analysis .an-rk-ic{width:21px;height:21px;border-radius:5px;background:var(--ui-surface-2);
 color:var(--ui-text-3);display:flex;align-items:center;justify-content:center;flex:none}
body.vd-analysis .an-rk-i.lv-高 .an-rk-ic{background:var(--ui-danger-soft);color:var(--ui-danger-text)}
body.vd-analysis .an-rk-i.lv-中 .an-rk-ic{background:var(--ui-warn-soft);color:var(--ui-warn-text)}
body.vd-analysis .an-rk-b{flex:1;min-width:0}
body.vd-analysis .an-rk-t{margin:0;font-size:12.5px;color:var(--ui-text);line-height:1.5}
body.vd-analysis .an-rk-m{display:flex;flex-wrap:wrap;gap:8px;margin-top:5px;align-items:center}
body.vd-analysis .an-rv{font-size:10.5px;font-weight:800;border-radius:20px;padding:1px 8px}
body.vd-analysis .an-rv.lv-高{background:var(--ui-danger-soft);color:var(--ui-danger-text)}
body.vd-analysis .an-rv.lv-中{background:var(--ui-warn-soft);color:var(--ui-warn-text)}
body.vd-analysis .an-rv.lv-低{background:var(--ui-ok-soft);color:var(--ui-ok-text)}
body.vd-analysis .an-ro{display:inline-flex;align-items:center;gap:4px;font-size:11.5px;
 color:var(--ui-text-3)}
body.vd-analysis .an-todo-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));
 gap:9px}
body.vd-analysis .an-todo{padding:11px 13px;border:1px solid var(--ui-line);border-radius:8px;
 background:#FAFCFD;position:relative}
body.vd-analysis .an-pri{position:absolute;right:11px;top:10px;font-size:10.5px;font-weight:800;
 border-radius:20px;padding:1px 8px}
body.vd-analysis .an-pri.p-高{background:var(--ui-danger-soft);color:var(--ui-danger-text)}
body.vd-analysis .an-pri.p-中{background:var(--ui-warn-soft);color:var(--ui-warn-text)}
body.vd-analysis .an-pri.p-低{background:var(--ui-surface-2);color:var(--ui-text-2)}
body.vd-analysis .an-tt{margin:0;padding-right:48px;font-size:12.5px;font-weight:600;color:var(--ui-text);
 line-height:1.5}
body.vd-analysis .an-tm-row{display:flex;flex-wrap:wrap;gap:4px 12px;margin-top:6px}
body.vd-analysis .an-tm{display:inline-flex;align-items:center;gap:4px;font-size:11.5px;
 color:var(--ui-text-3)}
body.vd-analysis .an-people{list-style:none;margin:0;padding:0;display:grid;
 grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:7px}
body.vd-analysis .an-pp-i{display:flex;align-items:center;gap:8px;padding:8px 11px;
 border:1px solid var(--ui-line);border-radius:7px;background:#FAFCFD;min-width:0}
body.vd-analysis .an-pp-av{width:25px;height:25px;border-radius:6px;background:var(--ui-accent-soft);
 color:var(--ui-accent-text);font-size:12px;font-weight:800;display:flex;align-items:center;
 justify-content:center;flex:none}
body.vd-analysis .an-pp-nm{font-size:12.5px;font-weight:700;color:var(--ui-text);white-space:nowrap;
 overflow:hidden;text-overflow:ellipsis}
body.vd-analysis .an-pp-r{font-size:11.5px;color:var(--ui-text-3);white-space:nowrap;overflow:hidden;
 text-overflow:ellipsis}
body.vd-analysis .an-pp-s{margin-left:auto;font-size:10.5px;font-weight:800;border-radius:20px;
 padding:1px 8px;background:var(--ui-surface-2);color:var(--ui-text-2);white-space:nowrap;flex:none}
body.vd-analysis .an-agenda{list-style:none;margin:0;padding:0;display:grid;
 grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:9px}
body.vd-analysis .an-ag-i{display:flex;gap:9px;align-items:flex-start;padding:10px 12px;
 border:1px solid var(--ui-line);border-radius:8px;background:#FAFCFD}
body.vd-analysis .an-ag-n{width:5px;height:5px;border-radius:50%;background:var(--ui-accent);
 margin-top:8px;flex:none}
body.vd-analysis .an-ag-b{flex:1;min-width:0;display:flex;flex-wrap:wrap;gap:6px;align-items:baseline}
body.vd-analysis .an-ag-t{font-size:12.5px;font-weight:700;color:var(--ui-text)}
body.vd-analysis .an-ag-r{font-size:12px;color:var(--ui-text-2)}
body.vd-analysis .an-ag-o{display:inline-flex;align-items:center;gap:4px;font-size:11.5px;
 color:var(--ui-text-3)}
body.vd-analysis .an-qa{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:8px}
body.vd-analysis .an-qa-i{padding:11px 13px;border:1px solid var(--ui-line);border-radius:8px;
 background:#FAFCFD}
body.vd-analysis .an-qa-row{display:flex;gap:9px}
body.vd-analysis .an-qa-row.an-a{margin-top:9px;padding-top:9px;border-top:1px dashed var(--ui-line)}
body.vd-analysis .an-q-tag{width:20px;height:20px;border-radius:5px;background:var(--ui-accent-soft);
 color:var(--ui-accent-text);font-size:11.5px;font-weight:800;display:flex;align-items:center;
 justify-content:center;flex:none}
body.vd-analysis .an-qa-row.an-a .an-q-tag{background:var(--ui-ok-soft);color:var(--ui-ok-text)}
body.vd-analysis .an-q-b{flex:1;min-width:0}
body.vd-analysis .an-q-t{margin:0;font-size:12.5px;color:var(--ui-text);line-height:1.55}
body.vd-analysis .an-q-who{display:inline-block;margin-top:4px;font-size:11.5px;font-weight:700;
 color:var(--ui-text-3)}
body.vd-analysis .an-quotes{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));
 gap:9px}
body.vd-analysis .an-quote{margin:0;padding:12px 14px;border:1px solid var(--ui-line);
 border-left:3px solid var(--ui-accent);border-radius:4px 7px 7px 4px;background:#FAFCFD}
body.vd-analysis .an-quote p{margin:0;font-size:13px;color:var(--ui-text);line-height:1.6}
body.vd-analysis .an-quote cite{display:block;margin-top:6px;font-style:normal;font-size:11.5px;
 color:var(--ui-text-3);font-weight:600}
body.vd-analysis .an-tables{display:flex;flex-direction:column;gap:9px;overflow-x:auto}
body.vd-analysis .an-table{width:100%;border-collapse:collapse;font-size:12.5px}
body.vd-analysis .an-table th{text-align:left;font-size:11.5px;font-weight:800;color:var(--ui-text-2);
 padding:7px 11px;border-bottom:2px solid var(--ui-line);white-space:nowrap}
body.vd-analysis .an-table td{padding:8px 11px;color:var(--ui-text-2);border-bottom:1px solid var(--ui-line);
 line-height:1.45;vertical-align:top}
body.vd-analysis .an-table tr:last-child td{border-bottom:none}
body.vd-analysis .an-review .an-rv-p{margin:0;font-size:13px;color:var(--ui-text-2);line-height:1.68}
body.vd-analysis .an-review .an-rv-p+.an-rv-p{margin-top:6px}
body.vd-analysis .an-steps{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:6px}
body.vd-analysis .an-steps li{display:flex;gap:9px;align-items:flex-start;padding:9px 12px;
 border:1px solid var(--ui-line);border-radius:7px;background:#FAFCFD}
body.vd-analysis .an-sp-i{width:20px;height:20px;border-radius:5px;background:var(--ui-accent-soft);
 color:var(--ui-accent-text);font-size:11.5px;font-weight:800;display:flex;align-items:center;
 justify-content:center;flex:none}
body.vd-analysis .an-sp-t{font-size:12.5px;color:var(--ui-text);line-height:1.5}
body.vd-analysis .an-groups{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));
 gap:9px}
body.vd-analysis .an-gp-c{padding:11px 13px;border:1px solid var(--ui-line);border-radius:8px;
 background:#FAFCFD}
body.vd-analysis .an-gp-n{font-size:12.5px;font-weight:800;color:var(--ui-text);margin-bottom:7px}
body.vd-analysis .an-gp-l{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:5px}
body.vd-analysis .an-gp-l li{font-size:12.5px;color:var(--ui-text-2);line-height:1.5;padding-left:13px;
 position:relative}
body.vd-analysis .an-gp-l li:before{content:"";position:absolute;left:2px;top:7px;width:4px;height:4px;
 border-radius:50%;background:var(--ui-accent)}
body.vd-analysis .ft{color:var(--ui-text-3);text-align:center;padding:18px 0 4px;font-size:12.5px}
@media(max-width:760px){body.vd-analysis .an-charts,
 body.vd-analysis .an-matrix,body.vd-analysis .an-matrix-grid{grid-template-columns:1fr}}
"""



# ---------------------------------------------------------------------------
# 精要摘要：一屏看完 —— 大字号 + 徽章 + 极简清单
# ---------------------------------------------------------------------------
BRIEF_LANG = """
body.vd-brief{--ui-accent:#1F5FA8;--ui-accent-text:#17497F;--ui-accent-soft:#EDF3FA;
 --ui-accent-line:#CADCF0;--ui-accent-2:#8A5A16;--ui-accent-2-text:#6E4811;
 --ui-accent-2-soft:#FBF3E4;--ui-accent-2-line:#E8D6B4}
body.vd-brief .wrap{max-width:940px}
body.vd-brief .hd{background:#FFFFFF;border:1px solid var(--ui-line);border-radius:14px;
 padding:24px 32px 22px;border-left:6px solid var(--ui-accent)}
body.vd-brief .hd .hd-top{gap:10px}
body.vd-brief .hd .kicker{color:var(--ui-accent-text);letter-spacing:3px;font-weight:800}
body.vd-brief .hd h1{color:var(--ui-text);font-size:30px;line-height:1.26;letter-spacing:-.4px}
body.vd-brief .hd .metabar{margin-top:14px}
body.vd-brief .hd .metabar span{background:var(--ui-surface-2);border:1px solid var(--ui-line);
 color:var(--ui-text-2);border-radius:20px;padding:3px 13px;font-size:12.5px}
body.vd-brief .bf-tldr{background:#FFFFFF;border:1px solid var(--ui-line);border-radius:14px;
 padding:22px 26px 20px;margin-bottom:14px}
body.vd-brief .bf-lab{font-size:12px;font-weight:800;letter-spacing:3px;color:var(--ui-accent-text);
 display:block;margin-bottom:11px}
body.vd-brief .bf-q{margin:0 0 12px;font-size:21px;font-weight:700;color:var(--ui-text);
 line-height:1.52;letter-spacing:-.2px}
body.vd-brief .bf-a{margin:0;font-size:15.5px;color:var(--ui-text-2);line-height:1.78}
body.vd-brief .bf-kpi-row{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));
 gap:8px;margin-bottom:14px}
body.vd-brief .bf-kpi{background:#FFFFFF;border:1px solid var(--ui-line);border-radius:12px;
 padding:14px 16px;text-align:center}
body.vd-brief .bf-vw{display:flex;align-items:baseline;gap:3px;justify-content:center}
body.vd-brief .bf-v{font-size:30px;font-weight:800;color:var(--ui-accent-text);line-height:1.05;
 letter-spacing:-1px;font-variant-numeric:tabular-nums}
body.vd-brief .bf-u{font-size:12px;font-weight:700;color:var(--ui-text-2)}
body.vid-brief .bf-k{font-size:12px;font-weight:700;color:var(--ui-text-2);margin-top:6px}
body.vd-brief .bf-k{font-size:12px;font-weight:700;color:var(--ui-text-2);margin-top:6px}
body.vd-brief .bf-blk{background:transparent;border:none;border-top:2px solid var(--ui-line);
 border-radius:0;padding:16px 0 4px;margin-bottom:16px}
body.vd-brief .bf-head{display:flex;align-items:baseline;gap:10px;margin-bottom:12px}
body.vd-brief .bf-head .bf-tit{font-size:16px;font-weight:800;color:var(--ui-text);margin:0;
 letter-spacing:.2px}
body.vd-brief .bf-head .bf-cnt{margin-left:auto;font-size:12px;font-weight:700;color:var(--ui-text-3)}
body.vd-brief .bf-dec-grid{display:flex;flex-direction:column;gap:10px}
body.vd-brief .bf-dec{display:flex;gap:12px;align-items:flex-start;padding:2px 0 0}
body.vd-brief .bf-dc-mark{width:26px;height:26px;border-radius:8px;background:var(--ui-ok-soft);
 color:var(--ui-ok-text);display:flex;align-items:center;justify-content:center;flex:none;
 margin-top:1px}
body.vd-brief .bf-dc-body{flex:1;min-width:0}
body.vd-brief .bf-dc-t{margin:0;font-size:16px;font-weight:600;color:var(--ui-text);line-height:1.62}
body.vd-brief .bf-dc-meta{display:flex;flex-wrap:wrap;gap:6px 14px;margin-top:6px}
body.vd-brief .bf-dm{display:inline-flex;align-items:center;gap:5px;font-size:12.5px;
 color:var(--ui-text-2)}
body.vd-brief .bf-dl{color:var(--ui-text-3)}
body.vd-brief .bf-todo-grid{display:flex;flex-direction:column;gap:0}
body.vd-brief .bf-todo{display:flex;gap:11px;align-items:flex-start;padding:11px 0;
 border-bottom:1px solid var(--ui-line);position:relative}
body.vd-brief .bf-todo:last-child{border-bottom:none}
body.vd-brief .bf-pri{font-size:11px;font-weight:800;border-radius:20px;padding:2px 10px;
 flex:none;margin-top:1px}
body.vd-brief .bf-pri.p-高{background:var(--ui-danger-soft);color:var(--ui-danger-text)}
body.vd-brief .bf-pri.p-中{background:var(--ui-warn-soft);color:var(--ui-warn-text)}
body.vd-brief .bf-pri.p-低{background:var(--ui-surface-2);color:var(--ui-text-2)}
body.vd-brief .bf-tt{margin:0;font-size:14.5px;font-weight:600;color:var(--ui-text);line-height:1.6;
 flex:1;min-width:0}
body.vd-brief .bf-tm-row{display:flex;flex-wrap:wrap;gap:5px 14px;width:100%;margin-top:4px}
body.vd-brief .bf-tm{display:inline-flex;align-items:center;gap:4px;font-size:12px;
 color:var(--ui-text-3)}
body.vd-brief .bf-risk{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:0}
body.vd-brief .bf-rk-i{display:flex;gap:11px;align-items:flex-start;padding:11px 0;
 border-bottom:1px solid var(--ui-line)}
body.vd-brief .bf-rk-i:last-child{border-bottom:none}
body.vd-brief .bf-rk-ic{width:24px;height:24px;border-radius:8px;background:var(--ui-surface-2);
 color:var(--ui-text-3);display:flex;align-items:center;justify-content:center;flex:none;margin-top:1px}
body.vd-brief .bf-rk-i.lv-高 .bf-rk-ic{background:var(--ui-danger-soft);color:var(--ui-danger-text)}
body.vd-brief .bf-rk-i.lv-中 .bf-rk-ic{background:var(--ui-warn-soft);color:var(--ui-warn-text)}
body.vd-brief .bf-rk-i.lv-低 .bf-rk-ic{background:var(--ui-ok-soft);color:var(--ui-ok-text)}
body.vd-brief .bf-rk-b{flex:1;min-width:0}
body.vd-brief .bf-rk-t{margin:0;font-size:14.5px;color:var(--ui-text);line-height:1.6}
body.vd-brief .bf-rk-m{display:flex;flex-wrap:wrap;gap:8px;margin-top:5px;align-items:center}
body.vd-brief .bf-rv{font-size:11px;font-weight:800;border-radius:20px;padding:1px 9px}
body.vd-brief .bf-rv.lv-高{background:var(--ui-danger-soft);color:var(--ui-danger-text)}
body.vd-brief .bf-rv.lv-中{background:var(--ui-warn-soft);color:var(--ui-warn-text)}
body.vd-brief .bf-rv.lv-低{background:var(--ui-ok-soft);color:var(--ui-ok-text)}
body.vd-brief .bf-ro{display:inline-flex;align-items:center;gap:4px;font-size:12px;
 color:var(--ui-text-3)}
body.vd-brief .bf-qa{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:12px}
body.vd-brief .bf-qa-i{border-left:3px solid var(--ui-accent);padding:2px 0 2px 14px}
body.vd-brief .bf-qa-row{display:flex;gap:11px;align-items:flex-start}
body.vd-brief .bf-qa-row.bf-a{margin-top:9px}
body.vd-brief .bf-q-tag{font-size:11px;font-weight:800;letter-spacing:1px;color:var(--ui-accent-text);
 flex:none;margin-top:4px;width:18px}
body.vd-brief .bf-qa-row.bf-a .bf-q-tag{color:var(--ui-ok-text)}
body.vd-brief .bf-q-b{flex:1;min-width:0}
body.vd-brief .bf-q-t{margin:0;font-size:14.5px;color:var(--ui-text);line-height:1.62}
body.vd-brief .bf-qa-row.bf-a .bf-q-t{color:var(--ui-text-2)}
body.vd-brief .bf-q-who{display:inline-block;margin-top:4px;font-size:12px;font-weight:700;
 color:var(--ui-text-3)}
body.vd-brief .bf-agenda{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:0}
body.vd-brief .bf-ag-i{display:flex;gap:11px;align-items:flex-start;padding:10px 0;
 border-bottom:1px solid var(--ui-line)}
body.vd-brief .bf-ag-i:last-child{border-bottom:none}
body.vd-brief .bf-ag-n{width:20px;height:20px;border-radius:6px;background:var(--ui-accent-soft);
 color:var(--ui-accent-text);font-size:11px;font-weight:800;display:flex;align-items:center;
 justify-content:center;flex:none;margin-top:1px}
body.vd-brief .bf-ag-b{flex:1;min-width:0;display:flex;flex-wrap:wrap;gap:6px;align-items:baseline}
body.vd-brief .bf-ag-t{font-size:14.5px;font-weight:700;color:var(--ui-text)}
body.vd-brief .bf-ag-r{font-size:13.5px;color:var(--ui-text-2)}
body.vd-brief .bf-ag-o{display:inline-flex;align-items:center;gap:4px;font-size:12px;
 color:var(--ui-text-3)}
body.vd-brief .bf-points{display:flex;flex-direction:column;gap:0}
body.vd-brief .bf-pt{margin:0;padding:12px 0;font-size:16px;color:var(--ui-text);line-height:1.66;
 border-bottom:1px solid var(--ui-line)}
body.vd-brief .bf-pt:last-child{border-bottom:none}
body.vd-brief .bf-points b{background:var(--ui-accent-soft);color:var(--ui-accent-text);
 padding:0 3px;border-radius:3px;font-weight:800}
body.vd-brief .bf-review .bf-rv-p{margin:0;font-size:15px;color:var(--ui-text-2);line-height:1.78}
body.vd-brief .bf-review .bf-rv-p+.bf-rv-p{margin-top:8px}
body.vd-brief .ft{color:var(--ui-text-3);text-align:center;padding:20px 0 6px;font-size:12.5px;
 letter-spacing:.4px}
"""

# ---------------------------------------------------------------------------
# 极简质感：大留白 + 圆角卡片 + 细微层次
# ---------------------------------------------------------------------------
APPLE_LANG = """
body.vd-apple{--ui-accent:#1D4ED8;--ui-accent-text:#1A45B0;--ui-accent-soft:#EEF2FE;
 --ui-accent-line:#D3DCFA;--ui-accent-2:#0F766E;--ui-accent-2-text:#0C5F59;
 --ui-accent-2-soft:#E8F5F3;--ui-accent-2-line:#C2E0DC;
 --ui-line:#E5E5E7;--ui-line-2:#D2D2D7}
body.vd-apple{background:#FFFFFF}
body.vd-apple .wrap{max-width:1000px}
body.vd-apple .hd{background:#FFFFFF;border:none;padding:52px 24px 40px;text-align:center;
 border-radius:0}
body.vd-apple .hd .hd-top{justify-content:center;gap:10px}
body.vd-apple .hd .kicker{color:var(--ui-text-3);letter-spacing:4px;font-weight:700;font-size:11px}
body.vd-apple .hd h1{color:var(--ui-text);font-size:38px;font-weight:700;letter-spacing:-1.1px;
 line-height:1.18;margin-top:12px}
body.vd-apple .hd .metabar{justify-content:center;margin-top:16px;gap:8px}
body.vd-apple .hd .metabar span{background:#F5F5F7;border-radius:20px;padding:5px 14px;
 font-size:12.5px;color:var(--ui-text-2);border:none}
body.vd-apple .ap-tldr{padding:34px 8px 38px;text-align:center;margin-bottom:20px}
body.vd-apple .ap-q{margin:0 0 14px;font-size:26px;font-weight:600;color:var(--ui-text);
 line-height:1.42;letter-spacing:-.6px}
body.vd-apple .ap-a{margin:0 auto;max-width:720px;font-size:16px;color:var(--ui-text-2);
 line-height:1.8}
body.vd-apple .ap-kpi-row{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));
 gap:16px;margin-bottom:34px}
body.vd-apple .ap-kpi{text-align:center;padding:6px 8px}
body.vd-apple .ap-vw{display:flex;align-items:baseline;gap:3px;justify-content:center}
body.vd-apple .ap-v{font-size:38px;font-weight:600;color:var(--ui-text);line-height:1.05;
 letter-spacing:-1.6px;font-variant-numeric:tabular-nums}
body.vd-apple .ap-u{font-size:13px;font-weight:600;color:var(--ui-text-3)}
body.vd-apple .ap-k{font-size:12.5px;color:var(--ui-text-3);margin-top:8px;letter-spacing:.2px}
body.vd-apple .ap-blk{background:#F9F9FB;border-radius:20px;padding:26px 30px 28px;margin-bottom:18px;
 border:1px solid #EDEDF0}
body.vd-apple .ap-head{margin-bottom:16px}
body.vd-apple .ap-head .ap-tit{font-size:19px;font-weight:600;color:var(--ui-text);margin:0;
 letter-spacing:-.3px}
body.vd-apple .ap-head .ap-cnt{font-size:12px;color:var(--ui-text-3);margin-left:auto}
body.vd-apple .ap-head{display:flex;align-items:baseline;gap:10px}
body.vd-apple .ap-points{list-style:none;margin:0;padding:0}
body.vd-apple .ap-pt-i{padding:15px 0;font-size:15.5px;color:var(--ui-text);line-height:1.72;
 border-bottom:1px solid #E8E8ED}
body.vd-apple .ap-pt-i:last-child{border-bottom:none}
body.vd-apple .ap-quotes{display:flex;flex-direction:column;gap:18px}
body.vd-apple .ap-quote{margin:0;text-align:center;padding:6px 12px}
body.vd-apple .ap-quote p{margin:0;font-size:19px;font-weight:500;color:var(--ui-text);line-height:1.62;
 letter-spacing:-.2px}
body.vd-apple .ap-quote cite{display:block;margin-top:10px;font-style:normal;font-size:12.5px;
 color:var(--ui-text-3)}
body.vd-apple .ap-qa{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:20px}
body.vd-apple .ap-qa-i{text-align:center}
body.vd-apple .ap-qa-row{display:flex;flex-direction:column;align-items:center;gap:5px}
body.vd-apple .ap-qa-row.ap-a{margin-top:14px}
body.vd-apple .ap-q-tag{font-size:11px;font-weight:600;color:var(--ui-text-3);letter-spacing:2px}
body.vd-apple .ap-q-b{flex:1;min-width:0}
body.vd-apple .ap-q-t{margin:0;font-size:15.5px;color:var(--ui-text);line-height:1.7}
body.vd-apple .ap-qa-row.ap-a .ap-q-t{color:var(--ui-text-2);font-size:14.5px}
body.vd-apple .ap-q-who{display:block;margin-top:5px;font-size:12px;color:var(--ui-text-3)}
body.vd-apple .ap-people{list-style:none;margin:0;padding:0;display:grid;
 grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:14px}
body.vd-apple .ap-pp-i{display:flex;flex-direction:column;align-items:center;gap:7px;text-align:center;
 min-width:0}
body.vd-apple .ap-pp-av{width:46px;height:46px;border-radius:50%;background:#E8EAF6;
 color:var(--ui-accent-text);font-size:17px;font-weight:600;display:flex;align-items:center;
 justify-content:center;flex:none}
body.vd-apple .ap-pp-nm{font-size:14px;font-weight:600;color:var(--ui-text)}
body.vd-apple .ap-pp-r{font-size:12px;color:var(--ui-text-3)}
body.vd-apple .ap-pp-s{font-size:11px;font-weight:600;border-radius:20px;padding:2px 9px;
 background:#F0F0F3;color:var(--ui-text-2)}
body.vd-apple .ap-agenda{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:0}
body.vd-apple .ap-ag-i{display:flex;gap:12px;align-items:flex-start;padding:14px 0;
 border-bottom:1px solid #E8E8ED}
body.vd-apple .ap-ag-i:last-child{border-bottom:none}
body.vd-apple .ap-ag-n{width:6px;height:6px;border-radius:50%;background:var(--ui-accent);margin-top:9px;
 flex:none}
body.vd-apple .ap-ag-b{flex:1;min-width:0;display:flex;flex-direction:column;gap:3px}
body.vd-apple .ap-ag-t{font-size:15px;font-weight:600;color:var(--ui-text);line-height:1.55}
body.vd-apple .ap-ag-r{font-size:13.5px;color:var(--ui-text-2);line-height:1.55}
body.vd-apple .ap-ag-o{display:inline-flex;align-items:center;gap:4px;font-size:12px;
 color:var(--ui-text-3)}
body.vd-apple .ap-compare .ap-matrix{display:grid;grid-template-columns:1fr 1fr;gap:16px}
body.vd-apple .ap-side{background:#FFFFFF;border-radius:16px;padding:20px 22px;
 border:1px solid #EDEDF0}
body.vd-apple .ap-side.s-a{border-top:3px solid var(--ui-accent)}
body.vd-apple .ap-side.s-b{border-top:3px solid var(--ui-accent-2)}
body.vd-apple .ap-s-tag{font-size:11px;font-weight:600;color:var(--ui-text-3);letter-spacing:1.5px;
 margin-bottom:6px}
body.vd-apple .ap-side.s-a .ap-s-tag{color:var(--ui-accent-text)}
body.vd-apple .ap-side.s-b .ap-s-tag{color:var(--ui-accent-2-text)}
body.vd-apple .ap-s-name{font-size:15.5px;font-weight:600;color:var(--ui-text);margin-bottom:12px;
 line-height:1.45}
body.vd-apple .ap-s-list{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:8px}
body.vd-apple .ap-s-list li{font-size:13.5px;color:var(--ui-text-2);line-height:1.55;padding-left:14px;
 position:relative}
body.vd-apple .ap-s-list li:before{content:"";position:absolute;left:0;top:8px;width:5px;height:5px;
 border-radius:50%;background:var(--ui-accent)}
body.vd-apple .ap-side.s-b .ap-s-list li:before{background:var(--ui-accent-2)}
body.vd-apple .ap-timeline{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:0}
body.vd-apple .ap-tl-i{position:relative;padding:0 0 20px 26px}
body.vd-apple .ap-tl-i:last-child{padding-bottom:0}
body.vd-apple .ap-tl-i:before{content:"";position:absolute;left:4px;top:6px;bottom:-4px;width:1px;
 background:#DEDEE3}
body.vd-apple .ap-tl-i:last-child:before{display:none}
body.vd-apple .ap-tl-dot{position:absolute;left:0;top:5px;width:9px;height:9px;border-radius:50%;
 background:#FFFFFF;border:2px solid var(--ui-accent)}
body.vd-apple .ap-tl-when{font-size:12.5px;font-weight:600;color:var(--ui-accent-text);margin-bottom:3px}
body.vd-apple .ap-tl-ms{font-size:15px;color:var(--ui-text);font-weight:500;line-height:1.55}
body.vd-apple .ap-tl-meta{display:flex;flex-wrap:wrap;gap:5px 14px;margin-top:4px}
body.vd-apple .ap-tm{display:inline-flex;align-items:center;gap:4px;font-size:12px;
 color:var(--ui-text-3)}
body.vd-apple .ap-dec-grid{display:flex;flex-direction:column;gap:0}
body.vd-apple .ap-dec{display:flex;gap:13px;align-items:flex-start;padding:15px 0;
 border-bottom:1px solid #E8E8ED}
body.vd-apple .ap-dec:last-child{border-bottom:none}
body.vd-apple .ap-dc-mark{width:26px;height:26px;border-radius:50%;background:#E8F5EE;
 color:var(--ui-ok-text);display:flex;align-items:center;justify-content:center;flex:none;
 margin-top:1px}
body.vd-apple .ap-dc-body{flex:1;min-width:0}
body.vd-apple .ap-dc-t{margin:0;font-size:15px;font-weight:500;color:var(--ui-text);line-height:1.62}
body.vd-apple .ap-dc-meta{display:flex;flex-wrap:wrap;gap:5px 14px;margin-top:6px}
body.vd-apple .ap-dm{display:inline-flex;align-items:center;gap:5px;font-size:12.5px;
 color:var(--ui-text-3)}
body.vd-apple .ap-todo-grid{display:flex;flex-direction:column;gap:0}
body.vd-apple .ap-todo{display:flex;gap:12px;align-items:flex-start;padding:14px 0;
 border-bottom:1px solid #E8E8ED;position:relative}
body.vd-apple .ap-todo:last-child{border-bottom:none}
body.vd-apple .ap-pri{font-size:11px;font-weight:600;border-radius:20px;padding:2px 10px;flex:none;
 margin-top:2px}
body.vd-apple .ap-pri.p-高{background:#FCEDEB;color:var(--ui-danger-text)}
body.vd-apple .ap-pri.p-中{background:#FDF4E6;color:var(--ui-warn-text)}
body.vd-apple .ap-pri.p-低{background:#F0F0F3;color:var(--ui-text-2)}
body.vd-apple .ap-tt{margin:0;font-size:14.5px;color:var(--ui-text);line-height:1.6;flex:1;min-width:0}
body.vd-apple .ap-tm-row{display:flex;flex-wrap:wrap;gap:5px 14px;width:100%;margin-top:4px}
body.vd-apple .ap-tm{display:inline-flex;align-items:center;gap:4px;font-size:12px;
 color:var(--ui-text-3)}
body.vd-apple .ap-risk{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:0}
body.vd-apple .ap-rk-i{display:flex;gap:12px;align-items:flex-start;padding:14px 0;
 border-bottom:1px solid #E8E8ED}
body.vd-apple .ap-rk-i:last-child{border-bottom:none}
body.vd-apple .ap-rk-ic{width:26px;height:26px;border-radius:50%;background:#F0F0F3;
 color:var(--ui-text-3);display:flex;align-items:center;justify-content:center;flex:none;margin-top:1px}
body.vd-apple .ap-rk-i.lv-高 .ap-rk-ic{background:#FCEDEB;color:var(--ui-danger-text)}
body.vd-apple .ap-rk-i.lv-中 .ap-rk-ic{background:#FDF4E6;color:var(--ui-warn-text)}
body.vd-apple .ap-rk-i.lv-低 .ap-rk-ic{background:#E8F5EE;color:var(--ui-ok-text)}
body.vd-apple .ap-rk-b{flex:1;min-width:0}
body.vd-apple .ap-rk-t{margin:0;font-size:14.5px;color:var(--ui-text);line-height:1.6}
body.vd-apple .ap-rk-m{display:flex;flex-wrap:wrap;gap:8px;margin-top:5px;align-items:center}
body.vd-apple .ap-rv{font-size:11px;font-weight:600;border-radius:20px;padding:1px 9px}
body.vd-apple .ap-rv.lv-高{background:#FCEDEB;color:var(--ui-danger-text)}
body.vd-apple .ap-rv.lv-中{background:#FDF4E6;color:var(--ui-warn-text)}
body.vd-apple .ap-rv.lv-低{background:#E8F5EE;color:var(--ui-ok-text)}
body.vd-apple .ap-ro{display:inline-flex;align-items:center;gap:4px;font-size:12px;
 color:var(--ui-text-3)}
body.vd-apple .ap-review .ap-rv-p{margin:0;font-size:15px;color:var(--ui-text-2);line-height:1.8}
body.vd-apple .ap-review .ap-rv-p+.ap-rv-p{margin-top:10px}
body.vd-apple .ft{color:var(--ui-text-3);text-align:center;padding:28px 0 10px;font-size:12px;
 letter-spacing:.3px}
"""



# ---------------------------------------------------------------------------
# 深色夜幕：纯平深底 + 强对比块面 + 发光感边缘（无真光晕）
# ---------------------------------------------------------------------------
DARK_LANG = """
body.vd-dark{--ui-bg:#191B1E;--ui-card:#212429;--ui-surface:#212429;--ui-surface-2:#282C31;
 --ui-line:#343941;--ui-line-2:#434951;--ui-line-3:#565D67;
 --ui-text:#EEF3F6;--ui-text-2:#B4C2CA;--ui-text-3:#9EADB6;--ui-text-4:#8A99A3;
 --ui-accent:#4FC3F7;--ui-accent-text:#7FD4FA;--ui-accent-soft:#1E2C34;--ui-accent-line:#2F4E5E;
 --ui-accent-2:#5FD69E;--ui-accent-2-text:#7FE2B4;--ui-accent-2-soft:#1B2E27;
 --ui-accent-2-line:#2E5245;
 --ui-ok-text:#5FD69E;--ui-ok-soft:#1B2E27;--ui-ok:#5FD69E;
 --ui-warn-text:#E8B54A;--ui-warn-soft:#302818;--ui-warn:#E8B54A;
 --ui-danger-text:#F08A94;--ui-danger-soft:#331E21;--ui-danger:#F08A94;
 --ui-text-inv:#08110F;
 background:var(--ui-bg);color:var(--ui-text)}
body.vd-dark .wrap{max-width:1180px}
body.vd-dark .hd{background:#212429;border:1px solid var(--ui-line);border-radius:12px;
 padding:22px 28px 20px;border-left:5px solid var(--ui-accent)}
body.vd-dark .hd .hd-top{gap:9px}
body.vd-dark .hd .kicker{color:var(--ui-accent-text);letter-spacing:2.6px;font-weight:700}
body.vd-dark .hd h1{color:var(--ui-text);font-size:27px}
body.vd-dark .hd .metabar span{background:#282C31;border:1px solid var(--ui-line-2);
 color:var(--ui-text-2);border-radius:6px;padding:3px 11px;font-size:12px}
body.vd-dark .dk-blk{background:var(--ui-card);border:1px solid var(--ui-line);border-radius:10px;
 padding:16px 20px;margin-bottom:12px}
body.vd-dark .dk-head{display:flex;align-items:center;gap:9px;margin-bottom:13px;
 padding-bottom:10px;border-bottom:1px solid var(--ui-line)}
body.vd-dark .dk-head .dk-no{font-size:11px;font-weight:800;color:var(--ui-text-4);
 font-variant-numeric:tabular-nums;letter-spacing:.6px}
body.vd-dark .dk-head .dk-bar{width:4px;height:16px;border-radius:2px;background:var(--ui-accent);
 flex:none}
body.vd-dark .dk-head .dk-tit{font-size:14.5px;font-weight:800;color:var(--ui-text);margin:0;
 letter-spacing:.3px}
body.vd-dark .dk-head .dk-cnt{margin-left:auto;font-size:12px;font-weight:700;color:var(--ui-text-3)}
body.vd-dark .dk-kpi-row{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));
 gap:1px;background:var(--ui-line);border:1px solid var(--ui-line);border-radius:10px;
 overflow:hidden;margin-bottom:12px}
body.vd-dark .dk-kpi{background:var(--ui-card);padding:15px 17px 14px}
body.vd-dark .dk-vw{display:flex;align-items:baseline;gap:4px;flex-wrap:wrap}
body.vd-dark .dk-v{font-size:30px;font-weight:800;color:var(--ui-accent-text);line-height:1.08;
 letter-spacing:-1px;font-variant-numeric:tabular-nums}
body.vd-dark .dk-u{font-size:12.5px;font-weight:700;color:var(--ui-text-2)}
body.vd-dark .dk-k{font-size:12.5px;font-weight:700;color:var(--ui-text-2);margin-top:6px}
body.vd-dark .dk-n{font-size:11.5px;color:var(--ui-text-3);margin-top:3px}
body.vd-dark .dk-charts{display:grid;grid-template-columns:1fr 1fr;gap:12px;align-items:start;
 margin-bottom:12px}
body.vd-dark .dk-charts .chart.wide{grid-column:1 / -1}
body.vd-dark .dk-charts .chart{background:var(--ui-card);border-color:var(--ui-line)}
body.vd-dark .dk-dec-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));
 gap:10px}
body.vd-dark .dk-dec{display:flex;gap:10px;background:#25292E;border:1px solid var(--ui-line);
 border-radius:8px;padding:12px 14px;border-left:3px solid var(--ui-accent-2)}
body.vd-dark .dk-dc-mark{width:26px;height:26px;border-radius:7px;background:var(--ui-ok-soft);
 color:var(--ui-ok-text);display:flex;align-items:center;justify-content:center;flex:none}
body.vd-dark .dk-dc-body{flex:1;min-width:0}
body.vd-dark .dk-dc-t{margin:0;font-size:14px;font-weight:600;color:var(--ui-text);line-height:1.6}
body.vd-dark .dk-dc-meta{display:flex;flex-wrap:wrap;gap:5px 14px;margin-top:7px}
body.vd-dark .dk-dm{display:inline-flex;align-items:center;gap:5px;font-size:12px;
 color:var(--ui-text-2)}
body.vd-dark .dk-dl{color:var(--ui-text-3)}
body.vd-dark .dk-todo-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(258px,1fr));
 gap:9px}
body.vd-dark .dk-todo{background:#25292E;border:1px solid var(--ui-line);border-radius:8px;
 padding:12px 14px;position:relative}
body.vd-dark .dk-pri{position:absolute;right:12px;top:11px;font-size:11px;font-weight:800;
 border-radius:20px;padding:2px 9px}
body.vd-dark .dk-pri.p-高{background:var(--ui-danger-soft);color:var(--ui-danger-text)}
body.vd-dark .dk-pri.p-中{background:var(--ui-warn-soft);color:var(--ui-warn-text)}
body.vd-dark .dk-pri.p-低{background:var(--ui-surface-2);color:var(--ui-text-2)}
body.vd-dark .dk-tt{margin:0;padding-right:50px;font-size:13.5px;font-weight:600;color:var(--ui-text);
 line-height:1.58}
body.vd-dark .dk-tm-row{display:flex;flex-wrap:wrap;gap:5px 14px;margin-top:7px}
body.vd-dark .dk-tm{display:inline-flex;align-items:center;gap:5px;font-size:12px;
 color:var(--ui-text-3)}
body.vd-dark .dk-timeline{list-style:none;margin:0;padding:0 0 0 26px;position:relative}
body.vd-dark .dk-timeline:before{content:"";position:absolute;left:6px;top:10px;bottom:10px;width:2px;
 background:var(--ui-line-2)}
body.vd-dark .dk-tl-i{position:relative;padding:0 0 16px}
body.vd-dark .dk-tl-i:last-child{padding-bottom:0}
body.vd-dark .dk-tl-dot{position:absolute;left:-25px;top:4px;width:11px;height:11px;
 border-radius:50%;background:var(--ui-card);border:3px solid var(--ui-accent)}
body.vd-dark .dk-tl-when{font-size:12.5px;font-weight:800;color:var(--ui-accent-text);margin-bottom:2px}
body.vd-dark .dk-tl-what{display:flex;flex-wrap:wrap;align-items:baseline;gap:8px}
body.vd-dark .dk-tl-ms{font-size:14px;color:var(--ui-text);font-weight:600;line-height:1.55}
body.vd-dark .dk-tl-meta{display:flex;flex-wrap:wrap;gap:5px 14px;margin-top:4px;width:100%}
body.vd-dark .dk-risk{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:8px}
body.vd-dark .dk-rk-i{display:flex;gap:10px;background:#25292E;border:1px solid var(--ui-line);
 border-left:3px solid var(--ui-text-4);border-radius:8px;padding:11px 13px}
body.vd-dark .dk-rk-i.lv-高{border-left-color:var(--ui-danger)}
body.vd-dark .dk-rk-i.lv-中{border-left-color:var(--ui-warn)}
body.vd-dark .dk-rk-i.lv-低{border-left-color:var(--ui-ok)}
body.vd-dark .dk-rk-ic{width:24px;height:24px;border-radius:7px;background:var(--ui-surface-2);
 color:var(--ui-text-3);display:flex;align-items:center;justify-content:center;flex:none}
body.vd-dark .dk-rk-i.lv-高 .dk-rk-ic{background:var(--ui-danger-soft);color:var(--ui-danger-text)}
body.vd-dark .dk-rk-i.lv-中 .dk-rk-ic{background:var(--ui-warn-soft);color:var(--ui-warn-text)}
body.vd-dark .dk-rk-i.lv-低 .dk-rk-ic{background:var(--ui-ok-soft);color:var(--ui-ok-text)}
body.vd-dark .dk-rk-b{flex:1;min-width:0}
body.vd-dark .dk-rk-t{margin:0;font-size:13.5px;color:var(--ui-text);line-height:1.58}
body.vd-dark .dk-rk-m{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-top:6px}
body.vd-dark .dk-rv{font-size:11px;font-weight:800;border-radius:20px;padding:1px 9px}
body.vd-dark .dk-rv.lv-高{background:var(--ui-danger-soft);color:var(--ui-danger-text)}
body.vd-dark .dk-rv.lv-中{background:var(--ui-warn-soft);color:var(--ui-warn-text)}
body.vd-dark .dk-rv.lv-低{background:var(--ui-ok-soft);color:var(--ui-ok-text)}
body.vd-dark .dk-ro{display:inline-flex;align-items:center;gap:5px;font-size:12px;
 color:var(--ui-text-3)}
body.vd-dark .dk-cmp{display:flex;flex-direction:column;gap:10px}
body.vd-dark .dk-matrix{display:grid;grid-template-columns:1fr 1fr;gap:10px}
body.vd-dark .dk-side{background:#25292E;border:1px solid var(--ui-line);border-radius:8px;
 padding:13px 15px}
body.vd-dark .dk-side.s-a{border-top:3px solid var(--ui-accent)}
body.vd-dark .dk-side.s-b{border-top:3px solid var(--ui-accent-2)}
body.vd-dark .dk-s-tag{font-size:11px;font-weight:800;letter-spacing:1.4px;color:var(--ui-text-3);
 margin-bottom:5px}
body.vd-dark .dk-side.s-a .dk-s-tag{color:var(--ui-accent-text)}
body.vd-dark .dk-side.s-b .dk-s-tag{color:var(--ui-accent-2-text)}
body.vd-dark .dk-s-name{font-size:14px;font-weight:800;color:var(--ui-text);margin-bottom:9px}
body.vd-dark .dk-s-list{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:6px}
body.vd-dark .dk-s-list li{font-size:13px;color:var(--ui-text-2);line-height:1.55;padding-left:15px;
 position:relative}
body.vd-dark .dk-s-list li:before{content:"";position:absolute;left:2px;top:8px;width:5px;height:5px;
 border-radius:2px;background:var(--ui-accent);transform:rotate(45deg)}
body.vd-dark .dk-side.s-b .dk-s-list li:before{background:var(--ui-accent-2)}
body.vd-dark .dk-flow{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:8px}
body.vd-dark .dk-fc-n{display:flex;align-items:center;gap:8px;background:#25292E;
 border:1px solid var(--ui-line);border-radius:8px;padding:9px 13px;flex:1 1 145px;min-width:0}
body.vd-dark .dk-fc-i{width:22px;height:22px;border-radius:6px;background:var(--ui-accent);
 color:#08110F;font-size:11.5px;font-weight:800;display:flex;align-items:center;justify-content:center;
 flex:none}
body.vd-dark .dk-fc-t{font-size:13px;font-weight:600;color:var(--ui-text);line-height:1.45}
body.vd-dark .dk-matrix-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(185px,1fr));
 gap:1px;background:var(--ui-line);border:1px solid var(--ui-line);border-radius:9px;overflow:hidden}
body.vd-dark .dk-mx-c{background:var(--ui-card);padding:13px 14px}
body.vd-dark .dk-mx-q{font-size:12.5px;font-weight:800;color:var(--ui-text);margin-bottom:8px}
body.vd-dark .dk-mx-list{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:5px}
body.vd-dark .dk-mx-list li{font-size:12.5px;color:var(--ui-text-2);line-height:1.5;padding-left:12px;
 position:relative}
body.vd-dark .dk-mx-list li:before{content:"";position:absolute;left:1px;top:7px;width:4px;height:4px;
 border-radius:50%;background:var(--ui-accent)}
body.vd-dark .dk-qa{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:9px}
body.vd-dark .dk-qa-i{background:#25292E;border:1px solid var(--ui-line);border-radius:9px;
 padding:13px 15px}
body.vd-dark .dk-qa-row{display:flex;gap:10px}
body.vd-dark .dk-qa-row.dk-a{margin-top:10px;padding-top:10px;border-top:1px dashed var(--ui-line-2)}
body.vd-dark .dk-q-tag{width:22px;height:22px;border-radius:7px;background:var(--ui-accent-soft);
 color:var(--ui-accent-text);font-size:12px;font-weight:800;display:flex;align-items:center;
 justify-content:center;flex:none}
body.vd-dark .dk-qa-row.dk-a .dk-q-tag{background:var(--ui-ok-soft);color:var(--ui-ok-text)}
body.vd-dark .dk-q-b{flex:1;min-width:0}
body.vd-dark .dk-q-t{margin:0;font-size:13.5px;color:var(--ui-text);line-height:1.6}
body.vd-dark .dk-qa-row.dk-a .dk-q-t{color:var(--ui-text-2)}
body.vd-dark .dk-q-who{display:inline-block;margin-top:5px;font-size:12px;font-weight:700;
 color:var(--ui-text-3)}
body.vd-dark .dk-people{list-style:none;margin:0;padding:0;display:grid;
 grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:8px}
body.vd-dark .dk-pp-i{display:flex;align-items:center;gap:9px;background:#25292E;
 border:1px solid var(--ui-line);border-radius:8px;padding:9px 12px;min-width:0}
body.vd-dark .dk-pp-av{width:28px;height:28px;border-radius:8px;background:var(--ui-accent-soft);
 color:var(--ui-accent-text);font-size:13px;font-weight:800;display:flex;align-items:center;
 justify-content:center;flex:none}
body.vd-dark .dk-pp-nm{font-size:13.5px;font-weight:700;color:var(--ui-text);white-space:nowrap;
 overflow:hidden;text-overflow:ellipsis}
body.vd-dark .dk-pp-r{font-size:12px;color:var(--ui-text-3);white-space:nowrap;overflow:hidden;
 text-overflow:ellipsis}
body.vd-dark .dk-pp-s{margin-left:auto;font-size:11px;font-weight:800;border-radius:20px;
 padding:1px 8px;background:var(--ui-surface-2);color:var(--ui-text-2);white-space:nowrap;flex:none}
body.vd-dark .dk-agenda{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:7px}
body.vd-dark .dk-ag-i{display:flex;gap:10px;align-items:flex-start}
body.vd-dark .dk-ag-n{width:7px;height:7px;border-radius:2px;background:var(--ui-accent);
 transform:rotate(45deg);margin-top:8px;flex:none}
body.vd-dark .dk-ag-b{flex:1;min-width:0;display:flex;flex-wrap:wrap;align-items:baseline;gap:8px}
body.vd-dark .dk-ag-t{font-size:13.5px;font-weight:700;color:var(--ui-text)}
body.vd-dark .dk-ag-r{font-size:13px;color:var(--ui-text-2)}
body.vd-dark .dk-ag-o{display:inline-flex;align-items:center;gap:5px;font-size:12px;
 color:var(--ui-text-3)}
body.vd-dark .dk-tables{display:flex;flex-direction:column;gap:9px;overflow-x:auto}
body.vd-dark .dk-table{width:100%;border-collapse:collapse;font-size:13px}
body.vd-dark .dk-table th{text-align:left;font-size:12px;font-weight:800;color:var(--ui-text-2);
 padding:8px 12px;border-bottom:2px solid var(--ui-line-2);white-space:nowrap}
body.vd-dark .dk-table td{padding:9px 12px;color:var(--ui-text-2);border-bottom:1px solid var(--ui-line);
 line-height:1.5;vertical-align:top}
body.vd-dark .dk-table tr:last-child td{border-bottom:none}
body.vd-dark .dk-review .dk-rv-p{margin:0;font-size:14px;color:var(--ui-text-2);line-height:1.72}
body.vd-dark .dk-review .dk-rv-p+.dk-rv-p{margin-top:7px}
body.vd-dark .ft{color:var(--ui-text-3);text-align:center;padding:18px 0 4px;font-size:12.5px}
body.vd-dark .chart{background:#25292E;border-color:var(--ui-line)}
body.vd-dark .chart .ct{color:var(--ui-accent-text);border-bottom-color:var(--ui-line)}
body.vd-dark .chart .ct i{color:var(--ui-text-3)}
@media(max-width:760px){body.vd-dark .dk-charts,body.vd-dark .dk-matrix{grid-template-columns:1fr}}
"""



# ---------------------------------------------------------------------------
# 杂志编排：大标题 + 栏式 + 引文
# ---------------------------------------------------------------------------
MAGAZINE_LANG = """
body.vd-magazine{--ui-accent:#8C1D2F;--ui-accent-text:#701726;--ui-accent-soft:#FBF0F2;
 --ui-accent-line:#EBD3D8;--ui-accent-2:#1F4E5F;--ui-accent-2-text:#193F4D;
 --ui-accent-2-soft:#EDF3F5;--ui-accent-2-line:#CFDDE2;
 --ui-line:#DED9D4;--ui-line-2:#CBC4BD}
body.vd-magazine .wrap{max-width:1080px}
body.vd-magazine .hd{background:#FFFFFF;border:none;border-bottom:3px double var(--ui-accent);
 border-radius:0;padding:34px 8px 20px;text-align:center}
body.vd-magazine .hd .hd-top{justify-content:center;gap:11px}
body.vd-magazine .hd .kicker{color:var(--ui-accent-text);letter-spacing:6px;font-weight:800;
 font-size:11.5px;text-transform:uppercase}
body.vd-magazine .hd h1{color:var(--ui-text);font-family:Georgia,"Songti SC","STSong",serif;
 font-size:40px;font-weight:700;line-height:1.16;letter-spacing:-.8px;margin-top:14px}
body.vd-magazine .hd .metabar{justify-content:center;margin-top:16px;gap:20px}
body.vd-magazine .hd .metabar span{color:var(--ui-text-3);font-size:12.5px;letter-spacing:1px;
 border:none;background:none;padding:0;position:relative}
body.vd-magazine .hd .metabar span+span:before{content:"·";position:absolute;left:-11px;
 color:var(--ui-text-4)}
body.vd-magazine .mg-blk{background:#FFFFFF;border:none;border-top:1px solid var(--ui-line);
 border-radius:0;padding:22px 0 18px;margin-bottom:22px}
body.vd-magazine .mg-head{display:flex;align-items:baseline;gap:11px;margin-bottom:16px;
 padding-bottom:9px;border-bottom:2px solid var(--ui-text)}
body.vd-magazine .mg-head .mg-no{font-family:Georgia,"Songti SC",serif;font-size:13px;
 font-weight:700;color:var(--ui-accent-text);letter-spacing:1px;flex:none}
body.vd-magazine .mg-head .mg-tit{font-family:Georgia,"Songti SC","STSong",serif;font-size:21px;
 font-weight:700;color:var(--ui-text);margin:0;letter-spacing:-.2px;flex:1}
body.vd-magazine .mg-head .mg-cnt{font-size:11.5px;color:var(--ui-text-3);letter-spacing:.5px}
body.vd-magazine .mg-tldr{padding:6px 0 22px}
body.vd-magazine .mg-rule{display:block;width:52px;height:3px;background:var(--ui-accent);
 margin-bottom:16px}
body.vd-magazine .mg-q{margin:0 0 12px;font-family:Georgia,"Songti SC","STSong",serif;
 font-size:23px;font-weight:700;color:var(--ui-text);line-height:1.46;letter-spacing:-.3px}
body.vd-magazine .mg-a{margin:0;font-size:15px;color:var(--ui-text-2);line-height:1.82}
body.vd-magazine .mg-quotes{display:flex;flex-direction:column;gap:0}
body.vd-magazine .mg-quote{margin:0;padding:20px 0 18px;border-bottom:1px solid var(--ui-line);
 text-align:center}
body.vd-magazine .mg-quote:first-child{padding-top:4px}
body.vd-magazine .mg-quote:last-child{border-bottom:none}
body.vd-magazine .mg-quote p{margin:0;font-family:Georgia,"Songti SC","STSong",serif;font-size:21px;
 font-style:italic;color:var(--ui-text);line-height:1.58;letter-spacing:-.2px}
body.vd-magazine .mg-quote cite{display:block;margin-top:11px;font-style:normal;font-size:12px;
 color:var(--ui-text-3);letter-spacing:1.4px;text-transform:uppercase}
body.vd-magazine .mg-quote:before{content:"\\201C";display:block;font-family:Georgia,serif;
 font-size:40px;line-height:.6;color:var(--ui-accent);margin-bottom:8px}
body.vd-magazine .mg-points{list-style:none;margin:0;padding:0;counter-reset:mgp}
body.vd-magazine .mg-pt-i{display:flex;gap:14px;align-items:baseline;padding:13px 0;
 border-bottom:1px solid var(--ui-line)}
body.vd-magazine .mg-pt-i:last-child{border-bottom:none}
body.vd-magazine .mg-pt-n{font-family:Georgia,serif;font-size:15px;font-weight:700;
 color:var(--ui-accent-text);flex:none;letter-spacing:.5px}
body.vd-magazine .mg-pt-t{font-size:15px;color:var(--ui-text);line-height:1.68}
body.vd-magazine .mg-qa{list-style:none;margin:0;padding:0;display:grid;
 grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:0 32px}
body.vd-magazine .mg-qa-i{padding:16px 0;border-bottom:1px solid var(--ui-line)}
body.vd-magazine .mg-qa-row{display:flex;gap:10px}
body.vd-magazine .mg-qa-row.mg-a{margin-top:10px}
body.vd-magazine .mg-q-tag{font-family:Georgia,serif;font-size:13px;font-weight:700;
 color:var(--ui-accent-text);flex:none;width:18px}
body.vd-magazine .mg-qa-row.mg-a .mg-q-tag{color:var(--ui-accent-2-text)}
body.vd-magazine .mg-q-b{flex:1;min-width:0}
body.vd-magazine .mg-q-t{margin:0;font-size:14.5px;color:var(--ui-text);line-height:1.66}
body.vd-magazine .mg-qa-row.mg-a .mg-q-t{color:var(--ui-text-2);font-size:14px}
body.vd-magazine .mg-q-who{display:inline-block;margin-top:5px;font-size:11.5px;
 color:var(--ui-text-3);letter-spacing:.6px}
body.vd-magazine .mg-groups{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));
 gap:0 32px}
body.vd-magazine .mg-gp-c{padding:16px 0;border-bottom:1px solid var(--ui-line)}
body.vd-magazine .mg-gp-n{font-family:Georgia,"Songti SC",serif;font-size:15px;font-weight:700;
 color:var(--ui-text);margin-bottom:9px;padding-bottom:6px;border-bottom:1px solid var(--ui-line)}
body.vd-magazine .mg-gp-l{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:7px}
body.vd-magazine .mg-gp-l li{font-size:13.5px;color:var(--ui-text-2);line-height:1.6;padding-left:14px;
 position:relative}
body.vd-magazine .mg-gp-l li:before{content:"";position:absolute;left:0;top:8px;width:6px;height:6px;
 border-radius:50%;border:1.5px solid var(--ui-accent)}
body.vd-magazine .mg-people{list-style:none;margin:0;padding:0;display:grid;
 grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:0 28px}
body.vd-magazine .mg-pp-i{display:flex;align-items:baseline;gap:10px;padding:12px 0;
 border-bottom:1px solid var(--ui-line)}
body.vd-magazine .mg-pp-av{width:26px;height:26px;border-radius:50%;background:var(--ui-accent-soft);
 color:var(--ui-accent-text);font-family:Georgia,serif;font-size:13px;font-weight:700;
 display:flex;align-items:center;justify-content:center;flex:none}
body.vd-magazine .mg-pp-nm{font-family:Georgia,"Songti SC",serif;font-size:14.5px;font-weight:700;
 color:var(--ui-text)}
body.vd-magazine .mg-pp-r{font-size:12px;color:var(--ui-text-3)}
body.vd-magazine .mg-pp-s{font-size:11px;color:var(--ui-text-3);letter-spacing:.8px;
 margin-left:auto;white-space:nowrap}
body.vd-magazine .mg-agenda{list-style:none;margin:0;padding:0}
body.vd-magazine .mg-ag-i{display:flex;gap:13px;align-items:baseline;padding:13px 0;
 border-bottom:1px solid var(--ui-line)}
body.vd-magazine .mg-ag-n{font-family:Georgia,serif;font-size:14px;color:var(--ui-accent-text);
 flex:none;width:16px}
body.vd-magazine .mg-ag-b{flex:1;min-width:0;display:flex;flex-wrap:wrap;gap:6px 12px;
 align-items:baseline}
body.vd-magazine .mg-ag-t{font-family:Georgia,"Songti SC",serif;font-size:15px;font-weight:700;
 color:var(--ui-text)}
body.vd-magazine .mg-ag-r{font-size:13.5px;color:var(--ui-text-2)}
body.vd-magazine .mg-ag-o{display:inline-flex;align-items:center;gap:4px;font-size:11.5px;
 color:var(--ui-text-3);letter-spacing:.5px}
body.vd-magazine .mg-kpi-row{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));
 gap:0 28px;border-top:2px solid var(--ui-text);border-bottom:1px solid var(--ui-line);
 padding:16px 0;margin-bottom:20px}
body.vd-magazine .mg-kpi{padding:6px 0}
body.vd-magazine .mg-vw{display:flex;align-items:baseline;gap:4px}
body.vd-magazine .mg-v{font-family:Georgia,serif;font-size:34px;font-weight:700;color:var(--ui-text);
 line-height:1.05;letter-spacing:-1px;font-variant-numeric:tabular-nums}
body.vd-magazine .mg-u{font-size:12px;font-weight:700;color:var(--ui-text-3)}
body.vd-magazine .mg-k{font-size:12px;color:var(--ui-text-3);margin-top:6px;letter-spacing:.3px}
body.vd-magazine .mg-n{font-size:11.5px;color:var(--ui-text-4);margin-top:3px}
body.vd-magazine .mg-dec-grid{display:flex;flex-direction:column;gap:0}
body.vd-magazine .mg-dec{display:flex;gap:13px;align-items:flex-start;padding:15px 0;
 border-bottom:1px solid var(--ui-line)}
body.vd-magazine .mg-dc-mark{font-family:Georgia,serif;font-size:16px;color:var(--ui-accent-text);
 flex:none;width:18px;line-height:1.5}
body.vd-magazine .mg-dc-body{flex:1;min-width:0}
body.vd-magazine .mg-dc-t{margin:0;font-family:Georgia,"Songti SC",serif;font-size:16px;
 font-weight:700;color:var(--ui-text);line-height:1.6}
body.vd-magazine .mg-dc-meta{display:flex;flex-wrap:wrap;gap:5px 14px;margin-top:6px}
body.vd-magazine .mg-dm{display:inline-flex;align-items:center;gap:5px;font-size:11.5px;
 color:var(--ui-text-3);letter-spacing:.4px}
body.vd-magazine .mg-todo-grid{display:flex;flex-direction:column;gap:0}
body.vd-magazine .mg-todo{display:flex;gap:13px;align-items:flex-start;padding:13px 0;
 border-bottom:1px solid var(--ui-line);position:relative}
body.vd-magazine .mg-pri{font-size:10.5px;font-weight:800;letter-spacing:1px;border-radius:2px;
 padding:2px 8px;flex:none;margin-top:2px}
body.vd-magazine .mg-pri.p-高{background:var(--ui-accent-text);color:#FFFFFF}
body.vd-magazine .mg-pri.p-中{background:var(--ui-surface-2);color:var(--ui-text-2)}
body.vd-magazine .mg-pri.p-低{background:var(--ui-surface-2);color:var(--ui-text-3)}
body.vd-magazine .mg-tt{margin:0;font-size:14.5px;color:var(--ui-text);line-height:1.62;flex:1;
 min-width:0}
body.vd-magazine .mg-tm-row{display:flex;flex-wrap:wrap;gap:5px 14px;width:100%;margin-top:4px}
body.vd-magazine .mg-tm{display:inline-flex;align-items:center;gap:4px;font-size:11.5px;
 color:var(--ui-text-3);letter-spacing:.4px}
body.vd-magazine .mg-risk{list-style:none;margin:0;padding:0}
body.vd-magazine .mg-rk-i{display:flex;gap:13px;align-items:flex-start;padding:13px 0;
 border-bottom:1px solid var(--ui-line)}
body.vd-magazine .mg-rk-ic{font-family:Georgia,serif;font-size:15px;color:var(--ui-text-3);
 flex:none;width:18px}
body.vd-magazine .mg-rk-i.lv-高 .mg-rk-ic{color:var(--ui-danger-text)}
body.vd-magazine .mg-rk-i.lv-中 .mg-rk-ic{color:var(--ui-warn-text)}
body.vd-magazine .mg-rk-b{flex:1;min-width:0}
body.vd-magazine .mg-rk-t{margin:0;font-size:14.5px;color:var(--ui-text);line-height:1.6}
body.vd-magazine .mg-rk-m{display:flex;flex-wrap:wrap;gap:8px;margin-top:5px;align-items:center}
body.vd-magazine .mg-rv{font-size:10.5px;font-weight:800;letter-spacing:.8px;border-radius:2px;
 padding:1px 8px}
body.vd-magazine .mg-rv.lv-高{background:var(--ui-danger-soft);color:var(--ui-danger-text)}
body.vd-magazine .mg-rv.lv-中{background:var(--ui-warn-soft);color:var(--ui-warn-text)}
body.vd-magazine .mg-rv.lv-低{background:var(--ui-surface-2);color:var(--ui-text-2)}
body.vd-magazine .mg-ro{display:inline-flex;align-items:center;gap:4px;font-size:11.5px;
 color:var(--ui-text-3)}
body.vd-magazine .mg-timeline{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:0}
body.vd-magazine .mg-tl-i{display:flex;gap:16px;align-items:baseline;padding:12px 0;
 border-bottom:1px solid var(--ui-line)}
body.vd-magazine .mg-tl-when{font-family:Georgia,serif;font-size:13.5px;font-weight:700;
 color:var(--ui-accent-text);flex:none;width:72px;letter-spacing:.4px}
body.vd-magazine .mg-tl-what{flex:1;min-width:0;display:flex;flex-wrap:wrap;gap:6px 12px;
 align-items:baseline}
body.vd-magazine .mg-tl-ms{font-size:14.5px;color:var(--ui-text);line-height:1.58}
body.vd-magazine .mg-tl-meta{display:flex;flex-wrap:wrap;gap:5px 14px;width:100%;margin-top:3px}
body.vd-magazine .mg-tm{display:inline-flex;align-items:center;gap:4px;font-size:11.5px;
 color:var(--ui-text-3)}
body.vd-magazine .mg-cmp{display:flex;flex-direction:column;gap:0}
body.vd-magazine .mg-matrix{display:grid;grid-template-columns:1fr 1fr;gap:0 32px}
body.vd-magazine .mg-side{padding:16px 0;border-bottom:1px solid var(--ui-line)}
body.vd-magazine .mg-side.s-a{border-top:2px solid var(--ui-accent)}
body.vd-magazine .mg-side.s-b{border-top:2px solid var(--ui-accent-2)}
body.vd-magazine .mg-s-tag{font-size:10.5px;font-weight:800;letter-spacing:2px;color:var(--ui-text-3);
 margin-bottom:6px}
body.vd-magazine .mg-side.s-a .mg-s-tag{color:var(--ui-accent-text)}
body.vd-magazine .mg-side.s-b .mg-s-tag{color:var(--ui-accent-2-text)}
body.vd-magazine .mg-s-name{font-family:Georgia,"Songti SC",serif;font-size:16px;font-weight:700;
 color:var(--ui-text);margin-bottom:9px;line-height:1.45}
body.vd-magazine .mg-s-list{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:7px}
body.vd-magazine .mg-s-list li{font-size:13.5px;color:var(--ui-text-2);line-height:1.6;padding-left:15px;
 position:relative}
body.vd-magazine .mg-s-list li:before{content:"";position:absolute;left:1px;top:8px;width:6px;
 height:6px;border-radius:50%;border:1.5px solid var(--ui-accent)}
body.vd-magazine .mg-side.s-b .mg-s-list li:before{border-color:var(--ui-accent-2)}
body.vd-magazine .mg-matrix-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));
 gap:0 28px}
body.vd-magazine .mg-mx-c{padding:14px 0;border-bottom:1px solid var(--ui-line)}
body.vd-magazine .mg-mx-q{font-family:Georgia,"Songti SC",serif;font-size:14px;font-weight:700;
 color:var(--ui-text);margin-bottom:8px}
body.vd-magazine .mg-mx-list{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;
 gap:6px}
body.vd-magazine .mg-mx-list li{font-size:13px;color:var(--ui-text-2);line-height:1.55;padding-left:13px;
 position:relative}
body.vd-magazine .mg-mx-list li:before{content:"";position:absolute;left:1px;top:8px;width:5px;
 height:5px;border-radius:50%;background:var(--ui-accent)}
body.vd-magazine .mg-review .mg-rv-p{margin:0;font-family:Georgia,"Songti SC",serif;font-size:15px;
 color:var(--ui-text-2);line-height:1.85}
body.vd-magazine .mg-review .mg-rv-p+.mg-rv-p{margin-top:10px}
body.vd-magazine .mg-charts .chart{background:#FFFFFF;border-color:var(--ui-line);border-radius:0}
body.vd-magazine .mg-charts .chart .ct{color:var(--ui-accent-text);border-bottom-color:var(--ui-line);
 border-radius:0;font-family:Georgia,"Songti SC",serif}
body.vd-magazine .ft{color:var(--ui-text-3);text-align:center;padding:24px 0 8px;font-size:11.5px;
 letter-spacing:2px;text-transform:uppercase}
"""

# ---------------------------------------------------------------------------
# 高级排版：章节编号 + 全横向并列 + 青蓝克制
# ---------------------------------------------------------------------------
PREMIUM_LANG = """
body.vd-premium{--ui-accent:#0B5FA8;--ui-accent-text:#0A4A85;--ui-accent-soft:#EDF3FA;
 --ui-accent-line:#C9DCF0;--ui-accent-2:#0E7A6E;--ui-accent-2-text:#0B6558;
 --ui-accent-2-soft:#E9F5F2;--ui-accent-2-line:#BFDED8}
body.vd-premium .wrap{max-width:1220px}
body.vd-premium .hd{background:#FFFFFF;border:1px solid var(--ui-line);border-radius:0;
 border-top:4px solid var(--ui-accent);border-bottom:1px solid var(--ui-line);
 padding:26px 32px 24px}
body.vd-premium .hd .hd-top{gap:10px}
body.vd-premium .hd .kicker{color:var(--ui-accent-text);letter-spacing:5px;font-weight:800;
 font-size:11.5px}
body.vd-premium .hd h1{color:var(--ui-text);font-size:31px;font-weight:800;letter-spacing:-.7px}
body.vd-premium .hd .metabar{margin-top:14px;gap:0}
body.vd-premium .hd .metabar span{background:none;border:none;border-left:2px solid var(--ui-accent-line);
 color:var(--ui-text-2);border-radius:0;padding:0 0 0 12px;font-size:12.5px;position:relative}
body.vd-premium .hd .metabar span+span{margin-left:16px}
body.vd-premium .pm-blk{background:transparent;border:none;border-top:1px solid var(--ui-line);
 border-radius:0;padding:20px 0 16px;margin-bottom:20px}
body.vd-premium .pm-head{display:flex;align-items:baseline;gap:12px;margin-bottom:14px}
body.vd-premium .pm-head .pm-no{font-size:11px;font-weight:800;color:var(--ui-accent-text);
 letter-spacing:2.4px;flex:none;padding:2px 9px;border:1px solid var(--ui-accent-line);
 border-radius:3px}
body.vd-premium .pm-head .pm-tit{font-size:17px;font-weight:800;color:var(--ui-text);margin:0;
 letter-spacing:-.2px}
body.vd-premium .pm-head .pm-cnt{margin-left:auto;font-size:11.5px;font-weight:700;
 color:var(--ui-text-3);letter-spacing:.6px}
body.vd-premium .pm-kpi-row{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));
 gap:0;border-top:1px solid var(--ui-line);border-bottom:1px solid var(--ui-line);
 margin-bottom:18px}
body.vd-premium .pm-kpi{padding:15px 20px;border-left:1px solid var(--ui-line)}
body.vd-premium .pm-kpi:first-child{border-left:none;padding-left:0}
body.vd-premium .pm-idx{font-size:10px;font-weight:800;color:var(--ui-text-4);letter-spacing:1.6px;
 display:block;margin-bottom:5px}
body.vd-premium .pm-vw{display:flex;align-items:baseline;gap:4px}
body.vd-premium .pm-v{font-size:29px;font-weight:800;color:var(--ui-accent-text);line-height:1.06;
 letter-spacing:-1.1px;font-variant-numeric:tabular-nums}
body.vd-premium .pm-u{font-size:12px;font-weight:700;color:var(--ui-text-2)}
body.vd-premium .pm-k{font-size:12px;font-weight:700;color:var(--ui-text-2);margin-top:5px}
body.vd-premium .pm-chips{display:flex;flex-wrap:wrap;gap:7px;margin-bottom:16px}
body.vd-premium .pm-chip{background:var(--ui-accent-soft);border:1px solid var(--ui-accent-line);
 color:var(--ui-accent-text);border-radius:3px;padding:4px 12px;font-size:12.5px;font-weight:600;
 line-height:1.5}
body.vd-premium .pm-agenda{list-style:none;margin:0;padding:0;display:grid;
 grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:0 28px}
body.vd-premium .pm-ag-i{display:flex;gap:13px;align-items:flex-start;padding:12px 0;
 border-bottom:1px solid var(--ui-line)}
body.vd-premium .pm-ag-n{font-size:11px;font-weight:800;color:var(--ui-accent-text);flex:none;
 width:20px;letter-spacing:.6px;padding-top:2px}
body.vd-premium .pm-ag-b{flex:1;min-width:0;display:flex;flex-wrap:wrap;gap:6px 12px;
 align-items:baseline}
body.vd-premium .pm-ag-t{font-size:14px;font-weight:700;color:var(--ui-text)}
body.vd-premium .pm-ag-r{font-size:13px;color:var(--ui-text-2)}
body.vd-premium .pm-ag-o{display:inline-flex;align-items:center;gap:4px;font-size:11.5px;
 color:var(--ui-text-3)}
body.vd-premium .pm-flow{list-style:none;margin:0;padding:0;display:flex;gap:0;flex-wrap:wrap}
body.vd-premium .pm-fc-n{display:flex;align-items:center;gap:9px;flex:1 1 150px;min-width:0;
 padding:11px 15px;border-top:2px solid var(--ui-accent);background:#FFFFFF;
 border-left:1px solid var(--ui-line);border-right:1px solid var(--ui-line)}
body.vd-premium .pm-fc-n:first-child{border-left:none;padding-left:2px}
body.vd-premium .pm-fc-i{font-size:11px;font-weight:800;color:var(--ui-accent-text);flex:none;
 font-variant-numeric:tabular-nums}
body.vd-premium .pm-fc-t{font-size:13px;font-weight:600;color:var(--ui-text);line-height:1.45}
body.vd-premium .pm-charts{display:grid;grid-template-columns:1fr 1fr;gap:0 20px}
body.vd-premium .pm-charts .chart{background:#FFFFFF;border-color:var(--ui-line);border-radius:0;
 border-top:2px solid var(--ui-accent)}
body.vd-premium .pm-charts .chart.wide{grid-column:1 / -1}
body.vd-premium .pm-charts .chart .ct{color:var(--ui-accent-text);border-bottom-color:var(--ui-line);
 border-radius:0}
body.vd-premium .pm-cmp{display:flex;flex-direction:column;gap:0}
body.vd-premium .pm-matrix{display:grid;grid-template-columns:1fr 1fr;gap:0 24px}
body.vd-premium .pm-side{background:#FFFFFF;border:1px solid var(--ui-line);border-radius:0;
 border-top:2px solid var(--ui-accent);padding:14px 17px}
body.vd-premium .pm-side.s-b{border-top-color:var(--ui-accent-2)}
body.vd-premium .pm-s-tag{font-size:10.5px;font-weight:800;letter-spacing:2px;color:var(--ui-text-3);
 margin-bottom:5px}
body.vd-premium .pm-side.s-a .pm-s-tag{color:var(--ui-accent-text)}
body.vd-premium .pm-side.s-b .pm-s-tag{color:var(--ui-accent-2-text)}
body.vd-premium .pm-s-name{font-size:14.5px;font-weight:800;color:var(--ui-text);margin-bottom:9px}
body.vd-premium .pm-s-list{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:6px}
body.vd-premium .pm-s-list li{font-size:13px;color:var(--ui-text-2);line-height:1.55;padding-left:14px;
 position:relative}
body.vd-premium .pm-s-list li:before{content:"";position:absolute;left:1px;top:8px;width:5px;height:5px;
 border-radius:1px;background:var(--ui-accent)}
body.vd-premium .pm-side.s-b .pm-s-list li:before{background:var(--ui-accent-2)}
body.vd-premium .pm-dec-grid{display:flex;flex-direction:column;gap:0}
body.vd-premium .pm-dec{display:flex;gap:13px;align-items:flex-start;padding:13px 0;
 border-bottom:1px solid var(--ui-line)}
body.vd-premium .pm-dc-mark{width:22px;height:22px;border-radius:3px;background:var(--ui-accent-soft);
 color:var(--ui-accent-text);display:flex;align-items:center;justify-content:center;flex:none;
 margin-top:1px}
body.vd-premium .pm-dc-body{flex:1;min-width:0}
body.vd-premium .pm-dc-t{margin:0;font-size:14px;font-weight:600;color:var(--ui-text);line-height:1.6}
body.vd-premium .pm-dc-meta{display:flex;flex-wrap:wrap;gap:5px 14px;margin-top:6px}
body.vd-premium .pm-dm{display:inline-flex;align-items:center;gap:5px;font-size:11.5px;
 color:var(--ui-text-3);letter-spacing:.4px}
body.vd-premium .pm-todo-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));
 gap:0 24px}
body.vd-premium .pm-todo{background:#FFFFFF;border:1px solid var(--ui-line);border-radius:0;
 border-top:2px solid var(--ui-accent);padding:13px 16px;position:relative}
body.vd-premium .pm-pri{position:absolute;right:14px;top:12px;font-size:10.5px;font-weight:800;
 letter-spacing:.8px;border-radius:2px;padding:1px 8px}
body.vd-premium .pm-pri.p-高{background:var(--ui-danger-soft);color:var(--ui-danger-text)}
body.vd-premium .pm-pri.p-中{background:var(--ui-warn-soft);color:var(--ui-warn-text)}
body.vd-premium .pm-pri.p-低{background:var(--ui-surface-2);color:var(--ui-text-2)}
body.vd-premium .pm-tt{margin:0;padding-right:50px;font-size:13.5px;font-weight:600;color:var(--ui-text);
 line-height:1.58}
body.vd-premium .pm-tm-row{display:flex;flex-wrap:wrap;gap:5px 14px;margin-top:7px}
body.vd-premium .pm-tm{display:inline-flex;align-items:center;gap:4px;font-size:11.5px;
 color:var(--ui-text-3)}
body.vd-premium .pm-timeline{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:0}
body.vd-premium .pm-tl-i{flex:1 1 180px;min-width:0;padding:12px 18px 12px 0;
 border-top:2px solid var(--ui-accent);border-right:1px solid var(--ui-line);position:relative}
body.vd-premium .pm-tl-i:last-child{border-right:none}
body.vd-premium .pm-tl-when{font-size:11.5px;font-weight:800;color:var(--ui-accent-text);
 letter-spacing:.6px;margin-bottom:4px;font-variant-numeric:tabular-nums}
body.vd-premium .pm-tl-what{display:flex;flex-wrap:wrap;gap:5px 10px;align-items:baseline}
body.vd-premium .pm-tl-ms{font-size:13.5px;color:var(--ui-text);font-weight:600;line-height:1.5}
body.vd-premium .pm-tl-meta{display:flex;flex-wrap:wrap;gap:4px 12px;margin-top:4px;width:100%}
body.vd-premium .pm-tm{display:inline-flex;align-items:center;gap:4px;font-size:11.5px;
 color:var(--ui-text-3)}
body.vd-premium .pm-risk{list-style:none;margin:0;padding:0;display:grid;
 grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:0 24px}
body.vd-premium .pm-rk-i{display:flex;gap:11px;align-items:flex-start;padding:12px 0;
 border-bottom:1px solid var(--ui-line)}
body.vd-premium .pm-rk-ic{width:21px;height:21px;border-radius:3px;background:var(--ui-surface-2);
 color:var(--ui-text-3);display:flex;align-items:center;justify-content:center;flex:none;margin-top:1px}
body.vd-premium .pm-rk-i.lv-高 .pm-rk-ic{background:var(--ui-danger-soft);color:var(--ui-danger-text)}
body.vd-premium .pm-rk-i.lv-中 .pm-rk-ic{background:var(--ui-warn-soft);color:var(--ui-warn-text)}
body.vd-premium .pm-rk-i.lv-低 .pm-rk-ic{background:var(--ui-ok-soft);color:var(--ui-ok-text)}
body.vd-premium .pm-rk-b{flex:1;min-width:0}
body.vd-premium .pm-rk-t{margin:0;font-size:13.5px;color:var(--ui-text);line-height:1.55}
body.vd-premium .pm-rk-m{display:flex;flex-wrap:wrap;gap:8px;margin-top:5px;align-items:center}
body.vd-premium .pm-rv{font-size:10.5px;font-weight:800;letter-spacing:.6px;border-radius:2px;
 padding:1px 8px}
body.vd-premium .pm-rv.lv-高{background:var(--ui-danger-soft);color:var(--ui-danger-text)}
body.vd-premium .pm-rv.lv-中{background:var(--ui-warn-soft);color:var(--ui-warn-text)}
body.vd-premium .pm-rv.lv-低{background:var(--ui-ok-soft);color:var(--ui-ok-text)}
body.vd-premium .pm-ro{display:inline-flex;align-items:center;gap:4px;font-size:11.5px;
 color:var(--ui-text-3)}
body.vd-premium .pm-qa{list-style:none;margin:0;padding:0;display:grid;
 grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:0 24px}
body.vd-premium .pm-qa-i{padding:13px 0;border-bottom:1px solid var(--ui-line)}
body.vd-premium .pm-qa-row{display:flex;gap:10px}
body.vd-premium .pm-qa-row.pm-a{margin-top:9px}
body.vd-premium .pm-q-tag{font-size:10.5px;font-weight:800;color:var(--ui-accent-text);flex:none;
 width:18px;padding-top:3px;letter-spacing:.6px}
body.vd-premium .pm-qa-row.pm-a .pm-q-tag{color:var(--ui-ok-text)}
body.vd-premium .pm-q-b{flex:1;min-width:0}
body.vd-premium .pm-q-t{margin:0;font-size:13.5px;color:var(--ui-text);line-height:1.6}
body.vd-premium .pm-qa-row.pm-a .pm-q-t{color:var(--ui-text-2)}
body.vd-premium .pm-q-who{display:inline-block;margin-top:4px;font-size:11.5px;font-weight:700;
 color:var(--ui-text-3);letter-spacing:.4px}
body.vd-premium .pm-people{list-style:none;margin:0;padding:0;display:grid;
 grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:0 24px}
body.vd-premium .pm-pp-i{display:flex;align-items:center;gap:9px;padding:11px 0;
 border-bottom:1px solid var(--ui-line);min-width:0}
body.vd-premium .pm-pp-av{width:26px;height:26px;border-radius:3px;background:var(--ui-accent-soft);
 color:var(--ui-accent-text);font-size:12px;font-weight:800;display:flex;align-items:center;
 justify-content:center;flex:none}
body.vd-premium .pm-pp-nm{font-size:13.5px;font-weight:700;color:var(--ui-text);white-space:nowrap;
 overflow:hidden;text-overflow:ellipsis}
body.vd-premium .pm-pp-r{font-size:11.5px;color:var(--ui-text-3);white-space:nowrap;overflow:hidden;
 text-overflow:ellipsis}
body.vd-premium .pm-pp-s{margin-left:auto;font-size:10.5px;font-weight:800;letter-spacing:.6px;
 border-radius:2px;padding:1px 8px;background:var(--ui-surface-2);color:var(--ui-text-2);
 white-space:nowrap;flex:none}
body.vd-premium .pm-quotes{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));
 gap:0 24px}
body.vd-premium .pm-quote{margin:0;padding:14px 0;border-bottom:1px solid var(--ui-line);
 border-left:2px solid var(--ui-accent);padding-left:15px}
body.vd-premium .pm-quote p{margin:0;font-size:14px;color:var(--ui-text);line-height:1.62}
body.vd-premium .pm-quote cite{display:block;margin-top:6px;font-style:normal;font-size:11.5px;
 color:var(--ui-text-3);letter-spacing:.4px}
body.vd-premium .pm-tables{display:flex;flex-direction:column;gap:9px;overflow-x:auto}
body.vd-premium .pm-table{width:100%;border-collapse:collapse;font-size:12.5px}
body.vd-premium .pm-table th{text-align:left;font-size:11px;font-weight:800;color:var(--ui-text-2);
 letter-spacing:.5px;padding:8px 12px;border-bottom:2px solid var(--ui-accent);white-space:nowrap}
body.vd-premium .pm-table td{padding:9px 12px;color:var(--ui-text-2);border-bottom:1px solid var(--ui-line);
 line-height:1.5;vertical-align:top}
body.vd-premium .pm-table tr:last-child td{border-bottom:none}
body.vd-premium .pm-review .pm-rv-p{margin:0;font-size:13.5px;color:var(--ui-text-2);line-height:1.75}
body.vd-premium .pm-review .pm-rv-p+.pm-rv-p{margin-top:8px}
body.vd-premium .pm-mods{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));
 gap:0 24px}
body.vd-premium .pm-mod{padding:13px 0;border-bottom:1px solid var(--ui-line)}
body.vd-premium .pm-mod-h{font-size:14px;font-weight:800;color:var(--ui-text);margin-bottom:9px;
 display:flex;align-items:baseline;gap:9px}
body.vd-premium .pm-mod-n{font-size:10.5px;font-weight:800;color:var(--ui-accent-text);
 letter-spacing:1.2px}
body.vd-premium .pm-mod-l{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:6px}
body.vd-premium .pm-mod-l li{font-size:13px;color:var(--ui-text-2);line-height:1.55;padding-left:14px;
 position:relative}
body.vd-premium .pm-mod-l li:before{content:"";position:absolute;left:1px;top:8px;width:5px;height:5px;
 border-radius:1px;background:var(--ui-accent)}
body.vd-premium .ft{color:var(--ui-text-3);text-align:center;padding:22px 0 8px;font-size:11.5px;
 letter-spacing:2px}
"""

# ---------------------------------------------------------------------------
# 科技炫彩：深空底 + 青紫对撞 + 等宽数字
# ---------------------------------------------------------------------------
CYBER_LANG = """
body.vd-cyber{--ui-bg:#10131A;--ui-card:#171B24;--ui-surface:#1B2029;--ui-surface-2:#222833;
 --ui-line:#2B3240;--ui-line-2:#39424F;--ui-line-3:#4A5462;
 --ui-text:#E8EEF7;--ui-text-2:#AFBCCB;--ui-text-3:#94A2B2;--ui-text-4:#7E8C9C;
 --ui-accent:#22D3EE;--ui-accent-text:#67E8F9;--ui-accent-soft:#122C33;--ui-accent-line:#1D4A55;
 --ui-accent-2:#A78BFA;--ui-accent-2-text:#C4B5FD;--ui-accent-2-soft:#241E3A;
 --ui-accent-2-line:#3A2F5C;
 --ui-ok-text:#4ADE80;--ui-ok-soft:#122C1E;--ui-ok:#4ADE80;
 --ui-warn-text:#FBBF24;--ui-warn-soft:#302712;--ui-warn:#FBBF24;
 --ui-danger-text:#FB7185;--ui-danger-soft:#331821;--ui-danger:#FB7185;
 --ui-text-inv:#06121A;
 background:var(--ui-bg);color:var(--ui-text);
 font-variant-numeric:tabular-nums}
body.vd-cyber .wrap{max-width:1200px}
body.vd-cyber .hd{background:var(--ui-card);border:1px solid var(--ui-line);border-radius:10px;
 padding:22px 28px 20px;border-left:5px solid var(--ui-accent)}
body.vd-cyber .hd .hd-top{gap:9px}
body.vd-cyber .hd .kicker{color:var(--ui-accent-text);letter-spacing:3.4px;font-weight:800;
 font-size:11.5px;text-transform:uppercase;
 font-family:"SF Mono","JetBrains Mono",Menlo,Consolas,monospace}
body.vd-cyber .hd h1{color:var(--ui-text);font-size:27px;font-weight:800;letter-spacing:-.4px}
body.vd-cyber .hd .metabar span{background:#12161D;border:1px solid var(--ui-line-2);
 color:var(--ui-text-2);border-radius:4px;padding:3px 11px;font-size:11.5px;
 font-family:"SF Mono","JetBrains Mono",Menlo,Consolas,monospace}
body.vd-cyber .cy-blk{background:var(--ui-card);border:1px solid var(--ui-line);border-radius:9px;
 padding:16px 20px;margin-bottom:12px}
body.vd-cyber .cy-head{display:flex;align-items:center;gap:9px;margin-bottom:13px;
 padding-bottom:10px;border-bottom:1px solid var(--ui-line)}
body.vd-cyber .cy-head .cy-no{font-size:11px;font-weight:800;color:var(--ui-accent-text);
 font-family:"SF Mono","JetBrains Mono",Menlo,Consolas,monospace;letter-spacing:1px;
 padding:2px 8px;border:1px solid var(--ui-accent-line);border-radius:3px;flex:none}
body.vd-cyber .cy-head .cy-tit{font-size:14.5px;font-weight:800;color:var(--ui-text);margin:0;
 letter-spacing:.3px}
body.vd-cyber .cy-head .cy-cnt{margin-left:auto;font-size:11.5px;font-weight:700;color:var(--ui-text-3);
 font-family:"SF Mono","JetBrains Mono",Menlo,Consolas,monospace}
body.vd-cyber .cy-kpi-row{display:grid;grid-template-columns:repeat(auto-fit,minmax(168px,1fr));
 gap:9px;margin-bottom:12px}
body.vd-cyber .cy-kpi{background:#12161D;border:1px solid var(--ui-line);border-radius:8px;
 padding:13px 16px 12px;position:relative}
body.vd-cyber .cy-idx{font-size:10px;font-weight:800;color:var(--ui-accent-text);
 font-family:"SF Mono","JetBrains Mono",Menlo,Consolas,monospace;letter-spacing:1.4px;
 display:block;margin-bottom:5px}
body.vd-cyber .cy-vw{display:flex;align-items:baseline;gap:4px;flex-wrap:wrap}
body.vd-cyber .cy-v{font-size:28px;font-weight:800;color:var(--ui-accent-text);line-height:1.06;
 letter-spacing:-1px;font-family:"SF Mono","JetBrains Mono",Menlo,Consolas,monospace}
body.vd-cyber .cy-u{font-size:12px;font-weight:700;color:var(--ui-text-2)}
body.vd-cyber .cy-k{font-size:12px;font-weight:700;color:var(--ui-text-2);margin-top:5px}
body.vd-cyber .cy-charts{display:grid;grid-template-columns:1fr 1fr;gap:12px;align-items:start;
 margin-bottom:12px}
body.vd-cyber .cy-charts .chart{background:var(--ui-card);border-color:var(--ui-line)}
body.vd-cyber .cy-charts .chart .ct{color:var(--ui-accent-text);border-bottom-color:var(--ui-line);
 font-family:"SF Mono","JetBrains Mono",Menlo,Consolas,monospace}
body.vd-cyber .cy-charts .chart.wide{grid-column:1 / -1}
body.vd-cyber .cy-cmp{display:flex;flex-direction:column;gap:10px}
body.vd-cyber .cy-matrix{display:grid;grid-template-columns:1fr 1fr;gap:10px}
body.vd-cyber .cy-side{background:#12161D;border:1px solid var(--ui-line);border-radius:8px;
 padding:13px 15px}
body.vd-cyber .cy-side.s-a{border-top:2px solid var(--ui-accent)}
body.vd-cyber .cy-side.s-b{border-top:2px solid var(--ui-accent-2)}
body.vd-cyber .cy-s-tag{font-size:10px;font-weight:800;letter-spacing:2px;color:var(--ui-text-4);
 font-family:"SF Mono","JetBrains Mono",Menlo,Consolas,monospace;margin-bottom:5px}
body.vd-cyber .cy-side.s-a .cy-s-tag{color:var(--ui-accent-text)}
body.vd-cyber .cy-side.s-b .cy-s-tag{color:var(--ui-accent-2-text)}
body.vd-cyber .cy-s-name{font-size:14px;font-weight:800;color:var(--ui-text);margin-bottom:9px}
body.vd-cyber .cy-s-list{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:6px}
body.vd-cyber .cy-s-list li{font-size:13px;color:var(--ui-text-2);line-height:1.55;padding-left:15px;
 position:relative}
body.vd-cyber .cy-s-list li:before{content:">";position:absolute;left:2px;top:0;color:var(--ui-accent);
 font-family:"SF Mono",monospace;font-size:11px;font-weight:700}
body.vd-cyber .cy-side.s-b .cy-s-list li:before{color:var(--ui-accent-2)}
body.vd-cyber .cy-matrix-grid{display:grid;grid-template-columns:repeat(2,1fr);gap:1px;
 background:var(--ui-line);border:1px solid var(--ui-line);border-radius:8px;overflow:hidden}
body.vd-cyber .cy-mx-c{background:var(--ui-card);padding:13px 14px}
body.vd-cyber .cy-mx-q{font-size:12px;font-weight:800;color:var(--ui-accent-text);margin-bottom:8px;
 font-family:"SF Mono","JetBrains Mono",Menlo,Consolas,monospace;letter-spacing:.6px}
body.vd-cyber .cy-mx-list{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:5px}
body.vd-cyber .cy-mx-list li{font-size:12.5px;color:var(--ui-text-2);line-height:1.5;padding-left:13px;
 position:relative}
body.vd-cyber .cy-mx-list li:before{content:"";position:absolute;left:1px;top:7px;width:4px;height:4px;
 border-radius:50%;background:var(--ui-accent)}
body.vd-cyber .cy-flow{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:8px}
body.vd-cyber .cy-fc-n{display:flex;align-items:center;gap:8px;background:#12161D;
 border:1px solid var(--ui-line);border-radius:7px;padding:9px 13px;flex:1 1 140px;min-width:0}
body.vd-cyber .cy-fc-i{width:21px;height:21px;border-radius:4px;background:var(--ui-accent-soft);
 color:var(--ui-accent-text);font-size:10.5px;font-weight:800;display:flex;align-items:center;
 justify-content:center;flex:none;font-family:"SF Mono","JetBrains Mono",Menlo,monospace}
body.vd-cyber .cy-fc-t{font-size:13px;font-weight:600;color:var(--ui-text);line-height:1.45}
body.vd-cyber .cy-timeline{list-style:none;margin:0;padding:0;display:grid;
 grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}
body.vd-cyber .cy-tl-i{position:relative;padding:12px 13px;background:#12161D;
 border:1px solid var(--ui-line);border-radius:7px;border-left:2px solid var(--ui-accent)}
body.vd-cyber .cy-tl-when{font-size:11px;font-weight:800;color:var(--ui-accent-text);
 font-family:"SF Mono","JetBrains Mono",Menlo,monospace;letter-spacing:.6px;margin-bottom:4px}
body.vd-cyber .cy-tl-what{display:flex;flex-wrap:wrap;gap:5px 10px;align-items:baseline}
body.vd-cyber .cy-tl-ms{font-size:13px;color:var(--ui-text);font-weight:600;line-height:1.5}
body.vd-cyber .cy-tl-meta{display:flex;flex-wrap:wrap;gap:4px 12px;margin-top:5px;width:100%}
body.vd-cyber .cy-tm{display:inline-flex;align-items:center;gap:4px;font-size:11.5px;
 color:var(--ui-text-3)}
body.vd-cyber .cy-dec-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(290px,1fr));
 gap:9px}
body.vd-cyber .cy-dec{display:flex;gap:10px;background:#12161D;border:1px solid var(--ui-line);
 border-radius:7px;padding:12px 14px;border-left:2px solid var(--ui-accent-2)}
body.vd-cyber .cy-dc-mark{width:24px;height:24px;border-radius:5px;background:var(--ui-ok-soft);
 color:var(--ui-ok-text);display:flex;align-items:center;justify-content:center;flex:none}
body.vd-cyber .cy-dc-body{flex:1;min-width:0}
body.vd-cyber .cy-dc-t{margin:0;font-size:13.5px;font-weight:600;color:var(--ui-text);line-height:1.58}
body.vd-cyber .cy-dc-meta{display:flex;flex-wrap:wrap;gap:5px 14px;margin-top:6px}
body.vd-cyber .cy-dm{display:inline-flex;align-items:center;gap:5px;font-size:11.5px;
 color:var(--ui-text-3);font-family:"SF Mono","JetBrains Mono",Menlo,monospace}
body.vd-cyber .cy-todo-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));
 gap:9px}
body.vd-cyber .cy-todo{background:#12161D;border:1px solid var(--ui-line);border-radius:7px;
 padding:11px 14px;position:relative}
body.vd-cyber .cy-pri{position:absolute;right:12px;top:11px;font-size:10px;font-weight:800;
 letter-spacing:.6px;border-radius:3px;padding:1px 8px;
 font-family:"SF Mono","JetBrains Mono",Menlo,monospace}
body.vd-cyber .cy-pri.p-高{background:var(--ui-danger-soft);color:var(--ui-danger-text)}
body.vd-cyber .cy-pri.p-中{background:var(--ui-warn-soft);color:var(--ui-warn-text)}
body.vd-cyber .cy-pri.p-低{background:var(--ui-surface-2);color:var(--ui-text-2)}
body.vd-cyber .cy-tt{margin:0;padding-right:48px;font-size:13px;font-weight:600;color:var(--ui-text);
 line-height:1.55}
body.vd-cyber .cy-tm-row{display:flex;flex-wrap:wrap;gap:4px 12px;margin-top:6px}
body.vd-cyber .cy-tm{display:inline-flex;align-items:center;gap:4px;font-size:11.5px;
 color:var(--ui-text-3);font-family:"SF Mono","JetBrains Mono",Menlo,monospace}
body.vd-cyber .cy-risk{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:7px}
body.vd-cyber .cy-rk-i{display:flex;gap:10px;background:#12161D;border:1px solid var(--ui-line);
 border-left:2px solid var(--ui-text-4);border-radius:7px;padding:11px 13px}
body.vd-cyber .cy-rk-i.lv-高{border-left-color:var(--ui-danger)}
body.vd-cyber .cy-rk-i.lv-中{border-left-color:var(--ui-warn)}
body.vd-cyber .cy-rk-i.lv-低{border-left-color:var(--ui-ok)}
body.vd-cyber .cy-rk-ic{width:22px;height:22px;border-radius:5px;background:var(--ui-surface-2);
 color:var(--ui-text-3);display:flex;align-items:center;justify-content:center;flex:none}
body.vd-cyber .cy-rk-i.lv-高 .cy-rk-ic{background:var(--ui-danger-soft);color:var(--ui-danger-text)}
body.vd-cyber .cy-rk-i.lv-中 .cy-rk-ic{background:var(--ui-warn-soft);color:var(--ui-warn-text)}
body.vd-cyber .cy-rk-b{flex:1;min-width:0}
body.vd-cyber .cy-rk-t{margin:0;font-size:13px;color:var(--ui-text);line-height:1.55}
body.vd-cyber .cy-rk-m{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-top:5px}
body.vd-cyber .cy-rv{font-size:10px;font-weight:800;letter-spacing:.6px;border-radius:3px;padding:1px 8px;
 font-family:"SF Mono","JetBrains Mono",Menlo,monospace}
body.vd-cyber .cy-rv.lv-高{background:var(--ui-danger-soft);color:var(--ui-danger-text)}
body.vd-cyber .cy-rv.lv-中{background:var(--ui-warn-soft);color:var(--ui-warn-text)}
body.vd-cyber .cy-rv.lv-低{background:var(--ui-ok-soft);color:var(--ui-ok-text)}
body.vd-cyber .cy-ro{display:inline-flex;align-items:center;gap:4px;font-size:11.5px;
 color:var(--ui-text-3);font-family:"SF Mono","JetBrains Mono",Menlo,monospace}
body.vd-cyber .cy-qa{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:8px}
body.vd-cyber .cy-qa-i{background:#12161D;border:1px solid var(--ui-line);border-radius:7px;
 padding:12px 14px}
body.vd-cyber .cy-qa-row{display:flex;gap:10px}
body.vd-cyber .cy-qa-row.cy-a{margin-top:9px;padding-top:9px;border-top:1px dashed var(--ui-line-2)}
body.vd-cyber .cy-q-tag{width:21px;height:21px;border-radius:4px;background:var(--ui-accent-soft);
 color:var(--ui-accent-text);font-size:11px;font-weight:800;display:flex;align-items:center;
 justify-content:center;flex:none;font-family:"SF Mono",monospace}
body.vd-cyber .cy-qa-row.cy-a .cy-q-tag{background:var(--ui-ok-soft);color:var(--ui-ok-text)}
body.vd-cyber .cy-q-b{flex:1;min-width:0}
body.vd-cyber .cy-q-t{margin:0;font-size:13px;color:var(--ui-text);line-height:1.58}
body.vd-cyber .cy-qa-row.cy-a .cy-q-t{color:var(--ui-text-2)}
body.vd-cyber .cy-q-who{display:inline-block;margin-top:5px;font-size:11.5px;font-weight:700;
 color:var(--ui-text-3);font-family:"SF Mono","JetBrains Mono",Menlo,monospace}
body.vd-cyber .cy-people{list-style:none;margin:0;padding:0;display:grid;
 grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:8px}
body.vd-cyber .cy-pp-i{display:flex;align-items:center;gap:9px;background:#12161D;
 border:1px solid var(--ui-line);border-radius:7px;padding:9px 12px;min-width:0}
body.vd-cyber .cy-pp-av{width:27px;height:27px;border-radius:5px;background:var(--ui-accent-soft);
 color:var(--ui-accent-text);font-size:12.5px;font-weight:800;display:flex;align-items:center;
 justify-content:center;flex:none;font-family:"SF Mono",monospace}
body.vd-cyber .cy-pp-nm{font-size:13px;font-weight:700;color:var(--ui-text);white-space:nowrap;
 overflow:hidden;text-overflow:ellipsis}
body.vd-cyber .cy-pp-r{font-size:11.5px;color:var(--ui-text-3);white-space:nowrap;overflow:hidden;
 text-overflow:ellipsis}
body.vd-cyber .cy-pp-s{margin-left:auto;font-size:10px;font-weight:800;letter-spacing:.6px;
 border-radius:3px;padding:1px 7px;background:var(--ui-surface-2);color:var(--ui-text-2);
 white-space:nowrap;flex:none;font-family:"SF Mono","JetBrains Mono",Menlo,monospace}
body.vd-cyber .cy-agenda{list-style:none;margin:0;padding:0;display:grid;
 grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:8px}
body.vd-cyber .cy-ag-i{display:flex;gap:9px;align-items:flex-start;background:#12161D;
 border:1px solid var(--ui-line);border-radius:7px;padding:10px 12px}
body.vd-cyber .cy-ag-n{width:5px;height:5px;border-radius:1px;background:var(--ui-accent);margin-top:8px;
 flex:none}
body.vd-cyber .cy-ag-b{flex:1;min-width:0;display:flex;flex-wrap:wrap;gap:6px;align-items:baseline}
body.vd-cyber .cy-ag-t{font-size:12.5px;font-weight:700;color:var(--ui-text)}
body.vd-cyber .cy-ag-r{font-size:12px;color:var(--ui-text-2)}
body.vd-cyber .cy-ag-o{display:inline-flex;align-items:center;gap:4px;font-size:11px;
 color:var(--ui-text-3);font-family:"SF Mono","JetBrains Mono",Menlo,monospace}
body.vd-cyber .cy-tables{display:flex;flex-direction:column;gap:9px;overflow-x:auto}
body.vd-cyber .cy-table{width:100%;border-collapse:collapse;font-size:12.5px;
 font-family:"SF Mono","JetBrains Mono",Menlo,monospace}
body.vd-cyber .cy-table th{text-align:left;font-size:11.5px;font-weight:800;color:var(--ui-accent-text);
 letter-spacing:1px;padding:8px 12px;border-bottom:1px solid var(--ui-line-2);white-space:nowrap}
body.vd-cyber .cy-table td{padding:8px 12px;color:var(--ui-text-2);border-bottom:1px solid var(--ui-line);
 line-height:1.5;vertical-align:top}
body.vd-cyber .cy-table tr:last-child td{border-bottom:none}
body.vd-cyber .cy-review .cy-rv-p{margin:0;font-size:13.5px;color:var(--ui-text-2);line-height:1.72}
body.vd-cyber .cy-review .cy-rv-p+.cy-rv-p{margin-top:7px}
body.vd-cyber .ft{color:var(--ui-text-3);text-align:center;padding:18px 0 4px;font-size:11px;
 letter-spacing:1.6px;font-family:"SF Mono","JetBrains Mono",Menlo,monospace}
body.vd-cyber .chart{background:var(--ui-card);border-color:var(--ui-line)}
@media(max-width:760px){body.vd-cyber .cy-charts,body.vd-cyber .cy-matrix,
 body.vd-cyber .cy-matrix-grid{grid-template-columns:1fr}}
"""

# ★ 各风格的 CSS 只用新的「视觉语言」层（*_LANG）。
#   旧的 CLASSIC_CSS / REPORT_CSS / ... 常量仍在文件里（兼容性），
#   但不再拼进输出 —— 它们含重投影 / 光晕 / 渐变 / 10px 小字，
#   与「零渐变 · 零光晕 · 零重投影」的审美约束冲突。
# ★★ 2026-12-06：★ 企业纪要风格（★ 复刻微信会议录音纪要的排版）
from style_enterprise import ENTERPRISE_LANG, ENTERPRISE_TOKENS  # noqa: E402

CSS_BY_STYLE = {
    "classic": CLASSIC_LANG,
    "enterprise": ENTERPRISE_TOKENS + ENTERPRISE_LANG,
    "report": REPORT_LANG,
    "analysis": ANALYSIS_LANG,
    "brief": BRIEF_LANG,
    "apple": APPLE_LANG,
    "dark": DARK_LANG,
    "magazine": MAGAZINE_LANG,
    "premium": PREMIUM_LANG,
    "cyber": CYBER_LANG,
}


def get_css(style):
    """风格 CSS = 文字令牌 + 组件层 + 风格视觉语言。"""
    return TOKEN_CSS + COMPONENT_CSS + CSS_BY_STYLE.get(style, CLASSIC_LANG)
