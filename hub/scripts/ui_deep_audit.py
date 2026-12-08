#!/usr/bin/env python3
"""UI 深度体检：对比度 + 错位 + 溢出 + 扁平化 + 浅色。

★ 2026-12-03：在 ui_audit.py 基础上加**布局检查**（错位/溢出/重叠）。
  用户要求：「不要错位、要扁平化风格、要浅色色系、100% 优化整改到位」。

用法：
    .venv/bin/python hub/scripts/ui_deep_audit.py              # 全量
    .venv/bin/python hub/scripts/ui_deep_audit.py travel       # 单模块
    .venv/bin/python hub/scripts/ui_deep_audit.py --dark
"""
from __future__ import annotations

import argparse
import io
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

PORTS: dict[str, int] = {
    "hub": 8900, "trading": 8910, "meeting": 8911, "news": 8912,
    "fortune": 8913, "handwriting": 8914, "imagegen": 8916, "manju": 8917,
    "plant": 8918, "schedule": 8919, "finance": 8920, "travel": 8921,
    "health": 8922, "lottery": 8923, "docbeautify": 8924, "novel": 8925,
    "novel_publisher": 8926,
}

# ★ 布局 + 视觉检查（在页面里跑）
DEEP_JS = r"""
() => {
  const parse=(c)=>{const m=c.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)/);
    return m?{r:+m[1],g:+m[2],b:+m[3],a:m[4]===undefined?1:+m[4]}:null;};
  const lum=(c)=>{const f=(v)=>{v/=255;return v<=0.03928?v/12.92:Math.pow((v+0.055)/1.055,2.4);};
    return 0.2126*f(c.r)+0.7152*f(c.g)+0.0722*f(c.b);};
  const blend=(fg,bg)=>({r:fg.r*fg.a+bg.r*(1-fg.a),g:fg.g*fg.a+bg.g*(1-fg.a),
    b:fg.b*fg.a+bg.b*(1-fg.a),a:1});

  const pageBg=(()=>{
    const bd=document.querySelector('.v5-backdrop');
    let base={r:255,g:255,b:255,a:1};
    if(bd){
      const bc=parse(getComputedStyle(bd).backgroundColor);
      if(bc&&bc.a>0) base=bc;
    }
    const bodyBg=parse(getComputedStyle(document.body).backgroundColor);
    if(bodyBg&&bodyBg.a>0) base=blend(bodyBg,base);
    return base;
  })();

  const gradOf=(s)=>{
    const bi=s.backgroundImage;
    if(!bi||!bi.includes('gradient')) return null;
    if(bi.includes('conic-gradient')) return null;
    const all=[...bi.matchAll(/rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)/g)]
      .map(m=>({r:+m[1],g:+mm2(m[2]),b:+mm2(m[3]),a:m[4]===undefined?1:+m[4]}));
    function mm2(v){return v}
    if(!all.length) return null;
    const op=all.filter(c=>c.a>=0.95);
    return op.length?op[op.length-1]:all[all.length-1];
  };

  const bgOf=(el)=>{
    const layers=[]; let n=el;
    while(n&&n!==document.documentElement){
      const cs=getComputedStyle(n);
      const c=parse(cs.backgroundColor);
      if(c&&c.a>0) layers.push(c);
      const g=gradOf(cs);
      if(g) layers.push(g);
      n=n.parentElement;
    }
    let out=pageBg;
    for(let i=layers.length-1;i>=0;i--) out=blend(layers[i],out);
    return out;
  };

  const res={
    contrast:[], overflow:[], offscreen:[], tiny:[], overlap:[],
    gradient:0, blur:0, hardShadow:0, darkText:0, fontOk:0, fontBad:0,
    visible:0, theme:document.documentElement.dataset.theme
  };

  const boxes=[];
  for(const el of document.querySelectorAll('body *')){
    const s=getComputedStyle(el);
    if(s.display==='none'||s.visibility==='hidden') continue;
    const rc=el.getBoundingClientRect();
    if(rc.width<2||rc.height<2) continue;

    // 可见渐变（排除 display:none 的装饰层）
    if(s.backgroundImage&&s.backgroundImage.includes('gradient')){
      const cls=(typeof el.className==='string'?el.className:'');
      if(!/v5-grid|v5-vignette|v5-glow/.test(cls)) res.gradient++;
    }
    if(s.backdropFilter&&s.backdropFilter!=='none') res.blur++;
    // 重投影
    const sh=s.boxShadow;
    if(sh&&sh!=='none'){
      const m=sh.match(/(\d+)px\s+(\d+)px\s+(\d+)px/);
      if(m && (+m[1]>8 || +m[2]>8 || +m[3]>18)) res.hardShadow++;
    }

    // 文字
    let t='';
    for(const nd of el.childNodes){ if(nd.nodeType===3) t+=nd.nodeValue; }
    t=t.trim().replace(/\s+/g,' ');
    if(t){
      res.visible++;
      const fg=parse(s.color);
      if(fg){
        const bg=bgOf(el);
        const f2=blend(fg,bg);
        const L1=lum(f2),L2=lum(bg);
        const ratio=(Math.max(L1,L2)+0.05)/(Math.min(L1,L2)+0.05);
        if(ratio<3.0){
          res.contrast.push({t:t.slice(0,20), ratio:+ratio.toFixed(2),
            fg:s.color, cls:(typeof el.className==='string'?el.className:'').slice(0,24)});
        }
        // 暗底 + 暗字
        if(bg.r<90&&bg.g<90&&bg.b<90&&fg.r<110&&fg.g<110&&fg.b<110){
          res.darkText++;
        }
      }
      // 字号过小
      const fs=parseFloat(s.fontSize);
      if(fs && fs<11 && t.length>3){
        res.tiny.push({t:t.slice(0,18), fs, cls:(typeof el.className==='string'?el.className:'').slice(0,22)});
      }
    }

    // ★ 装饰层（背景/网格/光晕）故意超出视口 —— 不是错位，排除
    const deco=/v5-backdrop|v5-grid|v5-vignette|v5-glow|v5-bg-|deco|::/.test(
      (typeof el.className==='string'?el.className:''));

    // ★ SVG 元素的 scrollWidth/clientWidth 不是布局溢出度量
    //   （Chrome 对 SVG <text>：clientWidth=字形 advance 宽，
    //    scrollWidth=墨迹宽，CJK 天然差一截 → 误报）
    //   → 溢出/出屏检查跳过 SVG 命名空间元素。
    const isSvg = el.namespaceURI === 'http://www.w3.org/2000/svg';

    // 横向溢出（内容比容器宽 → 错位）
    // ★ 2026-12-03：也要看**可滚动祖先** ——
    //   宽表放在 overflow-x:auto 的容器里横向滚动是设计如此（如 trading 交易台），
    //   只看元素自身的 overflow-x 会误报。
    const inScroller=(node)=>{
      let n=node;
      while(n && n!==document.body){
        const cs2=getComputedStyle(n);
        if(cs2.overflowX==='auto'||cs2.overflowX==='scroll') return true;
        n=n.parentElement;
      }
      return false;
    };
    if(!deco && !isSvg && el.scrollWidth > el.clientWidth + 6 && el.clientWidth>0){
      const ov=s.overflowX;
      if(ov!=='auto'&&ov!=='scroll'&&ov!=='hidden' && !inScroller(el)){
        res.overflow.push({cls:(typeof el.className==='string'?el.className:'').slice(0,26),
          need:el.scrollWidth, have:el.clientWidth,
          txt:(el.innerText||'').trim().slice(0,24)});
      }
    }
    // 元素超出视口右边界（错位）
    if(!deco && !isSvg && rc.right > innerWidth+6 && rc.width>4 && rc.top<innerHeight && rc.bottom>0){
      const par=el.parentElement;
      const pcs=par?getComputedStyle(par):null;
      if(pcs && pcs.overflowX!=='auto' && pcs.overflowX!=='scroll' && pcs.overflowX!=='hidden'){
        res.offscreen.push({cls:(typeof el.className==='string'?el.className:'').slice(0,26),
          right:Math.round(rc.right), vw:innerWidth,
          txt:(el.innerText||'').trim().slice(0,24)});
      }
    }
    // 收集盒子供重叠检测（只看有文字的块级元素）
    if(t && rc.width>30 && rc.height>14){
      boxes.push({el, r:rc, t, cls:(typeof el.className==='string'?el.className:'').slice(0,20)});
    }
  }

  // 文字块重叠（错位的另一种表现）
  for(let i=0;i<boxes.length && i<400;i++){
    for(let j=i+1;j<boxes.length && j<i+40;j++){
      const a=boxes[i], b=boxes[j];
      if(a.el.contains(b.el)||b.el.contains(a.el)) continue;
      const ix=Math.min(a.r.right,b.r.right)-Math.max(a.r.left,b.r.left);
      const iy=Math.min(a.r.bottom,b.r.bottom)-Math.max(a.r.top,b.r.top);
      if(ix>6&&iy>6){
        const areaA=a.r.width*a.r.height, areaB=b.r.width*b.r.height;
        const inter=ix*iy;
        // ★ 收紧：必须两者都有非透明背景（否则只是相邻布局）
        const ba=parse(getComputedStyle(a.el).backgroundColor);
        const bb=parse(getComputedStyle(b.el).backgroundColor);
        const aHasBg=ba&&ba.a>0.05, bHasBg=bb&&bb.a>0.05;
        if(aHasBg&&bHasBg && inter/Math.min(areaA,areaB)>0.55){
          res.overlap.push({a:a.t.slice(0,18), b:b.t.slice(0,18),
            aCls:a.cls, bCls:b.cls});
        }
      }
    }
  }
  return res;
}
"""


def run(only: list[str], dark: bool) -> int:
    from playwright.sync_api import sync_playwright
    from PIL import Image

    targets = {k: v for k, v in PORTS.items() if not only or k in only}
    bad_modules: list[str] = []
    total_issues = 0

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=True,
            executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        )
        for name, port in targets.items():
            ctx = browser.new_context(viewport={"width": 1512, "height": 945})
            page = ctx.new_page()
            errs: list[str] = []
            page.on("pageerror", lambda e: errs.append(str(e)[:90]))
            try:
                page.goto(f"http://127.0.0.1:{port}/",
                          wait_until="domcontentloaded", timeout=20000)
                page.wait_for_timeout(2800)
            except Exception as exc:
                print(f"  ❌ {name:12} 打不开：{str(exc)[:50]}")
                bad_modules.append(name)
                total_issues += 1
                ctx.close()
                continue

            if dark:
                for _ in range(2):
                    page.evaluate(
                        "() => { const b=document.querySelector('[data-v5-theme-btn]');"
                        " if(b) b.click(); }"
                    )
                    page.wait_for_timeout(700)
                page.wait_for_timeout(800)

            # 收集所有 tab
            tabs = page.evaluate(
                "() => [...new Set([...document.querySelectorAll('[data-tab],[data-view],[data-v]')]"
                ".map(e=>e.dataset.tab||e.dataset.view||e.dataset.v).filter(Boolean))]"
            )
            agg = {"contrast": [], "overflow": [], "offscreen": [], "tiny": [],
                   "overlap": [], "gradient": 0, "blur": 0, "hardShadow": 0,
                   "darkText": 0}
            for tab in (tabs or [None]):
                if tab:
                    page.evaluate(
                        "(t) => { const e=document.querySelector('[data-tab=\"'+t+'\"]')"
                        " || document.querySelector('[data-view=\"'+t+'\"]')"
                        " || document.querySelector('[data-v=\"'+t+'\"]'); if(e) e.click(); }",
                        tab,
                    )
                    page.wait_for_timeout(1400)
                try:
                    r = page.evaluate(DEEP_JS)
                except Exception as exc:
                    print(f"       ⚠️ tab {tab}: {str(exc)[:50]}")
                    continue
                for k in ("contrast", "overflow", "offscreen", "tiny", "overlap"):
                    for x in r[k]:
                        x = dict(x)
                        x["tab"] = tab or "-"
                        agg[k].append(x)
                for k in ("gradient", "blur", "hardShadow", "darkText"):
                    agg[k] += r[k]

            issues = (len(agg["contrast"]) + len(agg["overflow"])
                      + len(agg["offscreen"]) + len(agg["overlap"]))
            total_issues += issues
            flag = "✅" if issues == 0 else "⚠️"
            if issues:
                bad_modules.append(name)
            print(f"  {flag} {name:12} {dark and 'dark' or 'light':5} "
                  f"对比度={len(agg['contrast']):2} 溢出={len(agg['overflow']):2} "
                  f"出屏={len(agg['offscreen']):2} 重叠={len(agg['overlap']):2} "
                  f"暗字暗底={agg['darkText']:2} 渐变={agg['gradient']:2} "
                  f"重投影={agg['hardShadow']:2} 小字={len(agg['tiny']):2}")
            for x in agg["contrast"][:4]:
                print(f"       [{x['tab']}] 对比度 {x['ratio']} '{x['t']}' .{x['cls']}")
            for x in agg["overflow"][:3]:
                print(f"       [{x['tab']}] 溢出 .{x['cls']} 需要 {x['need']}px 只有 {x['have']}px")
            for x in agg["offscreen"][:3]:
                print(f"       [{x['tab']}] 出屏 .{x['cls']} 右边界 {x['right']} > 视口 {x['vw']}")
            for x in agg["overlap"][:3]:
                print(f"       [{x['tab']}] 重叠 '{x['a']}' × '{x['b']}'")
            try:
                ctx.close()
            except Exception:
                pass
        try:
            browser.close()
        except Exception:
            pass

    print()
    if bad_modules:
        print(f"⚠️ {len(bad_modules)} 个模块有问题：{', '.join(bad_modules)}")
        return total_issues
    print("✅ 全部通过")
    return 0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("modules", nargs="*")
    ap.add_argument("--dark", action="store_true")
    args = ap.parse_args()
    print("=== UI 深度体检（对比度 + 错位 + 溢出 + 扁平化）===")
    sys.exit(0 if run(args.modules, args.dark) == 0 else 1)


if __name__ == "__main__":
    main()
