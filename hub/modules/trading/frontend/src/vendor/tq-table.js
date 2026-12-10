/* ==========================================================================
   🐯 老虎炒股 · 通用表格增强（v1.8）
   - 点击表头排序（数值 / 字符串 / 涨跌幅）
   - 内置关键词搜索框
   - 列显隐控制
   - 空状态 / 错误态 / 加载态统一处理
   ========================================================================== */

const TQTable = (() => {

  const instances = [];

  /**
   * @param {object} cfg
   *   tbodyId       tbody 元素 id
   *   tableId       table 元素 id（可选，自动推断）
   *   columns       [{key,label,type:'text'|'num'|'pct',align,hidden,sortable}]
   *   onRow         (item, index) => '<td>...</td>' 拼接的行 HTML
   *   emptyMsg      空数据文案
   *   search        是否显示搜索框
   *   colToggle     是否显示列控制
   *   toolbarId     工具栏容器 id（搜索框/列按钮放这里）
   */
  function create(cfg) {
    const inst = {
      cfg,
      data: [],
      filtered: [],
      sortKey: null,
      sortDir: 'desc',
      keyword: '',
      hidden: new Set(),
      state: 'empty',
      stateMsg: '',
      stateOpts: {},
    };
    instances.push(inst);

    // 默认隐藏列
    (cfg.columns || []).forEach(c => { if (c.hidden) inst.hidden.add(c.key); });

    // 把操作绑定到实例上（便于 inst.setData(data, state, msg, opts) 调用）
    inst.setData = (data, state, msg, opts) => setData(inst, data, state, msg, opts);
    inst.render = () => render(inst);
    inst.applyFilter = () => applyFilter(inst);

    buildToolbar(inst);
    bindHeader(inst);
    return inst;
  }

  // ==================== 工具栏 ====================
  function buildToolbar(inst) {
    const tb = document.getElementById(inst.cfg.toolbarId);
    if (!tb) return;
    const hasSearch = inst.cfg.search !== false;
    const hasCol = inst.cfg.colToggle !== false;
    if (!hasSearch && !hasCol) return;

    const box = document.createElement('div');
    box.className = 'tbl-tools';
    box.innerHTML = `
      ${hasSearch ? `<div class="tbl-search">
        <input class="inp" placeholder="筛选${inst.cfg.name || ''}…" autocomplete="off">
      </div>` : ''}
      ${hasCol ? `<button class="btn ghost sm" title="列显示设置"><span class="tq-ico" data-ico="list"></span> 列</button>` : ''}
    `;
    tb.appendChild(box);

    if (hasSearch) {
      const inp = box.querySelector('input');
      inp.addEventListener('input', () => {
        inst.keyword = inp.value.trim();
        applyFilter(inst);
      });
      inst.searchInput = inp;
    }
    if (hasCol) {
      const btn = box.querySelector('button');
      btn.onclick = e => { e.stopPropagation(); openColPicker(inst, btn); };
    }
  }

  // ==================== 列控制 ====================
  function openColPicker(inst, anchor) {
    let pop = document.getElementById('tqColPicker');
    if (pop) pop.remove();

    pop = document.createElement('div');
    pop.id = 'tqColPicker';
    pop.style.cssText = 'position:fixed;z-index:300;background:#fff;border:1px solid var(--line);' +
      'border-radius:10px;box-shadow:0 10px 30px rgba(0,0,0,.14);padding:10px 12px;min-width:170px';
    const cols = inst.cfg.columns || [];
    pop.innerHTML = cols.map(c => `
      <label style="display:flex;align-items:center;gap:8px;padding:5px 4px;font-size:var(--fs-13);cursor:pointer">
        <input type="checkbox" data-k="${c.key}" ${inst.hidden.has(c.key) ? '' : 'checked'}>
        <span>${TQ.esc(c.label)}</span>
      </label>`).join('');
    document.body.appendChild(pop);

    const rect = anchor.getBoundingClientRect();
    pop.style.top = (rect.bottom + 6) + 'px';
    pop.style.left = Math.max(8, Math.min(rect.left - 60, window.innerWidth - 190)) + 'px';

    pop.querySelectorAll('input').forEach(cb => {
      cb.onchange = () => {
        const k = cb.dataset.k;
        if (cb.checked) inst.hidden.delete(k); else inst.hidden.add(k);
        applyColumns(inst);
      };
    });

    const close = e => {
      if (!pop.contains(e.target) && e.target !== anchor) {
        pop.remove();
        document.removeEventListener('click', close, true);
      }
    };
    setTimeout(() => document.addEventListener('click', close, true), 10);
  }

  function applyColumns(inst) {
    const table = findTable(inst);
    if (!table) return;
    const idx = new Map();
    (inst.cfg.columns || []).forEach((c, i) => idx.set(c.key, i));
    table.querySelectorAll('thead th').forEach((th, i) => {
      const key = th.dataset.key;
      th.style.display = (key && inst.hidden.has(key)) ? 'none' : '';
    });
    render(inst);
  }

  function findTable(inst) {
    const tbody = document.getElementById(inst.cfg.tbodyId);
    return tbody ? tbody.closest('table') : null;
  }

  // ==================== 表头排序 ====================
  function bindHeader(inst) {
    const table = findTable(inst);
    if (!table) return;
    const cols = inst.cfg.columns || [];
    table.querySelectorAll('thead th').forEach((th, i) => {
      const col = cols[i];
      if (!col || col.sortable === false) return;
      th.dataset.key = col.key;
      th.style.cursor = 'pointer';
      th.style.userSelect = 'none';
      th.title = '点击排序';
      if (!th.querySelector('.sort-ico')) {
        const ico = document.createElement('span');
        ico.className = 'sort-ico';
        ico.style.cssText = 'margin-left:4px;font-size:var(--fs-11);color:var(--ink3)';
        th.appendChild(ico);
      }
      th.addEventListener('click', () => {
        if (inst.sortKey === col.key) {
          inst.sortDir = inst.sortDir === 'desc' ? 'asc' : 'desc';
        } else {
          inst.sortKey = col.key;
          inst.sortDir = 'desc';
        }
        applyFilter(inst);
      });
    });
  }

  function updateSortIcons(inst) {
    const table = findTable(inst);
    if (!table) return;
    table.querySelectorAll('thead th').forEach(th => {
      const ico = th.querySelector('.sort-ico');
      if (!ico) return;
      if (th.dataset.key === inst.sortKey) {
        ico.textContent = inst.sortDir === 'desc' ? '▼' : '▲';
        ico.style.color = 'var(--blue)';
      } else {
        ico.textContent = '';
      }
    });
  }

  // ==================== 数据 ====================
  function setData(inst, data, state, msg, opts) {
    inst.data = data || [];
    inst.state = state || (inst.data.length ? 'ok' : 'empty');
    inst.stateMsg = msg || '';
    inst.stateOpts = opts || {};
    applyFilter(inst);
  }

  function applyFilter(inst) {
    const kw = inst.keyword.toLowerCase();
    let rows = inst.data.slice();

    if (kw) {
      rows = rows.filter(it => {
        const cols = inst.cfg.columns || [];
        return cols.some(c => {
          const v = it[c.key];
          return v !== null && v !== undefined && String(v).toLowerCase().includes(kw);
        });
      });
    }

    if (inst.sortKey) {
      const col = (inst.cfg.columns || []).find(c => c.key === inst.sortKey);
      const dir = inst.sortDir === 'desc' ? -1 : 1;
      rows.sort((a, b) => {
        let va = a[inst.sortKey], vb = b[inst.sortKey];
        if (col && col.type === 'num') {
          va = (va === null || va === undefined || isNaN(va)) ? -Infinity : Number(va);
          vb = (vb === null || vb === undefined || isNaN(vb)) ? -Infinity : Number(vb);
          return (va - vb) * dir;
        }
        va = String(va ?? ''); vb = String(vb ?? '');
        return va.localeCompare(vb, 'zh-CN') * dir;
      });
    }

    inst.filtered = rows;
    render(inst);
  }

  function render(inst) {
    const tbody = document.getElementById(inst.cfg.tbodyId);
    if (!tbody) return;

    // 状态态优先
    if (inst.state !== 'ok') {
      const type = inst.state === 'error' ? 'error'
        : (inst.state === 'offline' ? 'offline'
        : (inst.state === 'loading' ? 'loading' : 'empty'));
      const icon = { empty: '<span class="tq-ico" data-ico="box"></span>', error: '', loading: '<span class="tq-ico" data-ico="clock"></span>', offline: '<span class="tq-ico" data-ico="info"></span>' }[type];
      const color = { empty: 'var(--ink3)', error: 'var(--red)', loading: 'var(--ink3)', offline: 'var(--amber)' }[type];
      const colspan = (inst.cfg.columns || []).length;
      const action = inst.stateOpts.actionText
        ? `<div style="margin-top:12px"><button class="btn sm" id="${inst.cfg.tbodyId}_retry">${inst.stateOpts.actionText}</button></div>` : '';
      const html = `<tr><td colspan="${colspan}"><div class="empty" style="color:${color}">
        <div class="empty-ico">${icon}</div><div>${TQ.esc(inst.stateMsg || '暂无数据')}</div>${action}</div></td></tr>`;
      // ★ 2026-12-10 BUG1：内容没变就不写 DOM（见 render() 末尾的说明）
      setBody(inst, tbody, html);
      const btn = document.getElementById(inst.cfg.tbodyId + '_retry');
      if (btn && inst.stateOpts.onAction) btn.onclick = inst.stateOpts.onAction;
      updateSortIcons(inst);
      return;
    }

    if (!inst.filtered.length) {
      const colspan = (inst.cfg.columns || []).length;
      const html = `<tr><td colspan="${colspan}"><div class="empty" style="color:var(--ink3)">
        <div class="empty-ico"><span class="tq-ico" data-ico="search"></span></div><div>${inst.keyword ? '没有匹配「' + TQ.esc(inst.keyword) + '」的记录' : (inst.cfg.emptyMsg || '暂无数据')}</div></div></td></tr>`;
      setBody(inst, tbody, html);
      updateSortIcons(inst);
      return;
    }

    const cols = inst.cfg.columns || [];
    const cellIdx = [];
    cols.forEach((c, i) => { if (!inst.hidden.has(c.key)) cellIdx.push(i); });

    // v2.2 · 分组渲染（按 groupBy 字段插入分组标题行）
    // 注意：分组时先按组聚拢（组内保持当前排序），否则同组数据会被排序打散
    const groupBy = inst.cfg.groupBy;
    const rowsHtml = [];

    const renderRow = (it, i) => {
      const tds = inst.cfg.onRow(it, i);
      // onRow 返回数组（每元素一个 <td>）；兼容返回字符串的旧写法
      const arr = Array.isArray(tds) ? tds : [tds];
      const cells = cellIdx.map(ci => (arr[ci] || '')).join('');
      return `<tr data-i="${i}" data-grp="${groupBy ? TQ.esc(it[groupBy] || '未分类') : ''}">${cells}</tr>`;
    };

    if (groupBy) {
      const groups = new Map();
      inst.filtered.forEach((it, i) => {
        const g = it[groupBy] || '未分类';
        if (!groups.has(g)) groups.set(g, []);
        groups.get(g).push([it, i]);
      });
      groups.forEach((list, g) => {
        rowsHtml.push(`<tr class="grp-row"><td colspan="${(inst.cfg.columns || []).length}">
          <span class="grp-t">${TQ.esc(g)}</span><span class="grp-c">${list.length}</span></td></tr>`);
        list.forEach(([it, i]) => rowsHtml.push(renderRow(it, i)));
      });
    } else {
      inst.filtered.forEach((it, i) => rowsHtml.push(renderRow(it, i)));
    }

    // ★ ★ ★ 2026-12-10 BUG1 修：★ ★ ★ 表格整块重绘 → 每 3 秒闪一次 ★ ★ ★
    // ★ 根因：行情轮询每 3 秒调一次 setData() → render() → tbody.innerHTML = ...
    // ★      innerHTML 赋值会**销毁并重建全部 DOM 节点**（103 行自选股 / 8 行虚拟持仓），
    // ★      浏览器要重新布局 + 重新绘制 ⇒ 用户看到整张表在「跳」⇒ 晃眼。
    // ★ 修法：**HTML 字符串一样就不碰 DOM**（值变了才重绘）。
    // ★      注意：滚动位置、选中态、hover 态因此也不会被莫名重置。
    setBody(inst, tbody, rowsHtml.join(''));

    // 隐藏列
    const table = findTable(inst);
    if (table) {
      table.querySelectorAll('thead th').forEach((th, i) => {
        const key = th.dataset.key;
        th.style.display = (key && inst.hidden.has(key)) ? 'none' : '';
      });
    }
    updateSortIcons(inst);

    // 行点击回调
    if (inst.cfg.onRowClick) {
      tbody.querySelectorAll('tr[data-i]').forEach(tr => {
        tr.style.cursor = 'pointer';
        tr.onclick = e => {
          if (e.target.closest('button')) return;   // 点按钮不触发行点击
          inst.cfg.onRowClick(inst.filtered[+tr.dataset.i], +tr.dataset.i);
        };
      });
    }
  }

  /**
   * ★ 2026-12-10 BUG1：写 tbody 的唯一入口 —— **内容没变就不动 DOM**
   * @param {object} inst 表格实例（缓存上次 HTML 在 inst._lastHtml）
   * @param {HTMLElement} tbody
   * @param {string} html 要写入的 HTML
   */
  function setBody(inst, tbody, html) {
    if (inst._lastHtml === html) return;      // ★ 没变 → 什么都不做
    tbody.innerHTML = html;
    inst._lastHtml = html;
  }

  /**
   * ★ 2026-12-10 BUG1：**外部直接改了 tbody（骨架屏等）→ 让缓存失效**
   *   否则 setBody 会以为「内容没变」而跳过写入 → DOM 停在骨架屏上。
   * @param {string} tbodyId
   */
  function invalidate(tbodyId) {
    instances.forEach(inst => {
      if (inst.cfg.tbodyId === tbodyId) inst._lastHtml = null;
    });
  }

  return { create, setData, invalidate, instances };
})();

window.TQTable = TQTable;
