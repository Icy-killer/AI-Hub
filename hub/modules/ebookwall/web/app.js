/* ============================================================
 * 下载中心 · 前端
 * ------------------------------------------------------------
 * ★ 五个视图：搜索与浏览 / 下载队列 / 已下载库 / 来源与引擎目录 / 环境
 * ★ 六类资源：图片壁纸 / 电纸书 / 资料文件 / 软件 / 游戏 / 音乐
 * ★ 纯扁平 + 素白（★ 无拟物/光晕/渐变/重投影/毛玻璃）
 * ★ 零 emoji（★ 图标走 iconSvg）
 * ★ 文字一律走 --ui-* 令牌（★ 明暗双主题自动跟随）
 * ============================================================ */

const EW = {
  view: 'search',
  kind: 'image',
  q: '',
  sources: '',
  items: [],
  errors: [],
  tasks: [],
  lib: [],
  libStats: {},
  srcInfo: { sources: [], limits: {}, scanners: [], scanner_note: '' },
  filters: {},
  filterOpts: { sizes: [], categories: [], sorts: [], colors: [], languages: [],
                formats: [], platforms: [], genres: [], licenses: [] },
  dirData: { entries: [], stats: {}, natures: [], kinds: [], red_lines: [] },
  dirFilter: { kind: '', nature: '', status: '', q: '' },
  active: {},          /* ★ 已应用的筛选值 */
  busy: false,
  detail: null,
  /* ★ 网盘资源（mac-gm.com） */
  nd: { login: null, catalog: null, cat: '', pan: {}, resolving: '' },
  /* ★ mac-gm 账号 / 目录设置（★ 2026-12-07 新增） */
  mg: { account: null, catalog: null, progress: null, pollTimer: 0 },
};

/* ★ 六类资源 —— 前端标准 kind（与后端 _resolve_kind 对齐） */
const EW_KINDS = [
  { id: 'image', label: '图片壁纸', ico: 'camera' },
  { id: 'epub', label: '电纸书', ico: 'books' },
  { id: 'document', label: '资料文件', ico: 'files' },
  { id: 'software', label: '软件', ico: 'package' },
  { id: 'game', label: '游戏', ico: 'dice' },
  { id: 'music', label: '音乐', ico: 'karaoke' },
  { id: 'netdisk', label: '网盘资源', ico: 'link' },
];

const EW_VIEWS = {
  search: '搜索与浏览',
  reverse: '以图搜图',
  queue: '下载队列',
  library: '已下载库',
  directory: '来源与引擎',
  env: '环境',
  settings: '设置',
};

/* ★ 来源性质 → 展示样式 */
const EW_NATURE = {
  official: ['官方', 'ok'],
  open: ['公开授权', 'ok'],
  index: ['索引跳转', 'info'],
  needkey: ['需 key', 'warn'],
  unlicensed: ['未经授权', 'bad'],
  commercial: ['商业站', 'info'],
};

function ewIco(k, size = 16) {
  return (window.iconSvg ? iconSvg(k, size) : '');
}

function ewEsc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

async function ewApi(path, opts = {}) {
  const o = { ...opts };
  if (o.body && typeof o.body !== 'string') {
    o.headers = { 'Content-Type': 'application/json', ...(o.headers || {}) };
    o.body = JSON.stringify(o.body);
  }
  const r = await fetch(path, o);
  if (!r.ok) {
    let m = r.statusText;
    try { const j = await r.json(); m = j.detail || m; } catch (e) { /* 无 */ }
    throw new Error(m);
  }
  return r.json();
}

function ewToast(msg, kind) {
  let box = document.getElementById('ewToast');
  if (!box) {
    box = document.createElement('div');
    box.id = 'ewToast';
    box.className = 'ew-toast';
    document.body.appendChild(box);
  }
  box.textContent = msg;
  box.className = 'ew-toast on' + (kind ? ' ' + kind : '');
  clearTimeout(box.__t);
  box.__t = setTimeout(() => { box.className = 'ew-toast'; }, 2600);
}

/* ============================================================
 * 搜索 / 浏览
 * ============================================================ */
function ewFilterQuery() {
  const p = new URLSearchParams();
  const a = EW.active || {};
  if (a.size) p.set('size', a.size);
  if (a.category) p.set('category', a.category);
  if (a.sort) p.set('sort', a.sort);
  if (a.platform) p.set('platform', a.platform);
  if (a.genre) p.set('genre', a.genre);
  if (a.license) p.set('license', a.license);
  if (a.format) p.set('format', a.format);
  if (a.language) p.set('language', a.language);
  if (a.color) p.set('color', a.color);
  return p;
}

async function ewSearch(browse) {
  const q = EW.q.trim();
  if (!q && !browse) { ewToast('先输入关键词，或点「浏览」直接看全部', 'err'); return; }
  /* ★ 网盘源走自己的接口（★ 目录在本地缓存） */
  if (EW.kind === 'netdisk') {
    EW.busy = true;
    ewRender();
    await ewLoadNetdisk();
    EW.busy = false;
    ewRender();
    return;
  }
  EW.busy = true;
  ewRender();
  try {
    const p = ewFilterQuery();
    const d = await ewApi('/api/search?q=' + encodeURIComponent(q) +
      '&kind=' + EW.kind + '&sources=' + encodeURIComponent(EW.sources) +
      '&limit=40&browse=' + (browse ? 'true' : 'false') +
      '&' + p.toString());
    EW.items = d.items || d.results || [];
    EW.errors = d.errors || [];
    if (!EW.items.length) {
      ewToast(EW.errors.length ? '没搜到（部分源不可达）' : '没搜到结果', 'err');
    } else {
      ewToast('找到 ' + EW.items.length + ' 条');
    }
  } catch (e) {
    ewToast('搜索失败：' + e.message, 'err');
  }
  EW.busy = false;
  ewRender();
}

/** ★ 切换资源类型 */
function ewKindChange(kind) {
  EW.kind = kind;
  EW.active = {};
  EW.items = [];
  EW.errors = [];
  if (kind === 'netdisk') {
    ewLoadNetdisk();
    return;
  }
  ewLoadFilters(kind).then(ewRender);
}

/** ★ 网盘：切分类 */
function ewNdCat(cat) {
  EW.nd.cat = cat;
  ewLoadNetdisk();
}

async function ewLoadFilters(kind) {
  try {
    const d = await ewApi('/api/filters?kind=' + encodeURIComponent(kind));
    EW.filterOpts = d.filters || {};
  } catch (e) { /* 无 */ }
}

async function ewDownload(item) {
  if (!item || !item.download_url) {
    ewToast('这条只有索引入口，没有直链 —— 点右侧的官网链接去下载', 'err');
    return;
  }
  try {
    await ewApi('/api/downloads', { method: 'POST', body: item });
    ewToast('已加入下载队列');
    EW.view = 'queue';
    await ewLoadQueue();
  } catch (e) {
    ewToast('加入失败：' + e.message, 'err');
  }
  ewRender();
}

function ewResultCard(it) {
  const lic = it.license || '许可未标注';
  const licCls = /公有领域|CC0|PD|public domain/i.test(lic) ? 'ok'
    : (/未标注|未知|混合/.test(lic) ? 'warn' : 'info');
  const thumb = it.thumb || it.thumbnail || it.cover || '';
  const meta = it.meta || {};
  const kindDef = EW_KINDS.find(k => k.id === it.kind) || EW_KINDS[0];
  /* ★ 尺寸 / 类别 / 平台等派生标签 */
  const extra = [];
  if (meta.width && meta.height) extra.push(`${meta.width}×${meta.height}`);
  if (meta.format) extra.push(meta.format);
  if (meta.platform) extra.push(meta.platform);
  if (meta.genre && meta.genre !== '未标注') extra.push(meta.genre);
  if (meta.price) extra.push(meta.price);
  /* ★ 索引跳转的条目 —— 不能点下载，只能跳官网 */
  const isIndex = !it.download_url;
  return `<div class="ew-card">
    ${thumb ? `<div class="ew-thumb"><img src="${ewEsc(thumb)}" alt="" loading="lazy"></div>`
      : `<div class="ew-thumb ew-thumb-ph">${ewIco(kindDef.ico, 26)}</div>`}
    <div class="ew-card-main">
      <div class="ew-card-title" title="${ewEsc(it.title)}">${ewEsc(it.title || '未命名')}</div>
      ${it.authors ? `<div class="ew-card-sub">${ewEsc(it.authors)}</div>` : ''}
      <div class="ew-card-tags">
        <span class="ew-tag ${licCls}">${ewEsc(lic)}</span>
        <span class="ew-tag soft">${ewEsc(it.source_name || it.source || '')}</span>
        ${it.language ? `<span class="ew-tag soft">${ewEsc(it.language)}</span>` : ''}
        ${it.size ? `<span class="ew-tag soft">${ewEsc(it.size_text || it.size)}</span>` : ''}
        ${extra.map(x => `<span class="ew-tag soft">${ewEsc(x)}</span>`).join('')}
        ${isIndex ? '<span class="ew-tag warn">索引跳转</span>' : ''}
      </div>
    </div>
    ${isIndex
      ? (it.url ? `<a class="ew-btn sm" href="${ewEsc(it.url)}" target="_blank" rel="noopener">${ewIco('arrow', 13)} 官网</a>` : '')
      : `<button class="ew-btn pri" onclick='ewDownload(${ewJson(it)})'>${ewIco('download', 14)} 下载</button>`}
  </div>`;
}

function ewJson(o) {
  return ewEsc(JSON.stringify(o)).replace(/'/g, '&#39;');
}

/* ============================================================
 * ★ 网盘资源（mac-gm.com）
 * ============================================================ */
async function ewLoadNetdisk() {
  try {
    const p = new URLSearchParams();
    if (EW.q.trim()) p.set('q', EW.q.trim());
    if (EW.nd.cat) p.set('category', EW.nd.cat);
    p.set('limit', '40');
    p.set('login', 'true');
    const d = await ewApi('/api/netdisk?' + p.toString());
    EW.nd.login = d.login || null;
    EW.nd.catalog = d.catalog || null;
    EW.items = d.items || [];
    EW.errors = d.errors || [];
    if (!EW.items.length) {
      ewToast(EW.errors.length ? '没搜到' : '目录缓存是空的 —— 先跑 tools/macgm_crawl.py',
        'err');
    }
  } catch (e) {
    ewToast('网盘搜索失败：' + e.message, 'err');
  }
  ewRender();
}

/** ★ 取网盘直链 + 提取码（★ 要过一次验证码，★ 所以慢） */
async function ewResolvePan(item) {
  const url = item.url;
  if (!url) { ewToast('这条没有详情页地址', 'err'); return; }
  EW.nd.resolving = url;
  ewRender();
  ewToast('正在取网盘地址（要过一次验证码，请稍候）…');
  try {
    const d = await ewApi('/api/netdisk/resolve?url=' + encodeURIComponent(url));
    EW.nd.pan[url] = d.pan || {};
    ewToast('网盘地址已取到', 'ok');
  } catch (e) {
    EW.nd.pan[url] = { error: e.message };
    ewToast('取不到网盘地址：' + e.message, 'err');
  }
  EW.nd.resolving = '';
  ewRender();
}

function ewPanBox(url) {
  const p = EW.nd.pan[url];
  if (!p) return '';
  if (p.error) {
    return `<div class="ew-pan err"><span class="ew-pan-k">取网盘失败</span>
      <span class="ew-pan-v">${ewEsc(p.error)}</span></div>`;
  }
  const parts = [];
  if (p.pan_host) parts.push(`<span class="ew-pan-k">网盘</span><span class="ew-pan-v">${ewEsc(p.pan_host)}</span>`);
  if (p.pan_url) parts.push(`<span class="ew-pan-k">地址</span>
    <a class="ew-pan-v link" href="${ewEsc(p.pan_url)}" target="_blank" rel="noopener">${ewEsc(String(p.pan_url).slice(0, 72))}</a>`);
  if (p.pan_code) parts.push(`<span class="ew-pan-k">提取码</span><span class="ew-pan-v code">${ewEsc(p.pan_code)}</span>`);
  if (p.zip_code) parts.push(`<span class="ew-pan-k">解压码</span><span class="ew-pan-v code">${ewEsc(p.zip_code)}</span>`);
  if (p.cached) parts.push(`<span class="ew-tag soft">缓存</span>`);
  return `<div class="ew-pan">${parts.join('')}</div>`;
}

/** ★ 网盘结果的卡片（★ 和普通结果不同：★ 没有直链，★ 要先取网盘地址） */
function ewNetdiskCard(it) {
  const meta = it.meta || {};
  const p = EW.nd.pan[it.url];
  const busy = EW.nd.resolving === it.url;
  return `<div class="ew-card">
    ${it.thumb ? `<div class="ew-thumb"><img src="${ewEsc(it.thumb)}" alt="" loading="lazy"></div>`
      : `<div class="ew-thumb ew-thumb-ph">${ewIco('link', 26)}</div>`}
    <div class="ew-card-main">
      <div class="ew-card-title" title="${ewEsc(it.title)}">${ewEsc(it.title || '未命名')}</div>
      <div class="ew-card-tags">
        <span class="ew-tag bad">未经授权 · 需账号</span>
        <span class="ew-tag soft">${ewEsc(meta.category || '')}</span>
        <span class="ew-tag soft">${ewEsc(meta.platform || '')}</span>
        ${meta.points ? `<span class="ew-tag warn">${ewEsc(String(meta.points))} 积分</span>` : ''}
        ${meta.published ? `<span class="ew-tag soft">${ewEsc(meta.published)}</span>` : ''}
      </div>
      ${meta.summary ? `<div class="ew-card-sub">${ewEsc(String(meta.summary).slice(0, 90))}</div>` : ''}
      ${ewPanBox(it.url)}
    </div>
    <div class="ew-card-act">
      <button class="ew-btn sm" onclick="ewResolvePan(${ewJson(it)})" ${busy ? 'disabled' : ''}>
        ${busy ? '取地址中…' : (p ? '重新取地址' : '取网盘地址')}</button>
      <a class="ew-btn sm ghost" href="${ewEsc(it.url)}" target="_blank" rel="noopener">详情</a>
    </div>
  </div>`;
}

/* ============================================================
 * 下载队列
 * ============================================================ */
async function ewLoadQueue() {
  try {
    const d = await ewApi('/api/downloads');
    EW.tasks = d.tasks || [];
  } catch (e) { /* 无 */ }
}

async function ewQueueAction(id, action) {
  try {
    await ewApi(`/api/downloads/${encodeURIComponent(id)}/${action}`, { method: 'POST' });
    await ewLoadQueue();
    ewRender();
  } catch (e) {
    ewToast('操作失败：' + e.message, 'err');
  }
}

function ewTaskRow(t) {
  /* ★ 字段名：★ 后端是 **status**（不是 state）★ 且进度是 **percent**（不是 progress） */
  const pct = Math.max(0, Math.min(100, Number(t.percent || 0)));
  const st = t.status || t.state || 'queued';
  const stCn = { queued: '排队', running: '下载中', done: '完成', error: '失败', failed: '失败', paused: '已暂停', cancelled: '已取消' };
  const stCls = { done: 'ok', error: 'bad', failed: 'bad', running: 'run' };
  const kindDef = EW_KINDS.find(k => k.id === t.kind) || EW_KINDS[0];
  return `<div class="ew-task">
    <span class="ew-task-ico">${ewIco(kindDef.ico, 15)}</span>
    <div class="ew-task-main">
      <div class="ew-task-title">${ewEsc(t.title || '未命名')}</div>
      <div class="ew-task-meta">
        <span class="ew-tag ${stCls[st] || 'soft'}">${ewEsc(stCn[st] || st)}</span>
        <span class="ew-task-src">${ewEsc(t.source_name || t.source || '')}</span>
        ${t.size ? `<span class="ew-task-src">${ewEsc(t.size)}</span>` : ''}
        ${t.attempts > 1 ? `<span class="ew-task-src">第 ${t.attempts} 次尝试</span>` : ''}
        ${t.error ? `<span class="ew-task-err">${ewEsc(t.error)}</span>` : ''}
      </div>
      <div class="ew-bar"><i style="width:${pct}%"></i></div>
    </div>
    <div class="ew-task-act">
      ${st === 'running' || st === 'paused'
        ? `<button class="ew-btn sm" onclick="ewQueueAction('${ewEsc(t.id)}','${st === 'paused' ? 'resume' : 'pause'}')">${st === 'paused' ? '继续' : '暂停'}</button>` : ''}
      ${st === 'error' || st === 'failed' || st === 'cancelled'
        ? `<button class="ew-btn sm" onclick="ewQueueAction('${ewEsc(t.id)}','retry')">重试</button>` : ''}
      <button class="ew-btn sm ghost" onclick="ewQueueAction('${ewEsc(t.id)}','cancel')">取消</button>
    </div>
  </div>`;
}

/* ============================================================
 * 已下载库
 * ============================================================ */
async function ewLoadLibrary() {
  try {
    const d = await ewApi('/api/library');
    EW.lib = d.items || [];
    EW.libStats = d;
  } catch (e) { /* 无 */ }
}

async function ewDelete(path) {
  if (!confirm('删除这个文件？')) return;
  try {
    await ewApi('/api/library/delete', { method: 'POST', body: { path } });
    ewToast('已删除');
    await ewLoadLibrary();
    ewRender();
  } catch (e) {
    ewToast('删除失败：' + e.message, 'err');
  }
}

async function ewToc(path) {
  try {
    const d = await ewApi('/api/library/epub-toc?path=' + encodeURIComponent(path));
    EW.detail = d;
    ewRender();
  } catch (e) {
    ewToast('读取目录失败：' + e.message, 'err');
  }
}

function ewSafetyBadge(s) {
  const lv = String(s || '').toLowerCase();
  const map = {
    safe: ['ok', '安全'], low: ['ok', '安全'], clean: ['ok', '安全'],
    notice: ['warn', '注意'], warn: ['warn', '注意'],
    suspicious: ['bad', '可疑'], medium: ['warn', '可疑'],
    danger: ['bad', '高危'], high: ['bad', '高危'], danger_high: ['bad', '高危'],
  };
  const m = map[lv] || ['soft', s || '未评估'];
  return `<span class="ew-tag ${m[0]}">${ewEsc(m[1])}</span>`;
}

function ewKindLabel(k) {
  const d = EW_KINDS.find(x => x.id === k);
  return d ? d.label : k;
}

function ewLibCard(it) {
  const thumb = it.thumb || it.cover || '';
  /* ★ 安全评级在 safety 子对象里（★ 后端结构：it.safety.{level,score,reasons,checks}） */
  const sf = it.safety || {};
  const reasons = (sf.reasons || it.reasons || []).slice(0, 3);
  const kindDef = EW_KINDS.find(k => k.id === it.kind) || EW_KINDS[0];
  return `<div class="ew-lib">
    ${thumb ? `<div class="ew-lib-thumb"><img src="${ewEsc(thumb)}" alt="" loading="lazy"></div>`
      : `<div class="ew-lib-thumb ew-thumb-ph">${ewIco(kindDef.ico, 24)}</div>`}
    <div class="ew-lib-main">
      <div class="ew-lib-title" title="${ewEsc(it.title)}">${ewEsc(it.title || '未命名')}</div>
      <div class="ew-lib-meta">
        ${ewSafetyBadge(sf.level || it.level || it.safety_level)}
        <span class="ew-tag soft">${ewEsc(ewKindLabel(it.kind))}</span>
        ${it.size ? `<span class="ew-tag soft">${ewEsc(it.size_text || it.size)}</span>` : ''}
        ${it.license ? `<span class="ew-tag soft">${ewEsc(it.license)}</span>` : ''}
        ${it.source_name ? `<span class="ew-tag soft">${ewEsc(it.source_name)}</span>` : ''}
      </div>
      ${reasons.length ? `<div class="ew-lib-reasons">${reasons.map(r =>
        `<span class="ew-reason">${ewEsc(typeof r === 'string' ? r
          : ((r[0] ? r[0] + '：' : '') + (r[1] || r.detail || r.reason || '')))}</span>`).join('')}</div>` : ''}
      ${sf.scanner_note ? `<div class="ew-lib-reasons"><span class="ew-reason">${ewEsc(sf.scanner_note)}</span></div>` : ''}
    </div>
    <div class="ew-lib-act">
      ${it.kind === 'epub' ? `<button class="ew-btn sm" onclick="ewToc('${ewEsc(it.path)}')">目录</button>` : ''}
      <button class="ew-btn sm ghost" onclick="ewDelete('${ewEsc(it.path)}')">删除</button>
    </div>
  </div>`;
}

/* ============================================================
 * 来源与引擎目录
 * ============================================================ */
async function ewLoadDirectory() {
  try {
    const f = EW.dirFilter;
    const p = new URLSearchParams();
    if (f.kind) p.set('kind', f.kind);
    if (f.nature) p.set('nature', f.nature);
    if (f.status) p.set('status', f.status);
    if (f.q) p.set('q', f.q);
    EW.dirData = await ewApi('/api/directory?' + p.toString());
  } catch (e) { /* 无 */ }
}

function ewDirRow(e) {
  const nature = EW_NATURE[e.nature] || ['其他', 'soft'];
  const statusMap = {
    ok: ['ok', '本机可达'], timeout: ['bad', '本机超时'],
    blocked: ['bad', '本机 403'], http_error: ['bad', '有响应但被拒'],
    redirect: ['warn', '跳转可达'],
    refused: ['bad', '连接被拒'], ratelimit: ['warn', '限流 429'],
    needkey: ['warn', '需 key'], closed: ['bad', '站点已关闭'],
    dns: ['bad', 'DNS 解析失败'], reset: ['bad', '连接被重置'],
    server: ['bad', '服务端错误'], notfound: ['bad', '页面不存在'],
    empty: ['warn', '可达但返回空'],
  };
  const st = statusMap[e.status] || ['soft', e.status || '未知'];
  return `<div class="ew-dir">
    <span class="ew-dir-kind">${ewEsc(e.kind_label || e.kind)}</span>
    <div class="ew-dir-main">
      <div class="ew-dir-name">
        ${ewEsc(e.name)}
        <span class="ew-tag ${nature[1]}">${ewEsc(nature[0])}</span>
        <span class="ew-tag ${st[0]}">${ewEsc(st[1])}</span>
        ${e.needs_key ? '<span class="ew-tag warn">需要 key</span>' : ''}
        ${e.direct_download ? '<span class="ew-tag ok">可直连</span>'
                            : '<span class="ew-tag info">仅索引跳转</span>'}
      </div>
      <div class="ew-dir-note">${ewEsc(e.note || '')}</div>
      <div class="ew-dir-meta">
        <span>${ewEsc(e.status_note || '')}</span>
        ${(e.tags || []).map(t => `<span class="ew-tag soft">${ewEsc(t)}</span>`).join('')}
      </div>
    </div>
    <a class="ew-src-link" href="${ewEsc(e.home)}" target="_blank" rel="noopener"
       title="打开官网">${ewIco('arrow', 13)}</a>
  </div>`;
}

/* ============================================================
 * 环境
 * ============================================================ */
async function ewLoadSources() {
  try {
    EW.srcInfo = await ewApi('/api/sources');
  } catch (e) { /* 无 */ }
}

function ewSrcRow(s) {
  const kd = EW_KINDS.find(k => k.id === s.kind);
  const nature = EW_NATURE[s.nature] || null;
  return `<div class="ew-src">
    <span class="ew-src-kind">${ewEsc(kd ? kd.label : s.kind)}</span>
    <div class="ew-src-main">
      <div class="ew-src-name">${ewEsc(s.name)}
        ${s.needs_key ? `<span class="ew-tag warn">${ewEsc(s.key_state || '需要 key')}</span>` : ''}
        ${s.enabled === false ? '<span class="ew-tag bad">已关闭</span>' : ''}
      </div>
      <div class="ew-src-lic">${ewEsc(s.license || '')}</div>
      ${s.note ? `<div class="ew-src-note">${ewEsc(s.note)}</div>` : ''}
    </div>
    ${s.home ? `<a class="ew-src-link" href="${ewEsc(s.home)}" target="_blank" rel="noopener">${ewIco('arrow', 13)}</a>` : ''}
  </div>`;
}

/* ============================================================
 * 渲染
 * ============================================================ */
function ewRender() {
  const root = document.getElementById('ewRoot');
  if (!root) return;
  const t = document.getElementById('ewTitle');
  if (t) t.textContent = EW_VIEWS[EW.view] || EW.view;

  const nav = document.getElementById('ewNav');
  if (nav) {
    nav.innerHTML = Object.keys(EW_VIEWS).map(k =>
      `<button class="ew-nav-i${EW.view === k ? ' on' : ''}" data-view="${k}">
        ${ewIco({ search: 'search', reverse: 'search', queue: 'download',
                 library: 'books',
                 directory: 'compass', env: 'info', settings: 'sliders' }[k] || 'dot', 15)}
        <span>${EW_VIEWS[k]}</span>
        ${k === 'queue' && EW.tasks.length ? `<em class="ew-nav-n">${EW.tasks.length}</em>` : ''}
        ${k === 'library' && EW.lib.length ? `<em class="ew-nav-n">${EW.lib.length}</em>` : ''}
        ${k === 'directory' && EW.dirData.entries ? `<em class="ew-nav-n">${EW.dirData.entries.length}</em>` : ''}
      </button>`).join('');
    nav.querySelectorAll('.ew-nav-i').forEach(b => {
      b.onclick = () => {
        EW.view = b.dataset.view;
        if (EW.view === 'queue') ewLoadQueue();
        if (EW.view === 'library') ewLoadLibrary();
        if (EW.view === 'directory') ewLoadDirectory();
        if (EW.view === 'env') ewLoadSources();
        if (EW.view === 'settings') ewLoadSettings();
        ewRender();
      };
    });
  }

  let body = '';
  if (EW.view === 'search') body = ewViewSearch();
  else if (EW.view === 'reverse') body = ewViewReverse();
  else if (EW.view === 'queue') body = ewViewQueue();
  else if (EW.view === 'library') body = ewViewLibrary();
  else if (EW.view === 'directory') body = ewViewDirectory();
  else if (EW.view === 'settings') body = ewViewSettings();
  else body = ewViewEnv();

  root.innerHTML = body;
  ewBind();
}

function ewBind() {
  const si = document.getElementById('ewKind');
  if (si) si.onchange = () => { EW.kind = si.value; EW.active = {}; ewLoadFilters(EW.kind).then(ewRender); };
  /* ★ mac-gm 设置项绑定 */
  const mgSave = document.getElementById('ewMgSave');
  if (mgSave) mgSave.onclick = ewMgSave;
  const mgLogin = document.getElementById('ewMgLogin');
  if (mgLogin) mgLogin.onclick = ewMgRelogin;
  const mgCrawl = document.getElementById('ewMgCrawl');
  if (mgCrawl) mgCrawl.onclick = () => ewMgCrawl('all');
  const mgBackfill = document.getElementById('ewMgBackfill');
  if (mgBackfill) mgBackfill.onclick = () => ewMgCrawl('backfill');
  const mgBuild = document.getElementById('ewMgBuild');
  if (mgBuild) mgBuild.onclick = ewMgBuild;
  /* ★ 进设置页时若爬虫在跑 ⇒ 开始轮询进度 */
  if (EW.view === 'settings' && EW.mg.progress && EW.mg.progress.running) {
    ewMgPollStart();
  }
  const ss = document.getElementById('ewSrcSel');
  if (ss) {
    ss.innerHTML = '<option value="">全部来源</option>' +
      (EW.srcInfo.sources || []).filter(s => s.kind === EW.kind)
        .map(s => `<option value="${ewEsc(s.id)}">${ewEsc(s.name)}</option>`).join('');
    ss.value = EW.sources;
    ss.onchange = () => { EW.sources = ss.value; };
  }
  if (EW.view === 'reverse') {
    ewLoadReverse();
    const rb = document.getElementById('ewRevBtn');
    if (rb) rb.onclick = () => {
      const inp = document.getElementById('ewRevUrl');
      EW.reverseUrl = inp ? inp.value.trim() : '';
      ewRender();
    };
  }
  const sb = document.getElementById('ewSearchBtn');
  if (sb) sb.onclick = () => ewSearch(false);
  const bb = document.getElementById('ewBrowseBtn');
  if (bb) bb.onclick = () => ewSearch(true);
  const inp = document.getElementById('ewQ');
  if (inp) {
    inp.value = EW.q;
    inp.onkeydown = (e) => { if (e.key === 'Enter') { EW.q = inp.value; ewSearch(false); } };
  }
  /* ★ 筛选下拉 */
  document.querySelectorAll('[data-ew-filter]').forEach(sel => {
    sel.onchange = () => {
      const key = sel.dataset.ewFilter;
      EW.active[key] = sel.value;
      ewRender();
    };
  });
  const rc = document.getElementById('ewResetFilter');
  if (rc) rc.onclick = () => { EW.active = {}; ewRender(); };
  /* ★ 目录筛选 */
  const dk = document.getElementById('ewDirKind');
  if (dk) dk.onchange = () => { EW.dirFilter.kind = dk.value; ewLoadDirectory().then(ewRender); };
  const dn = document.getElementById('ewDirNature');
  if (dn) dn.onchange = () => { EW.dirFilter.nature = dn.value; ewLoadDirectory().then(ewRender); };
  const dq = document.getElementById('ewDirQ');
  if (dq) {
    dq.value = EW.dirFilter.q || '';
    dq.onkeydown = (e) => {
      if (e.key === 'Enter') { EW.dirFilter.q = dq.value; ewLoadDirectory().then(ewRender); }
    };
  }
  const cl = document.getElementById('ewCloseDetail');
  if (cl) cl.onclick = () => { EW.detail = null; ewRender(); };
}

/* ---------- 筛选器渲染 ---------- */
function ewSel(key, label, list, activeVal) {
  if (!list || !list.length) return '';
  const opts = list.map(o =>
    `<option value="${ewEsc(o.id)}" ${o.id === activeVal ? 'selected' : ''}>${ewEsc(o.label)}</option>`
  ).join('');
  return `<label class="ew-fld"><span>${ewEsc(label)}</span>
    <select class="ew-sel" data-ew-filter="${key}">
      <option value="">全部</option>${opts}
    </select></label>`;
}

/* ================================================================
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
          ${ewIco('link', 14)} 打开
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

function ewViewSearch() {
  const o = EW.filterOpts || {};
  const a = EW.active || {};
  const isNd = EW.kind === 'netdisk';
  /* ★ 各类型的筛选维度（★ 用户诉求：壁纸要有尺寸 + 类别 + 排序） */
  let flds = '';
  if (isNd) {
    flds = ewNdCatBar();
  } else if (EW.kind === 'image') {
    flds += ewSel('size', '尺寸', o.sizes, a.size);
    flds += ewSel('category', '类别', o.categories, a.category);
    flds += ewSel('sort', '排序', o.sorts, a.sort);
    flds += ewSel('color', '颜色', o.colors, a.color);
  } else if (EW.kind === 'epub') {
    flds += ewSel('category', '分类', o.categories, a.category);
    flds += ewSel('language', '语言', o.languages, a.language);
    flds += ewSel('format', '格式', o.formats, a.format);
  } else if (EW.kind === 'document') {
    flds += ewSel('category', '分类', o.categories, a.category);
    flds += ewSel('format', '格式', o.formats, a.format);
  } else if (EW.kind === 'software' || EW.kind === 'game') {
    flds += ewSel('platform', '平台', o.platforms, a.platform);
    flds += ewSel('category', '类型', o.categories, a.category);
    flds += ewSel('license', '授权', o.licenses, a.license);
    flds += ewSel('format', '格式', o.formats, a.format);
  } else if (EW.kind === 'music') {
    flds += ewSel('genre', '流派', o.genres, a.genre);
    flds += ewSel('license', '授权', o.licenses, a.license);
    flds += ewSel('format', '格式', o.formats, a.format);
  }

  const hasFilter = Object.keys(a).length > 0;
  const lg = EW.nd.login;
  return `<div class="ew-search">
    <div class="ew-search-bar">
      <div class="ew-kind">
        ${EW_KINDS.map(k => `<button class="ew-kind-i${EW.kind === k.id ? ' on' : ''}"
          onclick="ewKindChange('${k.id}')">
          ${ewIco(k.ico, 15)} ${ewEsc(k.label)}
        </button>`).join('')}
      </div>
    </div>
    <div class="ew-search-bar">
      <input id="ewQ" class="ew-inp" placeholder="关键词（也可以留空直接浏览）" value="${ewEsc(EW.q)}">
      ${isNd ? '' : `<select id="ewSrcSel" class="ew-sel"></select>`}
      <button id="ewSearchBtn" class="ew-btn pri">${ewIco('search', 14)} 搜索</button>
      <button id="ewBrowseBtn" class="ew-btn">${ewIco('compass', 14)} 浏览</button>
    </div>
    ${isNd ? ewNdStatusBar() : ''}
    ${flds ? `<div class="ew-filters">
      ${flds}
      ${hasFilter ? `<button id="ewResetFilter" class="ew-btn sm ghost">清空筛选</button>` : ''}
    </div>` : ''}
    ${EW.errors && EW.errors.length ? `<div class="ew-warn">
      ${ewIco('warning', 14)} 部分来源本次不可达：${EW.errors.map(e => ewEsc(typeof e === 'string' ? e : (e.reason || e.source || JSON.stringify(e)))).join('、')}
    </div>` : ''}
    ${EW.busy ? `<div class="ew-empty">搜索中…</div>` : ''}
    ${!EW.busy && EW.items.length ? `<div class="ew-results">
      ${EW.items.map(isNd ? ewNetdiskCard : ewResultCard).join('')}
    </div>` : ''}
    ${!EW.busy && !EW.items.length && !EW.errors.length ? `<div class="ew-empty">
      <div class="ew-empty-ico">${ewIco('compass', 28)}</div>
      <div>输入关键词搜索，或点「浏览」直接看这个类别的全部结果</div>
      <div class="ew-empty-s">每条结果都带许可标注与来源性质；下载前请留意「未经授权」标记</div>
    </div>` : ''}
  </div>`;
}

/* ★ 网盘：登录状态条 */
function ewNdStatusBar() {
  const lg = EW.nd.login;
  const ct = EW.nd.catalog;
  if (!lg && !ct) return '';
  const loginTag = !lg ? ''
    : (lg.logged_in
      ? `<span class="ew-tag ok">已登录${lg.vip ? ' · ' + ewEsc(lg.vip) : ''}</span>`
      : `<span class="ew-tag warn">未登录</span>`);
  const catTag = ct ? `<span class="ew-tag">目录 ${ct.total} 条 / ${ct.categories} 分类</span>` : '';
  const ptTag = lg && lg.points ? `<span class="ew-tag soft">积分 ${ewEsc(String(lg.points))}</span>` : '';
  return `<div class="ew-nd-bar">
    ${loginTag}${catTag}${ptTag}
    <span class="ew-nd-note">★ 网盘链接需过一次校验（会比较慢）；★ 未经授权 · 需账号；
      ★ 落点是百度网盘（带提取码）</span>
  </div>`;
}

/* ★ 网盘：分类选择 */
function ewNdCatBar() {
  const ct = EW.nd.catalog;
  if (!ct || !ct.by_category) return '';
  const labels = ct.labels || {};
  const opts = Object.entries(ct.by_category)
    .sort((a, b) => b[1] - a[1])
    .map(([k, n]) => `<button class="ew-nd-cat${EW.nd.cat === k ? ' on' : ''}"
      onclick="ewNdCat('${k}')">${ewEsc(labels[k] || k)}<em>${n}</em></button>`)
    .join('');
  return `<div class="ew-nd-cats">
    <button class="ew-nd-cat${EW.nd.cat === '' ? ' on' : ''}"
      onclick="ewNdCat('')">全部<em>${ct.total}</em></button>
    ${opts}</div>`;
}

function ewViewQueue() {
  const done = EW.tasks.filter(t => (t.status || t.state) === 'done');
  const run = EW.tasks.filter(t => ['running', 'queued', 'paused'].includes(t.status || t.state));
  return `<div class="ew-queue">
    <div class="ew-sec-h">进行中 <span class="ew-n">${run.length}</span></div>
    ${run.length ? run.map(ewTaskRow).join('') : '<div class="ew-empty sm">没有进行中的任务</div>'}
    <div class="ew-sec-h">已完成 <span class="ew-n">${done.length}</span></div>
    ${done.length ? done.map(ewTaskRow).join('') : '<div class="ew-empty sm">还没有完成的下载</div>'}
    <div class="ew-note">
      ${ewIco('shield', 14)} 下载完成后会做一次**静态初检**（文件头类型 / 压缩炸弹 /
      路径穿越 / 脚本条目 / 超大文件）。★ 那只是静态初检，**不是杀毒结果**。
      扫描 → 建议 → 执行三层确认依然有效，下载不会自动开始。
    </div>
  </div>`;
}

function ewViewLibrary() {
  const s = EW.libStats || {};
  let detail = '';
  if (EW.detail) {
    const ch = EW.detail.chapters || EW.detail.toc || [];
    detail = `<div class="ew-detail">
      <div class="ew-detail-h">
        <span>${ewIco('books', 15)} ${ewEsc(EW.detail.title || '目录')}</span>
        <button id="ewCloseDetail" class="ew-btn sm ghost">关闭</button>
      </div>
      <div class="ew-detail-list">
        ${ch.length ? ch.map((c, i) =>
          `<div class="ew-ch"><span class="ew-ch-i">${i + 1}</span><span>${ewEsc(c.title || c.name || '')}</span></div>`).join('')
          : '<div class="ew-empty sm">没解析到章节</div>'}
      </div>
    </div>`;
  }
  return `<div class="ew-lib-wrap">
    <div class="ew-lib-stats">
      <span class="ew-tag">共 ${s.total || 0}</span>
      <span class="ew-tag">电纸书 ${s.epub_count || 0}</span>
      <span class="ew-tag">图片 ${s.image_count || 0}</span>
      <span class="ew-tag">资料 ${s.document_count || 0}</span>
      <span class="ew-tag">软件 ${s.software_count || 0}</span>
      <span class="ew-tag">游戏 ${s.game_count || 0}</span>
      <span class="ew-tag">音乐 ${s.music_count || 0}</span>
      <span class="ew-tag soft">${ewEsc(s.data_dir || '')}</span>
    </div>
    ${detail}
    ${EW.lib.length ? `<div class="ew-libs">${EW.lib.map(ewLibCard).join('')}</div>`
      : `<div class="ew-empty"><div class="ew-empty-ico">${ewIco('books', 28)}</div>
         <div>还没有下载任何文件</div>
         <div class="ew-empty-s">去「搜索与浏览」找一本公版书试试</div></div>`}
  </div>`;
}

function ewViewDirectory() {
  const d = EW.dirData || {};
  const st = d.stats || {};
  const natureOpts = (d.natures || []).map(n =>
    `<option value="${ewEsc(n.id)}" ${EW.dirFilter.nature === n.id ? 'selected' : ''}>${ewEsc(n.label)}</option>`
  ).join('');
  const kindOpts = (d.kinds || []).map(k =>
    `<option value="${ewEsc(k.id)}" ${EW.dirFilter.kind === k.id ? 'selected' : ''}>${ewEsc(k.label)}</option>`
  ).join('');
  return `<div class="ew-dir-wrap">
    <div class="ew-lib-stats">
      <span class="ew-tag">共 ${st.total || 0} 条源与搜索引擎</span>
      <span class="ew-tag ok">本机可达 ${st.reachable || 0}</span>
      <span class="ew-tag warn">需 key ${st.needs_key || 0}</span>
      <span class="ew-tag bad">未经授权 ${st.unlicensed || 0}</span>
      <span class="ew-tag info">仅索引跳转 ${st.index_only || 0}</span>
    </div>
    <div class="ew-dir-bar">
      <select id="ewDirKind" class="ew-sel"><option value="">全部类型</option>${kindOpts}</select>
      <select id="ewDirNature" class="ew-sel"><option value="">全部性质</option>${natureOpts}</select>
      <input id="ewDirQ" class="ew-inp" placeholder="按名称 / 说明过滤">
    </div>
    <div class="ew-note">
      ${ewIco('shield', 14)} ★ <b>来源性质说明</b>：<b>官方</b> = 站点自营；
      <b>公开授权</b> = 公有领域 / CC / 开源 / 免费；
      <b>索引跳转</b> = 只给搜索入口，不代下载、不托管文件；
      <b>需 key</b> = 要申请 API key；
      <b>未经授权</b> = 内容多在版权保护下，★ 这里只做索引跳转，<b>绝不标成官方 / 正版</b>。
    </div>
    <div class="ew-red">
      ${(d.red_lines || []).map(r => `<div class="ew-red-i">
        <span class="ew-red-t">${ewEsc(r.title)}</span>
        <span class="ew-red-d">${ewEsc(r.detail)}</span>
      </div>`).join('')}
    </div>
    <div class="ew-dirs">${(d.entries || []).map(ewDirRow).join('')}</div>
    ${!(d.entries || []).length ? '<div class="ew-empty sm">没有匹配的条目</div>' : ''}
  </div>`;
}

function ewViewEnv() {
  const l = EW.srcInfo.limits || {};
  return `<div class="ew-env">
    <div class="ew-sec-h">已接入的源（可直连下载的那些）</div>
    <div class="ew-srcs">${(EW.srcInfo.sources || []).map(ewSrcRow).join('')}</div>
    <div class="ew-sec-h">安全检查</div>
    <div class="ew-note">
      ${ewIco('shield', 14)} ${ewEsc(EW.srcInfo.scanner_note || '本模块只做静态检查')}
    </div>
    <div class="ew-limits">
      ${[['EPUB 上限', l.epub_max_mb + ' MB'], ['图片上限', l.image_max_mb + ' MB'],
         ['压缩炸弹比', l.zip_bomb_ratio], ['解压上限', l.zip_max_uncompressed_mb + ' MB'],
         ['条目数上限', l.zip_max_entries]].map(x =>
        `<div class="ew-limit"><span>${ewEsc(x[0])}</span><b>${ewEsc(String(x[1] ?? '—'))}</b></div>`).join('')}
    </div>
    <div class="ew-sec-h">外部扫描器</div>
    <div class="ew-note">
      ${(EW.srcInfo.scanners || []).length
        ? '环境里检测到：' + EW.srcInfo.scanners.map(ewEsc).join('、') + '（本模块未调用它们）'
        : '环境里没有 clamav / yara —— 这里的判断只是初级静态检查，不是杀毒结果'}
    </div>
    <div class="ew-sec-h">来源与引擎目录</div>
    <div class="ew-note">
      完整的 ${ewEsc(String(EW.srcInfo.directory_total || 0))} 条源与搜索引擎目录
      （含性质标记 / 需 key / 可直连 / 本机实测状态）在
      「来源与引擎」页签里。
    </div>
  </div>`;
}

/* ============================================================
 * ★ mac-gm 账号 / 目录设置（★ 2026-12-07 新增）
 * ============================================================ */
async function ewLoadSettings() {
  try {
    const [acct, cat] = await Promise.all([
      ewApi('/api/macgm/account'),
      ewApi('/api/macgm/catalog'),
    ]);
    EW.mg.account = acct;
    EW.mg.catalog = cat;
  } catch (e) { /* 无 */ }
  try { EW.mg.progress = await ewApi('/api/macgm/crawl/progress'); }
  catch (e) { /* 无 */ }
}

/* ★ 轮询爬取进度（★ 只在爬虫在跑时轮询） */
function ewMgPollStart() {
  if (EW.mg.pollTimer) return;
  EW.mg.pollTimer = setInterval(async () => {
    if (EW.view !== 'settings') { ewMgPollStop(); return; }
    try {
      EW.mg.progress = await ewApi('/api/macgm/crawl/progress');
      const cat = await ewApi('/api/macgm/catalog');
      EW.mg.catalog = cat;
    } catch (e) { /* 无 */ }
    if (!(EW.mg.progress && EW.mg.progress.running)) {
      ewMgPollStop();
      /* ★ 跑完刷新一次目录视图 */
      try { EW.dirData = await ewApi('/api/directory'); } catch (e) { /* 无 */ }
    }
    ewRender();
  }, 3000);
}

function ewMgPollStop() {
  if (EW.mg.pollTimer) { clearInterval(EW.mg.pollTimer); EW.mg.pollTimer = 0; }
}

function ewViewSettings() {
  const a = EW.mg.account || {};
  const c = EW.mg.catalog || {};
  const p = EW.mg.progress || {};
  const running = !!p.running;
  const pagesTotal = p.pages_total || 0;
  const pagesDone = p.pages_done || 0;
  const pct = pagesTotal ? Math.round(pagesDone * 100 / pagesTotal) : 0;
  const logLines = (p.log || []).slice(-14);
  return `<div class="ew-settings">
    <div class="ew-sec-h">mac-gm 账号</div>
    <div class="ew-note">
      ${ewIco('shield', 14)} 密码只写进本机 <code>data/.env</code>（权限 600），
      接口**不回显明文**，这里只显示掩码。
    </div>
    <div class="ew-form">
      <label class="ew-field">
        <span>用户名</span>
        <input id="ewMgUser" type="text" autocomplete="off"
               placeholder="mac-gm 账号" value="${ewEsc(a.user || '')}">
      </label>
      <label class="ew-field">
        <span>密码</span>
        <input id="ewMgPass" type="password" autocomplete="new-password"
               placeholder="${a.has_password ? '已配置（' + (a.password_masked || '••••') + '）· 留空不改' : '输入密码'}">
      </label>
      <div class="ew-form-row">
        <button class="ew-btn" id="ewMgSave">${ewIco('check', 14)} 保存</button>
        <button class="ew-btn" id="ewMgLogin">${ewIco('users', 14)} 重新登录</button>
        <span class="ew-form-note" id="ewMgMsg">${ewEsc(a.has_account
          ? '账号已配置' : '还没配账号')}${a.env_perm ? ' · .env 权限 ' + ewEsc(a.env_perm) : ''}</span>
      </div>
    </div>

    <div class="ew-sec-h">mac-gm 目录</div>
    <div class="ew-limits">
      <div class="ew-limit"><span>目录条目</span><b>${ewEsc(String(c.total || 0))}</b></div>
      <div class="ew-limit"><span>分类数</span><b>${ewEsc(String(c.categories || 0))}</b></div>
      <div class="ew-limit"><span>爬取时间</span><b>${ewEsc(c.crawled_at || '—')}</b></div>
      <div class="ew-limit"><span>补漏进度</span><b>${ewEsc(String(c.backfill_done || 0))} / ${ewEsc(String(c.backfill_total || 0))}</b></div>
    </div>
    <div class="ew-form-row">
      <button class="ew-btn" id="ewMgCrawl"${running ? ' disabled' : ''}>
        ${ewIco('refresh', 14)} ${running ? '正在爬取…' : '重新爬取（全部分类）'}
      </button>
      <button class="ew-btn" id="ewMgBackfill"${running ? ' disabled' : ''}>
        ${ewIco('download', 14)} 只补漏（按 sitemap）
      </button>
      <button class="ew-btn" id="ewMgBuild">${ewIco('files', 14)} 生成目录文件</button>
    </div>
    <div class="ew-note">
      ${ewIco('info', 14)} 爬取在**后台**跑（★ 串行 + 每页间隔 2.5 秒 + 分类间多歇），
      ★ 遇到 403 会**停下冷却 10 分钟**而不是硬冲。★ 中途断掉可以直接再点一次，
      ★ 它会**接着上次**继续（★ 不从头再来）。
    </div>
    ${running ? `<div class="ew-progress">
      <div class="ew-progress-bar"><i style="width:${pct}%"></i></div>
      <div class="ew-progress-txt">
        ${ewIco('refresh', 13)} 分类 ${ewEsc(String(p.cats_done || 0))} / ${ewEsc(String(p.cats_total || 0))}
        · 页 ${ewEsc(String(pagesDone))} / ${ewEsc(String(pagesTotal))}
        · 已耗时 ${ewEsc(String(p.elapsed_s || 0))} 秒
        ${p.blocked ? ' · <b>被限流冷却中</b>' : ''}
      </div>
    </div>` : ''}
    ${logLines.length ? `<pre class="ew-log">${logLines.map(ewEsc).join('\n')}</pre>` : ''}
  </div>`;
}

async function ewMgSave() {
  const u = document.getElementById('ewMgUser');
  const p = document.getElementById('ewMgPass');
  const msg = document.getElementById('ewMgMsg');
  try {
    const r = await ewApi('/api/macgm/account', {
      method: 'POST',
      body: JSON.stringify({ user: u ? u.value : '', password: p ? p.value : '' }),
    });
    EW.mg.account = r.account;
    if (msg) msg.textContent = '已保存（★ 密码不回显）';
    if (p) p.value = '';
    ewToast('账号已保存', 'ok');
    ewRender();
  } catch (e) {
    if (msg) msg.textContent = '保存失败：' + (e.message || e);
    ewToast('保存失败', 'bad');
  }
}

async function ewMgRelogin() {
  const msg = document.getElementById('ewMgMsg');
  if (msg) msg.textContent = '正在登录（★ 要过验证码，★ 请稍候）…';
  try {
    const r = await ewApi('/api/macgm/relogin', { method: 'POST' });
    if (msg) msg.textContent = r.message || (r.ok ? '已登录' : '未登录');
    ewToast(r.ok ? '登录成功' : '登录失败', r.ok ? 'ok' : 'bad');
  } catch (e) {
    if (msg) msg.textContent = '登录失败：' + (e.message || e);
    ewToast('登录失败', 'bad');
  }
}

async function ewMgCrawl(mode) {
  try {
    const r = await ewApi('/api/macgm/crawl', {
      method: 'POST', body: JSON.stringify({ mode: mode }),
    });
    if (!r.ok) { ewToast(r.message || '启动失败', 'bad'); return; }
    ewToast(r.message || '已开始', 'ok');
    ewMgPollStart();
    ewRender();
  } catch (e) {
    ewToast('启动失败：' + (e.message || e), 'bad');
  }
}

async function ewMgBuild() {
  try {
    const r = await ewApi('/api/macgm/catalog/build', { method: 'POST' });
    ewToast('已生成：' + ((r.result && r.result.total) || 0) + ' 条', 'ok');
    ewLoadSettings().then(ewRender);
  } catch (e) {
    ewToast('生成失败：' + (e.message || e), 'bad');
  }
}

/* ============================================================
 * 启动
 * ============================================================ */
async function ewBoot() {
  ewLoadSources();
  ewLoadQueue();
  ewLoadFilters(EW.kind);
  ewRender();
  setInterval(() => {
    if (EW.view === 'queue') { ewLoadQueue().then(ewRender); }
  }, 2500);
}

window.EW = EW;
window.ewSearch = ewSearch;
window.ewDownload = ewDownload;
window.ewQueueAction = ewQueueAction;
window.ewDelete = ewDelete;
window.ewToc = ewToc;
window.ewRender = ewRender;
window.ewLoadFilters = ewLoadFilters;
window.ewKindChange = ewKindChange;
window.ewLoadNetdisk = ewLoadNetdisk;
window.ewResolvePan = ewResolvePan;
window.ewNdCat = ewNdCat;
window.ewBoot = ewBoot;

document.addEventListener('DOMContentLoaded', () => setTimeout(ewBoot, 40));
