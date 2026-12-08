/* ==========================================================================
   🐯 老虎炒股 · 通知中心（v2.0）
   - 类型化 Toast（ok / err / warn / info），可堆叠、自动消失、可手动关闭
   - 通知中心面板：历史消息、未读计数、分类筛选、清空
   - 关键事件主动推送（研判完成 / 下单成交 / 价格异动 / 风控告警）
   ========================================================================== */

const TQNotify = (() => {

  const TYPES = {
    ok: { icon: '<span class="tq-ico" data-ico="check"></span>', color: '#00A86B', label: '成功' },
    err: { icon: '<span class="tq-ico" data-ico="x"></span>', color: '#C8102E', label: '错误' },
    warn: { icon: '<span class="tq-ico" data-ico="warning"></span>', color: '#E8890C', label: '警告' },
    info: { icon: '<span class="tq-ico" data-ico="info"></span>', color: '#005BAC', label: '提示' },
  };

  const items = [];        // 全部通知（新的在前）
  const MAX_ITEMS = 100;
  let unread = 0;
  let panel = null;
  let badge = null;
  let filter = 'all';

  // ==================== Toast ====================
  function toast(msg, type = 'info', opts = {}) {
    const cfg = TYPES[type] || TYPES.info;
    const dur = opts.duration ?? (type === 'err' ? 5200 : 2800);

    let box = document.getElementById('toastBox');
    if (!box) {
      box = document.createElement('div');
      box.id = 'toastBox';
      box.style.cssText = 'position:fixed;right:16px;bottom:16px;z-index:9000;' +
        'display:flex;flex-direction:column;gap:8px;align-items:flex-end;pointer-events:none';
      document.body.appendChild(box);
    }

    const el = document.createElement('div');
    el.style.cssText = 'pointer-events:auto;display:flex;align-items:flex-start;gap:9px;' +
      'max-width:min(400px,88vw);background:#fff;border:1px solid var(--line);border-left:3px solid ' +
      cfg.color + ';border-radius:10px;padding:11px 13px;box-shadow:0 8px 26px rgba(0,0,0,.13);' +
      'font-size:var(--fs-13);line-height:1.55;color:var(--ink);animation:tqSlideIn .22s ease-out';
    el.innerHTML = `<span style="flex-shrink:0">${cfg.icon}</span>
      <span style="flex:1;min-width:0;word-break:break-word">${escapeHtml(msg)}</span>
      <button style="border:none;background:none;cursor:pointer;color:var(--ink3);font-size:var(--fs-15);line-height:1;padding:0 2px">×</button>`;
    el.querySelector('button').onclick = () => remove(el);
    box.appendChild(el);

    while (box.children.length > 4) box.removeChild(box.firstChild);

    const timer = setTimeout(() => remove(el), dur);
    el.addEventListener('mouseenter', () => clearTimeout(timer));

    if (opts.toCenter !== false) push(msg, type, opts);
    return el;
  }

  function remove(el) {
    if (!el || !el.parentNode) return;
    el.style.transition = 'opacity .18s, transform .18s';
    el.style.opacity = '0';
    el.style.transform = 'translateX(20px)';
    setTimeout(() => el.remove(), 190);
  }

  // ==================== 通知中心 ====================
  function push(msg, type, opts = {}) {
    items.unshift({
      id: Date.now() + Math.random().toString(36).slice(2, 7),
      msg: String(msg),
      type: type in TYPES ? type : 'info',
      at: new Date(),
      read: false,
      tag: opts.tag || '',
      action: opts.action || null,
    });
    if (items.length > MAX_ITEMS) items.pop();
    unread++;
    updateBadge();
    if (panel && panel.classList.contains('on')) renderPanel();
  }

  function updateBadge() {
    if (!badge) badge = document.getElementById('notifyBadge');
    if (!badge) return;
    badge.textContent = unread > 99 ? '99+' : String(unread);
    badge.style.display = unread > 0 ? 'inline-flex' : 'none';
  }

  function ensurePanel() {
    if (panel) return;
    panel = document.createElement('div');
    panel.id = 'notifyPanel';
    panel.className = 'mask';
    panel.innerHTML = `
      <div class="modal" style="max-width:520px;width:94vw;display:flex;flex-direction:column;max-height:78vh">
        <div class="modal-h" style="display:flex;align-items:center;gap:10px">
          <span style="flex:1;display:inline-flex;align-items:center;gap:6px"><span class="top-ico" data-ico="bell"></span>通知中心</span>
          <button class="btn ghost sm" id="ntClear">清空</button>
          <button class="btn ghost sm" id="ntReadAll">全部已读</button>
        </div>
        <div class="modal-b" style="padding:0;overflow:hidden;display:flex;flex-direction:column">
          <div id="ntFilters" style="display:flex;gap:6px;padding:10px 14px;border-bottom:1px solid var(--line);flex-wrap:wrap"></div>
          <div id="ntList" style="overflow-y:auto;padding:6px 0"></div>
        </div>
      </div>`;
    document.body.appendChild(panel);
    panel.addEventListener('click', e => { if (e.target === panel) close(); });

    document.getElementById('ntClear').onclick = () => {
      items.length = 0; unread = 0; updateBadge(); renderPanel();
    };
    document.getElementById('ntReadAll').onclick = () => {
      items.forEach(i => i.read = true); unread = 0; updateBadge(); renderPanel();
    };
  }

  function open() {
    ensurePanel();
    panel.classList.add('on');
    renderPanel();
    items.forEach(i => i.read = true);
    unread = 0;
    updateBadge();
  }

  function close() {
    if (panel) panel.classList.remove('on');
  }

  function isOpen() { return panel && panel.classList.contains('on'); }

  function renderPanel() {
    const fb = document.getElementById('ntFilters');
    const lb = document.getElementById('ntList');
    if (!fb || !lb) return;

    const counts = { all: items.length };
    items.forEach(i => { counts[i.type] = (counts[i.type] || 0) + 1; });

    const chips = [['all', '全部'], ...Object.keys(TYPES).map(t => [t, TYPES[t].label])];
    fb.innerHTML = chips.map(([k, label]) =>
      `<button class="nt-chip${filter === k ? ' on' : ''}" data-k="${k}">
        ${label}${counts[k] ? ` <b>${counts[k]}</b>` : ''}</button>`).join('');
    fb.querySelectorAll('.nt-chip').forEach(b => {
      b.onclick = () => { filter = b.dataset.k; renderPanel(); };
    });

    const list = items.filter(i => filter === 'all' || i.type === filter);
    if (!list.length) {
      lb.innerHTML = '<div class="empty" style="padding:40px 20px;color:var(--ink3)">' +
        '<div class="empty-ico"><span class="top-ico" data-ico="bell"></span></div>暂无通知</div>';
      return;
    }

    lb.innerHTML = list.map(i => {
      const cfg = TYPES[i.type] || TYPES.info;
      const t = i.at;
      const hh = String(t.getHours()).padStart(2, '0');
      const mm = String(t.getMinutes()).padStart(2, '0');
      const ss = String(t.getSeconds()).padStart(2, '0');
      return `<div class="nt-item${i.read ? '' : ' unread'}" data-id="${i.id}">
        <span class="nt-ico" style="color:${cfg.color}">${cfg.icon}</span>
        <div style="flex:1;min-width:0">
          <div class="nt-msg">${escapeHtml(i.msg)}</div>
          <div class="sub">${hh}:${mm}:${ss}${i.tag ? ' · ' + escapeHtml(i.tag) : ''}</div>
        </div>
        ${i.action ? `<button class="btn sm" data-act="${i.id}">${escapeHtml(i.action.label || '查看')}</button>` : ''}
      </div>`;
    }).join('');

    lb.querySelectorAll('.nt-item').forEach(el => {
      el.onclick = e => {
        const act = e.target.closest('[data-act]');
        const it = items.find(x => x.id === el.dataset.id);
        if (!it) return;
        if (act) {
          e.stopPropagation();
          if (it.action && it.action.run) it.action.run();
          close();
        } else {
          it.read = true;
          unread = Math.max(0, unread - 1);
          updateBadge();
          el.classList.remove('unread');
        }
      };
    });
  }

  function escapeHtml(s) {
    return String(s ?? '').replace(/[&<>"']/g, c =>
      ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  // ==================== 业务事件总线 ====================
  const bus = {};

  function on(evt, fn) {
    (bus[evt] = bus[evt] || []).push(fn);
  }

  function emit(evt, payload) {
    (bus[evt] || []).forEach(fn => { try { fn(payload); } catch (e) { } });
  }

  function install() {
    const btn = document.getElementById('notifyBtn');
    if (btn) {
      btn.onclick = () => (isOpen() ? close() : open());
      badge = document.getElementById('notifyBadge');
      updateBadge();
    }
    document.addEventListener('keydown', e => {
      if (e.key === 'Escape' && isOpen()) close();
    });
  }

  return {
    toast, push, open, close, isOpen, on, emit, install, items,
    get unread() { return unread; },
  };
})();

window.TQNotify = TQNotify;

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', () => TQNotify.install());
} else {
  TQNotify.install();
}
