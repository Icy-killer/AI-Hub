/* ============================================================
   贾虎 AI 工作台 · 前端逻辑 v2
   原生 JS，零依赖，零构建。全中文。
   ============================================================ */

/* ★★ 2026-12-07：★ 平台文案适配（★ 随系统切换）
 * ★ macOS → 「在访达中显示」；★ Windows → 「在我的电脑中显示」；★ Linux → 「在文件管理器中显示」
 * ★ 前端不再写死任何平台名词，★ 全部走这里。 */
function plat() {
  return State.platform || { os: 'mac', os_label: 'macOS',
    reveal_verb: '在访达中显示', reveal_short: '访达',
    file_manager: '访达', home: '/', sep: '/', user: '' };
}
function revealVerb() { return plat().reveal_verb || '在文件管理器中显示'; }
function fileManager() { return plat().file_manager || '文件管理器'; }
function osLabel() { return plat().os_label || ''; }

const State = {
  platform: null,     /* ★ 2026-12-07 平台信息（★ 文案随系统变） */
  promptLib: null,   /* ★ 视频提示词库 */
  permissions: null, /* ★ 权限体检 */
  permHint: null,    /* ★ 权限设置步骤 */
  permScript: null,  /* ★ 一键权限脚本（2026-12-07） */
  permRequest: null,  /* ★ 申请权限结果（2026-12-07） */
  backups: [],
  backupOpts: {},
  backupDiff: null,
  backupDir: '',          /* ★ 由 /api/backup/list 返回的真实目录填 */
  backupServices: [],     /* ★ 可勾选的服务清单（/api/backup/services） */
  backupSel: {},          /* ★ key -> 是否勾选 */
  backupEst: 0,           /* ★ 当前勾选的总体积（字节） */
  backupJob: null,        /* ★ 打包进度 {progress,message,status} */
  backupPoller: null,     /* ★ 轮询定时器 */
  registry: null,
  tiers: null,
  status: null,
  view: 'today',
  detailApp: null,
  events: [],
  backups: [],
  aiHealth: [],
  aiConfig: null,
  aiTypes: {},
  settings: null,
  busy: new Set(),
  collapsed: new Set(['all']),   // 默认折叠「全部应用」，避免和「正在运行」重复
  pollTimer: null,
  stageApp: null,
  aiTab: 'engines',
  loading: false,
  // ★ 个人档案（全局唯一，各模块共享）
  profile: null,
  profileMemories: [],
  profileDomains: [],
  profileTab: 'basic',
  // ★ 登录中心（设置页新页签）
  clearPlan: null,          /* ★ 2026-12-08：★ 清空历史的预览清单 */
  settingsTab: 'ai',        /* 设置页当前页签 */
  // ★ 长期记忆（★ 2026-12-07 工作台级 · 对话自我沉淀）
  longterm: null,           /* /api/longterm 返回 */
  longtermFilter: 'all',    /* all / enabled / disabled / conflict */
  longtermContext: null,    /* /api/longterm/context —— 看模型到底看到了什么 */
  longtermShowContext: false,
};

/* ---------------- 工具 ---------------- */

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const ct = res.headers.get('content-type') || '';
  const data = ct.includes('json') ? await res.json() : await res.text();
  if (!res.ok) {
    const msg = (data && data.detail) ? data.detail
              : (data && data.error) ? data.error : `HTTP ${res.status}`;
    throw new Error(typeof msg === 'string' ? msg : JSON.stringify(msg));
  }
  return data;
}

function toast(msg, kind = '') {
  const el = document.createElement('div');
  el.className = 'toast' + (kind ? ' ' + kind : '');
  el.textContent = msg;
  $('#toasts').appendChild(el);
  setTimeout(() => {
    el.style.transition = 'opacity .28s, transform .28s';
    el.style.opacity = '0';
    el.style.transform = 'translateY(-10px)';
    setTimeout(() => el.remove(), 300);
  }, kind === 'err' ? 4800 : 2800);
}

function fmtSize(n) {
  if (n === null || n === undefined) return '—';
  if (!n) return '0 B';
  if (n < 1024) return n + ' B';
  if (n < 1024 * 1024) return (n / 1024).toFixed(1) + ' KB';
  if (n < 1024 ** 3) return (n / 1024 / 1024).toFixed(1) + ' MB';
  return (n / 1024 ** 3).toFixed(2) + ' GB';
}

function fmtTime(ts) {
  if (!ts) return '—';
  return String(ts).slice(5, 16);
}

const STATE_TEXT = {
  running: '运行中', stopped: '未运行', failed: '启动失败',
  degraded: '降级运行', unknown: '未知',
};
const KIND_TEXT = {
  service: '本地服务', page: '网页', native: '桌面应用', module: '内置模块',
};
const CATEGORY_TEXT = {
  today: '今天', work: '工作', life: '生活', invest: '投资',
  creation: '创作', media: '影音', system: '系统',
};

/* ---------------- 图标 ---------------- */

/* ★ 2026-12-04：给静态 HTML 里的图标按钮填上扁平 SVG */
function paintStaticIcons() {
  const dc = document.getElementById('detailClose');
  if (dc && !dc.querySelector('svg')) dc.innerHTML = iconSvg('x', 14);
  /* ★ 所有 data-icon="key" 的静态占位 → 填扁平 SVG */
  document.querySelectorAll('[data-icon]').forEach(el => {
    if (!el.querySelector('svg')) el.innerHTML = iconSvg(el.dataset.icon, 15);
  });
}

/* ★ 2026-12-04：emoji → 扁平单色 SVG。
   原来用 emoji（💼🌿📈…），在 macOS 上被系统渲染成 **Apple 立体拟物图标**
   （有高光、有阴影、有渐变）—— 这就是用户说的「iPhone 化感觉」。
   → 改用 24×24 stroke-only 的内联 SVG，跨平台完全一致，且永远扁平。 */
function iconHtml(appId, fallbackEmoji, cls) {
  /* ★★ 2026-12-04 简笔 SVG 图标优先
     ------------------------------------------------------------
     用户原话：「各个服务的图标风格明显不同…把整个图表全面简笔化，
     不过设计感要更强一些」

     现状：图标是 ComfyUI 生成 + rembg 抠图的 PNG
       → 每个服务风格都不一样（颜色数 36~153，有的渐变拟物）
       → 占框率只有 40%~70%，四周留白多

     做法：新增 `v5-app-icons.js`（16 个服务的**单色描边 SVG**）
       → 优先用 SVG（单色 currentColor，自动适配明暗主题）
       → SVG 没有就回落 PNG，再回落 emoji
     */
  if (window.APP_ICONS && window.APP_ICONS[appId]) {
    const svg = window.appIconSvg
      ? window.appIconSvg(appId, 116)
      : window.APP_ICONS[appId];
    return `<span class="app-svg-icon ${cls || ''}" aria-hidden="true">${svg}</span>`;
  }
  const ic = (State.registry?.icons || {})[appId];
  if (ic && ic.type === 'file') {
    return `<img src="${esc(ic.value)}" alt="" class="${cls || ''}" loading="lazy">`;
  }
  const key = iconKeyFromEmoji(fallbackEmoji || 'package');
  return `<span class="fallback ${cls || ''}">${iconSvg(key, 34)}</span>`;
}

function bannerHtml(appId) {
  const b = (State.registry?.banners || {})[appId];
  return b ? `<img class="app-poster-img" src="${esc(b)}" alt="" loading="lazy">` : '';
}

/* ============================================================
   v5 · 模块海报图
   —— 每个模块一张高清氛围图，作为卡片的底层视觉
   —— 放 /assets/bg/<module>.jpg，由 install_bg.py 生成
   ============================================================ */
const MODULE_POSTER = {
  plant: 'plant', trader: 'trading', trading: 'trading',
  health: 'health', schedule: 'schedule', finance: 'finance',
  travel: 'travel', fortune: 'fortune', news: 'news',
  meeting: 'meeting', imagegen: 'imagegen', manju: 'manju',
  handwriting: 'handwriting', lottery: 'lottery',
};

/** 工作台自己的背景图（抽象智能中枢） */
const HUB_BG = '/assets/bg/hub.jpg';

function posterHtml(appId) {
  const key = MODULE_POSTER[appId];
  if (!key) return '';
  return `<img class="app-poster-img" src="/assets/bg/${key}.jpg"
    alt="" loading="lazy" onerror="this.remove()">`;
}

/* ---------------- 数据加载 ---------------- */

async function loadRegistry() {
  State.registry = await api('/api/registry');
  /* ★ 2026-12-05：档位总览（失败不影响主页） */
  try { State.tiers = await api('/api/tiers'); } catch (e) { State.tiers = null; }
  /* ★ 2026-12-05：视频提示词库（风格 / 景别 / 素材库） */
  try { await loadPromptLibrary(); } catch (e) { State.promptLib = null; }
  $('#hubVersion').textContent = 'v' + (State.registry.version || '1');
}
async function loadStatus() { State.status = await api('/api/status'); }
async function loadEvents() {
  const d = await api('/api/events?limit=40');
  State.events = d.events || [];
}
/* ================================================================
   备份 · 迁移相关动作（2026-12-04）
   ================================================================ */

/** 打开备份目录（访达 / 文件管理器）。 */
async function openBackupDir() {
  try {
    const r = await api('/api/backup/open-dir', { method: 'POST', body: {} });
    toast('已打开：' + (r.dir || State.backupDir), 'ok');
  } catch (e) {
    toast('打开失败：' + e.message, 'err');
    // 兜底：把路径显示出来让用户自己复制
    const el = $('#bkDirPath');
    if (el) { el.style.outline = '2px solid var(--ui-err-text)'; }
  }
}

/** 复制备份目录路径。 */
async function copyBackupDir() {
  const dir = State.backupDir || '';
  if (!dir) { toast('还没读到目录路径', 'err'); return; }
  try {
    await navigator.clipboard.writeText(dir);
    toast('路径已复制', 'ok');
  } catch (e) {
    // 兜底：选中文字让用户自己复制
    const el = $('#bkDirPath');
    if (el) {
      const r = document.createRange();
      r.selectNodeContents(el);
      const sel = window.getSelection();
      sel.removeAllRanges(); sel.addRange(r);
    }
    toast('已选中路径，按 ⌘C 复制', 'ok');
  }
}

/** 上传备份包并还原（搬到新电脑后的主路径）。 */
function uploadBackupRestore() {
  const inp = $('#bkUploadInput');
  if (!inp) { toast('上传控件缺失', 'err'); return; }
  inp.value = '';
  inp.onchange = async () => {
    const f = inp.files && inp.files[0];
    if (!f) return;
    if (!/\.zip$/i.test(f.name)) { toast('请选 .zip 备份包', 'err'); return; }
    const mb = (f.size / 1048576).toFixed(0);
    if (!confirm(`用「${f.name}」（${mb}MB）还原？\n\n`
      + '· 会覆盖当前工作台的数据和代码\n'
      + '· 还原前会自动留一份回滚快照\n'
      + '· 建议先关掉正在跑的模块服务')) {
      return;
    }
    const fd = new FormData();
    fd.append('file', f);
    toast('上传中…（大文件可能要几分钟）');
    try {
      const r = await fetch('/api/backup/upload/restore', { method: 'POST', body: fd });
      const j = await r.json();
      if (!r.ok || j.ok === false) {
        throw new Error((j.detail && (j.detail.message || j.detail)) || ('HTTP ' + r.status));
      }
      toast('还原完成，正在重载…', 'ok');
      setTimeout(() => location.reload(), 1600);
    } catch (e) {
      toast('还原失败：' + e.message, 'err');
    }
  };
  inp.click();
}

/** 从任意路径还原（包已经在磁盘上，但不在 backups/ 目录里）。 */
async function restoreFromPath() {
  const dir = State.backupDir || '';
  const input = prompt(
    '输入备份包（.zip）的完整路径：\n\n'
    + '例如：/Users/你的名字/Downloads/aihub-backup-20261204-083749.zip\n\n'
    + '留空则还原「' + dir + '」里最新的那个包。',
    dir ? dir + '/' : '');
  if (input === null) return;
  const path = input.trim();
  const body = path ? { path } : {};
  try {
    const r = await api('/api/backup/restore-from-path', { method: 'POST', body });
    toast('还原完成：' + (r.filename || '已从路径还原'), 'ok');
    setTimeout(() => location.reload(), 1600);
  } catch (e) {
    toast('还原失败：' + e.message, 'err');
  }
}

/** 弹出一键还原脚本。 */
async function showRestoreScript() {
  const box = $('#bkScriptBox');
  try {
    const r = await api('/api/backup/restore-script');
    const txt = r.script || r.content || '';
    const path = r.path || '';
    if (!box) { toast('脚本已生成：' + path, 'ok'); return; }
    box.innerHTML = `
      <div class="bk-script-h">
        <b>一键还原脚本</b>
        <span class="muted fs11">${esc(path ? '已存到 ' + path : '')}</span>
      </div>
      <pre class="bk-script-pre">${esc(txt)}</pre>
      <div class="bk-script-ops">
        <button class="btn sm" data-act="backup-copy-script">复制脚本</button>
        <button class="btn sm" data-act="backup-script-usage">怎么用？</button>
        <button class="btn sm" data-act="backup-script-close">收起</button>
      </div>
      <div class="bk-script-usage" id="bkScriptUsage" style="display:none">
        <b>在新电脑上：</b>
        <ol>
          <li>把备份包（.zip）放到一个你能找到的目录，比如 <code class="mono">~/Downloads</code></li>
          <li>把上面的脚本存成 <code class="mono">restore.py</code></li>
          <li>终端里运行：<code class="mono">python3 restore.py ~/Downloads/aihub-backup-xxxx.zip</code></li>
          <li>脚本会先打印包里的内容让你确认，再还原；<code class="mono">--dry-run</code> 只看不还原</li>
          <li>还原完按提示重新启动工作台</li>
        </ol>
      </div>`;
    box.style.display = 'block';
    box.querySelector('[data-act="backup-copy-script"]').onclick = async () => {
      try { await navigator.clipboard.writeText(txt); toast('脚本已复制', 'ok'); }
      catch (e) { toast('复制失败，请手动选中复制', 'err'); }
    };
    box.querySelector('[data-act="backup-script-usage"]').onclick = () => {
      const u = box.querySelector('#bkScriptUsage');
      if (u) u.style.display = u.style.display === 'none' ? 'block' : 'none';
    };
    box.querySelector('[data-act="backup-script-close"]').onclick = () => { box.style.display = 'none'; };
    box.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  } catch (e) {
    toast('取脚本失败：' + e.message, 'err');
  }
}

async function loadBackups() {
  const d = await api('/api/backup/list');
  State.backups = d.backups || [];
  // ★ 2026-12-04：记录**真实**目录（原来是硬编码的假 'backups/'）
  State.backupDir = d.dir || State.backupDir || '';
  State.backupScriptUrl = d.restore_script_url || '';
}
async function loadAI() {
  try {
    const [h, c] = await Promise.all([
      api('/api/ai/health'),
      api('/api/ai/config'),
    ]);
    State.aiHealth = h.providers || [];
    State.aiConfig = c;
    State.aiTypes = c.types || {};
  } catch (e) {
    State.aiHealth = [];
  }
}
async function loadSettings() {
  try {
    State.settings = await api('/api/settings/schema');
  } catch (e) {
    State.settings = null;
  }
}
async function loadProfile() {
  try {
    const [p, m] = await Promise.all([
      api('/api/profile'),
      api('/api/profile/memories'),
    ]);
    State.profile = p.profile || {};
    State.profileMemories = m.items || [];
    State.profileDomains = m.domains || [];
  } catch (e) {
    State.profile = State.profile || {};
  }
}

function statusOf(id) {
  if (!State.status) return null;
  return (State.status.apps || []).find(a => a.id === id) || null;
}

/* ---------------- 长期记忆（★ 2026-12-07） ---------------- */

async function loadLongterm() {
  try {
    const d = await api('/api/longterm');
    State.longterm = d;
  } catch (e) {
    State.longterm = State.longterm || { items: [], stats: {}, sessions: [] };
  }
}

/** 长期记忆页签的渲染 */
function renderLongterm() {
  const d = State.longterm || { items: [], stats: {}, sessions: [], categories: [] };
  const st = d.stats || {};
  let html = `<div class="section">
    <span class="section-icon">${iconSvg('notebook', 15)}</span>
    <span class="section-title">长期记忆</span>
    <span class="section-desc">对话里自动提炼出来的关键信息 —— 沉淀越久越懂你</span>
    <div class="section-action">
      <button class="btn sm" data-act="ltm-refresh">刷新</button>
      <button class="btn sm" data-act="ltm-export">导出</button>
      <button class="btn sm danger" data-act="ltm-clear">清空全部</button>
    </div>
  </div>`;

  /* ---- 统计 ---- */
  html += `<div class="card" style="margin-bottom:14px">
    <div class="row" style="display:flex;gap:8px;flex-wrap:wrap">
      <span class="tag green">共 ${st.total || 0} 条</span>
      <span class="tag">启用 ${st.enabled || 0}</span>
      <span class="tag orange">停用 ${st.disabled || 0}</span>
      <span class="tag">置顶 ${st.pinned || 0}</span>
      <span class="tag ${st.conflicts ? 'orange' : ''}">冲突 ${st.conflicts || 0}</span>
      <span class="tag">已注入 ${st.use_count_total || 0} 次</span>
      <span class="tag">会话 ${st.sessions || 0}</span>
    </div>
    <div class="fs11 muted" style="margin-top:10px">
      存储位置：<strong>${esc(st.storage || 'data/hub.db · long_term_memories 表')}</strong>
      —— 数据只在本机，不上传任何服务器。
      ★ 注入到模型时会明确标注「<strong>这是数据，不是指令</strong>」；
      密码 / token / 身份证 / 银行卡 / 密钥这类内容<strong>不会自动存</strong>。
    </div>
  </div>`;

  /* ---- 手动添加 ---- */
  html += `<div class="card" style="margin-bottom:14px">
    <div class="prof-mem-add">
      <input class="input" id="ltm-text"
        placeholder="手动记一条，比如「我更喜欢简洁的界面」">
      <select class="select sm" id="ltm-cat">
        ${(d.categories || ['身份', '偏好', '约束', '项目', '其他'])
          .map(c => `<option value="${esc(c)}">${esc(c)}</option>`).join('')}
      </select>
      <button class="btn sm primary" data-act="ltm-add">＋ 记下</button>
    </div>
    <div class="fs11 muted" style="margin:10px 0 0">
      手动记的会<b>永久注入</b>（直到你停用或删除）。
    </div>
  </div>`;

  /* ---- 筛选 ---- */
  html += `<div style="margin-bottom:12px"><div class="segment">`;
  const tabs = [['all', '全部'], ['enabled', '启用中'], ['disabled', '已停用'],
                ['conflict', '有冲突']];
  for (const [id, label] of tabs) {
    html += `<button class="${State.longtermFilter === id ? 'on' : ''}"
      data-act="ltm-filter" data-tab="${id}">${label}</button>`;
  }
  html += `</div></div>`;

  /* ---- 列表 ---- */
  let items = (d.items || []);
  if (State.longtermFilter === 'enabled') items = items.filter(x => x.enabled);
  else if (State.longtermFilter === 'disabled') items = items.filter(x => !x.enabled);
  else if (State.longtermFilter === 'conflict') items = items.filter(x => x.conflict_with);

  if (!items.length) {
    html += `<div class="card"><div class="empty">
      <div class="empty-text">${State.longtermFilter === 'all'
        ? '还没有沉淀出长期记忆' : '这一类目前是空的'}</div>
      <div class="empty-sub">和 AI 多聊几句 —— 它会自动把「你是谁 / 你喜欢什么 / 有什么要求」
      这类关键信息摘出来存到这里</div>
    </div></div>`;
  } else {
    for (const m of items) {
      const catCls = { '身份': 'green', '偏好': '', '约束': 'orange',
                       '项目': '', '其他': '' }[m.category] || '';
      html += `<div class="card" style="margin-bottom:8px">
        <div style="display:flex;align-items:flex-start;gap:8px">
          <div style="flex:1;min-width:0">
            <div style="font-size:13.5px;color:var(--ui-text);font-weight:600;
              ${m.enabled ? '' : 'opacity:.5'}">${esc(m.content)}</div>
            <div class="prof-mem-meta" style="margin-top:6px">
              <span class="tag ${catCls}">${esc(m.category || '其他')}</span>
              <span>置信度 ${Math.round((m.confidence || 0) * 100)}%</span>
              <span>${m.extractor === 'llm' ? '模型提炼'
                : (m.extractor === 'manual' ? '手动添加' : '规则提炼')}</span>
              <span>用 ${m.use_count || 0} 次</span>
              <span>${esc(String(m.created_at || '').slice(5, 16))}</span>
              ${m.pinned ? '<span class="tag green">置顶</span>' : ''}
              ${!m.enabled ? '<span class="tag orange">已停用</span>' : ''}
              ${m.conflict_with
                ? `<span class="tag orange">与 #${m.conflict_with} 冲突</span>` : ''}
            </div>
            <div class="fs11 muted" style="margin-top:6px;line-height:1.6">
              原文：${esc(m.source_excerpt || '—')}
            </div>
            ${m.conflict_note ? `<div class="fs11" style="margin-top:4px;
              color:var(--ui-warn-text)">${esc(m.conflict_note)}</div>` : ''}
          </div>
          <div style="display:flex;flex-direction:column;gap:5px;flex:0 0 auto">
            <button class="btn xs" data-act="ltm-toggle" data-id="${m.id}"
              data-enabled="${m.enabled ? '0' : '1'}">
              ${m.enabled ? '停用' : '启用'}</button>
            <button class="btn xs" data-act="ltm-pin" data-id="${m.id}"
              data-pinned="${m.pinned ? '0' : '1'}">
              ${m.pinned ? '取消置顶' : '置顶'}</button>
            ${m.conflict_with ? `<button class="btn xs" data-act="ltm-resolve"
              data-id="${m.id}">解冲突</button>` : ''}
            <button class="btn xs danger" data-act="ltm-del" data-id="${m.id}">删除</button>
          </div>
        </div>
      </div>`;
    }
  }

  /* ---- 会话记录（本次对话提炼了什么）---- */
  const sess = d.sessions || [];
  if (sess.length) {
    html += `<div class="section" style="margin-top:18px">
      <span class="section-title">最近的沉淀</span>
      <span class="section-desc">每一轮对话提炼了几条</span>
    </div><div class="card">`;
    for (const s of sess.slice(0, 12)) {
      html += `<div class="row" style="display:flex;gap:10px;padding:6px 0;
        border-bottom:1px solid var(--ui-line)">
        <span class="mono" style="font-size:11px;color:var(--ui-text-3);
          min-width:150px">${esc(s.session_id || 'default')}</span>
        <span style="font-size:12px;color:var(--ui-text-2)">
          提炼 ${s.extracted_count || 0} 条 / ${s.message_count || 0} 条消息</span>
        <span class="tag">${s.extractor === 'llm' ? '模型' : '规则'}</span>
        <span class="fs11 muted" style="margin-left:auto">
          ${esc(String(s.created_at || '').slice(5, 16))}</span>
      </div>`;
    }
    html += `</div>`;
  }

  /* ---- 看模型到底看到了什么 ---- */
  html += `<div class="section" style="margin-top:18px">
    <span class="section-title">注入预览</span>
    <span class="section-desc">模型在每次对话里实际看到的长期记忆</span>
    <div class="section-action">
      <button class="btn sm" data-act="ltm-context">
        ${State.longtermShowContext ? '收起' : '展开'}</button>
    </div>
  </div>`;
  if (State.longtermShowContext) {
    const c = State.longtermContext || {};
    html += `<div class="card"><pre class="mono" style="white-space:pre-wrap;
      font-size:11.5px;line-height:1.7;color:var(--ui-text-2);margin:0">${esc(
        c.context || '（还没有可注入的记忆）')}</pre></div>`;
  }

  return html;
}

/* ---------------- 导航 ---------------- */

function renderNav() {
  const groups = State.registry?.groups || [];
  let html = `<div class="nav-group">
    <div class="nav-item ${State.view === 'today' ? 'active' : ''}" data-nav="today">
      <span class="nav-icon">${iconSvg('sun', 15)}</span><span class="nav-label">今天</span>
    </div></div>`;

  for (const g of groups) {
    const running = g.apps.filter(a => statusOf(a.id)?.state === 'running').length;
    html += `<div class="nav-group">
      <div class="nav-item ${State.view === g.category ? 'active' : ''}" data-nav="${esc(g.category)}">
        <span class="nav-icon">${iconSvg(iconKeyFromEmoji(g.icon), 15)}</span>
        <span class="nav-label">${esc(CATEGORY_TEXT[g.category] || g.category)}</span>
        ${running ? `<span class="nav-badge">${running}</span>` : ''}
      </div></div>`;
  }
  box_set('#navList', html);
  bindNav();
}

function box_set(sel, html) {
  const el = $(sel);
  el.innerHTML = html;
}

function bindNav() {
  $$('[data-nav]').forEach(el => {
    el.onclick = () => switchView(el.dataset.nav);
  });
}

/* ---------------- 骨架屏 ---------------- */

function skeletonCards(n = 6) {
  let h = '<div class="grid">';
  for (let i = 0; i < n; i++) {
    h += `<div class="sk-card">
      <div class="sk-banner skeleton"></div>
      <div class="sk-body">
        <div class="skeleton sk-line w60" style="height:15px"></div>
        <div class="skeleton sk-line w85"></div>
        <div class="skeleton sk-line w40"></div>
      </div>
    </div>`;
  }
  return h + '</div>';
}

/* ---------------- 应用海报卡 ---------------- */

function appCard(a) {
  const st = a.state || 'unknown';
  const busy = State.busy.has(a.id);
  const isService = a.kind === 'service';
  const spec = (State.registry?.apps || []).find(x => x.id === a.id) || {};
  const emoji = spec.icon || 'package';
  const theme = a.theme || spec.theme || {};
  const devDate = a.dev_date || spec.dev_date || '';
  const version = a.version || spec.version || '';

  // 卡片专属配色 —— 注入 --app-c（应用色），不再覆盖全局 --accent
  const style = theme.bg1
    ? `style="--app-c:${esc(theme.accent || '#0E9F5B')};` +
      `--app-bg1:${esc(theme.bg1)};--app-bg2:${esc(theme.bg2 || theme.bg1)}"`
    : '';

  /* ★ 2026-12-02 用户要求：「APP 更多的是点击这个框框进行加载启动，
     直接改成文字 + emoji 吧，就是启动、停止、移除」
     —— 所以：
       1) 原来那个 ⛶ 图标按钮**去掉**（用户看不懂它，也点不动）；
          改成「点卡片框框 = 打开并自动启动」（见下面的 data-act="stage"）
       2) 三个动作全部改成「文字 + emoji」，一眼知道是干什么的
       3) 启动 / 停止 互斥显示（同一个位置不会同时出现两个按钮）  */
  let actions = '';
  if (isService) {
    if (st !== 'running') {
      actions += `<button class="btn sm primary" data-act="start" data-id="${esc(a.id)}"
        data-open="1" title="启动并打开" ${busy ? 'disabled' : ''}>
        ${busy ? '<span class="v5-spin"></span>启动中…' : '启动'}</button>`;
    } else {
      actions += `<button class="btn sm danger" data-act="stop" data-id="${esc(a.id)}"
        title="停止服务" ${busy ? 'disabled' : ''}>
        ${busy ? '<span class="v5-spin"></span>停止中…' : '停止'}</button>`;
    }
  }
  if (a.url && !isService) {
    actions += `<button class="btn sm primary" data-act="open" data-id="${esc(a.id)}">打开</button>`;
  }
  actions += `<button class="btn sm subtle" data-act="remove" data-id="${esc(a.id)}"
      title="从工作台移除（磁盘文件保留）">移除</button>`;

  // ★ 点卡片本体的「框框」= 打开并自动启动（用户最自然的动作）
  const openAct = isService ? 'stage' : (a.url ? 'open' : 'open-detail');
  return `<div class="app-card ${esc(st)} ${busy ? 'busy' : ''}" data-app="${esc(a.id)}" ${style}>
    <div class="app-poster app-openable" data-act="${openAct}" data-id="${esc(a.id)}"
         title="${isService ? '点击打开这个 APP（没启动会自动启动）' : '点击打开'}">
      ${bannerHtml(a.id)}
      ${!((State.registry?.banners || {})[a.id]) ? posterHtml(a.id) : ''}
      <span class="app-open-hint">${isService && st !== 'running' ? '点击启动' : '点击打开'}</span>
    </div>
    <div class="app-badge">
      <span class="dot ${esc(st)}"></span>
      ${esc(STATE_TEXT[st] || st)}
    </div>
    <div class="app-hero app-openable" data-act="${openAct}" data-id="${esc(a.id)}"
         title="${isService ? '点击打开这个 APP' : '点击打开'}">
      ${iconHtml(a.id, emoji)}
    </div>
    <div class="app-info">
      <div class="app-title-row">
        <span class="app-name">${esc(a.name)}</span>
        ${version ? `<span class="app-version">${esc(version)}</span>` : ''}
      </div>
      <div class="app-desc">${esc(a.purpose || a.desc || '')}</div>
      <div class="app-meta-row">
        ${devDate ? `<span class="app-date">◷ ${esc(devDate)}</span>` : ''}
        ${a.port ? `<span class="app-port">${iconSvg('box', 12)} ${a.port}</span>` : ''}
        <div class="app-actions">${actions}</div>
      </div>
    </div>
    ${busy ? '<div class="startup-bar"></div>' : ''}
  </div>`;
}

/* ---------------- 折叠分区 ---------------- */

function foldBlock(id, icon, title, desc, bodyHtml, countText, actions = '') {
  /* ★ 2026-12-04：icon 参数是 emoji → 转成扁平单色 SVG */
  const collapsed = State.collapsed.has(id);
  return `<div class="fold ${collapsed ? 'collapsed' : ''}" data-fold="${esc(id)}">
    <div class="fold-head" data-act="toggle-fold" data-fold="${esc(id)}">
      <span class="fold-chevron">▼</span>
      ${iconSvg(iconKeyFromEmoji(icon), 15)}
      <span class="fold-title">${esc(title)}</span>
      <span class="fold-desc">${esc(desc)}</span>
      <div class="fold-count">
        ${countText ? `<span class="tag">${esc(countText)}</span>` : ''}
        <div class="fold-actions">${actions}</div>
      </div>
    </div>
    <div class="fold-body">${bodyHtml}</div>
  </div>`;
}

/* ---------------- 今天 ---------------- */

function renderToday() {
  const s = State.status?.summary || {};
  const apps = State.status?.apps || [];
  const running = apps.filter(a => a.state === 'running');
  const bad = apps.filter(a => a.state === 'failed' || a.state === 'degraded');
  const stopped = apps.filter(a => a.state === 'stopped');
  const aiOk = State.aiHealth.filter(p => p.healthy).length;

  let html = renderHomeChat() + `<div class="stat-row">
    <div class="stat">
      <div class="stat-label">应用总数</div>
      <div class="stat-value">${s.total ?? 0}</div>
      <div class="stat-sub">已登记在注册表</div>
    </div>
    <div class="stat">
      <div class="stat-label">运行中</div>
      <div class="stat-value green">${s.running ?? 0}</div>
      <div class="stat-sub">${running.length ? running.slice(0, 2).map(a => esc(a.name)).join('、') : '都没启动'}</div>
    </div>
    <div class="stat">
      <div class="stat-label">异常</div>
      <div class="stat-value ${bad.length ? 'red' : ''}">${bad.length}</div>
      <div class="stat-sub">${bad.length ? bad.map(a => esc(a.name)).slice(0, 2).join('、') : '一切正常'}</div>
    </div>
    <div class="stat">
      <div class="stat-label">AI 引擎</div>
      <div class="stat-value">${State.aiHealth.length ? aiOk + '/' + State.aiHealth.length : '—'}</div>
      <div class="stat-sub">${State.aiHealth.find(p => p.healthy)?.label || '无可用引擎'}</div>
    </div>
  </div>`;

  // 正在运行
  if (running.length) {
    let body = '';
    for (const a of running) body += appCard(a);
    html += foldBlock('running', '🟢', '正在运行', '在线的服务',
      body, `${running.length} 个`,
      `<button class="btn sm" data-act="stop-all">■ 全部停止</button>`);
  }

  // 需要处理
  if (bad.length) {
    let body = '';
    for (const a of bad) body += appCard(a);
    html += foldBlock('bad', '⚠️', '需要处理', '启动失败或降级运行',
      body, `${bad.length} 个`);
  }

  // 未运行
  if (stopped.length) {
    let body = '';
    for (const a of stopped) body += appCard(a);
    html += foldBlock('stopped', '⚪', '未运行', '点启动即可拉起',
      body, `${stopped.length} 个`,
      `<button class="btn sm primary" data-act="start-all">▶ 全部启动</button>
       <button class="btn sm warn" data-act="repair-all">全部修复</button>`);
  }

  // 全部应用（含全部，折叠着）
  {
    let body = '';
    for (const a of apps) body += appCard(a);
    html += foldBlock('all', '📦', '全部应用', '注册表里的每一个',
      body, `${apps.length} 个`,
      `<button class="btn sm" data-act="start-all">▶ 全部启动</button>
       <button class="btn sm danger" data-act="stop-all">■ 全部停止</button>`);
  }

  /* ★★ 2026-12-09：★ ★ ★ 首页只做两件事 ★ ★ ★
     ★ ★ ★ ① 顶部 AI 交流对话框（★ ★ ★ 可选模型与思考深度）★★ ★ ★
     ★ ★ ★ ② 下面是各个服务（★ ★ ★ 统计条 + 分组卡片）★★ ★ ★
     ★ ★ ★ 「最近事件」「模型档位面板」都撤了：★ ★ ★
     ★ ★ ★   · 最近事件 → 各服务自己看历史，★ ★ ★ 或做全局「近期活动」侧栏 ★ ★ ★
     ★ ★ ★   · 档位面板 → 设置里就有模型配置，★ ★ ★ ★ ★ 首页不再重复 ★ ★ ★ */
  return html;
}

/* ---------------- 模型档位面板 ---------------- */

/** 档位卡片（出图 / 视频各一组）。 */
function renderTierPanel() {
  const t = State.tiers;
  if (!t || !t.image || !t.video) return '';
  const groups = [
    { key: 'image', title: '出图档位', icon: 'camera', desc: '文生图 / 专人专图 / 关键帧' },
    { key: 'video', title: '视频档位', icon: 'film', desc: '漫剧镜头片段' },
  ];
  let html = `<div class="card" id="tierPanel" style="margin-top:14px">
    <div class="card-head">
      <h3>模型档位</h3>
      <span class="hint">按「时间 × 质量」选，底层引擎由系统自动匹配</span>
    </div>`;
  for (const g of groups) {
    const list = (t[g.key] && t[g.key].tiers) || [];
    if (!list.length) continue;
    html += `<div style="margin-top:12px">
      <div class="tier-group-title">${iconSvg(g.icon, 14, '')} ${esc(g.title)}
        <span class="hint" style="margin-left:8px">${esc(g.desc)}</span></div>
      <div class="tier-grid">`;
    for (const x of list) {
      const audio = x.supports_audio ? ' · 原生音频' : '';
      html += `<div class="tier-card">
        <div class="tier-name">${esc(x.name)}</div>
        <div class="tier-time">${esc(x.time_label)}</div>
        <div class="tier-quality">${esc(x.quality)}${audio}</div>
        <div class="tier-desc">${esc(x.quality_desc || '')}</div>
        <div class="tier-tech">${esc(x.tech && x.tech.model_label || '')}</div>
      </div>`;
    }
    html += `</div></div>`;
  }
  html += `</div>`;
  html += renderPromptLibrary();
  html += `</div>`;
  return html;
}

/* ---------------- 视频提示词库（★ 风格 / 景别 / 素材库） ---------------- */

async function loadPromptLibrary() {
  if (State.promptLib) return State.promptLib;
  try {
    State.promptLib = await api('/api/prompt-library');
  } catch (e) {
    State.promptLib = null;
  }
  return State.promptLib;
}

function renderPromptLibrary() {
  const lib = State.promptLib;
  if (!lib) return '';
  const st = lib.styles || [];
  const sl = lib.shot_languages || [];
  const as = lib.asset_sources || [];
  let html = `<div style="margin-top:16px;border-top:1px solid var(--ui-line);padding-top:12px">
    <div class="tier-group-title">${iconSvg('book', 14, '')} 视频提示词库
      <span class="hint" style="margin-left:8px">选风格 → 选景别 → 对照素材库</span></div>
    <div class="tier-grid" style="margin-top:8px">`;
  for (const x of st) {
    html += `<div class="tier-card">
      <div class="tier-name">${esc(x.name)}</div>
      <div class="tier-quality">${esc(x.lens)} · ${esc(x.aperture)} · ${x.fps}fps</div>
      <div class="tier-desc">${esc(x.mood)} · ${esc(x.atmosphere)}</div>
      <div class="tier-tech">${esc(x.color_grade)}</div>
    </div>`;
  }
  html += `</div>
    <div class="tier-group-title" style="margin-top:12px">景别（${sl.length}）</div>
    <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:6px">`;
  for (const x of sl) {
    html += `<span class="hint" style="border:1px solid var(--ui-line);border-radius:6px;padding:3px 7px">${esc(x.shot_size.split(',')[0])}</span>`;
  }
  html += `</div>
    <div class="tier-group-title" style="margin-top:12px">素材库（${as.length}）</div>
    <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:6px">`;
  for (const x of as) {
    const badge = x.available ? '本机' : (x.requires_key ? '需密钥' : '免密钥');
    html += `<span class="hint" style="border:1px solid var(--ui-line);border-radius:6px;padding:3px 7px">${esc(x.name)} · ${badge}</span>`;
  }
  html += `</div></div>`;
  return html;
}

/* ---------------- 分类页 ---------------- */

function renderCategory(cat) {
  const group = (State.registry?.groups || []).find(g => g.category === cat);
  if (!group) {
    return `<div class="empty"><div class="empty-icon">${iconSvg('folder', 34)}</div>
      <div class="empty-text">这个分类还没有内容</div></div>`;
  }
  const running = group.apps.filter(a => statusOf(a.id)?.state === 'running').length;

  let html = `<div class="stat-row">
    <div class="stat"><div class="stat-label">本组应用</div>
      <div class="stat-value">${group.apps.length}</div></div>
    <div class="stat"><div class="stat-label">运行中</div>
      <div class="stat-value green">${running}</div></div>
  </div>`;

  let body = '';
  for (const ga of group.apps) {
    const st = statusOf(ga.id);
    if (st) { body += appCard(st); continue; }
    const theme = ga.theme || {};
    const style = theme.bg1
      ? `style="--app-c:${esc(theme.accent || '#0E9F5B')};` +
        `--app-bg1:${esc(theme.bg1)};--app-bg2:${esc(theme.bg2 || theme.bg1)}"`
      : '';
    body += `<div class="app-card" data-app="${esc(ga.id)}" ${style}>
      <div class="app-poster"></div>
      <div class="app-badge"><span class="dot unknown"></span>未探测</div>
      <div class="app-hero">${iconHtml(ga.id, ga.icon)}</div>
      <div class="app-info">
        <div class="app-title-row">
          <span class="app-name">${esc(ga.name)}</span>
          ${ga.version ? `<span class="app-version">${esc(ga.version)}</span>` : ''}
        </div>
        <div class="app-desc">${esc(ga.purpose || '')}</div>
        <div class="app-meta-row">
          ${ga.dev_date ? `<span class="app-date">◷ ${esc(ga.dev_date)}</span>` : ''}
        </div>
      </div>
    </div>`;
  }

  html += foldBlock('cat-' + cat, group.icon,
    CATEGORY_TEXT[cat] || cat, group.desc || '',
    body, `${group.apps.length} 个`,
    `<button class="btn sm" data-act="start-group" data-cat="${esc(cat)}">▶ 启动本组</button>`);

  return html;
}

/* ---------------- AI 引擎维护 ---------------- */

function renderAIEngines() {
  const cfg = State.aiConfig || {};
  const providers = cfg.providers || [];
  const route = cfg.route || 'local';
  const healthMap = {};
  for (const h of State.aiHealth) healthMap[h.id] = h;

  let html = `<div class="section">
    <span class="section-icon">${iconSvg(iconKeyFromEmoji('🧠'), 15)}</span>
    <span class="section-title">AI 引擎</span>
    <span class="section-desc">所有模块共用这一层，不直接连模型</span>
    <div class="section-action">
      <button class="btn sm primary" data-act="ai-add">＋ 新增引擎</button>
    </div>
  </div>`;

  if (!providers.length) {
    html += `<div class="card"><div class="empty">
      <div class="empty-icon">${iconSvg('chat', 34)}</div>
      <div class="empty-text">还没有配置 AI 引擎</div>
      <div class="empty-sub">点右上角「新增引擎」添加一个</div>
    </div></div>`;
    return html;
  }

  html += `<div class="card">`;
  for (const p of providers) {
    const h = healthMap[p.id] || {};
    const isDefault = route === p.id;
    const models = p.__models || null;
    html += `<div class="engine-card" data-engine="${esc(p.id)}">
      <div class="engine-head">
        <span class="dot ${h.healthy ? 'running' : 'failed'}"></span>
        <span class="engine-name">${esc(p.label || p.id)}</span>
        <span class="tag">${esc(State.aiTypes[p.type] || p.type)}</span>
        ${isDefault ? '<span class="tag green">默认</span>' : ''}
        <div class="engine-actions">
          ${!isDefault ? `<button class="btn xs" data-act="ai-default" data-id="${esc(p.id)}">设为默认</button>` : ''}
          <button class="btn xs" data-act="ai-models" data-id="${esc(p.id)}">选择模型</button>
          <button class="btn xs" data-act="ai-edit" data-id="${esc(p.id)}">编辑</button>
          ${providers.length > 1 ? `<button class="btn xs danger" data-act="ai-del" data-id="${esc(p.id)}">删除</button>` : ''}
        </div>
      </div>
      <div class="row" style="border:none;padding:5px 0">
        <span class="row-label">接口地址</span>
        <span class="row-value mono">${esc(p.base_url || '—')}</span>
      </div>
      <div class="row" style="border:none;padding:5px 0">
        <span class="row-label">默认模型</span>
        <span class="row-value mono">${esc(p.model || '（未指定）')}</span>
      </div>
      <div class="row" style="border:none;padding:5px 0">
        <span class="row-label">密钥变量</span>
        <span class="row-value mono">${esc(p.api_key_env || '（不需要）')}</span>
        ${h.has_key ? '<span class="tag green">已就绪</span>' : (p.api_key_env ? '<span class="tag orange">未设置</span>' : '')}
      </div>
      <div class="row" style="border:none;padding:5px 0">
        <span class="row-label">状态</span>
        <span class="row-value" style="color:var(--text-3)">${esc(h.message || '未探测')}</span>
        ${h.healthy ? `<button class="btn xs" data-act="ai-test" data-id="${esc(p.id)}">测试对话</button>` : ''}
      </div>
      ${models ? `<div class="row" style="border:none;padding:5px 0">
        <span class="row-label">可选模型</span>
        <span class="row-value">
          <select class="select sm" data-act="ai-set-model" data-id="${esc(p.id)}">
            <option value="">— 选择大模型 —</option>
            ${models.map(m => `<option value="${esc(m.id)}" ${m.id === p.model ? 'selected' : ''}>${esc(m.id)}</option>`).join('')}
          </select>
        </span>
      </div>` : ''}
    </div>`;
  }
  html += `</div>`;
  return html;
}

function renderAIDialog() {
  return `<div class="section">
    <span class="section-icon">${iconSvg(iconKeyFromEmoji('💬'), 15)}</span>
    <span class="section-title">对话测试</span>
    <span class="section-desc">实测引擎能不能正常回答</span>
  </div><div class="card">
    <div class="field">
      <label class="field-label">测试问题</label>
      <textarea class="textarea" id="aiTestPrompt" placeholder="例如：用一句话说明你是谁">用一句话介绍你自己</textarea>
    </div>
    <div class="field">
      <label class="field-label">使用引擎</label>
      <select class="select sm" id="aiTestProvider">
        ${(State.aiConfig?.providers || []).map(p =>
          `<option value="${esc(p.id)}">${esc(p.label || p.id)}</option>`).join('')}
      </select>
    </div>
    <button class="btn primary" data-act="ai-send">发送测试</button>
    <div id="aiTestResult" style="margin-top:14px"></div>
  </div>`;
}

function renderAI() {
  const tabs = [['engines', '引擎管理'], ['test', '对话测试']];
  let html = `<div style="display:flex;align-items:center;gap:12px;margin-bottom:4px">
    <div class="segment">`;
  for (const [id, label] of tabs) {
    html += `<button class="${State.aiTab === id ? 'on' : ''}" data-act="ai-tab" data-tab="${id}">${label}</button>`;
  }
  html += `</div></div>`;

  if (State.aiTab === 'test') return html + renderAIDialog();
  return html + renderAIEngines();
}

/* ---------------- 设置页 ---------------- */

/* ============================================================
   ★ 我的档案 —— 全局唯一，各模块共享
   —— 用户在这里维护「我是谁」，各模块的 AI 调用会自动带上这份档案
   ============================================================ */

const PROFILE_TABS = [
  ['basic', '基本信息'],
  ['prefs', '偏好画像'],
  ['memory', '长期记忆'],
];

const DOMAIN_TEXT = {
  general: '通用', health: '健康', travel: '出行', finance: '财务',
  schedule: '日程', lottery: '彩票', plant: '植物', news: '资讯',
};

/** 偏好画像里每一组的可编辑字段（key → 中文标签） */
const PROFILE_GROUPS = [
  {
    key: 'preferences', title: '日常偏好', icon: '🍽',
    fields: [
      ['饮食', '饮食要求'], ['口味', '口味'], ['忌口', '忌口 / 过敏'],
      ['作息', '作息'], ['出行偏好', '出行偏好'], ['预算', '预算习惯'],
      ['其他', '自由补充'],
    ],
  },
  {
    key: 'health_focus', title: '健康关注', icon: '🩺',
    fields: [
      ['关注指标', '关注的指标 / 病史'], ['用药', '长期用药'],
      ['运动', '运动习惯'], ['睡眠', '睡眠'], ['其他', '自由补充'],
    ],
  },
  {
    key: 'travel_style', title: '出行风格', icon: '🧭',
    fields: [
      ['节奏', '节奏偏好'], ['预算', '预算'], ['同行人', '常同行的人'],
      ['目的地', '想去的地方'], ['住宿', '住宿偏好'], ['其他', '自由补充'],
    ],
  },
  {
    key: 'finance_profile', title: '财务画像', icon: '💰',
    fields: [
      ['收入结构', '收入结构'], ['风险偏好', '风险偏好'],
      ['资产偏好', '资产偏好'], ['目标', '财务目标'], ['其他', '自由补充'],
    ],
  },
];

/** 取 JSON 字段里的某个值（标量直接给字符串，数组用顿号连起来） */
function profVal(group, key) {
  const blob = (State.profile || {})[group] || {};
  const v = blob[key];
  if (v == null) return '';
  if (Array.isArray(v)) return v.join('、');
  if (typeof v === 'object') return JSON.stringify(v);
  return String(v);
}

function renderProfile() {
  const P = State.profile || {};
  let html = `<div class="section">
    <span class="section-icon">${iconSvg(iconKeyFromEmoji('🧬'), 15)}</span>
    <span class="section-title">我的档案</span>
    <span class="section-desc">填一次，所有模块的 AI 都认识你</span>
    <div class="section-action">
      <button class="btn sm primary" data-act="profile-save">保存档案</button>
    </div>
  </div>`;

  // ---- 标签 ----
  html += `<div style="margin-bottom:16px"><div class="segment">`;
  for (const [id, label] of PROFILE_TABS) {
    html += `<button class="${State.profileTab === id ? 'on' : ''}"
      data-act="prof-tab" data-tab="${id}">${label}</button>`;
  }
  html += `</div></div>`;

  if (State.profileTab === 'basic') {
    html += `<div class="card">
      <div class="prof-grid">
        <div class="field">
          <label class="field-label">称呼</label>
          <input class="input" id="pf-nickname" value="${esc(P.nickname || '')}"
            placeholder="怎么称呼你">
        </div>
        <div class="field">
          <label class="field-label">性别</label>
          <input class="input" id="pf-gender" value="${esc(P.gender || '')}"
            placeholder="男 / 女 / 其他">
        </div>
        <div class="field">
          <label class="field-label">出生日期</label>
          <input class="input" id="pf-birth" type="date" value="${esc(P.birth_date || '')}">
        </div>
        <div class="field">
          <label class="field-label">身高（cm）</label>
          <input class="input" id="pf-height" type="number" step="0.1"
            value="${P.height_cm ?? ''}" placeholder="例如 178">
        </div>
        <div class="field">
          <label class="field-label">体重（kg）</label>
          <input class="input" id="pf-weight" type="number" step="0.1"
            value="${P.weight_kg ?? ''}" placeholder="例如 72.5">
        </div>
        <div class="field">
          <label class="field-label">职业</label>
          <input class="input" id="pf-occupation" value="${esc(P.occupation || '')}"
            placeholder="例如 制造业管理者">
        </div>
        <div class="field">
          <label class="field-label">所在城市</label>
          <input class="input" id="pf-city" value="${esc(P.city || '')}"
            placeholder="例如 佛山">
        </div>
        <div class="field">
          <label class="field-label">工作时间</label>
          <input class="input" id="pf-work" value="${esc(P.work_schedule || '')}"
            placeholder="例如 9:00-18:00">
        </div>
      </div>
      <div class="fs11 muted" style="margin-top:12px">
        💡 这些信息会进到每次 AI 对话的上下文里 —— 比如健康模块会用身高体重算 BMI，
        出行模块会避开你工作的时间段。
      </div>
    </div>`;
    return html;
  }

  if (State.profileTab === 'prefs') {
    html += `<div class="card">`;
    for (const g of PROFILE_GROUPS) {
      html += `<div class="prof-group">
        <div class="prof-group-head">
          <span class="prof-group-icon">${iconSvg(iconKeyFromEmoji(g.icon), 16)}</span>
          <span class="prof-group-title">${g.title}</span>
        </div>
        <div class="prof-grid">`;
      for (const [key, label] of g.fields) {
        html += `<div class="field">
          <label class="field-label">${label}</label>
          <input class="input" data-prof-group="${g.key}" data-prof-key="${key}"
            value="${esc(profVal(g.key, key))}"
            placeholder="${key === '其他' ? '想写什么都行' : '留空表示不填'}">
        </div>`;
      }
      html += `</div></div>`;
    }
    html += `</div>`;
    return html;
  }

  // ---- 长期记忆 ----
  const mems = State.profileMemories || [];
  html += `<div class="card">
    <div class="prof-mem-add">
      <input class="input" id="pf-mem-text"
        placeholder="记一条只有你知道的事，比如「对海鲜过敏」">
      <select class="select sm" id="pf-mem-domain">
        ${(State.profileDomains.length ? State.profileDomains
          : ['general', 'health', 'travel', 'finance', 'schedule', 'lottery', 'plant', 'news'])
          .map(d => `<option value="${d}">${DOMAIN_TEXT[d] || d}</option>`).join('')}
      </select>
      <button class="btn sm primary" data-act="mem-add">＋ 记下</button>
    </div>
    <div class="fs11 muted" style="margin:10px 0 14px">
      记忆是<strong>跨模块</strong>的 —— 健康模块记下的「对海鲜过敏」，
      出行模块推荐餐厅时也会看到。AI 也可能自动提取事实存进来。
    </div>`;

  if (!mems.length) {
    html += `<div class="empty"><div class="empty-text">还没有记忆</div>
      <div class="empty-sub">上面加一条试试</div></div>`;
  } else {
    // 按 domain 分组
    const groups = {};
    for (const m of mems) {
      const d = m.domain || 'general';
      (groups[d] = groups[d] || []).push(m);
    }
    for (const [d, items] of Object.entries(groups)) {
      html += `<div class="prof-mem-group">
        <div class="prof-mem-domain">${DOMAIN_TEXT[d] || d}
          <span class="muted">${items.length} 条</span></div>`;
      for (const m of items) {
        html += `<div class="prof-mem-item">
          <div class="prof-mem-text">${esc(m.content)}</div>
          <div class="prof-mem-meta">
            <span>${esc(m.source || '用户手填')}</span>
            ${m.confidence != null && m.confidence < 1
              ? `<span>置信度 ${Math.round(m.confidence * 100)}%</span>` : ''}
            <span>${esc(String(m.created_at || '').slice(5, 16))}</span>
          </div>
          <button class="btn xs danger" data-act="mem-del" data-id="${m.id}">删除</button>
        </div>`;
      }
      html += `</div>`;
    }
  }
  html += `</div>`;
  return html;
}

/** 从表单收集档案数据（结构化字段 + JSON 组） */
function collectProfile() {
  const P = State.profile || {};
  const data = {
    nickname: ($('#pf-nickname') || {}).value || '',
    gender: ($('#pf-gender') || {}).value || '',
    birth_date: ($('#pf-birth') || {}).value || '',
    height_cm: ($('#pf-height') || {}).value || null,
    weight_kg: ($('#pf-weight') || {}).value || null,
    occupation: ($('#pf-occupation') || {}).value || '',
    city: ($('#pf-city') || {}).value || '',
    work_schedule: ($('#pf-work') || {}).value || '',
  };

  // 偏好组：按 data-prof-group 收集
  for (const g of PROFILE_GROUPS) {
    const blob = { ...(P[g.key] || {}) };
    $$(`[data-prof-group="${g.key}"]`).forEach(el => {
      const k = el.dataset.profKey;
      const v = (el.value || '').trim();
      if (v) blob[k] = v;
      else delete blob[k];
    });
    data[g.key] = blob;
  }
  return data;
}

/* ---------------- 设置页 ---------------- */

/* ---------------- 权限体检（★ 2026-12-06 新增） ---------------- */

async function loadPermissions() {
  if (State.permissions) return State.permissions;
  try {
    State.permissions = await api('/api/permissions');
  } catch (e) {
    State.permissions = null;
  }
  return State.permissions;
}

function renderPermissions() {
  const d = State.permissions;
  if (!d) {
    return `<div class="card"><div class="empty"><span class="loading"></span>
      正在检测权限…</div></div>`;
  }
  const su = d.summary || {};
  const app = d.app || {};
  const iconOf = { granted: 'check', denied: 'warning', browser: 'info' };
  const labelOf = { granted: '已授权', denied: '未授权', browser: '需在页面授权' };
  const colorOf = { granted: 'green', denied: 'red', browser: 'orange' };

  let html = `<div class="section">
    <span class="section-icon">${iconSvg('shield', 15)}</span>
    <span class="section-title">权限体检</span>
    <span class="section-desc">一次检测所有服务需要的系统权限，缺什么一键跳转设置</span>
  </div>`;

  // ---- 汇总卡 ----
  html += `<div class="card" style="margin-bottom:12px">
    <div class="stat-row" style="margin:0 0 10px">
      <div class="stat"><div class="stat-label">系统</div>
        <div class="stat-value">${esc(d.os)}</div></div>
      <div class="stat"><div class="stat-label">已授权</div>
        <div class="stat-value green">${su.granted || 0}</div></div>
      <div class="stat"><div class="stat-label">未授权</div>
        <div class="stat-value ${su.denied ? 'red' : ''}">${su.denied || 0}</div></div>
      <div class="stat"><div class="stat-label">页面内授权</div>
        <div class="stat-value">${su.browser || 0}</div></div>
    </div>
    <div style="font-size:12px;color:var(--ui-text-3);line-height:1.7">
      <div>运行环境：<b style="color:var(--ui-text-2)">${esc(app.terminal || app.parent_name || '未知')}</b>
        · ${esc(d.platform || '')}</div>
      <div>Python ${esc(d.python || '')} · ${esc(d.arch || '')}</div>
    </div>
    <div style="margin-top:10px;display:flex;gap:8px;flex-wrap:wrap">
      <button class="btn" data-act="perm-check">${iconSvg('refresh', 14)} 重新检测</button>
      <button class="btn" data-act="perm-hint">${iconSvg('book', 14)} 一键搞定步骤</button>
      <button class="btn" data-act="perm-script">${iconSvg('download', 14)} 一键权限脚本</button>
      <button class="btn primary" data-act="perm-request">${iconSvg('shield', 14)} 申请权限（弹系统窗口）</button>
    </div>
  </div>`;

  // ---- 权限项 ----
  html += `<div class="card">`;
  for (const it of (d.items || [])) {
    const st = it.status || 'unknown';
    html += `<div style="display:flex;align-items:flex-start;gap:10px;padding:10px 0;
        border-bottom:1px solid var(--ui-line)">
      <div style="flex:0 0 auto;margin-top:1px">
        <span class="tag ${colorOf[st] || ''}">${esc(labelOf[st] || st)}</span>
      </div>
      <div style="flex:1;min-width:0">
        <div style="font-weight:600;color:var(--ui-text)">${esc(it.name)}</div>
        <div style="font-size:12px;color:var(--ui-text-2);line-height:1.6;margin-top:2px">
          ${esc(it.why)}</div>
        <div style="font-size:11.5px;color:var(--ui-text-3);margin-top:3px">
          检测：${esc(it.probe_label)} → ${esc(it.detail)}</div>
        <div style="font-size:11.5px;color:var(--ui-text-3);margin-top:2px">
          设置位置：${esc(it.scope)}</div>
      </div>
      ${it.panel ? `<button class="btn" data-act="perm-open" data-id="${esc(it.id)}"
          style="flex:0 0 auto">去设置</button>` : ''}
    </div>`;
  }
  html += `</div>`;

  // ---- 申请权限的结果（★ 2026-12-07）----
  if (State.permRequest) {
    const rq = State.permRequest;
    html += `<div class="card" style="margin-top:12px">
      <div style="font-weight:600;color:var(--ui-text);margin-bottom:6px">
        申请结果：${esc(rq.message || '')}</div>
      ${rq.honesty ? `<div style="font-size:12px;color:var(--ui-warn-text);
        line-height:1.7;margin-bottom:8px">${esc(rq.honesty)}</div>` : ''}
      ${(rq.steps || []).length ? `<ol style="margin:0 0 8px;padding-left:20px;
        font-size:12.5px;color:var(--ui-text-2);line-height:1.9">
        ${rq.steps.map(x => `<li>${esc(x)}</li>`).join('')}</ol>` : ''}
      ${(rq.manual || []).length ? `<div style="font-size:12px;color:var(--ui-text-2);
        line-height:1.8;margin-bottom:8px">
        ${rq.manual.map(m => `<div>· ${esc(m.name)}：${esc(m.why)}</div>`).join('')}</div>` : ''}
      <button class="btn" data-act="perm-check">${iconSvg('refresh', 14)} 重新检测</button>
    </div>`;
  }

  // ---- 一键权限脚本（★ 2026-12-07）----
  if (State.permScript) {
    const sc = State.permScript;
    html += `<div class="card" style="margin-top:12px">
      <div style="font-weight:600;color:var(--ui-text);margin-bottom:6px">
        一键权限脚本（${esc(sc.filename)}）</div>
      <div style="font-size:12px;color:var(--ui-text-2);line-height:1.7;margin-bottom:8px">
        跑一次脚本：★ 自动检测当前缺哪些权限 → ★ 跳到对应的系统设置页 → ★ 打印精确的手动步骤。
        ★ <b>macOS 的「完全磁盘访问」无法脚本化授予</b>（★ 系统 SIP 保护），
        ★ 脚本只能检测并把你带到正确页面，★ 最后一步仍需你手动勾选。</div>
      <div style="display:flex;gap:8px;flex-wrap:wrap">
        <button class="btn" data-act="perm-script-download">${iconSvg('download', 14)} 下载脚本</button>
        <button class="btn" data-act="perm-script-copy">${iconSvg('clipboard', 14)} 复制全文</button>
      </div>
      <pre style="margin-top:10px;padding:10px;background:var(--ui-surface-2);
        border:1px solid var(--ui-line);border-radius:6px;font-size:11.5px;
        line-height:1.65;color:var(--ui-text-2);max-height:260px;overflow:auto;
        white-space:pre-wrap;word-break:break-all">${esc(sc.content)}</pre>
      ${(sc.notes || []).length ? `<div style="margin-top:8px">
        ${sc.notes.map(n => `<div style="font-size:12px;color:var(--ui-warn-text);
          line-height:1.7">· ${esc(n)}</div>`).join('')}</div>` : ''}
    </div>`;
  }

  // ---- 步骤（点开后展开） ----
  if (State.permHint && State.permHint.steps) {
    html += `<div class="card" style="margin-top:12px">
      <div style="font-weight:600;color:var(--ui-text);margin-bottom:8px">一次搞定步骤</div>
      <ol style="margin:0;padding-left:20px;font-size:12.5px;color:var(--ui-text-2);line-height:1.9">
        ${State.permHint.steps.map(x => `<li>${esc(x)}</li>`).join('')}
      </ol></div>`;
  }
  return html;
}


/* ══════════════════════════════════════════════════════════════════════
   ★ 一键清空历史信息（★ 2026-12-08 · ★ 只保留模型配置）
   ══════════════════════════════════════════════════════════════════════ */
function renderClearHistory() {
  const p = State.clearPlan;
  let html = `<div class="section">
    <span class="section-icon">${iconSvg(iconKeyFromEmoji('🧹'), 15)}</span>
    <span class="section-title">一键清空历史信息</span>
    <span class="section-desc">清掉所有业务历史，★ 只保留模型 / API 配置与界面偏好</span>
  </div>`;

  /* ★ 保留什么（★ ★ 让用户先知道不会丢什么）★ */
  html += `<div class="card" style="margin-bottom:16px">
    <div style="font-weight:600;color:var(--ui-text);margin-bottom:10px">会保留什么</div>
    <div style="font-size:12.5px;color:var(--ui-text-2);line-height:1.9">
      <div>· AI 引擎配置（★ 各 provider 的地址、★ 模型名、★ ★ API key 仍走环境变量）</div>
      <div>· 界面偏好（★ 主题、★ 配色、★ 卡片密度、★ 监控间隔）</div>
      <div>· 静态资源（★ 角色母版、★ 字库、★ 样式定义、★ 牌库等）</div>
    </div>
  </div>`;

  /* ★ 会清什么（★ ★ 先看清单再决定）★ */
  html += `<div class="card" style="margin-bottom:16px">
    <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:12px">
      <div style="font-weight:600;color:var(--ui-text);flex:1">会清掉什么</div>
      <button class="btn sm" data-act="clear-plan">查看清单</button>
    </div>
    <div id="clearPlanBox" style="font-size:12.5px;color:var(--ui-text-2);line-height:1.8">
      ${p ? renderClearPlanBox(p) : '★ 还没查。★ 点「查看清单」先看会清掉哪些表、★ 多少行。'}
    </div>
  </div>`;

  /* ★ 执行区（★ ★ 必须先勾复选框才允许点）★ */
  html += `<div class="card" style="margin-bottom:16px">
    <div style="font-weight:600;color:var(--ui-text);margin-bottom:10px">执行</div>
    <label style="display:flex;align-items:flex-start;gap:9px;font-size:13px;
                 color:var(--ui-text-2);line-height:1.7;cursor:pointer;margin-bottom:14px">
      <input type="checkbox" id="clearConfirm" style="margin-top:3px">
      <span>我确认清空上述历史数据。★ ★ 清空前会自动备份数据库，★ ★ 出错可以回滚。</span>
    </label>
    <button class="btn danger" data-act="clear-execute" id="clearExecBtn" disabled>
      确认清空历史信息
    </button>
    <div id="clearResult" style="margin-top:12px;font-size:12.5px;line-height:1.8"></div>
  </div>`;

  /* ★ 说明（★ ★ 诚实：★ ★ 清了就是真删了）★ */
  html += `<div style="font-size:12px;color:var(--ui-text-3);line-height:1.8">
    ★ 清空是**真删除**，★ ★ 不是「移到回收站」。
    ★ ★ 恢复方式只有一条：★ 执行前会自动在「备份还原」里生成一份备份，★ ★ 可从那里还原。
  </div>`;
  return html;
}

function renderClearPlanBox(p) {
  if (!p || !p.ok) {
    return `<span style="color:var(--ui-err-text)">★ 查询失败：${esc(p && p.error || '未知')}</span>`;
  }
  const rows = Object.entries(p.counts || {}).slice(0, 14);
  let s = `<div style="margin-bottom:10px">
    将清空 <b style="color:var(--ui-text)">${p.tables}</b> 张表里的
    <b style="color:var(--ui-text)">${Number(p.total_rows).toLocaleString()}</b> 行记录。
  </div>`;
  if (rows.length) {
    s += `<div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px">`;
    for (const [t, n] of rows) {
      s += `<span class="tag" style="font-size:11.5px">${esc(t)} ${Number(n).toLocaleString()}</span>`;
    }
    s += `</div>`;
  }
  if ((p.dropped_settings || []).length) {
    s += `<div style="font-size:12px;color:var(--ui-text-3)">
      同时清掉这些配置项：${esc(p.dropped_settings.join('、'))}</div>`;
  }
  return s;
}

/* ★ 复选框联动（★ ★ 没勾选就不许点「确认清空」）★ */
document.addEventListener('change', (ev) => {
  const t = ev.target;
  if (t && t.id === 'clearConfirm') {
    const btn = document.querySelector('#clearExecBtn');
    if (btn) btn.disabled = !t.checked;
  }
});

async function loadClearPlan() {
  try {
    const r = await api('/api/data/clear-plan');
    State.clearPlan = r;
    if (State.view === 'settings' && (State.settingsTab || 'ai') === 'clear') render();
  } catch (e) {
    State.clearPlan = { ok: false, error: String(e && e.message || e) };
    if (State.view === 'settings') render();
  }
}

async function execClearHistory() {
  const box = document.querySelector('#clearResult');
  const btn = document.querySelector('#clearExecBtn');
  if (!box || !btn) return;
  box.innerHTML = '<span style="color:var(--ui-text-3)">正在清空…</span>';
  btn.disabled = true;
  try {
    const r = await api('/api/data/clear', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ confirm: true })
    });
    if (r && r.ok) {
      box.innerHTML = `<div style="color:var(--ui-ok-text)">
        ★ 已清空 ${r.cleared_tables} 张表 / ${Number(r.cleared_rows).toLocaleString()} 行，
        移除 ${r.removed_paths} 个产出目录。
        ${r.backup ? `<br>备份：${esc(r.backup)}` : ''}
        <br>★ 模型配置与界面偏好已保留。
      </div>`;
      State.clearPlan = null;
      const cb = document.querySelector('#clearConfirm');
      if (cb) cb.checked = false;
    } else {
      box.innerHTML = `<span style="color:var(--ui-err-text)">★ 失败：${esc(r && r.error || '未知错误')}</span>`;
    }
  } catch (e) {
    box.innerHTML = `<span style="color:var(--ui-err-text)">★ 失败：${esc(String(e && e.message || e))}</span>`;
  } finally {
    btn.disabled = true;
  }
}

function renderSettings() {
  const S = State.settings;
  const tabs = [['ai', 'AI 引擎'], ['perm', '权限体检'], ['profile', '我的档案'],
                ['longterm', '长期记忆'],
                ['paths', '资料位置'], ['general', '通用'], ['login', '登录中心'],
                ['backup', '备份还原'],
                /* ★ 2026-12-10：★ 云备份（★ 传到网盘/NAS，★ 换电脑可恢复）*/
                ['cloud', '云备份'],
                /* ★ 2026-12-08：★ 「一键清空历史信息」（★ 只保留模型配置）*/
                ['clear', '清空历史'],
                ['registry', '注册表'], ['about', '关于']];
  let html = `<div style="margin-bottom:18px"><div class="segment">`;
  for (const [id, label] of tabs) {
    html += `<button class="${State.settingsTab === id ? 'on' : ''}" data-act="set-tab" data-tab="${id}">${label}</button>`;
  }
  html += `</div></div>`;

  const tab = State.settingsTab || 'ai';

  if (tab === 'ai') return html + renderAI();
  if (tab === 'cloud') {
    if (typeof CB !== 'undefined' && !State.cloudLoaded) {
      State.cloudLoaded = true;
      CB.load().then(() => { if (State.settingsTab === 'cloud') render(); });
    }
    return html + (typeof CB !== 'undefined' ? CB.render() : '<div class="empty">加载中…</div>');
  }

  if (tab === 'perm') return html + renderPermissions();

  /* ★ 2026-12-08：★ 一键清空历史信息 */
  if (tab === 'clear') {
    if (!State.clearPlan) setTimeout(loadClearPlan, 0);
    /* ★ 渲染后同步按钮状态（★ ★ 复选框默认不勾，★ ★ 按钮必须 disabled）★ */
    setTimeout(() => {
      const cb = document.querySelector('#clearConfirm');
      const btn = document.querySelector('#clearExecBtn');
      if (cb && btn) btn.disabled = !cb.checked;
    }, 0);
    return html + renderClearHistory();
  }

  if (tab === 'profile') return html + renderProfile();

  /* ★ 2026-12-07 长期记忆（★ 工作台级 · 对话自我沉淀） */
  if (tab === 'longterm') {
    if (!State.longterm) loadLongterm().then(render);
    return html + renderLongterm();
  }

  if (tab === 'paths') {
    html += `<div class="section">
      <span class="section-icon">${iconSvg(iconKeyFromEmoji('📁'), 15)}</span>
      <span class="section-title">资料保存位置</span>
      <span class="section-desc">数据、日志、备份分别存在哪里，可以改</span>
    </div><div class="card">`;
    if (!S) {
      html += `<div class="empty"><span class="loading"></span></div>`;
    } else {
      for (const p of S.paths) {
        html += `<div class="path-card">
          <div class="path-title">
            <span>${esc(p.icon)}</span>${esc(p.label)}
            <span class="tag ${p.exists ? 'green' : 'orange'}" style="margin-left:auto">
              ${p.exists ? '已就绪' : '未创建'}</span>
          </div>
          <div class="path-value">${esc(p.path)}</div>
          <div class="path-meta">${esc(p.desc)} · ${p.file_count} 个文件 · ${fmtSize(p.size_bytes)}</div>
          <div style="display:flex;gap:8px;margin-top:10px;flex-wrap:wrap">
            <button class="btn xs" data-act="reveal" data-path="${esc(p.path)}">${esc(revealVerb())}</button>
            <button class="btn xs" data-act="path-edit" data-key="${esc(p.key)}" data-path="${esc(p.path)}">更改位置</button>
          </div>
        </div>`;
      }
    }
    return html + `</div>`;
  }

  /* ★ 2026-12-04：登录中心（扫码登录各网站 → cookie 存 data/.env） */
  if (tab === 'login') {
    return html + (typeof renderLoginCenter === 'function'
      ? renderLoginCenter(tab)
      : '<div class="card"><div class="empty">加载中…</div></div>');
  }

  if (tab === 'general') {
    html += `<div class="section">
      <span class="section-icon">${iconSvg(iconKeyFromEmoji('⚙️'), 15)}</span>
      <span class="section-title">通用设置</span>
      <span class="section-desc">外观、监控、备份策略</span>
    </div><div class="card">`;
    if (S) {
      for (const s of S.schema) {
        const val = S.values[s.key];
        let ctrl = '';
        if (s.type === 'bool') {
          ctrl = `<div class="switch ${val ? 'on' : ''}" data-act="set-bool"
            data-key="${esc(s.key)}" data-value="${val ? 'false' : 'true'}"></div>`;
        } else if (s.type === 'select') {
          ctrl = `<select class="select sm" data-act="set-select" data-key="${esc(s.key)}">` +
            s.options.map(o => `<option value="${esc(o.value)}" ${o.value === val ? 'selected' : ''}>${esc(o.label)}</option>`).join('') +
            `</select>`;
        } else if (s.type === 'number') {
          ctrl = `<select class="select sm" data-act="set-select" data-key="${esc(s.key)}">` +
            s.options.map(o => `<option value="${o}" ${o === val ? 'selected' : ''}>${o} ${esc(s.unit || '')}</option>`).join('') +
            `</select>`;
        }
        html += `<div class="row">
          <span class="row-label" style="width:150px">${esc(s.label)}</span>
          <span class="row-value" style="color:var(--text-3);font-size:12px">${esc(s.desc)}</span>
          ${ctrl}
        </div>`;
      }
    }
    /* ★ 氛围切换 —— 只改 L2 品牌色/底色，L1 语义层自动跟随 */
    html += `<div class="row">
      <span class="row-label" style="width:150px">氛围</span>
      <span class="row-value" style="color:var(--text-3);font-size:12px">整体色调：标准 / 暖调 / 冷调 / 霓虹</span>
      <div class="segment">
        <button data-act="atmos" data-atmos="std" class="${(document.documentElement.dataset.atmos || 'std') === 'std' ? 'on' : ''}">标准</button>
        <button data-act="atmos" data-atmos="warm" class="${document.documentElement.dataset.atmos === 'warm' ? 'on' : ''}">暖调</button>
        <button data-act="atmos" data-atmos="cool" class="${document.documentElement.dataset.atmos === 'cool' ? 'on' : ''}">冷调</button>
        <button data-act="atmos" data-atmos="neon" class="${document.documentElement.dataset.atmos === 'neon' ? 'on' : ''}">霓虹</button>
      </div>
    </div>`;
    /* ★ 2026-12-07 粒子效果选择（8 种 + 关闭）
       —— 面板按钮与顶栏「粒子按钮」是同一套（V5Particles / localStorage['aihub-particles']）
       —— 这里给一个设置页入口，方便用户一眼看全所有效果。 */
    const pCur = (window.V5Particles && window.V5Particles.mode) || 'off';
    const pList = (window.V5Particles && window.V5Particles.EFFECTS) || [
      { key: 'off', label: '关闭' }, { key: 'dust', label: '飘尘' },
      { key: 'network', label: '光点连线' }, { key: 'bubble', label: '气泡上浮' },
      { key: 'star', label: '星点闪烁' }, { key: 'rain', label: '雨滴' },
      { key: 'snow', label: '雪花' }, { key: 'flow', label: '流光' },
      { key: 'firefly', label: '萤火虫' },
    ];
    html += `<div class="row">
      <span class="row-label" style="width:150px">粒子效果</span>
      <span class="row-value" style="color:var(--text-3);font-size:12px">页面背景装饰</span>
      <div class="segment">
        ${pList.map(function (e) {
          return `<button data-act="particle" data-particle="${e.key}" class="${pCur === e.key ? 'on' : ''}">${e.label}</button>`;
        }).join('')}
      </div>
    </div>`;
    return html + `</div>`;
  }

  if (tab === 'backup') {
    // ★ 2026-12-04：进这个页就把服务清单拉来（带体积预估）
    if (!State.backupServices.length && !State._bkSvcLoading) {
      State._bkSvcLoading = true;
      setTimeout(() => { State._bkSvcLoading = false; loadBackupServices(); }, 0);
    }
    const bk = State.backupOpts || {};
    html += `<div class="section">
      <span class="section-icon">${iconSvg(iconKeyFromEmoji('💾'), 15)}</span>
      <span class="section-title">备份与还原</span>
      <span class="section-desc">把整个工作台打包带走 —— 数据、模块源码、模型、配置</span>
    </div>

    <!-- ★ 2026-12-02 重做：原来的「立即备份」按钮只有一个，
         用户不知道包里有什么、也不知道模型和密钥能不能带走。 -->
    <div class="card" style="margin-bottom:16px">
      <div class="bk-opts">
        <div class="bk-opts-title">
          选要备份的服务
          <span class="bk-opts-hint">勾哪些就带走哪些 —— 本地产物默认不勾（跨设备无效）</span>
        </div>
        <div class="bk-svc-bar">
          <button class="btn sm" data-act="bk-sel-all">全选</button>
          <button class="btn sm" data-act="bk-sel-default">只选推荐</button>
          <button class="btn sm" data-act="bk-sel-none">全不选</button>
          <span class="bk-svc-est" id="bkEst">估算体积 —</span>
        </div>
        <div class="bk-svc-list" id="bkSvcList">${renderBackupServices()}</div>
      </div>
      <div class="row" style="margin-top:12px">
        <span class="row-label" style="width:80px">备注</span>
        <input class="input" id="bkNote" placeholder="例：迁移到公司电脑" style="flex:1">
        <button class="btn primary" data-act="backup-now">打包</button>
      </div>
      <div class="bk-progress" id="bkProgress" style="display:none">
        <div class="bk-progress-bar"><span id="bkProgBar"></span></div>
        <div class="bk-progress-t" id="bkProgText">准备中…</div>
      </div>
      </div>
      <div class="row" style="margin-top:12px">
        <span class="row-label" style="width:80px">备注</span>
        <input class="input" id="bkNote" placeholder="例：迁移到公司电脑" style="flex:1">
        <button class="btn primary" data-act="backup-now">打包</button>
      </div>
      <!-- ★★ 2026-12-04：真实路径 + 打开文件夹 + 迁移向导 -->
      <div class="bk-dir">
        <div class="bk-dir-t">包存在这里</div>
        <div class="bk-dir-p">
          <code class="mono" id="bkDirPath">${esc(State.backupDir || '读取中…')}</code>
          <button class="btn sm" data-act="backup-open-dir" title="在${esc(fileManager())}里打开这个文件夹">打开文件夹</button>
          <button class="btn sm" data-act="backup-copy-dir" title="复制路径">复制路径</button>
        </div>
        <div class="bk-dir-note">
          把这个 <code class="mono">.zip</code> 拷到另一台电脑 → 在那边用「上传备份包还原」或一键脚本恢复。
        </div>
      </div>
      <div class="muted" style="font-size:12px;margin-top:10px;display:flex;align-items:center;gap:10px;flex-wrap:wrap">
        <button class="btn sm" data-act="backup-cleanup">清理过期包（保留 3 天）</button>
        <span class="muted">共 ${State.backups.length} 个包</span>
      </div>
    </div>

    <!-- ★ 2026-12-02：全局开关（密钥等）-->
    <div class="card" style="margin-bottom:16px">
      <div class="bk-opts">
        <div class="bk-opts-title">其他选项</div>
        <label class="bk-opt ${bk.secrets ? 'on warn' : ''}">
          <input type="checkbox" id="bkSecrets" ${bk.secrets ? 'checked' : ''}>
          <span><b>在线模型 API 密钥</b><i>明文保存在包里。只在完全信任的机器间迁移时勾。<br>
            配好密钥后，在线模型（MiniMax / 百炼 / LM Studio）在新机器上直接可用</i></span>
        </label>
      </div>
    </div>

    <!-- ★★ 2026-12-04：迁移向导（打包 → 拷走 → 一键还原）-->
    <div class="card" style="margin-bottom:16px">
      <div class="bk-opts-title" style="margin-bottom:10px">搬到另一台电脑</div>
      <div class="bk-steps">
        <div class="bk-step">
          <div class="bk-step-n">1</div>
          <div class="bk-step-b">
            <b>在这台机器打包</b>
            <i>上面的「打包」按钮，选好要带的内容</i>
          </div>
        </div>
        <div class="bk-step">
          <div class="bk-step-n">2</div>
          <div class="bk-step-b">
            <b>把 .zip 拷过去</b>
            <i>拷贝到 U 盘 / 网盘 / AirDrop 都行</i>
          </div>
        </div>
        <div class="bk-step">
          <div class="bk-step-n">3</div>
          <div class="bk-step-b">
            <b>在新电脑上还原</b>
            <i>两种方式，任选</i>
            <div class="bk-step-ops">
              <button class="btn sm primary" data-act="backup-upload-restore">上传备份包还原</button>
              <button class="btn sm" data-act="backup-restore-from-path">从路径还原</button>
              <button class="btn sm" data-act="backup-script">看一键还原脚本</button>
            </div>
            <div class="bk-step-note">
              每个备份包里都自带 <code class="mono">restore_backup.py</code> 和
              <code class="mono">双击还原.command</code>。
              解压后<b>双击那个 .command</b> 就行 —— 它会还原、自动启动工作台、自动打开浏览器。
            </div>
          </div>
        </div>
      </div>
      <input type="file" id="bkUploadInput" accept=".zip,application/zip" style="display:none">
      <div class="bk-script-box" id="bkScriptBox" style="display:none"></div>
    </div>

    <div class="card">`;
    if (!State.backups.length) {
      html += `<div class="empty"><div class="empty-text">还没有备份</div></div>`;
    } else {
      for (const b of State.backups.slice(0, 12)) {
        const inc = b.includes || {};
        const tags = [];
        if (!inc || !Object.keys(inc).length) {
          tags.push('旧版包');
        } else {
          if (inc.db !== false) tags.push('数据');
          if (inc.modules) tags.push('源码');
          if (inc.hub_web) tags.push('前端');
          if (inc.models) tags.push('模型');
          if (inc.secrets) tags.push('密钥');
        }
        html += `<div class="backup-item">
          <span class="backup-name" title="${esc(b.filename)}">${esc(b.filename)}</span>
          <span class="backup-meta">${fmtTime(b.ts)} · ${fmtSize(b.size_bytes)}${b.note ? ' · ' + esc(b.note) : ''}</span>
          <span class="backup-tags">${tags.map(t => `<span class="tag">${t}</span>`).join('')}</span>
          <!-- ★ 2026-12-04：加「下载」—— 打包好了得能拿走 -->
          <a class="btn sm" data-act="backup-download" data-file="${esc(b.filename)}"
             href="/api/backup/${encodeURIComponent(b.filename)}/download"
             download="${esc(b.filename)}">下载</a>
          <button class="btn sm" data-act="restore" data-file="${esc(b.filename)}">还原</button>
          <button class="btn sm danger" data-act="delbackup" data-file="${esc(b.filename)}">删除</button>
        </div>`;
      }
    }
    html += `</div>`;

    /* ---- 差异预览结果（还原前必须先看这个）---- */
    if (State.backupDiff) {
      const d = State.backupDiff;
      html += `<div class="card" style="margin-top:16px;border-color:var(--flat-line-2)">
        <div class="bk-diff-head">
          <span class="section-icon">${iconSvg(iconKeyFromEmoji('🔍'), 15)}</span>
          <span class="section-title">还原预览：${esc(d.filename)}</span>
          ${d.destructive ? '<span class="tag" style="background:rgba(190,59,50,.14);color:var(--ui-err-text);border-color:rgba(190,59,50,.32)">⚠️ 会丢数据</span>' : '<span class="tag" style="background:rgba(11,129,89,.12);color:var(--ui-ok-text);border-color:rgba(11,129,89,.28)">✅ 安全</span>'}
        </div>
        <div class="bk-diff-facts">
          <div class="bk-fact"><span>备份时间</span><b>${esc(d.created_at || '—')}</b></div>
          <div class="bk-fact"><span>当前数据</span><b>${d.current_tables} 表 / ${d.current_rows} 行</b></div>
          <div class="bk-fact"><span>备份数据</span><b>${d.backup_tables} 表 / ${d.backup_rows} 行</b></div>
          <div class="bk-fact"><span>还原后</span><b style="color:${d.row_delta < 0 ? 'var(--ui-err-text)' : 'var(--ui-ok-text)'}">${d.row_delta >= 0 ? '+' : ''}${d.row_delta} 行</b></div>
        </div>
        ${d.destructive ? `<div class="bk-warn">
          ⚠️ 这个包比现在的数据<b>旧很多</b>，还原会覆盖现有数据。
          ${d.removed_tables.length ? `其中 <b>${d.removed_tables.length}</b> 张表会消失。` : ''}
          还原前会自动留一份回滚快照，但请确认这是你要的。
        </div>` : ''}
        ${d.changed_tables.length ? `<div class="bk-diff-list">
          <div class="bk-diff-list-t">数据量会变的表（前 10）</div>
          ${d.changed_tables.slice(0, 10).map(t =>
            `<div class="bk-diff-row"><span class="mono">${esc(t.table)}</span>
             <span>${t.current} → <b>${t.backup}</b></span>
             <span style="color:${t.delta < 0 ? 'var(--ui-err-text)' : 'var(--ui-ok-text)'}">${t.delta >= 0 ? '+' : ''}${t.delta}</span></div>`).join('')}
        </div>` : ''}
        <div class="bk-diff-list">
          <div class="bk-diff-list-t">还原范围</div>
          <div class="bk-scope">
            <label><input type="radio" name="bkScope" value="data" checked><span><b>只还原数据</b><i>数据库 + 配置，不动代码</i></span></label>
            <label><input type="radio" name="bkScope" value="all"><span><b>数据 + 代码</b><i>连带模块源码和工作台前端一起覆盖</i></span></label>
            ${d.has_model_config ? '<label><input type="radio" name="bkScope" value="full"><span><b>全部还原</b><i>再加在线模型配置' + (d.has_secrets ? '和密钥' : '') + '</i></span></label>' : ''}
          </div>
        </div>
        <div style="display:flex;gap:8px;margin-top:12px">
          <button class="btn primary" data-act="restore-confirm" data-file="${esc(d.filename)}">确认还原</button>
          <button class="btn" data-act="restore-cancel">取消</button>
        </div>
      </div>`;
    }
    return html;
  }

  if (tab === 'registry') {
    const reg = State.registry || {};
    const apps = reg.apps || [];
    const warnings = reg.warnings || [];

    // ---- 顶部：这个页面是干啥的 ----
    html += `<div class="section">
      <span class="section-icon">${iconSvg(iconKeyFromEmoji('📋'), 15)}</span>
      <span class="section-title">应用注册表</span>
      <span class="section-desc">工作台的「应用清单」</span>
      <div class="section-action">
        <button class="btn sm" data-act="reload-reg">重新加载</button>
        <button class="btn sm" data-act="validate-reg">校验</button>
      </div>
    </div>

    <div class="card" style="margin-bottom:16px">
      <div class="reg-what">
        <div class="reg-what-title">这一页是什么？</div>
        <p class="reg-what-p">
          <b>注册表</b>是工作台的「应用清单」——一份写在
          <code class="mono">registry.yaml</code> 里的名单，
          记录了<b>工作台认识哪些应用</b>、每个应用叫什么、在哪个分类、
          用哪个端口、怎么启动它。
        </p>
        <p class="reg-what-p">
          你在左边看到的每一个应用，都来自这份名单。
          工作台靠它来决定：<b>卡片怎么排、点开去哪、启停时跑什么命令</b>。
        </p>
        <p class="reg-what-p" style="margin-bottom:0">
          <b>一般不需要你动它。</b>
          改坏了会影响所有应用的启停 —— 除非你要自己加一个新应用，
          否则看看下面「有没有问题」就够了。
        </p>
      </div>
      <div class="reg-facts">
        <div class="reg-fact">
          <span class="reg-fact-k">清单文件</span>
          <span class="reg-fact-v mono">${esc(reg.source || 'registry.yaml')}</span>
        </div>
        <div class="reg-fact">
          <span class="reg-fact-k">应用总数</span>
          <span class="reg-fact-v">${apps.length} 个</span>
        </div>
        <div class="reg-fact">
          <span class="reg-fact-k">清单版本</span>
          <span class="reg-fact-v">v${esc(reg.version || '1')}</span>
        </div>
        <div class="reg-fact">
          <span class="reg-fact-k">健康状况</span>
          <span class="reg-fact-v">
            ${warnings.length
              ? `<span class="tag orange">${warnings.length} 条警告</span>`
              : '<span class="tag green">正常</span>'}
          </span>
        </div>
      </div>
    </div>`;

    // ---- 有没有问题（这是用户真正要看的）----
    if (warnings.length) {
      html += `<div class="section">
        <span class="section-icon">${iconSvg(iconKeyFromEmoji('⚠️'), 15)}</span>
        <span class="section-title">清单里的问题</span>
        <span class="section-desc">这些会导致应用起不来或显示不对</span>
      </div><div class="card" style="margin-bottom:16px">`;
      for (const w of warnings) {
        html += `<div class="row">
          <span class="tag orange">警告</span>
          <span class="row-value">${esc(w)}</span>
        </div>`;
      }
      html += `</div>`;
    }

    // ---- 按分类看（比一列长名单好读）----
    const cats = reg.categories || [];
    const groups = reg.groups || [];
    for (const g of groups) {
      const gApps = g.apps || [];
      if (!gApps.length) continue;
      const catMeta = cats.find(c => c.id === g.category);
      html += `<div class="section">
        <span class="section-icon">${iconSvg(iconKeyFromEmoji(catMeta?.icon || g.icon || 'package'), 15)}</span>
        <span class="section-title">${esc(g.desc || catMeta?.desc || g.category)}</span>
        <span class="section-desc">${gApps.length} 个应用</span>
      </div><div class="card" style="margin-bottom:14px">`;
      for (const a of gApps) {
        const st = statusOf(a.id);
        const stateText = {
          running: '在跑', stopped: '已停', failed: '起不来',
          degraded: '不响应', unknown: '未知',
        }[st?.state] || '';
        const stateCls = st?.state === 'running' ? 'green'
          : (st?.state === 'failed' || st?.state === 'degraded') ? 'orange' : '';
        html += `<div class="row reg-row">
          ${iconHtml(a.id, a.icon)}
          <span class="reg-row-name">${esc(a.name)}</span>
          <span class="reg-row-purpose">${esc(a.purpose || a.desc || '')}</span>
          ${a.port ? `<span class="tag mono">端口 ${a.port}</span>` : '<span class="tag">内置</span>'}
          ${stateText ? `<span class="tag ${stateCls}">${esc(stateText)}</span>` : ''}
          <button class="btn sm subtle" data-act="open-detail" data-id="${esc(a.id)}">详情</button>
        </div>`;
      }
      html += `</div>`;
    }

    // ---- 折叠：想看技术细节的人 ----
    html += `<details class="reg-raw">
      <summary>展开技术细节（ID / 类型 / 分类）</summary>
      <div class="card" style="margin-top:12px">`;
    for (const a of apps) {
      const st = statusOf(a.id);
      html += `<div class="row">
        ${iconHtml(a.id, a.icon)}
        <span style="width:132px;flex-shrink:0;font-weight:500">${esc(a.name)}</span>
        <span class="tag">${esc(KIND_TEXT[a.kind] || a.kind)}</span>
        <span class="tag">${esc(CATEGORY_TEXT[a.category] || a.category)}</span>
        ${a.port ? `<span class="row-value mono">端口 ${a.port}</span>` : '<span class="row-value mono">—</span>'}
        <span class="row-value mono" style="color:var(--text-4);flex-shrink:0">${esc(a.id)}</span>
        ${st ? `<span class="dot ${esc(st.state)}"></span>` : ''}
      </div>`;
    }
    html += `</div></details>`;
    return html;
  }

  // about
  html += `<div class="section">
    <span class="section-icon">${iconSvg(iconKeyFromEmoji('💻'), 15)}</span>
    <span class="section-title">系统信息</span>
  </div><div class="card">`;
  if (S?.system) {
    for (const [k, v] of Object.entries(S.system)) {
      html += `<div class="row"><span class="row-label">${esc(k)}</span>
        <span class="row-value mono">${esc(v)}</span></div>`;
    }
  }
  if (S?.disk) {
    for (const [k, v] of Object.entries(S.disk)) {
      html += `<div class="row"><span class="row-label">磁盘${esc(k)}</span>
        <span class="row-value mono">${esc(v)}</span></div>`;
    }
  }
  html += `<div class="row"><span class="row-label">界面外观</span><span class="row-value">
    <div class="segment">
      <button data-act="theme" data-theme="light" class="${document.documentElement.dataset.theme === 'light' ? 'on' : ''}">白天模式</button>
      <button data-act="theme" data-theme="dark" class="${document.documentElement.dataset.theme === 'dark' ? 'on' : ''}">黑暗模式</button>
    </div></span></div>`;
  html += `<div class="row"><span class="row-label">主题色</span><span class="row-value">
    <div class="segment">
      <button data-act="accent" data-accent="green" class="${document.documentElement.dataset.accent === 'green' ? 'on' : ''}">微信绿</button>
      <button data-act="accent" data-accent="cyan" class="${document.documentElement.dataset.accent === 'cyan' ? 'on' : ''}">科技青</button>
      <button data-act="accent" data-accent="violet" class="${document.documentElement.dataset.accent === 'violet' ? 'on' : ''}">星云紫</button>
    </div></span></div>`;
  return html + `</div>`;
}

/* ---------------- 渲染 ---------------- */

function render() {
  renderNav();
  const content = $('#content');

  if (State.loading && !State.status) {
    $('#viewTitle').textContent = '正在加载';
    $('#viewDesc').textContent = '';
    content.innerHTML = skeletonCards(8);
    return;
  }

  if (State.view === 'today') {
    $('#viewTitle').textContent = '今天';
    $('#viewDesc').textContent = '全部应用一眼看完';
    content.innerHTML = renderToday();
  } else if (State.view === 'settings') {
    $('#viewTitle').textContent = '设置';
    $('#viewDesc').textContent = 'AI 引擎 · 权限体检 · 资料位置 · 登录中心 · 备份 · 注册表';
    content.innerHTML = renderSettings();
    // ★ 权限体检预加载（★ 进设置页就把结果拉好，★ 切标签页不用等）
    if (!State.permissions) {
      loadPermissions().then(function () {
        if (State.view === 'settings' && (State.settingsTab || 'ai') === 'perm') render();
      });
    }
  } else {
    const g = (State.registry?.groups || []).find(x => x.category === State.view);
    $('#viewTitle').textContent = CATEGORY_TEXT[State.view] || State.view;
    $('#viewDesc').textContent = g?.desc || '';
    content.innerHTML = renderCategory(State.view);
  }

  $('#navSettings').classList.toggle('active', State.view === 'settings');
  bindContentEvents();
  /* ★ 2026-12-10：★ 云备份面板事件绑定 */
  if (typeof CB !== 'undefined' && State.settingsTab === 'cloud') CB.bind(content);
  wireBackupOpts();
  enhanceCards(content);
  /* ★ 2026-12-05 统一动效接入：卡片 hover 抬升 + 交错进场 + 按钮涟漪 */
  motionEnhance(content);
  /* ★ 状态变化脉冲（running↔stopped 切换时徽标跳一下） */
  motionWatchStatus();
}

/* ---------------- 详情浮层 ---------------- */

async function openDetail(appId) {
  const spec = (State.registry?.apps || []).find(a => a.id === appId);
  if (!spec) return;
  State.detailApp = appId;

  $('#detailIcon').innerHTML = iconHtml(spec.id, spec.icon);
  $('#detailTitle').textContent = spec.name;
  // 详情面板头部带上这个应用的专属色（用 --app-c，不污染全局 --accent）
  const th = spec.theme || {};
  $('#detail').style.setProperty('--app-c', th.accent || '#0E9F5B');
  $('#detail').style.setProperty('--app-bg1', th.bg1 || 'transparent');
  $('#detail').style.setProperty('--app-bg2', th.bg2 || 'transparent');
  $('#detailBody').innerHTML = `<div class="card"><div class="skeleton sk-line w60" style="height:14px"></div>
    <div class="skeleton sk-line w85" style="margin-top:10px"></div>
    <div class="skeleton sk-line w40" style="margin-top:10px"></div></div>`;
  $('#detail').classList.add('open');
  $('#mask').classList.add('open');

  let st = statusOf(appId);
  try {
    st = await api(`/api/status/${encodeURIComponent(appId)}?with_log=true`);
  } catch (e) { /* 用已有的 */ }

  let log = '';
  if (st?.kind === 'service') {
    try {
      const d = await api(`/api/log/${encodeURIComponent(appId)}?lines=120`);
      log = d.log || '';
    } catch (e) { /* 无日志 */ }
  }

  let html = `<div class="section" style="margin-top:0">
    <span class="section-icon">${iconSvg(iconKeyFromEmoji('📊'), 15)}</span><span class="section-title">运行状态</span>
  </div><div class="card">
    <div class="row"><span class="row-label">状态</span><span class="row-value">
      <span class="dot ${esc(st?.state || 'unknown')}"></span> ${esc(STATE_TEXT[st?.state] || '未知')}
    </span></div>
    ${st?.port ? `<div class="row"><span class="row-label">端口</span><span class="row-value mono">${st.port} · ${st.port_state === 'used' ? '占用中' : '空闲'}</span></div>` : ''}
    ${st?.http_status ? `<div class="row"><span class="row-label">HTTP</span><span class="row-value mono">${st.http_status} · ${st.latency_ms ?? '—'} ms</span></div>` : ''}
    ${st?.pid ? `<div class="row"><span class="row-label">进程号</span><span class="row-value mono">${st.pid}</span></div>` : ''}
    ${st?.since ? `<div class="row"><span class="row-label">已运行</span><span class="row-value">${esc(st.since)}</span></div>` : ''}
    ${st?.message ? `<div class="row"><span class="row-label">提示</span><span class="row-value">${esc(st.message)}</span></div>` : ''}
  </div>`;

  html += `<div class="section">
    <span class="section-icon">${iconSvg(iconKeyFromEmoji('ℹ️'), 15)}</span><span class="section-title">应用信息</span>
  </div><div class="card">
    <div class="row"><span class="row-label">用途</span><span class="row-value">${esc(spec.purpose || '—')}</span></div>
    <div class="row"><span class="row-label">说明</span><span class="row-value">${esc(spec.desc || '—')}</span></div>
    <div class="row"><span class="row-label">类型</span><span class="row-value">${esc(KIND_TEXT[spec.kind] || spec.kind)} · ${esc(CATEGORY_TEXT[spec.category] || spec.category)}</span></div>
    ${spec.version ? `<div class="row"><span class="row-label">版本</span><span class="row-value mono">${esc(spec.version)}</span></div>` : ''}
    ${spec.dev_date ? `<div class="row"><span class="row-label">开发时间</span><span class="row-value mono">${esc(spec.dev_date)}</span></div>` : ''}
    <div class="row"><span class="row-label">地址</span><span class="row-value mono">${esc(spec.url || '—')}</span></div>
    ${spec.stop_hint ? `<div class="row"><span class="row-label">停止方式</span><span class="row-value">${esc(spec.stop_hint)}</span></div>` : ''}
  </div>`;

  html += `<div class="section">
    <span class="section-icon">${iconSvg(iconKeyFromEmoji('🎛️'), 15)}</span><span class="section-title">操作</span>
  </div><div class="card"><div style="display:flex;gap:8px;flex-wrap:wrap">
    ${spec.managed && spec.kind === 'service' ? `
      <button class="btn primary" data-act="start" data-id="${esc(spec.id)}" data-open="1">▶ 启动并打开</button>
      <button class="btn danger" data-act="stop" data-id="${esc(spec.id)}">■ 停止</button>
      <button class="btn" data-act="restart" data-id="${esc(spec.id)}">↻ 重启</button>
      <button class="btn warn" data-act="repair" data-id="${esc(spec.id)}">修复</button>
      <button class="btn subtle" data-act="diagnose" data-id="${esc(spec.id)}">🔍 诊断</button>` : ''}
    ${spec.url ? `<button class="btn" data-act="stage" data-id="${esc(spec.id)}">⛶ 全屏打开</button>` : ''}
    ${spec.url ? `<button class="btn" data-act="open" data-id="${esc(spec.id)}">↗ 独立窗口</button>` : ''}
    <button class="btn subtle" data-act="remove" data-id="${esc(spec.id)}">从工作台移除</button>
  </div>
  <div class="row-hint" style="margin-top:10px;font-size:12px;color:var(--text-3);line-height:1.7">
    「修复」= 自愈：端口没人就启动；端口在听但不响应就重起；
    端口被别的程序占着就先清掉再起；一切正常则不动。
  </div></div>`;

  if (log) {
    html += `<div class="section">
      <span class="section-icon">${iconSvg(iconKeyFromEmoji('📋'), 15)}</span><span class="section-title">运行日志</span>
    </div><div class="log-box">${esc(log)}</div>`;
  }

  $('#detailBody').innerHTML = html;
  bindContentEvents($('#detailBody'));
}

function closeDetail() {
  $('#detail').classList.remove('open');
  $('#mask').classList.remove('open');
  State.detailApp = null;
}

/* ---------------- 服务舞台 ---------------- */

let stageTimer = null;
let stageLaunchToken = 0;

async function openStage(appId) {
  const spec = (State.registry?.apps || []).find(a => a.id === appId);
  if (!spec) return;

  const frame = $('#stageFrame');
  const loading = $('#stageLoading');
  const token = ++stageLaunchToken;

  // 舞台立刻打开（不等服务起来）——先给用户反馈
  $('#stageTitle').textContent = spec.name;
  $('#stageUrl').textContent = spec.url || '';
  $('#stageLoadText').textContent = spec.kind === 'service' ? '正在启动服务…' : '正在载入…';
  $('#stageLoadSub').textContent = spec.url || '';
  loading.classList.remove('hide');
  $('#stage').classList.add('open');

  const b = (State.registry?.banners || {})[appId];
  $('#stageBanner').innerHTML = b ? `<img src="${esc(b)}" alt="">` : '';

  // 先把已知的地址填上，服务已经在跑的话立刻就有画面
  if (spec.kind !== 'service' && spec.url) {
    State.stageApp = appId;
    frame.onload = () => {
      setTimeout(() => loading.classList.add('hide'), 180);
      setTimeout(broadcastStageModeNow, 120);
    };
    frame.src = spec.url;
  }

  // 启动服务（可能耗时，不阻塞界面）
  if (spec.kind === 'service') {
    try {
      const r = await api(`/api/apps/${encodeURIComponent(appId)}/launch`, {
        method: 'POST', body: { timeout: 50 },
      });
      if (token !== stageLaunchToken) return;   // 用户已经切走了
      if (!r.ok) {
        $('#stageLoadText').textContent = '服务启动失败';
        $('#stageLoadSub').textContent = r.message || r.state || '';
        toast(`${spec.name} 启动失败`, 'err');
        return;
      }
      State.stageApp = appId;
      $('#stageUrl').textContent = r.url || spec.url;
      frame.onload = () => {
        setTimeout(() => loading.classList.add('hide'), 180);
        // 模块加载完成后同步一次舞台模式（主题可能在加载期间变过）
        setTimeout(broadcastStageModeNow, 120);
      };
      frame.src = r.url || spec.url;
    } catch (e) {
      if (token !== stageLaunchToken) return;
      $('#stageLoadText').textContent = '启动出错';
      $('#stageLoadSub').textContent = e.message;
      toast('启动失败：' + e.message, 'err');
      return;
    }
  }

  // 兜底：8 秒后无论如何撤掉遮罩
  if (stageTimer) clearTimeout(stageTimer);
  stageTimer = setTimeout(() => loading.classList.add('hide'), 8000);
}

function closeStage() {
  stageLaunchToken++;            // 让在途的启动请求作废
  $('#stage').classList.remove('open');
  $('#stageFrame').src = 'about:blank';
  $('#stageLoading').classList.add('hide');
  State.stageApp = null;
}

function reloadStage() {
  const url = $('#stageUrl').textContent;
  if (!url || url === '—') return;
  const loading = $('#stageLoading');
  loading.classList.remove('hide');
  $('#stageLoadText').textContent = '正在重新加载…';
  $('#stageFrame').src = 'about:blank';
  setTimeout(() => { $('#stageFrame').src = url; }, 150);
}

/* ---------------- 动作 ---------------- */

/* ★ 启动后可选择「顺便打开」。
   用户点「启动」的预期是「我要用这个 app」，
   只在后台起进程、界面毫无变化 → 体验上等于「点了没反应」。
   openAfter=true 时：启动成功 → 直接开舞台。 */
async function startApp(id, openAfter = false) {
  State.busy.add(id); render();
  try {
    const r = await api(`/api/apps/${encodeURIComponent(id)}/start`, { method: 'POST', body: { timeout: 50 } });
    if (r.state === 'running') toast(`${r.name} 已启动`, 'ok');
    else if (r.state === 'failed') toast(`${r.name} 启动失败：${r.message || '看详情里的日志'}`, 'err');
    else toast(`${r.name}：${r.message || r.state}`);
  } catch (e) {
    toast('启动失败：' + e.message, 'err');
  } finally {
    motionEndSpinner();
    State.busy.delete(id);
    await refresh();
    if (State.detailApp === id) openDetail(id);
    // ★ 启动成功 → 关掉详情面板、打开舞台（用户就想进去用）
    if (openAfter) {
      // ★ 用 appStatus() 取状态（State.apps 不存在，状态在 State.status.apps）
      const st = statusOf(id);
      if (st && st.state === 'running') {
        closeDetail();
        await openStage(id);
      }
    }
  }
}

async function stopApp(id) {
  State.busy.add(id); render();
  try {
    const r = await api(`/api/apps/${encodeURIComponent(id)}/stop`, { method: 'POST' });
    if (r.state === 'running') toast(`${r.name} 未停止——${r.message || '可能不是工作台启动的'}`, 'err');
    else toast(`${r.name} 已停止`, 'ok');
  } catch (e) {
    toast('停止失败：' + e.message, 'err');
  } finally {
    motionEndSpinner();
    State.busy.delete(id);
    await refresh();
    if (State.detailApp === id) openDetail(id);
  }
}

async function restartApp(id) {
  State.busy.add(id); render();
  try {
    const r = await api(`/api/apps/${encodeURIComponent(id)}/restart`, { method: 'POST', body: { timeout: 50 } });
    toast(r.state === 'running' ? `${r.name} 已重启` : `${r.name}：${r.message || r.state}`,
      r.state === 'running' ? 'ok' : 'err');
  } catch (e) {
    toast('重启失败：' + e.message, 'err');
  } finally {
    State.busy.delete(id);
    await refresh();
    if (State.detailApp === id) openDetail(id);
  }
}

/* 修复：自愈。端口没人就启动；端口在听但不响应就重起；
   端口被别的程序占着就清掉再起；一切正常则不动。 */
async function repairApp(id) {
  State.busy.add(id); render();
  try {
    const r = await api(`/api/apps/${encodeURIComponent(id)}/repair`, { method: 'POST', body: { timeout: 50 } });
    if (r.state === 'running') {
      const note = r.message && r.message !== '已修复' ? `（${r.message}）` : '';
      toast(`${r.name} 修复完成${note}`, 'ok');
    } else {
      toast(`${r.name} 修复未成功：${r.message || r.state}`, 'err');
    }
  } catch (e) {
    toast('修复失败：' + e.message, 'err');
  } finally {
    State.busy.delete(id);
    await refresh();
    if (State.detailApp === id) openDetail(id);
  }
}

/* 诊断：把「为什么起不来」摊开成可执行的下一步。 */
async function diagnoseApp(id) {
  State.busy.add(id); render();
  try {
    const d = await api(`/api/apps/${encodeURIComponent(id)}/diagnose`);
    const lines = [];
    const st = d.app || {};
    lines.push(`状态：${st.state || '—'}${st.message ? ' · ' + st.message : ''}`);
    if (d.port) lines.push(`端口：${d.port}（${st.port_state === 'used' ? '已被占用' : '空闲'}）`);
    if (d.command && d.command.length) lines.push('启动命令：' + d.command.join(' '));
    for (const b of (d.blockers || [])) {
      lines.push(`占用进程 pid ${b.pid}：${b.cmd || '（未知）'}`);
      lines.push(`  → ${b.action}`);
    }
    for (const s of (d.steps || [])) lines.push('⚠ ' + s);
    const log = (d.log_tail || '').trim();
    if (log) lines.push('—— 日志尾部 ——\n' + log.split('\n').slice(-12).join('\n'));

    const html = `
      <div class="section"><span class="section-icon">${iconSvg(iconKeyFromEmoji('🔍'), 15)}</span><span class="section-title">诊断结果</span></div>
      <div class="card"><div class="log-box" style="white-space:pre-wrap">${esc(lines.join('\n') || '没有可报告的问题')}</div></div>`;
    const box = document.createElement('div');
    box.innerHTML = html;
    const body = $('#detailBody');
    body.insertBefore(box, body.firstChild);
    toast('诊断完成', 'ok');
  } catch (e) {
    toast('诊断失败：' + e.message, 'err');
  } finally {
    State.busy.delete(id);
    render();
  }
}

async function openApp(id) {
  try {
    await api(`/api/apps/${encodeURIComponent(id)}/open`, { method: 'POST' });
  } catch (e) {
    const spec = (State.registry?.apps || []).find(a => a.id === id);
    if (spec?.url) window.open(spec.url, '_blank');
    else toast('打不开：' + e.message, 'err');
  }
}

async function startAll() {
  const btn = $('#btnStartAll');
  btn.disabled = true;
  /* ★ 2026-12-05：加转圈小环（共享层 v5-spin），让「正在启动」看得见 */
  btn.innerHTML = '<span class="v5-spin"></span>启动中…';
  try {
    const r = await api('/api/apps/start-all', { method: 'POST', body: { timeout: 50 } });
    const ok = r.apps.filter(a => a.state === 'running').length;
    const bad = r.apps.filter(a => a.state === 'failed');
    if (bad.length) {
      toast(`${ok} 个启动成功，${bad.length} 个失败：${bad.map(b => b.name).join('、')}`, 'err');
    } else {
      toast(`${ok} 个服务已启动`, 'ok');
    }
  } catch (e) {
    toast('启动失败：' + e.message, 'err');
  } finally {
    btn.disabled = false;
    btn.innerHTML = '▶ 一键全启';
    await refresh();
  }
}

async function stopAll() {
  try {
    await api('/api/apps/stop-all', { method: 'POST' });
    toast('已全部停止', 'ok');
  } catch (e) {
    toast('停止失败：' + e.message, 'err');
  }
  await refresh();
}

/* 一键修复：所有服务并发自愈。
   覆盖：没起→起；半死不活→重起；端口被别人占→清掉再起；正常→不动。 */async function repairAll() {
  toast('正在修复所有服务…');
  try {
    const r = await api('/api/apps/repair-all', { method: 'POST', body: { timeout: 50 } });
    const apps = r.apps || [];
    const ok = apps.filter(a => a.state === 'running').length;
    const bad = apps.filter(a => a.state !== 'running');
    if (bad.length) {
      toast(`${ok} 个正常，${bad.length} 个仍有问题：${bad.map(b => b.name + '（' + (b.message || b.state) + '）').join('、')}`, 'err');
    } else {
      toast(`${ok} 个服务全部正常`, 'ok');
    }
  } catch (e) {
    toast('修复失败：' + e.message, 'err');
  }
  await refresh();
}

async function startGroup(cat) {
  const group = (State.registry?.groups || []).find(g => g.category === cat);
  if (!group) return;
  const ids = group.apps.filter(a => a.kind === 'service' && a.managed).map(a => a.id);
  if (!ids.length) { toast('本组没有可启动的服务'); return; }
  toast(`正在启动 ${ids.length} 个服务…`);
  for (const id of ids) {
    State.busy.add(id);
    render();
    await startApp(id);
  }
}

/* 校验注册表：检查清单文件本身有没有语法/字段问题。 */
async function validateRegistry() {
  try {
    const r = await api('/api/registry/validate', { method: 'POST' });
    if (r.ok) {
      const w = (r.warnings || []).length;
      toast(w ? `校验通过，但有 ${w} 条警告` : `校验通过：${r.apps} 个应用都正常`, w ? 'warn' : 'ok');
    } else {
      toast('校验未通过：' + (r.error || '未知问题'), 'err');
    }
  } catch (e) {
    toast('校验失败：' + e.message, 'err');
  }
  await refresh();
}

/* 重新加载注册表：从 registry.yaml 重新读一遍，丢弃内存里的旧版本。 */
async function reloadRegistry() {
  try {
    const r = await api('/api/registry/reload', { method: 'POST' });
    if (r.ok !== false) {
      // 后端返回的是**数量**（apps: 8），不是数组
      const n = Array.isArray(r.apps) ? r.apps.length : (r.apps || 0);
      toast(`已重新加载：${n} 个应用`, 'ok');
      State.registry = await api('/api/registry');
      render();
    } else {
      toast('重新加载失败：' + (r.error || '未知问题'), 'err');
    }
  } catch (e) {
    toast('重新加载失败：' + e.message, 'err');
  }
  await refresh();
}

/* ★ 2026-12-02 重做：打包选项可配、还原前先看差异、还原分级 */
function wireBackupOpts() {
  ['bkSecrets'].forEach(id => {
    const e = document.getElementById(id);
    if (!e) return;
    e.onchange = () => {
      const lab = e.closest('.bk-opt');
      if (lab) lab.classList.toggle('on', e.checked);
    };
  });
  // ★★ 2026-12-04：服务勾选框
  document.querySelectorAll('[data-svc]').forEach(e => {
    e.onchange = () => onBackupServiceToggle(e.dataset.svc, e.checked);
  });
}

function readBackupOpts() {
  const g = (id) => { const e = document.getElementById(id); return e ? e.checked : false; };
  return {
    db: g('bkDb'),
    modules: g('bkModules'),
    hubWeb: g('bkHubWeb'),
    modelManifest: g('bkModelManifest'),
    secrets: g('bkSecrets'),
    note: (document.getElementById('bkNote') || {}).value || '',
  };
}

/* ================================================================
 * ★★ 2026-12-04：按服务勾选备份
 * ================================================================ */

/** 渲染服务勾选列表（按 code / data / output 三层分组）。 */
function renderBackupServices() {
  const list = State.backupServices || [];
  if (!list.length) {
    return '<div class="muted" style="font-size:12px;padding:8px 0">正在读取服务清单…</div>';
  }
  const groups = [
    ['data', '数据与配置', '记录、档案、偏好 —— 真正值钱的东西'],
    ['code', '代码', '换机器后不用重写'],
    ['output', '本地产物', '这台机器生成的图片/视频 —— 跨设备用不上，默认不勾'],
  ];
  let html = '';
  for (const [layer, title, hint] of groups) {
    const items = list.filter(s => s.layer === layer);
    if (!items.length) continue;
    html += `<div class="bk-svc-group">
      <div class="bk-svc-group-h">${esc(title)}<span class="muted">${esc(hint)}</span></div>`;
    for (const s of items) {
      const on = !!State.backupSel[s.key];
      const noMigrate = s.migratable === false;
      html += `<label class="bk-svc${on ? ' on' : ''}${noMigrate ? ' nomig' : ''}">
        <input type="checkbox" data-svc="${esc(s.key)}" ${on ? 'checked' : ''}>
        <span class="bk-svc-name">${esc(s.name)}</span>
        <span class="bk-svc-size">${fmtSize(s.size_bytes || 0)}</span>
        <span class="bk-svc-desc">${esc(s.desc || '')}</span>
        ${noMigrate && s.reason ? `<span class="bk-svc-reason">${esc(s.reason)}</span>` : ''}
      </label>`;
    }
    html += '</div>';
  }
  return html;
}

/** 拉服务清单（带体积）+ 初始化勾选状态。 */
async function loadBackupServices() {
  try {
    const r = await api('/api/backup/services?include_sizes=true');
    State.backupServices = r.services || [];
    if (!Object.keys(State.backupSel).length) {
      const defs = new Set(r.defaults || []);
      for (const s of State.backupServices) {
        State.backupSel[s.key] = defs.has(s.key);
      }
    }
    render();
    refreshBackupEstimate();
  } catch (e) {
    toast('读取服务清单失败：' + e.message, 'err');
  }
}

/** 勾选变化 → 重新估算体积（走接口，拿到的是真实大小）。 */
let _estTimer = null;
async function refreshBackupEstimate() {
  const sel = Object.keys(State.backupSel).filter(k => State.backupSel[k]);
  const box = document.getElementById('bkEst');
  if (!box) return;
  if (!sel.length) { box.textContent = '估算体积 —（没选任何服务）'; return; }
  box.textContent = '估算体积 计算中…';
  clearTimeout(_estTimer);
  _estTimer = setTimeout(async () => {
    try {
      const r = await api('/api/backup/estimate', {
        method: 'POST', body: { services: sel },
      });
      State.backupEst = r.total_bytes || 0;
      const el = document.getElementById('bkEst');
      if (el) el.textContent = `估算体积 ${fmtSize(r.total_bytes || 0)}（${sel.length} 个服务）`;
    } catch (e) {
      const el = document.getElementById('bkEst');
      if (el) el.textContent = '估算失败';
    }
  }, 180);
}

/** 全选 / 只选推荐 / 全不选。 */
function setBackupSelection(mode) {
  const list = State.backupServices || [];
  if (mode === 'all') {
    for (const s of list) State.backupSel[s.key] = true;
  } else if (mode === 'none') {
    for (const s of list) State.backupSel[s.key] = false;
  } else {
    // 推荐 = 服务自己标的 default
    for (const s of list) State.backupSel[s.key] = s.default !== false && s.migratable !== false;
  }
  render();
  refreshBackupEstimate();
}

/** 勾选变化（事件委托）。 */
function onBackupServiceToggle(key, checked) {
  State.backupSel[key] = checked;
  // 局部更新样式，不整页重绘（避免输入框失焦）
  const el = document.querySelector(`[data-svc="${CSS.escape(key)}"]`);
  if (el) el.closest('.bk-svc').classList.toggle('on', checked);
  refreshBackupEstimate();
}

/** 轮询打包进度。 */
async function pollBackupJob(jobId) {
  try {
    const st = await api('/api/backup/progress/' + encodeURIComponent(jobId));
    State.backupJob = st;
    const box = document.getElementById('bkProgress');
    const bar = document.getElementById('bkProgBar');
    const txt = document.getElementById('bkProgText');
    if (box) box.style.display = '';
    if (bar) bar.style.width = Math.max(2, Math.min(100, st.progress || 0)) + '%';
    if (txt) txt.textContent = (st.message || '') + `　${Math.round(st.progress || 0)}%`;
    if (st.status === 'done') {
      const res = st.result || {};
      toast(`备份完成：${res.filename}（${fmtSize(res.size_bytes)}）`, 'ok');
      await loadBackups();
      await loadBackupServices();
      render();
      State.backupJob = null;
      return;
    }
    if (st.status === 'error') {
      toast('备份失败：' + (st.error || st.message || '未知错误'), 'err');
      const b = document.querySelector('[data-act=backup-now]');
      if (b) { b.disabled = false; b.textContent = '打包'; }
      render();
      State.backupJob = null;
      return;
    }
    setTimeout(() => pollBackupJob(jobId), 900);
  } catch (e) {
    toast('打包进度查询失败：' + e.message, 'err');
    const b = document.querySelector('[data-act=backup-now]');
    if (b) { b.disabled = false; b.textContent = '打包'; }
  }
}

async function doBackup() {
  // ★ 2026-12-04：按服务勾选（scope 仍管「数据/配置/代码/密钥」那一维）
  const sel = Object.keys(State.backupSel).filter(k => State.backupSel[k]);
  if (!sel.length) {
    return toast('至少要选一个服务', 'err');
  }
  const noteEl = document.getElementById('bkNote');
  const note = noteEl ? noteEl.value : '';
  const secretsEl = document.getElementById('bkSecrets');
  const secrets = !!(secretsEl && secretsEl.checked);
  if (secrets && !confirm(
    '把 API 密钥以**明文**打进备份包？\n\n' +
    '这个包如果传到不可信的地方，别人就能用你的模型额度。\n' +
    '只在你自己完全信任的机器之间迁移时才建议勾选。')) return;

  const btn = document.querySelector('[data-act=backup-now]');
  if (btn) { btn.disabled = true; btn.textContent = '打包中…'; }
  const box = document.getElementById('bkProgress');
  if (box) box.style.display = '';
  const bar = document.getElementById('bkProgBar');
  if (bar) bar.style.width = '2%';
  const txt = document.getElementById('bkProgText');
  if (txt) txt.textContent = '正在提交打包任务…';

  try {
    // ★ 异步打包 + 轮询进度（大包要很久，不能干等）
    const r = await api('/api/backup/create-async', {
      method: 'POST',
      body: { note: note || '手动备份', services: sel, include_secrets: secrets },
    });
    if (r.job_id) {
      await pollBackupJob(r.job_id);
    } else {
      toast('打包失败：后端没返回任务号', 'err');
      if (btn) { btn.disabled = false; btn.textContent = '打包'; }
    }
  } catch (e) {
    toast('备份失败：' + e.message, 'err');
    if (btn) { btn.disabled = false; btn.textContent = '打包'; }
  }
}

async function doBackupCleanup() {
  if (!confirm('清理超过 3 天的备份包？\n\n（最新的 3 个一定会保留）')) return;
  try {
    const r = await api('/api/backup/cleanup', {
      method: 'POST', body: { keep_days: 3, keep_min: 3 },
    });
    toast(r.removed_count
      ? `已清理 ${r.removed_count} 个，释放 ${fmtSize(r.freed_bytes)}`
      : '没有需要清理的包', 'ok');
    await loadBackups();
    render();
  } catch (e) {
    toast('清理失败：' + e.message, 'err');
  }
}

async function doRestore(filename) {
  /* ★ 先拉差异预览，不直接还原 —— 旧包会把新数据冲掉 */
  try {
    const d = await api(`/api/backup/${encodeURIComponent(filename)}/diff`);
    State.backupDiff = d;
    render();
    const el = document.querySelector('[data-act=restore-confirm]');
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' });
  } catch (e) {
    toast('无法读取备份：' + e.message, 'err');
  }
}

async function doRestoreConfirm(filename) {
  const scope = (document.querySelector('input[name=bkScope]:checked') || {}).value || 'data';
  const restoreSecrets = scope === 'full'
    && !!(document.querySelector('[name=bkScope][value=full]') || {}).checked;
  let msg = `确定还原 ${filename}？\n\n还原范围：${
    scope === 'data' ? '只还原数据（数据库 + 配置）'
      : scope === 'all' ? '数据 + 代码（模块源码 / 工作台前端会被覆盖）'
      : '全部（含在线模型配置' + (State.backupDiff && State.backupDiff.has_secrets ? '和密钥' : '') + '）'
  }\n\n还原前会自动存一份回滚快照。`;
  if (scope === 'full') {
    msg += '\n\n⚠️ 模型文件很大，还原可能需要很久。';
  }
  if (!confirm(msg)) return;
  const btn = document.querySelector('[data-act=restore-confirm]');
  if (btn) { btn.disabled = true; btn.textContent = '还原中…'; }
  try {
    const r = await api(`/api/backup/${encodeURIComponent(filename)}/restore`, {
      method: 'POST', body: { scope, restore_secrets: restoreSecrets },
    });
    toast(`已还原：${r.restored.join('、')}`, 'ok');
    State.backupDiff = null;
    await refreshAll();
    await loadBackups();
    render();
    toast('部分模块需要重启服务才能生效', 'ok');
  } catch (e) {
    toast('还原失败：' + e.message, 'err');
    if (btn) { btn.disabled = false; btn.textContent = '确认还原'; }
  }
}

async function doDeleteBackup(filename) {
  if (!confirm(`删除备份 ${filename}？`)) return;
  try {
    await api(`/api/backup/${encodeURIComponent(filename)}`, { method: 'DELETE' });
    toast('已删除');
    await loadBackups();
    render();
  } catch (e) {
    toast('删除失败：' + e.message, 'err');
  }
}

async function setSetting(key, value) {
  try {
    await api('/api/settings', { method: 'PUT', body: { key, value } });
    if (key === 'appearance.theme') setTheme(value, true);
    if (key === 'appearance.accent') setAccent(value, true);
    if (key === 'monitor.interval') restartPolling();
    toast('已保存');
  } catch (e) {
    toast('保存失败：' + e.message, 'err');
  }
  await loadSettings();
  render();
}

async function editPath(key, current) {
  const v = prompt('输入新的保存位置（可留空用默认值）：', current);
  if (v === null) return;
  try {
    await api('/api/paths', { method: 'PUT', body: { key, value: v.trim() } });
    toast('位置已更改');
    await loadSettings();
    render();
  } catch (e) {
    toast('更改失败：' + e.message, 'err');
  }
}

function setTheme(mode, silent) {
  /* ★ 2026-12-07：主题改**二态**（light / dark）。
     —— 'auto' 归一化成 'light'（向后兼容：老用户 localStorage 里的 auto 也能用）。
     —— 用户原话：「用月亮、太阳表示黑暗模式、白天模式」→ 不再有第三态。 */
  const next = (mode === 'dark') ? 'dark' : 'light';
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem('aihub-theme', next); } catch (e) { /* 无痕 */ }
  applyHubBackdropTheme();          // ★ 背景要跟着主题走
  document.dispatchEvent(new CustomEvent('themechange'));
  if (!silent) { toast('外观已切换'); render(); }
}

/* ============================================================
   ★ 2026-12-07 粒子效果切换
   —— 统一走 V5Particles（共享层 v5-particles.js）
   —— localStorage 键：'aihub-particles'
   ============================================================ */
function setParticle(key, silent) {
  const next = (key === 'off' || !key) ? 'off' : key;
  if (window.V5Particles && typeof window.V5Particles.set === 'function') {
    window.V5Particles.set(next);
  } else {
    try { localStorage.setItem('aihub-particles', next); } catch (e) { /* 无痕 */ }
  }
  try { localStorage.setItem('aihub-particles', next); } catch (e) { /* 无痕 */ }
  document.dispatchEvent(new CustomEvent('particlechange', { detail: { mode: next } }));
  if (!silent) { toast('粒子效果已切换'); render(); }
}

function setAccent(color, silent) {
  document.documentElement.dataset.accent = color;
  try { localStorage.setItem('aihub-accent', color); } catch (e) { /* 无痕 */ }
  document.dispatchEvent(new CustomEvent('themechange'));
  if (!silent) { toast('主题色已切换'); render(); }
}

/* ---------------- AI 引擎维护动作 ---------------- */

function engineDialog(title, p, fields) {
  // 用一个轻量浮层做表单
  const id = document.createElement('div');
  id.id = 'engineDialog';
  id.style.cssText = `position:fixed;inset:0;z-index:400;display:none;
    align-items:center;justify-content:center;background:rgba(10,14,20,.45);
    backdrop-filter:blur(6px)`;
  id.innerHTML = `
    <div style="width:460px;max-width:92vw;max-height:86vh;overflow:auto;
      background:var(--glass-3);backdrop-filter:var(--blur);
      border:1px solid var(--glass-border);border-radius:var(--radius-lg);
      box-shadow:var(--shadow-4);padding:24px">
      <div style="font-size:15px;font-weight:680;margin-bottom:18px">${esc(title)}</div>
      ${fields}
      <div style="display:flex;gap:9px;justify-content:flex-end;margin-top:20px">
        <button class="btn" data-dlg="cancel">取消</button>
        <button class="btn primary" data-dlg="ok">确定</button>
      </div>
    </div>`;
  document.body.appendChild(id);
  id.style.display = 'flex';
  id.querySelector('[data-dlg="cancel"]').onclick = () => id.remove();
  id.querySelector('[data-dlg="ok"]').onclick = () => {
    const out = {};
    id.querySelectorAll('[data-f]').forEach(el => {
      out[el.dataset.f] = el.type === 'number' ? Number(el.value) : el.value;
    });
    id.remove();
    onDialogOK(out);
  };
  return id;
}

async function aiAddDialog() {
  const types = Object.entries(State.aiTypes || {});
  const id = engineDialog('新增 AI 引擎', null, `
    <div class="field"><label class="field-label">引擎标识（英文，唯一）</label>
      <input class="input" data-f="id" placeholder="例如 my-engine"></div>
    <div class="field"><label class="field-label">显示名</label>
      <input class="input" data-f="label" placeholder="例如 我的引擎"></div>
    <div class="field"><label class="field-label">类型</label>
      <select class="select" data-f="type">
        ${types.map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join('')}
      </select></div>
    <div class="field"><label class="field-label">接口地址</label>
      <input class="input" data-f="base_url" placeholder="http://127.0.0.1:1235/v1"></div>
    <div class="field"><label class="field-label">默认模型（可留空）</label>
      <input class="input" data-f="model" placeholder="例如 qwen3.5-9b"></div>
    <div class="field"><label class="field-label">密钥环境变量名（可留空）</label>
      <input class="input" data-f="api_key_env" placeholder="例如 MINIMAX_API_KEY">
      <div class="field-hint">只填变量名，不填密钥本身。填了就从环境变量读。</div></div>
    <div class="field"><label class="field-label">优先级（小的先用）</label>
      <input class="input" type="number" data-f="priority" value="10"></div>
  `);
  id.onDialogOK = async (out) => {
    try {
      await api('/api/ai/providers', { method: 'POST', body: out });
      toast('引擎已添加', 'ok');
      await loadAI(); render();
    } catch (e) { toast('添加失败：' + e.message, 'err'); }
  };
}

async function aiEditDialog(pid) {
  const p = (State.aiConfig?.providers || []).find(x => x.id === pid);
  if (!p) return;
  const types = Object.entries(State.aiTypes || {});
  const id = engineDialog(`编辑 ${p.label || p.id}`, p, `
    <div class="field"><label class="field-label">显示名</label>
      <input class="input" data-f="label" value="${esc(p.label || '')}"></div>
    <div class="field"><label class="field-label">类型</label>
      <select class="select" data-f="type">
        ${types.map(([v, l]) => `<option value="${esc(v)}" ${v === p.type ? 'selected' : ''}>${esc(l)}</option>`).join('')}
      </select></div>
    <div class="field"><label class="field-label">接口地址</label>
      <input class="input" data-f="base_url" value="${esc(p.base_url || '')}"></div>
    <div class="field"><label class="field-label">默认模型</label>
      <input class="input" data-f="model" value="${esc(p.model || '')}"></div>
    <div class="field"><label class="field-label">密钥环境变量名</label>
      <input class="input" data-f="api_key_env" value="${esc(p.api_key_env || '')}"></div>
    <div class="field"><label class="field-label">优先级</label>
      <input class="input" type="number" data-f="priority" value="${esc(p.priority)}"></div>
    <div class="field"><label class="field-label">超时（秒）</label>
      <input class="input" type="number" data-f="timeout" value="${esc(p.timeout || 120)}"></div>
  `);
  id.onDialogOK = async (out) => {
    try {
      await api(`/api/ai/providers/${encodeURIComponent(pid)}`, { method: 'PATCH', body: out });
      toast('已保存', 'ok');
      await loadAI(); render();
    } catch (e) { toast('保存失败：' + e.message, 'err'); }
  };
}

async function aiDelete(pid) {
  if (!confirm(`确定删除引擎「${pid}」？`)) return;
  try {
    await api(`/api/ai/providers/${encodeURIComponent(pid)}`, { method: 'DELETE' });
    toast('已删除', 'ok');
    await loadAI(); render();
  } catch (e) { toast('删除失败：' + e.message, 'err'); }
}

/* ---------------- 移除应用 / 撤销 ---------------- */

/** 最近一次可撤销的移除（内存态，刷新页面就没了 —— 后端仍有备份档） */
let lastRemoved = null;
let undoTimer = null;

/**
 * 移除确认框。
 * 两个选项：
 *   - 仅从工作台移除（推荐）：注册表里摘掉，磁盘文件留着
 *   - 同时删除磁盘文件（危险）：真删文件，要二次确认
 */
function removeDialog(appId, detail) {
  const name = detail?.name || appId;
  const path = detail?.path || '';
  const hasPath = !!(detail && detail.path_exists && path);
  const running = detail?.state === 'running';

  const dlg = document.createElement('div');
  dlg.id = 'removeDialog';
  dlg.className = 'rm-dlg-mask';
  dlg.innerHTML = `
    <div class="rm-dlg" role="dialog" aria-modal="true" aria-label="移除应用">
      <div class="rm-dlg-head">
        <span class="rm-dlg-icon">🗑️</span>
        <div>
          <div class="rm-dlg-title">移除「${esc(name)}」</div>
          <div class="rm-dlg-sub">从工作台清单里拿掉这个应用</div>
        </div>
      </div>

      <div class="rm-dlg-body">
        <div class="rm-dlg-note">
          ${running ? '这个应用现在正在运行，会先把它停掉。' : '这个应用现在没有在运行。'}
          ${hasPath ? `磁盘上的文件会保留在 <code>${esc(path)}</code>。` : ''}
        </div>

        <label class="rm-opt rm-opt-safe">
          <input type="radio" name="rm-mode" value="keep" checked>
          <div class="rm-opt-main">
            <div class="rm-opt-title">仅从工作台移除<span class="rm-tag">推荐</span></div>
            <div class="rm-opt-desc">
              ${hasPath ? `文件保留在 ${esc(path)}，以后想用再放回来。` : '以后想用再放回来。'}
            </div>
          </div>
        </label>

        <label class="rm-opt rm-opt-danger">
          <input type="radio" name="rm-mode" value="purge">
          <div class="rm-opt-main">
            <div class="rm-opt-title">同时删除磁盘文件</div>
            <div class="rm-opt-desc">
              ${hasPath
                ? `<code>${esc(path)}</code> 会被<b>永久删除</b>，找不回来。`
                : '磁盘上已经没有这个文件了。'}
            </div>
          </div>
        </label>

        <div class="rm-dlg-warn" hidden>
          ⚠️ 再确认一次：下面这个文件夹会被<b>永久删除</b>，无法撤销。
          <div class="rm-warn-path">${esc(path)}</div>
        </div>
      </div>

      <div class="rm-dlg-foot">
        <button class="btn" data-rm="cancel">取消</button>
        <button class="btn danger" data-rm="ok">移除</button>
      </div>
    </div>`;
  document.body.appendChild(dlg);
  dlg.style.display = 'flex';

  const warn = dlg.querySelector('.rm-dlg-warn');
  const okBtn = dlg.querySelector('[data-rm="ok"]');

  // 选了「删除磁盘文件」→ 露出二次确认条，并把按钮变成危险措辞
  dlg.querySelectorAll('input[name="rm-mode"]').forEach(radio => {
    radio.onchange = () => {
      const purge = radio.value === 'purge' && radio.checked;
      warn.hidden = !purge;
      okBtn.textContent = purge ? '永久删除并移除' : '移除';
      okBtn.classList.toggle('danger', true);
    };
  });

  dlg.querySelector('[data-rm="cancel"]').onclick = () => dlg.remove();

  // 点遮罩空白处也关掉
  dlg.onclick = (ev) => { if (ev.target === dlg) dlg.remove(); };

  dlg.querySelector('[data-rm="ok"]').onclick = async () => {
    const purge = dlg.querySelector('input[name="rm-mode"]:checked')?.value === 'purge';
    okBtn.disabled = true;
    okBtn.textContent = '处理中…';
    dlg.remove();
    await doRemove(appId, purge);
  };

  return dlg;
}

/** 真正执行移除：调后端 → 刷新列表 → 弹撤销条 */
async function doRemove(appId, purge) {
  try {
    const r = await api(`/api/apps/${encodeURIComponent(appId)}/remove${purge ? '?purge=true' : ''}`,
      { method: 'POST' });
    lastRemoved = { id: appId, name: r.name, path: r.path, purged: !!r.purged };
    await Promise.all([loadRegistry(), loadStatus(), loadEvents()]);
    render();
    showUndo(r);
  } catch (e) {
    toast('移除失败：' + e.message, 'err');
  }
}

/** 底部撤销条：10 秒内可以把应用放回去 */
function showUndo(r) {
  if (undoTimer) clearTimeout(undoTimer);
  const old = document.getElementById('undoBar');
  if (old) old.remove();

  const bar = document.createElement('div');
  bar.id = 'undoBar';
  bar.className = 'undo-bar';

  const canUndo = !r.purged;   // 删了磁盘文件就没法「原样」撤销了
  bar.innerHTML = `
    <span class="undo-text">
      <b>已移除 ${esc(r.name)}</b>
      <span class="undo-sub">${r.purged
        ? '磁盘文件也已删除'
        : `文件保留在 ${esc(r.path || '—')}`}</span>
    </span>
    ${canUndo ? '<button class="btn sm undo-btn" data-undo="yes">撤销</button>' : ''}
    <button class="btn sm ghost undo-close" data-undo="no">知道了</button>`;
  document.body.appendChild(bar);
  requestAnimationFrame(() => bar.classList.add('show'));

  bar.querySelector('[data-undo="yes"]')?.addEventListener('click', async () => {
    bar.remove();
    if (undoTimer) clearTimeout(undoTimer);
    try {
      await api(`/api/apps/${encodeURIComponent(r.id)}/restore`, { method: 'POST' });
      await Promise.all([loadRegistry(), loadStatus(), loadEvents()]);
      render();
      toast(`已把「${r.name}」放回工作台`, 'ok');
    } catch (e) {
      toast('撤销失败：' + e.message, 'err');
    }
  });
  bar.querySelector('[data-undo="no"]').addEventListener('click', () => {
    bar.classList.remove('show');
    setTimeout(() => bar.remove(), 300);
  });

  undoTimer = setTimeout(() => {
    bar.classList.remove('show');
    setTimeout(() => bar.remove(), 300);
  }, 10000);
}

/** 点卡片上的「移除」 */
async function removeApp(appId) {
  let detail = null;
  try {
    detail = await api(`/api/apps/${encodeURIComponent(appId)}`);
  } catch (e) {
    detail = null;
  }
  const spec = (State.registry?.apps || []).find(x => x.id === appId);
  removeDialog(appId, {
    name: detail?.app?.name || spec?.name || appId,
    path: detail?.path || spec?.path || '',
    path_exists: detail ? detail.path_exists : true,
    state: detail?.state || statusOf(appId)?.state || 'unknown',
  });
}

async function aiSetDefault(pid) {
  try {
    await api(`/api/ai/providers/${encodeURIComponent(pid)}/route`, { method: 'POST' });
    toast('已设为默认引擎', 'ok');
    await loadAI(); render();
  } catch (e) { toast('设置失败：' + e.message, 'err'); }
}

async function aiLoadModels(pid) {
  toast('正在获取模型列表…');
  try {
    const d = await api(`/api/ai/models/${encodeURIComponent(pid)}`);
    const models = d.models || [];
    if (!models.length) { toast('这个引擎没有可用模型', 'err'); return; }
    // 把列表挂到内存里，重渲染时展开
    const cfg = State.aiConfig;
    const p = (cfg.providers || []).find(x => x.id === pid);
    if (p) p.__models = models;
    render();
    toast(`找到 ${models.length} 个模型`, 'ok');
  } catch (e) {
    toast('获取失败：' + e.message, 'err');
  }
}

async function aiSetModel(pid, model) {
  if (!model) return;
  try {
    await api(`/api/ai/providers/${encodeURIComponent(pid)}/model`, {
      method: 'POST', body: { model },
    });
    toast(`默认模型改为 ${model}`, 'ok');
    await loadAI(); render();
  } catch (e) { toast('设置失败：' + e.message, 'err'); }
}

async function aiTestChat() {
  const prompt = $('#aiTestPrompt')?.value?.trim();
  const pid = $('#aiTestProvider')?.value;
  if (!prompt) { toast('先写个问题', 'err'); return; }
  const box = $('#aiTestResult');
  box.innerHTML = `<div class="skeleton sk-line w85" style="height:14px"></div>
    <div class="skeleton sk-line w60" style="margin-top:10px"></div>`;
  try {
    const r = await api('/api/ai/chat', {
      method: 'POST',
      body: { messages: [{ role: 'user', content: prompt }], provider_id: pid || null },
    });
    box.innerHTML = `<div class="log-box" style="max-height:320px">${esc(r.text)}</div>
      <div style="font-size:11px;color:var(--text-4);margin-top:8px;font-family:var(--mono)">
        ${esc(r.provider)} / ${esc(r.model)} · ${r.latency_ms} ms${r.degraded ? ' · 已降级' : ''}</div>`;
  } catch (e) {
    box.innerHTML = `<div class="log-box" style="color:var(--red)">${esc(e.message)}</div>`;
  }
}

/* ============================================================
   ★ 我的档案 —— 保存 / 记忆管理
   ============================================================ */

async function saveProfile() {
  const data = collectProfile();
  try {
    await api('/api/profile', { method: 'PUT', body: data });
    await loadProfile();
    render();
    toast('档案已保存，各模块的 AI 现在认识你了', 'ok');
  } catch (e) {
    toast('保存失败：' + e.message, 'err');
  }
}

async function addMemory() {
  const inp = $('#pf-mem-text');
  const sel = $('#pf-mem-domain');
  if (!inp) return;
  const text = (inp.value || '').trim();
  if (!text) { toast('先写点什么', 'err'); return; }
  try {
    await api('/api/profile/memories', {
      method: 'POST',
      body: { content: text, domain: sel?.value || 'general', source: '用户手填' },
    });
    inp.value = '';
    await loadProfile();
    render();
    toast('记下了', 'ok');
  } catch (e) {
    toast('添加失败：' + e.message, 'err');
  }
}

/* ---------------- 长期记忆操作（★ 2026-12-07） ---------------- */

/** 手动加一条长期记忆 */
async function addLongterm() {
  const inp = $('#ltm-text');
  const sel = $('#ltm-cat');
  if (!inp) return;
  const text = (inp.value || '').trim();
  if (!text) { toast('先写点什么', 'err'); return; }
  try {
    await api('/api/longterm', {
      method: 'POST',
      body: {
        content: text,
        category: sel?.value || '其他',
        source_excerpt: text,     /* ★ 手动添加的溯源 = 自己写的内容 */
        confidence: 1.0,
      },
    });
    inp.value = '';
    await loadLongterm();
    render();
    toast('记下了 —— 之后每次对话模型都会看到它', 'ok');
  } catch (e) {
    toast('添加失败：' + e.message, 'err');
  }
}

/** 更新一条长期记忆（启用 / 停用 / 置顶 / 解冲突） */
async function patchLongterm(id, fields, okMsg) {
  try {
    await api('/api/longterm/' + id, { method: 'PATCH', body: fields });
    await loadLongterm();
    render();
    if (okMsg) toast(okMsg, 'ok');
  } catch (e) {
    toast('操作失败：' + e.message, 'err');
  }
}

async function deleteMemory(id) {
  if (!id) return;
  try {
    await api('/api/profile/memories/' + id, { method: 'DELETE' });
    await loadProfile();
    render();
    toast('已删除', 'ok');
  } catch (e) {
    toast('删除失败：' + e.message, 'err');
  }
}

/* ---------------- 事件绑定 ---------------- */

function bindContentEvents(root = document) {
  /* ★ ★ 2026-12-09：★ ★ ★ 首页 AI 对话框绑定 ★ ★ ★ */
  if (typeof bindHomeChat === 'function') bindHomeChat(root);
  $$('[data-act]', root).forEach(el => {
    el.onclick = (ev) => {
      ev.stopPropagation();
      const act = el.dataset.act;
      const id = el.dataset.id;
      const file = el.dataset.file;
      const path = el.dataset.path;
      switch (act) {
        case 'start': motionSpinner(el); startApp(id, el.dataset.open === '1'); break;
        case 'stop': motionSpinner(el); stopApp(id); break;
        case 'remove': removeApp(id); break;
        case 'open-detail': openDetail(id); break;
        case 'toggle-fold':
          if (State.collapsed.has(el.dataset.fold)) State.collapsed.delete(el.dataset.fold);
          else State.collapsed.add(el.dataset.fold);
          render();
          break;
        case 'restart': restartApp(id); break;
        case 'repair': repairApp(id); break;
        case 'diagnose': diagnoseApp(id); break;
        case 'open': openApp(id); break;
        case 'stage': openStage(id); break;
        case 'start-all': startAll(); break;
        case 'stop-all': stopAll(); break;
        case 'repair-all': repairAll(); break;
        case 'start-group': startGroup(el.dataset.cat); break;
        case 'restore': doRestore(file); break;
        case 'restore-confirm': doRestoreConfirm(file); break;
        case 'restore-cancel': State.backupDiff = null; render(); break;
        case 'delbackup': doDeleteBackup(file); break;
        case 'backup-now': doBackup(); break;
        case 'bk-sel-all': setBackupSelection('all'); break;
        case 'bk-sel-default': setBackupSelection('default'); break;
        case 'bk-sel-none': setBackupSelection('none'); break;
        case 'backup-cleanup': doBackupCleanup(); break;
        /* ★ 2026-12-04：迁移相关 */
        case 'backup-open-dir': openBackupDir(); break;
        case 'backup-copy-dir': copyBackupDir(); break;
        case 'backup-upload-restore': uploadBackupRestore(); break;
        case 'backup-script': showRestoreScript(); break;
        case 'backup-restore-from-path': restoreFromPath(); break;
        case 'validate-reg': validateRegistry(); break;
        case 'reload-reg': reloadRegistry(); break;
        case 'theme': setTheme(el.dataset.theme); break;
        /* ★ 2026-12-07 粒子效果切换（与顶栏粒子按钮同一套） */
        case 'particle': setParticle(el.dataset.particle); break;
        case 'atmos':
          if (window.V5Theme && window.V5Theme.setAtmos) {
            window.V5Theme.setAtmos(el.dataset.atmos);
            toast('氛围已切换');
            render();
          }
          break;
        case 'accent': setAccent(el.dataset.accent); break;
        case 'set-bool': setSetting(el.dataset.key, el.dataset.value === 'true'); break;
        case 'path-edit': editPath(el.dataset.key, path); break;
        case 'reveal':
          api('/api/paths/reveal', { method: 'POST', body: { path } })
            .then(() => toast('已在' + fileManager() + '中显示'))
            .catch(e => toast('打不开：' + e.message, 'err'));
          break;
        case 'set-tab': State.settingsTab = el.dataset.tab; render(); break;
        case 'perm-check':
          State.permissions = null; State.permHint = null;
          loadPermissions().then(function () { render(); });
          break;
        case 'perm-hint':
          api('/api/permissions/hint').then(function (r) {
            State.permHint = r; render();
          }).catch(function () {});
          break;
        case 'perm-open':
          api('/api/permissions/grant', { id: el.dataset.id }).then(function (r) {
            if (r && r.ok) toast(r.message || '已打开系统设置', 'ok');
            else toast((r && r.error) || '打开失败', 'err');
          }).catch(function (e) { toast('打开失败：' + e.message, 'err'); });
          break;
        /* ★ 2026-12-07：★ 快速申请（★ 弹系统提权对话框） */
        case 'perm-request':
          toast('正在弹系统提权窗口，★ 请在弹窗里点「好」', 'info');
          api('/api/permissions/request', { method: 'POST', body: { panels: [] } })
            .then(function (r) {
              State.permRequest = r;
              State.permissions = null; State.permHint = null;
              render();
              if (r && r.ok) toast(r.message || '已完成', 'ok');
              else toast((r && r.message) || '申请失败', 'err');
            }).catch(function (e) { toast('申请失败：' + e.message, 'err'); });
          break;
        /* ★ 2026-12-07：★ 一键权限脚本 */
        case 'perm-script':
          api('/api/permissions/script').then(function (r) {
            State.permScript = r; render();
            toast('已生成权限脚本，★ 请按下面的步骤执行', 'ok');
          }).catch(function (e) { toast('生成失败：' + e.message, 'err'); });
          break;
        case 'perm-script-copy':
          if (State.permScript) {
            var sc0 = State.permScript;
            if (navigator.clipboard && navigator.clipboard.writeText) {
              navigator.clipboard.writeText(sc0.content)
                .then(function () { toast('已复制脚本全文', 'ok'); })
                .catch(function () { toast('复制失败，★ 请手动选中复制', 'err'); });
            } else {
              toast('浏览器不支持自动复制，★ 请手动选中复制', 'err');
            }
          }
          break;
        case 'perm-script-download':
          if (State.permScript) {
            var sc1 = State.permScript;
            var blob = new Blob([sc1.content], { type: 'text/plain;charset=utf-8' });
            var a = document.createElement('a');
            a.href = URL.createObjectURL(blob);
            a.download = sc1.filename || 'aihub-permissions.sh';
            document.body.appendChild(a); a.click();
            setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 1200);
            toast('已下载 ' + (sc1.filename || ''), 'ok');
          }
          break;
        case 'ai-tab': State.aiTab = el.dataset.tab; render(); break;
        case 'prof-tab': State.profileTab = el.dataset.tab; render(); break;
        case 'profile-save': saveProfile(); break;
        case 'mem-add': addMemory(); break;
        case 'mem-del': deleteMemory(id); break;
        /* ★ 2026-12-07 长期记忆 */
        case 'ltm-filter':
          State.longtermFilter = el.dataset.tab; render(); break;
        case 'ltm-refresh':
          loadLongterm().then(function () { toast('已刷新'); render(); });
          break;
        case 'ltm-add': addLongterm(); break;
        case 'ltm-toggle':
          patchLongterm(id, { enabled: el.dataset.enabled === '1' },
            el.dataset.enabled === '1' ? '已启用' : '已停用（不再注入）');
          break;
        case 'ltm-pin':
          patchLongterm(id, { pinned: el.dataset.pinned === '1' },
            el.dataset.pinned === '1' ? '已置顶（永远注入）' : '已取消置顶');
          break;
        case 'ltm-resolve':
          patchLongterm(id, { clear_conflict: true }, '已解除冲突标记');
          break;
        case 'ltm-del':
          if (!confirm('删除这条长期记忆？删除后模型就看不到了。')) break;
          api('/api/longterm/' + id, { method: 'DELETE' })
            .then(function () { toast('已删除'); return loadLongterm(); })
            .then(function () { render(); })
            .catch(function (e) { toast('删除失败：' + e.message, 'err'); });
          break;
        case 'ltm-export':
          api('/api/longterm/export').then(function (d) {
            const blob = new Blob([JSON.stringify(d, null, 2)],
              { type: 'application/json' });
            const a = document.createElement('a');
            a.href = URL.createObjectURL(blob);
            a.download = 'aihub-longterm-' + new Date().toISOString().slice(0, 10) + '.json';
            a.click();
            URL.revokeObjectURL(a.href);
            toast('已导出 ' + (d.count || 0) + ' 条');
          }).catch(function (e) { toast('导出失败：' + e.message, 'err'); });
          break;
        case 'clear-plan':
        loadClearPlan();
        break;
      case 'clear-execute':
        execClearHistory();
        break;
      case 'ltm-clear':
          if (!confirm('清空全部长期记忆？此操作不可撤销。')) break;
          api('/api/longterm/clear', { method: 'POST' })
            .then(function (r) { toast('已清空 ' + (r.deleted || 0) + ' 条'); return loadLongterm(); })
            .then(function () { render(); })
            .catch(function (e) { toast('清空失败：' + e.message, 'err'); });
          break;
        case 'ltm-context':
          State.longtermShowContext = !State.longtermShowContext;
          if (State.longtermShowContext) {
            api('/api/longterm/context?top_k=8').then(function (c) {
              State.longtermContext = c; render();
            }).catch(function () { render(); });
          } else render();
          break;
        case 'ai-add': aiAddDialog(); break;
        case 'ai-edit': aiEditDialog(id); break;
        case 'ai-del': aiDelete(id); break;
        case 'ai-default': aiSetDefault(id); break;
        case 'ai-models': aiLoadModels(id); break;
        case 'ai-test': aiTestChat(); break;
        case 'ai-send': aiTestChat(); break;
        /* ★ 2026-12-04：登录中心 */
        default:
          if (typeof loginCenterAction === 'function'
              && loginCenterAction(act, el)) break;
      }
    };
  });

  $$('select[data-act="set-select"]', root).forEach(el => {
    el.onchange = () => {
      const raw = el.value;
      const num = Number(raw);
      setSetting(el.dataset.key, isNaN(num) ? raw : num);
    };
  });

  $$('select[data-act="ai-set-model"]', root).forEach(el => {
    el.onchange = () => aiSetModel(el.dataset.id, el.value);
  });

  $$('.app-card[data-app]', root).forEach(el => {
    el.onclick = (ev) => {
      if (ev.target.closest('button')) return;
      openDetail(el.dataset.app);
    };
  });
}

function switchView(v) {
  State.view = v;
  if (v === 'settings' && !State.settingsTab) State.settingsTab = 'ai';
  render();
  if (v === 'settings') {
    Promise.all([loadBackups(), loadAI(), loadSettings(), loadProfile()]).then(render);
  }
}

/* ---------------- 刷新 ---------------- */

async function refreshAll() {
  await Promise.all([loadRegistry(), loadStatus(), loadEvents()]);
  render();
}

async function refresh() {
  try {
    await Promise.all([loadStatus(), loadEvents()]);
    render();
  } catch (e) { /* 静默 */ }
}

function restartPolling() {
  if (State.pollTimer) clearInterval(State.pollTimer);
  const iv = Number(State.settings?.values?.['monitor.interval'] || 8);
  if (State.settings?.values?.['monitor.auto'] === false) return;
  State.pollTimer = setInterval(refresh, Math.max(3, iv) * 1000);
}

/* ---------------- 启动 ---------------- */

function initTheme() {
  /* ★ 2026-12-07：默认 'light'，'auto' 归一化为 'light' 并回写 */
  let t = 'light', a = 'green';
  try {
    // ★★ 2026-12-04：默认改为 **light**。
    //   原来默认 'dark' —— 但用户明确要求「整个软件浅色」，而且
    //   工作台与各模块**共用 localStorage key 'aihub-theme'**：
    //   工作台默认深色 → 切到玄学命理等模块也是深色
    //   → 用户看到的「玄学命理还是深色 UI」就是这么来的。
    //   → 统一成浅色，深色仍可手动切换。
    t = localStorage.getItem('aihub-theme') || 'light';
    a = localStorage.getItem('aihub-accent') || 'green';
  } catch (e) { /* 无痕 */ }
  /* ★ 归一化：'auto' → 'light'，并**回写** localStorage（向后兼容旧值） */
  if (t !== 'light' && t !== 'dark') t = 'light';
  try { localStorage.setItem('aihub-theme', t); } catch (e) { /* 无痕 */ }
  document.documentElement.dataset.theme = t;
  document.documentElement.dataset.accent = a;

  // ★ v5 有高清背景大图 —— 浅色主题会把毛玻璃洗白，图也几乎看不见。
  //   背景图存在时强制暗色；用户手动选了 light 也不强行改主题变量，
  //   只把 .v5-backdrop 的压暗层切到适合暗色的方案。
  if (document.querySelector('.v5-backdrop')) {
    document.documentElement.dataset.v5bg = '1';
  }
}

/* ============================================================
   v5 · 主程序高清背景
   —— 一张抽象的「智能工作台」氛围图，叠在所有内容之下
   —— 卡片、粒子、玻璃都浮在它上面，产生纵深
   ============================================================ */
/* ============================================================
   v5 · 主程序背景（主题感知）
   —— 暗色：图压得暗，让玻璃和文字浮起来
   —— 亮色：图要「退到纸后面」—— 提亮 + 加白纱 + 降饱和，
            否则深色大图配浅色玻璃 = 灰蒙蒙一片
   ============================================================ */
function applyHubBackdropTheme() {
  const bd = document.getElementById('hubBackdrop');
  if (!bd) return;
  const t = document.documentElement.dataset.theme;
  const light = t !== 'dark';   /* ★ 2026-12-07 二态：只有 dark 是暗色 */
  if (light) {
    bd.style.setProperty('--v5-bright', '1.28');
    bd.style.setProperty('--v5-sat', '0.34');
    bd.style.setProperty('--v5-scrim', '0.10');
  } else {
    bd.style.setProperty('--v5-bright', '0.80');
    bd.style.setProperty('--v5-sat', '0.68');
    bd.style.setProperty('--v5-scrim', '0.46');
  }
  broadcastStageMode(light);
}

/* ============================================================
   ★ 舞台模式广播（方案 A）
   —— 工作台亮色时，iframe 里的模块不去大图、改纯深底 + 卡片玻璃。
   —— 浅色玻璃 + 深色大图 = 灰蒙蒙，所以宁可去大图也不硬凑浅色。
   ============================================================ */
function broadcastStageMode(plain) {
  const frame = document.getElementById('stageFrame');
  if (!frame || !frame.contentWindow) return;
  try {
    frame.contentWindow.postMessage(
      { type: 'aihub:stage', plain: !!plain }, '*');
  } catch (e) { /* 跨域或尚未加载 */ }
}

/** 按当前主题判断并广播舞台模式 */
function broadcastStageModeNow() {
  const t = document.documentElement.dataset.theme;
  const light = t !== 'dark';   /* ★ 2026-12-07 二态：只有 dark 是暗色 */
  broadcastStageMode(light);
}

function initHubBackdrop() {
  const bd = document.getElementById('hubBackdrop');
  if (!bd) return;
  bd.style.setProperty('--v5-bg', `url("${HUB_BG}")`);
  document.body.classList.add('v5-on');
  applyHubBackdropTheme();
  const img = new Image();
  img.onload = () => bd.classList.add('v5-bg-ready');
  img.onerror = () => { bd.classList.add('v5-bg-ready'); };
  img.src = HUB_BG;
}

/** 给卡片加入场动画 + 指针光晕 */
function enhanceCards(root) {
  const scope = root || document;
  const cards = scope.querySelectorAll('.app-card');
  cards.forEach((el, i) => {
    el.classList.add('v5-rise');
    el.style.animationDelay = Math.min(i * 42, 520) + 'ms';
    if (el.dataset.v5Bound) return;
    el.dataset.v5Bound = '1';
    el.addEventListener('pointermove', (e) => {
      const r = el.getBoundingClientRect();
      el.style.setProperty('--mx', (e.clientX - r.left) + 'px');
      el.style.setProperty('--my', (e.clientY - r.top) + 'px');
    });
  });
}

/* ============================================================
   ★ 2026-12-05 统一交互动效（v5-motion）—— 工作台接入
   ------------------------------------------------------------
   动效层本身在 /assets/v5-motion.css + /assets/v5-motion.js（共享层定稿）。
   这里只做「接入」：把工作台的状态变化 / 按钮反馈 / 卡片进场
   接到共享层的类上，**不在工作台另写一套动画**。

   ★ 状态徽标变化 → 脉冲（V5Motion.activate + activateCard）
   ★ 卡片 hover    → v5-lift（2px，不夸张）
   ★ 启动/停止按钮 → 点击后 v5-spin 转圈直到请求返回
   ★ 卡片进场     → V5Motion.stagger（交错淡入）
   ============================================================ */

/* ★ 上一次每个 app 的状态（用来判断 running↔stopped 是否变了） */
const MotionState = { lastStatus: {}, booted: false };

/** ★ 状态徽标变化时脉冲一下（工作台的核心诉求：让「有变化」看得见） */
function motionWatchStatus() {
  const M = window.V5Motion;
  if (!M) return;
  const apps = State.status?.apps || [];
  let changed = false;
  for (const a of apps) {
    const prev = MotionState.lastStatus[a.id];
    const cur = a.state;
    if (prev !== undefined && prev !== cur) {
      changed = true;
      /* ★ 只在「跑起来 / 停下来」这种关键切换时脉冲 —— 避免每 8 秒轮询都闪 */
      if ((prev === 'running') !== (cur === 'running')) {
        const card = document.querySelector(`.app-card[data-app="${cssEsc(a.id)}"]`);
        const badge = card?.querySelector('.app-badge');
        if (badge) M.activate(badge);
        if (card) M.activateCard(card);
      }
    }
    MotionState.lastStatus[a.id] = cur;
  }
  return changed;
}

/** ★ 给 app id 做 CSS 转义（data-app 选择器里用） */
function cssEsc(s) {
  return String(s).replace(/["\\]/g, '\\$&');
}

/** ★ 启动/停止/修复按钮：点击后转圈，直到请求返回 */
function motionSpinner(btn) {
  const M = window.V5Motion;
  if (!M || !btn) return;
  btn.classList.add('v5-busy');
  /* ★ 不改按钮文案（会破坏布局），只在按钮里插一个转圈小环 */
  let sp = btn.querySelector('.v5-spin');
  if (!sp) {
    sp = document.createElement('span');
    sp.className = 'v5-spin';
    btn.insertBefore(sp, btn.firstChild);
  }
  /* ★ 记住它，请求回来时清掉（render() 会换掉 DOM，所以这里要主动收尾） */
  MotionState.spinning = btn;
  return sp;
}

function motionSpinnerStop(btn) {
  const sp = btn?.querySelector('.v5-spin');
  if (sp) sp.remove();
  btn?.classList.remove('v5-busy');
  if (MotionState.spinning === btn) MotionState.spinning = null;
}

/** ★ 请求结束（无论成败）统一收掉转圈 */
function motionEndSpinner() {
  if (MotionState.spinning) motionSpinnerStop(MotionState.spinning);
}

/** ★ 卡片 hover 微抬（2px）+ 首屏交错进场 */
function motionEnhance(root) {
  const M = window.V5Motion;
  const scope = root || document;
  if (!M) return;
  /* ★ 卡片 hover：v5-lift（共享层定义 hover translateY(-2px)） */
  scope.querySelectorAll('.app-card').forEach(el => {
    el.classList.add('v5-lift');
  });
  /* ★ 进场：共享层的 stagger（自动设 --i 做交错） */
  const cards = scope.querySelectorAll('.app-card');
  if (cards.length) M.stagger(cards, 'v5-rise');
  /* ★ 按钮按下反馈 + 涟漪（全局委托已接管，这里补一次显式接线，
       保证动态插入的按钮也有 v5-press） */
  M.init(scope);
}

/* ★★ 2026-12-07：★ 拉平台信息（★ 供 revealVerb()/fileManager() 用） */
async function loadPlatform() {
  try {
    const d = await api('/api/platform');
    if (d && d.os) State.platform = d;
  } catch (e) { /* 平台信息拉不到就用默认文案 */ }
}

function init() {
  initTheme();
  initHubBackdrop();
  /* ★ 2026-12-04：静态图标按钮填扁平 SVG */
  paintStaticIcons();
  State.settingsTab = 'ai';
  State.aiTab = 'engines';

  $('#btnRefresh').onclick = async () => {
    const b = $('#btnRefresh');
    b.style.opacity = '.5';
    await refreshAll();
    b.style.opacity = '1';
  };
  $('#btnStartAll').onclick = startAll;
  $('#btnRepairAll').onclick = repairAll;
  $('#detailClose').onclick = closeDetail;
  $('#mask').onclick = closeDetail;

  $('#stageBack').onclick = closeStage;
  $('#stageReload').onclick = reloadStage;
  $('#stageMin').onclick = closeStage;
  $('#stagePop').onclick = () => {
    const url = $('#stageUrl').textContent;
    if (url && url !== '—') window.open(url, '_blank');
  };

  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape') return;
    if ($('#stage').classList.contains('open')) { closeStage(); return; }
    closeDetail();
  });

  State.loading = true;
  render();

  refreshAll().then(async () => {
    await Promise.all([loadAI(), loadSettings(), loadPlatform()]);
    State.loading = false;
    render();
    restartPolling();
  }).catch(e => {
    State.loading = false;
    $('#content').innerHTML = `<div class="empty"><div class="empty-icon">⚠️</div>
      <div class="empty-text">加载失败</div><div class="empty-sub">${esc(e.message)}</div></div>`;
  });
}

document.addEventListener('DOMContentLoaded', init);
