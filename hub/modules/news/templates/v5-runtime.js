/* ============================================================
   AI-Hub · 视觉系统 v5 · 背景运行时
   —— 模块只需：
      <link rel="stylesheet" href="/assets/v5-core.css">
      <div class="v5-backdrop"></div><div class="v5-grid"></div><div class="v5-vignette"></div>
      并调用 V5.init({ bg: '/assets/bg-xxx.jpg', accent: '#xxx', scrim: .42 })
   ============================================================ */
(function (global) {
  'use strict';

  const V5 = {
    cfg: {
      bg: '',
      accent: '',
      bg1: '',
      bg2: '',
      ink: '',
      /* ★ v6：蒙板从 .40 降到 .32 —— 大图要透出来 */
      scrim: 0.32,
      bright: 0.90,
      sat: 0.80,
      drift: true,
    },

    /** 初始化背景层 */
    init(opts) {
      Object.assign(this.cfg, opts || {});
      const c = this.cfg;

      // 背景层（没有则建）
      let bd = document.querySelector('.v5-backdrop');
      if (!bd) {
        bd = document.createElement('div');
        bd.className = 'v5-backdrop';
        document.body.insertBefore(bd, document.body.firstChild);
      }
      let grid = document.querySelector('.v5-grid');
      if (!grid) {
        grid = document.createElement('div');
        grid.className = 'v5-grid';
        bd.insertAdjacentElement('afterend', grid);
      }
      let vig = document.querySelector('.v5-vignette');
      if (!vig) {
        vig = document.createElement('div');
        vig.className = 'v5-vignette';
        grid.insertAdjacentElement('afterend', vig);
      }
      /* ★ v6：冷色光晕层 —— 暗色「高大上」的关键。
        纯黑底 + 灰玻璃 = 闷；这一层给背景加冷调体积感。 */
      let glow = document.querySelector('.v5-glow');
      if (!glow) {
        glow = document.createElement('div');
        glow.className = 'v5-glow';
        vig.insertAdjacentElement('afterend', glow);
      }

      if (c.bg) {
      document.body.classList.add('v5-on');
        bd.style.setProperty('--v5-bg', `url("${c.bg}")`);
        bd.style.backgroundImage = `url("${c.bg}")`;
        /* ★ 大图要「透」出来，但文字必须能读 —— 亮度/饱和度在这里定 */
        bd.style.setProperty('--v5-bright', String(c.bright != null ? c.bright : 0.90));
        bd.style.setProperty('--v5-sat', String(c.sat != null ? c.sat : 0.80));
        if (!c.drift) bd.style.setProperty('animation', 'none');
      }
      if (c.scrim != null) bd.style.setProperty('--v5-scrim', String(c.scrim));

      // 主题变量
      const root = document.documentElement.style;
      if (c.accent) {
        root.setProperty('--accent', c.accent);
        root.setProperty('--accent-hi', c.accentHi || c.accent);
        root.setProperty('--accent-lo', c.accentLo || c.accent);
        root.setProperty('--accent-soft', hexA(c.accent, .14));
        root.setProperty('--accent-glow', hexA(c.accent, .32));
      }
      if (c.bg1) root.setProperty('--bg-1', c.bg1);
      if (c.bg2) root.setProperty('--bg-2', c.bg2);
      if (c.ink)  root.setProperty('--ink', c.ink);

      // 背景图加载完再淡入，避免闪白
      if (c.bg) {
      document.body.classList.add('v5-on');
        const img = new Image();
        img.onload = () => bd.classList.add('v5-bg-ready');
        img.src = c.bg;
      }
      return this;
    },

    /** 逐个给元素加入场动画（带阶梯延迟） */
    stagger(selector, step = 45, max = 400) {
      const els = document.querySelectorAll(selector);
      els.forEach((el, i) => {
        el.classList.add('v5-rise');
        el.style.animationDelay = Math.min(i * step, max) + 'ms';
      });
      return this;
    },

    /** 卡片鼠标跟随光晕（拟物高光） */
    sheen(selector) {
      document.querySelectorAll(selector).forEach((el) => {
        el.addEventListener('pointermove', (e) => {
          const r = el.getBoundingClientRect();
          const x = e.clientX - r.left;
          const y = e.clientY - r.top;
          el.style.setProperty('--mx', x + 'px');
          el.style.setProperty('--my', y + 'px');
        });
      });
      return this;
    },

    /** 数字滚动 */
    count(el, to, dur = 900, fmt) {
      const from = 0;
      const t0 = performance.now();
      const step = (t) => {
        const p = Math.min(1, (t - t0) / dur);
        const e = 1 - Math.pow(1 - p, 3);
        const v = from + (to - from) * e;
        el.textContent = fmt ? fmt(v) : Math.round(v);
        if (p < 1) requestAnimationFrame(step);
      };
      requestAnimationFrame(step);
      return this;
    },

    /** 卡片指针光晕（需 CSS 里用 var(--mx)/var(--my)） */
    glow(selector, color) {
      document.querySelectorAll(selector).forEach((el) => {
        if (color) el.style.setProperty('--glow-c', color);
        el.addEventListener('pointermove', (e) => {
          const r = el.getBoundingClientRect();
          el.style.setProperty('--mx', (e.clientX - r.left) + 'px');
          el.style.setProperty('--my', (e.clientY - r.top) + 'px');
        });
      });
      return this;
    },
  };

  // ---- 工具 ----
  function hexA(hex, a) {
    const h = String(hex || '').replace('#', '');
    if (h.length !== 6) return `rgba(110,214,168,${a})`;
    const n = parseInt(h, 16);
    return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
  }

  global.V5 = V5;
})(window);
