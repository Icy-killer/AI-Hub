/* ============================================================================
   AI 工作台 · 统一交互动效（v5-motion.js）
   ----------------------------------------------------------------------------
   ★ 配套 v5-motion.css。职责：
     1. **自动接线**：给全站按钮加按下反馈（不用每个模块改）
     2. **涟漪**：点击处扩散
     3. **数字滚动**：数值变化时平滑过渡 + 高亮
     4. **进度条助手**：把任意进度元素变成 v5-bar（条纹跑动）
     5. **任务激活**：服务状态切换时的脉冲

   ★ 设计原则：
     - **零侵入**：不改变原有 DOM 结构，只加 class / 挂监听
     - **幂等**：重复调用不会重复绑定（用 dataset 标记）
     - **克制**：不做花哨动画；200~400ms ease-out
     - **可关闭**：prefers-reduced-motion 时全部跳过
   ============================================================================ */
(function (global) {
  'use strict';

  var REDUCED = false;
  try {
    REDUCED = global.matchMedia
      && global.matchMedia('(prefers-reduced-motion: reduce)').matches;
  } catch (e) { /* ignore */ }

  /* ── 工具 ────────────────────────────────────────────── */

  function qsa(sel, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(sel));
  }

  function qsaLive(sel, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(sel));
  }

  function isMotionOff(el) {
    return REDUCED || (el && el.dataset && el.dataset.noMotion === '1');
  }

  /* ── ① 按钮按下反馈 + 涟漪 ────────────────────────────── */

  /* ★ 涟漪：从点击点扩散 */
  function ripple(host, ev) {
    if (isMotionOff(host)) return;
    var rect = host.getBoundingClientRect();
    var size = Math.max(rect.width, rect.height);
    var span = document.createElement('span');
    span.className = 'v5-ripple';
    span.style.width = span.style.height = size + 'px';
    span.style.left = ((ev.clientX || rect.left + rect.width / 2) - rect.left - size / 2) + 'px';
    span.style.top = ((ev.clientY || rect.top + rect.height / 2) - rect.top - size / 2) + 'px';
    if (getComputedStyle(host).position === 'static') {
      host.style.position = 'relative';
      host.style.overflow = 'hidden';
    }
    host.appendChild(span);
    setTimeout(function () { span.remove(); }, 560);
  }

  /* ★ 给一个按钮加反馈 */
  function pressable(el) {
    if (!el || el.dataset.v5Press === '1') return el;
    el.dataset.v5Press = '1';
    el.classList.add('v5-press');
    el.addEventListener('pointerdown', function (ev) { ripple(el, ev); });
    return el;
  }

  /* ★ 自动给全站按钮加反馈（用委托，避免给每个元素打标记） */
  function autoPress(root) {
    var scope = root || document;
    var handler = function (ev) {
      var t = ev.target;
      while (t && t !== scope) {
        if (t.tagName === 'BUTTON' || (t.tagName === 'A' && t.getAttribute('href') !== '#')) {
          pressable(t);
          ripple(t, ev);
          return;
        }
        t = t.parentElement;
      }
    };
    scope.addEventListener('pointerdown', handler, true);
    return handler;
  }

  /* ── ② 数字滚动 ────────────────────────────────────────── */

  /* ★ 把元素的文本平滑滚到新值 */
  function countTo(el, to, opts) {
    opts = opts || {};
    var dur = opts.duration || 420;
    var fmt = opts.format || function (v) { return String(Math.round(v)); };
    if (!el) return;
    if (isMotionOff(el)) { el.textContent = fmt(to); return; }
    var from = el._v5From;
    if (from === undefined) from = 0;
    var start = performance.now();
    el.classList.remove('tick');
    void el.offsetWidth;           /* 强制重排，重启动画 */
    el.classList.add('tick');
    function step(now) {
      var p = Math.min(1, (now - start) / dur);
      var e = 1 - Math.pow(1 - p, 3);       /* 三次缓出 */
      var v = from + (to - from) * e;
      el.textContent = fmt(v);
      if (p < 1) requestAnimationFrame(step);
      else { el.textContent = fmt(to); el._v5From = to; }
    }
    requestAnimationFrame(step);
  }

  /* ★ 数字格式化助手 */
  function humanSize(bytes) {
    var b = Number(bytes) || 0;
    var u = ['B', 'KB', 'MB', 'GB', 'TB'];
    var i = 0;
    while (b >= 1024 && i < u.length - 1) { b /= 1024; i++; }
    return (i === 0 ? b.toFixed(0) : b.toFixed(b >= 100 ? 0 : 1)) + ' ' + u[i];
  }

  /* ── ③ 进度条 ──────────────────────────────────────────── */

  /* ★ 把任意「宽度百分比」的进度元素接上条纹跑动
     opts: {percent, busy, indeterminate, selector} */
  function progress(track, opts) {
    if (!track) return null;
    opts = opts || {};
    var fill = track.querySelector('.v5-bar-fill') || track.querySelector('i') || track.firstElementChild;
    if (!fill) {
      fill = document.createElement('i');
      fill.className = 'v5-bar-fill';
      track.appendChild(fill);
    }
    track.classList.add('v5-bar');
    if (opts.percent !== undefined && opts.percent !== null) {
      track.style.setProperty('--v5-pct', Math.max(0, Math.min(100, opts.percent)) + '%');
      fill.style.width = Math.max(0, Math.min(100, opts.percent)) + '%';
    }
    track.classList.toggle('busy', !!opts.busy);
    track.classList.toggle('indeterminate', !!opts.indeterminate);
    return track;
  }

  /* ★ 扫描类进度（不知道具体百分比时） */
  function indeterminate(track, on) {
    return progress(track, { indeterminate: on !== false });
  }

  /* ── ④ 任务激活脉冲 ────────────────────────────────────── */

  /* ★ 状态徽标变化时脉冲一下（视觉上「有反应」） */
  function activate(el) {
    if (!el) return;
    if (isMotionOff(el)) return;
    el.classList.remove('v5-activate');
    void el.offsetWidth;
    el.classList.add('v5-activate');
  }

  /* ★ 服务卡片：状态变化时整卡轻推一下 */
  function activateCard(el) {
    if (!el) return;
    if (isMotionOff(el)) return;
    el.style.transition = 'transform .3s cubic-bezier(.22,.68,.32,1)';
    el.style.transform = 'scale(.985)';
    setTimeout(function () { el.style.transform = ''; }, 220);
  }

  /* ── ⑤ 交错进场 ────────────────────────────────────────── */

  /* ★ 给一组元素加交错淡入（--i 变量） */
  function stagger(els, cls) {
    var list = Array.prototype.slice.call(els || []);
    list.forEach(function (el, i) {
      el.classList.add(cls || 'v5-rise');
      el.style.setProperty('--i', Math.min(i, 14));
    });
    return list;
  }

  /* ★ 容器内所有直接子元素交错进场 */
  function staggerChildren(root, sel, cls) {
    return stagger(qsa(sel || ':scope > *', root), cls);
  }

  /* ── ⑥ 观察器：状态一变就脉冲 ─────────────────────────── */

  /* ★ 监控元素的 class/text 变化 → 自动脉冲
     用法：V5Motion.watch(el, '.app-badge') */
  function watch(el, sel) {
    if (!el || !global.MutationObserver) return;
    var target = el.querySelector(sel) || el;
    var last = target.textContent + '|' + target.className;
    var mo = new MutationObserver(function () {
      var now = target.textContent + '|' + target.className;
      if (now !== last) { last = now; activate(target); }
    });
    mo.observe(target, { childList: true, subtree: true, characterData: true, attributes: true });
    return mo;
  }

  /* ── ⑦ 自动初始化 ──────────────────────────────────────── */

  function init(root) {
    var scope = root || document;
    qsaLive('button, .btn, a[href]:not([href="#"])', scope).forEach(pressable);
    return true;
  }

  global.V5Motion = {
    init: init,
    pressable: pressable,
    autoPress: autoPress,
    ripple: ripple,
    countTo: countTo,
    humanSize: humanSize,
    progress: progress,
    indeterminate: indeterminate,
    activate: activate,
    activateCard: activateCard,
    stagger: stagger,
    staggerChildren: staggerChildren,
    watch: watch,
    REDUCED: REDUCED,
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () { init(document); });
  } else {
    init(document);
  }
})(window);
