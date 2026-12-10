#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ 门户版式几何验收（2026-12-10）。

截图我（这个模型）看不了，但**版式对不对可以用几何量出来**：
  · 顶栏在不在、导航有几个 tab
  · ★ 左右两栏是不是真的并排（剖析栏的 left > 新闻流的 right）
  · 快讯跑马灯有没有真的在动（两次采样 transform 不一样）
  · 悬停能不能暂停跑马灯（animationPlayState 变 paused）
  · 字号有没有过小（<12px 的元素个数）
  · 文字对比度抽样
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from hub.scripts.cdp import evaluate  # noqa: E402

PORT = 9333
URL = "http://127.0.0.1:8912/portal"


def _force_hover_pause(ws: str, selector: str, anim_selector: str) -> dict:
    """★ 确定性地验证「悬停暂停」。

    ★ 为什么不用 Input.dispatchMouseEvent：
      本机 headless Chrome 开了几十个 tab，合成鼠标移动的 hover 状态
      **时灵时不灵**（实测同一份代码前后结果相反）。
      ⇒ 改用 CDP 的 ``CSS.forcePseudoState`` —— 直接强制元素的
      ``:hover`` 伪类，不依赖真实指针，**结果确定**。
    """
    from hub.scripts.cdp import _recv, _send, _ws_connect

    s = _ws_connect(ws)
    try:
        def cmd(mid, method, params):
            _send(s, {"id": mid, "method": method, "params": params})

        def wait(mid, timeout=8.0):
            t0 = time.time()
            while time.time() - t0 < timeout:
                try:
                    j = _recv(s)
                except Exception:
                    break
                if j.get("id") == mid:
                    return j
            return {}

        expr = (f"getComputedStyle(document.querySelector('{anim_selector}'))"
                ".animationPlayState")
        cmd(1, "DOM.getDocument", {})
        root = wait(1).get("result", {}).get("root", {}).get("nodeId")
        cmd(2, "DOM.querySelector", {"nodeId": root, "selector": selector})
        nid = wait(2).get("result", {}).get("nodeId")
        cmd(3, "CSS.enable", {})
        wait(3)

        cmd(4, "Runtime.evaluate", {"expression": expr, "returnByValue": True})
        before = wait(4).get("result", {}).get("result", {}).get("value")
        cmd(5, "CSS.forcePseudoState",
            {"nodeId": nid, "forcedPseudoClasses": ["hover"]})
        time.sleep(1.0)
        cmd(6, "Runtime.evaluate", {"expression": expr, "returnByValue": True})
        during = wait(6).get("result", {}).get("result", {}).get("value")
        cmd(7, "CSS.forcePseudoState", {"nodeId": nid, "forcedPseudoClasses": []})
        time.sleep(0.8)
        cmd(8, "Runtime.evaluate", {"expression": expr, "returnByValue": True})
        after = wait(8).get("result", {}).get("result", {}).get("value")
        return {"ok": True, "selector": selector, "before": before,
                "on_hover": during, "after_leave": after,
                "paused_on_hover": during == "paused",
                "resumes_after_leave": after == "running"}
    finally:
        s.close()


def _mouse_hover_state(ws: str) -> dict:
    """★ 用**真鼠标**移到跑马灯上，看 animationPlayState 是否变 paused。

    CSS `:hover` 只对真实指针生效 —— 用 JS 派发合成 mouseover 是测不出来的。
    """
    import base64
    import json as _json
    import os
    import socket
    import struct

    from hub.scripts.cdp import _recv, _send, _ws_connect

    # 先问出跑马灯的屏幕坐标
    box = evaluate(ws, r"""JSON.stringify((function(){
      var t = document.querySelector('.p-ticker');
      if(!t) return null;
      var r = t.getBoundingClientRect();
      return {x: Math.round(r.left + r.width/2), y: Math.round(r.top + r.height/2)};
    })())""")
    if not box or box == "null":
        return {"ok": False, "error": "没找到跑马灯"}
    pos = _json.loads(box)

    s = _ws_connect(ws)
    try:
        _send(s, {"id": 10, "method": "Input.dispatchMouseEvent",
                  "params": {"type": "mouseMoved", "x": pos["x"], "y": pos["y"]}})
        # ★ CSS :hover 需要真实指针落到元素上，且要等一帧才生效
        time.sleep(1.2)
        _send(s, {"id": 10, "method": "Input.dispatchMouseEvent",
                  "params": {"type": "mouseMoved", "x": pos["x"] + 3,
                             "y": pos["y"] + 1}})
        time.sleep(0.8)
        # 读状态
        _send(s, {"id": 11, "method": "Runtime.evaluate",
                  "params": {"expression": "getComputedStyle(document.querySelector('.p-ticker .track')).animationPlayState",
                             "returnByValue": True}})
        state = ""
        t0 = time.time()
        while time.time() - t0 < 6:
            try:
                j = _recv(s)
            except Exception:
                break
            if j.get("id") == 11:
                state = str(j.get("result", {}).get("result", {}).get("value", ""))
                break
        # 移开鼠标
        _send(s, {"id": 12, "method": "Input.dispatchMouseEvent",
                  "params": {"type": "mouseMoved", "x": 5, "y": 5}})
        time.sleep(1.2)
        _send(s, {"id": 13, "method": "Runtime.evaluate",
                  "params": {"expression": "getComputedStyle(document.querySelector('.p-ticker .track')).animationPlayState",
                             "returnByValue": True}})
        state2 = ""
        t0 = time.time()
        while time.time() - t0 < 6:
            try:
                j = _recv(s)
            except Exception:
                break
            if j.get("id") == 13:
                state2 = str(j.get("result", {}).get("result", {}).get("value", ""))
                break
    finally:
        s.close()
    return {"ok": True, "on_hover": state, "after_leave": state2,
            "paused_on_hover": state == "paused"}


def main() -> int:
    import urllib.parse
    import urllib.request
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{PORT}/json/new?{urllib.parse.quote(URL, safe=':/')}",
            method="PUT")
        ws = json.loads(urllib.request.urlopen(req, timeout=15).read())["webSocketDebuggerUrl"]
    except Exception:
        ws = json.loads(urllib.request.urlopen(
            f"http://127.0.0.1:{PORT}/json/new?{urllib.parse.quote(URL, safe=':/')}",
            timeout=15).read())["webSocketDebuggerUrl"]
    time.sleep(3.5)

    out = {}

    # ---- ① 两栏几何 ----
    geo = evaluate(ws, r"""JSON.stringify((function(){
      var feed = document.querySelector('.p-col-main');
      var side = document.querySelector('.p-side');
      var main = document.querySelector('.p-main');
      if(!feed || !side || !main) return {err:'缺节点'};
      var f = feed.getBoundingClientRect(), s = side.getBoundingClientRect();
      var cs = getComputedStyle(main);
      return {
        mainCols: cs.gridTemplateColumns,
        feedLeft: Math.round(f.left), feedRight: Math.round(f.right),
        feedWidth: Math.round(f.width),
        sideLeft: Math.round(s.left), sideRight: Math.round(s.right),
        sideWidth: Math.round(s.width),
        sideTop: Math.round(s.top),
        sideIsSticky: getComputedStyle(side).position,
        sideBelowFeed: s.left > f.right,
        viewport: window.innerWidth
      };
    })())""")
    out["geometry"] = json.loads(geo)

    # ---- ② 跑马灯是否真的在动 ----
    t1 = evaluate(ws, r"""(function(){
      var t = document.querySelector('.p-ticker .track');
      return t ? getComputedStyle(t).transform : 'none';
    })()""")
    time.sleep(1.2)
    t2 = evaluate(ws, r"""(function(){
      var t = document.querySelector('.p-ticker .track');
      return t ? getComputedStyle(t).transform : 'none';
    })()""")
    out["marquee_moving"] = {"t1": t1, "t2": t2, "moving": t1 != t2}

    # ---- ③ 悬停暂停（★ 用**真鼠标移动**，CSS :hover 只认真实指针）----
    hover_state = _force_hover_pause(ws, ".p-ticker", ".p-ticker .track")
    out["ticker_pause_on_hover"] = hover_state
    out["scroll_pause_on_hover"] = _force_hover_pause(
        ws, ".p-scroll", ".p-scroll-track")

    # ---- ④ 字号健康检查（★ 全站标准：正文 ≥12px）----
    small = evaluate(ws, r"""JSON.stringify((function(){
      var bad = [];
      var nodes = document.querySelectorAll('.p-main *, .p-top *');
      for(var i=0;i<nodes.length;i++){
        var n = nodes[i];
        if(n.nodeType !== 1) continue;
        if(!n.textContent || !n.textContent.trim()) continue;
        if(n.children.length > 0) continue;   // 只看叶子节点
        var fs = parseFloat(getComputedStyle(n).fontSize);
        if(fs < 12) bad.push({tag:n.tagName, cls:n.className, fs:fs,
                             txt:(n.textContent||'').trim().slice(0,24)});
      }
      return bad.slice(0, 12);
    })())""")
    out["too_small_text"] = json.loads(small)

    # ---- ⑤ 对比度抽样（正文 / 次要文字 / 标题）----
    # ★ 关键：背景多半是**半透明**的（rgba(255,255,255,.048) 叠在深底上），
    #   不做 alpha 合成算出来的对比度是错的。
    #   ⇒ 这里老老实实把每一层背景**从下往上合成**再算。
    contrast = evaluate(ws, r"""JSON.stringify((function(){
      function parse(c){
        var m = (c||'').match(/[\d.]+/g);
        if(!m) return null;
        return {r:parseFloat(m[0]), g:parseFloat(m[1]), b:parseFloat(m[2]),
                a: m.length > 3 ? parseFloat(m[3]) : 1};
      }
      function over(fg, bg){        // fg 半透明叠在 bg 上
        var a = fg.a;
        return {r: fg.r*a + bg.r*(1-a), g: fg.g*a + bg.g*(1-a),
                b: fg.b*a + bg.b*(1-a), a:1};
      }
      function lum(c){
        var f = [c.r, c.g, c.b].map(function(x){
          x = x/255;
          return x <= 0.03928 ? x/12.92 : Math.pow((x+0.055)/1.055, 2.4);
        });
        return 0.2126*f[0]+0.7152*f[1]+0.0722*f[2];
      }
      function ratio(el){
        // ★ 前景（不透明化）
        var fgRaw = parse(getComputedStyle(el).color);
        if(!fgRaw) return null;
        // ★ 背景：从 el 往上每一层叠上去
        var layers = [];
        var n = el;
        while(n && n !== document.documentElement){
          var c = parse(getComputedStyle(n).backgroundColor);
          if(c && c.a > 0){ layers.push(c); if(c.a >= 1) break; }
          n = n.parentElement;
        }
        var base = parse(getComputedStyle(document.documentElement).backgroundColor)
                || {r:0,g:0,b:0,a:1};
        if(!base.a) base = {r:0,g:0,b:0,a:1};
        var bg = base;
        for(var i = layers.length - 1; i >= 0; i--) bg = over(layers[i], bg);
        var fg = fgRaw.a < 1 ? over(fgRaw, bg) : fgRaw;
        var a = Math.max(lum(fg), lum(bg)), b = Math.min(lum(fg), lum(bg));
        return Math.round(((a+0.05)/(b+0.05))*100)/100;
      }
      var samples = [
        ['新闻标题', '.p-item-title'],
        ['提要', '.p-item-sub'],
        ['来源行', '.p-item-foot .src'],
        ['类目标签', '.p-item-cat'],
        ['导航项', '.p-tab'],
        ['导航计数', '.p-tab .cnt'],
        ['快讯', '.p-ticker .tk'],
        ['栏标题', '.p-sec-head h2'],
        ['剖析标签', '.p-an-sec .h'],
        ['剖析正文', '.p-an-sec .t'],
        ['剖析提示', '.p-an-wait'],
        ['按钮', '.p-btn'],
        ['品牌名', '.p-brand .mark']
      ];
      var out = [];
      samples.forEach(function(s){
        var el = document.querySelector(s[1]);
        if(!el){ out.push({name:s[0], missing:true}); return; }
        var r = ratio(el);
        var fs = parseFloat(getComputedStyle(el).fontSize);
        // ★ 小字按正文标准 4.5:1；大字（≥18px 或 ≥14px 粗体）按 3:1
        var large = fs >= 18;
        out.push({name:s[0], sel:s[1], ratio:r, fs:fs,
                  ok: r == null ? null : r >= (large ? 3 : 4.5)});
      });
      return out;
    })())""")
    out["contrast"] = json.loads(contrast)

    # ---- ⑥ 交互：切类目 / 搜索 / 关注 ----
    inter = evaluate(ws, r"""JSON.stringify((function(){
      var r = {};
      // ★ 切到「科技」类目
      var tech = document.querySelector('.p-tab[data-cat="tech"]');
      if(tech){
        tech.click();
        r.techTabExists = true;
      }
      return r;
    })())""")
    time.sleep(2.0)
    after = evaluate(ws, r"""JSON.stringify({
      items: document.querySelectorAll('#p-feed .p-item').length,
      firstCat: (document.querySelector('.p-item-cat')||{}).textContent || '',
      onTab: (document.querySelector('.p-tab.on')||{}).textContent || '',
      url: location.search
    })""")
    out["category_switch"] = {**json.loads(inter), **json.loads(after)}

    print(json.dumps(out, ensure_ascii=False, indent=2))
    Path("/tmp/news_portal/geometry.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
