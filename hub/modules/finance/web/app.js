/* ============================================================
   家庭理财系统 · 前端
   ============================================================ */
const $  = (s, r) => (r || document).querySelector(s);
const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));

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

/* ★ 后端下发的 emoji（问题图标 / 目标类型…）在渲染处换成扁平 SVG */
function emoSvg(emoji, size, cls) {
  if (typeof iconSvg !== 'function' || !emoji) return '';
  return iconSvg(iconKeyFromEmoji(emoji), size || 15, cls || '');
}

const S = {
  view: 'dash',
  meta: null,
  summary: null,
  budget: null,
  alloc: null,
  assets: null,
  savings: null,
  perf: null,
  health: null,
  goals: null,
  profile: 'balanced',
  rule: '50/30/20',
  busy: false,
  searchQ: '',
  searchResult: null,
  /* ★ 2026-12-02 新增：收支流水。
     ★ 之前后端有完整的 /api/income（GET/POST/DELETE），
       数据库里也有 6 条记录，但**前端从来没调用过**，
       导航里也没有入口 —— 收入功能整个是「只有后端没有前端」。
       用户原话：「家庭理财的我甚至找不到哪儿里录入收入情况，太差了！」 */
  income: [],
  expense: [],
  ledgerMonth: '',
};

function esc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

function md2html(t) {
  let s = esc(t || '');
  s = s.replace(/^### (.*)$/gm, '<h3>$1</h3>');
  s = s.replace(/^## (.*)$/gm, '<h2>$1</h2>');
  s = s.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
  s = s.replace(/`(.+?)`/g, '<code>$1</code>');
  s = s.replace(/^\s*[-*] (.+)$/gm, '<li>$1</li>');
  s = s.replace(/(<li>[\s\S]*?<\/li>)(?!\s*<li>)/g, '<ul>$1</ul>');
  s = s.replace(/^\s*(\d+)\. (.+)$/gm, '<li>$2</li>');
  s = s.replace(/<li>[\s\S]*?<\/li>(?!\s*<li>)/g, '<ul>$&</ul>');
  s = s.replace(/---/g, '<hr>');
  s = s.replace(/\n{2,}/g, '</p><p>');
  s = s.replace(/\n/g, '<br>');
  return '<p>' + s + '</p>';
}

async function api(path, opts = {}) {
  const o = { ...opts };
  if (o.body && typeof o.body !== 'string') {
    o.headers = { 'Content-Type': 'application/json', ...(o.headers || {}) };
    o.body = JSON.stringify(o.body);
  }
  const r = await fetch(path, o);
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = j.detail || msg; } catch (e) {}
    throw new Error(msg);
  }
  return r.json();
}

function toast(msg, kind = '') {
  const el = document.createElement('div');
  el.className = 'toast ' + kind;
  el.textContent = msg;
  $('#toasts').appendChild(el);
  setTimeout(() => { el.style.opacity = '0'; setTimeout(() => el.remove(), 260); }, 3600);
}

function money(n) {
  const v = Number(n || 0);
  if (Math.abs(v) >= 100000000) return (v / 100000000).toFixed(2) + ' 亿';
  if (Math.abs(v) >= 10000) return (v / 10000).toFixed(1) + ' 万';
  return v.toLocaleString('zh-CN', { maximumFractionDigits: 0 });
}
function pct(n) { return (Number(n || 0)).toFixed(1) + '%'; }

// ================================================================
// 加载
// ================================================================
async function load() {
  try {
    const q = await Promise.all([
      api('/api/meta'),
      api('/api/summary'),
      api('/api/budget?rule=' + encodeURIComponent(S.rule)),
      api('/api/allocation?profile=' + S.profile),
      api('/api/assets'),
      api('/api/savings'),
      api('/api/performance'),
      api('/api/health-check'),
      api('/api/goals'),
      // ★ 2026-12-02：把收支流水也拉上来（原来完全没拉）
      api('/api/income'),
      api('/api/expense'),
    ]);
    [S.meta, S.summary, S.budget, S.alloc, S.assets, S.savings,
     S.perf, S.health, S.goals, S.income, S.expense] = q;
    S.income = (S.income && S.income.items) || [];
    S.expense = (S.expense && S.expense.items) || [];
    render();
  } catch (e) {
    toast('加载失败：' + e.message, 'err');
  }
}

// ================================================================
// 渲染
// ================================================================
const VIEWS = {
  dash: renderDash, budget: renderBudget, asset: renderAsset,
  alloc: renderAlloc, save: renderSave, member: renderMember, goal: renderGoal,
  ledger: renderLedger,          /* ★ 2026-12-02 新增：收支记账 */
};

function render() {
  if (!S.meta) return;
  const titles = {
    dash: '家庭财务总览', budget: '月度预算', asset: '资产池',
    alloc: '资产配置', save: '沉淀计划', member: '家庭成员', goal: '目标',
    ledger: '收支记账',
  };
  $('#topTitle').textContent = titles[S.view] || S.view;
  $('#topSub').textContent = subFor(S.view);
  const c = $('#content');
  c.innerHTML = (VIEWS[S.view] || renderDash)();

  // 搜索结果插在最前面
  const sp = renderSearchPanel();
  if (sp) c.insertAdjacentHTML('afterbegin', sp);

  paintStaticIcons();
  wireContent();
}

/* ================================================================
   ★ 搜索（真实搜索：资产 / 流水 / 目标 / 预算 / 建议）
   ================================================================ */
const SCOPE_NAMES = {
  asset: '资产', income: '收入', expense: '支出',
  goal: '目标', budget: '预算', advice: '建议',
};

async function doSearch() {
  const input = $('#searchInput');
  S.searchQ = ((input && input.value) || '').trim();
  if (!S.searchQ) {
    S.searchResult = null;
    render();
    return;
  }
  const panel = $('#searchPanel');
  if (panel) {
    panel.innerHTML = `<div class="v5-search-panel"><div class="v5-search-status loading">
      <span class="v5-spin"></span>正在翻账本…</div></div>`;
  }
  try {
    S.searchResult = await api('/api/search?q=' + encodeURIComponent(S.searchQ));
  } catch (e) {
    S.searchResult = { items: [], error: e.message };
  }
  render();
}

function renderSearchPanel() {
  if (!S.searchQ) return '';
  const r = S.searchResult;
  if (!r) {
    return `<div class="v5-search-panel" id="searchPanel">
      <div class="v5-search-status loading"><span class="v5-spin"></span>搜索中…</div></div>`;
  }
  if (r.error) {
    return `<div class="v5-search-panel" id="searchPanel">
      <div class="v5-search-status err">搜索失败：${esc(r.error)}</div></div>`;
  }
  const items = r.items || [];
  if (!items.length) {
    return `<div class="v5-search-panel" id="searchPanel">
      <div class="v5-search-status empty">没有匹配「${esc(S.searchQ)}」的资产或流水</div>
      <div style="padding:10px 12px" class="fs12 muted">
        搜索范围：资产条目、收入与支出流水、攒钱目标、预算分类、AI 建议。<br>
        想问「该怎么配」这类问题，用右上角「问 AI」。
      </div></div>`;
  }
  const scopes = r.scopes || {};
  let h = `<div class="v5-search-panel" id="searchPanel">
    <div class="v5-search-status">找到 ${r.total} 条 · ${Object.keys(scopes).map(k =>
      `${esc(SCOPE_NAMES[k] || k)} ${scopes[k]}`).join(' · ')}
      <button class="btn sm" style="margin-left:auto" data-act="search-clear">清空</button>
    </div>`;
  for (const it of items.slice(0, 40)) {
    h += `<div class="v5-result">
      <span class="vr-icon">${emoSvg(it.icon || '', 14)}</span>
      <div class="vr-body">
        <div class="vr-title">${esc(it.title || '(无标题)')}</div>
        <div class="vr-meta">${esc(it.meta || '')}</div>
      </div>
      <div class="vr-act"><span class="tag">${esc(SCOPE_NAMES[it.scope] || it.scope)}</span></div>
    </div>`;
  }
  if (items.length > 40) {
    h += `<div style="padding:8px 12px" class="fs12 muted">还有 ${items.length - 40} 条未显示</div>`;
  }
  h += `</div>`;
  return h;
}

function subFor(v) {
  const s = S.summary || {};
  if (v === 'dash') return `月收入 ${money(s.income?.total)} · 月支出 ${money(s.expense?.total)} · 总资产 ${money(s.total_assets)}`;
  if (v === 'budget') return `${S.budget?.rule_name || ''} · 储蓄目标 ${money(S.budget?.saving_target)}`;
  if (v === 'asset') return `总资产 ${money(S.assets?.total)} · 浮动盈亏 ${money(S.assets?.pnl)}`;
  if (v === 'alloc') return `预期年化 ${pct(S.alloc?.expected_return)} · 目标 ${pct(S.alloc?.target_return)}`;
  if (v === 'save') return `本月可沉淀 ${money(S.savings?.net_saved)}`;
  if (v === 'member') return `${(s.members || []).length} 位成员 · 月自由额度 ${money(s.free_allocated)}`;
  if (v === 'goal') return `${(S.goals?.items || []).length} 个目标`;
  return '';
}

/* ================================================================
   ★ 2026-12-02 新增：收支记账
   --------------------------------------------------------------
   用户原话：「家庭理财的我甚至找不到哪儿里录入收入情况，太差了！」

   根因：后端 /api/income（GET/POST/DELETE）一直存在，
        数据库里也已有 6 条收入记录，但
        · 前端从来没调用过 /api/income（只调了 /api/expense）
        · 导航里没有「收支」入口
        → 收入功能整个是「只有后端没有前端」，用户当然找不到。
   ================================================================ */

const INCOME_SOURCES = ['工资', '奖金', '副业', '理财收益', '分红', '其他'];
const EXPENSE_CATS = ['餐饮', '交通', '居住', '教育', '医疗', '娱乐', '人情', '其他'];

function thisMonthStr() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
}

function ledgerMonth() {
  if (!S.ledgerMonth) {
    /* ★ 2026-12-02：默认落在**有数据的最近月份**，而不是当前月。
       否则用户第一次点进来看到的是空表（数据都在往月），
       会以为「这个功能没数据 / 坏了」。
       当前月没有数据时用当前月。 */
    const months = [...new Set((S.income || []).map(x => x.month).filter(Boolean))].sort().reverse();
    S.ledgerMonth = months.length ? months[0] : thisMonthStr();
  }
  return S.ledgerMonth;
}

/** 把月份往后/往前挪一个月 */
function shiftMonth(m, delta) {
  const [y, mo] = m.split('-').map(Number);
  const d = new Date(y, mo - 1 + delta, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
}

function monthLabel(m) {
  const [y, mo] = m.split('-').map(Number);
  return `${y} 年 ${mo} 月`;
}

function memberName(id) {
  const ms = (S.summary && S.summary.members) || S.members || [];
  const mm = ms.find(x => String(x.id) === String(id));
  return mm ? (mm.name || mm.title || '成员') : '';
}

function renderLedger() {
  const m = ledgerMonth();
  const inc = (S.income || []).filter(x => x.month === m);
  const exp = (S.expense || []).filter(x => x.month === m);
  const incTotal = inc.reduce((a, b) => a + Number(b.amount || 0), 0);
  const expTotal = exp.reduce((a, b) => a + Number(b.amount || 0), 0);
  const stable = inc.filter(x => x.is_stable).reduce((a, b) => a + Number(b.amount || 0), 0);

  let out = '';

  /* ---- 月份切换条 ---- */
  out += `<div class="section" style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
    <span class="section-title">▤ ${monthLabel(m)} 收支</span>
    <span class="section-desc">收入 ${money(incTotal)} · 支出 ${money(expTotal)} · 结余 ${money(incTotal - expTotal)}</span>
    <div class="section-action" style="display:flex;gap:6px;margin-left:auto">
      <button class="btn sm" data-act="led-prev">‹ 上月</button>
      <button class="btn sm" data-act="led-today">本月</button>
      <button class="btn sm" data-act="led-next">下月 ›</button>
    </div>
  </div>`;

  /* ---- 收支概览 + 清晰的录入入口 ----
     ★ 2026-12-03：原来三个 KPI 卡**同时是数据展示和录入按钮**，
       职责混在一起（「快速记一笔」还跟「记一笔收入/支出」重复），
       用户反馈「逻辑不好」。
       → KPI 卡只管展示；录入统一成**两个明确的按钮**放在上面。 */
  out += `<div class="kpi-grid mb12">
    <div class="kpi gold">
      <div class="kpi-label">月收入</div>
      <div class="kpi-value">${money(incTotal)}<span class="unit">元</span></div>
      <div class="kpi-sub">稳定 ${money(stable)} · 浮动 ${money(incTotal - stable)}</div>
    </div>
    <div class="kpi">
      <div class="kpi-label">月支出</div>
      <div class="kpi-value">${money(expTotal)}<span class="unit">元</span></div>
      <div class="kpi-sub">${exp.length} 笔记录</div>
    </div>
  </div>

  <div class="fin-entry-bar mb12">
    <button class="btn primary" data-act="led-add-income">＋ 记一笔收入</button>
    <button class="btn" data-act="led-add-expense">－ 记一笔支出</button>
    <span class="fin-entry-hint">只填金额和分类就行，其余自动带出</span>
  </div>`;

  /* ---- 收入明细 ---- */
  out += `<div class="section"><span class="section-title">↑ 收入明细</span>
    <span class="section-desc">${inc.length} 笔 · 合计 ${money(incTotal)} 元</span>
    <div class="section-action"><button class="btn sm primary" data-act="led-add-income">＋ 录入收入</button></div>`;
  if (!inc.length) {
    out += `<div class="empty">这个月还没有收入记录<br>点右上角「录入收入」把工资、副业等填进来</div>`;
  } else {
    out += `<table class="tbl"><thead><tr>
      <th>来源</th><th>成员</th><th>类型</th><th class="r">金额</th><th>备注</th><th></th>
    </tr></thead><tbody>`;
    for (const it of inc) {
      out += `<tr>
        <td><b>${esc(it.source || '—')}</b></td>
        <td>${esc(memberName(it.member_id) || '—')}</td>
        <td>${it.is_stable ? '<span class="tag green">稳定</span>' : '<span class="tag orange">浮动</span>'}</td>
        <td class="r" style="color:var(--accent-text,#8A6420);font-weight:700">${money(it.amount)}</td>
        <td class="muted">${escE(it.note || '')}</td>
        <td><button class="btn sm" data-act="led-del-income" data-id="${it.id}" title="删除">删除</button></td>
      </tr>`;
    }
    out += `</tbody></table>`;
  }
  out += `</div>`;

  /* ---- 支出明细 ---- */
  out += `<div class="section"><span class="section-title">↓ 支出明细</span>
    <span class="section-desc">${exp.length} 笔 · 合计 ${money(expTotal)} 元</span>
    <div class="section-action"><button class="btn sm" data-act="led-add-expense">＋ 录入支出</button></div>`;
  if (!exp.length) {
    out += `<div class="empty">这个月还没有支出记录<br>记下来才能算准预算结余</div>`;
  } else {
    out += `<table class="tbl"><thead><tr>
      <th>分类</th><th>成员</th><th>项目</th><th class="r">金额</th><th>日期</th><th></th>
    </tr></thead><tbody>`;
    for (const it of exp) {
      out += `<tr>
        <td><span class="tag">${esc(it.category || '其他')}</span></td>
        <td>${esc(memberName(it.member_id) || '—')}</td>
        <td>${escE(it.item || it.note || '—')}</td>
        <td class="r" style="font-weight:700">${money(it.amount)}</td>
        <td class="muted">${esc(it.date || it.month || '')}</td>
        <td><button class="btn sm" data-act="led-del-expense" data-id="${it.id}" title="删除">删除</button></td>
      </tr>`;
    }
    out += `</tbody></table>`;
  }
  out += `</div>`;

  /* ---- 全部月份的收入历史（因为很多月份是空的，得让人看到历史） ---- */
  const all = (S.income || []).slice().sort((a, b) => (b.month || '').localeCompare(a.month || ''));
  const months = [...new Set(all.map(x => x.month).filter(Boolean))];
  if (months.length) {
    out += `<div class="section"><span class="section-title">${iconSvg('package', 15, '')} 历史收入</span>
      <span class="section-desc">按月汇总</span>`;
    out += `<table class="tbl"><thead><tr><th>月份</th><th class="r">收入</th><th class="r">笔数</th></tr></thead><tbody>`;
    for (const mm of months) {
      const rows = all.filter(x => x.month === mm);
      const tot = rows.reduce((a, b) => a + Number(b.amount || 0), 0);
      out += `<tr><td><button class="btn sm" data-act="led-goto" data-m="${esc(mm)}">${esc(mmLabel(mm))}</button></td>
        <td class="r" style="font-weight:700">${money(tot)}</td>
        <td class="r muted">${rows.length}</td></tr>`;
    }
    out += `</tbody></table></div>`;
  }

  return out;
}

function mmLabel(m) {
  const [y, mo] = m.split('-').map(Number);
  return `${y} 年 ${mo} 月`;
}

/* ---------------- 总览 ---------------- */
function renderDash() {
  const s = S.summary || {}, h = S.health || {}, b = S.budget || {}, p = S.perf || {};
  const hs = h.summary || {};

  let out = '';

  // 健康分
  out += `<div class="health" style="margin-bottom:14px">
    <div class="health-ring" style="--pct:${h.score || 0}">
      <span><div class="health-num">${h.score || 0}</div><div class="health-grade">${h.grade || ''}</div></span>
    </div>
    <div class="health-body">
      <div class="health-title">家庭财务健康度</div>
      <div class="health-desc">${(h.issues || []).length
        ? '有 ' + h.issues.length + ' 件事值得关注，最要紧的在下面。'
        : '各项指标正常，保持住。'}</div>
      <div class="flex gap9 mt12" style="flex-wrap:wrap">
        <span class="tag gold">年化 ${pct(p.annualized)}</span>
        <span class="tag ${p.on_track ? 'green' : 'orange'}">目标 ${pct(p.target)}</span>
        <span class="tag">现金 ${pct(hs.cash_pct)}</span>
        <span class="tag">${hs.member_count} 口人</span>
      </div>
    </div>
  </div>`;

  /* ★ 2026-12-02：总览页顶部的「记账入口」提示条。
     用户原话：「我甚至找不到哪儿里录入收入情况」——
     光有一个 KPI 卡片不够，得有一条明确的引导。 */
  {
    const nowM = thisMonthStr();
    const nowInc = (S.income || []).filter(x => x.month === nowM);
    const nowExp = (S.expense || []).filter(x => x.month === nowM);
    if (!nowInc.length) {
      out += `<div class="section" style="border-left:3px solid var(--accent-text,#8A6420);background:rgba(192,138,46,.06)">
        <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap">
          <div style="flex:1;min-width:240px">
            <div style="font-weight:700;margin-bottom:3px">${nowM} 还没记收入</div>
            <div class="muted" style="font-size:12.5px">记上工资、副业等，这个月的预算基数才算得准</div>
          </div>
          <button class="btn sm primary" data-act="led-add-income">＋ 录入收入</button>
          <button class="btn sm" data-act="led-goto-view">查看收支记账</button>
        </div>
      </div>`;
    } else if (!nowExp.length) {
      out += `<div class="section" style="border-left:3px solid var(--line-2)">
        <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap">
          <div style="flex:1;min-width:240px">
            <div style="font-weight:700;margin-bottom:3px">${nowM} 收入记了，支出还没记</div>
            <div class="muted" style="font-size:12.5px">补上支出才知道这个月真正结余多少</div>
          </div>
          <button class="btn sm" data-act="led-add-expense">＋ 录入支出</button>
        </div>
      </div>`;
    }
  }

  // KPI
  // ★ 2026-12-03：KPI 卡**只展示数据**，录入入口单独一行
  //   （原来「月收入」卡本身就是按钮，标题还写着「点这里录入」——
  //    展示和操作混在一起，用户反馈「逻辑不好」）
  out += `<div class="kpi-grid mb12">
    <div class="kpi gold">
      <div class="kpi-label">月收入</div>
      <div class="kpi-value">${money(s.income?.total)}<span class="unit">元</span></div>
      <div class="kpi-sub">稳定 ${money(s.income?.stable)} · 浮动 ${money(s.income?.variable)}</div>
    </div>
    <div class="kpi"><div class="kpi-label">月支出</div>
      <div class="kpi-value">${money(s.expense?.total)}<span class="unit">元</span></div>
      <div class="kpi-sub">${s.expense?.count || 0} 笔</div></div>
    <div class="kpi ${(s.net_saved || 0) >= 0 ? 'good' : 'bad'}"><div class="kpi-label">本月沉淀</div>
      <div class="kpi-value">${money(s.net_saved)}<span class="unit">元</span></div>
      <div class="kpi-sub">储蓄率 ${pct(s.saving_rate)} · 目标 ${b.saving_pct || 20}%</div></div>
    <div class="kpi gold"><div class="kpi-label">总资产</div>
      <div class="kpi-value">${money(s.total_assets)}<span class="unit">元</span></div>
      <div class="kpi-sub">浮动盈亏 ${money(S.assets?.pnl)}</div></div>
  </div>

  <div class="fin-entry-bar mb12">
    <button class="btn primary" data-act="led-add-income">＋ 记一笔收入</button>
    <button class="btn" data-act="led-add-expense">－ 记一笔支出</button>
    <span class="fin-entry-hint">只填金额和分类就行，其余自动带出</span>
  </div>`;

  // ★ 图表：月度收支 + 净资产曲线
  out += `<div class="section"><span class="section-title">${iconSvg('chart', 15, '')} 收支与净值</span>
    <span class="section-desc">每月进出与累计资产</span></div>`;
  out += `<div class="chart-split">
    <div class="chart-card">
      <div class="chart-head"><span class="chart-title">月度收支</span>
        <span class="chart-sub">柱=收支 · 线=净结余</span></div>
      <div class="chart md" id="chIncome"></div>
    </div>
    <div class="chart-card">
      <div class="chart-head"><span class="chart-title">净资产曲线</span>
        <span class="chart-sub">拍快照后累积</span></div>
      <div class="chart md" id="chNetWorth"></div>
    </div>
  </div>`;

  // 问题
  if ((h.issues || []).length) {
    out += `<div class="section"><span class="section-title">${iconSvg('warning', 15, '')} 该处理的事</span>
      <span class="section-desc">按紧急度排</span></div>`;
    for (const i of (h.issues || [])) {
      out += `<div class="issue ${i.level}">
        <div class="issue-icon">${emoSvg(i.icon, 16)}</div>
        <div class="issue-body">
          <div class="issue-title">${esc(i.title)}</div>
          <div class="issue-detail">${escE(i.detail)}</div>
          <div class="issue-fix">→ ${escE(i.fix)}</div>
        </div>
      </div>`;
    }
  }

  // AI 诊断
  out += `<div class="section"><span class="section-title">${iconSvg('chat', 15, '')} AI 财务诊断</span>
    <span class="section-desc">结合真实数据</span></div>
    <div class="card">
      <button class="btn primary sm" data-act="diagnose">生成诊断</button>
      <div id="diagBox"></div>
    </div>`;

  return out;
}

/* ---------------- 预算 ---------------- */
function renderBudget() {
  const b = S.budget || {};
  const s = S.summary || {};

  let out = `<div class="section"><span class="section-title">▤ 分类预算</span>
    <span class="section-desc">基数 ${money(b.base_income)} 元 · 储蓄 ${b.saving_pct}%</span>
    <div class="section-action">
      <select class="select" id="ruleSel" style="padding:5px 9px">
        ${((S.meta || {}).budget_rules || []).map(r =>
          `<option value="${r.key}" ${r.key === S.rule ? 'selected' : ''}>${r.name}</option>`).join('')}
      </select>
      <button class="btn sm" data-act="apply-budget">写入预算</button>
    </div>
  </div>`;

  // 概览条
  out += `<div class="kpi-grid mb12">
    <div class="kpi"><div class="kpi-label">预算总额</div>
      <div class="kpi-value">${money(b.budget_total)}<span class="unit">元</span></div>
      <div class="kpi-sub">${b.rows?.length || 0} 个分类</div></div>
    <div class="kpi"><div class="kpi-label">实际支出</div>
      <div class="kpi-value">${money(b.actual_total)}<span class="unit">元</span></div>
      <div class="kpi-sub">含自由额度共 ${money(b.actual_plus_free)}</div></div>
    <div class="kpi ${(b.remain || 0) >= 0 ? 'good' : 'bad'}"><div class="kpi-label">本月结余</div>
      <div class="kpi-value">${money(b.remain)}<span class="unit">元</span></div>
      <div class="kpi-sub">储蓄目标 ${money(b.saving_target)}</div></div>
  </div>`;

  // ★ 图表：预算执行横向条形图
  out += `<div class="section"><span class="section-title">${iconSvg('chartbar', 15, '')} 预算执行</span>
    <span class="section-desc">预算 vs 实际，超支标红</span></div>`;
  out += `<div class="chart-card">
    <div class="chart-head"><span class="chart-title">分类预算执行</span>
      <span class="chart-sub">悬停看明细</span></div>
    <div class="chart" id="chBudget"></div>
  </div>`;

  // 成员自由额度
  if ((b.members_free || []).length) {
    out += `<div class="section"><span class="section-title">${iconSvg('users', 15, '')} 成员自由额度</span>
      <span class="section-desc">承诺了就不能动</span></div><div class="card">`;
    for (const m of b.members_free) {
      out += `<div class="row" style="display:flex;align-items:center;gap:10px;padding:8px 0;border-bottom:1px solid var(--line)">
        <div style="flex:1"><b>${esc(m.name)}</b> <span class="muted fs11">${esc(m.relation)}</span></div>
        <div class="mono" style="color:var(--accent-text);font-weight:600">${money(m.monthly_free)} 元/月</div>
        <div class="fs11 muted">储蓄率 ${pct((m.savings_ratio || 0) * 100)}</div>
      </div>`;
    }
    out += `</div>`;
  }

  // 分类明细
  out += `<div class="section"><span class="section-title">${iconSvg('clipboard', 15, '')} 分类明细</span></div><div class="bud-list">`;
  for (const r of (b.rows || [])) {
    const used = Math.min(r.used_pct || 0, 100);
    const cls = r.used_pct > 100 ? 'over' : (r.used_pct > 85 ? 'warn' : '');
    out += `<div class="bud ${r.over > 0 ? 'over' : ''}">
      <div class="bud-icon">${emoSvg(r.icon, 16)}</div>
      <div class="bud-main">
        <div class="bud-top">
          <span class="bud-name">${esc(r.category)}</span>
          <span class="tag ${r.kind === 'necessary' ? 'blue' : r.kind === 'fixed' ? '' : 'orange'}">
            ${r.kind === 'necessary' ? '必要' : r.kind === 'fixed' ? '固定' : '可选'}</span>
          <span class="tag ${r.status === '超支' ? 'red' : r.status === '紧张' ? 'orange' : 'green'}">${r.status}</span>
        </div>
        <div class="bud-bar v5-bar"><div class="bud-fill v5-bar-fill ${cls}" style="width:${used}%"></div></div>
        <div class="bud-meta"><span>${escE(r.desc)}</span></div>
      </div>
      <div class="bud-num">
        <div class="bud-amt">${money(r.actual)}</div>
        <div class="bud-cmp">预算 ${money(r.budget)}${r.over > 0 ? ' · 超 ' + money(r.over) : ''}</div>
      </div>
      <button class="btn sm" data-act="add-expense" data-cat="${esc(r.category)}">＋</button>
    </div>`;
  }
  out += `</div>`;

  // 支出流水
  const items = s.expense?.items || [];
  out += `<div class="section"><span class="section-title">${iconSvg('notebook', 15, '')} 本月流水</span>
    <span class="section-desc">${items.length} 笔</span>
    <div class="section-action"><button class="btn sm" data-act="add-expense">＋ 记一笔</button></div>
    </div><div class="card">`;
  if (!items.length) {
    out += `<div class="empty">本月还没有支出记录</div>`;
  } else {
    out += `<table class="tbl"><thead><tr>
      <th>分类</th><th>项目</th><th>成员</th><th>固定</th><th class="num">金额</th><th></th>
      </tr></thead><tbody>`;
    for (const e of items.slice(0, 30)) {
      out += `<tr>
        <td><span class="tag">${esc(e.category)}</span></td>
        <td>${esc(e.item || '—')}</td>
        <td class="muted fs11">${esc(e.member_id ? memberName(e.member_id) : '—')}</td>
        <td>${e.is_fixed ? '<span class="tag orange">固定</span>' : ''}</td>
        <td class="num">${money(e.amount)}</td>
        <td><button class="btn sm danger" data-act="del-expense" data-id="${e.id}">删</button></td>
      </tr>`;
    }
    out += `</tbody></table>`;
  }
  out += `</div>`;

  return out;
}

function memberName(mid) {
  const m = (S.summary?.members || []).find(x => String(x.id) === String(mid));
  return m ? m.name : '';
}

/* ---------------- 资产池 ---------------- */
function renderAsset() {
  const a = S.assets || {};
  const order = (S.meta?.asset_order) || [];
  const cats = (S.meta?.asset_classes) || [];

  let out = `<div class="section"><span class="section-title">${iconSvg('piechart', 15, '')} 资产分布</span>
    <span class="section-desc">六大类</span>
    <div class="section-action">
      <button class="btn sm" data-act="import-trading">从炒股策略同步</button>
      <button class="btn sm primary" data-act="add-asset">＋ 加资产</button>
    </div>
  </div>`;

  // 甜甜圈
  const total = a.total || 0;
  const byCat = a.by_category || {};
  let grad = '';
  let acc = 0;
  for (const c of order) {
    const amt = byCat[c] || 0;
    if (amt <= 0 || total <= 0) continue;
    const p = (amt / total * 100);
    const meta = cats.find(x => x.category === c) || {};
    grad += `${meta.color || '#888'} ${acc.toFixed(2)}% ${(acc + p).toFixed(2)}%, `;
    acc += p;
  }
  out += `<div class="card"><div class="donut-wrap">
    <div class="donut" style="background:conic-gradient(${grad || '#2a3a33 0% 100%'})">
      <div class="donut-center">
        <div class="donut-total">${money(total)}</div>
        <div class="donut-label">总资产（元）</div>
      </div>
    </div>
    <div class="legend">`;
  for (const c of order) {
    const amt = byCat[c] || 0;
    const meta = cats.find(x => x.category === c) || {};
    const p = total > 0 ? (amt / total * 100) : 0;
    out += `<div class="legend-i">
      <div class="legend-dot" style="background:${meta.color || '#888'}"></div>
      <span class="legend-name">${emoSvg(meta.icon || '', 13)} ${esc(c)}</span>
      <span class="legend-val">${money(amt)}</span>
      <span class="muted fs11" style="width:52px;text-align:right">${p.toFixed(1)}%</span>
    </div>`;
  }
  out += `</div></div></div>`;

  // ★ 图表：真实配比环形图（ECharts）
  out += `<div class="section"><span class="section-title">${iconSvg('piecircle', 15, '')} 资产配置环形图</span>
    <span class="section-desc">六大类真实占比</span></div>`;
  out += `<div class="chart-card">
    <div class="chart-head"><span class="chart-title">当前资产分布</span>
      <span class="chart-sub">悬停看金额</span>
      <span class="chart-note">${money(total)} 元</span></div>
    <div class="chart chart-legend-col md" id="chAllocDonut"></div>
  </div>`;

  // ★ 图表：逐项资产走势（迷你柱）
  out += `<div class="section"><span class="section-title">${iconSvg('chart', 15, '')} 逐项金额对比</span>
    <span class="section-desc">六大类横向对比</span></div>`;
  out += `<div class="chart-card">
    <div class="chart-head"><span class="chart-title">各类资产金额</span>
      <span class="chart-sub">单位：元</span></div>
    <div class="chart md" id="chAllocBars"></div>
  </div>`;

  // 明细
  out += `<div class="section"><span class="section-title">${iconSvg('package', 15, '')} 资产明细</span></div><div class="card">`;
  if (!(a.items || []).length) {
    out += `<div class="empty">还没有资产记录。<br>
      <span class="fs12">填入金额后，配置页才能算出目标配比和再平衡建议。</span></div>`;
  } else {
    out += `<table class="tbl"><thead><tr>
      <th>类别</th><th>标的</th><th>来源</th><th class="num">金额</th><th class="num">成本</th><th class="num">盈亏</th><th></th>
      </tr></thead><tbody>`;
    for (const it of a.items) {
      const amt = it.amount * (it.fx_rate || 1);
      const pnl = amt - (it.cost_basis || 0);
      out += `<tr>
        <td><span class="tag">${esc(it.category)}</span></td>
        <td>${esc(it.name)}</td>
        <td class="muted fs11">${esc(it.source === 'trading' ? '炒股策略' : '手工')}</td>
        <td class="num">${money(amt)}</td>
        <td class="num muted">${money(it.cost_basis)}</td>
        <td class="num" style="color:${pnl >= 0 ? 'var(--green)' : 'var(--danger)'}">${pnl >= 0 ? '+' : ''}${money(pnl)}</td>
        <td><button class="btn sm" data-act="edit-asset" data-id="${it.id}">改</button>
          <button class="btn sm danger" data-act="del-asset" data-id="${it.id}">删</button></td>
      </tr>`;
    }
    out += `</tbody></table>`;
  }
  out += `</div>`;

  // 六大类说明
  out += `<div class="section"><span class="section-title">${iconSvg('book', 15, '')} 六大类说明</span>
    <span class="section-desc">预期年化 / 波动 / 流动性</span></div><div class="card">`;
  for (const c of cats) {
    out += `<div style="display:flex;gap:11px;padding:9px 0;border-bottom:1px solid var(--line)">
      <div style="font-size:19px;flex:0 0 26px;text-align:center">${emoSvg(c.icon, 19)}</div>
      <div style="flex:1;min-width:0">
        <div style="font-size:12.5px;font-weight:600">${esc(c.label)}
          <span class="tag" style="color:${c.text_color || c.color}">预期年化 ${c.exp_return}%</span>
          <span class="tag">波动 ${c.volatility}%</span></div>
        <div class="fs11 muted" style="margin-top:3px">${escE(c.desc)}</div>
        <div class="fs11 muted" style="margin-top:2px">建议区间 ${c.min_pct}% ~ ${c.max_pct}%</div>
      </div>
    </div>`;
  }
  out += `</div>`;

  return out;
}

/* ---------------- 资产配置 ---------------- */
function renderAlloc() {
  const a = S.alloc || {};

  let out = `<div class="section"><span class="section-title">${iconSvg('piecircle', 15, '')} 目标配置</span>
    <span class="section-desc">按目标年化 ${pct(a.target_return)} 反推</span>
    <div class="section-action">
      <select class="select" id="profileSel" style="padding:5px 9px">
        ${((S.meta?.risk_profiles) || []).map(p =>
          `<option value="${p.key}" ${p.key === S.profile ? 'selected' : ''}>${p.label}</option>`).join('')}
      </select>
      <button class="btn sm" data-act="apply-alloc">保存方案</button>
    </div>
  </div>`;

  // 结论条
  out += `<div class="health mb12" style="${a.achievable ? '' : 'background:linear-gradient(135deg,rgba(232,177,92,.12),rgba(229,122,106,.05));border-color:rgba(232,177,92,.3)'}">
    <div class="health-ring" style="--pct:${Math.min(a.expected_return * 12, 100)};
      background:conic-gradient(${a.achievable ? 'var(--green)' : 'var(--warn)'} calc(var(--pct) * 1%), rgba(255,255,255,.07) 0)">
      <span><div class="health-num" style="color:${a.achievable ? 'var(--green)' : 'var(--warn)'}">${a.expected_return}%</div>
      <div class="health-grade">预期年化</div></span>
    </div>
    <div class="health-body">
      <div class="health-title">${a.achievable ? iconSvg('checkcircle', 13) + ' 目标可达' : iconSvg('warning', 13) + ' 目标有难度'}</div>
      <div class="health-desc">${escE(a.verdict || '')}</div>
      <div class="flex gap9 mt12" style="flex-wrap:wrap">
        <span class="tag">${escE(a.profile_label || '')}</span>
        <span class="tag">预期波动 ${pct(a.expected_volatility)}</span>
        <span class="tag">管理资产 ${money(a.total)}</span>
      </div>
    </div>
  </div>`;

  // ★ 图表：偏离度雷达
  out += `<div class="section"><span class="section-title">${iconSvg('target', 15, '')} 再平衡偏离度</span>
    <span class="section-desc">当前 vs 目标，六维对比</span></div>`;
  out += `<div class="chart-card">
    <div class="chart-head"><span class="chart-title">配置偏离雷达</span>
      <span class="chart-sub">实线 = 当前 · 虚线 = 目标</span>
      <span class="chart-note">偏离越大越该动</span></div>
    <div class="chart-split">
      <div class="chart lg chart-square" id="chDriftRadar"></div>
      <div class="chart-drift-list" id="chDriftList"></div>
    </div>
  </div>`;

  // ★ 交互深化：拖拽调配 + 实时收益预览 + 一键再平衡
  out += `<div class="section"><span class="section-title">${iconSvg('handdrag', 15, '')} 拖拽调配</span>
    <span class="section-desc">把金额拖到另一类，实时看收益变化</span>
    <div class="section-action">
      <button class="btn sm" data-act="alloc-reset">重置</button>
      <button class="btn sm primary" data-act="alloc-rebalance">一键再平衡</button>
    </div></div>`;
  out += `<div class="chart-card">
    <div class="chart-head"><span class="chart-title">资产池</span>
      <span class="chart-sub">拖动卡片把金额调给别的类别</span>
      <span class="chart-note" id="allocTotalLbl">${money(a.total || 0)} 元</span></div>
    <div class="alloc-pool" id="allocPool">`;
  for (const r of (a.rows || [])) {
    out += `<div class="alloc-chip" draggable="true" data-cat="${esc(r.category)}"
                 data-cur="${r.current_pct || 0}" data-tgt="${r.target_pct || 0}"
                 data-amt="${r.current_amount || 0}" data-exp="${r.exp_return || 0}"
                 data-vol="${r.volatility || 0}">
      <div class="ac-name"><span>${emoSvg(r.icon || '', 14)}</span> ${esc(r.label)}
        <span class="tag ${r.action === '增持' ? 'green' : r.action === '减持' ? 'red' : ''}">${r.action || ''}</span></div>
      <div class="ac-amt">${money(r.current_amount)}</div>
      <div class="ac-pct">当前 ${(r.current_pct || 0).toFixed(1)}% · 目标 ${(r.target_pct || 0).toFixed(1)}%</div>
    </div>`;
  }
  out += `</div>
    <div class="preview-bar" id="allocPreview">
      <div class="pb-row"><span class="pb-label">拖到任一类别查看预览</span></div>
    </div></div>`;

  // 分类配比条
  out += `<div class="alloc-list">`;
  for (const r of (a.rows || [])) {
    const cur = r.current_pct || 0;
    const tgt = r.target_pct || 0;
    const maxScale = Math.max(cur, tgt, 10) * 1.15;
    const curW = (cur / maxScale * 100);
    const tgtL = (tgt / maxScale * 100);
    const actTag = r.action === '增持' ? 'green' : r.action === '减持' ? 'red' : '';
    out += `<div class="alloc">
      <div class="alloc-top">
        <span class="alloc-icon">${emoSvg(r.icon, 16)}</span>
        <span class="alloc-name">${esc(r.label)}</span>
        <span class="tag ${actTag}">${r.action}</span>
        ${Math.abs(r.drift) > 3 ? `<span class="tag ${r.drift > 0 ? 'orange' : 'blue'}">偏离 ${r.drift > 0 ? '+' : ''}${r.drift}%</span>` : ''}
        <span class="alloc-pct">${tgt}%</span>
      </div>
      <div class="alloc-bar v5-bar">
        <div class="alloc-cur" style="width:${curW}%;background:${r.color}"></div>
        <div class="alloc-tgt" style="left:${tgtL}%"></div>
      </div>
      <div class="alloc-meta fs11 muted">
        <span>当前 ${cur}% · ${money(r.current_amount)} 元</span>
        <span>目标 ${money(r.target_amount)} 元</span>
        <span>预期年化 ${r.exp_return}% · 波动 ${r.volatility}%</span>
        ${Math.abs(r.gap_amount) > 100 ? `<span style="color:var(--accent-text)">${r.gap_amount > 0 ? '需补' : '可减'} ${money(Math.abs(r.gap_amount))} 元</span>` : ''}
      </div>
      <div class="alloc-reason">${escE(r.reason)}</div>
    </div>`;
  }
  out += `</div>`;

  // AI 配置建议
  out += `<div class="section"><span class="section-title">${iconSvg('chat', 15, '')} AI 配置建议</span></div>
    <div class="card">
      <button class="btn primary sm" data-act="alloc-advice">让 AI 说说这套配比行不行</button>
      <div id="allocAiBox"></div>
    </div>`;

  return out;
}

/* ---------------- 沉淀计划 ---------------- */
function renderSave() {
  const s = S.savings || {};
  let out = `<div class="section"><span class="section-title">${iconSvg('swap', 15, '')} 本月沉淀</span>
    <span class="section-desc">收入 - 支出 = 能拿去投资的钱</span></div>`;

  out += `<div class="kpi-grid mb12">
    <div class="kpi ${(s.net_saved || 0) >= 0 ? 'good' : 'bad'}"><div class="kpi-label">可沉淀</div>
      <div class="kpi-value">${money(s.net_saved)}<span class="unit">元</span></div>
      <div class="kpi-sub">储蓄率 ${pct(s.saving_rate)}</div></div>
    <div class="kpi"><div class="kpi-label">储蓄目标</div>
      <div class="kpi-value">${money(s.saving_target)}<span class="unit">元</span></div>
      <div class="kpi-sub">${s.on_target ? iconSvg('checkcircle', 12) + ' 已达标' : '还差 ' + money(Math.max((s.saving_target || 0) - (s.net_saved || 0), 0))}</div></div>
    <div class="kpi gold"><div class="kpi-label">总资产</div>
      <div class="kpi-value">${money(s.total_assets)}<span class="unit">元</span></div>
      <div class="kpi-sub">按目标配比分配</div></div>
  </div>`;

  out += `<div class="section"><span class="section-title">${iconSvg('package', 15, '')} 沉淀怎么分</span>
    <span class="section-desc">按目标配比</span></div><div class="card">`;
  for (const p of (s.plan || [])) {
    out += `<div style="display:flex;gap:11px;align-items:center;padding:9px 0;border-bottom:1px solid var(--line)">
      <div style="font-size:18px;flex:0 0 24px;text-align:center">${emoSvg(p.icon, 18)}</div>
      <div style="flex:1;min-width:0">
        <div style="font-size:12.5px;font-weight:600">${esc(p.label)}
          <span class="tag ${p.action === '增持' ? 'green' : p.action === '减持' ? 'red' : ''}">${p.action}</span></div>
        <div class="fs11 muted" style="margin-top:2px">${escE(p.reason)}</div>
      </div>
      <div class="mono" style="font-weight:600;color:var(--accent-text)">${money(p.share)}</div>
    </div>`;
  }
  out += `</div>`;

  // ★ 图表：沉淀阶梯（当前占比 vs 待补金额）
  out += `<div class="section"><span class="section-title">${iconSvg('ladder', 15, '')} 沉淀阶梯</span>
    <span class="section-desc">离目标还差多少</span></div>`;
  out += `<div class="chart-card">
    <div class="chart-head"><span class="chart-title">目标 vs 当前</span>
      <span class="chart-sub">柱 = 当前占比 · 线 = 待补金额</span></div>
    <div class="chart md" id="chSaveLadder"></div>
  </div>`;

  out += `<div class="section"><span class="section-title">${iconSvg('chart', 15, '')} 收益记录</span>
    <span class="section-desc">年化怎么算出来的</span>
    <div class="section-action"><button class="btn sm" data-act="snapshot">拍快照</button></div>
    </div><div class="card">`;
  const months = (S.perf?.months || []);
  if (!months.length) {
    out += `<div class="empty">还没有收益记录。<br>
      <span class="fs12">资产池有数据后点「拍快照」，系统按月记净值并算年化。</span></div>`;
  } else {
    out += `<div class="kpi-grid mb12">
      <div class="kpi ${S.perf.on_track ? 'good' : 'warn'}"><div class="kpi-label">年化收益</div>
        <div class="kpi-value">${pct(S.perf.annualized)}</div>
        <div class="kpi-sub">目标 ${pct(S.perf.target)} · 基准 ${pct(S.perf.benchmark)}</div></div>
      <div class="kpi"><div class="kpi-label">累计收益</div>
        <div class="kpi-value">${pct(S.perf.cumulative)}</div>
        <div class="kpi-sub">${months.length} 个月样本</div></div>
    </div>`;
    out += `<table class="tbl"><thead><tr>
      <th>月份</th><th class="num">总资产</th><th class="num">当月投入</th><th class="num">盈亏</th><th class="num">月收益</th>
      </tr></thead><tbody>`;
    for (const m of months.slice().reverse()) {
      out += `<tr><td class="mono">${esc(m.month)}</td>
        <td class="num">${money(m.total_value)}</td>
        <td class="num muted">${money(m.invested)}</td>
        <td class="num" style="color:${m.pnl >= 0 ? 'var(--green)' : 'var(--danger)'}">${m.pnl >= 0 ? '+' : ''}${money(m.pnl)}</td>
        <td class="num" style="color:${m.return_pct >= 0 ? 'var(--green)' : 'var(--danger)'}">${pct(m.return_pct)}</td>
      </tr>`;
    }
    out += `</tbody></table>`;
    out += `<div class="fs11 muted mt12">${escE(S.perf.verdict || '')}</div>`;
  }
  out += `</div>`;

  return out;
}

/* ---------------- 成员 ---------------- */
function renderMember() {
  const members = (S.summary?.members || []);
  let out = `<div class="section"><span class="section-title">${iconSvg('users', 15, '')} 家庭成员</span>
    <span class="section-desc">每人可自由支配的钱</span>
    <div class="section-action"><button class="btn sm primary" data-act="add-member">＋ 新增</button></div>
  </div>`;

  out += `<div class="mem-grid">`;
  for (const m of members) {
    out += `<div class="mem">
      <div class="mem-top">
        <div class="mem-av">${esc(String(m.name || '?').slice(0, 1))}</div>
        <div style="flex:1;min-width:0">
          <div class="mem-name">${esc(m.name)}
            ${m.is_primary ? '<span class="tag gold">主账户</span>' : ''}</div>
          <div class="mem-rel">${esc(m.relation || '')}${m.birthday ? ' · ' + esc(m.birthday) : ''}</div>
        </div>
        <button class="btn sm" data-act="edit-member" data-id="${m.id}">改</button>
      </div>
      <div class="mem-free">
        <span class="mem-free-n">${money(m.monthly_free)}</span>
        <span class="fs11 muted">元/月 可自由支配</span>
      </div>
      <div class="fs11 muted" style="margin-top:6px">储蓄倾向 ${pct((m.savings_ratio || 0) * 100)}</div>
      ${m.note ? `<div class="mem-note">${escE(m.note)}</div>` : ''}
      ${m.phone ? `<div class="fs11 muted" style="margin-top:4px">${iconSvg('phonebook', 12, '')} ${esc(m.phone)}</div>` : ''}
    </div>`;
  }
  out += `</div>`;

  const free = (S.summary?.free_allocated) || 0;
  const inc = (S.summary?.income?.total) || 0;
  out += `<div class="section"><span class="section-title">${iconSvg('ruler', 15, '')} 额度分配</span></div><div class="card">
    <div class="row" style="display:flex;gap:10px;padding:8px 0"><div style="flex:1">家庭月收入</div>
      <div class="mono">${money(inc)} 元</div></div>
    <div class="row" style="display:flex;gap:10px;padding:8px 0"><div style="flex:1">成员自由额度合计</div>
      <div class="mono" style="color:var(--accent-text)">${money(free)} 元</div></div>
    <div class="row" style="display:flex;gap:10px;padding:8px 0"><div style="flex:1">占比</div>
      <div class="mono">${inc > 0 ? pct(free / inc * 100) : '—'}</div></div>
    <div class="fs11 muted mt12">自由额度是**承诺** —— 先从收入里切走，剩下才是家庭共同开支的预算基数。</div>
  </div>`;

  return out;
}

/* ---------------- 目标 ---------------- */
function renderGoal() {
  const items = (S.goals?.items || []);
  let out = `<div class="section"><span class="section-title">◎ 目标</span>
    <span class="section-desc">钱要为什么而攒</span>
    <div class="section-action"><button class="btn sm primary" data-act="add-goal">＋ 新增</button></div>
  </div>`;
  if (!items.length) {
    out += `<div class="card"><div class="empty">还没有目标</div></div>`;
    return out;
  }
  for (const g of items) {
    const p = g.target_amount > 0 ? (g.current_amount / g.target_amount * 100) : 0;
    const icons = { annual_return: '📈', savings: '🛟', purchase: '🏠', education: '🎓' };
    out += `<div class="goal">
      <div class="goal-icon">${emoSvg(icons[g.kind] || '◎', 16)}</div>
      <div class="goal-main">
        <div class="goal-name">${esc(g.name)}
          ${g.annual_rate ? `<span class="tag gold">年化目标 ${g.annual_rate}%</span>` : ''}
          ${g.target_date ? `<span class="tag">${esc(g.target_date)}</span>` : ''}</div>
        ${g.target_amount > 0 ? `<div class="goal-bar v5-bar"><div class="goal-fill v5-bar-fill" style="width:${Math.min(p, 100)}%"></div></div>` : ''}
        ${g.note ? `<div class="fs11 muted" style="margin-top:4px">${escE(g.note)}</div>` : ''}
      </div>
      <div class="goal-num">
        ${g.target_amount > 0 ? `<div>${money(g.current_amount)} / ${money(g.target_amount)}</div>
          <div class="muted fs11">${p.toFixed(1)}%</div>` : `<div class="muted fs11">进行中</div>`}
      </div>
      <button class="btn sm danger" data-act="del-goal" data-id="${g.id}">删</button>
    </div>`;
  }
  return out;
}

// ================================================================
// 交互
// ================================================================
function wireContent() {
  $$('#content [data-act]').forEach(el => {
    el.onclick = () => onAction(el.dataset.act, el);
  });
  const rs = $('#ruleSel');
  if (rs) rs.onchange = async (e) => {
    S.rule = e.target.value;
    S.budget = await api('/api/budget?rule=' + encodeURIComponent(S.rule));
    render();
  };
  const ps = $('#profileSel');
  if (ps) ps.onchange = async (e) => {
    S.profile = e.target.value;
    S.alloc = await api('/api/allocation?profile=' + S.profile);
    render();
  };
  mountFinCharts();
  wireAllocPool();
}

/* ================================================================
   ★ 一键再平衡：把每一类调到目标配比
   ================================================================ */
async function oneClickRebalance() {
  const alloc = S.alloc || {};
  const rows = alloc.rows || [];
  const total = Number(alloc.total || 0);
  const items = S.assets?.items || [];
  if (!rows.length || !total || !items.length) {
    toast('还没有资产数据，先在资产池里录入金额', 'err');
    return;
  }

  // 每一类要达到的金额（按目标配比）
  const targetAmt = {};
  for (const r of rows) targetAmt[r.category] = Number(r.target_amount || 0);

  // 按类别汇总当前金额
  const curAmt = {};
  for (const it of items) {
    const amt = (Number(it.amount || 0)) * (Number(it.fx_rate || 1) || 1);
    curAmt[it.category] = (curAmt[it.category] || 0) + amt;
  }

  const moves = [];
  for (const r of rows) {
    const diff = (targetAmt[r.category] || 0) - (curAmt[r.category] || 0);
    if (Math.abs(diff) < 1) continue;
    moves.push({ category: r.category, diff });
  }
  if (!moves.length) {
    toast('当前配置已经符合目标配比', 'ok');
    return;
  }

  // 确认（这是动真格的钱，要用户点头）
  const detail = moves.map(m =>
    `${m.category} ${m.diff > 0 ? '补' : '减'} ${money(Math.abs(m.diff))} 元`).join('\n');
  if (!confirm(`按目标配比再平衡？\n\n${detail}`)) return;

  toast('再平衡中…');
  try {
    // 补足：从超配的类别挪出；超出的部分先不动（避免卖出后没有来源）
    // 这里做的是「按目标补齐」，即把缺口补上、来源是现金/超配类。
    let done = 0;
    for (const m of moves) {
      if (m.diff <= 0) continue;             // 只需要补的
      const it = items.find(x => x.category === m.category);
      if (!it) continue;
      await api('/api/assets', {
        method: 'POST',
        body: { ...it, amount: (Number(it.amount || 0)) + m.diff / (Number(it.fx_rate || 1) || 1) },
      });
      done++;
    }
    if (!done) {
      toast('没有可自动补足的类别（超配部分需要手动卖出）', 'err');
      return;
    }
    toast(`已按目标配比补齐 ${done} 类`, 'ok');
    await load();
  } catch (e) {
    toast('再平衡失败：' + e.message, 'err');
  }
}

/* ================================================================
   图表挂载
   ================================================================ */
function mountFinCharts() {
  if (!window.V5Fin || !window.V5Chart) return;
  const a = S.assets || {};
  const alloc = S.alloc || {};
  const b = S.budget || {};
  const s = S.savings || {};
  const perf = S.perf || {};

  // 资产配置环形图
  const donut = $('#chAllocDonut');
  if (donut) {
    V5Fin.allocationDonut(donut, a.by_category || {}, a.total || 0, {
      order: (S.meta?.asset_order) || V5Fin.CAT_ORDER,
    });
  }

  // 六大类横向对比柱
  const bars = $('#chAllocBars');
  if (bars) {
    const order = (S.meta?.asset_order) || V5Fin.CAT_ORDER;
    const data = order.map(c => ({
      value: Number((a.by_category || {})[c] || 0),
      __colorIdx: V5Fin.CAT_IDX[c] != null ? V5Fin.CAT_IDX[c] : 0,
      name: c,
    }));
    V5Chart.init(bars, {
      // ★ 满框线：边距贴边 + containLabel（轴文字由 ECharts 自己让位）
      grid: { left: 4, right: 4, top: 4, bottom: 4, containLabel: true },
      tooltip: {
        trigger: 'axis',
        // ★ 去光晕：ECharts 默认 tooltip 面板带 shadowBlur:10 / rgba(0,0,0,.2)
        axisPointer: { type: 'shadow' },
        shadowBlur: 0,
        shadowColor: 'transparent',
        extraCssText: 'box-shadow:none;text-shadow:none;',
      },
      // ★ 去光晕：axisPointer 手柄默认带 shadowBlur:3 / #aaa
      axisPointer: {
        type: 'shadow',
        handle: { shadowBlur: 0, shadowColor: 'transparent' },
      },
      xAxis: {
        type: 'value',
        axisLabel: {
          color: 'var(--ui-text-2)', fontSize: 9.5,
          formatter: (v) => (v >= 10000 ? (v / 10000).toFixed(0) + '万' : v),
        },
      },
      yAxis: {
        type: 'category', data: order.slice().reverse(),
        axisLabel: { color: 'var(--ui-text-2)', fontSize: 10.5 },
      },
      series: [{
        type: 'bar', data: data.slice().reverse(),
        barMaxWidth: 15,
        itemStyle: { borderRadius: 0 },
        label: {
          show: true, position: 'right', fontSize: 9.5,
          color: 'var(--ui-text-2)',
          formatter: (p) => V5Fin.money(p.value),
        },
      }],
    });
  }

  // 偏离度雷达
  const radar = $('#chDriftRadar');
  if (radar) V5Fin.driftRadar(radar, alloc.rows || []);

  // 偏离明细（跟雷达并排）
  const dl = $('#chDriftList');
  if (dl) {
    const rows = (alloc.rows || []).slice()
      .sort((x, y) => Math.abs(y.drift || 0) - Math.abs(x.drift || 0));
    dl.innerHTML = rows.map(r => {
      const abs = Math.abs(r.drift || 0);
      const cls = r.drift > 0 ? 'over' : 'under';
      const tone = abs > 10 ? 'hot' : abs > 4 ? 'warm' : 'cool';
      return `<div class="dl-row ${tone}">
        <div class="dl-name">${emoSvg(r.icon || '', 13)} ${esc(r.label || r.category)}</div>
        <div class="dl-bar v5-bar">
          <span class="dl-tick" style="left:50%"></span>
          <span class="dl-fill ${cls}" style="width:${Math.min(abs, 50) / 100 * 100}%"></span>
        </div>
        <div class="dl-val ${cls}">${r.drift > 0 ? '+' : ''}${(r.drift || 0).toFixed(1)}%</div>
        <div class="dl-act">${esc(r.action || '')}</div>
      </div>`;
    }).join('');
  }

  // 预算执行条
  const bb = $('#chBudget');
  if (bb) V5Fin.budgetBars(bb, b.rows || []);

  // 沉淀阶梯
  const lad = $('#chSaveLadder');
  if (lad) V5Fin.savingsLadder(lad, s.plan || []);

  // 净资产曲线
  const nw = $('#chNetWorth');
  if (nw) {
    const months = perf.months || [];
    V5Fin.netWorthLine(nw, months.map(m => ({
      date: m.month || m.date || '', value: m.value != null ? m.value : (m.net_worth || 0),
    })), { empty: '拍一次快照就会留下净值曲线' });
  }

  // 月度收支柱
  const ib = $('#chIncome');
  if (ib) {
    const months = perf.months || [];
    V5Fin.incomeExpenseBars(ib, months.map(m => ({
      month: m.month || m.date || '',
      income: m.income != null ? m.income : 0,
      expense: m.expense != null ? m.expense : 0,
    })), { empty: '还没有月度收支记录' });
  }
}

/* ================================================================
   ★ 交互深化：资产池拖拽调配 + 实时收益预览
   ================================================================ */
function wireAllocPool() {
  const pool = $('#allocPool');
  if (!pool) return;

  const chips = $$('.alloc-chip', pool);
  let dragFrom = null;

  chips.forEach(chip => {
    chip.ondragstart = (e) => {
      dragFrom = chip;
      chip.classList.add('dragging');
      e.dataTransfer.effectAllowed = 'move';
      try { e.dataTransfer.setData('text/plain', chip.dataset.cat); } catch (err) {}
    };
    chip.ondragend = () => {
      chip.classList.remove('dragging');
      dragFrom = null;
      $$('#allocPool .alloc-chip').forEach(c => c.classList.remove('drop-target'));
    };
    chip.ondragover = (e) => {
      if (!dragFrom || dragFrom === chip) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = 'move';
      chip.classList.add('drop-target');
      showAllocPreview(dragFrom, chip);
    };
    chip.ondragleave = () => chip.classList.remove('drop-target');
    chip.ondrop = (e) => {
      e.preventDefault();
      chip.classList.remove('drop-target');
      if (!dragFrom || dragFrom === chip) return;
      applyRebalance(dragFrom, chip);
    };
  });
}

/** 实时预览：从 A 挪多少到 B，收益/波动怎么变 */
function showAllocPreview(from, to) {
  const box = $('#allocPreview');
  if (!box) return;
  const total = Number(S.alloc?.total || 0);
  if (!total) return;

  // 拖动金额 = 从源类别挪 5% 总资产（或该类别金额的 10%，取小）
  const moveAmt = Math.min(
    Number(from.dataset.amt || 0) * 0.1,
    total * 0.05,
  );
  const movePct = total ? (moveAmt / total * 100) : 0;

  const before = weightedReturn();
  const after = weightedReturn({
    [from.dataset.cat]: Number(from.dataset.cur || 0) - movePct,
    [to.dataset.cat]: Number(to.dataset.cur || 0) + movePct,
  });
  const beforeVol = weightedVol();
  const afterVol = weightedVol({
    [from.dataset.cat]: Number(from.dataset.cur || 0) - movePct,
    [to.dataset.cat]: Number(to.dataset.cur || 0) + movePct,
  });

  const dRet = after.ret - before.ret;
  const dVol = afterVol - beforeVol;
  const retCls = dRet >= 0 ? 'up' : 'down';
  const volCls = dVol <= 0 ? 'up' : 'down';

  box.innerHTML = `
    <div class="pb-row">
      <span class="pb-label">${esc(from.dataset.cat)} → ${esc(to.dataset.cat)}</span>
      <span class="pb-val">${money(moveAmt)} 元</span>
      <span class="pb-delta">（占总资产 ${movePct.toFixed(1)} 个百分点）</span>
    </div>
    <div class="pb-row">
      <span class="pb-label">预期年化</span>
      <span class="pb-val">${after.ret.toFixed(2)}%</span>
      <span class="pb-delta ${retCls}">${dRet >= 0 ? '▲' : '▼'} ${Math.abs(dRet).toFixed(2)} 个百分点</span>
      <span class="pb-label" style="margin-left:14px">波动</span>
      <span class="pb-val" style="font-size:13px">${afterVol.toFixed(2)}%</span>
      <span class="pb-delta ${volCls}">${dVol <= 0 ? '▼' : '▲'} ${Math.abs(dVol).toFixed(2)}</span>
    </div>
    <div class="pb-hint">松手即写入资产池 · 收益按六大类的预期年化加权</div>`;
}

/** 按当前配比算加权年化 / 波动 */
function weightedReturn(override) {
  const rows = S.alloc?.rows || [];
  let ret = 0, vol = 0, w = 0;
  for (const r of rows) {
    const pct = override && override[r.category] != null
      ? override[r.category] : Number(r.current_pct || 0);
    ret += pct * Number(r.exp_return || 0);
    vol += pct * Number(r.volatility || 0);
    w += pct;
  }
  return { ret: w ? ret / w : 0, vol: w ? vol / w : 0 };
}
function weightedVol(override) {
  return weightedReturn(override).vol;
}

/** 真正写入：把 from 的一部分金额挪到 to */
async function applyRebalance(from, to) {
  const total = Number(S.alloc?.total || 0);
  if (!total) { toast('还没有资产数据', 'err'); return; }
  const moveAmt = Math.min(Number(from.dataset.amt || 0) * 0.1, total * 0.05);
  if (moveAmt <= 0) { toast('这一类没有可调配的金额', 'err'); return; }

  // 找到对应的资产条目（同类别），改金额
  const items = S.assets?.items || [];
  const src = items.find(it => it.category === from.dataset.cat);
  const dst = items.find(it => it.category === to.dataset.cat);
  if (!src || !dst) { toast('这两类还没有资产条目', 'err'); return; }

  try {
    toast('调配中…');
    await api('/api/assets', {
      method: 'POST',
      body: { ...src, amount: Math.max(0, (src.amount || 0) - moveAmt) },
    });
    await api('/api/assets', {
      method: 'POST',
      body: { ...dst, amount: (dst.amount || 0) + moveAmt },
    });
    toast(`已把 ${money(moveAmt)} 元从${from.dataset.cat}挪到${to.dataset.cat}`, 'ok');
    await load();
  } catch (e) {
    toast('调配失败：' + e.message, 'err');
  }
}

async function onAction(act, el) {
  const id = el.dataset.id;
  switch (act) {
    /* ★ 2026-12-02 收支记账相关 */
    case 'led-add-income': openLedgerForm('income'); break;
    case 'led-add-expense': openLedgerForm('expense'); break;
    case 'led-add': openLedgerForm('both'); break;
    case 'led-prev': S.ledgerMonth = shiftMonth(ledgerMonth(), -1); render(); break;
    case 'led-next': S.ledgerMonth = shiftMonth(ledgerMonth(), 1); render(); break;
    case 'led-today': S.ledgerMonth = thisMonthStr(); render(); break;
    case 'led-goto': S.ledgerMonth = el.dataset.m || thisMonthStr(); render(); break;
    case 'led-goto-view': {
      S.view = 'ledger';
      $$('.nav-i').forEach(x => x.classList.remove('on'));
      const nb = $$('.nav-i').find(x => x.dataset.view === 'ledger');
      if (nb) nb.classList.add('on');
      render();
      break;
    }
    case 'led-del-income': {
      if (!confirm('删除这笔收入记录？')) break;
      await api('/api/income/' + id, { method: 'DELETE' });
      S.income = await api('/api/income');
      S.income = S.income.items || [];
      S.summary = await api('/api/summary');
      render();
      toast('已删除');
      break;
    }
    case 'led-del-expense': {
      if (!confirm('删除这笔支出记录？')) break;
      await api('/api/expense/' + id, { method: 'DELETE' });
      S.expense = await api('/api/expense');
      S.expense = S.expense.items || [];
      S.summary = await api('/api/summary');
      render();
      toast('已删除');
      break;
    }
    case 'diagnose': await genDiag(); break;
    case 'search-clear': {
      S.searchQ = '';
      S.searchResult = null;
      const si = $('#searchInput');
      if (si) si.value = '';
      const sc = $('#searchClear');
      if (sc) sc.hidden = true;
      render();
      break;
    }
    case 'alloc-advice': await genAllocAdvice(); break;
    case 'alloc-reset': {
      S.alloc = await api('/api/allocation?profile=' + S.profile);
      render();
      toast('已恢复系统建议的配比');
      break;
    }
    case 'alloc-rebalance': await oneClickRebalance(); break;
    case 'apply-budget': {
      el.disabled = true;
      try {
        const r = await api('/api/budget/apply', { method: 'POST', body: { rule: S.rule } });
        toast('已写入 ' + r.count + ' 条预算', 'ok');
      } catch (e) { toast('失败：' + e.message, 'err'); }
      el.disabled = false;
      break;
    }
    case 'apply-alloc': {
      el.disabled = true;
      try {
        await api('/api/allocation/apply', { method: 'POST', body: { profile: S.profile } });
        toast('方案已保存', 'ok');
      } catch (e) { toast('失败：' + e.message, 'err'); }
      el.disabled = false;
      break;
    }
    case 'import-trading': {
      el.disabled = true; el.textContent = '同步中…';
      try {
        const r = await api('/api/assets/import-trading', { method: 'POST' });
        toast(`已同步 ${r.count} 条持仓`, 'ok');
        await load();
      } catch (e) { toast('失败：' + e.message, 'err'); }
      el.disabled = false; el.textContent = '从炒股策略同步';
      break;
    }
    case 'snapshot': {
      el.disabled = true;
      try {
        await api('/api/snapshot', { method: 'POST', body: {} });
        toast('已记录本月快照', 'ok');
        await load();
      } catch (e) { toast('失败：' + e.message, 'err'); }
      el.disabled = false;
      break;
    }
    case 'add-expense': openExpense(el.dataset.cat || ''); break;
    case 'del-expense':
      await api('/api/expense/' + id, { method: 'DELETE' });
      await load(); break;
    case 'add-asset': openAsset(null); break;
    case 'edit-asset': {
      const a = (S.assets?.items || []).find(x => String(x.id) === String(id));
      openAsset(a); break;
    }
    case 'del-asset':
      await api('/api/assets/' + id, { method: 'DELETE' });
      await load(); break;
    case 'add-member': openMember(null); break;
    case 'edit-member': {
      const m = (S.summary?.members || []).find(x => String(x.id) === String(id));
      openMember(m); break;
    }
    case 'add-goal': openGoal(null); break;
    case 'del-goal':
      await api('/api/goals/' + id, { method: 'DELETE' });
      await load(); break;
  }
}

/* ---------------- AI ---------------- */
async function genDiag() {
  const box = $('#diagBox');
  box.innerHTML = `<div class="muted fs12 mt12">AI 正在读你的账…</div>`;
  try {
    const r = await api('/api/ai/diagnose', { method: 'POST', body: { rule: S.rule } });
    box.innerHTML = `<div class="ai-box">
      <div class="ai-who">${esc(r.provider || 'AI')}${r.model ? ' · ' + esc(r.model) : ''}</div>
      <div class="ai-text">${md2html(r.text)}</div>
    </div>`;
  } catch (e) {
    box.innerHTML = `<div class="muted fs12 mt12">生成失败：${escE(e.message)}</div>`;
  }
}

async function genAllocAdvice() {
  const box = $('#allocAiBox');
  box.innerHTML = `<div class="muted fs12 mt12">AI 正在看这套配比…</div>`;
  try {
    const r = await api('/api/ai/allocation', { method: 'POST', body: { profile: S.profile } });
    box.innerHTML = `<div class="ai-box">
      <div class="ai-who">${esc(r.provider || 'AI')}${r.model ? ' · ' + esc(r.model) : ''}</div>
      <div class="ai-text">${md2html(r.text)}</div>
    </div>`;
  } catch (e) {
    box.innerHTML = `<div class="muted fs12 mt12">生成失败：${escE(e.message)}</div>`;
  }
}

async function askAI() {
  const q = $('#askInput').value.trim();
  if (!q) return toast('先写个问题', 'err');
  openModal('AI 回答', `<div class="ai-box">
    <div class="ai-text" id="streamText"></div>
    <div class="v5ai-bar" id="streamBar"></div>
  </div>`, '');
  const textEl = $('#streamText');
  const barEl = $('#streamBar');
  const think = V5AI.thinking('正在结合你的财务数据思考…');
  textEl.appendChild(think);

  let handle = null;
  let acc = '';
  const stop = V5AI.stopButton(() => { if (handle) handle.abort(); });
  barEl.appendChild(stop);

  try {
    handle = await V5AI.stream(document.body, {
      url: '/api/ai/ask/stream',
      payload: { question: q },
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

/* ---------------- 弹层表单 ---------------- */
/* ================================================================
   ★ 2026-12-02 新增：收支录入表单
   kind: 'income' | 'expense' | 'both'
   ================================================================ */
/* ★ 2026-12-03：记住上次的选择（成员/性质/类型）—— 少做重复决定 */
const LG_PREF_KEY = 'fin.lastPrefs';
function _lgPrefs() {
  try {
    const v = JSON.parse(localStorage.getItem(LG_PREF_KEY) || '{}');
    return (v && typeof v === 'object') ? v : {};
  } catch (e) { return {}; }
}
function _lgSavePrefs(p) {
  try { localStorage.setItem(LG_PREF_KEY, JSON.stringify(p || {})); } catch (e) { /* ignore */ }
}

/* 记住上次选过的「来源/分类」→ 下次直接选中同一个 */
function _lgLastSource() {
  const p = _lgPrefs();
  return (p.src && INCOME_SOURCES.includes(p.src)) ? p.src : '工资';
}
function _lgLastCat() {
  const p = _lgPrefs();
  const cats = (S.meta && S.meta.budget_order) || EXPENSE_CATS;
  return (p.cat && cats.includes(p.cat)) ? p.cat : cats[0];
}

function openLedgerForm(kind) {
  const members = (S.summary && S.summary.members) || [];
  const cats = (S.meta && S.meta.budget_order) || EXPENSE_CATS;
  const m = ledgerMonth();
  const showInc = kind === 'income' || kind === 'both';
  const showExp = kind === 'expense' || kind === 'both';
  const pref = _lgPrefs();
  // ★ 默认成员：优先上次选的 → 家庭主成员 → 第一个
  const defMem = (pref.mem && members.some(x => String(x.id) === String(pref.mem)))
    ? pref.mem : ((members.find(x => x.is_primary) || members[0] || {}).id || '');

  let fields = '';
  if (kind === 'both') {
    fields += `<div class="field full"><label class="field-label">这是 *</label>
      <select class="select" id="lgKind">
        <option value="income">收入</option>
        <option value="expense">支出</option>
      </select></div>`;
  }
  if (showInc) {
    // ★ 顺序调整：**金额放第一个**（最常填），来源第二个
    fields += `<div class="field"><label class="field-label">金额 *</label>
        <input class="input lg-amount" id="lgAmt" type="number" step="0.01" inputmode="decimal" placeholder="0.00" autocomplete="off"></div>
      <div class="field"><label class="field-label">收入来源 *</label>
      <select class="select" id="lgSource">
        ${INCOME_SOURCES.map(x => `<option${x === _lgLastSource() ? ' selected' : ''}>${x}</option>`).join('')}
      </select></div>
      <div class="field full"><label class="field-label">备注</label>
        <input class="input" id="lgNote" placeholder="例：12 月工资" autocomplete="off"></div>
      <details class="lg-more" id="lgMoreInc">
        <summary class="lg-more-sum">更多选项（成员 · 性质 · 月份）</summary>
        <div class="form-grid lg-more-grid">
          <div class="field"><label class="field-label">归属成员</label>
            <select class="select" id="lgMem"><option value="">—</option>
              ${members.map(x => `<option value="${x.id}"${String(x.id) === String(defMem) ? ' selected' : ''}>${esc(x.name)}</option>`).join('')}</select></div>
          <div class="field"><label class="field-label">收入性质</label>
            <select class="select" id="lgStable">
              <option value="1"${pref.stable !== '0' ? ' selected' : ''}>稳定收入（工资等每月固定）</option>
              <option value="0"${pref.stable === '0' ? ' selected' : ''}>浮动收入（副业/奖金/收益）</option>
            </select>
            <div class="field-hint">稳定收入决定预算基数的可靠度。</div></div>
          <div class="field full"><label class="field-label">月份</label>
            <input class="input" id="lgMonth" value="${esc(m)}" placeholder="YYYY-MM" autocomplete="off">
            <div class="field-hint">默认当前月份；补记往月可以改这里。</div></div>
        </div>
      </details>`;
  }
  if (showExp) {
    fields += `<div class="field"><label class="field-label">金额 *</label>
        <input class="input lg-amount" id="lgAmtE" type="number" step="0.01" inputmode="decimal" placeholder="0.00" autocomplete="off"></div>
      <div class="field"><label class="field-label">支出分类 *</label>
      <select class="select" id="lgCat">${cats.map(c => `<option${c === _lgLastCat() ? ' selected' : ''}>${esc(c)}</option>`).join('')}</select></div>
      <div class="field full"><label class="field-label">项目</label>
        <input class="input" id="lgItem" placeholder="例：超市买菜" autocomplete="off"></div>
      <details class="lg-more" id="lgMoreExp">
        <summary class="lg-more-sum">更多选项（成员 · 类型 · 日期）</summary>
        <div class="form-grid lg-more-grid">
          <div class="field"><label class="field-label">归属成员</label>
            <select class="select" id="lgMemE"><option value="">—</option>
              ${members.map(x => `<option value="${x.id}"${String(x.id) === String(defMem) ? ' selected' : ''}>${esc(x.name)}</option>`).join('')}</select></div>
          <div class="field full"><label class="field-label">类型</label>
            <select class="select" id="lgType">
              <option value="necessary"${pref.type !== 'optional' ? ' selected' : ''}>必要支出</option>
              <option value="optional"${pref.type === 'optional' ? ' selected' : ''}>可选支出</option></select></div>
          <div class="field full"><label class="field-label">日期</label>
            <input class="input" id="lgDate" type="date" value="${esc(m)}-01"></div>
        </div>
      </details>`;
  }

  openModal(kind === 'income' ? '记一笔收入' : kind === 'expense' ? '记一笔支出' : '记一笔',
    `<div class="form-grid lg-form">${fields}</div>`,
    `<button class="btn" data-act="close">取消</button>
     <button class="btn primary" data-act="lg-save">保存</button>`);

  const amtEl = $('#lgAmt') || $('#lgAmtE');
  if (amtEl) amtEl.focus();

  $$('#modalFoot [data-act]').forEach(b => {
    b.onclick = async () => {
      if (b.dataset.act === 'close') return closeModal();
      const isIncome = kind === 'income' || (kind === 'both' && $('#lgKind').value === 'income');
      b.disabled = true; b.textContent = '保存中…';
      try {
        if (isIncome) {
          const amt = parseFloat(($('#lgAmt') || {}).value || '0');
          if (!amt || amt <= 0) { toast('金额要大于 0', 'err'); b.disabled = false; b.textContent = '保存'; return; }
          await api('/api/income', { method: 'POST', body: {
            month: ($('#lgMonth').value || m).trim(),
            source: $('#lgSource').value,
            amount: amt,
            member_id: $('#lgMem').value || '',
            is_stable: $('#lgStable').value === '1',   /* ★ 传布尔，不是字符串 */
            note: ($('#lgNote').value || '').trim(),
          }});
          /* ★ 2026-12-03：记住这次的选择 → 下次直接带出（少做重复决定） */
          _lgSavePrefs(Object.assign(_lgPrefs(), {
            src: $('#lgSource').value,
            mem: $('#lgMem').value || '',
            stable: $('#lgStable').value,
          }));
        } else {
          const amt = parseFloat(($('#lgAmtE') || {}).value || '0');
          if (!amt || amt <= 0) { toast('金额要大于 0', 'err'); b.disabled = false; b.textContent = '保存'; return; }
          const dt = $('#lgDate').value || (m + '-01');
          await api('/api/expense', { method: 'POST', body: {
            month: dt.slice(0, 7),
            date: dt,
            category: $('#lgCat').value,
            item: ($('#lgItem').value || '').trim(),
            amount: amt,
            member_id: $('#lgMemE').value || '',
            type: $('#lgType').value,
          }});
          /* ★ 记住这次的选择 → 下次直接带出 */
          _lgSavePrefs(Object.assign(_lgPrefs(), {
            cat: $('#lgCat').value,
            mem: $('#lgMemE').value || pref.mem || '',
            type: $('#lgType').value,
          }));
        }
        const ir = await api('/api/income'); S.income = ir.items || [];
        const er = await api('/api/expense'); S.expense = er.items || [];
        S.summary = await api('/api/summary');
        closeModal();
        render();
        toast(isIncome ? '收入已记下' : '支出已记下');
      } catch (e) {
        toast(e.message || '保存失败', 'err');
        b.disabled = false; b.textContent = '保存';
      }
    };
  });
}

function openExpense(cat) {
  const cats = (S.meta?.budget_order) || [];
  const members = (S.summary?.members) || [];
  const m = ledgerMonth();
  const pref = _lgPrefs();
  const defMem = (pref.mem && members.some(x => String(x.id) === String(pref.mem)))
    ? pref.mem : ((members.find(x => x.is_primary) || members[0] || {}).id || '');
  const lastCat = (pref.cat && cats.includes(pref.cat)) ? pref.cat : (cat || cats[0]);
  // ★ 2026-12-03：快捷「记一笔支出」也走**简化版**（原来这里是另一套 6 字段表单）
  openModal('记一笔支出', `
    <div class="form-grid lg-form">
      <div class="field"><label class="field-label">金额 *</label>
        <input class="input lg-amount" id="eAmt" type="number" step="0.01" inputmode="decimal" placeholder="0.00" autocomplete="off"></div>
      <div class="field"><label class="field-label">分类 *</label>
        <select class="select" id="eCat">${cats.map(c => `<option${c === lastCat ? ' selected' : ''}>${esc(c)}</option>`).join('')}</select></div>
      <div class="field full"><label class="field-label">项目</label>
        <input class="input" id="eItem" placeholder="例：超市买菜" autocomplete="off"></div>
      <details class="lg-more">
        <summary class="lg-more-sum">更多选项（成员 · 类型 · 固定支出 · 日期）</summary>
        <div class="form-grid lg-more-grid">
          <div class="field"><label class="field-label">成员</label>
            <select class="select" id="eMem"><option value="">—</option>
              ${members.map(mm => `<option value="${mm.id}"${String(mm.id) === String(defMem) ? ' selected' : ''}>${esc(mm.name)}</option>`).join('')}</select></div>
          <div class="field"><label class="field-label">类型</label>
            <select class="select" id="eType">
              <option value="necessary"${pref.type !== 'optional' ? ' selected' : ''}>必要支出</option>
              <option value="optional"${pref.type === 'optional' ? ' selected' : ''}>可选支出</option></select></div>
          <div class="field full"><label class="field-label">固定支出</label>
            <select class="select" id="eFixed"><option value="0">不是（可变的）</option><option value="1">是（每月固定）</option></select>
            <div class="field-hint">房租/房贷/保险/话费这类，选「是」。</div></div>
          <div class="field full"><label class="field-label">日期</label>
            <input class="input" id="eDate" type="date" value="${esc(m)}-01"></div>
        </div>
      </details>
    </div>
  `, `<button class="btn" data-act="close">取消</button>
      <button class="btn primary" data-act="save">记下</button>`);
  $('#eAmt').focus();
  $$('#modalFoot [data-act]').forEach(b => {
    b.onclick = async () => {
      if (b.dataset.act === 'close') return closeModal();
      const amt = parseFloat($('#eAmt').value || '0');
      if (!amt || amt <= 0) return toast('金额要大于 0', 'err');
      b.disabled = true; b.textContent = '保存中…';
      try {
        const dt = ($('#eDate') || {}).value || '';
        await api('/api/expense', { method: 'POST', body: {
          category: $('#eCat').value, amount: amt, item: $('#eItem').value.trim(),
          member_id: $('#eMem').value || null,
          is_necessary: $('#eType').value === 'necessary' ? 1 : 0,
          is_fixed: $('#eFixed').value === '1' ? 1 : 0,
          ...(dt ? { date: dt, month: dt.slice(0, 7) } : {}),
        }});
        /* ★ 记住这次的选择 → 下次直接带出 */
        _lgSavePrefs(Object.assign(_lgPrefs(), {
          cat: $('#eCat').value,
          mem: $('#eMem').value || '',
          type: $('#eType').value,
        }));
        toast('已记下', 'ok');
        closeModal(); await load();
      } catch (e) {
        toast('保存失败：' + e.message, 'err');
        b.disabled = false; b.textContent = '记下';
      }
    };
  });
}

function openAsset(a) {
  a = a || {};
  const cats = (S.meta?.asset_order) || [];
  openModal(a.id ? '修改资产' : '新增资产', `
    <div class="form-grid">
      <div class="field"><label class="field-label">类别 *</label>
        <select class="select" id="aCat">${cats.map(c => `<option ${c === a.category ? 'selected' : ''}>${c}</option>`).join('')}</select></div>
      <div class="field"><label class="field-label">金额（元）*</label>
        <input class="input" id="aAmt" type="number" step="0.01" value="${a.amount || ''}"></div>
      <div class="field full"><label class="field-label">标的</label>
        <input class="input" id="aName" value="${esc(a.name || '')}" placeholder="例：沪深300ETF / 招商银行"></div>
      <div class="field"><label class="field-label">成本（元）</label>
        <input class="input" id="aCost" type="number" step="0.01" value="${a.cost_basis || ''}"></div>
      <div class="field"><label class="field-label">汇率</label>
        <input class="input" id="aFx" type="number" step="0.0001" value="${a.fx_rate || 1}">
        <div class="field-hint">折人民币，美元约 7.1</div></div>
      <div class="field full"><label class="field-label">备注</label>
        <input class="input" id="aNote" value="${esc(a.note || '')}"></div>
    </div>
  `, `<button class="btn" data-act="close">取消</button>
      <button class="btn primary" data-act="save">保存</button>`);
  $$('#modalFoot [data-act]').forEach(b => {
    b.onclick = async () => {
      if (b.dataset.act === 'close') return closeModal();
      const amt = parseFloat($('#aAmt').value || '0');
      if (!amt || amt <= 0) return toast('金额要大于 0', 'err');
      b.disabled = true; b.textContent = '保存中…';
      try {
        await api('/api/assets', { method: 'POST', body: {
          category: $('#aCat').value, amount: amt, name: $('#aName').value.trim(),
          cost_basis: parseFloat($('#aCost').value || '0'),
          fx_rate: parseFloat($('#aFx').value || '1'),
          note: $('#aNote').value.trim(),
          source: a.source || 'manual',
        }});
        toast('已保存', 'ok');
        closeModal(); await load();
      } catch (e) {
        toast('保存失败：' + e.message, 'err');
        b.disabled = false; b.textContent = '保存';
      }
    };
  });
}

function openMember(m) {
  m = m || {};
  openModal(m.id ? '编辑成员' : '新增成员', `
    <div class="form-grid">
      <div class="field"><label class="field-label">姓名 *</label>
        <input class="input" id="mName" value="${esc(m.name || '')}"></div>
      <div class="field"><label class="field-label">关系</label>
        <input class="input" id="mRel" value="${esc(m.relation || '')}" placeholder="本人/妻子/女儿/母亲"></div>
      <div class="field"><label class="field-label">月可自由支配（元）</label>
        <input class="input" id="mFree" type="number" step="100" value="${m.monthly_free || ''}"></div>
      <div class="field"><label class="field-label">储蓄倾向 %</label>
        <input class="input" id="mRatio" type="number" step="5" value="${(m.savings_ratio || 0) * 100}">
        <div class="field-hint">这个人结余里打算存下来的比例</div></div>
      <div class="field"><label class="field-label">生日</label>
        <input class="input" id="mBd" value="${esc(m.birthday || '')}" placeholder="MM-DD"></div>
      <div class="field"><label class="field-label">电话</label>
        <input class="input" id="mPhone" value="${esc(m.phone || '')}"></div>
      <div class="field full"><label class="field-label">备注</label>
        <textarea class="textarea" id="mNote" rows="2">${escE(m.note || '')}</textarea></div>
    </div>
  `, `<button class="btn" data-act="close">取消</button>
      <button class="btn primary" data-act="save">保存</button>`);
  $$('#modalFoot [data-act]').forEach(b => {
    b.onclick = async () => {
      if (b.dataset.act === 'close') return closeModal();
      const name = $('#mName').value.trim();
      if (!name) return toast('姓名不能为空', 'err');
      b.disabled = true; b.textContent = '保存中…';
      try {
        await api('/api/members', { method: 'POST', body: {
          name, relation: $('#mRel').value.trim(),
          monthly_free: parseFloat($('#mFree').value || '0'),
          savings_ratio: (parseFloat($('#mRatio').value || '0')) / 100,
          birthday: $('#mBd').value.trim(), phone: $('#mPhone').value.trim(),
          note: $('#mNote').value.trim(),
          is_primary: m.is_primary || 0, status: 'active',
        }});
        toast('已保存', 'ok');
        closeModal(); await load();
      } catch (e) {
        toast('保存失败：' + e.message, 'err');
        b.disabled = false; b.textContent = '保存';
      }
    };
  });
}

function openGoal(g) {
  g = g || {};
  openModal(g.id ? '编辑目标' : '新增目标', `
    <div class="form-grid">
      <div class="field full"><label class="field-label">名称 *</label>
        <input class="input" id="gName" value="${esc(g.name || '')}" placeholder="例：星宝教育金"></div>
      <div class="field"><label class="field-label">类型</label>
        <select class="select" id="gKind">
          <option value="savings" ${g.kind === 'savings' ? 'selected' : ''}>储蓄目标</option>
          <option value="purchase" ${g.kind === 'purchase' ? 'selected' : ''}>购房购车</option>
          <option value="education" ${g.kind === 'education' ? 'selected' : ''}>教育</option>
          <option value="annual_return" ${g.kind === 'annual_return' ? 'selected' : ''}>年化收益</option>
        </select></div>
      <div class="field"><label class="field-label">目标金额（元）</label>
        <input class="input" id="gAmt" type="number" step="1000" value="${g.target_amount || ''}"></div>
      <div class="field"><label class="field-label">当前金额（元）</label>
        <input class="input" id="gCur" type="number" step="1000" value="${g.current_amount || ''}"></div>
      <div class="field"><label class="field-label">目标日期</label>
        <input class="input" id="gDate" value="${esc(g.target_date || '')}" placeholder="YYYY-MM-DD"></div>
      <div class="field full"><label class="field-label">备注</label>
        <input class="input" id="gNote" value="${esc(g.note || '')}"></div>
    </div>
  `, `<button class="btn" data-act="close">取消</button>
      <button class="btn primary" data-act="save">保存</button>`);
  $$('#modalFoot [data-act]').forEach(b => {
    b.onclick = async () => {
      if (b.dataset.act === 'close') return closeModal();
      const name = $('#gName').value.trim();
      if (!name) return toast('名称不能为空', 'err');
      b.disabled = true; b.textContent = '保存中…';
      try {
        await api('/api/goals', { method: 'POST', body: {
          name, kind: $('#gKind').value,
          target_amount: parseFloat($('#gAmt').value || '0'),
          current_amount: parseFloat($('#gCur').value || '0'),
          target_date: $('#gDate').value.trim(), note: $('#gNote').value.trim(),
          status: 'active',
        }});
        toast('已保存', 'ok');
        closeModal(); await load();
      } catch (e) {
        toast('保存失败：' + e.message, 'err');
        b.disabled = false; b.textContent = '保存';
      }
    };
  });
}

/* ---------------- 弹层 ---------------- */
function openModal(title, body, foot) {
  $('#modalTitle').textContent = title;
  $('#modalBody').innerHTML = body;
  $('#modalFoot').innerHTML = foot || '<button class="btn" data-act="close">关闭</button>';
  $('#modal').classList.add('open');
  $$('#modalFoot [data-act]').forEach(b => {
    if (b.dataset.act === 'close') b.onclick = closeModal;
  });
}
function closeModal() { $('#modal').classList.remove('open'); }

/* ---------------- 启动 ---------------- */
function boot() {
  paintStaticIcons();
  $$('.nav-i').forEach(b => {
    b.onclick = () => {
      $$('.nav-i').forEach(x => x.classList.remove('on'));
      b.classList.add('on');
      S.view = b.dataset.view;
      render();
    };
  });
  $('#btnDiag').onclick = () => { S.view = 'dash'; $$('.nav-i').forEach(x => x.classList.remove('on')); render(); genDiag(); };
  $('#btnAddExp').onclick = () => openExpense('');
  $('#modalClose').onclick = closeModal;
  $('#modal').querySelector('.modal-bg').onclick = closeModal;
  $('#askInput').onkeydown = (e) => { if (e.key === 'Enter') askAI(); };
  $('#btnAsk').onclick = askAI;
  // ★ 搜索
  const si = $('#searchInput');
  if (si) {
    si.onkeydown = (e) => { if (e.key === 'Enter') doSearch(); };
    si.oninput = () => { const sc = $('#searchClear'); if (sc) sc.hidden = !si.value; };
  }
  const sb = $('#btnSearch');
  if (sb) sb.onclick = doSearch;
  const sc = $('#searchClear');
  if (sc) sc.onclick = () => {
    if (si) si.value = '';
    sc.hidden = true;
    S.searchQ = '';
    S.searchResult = null;
    render();
  };
  load();
}

document.addEventListener('DOMContentLoaded', boot);

/* ============================================================
   v5 · 背景初始化
   ============================================================ */
(function () {
  if (!window.V5) return;
  V5.init({
    bg: '/assets/bg-finance.jpg',
    accent: '#C9A961',
    scrim: 0.34, bright: 0.90, sat: 0.76,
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
