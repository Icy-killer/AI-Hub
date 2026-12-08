#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ ebookwall 页面对比度 / 字号验收（★ 权威版 · ★ 走 /tmp/contrast_dom.py 的逻辑）。

★ 与 ``/tmp/contrast_dom.py`` 的差别（★ 关键）：
  1. ★ **自己按 URL 找标签页**（★ ★ 那个脚本取「第一个 page 标签」
     ⇒ ★ 本机 Chrome 开了几十个标签 ⇒ ★ 它测的是**别的站**）
  2. ★ 切主题后**先注入 `*{transition:none!important}`** 再读（★ ★ 必坑）
  3. ★ ★ **顺带查字号**（★ 目标 ≥12px）

★ 用法：
    .venv/bin/python hub/tools/contrast_ew.py light
    .venv/bin/python hub/tools/contrast_ew.py dark
"""
from __future__ import annotations

import base64
import json
import os
import socket
import struct
import sys
import time
import urllib.request

PORT = 9455
TARGET = "127.0.0.1:8928"
THEME = sys.argv[1] if len(sys.argv) > 1 else "light"

PROBE = r"""
(()=>{
const out=[];
// ★ ★ 颜色解析：★ 要认得 rgb() / rgba() / color(srgb r g b) / #hex
function parse(c){if(!c)return null;c=String(c).trim();
 if(c[0]==='#'){const h=c.slice(1);const f=h.length<=4
   ?[parseInt(h[0]+h[0],16),parseInt(h[1]+h[1],16),parseInt(h[2]+h[2],16)]
   :[parseInt(h.slice(0,2),16),parseInt(h.slice(2,4),16),parseInt(h.slice(4,6),16)];
  return {r:f[0],g:f[1],b:f[2],a:1};}
 let m=c.match(/^color\(\s*srgb\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)(?:\s*\/\s*([\d.]+))?\s*\)/i);
 if(m)return {r:+m[1]*255,g:+m[2]*255,b:+m[3]*255,a:m[4]===undefined?1:+m[4]};
 m=c.match(/^rgba?\(([^)]+)\)/i);
 if(m){const v=m[1].split(/[,\s/]+/).filter(Boolean).map(Number);
  return {r:v[0]||0,g:v[1]||0,b:v[2]||0,a:v.length>3?(v[3]??1):1};}
 return null;}
function lum(c){const p=parse(c);if(!p)return null;
 const f=[p.r,p.g,p.b].map(x=>{x/=255;return x<=0.03928?x/12.92:Math.pow((x+0.055)/1.055,2.4)});
 return 0.2126*f[0]+0.7152*f[1]+0.0722*f[2];}
function alpha(c){const p=parse(c);return p?p.a:0;}
function bgOf(el){let n=el;
 while(n&&n!==document.documentElement){
  const cs=getComputedStyle(n);
  const bc=cs.backgroundColor;const a=alpha(bc);
  // ★ ★ 完全透明的祖先要**跳过**（★ 别把它当成底色）
  if(a>0.05){if(cs.backgroundImage&&cs.backgroundImage!=='none')return {c:bc,grad:1};
    return {c:bc,grad:0};}
  n=n.parentElement;}
 const cs=getComputedStyle(document.body);
 const bc=cs.backgroundColor;
 return {c:(bc&&alpha(bc)>0.05?bc:'#ffffff'),grad:cs.backgroundImage&&cs.backgroundImage!=='none'?1:0};}
document.querySelectorAll('*').forEach(el=>{
  const t=(el.childNodes&&el.childNodes.length&&Array.from(el.childNodes)
    .filter(n=>n.nodeType===3).map(n=>n.textContent.trim()).join(''))||'';
  if(!t)return;
  const r=el.getBoundingClientRect();
  if(r.width<2||r.height<2)return;
  const cs=getComputedStyle(el);
  if(cs.visibility==='hidden'||cs.display==='none'||Number(cs.opacity)===0)return;
  const fg=cs.color;const bg=bgOf(el);
  const l1=lum(fg),l2=lum(bg.c);
  if(l1===null||l2===null)return;
  const a=alpha(fg);
  let ratio=(Math.max(l1,l2)+0.05)/(Math.min(l1,l2)+0.05);
  if(a<1){const c=lum(bg.c);const fr=lum(fg);
    ratio=(Math.max(c,fr)+0.05)/(Math.min(c,fr)+0.05);}
  const fs=parseFloat(cs.fontSize)||0;
  const fw=parseInt(cs.fontWeight)||400;
  const large=(fs>=24)||(fs>=18.66&&fw>=700);
  const need=large?3:4.5;
  out.push({sel:el.tagName+'.'+((el.className&&el.className.baseVal!==undefined?el.className.baseVal:el.className)||'').toString().slice(0,44),
    r:Math.round(ratio*100)/100,need:need,fg:fg,bg:bg.c,fs:fs,fw:fw,
    grad:bg.grad,txt:t.slice(0,40)});
});
return JSON.stringify(out);})()
"""

SETTLE = """
(()=>{const s=document.createElement('style');
 s.id='__probe_no_transition__';
 s.textContent='*{transition:none!important;animation:none!important}';
 document.head.appendChild(s);
 // ★ ★ 切主题：★ 优先走站点自己的 API（★ v5-theme.js 的 apply）
 const TH='__THEME__';
 try{
  const btns=document.querySelectorAll('[data-v5-theme-btn]');
  for(const b of btns){ if((b.getAttribute('data-v5-theme-btn')||'')===TH
                          ||(b.getAttribute('aria-pressed')==='true'&&TH==='dark')){b.click();break;} }
 }catch(e){}
 try{localStorage.setItem('aihub-theme',TH);}catch(e){}
 try{localStorage.setItem('v5-theme',TH);}catch(e){}
 document.documentElement.setAttribute('data-theme',TH);
 try{ if(window.__v5Theme&&window.__v5Theme.apply) window.__v5Theme.apply(TH,true); }catch(e){}
 try{ if(window.V5Theme&&window.V5Theme.apply) window.V5Theme.apply(TH,true); }catch(e){}
 return document.documentElement.getAttribute('data-theme');})()
"""


def cdp_eval(tab_ws: str, expr: str, wait: int = 40) -> str:
    rest = tab_ws.split("://", 1)[1]
    hp, path = rest.split("/", 1)
    h, p = hp.split(":")
    s = socket.create_connection((h, int(p)), timeout=30)
    key = base64.b64encode(os.urandom(16)).decode()
    s.send((f"GET /{path} HTTP/1.1\r\nHost: {hp}\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n").encode())
    s.recv(4096)

    def send(m):
        d = json.dumps(m).encode()
        mk = os.urandom(4)
        ln = len(d)
        hh = (bytes([0x81, 0x80 | ln]) if ln < 126
              else bytes([0x81, 0x80 | 126]) + struct.pack(">H", ln))
        s.send(hh + mk + bytes(b ^ mk[i % 4] for i, b in enumerate(d)))

    def recv():
        hh = s.recv(2)
        ln = hh[1] & 0x7F
        if ln == 126:
            ln = struct.unpack(">H", s.recv(2))[0]
        elif ln == 127:
            ln = struct.unpack(">Q", s.recv(8))[0]
        d = b""
        while len(d) < ln:
            c = s.recv(min(65536, ln - len(d)))
            if not c:
                break
            d += c
        return json.loads(d) if d else {}

    send({"id": 1, "method": "Runtime.evaluate",
          "params": {"expression": expr, "returnByValue": True}})
    t0 = time.time()
    while time.time() - t0 < wait:
        try:
            msg = recv()
        except Exception:      # noqa: BLE001
            break
        if msg.get("id") == 1:
            try:
                return str(msg["result"]["result"].get("value") or "")
            except Exception:      # noqa: BLE001
                return ""
    try:
        s.close()
    except Exception:      # noqa: BLE001
        pass
    return ""


def find_tab() -> str | None:
    tabs = json.loads(urllib.request.urlopen(
        f"http://127.0.0.1:{PORT}/json", timeout=10).read())
    for t in tabs:
        if t.get("type") == "page" and TARGET in (t.get("url") or ""):
            return t["webSocketDebuggerUrl"]
    return None


def main() -> int:
    ws = find_tab()
    if not ws:
        print(f"★ 找不到 {TARGET} 的标签页（★ 先在浏览器里打开它）")
        return 1
    # ★ ★ 必坑：★ 先注入 no-transition，★ 再切主题
    cdp_eval(ws, SETTLE.replace("__THEME__", THEME))
    time.sleep(1.2)
    raw = cdp_eval(ws, PROBE)
    rows = json.loads(raw) if raw else []
    bad = [r for r in rows if not r.get("grad") and r["r"] < r["need"]]
    small = [r for r in rows if 0 < r["fs"] < 12 and not r.get("grad")]
    print(f"  [{THEME}] 判定 {len(rows)} 个（跳过渐变底 "
          f"{sum(1 for r in rows if r.get('grad'))} 个）· 不合格 {len(bad)}")
    for r in bad[:40]:
        print(f"    {r['sel']} r={r['r']}/{r['need']} fg={r['fg']} "
              f"bg={r['bg']} fs={r['fs']} fw={r['fw']} | {r['txt']}")
    print(f"  [{THEME}] 字号 <12px 的：{len(small)}")
    for r in small[:25]:
        print(f"    {r['sel']} fs={r['fs']} fw={r['fw']} | {r['txt']}")
    out = f"data/ebookwall/contrast_{THEME}.json"
    os.makedirs("data/ebookwall", exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"theme": THEME, "total": len(rows),
                   "bad": bad, "small": small}, f, ensure_ascii=False, indent=1)
    print(f"  → {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
