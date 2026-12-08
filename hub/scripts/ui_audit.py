#!/usr/bin/env python3
"""全局 UI 体检：一个命令跑完所有模块。

★ 为什么要有这个（2026-12-02）：
  用户连续反馈多个模块「黑底深色字」「找不到功能入口」「只有外壳没有内容」。
  这些问题**光看代码看不出来**，必须实测。本脚本把这一套实测固化成一条命令，
  以后任何模块改动后都能一键回归。

用法：
    .venv/bin/python hub/scripts/ui_audit.py            # 全量
    .venv/bin/python hub/scripts/ui_audit.py travel     # 只跑 travel
    .venv/bin/python hub/scripts/ui_audit.py --dark     # 额外跑暗色主题
"""
from __future__ import annotations

import argparse
import collections
import io
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# ★ 端口表 —— 新增模块时改这里
PORTS: dict[str, int] = {
    "hub": 8900,
    "trading": 8910,
    "meeting": 8911,
    "news": 8912,
    "fortune": 8913,
    "handwriting": 8914,
    "imagegen": 8916,
    "manju": 8917,
    "plant": 8918,
    "schedule": 8919,
    "finance": 8920,
    "travel": 8921,
    "health": 8922,
    "lottery": 8923,
    "docbeautify": 8924,
}

# ★ 在页面里跑的审计 JS。
#   已修过的坑（改这段之前先读 hub/scripts/ui_audit.py 顶部注释）：
#   1) 底色在 fixed 的 .v5-backdrop 上 —— 它是 DOM **兄弟**不是祖先，
#      往上找不到会全算成黑底 → 一堆 1.27:1 假警报。
#   2) 渐变底色要解析 backgroundImage 的首个色标参与合成，
#      否则「朱红渐变底 + 象牙白字」会被算成 1.09:1 假警报。
AUDIT_JS = r"""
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
      const bi=getComputedStyle(bd).backgroundImage;
      if(bi&&bi.includes('gradient')){
        const mm=bi.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)/);
        if(mm) base=blend({r:+mm[1],g:+mm[2],b:+mm[3],a:mm[4]===undefined?1:+mm[4]},base);
      }
    }
    const bodyBg=parse(getComputedStyle(document.body).backgroundColor);
    if(bodyBg&&bodyBg.a>0) base=blend(bodyBg,base);
    return base;
  })();

  // ★ 从元素往上找底色。**每一层都要看 backgroundImage** ——
  //   文字可能在子元素上、底色在父元素的渐变里
  //   （例：meeting 的 .todaybar 是渐变，.tb-d 是它的子元素）。
  const gradOf=(s)=>{
    const bi=s.backgroundImage;
    if(!bi||!bi.includes('gradient')) return null;
    // ★ conic-gradient 常常是「圆环/进度圈」，中间是空的（有 ::after 盖片），
    //   拿它的色标当整块底色 → 误报一大片。
    //   只有 linear/radial 且**没有**配套 ::after 遮片时才参与合成。
    if(bi.includes('conic-gradient')) return null;
    const all=[...bi.matchAll(/rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)/g)]
      .map(m=>({r:+m[1],g:+m[2],b:+m[3],a:m[4]===undefined?1:+m[4]}));
    if(!all.length) return null;
    const opaque=all.filter(c=>c.a>=0.95);
    return opaque.length?opaque[opaque.length-1]:all[all.length-1];
  };
  // ★ 半透明层必须**逐层叠加**，不能跳过 ——
  //   暗色主题下卡片是 rgba(255,255,255,.047) 这种半透明，
  //   如果只在遇到不透明层时返回，底色会算到「页面底」上（亮色主题下是白），
  //   于是近白文字被判成「白底白字 1.12:1」—— 全是假警报。
  const bgOf=(el)=>{
    // ★ 关键：先收集**所有**祖先的背景层，再自底向上合成。
    //   旧写法「遇到不透明层就返回」在暗色主题下会算错：
    //   卡片是 rgba(255,255,255,.05) 这种半透明，
    //   如果跳过它继续往上，就会落到亮色的 pageBg → 误判「白底白字」。
    const layers=[];
    let n=el;
    while(n&&n!==document.documentElement){
      const cs=getComputedStyle(n);
      const c=parse(cs.backgroundColor);
      if(c&&c.a>0) layers.push(c);
      const g=gradOf(cs);
      if(g) layers.push(g);
      n=n.parentElement;
    }
    // pageBg 永远在最底
    let out=pageBg;
    // layers 是从近到远，反向合成（远的先铺，近的盖上）
    for(let i=layers.length-1;i>=0;i--) out=blend(layers[i],out);
    return out;
  };

  const bad=[]; let grad=0, blur=0;
  const darkEls=[];
  for(const el of document.querySelectorAll('body *')){
    const s=getComputedStyle(el);
    if(s.backgroundImage&&s.backgroundImage.includes('gradient')) grad++;
    if(s.backdropFilter&&s.backdropFilter!=='none') blur++;
    const m=s.backgroundColor.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/);
    if(m&&+m[1]<70&&+m[2]<70&&+m[3]<70&&s.backgroundColor!=='rgba(0, 0, 0, 0)')
      darkEls.push(((typeof el.className==='string'?el.className:'').slice(0,26)||el.tagName)
                   +' '+s.backgroundColor);
    // ★ 只取**直接文本节点**的内容 ——
    //   textContent 会把整棵子树拼起来（报纸类模块就是整页 HTML），
    //   既污染输出，也会误判元素尺寸。
    let t='';
    for(const n of el.childNodes){ if(n.nodeType===3) t+=n.nodeValue; }
    t=t.trim().replace(/\s+/g,' ');
    if(!t) continue;
    const rc=el.getBoundingClientRect();
    if(rc.width<2||rc.height<2) continue;
    if(s.visibility==='hidden'||s.display==='none'||+s.opacity<0.15) continue;
    const fg=parse(s.color); if(!fg) continue;
    let bg=bgOf(el);
    const bi=s.backgroundImage;
    if(bi&&bi.includes('gradient')){
      // ★ 取渐变里的**最后一个**色标（渐变到那里结束），
      //   并用「不透明色优先」：半透明的第一个色标常是叠在深底上的透明层，
      //   直接拿去合成会算出完全错误的底色。
      const all=[...bi.matchAll(/rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)/g)]
        .map(m=>({r:+m[1],g:+m[2],b:+m[3],a:m[4]===undefined?1:+m[4]}));
      if(all.length){
        const opaque=all.filter(c=>c.a>=0.95);
        const pick=opaque.length?opaque[opaque.length-1]:all[all.length-1];
        bg=blend(pick,bg);
      }
    }
    const f2=blend(fg,bg);
    const L1=lum(f2),L2=lum(bg);
    const ratio=(Math.max(L1,L2)+0.05)/(Math.min(L1,L2)+0.05);
    if(ratio<3.0) bad.push({t:t.slice(0,18), ratio:+ratio.toFixed(2), fg:s.color,
      bg:'rgb('+Math.round(bg.r)+','+Math.round(bg.g)+','+Math.round(bg.b)+')',
      cls:(typeof el.className==='string'?el.className:'').slice(0,24)});
  }
  const tl=document.querySelector('h1,.top-title,.brand-name');
  return {theme:document.documentElement.dataset.theme, bad, grad, blur,
          darkEls:darkEls.slice(0,6), darkN:darkEls.length,
          svgs:document.querySelectorAll('svg').length,
          title: tl?tl.innerText.slice(0,22):'',
          actions:[...new Set([...document.querySelectorAll('[data-act]')].map(e=>e.dataset.act))],
          tabs:[...new Set([...document.querySelectorAll('[data-tab],[data-view]')]
                          .map(e=>e.dataset.tab||e.dataset.view).filter(Boolean))]};
}
"""


def orphan_routes(module: str) -> list[str]:
    """后端有路由、前端从不调用 —— 「只有后端没有前端」的功能入口缺失。"""
    mdir = ROOT / "hub" / "modules" / module
    srv = mdir / "server.py"
    if not srv.exists():
        return []
    text = srv.read_text(encoding="utf-8")
    routes: dict[str, set[str]] = {}
    for m in re.finditer(r'@app\.(get|post|delete|put|patch)\(\s*"([^"]+)"', text):
        routes.setdefault(m.group(2), set()).add(m.group(1).upper())

    used: set[str] = set()

    def norm(path: str) -> str:
        """归一化成「后端路由的样子」：去 query、去模板变量。"""
        path = path.split("?")[0]
        path = re.sub(r"\$\{[^}]+\}", "{}", path)
        path = re.sub(r"\{[^}]+\}", "{}", path)
        return path.rstrip("/") or "/"

    for js in mdir.rglob("*.js"):
        if "node_modules" in str(js):
            continue
        body = js.read_text(encoding="utf-8", errors="ignore")
        for p in re.findall(r"api\(\s*[`'\"]([^`'\"]+)", body):
            used.add(norm(p))
        # 有些模块直接用 fetch() 调
        for p in re.findall(r"fetch\(\s*[`'\"]([^`'\"]+)", body):
            used.add(norm(p))
        # 有些写在 python 内嵌的 HTML 里
    for py in mdir.glob("*.py"):
        body = py.read_text(encoding="utf-8", errors="ignore")
        for p in re.findall(r"/api/[a-z0-9_\-/{}]+", body):
            used.add(norm(p))

    out = []
    for path in sorted(routes):
        n = re.sub(r"\{[^}]+\}", "{}", path).rstrip("/") or "/"
        if n not in used and path != "/":
            out.append(f"{path} ({','.join(sorted(routes[path]))})")
    return out


def audit(only: list[str], dark: bool) -> int:
    from playwright.sync_api import sync_playwright
    from PIL import Image

    targets = {k: v for k, v in PORTS.items() if not only or k in only}
    failures = 0

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=True,
            executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        )
        for name, port in targets.items():
            ctx = browser.new_context(viewport={"width": 1512, "height": 945})
            page = ctx.new_page()
            errs: list[str] = []
            http4xx: list[tuple[int, str]] = []
            page.on("pageerror", lambda e: errs.append(str(e)[:100]))
            page.on(
                "response",
                lambda r: http4xx.append((r.status, r.url.split(str(port))[-1]))
                if r.status >= 400
                else None,
            )
            try:
                page.goto(f"http://127.0.0.1:{port}/", wait_until="domcontentloaded", timeout=20000)
                page.wait_for_timeout(2600)
            except Exception as exc:
                print(f"  ❌ {name:12} 打不开：{str(exc)[:60]}")
                failures += 1
                ctx.close()
                continue

            themes = ["light"] + (["dark"] if dark else [])
            for theme in themes:
                if theme == "dark":
                    for _ in range(2):
                        page.evaluate(
                            "() => { const b=document.querySelector('[data-v5-theme-btn]');"
                            " if(b) b.click(); }"
                        )
                        page.wait_for_timeout(700)
                    page.wait_for_timeout(800)

                shot = page.screenshot()
                im = Image.open(io.BytesIO(shot)).convert("RGB").resize((152, 95))
                # ★ Pillow 12+ 里 getdata() 已废弃 → 用 get_flattened_data()
                cnt = collections.Counter(
                    im.get_flattened_data()
                    if hasattr(im, "get_flattened_data")
                    else im.getdata()
                )
                total = 152 * 95
                darkpx = sum(c for px, c in cnt.items() if sum(px) / 3 < 100)

                # 每个 tab 都测一遍
                tabs = page.evaluate(AUDIT_JS)["tabs"]
                worst = []
                for tab in tabs or [None]:
                    if tab:
                        page.evaluate(
                            "(t) => { const e=document.querySelector('[data-tab=\"'+t+'\"]')"
                            " || document.querySelector('[data-view=\"'+t+'\"]'); if(e) e.click(); }",
                            tab,
                        )
                        page.wait_for_timeout(1500)
                    r = page.evaluate(AUDIT_JS)
                    for x in r["bad"]:
                        worst.append((tab or "-", x))

                flag = "✅"
                if worst or errs or http4xx:
                    flag = "⚠️"
                    failures += 1
                pct_dark = darkpx * 100 // total
                theme_note = ""
                if theme == "light" and pct_dark > 30:
                    theme_note = f" ⚠️亮色主题却有 {pct_dark}% 暗像素"
                    failures += 1
                print(
                    f"  {flag} {name:12} {theme:5} 主题={r['theme']:6} "
                    f"暗像素={pct_dark:3}% 低对比={len(worst):2} "
                    f"渐变={r['grad']:2} 毛玻璃={r['blur']:2} "
                    f"4xx={len(http4xx):2} JS错误={len(errs):2}{theme_note}"
                )
                seen = set()
                for tab, x in worst[:6]:
                    key = (x["cls"], x["fg"])
                    if key in seen:
                        continue
                    seen.add(key)
                    # ★ 只打印自己这行的内容 —— 报纸类模块会把整页 HTML
                    #   当成 textContent，污染输出。
                    frag = x["t"].replace("\n", " ")[:40]
                    print(f"       [{tab}] {x['ratio']:5} {frag!r} fg={x['fg']} bg={x['bg']} .{x['cls']}")
                for s, u in http4xx[:3]:
                    print(f"       4xx {s} {u}")
                for e in errs[:2]:
                    print(f"       JS {e}")

            # 孤儿路由
            try:
                orph = orphan_routes(name)
            except Exception:
                orph = []
            if orph:
                print(f"       ⚪ 孤儿路由（后端有、前端没入口）：{len(orph)}")
                for o in orph[:8]:
                    print(f"          {o}")

            try:
                ctx.close()
            except Exception:
                pass
        try:
            browser.close()
        except Exception:
            pass
    return failures


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("modules", nargs="*", help="只跑指定模块")
    ap.add_argument("--dark", action="store_true", help="额外跑暗色主题")
    args = ap.parse_args()
    print("=== 全局 UI 体检 ===")
    fails = audit(args.modules, args.dark)
    print()
    if fails:
        print(f"⚠️ {fails} 项有问题")
        sys.exit(1)
    print("✅ 全部通过")


if __name__ == "__main__":
    main()
