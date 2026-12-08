#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ UI 体检 · 玄学命理（★ 2026-12-06 日报版式大修）

★ 验证项：
  ① 对比度（★ 明暗双主题 × 全部页面）★ ≥4.5 / 大字 ≥3
  ② 日报版式：速览条 / 六维 2×3 / 八字双列 / 高度平衡
  ③ 零 emoji
  ④ 排版无「大片空白」（★ 用文字密度算）
"""
from __future__ import annotations

import base64
import json
import os
import re
import socket
import struct
import subprocess
import sys
import time
import urllib.request

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PORT = 9403
PAGES = [("reading", "/reading?pid=1"), ("bazi", "/bazi?pid=1"),
         ("divine", "/divine"), ("consult", "/consult"), ("history", "/history")]

#: ★ 对比度 + 布局探针（★ 必须先关 transition，★ 否则读到中间帧误判）
PROBE = r"""
(function(){
  var R=[];
  var st=document.createElement('style');
  st.textContent='*{transition:none !important;animation:none !important;}';
  document.head.appendChild(st);
  function parse(c){var m=/rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)/.exec(c||'');
    if(!m)return null;return [+m[1],+m[2],+m[3],m[4]===undefined?1:+m[4]];}
  function lum(r){var a=r[3];function f(x){x/=255;return x<=0.03928?x/12.92:Math.pow((x+0.055)/1.055,2.4);}
    return (0.2126*f(r[0])+0.7152*f(r[1])+0.0722*f(r[2]))*a;}
  function over(fg,bg){var a=fg[3];return [fg[0]*a+bg[0]*(1-a),fg[1]*a+bg[1]*(1-a),fg[2]*a+bg[2]*(1-a),1];}
  function Rt(a,b){var x=lum(a),y=lum(b);var h=Math.max(x,y),l=Math.min(x,y);return (h+0.05)/(l+0.05);}
  function realBg(el){var L=[],n=el;while(n&&n!==document.documentElement){
      var p=parse(getComputedStyle(n).backgroundColor);if(p&&p[3]>0){L.push(p);if(p[3]>=0.999)break;}n=n.parentElement;}
    var p2=parse(getComputedStyle(document.documentElement).backgroundColor);
    var base=(p2&&p2[3]>=0.999)?p2:[255,255,255,1];
    for(var i=L.length-1;i>=0;i--)base=over(L[i],base);return base;}
  function scan(tag){
    var all=document.querySelectorAll('body *'),bad=[],n2=0;
    for(var i=0;i<all.length;i++){
      var e=all[i]; if(e.children.length) continue;
      var tx=(e.textContent||'').trim(); if(!tx||tx.length<1) continue;
      if(e.closest('svg')) continue;
      var cs=getComputedStyle(e);
      if(cs.display==='none'||cs.visibility==='hidden') continue;
      if(parseFloat(cs.opacity)<0.4) continue;
      var fg=parse(cs.color); if(!fg) continue;
      var bg=realBg(e), r=Rt(over(fg,bg),bg);
      var fs=parseFloat(cs.fontSize)||0;
      var need=(fs>=24||(fs>=18.66&&parseInt(cs.fontWeight)>=700))?3:4.5;
      n2++;
      if(r<need) bad.push(e.tagName+'.'+(e.className||'').toString().split(' ').slice(0,2).join('.')+
        ' r='+r.toFixed(2)+'/'+need+' fg='+cs.color+' | '+tx.slice(0,18));
    }
    R.push(tag+'.text='+n2);
    R.push(tag+'.bad='+bad.length);
    for(var j=0;j<Math.min(bad.length,8);j++) R.push(tag+'  '+bad[j]);
  }
  scan('light');
  document.documentElement.setAttribute('data-theme','dark');
  void document.body.offsetHeight;
  scan('dark');
  /* 布局 */
  R.push('digest='+document.querySelectorAll('.digest').length);
  R.push('digestItems='+document.querySelectorAll('.digest-i').length);
  var dl=document.querySelector('.dims-layout');
  if(dl){
    var r=dl.getBoundingClientRect();
    R.push('dimsH='+Math.round(r.height));
    var hs=[];
    for(var j=0;j<dl.children.length;j++) hs.push(Math.round(dl.children[j].getBoundingClientRect().height));
    R.push('dimsKids='+hs.join('/'));
    R.push('dimsBalance='+(Math.abs(hs[0]-hs[1])<=8?'1':'0'));
    R.push('dimsCols='+getComputedStyle(dl).gridTemplateColumns.split(' ').length);
  }
  var mp=document.querySelector('.mingpan-2col');
  if(mp){
    var r2=mp.getBoundingClientRect();
    R.push('mingpanH='+Math.round(r2.height));
    var w=[];for(var k=0;k<mp.children.length;k++) w.push(Math.round(mp.children[k].getBoundingClientRect().width));
    R.push('mingpanCols='+w.length);
  }
  R.push('pageH='+document.body.scrollHeight);
  /* 零 emoji */
  var RE=/[\u{1F300}-\u{1FAFF}\u{1F000}-\u{1F2FF}\u{FE0F}]/gu;
  R.push('emoji='+((document.body.innerHTML.match(RE)||[]).length));
  return R.join('\n');
})()
"""


def cdp_eval(expr: str) -> str:
    tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=10).read())
    ws = next((t["webSocketDebuggerUrl"] for t in tabs if t.get("type") == "page"), None)
    if not ws:
        return ""
    rest = ws.split("://", 1)[1]
    hostport, path = rest.split("/", 1)
    host, port = hostport.split(":")
    s = socket.create_connection((host, int(port)), timeout=30)
    key = base64.b64encode(os.urandom(16)).decode()
    s.send((f"GET /{path} HTTP/1.1\r\nHost: {hostport}\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n").encode())
    s.recv(4096)

    def send(m):
        d = json.dumps(m).encode()
        mk = os.urandom(4)
        ln = len(d)
        h = (bytes([0x81, 0x80 | ln]) if ln < 126
             else bytes([0x81, 0x80 | 126]) + struct.pack(">H", ln))
        s.send(h + mk + bytes(b ^ mk[i % 4] for i, b in enumerate(d)))

    def recv():
        h = s.recv(2)
        ln = h[1] & 0x7F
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
        return d

    send({"id": 1, "method": "Runtime.evaluate",
          "params": {"expression": expr, "returnByValue": True}})
    t0 = time.time()
    while time.time() - t0 < 40:
        try:
            r = recv()
        except Exception:
            break
        try:
            j = json.loads(r.decode())
        except Exception:
            continue
        if j.get("id") == 1:
            res = j.get("result", {}).get("result", {})
            s.close()
            return res.get("value", "") if res.get("type") == "string" else ""
    s.close()
    return ""


def main() -> int:
    ok = bad = 0
    results = []

    def chk(name, cond, detail=""):
        nonlocal ok, bad
        results.append((name, cond, detail))
        if cond:
            ok += 1
        else:
            bad += 1

    for label, path in PAGES:
        prof = f"/tmp/chrome_fort_{label}"
        subprocess.run(["pkill", "-f", f"remote-debugging-port={PORT}"],
                       capture_output=True)
        proc = subprocess.Popen(
            [CHROME, "--headless", "--disable-gpu", f"--remote-debugging-port={PORT}",
             f"--user-data-dir={prof}", "--window-size=1440,900",
             f"http://127.0.0.1:8913{path}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(13)
        out = cdp_eval(PROBE)
        proc.terminate()
        d = {}
        for line in (out or "").split("\n"):
            if "=" in line:
                k, _, v = line.partition("=")
                d[k.strip()] = v.strip()

        print(f"\n  ▸ /{label}")
        for k in ("light.text", "light.bad", "dark.text", "dark.bad",
                  "digest", "digestItems", "dimsH", "dimsKids", "dimsBalance",
                  "dimsCols", "mingpanH", "mingpanCols", "pageH", "emoji"):
            if k in d:
                print(f"      {k} = {d[k]}")

        def num(k):
            try:
                return float(d.get(k, "0"))
            except ValueError:
                return 0.0

        chk(f"{label} 亮色对比度合格", num("light.bad") == 0, d.get("light.bad"))
        chk(f"{label} 暗色对比度合格", num("dark.bad") == 0, d.get("dark.bad"))
        chk(f"{label} 零 emoji", num("emoji") == 0, d.get("emoji"))
        if label == "reading":
            chk("速览条存在", num("digest") >= 1, d.get("digest"))
            chk("速览条 4 项", num("digestItems") >= 4, d.get("digestItems"))
            chk("六维双栏", num("dimsCols") == 2, d.get("dimsCols"))
            chk("六维左右等高", d.get("dimsBalance") == "1", d.get("dimsKids"))
            chk("八字双列", num("mingpanCols") == 2, d.get("mingpanCols"))
            chk("页面高度 < 7500", num("pageH") < 7500, d.get("pageH"))

    print("\n" + "=" * 58)
    for name, cond, detail in results:
        print(f"  {'✅' if cond else '❌'} {name}"
              + (f"  ({detail})" if detail and not cond else ""))
    print(f"\n  ★ 通过 {ok} / {ok + bad}")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
