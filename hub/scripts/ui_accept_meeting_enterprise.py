#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ UI 体检 · 会议纪要「企业纪要」版式（★ 复刻微信录音纪要）

★ 2026-12-06：验证浅色纸感版式的层级与对比度
  · 纸感底 / 白卡片 / 圆角 / 极轻投影
  · hero 抬头 + h1 31px + 分隔线
  · part 分区（编号 + 小标）
  · figure 示意图（★ 手写 SVG + figcaption）
  · KPI 指标条 + ck 清单
  · ★ 全部对比度 ≥4.5（正文）/ ≥3（次要）
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
MEETING = "/Users/jiahu/AI-Hub/hub/modules/meeting"

PROBE = r"""
(function(){
  var out=[];
  function g(sel,p){var e=document.querySelector(sel);if(!e)return null;var s=getComputedStyle(e);var o={};p.forEach(function(k){o[k]=s[k];});return o;}
  function lum(rgb){
    var m=/rgba?\((\d+),\s*(\d+),\s*(\d+)/.exec(rgb||'');if(!m)return null;
    function f(c){c/=255;return c<=0.03928?c/12.92:Math.pow((c+0.055)/1.055,2.4);}
    return 0.2126*f(+m[1])+0.7152*f(+m[2])+0.0722*f(+m[3]);
  }
  function ratio(a,c){var x=lum(a),y=lum(c);if(x==null||y==null)return null;
    var hi=Math.max(x,y),lo=Math.min(x,y);return (hi+0.05)/(lo+0.05);}
  var b=g('body',['backgroundColor','color']);
  out.push('bodyBg='+b.backgroundColor);
  out.push('bodyFg='+b.color);
  out.push('bodyRatio='+ratio(b.color,b.backgroundColor));
  var hero=g('.hero',['borderBottomWidth','borderBottomColor']);
  out.push('heroBd='+(hero?hero.borderBottomWidth+' '+hero.borderBottomColor:'-'));
  var h1=g('.hero h1',['fontSize','fontWeight','color']);
  out.push('h1Fs='+(h1?h1.fontSize:'-'));
  out.push('h1Ratio='+(h1?ratio(h1.color,b.backgroundColor):'-'));
  var card=g('.card',['backgroundColor','borderRadius','borderTopWidth','borderTopColor','boxShadow']);
  out.push('cardBg='+(card?card.backgroundColor:'-'));
  out.push('cardR='+(card?card.borderRadius:'-'));
  out.push('cardBd='+(card?card.borderTopWidth+' '+card.borderTopColor:'-'));
  out.push('cardShadow='+(card?(card.boxShadow||'none').slice(0,44):'-'));
  out.push('cardRatio='+(card?ratio(b.color,card.backgroundColor):'-'));
  var kpi=g('.kpi',['backgroundColor','borderRadius']);
  out.push('kpiBg='+(kpi?kpi.backgroundColor:'-'));
  var kv=g('.kpi .k-v',['fontSize','fontWeight']);
  out.push('kpiVFs='+(kv?kv.fontSize:'-'));
  var fig=g('figure svg',['backgroundColor','borderRadius','maxWidth']);
  out.push('svgBg='+(fig?fig.backgroundColor:'-'));
  out.push('svgMaxW='+(fig?fig.maxWidth:'-'));
  var ft=g('svg .ft',['fill']);
  out.push('svgFt='+(ft?ft.fill:'-'));
  out.push('svgFtRatio='+(ft?ratio(ft.fill,fig?fig.backgroundColor:'#fff'):'-'));
  var fc=g('figcaption',['color','backgroundColor','fontSize']);
  out.push('capColor='+(fc?fc.color:'-'));
  out.push('capRatio='+(fc?ratio(fc.color,fc.backgroundColor):'-'));
  out.push('nHero='+document.querySelectorAll('.hero').length);
  out.push('nPart='+document.querySelectorAll('.part').length);
  out.push('nPartMark='+document.querySelectorAll('.part-mark').length);
  out.push('nFigure='+document.querySelectorAll('figure').length);
  out.push('nSvg='+document.querySelectorAll('svg').length);
  out.push('nFn='+document.querySelectorAll('svg .fn').length);
  out.push('nFt='+document.querySelectorAll('svg .ft').length);
  out.push('nFl='+document.querySelectorAll('svg .fl').length);
  out.push('nCap='+document.querySelectorAll('figcaption').length);
  out.push('nKpi='+document.querySelectorAll('.kpi').length);
  out.push('nCk='+document.querySelectorAll('.ck li').length);
  out.push('nChip='+document.querySelectorAll('.hero-chip').length);
  out.push('nChipEl='+document.querySelectorAll('.ch-chip').length);
  out.push('nInsight='+document.querySelectorAll('.insight').length);
  /* ★ 零 emoji */
  var RE=/[\u{1F300}-\u{1FAFF}\u{1F000}-\u{1F2FF}\u{FE0F}]/gu;
  out.push('nEmoji='+((document.body.innerHTML.match(RE)||[]).length));
  var d=document.createElement('div');d.id='__PROBE__';d.style.display='none';
  d.textContent=out.join('|');document.body.appendChild(d);
})()
"""


def build_sample() -> str:
    """★ 造一份企业纪要样本（★ 覆盖所有组件）。"""
    sys.path.insert(0, MEETING)
    sys.path.insert(0, "/Users/jiahu/AI-Hub")
    import render  # noqa: E402

    data = {
        "title": "Q1 电商专供新品上市纪要",
        "topic": "柜机 TT1 与先耀 ultra 两款渠道专供新品——产品档案、核心卖点、竞品对比与渠道策略。",
        "meta_date": "12 月 4 日",
        "meeting_type": "新品办公会",
        "parts": [
            {"name": "两款产品一览", "note": "渠道专供，档位与目标已明确", "blocks": [
                {"type": "metrics", "title": "关键指标", "items": [
                    {"label": "日销", "value": "¥5699", "sub": "柜机 TT1", "state": "acc"},
                    {"label": "大促", "value": "¥5449", "sub": "直降 250"},
                    {"label": "首年目标", "value": "2.5 万套", "state": "ok"}]},
                {"type": "points", "title": "定案清单", "items": [
                    {"text": "唤醒词全部切换为小美", "state": "yes", "strong": "已定案"},
                    {"text": "供价维持铜价波动联动", "state": "yes"},
                    {"text": "销量口径按企划书呈报", "state": "next"}]},
                {"type": "chart", "chart_type": "flow", "title": "唤醒词切换条件链", "steps": [
                    {"text": "中国区全品类拉通"},
                    {"text": "批产时间受影响？", "state": "question", "note": "无大影响"},
                    {"text": "成本受影响？", "state": "question", "note": "不变"},
                    {"text": "定案：全部切小美", "state": "ok"}]},
                {"type": "chart", "chart_type": "matrix", "title": "通路口径矩阵", "cells": [
                    {"row": "销量口径", "col": "线上", "value": "企划书", "state": "ok"},
                    {"row": "销量口径", "col": "线下", "value": "报表", "state": "ok"},
                    {"row": "五星", "col": "线上", "value": "呈报", "state": "ok"},
                    {"row": "五星", "col": "线下", "value": "待定", "state": "bad"}]},
            ]},
        ],
        "review": "一句话：两端归口已定，剩下的是把口径落到纸上。",
        "tags": ["新品", "渠道", "定价"],
    }
    html = render.render_minutes(data, "", "", "", style="enterprise")
    out = Path("/tmp/_ent_acc.html")
    out.write_text(html, encoding="utf-8")
    return str(out)


def probe(path: str) -> dict:
    bak = Path(path).read_text(encoding="utf-8")
    Path(path).write_text(bak.replace("</body>", f"<script>{PROBE}</script></body>", 1),
                          encoding="utf-8")
    try:
        dom = subprocess.run(
            [CHROME, "--headless", "--disable-gpu", "--user-data-dir=/tmp/chrome_ent_acc",
             "--virtual-time-budget=14000", "--dump-dom", f"file://{path}"],
            capture_output=True, text=True, timeout=180).stdout
    finally:
        Path(path).write_text(bak, encoding="utf-8")
    m2 = re.search(r'<div id="__PROBE__"[^>]*>(.*?)</div>', dom, re.S)
    if not m2:
        return {"error": "no-probe"}
    d = {}
    for r in m2.group(1).split("|"):
        if "=" in r:
            k, _, v = r.partition("=")
            d[k] = v
    return d


def main() -> int:
    path = build_sample()
    d = probe(path)
    print("\n  ▸ 会议纪要 · 企业纪要版式")
    for k, v in d.items():
        print(f"      {k} = {v}")

    ok = bad = 0
    results = []

    def chk(name, cond, detail=""):
        nonlocal ok, bad
        results.append((name, cond, detail))
        if cond:
            ok += 1
        else:
            bad += 1

    def num(k):
        """★ 取数值（★ 可能带 px 后缀）。"""
        raw = str(d.get(k, "0") or "0")
        m = re.search(r"-?\d+(?:\.\d+)?", raw)
        return float(m.group(0)) if m else 0.0

    chk("纸感底（非纯白）", d.get("bodyBg") not in ("rgb(255, 255, 255)", ""), d.get("bodyBg"))
    chk("卡片是白底", d.get("cardBg") == "rgb(255, 255, 255)", d.get("cardBg"))
    chk("卡片圆角 ≥12px", num("cardR") >= 12, d.get("cardR"))
    chk("卡片有描边", "1px" in (d.get("cardBd") or ""), d.get("cardBd"))
    chk("卡片投影很轻", "rgba(22, 36, 46" in (d.get("cardShadow") or ""), d.get("cardShadow"))
    chk("正文对比度 ≥4.5", num("bodyRatio") >= 4.5, d.get("bodyRatio"))
    chk("h1 对比度 ≥4.5", num("h1Ratio") >= 4.5, d.get("h1Ratio"))
    chk("h1 ≥28px", num("h1Fs") >= 28, d.get("h1Fs"))
    chk("hero 有分隔线", "1px" in (d.get("heroBd") or ""), d.get("heroBd"))
    chk("KPI 值 ≥24px", num("kpiVFs") >= 24, d.get("kpiVFs"))
    chk("figcaption 对比度 ≥4.5", num("capRatio") >= 4.5, d.get("capRatio"))
    chk("SVG 文字对比度 ≥4.5", num("svgFtRatio") >= 4.5, d.get("svgFtRatio"))
    chk("有 hero 抬头", num("nHero") >= 1, d.get("nHero"))
    chk("有 part 分区", num("nPart") >= 1, d.get("nPart"))
    chk("part 有编号", num("nPartMark") >= 1, d.get("nPartMark"))
    chk("有 figure 示意图", num("nFigure") >= 2, d.get("nFigure"))
    chk("有 SVG", num("nSvg") >= 2, d.get("nSvg"))
    chk("SVG 有节点", num("nFn") >= 4, d.get("nFn"))
    chk("SVG 有文字", num("nFt") >= 5, d.get("nFt"))
    chk("SVG 有连接线", num("nFl") >= 2, d.get("nFl"))
    chk("有 figcaption 说明", num("nCap") >= 2, d.get("nCap"))
    chk("有 KPI", num("nKpi") >= 3, d.get("nKpi"))
    chk("有清单", num("nCk") >= 3, d.get("nCk"))
    chk("有标签", num("nChip") + num("nChipEl") >= 1, d.get("nChip"))
    chk("零 emoji", num("nEmoji") == 0, d.get("nEmoji"))

    print("\n" + "=" * 58)
    for name, cond, detail in results:
        print(f"  {'✅' if cond else '❌'} {name}" + (f"  ({detail})" if detail and not cond else ""))
    print(f"\n  ★ 通过 {ok} / {ok + bad}")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
