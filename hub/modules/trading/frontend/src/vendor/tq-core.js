/* ==========================================================================
   🐯 老虎炒股 · 核心增强模块（v1.6）
   - 全局错误捕获（未捕获异常 / Promise 拒绝）
   - 网络状态检测与断线提示
   - 统一空状态 / 错误状态 / 加载态 组件
   - 重试包装器
   ========================================================================== */

const TQCore = (() => {

  // ==================== 状态 ====================
  const state = {
    online: navigator.onLine !== false,
    lastError: null,
    errorCount: 0,
    listeners: [],
  };

  const ERRORS = [];
  const MAX_ERRORS = 50;

  function recordError(kind, message, detail) {
    state.lastError = { kind, message, detail, at: Date.now() };
    state.errorCount++;
    ERRORS.unshift(state.lastError);
    if (ERRORS.length > MAX_ERRORS) ERRORS.pop();
    notify(kind, message);
  }

  function notify(kind, message) {
    state.listeners.forEach(fn => {
      try { fn(kind, message); } catch (e) { /* 监听器异常不影响主流程 */ }
    });
  }

  function onError(fn) {
    state.listeners.push(fn);
    return () => {
      const i = state.listeners.indexOf(fn);
      if (i >= 0) state.listeners.splice(i, 1);
    };
  }

  // ==================== 全局错误捕获 ====================
  function install() {
    window.addEventListener('error', e => {
      // 资源加载错误（favicon / 静态资源）不打扰用户
      if (e.target && e.target !== window && e.target.tagName) {
        const tag = e.target.tagName.toLowerCase();
        if (['img', 'link', 'script'].includes(tag)) return;
      }
      recordError('js', e.message || '脚本错误', {
        file: e.filename, line: e.lineno, col: e.colno,
        stack: e.error && e.error.stack ? String(e.error.stack).slice(0, 500) : null,
      });
    });

    window.addEventListener('unhandledrejection', e => {
      const reason = e.reason;
      const msg = (reason && (reason.message || reason.toString())) || '未处理的 Promise 拒绝';
      recordError('promise', String(msg).slice(0, 200),
        reason && reason.stack ? String(reason.stack).slice(0, 500) : null);
    });

    window.addEventListener('offline', () => {
      state.online = false;
      notify('offline', '网络已断开');
    });
    window.addEventListener('online', () => {
      state.online = true;
      notify('online', '网络已恢复');
    });
  }

  // ==================== 网络状态 ====================
  function isOnline() { return state.online && navigator.onLine !== false; }

  function isNetworkError(j) {
    return !!(j && (j.networkError || j.code === -1));
  }

  // ==================== 统一状态组件 ====================
  /**
   * 渲染空状态 / 错误状态 / 加载态
   * @param {string} containerId 容器 id
   * @param {string} type  empty | error | loading | offline
   * @param {string} msg  文案
   * @param {object} opts { icon, actionText, onAction, colspan }
   */
  function stateBlock(containerId, type, msg, opts = {}) {
    const el = document.getElementById(containerId);
    if (!el) return;
    const icon = opts.icon || {
      empty: '<span class="tq-ico" data-ico="box"></span>', error: '<span class="tq-ico" data-ico="warning"></span>', loading: '<span class="tq-ico" data-ico="clock"></span>', offline: '<span class="tq-ico" data-ico="info"></span>',
    }[type] || 'info';

    const color = {
      empty: 'var(--ink3)', error: 'var(--red)',
      loading: 'var(--ink3)', offline: 'var(--amber)',
    }[type] || 'var(--ink3)';

    const action = opts.actionText
      ? `<div style="margin-top:12px"><button class="btn sm" id="${containerId}_retry">${opts.actionText}</button></div>`
      : '';

    el.innerHTML = `<div class="empty" style="color:${color}">
      <div class="empty-ico">${icon}</div>
      <div>${escapeHtml(msg)}</div>
      ${action}
    </div>`;

    const btn = document.getElementById(containerId + '_retry');
    if (btn && opts.onAction) btn.onclick = opts.onAction;
  }

  /** 表格行的空状态（带 colspan） */
  function stateRow(containerId, colspan, type, msg, opts = {}) {
    const el = document.getElementById(containerId);
    if (!el) return;
    const icon = opts.icon || {
      empty: '<span class="tq-ico" data-ico="box"></span>', error: '<span class="tq-ico" data-ico="warning"></span>', loading: '<span class="tq-ico" data-ico="clock"></span>', offline: '<span class="tq-ico" data-ico="info"></span>',
    }[type] || 'info';
    const color = {
      empty: 'var(--ink3)', error: 'var(--red)',
      loading: 'var(--ink3)', offline: 'var(--amber)',
    }[type] || 'var(--ink3)';
    const action = opts.actionText
      ? `<div style="margin-top:12px"><button class="btn sm" id="${containerId}_retry">${opts.actionText}</button></div>`
      : '';
    el.innerHTML = `<tr><td colspan="${colspan}"><div class="empty" style="color:${color}">
      <div class="empty-ico">${icon}</div><div>${escapeHtml(msg)}</div>${action}</div></td></tr>`;
    const btn = document.getElementById(containerId + '_retry');
    if (btn && opts.onAction) btn.onclick = opts.onAction;
  }

  function escapeHtml(s) {
    return String(s ?? '').replace(/[&<>"']/g, c =>
      ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  // ==================== 重试包装 ====================
  /**
   * 包一个异步加载函数，自动处理错误 + 重试
   * @param {Function} fn  要执行的异步函数
   * @param {object} opts { containerId, colspan, loadingMsg, emptyMsg, errorMsg }
   */
  async function withRetry(fn, opts = {}) {
    const { containerId, colspan } = opts;
    try {
      const r = await fn();
      return r;
    } catch (e) {
      const msg = (e && e.message) || String(e);
      recordError('load', msg, { stack: e && e.stack ? String(e.stack).slice(0, 300) : null });
      if (containerId) {
        if (colspan) {
          stateRow(containerId, colspan, 'error',
            opts.errorMsg || `加载失败：${msg}`,
            { actionText: '重试', onAction: () => withRetry(fn, opts) });
        } else {
          stateBlock(containerId, 'error',
            opts.errorMsg || `加载失败：${msg}`,
            { actionText: '重试', onAction: () => withRetry(fn, opts) });
        }
      }
      return null;
    }
  }

  // ==================== 离线横幅 ====================
  let banner = null;
  function updateBanner() {
    if (!isOnline()) {
      if (!banner) {
        banner = document.createElement('div');
        banner.id = 'tqOfflineBar';
        banner.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:9999;' +
          'background:linear-gradient(135deg,#8A6D1F,#5A0917);color:#fff;padding:9px 16px;' +
          'font-size:var(--fs-13);font-weight:600;text-align:center;box-shadow:0 2px 12px rgba(0,0,0,.2)';
        document.body.appendChild(banner);
      }
      banner.textContent = '<span class="tq-ico" data-ico="info"></span> 网络已断开 —— 显示的是最后一次成功获取的数据';
    } else if (banner) {
      banner.remove();
      banner = null;
    }
  }

  function start() {
    install();
    updateBanner();
    window.addEventListener('offline', updateBanner);
    window.addEventListener('online', updateBanner);
  }

  return {
    start, onError, isOnline, isNetworkError,
    stateBlock, stateRow, withRetry,
    get errors() { return ERRORS.slice(); },
    get lastError() { return state.lastError; },
    get errorCount() { return state.errorCount; },
  };
})();

// 自动启动
if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', () => TQCore.start());
} else {
  TQCore.start();
}

window.TQCore = TQCore;
