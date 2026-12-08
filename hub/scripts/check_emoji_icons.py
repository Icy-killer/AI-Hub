import sys, re
sys.path.insert(0, '/Users/jiahu/AI-Hub')
from playwright.sync_api import sync_playwright

EMOJI = re.compile('[\U0001F300-\U0001FAFF☀-➿⬀-⯿️]')
MODS = [
    ('hub', 8900), ('health', 8922), ('finance', 8920), ('lottery', 8923),
    ('plant', 8918), ('schedule', 8919), ('travel', 8921),
    ('docbeautify', 8924), ('handwriting', 8914), ('fortune', 8913),
]

with sync_playwright() as pw:
    b = pw.chromium.launch(headless=True,
        executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
    for name, port in MODS:
        p = b.new_page(viewport={'width': 1512, 'height': 945})
        errs = []
        p.on('pageerror', lambda e: errs.append(str(e)[:60]))
        try:
            p.goto(f'http://127.0.0.1:{port}/', wait_until='domcontentloaded', timeout=20000)
            p.wait_for_timeout(3000)
            r = p.evaluate("""() => {
              const leaf=[];
              document.querySelectorAll('body *').forEach(e=>{
                if(e.children.length) return;
                const t=(e.textContent||'').trim();
                if(!t||t.length>3) return;
                const rr=e.getBoundingClientRect();
                if(rr.width<6||rr.height<6) return;
                leaf.push({cls:(e.className||'').toString().slice(0,16), txt:t});
              });
              return {svg:document.querySelectorAll('svg').length, leaf,
                      theme:document.documentElement.getAttribute('data-theme')};
            }""")
            emo = [x for x in r['leaf'] if EMOJI.search(x['txt'])]
            flag = f" ❌{errs[0][:40]}" if errs else ""
            print(f"  {name:12} theme={r['theme']:5} SVG={r['svg']:3} emoji={len(emo)}{flag}")
            for x in emo[:2]:
                print(f"      .{x['cls']:16} '{x['txt']}'")
        except Exception as e:
            print(f"  {name:12} ❌ {str(e)[:60]}")
        p.close()
    b.close()
