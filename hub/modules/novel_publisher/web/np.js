/* ============================================================
   小说发布工具 · 前端逻辑
   ------------------------------------------------------------
   ★ 核心交互：**勾选步骤**
     一篇小说**不跑**全部任务 —— 用户勾了哪几步才跑哪几步。
     → 「只跑勾选的步骤」按钮 = 唯一的批量执行入口。

   ★ 零 emoji：所有图标用 window.iconSvg(key, size, cls)
   ★ 扁平 + 素白：颜色一律走共享层令牌（在 np.css 里）
   ============================================================ */
(function () {
  'use strict';

  const API = '';
  const $ = (s, r) => (r || document).querySelector(s);
  const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));

  const ico = (key, size, cls) =>
    (window.iconSvg ? window.iconSvg(key, size || 16, cls || '') : '');

  /* ---------- 状态 ---------- */
  const S = {
    view: 'tasks',
    overview: null,
    books: [],
    tasks: [],
    task: null,          // 当前打开的任务详情
    preview: null,
    plan: null,
    busy: false,
    pollTimer: null,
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
        : (data && typeof data === 'object' && data.error)
          ? data.error
          : (typeof data === 'string' && data ? data.slice(0, 400) : `HTTP ${res.status}`);
      const err = new Error(detail);
      err.payload = data;
      throw err;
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

  function fmtEta(sec) {
    sec = Number(sec) || 0;
    if (sec <= 0) return '—';
    if (sec < 60) return sec + ' 秒';
    const m = Math.floor(sec / 60), s = sec % 60;
    if (m < 60) return s ? `${m} 分 ${s} 秒` : `${m} 分钟`;
    const h = Math.floor(m / 60);
    return `${h} 小时 ${m % 60} 分`;
  }

  function fmtDur(ms) {
    ms = Number(ms) || 0;
    if (ms <= 0) return '';
    if (ms < 1000) return ms + ' 毫秒';
    if (ms < 60000) return (ms / 1000).toFixed(1) + ' 秒';
    return Math.floor(ms / 60000) + ' 分 ' + Math.round((ms % 60000) / 1000) + ' 秒';
  }

  function toast(msg, kind) {
    const t = $('#toast');
    t.textContent = msg;
    t.className = 'on' + (kind ? ' ' + kind : '');
    clearTimeout(t._tm);
    t._tm = setTimeout(() => { t.className = ''; }, 3600);
  }

  function setBusy(on) {
    S.busy = on;
    $$('#content button, #detail button').forEach((b) => {
      if (b.dataset.nobusy) return;
      b.disabled = on;
    });
  }

  const STATUS_CHIP = {
    draft: '', running: 'accent', preview: 'warn', ready: 'accent',
    published: 'ok', failed: 'err', skipped: '',
  };
  const STEP_CHIP = {
    pending: '', running: 'accent', done: 'ok', failed: 'err', skipped: '',
  };

  function platformLabel(key) {
    const p = (S.overview && S.overview.platforms || [])
      .find((x) => x.key === key);
    return p ? p.label : key;
  }

  function loginOf(platform) {
    const ls = (S.overview && S.overview.login_states) || {};
    return ls[platform] || { state: 'none', label: '未登录', hint: '' };
  }

  /* ============================================================
     侧栏 / 视图切换
     ============================================================ */
  function bindNav() {
    $$('.nav-item').forEach((n) => {
      n.addEventListener('click', () => {
        $$('.nav-item').forEach((x) => x.classList.remove('active'));
        n.classList.add('active');
        S.view = n.dataset.view;
        render();
      });
    });
    $('#mask').addEventListener('click', closeDetail);
    $('#detailClose').addEventListener('click', closeDetail);
  }

  function setTitle(title, desc, actions) {
    $('#viewTitle').textContent = title;
    $('#viewDesc').textContent = desc || '';
    $('#viewActions').innerHTML = actions || '';
  }

  /* ============================================================
     视图：任务列表
     ============================================================ */
  async function loadTasks() {
    const d = await GET('/api/tasks');
    S.tasks = d.tasks || [];
  }

  function viewTasks() {
    const acts = `<button class="btn primary" id="btnNew">${ico('plus', 15)}新建发布任务</button>`;
    setTitle('发布任务', '一本小说 × 一个平台 × 一组勾选的步骤', acts);
    const body = $('#content');
    if (!S.tasks.length) {
      body.innerHTML = `<div class="empty">
        <div class="empty-icon">${ico('clipboard', 40)}</div>
        <div>还没有发布任务</div>
        <div class="hint" style="margin-top:6px">点右上角「新建发布任务」，选一本小说、一个平台，再勾要跑的步骤</div>
      </div>`;
      $('#btnNew').addEventListener('click', openCreate);
      return;
    }
    body.innerHTML = S.tasks.map(taskCardHtml).join('');
    $$('.task-card').forEach((c) => {
      c.addEventListener('click', () => openDetail(parseInt(c.dataset.id, 10)));
    });
    $('#btnNew').addEventListener('click', openCreate);
  }

  function taskCardHtml(t) {
    const steps = t.steps || {};
    const runs = {};
    (t.step_runs || []).forEach((r) => { runs[r.step] = r; });
    const chips = Object.keys(steps).filter((k) => steps[k]).map((k) => {
      const r = runs[k] || {};
      const cls = STEP_CHIP[r.status] || '';
      const st = r.status === 'done' ? '完成' :
        r.status === 'failed' ? '失败' :
        r.status === 'running' ? '进行中' :
        r.status === 'skipped' ? '跳过' : '待跑';
      return `<span class="chip ${cls}">${esc(labelOf(k))} · ${st}</span>`;
    }).join('');
    const flagged = t.flagged
      ? `<span class="chip err">连贯性有问题</span>` : '';
    const pub = t.published_url
      ? `<span class="chip ok">已发布</span>` : '';
    return `<div class="task-card" data-id="${t.id}">
      <div class="task-card-head">
        <span class="task-card-title">${esc(t.title || t.book_slug)}</span>
        <span class="chip">${esc(platformLabel(t.platform))}</span>
        <span class="chip ${STATUS_CHIP[t.status] || ''}">${esc(t.status_label || t.status)}</span>
        ${flagged}${pub}
      </div>
      <div class="task-card-meta">${esc(t.book_slug)} · ${esc(t.created_at || '')}
        ${t.images && t.images.length ? `· ${t.images.length} 张图` : ''}
        ${t.video_path ? '· 有视频' : ''}</div>
      <div class="task-steps">${chips || '<span class="chip">一个步骤都没勾</span>'}</div>
    </div>`;
  }

  function labelOf(key) {
    const s = (S.overview && S.overview.steps || [])
      .find((x) => x.key === key);
    return s ? s.label : key;
  }

  /* ============================================================
     新建任务
     ============================================================ */
  function openCreate() {
    const books = S.books;
    const plats = (S.overview && S.overview.platforms) || [];
    const def = (S.overview && S.overview.default_steps) || {};

    showDetail('新建发布任务', `
      <div class="card">
        <div class="card-head"><div class="card-title">选一本小说</div></div>
        ${books.length ? `<label class="field">
          <select class="select" id="fBook">
            ${books.map((b) => `<option value="${esc(b.slug)}">${esc(b.title || b.slug)} · ${esc(b.genre || '未分类')} · ${b.chapter_count || 0} 章</option>`).join('')}
          </select>
        </label>` : `<div class="hint err">小说书写台里还没有小说 —— 先去那边写一本。</div>`}
      </div>

      <div class="card">
        <div class="card-head">
          <div class="card-title">选一个平台</div>
          <div class="spacer"></div>
          <div class="card-sub">每个平台一条独立任务</div>
        </div>
        <div class="platform-pick" id="fPlatforms">
          ${plats.map((p) => `<div class="platform-opt${p.key === 'xhs' ? ' on' : ''}" data-k="${p.key}">
            <div class="po-name">${esc(p.label)}</div>
            <div class="po-note">${esc(platformNote(p))}</div>
          </div>`).join('')}
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div class="card-title">勾选要跑的步骤</div>
          <div class="spacer"></div>
          <div class="card-sub" id="etaHint"></div>
        </div>
        <div class="banner" style="margin-bottom:10px">
          ${ico('info', 15, 'bn-icon')}
          <div>只跑你勾的步骤。<b>本地生图很贵</b>（FLUX 每张 5-12 分钟）—— 不想出图就别勾，勾了连贯性复查也不会顺带出图。</div>
        </div>
        <div class="steps-grid" id="fSteps">
          ${(S.overview.steps || []).map((s) => stepCheckHtml(s, def[s.key])).join('')}
        </div>
      </div>

      <div class="card" id="fZhihuBox" style="display:none">
        <div class="card-head"><div class="card-title">知乎：选一个问题</div></div>
        <div class="banner" style="margin-bottom:10px">
          ${ico('info', 15, 'bn-icon')}
          <div>知乎是「回答/回复」某个问题，不是发帖。搜一个问题，或自己贴问题链接。</div>
        </div>
        <div style="display:flex;gap:8px">
          <input class="input" id="fZhihuQ" placeholder="搜索知乎问题（关键词）">
          <button class="btn" id="btnZhihuSearch">${ico('search', 14)}搜索</button>
        </div>
        <div id="zhihuResults" style="margin-top:10px"></div>
        <label class="field" style="margin-top:10px">
          <span class="field-label">问题链接（也可直接粘）</span>
          <input class="input" id="fZhihuUrl" placeholder="https://www.zhihu.com/question/123456789">
        </label>
      </div>
    `, `
      <div class="spacer"></div>
      <button class="btn" id="btnCancelCreate">取消</button>
      <button class="btn primary" id="btnCreateTask"${books.length ? '' : ' disabled'}>创建任务</button>
    `);

    // 平台切换
    let platform = 'xhs';
    $$('#fPlatforms .platform-opt').forEach((o) => {
      o.addEventListener('click', () => {
        $$('#fPlatforms .platform-opt').forEach((x) => x.classList.remove('on'));
        o.classList.add('on');
        platform = o.dataset.k;
        $('#fZhihuBox').style.display = platform === 'zhihu' ? '' : 'none';
      });
    });

    // 步骤勾选
    $$('#fSteps .step-row').forEach((r) => {
      r.addEventListener('click', () => {
        if (r.classList.contains('disabled')) return;
        r.classList.toggle('on');
        updateEta();
      });
    });

    function updateEta() {
      const sel = selectedFrom('#fSteps');
      const defs = S.overview.steps || [];
      let total = 0;
      defs.forEach((s) => { if (sel[s.key]) total += (s.eta_seconds || 0); });
      const heavy = sel.cover || sel.summary_images;
      $('#etaHint').innerHTML = heavy
        ? `<span style="color:var(--np-warn)">预计 ${fmtEta(total)}</span>（含生图，会比较久）`
        : `预计 ${fmtEta(total)}`;
    }
    updateEta();

    // 知乎搜索
    $('#btnZhihuSearch').addEventListener('click', async () => {
      const q = $('#fZhihuQ').value.trim();
      if (!q) { toast('先填搜索词', 'err'); return; }
      const box = $('#zhihuResults');
      box.innerHTML = `<div class="hint">搜索中…</div>`;
      try {
        const d = await GET('/api/zhihu/search?q=' + encodeURIComponent(q));
        if (!d.ok) {
          box.innerHTML = `<div class="hint err">${esc(d.error || '搜索失败')}</div>`;
          return;
        }
        const qs = d.questions || [];
        if (!qs.length) { box.innerHTML = `<div class="hint">没搜到候选 —— 可以自己贴问题链接。</div>`; return; }
        box.innerHTML = `<table class="tbl"><tbody>${qs.map((x, i) => `
          <tr class="clickable ${i === 0 ? 'sel' : ''}" data-url="${esc(x.url)}" data-id="${esc(x.id)}">
            <td>${esc(x.title)}</td>
            <td style="width:80px;color:var(--np-text-4)">${x.answer_count != null ? x.answer_count + ' 回答' : ''}</td>
          </tr>`).join('')}</tbody></table>`;
        $$('#zhihuResults tr').forEach((tr) => {
          tr.addEventListener('click', () => {
            $$('#zhihuResults tr').forEach((x) => x.classList.remove('sel'));
            tr.classList.add('sel');
            $('#fZhihuUrl').value = tr.dataset.url;
          });
        });
        $('#fZhihuUrl').value = qs[0].url;
      } catch (e) {
        box.innerHTML = `<div class="hint err">${esc(e.message)}</div>`;
      }
    });

    $('#btnCancelCreate').addEventListener('click', closeDetail);
    $('#btnCreateTask').addEventListener('click', async () => {
      const slug = $('#fBook') ? $('#fBook').value : '';
      if (!slug) { toast('先选一本小说', 'err'); return; }
      const steps = selectedFrom('#fSteps');
      const options = {};
      if (platform === 'zhihu') {
        const u = ($('#fZhihuUrl') && $('#fZhihuUrl').value.trim()) || '';
        if (u) {
          options.question_url = u;
          const m = /\/question\/(\d+)/.exec(u);
          if (m) options.question_id = m[1];
        }
      }
      try {
        setBusy(true);
        const d = await POST('/api/tasks', {
          book_slug: slug, platform, steps, options,
        });
        toast('任务已创建', 'ok');
        closeDetail();
        await refresh();
        openDetail(d.task.id);
      } catch (e) {
        toast(e.message, 'err');
      } finally {
        setBusy(false);
      }
    });
  }

  function platformNote(p) {
    if (p.key === 'xhs') return '图文笔记，全量配图；标题短（≤38 字符位）';
    if (p.key === 'zhihu') return '回答某个问题 + 1~2 张配图；反爬严，默认不真发';
    return '漫画视频 + 配乐；需要账号权限，默认不真发';
  }

  function stepCheckHtml(s, on) {
    const deps = (s.deps || []).map((d) => labelOf(d)).join('、');
    return `<div class="step-row${on ? ' on' : ''}" data-k="${s.key}">
      <div class="step-check">${ico('check', 12)}</div>
      <div class="step-main">
        <div class="step-name">${esc(s.label)}</div>
        <div class="step-hint">${esc(s.hint)}</div>
        ${deps ? `<div class="step-deps">需要先完成：${esc(deps)}</div>` : ''}
      </div>
      <div class="step-eta">${esc(fmtEta(s.eta_seconds))}</div>
    </div>`;
  }

  function selectedFrom(scope) {
    const out = {};
    (S.overview.steps || []).forEach((s) => { out[s.key] = false; });
    $$(scope + ' .step-row').forEach((r) => { out[r.dataset.k] = r.classList.contains('on'); });
    return out;
  }

  /* ============================================================
     任务详情
     ============================================================ */
  async function openDetail(taskId) {
    showDetail('任务详情', '<div class="hint">加载中…</div>', '');
    try {
      const d = await GET('/api/tasks/' + taskId);
      S.task = d.task;
      await loadPreview();
      await loadPlan();
      renderDetail();
    } catch (e) {
      $('#detailBody').innerHTML = `<div class="hint err">${esc(e.message)}</div>`;
    }
  }

  async function loadPreview() {
    try {
      const d = await GET('/api/tasks/' + S.task.id + '/preview');
      S.preview = d;
    } catch (e) {
      S.preview = { preview: { error: e.message }, login: loginOf(S.task.platform) };
    }
  }

  async function loadPlan() {
    try {
      const d = await GET('/api/tasks/' + S.task.id + '/comic-plan');
      S.plan = d.plan || null;
    } catch (e) {
      S.plan = null;
    }
  }

  function renderDetail() {
    const t = S.task;
    if (!t) return;
    const pv = (S.preview && S.preview.preview) || {};
    const lg = (S.preview && S.preview.login) || loginOf(t.platform);
    const runs = t.step_runs || [];
    const steps = t.steps || {};

    $('#detailTitle').textContent = t.title || t.book_slug;
    $('#detailChips').innerHTML = `
      <span class="chip">${esc(platformLabel(t.platform))}</span>
      <span class="chip ${STATUS_CHIP[t.status] || ''}">${esc(t.status_label || t.status)}</span>
      ${t.flagged ? '<span class="chip err">连贯性有问题</span>' : ''}
      ${t.published_url ? '<span class="chip ok">已发布</span>' : ''}`;

    const flagBanner = t.flagged ? `
      <div class="banner err" style="margin-bottom:12px">
        ${ico('warning', 15, 'bn-icon')}
        <div><b>连贯性复查发现有问题，已打标。</b><br>
        <span style="white-space:pre-wrap">${esc(t.flag_reason || '')}</span><br>
        请回小说书写台修正后再继续这一步。</div>
      </div>` : '';

    const loginBanner = lg.state !== 'ok' ? `
      <div class="banner warn" style="margin-bottom:12px">
        ${ico('warning', 15, 'bn-icon')}
        <div><b>${esc(lg.label || '未登录')}</b> —— ${esc(lg.hint || lg.message || '')}</div>
      </div>` : '';

    const pubWarn = pv.risk_note ? `
      <div class="banner warn" style="margin-bottom:12px">
        ${ico('shield', 15, 'bn-icon')}
        <div>${esc(pv.risk_note)}</div>
      </div>` : '';

    const problems = (pv.problems || []);
    const problemBanner = problems.length ? `
      <div class="banner err" style="margin-bottom:12px">
        ${ico('warning', 15, 'bn-icon')}
        <div><b>发布前检查没通过</b><br>${problems.map((x) => '· ' + esc(x)).join('<br>')}</div>
      </div>` : '';

    // 步骤清单
    const stepHtml = runs.map((r) => {
      const s = (S.overview.steps || []).find((x) => x.key === r.step) || {};
      const on = !!steps[r.step];
      const msg = r.status === 'failed' ? r.error : (r.message || '');
      return `<div class="step-run ${r.status}">
        <div class="sr-icon">${ico(stepIcon(r.status), 15)}</div>
        <div class="sr-main">
          <div class="sr-name">${esc(r.step_label || r.step)}
            ${on ? '' : '<span class="chip" style="margin-left:6px">未勾选</span>'}</div>
          <div class="sr-meta">${esc(r.status_label || r.status)}${r.duration_ms ? ' · 耗时 ' + esc(fmtDur(r.duration_ms)) : ''}${!on ? ' · 不会跑' : ''}</div>
          ${msg ? `<div class="sr-msg${r.status === 'failed' ? ' err' : ''}">${esc(msg)}</div>` : ''}
          ${r.status === 'running' ? '<div class="bar v5-bar busy"><i class="v5-bar-fill" style="width:40%"></i></div>' : ''}
        </div>
        <div class="sr-actions">
          <button class="btn sm" data-step="${r.step}" data-force="0">${r.status === 'done' ? '重跑' : '运行'}</button>
        </div>
      </div>`;
    }).join('');

    // 预览区
    const imgs = t.images || [];
    const imgHtml = imgs.length ? `<div class="img-strip">${imgs.map((p) => `
      <img class="img-thumb" src="/task-media/${t.id}/summary/${encodeURIComponent(p.split('/').pop())}"
           alt="摘要图" onerror="this.style.display='none'">`).join('')}</div>`
      : '<div class="hint">还没有产物</div>';

    const videoHtml = t.video_path ? `
      <div class="banner ok" style="margin-top:10px">
        ${ico('play', 15, 'bn-icon')}
        <div>视频已生成：<span class="mono">${esc(t.video_path)}</span></div>
      </div>` : '';

    // 分镜方案
    const planHtml = (S.plan && S.plan.panels && S.plan.panels.length) ? `
      <div class="card">
        <div class="card-head">
          <div class="card-title">摘要漫画分镜方案</div>
          <div class="spacer"></div>
          <span class="chip">${S.plan.panels.length} 张</span>
        </div>
        <div class="hint" style="margin-bottom:10px">这是**方案**，还没出图。确认没问题再跑「生成摘要漫画图」。</div>
        ${S.plan.panels.map((p) => `
          <div class="panel-item">
            <div style="display:flex;gap:9px;align-items:flex-start">
              <div class="panel-idx">${p.index}</div>
              <div style="flex:1;min-width:0">
                <div class="panel-caption">${esc(p.caption || '')}</div>
                <div class="panel-point">${esc(p.point || '')}</div>
                <div class="panel-prompt">${esc(p.image_prompt || '')}</div>
              </div>
            </div>
          </div>`).join('')}
      </div>` : '';

    $('#detailBody').innerHTML = `
      ${flagBanner}${loginBanner}${pubWarn}${problemBanner}

      <div class="card">
        <div class="card-head">
          <div class="card-title">步骤</div>
          <div class="spacer"></div>
          <div class="card-sub">只跑勾选的；已完成的会自动跳过</div>
        </div>
        <div id="runStepsBox">${stepHtml}</div>
      </div>

      <div class="card">
        <div class="card-head">
          <div class="card-title">发布文案</div>
          <div class="spacer"></div>
          <button class="btn sm" id="btnEditCopy">${ico('pen', 13)}编辑</button>
        </div>
        <div id="copyBox">
          <div class="field-label">标题</div>
          <div class="prose" style="max-height:none">${esc(t.title || '')}</div>
          <div class="field-label" style="margin-top:10px">正文</div>
          <div class="prose">${esc(t.body || '')}</div>
        </div>
        <div id="editBox" style="display:none">
          <label class="field">
            <span class="field-label">标题</span>
            <input class="input" id="fTitle" value="${esc(t.title || '')}">
          </label>
          <label class="field">
            <span class="field-label">正文</span>
            <textarea class="textarea" id="fBody" rows="8">${esc(t.body || '')}</textarea>
          </label>
          <button class="btn primary sm" id="btnSaveCopy">保存文案</button>
        </div>
      </div>

      <div class="card">
        <div class="card-head"><div class="card-title">产物</div></div>
        ${imgHtml}${videoHtml}
      </div>

      ${planHtml}

      <div class="card">
        <div class="card-head"><div class="card-title">平台选项</div></div>
        <div id="optsBox">${optionsHtml(t)}</div>
      </div>
    `;

    // 步骤按钮
    $$('#runStepsBox button[data-step]').forEach((b) => {
      b.addEventListener('click', () => runOneStep(t.id, b.dataset.step,
        b.dataset.force === '1'));
    });
    $('#btnEditCopy').addEventListener('click', () => {
      $('#copyBox').style.display = 'none';
      $('#editBox').style.display = '';
    });
    $('#btnSaveCopy').addEventListener('click', async () => {
      try {
        setBusy(true);
        const d = await PATCH('/api/tasks/' + t.id, {
          title: $('#fTitle').value, body: $('#fBody').value,
        });
        S.task = d.task;
        await loadPreview();
        renderDetail();
        toast('文案已保存', 'ok');
      } catch (e) {
        toast(e.message, 'err');
      } finally { setBusy(false); }
    });
    bindOptionEvents(t);

    // 底部
    const canPublish = !problems.length && lg.state === 'ok';
    $('#detailFoot').innerHTML = `
      <button class="btn" id="btnRunAll">${ico('run', 14)}只跑勾选的步骤</button>
      <div class="spacer"></div>
      ${t.published_url ? `<a class="btn sm" href="${esc(t.published_url)}" target="_blank">查看已发布</a>` : ''}
      <button class="btn primary" id="btnPublish"${canPublish ? '' : ' disabled'}>
        ${ico('upload', 14)}发布到${esc(platformLabel(t.platform))}
      </button>`;
    $('#btnRunAll').addEventListener('click', () => runAllSteps(t.id));
    $('#btnPublish').addEventListener('click', () => doPublish(t));
  }

  function optionsHtml(t) {
    const opts = t.options || {};
    if (t.platform === 'zhihu') {
      return `<label class="field">
        <span class="field-label">要回答的问题链接</span>
        <input class="input" id="fQuestionUrl" value="${esc(opts.question_url || '')}"
               placeholder="https://www.zhihu.com/question/...">
        <div class="hint">知乎是「回答/回复」某个问题，不是发帖 —— 必须先选一个问题。</div>
      </label>
      <label class="field">
        <span class="field-label">允许真实发布（关闭时只能复制正文手动发）</span>
        <select class="select" id="fAllowPublish">
          <option value="0"${opts.allow_real_publish ? '' : ' selected'}>否 —— 默认关闭</option>
          <option value="1"${opts.allow_real_publish ? ' selected' : ''}>是 —— 我确认要发</option>
        </select>
        <div class="hint warn">知乎反爬严格，自动化发布有封号风险。</div>
      </label>`;
    }
    if (t.platform === 'douyin') {
      return `<label class="field">
        <span class="field-label">允许真实发布</span>
        <select class="select" id="fAllowPublish">
          <option value="0"${opts.allow_real_publish ? '' : ' selected'}>否 —— 默认关闭</option>
          <option value="1"${opts.allow_real_publish ? ' selected' : ''}>是 —— 我确认要发</option>
        </select>
        <div class="hint warn">抖音发布需要创作者平台账号权限，且有作品审核。</div>
      </label>`;
    }
    return `<div class="hint">小红书没有额外选项。发布脚本用本机 venv python 跑（<span class="mono">.venv/bin/python</span>）。</div>`;
  }

  function bindOptionEvents(t) {
    const q = $('#fQuestionUrl');
    if (q) {
      q.addEventListener('change', async () => {
        const u = q.value.trim();
        const o = Object.assign({}, t.options || {});
        if (u) {
          o.question_url = u;
          const m = /\/question\/(\d+)/.exec(u);
          if (m) o.question_id = m[1];
        } else {
          delete o.question_url; delete o.question_id;
        }
        await saveOptions(t, o);
      });
    }
    const a = $('#fAllowPublish');
    if (a) {
      a.addEventListener('change', async () => {
        const o = Object.assign({}, t.options || {});
        o.allow_real_publish = a.value === '1';
        await saveOptions(t, o);
      });
    }
  }

  async function saveOptions(t, options) {
    try {
      const d = await PATCH('/api/tasks/' + t.id, { options });
      S.task = d.task;
      await loadPreview();
      renderDetail();
      toast('选项已保存', 'ok');
    } catch (e) {
      toast(e.message, 'err');
    }
  }

  function stepIcon(status) {
    if (status === 'done') return 'checkcircle';
    if (status === 'failed') return 'warning';
    if (status === 'running') return 'refresh';
    if (status === 'skipped') return 'ban';
    return 'circle';
  }

  /* ============================================================
     执行步骤
     ============================================================ */
  async function runAllSteps(taskId) {
    try {
      setBusy(true);
      toast('正在跑勾选的步骤…');
      const d = await POST(`/api/tasks/${taskId}/steps/run`, {});
      if (!d.ok) {
        const bad = (d.ran || []).find((r) => !r.ok);
        toast(bad ? bad.error : '有步骤失败', 'err');
      } else {
        toast('勾选的步骤跑完了', 'ok');
      }
      await refresh();
      await openDetail(taskId);
      startPolling(taskId);
    } catch (e) {
      toast(e.message, 'err');
    } finally { setBusy(false); }
  }

  async function runOneStep(taskId, step, force) {
    try {
      setBusy(true);
      const d = await POST(`/api/tasks/${taskId}/steps/${step}`, { force: !!force });
      if (d.skipped) toast(d.reason || '已跳过', 'ok');
      else if (d.flagged) toast('连贯性有问题，已打标', 'err');
      else toast(d.note || '步骤完成', 'ok');
      await refresh();
      await openDetail(taskId);
      startPolling(taskId);
    } catch (e) {
      toast(e.message, 'err');
      await refresh();
      await openDetail(taskId);
    } finally { setBusy(false); }
  }

  /* ---------- 异步出图轮询 ---------- */
  function startPolling(taskId) {
    stopPolling();
    S.pollTimer = setInterval(async () => {
      const t = S.task;
      if (!t || t.id !== taskId) { stopPolling(); return; }
      const running = (t.step_runs || []).filter((r) => r.status === 'running');
      const asyncSteps = (S.overview.steps || [])
        .filter((s) => s.key === 'cover' || s.key === 'summary_images');
      let any = false;
      for (const s of asyncSteps) {
        const run = (t.step_runs || []).find((r) => r.step === s.key);
        if (!run || run.status !== 'running') continue;
        any = true;
        try {
          const d = await GET(`/api/tasks/${taskId}/steps/${s.key}/poll`);
          updatePollBar(s.key, d);
          if (d.status === 'done' || d.status === 'failed') {
            await refresh();
            await openDetail(taskId);
            if (!(t.step_runs || []).some((r) => r.status === 'running')) {
              stopPolling();
            }
            return;
          }
        } catch (e) { /* 轮询失败不打断 */ }
      }
      if (!any) stopPolling();
    }, 4000);
  }

  function stopPolling() {
    if (S.pollTimer) { clearInterval(S.pollTimer); S.pollTimer = null; }
  }

  function updatePollBar(stepKey, d) {
    const jobs = d.jobs || [];
    if (!jobs.length) return;
    const done = d.done || 0, total = d.total || jobs.length;
    const pct = total ? Math.round((done / total) * 100) : 0;
    const rows = $$('#runStepsBox .step-run');
    rows.forEach((r) => {
      const nameEl = r.querySelector('.sr-name');
      if (!nameEl) return;
      const step = (S.overview.steps || []).find((s) => s.label &&
        nameEl.textContent.indexOf(s.label) === 0);
      if (!step || step.key !== stepKey) return;
      let bar = r.querySelector('.bar');
      if (!bar) {
        bar = document.createElement('div');
        bar.className = 'bar';
        r.querySelector('.sr-main').appendChild(bar);
      }
      bar.innerHTML = `<i style="width:${pct}%"></i>`;
      const meta = r.querySelector('.sr-meta');
      if (meta) {
        meta.textContent = `出图中 ${done}/${total} 张 · 预计 ${fmtEta(
          (jobs[0] && jobs[0].expected_seconds) || 0)}`;
      }
    });
  }

  /* ============================================================
     发布（★ 二次确认）
     ============================================================ */
  async function doPublish(t) {
    const plat = platformLabel(t.platform);
    const ok = window.confirm(
      '确认发布到' + plat + '？\n\n' +
      '这会把内容发到**公开平台**，所有人可见。\n' +
      '标题：' + (t.title || '') + '\n' +
      '配图：' + (t.images || []).length + ' 张' +
      (t.video_path ? ' + 视频' : '') + '\n\n' +
      '点「确定」立即发布。');
    if (!ok) return;
    try {
      setBusy(true);
      toast('发布中…');
      const d = await POST(`/api/tasks/${t.id}/publish`, { confirm: true });
      toast('发布成功：' + (d.url || '已发布'), 'ok');
      await refresh();
      await openDetail(t.id);
    } catch (e) {
      toast(e.message, 'err');
      await refresh();
    } finally { setBusy(false); }
  }

  /* ============================================================
     其他视图
     ============================================================ */
  function viewSteps() {
    setTitle('步骤说明', '每个步骤都能单独跑、单独重跑', '');
    $('#content').innerHTML = `
      <div class="card">
        <div class="card-head"><div class="card-title">步骤清单</div></div>
        <div class="steps-grid">
          ${(S.overview.steps || []).map((s) => stepCheckHtml(s, false)).join('')}
        </div>
      </div>
      <div class="card">
        <div class="card-head"><div class="card-title">怎么用</div></div>
        <div class="prose" style="max-height:none">1. 新建发布任务 → 选小说 + 平台
2. 勾选要跑的步骤（不勾的**一定不会跑**，本地生图很贵）
3. 「只跑勾选的步骤」→ 已完成的会自动跳过，出错能续跑
4. 出图是异步的（FLUX 每张 5-12 分钟），界面显示进度
5. 摘要分镜方案是**秒级**的 —— 先看方案再决定要不要出图
6. 预览确认文案和图 → 点「发布」→ **二次确认**才会真发</div>
      </div>`;
  }

  function viewPlatforms() {
    setTitle('登录态', '发布前会检查登录状态', '');
    const ls = (S.overview && S.overview.login_states) || {};
    const plats = (S.overview && S.overview.platforms) || [];
    $('#content').innerHTML = `
      <div class="card">
        <div class="card-head"><div class="card-title">各平台登录态</div></div>
        <table class="tbl">
          <thead><tr><th>平台</th><th>状态</th><th>说明</th></tr></thead>
          <tbody>
            ${plats.map((p) => {
              const s = ls[p.key] || {};
              return `<tr>
                <td>${esc(p.label)}</td>
                <td><span class="login-state">
                  <span class="ls-dot ${s.state || 'none'}"></span>
                  <span class="ls-text">${esc(s.label || '未登录')}</span>
                </span></td>
                <td style="color:var(--np-text-3)">${esc(s.hint || s.message || '')}</td>
              </tr>`;
            }).join('')}
          </tbody>
        </table>
      </div>
      <div class="card">
        <div class="card-head"><div class="card-title">各平台发布策略</div></div>
        <table class="tbl">
          <thead><tr><th>平台</th><th>标题上限</th><th>配图上限</th><th>默认真发</th><th>说明</th></tr></thead>
          <tbody>
            ${plats.map((p) => `<tr>
              <td>${esc(p.label)}</td>
              <td>${p.title_limit} 字符位</td>
              <td>${p.image_limit} 张</td>
              <td>${p.default_real_publish
                ? '<span class="chip ok">是</span>' : '<span class="chip warn">否</span>'}</td>
              <td style="color:var(--np-text-3)">${esc(platformNote(p))}</td>
            </tr>`).join('')}
          </tbody>
        </table>
        <div class="hint" style="margin-top:10px">
          去「设置 → 登录中心」扫码登录。登录态存在 data/.env 的 COOKIE_XHS / COOKIE_ZHIHU / COOKIE_DOUYIN。
        </div>
      </div>`;
  }

  /* ============================================================
     弹层
     ============================================================ */
  function showDetail(title, html, foot) {
    $('#detailTitle').textContent = title;
    $('#detailBody').innerHTML = html;
    $('#detailFoot').innerHTML = foot || '';
    $('#detail').classList.add('on');
    $('#mask').classList.add('on');
  }

  function closeDetail() {
    $('#detail').classList.remove('on');
    $('#mask').classList.remove('on');
    stopPolling();
  }

  /* ============================================================
     渲染
     ============================================================ */
  function render() {
    if (S.view === 'tasks') viewTasks();
    else if (S.view === 'steps') viewSteps();
    else if (S.view === 'platforms') viewPlatforms();
  }

  async function refresh() {
    try {
      await loadTasks();
    } catch (e) { /* 列表失败不阻塞 */ }
  }

  /* ============================================================
     启动
     ============================================================ */
  async function boot() {
    bindNav();
    // 图标
    $$('[data-ico]').forEach((el) => {
      el.innerHTML = ico(el.dataset.ico, 15);
    });
    const lg = $('#logo');
    if (lg) lg.innerHTML = ico('upload', 17);

    try {
      const d = await GET('/api/overview');
      S.overview = d;
      const st = d.login_states || {};
      const bad = Object.values(st).filter((x) => x.state !== 'ok').length;
      $('#aiDot').className = 'dot ' + (bad ? 'warn' : 'ok');
      $('#aiLabel').textContent = bad ? `${bad} 个平台未登录` : '服务正常';
    } catch (e) {
      $('#aiDot').className = 'dot err';
      $('#aiLabel').textContent = '服务未连上';
      toast(e.message, 'err');
    }
    try {
      const b = await GET('/api/books');
      S.books = b.books || [];
    } catch (e) { S.books = []; }
    await refresh();
    render();

    if (window.V5 && V5.init) {
      try { V5.init({ accent: '#3E7BFA' }); } catch (e) { /* 背景层可选 */ }
    }
  }

  document.addEventListener('DOMContentLoaded', boot);
  if (document.readyState !== 'loading') boot();
})();
