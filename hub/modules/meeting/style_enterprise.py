# -*- coding: utf-8 -*-
"""★ 企业纪要版式（★ 复刻微信会议录音纪要的排版语言）

★★★ 设计来源（2026-12-06 · 用户给了两个微信录音纪要链接）
    https://r.qq.com/wetype/voicerecorder?share_token=shr-39fG...
    https://r.qq.com/wetype/voicerecorder?share_token=shr-3FjJ...
★ ★ 抓取方式：★ 外壳页只放 iframe → ★ 真正内容在
    `https://r.qq.com/wetype/api/getVoiceRecorderFrame?share_token=...`
★ ★ 从里面提取出**完整的设计系统**（★ 116 个组件类 + 配色变量 + SVG 画法）

★★★ 微信那套的核心特点（★ 本模块逐条复刻）
    ① **浅色纸感底**（`--page-bg:#eef4f8`）+ 白色卡片浮起
    ② **hero 抬头**：eyebrow 小标 + h1 主标 + 摘要 + 标签行
    ③ **part 分区**：编号 + 小标 + h2 + 细分隔线
    ④ **card 卡片**：白底 + 1px 边 + 14px 圆角 + 极轻投影
    ⑤ **figure 示意图**：★ **纯手写 SVG**（节点矩形 + 箭头 + 状态色）
       + figcaption 文字说明（★ 这就是用户说的「示意图、图表层次感」）
    ⑥ **kpi / 指标**：大数字 + 小标签
    ⑦ **plist / rlist / ck 清单**：不同语义的列表样式
    ⑧ **insight 洞察**：accent 底 + 3px 左条
    ⑨ **票据 bill / 对垒 duel-card**：特殊卡片

★ ★ **本模块只做「亮色」**（★ 用户原话：「现在这个是深色的，我们做浅色色系就行」）
★ ★ 硬约束（★ 与工作台统一）：★ 零渐变、零光晕、零毛玻璃、零重投影
"""
from __future__ import annotations

# ===========================================================================
# 配色（★ 直接取自微信那套的亮色变量，★ 但换成工作台的文字令牌体系）
# ===========================================================================

ENTERPRISE_TOKENS = """
/* ===========================================================================
 * 企业纪要 · 配色令牌（★ 复刻微信录音纪要的亮色系）
 * =========================================================================== */
body.vd-enterprise{
  /* —— 纸感底 —— */
  --page-bg:#EEF4F8;
  --surface:#FFFFFF;
  --surface-2:#F5F9FB;
  --paper:#FFFDF8;

  /* —— 文字 —— */
  --text:#16242E;
  --muted:#5B6B77;

  /* —— 主色（青蓝）—— */
  --acc:#0B7FA6;
  --acc-2:#0A9BC4;
  --acc-soft:rgba(11,127,166,.09);
  --on-acc:#FFFFFF;

  /* —— 描边 —— */
  --bd:#D9E5ED;
  --bd-strong:#A9C2D1;

  /* —— 语义 —— */
  --good:#0E7A52;
  --good-soft:rgba(14,122,82,.10);
  --bad:#C0392B;
  --bad-soft:rgba(192,57,43,.10);
  --warn:#AD5A10;
  --warn-soft:rgba(173,90,16,.11);

  /* —— 圆角 / 投影（★ 极轻，★ 不要重投影）—— */
  --r:14px;
  --r-sm:10px;
  --r-xs:8px;
  --sh:0 1px 2px rgba(22,36,46,.05), 0 10px 28px -22px rgba(22,36,46,.28);
  --sh-sm:0 1px 2px rgba(22,36,46,.05);

  /* —— 字体 —— */
  --sans:-apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;
  --mono:ui-monospace,SFMono-Regular,"SF Mono",Menlo,Consolas,monospace;
}
"""


# ===========================================================================
# 版式（★ 复刻微信那套的组件）
# ===========================================================================

ENTERPRISE_LANG = """
/* ===========================================================================
 * 企业纪要 · 版式语言
 * =========================================================================== */
body.vd-enterprise{
  background:var(--page-bg);
  color:var(--text);
  font-family:var(--sans);
  line-height:1.72;
  font-size:15px;
  -webkit-font-smoothing:antialiased;
}
body.vd-enterprise .wrap{max-width:880px;margin:0 auto;padding:26px 16px 72px}

/* ---------- ① hero 抬头 ---------- */
body.vd-enterprise .hero{
  position:relative;padding:6px 2px 24px;
  border-bottom:1px solid var(--bd);margin-bottom:26px;
}
body.vd-enterprise .hero-eyebrow{
  font-family:var(--mono);font-size:11.5px;font-weight:700;
  letter-spacing:3px;color:var(--acc);
}
body.vd-enterprise .hero h1{
  font-size:31px;line-height:1.32;margin:14px 0 10px;font-weight:700;
  letter-spacing:-.3px;position:relative;
}
body.vd-enterprise .hero-sub{
  font-size:15.5px;line-height:1.72;color:var(--muted);max-width:760px;
}
body.vd-enterprise .hero-meta{
  margin-top:16px;display:flex;flex-wrap:wrap;gap:8px;
}
body.vd-enterprise .hero-chip{
  font-size:12.5px;color:var(--muted);background:var(--surface);
  border:1px solid var(--bd);border-radius:999px;padding:5px 12px;
}
body.vd-enterprise .hero-chip b{color:var(--text);font-weight:700;}

/* ---------- ② part 分区 ---------- */
body.vd-enterprise .part{margin:0 0 30px}
body.vd-enterprise .part-head{
  display:flex;align-items:center;gap:12px;margin-bottom:16px;
  padding-bottom:10px;border-bottom:1px solid var(--bd);
}
body.vd-enterprise .part-mark{
  width:26px;height:26px;border-radius:var(--r-xs);flex:0 0 auto;
  background:var(--acc-soft);color:var(--acc);
  display:inline-flex;align-items:center;justify-content:center;
  font-size:12.5px;font-weight:800;font-family:var(--mono);
}
body.vd-enterprise .part-eyebrow{
  font-family:var(--mono);font-size:11.5px;font-weight:700;
  letter-spacing:3px;color:var(--acc);
}
body.vd-enterprise .part-head h2{font-size:22px;font-weight:700;line-height:1.3}

/* ---------- ③ card 卡片（★ 纸感浮起）---------- */
body.vd-enterprise .card{
  background:var(--surface);border:1px solid var(--bd);
  border-radius:var(--r);padding:26px 28px 22px;margin-bottom:18px;
  box-shadow:var(--sh);
}
body.vd-enterprise .card .card-t{
  font-size:16px;font-weight:700;line-height:1.42;margin:0 0 10px;
}
body.vd-enterprise .card p{margin:0 0 10px;font-size:14.5px;line-height:1.78}
body.vd-enterprise .card p:last-child{margin-bottom:0}

/* ---------- ④ figure 示意图（★ 手写 SVG）---------- */
body.vd-enterprise figure{margin:16px 0 6px}
body.vd-enterprise figure svg{
  display:block;max-width:100%;height:auto;margin-inline:auto;
  background:var(--surface);border:1px solid var(--bd);
  border-radius:var(--r-sm);padding:10px;
}
body.vd-enterprise figcaption{
  font-size:13px;color:var(--muted);line-height:1.7;
  margin-top:10px;padding:10px 12px;
  background:var(--surface-2);border:1px solid var(--bd);
  border-radius:var(--r-xs);
}

/* SVG 通用（★ 复刻微信那套的类名） */
body.vd-enterprise svg .fn{fill:var(--surface-2);stroke:var(--bd);stroke-width:1.5}
body.vd-enterprise svg .fn-q{stroke:var(--warn)}
body.vd-enterprise svg .fn-ok{fill:var(--good)}
body.vd-enterprise svg .fn-bad{fill:var(--bad)}
body.vd-enterprise svg .ft{
  font-family:var(--sans);font-size:15px;font-weight:700;fill:var(--text);
}
body.vd-enterprise svg .ft-inv{fill:#FFFFFF}
body.vd-enterprise svg .fl{stroke:var(--muted);stroke-width:1.6;fill:none}
body.vd-enterprise svg .fl-red{stroke:var(--bad);stroke-width:1.6;fill:none}
body.vd-enterprise svg .fs{font-family:var(--sans);font-size:13px;fill:var(--muted)}
body.vd-enterprise svg .fs-ok{fill:var(--good)}
body.vd-enterprise svg .fs-bad{fill:var(--bad)}

/* ---------- ⑤ KPI 指标条 ---------- */
body.vd-enterprise .kpis{
  display:grid;grid-template-columns:repeat(auto-fit,minmax(148px,1fr));
  gap:12px;margin:16px 0 6px;
}
body.vd-enterprise .kpi{
  background:var(--surface);border:1px solid var(--bd);
  border-radius:var(--r-sm);padding:14px 16px;box-shadow:var(--sh-sm);
}
body.vd-enterprise .kpi .k-l{
  font-size:12px;color:var(--muted);letter-spacing:.3px;
}
body.vd-enterprise .kpi .k-v{
  font-size:26px;font-weight:800;line-height:1.24;margin-top:4px;
  font-variant-numeric:tabular-nums;letter-spacing:-.5px;
}
body.vd-enterprise .kpi .k-s{font-size:12px;color:var(--muted);margin-top:3px}
body.vd-enterprise .kpi .k-v.ok{color:var(--good)}
body.vd-enterprise .kpi .k-v.bad{color:var(--bad)}
body.vd-enterprise .kpi .k-v.warn{color:var(--warn)}
body.vd-enterprise .kpi .k-v.acc{color:var(--acc)}

/* ---------- ⑥ 清单（plist / rlist / ck）---------- */
body.vd-enterprise .plist{list-style:none;margin-top:8px;padding:0}
body.vd-enterprise .plist li{
  position:relative;padding:8px 0 8px 18px;font-size:14px;
  border-top:1px solid var(--bd);
}
body.vd-enterprise .plist li:first-child{border-top:0}
body.vd-enterprise .plist li::before{
  content:"";position:absolute;left:2px;top:16px;
  width:5px;height:5px;border-radius:50%;background:var(--acc);
}
body.vd-enterprise .rlist{list-style:none;margin-top:6px;padding:0}
body.vd-enterprise .rlist li{
  position:relative;padding:10px 0 10px 20px;font-size:14px;
  border-top:1px solid var(--bd);
}
body.vd-enterprise .rlist li:first-child{border-top:0}
body.vd-enterprise .rlist li::before{
  content:"";position:absolute;left:3px;top:17px;
  width:6px;height:6px;border-radius:2px;background:var(--good);
}
body.vd-enterprise .ck{
  margin:12px 0 0;padding:0;list-style:none;display:grid;gap:8px;
}
body.vd-enterprise .ck li{
  position:relative;padding:10px 12px 10px 42px;
  background:var(--surface-2);border:1px solid var(--bd);
  border-radius:var(--r-sm);font-size:14px;line-height:1.68;
}
body.vd-enterprise .ck li::before{
  content:"";position:absolute;left:14px;top:15px;
  width:14px;height:14px;border-radius:4px;
  border:1.5px solid var(--bd-strong);background:var(--surface);
}
body.vd-enterprise .ck li.yes::before{
  background:var(--good);border-color:var(--good);
}
body.vd-enterprise .ck li.no::before{
  background:var(--bad);border-color:var(--bad);
}
body.vd-enterprise .ck li.next::before{
  background:var(--surface);border-color:var(--acc);
}
body.vd-enterprise .ck li b{font-weight:700}

/* ---------- ⑦ insight 洞察 ---------- */
body.vd-enterprise .insight{
  background:var(--acc-soft);border-left:3px solid var(--acc);
  border-radius:0 var(--r-sm) var(--r-sm) 0;
  padding:11px 14px;font-size:13.5px;line-height:1.72;margin:6px 0 10px;
}
body.vd-enterprise .insight b{color:var(--acc)}

/* ---------- ⑧ 标签 / 徽章 ---------- */
body.vd-enterprise .eyebrow{
  display:inline-block;font-size:12.5px;font-weight:600;letter-spacing:.08em;
  color:var(--acc);background:var(--acc-soft);
  border:1px solid var(--bd);border-radius:999px;padding:3px 11px;
}
body.vd-enterprise .ch-chip{
  display:inline-block;font-size:11.5px;font-weight:700;padding:2px 10px;
  border-radius:999px;background:var(--acc-soft);color:var(--acc);
}
body.vd-enterprise .mchip{
  display:inline-flex;align-items:center;gap:5px;
  font-size:12px;color:var(--muted);
  border:1px solid var(--bd);background:var(--surface);
  border-radius:999px;padding:4px 11px;
}
body.vd-enterprise .mchip b{color:var(--text);font-weight:700}
body.vd-enterprise .obadge{
  display:inline-flex;width:24px;height:24px;border-radius:8px;
  background:var(--acc-soft);color:var(--acc);
  align-items:center;justify-content:center;font-size:12px;font-weight:800;
}

/* ---------- ⑨ 对垒双卡 ---------- */
body.vd-enterprise .duel{
  display:grid;gap:10px;grid-template-columns:1fr;
}
@media(min-width:720px){
  body.vd-enterprise .duel{grid-template-columns:1fr 1fr}
}
body.vd-enterprise .duel-card{
  border:1px solid var(--bd);border-radius:12px;padding:14px 16px;
  background:var(--surface-2);min-width:0;
}
body.vd-enterprise .duel-card.now{border-top:4px solid var(--good)}
body.vd-enterprise .duel-card.prop{border-top:4px solid var(--acc)}
body.vd-enterprise .duel-card p{margin:6px 0 0;font-size:13.5px;line-height:1.7}
body.vd-enterprise .dc-tag{
  display:inline-block;font-size:11px;font-weight:700;
  padding:2px 8px;border-radius:999px;
  background:var(--surface);border:1px solid var(--bd);color:var(--muted);
}
body.vd-enterprise .dc-price{
  font-family:var(--mono);font-size:24px;font-weight:800;margin:6px 0 4px;
  letter-spacing:-.5px;
}

/* ---------- ⑩ 票据 ---------- */
body.vd-enterprise .bill{
  position:relative;background:var(--paper);border:1px solid var(--bd);
  border-radius:var(--r);padding:20px 20px 26px;max-width:420px;
}
body.vd-enterprise .bill::before,
body.vd-enterprise .bill::after{
  content:"";position:absolute;width:16px;height:16px;border-radius:50%;
  background:var(--page-bg);border:1px solid var(--bd);top:5px;
}
body.vd-enterprise .bill::before{left:-9px}
body.vd-enterprise .bill::after{right:-9px}
body.vd-enterprise .bill-head{
  display:flex;justify-content:space-between;align-items:baseline;
  border-bottom:1px dashed var(--bd);padding-bottom:10px;
}
body.vd-enterprise .bill-head .mono{
  font-family:var(--mono);font-size:10.5px;letter-spacing:2px;color:var(--muted);
}
body.vd-enterprise .bill-row{
  display:flex;justify-content:space-between;gap:12px;
  padding:9px 0;border-bottom:1px dashed var(--bd);font-size:13.5px;
}
body.vd-enterprise .bill-row span{color:var(--muted)}
body.vd-enterprise .bill-row b{font-weight:700;text-align:right}
body.vd-enterprise .bill-stamp{
  margin-top:12px;text-align:center;font-size:11.5px;color:var(--muted);
  letter-spacing:1px;
}

/* ---------- ⑪ 行动清单 ---------- */
body.vd-enterprise .act{
  margin-top:14px;display:inline-flex;align-items:center;gap:8px;
  flex-wrap:wrap;background:var(--good-soft);color:var(--good);
  border:1px solid var(--good);border-radius:999px;
  padding:6px 14px;font-size:13px;font-weight:600;
}
body.vd-enterprise .agenda{
  margin-top:14px;display:flex;flex-wrap:wrap;align-items:center;gap:6px;
  font-size:12.5px;color:var(--muted);
}
body.vd-enterprise .ag-step{
  border:1px solid var(--bd);background:var(--surface);
  border-radius:8px;padding:4px 10px;
}
body.vd-enterprise .ag-step.now{
  color:var(--warn);border-color:var(--warn);
  background:var(--warn-soft);font-weight:700;
}

/* ---------- ⑫ KV 键值行 ---------- */
body.vd-enterprise .kv{
  display:flex;justify-content:space-between;gap:12px;
  padding:7px 0;border-top:1px dashed var(--bd);font-size:13.5px;
}
body.vd-enterprise .kv span{color:var(--muted)}
body.vd-enterprise .kv b{font-weight:600;text-align:right}

/* ---------- ⑬ 表格 ---------- */
body.vd-enterprise table{
  width:100%;border-collapse:collapse;font-size:13.5px;
}
body.vd-enterprise th,body.vd-enterprise td{
  padding:9px 10px;text-align:left;border-bottom:1px solid var(--bd);
  vertical-align:top;
}
body.vd-enterprise th{
  background:var(--surface-2);font-weight:700;font-size:12.5px;
  color:var(--muted);letter-spacing:.3px;
}
body.vd-enterprise td:first-child{
  color:var(--muted);font-size:12.5px;white-space:nowrap;
}
body.vd-enterprise td.up{background:var(--good-soft);color:var(--good);font-weight:600}
body.vd-enterprise td.down{background:var(--bad-soft);color:var(--bad);font-weight:600}

/* ---------- ⑭ 段落 / 引文 ---------- */
body.vd-enterprise .lead{
  font-size:16.5px;line-height:1.76;color:var(--text);
  border-left:3px solid var(--acc);padding-left:16px;margin:0 0 18px;
}
body.vd-enterprise .mut{color:var(--muted);font-size:13.5px}
body.vd-enterprise .mono{font-family:var(--mono)}
body.vd-enterprise .followup{
  margin-top:16px;padding-top:12px;
  border-top:1px dashed var(--bd);font-size:13px;color:var(--muted);
}
body.vd-enterprise .note{
  margin-top:16px;padding-top:12px;
  border-top:1px dashed var(--bd);font-size:13px;color:var(--muted);
}

/* ---------- ⑮ 打印 ---------- */
@media print{
  body.vd-enterprise{background:#fff}
  body.vd-enterprise .card{box-shadow:none}
  body.vd-enterprise figure svg{border-color:#ddd}
}
"""
