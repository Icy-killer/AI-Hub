#!/usr/bin/env python3
"""★ 出图「一高一低」两档 UI 验收脚本。

验证：
  1. 档位下拉**只有两项**（低档 swift / 高档 high）
  2. 每项后面带「人物一致性：高 / 基础」
  3. 默认选中高档
  4. 高档时：参考图开关**锁定开启**、USO **锁定关闭**、ip_scale=0.65、lora=1
  5. 切到低档：参考图开关**解锁**（可关）、USO 可选
  6. 全页零 emoji（用户审美铁律）
  7. 正文字号 ≥ 12px

用法：
  .venv/bin/python hub/scripts/verify_imagegen_tiers.py [--dark]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

PORT = 8916
URL = f"http://127.0.0.1:{PORT}/"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dark", action="store_true")
    a = ap.parse_args()

    from playwright.sync_api import sync_playwright

    results: list[tuple[bool, str]] = []

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=True,
            executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        )
        ctx = browser.new_context(viewport={"width": 1440, "height": 1000},
                                  device_scale_factor=1)
        page = ctx.new_page()
        page.goto(URL, wait_until="domcontentloaded")
        page.wait_for_timeout(2500)
        if a.dark:
            page.evaluate("() => { document.documentElement.dataset.theme='dark'; }")
            page.wait_for_timeout(800)

        # ---- 1. 档位下拉项
        for sel_id, tag in (("#t2iTier", "文生图"), ("#charTier", "角色出图")):
            opts = page.eval_on_selector_all(
                f"{sel_id} option",
                "els => els.map(e => ({v:e.value, t:e.textContent.trim()}))")
            results.append((len(opts) == 2,
                            f"{tag} 档位下拉只有 2 项（实际 {len(opts)}）：{opts}"))
            vals = [o["v"] for o in opts]
            results.append((vals == ["swift", "high"],
                            f"{tag} 档位 id = swift/high（实际 {vals}）"))
            texts = " ".join(o["t"] for o in opts)
            results.append(("人物一致性" in texts,
                            f"{tag} 档位标签含「人物一致性」：{texts[:120]}"))

        # ---- 2. 默认高档
        cur = page.eval_on_selector("#charTier", "e => e.value")
        results.append((cur == "high", f"角色出图默认档位 = high（实际 {cur}）"))

        # ---- 3. 高档的强制一致性
        page.eval_on_selector("#charTier", "e => { e.value='high'; e.dispatchEvent(new Event('change')); }")
        page.wait_for_timeout(500)
        st = page.evaluate("""() => {
          const g = id => { const e=document.querySelector(id); return e ?
            {checked:e.checked, disabled:e.disabled, value:e.value} : null; };
          return {ref:g('#charUseRef'), uso:g('#charUseUso'),
                  ip:g('#charIpScale'), lora:g('#charLoraStrength'),
                  tip:(document.querySelector('#charRefTip')||{}).textContent||'',
                  note:(document.querySelector('#charTierNote')||{}).textContent||''};
        }""")
        results.append((st["ref"] and st["ref"]["checked"] and st["ref"]["disabled"],
                        f"高档：参考图锁定开启 {st['ref']}"))
        results.append((st["uso"] and not st["uso"]["checked"] and st["uso"]["disabled"],
                        f"高档：USO 锁定关闭 {st['uso']}"))
        results.append((st["ip"] and abs(float(st["ip"]["value"]) - 0.65) < 1e-6,
                        f"高档：ip_scale = 0.65（实际 {st['ip'] and st['ip']['value']}）"))
        results.append((st["lora"] and abs(float(st["lora"]["value"]) - 1.0) < 1e-6,
                        f"高档：lora_strength = 1（实际 {st['lora'] and st['lora']['value']}）"))

        # ---- 4. 低档可关
        page.eval_on_selector("#charTier", "e => { e.value='swift'; e.dispatchEvent(new Event('change')); }")
        page.wait_for_timeout(500)
        st2 = page.evaluate("""() => {
          const g = id => { const e=document.querySelector(id); return e ?
            {checked:e.checked, disabled:e.disabled} : null; };
          return {ref:g('#charUseRef'), uso:g('#charUseUso'),
                  tip:(document.querySelector('#charRefTip')||{}).textContent||''};
        }""")
        results.append((st2["ref"] and not st2["ref"]["disabled"],
                        f"低档：参考图可关（disabled={st2['ref'] and st2['ref']['disabled']}）"))
        results.append((st2["uso"] and not st2["uso"]["disabled"],
                        f"低档：USO 可选（disabled={st2['uso'] and st2['uso']['disabled']}）"))

        # ---- 5. 零 emoji
        # ★ 只扫**可见文本**：跳过 <script>/<style> 里的内容（那不是界面文字）
        # ★ 「★」「·」是排版符号不是 emoji，不算违规（用户说的「零 emoji」指
        #   🗑😀 这类彩色表情，不是星号）
        emo = page.evaluate("""() => {
          const re = /[\\u{1F300}-\\u{1FAFF}\\u{2600}-\\u{27BF}\\u{FE0F}\\u{1F000}-\\u{1F02F}\\u{2190}-\\u{21FF}\\u{2B00}-\\u{2BFF}]/u;
          const bad = [];
          const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
          let n;
          while((n = walk.nextNode())){
            const p = n.parentElement;
            if(!p) continue;
            const tag = p.tagName;
            if(tag === 'SCRIPT' || tag === 'STYLE') continue;
            if(!p.offsetParent && p.getClientRects().length === 0) continue;
            if(n.nodeValue && re.test(n.nodeValue)){
              bad.push({text:n.nodeValue.trim().slice(0,60), tag});
            }
          }
          return bad;
        }""")
        results.append((not emo, f"零 emoji（发现 {len(emo)} 处）：{emo[:4]}"))

        # ---- 6. 字号 ≥12px
        tiny = page.evaluate("""() => {
          const bad = [];
          for(const el of document.querySelectorAll('body *')){
            if(el.children.length) continue;
            const t = (el.textContent||'').trim();
            if(!t) continue;
            const s = getComputedStyle(el);
            if(s.display==='none'||s.visibility==='hidden') continue;
            const fs = parseFloat(s.fontSize);
            if(fs < 12) bad.push({t:t.slice(0,30), fs, cls:(el.className||'').toString().slice(0,40)});
          }
          return bad;
        }""")
        results.append((not tiny, f"字号 ≥12px（发现 {len(tiny)} 处过小）：{tiny[:5]}"))

        browser.close()

    print("=" * 70)
    ok = 0
    for passed, msg in results:
        print(("  ✅ " if passed else "  ❌ ") + msg)
        ok += 1 if passed else 0
    print("=" * 70)
    print(f"{ok}/{len(results)} 项通过")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
