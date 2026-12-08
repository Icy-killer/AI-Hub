import sys
sys.path.insert(0, '/Users/jiahu/AI-Hub')
from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    b = pw.chromium.launch(headless=True, executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
    p = b.new_page(viewport={'width':1512,'height':945})
    reqs=[]
    p.on('response', lambda r: reqs.append((r.status, r.url)) if r.status>=400 else None)
    errs=[]
    p.on('console', lambda m: errs.append(m.type+': '+m.text) if m.type=='error' else None)
    p.on('pageerror', lambda e: errs.append('PAGEERROR: '+str(e)))
    p.goto('http://127.0.0.1:8924/', wait_until='domcontentloaded', timeout=25000)
    p.wait_for_timeout(3500)
    print("HTTP >=400:")
    for s,u in reqs: print('  ',s,u)
    print("JS ERRORS:", errs)
    # flow card presence
    print("flow steps:", p.eval_on_selector_all('.db-flowstep', 'els=>els.map(e=>e.textContent.replace(/\\s+/g," ").trim())'))
    print("flow card?", p.eval_on_selector_all('.db-flowcard','e=>e.length'))
    print("settings card?", p.eval_on_selector_all('[data-seg="length"]','e=>e.length'))
    print("len buttons:", p.eval_on_selector_all('[data-len]','els=>els.map(e=>e.textContent.trim()+"|"+e.className)'))
    print("illus switch?", p.eval_on_selector_all('#chkIllus','e=>e.length'))
    b.close()
