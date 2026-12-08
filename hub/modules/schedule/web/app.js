/* ============================================================
   个人行程日历 · 前端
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

/* ★ 后端下发的 emoji 在渲染处换成扁平 SVG */
function emoSvg(emoji, size, cls) {
  if (typeof iconSvg !== 'function' || !emoji) return '';
  return iconSvg(iconKeyFromEmoji(emoji), size || 15, cls || '');
}

const S = {
  view: 'today',
  data: null,
  stats: null,
  busy: false,
  lastBrief: null,
};

const WEEK_CN = ['日', '一', '二', '三', '四', '五', '六'];

function esc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

/** 极简 markdown → HTML（够用即可） */
function md2html(t) {
  let s = esc(t || '');
  s = s.replace(/^### (.*)$/gm, '<h3>$1</h3>');
  s = s.replace(/^## (.*)$/gm, '<h3>$1</h3>');
  s = s.replace(/\*\*(.+?)\*\*/g, '<b>$1</b>');
  s = s.replace(/`(.+?)`/g, '<code>$1</code>');
  s = s.replace(/^\s*[-*] (.+)$/gm, '<li>$1</li>');
  s = s.replace(/(<li>[\s\S]*?<\/li>)(?!\s*<li>)/g, '<ul>$1</ul>');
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
  // ★ 2026-12-04：3400ms → 6000ms。
  //   AI 具体化要 ~5 秒，toast 3.4 秒就没了 → 用户根本看不到提示，
  //   加上「点击关闭」让用户能自己控制何时消失。
  const kill = () => { el.style.opacity = '0'; setTimeout(() => el.remove(), 260); };
  const t = setTimeout(kill, 6000);
  el.addEventListener('click', () => { clearTimeout(t); kill(); });
  el.title = '点击关闭';
}


/* ================================================================
   AI 准备项具体化 —— 进度反馈 + 就地刷新（2026-12-04）
   ================================================================ */

/** 在指定容器里显示进度条；返回 stop() 以便手动结束。 */
function showProgress(container, text) {
  if (!container) return () => {};
  const box = document.createElement('div');
  box.className = 'ai-progress';
  box.innerHTML = `
    <div class="ai-progress-bar v5-bar"><i class="v5-bar-fill"></i></div>
    <div class="ai-progress-text">${esc(text || 'AI 正在根据会议内容生成准备项…')}</div>
    <div class="ai-progress-time"><span class="t">0.0</span> 秒</div>`;
  container.appendChild(box);
  const t0 = Date.now();
  const timer = setInterval(() => {
    const el = box.querySelector('.ai-progress-time .t');
    if (el) el.textContent = ((Date.now() - t0) / 1000).toFixed(1);
  }, 100);
  const stop = () => { clearInterval(timer); box.remove(); };
  // 点标题可取消等待（AI 还在后台跑）
  box.querySelector('.ai-progress-text').addEventListener('click', () => {
    stop();
    toast('已取消等待（后台仍会继续，结果稍后刷新）');
  });
  return stop;
}

/**
 * 调 AI 具体化。
 * ★ 关键：**成功后不关弹层**，就地重画准备项区。
 */
async function runAiPrep(id, btn, opts) {
  const o = opts || {};
  const oldHTML = btn ? btn.innerHTML : '';
  if (btn) { btn.disabled = true; btn.innerHTML = 'AI 处理中…'; }

  // 进度条挂在按钮附近（弹层里挂弹层，列表里挂按钮的父容器）
  const host = o.host || (btn && btn.parentElement) || $('#content');
  const stop = showProgress(host, o.text);

  try {
    const r = await api(`/api/events/${id}/prep`, { method: 'POST', body: { use_ai: true } });
    stop();
    const n = (r.prep || []).length;
    toast(`AI 已生成 ${n} 条准备项`, 'ok');
    if (o.onDone) o.onDone(r);
    else await load();
    return r;
  } catch (e) {
    stop();
    toast('失败：' + e.message, 'err');
    if (btn) { btn.disabled = false; btn.innerHTML = oldHTML; }
    return null;
  }
}

/** 就地把弹层里的准备项区重画（不关弹层）。 */
function repaintPrepInModal(ev, prep, highlighted) {
  const body = $('#modalBody');
  if (!body) return;
  // 找到「会前准备」那一段
  const sec = [...body.querySelectorAll('.section')]
    .find(s => /会前准备/.test(s.textContent || ''));
  let list = body.querySelector('.prep-list');
  if (!list) {
    // 原本没有准备项 → 在来源行后面插一段
    const anchor = [...body.querySelectorAll('.row')]
      .find(r => /来源/.test(r.textContent || ''));
    const html = `<div class="section" style="margin:14px 0 7px"><span class="section-title">会前准备</span>
      <span class="tag green">AI 已具体化</span></div>
      <div class="prep-list">${prep.map(p => `
        <div class="prep-item${highlighted ? ' ai-new' : ''}">
          <div class="prep-check"></div>
          <div class="prep-text">
            <div class="prep-name">${esc(p.item)}</div>
            <div class="prep-why">${escE(p.why || '')}</div>
          </div>
        </div>`).join('')}</div>`;
    const tmp = document.createElement('div');
    tmp.innerHTML = html;
    const nodes = [...tmp.children];
    if (anchor) {
      nodes.forEach(n => anchor.after(n));
      anchor.after(nodes[0]);
      // after 会倒序 → 修正
      nodes.reverse().forEach(n => anchor.after(n));
    } else {
      body.prepend(nodes[nodes.length - 1]);
      nodes.slice(0, -1).reverse().forEach(n => body.prepend(n));
    }
    return;
  }
  list.innerHTML = prep.map(p => `
    <div class="prep-item${highlighted ? ' ai-new' : ''}">
      <div class="prep-check"></div>
      <div class="prep-text">
        <div class="prep-name">${esc(p.item)}</div>
        <div class="prep-why">${escE(p.why || '')}</div>
      </div>
    </div>`).join('');
  if (highlighted) {
    const sec2 = [...body.querySelectorAll('.section')]
      .find(x => /会前准备/.test(x.textContent || ''));
    if (sec2 && !sec2.querySelector('.tag.green')) {
      sec2.insertAdjacentHTML('beforeend', '<span class="tag green">AI 已具体化</span>');
    }
  }
}

// ================================================================
// 数据
// ================================================================
async function load() {
  try {
    const [view, stats] = await Promise.all([
      api('/api/view?days=21'),
      api('/api/stats'),
    ]);
    S.data = view;
    S.stats = stats;
    render();
  } catch (e) {
    toast('加载失败：' + e.message, 'err');
  }
}

async function doSync(silent) {
  if (S.busy) return;
  S.busy = true;
  const btn = $('#btnSync');
  if (btn) { btn.disabled = true; btn.textContent = '同步中…'; }
  if (!silent) toast('正在读本地日历 + 会议纪要…');
  try {
    const r = await api('/api/sync/all', { method: 'POST' });
    if (!silent) toast(r.message || '同步完成', 'ok');
    const note = $('#syncNote');
    if (note) note.textContent = '已同步 · ' + new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' });
    await load();
  } catch (e) {
    if (!silent) toast('同步失败：' + e.message, 'err');
  }
  S.busy = false;
  if (btn) { btn.disabled = false; btn.innerHTML = iconSvg('swap', 13) + ' 一键同步'; }
}

/* ★ 2026-12-03：**打开页面自动同步**（静默）。
   用户反馈「正常情况下应该能获取到我的日历信息，比如明天我都有会议，
   但现在还取不到数据」——
   根因是同步**只能手动点**，日志停在 12-02，数据一直是旧的。
   → 页面打开后静默同步一次（不打扰用户），并记下「上次同步时间」。 */
let _autoSyncDone = false;
async function autoSyncOnce() {
  if (_autoSyncDone) return;
  _autoSyncDone = true;
  try {
    const st = await api('/api/stats');
    const last = (st && st.last_sync) || '';
    // 超过 30 分钟没同步才自动跑（避免频繁读系统日历）
    const stale = !last || (Date.now() - new Date(last).getTime()) > 30 * 60 * 1000;
    if (stale) await doSync(true);
  } catch (e) { /* 静默失败不影响使用 */ }
}

/* ================================================================
   搜索（★ 真实搜索：本地日历 + 会议纪要 + 待办 全量文本）
   ================================================================ */
async function doSearch() {
  const input = $('#searchInput');
  const q = (input ? input.value : '') || '';
  S.searchQ = q.trim();

  if (!S.searchQ) {
    S.searchResult = null;
    render();
    return;
  }

  // loading 态：先画出来，不等接口
  const panel = $('#searchPanel');
  if (panel) {
    panel.innerHTML = `<div class="v5-search-panel"><div class="v5-search-status loading">
      <span class="v5-spin"></span>正在搜索本地日历、会议纪要和待办…</div></div>`;
  }

  try {
    const r = await api(`/api/search?q=${encodeURIComponent(S.searchQ)}`);
    S.searchResult = r;
  } catch (e) {
    S.searchResult = { items: [], error: e.message };
  }

  render();
}

/** 搜索结果面板（渲染在内容区顶部） */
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
      <div class="v5-search-status empty">没有匹配「${esc(S.searchQ)}」的日程或待办</div>
      <div style="padding:10px 12px" class="fs12 muted">
        搜索范围：本地日历事件、会议纪要提炼的待办、手动录入、准备项与提醒。<br>
        换个关键词试试，或用右上角「问 AI」做一次语义检索。
      </div></div>`;
  }
  const bySource = {};
  for (const it of items) bySource[it.source] = (bySource[it.source] || 0) + 1;
  const srcNames = { calendar: '本地日历', meeting: '会议纪要', inbox: 'AI解析', manual: '手动' };

  let h = `<div class="v5-search-panel" id="searchPanel">
    <div class="v5-search-status">找到 ${items.length} 条 · ${Object.keys(bySource).map(k =>
      `${esc(srcNames[k] || k)} ${bySource[k]}`).join(' · ')}
      <button class="btn sm" style="margin-left:auto" data-act="search-clear">清空</button>
    </div>`;
  for (const it of items.slice(0, 40)) {
    const st = window.V5Cal ? V5Cal.styleOf(it) : { c: 'var(--ui-accent)', b: 'var(--ui-accent-soft)' };
    const when = it.start_at ? String(it.start_at).replace('T', ' ').slice(0, 16)
              : (it.due_at ? '截止 ' + String(it.due_at).slice(0, 10) : '未定时间');
    h += `<div class="v5-result" data-act="open-ev" data-id="${it.id}">
      <span class="vr-icon" style="color:${st.c}">●</span>
      <div class="vr-body">
        <div class="vr-title">${esc(it.title || '(无标题)')}</div>
        <div class="vr-meta">${esc(when)} · ${esc(srcNames[it.source] || it.source || '')}${
          it.location ? ' · ' + esc(it.location) : ''}${
          it.snippet ? ' · ' + esc(it.snippet) : ''}</div>
      </div>
      <div class="vr-act"><span class="tag">${esc(srcNames[it.source] || it.source || '')}</span></div>
    </div>`;
  }
  if (items.length > 40) {
    h += `<div style="padding:8px 12px" class="fs12 muted">还有 ${items.length - 40} 条未显示</div>`;
  }
  h += `</div>`;
  return h;
}

// ================================================================
// 渲染
// ================================================================
async function render() {
  if (!S.data) return;
  const v = S.view;
  const titles = {
    today: '今天聚焦', calendar: '日历视图', todo: '待办清单',
    mtodo: '会议待办', prep: '会前准备', remind: '智能提醒',
    contact: '联系人 / 亲戚', source: '数据来源', advisor: 'AI 行程管家',
    trips: '出差行程', tickets: '票务管理', dedupe: '去重合并',
  };
  $('#topTitle').textContent = titles[v] || v;

  const c = $('#content');
  // ★ 关键修复（2026-12-02）：renderAdvisor 是 async 函数，
  //   原来直接 `c.innerHTML = VIEWS[v]()` 会把 Promise 对象当字符串插进去，
  //   页面上就显示成 `[object Promise]`。
  //   改成先 await 拿到字符串，再赋值。同步函数 await 也没副作用。
  const VIEWS = {
    today: renderToday, calendar: renderCalendar, todo: renderTodo,
    mtodo: renderMeetingTodo, prep: renderPrep, remind: renderRemind,
    contact: renderContact, source: renderSource, advisor: renderAdvisor,
    trips: window.renderTrips, tickets: window.renderTickets, dedupe: window.renderDedupe,
  };
  const out = VIEWS[v] ? await VIEWS[v]() : '';
  // async 函数若自己已经写过 #content，返回 undefined → 不要再覆盖
  if (typeof out === 'string') c.innerHTML = out;

  // ★ 副标题放在视图渲染**之后**算 —— 「会议待办」是异步读纪要的，
  //   放在前面算会拿到上一次的空值。
  $('#topSub').textContent = subFor(v);

  // 搜索结果插在最前面
  const sp = renderSearchPanel();
  if (sp) c.insertAdjacentHTML('afterbegin', sp);

  paintStaticIcons();
  wireContent();
}

function subFor(v) {
  const s = S.stats || {};
  const d = S.data || {};
  if (v === 'today') return `${s.today || 0} 个日程 · ${(d.week_todos || []).length} 个待办`;
  if (v === 'todo') return `共 ${s.todos || 0} 条待办`;
  if (v === 'mtodo') {
    const st = S.mtStats || {};
    return `纪要抽出 ${st.total || 0} 条待办 · ${st.decisions || 0} 条决策`;
  }
  if (v === 'prep') return '开会前要准备的东西';
  if (v === 'remind') return `${(d.reminders || []).length} 条待触发提醒`;
  if (v === 'contact') return `${s.contacts || 0} 位联系人`;
  if (v === 'source') return '数据从哪来的';
  /* ★ 2026-12-06：出差 / 票务 / 去重 三个新视图的副标题 */
  if (v === 'trips') {
    const n = (S.trips || []).length;
    return n ? `${n} 段可能出差 · 天气来自 open-meteo` : '多日 / 异地 / 票务自动识别';
  }
  if (v === 'tickets') return `${(S.tickets || []).length} 张票 · 机票与高铁`;
  if (v === 'dedupe') return `合并记录 ${(S.merges || []).length} 条 · 误判可撤销`;
  return '未来 3 周';
}

/* ---------------- 今天聚焦 ---------------- */
/* ============================================================
   ★ AI 行程管家（用户诉求：和 AI 沟通的要放大）
   —— 我给信息 → AI 解析入库
   —— AI 看现状 → 给整改建议 → 一键采纳
   —— AI 主动开口 → 打开就在说话
   ============================================================ */
async function renderAdvisor() {
  const root = $('#content');
  if (!root) return;
  root.innerHTML = `
    <div class="advisor-wrap">
      <!-- ① AI 主动开口 -->
      <div class="card advisor-hero" id="advHero">
        <div class="adv-hero-head">
          <div class="adv-avatar">历</div>
          <div>
            <div class="adv-hero-title">小历 · 你的行程管家</div>
            <div class="muted fs11">它会主动说今天该注意什么，也会盯你把事情做完</div>
          </div>
          <button class="btn sm" data-act="adv-refresh" style="margin-left:auto">${iconSvg('refresh', 13, '')} 换一句</button>
        </div>
        <div class="adv-hero-text" id="advProactive">
          <span class="v5ai-dots"><i></i><i></i><i></i></span>
        </div>
      </div>

      <div class="advisor-cols">
        <!-- ② 我给信息 -->
        <div class="card">
          <div class="section" style="margin-top:0">
            <div class="section-title">告诉小历</div>
            <div class="section-desc">随口说一句，它自动拆成日程/待办/提醒并记进去</div>
          </div>
          <textarea class="textarea" id="advInput" rows="5"
            placeholder="例如：下周三下午跟供应商开会，在顺德，要带 M30 样机；另外周五之前把报价单给出来"></textarea>
          <div class="flex gap9 mt12 wrap">
            <button class="btn primary" data-act="adv-capture">${iconSvg('download', 13, '')} 记下来</button>
            <button class="btn" data-act="adv-ask">${iconSvg('chat', 13, '')} 问它</button>
            <span class="muted fs11" style="align-self:center" id="advHint"></span>
          </div>
          <div id="advCaptureResult" style="margin-top:12px"></div>
        </div>

        <!-- ③ AI 主动建议 -->
        <div class="card">
          <div class="section" style="margin-top:0">
            <div class="section-title">它想跟你商量</div>
            <div class="section-desc">看完你的日程给的整改建议 —— 觉得对就点采纳</div>
          </div>
          <button class="btn sm" data-act="adv-advise">${iconSvg('search', 13, '')} 让它看看我的行程</button>
          <div id="advSuggest" style="margin-top:12px">
            <div class="muted fs11">还没要过建议。点上面按钮，它会挑出最该改的几件事。</div>
          </div>
        </div>
      </div>

      <!-- ④ 对话记录 -->
      <div class="card">
        <div class="section" style="margin-top:0">
          <div class="section-title">沟通记录</div>
          <div class="section-desc">它给你的每一条建议和回应，都在这里</div>
        </div>
        <div id="advLog" class="adv-log">
          <div class="muted fs11">还没有记录。</div>
        </div>
      </div>
    </div>`;
  bindAdvisor(root);
  loadProactive(root);
}

function bindAdvisor(root) {
  if (!root) return;
  const $ = (s) => root.querySelector(s);
  root.querySelectorAll('[data-act]').forEach(el => {
    el.onclick = () => {
      const a = el.dataset.act;
      if (a === 'adv-refresh') loadProactive(root);
      else if (a === 'adv-capture') doCapture(root);
      else if (a === 'adv-ask') doAsk(root);
      else if (a === 'adv-advise') doAdvise(root);
      else if (a === 'adv-adopt') doAdopt(root, el);
    };
  });
  const ta = $('#advInput');
  if (ta) ta.onkeydown = (e) => {
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) doCapture(root);
  };
}

/* ★ AI 主动开口 */
async function loadProactive(root) {
  if (!root) root = $('#content');
  if (!root) return;
  const el = root.querySelector('#advProactive');
  if (!el) return;
  el.innerHTML = '<span class="v5ai-dots"><i></i><i></i><i></i></span>';
  try {
    const r = await api('/api/ai/proactive', { method: 'POST', body: { days: 1 } });
    // ★ md2html 返回的是 **HTML 字符串**，不是 DOM Node。
    //   原来用 appendChild 会抛 "parameter 1 is not of type 'Node'"。
    el.innerHTML = md2html(r.text || '今天没有安排，可以拿来做点自己的事。');
    pushLog(root, 'adv', r.text || '');
  } catch (e) {
    el.innerHTML = `<span class="muted fs11">暂时联系不上：${escE(e.message)}</span>`;
  }
}

/* ★ 我给信息 → AI 解析入库 */
async function doCapture(root) {
  if (!root) root = $('#content');
  if (!root) return;
  if (!root) root = $('#content');
  if (!root) return;
  const el = root.querySelector('#advInput');
  const text = (el && el.value || '').trim();
  if (!text) return toast('先写点什么', 'err');
  const btn = root.querySelector('[data-act="adv-capture"]');
  if (btn) { btn.disabled = true; btn.textContent = '解析中…'; }
  const box = root.querySelector('#advCaptureResult');
  try {
    const r = await api('/api/ai/capture', { method: 'POST', body: { text, save: true } });
    const items = r.items || [];
    const saved = r.saved || [];
    box.innerHTML = `
      <div class="adv-capture">
        <div class="adv-capture-title">拆成了 ${items.length} 条，已记进日程 ${saved.length} 条：</div>
        <ul class="adv-capture-list">
          ${items.map(it => `
            <li>
              <span class="tag">${esc(it.kind === 'event' ? '日程' : it.kind === 'reminder' ? '提醒' : '待办')}</span>
              <span class="adv-capture-t">${esc(it.title)}</span>
              ${it.start_at ? `<span class="muted fs11">${esc(it.start_at)}</span>` : ''}
              ${it.note ? `<div class="muted fs11">${escE(it.note)}</div>` : ''}
            </li>`).join('')}
        </ul>
      </div>`;
    el.value = '';
    pushLog(root, 'me', text);
    pushLog(root, 'adv', `已拆成 ${items.length} 条记进日程。`);
    toast('记好了', 'ok');
    loadProactive(root);
  } catch (e) {
    box.innerHTML = `<div class="muted fs11">解析失败：${escE(e.message)}</div>`;
  } finally {
    if (btn) { btn.disabled = false; btn.innerHTML = iconSvg('download', 13) + ' 记下来'; }
  }
}

/* ★ 流式问它 */
async function doAsk(root) {
  if (!root) root = $('#content');
  if (!root) return;
  if (!root) root = $('#content');
  if (!root) return;
  const el = root.querySelector('#advInput');
  const q = (el && el.value || '').trim();
  if (!q) return toast('先写个问题', 'err');
  const box = root.querySelector('#advCaptureResult');
  box.innerHTML = `<div class="ai-box"><div class="ai-text" id="advStreamText"></div>
    <div class="v5ai-bar" id="advStreamBar"></div></div>`;
  const textEl = root.querySelector('#advStreamText');
  const barEl = root.querySelector('#advStreamBar');
  const think = V5AI.thinking('正在结合你的日程思考…');
  textEl.appendChild(think);
  let handle = null, acc = '';
  barEl.appendChild(V5AI.stopButton(() => { if (handle) handle.abort(); }));
  pushLog(root, 'me', q);
  try {
    handle = await V5AI.stream(document.body, {
      url: '/api/ai/ask/stream',
      payload: { question: q, days: 14 },
      onChunk: (piece, all) => {
        if (think.parentNode) think.remove();
        acc = all;
        V5AI.render(textEl, all, { markdown: md2html });
      },
      onDone: () => {
        if (think.parentNode) think.remove();
        V5AI.render(textEl, acc, { markdown: md2html, cursor: false });
        pushLog(root, 'adv', acc);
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

/* ★ 要整改建议 */
async function doAdvise(root) {
  if (!root) root = $('#content');
  if (!root) return;
  if (!root) root = $('#content');
  if (!root) return;
  const box = root.querySelector('#advSuggest');
  const btn = root.querySelector('[data-act="adv-advise"]');
  if (btn) { btn.disabled = true; btn.textContent = '它在看…'; }
  box.innerHTML = '<span class="v5ai-dots"><i></i><i></i><i></i></span>';
  try {
    const r = await api('/api/ai/advise', { method: 'POST', body: { days: 14 } });
    const sg = r.suggestions || [];
    if (!sg.length) {
      box.innerHTML = '<div class="adv-none">它说：目前没什么要改的，日程安排得挺好。</div>';
      return;
    }
    box.innerHTML = sg.map((x, i) => `
      <div class="adv-sug" data-idx="${i}">
        <div class="adv-sug-head">
          <span class="adv-sug-no">${i + 1}</span>
          <span class="adv-sug-title">${emoText(x.title, 13)}</span>
        </div>
        <div class="muted fs11 adv-sug-why">${emoText(x.why, 12)}</div>
        <div class="adv-sug-actions">
          <span class="tag">${esc(ACTION_LABEL[x.action] || x.action)}</span>
          <button class="btn sm primary" data-act="adv-adopt" data-idx="${i}">采纳</button>
          <button class="btn sm subtle" data-act="adv-ignore" data-idx="${i}">不用</button>
        </div>
      </div>`).join('');
    box._sug = sg;
  } catch (e) {
    box.innerHTML = `<div class="muted fs11">它没给出建议：${escE(e.message)}</div>`;
  } finally {
    if (btn) { btn.disabled = false; btn.innerHTML = iconSvg('search', 13) + ' 让它看看我的行程'; }
  }
}

/* ★ 采纳建议 */
async function doAdopt(root, el) {
  if (!root) root = $('#content');
  if (!root) return;
  const box = root.querySelector('#advSuggest');
  const sg = (box && box._sug) || [];
  const x = sg[parseInt(el.dataset.idx, 10)];
  if (!x) return;
  el.disabled = true;
  try {
    const r = await api('/api/ai/revise', {
      method: 'POST',
      body: { action: x.action, event_id: x.event_id, payload: x.payload },
    });
    toast('已采纳：' + (x.title || ''), 'ok');
    pushLog(root, 'me', '采纳了建议：' + (x.title || ''));
    // 标记已处理
    const card = el.closest('.adv-sug');
    if (card) { card.classList.add('done'); card.querySelectorAll('button').forEach(b => b.remove()); }
  } catch (e) {
    toast('采纳失败：' + e.message, 'err');
    el.disabled = false;
  }
}

/* ★ 沟通记录 */
function pushLog(root, who, text) {
  const log = root.querySelector('#advLog');
  if (!log) return;
  const empty = log.querySelector('.muted');
  if (empty) empty.remove();
  const div = document.createElement('div');
  div.className = 'adv-log-row ' + (who === 'me' ? 'me' : 'adv');
  div.innerHTML = who === 'me'
    ? `<div class="adv-log-me">${esc(text)}</div>`
    : `<div class="adv-log-adv">${md2html(text)}</div>`;
  log.appendChild(div);
  log.scrollTop = log.scrollHeight;
}

const ACTION_LABEL = {
  reschedule: '改期', add_prep: '补准备', add_todo: '加待办',
  add_reminder: '加提醒', split: '拆成两段',
};


function renderToday() {
  const d = S.data || {};
  const focus = d.focus || [];
  const conflicts = d.conflicts || [];
  const todayEvents = d.today_events || [];
  const todos = (d.week_todos || []).slice(0, 8);

  let h = '';

  // 冲突优先报警
  if (conflicts.length) {
    h += `<div class="section"><span class="section-title">${iconSvg('warning', 15, '')} 时间冲突</span>
      <span class="section-desc">${conflicts.length} 处撞车</span></div>`;
    for (const c of conflicts.slice(0, 4)) {
      h += `<div class="conflict">
        <div class="conflict-t">${esc(c.a_title)} <span data-icon="x" data-icon-size="11"></span> ${esc(c.b_title)}</div>
        <div class="conflict-b">撞在 ${esc((c.at || '').replace('T', ' ').slice(5, 16))}</div>
      </div>`;
    }
  }

  h += `<div class="section"><span class="section-title">${iconSvg('target', 15, '')} 今天最该做的</span>
    <span class="section-desc">按紧急度排的</span></div>`;
  if (focus.length) {
    h += `<div class="focus-list">`;
    focus.forEach((f, i) => {
      h += `<div class="focus-card">
        <div class="focus-num">${i + 1}</div>
        <div class="focus-main">
          <div class="focus-title">${esc(f.title)}</div>
          <div class="focus-why">${escE(f.why)}</div>
        </div>
        <div class="ev-act">
          <span class="tag ${f.kind === 'event' ? 'green' : 'blue'}">${f.kind === 'event' ? '日程' : '待办'}</span>
          ${f.kind === 'event' ? `<button class="btn sm" data-act="open-ev" data-id="${f.id}">准备</button>` : ''}
        </div>
      </div>`;
    });
    h += `</div>`;
  } else {
    h += `<div class="card"><div class="empty"><div class="empty-emoji">${iconSvg('weather', 30, '')}</div>
      今天没有安排。<button class="btn sm mt12" data-act="open-inbox">记一条</button></div></div>`;
  }

  if (todayEvents.length) {
    h += `<div class="section"><span class="section-title">${iconSvg('calendar', 15, '')} 今天的日程</span>
      <span class="section-desc">${todayEvents.length} 个</span></div>
      <div class="card"><div class="ev-list">${todayEvents.map(evCard).join('')}</div></div>`;
  }

  if (todos.length) {
    h += `<div class="section"><span class="section-title">${iconSvg('checkcircle', 15, '')} 待办</span>
      <span class="section-desc">本周到期</span></div>
      <div class="card"><div class="ev-list">${todos.map(evCard).join('')}</div></div>`;
  }

  // AI 简报
  h += `<div class="section"><span class="section-title">${iconSvg('chat', 15, '')} AI 简报</span>
    <span class="section-desc">把今天讲成人话</span></div>
    <div class="card">
      <button class="btn sm" data-act="briefing">生成今日简报</button>
      <div id="briefBox"></div>
    </div>`;

  return h;
}

function evCard(e) {
  const t = String(e.start_at || '');
  const hhmm = t.length >= 16 ? t.slice(11, 16) : (t ? t.slice(5, 10) : '');
  const prep = e.prep_items || [];
  const done = e.status === 'done';
  const cls = e.kind === 'todo' ? 'todo' : '';
  const srcTag = { calendar: '本地日历', meeting: '会议纪要', inbox: 'AI解析', manual: '手动' }[e.source] || e.source;
  const prioTag = e.priority === '高' ? ' <span class="tag red">高</span>' :
                  e.priority === '低' ? '' : ' <span class="tag orange">中</span>';
  /* ★ 2026-12-06 去重：合并过的条目带 sources 数组 → 「来自 N 个信息源」徽标 */
  const srcList = Array.isArray(e.sources) ? e.sources : [];
  const srcBadge = srcList.length > 1
    ? ` <span class="tag blue" title="${esc(srcList.join(' + '))}">来自 ${srcList.length} 个信息源</span>` : '';
  return `<div class="ev ${cls} ${done ? 'done' : ''}">
    <div class="ev-time">${esc(hhmm || '—')}</div>
    <div class="ev-main">
      <div class="ev-title">${esc(e.title)}</div>
      <div class="ev-meta">
        <span class="tag ${e.source === 'calendar' ? 'blue' : e.source === 'meeting' ? 'purple' : 'green'}">${esc(srcTag)}</span>${prioTag}${srcBadge}
        ${e.location ? `<span class="tag">${esc(e.location)}</span>` : ''}
        ${e.owner ? `<span class="tag">${esc(e.owner)}</span>` : ''}
        ${prep.length ? `<span class="tag orange">准备 ${prep.length} 项</span>` : ''}
        ${e.due_at ? `<span class="tag">截止 ${esc(e.due_at)}</span>` : ''}
      </div>
      ${e.note ? `<div class="ev-note">${escE(String(e.note).slice(0, 140))}</div>` : ''}
    </div>
    <div class="ev-act">
      ${e.kind === 'event' ? `<button class="btn sm" data-act="open-ev" data-id="${e.id}">详情</button>` : ''}
      <button class="btn sm ${done ? '' : 'primary'}" data-act="toggle-done" data-id="${e.id}">${done ? '撤销' : '完成'}</button>
    </div>
  </div>`;
}

/* ============================================================
   ★ 会议待办（2026-12-05）
   —— 从会议纪要里读出来的「待办」和「决策」
   —— 勾选 → 加入我的行程（幂等，导两次不会重复）
   ============================================================ */

async function renderMeetingTodo() {
  // ★ 每次进这个视图都重新读纪要（纪要是别的模块在写的，可能刚更新）
  if (!S.mtData) {
    try {
      const [td, dc] = await Promise.all([
        api('/api/meeting-todos?days_back=45'),
        api('/api/meeting-decisions?days_back=45'),
      ]);
      S.mtData = { todos: td.todos || [], decisions: dc.decisions || [], stats: td.stats || {} };
      S.mtStats = S.mtData.stats.todos || {};
      S.mtStats.decisions = (S.mtData.stats.decisions || {}).total || 0;
    } catch (e) {
      toast('读纪要失败：' + e.message, 'err');
      S.mtData = { todos: [], decisions: [], stats: {} };
    }
  }
  const D = S.mtData;
  const todos = D.todos || [];
  const decisions = D.decisions || [];
  const st = D.stats || {};
  const ts = st.todos || {};
  const ds = st.decisions || {};

  let h = '';

  // ---- 识别率如实展示 ----
  h += `<div class="card"><div class="mt-head">
    <div class="mt-head-l">
      <div class="mt-title">${iconSvg('clipboardcheck', 16, '')} 纪要抽取结果</div>
      <div class="mt-sub">${esc(ts.total || 0)} 条待办 · ${esc(ds.total || 0)} 条决策　
        有责任人 ${esc(ts.with_owner || 0)} 条（${Math.round((ts.owner_rate || 0) * 100)}%）
        有日期 ${esc(ts.with_deadline || 0)} 条（${Math.round((ts.deadline_rate || 0) * 100)}%）</div>
    </div>
    <div class="mt-head-r">
      <button class="btn sm" data-act="mt-reload"><span data-icon="refresh" data-icon-size="13"></span> 重新读取</button>
      <button class="btn sm primary" data-act="mt-import-all" ${todos.length ? '' : 'disabled'}>
        <span data-icon="plus" data-icon-size="13"></span> 全部加入行程</button>
    </div>
  </div></div>`;

  // ---- 待办 ----
  if (!todos.length) {
    h += `<div class="card"><div class="empty"><div class="empty-emoji">${iconSvg('clipboard', 30, '')}</div>
      最近的会议纪要里没读到待办。</div></div>`;
  } else {
    h += `<div class="section"><span class="section-title">待办事项</span>
      <span class="section-desc">勾选后可加入行程</span></div>`;
    h += `<div class="card"><div class="mt-list">${todos.map(mtTodoRow).join('')}</div></div>`;
  }

  // ---- 决策 ----
  if (decisions.length) {
    h += `<div class="section"><span class="section-title">决策事项</span>
      <span class="section-desc">会上拍板的事</span></div>`;
    h += `<div class="card"><div class="mt-list">${decisions.map(mtDecisionRow).join('')}</div></div>`;
  }

  // ---- 来源文件 ----
  h += `<div class="section"><span class="section-title">来源</span>
    <span class="section-desc">纪要文件与数据库</span></div>`;
  h += `<div class="card"><div class="mt-src">
    <div><span class="tag purple">数据库</span> ${esc((st.todos_by_source || {})['meeting-db'] || 0)} 条待办 ·
      ${esc((st.decisions_by_source || {})['meeting-db'] || 0)} 条决策</div>
    <div><span class="tag blue">纪要文件</span> ${esc((st.todos_by_source || {})['meeting-file'] || 0)} 条待办 ·
      ${esc((st.decisions_by_source || {})['meeting-file'] || 0)} 条决策（含外部导入的纪要）</div>
  </div></div>`;

  return h;
}

/* 一行待办 */
function mtTodoRow(t, i) {
  const owner = t.owner ? `<span class="tag">${esc(t.owner)}</span>` : '';
  const dl = t.deadline
    ? `<span class="tag blue">截止 ${esc(t.deadline)}</span>`
    : (t.deadline_raw ? `<span class="tag orange">${esc(t.deadline_raw)}</span>` : '');
  const note = t.deadline_note ? `<span class="tag orange">${esc(t.deadline_note)}</span>` : '';
  const prio = t.priority === '高' ? ' <span class="tag red">高</span>' :
              t.priority === '低' ? ' <span class="tag">低</span>' : '';
  const src = t.source === 'meeting-file' ? ' <span class="tag blue">纪要文件</span>' : '';
  const dup = (S.imported || []).includes(mtKey(t));
  return `<div class="mt-row" data-mt-idx="${i}">
    <label class="mt-check"><input type="checkbox" class="mt-pick" data-mt-idx="${i}" ${dup ? 'disabled' : ''}></label>
    <div class="mt-main">
      <div class="mt-text">${esc(t.content || t.task || '')}</div>
      <div class="mt-meta">
        ${owner}${dl}${note}${prio}${src}
        ${t.session_title ? `<span class="tag">${esc(t.session_title)}</span>` : ''}
        ${dup ? '<span class="tag green">已加入行程</span>' : ''}
      </div>
    </div>
    <div class="mt-act">
      <button class="btn sm" data-act="mt-import" data-mt-idx="${i}" ${dup ? 'disabled' : ''}>加入行程</button>
    </div>
  </div>`;
}

/* 一行决策 */
function mtDecisionRow(t) {
  const owner = t.owner ? `<span class="tag">${esc(t.owner)}</span>` : '';
  return `<div class="mt-row mt-dec">
    <div class="mt-main">
      <div class="mt-text">${esc(t.content || '')}</div>
      <div class="mt-meta">${owner}
        ${t.session_title ? `<span class="tag">${esc(t.session_title)}</span>` : ''}
      </div>
    </div>
  </div>`;
}

/* 幂等键 —— 和后端一致 */
function mtKey(t) {
  return `${t.session_id || 'file'}|${String(t.content || t.task || '').slice(0, 80)}`;
}

/* ---------------- 日历视图（★ 月历 / 周历 / 日程列表 三视图） ---------------- */
function renderCalendar() {
  const d = S.data || {};
  const byDay = d.by_day || {};
  const today = d.today || (window.V5Cal ? V5Cal.todayIso() : '');

  // 日历锚点（当前显示的月份 / 周）
  if (!S.calAnchor) S.calAnchor = today;
  const mode = S.calMode || 'month';

  // ---- 工具条：视图切换 + 前后翻页 ----
  let h = `<div class="cal-toolbar">
    <div class="cal-seg">
      <button class="${mode === 'month' ? 'on' : ''}" data-act="cal-mode" data-mode="month">月历</button>
      <button class="${mode === 'week' ? 'on' : ''}" data-act="cal-mode" data-mode="week">周历</button>
      <button class="${mode === 'list' ? 'on' : ''}" data-act="cal-mode" data-mode="list">列表</button>
    </div>
    <div class="ct-nav">
      <button class="btn sm" data-act="cal-shift" data-delta="-1">‹</button>
      <span class="ct-month" id="calLabel"></span>
      <button class="btn sm" data-act="cal-shift" data-delta="1">›</button>
      <button class="btn sm" data-act="cal-today">今天</button>
    </div>
  </div>`;

  // ---- 主体 ----
  if (mode === 'month') {
    const m = V5Cal.renderMonth({ anchor: S.calAnchor, byDay, today });
    h += `<div class="chart-card" style="padding:10px">
      ${m.html}
    </div>`;
    h += `<div class="cal-legend-line">${calLegend()}</div>`;
  } else if (mode === 'week') {
    const w = V5Cal.renderWeek({ anchor: S.calAnchor, byDay, today });
    h += `<div class="chart-card" style="padding:10px">${w.html}</div>`;
    h += `<div class="cal-legend-line">${calLegend()}</div>`;
  } else {
    h += renderCalendarList(byDay, today);
  }

  // ---- 图表区 ----
  h += `<div class="section" style="margin:16px 0 8px">
    <span class="section-title">${iconSvg('chartbar', 15, '')} 负荷分析</span>
    <span class="section-desc">未来两周的安排密度</span></div>`;
  h += `<div class="chart-split">
    <div class="chart-card">
      <div class="chart-head"><span class="chart-title">未来 14 天事件密度</span>
        <span class="chart-sub">每根柱 = 当天的安排数</span></div>
      <div class="chart" id="chDensity"></div>
    </div>
    <div class="chart-card">
      <div class="chart-head"><span class="chart-title">待办完成率</span>
        <span class="chart-sub">整体进度</span></div>
      <div class="chart" id="chTodoRing"></div>
    </div>
  </div>`;

  h += `<div class="section" style="margin:16px 0 8px">
    <span class="section-title">${iconSvg('fire', 15, '')} 连续打卡</span>
    <span class="section-desc">近 53 周的安排密度</span></div>`;
  h += `<div class="chart-card"><div id="chHeat"></div>
    <div class="chart-legend" style="margin-top:9px">
      <span class="lg-item">少</span>
      <i style="--lg:var(--ui-line)"></i>
      <i style="--lg:var(--ui-accent-soft)"></i>
      <i style="--lg:var(--ui-accent-line)"></i>
      <i style="--lg:var(--ui-accent);opacity:.7"></i>
      <i style="--lg:var(--ui-accent)"></i>
      <span class="lg-item">多</span>
      <span style="margin-left:auto;color:var(--ui-text-3)">颜色越亮 = 当天安排越多</span>
    </div></div>`;

  return h;
}

/** 列表视图（原月视图的「未来 14 天明细」） */
function renderCalendarList(byDay, today) {
  const days = Object.keys(byDay).filter(k => k >= today).sort().slice(0, 14);
  let h = '';
  if (!days.length) {
    h = `<div class="card"><div class="empty"><div class="empty-emoji">▤</div>
      这个范围没有日程。<br><span class="fs12">点右上角「同步」读一次本地日历。</span></div></div>`;
    return h;
  }
  for (const day of days) {
    const dt = new Date(day + 'T00:00:00');
    h += `<div class="section" style="margin:12px 0 6px">
      <span class="section-title">${dt.getMonth() + 1}月${dt.getDate()}日</span>
      <span class="section-desc">周${V5Cal.WEEK_CN[dt.getDay()]} · ${(byDay[day] || []).length} 项</span>
    </div><div class="card"><div class="ev-list">${(byDay[day] || []).map(evCard).join('')}</div></div>`;
  }
  return h;
}

/** 事件类型图例 */
function calLegend() {
  const st = window.V5Cal ? V5Cal.KIND_STYLE : {};
  return `<div class="chart-legend" style="margin-top:8px">
    <span class="lg-item"><i style="--lg:var(--ui-accent)"></i>日程</span>
    <span class="lg-item"><i style="--lg:var(--ui-info)"></i>待办</span>
    <span class="lg-item"><i style="--lg:var(--ui-purple)"></i>会议</span>
    <span class="lg-item"><i style="--lg:var(--ui-text-3)"></i>已完成</span>
    <span style="margin-left:auto;color:var(--ui-text-3)">点事件块看详情</span>
  </div>`;
}

/* ---------------- 待办清单 ---------------- */
function renderTodo() {
  const d = S.data || {};
  const all = (d.events || []).filter(e => e.kind === 'todo');
  const groups = {
    'overdue': all.filter(e => e.due_at && e.due_at < d.today && e.status === 'active'),
    'today': all.filter(e => e.due_at && e.due_at.slice(0, 10) === d.today && e.status === 'active'),
    'week': all.filter(e => e.due_at && e.due_at > d.today && e.due_at.slice(0, 10) <= addDays(d.today, 7) && e.status === 'active'),
    'later': all.filter(e => (!e.due_at || e.due_at > addDays(d.today, 7)) && e.status === 'active'),
    'done': all.filter(e => e.status === 'done'),
  };
  const names = {
    overdue: ['已过期', 'red'], today: ['今天到期', 'orange'],
    week: ['本周到期', 'blue'], later: ['以后 / 没定日期', ''],
    done: ['已完成', 'green'],
  };
  let h = '';
  for (const k of Object.keys(groups)) {
    const list = groups[k];
    if (!list.length) continue;
    const [nm, cls] = names[k];
    h += `<div class="section"><span class="section-title">${esc(nm)}</span>
      <span class="section-desc">${list.length} 条</span></div>
      <div class="card"><div class="ev-list">${list.map(evCard).join('')}</div></div>`;
  }
  if (!all.length) {
    h = `<div class="card"><div class="empty"><div class="empty-emoji">${iconSvg('notebook', 30, '')}</div>
      还没有待办。<br><button class="btn sm mt12" data-act="open-inbox">记一条</button></div></div>`;
  }
  return h;
}

function addDays(iso, n) {
  const d = new Date(iso + 'T00:00:00');
  d.setDate(d.getDate() + n);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

/* ---------------- 会前准备 ---------------- */
function renderPrep() {
  const d = S.data || {};
  // ★ 不只 kind='event'：系统日历里「12/8 发布会」这类会是以待办形式记的，
  //   但它恰恰是最需要准备项的那一条。
  const evs = (d.events || []).filter(e => {
    if (!(e.prep_items || []).length || e.status !== 'active') return false;
    // 我们自己生成的会后待办不需要「会前准备」
    if (String(e.title || '').startsWith('【会后】')) return false;
    // 节假日（all_day）不是会，不用准备
    if (e.all_day) return false;
    return true;
  });
  // 有确定时间的排前面（按时间近的），没时间的排后面
  evs.sort((a, b) => {
    const ta = String(a.start_at || '9999'), tb = String(b.start_at || '9999');
    const ha = ta.length >= 16 && ta < '9999', hb = tb.length >= 16 && tb < '9999';
    if (ha && !hb) return -1;
    if (!ha && hb) return 1;
    return ta.localeCompare(tb);
  });
  if (!evs.length) {
    return `<div class="card"><div class="empty"><div class="empty-emoji">${iconSvg('grid4', 30, '')}</div>
      还没有算出准备项。<br><span class="fs12">点右上角「一键同步」，会自动给每个会议算出要准备什么。</span>
    </div></div>`;
  }
  let h = `<div class="section"><span class="section-title">${iconSvg('grid4', 15, '')} 会前准备</span>
    <span class="section-desc">${evs.length} 场会要准备</span></div>`;
  for (const e of evs) {
    const t = String(e.start_at || '');
    const when = t.length >= 16 ? t.slice(5, 16).replace('T', ' ') : '未定时间';
    h += `<div class="card">
      <div class="flex gap9" style="align-items:baseline;margin-bottom:9px;flex-wrap:wrap">
        <b style="font-size:13.5px">${emoText(e.title, 13)}</b>
        <span class="tag mono">${esc(when)}</span>
        ${e.location ? `<span class="tag">${esc(e.location)}</span>` : ''}
        <span style="margin-left:auto"></span>
        <button class="btn sm" data-act="ai-prep" data-id="${e.id}">${iconSvg('bot', 13, '')} AI 具体化</button>
      </div>
      <div class="prep-list" data-prep="${e.id}">
        ${(e.prep_items || []).map((p, i) => `
          <div class="prep-item">
            <div class="prep-check" data-act="prep-check" data-id="${e.id}" data-idx="${i}"></div>
            <div class="prep-text">
              <div class="prep-name">${esc(p.item)}</div>
              <div class="prep-why">${escE(p.why || '')}</div>
            </div>
          </div>`).join('')}
      </div>
    </div>`;
  }
  return h;
}

/* ---------------- 智能提醒 ---------------- */
function renderRemind() {
  const d = S.data || {};
  const rems = d.reminders || [];
  let h = `<div class="section"><span class="section-title">${iconSvg('alarm', 15, '')} 待触发提醒</span>
    <span class="section-desc">${rems.length} 条</span></div>`;
  if (!rems.length) {
    h += `<div class="card"><div class="empty"><div class="empty-emoji">${iconSvg('alarm', 30, '')}</div>
      暂无提醒。<br><span class="fs12">同步后会按「出发时间 / 准备时长 / 优先级」自动排提醒。</span></div></div>`;
  } else {
    h += `<div class="rem-list">`;
    for (const r of rems) {
      h += `<div class="rem">
        <div class="rem-main" style="flex:1;min-width:0">
          <div class="rem-title">${emoText(r.title || '（事件已删除）', 13)}</div>
          <div class="rem-when">${iconSvg('alarm', 12, '')} ${esc(String(r.fire_at || '').replace('T', ' ').slice(5, 16))}</div>
          <div class="rem-reason">${escE(r.reason || '')}</div>
        </div>
        <button class="btn sm" data-act="dismiss-rem" data-id="${r.id}">知道了</button>
      </div>`;
    }
    h += `</div>`;
  }
  return h;
}

/* ---------------- 联系人 ---------------- */
function renderContact() {
  const d = S.data || {};
  const cs = d.contacts || [];
  let h = `<div class="section"><span class="section-title">${iconSvg('users', 15, '')} 联系人 / 亲戚</span>
    <span class="section-desc">日程里出现的人</span>
    <div class="section-action"><button class="btn sm" data-act="add-contact">+ 新增</button></div>
    </div>`;
  if (!cs.length) {
    h += `<div class="card"><div class="empty"><div class="empty-emoji">${iconSvg('users', 30, '')}</div>
      还没有联系人。<br><span class="fs12">记下关系、生日、忌口，日程里提到他们时会自动带上这些信息。</span>
    </div></div>`;
  } else {
    h += `<div class="card">`;
    for (const c of cs) {
      h += `<div class="row">
        <div style="flex:0 0 34px;height:34px;border-radius:10px;display:grid;place-items:center;
          background:var(--accent-soft);border:1px solid rgba(155,215,122,.28);font-size:13px;font-weight:700;color:var(--accent)">
          ${esc(String(c.name || '?').slice(0, 1))}</div>
        <div style="flex:1;min-width:0">
          <div style="font-size:13px;font-weight:600">${esc(c.name)}
            ${c.relation ? `<span class="tag green">${esc(c.relation)}</span>` : ''}</div>
          <div class="fs11 muted">${esc(c.org || '')}${c.birthdays ? ' · 生日 ' + esc(c.birthdays) : ''}</div>
          ${c.note ? `<div class="fs11 muted" style="margin-top:2px">${escE(c.note)}</div>` : ''}
          ${c.likes ? `<div class="fs11 muted">喜好：${esc(c.likes)}</div>` : ''}
        </div>
        <button class="btn sm" data-act="edit-contact" data-id="${c.id}">编辑</button>
        <button class="btn sm danger" data-act="del-contact" data-id="${c.id}">删</button>
      </div>`;
    }
    h += `</div>`;
  }
  return h;
}

/* ---------------- 数据来源 ---------------- */
async function renderSource() {
  const s = S.stats || {};
  const d = S.data || {};
  const srcs = s.sources || {};
  /* ★ 2026-12-06：模块设置（自动同步开关 / 常驻城市）—— 读一次缓存住 */
  if (!S.schedSettings) {
    try { S.schedSettings = await api('/api/settings/schedule'); }
    catch (e) { S.schedSettings = { autosync: true, home_city: '' }; }
  }
  const cfg = S.schedSettings || {};
  const names = {
    calendar: ['本地日历 App', '系统「日历」里的真实事件', 'blue'],
    meeting: ['会议纪要', '会议录音模块提炼的行动项', 'purple'],
    inbox: ['口述 / 截图', 'AI 解析我同步的内容', 'green'],
    manual: ['手动指令', '我直接录的', ''],
  };
  let h = `<div class="section"><span class="section-title">${iconSvg('swap', 15, '')} 数据来源</span>
    <span class="section-desc">每条日程都记得出处</span></div>`;
  h += `<div class="src-grid">`;
  for (const k of Object.keys(names)) {
    const [nm, ds, cls] = names[k];
    h += `<div class="src-card">
      <div class="src-n">${srcs[k] || 0}</div>
      <div class="src-k"><span class="tag ${cls}">${esc(nm)}</span></div>
      <div class="fs11 muted" style="margin-top:5px">${esc(ds)}</div>
    </div>`;
  }
  h += `</div>`;

  /* ★ 2026-12-06：自动同步设置卡 */
  h += `<div class="section"><span class="section-title">${iconSvg('refresh', 15, '')} 启动自动同步</span>
    <span class="section-desc">服务启动时后台拉日历 + 纪要，AI 分诊后写入</span></div>
    <div class="card">
      <div class="row">
        <div class="row-label">自动同步</div>
        <div class="row-value"><button class="btn sm ${cfg.autosync ? 'primary' : ''}" data-act="toggle-autosync">${cfg.autosync ? '已开启' : '已关闭'}</button></div>
      </div>
      <div class="row">
        <div class="row-label">常驻城市</div>
        <div class="row-value" style="display:flex;gap:8px;align-items:center">
          <input class="input sm" id="homeCityInput" value="${esc(cfg.home_city || '')}" placeholder="青岛" style="width:120px">
          <button class="btn sm" data-act="save-home-city">保存</button>
        </div>
      </div>
      <div class="fs11 muted" style="margin-top:6px">出差识别用：目的地与常驻城市不同 → 标记为可能出差。20 分钟内已同步过则启动时跳过（防抖）。</div>
    </div>`;

  h += `<div class="section"><span class="section-title">同步记录</span></div><div class="card">`;
  const logs = d.sync_log || [];
  if (!logs.length) {
    h += `<div class="muted fs12">还没有同步记录</div>`;
  } else {
    for (const l of logs) {
      h += `<div class="row">
        <div class="row-label">${esc({ calendar: '本地日历', meeting: '会议纪要', autosync: '启动自动同步', 'dedupe-apply': '存量去重' }[l.source] || l.source)}</div>
        <div class="row-value fs12">新增 ${l.added} · 更新 ${l.updated}
          <span class="muted fs11 mono">${esc(String(l.finished_at || '').slice(5, 16))}</span></div>
      </div>`;
    }
  }
  h += `</div>`;

  h += `<div class="section"><span class="section-title">会议纪要源</span>
    <span class="section-desc">来自会议录音模块</span></div><div class="card">`;
  h += `<div class="row"><div class="row-label">已连接</div>
    <div class="row-value">会议录音模块的 ${s.todos || 0} 条纪要待办已可随时同步</div></div>`;
  h += `</div>`;
  return h;
}

// ================================================================
// 交互
// ================================================================
function wireContent() {
  $$('#content [data-act]').forEach(el => {
    el.onclick = () => onAction(el.dataset.act, el);
  });
  wireCalendar();
  mountCharts();
}

/* ---------------- 日历交互：翻页 / 切视图 / 拖拽改期 ---------------- */
function wireCalendar() {
  // 标签（月份 / 周范围）
  const lab = $('#calLabel');
  if (lab) {
    const mode = S.calMode || 'month';
    const a = V5Cal.parseIso(S.calAnchor || V5Cal.todayIso());
    if (mode === 'month') {
      lab.textContent = `${a.getFullYear()} 年 ${a.getMonth() + 1} 月`;
    } else if (mode === 'week') {
      const dow = (a.getDay() + 6) % 7;
      const mon = V5Cal.addDays(S.calAnchor, -dow);
      const sun = V5Cal.addDays(mon, 6);
      const m1 = V5Cal.parseIso(mon), m2 = V5Cal.parseIso(sun);
      lab.textContent = `${m1.getMonth() + 1}/${m1.getDate()} – ${m2.getMonth() + 1}/${m2.getDate()}`;
    } else {
      lab.textContent = '列表视图';
    }
  }

  // 点事件块 → 详情
  $$('#content [data-cal-ev]').forEach(el => {
    el.onclick = (e) => {
      e.stopPropagation();
      openEvent(el.dataset.calEv);
    };
  });

  // 「+N 更多」→ 切到列表视图
  $$('#content [data-cal-more]').forEach(el => {
    el.onclick = (e) => {
      e.stopPropagation();
      S.calMode = 'list';
      render();
    };
  });

  // 拖拽改期（周历 & 月历都支持）
  enableDragReschedule();

  // 周历默认滚到有内容的时段（早上 7 点），不要一上来就看到凌晨
  const wk = $('#content [data-week-scroll]');
  if (wk) {
    const body = wk.querySelector('.cal-week-body');
    if (body) {
      const hour = parseInt(wk.dataset.weekScroll || '7', 10);
      body.scrollTop = Math.max(0, (hour - 1) * 42);
    }
  }
}

/**
 * 拖拽改期：把事件块拖到另一个日期格 → PATCH /api/events/{id}
 * 后端有 update 接口（PATCH /api/events/{eid}），所以是真改期，不是假动作。
 */
function enableDragReschedule() {
  const sources = $$('#content [data-cal-ev]');
  if (!sources.length) return;

  sources.forEach(src => {
    src.setAttribute('draggable', 'true');
    src.ondragstart = (e) => {
      const id = src.dataset.calEv;
      S.dragId = id;
      src.classList.add('dragging');
      e.dataTransfer.effectAllowed = 'move';
      try { e.dataTransfer.setData('text/plain', String(id)); } catch (err) {}
      // 周历里拖到某一列 → 记下目标列的日期
      const col = src.closest('.cw-col');
      S.dragFromCol = col ? col.dataset.date : (src.closest('.cal-cell') || {}).dataset?.date || '';
    };
    src.ondragend = () => {
      src.classList.remove('dragging');
      S.dragId = null; S.dragFromCol = '';
      $$('#content .drop').forEach(c => c.classList.remove('drop'));
    };
  });

  // 月历：日期格
  $$('#content .cal-cell').forEach(cell => {
    cell.ondragover = (e) => {
      if (!S.dragId) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = 'move';
      cell.classList.add('drop');
    };
    cell.ondragleave = () => cell.classList.remove('drop');
    cell.ondrop = (e) => {
      e.preventDefault();
      cell.classList.remove('drop');
      const id = S.dragId || (e.dataTransfer && e.dataTransfer.getData('text/plain'));
      if (id) dropOnDate(id, cell.dataset.date);
    };
  });

  // 周历：列
  $$('#content .cw-col').forEach(col => {
    col.ondragover = (e) => {
      if (!S.dragId) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = 'move';
      col.classList.add('drop');
    };
    col.ondragleave = () => col.classList.remove('drop');
    col.ondrop = (e) => {
      e.preventDefault();
      col.classList.remove('drop');
      const id = S.dragId || (e.dataTransfer && e.dataTransfer.getData('text/plain'));
      if (id) dropOnDate(id, col.dataset.date);
    };
  });
}

/** 把事件挪到新日期（保持原时长，改 start_at / due_at） */
async function dropOnDate(id, date) {
  const ev = (S.data?.events || []).find(e => String(e.id) === String(id));
  if (!ev || !date) return;
  const oldDate = V5Cal.eventDate(ev);
  if (oldDate === date) return;

  const t = V5Cal.eventTime(ev);
  const payload = { ...ev, start_at: t ? `${date}T${t}` : '', due_at: date };
  try {
    toast('改期中…');
    await api(`/api/events/${id}`, { method: 'PATCH', body: payload });
    toast(`已改到 ${date}`, 'ok');
    await load();
  } catch (e) {
    toast('改期失败：' + e.message, 'err');
  }
}

/* ---------------- 图表挂载 ---------------- */
function mountCharts() {
  if (!window.V5Chart) return;
  const d = S.data || {};
  const byDay = d.by_day || {};
  const today = d.today || V5Cal.todayIso();

  const dens = $('#chDensity');
  if (dens) V5Cal.densityBar(dens, byDay, today);

  const ring = $('#chTodoRing');
  if (ring) {
    const evs = d.events || [];
    const todos = evs.filter(e => e.kind === 'todo');
    V5Cal.todoRing(ring, {
      total: todos.length,
      done: todos.filter(e => e.status === 'done').length,
      active: todos.filter(e => e.status !== 'done').length,
    });
  }

  const heat = $('#chHeat');
  if (heat) {
    // 统计过去 53 周每天的事件数
    const days = [];
    const start = V5Cal.addDays(today, -370);
    for (let i = 0; i <= 370; i++) days.push(V5Cal.addDays(start, i));
    V5Cal.streakHeat(heat, days.map(dk => {
      const items = byDay[dk] || [];
      return items.length ? dk : null;
    }).filter(Boolean));
  }
}

async function onAction(act, el) {
  const id = el.dataset.id;
  switch (act) {
    case 'open-ev': openEvent(id); break;
    case 'toggle-done': {
      const ev = (S.data.events || []).find(e => String(e.id) === String(id));
      const st = ev && ev.status === 'done' ? 'active' : 'done';
      await api(`/api/events/${id}/status`, { method: 'POST', body: { status: st } });
      await load();
      break;
    }
    case 'open-inbox': openInbox(); break;
    /* ---- 2026-12-06：自动同步开关 / 常驻城市 ---- */
    case 'toggle-autosync': {
      const next = !(S.schedSettings && S.schedSettings.autosync);
      try {
        const r = await api('/api/settings/schedule', { method: 'POST', body: { autosync: next } });
        S.schedSettings = Object.assign({}, S.schedSettings, r);
        toast(next ? '启动自动同步已开启' : '启动自动同步已关闭', 'ok');
        render();
      } catch (e) { toast('设置失败：' + e.message, 'err'); }
      break;
    }
    case 'save-home-city': {
      const v = ($('#homeCityInput') || {}).value || '';
      try {
        const r = await api('/api/settings/schedule', { method: 'POST', body: { home_city: v.trim() } });
        S.schedSettings = Object.assign({}, S.schedSettings, r);
        toast('常驻城市已保存：' + (r.home_city || ''), 'ok');
      } catch (e) { toast('保存失败：' + e.message, 'err'); }
      break;
    }
    /* ---- 会议待办：导入到日程（幂等） ---- */
    case 'mt-reload': {
      S.mtData = null;
      await loadMtTodos();
      render();
      toast('已重新读取纪要', 'ok');
      break;
    }
    case 'mt-import': {
      const i = Number(el.dataset.mtIdx);
      const t = (S.mtData && S.mtData.todos || [])[i];
      if (!t) break;
      await importMtTodos([t]);
      break;
    }
    case 'mt-import-all': {
      // ★ 只导**勾选的**；一个没勾 → 导全部（按钮的语义是「全选」）。
      const checked = $$('#content .mt-pick:checked').map(c => c.dataset.mtIdx);
      const all = (S.mtData && S.mtData.todos || []).map((_, i) => i);
      const idxs = checked.length ? checked : all;
      const list = idxs.map(i => (S.mtData.todos || [])[i]).filter(Boolean);
      if (!list.length) { toast('没有可导入的待办', 'err'); break; }
      await importMtTodos(list);
      break;
    }
    case 'cal-mode': {
      S.calMode = el.dataset.mode || 'month';
      render();
      break;
    }
    case 'cal-shift': {
      const delta = parseInt(el.dataset.delta || '0', 10);
      const mode = S.calMode || 'month';
      if (mode === 'month') {
        const a = V5Cal.parseIso(S.calAnchor);
        a.setMonth(a.getMonth() + delta);
        S.calAnchor = V5Cal.iso(a);
      } else if (mode === 'week') {
        S.calAnchor = V5Cal.addDays(S.calAnchor, delta * 7);
      }
      render();
      break;
    }
    case 'cal-today': {
      S.calAnchor = (S.data && S.data.today) || V5Cal.todayIso();
      render();
      break;
    }
    case 'search': doSearch(); break;
    case 'search-clear': {
      S.searchQ = '';
      if ($('#searchInput')) $('#searchInput').value = '';
      render();
      break;
    }
    case 'briefing': genBriefing(); break;
    case 'prep-check': {
      el.classList.toggle('on');
      break;
    }
    case 'ai-prep': {
      // ★ 2026-12-04：改用 runAiPrep（进度条 + 恢复按钮状态）
      await runAiPrep(id, el, { text: 'AI 正在根据会议内容生成准备项…' });
      break;
    }
    case 'dismiss-rem':
      await api(`/api/reminders/${id}/dismiss`, { method: 'POST' });
      await load();
      break;
    case 'add-contact': openContact(null); break;
    case 'edit-contact': {
      const c = (S.data.contacts || []).find(x => String(x.id) === String(id));
      openContact(c);
      break;
    }
    case 'del-contact':
      if (confirm('确定删除这个联系人？')) {
        await api(`/api/contacts/${id}`, { method: 'DELETE' });
        await load();
      }
      break;
  }
}

/* ---------------- 事件详情 ---------------- */
async function openEvent(id) {
  const ev = (S.data.events || []).find(e => String(e.id) === String(id));
  if (!ev) return;
  const links = [];
  try {
    const r = await api(`/api/links?event_id=${id}`);
    links.push(...(r.items || []));
  } catch (e) {}

  const prep = ev.prep_items || [];
  let h = `<div class="row"><div class="row-label">时间</div>
    <div class="row-value">${esc(String(ev.start_at || '未定').replace('T', ' '))}
    ${ev.end_at ? ' → ' + esc(ev.end_at.replace('T', ' ')) : ''}</div></div>`;
  h += `<div class="row"><div class="row-label">地点</div><div class="row-value">${esc(ev.location || '—')}</div></div>`;
  h += `<div class="row"><div class="row-label">负责人</div><div class="row-value">${esc(ev.owner || '—')}</div></div>`;
  h += `<div class="row"><div class="row-label">来源</div><div class="row-value">
    <span class="tag">${esc({ calendar: '本地日历', meeting: '会议纪要', inbox: 'AI解析', manual: '手动' }[ev.source] || ev.source)}</span>
    ${ev.source_ref ? `<span class="muted fs11">${esc(ev.source_ref)}</span>` : ''}</div></div>`;
  if (ev.note) h += `<div class="row"><div class="row-label">说明</div>
    <div class="row-value fs12">${escE(ev.note)}</div></div>`;

  if (prep.length) {
    h += `<div class="section" style="margin:14px 0 7px"><span class="section-title">会前准备</span></div>
      <div class="prep-list">${prep.map((p, i) => `
        <div class="prep-item">
          <div class="prep-check"></div>
          <div class="prep-text">
            <div class="prep-name">${esc(p.item)}</div>
            <div class="prep-why">${escE(p.why || '')}</div>
          </div>
        </div>`).join('')}</div>`;
  }

  if (links.length) {
    h += `<div class="section" style="margin:14px 0 7px"><span class="section-title">智能关联</span></div>`;
    for (const l of links) {
      h += `<div class="link">
        <div class="link-arrow">${l.kind === 'prep' ? '→' : l.kind === 'follow' ? '←' : '↔'}</div>
        <div class="link-body">
          <div class="fs12"><b>${esc(l.from_title || '')}</b> ${l.kind === 'prep' ? '要赶在' : '会后接'} <b>${esc(l.to_title || '')}</b></div>
          <div class="link-reason">${escE(l.reason || '')}</div>
        </div>
        <button class="btn sm" data-act="dismiss-link" data-id="${l.id}">忽略</button>
      </div>`;
    }
  }

  openModal(ev.title, h, `
    <button class="btn" data-act="close">关闭</button>
    <button class="btn" data-act="ai-prep2" data-id="${id}">${iconSvg('bot', 13, '')} AI 具体化准备项</button>
    <button class="btn primary" data-act="close">完成</button>
  `);
  // 弹层里的按钮
  $$('#modalFoot [data-act]').forEach(b => {
    b.onclick = async () => {
      const a = b.dataset.act;
      if (a === 'close') closeModal();
      if (a === 'ai-prep2') {
        // ★★ 2026-12-04：**不关弹层**（原来 closeModal() → 用户「跑完就退出」）
        //   → 就地把准备项重画 + 标「AI 已具体化」+ 高亮
        await runAiPrep(id, b, {
          text: 'AI 正在根据会议内容生成准备项…',
          host: $('#modalBody'),
          onDone: async (r) => {
            const ev = (S.data && S.data.events || []).find(x => String(x.id) === String(id));
            repaintPrepInModal(ev, r.prep || [], true);
            // 背景数据也更新（列表页下次渲染就是新的）
            if (ev) ev.prep_items = r.prep || [];
            await load();
            // load() 之后弹层还在（load 只换 #content），把按钮恢复
            b.disabled = false;
            b.innerHTML = iconSvg('bot', 13, '') + ' 重新具体化';
          },
        });
      }
      if (a === 'dismiss-link') {
        await api(`/api/links/${b.dataset.id}/dismiss`, { method: 'POST' });
        closeModal(); await load();
      }
    };
  });
}

/* ---------------- 指令箱 ---------------- */
function openInbox() {
  openModal('记一条 / 传截图', `
    <div class="field">
      <label class="field-label">说点什么（自然语言就行）</label>
      <textarea class="textarea" id="ibText" rows="4"
        placeholder="例：明天下午三点跟老张碰个面，地点在深圳办公室，记得带 M30 的样机和方案"></textarea>
      <div class="field-hint">AI 会把它拆成结构化的日程/待办给你确认，再决定要不要加进来。</div>
    </div>
    <div class="field mt12">
      <label class="field-label">或者传一张截图（聊天记录 / 白板 / 便签）</label>
      <input type="file" id="ibFile" accept="image/*">
    </div>
    <div id="ibPreview" class="mt12"></div>
  `, `
    <button class="btn" data-act="close">取消</button>
    <button class="btn primary" data-act="ib-parse">AI 解析</button>
  `);

  $('#ibFile').onchange = (e) => {
    const f = e.target.files[0];
    if (f) {
      $('#ibPreview').innerHTML =
        `<img src="${URL.createObjectURL(f)}" style="max-width:100%;max-height:220px;border-radius:9px;border:1px solid var(--line)">`;
    }
  };

  $$('#modalFoot [data-act]').forEach(b => {
    b.onclick = async () => {
      if (b.dataset.act === 'close') return closeModal();
      if (b.dataset.act === 'ib-parse') {
        const text = $('#ibText').value.trim();
        const file = $('#ibFile').files[0];
        if (!text && !file) return toast('先写点内容或选张图', 'err');
        b.disabled = true; b.textContent = 'AI 解析中…';
        try {
          let image = null;
          if (file) {
            const buf = await file.arrayBuffer();
            const b64 = btoa(String.fromCharCode(...new Uint8Array(buf)));
            image = {
              type: file.type || 'image/png',
              data: 'data:' + (file.type || 'image/png') + ';base64,' + b64,
            };
          }
          const r = await api('/api/inbox/parse', { method: 'POST', body: { text, image } });
          showParsed(r);
        } catch (e) {
          toast('解析失败：' + e.message, 'err');
          b.disabled = false; b.textContent = 'AI 解析';
        }
      }
    };
  });
}

function showParsed(r) {
  const items = r.items || [];
  if (!items.length) {
    $('#ibPreview').innerHTML = `<div class="muted fs12">AI 没解析出内容。换个说法试试？</div>`;
    return;
  }
  let h = `<div class="section" style="margin:14px 0 7px">
    <span class="section-title">解析结果</span>
    <span class="section-desc">${items.length} 条 · 确认后加入</span></div>`;
  items.forEach((it, i) => {
    h += `<div class="prep-item" style="align-items:flex-start">
      <div class="prep-check on" data-idx="${i}"></div>
      <div class="prep-text">
        <div class="prep-name"><b>${esc(it.title)}</b>
          <span class="tag ${it.kind === 'event' ? 'green' : 'blue'}">${it.kind === 'event' ? '日程' : '待办'}</span></div>
        <div class="prep-why">
          ${it.start_at ? '时间 ' + esc(it.start_at.replace('T', ' ')) : ''}
          ${it.due_at ? ' · 截止 ' + esc(it.due_at) : ''}
          ${it.location ? ' · ' + esc(it.location) : ''}
          ${it.owner ? ' · 负责 ' + esc(it.owner) : ''}
        </div>
        ${it.note ? `<div class="fs11 muted" style="margin-top:3px">${escE(it.note)}</div>` : ''}
      </div>
    </div>`;
  });
  h += `<div class="fs11 muted mt12">由 ${esc(r.provider || 'AI')} 解析${r.model ? ' · ' + esc(r.model) : ''}</div>`;
  $('#ibPreview').innerHTML = h;

  $$('#ibPreview .prep-check').forEach(c => {
    c.onclick = () => c.classList.toggle('on');
  });

  const foot = $('#modalFoot');
  foot.innerHTML = `<button class="btn" data-act="close">取消</button>
    <button class="btn primary" data-act="ib-apply">加入日程</button>`;
  $$('#modalFoot [data-act]').forEach(b => {
    b.onclick = async () => {
      if (b.dataset.act === 'close') return closeModal();
      if (b.dataset.act === 'ib-apply') {
        const picked = items.filter((_, i) => {
          const c = $(`#ibPreview .prep-check[data-idx="${i}"]`);
          return c && c.classList.contains('on');
        });
        if (!picked.length) return toast('至少选一条', 'err');
        b.disabled = true; b.textContent = '保存中…';
        try {
          const rr = await api('/api/inbox/apply', { method: 'POST', body: { items: picked } });
          toast(`已加入 ${rr.added} 条`, 'ok');
          closeModal(); await load();
        } catch (e) {
          toast('保存失败：' + e.message, 'err');
          b.disabled = false; b.textContent = '加入日程';
        }
      }
    };
  });
}

/* ---------------- 联系人编辑 ---------------- */
function openContact(c) {
  c = c || {};
  openModal(c.id ? '编辑联系人' : '新增联系人', `
    <div class="form-grid">
      <div class="field"><label class="field-label">姓名 *</label>
        <input class="input" id="cName" value="${esc(c.name || '')}"></div>
      <div class="field"><label class="field-label">关系</label>
        <input class="input" id="cRel" value="${esc(c.relation || '')}" placeholder="母亲 / 同事 / 客户"></div>
      <div class="field"><label class="field-label">单位</label>
        <input class="input" id="cOrg" value="${esc(c.org || '')}"></div>
      <div class="field"><label class="field-label">电话</label>
        <input class="input" id="cPhone" value="${esc(c.phone || '')}"></div>
      <div class="field"><label class="field-label">生日（MM-DD）</label>
        <input class="input" id="cBd" value="${esc(c.birthdays || '')}" placeholder="03-15"></div>
      <div class="field"><label class="field-label">喜好</label>
        <input class="input" id="cLikes" value="${esc(c.likes || '')}" placeholder="爱喝茶 / 不吃辣"></div>
      <div class="field full"><label class="field-label">备注</label>
        <textarea class="textarea" id="cNote" rows="2">${escE(c.note || '')}</textarea></div>
    </div>
  `, `<button class="btn" data-act="close">取消</button>
      <button class="btn primary" data-act="c-save">保存</button>`);

  $$('#modalFoot [data-act]').forEach(b => {
    b.onclick = async () => {
      if (b.dataset.act === 'close') return closeModal();
      if (b.dataset.act === 'c-save') {
        const name = $('#cName').value.trim();
        if (!name) return toast('姓名不能为空', 'err');
        const body = {
          name, relation: $('#cRel').value.trim(), org: $('#cOrg').value.trim(),
          phone: $('#cPhone').value.trim(), birthdays: $('#cBd').value.trim(),
          likes: $('#cLikes').value.trim(), note: $('#cNote').value.trim(),
        };
        try {
          await api('/api/contacts', { method: 'POST', body });
          toast('已保存', 'ok');
          closeModal(); await load();
        } catch (e) { toast('保存失败：' + e.message, 'err'); }
      }
    };
  });
}

/* ---------------- AI 简报 ---------------- */
async function genBriefing() {
  const box = $('#briefBox');
  if (!box) return;
  // ★ 2026-12-04：改成**流式**（原来是等 5~10 秒白屏，只显示「AI 正在梳理…」）
  //   → 用户以为是骗人的功能。→ 逐段吐字，第一秒就有内容。
  box.innerHTML = `<div class="ai-box">
    <div class="ai-who">AI 行程管家</div>
    <div class="ai-text" id="briefText"><span class="muted">正在梳理今天…</span></div>
  </div>`;
  const textEl = $('#briefText');
  let acc = '';
  try {
    const handle = await V5AI.stream(document.body, {
      url: '/api/ai/briefing/stream',
      payload: { days: 1 },
      onChunk: (piece, all) => {
        acc = all;
        V5AI.render(textEl, all, { markdown: md2html });
      },
      onDone: () => {
        V5AI.render(textEl, acc, { markdown: md2html, cursor: false });
      },
      onError: (msg) => {
        V5AI.render(textEl, acc || ('生成失败：' + msg), { markdown: md2html, cursor: false });
      },
    });
    await handle.done;
  } catch (e) {
    V5AI.render(textEl, acc || ('生成失败：' + e.message), { markdown: md2html, cursor: false });
  }
}

// ================================================================
// 弹层
// ================================================================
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

// ================================================================
// 启动
// ================================================================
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
  $('#btnSync').onclick = doSync;
  $('#btnInbox').onclick = openInbox;
  $('#modalClose').onclick = closeModal;
  $('#modal').querySelector('.modal-bg').onclick = closeModal;
  $('#askInput').onkeydown = (e) => { if (e.key === 'Enter') askAI(); };
  $('#btnAsk').onclick = askAI;
  // 搜索
  const si = $('#searchInput');
  if (si) {
    si.onkeydown = (e) => { if (e.key === 'Enter') doSearch(); };
    si.oninput = () => {
      const cl = $('#searchClear');
      if (cl) cl.hidden = !si.value;
    };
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
  // ★ 2026-12-03：打开页面静默自动同步（数据超过 30 分钟没更新才跑）
  autoSyncOnce();
}

/* ★ 流式 AI 问答（逐字渲染 + 停止按钮）—— 统一组件 v5-ai.js */
async function askAI() {
  const q = $('#askInput').value.trim();
  if (!q) return toast('先写个问题', 'err');
  openModal('AI 回答', `<div class="ai-box">
    <div class="ai-text" id="streamText"></div>
    <div class="v5ai-bar" id="streamBar"></div>
  </div>`, '');
  const textEl = $('#streamText');
  const barEl = $('#streamBar');
  const think = V5AI.thinking('正在结合你的日程思考…');
  textEl.appendChild(think);

  let handle = null;
  let acc = '';
  const stop = V5AI.stopButton(() => { if (handle) handle.abort(); });
  barEl.appendChild(stop);

  try {
    handle = await V5AI.stream(document.body, {
      url: '/api/ai/ask/stream',
      payload: { question: q, days: 14 },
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

document.addEventListener('DOMContentLoaded', boot);

/* ============================================================
   v5 · 背景初始化
   ============================================================ */
(function () {
  if (!window.V5) return;
  V5.init({
    bg: '/assets/bg-schedule.jpg',
    accent: '#9BD77A',
    scrim: 0.34, bright: 0.90, sat: 0.80,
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


/* ============================================================
   会议待办 —— 读纪要 / 导入日程
   ============================================================ */

async function loadMtTodos() {
  try {
    const [td, dc] = await Promise.all([
      api('/api/meeting-todos?days_back=45'),
      api('/api/meeting-decisions?days_back=45'),
    ]);
    S.mtData = { todos: td.todos || [], decisions: dc.decisions || [], stats: td.stats || {} };
    S.mtStats = S.mtData.stats.todos || {};
    S.mtStats.decisions = (S.mtData.stats.decisions || {}).total || 0;
  } catch (e) {
    S.mtData = { todos: [], decisions: [], stats: {} };
  }
  return S.mtData;
}

/* 把选中的纪要待办写进日程（后端保证幂等） */
async function importMtTodos(list) {
  if (!list || !list.length) return;
  const payload = {
    session_id: list[0].session_id || null,
    todos: list.map(t => ({
      task: t.content || t.task || '',
      owner: t.owner || '',
      deadline: t.deadline || '',
      deadline_raw: t.deadline_raw || '',
      deadline_note: t.deadline_note || '',
      priority: t.priority || '中',
      session_title: t.session_title || '',
      session_date: t.session_date || '',
    })),
  };
  try {
    const r = await api('/api/schedule/import-meeting-todos', { method: 'POST', body: payload });
    S.imported = S.imported || [];
    list.forEach(t => S.imported.push(mtKey(t)));
    const n = r.added || 0;
    const sk = r.skipped || 0;
    toast(n ? `已加入行程 ${n} 条${sk ? `（${sk} 条之前已导入，跳过）` : ''}` : '这些待办已经在行程里了', n ? 'ok' : '');
    await load();
  } catch (e) {
    toast('加入行程失败：' + e.message, 'err');
  }
}
