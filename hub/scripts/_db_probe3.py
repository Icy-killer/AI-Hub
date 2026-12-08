import sys, json
sys.path.insert(0, '/Users/jiahu/AI-Hub')
from playwright.sync_api import sync_playwright

JS = r"""
() => {
  const out = {};
  // resolve accent-as-text elements that could be low contrast
  const risky = [];
  for (const el of document.querySelectorAll('body *')) {
    if (!el.textContent || !el.textContent.trim()) continue;
    const txt = Array.from(el.childNodes).filter(n=>n.nodeType===3).map(n=>n.textContent.trim()).join('').trim();
    if (!txt) continue;
    const cs = getComputedStyle(el);
    const m = cs.color.match(/rgba?\(([^)]+)\)/); if(!m) continue;
    const p = m[1].split(',').map(Number);
    // light green-ish text on light bg = risky
    if (p[1] > 140 && p[0] < 160 && p[2] < 190 && p[1] - p[0] > 40) {
      risky.push({tag:el.tagName, cls:String(el.className).slice(0,40), t:txt.slice(0,30), c:cs.color});
    }
  }
  out.riskyLightGreenText = risky.slice(0,20);
  // check .db-flowstep connector ::after (can't read pseudo easily) -> check positions
  const steps = [...document.querySelectorAll('.db-flowstep')].map(e=>{
    const r=e.getBoundingClientRect();
    return {w:Math.round(r.width), h:Math.round(r.height), top:Math.round(r.top)};
  });
  out.flowSteps = steps;
  // button colors
  const btn = document.querySelector('.db-btn.primary');
  if (btn) out.primaryBtn = {color:getComputedStyle(btn).color, bg:getComputedStyle(btn).backgroundColor};
  const nav = document.querySelector('.db-nav .nav-i.on');
  if (nav) out.navOn = {color:getComputedStyle(nav).color, bg:getComputedStyle(nav).backgroundColor};
  // check switch
  const sw = document.querySelector('.db-switch .db-sw-track');
  if (sw) out.switchTrack = {bg:getComputedStyle(sw).backgroundColor, border:getComputedStyle(sw).borderColor};
  // card bg
  const card = document.querySelector('.db-card');
  if (card) out.cardBg = getComputedStyle(card).backgroundColor;
  const body = document.querySelector('body');
  out.bodyBg = getComputedStyle(body).backgroundColor;
  // any element with light green as text
  out.accentText = getComputedStyle(document.documentElement).getPropertyValue('--ui-accent-text').trim();
  out.accent = getComputedStyle(document.documentElement).getPropertyValue('--t-accent').trim();
  return out;
}
"""

with sync_playwright() as pw:
    b = pw.chromium.launch(headless=True, executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
    p = b.new_page(viewport={'width':1512,'height':945})
    p.goto('http://127.0.0.1:8924/', wait_until='domcontentloaded', timeout=25000)
    p.wait_for_timeout(3000)
    print(json.dumps(p.evaluate(JS), ensure_ascii=False, indent=1))
    b.close()
