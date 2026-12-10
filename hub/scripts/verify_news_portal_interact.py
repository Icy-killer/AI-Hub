#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ 门户交互链路验收（2026-12-10）。

按真实用户路径走一遍：
  ① 点「关注星」⇒ 关注落库 ⇒ 状态变 ★ ⇒ 「我的关注」流出现该类目内容
  ② 取消关注 ⇒ 状态变 ☆ ⇒ 「我的关注」流空
  ③ 搜索 ⇒ 列表变 ⇒ 清空 ⇒ 列表复原
  ④ 切类目 ⇒ URL 变 ?cat=xxx ⇒ 列表首条类目正确
  ⑤ 点「阅读全文」⇒ 跳到文章页 ⇒ 有正文 + 相关阅读
  ⑥ 报纸导出链接仍然可达
"""
from __future__ import annotations

import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from hub.scripts.cdp import evaluate  # noqa: E402

PORT = 9333
URL = "http://127.0.0.1:8912/portal"
OUT = Path("/tmp/news_portal")


def new_tab(url: str) -> str:
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{PORT}/json/new?{urllib.parse.quote(url, safe=':/')}",
            method="PUT")
        return json.loads(urllib.request.urlopen(req, timeout=15).read())["webSocketDebuggerUrl"]
    except Exception:
        return json.loads(urllib.request.urlopen(
            f"http://127.0.0.1:{PORT}/json/new?{urllib.parse.quote(url, safe=':/')}",
            timeout=15).read())["webSocketDebuggerUrl"]


def js(ws: str, expr: str):
    raw = evaluate(ws, expr)
    if raw.startswith("{") or raw.startswith("["):
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return raw
    return raw


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    res = {}

    # 清掉上次的测试订阅，从干净状态开始
    from hub import db
    db.execute("DELETE FROM news_subscriptions WHERE target='life'")

    ws = new_tab(URL)
    time.sleep(3.5)
    print("[1] 打开门户")

    # ---- ① 点「生活」类目的关注星 ----
    star_state = js(ws, r"""JSON.stringify((function(){
      var st = document.querySelector('.p-star[data-target="life"]');
      if(!st) return {err:'没找到生活类目的星'};
      var before = st.classList.contains('on');
      st.click();
      return {before: before};
    })())""")
    time.sleep(1.2)
    after = js(ws, r"""JSON.stringify((function(){
      var st = document.querySelector('.p-star[data-target="life"]');
      var s = window.__NEWS_PORTAL__.state.subs;
      return {on: st.classList.contains('on'),
              glyph: st.textContent,
              title: st.getAttribute('title'),
              inSubs: Object.keys(s).some(function(k){return k.indexOf('life')>=0;})};
    })())""")
    res["subscribe"] = {"before": star_state.get("before"), **after}
    print("[2] 关注「生活」：", json.dumps(res["subscribe"], ensure_ascii=False))

    # ---- ② 「我的关注」tab → 应有内容 ----
    followed = js(ws, r"""(function(){
      var t = document.querySelector('.p-tab[data-cat="followed"]');
      if(t) t.click();
      return 'clicked';
    })()""")
    time.sleep(2.0)
    res["followed_feed"] = js(ws, r"""JSON.stringify({
      items: document.querySelectorAll('#p-feed .p-item').length,
      cats: Array.from(document.querySelectorAll('.p-item-cat')).slice(0,6)
              .map(function(e){return e.textContent}),
      count: (document.querySelector('#p-feed-count')||{}).textContent || ''
    })""")
    print("[3] 我的关注流：", json.dumps(res["followed_feed"], ensure_ascii=False))

    # ---- ③ 取消关注 ----
    js(ws, r"""document.querySelector('.p-star[data-target="life"]').click();""")
    time.sleep(1.5)
    res["unsubscribe"] = js(ws, r"""JSON.stringify((function(){
      var st = document.querySelector('.p-star[data-target="life"]');
      return {on: st.classList.contains('on'), glyph: st.textContent};
    })())""")
    # 重新切一次「我的关注」
    js(ws, r"""document.querySelector('.p-tab[data-cat="followed"]').click();""")
    time.sleep(2.0)
    res["followed_after_unsub"] = js(ws, r"""JSON.stringify({
      items: document.querySelectorAll('#p-feed .p-item').length,
      empty: !!document.querySelector('#p-feed-empty')
    })""")
    print("[4] 取消关注：", json.dumps(res["unsubscribe"], ensure_ascii=False),
          "| 关注流：", json.dumps(res["followed_after_unsub"], ensure_ascii=False))

    # ---- ④ 搜索 ----
    js(ws, r"""(function(){
      var i = document.querySelector('#p-search-input');
      i.value = 'AI';
      i.dispatchEvent(new Event('input', {bubbles:true}));
    })()""")
    time.sleep(2.5)
    res["search"] = js(ws, r"""JSON.stringify({
      items: document.querySelectorAll('#p-feed .p-item').length,
      first: (document.querySelector('.p-item-title')||{}).textContent || ''
    })""")
    print("[5] 搜索「AI」：", json.dumps(res["search"], ensure_ascii=False))
    # 清空
    js(ws, r"""(function(){
      var i = document.querySelector('#p-search-input');
      i.value = '';
      i.dispatchEvent(new Event('input', {bubbles:true}));
    })()""")
    time.sleep(2.5)
    res["search_cleared"] = js(ws, r"""JSON.stringify({
      items: document.querySelectorAll('#p-feed .p-item').length
    })""")
    print("[6] 清空搜索：", json.dumps(res["search_cleared"], ensure_ascii=False))

    # ---- ⑤ 切类目 ----
    js(ws, r"""document.querySelector('.p-tab[data-cat="finance"]').click();""")
    time.sleep(2.0)
    res["category"] = js(ws, r"""JSON.stringify({
      url: location.search,
      onTab: (document.querySelector('.p-tab.on')||{}).textContent || '',
      cats: Array.from(document.querySelectorAll('.p-item-cat')).slice(0,4)
              .map(function(e){return e.textContent})
    })""")
    print("[7] 切「财经」：", json.dumps(res["category"], ensure_ascii=False))

    # ---- ⑥ 文章页 ----
    js(ws, r"""(function(){
      var a = document.querySelector('.p-item .read');
      if(a) a.click();
    })()""")
    time.sleep(2.5)
    res["article"] = js(ws, r"""JSON.stringify({
      url: location.pathname,
      h1: (document.querySelector('.p-article h1')||{}).textContent || '',
      paras: document.querySelectorAll('.p-article .body p').length,
      hasRel: !!document.querySelector('.p-article .rel'),
      hasLinks: !!document.querySelector('.p-article .links'),
      hasBack: !!document.querySelector('.p-article .back')
    })""")
    print("[8] 文章页：", json.dumps(res["article"], ensure_ascii=False))

    # ---- ⑦ 来源筛选（★ 先回到门户首页 —— 上一停在文章页）----
    js(ws, r"""location.href='/portal';""")
    time.sleep(2.8)
    src_res = js(ws, r"""JSON.stringify((function(){
      var sel = document.querySelector('#p-source-select');
      if(!sel) return {err:'没有来源下拉'};
      var opts = Array.from(sel.options).slice(0,4).map(function(o){
        return o.value + '(' + o.textContent + ')';
      });
      // ★ 选第一个有数量的来源
      var target = '';
      for(var i=0;i<sel.options.length;i++){
        if(sel.options[i].value && /（\d+）/.test(sel.options[i].textContent)){
          target = sel.options[i].value; break;
        }
      }
      sel.value = target;
      sel.dispatchEvent(new Event('change', {bubbles:true}));
      return {opts: opts, picked: target};
    })())""")
    time.sleep(2.5)
    src_after = js(ws, r"""JSON.stringify({
      items: document.querySelectorAll('#p-feed .p-item').length,
      srcs: Array.from(document.querySelectorAll('.p-item-foot .src')).slice(0,5)
              .map(function(e){return e.textContent}),
      url: location.search,
      starVisible: (function(){
        var st = document.querySelector('#p-src-star');
        return st ? getComputedStyle(st).display !== 'none' : false;
      })(),
      starTarget: (document.querySelector('#p-src-star')||{getAttribute:function(){return ''}}).getAttribute('data-target')
    })""")
    res["source_filter"] = {**src_res, **src_after}
    print("[10] 来源筛选：", json.dumps(res["source_filter"], ensure_ascii=False))

    # ---- ⑧ 关注这个来源 ----
    js(ws, r"""document.querySelector('#p-src-star').click();""")
    time.sleep(1.5)
    res["subscribe_source"] = js(ws, r"""JSON.stringify((function(){
      var st = document.querySelector('#p-src-star');
      var s = window.__NEWS_PORTAL__.state.subs;
      var tgt = st.getAttribute('data-target');
      return {on: st.classList.contains('on'), glyph: st.textContent,
              target: tgt,
              inSubs: Object.keys(s).some(function(k){return k.indexOf(tgt)>=0;})};
    })())""")
    print("[11] 关注来源：", json.dumps(res["subscribe_source"], ensure_ascii=False))

    # ---- ⑨ 报纸导出链接可达 ----
    js(ws, r"""location.href='/portal';""")
    time.sleep(2.5)
    export_url = js(ws, r"""(function(){
      var a = document.querySelector('.p-btn.primary');
      return a ? a.getAttribute('href') : '';
    })()""")
    code = "?"
    try:
        req = urllib.request.Request(f"http://127.0.0.1:8912{export_url}")
        with urllib.request.urlopen(req, timeout=15) as r:
            code = r.status
    except Exception as e:  # noqa: BLE001
        code = str(e)
    res["export"] = {"url": export_url, "http": code}
    print("[9] 报纸导出：", json.dumps(res["export"], ensure_ascii=False))

    (OUT / "interaction.json").write_text(
        json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n[10] 全部交互结果已写入 /tmp/news_portal/interaction.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
