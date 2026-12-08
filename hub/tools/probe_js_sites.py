#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ 探国内 JS 渲染图库的 XHR 接口（★ 用浏览器，★ 因为裸 HTTP 拿不到）。

★ 为什么要探这个：★ 千图网 / 六图网 / 我图网 等首页 HTML 里**没有条目**
  （★ 350KB 全是 JS）⇒ ★ 裸 HTTP 抓不到 ⇒ ★ 必须走浏览器，
  ★ 或者找到它们背后的 XHR 接口（★ ★ 更快更稳）。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.macgm_browser import Browser          # noqa: E402

#: ★ 要探的站（★ url / 关键词 / 可能的接口路径）
SITES = [
    ("千图网", "https://588ku.com/tupian/?keyword=%E5%B1%8F%E5%B9%95"),
    ("六图网", "https://www.16pic.com/sucai/"),
    ("我图网", "https://www.ooopic.com/"),
    ("包图网", "https://ibaotu.com/"),
    ("觅元素", "https://www.51yuansu.com/"),
]

#: ★ 在页面里跑：★ 抓所有 XHR/fetch 请求（★ PerformanceResourceTiming）
SNIFF = r"""
(()=>{const out=[];
try{
 const es=performance.getEntriesByType('resource');
 es.forEach(e=>{
  const u=e.name||'';
  if(/api|search|list|ajax|query|json/i.test(u)) out.push(u.slice(0,220));
 });
}catch(e){}
return JSON.stringify(out.slice(0,25))})()
"""

#: ★ 直接从 DOM 里抓图片条目
DOM_ITEMS = r"""
(()=>{const out=[];const seen=new Set();
document.querySelectorAll('img').forEach(im=>{
 const s=im.getAttribute('src')||im.getAttribute('data-src')||'';
 if(!/^https?:\/\//.test(s))return;
 if(!/\.(jpg|jpeg|png|webp)(\?|$)/i.test(s))return;
 if(seen.has(s))return;seen.add(s);
 const a=im.closest('a');
 out.push({src:s.slice(0,200),href:a?(a.getAttribute('href')||'').slice(0,160):'',
           alt:(im.getAttribute('alt')||'').slice(0,80)});
});
return JSON.stringify({n:out.length,items:out.slice(0,8)})})()
"""


def main() -> int:
    br = Browser(9455).connect(new_tab=True)
    for name, url in SITES:
        try:
            br.goto(url, 9)
            time.sleep(2.5)
            dom = br.eval(DOM_ITEMS, 40)
            xhr = br.eval(SNIFF, 30)
            d = json.loads(dom) if dom else {}
            x = json.loads(xhr) if xhr else []
            print(f"\n=== {name} {url}")
            print(f"  ★ DOM 图片条目 {d.get('n', 0)}")
            for it in (d.get("items") or [])[:4]:
                print(f"    · {it.get('src', '')[:88]}")
                print(f"      → {it.get('href', '')[:80]}")
            print(f"  ★ XHR 候选 {len(x)}")
            for u in x[:6]:
                print(f"    · {u[:110]}")
        except Exception as e:      # noqa: BLE001
            print(f"\n=== {name} ERR {type(e).__name__}: {e}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
