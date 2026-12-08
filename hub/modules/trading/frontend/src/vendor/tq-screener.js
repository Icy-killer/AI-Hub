/**
 * ⭐ 自选股技术评分榜（v3.6.0）
 *
 * 虎哥需求：
 *   驾驶舱「当前持仓」改为「自选股技术评分排名」（定高滚动表格）
 *   ★ v3.6.2 移除 TOP5 卡片（虎哥反馈：下面已有完整排名，重复了）
 *
 * 数据来自 /api/v1/screener/ranking（后端已做 30 分钟缓存 + 并发限流）。
 */
(function () {
  const TQ = window.TQ = window.TQ || {};

  let _ranking = [];      // 全量排名缓存
  let _loaded = false;

  /** 等级配色（涨红跌绿的中国习惯：强=红 弱=绿） */
  function gradeColor(g) {
    if (g === '强' || g === '偏强') return 'var(--red)';
    if (g === '偏弱' || g === '弱') return 'var(--green)';
    return 'var(--amber)';
  }

  function scoreColor(s) {
    if (s >= 62) return 'var(--red)';
    if (s >= 45) return 'var(--amber)';
    return 'var(--green)';
  }

  /** 加载完整排名（渲染底部表格） */
  async function loadScreenerAll() {
    const box = document.getElementById('rankBody');
    if (box) box.innerHTML = `<tr><td colspan="5"><div class="empty sm"><span class="spin dark"></span><br>计算中…</div></td></tr>`;
    const j = await api('/api/v1/screener/ranking');
    if (j.code !== 0) {
      if (box) box.innerHTML = `<tr><td colspan="5"><div class="empty sm">${esc(j.message || '加载失败')}</div></td></tr>`;
      return;
    }
    _ranking = j.data.items || [];
    _loaded = true;
    renderRankTable(_ranking);
    const u = document.getElementById('rankUpdated');
    if (u) u.textContent = `${j.data.total} 只 · ${j.data.updated_at}${j.data.cached ? ' · 缓存' : ''}`;
  }

  /** 渲染排名表 */
  function renderRankTable(items) {
    const box = document.getElementById('rankBody');
    const sub = document.getElementById('rankSub');
    if (!box) return;
    if (!items || !items.length) {
      box.innerHTML = `<tr><td colspan="5"><div class="empty sm"><div class="empty-ico"><span class="tq-ico" data-ico="info"></span></div>还没有自选股<br>
        <span class="sub">到「自选股」页添加后这里会给出技术评分排名</span></div></td></tr>`;
      if (sub) sub.textContent = '—';
      return;
    }
    if (sub) {
      const strong = items.filter(i => i.score >= 62).length;
      const weak = items.filter(i => i.score < 45).length;
      sub.textContent = `${items.length} 只 · 偏强 ${strong} · 偏弱 ${weak}`;
    }
    box.innerHTML = items.map((it) => `
      <tr onclick="goDeepForCode('${esc(it.stock_code)}')" style="cursor:pointer">
        <td class="code"><b>#${it.rank}</b> ${esc(it.stock_name || '')}
          <div class="sub2">${esc(it.stock_code)}${it.industry ? ' · ' + esc(it.industry) : ''}</div></td>
        <td class="num" style="color:${scoreColor(it.score)};font-weight:700">${(it.score || 0).toFixed(1)}</td>
        <td><span class="bdg" style="color:${gradeColor(it.grade)};border-color:${gradeColor(it.grade)}">${esc(it.grade || '')}</span></td>
        <td class="sub">${it.best ? `<span style="color:var(--red)">${esc(it.best)} ${it.best_score}</span>` : '—'}
          ${it.worst ? `<span style="color:var(--green)">/ ${esc(it.worst)} ${it.worst_score}</span>` : ''}</td>
        <td class="sub">${esc(it.action || '')}</td>
      </tr>`).join('');
  }

  /** 从自选股/任意代码跳到深度研判 */
  function goDeepForCode(code) {
    if (!code) return;
    try {
      const d = $('dcode');
      if (d) d.value = code;
      const pk = $('dcodePicker');
      if (pk) { pk.value = code; pk.dataset.code = code; }
    } catch (e) { /* 元素不存在时忽略 */ }
    go('deep');
  }

  window.loadScreenerAll = loadScreenerAll;
  window.goDeepForCode = goDeepForCode;
})();
