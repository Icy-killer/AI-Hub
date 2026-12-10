/* ================================================================
   新闻讯息 · 信息门户 交互脚本
   ================================================================
   ★ 核心约束（★ 用户明说 + 上一轮炒股模块踩过的坑 ★）：

   ★★ 不要「每隔 N 秒整体重绘」★★
     上一轮炒股模块踩过：整页 innerHTML 重建 ⇒ 刺眼闪烁。
     这里严格用**就地更新**：
       - 新条目用 `insertBefore` **追加**到列表顶部
       - 已有条目**永不重建**（同一个 DOM 节点原地改 class / text）
       - 只有「切换类目 / 搜索」这种**用户主动换数据集**才整列替换

   ★★ 滚动要能暂停 ★★
     跑马灯 hover 暂停；新闻流新条目用 CSS 动画淡入，不做整列闪烁。

   ★★ hover 触发 AI 分析不能阻塞列表交互 ★★
     分析走 `fetch` 异步；同一时刻只保留一个 in-flight 请求
     （新的 hover 会 abort 旧的），结果按 item_id 落到对应面板。
   ================================================================ */
(function () {
  'use strict';

  var CFG = window.NEWS_PORTAL || {};
  var API = CFG.api || '/api/portal';

  /* ------------------------------------------------------------ 状态 */
  var state = {
    category: CFG.category || 'all',
    query: '',
    source: '',
    limit: 60,
    offset: 0,
    total: 0,
    /* ★ 已渲染条目的 id 集合 —— 用来判断「这条是不是新的」 */
    seen: Object.create(null),
    /* ★ 当前选中的条目 id（右侧剖析对应它） */
    selected: 0,
    /* ★ in-flight 的分析请求（新的 hover 会 abort 它） */
    analysisAbort: null,
    /* ★ 剖析缓存（前端也存一份，避免重复请求） */
    analysisCache: Object.create(null),
    /* ★ 轮询定时器 */
    timer: null,
    /* ★ 剖析历史（右下角「最近分析」） */
    history: [],
    /* ★ 订阅集合：key = kind + '\u0000' + target */
    subs: Object.create(null)
  };

  function $(sel, root) { return (root || document).querySelector(sel); }
  function $$(sel, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(sel));
  }
  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  /* ------------------------------------------------------------ 顶栏搜索 */
  var searchInput = $('#p-search-input');
  var searchClear = $('#p-search-clear');
  var searchTimer = null;

  if (searchInput) {
    searchInput.addEventListener('input', function () {
      clearTimeout(searchTimer);
      /* ★ 300ms 防抖 —— 别每敲一个字就打一次库 */
      searchTimer = setTimeout(function () {
        state.query = (searchInput.value || '').trim();
        reloadFeed(true);
      }, 300);
    });
    searchInput.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') {
        clearTimeout(searchTimer);
        state.query = (searchInput.value || '').trim();
        reloadFeed(true);
      }
    });
  }
  if (searchClear) {
    searchClear.addEventListener('click', function () {
      if (searchInput) searchInput.value = '';
      state.query = '';
      reloadFeed(true);
    });
  }

  /* ------------------------------------------------------------ 来源筛选 */
  var srcSelect = $('#p-source-select');
  var srcStar = $('#p-src-star');

  /* ★ 来源星标：随下拉选择刷新（★ 选中某个来源 ⇒ 能关注它） */
  function refreshSrcStar() {
    if (!srcStar) return;
    var v = srcSelect ? (srcSelect.value || '') : '';
    srcStar.setAttribute('data-target', v);
    var on = !!state.subs[subKey('source', v)];
    srcStar.classList.toggle('on', on);
    srcStar.textContent = on ? '★' : '☆';
    srcStar.style.display = v ? '' : 'none';
    srcStar.setAttribute('title',
      v ? (on ? '已关注这个来源（点击取消）' : '关注这个来源，持续跟进')
         : '先选一个来源');
  }

  if (srcSelect) {
    srcSelect.addEventListener('change', function () {
      state.source = srcSelect.value || '';
      state.offset = 0;
      refreshSrcStar();
      reloadFeed(true);
      /* ★ 同步地址栏 */
      try {
        var u = new URL(window.location.href);
        if (state.source) u.searchParams.set('source', state.source);
        else u.searchParams.delete('source');
        window.history.replaceState({}, '', u.toString());
      } catch (err) { /* 忽略 */ }
    });
  }

  /* ------------------------------------------------------------ 导航（类目切换） */
  $$('.p-tab').forEach(function (btn) {
    btn.addEventListener('click', function () {
      if (btn.classList.contains('on')) return;
      $$('.p-tab').forEach(function (b) { b.classList.remove('on'); });
      btn.classList.add('on');
      state.category = btn.getAttribute('data-cat') || 'all';
      state.offset = 0;
      reloadFeed(true);
      /* ★ 同步地址栏（可分享 / 刷新保持） */
      try {
        var u = new URL(window.location.href);
        u.searchParams.set('cat', state.category);
        window.history.replaceState({}, '', u.toString());
      } catch (err) { /* 忽略 */ }
    });
  });

  /* ------------------------------------------------------------ 订阅（关注）星标 */
  function subKey(kind, target) { return kind + '\u0000' + target; }

  function renderStars() {
    $$('.p-star').forEach(function (st) {
      var kind = st.getAttribute('data-kind');
      var target = st.getAttribute('data-target');
      var on = !!state.subs[subKey(kind, target)];
      st.classList.toggle('on', on);
      st.textContent = on ? '★' : '☆';
      st.setAttribute('title', on ? '已关注（点击取消）'
        : (kind === 'source' ? '关注这个来源，持续跟进'
                             : '关注这个类目，持续跟进'));
    });
    /* ★ 来源星标跟着下拉刷新 */
    if (srcStar) refreshSrcStar();
  }

  document.addEventListener('click', function (e) {
    var st = e.target.closest ? e.target.closest('.p-star') : null;
    if (!st) return;
    e.preventDefault();
    e.stopPropagation();
    toggleSub(st.getAttribute('data-kind'), st.getAttribute('data-target'));
  });

  function toggleSub(kind, target) {
    var key = subKey(kind, target);
    var on = !!state.subs[key];
    var url = API + '/subscribe';
    fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ kind: kind, target: target, enabled: !on })
    }).then(function (r) { return r.json(); }).then(function (d) {
      if (d && d.ok) {
        if (d.enabled) { state.subs[key] = true; }
        else { delete state.subs[key]; }
        renderStars();
        toast(d.enabled ? ('已关注「' + target + '」') : ('已取消关注「' + target + '」'));
        /* ★ 关注状态变了 → 「我的关注」流可能变了 ⇒ 拉一次 */
        if (state.category === 'followed') reloadFeed(true);
        loadSubs();
      }
    }).catch(function () {
      toast('关注操作失败');
    });
  }

  function loadSubs() {
    fetch(API + '/subscriptions').then(function (r) { return r.json(); })
      .then(function (d) {
        if (!d || !d.ok) return;
        state.subs = Object.create(null);
        (d.subscriptions || []).forEach(function (s) {
          if (s.enabled) state.subs[subKey(s.kind, s.target)] = true;
        });
        renderStars();
      }).catch(function () { /* 忽略 */ });
  }

  /* ------------------------------------------------------------ 新闻流渲染 */
  var feedEl = $('#p-feed');
  var feedCountEl = $('#p-feed-count');
  var feedHeadEl = $('#p-feed-title');

  function itemNode(it, isFresh) {
    var el = document.createElement('article');
    el.className = 'p-item' + (isFresh ? ' fresh' : '');
    el.setAttribute('data-id', it.id);

    var side = document.createElement('div');
    side.className = 'p-item-side';
    var d = document.createElement('span');
    d.className = 'p-item-date';
    d.textContent = it.header_date || '';
    side.appendChild(d);
    var c = document.createElement('span');
    c.className = 'p-item-cat';
    c.textContent = it.category_label || it.category || '';
    side.appendChild(c);

    var main = document.createElement('div');
    main.className = 'p-item-main';

    var h = document.createElement('h3');
    h.className = 'p-item-title';
    h.textContent = it.title || '';
    main.appendChild(h);

    if (it.subtitle) {
      var s = document.createElement('p');
      s.className = 'p-item-sub';
      s.textContent = it.subtitle;
      main.appendChild(s);
    }

    var foot = document.createElement('div');
    foot.className = 'p-item-foot';
    var src = document.createElement('span');
    src.className = 'src';
    src.textContent = it.source_site || '来源未知';
    foot.appendChild(src);
    if (it.source_text) {
      var tg = document.createElement('span');
      tg.className = 'tag';
      tg.textContent = (it.source_text || '').split('｜')[0].trim().slice(0, 26);
      foot.appendChild(tg);
    }
    var link = document.createElement('a');
    link.className = 'read';
    link.href = '/portal/article/' + it.id;
    link.textContent = '阅读全文 →';
    /* ★ 阻止冒泡：点链接不该触发「选中 → AI 分析」 */
    link.addEventListener('click', function (e) { e.stopPropagation(); });
    foot.appendChild(link);

    main.appendChild(foot);
    el.appendChild(side);
    el.appendChild(main);
    return el;
  }

  function applyItems(items, append) {
    if (!feedEl) return;
    var added = 0;
    items.forEach(function (it) {
      var id = String(it.id);
      if (state.seen[id]) return;      /* ★ 已渲染过 ⇒ 跳过，绝不重建 */
      state.seen[id] = true;
      var node = itemNode(it, append && added > 0);
      if (append) {
        /* ★ 就地追加：新节点插到最前 —— 不动已有节点 */
        feedEl.insertBefore(node, feedEl.firstChild);
      } else {
        feedEl.appendChild(node);
      }
      added++;
    });

    var empty = $('#p-feed-empty');
    if (items.length === 0 && !append) {
      if (!empty) {
        var e = document.createElement('div');
        e.id = 'p-feed-empty';
        e.className = 'p-empty';
        e.textContent = '这个类目下还没有内容。换个类目，或去「报纸」看看。';
        feedEl.appendChild(e);
      }
    } else if (empty) {
      empty.remove();
    }
    if (feedCountEl) {
      feedCountEl.textContent = state.total + ' 条';
    }
  }

  /* ★ 载入中提示（就地插，不清空列表） */
  function showLoading() {
    if (!feedEl) return;
    var l = document.createElement('div');
    l.className = 'p-loading';
    l.id = 'p-loading';
    l.innerHTML = '<span class="pulse-dot">◌</span> 正在载入…';
    feedEl.insertBefore(l, feedEl.firstChild);
  }
  function hideLoading() {
    var l = $('#p-loading');
    if (l) l.remove();
  }

  function feedUrl(offset) {
    var u = new URL(API + '/feed', window.location.origin);
    if (state.category && state.category !== 'all') u.searchParams.set('category', state.category);
    if (state.query) u.searchParams.set('q', state.query);
    if (state.source) u.searchParams.set('source', state.source);
    u.searchParams.set('limit', String(state.limit));
    u.searchParams.set('offset', String(offset || 0));
    return u.toString();
  }

  /* ★ 整列替换（只在「用户主动换数据集」时用） */
  function reloadFeed(reset) {
    if (reset) {
      state.seen = Object.create(null);
      state.offset = 0;
      if (feedEl) {
        /* ★ 只清 feed 容器，不动右侧剖析栏（避免闪） */
        while (feedEl.firstChild) feedEl.removeChild(feedEl.firstChild);
      }
    }
    showLoading();
    return fetch(feedUrl(0)).then(function (r) { return r.json(); }).then(function (d) {
      hideLoading();
      if (!d || !d.ok) return;
      state.total = d.total || 0;
      if (feedHeadEl) {
        /* ★ 注意：这里是**类名**选择器 `.p-tab`，不是 `#p-tab`
          —— tab 上没有 id="p-tab"，写成 # 会永远选不到（静默失败）。 */
        var t = $('.p-tab[data-cat="' + state.category + '"]');
        feedHeadEl.textContent = t ? (t.getAttribute('data-title') || '新闻流')
                                    : '新闻流';
      }
      applyItems(d.items || [], false);
    }).catch(function () {
      hideLoading();
      toast('新闻流载入失败');
    });
  }

  /* ★★★ 增量刷新（★ 核心：只追加，不重建 ★★★）
     每 45 秒拉一次「最新的前 N 条」，
     已见过的 id 直接跳过 ⇒ 只有真正的新条目会被插到列表顶部。 */
  function pollNew() {
    if (!feedEl) return;
    fetch(feedUrl(0)).then(function (r) { return r.json(); }).then(function (d) {
      if (!d || !d.ok) return;
      state.total = d.total || state.total;
      var fresh = (d.items || []).filter(function (it) {
        return !state.seen[String(it.id)];
      });
      if (fresh.length) {
        /* ★ 追加（insertBefore），已有条目一个都不动 */
        applyItems(fresh, true);
        toast('新增 ' + fresh.length + ' 条新闻');
      }
    }).catch(function () { /* 静默失败，不打扰用户 */ });
  }

  /* ------------------------------------------------------------ 右侧剖析 */
  var anTitle = $('#p-an-title');
  var anSrc = $('#p-an-src');
  var anBody = $('#p-an-body');
  var anWait = $('#p-an-wait');
  var anErr = $('#p-an-err');
  var anHist = $('#p-an-hist');

  function setPanelState(mode, payload) {
    if (anBody) anBody.style.display = (mode === 'body') ? '' : 'none';
    if (anWait) anWait.style.display = (mode === 'wait') ? '' : 'none';
    if (anErr) anErr.style.display = (mode === 'err') ? '' : 'none';
    if (mode === 'body' && payload && anBody) {
      renderAnalysis(payload);
    }
    if (mode === 'err' && payload && anErr) {
      anErr.innerHTML = '';
      var m = document.createElement('div');
      m.textContent = payload.error || '分析失败';
      anErr.appendChild(m);
      var b = document.createElement('button');
      b.className = 'retry';
      b.textContent = '重试';
      b.addEventListener('click', function () {
        if (state.selected) analyze(state.selected, true);
      });
      anErr.appendChild(b);
    }
  }

  function sectionBlock(label, text, streaming) {
    var wrap = document.createElement('div');
    wrap.className = 'p-an-sec';
    var h = document.createElement('div');
    h.className = 'h';
    h.textContent = label;
    wrap.appendChild(h);
    var t = document.createElement('div');
    t.className = 't' + (streaming ? ' streaming' : '');
    t.textContent = text || '';
    wrap.appendChild(t);
    return wrap;
  }

  function renderAnalysis(a) {
    if (!anBody) return;
    anBody.innerHTML = '';
    if (anTitle) {
      anTitle.textContent = a.title || '';
      anTitle.style.display = a.title ? '' : 'none';
    }
    if (anSrc) {
      var bits = [];
      if (a.source_site) bits.push(a.source_site);
      if (a.header_date) bits.push(a.header_date);
      if (a.elapsed_ms) bits.push('分析耗时 ' + a.elapsed_ms + 'ms');
      if (a.cached) bits.push('缓存命中');
      anSrc.textContent = bits.join(' · ');
      anSrc.style.display = bits.length ? '' : 'none';
    }
    if (a.meaning) anBody.appendChild(sectionBlock('这意味着什么', a.meaning));
    if (a.life) anBody.appendChild(sectionBlock('对生活的影响', a.life));
    if (a.work) anBody.appendChild(sectionBlock('对工作的影响', a.work));
    if (!a.meaning && !a.life && !a.work && a.text) {
      anBody.appendChild(sectionBlock('这意味着什么', a.text));
    }
  }

  function pushHistory(entry) {
    state.history.unshift(entry);
    if (state.history.length > 6) state.history.pop();
    if (!anHist) return;
    anHist.innerHTML = '';
    var h = document.createElement('div');
    h.className = 'h';
    h.textContent = '最近分析';
    anHist.appendChild(h);
    state.history.forEach(function (e) {
      var row = document.createElement('div');
      row.className = 'row';
      var t = document.createElement('span');
      t.className = 't';
      t.textContent = e.title || '';
      row.appendChild(t);
      var ms = document.createElement('span');
      ms.className = 'ms';
      ms.textContent = e.elapsed_ms ? (e.elapsed_ms + 'ms') : '';
      row.appendChild(ms);
      row.addEventListener('click', function () {
        var el = $('.p-item[data-id="' + e.id + '"]');
        if (el) {
          el.scrollIntoView({ behavior: 'smooth', block: 'center' });
          selectItem(e.id, el);
        }
      });
      anHist.appendChild(row);
    });
  }

  /* ★ 选中条目（列表上打标 + 右侧开始分析） */
  function selectItem(id, el) {
    $$('.p-item.sel').forEach(function (n) { n.classList.remove('sel'); });
    if (el) el.classList.add('sel');
    state.selected = id;
    analyze(id, false);
  }

  /* ★★ hover / 点击 → AI 实时分析 ★★ */
  function analyze(id, force) {
    if (!id) return;
    /* 命中前端缓存 ⇒ 直接渲染（0 延迟） */
    if (!force && state.analysisCache[id]) {
      renderAnalysis(state.analysisCache[id]);
      setPanelState('body', state.analysisCache[id]);
      return;
    }
    /* ★ 新的 hover ⇒ 取消旧的 in-flight（避免旧结果覆盖新的） */
    if (state.analysisAbort) {
      try { state.analysisAbort.abort(); } catch (e) { /* 忽略 */ }
      state.analysisAbort = null;
    }
    setPanelState('wait', null);
    if (anWait) {
      anWait.innerHTML = '正在用大白话解读这条新闻<span class="dots"></span>';
    }
    var ctrl = ('AbortController' in window) ? new AbortController() : null;
    state.analysisAbort = ctrl;

    var t0 = performance.now();
    /* ★ force=1 ⇒ 跳过服务端缓存（重算）。默认走缓存。 */
    var url = API + '/analyze/' + id + (force ? '?force=1' : '');
    fetch(url, {
      signal: ctrl ? ctrl.signal : undefined,
      headers: { 'X-Requested-With': 'fetch' }
    }).then(function (r) { return r.json(); }).then(function (d) {
      if (!d || !d.ok) throw new Error((d && d.error) || '分析失败');
      var wall = Math.round(performance.now() - t0);
      var rec = {
        id: id,
        title: d.title || '',
        source_site: d.source_site || '',
        header_date: d.header_date || '',
        meaning: d.meaning || '',
        life: d.life || '',
        work: d.work || '',
        text: d.text || '',
        elapsed_ms: d.elapsed_ms || wall,
        cached: !!d.cached
      };
      state.analysisCache[id] = rec;
      /* ★ 只有当前选中的那条才渲染（旧的请求回来不抢屏）。
        ★ 注意：这里比的是「请求发起时选中的那条」，
          不是「现在选中的那条」—— 否则直接调 analyze() 时
          （没有先设 state.selected）结果会被丢掉。
          ⇒ 记住发起时的 selected，请求回来时只判断
            「用户有没有又选了别的」。 */
      if (state.selected && state.selected !== id) return;
      state.selected = id;
      renderAnalysis(rec);
      setPanelState('body', rec);
      pushHistory(rec);
    }).catch(function (e) {
      if (e && e.name === 'AbortError') return;
      if (state.selected && state.selected !== id) return;
      setPanelState('err', { error: (e && e.message) || '分析失败' });
    }).then(function () {
      if (state.analysisAbort === ctrl) state.analysisAbort = null;
    });
  }

  /* ★ 列表 hover → 分析（鼠标选中即分析） */
  if (feedEl) {
    feedEl.addEventListener('mouseover', function (e) {
      var it = e.target.closest ? e.target.closest('.p-item') : null;
      if (!it) return;
      var id = parseInt(it.getAttribute('data-id') || '0', 10);
      if (!id || id === state.selected) return;
      /* ★ 只更新「选中」样式 + 触发分析；不重建任何节点 */
      $$('.p-item.sel').forEach(function (n) { n.classList.remove('sel'); });
      it.classList.add('sel');
      state.selected = id;
      analyze(id, false);
    });
    feedEl.addEventListener('click', function (e) {
      if (e.target.closest && e.target.closest('a')) return;
      var it = e.target.closest ? e.target.closest('.p-item') : null;
      if (!it) return;
      var id = parseInt(it.getAttribute('data-id') || '0', 10);
      if (id) selectItem(id, it);
    });
  }

  /* ------------------------------------------------------------ toast */
  var toastEl = null;
  function toast(msg) {
    if (!toastEl) {
      toastEl = document.createElement('div');
      toastEl.style.cssText =
        'position:fixed;left:50%;bottom:26px;transform:translateX(-50%);' +
        'z-index:999;padding:9px 18px;border-radius:999px;' +
        'background:var(--ui-surface-solid,rgba(20,28,32,.95));' +
        'color:var(--ui-text,#EEF3F6);font-size:12.5px;' +
        'border:1px solid var(--ui-line-2,rgba(255,255,255,.16));' +
        'box-shadow:0 8px 24px rgba(0,0,0,.34);' +
        'opacity:0;transition:opacity .2s ease,transform .2s ease;';
      document.body.appendChild(toastEl);
    }
    toastEl.textContent = msg;
    toastEl.style.opacity = '1';
    toastEl.style.transform = 'translateX(-50%) translateY(-4px)';
    clearTimeout(toastEl._t);
    toastEl._t = setTimeout(function () {
      toastEl.style.opacity = '0';
      toastEl.style.transform = 'translateX(-50%) translateY(0)';
    }, 2200);
  }

  /* ------------------------------------------------------------ 启动 */
  function boot() {
    loadSubs();
    reloadFeed(true);
    /* ★ 轮询：45 秒一次增量刷新（★ 只追加，不整页重建 ★） */
    state.timer = setInterval(pollNew, 45000);
    /* ★ 页面隐藏时暂停轮询（省资源，也避免用户看到跳动） */
    document.addEventListener('visibilitychange', function () {
      if (document.hidden) {
        clearInterval(state.timer);
        state.timer = null;
      } else if (!state.timer) {
        state.timer = setInterval(pollNew, 45000);
        pollNew();
      }
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }

  /* ★ 暴露给 CDP / 自动化测试用 */
  window.__NEWS_PORTAL__ = {
    state: state,
    reloadFeed: reloadFeed,
    pollNew: pollNew,
    analyze: analyze,
    selectItem: selectItem,
    toast: toast
  };
})();
