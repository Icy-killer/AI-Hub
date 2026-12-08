/* ============================================================
   出行游玩 · v3 前端（2026-12-02 审计整改）
   ------------------------------------------------------------
   v2 的问题（审计实测结论）：
   > 后端 29 个端点，前端只用了 3 个 —— 26 个「只有后端没有前端」
   > 这正是用户最恨的「只有外壳没有内容」。

   v3 的做法：
   > 顶部一级页签，每个页签对应**一组真实可用的后端能力**，
   > 全部接真接口、全部落库、全部能改能删 —— 不留空壳。

   页签 → 后端端点映射（一条不漏）：
     规划   → GET /api/v2/meta · GET /api/companions · POST /api/v2/report
              GET /api/weather · GET /api/search
     同行人 → GET/POST/DELETE /api/companions[/{cid}] · POST /api/companions/{cid}/default
     地点库 → GET/POST/DELETE /api/places[/{pid}] · POST /api/collect · GET /api/crawl-log
     收藏   → GET/POST/DELETE /api/wishlist[/{wid}]
     车辆   → GET/POST/DELETE /api/vehicles[/{vid}]
     目标   → GET/POST/DELETE /api/goals[/{gid}]
     方案   → GET /api/plans · GET/DELETE /api/plans/{pid} · POST /api/plan
              GET /api/plan/alternatives · POST /api/ai/plan · POST /api/ai/analyze
     问答   → POST /api/ai/ask · POST /api/ai/ask/stream · POST /api/ai/comment
              POST /api/ai/alternatives
   ============================================================ */

const S = {
  tab: 'plan',
  meta: null,
  companions: [],
  picked: [],
  // ★ 省/市/县三级地理（2026-12-03）
  province: '',
  city: '',          // ★ 2026-12-03：不再硬编码佛山市 —— 「全国到处跑」
  county: '',
  area: '',
  // ★ 2026-12-04：级联下拉（省 → 市 → 区县）
  geoCascade: {
    provinces: [],      // 全部省
    cities: [],         // 当前省的市
    counties: [],       // 当前市的区县
    loading: { province: false, city: false, county: false },
    err: '',
  },
  geoManual: false,     // ★ 手动输入兜底（有些地方不在库里）
  geoManualText: '',   // 手动输入的地点（整串）
  // ★ 2026-12-04：第一步「问什么」
  ask: '',
  // ★ 2026-12-04：低频配置收进折叠面板
  srcPanelOpen: false,
  geoSuggest: { level: '', q: '', items: [], open: false },
  // ★ 2026-12-03：检索来源开关 + 小红书 Cookie 状态
  useXhs: true,
  useWeb: true,
  xhsCookie: '',
  xhsCookieSet: false,
  geoMsg: '',
  // 多源检索结果
  liveSources: [],
  liveMessages: [],
  activities: [],
  // ★ 2026-12-04：出行身份（local 当地人 / visitor 外地过夜 / lodged 已订住宿）
  //   ★ 默认 visitor = 保持现有行为（不擅自改默认）
  travelerMode: 'visitor',
  dateFrom: '',
  dateTo: '',
  startHour: 9,
  endHour: 21,
  report: null,
  busy: false,
  err: '',
  // ★ 2026-12-04：流式生成状态
  //   stage   —— 当前阶段文字
  //   pct     —— 进度百分比
  //   steps   —— 已完成的阶段列表
  //   stream  —— 已吐出的方案文本（打字机）
  //   abort   —— AbortController（停止按钮）
  //   streamErr —— 流式失败信息（可重试）
  stream: {
    active: false,
    stage: '',
    pct: 0,
    steps: [],
    text: '',
    err: '',
    done: false,
  },

  // 地点库
  places: [],
  placeCounts: {},
  placeProvince: '',
  placeCity: '',
  placeCounty: '',
  placeCat: '',
  placeKw: '',
  crawlLog: [],
  // 实时检索
  liveQ: '',
  liveResults: [],
  liveSource: '',
  liveBusy: false,
  liveErr: '',
  // 收藏
  wishlist: [],
  // 车辆
  vehicles: [],
  // 目标
  goals: [],
  // 历史方案
  plans: [],
  // 天气
  weather: null,
  // 问答
  askLog: [],
  askBusy: false,
  // 最近打开的方案（图表用）
  curPlan: null,
  // 天气自动加载
  weatherLoading: false,
  weatherCity: '',
  // 弹层
  modal: null,      // {kind:'companion'|'place'|'vehicle'|'goal', data:{}}
  toastMsg: '',
};

const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));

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

/* ★ 后端下发的 emoji（娱乐方式 / 景点类型…）在渲染处换成扁平 SVG。
   后端 .py 不动 —— 数据保持原样，只改前端呈现。 */
function emoSvg(emoji, size, cls) {
  if (typeof iconSvg !== 'function' || !emoji) return '';
  return iconSvg(iconKeyFromEmoji(emoji), size || 15, cls || '');
}
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

async function api(path, opts = {}) {
  const o = { ...opts };
  if (o.body && typeof o.body !== 'string') {
    o.headers = { 'Content-Type': 'application/json', ...(o.headers || {}) };
    o.body = JSON.stringify(o.body);
  }
  const r = await fetch(path, o);
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail || msg; } catch (e) { /* 兜底 */ }
    throw new Error(msg);
  }
  return r.json();
}

function toast(msg, kind = '') {
  const el = document.createElement('div');
  el.className = 'tv-toast' + (kind ? ' ' + kind : '');
  el.textContent = msg;
  $('#toasts').appendChild(el);
  setTimeout(() => el.remove(), 3200);
}

function money(n) {
  const v = Number(n || 0);
  if (!v) return '免费';
  return '¥' + v.toLocaleString('zh-CN', { maximumFractionDigits: 0 });
}

/* ============================================================
   加载
   ============================================================ */
async function boot() {
  paintStaticIcons();
  const [meta, comps, cfg] = await Promise.all([
    api('/api/v2/meta'),
    api('/api/companions').catch(() => ({ items: [] })),
    // ★ 2026-12-03：读小红书 Cookie 是否已配置（只读布尔，不回显 Cookie）
    api('/api/settings').catch(() => ({ xhs_cookie_set: false })),
  ]);
  S.meta = meta;
  S.xhsCookieSet = !!(cfg && cfg.xhs_cookie_set);
  S.companions = (comps.items || []).filter(c => c.status !== 'cancelled');
  if (!S.picked.length && S.companions.length) {
    S.picked = S.companions.filter(c => c.is_core || c.is_default).map(c => c.id);
    if (!S.picked.length) S.picked = [S.companions[0].id];
  }
  // ★ 2026-12-04：级联下拉要先备好「省」列表，
  //   否则第一屏的省选择框是空的，用户没法往下选。
  await loadProvinces();
  if (S.province) {
    await loadCities(S.province);
    if (S.city) await loadCounties(S.city, S.province);
  }
  if (!S.dateFrom) {
    const d = new Date();
    d.setDate(d.getDate() + ((6 - d.getDay() + 7) % 7 || 7));  // 下周六
    S.dateFrom = d.toISOString().slice(0, 10);
    const e = new Date(d);
    e.setDate(e.getDate() + 0);
    S.dateTo = e.toISOString().slice(0, 10);
  }
  render();
}

/* 各页签的数据按需加载 —— 切过去就拉一次 */
const LOADERS = {
  async people() {
    const r = await api('/api/companions').catch(() => ({ items: [] }));
    S.companions = (r.items || []).filter(c => c.status !== 'cancelled');
  },
  async places() {
    const q = new URLSearchParams();
    if (S.placeProvince) q.set('province', S.placeProvince);
    if (S.placeCity) q.set('city', S.placeCity);
    if (S.placeCounty) q.set('county', S.placeCounty);
    if (S.placeCat) q.set('category', S.placeCat);
    if (S.placeKw) q.set('keyword', S.placeKw);
    q.set('limit', '300');
    const r = await api('/api/places?' + q.toString()).catch(() => ({ items: [], counts: {} }));
    S.places = r.items || [];
    S.placeCounts = r.counts || {};
    const c = await api('/api/crawl-log').catch(() => ({ items: [] }));
    S.crawlLog = c.items || [];
  },
  async wishlist() {
    const r = await api('/api/wishlist').catch(() => ({ items: [] }));
    S.wishlist = r.items || [];
  },
  async vehicles() {
    const r = await api('/api/vehicles').catch(() => ({ items: [] }));
    S.vehicles = r.items || [];
  },
  async goals() {
    const r = await api('/api/goals').catch(() => ({ items: [] }));
    S.goals = (r.items || []).filter(g => g.status !== 'cancelled');
  },
  async plans() {
    const r = await api('/api/plans').catch(() => ({ items: [] }));
    S.plans = r.items || [];
    // ★ 方案页要用「目标」下拉框 → 这里必须一起拉目标，
    //   否则下拉框是空的 → gid=0 → 「先选一个目标」→ 功能看起来是坏的。
    if (!S.goals.length) {
      const g = await api('/api/goals').catch(() => ({ items: [] }));
      S.goals = (g.items || []).filter(x => x.status !== 'cancelled');
    }
  },
};

/* ============================================================
   ★ 2026-12-04：级联下拉数据加载
   ------------------------------------------------------------
   后端已就绪：
     GET /api/geo/cascade?level=province
     GET /api/geo/cascade?level=city&parent=广东省
     GET /api/geo/cascade?level=county&parent=佛山市
   返回：{"items":[{"value","label","source"}], "level", "parent", "count"}

   ★ 用户反馈：「省、市、区都是输入搜索而不是下拉选取，
     甚至我输入了省，市，区居然还对不上」
     → 改成真正的级联下拉：选出来的值**天然对得上**
       （市一定属于所选省，区一定属于所选市）。
   ============================================================ */
async function loadProvinces() {
  S.geoCascade.loading.province = true;
  try {
    const r = await api('/api/geo/cascade?level=province');
    S.geoCascade.provinces = (r && r.items) || [];
  } catch (e) {
    S.geoCascade.provinces = [];
    S.geoCascade.err = '省份列表加载失败：' + e.message;
  }
  S.geoCascade.loading.province = false;
}

async function loadCities(province) {
  if (!province) { S.geoCascade.cities = []; return; }
  S.geoCascade.loading.city = true;
  try {
    const r = await api('/api/geo/cascade?level=city&parent=' + encodeURIComponent(province));
    S.geoCascade.cities = (r && r.items) || [];
  } catch (e) {
    S.geoCascade.cities = [];
    S.geoCascade.err = '城市列表加载失败：' + e.message;
  }
  S.geoCascade.loading.city = false;
}

async function loadCounties(city, province) {
  if (!city) { S.geoCascade.counties = []; return; }
  S.geoCascade.loading.county = true;
  try {
    const ps = new URLSearchParams();
    ps.set('level', 'county');
    ps.set('parent', city);
    if (province) ps.set('province', province);
    const r = await api('/api/geo/cascade?' + ps.toString());
    S.geoCascade.counties = (r && r.items) || [];
  } catch (e) {
    S.geoCascade.counties = [];
    S.geoCascade.err = '区县列表加载失败：' + e.message;
  }
  S.geoCascade.loading.county = false;
}

/** 把级联三层的当前值规范化（后端 /api/geo/normalize），
 *  保证「广东省 / 佛山市 / 顺德区」三段严丝合缝。 */
async function normalizeGeo() {
  if (!S.province && !S.city && !S.county) return;
  try {
    const ps = new URLSearchParams();
    if (S.province) ps.set('province', S.province);
    if (S.city) ps.set('city', S.city);
    if (S.county) ps.set('county', S.county);
    const r = await api('/api/geo/normalize?' + ps.toString());
    if (!r) return;
    const p = r.province || S.province;
    const c = r.city || S.city;
    const x = r.county || S.county;
    let changed = false;
    if (p && p !== S.province) { S.province = p; changed = true; }
    if (c && c !== S.city) { S.city = c; changed = true; }
    if (x && x !== S.county) { S.county = x; changed = true; }
    if (changed) {
      // 规范化后可能跨了省/市 → 重载下级列表
      if (S.province) await loadCities(S.province);
      if (S.city) await loadCounties(S.city, S.province);
    }
  } catch (e) {
    /* 规范化失败不阻塞 —— 下拉选出来的值本身就是标准名 */
  }
}

/* ============================================================
   渲染：页签外壳
   ============================================================ */
const TABS = [
  ['plan', '规划'],
  ['people', '同行人'],
  ['places', '地点库'],
  ['wishlist', '收藏'],
  ['vehicles', '车辆'],
  ['goals', '目标'],
  ['plans', '方案'],
  ['ask', '问答'],
];

function render() {
  const c = $('#content');
  c.innerHTML = `
    <nav class="tv-tabs" role="tablist">
      ${TABS.map(([k, label]) => `
        <button class="tv-tab ${S.tab === k ? 'on' : ''}" data-tab="${k}"
                role="tab" aria-selected="${S.tab === k}">${label}</button>`).join('')}
    </nav>
    <div class="tv-wrap">
      ${viewFor(S.tab)}
    </div>
    ${S.modal ? renderModal() : ''}
    ${XLS.open ? renderXhsLoginModal() : ''}`;
  bind();
  mountCharts();
  if (XLS.open) bindXhsLogin();
}

/* ============================================================
   图表挂载（2026-12-03）
   ------------------------------------------------------------
   ★ 原则：**有数据才画，没数据显示空状态**
     —— 图表函数（V5Travel.*）内部会 showEmpty()，
        这里只负责把「API 的原始结构」翻译成「图表函数要的形状」。
   ★ 图表本身的扁平化/文字令牌/去光晕 → 共享层 v5-chart.js 负责
     （V5Travel.chartInit 走 V5Chart.init）
   ============================================================ */

/** 报告的 days[].timeline[] → 甘特图要的行（start_at/end_at/title/day…） */
function ganttRowsFromReport(report) {
  const out = [];
  const days = (report && report.days) || [];
  days.forEach((dy, di) => {
    const label = dy.date
      ? (String(dy.date).slice(5).replace('-', '/') + ' ' + (dy.weekday || ''))
      : ('第' + (di + 1) + '天');
    (dy.timeline || []).forEach((it) => {
      const start = String(it.time || it.start_at || '').slice(0, 5);
      const end = String(it.end_time || it.end_at || '').slice(0, 5);
      if (!start) return;
      out.push({
        title: it.place || it.title || '',
        category: it.category || '其他',
        day: di + 1,
        day_label: label,
        start_at: start,
        end_at: end || start,
        // 报告里的 cost 是「人均 60 元」这样的字符串 → 转成数字
        cost: parseInt(String(it.cost || '').replace(/[^\d.]/g, ''), 10) || 0,
        drive_min: Number(it.drive_min) || 0,
      });
    });
  });
  return out;
}

/** 已保存方案 / 最近打开的方案 的 timeline[] → 甘特图行 */
function ganttRowsFromPlan(plan) {
  const out = [];
  const tl = (plan && plan.timeline) || [];
  tl.forEach((it, i) => {
    const start = String(it.time || it.start_at || '').slice(0, 5);
    if (!start) return;
    out.push({
      title: it.title || it.place || '',
      category: it.category || '其他',
      day: 1,
      day_label: (plan.date_from ? String(plan.date_from).slice(5) : '') || '第1天',
      start_at: start,
      end_at: String(it.end_time || it.end_at || '').slice(0, 5) || start,
      cost: parseInt(String(it.cost || '').replace(/[^\d.]/g, ''), 10) || 0,
    });
  });
  return out;
}

/** 同行人的 interests（逗号串）→ 偏好雷达要的 [{category, score}] */
function prefProfiles() {
  const picked = new Set(S.picked || []);
  const rows = (S.companions || [])
    .filter((c) => picked.has(c.id) || (S.picked || []).length === 0)
    .map((c) => {
      const cats = String(c.interests || '')
        .split(/[,，、\s]+/).map((x) => x.trim()).filter(Boolean);
      return {
        name: c.name || '同行人',
        prefs: cats.map((cat, i) => ({ category: cat, score: Math.max(1, 6 - i) })),
      };
    })
    .filter((p) => p.prefs.length);
  return rows;
}

/**
 * 取「方案页」要画的时间线：
 *   ① 优先用最近打开的方案（showPlan() 存进 S.curPlan）
 *   ② 没有就退回刚才生成的旅行报告（同一套时间线，也是方案）
 *   ③ 都没有 → 空数组 → 图表函数显示空状态
 */
function currentPlanTimeline() {
  if (S.curPlan && (S.curPlan.timeline || []).length) return ganttRowsFromPlan(S.curPlan);
  const fromReport = ganttRowsFromReport(S.report);
  if (fromReport.length) return fromReport;
  return [];
}

function mountCharts() {
  if (!window.V5Travel || !window.V5Chart) return;
  const T = window.V5Travel;
  const has = (id) => !!document.getElementById(id);

  try {
    // ★ 每次 render() 都会把 #content.innerHTML 整块换掉 ——
    //   旧的图表容器已经从 DOM 里消失了，但共享层 instances 表里还留着
    //   那些 ECharts 实例（它们没被 dispose）。
    //   → 下次 init() 会复用这个「挂在已移除节点上的旧实例」，
    //     于是新容器里永远没有 canvas（图表画不出来）。
    //   ⇒ 挂载前先把旧实例全部销毁。
    if (typeof window.V5Chart.disposeAll === 'function') {
      window.V5Chart.disposeAll();
    }

    // ---------- 规划页：甘特图 + 天气曲线 ----------
    if (has('tvGantt')) {
      const rows = ganttRowsFromReport(S.report);
      T.itineraryGantt($('#tvGantt'), rows, { empty: '生成旅行报告后，这里会画出逐条行程' });
    }
    if (has('tvWeather')) {
      const days = (S.weather && S.weather.items) || [];
      T.weatherChart($('#tvWeather'), days, { empty: '点上面的「查一下这几天天气」' });
    }

    // ---------- 方案页：费用饼图 + 品类雷达 ----------
    if (has('tvCostPie')) {
      const rows = currentPlanTimeline();
      T.costPie($('#tvCostPie'), rows, { empty: '打开一个方案后，这里会显示费用构成' });
    }
    if (has('tvCatRadar')) {
      const rows = currentPlanTimeline();
      T.categoryRadar($('#tvCatRadar'), rows, { empty: '打开一个方案后，这里会显示品类配比' });
    }

    // ---------- 地点库页：散点图 ----------
    if (has('tvPlaceScatter')) {
      T.placeScatter($('#tvPlaceScatter'), S.places || [], { empty: '地点库还是空的' });
    }

    // ---------- 同行人页：偏好雷达 ----------
    if (has('tvPrefRadar')) {
      T.preferenceRadar($('#tvPrefRadar'), prefProfiles(), { empty: '给同行人填上「兴趣」后，这里会显示偏好对比' });
    }
  } catch (e) {
    // 图表挂载失败不能影响页面其它功能
    console.warn('[travel] 图表挂载失败', e);
  }
}

function viewFor(tab) {
  switch (tab) {
    case 'plan': return renderSteps();
    case 'people': return renderPeople();
    case 'places': return renderPlaces();
    case 'wishlist': return renderWishlist();
    case 'vehicles': return renderVehicles();
    case 'goals': return renderGoals();
    case 'plans': return renderPlans();
    case 'ask': return renderAsk();
    default: return '';
  }
}

/* ============================================================
   ★ 2026-12-04：省 / 市 / 区县 —— 级联下拉（默认）+ 手动输入兜底
   ------------------------------------------------------------
   为什么不再用输入框：
     用户原话「省、市、区都是输入搜索而不是下拉选取，这就非常麻烦，
     甚至我输入了省，市，区居然还对不上」。
     → 下拉选出来的值天然是标准名，且市一定属于省、区一定属于市。
     → 保留「其他地区」手动输入兜底（有些地方不在库里）。
   ============================================================ */
function renderGeoPicker() {
  const c = S.geoCascade || {};
  const provs = c.provinces || [];
  const cities = c.cities || [];
  const counties = c.counties || [];
  const sel = (list, val, placeholder, name) => `
    <select class="tv-geo-sel" data-geo-sel="${name}" ${list.length ? '' : 'disabled'}>
      <option value="">${esc(placeholder)}</option>
      ${list.map(it => `
        <option value="${esc(it.value)}" ${val === it.value ? 'selected' : ''}>${esc(it.label || it.value)}</option>`).join('')}
    </select>`;

  return `
  <div class="tv-geo">
    <div class="tv-geo-cascade">
      ${sel(provs, S.province, c.loading.province ? '加载中…' : '选择省 / 自治区 / 直辖市', 'province')}
      ${sel(cities, S.city, !S.province ? '先选省' : (c.loading.city ? '加载中…' : '选择市'), 'city')}
      ${sel(counties, S.county, !S.city ? '先选市' : (c.loading.county ? '加载中…' : '选择区 / 县'), 'county')}
    </div>
    <div class="tv-geo-actions">
      <button class="tv-mini primary" id="btnGeoSearch" ${(!S.province && !S.city && !S.county) ? 'disabled' : ''}>搜周边真实地点</button>
      <button class="tv-geo-manual-toggle" id="btnGeoManual" aria-expanded="${S.geoManual ? 'true' : 'false'}">
        ${S.geoManual ? '收起手动输入' : '其他地区？手动输入'}
      </button>
    </div>
    ${S.geoManual ? `
      <div class="tv-geo-manual">
        <label class="tv-field">
          <span>手动地点</span>
          <input type="text" id="geoManualText" value="${esc(S.geoManualText)}"
                 placeholder="如 广东省 · 佛山市 · 顺德区（不确定写法也行，AI 会自己归一）">
        </label>
        <button class="tv-mini" id="btnGeoManualApply">用这个地点</button>
      </div>` : ''}
    <div class="tv-geo-hint">
      ${S.province || S.city || S.county
        ? `已选：${esc([S.province, S.city, S.county].filter(Boolean).join(' · '))}`
        : '省 → 市 → 区县三级下拉，选完自动对齐，不会对不上。'}
    </div>
    ${S.geoCascade && S.geoCascade.err ? `<div class="tv-err">${esc(S.geoCascade.err)}</div>` : ''}
    ${S.geoMsg ? `<div class="tv-err">${esc(S.geoMsg)}</div>` : ''}
  </div>`;
}

/* ============================================================
   ★ 2026-12-04：低频配置面板（检索来源 / 小红书 Cookie）
   ------------------------------------------------------------
   原来「小红书笔记 / 网页搜索 / Cookie」三个控件直接摊在第一屏，
   和「去哪」抢注意力。→ 收进可折叠面板，默认收起。
   ============================================================ */
function renderSourcePanel() {
  // ★ 用 JS 显隐（而不是 <details>）——
  //   关闭的 <details> 内容在 Chrome 里仍参与 getBoundingClientRect，
  //   会和下方的 CTA 判成「重叠」（审计实测踩到）。
  //   显隐渲染则彻底不占布局。
  return `
  <div class="tv-srcpanel">
    <button type="button" class="tv-srcpanel-sum" id="btnSrcPanel"
            aria-expanded="${S.srcPanelOpen ? 'true' : 'false'}">
      <span class="tv-srcpanel-caret">${S.srcPanelOpen ? '▾' : '▸'}</span>
      <span class="tv-srcpanel-t">检索来源与登录</span>
      <span class="tv-srcpanel-s">${esc(sourceSummary())}</span>
    </button>
    ${S.srcPanelOpen ? `
    <div class="tv-srcpanel-b">
      <div class="tv-geo-sources">
        <span class="tv-geo-sources-t">数据来源</span>
        <label><input type="checkbox" id="ckUseXhs" ${S.useXhs !== false ? 'checked' : ''}> 小红书笔记</label>
        <label><input type="checkbox" id="ckUseWeb" ${S.useWeb !== false ? 'checked' : ''}> 网页搜索</label>
        <button class="tv-mini" id="btnXhsCookie">${iconSvg('key', 13, '')} 小红书登录</button>
        ${S.xhsCookieSet ? '<button class="tv-mini danger" id="btnXhsLogout">退出登录</button>' : ''}
        <span class="tv-geo-sources-n">${S.xhsCookieSet
          ? '已登录小红书 · 可直连小红书搜索（笔记正文可读）'
          : '未登录小红书 · 走搜索引擎收录的小红书笔记（笔记标题可读，其余字段原文未提及）'}</span>
      </div>
      <div class="tv-srcpanel-note">
        点「小红书登录」会弹出二维码，用小红书 App 扫一下，
        程序自动把登录 Cookie 存到本机数据库（不会发给任何人）。
      </div>
    </div>` : ''}
  </div>`;
}

function sourceSummary() {
  const bits = [];
  if (S.useXhs !== false) bits.push('小红书');
  if (S.useWeb !== false) bits.push('网页');
  if (!bits.length) return '已全部关闭';
  return bits.join(' · ') + (S.xhsCookieSet ? ' · 已登录' : ' · 未登录小红书');
}

/* ============================================================
   页签一：规划（四步选择器 + 报告）
   ============================================================ */
function renderSteps() {
  const acts = S.meta.activities || [];

  /* ★ 2026-12-04：左右分栏 —— 左边表单，右边结果。
     窄屏自动堆叠（CSS media query）。 */
  return `
  <div class="tv-split">
  <div class="tv-split-l">
  <div class="tv-steps">
  <!-- ① 问什么 —— 第一屏第一件事 -->
  <section class="tv-step">
    <div class="tv-stepno">1</div>
    <div class="tv-step-main">
      <h2 class="tv-stept">想了解什么<em>（一句话说清，AI 照着答）</em></h2>
      <textarea class="tv-askbox" id="tvAskBox" rows="2"
        placeholder="如：带老人去顺德，两天一夜，吃得清淡，别排太满">${esc(S.ask || '')}</textarea>
      <div class="tv-quick tv-quick-ask">
        <button class="tv-chip" data-ask-tpl="附近有什么好吃的">附近有什么好吃的</button>
        <button class="tv-chip" data-ask-tpl="两天怎么安排最舒服">两天怎么安排最舒服</button>
        <button class="tv-chip" data-ask-tpl="适合带孩子的地方">适合带孩子的地方</button>
        <button class="tv-chip" data-ask-tpl="人均大概要花多少">人均大概要花多少</button>
      </div>
    </div>
  </section>

  <!-- ② 去哪儿 —— 级联下拉 -->
  <section class="tv-step">
    <div class="tv-stepno">2</div>
    <div class="tv-step-main">
      <h2 class="tv-stept">去哪儿<em>（省 → 市 → 区县，下拉选取，自动对齐）</em></h2>
      ${renderGeoPicker()}
    </div>
  </section>

  <!-- ③ 和谁一起去 -->
  <section class="tv-step">
    <div class="tv-stepno">3</div>
    <div class="tv-step-main">
      <h2 class="tv-stept">和谁一起去</h2>
      <div class="tv-people">
        ${S.companions.map(c => `
          <button class="tv-person ${S.picked.includes(c.id) ? 'on' : ''}" data-pid="${c.id}">
            <span class="tv-av">${esc(String(c.name || '?').slice(0, 1))}</span>
            <span class="tv-pinfo">
              <span class="tv-pname">${esc(c.name)}</span>
              <span class="tv-psub">${esc(c.relation || '')}${
                c.dietary ? ' · 忌' + esc(String(c.dietary).slice(0, 8)) : ''}</span>
            </span>
          </button>`).join('')}
        ${S.companions.length ? '' :
          '<div class="tv-warn">还没有同行人 —— 去「同行人」页签加一个</div>'}
      </div>
      ${S.picked.length ? '' : '<div class="tv-warn">至少选一个人</div>'}
    </div>
  </section>

  <!-- ④ 什么时候 + 想玩什么 -->
  <section class="tv-step">
    <div class="tv-stepno">4</div>
    <div class="tv-step-main">
      <h2 class="tv-stept">什么时候去 · 想玩什么</h2>
      <div class="tv-row">
        <label class="tv-field">
          <span>出发</span>
          <input type="date" id="dFrom" value="${esc(S.dateFrom)}">
        </label>
        <label class="tv-field">
          <span>返程</span>
          <input type="date" id="dTo" value="${esc(S.dateTo)}">
        </label>
        <label class="tv-field">
          <span>每天开始</span>
          <input type="number" id="hStart" min="0" max="23" value="${S.startHour}">
        </label>
        <label class="tv-field">
          <span>每天结束</span>
          <input type="number" id="hEnd" min="1" max="24" value="${S.endHour}">
        </label>
      </div>
      <div class="tv-quick">
        <button class="tv-chip ${S.dateFrom === S.dateTo ? 'on' : ''}" data-days="0">当天往返</button>
        <button class="tv-chip ${S.dateTo && S.dateFrom !== S.dateTo ? 'on' : ''}" data-days="1">住一晚</button>
        <button class="tv-chip" data-days="2">两天</button>
      </div>
      <!-- ★ 2026-12-04：出行身份（本地人模式）—— 独立 DOM 区域，tvLocal* 前缀 -->
      ${tvLocalRenderModePicker()}
      <div class="tv-weather" id="wbox">${renderWeather()}</div>
      <div class="tv-acts">
        ${acts.map(a => `
          <button class="tv-act ${S.activities.includes(a.key) ? 'on' : ''}" data-act2="${a.key}"
                  title="${esc(a.desc)}">
            <span class="tv-act-i">${emoSvg(a.icon, 18)}</span>
            <span class="tv-act-n">${esc(a.name)}</span>
            <span class="tv-act-d">${escE(a.desc)}</span>
          </button>`).join('')}
      </div>
      ${S.activities.length ? '' : '<div class="tv-warn">至少选一种娱乐方式</div>'}
    </div>
  </section>
  </div>

  <div class="tv-go">
    ${renderSourcePanel()}
    <button class="tv-cta" id="btnGo" ${S.busy ? 'disabled' : ''}>
      ${S.busy ? '正在生成…' : '生成旅行报告'}
    </button>
    ${S.err ? `<div class="tv-err">${esc(S.err)}</div>` : ''}
  </div>
  </div><!-- /tv-split-l -->

  <div class="tv-split-r">
  ${renderStreamBox()}
  ${S.report ? renderReport(S.report) : (S.busy || S.stream.active ? '' : renderEmpty())}

  <!-- ★ 图表（2026-12-03）：行程甘特图 + 天气曲线
       —— 有数据才画，没数据显示空状态（V5Travel.* 内部处理） -->
  <div class="tv-charts">
    <div class="chart-card">
      <div class="chart-head">
        <span class="chart-title">行程甘特图</span>
        <span class="chart-sub">横轴 24 小时 · 一行一条安排</span>
      </div>
      <div class="chart lg" id="tvGantt"></div>
    </div>
    <div class="chart-card">
      <div class="chart-head">
        <span class="chart-title">这几天天气</span>
        <span class="chart-sub">最高 / 最低温 · 降水概率</span>
      </div>
      <div class="chart" id="tvWeather"></div>
    </div>
  </div>
  </div><!-- /tv-split-r -->
  </div><!-- /tv-split -->`;
}

/* ============================================================
   ★ 2026-12-04：流式进度 + 打字机 + 重试
   ------------------------------------------------------------
   用户原话：「没有等待的过程，没有交互的逻辑，也没有流式输出，
   甚至看不清进展」→ 做成三块：
     · 进度条 + 当前阶段（现在在干什么）
     · 阶段清单（已经做了什么）
     · 方案文本逐段出现（打字机）
   ============================================================ */
function renderStreamBox() {
  const st = S.stream || {};
  if (!st.active && !st.done && !st.err) return '';

  /* 已完成的阶段 */
  const doneSteps = st.steps || [];
  const cur = st.stage || '';
  const pct = Math.max(0, Math.min(100, Number(st.pct || 0)));

  return `
  <section class="tv-progress" id="tvProgress">
    <div class="tv-pg-top">
      <span class="tv-pg-stage" id="tvPgStage">${esc(cur || '正在生成…')}</span>
      <span class="tv-pg-pct" id="tvPgPct">${st.active ? pct + '%' : (st.done ? '完成' : '')}</span>
    </div>
    <div class="tv-pg-bar v5-bar"><div class="tv-pg-fill v5-bar-fill" id="tvPgFill" style="width:${pct}%"></div></div>
    <ul class="tv-pg-steps" id="tvPgSteps">
      ${doneSteps.map(s => `<li class="tv-pg-step done"><span class="tv-pg-dot"></span><span>${esc(s)}</span></li>`).join('')}
      ${cur ? `<li class="tv-pg-step on"><span class="tv-pg-dot"></span><span>${esc(cur)}</span></li>` : ''}
    </ul>
  </section>

  ${st.err ? `
  <section class="tv-retry" id="tvRetry">
    <span class="tv-retry-t">${esc(st.err)}</span>
    <button class="tv-btn primary" id="tvRetryBtn">${iconSvg('refresh', 13, '')} 重试</button>
    <button class="tv-btn" id="tvStopBtn">${iconSvg('stop', 12, '')} 停止</button>
  </section>` : ''}

  ${st.text ? `
  <section class="tv-stream" id="tvStream">
    <div class="tv-stream-t">方案草稿（边生成边出）</div>
    <div class="tv-stream-b" id="tvStreamBody">${esc(st.text)}${st.active ? '<span class="tv-cursor">▍</span>' : ''}</div>
  </section>` : ''}`;
}

function renderEmpty() {
  return `<div class="tv-empty">
    <div class="tv-empty-i">${iconSvg('compass', 40, '')}</div>
    <div class="tv-empty-t">说清想了解什么、选好省市和同行人，AI 出一份能照着走的报告</div>
    <div class="tv-empty-s">
      报告会包含：逐日时间轴、每一站为什么去、现场提示、
      真实的饭店/酒店/景点名称与地址、人均预算、打包清单。
    </div>
  </div>`;
}

function renderWeather() {
  if (!S.weather) {
    return `<button class="tv-mini" id="btnWeather">查一下这几天天气</button>`;
  }
  const w = S.weather;
  return `<div class="tv-wrow">
    <span class="tv-wsum">${escE(w.summary || '')}</span>
    ${(w.items || []).slice(0, 4).map(d => `
      <span class="tv-wday"><b>${esc(String(d.date || '').slice(5))}</b> ${esc(d.weather || '')}</span>`).join('')}
    <span class="tv-wsrc">${esc(w.source || '')}</span>
  </div>`;
}

/* ============================================================
   报告渲染
   ============================================================ */
function renderReport(r) {
  let out = `<article class="tvr">`;

  out += `<header class="tvr-head">
    <div class="tvr-headrow">
      <div>
    <div class="tvr-kicker">${esc(r.city)}${r.area ? ' · ' + esc(r.area) : ''} · 旅行报告</div>
    <h1 class="tvr-title">${esc(r.title || '')}</h1>
    ${r.headline ? `<p class="tvr-lead">${esc(r.headline)}</p>` : ''}
      </div>
    </div>
    ${r.ai_used === false && r.fallback_reason ? `
      <div class="tv-fallback">
        <b>这份报告不是 AI 写的</b>
        <span>${escE(r.fallback_reason)}</span>
        <span>地点名称、地址、营业时间仍然来自真实检索清单 —— 没有编造，但缺少 AI 的推荐理由。</span>
      </div>` : ''}
    <div class="tvr-facts">
      <span class="tvf"><b>${(r.days || []).length}</b>天</span>
      <span class="tvf"><b>${(r.activities || []).length}</b>种玩法</span>
      ${r.budget && r.budget.total ? `<span class="tvf"><b>${esc(r.budget.total)}</b></span>` : ''}
      <span class="tvf"><b>${lenPlaces(r)}</b>个真实地点</span>
    </div>
    ${tvExportBar(r)}
  </header>`;

  for (const dy of (r.days || [])) {
    out += `<section class="tvr-day">
      <div class="tvday-head">
        <div class="tvday-date">
          <span class="tvday-d">${esc(String(dy.date || '').slice(8))}</span>
          <span class="tvday-m">${esc(String(dy.date || '').slice(0, 7))} ${esc(dy.weekday || '')}</span>
        </div>
        <div class="tvday-main">
          <div class="tvday-theme">${esc(dy.theme || '')}</div>
          ${dy.weather ? `<div class="tvday-w">${esc(dy.weather)}</div>` : ''}
        </div>
        ${dy.day_cost ? `<div class="tvday-c">${esc(dy.day_cost)}</div>` : ''}
      </div>
      <ol class="tvtl">
        ${(dy.timeline || []).map(it => `
          <li class="tvstop">
            <div class="tvstop-time">
              <span class="tvstop-t">${esc(it.time || '')}</span>
              ${it.end_time ? `<span class="tvstop-e">${esc(it.end_time)}</span>` : ''}
              ${it.meal ? `<span class="tvstop-meal">${esc(it.meal)}</span>` : ''}
            </div>
            ${tvPhotoFig(it)}
            <div class="tvstop-body">
              <div class="tvstop-head">
                <span class="tvstop-place">${esc(it.place || '')}</span>
                ${it.category ? `<span class="tvstop-cat">${esc(it.category)}</span>` : ''}
                ${it.cost ? `<span class="tvstop-cost">${esc(it.cost)}</span>` : ''}
                ${it.stay ? `<span class="tvstop-stay">${esc(it.stay)}</span>` : ''}
                ${it._in_list === false ? '<span class="tvstop-warn">未在检索结果中</span>' : ''}
              </div>
              ${it.drive ? `<div class="tvstop-drive">${iconSvg('car', 12, '')} ${esc(it.drive)}</div>` : ''}
              ${it.address ? `<div class="tvstop-addr">${iconSvg('pin', 12, '')} ${esc(it.address)}</div>` : ''}
              ${it.why ? `<p class="tvstop-why">${escE(it.why)}</p>` : ''}
              ${it.tip ? `<p class="tvstop-tip"><b>现场提示</b>${esc(it.tip)}</p>` : ''}
              ${tvActionsHtml(it)}
            </div>
          </li>`).join('')}
      </ol>
    </section>`;
  }

  if ((r.hotels || []).length) {
    out += `<section class="tvr-box">
      <h3 class="tvr-box-t">住哪儿</h3>
      ${r.hotels.map(h => `
        <div class="tvr-hotel">
          <div class="tvr-hotel-fig">
            ${h.photo && h.photo.url
              ? `<img class="tvr-hotel-img" src="${esc(h.photo.url)}" alt="${esc(h.name || '')}" loading="lazy">`
              : '<div class="tvr-hotel-nophoto">暂无配图</div>'}
          </div>
          <div class="tvr-hotel-b">
            <div class="tvr-hn">${esc(h.name || '')}</div>
            ${h.address ? `<div class="tvr-ha">${iconSvg('pin', 12, '')} ${esc(h.address)}</div>` : ''}
            ${h.phone ? `<div class="tvr-ha">${iconSvg('phone', 12, '')} ${esc(h.phone)}</div>` : ''}
            ${h.price ? `<div class="tvr-hp">${esc(h.price)}</div>` : ''}
            ${h.why ? `<div class="tvr-hw">${escE(h.why)}</div>` : ''}
            ${tvActionsHtml(h)}
          </div>
        </div>`).join('')}
    </section>`;
  }

  if (r.budget && (r.budget.breakdown || []).length) {
    out += `<section class="tvr-box">
      <h3 class="tvr-box-t">预算</h3>
      ${r.budget.total ? `<div class="tv-btot">${esc(r.budget.total)}</div>` : ''}
      <ul class="tvr-list">${r.budget.breakdown.map(x => `<li>${esc(x)}</li>`).join('')}</ul>
    </section>`;
  }

  if ((r.packing || []).length) {
    out += `<section class="tvr-box">
      <h3 class="tvr-box-t">要带的东西</h3>
      <ul class="tv-chips">${r.packing.map(x => `<li>${esc(x)}</li>`).join('')}</ul>
    </section>`;
  }

  if ((r.tips || []).length) {
    out += `<section class="tvr-box">
      <h3 class="tvr-box-t">提醒</h3>
      <ul class="tvr-list">${r.tips.map(x => `<li>${esc(x)}</li>`).join('')}</ul>
    </section>`;
  }

  if ((r.alternatives || []).length) {
    out += `<section class="tvr-box">
      <h3 class="tvr-box-t">换个走法</h3>
      ${r.alternatives.map(a => `
        <div class="tvr-alt">
          <div class="tvr-an">${esc(a.name || '')}</div>
          <div class="tvr-aw">${escE(a.why || '')}</div>
        </div>`).join('')}
    </section>`;
  }

  /* 检索到的真实地点清单 —— 让用户能核对、能收藏 */
  if ((r.places || []).length) {
    out += `<section class="tvr-box">
      <h3 class="tvr-box-t">这次检索到的真实地点（${r.places.length}）</h3>
      <ul class="tvr-places">
        ${r.places.map(p => `
          <li class="tvr-place">
            ${p.photo && p.photo.url
              ? `<img class="tvr-place-img" src="${esc(p.photo.url)}" alt="${esc(p.name || '')}" loading="lazy">`
              : '<div class="tvr-place-nophoto">暂无配图</div>'}
            <div class="tvr-place-b">
              <span class="tvr-pn">${esc(p.name || '')}</span>
              <span class="tvr-pc">${esc(p.category || '')}${p.avg_cost ? ' · ' + esc(money(p.avg_cost)) : ''}${p.rating ? ' · ' + esc(p.rating) + ' 分' : ''}</span>
              ${p.address ? `<span class="tvr-pa">${esc(p.address)}</span>` : ''}
              ${p.phone ? `<span class="tvr-pa">${iconSvg('phone', 11, '')} ${esc(p.phone)}</span>` : ''}
              <span class="tvr-psrc">${esc(p.source_label || p.source || '')}</span>
              ${tvActionsHtml(p)}
              <button class="tv-mini tv-wish" data-wish-pid="${p.id || ''}"
                    data-wish-name="${esc(p.name || '')}"
                    data-wish-cat="${esc(p.category || '')}"
                    data-wish-addr="${esc(p.address || p.street || '')}"
                    data-wish-src="${esc(p.source || '')}"
                    data-wish-url="${esc(p.source_url || '')}">＋收藏</button>
            </div>
          </li>`).join('')}
      </ul>
    </section>`;
  }

  out += `</article>`;
  return out;
}

function lenPlaces(r) {
  let n = 0;
  for (const dy of (r.days || [])) n += (dy.timeline || []).length;
  return n;
}

/* ============================================================
   ★ 2026-12-04：真实配图（用户：「应该有更多的真实配图」）
   ------------------------------------------------------------
   ★ 绝不用 emoji 当配图 —— 没图就明确写「暂无配图」。
   ★ 图源优先级：① 地图实拍（places[].image_url）② 图片搜索
   ============================================================ */
function tvPhotoFig(it) {
  const ph = it && it.photo;
  if (ph && ph.url) {
    return `<div class="tvstop-fig">
      <img class="tvstop-img" src="${esc(ph.url)}" alt="${esc(it.place || it.name || '')}" loading="lazy">
      <span class="tvstop-phsrc">${esc(ph.source || '真实配图')}</span>
    </div>`;
  }
  return `<div class="tvstop-fig">
    <div class="tvstop-nophoto">这一站<br>暂无配图</div>
  </div>`;
}

/* ============================================================
   ★ 2026-12-04：地址 → 地图、电话 → 拨号（用户：「直接触发地图、拨号」）
   ------------------------------------------------------------
   ★ 链接由后端算好（坐标系已统一：WGS-84 → GCJ-02 / BD-09），
     前端只渲染，不自己拼坐标。
   ★ 必须带文字（「地图」「拨号」），不能只有图标。
   ============================================================ */
function tvActionsHtml(it) {
  const a = (it && it.actions) || {};
  const btns = [];
  if (a.amap) {
    btns.push(`<a class="tv-act" href="${esc(a.amap)}" target="_blank" rel="noopener noreferrer">${iconSvg('pin', 12, '')} 高德地图</a>`);
  }
  if (a.baidu) {
    btns.push(`<a class="tv-act" href="${esc(a.baidu)}" target="_blank" rel="noopener noreferrer">${iconSvg('pin', 12, '')} 百度地图</a>`);
  }
  /* ★ 一个地点可能有多个电话 → 每个都能单独点 */
  const tels = Array.isArray(a.tels) && a.tels.length ? a.tels
    : (a.tel ? [a.tel] : []);
  tels.forEach((t, i) => {
    const num = String(t).replace(/^tel:/, '');
    btns.push(`<a class="tv-act tel" href="${esc(t)}">${iconSvg('phone', 12, '')} 拨号 ${esc(num)}${tels.length > 1 && i < tels.length - 1 ? ' /' : ''}</a>`);
  });
  if (!btns.length) return '';
  return `<div class="tv-actions">${btns.join('')}</div>`;
}

/* ============================================================
   ★ 2026-12-04：一键导出（用户：「方案没有一键导出」）
   ------------------------------------------------------------
   ★ HTML 是**自包含单文件**（图片 base64 内嵌）→ 拷到别的机器双击能看。
   ★ Markdown 给愿意看源码 / 贴笔记的人。
   ============================================================ */
function tvExportBar(r) {
  return `<div class="tv-export" id="tvExport">
    <span class="tv-export-t">${iconSvg('download', 13, '')} 一键导出</span>
    <button class="tv-btn primary" data-tv-export="html">导出 HTML（图片已内嵌）</button>
    <button class="tv-btn" data-tv-export="markdown">导出 Markdown</button>
    <span class="tv-export-s" id="tvExportMsg">双击 HTML 就能离线打开</span>
  </div>`;
}

/** ★ 触发下载（Blob + createObjectURL） */
function tvDownload(filename, mime, content) {
  const blob = new Blob([content], { type: mime || 'text/plain;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename || 'travel-report.html';
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
}

/** ★ 导出（调后端生成，再下载） */
async function tvDoExport(fmt) {
  const msg = document.getElementById('tvExportMsg');
  const btns = Array.from(document.querySelectorAll('[data-tv-export]'));
  btns.forEach(b => { b.disabled = true; });
  if (msg) msg.textContent = fmt === 'html' ? '正在打包（含图片）…' : '正在生成 Markdown…';
  try {
    const r = await api('/api/export', { method: 'POST', body: {
      report: S.report, format: fmt,
    }});
    tvDownload(r.filename, r.mime, r.content);
    const kb = Math.round((r.content || '').length / 1024);
    if (msg) msg.textContent = `已下载 ${r.filename}（${kb} KB）`;
    toast('导出完成：' + r.filename, 'ok');
  } catch (e) {
    if (msg) msg.textContent = '导出失败：' + e.message;
    toast('导出失败：' + e.message, 'err');
  } finally {
    btns.forEach(b => { b.disabled = false; });
  }
}

/* ★ 统一「渲染 + 回填」的顺序。
   render() 会把 #content 整块重画 → 之前塞进 #aiplan-box 的内容会被清空。
   所以：**先 render()，再把 HTML 塞回去**。 */
function renderKeep(boxId, html) {
  render();
  const el = document.getElementById(boxId);
  if (el) el.innerHTML = html;
}

/* ============================================================
   页签二：同行人（真 CRUD）
   ============================================================ */
function renderPeople() {
  return `
  <section class="tv-pane">
    <div class="tv-pane-head">
      <h2 class="tv-pane-t">同行人</h2>
      <button class="tv-cta sm" data-open="companion">＋ 新增同行人</button>
    </div>
    ${S.companions.length ? `
    <div class="tv-cards">
      ${S.companions.map(c => `
        <article class="tv-card" data-cid="${c.id}">
          <div class="tv-card-h">
            <span class="tv-av">${esc(String(c.name || '?').slice(0, 1))}</span>
            <div class="tv-card-hm">
              <div class="tv-card-t">${esc(c.name)}
                ${c.is_core ? '<span class="tv-badge">核心</span>' : ''}
                ${c.is_default ? '<span class="tv-badge alt">默认</span>' : ''}
              </div>
              <div class="tv-card-s">${esc(c.relation || '')}${
                c.city ? ' · ' + esc(c.city) : ''}${
                c.phone ? ' · ' + esc(c.phone) : ''}</div>
            </div>
          </div>
          <dl class="tv-kv">
            ${kv('兴趣', c.interests)}
            ${kv('忌口', c.dietary)}
            ${kv('酒量', c.drinks)}
            ${kv('节奏', c.pace)}
            ${kv(' bedtime', c.bedtime)}
            ${kv('体力上限', c.energy_limit)}
            ${kv('预算档', c.budget_level)}
            ${kv('备注', c.notes)}
          </dl>
          <div class="tv-card-f">
            <button class="tv-mini" data-edit="companion" data-cid="${c.id}">编辑</button>
            <button class="tv-mini" data-def="${c.id}" data-on="${c.is_default ? '0' : '1'}">
              ${c.is_default ? '取消默认' : '设为默认'}</button>
            <button class="tv-mini danger" data-del-companion="${c.id}">删除</button>
          </div>
        </article>`).join('')}
    </div>` : '<div class="tv-empty-s">还没有同行人。点右上角新增 —— 姓名、关系、忌口、兴趣都会进报告。</div>'}

    <!-- ★ 图表（2026-12-03）：同行人偏好对比雷达（按兴趣品类叠加） -->
    <div class="chart-card">
      <div class="chart-head">
        <span class="chart-title">偏好对比</span>
        <span class="chart-sub">按兴趣品类叠加，看谁更爱哪种玩法</span>
      </div>
      <div class="chart lg" id="tvPrefRadar"></div>
    </div>
  </section>`;
}

function kv(k, v) {
  if (v === undefined || v === null || v === '') return '';
  const label = k === ' bedtime' ? '早睡' : k;
  return `<div class="tv-kv-i"><dt>${esc(label)}</dt><dd>${esc(v)}</dd></div>`;
}

/* ============================================================
   页签三：地点库（真 CRUD + 采集 + 采集日志）
   ============================================================ */
function renderPlaces() {
  const cats = Object.keys(S.placeCounts || {});
  return `
  <section class="tv-pane">
    <div class="tv-pane-head">
      <h2 class="tv-pane-t">地点库</h2>
      <button class="tv-cta sm" data-open="place">＋ 手动添加</button>
      <button class="tv-cta sm ghost" id="btnCollect">采集更多地点</button>
    </div>
    <div class="tv-filters">
      <input type="search" id="pk" placeholder="按名称 / 地址搜…" value="${esc(S.placeKw)}">
      <input type="text" id="pp" placeholder="省" value="${esc(S.placeProvince)}">
      <input type="text" id="pc" placeholder="市" value="${esc(S.placeCity)}">
      <input type="text" id="pcy" placeholder="县/区" value="${esc(S.placeCounty)}">
      <select id="pct">
        <option value="">全部品类（${S.places.length}）</option>
        ${cats.map(c => `<option value="${esc(c)}" ${S.placeCat === c ? 'selected' : ''}>${esc(c)}（${S.placeCounts[c]}）</option>`).join('')}
      </select>
      <button class="tv-mini" id="btnPlaceSearch">筛选</button>
    </div>

    <!-- 实时检索：走 /api/search（高德 → OpenStreetMap → 本地库）-->
    <div class="tv-live">
      <div class="tv-live-in">
        <input type="search" id="liveQ" placeholder="实时搜地点，比如「清晖园」「火锅」"
               value="${esc(S.liveQ)}">
        <button class="tv-mini" id="btnLive">搜</button>
      </div>
      ${S.liveBusy ? '<div class="tv-live-hint">正在检索真实地点…</div>' : ''}
      ${S.liveErr ? `<div class="tv-live-hint err">${esc(S.liveErr)}</div>` : ''}
      ${(S.liveSources || []).length ? `
      <div class="tv-live-meta">本次用到的来源：
        ${S.liveSources.map(x => `${esc(x.label)}（能给：${esc((x.can || []).join('/') || '—')}）`).join(' · ')}
      </div>` : ''}
      ${(S.liveMessages || []).length ? `
      <ul class="tvr-list tv-live-msgs">
        ${S.liveMessages.map(m => `<li>${esc(m)}</li>`).join('')}
      </ul>` : ''}
      ${(S.liveResults || []).length ? `
      <div class="tv-live-meta">找到 ${S.liveResults.length} 个真实地点</div>
      <div class="tv-list">
        ${S.liveResults.map(p => `
          <div class="tv-row-item">
            <div class="tv-ri-m">
              <div class="tv-ri-t">${esc(p.name || '')}</div>
              <div class="tv-ri-s">${esc(p.category || p.osm_value || '')}${
                p.province ? ' · ' + esc(p.province) : ''}${
                p.city ? ' · ' + esc(p.city) : ''}${
                p.county ? ' · ' + esc(p.county) : ''}${
                p.address && p.address !== '原文未提及'
                  ? ' · ' + esc(p.address) : ''}${
                p.distance_km ? ' · ' + esc(p.distance_km) + ' km' : ''}</div>
              <div class="tv-ri-s2">${
                p.phone && p.phone !== '原文未提及'
                  ? '电话 ' + esc(p.phone) : '电话 原文未提及'} · ${
                p.rating && p.rating !== '原文未提及'
                  ? '评分 ' + esc(p.rating) : '评分 原文未提及'} · ${
                p.open_from && p.open_from !== '原文未提及'
                  ? '营业 ' + esc(p.open_from)
                    + (p.open_to && p.open_to !== '原文未提及'
                       ? '-' + esc(p.open_to) : '')
                  : '营业 原文未提及'}</div>
              ${p.excerpt ? `<div class="tv-ri-s2">${esc(p.excerpt.slice(0, 120))}</div>` : ''}
            </div>
            <div class="tv-ri-r">
              ${p.avg_cost ? `<span class="tv-tag">${esc(money(p.avg_cost))}</span>` : ''}
              ${p.source_label ? `<span class="tv-tag soft">${esc(p.source_label)}</span>` : ''}
              ${p.source_url ? `<a class="tv-mini" target="_blank" rel="noopener"
                  href="${esc(p.source_url)}">来源</a>` : ''}
              <button class="tv-mini tv-wish" data-wish-pid=""
                      data-wish-name="${esc(p.name || '')}"
                      data-wish-cat="${esc(p.category || p.osm_value || '其他')}"
                      data-wish-addr="${esc(p.address || p.street || '')}"
                      data-wish-src="${esc(p.source_label || p.source || '')}"
                      data-wish-url="${esc(p.source_url || '')}">＋收藏</button>
              <button class="tv-mini" data-add-place="1"
                      data-add-name="${esc(p.name || '')}"
                      data-add-cat="${esc(p.category || p.osm_value || '其他')}"
                      data-add-addr="${esc(p.address || p.street || '')}"
                      data-add-src="${esc(p.source_label || p.source || '')}"
                      data-add-url="${esc(p.source_url || '')}"
                      data-add-lat="${esc(p.lat || '')}"
                      data-add-lng="${esc(p.lng || '')}"
                      data-add-cost="${esc(p.avg_cost || '')}"
                      data-add-score="${esc(p.rating || '')}"
                      data-add-open="${esc(p.open_from || '')}"
                      data-add-close="${esc(p.open_to || '')}"
                      data-add-phone="${esc(p.phone || '')}"
                      data-add-prov="${esc(p.province || '')}"
                      data-add-city="${esc(p.city || '')}"
                      data-add-county="${esc(p.county || '')}">存入地点库</button>
            </div>
          </div>`).join('')}
      </div>` : ''}
    </div>

    ${S.places.length ? `
    <div class="tv-list">
      ${S.places.map(p => `
        <div class="tv-row-item">
          <div class="tv-ri-m">
            <div class="tv-ri-t">${esc(p.name || '')}</div>
            <div class="tv-ri-s">${esc(p.category || '')}${
              p.province ? ' · ' + esc(p.province) : ''}${
              p.city ? ' · ' + esc(p.city) : ''}${
              p.county ? ' · ' + esc(p.county) : ''}${
              p.district ? ' · ' + esc(p.district) : ''}${
              p.address ? ' · ' + esc(p.address) : ''}</div>
          </div>
          <div class="tv-ri-r">
            ${p.avg_cost ? `<span class="tv-tag">${esc(money(p.avg_cost))}</span>` : ''}
            ${p.score ? `<span class="tv-tag">评分 ${esc(p.score)}</span>` : ''}
            ${p.open_from ? `<span class="tv-tag">${esc(p.open_from)}-${esc(p.open_to || '')}</span>` : ''}
            ${p.source ? `<span class="tv-tag soft">${esc(p.source)}</span>` : ''}
            <button class="tv-mini tv-wish" data-wish-pid="${p.id}"
                    data-wish-name="${esc(p.name || '')}"
                    data-wish-cat="${esc(p.category || '')}"
                    data-wish-addr="${esc(p.address || '')}"
                    data-wish-src="${esc(p.source || '')}"
                    data-wish-url="${esc(p.source_url || '')}">＋收藏</button>
            <button class="tv-mini" data-edit="place" data-pid="${p.id}">编辑</button>
            <button class="tv-mini danger" data-del-place="${p.id}">删除</button>
          </div>
        </div>`).join('')}
    </div>` : '<div class="tv-empty-s">没有匹配的地点。换个筛选条件，或者点「采集更多地点」从 OpenStreetMap 拉。</div>'}
    ${S.crawlLog.length ? `
    <div class="tv-sub">
      <h3 class="tv-sub-t">采集日志</h3>
      <ul class="tvr-list">
        ${S.crawlLog.map(l => `<li>${esc(l.city || '')} · ${esc(l.categories || '')} · ${esc(l.source || '')} · ${esc(l.status || '')}${
          l.message ? ' · ' + escE(l.message) : ''}</li>`).join('')}
      </ul>
    </div>` : ''}

    <!-- ★ 图表（2026-12-03）：距离 × 人均花费散点（气泡大小 = 评分） -->
    <div class="chart-card">
      <div class="chart-head">
        <span class="chart-title">地点分布</span>
        <span class="chart-sub">横轴 距离 km · 纵轴 人均花费 · 气泡 = 评分</span>
      </div>
      <div class="chart lg" id="tvPlaceScatter"></div>
    </div>
  </section>`;
}

/* ============================================================
   页签四：收藏（愿望单）
   ============================================================ */
function renderWishlist() {
  return `
  <section class="tv-pane">
    <div class="tv-pane-head">
      <h2 class="tv-pane-t">收藏</h2>
      <span class="tv-pane-s">${S.wishlist.length} 个想去的地方</span>
    </div>
    ${S.wishlist.length ? `
    <div class="tv-list">
      ${S.wishlist.map(w => {
        const p = w.place || {};
        return `<div class="tv-row-item">
          <div class="tv-ri-m">
            <div class="tv-ri-t">${esc(p.name || ('地点 #' + w.place_id))}</div>
            <div class="tv-ri-s">${esc(p.category || '')}${
              p.address ? ' · ' + esc(p.address) : ''}${
              w.note ? ' · 备注：' + escE(w.note) : ''}</div>
          </div>
          <div class="tv-ri-r">
            ${w.status ? `<span class="tv-tag">${esc(w.status)}</span>` : ''}
            ${p.avg_cost ? `<span class="tv-tag">${esc(money(p.avg_cost))}</span>` : ''}
            ${p.source ? `<span class="tv-tag soft">${esc(p.source)}</span>` : ''}
            <button class="tv-mini danger" data-del-wish="${w.id}">移除</button>
          </div>
        </div>`;
      }).join('')}
    </div>` : '<div class="tv-empty-s">还没有收藏。在「地点库」或报告里的地点清单点「＋收藏」。</div>'}
  </section>`;
}

/* ============================================================
   页签五：车辆
   ============================================================ */
function renderVehicles() {
  return `
  <section class="tv-pane">
    <div class="tv-pane-head">
      <h2 class="tv-pane-t">出行工具</h2>
      <button class="tv-cta sm" data-open="vehicle">＋ 新增车辆</button>
    </div>
    ${S.vehicles.length ? `
    <div class="tv-cards">
      ${S.vehicles.map(v => `
        <article class="tv-card">
          <div class="tv-card-h">
            <span class="tv-av sq">${iconSvg('car', 15, '')}</span>
            <div class="tv-card-hm">
              <div class="tv-card-t">${esc(v.name || '')}</div>
              <div class="tv-card-s">${esc(v.kind || '')}${
                v.color ? ' · ' + esc(v.color) : ''}${
                v.plate ? ' · ' + esc(v.plate) : ''}</div>
            </div>
          </div>
          <dl class="tv-kv">
            ${kv('座位', v.seats)}
            ${kv('续航', v.range_km ? v.range_km + ' km' : '')}
            ${kv('单日成本', v.daily_cost ? money(v.daily_cost) : '')}
            ${kv('用途', v.use_for)}
            ${kv('单程上限', v.max_trip_km ? v.max_trip_km + ' km' : '')}
            ${kv('备注', v.notes)}
          </dl>
          <div class="tv-card-f">
            <button class="tv-mini" data-edit="vehicle" data-vid="${v.id}">编辑</button>
            <button class="tv-mini danger" data-del-vehicle="${v.id}">删除</button>
          </div>
        </article>`).join('')}
    </div>` : '<div class="tv-empty-s">还没有登记车辆。</div>'}
  </section>`;
}

/* ============================================================
   页签六：目标
   ============================================================ */
function renderGoals() {
  return `
  <section class="tv-pane">
    <div class="tv-pane-head">
      <h2 class="tv-pane-t">游玩目标</h2>
      <button class="tv-cta sm" data-open="goal">＋ 新增目标</button>
    </div>
    ${S.goals.length ? `
    <div class="tv-cards">
      ${S.goals.map(g => `
        <article class="tv-card">
          <div class="tv-card-h">
            <span class="tv-av sq">${emoSvg(g.icon || '🎯', 15)}</span>
            <div class="tv-card-hm">
              <div class="tv-card-t">${esc(g.name || '')}</div>
              <div class="tv-card-s">${escE(g.desc || '')}</div>
            </div>
          </div>
          <dl class="tv-kv">
            ${kv('品类', g.categories)}
            ${kv('时长', g.duration_hours ? g.duration_hours + ' 小时' : '')}
            ${kv('天数', g.days)}
            ${kv('时段', g.start_hour !== undefined && g.start_hour !== '' ? `${g.start_hour}–${g.end_hour}` : '')}
            ${kv('节奏', g.pace)}
            ${kv('预算档', g.budget_level)}
          </dl>
          <div class="tv-card-f">
            <button class="tv-mini" data-edit="goal" data-gid="${g.id}">编辑</button>
            <button class="tv-mini danger" data-del-goal="${g.id}">删除</button>
          </div>
        </article>`).join('')}
    </div>` : '<div class="tv-empty-s">还没有游玩目标。</div>'}
  </section>`;
}

/* ============================================================
   页签七：历史方案（+ AI 全案 + 深度分析）
   ============================================================ */
function renderPlans() {
  const goals = S.goals.length ? S.goals : [];
  return `
  <section class="tv-pane">
    <div class="tv-pane-head">
      <h2 class="tv-pane-t">方案</h2>
      <button class="tv-cta sm ghost" id="btnAiPlan">AI 出完整方案</button>
      <button class="tv-cta sm ghost" id="btnRulePlan">规则引擎出方案</button>
    </div>
    <div class="tv-planpick">
      <label class="tv-field">
        <span>用哪个目标</span>
        <select id="planGoal">
          ${goals.length ? goals.map(g => `<option value="${g.id}">${esc(g.name || '')}</option>`).join('')
            : '<option value="">（先到「目标」页签加一个）</option>'}
        </select>
      </label>
      <label class="tv-field">
        <span>同行人</span>
        <select id="planComps" multiple size="4">
          ${S.companions.map(c => `<option value="${c.id}" ${S.picked.includes(c.id) ? 'selected' : ''}>${esc(c.name || '')}</option>`).join('')}
        </select>
      </label>
      <button class="tv-mini" id="btnAlt">AI 给几个备选地点</button>
    </div>
    <div class="tv-alt-box" id="alt-box"></div>
    <div class="tv-aiplan-box" id="aiplan-box"></div>
    ${S.plans.length ? `
    <div class="tv-list">
      ${S.plans.map(p => `
        <div class="tv-row-item">
          <div class="tv-ri-m">
            <div class="tv-ri-t">${esc(p.goal_name || p.name || ('方案 #' + p.id))}</div>
            <div class="tv-ri-s">${esc(p.city || '')}${
              p.date_from ? ' · ' + esc(p.date_from) : ''}${
              p.days ? ' · ' + esc(p.days) + ' 天' : ''}</div>
            ${p.ai_comment ? `<div class="tv-ri-ai">${esc(String(p.ai_comment).slice(0, 240))}</div>` : ''}
          </div>
          <div class="tv-ri-r">
            <button class="tv-mini" data-plan-detail="${p.id}">查看</button>
            <button class="tv-mini" data-plan-comment="${p.id}">AI 点评</button>
            <button class="tv-mini" data-plan-analyze="${p.id}">深度分析</button>
            <button class="tv-mini danger" data-del-plan="${p.id}">删除</button>
          </div>
        </div>`).join('')}
    </div>` : '<div class="tv-empty-s">还没有保存过方案。点上面两个按钮生成一份。</div>'}

    <!-- ★ 图表（2026-12-03）：费用构成饼图 + 品类时间配比雷达
         —— 数据来自最近打开的方案；没有就显示空状态 -->
    <div class="tv-charts">
      <div class="chart-card">
        <div class="chart-head">
          <span class="chart-title">费用构成</span>
          <span class="chart-sub">按品类汇总人均花费</span>
        </div>
        <div class="chart" id="tvCostPie"></div>
      </div>
      <div class="chart-card">
        <div class="chart-head">
          <span class="chart-title">品类时间配比</span>
          <span class="chart-sub">每个品类占多少小时</span>
        </div>
        <div class="chart" id="tvCatRadar"></div>
      </div>
    </div>
  </section>`;
}

/* ============================================================
   页签八：问答（流式）
   ============================================================ */
function renderAsk() {
  return `
  <section class="tv-pane">
    <div class="tv-pane-head">
      <h2 class="tv-pane-t">问点什么</h2>
      <span class="tv-pane-s">基于你的同行人档案、车辆、目标、地点库回答</span>
    </div>
    <div class="tv-ask">
      <div class="tv-ask-log" id="askLog">
        ${S.askLog.length ? S.askLog.map((m, i) => `
          <div class="tv-ask-msg ${m.role === 'user' ? 'me' : 'ai'}">
            <div class="tv-ask-q">${escE(m.text)}</div>
            ${m.role === 'user' ? '' : `<div class="tv-ask-a">${escE(m.text)}</div>`}
          </div>`).join('') : '<div class="tv-empty-s">比如：这次去顺德大良，几点出门最合适？</div>'}
      </div>
      <div class="tv-ask-in">
        <input type="text" id="askQ" placeholder="问一句…" value="">
        <button class="tv-cta sm" id="btnAsk" ${S.askBusy ? 'disabled' : ''}>
          ${S.askBusy ? '想…' : '问'}</button>
      </div>
    </div>
  </section>`;
}

/* ============================================================
   弹层（新增 / 编辑 表单）
   ============================================================ */
const FORMS = {
  companion: {
    title: '同行人',
    fields: [
      ['name', '姓名', 'text', true],
      ['relation', '关系', 'text', false, '本人 / 妻子 / 女儿 / 母亲 / 朋友'],
      ['phone', '电话', 'text', false],
      ['city', '常驻城市', 'text', false],
      ['interests', '兴趣', 'text', false, '美食 / 爬山 / 唱歌…（顿号分隔）'],
      ['dietary', '忌口', 'text', false, '不吃辣 / 忌海鲜…'],
      ['drinks', '酒量', 'text', false, '不喝酒 / 一杯 / 能喝'],
      ['pace', '节奏', 'select', false, '', ['慢', '中等', '快']],
      ['bedtime', '早睡时间', 'text', false, '如 22:00'],
      ['budget_level', '预算档', 'select', false, '', ['低', '中', '高']],
      ['energy_limit', '体力上限（小时）', 'number', false, '如 4'],
      ['notes', '备注', 'text', false],
      ['is_core', '核心人物', 'check', false],
      ['is_default', '默认同行人', 'check', false],
    ],
  },
  place: {
    title: '地点',
    fields: [
      ['name', '名称', 'text', true],
      ['category', '品类', 'text', true, '如 景点 / 餐饮 / 酒店'],
      ['province', '省', 'text', false, '如 四川省'],
      ['city', '市', 'text', false, '如 成都市'],
      ['county', '县 / 区', 'text', false, '如 锦江区'],
      ['district', '商圈 / 街道', 'text', false],
      ['address', '地址', 'text', false],
      ['avg_cost', '人均', 'number', false],
      ['score', '评分', 'number', false],
      ['open_from', '营业开始', 'text', false, '如 10:00'],
      ['open_to', '营业结束', 'text', false, '如 22:00'],
      ['lat', '纬度', 'number', false],
      ['lng', '经度', 'number', false],
      ['phone', '电话', 'text', false],
      ['source', '来源', 'text', false],
      ['source_url', '来源链接', 'text', false],
      ['note', '备注', 'text', false],
    ],
  },
  vehicle: {
    title: '出行工具',
    fields: [
      ['name', '车型 / 名称', 'text', true],
      ['kind', '类型', 'text', false, '轿车 / SUV / 电动车'],
      ['plate', '车牌', 'text', false],
      ['color', '颜色', 'text', false],
      ['seats', '座位', 'number', false],
      ['range_km', '续航（km）', 'number', false],
      ['daily_cost', '单日成本（元）', 'number', false],
      ['max_trip_km', '单程上限（km）', 'number', false],
      ['use_for', '用途', 'text', false, '周末自驾 / 市内通勤'],
      ['notes', '备注', 'text', false],
    ],
  },
  goal: {
    title: '游玩目标',
    fields: [
      ['name', '目标名', 'text', true],
      ['icon', '图标', 'text', false, '如 🎯'],
      ['desc', '说明', 'text', false],
      ['categories', '品类（顿号分隔）', 'text', false, '景点、餐饮'],
      ['duration_hours', '时长（小时）', 'number', false],
      ['days', '天数', 'number', false],
      ['start_hour', '开始时间', 'number', false],
      ['end_hour', '结束时间', 'number', false],
      ['pace', '节奏', 'select', false, '', ['慢', '中等', '快']],
      ['budget_level', '预算档', 'select', false, '', ['低', '中', '高']],
      ['needs_car', '需要车', 'check', false],
      ['needs_hotel', '需要住', 'check', false],
    ],
  },
};

function renderModal() {
  const m = S.modal;
  const spec = FORMS[m.kind];
  const d = m.data || {};
  return `
  <div class="tv-modal-mask" data-close-modal="1">
    <div class="tv-modal" onclick="event.stopPropagation()">
      <div class="tv-modal-h">
        <h3 class="tv-modal-t">${m.id ? '编辑' : '新增'}${spec.title}</h3>
        <button class="tv-modal-x" data-close-modal="1">✕</button>
      </div>
      <div class="tv-modal-b">
        ${spec.fields.map(([k, label, type, req, ph, opts]) => {
          const v = d[k] === undefined || d[k] === null ? '' : d[k];
          if (type === 'check') {
            return `<label class="tv-mf check">
              <input type="checkbox" data-mf="${k}" ${v ? 'checked' : ''}>
              <span>${esc(label)}</span></label>`;
          }
          if (type === 'select') {
            return `<label class="tv-mf">
              <span>${esc(label)}</span>
              <select data-mf="${k}">
                <option value="">（不选）</option>
                ${(opts || []).map(o => `<option value="${esc(o)}" ${String(v) === String(o) ? 'selected' : ''}>${esc(o)}</option>`).join('')}
              </select></label>`;
          }
          return `<label class="tv-mf">
            <span>${esc(label)}${req ? ' <i>*</i>' : ''}</span>
            <input type="${type}" data-mf="${k}" value="${esc(v)}"
                   placeholder="${esc(ph || '')}"></label>`;
        }).join('')}
      </div>
      <div class="tv-modal-f">
        <button class="tv-mini" data-close-modal="1">取消</button>
        <button class="tv-cta sm" id="btnSaveModal">保存</button>
      </div>
    </div>
  </div>`;
}

function collectModal() {
  const out = {};
  $$('[data-mf]').forEach(el => {
    if (el.type === 'checkbox') out[el.dataset.mf] = el.checked ? 1 : 0;
    else out[el.dataset.mf] = el.value;
  });
  return out;
}

/* ============================================================
   交互
   ============================================================ */
function bind() {
  // ---- 页签 ----
  $$('[data-tab]').forEach(b => b.onclick = async () => {
    const t = b.dataset.tab;
    if (t === S.tab) return;
    S.tab = t;
    render();
    const ld = LOADERS[t];
    if (ld) {
      try { await ld(); render(); }
      catch (e) { toast('加载失败：' + e.message, 'err'); }
    }
  });

  // ---- 规划页 ----
  const df = $('#dFrom'), dt = $('#dTo');
  if (df) df.onchange = () => { S.dateFrom = df.value; if (S.dateTo < S.dateFrom) S.dateTo = S.dateFrom; render(); };
  if (dt) dt.onchange = () => { S.dateTo = dt.value; render(); };
  const hs = $('#hStart'), he = $('#hEnd');
  if (hs) hs.onchange = () => { S.startHour = Number(hs.value) || 9; };
  if (he) he.onchange = () => { S.endHour = Number(he.value) || 21; };

  $$('[data-days]').forEach(b => b.onclick = () => {
    const d = Number(b.dataset.days);
    const base = S.dateFrom ? new Date(S.dateFrom) : new Date();
    S.dateTo = new Date(base.getTime() + d * 86400000).toISOString().slice(0, 10);
    render();
  });

  $$('[data-pid]').forEach(b => b.onclick = () => {
    const id = Number(b.dataset.pid);
    if (S.picked.includes(id)) S.picked = S.picked.filter(x => x !== id);
    else S.picked.push(id);
    render();
  });

  // ---- 第一步「问什么」 ----
  const ab = $('#tvAskBox');
  if (ab) ab.oninput = () => { S.ask = ab.value; };
  $$('[data-ask-tpl]').forEach(b => b.onclick = () => {
    const t = b.dataset.askTpl || '';
    S.ask = S.ask ? (S.ask.replace(/[。.!！?？]$/, '') + '；' + t) : t;
    const box = $('#tvAskBox');
    if (box) box.value = S.ask;
    box && box.focus();
  });

  // ---- 省/市/区县 级联下拉 ----
  $$('[data-geo-sel]').forEach(sel => {
    sel.onchange = async () => {
      const level = sel.dataset.geoSel;
      const val = sel.value || '';
      S.geoCascade.err = '';
      S.geoMsg = '';
      if (level === 'province') {
        S.province = val;
        S.city = '';          // ★ 换省 → 清空市
        S.county = '';        // ★ 换省 → 清空区
        S.geoCascade.cities = [];
        S.geoCascade.counties = [];
        if (val) await loadCities(val);
        S.weather = null;
        S.weatherCity = '';
      } else if (level === 'city') {
        S.city = val;
        S.county = '';        // ★ 换市 → 清空区
        S.geoCascade.counties = [];
        if (val) await loadCounties(val, S.province);
        S.weather = null;
        S.weatherCity = '';
      } else {
        S.county = val;
      }
      render();
    };
  });

  // ---- 检索来源折叠面板 ----
  const bsp = $('#btnSrcPanel');
  if (bsp) bsp.onclick = () => { S.srcPanelOpen = !S.srcPanelOpen; render(); };

  // ---- 手动输入兜底 ----
  const bgm = $('#btnGeoManual');
  if (bgm) bgm.onclick = () => {
    S.geoManual = !S.geoManual;
    if (S.geoManual && !S.geoManualText) {
      S.geoManualText = [S.province, S.city, S.county].filter(Boolean).join(' ');
    }
    render();
  };
  const bgma = $('#btnGeoManualApply');
  if (bgma) bgma.onclick = async () => {
    const txt = (($('#geoManualText') || {}).value || '').trim();
    if (!txt) return toast('先填一个地点', 'err');
    S.geoManualText = txt;
    // 用逗号 / 空格 / 斜杠切成三段，能切就填进三级
    const parts = txt.split(/[，,、\s\/|·]+/).filter(Boolean);
    if (parts.length >= 3) {
      S.province = parts[0]; S.city = parts[1]; S.county = parts[2];
    } else if (parts.length === 2) {
      S.province = parts[0]; S.city = parts[1]; S.county = '';
    } else if (parts.length === 1) {
      S.city = parts[0]; S.province = ''; S.county = '';
    }
    await normalizeGeo();
    S.geoMsg = '';
    render();
    toast('已按手动地点重新对齐', 'ok');
  };

  // ---- 省/市/县 三级地理输入（旧版联想，已被级联下拉取代，保留兼容） ----
  $$('[data-geo]').forEach(inp => {
    const level = inp.dataset.geo;
    let timer = null;
    inp.oninput = () => {
      S[level] = inp.value;
      clearTimeout(timer);
      const q = inp.value;
      timer = setTimeout(() => loadGeoSuggest(level, q), 280);
    };
    inp.onfocus = () => loadGeoSuggest(level, inp.value);
    inp.onblur = () => setTimeout(() => {
      S.geoSuggest.open = false;
      S.geoSuggest.items = [];
      const b = $('.tv-geo-sug');
      if (b) b.remove();
    }, 240);
    inp.onkeydown = (e) => {
      if (e.key === 'Enter') { e.preventDefault(); resolveGeo(); }
    };
  });
  $$('[data-geo-pick]').forEach(b => b.onclick = () => {
    const lv = b.dataset.geoLevel;
    S[lv] = b.dataset.geoPick;
    S.geoSuggest.open = false;
    S.geoSuggest.items = [];
    if (lv === 'province') { S.city = ''; S.county = ''; }
    if (lv === 'city') { S.county = ''; }
    S.weather = null;
    render();
  });
  // ★ 2026-12-04：「搜周边」+ 检索来源开关 + 小红书 Cookie
  const bgs = $('#btnGeoSearch');
  if (bgs) bgs.onclick = doSearchAround;
  const bxc = $('#btnXhsCookie');
  if (bxc) bxc.onclick = doXhsLogin;
  const bxl = $('#btnXhsLogout');
  if (bxl) bxl.onclick = doXhsLogout;
  const ckx = $('#ckUseXhs');
  if (ckx) ckx.onchange = () => { S.useXhs = ckx.checked; };
  const ckw = $('#ckUseWeb');
  if (ckw) ckw.onchange = () => { S.useWeb = ckw.checked; };

  $$('[data-act2]').forEach(b => b.onclick = () => {
    const k = b.dataset.act2;
    if (S.activities.includes(k)) S.activities = S.activities.filter(x => x !== k);
    else S.activities.push(k);
    render();
  });

  // ★ 2026-12-04：出行身份（本地人模式）—— 独立绑定，不碰其它逻辑
  $$('[data-tvlocal-mode]').forEach(b => b.onclick = () => {
    tvLocalSetMode(b.dataset.tvlocalMode);
  });

  const go = $('#btnGo');
  if (go) go.onclick = doReport;

  // ---- ★ 2026-12-04：流式的重试 / 停止 ----
  const rt = $('#tvRetryBtn');
  if (rt) rt.onclick = () => doReport();
  const sb = $('#tvStopBtn');
  if (sb) sb.onclick = () => {
    if (S.streamAbort) { try { S.streamAbort.abort(); } catch (e) { /* noop */ } }
  };

  // ---- ★ 2026-12-04：一键导出 ----
  $$('[data-tv-export]').forEach(b => b.onclick = () => tvDoExport(b.dataset.tvExport));

  const bw = $('#btnWeather');
  if (bw) bw.onclick = doWeather;

  // ★ 规划页自动拉一次天气 → 天气曲线才有数据（不用手点）
  //   同一城市只拉一次；失败就静默（页面顶部仍有手动按钮）
  if (S.tab === 'plan' && !S.weather && !S.weatherLoading && S.weatherCity !== S.city) {
    S.weatherLoading = true;
    S.weatherCity = S.city;
    doWeather().catch(() => { S.weatherLoading = false; });
  }

  // ---- 弹层 ----
  $$('[data-open]').forEach(b => b.onclick = () => {
    S.modal = { kind: b.dataset.open, data: {}, id: 0 };
    render();
  });
  $$('[data-edit]').forEach(b => b.onclick = () => {
    const kind = b.dataset.edit;
    let data = {};
    let id = 0;
    if (kind === 'companion') {
      id = Number(b.dataset.cid);
      data = S.companions.find(x => x.id === id) || {};
    } else if (kind === 'place') {
      id = Number(b.dataset.pid);
      data = S.places.find(x => x.id === id) || {};
    } else if (kind === 'vehicle') {
      id = Number(b.dataset.vid);
      data = S.vehicles.find(x => x.id === id) || {};
    } else if (kind === 'goal') {
      id = Number(b.dataset.gid);
      data = S.goals.find(x => x.id === id) || {};
    }
    S.modal = { kind, data, id };
    render();
  });
  $$('[data-close-modal]').forEach(b => b.onclick = () => { S.modal = null; render(); });
  const bsm = $('#btnSaveModal');
  if (bsm) bsm.onclick = saveModal;

  // ---- 同行人 ----
  $$('[data-del-companion]').forEach(b => b.onclick = () => delCompanion(b.dataset.delCompanion));
  $$('[data-def]').forEach(b => b.onclick = () => setDefault(b.dataset.def, b.dataset.on));

  // ---- 地点库 ----
  const bp = $('#btnPlaceSearch');
  if (bp) bp.onclick = async () => {
    S.placeKw = ($('#pk') || {}).value || '';
    S.placeProvince = ($('#pp') || {}).value || '';
    S.placeCity = ($('#pc') || {}).value || '';
    S.placeCounty = ($('#pcy') || {}).value || '';
    S.placeCat = ($('#pct') || {}).value || '';
    await LOADERS.places();
    render();
  };
  $$('[data-del-place]').forEach(b => b.onclick = () => delPlace(b.dataset.delPlace));
  const bc = $('#btnCollect');
  if (bc) bc.onclick = doCollect;

  // ---- 实时检索 ----
  const bl = $('#btnLive');
  if (bl) bl.onclick = doLiveSearch;
  const lq = $('#liveQ');
  if (lq) lq.onkeydown = (e) => { if (e.key === 'Enter') doLiveSearch(); };
  $$('[data-add-place]').forEach(b => b.onclick = () => addPlaceFromSearch(b));

  // ---- 收藏 ----
  $$('[data-wish-pid]').forEach(b => b.onclick = () => addWishlist(b));
  $$('[data-del-wish]').forEach(b => b.onclick = () => delWishlist(b.dataset.delWish));

  // ---- 车辆 / 目标 ----
  $$('[data-del-vehicle]').forEach(b => b.onclick = () => delVehicle(b.dataset.delVehicle));
  $$('[data-del-goal]').forEach(b => b.onclick = () => delGoal(b.dataset.delGoal));

  // ---- 方案 ----
  $$('[data-del-plan]').forEach(b => b.onclick = () => delPlan(b.dataset.delPlan));
  $$('[data-plan-detail]').forEach(b => b.onclick = () => showPlan(b.dataset.planDetail));
  $$('[data-plan-analyze]').forEach(b => b.onclick = () => analyzePlan(b.dataset.planAnalyze));
  $$('[data-plan-comment]').forEach(b => b.onclick = () => commentPlan(b.dataset.planComment));
  const bap = $('#btnAiPlan');
  if (bap) bap.onclick = doAiPlan;
  const brp = $('#btnRulePlan');
  if (brp) brp.onclick = doRulePlan;
  const ba2 = $('#btnAlt');
  if (ba2) ba2.onclick = doAlternatives;

  // ---- 问答 ----
  const ba = $('#btnAsk');
  if (ba) ba.onclick = doAsk;
  const aq = $('#askQ');
  if (aq) aq.onkeydown = (e) => { if (e.key === 'Enter') doAsk(); };
}

/* ============================================================
   ★ 2026-12-04：出行身份（本地人模式）—— 独立区块
   ------------------------------------------------------------
   ★ 全部用 tvLocal* 前缀，跟其它 agent 的并行改动**不重叠**：
      · DOM id      : tvLocalMode / tvLocalModeHint
      · data 属性   : data-tvlocal-mode
      · 函数名      : tvLocalRenderModePicker / tvLocalSetMode / tvLocalModeLabel
   ★ 动机（用户原话）：
      「选择顺德北滘 的时候，居然还推荐我住酒店，我家就在附近啊喂……」
   ============================================================ */

/** 三种出行身份（后端 traveler_mode 字段） */
const TV_LOCAL_MODES = [
  { key: 'local',   name: '当地人 / 家就在附近',
    desc: '不安排住宿，晚间照样安排活动' },
  { key: 'visitor', name: '外地来 / 需要过夜',
    desc: '按过夜安排，会推荐酒店' },
  { key: 'lodged',  name: '住朋友家 / 已订好',
    desc: '不安排酒店，住宿已自行解决' },
];

/** 取当前模式的展示名 */
function tvLocalModeLabel(key) {
  const m = TV_LOCAL_MODES.find(x => x.key === key);
  return m ? m.name : '外地来 / 需要过夜';
}

/** 渲染出行身份选择器（独立 DOM 区域，id=tvLocalMode） */
function tvLocalRenderModePicker() {
  const cur = S.travelerMode || 'visitor';
  const m = TV_LOCAL_MODES.find(x => x.key === cur) || TV_LOCAL_MODES[1];
  const hint = cur === 'local'
    ? '已按当地人模式编排，不安排住宿'
    : (cur === 'lodged'
      ? '住宿已自行解决，不安排酒店'
      : '按过夜安排，多天行程会推荐酒店');
  return `
  <div class="tv-local-mode" id="tvLocalMode">
    <div class="tv-local-mode-t">
      <span class="tv-local-mode-l">出行身份</span>
      <span class="tv-local-mode-h" id="tvLocalModeHint">${esc(hint)}</span>
    </div>
    <div class="tv-local-mode-opts">
      ${TV_LOCAL_MODES.map(x => `
        <button class="tv-local-mode-o ${cur === x.key ? 'on' : ''}"
                data-tvlocal-mode="${esc(x.key)}"
                title="${esc(x.desc)}">
          <span class="tv-local-mode-n">${esc(x.name)}</span>
          <span class="tv-local-mode-d">${esc(x.desc)}</span>
        </button>`).join('')}
    </div>
  </div>`;
}

/** 切换出行身份 */
function tvLocalSetMode(key) {
  const k = (key === 'local' || key === 'lodged' || key === 'visitor')
    ? key : 'visitor';
  if (S.travelerMode === k) return;
  S.travelerMode = k;
  render();
  const h = $('#tvLocalModeHint');
  if (h) {
    h.textContent = k === 'local'
      ? '已按当地人模式编排，不安排住宿'
      : (k === 'lodged'
        ? '住宿已自行解决，不安排酒店'
        : '按过夜安排，多天行程会推荐酒店');
  }
  toast(k === 'local'
    ? '已按当地人模式编排，不安排住宿'
    : (k === 'lodged'
      ? '住宿已自行解决，不安排酒店'
      : '按外地过夜模式安排'), 'ok');
}

/* ============================================================
   动作
   ============================================================ */
/* ============================================================
   ★ 2026-12-04：流式生成旅行报告
   ------------------------------------------------------------
   ★ 走 /api/v2/report/stream（SSE）：
     stage  → 进度条 + 当前阶段（用户能看见「现在在干什么」）
     delta  → 方案文本逐段出现（打字机）
     report → 最终结构化报告（渲染成图文卡片）
     done   → 收尾；error → 可重试
   ★ 失败能重试（#tvRetryBtn → doReport）。
   ============================================================ */
async function doReport() {
  if (!S.picked.length) return toast('至少选一个人', 'err');
  if (!S.activities.length) return toast('至少选一种娱乐方式', 'err');
  if (S.stream.active) return;            /* 已经在跑了，不重复触发 */

  S.busy = true;
  S.err = '';
  S.report = null;
  S.stream = { active: true, stage: '正在准备…', pct: 2, steps: [], text: '', err: '', done: false };
  render();

  const payload = {
    city: S.city, area: S.area,
    province: S.province, county: S.county,
    activities: S.activities,
    companion_ids: S.picked,
    date_from: S.dateFrom, date_to: S.dateTo,
    start_hour: S.startHour, end_hour: S.endHour,
    needs_hotel: S.dateFrom !== S.dateTo,
    // ★ 2026-12-04：出行身份 —— local 不安排住宿 / visitor 过夜 / lodged 已订
    traveler_mode: S.travelerMode || 'visitor',
    // ★ 2026-12-04：第一步「问什么」原文带给后端
    question: S.ask || '',
  };

  const ctrl = new AbortController();
  S.streamAbort = ctrl;

  try {
    const res = await fetch('/api/v2/report/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal: ctrl.signal,
    });
    if (!res.ok) {
      let m = 'HTTP ' + res.status;
      try { const j = await res.json(); if (j && j.detail) m = String(j.detail); } catch (e) { /* noop */ }
      throw new Error(m);
    }
    if (!res.body) throw new Error('浏览器不支持流式响应');

    const reader = res.body.getReader();
    const decoder = new TextDecoder('utf-8');
    let buf = '';

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf('\n')) >= 0) {
        const line = buf.slice(0, idx).replace(/\r$/, '');
        buf = buf.slice(idx + 1);
        if (!line || !line.startsWith('data:')) continue;
        const raw = line.slice(5).trim();
        if (!raw || raw === '[DONE]') continue;
        let ev;
        try { ev = JSON.parse(raw); } catch (e) { continue; }
        tvOnStreamEvent(ev);
      }
    }
    /* 流结束但没收到 done → 当作完成 */
    if (S.stream.active) {
      S.stream.active = false;
      S.stream.done = true;
      S.stream.pct = 100;
      S.busy = false;
      render();
    }
  } catch (e) {
    if (e && e.name === 'AbortError') {
      S.stream.active = false;
      S.busy = false;
      S.stream.err = '已停止';
      render();
      return;
    }
    S.stream.active = false;
    S.busy = false;
    S.stream.err = '生成失败：' + (e && e.message ? e.message : e);
    render();
  } finally {
    S.streamAbort = null;
  }
}

/** ★ 处理一个流式事件（stage / delta / report / done / error） */
function tvOnStreamEvent(ev) {
  const st = S.stream;
  const t = ev.type;
  if (t === 'stage') {
    const txt = String(ev.text || '');
    if (txt && st.stage && txt !== st.stage) st.steps.push(st.stage);
    st.stage = txt;
    st.pct = Number(ev.pct || st.pct);
    tvPaintProgress();
  } else if (t === 'delta') {
    st.text += String(ev.text || '');
    tvPaintStream();
  } else if (t === 'report') {
    S.report = ev.report || null;
    tvPaintReport();
  } else if (t === 'error') {
    st.active = false;
    st.err = String(ev.message || '生成失败');
    S.busy = false;
    render();
  } else if (t === 'done') {
    st.active = false;
    st.done = true;
    st.pct = 100;
    S.busy = false;
    render();
    toast(S.report ? '报告出来了' : '生成结束', 'ok');
    const el = document.querySelector('.tvr');
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
}

/** ★ 只更新进度条（不整页重绘 → 不打断滚动） */
function tvPaintProgress() {
  const st = S.stream;
  const stageEl = document.getElementById('tvPgStage');
  const pctEl = document.getElementById('tvPgPct');
  const fillEl = document.getElementById('tvPgFill');
  const stepsEl = document.getElementById('tvPgSteps');
  if (stageEl) stageEl.textContent = st.stage || '正在生成…';
  if (pctEl) pctEl.textContent = (st.active ? st.pct + '%' : (st.done ? '完成' : ''));
  if (fillEl) fillEl.style.width = Math.max(0, Math.min(100, st.pct)) + '%';
  if (stepsEl) {
    stepsEl.innerHTML = (st.steps || []).map(s =>
      `<li class="tv-pg-step done"><span class="tv-pg-dot"></span><span>${esc(s)}</span></li>`).join('')
      + (st.stage ? `<li class="tv-pg-step on"><span class="tv-pg-dot"></span><span>${esc(st.stage)}</span></li>` : '');
  }
}

/** ★ 只更新流式文本（打字机） */
function tvPaintStream() {
  const body = document.getElementById('tvStreamBody');
  if (!body) return;
  body.textContent = S.stream.text;
  const box = document.getElementById('tvStream');
  if (box) box.scrollTop = box.scrollHeight;
}

/** ★ 报告到了 → 插进右栏（不整页重绘，避免闪） */
function tvPaintReport() {
  const host = document.querySelector('.tv-split-r');
  if (!host || !S.report) return;
  const old = host.querySelector('.tvr');
  const html = renderReport(S.report);
  if (old) { old.outerHTML = html; } else {
    const empty = host.querySelector('.tv-empty');
    if (empty) empty.outerHTML = html;
    else host.insertAdjacentHTML('afterbegin', html);
  }
  mountCharts();
}

async function doWeather() {
  const box = $('#wbox');
  if (box) box.textContent = '查天气中…';
  try {
    S.weather = await api('/api/weather?city=' + encodeURIComponent(S.city) + '&days=4');
    S.weatherLoading = false;
    render();
  } catch (e) {
    S.weather = null;
    S.weatherLoading = false;
    S.weatherCity = '';   // 失败 → 允许下次再试
    render();
    toast('天气获取失败：' + e.message, 'err');
  }
}

async function saveModal() {
  const m = S.modal;
  if (!m) return;
  const body = collectModal();
  const path = { companion: '/api/companions', place: '/api/places',
                 vehicle: '/api/vehicles', goal: '/api/goals' }[m.kind];
  try {
    const r = await api(path, { method: 'POST', body });
    S.modal = null;
    const key = { companion: 'people', place: 'places', vehicle: 'vehicles', goal: 'goals' }[m.kind];
    await LOADERS[key]();
    render();
    toast('已保存', 'ok');
    void r;
  } catch (e) {
    toast('保存失败：' + e.message, 'err');
  }
}

async function delCompanion(cid) {
  if (!confirm('删除这个同行人？')) return;
  try {
    await api('/api/companions/' + cid, { method: 'DELETE' });
    S.picked = S.picked.filter(x => x !== Number(cid));
    await LOADERS.people();
    render();
    toast('已删除', 'ok');
  } catch (e) { toast('删除失败：' + e.message, 'err'); }
}

async function setDefault(cid, on) {
  try {
    await api('/api/companions/' + cid + '/default', { method: 'POST', body: { value: on === '1' } });
    await LOADERS.people();
    render();
    toast('已更新', 'ok');
  } catch (e) { toast('操作失败：' + e.message, 'err'); }
}

async function delPlace(pid) {
  if (!confirm('删除这个地点？')) return;
  try {
    await api('/api/places/' + pid, { method: 'DELETE' });
    await LOADERS.places();
    render();
    toast('已删除', 'ok');
  } catch (e) { toast('删除失败：' + e.message, 'err'); }
}

async function delVehicle(vid) {
  if (!confirm('删除这辆车？')) return;
  try {
    await api('/api/vehicles/' + vid, { method: 'DELETE' });
    await LOADERS.vehicles();
    render();
    toast('已删除', 'ok');
  } catch (e) { toast('删除失败：' + e.message, 'err'); }
}

async function delGoal(gid) {
  if (!confirm('删除这个目标？')) return;
  try {
    await api('/api/goals/' + gid, { method: 'DELETE' });
    await LOADERS.goals();
    render();
    toast('已删除', 'ok');
  } catch (e) { toast('删除失败：' + e.message, 'err'); }
}

async function delPlan(pid) {
  if (!confirm('删除这个方案？')) return;
  try {
    await api('/api/plans/' + pid, { method: 'DELETE' });
    await LOADERS.plans();
    render();
    toast('已删除', 'ok');
  } catch (e) { toast('删除失败：' + e.message, 'err'); }
}

async function addWishlist(btn) {
  const d = btn.dataset;
  const name = d.wishName || '';
  const cat = d.wishCat || '其他';
  if (!name) return toast('没有地点名', 'err');
  try {
    // 收藏必须挂在一个真实 place 上（wishlist.place_id → travel_places.id）
    // 报告里的检索结果没有落库 → 先落库再收藏。
    let pid = Number(d.wishPid) || 0;
    if (!pid) {
      const r = await api('/api/places', { method: 'POST', body: {
        name, category: cat, address: d.wishAddr || '',
        source: d.wishSrc || '', source_url: d.wishUrl || '',
      }});
      pid = r.id;
    }
    await api('/api/wishlist', { method: 'POST', body: { place_id: pid, status: 'want' } });
    toast('已收藏', 'ok');
  } catch (e) { toast('收藏失败：' + e.message, 'err'); }
}

async function delWishlist(wid) {
  try {
    await api('/api/wishlist/' + wid, { method: 'DELETE' });
    await LOADERS.wishlist();
    render();
    toast('已移除', 'ok');
  } catch (e) { toast('移除失败：' + e.message, 'err'); }
}

/* ---- 省/市/县 联想 ----
   ★ 关键：联想请求回来后**不能整页 render()** —— 那会把正在输入的
     input 重画掉，光标和已输入的值全丢（实测踩到）。
     所以只更新建议框的 DOM。 */
async function loadGeoSuggest(level, q) {
  S.geoSuggest.level = level;
  S.geoSuggest.q = q || '';
  S.geoSuggest.open = true;
  try {
    const r = await api('/api/geo/suggest?level=' + encodeURIComponent(level)
      + '&q=' + encodeURIComponent(q || '')
      + '&limit=12');
    S.geoSuggest.items = r.items || [];
  } catch (e) {
    S.geoSuggest.items = [];
  }
  renderGeoSuggestBox();
}

function renderGeoSuggestBox() {
  const sg = S.geoSuggest || {};
  const slot = $('.tv-geo-sug-slot');
  if (!slot) return;
  // 清掉旧的动态建议框
  const old = slot.querySelector('.tv-geo-sug');
  if (old) old.remove();
  if (!sg.items || !sg.items.length) return;
  const target = document.createElement('div');
  target.className = 'tv-geo-sug';
  slot.appendChild(target);
  target.innerHTML = sg.items.map(it => `
    <button class="tv-geo-si" data-geo-pick="${esc(it.value)}"
            data-geo-level="${esc(sg.level)}">
      <span>${esc(it.value)}</span>
      <em>${esc(it.label !== it.value ? it.label : it.source)}</em>
    </button>`).join('');
  $$('[data-geo-pick]').forEach(b => b.onclick = () => {
    const lv = b.dataset.geoLevel;
    S[lv] = b.dataset.geoPick;
    S.geoSuggest.open = false;
    S.geoSuggest.items = [];
    if (lv === 'province') { S.city = ''; S.county = ''; }
    if (lv === 'city') { S.county = ''; }
    S.weather = null;
    render();
  });
}

/* ---- 解析省/市/县 → 规范值 + 坐标 ---- */
async function resolveGeo() {
  S.geoMsg = '';
  try {
    const ps = new URLSearchParams();
    if (S.province) ps.set('province', S.province);
    if (S.city) ps.set('city', S.city);
    if (S.county) ps.set('county', S.county);
    const r = await api('/api/geo/resolve?' + ps.toString());
    if (r && r.ok) {
      S.province = r.province || S.province;
      S.city = r.city || S.city;
      S.county = r.county || S.county;
      S.geoMsg = '';
      toast('已定位：' + (r.label || ''), 'ok');
    } else {
      S.geoMsg = (r && r.message) || '没能定位这个地区';
    }
  } catch (e) {
    S.geoMsg = '定位失败：' + e.message;
  }
  S.geoSuggest.open = false;
  render();
}

/* ★ 2026-12-03：规划页三级地理旁的「🔍 搜周边」
   —— 不用跳去地点库，直接按当前省/市/县检索真实地点。 */
async function doSearchAround() {
  const area = [S.province, S.city, S.county].filter(Boolean).join(' ');
  if (!area) return toast('先填省/市/县', 'err');
  // ★ 关键词要用**POI 类目**（「景点」「美食」），不是行政区名 ——
  //   搜「锦江区」只会得到「锦江区邮编」这种垃圾。
  //   已选了玩法就按玩法搜；没选就按县名搜（并在提示里说明）。
  const acts = (S.meta && S.meta.activities) || [];
  const firstKey = (S.activities || [])[0] || '';
  const cat = (acts.find(a => a.key === firstKey) || {}).name || firstKey;
  const kw = cat || S.county || S.city || S.province;
  S.tab = 'places';
  S.liveQ = kw;
  render();
  await doLiveSearch(kw);
  toast(cat
    ? `已按「${area}」检索「${cat}」类真实地点`
    : `已按「${area}」检索周边真实地点（选个玩法能搜得更准）`, 'ok');
}

/* ★ 小红书 Cookie 配置 —— 配了就能直连小红书搜索页（笔记正文可读），
   不配则走搜索引擎收录的小红书笔记（只有标题）。 */
async function doXhsCookie() {
  const cur = S.xhsCookie || '';
  const v = prompt(
    '把小红书网页版的 Cookie 粘贴进来（浏览器 F12 → Network → 任一请求的 Cookie）。\n\n' +
    '· 留空 = 清除（退回「搜索引擎收录的小红书笔记」，只有标题可读）\n' +
    '· 填了 = 直连小红书搜索页，笔记正文可读\n\n' +
    'Cookie 等于你的登录态，只存在本机数据库里，别发给任何人。',
    cur ? '（已配置，留空则清除）' : '');
  if (v === null) return;
  const val = (v === '（已配置，留空则清除）' || !v.trim()) ? '' : v.trim();
  try {
    const r = await api('/api/settings/travel.xhs_cookie', {
      method: 'POST', body: { value: val },
    });
    S.xhsCookie = '';
    S.xhsCookieSet = !!(r && r.set);
    toast(val ? '已保存小红书 Cookie' : '已清除 Cookie', 'ok');
    render();
  } catch (e) {
    toast('保存失败：' + e.message, 'err');
  }
}

async function doLiveSearch(presetQ) {
  const inp = $('#liveQ');
  const q = (presetQ != null ? presetQ : (inp && inp.value || '')).trim();
  // ★ 没关键词时，用当前选中的「县/市」当地点当关键词
  //   （点了「搜周边」但没写关键词 → 搜该县周边的所有东西）
  const kw = q || S.county || S.city || S.province;
  if (!kw) return toast('先选省/市/县，或直接输入要搜的关键词', 'err');
  S.liveQ = q;
  S.liveBusy = true;
  S.liveErr = '';
  try {
    render();
    const ps = new URLSearchParams();
    ps.set('q', kw);
    if (S.province) ps.set('province', S.province);
    if (S.city) ps.set('city', S.city);
    if (S.county) ps.set('county', S.county);
    ps.set('limit', '20');
    if (S.useXhs !== false) ps.set('use_xhs', 'true');
    if (S.useWeb !== false) ps.set('use_web', 'true');
    const r = await api('/api/search?' + ps.toString());
    S.liveResults = r.items || [];
    S.liveSource = r.source || '';
    S.liveSources = r.sources || [];
    S.liveMessages = r.messages || [];
    if (!S.liveResults.length) {
      S.liveErr = '没搜到 —— 换个词试试，或用上面的筛选看本地库';
    }
  } catch (e) {
    S.liveResults = [];
    S.liveErr = '检索失败：' + (e && e.message ? e.message : String(e));
    console.error('live search failed:', e);
  }
  S.liveBusy = false;
  try { render(); } catch (e2) { console.error('render failed:', e2); }
}

async function addPlaceFromSearch(btn) {
  const d = btn.dataset;
  try {
    await api('/api/places', { method: 'POST', body: {
      name: d.addName || '', category: d.addCat || '其他',
      address: d.addAddr || '',
      source: d.addSrc || '', source_url: d.addUrl || '',
      lat: Number(d.addLat) || 0, lng: Number(d.addLng) || 0,
      avg_cost: Number(d.addCost) || 0, score: Number(d.addScore) || 0,
      open_from: d.addOpen || '', open_to: d.addClose || '',
      phone: d.addPhone || '',
      province: d.addProv || S.province || '',
      city: d.addCity || S.city || '',
      county: d.addCounty || S.county || '',
    }});
    await LOADERS.places();
    render();
    toast('已存入地点库', 'ok');
  } catch (e) { toast('存入失败：' + e.message, 'err'); }
}

async function doCollect() {
  const btn = $('#btnCollect');
  if (btn) { btn.disabled = true; btn.textContent = '采集中…'; }
  try {
    const r = await api('/api/collect', { method: 'POST', body: {
      city: S.city || '', province: S.province || '', county: S.county || '',
    } });
    await LOADERS.places();
    render();
    const n = (r && (r.saved || r.count)) || 0;
    toast('采集完成，新增 ' + n + ' 条', 'ok');
  } catch (e) {
    render();
    toast('采集失败：' + e.message, 'err');
  }
}

async function showPlan(pid) {
  try {
    const p = await api('/api/plans/' + pid);
    // ★ 存起来 → 「方案」页签的饼图/雷达用它
    S.curPlan = p;
    const t = p.goal_name || p.name || ('方案 #' + pid);
    const items = (p.timeline || []).map(it =>
      `<li>${esc(it.time || '')} ${esc(it.title || '')}${
        it.address ? ' · ' + esc(it.address) : ''}</li>`).join('');
    const box = $('#aiplan-box');
    if (box) {
      box.innerHTML = `<div class="tv-planview">
        <h3 class="tv-sub-t">${esc(t)}</h3>
        ${p.ai_comment ? `<p class="tv-planview-ai">${esc(p.ai_comment)}</p>` : ''}
        ${items ? `<ul class="tvr-list">${items}</ul>` : '<div class="tv-empty-s">这个方案没有时间线明细。</div>'}
      </div>`;
      box.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  } catch (e) { toast('读取失败：' + e.message, 'err'); }
}

async function analyzePlan(pid) {
  const box = $('#aiplan-box');
  if (box) box.innerHTML = '<div class="tv-loading"><div class="tv-ld-dots"><i></i><i></i><i></i></div><span>AI 正在深度分析这个方案…</span></div>';
  try {
    const r = await api('/api/ai/analyze', { method: 'POST', body: { plan_id: Number(pid) } });
    if (box) {
      box.innerHTML = `<div class="tv-planview">
        <h3 class="tv-sub-t">深度分析</h3>
        <p class="tv-planview-ai">${escE(r.text || r.analysis || '')}</p>
        ${(r.places_detail || []).length ? `
        <ul class="tvr-list">
          ${r.places_detail.map(d => `<li>${esc(d['时间线上的名称'] || '')} → ${
            d['实际名称'] || '未匹配到'}${d['地址'] ? ' · ' + esc(d['地址']) : ''}${
            d['电话'] ? ' · ' + esc(d['电话']) : ''}${
            d['评分'] ? ' · 评分 ' + esc(d['评分']) : ''}${
            d['人均'] ? ' · 人均 ' + esc(d['人均']) : ''}${
            d['来源'] ? ` <span class="tv-tag soft">${esc(d['来源'])}</span>` : ''}</li>`).join('')}
        </ul>` : ''}
      </div>`;
    }
    toast('分析完成', 'ok');
  } catch (e) {
    if (box) box.innerHTML = `<div class="tv-err">分析失败：${escE(e.message)}</div>`;
  }
}

async function doAiPlan() {
  const box = $('#aiplan-box');
  const gid = Number((($('#planGoal') || {}).value) || 0);
  const cids = planCompIds();
  if (!cids.length) return toast('先选同行人', 'err');
  if (!gid) return toast('先选一个目标', 'err');
  if (box) box.innerHTML = '<div class="tv-loading"><div class="tv-ld-dots"><i></i><i></i><i></i></div><span>AI 正在出完整方案…</span></div>';
  try {
    const r = await api('/api/ai/plan', { method: 'POST', body: {
      goal_id: gid,
      companion_ids: cids,
      date_from: S.dateFrom,
      city: S.city,
      days: Number(S.goals.find(g => g.id === gid)?.days || 1),
    }});
    if (box) {
      const days = (r.days || []).map(d => `
        <div class="tv-aiplan-day">
          <div class="tv-day-t">${esc(d.date || '')} ${esc(d.weekday || '')} · ${esc(d.theme || '')}</div>
          <ul class="tvr-list">
            ${(d.timeline || []).map(it => `<li>${esc(it.time || '')} ${esc(it.place || it.title || '')}${
              it.why ? ' — ' + escE(it.why) : ''}</li>`).join('')}
          </ul>
        </div>`).join('');
      box.innerHTML = `<div class="tv-planview">
        <h3 class="tv-sub-t">${esc(r.title || 'AI 完整方案')}</h3>
        ${r.headline ? `<p class="tv-planview-ai">${esc(r.headline)}</p>` : ''}
        ${r.ai_used === false ? `<div class="tv-fallback"><b>这份方案不是 AI 写的</b><span>${escE(r.fallback_reason || '模型没返回可用结果')}</span></div>` : ''}
        ${days || '<div class="tv-empty-s">模型没返回逐日安排。</div>'}
        <div class="tv-ri-s">检索到 ${r.places_count || 0} 个真实地点</div>
      </div>`;
    }
    toast('方案已生成', 'ok');
  } catch (e) {
    if (box) box.innerHTML = `<div class="tv-err">生成失败：${escE(e.message)}</div>`;
  }
}

function planCompIds() {
  const sel = $('#planComps');
  if (sel) return Array.from(sel.selectedOptions).map(o => Number(o.value)).filter(Boolean);
  return S.picked.slice();
}

/* ★ 规则引擎方案（/api/plan）—— 不调模型，纯规则 + 真实地点库，
   快、可复算，能存进历史方案表。 */
async function doRulePlan() {
  const box = $('#aiplan-box');
  const gid = Number((($('#planGoal') || {}).value) || 0);
  const cids = planCompIds();
  if (!cids.length) return toast('先选同行人', 'err');
  if (!gid) return toast('先选一个目标', 'err');
  if (box) box.innerHTML = '<div class="tv-loading"><div class="tv-ld-dots"><i></i><i></i><i></i></div><span>规则引擎正在排时间线…</span></div>';
  try {
    const r = await api('/api/plan', { method: 'POST', body: {
      companions: cids, goal_id: gid,
      date_from: S.dateFrom, city: S.city, save: true,
    }});
    const tl = (r.timeline || []);
    const html = `<div class="tv-planview">
        <h3 class="tv-sub-t">${esc(r.title || '规则方案')}</h3>
        ${r.summary ? `<p class="tv-planview-ai">${escE(r.summary)}</p>` : ''}
        <ul class="tvr-list">
          ${tl.map(it => `<li>${esc(it.time || '')} ${esc(it.title || it.place || '')}${
            it.address ? ' · ' + esc(it.address) : ''}${
            it.why ? ' — ' + escE(it.why) : ''}</li>`).join('')}
        </ul>
        ${(r.warnings || []).length ? `<div class="tv-ri-s">提醒：${r.warnings.map(esc).join('；')}</div>` : ''}
        <div class="tv-ri-s">已保存到历史方案</div>
      </div>`;
    await LOADERS.plans();
    renderKeep('aiplan-box', html);
    toast('规则方案已生成并保存', 'ok');
  } catch (e) {
    if (box) box.innerHTML = `<div class="tv-err">生成失败：${escE(e.message)}</div>`;
  }
}

/* AI 点评（/api/ai/comment）—— 给已保存的方案写一段点评 */
async function commentPlan(pid) {
  const box = $('#aiplan-box');
  if (box) box.innerHTML = '<div class="tv-loading"><div class="tv-ld-dots"><i></i><i></i><i></i></div><span>AI 正在点评这个方案…</span></div>';
  try {
    const detail = await api('/api/plans/' + pid);
    const cids = planCompIds();
    const r = await api('/api/ai/comment', { method: 'POST', body: {
      companions: cids,
      goal_id: Number(detail.goal_id || 0),
      date_from: detail.date_from || S.dateFrom,
      plan_id: Number(pid),
    }});
    if (box) {
      box.innerHTML = `<div class="tv-planview">
        <h3 class="tv-sub-t">AI 点评</h3>
        <p class="tv-planview-ai">${escE(r.text || '')}</p>
      </div>`;
    }
    await LOADERS.plans();
    toast('点评已保存', 'ok');
  } catch (e) {
    if (box) box.innerHTML = `<div class="tv-err">点评失败：${escE(e.message)}</div>`;
  }
}

/* AI 备选地点（/api/ai/alternatives）—— 换一批可以去的点 */
async function doAlternatives() {
  const box = $('#alt-box');
  const gid = Number((($('#planGoal') || {}).value) || 0);
  if (!gid) return toast('先选一个目标', 'err');
  if (box) box.innerHTML = '<div class="tv-loading"><div class="tv-ld-dots"><i></i><i></i><i></i></div><span>AI 正在挑备选地点…</span></div>';
  try {
    const r = await api('/api/ai/alternatives', { method: 'POST', body: {
      companions: planCompIds(),
      goal_id: gid,
      exclude: [],
    }});
    const places = r.places || [];
    if (box) {
      box.innerHTML = `<div class="tv-planview">
        <h3 class="tv-sub-t">备选地点（${places.length}）</h3>
        ${r.text ? `<p class="tv-planview-ai">${escE(r.text)}</p>` : ''}
        <ul class="tvr-list">
          ${places.map(p => `<li>${esc(p.name || '')}${
            p.category ? ' · ' + esc(p.category) : ''}${
            p.avg_cost ? ' · 人均 ' + esc(money(p.avg_cost)) : ''}${
            p.address ? ' · ' + esc(p.address) : ''}${
            p.source ? ` <span class="tv-tag soft">${esc(p.source)}</span>` : ''}</li>`).join('')}
        </ul>
      </div>`;
    }
  } catch (e) {
    if (box) box.innerHTML = `<div class="tv-err">生成失败：${escE(e.message)}</div>`;
  }
}

async function doAsk() {
  const inp = $('#askQ');
  const q = (inp && inp.value || '').trim();
  if (!q) return;
  S.askLog.push({ role: 'user', text: q });
  S.askBusy = true;
  render();
  const log = $('#askLog');
  try {
    // 流式：SSE
    const r = await fetch('/api/ai/ask/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question: q }),
    });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const reader = r.body.getReader();
    const dec = new TextDecoder();
    let buf = '', full = '';
    S.askLog.push({ role: 'ai', text: '' });
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      const lines = buf.split('\n');
      buf = lines.pop();
      for (const line of lines) {
        const t = line.trim();
        if (!t.startsWith('data:')) continue;
        const payload = t.slice(5).trim();
        if (!payload || payload === '[DONE]') continue;
        let obj;
        try { obj = JSON.parse(payload); } catch (e) { continue; }
        if (obj.type === 'delta') {
          full += obj.text || '';
          const last = S.askLog[S.askLog.length - 1];
          if (last && last.role === 'ai') last.text = full;
          const el = $('#askLog');
          if (el) el.scrollTop = el.scrollHeight;
        } else if (obj.type === 'error') {
          throw new Error(obj.message || 'AI 出错');
        }
      }
    }
    if (!full) throw new Error('AI 没返回内容');
  } catch (e) {
    // ★ 流式失败 → 退回非流式 /api/ai/ask（一次性拿答案）
    try {
      const r = await api('/api/ai/ask', { method: 'POST', body: { question: q } });
      const ans = r.answer || r.text || '';
      if (ans) {
        S.askLog.pop();
        S.askLog.push({ role: 'ai', text: ans });
      } else {
        throw new Error('AI 没返回内容');
      }
    } catch (e2) {
      S.askLog.push({ role: 'ai', text: '（出错了：' + (e2.message || e.message) + '）' });
    }
  }
  S.askBusy = false;
  render();
}

/* ============================================================
   启动
   ============================================================ */
boot().catch((e) => {
  $('#content').innerHTML = `<div class="tv-empty"><div class="tv-empty-i">${iconSvg('warning', 40, '')}</div>
    <div class="tv-empty-t">加载失败：${escE(e.message)}</div></div>`;
});


/* ============================================================
   ★ 小红书扫码登录（2026-12-04）
   ------------------------------------------------------------
   用户原话：「可否直接弹出登录二维码，我扫码后程序自动保存」

   流程：
     点「小红书登录」→ POST /api/xhs/login/start（后端开浏览器抓二维码）
     → 弹窗显示二维码 → 每 2 秒轮询 /api/xhs/login/status
     → 登录成功后前端把 Cookie POST 给 /api/xhs/login/save（后端落库）
     → 立刻把内存里的 Cookie 清掉（前端不留凭证）

   ★ 安全：Cookie 只在「后端确认已登录」时才出现一次，
     存进后端后前端立刻丢弃，绝不写进 DOM / 日志。
   ============================================================ */
const XLS = {
  open: false,          // 弹窗是否打开
  sid: '',              // 后端会话 id
  qr: '',               // 二维码 data URL
  busy: false,          // 正在启动 / 轮询
  msg: '',              // 状态文案
  err: '',              // 错误文案
  timer: null,          // 轮询定时器
  done: false,          // 是否已完成（成功或失败）
};

/** 登录弹窗 */
function renderXhsLoginModal() {
  const st = XLS.done
    ? ''
    : '<div class="xhs-login-scan"><div class="xhs-login-ico">' + iconSvg('phone', 26, '') + '</div>' +
      '<div class="xhs-login-tip">请用<b>小红书 App</b> 扫描二维码</div>' +
      '<div class="xhs-login-sub">扫完会自动保存，不用手动复制 Cookie</div></div>';
  return `
  <div class="tv-modal-mask xhs-login-mask" id="xhsLoginMask">
    <div class="tv-modal xhs-login-modal" onclick="event.stopPropagation()">
      <div class="tv-modal-h">
        <h3 class="tv-modal-t">${iconSvg('key', 15, '')} 小红书登录</h3>
        <button class="tv-modal-x" id="xhsLoginClose" data-icon="x" data-icon-size="14" title="关闭" aria-label="关闭"></button>
      </div>
      <div class="tv-modal-b xhs-login-b">
        ${XLS.err ? `<div class="tv-err">${esc(XLS.err)}</div>` : ''}
        ${XLS.qr
          ? `<div class="xhs-login-qr"><img src="${XLS.qr}" alt="小红书登录二维码"></div>`
          : (XLS.err ? '' : '<div class="xhs-login-loading"><span class="tv-ld-dots"><i></i><i></i><i></i></span><span>正在打开小红书登录页…</span></div>')}
        ${st}
        ${XLS.msg ? `<div class="xhs-login-msg">${esc(XLS.msg)}</div>` : ''}
      </div>
      <div class="tv-modal-f">
        ${XLS.sid ? '<button class="tv-mini" id="xhsLoginCancel">取消</button>' : ''}
      </div>
    </div>
  </div>`;
}

/** 弹窗里的事件绑定（render 之后调） */
function bindXhsLogin() {
  const close = document.getElementById('xhsLoginClose');
  if (close) close.onclick = () => closeXhsLogin();
  const cancel = document.getElementById('xhsLoginCancel');
  if (cancel) cancel.onclick = () => closeXhsLogin(true);
}

/** 关闭弹窗（并停掉轮询） */
function closeXhsLogin(cancelServer) {
  if (XLS.timer) { clearInterval(XLS.timer); XLS.timer = null; }
  const sid = XLS.sid;
  XLS.open = false;
  XLS.sid = '';
  XLS.qr = '';
  XLS.msg = '';
  XLS.err = '';
  XLS.done = false;
  XLS.busy = false;
  if (cancelServer && sid) {
    api('/api/xhs/login/cancel', { method: 'POST', body: { session_id: sid } })
      .catch(() => {});
  }
  render();
}

/** 开始扫码登录 */
async function doXhsLogin() {
  if (XLS.open) return;
  XLS.open = true;
  XLS.busy = true;
  XLS.err = '';
  XLS.msg = '';
  XLS.qr = '';
  XLS.done = false;
  XLS.sid = '';
  render();
  try {
    const r = await api('/api/xhs/login/start', { method: 'POST' });
    if (!r || !r.qr) throw new Error('后端没返回二维码');
    XLS.qr = r.qr;
    XLS.sid = r.session_id || '';
    XLS.busy = false;
    render();
    pollXhsLogin();
  } catch (e) {
    XLS.busy = false;
    XLS.done = true;
    XLS.err = '打不开小红书登录页：' + (e.message || e);
    render();
  }
}

/** 每 2 秒轮询登录状态 */
function pollXhsLogin() {
  if (XLS.timer) clearInterval(XLS.timer);
  XLS.timer = setInterval(async () => {
    if (!XLS.open || !XLS.sid) {
      if (XLS.timer) { clearInterval(XLS.timer); XLS.timer = null; }
      return;
    }
    try {
      const r = await api('/api/xhs/login/status', {
        method: 'POST', body: { session_id: XLS.sid },
      });
      if (r && r.logged_in) {
        await saveXhsLogin(r.cookie || '');
        return;
      }
      if (r && r.expired) {
        stopXhsPoll();
        XLS.done = true;
        XLS.err = '登录超时了（5 分钟没扫），请重新点一次「小红书登录」。';
        render();
      }
    } catch (e) {
      stopXhsPoll();
      XLS.done = true;
      XLS.err = '检查登录状态失败：' + (e.message || e);
      render();
    }
  }, 2000);
}

function stopXhsPoll() {
  if (XLS.timer) { clearInterval(XLS.timer); XLS.timer = null; }
}

/** 保存 cookie 到后端（后端落库），然后清掉本地副本 */
async function saveXhsLogin(cookie) {
  stopXhsPoll();
  if (!cookie) {
    XLS.done = true;
    XLS.err = '后端没拿到 Cookie，请重试。';
    render();
    return;
  }
  try {
    await api('/api/xhs/login/save', { method: 'POST', body: { cookie: cookie } });
    // ★ 立刻丢弃本地副本 —— 前端不留凭证
    cookie = '';
    S.xhsCookie = '';
    S.xhsCookieSet = true;
    XLS.qr = '';
    XLS.sid = '';
    XLS.done = true;
    XLS.msg = '扫码成功，Cookie 已保存到本机数据库';
    render();
    toast('小红书已登录 · 可直连小红书搜索', 'ok');
    setTimeout(() => {
      if (XLS.open) { XLS.open = false; XLS.msg = ''; XLS.done = false; render(); }
    }, 1400);
  } catch (e) {
    XLS.done = true;
    XLS.err = '保存 Cookie 失败：' + (e.message || e);
    render();
  }
}


/** 退出小红书登录（清除本机存的 Cookie） */
async function doXhsLogout() {
  if (!confirm('退出小红书登录？\n\n会清掉本机存的登录 Cookie，之后小红书检索退回「搜索引擎收录的笔记」。')) return;
  try {
    await api('/api/xhs/login/save', { method: 'POST', body: { clear: true } });
    S.xhsCookie = '';
    S.xhsCookieSet = false;
    render();
    toast('已退出小红书登录', 'ok');
  } catch (e) {
    toast('退出失败：' + e.message, 'err');
  }
}
