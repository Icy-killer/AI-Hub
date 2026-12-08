#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ 本地人模式 · 暗色主题专项验收

强制 body[data-theme=dark]，检查出行身份选择器的可读性：
  · 对比度（前景 vs 背景）
  · 有没有暗字暗底
  · 元素有没有溢出/重叠
"""
from __future__ import annotations

import asyncio
import sys

from playwright.async_api import async_playwright

URL = "http://127.0.0.1:8921/"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

OK = True


def check(cond: bool, msg: str) -> None:
    global OK
    if cond:
        print("  ✓ %s" % msg)
    else:
        print("  ✗ %s" % msg)
        OK = False


async def main() -> int:
    global OK
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path=CHROME, headless=True)
        page = await browser.new_page(viewport={"width": 1440, "height": 960})
        await page.goto(URL, wait_until="networkidle", timeout=45000)
        await page.wait_for_timeout(2500)

        for theme in ("light", "dark"):
            await page.evaluate(
                """(t) => {
                    document.body.setAttribute('data-theme', t);
                    document.documentElement.setAttribute('data-theme', t);
                }""", theme)
            await page.wait_for_timeout(700)
            print("=== 主题：%s ===" % theme)

            info = await page.evaluate("""() => {
                const root = document.querySelector('#tvLocalMode');
                if (!root) return null;
                const cs = getComputedStyle(root);
                const names = [...root.querySelectorAll('.tv-local-mode-n')];
                const descs = [...root.querySelectorAll('.tv-local-mode-d')];
                const onBtn = root.querySelector('.tv-local-mode-o.on');
                const r = root.getBoundingClientRect();
                const rgb = s => {
                    s = String(s || '').trim();
                    if (s.startsWith('#')) {
                        let h = s.slice(1);
                        if (h.length === 3) h = h.split('').map(x=>x+x).join('');
                        return [0,2,4].map(i => parseInt(h.slice(i,i+2),16));
                    }
                    return (s.match(/[\\d.]+/g) || []).slice(0,3).map(Number);
                };
                const lum = c => {
                    const a = c.map(v => { v/=255; return v<=.03928? v/12.92 : Math.pow((v+.055)/1.055,2.4); });
                    return .2126*a[0] + .7152*a[1] + .0722*a[2];
                };
                const contrast = (f,b) => {
                    const l1=lum(f), l2=lum(b);
                    return (Math.max(l1,l2)+.05)/(Math.min(l1,l2)+.05);
                };
                const bg = cs.backgroundColor;
                const bgAlpha = (() => {
                    const m = String(bg).match(/rgba?\\(([^)]+)\\)/);
                    if (!m) return 1;
                    const parts = m[1].split(',').map(s=>parseFloat(s));
                    return parts.length > 3 ? parts[3] : 1;
                })();
                // ★ body 背景常是 transparent → 真正生效的是 --ui-bg（页面底色）
                const rootBg = getComputedStyle(document.documentElement)
                    .getPropertyValue('--ui-bg').trim();
                const pageBg = getComputedStyle(document.body).backgroundColor;
                const pageAlpha = (() => {
                    const m = String(pageBg).match(/rgba?\\(([^)]+)\\)/);
                    if (!m) return 1;
                    const parts = m[1].split(',').map(s=>parseFloat(s));
                    return parts.length > 3 ? parts[3] : 1;
                })();
                // ★ 半透明背景要**合成**到页面底色上再算对比度
                const base = pageAlpha >= 0.99
                    ? pageBg
                    : (rootBg || '#FFFFFF');
                const effBg = bgAlpha >= 0.99 ? bg : (() => {
                    const b = rgb(base), f = rgb(bg);
                    const a = bgAlpha;
                    return 'rgb(' + b.map((v,i) => Math.round(v*(1-a)+f[i]*a)).join(',') + ')';
                })();
                return {
                    names: names.map(e => ({
                        text: e.textContent.trim(),
                        color: getComputedStyle(e).color,
                        contrast: +contrast(rgb(getComputedStyle(e).color), rgb(effBg)).toFixed(2),
                    })),
                    descs: descs.map(e => ({
                        text: e.textContent.trim().slice(0,14),
                        color: getComputedStyle(e).color,
                        contrast: +contrast(rgb(getComputedStyle(e).color), rgb(effBg)).toFixed(2),
                    })),
                    onBorder: onBtn ? getComputedStyle(onBtn).borderColor : '',
                    onBg: onBtn ? getComputedStyle(onBtn).backgroundColor : '',
                    w: Math.round(r.width), h: Math.round(r.height),
                    overflowX: document.documentElement.scrollWidth > window.innerWidth,
                    rect: {x:Math.round(r.x), y:Math.round(r.y),
                           w:Math.round(r.width), h:Math.round(r.height)},
                };
            }""")
            if not info:
                print("  ✗ 找不到 #tvLocalMode")
                OK = False
                continue

            print("     容器: %dx%d @ %s" % (
                info["w"], info["h"], info["rect"]))
            for n in info["names"]:
                print("     名称「%s」对比度 %.2f" % (n["text"], n["contrast"]))
            for d in info["descs"]:
                print("     说明「%s…」对比度 %.2f" % (d["text"], d["contrast"]))
            print("     选中态: border=%s bg=%s" % (info["onBorder"], info["onBg"]))

            worst = min([n["contrast"] for n in info["names"]] +
                        [d["contrast"] for d in info["descs"]])
            check(worst >= 3.0,
                  "最差对比度 %.2f ≥ 3.0（正文 ≥4.5 更好）" % worst)
            check(not info["overflowX"], "无横向溢出")
            check(info["w"] > 200 and info["h"] > 40,
                  "组件有实际尺寸 %dx%d" % (info["w"], info["h"]))

            await page.screenshot(path="/tmp/tv_local_%s.png" % theme)

        await browser.close()
    print("\n★ 主题验收：%s" % ("全部通过 ✓" if OK else "有失败 ✗"))
    return 0 if OK else 1


sys.exit(asyncio.run(main()))
