/* ============================================================
   小说书写台 · 前端逻辑
   ------------------------------------------------------------
   流程（与用户描述一一对应）：
     ① 书架 → ② 新建小说 → ③ 风格选择（预设 / 上传蒸馏 / 链接蒸馏）
     → ④ 人物补全 → ⑤ 写作（流式）→ ⑥ 角色校验
     → ⑦ 去 AI 味 → ⑧ 导出

   ★ 零 emoji：所有图标用 window.iconSvg(key, size, cls)
   ★ 扁平 + 素白：颜色一律走共享层令牌（在 novel.css 里）
   ============================================================ */
(function () {
  'use strict';

  const API = '';
  const $ = (s, r) => (r || document).querySelector(s);
  const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));

  /* ---------- 图标 ---------- */
  const ico = (key, size, cls) =>
    (window.iconSvg ? window.iconSvg(key, size || 16, cls || '') : '');

  /* ---------- 状态 ---------- */
  const S = {
    view: 'shelf',
    books: [],
    styles: [],
    distills: [],
    book: null,          // 当前打开的小说
    chapters: [],
    review: null,
    consistency: null,
    deai: null,
    writing: false,
    styleKey: '',
  };

  /* ============================================================
     HTTP
     ============================================================ */
  async function req(path, opts) {
    const o = Object.assign({ headers: {} }, opts || {});
    if (o.body && typeof o.body !== 'string' && !(o.body instanceof FormData)) {
      o.headers['Content-Type'] = 'application/json';
      o.body = JSON.stringify(o.body);
    }
    let res;
    try {
      res = await fetch(API + path, o);
    } catch (e) {
      throw new Error('连不上服务：' + (e && e.message ? e.message : e));
    }
    const ct = res.headers.get('content-type') || '';
    let data = null;
    if (ct.indexOf('application/json') >= 0) {
      data = await res.json().catch(() => null);
    } else {
      data = await res.text().catch(() => '');
    }
    if (!res.ok) {
      const detail = (data && typeof data === 'object' && data.detail)
        ? (typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail))
        : (typeof data === 'string' && data ? data.slice(0, 300) : `HTTP ${res.status}`);
      throw new Error(detail);
    }
    return data;
  }

  const GET = (p) => req(p, { method: 'GET' });
  const POST = (p, body) => req(p, { method: 'POST', body: body === undefined ? {} : body });
  const PATCH = (p, body) => req(p, { method: 'PATCH', body });
  const DEL = (p) => req(p, { method: 'DELETE' });

  /* ============================================================
     工具
     ============================================================ */
  function esc(s) {
    return String(s === null || s === undefined ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function el(html) {
    const t = document.createElement('template');
    t.innerHTML = html.trim();
    return t.content.firstElementChild;
  }
  function num(n) { return (Number(n) || 0).toLocaleString('zh-CN'); }
  function clamp(n, a, b) { return Math.max(a, Math.min(b, n)); }

  let toastTimer = 0;
  function toast(title, detail, kind) {
    const wrap = $('#toastWrap');
    if (!wrap) return;
    const t = el(`<div class="toast ${kind || ''}">
      <span class="tt-t">${esc(title)}</span>
      ${detail ? `<span class="tt-d">${esc(detail)}</span>` : ''}
    </div>`);
    wrap.appendChild(t);
    setTimeout(() => { if (t.parentNode) t.parentNode.removeChild(t); }, kind === 'err' ? 6500 : 3200);
  }

  function setTopbar(title, desc, actions) {
    $('#viewTitle').textContent = title;
    $('#viewDesc').textContent = desc || '';
    const a = $('#viewActions');
    a.innerHTML = '';
    (actions || []).forEach((x) => {
      const b = el(`<button class="btn ${x.kind || ''} ${x.size || ''}" data-act="${esc(x.act)}"
        ${x.data ? Object.keys(x.data).map(k => `data-${k}="${esc(x.data[k])}"`).join(' ') : ''}>
        ${x.icon ? ico(x.icon, 15) : ''}${esc(x.label)}</button>`);
      a.appendChild(b);
    });
  }

  function openModal(title, bodyHtml, footHtml, wide) {
    $('#modalTitle').textContent = title;
    $('#modalBody').innerHTML = bodyHtml;
    $('#modalFoot').innerHTML = footHtml || '';
    $('.modal-box').classList.toggle('wide', !!wide);
    $('#modalWrap').classList.add('on');
    $('#mask').classList.add('on');
  }
  function closeModal() {
    $('#modalWrap').classList.remove('on');
    if (!$('#detail').classList.contains('on')) $('#mask').classList.remove('on');
  }
  function openDetail(title, bodyHtml) {
    $('#detailTitle').textContent = title;
    $('#detailBody').innerHTML = bodyHtml;
    $('#detail').classList.add('on');
    $('#mask').classList.add('on');
  }
  function closeDetail() {
    $('#detail').classList.remove('on');
    if (!$('#modalWrap').classList.contains('on')) $('#mask').classList.remove('on');
  }

  /* ============================================================
     视图：书架
     ============================================================ */
  async function loadBooks() {
    try {
      const r = await GET('/api/books');
      S.books = (r && r.books) || [];
    } catch (e) {
      S.books = [];
      toast('书架加载失败', e.message, 'err');
    }
  }

  function bookCard(b) {
    const target = Number(b.target_words) || 0;
    const done = Number(b.word_count) || 0;
    const pct = target ? clamp(Math.round(done * 100 / target), 0, 100) : 0;
    const stageName = { outline: '大纲', characters: '人物', writing: '写作',
      review: '校验', deai: '去AI味', export: '导出' }[b.stage] || b.stage || '';
    return el(`<div class="book-card" data-slug="${esc(b.slug)}">
      <div class="bc-top">
        <div class="bc-title">${esc(b.title)}</div>
        ${b.genre ? `<div class="bc-genre">${esc(b.genre)}</div>` : ''}
      </div>
      <div class="bc-logline">${esc(b.logline || b.theme || b.plot || '（还没有梗概）')}</div>
      <div class="progress-bar v5-bar"><i class="v5-bar-fill" style="width:${pct}%"></i></div>
      <div class="bc-meta">
        <span><b>${num(done)}</b> 字${target ? ` / ${num(target)}` : ''}</span>
        <span><b>${Number(b.chapter_count) || 0}</b> 章</span>
        <span class="stage-pill">${esc(stageName)}</span>
      </div>
    </div>`);
  }

  function renderShelf() {
    S.view = 'shelf';
    setActiveNav('shelf');
    setTopbar('书架', `全部小说 · ${S.books.length} 本`, [
      { label: '新建小说', kind: 'primary', icon: 'plus', act: 'new-book' },
      { label: '风格与蒸馏', icon: 'palette', act: 'go-styles' },
    ]);

    const totalWords = S.books.reduce((a, b) => a + (Number(b.word_count) || 0), 0);
    const totalCh = S.books.reduce((a, b) => a + (Number(b.chapter_count) || 0), 0);
    const done = S.books.filter(b => b.stage === 'export' || b.status === 'done').length;

    const c = $('#content');
    c.innerHTML = '';
    c.appendChild(el(`<div class="stat-row">
      <div class="stat"><div class="stat-label">小说</div>
        <div class="stat-value">${S.books.length}</div>
        <div class="stat-sub">本</div></div>
      <div class="stat"><div class="stat-label">已写字数</div>
        <div class="stat-value">${num(totalWords)}</div>
        <div class="stat-sub">字</div></div>
      <div class="stat"><div class="stat-label">章节</div>
        <div class="stat-value">${totalCh}</div>
        <div class="stat-sub">章</div></div>
      <div class="stat"><div class="stat-label">已成书</div>
        <div class="stat-value">${done}</div>
        <div class="stat-sub">本</div></div>
    </div>`));

    if (!S.books.length) {
      c.appendChild(el(`<div class="empty">
        ${ico('books', 34)}
        <div class="empty-title">书架还是空的</div>
        <div class="empty-desc">点右上角「新建小说」，先想好标题、类型和主人公</div>
      </div>`));
      return;
    }
    const grid = el('<div class="book-grid"></div>');
    S.books.forEach(b => grid.appendChild(bookCard(b)));
    c.appendChild(grid);
  }

  /* ============================================================
     视图：风格与蒸馏
     ============================================================ */
  async function loadStyles() {
    try {
      const r = await GET('/api/styles');
      S.styles = (r && r.styles) || [];
    } catch (e) {
      S.styles = [];
      toast('风格库加载失败', e.message, 'err');
    }
    try {
      const r = await GET('/api/distill');
      S.distills = (r && r.items) || [];
    } catch (e) { S.distills = []; }
  }

  function styleCard(s) {
    const g = s.guidelines || {};
    const lines = [];
    const order = ['narrative_voice', 'sentence', 'diction', 'rhythm', 'dialogue', 'emotional'];
    order.forEach(k => {
      if (g[k]) lines.push(`<div><b>${esc(GLAB[k] || k)}</b>${esc(g[k])}</div>`);
    });
    Object.keys(g).forEach(k => {
      if (order.indexOf(k) >= 0) return;
      if (k === 'forbidden' || k === '_verify_warnings') return;
      if (g[k] && typeof g[k] === 'string') lines.push(`<div><b>${esc(k)}</b>${esc(g[k])}</div>`);
    });
    const forb = Array.isArray(g.forbidden) ? g.forbidden : [];
    return el(`<div class="style-card" data-key="${esc(s.key)}">
      <div class="sc-head">
        <div class="sc-name">${esc(s.name)}</div>
        <span class="tag ${s.kind === 'preset' ? '' : 'info'}">${s.kind === 'preset' ? '内置' : esc(s.kind)}</span>
      </div>
      <div class="sc-desc">${esc(s.description || '')}</div>
      <div class="sc-gl">${lines.join('') || '<span class="muted">（无风格说明）</span>'}</div>
      ${forb.length ? `<div class="forbidden-list">${forb.map(f => `<span>${esc(f)}</span>`).join('')}</div>` : ''}
      <div class="sc-foot">
        <span class="muted small">${s.word_count ? num(s.word_count) + ' 字样本' : ''}</span>
        <button class="btn sm right" data-act="style-detail" data-key="${esc(s.key)}">详情</button>
      </div>
    </div>`);
  }

  const GLAB = {
    narrative_voice: '视角', sentence: '句式', diction: '用词', rhythm: '节奏',
    dialogue: '对话', emotional: '情绪',
  };

  function renderStyles() {
    S.view = 'styles';
    setActiveNav('styles');
    const preset = S.styles.filter(s => s.kind === 'preset');
    const custom = S.styles.filter(s => s.kind !== 'preset');
    setTopbar('风格与蒸馏', `内置 ${preset.length} 个预设 · 自定义 ${custom.length} 个`, [
      { label: '上传书蒸馏', kind: 'primary', icon: 'upload', act: 'distill-file' },
      { label: '链接蒸馏', icon: 'link', act: 'distill-url' },
      { label: '回书架', icon: 'books', act: 'go-shelf' },
    ]);

    const c = $('#content');
    c.innerHTML = '';

    c.appendChild(el(`<div class="section">
      <div class="section-title">内置风格预设</div>
      <div class="section-desc">选一个直接用于写作</div>
    </div>`));
    const g1 = el('<div class="style-grid"></div>');
    preset.forEach(s => g1.appendChild(styleCard(s)));
    c.appendChild(g1);

    if (custom.length) {
      c.appendChild(el(`<div class="section">
        <div class="section-title">自定义 / 蒸馏风格</div>
        <div class="section-desc">从样书或链接里提炼出来的文风</div>
      </div>`));
      const g2 = el('<div class="style-grid"></div>');
      custom.forEach(s => g2.appendChild(styleCard(s)));
      c.appendChild(g2);
    }

    c.appendChild(el(`<div class="section">
      <div class="section-title">蒸馏记录</div>
      <div class="section-desc">最近的蒸馏任务</div>
    </div>`));
    if (!S.distills.length) {
      c.appendChild(el(`<div class="empty">
        ${ico('flask', 30)}
        <div class="empty-title">还没有蒸馏记录</div>
        <div class="empty-desc">上传一本 txt / epub / pdf，或给一个链接，自动提炼文风</div>
      </div>`));
    } else {
      const list = el('<div class="issue-list"></div>');
      S.distills.forEach(d => {
        const st = d.status;
        const cls = st === 'done' ? 'ok' : (st === 'failed' ? 'err' : 'warn');
        list.appendChild(el(`<div class="issue ${st === 'failed' ? 'error' : 'tip'}">
          <div class="issue-head">
            <span class="tag ${cls}">${esc(d.step || st || '—')}</span>
            <span class="issue-where">${esc(d.source_name || d.source_url || '')}</span>
            <span class="right muted small">${esc(d.created_at || '')}</span>
          </div>
          ${d.message ? `<div class="issue-what">${esc(d.message)}</div>` : ''}
          ${d.style_key ? `<div class="issue-basis">风格 key：${esc(d.style_key)}</div>` : ''}
        </div>`));
      });
      c.appendChild(list);
    }
  }

  /* ============================================================
     新建小说
     ============================================================ */
  function openNewBook() {
    const styleOpts = S.styles.map(s =>
      `<option value="${esc(s.key)}"${s.kind === 'preset' ? ' selected' : ''}>${esc(s.name)}${s.kind === 'preset' ? '（内置）' : '（蒸馏）'}</option>`
    ).join('');
    openModal('新建小说', `
      <div id="nbErr"></div>
      <div class="form-grid">
        <label class="field full"><span class="lab">标题 <i>必填</i></span>
          <input class="input" id="nbTitle" placeholder="例如：雨夜错单"></label>
        <label class="field"><span class="lab">类型</span>
          <input class="input" id="nbGenre" placeholder="城市悬疑 / 都市写实 / 科幻…"></label>
        <label class="field"><span class="lab">主题</span>
          <input class="input" id="nbTheme" placeholder="一句话说清这本书在讲什么"></label>
        <label class="field full"><span class="lab">梗概</span>
          <textarea id="nbLogline" placeholder="主角是谁、遇到什么事、最后怎么样"></textarea></label>
        <label class="field full"><span class="lab">主人公</span>
          <textarea id="nbProtagonist" placeholder="名字、年龄、职业、性格特点、想要什么"></textarea></label>
        <label class="field full"><span class="lab">剧情</span>
          <textarea id="nbPlot" placeholder="故事主线怎么走"></textarea></label>
        <label class="field"><span class="lab">转折点 <i>每行一个</i></span>
          <textarea id="nbTurning" placeholder="发现照片&#10;认出双胞胎兄弟"></textarea></label>
        <label class="field"><span class="lab">伏笔 <i>每行一个</i></span>
          <textarea id="nbForeshadow" placeholder="照片折痕"></textarea></label>
        <label class="field"><span class="lab">解伏笔 <i>每行一个</i></span>
          <textarea id="nbResolution" placeholder="折痕来源"></textarea></label>
        <label class="field"><span class="lab">目标字数</span>
          <input class="input" id="nbWords" type="number" value="20000" min="0" step="1000"></label>
        <label class="field"><span class="lab">风格</span>
          <select id="nbStyle">${styleOpts}</select></label>
      </div>
    `, `<button class="btn" data-act="close-modal">取消</button>
         <button class="btn primary" data-act="submit-book">${ico('check', 15)} 创建</button>`);
    setTimeout(() => { const t = $('#nbTitle'); if (t) t.focus(); }, 60);
  }

  function linesToArr(v) {
    return String(v || '').split('\n').map(s => s.trim()).filter(Boolean);
  }

  async function submitNewBook() {
    const errBox = $('#nbErr');
    const title = ($('#nbTitle') || {}).value || '';
    if (!title.trim()) {
      errBox.innerHTML = '<div class="err-box">请先给小说起个标题</div>';
      return;
    }
    const body = {
      title: title.trim(),
      genre: ($('#nbGenre') || {}).value || '',
      theme: ($('#nbTheme') || {}).value || '',
      logline: ($('#nbLogline') || {}).value || '',
      protagonist: ($('#nbProtagonist') || {}).value || '',
      plot: ($('#nbPlot') || {}).value || '',
      turning_points: linesToArr(($('#nbTurning') || {}).value),
      foreshadows: linesToArr(($('#nbForeshadow') || {}).value),
      resolutions: linesToArr(($('#nbResolution') || {}).value),
      style_id: ($('#nbStyle') || {}).value || '',
      target_words: Number(($('#nbWords') || {}).value) || 0,
    };
    const btn = $('[data-act="submit-book"]');
    if (btn) { btn.disabled = true; btn.textContent = '创建中…'; }
    try {
      const r = await POST('/api/books', body);
      closeModal();
      toast('已创建', '《' + (r.book.title || body.title) + '》已进书架', 'ok');
      await loadBooks();
      renderShelf();
      if (r.book && r.book.slug) openBook(r.book.slug);
    } catch (e) {
      errBox.innerHTML = `<div class="err-box">${esc(e.message)}</div>`;
      if (btn) { btn.disabled = false; btn.innerHTML = ico('check', 15) + ' 创建'; }
    }
  }

  /* ============================================================
     打开一本小说 —— 工作台（8 阶段）
     ============================================================ */
  async function openBook(slug) {
    try {
      const r = await GET('/api/books/' + encodeURIComponent(slug));
      S.book = r.book;
      S.chapters = r.chapters || [];
      S.review = null; S.deai = null; S.consistency = null;
      renderBook();
    } catch (e) {
      toast('打不开这本书', e.message, 'err');
    }
  }

  const STEPS = [
    { key: 'outline', label: '设定' },
    { key: 'characters', label: '人物' },
    { key: 'writing', label: '写作' },
    { key: 'review', label: '校验' },
    { key: 'deai', label: '去AI味' },
    { key: 'export', label: '导出' },
  ];

  function renderBook() {
    const b = S.book;
    if (!b) return;
    S.view = 'book';
    setActiveNav('');
    const target = Number(b.target_words) || 0;
    const done = Number(b.word_count) || 0;
    const pct = target ? clamp(Math.round(done * 100 / target), 0, 100) : 0;
    setTopbar(b.title, `${b.genre || '未分类'} · ${num(done)} 字${target ? ' / ' + num(target) : ''}`, [
      { label: '人物卡', icon: 'users', act: 'book-chars' },
      { label: '写作', kind: 'primary', icon: 'pen', act: 'book-write' },
      { label: '校验', icon: 'clipboardcheck', act: 'book-review' },
      { label: '连贯性', icon: 'search', act: 'consistency-full' },
      { label: '去AI味', icon: 'wand', act: 'book-deai' },
      { label: '导出', icon: 'download', act: 'book-export' },
      { label: '回书架', icon: 'books', act: 'go-shelf' },
    ]);

    const c = $('#content');
    c.innerHTML = '';

    /* 流程条 */
    const prog = b.progress || {};
    c.appendChild(el(`<div class="card">
      <div class="card-head">
        <div class="card-title">流程进度</div>
        <div class="card-desc">${esc(b.logline || '')}</div>
        <div class="right"><span class="tag">${num(done)} 字</span></div>
      </div>
      <div class="row wrap" style="gap:8px">
        ${STEPS.map((s, i) => `
          <span class="tag ${prog[s.key] ? 'ok' : ''}">${prog[s.key] ? ico('check', 12) : ''} ${i + 1}. ${esc(s.label)}</span>
        `).join('')}
      </div>
      <div class="progress-bar v5-bar" style="margin-top:12px"><i class="v5-bar-fill" style="width:${pct}%"></i></div>
      <div class="row small muted" style="margin-top:6px">
        <span>目标 ${target ? num(target) + ' 字' : '未设'}</span>
        <span>${S.chapters.length} 章</span>
        <span>风格：${esc((S.styles.find(x => x.key === b.style_id) || {}).name || b.style_id || '未选')}</span>
        <span class="right">${b.status || 'draft'} / ${b.stage || 'outline'}</span>
      </div>
    </div>`));

    /* 设定 */
    c.appendChild(el(`<div class="card">
      <div class="card-head"><div class="card-title">设定</div>
        <div class="right"><button class="btn sm" data-act="book-edit">${ico('pen', 13)} 编辑</button></div>
      </div>
      <dl class="kv">
        <dt>主题</dt><dd>${esc(b.theme || '—')}</dd>
        <dt>梗概</dt><dd>${esc(b.logline || '—')}</dd>
        <dt>主人公</dt><dd>${esc(b.protagonist || '—')}</dd>
        <dt>剧情</dt><dd>${esc(b.plot || '—')}</dd>
        <dt>转折点</dt><dd>${(b.turning_points || []).length
          ? `<ul class="list-plain">${b.turning_points.map(x => `<li>${esc(x)}</li>`).join('')}</ul>`
          : '—'}</dd>
        <dt>伏笔</dt><dd>${(b.foreshadows || []).length
          ? `<ul class="list-plain">${b.foreshadows.map(x => `<li>${esc(x)}</li>`).join('')}</ul>`
          : '—'}</dd>
        <dt>解伏笔</dt><dd>${(b.resolutions || []).length
          ? `<ul class="list-plain">${b.resolutions.map(x => `<li>${esc(x)}</li>`).join('')}</ul>`
          : '—'}</dd>
      </dl>
    </div>`));

    /* 章节 */
    c.appendChild(el(`<div class="card">
      <div class="card-head"><div class="card-title">章节</div>
        <div class="card-desc">${S.chapters.length} 章</div>
        <div class="right"><button class="btn sm" data-act="book-write">${ico('pen', 13)} 写下一章</button></div>
      </div>
      <div class="chapter-list" id="chList"></div>
    </div>`));
    const cl = $('#chList');
    if (!S.chapters.length) {
      cl.appendChild(el(`<div class="empty" style="padding:26px">
        ${ico('notebook', 26)}
        <div class="empty-title">还没有章节</div>
        <div class="empty-desc">点「写下一章」，AI 会按你的设定写正文</div>
      </div>`));
    } else {
      S.chapters.forEach(ch => {
        cl.appendChild(el(`<div class="chapter-row" data-cid="${ch.id}">
          <span class="ch-idx">第${ch.chapter_index}章</span>
          <span class="ch-title">${esc(ch.title || '(未命名)')}</span>
          <span class="ch-meta">${num(ch.word_count)} 字</span>
          <span class="tag ${ch.status === 'written' || ch.status === 'finalized' ? 'ok' : ''}">${esc(ch.status || '—')}</span>
          <button class="btn xs" data-act="chapter-view" data-cid="${ch.id}">查看</button>
          <button class="btn xs" data-act="chapter-del" data-cid="${ch.id}">删除</button>
        </div>`));
      });
    }

    /* 校验 */
    c.appendChild(el(`<div class="card" id="reviewCard">
      <div class="card-head">
        <div class="card-title">角色校验</div>
        <div class="card-desc">人物一致性 · 前后衔接 · 伏笔覆盖</div>
        <div class="right"><button class="btn sm" data-act="book-review">${ico('clipboardcheck', 13)} 开始校验</button></div>
      </div>
      <div id="reviewBody" class="muted small">还没校验过</div>
    </div>`));

    /* 连贯性复查 */
    c.appendChild(el(`<div class="card" id="consistencyCard">
      <div class="card-head">
        <div class="card-title">连贯性复查</div>
        <div class="card-desc">实体 · 时间线 · 数值 · 伏笔 · 在场 · 称谓（机械查 + AI 复核）</div>
        <div class="right">
          <button class="btn sm" data-act="consistency-mech">${ico('search', 13)} 机械检查</button>
          <button class="btn sm primary" data-act="consistency-full">${ico('clipboardcheck', 13)} 完整复查</button>
        </div>
      </div>
      <div id="consistencyBody" class="muted small">还没复查过</div>
    </div>`));

    /* 去 AI 味 */
    c.appendChild(el(`<div class="card" id="deaiCard">
      <div class="card-head">
        <div class="card-title">去 AI 味</div>
        <div class="card-desc">统计式改写，可预览后再决定采用</div>
        <div class="right"><button class="btn sm" data-act="book-deai">${ico('wand', 13)} 生成建议</button></div>
      </div>
      <div id="deaiBody" class="muted small">还没跑过去 AI 味</div>
    </div>`));

    /* 导出 */
    c.appendChild(el(`<div class="card">
      <div class="card-head">
        <div class="card-title">导出</div>
        <div class="card-desc">TXT / EPUB</div>
        <div class="right"><button class="btn sm primary" data-act="book-export">${ico('download', 13)} 导出</button></div>
      </div>
      <div class="row wrap">
        ${b.txt_path ? `<span class="tag ok">TXT 已导出</span>` : '<span class="tag">TXT 未导出</span>'}
        ${b.epub_path ? `<span class="tag ok">EPUB 已导出</span>` : '<span class="tag">EPUB 未导出</span>'}
        <span class="right"></span>
        <button class="btn sm" data-act="download" data-fmt="txt" ${b.txt_path ? '' : 'disabled'}>下载 TXT</button>
        <button class="btn sm" data-act="download" data-fmt="epub" ${b.epub_path ? '' : 'disabled'}>下载 EPUB</button>
        <button class="btn sm danger" data-act="book-delete">${ico('trash', 13)} 删除小说</button>
      </div>
    </div>`));
  }

  /* ============================================================
     人物补全
     ============================================================ */
  async function doEnrich() {
    if (!S.book) return;
    const b = S.book;
    const btn = $('[data-act="book-chars"]');
    if (btn) { btn.disabled = true; btn.textContent = '补全中…'; }
    toast('人物补全', 'AI 正在补全人物卡，大约 10–40 秒…');
    try {
      const r = await POST('/api/books/' + encodeURIComponent(b.slug) + '/protagonist', {});
      S.book = r.book || b;
      const chars = (r.protagonist_ai && r.protagonist_ai.characters) || [];
      if (!chars.length) {
        toast('人物补全', 'AI 没返回人物卡，检查一下主人公设定', 'err');
      } else {
        toast('人物补全完成', '共 ' + chars.length + ' 个人物', 'ok');
      }
      renderBook();
      showCharacters(chars);
    } catch (e) {
      toast('人物补全失败', e.message, 'err');
    } finally {
      if (btn) { btn.disabled = false; btn.innerHTML = ico('users', 15) + ' 人物卡'; }
    }
  }

  function charCard(c) {
    const rows = [];
    const skip = { name: 1 };
    Object.keys(c || {}).forEach(k => {
      if (skip[k]) return;
      const v = c[k];
      if (v === null || v === undefined || v === '') return;
      if (Array.isArray(v)) {
        rows.push(`<div class="char-line"><b>${esc(k)}</b>${v.map(x => esc(typeof x === 'object' ? JSON.stringify(x) : x)).join('、')}</div>`);
      } else if (typeof v === 'object') {
        rows.push(`<div class="char-line"><b>${esc(k)}</b>${esc(JSON.stringify(v))}</div>`);
      } else {
        rows.push(`<div class="char-line"><b>${esc(k)}</b>${esc(v)}</div>`);
      }
    });
    return el(`<div class="char-card">
      <div class="char-name">${esc(c.name || '(未命名)')}</div>
      ${rows.join('')}
    </div>`);
  }

  function showCharacters(chars) {
    const list = (chars && chars.length) ? chars : [];
    const html = list.length
      ? `<div class="char-grid">${list.map(c => charCard(c).outerHTML).join('')}</div>`
      : '<div class="muted small">还没有人物卡，点「人物卡」让 AI 补全</div>';
    openDetail('人物卡', html);
  }

  async function openCharacters() {
    if (!S.book) return;
    const chars = (S.book.protagonist_ai && S.book.protagonist_ai.characters) || [];
    if (!chars.length) { await doEnrich(); return; }
    showCharacters(chars);
  }

  /* ============================================================
     写作（SSE 流式）
     ============================================================ */
  function openWrite() {
    if (!S.book) return;
    const last = S.chapters.length
      ? Math.max.apply(null, S.chapters.map(c => Number(c.chapter_index) || 0)) : 0;
    const styleOpts = S.styles.map(s =>
      `<option value="${esc(s.key)}"${s.key === S.book.style_id ? ' selected' : ''}>${esc(s.name)}</option>`).join('');
    openModal('写一章', `
      <div id="wErr"></div>
      <div class="form-grid">
        <label class="field"><span class="lab">第几章</span>
          <input class="input" id="wIdx" type="number" value="${last + 1}" min="1"></label>
        <label class="field"><span class="lab">字数</span>
          <input class="input" id="wWords" type="number" value="2000" min="100" step="100"></label>
        <label class="field full"><span class="lab">本章大纲 <i>可留空</i></span>
          <textarea id="wOutline" placeholder="这一章要推进什么"></textarea></label>
        <label class="field full"><span class="lab">用哪个风格</span>
          <select id="wStyle">${styleOpts}</select></label>
      </div>
    `, `<button class="btn" data-act="close-modal">取消</button>
         <button class="btn primary" data-act="start-write">${ico('play', 15)} 开始写</button>`, true);
  }

  async function startWrite() {
    if (S.writing) return;
    const b = S.book;
    const idx = Number(($('#wIdx') || {}).value) || 1;
    const words = Number(($('#wWords') || {}).value) || 2000;
    const outline = ($('#wOutline') || {}).value || '';
    const style_id = ($('#wStyle') || {}).value || '';

    /* 切到流式视图 */
    closeModal();
    const c = $('#content');
    c.innerHTML = '';
    c.appendChild(el(`<div class="card">
      <div class="card-head">
        <div class="card-title">正在写第 ${idx} 章</div>
        <div class="right"><div class="word-meter"><span class="now" id="wNow">0</span>
          <span class="goal">/ ${num(words)} 字</span></div></div>
      </div>
      <div class="stage-line" id="wStage">${ico('sparkles', 15)} 准备中…</div>
      <div class="stream-box"><div class="stream-text" id="wText"><span class="muted" id="wWait">模型正在构思这一章，几十秒后开始出字…</span></div></div>
      <div class="row" style="margin-top:12px">
        <button class="btn sm" data-act="go-shelf">回书架</button>
        <span class="right muted small" id="wHint">流式输出中，边写边显示</span>
      </div>
    </div>`));

    S.writing = true;
    const txt = $('#wText');
    const stage = $('#wStage');
    const now = $('#wNow');
    const hint = $('#wHint');      // 右上角状态标签（流式输出中…）
    const waitTip = $('#wWait');   // ★ 正文区的等待提示（「模型正在构思…」）
    // ★★ 坑：#wHint 和 #wWait 是**两个不同的元素**——
    //   #wHint = 右上角状态标签；#wWait = 正文里的等待提示。
    //   「已等待 N 秒」要更新 #wWait（正文提示），
    //   之前写成 $('#wHint') → 改的是右上角标签，正文提示永远不变。

    /* ★★ 客户端「匀速吐字」——
       后端把整章生成完之后，会把正文切成 120 字一块、10ms 一块地吐出来
       （实测 890 字 8 块、总共 0.09 秒）→ **人眼看不出在流式**，
       前面那段等 AI 的十几秒又是死的。
       → 这里在收到 delta 后放进缓冲队列，由一个定时器按
         「每帧 ~14 字、每帧 ~40ms」的节奏**逐帧补上**，
         于是正文是**看着一个字一个字长出来**的，而不是一瞬间全出来。
       （不改后端，纯前端呈现层；缓冲清空后立刻结束，不会拖慢保存。） */
    const REVEAL_CHARS = 14;      // 每帧显示的字数
    const REVEAL_MS = 40;         // 每帧间隔
    let queue = '';               // 待显示的正文
    let shown = 0;                // 已显示的字符数
    let revealTimer = 0;
    let revealDone = false;       // 流结束后把剩余的一次性补完

    function paintStream() {
      if (shown < queue.length) {
        shown = Math.min(queue.length, shown + REVEAL_CHARS);
        txt.innerHTML = esc(queue.slice(0, shown)) + '<span class="cursor"></span>';
        now.textContent = num(queue.slice(0, shown).replace(/\s/g, '').length);
        const box = $('.stream-box');
        if (box) box.scrollTop = box.scrollHeight;
      } else if (revealDone && revealTimer) {
        clearInterval(revealTimer);
        revealTimer = 0;
        txt.innerHTML = esc(queue);
      }
    }
    function pushDelta(t) {
      queue += t || '';
      if (!revealTimer) revealTimer = setInterval(paintStream, REVEAL_MS);
      paintStream();
    }
    function flushAll() {
      revealDone = true;
      if (queue) {
        shown = queue.length;
        paintStream();
      }
    }

    /* 「等 AI」的十几秒不能是死的 —— 每秒刷新一次已等待秒数 */
    let waited = 0;
    const waitTick = setInterval(() => {
      waited += 1;
      if (waitTip && waitTip.textContent.indexOf('模型正在构思') >= 0) {
        waitTip.textContent = '模型正在构思这一章，已等待 ' + waited + ' 秒…';
      }
    }, 1000);
    if (waitTip) waitTip.textContent = '模型正在构思这一章，已等待 0 秒…';

    try {
      const res = await fetch(API + '/api/books/' + encodeURIComponent(b.slug) + '/write', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ chapter_index: idx, words, outline, style_id }),
      });
      if (!res.ok) {
        let msg = 'HTTP ' + res.status;
        try { const j = await res.json(); if (j && j.detail) msg = j.detail; } catch (e) { /* ignore */ }
        throw new Error(msg);
      }
      const reader = res.body.getReader();
      const dec = new TextDecoder('utf-8');
      let pending = '';
      let gotDone = false;
      let gotErr = null;


      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        pending += dec.decode(value, { stream: true });
        let idx2;
        while ((idx2 = pending.indexOf('\n\n')) >= 0) {
          const chunk = pending.slice(0, idx2);
          pending = pending.slice(idx2 + 2);
          const ev = parseSSE(chunk);
          if (!ev) continue;
          if (ev.event === 'stage') {
            const d = ev.data || {};
            stage.innerHTML = ico('sparkles', 15) + ' ' + esc((d.stage || '') + (d.message ? ' · ' + d.message : ''));
          } else if (ev.event === 'delta') {
            const waitEl = $('#wWait');
            if (waitEl) waitEl.remove();
            if (waitTip && waitTip.textContent.indexOf('模型正在构思') >= 0) {
              waitTip.textContent = '正文正在逐字显示…';
            }
            pushDelta((ev.data && ev.data.text) || '');
          } else if (ev.event === 'error') {
            gotErr = (ev.data && ev.data.message) || '写作失败';
          } else if (ev.event === 'done') {
            gotDone = true;
            const d = ev.data || {};
            /* ★ 不在这里一次性 flushAll() —— 那会把「逐字显示」变成「一瞬间全出」。
               让 reveal 定时器自己把剩余的吐完（通常 1–3 秒），
               正文显示完再由 finally 回填书籍页。 */
            now.textContent = num(d.word_count || queue.length);
            stage.innerHTML = ico('check', 15) + ' ' + esc('完成 · ' + num(d.word_count || 0) + ' 字');
            hint.textContent = '写完了，正在刷新…';
            /* 流已结束 → 允许定时器在把剩余正文播完后自行收尾 */
            revealDone = true;
          }
        }
      }
      /* ★ 正常结束：**不要**在这里清定时器 —— 让「逐字显示」自己播完，
         播完后 paintStream() 会自己 clearInterval 并置 revealDone。
         只有出错/中断才需要一次性把剩余的补上（不能让用户卡在半截）。 */
      if (gotErr || !gotDone) {
        if (revealTimer) { clearInterval(revealTimer); revealTimer = 0; }
        flushAll();
      }
      if (gotErr) {
        stage.classList.add('err');
        stage.innerHTML = ico('warning', 15) + ' ' + esc(gotErr);
        toast('写作失败', gotErr, 'err');
      } else if (gotDone) {
        toast('写完了', '第 ' + idx + ' 章已保存', 'ok');
      } else {
        stage.classList.add('err');
        stage.innerHTML = ico('warning', 15) + ' 连接中断，没有拿到完整章节';
        toast('写作中断', '连接提前结束', 'err');
      }
    } catch (e) {
      stage.classList.add('err');
      stage.innerHTML = ico('warning', 15) + ' ' + esc(e.message);
      toast('写作失败', e.message, 'err');
    } finally {
      clearInterval(waitTick);
      S.writing = false;
      /* ★ 等「逐字显示」播完再回填书籍页 —— 否则 finally 里的
         openBook() 会立刻把流式视图换掉，用户根本没看到字在长。 */
      try {
        const until = Date.now() + 8000;
        while (revealTimer && Date.now() < until) {
          await new Promise(r => setTimeout(r, 120));
        }
      } catch (e) { /* ignore */ }
      await loadBooks();
      await openBook(b.slug);
    }
  }

  function parseSSE(chunk) {
    let event = 'message';
    let data = '';
    chunk.split('\n').forEach(line => {
      if (line.indexOf('event:') === 0) event = line.slice(6).trim();
      else if (line.indexOf('data:') === 0) data += line.slice(5).trim();
    });
    if (!data) return null;
    try { return { event, data: JSON.parse(data) }; }
    catch (e) { return { event, data: { text: data } }; }
  }

  /* ============================================================
     校验
     ============================================================ */
  function renderReview(r) {
    const body = $('#reviewBody');
    if (!body) return;
    if (!r) { body.className = 'muted small'; body.textContent = '还没校验过'; return; }
    const iss = r.issues || [];
    const sev = (s) => (String(s || '').toLowerCase() === 'error' ? 'error'
      : (String(s || '').toLowerCase() === 'warning' ? 'warning' : 'tip'));
    const sevLabel = { error: '严重', warning: '警告', tip: '提示' };
    body.className = '';
    body.innerHTML = `
      <div class="score-grid">
        <div class="score-box"><div class="sb-lab">综合评分</div>
          <div class="sb-val ${r.score >= 80 ? 'good' : (r.score < 60 ? 'bad' : '')}">${Number(r.score || 0).toFixed(1)}</div></div>
        <div class="score-box"><div class="sb-lab">人物准确度</div>
          <div class="sb-val">${esc(r.character_accuracy)}</div></div>
        <div class="score-box"><div class="sb-lab">前后衔接</div>
          <div class="sb-val">${esc(r.continuity)}</div></div>
        <div class="score-box"><div class="sb-lab">伏笔覆盖</div>
          <div class="sb-val">${esc(r.foreshadow_coverage)}</div></div>
      </div>
      ${r.summary ? `<div class="issue-what" style="margin-bottom:12px">${esc(r.summary)}</div>` : ''}
      ${iss.length ? `<div class="issue-list">${iss.map(i => `
        <div class="issue ${sev(i.severity)}">
          <div class="issue-head">
            <span class="issue-sev">${esc(sevLabel[sev(i.severity)] || i.severity || '提示')}</span>
            <span class="issue-where">${esc(i.where || '')}</span>
          </div>
          <div class="issue-what">${esc(i.what || '')}</div>
          ${i.fix ? `<div class="issue-fix"><b>改法</b>${esc(i.fix)}</div>` : ''}
          ${i.basis ? `<div class="issue-basis"><b>依据</b>${esc(i.basis)}</div>` : ''}
        </div>`).join('')}</div>`
      : '<div class="muted small">没有发现问题</div>'}`;
  }

  async function doReview() {
    if (!S.book) return;
    const body = $('#reviewBody');
    const btn = $('[data-act="book-review"]');
    if (btn) { btn.disabled = true; btn.textContent = '校验中…'; }
    if (body) {
      body.className = '';
      body.innerHTML = `<div class="busy-line">${ico('refresh', 15, 'spin')} 正在校验全书，约 10–60 秒…</div>`;
    }
    toast('角色校验', 'AI 正在逐章核对人物与衔接…');
    try {
      const r = await POST('/api/books/' + encodeURIComponent(S.book.slug) + '/review', {});
      S.review = r.review;
      renderReview(r.review);
      const n = ((r.review && r.review.issues) || []).length;
      toast('校验完成', '共 ' + n + ' 条问题', 'ok');
      S.book = r.book || S.book;
    } catch (e) {
      if (body) {
        body.className = '';
        body.innerHTML = `<div class="err-box">${esc(e.message)}</div>`;
      }
      toast('校验失败', e.message, 'err');
    } finally {
      if (btn) { btn.disabled = false; btn.innerHTML = ico('clipboardcheck', 13) + ' 开始校验'; }
    }
  }

  /* ============================================================
     连贯性复查
     ============================================================ */
  const LAYER_LABEL = {
    plot: '剧情逻辑', character: '人物一致', continuity: '前后衔接',
    voice: '人物声音', scene: '场面落实', ai_voice: 'AI 味',
    timeline: '时间线', entity: '实体称谓', number: '数值',
    foreshadow: '伏笔台账',
  };
  const SEV_LABEL = { error: '严重', warning: '警告', tip: '提示' };

  function renderConsistency(d) {
    const body = $('#consistencyBody');
    if (!body) return;
    if (!d || !d.issues) {
      body.className = 'muted small';
      body.textContent = '还没复查过';
      return;
    }
    const iss = d.issues || [];
    const st = d.stats || {};
    const sev = (s) => (String(s || '').toLowerCase() === 'error' ? 'error'
      : (String(s || '').toLowerCase() === 'warning' ? 'warning' : 'tip'));
    const layerOf = (i) => LAYER_LABEL[i.layer] || i.layer || '前后衔接';
    body.className = '';
    body.innerHTML = `
      <div class="score-grid">
        <div class="score-box"><div class="sb-lab">问题总数</div>
          <div class="sb-val ${st.by_severity && st.by_severity.error ? 'bad' : ''}">${iss.length}</div></div>
        <div class="score-box"><div class="sb-lab">严重</div>
          <div class="sb-val">${(st.by_severity && st.by_severity.error) || 0}</div></div>
        <div class="score-box"><div class="sb-lab">警告</div>
          <div class="sb-val">${(st.by_severity && st.by_severity.warning) || 0}</div></div>
        <div class="score-box"><div class="sb-lab">可一键修正</div>
          <div class="sb-val good">${st.auto_fixable || 0}</div></div>
      </div>
      ${d.summary ? `<div class="issue-what" style="margin-bottom:12px">${esc(d.summary)}</div>` : ''}
      ${iss.length ? `<div class="issue-list">${iss.map((i, n) => `
        <div class="issue ${sev(i.severity)}">
          <div class="issue-head">
            <span class="issue-sev">${esc(SEV_LABEL[sev(i.severity)] || i.severity || '提示')}</span>
            <span class="issue-where">${esc(layerOf(i))}</span>
            <span class="issue-where">${esc(i.where || '')}</span>
            ${i.auto_fixable ? '<span class="tag info">可自动修正</span>' : ''}
          </div>
          ${i.quote ? `<div class="issue-what" style="font-family:var(--nv-mono,monospace);font-size:12px;color:var(--nv-text-2)">「${esc(i.quote)}」</div>` : ''}
          <div class="issue-what">${esc(i.what || '')}</div>
          ${i.fix ? `<div class="issue-fix"><b>改法</b>${esc(i.fix)}</div>` : ''}
          ${i.basis ? `<div class="issue-basis"><b>依据</b>${esc(i.basis)}</div>` : ''}
          ${i.conflict_with ? `<div class="issue-basis"><b>对照</b>${esc(i.conflict_with)}</div>` : ''}
          <div class="row" style="margin-top:8px;gap:6px">
            <button class="btn xs" data-act="consistency-revise" data-ch="${esc(chapterOf(i))}" data-n="${n}">${ico('pen', 12)} 修正这一章</button>
          </div>
        </div>`).join('')}</div>`
      : '<div class="muted small">没有发现连贯性问题</div>'}
      ${iss.length ? `<div class="row wrap" style="margin-top:12px;gap:8px">
        <button class="btn sm" data-act="consistency-autofix">${ico('wand', 13)} 一键修正可自动处理的</button>
        <span class="muted small">只改拼写 / 别名 / 称谓 / 数值这类机械问题</span>
      </div>` : ''}`;
  }

  function chapterOf(i) {
    const w = String(i.where || '');
    const m = w.match(/第\s*(\d+)\s*章/);
    return m ? m[1] : '';
  }

  async function doConsistency(mode) {
    if (!S.book) return;
    const body = $('#consistencyBody');
    const btns = $$('[data-act="consistency-mech"], [data-act="consistency-full"]');
    btns.forEach(x => { x.disabled = true; });
    if (body) {
      body.className = '';
      body.innerHTML = `<div class="busy-line">${ico('refresh', 15, 'spin')} ${mode === 'mech' ? '正在做机械连贯性检查…' : '正在做完整连贯性复查（机械 + AI 复核），约 10–60 秒…'}</div>`;
    }
    toast('连贯性复查', mode === 'mech' ? '正在逐项核对实体 / 时间线 / 数值 / 伏笔…' : 'AI 正在复核机械发现并补充遗漏…');
    try {
      let r;
      if (mode === 'mech') {
        r = await POST('/api/books/' + encodeURIComponent(S.book.slug) + '/consistency', {});
      } else {
        r = await GET('/api/books/' + encodeURIComponent(S.book.slug) + '/consistency');
      }
      S.consistency = r;
      renderConsistency(r);
      const n = (r.issues || []).length;
      toast('复查完成', '共 ' + n + ' 条问题', 'ok');
    } catch (e) {
      if (body) {
        body.className = '';
        body.innerHTML = `<div class="err-box">${esc(e.message)}</div>`;
      }
      toast('复查失败', e.message, 'err');
    } finally {
      btns.forEach(x => { x.disabled = false; });
    }
  }

  async function doConsistencyAutoFix() {
    if (!S.book) return;
    const btns = $$('[data-act="consistency-autofix"]');
    btns.forEach(x => { x.disabled = true; });
    try {
      const r = await POST('/api/books/' + encodeURIComponent(S.book.slug) + '/consistency',
        { apply_auto_fix: true });
      S.consistency = r;
      renderConsistency(r);
      const ap = r.applied || {};
      toast('一键修正完成',
        '改了 ' + (ap.chapters_changed || 0) + ' 章，剩 ' + (r.issues || []).length + ' 条待人工/AI 处理',
        'ok');
      // ★ 修正后刷新章节（正文变了）
      const bk = await GET('/api/books/' + encodeURIComponent(S.book.slug));
      S.book = bk.book; S.chapters = bk.chapters || [];
    } catch (e) {
      toast('一键修正失败', e.message, 'err');
    } finally {
      btns.forEach(x => { x.disabled = false; });
    }
  }

  async function doConsistencyRevise(chapterIndex, issueIdx) {
    if (!S.book) return;
    const idx = parseInt(chapterIndex, 10);
    if (!idx) { toast('定位不到章节', '这条问题没有「第N章」定位', 'err'); return; }
    const issues = (S.consistency && S.consistency.issues) || [];
    const mine = issues.filter(i => chapterOf(i) === String(idx));
    if (!mine.length) { toast('没有问题可修', '第' + idx + '章没有匹配的问题', 'err'); return; }

    openModal('重写第 ' + idx + ' 章',
      `<div class="muted small" style="margin-bottom:10px">
         将按下面 ${mine.length} 条问题重写<b>第 ${idx} 章</b>。其它章节保持不动。
       </div>
       <div class="issue-list">${mine.map(i => `
         <div class="issue ${i.severity === 'error' ? 'error' : (i.severity === 'warning' ? 'warning' : 'tip')}">
           <div class="issue-head">
             <span class="issue-sev">${esc(SEV_LABEL[i.severity] || '提示')}</span>
             <span class="issue-where">${esc(LAYER_LABEL[i.layer] || i.layer)}</span>
             <span class="issue-where">${esc(i.where || '')}</span>
           </div>
           <div class="issue-what">${esc(i.what || '')}</div>
           ${i.fix ? `<div class="issue-fix"><b>改法</b>${esc(i.fix)}</div>` : ''}
           ${i.basis ? `<div class="issue-basis"><b>依据</b>${esc(i.basis)}</div>` : ''}
         </div>`).join('')}</div>
       <div id="reviseOut" style="margin-top:12px"></div>`,
      `<button class="btn" data-act="close-modal">取消</button>
       <button class="btn" data-act="consistency-revise-preview" data-ch="${idx}">${ico('refresh', 13)} 生成修订稿</button>
       <button class="btn primary" data-act="consistency-revise-apply" data-ch="${idx}">${ico('check', 13)} 采用并覆盖正文</button>`,
      true);
    // ★ 记住这一章要修的问题
    window.__reviseIssues = mine;
  }

  async function doRevise(chapterIndex, apply) {
    if (!S.book) return;
    const idx = parseInt(chapterIndex, 10);
    const out = $('#reviseOut');
    const foot = $$('[data-act="consistency-revise-preview"], [data-act="consistency-revise-apply"]');
    foot.forEach(x => { x.disabled = true; });
    if (out) {
      out.innerHTML = `<div class="busy-line">${ico('refresh', 15, 'spin')} 正在重写第 ${idx} 章，约 10–60 秒…</div>`;
    }
    try {
      const r = await POST('/api/books/' + encodeURIComponent(S.book.slug) + '/revise', {
        chapter_index: idx,
        issues: window.__reviseIssues || [],
        apply: !!apply,
      });
      const rc = r.recheck || {};
      if (out) {
        out.innerHTML = `
          <div class="section-title" style="margin-bottom:8px">修订稿${r.applied ? '（已覆盖正文）' : '（预览，未覆盖）'}</div>
          <div class="preview-box" style="max-height:280px;white-space:pre-wrap">${esc(r.preview || '')}</div>
          <div class="issue-list" style="margin-top:10px">
            <div class="issue ${rc.verified ? 'tip' : 'warning'}">
              <div class="issue-head"><span class="issue-sev">复查</span>
                <span class="issue-where">${esc(rc.summary || '')}</span></div>
              <div class="issue-what">本次针对 ${rc.target_count || 0} 条问题，重写后仍存在 ${(rc.still_unfixed || []).length} 条 →
                ${rc.verified ? '问题已修掉' : '仍有未修掉的问题'}</div>
              ${(rc.still_unfixed || []).length ? `<div class="issue-list" style="margin-top:8px">${(rc.still_unfixed || []).map(i => `
                <div class="issue ${i.severity === 'error' ? 'error' : 'warning'}">
                  <div class="issue-head"><span class="issue-sev">${esc(SEV_LABEL[i.severity] || '提示')}</span>
                    <span class="issue-where">${esc(i.where || '')}</span></div>
                  <div class="issue-what">${esc(i.what || '')}</div>
                </div>`).join('')}</div>` : ''}
              ${(r.other_chapters_changed || []).length
                ? `<div class="issue-basis"><b>注意</b>以下章节也发生了变化：${(r.other_chapters_changed || []).join('、')} 章</div>`
                : '<div class="issue-basis"><b>其它章节</b>未被改动</div>'}
            </div>
          </div>`;
      }
      toast(apply ? '已采用修订稿' : '修订稿已生成',
        `重写后复查：${(rc.still_unfixed || []).length} 条仍未修掉`, 'ok');
      // 刷新章节
      const bk = await GET('/api/books/' + encodeURIComponent(S.book.slug));
      S.book = bk.book; S.chapters = bk.chapters || [];
      // 重新拉一次问题清单
      try {
        const rr = await GET('/api/books/' + encodeURIComponent(S.book.slug) + '/consistency');
        S.consistency = rr;
        renderConsistency(rr);
      } catch (e) { /* 忽略 */ }
    } catch (e) {
      if (out) out.innerHTML = `<div class="err-box">${esc(e.message)}</div>`;
      toast('重写失败', e.message, 'err');
    } finally {
      foot.forEach(x => { x.disabled = false; });
    }
  }

  /* ============================================================
     去 AI 味
     ============================================================ */
  function renderDeai(d) {
    const body = $('#deaiBody');
    if (!body) return;
    if (!d) { body.className = 'muted small'; body.textContent = '还没跑过去 AI 味'; return; }
    const chs = d.chapters || [];
    body.className = '';
    body.innerHTML = `
      <div class="score-grid">
        <div class="score-box"><div class="sb-lab">改前平均分</div>
          <div class="sb-val">${Number(d.avg_before || 0).toFixed(1)}</div></div>
        <div class="score-box"><div class="sb-lab">改后平均分</div>
          <div class="sb-val good">${Number(d.avg_after || 0).toFixed(1)}</div></div>
        <div class="score-box"><div class="sb-lab">章节数</div>
          <div class="sb-val">${chs.length}</div></div>
        <div class="score-box"><div class="sb-lab">状态</div>
          <div class="sb-val">${d.applied ? '已采用' : '仅建议'}</div></div>
      </div>
      ${chs.map(x => {
        const b = Number(x.score_before || 0), a = Number(x.score_after || 0);
        const diff = a - b;
        const cls = diff < -0.05 ? 'down' : (diff > 0.05 ? 'up' : 'same');
        const txt = diff < -0.05 ? '↓ ' + diff.toFixed(1)
          : (diff > 0.05 ? '↑ +' + diff.toFixed(1) : '持平');
        return `<div class="deai-row">
          <div class="deai-head">
            <span class="ch-idx">第${x.chapter_index}章</span>
            <span class="delta ${cls}">${txt}</span>
            <span class="muted small">${b.toFixed(1)} → ${a.toFixed(1)}</span>
            ${x.skip_reason ? `<span class="tag warn">${esc(x.skip_reason)}</span>` : ''}
          </div>
          <div class="preview-box">${esc(x.preview || '（无预览）')}</div>
        </div>`;
      }).join('')}
      <div class="row" style="margin-top:12px">
        <button class="btn sm primary" data-act="deai-apply">${ico('check', 13)} 采用改写并覆盖正文</button>
        <span class="muted small">采用前会先给出预览；不采用就保持原文</span>
      </div>`;
  }

  async function doDeai(apply) {
    if (!S.book) return;
    const body = $('#deaiBody');
    const btns = $$('[data-act="book-deai"], [data-act="deai-apply"]');
    btns.forEach(x => { x.disabled = true; });
    if (body) {
      body.className = '';
      body.innerHTML = `<div class="busy-line">${ico('refresh', 15, 'spin')} 正在逐章去 AI 味，约 20–90 秒…</div>`;
    }
    toast('去 AI 味', 'AI 正在改写每一章…');
    try {
      const r = await POST('/api/books/' + encodeURIComponent(S.book.slug) + '/deai',
        { apply: !!apply });
      S.deai = r;
      renderDeai(r);
      toast(apply ? '已采用改写' : '建议已生成',
        '平均分 ' + Number(r.avg_before || 0).toFixed(1) + ' → ' + Number(r.avg_after || 0).toFixed(1),
        'ok');
    } catch (e) {
      if (body) {
        body.className = '';
        body.innerHTML = `<div class="err-box">${esc(e.message)}</div>`;
      }
      toast('去 AI 味失败', e.message, 'err');
    } finally {
      btns.forEach(x => {
        x.disabled = false;
        if (x.dataset.act === 'book-deai') x.innerHTML = ico('wand', 13) + ' 生成建议';
      });
    }
  }

  /* ============================================================
     导出
     ============================================================ */
  function openExport() {
    if (!S.book) return;
    const b = S.book;
    openModal('导出', `
      <div id="eErr"></div>
      <div class="export-opts">
        <div class="export-opt on" data-fmt="txt">
          <div class="eo-name">TXT</div>
          <div class="eo-desc">纯文本，按章节顺序排好，适合投稿和再编辑</div>
        </div>
        <div class="export-opt" data-fmt="epub">
          <div class="eo-name">EPUB</div>
          <div class="eo-desc">电子书，带封面和章节目录，可用阅读器打开</div>
        </div>
      </div>
      <div class="muted small">当前 ${S.chapters.length} 章 · ${num(b.word_count || 0)} 字</div>
      ${b.txt_path ? `<div class="sep"></div><div class="row"><span class="tag ok">TXT 已存在</span>
        <button class="btn sm" data-act="download" data-fmt="txt">下载</button></div>` : ''}
      ${b.epub_path ? `<div class="sep"></div><div class="row"><span class="tag ok">EPUB 已存在</span>
        <button class="btn sm" data-act="download" data-fmt="epub">下载</button></div>` : ''}
    `, `<button class="btn" data-act="close-modal">取消</button>
         <button class="btn primary" data-act="do-export">${ico('download', 15)} 导出</button>`);
  }

  async function doExport() {
    const errBox = $('#eErr');
    const sel = $('.export-opt.on');
    const fmt = sel ? sel.dataset.fmt : 'txt';
    const btn = $('[data-act="do-export"]');
    if (btn) { btn.disabled = true; btn.textContent = '导出中…'; }
    try {
      const r = await POST('/api/books/' + encodeURIComponent(S.book.slug) + '/export',
        { format: fmt });
      closeModal();
      toast('导出完成', (r.path || '') + '（' + num(r.bytes || 0) + ' 字节）', 'ok');
      await openBook(S.book.slug);
      setTimeout(() => {
        const a = document.createElement('a');
        a.href = '/api/books/' + encodeURIComponent(S.book.slug) + '/download?fmt=' + fmt;
        a.download = '';
        document.body.appendChild(a); a.click(); a.remove();
      }, 300);
    } catch (e) {
      if (errBox) errBox.innerHTML = `<div class="err-box">${esc(e.message)}</div>`;
      toast('导出失败', e.message, 'err');
      if (btn) { btn.disabled = false; btn.innerHTML = ico('download', 15) + ' 导出'; }
    }
  }

  /* ============================================================
     蒸馏
     ============================================================ */
  const DISTILL_STEPS = ['读入', '统计特征', 'AI 蒸馏', '完成'];

  function openDistillFile() {
    openModal('上传书蒸馏', `
      <div id="dErr"></div>
      <label class="field"><span class="lab">选一本书 <i>txt / epub / pdf</i></span>
        <input class="input" id="dFile" type="file" accept=".txt,.epub,.pdf,.md"></label>
      <label class="field"><span class="lab">风格名称</span>
        <input class="input" id="dName" placeholder="留空则用书名"></label>
      <div class="hint">会先读入正文 → 统计句长/段长/对白比等特征 → 让 AI 提炼成一份风格说明书</div>
      <div class="distill-steps" id="dSteps">
        ${DISTILL_STEPS.map((s, i) => `<div class="dstep" data-i="${i}">${ico('circle', 14)}<span>${esc(s)}</span></div>`).join('')}
      </div>
    `, `<button class="btn" data-act="close-modal">取消</button>
         <button class="btn primary" data-act="do-distill-file">${ico('sparkles', 15)} 开始蒸馏</button>`);
  }

  function openDistillUrl() {
    openModal('链接蒸馏', `
      <div id="dErr"></div>
      <label class="field"><span class="lab">链接</span>
        <input class="input" id="dUrl" type="url" placeholder="https://…"></label>
      <label class="field"><span class="lab">风格名称</span>
        <input class="input" id="dName" placeholder="留空则用网页标题"></label>
      <div class="hint">会抓取网页正文 → 统计特征 → 让 AI 提炼成一份风格说明书</div>
      <div class="distill-steps" id="dSteps">
        ${DISTILL_STEPS.map((s, i) => `<div class="dstep" data-i="${i}">${ico('circle', 14)}<span>${esc(s)}</span></div>`).join('')}
      </div>
    `, `<button class="btn" data-act="close-modal">取消</button>
         <button class="btn primary" data-act="do-distill-url">${ico('sparkles', 15)} 开始蒸馏</button>`);
  }

  function setDistillStep(active, doneCount) {
    const box = $('#dSteps');
    if (!box) return;
    $$('.dstep', box).forEach((d, i) => {
      d.className = 'dstep';
      const ic = $('.ico', d);
      if (i < doneCount) { d.classList.add('done'); if (ic) ic.outerHTML = ico('check', 14); }
      else if (i === active) { d.classList.add('on'); if (ic) ic.outerHTML = ico('refresh', 14, 'spin'); }
      else if (ic) ic.outerHTML = ico('circle', 14);
    });
  }

  async function finishDistill(r, errMsg) {
    const box = $('#dSteps');
    const errBox = $('#dErr');
    if (errMsg) {
      if (box) $$('.dstep', box).forEach(d => { d.className = 'dstep fail'; const ic = $('.ico', d); if (ic) ic.outerHTML = ico('warning', 14); });
      if (errBox) errBox.innerHTML = `<div class="err-box">${esc(errMsg)}</div>`;
      toast('蒸馏失败', errMsg, 'err');
      return;
    }
    setDistillStep(-1, DISTILL_STEPS.length);
    closeModal();
    toast('蒸馏完成', '风格「' + ((r.style && r.style.name) || r.style_key) + '」已入库', 'ok');
    await loadStyles();
    renderStyles();
    if (r.style) showStyleDetail(r.style);
  }

  async function doDistillFile() {
    const errBox = $('#dErr');
    const f = ($('#dFile') || {}).files && $('#dFile').files[0];
    if (!f) { if (errBox) errBox.innerHTML = '<div class="err-box">先选一个文件</div>'; return; }
    const btn = $('[data-act="do-distill-file"]');
    if (btn) { btn.disabled = true; btn.textContent = '蒸馏中…'; }
    setDistillStep(0, 0);
    const fd = new FormData();
    fd.append('file', f);
    fd.append('style_name', ($('#dName') || {}).value || '');
    try {
      const r = await req('/api/distill/file', { method: 'POST', body: fd });
      finishDistill(r, '');
    } catch (e) {
      finishDistill(null, e.message);
    } finally {
      if (btn) { btn.disabled = false; btn.innerHTML = ico('sparkles', 15) + ' 开始蒸馏'; }
    }
  }

  async function doDistillUrl() {
    const errBox = $('#dErr');
    const url = ($('#dUrl') || {}).value || '';
    if (!url.trim()) { if (errBox) errBox.innerHTML = '<div class="err-box">先填一个链接</div>'; return; }
    const btn = $('[data-act="do-distill-url"]');
    if (btn) { btn.disabled = true; btn.textContent = '蒸馏中…'; }
    setDistillStep(0, 0);
    try {
      const r = await POST('/api/distill/url', {
        url: url.trim(), style_name: ($('#dName') || {}).value || '',
      });
      finishDistill(r, '');
    } catch (e) {
      finishDistill(null, e.message);
    } finally {
      if (btn) { btn.disabled = false; btn.innerHTML = ico('sparkles', 15) + ' 开始蒸馏'; }
    }
  }

  function showStyleDetail(s) {
    const g = s.guidelines || {};
    const rows = Object.keys(g).filter(k => k !== 'forbidden').map(k => {
      const v = g[k];
      const txt = Array.isArray(v) ? v.map(x => esc(x)).join('、')
        : (typeof v === 'object' ? esc(JSON.stringify(v)) : esc(v));
      return `<dt>${esc(GLAB[k] || k)}</dt><dd>${txt}</dd>`;
    }).join('');
    const forb = Array.isArray(g.forbidden) ? g.forbidden : [];
    openDetail(s.name, `
      <dl class="kv">${rows}</dl>
      ${forb.length ? `<div class="sep"></div>
        <div class="section-title" style="margin-bottom:8px">禁用词句</div>
        <div class="forbidden-list">${forb.map(f => `<span>${esc(f)}</span>`).join('')}</div>` : ''}
      ${s.fingerprint && Object.keys(s.fingerprint).length ? `<div class="sep"></div>
        <div class="section-title" style="margin-bottom:8px">统计指纹</div>
        <dl class="kv">${Object.keys(s.fingerprint).map(k =>
          `<dt>${esc(k)}</dt><dd>${esc(JSON.stringify(s.fingerprint[k]))}</dd>`).join('')}</dl>` : ''}
    `);
  }

  /* ============================================================
     章节
     ============================================================ */
  async function viewChapter(cid) {
    const ch = S.chapters.find(x => String(x.id) === String(cid));
    if (!ch) return;
    openDetail('第' + ch.chapter_index + '章 ' + (ch.title || ''), `
      <div class="row wrap" style="margin-bottom:12px">
        <span class="tag">${num(ch.word_count)} 字</span>
        <span class="tag">${esc(ch.status || '—')}</span>
      </div>
      ${ch.summary ? `<div class="card" style="margin-bottom:12px"><div class="card-title" style="margin-bottom:6px">摘要</div>
        <div class="small" style="color:var(--nv-text-2)">${esc(ch.summary)}</div></div>` : ''}
      <div class="preview-box" style="max-height:none">${esc(ch.content || '（空）')}</div>
      ${(ch.review_notes || []).length ? `<div class="sep"></div>
        <div class="section-title" style="margin-bottom:8px">校验意见</div>
        <div class="issue-list">${ch.review_notes.map(i => `
          <div class="issue tip"><div class="issue-head">
            <span class="issue-sev">${esc(i.severity || '提示')}</span>
            <span class="issue-where">${esc(i.where || '')}</span></div>
            <div class="issue-what">${esc(i.what || '')}</div>
            ${i.fix ? `<div class="issue-fix"><b>改法</b>${esc(i.fix)}</div>` : ''}
          </div>`).join('')}</div>` : ''}
    `);
  }

  async function deleteChapter(cid) {
    const ch = S.chapters.find(x => String(x.id) === String(cid));
    if (!ch) return;
    if (!confirm('删掉第' + ch.chapter_index + '章？正文会一起没了。')) return;
    try {
      await DEL('/api/books/' + encodeURIComponent(S.book.slug) + '/chapters/' + cid);
      toast('已删除', '第' + ch.chapter_index + '章已移除', 'ok');
      await loadBooks();
      await openBook(S.book.slug);
    } catch (e) {
      toast('删除失败', e.message, 'err');
    }
  }

  async function deleteBook() {
    if (!S.book) return;
    if (!confirm('删掉《' + S.book.title + '》整本书？不可恢复。')) return;
    try {
      await DEL('/api/books/' + encodeURIComponent(S.book.slug));
      toast('已删除', '《' + S.book.title + '》已移除', 'ok');
      closeDetail();
      await loadBooks();
      renderShelf();
    } catch (e) {
      toast('删除失败', e.message, 'err');
    }
  }

  /* ============================================================
     编辑小说
     ============================================================ */
  function openEditBook() {
    const b = S.book;
    const styleOpts = S.styles.map(s =>
      `<option value="${esc(s.key)}"${s.key === b.style_id ? ' selected' : ''}>${esc(s.name)}</option>`).join('');
    openModal('编辑设定', `
      <div id="ebErr"></div>
      <div class="form-grid">
        <label class="field full"><span class="lab">标题</span>
          <input class="input" id="ebTitle" value="${esc(b.title || '')}"></label>
        <label class="field"><span class="lab">类型</span>
          <input class="input" id="ebGenre" value="${esc(b.genre || '')}"></label>
        <label class="field"><span class="lab">主题</span>
          <input class="input" id="ebTheme" value="${esc(b.theme || '')}"></label>
        <label class="field full"><span class="lab">梗概</span>
          <textarea id="ebLogline">${esc(b.logline || '')}</textarea></label>
        <label class="field full"><span class="lab">主人公</span>
          <textarea id="ebProtagonist">${esc(b.protagonist || '')}</textarea></label>
        <label class="field full"><span class="lab">剧情</span>
          <textarea id="ebPlot">${esc(b.plot || '')}</textarea></label>
        <label class="field"><span class="lab">转折点 <i>每行一个</i></span>
          <textarea id="ebTurning">${esc((b.turning_points || []).join('\n'))}</textarea></label>
        <label class="field"><span class="lab">伏笔 <i>每行一个</i></span>
          <textarea id="ebForeshadow">${esc((b.foreshadows || []).join('\n'))}</textarea></label>
        <label class="field"><span class="lab">解伏笔 <i>每行一个</i></span>
          <textarea id="ebResolution">${esc((b.resolutions || []).join('\n'))}</textarea></label>
        <label class="field"><span class="lab">目标字数</span>
          <input class="input" id="ebWords" type="number" value="${Number(b.target_words) || 0}"></label>
        <label class="field"><span class="lab">风格</span>
          <select id="ebStyle">${styleOpts}</select></label>
      </div>
    `, `<button class="btn" data-act="close-modal">取消</button>
         <button class="btn primary" data-act="save-book">${ico('check', 15)} 保存</button>`);
  }

  async function saveBook() {
    const errBox = $('#ebErr');
    const body = {
      title: ($('#ebTitle') || {}).value || '',
      genre: ($('#ebGenre') || {}).value || '',
      theme: ($('#ebTheme') || {}).value || '',
      logline: ($('#ebLogline') || {}).value || '',
      protagonist: ($('#ebProtagonist') || {}).value || '',
      plot: ($('#ebPlot') || {}).value || '',
      turning_points: linesToArr(($('#ebTurning') || {}).value),
      foreshadows: linesToArr(($('#ebForeshadow') || {}).value),
      resolutions: linesToArr(($('#ebResolution') || {}).value),
      style_id: ($('#ebStyle') || {}).value || '',
      target_words: Number(($('#ebWords') || {}).value) || 0,
    };
    const btn = $('[data-act="save-book"]');
    if (btn) { btn.disabled = true; btn.textContent = '保存中…'; }
    try {
      const r = await PATCH('/api/books/' + encodeURIComponent(S.book.slug), body);
      closeModal();
      S.book = r.book;
      toast('已保存', '设定已更新', 'ok');
      await loadBooks();
      renderBook();
    } catch (e) {
      if (errBox) errBox.innerHTML = `<div class="err-box">${esc(e.message)}</div>`;
      if (btn) { btn.disabled = false; btn.innerHTML = ico('check', 15) + ' 保存'; }
    }
  }

  /* ============================================================
     导航
     ============================================================ */
  function setActiveNav(view) {
    $$('.nav-item').forEach(n => {
      n.classList.toggle('active', n.dataset.view === view);
    });
  }

  async function gotoShelf() {
    await loadBooks();
    renderShelf();
  }
  async function gotoStyles() {
    await loadStyles();
    renderStyles();
  }

  /* ============================================================
     事件绑定
     ============================================================ */
  document.addEventListener('click', async (ev) => {
    /* 侧栏 */
    const nav = ev.target.closest('.nav-item');
    if (nav) {
      const v = nav.dataset.view;
      if (v === 'shelf') await gotoShelf();
      else if (v === 'styles') await gotoStyles();
      return;
    }

    /* 书架卡片 */
    const card = ev.target.closest('.book-card');
    if (card && !ev.target.closest('button')) {
      await openBook(card.dataset.slug);
      return;
    }

    /* 风格卡片 */
    const sc = ev.target.closest('.style-card');
    if (sc && !ev.target.closest('button')) {
      const s = S.styles.find(x => x.key === sc.dataset.key);
      if (s) showStyleDetail(s);
      return;
    }

    /* 导出格式选择 */
    const eo = ev.target.closest('.export-opt');
    if (eo) {
      $$('.export-opt').forEach(x => x.classList.toggle('on', x === eo));
      return;
    }

    /* 按钮动作 */
    const btn = ev.target.closest('[data-act]');
    if (!btn) return;
    const act = btn.dataset.act;
    switch (act) {
      case 'new-book': openNewBook(); break;
      case 'submit-book': await submitNewBook(); break;
      case 'go-styles': await gotoStyles(); break;
      case 'go-shelf': await gotoShelf(); break;
      case 'close-modal': closeModal(); break;
      case 'distill-file': openDistillFile(); break;
      case 'distill-url': openDistillUrl(); break;
      case 'do-distill-file': await doDistillFile(); break;
      case 'do-distill-url': await doDistillUrl(); break;
      case 'style-detail': {
        const s = S.styles.find(x => x.key === btn.dataset.key);
        if (s) showStyleDetail(s);
        break;
      }
      case 'book-chars': await openCharacters(); break;
      case 'book-write': openWrite(); break;
      case 'start-write': await startWrite(); break;
      case 'book-review': await doReview(); break;
      case 'consistency-full': await doConsistency('full'); break;
      case 'consistency-mech': await doConsistency('mech'); break;
      case 'consistency-autofix': await doConsistencyAutoFix(); break;
      case 'consistency-revise': await doConsistencyRevise(btn.dataset.ch, btn.dataset.n); break;
      case 'consistency-revise-preview': await doRevise(btn.dataset.ch, false); break;
      case 'consistency-revise-apply': await doRevise(btn.dataset.ch, true); break;
      case 'book-deai': await doDeai(false); break;
      case 'deai-apply': await doDeai(true); break;
      case 'book-export': openExport(); break;
      case 'do-export': await doExport(); break;
      case 'download': {
        if (!S.book) break;
        const a = document.createElement('a');
        a.href = '/api/books/' + encodeURIComponent(S.book.slug) + '/download?fmt=' + (btn.dataset.fmt || 'txt');
        a.download = '';
        document.body.appendChild(a); a.click(); a.remove();
        break;
      }
      case 'book-edit': openEditBook(); break;
      case 'save-book': await saveBook(); break;
      case 'book-delete': await deleteBook(); break;
      case 'chapter-view': await viewChapter(btn.dataset.cid); break;
      case 'chapter-del': await deleteChapter(btn.dataset.cid); break;
      default: break;
    }
  });

  $('#modalClose').addEventListener('click', closeModal);
  $('#detailClose').addEventListener('click', closeDetail);
  $('#mask').addEventListener('click', () => { closeModal(); closeDetail(); });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') { closeModal(); closeDetail(); }
  });

  /* ============================================================
     启动
     ============================================================ */
  function paintIcons() {
    $$('[data-ico]').forEach((n) => {
      if (n.dataset.icoDone) return;
      n.innerHTML = ico(n.dataset.ico, 15);
      n.dataset.icoDone = '1';
    });
  }

  async function health() {
    const dot = $('#aiDot');
    const lab = $('#aiLabel');
    try {
      const r = await GET('/health');
      dot.className = 'dot running';
      lab.textContent = (r && r.app) ? r.app + ' 在线' : '服务在线';
    } catch (e) {
      dot.className = 'dot failed';
      lab.textContent = '服务未连接';
    }
  }

  async function boot() {
    paintIcons();
    await health();
    await loadStyles();
    await loadBooks();
    renderShelf();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
