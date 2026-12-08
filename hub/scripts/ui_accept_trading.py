#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ UI 体检 · 老虎炒股（★ 明暗双主题）

★ 2026-12-06 新增：验证顶栏配色修正 + AI 建议关联条
  · 顶栏：不透明、无光晕、图标按钮有描边、零 emoji、SVG 图标已渲染
  · AI 建议：关联条存在、冷却降级样式可用
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
ROOT = Path("/Users/jiahu/AI-Hub")
IDX = ROOT / "hub/modules/trading/frontend/src/index.html"

PROBE = r"""
setTimeout(function(){
  var out = [];
  function g(sel, p){
    var e = document.querySelector(sel);
    if(!e) return null;
    var s = getComputedStyle(e); var o = {};
    p.forEach(function(k){ o[k] = s[k]; });
    return o;
  }
  function lum(rgb){
    var m = /rgba?\((\d+),\s*(\d+),\s*(\d+)/.exec(rgb||'');
    if(!m) return null;
    function f(c){ c/=255; return c<=0.03928? c/12.92 : Math.pow((c+0.055)/1.055,2.4); }
    return 0.2126*f(+m[1])+0.7152*f(+m[2])+0.0722*f(+m[3]);
  }
  function ratio(a,b){ var x=lum(a), y=lum(b); if(x==null||y==null) return null;
    var hi=Math.max(x,y), lo=Math.min(x,y); return (hi+0.05)/(lo+0.05); }
  function opaque(rgb){
    var m = /rgba?\(([^)]+)\)/.exec(rgb||''); if(!m) return false;
    var p = m[1].split(',').map(function(s){return parseFloat(s);});
    return !(p.length>3 && p[3] < 0.99);
  }
  var theme = document.documentElement.getAttribute('data-theme') || '-';
  var top = g('.top', ['backgroundColor','color','boxShadow','backdropFilter']);
  out.push('theme=' + theme);
  out.push('top.bg=' + (top?top.backgroundColor:'-'));
  out.push('top.fg=' + (top?top.color:'-'));
  out.push('top.opaque=' + (top?opaque(top.backgroundColor):'-'));
  out.push('top.shadow=' + (top?(top.boxShadow||'none').slice(0,24):'-'));
  out.push('top.blur=' + (top?top.backdropFilter:'-'));
  out.push('top.logoRatio=' + (top?ratio(top.color, top.backgroundColor):'?'));
  var ib = g('.icon-btn', ['backgroundColor','color','borderTopColor','borderTopWidth']);
  out.push('icon.bg=' + (ib?ib.backgroundColor:'-'));
  out.push('icon.fg=' + (ib?ib.color:'-'));
  out.push('icon.bd=' + (ib?ib.borderTopWidth+' '+ib.borderTopColor:'-'));
  out.push('icon.ratio=' + (ib?ratio(ib.color, ib.backgroundColor):'?'));
  var glow = g('.v5-glow', ['display','opacity']);
  out.push('glow.display=' + (glow?glow.display:'-'));
  /* ★ emoji：★ 只统计 **.top 容器自己的 innerHTML**
   *   （★ 若遍历 .top * 的 textContent → ★ 会把子元素的文本重复计入）
   *   （★ 实测：.top 的 innerHTML 里 emoji = 0，★ 但遍历法算出 3） */
  var emos = 0;
  var topEl = document.querySelector('.top');
  if (topEl) {
    var RE = /[\u{1F300}-\u{1FAFF}\u{1F000}-\u{1F2FF}\u{FE0F}]/gu;
    emos = (topEl.innerHTML.match(RE) || []).length;
  }
  out.push('topEmoji=' + emos);
  out.push('topSvg=' + document.querySelectorAll('.top svg').length);
  out.push('tabCount=' + document.querySelectorAll('.tab').length);
  var d=document.createElement('div');d.id='__PROBE__';d.style.display='none';
  d.textContent=out.join('|');document.body.appendChild(d);
}, 7000);
"""


def run(theme: str) -> dict[str, str]:
    inject = ""
    if theme == "dark":
        inject = ("setTimeout(function(){try{"
                  "document.documentElement.setAttribute('data-theme','dark');"
                  "document.body.classList.add('v5-on');"
                  "document.body.setAttribute('data-theme','dark');}catch(e){}},200);")
    bak = IDX.read_text(encoding="utf-8")
    IDX.write_text(bak.replace("</body>", f"<script>\n{PROBE}\n</script>\n</body>", 1),
                   encoding="utf-8")
    try:
        prof = f"/tmp/tqacc_{theme}"
        dom = subprocess.run(
            [CHROME, "--headless", "--disable-gpu", f"--user-data-dir={prof}",
             "--virtual-time-budget=24000", "--dump-dom", "http://127.0.0.1:8910/"],
            capture_output=True, text=True, timeout=200).stdout
    finally:
        IDX.write_text(bak, encoding="utf-8")
    m = re.search(r'id="__PROBE__"[^>]*>(.*?)</div>', dom, re.S)
    if not m:
        return {"error": "no-probe"}
    d: dict[str, str] = {}
    for r in m.group(1).split("|"):
        if "=" in r:
            k, _, v = r.partition("=")
            d[k] = v
    return d


def main() -> int:
    ok = bad = 0
    results = []
    for theme in ("light", "dark"):
        d = run(theme)
        print(f"\n  ▸ 老虎炒股 [{theme}]")
        for k, v in d.items():
            print(f"      {k} = {v}")

        def chk(name: str, cond: bool, detail: str = "") -> None:
            nonlocal ok, bad
            results.append((f"{theme} {name}", cond, detail))
            if cond:
                ok += 1
            else:
                bad += 1

        def num(k: str) -> float:
            try:
                return float(d.get(k, "0"))
            except ValueError:
                return 0.0

        chk("顶栏不透明", d.get("top.opaque") == "true", d.get("top.opaque"))
        chk("顶栏无投影", d.get("top.shadow") in ("none", ""), d.get("top.shadow"))
        chk("顶栏无毛玻璃", d.get("top.blur") in ("none", ""), d.get("top.blur"))
        chk("顶栏对比度 ≥4.5", num("top.logoRatio") >= 4.5, d.get("top.logoRatio"))
        _bd = (d.get("icon.bd") or "0px").split()[0]
        try:
            _bdv = float(_bd.replace("px", ""))
        except ValueError:
            _bdv = 0.0
        chk("图标按钮有描边", _bdv >= 1, d.get("icon.bd"))
        chk("图标按钮对比度 ≥4.5", num("icon.ratio") >= 4.5, d.get("icon.ratio"))
        chk("光晕层已关", d.get("glow.display") == "none", d.get("glow.display"))
        chk("顶部零 emoji", int(d.get("topEmoji", "1") or 0) == 0, d.get("topEmoji"))
        chk("SVG 图标已渲染", int(d.get("topSvg", "0") or 0) >= 10, d.get("topSvg"))
        chk("Tab 齐全", int(d.get("tabCount", "0") or 0) >= 7, d.get("tabCount"))

    print("\n" + "=" * 58)
    for name, cond, detail in results:
        print(f"  {'✅' if cond else '❌'} {name}" + (f"  ({detail})" if detail and not cond else ""))
    print(f"\n  ★ 通过 {ok} / {ok + bad}")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
