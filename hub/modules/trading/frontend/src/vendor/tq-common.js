/**
 * 🐯 老虎炒股 · 前端公共模块
 *
 * 解决的问题：
 *   1. 登录态管理 —— 未登录时自动弹登录框、401 自动重新登录、加载/错误态
 *   2. 股票模糊搜索 —— 代码/名称/拼音首字母联想
 *   3. 图表渲染 —— ECharts 封装（驾驶舱与深度研判页共用）
 */

const TQ = (() => {
  // API 基址：
  //   · http(s):// → 同源相对路径（APP 模式下前端与后端同端口，用相对路径才能自适应端口）
  //   · file://    → 开发模式，指向本地开发后端
  const API = (location.protocol === 'file:') ? 'http://127.0.0.1:8000' : '';

  // ==================== 本地单用户模式 ====================
  // 个人版炒股系统：本机自用，无需注册登录。
  // 用一个哨兵 token 让所有 `if (!S.token)` 分支自动放行，
  // 后端收到无效 token 会自动回落到默认用户（tiger）。
  const LOCAL_MODE = true;
  const SENTINEL_TOKEN = 'local-single-user';

  // ==================== 状态 ====================
  const S = {
    base: API,
    token: LOCAL_MODE ? SENTINEL_TOKEN : (localStorage.getItem('tq_token') || ''),
    user: JSON.parse(localStorage.getItem('tq_user') || 'null'),
    refreshing: false,
    lastPriceMap: {},   // 记录上一次价格，用于闪烁标记
  };

  // ==================== 工具 ====================
  const $ = id => document.getElementById(id);
  const fmt = (n, d = 2) => (n === null || n === undefined || isNaN(n))
    ? '—' : Number(n).toLocaleString('zh-CN', { minimumFractionDigits: d, maximumFractionDigits: d });
  const money = n => '¥' + fmt(n, 2);
  const pct = n => (n === null || n === undefined || isNaN(n))
    ? '—' : (n > 0 ? '+' : '') + fmt(n, 2) + '%';
  const cls = n => n > 0 ? 'up' : (n < 0 ? 'down' : 'flat');
  const decB = d => ({ buy: '买入', sell: '卖出', hold: '持有' }[d] || d);
  const decC = d => ({ buy: 'b', sell: 's', hold: 'h' }[d] || 'n');
  const timeStr = d => d ? new Date(d).toLocaleString('zh-CN', { hour12: false }) : '—';
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  // ==================== Toast ====================
  let toastTimer;
  function toast(msg, type = '') {
    // v2.0：统一转发到通知中心（类型化 + 入历史）
    if (window.TQNotify) {
      return window.TQNotify.toast(msg, type === 'err' ? 'err' : (type === 'ok' ? 'ok' : (type === 'warn' ? 'warn' : 'info')));
    }
    let t = $('toast');
    if (!t) {
      t = document.createElement('div');
      t.id = 'toast';
      t.className = 'toast';
      document.body.appendChild(t);
    }
    t.textContent = msg;
    t.className = 'toast on ' + type;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => t.className = 'toast', 2800);
  }

  // ==================== API 封装 ====================
  /**
   * 统一请求封装
   * - 自动带 JWT
   * - 401 自动清除 token 并弹出登录框（不再静默失败）
   * - 网络错误给出人话提示
   */
  // v2.3 · 请求去重：同一 GET 并发只发一次
  const inflight = new Map();

  async function api(path, opts = {}) {
    const o = { ...opts, headers: { 'Content-Type': 'application/json', ...(opts.headers || {}) } };
    const method = (opts.method || 'GET').toUpperCase();
    // ★ body 传对象时自动序列化（fetch 不接受对象 body，会抛 "parameter is not of type string"）
    if (o.body && typeof o.body === 'object' && !(o.body instanceof FormData)) {
      o.body = JSON.stringify(o.body);
    }
    const dedupKey = method === 'GET' ? path : null;
    if (dedupKey && inflight.has(dedupKey)) return inflight.get(dedupKey);
    const p = _apiInner(path, o, method);
    if (dedupKey) {
      inflight.set(dedupKey, p);
      p.finally(() => inflight.delete(dedupKey));
    }
    return p;
  }

  async function _apiInner(path, o, method) {
    // 本地单用户模式不发送 Authorization，后端自动使用默认用户
    if (S.token && !LOCAL_MODE) o.headers['Authorization'] = 'Bearer ' + S.token;

    let resp;
    try {
      resp = await fetch(S.base + path, o);
    } catch (e) {
      return { code: -1, message: '无法连接后端服务（' + (location.protocol === 'https:' ? 'https' : 'http') + '://127.0.0.1:8000），请确认已启动', networkError: true };
    }

    let data;
    try {
      data = await resp.json();
    } catch (e) {
      return { code: -1, message: `响应解析失败（HTTP ${resp.status}）` };
    }

    // FastAPI 的 HTTPException 格式：{detail: "..."}
    if (data.detail && !data.code) {
      if (resp.status === 401) {
        if (!LOCAL_MODE) {
          S.token = '';
          localStorage.removeItem('tq_token');
        }
        data = { code: 401, message: data.detail };
      } else {
        data = { code: resp.status, message: typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail) };
      }
    }

    if (data.code === 401 && !LOCAL_MODE) {
      S.token = '';
      localStorage.removeItem('tq_token');
      S.user = null;
      requireLogin('登录已过期，请重新登录');
    }
    return data;
  }

  // ==================== 登录态 ====================
  let loginModalReady = false;

  function ensureLoginModal() {
    // 本地单用户模式：不需要登录弹窗
    if (LOCAL_MODE) return;
    if (loginModalReady || $('loginModal')) { loginModalReady = true; return; }
    loginModalReady = true;
    const div = document.createElement('div');
    div.className = 'mask';
    div.id = 'loginModal';
    div.innerHTML = `
      <div class="modal">
        <div class="modal-h">登录老虎炒股</div>
        <div class="modal-b">
          <div class="fld"><label>用户名</label><input class="inp" id="lgUser" placeholder="如 tiger"></div>
          <div class="fld"><label>密码</label><input class="inp" id="lgPass" type="password" placeholder="至少6位，含字母和数字"></div>
          <div class="row" style="margin-top:4px">
            <button class="btn ghost" id="lgRegBtn" style="flex:1">注册新账户</button>
            <button class="btn" id="lgLogBtn" style="flex:1">登录</button>
          </div>
          <div id="lgMsg" class="sub" style="margin-top:10px;text-align:center"></div>
        </div>
      </div>`;
    document.body.appendChild(div);
    div.addEventListener('click', e => { if (e.target === div) div.classList.remove('on'); });
    // ★ 绑定按钮事件（动态创建的 DOM 不会继承 HTML 内联 onclick）
    const regBtn = $('lgRegBtn'), logBtn = $('lgLogBtn');
    if (regBtn) regBtn.addEventListener('click', () => doRegister());
    if (logBtn) logBtn.addEventListener('click', () => doLogin());
    // 回车即登录
    const pass = $('lgPass');
    if (pass) pass.addEventListener('keydown', e => { if (e.key === 'Enter') doLogin(); });
  }

  function requireLogin(reason = '请先登录后使用该功能') {
    // 本地单用户模式：直接放行，不拦截任何功能
    if (LOCAL_MODE) return true;
    ensureLoginModal();
    const msg = $('lgMsg');
    if (msg) msg.innerHTML = `<span style="color:var(--amber)">${esc(reason)}</span>`;
    const m = $('loginModal');
    if (m) m.classList.add('on');
    setTimeout(() => $('lgUser') && $('lgUser').focus(), 100);
    return false;
  }

  async function doLogin() {
    const uEl = $('lgUser'), pEl = $('lgPass'), msg = $('lgMsg');
    if (!uEl || !pEl) { toast('登录组件未就绪', 'err'); return; }
    const u = uEl.value.trim();
    const p = pEl.value;
    if (!u || !p) { if (msg) msg.innerHTML = '<span style="color:var(--red)">请输入用户名和密码</span>'; return; }
    const btn = $('lgLogBtn');
    if (btn) { btn.disabled = true; btn.innerHTML = '<span class="spin"></span>'; }
    const j = await api('/api/v1/auth/login', { method: 'POST', body: JSON.stringify({ username: u, password: p }) });
    if (btn) { btn.disabled = false; btn.textContent = '登录'; }
    if (j.code === 0) {
      S.token = j.data.access_token;
      S.user = j.data.user;
      localStorage.setItem('tq_token', S.token);
      localStorage.setItem('tq_user', JSON.stringify(S.user));
      const m = $('loginModal'); if (m) m.classList.remove('on');
      toast('登录成功', 'ok');
      updateLoginUI();
      document.dispatchEvent(new CustomEvent('tq:login'));
    } else {
      if (msg) msg.innerHTML = `<span style="color:var(--red)">${esc(j.message || '登录失败')}</span>`;
    }
  }

  async function doRegister() {
    const uEl = $('lgUser'), pEl = $('lgPass'), msg = $('lgMsg');
    if (!uEl || !pEl) { toast('登录组件未就绪', 'err'); return; }
    const u = uEl.value.trim();
    const p = pEl.value;
    if (!u || !p) { if (msg) msg.innerHTML = '<span style="color:var(--red)">请输入用户名和密码</span>'; return; }
    if (p.length < 6) { if (msg) msg.innerHTML = '<span style="color:var(--red)">密码至少6位</span>'; return; }
    if (!/[a-zA-Z]/.test(p) || !/\d/.test(p)) {
      if (msg) msg.innerHTML = '<span style="color:var(--red)">密码需同时包含字母和数字</span>'; return;
    }
    const btn = $('lgRegBtn');
    if (btn) { btn.disabled = true; btn.innerHTML = '<span class="spin"></span>'; }
    const j = await api('/api/v1/auth/register', {
      method: 'POST',
      body: JSON.stringify({ username: u, password: p, simulated_capital: 1000000, risk_profile: 'moderate' }),
    });
    if (btn) { btn.disabled = false; btn.textContent = '注册新账户'; }
    if (j.code === 0) {
      S.token = j.data.access_token;
      S.user = j.data.user;
      localStorage.setItem('tq_token', S.token);
      localStorage.setItem('tq_user', JSON.stringify(S.user));
      const m = $('loginModal'); if (m) m.classList.remove('on');
      toast('注册成功，已自动登录', 'ok');
      updateLoginUI();
      document.dispatchEvent(new CustomEvent('tq:login'));
    } else {
      if (msg) msg.innerHTML = `<span style="color:var(--red)">${esc(j.message || '注册失败')}</span>`;
    }
  }

  function updateLoginUI() {
    const btn = $('loginBtn');
    if (!btn) return;
    if (LOCAL_MODE) {
      // 本地单用户模式：显示账户名，不可点击退出
      btn.innerHTML = '<span class="top-ico" data-ico="target"></span>老虎炒股';
      btn.title = '本地单用户模式（免登录）';
      btn.onclick = null;
      btn.style.cursor = 'default';
      btn.style.opacity = '.92';
      return;
    }
    if (S.token && S.user) {
      // ★ 2026-12-06：★ emoji → SVG（★ 零 emoji 铁律）
      btn.innerHTML = '<span class="top-ico" data-ico="users"></span>' +
        esc(S.user.username || '已登录');
      btn.title = '点击退出登录';
      btn.onclick = logout;
    } else {
      btn.innerHTML = '<span class="top-ico" data-ico="users"></span>登录';
      btn.title = '点击登录';
      btn.onclick = () => requireLogin();
    }
  }

  function logout() {
    if (LOCAL_MODE) { toast('本地单用户模式，无需登录', 'ok'); return; }
    S.token = ''; S.user = null;
    localStorage.removeItem('tq_token');
    localStorage.removeItem('tq_user');
    updateLoginUI();
    toast('已退出登录');
    document.dispatchEvent(new CustomEvent('tq:logout'));
  }

  // ==================== 股票模糊搜索 ====================
  /**
   * v2.5：零等待搜索
   *
   * 旧逻辑：每次输入 → 调后端 → 后端首次要建 5578 只索引（5-10 秒）→ 用户干等
   * 新逻辑：启动时拉一次 /search/snapshot 全量符号表（A 股 5578 + 港股 4738），
   *         在浏览器内存里建索引，输入时直接本地匹配（< 5ms），完全不等待。
   *         后端 /search/stocks 降级为「本地未命中」的远程兜底。
   */
  const SYMBOL_INDEX = {
    ready: false,
    loading: false,
    items: [],          // [{c,s,n,p,i,m}]
    bySymbol: new Map(),   // symbol -> item
    byInitials: new Map(), // initials -> item[]
    byPinyin: new Map(),   // pinyin -> item[]
  };

  /** 拉取全量快照并建索引（幂等，重复调用直接返回） */
  async function loadSymbolIndex(force) {
    if (SYMBOL_INDEX.ready && !force) return true;
    if (SYMBOL_INDEX.loading && !force) return false;
    SYMBOL_INDEX.loading = true;
    try {
      const j = await api('/api/v1/search/snapshot' + (force ? '?refresh=true' : ''));
      if (j.code !== 0 || !j.data || !j.data.ready) {
        SYMBOL_INDEX.loading = false;
        return false;
      }
      const items = j.data.items || [];
      SYMBOL_INDEX.items = items;
      SYMBOL_INDEX.bySymbol.clear();
      SYMBOL_INDEX.byInitials.clear();
      SYMBOL_INDEX.byPinyin.clear();
      for (const it of items) {
        SYMBOL_INDEX.bySymbol.set(it.s, it);
        const ini = (it.i || '').toUpperCase();
        if (ini) {
          if (!SYMBOL_INDEX.byInitials.has(ini)) SYMBOL_INDEX.byInitials.set(ini, []);
          SYMBOL_INDEX.byInitials.get(ini).push(it);
        }
        const py = (it.p || '').toUpperCase();
        if (py) {
          if (!SYMBOL_INDEX.byPinyin.has(py)) SYMBOL_INDEX.byPinyin.set(py, []);
          SYMBOL_INDEX.byPinyin.get(py).push(it);
        }
      }
      SYMBOL_INDEX.ready = true;
      SYMBOL_INDEX.loading = false;
      return true;
    } catch (e) {
      SYMBOL_INDEX.loading = false;
      return false;
    }
  }

  /** 把内部紧凑格式转成前端统一格式 */
  function _toItem(it) {
    return {
      code: it.c, symbol: it.s, name: it.n,
      pinyin: it.p, initials: it.i, short_pinyin: (it.i || '').slice(0, 8),
      market: it.m,
    };
  }

  /**
   * 本地即时匹配（同步，< 5ms）
   * 排序：代码完全 > 代码前缀 > 拼音完全 > 拼音前缀 > 名称包含
   */
  function localSearch(keyword, limit = 15) {
    const kw = (keyword || '').trim();
    if (!kw || !SYMBOL_INDEX.ready) return [];
    const kwU = kw.toUpperCase();
    const kwLower = kw.toLowerCase();
    const exact = [], prefix = [], pinyinHit = [], nameHit = [];

    const bySym = SYMBOL_INDEX.bySymbol.get(kwU);
    if (bySym) exact.push(bySym);

    // 拼音完全匹配
    const pin = SYMBOL_INDEX.byInitials.get(kwU) || SYMBOL_INDEX.byPinyin.get(kwU);
    if (pin) pinyinHit.push(...pin);

    // 扫描（代码前缀 / 拼音前缀 / 名称包含）
    // ★ 名称匹配忽略大小写：港股大量英文名（MINIMAX-W / TESLA / APOLLO出行），
    //   原先大小写敏感导致搜 "minimax" 命中 0 条
    for (const it of SYMBOL_INDEX.items) {
      if (exact.includes(it)) continue;
      const s = it.s;
      if (s.startsWith(kwU)) { prefix.push(it); continue; }
      const ini = (it.i || '').toUpperCase();
      const py = (it.p || '').toUpperCase();
      if (ini.startsWith(kwU) || py.startsWith(kwU)) { pinyinHit.push(it); continue; }
      const nm = it.n || '';
      if (nm && (nm.includes(kw) || nm.toLowerCase().includes(kwLower))) {
        nameHit.push(it);
        continue;
      }
      // 名称含英文时，额外支持「英文单词」级匹配（MINIMAX-W → MINIMAX）
      if (/[a-z]/i.test(kw)) {
        const nmU = nm.toUpperCase();
        if (nmU.includes(kwU)) { nameHit.push(it); }
      }
    }

    // 去重（精确匹配永远排最前；港股 R 股 8xxxx 排后）
    const merged = [...exact, ...prefix, ...pinyinHit, ...nameHit];
    const seen = new Set();
    const exactOut = [], restOut = [];
    for (const it of merged) {
      if (seen.has(it.s)) continue;
      seen.add(it.s);
      const item = _toItem(it);
      if (item.symbol === kwU) exactOut.push(item);
      else restOut.push(item);
    }
    restOut.sort((a, b) => (a.symbol.startsWith('8') ? 1 : 0) - (b.symbol.startsWith('8') ? 1 : 0));
    return [...exactOut, ...restOut].slice(0, limit);
  }

  let searchCache = new Map();

  /**
   * 模糊搜索股票
   * @param {string} keyword 代码/名称/拼音首字母
   * @param {number} limit
   * @returns {Promise<Array>}
   */
  async function searchStocks(keyword, limit = 12) {
    const kw = (keyword || '').trim();
    if (!kw) return [];

    // 1) 本地即时匹配（零等待）
    const local = localSearch(kw, limit);
    if (local.length) return local;

    // 2) 本地索引未就绪 → 尝试加载快照后再匹配
    if (!SYMBOL_INDEX.ready) {
      const ok = await loadSymbolIndex();
      if (ok) {
        const again = localSearch(kw, limit);
        if (again.length) return again;
      }
    }

    // 3) 远程兜底（覆盖新上市/冷门标的）
    const ck = kw.toUpperCase() + '|' + limit;
    if (searchCache.has(ck)) return searchCache.get(ck);
    const j = await api(`/api/v1/search/stocks?q=${encodeURIComponent(kw)}&limit=${limit}`);
    if (j.code === 202) {
      return { indexing: true, items: [] };
    }
    const items = (j.data && j.data.items) || [];
    searchCache.set(ck, items);
    return items;
  }

  /**
   * 防抖搜索
   * ★ 每个实例独立的 timer —— 原来所有实例共享模块级 searchTimer，
   *   导致「自选股搜索」与「分析室搜索」互相取消（后触发的把先触发的定时器清了）
   */
  function debounceSearch(fn, ms = 220) {
    let timer = null;
    return (...args) => {
      clearTimeout(timer);
      timer = setTimeout(() => fn(...args), ms);
    };
  }

  /**
   * 归一化代码（600519 → 600519.SH）
   */
  async function normalizeCode(code) {
    const j = await api(`/api/v1/search/normalize?code=${encodeURIComponent(code)}`);
    return j.data || {};
  }

  // ==================== 价格闪烁 ====================
  /**
   * 对比上次价格，生成带闪烁标记的 HTML
   * @returns {string} 价格文本（带 up/down flash class）
   */
  function priceCell(code, price) {
    if (price === null || price === undefined) return '<span class="flat">—</span>';
    const prev = S.lastPriceMap[code];
    S.lastPriceMap[code] = price;
    if (prev === undefined || prev === price) {
      return `<span class="flat">${fmt(price)}</span>`;
    }
    const up = price > prev;
    return `<span class="${up ? 'up' : 'down'} flash-${up ? 'up' : 'down'}">${fmt(price)}</span>`;
  }

  // ==================== ECharts 封装 ====================
  const charts = {};

  function initChart(id) {
    const el = $(id);
    if (!el || typeof echarts === 'undefined') return null;
    if (charts[id]) { charts[id].dispose(); }
    charts[id] = echarts.init(el);
    return charts[id];
  }

  function resizeCharts() {
    Object.values(charts).forEach(c => { try { c && c.resize(); } catch (e) { } });
  }
  window.addEventListener('resize', resizeCharts);

  /** K线图（主图+成交量副图+均线+布林带） */
  function renderKline(chartId, klineData, opt = {}) {
    const c = initChart(chartId);
    if (!c || !klineData || !klineData.data || !klineData.data.length) return;
    const kd = klineData.data;
    const dates = kd.map(x => x[0]);
    const ohlc = kd.map(x => [x[1], x[2], x[3], x[4]]);
    const vols = kd.map(x => x[5]);
    const up = '#C8102E', down = '#00A86B';

    TQFlat.setOption(c, {
      animation: false,
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'cross' },
        backgroundColor: 'rgba(255,255,255,.96)',
        borderColor: '#E5E6EB',
        textStyle: { color: '#1A1A1A', fontSize: 12 },
        formatter: function (ps) {
          if (!ps.length) return '';
          let s = `<b>${ps[0].axisValue}</b><br/>`;
          const o = ohlc[ps[0].dataIndex];
          const prev = ohlc[ps[0].dataIndex - 1];
          const chg = prev ? ((o[1] - prev[1]) / prev[1] * 100).toFixed(2) : '—';
          s += `开 ${fmt(o[0])} 收 ${fmt(o[1])}<br/>高 ${fmt(o[3])} 低 ${fmt(o[2])}<br/>涨跌 ${chg}%`;
          return s;
        },
      },
      legend: {
        data: ['K线', 'MA5', 'MA10', 'MA20', '上轨', '下轨'],
        top: 0, itemHeight: 8, itemWidth: 14, textStyle: { fontSize: 10, color: '#6B7280' },
      },
      grid: [
        { left: 4, right: 4, top: 26, height: '56%', containLabel: true },
        { left: 4, right: 4, top: '73%', height: '15%', containLabel: true },
      ],
      xAxis: [
        { type: 'category', data: dates, axisLabel: { fontSize: 9, color: '#6B7280' }, axisLine: { lineStyle: { color: '#E5E6EB' } }, splitLine: { show: false } },
        { type: 'category', gridIndex: 1, data: dates, axisLabel: { show: false }, axisLine: { lineStyle: { color: '#E5E6EB' } } },
      ],
      yAxis: [
        { scale: true, axisLabel: { fontSize: 9, color: '#6B7280' }, splitLine: { lineStyle: { color: '#F0F1F4' } } },
        { gridIndex: 1, scale: true, axisLabel: { show: false }, splitLine: { show: false } },
      ],
      dataZoom: [
        { type: 'inside', xAxisIndex: [0, 1], start: opt.start ?? 60, end: 100 },
        { type: 'slider', xAxisIndex: [0, 1], bottom: 2, height: 16, start: opt.start ?? 60, end: 100, borderColor: '#E5E6EB', fillerColor: 'rgba(0,91,172,.10)' },
      ],
      series: [
        {
          name: 'K线', type: 'candlestick', data: ohlc,
          itemStyle: { color: up, color0: down, borderColor: up, borderColor0: down },
        },
        { name: 'MA5', type: 'line', data: klineData.ma?.ma5 || [], smooth: true, showSymbol: false, lineStyle: { width: 1, color: '#E8890C' } },
        { name: 'MA10', type: 'line', data: klineData.ma?.ma10 || [], smooth: true, showSymbol: false, lineStyle: { width: 1, color: '#005BAC' } },
        { name: 'MA20', type: 'line', data: klineData.ma?.ma20 || [], smooth: true, showSymbol: false, lineStyle: { width: 1.5, color: '#7C3AED' } },
        { name: '上轨', type: 'line', data: klineData.boll?.upper || [], showSymbol: false, lineStyle: { width: 1, type: 'dashed', color: '#9CA3AF' } },
        { name: '下轨', type: 'line', data: klineData.boll?.lower || [], showSymbol: false, lineStyle: { width: 1, type: 'dashed', color: '#9CA3AF' } },
        { name: '成交量', type: 'bar', xAxisIndex: 1, yAxisIndex: 1, data: vols, itemStyle: { color: 'rgba(0,91,172,.35)' } },
      ],
    });
  }

  /** 雷达图 */
  function renderRadar(chartId, dimensions) {
    const c = initChart(chartId);
    if (!c || !dimensions || !dimensions.length) return;
    TQFlat.setOption(c, {
      animation: true,
      tooltip: {
        formatter: p => `${p.name}: ${p.value}/10`,
      },
      radar: {
        indicator: dimensions.map(x => ({ name: x.name, max: 10 })),
        // ★ 图表做满框线：半径 66% → 76%，中心上移一点给轴名留位
        radius: '76%', center: ['50%', '52%'],
        axisName: { fontSize: 10, color: '#3A424E' },
        splitLine: { lineStyle: { color: '#E5E6EB' } },
        splitArea: { areaStyle: { color: ['#FFF', '#FAFBFC'] } },
        axisLine: { lineStyle: { color: '#E5E6EB' } },
      },
      series: [{
        type: 'radar',
        data: [{
          value: dimensions.map(x => x.value),
          name: '九维评分',
          areaStyle: { color: 'rgba(0,91,172,.20)' },
          lineStyle: { color: '#005BAC', width: 2 },
          itemStyle: { color: '#005BAC' },
        }],
      }],
    });
  }

  /** 累计收益曲线 */
  function renderReturn(chartId, cr) {
    const c = initChart(chartId);
    if (!c || !cr || !cr.values || !cr.values.length) return;
    const last = cr.values[cr.values.length - 1];
    TQFlat.setOption(c, {
      animation: true,
      tooltip: { trigger: 'axis', valueFormatter: v => pct(v) },
      grid: { left: 4, right: 4, top: 8, bottom: 4, containLabel: true },
      xAxis: { type: 'category', data: cr.dates, axisLabel: { fontSize: 9, color: '#6B7280' }, axisLine: { lineStyle: { color: '#E5E6EB' } } },
      yAxis: { type: 'value', axisLabel: { fontSize: 9, color: '#6B7280', formatter: v => v + '%' }, splitLine: { lineStyle: { color: '#F0F1F4' } } },
      series: [{
        type: 'line', data: cr.values, smooth: true, showSymbol: false,
        lineStyle: { width: 2, color: last >= 0 ? '#C8102E' : '#00A86B' },
        areaStyle: { color: last >= 0 ? 'rgba(200,16,46,.10)' : 'rgba(0,168,107,.10)' },
        markLine: { silent: true, symbol: 'none', data: [{ yAxis: 0, lineStyle: { color: '#C8CCD4', type: 'dashed' } }] },
      }],
    });
  }

  /**
   * 价格位置图（v3.4 替换「累计收益曲线」）
   *
   * ★ 为什么换：
   *   原来的「累计收益曲线」画的是「相对区间首日涨了多少%」，
   *   一条没标注的线，用户看不出是涨是跌、是贵还是便宜 —— 看不懂。
   *   现在直接画**股价本身** + 均线 + 支撑压力带 + 成交量副图，
   *   一眼能看出：现在在什么价位、支撑在哪、压力在哪。
   */
  function renderPricePosition(chartId, pp) {
    const c = initChart(chartId);
    if (!c || !pp || !pp.close || !pp.close.length) return;
    const dates = pp.dates || [];
    const cur = pp.current || pp.close[pp.close.length - 1] || 0;
    const up = cur >= (pp.low || cur);

    const markLines = [];
    if (pp.support) {
      markLines.push({
        yAxis: pp.support, lineStyle: { color: '#00A86B', type: 'dashed', width: 1.5 },
        label: { formatter: '支撑 {c}', fontSize: 10, position: 'insideEndTop' },
      });
    }
    if (pp.resistance) {
      markLines.push({
        yAxis: pp.resistance, lineStyle: { color: '#C8102E', type: 'dashed', width: 1.5 },
        label: { formatter: '压力 {c}', fontSize: 10, position: 'insideEndTop' },
      });
    }

    TQFlat.setOption(c, {
      animation: true,
      tooltip: { trigger: 'axis' },
      legend: { data: ['股价', 'MA20', 'MA60'], top: 2, itemWidth: 14, itemHeight: 8, textStyle: { fontSize: 10 } },
      grid: [
        { left: 4, right: 4, top: 26, height: '58%', containLabel: true },
        { left: 4, right: 4, top: '74%', height: '16%', containLabel: true },
      ],
      xAxis: [
        { type: 'category', data: dates, gridIndex: 0, axisLabel: { fontSize: 9, color: '#6B7280' },
          axisLine: { lineStyle: { color: '#E5E6EB' } } },
        { type: 'category', data: dates, gridIndex: 1, axisLabel: { show: false },
          axisLine: { lineStyle: { color: '#E5E6EB' } } },
      ],
      yAxis: [
        { type: 'value', scale: true, gridIndex: 0, axisLabel: { fontSize: 9, color: '#6B7280' },
          splitLine: { lineStyle: { color: '#F0F1F4' } } },
        { type: 'value', gridIndex: 1, axisLabel: { show: false },
          splitLine: { show: false } },
      ],
      series: [
        {
          name: '股价', type: 'line', data: pp.close, smooth: true, showSymbol: false,
          lineStyle: { width: 2, color: up ? '#C8102E' : '#00A86B' },
          areaStyle: { color: up ? 'rgba(200,16,46,.08)' : 'rgba(0,168,107,.08)' },
          markLine: { silent: true, symbol: 'none', data: markLines },
          markPoint: {
            symbolSize: 42,
            data: [{ type: 'max', name: '高' }, { type: 'min', name: '低' }],
            label: { fontSize: 9, color: '#fff' },
            itemStyle: { color: '#005BAC' },
          },
        },
        { name: 'MA20', type: 'line', data: pp.ma20 || [], smooth: true, showSymbol: false,
          lineStyle: { width: 1.2, color: '#E8890C' } },
        { name: 'MA60', type: 'line', data: pp.ma60 || [], smooth: true, showSymbol: false,
          lineStyle: { width: 1.2, color: '#7C3AED' } },
        { name: '成交量', type: 'bar', xAxisIndex: 1, yAxisIndex: 1, data: pp.volume || [],
          itemStyle: { color: 'rgba(0,91,172,.35)' } },
      ],
    });
  }

  /** 成交量 + 量能MA */
  function renderVolume(chartId, vo) {
    const c = initChart(chartId);
    if (!c || !vo || !vo.values || !vo.values.length) return;
    TQFlat.setOption(c, {
      animation: true,
      tooltip: { trigger: 'axis' },
      legend: { data: ['成交量', '量能MA5'], top: 0, itemHeight: 8, itemWidth: 14, textStyle: { fontSize: 10, color: '#6B7280' } },
      grid: { left: 4, right: 4, top: 26, bottom: 4, containLabel: true },
      xAxis: { type: 'category', data: vo.dates, axisLabel: { fontSize: 9, color: '#6B7280' }, axisLine: { lineStyle: { color: '#E5E6EB' } } },
      yAxis: {
        type: 'value', axisLabel: { fontSize: 9, color: '#6B7280', formatter: v => v >= 1e8 ? (v / 1e8).toFixed(1) + '亿' : (v / 1e4).toFixed(0) + '万' },
        splitLine: { lineStyle: { color: '#F0F1F4' } },
      },
      series: [
        { name: '成交量', type: 'bar', data: vo.values, itemStyle: { color: 'rgba(0,91,172,.5)' } },
        { name: '量能MA5', type: 'line', data: vo.ma5 || [], smooth: true, showSymbol: false, lineStyle: { width: 1.5, color: '#E8890C' } },
      ],
    });
  }

  /** ROE 走势（近N期） */
  function renderRoeTrend(chartId, data) {
    const c = initChart(chartId);
    if (!c || !data || !data.values || !data.values.length) return;
    TQFlat.setOption(c, {
      animation: true,
      tooltip: { trigger: 'axis', valueFormatter: v => (v == null ? '—' : v.toFixed(2) + '%') },
      grid: { left: 4, right: 4, top: 8, bottom: 4, containLabel: true },
      xAxis: { type: 'category', data: data.periods, axisLabel: { fontSize: 9, color: '#6B7280' }, axisLine: { lineStyle: { color: '#E5E6EB' } } },
      yAxis: { type: 'value', axisLabel: { fontSize: 9, color: '#6B7280', formatter: v => v + '%' }, splitLine: { lineStyle: { color: '#F0F1F4' } } },
      series: [{
        type: 'bar', data: data.values, barMaxWidth: 22,
        itemStyle: {
          color: p => p.value >= 15 ? '#005BAC' : (p.value >= 8 ? '#00A86B' : '#E8890C'),
          borderRadius: [3, 3, 0, 0],
        },
        label: { show: true, position: 'top', fontSize: 9, formatter: p => p.value.toFixed(1) },
      }],
    });
  }

  /** 单季毛利率 vs 净利率 趋势 */
  function renderMarginTrend(chartId, data) {
    const c = initChart(chartId);
    if (!c || !data || !data.gross || !data.gross.length) return;
    const nm = data.net || [];
    TQFlat.setOption(c, {
      animation: true,
      tooltip: { trigger: 'axis', valueFormatter: v => (v == null ? '—' : v.toFixed(2) + '%') },
      legend: { data: ['单季毛利率', '单季净利率'], top: 0, itemHeight: 8, itemWidth: 14, textStyle: { fontSize: 10, color: '#6B7280' } },
      grid: { left: 4, right: 4, top: 26, bottom: 4, containLabel: true },
      xAxis: { type: 'category', data: data.periods, axisLabel: { fontSize: 9, color: '#6B7280' }, axisLine: { lineStyle: { color: '#E5E6EB' } } },
      yAxis: { type: 'value', axisLabel: { fontSize: 9, color: '#6B7280', formatter: v => v + '%' }, splitLine: { lineStyle: { color: '#F0F1F4' } } },
      series: [
        { name: '单季毛利率', type: 'line', data: data.gross, smooth: true, symbolSize: 5, lineStyle: { width: 2, color: '#005BAC' }, itemStyle: { color: '#005BAC' } },
        { name: '单季净利率', type: 'line', data: nm, smooth: true, symbolSize: 5, lineStyle: { width: 2, color: '#E8890C' }, itemStyle: { color: '#E8890C' } },
      ],
    });
  }

  /** 杜邦拆解（ROE = 净利率 × 周转率 × 权益乘数） */
  function renderDupont(chartId, dup) {
    const c = initChart(chartId);
    if (!c || !dup || dup.roe == null) return;
    const items = [
      { name: 'ROE 合计(%)', value: dup.roe, color: '#005BAC' },
      { name: '销售净利率(%)', value: dup.net_margin, color: '#00A86B' },
      { name: '总资产周转(次)', value: dup.asset_turnover, color: '#E8890C' },
      { name: '权益乘数', value: dup.equity_multiplier, color: '#7C3AED' },
    ].filter(x => x.value != null);
    if (!items.length) return;
    TQFlat.setOption(c, {
      animation: true,
      tooltip: { trigger: 'item', formatter: p => `${p.name}: <b>${p.value}</b>` },
      grid: { left: 4, right: 42, top: 8, bottom: 4, containLabel: true },
      xAxis: { type: 'value', show: false, max: Math.max(...items.map(i => Math.abs(i.value))) * 1.3 },
      yAxis: {
        type: 'category', data: items.map(i => i.name).reverse(),
        axisLabel: { fontSize: 10, color: '#3A424E' }, axisLine: { show: false }, axisTick: { show: false },
      },
      series: [{
        type: 'bar', data: items.map(i => ({ value: i.value, itemStyle: { color: i.color, borderRadius: [0, 4, 4, 0] } })).reverse(),
        barMaxWidth: 16,
        label: { show: true, position: 'right', fontSize: 10, formatter: p => p.value },
      }],
    });
  }

  /** 同业对标（横向条形） */
  function renderPeerCompare(chartId, peers, self) {
    const c = initChart(chartId);
    if (!c || !peers || !peers.length) return;
    const rows = peers.map(p => ({ name: p.code.split('.')[0], value: p.roe, itemStyle: { color: '#A8B3C2' } }));
    if (self && self.roe != null) rows.push({ name: '本公司', value: self.roe, itemStyle: { color: '#C8102E' } });
    TQFlat.setOption(c, {
      animation: true,
      tooltip: { trigger: 'axis', valueFormatter: v => (v == null ? '—' : v.toFixed(2) + '%') },
      grid: { left: 4, right: 34, top: 8, bottom: 4, containLabel: true },
      xAxis: { type: 'value', axisLabel: { fontSize: 9, color: '#6B7280', formatter: v => v + '%' }, splitLine: { lineStyle: { color: '#F0F1F4' } } },
      yAxis: { type: 'category', data: rows.map(r => r.name), axisLabel: { fontSize: 10, color: '#3A424E' }, axisLine: { show: false }, axisTick: { show: false } },
      series: [{ type: 'bar', data: rows, barMaxWidth: 15, label: { show: true, position: 'right', fontSize: 9, formatter: p => p.value == null ? '' : p.value.toFixed(1) } }],
    });
  }

  return {
    API, S, $, fmt, money, pct, cls, decB, decC, timeStr, esc,
    toast, api, requireLogin, doLogin, doRegister, updateLoginUI, logout,
    ensureLoginModal, searchStocks, debounceSearch, normalizeCode,
    loadSymbolIndex, localSearch,
    priceCell, charts, initChart, resizeCharts,
    renderKline, renderRadar, renderReturn, renderVolume, renderPricePosition,
    renderRoeTrend, renderMarginTrend, renderDupont, renderPeerCompare,
  };
})();

window.TQ = TQ;

// 同时把常用函数挂到 window，保证 HTML 内联 onclick（如 onclick="doLogin()"）
// 与脚本内的直接调用都能工作 —— IIFE 内的函数声明默认不在全局作用域。
Object.assign(window, {
  doLogin: TQ.doLogin,
  doRegister: TQ.doRegister,
  requireLogin: TQ.requireLogin,
  ensureLoginModal: TQ.ensureLoginModal,
  updateLoginUI: TQ.updateLoginUI,
  logout: TQ.logout,
  toast: TQ.toast,
  api: TQ.api,
  searchStocks: TQ.searchStocks,
  normalizeCode: TQ.normalizeCode,
  loadSymbolIndex: TQ.loadSymbolIndex,
  localSearch: TQ.localSearch,
  priceCell: TQ.priceCell,
  resizeCharts: TQ.resizeCharts,
});
