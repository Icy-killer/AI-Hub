/* ============================================================
   文档美化 · 前端
   ============================================================ */
'use strict';

const S = {
  view: 'upload',
  meta: null,
  taskId: 0,
  files: [],          // 待上传的文件
  uploaded: null,     // 上传后的解析结果
  styleKey: 'business',
  audience: 'leader',
  outFormat: 'pptx',
  antiAi: true,
  // ★ v15 生成设置项
  lengthKey: {},      // {pptx: 'p10', docx: 'w1500', ...}（按格式分别记）
  illusOn: false,
  illusCount: 1,
  illusStyle: 'realistic',
  illusTier: 'swift',
  result: null,       // 生成结果
  reviews: null,      // AI 检验结果
  busy: false,
  // ★ v15 流程示意
  flow: { stage: '', pct: 0, msg: '', done: false, error: '' },
  flowStages: [
    { key: 'upload', label: '上传', desc: '把原始文件传上来' },
    { key: 'parse',  label: '解析', desc: '拆出标题层级、正文、表格、图表数据' },
    { key: 'plan',   label: '选风格', desc: '定配色、字体、版式和汇报逻辑' },
    { key: 'layout', label: '排版', desc: '按目标长度裁内容并计算版面' },
    { key: 'illus',  label: '出图', desc: '本地扩散模型生成配图' },
    { key: 'export', label: '出稿', desc: '写成 PPT / Word / Excel / HTML' },
  ],
  flowLog: [],        // 阶段日志（正在做什么）
  pollTimer: null,
};

const $ = (s, r) => (r || document).querySelector(s);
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
const esc = (s) => String(s == null ? '' : s)
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;').replace(/'/g, '&#39;');

const VIEWS = {
  upload:    { title: '上传材料', sub: 'PPT / Word / Excel / 文字 → 更美观的成品' },
  style:     { title: '选择风格', sub: '6 种预设，配色 / 字体 / 版式都不一样' },
  audience:  { title: '汇报对象', sub: '对象决定内容逻辑，三套提纲完全不同' },
  result:    { title: '生成结果', sub: '分页预览 · 下载' },
  inspect:   { title: 'AI 检验', sub: '逐页截图 → 多模态模型找排版问题' },
  anti:      { title: '反 AI 痕迹', sub: '黑名单清洗 · 改写 · 打分' },
  history:   { title: '历史', sub: '所有生成记录' },
};

// ================================================================
// 工具
// ================================================================
function toast(msg, kind) {
  const el = document.createElement('div');
  el.className = 'db-toast';
  if (kind === 'err') el.style.borderColor = 'var(--ui-err)';
  el.textContent = msg;
  $('#toasts').appendChild(el);
  setTimeout(() => { el.style.opacity = '0'; el.style.transition = 'opacity .3s'; }, 3200);
  setTimeout(() => el.remove(), 3600);
}

async function api(path, opts) {
  const r = await fetch(path, opts);
  const ct = r.headers.get('content-type') || '';
  if (!ct.includes('json')) {
    const t = await r.text();
    throw new Error(t.slice(0, 300) || ('HTTP ' + r.status));
  }
  const j = await r.json();
  if (!r.ok) throw new Error((j.detail || j.error || ('HTTP ' + r.status)));
  return j;
}

function bytes(n) {
  if (!n) return '0 B';
  if (n < 1024) return n + ' B';
  if (n < 1048576) return (n / 1024).toFixed(1) + ' KB';
  return (n / 1048576).toFixed(1) + ' MB';
}

// ================================================================
// 初始化
// ================================================================
async function init() {
  try {
    S.meta = await api('/api/meta');
  } catch (e) {
    $('#content').innerHTML = '<div class="db-note err">读不到服务元信息：' + escE(e.message) + '</div>';
    return;
  }
  renderEnv();
  bindNav();
  paintStaticIcons();
  render();
}

// ---- 环境探测显示 ----
function renderEnv() {
  const env = (S.meta && S.meta.env) || {};
  const ok = (b) => b ? '<span class="ok">' + iconSvg('check', 13) + '</span>' : '<span class="no">' + iconSvg('x', 13) + '</span>';
  const rows = [
    ['渲染器', env.renderer + (env.renderer === 'none' ? '' : '')],
    ['soffice', ok(env.soffice)],
    ['qlmanage', ok(env.qlmanage)],
    ['playwright', ok(env.playwright)],
  ];
  $('#envBox').innerHTML =
    '<b>环境</b><br>' +
    rows.map(r => `${r[0]} ${r[1]}`).join('<br>') +
    (env.note ? '<br><span style="opacity:.8">' + escE(env.note) + '</span>' : '');
}

// ---- 导航 ----
function bindNav() {
  $$('.db-nav .nav-i').forEach(b => {
    b.addEventListener('click', () => {
      $$('.db-nav .nav-i').forEach(x => x.classList.remove('on'));
      b.classList.add('on');
      S.view = b.dataset.view;
      render();
    });
  });
}

function go(view) {
  const b = $$('.db-nav .nav-i').find(x => x.dataset.view === view);
  if (b) b.click();
}

// ================================================================
// 渲染主区
// ================================================================
function render() {
  const v = VIEWS[S.view] || VIEWS.upload;
  $('#topTitle').textContent = v.title;
  $('#topSub').textContent = v.sub;
  const c = $('#content');
  const fn = {
    upload: viewUpload, style: viewStyle, audience: viewAudience,
    result: viewResult, inspect: viewInspect, anti: viewAnti,
    history: viewHistory,
  }[S.view];
  c.innerHTML = fn ? fn() : '';
  bindView();
}

// ================================================================
// ★ v15 流程示意组件
// ================================================================
// 每一步的状态：待处理 / 进行中 / 已完成 / 失败
function flowState(key) {
  const idx = S.flowStages.findIndex(s => s.key === key);
  const cur = S.flowStages.findIndex(s => s.key === S.flow.stage);
  if (S.flow.error && cur >= 0 && idx === cur) return 'failed';
  if (S.flow.done) return 'done';
  if (cur < 0) return idx === 0 ? 'done' : 'todo';
  if (idx < cur) return 'done';
  if (idx === cur) return 'active';
  return 'todo';
}

const FLOW_STATE_LABEL = { todo: '待处理', active: '进行中', done: '已完成', failed: '失败' };

function flowBar() {
  const steps = S.flowStages.map(s => {
    const st = flowState(s.key);
    const icon = st === 'done' ? iconSvg('check', 14)
      : st === 'active' ? iconSvg('dot', 12)
      : st === 'failed' ? iconSvg('x', 13)
      : iconSvg('circle', 12);
    return `
      <div class="db-flowstep ${st}">
        <div class="db-ficon">${icon}</div>
        <div class="db-fname">${esc(s.label)}</div>
        <div class="db-fdesc">${escE(s.desc)}</div>
        <div class="db-fstate">${FLOW_STATE_LABEL[st]}</div>
      </div>`;
  }).join('');
  const pct = Math.max(0, Math.min(100, S.flow.pct || 0));
  const msg = S.flow.error
    ? '<span style="color:var(--ui-err-text)">出错了：' + esc(S.flow.error) + '</span>'
    : (S.flow.msg ? esc(S.flow.msg) : '点击「生成美化成品」开始');
  const log = S.flowLog.length ? `
    <div class="db-stages">
      ${S.flowLog.slice(-6).map(l => `
        <div class="db-stage ${l.st}">
          <span class="db-smark ${l.st === 'active' ? 'db-spin' : ''}">${l.mark}</span>
          <span>${escE(l.text)}</span>
        </div>`).join('')}
    </div>` : '';
  return `
  <div class="db-card db-flowcard">
    <div class="db-flow" id="dbFlow">${steps}</div>
    <div class="db-progress v5-bar"><i class="v5-bar-fill" style="width:${pct}%"></i></div>
    <div class="db-progress-label">
      <span>${msg}</span>
      <span>${pct}%</span>
    </div>
    ${log}
  </div>`;
}

// ================================================================
// ★ v15 生成设置项：篇幅长度 + 追加配图
// ================================================================
function lengthOptions(fmt) {
  const meta = (S.meta && S.meta.length && S.meta.length[fmt]) || null;
  if (!meta) return [];
  return meta.options || [];
}

function currentLengthKey(fmt) {
  if (!S.lengthKey[fmt]) {
    const meta = (S.meta && S.meta.length && S.meta.length[fmt]) || {};
    S.lengthKey[fmt] = meta.default || '';
  }
  return S.lengthKey[fmt];
}

function settingsCard() {
  const fmt = S.outFormat;
  const opts = lengthOptions(fmt);
  const cur = currentLengthKey(fmt);
  const meta = (S.meta && S.meta.length && S.meta.length[fmt]) || {};
  const il = (S.meta && S.meta.illustrations) || {};
  const styles = il.styles || [];
  const counts = il.counts || [];
  const tiers = il.tiers || [];
  const fmtLabel = { pptx: 'PPTX 页数', docx: 'DOCX 字数', xlsx: 'XLSX 数据行', html: 'HTML 章节' }[fmt] || '篇幅';

  const lenSeg = opts.length ? `
    <div class="db-seg" data-seg="length">
      ${opts.map(o => `
        <button class="${o.key === cur ? 'on' : ''}" data-len="${o.key}" data-len-fmt="${fmt}">
          ${esc(o.label)}
        </button>`).join('')}
    </div>` : '';

  return `
  <div class="db-card db-step">
    <div class="db-stepno">${iconSvg('gearfill', 15, '')}</div>
    <h3>生成设置</h3>
    <p class="db-hint">决定成品的**篇幅长度**和**要不要配图**。设置会真的影响产出，
       不是摆设 —— 配图走本机扩散模型（不出网）。</p>

    <div class="db-setrow">
      <div class="db-setlab">篇幅长度</div>
      <div class="db-setbody">
        <div style="font-size:11.5px;color:var(--ui-text-4);margin-bottom:7px">
          当前输出格式：${esc(fmt.toUpperCase())} → ${esc(fmtLabel)}
          ${meta.min ? `（可选范围 ${meta.min}–${meta.max}）` : ''}
        </div>
        ${lenSeg}
        <div class="db-setnote" id="lenNote"></div>
      </div>
    </div>

    <div class="db-setrow">
      <div class="db-setlab">追加配图</div>
      <div class="db-setbody">
        <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
          <label class="db-switch">
            <input type="checkbox" id="chkIllus" ${S.illusOn ? 'checked' : ''}>
            <span class="db-sw-track"></span>
          </label>
          <span style="font-size:13px;color:var(--ui-text-2)">
            ${S.illusOn ? '已开启：每页生成配图' : '关闭：纯文字排版'}
          </span>
        </div>

        <div id="illusBox" style="margin-top:12px;${S.illusOn ? '' : 'display:none'}">
          <div style="font-size:11.5px;color:var(--ui-text-4);margin-bottom:7px">每页配图数量</div>
          <div class="db-seg" data-seg="illusCount">
            ${counts.map(c => `
              <button class="${c.key === S.illusCount ? 'on' : ''}" data-icount="${c.key}">
                ${esc(c.label)}
              </button>`).join('')}
          </div>

          <div style="font-size:11.5px;color:var(--ui-text-4);margin:12px 0 7px">配图风格</div>
          <div class="db-seg" data-seg="illusStyle">
            ${styles.map(s => `
              <button class="${s.key === S.illusStyle ? 'on' : ''}" data-istyle="${s.key}">
                ${esc(s.label)}
              </button>`).join('')}
          </div>

          <div style="font-size:11.5px;color:var(--ui-text-4);margin:12px 0 7px">出图模型</div>
          <div class="db-seg" data-seg="illusTier">
            ${tiers.map(t => `
              <button class="${t.key === S.illusTier ? 'on' : ''}" data-itier="${t.key}">
                ${esc(t.label)}
              </button>`).join('')}
          </div>
        </div>

        <div class="db-setnote">${escE(il.note || '')}</div>
      </div>
    </div>
  </div>`;
}

// ================================================================
// 视图 1：上传
// ================================================================
/* ★ v14（2026-12-02）三步向导：把「上传 + 风格 + 汇报对象」并成一页。
   用户原来要在三个标签间来回跳，还不知道要按什么顺序。
   现在一页里从上到下：① 上传 → ② 风格 → ③ 汇报对象 → 出稿。 */
function viewUpload() {
  const inp = S.meta.inputs || [];
  const _auds = (S.meta && S.meta.audiences) || [];
  const curAud = _auds.find(a => a.key === S.audience) || {};
  return `
  ${flowBar()}

  <div class="db-card">
    <h3>上传原始材料</h3>
    <p class="db-hint">支持 ${inp.join(' / ')}，最大 ${S.meta.max_upload_mb}MB。
       上传后会解析出标题层级、段落、表格和图表数据，保留原语义结构。</p>
    <div class="db-drop" id="drop">
      <div class="db-ico">${iconSvg('upload', 26, '')}</div>
      <div class="db-t">把文件拖到这里，或点击选择</div>
      <div class="db-s">${inp.join(' · ')}</div>
      <input type="file" id="fileInput" multiple accept="${inp.join(',')}">
    </div>
    <div class="db-filelist" id="fileList"></div>
    <div class="db-actions">
      <button class="db-btn primary" id="btnUpload" ${S.files.length ? '' : 'disabled'}>
        解析并上传
      </button>
      <span style="font-size:12px;color:var(--ui-text-3)" id="upHint"></span>
    </div>
  </div>

  ${S.uploaded ? uploadResultCard() : ''}

  <div class="db-card">
    <h3>输出格式</h3>
    <p class="db-hint">可以选与输入相同的格式，也可以交叉输出。选不同的格式时，
       下面的「篇幅长度」会跟着切换成对应的口径（页数 / 字数 / 行数 / 章节数）。</p>
    <div class="db-grid g4" id="fmtGrid">
      ${(S.meta.out_formats || []).map(f => `
        <label class="db-radio" style="padding:9px 12px;border:1px solid var(--ui-line-2);
               border-radius:var(--flat-radius-sm);background:var(--ui-surface-2)">
          <input type="radio" name="ofmt" value="${f.key}" ${f.key === S.outFormat ? 'checked' : ''}>
          <span>${esc(f.name)}</span>
          <span style="margin-left:auto;font-size:10.5px;color:var(--ui-text-4)">.${f.key}</span>
        </label>`).join('')}
    </div>
  </div>

  ${settingsCard()}

  <div class="db-card">
    <h3>反 AI 痕迹</h3>
    <p class="db-hint">开启后会真的改写文字（AI 改写 + 规则二次清洗），
       并给出 0-100 的「AI 味」评分。</p>
    <label class="db-radio">
      <input type="checkbox" id="chkAnti" ${S.antiAi ? 'checked' : ''}>
      <span>执行反 AI 痕迹改写与检测</span>
    </label>
    <div style="margin-top:10px;font-size:11.5px;color:var(--ui-text-3);line-height:1.8">
      黑名单 ${S.meta.anti_ai.jargon_count} 个企业黑话 ·
      ${S.meta.anti_ai.empty_adj_count} 个空洞形容词 ·
      ${S.meta.anti_ai.pattern_count} 条模板句式 ·
      单句上限 ${S.meta.anti_ai.max_sentence_chars} 字
    </div>
  </div>

  <!-- ★ v14：三步向导的第 ② 步：风格（并进本页） -->
  ${S.uploaded ? `
  <div class="db-card db-step">
    <div class="db-stepno">②</div>
    <h3>选视觉风格</h3>
    <p class="db-hint">每种风格的配色、字体、版式参数、图表样式都不同 —— 不是换个主色。</p>
    <div class="db-styles">
      ${((S.meta && S.meta.styles) || []).map(st => `
        <button class="db-style ${st.key === S.styleKey ? 'on' : ''}" data-style="${st.key}">
          <div class="db-sw">
            ${(st.swatches || []).map(c => `<i style="background:${c}"></i>`).join('')}
          </div>
          <div class="db-sinfo">
            <div class="db-sname">${esc(st.name)}</div>
            <div class="db-ssum">${escE(st.summary)}</div>
            <div class="db-stags">
              <span class="db-stag">${esc(st.ratio)}</span>
              <span class="db-stag">${escE(st.font_title)}</span>
              <span class="db-stag">${st.audience_hint === 'leader' ? '偏对领导' :
                   st.audience_hint === 'peer' ? '偏对平级' : '偏对下级'}</span>
            </div>
          </div>
        </button>`).join('')}
    </div>
  </div>

  <!-- ★ v14：三步向导的第 ③ 步：汇报对象 + 出稿 -->
  <div class="db-card db-step">
    <div class="db-stepno">③</div>
    <h3>讲给谁听？</h3>
    <p class="db-hint">★ 对象决定内容逻辑 —— 三套提纲结构完全不同，
       生成时严格按这个顺序，不会增减。</p>
    <div class="db-auds">
      ${((S.meta && S.meta.audiences) || []).map(a => `
        <button class="db-aud ${a.key === S.audience ? 'on' : ''}" data-aud="${a.key}">
          <div class="db-an">${esc(a.name)}</div>
          <div class="db-as">${escE(a.summary)}</div>
          <ol>${(a.sections || []).map(x => `<li>${esc(x.title)}</li>`).join('')}</ol>
          <div class="db-badge">
            ${a.has_gantt ? '含甘特图 · ' : ''}${a.chart_count} 个图表页
          </div>
        </button>`).join('')}
    </div>

    <div class="db-outline-head">${esc(curAud.name || '')} 的提纲</div>
    <div class="db-outline">
      ${(curAud.sections || []).map((x, i) => `
        <div class="db-ol">
          <span class="n">${i + 1}</span>
          <span class="t">${esc(x.title)}</span>
          <span class="k">${esc(x.need)}</span>
        </div>`).join('')}
    </div>

    <div class="db-actions">
      <button class="db-btn primary" id="btnGenerate" ${S.busy ? 'disabled' : ''}>
        ${S.busy ? '生成中…' : iconSvg('sparkle', 14) + ' 生成美化成品'}
      </button>
      <span style="font-size:12px;color:var(--ui-text-3)">
        生成后会逐页截图，再让 AI 检验排版有没有挤、有没有重叠
      </span>
    </div>
  </div>` : ''}`;
}

function uploadResultCard() {
  const u = S.uploaded;
  const st = u.stats || {};
  const statRows = Object.entries(st)
    .filter(([, v]) => typeof v === 'number')
    .map(([k, v]) => `<span class="db-filechip">${esc(k)} <b>${v}</b></span>`).join('');
  return `
  <div class="db-card">
    <h3>${esc(u.title || u.name)}</h3>
    <p class="db-hint">解析完成，下一步选风格和汇报对象。</p>
    <div class="db-filelist">${statRows}
      <span class="db-filechip">${esc(u.name)} · ${bytes(u.size)}</span>
    </div>
    <details style="margin-top:12px">
      <summary style="cursor:pointer;font-size:12.5px;color:var(--ui-text-2)">
        看解析出的结构（标题树 / 正文摘要）
      </summary>
      <div style="margin-top:10px;font-size:12px;color:var(--ui-text-2);line-height:1.75;
                  white-space:pre-wrap;max-height:320px;overflow:auto;
                  background:var(--ui-surface-2);border:1px solid var(--flat-line);
                  border-radius:var(--flat-radius-sm);padding:12px">
${esc((u.preview || '').slice(0, 4000))}
      </div>
    </details>
    <div class="db-actions">
      <span style="font-size:12.5px;color:var(--ui-ok)">✓ 解析完成，继续往下选风格 ↓</span>
    </div>
  </div>`;
}

// ================================================================
// 视图 2：风格
// ================================================================
function viewStyle() {
  const styles = (S.meta && S.meta.styles) || [];
  return `
  <div class="db-card">
    <h3>选择视觉风格</h3>
    <p class="db-hint">每种风格的配色、字体、版式参数、图表样式都不同 —— 不是换个主色。</p>
    <div class="db-styles">
      ${styles.map(s => `
        <button class="db-style ${s.key === S.styleKey ? 'on' : ''}" data-style="${s.key}">
          <div class="db-sw">
            ${(s.swatches || []).map(c => `<i style="background:${c}"></i>`).join('')}
          </div>
          <div class="db-sinfo">
            <div class="db-sname">${esc(s.name)}</div>
            <div class="db-ssum">${escE(s.summary)}</div>
            <div class="db-stags">
              <span class="db-stag">${esc(s.ratio)}</span>
              <span class="db-stag">${escE(s.font_title)}</span>
              <span class="db-stag">${s.audience_hint === 'leader' ? '偏对领导' :
                   s.audience_hint === 'peer' ? '偏对平级' : '偏对下级'}</span>
            </div>
          </div>
        </button>`).join('')}
    </div>
    <div class="db-actions">
      <button class="db-btn primary" id="btnNextAud">下一步：选汇报对象 →</button>
      ${S.uploaded ? '' : '<span style="font-size:12px;color:var(--ui-text-3)">先上传文件才能生成</span>'}
    </div>
  </div>`;
}

// ================================================================
// 视图 3：汇报对象
// ================================================================
function viewAudience() {
  const auds = (S.meta && S.meta.audiences) || [];
  return `
  <div class="db-card">
    <h3>这份材料讲给谁听？</h3>
    <p class="db-hint">★ 对象决定内容逻辑 —— 三套提纲结构完全不同，下面是各自的页面序列，
       生成时严格按这个顺序，不会增减。</p>
    <div class="db-auds">
      ${auds.map(a => `
        <button class="db-aud ${a.key === S.audience ? 'on' : ''}" data-aud="${a.key}">
          <div class="db-an">${esc(a.name)}</div>
          <div class="db-as">${escE(a.summary)}</div>
          <ol>${(a.sections || []).map(s => `<li>${esc(s.title)}</li>`).join('')}</ol>
          <div class="db-badge">
            ${a.has_gantt ? '含甘特图 · ' : ''}${a.chart_count} 个图表页
          </div>
        </button>`).join('')}
    </div>
  </div>

  <div class="db-card">
    <h3>${esc((auds.find(a => a.key === S.audience) || {}).name || '')} 的提纲</h3>
    <p class="db-hint">每一页要回答的问题（AI 会照着这个从原文里找答案，
       找不到就写「原文未提及」，不会编）。</p>
    <div class="db-outline">
      ${(((auds.find(a => a.key === S.audience) || {}).sections) || []).map((s, i) => `
        <div class="db-ol">
          <span class="n">${i + 1}</span>
          <span class="t">${esc(s.title)}</span>
          <span class="k">${esc(s.need)}</span>
        </div>`).join('')}
    </div>
    <div class="db-actions">
      <button class="db-btn primary" id="btnGenerate">${S.busy ? '生成中…' : '生成美化成品'}</button>
      <button class="db-btn" id="btnBackStyle">← 回风格</button>
    </div>
  </div>`;
}

// ================================================================
// 视图 4：结果
// ================================================================
function viewResult() {
  if (!S.result) {
    return `<div class="db-empty"><div class="ico">▤</div>
      还没有生成结果。<br>先上传材料、选风格和汇报对象。</div>`;
  }
  const r = S.result;
  const aa = r.anti_ai || {};
  return `
  <div class="db-card">
    <h3>${escE(r.out_name || '成品')}</h3>
    <p class="db-hint">
      ${esc((S.meta.styles.find(s => s.key === r.style) || {}).name || '')} ·
      ${esc((S.meta.audiences.find(a => a.key === r.audience) || {}).name || '')} ·
      ${r.page_count} 页 · ${bytes(r.out_size)} · ${r.duration_ms} ms
      ${r.ai_used ? ' · <span style="color:var(--ui-ok)">AI 重排</span>'
                 : ' · <span style="color:var(--ui-warn)">规则兜底（AI 不可用）</span>'}
    </p>
    ${r.fallback_reason ? `<div class="db-note warn">AI 重排失败，已用规则兜底：${escE(r.fallback_reason)}</div>` : ''}
    ${r.settings ? `
    <div class="db-note">
      <b>本次生成设置</b> ——
      篇幅：${esc((r.settings.length || {}).label || '默认')}；
      配图：${(r.settings.illustrations || {}).enabled
        ? `${(r.settings.illustrations || {}).generated || 0} 张（${esc((r.settings.illustrations || {}).style_label || '')} · ${esc((r.settings.illustrations || {}).tier_label || '')}）`
        : '未开启'}
      ${(r.settings.illustrations || {}).degraded
        ? `<br><span style="color:var(--ui-warn-text)">配图降级：${escE((r.settings.illustrations || {}).note || '')}</span>`
        : ''}
    </div>` : ''}
    <div class="db-actions">
      <a class="db-btn primary" href="${r.download_url}" download>下载 ${esc(r.out_format.toUpperCase())}</a>
      ${r.out_format === 'html' ? `<a class="db-btn" href="/api/preview?task_id=${r.task_id}" target="_blank">在线预览</a>` : ''}
      <button class="db-btn" id="btnToInspect">让 AI 检验 →</button>
      <button class="db-btn" id="btnRegen">重新生成</button>
    </div>
  </div>

  ${r.audit ? (() => {
    const au = r.audit;
    const bad = (au.out_of_bounds || 0) + (au.overlaps || 0) + (au.text_overflow || 0);
    return `
  <div class="db-card" style="border-color:${bad ? 'rgba(190,59,50,.32)' : 'rgba(11,129,89,.28)'}">
    <h3>版面验收 ${au.pass ? '· 通过 ' + iconSvg('checkcircle', 14) : '· 发现问题 ' + iconSvg('warning', 14)}</h3>
    <p class="db-hint">
      输出前自动做的几何检查 ——
      出界 <b>${au.out_of_bounds || 0}</b> 处 ·
      元素重叠 <b>${au.overlaps || 0}</b> 处 ·
      文字溢出 <b>${au.text_overflow || 0}</b> 处
      ${bad ? '（出界＝文字/图形超出画布；重叠＝两个内容块压在一起）' : '（都在画布内且互不重叠）'}
    </p>
    ${(au.issues || []).length ? `<div class="db-hits" style="margin-top:10px">
      ${au.issues.map(i => `<span class="db-hit">
        第 ${i.slide} 页${(i.out_of_bounds || []).length ? ' · 出界 ' + i.out_of_bounds.length + ' 处' : ''}${(i.overlaps || []).length ? ' · 重叠 ' + i.overlaps.length + ' 处' : ''}${(i.text_overflow || []).length ? ' · 文字溢出 ' + i.text_overflow.length + ' 处' : ''}
      </span>`).join('')}
    </div>` : ''}
    ${bad ? `<div class="db-note warn" style="margin-top:10px">
      这些是**生成时**就存在的问题，不是显示问题。
      建议调短该页文字 / 减少元素密度，或换用「网页视觉稿」路径重出。
    </div>` : ''}
  </div>`;
  })() : ''}

  ${aa.enabled ? `
  <div class="db-card">
    <h3>反 AI 痕迹</h3>
    <div class="db-score">
      <div class="db-num ${aa.score >= 85 ? '' : aa.score >= 70 ? 'mid' : 'low'}">${aa.score}</div>
      <div class="db-meta">
        <div class="t">AI 味评分（0-100，越高越像人写的）</div>
        <div class="s">已改写 ${aa.rewrite_count} 处${(aa.hits || []).length ? '，命中 ' + aa.hits.length + ' 类问题' : '，未命中黑名单'}</div>
        <div class="db-bar"><i style="width:${aa.score}%"></i></div>
      </div>
    </div>
    ${(aa.hits || []).length ? `<div class="db-hits">
      ${aa.hits.slice(0, 24).map(h => `<span class="db-hit">${esc(h.word || h.find || '')}
        ${h.advice ? `<span class="adv">${escE(h.advice)}</span>` : ''}</span>`).join('')}
    </div>` : ''}
    ${(aa.rewrites || []).length ? `
      <div style="margin-top:14px">
        <div style="font-size:12.5px;color:var(--ui-text-2);margin-bottom:9px">改写前后对比</div>
        ${aa.rewrites.slice(0, 4).map(w => `
          <div class="db-diff" style="margin-bottom:10px">
            <div class="db-diffbox before"><div class="lbl">改写前</div>${esc(w.before)}</div>
            <div class="db-diffbox after"><div class="lbl">改写后</div>${esc(w.after)}</div>
          </div>`).join('')}
      </div>` : ''}
  </div>` : ''}

  <div class="db-card">
    <h3>页面预览</h3>
    <p class="db-hint">按对象重组后的 ${r.page_count} 页内容。点右侧看逐页细节。</p>
    <div class="db-result">
      <div class="db-pages">
        ${(r.pages || []).map((p, i) => `
          <div class="db-page" data-page="${i}">
            <div class="db-pmeta">
              <span class="db-pnum">${i + 1}</span>
              <span class="db-pname">${esc(p.title || '')}</span>
            </div>
            <div style="padding:8px 9px;font-size:10.5px;color:var(--ui-text-4)">
              ${esc((p.kind || ''))}
            </div>
          </div>`).join('')}
      </div>
      <div id="pageDetail"></div>
    </div>
  </div>`;
}

// ================================================================
// 视图 5：AI 检验
// ================================================================
function viewInspect() {
  const rv = S.reviews;
  if (!rv) {
    return `
    <div class="db-card">
      <h3>AI 追加检验</h3>
      <p class="db-hint">流程：渲染成逐页图片 → 多模态模型逐张看 → 列出排版问题 + 建议修法。</p>
      <div class="db-note">
        检验的是**真实渲染结果**（macOS qlmanage 逐页渲染 PPTX），
        所以「文字相互挤占」这类问题只有真图才看得出来。
      </div>
      <div class="db-actions">
        <button class="db-btn primary" id="btnInspect">开始检验</button>
        <button class="db-btn" id="btnInspectNoAI">只渲染截图，不调 AI</button>
      </div>
    </div>`;
  }
  const total = rv.total_issues || 0;
  return `
  <div class="db-card">
    <h3>检验结果</h3>
    <p class="db-hint">
      渲染器 ${esc(rv.renderer || '-')} ·
      ${(rv.results || []).length} 页 ·
      共 ${total} 个问题 ·
      ${rv.duration_ms || 0} ms
    </p>
    ${rv.degraded ? `<div class="db-note warn">${escE(rv.note)}</div>` : ''}
    ${rv.note && !rv.degraded ? `<div class="db-note">${escE(rv.note)}</div>` : ''}
    <div class="db-actions">
      <button class="db-btn" id="btnInspect">重新检验</button>
    </div>
  </div>

  ${(rv.results || []).map(pg => `
    <div class="db-review">
      <div class="db-rhead">
        <span class="db-rn">第 ${pg.page_index} 页 · ${escE(pg.page_title || '')}</span>
        <span class="db-rbadge ${esc(pg.status)}">${esc(pg.status)}</span>
        ${pg.ai_used ? '<span class="db-rbadge ok">AI 看过了</span>' : ''}
        <span class="db-rsum">${escE(pg.verdict || '')}</span>
      </div>
      <div class="db-rbody">
        ${pg.thumb_path || pg.shot_path ? `
          <div class="db-rshot">
            <img src="${esc(pg.shot_path || pg.thumb_path)}" alt="第 ${pg.page_index} 页">
            ${(pg.issues || []).map(it => {
              const b = it.box || {};
              if (!b.w || !b.h) return '';
              const cls = it.severity === 'high' ? '' : it.severity === 'medium' ? 'med' : 'low';
              return `<div class="db-box ${cls}" style="left:${b.x * 100}%;top:${b.y * 100}%;
                      width:${b.w * 100}%;height:${b.h * 100}%"></div>`;
            }).join('')}
          </div>` : '<div class="db-rshot" style="padding:24px;text-align:center;color:var(--ui-text-4);font-size:12px">无截图</div>'}
        <div class="db-rissues">
          ${(pg.issues || []).length ? (pg.issues || []).map(it => `
            <div class="db-iss ${esc(it.severity || '')}">
              <div class="db-ip">
                <span class="db-icat">${esc(it.category || '')}</span>
                <span style="opacity:.7;font-size:10.5px">${esc(it.severity || '')}</span>
                ${esc(it.problem || '')}
              </div>
              ${it.fix ? `<div class="db-if"><b>建议改法：</b>${escE(it.fix)}</div>` : ''}
            </div>`).join('') :
            '<div style="font-size:12.5px;color:var(--ui-text-3)">这页没发现排版问题。</div>'}
          ${pg.error ? `<div class="db-iss"><div class="db-ip">${esc(pg.error)}</div></div>` : ''}
        </div>
      </div>
    </div>`).join('')}`;
}

// ================================================================
// 视图 6：反 AI 味（单独试）
// ================================================================
function viewAnti() {
  const a = (S.meta && S.meta.anti_ai) || {};
  return `
  <div class="db-card">
    <h3>反 AI 痕迹 · 试一试</h3>
    <p class="db-hint">贴一段 AI 写的文字，看检测报告和改写效果。</p>
    <textarea class="db-textarea" id="antiText" placeholder="例如：我们希望通过赋能团队，打通闭环，进一步聚焦发力，实现业务的全方位多维度提升。"></textarea>
    <div class="db-actions">
      <button class="db-btn primary" id="btnAntiCheck">检测并改写</button>
      <button class="db-btn" id="btnAntiSample">用示例</button>
    </div>
  </div>

  <div class="db-card">
    <h3>规则清单</h3>
    <p class="db-hint">改写是真的在做，不只是标出来。</p>
    <div style="font-size:12.5px;color:var(--ui-text-2);line-height:1.9">
      <div style="margin-bottom:10px">
        <b>禁用词（${a.jargon_count}）</b>：
        ${(a.sample_jargon || []).map(x => `<span class="db-filechip">${esc(x[0])} → ${esc(x[1])}</span>`).join(' ')}
      </div>
      <div style="margin-bottom:10px">
        <b>空洞形容词（${a.empty_adj_count}）</b>：显著、全面、深刻、极大、充分、大力、卓有成效、成效显著、效果明显…
      </div>
      <div style="margin-bottom:10px">
        <b>模板句式（${a.pattern_count}）</b>：不仅…而且… / 通过…从而… / 具有…性 / 进一步+动词 /
        对…进行… / 值得注意的… / 首先·其次·最后 / 一是·二是·三是
      </div>
      <div>
        <b>长度约束</b>：单句 ≤ ${a.max_sentence_chars} 字，单段 ≤ ${a.max_para_chars} 字，
        超了自动断句／拆段。
      </div>
    </div>
  </div>

  <div id="antiResult"></div>`;
}

// ================================================================
// 视图 7：历史
// ================================================================
function viewHistory() {
  return `
  <div class="db-card">
    <h3>历史记录</h3>
    <p class="db-hint" id="histHint">加载中…</p>
    <table class="db-hist" id="histTable"></table>
  </div>`;
}

// ================================================================
// 事件绑定
// ================================================================
function bindView() {
  // ---- 上传 ----
  const drop = $('#drop');
  if (drop) {
    const input = $('#fileInput');
    drop.addEventListener('click', () => input.click());
    input.addEventListener('change', () => { addFiles(Array.from(input.files)); input.value = ''; });
    ['dragenter', 'dragover'].forEach(ev =>
      drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add('over'); }));
    ['dragleave', 'drop'].forEach(ev =>
      drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove('over'); }));
    drop.addEventListener('drop', e => {
      addFiles(Array.from((e.dataTransfer || {}).files || []));
    });
  }
  const bu = $('#btnUpload');
  if (bu) bu.addEventListener('click', doUpload);
  const bn = $('#btnNextStyle');
  if (bn) bn.addEventListener('click', () => go('style'));

  // ---- 输出格式 ----
  $$('input[name=ofmt]').forEach(r => r.addEventListener('change', () => {
    S.outFormat = r.value;
    render();          // 篇幅长度口径跟着格式变 → 重画
  }));
  const ca = $('#chkAnti');
  if (ca) ca.addEventListener('change', () => { S.antiAi = ca.checked; });

  // ---- ★ v15 生成设置项 ----
  $$('[data-len]').forEach(b => b.addEventListener('click', () => {
    S.lengthKey[b.dataset.lenFmt] = b.dataset.len;
    updateLenNote();
    $$('[data-len]').forEach(x => x.classList.toggle('on', x === b));
  }));
  $$('[data-icount]').forEach(b => b.addEventListener('click', () => {
    S.illusCount = Number(b.dataset.icount);
    $$('[data-icount]').forEach(x => x.classList.toggle('on', x === b));
  }));
  $$('[data-istyle]').forEach(b => b.addEventListener('click', () => {
    S.illusStyle = b.dataset.istyle;
    $$('[data-istyle]').forEach(x => x.classList.toggle('on', x === b));
  }));
  $$('[data-itier]').forEach(b => b.addEventListener('click', () => {
    S.illusTier = b.dataset.itier;
    $$('[data-itier]').forEach(x => x.classList.toggle('on', x === b));
  }));
  const ci = $('#chkIllus');
  if (ci) ci.addEventListener('change', () => {
    S.illusOn = ci.checked;
    const box = $('#illusBox');
    if (box) box.style.display = S.illusOn ? '' : 'none';
    const lab = ci.parentElement && ci.parentElement.nextElementSibling;
    if (lab) lab.textContent = S.illusOn ? '已开启：每页生成配图' : '关闭：纯文字排版';
  });
  updateLenNote();

  // ---- 风格 ----
  $$('[data-style]').forEach(b => b.addEventListener('click', () => {
    S.styleKey = b.dataset.style;
    render();
  }));
  const bns = $('#btnNextAud');
  if (bns) bns.addEventListener('click', () => go('audience'));

  // ---- 对象 ----
  $$('[data-aud]').forEach(b => b.addEventListener('click', () => {
    S.audience = b.dataset.aud;
    render();
  }));
  const bbs = $('#btnBackStyle');
  if (bbs) bbs.addEventListener('click', () => go('style'));
  const bg = $('#btnGenerate');
  if (bg) bg.addEventListener('click', doGenerate);

  // ---- 结果 ----
  const bt = $('#btnToInspect');
  if (bt) bt.addEventListener('click', () => go('inspect'));
  const br = $('#btnRegen');
  if (br) br.addEventListener('click', doGenerate);
  $$('[data-page]').forEach(d => d.addEventListener('click', () => {
    const p = (S.result.pages || [])[Number(d.dataset.page)];
    $('#pageDetail').innerHTML = pageDetail(p);
  }));

  // ---- 检验 ----
  const bi = $('#btnInspect');
  if (bi) bi.addEventListener('click', () => doInspect(true));
  const bin = $('#btnInspectNoAI');
  if (bin) bin.addEventListener('click', () => doInspect(false));

  // ---- 反 AI ----
  const bac = $('#btnAntiCheck');
  if (bac) bac.addEventListener('click', doAntiCheck);
  const bas = $('#btnAntiSample');
  if (bas) bas.addEventListener('click', () => {
    $('#antiText').value = '我们希望通过赋能团队，打通闭环，进一步聚焦发力，实现业务的全方位多维度提升。' +
      '首先，我们要认识到当前形式严峻。其次，必须通过抓手落实责任。最后，全面提升响应速度。';
  });

  // ---- 历史 ----
  if ($('#histTable')) loadHistory();
}

function pageDetail(p) {
  if (!p) return '';
  let html = `<div class="db-pcard"><h4>${esc(p.title || '')}</h4>`;
  if (p.lead) html += `<div class="db-lead">${esc(p.lead)}</div>`;
  if ((p.kpis || []).length) {
    html += '<div class="db-kpis">' + p.kpis.map(k =>
      `<div class="db-kpi"><div class="n">${esc(k.name || '')}</div>
       <div class="v">${esc(k.value || '')}</div></div>`).join('') + '</div>';
  }
  if ((p.bullets || []).length) {
    html += '<ul>' + p.bullets.map(b =>
      `<li><b>${esc(b.head || '')}</b> ${escE(b.text || '')}</li>`).join('') + '</ul>';
  }
  if (p.table) {
    html += '<table><thead><tr>' + p.table.header.map(h => `<th>${esc(h)}</th>`).join('') +
      '</tr></thead><tbody>' + p.table.rows.map(r =>
        '<tr>' + p.table.header.map((_, i) => `<td>${esc(r[i] || '')}</td>`).join('') + '</tr>'
      ).join('') + '</tbody></table>';
  }
  if ((p.gantt || []).length) {
    html += '<ul>' + p.gantt.map(g =>
      `<li>${esc(g.task || '')} — ${esc(g.owner || '')}（T${g.start}-T${g.end}）</li>`).join('') + '</ul>';
  }
  if ((p.steps || []).length) {
    html += '<ul>' + p.steps.map(s =>
      `<li>${s.no}. ${escE(s.text || '')} <span style="opacity:.7">→ ${esc(s.output || '')}</span></li>`
    ).join('') + '</ul>';
  }
  if (p.rules) {
    html += '<ul>' + (p.rules.allow || []).map(x => `<li>✓ ${esc(x)}</li>`).join('') +
      (p.rules.forbid || []).map(x => `<li>✕ ${esc(x)}</li>`).join('') + '</ul>';
  }
  if (p.example) {
    html += `<div style="margin-top:8px;font-size:11.5px;color:var(--ui-text-4)">原文：${esc(p.example.before || '')}</div>
             <div style="font-size:11.5px;color:var(--ui-text-2)">建议：${esc(p.example.after || '')}</div>`;
  }
  return html + '</div>';
}

// ================================================================
// ★ v15 篇幅长度说明（告诉用户「选这个会得到多少」）
// ================================================================
function updateLenNote() {
  const el = $('#lenNote');
  if (!el) return;
  const fmt = S.outFormat;
  const key = currentLengthKey(fmt);
  const meta = (S.meta && S.meta.length && S.meta.length[fmt]) || {};
  const opt = (meta.options || []).find(o => o.key === key);
  if (!opt) { el.textContent = ''; return; }
  const fmtLabel = { pptx: '页', docx: '字', xlsx: '数据行', html: '章' }[fmt] || '个单位';
  let txt = `当前：${opt.label}`;
  if (fmt === 'pptx') txt += ` —— 生成约 ${opt.key.replace('p', '')} 页（提纲不足时按实际页数出稿）`;
  else if (fmt === 'docx') txt += ' —— 正文按字数区间裁剪，超出的部分会截断（不编内容）';
  else if (fmt === 'xlsx') txt += ' —— 表格数据行按此上限裁剪';
  else if (fmt === 'html') txt += ' —— 每个 section 一章';
  txt += `（合法范围 ${meta.min}–${meta.max} ${fmtLabel}）`;
  el.textContent = txt;
}

// ================================================================
// 动作
// ================================================================
function addFiles(fs) {
  fs.forEach(f => {
    if (!S.files.find(x => x.name === f.name && x.size === f.size)) S.files.push(f);
  });
  renderFileList();
  const bu = $('#btnUpload');
  if (bu) bu.disabled = !S.files.length;
}

function renderFileList() {
  const el = $('#fileList');
  if (!el) return;
  el.innerHTML = S.files.map((f, i) =>
    `<span class="db-filechip">${iconSvg('file', 12, '')} ${esc(f.name)} · ${bytes(f.size)}
      <span class="x" data-fx="${i}">${iconSvg('x', 11, '')}</span></span>`).join('');
  $$('[data-fx]').forEach(x => x.addEventListener('click', () => {
    S.files.splice(Number(x.dataset.fx), 1);
    renderFileList();
    const bu = $('#btnUpload');
    if (bu) bu.disabled = !S.files.length;
  }));
}

async function doUpload() {
  if (!S.files.length) return;
  const btn = $('#btnUpload');
  btn.disabled = true;
  btn.innerHTML = '<span class="db-spin"></span> 解析中…';
  // ★ v15 流程示意：上传阶段点亮
  S.flow = { stage: 'upload', pct: 6, msg: '上传并解析中…', done: false, error: '' };
  S.flowLog = [{ st: 'active', mark: '●', text: '上传文件并解析结构' }];
  render();
  try {
    const fd = new FormData();
    fd.append('file', S.files[0]);
    fd.append('audience', S.audience);
    fd.append('style_key', S.styleKey);
    fd.append('out_format', S.outFormat);
    const j = await api('/api/upload', { method: 'POST', body: fd });
    S.taskId = j.task_id;
    S.uploaded = j.source;
    if (j.out_format) S.outFormat = j.out_format;
    S.flow = { stage: 'parse', pct: 15,
                msg: `解析完成：${j.source.title || j.source.name}`, done: false, error: '' };
    S.flowLog = [
      { st: 'done', mark: '✓', text: '上传完成：' + (j.source.name || '') },
      { st: 'done', mark: '✓', text: '解析完成：' + (j.source.title || j.source.name) },
    ];
    toast('解析完成：' + (j.source.title || j.source.name));
    render();
  } catch (e) {
    S.flow = { stage: 'upload', pct: 100, msg: '', done: false, error: e.message };
    S.flowLog.push({ st: 'done', mark: '✕', text: '上传失败：' + e.message });
    toast('上传失败：' + e.message, 'err');
    render();
    btn.disabled = false;
    btn.textContent = '解析并上传';
  }
}

async function doGenerate() {
  if (!S.taskId) { toast('先上传文件', 'err'); go('upload'); return; }
  const btn = $('#btnGenerate');
  if (btn) { btn.disabled = true; btn.innerHTML = '<span class="db-spin"></span> 生成中…'; }
  S.busy = true;
  // ★ v15 流程示意：重置进度 + 阶段日志
  S.flow = { stage: 'plan', pct: 8, msg: '准备开始…', done: false, error: '' };
  S.flowLog = [{ st: 'active', mark: '●', text: '开始生成：按设置排版' }];
  render();
  startPolling();
  try {
    const j = await api('/api/generate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        task_id: S.taskId, style_key: S.styleKey, audience: S.audience,
        out_format: S.outFormat, anti_ai: S.antiAi,
        settings: {
          length: currentLengthKey(S.outFormat),
          illustrations: {
            enabled: S.illusOn,
            count: S.illusCount,
            style: S.illusStyle,
            tier: S.illusTier,
          },
        },
      }),
    });
    S.result = j;
    stopPolling();
    S.flow = { stage: 'export', pct: 100, msg: `完成：${j.page_count} 页`, done: true, error: '' };
    const ill = (j.settings && j.settings.illustrations) || {};
    let msg = '生成完成：' + j.page_count + ' 页';
    if (ill.enabled) {
      msg += ill.degraded
        ? `；配图 ${ill.generated} 张（${ill.note || '部分降级'}）`
        : `；配图 ${ill.generated} 张`;
    }
    toast(msg);
    go('result');
  } catch (e) {
    stopPolling();
    S.flow = { stage: S.flow.stage || 'export', pct: 100, msg: '', done: false, error: e.message };
    S.flowLog.push({ st: 'done', mark: '✕', text: '失败：' + e.message });
    toast('生成失败：' + e.message, 'err');
    if (btn) { btn.disabled = false; btn.innerHTML = iconSvg('sparkle', 14) + ' 生成美化成品'; }
    render();
  }
  S.busy = false;
}

// ★ v15：轮询后端进度，把「现在到哪一步了」实时画出来
function startPolling() {
  stopPolling();
  S.pollTimer = setInterval(pollProgress, 1200);
}
function stopPolling() {
  if (S.pollTimer) { clearInterval(S.pollTimer); S.pollTimer = null; }
}
async function pollProgress() {
  if (!S.taskId) return;
  try {
    const j = await api('/api/progress?task_id=' + S.taskId);
    const p = j.progress || {};
    if (p.stage) S.flow.stage = p.stage;
    if (typeof p.pct === 'number') S.flow.pct = p.pct;
    if (p.msg) S.flow.msg = p.msg;
    if (p.error) S.flow.error = p.error;
    if (p.done) { S.flow.done = true; S.flow.pct = 100; }
    // 只重画流程条，别整页重画（会打断用户操作）
    const card = document.querySelector('.db-flowcard');
    if (card) {
      const tmp = document.createElement('div');
      tmp.innerHTML = flowBar();
      card.replaceWith(tmp.firstElementChild);
    }
  } catch (e) { /* 轮询失败不打扰用户 */ }
}

async function doInspect(useAi) {
  if (!S.taskId) { toast('先上传并生成', 'err'); return; }
  const btn = $('#btnInspect');
  if (btn) { btn.disabled = true; btn.innerHTML = '<span class="db-spin"></span> 检验中…'; }
  try {
    const j = await api('/api/inspect', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ task_id: S.taskId, use_ai: useAi }),
    });
    S.reviews = j;
    if (j.degraded) toast('已降级为结构校验（见说明）', 'err');
    else toast('检验完成：' + j.total_issues + ' 个问题');
    render();
  } catch (e) {
    toast('检验失败：' + e.message, 'err');
    if (btn) { btn.disabled = false; btn.textContent = '开始检验'; }
  }
}

async function doAntiCheck() {
  const text = ($('#antiText') || {}).value || '';
  if (!text.trim()) { toast('先贴一段文字', 'err'); return; }
  const btn = $('#btnAntiCheck');
  btn.disabled = true;
  btn.innerHTML = '<span class="db-spin"></span> 处理中…';
  try {
    const j = await api('/api/anti-ai/check', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text, audience: S.audience, rewrite: true }),
    });
    const cls = j.score >= 85 ? '' : j.score >= 70 ? 'mid' : 'low';
    let html = `
      <div class="db-card">
        <h3>检测报告</h3>
        <div class="db-score">
          <div class="db-num ${cls}">${j.score}</div>
          <div class="db-meta">
            <div class="t">AI 味评分（改写前）</div>
            <div class="s">${j.ai_used ? 'AI 改写 + 规则二次清洗' : '规则清洗（AI 不可用）'}</div>
            <div class="db-bar"><i style="width:${j.score}%"></i></div>
          </div>
          ${j.score_after != null ? `
          <div style="text-align:right">
            <div style="font-size:10.5px;color:var(--ui-text-3)">改写后</div>
            <div class="db-num ${j.score_after >= 85 ? '' : j.score_after >= 70 ? 'mid' : 'low'}"
                 style="font-size:30px">${j.score_after}</div>
          </div>` : ''}
        </div>
        ${(j.hits || []).length ? `<div class="db-hits">${j.hits.map(h =>
          `<span class="db-hit">${esc(h.word || '')}${h.advice ?
            `<span class="adv">${escE(h.advice)}</span>` : ''}</span>`).join('')}</div>` : ''}
      </div>`;
    if (j.after != null) {
      html += `<div class="db-card">
        <h3>改写前后</h3>
        <div class="db-diff">
          <div class="db-diffbox before"><div class="lbl">改写前</div>${esc(j.before)}</div>
          <div class="db-diffbox after"><div class="lbl">改写后</div>${esc(j.after)}</div>
        </div>
      </div>`;
    }
    $('#antiResult').innerHTML = html;
  } catch (e) {
    toast('检测失败：' + e.message, 'err');
  }
  btn.disabled = false;
  btn.textContent = '检测并改写';
}

async function loadHistory() {
  const t = $('#histTable');
  try {
    const j = await api('/api/tasks?limit=60');
    const items = j.items || [];
    $('#histHint').textContent = `共 ${items.length} 条记录`;
    if (!items.length) {
      t.innerHTML = '<tr><td style="text-align:center;padding:26px;color:var(--ui-text-4)">还没有记录</td></tr>';
      return;
    }
    t.innerHTML = '<thead><tr><th>标题</th><th>格式</th><th>风格</th><th>对象</th>' +
      '<th>状态</th><th>大小</th><th>时间</th><th></th></tr></thead><tbody>' +
      items.map(it => `<tr>
        <td class="db-title">${esc(it.title || it.source_name || '-')}</td>
        <td>${esc(it.out_format || '-')}</td>
        <td>${esc((S.meta.styles.find(s => s.key === it.style_key) || {}).name || it.style_key)}</td>
        <td>${esc((S.meta.audiences.find(a => a.key === it.audience) || {}).name || it.audience)}</td>
        <td><span class="db-st ${esc(it.status)}">${esc(it.status)}</span></td>
        <td>${bytes(it.out_size)}</td>
        <td>${esc((it.created_at || '').slice(5, 16))}</td>
        <td><a href="/api/download?task_id=${it.id}" class="db-btn" style="padding:4px 10px;font-size:11.5px">下载</a></td>
      </tr>`).join('') + '</tbody>';
  } catch (e) {
    t.innerHTML = `<tr><td colspan="8" style="color:var(--ui-err)">${escE(e.message)}</td></tr>`;
  }
}

// ================================================================
document.addEventListener('DOMContentLoaded', init);
