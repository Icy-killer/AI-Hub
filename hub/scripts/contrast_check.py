import sys, json
sys.path.insert(0, '/Users/jiahu/AI-Hub')
from playwright.sync_api import sync_playwright

JS = r"""
(sel) => {
  function parse(c){
    if(!c) return null;
    let m = c.match(/^rgba?\(([^)]+)\)$/);
    if(m){ const p=m[1].split(',').map(Number); return {r:p[0],g:p[1],b:p[2],a:p.length>3?p[3]:1}; }
    m = c.match(/^color\(srgb\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)(?:\s*\/\s*([\d.]+))?\)$/);
    if(m){ return {r:+m[1]*255,g:+m[2]*255,b:+m[3]*255,a:m[4]!==undefined?+m[4]:1}; }
    return null;
  }
  // 逐层合成到不透明底（1 = 白底，0 = 黑底）
  function composite(el){
    const stack = [];
    let e = el;
    while(e){
      const bg = parse(getComputedStyle(e).backgroundColor);
      if(bg && bg.a > 0) stack.push(bg);
      e = e.parentElement;
    }
    // ★ 底层基准：页面真正的底是**固定定位的 .v5-backdrop 大图**，
    //   它不是祖先节点，walk 不到 —— 所以按主题给一个实测近似值。
    const isDark = document.documentElement.dataset.theme !== 'light';
    let base = isDark ? {r:18,g:24,b:20,a:1} : {r:246,g:248,b:246,a:1};
    for(let i=stack.length-1;i>=0;i--){
      const t = stack[i];
      base = { r: t.r*t.a + base.r*(1-t.a),
               g: t.g*t.a + base.g*(1-t.a),
               b: t.b*t.a + base.b*(1-t.a), a: 1 };
    }
    return base;
  }
  function lum(c){
    const f = v => { v/=255; return v<=.03928 ? v/12.92 : Math.pow((v+.055)/1.055, 2.4); };
    return .2126*f(c.r)+.7152*f(c.g)+.0722*f(c.b);
  }
  const out=[];
  document.querySelectorAll(sel).forEach((el,i)=>{
    if(i>=6) return;
    const cs = getComputedStyle(el);
    const fg = parse(cs.color);
    if(!fg) return;
    const bg = composite(el);
    // fg 也可能是半透明 → 合成
    const f = { r: fg.r*fg.a + bg.r*(1-fg.a),
                g: fg.g*fg.a + bg.g*(1-fg.a),
                b: fg.b*fg.a + bg.b*(1-fg.a) };
    const l1 = lum(f), l2 = lum(bg);
    const ratio = (Math.max(l1,l2)+.05)/(Math.min(l1,l2)+.05);
    const txt = (el.textContent||'').trim().slice(0,14);
    out.push({sel, txt, ratio: +ratio.toFixed(2), fg: cs.color,
              bg: `rgb(${Math.round(bg.r)},${Math.round(bg.g)},${Math.round(bg.b)})`,
              size: cs.fontSize, ok: ratio >= 4.5});
  });
  return out;
}
"""

def check(port, sels, themes=('dark','light')):
    with sync_playwright() as pw:
        b = pw.chromium.launch(headless=True, executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
        p = b.new_page(viewport={'width':1512,'height':1000})
        for theme in themes:
            p.goto(f'http://127.0.0.1:{port}/', wait_until='domcontentloaded', timeout=25000)
            p.wait_for_timeout(2800)
            p.evaluate(f"() => {{ document.documentElement.dataset.theme='{theme}'; }}")
            p.wait_for_timeout(1400)
            print(f'  --- {theme} ---')
            for s in sels:
                res = p.evaluate(JS, s)
                if not res:
                    print(f'    {s:24} 无匹配'); continue
                r = res[0]
                flag = '✅' if r['ok'] else '❌'
                print(f"    {s:24} {r['ratio']:>5.2f} {flag}  fg={r['fg']:22} bg={r['bg']:18} {r['txt']}")
        b.close()

if __name__ == '__main__':
    port = int(sys.argv[1])
    sels = sys.argv[2].split('|')
    check(port, sels)
