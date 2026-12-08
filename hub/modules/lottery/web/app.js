/* ============================================================
   彩票预判 · 前端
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
  view: 'predict',
  games: [],
  game: 'ssq',
  method: 'comprehensive',
  groups: 8,
  result: null,
  stats: null,
  draws: [],
  drawQuery: { limit: 2000, number: 0, from: '', to: '' },
  // ★★ 已渲染多少条（★ 首屏 200，★ 点「加载更多」每次 +200）
  //   ★ 这是「一次查 2000 期不崩」的关键
  drawShown: 200,
  statsWindow: 2000,
  coverage: null,
  wf: null,
  mystic: null,
  log: [],
  birth: '',
  loading: false,
};

function esc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

/* ★ 行内 markdown → HTML（先转义再替换标签，XSS 安全）。
   后端有些文案带 **加粗**（如 CONFIDENCE_NOTE / honesty_note），
   之前直接 esc() 输出 → 页面上就出现字面量「**不是中奖概率**」。
   只支持 **加粗** 和 `代码`，不做段落级渲染（这些字段都是短句）。 */
function escMd(s) {
  return esc(s)
    .replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>')
    .replace(/`([^`]+)`/g, '<code>$1</code>');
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

function toast(msg, kind) {
  const w = $('#toasts');
  if (!w) return;
  const d = document.createElement('div');
  d.className = 'toast' + (kind ? ' ' + kind : '');
  d.textContent = msg;
  w.appendChild(d);
  setTimeout(() => d.remove(), 3600);
}

// ================================================================
// 区配色：不同玩法的区给不同颜色，让「红球/蓝球/前区/后区」一眼可辨
// ================================================================
function zoneClass(zone, label) {
  const z = String(zone || '').toLowerCase();
  if (z === 'red') return 'red';
  if (z === 'blue') return 'blue';
  if (z === 'front') return 'red';
  if (z === 'back') return 'blue';
  if (z === 'digit') return 'gold';
  return 'teal';
}

function fmtNum(n, pad) {
  const s = String(n);
  return pad === 2 ? s.padStart(2, '0') : s;
}

function fmtMoney(v) {
  const n = Number(v || 0);
  if (!n) return '—';
  if (n >= 1e8) return (n / 1e8).toFixed(2) + ' 亿';
  if (n >= 1e4) return (n / 1e4).toFixed(1) + ' 万';
  return n.toFixed(0);
}

function srcLabel(src) {
  return { live: '实时抓取', seed: '离线快照', mixed: '混合来源', none: '无数据' }[src] || src;
}

function srcTag(src) {
  const c = src === 'live' ? 'green' : src === 'seed' ? 'orange' : src === 'mixed' ? 'blue' : '';
  return `<span class="tag ${c}">${esc(srcLabel(src))}</span>`;
}

// ================================================================
// 视图路由
// ================================================================
const VIEWS = {
  predict: { title: '号码排序参考', sub: '福彩 · 体彩 · 近 2000 期真实数据 · 概率参考，非预测', render: renderPredict },
  stats:   { title: '统计总览', sub: '频次 · 冷热 · 遗漏 · 分布均匀度', render: renderStats },
  draws:   { title: '开奖记录', sub: '官方接口真实数据 · 可检索', render: renderDraws },
  review:  { title: '开票复盘 · 算法建议', sub: '上次测算 vs 实际开奖 · 建议需同意才入库', render: renderReview },
  mystic:  { title: '玄学参考', sub: '五行 · 卦象 · 河图数（趣味层）', render: renderMystic },
  log:     { title: '数据溯源', sub: '抓取日志 · 数据来源可追溯', render: renderLog },
  coverage:{ title: '期数覆盖 · 样本外回测', sub: '各玩法真实期数 vs 历史上限 · 80/20 回测结论', render: renderCoverage },
};

function setView(v) {
  S.view = v;
  $$('.nav-i').forEach(b => b.classList.toggle('on', b.dataset.view === v));
  const meta = VIEWS[v] || VIEWS.predict;
  $('#topTitle').textContent = meta.title;
  $('#topSub').textContent = meta.sub;
  loadView();
}

async function loadView() {
  const c = $('#content');
  const meta = VIEWS[S.view] || VIEWS.predict;
  c.innerHTML = `<div class="loading"><div class="spin"></div><br>${esc(meta.title)}加载中…</div>`;
  try {
    await meta.render(c);
  } catch (e) {
    c.innerHTML = `<div class="empty"><div class="empty-emoji">${iconSvg('warning', 30, '')}</div>加载失败：${escE(e.message)}</div>`;
  }
}

// ================================================================
// 预测视图
// ================================================================
async function renderPredict(c) {
  const g = S.games.find(x => x.code === S.game) || S.games[0];
  if (!g) { c.innerHTML = '<div class="empty">没有可用玩法</div>'; return; }

  const zones = g.zones || [];
  const zoneOpts = zones.map(z =>
    `<option value="${z.key}">${esc(z.label)}</option>`).join('');

  c.innerHTML = `
    <div class="card">
      <div class="section" style="margin-top:0">
        <div class="section-title">排序参数</div>
        <div class="section-desc">长周期 = 概率趋同的回归压力；短周期 = 频率趋势。<b>这些只影响「号码怎么排」，不影响中奖概率。</b></div>
      </div>
      <div class="ctrl-grid">
        <div class="ctrl">
          <label>玩法</label>
          <select class="select" id="pGame">
            ${S.games.map(x => `<option value="${x.code}" ${x.code === S.game ? 'selected' : ''}>${esc(x.name)} · ${esc(x.org)}</option>`).join('')}
          </select>
        </div>
        <div class="ctrl">
          <label>长周期窗口（期）</label>
          <input class="input" type="number" id="pLong" value="2000" min="30" max="8000">
          <div class="ctrl-hint">全期频次 → z-score 回归压力</div>
        </div>
        <div class="ctrl">
          <label>短周期窗口（期）</label>
          <input class="input" type="number" id="pShort" value="30" min="5" max="200">
          <div class="ctrl-hint">滑动趋势 · 连出 · 间隔 · EWM</div>
        </div>
        <div class="ctrl">
          <label>长周期权重</label>
          <input class="input" type="number" id="pWl" value="0.55" step="0.05" min="0" max="1">
        </div>
        <div class="ctrl">
          <label>短周期权重</label>
          <input class="input" type="number" id="pWs" value="0.45" step="0.05" min="0" max="1">
        </div>
        <div class="ctrl">
          <label>生日（选填，玄学关联）</label>
          <input class="input" type="date" id="pBirth" value="${esc(S.birth)}">
          <div class="ctrl-hint">走玄学模块的八字日主</div>
        </div>
      </div>
      <div class="section" style="margin:16px 0 8px">
        <div class="section-title">排序方法</div>
      </div>
      <div class="method-row" id="pMethods">
        ${[['comprehensive', '长短综合'], ['long', '长周期回归'],
           ['short', '短周期趋势'], ['mystic', '玄学增强'],
           ['entropy', '熵与集中度'], ['markov', '转移概率'],
           ['gap', '遗漏长度'], ['consensus', '多算法共识']]
          .map(m => `<button class="method-chip ${S.method === m[0] ? 'on' : ''}" data-m="${m[0]}">${m[1]}</button>`).join('')}
      </div>
      <div class="ctrl-row" style="margin-top:10px">
        <label>推算注数</label>
        <select class="select sm" id="pGroups">
          ${[5,6,7,8,9,10].map(n => `<option value="${n}" ${S.groups === n ? 'selected' : ''}>${n} 注</option>`).join('')}
        </select>
        <div class="ctrl-hint">每注号码分层错开，避免雷同；蓝球分散覆盖不同组合（<b>不改变中奖概率</b>）</div>
      </div>
      <div class="flex gap9 mt12 wrap">
        <button class="btn primary" id="btnPredict">${iconSvg('chartbar', 14, '')} 生成排序参考</button>
        <button class="btn" id="btnFetch">⟳ 从官方接口更新数据</button>
        <span class="muted fs11" style="align-self:center">
          ${srcTag(S.stats ? S.stats.data_source : '')}
          ${g.draw_count ? g.draw_count + ' 期已入库' : ''}
        </span>
      </div>
    </div>
    <div id="pResult"></div>
  `;

  $('#pGame').onchange = (e) => { S.game = e.target.value; syncGameSel(); loadView(); };
  $$('#pMethods .method-chip').forEach(b => b.onclick = () => {
    S.method = b.dataset.m;
    $$('#pMethods .method-chip').forEach(x => x.classList.toggle('on', x === b));
  });
  $('#btnPredict').onclick = doPredict;
  $('#btnFetch').onclick = doFetch;

  if (S.result) paintResult($('#pResult'), S.result);
}

async function doPredict() {
  const btn = $('#btnPredict');
  if (btn) { btn.disabled = true; btn.textContent = '计算中…'; }
  const body = {
    game: S.game,
    method: S.method,
    long_window: Number($('#pLong').value) || 2000,
    short_window: Number($('#pShort').value) || 30,
    w_long: Number($('#pWl').value),
    w_short: Number($('#pWs').value),
    birth: $('#pBirth').value || '',
  };
  try {
    /* ★ 流式预测：号码先出来（确定性），AI 解读逐段流出来 */
    body.use_ai = true;
    const box = $('#pResult');
    box.innerHTML = `<div class="card"><div class="ai-text" id="streamText"></div>
      <div class="v5ai-bar" id="streamBar"></div></div>`;
    let textEl = $('#streamText');
    let barEl = $('#streamBar');
    const think = V5AI.thinking('正在统计并解读…');
    textEl.appendChild(think);

    let handle = null;
    let acc = '';
    let result = null;
    const stop = V5AI.stopButton(() => { if (handle) handle.abort(); });
    barEl.appendChild(stop);

    handle = await V5AI.stream(document.body, {
      url: '/api/lottery/predict/stream',
      payload: body,
      onEvent: (evt) => {
        if (evt.type !== 'result') return;
        const r = evt.result;
        result = r;
        S.result = r;
        paintResult($('#pResult'), r);
        // 解读区插到结果卡片下面
        const card = document.createElement('div');
        card.className = 'card mt12';
        card.innerHTML = `<div class="section" style="margin-top:0">
            <div class="section-title">AI 解读</div></div>
          <div class="ai-text" id="streamText"></div>
          <div class="v5ai-bar" id="streamBar"></div>`;
        $('#pResult').appendChild(card);
        // 元素换了 → 重新拿引用
        textEl = $('#streamText');
        barEl = $('#streamBar');
        if (textEl) textEl.appendChild(think);
        if (barEl) barEl.appendChild(stop);
      },
      onChunk: (piece, all) => {
        if (think.parentNode) think.remove();
        acc = all;
        V5AI.render(textEl, all, { markdown: md2html });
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
    S.result = result || S.result;
    toast('排序参考已生成', 'ok');
  } catch (e) {
    toast('生成失败：' + e.message, 'err');
  } finally {
    if (btn) { btn.disabled = false; btn.innerHTML = iconSvg('chartbar', 14) + ' 生成排序参考'; }
  }
}

async function doFetch() {
  const btn = $('#btnFetch');
  if (btn) { btn.disabled = true; btn.textContent = '抓取中…'; }
  try {
    const r = await api('/api/lottery/fetch', {
      method: 'POST', body: { game: S.game, count: 210, groups_count: S.groups },
    });
    const it = (r.items || [])[0] || {};
    toast(it.ok ? `已更新 ${it.rows} 期` : ('抓取失败：' + (it.message || '')),
          it.ok ? 'ok' : 'err');
    await loadGames();
    await loadView();
  } catch (e) {
    toast('抓取失败：' + e.message, 'err');
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = '⟳ 从官方接口更新数据'; }
  }
}

function renderGroups(r) {
  /* ★ 多组号码 + 奖级概率 + 期望收益。
     用户的核心洞察：奖金越低中奖概率越大 —— 所以每注都要标出
     「5 元档多少概率、10 元档多少概率、期望收益多少」。
     ⚠️ 诚实性：净期望**必然为负**（返奖率约 50%），
        必须显眼地标红，不能藏在灰色小字里。 */
  const gs = r.groups || [];
  if (!gs.length) return '';
  const z0 = (r.zones || [])[0] || {};
  const pad = (z0.pool_size && z0.pool_size <= 35 && z0.zone !== 'digit') ? 2 : 0;

  const cards = gs.map(g => {
    /* ★★★ 2026-12-05 修 bug（用户报「选择 8 注，居然只能出一组数据，
     *   其他的显示错误取号」）：
     *   原来只读 ``g.picks.red || g.picks.front`` → **位置型玩法
     *   （福彩3D / 排列三 / 排列五 / 七星彩）根本没有 red/front 区
     *   → 恒为空 → 界面上所有注都显示成「无号码」。
     *   ✓ 后端已新增 ``g.numbers``（位置型按位次顺序摊平）→ 优先用它。
     */
    const red = g.numbers || (g.picks && (g.picks.red || g.picks.front)) || [];
    const blue = (g.picks && (g.picks.blue || g.picks.back)) || [];
    const ml = g.most_likely_prize || {};
    const ex = g.expectation || {};
    const bands = g.prize_bands || [];
    const b5 = bands.find(b => b.amount === 5);
    const b10 = bands.find(b => b.amount === 10);
    const net = Number(ex.net_expectation || 0);
    const netNeg = net < 0;

    return `
      <div class="card" style="margin-top:14px">
        <div class="flex between center" style="gap:10px;flex-wrap:wrap">
          <div>
            <span class="tag gold">${esc(g.label)}</span>
            <span class="muted fs11" style="margin-left:8px">${esc((g.rationale || [])[0] || '')}</span>
          </div>
          <div class="muted fs11">
            中奖概率 ${(ex.win_pct || 0).toFixed(3)}% ·
            期望回报 ¥${(ex.expected_payout || 0).toFixed(3)} ·
            净期望 ¥${net.toFixed(3)}
          </div>
        </div>
        <div class="balls" style="margin:10px 0 8px">
          ${red.map(n => `<div class="ball red">${esc(fmtNum(n, pad))}</div>`).join('')}
          ${blue.map(n => `<div class="ball blue">${esc(fmtNum(n, pad))}</div>`).join('')}
        </div>
        <div class="flex gap9 wrap fs11" style="margin-bottom:6px">
          ${b5 ? `<span class="tag">5 元档 ${(b5.pct).toFixed(3)}%</span>` : ''}
          ${b10 ? `<span class="tag">10 元档 ${(b10.pct).toFixed(3)}%</span>` : ''}
          ${ml.name ? `<span class="tag">最可能中：${esc(ml.name)} ${ml.amount} 元</span>` : ''}
          <!-- ★ ROI 永远为负：用红色「亏损」标签，不要用绿色分支
               暗示「有可能赚」。返奖率约 50%，净期望必为负。 -->
          <span class="tag ${netNeg ? 'red' : 'orange'}">
            ${netNeg ? '每注净亏损' : '每注净收益'} ¥${Math.abs(net).toFixed(3)} · ROI ${(ex.roi || 0).toFixed(1)}%
          </span>
        </div>
        <details>
          <summary class="muted fs11" style="cursor:pointer">各奖级概率明细</summary>
          <table class="num-table" style="margin-top:8px">
            <thead><tr><th>奖级</th><th>奖金</th><th>概率</th><th>说明</th></tr></thead>
            <tbody>
              ${(g.prize_tiers || []).map(t => `
                <tr>
                  <td>${esc(t.name)}</td>
                  <td>${t.amount ? '¥' + t.amount : '浮动'}</td>
                  <td class="mono">${(t.pct).toFixed(6)}%</td>
                  <td class="muted fs11">${escE(t.note || '')}</td>
                </tr>`).join('')}
            </tbody>
          </table>
          <div class="muted fs11" style="margin-top:8px;line-height:1.7">
            ${escMd(g.honesty_note || '')}
          </div>
        </details>
      </div>`;
  }).join('');

  return `
    <div class="card" style="margin-top:14px">
      <div class="section" style="margin-top:0">
        <div class="section-title">${gs.length} 注参考号码 · 奖级概率与期望收益</div>
        <div class="section-desc">
          各注号码分层错开、蓝球分散；中奖概率由组合数学决定（与选哪几个号无关），
          模型只影响「选哪注」。返奖率约 50%，长期期望为负。
        </div>
      </div>
      ${cards}
    </div>`;
}

/* ★★★ 诚实性总闸门 ★★★
   —— 每次出结果都**必须**在最显眼位置说明：
      「这是一场负期望游戏，长期投入必然亏损」。
   这是整个模块唯一不可省略的提示：任何模型都不能改变这一点，
   把它藏起来就是在误导人。 */
function renderHonestyBanner(r) {
  const gs = r.groups || [];
  let net = 0, win = 0, cost = 0;
  if (gs.length) {
    const ex = gs[0].expectation || {};
    net = Number(ex.net_expectation || 0);
    win = Number(ex.win_pct || 0);
    cost = Number(ex.ticket_price || 2);
  }
  const perTicket = gs.length ? gs.length * cost : 0;
  return `
    <div class="honesty-banner mt12">
      <div class="honesty-title">${iconSvg('package', 15, '')} 这是一个负期望游戏 —— 长期投入必然亏损</div>
      <div class="honesty-body">
        <div><b>为什么</b>：每注 2 元，返奖率约 50%。数学上每投入 100 元，
          长期期望拿回约 50 元，净亏约 50 元。这与「选哪几个号」无关，
          换任何算法、任何「预判」都改变不了。</div>
        <div><b>本模块不做什么</b>：不提高中奖率、不预测下期号码、不提供投注建议。
          这里的「模型强度」「排序」只是对<b>已发生</b>的统计特征做描述，
          对<b>未发生</b>的开奖没有预测效力。</div>
        ${gs.length ? `<div><b>本页这 ${gs.length} 注</b>：
          中奖概率 ${win.toFixed(3)}%（组合数学定值），
          每注净期望 <b class="neg">¥${net.toFixed(3)}</b>，
          合计投入 ¥${perTicket.toFixed(0)} 时净期望
          <b class="neg">¥${(net * gs.length).toFixed(2)}</b>。</div>` : ''}
      </div>
    </div>`;
}


/** ★ 分布精度面板（★ 2026-12-07）
 *  ★ 与「中奖概率类」**严格分开** —— 后者数学上不可提升，★ 前者可改进。
 *  ★ 判据：D1 和值偏差绝对值改善 · D2 四指标至少 3 个改善 · D3 改善超出 random 波动区间
 */
/** ★ 松口径「平均错号数」区（★ 2026-12-07）
 *  ★ 严口径（命中/不命中）常常全 0，★ 看不出细微差异；
 *  ★ ★ 松口径是连续量（★ 差了几个），★ 天然更敏感。
 */
function auxBlock(det, cr) {
  const aux = det.aux_metrics || {};
  const keys = Object.keys(aux);
  if (!keys.length) return '';
  const rows = keys.map((k) => {
    const m = aux[k];
    const arrow = m.improved
      ? '<span style="color:var(--ui-ok-text)">↑</span>'
      : (m.gain > 0
        ? '<span style="color:var(--ui-text-3)">↑</span>'
        : (m.gain < 0 ? '<span style="color:var(--ui-err-text)">↓</span>' : '→'));
    return `<tr>
      <td style="padding:5px 8px;font-size:12.5px">${esc(m.label || k)}</td>
      <td style="padding:5px 8px;font-size:12.5px;text-align:right;font-variant-numeric:tabular-nums">${Number(m.before).toFixed(4)}</td>
      <td style="padding:5px 8px;font-size:12.5px;text-align:right;font-variant-numeric:tabular-nums">${arrow} ${Number(m.after).toFixed(4)}</td>
      <td style="padding:5px 8px;font-size:12.5px;text-align:right;font-variant-numeric:tabular-nums;color:var(--ui-text-3)">${Number(m.random_spread).toFixed(4)}</td>
      <td style="padding:5px 8px;font-size:12.5px;text-align:right">${m.improved ? '<span style="color:var(--ui-ok-text)">改善</span>' : '<span style="color:var(--ui-text-3)">未超出波动</span>'}</td>
    </tr>`;
  }).join('');
  const d4 = cr.D4_aux_at_least_2_improved;
  return `<div style="margin-top:14px">
    <div style="font-size:12.5px;font-weight:650;margin-bottom:4px">松口径 · 平均错号数（★ 越少越好）</div>
    <div style="font-size:12.5px;color:var(--ui-text-2);margin-bottom:8px">
      ★ 严口径常常全 0 命中；★ ★ 这组是连续量，★ 能看出「差了几个」。
    </div>
    <div style="font-size:12.5px;margin-bottom:6px">
      D4 三项里至少 2 项改善且超出 random 波动：${d4
        ? '<span style="color:var(--ui-ok-text);font-weight:650">满足</span>'
        : '<span style="color:var(--ui-err-text);font-weight:650">不满足</span>'}
    </div>
    <table style="width:100%;border-collapse:collapse">
      <thead><tr>
        <th style="text-align:left;padding:5px 8px;font-size:12.5px;color:var(--ui-text-3);font-weight:600;border-bottom:1px solid var(--ui-line)">错号指标</th>
        <th style="text-align:right;padding:5px 8px;font-size:12.5px;color:var(--ui-text-3);font-weight:600;border-bottom:1px solid var(--ui-line)">修改前</th>
        <th style="text-align:right;padding:5px 8px;font-size:12.5px;color:var(--ui-text-3);font-weight:600;border-bottom:1px solid var(--ui-line)">修改后</th>
        <th style="text-align:right;padding:5px 8px;font-size:12.5px;color:var(--ui-text-3);font-weight:600;border-bottom:1px solid var(--ui-line)">random 波动</th>
        <th style="text-align:right;padding:5px 8px;font-size:12.5px;color:var(--ui-text-3);font-weight:600;border-bottom:1px solid var(--ui-line)">判定</th>
      </tr></thead>
      <tbody>${rows}</tbody>
    </table>
  </div>`;
}


function distPanel(wf) {
  const dp = (wf && wf.distribution_precision) || {};
  const det = dp.detail || {};
  const cr = dp.criteria || {};
  const per = det.per_metric || {};
  if (!Object.keys(per).length && !dp.verdict) return '';

  const yes = (b) => b
    ? '<span style="color:var(--ui-ok-text);font-weight:650">满足</span>'
    : '<span style="color:var(--ui-err-text);font-weight:650">不满足</span>';

  const rows = Object.keys(per).map((k) => {
    const m = per[k];
    const better = m.after > m.before;
    const worse = m.after < m.before;
    const arrow = better
      ? '<span style="color:var(--ui-ok-text)">↑</span>'
      : (worse ? '<span style="color:var(--ui-err-text)">↓</span>' : '→');
    return `<tr>
      <td style="padding:5px 8px;font-size:12.5px">${esc(m.label || k)}</td>
      <td style="padding:5px 8px;font-size:12.5px;text-align:right;font-variant-numeric:tabular-nums">${Number(m.before).toFixed(6)}</td>
      <td style="padding:5px 8px;font-size:12.5px;text-align:right;font-variant-numeric:tabular-nums">${arrow} ${Number(m.after).toFixed(6)}</td>
      <td style="padding:5px 8px;font-size:12.5px;text-align:right;font-variant-numeric:tabular-nums;color:var(--ui-text-3)">${Number(m.random_spread).toFixed(6)}</td>
    </tr>`;
  }).join('');

  const banner = dp.improved
    ? '<span class="tag ok" style="font-size:12px">分布精度走强</span>'
    : '<span class="tag warn" style="font-size:12px">分布精度未走强</span>';

  return `<div class="card mt12" style="border-left:3px solid var(--ui-accent)">
    <div class="section" style="margin-top:0">
      <div class="section-title">分布精度回测（★ 不涉及中奖概率）</div>
      <div class="section-desc">★ 这一组描述「整注结构像不像」，★ 与上面的中奖概率是**两回事**</div>
    </div>
    <div style="display:flex;align-items:center;gap:10px;margin:8px 0 10px;flex-wrap:wrap">
      ${banner}
      <span style="font-size:12.5px;color:var(--ui-text-2)">${esc(dp.verdict || '')}</span>
    </div>
    <div style="font-size:12.5px;line-height:1.9;color:var(--ui-text-2);margin-bottom:10px">
      <div>D1 和值偏差绝对值改善：${yes(cr.D1_sum_bias_abs_improved)}
        （${Number(det.before_sum_bias_abs || 0).toFixed(4)} → ${Number(det.after_sum_bias_abs || 0).toFixed(4)}，
         改善 ${Number(det.sum_bias_abs_gain || 0).toFixed(4)}）</div>
      <div>D2 四个分布指标至少 3 个改善：${yes(cr.D2_at_least_3_of_4_metrics_improved)}
        （更好：${(det.metrics_better || []).length} 个 · 变差：${(det.metrics_worse || []).length} 个）</div>
      <div>D3 改善幅度超出 random 多种子波动区间：${yes(cr.D3_gain_exceeds_random_spread)}
        （改善 ${Number(det.sum_bias_abs_gain || 0).toFixed(4)} vs random 波动 ${Number(det.random_sum_bias_abs_spread || 0).toFixed(4)}）</div>
    </div>
    <table style="width:100%;border-collapse:collapse">
      <thead><tr>
        <th style="text-align:left;padding:5px 8px;font-size:12.5px;color:var(--ui-text-3);font-weight:600;border-bottom:1px solid var(--ui-line)">分布指标</th>
        <th style="text-align:right;padding:5px 8px;font-size:12.5px;color:var(--ui-text-3);font-weight:600;border-bottom:1px solid var(--ui-line)">修改前</th>
        <th style="text-align:right;padding:5px 8px;font-size:12.5px;color:var(--ui-text-3);font-weight:600;border-bottom:1px solid var(--ui-line)">修改后</th>
        <th style="text-align:right;padding:5px 8px;font-size:12.5px;color:var(--ui-text-3);font-weight:600;border-bottom:1px solid var(--ui-line)">random 波动</th>
      </tr></thead>
      <tbody>${rows}</tbody>
    </table>
    ${auxBlock(det, cr)}
    <div class="disclaim mt12">${esc(dp.conclusion || '')}</div>
    ${(wf.two_track_explanation || '') ? `<div class="disclaim mt12">${esc(wf.two_track_explanation)}</div>` : ''}
  </div>`;
}


function paintResult(root, r) {
  if (!root) return;
  if (!r) { root.innerHTML = ''; return; }

  const balls = [];
  for (const z of (r.zones || [])) {
    const picks = (r.picks || {})[z.zone] || [];
    const cls = zoneClass(z.zone, z.label);
    const pad = (z.pool_size && z.pool_size <= 35 && z.zone !== 'digit') ? 2 : 0;
    balls.push(`
      <div class="ball-group">
        <div class="ball-group-label">
          <span class="tag ${cls === 'red' ? 'red' : cls === 'blue' ? 'blue' : cls === 'gold' ? 'green' : 'teal'}">${esc(z.label)}</span>
          ${z.positional ? '每位独立抽签' : `号池 ${z.min}-${z.max} · 每期选 ${z.pick}`}
          <span class="muted">· 期望 ${z.expected_per_draw} / 期 · 卡方 ${z.chi_square}（自由度 ${z.dof}）· 均匀度 ${z.uniformity}</span>
        </div>
        <div class="balls">
          ${picks.map((n, i) => `
            <div class="ball ${cls}">
              ${esc(fmtNum(n, pad))}
              <span class="ball-rank">${i + 1}</span>
            </div>`).join('')}
        </div>
      </div>`);
  }

  // ★ 多组推荐 + 奖级期望
  const groupsHtml = (r.groups || []).length ? renderGroups(r) : '';

  // 明细表
  const tables = (r.zones || []).map(z => {
    const cls = zoneClass(z.zone, z.label);
    const pad = (z.pool_size && z.pool_size <= 35 && z.zone !== 'digit') ? 2 : 0;
    const rows = (z.numbers || []).slice(0, z.positional ? 12 : 12);
    return `
      <div class="card">
        <div class="section" style="margin-top:0">
          <div class="section-title">${esc(z.label)} · 逐号依据</div>
          <div class="section-desc">z-score = 出现次数相对期望的偏离；负值 = 历史出现频率低于期望</div>
        </div>
        <table class="num-table">
          <thead><tr>
            <th>号</th><th>长周期</th><th>z</th><th>短期</th>
            <th>遗漏</th><th>连出</th><th>趋势</th><th>玄学</th><th>依据</th>
          </tr></thead>
          <tbody>
            ${rows.map(n => `
              <tr class="${n.picked ? 'pick' : ''}">
                <td><span class="nb ${cls}">${esc(fmtNum(n.number, pad))}</span>
                    ${n.position ? `<div class="muted fs11">第${n.position}位</div>` : ''}</td>
                <td class="mono">${n.long_count}<span class="muted">/${n.long_expected}</span></td>
                <td class="mono ${n.long_z < -0.2 ? 'z-neg' : n.long_z > 0.2 ? 'z-pos' : 'z-zero'}">${n.long_z}</td>
                <td class="mono">${n.short_count}<span class="muted">/${n.short_expected}</span></td>
                <td class="mono">${n.gap}</td>
                <td class="mono">${n.streak}</td>
                <td><span class="tag ${n.trend === '升温' ? 'teal' : n.trend === '降温' ? 'orange' : ''}">${esc(n.trend)}</span></td>
                <td class="mono ${n.mystic_boost > 0 ? 'z-neg' : n.mystic_boost < 0 ? 'z-pos' : 'z-zero'}">${n.mystic_boost > 0 ? '+' : ''}${n.mystic_boost}</td>
                <td><ul class="reasons">${(n.reasons || []).map(x => `<li>${esc(x)}</li>`).join('')}</ul></td>
              </tr>`).join('')}
          </tbody>
        </table>
      </div>`;
  }).join('');

  const aff = r.affinity && r.affinity.ok ? `
    <div class="card">
      <div class="section" style="margin-top:0">
        <div class="section-title">生日关联（玄学参考）</div>
        <div class="section-desc">${escE(r.affinity.birth || '')} · ${escE(r.affinity.day_master || '')} · ${escE(r.affinity.day_element || '')} · ${escE(r.affinity.strength || '')}</div>
      </div>
      <div class="fs12 muted">喜用五行：${escE((r.affinity.xi || []).join('、') || '—')} ｜ 忌：${escE((r.affinity.ji || []).join('、') || '—')}</div>
      <div class="flex wrap gap9 mt12">
        ${(r.affinity.numbers || []).slice(0, 20).map(n => `<span class="nb plain">${n}</span>`).join('')}
      </div>
      ${r.affinity.fallback ? `<div class="muted fs11 mt12">${escE(r.affinity.message || '')}</div>` : ''}
    </div>` : '';

  root.innerHTML = `
    <div class="predict-hero mt12">
      <div class="hero-top">
        <span class="hero-title">${escE(r.game_name)} · ${escE(r.method_label)}</span>
        <span class="hero-meta">目标期 <b>${esc(r.target_issue || '—')}</b> · 依据 <b>${r.draw_count}</b> 期 · 数据 <b>${esc(srcLabel(r.data_source))}</b></span>
        ${srcTag(r.data_source)}
      </div>
      ${balls.join('')}
      <div class="kpi-row mt12">
        <div class="kpi">
          <div class="kpi-label">模型强度 · 内部一致性分数</div>
          <div class="kpi-value">${(r.confidence * 100).toFixed(0)}<span class="kpi-unit">/100</span></div>
          <div class="conf-wrap"><div class="conf-bar v5-bar"><div class="conf-fill v5-bar-fill" style="width:${(r.confidence * 100).toFixed(0)}%"></div></div></div>
          <div class="kpi-note">${escMd(r.confidence_note || '')}</div>
        </div>
        ${(r.zones || []).map(z => `
          <div class="kpi">
            <div class="kpi-label">${esc(z.label)} 分布均匀度</div>
            <div class="kpi-value">${z.uniformity}</div>
            <div class="kpi-note">卡方 ${z.chi_square} / 自由度 ${z.dof}<br>越接近 1 越接近均匀分布</div>
          </div>`).join('')}
        <div class="kpi">
          <div class="kpi-label">窗口设置</div>
          <div class="kpi-value" style="font-size:15px">${r.windows.long} / ${r.windows.short}</div>
          <div class="kpi-note">长周期 / 短周期（期）<br>权重 ${r.weights.long} : ${r.weights.short}</div>
        </div>
      </div>
    </div>

    ${r.ai_comment ? `
    <div class="card mt12">
      <div class="section" style="margin-top:0">
        <div class="section-title">AI 解读</div>
        <div class="section-desc">${esc(r.ai_model || '')}</div>
      </div>
      <div class="fs12" style="line-height:1.9">${md2html(r.ai_comment)}</div>
    </div>` : ''}

    <!-- ★ 诚实性总闸门：放在结果最前面，不折叠、不隐藏 -->
    ${renderHonestyBanner(r)}

    <div class="disclaim mt12"><strong>${iconSvg('warning', 13, '')} 免责声明：</strong>${escMd(r.disclaimer || '')}</div>
    <div class="disclaim mystic mt12"><strong>${iconSvg('crystal', 13, '')} 玄学说明：</strong>${escMd(r.mystic_disclaimer || '')}</div>

    ${aff}
    ${groupsHtml}
    ${tables}
  `;
}

// ================================================================
// 统计总览
// ================================================================
// 单号码档案（走 /api/lottery/stats/numbers —— 原本是孤儿路由）
// ================================================================
async function openNumberProfile(game, number) {
  const body = $('#modalBody');
  const title = $('#modalTitle');
  const foot = $('#modalFoot');
  if (!body) return;
  title.textContent = `号码 ${number} · 档案`;
  body.innerHTML = '<div class="loading">加载中…</div>';
  foot.innerHTML = '';
  $('#modal').classList.add('on');
  try {
    const r = await api(`/api/lottery/stats/numbers?game=${encodeURIComponent(game)}&number=${encodeURIComponent(number)}`);
    const st = r.stat || {};
    const hist = r.history || [];
    const zCls = zoneClass(r.zone, r.zone_label);
    const pad = (r.zone === 'digit') ? 0 : 2;
    const rows = hist.slice(0, 20).map(d => {
      const zs = d.zones || {};
      const balls = Object.entries(zs).map(([zk, arr]) =>
        arr.map(n => `<span class="dn ${zoneClass(zk, zk)}">${esc(fmtNum(n, zk === 'digit' ? 0 : 2))}</span>`).join('')
      ).join('');
      return `<div class="log-row" style="grid-template-columns:78px 92px 1fr">
        <span class="mono">${esc(d.issue)}</span>
        <span class="mono muted">${esc(d.draw_date)}</span>
        <div class="draw-nums">${balls}</div>
      </div>`;
    }).join('');
    body.innerHTML = `
      <div class="flex gap9 wrap" style="align-items:center;margin-bottom:10px">
        <span class="ball ${zCls}" style="width:34px;height:34px;font-size:14px">${esc(fmtNum(r.number, pad))}</span>
        <span class="tag">${escE(r.zone_label || '')}</span>
        <span class="tag ${Number(st.z) < -0.2 ? 'blue' : Number(st.z) > 0.2 ? 'red' : ''}">${esc(st.label || '')}</span>
      </div>
      <div class="kpi-row" style="margin-bottom:12px">
        <div class="kpi"><div class="kpi-label">出现次数</div><div class="kpi-value">${st.count ?? '—'}</div><div class="kpi-note">近 ${S.stats ? S.stats.window : 200} 期窗口内</div></div>
        <div class="kpi"><div class="kpi-label">期望次数</div><div class="kpi-value">${st.expected ?? '—'}</div><div class="kpi-note">按每期选号数推算</div></div>
        <div class="kpi"><div class="kpi-label">z-score</div><div class="kpi-value">${st.z ?? '—'}</div><div class="kpi-note">相对期望的偏离</div></div>
        <div class="kpi"><div class="kpi-label">历史命中</div><div class="kpi-value">${hist.length}</div><div class="kpi-note">可回溯的期数</div></div>
      </div>
      <div class="disclaim" style="margin-bottom:10px">
        <strong>说明：</strong>这是对<strong>已发生</strong>结果的描述性统计。
        「欠账」（z 为负）只表示该号在历史窗口里出得比期望少，
        <strong>不表示它「该出了」</strong> —— 彩票是独立随机事件，
        每期开奖与历史无关。
      </div>
      <div class="section-title" style="margin-bottom:6px">历史出现记录（最近 ${Math.min(hist.length, 20)} 期）</div>
      ${rows || '<div class="empty">没有历史记录</div>'}`;
  } catch (e) {
    body.innerHTML = `<div class="empty"><div class="empty-emoji">${iconSvg('warning', 30, '')}</div>加载失败：${escE(e.message)}</div>`;
  }
}

// ================================================================
async function renderStats(c) {
  const st = await api(`/api/lottery/stats?game=${encodeURIComponent(S.game)}&window=${S.statsWindow}`);
  S.stats = st;
  const zones = (st.zones || []).map(z => {
    const cls = zoneClass(z.zone, z.label);
    const pad = (z.pool_size && z.pool_size <= 35 && z.zone !== 'digit') ? 2 : 0;
    const mx = Math.max(...(z.frequency || []).map(f => f.count), 1);
    const freq = (z.frequency || []).map(f => `
      <div class="freq-row">
        <button class="nb ${cls} nb-btn" data-num="${f.number}" title="查看该号码档案">${esc(fmtNum(f.number, pad))}</button>
        <div class="freq-bar v5-bar">
          <div class="freq-fill ${f.z < -0.5 ? 'cold' : ''}" style="width:${(f.count / mx * 100).toFixed(1)}%"></div>
          <div class="freq-exp" style="left:${(f.expected / mx * 100).toFixed(1)}%"></div>
        </div>
        <span class="mono fs11">${f.count} / ${f.expected}</span>
        <span class="mono fs11 ${f.z < -0.2 ? 'z-neg' : f.z > 0.2 ? 'z-pos' : 'z-zero'}">${f.z}</span>
      </div>`).join('');
    const hot = (z.hot || []).slice(0, 8).map(f => `<button class="nb ${cls} nb-btn" data-num="${f.number}" title="查看该号码档案">${esc(fmtNum(f.number, pad))}</button>`).join(' ');
    const cold = (z.cold || []).slice(0, 8).map(f => `<button class="nb plain nb-btn" data-num="${f.number}" title="查看该号码档案">${esc(fmtNum(f.number, pad))}</button>`).join(' ');
    const omit = (z.most_omitted || []).slice(0, 8).map(f => `<button class="nb plain nb-btn" data-num="${f.number}" title="查看该号码档案">${esc(fmtNum(f.number, pad))}<span class="muted fs11">${f.gap}</span></button>`).join(' ');
    return `
      <div class="card">
        <div class="section" style="margin-top:0">
          <div class="section-title">${esc(z.label)} · 号池 ${z.min}-${z.max}</div>
          <div class="section-desc">每期选 ${z.pick} · 卡方 ${z.chi_square}（自由度 ${z.dof}）· 均匀度 ${z.uniformity}</div>
        </div>
        <div class="freq-list">${freq}</div>
        <div class="flex gap9 wrap mt12" style="align-items:center">
          <span class="tag red">热号</span>${hot}
        </div>
        <div class="flex gap9 wrap mt12" style="align-items:center">
          <span class="tag blue">冷号</span>${cold}
        </div>
        <div class="flex gap9 wrap mt12" style="align-items:center">
          <span class="tag orange">遗漏最久</span>${omit}
        </div>
        <div class="muted fs11 mt12">竖线 = 期望出现次数。点击号码可查看它的完整档案与历史命中记录。</div>
        <div class="disclaim mt12"><strong>说明：</strong>热号/冷号/遗漏都是<strong>描述性统计</strong>，描述的是<strong>过去</strong>，不代表下期会开。</div>
      </div>`;
  }).join('');

  c.innerHTML = `
    <div class="card">
      <div class="section" style="margin-top:0">
        <div class="section-title">分析窗口</div>
        <div class="section-desc">统计覆盖多少期真实开奖记录（库里最多 ${st.total_in_db ?? '—'} 期）</div>
      </div>
      <div class="ctrl-grid">
        <div class="ctrl"><label>窗口期数</label>
          <input class="input" type="number" id="stWindow" value="${S.statsWindow}" min="30" max="10000" step="100"></div>
        <div class="ctrl"><label>&nbsp;</label><button class="btn primary" id="btnStWin">${iconSvg('search', 14, '')} 应用</button></div>
      </div>
    </div>
    <div class="kpi-row mt12">
      <div class="kpi"><div class="kpi-label">玩法</div><div class="kpi-value" style="font-size:15px">${escE(st.game_name)}</div><div class="kpi-note">${esc(st.first_issue)} → ${esc(st.last_issue)}</div></div>
      <div class="kpi"><div class="kpi-label">本次分析期数</div><div class="kpi-value">${st.draw_count}</div><div class="kpi-note">${esc(st.first_date)} → ${esc(st.last_date)}</div></div>
      <div class="kpi"><div class="kpi-label">数据来源</div><div class="kpi-value" style="font-size:15px">${esc(srcLabel(st.data_source))}</div><div class="kpi-note">${(st.source_breakdown || []).map(b => `${esc(b.source)}:${b.count}`).join(' ')}</div></div>
      <div class="kpi"><div class="kpi-label">分析窗口</div><div class="kpi-value">${st.window}</div><div class="kpi-note">期（长周期）</div></div>
    </div>
    <div class="disclaim mt12"><strong>说明：</strong>卡方统计量越大，说明号码分布越不均匀；均匀度 = 1/(1+卡方/自由度)。这描述的是<strong>过去</strong>，不指示<strong>未来</strong>。</div>
    ${zones}
  `;

  // 单号码档案（原本是孤儿路由 /api/lottery/stats/numbers）
  $$('.nb-btn', c).forEach(b => b.onclick = () => openNumberProfile(S.game, b.dataset.num));

  const bw = $('#btnStWin');
  if (bw) bw.onclick = () => {
    const v = Number($('#stWindow').value) || 2000;
    S.statsWindow = Math.max(30, Math.min(10000, v));
    loadView();
  };
}

// ================================================================
// 开奖记录
// ================================================================
async function renderDraws(c) {
  const q = S.drawQuery;
  const params = new URLSearchParams({ game: S.game, limit: String(q.limit) });
  if (q.number) params.set('number', String(q.number));
  if (q.from) params.set('from', q.from);
  if (q.to) params.set('to', q.to);
  const r = await api('/api/lottery/draws?' + params.toString());
  S.draws = r.items || [];

  // ★★ 只渲染前 N 条（★ 剩下的靠「加载更多」）
  const shown = Math.min(S.drawShown || 200, S.draws.length);
  const rows = S.draws.slice(0, shown).map(d => {
    const zones = d.zones || {};
    let html = '';
    for (const [zk, arr] of Object.entries(zones)) {
      const cls = zoneClass(zk, zk);
      for (const n of arr) {
        html += `<span class="dn ${cls}">${esc(fmtNum(n, zk === 'digit' ? 0 : 2))}</span>`;
      }
    }
    return `
      <div class="draw-row">
        <span class="draw-issue">${esc(d.issue)}</span>
        <span class="draw-date">${esc(d.draw_date)}</span>
        <div class="draw-nums">${html}</div>
        <span class="draw-meta">${d.pool ? '池 ' + fmtMoney(d.pool) : ''}${d.sales ? ' · 销 ' + fmtMoney(d.sales) : ''}</span>
      </div>`;
  }).join('');

  c.innerHTML = `
    <div class="card">
      <div class="section" style="margin-top:0">
        <div class="section-title">检索</div>
        <div class="section-desc">按玩法 / 期号 / 日期区间 / 号码</div>
      </div>
      <div class="ctrl-grid">
        <div class="ctrl"><label>期数</label><input class="input" type="number" id="dLimit" value="${q.limit}" min="10" max="10000" step="100"></div>
        <div class="ctrl"><label>号码（0 = 不限）</label><input class="input" type="number" id="dNum" value="${q.number}" min="0" max="50"></div>
        <div class="ctrl"><label>起始日期</label><input class="input" type="date" id="dFrom" value="${esc(q.from)}"></div>
        <div class="ctrl"><label>截止日期</label><input class="input" type="date" id="dTo" value="${esc(q.to)}"></div>
        <div class="ctrl"><label>&nbsp;</label><button class="btn primary" id="btnSearch">${iconSvg('search', 14, '')} 查询</button></div>
      </div>
      <div class="muted fs11 mt12">共 ${r.total} 条 · 数据来源 ${esc(srcLabel(r.data_source))}</div>
    </div>
    <div class="card mt12">
      <div class="draw-list">${rows || '<div class="empty">没有匹配的记录</div>'}</div>
    </div>
    ${shown < S.draws.length ? `<div class="row-end mt12">
        <button class="btn" id="btnMore">${iconSvg('chevron-down', 14, '')} 再加载 ${Math.min(200, S.draws.length - shown)} 条（还有 ${S.draws.length - shown} 条）</button>
        <span class="muted fs12">已显示 ${shown} / ${S.draws.length} 条</span>
      </div>` : `<div class="muted fs12 mt12">已显示全部 ${S.draws.length} 条</div>`}
  `;

  $('#btnSearch').onclick = () => {
    S.drawQuery.limit = Number($('#dLimit').value) || 60;
    S.drawQuery.number = Number($('#dNum').value) || 0;
    S.drawQuery.from = $('#dFrom').value;
    S.drawQuery.to = $('#dTo').value;
    S.drawShown = 200;
    loadView();
  };
  const more = $('#btnMore');
  if (more) {
    more.onclick = () => {
      S.drawShown = (S.drawShown || 200) + 200;
      loadView();
    };
  }
}

// ================================================================
// 玄学参考
// ================================================================
async function renderMystic(c) {
  const r = await api(`/api/lottery/mystic?game=${encodeURIComponent(S.game)}&birth=${encodeURIComponent(S.birth)}`);
  S.mystic = r;
  const items = (r.items || []).slice(0, 36);
  const cards = items.map(it => {
    const a = it.attributes || {};
    return `
      <div class="mystic-card">
        <div class="mystic-head">
          <span class="mystic-num">${esc(it.number)}</span>
          <div>
            <div class="fs12">${esc(a.wuxing || '')} · ${esc(a.yin_yang || '')}</div>
            <div class="muted fs11">统计分 ${it.stat_score ?? '—'} · 玄学 ${it.mystic_boost ?? 0} → 综合 ${it.final_score ?? '—'}</div>
          </div>
        </div>
        <div class="attr-grid">
          <div class="attr-cell"><div class="attr-k">河图数</div><div class="attr-v">${esc(a.hetu_number ?? '—')}</div></div>
          <div class="attr-cell"><div class="attr-k">五行</div><div class="attr-v">${esc(a.wuxing || '—')}</div></div>
          <div class="attr-cell"><div class="attr-k">干支</div><div class="attr-v">${esc(a.gan || '')}${esc(a.zhi || '')}</div></div>
          <div class="attr-cell"><div class="attr-k">洛书数</div><div class="attr-v">${esc(a.hou_tian ?? '—')}</div></div>
          <div class="attr-cell"><div class="attr-k">八卦</div><div class="attr-v" style="font-size:11px">${esc(a.bagua || '—')}</div></div>
          <div class="attr-cell"><div class="attr-k">卦象</div><div class="attr-v" style="font-size:11px">${escE(a.gua_name || '—')}</div></div>
        </div>
        ${(it.reasons || []).length ? `<div class="mystic-text mt12">${(it.reasons || []).map(x => '· ' + esc(x)).join('<br>')}</div>` : ''}
      </div>`;
  }).join('');

  const aff = r.birth && r.birth.ok ? `
    <div class="card mt12">
      <div class="section" style="margin-top:0">
        <div class="section-title">生日关联</div>
        <div class="section-desc">${esc(r.birth.birth || '')} · ${esc(r.birth.day_master || '')} · ${esc(r.birth.day_element || '')}</div>
      </div>
      <div class="fs12 muted">相合五行：${esc((r.birth.affinity_elements || []).join('、') || '—')}</div>
      <div class="flex wrap gap9 mt12">
        ${(r.birth.numbers || []).slice(0, 24).map(n => `<span class="nb plain">${n}</span>`).join('')}
      </div>
    </div>` : '';

  c.innerHTML = `
    <div class="card">
      <div class="section" style="margin-top:0">
        <div class="section-title">${escE(r.game_name)} · 玄学增强排序</div>
        <div class="section-desc">玄学分只占综合分的一小部分，排序主体仍是统计特征</div>
      </div>
      <div class="ctrl-grid">
        <div class="ctrl"><label>生日（选填）</label><input class="input" type="date" id="mBirth" value="${esc(S.birth)}"></div>
        <div class="ctrl"><label>&nbsp;</label><button class="btn primary" id="btnMystic">${iconSvg('crystal', 14, '')} 查看</button></div>
      </div>
    </div>
    <div class="disclaim mystic mt12"><strong>${iconSvg('crystal', 13, '')} 玄学说明：</strong>${escMd(r.disclaimer || '')}</div>
    ${aff}
    <div class="grid" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(272px,1fr));gap:11px;margin-top:12px">
      ${cards}
    </div>
  `;

  $('#btnMystic').onclick = () => {
    S.birth = $('#mBirth').value || '';
    loadView();
  };
}

// ================================================================
// 数据溯源
// ================================================================
async function renderLog(c) {
  const r = await api('/api/lottery/fetch/log?limit=60');
  S.log = r.items || [];
  const rows = S.log.map(l => `
    <div class="log-row">
      <span class="mono">${esc(l.game)}</span>
      <span class="${l.ok ? 'log-ok' : 'log-fail'}">${l.ok ? iconSvg('check', 12) + ' 成功' : iconSvg('x', 12) + ' 失败'}</span>
      <span class="muted">${escE(l.message || l.url || '')}</span>
      <span class="mono muted">${l.rows} 期 · ${l.elapsed_ms}ms</span>
    </div>`).join('');
  const preds = await api('/api/lottery/predictions?limit=20');
  const prows = (preds.items || []).map(p => `
    <div class="log-row">
      <span class="mono">${esc(p.game)}</span>
      <span class="muted">${esc(p.method)}</span>
      <span class="mono fs11">${esc(JSON.stringify(p.picks))}</span>
      <span class="mono muted">${esc((p.created_at || '').slice(5, 16))}</span>
    </div>`).join('');

  c.innerHTML = `
    <div class="card">
      <div class="section" style="margin-top:0">
        <div class="section-title">官方数据源</div>
      </div>
      <div class="fs12 muted" style="line-height:2">
        <div>① 中国福利彩票发行管理中心官网<br>
          <code class="mono">https://www.cwl.gov.cn/cwl_admin/front/cwlkj/search/kjxx/findDrawNotice</code><br>
          <span class="fs11">参数 name=ssq/3d/qlc，issueCount，pageNo，pageSize，systemType=PC</span></div>
        <div class="mt12">② 中国体育彩票官网<br>
          <code class="mono">https://webapi.sporttery.cn/gateway/lottery/getHistoryPageListV1.qry</code><br>
          <span class="fs11">参数 gameNo=85(大乐透)/35(排列3)/350133(排列5)/04(7星彩)，pageSize 上限 100，取 200+ 期需翻页</span></div>
      </div>
    </div>
    <div class="card mt12">
      <div class="section" style="margin-top:0"><div class="section-title">抓取日志</div></div>
      ${rows || '<div class="empty">还没有抓取记录</div>'}
    </div>
    <div class="card mt12">
      <div class="section" style="margin-top:0">
        <div class="section-title">历史留档</div>
        <div class="section-desc">记录每次生成了哪些号码，便于事后核对「当时排的是什么、实际开了什么」</div>
      </div>
      ${prows || '<div class="empty">还没有留档记录</div>'}
    </div>
  `;
}

// ================================================================
// ★ 期数覆盖 + 样本外回测（2026-12-07）
// —— 用户诉求：「彩票要 2000 期而不是只有 200 期的数字」
//    「彩票的算法要复盘，然后检讨差异，修正算法逐渐走强」
// ================================================================
async function renderCoverage(c) {
  const [cov, wf] = await Promise.all([
    api('/api/lottery/coverage?target=2000'),
    api(`/api/lottery/walkforward?game=${encodeURIComponent(S.game)}`),
  ]);
  S.coverage = cov;
  S.wf = wf;

  const games = (cov.games || []).map(g => {
    const pct = Math.min(100, Math.round((g.draw_count / Math.max(g.history_ceiling || 1, 1)) * 100));
    const ok = g.reached;
    return `
      <tr>
        <td><span class="mono">${esc(g.game)}</span><br><span class="fs11 muted">${esc(g.name)}</span></td>
        <td class="mono">${g.draw_count}</td>
        <td class="mono">${g.history_ceiling || '—'}</td>
        <td>
          <div class="freq-bar v5-bar" style="min-width:90px">
            <div class="freq-fill ${pct >= 99 ? '' : 'cold'}" style="width:${pct}%"></div>
          </div>
          <span class="mono fs11 muted">${pct}%</span>
        </td>
        <td>${ok ? '<span class="tag green">已达 2000 期</span>'
                  : `<span class="tag orange">差 ${g.gap} 期</span>`}</td>
        <td class="fs11 muted">${esc(g.draw_date_from || '')} → ${esc(g.draw_date_to || '')}</td>
        <td class="fs11 muted">${esc(String((g.max_note || '').slice(0, 60)))}</td>
      </tr>`;
  }).join('');

  const verdict = wf.verdict || {};
  const best = wf.best_candidate;
  const cands = (wf.after_candidates || []).map(x => `
    <div class="log-row">
      <span class="mono">${esc(x.title)}</span>
      <span class="mono fs11">命中率 ${((x.after || {}).hit_rate ?? 0).toFixed(6)}
        <span class="${x.delta.hit_rate_pct >= 0 ? 'z-pos' : 'z-neg'}">(${x.delta.hit_rate_pct >= 0 ? '+' : ''}${x.delta.hit_rate_pct} pp)</span></span>
      <span class="mono fs11">和值误差 ${x.delta.sum_abs_error_mean >= 0 ? '+' : ''}${x.delta.sum_abs_error_mean}</span>
    </div>`).join('');

  c.innerHTML = `
    <div class="card">
      <div class="section" style="margin-top:0">
        <div class="section-title">各玩法真实期数（目标 2000 期）</div>
        <div class="section-desc">${cov.reached} / ${cov.total} 个玩法已达 2000 期 · 全库合计 ${cov.total_draws} 期 · 全部来自官网真实抓取</div>
      </div>
      <table class="v5-table" style="width:100%">
        <thead><tr>
          <th>玩法</th><th>已入库</th><th>历史上限</th><th>完成度</th><th>目标</th><th>覆盖区间</th><th>官方自报上限</th>
        </tr></thead>
        <tbody>${games}</tbody>
      </table>
      <div class="disclaim mt12"><strong>说明：</strong>「历史上限」= 已覆盖年数 × 真实开奖频率，是<strong>数学事实</strong>：大乐透每周只开 3 期，19.5 年最多约 3055 期 —— 所以它<strong>数学上到不了 2000 以上还很多</strong>，但已到 96.8%。完成度 ≥ 99% 说明<strong>全量历史已在库</strong>。</div>
    </div>

    <div class="card mt12">
      <div class="section" style="margin-top:0">
        <div class="section-title">80/20 样本外回测 · ${esc(wf.game_name || S.game)}</div>
        <div class="section-desc">训练 ${((wf.split || {}).train_periods || 0)} 期（截至 ${esc(((wf.split || {}).split_issue || {}).train_last || '')}）→ 验证 ${((wf.split || {}).valid_periods || 0)} 期（${esc(((wf.split || {}).split_issue || {}).valid_first || '')} 起）</div>
      </div>
      <div class="kpi-row">
        <div class="kpi"><div class="kpi-label">修改前 逐位命中率</div><div class="kpi-value">${(((wf.before || {}).hit_rate) ?? 0).toFixed(6)}</div><div class="kpi-note">${((wf.before || {}).periods || 0)} 期验证</div></div>
        <div class="kpi"><div class="kpi-label">修改后 逐位命中率</div><div class="kpi-value">${(((best || {}).after || {}).hit_rate ?? 0).toFixed(6)}</div><div class="kpi-note">最优候选</div></div>
        <div class="kpi"><div class="kpi-label">random 基线区间</div><div class="kpi-value" style="font-size:15px">${(((wf.random_baseline || {}).hit_rate_min) ?? 0).toFixed(4)} ~ ${(((wf.random_baseline || {}).hit_rate_max) ?? 0).toFixed(4)}</div><div class="kpi-note">多种子抽样波动</div></div>
        <div class="kpi"><div class="kpi-label">结论</div><div class="kpi-value" style="font-size:15px">${wf.stronger ? '样本内走强' : '没有走强'}</div><div class="kpi-note">${esc(verdict.verdict || '')}</div></div>
      </div>
      <div class="mt12 fs12">
        <div><strong>修改前</strong> 和值误差均值 ${(((wf.before || {}).sum_abs_error_mean) ?? 0).toFixed(2)} · 和值偏差 ${(((wf.before || {}).sum_bias_mean) ?? 0).toFixed(2)}</div>
        <div class="mt6"><strong>修改后（最优候选）</strong> 和值误差均值 ${((((best || {}).after || {}).sum_abs_error_mean) ?? 0).toFixed(2)} · 和值偏差 ${((((best || {}).after || {}).sum_bias_mean) ?? 0).toFixed(2)}</div>
      </div>
      ${cands ? `<div class="mt12">${cands}</div>` : ''}
      <div class="disclaim mt12"><strong>${esc(wf.conclusion || '')}</strong></div>
      <div class="disclaim mt12">${esc(wf.note || '')}</div>
      <div class="disclaim mt12"><strong>诚实声明：</strong>${esc(wf.honesty_note || '')}</div>
      ${distPanel(wf)}
    </div>

  `;
}

// ================================================================
// ★★ 四项统计分布指标回测（2026-12-07）
// —— ★ 「中奖概率类」与「统计分布类」**分开呈现**（★ 用户诉求）
// ================================================================
function fmtMetric(v) {
  if (v === null || v === undefined) return '—';
  const n = Number(v);
  if (!isFinite(n)) return '—';
  if (Math.abs(n) >= 1000) return n.toFixed(0);
  if (Math.abs(n) >= 1) return n.toFixed(3);
  return n.toFixed(5);
}

// ================================================================
// ★ 开票复盘 + 算法建议审批流（2026-12-06）
// ================================================================

/* 建议类型 → 中文标签 + 配色 */
const SUG_KIND = {
  algorithm_logic: { label: '算法逻辑', cls: 'blue' },
  mystic:          { label: '玄学推测', cls: 'purple' },
  param:           { label: '参数调优', cls: 'teal' },
};

/* 建议状态 → 中文标签 + 配色 */
const SUG_STATUS = {
  pending:   { label: '待审',   cls: 'orange' },
  approved:  { label: '已同意', cls: 'green' },
  rejected:  { label: '已拒绝', cls: 'red' },
};

/* 数字 → 高亮 class（命中用绿，未中用弱化） */
function hitCls(n) { return n > 0 ? 'num hit' : 'num miss'; }

async function renderReview(c) {
  const g = S.games.find(x => x.code === S.game) || S.games[0];
  const game = g ? g.code : 'ssq';

  // ---- 复盘 ----
  let rev = null;
  try {
    rev = await api(`/api/lottery/review?game=${encodeURIComponent(game)}`);
  } catch (e) {
    c.innerHTML = `<div class="empty">${iconSvg('warning', 26, '')}<div class="mt8">复盘加载失败：${escE(e.message)}</div></div>`;
    return;
  }
  if (!rev.ok) {
    c.innerHTML = `
      <div class="card">
        <div class="empty">
          ${iconSvg('info', 26, '')}
          <div class="mt8">${escE(rev.error || '暂时无法复盘')}</div>
          <div class="mt8 fs12">先在「号码排序」页做一次测算，再回到这里复盘。</div>
        </div>
      </div>`;
    return;
  }

  // ---- 建议列表 ----
  let sugRes = { items: [] };
  try {
    sugRes = await api(`/api/lottery/suggestions?game=${encodeURIComponent(game)}&limit=50`);
  } catch (e) { /* 建议加载失败不影响复盘展示 */ }

  const hit = rev.hit || {};
  const zones = hit.zones || {};
  const pos = rev.positional || null;
  const attr = rev.attribution || {};
  const pred = rev.prediction || {};
  const actual = rev.actual || {};

  // ---- 命中对比表 ----
  const hitRows = Object.keys(zones).map(zk => {
    const z = zones[zk];
    const exp = z.expect_hits;
    const p = z.p_exact;
    return `
      <tr>
        <td class="nowrap">${esc(z.label || zk)}</td>
        <td class="mono fs12">${(z.hit_numbers || []).length
          ? esc((z.hit_numbers || []).join(' ')) : '—'}</td>
        <td class="mono fs12">${z.hit_count}</td>
        <td class="mono fs12 muted">${exp == null ? '—' : exp}</td>
        <td class="mono fs12 muted">${p == null ? '—' : p}</td>
        <td class="fs12">${z.hit_count > 0
          ? `<span class="tag green">命中 ${z.hit_count}</span>`
          : `<span class="tag">未命中</span>`}</td>
      </tr>`;
  }).join('');

  // ---- 预测 vs 实际号码 ----
  const pickRows = Object.keys(zones).map(zk => {
    const z = zones[zk];
    const pnums = (pred.picks || {})[zk] || [];
    const anums = (actual.zones || {})[zk] || [];
    const aset = new Set(anums.map(Number));
    const pHtml = pnums.map(n =>
      `<span class="${aset.has(Number(n)) ? 'num hit' : 'num miss'}">${esc(n)}</span>`
    ).join(' ');
    const aHtml = anums.map(n =>
      `<span class="num actual">${esc(n)}</span>`).join(' ');
    return `
      <div class="rv-zone">
        <div class="rv-zone-k">${esc(z.label || zk)}</div>
        <div class="rv-zone-v">
          <span class="rv-k">预测</span><span class="rv-nums">${pHtml || '—'}</span>
        </div>
        <div class="rv-zone-v">
          <span class="rv-k">实际</span><span class="rv-nums">${aHtml || '—'}</span>
        </div>
      </div>`;
  }).join('');

  // ---- 特征对比 ----
  const featRows = Object.keys(rev.feature_delta || {}).map(zk => {
    const d = rev.feature_delta[zk];
    const items = [];
    // ★ 零 emoji：箭头一律用 v5-icons.js 的 SVG，不用 ←→↑↓ 字符
    const ARROW_UP = 'arrow';
    const push = (label, o) => {
      if (!o) return;
      const dv = o.delta;
      const arrowSvg = dv > 0
        ? `<span class="rv-d up">${iconSvg(ARROW_UP, 11, 'rv-d-i')}${dv}</span>`
        : (dv < 0
          ? `<span class="rv-d down">${iconSvg(ARROW_UP, 11, 'rv-d-i rv-d-flip')}${dv}</span>`
          : `<span class="rv-d">${esc(dv)}</span>`);
      items.push(`<span class="rv-feat"><span class="rv-fk">${esc(label)}</span>
        <span class="mono fs12">${esc(o.predicted)} ${iconSvg('arrow', 11, 'rv-arr')} ${esc(o.actual)}
        ${arrowSvg}</span></span>`);
    };
    push('和值', d.sum); push('奇数', d.odd); push('偶数', d.even);
    push('大', d.big); push('小', d.small); push('连号对', d.consecutive_pairs);
    push('跨度', d.span);
    if (d.zone_dist) {
      items.push(`<span class="rv-feat"><span class="rv-fk">区间分布</span>
        <span class="mono fs12">[${esc((d.zone_dist.predicted || []).join(','))}]
        ${iconSvg('arrow', 11, 'rv-arr')}
        [${esc((d.zone_dist.actual || []).join(','))}]</span></span>`);
    }
    return `<div class="rv-featbox"><div class="rv-zone-k">${esc(zk)}</div>${items.join('')}</div>`;
  }).join('');

  // ---- 归因 ----
  const attrReasons = (attr.reasons || []).map(r => {
    const head = r.type ? esc(r.type === 'position_logic' ? '位置选号逻辑'
      : r.type === 'zone_or_heat' ? '区间 / 冷热判断'
      : (r.zone ? (zones[r.zone] ? zones[r.zone].label : r.zone) : '随机性'))
      : '';
    const finding = r.finding || r.verdict || '';
    const but = r.but || '';
    return `
      <li class="rv-reason">
        <span class="rv-rk">${head}</span>
        <span class="rv-rv">${escE(finding)}</span>
        ${but ? `<span class="rv-rb">${escE(but)}</span>` : ''}
      </li>`;
  }).join('');

  // ---- 建议卡片 ----
  const sugCards = (sugRes.items || []).map(s => {
    const k = SUG_KIND[s.kind] || SUG_KIND.algorithm_logic;
    const st = SUG_STATUS[s.status] || SUG_STATUS.pending;
    const ch = s.change || {};
    const ev = s.evidence || {};
    const chg = [];
    if (ch.summary) chg.push(`<div class="rv-chg-sum">${escE(ch.summary)}</div>`);
    if (ch.formula) {
      chg.push(`<div class="rv-chg-f"><span class="rv-fk">公式 / 条件</span>
        <code class="mono rv-code">${esc(ch.formula)}</code></div>`);
    }
    const w = ch.weights || {};
    if (Object.keys(w).length) {
      chg.push(`<div class="rv-chg-f"><span class="rv-fk">权重</span>
        <span class="mono fs12">${Object.keys(w).map(x =>
          `${esc(x)}=${esc(w[x])}`).join('　')}</span></div>`);
    }
    const p = ch.params || {};
    if (Object.keys(p).length) {
      chg.push(`<div class="rv-chg-f"><span class="rv-fk">参数</span>
        <span class="mono fs12">${Object.keys(p).map(x =>
          `${esc(x)}=${esc(p[x])}`).join('　')}</span></div>`);
    }
    if ((ch.filters || []).length) {
      chg.push(`<div class="rv-chg-f"><span class="rv-fk">筛选条件</span>
        <ul class="rv-filters">${(ch.filters || []).map(f =>
          `<li>${escE(f)}</li>`).join('')}</ul></div>`);
    }
    const obs = (ev.observed || []);
    const evHtml = `
      <div class="rv-ev">
        <div class="rv-chg-f"><span class="rv-fk">来源</span>
          <span class="fs12">${escE(ev.source || '—')}</span></div>
        <div class="rv-chg-f"><span class="rv-fk">样本量</span>
          <span class="mono fs12">${esc(ev.sample_size == null ? '—' : ev.sample_size)}
          ${esc(ev.sample_detail || '')}</span></div>
        <div class="rv-chg-f"><span class="rv-fk">显著性</span>
          <span class="fs12">${escE(ev.significance || '—')}</span></div>
        ${obs.length ? `<div class="rv-chg-f"><span class="rv-fk">观测</span>
          <ul class="rv-filters">${obs.map(o => `<li>${escE(o)}</li>`).join('')}</ul></div>` : ''}
      </div>`;

    const risk = s.risk_text ? `
      <div class="rv-risk">
        <span class="rv-rk">${iconSvg('warning', 13, '')} 风险</span>
        <span class="rv-rv">${escE(s.risk_text)}</span>
      </div>` : '';

    const dis = s.disclaimer ? `
      <div class="rv-dis">
        <span class="rv-rk">${iconSvg('info', 13, '')} 声明</span>
        <span class="rv-rv">${escE(s.disclaimer)}</span>
      </div>` : '';

    const actions = s.status === 'pending' ? `
      <div class="rv-actions">
        <button class="btn ok sm" data-sug-ok="${esc(s.id)}">
          ${iconSvg('check', 13, '')} 同意并写入算法库
        </button>
        <button class="btn danger sm" data-sug-no="${esc(s.id)}">
          ${iconSvg('x', 13, '')} 拒绝
        </button>
        <span class="rv-act-hint">同意后预测流程立即用上这条规则</span>
      </div>`
      : `<div class="rv-actions">
          <span class="fs12 muted">${s.status === 'approved'
            ? `已写入算法库${s.rule_id ? '（规则 #' + esc(s.rule_id) + '）' : ''}`
            : '已拒绝'}${s.reject_reason
            ? `：${escE(s.reject_reason)}` : ''}</span>
        </div>`;

    return `
      <div class="rv-sug" data-sug="${esc(s.id)}">
        <div class="rv-sug-head">
          <span class="rv-sug-title">${escE(s.title)}</span>
          <span class="tag ${k.cls}">${esc(k.label)}</span>
          <span class="tag ${st.cls}">${esc(st.label)}</span>
          <span class="rv-sug-meta fs11 muted mono">
            #${esc(s.id)} · ${esc((s.created_at || '').slice(5, 16))}
          </span>
        </div>
        <div class="rv-sug-body">
          ${chg.join('')}
          ${evHtml}
          ${risk}
          ${dis}
        </div>
        ${actions}
      </div>`;
  }).join('');

  // ---- 汇总数字 ----
  const sugPending = (sugRes.items || []).filter(s => s.status === 'pending').length;

  c.innerHTML = `
    <div class="card">
      <div class="section" style="margin-top:0">
        <div class="section-title">${iconSvg('history', 14, '')} ${esc(rev.game_name)} 第 ${esc(rev.issue)} 期复盘</div>
        <div class="section-desc">
          对比「上次测算」（${esc(pred.method || '—')}，${esc((pred.created_at || '').slice(5, 16))}）
          与实际开奖（${esc(rev.draw_date || '')}）· 依据 ${esc(pred.draw_count || '—')} 期真实数据
        </div>
      </div>
      <div class="rv-sum">
        <div class="rv-stat">
          <div class="rv-stat-v">${esc(hit.total_hit)}<span class="rv-stat-s">/${esc(hit.total_pick)}</span></div>
          <div class="rv-stat-k">命中 / 选号</div>
        </div>
        <div class="rv-stat">
          <div class="rv-stat-v">${esc(hit.hit_rate)}</div>
          <div class="rv-stat-k">命中率</div>
        </div>
        ${pos ? `<div class="rv-stat">
          <div class="rv-stat-v">${esc(pos.accuracy)}</div>
          <div class="rv-stat-k">逐位准确率（基准 ${esc(pos.baseline)}）</div>
        </div>` : ''}
        <div class="rv-stat">
          <div class="rv-stat-v rv-stat-t">${esc(attr.main === 'random_fluctuation'
            ? '随机波动' : '部分偏差')}</div>
          <div class="rv-stat-k">归因主因</div>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="section" style="margin-top:0">
        <div class="section-title">${iconSvg('target', 14, '')} 号码对比</div>
      </div>
      ${pickRows}
    </div>

    <div class="card">
      <div class="section" style="margin-top:0">
        <div class="section-title">${iconSvg('chart', 14, '')} 命中数分布与组合数学基准</div>
        <div class="section-desc">期望命中 = 选号个数 × 每期开出个数 ÷ 号池；P(恰好命中) 来自超几何分布</div>
      </div>
      <table class="rv-table">
        <thead><tr>
          <th>区</th><th>命中号码</th><th>命中数</th><th>随机期望</th><th>P(恰好)</th><th>结论</th>
        </tr></thead>
        <tbody>${hitRows || '<tr><td colspan="6" class="muted">无数据</td></tr>'}</tbody>
      </table>
    </div>

    ${pos ? `<div class="card">
      <div class="section" style="margin-top:0">
        <div class="section-title">${iconSvg('grid4', 14, '')} 逐位准确率</div>
        <div class="section-desc">每位是独立的一次抽签，随机基准 1/${esc(pos.baseline ? Math.round(1 / pos.baseline) : 10)}</div>
      </div>
      <div class="rv-pos">
        ${(pos.positions || []).map(p => `
          <div class="rv-pos-i ${p.hit ? 'ok' : ''}">
            <span class="rv-pos-n">第 ${esc(p.position)} 位</span>
            <span class="mono fs12">${p.predicted == null ? '—' : esc(p.predicted)}
            ${iconSvg(p.hit ? 'check' : 'x', 12, '')} ${p.actual == null ? '—' : esc(p.actual)}</span>
          </div>`).join('')}
      </div>
    </div>` : ''}

    ${featRows ? `<div class="card">
      <div class="section" style="margin-top:0">
        <div class="section-title">${iconSvg('sliders', 14, '')} 特征对比（预测 vs 实际）</div>
      </div>
      ${featRows}
    </div>` : ''}

    <div class="card">
      <div class="section" style="margin-top:0">
        <div class="section-title">${iconSvg('compass', 14, '')} 偏差归因</div>
      </div>
      <div class="rv-attr-main">${escE(attr.main_text || '')}</div>
      <ul class="rv-reasons">${attrReasons || '<li class="muted">无归因明细</li>'}</ul>
      ${attr.note ? `<div class="rv-note">${iconSvg('info', 13, '')} ${escE(attr.note)}</div>` : ''}
    </div>

    <div class="card rv-dis-card">
      <div class="section" style="margin-top:0">
        <div class="section-title">${iconSvg('ban', 14, '')} 诚实性声明</div>
      </div>
      <div class="rv-dis-full">${escE(rev.disclaimer || '')}</div>
    </div>

    <div class="card">
      <div class="section" style="margin-top:0">
        <div class="section-title">${iconSvg('bulb', 14, '')} 算法改进建议</div>
        <div class="section-desc">
          建议**不会自动生效** —— 只有点「同意」才写入算法库并被预测流程使用
          ${sugPending ? `　当前 ${sugPending} 条待审` : ''}
        </div>
        <div class="section-action">
          <button class="btn sm" id="rvGen">${iconSvg('sparkles', 13, '')} 生成新建议</button>
        </div>
      </div>
      ${sugCards || '<div class="empty">还没有建议。点「生成新建议」，系统会基于本次复盘产出可审批的算法改进项。</div>'}
    </div>
  `;

  // ---- 事件绑定 ----
  const gen = $('#rvGen');
  if (gen) gen.onclick = () => genSuggestions(game, c);

  $$('[data-sug-ok]').forEach(b => {
    b.onclick = () => decideSuggestion(b.dataset.sugOk, 'approved', '', c);
  });
  $$('[data-sug-no]').forEach(b => {
    b.onclick = () => decideSuggestion(b.dataset.sugNo, 'rejected', '', c);
  });
}

/* ★ 生成建议（走 AI，失败自动降级到规则化建议） */
async function genSuggestions(game, c) {
  const btn = $('#rvGen');
  if (btn) { btn.disabled = true; btn.textContent = '生成中…'; }
  try {
    const r = await api('/api/lottery/suggestions', {
      method: 'POST', body: { game, use_ai: true },
    });
    if (!r.ok) { toast(r.error || '建议生成失败', 'err'); return; }
    toast(`已生成 ${r.count} 条建议（${r.ai_used ? 'AI 生成' : '规则化保底'}），请逐条审批`, 'ok');
  } catch (e) {
    toast('建议生成失败：' + e.message, 'err');
  } finally {
    if (btn) { btn.disabled = false; btn.innerHTML = iconSvg('sparkles', 13, '') + ' 生成新建议'; }
    renderReview(c);
  }
}

/* ★ 审批：同意 / 拒绝 */
async function decideSuggestion(sid, decision, reason, c) {
  if (decision === 'rejected' && !reason) {
    const r = window.prompt('拒绝原因（可选，会记入审核留痕）：');
    if (r === null) return;
    reason = r || '';
  }
  try {
    const res = await api(`/api/lottery/suggestions/${sid}/decide`, {
      method: 'POST', body: { decision, reason },
    });
    if (decision === 'approved') {
      toast('已同意：规则 #' + res.rule_id + ' 已写入算法库，预测流程立即生效', 'ok');
    } else {
      toast('已拒绝，原因已记录', 'ok');
    }
  } catch (e) {
    toast('审批失败：' + e.message, 'err');
  }
  renderReview(c);
}

// ================================================================
// 初始化
// ================================================================
async function loadGames() {
  try {
    const r = await api('/api/lottery/games');
    S.games = r.items || [];
    if (!S.games.find(g => g.code === S.game)) S.game = S.games[0]?.code || 'ssq';
    const sel = $('#gameSel');
    if (sel) {
      sel.innerHTML = S.games.map(g =>
        `<option value="${g.code}" ${g.code === S.game ? 'selected' : ''}>${esc(g.name)}</option>`).join('');
    }
  } catch (e) {
    toast('玩法列表加载失败：' + e.message, 'err');
  }
}

function syncGameSel() {
  const sel = $('#gameSel');
  if (sel) sel.value = S.game;
}

/* ================================================================
   弹层开关
   ================================================================ */
function closeModal() {
  const m = $('#modal');
  if (m) m.classList.remove('on');
}
function bindModal() {
  const m = $('#modal');
  if (!m) return;
  $$('[data-close]', m).forEach(el => el.onclick = closeModal);
  const x = $('#modalClose');
  if (x) x.onclick = closeModal;
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') closeModal();
  });
}

function init() {
  /* ★ v5 背景层 —— 高清大图 + 蒙版 + 玻璃三件套
     参数和其它模块一致：accent 用模块品牌色（金），scrim 压暗大图。 */
  if (window.V5 && V5.init) {
    V5.init({
      bg: '/assets/bg-lottery.jpg',
      accent: '#E8B04B',
      scrim: 0.34, bright: 0.90, sat: 0.74,
    });
  }
  bindModal();
  paintStaticIcons();
  $$('.nav-i').forEach(b => b.onclick = () => setView(b.dataset.view));
  const sel = $('#gameSel');
  if (sel) sel.onchange = (e) => { S.game = e.target.value; loadView(); };
  const gsel = $('#pGroups');
  if (gsel) gsel.onchange = (e) => { S.groups = parseInt(e.target.value, 10) || 8; };
  loadGames().then(() => {
    syncGameSel();
    loadView();
  });
}

document.addEventListener('DOMContentLoaded', init);
