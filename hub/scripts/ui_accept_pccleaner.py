#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ UI 体检 · 电脑清洁管家 + 工作台权限体检（★ 明暗双主题）

★ 2026-12-06 新增：验证本轮改动的 UI 没有回退
  · pccleaner（8927）：列表行/章节/徽章/统计块的层级与配色
  · 工作台（8900）：权限体检面板的 7 项 + 汇总数字
  · ★ 明暗双主题都要跑
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
ROOT = Path("/Users/jiahu/AI-Hub")

PROBE = r"""
setTimeout(function(){
  var out = [];
  function cs(sel, props){
    var el = document.querySelector(sel);
    if(!el) return null;
    var s = getComputedStyle(el);
    var o = {};
    props.forEach(function(p){ o[p] = s[p]; });
    return o;
  }
  function lum(rgb){
    var m = /rgba?\((\d+),\s*(\d+),\s*(\d+)/.exec(rgb||'');
    if(!m) return null;
    var a = 1, r = +m[1], g = +m[2], b = +m[3];
    var mm = /rgba?\((\d+),\s*(\d+),\s*(\d+),\s*([\d.]+)\)/.exec(rgb||'');
    if(mm) a = +mm[4];
    function f(c){ c/=255; return c<=0.03928? c/12.92 : Math.pow((c+0.055)/1.055,2.4); }
    return 0.2126*f(r)+0.7152*f(g)+0.0722*f(b);
  }
  function ratio(fg,bg){
    var a=lum(fg), b=lum(bg);
    if(a===null||b===null) return null;
    var hi=Math.max(a,b), lo=Math.min(a,b);
    return (hi+0.05)/(lo+0.05);
  }
  // ★ 页面底色（往上找）
  function pageBg(){
    var e = document.body;
    while(e){
      var b = getComputedStyle(e).backgroundColor;
      if(b && b!=='rgba(0, 0, 0, 0)' && b!=='transparent') return b;
      e = e.parentElement;
    }
    return getComputedStyle(document.documentElement).backgroundColor;
  }
  var bg = pageBg();
  out.push('theme=' + (document.documentElement.getAttribute('data-theme')||'-') + ' pagebg=' + bg);
  // ★ 关键元素对比度
  [['h1,.card-title,.pcc-sys-name','标题'],
   ['.pcc-row-name','列表行名'],
   ['.pcc-row-path,.pcc-stat-k','次要文字'],
   ['.pcc-stat-v','统计值'],
   ['.pcc-empty','空状态']
  ].forEach(function(pair){
    var st = cs(pair[0], ['color']);
    if(!st) { out.push('missing:'+pair[1]); return; }
    var r = ratio(st.color, bg);
    out.push(pair[1] + ':' + (r===null?'?':r.toFixed(2)));
  });
  // ★ 层级
  out.push('pcc-stat=' + document.querySelectorAll('.pcc-stat').length);
  out.push('pcc-row=' + document.querySelectorAll('.pcc-row').length);
  out.push('pcc-sec=' + document.querySelectorAll('.pcc-sec').length);
  out.push('pcc-badge=' + document.querySelectorAll('.pcc-badge').length);
  out.push('pcc-lg-item=' + document.querySelectorAll('.pcc-lg-item').length);
  // ★ 权限面板
  out.push('perm-open=' + document.querySelectorAll('[data-act="perm-open"]').length);
  out.push('perm-check=' + document.querySelectorAll('[data-act="perm-check"]').length);
  var d=document.createElement('div');d.id='__PROBE__';d.style.display='none';
  d.textContent=out.join('|');document.body.appendChild(d);
}, 22000);
"""


def run_probe(url: str, theme: str, inject: str = "", wait: int = 14000) -> list[str]:
    """跑一次探针，返回结果行。"""
    prof = f"/tmp/uiacc_{abs(hash(url + theme))}"
    script = Path("/tmp/_uiacc_probe.js")
    script.write_text(inject + PROBE, encoding="utf-8")
    # ★ 注入到目标页
    if "127.0.0.1:8927" in url:
        idx = ROOT / "hub/modules/pccleaner/web/index.html"
    else:
        idx = ROOT / "hub/web/index.html"
    bak = idx.read_text(encoding="utf-8")
    idx.write_text(bak.replace("</body>", f"<script>\n{script.read_text(encoding='utf-8')}\n</script>\n</body>", 1),
                   encoding="utf-8")
    try:
        dom = subprocess.run(
            [CHROME, "--headless", "--disable-gpu", f"--user-data-dir={prof}",
             "--virtual-time-budget=%d" % (wait + 26000), "--dump-dom", url],
            capture_output=True, text=True, timeout=180).stdout
    finally:
        idx.write_text(bak, encoding="utf-8")
    m = re.search(r'id="__PROBE__"[^>]*>(.*?)</div>', dom, re.S)
    if not m:
        return ["!! 没取到探针结果"]
    return m.group(1).split("|")


def main() -> int:
    ok = 0
    bad = 0
    checks: list[tuple[str, bool, str]] = []

    def add(name: str, cond: bool, detail: str = "") -> None:
        nonlocal ok, bad
        checks.append((name, cond, detail))
        if cond:
            ok += 1
        else:
            bad += 1

    # ============ pccleaner 明暗 ============
    for theme in ("light", "dark"):
        inject = ""
        if theme == "dark":
            inject = ("setTimeout(function(){try{"
                      "document.documentElement.setAttribute('data-theme','dark');"
                      "document.body.classList.add('v5-on');"
                      "document.body.setAttribute('data-theme','dark');}catch(e){}},300);")
        rows = run_probe("http://127.0.0.1:8927/", theme, inject, wait=16000)
        d = {}
        for r in rows:
            if "=" in r and ":" not in r.split("=")[0]:
                k, _, v = r.partition("=")
                d[k] = v
            elif ":" in r:
                k, _, v = r.partition(":")
                d[k] = v
        print(f"\n  ▸ pccleaner [{theme}]")
        for r in rows:
            print("      ", r[:110])
        # 对比度判定（★ 正文 ≥4.5 / 次要 ≥3）
        def num(k):
            try:
                return float(d.get(k, "0"))
            except ValueError:
                return 0.0
        add(f"pcc[{theme}] 标题对比度 ≥4.5", num("标题") >= 4.5, f"{d.get('标题')}")
        add(f"pcc[{theme}] 列表行名对比度 ≥4.5", num("列表行名") >= 4.5, f"{d.get('列表行名')}")
        add(f"pcc[{theme}] 次要文字对比度 ≥3", num("次要文字") >= 3, f"{d.get('次要文字')}")
        add(f"pcc[{theme}] 统计块 ≥3", num("统计值") >= 3, f"{d.get('统计值')}")
        add(f"pcc[{theme}] 有列表行", int(d.get("pcc-row", "0") or 0) > 0, d.get("pcc-row"))
        add(f"pcc[{theme}] 有章节", int(d.get("pcc-sec", "0") or 0) > 0, d.get("pcc-sec"))
        add(f"pcc[{theme}] 统计块 ≥3", int(d.get("pcc-stat", "0") or 0) >= 3, d.get("pcc-stat"))

    # ============ 工作台 · 权限体检（明暗） ============
    for theme in ("light", "dark"):
        inject = ""
        if theme == "dark":
            inject = ("setTimeout(function(){try{"
                      "document.documentElement.setAttribute('data-theme','dark');"
                      "document.body.classList.add('v5-on');"
                      "document.body.setAttribute('data-theme','dark');}catch(e){}},300);")
        # ★ 直接切到设置 → 权限体检
        pre = ("setTimeout(function(){try{"
               "State.view='settings';State.settingsTab='perm';render();}catch(e){}},900);")
        rows = run_probe("http://127.0.0.1:8900/", theme, pre + inject, wait=15000)
        d = {}
        for r in rows:
            if "=" in r and ":" not in r.split("=")[0]:
                k, _, v = r.partition("=")
                d[k] = v
            elif ":" in r:
                k, _, v = r.partition(":")
                d[k] = v
        print(f"\n  ▸ 工作台权限体检 [{theme}]")
        for r in rows:
            print("      ", r[:110])
        add(f"工作台[{theme}] 权限项 7 个", d.get("perm-open", "0").strip() == "7", d.get("perm-open"))
        add(f"工作台[{theme}] 有重新检测", d.get("perm-check", "0").strip() == "1", d.get("perm-check"))

    print("\n" + "=" * 60)
    for name, cond, detail in checks:
        print(f"  {'✅' if cond else '❌'} {name}" + (f"  ({detail})" if detail and not cond else ""))
    print(f"\n  ★ 通过 {ok} / {ok + bad}")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
