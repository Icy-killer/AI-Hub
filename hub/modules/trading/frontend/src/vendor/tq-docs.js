/**
 * 📚 文档中心（v3.0）
 *
 * 把 APP 的「全部资料」内嵌进界面：
 *   · 需求项全清单（45 项，按模块分组，带验收口径）
 *   · API 路由全清单（方法 / 路径 / 摘要 / 参数）
 *   · 使用手册与迁移说明
 *   · 运行时信息快照
 *
 * 数据来自后端 /api/v1/meta/*，与迁移包里的文档同源。
 */
(function () {
  'use strict';

  const DOC = {
    overview: null,   // { version, requirements, routes }
    runtime: null,    // /meta/info
    loaded: false,
  };

  // ==================== 工具 ====================
  const $ = (id) => document.getElementById(id);

  /** 读取 index.html 内嵌的使用手册（与迁移包内同一份文案） */
  function manualText() {
    if (window.__TQ_MANUAL__) return window.__TQ_MANUAL__;
    const el = document.getElementById('tqManualData');
    if (el) {
      window.__TQ_MANUAL__ = el.textContent.trim();
      return window.__TQ_MANUAL__;
    }
    return '';
  }

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function toast(msg, type) {
    if (typeof window.toast === 'function') window.toast(msg, type || 'ok');
    else console.log('[docs]', msg);
  }

  /** API 调用（tq-common.js 把 api 挂在 TQ 命名空间下） */
  function callApi(path) {
    if (typeof window.api === 'function') return window.api(path);
    if (window.TQ && typeof window.TQ.api === 'function') return window.TQ.api(path);
    return Promise.resolve({ code: -1, message: 'API 封装未加载' });
  }

  // ==================== 加载 ====================
  async function loadDocs() {
    try {
      const r = await callApi('/api/v1/meta/overview');
      if (!r || r.code !== 0) {
        toast('加载失败：' + ((r && r.message) || '未知错误'), 'err');
        return;
      }
      DOC.overview = r.data;
      const v = $('docVer');
      if (v) v.textContent = `v${DOC.overview.version} · ${DOC.overview.requirements.stats.total} 项需求 · ${DOC.overview.routes.total} 个接口`;

      // 运行时信息（失败不阻塞主流程）
      try {
        const ri = await callApi('/api/v1/meta/info');
        if (ri && ri.code === 0) DOC.runtime = ri.data;
      } catch (e) { /* 忽略 */ }

      DOC.loaded = true;
      renderDocs();
    } catch (e) {
      toast('加载文档失败：' + e.message, 'err');
    }
  }

  // ==================== 渲染 ====================
  function currentSection() {
    const s = $('docSection');
    return s ? s.value : 'req';
  }

  function keyword() {
    const s = $('docSearch');
    return s ? s.value.trim().toLowerCase() : '';
  }

  function match(kw, ...fields) {
    if (!kw) return true;
    return fields.some((f) => String(f == null ? '' : f).toLowerCase().includes(kw));
  }

  function renderDocs() {
    if (!DOC.loaded) return;
    const sec = currentSection();
    const kw = keyword();

    // 显隐
    const map = {
      req: ['docReqCard', 'docReqBody'],
      api: ['docApiCard', 'docApiBody'],
      manual: ['docManualCard', 'docManualBody'],
      runtime: ['docRunCard', 'docRunBody'],
      llm: ['docLlmCard', 'docLlmBody'],
      backup: ['docBackupCard', 'docBackupBody'],
    };
    Object.keys(map).forEach((k) => {
      const [cid, bid] = map[k];
      const c = $(cid), b = $(bid);
      if (!c || !b) return;
      const on = (k === sec);
      c.style.display = on ? '' : 'none';
      if (on) b.style.display = '';
    });

    if (sec === 'req') renderReqs(kw);
    else if (sec === 'api') renderApis(kw);
    else if (sec === 'manual') renderManual(kw);
    else if (sec === 'llm') { if (window.loadLlmProviders) loadLlmProviders(); }
    else if (sec === 'backup') { if (window.loadBackupStatus) loadBackupStatus(); }
    else renderRuntime(kw);
  }

  // ---------- 需求项 ----------
  function renderReqs(kw) {
    const body = $('docReqBody');
    const sub = $('docReqSub');
    if (!body) return;
    const groups = (DOC.overview.requirements.groups || []);

    let shown = 0;
    const html = groups.map((g) => {
      const items = (g.items || []).filter((it) =>
        match(kw, it.id, it.title, it.detail, it.accept, it.module, it.since));
      if (!items.length) return '';
      shown += items.length;
      const rows = items.map((it) => `
        <div class="doc-item">
          <div class="doc-item-h">
            <span class="doc-id">${esc(it.id)}</span>
            <span class="doc-title">${esc(it.title)}</span>
            <span class="doc-ver">v${esc(it.since)}${it.fixed ? ` → 修复 v${esc(it.fixed)}` : ''}</span>
          </div>
          <div class="doc-line"><span class="doc-lbl">需求</span><span>${esc(it.detail)}</span></div>
          <div class="doc-line"><span class="doc-lbl accept">验收</span><span>${esc(it.accept)}</span></div>
        </div>`).join('');
      return `
        <div class="doc-group">
          <div class="doc-group-h">
            <span class="doc-group-t">${esc(g.module)}</span>
            <span class="doc-group-n">${items.length} / ${g.count} 项</span>
          </div>
          ${rows}
        </div>`;
    }).join('');

    body.innerHTML = shown
      ? html
      : `<div class="empty sm"><div class="empty-ico"><span class="tq-ico" data-ico="search"></span></div>没有匹配「${esc(keyword())}」的需求项</div>`;
    if (sub) {
      sub.textContent = kw
        ? `匹配 ${shown} 项 / 共 ${DOC.overview.requirements.stats.total} 项`
        : `共 ${DOC.overview.requirements.stats.total} 项，覆盖 ${DOC.overview.requirements.stats.modules} 个模块`;
    }
  }

  // ---------- API ----------
  function renderApis(kw) {
    const body = $('docApiBody');
    const sub = $('docApiSub');
    if (!body) return;
    const items = (DOC.overview.routes.items || []);

    const byTag = {};
    items.forEach((r) => {
      if (!match(kw, r.path, r.summary, r.tag, r.method, r.description)) return;
      (byTag[r.tag] = byTag[r.tag] || []).push(r);
    });

    let shown = 0;
    const html = Object.keys(byTag).sort().map((tag) => {
      const list = byTag[tag];
      shown += list.length;
      const rows = list.map((r) => `
        <div class="doc-api">
          <span class="m-${r.method.toLowerCase()}">${esc(r.method)}</span>
          <code class="doc-path">${esc(r.path)}</code>
          <span class="doc-api-s">${esc(r.summary || r.description || '')}</span>
        </div>`).join('');
      return `
        <div class="doc-group">
          <div class="doc-group-h">
            <span class="doc-group-t">${esc(tag)}</span>
            <span class="doc-group-n">${list.length} 个接口</span>
          </div>
          ${rows}
        </div>`;
    }).join('');

    body.innerHTML = shown
      ? html
      : `<div class="empty sm"><div class="empty-ico"><span class="tq-ico" data-ico="search"></span></div>没有匹配的接口</div>`;
    if (sub) {
      sub.textContent = kw
        ? `匹配 ${shown} 个 / 共 ${items.length} 个`
        : `共 ${items.length} 个接口 · Swagger 在线文档：/docs`;
    }
  }

  // ---------- 手册 ----------
  /**
   * ★ 2026-12-07 零 emoji：把文本里的 emoji 换成同名的扁平 SVG。
   * 手册是 Markdown 源文（index.html 的 #tqManualData），
   * 里面为了可读性用了不少 emoji（📖🔬📊💹…）——
   * ★ emoji 在 macOS 上是「Apple 立体拟物图标」，★ 和本站的扁平单色图标体系冲突，
   * ★ 而且会随系统字体变化（★ 同一台机器不同版本可能长得不一样）。
   * ★ 手册是在 <pre> 里渲染的，★ 不能直接塞 <svg>（会被 esc 转义），
   *   所以做法是：**先转义，再把转义后的 emoji 占位符换回 SVG**。
   */
  const EMOJI_RE = /[\u{1F300}-\u{1FAFF}\u{1F000}-\u{1F2FF}\u{1F900}-\u{1F9FF}\u{2705}\u{274C}\u{26A0}]/gu;

  /** 转义 + emoji 换 SVG（★ 顺序不能反：★ 先 esc 再替换） */
  function escIcons(s) {
    const html = esc(s);
    return html.replace(EMOJI_RE, (m) => {
      try {
        if (typeof window.iconFromEmoji === 'function') {
          return window.iconFromEmoji(m, 14, 'ico-inline');
        }
      } catch (e) { /* 图标库没加载就原样留着 */ }
      return '';
    });
  }

  function renderManual(kw) {
    const body = $('docManualBody');
    if (!body) return;
    const m = manualText();
    if (!m) {
      body.innerHTML = `<div class="empty sm"><div class="empty-ico"><span class="tq-ico" data-ico="book"></span></div>手册未加载</div>`;
      return;
    }
    if (kw) {
      // 命中行高亮
      const lines = m.split('\n');
      const hit = lines.filter((l) => l.toLowerCase().includes(kw));
      body.innerHTML = hit.length
        ? `<pre class="doc-pre">${escIcons(hit.join('\n'))}</pre>`
        : `<div class="empty sm"><div class="empty-ico"><span class="tq-ico" data-ico="search"></span></div>手册中没有「${esc(kw)}」</div>`;
    } else {
      body.innerHTML = `<pre class="doc-pre">${escIcons(m)}</pre>`;
    }
  }

  // ---------- 运行时 ----------
  function renderRuntime(kw) {
    const body = $('docRunBody');
    if (!body) return;
    const r = DOC.runtime;
    if (!r) {
      body.innerHTML = `<div class="empty sm"><div class="empty-ico">运行时信息未加载</div>`;
      return;
    }
    const rows = [
      ['应用', r.app], ['版本', 'v' + r.version],
      ['API 前缀', r.api_prefix], ['监听端口', r.port],
      ['数据目录', r.data_dir], ['前端目录', r.web_dir],
      ['打包模式', r.is_frozen ? '是（APP）' : '否（开发）'],
      ['单用户模式', r.local_single_user ? `是（${r.default_user}）` : '否'],
      ['路由策略', r.routing_mode],
      ['本地引擎', `${r.local_llm.provider} · ${r.local_llm.model}`],
      ['本地地址', r.local_llm.base_url],
      ['在线引擎', `${r.cloud_llm.engine_count} 个 Key 轮转`],
      ['在线地址', r.cloud_llm.api_url],
      ['行情源', r.market_source],
      ['单只最大仓位', (r.risk.max_position_ratio * 100) + '%'],
      ['日内最大亏损', (r.risk.max_daily_loss_ratio * 100) + '%'],
      ['总仓位上限', (r.risk.max_total_exposure * 100) + '%'],
      ['佣金费率', (r.risk.commission_rate * 10000) + '‱'],
      ['印花税率', (r.risk.stamp_tax_rate * 1000) + '‰'],
    ];
    const filtered = rows.filter(([k, v]) => match(kw, k, v));
    body.innerHTML = filtered.length
      ? `<table class="doc-table"><tbody>${filtered.map(([k, v]) =>
          `<tr><th>${esc(k)}</th><td>${esc(v)}</td></tr>`).join('')}</tbody></table>`
      : `<div class="empty sm"><div class="empty-ico"><span class="tq-ico" data-ico="search"></span></div>没有匹配的项</div>`;
  }

  // ==================== 复制 / 导出 ====================
  function collectText() {
    const sec = currentSection();
    if (sec === 'req') {
      const groups = (DOC.overview.requirements.groups || []);
      return groups.map((g) => {
        const lines = [`## ${g.module}`];
        (g.items || []).forEach((it) => {
          lines.push(`- [${it.id}] ${it.title}（v${it.since}${it.fixed ? `→v${it.fixed}` : ''}）`);
          lines.push(`  需求：${it.detail}`);
          lines.push(`  验收：${it.accept}`);
        });
        return lines.join('\n');
      }).join('\n\n');
    }
    if (sec === 'api') {
      return (DOC.overview.routes.items || []).map((r) =>
        `${r.method} ${r.path} — ${r.summary || ''}`).join('\n');
    }
    if (sec === 'manual') return manualText();
    return JSON.stringify(DOC.runtime || {}, null, 2);
  }

  function copyDocs() {
    const text = collectText();
    if (!text) { toast('暂无可复制内容', 'err'); return; }
    const done = () => toast(`已复制 ${text.length} 字`);
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done).catch(() => fallbackCopy(text, done));
    } else {
      fallbackCopy(text, done);
    }
  }

  function fallbackCopy(text, done) {
    try {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      document.body.removeChild(ta);
      done();
    } catch (e) {
      toast('复制失败，请手动选择', 'err');
    }
  }

  function exportBundle() {
    toast('正在打包，请稍候…');
    const url = '/api/v1/export/bundle?format=zip';
    // 用 fetch + blob 下载，保证能拿到文件名
    fetch(url).then((r) => r.blob()).then((b) => {
      const d = new Date();
      const p = (n) => String(n).padStart(2, '0');
      const name = `老虎炒股_迁移包_${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}.zip`;
      const a = document.createElement('a');
      a.href = URL.createObjectURL(b);
      a.download = name;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      setTimeout(() => URL.revokeObjectURL(a.href), 3000);
      toast(`迁移包已下载（${(b.size / 1024 / 1024).toFixed(1)} MB）`);
    }).catch((e) => toast('导出失败：' + e.message, 'err'));
  }

  // ==================== 暴露 ====================
  window.loadDocs = loadDocs;
  window.renderDocs = renderDocs;
  window.copyDocs = copyDocs;
  window.exportBundle = exportBundle;
  window.__TQ_DOCS__ = DOC;
})();
