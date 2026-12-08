/* ==========================================================================
   🐯 老虎炒股 · 命令面板与快捷键（v1.7）

   快捷键：
     Cmd/Ctrl + K   打开命令面板
     /             聚焦当前页的搜索框
     1 - 7         快速切换 Tab
     R             刷新当前页数据
     F             聚焦自选股搜索框
     Esc           关闭弹层 / 命令面板
     ?             显示快捷键帮助

   命令面板支持：
     · 股票搜索（代码/名称/拼音首字母）→ 回车加入自选股
     · 页面命令（切 Tab / 刷新 / 导出 / 打开财报）
   ========================================================================== */

const TQCmd = (() => {

  let panel = null;
  let input = null;
  let listEl = null;
  let results = [];
  let activeIdx = -1;
  let mode = 'command';   // command | stock

  // ==================== 命令定义 ====================
  function buildCommands() {
    const cmds = [];
    const tabs = [
      ['cockpit', '<span class="tq-ico" data-ico="target"></span> 驾驶舱'], ['watchlist', '<span class="tq-ico" data-ico="bookmark"></span> 自选股'], ['analysis', '<span class="tq-ico" data-ico="microscope"></span> 分析室'],
      ['deep', '<span class="tq-ico" data-ico="chart"></span> 深度研判'], ['trade', '<span class="tq-ico" data-ico="swap"></span> 交易台'], ['replay', '<span class="tq-ico" data-ico="history"></span> 历史推演'],
    ];
    tabs.forEach(([v, name], i) => {
      cmds.push({
        type: 'cmd', icon: '<span class="tq-ico" data-ico="arrow"></span>', title: `切到 ${name}`,
        hint: `快捷键 ${i + 1}`, keywords: `tab ${v} ${name}`,
        run: () => window.go && window.go(v),
      });
    });
    cmds.push(
      { type: 'cmd', icon: '<span class="tq-ico" data-ico="refresh"></span>', title: '刷新当前页数据', hint: '快捷键 R', keywords: 'refresh reload 刷新',
        run: () => window.refreshCurrent && window.refreshCurrent() },
      { type: 'cmd', icon: '<span class="tq-ico" data-ico="bookmark"></span>', title: '添加自选股', hint: '快捷键 F', keywords: 'add watchlist 自选 添加',
        run: () => { window.go && window.go('watchlist'); setTimeout(() => {
          const el = document.getElementById('wCode'); if (el) { el.focus(); el.select(); } }, 200); } },
      { type: 'cmd', icon: '<span class="tq-ico" data-ico="chart"></span>', title: '打开财报基本面', hint: '', keywords: 'fundamental 财报 基本面',
        run: () => { window.go && window.go('deep'); setTimeout(() => {
          const btn = document.getElementById('fundBtn') || document.getElementById('dbtnRun');
          if (btn) btn.click(); }, 400); } },
      { type: 'cmd', icon: '<span class="tq-ico" data-ico="clock"></span>', title: '设置刷新频率', hint: '', keywords: 'refresh settings 设置 刷新',
        run: () => window.openModal && window.openModal('refreshModal') },
      { type: 'cmd', icon: '<span class="tq-ico" data-ico="save"></span>', title: '导出全部数据（CSV）', hint: '自选股/持仓/委托', keywords: 'export csv 导出',
        run: () => window.exportAll && window.exportAll() },
      { type: 'cmd', icon: '<span class="tq-ico" data-ico="sliders"></span>', title: '查看快捷键', hint: '快捷键 ?', keywords: 'help shortcut 快捷键 帮助',
        run: () => showHelp() },
    );
    return cmds;
  }

  let COMMANDS = [];

  // ==================== 面板 DOM ====================
  function ensurePanel() {
    if (panel) return;
    panel = document.createElement('div');
    panel.id = 'tqCmdPanel';
    panel.className = 'mask';
    panel.innerHTML = `
      <div class="modal" style="max-width:560px;width:92vw">
        <div class="modal-h" style="display:flex;align-items:center;gap:8px">
          <span style="flex:1;display:inline-flex;align-items:center;gap:6px"><span class="top-ico" data-ico="target"></span>老虎炒股命令面板</span>
          <span class="sub" id="tqCmdHint">输入股票代码 / 名称 / 拼音首字母，或输入命令</span>
        </div>
        <div class="modal-b" style="padding:0">
          <input class="inp" id="tqCmdInput" autocomplete="off"
                 placeholder="试试：gzmt / 600519 / 茅台 / 深度 / 刷新"
                 style="border:none;border-bottom:1px solid var(--line);border-radius:0;padding:14px 16px;font-size:var(--fs-15)">
          <div id="tqCmdList" style="max-height:380px;overflow-y:auto"></div>
        </div>
      </div>`;
    document.body.appendChild(panel);
    panel.addEventListener('click', e => { if (e.target === panel) close(); });

    input = document.getElementById('tqCmdInput');
    listEl = document.getElementById('tqCmdList');

    input.addEventListener('input', () => render(input.value));
    input.addEventListener('keydown', e => {
      if (e.key === 'ArrowDown') { e.preventDefault(); move(1); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); move(-1); }
      else if (e.key === 'Enter') { e.preventDefault(); runActive(); }
      else if (e.key === 'Escape') { e.preventDefault(); close(); }
    });
  }

  function open(prefill = '') {
    ensurePanel();
    COMMANDS = buildCommands();
    panel.classList.add('on');
    input.value = prefill;
    render(prefill);
    setTimeout(() => { input.focus(); input.select(); }, 60);
  }

  function close() {
    if (panel) panel.classList.remove('on');
    activeIdx = -1;
  }

  function isOpen() { return panel && panel.classList.contains('on'); }

  // ==================== 渲染 ====================
  function render(kw) {
    const k = (kw || '').trim();
    if (!k) {
      mode = 'command';
      results = COMMANDS.slice(0, 12);
      draw();
      return;
    }
    const up = k.toUpperCase();

    // 先匹配命令
    const cmdHits = COMMANDS.filter(c =>
      c.title.toUpperCase().includes(up) ||
      (c.keywords || '').toUpperCase().includes(up));

    // 再搜股票（异步）
    mode = 'stock';
    results = cmdHits.map(c => ({ ...c, _cmd: true }));
    draw();

    if (k.length >= 1) {
      TQ.searchStocks(k, 10).then(items => {
        if (!isOpen() || input.value.trim().toUpperCase() !== up) return;
        const stockHits = (items || []).map(x => ({
          type: 'stock', icon: '<span class="tq-ico" data-ico="chart"></span>', title: `${x.code}  ${x.name}`,
          hint: `${x.market} · ${x.initials || ''}`,
          data: x,
        }));
        // 代码精确匹配排最前
        stockHits.sort((a, b) => (a.data.code === up ? -1 : b.data.code === up ? 1 : 0));
        results = stockHits.concat(results);
        draw();
      }).catch(() => {});
    }
  }

  function draw() {
    if (!results.length) {
      listEl.innerHTML = '<div style="padding:22px;text-align:center;color:var(--ink3);font-size:var(--fs-13)">无匹配结果</div>';
      return;
    }
    activeIdx = results.length ? 0 : -1;
    listEl.innerHTML = results.map((r, i) => `
      <div class="cmd-item${i === activeIdx ? ' on' : ''}" data-i="${i}">
        <span class="cmd-ico">${r.icon || '▸'}</span>
        <div style="flex:1;min-width:0">
          <div class="cmd-title">${TQ.esc(r.title)}</div>
          ${r.hint ? `<div class="sub">${TQ.esc(r.hint)}</div>` : ''}
        </div>
        ${r.type === 'stock' ? '<span class="cmd-tag">加入自选股</span>' : '<span class="cmd-tag">↵</span>'}
      </div>`).join('');
    listEl.querySelectorAll('.cmd-item').forEach(el => {
      el.onclick = () => { activeIdx = +el.dataset.i; runActive(); };
      el.onmouseenter = () => {
        activeIdx = +el.dataset.i;
        listEl.querySelectorAll('.cmd-item').forEach(x => x.classList.remove('on'));
        el.classList.add('on');
      };
    });
  }

  function move(d) {
    if (!results.length) return;
    activeIdx = (activeIdx + d + results.length) % results.length;
    listEl.querySelectorAll('.cmd-item').forEach((el, i) => el.classList.toggle('on', i === activeIdx));
    const on = listEl.querySelector('.cmd-item.on');
    if (on) on.scrollIntoView({ block: 'nearest' });
  }

  function runActive() {
    const r = results[activeIdx];
    if (!r) return;
    close();
    if (r.type === 'stock') {
      addStock(r.data);
    } else if (r.run) {
      setTimeout(() => { try { r.run(); } catch (e) { TQ.toast('命令执行失败', 'err'); } }, 60);
    }
  }

  // ==================== 加自选股 ====================
  async function addStock(x) {
    if (!x) return;
    TQ.toast(`正在添加 ${x.name}...`);
    const j = await TQ.api('/api/v1/watchlist', {
      method: 'POST',
      body: JSON.stringify({ stock_code: x.code, stock_name: x.name, industry: x.industry || null }),
    });
    if (j.code === 0) {
      TQ.toast(`已添加 ${x.name}`, 'ok');
      if (window.loadWatchlist) window.loadWatchlist(true);
      if (window.loadIndustry) window.loadIndustry();
    } else {
      TQ.toast(j.message || '添加失败', 'err');
    }
  }

  // ==================== 快捷键帮助 ====================
  function showHelp() {
    const rows = [
      ['Cmd / Ctrl + K', '打开命令面板'],
      ['/', '聚焦搜索框'],
      ['1 - 7', '快速切换 Tab'],
      ['R', '刷新当前页'],
      ['F', '聚焦自选股搜索'],
      ['Esc', '关闭弹层'],
      ['?', '显示本帮助'],
    ];
    const html = rows.map(r =>
      `<div class="kv"><span>${r[0]}</span><b>${r[1]}</b></div>`).join('');
    if (window.openModal) {
      const m = document.getElementById('helpModal');
      if (m) {
        const body = m.querySelector('.modal-b');
        if (body) body.innerHTML = html;
        m.classList.add('on');
        return;
      }
    }
    TQ.toast('快捷键：Cmd+K 命令面板 · / 搜索 · 1-7 切页 · R 刷新 · F 自选股', 'ok');
  }

  // ==================== 全局快捷键 ====================
  function isTyping(el) {
    if (!el) return false;
    const t = el.tagName;
    return t === 'INPUT' || t === 'TEXTAREA' || t === 'SELECT' || el.isContentEditable;
  }

  function install() {
    document.addEventListener('keydown', e => {
      // Cmd/Ctrl + K
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        if (isOpen()) close(); else open();
        return;
      }
      if (e.key === 'Escape') {
        if (isOpen()) { close(); return; }
        document.querySelectorAll('.mask.on').forEach(m => m.classList.remove('on'));
        return;
      }
      if (isTyping(e.target)) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;

      const k = e.key;

      // 数字键切 Tab
      if (/^[1-7]$/.test(k)) {
        const tabs = [...document.querySelectorAll('.tab[data-v]')];
        const t = tabs[+k - 1];
        if (t) { e.preventDefault(); t.click(); }
        return;
      }

      // ? 帮助
      if (k === '?') { e.preventDefault(); showHelp(); return; }

      // / 聚焦搜索
      if (k === '/') {
        e.preventDefault();
        const box = document.querySelector('.view.on input[placeholder*="代码"], .view.on input[placeholder*="600519"]');
        if (box) { box.focus(); box.select(); }
        else { open(); }
        return;
      }

      // R 刷新
      if (k === 'r' || k === 'R') {
        e.preventDefault();
        if (window.refreshCurrent) window.refreshCurrent();
        return;
      }

      // F 聚焦自选股
      if (k === 'f' || k === 'F') {
        e.preventDefault();
        if (window.go) window.go('watchlist');
        setTimeout(() => {
          const el = document.getElementById('wCode');
          if (el) { el.focus(); el.select(); }
        }, 200);
      }
    });
  }

  return { open, close, isOpen, install, showHelp, addStock };
})();

window.TQCmd = TQCmd;

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', () => TQCmd.install());
} else {
  TQCmd.install();
}
