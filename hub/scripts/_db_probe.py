import sys, json
sys.path.insert(0, '/Users/jiahu/AI-Hub')
from playwright.sync_api import sync_playwright

JS = r"""
() => {
  function lum(rgb){
    const [r,g,b]=rgb.map(v=>{v/=255;return v<=0.03928?v/12.92:Math.pow((v+0.055)/1.055,2.4)});
    return 0.2126*r+0.7152*g+0.0722*b;
  }
  function parse(c){
    if(!c) return null;
    const m=c.match(/rgba?\(([^)]+)\)/); if(!m) return null;
    const p=m[1].split(',').map(s=>parseFloat(s));
    return {rgb:[p[0],p[1],p[2]], a:p.length>3?p[3]:1};
  }
  // composite the whole ancestor chain down to the root
  function effBg(el){
    let stack=[], n=el;
    while(n){ const p=parse(getComputedStyle(n).backgroundColor); if(p&&p.a>0) stack.push(p); n=n.parentElement; }
    // root canvas = html bg or body
    const htmlp=parse(getComputedStyle(document.documentElement).backgroundColor);
    let base = (htmlp&&htmlp.a>0)?htmlp.rgb:[255,255,255];
    // composite from outermost to innermost
    for(let i=stack.length-1;i>=0;i--){
      const s=stack[i];
      base = s.rgb.map((v,k)=> v*s.a + base[k]*(1-s.a));
    }
    return base;
  }
  const out=[];
  for(const el of document.querySelectorAll('body *')){
    const r=el.getBoundingClientRect();
    if(r.width<2||r.height<2) continue;
    const cs=getComputedStyle(el);
    if(cs.visibility==='hidden'||cs.display==='none'||parseFloat(cs.opacity)<0.3) continue;
    const txt = Array.from(el.childNodes).filter(n=>n.nodeType===3).map(n=>n.textContent.trim()).join('').trim();
    if(!txt) continue;
    const fgp=parse(cs.color); if(!fgp) continue;
    const bg=effBg(el);
    const fg = fgp.a<1 ? fgp.rgb.map((v,k)=> v*fgp.a + bg[k]*(1-fgp.a)) : fgp.rgb;
    const L1=lum(fg), L2=lum(bg);
    const ratio=(Math.max(L1,L2)+0.05)/(Math.min(L1,L2)+0.05);
    const fs=parseFloat(cs.fontSize), fw=parseInt(cs.fontWeight)||400;
    const large = fs>=24 || (fs>=18.66 && fw>=700);
    const need = large?3:4.5;
    if(ratio < need){
      out.push({tag:el.tagName, cls:(el.className&&el.className.toString().slice(0,50))||'',
        txt:txt.slice(0,36), color:cs.color, bg:'rgb('+bg.map(v=>Math.round(v)).join(',')+')',
        ratio:+ratio.toFixed(2), need, fs, fw});
    }
  }
  return out;
}
"""

with sync_playwright() as pw:
    b = pw.chromium.launch(headless=True, executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
    p = b.new_page(viewport={'width':1512,'height':945})
    errs=[]
    p.on('console', lambda m: errs.append(m.type+': '+m.text) if m.type=='error' else None)
    p.on('pageerror', lambda e: errs.append('PAGEERROR: '+str(e)))
    p.goto('http://127.0.0.1:8924/', wait_until='domcontentloaded', timeout=25000)
    p.wait_for_timeout(3000)
    print("THEME:", p.evaluate("document.documentElement.getAttribute('data-theme')"))
    bad = p.evaluate(JS)
    print("LOW CONTRAST COUNT:", len(bad))
    for x in bad[:70]:
        print(f"  {x['ratio']:>5} need{x['need']} fs{x['fs']} {x['tag']}.{x['cls']} | {x['txt']!r} | {x['color']} on {x['bg']}")
    print("JS ERRORS:", errs[:10])
    b.close()
