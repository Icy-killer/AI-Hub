import sys
sys.path.insert(0, '/Users/jiahu/AI-Hub')
from playwright.sync_api import sync_playwright

JS = r"""
() => {
  function parse(c){
    if(!c) return null;
    let m = c.match(/^rgba?\(([^)]+)\)$/);
    if(m){ const p=m[1].split(',').map(Number); return {r:p[0],g:p[1],b:p[2],a:p.length>3?p[3]:1}; }
    m = c.match(/^color\(srgb\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)(?:\s*\/\s*([\d.]+))?\)$/);
    if(m){ return {r:+m[1]*255,g:+m[2]*255,b:+m[3]*255,a:m[4]!==undefined?+m[4]:1}; }
    return null;
  }
  function composite(el, isDark){
    const stack=[]; let e=el;
    while(e){ const bg=parse(getComputedStyle(e).backgroundColor);
      if(bg&&bg.a>0) stack.push(bg); e=e.parentElement; }
    let base = isDark ? {r:20,g:26,b:22,a:1} : {r:246,g:248,b:246,a:1};
    for(let i=stack.length-1;i>=0;i--){ const t=stack[i];
      base={r:t.r*t.a+base.r*(1-t.a), g:t.g*t.a+base.g*(1-t.a), b:t.b*t.a+base.b*(1-t.a), a:1}; }
    return base;
  }
  function lum(c){ const f=v=>{v/=255;return v<=.03928?v/12.92:Math.pow((v+.055)/1.055,2.4)};
    return .2126*f(c.r)+.7152*f(c.g)+.0722*f(c.b); }
  const isDark = document.documentElement.dataset.theme !== 'light';
  const BAD = [];
  // 遍历所有可见文本节点所在的元素
  const seen = new Set();
  document.querySelectorAll('#content *, .side *, #sidebar *, .main *, body > div:not(.v5-backdrop):not(.v5-grid):not(.v5-vignette):not(.v5-glow) *').forEach(el=>{
    if(el.children.length > 0) return;           // 只看叶子（直接装文字的）
    const txt = (el.textContent||'').trim();
    if(!txt || txt.length === 0) return;
    const r = el.getBoundingClientRect();
    if(r.width < 4 || r.height < 4) return;
    if(el.offsetParent === null && getComputedStyle(el).position !== 'fixed') return;  // 隐藏
    // ★ 祖先/自身有渐变或图片背景 → 无法用纯色合成测量（如 .brand-logo 的绿渐变底），跳过
    let ae = el, hasImg = false;
    while(ae){ const cs2 = getComputedStyle(ae);
      if(cs2.backgroundImage && cs2.backgroundImage !== 'none'){ hasImg = true; break; }
      ae = ae.parentElement; }
    if(hasImg) return;
    const cs = getComputedStyle(el);
    if(cs.visibility === 'hidden' || cs.display === 'none' || +cs.opacity === 0) return;
    const fs = parseFloat(cs.fontSize);
    if(!fs) return;
    const fg = parse(cs.color);
    if(!fg) return;
    const bg = composite(el, isDark);
    const f = { r: fg.r*fg.a+bg.r*(1-fg.a), g: fg.g*fg.a+bg.g*(1-fg.a), b: fg.b*fg.a+bg.b*(1-fg.a) };
    const l1 = lum(f), l2 = lum(bg);
    const ratio = (Math.max(l1,l2)+.05)/(Math.min(l1,l2)+.05);
    // WCAG AA：大字号(>=18.66px bold or >=24px) 3:1，其余 4.5:1
    const big = fs >= 24 || (fs >= 18.66 && +cs.fontWeight >= 700);
    const need = big ? 3.0 : 4.5;
    if(ratio < need){
      const key = `${el.tagName}.${(el.className||'').toString().slice(0,30)}|${cs.color}`;
      if(seen.has(key)) return;
      seen.add(key);
      BAD.push({ratio:+ratio.toFixed(2), need, txt:txt.slice(0,18),
                cls:`${el.tagName}.${(el.className||'').toString().slice(0,32)}`,
                fg:cs.color, bg:`rgb(${Math.round(bg.r)},${Math.round(bg.g)},${Math.round(bg.b)})`, fs});
    }
  });
  return BAD.sort((a,b)=>a.ratio-b.ratio).slice(0, 8);
}
"""

PORTS = {'hub':8900,'trading':8910,'meeting':8911,'news':8912,'fortune':8913,
         'handwriting':8914,'imagegen':8916,'manju':8917,'plant':8918,
         'schedule':8919,'finance':8920,'travel':8921,'health':8922,'lottery':8923}

with sync_playwright() as pw:
    b = pw.chromium.launch(headless=True, executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
    p = b.new_page(viewport={'width':1512,'height':1000})
    total = 0
    for name, port in PORTS.items():
        for theme in ('dark','light'):
            try:
                p.goto(f'http://127.0.0.1:{port}/', wait_until='domcontentloaded', timeout=25000)
                p.wait_for_timeout(2600)
                p.evaluate(f"() => {{ document.documentElement.dataset.theme='{theme}'; }}")
                p.wait_for_timeout(1200)
                bad = p.evaluate(JS)
            except Exception as e:
                print(f'  {name:11} {theme:5} 打不开: {str(e)[:40]}'); continue
            if bad:
                total += len(bad)
                print(f'  ❌ {name:11} {theme:5} {len(bad)} 处不达标')
                for x in bad[:4]:
                    print(f"       {x['ratio']:>5.2f}/{x['need']} {x['cls'][:38]:40} {x['txt'][:14]}")
            else:
                print(f'  ✅ {name:11} {theme:5}')
    print(f'\n合计不达标: {total}')
    b.close()
