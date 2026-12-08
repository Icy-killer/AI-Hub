/* ============================================================
   贾虎 AI 工作台 · 深层星尘
   ------------------------------------------------------------
   设计原则：**它是背景，不是主角。**

   - 极慢：节点几乎静止，只靠极轻微的漂移产生「活着」的感觉
   - 极淡：默认只有微弱的呼吸，鼠标不动就几乎看不见
   - 极远：视觉层次沉在所有内容之下
   - 偶有惊喜：随机有一颗「信号星」亮起并向外扩散一圈涟漪

   用户不该「注意到」它，只该感觉到界面「有生命」。
   ============================================================ */

(function () {
  'use strict';

  const canvas = document.getElementById('particleCanvas');
  if (!canvas) return;

  const ctx = canvas.getContext('2d', { alpha: true });
  if (!ctx) return;

  let W = 0, H = 0, DPR = 1;
  let stars = [];
  let ripples = [];
  let raf = null;
  let running = true;
  let last = 0;
  let idleTime = 0;      // 鼠标静止时长
  let energy = 0;        // 0=静默 1=活跃（鼠标附近）

  // ---- 主题色 ----
  // ★ 粒子用**中性**颜色，不用主强调色。
  // 深绿画在浅色背景上会变成「灰绿麻点」，像灰尘不像星星。
  // 星尘的质感来自明度层次，不来自色相。
  function inkRGB() {
    const dark = document.documentElement.dataset.theme === 'dark'
      || (!document.documentElement.dataset.theme
          && window.matchMedia('(prefers-color-scheme: dark)').matches);
    return dark ? [225, 235, 250] : [86, 102, 128];
  }

  // 兼容旧调用
  function accentRGB() { return inkRGB(); }

  // ---- 星 ----
  function makeStar(x, y, depth) {
    // depth: 0 最远（最小最暗） → 2 最近
    return {
      x, y,
      dx: (Math.random() - 0.5) * 0.012,   // 极慢漂移
      dy: (Math.random() - 0.5) * 0.012,
      r: [0.7, 1.0, 1.5][depth] + Math.random() * 0.4,
      depth,
      phase: Math.random() * Math.PI * 2,
      speed: 0.002 + Math.random() * 0.004,  // 呼吸周期很慢
      twinkle: 0,                          // 偶发闪烁强度
    };
  }

  function build() {
    const rect = canvas.getBoundingClientRect();
    DPR = Math.min(window.devicePixelRatio || 1, 2);
    W = rect.width;
    H = rect.height;
    canvas.width = Math.floor(W * DPR);
    canvas.height = Math.floor(H * DPR);
    ctx.setTransform(DPR, 0, 0, DPR, 0, 0);

    stars = [];
    // 稀疏：总共 34 颗，铺在更大范围里
    for (let i = 0; i < 34; i++) {
      const depth = i < 14 ? 0 : (i < 26 ? 1 : 2);
      stars.push(makeStar(
        Math.random() * W,
        Math.random() * H,
        depth
      ));
    }
  }

  // 信号星：一颗亮起来，然后扩散一圈涟漪
  function spawnSignal() {
    const s = stars[Math.floor(Math.random() * stars.length)];
    if (!s) return;
    s.twinkle = 1;
    ripples.push({ x: s.x, y: s.y, t: 0, r: 0 });
  }

  function step(dt) {
    // 漂移（极慢）
    for (const s of stars) {
      s.x += s.dx * dt;
      s.y += s.dy * dt;
      if (s.x < -10) s.x = W + 10;
      if (s.x > W + 10) s.x = -10;
      if (s.y < -10) s.y = H + 10;
      if (s.y > H + 10) s.y = -10;

      // 呼吸（周期约 6-10 秒）
      s.phase += s.speed * dt;
      if (s.twinkle > 0) s.twinkle = Math.max(0, s.twinkle - 0.006 * dt);
    }

    // 涟漪扩散（很慢）
    for (let i = ripples.length - 1; i >= 0; i--) {
      const rp = ripples[i];
      rp.t += 0.0022 * dt;
      rp.r = rp.t * 62;
      if (rp.t >= 1) ripples.splice(i, 1);
    }
  }

  function draw() {
    const [r, g, b] = accentRGB();
    ctx.clearRect(0, 0, W, H);

    // 基础透明度：鼠标不动时几乎隐去，动起来才略微显现
    const base = 0.16 + energy * 0.34;

    // 涟漪（最淡，只是一圈几乎看不见的光）
    for (const rp of ripples) {
      const a = (1 - rp.t) * 0.16 * (0.4 + energy * 0.6);
      if (a <= 0.002) continue;
      ctx.strokeStyle = `rgba(${r},${g},${b},${a.toFixed(3)})`;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.arc(rp.x, rp.y, rp.r, 0, Math.PI * 2);
      ctx.stroke();
    }

    // 星
    for (const s of stars) {
      // 呼吸
      const breath = 0.5 + 0.5 * Math.sin(s.phase);
      // 深度衰减
      const depthK = [0.35, 0.62, 1.0][s.depth];
      // 闪烁叠加
      const tw = s.twinkle * 0.85;

      const alpha = Math.min(0.92, (base * depthK) * (0.35 + breath * 0.5) + tw * 0.5);
      if (alpha <= 0.004) continue;

      const rad = s.r * (1 + tw * 1.5 + breath * 0.08);

      // 柔和光晕（不用硬边圆点）
      const grad = ctx.createRadialGradient(s.x, s.y, 0, s.x, s.y, rad * 7);
      grad.addColorStop(0, `rgba(${r},${g},${b},${(alpha * 0.5).toFixed(3)})`);
      grad.addColorStop(1, `rgba(${r},${g},${b},0)`);
      ctx.fillStyle = grad;
      ctx.beginPath();
      ctx.arc(s.x, s.y, rad * 7, 0, Math.PI * 2);
      ctx.fill();

      // 星点本体
      ctx.fillStyle = `rgba(${r},${g},${b},${alpha.toFixed(3)})`;
      ctx.beginPath();
      ctx.arc(s.x, s.y, rad, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  function loop(ts) {
    if (!running) { raf = null; return; }
    const dt = Math.min(48, ts - last || 16);
    last = ts;

    // 鼠标不动 → energy 归零，粒子隐去
    idleTime += dt;
    const target = idleTime < 2600 ? 1 : 0;
    energy += (target - energy) * 0.012 * dt;

    step(dt);

    // 偶尔一颗信号星（很稀疏）
    if (Math.random() < 0.00035 * dt) spawnSignal();

    draw();
    raf = requestAnimationFrame(loop);
  }

  function start() {
    if (raf) return;
    running = true;
    last = performance.now();
    raf = requestAnimationFrame(loop);
  }

  function stop() {
    running = false;
    if (raf) { cancelAnimationFrame(raf); raf = null; }
  }

  // ---- 初始化 ----
  build();
  start();

  window.addEventListener('resize', () => { build(); if (!raf) start(); });

  document.addEventListener('themechange', () => { build(); });

  // 鼠标活动 → 粒子稍微活一点
  const wake = () => { idleTime = 0; };
  window.addEventListener('mousemove', wake, { passive: true });
  window.addEventListener('mousedown', wake, { passive: true });
  window.addEventListener('wheel', wake, { passive: true });
  window.addEventListener('touchstart', wake, { passive: true });

  document.addEventListener('visibilitychange', () => {
    if (document.hidden) stop();
    else { idleTime = 0; start(); }
  });

  window.__aihubParticles = {
    start, stop, build,
    get stars() { return stars; },
    set energy(v) { energy = v; },
  };
})();
