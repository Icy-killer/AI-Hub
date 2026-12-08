/* ============================================================
   健康医疗 · 前端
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
   静态 HTML 里的图标用 `data-icon="key"` 占位，这里统一填 SVG。
   动态内容（模板字符串）直接调 iconSvg(key, size)。
   ★ 图标用 currentColor 描边 → 明暗主题自动适配。
   ============================================================ */
function paintStaticIcons() {
  if (typeof iconSvg !== 'function') return;
  document.querySelectorAll('[data-icon]').forEach(el => {
    if (el.querySelector('svg')) return;
    const size = Number(el.dataset.iconSize || 15);
    el.innerHTML = iconSvg(el.dataset.icon, size);
  });
}

/* ★ 后端下发的 emoji（角色头像 / 四象限 / 快照问题…）在渲染处换成扁平 SVG。
   后端 .py 不动 —— 数据保持原样，只改前端呈现。 */
function emoSvg(emoji, size, cls) {
  if (typeof iconSvg !== 'function') return '';
  if (!emoji) return '';
  return iconSvg(iconKeyFromEmoji(emoji), size || 15, cls || '');
}

const S = {
  view: 'chat',
  meta: null,
  memberId: 0,
  roleKey: '',
  sessionId: '',
  messages: [],          // {type:'user'|'doc', text, role, skills, redflags, structured, snapshot}
  assessment: null,
  team: null,
  plan: null,
  plans: [],
  metrics: [],
  exams: [],
  medications: [],
  tasks: [],
  prescriptions: [],
  skills: [],
  quickAsk: true,
  // ★ 新增
  lifestyle: null,       // 四象限生活化总览
  weightPlan: null,      // 体重计划
  smallMultiples: [],    // 小倍数图表数据
  documents: [],         // 上传的医疗资料
  meals: [],             // 饮食记录
  logSpecs: [],          // 可记录的连续指标
  templates: [],         // 标准回复模板
  roleKeys: [],          // ★ 多选的角色
  // ★ 2026-12-03：智能分流 —— 后端按问题自动决定会诊角色
  autoTeam: [],          // [{key,name,emoji,title,reason,primary}]
  routing: false,        // 分流中
  // ★ 2026-12-02：历史会话（GET /api/chat/history 之前是孤儿路由）
  sessions: [],          // [{session_id,title,n,last_at,role_name}]
  historyOpen: false,    // 历史面板是否展开
  loading: false,
  loadingText: '',
  error: '',
  // ★ 2026-12-06：健康总览合并（原「健康总览」+「指标趋势」= 一个入口）
  ovTab: 'summary',      // summary / trend / plan（总览的内嵌分段）
  overview: null,        // /api/overview 的完整返回
  wellness: null,        // 康养方案（吃饭 + 运动）
  wellnessTasks: [],     // 康养方案的打卡项
  quickSpecs: [],        // 快捷录入的指标元信息
  quickEcho: [],         // 快捷录入的最新值回显
  aiSummary: null,       // AI 解读 {loading,text,model,disclaimer,error}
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
  setTimeout(() => { el.style.opacity = '0'; setTimeout(() => el.remove(), 260); }, 3800);
}

// ================================================================
// 加载
// ================================================================
async function load() {
  try {
    S.meta = await api('/api/meta');
    S.skills = S.meta.skills;
    // 选成员
    const ms = S.meta.members || [];
    if (!S.memberId && ms.length) S.memberId = ms[0].id;
    renderMemberSelect();
    renderRoleSelect();
    // ★ 标准回复模板（一次拉，全局用）
    try {
      S.templates = (await api('/api/templates')).items || [];
    } catch (e) { S.templates = []; }
    await loadView();
  } catch (e) {
    toast('加载失败：' + e.message, 'err');
  }
}

async function loadView() {
  S.loading = true;
  S.loadingText = '正在加载…';
  S.error = '';
  try {
    const mid = S.memberId;
    if (S.view === 'chat') {
      // ★ 2026-12-02：历史会话列表（异步补，不阻塞首屏）
      loadSessions().then(() => { if (S.view === 'chat') render(); });
    }
    if (S.view === 'dash') {
      /* ★ 2026-12-06：健康总览 —— 一次拉齐（总览 + 趋势 + 康养方案），
         避免两个平级 tab 各拉一遍各说各的。 */
      const [ov, team, docs, tasks, qspec, logs, assess, mets] = await Promise.all([
        api('/api/overview?member_id=' + mid).catch(() => null),
        api('/api/team?member_id=' + mid).catch(() => null),
        api('/api/documents?member_id=' + mid).catch(() => ({ items: [] })),
        api('/api/tasks?member_id=' + mid).catch(() => ({ items: [] })),
        api('/api/quick-entry/specs').catch(() => ({ specs: [] })),
        api('/api/metrics/log?member_id=' + mid).catch(() => ({ items: [] })),
        api('/api/assessment?member_id=' + mid).catch(() => null),
        api('/api/metrics?member_id=' + mid).catch(() => ({ items: [] })),
      ]);
      S.overview = ov;
      S.assessment = assess;
      S.metrics = mets.items || [];
      if (ov) {
        S.lifestyle = ov.lifestyle;
        S.weightPlan = ov.weight_plan;
        S.wellness = ov.wellness;
        S.smallMultiples = (ov.trend && ov.trend.items) || [];
      }
      S.team = team;
      S.documents = docs.items || [];
      S.wellnessTasks = (tasks.items || []).filter(t =>
        t.category === '饮食' || t.category === '运动' || t.category === '其他');
      S.quickSpecs = (qspec.specs || []);
      /* 快捷录入回显：最近一次体重 / 血压 / 心率 / 体温
         ★ 后端 list_metric_logs 是**按 measured_at 正序**返回的，
           所以要先倒过来，否则取到的是最老的一条。 */
      const qeKeys = S.quickSpecs.map(s => s.key);
      const qeRows = (logs.items || []).slice().reverse();
      S.quickEcho = qeRows.reduce((acc, x) => {
        const k = x.metric_key;
        if (!qeKeys.includes(k)) return acc;       /* 只显示快捷录入条上的指标 */
        if (acc.find(a => a.key === k)) return acc; /* 每个指标只取最新一条 */
        const spec = S.quickSpecs.find(s => s.key === k);
        acc.push({ key: k,
                   name: spec ? spec.name : k,
                   value: x.value, unit: x.unit || (spec ? spec.unit : ''),
                   measured_at: x.measured_at });
        return acc;
      }, []).slice(0, 6);
      /* ★ 2026-12-06：AI 解读异步补（不阻塞首屏） */
      if (window.HC2 && window.HC2.loadAiSummary) {
        window.HC2.loadAiSummary(S);
      }
    } else if (S.view === 'plan') {
      S.plans = (await api('/api/plans?member_id=' + mid)).items;
    } else if (S.view === 'trend') {
      /* ★ 兼容旧入口 —— 趋势已并入健康总览，这里仍然可用 */
      S.metrics = (await api('/api/metrics?member_id=' + mid)).items;
      S.exams = (await api('/api/exams?member_id=' + mid)).items;
      S.smallMultiples = (await api('/api/small-multiples?member_id=' + mid)).items || [];
    } else if (S.view === 'med') {
      S.medications = (await api('/api/medications?member_id=' + mid)).items;
      S.tasks = (await api('/api/tasks?member_id=' + mid)).items;
      S.prescriptions = (await api('/api/prescriptions?member_id=' + mid)).items;
    } else if (S.view === 'docs') {
      // ★ 病历资料
      const [docs, logs, meals] = await Promise.all([
        api('/api/documents?member_id=' + mid).catch(() => ({ items: [] })),
        api('/api/metrics/log?member_id=' + mid).catch(() => ({ items: [], specs: [] })),
        api('/api/meals?member_id=' + mid).catch(() => ({ items: [] })),
      ]);
      S.documents = docs.items || [];
      S.logSpecs = logs.specs || [];
      S.meals = meals.items || [];
      S.lifestyle = await api('/api/lifestyle?member_id=' + mid).catch(() => null);
    } else if (S.view === 'log') {
      // ★ 连续记录（需要可记录的指标清单）
      const logs = await api('/api/metrics/log?member_id=' + mid)
        .catch(() => ({ items: [], specs: [] }));
      S.logSpecs = logs.specs || [];
    }
    render();
    // ★ 最近记录异步加载（不阻塞首屏）
    if (S.view === 'log') loadLogList();
  } catch (e) {
    S.error = e.message;
    toast('加载失败：' + e.message, 'err');
    render();
  } finally {
    S.loading = false;
  }
}

function renderMemberSelect() {
  const ms = (S.meta?.members) || [];
  $('#memberSel').innerHTML = ms.map(m =>
    `<option value="${m.id}" ${m.id === S.memberId ? 'selected' : ''}>${esc(m.name)}（${esc(m.relation || '')}）</option>`
  ).join('');
}

function renderRoleSelect() {
  const rs = (S.meta?.roles) || [];
  $('#roleSel').innerHTML = `<option value="">自动分配</option>` + rs.map(r =>
    `<option value="${r.key}" ${r.key === S.roleKey ? 'selected' : ''}>${emoSvg(r.emoji, 13)} ${esc(r.name)}</option>`
  ).join('');
}

// ================================================================
// 渲染
// ================================================================
const VIEWS = {
  chat: renderChat, dash: renderDash, plan: renderPlan,
  /* ★ 2026-12-06：指标趋势**不再是平级入口** —— 它已经是「健康总览」的
     内嵌分段（overview.trend）。这里保留 renderTrend 只为兼容旧链接。 */
  trend: renderTrend, med: renderMed, kb: renderKb, people: renderPeople,
  docs: renderDocs, log: renderLog,
};

function render() {
  if (!S.meta) return;
  const titles = {
    chat: '团队问诊', dash: '健康总览', plan: '诊断方案',
    trend: '指标趋势', med: '用药与随访', kb: '医学知识库', people: '家庭成员',
    docs: '病历资料', log: '连续记录',
  };
  $('#topTitle').textContent = titles[S.view] || S.view;
  $('#topSub').textContent = subFor(S.view);
  const body = (VIEWS[S.view] || renderChat)();
  $('#content').innerHTML = (S.loading && !body.trim())
    ? `<div class="empty"><div class="empty-emoji">${iconSvg('clock', 30)}</div>${esc(S.loadingText || '加载中…')}</div>`
    : body;
  /* ★ 2026-12-04：聊天模式 —— .content 不再滚动，滚动交给 .hc-msgs。
     否则会出现「双滚动条」且输入区仍会跟着走。 */
  document.body.classList.toggle('hc-chat-mode',
    S.view === 'chat' && S.messages.length > 0);
  paintStaticIcons();
  wireContent();
  /* ★ 2026-12-06：接入共享动效层（v5-motion.js）—— 不另写动画 */
  if (window.HC2 && window.HC2.activateMotion) window.HC2.activateMotion(document);
  /* ★ 新消息进来 → 滚到底 */
  if (S.view === 'chat') {
    const ms = $('#hcMsgs');
    if (ms) hcScrollToEnd(ms);
  }
}

function subFor(v) {
  const m = (S.meta?.members || []).find(x => x.id === S.memberId);
  const who = m ? m.name : '未选择';
  if (v === 'chat') return `${who} · ${S.meta.roles.length} 个角色随时待命`;
  if (v === 'dash') {
    const l = S.lifestyle?.overall_label;
    return `${who} · ${emoText(l || (S.assessment ? S.assessment.risk_label : who), 13)}`;
  }
  if (v === 'plan') return `${S.plans.length} 份方案`;
  if (v === 'trend') return `${S.smallMultiples.length} 个指标 · ${S.exams.length} 次体检`;
  if (v === 'med') return `${S.medications.length} 个用药 · ${S.tasks.length} 项随访`;
  if (v === 'kb') return `${S.skills.length} 个 skill · ${S.meta.red_flags.length} 条红旗`;
  if (v === 'people') return `${(S.meta.members || []).length} 位家庭成员`;
  if (v === 'docs') return `${S.documents.length} 份资料 · 可上传病历与体检报告`;
  if (v === 'log') return '手动记录 · 体重 / 睡眠 / 步数 / 血压';
  return '';
}

/* ---------------- 聊天 ---------------- */
/* ★ 2026-12-03：每个回复模板配一个**能直接问出口的真实问题**
   （原来的 scenario 是说明文字，不能直接问）
   —— 让「问题陈列」从静态展示变成可点击的提问入口。 */
const TPL_SAMPLE_Q = {
  consult: '我最近老是失眠，还有点心慌，是怎么回事？',
  metric: '我最近血压有点高，要紧吗？该做什么？',
  lifestyle: '我想减脂，一个月能瘦多少？给我个具体方案',
  medication: '医生开的这个药我能不能吃？要注意什么？',
  exam: '我这份体检报告整体怎么样？有哪些要立刻处理的？',
  followup: '上次说的那个方案，我执行得怎么样？',
  redflag: '最近老是胸闷气短，需要马上去医院吗？',
  nutrition: '我该怎么吃？给个具体的一周食谱',
  exercise: '每天该做什么运动？运动量多少合适？',
  mental: '最近压力很大睡不好，有什么办法？',
};
function _tplQuestion(t) {
  const k = String(t && t.key || '');
  return TPL_SAMPLE_Q[k] || (t && t.name ? `关于「${t.name}」我想咨询一下` : '');
}

/* ★ 2026-12-06：原来的 QUICK_QS（8 条固定问题）已**下线** ——
   问诊页首屏改成「渐进式第一步」（5 个高频标签 + 快捷短语），
   见 v5-health-v2.js 的 QUICK_TAGS / QUICK_PHRASES。
   保留这批文案作为**历史兜底**（万一新模块没加载，页面不至于空白）。 */
const QUICK_QS = [
  '我的体检报告整体怎么样？',
  '尿酸 440 要紧吗？要不要吃药？',
  '幽门螺杆菌要怎么治？',
  '我该怎么吃？给个具体方案',
  '每天该做什么运动？',
  '在家怎么测血压和腰围？',
  '脂肪肝要紧吗？',
  '最近胸闷气短是怎么回事？',
];

/* ---------------- 历史会话（GET /api/chat/history）----------------
   ★ 2026-12-02：这条路由之前是孤儿路由 —— 后端必须传 session_id 才能查，
   空的返回空数组，所以「历史会话」这个功能根本做不出来。
   现在后端支持不传 session_id → 返回会话列表；
   传 session_id → 返回该会话的问答明细（点回旧会话时用）。
   ------------------------------------------------------------ */
async function loadSessions() {
  try {
    const r = await api('/api/chat/history?member_id=' + S.memberId);
    S.sessions = r.items || [];
  } catch (e) {
    S.sessions = [];
  }
}

/** 把一个历史会话的问答读回来，塞进当前聊天区 */
async function openSession(sessionId) {
  try {
    const r = await api('/api/chat/history?session_id=' + encodeURIComponent(sessionId));
    const items = r.items || [];
    S.messages = items.map(x => {
      if (x.user_msg && !x.reply) {
        return { type: 'user', text: x.user_msg };
      }
      // ★ 流式路径现在也会存完整 reply（之前存空串 → 历史全是「有问无答」）
      const reply = x.reply || '';
      let skills = [];
      try { skills = JSON.parse(x.skills_used || '[]'); } catch (e) { skills = []; }
      return {
        type: 'doc', text: reply,
        roleName: (x.role_name || '医疗团队'),
        roleTitle: '',
        templateName: '',
        skills: skills.map(s => ({ ...s, guideline: s.guideline || '' })),
        needsHuman: !!Number(x.needs_human),
      };
    });
    S.sessionId = sessionId;
    S.historyOpen = false;
    render();
    toast('已载入历史会话', 'ok');
  } catch (e) {
    toast('载入历史失败：' + e.message, 'err');
  }
}

function renderHistoryPanel() {
  const ss = S.sessions || [];
  let out = `<div class="hist-panel">`;
  out += `<div class="hist-head">
    <span class="hist-title">${iconSvg('history', 14, '')} 历史会话</span>
    <button class="btn sm" data-act="toggle-history">收起</button>
  </div>`;
  if (!ss.length) {
    out += `<div class="fs12 muted" style="padding:8px 2px">还没有历史会话 —— 问一次就会记下来。</div>`;
  } else {
    out += `<div class="hist-list">`;
    for (const s of ss) {
      const cur = s.session_id === S.sessionId;
      out += `<div class="hist-item ${cur ? 'on' : ''}" data-act="open-session" data-sid="${esc(s.session_id)}">
        <div class="hist-t">${esc(s.title || '（无标题）')}</div>
        <div class="hist-m">
          <span class="tag">${esc(s.role_name || '医疗团队')}</span>
          <span class="tag">${s.n || 1} 轮</span>
          <span class="fs11 muted">${esc(String(s.last_at || '').slice(5, 16))}</span>
        </div>
      </div>`;
    }
    out += `</div>`;
  }
  out += `</div>`;
  return out;
}

function renderChat() {
  /* ★ 2026-12-04 重做布局：
     用户抱怨「出方案我往下看，对话框甚至不动」——
     根因是输入框 position:sticky 悬浮在内容上。
     → 改成**聊天软件式**：消息区独立滚动（.hc-msgs），
       输入区是**正常的 flex 子元素**（不 sticky / 不 fixed），
       所以它永远不遮挡结果文字，也永远不会"跟着漂"。
     空状态（无消息）时整页自然流，不做内滚。
     ★ 2026-12-06 再简化：空状态改成**渐进式第一步**
       （一个输入框 + 5 个高频标签），角色/模板/历史全折叠到次级。
       → 首屏可见元素 49 → 24，可交互 18 → 13。 */
  const hasMsgs = S.messages.length > 0;
  let out = `<div class="chat-wrap${hasMsgs ? ' has-msgs' : ''}">`;

  if (!S.messages.length) {
    /* ★ 2026-12-06：渐进式第一步 —— 由 v5-health-v2.js 提供。
       万一新模块没加载 → 退回老的「问题列表」，页面不至于空白。 */
    out += (window.HC2 && window.HC2.renderChatStep1)
      ? window.HC2.renderChatStep1(S)
      : `<div class="q-picker"><div class="q-picker-t">想问什么？点一条直接问</div>
         <div class="q-list">${QUICK_QS.map(q =>
           `<button class="q-item" data-act="quick" data-q="${esc(q)}">${esc(q)}</button>`).join('')}
         </div></div>`;
  } else {
    /* ★ 消息区开始 —— 这块独立滚动 */
    out += `<div class="hc-msgs" id="hcMsgs">`;
    out += `<div style="margin-bottom:14px">
      <div class="flex gap9 wrap fs11 muted">
        <span class="tag">会话 ${esc(S.sessionId)}</span>
        <span class="tag">${S.messages.length} 条</span>
      </div></div>`;
    /* ★ 2026-12-03：显示**自动安排的会诊角色**（让用户知道谁在答、为什么是他） */
    if (S.autoTeam && S.autoTeam.length) {
      out += `<div class="auto-team">
        <span class="at-t">已自动安排</span>
        ${S.autoTeam.map(t => `<span class="at-chip${t.primary ? ' primary' : ''}"
            title="${esc(t.reason || '')}">${emoSvg(t.emoji, 12)} ${esc(t.name)}${
            t.primary ? ' <b>主答</b>' : ''}</span>`).join('')}
      </div>`;
    }
    for (const m of S.messages) {
      if (m.type === 'user') {
        out += `<div class="msg msg-user"><div class="bubble">${escE(m.text)}</div></div>`;
      } else {
        /* ★ 角色头像：用角色自己的 key 找扁平 SVG（不再是固定 doctor 图标） */
        const rk = m.roleKey || 'doctor';
        out += `<div class="msg msg-doc">
          <div class="doc-av">${hcRoleIcon(rk, 17)}</div>
          <div class="doc-body">
            <div class="doc-head">
              <span class="doc-name">${esc(m.roleName || '医疗团队')}</span>
              ${m.roleTitle ? `<span class="doc-title">${esc(m.roleTitle)}</span>` : ''}
              ${m.templateName ? `<span class="tag blue">${esc(m.templateName)}</span>` : ''}
              ${m.needsHuman ? '<span class="tag red">建议面诊</span>' : ''}
            </div>
            ${m.snapshot ? renderSnapshot(m.snapshot) : ''}
            ${hcRenderSections(m)}
            ${(m.skills && m.skills.length) ? `<div class="doc-foot">
              <div class="hc-foot-t">引用的医学知识</div>
              <div class="hc-foot-chips">${m.skills.map(s => `<span class="skill-chip" data-act="open-skill" data-code="${esc(s.code)}"
                title="${esc(s.guideline || '')}">${esc(s.name)}</span>`).join('')}</div>
            </div>` : ''}
          </div>
        </div>`;
      }
    }
  }

  /* ★ 消息区结束 */
  if (hasMsgs) out += `</div>`;

  /* ★ 2026-12-04：输入区 —— **普通文档流里的 flex 子元素**。
     不再 position:sticky / fixed → 永远不会浮在内容上，
     也永远不遮挡最后一条结果。
     ★ 空状态时没有 .hc-msgs，输入区直接跟在 hero 后面。
     ★ 2026-12-06：加上「快捷短语」下拉 + 语音入口（少打字）。 */
  out += `<div class="chat-input">
    <div class="input-row">
      <textarea class="textarea" id="askBox" placeholder="描述你的症状、疑问，或让我解读某个指标…（Enter 发送，Shift+Enter 换行）"></textarea>
      <button class="btn primary" id="btnSend">发送</button>
    </div>
    <div class="chat-tools">
      <button class="btn sm ghost" data-act="toggle-phrases" id="btnPhrases">
        ${iconSvg('chat', 13, '')} 快捷短语
      </button>
      <button class="btn sm ghost" data-act="voice-input" id="btnVoice" title="语音输入（浏览器支持时可用）">
        ${iconSvg('phone', 13, '')} 语音
      </button>
      <span class="fs11 muted" id="voiceHint"></span>
    </div>
    <div class="chat-phrase-panel" id="phrasePanel" hidden>
      ${(window.HC2 && window.HC2.QUICK_PHRASES ? window.HC2.QUICK_PHRASES : []).map(p =>
        `<button class="hc-phrase" data-act="hc2-phrase" data-q="${esc(p)}">${esc(p)}</button>`).join('')}
    </div>
    <div class="hc-disclaimer">
      ${iconSvg('warning', 13, '')} 本系统提供健康管理与医学知识支持，<b>不构成处方</b>。用药、诊断与操作须由执业医师面诊后决定。
    </div>
  </div></div>`;
  return out;
}

/* ============================================================
   ★ 前端模板解析（与后端 templates.py 同构）
   —— 把 AI 的 `## 标题` 输出切成卡片
   ============================================================ */
const TPL_PARSE = (function () {
  const SEV = [
    ['紧急', 'emergency'], ['需就医', 'see_doctor'],
    ['中度异常', 'moderate'], ['轻度异常', 'mild'], ['正常', 'normal'],
  ];
  // ★ 自然语言线索 —— 真实回答里更常见的是「属于需要尽快干预的中高风险人群」
  //   而不是「【中度异常】」这种括号标签
  const SEV_NL = [
    [['立即就医', '急诊', '立刻就医'], 'emergency'],
    [['尽快就医', '高风险', '紧急', '必须就医'], 'see_doctor'],
    [['需要干预', '尽快干预', '中高风险', '中度异常', '建议面诊', '建议就诊'], 'moderate'],
    [['轻度异常', '轻度偏高', '略微', '需要关注'], 'mild'],
    [['正常范围', '未见异常', '完全正常'], 'normal'],
  ];
  function firstLine(body) {
    for (const ln of (body || '').split('\n')) {
      const s = ln.trim();
      if (!s) continue;
      return s.replace(/^[-*·]\s*/, '').replace(/\*\*/g, '').replace(/`/g, '');
    }
    return '';
  }
  function parse(text) {
    text = text || '';
    const secs = [];
    let title = '';
    let buf = [];
    for (const ln of text.split('\n')) {
      const s = ln.trim();
      if (/^#{2,3}\s+/.test(s)) {
        if (title || buf.join('\n').trim()) {
          secs.push({ title: title || '正文', body: buf.join('\n').trim() });
        }
        title = s.replace(/^#+\s*/, '').trim();
        buf = [];
      } else {
        buf.push(ln);
      }
    }
    if (title || buf.join('\n').trim()) {
      secs.push({ title: title || '正文', body: buf.join('\n').trim() });
    }
    const filtered = secs.filter(x => x.title && x.body);
    let conclusion = '';
    let severity = '';
    for (const s of filtered) {
      if (['结论', '能不能吃', '立即做什么'].includes(s.title)) {
        conclusion = firstLine(s.body);
        break;
      }
    }
    // ★ 兜底：AI 常把结论写成「## 正文」前的导语（先说结论：…）
    //   或者第一段就是结论句 —— 这时把它提到最前面显示。
    if (!conclusion) {
      const head = filtered.find(x => x.title === '正文' || x.title === '概述');
      if (head) {
        const body = head.body.replace(/^\s*(先说结论|结论|总结)[：:。]\s*/, '');
        const p0 = body.split(/\n\s*\n/)[0].trim();
        if (p0 && p0.length < 400) conclusion = p0.split('\n')[0].trim();
      }
    }
    if (!conclusion) {
      const first = filtered[0];
      if (first) {
        const p0 = first.body.split(/\n\s*\n/)[0].trim();
        if (p0 && p0.length < 400) conclusion = p0.split('\n')[0].trim();
      }
    }
    const probe = conclusion + ' ' + text.slice(0, 500);
    for (const [label, key] of SEV) {
      if (probe.includes(label)) { severity = key; break; }
    }
    if (!severity) {
      for (const [words, key] of SEV_NL) {
        if (words.some(w => probe.includes(w))) { severity = key; break; }
      }
    }
    // 有结论但第一段就是它 → 把结论段从正文里摘掉，避免重复
    if (conclusion && filtered.length > 1) {
      const idx = filtered.findIndex(x => x.body.includes(conclusion.slice(0, 20)));
      if (idx >= 0 && filtered[idx].title !== '结论') {
        // 保留，但标记已提取（前端会避免重复渲染）
      }
    }
    return { sections: filtered, conclusion, severity, raw: text, charts: [] };
  }
  return parse;
})();

/* ============================================================
   ★ 快照渲染（确定性结论 —— 先给用户看，不等 AI）
   ============================================================ */
function renderSnapshot(sn) {
  if (!sn) return '';
  const ms = sn.metrics || [];
  const qs = sn.quadrants || [];
  if (!ms.length && !qs.length && !sn.overall) return '';
  let out = `<div class="snap-box">
    <div class="snap-h">${iconSvg('sticky', 14, '')} 已读取你的数据</div>`;
  if (ms.length) {
    out += `<div class="snap-metrics">` + ms.map(m =>
      `<span class="snap-m"><i>${esc(m.name)}</i><b>${esc(String(m.value))}</b>
        ${esc(m.unit || '')}
        ${m.flag && m.flag !== 'normal'
          ? `<span class="snap-bad">${esc(m.flag)}</span>` : ''}</span>`).join('') +
      `</div>`;
  }
  if (qs.length) {
    out += `<div class="snap-qs">` + qs.map(q =>
      `<span class="snap-q ${q.level}">${emoSvg(q.emoji, 13)} ${esc(q.name)}
        <b>${q.score > 0 ? q.score : '—'}</b></span>`).join('') + `</div>`;
  }
  if (sn.overall) out += `<div class="snap-overall">${esc(sn.overall)}</div>`;
  out += `</div>`;
  return out;
}

/* ★ 2026-12-04：把消息区滚到底。
   消息区是独立滚动容器（.hc-msgs），滚动要作用在它身上，
   不是 window。 */
function hcScrollToEnd(el) {
  if (!el) return;
  try {
    el.scrollTop = el.scrollHeight;
  } catch (e) { /* noop */ }
}

/* ============================================================
   ★★★ 2026-12-04 重做 · 分区渲染 + 图文参考
   ---------------------------------------------------------------
   用户原话：「结论出来之后要配上图文和结论做参考，现在大量的文字堆积」

   ★ 分区渲染：
     AI 输出带 `## 结论` / `## 依据` / `## 行动` / `## 注意` 小标题
     → 每段渲染成**独立卡片**；结论卡最醒目（有底色 + 更大字号）。
     解析不到小标题 → 退化成「按段落拆 + 每段首句加粗」。

   ★ 图文参考：
     每个结论/建议配一张**相关**的扁平 SVG 示意图
     （health-diagrams.js）—— 按关键词匹配，绝不随便配。
   ============================================================ */

/* 分区标题 → 卡片类型（决定配色与图标） */
const HC_SEC_TYPES = {
  /* 结论 */
  '结论': 'concl', '核心结论': 'concl', '判断': 'concl', '诊断': 'concl',
  '总体结论': 'concl', '一句话': 'concl', '结论先行': 'concl',
  /* 依据 */
  '依据': 'basis', '理由': 'basis', '分析': 'basis', '参考': 'basis',
  '为什么': 'basis', '原理': 'basis', '背景': 'basis', '评估': 'basis',
  '这项指标是什么': 'basis', '你的值': 'basis', '指标解读': 'basis',
  /* 行动 */
  '行动': 'action', '建议': 'action', '措施': 'action', '方案': 'action',
  '怎么做': 'action', '执行': 'action', '要做什么': 'action',
  '怎么办': 'action', '接下来': 'action', '该做什么': 'action',
  '立即做什么': 'action', '下一步': 'action', '具体做法': 'action',
  '要做的检查': 'action', '要改的事': 'action', '要改什么': 'action',
  '要做的': 'action', '做什么': 'action', '如何做': 'action',
  '开始做': 'action', '现在做': 'action', '落实': 'action',
  /* 注意 / 就医 */
  '注意': 'caution', '注意事项': 'caution', '禁忌': 'caution', '风险': 'caution',
  '就医': 'caution', '何时就医': 'caution', '红旗': 'caution',
  '什么时候该看': 'caution', '什么时候要去医院': 'caution',
  '需要马上就医': 'caution', '警示': 'caution', '警惕': 'caution',
  '禁忌与注意': 'caution', '用药注意': 'caution', '安全提示': 'caution',
  /* 随访 */
  '复查': 'follow', '随访': 'follow', '复诊': 'follow', '监测': 'follow',
  '什么时候复查': 'follow', '后续': 'follow',
  /* 生活方式 */
  '生活方式': 'life', '运动': 'life', '饮食': 'life', '睡眠': 'life',
  '生活方式配合': 'life', '日常': 'life', '习惯': 'life',
};

const HC_SEC_ICON = {
  concl: 'checkcircle', basis: 'book', action: 'run', caution: 'warning',
  follow: 'clock', life: 'leaf',
};

/* 把小标题归一化（去空格/标点），再查类型 */
function hcSecType(title) {
  const t = String(title || '').trim().replace(/[：:·、,，.。！!？?]+$/, '');
  if (HC_SEC_TYPES[t]) return HC_SEC_TYPES[t];
  for (const k of Object.keys(HC_SEC_TYPES)) {
    if (t.includes(k) || k.includes(t)) return HC_SEC_TYPES[k];
  }
  return 'plain';
}

/* 角色 key → 扁平 SVG 图标 */
function hcRoleIcon(roleKey, size) {
  const map = {
    advisor: 'doctor', doctor: 'doctor', expert: 'microscope',
    pharmacist: 'capsule', nurse: 'heartbeat', coach: 'run',
    nutritionist: 'ricebowl', trainer: 'shoe', mental: 'moon',
    exercise: 'run', nutrition: 'ricebowl', sleep: 'moon',
  };
  const k = map[roleKey] || 'doctor';
  return iconSvg(k, size || 16, '');
}

/* 从 markdown 正文里切出小标题分区。
   返回 [{title, body, type}]，type 来自 HC_SEC_TYPES。 */
function hcSplitSections(text) {
  const raw = String(text || '');
  const out = [];
  let title = '';
  let buf = [];
  const push = () => {
    const body = buf.join('\n').trim();
    if (title || body) {
      out.push({ title: title || '', body, type: hcSecType(title) });
    }
    title = ''; buf = [];
  };
  raw.split('\n').forEach(ln => {
    const s = ln.trim();
    const m = s.match(/^#{2,4}\s*(.+)$/);
    if (m) { push(); title = m[1].trim(); return; }
    buf.push(ln);
  });
  push();
  return out.filter(x => x.body || x.title);
}

/* 退化模式：没有小标题 → 按空行分段，每段首句加粗 */
function hcFallbackBlocks(text) {
  const body = String(text || '').trim();
  if (!body) return [];
  const paras = body.split(/\n\s*\n/).map(p => p.trim()).filter(Boolean);
  return paras.map((p, i) => {
    const lines = p.split('\n');
    const head = lines[0].replace(/^[-*·]\s*/, '').trim();
    const rest = lines.slice(1).join('\n');
    return {
      title: '', type: i === 0 ? 'concl' : 'plain',
      body: p,
      lead: head,
      tail: rest,
    };
  });
}

/* ★ 主渲染：把一条 AI 回复渲染成分区卡片 */
function hcRenderSections(m) {
  const text = m.text || '';
  let secs = [];
  if (m.structured && m.structured.sections && m.structured.sections.length) {
    secs = m.structured.sections.map(s => ({
      title: s.title || '', body: s.body || '', type: hcSecType(s.title),
    }));
  } else {
    secs = hcSplitSections(text);
  }
  // 没有任何小标题 → 退化
  const hasHeading = secs.some(s => s.title);
  if (!hasHeading) {
    secs = hcFallbackBlocks(text);
  }
  if (!secs.length) {
    return `<div class="doc-text">${md2html(text)}</div>`;
  }

  /* ★ 保证「结论/依据/行动/注意」都能成卡（内容在才补，不凭空造） */
  secs = hcEnsureSections(secs, text);

  /* 结论卡（若正文里没有独立「结论」小标题，用 structured.conclusion 兜底） */
  let conclCard = '';
  const conclSec = secs.find(s => s.type === 'concl');
  if (conclSec) {
    conclCard = hcSectionCard(conclSec, true);
  } else if (m.structured && m.structured.conclusion) {
    conclCard = hcSectionCard({
      title: '结论', body: m.structured.conclusion, type: 'concl',
    }, true);
  }

  const rest = secs.filter(s => s !== conclSec);

  /* ★ 图文参考：按**结论 + 全文**匹配一张最相关的示意图 */
  const fig = hcFigureFor(m, conclSec);

  let out = '';
  if (conclCard) out += conclCard;
  if (fig) out += fig;
  if (rest.length) {
    out += `<div class="hc-secs">` + rest.map(s => hcSectionCard(s, false)).join('') + `</div>`;
  }
  return out;
}

/* ★ 就医/警示类语句的识别线索。
   AI 不会稳定地给出「## 注意」小标题 —— 警示常混在别的段里。
   这里用线索句把它**提级**成独立的注意卡片。 */
const HC_CAUTION_CUES = [
  '立即就医', '立即急诊', '马上去医院', '尽快就医', '尽快就诊', '及时就医',
  '需要就医', '要去医院', '前往医院', '急诊就医', '面诊', '就诊',
  '如果出现', '若出现', '如出现', '一旦出现', '出现以下',
  '禁忌', '不要自行', '不可自行', '停药', '禁用',
];

/* 从整段正文里挑出「就医/警示」的句子（最多 4 条） */
function hcFindCautionLines(text) {
  const out = [];
  String(text || '').split('\n').forEach(ln => {
    const s = ln.trim();
    if (!s || s.startsWith('#')) return;
    if (HC_CAUTION_CUES.some(c => s.includes(c))) {
      const clean = s.replace(/^[-*·\d.、\s]+/, '').trim();
      if (clean && clean.length > 4 && !out.includes(clean)) out.push(clean);
    }
  });
  return out.slice(0, 4);
}

/* ★ 保证四类卡片都在（结论/依据/行动/注意）。
   —— 只在**内容真的存在**时才补卡片，不凭空造内容。 */
function hcEnsureSections(secs, fullText) {
  const has = (t) => secs.some(s => s.type === t);
  const out = secs.slice();

  /* ① 注意类：从正文里把就医/警示语句提出来 */
  if (!has('caution')) {
    const lines = hcFindCautionLines(fullText);
    if (lines.length) {
      out.push({
        title: '需要注意',
        type: 'caution',
        body: lines.map(l => `- ${l}`).join('\n'),
      });
    }
  }

  /* ② 依据类：结论后面紧跟的解释段（第一段非结论正文） */
  if (!has('basis')) {
    const idx = out.findIndex(s => s.type !== 'concl' && s.type !== 'plain');
    if (idx > 0) {
      /* 已经是别的类型就跳过；这里只处理 plain */
      const plain = out.findIndex(s => s.type === 'plain');
      if (plain >= 0) {
        out[plain] = Object.assign({}, out[plain], { type: 'basis' });
      }
    }
  }

  /* ③ 行动类：没有任何行动类，但有祈使句（"先做/去做/建议/连续7天"…） */
  if (!has('action')) {
    const act = out.find(s => s.type === 'plain'
      && /(建议|请|要|需要|连续|每天|每周|先把|去做|开始|建议做)/.test(s.body));
    if (act) act.type = 'action';
  }

  return out;
}

/* 单个分区卡片 */
function hcSectionCard(sec, isConcl) {
  const type = sec.type || 'plain';
  const icon = HC_SEC_ICON[type] || 'dot';
  const head = sec.title
    ? `<div class="hc-sec-h"><span class="hc-sec-ic">${iconSvg(icon, 13, '')}</span>${esc(sec.title)}</div>`
    : '';
  let bodyHtml = '';
  if (sec.lead !== undefined && !sec.title) {
    /* 退化模式：首句加粗 */
    bodyHtml = `<div class="hc-sec-b"><b>${esc(sec.lead)}</b>${
      sec.tail ? `<br>${md2html(sec.tail)}` : ''}</div>`;
  } else {
    bodyHtml = `<div class="hc-sec-b">${md2html(sec.body)}</div>`;
  }
  return `<div class="hc-sec ${isConcl ? 'hc-sec-concl' : ''} hc-t-${type}">
    ${head}${bodyHtml}
  </div>`;
}

/* ★ 图文参考：为这条回复挑一张示意图。
   —— 优先用结论区的关键词，其次用整条回复。 */
function hcFigureFor(m, conclSec) {
  if (typeof HealthDiagrams === 'undefined') return '';
  const hints = [];
  if (m.structured && m.structured.template) hints.push(m.structured.template);
  if (conclSec) { hints.push(conclSec.title); hints.push(conclSec.body); }
  const picked = HealthDiagrams.pick((m.text || '') + ' ' + (conclSec ? conclSec.body : ''), hints);
  if (!picked) return '';
  /* 结论卡里带图（更醒目），其余情况放在卡片下方 */
  return HealthDiagrams.html(picked.key, 'hc-dia-in-msg');
}

/* ============================================================
   ★ 标准回复模板渲染（结论先行 + 卡片化）
   ============================================================ */
function renderStructured(st) {
  const secs = st.sections || [];
  if (!secs.length) return `<div class="doc-text">${md2html(st.raw || '')}</div>`;
  const sevMap = {
    emergency: ['紧急', 'red'], see_doctor: ['需就医', 'red'],
    moderate: ['中度异常', 'orange'], mild: ['轻度异常', 'orange'],
    normal: ['正常', 'green'],
  };
  let out = '';
  // 结论条（严重度标签 + 一句话结论）
  if (st.conclusion) {
    const [label, cls] = sevMap[st.severity] || ['', ''];
    out += `<div class="tpl-concl ${cls}">
      ${label ? `<span class="tpl-sev">${label}</span>` : ''}
      <div class="tpl-concl-t">${esc(st.conclusion)}</div>
    </div>`;
  }
  // 各段
  out += `<div class="tpl-secs">`;
  for (const sec of secs) {
    const t = sec.title || '';
    const isSub = t.startsWith('今天') || t.startsWith('这周') || t.startsWith('长期')
      || t.startsWith('第');
    out += `<div class="tpl-sec ${isSub ? 'sub' : ''}">
      <div class="tpl-sec-h"><span class="tpl-dot"></span>${esc(t)}</div>
      <div class="tpl-sec-b">${md2html(sec.body)}</div>
    </div>`;
  }
  out += `</div>`;
  // 图表建议
  if ((st.charts || []).length) {
    out += `<div class="tpl-charts">`;
    st.charts.slice(0, 3).forEach((c, i) => {
      out += `<div class="tpl-chart"><div class="fs11 muted mb6">${iconSvg('chart', 13, '')} ${esc(c.title || '图表')}</div>
        <div class="chart md" id="tplChart${i}"></div></div>`;
    });
    out += `</div>`;
  }
  return out;
}

/* ============================================================
   健康总览
   ------------------------------------------------------------
   ★ 改版：不再主打用药，而是**四象限生活化总览**
     ① 睡眠  ② 饮食  ③ 运动  ④ 情绪与压力  ⑤ 用药
   每项给出**具体可执行**的建议（带数字、频次、时段），
   不写「注意休息」这种废话。
   ============================================================ */
/* ★ 2026-12-06：健康总览入口 —— 委托给 v5-health-v2.js 的 renderOverview。
   它把「总览 / 趋势 / 康养方案」做成**同一个页面的内嵌分段**，
   UI 上只有**一个**「健康总览」入口（原来「健康总览」和「指标趋势」
   是两个平级 tab，各说各的 —— 用户说「就是一个事情」）。 */
function renderDash() {
  if (window.HC2 && window.HC2.renderOverview) {
    return window.HC2.renderOverview(S);
  }
  return renderDashBody();
}

/* ---------------- 原总览主体（现在作为「摘要」分段的内容）---------------- */
function renderDashBody() {
  const a = S.assessment;
  if (!a && !S.lifestyle) {
    return `<div class="empty"><div class="empty-emoji">${iconSvg('clock', 30, '')}</div>加载中…</div>`;
  }
  const t = S.team || {};
  const m = t.member || {};
  const latest = {};
  for (const x of S.metrics) latest[x.code] = x;

  let out = '';

  // ---- 风险横幅 ----
  if (a) {
    out += `<div class="risk-hero ${a.risk_level}">
      <div class="risk-label">${emoText(a.risk_label, 13)}</div>
      <div class="risk-summary">${emoText(a.summary, 12)}</div>
    </div>`;
  }

  // ---- ★ 四象限生活化总览 / KPI / 体重计划 / 快捷录入
  //      —— 这几块由 v5-health-v2.js 的 renderOverview 统一渲染（摘要分段），
  //      这里只保留「总览主体」里其他内容，避免重复。

  // ---- ★ 病历资料（上传区）----
  out += `<div class="section"><span class="section-title">${iconSvg('attachment', 15, '')} 病历资料</span>
    <span class="section-desc">上传病历 / 体检报告，AI 自动解析成指标</span>
    <span class="section-action">
      <button class="btn sm" data-act="go-view" data-view="docs">全部资料 →</button>
    </span></div>`;
  out += renderUploadZone();

  // ---- 代谢综合征 ----
  if (a) {
    const ms = a.metabolic_syndrome;
    out += `<div class="section"><span class="section-title">代谢综合征判定</span>
      <span class="section-desc">中国成人肥胖症食养指南 2024（3 项及以上）</span></div>
      <div class="card">
        <div class="flex gap9 wrap mb12">
          <span class="tag ${ms.established ? 'red' : 'green'}" style="font-size:12px;padding:3px 10px">
            ${ms.established ? iconSvg('warning', 12) + ' 已满足诊断标准' : '未满足 3 项门槛'}</span>
          ${(ms.hits || []).map(h => `<span class="tag orange">${esc(h)}</span>`).join('')}
        </div>
        <div class="fs12 muted">${escE(ms.note)}</div>
      </div>`;

    // ---- 代谢综合征因子雷达 ----
    out += `<div class="section"><span class="section-title">${iconSvg('target', 15, '')} 代谢因子雷达</span>
      <span class="section-desc">TG / HDL / 血压 / 腰围 / 血糖</span></div>
      <div class="chart-card">
        <div class="chart-head"><span class="chart-title">五因子代谢画像</span>
          <span class="chart-sub">越靠外 = 越接近达标</span>
          <span class="chart-note">${ms.established ? '已满足诊断标准' : '未满 3 项'}</span></div>
        <div class="chart-split">
          <div class="chart lg chart-square" id="chMetabolicRadar"></div>
          <div class="chart-factor-list" id="chFactorList"></div>
        </div>
      </div>`;
  }

  // ---- 异常发现 ----
  if (a && a.findings.length) {
    out += `<div class="section"><span class="section-title">异常指标</span>
      <span class="section-desc">${a.findings.length} 项 · ${a.sticky_count} 项连续多年超标</span></div>`;
    for (const f of a.findings) {
      const vals = (f.series || []).map(s => Number(s.value) || 0);
      const mx = Math.max(...vals, 1);
      const spark = (f.series || []).map(s => {
        const v = Number(s.value) || 0;
        const h = Math.max(3, Math.round((v / mx) * 28));
        return `<div><div class="spark-b ${s.flag && s.flag !== 'normal' ? 'bad' : ''}" style="height:${h}px"></div>
          <div class="spark-x">${esc(String(s.date || '').slice(2, 7))}</div></div>`;
      }).join('');
      out += `<div class="find ${f.severity}">
        <div class="find-main">
          <div class="find-top">
            <span class="find-name">${esc(f.name)}</span>
            <span class="find-val">${f.value} ${esc(f.unit)}</span>
            <span class="find-ref">参考 ${esc(f.ref)}</span>
            <span class="tag ${f.severity === 'high' ? 'red' : 'orange'}">${esc(f.direction)} ${f.over_pct}%</span>
            ${f.sticky ? `${f.sticky ? `<span class="tag red">${iconSvg('redcircle', 12, '')} 连续 ${f.abnormal_years} 年超标</span>` : ''}` : ''}
          </div>
          <div class="find-meta">
            <span class="tag">${f.abnormal_years}/${f.years} 年异常</span>
            <span class="tag mono">${esc((f.series || []).map(s => s.value).join(' → '))}</span>
          </div>
        </div>
        <div class="spark" style="flex:0 0 auto">${spark}</div>
      </div>`;
    }
  }

  // ---- 团队会诊 ----
  out += `<div class="section"><span class="section-title">医疗团队会诊</span>
    <span class="section-desc">每个角色的独立视角</span></div>
    <div class="team-grid">`;
  for (const r of (t.roles || [])) {
    out += `<div class="team-card">
      <div class="team-top">
        <div class="team-av">${emoSvg(r.emoji, 20)}</div>
        <div><div class="team-name">${esc(r.role)}</div>
        <div class="team-title">${esc(r.title || '')}</div></div>
      </div>
      <div class="team-view">${emoText(r.view, 12)}</div>
    </div>`;
  }
  out += `</div>`;

  // ---- 基础档案 ----
  out += `<div class="section"><span class="section-title">基础档案</span></div>
    <div class="card"><table class="tbl">
      <tr><td class="muted">性别 / 年龄</td><td>${esc(m.gender || '—')} · ${esc(m.birthday || '—')}</td></tr>
      <tr><td class="muted">身高 / 体重</td><td class="mono">${m.height_cm || '—'} cm · ${m.weight_kg || '—'} kg</td></tr>
      <tr><td class="muted">慢性病</td><td>${esc(m.chronic || '—')}</td></tr>
      <tr><td class="muted">手术史</td><td>${esc(m.surgeries || '—')}</td></tr>
      <tr><td class="muted">过敏史</td><td>${esc(m.allergies || '—')}</td></tr>
      <tr><td class="muted">家族史</td><td>${esc(m.family_history || '—')}</td></tr>
      <tr><td class="muted">正在服药</td><td>${esc(m.meds_current || '—')}</td></tr>
      <tr><td class="muted">生活方式</td><td>${esc(m.lifestyle || '—')}</td></tr>
    </table></div>`;

  return out;
}

/* ---------------- 四象限 ---------------- */
function renderQuadrants() {
  const L = S.lifestyle;
  if (!L) return `<div class="card"><div class="empty">加载中…</div></div>`;
  const quads = L.quadrants || [];
  let out = `<div class="quad-overall">
    <div class="qo-label">${emoText(L.overall_label || '', 13)}</div>
    ${L.overall_score ? `<div class="qo-score"><b>${L.overall_score}</b><span>/ 100</span></div>` : ''}
  </div>`;
  out += `<div class="quad-grid">`;
  for (const q of quads) {
    const acts = (q.actions || []);
    out += `<div class="quad quad-${q.level}">
      <div class="quad-head">
        <div class="quad-title"><span class="quad-emoji">${emoSvg(q.emoji, 15)}</span>
          <span>${esc(q.name)}</span></div>
        <div class="quad-score ${q.level}">${q.score > 0 ? q.score : '—'}</div>
      </div>
      ${q.has_data ? `<div class="quad-meta">${Object.entries(q.details || {})
        .map(([k, v]) => `<span class="qm"><i>${esc(k)}</i>${esc(String(v))}</span>`).join('')}</div>`
        : `<div class="quad-meta"><span class="qm muted">还没有记录 —— 先记一条就能开始</span></div>`}
      <ul class="quad-acts">${acts.map(a =>
        `<li>${emoText(a, 12)}</li>`).join('')}</ul>
    </div>`;
  }
  out += `</div>`;
  return out;
}

/* ---------------- 体重计划 ---------------- */
function renderWeightPlan(wp) {
  const rateCls = { on_track: 'green', too_fast: 'red', gaining: 'orange',
                    plateau: 'orange', unknown: '' }[wp.rate_state] || '';
  const [lo, hi] = wp.weekly_range_kg || [0, 0];
  return `<div class="card wp-card">
    <div class="flex gap9 wrap mb12" style="align-items:baseline">
      <span class="find-name">${iconSvg('scale', 14, '')} 体重管理计划</span>
      <span class="tag ${rateCls}">${esc({ on_track: '速率达标', too_fast: '速率过快',
        gaining: '体重上升', plateau: '平台期', unknown: '数据不足' }[wp.rate_state] || '')}</span>
    </div>
    <div class="wp-flow">
      <div class="wp-node"><div class="wp-num">${wp.current_weight}</div>
        <div class="wp-lab">当前 kg</div>
        <div class="wp-sub">BMI ${wp.bmi}</div></div>
      <div class="wp-arrow">→</div>
      <div class="wp-node target"><div class="wp-num">${wp.target_weight}</div>
        <div class="wp-lab">目标 kg</div>
        <div class="wp-sub">BMI ${wp.target_bmi}</div></div>
      <div class="wp-arrow">→</div>
      <div class="wp-node"><div class="wp-num">${wp.weeks_estimate[0]}–${wp.weeks_estimate[1]}</div>
        <div class="wp-lab">周</div>
        <div class="wp-sub">需减 ${wp.to_lose} kg</div></div>
    </div>
    <div class="wp-bar">
      <div class="wp-bar-row"><span>安全减重速率</span>
        <b>每周 ${lo}–${hi} kg</b>
        <span class="muted">（体重的 0.5%–1%）</span></div>
      <div class="wp-bar-track"><span class="wp-bar-safe"></span>
        <span class="wp-bar-now" style="left:${rateCls === 'too_fast' ? 88 : 46}%"></span></div>
      <div class="wp-bar-legend"><span>慢</span><span class="muted">安全区间</span><span>快</span></div>
    </div>
    <div class="fs12 mt12" style="color:var(--warn)">${escE(wp.rate_note)}</div>
    <div class="fs11 muted mt12">${escE(wp.note)}</div>
    <div class="wp-meta">
      <span>基础代谢 BMR <b>${wp.bmr}</b> kcal</span>
      <span>日常消耗估算 <b>${wp.tdee_estimate}</b> kcal</span>
      <span>建议每日缺口 <b>${wp.kcal_deficit}</b> kcal</span>
    </div>
  </div>`;
}

/* ---------------- 上传区 ---------------- */
function renderUploadZone() {
  const docs = S.documents || [];
  let out = `<div class="card up-card">
    <div class="up-drop" id="upDrop">
      <div class="up-ico">${iconSvg('upload', 26, '')}</div>
      <div class="up-t">拖拽病历 / 体检报告到这里，或点击选择</div>
      <div class="up-sub">支持图片（png/jpg/webp）、PDF、纯文本 · 单个 ≤20 MB</div>
      <div class="up-row">
        <select class="select" id="upType" style="padding:5px 9px">
          ${['病历', '体检报告', '化验单', '影像报告', '用药记录', '其他']
            .map(t => `<option ${t === '体检报告' ? 'selected' : ''}>${t}</option>`).join('')}
        </select>
        <button class="btn primary" data-act="pick-file">选择文件</button>
        <input type="file" id="upFile" style="display:none"
          accept="image/png,image/jpeg,image/webp,application/pdf,text/plain">
      </div>
    </div>`;

  if (!docs.length) {
    out += `<div class="empty" style="padding:16px 8px">
      <div class="empty-emoji">${iconSvg('folder', 30, '')}</div>还没有上传资料
      <div class="fs12 mt12">上传后 AI 会读出里面的指标并<b>直接进总览与趋势</b></div>
    </div>`;
  } else {
    out += `<div class="up-list">`;
    for (const d of docs.slice(0, 6)) {
      const p = d.parsed || {};
      const nm = (p.metrics || []).length;
      out += `<div class="up-item">
        <div class="up-i ${d.status === 'parsed' ? 'ok' : ''}">${d.status === 'parsed' ? iconSvg('check', 14, '') : iconSvg('file', 14, '')}</div>
        <div class="up-m">
          <div class="up-name">${esc(d.title || d.file_name || '未命名')}</div>
          <div class="up-meta">
            <span class="tag">${esc(d.doc_type || '')}</span>
            <span class="fs11 muted">${esc(String(d.created_at || '').slice(0, 16))}</span>
            <span class="fs11 muted">${(d.size / 1024).toFixed(0)} KB</span>
            ${nm ? `<span class="tag green">${nm} 项指标</span>` : ''}
          </div>
        </div>
        <div class="up-a">
          ${d.status !== 'parsed'
            ? `<button class="btn sm primary" data-act="parse-doc" data-id="${d.id}">AI 解析</button>`
            : `<button class="btn sm" data-act="open-doc" data-id="${d.id}">看结果</button>`}
          <button class="btn sm danger" data-act="del-doc" data-id="${d.id}">删</button>
        </div>
      </div>`;
    }
    out += `</div>`;
  }
  out += `</div>`;
  return out;
}

/* ---------------- 小倍数图 ---------------- */
function renderSmallMultiples() {
  const items = S.smallMultiples || [];
  if (!items.length) {
    return `<div class="card"><div class="empty"><div class="empty-emoji">${iconSvg('chart', 30, '')}</div>
      还没有足够的连续数据画走势<br>
      <span class="fs12">上传体检报告，或在「连续记录」里手动记几条</span></div></div>`;
  }
  let out = `<div class="sm-grid">`;
  for (const it of items) {
    const abn = it.abnormal_count || 0;
    out += `<div class="sm-cell" data-act="zoom-metric" data-code="${esc(it.code)}"
      data-name="${esc(it.name)}" title="点击查看大图">
      <div class="sm-head">
        <span class="sm-name">${esc(it.name)}</span>
        ${abn ? `<span class="sm-badge">${abn} 异常</span>` : ''}
      </div>
      <div class="sm-chart" id="sm-${esc(it.code)}"></div>
      <div class="sm-foot">
        <span class="sm-latest">${it.latest} <i>${esc(it.unit || '')}</i></span>
        <span class="sm-range">${it.min} – ${it.max}</span>
      </div>
    </div>`;
  }
  out += `</div>`;
  return out;
}

/* ---------------- 内联加粗 ---------------- */
function inlineBold(s) {
  return esc(s).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>');
}

function kpi(label, d, unit, cls, sub) {
  if (!d) return `<div class="kpi"><div class="kpi-label">${esc(label)}</div>
    <div class="kpi-value muted">—</div><div class="kpi-sub">${esc(sub || '')}</div></div>`;
  return `<div class="kpi ${cls || ''}">
    <div class="kpi-label">${esc(label)}</div>
    <div class="kpi-value">${d.value}<span class="unit">${esc(d.unit || unit || '')}</span></div>
    <div class="kpi-sub">${esc(sub || '')} · ${esc(String(d.date || ''))}</div>
  </div>`;
}

/* ---------------- 诊断方案 ---------------- */
function renderPlan() {
  let out = `<div class="section"><span class="section-title">▤ 诊断方案</span>
    <span class="section-desc">基于真实指标的分层方案</span>
    <div class="section-action">
      <button class="btn sm primary" data-act="gen-plan">生成方案</button>
    </div></div>`;
  if (!S.plans.length) {
    out += `<div class="card"><div class="empty"><div class="empty-emoji">${iconSvg('layers', 30)}</div>
      还没有方案。<br><span class="fs12">点「生成方案」，系统会按你的指标算出 P0/P1/P2 分层动作。</span>
      </div></div>`;
    return out;
  }
  for (const p of S.plans) {
    out += `<div class="card mb12">
      <div class="flex gap9 wrap mb12">
        <span class="doc-name">${esc(p.title)}</span>
        <span class="tag ${p.risk_level === 'high' ? 'red' : p.risk_level === 'mid' ? 'orange' : 'green'}">
          ${esc(p.risk_level)}</span>
        <span class="tag">${esc(p.tier)}</span>
        <span class="fs11 muted">${esc(String(p.created_at || '').slice(0, 16))}</span>
        <span style="margin-left:auto"></span>
        <button class="btn sm" data-act="open-plan" data-id="${p.id}">展开</button>
        <button class="btn sm danger" data-act="del-plan" data-id="${p.id}">删</button>
      </div>
      <div class="fs12 muted">${escE(p.summary)}</div>
    </div>`;
  }
  return out;
}

/* ============================================================
   指标趋势
   ------------------------------------------------------------
   ★ 改版：**小倍数（small multiples）**
     用户原话：「趋势的图表分析非常的不直观，真实都是单纯堆积」
     原来 8 条线挤一张图 → 现在一个指标一张独立小图，
     2×3 / 3×2 网格，点开展开成大图（带坐标轴 + 数据表）。
   ============================================================ */
/* ★ 2026-12-06：KPI（关键指标速览）—— 抽成独立函数，
   供「健康总览 · 摘要」分段调用。 */
function renderKpiGrid() {
  const latest = {};
  for (const x of (S.metrics || [])) latest[x.code] = x;
  const bmi = latest['bmi'], ldl = latest['ldl'], ua = latest['ua'], tg = latest['tg'];
  if (!bmi && !ldl && !ua && !tg) return '';
  return `<div class="kpi-grid">
    ${kpi('BMI', bmi, '', bmi && bmi.value > 23.9 ? 'bad' : 'good', '目标 <24')}
    ${kpi('低密度脂蛋白', ldl, 'mmol/L', ldl && ldl.value > 3.37 ? 'bad' : 'good', '目标 <3.37')}
    ${kpi('尿酸', ua, 'μmol/L', ua && ua.value > 428 ? 'warn' : 'good', '目标 <420')}
    ${kpi('甘油三酯', tg, 'mmol/L', tg && tg.value > 1.7 ? 'warn' : 'good', '目标 <1.7')}
  </div>`;
}

/* ★ 2026-12-06：趋势 —— 现在是「健康总览」的内嵌分段（不再是平级 tab）。
   renderTrendBody 是内容本体；renderTrend 保留为兼容旧入口。 */
function renderTrendBody() {
  const items = S.smallMultiples || [];
  if (!items.length) {
    return `<div class="card"><div class="empty"><div class="empty-emoji">${iconSvg('chart', 30, '')}</div>
      还没有足够的连续数据画走势。<br>
      <span class="fs12">上传体检报告，或用上面的「快捷录入」记几条</span></div></div>`;
  }

  let out = `<div class="section"><span class="section-title">${iconSvg('chart', 15, '')} 指标小倍数图</span>
    <span class="section-desc">一个指标一张图 · 点开看大图 · 红点=异常 · 浅色带=参考区间</span>
    <div class="section-action">
      <select class="select" id="codeFilter" style="padding:4px 9px">
        <option value="">全部指标</option>
        ${items.map(i => `<option value="${esc(i.code)}" ${S.codeFilter === i.code ? 'selected' : ''}>
          ${esc(i.name)}</option>`).join('')}
      </select>
    </div></div>`;

  const shown = S.codeFilter ? items.filter(i => i.code === S.codeFilter) : items;
  out += `<div class="sm-grid ${shown.length <= 3 ? 'sm-grid-3' : ''}">`;
  for (const it of shown) {
    const abn = it.abnormal_count || 0;
    out += `<div class="sm-cell" data-act="zoom-metric" data-code="${esc(it.code)}"
      data-name="${esc(it.name)}" title="点击查看大图">
      <div class="sm-head">
        <span class="sm-name">${esc(it.name)}</span>
        ${abn ? `<span class="sm-badge">${abn} 异常</span>` : ''}
      </div>
      <div class="sm-chart" id="sm-${esc(it.code)}"></div>
      <div class="sm-foot">
        <span class="sm-latest">${it.latest} <i>${esc(it.unit || '')}</i></span>
        <span class="sm-range">${it.min} – ${it.max}</span>
      </div>
    </div>`;
  }
  out += `</div>`;

  // ---- 核心指标合并折线（保留，但改成「相关指标同量纲才画」）----
  if (!S.codeFilter) {
    out += `<div class="section" style="margin:18px 0 8px">
      <span class="section-title">${iconSvg('link', 15, '')} 同类指标对照</span>
      <span class="section-desc">只画同一量纲的指标，避免挤在一起看不清</span></div>`;
    const groups = [
      { name: '血压 (mmHg)', codes: ['sbp', 'dbp'] },
      { name: '血脂 (mmol/L)', codes: ['tc', 'tg', 'ldl', 'hdl'] },
      { name: '代谢', codes: ['glu', 'hba1c', 'ua'] },
    ];
    for (const g of groups) {
      const rows = (S.metrics || []).filter(m => g.codes.includes(m.code));
      if (rows.length < 2) continue;
      out += `<div class="chart-card">
        <div class="chart-head"><span class="chart-title">${esc(g.name)}</span>
          <span class="chart-sub">红点 = 异常值</span></div>
        <div class="chart" id="chG-${esc(g.codes[0])}"></div>
      </div>`;
    }
  }

  // ---- 指标分布热力图 ----
  out += `<div class="section" style="margin:18px 0 8px">
    <span class="section-title">${iconSvg('fire', 15, '')} 指标分布热力图</span>
    <span class="section-desc">年份 × 指标，颜色=超标程度</span></div>`;
  out += `<div class="chart-card">
    <div class="chart-head"><span class="chart-title">全指标年度矩阵</span>
      <span class="chart-sub">悬停看具体数值</span></div>
    <div class="chart xl" id="chMetricHeat"></div>
  </div>`;

  return out;
}

/* ★ 兼容旧入口（深链接 / 收藏指向 trend）—— 直接跳到总览的「趋势」分段 */
function renderTrend() {
  S.ovTab = 'trend';
  if (window.HC2 && window.HC2.renderOverview) return window.HC2.renderOverview(S);
  return renderTrendBody();
}

/* ============================================================
   ★ 病历资料（上传 / 解析 / 拍照识别）
   ============================================================ */
function renderDocs() {
  let out = `<div class="section"><span class="section-title">${iconSvg('attachment', 15, '')} 病历资料</span>
    <span class="section-desc">上传病历 / 体检报告 / 化验单，AI 解析成结构化指标</span></div>`;
  out += renderUploadZone();

  // ---- 解析结果 ----
  const parsed = (S.documents || []).filter(d => d.status === 'parsed');
  if (parsed.length) {
    out += `<div class="section"><span class="section-title">${iconSvg('microscope', 15, '')} 解析结果</span>
      <span class="section-desc">已进总览与趋势</span></div>`;
    for (const d of parsed) {
      const p = d.parsed || {};
      out += `<div class="card mb12">
        <div class="flex gap9 wrap mb12" style="align-items:baseline">
          <span class="find-name">${esc(d.title || d.file_name)}</span>
          <span class="tag">${esc(d.doc_type || '')}</span>
          ${p.exam_date ? `<span class="tag blue">${esc(p.exam_date)}</span>` : ''}
          ${p.confidence ? `<span class="tag ${p.confidence === 'high' ? 'green'
            : p.confidence === 'medium' ? 'orange' : 'red'}">
            置信度 ${esc(p.confidence)}</span>` : ''}
        </div>
        ${p.summary ? `<div class="fs12 mb12">${escE(p.summary)}</div>` : ''}
        ${p.conclusion ? `<div class="doc-quote">${esc(p.conclusion)}</div>` : ''}
        ${(p.metrics || []).length ? `<table class="tbl">
          <thead><tr><th>指标</th><th class="num">值</th><th>参考</th><th>状态</th></tr></thead>
          <tbody>${p.metrics.map(m => `<tr>
            <td>${esc(m.name)}</td>
            <td class="num">${m.value} ${esc(m.unit || '')}</td>
            <td class="fs11 muted mono">${m.ref_low || m.ref_high
              ? `${m.ref_low || '—'}-${m.ref_high || '—'}` : esc(m.ref_text || '—')}</td>
            <td><span class="tag ${m.flag === 'high' ? 'red' : m.flag === 'low' ? 'blue'
              : m.flag === 'normal' ? 'green' : 'orange'}">${esc(m.flag || '')}</span></td>
          </tr>`).join('')}</tbody></table>` : ''}
        ${(p.text_findings || []).length ? `<div class="mt12">
          ${p.text_findings.map(t => `<div class="doc-quote">
            <b>${esc(t.title || '')}</b> ${escE(t.text || '')}</div>`).join('')}</div>` : ''}
        ${(p.medications || []).length ? `<div class="fs12 mt12">
          报告提及用药：${p.medications.map(m => `<span class="tag">${esc(m)}</span>`).join(' ')}</div>` : ''}
      </div>`;
    }
  }

  // ---- ★ 拍照识别卡路里 ----
  out += `<div class="section"><span class="section-title">${iconSvg('camera', 15, '')} 拍照识别实物卡路里</span>
    <span class="section-desc">拍一餐 → AI 识别食物 + 估算热量/蛋白/碳水/脂肪</span></div>`;
  out += renderFoodZone();

  if ((S.meals || []).length) {
    out += `<div class="section"><span class="section-title">${iconSvg('ricebowl', 15, '')} 饮食记录</span>
      <span class="section-desc">${S.meals.length} 餐</span></div>`;
    for (const m of S.meals.slice(0, 20)) {
      out += `<div class="card mb12">
        <div class="flex gap9 wrap mb12" style="align-items:baseline">
          <span class="find-name">${esc(m.meal_type || '一餐')}</span>
          <span class="find-val">${Math.round(m.kcal || 0)} kcal</span>
          <span class="tag">P ${Math.round(m.protein || 0)}g</span>
          <span class="tag">C ${Math.round(m.carb || 0)}g</span>
          <span class="tag">F ${Math.round(m.fat || 0)}g</span>
          ${m.confidence ? `<span class="tag ${m.confidence === 'high' ? 'green'
            : m.confidence === 'medium' ? 'orange' : 'red'}">${esc(m.confidence)}</span>` : ''}
          <span class="fs11 muted">${esc(String(m.eaten_at || '').slice(0, 10))}</span>
        </div>
        ${(m.foods || []).length ? `<div class="fs11 muted">${m.foods.map(f =>
          esc(f.name || '') + ' ' + (f.amount ? `（${esc(f.amount)}）` : '')).join(' · ')}</div>` : ''}
        ${m.note ? `<div class="fs11 muted mt12">${escE(m.note)}</div>` : ''}
        <!-- ★ 2026-12-02：DELETE /api/meals/{meal_id} 之前是孤儿路由（后端有、前端没入口）。
             拍照识别难免认错，没有删除入口用户只能干瞪眼 —— 补上。 -->
        <div class="flex gap9 mt12">
          <button class="btn sm danger" data-act="del-meal" data-id="${m.id}">删</button>
        </div>
      </div>`;
    }
  }

  return out;
}

/* ---------------- 拍照识别区 ---------------- */
function renderFoodZone() {
  return `<div class="card up-card">
    <div class="up-drop" id="foodDrop">
      <div class="up-ico">${iconSvg('camera', 26, '')}</div>
      <div class="up-t">拍一餐照片，AI 帮你算热量</div>
      <div class="up-sub">支持 png / jpg / webp · 可以补充一句描述让识别更准</div>
      <div class="up-row">
        <input class="input" id="foodDesc" placeholder="例如：一碗米饭、两个煎蛋、一份炒青菜"
          style="flex:1;min-width:180px">
        <button class="btn primary" data-act="pick-food">选择照片</button>
        <input type="file" id="foodFile" style="display:none"
          accept="image/png,image/jpeg,image/webp">
      </div>
    </div>
    <div id="foodResult"></div>
  </div>`;
}

/* ============================================================
   ★ 连续记录（手动记指标）
   ============================================================ */
function renderLog() {
  const specs = S.logSpecs || [];
  let out = `<div class="section"><span class="section-title">${iconSvg('pen', 15, '')} 连续记录</span>
    <span class="section-desc">每天记几个数字，两周就能看出趋势</span></div>`;

  // ---- 快速记录表单 ----
  out += `<div class="card mb12">
    <div class="log-grid">`;
  for (const sp of specs) {
    const hasRange = sp.low || sp.high;
    out += `<label class="log-item">
      <span class="log-lab">${esc(sp.name)}${sp.unit ? ` <i>${esc(sp.unit)}</i>` : ''}</span>
      <input class="input" type="number" step="0.1" data-log-key="${esc(sp.key)}"
        placeholder="${hasRange ? `${sp.low || '—'} ~ ${sp.high || '—'}` : esc(sp.hint || '')}">
      <button class="btn sm primary" data-act="log-metric" data-key="${esc(sp.key)}">记</button>
    </label>`;
  }
  out += `</div>
    <div class="fs11 muted mt12">${iconSvg('bulb', 13, '')} 记「体重」请固定在晨起空腹、如厕后；记「睡眠时长」填实际睡着的时长；
      记「腰围」在脐水平、自然呼气末量</div>
    <div class="log-modes">
      <span class="log-mode-l">或者：</span>
      <button class="btn sm" data-act="go-view" data-view="docs">${iconSvg('attachment', 13, '')} 上传病历 / 体检报告</button>
      <button class="btn sm" data-act="pick-food">${iconSvg('camera', 13, '')} 拍照识别实物卡路里</button>
      <input type="file" id="foodFile" style="display:none"
        accept="image/png,image/jpeg,image/webp">
    </div>
  </div>`;

  // ---- 最近记录 ----
  out += `<div class="section"><span class="section-title">${iconSvg('clipboard', 15, '')} 最近记录</span>
    <span class="section-desc">按指标分组 · 点一条可删除</span></div>`;
  out += `<div id="logList"><div class="muted fs12">加载中…</div></div>`;
  return out;
}

/* ---------------- 拉取并渲染最近记录 ---------------- */
async function loadLogList() {
  const box = $('#logList');
  if (!box) return;
  try {
    const r = await api('/api/metrics/log?member_id=' + S.memberId);
    const items = r.items || [];
    if (!items.length) {
      box.innerHTML = `<div class="card"><div class="empty">
        <div class="empty-emoji">${iconSvg('pen', 30, '')}</div>还没有连续记录<br>
        <span class="fs12">上面选一个指标，记下今天的数字</span></div></div>`;
      return;
    }
    // 按指标分组，倒序
    const byKey = {};
    for (const l of items) {
      const k = l.metric_key;
      (byKey[k] = byKey[k] || []).push(l);
    }
    const specs = {};
    for (const sp of (r.specs || [])) specs[sp.key] = sp;
    const keys = Object.keys(byKey).sort((a, b) =>
      byKey[b].length - byKey[a].length);
    box.innerHTML = keys.map(k => {
      const rows = byKey[k].slice().reverse();
      const sp = specs[k] || {};
      const vals = rows.map(x => Number(x.value) || 0);
      const last = vals[0];
      const avg = vals.reduce((a, b) => a + b, 0) / vals.length;
      const bad = sp.low && last < sp.low ? 'low'
        : (sp.high && last > sp.high ? 'high' : '');
      return `<div class="card mb12">
        <div class="flex gap9 wrap mb12" style="align-items:baseline">
          <span class="find-name">${esc(sp.name || k)}</span>
          <!-- ★ 2026-12-02：原来用内联 style="color:var(--accent)"（品牌色原值 #6ED6A8）。
               内联样式压过任何样式表，所以 CSS 改不动 —— 白底上只有 1.74:1，
               单位标签（kg/mmHg/kcal…）跟着一起看不清（实测 7 处 <3.0）。
               → 改用「文字版」令牌 --ui-accent-text（亮色下已压深，实测 ≥5:1）。 -->
          <span class="find-val" style="${bad ? '' : 'color:var(--ui-accent-text)'}">
            ${last} <i style="font-style:normal;font-size:11px">${esc(sp.unit || '')}</i></span>
          ${bad ? `<span class="tag ${bad === 'high' ? 'red' : 'blue'}">${bad === 'high' ? '偏高' : '偏低'}</span>`
            : '<span class="tag green">达标</span>'}
          <span class="tag">${rows.length} 次</span>
          <span class="tag">均 ${Math.round(avg * 10) / 10}</span>
          ${sp.low || sp.high ? `<span class="tag">目标 ${sp.low || '—'} ~ ${sp.high || '—'}</span>` : ''}
        </div>
        <table class="tbl"><thead><tr><th>时间</th><th class="num">值</th><th>来源</th><th></th></tr></thead>
        <tbody>${rows.slice(0, 12).map(x => `<tr>
          <td class="mono fs11">${esc(String(x.measured_at || '').slice(0, 16))}</td>
          <td class="num">${x.value} ${esc(x.unit || '')}</td>
          <td class="fs11 muted">${esc({ manual: '手动', photo: '拍照', device: '设备',
            import: '导入' }[x.source] || x.source || '')}</td>
          <td class="num"><button class="btn sm danger" data-act="del-log" data-id="${x.id}">删</button></td>
        </tr>`).join('')}</tbody></table>
        ${rows.length > 12 ? `<div class="fs11 muted mt12">只显示最近 12 条，共 ${rows.length} 条</div>` : ''}
      </div>`;
    }).join('');
    // 删除按钮
    $$('#logList [data-act="del-log"]').forEach(el => {
      el.onclick = async (ev) => {
        ev.stopPropagation();
        await api('/api/metrics/log/' + el.dataset.id, { method: 'DELETE' });
        toast('已删除', 'ok');
        loadLogList();
        loadView();
      };
    });
  } catch (e) {
    box.innerHTML = `<div class="fs12" style="color:var(--alarm)">加载失败：${escE(e.message)}</div>`;
  }
}

/* ---------------- 用药与随访 ---------------- */
function renderMed() {
  let out = `<div class="section"><span class="section-title">${iconSvg('capsule', 15, '')} 用药</span>
    <span class="section-desc">含用药前必查项</span></div>`;
  if (!S.medications.length) {
    out += `<div class="card"><div class="empty"><div class="empty-emoji">${iconSvg('capsule', 30, '')}</div>没有用药记录</div></div>`;
  }
  for (const m of S.medications) {
    out += `<div class="card mb12">
      <div class="flex gap9 wrap mb12" style="align-items:baseline">
        <span class="find-name">${esc(m.name)}</span>
        <span class="tag ${m.status === 'active' ? 'green' : m.status === 'stopped' ? 'red' : 'orange'}">${esc(m.status)}</span>
        ${m.duration ? `<span class="tag">${esc(m.duration)}</span>` : ''}
      </div>
      ${m.purpose ? `<div class="fs12 muted mb12">${esc(m.purpose)}</div>` : ''}
      ${m.dose ? `<div class="fs12 mb12"><b>剂量：</b>${esc(m.dose)}</div>` : ''}
      ${m.precheck ? `<div class="action-check" style="color:var(--alarm);background:var(--alarm-soft)">${iconSvg('warning', 12, '')} 用药前必查：${escE(m.precheck)}</div>` : ''}
      ${m.interaction ? `<div class="fs12 mt12" style="color:var(--warn)">${iconSvg('warning', 12, '')} ${esc(m.interaction)}</div>` : ''}
      ${m.note ? `<div class="fs11 muted mt12">${escE(m.note)}</div>` : ''}
      <!-- ★ 2026-12-02：PATCH /api/medications/{mid} 之前是孤儿路由（后端有、前端没入口）。
           用药状态（active/stopped）只能靠后端改 —— 用户没法记录「这药停了」。
           补上停药/恢复按钮。 -->
      <div class="flex gap9 mt12">
        <button class="btn sm ${m.status === 'stopped' ? 'ok' : ''}"
                data-act="toggle-med" data-id="${m.id}"
                data-status="${esc(m.status || 'active')}">
          ${m.status === 'stopped' ? '恢复用药' : '标记停药'}
        </button>
      </div>
    </div>`;
  }

  out += `<div class="section"><span class="section-title">${iconSvg('clipboard', 15, '')} 随访任务</span>
    <span class="section-desc">${S.tasks.filter(t => t.status === 'pending').length} 项待办</span></div>`;
  if (!S.tasks.length) {
    out += `<div class="card"><div class="empty"><div class="empty-emoji">${iconSvg('clipboard', 30, '')}</div>暂无随访任务</div></div>`;
  } else {
    out += `<div class="card"><table class="tbl"><thead><tr>
      <th>任务</th><th>科室</th><th>期限</th><th>层级</th><th>状态</th><th></th>
      </tr></thead><tbody>`;
    for (const t of S.tasks) {
      out += `<tr>
        <td>${esc(t.title)}<div class="fs11 muted" style="max-width:380px">${escE(String(t.why || '').slice(0, 80))}</div></td>
        <td class="fs11">${esc(t.department || '—')}</td>
        <td class="mono fs11">${esc(t.due_at || '')}</td>
        <td><span class="tag ${t.tier === 'P0' ? 'red' : t.tier === 'P1' ? 'orange' : 'blue'}">${esc(t.tier)}</span></td>
        <td><span class="tag ${t.status === 'done' ? 'green' : t.status === 'skipped' ? '' : 'orange'}">${esc(t.status)}</span></td>
        <td><button class="btn sm ok" data-act="done-task" data-id="${t.id}">完成</button>
          <button class="btn sm" data-act="skip-task" data-id="${t.id}">跳过</button></td>
      </tr>`;
    }
    out += `</tbody></table></div>`;
  }

  out += `<div class="section"><span class="section-title">${iconSvg('target', 15, '')} 生活方式处方</span>
    <span class="section-desc">可量化的日常目标</span></div><div class="card">`;
  if (!S.prescriptions.length) {
    out += `<div class="empty">暂无处方</div>`;
  } else {
    out += `<table class="tbl"><thead><tr><th>维度</th><th>目标</th><th>进度</th></tr></thead><tbody>`;
    for (const p of S.prescriptions) {
      const prog = p.target_value ? Math.min(100, Math.round((p.current_value / p.target_value) * 100)) : 0;
      out += `<tr>
        <td style="white-space:nowrap"><b>${esc(p.dimension)}</b></td>
        <td><div class="fs12">${esc(p.target)}</div>
          <div class="fs11 muted" style="margin-top:3px">${escE(p.detail || '')}</div></td>
        <td style="width:130px">
          ${p.target_value ? `<div class="fs11 mono">${p.current_value || '—'} / ${p.target_value} ${esc(p.unit || '')}</div>
            <div style="height:4px;border-radius:2px;background:rgba(255,255,255,.1);margin-top:4px">
              <div style="height:4px;border-radius:2px;width:${prog}%;background:var(--accent)"></div></div>` : ''}
        </td></tr>`;
    }
    out += `</tbody></table>`;
  }
  out += `</div>`;
  return out;
}

/* ---------------- 知识库 ---------------- */
function renderKb() {
  const cats = S.meta.categories || [];
  let out = `<div class="section"><span class="section-title">${iconSvg('books', 15, '')} 医学知识库</span>
    <span class="section-desc">每条都有指南出处</span></div>`;
  out += `<div class="flex gap9 wrap mb12">
    <span class="tag green">${S.skills.length} 个 skill</span>
    ${cats.map(c => `<span class="tag">${esc(c)}</span>`).join('')}
  </div>`;
  out += `<div class="card-grid">`;
  for (const s of S.skills) {
    out += `<div class="skill">
      <div class="skill-top">
        <span class="skill-name">${esc(s.name)}</span>
        <span class="tag purple">${esc(s.category)}</span>
        ${s.evidence ? `<span class="tag green">${esc(s.evidence)}</span>` : ''}
      </div>
      <div class="skill-summary">${escE(s.summary)}</div>
      ${s.guideline ? `<div class="skill-guide">${iconSvg('attachment', 12, '')} ${escE(s.guideline)}</div>` : ''}
      ${s.warning ? `<div class="skill-warn">${iconSvg('warning', 12, '')} ${escE(s.warning)}</div>` : ''}
      <div class="mt12"><button class="btn sm" data-act="open-skill" data-code="${esc(s.code)}">查看全文</button></div>
    </div>`;
  }
  out += `</div>`;

  out += `<div class="section"><span class="section-title">${iconSvg('alarm', 15, '')} 红旗症状</span>
    <span class="section-desc">出现即就医，不等体检</span></div><div class="card"><table class="tbl">
    <thead><tr><th>症状</th><th>可能指向</th><th>去哪个科</th><th>紧急度</th></tr></thead><tbody>`;
  for (const r of S.meta.red_flags) {
    out += `<tr>
      <td>${esc(r.symptom)}</td>
      <td class="fs11 muted">${esc(r.points_to)}</td>
      <td class="fs11">${esc(r.department)}</td>
      <td><span class="tag ${r.urgency === 'emergency' ? 'red' : r.urgency === 'urgent' ? 'orange' : ''}">${esc(r.urgency)}</span></td>
    </tr>`;
  }
  out += `</tbody></table></div>`;
  return out;
}

/* ---------------- 家庭成员 ---------------- */
function renderPeople() {
  const ms = S.meta.members || [];
  let out = `<div class="section"><span class="section-title">${iconSvg('users', 15, '')} 家庭成员</span>
    <span class="section-desc">${ms.length} 位 · 可添加</span>
    <div class="section-action"><button class="btn sm primary" data-act="add-member">＋ 新增</button></div></div>
    <div class="card-grid">`;
  for (const m of ms) {
    out += `<div class="skill">
      <div class="skill-top">
        <span class="skill-name">${esc(m.name)}</span>
        <span class="tag">${esc(m.relation || '')}</span>
        ${m.id === S.memberId ? '<span class="tag green">当前</span>' : ''}
      </div>
      <div class="person-tags" style="display:flex;flex-wrap:wrap;gap:5px;margin-bottom:7px">
        <span class="tag">${m.height_cm ? m.height_cm + ' cm' : '—'}</span>
        <span class="tag">${m.weight_kg ? m.weight_kg + ' kg' : '—'}</span>
        <span class="tag ${m.abnormal_count ? 'red' : 'green'}">${m.abnormal_count || 0} 项异常</span>
        <span class="tag">${m.metric_count || 0} 条指标</span>
      </div>
      ${m.chronic ? `<div class="fs11 muted" style="line-height:1.7">${esc(m.chronic)}</div>` : ''}
      ${m.note ? `<div class="fs11 muted" style="line-height:1.7;margin-top:6px">${escE(m.note)}</div>` : ''}
      <div class="flex gap9 mt12">
        <button class="btn sm ok" data-act="pick-member" data-id="${m.id}">查看</button>
        <button class="btn sm" data-act="edit-member" data-id="${m.id}">编辑</button>
        <!-- ★ 2026-12-02：DELETE /api/members/{mid} 之前是孤儿路由（后端有、前端没入口）。
             加错了成员只能留着。补上删除按钮（当前成员禁止删，防止把界面删空）。 -->
        ${m.id !== S.memberId ? `<button class="btn sm danger" data-act="del-member" data-id="${m.id}">删</button>` : ''}
      </div>
    </div>`;
  }
  out += `</div>`;
  return out;
}

// ================================================================
// 交互
// ================================================================
function wireContent() {
  $$('#content [data-act]').forEach(el => {
    el.onclick = (ev) => { ev.stopPropagation(); onAction(el.dataset.act, el); };
  });
  /* ★ 2026-12-06：v5-health-v2.js 的动作（hc2-*）走自己的处理器 */
  if (window.HC2 && window.HC2.wire) window.HC2.wire(document.querySelector('#content'), S);
  const box = $('#askBox');
  if (box) {
    box.onkeydown = (e) => {
      if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); }
    };
  }
  const sendBtn = $('#btnSend');
  if (sendBtn) sendBtn.onclick = send;
  const cf = $('#codeFilter');
  if (cf) cf.onchange = (e) => { S.codeFilter = e.target.value; render(); };

  // ---- ★ 上传：文件选择 + 拖拽 ----
  const upFile = $('#upFile');
  if (upFile) upFile.onchange = (e) => {
    const f = e.target.files && e.target.files[0];
    if (f) doUpload(f);
    upFile.value = '';
  };
  const upDrop = $('#upDrop');
  if (upDrop) {
    upDrop.ondragover = (e) => {
      e.preventDefault(); upDrop.classList.add('drag');
    };
    upDrop.ondragleave = () => upDrop.classList.remove('drag');
    upDrop.ondrop = (e) => {
      e.preventDefault(); upDrop.classList.remove('drag');
      const f = e.dataTransfer?.files?.[0];
      if (f) doUpload(f);
    };
  }
  const foodFile = $('#foodFile');
  if (foodFile) foodFile.onchange = (e) => {
    const f = e.target.files && e.target.files[0];
    if (f) doFoodPhoto(f);
    foodFile.value = '';
  };
  const foodDrop = $('#foodDrop');
  if (foodDrop) {
    foodDrop.ondragover = (e) => { e.preventDefault(); foodDrop.classList.add('drag'); };
    foodDrop.ondragleave = () => foodDrop.classList.remove('drag');
    foodDrop.ondrop = (e) => {
      e.preventDefault(); foodDrop.classList.remove('drag');
      const f = e.dataTransfer?.files?.[0];
      if (f) doFoodPhoto(f);
    };
  }

  mountHealthCharts();
}

/* ============================================================
   ★ 上传病历 / 体检报告
   ============================================================ */
async function doUpload(file) {
  const typeSel = $('#upType');
  const docType = typeSel ? typeSel.value : '体检报告';
  const fd = new FormData();
  fd.append('file', file);
  fd.append('member_id', String(S.memberId));
  fd.append('doc_type', docType);
  fd.append('title', file.name);
  // 上传时给个进度提示
  const t = toast('正在上传 ' + file.name + ' …');
  try {
    const r = await fetch('/api/documents/upload', { method: 'POST', body: fd });
    if (!r.ok) {
      let msg = r.statusText;
      try { const j = await r.json(); msg = j.detail || msg; } catch (e) {}
      throw new Error(msg);
    }
    const j = await r.json();
    toast('已上传，正在解析…', 'ok');
    // 上传完直接解析
    const p = await api(`/api/documents/${j.id}/parse`, { method: 'POST' });
    const n = p.imported?.count || 0;
    toast(`解析完成：${(p.parsed?.metrics || []).length} 项指标，${n} 项已进总览`, 'ok');
    S.documents = (await api('/api/documents?member_id=' + S.memberId)).items;
    await loadView();
  } catch (e) {
    toast('上传失败：' + e.message, 'err');
  }
}

/* ============================================================
   ★ 拍照识别卡路里
   ============================================================ */
async function doFoodPhoto(file) {
  const descEl = $('#foodDesc');
  const desc = descEl ? descEl.value.trim() : '';
  const box = $('#foodResult');
  if (box) box.innerHTML = `<div class="muted fs12">正在识别 ${file.name}…</div>`;
  const fd = new FormData();
  fd.append('file', file);
  fd.append('member_id', String(S.memberId));
  fd.append('description', desc);
  fd.append('save', '1');
  try {
    const r = await fetch('/api/food/photo', { method: 'POST', body: fd });
    const j = await r.json();
    if (!r.ok) throw new Error(j.detail || r.statusText);
    if (box) box.innerHTML = renderFoodResult(j);
    toast(`识别完成：约 ${Math.round(j.total_kcal)} kcal`, 'ok');
    S.meals = (await api('/api/meals?member_id=' + S.memberId)).items;
  } catch (e) {
    if (box) box.innerHTML = `<div class="fs12" style="color:var(--alarm)">识别失败：${escE(e.message)}</div>`;
    toast('识别失败：' + e.message, 'err');
  }
}

function renderFoodResult(j) {
  const foods = j.foods || [];
  return `<div class="food-res">
    <div class="fr-head">
      <div class="fr-kcal"><b>${Math.round(j.total_kcal || 0)}</b><span>kcal</span></div>
      <div class="fr-macros">
        <span>蛋白 <b>${Math.round(j.total_protein || 0)}</b>g</span>
        <span>碳水 <b>${Math.round(j.total_carb || 0)}</b>g</span>
        <span>脂肪 <b>${Math.round(j.total_fat || 0)}</b>g</span>
      </div>
      <div class="fr-tags">
        <span class="tag">${esc(j.meal_type || '')}</span>
        <span class="tag ${j.confidence === 'high' ? 'green'
          : j.confidence === 'medium' ? 'orange' : 'red'}">置信度 ${esc(j.confidence || '')}</span>
      </div>
    </div>
    ${foods.length ? `<table class="tbl mt12">
      <thead><tr><th>食物</th><th>份量</th><th class="num">热量</th><th class="num">蛋白</th>
        <th class="num">碳水</th><th class="num">脂肪</th></tr></thead>
      <tbody>${foods.map(f => `<tr>
        <td>${esc(f.name || '')}</td>
        <td class="fs11 muted">${esc(f.amount || '')}</td>
        <td class="num">${f.kcal || 0}</td>
        <td class="num muted">${f.protein || 0}</td>
        <td class="num muted">${f.carb || 0}</td>
        <td class="num muted">${f.fat || 0}</td>
      </tr>`).join('')}</tbody></table>` : ''}
    ${j.notes ? `<div class="fs11 muted mt12">${iconSvg('bulb', 12, '')} ${esc(j.notes)}</div>` : ''}
    <div class="fs11 muted mt12">已记入饮食记录，并同步一条当日热量</div>
  </div>`;
}

/* ============================================================
   ★ 小倍数图 → 展开大图
   ============================================================ */
async function openMetricBig(code, name) {
  let item = (S.smallMultiples || []).find(x => x.code === code);
  if (!item) {
    try {
      const r = await api(`/api/metric-series?member_id=${S.memberId}&code=${encodeURIComponent(code)}`);
      item = { code, name: r.name || name, unit: r.unit || '', points: r.items,
               ref_low: 0, ref_high: 0 };
    } catch (e) { toast('没有这个指标的数据', 'err'); return; }
  }
  const pts = item.points || [];
  const st = item.stats || {};
  let h = `<div class="row"><div class="row-label">最新</div>
    <div class="row-value"><b style="font-size:16px">${item.latest ?? '—'}</b>
      ${esc(item.unit || '')}
      <span class="tag ${item.abnormal_count ? 'red' : 'green'}">
        ${item.abnormal_count ? item.abnormal_count + ' 次异常' : '正常'}</span></div></div>`;
  if (item.ref_low || item.ref_high) {
    h += `<div class="row"><div class="row-label">参考区间</div>
      <div class="row-value">${item.ref_low || '—'} ~ ${item.ref_high || '—'} ${esc(item.unit || '')}</div></div>`;
  }
  h += `<div class="row"><div class="row-label">范围</div>
    <div class="row-value">${item.min} ~ ${item.max} ${esc(item.unit || '')}</div></div>`;
  h += `<div class="section" style="margin:14px 0 7px">
    <span class="section-title">走势</span>
    <span class="section-desc">浅色带 = 参考区间 · 红点 = 异常</span></div>
    <div class="chart lg" id="chBigMetric"></div>`;
  h += `<div class="section" style="margin:14px 0 7px">
    <span class="section-title">数据表</span>
    <span class="section-desc">${pts.length} 条</span></div>
    <table class="tbl"><thead><tr><th>日期</th><th class="num">值</th><th>状态</th><th>来源</th></tr></thead>
    <tbody>${pts.slice().reverse().map(p => `<tr>
      <td class="mono fs11">${esc(p.date || '')}</td>
      <td class="num">${p.value} ${esc(item.unit || '')}</td>
      <td><span class="tag ${p.flag && p.flag !== 'normal' ? 'red' : 'green'}">
        ${esc(p.flag || 'normal')}</span></td>
      <td class="fs11 muted">${esc(p.source === 'exam' ? '体检'
        : p.source === 'upload' ? '上传解析' : p.source === 'device' ? '设备'
        : p.source === 'photo' ? '拍照' : '手动')}</td>
    </tr>`).join('')}</tbody></table>`;

  openModal(`${name || item.name} · 趋势详情`, h,
    `<button class="btn" data-act="close">关闭</button>`);

  setTimeout(() => {
    const el = $('#chBigMetric');
    if (el && window.V5Health) V5Health.singleMetric(el, item);
  }, 80);
}

/* ============================================================
   ★ 资料解析结果详情
   ============================================================ */
function openDocDetail(d) {
  const p = d.parsed || {};
  let h = `<div class="fs12 muted mb12">${esc(d.file_name || '')} ·
    ${esc(d.doc_type || '')} · ${esc(String(d.created_at || '').slice(0, 16))}</div>`;
  if (p.summary) h += `<div class="fs12 mb12">${escE(p.summary)}</div>`;
  if (p.conclusion) h += `<div class="doc-quote">${esc(p.conclusion)}</div>`;
  if ((p.metrics || []).length) {
    h += `<table class="tbl mt12">
      <thead><tr><th>指标</th><th class="num">值</th><th>参考</th><th>状态</th></tr></thead>
      <tbody>${p.metrics.map(m => `<tr>
        <td>${esc(m.name)}</td>
        <td class="num">${m.value} ${esc(m.unit || '')}</td>
        <td class="fs11 muted mono">${m.ref_low || m.ref_high
          ? `${m.ref_low || '—'}-${m.ref_high || '—'}` : esc(m.ref_text || '—')}</td>
        <td><span class="tag ${m.flag === 'high' ? 'red' : m.flag === 'low' ? 'blue'
          : m.flag === 'normal' ? 'green' : 'orange'}">${esc(m.flag || '')}</span></td>
      </tr>`).join('')}</tbody></table>`;
  }
  if ((p.text_findings || []).length) {
    h += `<div class="mt12">${p.text_findings.map(t =>
      `<div class="doc-quote"><b>${esc(t.title || '')}</b> ${escE(t.text || '')}</div>`).join('')}</div>`;
  }
  if (p.confidence) {
    h += `<div class="fs11 muted mt12">AI 置信度：${esc(p.confidence)}
      ${p.confidence !== 'high' ? ' —— 数值建议对照原图核对一遍' : ''}</div>`;
  }
  openModal(d.title || '资料解析结果', h, `<button class="btn" data-act="close">关闭</button>`);
}

/* ================================================================
   图表挂载
   ================================================================ */
function mountHealthCharts() {
  if (!window.V5Health || !window.V5Chart) return;

  // ---- 指标趋势折线（总览页）----
  const trend = $('#chHealthTrend');
  if (trend) {
    // 只画核心代谢指标（太多线会糊）
    const core = ['bmi', 'ua', 'tg', 'ldl', 'hdl', 'glu', 'sbp', 'hba1c'];
    const rows = (S.metrics || []).filter(m => core.includes(m.code));
    V5Health.trendLines(trend, rows.length ? rows : (S.metrics || []), {
      empty: '还没有指标数据',
    });
  }

  // ---- 代谢综合征因子雷达 ----
  const radar = $('#chMetabolicRadar');
  if (radar) {
    const factors = buildMetabolicFactors();
    V5Health.metabolicRadar(radar, factors);
    const list = $('#chFactorList');
    if (list) {
      list.innerHTML = factors.map(f => {
        const over = f.limit && f.value > f.limit;
        const ratio = f.limit ? Math.round(f.value / f.limit * 100) : 0;
        return `<div class="fl-row ${over ? 'over' : 'ok'}">
          <div class="fl-name">${esc(f.name)}</div>
          <div class="fl-bar v5-bar"><span class="fl-fill v5-bar-fill" style="width:${Math.min(ratio, 100)}%"></span></div>
          <div class="fl-val">${f.value} <span class="fl-unit">${esc(f.unit || '')}</span></div>
          <div class="fl-ref">上限 ${f.limit}</div>
        </div>`;
      }).join('') || '<div class="chart-empty">还没有代谢因子数据</div>';
    }
  }

  // ---- 体检时间轴 ----
  const tl = $('#chExamTimeline');
  if (tl) V5Health.examTimeline(tl, S.exams || []);

  // ---- 指标分布热力图 ----
  const heat = $('#chMetricHeat');
  if (heat) V5Health.metricHeatmap(heat, S.metrics || []);

  // ---- 选中指标趋势 ----
  const mt = $('#chMetricTrend');
  if (mt) {
    const filter = S.codeFilter || '';
    const rows = filter
      ? (S.metrics || []).filter(m => m.code === filter)
      : (S.metrics || []).filter(m => ['bmi', 'ua', 'tg', 'ldl', 'hdl', 'glu', 'sbp'].includes(m.code));
    V5Health.trendLines(mt, rows, { empty: '在上方选一个指标看走势' });
  }

  // ---- ★ 小倍数图（总览页 + 趋势页共用）----
  const items = S.smallMultiples || [];
  for (const it of items) {
    const el = document.getElementById('sm-' + it.code);
    if (el) V5Health.smallMultiple(el, it);
  }

  // ---- ★ 同类指标对照（趋势页）----
  const groups = [
    { codes: ['sbp', 'dbp'] },
    { codes: ['tc', 'tg', 'ldl', 'hdl'] },
    { codes: ['glu', 'hba1c', 'ua'] },
  ];
  for (const g of groups) {
    const el = document.getElementById('chG-' + g.codes[0]);
    if (!el) continue;
    const rows = (S.metrics || []).filter(m => g.codes.includes(m.code));
    V5Health.trendLines(el, rows, { empty: '数据不足' });
  }
}

/**
 * 代谢综合征五因子：从指标里取 TG / HDL / 血压 / 肥胖 / 血糖
 * （腰围数据里没有，用 BMI 代替腹型肥胖判定）
 */
function buildMetabolicFactors() {
  const latest = {};
  for (const m of (S.metrics || [])) latest[m.code] = m;
  const pick = (codes) => {
    for (const c of codes) if (latest[c]) return latest[c];
    return null;
  };
  const defs = [
    { name: '甘油三酯', codes: ['tg'], limit: 1.7, unit: 'mmol/L' },
    { name: '高密度脂蛋白', codes: ['hdl'], limit: 1.0, unit: 'mmol/L' },
    { name: '收缩压', codes: ['sbp'], limit: 140, unit: 'mmHg' },
    { name: 'BMI（腹型肥胖）', codes: ['bmi'], limit: 28.0, unit: '' },
    { name: '空腹血糖', codes: ['glu', 'fbg', 'glucose'], limit: 6.1, unit: 'mmol/L' },
  ];
  const out = [];
  for (const d of defs) {
    const m = pick(d.codes);
    if (!m || m.value == null || !m.value) continue;
    out.push({ name: d.name, value: Number(m.value), limit: d.limit, unit: d.unit || m.unit || '' });
  }
  return out;
}

/* ================================================================
   ★ 交互深化：指标点开 → 趋势详情 → AI 解读 → 加入随访
   ================================================================ */
async function openMetricDetail(code, name) {
  const rows = (S.metrics || []).filter(m => m.code === code);
  if (!rows.length) return;
  const sorted = rows.slice().sort((a, b) => String(a.date).localeCompare(String(b.date)));
  const last = sorted[sorted.length - 1];
  const vals = sorted.map(r => Number(r.value) || 0);
  const abnormal = sorted.filter(r => r.flag && r.flag !== 'normal');
  const sticky = sorted.filter(r => (r.ref_high && r.value > r.ref_high) ||
                                  (r.ref_low && r.value < r.ref_low)).length;

  const first = sorted[0];
  const delta = first && last ? (Number(last.value) - Number(first.value)) : 0;

  let h = `<div class="row"><div class="row-label">当前值</div>
    <div class="row-value"><b style="font-size:16px">${last.value}</b> ${esc(last.unit || '')}
      <span class="tag ${last.flag && last.flag !== 'normal' ? 'red' : 'green'}">${esc(last.flag || '正常')}</span></div></div>`;
  h += `<div class="row"><div class="row-label">参考范围</div>
    <div class="row-value">${esc(last.ref_text || (last.ref_low + '-' + last.ref_high))}</div></div>`;
  h += `<div class="row"><div class="row-label">首次 / 最新</div>
    <div class="row-value">${esc(first.date)} · ${first.value} → ${esc(last.date)} · ${last.value}
      ${delta ? `<span class="tag ${delta > 0 ? 'red' : 'green'}">${delta > 0 ? '↑' : '↓'} ${Math.abs(delta).toFixed(1)}</span>` : ''}</div></div>`;
  h += `<div class="row"><div class="row-label">异常次数</div>
    <div class="row-value">${abnormal.length} / ${sorted.length} 次
      ${sticky >= 3 ? `<span class="tag red">${iconSvg('redcircle', 12, '')} 连续 ${sticky} 次超标</span>` : ''}</div></div>`;

  // 历年明细
  h += `<div class="section" style="margin:14px 0 7px"><span class="section-title">历年明细</span></div>
    <table class="tbl"><thead><tr><th>日期</th><th class="num">值</th><th>状态</th></tr></thead><tbody>
    ${sorted.slice().reverse().map(r => `<tr>
      <td class="mono fs11">${esc(r.date)}</td>
      <td class="num">${r.value} ${esc(r.unit || '')}</td>
      <td><span class="tag ${r.flag === 'high' ? 'red' : r.flag === 'low' ? 'blue' : r.flag === 'normal' ? 'green' : 'orange'}">${esc(r.flag || '')}</span></td>
    </tr>`).join('')}
    </tbody></table>`;

  // 迷你趋势
  h += `<div class="section" style="margin:14px 0 7px"><span class="section-title">走势</span></div>
    <div class="chart md" id="chMetricModal"></div>`;

  // AI 解读区
  h += `<div class="section" style="margin:14px 0 7px"><span class="section-title">${iconSvg('chat', 15, '')} AI 解读</span>
    <span class="section-desc">结合历次体检</span></div>
    <div id="metricAiBox"><div class="muted fs12">点下面的按钮，让医疗团队分析这个指标。</div></div>
    <div style="display:flex;gap:8px;margin-top:10px;flex-wrap:wrap">
      <button class="btn sm primary" data-act="metric-ai" data-code="${esc(code)}" data-name="${esc(name || last.name)}">${iconSvg('bot', 13, '')} AI 解读</button>
      <button class="btn sm" data-act="metric-follow" data-code="${esc(code)}" data-name="${esc(name || last.name)}"
        data-value="${last.value}" data-unit="${esc(last.unit || '')}">＋ 加入随访</button>
    </div>`;

  openModal(`${name || last.name} · 趋势详情`, h, `
    <button class="btn" data-act="close">关闭</button>
    <button class="btn primary" data-act="close">完成</button>
  `);

  // 弹层里的图表
  setTimeout(() => {
    const el = $('#chMetricModal');
    if (el && window.V5Health) {
      V5Health.trendLines(el, sorted, { empty: '数据不足' });
    }
  }, 60);

  // 弹层按钮
  $$('#modalFoot [data-act]').forEach(b => {
    b.onclick = async () => {
      const a = b.dataset.act;
      if (a === 'close') closeModal();
    };
  });
  // 弹层正文里的按钮
  $$('#modalBody [data-act]').forEach(b => {
    b.onclick = async () => {
      const a = b.dataset.act;
      if (a === 'metric-ai') {
        const box = $('#metricAiBox');
        b.disabled = true; b.textContent = '医疗团队分析中…';
        if (box) box.innerHTML = `<div class="muted fs12">正在结合 ${b.dataset.name} 的历次记录分析…</div>`;
        try {
          const q = `请分析「${b.dataset.name}」这个指标的历年变化，说明趋势、风险和下一步该做什么。`;
          const r = await api('/api/chat', {
            method: 'POST',
            body: { question: q, member_id: S.memberId, use_ai: true },
          });
          const text = r.answer || r.text || r.content || '';
          if (box) {
            box.innerHTML = `<div class="ai-box">
              <div class="ai-who">${esc(r.provider || '医疗团队')}${r.model ? ' · ' + esc(r.model) : ''}</div>
              <div class="ai-text">${md2html(text)}</div>
            </div>`;
          }
        } catch (e) {
          if (box) box.innerHTML = `<div class="muted fs12">解读失败：${escE(e.message)}</div>`;
        }
        b.disabled = false; b.innerHTML = iconSvg('bot', 13) + ' AI 解读';
        return;
      }
      if (a === 'metric-follow') {
        const title = `随访：${b.dataset.name} ${b.dataset.value}${b.dataset.unit}`;
        try {
          await api('/api/tasks', {
            method: 'POST',
            body: {
              member_id: S.memberId,
              title,
              category: '指标随访',
              tier: '常规',
              status: 'active',
              why: `来自指标详情：${b.dataset.name} 当前 ${b.dataset.value}${b.dataset.unit}`,
            },
          });
          toast('已加入随访清单', 'ok');
        } catch (e) {
          toast('加入失败：' + e.message, 'err');
        }
        return;
      }
    };
  });
}

async function onAction(act, el) {
  const id = el.dataset.id;
  switch (act) {
    /* ★ 2026-12-06：快捷短语面板 */
    case 'toggle-phrases': {
      const p = document.querySelector('#phrasePanel');
      if (p) { p.hidden = !p.hidden; }
      break;
    }
    /* ★ 2026-12-06：语音输入（浏览器支持 Web Speech API 时可用） */
    case 'voice-input': {
      await startVoiceInput(el);
      break;
    }
    case 'metric-detail':
      await openMetricDetail(el.dataset.code, el.dataset.name);
      break;
    case 'pick-role': {
      // ★ 多选：点一下加入，再点取消。全不选 = 自动分配
      const k = el.dataset.key;
      const i = S.roleKeys.indexOf(k);
      if (i >= 0) S.roleKeys.splice(i, 1);
      else S.roleKeys.push(k);
      // 后端只支持单角色 → 取第一个作为显式指定
      S.roleKey = S.roleKeys.length ? S.roleKeys[0] : '';
      renderRoleSelect(); render();
      break;
    }
    case 'go-view':
      S.view = el.dataset.view;
      $$('.nav-i').forEach(x => x.classList.toggle('on', x.dataset.view === S.view));
      loadView();
      break;
    // ---- ★ 上传病历 / 体检报告 ----
    case 'pick-file': {
      const f = $('#upFile');
      if (f) f.click();
      break;
    }
    case 'parse-doc': {
      const btn = el;
      btn.disabled = true; btn.textContent = '解析中…';
      try {
        const r = await api(`/api/documents/${id}/parse`, { method: 'POST' });
        const n = r.imported?.count || 0;
        toast(`解析完成：${(r.parsed?.metrics || []).length} 项指标，${n} 项已进总览`, 'ok');
        S.documents = (await api('/api/documents?member_id=' + S.memberId)).items;
        await loadView();
      } catch (e) {
        toast('解析失败：' + e.message, 'err');
        btn.disabled = false; btn.textContent = 'AI 解析';
      }
      break;
    }
    case 'open-doc': {
      const d = S.documents.find(x => String(x.id) === String(id));
      if (d) openDocDetail(d);
      break;
    }
    case 'del-doc': {
      if (!confirm('删除这份资料？')) break;
      await api('/api/documents/' + id, { method: 'DELETE' });
      S.documents = (await api('/api/documents?member_id=' + S.memberId)).items;
      render();
      toast('已删除', 'ok');
      break;
    }
    // ---- ★ 2026-12-02：补齐孤儿路由的前端入口 ----
    case 'del-meal': {
      if (!confirm('删除这条饮食记录？')) break;
      try {
        await api('/api/meals/' + id, { method: 'DELETE' });
        S.meals = (await api('/api/meals?member_id=' + S.memberId)).items;
        render();
        toast('已删除', 'ok');
      } catch (e) { toast('删除失败：' + e.message, 'err'); }
      break;
    }
    case 'toggle-med': {
      const cur = el.dataset.status || 'active';
      const next = cur === 'stopped' ? 'active' : 'stopped';
      if (next === 'stopped' && !confirm('确认标记为停药？')) break;
      el.disabled = true;
      try {
        await api('/api/medications/' + id, {
          method: 'PATCH',
          body: {
            status: next,
            ended_at: next === 'stopped' ? new Date().toISOString().slice(0, 10) : '',
          },
        });
        S.medications = (await api('/api/medications?member_id=' + S.memberId)).items;
        render();
        toast(next === 'stopped' ? '已标记停药' : '已恢复用药', 'ok');
      } catch (e) {
        toast('操作失败：' + e.message, 'err');
        el.disabled = false;
      }
      break;
    }
    case 'del-member': {
      const m = (S.meta.members || []).find(x => String(x.id) === String(id));
      if (!m) break;
      if (!confirm(`删除成员「${m.name}」？\n该成员的所有指标、体检、记录都会一并删除，无法恢复。`)) break;
      try {
        await api('/api/members/' + id, { method: 'DELETE' });
        S.meta = await api('/api/meta');
        const ms = S.meta.members || [];
        if (!ms.some(x => String(x.id) === String(S.memberId))) {
          S.memberId = ms.length ? ms[0].id : 0;
        }
        await loadView();
        render();
        toast('已删除成员', 'ok');
      } catch (e) { toast('删除失败：' + e.message, 'err'); }
      break;
    }
    // ---- ★ 拍照识别卡路里 ----
    case 'pick-food': {
      const f = $('#foodFile');
      if (f) f.click();
      break;
    }
    // ---- ★ 手动记指标 ----
    case 'log-metric': {
      const key = el.dataset.key;
      const input = $(`[data-log-key="${key}"]`);
      if (!input) break;
      const v = parseFloat(input.value);
      if (isNaN(v)) { toast('先填一个数字', 'err'); break; }
      const spec = (S.logSpecs || []).find(x => x.key === key);
      el.disabled = true; el.textContent = '记…';
      try {
        await api('/api/metrics/log', {
          method: 'POST',
          body: {
            member_id: S.memberId, metric_key: key, value: v,
            unit: spec?.unit || '', measured_at: new Date().toISOString().slice(0, 10),
            source: 'manual',
          },
        });
        input.value = '';
        toast(`已记录 ${spec?.name || key} ${v}${spec?.unit || ''}`, 'ok');
        await loadView();
      } catch (e) {
        toast('记录失败：' + e.message, 'err');
        el.disabled = false; el.textContent = '记';
      }
      break;
    }
    // ---- ★ 小倍数图 → 展开大图 ----
    case 'zoom-metric':
      await openMetricBig(el.dataset.code, el.dataset.name);
      break;
    case 'quick': {
      const box = $('#askBox');
      if (box) box.value = el.dataset.q;
      send();
      break;
    }
    case 'new-chat':
      S.messages = []; S.sessionId = '';
      render();
      break;
    // ---- ★ 2026-12-02：历史会话 ----
    case 'toggle-history': {
      S.historyOpen = !S.historyOpen;
      if (S.historyOpen) await loadSessions();
      render();
      break;
    }
    case 'open-session':
      await openSession(el.dataset.sid);
      break;
    case 'open-skill': {
      const s = await api('/api/skills/' + el.dataset.code);
      openSkill(s);
      break;
    }
    case 'gen-plan': {
      const btn = el;
      btn.disabled = true; btn.textContent = '生成中…';
      try {
        const r = await api('/api/plan/generate', { method: 'POST', body: { member_id: S.memberId } });
        toast(`已生成 ${r.actions.length} 条动作`, 'ok');
        S.plans = (await api('/api/plans?member_id=' + S.memberId)).items;
        render();
      } catch (e) { toast('生成失败：' + e.message, 'err'); }
      btn.disabled = false; btn.textContent = '生成方案';
      break;
    }
    case 'open-plan': {
      const p = S.plans.find(x => String(x.id) === String(id));
      openPlan(p);
      break;
    }
    case 'del-plan':
      await api('/api/plans/' + id, { method: 'DELETE' });
      S.plans = (await api('/api/plans?member_id=' + S.memberId)).items;
      render();
      break;
    case 'done-task':
      await api('/api/tasks/' + id, { method: 'PATCH', body: { status: 'done' } });
      await loadView();
      break;
    case 'skip-task':
      await api('/api/tasks/' + id, { method: 'PATCH', body: { status: 'skipped' } });
      await loadView();
      break;
    case 'pick-member':
      S.memberId = Number(id);
      renderMemberSelect();
      await loadView();
      break;
    case 'edit-member': {
      const m = (S.meta.members || []).find(x => String(x.id) === String(id));
      openMember(m);
      break;
    }
    case 'add-member': openMember(null); break;
  }
}

/* ★ 流式问诊
   —— 用户明确要求「AI 问诊不能是一次性蹦出来的」。
   这里的做法：先在 DOM 里插一个「正在分析」的气泡，然后逐字把 AI 的
   文字贴进去（V5AI.render）。红旗预警由后端先流出来，所以用户
   第一时间就能看到 —— 确定性结论不等 AI。 */
/* ★ 2026-12-03：智能分流 —— 问一句话，后端决定该谁上。
   原来要用户自己勾角色（首屏 543px 全是「谁来答」），
   现在**自动安排**，用户只管「问什么」。
   用户手动选过角色（roleKeys 非空）时，以用户的选择为准。 */
async function autoRouteTeam(q) {
  if (S.roleKeys.length) return;          // 用户已指定 → 不干预
  try {
    const r = await api('/api/team/route', {
      method: 'POST', body: { question: q },
    });
    S.autoTeam = (r && r.team) || [];
  } catch (e) {
    S.autoTeam = [];
  }
}

/* ================================================================
   ★ 2026-12-06：语音输入（Web Speech API）
   ---------------------------------------------------------------
   ★ 浏览器不支持时**不报错**，只提示「用键盘输入更快」——
     不能因为功能缺失就把整个问诊页搞挂。
   ★ 识别结果写进 #askBox（用户还能改），不自动发送。
   ================================================================ */
let hcVoiceRec = null;

async function startVoiceInput(btn) {
  const box = $('#askBox');
  const hint = $('#voiceHint');
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) {
    if (hint) hint.textContent = '这个浏览器不支持语音，用键盘输入也一样快';
    toast('当前浏览器不支持语音输入', 'err');
    return;
  }
  if (hcVoiceRec) {   /* 再点一次 = 停止 */
    try { hcVoiceRec.stop(); } catch (e) { /* noop */ }
    hcVoiceRec = null;
    if (btn) btn.classList.remove('v5-rec');
    if (hint) hint.textContent = '';
    return;
  }
  try {
    const rec = new SR();
    rec.lang = 'zh-CN';
    rec.interimResults = false;
    rec.continuous = false;
    rec.onresult = (ev) => {
      let txt = '';
      for (let i = ev.resultIndex; i < ev.results.length; i++) {
        txt += ev.results[i][0].transcript;
      }
      if (box && txt) {
        box.value = (box.value ? box.value + ' ' : '') + txt;
        box.focus();
      }
    };
    rec.onerror = () => {
      if (hint) hint.textContent = '没听清，再试一次或用键盘';
    };
    rec.onend = () => {
      hcVoiceRec = null;
      if (btn) btn.classList.remove('v5-rec');
      if (hint) hint.textContent = '';
    };
    rec.start();
    hcVoiceRec = rec;
    if (btn) btn.classList.add('v5-rec');
    if (hint) hint.textContent = '正在听…说完再点一次停止';
  } catch (e) {
    hcVoiceRec = null;
    if (btn) btn.classList.remove('v5-rec');
    if (hint) hint.textContent = '语音不可用，用键盘输入';
  }
}

async function send() {
  const box = $('#askBox');
  if (!box) return;
  const q = box.value.trim();
  if (!q) return;
  box.value = '';
  S.messages.push({ type: 'user', text: q });
  render();

  // ★ 先分流（很快，纯本地规则），拿到主答角色
  S.routing = true;
  await autoRouteTeam(q);
  S.routing = false;
  // ★ 分流完重绘一次 → 顶部显示「已自动安排：xx + yy」
  render();

  const wrap = $('#content').querySelector('.chat-wrap');
  if (!wrap) return;

  /* ★ 2026-12-04：消息区现在是**独立滚动容器**（.hc-msgs）。
     新气泡要加到它里面（不是 .chat-wrap），
     否则会加到输入区后面 → 顺序错乱。 */
  const msgs = $('#hcMsgs') || wrap;

  // ---- 「正在分析」气泡 ----
  const wait = document.createElement('div');
  wait.className = 'msg msg-doc';
  wait.id = 'waitMsg';
  wait.innerHTML = `<div class="doc-av hc-av-live">${iconSvg('clock', 17, '')}</div><div class="doc-body">
    <div class="doc-head">
      <span class="doc-name">医疗团队</span>
      <span class="doc-title" id="hcStageText">正在准备…</span>
    </div>
    <div id="snapBox"></div>
    <div class="hc-stages" id="hcStages"></div>
    <div class="doc-text" id="streamText"></div>
    <div class="v5ai-bar" id="streamBar"></div>
  </div>`;
  msgs.appendChild(wait);
  hcScrollToEnd(msgs);

  const textEl = wait.querySelector('#streamText');
  const barEl = wait.querySelector('#streamBar');
  // ★ snapEl 必须在 onEvent 闭包创建前声明 —— 否则闭包里引用会踩 TDZ
  const snapEl = wait.querySelector('#snapBox');
  const stageEl = wait.querySelector('#hcStageText');
  const stagesEl = wait.querySelector('#hcStages');

  /* ★ 阶段进度：3 个小圆点 + 阶段名，完成的划掉 */
  const HC_STAGE_KEYS = ['reading', 'matching', 'generating'];
  const HC_STAGE_LABEL = {
    reading: '读取指标', matching: '匹配指南', generating: '生成方案',
  };
  let curStage = -1;
  function hcPaintStages(doneIdx) {
    if (!stagesEl) return;
    stagesEl.innerHTML = HC_STAGE_KEYS.map((k, i) => {
      const cls = i < doneIdx ? 'ok' : (i === doneIdx ? 'on' : '');
      return `<span class="hc-stage ${cls}">
        <span class="hc-stage-dot"></span>${HC_STAGE_LABEL[k]}</span>`;
    }).join('');
  }
  hcPaintStages(0);

  // ---- 停止按钮 ----
  let handle = null;
  // ★ 用户主动停止 → 不触发非流式回落（停了就是停了，不能又冒出一大段）
  let aborted = false;
  const stop = V5AI.stopButton(() => {
    aborted = true;
    if (handle) handle.abort();
  });
  barEl.appendChild(stop);
  const think = V5AI.thinking('医疗团队正在分析你的档案…');
  textEl.appendChild(think);

  let acc = '';
  let info = {};
  let snap = null;

  try {
    handle = await V5AI.stream(wrap, {
      /* ★ 2026-12-04：改用分阶段流式接口（带 stage 事件）。
         旧的 /api/chat/stream 保留不动（兼容其它调用方）。 */
      url: '/api/consult/stream',
      payload: {
        question: q, member_id: S.memberId,
        // ★ 2026-12-03：优先用「自动分流」出来的主答角色；
        //   用户手动选过就用手选的。
        role: (S.autoTeam.find(t => t.primary) || {}).key || S.roleKey,
        session_id: S.sessionId,
      },
      onStart: () => { /* 气泡已经在 DOM 里了 */ },
      // ★ 确定性结论先行（快照不等 AI）
      onEvent: (evt) => {
        if (evt.type === 'snapshot' && evt.data) {
          snap = evt.data;
          if (snapEl) snapEl.innerHTML = renderSnapshot(snap);
          return;
        }
        /* ★★ 阶段事件（2026-12-04 新协议） */
        if (evt.type === 'stage') {
          const idx = HC_STAGE_KEYS.indexOf(evt.stage);
          if (idx >= 0) {
            curStage = idx;
            hcPaintStages(idx);
          }
          if (stageEl) stageEl.textContent = evt.text || '处理中…';
          return;
        }
      },
      onChunk: (piece, all) => {
        // 第一个 chunk 到了 → 把「思考中」换成正文
        if (think.parentNode) think.remove();
        acc = all;
        V5AI.render(textEl, all, { markdown: md2html });
        hcScrollToEnd(msgs);
      },
      onRetry: (n) => {
        barEl.innerHTML = '';
        barEl.appendChild(stop);
        const t = document.createElement('span');
        t.className = 'v5ai-retry';
        t.textContent = `连接中断，正在重试（第 ${n} 次）…`;
        barEl.appendChild(t);
        if (stageEl) stageEl.textContent = '连接中断，正在重试…';
      },
      onDone: (d) => {
        info = d || {};
        if (info.session_id) S.sessionId = info.session_id;
        if (think.parentNode) think.remove();
        /* ★ 阶段全部完成 */
        hcPaintStages(HC_STAGE_KEYS.length);
        if (stageEl) stageEl.textContent = '已完成';
        // ★ 用户主动停止：保留已收到的半截，但不要往消息列表塞空回复
        if (aborted && !acc) {
          V5AI.render(textEl, '（已停止）', { markdown: md2html, cursor: false });
          return;
        }
        V5AI.render(textEl, acc, { markdown: md2html, cursor: false });
        // 收尾：把这段流式内容并入消息列表，保留角色/技能信息
        S.messages.push({
          type: 'doc', text: acc,
          roleKey: info.role?.key || 'advisor',
          roleName: (info.role?.name || '医疗团队'),
          roleTitle: info.role?.title || '',
          templateName: info.template?.name || '',
          skills: info.skills_used || [],
          needsHuman: info.needs_human,
          snapshot: snap,
          structured: TPL_PARSE(acc, info.template?.key || ''),
        });
        render();
        /* ★ 重绘后滚到底部 */
        const m2 = $('#hcMsgs');
        if (m2) hcScrollToEnd(m2);
        /* 聊天模式 class 在 render() 里已经更新，这里补一次保险 */
        document.body.classList.toggle('hc-chat-mode', true);
      },
      onError: (msg) => {
        if (think.parentNode) think.remove();
        // ★ 2026-12-02：SSE 异常时的**非流式回落**。
        //   医疗问诊不能因为流式通道出问题就完全没回答 ——
        //   一律降级到 POST /api/chat（一次性返回）。
        //   前提：还没吐过内容（吐了一半再回落会重复/拼接两段残缺的话）。
        if (!acc && !aborted) {
          fallbackToPlain(q, textEl, barEl, think);
          return;
        }
        V5AI.render(textEl, acc || (iconSvg('warning', 13, '') + ' 出错了：' + msg), { markdown: md2html, cursor: false });
        const e = document.createElement('div');
        e.className = 'v5ai-error';
        e.textContent = msg;
        barEl.appendChild(e);
        /* ★ 失败要有重试 —— 用户明确要求 */
        if (!aborted) hcRetryButton(q, barEl);
        if (stageEl) stageEl.textContent = '出错了';
      },
    });
    await handle.done;
  } catch (e) {
    if (think.parentNode) think.remove();
    if (!acc && !aborted) {
      fallbackToPlain(q, textEl, barEl, think);
      return;
    }
    V5AI.render(textEl, acc || (iconSvg('warning', 13, '') + ' 出错了：' + e.message), { markdown: md2html, cursor: false });
  }
}

/* ★ 2026-12-04：统一的「重新问诊」按钮。
   —— 两条通道（流式 / 普通）任一失败都要给用户重试入口。
   @param {string} question 原问题
   @param {HTMLElement} barEl 挂载容器（.v5ai-bar）
   @returns {HTMLElement} 按钮
*/
function hcRetryButton(question, barEl) {
  const rb = document.createElement('button');
  rb.className = 'btn sm hc-retry-btn';
  rb.type = 'button';
  rb.textContent = '重新问诊';
  rb.onclick = () => {
    const tb = $('#askBox');
    if (tb) tb.value = question;
    const w = $('#waitMsg');
    if (w) w.remove();
    send();
  };
  if (barEl) barEl.appendChild(rb);
  return rb;
}

/* ★ 流式失败 → 非流式回落（POST /api/chat）。
   与流式路径产出同样的消息结构，所以后续渲染/入库逻辑完全一致。 */
async function fallbackToPlain(question, textEl, barEl, think) {
  if (think && think.parentNode) think.remove();
  const t = document.createElement('span');
  t.className = 'v5ai-retry';
  t.textContent = '流式通道异常，改用普通模式回答…';
  barEl.innerHTML = '';
  barEl.appendChild(t);
  try {
    const r = await api('/api/chat', {
      method: 'POST',
      body: {
        question, member_id: S.memberId,
        role: S.roleKey, session_id: S.sessionId,
      },
    });
    const txt = r.reply || '';
    if (r.session_id) S.sessionId = r.session_id;
    V5AI.render(textEl, txt, { markdown: md2html, cursor: false });
    S.messages.push({
      type: 'doc', text: txt,
      roleName: (r.role?.name || '医疗团队'),
      roleTitle: r.role?.title || '',
      templateName: r.template?.name || '',
      skills: r.skills_used || [],
      needsHuman: r.needs_human,
      snapshot: null,
      structured: TPL_PARSE(txt, r.template?.key || ''),
    });
    render();
  } catch (e) {
    V5AI.render(textEl, iconSvg('warning', 13, '') + ' 出错了：' + e.message, { markdown: md2html, cursor: false });
    const el = document.createElement('div');
    el.className = 'v5ai-error';
    el.textContent = '流式与普通模式都失败：' + e.message;
    barEl.appendChild(el);
    /* ★ 两条路都断了 —— 必须给重试入口 */
    hcRetryButton(question, barEl);
  }
}

function openSkill(s) {
  let body = `<div class="skill-summary" style="font-size:13px;margin-bottom:10px">${escE(s.summary || '')}</div>`;
  if (s.guideline) body += `<div class="skill-guide mb12">${iconSvg('attachment', 12, '')} 出处：${escE(s.guideline)}（${esc(s.evidence_level || '')}）</div>`;
  if (s.warning) body += `<div class="skill-warn mb12">${iconSvg('warning', 12, '')} ${escE(s.warning)}</div>`;
  for (const c of (s.content || [])) {
    body += `<div class="skill-block">
      <div class="skill-block-h"><span class="tag">${esc(c.kind)}</span><span>${esc(c.title)}</span></div>
      <div class="skill-block-t">${escE(c.text)}</div>
      ${c.source ? `<div class="skill-block-s">出处：${esc(c.source)}</div>` : ''}
    </div>`;
  }
  openModal(s.name, body, `<button class="btn" data-act="close">关闭</button>
    <button class="btn primary" data-act="ask-skill" data-code="${esc(s.code)}">就这个提问</button>`);
}

function openPlan(p) {
  if (!p) return;
  let body = `<div class="fs12 muted mb12">${escE(p.summary)}</div>`;
  const acts = p.actions || [];
  const groups = {};
  for (const a of acts) (groups[a.tier] = groups[a.tier] || []).push(a);
  const order = ['P0', 'P1', 'P2', 'LIFETIME'];
  const titles = { P0: 'P0 · 立即行动（0-4 周）', P1: 'P1 · 3 个月内',
                  P2: 'P2 · 6-12 个月', LIFETIME: '长期 · 生活方式处方' };
  for (const t of order) {
    if (!groups[t]) continue;
    body += `<div class="tier">
      <div class="tier-head"><span class="tier-badge ${t}">${t}</span>
        <span class="tier-title">${esc(titles[t])}</span></div>`;
    for (const a of groups[t]) {
      body += `<div class="action">
        <div class="action-top">
          <span class="action-title">${esc(a.title)}</span>
          ${a.department && a.department !== '—' ? `<span class="tag blue">${esc(a.department)}</span>` : ''}
          ${a.skill ? `<span class="tag purple" data-act="open-skill" data-code="${esc(a.skill)}"
            style="cursor:pointer">${esc(a.skill)}</span>` : ''}
        </div>
        <div class="action-why">${escE(a.why)}</div>
        ${a.check ? `<div class="action-check">${iconSvg('clipboard', 12, '')} ${esc(a.check)}</div>` : ''}
      </div>`;
    }
    body += `</div>`;
  }
  openModal(p.title, body, `<button class="btn" data-act="close">关闭</button>`);
}

function openMember(m) {
  m = m || {};
  openModal(m.id ? '编辑成员' : '新增成员', `
    <div class="form-grid">
      <div class="field"><label class="field-label">姓名 *</label>
        <input class="input" id="mName" value="${esc(m.name || '')}"></div>
      <div class="field"><label class="field-label">关系</label>
        <input class="input" id="mRel" value="${esc(m.relation || '')}" placeholder="本人/妻子/女儿/母亲"></div>
      <div class="field"><label class="field-label">性别</label>
        <select class="select" id="mGender">
          ${['男', '女'].map(x => `<option ${m.gender === x ? 'selected' : ''}>${x}</option>`).join('')}
        </select></div>
      <div class="field"><label class="field-label">出生日期</label>
        <input class="input" id="mBirth" value="${esc(m.birthday || '')}" placeholder="1992-01-03"></div>
      <div class="field"><label class="field-label">身高 cm</label>
        <input class="input" id="mH" type="number" step="0.1" value="${m.height_cm || ''}"></div>
      <div class="field"><label class="field-label">体重 kg</label>
        <input class="input" id="mW" type="number" step="0.1" value="${m.weight_kg || ''}"></div>
      <div class="field full"><label class="field-label">过敏史</label>
        <input class="input" id="mAllergy" value="${esc(m.allergies || '')}"
          placeholder="药物/食物过敏 —— 用药前必查"></div>
      <div class="field full"><label class="field-label">慢性病</label>
        <input class="input" id="mChronic" value="${esc(m.chronic || '')}" placeholder="逗号分隔"></div>
      <div class="field full"><label class="field-label">手术史</label>
        <input class="input" id="mSurg" value="${esc(m.surgeries || '')}"></div>
      <div class="field full"><label class="field-label">家族史</label>
        <input class="input" id="mFam" value="${esc(m.family_history || '')}"></div>
      <div class="field full"><label class="field-label">正在服用的药</label>
        <input class="input" id="mMeds" value="${esc(m.meds_current || '')}"></div>
      <div class="field full"><label class="field-label">生活方式</label>
        <textarea class="textarea" id="mLife" rows="2">${esc(m.lifestyle || '')}</textarea></div>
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
          name, relation: $('#mRel').value.trim(), gender: $('#mGender').value,
          birthday: $('#mBirth').value.trim(),
          height_cm: parseFloat($('#mH').value || '0'),
          weight_kg: parseFloat($('#mW').value || '0'),
          allergies: $('#mAllergy').value.trim(),
          chronic: $('#mChronic').value.trim(),
          surgeries: $('#mSurg').value.trim(),
          family_history: $('#mFam').value.trim(),
          meds_current: $('#mMeds').value.trim(),
          lifestyle: $('#mLife').value.trim(),
          note: $('#mNote').value.trim(),
          source: 'manual',
        }});
        toast('已保存', 'ok');
        closeModal();
        S.meta = await api('/api/meta');
        renderMemberSelect();
        render();
      } catch (e) {
        toast('保存失败：' + e.message, 'err');
        b.disabled = false; b.textContent = '保存';
      }
    };
  });
}

// ================================================================
// 弹层
// ================================================================
function openModal(title, body, foot) {
  $('#modalTitle').textContent = title;
  $('#modalBody').innerHTML = body;
  $('#modalFoot').innerHTML = foot || '<button class="btn" data-act="close">关闭</button>';
  $('#modal').classList.add('open');
  $$('#modalFoot [data-act], #modalBody [data-act]').forEach(b => {
    b.onclick = async () => {
      if (b.dataset.act === 'close') return closeModal();
      if (b.dataset.act === 'open-skill') {
        const s = await api('/api/skills/' + b.dataset.code);
        closeModal(); openSkill(s); return;
      }
      if (b.dataset.act === 'ask-skill') {
        const q = '关于「' + b.dataset.code + '」，结合我的体检数据，具体应该怎么做？';
        closeModal();
        S.messages.push({ type: 'user', text: q });
        render();
        setTimeout(send, 50);
      }
    };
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
      S.view = b.dataset.view;
      $$('.nav-i').forEach(x => x.classList.toggle('on', x.dataset.view === S.view));
      loadView();
    };
  });
  $('#memberSel').onchange = async (e) => {
    S.memberId = Number(e.target.value);
    await loadView();
  };
  $('#roleSel').onchange = (e) => { S.roleKey = e.target.value; render(); };
  $('#modalClose').onclick = closeModal;
  $('#modal').querySelector('.modal-bg').onclick = closeModal;
  $('#btnAsk').onclick = () => {
    S.view = 'chat';
    $$('.nav-i').forEach(x => x.classList.toggle('on', x.dataset.view === 'chat'));
    render();
    setTimeout(() => { const b = $('#askBox'); if (b) b.focus(); }, 60);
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
    bg: '/assets/bg-health.jpg',
    accent: '#6ED6A8',
    scrim: 0.34, bright: 0.92, sat: 0.72,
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
