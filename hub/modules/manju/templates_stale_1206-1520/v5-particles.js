/* ============================================================
   AI-Hub · v5 页面粒子背景（模块共用）
   ------------------------------------------------------------
   ★ 2026-12-07：用户要求「增加页面粒子效果，至少 7 种，
     通过粒子按钮设置，和主题这块一致」。

   设计原则（沿用工作台星尘的哲学）：**它是背景，不是主角。**
     - 极淡：不抢内容的注意力
     - 极轻：不拖慢页面（硬上限：桌面 120 / 移动 40）
     - 极稳：单 canvas 固定层，rAF + 时间增量，页面不可见即暂停

   ★ 硬性性能约束（用户验收标准）：
     1. 单个 <canvas>，position:fixed，pointer-events:none
     2. 尊重 prefers-reduced-motion —— 系统开了减弱动效 → **默认关闭**
     3. document.hidden → 停 rAF
     4. 粒子上限：桌面 ≤ 120，移动/低性能 ≤ 40
     5. requestAnimationFrame + 时间增量（**不用 setInterval**）
     6. 切到「关闭」→ 移除 canvas 与 rAF（不留残余）

   用法：
     <script src="/v5-particles.js"></script>
     → 自动读 localStorage['aihub-particles'] 初始化
   运行时 API：
     V5Particles.set('snow')   切换效果
     V5Particles.get()          当前效果
     V5Particles.off()          关闭并清理
   ============================================================ */
(function (global) {
  'use strict';

  const KEY = 'aihub-particles';

  /* ============================================================
     效果清单（8 种 + 关闭）
     —— key 用于 localStorage，icon 对应 v5-icons.js 的扁平图标
     ============================================================ */
  const EFFECTS = [
    { key: 'dust',   label: '飘尘',   icon: 'dust' },
    { key: 'network', label: '光点连线', icon: 'network' },
    { key: 'bubble', label: '气泡上浮', icon: 'bubble' },
    { key: 'star',   label: '星点闪烁', icon: 'star' },
    { key: 'rain',   label: '雨滴',   icon: 'rain' },
    { key: 'snow',   label: '雪花',   icon: 'snow' },
    { key: 'flow',   label: '流光',   icon: 'flow' },
    { key: 'firefly', label: '萤火虫', icon: 'firefly' },
  ];
  const KEYS = EFFECTS.map(function (e) { return e.key; });

  /* ============================================================
     性能预算
     ============================================================ */
  const MAX_DESKTOP = 120;
  const MAX_MOBILE = 40;
  const MAX_CONNECTIONS = 90;   // 连线效果下参与两两检测的粒子上限

  /* ============================================================
     运行时状态
     ============================================================ */
  let canvas = null;
  let ctx = null;
  let raf = null;
  let running = false;
  let last = 0;
  let W = 0, H = 0, DPR = 1;
  let particles = [];
  let mode = 'off';          // 当前效果 key（'off' = 关闭）
  let reduced = false;       // prefers-reduced-motion
  let isMobile = false;      // 移动 / 低性能
  let colorCache = null;     // 粒子颜色（跟随主题）
  let themeToken = -1;       // 主题变化检测

  /* ============================================================
     主题颜色 —— 亮色用深色粒子，暗色用亮色粒子
     —— ★ 粒子层在内容之下、背景之上，所以颜色必须**压得住**：
        不能用主强调色（深绿画在浅底上像灰尘），
        用中性墨色（深色主题用冷白，浅色主题用深灰蓝）。
     ============================================================ */
  function isDark() {
    const t = document.documentElement.getAttribute('data-theme');
    if (t === 'dark') return true;
    if (t === 'light') return false;
    return !!(global.matchMedia && global.matchMedia('(prefers-color-scheme: dark)').matches);
  }

  function palette() {
    const dark = isDark();
    return {
      dark: dark,
      rgb: dark ? [232, 240, 248] : [78, 92, 112],
      alpha: dark ? 0.55 : 0.42,
    };
  }

  function colors() {
    if (!colorCache) colorCache = palette();
    return colorCache;
  }

  function rgba(a) {
    const c = colors();
    return 'rgba(' + c.rgb[0] + ',' + c.rgb[1] + ',' + c.rgb[2] + ',' + a.toFixed(3) + ')';
  }

  /* ============================================================
     初始化环境判断
     ============================================================ */
  function detectEnv() {
    reduced = !!(global.matchMedia && global.matchMedia('(prefers-reduced-motion: reduce)').matches);
    const nav = global.navigator || {};
    isMobile = !!(nav.userAgent && /Android|iPhone|iPad|iPod|Mobile/i.test(nav.userAgent));
    // 低端设备（核数少）也压到低预算
    if (!isMobile && nav.hardwareConcurrency && nav.hardwareConcurrency <= 4) isMobile = true;
  }

  function budget() {
    return isMobile ? MAX_MOBILE : MAX_DESKTOP;
  }

  /* ============================================================
     工具
     ============================================================ */
  function rand(a, b) { return a + Math.random() * (b - a); }

  function ensureCanvas() {
    if (canvas && canvas.parentNode) return canvas;
    canvas = document.createElement('canvas');
    canvas.id = 'v5ParticleCanvas';
    canvas.setAttribute('data-v5-particles', '');
    canvas.style.cssText = [
      'position:fixed',
      'inset:0',
      'width:100%',
      'height:100%',
      'pointer-events:none',
      // ★ 在背景之上、内容之下：
      //   背景层（#backdrop / .v5-backdrop）z-index:0，
      //   内容层（#app）z-index:1 —— canvas 取 1 且在 body 末尾 → 叠在背景上、内容下
      'z-index:1',
      'display:block',
    ].join(';');
    (document.body || document.documentElement).appendChild(canvas);
    ctx = canvas.getContext('2d', { alpha: true });
    return canvas;
  }

  function resize() {
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    W = rect.width || global.innerWidth;
    H = rect.height || global.innerHeight;
    DPR = Math.min(global.devicePixelRatio || 1, 2);
    canvas.width = Math.max(1, Math.floor(W * DPR));
    canvas.height = Math.max(1, Math.floor(H * DPR));
    if (ctx) ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
    build();
  }

  /* ============================================================
     各效果的粒子工厂
     ============================================================ */
  function baseP() {
    return {
      x: rand(0, W),
      y: rand(0, H),
      vx: 0,
      vy: 0,
      r: rand(1, 2.4),
      a: rand(0.25, 0.7),
      ph: rand(0, Math.PI * 2),
      sp: rand(0.4, 1.2),
      rot: rand(0, Math.PI * 2),
      vr: rand(-0.01, 0.01),
    };
  }

  function makeDust() {
    const p = baseP();
    p.r = rand(0.7, 2.0);
    p.vy = rand(0.05, 0.28);
    p.vx = rand(-0.10, 0.10);
    p.a = rand(0.12, 0.42);
    return p;
  }

  function makeNetwork() {
    const p = baseP();
    p.r = rand(1.0, 2.2);
    p.vx = rand(-0.16, 0.16);
    p.vy = rand(-0.16, 0.16);
    p.a = rand(0.30, 0.70);
    return p;
  }

  function makeBubble() {
    const p = baseP();
    p.y = H + rand(10, H * 0.5);
    p.x = rand(0, W);
    p.r = rand(2.5, 8);
    p.vy = rand(-0.55, -0.22);
    p.vx = rand(-0.10, 0.10);
    p.a = rand(0.10, 0.26);
    return p;
  }

  function makeStar() {
    const p = baseP();
    p.r = rand(0.6, 1.7);
    p.a = rand(0.35, 0.9);
    p.sp = rand(0.008, 0.03);   // 闪烁速度
    return p;
  }

  function makeRain() {
    const p = baseP();
    p.r = rand(0.6, 1.3);
    p.len = rand(8, 22);
    p.vy = rand(4.5, 9.0);
    p.vx = rand(-1.6, -0.6);
    p.a = rand(0.18, 0.45);
    return p;
  }

  function makeSnow() {
    const p = baseP();
    p.y = rand(-H, H);
    p.r = rand(1.2, 3.2);
    p.vy = rand(0.28, 0.95);
    p.vx = rand(-0.22, 0.22);
    p.a = rand(0.28, 0.72);
    p.sway = rand(0.4, 1.4);
    return p;
  }

  function makeFlow() {
    const p = baseP();
    p.y = rand(0, H);
    p.x = rand(-W, W);
    p.r = rand(1.4, 3.4);
    p.vx = rand(0.8, 2.4);
    p.a = rand(0.12, 0.34);
    p.w = rand(30, 140);   // 光带长度
    return p;
  }

  function makeFirefly() {
    const p = baseP();
    p.r = rand(1.2, 2.6);
    p.a = rand(0.3, 0.8);
    p.sp = rand(0.01, 0.035);
    p.vx = rand(-0.35, 0.35);
    p.vy = rand(-0.35, 0.35);
    p.turn = rand(0, Math.PI * 2);
    return p;
  }

  const MAKERS = {
    dust: makeDust, network: makeNetwork, bubble: makeBubble, star: makeStar,
    rain: makeRain, snow: makeSnow, flow: makeFlow, firefly: makeFirefly,
  };

  /* 每种效果的默认粒子数（再被硬上限裁剪） */
  const COUNTS = {
    dust: 90, network: 60, bubble: 34, star: 110,
    rain: 110, snow: 80, flow: 26, firefly: 40,
  };

  function build() {
    const maker = MAKERS[mode];
    if (!maker) { particles = []; return; }
    const want = Math.min(COUNTS[mode] || 60, budget());
    particles = [];
    for (let i = 0; i < want; i++) particles.push(maker());
  }

  /* ============================================================
     每帧更新
     ============================================================ */
  function step(dt) {
    const s = dt / 16.667;   // 归一到 60fps 步长
    if (mode === 'network') {
      for (let i = 0; i < particles.length; i++) {
        const p = particles[i];
        p.x += p.vx * s; p.y += p.vy * s;
        if (p.x < 0) p.x = W; else if (p.x > W) p.x = 0;
        if (p.y < 0) p.y = H; else if (p.y > H) p.y = 0;
      }
      return;
    }
    if (mode === 'dust') {
      for (let i = 0; i < particles.length; i++) {
        const p = particles[i];
        p.x += (p.vx + Math.sin(p.ph) * 0.06) * s;
        p.y += p.vy * s;
        p.ph += 0.008 * s;
        if (p.y > H + 4) { p.y = -4; p.x = rand(0, W); }
        if (p.x < -4) p.x = W + 4; else if (p.x > W + 4) p.x = -4;
      }
      return;
    }
    if (mode === 'bubble') {
      for (let i = 0; i < particles.length; i++) {
        const p = particles[i];
        p.x += (p.vx + Math.sin(p.ph) * 0.25) * s;
        p.y += p.vy * s;
        p.ph += 0.02 * s;
        if (p.y + p.r < 0) { p.y = H + p.r + rand(0, 40); p.x = rand(0, W); p.r = rand(2.5, 8); }
        if (p.x < -10) p.x = W + 10; else if (p.x > W + 10) p.x = -10;
      }
      return;
    }
    if (mode === 'star') {
      for (let i = 0; i < particles.length; i++) {
        const p = particles[i];
        p.ph += p.sp * s;
        p.x += 0.05 * s; p.y += 0.03 * s;
        if (p.x > W) p.x = 0; if (p.y > H) p.y = 0;
      }
      return;
    }
    if (mode === 'rain') {
      for (let i = 0; i < particles.length; i++) {
        const p = particles[i];
        p.x += p.vx * s; p.y += p.vy * s;
        if (p.y > H + p.len) { p.y = -p.len - rand(0, 60); p.x = rand(0, W); }
        if (p.x < -20) p.x = W + 20;
      }
      return;
    }
    if (mode === 'snow') {
      for (let i = 0; i < particles.length; i++) {
        const p = particles[i];
        p.ph += 0.012 * s;
        p.x += (p.vx + Math.sin(p.ph) * p.sway) * s;
        p.y += p.vy * s;
        p.rot += p.vr * s;
        if (p.y > H + 6) { p.y = -6; p.x = rand(0, W); }
        if (p.x < -6) p.x = W + 6; else if (p.x > W + 6) p.x = -6;
      }
      return;
    }
    if (mode === 'flow') {
      for (let i = 0; i < particles.length; i++) {
        const p = particles[i];
        p.x += p.vx * s;
        if (p.x - p.w > W) { p.x = -p.w - rand(0, 120); p.y = rand(0, H); }
      }
      return;
    }
    if (mode === 'firefly') {
      for (let i = 0; i < particles.length; i++) {
        const p = particles[i];
        p.turn += (Math.random() - 0.5) * 0.05 * s;
        p.vx += Math.cos(p.turn) * 0.012 * s;
        p.vy += Math.sin(p.turn) * 0.012 * s;
        p.vx = Math.max(-0.5, Math.min(0.5, p.vx));
        p.vy = Math.max(-0.5, Math.min(0.5, p.vy));
        p.x += p.vx * s; p.y += p.vy * s;
        p.ph += p.sp * s;
        if (p.x < 0) { p.x = 0; p.vx = Math.abs(p.vx); }
        if (p.x > W) { p.x = W; p.vx = -Math.abs(p.vx); }
        if (p.y < 0) { p.y = 0; p.vy = Math.abs(p.vy); }
        if (p.y > H) { p.y = H; p.vy = -Math.abs(p.vy); }
      }
      return;
    }
  }

  /* ============================================================
     每帧绘制
     ============================================================ */
  function draw() {
    if (!ctx) return;
    ctx.clearRect(0, 0, W, H);
    if (!particles.length) return;
    const c = colors();

    if (mode === 'network') {
      // 光点连线：距离近才连线（经典 network）
      const list = particles;
      const maxD = 108;
      const maxD2 = maxD * maxD;
      const n = Math.min(list.length, MAX_CONNECTIONS);
      ctx.lineWidth = 1;
      for (let i = 0; i < n; i++) {
        const a = list[i];
        for (let j = i + 1; j < n; j++) {
          const b = list[j];
          const dx = a.x - b.x, dy = a.y - b.y;
          const d2 = dx * dx + dy * dy;
          if (d2 > maxD2) continue;
          const alpha = (1 - Math.sqrt(d2) / maxD) * 0.30;
          if (alpha <= 0.01) continue;
          ctx.strokeStyle = rgba(alpha);
          ctx.beginPath();
          ctx.moveTo(a.x, a.y);
          ctx.lineTo(b.x, b.y);
          ctx.stroke();
        }
      }
      for (let i = 0; i < list.length; i++) {
        const p = list[i];
        ctx.fillStyle = rgba(p.a * 0.85);
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
        ctx.fill();
      }
      return;
    }

    if (mode === 'rain') {
      ctx.lineWidth = 1;
      for (let i = 0; i < particles.length; i++) {
        const p = particles[i];
        ctx.strokeStyle = rgba(p.a);
        ctx.beginPath();
        ctx.moveTo(p.x, p.y);
        ctx.lineTo(p.x - p.vx * (p.len / 10), p.y - p.len);
        ctx.stroke();
      }
      return;
    }

    if (mode === 'flow') {
      // 流光：横向光带（渐变允许 —— 装饰层）
      for (let i = 0; i < particles.length; i++) {
        const p = particles[i];
        const g = ctx.createLinearGradient(p.x - p.w, p.y, p.x + p.r, p.y);
        g.addColorStop(0, rgba(0));
        g.addColorStop(0.72, rgba(p.a));
        g.addColorStop(1, rgba(p.a * 0.15));
        ctx.strokeStyle = g;
        ctx.lineWidth = p.r * 0.8;
        ctx.lineCap = 'round';
        ctx.beginPath();
        ctx.moveTo(p.x - p.w, p.y);
        ctx.lineTo(p.x, p.y);
        ctx.stroke();
      }
      ctx.lineCap = 'butt';
      return;
    }

    if (mode === 'snow') {
      // 六角雪花
      for (let i = 0; i < particles.length; i++) {
        const p = particles[i];
        ctx.save();
        ctx.translate(p.x, p.y);
        ctx.rotate(p.rot);
        ctx.strokeStyle = rgba(p.a);
        ctx.lineWidth = 1;
        ctx.beginPath();
        for (let k = 0; k < 3; k++) {
          const ang = (k * Math.PI) / 3;
          ctx.moveTo(-Math.cos(ang) * p.r, -Math.sin(ang) * p.r);
          ctx.lineTo(Math.cos(ang) * p.r, Math.sin(ang) * p.r);
        }
        ctx.stroke();
        ctx.restore();
      }
      return;
    }

    if (mode === 'bubble') {
      // 气泡：空心圆 + 高光
      for (let i = 0; i < particles.length; i++) {
        const p = particles[i];
        ctx.strokeStyle = rgba(p.a * 1.5);
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
        ctx.stroke();
        ctx.fillStyle = rgba(p.a * 0.28);
        ctx.beginPath();
        ctx.arc(p.x - p.r * 0.32, p.y - p.r * 0.32, Math.max(0.5, p.r * 0.16), 0, Math.PI * 2);
        ctx.fill();
      }
      return;
    }

    if (mode === 'star') {
      // 星点闪烁：呼吸 + 偶发亮斑
      for (let i = 0; i < particles.length; i++) {
        const p = particles[i];
        const breath = 0.45 + 0.55 * (0.5 + 0.5 * Math.sin(p.ph));
        const a = p.a * breath;
        if (a <= 0.01) continue;
        ctx.fillStyle = rgba(a);
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
        ctx.fill();
        if (breath > 0.93) {
          const g = ctx.createRadialGradient(p.x, p.y, 0, p.x, p.y, p.r * 6);
          g.addColorStop(0, rgba(a * 0.5));
          g.addColorStop(1, rgba(0));
          ctx.fillStyle = g;
          ctx.beginPath();
          ctx.arc(p.x, p.y, p.r * 6, 0, Math.PI * 2);
          ctx.fill();
        }
      }
      return;
    }

    if (mode === 'firefly') {
      // 萤火虫：游走 + 明暗呼吸 + 柔光
      for (let i = 0; i < particles.length; i++) {
        const p = particles[i];
        const breath = 0.35 + 0.65 * (0.5 + 0.5 * Math.sin(p.ph));
        const a = p.a * breath;
        if (a <= 0.01) continue;
        const g = ctx.createRadialGradient(p.x, p.y, 0, p.x, p.y, p.r * 5);
        g.addColorStop(0, rgba(a * 0.85));
        g.addColorStop(1, rgba(0));
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.r * 5, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = rgba(a);
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
        ctx.fill();
      }
      return;
    }

    // 飘尘（默认兜底）
    for (let i = 0; i < particles.length; i++) {
      const p = particles[i];
      const breath = 0.6 + 0.4 * (0.5 + 0.5 * Math.sin(p.ph));
      const a = p.a * breath;
      if (a <= 0.01) continue;
      ctx.fillStyle = rgba(a);
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
      ctx.fill();
    }
    void c;
  }

  /* ============================================================
     rAF 主循环（★ 用时间增量，不用 setInterval）
     ============================================================ */
  function loop(ts) {
    if (!running) { raf = null; return; }
    const dt = Math.min(48, ts - last || 16);
    last = ts;
    step(dt);
    draw();
    raf = requestAnimationFrame(loop);
  }

  function start() {
    if (raf) return;
    if (mode === 'off') return;
    running = true;
    last = performance.now();
    raf = requestAnimationFrame(loop);
  }

  /* ★ 关闭：必须移除 canvas 与 rAF —— 不留残余 */
  function teardown() {
    running = false;
    if (raf) { cancelAnimationFrame(raf); raf = null; }
    particles = [];
    if (canvas) {
      if (ctx) { try { ctx.clearRect(0, 0, W, H); } catch (e) { /* 忽略 */ } }
      if (canvas.parentNode) canvas.parentNode.removeChild(canvas);
      canvas = null;
      ctx = null;
    }
  }

  /* ============================================================
     对外 API
     ============================================================ */
  function readStored() {
    try {
      const v = localStorage.getItem(KEY);
      if (v === 'off' || v === null || v === undefined || v === '') return 'off';
      return KEYS.indexOf(v) >= 0 ? v : 'off';
    } catch (e) { return 'off'; }
  }

  function apply(key, persist) {
    const next = (key === 'off' || !key) ? 'off' : (KEYS.indexOf(key) >= 0 ? key : 'off');
    mode = next;
    if (persist !== false) {
      try { localStorage.setItem(KEY, next); } catch (e) { /* 无痕 */ }
    }
    colorCache = null;              // 换效果时重算颜色
    if (next === 'off') {
      teardown();
    } else {
      ensureCanvas();
      resize();
      start();
    }
    document.dispatchEvent(new CustomEvent('particlechange', { detail: { mode: next } }));
    return next;
  }

  const V5Particles = {
    KEY: KEY,
    EFFECTS: EFFECTS,
    KEYS: KEYS,
    get mode() { return mode; },
    get count() { return particles.length; },
    get max() { return budget(); },
    get reducedMotion() { return reduced; },
    set: apply,
    off: function () { return apply('off'); },
    /** 供测试/调试 */
    _particles: function () { return particles; },
  };

  /* ============================================================
     事件接线
     ============================================================ */
  document.addEventListener('DOMContentLoaded', function () {
    detectEnv();
    /* ★ prefers-reduced-motion → **默认关闭粒子**（硬性要求）。
       用户若在面板里手动选了效果，仍然尊重他的选择。 */
    let initial = readStored();
    if (reduced && !hasExplicitChoice()) initial = 'off';
    apply(initial, false);
  });

  function hasExplicitChoice() {
    try { return localStorage.getItem(KEY) !== null; } catch (e) { return false; }
  }

  document.addEventListener('themechange', function () {
    colorCache = null;
    if (mode !== 'off' && canvas) { resize(); }
  });

  document.addEventListener('atmoschange', function () {
    colorCache = null;
  });

  global.addEventListener('resize', function () {
    if (mode !== 'off' && canvas) resize();
  }, { passive: true });

  /* ★ 页面不可见 → 停 rAF；回来 → 恢复 */
  document.addEventListener('visibilitychange', function () {
    if (document.hidden) {
      if (raf) { cancelAnimationFrame(raf); raf = null; }
      running = false;
    } else if (mode !== 'off') {
      running = true;
      last = performance.now();
      if (!raf) raf = requestAnimationFrame(loop);
    }
  });

  global.V5Particles = V5Particles;
})(window);
