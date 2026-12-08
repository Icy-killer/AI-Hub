#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""修 lottery 前端「只显示 200 期」的限制。

★★ 根因（★ 实测定位）：
   1. ``app.js`` 的 ``#dLimit`` 输入框写死 ``max="1000"``
      —— ★ 就算默认值是 2000，★ 用户也**改不大于 1000**
   2. 一次渲染 2000+ 行 DOM ⇒ ★ 卡顿

★★ 修法：
   - 把上限提到 **10000**（★ 服务端 ``le=20000`` 允许）
   - ★ 加「**加载更多**」按钮：★ 首屏 200 条，★ 每次再加 200 条
     ⇒ ★ 一次查 2000 期**不会崩**，★ 而且用户能一路翻到 2000+
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "hub" / "modules" / "lottery" / "web" / "app.js"


def main() -> int:
    src = JS.read_text(encoding="utf-8")
    orig = src

    # ── 1) 状态里加「已显示多少条」──
    old = """  drawQuery: { limit: 2000, number: 0, from: '', to: '' },"""
    new = """  drawQuery: { limit: 2000, number: 0, from: '', to: '' },
  // ★★ 已渲染多少条（★ 首屏 200，★ 点「加载更多」每次 +200）
  //   ★ 这是「一次查 2000 期不崩」的关键
  drawShown: 200,"""
    assert old in src, "state 锚点没找到"
    src = src.replace(old, new, 1)

    # ── 2) 期数输入框上限 1000 → 10000 ──
    old2 = """<input class="input" type="number" id="dLimit" value="${q.limit}" min="10" max="1000">"""
    new2 = """<input class="input" type="number" id="dLimit" value="${q.limit}" min="10" max="10000" step="100">"""
    assert old2 in src, "dLimit 锚点没找到"
    src = src.replace(old2, new2, 1)

    # ── 3) 只渲染前 drawShown 条 ──
    old3 = """  const rows = S.draws.map(d => {"""
    new3 = """  // ★★ 只渲染前 N 条（★ 剩下的靠「加载更多」）
  const shown = Math.min(S.drawShown || 200, S.draws.length);
  const rows = S.draws.slice(0, shown).map(d => {"""
    assert old3 in src, "rows 锚点没找到"
    src = src.replace(old3, new3, 1)

    # ── 4) 底部加「加载更多」按钮 ──
    old4 = """    <div class="card mt12">
      <div class="draw-list">${rows || '<div class="empty">没有匹配的记录</div>'}</div>
    </div>
  `;

  $('#btnSearch').onclick = () => {
    S.drawQuery.limit = Number($('#dLimit').value) || 60;
    S.drawQuery.number = Number($('#dNum').value) || 0;
    S.drawQuery.from = $('#dFrom').value;
    S.drawQuery.to = $('#dTo').value;
    loadView();
  };
}"""
    new4 = """    <div class="card mt12">
      <div class="draw-list">${rows || '<div class="empty">没有匹配的记录</div>'}</div>
    </div>
    ${shown < S.draws.length ? `<div class="row-end mt12">
        <button class="btn" id="btnMore">${iconSvg('chevron-down', 14, '')} 再加载 ${Math.min(200, S.draws.length - shown)} 条（还有 ${S.draws.length - shown} 条）</button>
        <span class="muted fs12">已显示 ${shown} / ${S.draws.length} 条</span>
      </div>` : `<div class="muted fs12 mt12">已显示全部 ${S.draws.length} 条</div>`}
  `;

  $('#btnSearch').onclick = () => {
    S.drawQuery.limit = Number($('#dLimit').value) || 60;
    S.drawQuery.number = Number($('#dNum').value) || 0;
    S.drawQuery.from = $('#dFrom').value;
    S.drawQuery.to = $('#dTo').value;
    S.drawShown = 200;
    loadView();
  };
  const more = $('#btnMore');
  if (more) {
    more.onclick = () => {
      S.drawShown = (S.drawShown || 200) + 200;
      loadView();
    };
  }
}"""
    assert old4 in src, "底部锚点没找到"
    src = src.replace(old4, new4, 1)

    JS.write_text(src, encoding="utf-8")
    print(f"== 已修改 {JS.relative_to(ROOT)} ==")
    print(f"   （原 {len(orig)} 字节 → 新 {len(src)} 字节）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
