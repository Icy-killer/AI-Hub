#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""在下载中心前端加「★ 以图搜图」入口（★ 用户点名要「找更多的方式」）。

★★ 功能：
   - 输入一个图片 URL ⇒ ★ 列出所有「以图搜图」引擎的入口
   - ★ 明确标注每个引擎**本机是否可达**
   - ★ 只做**索引跳转**（★ 不代下载、不托管图片）
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "hub" / "modules" / "ebookwall" / "web" / "app.js"
HTML = ROOT / "hub" / "modules" / "ebookwall" / "web" / "index.html"


def patch_js() -> None:
    src = JS.read_text(encoding="utf-8")

    # ── 1) 视图分派里加 'reverse' ──
    old = """  if (EW.view === 'search') body = ewViewSearch();"""
    new = """  if (EW.view === 'search') body = ewViewSearch();
  else if (EW.view === 'reverse') body = ewViewReverse();"""
    assert old in src, "视图分派锚点没找到"
    src = src.replace(old, new, 1)

    # ── 2) 加视图函数 ──
    anchor = """function ewViewSearch() {"""
    view = """/* ================================================================
 * ★ 以图搜图（★ 用户诉求：「找更多的方式」）
 * —— ★ 只做**索引跳转**，★ 不代下载、不托管图片
 * ================================================================ */
async function ewLoadReverse() {
  if (EW.reverseEngines && EW.reverseEngines.length) return;
  try {
    const r = await ewApi('/api/reverse-search?image_url=' +
      encodeURIComponent('https://example.com/probe.png'));
    EW.reverseEngines = r.engines || [];
  } catch (e) {
    EW.reverseEngines = [];
  }
}

function ewViewReverse() {
  const eng = EW.reverseEngines || [];
  const url = EW.reverseUrl || '';
  const rows = eng.map(e => {
    const ok = /本机实测可达/.test(e.note || '');
    return `<div class="ew-dir">
      <span class="ew-dir-kind">图搜图</span>
      <div class="ew-dir-main">
        <div class="ew-dir-name">${ewEsc(e.name)}
          <span class="ew-tag ${ok ? 'ok' : 'soft'}">${ok ? '本机可达' : '本机不可达'}</span>
        </div>
        <div class="ew-dir-note">${ewEsc(e.note || '')}</div>
      </div>
      <div class="ew-dir-act">
        <a class="ew-btn sm" target="_blank" rel="noopener"
           href="${ewEsc(e.id && EW.reverseUrl
             ? (EW.reverseEngines.find(x => x.id === e.id) ? '#' : '#') : '#')}"
           ${url ? `onclick="ewReverseGo('${ewEsc(e.id)}'); return false;"` : ''}>
          ${ewIco('external', 14)} 打开
        </a>
      </div>
    </div>`;
  }).join('');

  return `<div class="ew-search">
    <div class="ew-search-bar">
      <input id="ewRevUrl" class="ew-inp"
        placeholder="粘贴图片 URL（★ 以图搜图）" value="${ewEsc(url)}">
      <button id="ewRevBtn" class="ew-btn pri">${ewIco('search', 14)} 生成搜图入口</button>
    </div>
    <div class="ew-warn" style="margin-top:12px">
      ${ewIco('warning', 14)} ★ **只做索引跳转**：★ 这里不代下载、不托管图片。
      ★ 搜到的原图请自行确认授权后再使用。
    </div>
    ${url ? `<div class="ew-results" style="margin-top:12px">${rows}</div>` : `
    <div class="ew-empty">
      <div class="ew-empty-ico">${ewIco('search', 28)}</div>
      <div>粘贴一个图片 URL，生成各引擎的以图搜图入口</div>
      <div class="ew-empty-s">支持 Google Lens · Bing 视觉搜索 · Yandex 图片 · IQDB · ASCII2D · SauceNAO · TinEye</div>
    </div>`}
  </div>`;
}

function ewReverseGo(engineId) {
  const url = (EW.reverseUrl || '').trim();
  if (!url) return;
  const map = {
    'google-lens': 'https://lens.google.com/uploadbyurl?url=',
    'bing-visual': 'https://www.bing.com/images/search?q=imgurl:',
    'yandex-visual': 'https://yandex.com/images/search?rpt=imageview&url=',
    'iqdb-web': 'https://iqdb.org/?url=',
    'ascii2d-web': 'https://ascii2d.net/search/url/',
    'saucenao-web': 'https://saucenao.com/search.php?db=999&url=',
    'tineye-web': 'https://tineye.com/search?url=',
  };
  const base = map[engineId];
  if (!base) return;
  window.open(base + encodeURIComponent(url), '_blank', 'noopener');
}

function ewViewSearch() {"""
    assert anchor in src, "视图函数锚点没找到"
    src = src.replace(anchor, view, 1)

    # ── 3) 挂事件 ──
    old2 = """  const sb = document.getElementById('ewSearchBtn');
  if (sb) sb.onclick = () => ewSearch(false);"""
    new2 = """  if (EW.view === 'reverse') {
    ewLoadReverse();
    const rb = document.getElementById('ewRevBtn');
    if (rb) rb.onclick = () => {
      const inp = document.getElementById('ewRevUrl');
      EW.reverseUrl = inp ? inp.value.trim() : '';
      ewRender();
    };
  }
  const sb = document.getElementById('ewSearchBtn');
  if (sb) sb.onclick = () => ewSearch(false);"""
    assert old2 in src, "事件锚点没找到"
    src = src.replace(old2, new2, 1)

    JS.write_text(src, encoding="utf-8")
    print(f"== 已改 {JS.relative_to(ROOT)} ==")


def patch_nav() -> None:
    """★ 导航是**JS 生成**的（★ EW_VIEWS），★ 所以改 app.js 就够。"""
    src = JS.read_text(encoding="utf-8")
    old = """const EW_VIEWS = {
  search: '搜索与浏览',
  queue: '下载队列',
  library: '已下载库',
  directory: '来源与引擎',
  env: '环境',
};"""
    new = """const EW_VIEWS = {
  search: '搜索与浏览',
  reverse: '以图搜图',
  queue: '下载队列',
  library: '已下载库',
  directory: '来源与引擎',
  env: '环境',
};"""
    assert old in src, "EW_VIEWS 锚点没找到"
    src = src.replace(old, new, 1)

    # ★ 导航图标映射
    old2 = """        ${ewIco({ search: 'search', queue: 'download', library: 'books',
                 directory: 'compass', env: 'info' }[k] || 'dot', 15)}"""
    new2 = """        ${ewIco({ search: 'search', reverse: 'search', queue: 'download',
                 library: 'books',
                 directory: 'compass', env: 'info' }[k] || 'dot', 15)}"""
    assert old2 in src, "图标锚点没找到"
    src = src.replace(old2, new2, 1)
    JS.write_text(src, encoding="utf-8")
    print(f"== 导航已改 {JS.relative_to(ROOT)} ==")


if __name__ == "__main__":
    patch_js()
    patch_nav()
