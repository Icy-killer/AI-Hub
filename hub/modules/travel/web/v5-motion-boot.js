/* ============================================================================
   ★ 2026-12-05 统一动效层 · 列表进场接线（v5-motion-boot.js）
   ----------------------------------------------------------------------------
   ★ 为什么单独一个文件：
     v5-motion.js 是**共享层定稿**（按钮涟漪 / 进度条纹 / 状态脉冲 / 数字滚动），
     它的职责是「提供能力」，不替业务模块决定「哪些列表要交错进场」。
     → 这里放**接线**：把各模块的列表容器接上 V5Motion.stagger。
     ★ 全站只有这一份接线代码 —— **各模块不各写各的动画**。

   ★ 做法（按 class 命名规律识别，不逐个模块硬编码）：
     容器：class 名以 -list / -grid 结尾，或叫 grid / cards
     条目：容器 class 名以 -item / -card / -tile / -row 结尾，或叫 card / item / row
     → 一张纸（section.page，报纸）也当成一条

   ★ 零侵入：不改 DOM 结构、不改原有 class，只加 v5-rise + --i
   ★ 幂等：已经有 v5-rise 的跳过；同一个元素不会被加两次
   ============================================================================ */
(function (global) {
  'use strict';

  var M = global.V5Motion;
  if (!M) return;

  /* ★ 容器：class 名带 list / grid / cards / 展台 */
  var BOX_RE = /(^|[\s_-])([a-z0-9]*-)?(list|grid|cards|items|rows|entries|steps|panels?|tabs)([\s_-]|$)/i;
  /* ★ 条目：class 名带 item / card / tile / row / entry / lrow / igt-row / step */
  var ITEM_RE = /(^|[\s_-])([a-z0-9]*-)?(item|card|tile|row|entry|lrow|record|book|char|chapter|step)([\s_-]|$)/i;
  /* ★ 明确排除：这些是容器/工具条/表单区，不是「一条条目」 */
  var SKIP_RE = /(toolbar|header|head-|footer|foot-|nav|menu|form|filter|search|action|btn|button|tool|tabs?|pagination|pager|empty|loading|skeleton|status|meta|wrap|shell|panel-head|section-head)/i;

  function clsOf(el) {
    if (!el || el.nodeType !== 1) return '';
    return typeof el.className === 'string' ? el.className : '';
  }

  /* ★ 这个元素是不是一个「列表容器」 */
  function isBox(el) {
    var c = clsOf(el);
    if (!c) return false;
    if (SKIP_RE.test(c)) return false;
    if (!BOX_RE.test(c)) return false;
    /* ★ 容器得真的有直接子元素 */
    return el.children.length > 0;
  }

  /* ★ 这个元素是不是「一条条目」 */
  function looksLikeItem(el) {
    if (!el || el.nodeType !== 1) return false;
    var c = clsOf(el);
    if (!c) return false;
    /* ★ 报纸：一张纸就是一条 */
    if (el.tagName === 'SECTION' && /(^|\s)page(\s|$)/.test(c)) return true;
    if (SKIP_RE.test(c)) return false;
    if (!ITEM_RE.test(c)) return false;
    /* ★ 条目得有一定体量（避免给 1px 的装饰 div 加动画） */
    return el.children.length >= 1 || el.textContent.length > 8;
  }

  function directItems(box) {
    var out = [];
    for (var i = 0; i < box.children.length; i++) {
      var c = box.children[i];
      if (c.tagName === 'SCRIPT' || c.tagName === 'STYLE') continue;
      out.push(c);
    }
    return out;
  }

  function staggerBox(box) {
    var kids = directItems(box).filter(looksLikeItem);
    if (!kids.length) return;
    /* ★ 已经有 v5-rise 的跳过（幂等，不会重复触发） */
    var fresh = kids.filter(function (k) { return !k.classList.contains('v5-rise'); });
    if (!fresh.length) return;
    M.stagger(fresh, 'v5-rise');
  }

  function scan(root) {
    var scope = root || document;
    var all = scope.querySelectorAll('*');
    for (var i = 0; i < all.length; i++) {
      if (isBox(all[i])) staggerBox(all[i]);
    }
    /* ★ 报纸：一张张纸直接挂在 body 下 */
    var pages = document.querySelectorAll('body > section.page');
    if (pages.length) {
      var fresh = [];
      for (var k = 0; k < pages.length; k++) {
        if (!pages[k].classList.contains('v5-rise')) fresh.push(pages[k]);
      }
      if (fresh.length) M.stagger(fresh, 'v5-rise');
    }
  }

  function boot() {
    scan(document);
    /* ★ 监听后续渲染（列表是异步拉数据后填进去的） */
    if (!global.MutationObserver) return;
    var mo = new MutationObserver(function (muts) {
      for (var i = 0; i < muts.length; i++) {
        var m = muts[i];
        if (m.type !== 'childList' || !m.addedNodes.length) continue;
        for (var j = 0; j < m.addedNodes.length; j++) {
          var n = m.addedNodes[j];
          if (n.nodeType !== 1) continue;
          /* 新增的子树本身可能是条目，也可能是容器 */
          if (looksLikeItem(n)) {
            if (!n.classList.contains('v5-rise')) {
              n.classList.add('v5-rise');
              n.style.setProperty('--i', 0);
            }
          }
          scan(n);
        }
      }
    });
    mo.observe(document.body || document.documentElement,
              { childList: true, subtree: true });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})(window);
