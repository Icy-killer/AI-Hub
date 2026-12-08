/* 手写模拟器 · Web 前端 */
'use strict';

/* $ 返回元素；不存在时返回一个「空壳」代理，任何属性写入都被忽略，
   避免一个缺失的 DOM 节点直接把整个 boot 打断（v5 改版期间踩过）。 */
const NOOP_TARGET = {
  value: '', textContent: '', innerHTML: '', checked: false, files: [],
  className: '', style: { setProperty() {}, removeProperty() {} },
  dataset: {}, src: '', disabled: false,
  classList: { add() {}, remove() {}, contains: () => false, toggle() {} },
  addEventListener() {}, removeEventListener() {},
  appendChild(c) { return c; }, append() {}, remove() {}, focus() {}, click() {},
  querySelector() { return null; }, querySelectorAll() { return []; },
  getBoundingClientRect: () => ({ left: 0, top: 0, width: 0, height: 0 }),
};
const $ = (id) => document.getElementById(id) || NOOP_TARGET;
const $$ = (id) => Array.from(document.querySelectorAll(id));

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
   ★ 扁平单色图标（替掉 emoji 的 Apple 立体渲染）
   ---------------------------------------------------------------
   静态 HTML 用 `data-icon="key"` 占位 → paintStaticIcons() 统一填。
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
const api = {
  async get(url) {
    const r = await fetch(url);
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
    return r.json();
  },
  async post(url, body) {
    const r = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
    return r;
  },
};

/* 标点分类 → 该落在字框的哪个角。与 engine/punct_position.py 保持一致。 */
const PUNCT_CLASS = {
  '，。、；：,.;:': 'lower_left',
  '”’"\'': 'upper_right',
  '《》（）〈〉〔〕［］【】〖〗“': 'upper_left',
  '—…·～～-~': 'middle',
};
const PUNCT_OFFSET = {
  lower_left: 0.10,
  upper_right: -0.13,
  upper_left: -0.13,
  middle: 0,
};

function punctClass(ch) {
  for (const [chars, cls] of Object.entries(PUNCT_CLASS)) {
    if (chars.includes(ch)) return cls;
  }
  return '';
}

/** 把标点包成 span，便于按类别微调位置。 */
function wrapPunct(text) {
  let out = '';
  for (const ch of text) {
    const cls = punctClass(ch);
    if (!cls) { out += escapeHtml(ch); continue; }
    out += `<span class="hw-punct hw-punct-${cls}" data-punct="${escapeHtml(ch)}">${escapeHtml(ch)}</span>`;
  }
  return out;
}

/** 字体库预览用的样例句：覆盖四类标点。 */
const GALLERY_SAMPLE = '今天写完了吗，他说：「好。」';


const state = {
  fonts: [],
  fontPath: '',
  papers: [],
  page: 0,
  pages: 1,
  seed: null,
  busy: false,
  presets: loadPresets(),
  guides: [],
  /* ★★ 忙时不再丢弃渲染请求，而是记下「还有一次要跑」 */
  pendingRender: false,
  /* ★ 字体库弹窗是否打开 */
  galleryOpen: false,
  /* ★ 字体网格键盘导航游标（-1 = 无） */
  galleryCursor: -1,
};

const SHEETS = {
  A4: { w: 210, h: 297 },
  A3: { w: 297, h: 420 },
  B5: { w: 176, h: 250 },
};

//: The presets.  ``tilt`` is the per-character lean, in the slider's
//: 0..60 units; the rest are the other effect sliders.
const PRESET_DEFS = [
  {
    name: '工整', pos: 4, stroke: 6, size: 3, tilt: 4, miswrite: 0,
    inertia: 10, pressure: 25, drift: 1, bleed: 8, width: 12, sinking: 15,
    curve: 1, flick: 0, form: 2,
  },
  {
    name: '自然', pos: 18, stroke: 22, size: 10, tilt: 18, miswrite: 0,
    inertia: 25, pressure: 45, drift: 4, bleed: 18, width: 22, sinking: 28,
    curve: 3, flick: 2, form: 5,
  },
  {
    name: '随手', pos: 30, stroke: 34, size: 16, tilt: 28, miswrite: 1,
    inertia: 40, pressure: 55, drift: 6, bleed: 25, width: 30, sinking: 35,
    curve: 5, flick: 3, form: 8,
  },
  {
    name: '潦草', pos: 45, stroke: 48, size: 24, tilt: 38, miswrite: 3,
    inertia: 58, pressure: 62, drift: 9, bleed: 32, width: 38, sinking: 42,
    curve: 7, flick: 5, form: 13,
  },
  {
    name: '狂草', pos: 65, stroke: 66, size: 34, tilt: 50, miswrite: 6,
    inertia: 78, pressure: 70, drift: 13, bleed: 40, width: 48, sinking: 50,
    curve: 10, flick: 8, form: 20,
  },
];

/* ---------------------------------------------------------------- utils */

/* ★ 提示条。容器是 #toasts（多个并列），不是 #toast ——
   原来写的是 #toast，找不到 → 所有提示都被静默吞掉。 */
function toast(msg, isError) {
  const wrap = $('toasts');
  if (!wrap || !wrap.appendChild) return;
  const t = document.createElement('div');
  t.className = 'toast' + (isError ? ' err' : '');
  t.textContent = msg;
  wrap.appendChild(t);
  setTimeout(() => t.remove(), isError ? 5200 : 2400);
}

/* ★ 输入区字数统计 */
function updateCharCount() {
  const ta = $('text');
  const out = $('charCount');
  if (!ta) return;
  const text = ta.value || '';
  const chars = text.replace(/\s/g, '').length;
  const lines = text ? text.split('\n').length : 0;
  if (out) {
    out.textContent = text ? `${chars} 字 · ${lines} 行` : '还没有内容';
  }
  updateGenerateButton();
}

function num(id, fallback = 0) {
  const v = parseFloat($(id).value);
  return Number.isFinite(v) ? v : fallback;
}

function intOf(id, fallback = 0) {
  const v = parseInt($(id).value, 10);
  return Number.isFinite(v) ? v : fallback;
}

function hexToRgb(hex) {
  const m = /^#?([a-f\d]{2})([a-f\d]{2})([a-f\d]{2})$/i.exec(hex || '');
  if (!m) return [25, 30, 45];
  return [parseInt(m[1], 16), parseInt(m[2], 16), parseInt(m[3], 16)];
}

function loadPresets() {
  try {
    return JSON.parse(localStorage.getItem('hw.presets') || '{}');
  } catch {
    return {};
  }
}

function savePresets() {
  localStorage.setItem('hw.presets', JSON.stringify(state.presets));
}

/* ------------------------------------------------------- request builder */

function sheetPixels() {
  const sheet = $('sheet').value;
  const landscape = $('orientation').value === 'landscape';
  const dpi = 300;
  const s = SHEETS[sheet] || SHEETS.A4;
  const wmm = landscape ? s.h : s.w;
  const hmm = landscape ? s.w : s.h;
  return {
    width: Math.round((wmm / 25.4) * dpi),
    height: Math.round((hmm / 25.4) * dpi),
  };
}

function buildPayload() {
  const size = sheetPixels();
  const pos = num('posJitter') / 100;
  const stroke = num('strokeJitter') / 100;

  // Map the 0..100 sliders onto sigma values in pixels / radians.
  const lineSigma = pos * 6;
  const wordSigma = pos * 5;
  const sizeSigma = num('sizeJitter') / 100 * 0.12;
  const strokeSigma = stroke * 6;
  const strokeTheta = stroke * 0.05;

  const mix = [];
  document.querySelectorAll('#mixFonts input:checked').forEach((el) => mix.push(el.value));

  const seedRaw = $('seed').value.trim();
  return {
    text: $('text').value,
    seed: seedRaw === '' ? null : parseInt(seedRaw, 10),
    page_start: state.page,
    font_path: state.fontPath || $('fontPath').value,
    font_mix_paths: mix,
    font_mix_rate: num('fontMixRate') / 100,
    transparent_background: $('transparentBg').checked,
    layout: {
      width: size.width,
      height: size.height,
      dpi: 300,
      margin_top: intOf('marginVert'),
      margin_bottom: intOf('marginVert'),
      margin_left: intOf('marginSide'),
      margin_right: intOf('marginSide'),
      font_size: intOf('fontSize'),
      line_spacing: intOf('lineSpacing'),
      word_spacing: intOf('wordSpacing'),
      align: $('align').value,
      first_line_indent: intOf('firstLineIndent'),
    },
    jitter: {
      line_spacing_sigma: lineSigma,
      word_spacing_sigma: wordSigma,
      font_size_sigma: sizeSigma,
      perturb_x_sigma: strokeSigma,
      perturb_y_sigma: strokeSigma,
      perturb_theta_sigma: strokeTheta,
      char_rotate_sigma: num('charTilt') / 100 * 0.09,
      curvature: num('curvature') / 100,
      flick: num('flick') / 100,
      form_variation: num('formVar') / 100 * 0.12,
      stroke_width_jitter: num('widthJitter') / 100 * 0.6,
      ink_bleed: num('bleed') / 100,
      inertia_enabled: num('inertia') > 0,
      inertia_strength: num('inertia') / 100,
      pressure_strength: num('pressure') / 100,
      baseline_drift: num('drift'),
      ink_sinking: num('sinking') / 100,
    },
    errors: {
      miswrite_rate: num('miswrite') / 100,
      strike_style: $('strikeStyle').value,
      rewrite_mode: $('rewriteMode').value,
      wrong_char_mode: 'similar',
    },
    paper: {
      background_path: $('paperPath').value,
    },
    perspective: {
      enabled: false,
      line_guides: $('useGuides').checked ? state.guides : [],
    },
    ink: {
      color: hexToRgb($('inkColor').value),
      brush: $('brush').value,
    },
  };
}

/* ------------------------------------------------------------- rendering */

let renderToken = 0;

/* ★★ 渲染状态条（预览区底部，固定可见） */
function setRenderStatus(text, mode) {
  const bar = $('renderStatus');
  const label = $('rsText');
  if (!bar || !label) return;
  if (!text) { bar.hidden = true; return; }
  bar.hidden = false;
  label.textContent = text;
  bar.classList.toggle('done', mode === 'done');
}

/* ★★ 主动作按钮的状态（空内容禁用 / 忙碌中显示进度） */
function updateGenerateButton() {
  const btn = $('btnGenerate');
  const label = $('btnGenerateLabel');
  const hint = $('generateHint');
  if (!btn) return;
  const hasText = !!$('text').value.trim();
  if (state.busy) {
    btn.disabled = true;
    if (label) label.textContent = '仿写中…';
    if (hint) { hint.textContent = '正在生成，稍候'; hint.classList.remove('ready'); }
    return;
  }
  btn.disabled = !hasText;
  if (label) label.textContent = '仿写生成';
  if (hint) {
    if (hasText) {
      hint.textContent = `内容已就绪 · 点击生成（⌘/Ctrl + Enter）`;
      hint.classList.add('ready');
    } else {
      hint.textContent = '先输入内容，然后点这里出稿';
      hint.classList.remove('ready');
    }
  }
}

async function render(opts) {
  const options = opts || {};
  /* ★★ 忙时**不要丢弃**这次请求 —— 记住「还有一次要跑」，
     跑完自动补跑。否则用户在渲染过程中继续输入，
     最后一次编辑永远不会生效（预览停在旧内容）。 */
  if (state.busy) {
    state.pendingRender = true;
    return;
  }
  state.busy = true;
  const token = ++renderToken;
  $('preview').classList.add('busy');
  updateGenerateButton();
  if (options.quiet) {
    setRenderStatus('正在仿写…', 'busy');
  } else {
    setRenderStatus(options.message || '正在仿写…', 'busy');
  }

  try {
    const payload = buildPayload();
    const res = await api.post('/api/render', payload);
    if (token !== renderToken) return;

    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const img = $('preview');
    const old = img.src;
    img.src = url;
    if (old && old.startsWith('blob:')) URL.revokeObjectURL(old);

    const seed = res.headers.get('X-Seed');
    if (seed && !$('seed').value.trim()) {
      state.seed = parseInt(seed, 10);
    }
    setRenderStatus('仿写完成 · 可在右上导出', 'done');
  } catch (e) {
    setRenderStatus('仿写失败', 'done');
    toast('渲染失败：' + e.message, true);
  } finally {
    state.busy = false;
    $('preview').classList.remove('busy');
    updateGenerateButton();
    /* ★ 补跑被挂起的那一次 */
    if (state.pendingRender) {
      state.pendingRender = false;
      scheduleRender(0);
    }
  }
}

let debounceTimer = null;
function scheduleRender(delay = 350) {
  clearTimeout(debounceTimer);
  debounceTimer = setTimeout(() => render({ quiet: true }), delay);
}

/* ★★ 主动作：立即渲染（跳过防抖） */
function generateNow() {
  if (!$('text').value.trim()) {
    toast('先输入内容再生成', true);
    $('text').focus();
    return;
  }
  clearTimeout(debounceTimer);
  state.pendingRender = false;
  render({ message: '正在仿写…' });
}

/* -------------------------------------------------------------- exports */

async function exportPng() {
  const payload = buildPayload();
  payload.page_start = 0;
  try {
    const res = await api.post('/api/render', payload);
    const blob = await res.blob();
    downloadBlob(blob, `手写稿-${Date.now()}.png`);
    toast('PNG 已导出');
  } catch (e) {
    toast('导出失败：' + e.message, true);
  }
}

async function exportPdf() {
  toast('正在生成 PDF…');
  const payload = buildPayload();
  try {
    const res = await api.post('/api/render/pdf', payload);
    const blob = await res.blob();
    downloadBlob(blob, `手写稿-${Date.now()}.pdf`);
    toast('PDF 已导出');
  } catch (e) {
    toast('导出失败：' + e.message, true);
  }
}

function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
}

/* ---------------------------------------------------------------- setup */

async function loadFonts() {
  state.fonts = await api.get('/api/fonts');

  // If nothing is chosen yet, pick the font the service would use, so
  // the user can see which one is in play.
  if (!state.fontPath) {
    const health = await api.get('/api/health').catch(() => null);
    const fallback = health && health.default_font;
    if (fallback && state.fonts.some((f) => f.path === fallback)) {
      state.fontPath = fallback;
    } else if (state.fonts.length) {
      state.fontPath = state.fonts[0].path;
    }
  }

  renderFontList();
  updateFontCurrent();

  const mixBox = $('mixFonts');
  mixBox.innerHTML = '';
  state.fonts.forEach((f) => {
    const label = document.createElement('label');
    const cb = document.createElement('input');
    cb.type = 'checkbox';
    cb.value = f.path;
    label.appendChild(cb);
    // The Chinese name, the same one the gallery shows.
    label.appendChild(
      document.createTextNode(f.note || f.family || f.name.replace(/\.ttf$/, ''))
    );
    label.title = f.family || f.name;
    mixBox.appendChild(label);
  });

  if (!state.fonts.length) {
    toast('未找到手写字体，请把 .ttf 放进 assets/fonts/', true);
  }
  updateMixCount();
}

function updateMixCount() {
  const box = $('mixFonts');
  const out = $('mixCount');
  if (!box || !out) return;
  const n = box.querySelectorAll('input:checked').length;
  out.textContent = n ? `已选 ${n} 款` : '';
  // Turning on the mixing needs at least two fonts.
  const rate = $('fontMixRate');
  if (n < 2 && rate && Number(rate.value) > 0) {
    rate.value = 0;
  }
}

/* ------------------------------------------------------ the font picker */

/* The font list is a plain dropdown, grouped by style.  The label is the
   Chinese name the font is known by; the English family name is only in
   the tooltip. */
function renderFontList() {
  const sel = $('fontPath');
  const previous = sel.value;
  sel.innerHTML = '';

  // Group by style so the list stays readable.
  const groups = new Map();
  state.fonts.forEach((f) => {
    const key = f.style || '其他';
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(f);
  });

  // Put the everyday handwriting styles first.
  const order = ['手写', '楷体', '毛笔', '卡通', '其他'];
  const keys = Array.from(groups.keys()).sort((a, b) => {
    const ia = order.indexOf(a);
    const ib = order.indexOf(b);
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
  });

  for (const style of keys) {
    const og = document.createElement('optgroup');
    og.label = style;
    for (const f of groups.get(style)) {
      const opt = document.createElement('option');
      opt.value = f.path;
      opt.textContent = f.note || f.family || f.name.replace(/\.ttf$/, '');
      opt.title = `${f.family || f.name}\n${f.cjk || 0} 个汉字`
        + (f.licence && f.licence !== 'ofl' ? '\n仅个人使用' : '');
      og.appendChild(opt);
    }
    sel.appendChild(og);
  }

  // Keep the current choice if it is still on the list.
  if (previous && state.fonts.some((f) => f.path === previous)) {
    sel.value = previous;
  } else if (state.fontPath) {
    sel.value = state.fontPath;
  }
  state.fontPath = sel.value;
}

function updateFontCurrent() {
  const box = $('fontCurrent');
  const meta = $('fontMeta');
  const prev = $('fontSummaryPreview');
  if (!box) return;
  const f = state.fonts.find((x) => x.path === state.fontPath);
  if (!f) {
    box.textContent = '未选择字体';
    if (meta) meta.textContent = '';
    if (prev) prev.textContent = '手写样张';
    return;
  }
  const bits = [];
  if (f.style) bits.push(f.style);
  if (f.cjk) bits.push(f.cjk + ' 字');
  if (f.licence && f.licence !== 'ofl') bits.push('仅个人使用');
  box.textContent = f.note || f.family || f.name;
  if (meta) meta.textContent = bits.join(' · ');
  /* 摘要区给一小段真实字形（用字体库同一套标点包裹） */
  if (prev) {
    prev.style.fontFamily = `"${f.family || f.name}", "PingFang SC", sans-serif`;
    prev.innerHTML = wrapPunct(GALLERY_SAMPLE);
  }
}

/* ============================================================
   字体库预览（含标点位置）
   ============================================================ */

async function loadGallery() {
  const box = $('fontGallery');
  if (!box) return;
  const styleSel = $('galleryStyle');
  const search = ($('gallerySearch') && $('gallerySearch').value || '').trim();
  const style = styleSel ? styleSel.value : '';

  // 先把风格筛选项补齐（★ 第一项是「全部」—— 否则下拉默认选中第一个风格，
  // 字体库一打开就只剩那一种风格的字体，等于把 59 款藏起来）
  if (styleSel && styleSel.options.length <= 1) {
    const styles = [...new Set(state.fonts.map((f) => f.style).filter(Boolean))].sort();
    const all = document.createElement('option');
    all.value = '';
    all.textContent = '全部风格';
    styleSel.appendChild(all);
    styles.forEach((s) => {
      const o = document.createElement('option');
      o.value = s;
      o.textContent = s;
      styleSel.appendChild(o);
    });
    styleSel.value = '';
  }

  let list = state.fonts;
  if (style) list = list.filter((f) => f.style === style);
  if (search) {
    const q = search.toLowerCase();
    list = list.filter((f) =>
      [f.name, f.family, f.note, f.style, f.tags]
        .filter(Boolean).some((v) => String(v).toLowerCase().includes(q)));
  }

  if ($('galleryCount')) {
    $('galleryCount').textContent = `显示 ${list.length} / ${state.fonts.length} 款`;
  }
  const modalCount = $('fontModalCount');
  if (modalCount) {
    modalCount.textContent = `显示 ${list.length} / ${state.fonts.length} 款`;
  }

  box.innerHTML = '';
  if (!list.length) {
    box.innerHTML = '<div class="dim">没有匹配的字体</div>';
    return;
  }

  list.forEach((f) => {
    const card = document.createElement('div');
    card.className = 'font-card' + (f.path === state.fontPath ? ' active' : '');
    card.tabIndex = 0;
    card.setAttribute('role', 'option');
    card.setAttribute('aria-selected', f.path === state.fontPath ? 'true' : 'false');

    const lic = f.licence === 'ofl' ? 'OFL 开源' : (f.licence === 'system' ? '系统' : '个人');
    const licCls = f.licence === 'ofl' ? 'ofl' : (f.licence === 'personal' ? 'personal' : '');

    const head = document.createElement('div');
    head.className = 'fc-head';
    head.innerHTML =
      `<span class="fc-name"></span>` +
      `<span class="fc-meta">${f.cjk || 0} 汉字</span>`;

    const nameEl = head.querySelector('.fc-name');
    nameEl.textContent = f.note || f.family || f.name;
    nameEl.title = f.family || f.name;

    const tags = document.createElement('div');
    tags.className = 'fc-tags';
    tags.innerHTML =
      `${escapeHtml(f.style || '其他')}` +
      `<span class="fc-lic ${licCls}">${lic}</span>`;

    const sample = document.createElement('div');
    sample.className = 'fc-sample';
    sample.style.fontFamily = `"${f.family || f.name}", "PingFang SC", sans-serif`;
    sample.innerHTML = wrapPunct(GALLERY_SAMPLE);

    card.appendChild(head);
    card.appendChild(tags);
    card.appendChild(sample);
    card.title = `${f.family || f.name}\n${f.path}`;

    card.onclick = () => {
      state.fontPath = f.path;
      const sel = $('fontPath');
      if (sel) sel.value = f.path;
      renderFontList();
      updateFontCurrent();
      renderGalleryCards();
      loadGallery();
      scheduleRender(120);
    };

    box.appendChild(card);
  });
}

function renderGalleryCards() {
  const box = $('fontGallery');
  if (!box) return;
  [...box.children].forEach((card, i) => {
    const f = state.fonts[i];
    if (!f) return;
    card.classList.toggle('active', f.path === state.fontPath);
  });
}

/* ============================================================
   ★★★ 字体库弹窗
   ============================================================ */
function openFontGallery() {
  const modal = $('fontModal');
  if (!modal) return;
  modal.hidden = false;
  state.galleryOpen = true;
  state.galleryCursor = -1;
  /* 打开时把搜索框聚焦，方便直接打字 */
  const search = $('gallerySearch');
  if (search) {
    search.focus();
    search.select();
  }
  loadGallery();
}

function closeFontGallery() {
  const modal = $('fontModal');
  if (!modal) return;
  modal.hidden = true;
  state.galleryOpen = false;
  state.galleryCursor = -1;
  const opener = $('btnOpenFontGallery');
  if (opener) opener.focus();
}

/* ★ 弹窗内键盘导航：↑↓ 移动游标，Enter 选中，Esc 关闭 */
function moveGalleryCursor(delta) {
  const box = $('fontGallery');
  if (!box) return;
  const cards = Array.from(box.querySelectorAll('.font-card'));
  if (!cards.length) return;
  let idx = state.galleryCursor;
  idx = (idx < 0)
    ? (delta > 0 ? 0 : cards.length - 1)
    : idx + delta;
  if (idx < 0) idx = 0;
  if (idx > cards.length - 1) idx = cards.length - 1;
  state.galleryCursor = idx;
  cards.forEach((c, i) => c.classList.toggle('cursor', i === idx));
  const cur = cards[idx];
  if (cur) {
    cur.scrollIntoView({ block: 'nearest' });
    cur.focus();
  }
}

function pickGalleryCursor() {
  const box = $('fontGallery');
  if (!box || state.galleryCursor < 0) return;
  const card = box.querySelectorAll('.font-card')[state.galleryCursor];
  if (card) card.click();
}

/* ============================================================
   标点位置体检
   ============================================================ */

async function checkPunctuation() {
  const btn = $('btnPunctCheck');
  const out = $('punctReport');
  if (!btn || !out) return;
  btn.disabled = true;
  btn.textContent = '检查中…';
  try {
    const data = await api.get(
      `/api/punct/check?font=${encodeURIComponent(state.fontPath || '')}`);
    out.classList.remove('hidden');
    out.innerHTML = '';

    const head = document.createElement('div');
    head.innerHTML =
      `字体：<b>${escapeHtml(data.font_name || '')}</b>` +
      ` · ${escapeHtml(data.verdict === 'pass' ? '位置正确' : '已修正')}`;
    out.appendChild(head);

    const list = document.createElement('div');
    list.className = 'punct-report';
    (data.items || []).forEach((it) => {
      const row = document.createElement('div');
      row.className = 'punct-row ' + (it.status || 'ok');
      row.innerHTML =
        `<span class="pr-ch">${escapeHtml(it.char)}</span>` +
        `<span class="pr-what">${escapeHtml(it.what)}</span>` +
        `<span class="pr-val">${escapeHtml(it.value)}</span>`;
      list.appendChild(row);
    });
    out.appendChild(list);

    const legend = document.createElement('div');
    legend.className = 'punct-legend';
    legend.innerHTML =
      '规则：<b>。，、；：</b> 在左下 · <b>“”‘’</b> 在右上 · ' +
      '<b>（）《》</b> 在左上。<br>' +
      '句号检查：<b>' + escapeHtml(data.period_solid ? '实心，正常' : '异常') + '</b>' +
      (data.period_note ? '（' + escapeHtml(data.period_note) + '）' : '');
    out.appendChild(legend);

    if (data.image) {
      const img = $('punctShot');
      if (img) {
        img.src = data.image + '?t=' + Date.now();
        img.classList.remove('hidden');
      }
    }
    toast(data.verdict === 'pass' ? '标点位置检查通过' : '标点位置已按字体实测值修正');
  } catch (e) {
    toast('检查失败：' + e.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = '检查标点位置';
  }
}


async function loadPapers() {
  state.papers = await api.get('/api/papers');
  const sel = $('paperPath');
  sel.innerHTML = '';
  const plain = document.createElement('option');
  plain.value = '';
  plain.textContent = '纯白（无背景）';
  sel.appendChild(plain);

  state.papers.forEach((p) => {
    const opt = document.createElement('option');
    opt.value = p.path;
    opt.textContent = p.name;
    sel.appendChild(opt);
  });
  updatePaperPreview();
}

function updatePaperPreview() {
  const p = $('paperPath').value;
  const el = $('paperPreview');
  if (!p) {
    el.style.background = '#fff';
    return;
  }
  el.style.backgroundImage = `url("/api/paper?path=${encodeURIComponent(p)}")`;
}

function applyPreset(p) {
  const set = (id, value) => {
    if (value !== undefined && $(id)) $(id).value = value;
  };
  set('posJitter', p.pos);
  set('strokeJitter', p.stroke);
  set('sizeJitter', p.size);
  set('charTilt', p.tilt);
  set('miswrite', p.miswrite);
  set('inertia', p.inertia);
  set('pressure', p.pressure);
  set('drift', p.drift);
  set('bleed', p.bleed);
  set('widthJitter', p.width);
  set('sinking', p.sinking);
  set('curvature', p.curve);
  set('flick', p.flick);
  set('formVar', p.form);
  syncLabels();
  scheduleRender(120);
}

function syncLabels() {
  $('vPosJitter').textContent = $('posJitter').value;
  $('vStrokeJitter').textContent = $('strokeJitter').value;
  $('vSizeJitter').textContent = $('sizeJitter').value;
  $('vCharTilt').textContent = $('charTilt').value;
  $('vCurvature').textContent = $('curvature').value;
  $('vFlick').textContent = $('flick').value;
  $('vFormVar').textContent = $('formVar').value;
  $('vMiswrite').textContent = $('miswrite').value;
  $('vInertia').textContent = $('inertia').value;
  $('vBleed').textContent = $('bleed').value;
  $('vWidthJitter').textContent = $('widthJitter').value;
  $('vPressure').textContent = $('pressure').value;
  $('vDrift').textContent = $('drift').value;
  $('vSinking').textContent = $('sinking').value;
}

/* ★ 滑杆默认值 —— 「恢复默认」用 */
const SLIDER_DEFAULTS = {
  posJitter: 18, strokeJitter: 22, sizeJitter: 10, charTilt: 18,
  curvature: 3, flick: 2, formVar: 5, bleed: 18, widthJitter: 22,
  pressure: 45, drift: 4, sinking: 28, inertia: 25,
};

/* ★ 恢复默认笔迹参数 */
function resetSliders() {
  Object.entries(SLIDER_DEFAULTS).forEach(([id, v]) => {
    const el = $(id);
    if (el) el.value = v;
  });
  syncLabels();
  scheduleRender(120);
  toast('笔迹参数已恢复默认');
}

function buildPresetButtons() {
  const box = $('presets');
  box.innerHTML = '';
  const all = [...PRESET_DEFS, ...Object.values(state.presets)];
  all.forEach((p) => {
    const b = document.createElement('button');
    b.className = 'preset';
    b.textContent = p.name;
    b.onclick = () => {
      box.querySelectorAll('.preset').forEach((x) => x.classList.remove('active'));
      b.classList.add('active');
      applyPreset(p);
    };
    box.appendChild(b);
  });
}

function saveCurrentPreset() {
  const name = prompt('预设名称：', '我的预设 ' + (Object.keys(state.presets).length + 1));
  if (!name) return;
  state.presets[name] = {
    name,
    pos: num('posJitter'),
    stroke: num('strokeJitter'),
    size: num('sizeJitter'),
    miswrite: num('miswrite'),
    inertia: num('inertia'),
  };
  savePresets();
  buildPresetButtons();
  toast('预设已保存');
}

/* ============================================================
   ★ 分区折叠助手
   ============================================================ */
function toggleFold(id) {
  const body = $('fold-' + id);
  const btn = document.querySelector(`[data-fold="${id}"]`);
  if (!body) return;
  /* 滑杆分组用 .open，左栏分区用父级 .collapsed */
  const group = body.closest('.slider-group');
  if (group) {
    const open = group.classList.toggle('open');
    if (btn) btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    return;
  }
  const sec = body.closest('.card-section');
  if (!sec) return;
  const collapsed = sec.classList.toggle('collapsed');
  if (btn) btn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
}

/* ============================================================
   ★ 栏宽拖拽
   ============================================================ */
function setupResizer(id, cssVar, min, max, dir) {
  const handle = $(id);
  const layout = $('layout');
  if (!handle || !layout) return;
  let startX = 0;
  let startW = 0;
  let dragging = false;

  const currentW = () => {
    const v = parseFloat(getComputedStyle(layout).getPropertyValue(cssVar));
    return Number.isFinite(v) ? v : (dir > 0 ? 400 : 340);
  };

  handle.addEventListener('mousedown', (e) => {
    dragging = true;
    startX = e.clientX;
    startW = currentW();
    handle.classList.add('dragging');
    document.body.style.userSelect = 'none';
    e.preventDefault();
  });
  window.addEventListener('mousemove', (e) => {
    if (!dragging) return;
    const delta = (e.clientX - startX) * dir;
    const w = Math.min(max, Math.max(min, startW + delta));
    layout.style.setProperty(cssVar, w + 'px');
  });
  window.addEventListener('mouseup', () => {
    if (!dragging) return;
    dragging = false;
    handle.classList.remove('dragging');
    document.body.style.userSelect = '';
  });
}

/* --------------------------------------------------------------- docx */

async function handleDocx(file) {
  if (!file) return;
  const fd = new FormData();
  fd.append('file', file);
  try {
    $('docxHint').textContent = '解析中…';
    const r = await fetch('/api/docx', { method: 'POST', body: fd });
    if (!r.ok) throw new Error((await r.json()).detail);
    const data = await r.json();
    $('text').value = data.text;
    const el = $('docxStats');
    el.classList.remove('hidden');
    el.innerHTML =
      `段落 <b>${data.paragraphs.length}</b> · 表格 <b>${data.tables.length}</b> · 字符 <b>${data.chars}</b>`;
    $('docxHint').textContent = '导入完成，内容已填入。';
    toast('文档导入成功');
    scheduleRender(150);
  } catch (e) {
    $('docxHint').textContent = '导入失败。';
    toast('文档导入失败：' + e.message, true);
  }
}

/* ------------------------------------------------------- personal font */

function glyphFormData() {
  const file = $('glyphPhoto').files[0];
  if (!file) {
    toast('请先选择手写照片', true);
    return null;
  }
  const fd = new FormData();
  fd.append('file', file);
  fd.append('sensitivity', String(num('glyphSensitivity') / 100));
  return fd;
}

async function recogniseHandwriting() {
  const fd = glyphFormData();
  if (!fd) return;

  const btn = $('btnRecognise');
  try {
    btn.disabled = true;
    btn.textContent = '识别中…';
    const r = await fetch('/api/handwriting/recognise', { method: 'POST', body: fd });
    const data = await r.json();
    if (!r.ok) throw new Error(data.detail || '识别失败');

    // Show the picture with the characters marked.
    $('glyphPreview').classList.remove('hidden');
    $('glyphDebugImg').src = data.debug_image + '?t=' + Date.now();
    $('glyphText').innerHTML =
      `认出 <b>${data.count}</b> 个字：<br>` +
      data.lines.map((l) =>
        `${escapeHtml(l.text)} <span style="color:var(--fg-dim)">(${l.confidence.toFixed(2)})</span>`
      ).join('<br>');

    if (data.count < 5) {
      toast('只认出很少的字，照片可能太糊或字太小', true);
    } else {
      toast(`认出 ${data.count} 个字，可以生成字体了`);
    }
  } catch (e) {
    toast('识别失败：' + e.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = '先识别看看';
  }
}

async function extractGlyphs() {
  const fd = glyphFormData();
  if (!fd) return;

  fd.append('family_name', $('glyphFamily').value.trim() || '我的笔迹');
  const btn = $('btnExtractGlyphs');
  try {
    btn.disabled = true;
    btn.textContent = '生成中…';
    const r = await fetch('/api/handwriting/build', { method: 'POST', body: fd });
    const data = await r.json();
    if (!r.ok) throw new Error(data.detail || '生成失败');

    const el = $('glyphResult');
    el.classList.remove('hidden');
    el.innerHTML =
      `${typeof iconSvg === 'function' ? iconSvg('check', 13) : ''} 生成 <b>${data.glyphs}</b> 个字形<br>` +
      `<span style="color:var(--fg-dim)">${escapeHtml(data.path)}</span>` +
      (data.skipped.length
        ? `<br>跳过 ${data.skipped.length} 个（没写或没认出）`
        : '');

    // Make the new font the current one straight away.
    await loadFonts();
    state.fontPath = data.path;
    $('fontPath').value = data.path;
    renderFontList();
    updateFontCurrent();
    toast(`「${data.family}」已生成，已为你选中`);
    scheduleRender(120);
  } catch (e) {
    toast('生成失败：' + e.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = '直接生成字体';
  }
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"]/g, (c) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])
  );
}

/* ------------------------------------------------- the ruled-line guides */

/* Find the ruled lines of a photographed sheet, so the handwriting can
   follow them instead of running dead straight. */
async function detectGuides() {
  const file = $('guidePhoto').files[0];
  if (!file) {
    toast('请先选择作业本的照片', true);
    return;
  }
  const btn = $('btnDetectGuides');
  const fd = new FormData();
  fd.append('file', file);
  fd.append('axis', 'horizontal');
  fd.append('min_contrast', String(num('guideContrast') / 100));

  try {
    btn.disabled = true;
    btn.textContent = '检测中…';
    const r = await fetch('/api/guides/detect', { method: 'POST', body: fd });
    const data = await r.json();
    if (!r.ok) throw new Error(data.detail || '检测失败');

    state.guides = data.guides || [];
    const el = $('guideResult');
    if (state.guides.length) {
      el.classList.remove('hidden');
      el.innerHTML = `找到 <b>${state.guides.length}</b> 条横线，` +
        '手写会跟着这些线走。<br>' +
        '<span style="color:var(--fg-dim)">勾选「使用横线导引」生效</span>';
      $('useGuides').checked = true;
      toast(`找到 ${state.guides.length} 条横线`);
    } else {
      el.classList.remove('hidden');
      el.innerHTML = '没有找到横线。试试把「对比度要求」调低一点。';
      toast('没有找到横线', true);
    }
    scheduleRender(120);
  } catch (e) {
    toast('检测失败：' + e.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = '检测横线';
  }
}

/* ---------------------------------------------------------------- wire */

function wire() {
  // tabs
  document.querySelectorAll('.tab').forEach((tab) => {
    tab.onclick = () => {
      document.querySelectorAll('.tab').forEach((t) => t.classList.remove('active'));
      document.querySelectorAll('.tabpane').forEach((p) => p.classList.remove('active'));
      tab.classList.add('active');
      $('pane-' + tab.dataset.src).classList.add('active');
    };
  });

  // sliders
  ['posJitter', 'strokeJitter', 'sizeJitter', 'charTilt', 'miswrite', 'inertia',
   'bleed', 'widthJitter', 'pressure', 'drift', 'sinking',
   'curvature', 'flick', 'formVar']
    .forEach((id) => {
      $(id).addEventListener('input', () => {
        syncLabels();
        scheduleRender();
      });
    });

  // selects & numbers that change the layout
  ['fontPath', 'sheet', 'orientation', 'align', 'strikeStyle', 'rewriteMode', 'brush', 'paperPath']
  // The gallery remembers the chosen font and the tab.
    .forEach((id) => {
      $(id).addEventListener('change', () => {
        if (id === 'paperPath') updatePaperPreview();
        scheduleRender(120);
      });
    });

  ['fontSize', 'lineSpacing', 'wordSpacing', 'firstLineIndent', 'marginSide', 'marginVert', 'fontMixRate']
    .forEach((id) => {
      $(id).addEventListener('change', () => scheduleRender(120));
    });

  $('transparentBg').addEventListener('change', () => scheduleRender(120));
  $('inkColor').addEventListener('change', () => scheduleRender(120));

  // text —— 自动渲染（防抖 500ms）+ 字数统计
  $('text').addEventListener('input', () => {
    updateCharCount();
    scheduleRender(500);
  });

  // ★★ 主动作按钮
  const btnGen = $('btnGenerate');
  if (btnGen) btnGen.onclick = generateNow;

  // ★ 快捷键：Cmd/Ctrl + Enter = 生成
  document.addEventListener('keydown', (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
      e.preventDefault();
      generateNow();
      return;
    }
    /* ★ 弹窗内：Esc 关闭 / ↑↓ 选字体 / Enter 确认 */
    if (state.galleryOpen) {
      if (e.key === 'Escape') { e.preventDefault(); closeFontGallery(); }
      else if (e.key === 'ArrowDown') { e.preventDefault(); moveGalleryCursor(1); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); moveGalleryCursor(-1); }
      else if (e.key === 'Enter') {
        const inSearch = document.activeElement === $('gallerySearch');
        if (!inSearch || state.galleryCursor >= 0) {
          e.preventDefault();
          pickGalleryCursor();
        }
      }
    }
  });

  // ★ 折叠按钮（分区 + 滑杆分组）
  document.querySelectorAll('[data-fold]').forEach((btn) => {
    btn.onclick = () => toggleFold(btn.dataset.fold);
  });
  /* 滑杆分组默认展开 */
  document.querySelectorAll('.slider-group').forEach((g) => g.classList.add('open'));

  // ★ 右栏折叠
  const toggleRight = $('toggleRight');
  if (toggleRight) {
    toggleRight.onclick = () => {
      const layout = $('layout');
      if (!layout) return;
      const collapsed = layout.classList.toggle('right-collapsed');
      toggleRight.setAttribute('aria-label',
        collapsed ? '展开笔迹参数栏' : '收起笔迹参数栏');
      toast(collapsed ? '已收起笔迹参数栏' : '已展开笔迹参数栏');
    };
  }

  // ★ 栏宽拖拽
  setupResizer('resizeLeft', '--left-w', 260, 560, 1);
  setupResizer('resizeRight', '--right-w', 240, 520, -1);

  // buttons
  $('btnRender').onclick = () => render({ message: '正在重新渲染…' });
  $('btnPng').onclick = exportPng;
  $('btnPdf').onclick = exportPdf;
  $('btnSavePreset').onclick = saveCurrentPreset;

  $('btnRandomSeed').onclick = () => {
    $('seed').value = Math.floor(Math.random() * 1e9);
    render();
  };

  $('btnInsert').onclick = () => {
    const ta = $('text');
    const ins = $('insertText').value;
    if (!ins) return;
    const start = ta.selectionStart ?? ta.value.length;
    ta.value = ta.value.slice(0, start) + ins + ta.value.slice(ta.selectionEnd ?? start);
    $('insertText').value = '';
    ta.focus();
    scheduleRender(200);
  };

  $('btnPrev').onclick = () => {
    if (state.page > 0) {
      state.page--;
      render();
    }
  };
  $('btnNext').onclick = () => {
    state.page++;
    render();
  };

  $('zoom').onchange = () => {
    const v = $('zoom').value;
    const img = $('preview');
    if (v === 'fit') {
      img.style.maxWidth = '100%';
      img.style.width = '';
    } else {
      img.style.maxWidth = 'none';
      img.style.width = `${parseFloat(v) * 100}%`;
    }
  };

  $('docxFile').onchange = (e) => handleDocx(e.target.files[0]);
  $('glyphPhoto').onchange = () => {};
  $('btnExtractGlyphs').onclick = extractGlyphs;
  $('btnRecognise').onclick = recogniseHandwriting;
  $('glyphPhoto').onchange = () => $('glyphPreview').classList.add('hidden');
  $('fontPath').onchange = () => {
    state.fontPath = $('fontPath').value;
    updateFontCurrent();
    scheduleRender(80);
  };
  $('mixFonts').addEventListener('change', () => {
    updateMixCount();
    scheduleRender(120);
  });
  $('paperUpload').onchange = () => toast('纸张照片需要放到 assets/papers/ 后刷新列表');
  $('guidePhoto').onchange = () => {};
  $('btnDetectGuides').onclick = detectGuides;
  $('useGuides').onchange = () => scheduleRender(120);

  // 字体库预览（现在在弹窗里）
  const gSearch = $('gallerySearch');
  if (gSearch) gSearch.oninput = () => loadGallery();
  const gStyle = $('galleryStyle');
  if (gStyle) gStyle.onchange = () => loadGallery();
  const openGallery = $('btnOpenFontGallery');
  if (openGallery) openGallery.onclick = openFontGallery;
  const closeGallery = $('btnCloseFontModal');
  if (closeGallery) {
    closeGallery.onclick = closeFontGallery;
    /* 扁平 X 图标（不用字符 ×，也不是 emoji） */
    closeGallery.innerHTML = typeof iconSvg === 'function' ? iconSvg('x', 13) : '';
  }
  const modalScrim = $('fontModal');
  if (modalScrim) {
    modalScrim.addEventListener('mousedown', (e) => {
      if (e.target === modalScrim) closeFontGallery();
    });
  }

  // ★ 恢复默认笔迹参数
  const btnReset = $('btnResetSliders');
  if (btnReset) btnReset.onclick = resetSliders;

  // 标点位置体检
  const btnPunct = $('btnPunctCheck');
  if (btnPunct) btnPunct.onclick = checkPunctuation;
}

/* ---------------------------------------------------------------- boot */

(async function boot() {
  paintStaticIcons();
  wire();
  syncLabels();
  buildPresetButtons();
  updateCharCount();
  updateGenerateButton();

  try {
    const health = await api.get('/api/health');
    $('dot').className = 'dot ok';
    $('statusText').textContent =
      `服务正常 · ${health.fonts} 款字体 · ${health.papers} 种纸张`;
  } catch (e) {
    $('dot').className = 'dot err';
    $('statusText').textContent = '服务未连接';
    return;
  }

  await loadFonts();
  await loadPapers();
  await loadGallery();
  await render({ message: '正在仿写…' });
})();

/* ============================================================
   v5 · 背景初始化
   ============================================================ */
(function () {
  if (!window.V5) return;
  V5.init({
    bg: '/static/assets/bg-handwriting.jpg',
    accent: '#D9B87C',
    scrim: 0.34, bright: 0.90, sat: 0.78,
  });
  // 内容渲染后补入场动画（★ 不加光晕 —— 用户要求纯扁平无光晕）
  const enhance = () => {
    V5.stagger('.card, .tool-card, .font-card, .preset', 38, 460);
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
