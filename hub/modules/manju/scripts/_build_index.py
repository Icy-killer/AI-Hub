#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""重建 manju/templates/index.html：扁平素白 + 流水线主视图。

★ 用「拼装」方式，不整文件盲写：
  - 新的 <style>（扁平素白）
  - 新的 body（含新建项目表单 + 流水线视图）
  - 旧的 <script>（原样保留，保证原有逻辑不报错）
  - 新的 manju-pipeline.js
"""
from __future__ import annotations

import re
from pathlib import Path

TPL = Path(__file__).resolve().parent.parent / "templates"
INDEX = TPL / "index.html"

src = INDEX.read_text(encoding="utf-8")

# ---- 取旧 <script> 块（771..1676 行的内容，按标记定位更稳）----
m = re.search(r"<script>\nconst \$ = \(s, r\).*?\n</script>", src, re.S)
if not m:
    raise SystemExit("找不到旧 script 块")
OLD_SCRIPT = m.group(0)

# ---- 取尾部 V5 运行时脚本 ----
m2 = re.search(r"<script>\n\(function \(\) \{\n  if \(!window\.V5\).*?\n</script>", src, re.S)
OLD_TAIL = m2.group(0) if m2 else ""

# ================================================================ CSS

CSS = r"""
/* ============================================================
   ★ 本地漫剧 · 扁平素白
   —— 零渐变 / 零光晕 / 零毛玻璃 / 零重投影
   —— 文字色一律用文字版令牌
   ============================================================ */
:root{
  --bg1:var(--ui-bg); --bg2:var(--ui-bg);
  --accent:var(--ui-accent); --accent-lo:var(--ui-accent-lo);
  --ink:var(--ui-text); --ink2:var(--ui-text-2);
  --muted:var(--ui-text-3); --dim:var(--ui-text-4);
  --panel:var(--ui-surface); --panel2:var(--ui-surface-2);
  --line:var(--ui-line); --line2:var(--ui-line-2);
  --ok:var(--ui-ok); --warn:var(--ui-warn); --bad:var(--ui-err);
  --r:var(--ui-r); --ease:var(--ui-ease);
  --accent-a08:color-mix(in srgb, var(--ui-accent) 8%, transparent);
  --accent-a12:color-mix(in srgb, var(--ui-accent) 12%, transparent);
  --accent-a16:color-mix(in srgb, var(--ui-accent) 16%, transparent);
  --ok-a12:color-mix(in srgb, var(--ui-ok) 12%, transparent);
  --warn-a12:color-mix(in srgb, var(--ui-warn) 12%, transparent);
  --bad-a12:color-mix(in srgb, var(--ui-err) 12%, transparent);
}
*{box-sizing:border-box;margin:0;padding:0}
html,body{height:100%}
body{
  font:14px/1.6 -apple-system,BlinkMacSystemFont,"PingFang SC","Helvetica Neue",sans-serif;
  color:var(--ink); background:var(--bg2); overflow:hidden;
}
body::before,body::after{display:none !important}
.v5-backdrop,.v5-grid,.v5-vignette,.v5-glow{display:none !important}
.wrap{position:relative;z-index:1;height:100%;display:flex;flex-direction:column}

/* ---------- 顶栏 ---------- */
header{
  display:flex;align-items:center;gap:12px;padding:12px 20px;
  border-bottom:1px solid var(--line); background:var(--ui-surface);
}
.brand{display:flex;align-items:center;gap:10px;min-width:0}
.logo{
  width:34px;height:34px;border-radius:8px;flex:none;
  background:var(--accent-a12); color:var(--ui-accent-text);
  display:grid;place-items:center; border:1px solid var(--line);
}
.logo .ico{stroke-width:1.7}
.brand h1{font-size:16px;font-weight:640;white-space:nowrap;color:var(--ink)}
.brand .sub{font-size:11.5px;color:var(--muted);white-space:nowrap}
.spacer{flex:1}
.pill{
  display:inline-flex;align-items:center;gap:6px;padding:5px 11px;border-radius:7px;
  background:var(--ui-surface-2);border:1px solid var(--line);
  font-size:12px;color:var(--muted);white-space:nowrap;
}
.dot{width:7px;height:7px;border-radius:50%;background:var(--dim);flex:none}
.dot.on{background:var(--ok)}
.dot.off{background:var(--bad)}
.dot.warn{background:var(--warn)}

button.act,.btn{
  display:inline-flex;align-items:center;gap:6px;
  padding:7px 13px;border-radius:8px;cursor:pointer;font-size:12.5px;
  background:var(--ui-surface);border:1px solid var(--line);color:var(--ink);
  transition:background .15s var(--ease),border-color .15s var(--ease);
  font-family:inherit;white-space:nowrap;text-decoration:none;
}
button.act:hover,.btn:hover{background:var(--ui-surface-2);border-color:var(--line2)}
button.act.primary,.btn.primary{
  background:var(--ui-accent);color:var(--ui-accent-text);
  font-weight:620;border-color:var(--ui-accent);
}
button.act.primary:hover,.btn.primary:hover{filter:brightness(1.06)}
button.act:disabled,.btn:disabled{opacity:.5;cursor:not-allowed}
button.act.tiny,.btn.tiny{padding:4px 9px;font-size:11.5px;border-radius:6px}
button.act.danger{border-color:var(--bad);color:var(--bad)}

/* ---------- 标签页 ---------- */
nav.tabs{
  display:flex;gap:2px;padding:0 20px;border-bottom:1px solid var(--line);
  background:var(--ui-surface);
}
nav.tabs button{
  padding:10px 16px;border:none;background:none;cursor:pointer;font-family:inherit;
  font-size:13.5px;color:var(--muted);position:relative;
  transition:color .15s var(--ease);
}
nav.tabs button:hover{color:var(--ink)}
nav.tabs button.on{color:var(--ink);font-weight:600}
nav.tabs button.on::after{
  content:"";position:absolute;left:12px;right:12px;bottom:-1px;height:2px;
  background:var(--ui-accent);
}

/* ---------- 主体 ---------- */
main{flex:1;overflow:hidden;position:relative}
.pane{display:none;height:100%;overflow:auto;padding:18px 20px}
.pane.on{display:block}
.pane.split.on{display:grid;grid-template-columns:1fr 1fr;gap:16px;align-items:start}
.col{display:flex;flex-direction:column;gap:14px}
.sect{display:flex;flex-direction:column;gap:10px}
.sect h2,.card h3{
  font-size:13px;font-weight:640;color:var(--ink);
  display:flex;align-items:center;gap:8px;
}
.sect h2{font-size:14px}
.hint{font-size:11.5px;color:var(--muted);font-weight:400}
.right{margin-left:auto;display:flex;gap:8px;align-items:center}
.dim{color:var(--muted)}

.card{
  background:var(--ui-surface);border:1px solid var(--line);
  border-radius:var(--r);padding:14px 16px;
  display:flex;flex-direction:column;gap:11px;
}
.grid{display:grid;gap:10px}
.grid.g2{grid-template-columns:repeat(2,1fr)}
.grid.g3{grid-template-columns:repeat(auto-fill,minmax(230px,1fr))}
.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.scroll{max-height:360px;overflow:auto}
.empty{
  padding:22px 14px;text-align:center;color:var(--muted);font-size:12.5px;
  border:1px dashed var(--line);border-radius:var(--r);
}
.empty.big{display:flex;flex-direction:column;align-items:center;gap:9px;padding:34px 18px}
.empty .ei{color:var(--ui-accent-text)}
.empty .et{font-size:14px;color:var(--ink);font-weight:600}
.empty .ed{max-width:420px;line-height:1.65}
.loading{color:var(--muted);padding:18px;text-align:center}
.spin{
  display:inline-block;width:11px;height:11px;border-radius:50%;
  border:2px solid var(--line2);border-top-color:var(--ui-accent);
  animation:sp .8s linear infinite;vertical-align:-1px;margin-right:6px;
}
@keyframes sp{to{transform:rotate(360deg)}}
pre{
  font:11.5px/1.6 ui-monospace,SFMono-Regular,Menlo,monospace;
  color:var(--ink2);background:var(--ui-surface-2);
  border:1px solid var(--line);border-radius:8px;padding:10px 12px;
  overflow:auto;max-height:320px;white-space:pre-wrap;word-break:break-all;
}
input,select,textarea{
  background:var(--ui-surface);border:1px solid var(--line);
  color:var(--ink);border-radius:7px;padding:7px 10px;
  font:13px/1.5 inherit;font-family:inherit;width:100%;
}
input:focus,select:focus,textarea:focus{outline:none;border-color:var(--ui-accent)}
label.f,.fl{display:flex;flex-direction:column;gap:5px;min-width:0}
label.f>span,.fl>span{font-size:11.5px;color:var(--muted)}
textarea{resize:vertical;min-height:64px}

/* ---------- 统计块 ---------- */
.stats{display:grid;gap:9px;grid-template-columns:repeat(auto-fit,minmax(118px,1fr))}
.stat{
  background:var(--ui-surface-2);border:1px solid var(--line);
  border-radius:8px;padding:9px 11px;
}
.stat .v{font-size:17px;font-weight:660;color:var(--ink)}
.stat .l{font-size:11px;color:var(--muted);margin-top:1px}

/* ---------- 徽标 ---------- */
.chip,.tag,.badge{
  display:inline-flex;align-items:center;gap:4px;
  padding:2px 8px;border-radius:5px;font-size:11px;
  background:var(--ui-surface-2);border:1px solid var(--line);color:var(--muted);
}
.badge.ok{color:var(--ok);border-color:var(--ok);background:var(--ok-a12)}
.badge.err{color:var(--bad);border-color:var(--bad);background:var(--bad-a12)}
.badge.trunc{color:var(--warn);border-color:var(--warn);background:var(--warn-a12)}
.badge.muted{color:var(--muted)}
.tags{display:flex;gap:5px;flex-wrap:wrap}

/* ============================================================
   ★ 项目卡片
   ============================================================ */
.pcard{
  background:var(--ui-surface);border:1px solid var(--line);
  border-radius:var(--r);overflow:hidden;cursor:pointer;
  display:flex;flex-direction:column;
  transition:border-color .15s var(--ease);
}
.pcard:hover{border-color:var(--line2)}
.pcard.on{border-color:var(--ui-accent);background:var(--accent-a08)}
.pcover{
  aspect-ratio:16/10;background:var(--ui-surface-2);
  display:grid;place-items:center;overflow:hidden;position:relative;
}
.pcover img{width:100%;height:100%;object-fit:cover}
.pcover .ph{color:var(--muted)}
.ppct{
  position:absolute;right:7px;bottom:7px;
  background:var(--ui-surface);border:1px solid var(--line);
  border-radius:5px;padding:1px 6px;font-size:11px;color:var(--ink2);
}
.pbody{padding:10px 12px;display:flex;flex-direction:column;gap:6px}
.pbody h4{
  font-size:13.5px;font-weight:620;color:var(--ink);
  white-space:nowrap;overflow:hidden;text-overflow:ellipsis;
}
.pmeta{display:flex;gap:10px;flex-wrap:wrap}
.ms{display:inline-flex;align-items:center;gap:4px;font-size:11px;color:var(--muted)}

/* ============================================================
   ★ 流水线（主视图）
   ============================================================ */
.pipe-head{display:flex;align-items:flex-start;gap:12px;flex-wrap:wrap}
.pipe-head h2{font-size:17px;font-weight:660;color:var(--ink)}
.pipe-meta{font-size:12px;color:var(--muted)}
.pipe-slug{font-size:11px;color:var(--dim)}

/* ---- 阶段进度条 ---- */
.pipe-stages{display:grid;grid-template-columns:repeat(7,1fr);gap:8px}
@media (max-width:1180px){.pipe-stages{grid-template-columns:repeat(4,1fr)}}
@media (max-width:760px){.pipe-stages{grid-template-columns:repeat(2,1fr)}}
.pstage{
  position:relative;display:flex;flex-direction:column;align-items:center;gap:4px;
  padding:11px 6px 10px;border-radius:9px;cursor:pointer;font-family:inherit;
  background:var(--ui-surface);border:1px solid var(--line);color:var(--ink2);
  transition:border-color .15s var(--ease);
}
.pstage:hover{border-color:var(--line2)}
.pstage.cur{border-color:var(--ui-accent);background:var(--accent-a08)}
.pstage .pi{color:var(--muted)}
.pstage.done .pi{color:var(--ok)}
.pstage.run{border-color:var(--ui-accent);background:var(--accent-a12)}
.pstage.run .pi{color:var(--ui-accent-text)}
.pstage.fail{border-color:var(--bad);background:var(--bad-a12)}
.pstage.fail .pi{color:var(--bad)}
.pstage.warn{border-color:var(--warn);background:var(--warn-a12)}
.pstage.warn .pi{color:var(--warn)}
.pstage .pn{font-size:11px;color:var(--muted)}
.pstage.done .pn{color:var(--ok)}
.pstage.run .pn{color:var(--ui-accent-text)}
.pstage .pt{font-size:12px;font-weight:600;color:var(--ink);text-align:center}
.pstage .pb{font-size:10.5px;color:var(--muted);text-align:center;min-height:14px}
.pstage .pmark{position:absolute;top:6px;right:7px;color:var(--muted)}
.pstage.done .pmark{color:var(--ok)}
.pstage.run .pmark{color:var(--ui-accent-text)}
.pstage.fail .pmark{color:var(--bad)}
.pstage.warn .pmark{color:var(--warn)}

/* ---- 阶段详情 ---- */
.sd-head{display:flex;align-items:center;gap:11px;flex-wrap:wrap}
.sd-ico{
  width:36px;height:36px;border-radius:9px;flex:none;display:grid;place-items:center;
  background:var(--ui-surface-2);border:1px solid var(--line);color:var(--muted);
}
.sd-ico.done{color:var(--ok);border-color:var(--ok);background:var(--ok-a12)}
.sd-ico.run{color:var(--ui-accent-text);border-color:var(--ui-accent);background:var(--accent-a12)}
.sd-ico.fail{color:var(--bad);border-color:var(--bad);background:var(--bad-a12)}
.sd-ico.warn{color:var(--warn);border-color:var(--warn);background:var(--warn-a12)}
.sd-meta{flex:1;min-width:150px}
.sd-t{display:flex;align-items:center;gap:8px;font-size:14px;font-weight:620;color:var(--ink);flex-wrap:wrap}
.sd-s{display:inline-flex;align-items:center;gap:4px;font-size:11px;font-weight:500;
  padding:1px 7px;border-radius:5px;background:var(--ui-surface-2);border:1px solid var(--line);color:var(--muted)}
.sd-s.done{color:var(--ok);border-color:var(--ok)}
.sd-s.run{color:var(--ui-accent-text);border-color:var(--ui-accent)}
.sd-s.fail{color:var(--bad);border-color:var(--bad)}
.sd-s.warn{color:var(--warn);border-color:var(--warn)}
.sd-d{font-size:12px;color:var(--muted);margin-top:2px}
.sd-actions{display:flex;gap:7px}
.sd-facts{display:flex;gap:7px;flex-wrap:wrap}
.fact{
  font-size:11.5px;color:var(--muted);background:var(--ui-surface-2);
  border:1px solid var(--line);border-radius:6px;padding:2px 9px;
}
.fact.warn{color:var(--warn);border-color:var(--warn);background:var(--warn-a12)}

/* ---- 生图联动面板 ---- */
.igt{
  border:1px solid var(--ui-accent);background:var(--accent-a08);
  border-radius:9px;padding:11px 13px;display:flex;flex-direction:column;gap:10px;
}
.igt-head{display:flex;align-items:center;gap:7px;font-size:12.5px;color:var(--ink);flex-wrap:wrap}
.igt-note{font-size:11.5px;color:var(--muted);margin-left:auto}
.igt-row{display:grid;grid-template-columns:repeat(3,1fr);gap:9px}
@media (max-width:760px){.igt-row{grid-template-columns:1fr}}
.igt-foot{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.igt-hint{font-size:11.5px;color:var(--muted);flex:1;min-width:160px}
.shotbar{display:flex;gap:8px;align-items:center;flex-wrap:wrap}

/* ---- 产物区 ---- */
.ag-title{font-size:11.5px;color:var(--muted);margin:8px 0 6px}
.agrid{display:grid;gap:10px;grid-template-columns:repeat(auto-fill,minmax(140px,1fr))}
.agrid.vids{grid-template-columns:repeat(auto-fill,minmax(190px,1fr))}
.aitem{margin:0;display:flex;flex-direction:column;gap:5px}
.aitem img,.aitem video{
  width:100%;aspect-ratio:9/16;object-fit:cover;
  border:1px solid var(--line);border-radius:7px;background:var(--ui-surface-2);
}
.agrid.vids .aitem video{aspect-ratio:16/9}
.aitem figcaption{font-size:10.5px;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.aitem figcaption a{color:var(--ui-accent-text);text-decoration:none}
.flist{display:flex;flex-direction:column;gap:5px}
.frow{
  display:flex;align-items:center;gap:8px;padding:6px 10px;
  border:1px solid var(--line);border-radius:7px;background:var(--ui-surface-2);
  color:var(--ink2);text-decoration:none;font-size:12px;
}
.frow:hover{border-color:var(--line2)}
.frow .fn{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.frow .fs{font-size:11px;color:var(--muted)}

/* ---- 任务条 ---- */
.pipe-jobs{display:flex;gap:9px;flex-wrap:wrap;align-items:center;min-height:22px}
.js-live,.js-done{
  display:inline-flex;align-items:center;gap:6px;font-size:11.5px;
  color:var(--muted);background:var(--ui-surface-2);
  border:1px solid var(--line);border-radius:6px;padding:2px 9px;
}
.js-live b{color:var(--ui-accent-text);font-weight:600}
.js-done{color:var(--ok)}

/* ============================================================
   ★ 新建项目表单（模态）
   ============================================================ */
.np-backdrop{
  position:fixed;inset:0;z-index:80;display:none;
  background:color-mix(in srgb, var(--ui-text) 34%, transparent);
}
.np-backdrop.on{display:grid;place-items:center;padding:20px}
.np-box{
  background:var(--ui-surface);border:1px solid var(--line);
  border-radius:var(--r);width:min(660px,100%);max-height:92vh;overflow:auto;
  padding:20px 22px;display:flex;flex-direction:column;gap:15px;
}
.np-head{display:flex;align-items:center;gap:10px}
.np-head h3{font-size:16px;font-weight:650;color:var(--ink)}
.np-head .right{margin-left:auto}
.np-grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}
@media (max-width:640px){.np-grid{grid-template-columns:1fr}}
.np-span{grid-column:1/-1}
.np-asp{display:flex;gap:9px}
.asp{
  flex:1;text-align:left;padding:9px 11px;border-radius:8px;cursor:pointer;
  background:var(--ui-surface-2);border:1px solid var(--line);color:var(--ink2);
  font-family:inherit;display:flex;flex-direction:column;gap:2px;
}
.asp.on{border-color:var(--ui-accent);background:var(--accent-a08)}
.asp .an{font-size:13px;font-weight:600;color:var(--ink)}
.asp .as{font-size:11px;color:var(--muted)}
.asp .ah{font-size:11px;color:var(--dim)}
.np-foot{display:flex;gap:9px;align-items:center;justify-content:flex-end}
.np-note{font-size:11.5px;color:var(--muted);margin-right:auto}

/* ---------- 旧视图里用到的少量样式 ---------- */
.stagelist{display:flex;flex-direction:column;gap:7px}
.srow{
  display:grid;grid-template-columns:24px 1fr auto;gap:11px;align-items:center;
  padding:9px 12px;border-radius:8px;cursor:pointer;
  background:var(--ui-surface-2);border:1px solid var(--line);
}
.srow.on{border-color:var(--ui-accent);background:var(--accent-a08)}
.srow .mark{
  width:22px;height:22px;border-radius:50%;display:grid;place-items:center;
  font-size:11px;font-weight:700;color:var(--muted);
  background:var(--ui-surface);border:1px solid var(--line);
}
.srow .mark.ok{color:var(--ok);border-color:var(--ok)}
.srow .mark.failed{color:var(--bad);border-color:var(--bad)}
.srow .mark.running{color:var(--ui-accent-text);border-color:var(--ui-accent)}
.srow .mark.truncated,.srow .mark.degraded{color:var(--warn);border-color:var(--warn)}
.srow .nm{font-size:12.5px;font-weight:600;color:var(--ink)}
.srow .ev{font-size:11px;color:var(--muted)}
.film{
  background:var(--ui-surface);border:1px solid var(--line);border-radius:var(--r);
  overflow:hidden;display:flex;flex-direction:column;
}
.film .thumb{aspect-ratio:9/16;background:var(--ui-surface-2);display:grid;place-items:center;overflow:hidden}
.film .thumb video,.film .thumb img{width:100%;height:100%;object-fit:contain}
.film .info{padding:10px 12px}
.film .info .t{font-size:12.5px;font-weight:600;color:var(--ink);word-break:break-all}
.film .info .s{font-size:11px;color:var(--muted);margin-top:3px}
.lrow{
  display:grid;grid-template-columns:24px 1fr;gap:11px;align-items:start;
  background:var(--ui-surface-2);border:1px solid var(--line);
  border-radius:8px;padding:10px 13px;
}
.lrow .mark{
  width:20px;height:20px;border-radius:50%;display:grid;place-items:center;
  font-size:11px;font-weight:700;color:var(--muted);
  border:1px solid var(--line);background:var(--ui-surface);
}
.lrow .mark.yes{color:var(--ok);border-color:var(--ok)}
.lrow .mark.no{color:var(--bad);border-color:var(--bad)}
.lrow .nm{font-size:13px;font-weight:600;color:var(--ink)}
.lrow .ev{font-size:11.5px;color:var(--muted);margin-top:2px}
.chk{
  display:flex;align-items:center;gap:10px;padding:9px 13px;border-radius:8px;
  background:var(--ui-surface-2);border:1px solid var(--line);
}
.chk .m{width:8px;height:8px;border-radius:50%;flex:none;background:var(--dim)}
.chk .m.on{background:var(--ok)}
.chk .m.off{background:var(--bad)}
.chk .m.warn{background:var(--warn)}
.chk .n{font-size:12.5px;color:var(--ink)}
.chk .d{font-size:11.5px;color:var(--muted);margin-left:auto;text-align:right;word-break:break-all}
.tiers{display:grid;gap:9px;grid-template-columns:repeat(auto-fit,minmax(210px,1fr))}
.tier{
  padding:10px 12px;border-radius:8px;cursor:pointer;
  background:var(--ui-surface-2);border:1px solid var(--line);
}
.tier.on{border-color:var(--ui-accent);background:var(--accent-a08)}
.tier .tn{font-size:13px;font-weight:620;color:var(--ink)}
.tier .tt{font-size:12px;color:var(--ui-accent-text);margin-top:3px}
.tier .tq{font-size:11.5px;color:var(--muted);margin-top:3px}
.techToggle{font-size:11px;color:var(--muted);margin-top:6px}
.tech{display:none;font-size:11px;color:var(--muted);margin-top:5px;line-height:1.6}
.tier.open .tech{display:block}

/* ---------- 提示 ---------- */
.toast{
  position:fixed;left:50%;bottom:26px;transform:translateX(-50%) translateY(14px);
  background:var(--ui-text);color:var(--ui-bg);
  padding:9px 16px;border-radius:8px;font-size:12.5px;
  opacity:0;pointer-events:none;transition:opacity .2s var(--ease),transform .2s var(--ease);
  z-index:120;max-width:82vw;
}
.toast.on{opacity:1;transform:translateX(-50%) translateY(0)}
.toast.bad{background:var(--bad);color:#fff}

/* ---------- 主题按钮 ---------- */
/* ★ 2026-12-07：尺寸/圆角与共享层一致（32×32 / 10px）
   —— 用户要求「位置一致、样式一致」：各模块的「外观」按钮组必须长得一样。 */
.v5-theme-btn{
  width:32px;height:32px;border-radius:10px;border:1px solid var(--line);
  background:var(--ui-surface);color:var(--muted);cursor:pointer;
  display:grid;place-items:center;font-size:14px;
}
"""

# ================================================================ BODY

BODY = r"""
<body data-module="manju" data-theme="light">
<div class="wrap">

<header>
  <div class="brand">
    <div class="logo" id="brandLogo"><svg class="ico" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="4" width="20" height="16" rx="2"/><path d="M2 9h20M7 4v5M17 4v5"/></svg></div>
    <div>
      <h1>本地漫剧</h1>
      <div class="sub">思路 → 剧本 → 分镜 → 关键帧 → 漫剧 → 成片</div>
    </div>
  </div>
  <div class="spacer"></div>
  <span class="pill" id="pillTrunc"><span class="dot"></span><span>截断</span></span>
  <span class="pill" id="pillFail"><span class="dot"></span><span>失败</span></span>
  <span class="pill" id="pillData"><span class="dot"></span><span>载入中…</span></span>
  <button class="act primary" id="btnNewProject">新建项目</button>
  <button class="act" id="btnDoctor">阶段检查</button>
  <!-- ★ 2026-12-07 统一「外观」按钮组（☾/☀ + 彩色板 + 粒子） -->
  <span data-v5-appearance="manju"></span>
</header>

<nav class="tabs">
  <button class="on" data-pane="pipeline">流水线</button>
  <button data-pane="projects">项目</button>
  <button data-pane="flow">工作流</button>
  <button data-pane="finals">成片</button>
  <button data-pane="refs">参考素材</button>
  <button data-pane="stages">阶段状态</button>
  <button data-pane="assets">数据</button>
</nav>

<main>
  <!-- ============ ★ 流水线（主视图） ============ -->
  <section class="pane on" id="pane-pipeline">
    <div class="col">
      <div class="card">
        <div class="pipe-head">
          <div style="min-width:0">
            <h2 id="pipeTitle">选择一个项目</h2>
            <div class="pipe-meta" id="pipeMeta">—</div>
          </div>
          <div class="right">
            <span class="pipe-slug" id="pipeSlug"></span>
          </div>
        </div>
        <div class="pipe-stages" id="pipeStages">
          <div class="empty">选择项目后显示流水线</div>
        </div>
        <div class="pipe-jobs" id="pipeJobs"></div>
      </div>

      <div class="card">
        <h3>阶段详情 <span class="hint">点上方阶段切换</span></h3>
        <div id="pipeStageDetail"><div class="empty">选择阶段</div></div>
      </div>
    </div>

    <div class="col">
      <div class="card">
        <h3>产物 <span class="hint">剧本 / 镜头表 / 关键帧 / 片段 / 成片</span></h3>
        <div id="pipeArtifacts"><div class="empty">选择项目后显示</div></div>
      </div>
    </div>
  </section>

  <!-- ============ 项目 ============ -->
  <section class="pane" id="pane-projects">
    <div class="col">
      <div class="sect">
        <div class="pipe-head">
          <h2>项目</h2>
          <div class="right">
            <button class="btn primary" id="btnNewProject2">新建项目</button>
          </div>
        </div>
        <div id="projectGrid" class="grid g3"><div class="loading"><span class="spin"></span>载入中…</div></div>
      </div>
    </div>
    <div class="col">
      <div class="sect">
        <h2 id="detailTitle">项目详情</h2>
        <div id="detailBody"><div class="empty">选一个项目</div></div>
      </div>
    </div>
  </section>

  <!-- ============ 工作流（原有） ============ -->
  <section class="pane" id="pane-flow">
    <div class="col">
      <div class="card">
        <h3>项目 <span class="hint" id="flowProjHint">选择一个项目</span>
          <span class="right"><select id="projSelect" style="width:auto;min-width:150px;padding:6px 10px;font-size:12px"></select></span>
        </h3>
        <div class="prog"><div class="txt" id="progTxt">—</div></div>
        <div id="flowBanner"></div>
      </div>
      <div class="card">
        <h3>流水线阶段 <span class="hint">点阶段看产出与参数</span></h3>
        <div class="stagelist" id="stageList"></div>
      </div>
      <div class="card" id="tierCard">
        <h3>生成档位 <span class="hint">用时间与质量表达</span></h3>
        <div class="grid g2" style="margin-bottom:11px">
          <label class="f"><span>出图档位（关键帧 / 角色锚点）</span>
            <select id="imgTierSel"></select></label>
          <label class="f"><span>视频档位（镜头片段）</span>
            <select id="vidTierSel"></select></label>
        </div>
        <div class="tiers" id="tierList"></div>
        <div class="dim" id="tierNote" style="margin-top:9px"></div>
      </div>
      <div class="card" id="fixCard">
        <h3>截断与修复 <span class="hint" id="truncCount">—</span></h3>
        <div id="truncBox"><div class="empty">选择项目后显示</div></div>
      </div>
    </div>
    <div class="col">
      <div class="card">
        <h3 id="outTitle">产出预览
          <span class="right">
            <button class="act tiny" id="btnResume">补齐缺失</button>
            <button class="act tiny primary" id="btnRerun">重跑本阶段</button>
          </span>
        </h3>
        <div class="row" id="stageMeta" style="margin-bottom:11px"></div>
        <div id="outBox"><div class="empty">选择项目后显示</div></div>
      </div>
      <div class="card">
        <h3>本阶段参考素材 <span class="hint" id="refHint">—</span></h3>
        <div id="refBox"><div class="empty">选择项目后显示</div></div>
      </div>
      <div class="card">
        <h3>任务记录 <span class="hint">修复 / 续跑 / 重试</span></h3>
        <div id="taskBox" class="scroll"><div class="empty">暂无任务</div></div>
      </div>
    </div>
  </section>

  <!-- ============ 成片 ============ -->
  <section class="pane" id="pane-finals">
    <div class="col">
      <div class="sect">
        <h2>已产出成片</h2>
        <div id="filmGrid" class="grid g3"><div class="loading"><span class="spin"></span>载入中…</div></div>
      </div>
    </div>
    <div class="col">
      <div class="sect">
        <h2>其他产出（关键帧 / 片段 / 预览）</h2>
        <div id="outTable" class="card" style="padding:4px 8px"></div>
      </div>
    </div>
  </section>

  <!-- ============ 参考素材 ============ -->
  <section class="pane" id="pane-refs">
    <div class="col">
      <div class="card">
        <h3>统一参考素材 <span class="hint">生图 ↔ 漫剧 共用</span>
          <span class="right"><select id="refsProjSel" style="width:auto;min-width:140px;padding:6px 10px;font-size:12px"></select></span>
        </h3>
        <div class="row" id="refKinds" style="margin-bottom:11px"></div>
        <div id="refAllBox"><div class="empty">选择项目后显示</div></div>
      </div>
    </div>
    <div class="col">
      <div class="card">
        <h3>生图模块角色库 <span class="hint">漫剧直接复用，不另存一套</span></h3>
        <div id="sharedChars"><div class="empty">载入中…</div></div>
      </div>
      <div class="card">
        <h3>参考素材总览</h3>
        <div id="refStats" class="stats"></div>
      </div>
    </div>
  </section>

  <!-- ============ 阶段状态 ============ -->
  <section class="pane" id="pane-stages">
    <div class="col">
      <div class="sect">
        <h2>阶段检查结果</h2>
        <div id="chkBox" class="grid" style="gap:9px"></div>
      </div>
      <div class="sect">
        <h2>流水线阶段 · 已完成 / 未完成</h2>
        <div id="ledger" class="grid" style="gap:9px"></div>
      </div>
    </div>
    <div class="col">
      <div class="sect">
        <h2>最近执行记录</h2>
        <div id="runTable" class="card" style="padding:4px 8px"></div>
      </div>
    </div>
  </section>

  <!-- ============ 数据 ============ -->
  <section class="pane" id="pane-assets">
    <div class="col">
      <div class="sect">
        <h2>入库统计</h2>
        <div id="statBox" class="stats" style="grid-template-columns:repeat(4,1fr)"></div>
      </div>
    </div>
    <div class="col">
      <div class="sect">
        <h2>模块路径与外部依赖</h2>
        <pre id="metaBox">载入中…</pre>
      </div>
    </div>
  </section>
</main>

</div>

<!-- ============ ★ 新建项目表单 ============ -->
<div class="np-backdrop" id="npBackdrop">
  <div class="np-box" id="newProjectForm" role="dialog" aria-label="新建项目">
    <div class="np-head">
      <h3>新建项目</h3>
      <div class="right">
        <button class="act tiny" id="npClose">关闭</button>
      </div>
    </div>

    <div class="np-grid">
      <label class="f np-span"><span>标题</span>
        <input id="npTitle" placeholder="例如：雨夜追踪" autocomplete="off"></label>

      <label class="f np-span"><span>主题（核心创意）</span>
        <textarea id="npTheme" placeholder="一句话说清这个故事：谁、在哪、遇到什么矛盾、最后怎样"></textarea></label>

      <label class="f"><span>题材类型</span>
        <select id="npGenre"></select></label>

      <label class="f"><span>基调</span>
        <select id="npTone"></select></label>

      <label class="f"><span>目标时长（秒）</span>
        <input id="npSeconds" type="number" min="15" max="1800" step="5" value="60"></label>

      <div class="f np-span">
        <span style="font-size:11.5px;color:var(--muted)">画幅</span>
        <div class="np-asp" id="npAspectPick"></div>
        <input type="hidden" id="npAspect" value="vertical">
      </div>

      <label class="f np-span"><span>主角设定</span>
        <input id="npCharacters" placeholder="例如：小陈（28岁外卖骑手）、白发老人（70岁）"></label>

      <label class="f np-span"><span>核心冲突</span>
        <input id="npConflict" placeholder="例如：一张照片指向两个互相矛盾的记忆"></label>
    </div>

    <div class="np-foot">
      <span class="np-note">创建后可逐阶段执行：剧本 → 分镜 → 资产 → 关键帧 → 视频 → 配音 → 成片</span>
      <button class="btn" id="npCancel">取消</button>
      <button class="btn primary" id="npSubmit">创建项目</button>
    </div>
  </div>
</div>

<div class="toast" id="toast"></div>
"""

# ================================================================ 组装

head = """<!DOCTYPE html>
<html lang="zh-CN" data-module="manju" data-theme="light">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>本地漫剧 · 贾虎 AI 工作台</title>
<!-- ★ v5 统一令牌（配色唯一真源）-->
<link rel="stylesheet" href="/v5-tokens.css?v=48">
<link rel="stylesheet" href="/v5-themes.css?v=48">
<link rel="stylesheet" href="/v5-core.css?v=48">
<link rel="stylesheet" href="/v5-flat.css?v=48">
<style>
__CSS__
</style>
</head>
"""

out = head.replace("__CSS__", CSS) + BODY + "\n"

# 旧 script（保留原有逻辑，DOM id 都还在）
out += OLD_SCRIPT + "\n\n"

# 新流水线脚本
out += '<script src="/manju-pipeline.js?v=1"></script>\n'
out += '<script src="/v5-icons.js?v=1"></script>\n'
out += '<script src="/v5-runtime.js?v=8"></script>\n'
out += '<script src="/v5-theme.js?v=8"></script>\n'

# 尾部：V5 运行时（去掉 glow/scrim，扁平素白）
TAIL = """<script>
(function () {
  if (!window.V5) return;
  // ★ 扁平素白：不加背景图、不加氛围 scrim、不加 glow
  V5.init({});
})();
</script>
</body>
</html>
"""
out += TAIL

INDEX.write_text(out, encoding="utf-8")
print("OK: index.html 已重建")
print("  行数:", len(out.split("\n")))
