/* ================================================================
   ★ 2026-12-04 登录中心（设置页 · 新页签）
   ---------------------------------------------------------------
   需求：设置页加「登录中心」—— 点某个网站 → 弹二维码 → 扫码 → 保存 cookie。

   ★ 设计约束（用户审美，硬要求）：
     · 纯扁平 + 素白 —— 无拟物、无光晕、无渐变、无重投影、无毛玻璃
     · 文字色一律用**文字版令牌**（--ui-text / --ui-text-2 / --ui-text-3 /
       --ui-accent-text / --ui-ok-text / --ui-warn-text / --ui-err-text）
     · **零 emoji** —— 一律 iconSvg(key, size, cls)（v5-icons.js）
     · 明暗双主题都要好看
     · ★ 二维码在深色主题下也要能扫 → **不给它加滤镜/圆角/阴影**

   ★ 后端契约（hub 8900，已实测）：
     GET    /api/credentials         → {ok,credentials,sites,env_file,env_exists}
     GET    /api/credentials/sites   → {ok,sites}
     POST   /api/credentials/cookie  {site,cookie} → {ok,site,length}
     DELETE /api/credentials/{kind}/{name} → {ok,removed}
     POST   /api/credentials/clear   {kind:"cookie"|"api"|"all"} → {ok,removed,count,...}
     POST   /api/login/start          {site} → {ok,qr,session_id,site,site_name}
     GET    /api/login/status?session_id= → {ok,status,message,...}
     POST   /api/login/cancel         {session_id} → {ok,message}

   ★★ 关键行为：
     · POST /api/login/start 要 10~20 秒才返回（起 headless Chrome 找二维码）
       → 必须**先显示加载态**，不能干等
     · 拿到 qr 后**立刻开始轮询** status（间隔 2 秒）
     · status: waiting → 显示「等待扫码…（已 N 秒）」
     · status: done   → 提示成功 + 刷新列表
     · status: failed → **原样显示** message（可能是「站点返回的是游客态」）
     · status: expired→ 提示重新扫码
   ================================================================ */

/* ---------------- 状态 ---------------- */

const LoginState = {
  data: null,            /* {credentials, sites, env_file, env_exists} */
  loading: false,
  error: '',
  session: null,         /* {sid, site, siteName, qr, status, message, startedAt} */
  pollTimer: null,
  tickTimer: null,        /* ★ 秒数计数器（1 秒一次，独立于轮询） */
  dialog: null,          /* 当前弹层 DOM */
  busySite: '',          /* 正在扫码的站点 key（用于按钮禁用） */
};

/* ---------------- 小工具 ---------------- */

function lgEsc(s) { return esc(s); }

/** 凭据计数：模型 API 密钥 / 网站登录态 */
function lgCounts(credentials) {
  const list = credentials || [];
  const api = list.filter(c => c.kind === 'api');
  const cookie = list.filter(c => c.kind === 'cookie');
  return {
    apiTotal: api.length,
    apiReady: api.filter(c => c.has_value).length,
    cookieTotal: cookie.length,
    cookieReady: cookie.filter(c => c.has_value).length,
    siteReady: (LoginState.data?.sites || []).filter(s => s.logged_in).length,
    siteTotal: (LoginState.data?.sites || []).length,
  };
}

/* ---------------- 渲染 ---------------- */

/**
 * 渲染「登录中心」页签的全部内容。
 * @param {string} tab 当前设置页签（用于判断是否需要首次拉数据）
 */
function renderLoginCenter(tab) {
  /* ★ 首次进入这个页签时拉一次数据（不每次 render 都拉，避免轮询时反复请求） */
  if (tab === 'login' && !LoginState.data && !LoginState.loading) {
    loadCredentials();
  }

  const D = LoginState.data;
  const c = lgCounts(D?.credentials);

  let html = `<div class="lc-root">

  <div class="section" style="margin-top:0">
    <span class="section-icon">${iconSvg('shield', 15)}</span>
    <span class="section-title">登录中心</span>
    <span class="section-desc">扫码登录各网站，把登录态存起来给全站服务共用</span>
  </div>

  <!-- ★ 顶部说明 -->
  <div class="card lc-intro">
    <div class="lc-intro-main">
      ${iconSvg('database', 16)}
      <span>这里的登录态会存在 <code class="mono">data/.env</code>，和模型 API 密钥放在一起，全站服务共用。</span>
    </div>
    <div class="lc-env">
      <span class="lc-env-label">凭据文件</span>
      <code class="mono" id="lcEnvPath">${lgEsc(D?.env_file || '读取中…')}</code>
      ${D ? `<span class="lc-env-state ${D.env_exists ? 'on' : 'off'}">${D.env_exists ? '已创建' : '尚未创建'}</span>` : ''}
    </div>
  </div>

  <!-- ★ 凭据总览 -->
  <div class="lc-stats">
    <div class="lc-stat">
      <div class="lc-stat-num">${c.apiReady}<span class="lc-stat-den">/${c.apiTotal}</span></div>
      <div class="lc-stat-label">模型 API 密钥（已配置 / 总数）</div>
    </div>
    <div class="lc-stat">
      <div class="lc-stat-num">${c.siteReady}<span class="lc-stat-den">/${c.siteTotal}</span></div>
      <div class="lc-stat-label">网站登录态（已登录 / 总数）</div>
    </div>
    <div class="lc-stat">
      <div class="lc-stat-num">${c.cookieReady}<span class="lc-stat-den">/${c.cookieTotal}</span></div>
      <div class="lc-stat-label">凭据文件里的登录态条目</div>
    </div>
  </div>

  <!-- ★ 网站登录态列表 -->
  <div class="section">
    <span class="section-icon">${iconSvg('grid4', 15)}</span>
    <span class="section-title">网站登录态</span>
    <span class="section-desc">点「扫码登录」弹二维码；扫不了就用「手动粘贴」</span>
  </div>`;

  if (LoginState.loading && !D) {
    html += `<div class="card"><div class="empty"><span class="loading"></span></div></div>`;
  } else if (LoginState.error && !D) {
    html += `<div class="card"><div class="lc-error">${iconSvg('warning', 15)}<span>${lgEsc(LoginState.error)}</span></div></div>`;
  } else {
    html += `<div class="lc-sites">`;
    for (const s of (D?.sites || [])) {
      html += renderLoginSiteCard(s);
    }
    html += `</div>`;
  }

  /* ★ 一键清除区 */
  html += `
  <div class="section">
    <span class="section-icon">${iconSvg('trash', 15)}</span>
    <span class="section-title">一键清除</span>
    <span class="section-desc">默认只清网站登录态，模型 API 密钥要单独清</span>
  </div>
  <div class="card lc-danger-zone">
    <div class="lc-danger-row">
      <div class="lc-danger-main">
        <div class="lc-danger-title">清除全部网站登录态</div>
        <div class="lc-danger-desc">把 ${c.siteTotal} 个网站的登录 cookie 全部删掉，需要重新扫码。模型 API 密钥不受影响。</div>
      </div>
      <button class="btn warn" data-act="lg-clear-cookie" ${c.siteReady ? '' : 'disabled'}>清除全部登录态</button>
    </div>
    <div class="lc-danger-sep"></div>
    <div class="lc-danger-row">
      <div class="lc-danger-main">
        <div class="lc-danger-title lc-danger-title-warn">也清除模型 API 密钥</div>
        <div class="lc-danger-desc">危险操作：删掉后所有需要付费的模型调用都会失效，必须重新填密钥。点下去会再确认一次。</div>
      </div>
      <button class="btn danger" data-act="lg-clear-api" ${c.apiReady ? '' : 'disabled'}>清除模型密钥</button>
    </div>
  </div>

  <!-- ★ 模型 API 密钥区（只读展示 + 清除） -->
  <div class="section">
    <span class="section-icon">${iconSvg('key', 15)}</span>
    <span class="section-title">模型 API 密钥</span>
    <span class="section-desc">这里只显示名字和状态，不显示明文</span>
  </div>
  <div class="card">
    ${lgRenderApiKeys(D?.credentials || [])}
  </div>

  </div>`;

  return html;
}

/** 单个站点卡片 */
function renderLoginSiteCard(s) {
  const on = !!s.logged_in;
  const busy = LoginState.busySite === s.key;
  return `<div class="lc-site ${on ? 'on' : 'off'}" data-site="${lgEsc(s.key)}">
    <div class="lc-site-main">
      <div class="lc-site-head">
        <span class="lc-site-name">${lgEsc(s.name)}</span>
        <span class="lc-badge ${on ? 'ok' : 'off'}">${on ? '已登录' : '未登录'}</span>
        ${on ? `<span class="lc-site-len">cookie ${s.cookie_length} 字符</span>` : ''}
      </div>
      <div class="lc-site-note">${lgEsc(s.note || '')}</div>
      <div class="lc-site-hint">
        <span class="lc-hint-k">需要的字段</span>
        <code class="mono">${lgEsc(s.cookie_hint || '—')}</code>
      </div>
    </div>
    <div class="lc-site-acts">
      <button class="btn sm primary" data-act="lg-scan" data-site="${lgEsc(s.key)}" ${busy ? 'disabled' : ''}>
        ${iconSvg('camera', 13)}<span>${busy ? '启动中…' : '扫码登录'}</span>
      </button>
      <button class="btn sm" data-act="lg-manual" data-site="${lgEsc(s.key)}">手动粘贴</button>
      ${on ? `<button class="btn sm danger" data-act="lg-clear-one" data-site="${lgEsc(s.key)}">清除</button>` : ''}
    </div>
  </div>`;
}

/** 模型 API 密钥列表（★ 只有名字和「已配置」，绝不显示明文） */
function lgRenderApiKeys(credentials) {
  const apis = credentials.filter(c => c.kind === 'api');
  if (!apis.length) {
    return `<div class="lc-empty">${iconSvg('info', 14)}<span>还没有配置任何模型 API 密钥。</span></div>`;
  }
  let html = '';
  for (const a of apis) {
    html += `<div class="lc-key-row">
      <div class="lc-key-main">
        <span class="lc-key-name">${lgEsc(a.label || a.name)}</span>
        <code class="mono lc-key-var">${lgEsc(a.key)}</code>
      </div>
      <span class="lc-badge ${a.has_value ? 'ok' : 'off'}">${a.has_value ? '已配置' : '未配置'}</span>
      <button class="btn xs danger" data-act="lg-clear-api-one" data-name="${lgEsc(a.name)}" ${a.has_value ? '' : 'disabled'}>清除</button>
    </div>`;
  }
  return html;
}

/* ---------------- 数据加载 ---------------- */

async function loadCredentials() {
  LoginState.loading = true;
  LoginState.error = '';
  try {
    const d = await api('/api/credentials');
    LoginState.data = d;
  } catch (e) {
    LoginState.error = '读取凭据失败：' + (e.message || e);
  } finally {
    LoginState.loading = false;
    render();
  }
}

/* ---------------- 弹层 ---------------- */

/** 通用弹层（纯扁平，不带毛玻璃/重投影） */
function lgDialog(title, sub, bodyHtml, footHtml) {
  lgCloseDialog();
  const dlg = document.createElement('div');
  dlg.id = 'lgDialog';
  dlg.className = 'lc-dlg-mask';
  dlg.innerHTML = `
    <div class="lc-dlg" role="dialog" aria-modal="true" aria-label="${lgEsc(title)}">
      <div class="lc-dlg-head">
        <div class="lc-dlg-title">${lgEsc(title)}</div>
        ${sub ? `<div class="lc-dlg-sub">${lgEsc(sub)}</div>` : ''}
      </div>
      <div class="lc-dlg-body">${bodyHtml}</div>
      <div class="lc-dlg-foot">${footHtml || ''}</div>
    </div>`;
  document.body.appendChild(dlg);
  LoginState.dialog = dlg;
  /* 点遮罩空白处关闭（但点弹层本体不关） */
  dlg.addEventListener('click', ev => {
    if (ev.target === dlg) lgCloseDialog();
  });
  return dlg;
}

function lgCloseDialog() {
  if (LoginState.dialog) {
    LoginState.dialog.remove();
    LoginState.dialog = null;
  }
}

/* ---------------- 二维码校验 ---------------- */

/**
 * ★ 前端校验一张图是不是「真二维码」。
 *
 * 为什么要前端做：后端 site_login.py 的 _find_qr() 有个兜底分支
 * 「页面上任意较大的 data:image」—— 那个兜底**可能抓到横幅/logo**，
 * 实测同一站点有时返回 160x160 的真码、有时返回 237x128 的图。
 * 后端不在本次可改范围内 → 前端自己把关，抓到假的就重试。
 *
 * 判定（纯像素，不依赖解码库）：
 *   1. 尺寸必须是**正方形**且不小于 80px —— 二维码是正方形
 *   2. 暗像素占比在 0.15~0.60 —— 真二维码典型 ~0.35
 *   3. 静区：最外一圈必须是白色（QR 规范要求 4 模块静区）
 *
 * @returns {{valid: boolean, reason: string, w: number, h: number, ratio: number}}
 */
async function lgValidateQr(dataUrl) {
  try {
    const img = await lgLoadImage(dataUrl);
    const w = img.naturalWidth || img.width;
    const h = img.naturalHeight || img.height;
    if (!w || !h) return { valid: false, reason: '图片读不出来', w, h, ratio: 0 };
    if (w !== h) {
      return { valid: false, reason: `拿到的不是二维码（图是 ${w}×${h}，二维码是正方形）`, w, h, ratio: 0 };
    }
    if (w < 80) {
      return { valid: false, reason: `二维码太小了（${w}px）`, w, h, ratio: 0 };
    }
    /* 画到 canvas 上取像素 */
    const cv = document.createElement('canvas');
    cv.width = w;
    cv.height = h;
    const ctx = cv.getContext('2d', { willReadFrequently: true });
    if (!ctx) return { valid: false, reason: '浏览器不支持像素检查', w, h, ratio: 0 };
    ctx.drawImage(img, 0, 0);
    let data;
    try {
      data = ctx.getImageData(0, 0, w, h).data;
    } catch (e) {
      /* canvas 被污染（跨域）——data URL 不会，但还是兜一下 */
      return { valid: false, reason: '读不到像素', w, h, ratio: 0 };
    }
    let dark = 0;
    for (let i = 0; i < data.length; i += 4) {
      /* 用亮度判断黑白（比单通道稳） */
      const lum = 0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2];
      if (lum < 128) dark++;
    }
    const ratio = dark / (w * h);
    if (!(ratio > 0.15 && ratio < 0.60)) {
      return { valid: false, reason: `黑白比例不对（${ratio.toFixed(2)}），不是二维码`, w, h, ratio };
    }
    /* 静区：最外一圈必须是白 */
    const at = (x, y) => {
      const i = (y * w + x) * 4;
      const lum = 0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2];
      return lum < 128;
    };
    let edgeDark = false;
    for (let x = 0; x < w; x++) {
      if (at(x, 0) || at(x, h - 1)) { edgeDark = true; break; }
    }
    if (!edgeDark) {
      for (let y = 0; y < h; y++) {
        if (at(0, y) || at(w - 1, y)) { edgeDark = true; break; }
      }
    }
    if (edgeDark) {
      return { valid: false, reason: '二维码缺少白边（静区）', w, h, ratio };
    }
    return { valid: true, reason: '', w, h, ratio };
  } catch (e) {
    return { valid: false, reason: '二维码校验失败：' + (e?.message || e), w: 0, h: 0, ratio: 0 };
  }
}

/** 把 data URL 读成 Image 对象 */
function lgLoadImage(src) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error('图片解码失败'));
    img.src = src;
  });
}

/** 更新加载态的文案（重试时用） */
function lgSetLoadingText(title, sub) {
  const box = LoginState.dialog?.querySelector('#lcQrLoading');
  if (!box) return;
  const t = box.querySelector('.lc-qr-loading-t');
  const s = box.querySelector('.lc-qr-loading-s');
  if (t) t.textContent = title;
  if (s && sub) s.textContent = sub;
}

/* ---------------- 扫码登录 ---------------- */

/**
 * 点「扫码登录」。
 * ★ 后端要 10~20 秒才返回 → 先弹一个「正在打开浏览器…」的加载态弹层，
 *   拿到二维码后再把它替换成二维码视图，并开始轮询。
 */
async function lgStartScan(siteKey) {
  const sites = LoginState.data?.sites || [];
  const site = sites.find(s => s.key === siteKey);
  if (!site) { toast('找不到这个网站', 'err'); return; }

  lgStopPolling();
  LoginState.busySite = siteKey;
  LoginState.session = null;

  /* ★ 加载态 —— 立刻显示，不干等 */
  const dlg = lgDialog(`登录 ${site.name}`, site.note, `
    <div class="lc-qr-loading" id="lcQrLoading">
      <div class="lc-spinner"></div>
      <div class="lc-qr-loading-t">正在打开浏览器…</div>
      <div class="lc-qr-loading-s">要拉起一个无头浏览器去找登录二维码，大约 10~20 秒</div>
    </div>
    <div class="lc-qr-stage" id="lcQrStage" hidden></div>
  `, `<button class="btn" data-act="lg-scan-cancel">取消</button>`);

  dlg.querySelector('[data-act="lg-scan-cancel"]').onclick = () => lgCancelScan();

  try {
    /* ★ 后端找二维码的逻辑有时会**抓错元素**（拿到登录页上的横幅/logo，
     *   表现为一张非正方形的图）—— 实测同一个站点有时返回 160x160 的真码，
     *   有时返回 237x128 的图。
     *   → 前端**校验一次**是不是真二维码；不是就重试（最多 3 次）。
     */
    let r = null;
    let lastErr = '';
    for (let attempt = 1; attempt <= 3; attempt++) {
      if (attempt > 1) {
        lgSetLoadingText('拿到的不是二维码，换一次…', `第 ${attempt} 次尝试`);
      }
      const resp = await api('/api/login/start', { method: 'POST', body: { site: siteKey } });
      /* ★ 后端可能返回 ok:false（业务失败），api() 只在 HTTP 非 2xx 时抛错 */
      if (!resp || !resp.ok || !resp.qr) {
        throw new Error(resp?.message || resp?.detail || '没拿到二维码');
      }
      const check = await lgValidateQr(resp.qr);
      if (check.valid) { r = resp; break; }
      lastErr = check.reason;
      /* 这次拿到的不是二维码 → 把这次会话取消掉，别在后台留着 */
      try {
        await api('/api/login/cancel', { method: 'POST', body: { session_id: resp.session_id } });
      } catch (e) { /* 忽略 */ }
    }
    if (!r) throw new Error(lastErr || '没拿到可用的二维码');

    LoginState.session = {
      sid: r.session_id,
      site: siteKey,
      siteName: r.site_name || site.name,
      qr: r.qr,
      status: 'waiting',
      message: '',
      startedAt: Date.now(),
    };
    lgShowQr();
    lgStartPolling();
  } catch (e) {
    LoginState.busySite = '';
    const box = dlg.querySelector('#lcQrLoading');
    if (box) {
      box.innerHTML = `<div class="lc-error">${iconSvg('warning', 15)}<span>${lgEsc(e.message || String(e))}</span></div>`;
    }
    const foot = dlg.querySelector('.lc-dlg-foot');
    if (foot) {
      foot.innerHTML = `<button class="btn" data-act="lg-manual" data-site="${lgEsc(siteKey)}">改用手动粘贴</button>
                        <button class="btn" data-act="lg-scan-cancel">关闭</button>`;
      bindDialogActs(foot);
    }
    render();
    return;
  }
  LoginState.busySite = '';
  render();
}

/** 把加载态换成二维码视图 */
function lgShowQr() {
  const S = LoginState.session;
  const dlg = LoginState.dialog;
  if (!S || !dlg) return;
  const loading = dlg.querySelector('#lcQrLoading');
  const stage = dlg.querySelector('#lcQrStage');
  if (loading) loading.remove();
  if (!stage) return;
  stage.hidden = false;
  stage.innerHTML = `
    <div class="lc-qr-box">
      <img class="lc-qr-img" id="lcQrImg" src="${lgEsc(S.qr)}" alt="${lgEsc(S.siteName)}登录二维码">
    </div>
    <div class="lc-qr-status" id="lcQrStatus">
      <span class="lc-qr-dot"></span>
      <span id="lcQrStatusText">等待扫码…（已 0 秒）</span>
    </div>
    <div class="lc-qr-tip">用手机上的对应 App 扫这个码，并在手机端确认授权</div>`;
  lgTickSeconds();
}

/**
 * ★ 秒数计数器 —— **每秒自己走一格**，不等轮询（轮询是 2 秒一次）。
 *   否则用户看到的秒数是「一跳一跳」的，而且首次轮询前是空的。
 */
function lgTickSeconds() {
  lgStopTicker();
  LoginState.tickTimer = setInterval(() => {
    const S = LoginState.session;
    if (!S || S.status !== 'waiting') { lgStopTicker(); return; }
    const el = LoginState.dialog?.querySelector('#lcQrStatusText');
    if (!el) { lgStopTicker(); return; }
    const secs = Math.max(0, Math.floor((Date.now() - S.startedAt) / 1000));
    el.textContent = `等待扫码…（已 ${secs} 秒）`;
  }, 1000);
}

function lgStopTicker() {
  if (LoginState.tickTimer) {
    clearInterval(LoginState.tickTimer);
    LoginState.tickTimer = null;
  }
}

/** 开始轮询（间隔 2 秒） */
function lgStartPolling() {
  lgStopPolling();
  LoginState.pollTimer = setInterval(lgPollOnce, 2000);
}

function lgStopPolling() {
  lgStopTicker();
  if (LoginState.pollTimer) {
    clearInterval(LoginState.pollTimer);
    LoginState.pollTimer = null;
  }
}

/** 轮询一次 */
async function lgPollOnce() {
  const S = LoginState.session;
  if (!S || !S.sid) { lgStopPolling(); return; }
  try {
    const r = await api('/api/login/status?session_id=' + encodeURIComponent(S.sid));
    const status = r?.status || 'waiting';
    S.status = status;
    S.message = r?.message || '';

    /* waiting → 显示「等待扫码…（已 N 秒）」
     * ★ 注意：后端的 waiting 也可能带着**重要提示**，比如
     *   「还没真正登录（站点返回的是游客态）—— 请在手机端扫码并确认授权」。
     *   → 那就不该用秒数把它盖掉，要**原样显示**。
     */
    if (status === 'waiting') {
      const msg = (r?.message || '').trim();
      const isPlainWait = !msg || msg.startsWith('等待扫码');
      if (isPlainWait) {
        const secs = Math.max(0, Math.floor((Date.now() - S.startedAt) / 1000));
        lgSetQrStatus(`等待扫码…（已 ${secs} 秒）`, 'wait');
      } else {
        /* 重要提示 → 原样显示，停止秒数跳动 */
        lgStopTicker();
        lgSetQrStatus(msg, 'err');
      }
      return;
    }
    if (status === 'done') {
      lgStopPolling();
      lgSetQrStatus(r?.message || '登录成功，已保存登录态', 'ok');
      const stage = LoginState.dialog?.querySelector('#lcQrStage');
      if (stage) {
        stage.innerHTML = `
          <div class="lc-qr-done">
            ${iconSvg('checkcircle', 34)}
            <div class="lc-qr-done-t">${lgEsc(r?.message || '登录成功')}</div>
            <div class="lc-qr-done-s">登录态已存进 data/.env，全站服务都能用了</div>
          </div>`;
      }
      lgSwapDialogFoot([`<button class="btn primary" data-act="lg-scan-done">完成</button>`]);
      await loadCredentials();
      return;
    }
    if (status === 'failed') {
      lgStopPolling();
      /* ★ message 原样显示（可能是「站点返回的是游客态」这种） */
      lgSetQrStatus(r?.message || '登录失败', 'err');
      return;
    }
    if (status === 'expired') {
      lgStopPolling();
      lgSetQrStatus(r?.message || '二维码已过期，请重新点一次扫码登录', 'err');
      return;
    }
  } catch (e) {
    /* 单次轮询失败不致命，继续轮询（会话可能还在） */
    lgSetQrStatus('连接有点不稳，正在重试…', 'wait');
  }
}

/** 更新弹层里的状态文字 */
function lgSetQrStatus(text, kind) {
  const el = LoginState.dialog?.querySelector('#lcQrStatusText');
  const box = LoginState.dialog?.querySelector('#lcQrStatus');
  if (el) el.textContent = text;
  if (box) box.className = 'lc-qr-status ' + (kind || 'wait');
}

/** 替换弹层底部按钮 */
function lgSwapDialogFoot(html) {
  const foot = LoginState.dialog?.querySelector('.lc-dlg-foot');
  if (!foot) return;
  foot.innerHTML = html;
  bindDialogActs(foot);
}

/** 给动态插入的按钮绑事件 */
function bindDialogActs(root) {
  $$('[data-act]', root).forEach(el => {
    if (el.dataset.lgBound === '1') return;
    el.dataset.lgBound = '1';
    el.onclick = ev => {
      ev.stopPropagation();
      const act = el.dataset.act;
      if (act === 'lg-scan-cancel') lgCancelScan();
      else if (act === 'lg-scan-done') { lgCloseDialog(); lgStopPolling(); }
      else if (act === 'lg-manual') lgManualCookie(el.dataset.site);
      else if (act === 'lg-cookie-save') lgSaveManualCookie(el.dataset.site);
      else if (act === 'lg-clear-confirm') lgConfirmClearApi();
    };
  });
}

/** 取消扫码（关掉后端会话 + 停轮询） */
async function lgCancelScan() {
  const S = LoginState.session;
  lgStopPolling();
  if (S && S.sid) {
    try { await api('/api/login/cancel', { method: 'POST', body: { session_id: S.sid } }); }
    catch (e) { /* 后端会话可能已经自己没了 */ }
  }
  LoginState.session = null;
  LoginState.busySite = '';
  lgCloseDialog();
  render();
}

/* ---------------- 手动粘贴 Cookie ---------------- */

/** 「手动粘贴」弹层 */
function lgManualCookie(siteKey) {
  const sites = LoginState.data?.sites || [];
  const site = sites.find(s => s.key === siteKey);
  if (!site) { toast('找不到这个网站', 'err'); return; }

  lgStopPolling();
  LoginState.session = null;

  const dlg = lgDialog(`手动粘贴 ${site.name} 的 Cookie`, site.cookie_hint || '', `
    <div class="field">
      <label class="field-label">Cookie 内容</label>
      <textarea class="input lc-cookie-input" id="lcCookieInput" rows="7"
        placeholder="name=value; name2=value2"></textarea>
      <div class="field-hint">
        在浏览器里登录这个网站 → 开发者工具 → 网络 → 任一请求 → 请求头里的 Cookie，整段复制过来。
        要包含 ${lgEsc(site.cookie_hint || '登录态字段')}。
      </div>
    </div>
  `, `<button class="btn" data-act="lg-manual-close">取消</button>
       <button class="btn primary" data-act="lg-cookie-save" data-site="${lgEsc(siteKey)}">保存</button>`);

  dlg.querySelector('[data-act="lg-manual-close"]').onclick = () => { lgCloseDialog(); render(); };
  const saveBtn = dlg.querySelector('[data-act="lg-cookie-save"]');
  saveBtn.onclick = () => lgSaveManualCookie(siteKey);
  const ta = dlg.querySelector('#lcCookieInput');
  if (ta) ta.focus();
}

/** 保存手动粘贴的 cookie */
async function lgSaveManualCookie(siteKey) {
  const ta = document.querySelector('#lcCookieInput');
  const val = (ta?.value || '').trim();
  if (!val) { toast('还没填内容', 'err'); return; }
  if (!val.includes('=')) { toast('这不像 cookie（应该有 name=value 的形式）', 'err'); return; }
  const btn = document.querySelector('[data-act="lg-cookie-save"]');
  if (btn) { btn.disabled = true; btn.textContent = '保存中…'; }
  try {
    const r = await api('/api/credentials/cookie', { method: 'POST', body: { site: siteKey, cookie: val } });
    lgCloseDialog();
    await loadCredentials();
    toast(`已保存${r?.length ? '（' + r.length + ' 字符）' : ''}`, 'ok');
  } catch (e) {
    toast('保存失败：' + (e.message || e), 'err');
    if (btn) { btn.disabled = false; btn.textContent = '保存'; }
  }
}

/* ---------------- 清除 ---------------- */

/** 清单个站点的登录态 */
async function lgClearOne(siteKey) {
  const sites = LoginState.data?.sites || [];
  const site = sites.find(s => s.key === siteKey);
  const nm = site?.name || siteKey;
  if (!confirm(`确定清除「${nm}」的登录态？\n这个网站下次要重新扫码。`)) return;
  try {
    await api(`/api/credentials/cookie/${encodeURIComponent(siteKey)}`, { method: 'DELETE' });
    await loadCredentials();
    toast(`已清除${nm}的登录态`, 'ok');
  } catch (e) {
    toast('清除失败：' + (e.message || e), 'err');
  }
}

/** 一键清除全部网站登录态（不动模型密钥） */
async function lgClearAllCookie() {
  const c = lgCounts(LoginState.data?.credentials);
  if (!confirm(`确定清除全部 ${c.siteReady} 个网站的登录态？\n\n· 所有网站都需要重新扫码登录\n· 模型 API 密钥不受影响`)) return;
  try {
    const r = await api('/api/credentials/clear', { method: 'POST', body: { kind: 'cookie' } });
    await loadCredentials();
    toast(r?.count ? `已清除 ${r.count} 项登录态` : '没有需要清除的登录态', 'ok');
  } catch (e) {
    toast('清除失败：' + (e.message || e), 'err');
  }
}

/** ★ 清除模型 API 密钥 —— 危险操作，**必须二次确认** */
function lgConfirmClearApi() {
  const c = lgCounts(LoginState.data?.credentials);
  const dlg = lgDialog('清除模型 API 密钥', '危险操作', `
    <div class="lc-danger-note">
      ${iconSvg('warning', 16)}
      <div>
        <div class="lc-danger-note-t">这会删掉 ${c.apiReady} 个模型 API 密钥</div>
        <div class="lc-danger-note-s">
          删掉之后，所有需要付费的模型调用都会立刻失效（对话、出图、翻译……），
          你必须重新去各家平台把密钥填回来才能用。这个操作**不能撤销**。
        </div>
      </div>
    </div>
    <div class="field" style="margin-top:14px">
      <label class="field-label">如果确定，请输入 <code class="mono">清除</code> 以确认</label>
      <input class="input" id="lgApiConfirmInput" placeholder="清除" autocomplete="off">
    </div>
  `, `<button class="btn" data-act="lg-api-confirm-cancel">取消</button>
       <button class="btn danger" data-act="lg-clear-confirm">确认清除模型密钥</button>`);

  dlg.querySelector('[data-act="lg-api-confirm-cancel"]').onclick = () => { lgCloseDialog(); };
  dlg.querySelector('[data-act="lg-clear-confirm"]').onclick = () => lgDoClearApi();
}

/** 真正执行清除模型密钥（校验输入的确认词） */
async function lgDoClearApi() {
  const inp = document.querySelector('#lgApiConfirmInput');
  const typed = (inp?.value || '').trim();
  if (typed !== '清除') {
    toast('请输入「清除」两个字来确认', 'err');
    return;
  }
  try {
    const r = await api('/api/credentials/clear', { method: 'POST', body: { kind: 'api' } });
    lgCloseDialog();
    await loadCredentials();
    toast(r?.count ? `已清除 ${r.count} 个模型密钥` : '没有需要清除的模型密钥', 'ok');
  } catch (e) {
    toast('清除失败：' + (e.message || e), 'err');
  }
}

/** 清单个模型密钥 */
async function lgClearApiOne(name) {
  if (!confirm(`确定清除模型密钥「${name}」？\n对应的模型调用会立刻失效。`)) return;
  try {
    await api(`/api/credentials/api/${encodeURIComponent(name)}`, { method: 'DELETE' });
    await loadCredentials();
    toast('已清除', 'ok');
  } catch (e) {
    toast('清除失败：' + (e.message || e), 'err');
  }
}

/* ---------------- 动作分发 ---------------- */

/** 设置页动作入口（由 app.js 的 data-act 分发调用） */
function loginCenterAction(act, el) {
  switch (act) {
    case 'lg-scan': lgStartScan(el.dataset.site); break;
    case 'lg-manual': lgManualCookie(el.dataset.site); break;
    case 'lg-clear-one': lgClearOne(el.dataset.site); break;
    case 'lg-clear-cookie': lgClearAllCookie(); break;
    case 'lg-clear-api': lgConfirmClearApi(); break;
    case 'lg-clear-api-one': lgClearApiOne(el.dataset.name); break;
    case 'lg-scan-cancel': lgCancelScan(); break;
    case 'lg-scan-done': lgCloseDialog(); lgStopPolling(); break;
    case 'lg-reload': loadCredentials(); break;
    default: return false;
  }
  return true;
}

/* 暴露给 app.js（它和 v5-*.js 是同级的普通脚本，用 window 挂） */
if (typeof window !== 'undefined') {
  window.LoginState = LoginState;
  window.renderLoginCenter = renderLoginCenter;
  window.loadCredentials = loadCredentials;
  window.loginCenterAction = loginCenterAction;
}
