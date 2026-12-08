/* ============================================================
   AI-Hub · v5 外观统一层（模块共用）
   ------------------------------------------------------------
   ★ 2026-12-07：用户要求「主题配色全部统一」。
     原来散落着三套入口：
       - data-v5-theme-btn  切换明暗（auto/dark/light 三态）
       - data-v5-atmos-btn  切换氛围（std/warm/cool/neon）
       - 各模块自己的按钮（位置都不一样）
     → 统一成**一个「外观」按钮组**，三个并排小图标按钮：
       [☾/☀ 白天/黑暗]  [🎨 彩色板·配色]  [✦ 粒子]
     位置一致、样式一致、行为一致。

   ★ 主题改**二态**：
       light（白天）→ 按钮显示**太阳**
       dark （黑暗）→ 按钮显示**月亮**
     ★ 取消 auto 态：读 localStorage 时把 'auto' 归一化成 'light' 并**回写**。

   ★ 配色档位（氛围）统一为 4 档：标准 / 暖调 / 冷调 / 霓虹
     —— 同一档在所有模块观感一致（模块专属覆盖已从 v5-themes.css 清除）。

   ★ 粒子键：localStorage['aihub-particles']（新增）

   用法：
     <script src="/v5-icons.js"></script>     ← 必须在前
     <script src="/v5-theme.js"></script>
     <button data-v5-appearance></button>      ← 一个占位按钮，脚本自动展开成组
     或让脚本自己插：
       V5Theme.mountAppearance('#topbarRight')
   ============================================================ */
(function (global) {
  'use strict';

  /* ============================================================
     1. 主题（明暗）—— 二态
     ============================================================ */
  const KEY = 'aihub-theme';
  const MODES = ['light', 'dark'];
  const LABEL = { light: '白天模式', dark: '黑暗模式' };
  /* ★ light → 太阳（用户原话：「用月亮、太阳表示黑暗模式、白天模式」）
     ★ 图标语义 = 「点击后会切到哪个模式」还是「当前是哪个模式」？
       用户原话是「用月亮、太阳表示黑暗模式、白天模式」——
       即**月亮代表黑暗、太阳代表白天**。所以按钮显示**当前模式**的图标：
       当前白天 → 显示太阳；当前黑暗 → 显示月亮。 */
  const ICON = { light: 'sun', dark: 'moon' };

  function normalize(raw) {
    if (raw === 'dark') return 'dark';
    /* ★ 'auto' 与一切非法值都归一化成 'light'（并回写） */
    return 'light';
  }

  function current() {
    try {
      const t = localStorage.getItem(KEY);
      if (t === 'dark' || t === 'light') return t;
    } catch (e) { /* 无痕 */ }
    /* HTML 上写死的 data-theme 优先（模块页 / 工作台） */
    const attr = document.documentElement.getAttribute('data-theme');
    if (attr === 'dark' || attr === 'light') return attr;
    return 'light';
  }

  /* ★ 把 localStorage 里的 'auto' 归一化并回写（向后兼容） */
  function normalizeStored() {
    try {
      const t = localStorage.getItem(KEY);
      if (t === 'light' || t === 'dark') return;
      const html = document.documentElement.getAttribute('data-theme');
      const target = (html === 'dark' || html === 'light') ? html : 'light';
      localStorage.setItem(KEY, target);
    } catch (e) { /* 无痕 */ }
  }

  function isLocked() {
    return document.documentElement.getAttribute('data-locked-theme') === '1';
  }

  function apply(mode, silent) {
    const html = document.documentElement;
    const next = normalize(mode);
    if (isLocked()) {
      syncButtons(html.getAttribute('data-theme') || 'dark');
      return;
    }
    html.setAttribute('data-theme', next);
    try { localStorage.setItem(KEY, next); } catch (e) { /* 无痕模式 */ }
    document.dispatchEvent(new CustomEvent('themechange', { detail: { mode: next } }));
    syncButtons(next);
    /* ★ 工作台有自己的 setTheme（背景大图压暗 + 向 iframe 广播舞台模式）。
       绕开它 → 背景图不跟主题变、iframe 收不到 stage-plain。
       → 检测到宿主提供了 setTheme 就交给它处理。 */
    if (typeof global.setTheme === 'function' && global.setTheme !== apply.__hostSetTheme) {
      try { global.setTheme(next, true); } catch (e) { /* 兜底 */ }
    }
    if (!silent) tip('外观：' + LABEL[next]);
  }

  function cycle() {
    apply(current() === 'dark' ? 'light' : 'dark');
  }

  function syncButtons(mode) {
    document.querySelectorAll('[data-v5-theme-btn]').forEach(function (b) {
      b.innerHTML = (typeof global.iconSvg === 'function')
        ? global.iconSvg(ICON[mode] || ICON.light, 15)
        : '';
      b.setAttribute('title', LABEL[mode] + '（点击切换）');
      b.setAttribute('aria-label', '切换白天/黑暗模式');
    });
  }

  /* ============================================================
     2. 配色（氛围）—— 4 档，全站一致
     ============================================================ */
  const AKEY = 'aihub-atmos';
  const ATMOS = ['std', 'warm', 'cool', 'neon'];
  const ALABEL = { std: '标准', warm: '暖调', cool: '冷调', neon: '霓虹' };
  const AICON = { std: 'palette', warm: 'palette', cool: 'palette', neon: 'palette' };

  function currentAtmos() {
    try {
      const a = localStorage.getItem(AKEY);
      return ATMOS.indexOf(a) >= 0 ? a : 'std';
    } catch (e) { return 'std'; }
  }

  function applyAtmos(mode, silent) {
    const next = ATMOS.indexOf(mode) >= 0 ? mode : 'std';
    const html = document.documentElement;
    if (next === 'std') html.removeAttribute('data-atmos');
    else html.setAttribute('data-atmos', next);
    try { localStorage.setItem(AKEY, next); } catch (e) { /* 无痕 */ }
    document.dispatchEvent(new CustomEvent('atmoschange', { detail: { mode: next } }));
    syncAtmosButtons(next);
    if (!silent) tip('配色：' + ALABEL[next]);
  }

  function cycleAtmos() {
    applyAtmos(ATMOS[(ATMOS.indexOf(currentAtmos()) + 1) % ATMOS.length]);
  }

  function syncAtmosButtons(mode) {
    document.querySelectorAll('[data-v5-atmos-btn]').forEach(function (b) {
      b.innerHTML = (typeof global.iconSvg === 'function')
        ? global.iconSvg(AICON[mode] || AICON.std, 15)
        : '';
      b.setAttribute('title', '配色：' + ALABEL[mode] + '（点击切换）');
      b.setAttribute('aria-label', '切换配色方案');
    });
  }

  /* ============================================================
     3. 粒子 —— 按钮 + 弹出面板
     ============================================================ */
  const PKEY = 'aihub-particles';
  const PEFFECTS = [
    { key: 'off',      label: '关闭',   icon: 'particlesoff' },
    { key: 'dust',     label: '飘尘',   icon: 'dust' },
    { key: 'network',  label: '光点连线', icon: 'network' },
    { key: 'bubble',   label: '气泡上浮', icon: 'bubble' },
    { key: 'star',     label: '星点闪烁', icon: 'star' },
    { key: 'rain',     label: '雨滴',   icon: 'rain' },
    { key: 'snow',     label: '雪花',   icon: 'snow' },
    { key: 'flow',     label: '流光',   icon: 'flow' },
    { key: 'firefly',  label: '萤火虫', icon: 'firefly' },
  ];

  function currentParticle() {
    try {
      const v = localStorage.getItem(PKEY);
      if (!v) return 'off';
      const hit = PEFFECTS.filter(function (e) { return e.key === v; })[0];
      return hit ? v : 'off';
    } catch (e) { return 'off'; }
  }

  function applyParticle(key, silent) {
    const next = (PEFFECTS.filter(function (e) { return e.key === key; })[0]) ? key : 'off';
    try { localStorage.setItem(PKEY, next); } catch (e) { /* 无痕 */ }
    if (global.V5Particles && typeof global.V5Particles.set === 'function') {
      global.V5Particles.set(next);
    }
    syncParticleButtons(next);
    document.dispatchEvent(new CustomEvent('particlechange', { detail: { mode: next } }));
    if (!silent) {
      const hit = PEFFECTS.filter(function (e) { return e.key === next; })[0];
      tip('粒子：' + (hit ? hit.label : '关闭'));
    }
    return next;
  }

  function syncParticleButtons(mode) {
    document.querySelectorAll('[data-v5-particle-btn]').forEach(function (b) {
      const on = mode && mode !== 'off';
      b.innerHTML = (typeof global.iconSvg === 'function')
        ? global.iconSvg(on ? 'sparkle' : 'particlesoff', 15)
        : '';
      /* ★ 关闭态做灰化（不用第二个图标也可以，但双保险） */
      b.classList.toggle('is-off', !on);
      b.setAttribute('title', '粒子效果（点击选择）');
      b.setAttribute('aria-label', '选择页面粒子效果');
      b.setAttribute('aria-haspopup', 'true');
      b.setAttribute('aria-expanded', 'false');
    });
  }

  /* ---- 粒子选择面板 ---- */
  let panelEl = null;

  function closePanel() {
    if (panelEl && panelEl.parentNode) panelEl.parentNode.removeChild(panelEl);
    panelEl = null;
    document.querySelectorAll('[data-v5-particle-btn]').forEach(function (b) {
      b.setAttribute('aria-expanded', 'false');
    });
  }

  function openPanel(anchor) {
    if (panelEl) { closePanel(); return; }
    const p = document.createElement('div');
    p.className = 'v5-particle-panel';
    p.setAttribute('data-v5-particle-panel', '');

    const title = document.createElement('div');
    title.className = 'v5-particle-panel-title';
    title.textContent = '粒子效果';
    p.appendChild(title);

    const list = document.createElement('div');
    list.className = 'v5-particle-list';
    const cur = currentParticle();
    PEFFECTS.forEach(function (e) {
      const item = document.createElement('button');
      item.type = 'button';
      item.className = 'v5-particle-item' + (e.key === cur ? ' on' : '');
      item.setAttribute('data-particle-key', e.key);
      const ico = document.createElement('span');
      ico.className = 'v5-particle-item-ico';
      ico.innerHTML = (typeof global.iconSvg === 'function') ? global.iconSvg(e.icon, 15) : '';
      const tx = document.createElement('span');
      tx.className = 'v5-particle-item-label';
      tx.textContent = e.label;
      item.appendChild(ico);
      item.appendChild(tx);
      item.addEventListener('click', function () {
        applyParticle(e.key);
        closePanel();
      });
      list.appendChild(item);
    });
    p.appendChild(list);
    document.body.appendChild(p);

    /* 定位到按钮附近 */
    if (anchor && typeof anchor.getBoundingClientRect === 'function') {
      const r = anchor.getBoundingClientRect();
      const pw = 190, ph = p.offsetHeight || 320;
      let left = r.right - pw;
      let top = r.bottom + 8;
      if (top + ph > global.innerHeight - 8) top = Math.max(8, r.top - ph - 8);
      if (left < 8) left = 8;
      if (left + pw > global.innerWidth - 8) left = global.innerWidth - pw - 8;
      p.style.left = left + 'px';
      p.style.top = top + 'px';
    }
    panelEl = p;

    document.querySelectorAll('[data-v5-particle-btn]').forEach(function (b) {
      b.setAttribute('aria-expanded', 'true');
    });

    /* 延迟绑定，避免触发本次点击 */
    setTimeout(function () {
      document.addEventListener('click', onDocClick, true);
      document.addEventListener('keydown', onKey);
    }, 0);
  }

  function onDocClick(ev) {
    if (!panelEl) return;
    if (panelEl.contains(ev.target)) return;
    if (ev.target && ev.target.closest && ev.target.closest('[data-v5-particle-btn]')) return;
    closePanel();
  }

  function onKey(ev) {
    if (ev.key === 'Escape') closePanel();
  }

  /* ============================================================
     提示条（统一用一个，避免三处重复代码）
     ============================================================ */
  function tip(text) {
    const t = document.createElement('div');
    t.textContent = text;
    t.setAttribute('data-v5-theme-tip', '');
    Object.assign(t.style, {
      position: 'fixed', right: '18px', bottom: '18px', zIndex: 9999,
      padding: '8px 14px', borderRadius: '10px', fontSize: '12.5px',
      background: 'var(--ui-surface-solid, #222)',
      color: 'var(--ui-text, #fff)',
      border: '1px solid var(--ui-line-2, rgba(255,255,255,.15))',
      boxShadow: 'none',
      pointerEvents: 'none', opacity: '0',
      transition: 'opacity .22s ease',
    });
    document.body.appendChild(t);
    requestAnimationFrame(function () { t.style.opacity = '1'; });
    setTimeout(function () {
      t.style.opacity = '0';
      setTimeout(function () { t.remove(); }, 260);
    }, 1100);
  }

  /* ============================================================
     4. 统一的「外观」按钮组
     —— 三个并排小图标按钮，位置一致、样式一致
     ============================================================ */
  function buildGroup(anchor) {
    const group = document.createElement('div');
    group.className = 'v5-appearance';
    group.setAttribute('data-v5-appearance-group', '');

    const bTheme = document.createElement('button');
    bTheme.type = 'button';
    bTheme.className = 'v5-theme-btn';
    bTheme.setAttribute('data-v5-theme-btn', '');
    bTheme.setAttribute('data-v5-appearance-item', 'theme');

    const bAtmos = document.createElement('button');
    bAtmos.type = 'button';
    bAtmos.className = 'v5-theme-btn';
    bAtmos.setAttribute('data-v5-atmos-btn', '');
    bAtmos.setAttribute('data-v5-appearance-item', 'atmos');

    const bPart = document.createElement('button');
    bPart.type = 'button';
    bPart.className = 'v5-theme-btn';
    bPart.setAttribute('data-v5-particle-btn', '');
    bPart.setAttribute('data-v5-appearance-item', 'particle');

    group.appendChild(bTheme);
    group.appendChild(bAtmos);
    group.appendChild(bPart);
    anchor.appendChild(group);

    bindButton(bTheme, function () { cycle(); });
    bindButton(bAtmos, function () { cycleAtmos(); });
    bindButton(bPart, function (ev) {
      ev.stopPropagation();
      openPanel(bPart);
    });

    syncButtons(current());
    syncAtmosButtons(currentAtmos());
    syncParticleButtons(currentParticle());
    return group;
  }

  function bindButton(btn, fn) {
    if (btn.__v5Bound) return;
    btn.__v5Bound = true;
    btn.addEventListener('click', fn);
  }

  /* ============================================================
     导出
     ============================================================ */
  const V5Theme = {
    KEY: KEY,
    AKEY: AKEY,
    PKEY: PKEY,
    MODES: MODES,
    ATMOS: ATMOS,
    PARTICLES: PEFFECTS,
    get mode() { return current(); },
    set: apply,
    cycle: cycle,
    get atmos() { return currentAtmos(); },
    setAtmos: applyAtmos,
    cycleAtmos: cycleAtmos,
    get particle() { return currentParticle(); },
    setParticle: applyParticle,
    /* ---- 舞台模式（工作台 iframe 内） ---- */
    setStagePlain: function (on) {
      const html = document.documentElement;
      if (on) html.classList.add('stage-plain');
      else html.classList.remove('stage-plain');
      document.dispatchEvent(new CustomEvent('stagechange', { detail: { plain: !!on } }));
    },
    isStagePlain: function () {
      return document.documentElement.classList.contains('stage-plain');
    },
    /** 挂一组「外观」按钮到容器（推荐做法） */
    mountAppearance: function (target) {
      let host = null;
      if (target) host = (typeof target === 'string') ? document.querySelector(target) : target;
      if (!host) host = document.querySelector('.top, header, .topbar, #topbar, .topbar-actions, .top-r');
      if (!host) return null;
      return buildGroup(host);
    },
    /** 兼容旧调用：只挂一个主题按钮 */
    mount: function (target) {
      let host = null;
      if (target) host = (typeof target === 'string') ? document.querySelector(target) : target;
      if (!host) host = document.querySelector('.top, header, .topbar, #topbar');
      if (!host) return null;
      const btn = document.createElement('button');
      btn.className = 'icon-btn v5-theme-btn';
      btn.setAttribute('data-v5-theme-btn', '');
      btn.setAttribute('type', 'button');
      bindButton(btn, function () { cycle(); });
      host.appendChild(btn);
      syncButtons(current());
      return btn;
    },
    /** 兼容旧调用：只挂一个配色按钮 */
    mountAtmos: function (target) {
      let host = null;
      if (target) host = (typeof target === 'string') ? document.querySelector(target) : target;
      if (!host) host = document.querySelector('.top, header, .topbar, #topbar, .top-r');
      if (!host) return null;
      const btn = document.createElement('button');
      btn.className = 'v5-theme-btn';
      btn.setAttribute('data-v5-atmos-btn', '');
      btn.setAttribute('type', 'button');
      bindButton(btn, function () { cycleAtmos(); });
      host.appendChild(btn);
      syncAtmosButtons(currentAtmos());
      return btn;
    },
    sync: function () {
      syncButtons(current());
      syncAtmosButtons(currentAtmos());
      syncParticleButtons(currentParticle());
    },
  };

  /* ============================================================
     自动接管
     ============================================================ */
  document.addEventListener('DOMContentLoaded', function () {
    normalizeStored();
    detectEnvForParticles();
    apply(current(), true);
    applyAtmos(currentAtmos(), true);
    applyParticle(currentParticle(), true);

    /* 接管已有的散落按钮（老模块 HTML 里就是单按钮） */
    document.querySelectorAll('[data-v5-theme-btn]').forEach(function (b) {
      bindButton(b, function () { cycle(); });
    });
    document.querySelectorAll('[data-v5-atmos-btn]').forEach(function (b) {
      bindButton(b, function () { cycleAtmos(); });
    });
    document.querySelectorAll('[data-v5-particle-btn]').forEach(function (b) {
      bindButton(b, function (ev) {
        ev.stopPropagation();
        openPanel(b);
      });
    });

    /* ★ 统一入口：把散落的按钮收进一个「外观」组。
       —— 只有当页面里存在 data-v5-appearance 占位时才展开，
          免得在没有顶栏的页面里乱插。 */
    const placeholders = document.querySelectorAll('[data-v5-appearance]');
    placeholders.forEach(function (ph) {
      const host = ph.parentNode || document.body;
      const group = buildGroup(host);
      group.setAttribute('data-v5-appearance-slot', ph.getAttribute('data-v5-appearance') || '');
      if (ph.parentNode) ph.parentNode.removeChild(ph);
    });
  });

  function detectEnvForParticles() {
    /* 粒子引擎自己会检测；这里只做兜底：如果粒子脚本没加载，就清掉开关。
       （避免「按钮显示已开启但没有 canvas」） */
    setTimeout(function () {
      if (!global.V5Particles) {
        const cur = currentParticle();
        if (cur && cur !== 'off') applyParticle('off', true);
      }
    }, 300);
  }

  /* ============================================================
     主题变化监听 —— 任何路径改了 data-theme 都要重新同步按钮图标
     —— 场景：宿主 app.js 的 setTheme()、别的模块脚本、
        用户在控制台直接改属性 → 按钮图标不能停在旧状态。
     ============================================================ */
  document.addEventListener('themechange', function (e) {
    const mode = (e && e.detail && e.detail.mode)
      || document.documentElement.getAttribute('data-theme')
      || 'light';
    syncButtons(mode === 'dark' ? 'dark' : 'light');
  });

  /* ---- 舞台模式消息 ---- */
  global.addEventListener('message', function (e) {
    let msg = e.data;
    if (typeof msg === 'string') {
      try { msg = JSON.parse(msg); } catch (err) { return; }
    }
    if (!msg || msg.type !== 'aihub:stage') return;
    V5Theme.setStagePlain(!!msg.plain);
  });

  global.V5Theme = V5Theme;
})(window);
