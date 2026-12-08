/* ============================================================
   植物看台 · 前端
   —— 原生 JS，无构建步骤，无 npm
   —— 八模块：花园 / 待办 / 健康 / 日记 / 日历 / 问题 / 知识 / 报告
   ============================================================ */
'use strict';

// ---------------------------------------------------------------- 状态
const S = {
  meta: null,
  specimens: [],
  specStats: {},
  tasks: [],
  today: [],
  overdue: [],
  health: [],
  diaries: [],
  careLogs: [],
  issues: [],
  knowledge: [],
  reports: [],
  traits: [],
  style: {},
  calMonth: '',
  calData: null,
  tab: 'garden',
  // ★★ 2026-12-06 框选模式（★ 用户：★「能够框选植物」）
  multi: false,             // 是否处于多选模式
  sel: new Set(),           // ★ 已选中的植物 id 集合
  lastTab: 'garden',        // ★ 记住来之前的标签（★ 退出框选时回退）
  reportOpen: new Set(),
  // ★ v2
  profile: {},            // 用户档案（住址等）
  weather: null,          // 首页显示的天气
  aiHeroAnswer: '',       // 首页 AI 顾问的回答
  aiHeroBusy: false,
  aiHeroSpec: '',         // 首页 AI 顾问选中的植物
  currentSpec: null,      // 当前打开详情的植物
  // ★ 2026-11-30：AI 诊断
  diagnose: null,         // {specimenId, text, busy, result}
  pestLib: null,          // 病虫害图鉴缓存
  // ★ 2026-12-04 养护闭环
  streak: null,            // {streak, best, week_done, week_total, week_rate, today_done}
  milestones: [],          // 远期计划（下一个换盆窗口 / 恢复施肥日）
  msByKind: {},            // 远期计划按类型统计
  checkinBusy: false,      // 打卡中（防重复点）
  // ★★ 2026-12-07 养护建议（★「建议太机械」的整改）
  advice: [],              // 全园建议（advisor.advise_many 的结果）
  adviceBusy: false,
  adviceErr: '',
  specAdvice: {},          // specimen_id → 单株建议
};

// ---------------------------------------------------------------- 工具
const $  = (sel, root) => (root || document).querySelector(sel);
const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

/* ★ 后端下发的**整段文本**里带 emoji（如「🟠 生活方式有明确短板」、
   「档案梳理完毕。⚠️ 已满足诊断标准」）。
   把文本里**任意位置**的 emoji 换成行内 SVG，文字原样保留（支持 **粗体**）。
   —— 后端 .py 不动（数据保持原样），只改前端呈现。
   ★ 纯文本部分会做 HTML 转义；**粗体** 会转成 <b>。 */
function emoText(text, size) {
  if (typeof iconSvg !== 'function' || !text) return text || '';
  const s = String(text);
  /* 一个 emoji 基字符 + 可选的变体选择符/零宽连接符/组合记号 */
  const RE = /[\u{2100}-\u{21FF}\u{2300}-\u{23FF}\u{2460}-\u{24FF}\u{25A0}-\u{27BF}\u{2900}-\u{2BFF}\u{1F000}-\u{1FAFF}\u{3030}\u{303D}\u{3297}\u{3299}]+[\uFE0F\u200D\u20E3]*/gu;
  let out = '';
  let last = 0;
  let m;
  while ((m = RE.exec(s)) !== null) {
    const e = m[0];
    const key = iconKeyFromEmoji(e);
    out += emoBold(s.slice(last, m.index));
    if (key && key !== 'package') {
      out += iconSvg(key, size || 13);
    } else {
      out += esc(e);          /* 没映射 → 按原样保留（转义后安全） */
    }
    last = m.index + e.length;
  }
  out += emoBold(s.slice(last));
  return out;
}

/* ★ 文本转义 + **粗体** → <b>（emoText 的辅助） */
function emoBold(s) {
  return esc(s).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>');
}

/* ★ escE：emoji 感知的文本转义（只用���元素内容里，不能用在属性值里）。
   后端自由文本字段常带 emoji（如「❌ 运动禁忌」「🟠 中高风险」），
   这里把 emoji 换成行内 SVG，纯文本照常转义，**粗体** → <b>。 */
function escE(x, size) {
  return emoText(x, size || 12);
}

/* ============================================================
   ★ 2026-12-04 扁平单色图标（替掉 emoji 的 Apple 立体渲染）
   ---------------------------------------------------------------
   静态 HTML 用 `data-icon="key"` 占位 → paintStaticIcons() 统一填；
   动态内容直接调 iconSvg(key, size)；后端下发的 emoji 用 emoSvg()。
   ★ SVG 用 currentColor 描边 → 明暗主题自动适配。
   ============================================================ */
function paintStaticIcons() {
  if (typeof iconSvg !== 'function') return;
  document.querySelectorAll('[data-icon]').forEach(el => {
    if (el.querySelector('svg')) return;
    const size = Number(el.dataset.iconSize || 15);
    el.innerHTML = iconSvg(el.dataset.icon, size);
  });
}

/* ★ 后端下发的 emoji 在渲染处换成扁平 SVG */
function emoSvg(emoji, size, cls) {
  if (typeof iconSvg !== 'function' || !emoji) return '';
  return iconSvg(iconKeyFromEmoji(emoji), size || 15, cls || '');
}

/** 本地时区的今天（YYYY-MM-DD） */
function todayStr() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

function esc(v) {
  return String(v == null ? '' : v)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

function el(tag, attrs, html) {
  const n = document.createElement(tag);
  if (attrs) for (const k in attrs) {
    if (k === 'class') n.className = attrs[k];
    else if (k === 'html') n.innerHTML = attrs[k];
    else n.setAttribute(k, attrs[k]);
  }
  if (html != null) n.innerHTML = html;
  return n;
}

async function api(path, opts) {
  opts = opts || {};
  const init = { method: opts.method || 'GET', headers: {} };
  if (opts.body !== undefined) {
    init.headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(opts.body);
  }
  if (opts.form) init.body = opts.form;
  const r = await fetch(path, init);
  let data = null;
  try { data = await r.json(); } catch (e) { data = null; }
  if (!r.ok) {
    const msg = (data && (data.detail || data.error)) || ('请求失败 ' + r.status);
    throw new Error(typeof msg === 'string' ? msg : JSON.stringify(msg));
  }
  return data;
}

function toast(msg, kind) {
  const t = el('div', { class: 'toast' + (kind ? ' ' + kind : '') }, esc(msg));
  $('#toastWrap').appendChild(t);
  setTimeout(() => {
    t.style.transition = 'opacity .3s, transform .3s';
    t.style.opacity = '0';
    t.style.transform = 'translateY(-10px)';
    setTimeout(() => t.remove(), 320);
  }, 2600);
}

/** 极简 Markdown → HTML（报告/咨询正文用）。
 *  支持：# ## ### 标题、**粗体**、- 无序列表、1. 有序列表、段落。
 */
function md2html(text) {
  if (!text) return '';
  const lines = String(text).split('\n');
  let out = '';
  let listTag = '';        // 当前列表类型：'ul' | 'ol' | ''

  const inline = (s) => esc(s)
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/(?<![\w*])\*([^*\n]+)\*(?![\w*])/g, '<em>$1</em>');

  const closeList = () => {
    if (listTag) { out += '</' + listTag + '>'; listTag = ''; }
  };

  for (const raw of lines) {
    const l = raw.trim();
    if (!l) { closeList(); continue; }

    // 标题
    const h = l.match(/^(#{1,4})\s+(.+)$/);
    if (h) {
      closeList();
      const lvl = Math.min(4, h[1].length + 2);   // # → h3, ## → h4
      out += `<h${lvl}>${inline(h[2])}</h${lvl}>`;
      continue;
    }

    // 有序列表
    const ol = l.match(/^\d+[.、)]\s+(.+)$/);
    if (ol) {
      if (listTag !== 'ol') { closeList(); out += '<ol>'; listTag = 'ol'; }
      out += '<li>' + inline(ol[1]) + '</li>';
      continue;
    }

    // 无序列表
    const ul = l.match(/^[-*+]\s+(.+)$/);
    if (ul) {
      if (listTag !== 'ul') { closeList(); out += '<ul>'; listTag = 'ul'; }
      out += '<li>' + inline(ul[1]) + '</li>';
      continue;
    }

    closeList();
    out += '<p>' + inline(l) + '</p>';
  }
  closeList();
  return out;
}

/** 叶子图标（代替 emoji） */
const ICON = {
  leaf: '<svg viewBox="0 0 24 24" width="34" height="34" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M12 21V10"/><path d="M12 10c0-3.3-2.7-6-6-6 0 3.3 2.7 6 6 6Z"/><path d="M12 12c0-3.9 3.1-7 7-7 0 3.9-3.1 7-7 7Z"/><path d="M12 14c0-3.3-2.7-6-6-6 0 3.3 2.7 6 6 6Z"/><path d="M6 21h12"/></svg>',
  grid: '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/></svg>',
  check: '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M9 11l3 3 8-8"/><path d="M20 12v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h9"/></svg>',
  heart: '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M20.8 5.6a5 5 0 0 0-7.1 0L12 7.3l-1.7-1.7a5 5 0 1 0-7.1 7.1l8.8 8.8 8.8-8.8a5 5 0 0 0 0-7.1Z"/></svg>',
  book: '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2Z"/></svg>',
  calendar: '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/></svg>',
  alert: '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17h.01"/></svg>',
  bulb: '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M9 18h6M10 22h4"/><path d="M12 2a7 7 0 0 0-4 12.7V18h8v-3.3A7 7 0 0 0 12 2Z"/></svg>',
  chart: '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 3v18h18"/><path d="M7 15l4-5 3 3 5-7"/></svg>',
  chevron: '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 18l6-6-6-6"/></svg>',
  search: '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>',
  plus: '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M12 5v14M5 12h14"/></svg>',
  photo: '<svg viewBox="0 0 24 24" width="30" height="30" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8.5" cy="9.5" r="1.5"/><path d="m21 15-5-5L5 20"/></svg>',
  drop: '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2.7 6.7 8a7.5 7.5 0 1 0 10.6 0L12 2.7Z"/></svg>',
  sun: '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>',
  ruler: '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 8h18v8H3z"/><path d="M7 8v3M11 8v3M15 8v3M19 8v3"/></svg>',
};

/* ============================================================
   ★ 任务类型 → 扁平图标（不用 emoji）
   ------------------------------------------------------------
   任务类型是后端定的固定词表（store.TASK_KINDS / schedule.SCHEDULE_KINDS），
   这里按词表映射到图标；认不出来的退回默认图标，绝不显示 emoji。
   ============================================================ */
const KIND_ICON = {
  '浇水': 'droplet',
  '施肥': 'flask',
  '换盆': 'sprout',
  '除虫': 'shield',
  '喷雾': 'droplet',
  '修剪': 'scissors',
  '松土': 'ruler',
  '检查': 'search',
  '观察': 'eye',
  '喷药': 'shield',
  '其它': 'check',
  // ★★ 2026-12-06 新增（★ 自动待办更丰富）
  '转盆': 'refresh', '擦叶': 'eye', '采收': 'checkcircle', '授粉': 'sparkle',
  '通风': 'sun', '挪位': 'location', '防寒': 'shield', '换水': 'water',
  '营养液': 'flask', '拍照': 'camera', '查根': 'search', '支撑': 'layers',
  '采种': 'leaf', '提醒': 'bell',
};
/* 任务类型的语义色（用 CSS 里的类，不用内联色） */
const KIND_CLASS = {
  '浇水': 'k-water',
  '施肥': 'k-fert',
  '换盆': 'k-repot',
  '除虫': 'k-pest',
  '喷雾': 'k-spray',
  '修剪': 'k-prune',
  '松土': 'k-loosen',
  '检查': 'k-check',
  '观察': 'k-check',
  '喷药': 'k-pest',
  '其它': 'k-other',
  // ★★ 2026-12-06 新增
  '转盆': 'k-repot', '擦叶': 'k-check', '采收': 'k-fert', '授粉': 'k-fert',
  '通风': 'k-check', '挪位': 'k-check', '防寒': 'k-check', '换水': 'k-water',
  '营养液': 'k-fert', '拍照': 'k-check', '查根': 'k-check', '支撑': 'k-repot',
  '采种': 'k-fert', '提醒': 'k-check',
};

function kindIcon(kind, size) {
  const key = KIND_ICON[kind] || 'check';
  if (typeof iconSvg === 'function') return iconSvg(key, size || 13);
  return '';
}
function kindClass(kind) {
  return KIND_CLASS[kind] || 'k-other';
}
/** 任务类型的中文短标签（前端自己列一份，跟后端词表对齐） */
const KIND_LABEL = {
  '浇水': '浇水', '施肥': '施肥', '换盆': '换盆', '除虫': '除虫',
  '喷雾': '喷雾', '修剪': '修剪', '松土': '松土', '检查': '检查',
  '观察': '观察', '喷药': '喷药', '其它': '其它',
  // ★★ 2026-12-06 新增（★ 自动待办更丰富）
  '转盆': '转盆', '擦叶': '擦叶', '采收': '采收', '授粉': '授粉',
  '通风': '通风', '挪位': '挪位', '防寒': '防寒', '换水': '换水',
  '营养液': '浇营养液', '拍照': '拍照', '查根': '查根', '支撑': '支撑',
  '采种': '采种', '提醒': '提醒',
};

// ---------------------------------------------------------------- 标签页定义
const TABS = [
  { id: 'garden',   name: '植物花园', icon: 'grid',     desc: '所有植物的总览' },
  { id: 'today',    name: '今日待办', icon: 'check',    desc: '今天要做的养护事项' },
  { id: 'health',   name: '健康观察', icon: 'heart',    desc: '状态记录：健康 / 亚健康 / 病态' },
  { id: 'diary',    name: '成长日记', icon: 'book',     desc: '生长记录与照片' },
  { id: 'calendar', name: '养护日历', icon: 'calendar', desc: '浇水 / 施肥 / 换盆计划' },
  { id: 'issues',   name: '问题记录', icon: 'alert',    desc: '病虫害与异常处理' },
  { id: 'knowledge',name: '知识卡',   icon: 'bulb',     desc: '养护知识库 · 可问 AI' },
  { id: 'report',   name: '养花报告', icon: 'chart',    desc: '阶段性汇总报告' },
];

// ---------------------------------------------------------------- 导航
function renderNav() {
  const nav = $('#navTabs');
  nav.innerHTML = '';
  const counts = {
    today: S.today.filter(t => t.status === '待办').length,
    issues: S.issues.filter(i => i.status !== '已解决').length,
    garden: S.specimens.length,
  };
  TABS.forEach(t => {
    const n = el('div', { class: 'nav-item' + (S.tab === t.id ? ' active' : ''),
                          'data-tab': t.id },
      `<div class="nav-icon">${ICON[t.icon]}</div><div class="nav-label">${esc(t.name)}</div>`);
    const c = counts[t.id];
    if (c) {
      n.appendChild(el('div', { class: 'nav-badge' + (t.id === 'garden' ? ' muted' : '') },
        String(c)));
    }
    n.onclick = () => switchTab(t.id);
    nav.appendChild(n);
  });
}

function switchTab(id) {
  S.tab = id;
  const t = TABS.find(x => x.id === id);
  $('#viewTitle').textContent = t.name;
  $('#viewDesc').textContent = t.desc;
  renderNav();
  renderView();
  $('#content').scrollTop = 0;
  // 日历要单独拉一次（数据量按月取）
  if (id === 'calendar' && !S.calData) loadCalendar().then(renderView);
}

// ---------------------------------------------------------------- 顶栏按钮
function setActions(html) { $('#viewActions').innerHTML = html || ''; }

function btn(label, act, cls) {
  return `<button class="btn ${cls || ''}" data-act="${act}">${label}</button>`;
}

// ================================================================
// 渲染分发
// ================================================================
function renderView() {
  const c = $('#content');
  c.innerHTML = '';
  switch (S.tab) {
    case 'garden':    renderGarden(c); break;
    case 'today':     renderToday(c); break;
    case 'health':    renderHealth(c); break;
    case 'diary':     renderDiary(c); break;
    case 'calendar':  renderCalendar(c); break;
    case 'issues':    renderIssues(c); break;
    case 'knowledge': renderKnowledge(c); break;
    case 'report':    renderReport(c); break;
  }
  wireView();
}

// ---------------------------------------------------------------- 1. 植物花园
function renderGarden(c) {
  setActions(btn(ICON.plus + ' 添加植物', 'add-spec', 'primary'));

  // ★★ 2026-12-06 框选模式（★ 用户：★「能够框选植物」）
  //   · 点「框选」进多选模式 → ★ 卡片上出复选框
  //   · 顶部出批量工具条：★ 全部浇水 / 全部施肥 / 巡检 / 生成计划
  //   · ★ 框选模式下仍可直接点卡片切换选中
  const batchBar = el('div', { class: 'batch-bar' + (S.multi ? ' on' : ''),
    'data-batch-bar': '1' }, `
    <button class="btn xs" data-act="toggle-multi">${S.multi ? '退出框选' : '框选植物'}</button>
    ${S.multi ? `
      <span class="batch-count">已选 <b id="batchCount">0</b> 株</span>
      <span class="batch-sep"></span>
      <button class="btn xs" data-act="batch-all">全选</button>
      <button class="btn xs" data-act="batch-water" data-multi-act="water">全部浇水</button>
      <button class="btn xs" data-act="batch-fert" data-multi-act="fertilize">全部施肥</button>
      <button class="btn xs" data-act="batch-check" data-multi-act="check">批量巡检</button>
      <button class="btn xs" data-act="batch-plan" data-multi-act="plan">生成计划</button>
    ` : ''}
  `);
  c.appendChild(batchBar);

  // ★ AI 养护顾问 —— 置顶大卡片（一进模块就能看到）
  c.appendChild(renderAIHero());

  // ★★ 2026-12-07 · 养护建议（★「建议太机械」的整改）
  //   ★ 按 **物种 / 季节 / 环境** 三轴差异化，每条带「为什么 + 怎么做」
  c.appendChild(renderAdvicePanel());

  // 用户档案卡片（住址等）
  c.appendChild(renderProfileCard());

  const st = S.specStats;
  c.appendChild(el('div', { class: 'stat-row' }, `
    <div class="stat"><div class="stat-label">在养植物</div>
      <div class="stat-value green">${st.total || 0}</div>
      <div class="stat-sub">${esc(S.meta ? S.meta.statuses.join(' / ') : '')}</div></div>
    <div class="stat"><div class="stat-label">健康</div>
      <div class="stat-value">${st.healthy || 0}</div>
      <div class="stat-sub">状态良好</div></div>
    <div class="stat"><div class="stat-label">亚健康</div>
      <div class="stat-value orange">${st.subhealthy || 0}</div>
      <div class="stat-sub">需要关注</div></div>
    <div class="stat"><div class="stat-label">病态</div>
      <div class="stat-value red">${st.sick || 0}</div>
      <div class="stat-sub">急需处理</div></div>
  `));

  if (!S.specimens.length) {
    c.appendChild(el('div', { class: 'empty' },
      `<div class="empty-icon">${ICON.leaf}</div>
       <div class="empty-text">花园还是空的</div>
       <div class="empty-sub">点右上角「添加植物」记录第一株</div>`));
    return;
  }

  const grid = el('div', { class: 'grid' });
  S.specimens.forEach(sp => {
    const badgeCls = sp.status === '健康' ? 'ok' : (sp.status === '病态' ? 'err' : 'warn');
    const selCls = S.multi ? ' multi' : '';
    const card = el('div', { class: 'plant-card' + selCls +
      (S.multi && S.sel.has(sp.id) ? ' selected' : ''),
      'data-spec': sp.id }, `
      <div class="plant-poster"></div>
      ${S.multi ? `<div class="plant-check${S.sel.has(sp.id) ? ' on' : ''}" data-act="toggle-select" data-id="${sp.id}">
        ${S.sel.has(sp.id) ? ICON.check : ''}</div>` : ''}
      <div class="state-badge ${badgeCls}">${esc(sp.status)}</div>
      <div class="card-del" data-act="del-spec-card" data-id="${sp.id}" title="删除这株植物">
        <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor"
             stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6"/><path d="M10 11v6M14 11v6"/>
        </svg>
      </div>
      <div class="plant-hero">
        <div class="plant-avatar">${sp.photo
          ? `<img src="/uploads/${esc(sp.photo)}" style="width:100%;height:100%;object-fit:cover;border-radius:21px">`
          : ICON.leaf}</div>
        <div>
          <div class="plant-name">${esc(sp.name)}</div>
          ${sp.species ? `<div class="plant-species">${esc(sp.species)}</div>` : ''}
        </div>
      </div>
      <div class="plant-info">
        <div class="plant-meta">
          <span class="tag green">${esc(sp.category || '观叶')}</span>
          ${sp.location ? `<span class="tag plain">${esc(sp.location)}</span>` : ''}
          ${sp.pot_size ? `<span class="tag plain">${esc(sp.pot_size)}</span>` : ''}
        </div>
        ${planStrip(sp.plan)}
        <div class="plant-sub">
          <span>${ICON.drop} ${sp.water_freq} 天</span>
          ${sp.fert_freq ? `<span>${ICON.bulb} ${sp.fert_freq} 天</span>` : ''}
          ${sp.height_cm ? `<span>${ICON.ruler} ${esc(sp.height_cm)} cm</span>` : ''}
          <span>${ICON.book} ${sp.diary_count || 0} 篇日记</span>
          ${sp.last_score != null ? `<span>${ICON.heart} ${sp.last_score} 分</span>` : ''}
        </div>
      </div>
    `);
    grid.appendChild(card);
  });
  c.appendChild(grid);
}

// ---------------------------------------------------------------- ★ 养护方案组件
/**
 * 一张植物卡上的「今天怎么养」条。
 * 数据全部来自后端 care.py 算出来的 plan，不是存的静态字段 ——
 * 天气一变，下次刷新就是新建议。
 */
function planStrip(plan) {
  if (!plan || plan.error) {
    return `<div class="plan-strip"><div class="plan-main">
      <span class="plan-act muted">方案暂时算不出来</span></div></div>`;
  }
  const urgent = plan.water_urgent || (plan.water_due_in != null && plan.water_due_in <= 0);
  const icon = urgent ? ICON.alert : ICON.drop;
  const risk = (plan.risks || [])[0];
  return `
    <div class="plan-strip ${urgent ? 'urgent' : ''}">
      <div class="plan-main">
        <span class="plan-ico">${icon}</span>
        <span class="plan-act">${escE(plan.water_action || plan.one_line || '')}</span>
        <span class="plan-freq">· 约 ${esc(plan.water_days)} 天/次</span>
      </div>
      ${risk ? `<div class="plan-risk lv-${risk.level === '高' ? 'high' : (risk.level === '中' ? 'mid' : 'low')}">
        ${esc(risk.title)}</div>` : ''}
      <details class="plan-why-box">
        <summary>为什么这么算</summary>
        <div class="plan-why">
          <div class="plan-formula mono">${esc(plan.water_formula || '')}</div>
          <ul>${(plan.water_reasons || []).map(r => `<li>${esc(r)}</li>`).join('')}</ul>
          <div class="plan-extra">
            <div>施肥：${escE(plan.fert_action || '')}${plan.fert_type ? ' · ' + esc(plan.fert_type) : ''}</div>
            <div>摆放：${esc(plan.position_short || '')}</div>
            <div>湿度：${escE(plan.humidity_advice || '')}</div>
            <div>换盆：${esc(plan.repot || '')}</div>
          </div>
        </div>
      </details>
    </div>`;
}

/** 整块方案卡（详情页用，比卡片上详细） */
function planCard(plan) {
  if (!plan || plan.error) {
    return `<div class="card mb16"><div class="muted fs12">方案算不出来：${esc(plan && plan.error || '未知原因')}</div></div>`;
  }
  const riskHtml = (plan.risks || []).map(r => `
    <div class="risk-row lv-${r.level === '高' ? 'high' : (r.level === '中' ? 'mid' : 'low')}">
      <div class="risk-title"><span class="risk-lv">${esc(r.level)}</span>${esc(r.title)}</div>
      <div class="risk-why">${escE(r.why)}</div>
      <div class="risk-todo">→ ${esc(r.todo)}</div>
    </div>`).join('');
  return `
    <div class="card plan-card mb16">
      <div class="plan-card-head">
        <div class="plan-card-title">今天的养护方案</div>
        <div class="plan-card-tags">
          <span class="tag plain">${esc(plan.season || '')}</span>
          <span class="tag ${plan.weather_ok ? 'green' : 'orange'}">${plan.weather_ok ? '已结合当地天气' : '没拿到天气·按通用值'}</span>
        </div>
      </div>
      <div class="plan-hero ${plan.water_urgent ? 'urgent' : ''}">
        <div class="ph-act">${escE(plan.water_action || '')}</div>
        <div class="ph-sub">大约每 <b>${esc(plan.water_days)}</b> 天浇一次${plan.days_since_water != null ? ` · 距上次浇水 ${esc(plan.days_since_water)} 天` : ''}</div>
      </div>
      <div class="plan-grid">
        <div class="pg-item"><div class="pg-k">施肥</div><div class="pg-v">${escE(plan.fert_action || '—')}</div>
          <div class="pg-s">${esc(plan.fert_type || '')}</div></div>
        <div class="pg-item"><div class="pg-k">摆放位置</div><div class="pg-v">${esc(plan.position_short || '—')}</div>
          <div class="pg-s">${escE(plan.light_reason || '')}</div></div>
        <div class="pg-item"><div class="pg-k">湿度要求</div><div class="pg-v">${esc(plan.humidity_need || '—')}</div>
          <div class="pg-s">${escE(plan.humidity_advice || '')}</div></div>
        <div class="pg-item"><div class="pg-k">换盆</div><div class="pg-v">${esc(plan.repot || '—')}</div>
          <div class="pg-s">${escE(plan.repot_reason || '')}</div></div>
      </div>
      ${riskHtml ? `<div class="plan-risks"><div class="pg-k" style="margin-bottom:6px">本季节风险</div>${riskHtml}</div>` : ''}
      <div class="plan-basis">
        <div class="pg-k">怎么算出来的</div>
        <div class="plan-formula mono">${esc(plan.water_formula || '')}</div>
        <ul>${(plan.water_reasons || []).map(r => `<li>${esc(r)}</li>`).join('')}</ul>
        <ul class="muted">${(plan.basis || []).map(r => `<li>${esc(r)}</li>`).join('')}</ul>
      </div>
    </div>`;
}

// ---------------------------------------------------------------- ★ AI 顾问置顶大卡片
function renderAIHero() {
  const prof = S.profile || {};
  const w = S.weather;
  const quick = (S.meta && S.meta.quick_questions) ||
    ['这株多久浇一次水？', '叶子发黄怎么办？', '现在该放在什么位置？', '多久施一次肥？'];

  const weatherHtml = w && w.ok ? `
    <div class="ai-hero-weather">
      <div class="w-temp">${esc(w.temp_c)}℃</div>
      <div>${esc(w.condition || '')} · 湿度 ${esc(w.humidity)}%</div>
      <div>今日 ${esc(w.today_min_c)}~${esc(w.today_max_c)}℃ · 日照 ${esc(w.sun_hours)}h</div>
      ${w.location ? `<div style="opacity:.7">${esc(w.location)}</div>` : ''}
    </div>` : (prof.address ? `
    <div class="ai-hero-weather">
      <div style="font-size:11px;opacity:.75">住址</div>
      <div style="font-size:12.5px;color:var(--text)">${esc(prof.address)}</div>
    </div>` : '');

  const specOpts = S.specimens.map(s =>
    `<option value="${s.id}" ${String(s.id) === String(S.aiHeroSpec) ? 'selected' : ''}>${esc(s.name)}</option>`
  ).join('');

  const answerHtml = S.aiHeroBusy
    ? `<div class="ai-hero-answer"><div class="smart-busy">
         <span class="spin v5-spin"></span><span>AI 正在看你的问题…</span></div></div>`
    : (S.aiHeroAnswer
      ? `<div class="ai-hero-answer">${S.aiHeroAnswer}</div>`
      : '');

  const node = el('div', { class: 'ai-hero' }, `
    <div class="ai-hero-head">
      <div class="ai-hero-badge">${ICON.bulb}</div>
      <div style="min-width:0">
        <div class="ai-hero-title">AI 养护顾问</div>
        <div class="ai-hero-sub">问什么都能答 —— 会结合你当前选的植物档案和住址当地的天气</div>
        <div class="ai-hero-tags">
          <span class="tag green">走工作台统一模型层</span>
          ${prof.address ? `<span class="tag plain">住址 ${esc(prof.address)}</span>` : '<span class="tag plain">还没填住址</span>'}
          ${w && w.ok ? `<span class="tag plain">${esc(w.source || '天气')}</span>` : ''}
        </div>
      </div>
      ${weatherHtml}
    </div>
    <div class="ai-hero-input-row">
      <select class="select" id="heroSpec" style="max-width:160px;flex:none">
        <option value="">（不带上下文）</option>${specOpts}
      </select>
      <input class="input" id="heroInput" placeholder="例如：龟背竹新叶不开裂怎么办？">
      <button class="btn primary" data-act="hero-ask">问一下</button>
    </div>
    <div class="ai-hero-quick">
      ${quick.map(q => `<button data-act="hero-quick" data-q="${esc(q)}">${esc(q)}</button>`).join('')}
    </div>
    ${answerHtml}
  `);
  return node;
}

// ---------------------------------------------------------------- 用户档案卡片
function renderProfileCard() {
  const p = S.profile || {};
  const st = S.style || {};      // ★ 系统算出来的养护风格（不是用户选的）
  const node = el('div', { class: 'profile-card' }, `
    <div class="profile-head">
      <div class="profile-title">我的档案</div>
      <span class="tag plain">${p.address ? esc(p.address) : '未填住址'}</span>
      <button class="btn sm" style="margin-left:auto" data-act="edit-profile">
        ${p.id ? '修改' : '设置住址'}
      </button>
    </div>
    <div class="profile-grid">
      <div class="field" style="margin:0">
        <label class="field-label">住址（城市 / 区）</label>
        <div class="row-value">${esc(p.address || '未填写 —— 填了就能结合当地天气给建议')}</div>
      </div>
      <div class="field" style="margin:0">
        <label class="field-label">养护强度 · 系统按你的植物和天气算出来的</label>
        <div class="row-value">${st.style ? esc(st.style) + (st.freq ? ' —— ' + esc(st.freq) : '') : '录入植物后自动算'}
          <span class="tag plain" style="margin-left:6px">不用你选</span></div>
      </div>
    </div>
    ${(st.basis && st.basis.length) ? `
    <details class="style-basis">
      <summary>依据（${st.basis.length} 条）</summary>
      <ul>${st.basis.map(b => `<li>${esc(b)}</li>`).join('')}</ul>
    </details>` : ''}
  `);
  return node;
}

// ---------------------------------------------------------------- 2. 今日待办
function renderToday(c) {
  setActions(
    btn(ICON.calendar + ' 生成养护计划', 'gen-schedule', 'primary') +
    btn(ICON.plus + ' 新增待办', 'add-task'));
  const pending = S.today.filter(t => t.status === '待办');
  const done = S.today.filter(t => t.status === '已完成');
  const st = S.streak || {};

  c.appendChild(el('div', { class: 'stat-row' }, `
    <div class="stat"><div class="stat-label">今日待办</div>
      <div class="stat-value ${pending.length ? 'green' : ''}">${pending.length}</div>
      <div class="stat-sub">${S.today.length} 项计划</div></div>
    <div class="stat"><div class="stat-label">已完成</div>
      <div class="stat-value">${done.length}</div>
      <div class="stat-sub">今天做完了</div></div>
    <div class="stat"><div class="stat-label">已逾期</div>
      <div class="stat-value ${S.overdue.length ? 'red' : ''}">${S.overdue.length}</div>
      <div class="stat-sub">需要补上</div></div>
    <div class="stat streak-stat"><div class="stat-label">连续打卡</div>
      <div class="stat-value ${st.streak ? 'green' : ''}">${st.streak || 0}</div>
      <div class="stat-sub">${st.today_done ? '今天已打卡' : '今天还没打卡'}</div></div>
    <div class="stat streak-stat"><div class="stat-label">本周完成率</div>
      <div class="stat-value">${st.week_rate || 0}%</div>
      <div class="stat-sub">${st.week_done || 0}/${st.week_total || 0} 项</div></div>
  `));

  const section = (title, desc, items, isOverdue) => {
    c.appendChild(el('div', { class: 'section' },
      `<div class="section-title">${esc(title)}</div>
       <div class="section-desc">${esc(desc)}</div>`));
    if (!items.length) {
      c.appendChild(el('div', { class: 'empty' },
        `<div class="empty-text">暂无${esc(title)}</div>`));
      return;
    }
    const wrap = el('div', { class: 'task-list' });
    items.forEach(t => wrap.appendChild(taskRow(t, isOverdue)));
    c.appendChild(wrap);
  };

  // ★★ 2026-12-06 一键完成工具条（★ 用户：★「我需要一个待办一键完成，
  //   甚至浇水、施肥之类的」）
  const kinds = [...new Set(pending.map(t => t.kind || '其它'))];
  const kindChips = kinds.map(k => `
    <button class="btn xs" data-act="complete-kind" data-kind="${esc(k)}">
      ${kindIcon(k, 12)} 完成全部${esc(KIND_LABEL[k] || k)}
      <span class="chip-n">${pending.filter(t => (t.kind || '其它') === k).length}</span>
    </button>`).join('');
  c.appendChild(el('div', { class: 'batch-bar' + (pending.length ? ' on' : ''),
    'data-batch-bar': '1' }, `
    <span class="batch-count">共 <b>${pending.length}</b> 项待办</span>
    <span class="batch-sep"></span>
    <button class="btn xs primary" data-act="complete-all" ${pending.length ? '' : 'disabled'}>
      ${ICON.check} 一键全部完成</button>
    ${kindChips}
    ${S.overdue.length ? `<button class="btn xs" data-act="complete-overdue">
      连带完成逾期 ${S.overdue.length}</button>` : ''}
  `));

  section('今天要做', '勾选即完成', pending, false);
  if (S.overdue.length) section('已逾期', '计划日期已过', S.overdue, true);
  section('今天已完成', '今日养护记录', done, false);
}

function taskRow(t, isOverdue) {
  const isDone = t.status === '已完成';
  const kind = t.kind || '其它';
  const row = el('div', {
    class: 'task-item' + (isDone ? ' done' : '') + (isOverdue ? ' overdue' : ''),
    'data-task': t.id,
  }, `
    <span class="task-kind ${kindClass(kind)}" title="${esc(KIND_LABEL[kind] || kind)}">
      ${kindIcon(kind, 13)}</span>
    <button class="check ${isDone ? 'on' : ''}" data-act="toggle-task"
            title="${isDone ? '撤销打卡' : '打卡完成'}">
      ${isDone ? ICON.check : ''}</button>
    <div class="task-main">
      <div class="task-title">${esc(t.title)}</div>
      <div class="task-sub">
        <span class="tag plain">${esc(KIND_LABEL[kind] || kind)}</span>
        ${t.specimen_name ? `<span>${escE(t.specimen_name)}</span>` : ''}
        <span class="mono">${esc(t.planned_on)}</span>
        ${isOverdue ? '<span class="tag red">已逾期</span>' : ''}
        ${t.note ? `<span class="task-why">${escE(t.note)}</span>` : ''}
      </div>
    </div>
    <div class="task-actions">
      ${isDone ? `<button class="btn xs" data-act="undo-task" title="撤销打卡">撤销</button>` : ''}
      <button class="btn xs danger" data-act="del-task" title="删除">
        <svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6"/></svg>
      </button>
    </div>
  `);
  return row;
}

// ---------------------------------------------------------------- ★★ 养护建议面板
/* ★★ 2026-12-07 新增（★ 用户：「给的建议还是太机械了」）
   ★ 数据来自 GET /api/care/advice（后端 advisor.py）
     → 按 物种 / 季节 / 环境 三轴算，每条建议带「为什么 + 怎么做」。
   ★ 前端只负责**呈现**：把后端给的 markdown 粗体转成 <b>，
     绝不自己编建议文本（★ 逻辑只有后端一套）。
*/
const ADVICE_LEVEL = {
  urgent: { cls: 'urgent', label: '现在就要处理' },
  due:    { cls: 'due',    label: '今天该做' },
  soon:   { cls: 'soon',   label: '近期留意' },
  watch:  { cls: 'watch',  label: '保持关注' },
  ok:     { cls: 'ok',     label: '状态正常' },
};

const ADVICE_ICON = {
  water: 'water', fert: 'leaf', light: 'sun', humidity: 'droplet',
  season: 'clock', stage: 'heartbeat', repot: 'box', risk: 'warning',
};

/** 后端文案里的 **粗体** → <b>（纯文本先转义） */
function adviceText(s) {
  return esc(String(s || '')).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>');
}

function adviceCard(card) {
  const lv = ADVICE_LEVEL[card.level] || ADVICE_LEVEL.ok;
  const ico = ADVICE_ICON[card.key] || 'leaf';
  const tags = (card.tags || []).filter(Boolean)
    .map(t => `<span class="adv-tag">${esc(t)}</span>`).join('');
  const basis = (card.basis || []).filter(Boolean);
  return `
    <div class="adv-card lv-${lv.cls}">
      <div class="adv-head">
        <span class="adv-ico">${iconSvg(ico, 14)}</span>
        <span class="adv-kind">${esc(card.kind || '')}</span>
        <span class="adv-title">${esc(card.title || '')}</span>
        <span class="adv-lv">${esc(lv.label)}</span>
      </div>
      ${card.why ? `<div class="adv-why"><span class="adv-lab">为什么</span>${adviceText(card.why)}</div>` : ''}
      ${card.how ? `<div class="adv-how"><span class="adv-lab">怎么做</span>${adviceText(card.how)}</div>` : ''}
      ${tags ? `<div class="adv-tags">${tags}</div>` : ''}
      ${basis.length ? `<details class="adv-basis"><summary>算式依据</summary><ul>${
        basis.map(b => `<li>${esc(b)}</li>`).join('')}</ul>${
        card.formula ? `<div class="adv-formula mono">${esc(card.formula)}</div>` : ''}</details>` : ''}
    </div>`;
}

/** ★ 全园建议面板（花园页置顶） */
function renderAdvicePanel() {
  const wrap = el('div', { class: 'adv-panel' });
  const list = S.advice || [];

  if (S.adviceBusy) {
    wrap.innerHTML = `<div class="card mb16"><div class="muted fs12">正在按品种 / 季节 / 环境算建议…</div></div>`;
    return wrap;
  }
  if (S.adviceErr) {
    wrap.innerHTML = `<div class="card mb16">
      <div class="adv-head"><span class="adv-ico">${iconSvg('alert', 14)}</span>
        <span class="adv-title">建议算不出来</span></div>
      <div class="adv-why"><span class="adv-lab">原因</span>${esc(S.adviceErr)}</div>
      <button class="btn xs" data-act="reload-advice" style="margin-top:8px">重试</button>
    </div>`;
    return wrap;
  }
  if (!list.length) {
    wrap.innerHTML = `<div class="card mb16"><div class="muted fs12">
      还没有植物，录入之后这里会按品种给差异化建议</div></div>`;
    return wrap;
  }

  // ★ 只展示「需要动作」的（urgent/due/soon），其余折叠
  const hot = list.filter(x => (x.cards || []).some(
    c => c.level === 'urgent' || c.level === 'due' || c.level === 'soon'));
  const rest = list.filter(x => !hot.includes(x));

  const one = (x) => {
    const top = (x.cards || [])[0];
    const n = (x.cards || []).length;
    return `
      <div class="adv-plant" data-spec="${x.specimen_id}">
        <div class="adv-plant-name">${esc(x.plant_name || '')}
          <span class="adv-plant-spec">${esc(x.species || '')}</span></div>
        <div class="adv-plant-head">${esc(x.headline || '')}</div>
        ${(x.cards || []).map(adviceCard).join('')}
        <div class="adv-plant-meta muted fs11">
          ${esc(x.category || '')} · ${esc(x.season_key || x.season || '')} ·
          ${esc(x.environment || '')} · ${n} 条建议
        </div>
      </div>`;
  };

  wrap.innerHTML = `
    <div class="section" style="margin:14px 0 8px">
      <div class="section-title">养护建议</div>
      <div class="section-desc">按品种习性 / 当前季节 / 摆放环境分别算，每条都带原因和做法</div>
    </div>
    ${hot.length ? `<div class="adv-grid">${hot.map(one).join('')}</div>` : ''}
    ${rest.length ? `<details class="adv-more"><summary>其余 ${rest.length} 株（状态正常）</summary>
      <div class="adv-grid">${rest.map(one).join('')}</div></details>` : ''}`;
  return wrap;
}

/** ★ 单株建议（详情弹窗里用） */
function renderSpecAdvice(a) {
  if (!a) return '';
  const cards = (a.cards || []).map(adviceCard).join('');
  return `
    <div class="section" style="margin:16px 0 9px">
      <div class="section-title">养护建议</div>
      <div class="section-desc">${esc(a.species || '')} · ${esc(a.season_key || a.season || '')} ·
        ${esc(a.environment || '')}</div>
    </div>
    ${cards}`;
}

// ---------------------------------------------------------------- 3. 健康观察
function renderHealth(c) {
  setActions(btn(ICON.plus + ' 记录观察', 'add-health', 'primary'));
  if (!S.health.length) {
    c.appendChild(el('div', { class: 'empty' },
      `<div class="empty-icon">${ICON.heart}</div>
       <div class="empty-text">还没有健康观察记录</div>
       <div class="empty-sub">点右上角记录第一次观察</div>`));
    return;
  }
  const grid = el('div', { class: 'health-grid' });
  S.health.forEach(h => {
    const cls = h.level === '健康' ? '' : (h.level === '病态' ? ' err' : ' warn');
    const score = h.score == null ? 0 : h.score;
    const C = 2 * Math.PI * 19;
    const off = C * (1 - Math.min(100, Math.max(0, score)) / 100);
    grid.appendChild(el('div', { class: 'health-card', 'data-health': h.id }, `
      <div class="health-photo">
        ${h.photo ? `<img src="/uploads/${esc(h.photo)}" alt="观察照片">`
                  : `<div class="ph-icon">${ICON.photo}</div>`}
      </div>
      <div class="health-body">
        <div class="health-head">
          <span class="health-who">${escE(h.specimen_name || '未知植物')}</span>
          <span class="tag ${h.level === '健康' ? 'green' : (h.level === '病态' ? 'red' : 'orange')}">${esc(h.level)}</span>
          <span class="health-date">${esc(h.observed_on)}</span>
        </div>
        <div class="health-score">
          <div class="score-ring">
            <svg width="46" height="46" viewBox="0 0 46 46">
              <circle class="track" cx="23" cy="23" r="19" fill="none" stroke-width="3.5"/>
              <circle class="bar${cls}" cx="23" cy="23" r="19" fill="none" stroke-width="3.5"
                      stroke-dasharray="${C.toFixed(1)}" stroke-dashoffset="${off.toFixed(1)}"/>
            </svg>
            <div class="score-num">${score}</div>
          </div>
          <div class="health-symptoms">${esc(h.symptoms || '无症状描述')}</div>
        </div>
        ${h.advice ? `<div class="health-advice"><span class="lbl">建议</span><br>${escE(h.advice)}</div>` : ''}
      </div>
    `));
  });
  c.appendChild(grid);
}

// ---------------------------------------------------------------- 4.成长日记
function renderDiary(c) {
  setActions(btn(ICON.plus + ' 写日记', 'add-diary', 'primary'));
  if (!S.diaries.length) {
    c.appendChild(el('div', { class: 'empty' },
      `<div class="empty-icon">${ICON.book}</div>
       <div class="empty-text">还没有成长记录</div>
       <div class="empty-sub">点右上角写下第一篇</div>`));
    return;
  }
  const tl = el('div', { class: 'timeline' });
  S.diaries.forEach(d => {
    tl.appendChild(el('div', { class: 'tl-item' }, `
      <div class="tl-card">
        <div class="tl-head">
          ${d.title ? `<span class="tl-title">${esc(d.title)}</span>` : ''}
          <span class="tl-date">${esc(d.written_on)}</span>
          ${d.specimen_name ? `<span class="tl-who">${escE(d.specimen_name)}</span>` : ''}
          ${d.mood ? `<span class="tag plain">${esc(d.mood)}</span>` : ''}
        </div>
        <div class="tl-body">${esc(d.body || '')}</div>
        ${d.photo ? `<div class="tl-photo"><img src="/uploads/${esc(d.photo)}" alt="日记照片"></div>` : ''}
      </div>
    `));
  });
  c.appendChild(tl);
}

// ---------------------------------------------------------------- 5. 养护日历
function renderCalendar(c) {
  const d = S.calData;
  setActions(
    btn(ICON.calendar + ' 生成养护计划', 'gen-schedule', 'primary') +
    btn(ICON.plus + ' 加计划', 'add-task'));
  if (!d) {
    c.appendChild(el('div', { class: 'loading-hint' }, '正在加载日历…'));
    return;
  }
  const [y, m] = d.month.split('-').map(Number);
  c.appendChild(el('div', { class: 'cal-head' }, `
    <button class="btn icon" data-act="cal-prev" title="上一月">
      <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M15 18l-6-6 6-6"/></svg>
    </button>
    <div class="cal-title">${y} 年 ${m} 月</div>
    <button class="btn icon" data-act="cal-next" title="下一月">
      <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M9 18l6-6-6-6"/></svg>
    </button>
    <button class="btn sm" data-act="cal-today">回到本月</button>
    <div style="margin-left:auto;display:flex;gap:9px">
      <span class="tag green">计划 ${d.summary.total}</span>
      <span class="tag">待办 ${d.summary.pending}</span>
      <span class="tag orange">逾期 ${d.summary.overdue}</span>
      <span class="tag plain">完成率 ${d.summary.total
        ? Math.round(d.summary.done * 100 / d.summary.total) : 0}%</span>
    </div>
  `));

  const dows = ['一', '二', '三', '四', '五', '六', '日'];
  const grid = el('div', { class: 'cal-grid' });
  dows.forEach(x => grid.appendChild(el('div', { class: 'cal-dow' }, x)));

  const first = d.days[0];
  const lead = d.weekday_first;   // 0 = 周一
  for (let i = 0; i < lead; i++) {
    grid.appendChild(el('div', { class: 'cal-cell other' }));
  }
  const today = todayStr();
  d.days.forEach(day => {
    const cell = el('div', {
      class: 'cal-cell' + (day.date === today ? ' today' : ''),
      'data-day': day.date,
    });
    cell.appendChild(el('div', { class: 'cal-day' }, String(day.day)));
    day.tasks.slice(0, 3).forEach(t => {
      const cls = t.status === '已完成' ? 'done'
        : (t.planned_on < today ? 'overdue' : '');
      cell.appendChild(el('div', { class: 'cal-evt ' + cls },
        `<span class="cal-dot ${kindClass(t.kind)}"></span>` + esc(t.title)));
    });
    if (day.tasks.length > 3) {
      cell.appendChild(el('div', { class: 'cal-more' }, `还有 ${day.tasks.length - 3} 项`));
    }
    grid.appendChild(cell);
  });
  c.appendChild(grid);

  // 选中某天 → 列出当天计划
  const daySel = el('div', { class: 'card mt16', id: 'dayDetail' });
  c.appendChild(daySel);
  renderDayDetail(today);
}

function renderDayDetail(date) {
  const box = $('#dayDetail');
  if (!box) return;
  const d = S.calData;
  const tasks = [];
  d.days.forEach(day => { if (day.date === date) tasks.push(...day.tasks); });
  box.innerHTML = `<div class="section" style="margin:0 0 10px">
      <div class="section-title">${esc(date)} 的安排</div>
      <div class="section-desc">${tasks.length} 项</div>
      <div class="section-action">
        <button class="btn sm primary" data-act="add-task" data-date="${esc(date)}">
          ${ICON.plus} 加一项</button></div>
    </div>`;
  if (!tasks.length) {
    box.appendChild(el('div', { class: 'empty', style: 'padding:28px' },
      '<div class="empty-text">这天还没有计划</div>'));
    return;
  }
  const wrap = el('div', { class: 'task-list' });
  tasks.forEach(t => wrap.appendChild(taskRow(t, t.status === '待办' && t.planned_on < todayStr())));
  box.appendChild(wrap);
}

// ---------------------------------------------------------------- 6. 问题记录
function renderIssues(c) {
  setActions(btn(ICON.plus + ' 记问题', 'add-issue', 'primary'));
  if (!S.issues.length) {
    c.appendChild(el('div', { class: 'empty' },
      `<div class="empty-icon">${ICON.alert}</div>
       <div class="empty-text">没有记录问题</div>
       <div class="empty-sub">一切健康 —— 出现异常就记下来</div>`));
    return;
  }
  const groups = [
    { key: '待处理', cls: 'red',   title: '待处理' },
    { key: '处理中', cls: 'orange',title: '处理中' },
    { key: '已解决', cls: 'green', title: '已解决' },
  ];
  groups.forEach(g => {
    const items = S.issues.filter(i => i.status === g.key);
    if (!items.length) return;
    c.appendChild(el('div', { class: 'section' },
      `<div class="section-title">${esc(g.title)}</div>
       <div class="section-desc">${items.length} 个</div>`));
    items.forEach(i => {
      c.appendChild(el('div', { class: 'issue-item' }, `
        <div class="issue-head">
          <span class="issue-title">${esc(i.title)}</span>
          <div class="issue-tags">
            ${i.severity ? `<span class="tag ${i.severity === '严重' ? 'red' : (i.severity === '中等' ? 'orange' : 'plain')}">${esc(i.severity)}</span>` : ''}
            ${i.pest ? `<span class="tag plain">${esc(i.pest)}</span>` : ''}
            ${i.part ? `<span class="tag plain">${esc(i.part)}</span>` : ''}
            ${i.specimen_name ? `<span class="tag green">${escE(i.specimen_name)}</span>` : ''}
          </div>
        </div>
        ${i.symptom ? `<div class="issue-body"><b>症状</b>：${esc(i.symptom)}</div>` : ''}
        ${i.plan ? `<div class="issue-plan"><b>处理方案</b>：${esc(i.plan)}</div>` : ''}
        ${i.photo ? `<img class="issue-photo" src="/uploads/${esc(i.photo)}" alt="问题照片" loading="lazy">` : ''}
        <div class="issue-actions">
          ${i.status !== '已解决'
            ? `<button class="btn sm primary" data-act="resolve-issue" data-id="${i.id}">标记已解决</button>`
            : `<button class="btn sm" data-act="reopen-issue" data-id="${i.id}">重新打开</button>`}
          <button class="btn sm" data-act="edit-issue" data-id="${i.id}">编辑</button>
          <button class="btn sm danger" data-act="del-issue" data-id="${i.id}">删除</button>
        </div>
      `));
    });
  });
}

// ---------------------------------------------------------------- 7. 知识卡
function renderKnowledge(c) {
  setActions(btn(ICON.plus + ' 新建知识卡', 'add-know', 'primary'));
  const cats = (S.meta && S.meta.knowledge_categories) || [];
  c.appendChild(el('div', { class: 'ask-panel' }, `
    <div class="ask-head">
      <div class="ask-title">问 AI 养护顾问</div>
      <span class="tag green">走工作台统一模型层</span>
    </div>
    <div class="ask-input-row">
      <input class="input" id="askInput" placeholder="例如：龟背竹新叶不开裂怎么办？">
      <button class="btn primary" data-act="ask-ai">提问</button>
    </div>
    <div id="askAnswer"></div>
  `));

  const bar = el('div', { class: 'flex gap9 mb16', style: 'align-items:center;flex-wrap:wrap' });
  bar.appendChild(el('div', { class: 'search-box' },
    `<span>${ICON.search}</span><input class="input" id="knowSearch" placeholder="搜索标题 / 正文 / 标签" value="${esc(S.knowQuery || '')}">`));
  const seg = el('div', { class: 'segment' });
  const all = el('button', { class: S.knowCat ? '' : 'on', 'data-cat': '' }, '全部');
  seg.appendChild(all);
  cats.forEach(k => seg.appendChild(el('button', { class: S.knowCat === k ? 'on' : '', 'data-cat': k }, esc(k))));
  bar.appendChild(seg);
  c.appendChild(bar);

  if (!S.knowledge.length) {
    c.appendChild(el('div', { class: 'empty' },
      `<div class="empty-icon">${ICON.bulb}</div>
       <div class="empty-text">知识库是空的</div>`));
    return;
  }
  const grid = el('div', { class: 'know-grid' });
  S.knowledge.forEach(k => {
    grid.appendChild(el('div', { class: 'know-card', 'data-know': k.id }, `
      <div class="know-head">
        <div class="know-title">${esc(k.title)}</div>
        <span class="tag green">${esc(k.category || '基础')}</span>
      </div>
      <div class="know-body">${esc(k.body || '')}</div>
      <div class="know-tags">
        ${String(k.tags || '').split(',').filter(Boolean)
          .map(t => `<span class="tag plain">${esc(t.trim())}</span>`).join('')}
        ${k.source ? `<span class="tag plain">${esc(k.source)}</span>` : ''}
      </div>
    `));
  });
  c.appendChild(grid);
}

// ---------------------------------------------------------------- 8. 养花报告
function renderReport(c) {
  const periods = (S.meta && S.meta.periods) || ['最近30天'];
  setActions(`
    <select class="select sm" id="periodSel">
      ${periods.map(p => `<option value="${esc(p)}">${esc(p)}</option>`).join('')}
    </select>
    ${btn(ICON.chart + ' 生成报告', 'gen-report', 'primary')}`);

  if (!S.reports.length) {
    c.appendChild(el('div', { class: 'empty' },
      `<div class="empty-icon">${ICON.chart}</div>
       <div class="empty-text">还没有报告</div>
       <div class="empty-sub">选好周期，点右上角「生成报告」</div>`));
    return;
  }
  S.reports.forEach(r => {
    const open = S.reportOpen.has(r.id);
    const st = r.stats || {};
    const item = el('div', { class: 'report-item' + (open ? ' open' : ''), 'data-report': r.id }, `
      <div class="report-head" data-act="toggle-report">
        <span class="report-chevron">${ICON.chevron}</span>
        <span class="report-period">${esc(r.period)}</span>
        <span class="report-range">${esc(r.start_on)} ~ ${esc(r.end_on)}</span>
        <div class="report-stats">
          <span class="tag green">养护 ${st.care_total || 0} 次</span>
          <span class="tag">观察 ${st.health_total || 0} 次</span>
          <span class="tag plain">日记 ${st.diary_count || 0} 篇</span>
          ${r.provider ? `<span class="tag cyan">${esc(r.provider)}</span>` : ''}
        </div>
      </div>
      <div class="report-body">
        <div class="report-metrics">
          <div class="metric"><div class="metric-label">在养植物</div><div class="metric-value">${st.specimen_total || 0}</div></div>
          <div class="metric"><div class="metric-label">养护动作</div><div class="metric-value">${st.care_total || 0}</div></div>
          <div class="metric"><div class="metric-label">平均健康分</div><div class="metric-value">${st.avg_score || 0}</div></div>
          <div class="metric"><div class="metric-label">完成待办</div><div class="metric-value">${st.tasks_done || 0}</div></div>
          <div class="metric"><div class="metric-label">新增问题</div><div class="metric-value">${st.issues_opened || 0}</div></div>
          <div class="metric"><div class="metric-label">已解决问题</div><div class="metric-value">${st.issues_resolved || 0}</div></div>
        </div>
        ${r.analysis
          ? `<div class="analysis md">${md2html(r.analysis)}</div>`
          : '<div class="muted fs12">（这份报告没有文字分析）</div>'}
        <div class="flex gap9 mt12">
          <span class="muted fs11">生成于 ${esc(r.created_at)}</span>
          <button class="btn xs danger" style="margin-left:auto" data-act="del-report" data-id="${r.id}">删除</button>
        </div>
      </div>
    `);
    c.appendChild(item);
  });
}

// ================================================================
// 事件绑定
// ================================================================
function wireView() {
  $$('[data-spec]').forEach(n => {
    n.onclick = (e) => {
      // 卡片里的「为什么这么算」/删除按钮不该顺带把详情也打开
      if (e.target.closest('summary, button, a')) return;
      openSpecimen(n.dataset.spec);
    };
  });
  $$('[data-know]').forEach(n => {
    n.onclick = () => openKnowledge(n.dataset.know);
  });

  const q = $('#knowSearch');
  if (q) {
    q.oninput = () => {
      S.knowQuery = q.value;
      clearTimeout(S._kt);
      // 重新渲染会把输入框重建，焦点要还回去
      S._kt = setTimeout(() => {
        loadKnowledge().then(() => {
          renderView();
          const nb = $('#knowSearch');
          if (nb) { nb.focus(); nb.setSelectionRange(nb.value.length, nb.value.length); }
        });
      }, 260);
    };
  }
  $$('[data-cat]').forEach(b => {
    b.onclick = () => {
      S.knowCat = b.dataset.cat;
      loadKnowledge().then(() => {
        renderView();
        const nb = $('#knowSearch');
        if (nb) nb.focus();
      });
    };
  });

  const ask = $('#askInput');
  if (ask) {
    ask.onkeydown = (e) => { if (e.key === 'Enter') askAI(); };
  }

  // ★ 首页 AI 顾问
  const heroInput = $('#heroInput');
  if (heroInput) {
    heroInput.onkeydown = (e) => { if (e.key === 'Enter') heroAsk(); };
    const sel = $('#heroSpec');
    if (sel) {
      sel.onchange = () => {
        S.aiHeroSpec = sel.value;
      };
    }
  }

  $$('.cal-cell[data-day]').forEach(n => {
    n.onclick = () => renderDayDetail(n.dataset.day);
  });
}

// ================================================================
// ★★ 2026-12-06 · 框选 + 一键完成（★ 用户诉求）
//   「我需要一个待办一键完成，甚至浇水、施肥之类的，能够框选植物」
// ================================================================

/** ★ 进入/退出框选模式 */
function toggleMulti() {
  if (S.multi) {
    S.multi = false;
    S.sel.clear();
  } else {
    S.multi = true;
    S.sel.clear();
    toast('框选模式：点卡片上的方框选择植物', 'ok');
  }
  renderView();
  updateBatchCount();
}

/** ★ 切换单株选中
 *  ★ 不整页 renderView（★ 会重建 DOM，★ 连点第二个框时元素已失效）
 *  ★ 只改这一张卡片的 class + 复选框图标（★ 更快也更稳）
 */
function toggleSelect(id) {
  const n = Number(id);
  if (!n) return;
  if (S.sel.has(n)) S.sel.delete(n); else S.sel.add(n);

  const card = document.querySelector(`.plant-card[data-spec="${n}"]`);
  if (card) {
    card.classList.toggle('selected', S.sel.has(n));
    const box = card.querySelector('.plant-check');
    if (box) {
      box.classList.toggle('on', S.sel.has(n));
      box.innerHTML = S.sel.has(n) ? ICON.check : '';
    }
  }
  updateBatchCount();
}

/** ★ 刷新「已选 N 株」计数（★ renderView 会重画 DOM，★ 计数要单独同步） */
function updateBatchCount() {
  const el = document.getElementById('batchCount');
  if (el) el.textContent = String(S.sel.size);
}

/** ★ 全选 / 取消全选 */
function selectAll() {
  if (S.sel.size >= S.specimens.length) {
    S.sel.clear();
  } else {
    S.sel = new Set(S.specimens.map(s => s.id));
  }
  renderView();
  updateBatchCount();
}

/** ★ 批量对选中植物做一件事 */
async function batchSpecimens(action) {
  if (!S.sel.size) { toast('请先勾选植物', 'err'); return; }
  const ids = [...S.sel];
  const label = {
    water: '浇水', fertilize: '施肥', check: '生成巡检待办', plan: '生成养护计划'
  }[action] || action;
  try {
    const r = await api('/api/specimens/batch', {
      method: 'POST',
      body: JSON.stringify({ action, ids }),
    });
    const n = (r && r.count) || 0;
    toast(`${label}完成 ${n} 株` + (r && r.failed && r.failed.length
      ? `，${r.failed.length} 株失败` : ''), 'ok');
    await Promise.all([loadSpecimens(), loadTasks()]);
    S.sel.clear();
    S.multi = false;
    renderView();
  } catch (e) {
    toast('批量' + label + '失败：' + (e.message || e), 'err');
  }
}

/** ★ 一键完成全部待办 */
async function completeAllTasks() {
  const ids = S.today.filter(t => t.status === '待办').map(t => t.id);
  if (!ids.length) { toast('没有待办', 'err'); return; }
  await runBatchTasks('complete', ids, `完成 ${ids.length} 项`);
}

/** ★ 一键完成某一类待办（★ 「把所有浇水的都完成」） */
async function completeKindTasks(kind) {
  const ids = S.today.filter(t => t.status === '待办' && (t.kind || '其它') === kind).map(t => t.id);
  if (!ids.length) { toast('没有该类待办', 'err'); return; }
  await runBatchTasks('complete', ids, `完成 ${ids.length} 项${KIND_LABEL[kind] || kind}`);
}

/** ★ 连带完成逾期待办 */
async function completeOverdueTasks() {
  const ids = S.overdue.map(t => t.id);
  if (!ids.length) { toast('没有逾期待办', 'err'); return; }
  await runBatchTasks('complete', ids, `完成 ${ids.length} 项逾期`);
}

/** ★ 批量打卡的公共流程 */
async function runBatchTasks(action, ids, label) {
  try {
    const r = await api('/api/tasks/batch', {
      method: 'POST',
      body: JSON.stringify({ action, ids }),
    });
    const n = (r && r.count) || 0;
    toast(`${label}` + (r && r.failed && r.failed.length
      ? `，${r.failed.length} 项失败` : ''), 'ok');
    await Promise.all([loadTasks(), loadCareLogs()]);
    renderView();
  } catch (e) {
    toast('批量操作失败：' + (e.message || e), 'err');
  }
}

function wireActions() {
  document.body.addEventListener('click', (e) => {
    const t = e.target.closest('[data-act]');
    if (!t) return;
    const act = t.dataset.act;
    const id = t.dataset.id;
    switch (act) {
      // ★★ 2026-12-06 批量操作
      case 'toggle-multi':  toggleMulti(); break;
      case 'toggle-select': toggleSelect(id); break;
      case 'batch-all':     selectAll(); break;
      case 'batch-water':   batchSpecimens('water'); break;
      case 'batch-fert':    batchSpecimens('fertilize'); break;
      case 'batch-check':   batchSpecimens('check'); break;
      case 'batch-plan':    batchSpecimens('plan'); break;
      case 'complete-all':  completeAllTasks(); break;
      case 'complete-kind': completeKindTasks(t.dataset.kind); break;
      case 'complete-overdue': completeOverdueTasks(); break;
      case 'add-spec':     openSpecForm(); break;
      case 'add-task':     openTaskForm(t.dataset.date || ''); break;
      case 'add-health':   openHealthForm(); break;
      case 'add-diary':    openDiaryForm(); break;
      case 'add-issue':    openIssueForm(); break;
      case 'add-know':     openKnowForm(); break;
      case 'toggle-task':  toggleTask(t.closest('[data-task]').dataset.task,
                                    t.closest('[data-task]')); break;
      case 'undo-task':    undoTask(t.closest('[data-task]').dataset.task); break;
      case 'gen-schedule': openScheduleForm(); break;
      case 'gen-schedule-ok':  doGenerateSchedule(); break;
      case 'gen-pest-issues': doGeneratePestIssues(); break;
      case 'del-task':     delTask(t.closest('[data-task]').dataset.task); break;
      case 'del-issue':    delIssue(id); break;
      case 'resolve-issue':resolveIssue(id, '已解决'); break;
      case 'reopen-issue': resolveIssue(id, '处理中'); break;
      case 'edit-issue':   editIssue(id); break;
      case 'toggle-report':toggleReport(t.closest('[data-report]').dataset.report); break;
      case 'del-report':   delReport(id); break;
      case 'cal-prev':     calShift(-1); break;
      case 'cal-next':     calShift(1); break;
      case 'cal-today':    S.calMonth = ''; loadCalendar().then(renderView); break;
      case 'gen-report':   genReport(); break;
      case 'ask-ai':       askAI(); break;
      // ★ v2
      case 'hero-ask':     heroAsk(); break;
      case 'hero-quick':   heroAsk(t.dataset.q); break;
      case 'del-spec-card':delSpecimen(t.dataset.id); break;
      case 'edit-spec':    editSpecimen(t.dataset.id); break;
      case 'edit-profile': openProfileForm(); break;
      case 'replan':       replanSpecimen(t.dataset.id); break;
      case 'style-why':    toast((S.style && S.style.detail) || '还没有植物', 'ok'); break;
      // ★ 2026-12-07 建议面板
      case 'reload-advice':
        loadAdvice().then(() => { renderView(); toast('建议已重算', 'ok'); });
        break;
      case 'adv-open-spec': openSpecimen(t.dataset.id); break;
    }
  });
}

// ================================================================
// 动作实现
// ================================================================
/* ============================================================
   ★ 生成养护计划（预览 → 确认 → 写入日历）
   ------------------------------------------------------------
   用户原话：「根据我录入的植物情况，灵活生成养护计划（浇水、施肥、
   换土、除虫等），然后写入看台日历，搭建看台待办」

   ★ 流程：先 dry_run 预览（用户能看见生成了哪些、依据是什么），
     确认后再真正写入。写入是幂等的，重复点不会刷爆日历。
   ============================================================ */
let SCHED_DAYS = 30;
let SCHED_SPEC = 0;
let SCHED_PREVIEW = null;

async function openScheduleForm() {
  const body = `
    <div class="field">
      <label class="field-label">生成范围</label>
      <div class="row-value">
        <select id="schSpec">
          <option value="0">全部植物（${S.specimens.length} 株）</option>
          ${S.specimens.map(s => `<option value="${s.id}">${esc(s.name)}</option>`).join('')}
        </select>
      </div>
    </div>
    <div class="field">
      <label class="field-label">生成多少天</label>
      <div class="row-value">
        <select id="schDays">
          <option value="14">未来 14 天</option>
          <option value="30" selected>未来 30 天</option>
          <option value="60">未来 60 天</option>
          <option value="90">未来 90 天</option>
        </select>
      </div>
      <div class="field-desc">按每株的品种习性 + 你当地实时天气 + 当前季节算出来</div>
    </div>
    <div class="field">
      <label class="field-label">预览</label>
      <div id="schPreview" class="sched-preview muted fs12">正在按当前天气算…</div>
    </div>`;
  openModal('生成养护计划', body, () => false);
  const specSel = $('#schSpec');
  const daySel = $('#schDays');
  const box = $('#schPreview');
  const refreshPreview = async () => {
    SCHED_SPEC = Number(specSel.value || 0);
    SCHED_DAYS = Number(daySel.value || 30);
    box.innerHTML = '正在按当前天气算…';
    try {
      const q = new URLSearchParams();
      q.set('days', String(SCHED_DAYS));
      if (SCHED_SPEC) q.set('specimen_id', String(SCHED_SPEC));
      const d = await api('/api/care/schedule/preview?' + q.toString());
      SCHED_PREVIEW = d;
      const kinds = Object.keys(d.by_kind || {});
      const msKinds = Object.keys(d.milestone_by_kind || {});
      if (!d.total && !d.milestones) {
        box.innerHTML = '<div class="muted">这批植物暂时排不出待办</div>';
        return;
      }
      let h = '<div class="sched-sum">将写入 <b>' + d.total + '</b> 项待办，'
        + '覆盖 <b>' + d.days + '</b> 天</div>';
      if (kinds.length) {
        h += '<div class="sched-kinds">';
        kinds.forEach(k => {
          h += '<span class="tag plain">' + esc(KIND_LABEL[k] || k) + ' ' + (d.by_kind[k] || 0) + '</span>';
        });
        h += '</div>';
      }
      const sample = (d.items || []).slice(0, 8);
      if (sample.length) {
        h += '<div class="sched-list">';
        sample.forEach(it => {
          h += '<div class="sched-item">'
            + '<span class="cal-dot ' + kindClass(it.kind) + '"></span>'
            + '<span class="mono">' + esc(it.planned_on) + '</span>'
            + '<span class="sched-name">' + esc(it.title) + '</span>'
            + '</div>';
        });
        h += '</div>';
      }
      if (msKinds.length) {
        h += '<div class="sched-ms">远期计划（不进日历）：'
          + msKinds.map(k => esc(KIND_LABEL[k] || k) + ' ' + (d.milestone_by_kind[k] || 0)).join('、')
          + '</div>';
      }
      h += '<div class="sched-note">重复生成不会产生重复任务（按植物+类型+日期去重）</div>';
      box.innerHTML = h;
    } catch (e) {
      box.innerHTML = '<div class="muted">预览失败：' + esc(e.message) + '</div>';
    }
  };
  if (specSel) specSel.onchange = refreshPreview;
  if (daySel) daySel.onchange = refreshPreview;
  refreshPreview();

  // 弹窗底部：确认生成 + 生成病虫害档案
  const foot = $('#modalFoot');
  if (foot) {
    foot.innerHTML = '';
    const b1 = el('button', { class: 'btn sm', 'data-act': 'gen-pest-issues' },
      '同时建立病虫害档案');
    const b2 = el('button', { class: 'btn sm primary', 'data-act': 'gen-schedule-ok' },
      '生成并写入日历');
    foot.appendChild(b1);
    foot.appendChild(b2);
  }
}

async function doGenerateSchedule() {
  const btnEl = $('[data-act="gen-schedule-ok"]');
  if (btnEl) { btnEl.disabled = true; btnEl.textContent = '生成中…'; }
  try {
    const r = await api('/api/care/schedule', {
      method: 'POST',
      body: { days: SCHED_DAYS, specimen_id: SCHED_SPEC || undefined },
    });
    closeModal();
    toast('已生成 ' + r.created + ' 项待办'
      + (r.updated ? '，更新 ' + r.updated + ' 项' : '')
      + '，已写入看台日历', 'ok');
    await refresh();
    if (S.tab === 'calendar') { await loadCalendar(); renderView(); }
  } catch (e) {
    toast('生成失败：' + e.message, 'err');
    if (btnEl) { btnEl.disabled = false; btnEl.textContent = '生成并写入日历'; }
  }
}

async function doGeneratePestIssues() {
  const btnEl = $('[data-act="gen-pest-issues"]');
  if (btnEl) { btnEl.disabled = true; btnEl.textContent = '建立中…'; }
  try {
    const r = await api('/api/care/pest-issues', {
      method: 'POST',
      body: { auto: true, specimen_id: SCHED_SPEC || undefined },
    });
    toast('已建立 ' + r.created + ' 条病虫害档案'
      + (r.skipped ? '，跳过 ' + r.skipped + ' 条已有档案' : ''), 'ok');
    await refresh();
  } catch (e) {
    toast('建立失败：' + e.message, 'err');
    if (btnEl) { btnEl.disabled = false; btnEl.textContent = '同时建立病虫害档案'; }
  }
}

/* ★ 打卡：完成任务 + 写养护记录 + 回写档案的「最近一次」。
   —— 这一步是整个闭环的关键：打卡后「下次该浇哪天」才会重置。 */
async function toggleTask(id, rowEl) {
  if (S.checkinBusy) return;
  const t = S.tasks.concat(S.today, S.overdue).find(x => String(x.id) === String(id));
  const isDone = t && t.status === '已完成';
  S.checkinBusy = true;
  try {
    if (isDone) {
      // 撤销打卡（连养护记录一起撤，档案的「最近一次」还原）
      const r = await api('/api/tasks/' + id + '/undo', { method: 'POST' });
      if (r && r.streak) S.streak = r.streak;
      toast('已撤销打卡', 'ok');
    } else {
      // 打卡动效：先把圈打上，再等接口回来
      if (rowEl) {
        rowEl.classList.add('checking');
        const btn = rowEl.querySelector('.check');
        if (btn) btn.classList.add('pulse');
      }
      const r = await api('/api/tasks/' + id + '/checkin', {
        method: 'POST',
        body: { amount: '', note: '' },
      });
      if (r && r.streak) S.streak = r.streak;
      const s = r && r.streak ? r.streak : {};
      toast('打卡完成 · 养护记录已更新'
        + (s.streak ? '（连续 ' + s.streak + ' 天）' : ''), 'ok');
    }
    await refresh();
  } catch (e) {
    toast(e.message, 'err');
    if (rowEl) rowEl.classList.remove('checking');
  } finally {
    S.checkinBusy = false;
  }
}

/** 撤销打卡（独立按钮） */
async function undoTask(id) {
  if (S.checkinBusy) return;
  S.checkinBusy = true;
  try {
    const r = await api('/api/tasks/' + id + '/undo', { method: 'POST' });
    if (r && r.streak) S.streak = r.streak;
    toast('已撤销打卡', 'ok');
    await refresh();
  } catch (e) { toast(e.message, 'err'); }
  finally { S.checkinBusy = false; }
}

async function delTask(id) {
  try {
    await api('/api/tasks/' + id, { method: 'DELETE' });
    toast('已删除', 'ok');
    await refresh();
  } catch (e) { toast(e.message, 'err'); }
}

async function delIssue(id) {
  try {
    await api('/api/issues/' + id, { method: 'DELETE' });
    toast('已删除', 'ok');
    await refresh();
  } catch (e) { toast(e.message, 'err'); }
}

async function resolveIssue(id, status) {
  const body = { status };
  if (status === '已解决') body.resolved_on = todayStr();
  try {
    await api('/api/issues/' + id, { method: 'PATCH', body });
    toast(status === '已解决' ? '已标记为解决' : '已重新打开', 'ok');
    await refresh();
  } catch (e) { toast(e.message, 'err'); }
}

function toggleReport(id) {
  const key = Number(id);
  if (S.reportOpen.has(key)) S.reportOpen.delete(key);
  else S.reportOpen.add(key);
  renderView();
}

async function delReport(id) {
  try {
    await api('/api/reports/' + id, { method: 'DELETE' });
    toast('已删除', 'ok');
    await refresh();
  } catch (e) { toast(e.message, 'err'); }
}

async function genReport() {
  const period = ($('#periodSel') || {}).value || '最近30天';
  const btnEl = $('[data-act="gen-report"]');
  if (btnEl) { btnEl.disabled = true; btnEl.textContent = '生成中…'; }
  try {
    const r = await api('/api/reports/generate', { method: 'POST', body: { period } });
    S.reportOpen.add(Number(r.id));
    toast('报告已生成', 'ok');
    await refresh();
  } catch (e) {
    toast('生成失败：' + e.message, 'err');
    if (btnEl) { btnEl.disabled = false; btnEl.innerHTML = ICON.chart + ' 生成报告'; }
  }
}

async function askAI() {
  const input = $('#askInput');
  const box = $('#askAnswer');
  if (!input || !box) return;
  const q = input.value.trim();
  if (!q) { toast('先写个问题', 'err'); return; }
  box.innerHTML = '<div class="ask-answer"><div class="muted fs12">AI 思考中…</div></div>';
  const sel = $('#askSpecimen');
  try {
    const r = await api('/api/ai/consult', {
      method: 'POST',
      body: { question: q, specimen_id: sel ? (Number(sel.value) || null) : null },
    });
    box.innerHTML = `<div class="ask-answer">
      <div class="who">${esc(r.provider || 'AI')}${r.model ? ' · ' + esc(r.model) : ''}${r.degraded ? ' · 降级' : ''}</div>
      <div class="md">${md2html(r.answer || '')}</div></div>`;
  } catch (e) {
    box.innerHTML = `<div class="ask-answer"><div class="who">提问失败</div>
      <div class="muted fs12">${escE(e.message)}</div></div>`;
  }
}

// ================================================================
// ★ v2：首页 AI 顾问
// ================================================================
async function heroAsk(preset) {
  const input = $('#heroInput');
  let q = (preset || '').trim();
  if (!q && input) q = input.value.trim();
  if (!q) { toast('先写个问题', 'err'); return; }
  if (input) input.value = q;

  const sel = $('#heroSpec');
  S.aiHeroSpec = sel ? sel.value : '';
  S.aiHeroBusy = true;
  S.aiHeroAnswer = '';
  renderView();

  try {
    const r = await api('/api/ai/consult-context', {
      method: 'POST',
      body: {
        question: q,
        specimen_id: S.aiHeroSpec ? Number(S.aiHeroSpec) : null,
      },
    });
    const who = `${r.provider || 'AI'}${r.model ? ' · ' + r.model : ''}${r.degraded ? ' · 降级' : ''}`;
    S.aiHeroAnswer = `<div class="who">${esc(who)}</div><div class="md">${md2html(r.answer || '')}</div>`;
    if (r.weather && r.weather.ok) S.weather = r.weather;
  } catch (e) {
    S.aiHeroAnswer = `<div class="who">提问失败</div><div class="muted fs12">${escE(e.message)}</div>`;
  }
  S.aiHeroBusy = false;
  renderView();
}

// ================================================================
// ★ v2：删除（级联）
// ================================================================
async function delSpecimen(id) {
  let impact = null;
  try {
    const d = await api(`/api/specimens/${id}/impact`);
    impact = d.impact;
  } catch (e) {
    toast(e.message, 'err');
    return;
  }

  const sp = S.specimens.find(x => String(x.id) === String(id));
  const name = sp ? sp.name : '这株植物';
  const labels = {
    plant_care_logs: '养护记录',
    plant_health_observations: '健康观察',
    plant_diaries: '成长日记',
    plant_tasks: '养护待办',
    plant_issues: '问题记录',
  };
  const rows = Object.keys(labels)
    .filter(k => impact[k] > 0)
    .map(k => `<div class="i-row"><span>${labels[k]}</span><b>${impact[k]} 条</b></div>`)
    .join('');
  const recogN = impact.plant_ai_recognitions || 0;
  const recogRow = recogN > 0
    ? `<div class="i-row"><span>AI 识别记录</span><b>${recogN} 条</b></div>` : '';

  const body = `
    <div class="del-box">
      <div class="del-name">删除「${esc(name)}」？</div>
      <div>这株植物会从花园里移除${impact.total > 0 ? '，下面这些关联记录也会<b>一并删除</b>' : '（没有关联记录）'}：</div>
      <div class="del-impact">
        ${rows || '<div class="i-row"><span>关联记录</span><b>0 条</b></div>'}
        ${recogRow}
        <div class="i-total">共影响 ${impact.total + recogN} 条记录</div>
      </div>
      <div class="field-hint">删除后无法恢复。如果只是想暂时不养，可以把状态改成「休眠」。</div>
    </div>`;

  openModal('确认删除', body, async () => {
    await api(`/api/specimens/${id}?cascade=true`, { method: 'DELETE' });
    toast('已删除「' + name + '」', 'ok');
    if (S.currentSpec && String(S.currentSpec) === String(id)) closeDetail();
    await refresh();
  }, '确认删除');
}

// ================================================================
// ★ v2：编辑植物
// ================================================================
async function editSpecimen(id) {
  const sp = S.specimens.find(x => String(x.id) === String(id));
  if (!sp) { toast('找不到这株植物', 'err'); return; }
  const cats = (S.meta && S.meta.categories) ||
    ['观叶', '多肉', '开花', '香草', '水生', '蕨类', '其它'];
  const statuses = (S.meta && S.meta.statuses) || ['健康', '亚健康', '病态', '休眠'];

  const body = `
    <div class="form-grid">
      <div class="field"><label class="field-label">名称 *</label>
        <input class="input" id="f-name" value="${esc(sp.name)}"></div>
      <div class="field"><label class="field-label">品种（学名）</label>
        <input class="input" id="f-species" value="${esc(sp.species || '')}"
               placeholder="Monstera deliciosa"></div>
      <div class="field"><label class="field-label">类别</label>
        <select class="select" id="f-category">
          ${cats.map(x => `<option ${x === (sp.category || '观叶') ? 'selected' : ''}>${x}</option>`).join('')}
        </select></div>
      <div class="field"><label class="field-label">状态</label>
        <select class="select" id="f-status">
          ${statuses.map(x => `<option ${x === sp.status ? 'selected' : ''}>${x}</option>`).join('')}
        </select></div>
      <div class="field"><label class="field-label">栽培方式</label>
        <select class="select" id="f-cultivation">
          ${((S.meta && S.meta.cultivations) || [{ id: '土培', name: '土培' }]).map(c =>
            `<option value="${esc(c.id)}" ${c.id === (sp.cultivation || '土培') ? 'selected' : ''}>${esc(c.name || c.id)}</option>`).join('')}
        </select>
        <div class="field-hint">${esc(cultHint(sp.cultivation || '土培'))}</div></div>
      <div class="field"><label class="field-label">栽培目标</label>
        <select class="select" id="f-growth-goal">
          <option value="">不指定</option>
          ${((S.meta && S.meta.growth_goals) || []).map(g =>
            `<option value="${esc(g.id)}" ${g.id === (sp.growth_goal || '') ? 'selected' : ''}>${esc(g.name)}</option>`).join('')}
        </select></div>
      <div class="field"><label class="field-label">购入日期</label>
        <input class="input" id="f-purchase" type="date" value="${esc(sp.purchase_date || '')}"></div>
      <div class="field"><label class="field-label">摆放位置</label>
        <input class="input" id="f-location" value="${esc(sp.location || '')}" placeholder="客厅南窗"></div>
      <div class="field"><label class="field-label">光照需求</label>
        <input class="input" id="f-light" value="${esc(sp.light || '')}" placeholder="明亮散射光，忌直晒"></div>
      <div class="field"><label class="field-label">浇水周期（天）</label>
        <input class="input" id="f-water" type="number" min="1" value="${esc(sp.water_freq || 7)}"></div>
      <div class="field"><label class="field-label">施肥周期（天）</label>
        <input class="input" id="f-fert" type="number" min="0" value="${esc(sp.fert_freq || 0)}"></div>
      <div class="field"><label class="field-label">高度（cm）</label>
        <input class="input" id="f-height" type="number" step="0.5" value="${esc(sp.height_cm || 0)}"></div>
      <div class="field"><label class="field-label">盆径</label>
        <input class="input" id="f-pot" value="${esc(sp.pot_size || '')}" placeholder="24cm"></div>
      <div class="field full"><label class="field-label">备注</label>
        <textarea class="textarea" id="f-note">${escE(sp.note || '')}</textarea></div>
    </div>`;

  openModal('编辑植物', body, async () => {
    const name = $('#f-name').value.trim();
    if (!name) { toast('名称不能为空', 'err'); return false; }
    const payload = {
      name,
      species: $('#f-species').value.trim(),
      category: $('#f-category').value,
      status: $('#f-status').value,
      purchase_date: $('#f-purchase').value,
      location: $('#f-location').value.trim(),
      light: $('#f-light').value.trim(),
      water_freq: Number($('#f-water').value) || 7,
      fert_freq: Number($('#f-fert').value) || 0,
      height_cm: Number($('#f-height').value) || 0,
      pot_size: $('#f-pot').value.trim(),
      note: $('#f-note').value.trim(),
      /* ★ 2026-12-02：栽培方式 / 栽培目标原来只能建、不能改 → 补上 */
      cultivation: $('#f-cultivation').value || '土培',
      growth_goal: $('#f-growth-goal').value || '',
    };
    const r = await api('/api/specimens/' + id, { method: 'PATCH', body: payload });
    // ★ 保存自检：把「提交的值」和「库里读回来的值」逐个比 ——
    //   任何一个字段没存进去，立刻报出来，绝不假装成功。
    const bad = saveSelfCheck(payload, r && r.item);
    if (bad.length) {
      toast('这些字段没存进去：' + bad.join('、'), 'err');
      return false;
    }
    // 立刻用返回值更新本地缓存，界面不必等整页刷新
    const idx = S.specimens.findIndex(x => String(x.id) === String(id));
    if (idx >= 0 && r && r.item) S.specimens[idx] = Object.assign({}, S.specimens[idx], r.item);
    toast('已保存' + (r && r.changed && r.changed.length ? '（' + r.changed.length + ' 项变更）' : ''), 'ok');
    await refresh();
  }, '保存');
}

/**
 * 保存自检：提交的每个字段，和接口返回的 item 对比。
 * 返回不一致的字段名列表（空数组 = 全部存进去了）。
 */
function saveSelfCheck(payload, item) {
  if (!item) return Object.keys(payload);
  const bad = [];
  Object.keys(payload).forEach(k => {
    const want = payload[k];
    const got = item[k];
    const same = (typeof want === 'number')
      ? Math.abs(Number(got || 0) - want) < 1e-9
      : String(want == null ? '' : want) === String(got == null ? '' : got);
    if (!same) bad.push(k);
  });
  return bad;
}

// ================================================================
// ★ v2：用户档案（住址）
// ================================================================
function openProfileForm() {
  const p = S.profile || {};
  const body = `
    <div class="form-grid">
      <div class="field full"><label class="field-label">住址 *</label>
        <input class="input" id="p-address" value="${esc(p.address || '')}"
               placeholder="例如：杭州市西湖区文三路">
        <div class="field-hint">填了之后，AI 的养护建议会结合你当地的温度、湿度、降水、日照来给。</div></div>
      <div class="field"><label class="field-label">城市</label>
        <input class="input" id="p-city" value="${esc(p.city || '')}" placeholder="杭州"></div>
      <div class="field"><label class="field-label">称呼</label>
        <input class="input" id="p-name" value="${esc(p.name || '')}" placeholder="怎么称呼你"></div>
      <div class="field"><label class="field-label">气候偏好</label>
        <input class="input" id="p-climate" value="${esc(p.climate || '')}"
               placeholder="怕冻 / 耐寒 / 喜湿"></div>
      <div class="field full"><label class="field-label">养护强度（系统自动算，不用你选）</label>
        <div class="readonly-box" id="p-style-readonly">
          ${esc((S.style && S.style.style) || '录入植物后自动算')}${S.style && S.style.freq ? ' —— ' + esc(S.style.freq) : ''}
          <div class="field-hint">浇水/施肥的频率是由「每株植物的品种习性 + 你住址的实时天气 + 当前季节」算出来的。
            你的住址填对就行，风格不用选。</div>
        </div></div>
      <div class="field full"><label class="field-label">备注</label>
        <textarea class="textarea" id="p-note">${escE(p.note || '')}</textarea></div>
    </div>`;

  openModal('我的档案 · 住址', body, async () => {
    const addr = $('#p-address').value.trim();
    if (!addr) { toast('住址不能为空', 'err'); return false; }
    await api('/api/profile', { method: 'PUT', body: {
      address: addr,
      city: $('#p-city').value.trim(),
      name: $('#p-name').value.trim(),
      climate: $('#p-climate').value.trim(),
      // 养护风格不再由用户提交 —— 后端按植物 + 天气算
      care_style: p.care_style || '',
      watering_style: p.watering_style || '',
      note: $('#p-note').value.trim(),
    }});
    toast('已保存，正在查当地天气…', 'ok');
    await refresh();
    loadWeather();
  }, '保存');
}

// ================================================================
// ★ v2：天气
// ================================================================
async function loadWeather() {
  const addr = (S.profile || {}).address || '';
  if (!addr) { S.weather = null; return; }
  try {
    S.weather = await api('/api/weather?address=' + encodeURIComponent(addr));
  } catch (e) {
    S.weather = null;
  }
}

function calShift(n) {
  const cur = (S.calData ? S.calData.month : S.calMonth) || todayStr();
  const [y, m] = cur.split('-').map(Number);
  // 用本地时间拼，避免 toISOString 的时区偏移
  const y2 = m - 1 + n;
  const yy = y + Math.floor(y2 / 12);
  const mm = ((y2 % 12) + 12) % 12 + 1;
  S.calMonth = `${yy}-${String(mm).padStart(2, '0')}`;
  loadCalendar().then(renderView);
}

// ================================================================
// 详情浮层
// ================================================================
function openDetail(title, html) {
  $('#detailTitle').textContent = title;
  $('#detailBody').innerHTML = html;
  $('#detail').classList.add('open');
  $('#mask').classList.add('open');
}

function closeDetail() {
  $('#detail').classList.remove('open');
  $('#mask').classList.remove('open');
}

async function openSpecimen(id) {
  try {
    // ★ 2026-12-07 · 建议和档案并行拉（不阻塞弹窗）
    loadSpecAdvice(id);
    const d = await api('/api/specimens/' + id);
    const sp = d.item;
    S.currentSpec = id;
    const rec = d.recognition;
    const recHtml = rec ? `
      <div class="ai-recog-card">
        <div class="r-name">${esc(rec.plant_name || 'AI 识别')}</div>
        ${rec.scientific_name ? `<div class="r-sci">${escE(rec.scientific_name)}</div>` : ''}
        <div class="r-row"><div class="k">科属</div><div class="v">${esc(rec.family || '—')}</div></div>
        <div class="r-row"><div class="k">置信度</div><div class="v">${Math.round((rec.confidence || 0) * 100)}%</div></div>
        <div class="r-row"><div class="k">土壤</div><div class="v">${esc(rec.soil_status || '—')}</div></div>
        <div class="r-row"><div class="k">花盆</div><div class="v">${esc(rec.pot_type || '—')}</div></div>
        <div class="r-row"><div class="k">建议</div><div class="v">
          浇水 ${esc(rec.water_freq_days || '—')} 天 · 施肥 ${esc(rec.fert_freq_days || '—')} 天 ·
          湿度 ${esc(rec.humidity_need || '—')}</div></div>
        <div class="r-row"><div class="k">位置</div><div class="v">${escE(rec.location_advice || '—')}</div></div>
        <div class="r-row"><div class="k">病害</div><div class="v">${esc(rec.diseases || '—')}</div></div>
        ${rec.weather ? `<div class="r-row"><div class="k">识别时天气</div><div class="v">${esc(_weatherBrief(rec.weather))}</div></div>` : ''}
        ${rec.suggestion ? `<div class="smart-suggest" style="margin-top:9px">${esc(rec.suggestion)}</div>` : ''}
      </div>` : '';

    let html = `
      <div class="plant-hero" style="min-height:auto;padding:12px 0 16px">
        <div class="plant-avatar" style="width:64px;height:64px">
          ${sp.photo ? `<img src="/uploads/${esc(sp.photo)}" style="width:100%;height:100%;object-fit:cover;border-radius:20px">` : ICON.leaf}
        </div>
        <div>
          <div class="plant-name" style="font-size:17px">${esc(sp.name)}</div>
          <div class="plant-species">${esc(sp.species || '')}</div>
        </div>
      </div>
      <div class="flex gap6 mb16" style="flex-wrap:wrap">
        <span class="tag ${sp.status === '健康' ? 'green' : (sp.status === '病态' ? 'red' : 'orange')}">${esc(sp.status)}</span>
        <span class="tag plain">${esc(sp.category || '观叶')}</span>
        ${sp.pot_size ? `<span class="tag plain">${esc(sp.pot_size)}</span>` : ''}
      </div>
      ${recHtml}
      ${planCard(sp.plan)}
      ${renderSpecAdvice(S.specAdvice[sp.id])}
      <div class="flex gap9 mb16" style="flex-wrap:wrap">
        <button class="btn sm" data-act="replan" data-id="${sp.id}">按现在天气重算方案</button>
        <span class="muted fs11">算式与依据都在上面那张卡里</span>
      </div>
      <div class="card mb16">
        <div class="row"><div class="row-label">购入日期</div><div class="row-value mono">${esc(sp.purchase_date || '未填')}</div></div>
        <div class="row"><div class="row-label">摆放位置</div><div class="row-value">${esc(sp.location || '未填')}</div></div>
        <div class="row"><div class="row-label">光照需求</div><div class="row-value">${esc(sp.light || '未填')}</div></div>
        <div class="row"><div class="row-label">浇水周期</div><div class="row-value">${esc(sp.water_freq)} 天</div></div>
        <div class="row"><div class="row-label">施肥周期</div><div class="row-value">${sp.fert_freq ? esc(sp.fert_freq) + ' 天' : '未设置'}</div></div>
        <div class="row"><div class="row-label">高度</div><div class="row-value">${esc(sp.height_cm)} cm</div></div>
        <div class="row"><div class="row-label">最近浇水</div><div class="row-value mono">${esc(sp.last_watered || '未记录')}</div></div>
        <div class="row"><div class="row-label">最近施肥</div><div class="row-value mono">${esc(sp.last_fertilized || '未记录')}</div></div>
        ${sp.note ? `<div class="row"><div class="row-label">备注</div><div class="row-value">${escE(sp.note)}</div></div>` : ''}
      </div>
      <div class="flex gap9 mb16" style="flex-wrap:wrap">
        <button class="btn sm primary" data-act="d-add-care" data-id="${sp.id}">记一次养护</button>
        <button class="btn sm" data-act="d-add-health" data-id="${sp.id}">记一次观察</button>
        <button class="btn sm" data-act="edit-spec" data-id="${sp.id}">编辑</button>
        <button class="btn sm danger" data-act="d-del-spec" data-id="${sp.id}">删除</button>
      </div>

      <!-- ★ 2026-11-30：AI 智能诊断 + 病虫害治理 -->
      ${renderAIDiagnose(sp)}

      <!-- 生育期 / 栽培方式（结果类、采收类的特别提示） -->
      ${renderStageCard(sp)}

      <div class="section" style="margin:16px 0 9px"><div class="section-title">养护记录</div>
        <div class="section-desc">${d.care_logs.length} 条</div></div>
      ${d.care_logs.length ? d.care_logs.map(l => `
        <div class="row"><div class="row-label">${esc(l.type)}</div>
          <div class="row-value">${esc(l.amount || '')} ${escE(l.note || '')}
            <span class="muted fs11 mono">${esc(l.happened_on)}</span></div></div>`).join('')
        : '<div class="muted fs12">还没有养护记录</div>'}
      <div class="section" style="margin:16px 0 9px"><div class="section-title">健康观察</div>
        <div class="section-desc">${d.health.length} 次</div></div>
      ${d.health.length ? d.health.map(h => `
        <div class="row"><div class="row-label">${esc(h.level)}</div>
          <div class="row-value">${esc(h.symptoms || '')}
            <span class="muted fs11 mono">${esc(h.observed_on)} · ${esc(h.score)} 分</span></div></div>`).join('')
        : '<div class="muted fs12">还没有观察记录</div>'}
      <div class="section" style="margin:16px 0 9px"><div class="section-title">成长日记</div>
        <div class="section-desc">${d.diaries.length} 篇</div></div>
      ${d.diaries.length ? d.diaries.map(t => `
        <div class="row"><div class="row-label">${esc(t.written_on)}</div>
          <div class="row-value"><b>${esc(t.title || '无标题')}</b><br>
            <span class="muted fs12">${esc((t.body || '').slice(0, 60))}</span></div></div>`).join('')
        : '<div class="muted fs12">还没有日记</div>'}
    `;
    openDetail(sp.name, html);
    wireDetail(sp.id);
  } catch (e) { toast(e.message, 'err'); }
}

/* ================================================================
   ★ 2026-11-30：AI 智能诊断 + 病虫害治理面板
   ================================================================ */

/** 诊断面板：症状输入 + 本地库命中 + AI 结论 */
function renderAIDiagnose(sp) {
  const D = S.diagnose || {};
  const isThis = D.specimenId === sp.id;
  const busy = isThis && D.busy;

  let body = `
    <div class="diag-input">
      <textarea class="textarea" id="diagText" rows="2"
        placeholder="描述你看到的症状，例如：叶子背面有白色小虫，枝条上有硬壳，叶子发黄">${escE(isThis ? (D.text || '') : '')}</textarea>
      <div class="flex gap9" style="margin-top:8px;flex-wrap:wrap">
        <button class="btn sm primary" data-act="diag-run" data-id="${sp.id}" ${busy ? 'disabled' : ''}>
          ${busy ? '诊断中…' : iconSvg('search', 13) + ' 开始诊断'}
        </button>
        <button class="btn sm" data-act="diag-ask" data-id="${sp.id}" ${busy ? 'disabled' : ''}>
          ${iconSvg('chat', 13, '')} 问 AI 养护顾问
        </button>
        <button class="btn sm subtle" data-act="pest-list" data-id="${sp.id}">${iconSvg('book', 13, '')} 病虫害图鉴</button>
      </div>
    </div>`;

  if (isThis && D.result) {
    const r = D.result;
    const conf = { '高': 'tag green', '中': 'tag', '低': 'tag orange' }[r.confidence] || 'tag';
    body += `<div class="diag-result">
      <div class="diag-conf">
        <span class="${conf}">置信度 ${esc(r.confidence || '中')}</span>
        ${r.weather_text ? `<span class="muted fs11">${escE(r.weather_text)}</span>` : ''}
      </div>`;

    if ((r.local_matches || []).length) {
      body += `<div class="diag-block">
        <div class="diag-block-t">本地库命中（标准方案）</div>`;
      for (const m of r.local_matches) {
        const sev = { '致命': 'red', '高': 'orange', '中': '', '低': '' }[m.severity] || '';
        body += `<div class="pest-card">
          <div class="pest-head">
            <b>${esc(m.name)}</b>
            <span class="tag ${sev}">${esc(m.severity)}</span>
          </div>
          <div class="pest-cause">病因：${esc(m.cause || '')}</div>
          <ol class="pest-steps">${(m.steps || []).map(s => `<li>${esc(s)}</li>`).join('')}</ol>
          ${m.medicine ? `<div class="pest-med">${iconSvg('capsule', 13, '')} 用药：${esc(m.medicine)}</div>` : ''}
          <details class="pest-prevent"><summary>预防（${(m.prevent || []).length} 条）</summary>
            <ul>${(m.prevent || []).map(s => `<li>${esc(s)}</li>`).join('')}</ul>
          </details>
        </div>`;
      }
      body += `</div>`;
    }

    if (r.ai_text) {
      body += `<div class="diag-block">
        <div class="diag-block-t">AI 针对性建议</div>
        <div class="md">${md2html(r.ai_text)}</div>
      </div>`;
    }
    body += `</div>`;
  }

  return `<div class="section" style="margin:16px 0 9px">
      <div class="section-title">AI 智能诊断</div>
      <div class="section-desc">症状 → 病因 → 处理</div>
    </div>
    <div class="card diag-card">${body}</div>`;
}

/** 生育期卡片：结果类/采收类的特别提醒 */
function renderStageCard(sp) {
  const plan = sp.plan || {};
  const parts = [];
  if (plan.cultivation) {
    parts.push(`<div class="row"><div class="row-label">栽培方式</div>
      <div class="row-value">${esc(plan.cultivation)}
        <span class="muted fs11">${escE(plan.cultivation_note || '')}</span></div></div>`);
  }
  if (plan.stage_name) {
    parts.push(`<div class="row"><div class="row-label">当前生育期</div>
      <div class="row-value"><b>${esc(plan.stage_name)}</b>
        ${plan.stage_focus ? `<span class="muted fs11">${esc(plan.stage_focus)}</span>` : ''}</div></div>`);
  }
  if (plan.pollination) {
    parts.push(`<div class="row"><div class="row-label">授粉</div>
      <div class="row-value">${esc(plan.pollination)}</div></div>`);
  }
  if (plan.fruit_tip) {
    parts.push(`<div class="row"><div class="row-label">${plan.is_harvest ? '采收' : '结果'}要点</div>
      <div class="row-value">${esc(plan.fruit_tip)}</div></div>`);
  }
  if ((plan.extra_tips || []).length) {
    parts.push(`<div class="row"><div class="row-label">阶段提醒</div>
      <div class="row-value"><ul class="tip-list">${plan.extra_tips.map(t => `<li>${esc(t)}</li>`).join('')}</ul></div></div>`);
  }
  if (!parts.length) return '';
  return `<div class="section" style="margin:16px 0 9px">
      <div class="section-title">当前阶段要点</div>
      <div class="section-desc">随生育期变化</div>
    </div>
    <div class="card">${parts.join('')}</div>`;
}

/** 用现在的天气重算这株的方案（证明建议是随天气变的） */async function replanSpecimen(id) {
  try {
    toast('正在按当前天气重算…', 'ok');
    const d = await api('/api/care/plan/' + id);
    const sp = S.specimens.find(x => String(x.id) === String(id));
    if (sp) sp.plan = d.plan;
    await loadSpecimens();
    const fresh = S.specimens.find(x => String(x.id) === String(id));
    renderView();
    if (fresh) openSpecimen(id);
    toast('已重算：' + ((d.plan && d.plan.water_action) || ''), 'ok');
  } catch (e) { toast(e.message, 'err'); }
}

function wireDetail(sid) {
  $('#detailBody').querySelectorAll('[data-act]').forEach(b => {
    b.onclick = async () => {
      const a = b.dataset.act;
      if (a === 'd-del-spec') {
        closeDetail();
        delSpecimen(sid);
      } else if (a === 'd-add-care') {
        closeDetail(); openCareForm(sid);
      } else if (a === 'd-add-health') {
        closeDetail(); openHealthForm(sid);
      } else if (a === 'edit-spec') {
        closeDetail(); editSpecimen(sid);
      } else if (a === 'diag-run') {
        runDiagnose(sid);
      } else if (a === 'diag-ask') {
        askSpecimenAI(sid);
      } else if (a === 'pest-list') {
        openPestLibrary();
      }
    };
  });
}

/* ================================================================
   ★ AI 诊断 / 病虫害图鉴（2026-11-30）
   ================================================================ */

async function runDiagnose(sid) {
  const ta = $('#diagText');
  const text = ta ? ta.value.trim() : '';
  if (!text) { toast('先写一下你看到的症状', 'err'); return; }

  S.diagnose = { specimenId: sid, text, busy: true, result: null };
  if (S.currentSpec && String(S.currentSpec) === String(sid)) openSpecimen(sid);
  toast('正在诊断…', 'ok');

  try {
    const r = await api('/api/ai/diagnose', {
      method: 'POST',
      body: { symptoms: text, specimen_id: Number(sid) },
    });
    S.diagnose = { specimenId: sid, text, busy: false, result: r };
    toast(r.local_matches && r.local_matches.length
      ? `命中 ${r.local_matches.length} 种病虫害，AI 已给方案`
      : 'AI 已给出诊断建议', 'ok');
  } catch (e) {
    S.diagnose = { specimenId: sid, text, busy: false, result: null };
    toast('诊断失败：' + e.message, 'err');
  }
  if (S.currentSpec && String(S.currentSpec) === String(sid)) openSpecimen(sid);
}

async function askSpecimenAI(sid) {
  const sp = S.specimens.find(x => String(x.id) === String(sid));
  const name = sp ? sp.name : '这株植物';
  const presets = [
    '这株植物现在该做什么？',
    sp && sp.plan && sp.plan.stage_name
      ? `现在是${sp.plan.stage_name}，要注意什么？` : '怎么才能开花？',
    sp && (sp.plan && sp.plan.is_fruit) ? '怎么让它结果？' : '怎么养得更好？',
    '最近叶子发黄是什么原因？',
  ];
  const q = window.prompt(`问 AI 养护顾问（关于「${name}」）`, presets[0]);
  if (!q || !q.trim()) return;

  /* ★ 流式提问（逐字渲染）—— 统一组件 v5-ai.js */
  openDetail(name + ' · AI 回答', `
    <div class="card">
      <div class="ai-text" id="streamText"></div>
      <div class="v5ai-bar" id="streamBar"></div>
    </div>`);
  const textEl = $('#streamText');
  const barEl = $('#streamBar');
  const think = V5AI.thinking('正在看你的植物档案思考…');
  textEl.appendChild(think);

  let handle = null;
  let acc = '';
  const stop = V5AI.stopButton(() => { if (handle) handle.abort(); });
  barEl.appendChild(stop);

  try {
    handle = await V5AI.stream(document.body, {
      url: '/api/ai/ask/stream',
      payload: { question: q.trim(), specimen_id: Number(sid) },
      onChunk: (piece, all) => {
        if (think.parentNode) think.remove();
        acc = all;
        V5AI.render(textEl, all, { markdown: md2html });
      },
      onRetry: (n) => {
        const t = document.createElement('span');
        t.className = 'v5ai-retry';
        t.textContent = `连接中断，正在重试（第 ${n} 次）…`;
        barEl.appendChild(t);
      },
      onDone: () => {
        if (think.parentNode) think.remove();
        V5AI.render(textEl, acc, { markdown: md2html, cursor: false });
      },
      onError: (msg) => {
        if (think.parentNode) think.remove();
        V5AI.render(textEl, acc || ('失败：' + msg), { markdown: md2html, cursor: false });
      },
    });
    await handle.done;
  } catch (e) {
    if (think.parentNode) think.remove();
    V5AI.render(textEl, acc || ('失败：' + e.message), { markdown: md2html, cursor: false });
  }
}

/** 病虫害图鉴（本地库，不调模型） */
async function openPestLibrary() {
  toast('加载病虫害图鉴…', 'ok');
  try {
    const d = await api('/api/pests');
    S.pestLib = d.items || [];
  } catch (e) {
    toast('加载失败：' + e.message, 'err');
    return;
  }
  const groups = {};
  for (const p of S.pestLib) (groups[p.severity] = groups[p.severity] || []).push(p);
  const order = ['致命', '高', '中', '低'];
  let html = `<div class="card" style="margin-bottom:12px">
    <div class="muted fs12">共 ${S.pestLib.length} 种。每种都给了「病因 / 处理步骤 / 预防 / 用药」，
    在详情页点「开始诊断」，系统会先按症状匹配这里的标准方案，再让 AI 结合你的品种和天气补充。</div></div>`;
  for (const sev of order) {
    const list = groups[sev];
    if (!list || !list.length) continue;
    const cls = { '致命': 'red', '高': 'orange' }[sev] || '';
    html += `<div class="section" style="margin:14px 0 8px">
      <div class="section-title">${esc(sev)}危 · ${list.length} 种</div></div>
      <div class="card" style="margin-bottom:12px">`;
    for (const p of list) {
      html += `<details class="pest-item">
        <summary><b>${esc(p.name)}</b><span class="tag ${cls}">${esc(p.severity)}</span></summary>
        <div class="pest-cause">症状：${esc((p.signs || []).join('；'))}</div>
        <div class="pest-cause">病因：${esc(p.cause || '')}</div>
        <ol class="pest-steps">${(p.steps || []).map(s => `<li>${esc(s)}</li>`).join('')}</ol>
        ${p.medicine ? `<div class="pest-med">${iconSvg('capsule', 13, '')} 用药：${esc(p.medicine)}</div>` : ''}
        <details class="pest-prevent"><summary>预防</summary>
          <ul>${(p.prevent || []).map(s => `<li>${esc(s)}</li>`).join('')}</ul>
        </details>
      </details>`;
    }
    html += `</div>`;
  }
  openDetail('病虫害图鉴', html);
}

/** 把存库的天气 JSON 压成一句短语 */
function _weatherBrief(wjson) {
  try {
    const w = typeof wjson === 'string' ? JSON.parse(wjson) : wjson;
    if (!w || !w.ok) return '—';
    const bits = [`${w.temp_c}℃`, w.condition, `湿度 ${w.humidity}%`];
    if (w.today_min_c != null && w.today_max_c != null) {
      bits.push(`今日 ${w.today_min_c}~${w.today_max_c}℃`);
    }
    return bits.filter(Boolean).join(' · ');
  } catch (e) {
    return '—';
  }
}

async function openKnowledge(id) {
  const k = S.knowledge.find(x => String(x.id) === String(id));
  if (!k) return;
  openDetail(k.title, `
    <div class="flex gap6 mb12" style="flex-wrap:wrap">
      <span class="tag green">${esc(k.category || '基础')}</span>
      ${String(k.tags || '').split(',').filter(Boolean)
        .map(t => `<span class="tag plain">${esc(t.trim())}</span>`).join('')}
      ${k.source ? `<span class="tag plain">${esc(k.source)}</span>` : ''}
    </div>
    <div class="analysis">${esc(k.body || '')}</div>
  `);
}

// ================================================================
// 弹窗表单
// ================================================================
function openModal(title, bodyHtml, onSubmit, submitLabel) {
  $('#modalTitle').textContent = title;
  $('#modalBody').innerHTML = bodyHtml;
  $('#modalFoot').innerHTML =
    `<button class="btn" data-dlg="cancel">取消</button>
     <button class="btn primary" data-dlg="ok">${esc(submitLabel || '保存')}</button>`;
  $('#modalWrap').classList.add('open');
  $('#modalFoot [data-dlg="ok"]').onclick = async () => {
    try {
      const ok = await onSubmit();
      if (ok !== false) closeModal();
    } catch (e) { toast(e.message, 'err'); }
  };
  $('#modalFoot [data-dlg="cancel"]').onclick = closeModal;
  setTimeout(() => {
    const f = $('#modalBody input, #modalBody textarea, #modalBody select');
    if (f) f.focus();
  }, 60);
}

function closeModal() { $('#modalWrap').classList.remove('open'); }

function specOptions(selected) {
  return S.specimens.map(s =>
    `<option value="${s.id}" ${String(s.id) === String(selected) ? 'selected' : ''}>${esc(s.name)}</option>`
  ).join('');
}

// ================================================================
// ★ 录入向导：3 步（照片识别 → 确认识别 → 确认养护方案）
//    目标：用户只做「拍张照 + 填个地址」，其余全部自动算好。
// ================================================================
function openSpecForm() {
  const addr = (S.profile || {}).address || '';
  S.wiz = {
    step: 1, busy: false, addr: addr,
    file: null, photo: '', recogId: 0, rec: {},
    suggestion: '', weatherText: '', err: '',
    plan: null, manual: false,
    // 用户可微调的表单值
    form: { name: '', species: '', category: '观叶', status: '健康',
            pot_size: '', height_cm: '', note: '', location: '',
            water_freq: '', fert_freq: '' },
  };
  $('#modalTitle').textContent = '录入植物 · 第 1 步 / 3';
  $('#modalWrap').classList.add('open');
  wizRender();
}

function wizStepHtml() {
  const W = S.wiz;
  const f = W.form;

  // ---------------- 第 1 步：拍照 / 传图 ----------------
  if (W.step === 1) {
    return `
      <div class="wiz-steps">
        ${[1, 2, 3].map(n => `<div class="wiz-dot ${n === 1 ? 'on' : ''}">
          <span>${n}</span>${['拍照识别', '确认品种', '确认方案'][n - 1]}</div>`).join('')}
      </div>
      <div class="wiz-lead">
        只做两件事：<b>给它拍张照</b>、<b>确认一下住在哪儿</b>。
        品种、浇水几天一次、施什么肥、摆哪儿 —— 都由系统按品种 + 当地天气算。
      </div>
      <label class="drop-zone ${W.file ? 'has-file' : ''}" id="wizDrop">
        <input type="file" id="wizFile" accept="image/*" hidden>
        ${W.file ? `<img src="${W.preview || ''}" alt="预览">` : `
          <div class="dz-ico">${ICON.photo}</div>
          <div class="dz-main">点这里选一张植物照片</div>
          <div class="dz-sub">也可以直接把图片拖进来 · JPG / PNG</div>`}
      </label>
      <div class="field" style="margin-top:12px">
        <label class="field-label">住址（只用来查当地天气，不必精确到门牌）</label>
        <input class="input" id="wizAddr" value="${esc(W.addr)}" placeholder="例如：杭州市西湖区">
        <div class="field-hint">${W.addr ? '已用档案里的住址，不用改' : '填城市或区就行'}</div>
      </div>
      ${W.err ? `<div class="wiz-err">${esc(W.err)}</div>` : ''}`;
  }

  // ---------------- 第 2 步：确认识别结果 ----------------
  if (W.step === 2) {
    const rec = W.rec || {};
    const conf = Math.round((rec.confidence || 0) * 100);
    return `
      <div class="wiz-steps">
        ${[1, 2, 3].map(n => `<div class="wiz-dot ${n === 2 ? 'on' : n < 2 ? 'done' : ''}">
          <span>${n}</span>${['拍照识别', '确认品种', '确认方案'][n - 1]}</div>`).join('')}
      </div>
      ${W.photo ? `<div class="wiz-photo-row">
        <img src="/uploads/${esc(W.photo)}" alt="植物照片">
        <div class="wiz-recog">
          ${rec.plant_name ? `<div class="wr-name">${esc(rec.plant_name)}
            ${conf ? `<span class="tag green">识别置信度 ${conf}%</span>` : ''}</div>` : ''}
          ${rec.family ? `<div class="wr-line">科属：${esc(rec.family)}</div>` : ''}
          ${rec.soil_status ? `<div class="wr-line">盆土：${esc(rec.soil_status)}</div>` : ''}
          ${rec.pot_type ? `<div class="wr-line">花盆：${esc(rec.pot_type)}</div>` : ''}
          ${rec.recognize_note ? `<div class="wr-note">${escE(rec.recognize_note)}</div>` : ''}
        </div></div>` : ''}
      <div class="wiz-lead">${W.manual
        ? '没能自动识别 —— 从下面选个品种就行，方案照样会算。'
        : '识别错了直接改，或者从品种库里选一个。'}</div>
      ${W.err ? `<div class="wiz-err">${esc(W.err)}</div>` : ''}
      <div class="form-grid">
        <div class="field"><label class="field-label">品种名称 *</label>
          <input class="input" id="w-name" list="w-species" value="${esc(f.name)}"
                 placeholder="龟背竹" autocomplete="off">
          <datalist id="w-species">${(S.traits || []).map(t =>
            `<option value="${esc(t.name)}">${esc(t.category || '')}</option>`).join('')}</datalist>
        </div>
        <div class="field"><label class="field-label">学名（可不填）</label>
          <input class="input" id="w-species-name" value="${esc(f.species)}"
                 placeholder="Monstera deliciosa"></div>
        <div class="field"><label class="field-label">类别</label>
          <select class="select" id="w-category">
            ${(S.meta ? S.meta.categories : ['观叶']).map(x =>
              `<option ${x === f.category ? 'selected' : ''}>${x}</option>`).join('')}
          </select></div>
        <div class="field"><label class="field-label">栽培方式</label>
          <select class="select" id="w-cultivation">
            ${(S.meta ? (S.meta.cultivations || []) : []).map(c =>
              `<option value="${esc(c.id)}" ${c.id === f.cultivation ? 'selected' : ''}>${esc(c.name || c.id)}</option>`).join('')
              || `<option value="土培" ${f.cultivation === '土培' ? 'selected' : ''}>土培</option>`}
          </select>
          <div class="field-hint" id="w-cult-hint">${esc(cultHint(f.cultivation))}</div></div>
        <div class="field"><label class="field-label">栽培目标</label>
          <select class="select" id="w-growth-goal">
            <option value="">不指定</option>
            ${(S.meta ? (S.meta.growth_goals || []) : []).map(g =>
              `<option value="${esc(g.id)}" ${g.id === f.growth_goal ? 'selected' : ''}>${esc(g.name)}</option>`).join('')}
          </select>
          <div class="field-hint">结果类会额外给授粉、疏果建议；采收类给掐尖建议</div></div>
        <div class="field"><label class="field-label">状态</label>
          <select class="select" id="w-status">
            ${(S.meta ? S.meta.statuses : ['健康']).map(x =>
              `<option ${x === f.status ? 'selected' : ''}>${x}</option>`).join('')}
          </select></div>
        <div class="field"><label class="field-label">盆径</label>
          <input class="input" id="w-pot" value="${esc(f.pot_size)}" placeholder="24cm"></div>
        <div class="field"><label class="field-label">高度（cm）</label>
          <input class="input" id="w-height" type="number" step="0.5" value="${esc(f.height_cm)}"></div>
        <div class="field full"><label class="field-label">备注（可不填）</label>
          <textarea class="textarea" id="w-note" placeholder="买来多久、有没有虫…">${escE(f.note)}</textarea></div>
      </div>`;
  }

  // ---------------- 第 3 步：确认系统算好的养护方案 ----------------
  const plan = W.plan || {};
  const rec = W.rec || {};
  return `
    <div class="wiz-steps">
      ${[1, 2, 3].map(n => `<div class="wiz-dot ${n === 3 ? 'on' : 'done'}">
        <span>${n}</span>${['拍照识别', '确认品种', '确认方案'][n - 1]}</div>`).join('')}
    </div>
    <div class="wiz-lead">
      下面这些<b>都是算出来的</b>，依据是「${esc(f.name || '这株')}的品种习性 + ${escE((plan.weather_ok ? (plan.weather_text || '当地天气') : '通用室内条件'))} + ${esc(plan.season || '当季')}」。
      觉得哪里不对可以微调，不改也行。
    </div>
    ${plan.error ? `<div class="wiz-err">方案计算失败：${esc(plan.error)}</div>` : `
    <div class="plan-card" style="margin:0 0 12px">
      <div class="plan-hero ${plan.water_urgent ? 'urgent' : ''}">
        <div class="ph-act">${escE(plan.water_action || '')}</div>
        <div class="ph-sub">大约每 <b>${esc(plan.water_days)}</b> 天浇一次</div>
      </div>
      <div class="plan-grid">
        <div class="pg-item"><div class="pg-k">施肥</div>
          <div class="pg-v">${escE(plan.fert_action || '—')}</div>
          <div class="pg-s">${esc(plan.fert_type || '')}</div></div>
        <div class="pg-item"><div class="pg-k">摆放位置</div>
          <div class="pg-v">${esc(plan.position_short || '—')}</div></div>
        <div class="pg-item"><div class="pg-k">湿度</div>
          <div class="pg-v">${esc(plan.humidity_need || '—')}</div>
          <div class="pg-s">${escE(plan.humidity_advice || '')}</div></div>
        <div class="pg-item"><div class="pg-k">换盆</div>
          <div class="pg-v">${esc(plan.repot || '—')}</div></div>
      </div>
      ${(plan.risks || []).length ? `<div class="plan-risks">
        <div class="pg-k" style="margin-bottom:6px">当季要注意</div>
        ${plan.risks.map(r => `<div class="risk-row lv-${r.level === '高' ? 'high' : (r.level === '中' ? 'mid' : 'low')}">
          <div class="risk-title"><span class="risk-lv">${esc(r.level)}</span>${esc(r.title)}</div>
          <div class="risk-todo">→ ${esc(r.todo)}</div></div>`).join('')}
      </div>` : ''}
      <div class="plan-basis">
        <div class="pg-k">怎么算出来的</div>
        <div class="plan-formula mono">${esc(plan.water_formula || '')}</div>
        <ul>${(plan.water_reasons || []).map(r => `<li>${esc(r)}</li>`).join('')}</ul>
      </div>
    </div>`}
    <div class="plan-loc">
      <label class="field-label">摆放位置（可改，会一起保存）</label>
      <input class="input" id="w-location" value="${esc(f.location || plan.position_short || '')}"
             placeholder="客厅东窗边">
      <div class="field-hint">系统的建议是「${esc(plan.position_short || '—')}」，按实际情况改成你家的位置。</div>
    </div>
    <details class="wiz-tweak">
      <summary>微调频率参数（不改就用系统算的）</summary>
      <div class="form-grid" style="margin-top:10px">
        <div class="field"><label class="field-label">浇水间隔（天）</label>
          <input class="input" id="w-water" type="number" min="1"
                 value="${esc(f.water_freq || plan.water_days || 7)}"></div>
        <div class="field"><label class="field-label">施肥间隔（天）</label>
          <input class="input" id="w-fert" type="number" min="0"
                 value="${esc(f.fert_freq || plan.fert_days || 0)}"></div>
        <div class="field"><label class="field-label">购入日期</label>
          <input class="input" id="w-purchase" type="date"></div>
      </div>
    </details>`;
}

function wizFootHtml() {
  const W = S.wiz;
  const cancel = `<button class="btn" data-wiz="cancel">取消</button>`;
  if (W.step === 1) {
    return `${cancel}
      <button class="btn" data-wiz="manual" ${W.busy ? 'disabled' : ''}>没有照片，手工填</button>
      <button class="btn primary" data-wiz="recognize" ${W.busy || !W.file ? 'disabled' : ''}>
        ${W.busy ? '识别中…' : '开始识别 →'}</button>`;
  }
  if (W.step === 2) {
    return `<button class="btn" data-wiz="prev">← 上一步</button>
      <button class="btn primary" data-wiz="next">下一步：看方案 →</button>`;
  }
  return `<button class="btn" data-wiz="prev">← 上一步</button>
    <button class="btn primary" data-wiz="save" ${W.busy ? 'disabled' : ''}>
      ${W.busy ? '保存中…' : '保存这株植物'}</button>`;
}

/* 栽培方式的一句话提示（说明「选这个意味着什么」） */
function cultHint(id) {
  const c = (S.meta && S.meta.cultivations || []).find(x => x.id === id);
  if (!c) return '';
  const m = { '水培': '根系泡水，浇水间隔更短，靠营养液供肥',
              '土培': '种在盆土里，浇透到盆底出水',
              '半水培': '上半身在土里、下半身泡水' }[id] || c.desc || '';
  return m + (c.water_hint ? ' · ' + c.water_hint : '');
}

function wizRender() {
  const W = S.wiz;
  if (!W) return;
  $('#modalTitle').textContent = `录入植物 · 第 ${W.step} 步 / 3`;
  $('#modalBody').innerHTML = wizStepHtml();
  $('#modalFoot').innerHTML = wizFootHtml();
  $('#modalBody').scrollTop = 0;

  // 步骤 1：选文件 / 拖拽
  const drop = $('#wizDrop');
  if (drop) {
    const input = $('#wizFile');
    drop.onclick = (e) => { if (e.target.tagName !== 'INPUT') input.click(); };
    input.onchange = () => {
      const file = input.files && input.files[0];
      if (!file) return;
      W.file = file;
      try { W.preview = URL.createObjectURL(file); } catch (e) { W.preview = ''; }
      W.err = '';
      wizRender();
    };
    drop.ondragover = (e) => { e.preventDefault(); drop.classList.add('drag'); };
    drop.ondragleave = () => drop.classList.remove('drag');
    drop.ondrop = (e) => {
      e.preventDefault();
      drop.classList.remove('drag');
      const file = e.dataTransfer.files && e.dataTransfer.files[0];
      if (file) {
        W.file = file;
        try { W.preview = URL.createObjectURL(file); } catch (err) { W.preview = ''; }
        W.err = '';
        wizRender();
      }
    };
  }
  const addr = $('#wizAddr');
  if (addr) addr.oninput = () => { W.addr = addr.value; };

  // 步骤 2：品种输入联动类别
  const nameIn = $('#w-name');
  if (nameIn) {
    nameIn.onchange = () => {
      const hit = (S.traits || []).find(t => t.name === nameIn.value.trim());
      if (hit && hit.category) $('#w-category').value = hit.category;
    };
  }

  // 底部按钮
  $$('#modalFoot [data-wiz]').forEach(b => {
    b.onclick = () => wizAction(b.dataset.wiz);
  });

  // 栽培方式换了 → 提示文案跟着换（不用重算，只换说明）
  const cultSel = $('#w-cultivation');
  if (cultSel) {
    cultSel.onchange = () => {
      const hint = $('#w-cult-hint');
      if (hint) hint.textContent = cultHint(cultSel.value);
    };
  }
}

async function wizAction(act) {
  const W = S.wiz;
  if (!W) return;
  if (act === 'cancel') { closeModal(); return; }

  if (act === 'recognize') {
    if (!W.file) { toast('先选一张照片', 'err'); return; }
    const addrEl = $('#wizAddr');
    W.addr = addrEl ? addrEl.value.trim() : W.addr;
    W.busy = true; W.err = ''; wizRender();
    const fd = new FormData();
    fd.append('file', W.file);
    fd.append('address', W.addr || '');
    try {
      const r = await api('/api/ai/recognize', { method: 'POST', form: fd });
      W.photo = r.photo || '';
      W.recogId = r.recognition_id || 0;
      W.rec = r.recognition || {};
      W.suggestion = r.suggestion || '';
      W.weatherText = r.weather_text || '';
      W.manual = false;
      W.form.name = W.rec.plant_name || '';
      W.form.species = W.rec.scientific_name || '';
      W.form.category = (S.meta && S.meta.categories || []).includes(W.rec.category)
        ? W.rec.category : '观叶';
      // 盆径只接受「24cm / 8寸」这种真尺寸；识别出的花盆描述放进备注，别塞进盆径
      const potTxt = String(W.rec.pot_type || '');
      const potM = potTxt.match(/(\d+(?:\.\d+)?)\s*(cm|CM|厘米|寸|号)/);
      W.form.pot_size = potM ? potM[0] : '';
      if (!potM && potTxt && potTxt !== '看不清') {
        W.form.note = '花盆：' + potTxt;
      }
      W.step = 2;
    } catch (e) {
      // ★ 优雅降级：识别失败不卡死，直接进手工确认，方案照样算
      W.manual = true;
      W.err = `识别没成功：${e.message}`;
      W.step = 2;
    } finally {
      W.busy = false;
      wizRender();
    }
    return;
  }

  if (act === 'manual') {
    W.manual = true; W.err = ''; W.step = 2;
    wizRender();
    return;
  }

  if (act === 'prev') {
    wizCollect();
    W.step = Math.max(1, W.step - 1);
    wizRender();
    return;
  }

  if (act === 'next') {
    if (!wizCollect()) return;
    if (!W.form.name) { toast('品种名称不能为空', 'err'); return; }
    W.busy = true; wizRender();
    try {
      const r = await api('/api/care/preview', { method: 'POST', body: {
        name: W.form.name, species: W.form.species,
        category: W.form.category, address: W.addr || '',
        pot_size: W.form.pot_size, height_cm: Number(W.form.height_cm) || 0,
      }});
      W.plan = r.plan || {};
      W.traitsInfo = r.traits || {};
      W.step = 3;
    } catch (e) {
      W.plan = { error: e.message };
      W.step = 3;
    } finally {
      W.busy = false;
      wizRender();
    }
    return;
  }

  if (act === 'save') {
    wizCollectSave();
    W.busy = true; wizRender();
    try {
      const payload = {
        name: W.form.name,
        species: W.form.species,
        category: W.form.category,
        status: W.form.status,
        purchase_date: W.form.purchase_date || '',
        location: W.form.location || '',
        light: (W.traitsInfo && W.traitsInfo.light_text) || '',
        water_freq: Number(W.form.water_freq) || 7,
        fert_freq: Number(W.form.fert_freq) || 0,
        height_cm: Number(W.form.height_cm) || 0,
        pot_size: W.form.pot_size || '',
        note: W.form.note || '',
        photo: W.photo || '',
        ai_recog_id: W.recogId || 0,
        /* ★ 2026-12-02 修正：栽培方式 / 栽培目标之前**没有放进 payload**，
           用户在第 2 步选了「水培」「结果」却被静默丢掉 ——
           wizCollect 明明读到了，却没人送到后端。
           → 补上，store.SPEC_FIELDS 里本来就有这两列。 */
        cultivation: W.form.cultivation || '土培',
        growth_goal: W.form.growth_goal || '',
      };
      const r = await api('/api/specimens', { method: 'POST', body: payload });
      toast('已加入花园，养护方案已按当地天气算好', 'ok');
      S.wiz = null;
      closeModal();
      await refresh();
      if (r && r.id) setTimeout(() => openSpecimen(r.id), 260);
    } catch (e) {
      W.busy = false;
      wizRender();
      toast(e.message, 'err');
    }
    return;
  }
}

/** 把当前步骤的输入收进 W.edit（返回名称是否为空由调用方判断） */
function wizCollect() {
  const W = S.wiz;
  if (!W) return false;
  const g = (sel) => { const n = $(sel); return n ? n.value : undefined; };
  if (W.step === 2) {
    W.form.name = (g('#w-name') || '').trim();
    W.form.species = (g('#w-species-name') || '').trim();
    W.form.category = g('#w-category') || '观叶';
    W.form.cultivation = g('#w-cultivation') || '土培';
    W.form.growth_goal = g('#w-growth-goal') || '';
    W.form.status = g('#w-status') || '健康';
    W.form.pot_size = (g('#w-pot') || '').trim();
    W.form.height_cm = g('#w-height') || '';
    W.form.note = g('#w-note') || '';
  }
  const addr = $('#wizAddr');
  if (addr) W.addr = addr.value.trim();
  return true;
}

function wizCollectSave() {
  wizCollect();
  const W = S.wiz;
  const g = (sel) => { const n = $(sel); return n ? n.value : undefined; };
  W.form.location = (g('#w-location') || '').trim();
  W.form.water_freq = g('#w-water');
  W.form.fert_freq = g('#w-fert');
  W.form.purchase_date = g('#w-purchase') || '';
}

/** 品种库（向导里的手工选项 + 依据展示用） */
async function loadTraits() {
  if (S.traits && S.traits.length) return;
  try {
    const d = await api('/api/care/traits');
    S.traits = d.items || [];
  } catch (e) { S.traits = []; }
}

function openTaskForm(date) {
  const body = `
    <div class="field"><label class="field-label">待办标题 *</label>
      <input class="input" id="f-title" placeholder="给龟背竹浇水"></div>
    <div class="form-grid">
      <div class="field"><label class="field-label">类型</label>
        <select class="select" id="f-kind">
          ${(S.meta ? S.meta.task_kinds : ['浇水']).map(x => `<option>${x}</option>`).join('')}
        </select></div>
      <div class="field"><label class="field-label">计划日期</label>
        <input class="input" id="f-date" type="date" value="${esc(date || todayStr())}"></div>
      <div class="field full"><label class="field-label">关联植物</label>
        <select class="select" id="f-spec"><option value="">（不关联）</option>${specOptions('')}</select></div>
      <div class="field full"><label class="field-label">备注</label>
        <input class="input" id="f-note" placeholder="约 300ml，浇透到底"></div>
    </div>`;
  openModal('新增待办', body, async () => {
    const t = $('#f-title').value.trim();
    if (!t) { toast('标题不能为空', 'err'); return false; }
    await api('/api/tasks', { method: 'POST', body: {
      title: t, kind: $('#f-kind').value,
      planned_on: $('#f-date').value || todayStr(),
      specimen_id: $('#f-spec').value ? Number($('#f-spec').value) : null,
      note: $('#f-note').value.trim(),
    }});
    toast('已添加', 'ok'); await refresh();
  }, '添加');
}

function openCareForm(specimenId) {
  const body = `
    <div class="form-grid">
      <div class="field"><label class="field-label">植物</label>
        <select class="select" id="f-spec">${specOptions(specimenId || '')}</select></div>
      <div class="field"><label class="field-label">类型</label>
        <select class="select" id="f-type">
          ${(S.meta ? S.meta.care_types : ['浇水']).map(x => `<option>${x}</option>`).join('')}
        </select></div>
      <div class="field"><label class="field-label">日期</label>
        <input class="input" id="f-date" type="date" value="${todayStr()}"></div>
      <div class="field"><label class="field-label">用量</label>
        <input class="input" id="f-amount" placeholder="300ml"></div>
      <div class="field full"><label class="field-label">备注</label>
        <input class="input" id="f-note" placeholder="浇透到底，盆底出水"></div>
    </div>`;
  openModal('记一次养护', body, async () => {
    await api('/api/care-logs', { method: 'POST', body: {
      specimen_id: Number($('#f-spec').value) || null,
      type: $('#f-type').value,
      happened_on: $('#f-date').value,
      amount: $('#f-amount').value.trim(),
      note: $('#f-note').value.trim(),
    }});
    toast('已记录', 'ok'); await refresh();
  }, '记录');
}

function openHealthForm(specimenId) {
  const body = `
    <div class="form-grid">
      <div class="field"><label class="field-label">植物 *</label>
        <select class="select" id="f-spec">${specOptions(specimenId || '')}</select></div>
      <div class="field"><label class="field-label">观察日期</label>
        <input class="input" id="f-date" type="date" value="${todayStr()}"></div>
      <div class="field"><label class="field-label">健康等级</label>
        <select class="select" id="f-level">
          ${(S.meta ? S.meta.health_levels : ['健康']).map(x => `<option>${x}</option>`).join('')}
        </select></div>
      <div class="field"><label class="field-label">健康分（0-100）</label>
        <input class="input" id="f-score" type="number" min="0" max="100" value="90"></div>
      <div class="field full"><label class="field-label">症状描述</label>
        <textarea class="textarea" id="f-sym" placeholder="叶色浓绿，新叶展开正常，无虫"></textarea></div>
      <div class="field full"><label class="field-label">照片</label>
        <input class="input" id="f-photo" type="file" accept="image/*"></div>
      <div class="field full">
        <button class="btn sm" data-act="ai-advice">让 AI 给建议</button>
        <div id="aiAdvice" class="mt8 fs12 muted"></div>
      </div>
    </div>`;
  openModal('记录健康观察', body, async () => {
    const sid = Number($('#f-spec').value);
    if (!sid) { toast('请选择植物', 'err'); return false; }
    const photo = await uploadIfAny('#f-photo');
    await api('/api/health', { method: 'POST', body: {
      specimen_id: sid,
      observed_on: $('#f-date').value,
      level: $('#f-level').value,
      score: Number($('#f-score').value) || 0,
      symptoms: $('#f-sym').value.trim(),
      photo,
      advice: $('#aiAdvice').dataset.text || '',
    }});
    toast('已记录', 'ok'); await refresh();
  }, '保存');

  const advBtn = $('#modalBody [data-act="ai-advice"]');
  if (advBtn) advBtn.onclick = async () => {
    const sym = $('#f-sym').value.trim();
    if (!sym) { toast('先填症状描述', 'err'); return; }
    $('#aiAdvice').textContent = 'AI 分析中…';
    try {
      const r = await api('/api/ai/advice', { method: 'POST', body: {
        symptoms: sym, level: $('#f-level').value,
        specimen_id: Number($('#f-spec').value) || null,
      }});
      $('#aiAdvice').textContent = r.advice;
      $('#aiAdvice').dataset.text = r.advice;
    } catch (e) {
      $('#aiAdvice').textContent = 'AI 建议失败：' + e.message;
    }
  };
}

function openDiaryForm() {
  const body = `
    <div class="form-grid">
      <div class="field"><label class="field-label">植物</label>
        <select class="select" id="f-spec"><option value="">（不关联）</option>${specOptions('')}</select></div>
      <div class="field"><label class="field-label">日期</label>
        <input class="input" id="f-date" type="date" value="${todayStr()}"></div>
      <div class="field full"><label class="field-label">标题</label>
        <input class="input" id="f-title" placeholder="新叶终于开裂"></div>
      <div class="field full"><label class="field-label">正文</label>
        <textarea class="textarea" id="f-body" style="min-height:120px"
          placeholder="今天发现…"></textarea></div>
      <div class="field"><label class="field-label">心情 / 标签</label>
        <input class="input" id="f-mood" placeholder="期待"></div>
      <div class="field"><label class="field-label">照片</label>
        <input class="input" id="f-photo" type="file" accept="image/*"></div>
    </div>`;
  openModal('写成长日记', body, async () => {
    const photo = await uploadIfAny('#f-photo');
    await api('/api/diaries', { method: 'POST', body: {
      specimen_id: $('#f-spec').value ? Number($('#f-spec').value) : null,
      written_on: $('#f-date').value,
      title: $('#f-title').value.trim(),
      body: $('#f-body').value.trim(),
      mood: $('#f-mood').value.trim(),
      photo,
    }});
    toast('已记录', 'ok'); await refresh();
  }, '保存');
}

function openIssueForm(issue) {
  const i = issue || {};
  const body = `
    <div class="form-grid">
      <div class="field full"><label class="field-label">问题标题 *</label>
        <input class="input" id="f-title" value="${esc(i.title || '')}" placeholder="琴叶榕老叶发黄"></div>
      <div class="field"><label class="field-label">植物</label>
        <select class="select" id="f-spec"><option value="">（不关联）</option>${specOptions(i.specimen_id || '')}</select></div>
      <div class="field"><label class="field-label">状态</label>
        <select class="select" id="f-status">
          ${(S.meta ? S.meta.issue_statuses : ['待处理']).map(x =>
            `<option ${x === (i.status || '待处理') ? 'selected' : ''}>${x}</option>`).join('')}
        </select></div>
      <div class="field"><label class="field-label">病虫害类型</label>
        <input class="input" id="f-pest" value="${esc(i.pest || '')}" placeholder="红蜘蛛 / 蚜虫 / 黑斑病"></div>
      <div class="field"><label class="field-label">部位</label>
        <input class="input" id="f-part" value="${esc(i.part || '')}" placeholder="叶背 / 叶片 / 根部"></div>
      <div class="field"><label class="field-label">严重度</label>
        <select class="select" id="f-sev">
          ${['轻微','中等','严重'].map(x =>
            `<option ${x === (i.severity || '轻微') ? 'selected' : ''}>${x}</option>`).join('')}
        </select></div>
      <div class="field"><label class="field-label">照片</label>
        <input class="input" id="f-photo" type="file" accept="image/*"></div>
      <div class="field full"><label class="field-label">症状描述</label>
        <textarea class="textarea" id="f-sym">${esc(i.symptom || '')}</textarea></div>
      <div class="field full"><label class="field-label">处理方案</label>
        <textarea class="textarea" id="f-plan">${esc(i.plan || '')}</textarea></div>
    </div>`;
  openModal(i.id ? '编辑问题' : '记录问题', body, async () => {
    const title = $('#f-title').value.trim();
    if (!title) { toast('标题不能为空', 'err'); return false; }
    /* ★ 2026-12-02：照片之前只画了个文件选择框，提交时**根本没用它**
       —— 后端 plant_issues.photo 这一列永远存空。这里补上传。 */
    const photo = await uploadIfAny('#f-photo');
    const payload = {
      title,
      specimen_id: $('#f-spec').value ? Number($('#f-spec').value) : null,
      status: $('#f-status').value,
      pest: $('#f-pest').value.trim(),
      part: $('#f-part').value.trim(),
      severity: $('#f-sev').value,
      symptom: $('#f-sym').value.trim(),
      plan: $('#f-plan').value.trim(),
    };
    if (photo) payload.photo = photo;
    if (i.id) await api('/api/issues/' + i.id, { method: 'PATCH', body: payload });
    else await api('/api/issues', { method: 'POST', body: payload });
    toast('已保存', 'ok'); await refresh();
  }, '保存');
}

function editIssue(id) {
  const i = S.issues.find(x => String(x.id) === String(id));
  if (i) openIssueForm(i);
}

function openKnowForm() {
  const cats = (S.meta && S.meta.knowledge_categories) || ['基础'];
  const body = `
    <div class="form-grid">
      <div class="field full"><label class="field-label">标题 *</label>
        <input class="input" id="f-title" placeholder="龟背竹叶片不开裂怎么办"></div>
      <div class="field"><label class="field-label">分类</label>
        <select class="select" id="f-cat">${cats.map(x => `<option>${x}</option>`).join('')}</select></div>
      <div class="field"><label class="field-label">标签（逗号分隔）</label>
        <input class="input" id="f-tags" placeholder="龟背竹,开裂"></div>
      <div class="field full"><label class="field-label">正文</label>
        <textarea class="textarea" id="f-body" style="min-height:130px"></textarea></div>
      <div class="field full"><label class="field-label">来源</label>
        <input class="input" id="f-source" placeholder="养护手册 / 经验"></div>
    </div>`;
  openModal('新建知识卡', body, async () => {
    const title = $('#f-title').value.trim();
    if (!title) { toast('标题不能为空', 'err'); return false; }
    await api('/api/knowledge', { method: 'POST', body: {
      title, category: $('#f-cat').value,
      tags: $('#f-tags').value.trim(), body: $('#f-body').value.trim(),
      source: $('#f-source').value.trim(),
    }});
    toast('已创建', 'ok'); await refresh();
  }, '创建');
}

async function uploadIfAny(sel) {
  const inp = $(sel);
  if (!inp || !inp.files || !inp.files.length) return '';
  const fd = new FormData();
  fd.append('file', inp.files[0]);
  const r = await api('/api/upload', { method: 'POST', form: fd });
  return r.name || '';
}

// ================================================================
// 数据加载
// ================================================================
async function loadSpecimens() {
  const d = await api('/api/specimens');
  S.specimens = d.items || [];
  S.specStats = d.stats || {};
  S.style = d.style || {};        // ★ 系统算出来的养护强度（不是用户选的）
  S.weatherServer = d.weather || {};
}

async function loadTasks() {
  const d = await api('/api/tasks');
  S.tasks = d.items || [];
  S.today = d.today || [];
  S.overdue = d.overdue || [];
  // ★ 打卡激励数据（连续天数 / 本周完成率）
  try {
    S.streak = await api('/api/care/streak');
  } catch (e) { S.streak = S.streak || null; }
}

async function loadHealth() {
  const d = await api('/api/health');
  S.health = d.items || [];
}

async function loadDiaries() {
  const d = await api('/api/diaries');
  S.diaries = d.items || [];
}

async function loadCareLogs() {
  const d = await api('/api/care-logs');
  S.careLogs = d.items || [];
}

/* ★★ 2026-12-07 · 加载养护建议（★ 按物种/季节/环境差异化） */
async function loadAdvice() {
  S.adviceBusy = true;
  S.adviceErr = '';
  try {
    const d = await api('/api/care/advice');
    S.advice = d.items || [];
  } catch (e) {
    S.advice = [];
    S.adviceErr = e.message || String(e);
  } finally {
    S.adviceBusy = false;
  }
}

/* ★ 单株建议（详情弹窗） */
async function loadSpecAdvice(sid) {
  try {
    const d = await api('/api/care/advice/' + sid);
    S.specAdvice[sid] = d;
    return d;
  } catch (e) {
    return null;
  }
}

async function loadIssues() {
  const d = await api('/api/issues');
  S.issues = d.items || [];
}

async function loadKnowledge() {
  const q = new URLSearchParams();
  if (S.knowQuery) q.set('q', S.knowQuery);
  if (S.knowCat) q.set('category', S.knowCat);
  const d = await api('/api/knowledge?' + q.toString());
  S.knowledge = d.items || [];
}

async function loadReports() {
  const d = await api('/api/reports');
  S.reports = d.items || [];
}

async function loadCalendar() {
  const q = S.calMonth ? '?month=' + S.calMonth : '';
  S.calData = await api('/api/calendar' + q);
  if (!S.calMonth) S.calMonth = S.calData.month;
}

async function loadAIHealth() {
  try {
    const d = await api('/api/ai/health');
    const ps = d.providers || [];
    const ok = ps.some(p => p.healthy);
    $('#aiDot').className = 'dot ' + (ok ? 'running' : 'stopped');
    $('#aiLabel').textContent = ok
      ? ('AI 可用 · ' + (ps.find(p => p.healthy) || {}).label)
      : 'AI 引擎不可用';
  } catch (e) {
    $('#aiDot').className = 'dot failed';
    $('#aiLabel').textContent = 'AI 状态未知';
  }
}

async function loadProfile() {
  try {
    const d = await api('/api/profile');
    S.profile = d.profile || {};
    if (d.style_suggestion && d.style_suggestion.style) {
      S.style = d.style_suggestion;
    }
  } catch (e) {
    S.profile = {};
  }
}

async function refresh() {
  try {
    await Promise.all([
      loadSpecimens(), loadTasks(), loadHealth(), loadDiaries(),
      loadIssues(), loadKnowledge(), loadReports(), loadProfile(),
      loadTraits(),
    ]);
    // ★ 2026-12-07 · 建议要现算（依赖天气 + 档案），单独拉
    await loadAdvice();
    if (S.tab === 'calendar') await loadCalendar();
    renderNav();
    renderView();
    loadWeather().then(() => { if (S.tab === 'garden') renderView(); });
  } catch (e) {
    $('#content').innerHTML =
      `<div class="empty"><div class="empty-text">加载失败</div>
       <div class="empty-sub">${escE(e.message)}</div></div>`;
  }
}

// ================================================================
// 启动
// ================================================================
async function boot() {
  paintStaticIcons();
  try {
    S.meta = await api('/api/meta');
  } catch (e) {
    $('#content').innerHTML =
      `<div class="empty"><div class="empty-text">连不上服务</div>
       <div class="empty-sub">${escE(e.message)}</div></div>`;
    return;
  }
  $('#footDb').textContent = 'hub.db · plant_*';
  wireActions();
  $('#detailClose').onclick = closeDetail;
  $('#modalClose').onclick = closeModal;
  $('#mask').onclick = closeDetail;
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') { closeDetail(); closeModal(); }
  });
  switchTab('garden');
  await refresh();
  loadAIHealth();
}

boot();

/* ============================================================
   v5 · 背景初始化
   ============================================================ */
(function () {
  if (!window.V5) return;
  V5.init({
    bg: '/static/assets/bg-plant.jpg',
    accent: '#9BD77A',
    scrim: 0.32, bright: 0.92, sat: 0.82,
  });
  // 内容渲染后补入场动画 + 卡片光晕
  const enhance = () => {
    V5.stagger('.card, .risk-hero, .team-card, .find, .skill, .tier, .pick, .goal, .place, .person, .veh, .kpi', 38, 460);
    V5.glow('.card, .team-card, .find, .skill, .pick, .goal, .place, .person, .veh');
  };
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => setTimeout(enhance, 60));
  } else {
    setTimeout(enhance, 60);
  }
  // 内容区变化后重新增强（模块用 innerHTML 重绘）
  const obs = new MutationObserver(() => {
    clearTimeout(window.__v5t);
    window.__v5t = setTimeout(enhance, 80);
  });
  const c = document.getElementById('content');
  if (c) obs.observe(c, { childList: true, subtree: false });
})();
