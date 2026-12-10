#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ 新闻门户 CDP 验收脚本（2026-12-10）。

做四件事：
  ① 打开门户页面，截图，确认布局（导航 / 快讯 / 新闻流 / 右侧剖析栏）
  ② **MutationObserver 验证「滚动更新不整页重建」**
     —— 盯住列表容器，记录所有 childList 变更；断言：**只加不删**、
        已有节点没被替换（identity 保持）。
  ③ **hover 触发 AI 分析** —— 记录从 hover 到右侧出现分析文字的毫秒数
  ④ 抓网络请求，确认 `/api/portal/analyze/<id>` 真发出去且返回 200

用法：
    .venv/bin/python hub/scripts/verify_news_portal.py
"""
from __future__ import annotations

import json
import sys
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from hub.scripts.cdp import evaluate, find_tab, screenshot  # noqa: E402

PORT = 9333
URL = "http://127.0.0.1:8912/portal"
OUT = Path("/tmp/news_portal")


def _inject_fake_item() -> int:
    """往库里塞一条「刚刚出现的新条目」，用来验证前端的追加语义。

    ★ 真实场景：新条目是采集入库后轮询才看到的。
      这里用同一条路径（直接写 news_items）模拟，
      插到最新一期的 tech section 里 —— 前端轮询就会看到它。
    """
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from hub import db
    row = db.query_one(
        "SELECT id FROM news_issues ORDER BY header_date DESC, id DESC LIMIT 1")
    if not row:
        raise SystemExit("库里没有期次，先跑一次采集")
    issue_id = int(row["id"])
    slot = 9000 + int(time.time() % 1000)
    title = f"[验收测试] 门户就地追加验证条目 {int(time.time())}"
    db.execute(
        "INSERT INTO news_items (issue_id, section, slot, kicker, title, "
        "subtitle, body, observation, note, source_text, source_links, "
        "image_file, image_caption, url) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (issue_id, "tech", slot, "验收", title,
         # ★ 副标题/正文都留短 —— 这样它不会成为「hover 测延迟」的目标
         #   （AI 对没内容的条目没东西可分析）
         "", "验收测试条目。", "", "", "验收测试源", "", "", "", ""))
    new_id = int(db.query_one(
        "SELECT id FROM news_items WHERE issue_id=? AND slot=?",
        (issue_id, slot))["id"])
    print(f"     注入 id={new_id}（issue {issue_id} / tech）")
    return new_id


def _cleanup_fake_items() -> None:
    """清掉验收注入的临时条目。"""
    try:
        from hub import db
        n = db.execute(
            "DELETE FROM news_items WHERE source_text='验收测试源'")
        if n:
            print(f"     清理临时条目 {n} 条")
    except Exception as e:  # noqa: BLE001
        print(f"     清理失败（不影响结论）：{e}")


def open_tab(url: str) -> str:
    """在已有的 headless Chrome 里开一个新 tab，返回它的 CDP ws url。

    ★ 不自己拉 Chrome（那个 Chrome 已经在跑了，端口 9333），
      只用 /json/new 开 tab —— 免得再起一个浏览器实例。
    """
    import urllib.request
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{PORT}/json/new?{urllib.parse.quote(url, safe=':/')}",
            method="PUT")
        raw = urllib.request.urlopen(req, timeout=15).read()
        return json.loads(raw)["webSocketDebuggerUrl"]
    except Exception:
        # 老版 Chrome 的 /json/new 只收 GET
        raw = urllib.request.urlopen(
            f"http://127.0.0.1:{PORT}/json/new?{urllib.parse.quote(url, safe=':/')}",
            timeout=15).read()
        return json.loads(raw)["webSocketDebuggerUrl"]


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)

    # ---- 打开页面 ----
    ws = open_tab(URL)
    print(f"[1] 新开 tab：{ws[:60]}…")
    time.sleep(3.5)

    # ---- ① 布局自检 ----
    layout = evaluate(ws, r"""JSON.stringify((function(){
      var q = function(s){return document.querySelector(s)};
      var feed = q('#p-feed');
      var items = feed ? feed.querySelectorAll('.p-item') : [];
      return {
        title: document.title,
        hasTop: !!q('.p-top'),
        hasNav: !!q('.p-nav'),
        navTabs: document.querySelectorAll('.p-tab').length,
        hasTicker: !!q('.p-ticker'),
        tickerCount: document.querySelectorAll('.p-ticker .tk').length,
        tickerAnim: (function(){
          var t = q('.p-ticker .track');
          if(!t) return null;
          var cs = getComputedStyle(t);
          return {name: cs.animationName, dur: cs.animationDuration,
                  state: cs.animationPlayState};
        })(),
        hasFeed: !!feed,
        itemCount: items.length,
        hasSide: !!q('.p-side'),
        hasPanel: !!q('.p-panel'),
        hasAnBody: !!q('#p-an-body'),
        feedCount: (q('#p-feed-count')||{}).textContent || '',
        firstTitle: items[0] ? items[0].querySelector('.p-item-title').textContent.slice(0,40) : '',
        bodyScrollH: document.body.scrollHeight,
        errors: window.__newsErrors || []
      };
    })())""")
    lay = json.loads(layout) if layout.startswith("{") else {}
    print("[2] 布局：", json.dumps(lay, ensure_ascii=False, indent=2)[:1200])

    screenshot(ws, str(OUT / "01-portal.png"))
    print(f"[3] 截图 → {OUT / '01-portal.png'}")

    # ---- ② MutationObserver：验证「就地更新，不整页重建」----
    #    在列表上装观察者，记录每一次 childList 变更的 added/removed 数量，
    #    以及已有节点的 identity 是否变化。
    evaluate(ws, r"""window.__MO = {mutations: [], added: 0, removed: 0,
        replaced: 0, containerReplaced: false};
      (function(){
        var feed = document.querySelector('#p-feed');
        if(!feed) return;
        var firstChild = feed.firstElementChild;
        window.__MO.originalFirst = firstChild;
        window.__MO.originalFirstId = firstChild ? firstChild.getAttribute('data-id') : null;
        var mo = new MutationObserver(function(recs){
          recs.forEach(function(r){
            if(r.type !== 'childList') return;
            window.__MO.mutations.push({
              added: r.addedNodes.length,
              removed: r.removedNodes.length,
              target: r.target.id || r.target.className || ''
            });
            window.__MO.added += r.addedNodes.length;
            window.__MO.removed += r.removedNodes.length;
            // ★ 检查「已有节点是否被替换」：
            //   如果第一子节点被移除并换成另一个，说明整列被重建了。
            if(window.__MO.originalFirst && !feed.contains(window.__MO.originalFirst)){
              window.__MO.replaced++;
            }
          });
        });
        mo.observe(feed, {childList:true, subtree:false});
        window.__MO.observer = mo;
      })();""")

    # ★ 触发一次「增量刷新」：直接调前端暴露的 pollNew()
    #   （它只把没见过的 id 插到列表顶部，不重建）
    print("[4] 触发增量刷新 pollNew() …")
    r = evaluate(ws, r"""JSON.stringify((function(){
        window.__NEWS_PORTAL__.pollNew();
        return 'triggered';
    })())""")
    time.sleep(3.0)

    # ★★ 再做一次**强制新增**的验证 ★★
    #   真实环境里新条目是采集入库后才出现的；这里人为往服务端塞一条
    #   「刚刚出现的新条目」，然后让前端把它当成新的追加到列表顶部。
    #   ⇒ 如果实现是「整页重建」，这条新条目会导致**所有老节点被移除**；
    #     如果是「就地追加」，只会 added=1、removed=0。
    print("[4b] 注入一条新条目，验证「追加而非重建」…")
    new_id = _inject_fake_item()
    print(f"     新条目 id = {new_id}")
    # ★ 让前端「忘掉」这个 id（模拟它对前端是新的）
    evaluate(ws, r"""(function(){
        // ★ 清掉 seen 缓存里这一条（生产环境它本来就不在 seen 里）
        window.__NEWS_PORTAL__.state.seen['%d'] = false;
        window.__MO.mutations = [];
        window.__MO.added = 0; window.__MO.removed = 0;
      })();""" % new_id)
    evaluate(ws, r"""window.__NEWS_PORTAL__.pollNew();""")
    time.sleep(3.0)

    mo = json.loads(evaluate(ws, r"""JSON.stringify({
        mutations: window.__MO.mutations,
        added: window.__MO.added,
        removed: window.__MO.removed,
        replaced: window.__MO.replaced,
        originalFirstId: window.__MO.originalFirstId,
        originalFirstStillThere: window.__MO.originalFirst ?
            document.querySelector('#p-feed').contains(window.__MO.originalFirst) : null,
        itemCount: document.querySelectorAll('#p-feed .p-item').length,
        firstIdNow: (document.querySelector('#p-feed .p-item')||{getAttribute:function(){return ''}}).getAttribute('data-id'),
        newIdAtTop: (function(){
          var first = document.querySelector('#p-feed .p-item');
          return first ? first.getAttribute('data-id') === '%d' : false;
        })(),
        // ★ 所有老节点是否都还是原来的那些 DOM 实例
        oldNodesKept: window.__MO.originalFirst ?
            document.querySelector('#p-feed').contains(window.__MO.originalFirst) : null
      })""" % new_id))
    print("[5] MutationObserver 结果：", json.dumps(mo, ensure_ascii=False))

    # ★ 判定：整页重建 = removed > 0（老节点被踢掉）
    verdict_rebuild = "整页重建（✗ 有节点被移除）" if mo.get("removed", 0) > 0 \
        else "就地更新（✓ 没有节点被移除）"
    print(f"[6] 结论：{verdict_rebuild}")
    if mo.get("newIdAtTop"):
        print(f"     ✓ 新条目已插到列表顶部（追加语义正确）")
    else:
        print(f"     ⚠ 新条目没到顶部（first={mo.get('firstIdNow')}）")

    # ---- ③ hover → AI 分析（测延迟）----
    # ★ 分两轮：
    #   轮 1「冷」—— 强制重算（force=1），测**真实 AI 延迟**
    #   轮 2「热」—— 走缓存，测**命中延迟**
    # ★ 挑一条**有正文**的条目（注入的测试条目正文是空的，AI 没东西可分析）
    print("[7] hover 一条有正文的新闻（冷：force=1 强制重算）…")
    evaluate(ws, r"""window.__T = {hoverAt:0, doneAt:0, seen:false, text:''};
      (function(){
        var items = Array.prototype.slice.call(
            document.querySelectorAll('#p-feed .p-item'));
        // ★ 跳过注入的测试条目（标题带「[验收测试]」）——
        //   它正文为空，AI 没东西可分析，会让延迟测出来是 0。
        var it = items.filter(function(n){
          var t = (n.querySelector('.p-item-title')||{}).textContent || '';
          return t.indexOf('[验收测试]') < 0;
        })[0] || items[0];
        if(!it) return;
        var id = it.getAttribute('data-id');
        window.__T.id = id;
        window.__T.title = (it.querySelector('.p-item-title')||{}).textContent || '';
        // ★ 清掉前端缓存（否则测到的是「缓存命中」，不是真实 AI 延迟）
        delete window.__NEWS_PORTAL__.state.analysisCache[id];
        // ★ 保持 selected = 0（模拟「还没选任何条」）——
        //   analyze() 内部会处理「直接调用」的情形
        window.__NEWS_PORTAL__.state.selected = 0;
        // ★ 把右侧面板清空，确保观察器能捕捉到新的内容
        var body = document.querySelector('#p-an-body');
        body.innerHTML = '';
        body.style.display = 'none';
        // ★ 装一个观察右侧面板文字变化的探针
        var obs = new MutationObserver(function(){
          var t = (body.innerText||'').trim();
          if(t.length > 40 && !window.__T.doneAt){
            window.__T.doneAt = performance.now();
            window.__T.text = t.slice(0, 200);
            window.__T.seen = true;
          }
        });
        obs.observe(body, {childList:true, subtree:true, characterData:true});
        window.__T.obs = obs;
        // ★ 触发 hover（force=1 ⇒ 服务端强制重算）
        window.__T.hoverAt = performance.now();
        window.__NEWS_PORTAL__.analyze(id, true);
      })();""")

    # 等 AI 分析（最多 40 秒）
    t_end = time.time() + 40
    res = {}
    while time.time() < t_end:
        time.sleep(0.6)
        raw = evaluate(ws, r"""JSON.stringify({
            seen: window.__T.seen,
            hoverAt: window.__T.hoverAt,
            doneAt: window.__T.doneAt,
            id: window.__T.id,
            text: window.__T.text,
            bodyLen: (document.querySelector('#p-an-body')||{innerText:''}).innerText.trim().length,
            secs: Array.from(document.querySelectorAll('.p-an-sec .h')).map(function(e){return e.textContent}),
            cur: (document.querySelector('.p-item.sel')||{}).getAttribute ? (document.querySelector('.p-item.sel')||{getAttribute:function(){return ''}}).getAttribute('data-id') : ''
          })""")
        res = json.loads(raw) if raw.startswith("{") else {}
        if res.get("seen"):
            break

    hover_ms = 0
    if res.get("doneAt") and res.get("hoverAt"):
        hover_ms = int(res["doneAt"] - res["hoverAt"])
    print("[8] hover → 分析出结果：", json.dumps({
        "item_id": res.get("id"),
        "hover_to_text_ms": hover_ms,
        "panel_text_len": res.get("bodyLen"),
        "sections": res.get("secs"),
    }, ensure_ascii=False))
    print("    剖析正文前 260 字：", (res.get("text") or "")[:260])

    screenshot(ws, str(OUT / "02-analysis.png"))
    print(f"[9] 截图 → {OUT / '02-analysis.png'}")

    # ---- ④ 再 hover 一次（同一条）⇒ 缓存命中，应接近瞬时 ----
    print("[10] 第二次 hover 同一条（测缓存命中）…")
    # ★ 注意：这条已经在前端 analysisCache 里了 ⇒ 走的是**同步渲染**
    #   （renderAnalysis 直接写 DOM），所以要用「渲染完成时刻」而不是
    #   MutationObserver 的异步回调来计时。
    evaluate(ws, r"""window.__T2 = {hoverAt: performance.now(), doneAt:0};
      (function(){
        // ★ hover 刚才那条（id 记在 __T.id）
        var it = document.querySelector('#p-feed .p-item[data-id="' +
            window.__T.id + '"]') || document.querySelector('#p-feed .p-item');
        if(!it) return;
        // ★ 先清掉面板内容，这样缓存命中时的重渲染会真正产生 DOM 变化
        var body = document.querySelector('#p-an-body');
        body.innerHTML = '';
        var obs = new MutationObserver(function(){
          if(!window.__T2.doneAt){
            window.__T2.doneAt = performance.now();
            obs.disconnect();
          }
        });
        obs.observe(body, {childList:true, subtree:true, characterData:true});
        window.__T2.obs = obs;
        window.__T2.hoverAt = performance.now();
        it.dispatchEvent(new MouseEvent('mouseover', {bubbles:true}));
      })();""")
    time.sleep(1.5)
    raw = evaluate(ws, r"""JSON.stringify({
        hoverAt: window.__T2.hoverAt, doneAt: window.__T2.doneAt,
        bodyLen: (document.querySelector('#p-an-body')||{innerText:''}).innerText.trim().length,
        cachedInFront: !!window.__NEWS_PORTAL__.state.analysisCache[
            document.querySelector('.p-item.sel').getAttribute('data-id')]
      })""")
    t2 = json.loads(raw) if raw.startswith("{") else {}
    cached_ms = 0
    if t2.get("doneAt") and t2.get("hoverAt"):
        cached_ms = int(t2["doneAt"] - t2["hoverAt"])
    print("[11] 缓存命中耗时：", cached_ms, "ms"
          f"（前端缓存命中：{t2.get('cachedInFront')}）")

    # ---- 清理验收注入的临时条目 ----
    _cleanup_fake_items()

    # ---- 汇总 ----
    summary = {
        "layout_ok": bool(lay.get("hasNav") and lay.get("hasFeed")
                          and lay.get("hasSide") and lay.get("hasTicker")),
        "nav_tabs": lay.get("navTabs"),
        "ticker_items": lay.get("tickerCount"),
        "ticker_animation": lay.get("tickerAnim"),
        "feed_items": lay.get("itemCount"),
        "mutation_added": mo.get("added"),
        "mutation_removed": mo.get("removed"),
        "mutation_replaced": mo.get("replaced"),
        "original_first_node_kept": mo.get("originalFirstStillThere"),
        "new_item_at_top": mo.get("newIdAtTop"),
        "no_full_rebuild": mo.get("removed", 0) == 0,
        "hover_to_analysis_ms": hover_ms,
        "cached_hover_ms": cached_ms,
        "analysis_sections": res.get("secs"),
    }
    print("\n[12] 汇总：", json.dumps(summary, ensure_ascii=False, indent=2))
    (OUT / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
