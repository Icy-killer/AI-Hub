import sys
sys.path.insert(0, '/Users/jiahu/AI-Hub')
from playwright.sync_api import sync_playwright

JS = r"""
() => {
  const out={};
  const cs=getComputedStyle(document.documentElement);
  const names=['--ui-text','--ui-text-2','--ui-text-3','--ui-text-4','--ink','--ink-2','--ink-3','--ink-4',
    '--accent','--accent-hi','--accent-lo','--accent-soft','--accent-ink','--accent-glow',
    '--t-accent','--t-accent-hi','--t-accent-lo','--ui-accent','--ui-accent-text','--ui-accent-fill',
    '--ui-accent-soft','--ui-accent-line','--ui-on-accent','--ui-surface','--ui-surface-2','--ui-surface-solid',
    '--ui-bg','--ui-bg-elev','--ui-bg-sunken','--ui-line','--ui-line-2','--flat-surface','--flat-surface-2','--flat-surface-3',
    '--flat-line','--flat-line-2','--flat-bg','--glass-panel','--glass-nav','--line-1','--line-2','--shadow-3','--radius','--radius-sm'];
  for(const n of names) out[n]=cs.getPropertyValue(n).trim();
  // resolved sample elements
  const probe=(sel)=>{const e=document.querySelector(sel); if(!e) return sel+': MISSING';
    const s=getComputedStyle(e); return sel+': color='+s.color+' bg='+s.backgroundColor+' fs='+s.fontSize;};
  out['__samples']=[
    probe('.db-top h1'), probe('.db-top .top-sub'), probe('.db-card > h3'),
    probe('.db-card > .db-hint'), probe('.db-nav .nav-i'), probe('.db-nav .nav-i.on'),
    probe('.db-drop .db-t'), probe('.db-drop .db-s'), probe('.db-ico'), probe('.db-hint'),
    probe('.db-stepno'), probe('.db-outline-head'), probe('.db-btn'), probe('.db-btn.primary'),
    probe('.brand-name'), probe('.brand-sub'), probe('.db-env'), probe('.db-style .db-sname'),
    probe('.db-style .db-ssum'), probe('.db-aud .db-an'), probe('.db-aud .db-as'),
  ].filter(x=>!x.includes('MISSING'));
  // any element whose text color is a light green on white
  const light=[...document.querySelectorAll('body *')].filter(e=>{
    if(!e.textContent.trim()) return false;
    const s=getComputedStyle(e);
    const c=s.color.match(/rgba?\(([^)]+)\)/); if(!c) return false;
    const p=c[1].split(',').map(Number);
    return p[1]>150 && p[0]<120 && p[2]<160 && p[1]>p[0]+40;
  }).map(e=>({tag:e.tagName, cls:String(e.className).slice(0,40), t:e.textContent.trim().slice(0,30), c:getComputedStyle(e).color}));
  out['__lightgreen']=light.slice(0,25);
  return out;
}
"""

with sync_playwright() as pw:
    b = pw.chromium.launch(headless=True, executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
    p = b.new_page(viewport={'width':1512,'height':945})
    p.goto('http://127.0.0.1:8924/', wait_until='domcontentloaded', timeout=25000)
    p.wait_for_timeout(3000)
    import json
    print(json.dumps(p.evaluate(JS), ensure_ascii=False, indent=1))
    b.close()
