/**
 * AI 交易建议前端（v3.6.8）
 *
 * 虎哥需求：
 * 「每次打开 AI 都可以根据虚拟仓、自选股、新闻、行情等建议买卖，
 *   我可以一键同意或者拒绝，这样的话就可以很快虚拟操作起来」
 *
 * 设计：
 *   ① 卡片展示建议列表（动作 / 标的 / 数量 / 价格 / 置信度 / 理由）
 *   ② 每条两个按钮：**同意**（自动下单成交）/ **忽略**
 *   ③ 顶部汇总条：买/卖/持数量 + 大盘状态一句话
 *   ④ 进入交易台自动加载；切账户时跟随
 *
 * 后端：GET /api/v1/ai-advisor/suggestions?account_type=virtual
 *       POST /api/v1/ai-advisor/execute  {fingerprint}
 *       POST /api/v1/ai-advisor/reject   {fingerprint}
 */
(function () {
  const TQ = window.TQ = window.TQ || {};

  let _sugs = [];
  let _busy = false;

  /** 动作 → 配色（涨红跌绿：买入红、卖出绿） */
  function actionStyle(action) {
    switch (action) {
      case 'buy':
      case 'add':
        return { color: 'var(--red)', bg: 'var(--red-l)', icon: '<span class="tq-ico" data-ico="chart"></span>' };
      case 'sell':
      case 'reduce':
        return { color: 'var(--green)', bg: 'var(--green-l)', icon: '<span class="tq-ico" data-ico="chart"></span>' };
      default:
        return { color: 'var(--ink2)', bg: 'var(--bg-2)', icon: '<span class="tq-ico" data-ico="x"></span>' };
    }
  }

  /** ★ 图标（★ v5-icons.js 可能没加载 → 兜底） */
  function iconSvg(key, size) {
    try {
      if (window.iconSvg) return window.iconSvg(key, size, '');
    } catch (e) { /* ignore */ }
    return '';
  }

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function cls(v) {
    if (v == null) return 'flat';
    return v > 0 ? 'up' : (v < 0 ? 'down' : 'flat');
  }

  /** 加载建议 */
  async function loadAiSuggestions(force) {
    const box = document.getElementById('aiAdvisorBox');
    if (!box) return;
    if (_busy && !force) return;

    // ★ 卡片已放在 acc-virtual 容器内 → 实仓时容器整体隐藏，卡片自然不可见
    //   这里只负责「虚拟仓时才拉数据」
    const acc = window._tradeAcc || 'virtual';
    if (acc !== 'virtual') return;

    _busy = true;
    if (!box.dataset.loaded) {
      box.innerHTML = '<div class="empty sm"><span class="spin dark"></span><br>AI 正在分析持仓、股池、新闻与行情…</div>';
    }
    try {
      const j = await TQ.api(`/api/v1/ai-advisor/suggestions?account_type=${acc}`);
      if (j.code !== 0) {
        box.innerHTML = `<div class="empty sm"><div class="empty-ico"><span class="tq-ico" data-ico="bot"></span></div>${esc(j.message || 'AI 建议生成失败')}</div>`;
        return;
      }
      _sugs = (j.data && j.data.suggestions) || [];
      renderAiSuggestions(j.data || {});
      box.dataset.loaded = '1';
    } catch (e) {
      box.innerHTML = `<div class="empty sm"><div class="empty-ico"><span class="tq-ico" data-ico="bot"></span></div>加载失败：${esc(e.message || e)}</div>`;
    } finally {
      _busy = false;
    }
  }

  /** 渲染 */
  function renderAiSuggestions(data) {
    const box = document.getElementById('aiAdvisorBox');
    if (!box) return;
    const sum = data.summary || {};
    const sugs = data.suggestions || [];

    if (!sugs.length) {
      box.innerHTML = `
        <div class="empty sm"><div class="empty-ico"><span class="tq-ico" data-ico="bot"></span></div>当前没有需要操作的标的
          <div class="sub">${esc(sum.market_note || '')}</div></div>`;
      return;
    }

    const stats = `
      <div class="ai-stat-strip">
        <div class="ai-stat"><div class="ai-stat-l">买入 / 加仓</div>
          <div class="ai-stat-v" style="color:var(--red)">${sum.buy || 0}</div></div>
        <div class="ai-stat"><div class="ai-stat-l">减仓 / 卖出</div>
          <div class="ai-stat-v" style="color:var(--green)">${sum.sell || 0}</div></div>
        <div class="ai-stat"><div class="ai-stat-l">持有 / 观望</div>
          <div class="ai-stat-v">${sum.hold || 0}</div></div>
        <div class="ai-stat"><div class="ai-stat-l">虚拟仓</div>
          <div class="ai-stat-v">${sum.position_count || 0} 只</div>
          <div class="ai-stat-s">市值 ¥${Number(sum.total_market_value || 0).toLocaleString('zh-CN', { maximumFractionDigits: 0 })}</div></div>
        <div class="ai-stat"><div class="ai-stat-l">今日盈亏</div>
          <div class="ai-stat-v ${cls(sum.today_pnl)}">${sum.today_pnl > 0 ? '+' : ''}¥${Number(sum.today_pnl || 0).toLocaleString('zh-CN', { maximumFractionDigits: 0 })}</div></div>
        <div class="ai-stat ai-stat-wide"><div class="ai-stat-l">市场状态</div>
          <div class="ai-stat-s" style="margin-top:4px">${esc(sum.market_note || '')}</div>
          <div class="ai-stat-s">情报 ${sum.news_count || 0} 条 · 股池 ${sum.watchlist_count || 0} 只</div></div>
      </div>`;

    // ★★ 2026-12-06：★ 交易关联条（★ 「建议与之前的交易有关联」的直观呈现）
    const tc = data.trade_context || {};
    const recent = tc.recent || [];
    const ctxBar = `
      <div class="ai-ctx-bar">
        <span class="ai-ctx-l">${iconSvg('history', 13, '')} 近 24 小时成交 <b>${tc.total || 0}</b> 笔</span>
        ${Object.keys(tc.counts || {}).map(k =>
          `<span class="ai-ctx-chip">${k === 'buy' ? '买入' : k === 'sell' ? '卖出' : k} ${tc.counts[k]}</span>`
        ).join('')}
        <span class="ai-ctx-hint">买 ${Math.round((tc.cooldown_buy_seconds || 0) / 60)} 分钟 / 卖 ${Math.round((tc.cooldown_sell_seconds || 0) / 60)} 分钟冷却中不再重复建议</span>
        ${recent.length ? `<span class="ai-ctx-recent">${recent.map(r =>
          `${r.action === 'buy' ? '买' : '卖'} ${r.stock_code} ${r.quantity}股@${r.price}`
        ).slice(0, 4).join(' · ')}</span>` : ''}
      </div>`;

    const list = sugs.map((x) => {
      const st = actionStyle(x.action);
      const conf = Math.round((x.confidence || 0) * 100);
      const reasons = (x.reasons || []).map((r) => `<li>${esc(r)}</li>`).join('');
      const tags = [];
      if (x.tech_score != null) tags.push(`<span class="ai-tag">技术分 ${x.tech_score}</span>`);
      if (x.grade) tags.push(`<span class="ai-tag">${esc(x.grade)}</span>`);
      if (x.support && x.resistance) tags.push(`<span class="ai-tag">区间 ${Number(x.support).toFixed(2)}~${Number(x.resistance).toFixed(2)}</span>`);
      if (x.stop_loss) tags.push(`<span class="ai-tag">止损 ${Number(x.stop_loss).toFixed(2)}</span>`);
      if (x.change_pct != null) tags.push(`<span class="ai-tag ${cls(x.change_pct)}">今日 ${x.change_pct > 0 ? '+' : ''}${Number(x.change_pct).toFixed(2)}%</span>`);
      if (x.pnl_pct != null) tags.push(`<span class="ai-tag ${cls(x.pnl_pct)}">盈亏 ${x.pnl_pct > 0 ? '+' : ''}${Number(x.pnl_pct).toFixed(1)}%</span>`);
      tags.push(`<span class="ai-tag">${x.source === 'position' ? '来自持仓' : '来自股池'}</span>`);
      // ★★ 2026-12-06：★ 关联标签（★ 冷却 / 反向操作 / 无关联）
      const rel = (x.context || {}).relation;
      if (rel === 'cooldown') {
        tags.push(`<span class="ai-tag ai-tag-cool">冷却中 · ${esc(x.context_text || '')}</span>`);
      } else if (rel === 'recent_opposite') {
        tags.push(`<span class="ai-tag ai-tag-link">${esc(x.context_text || '')}</span>`);
      } else if (x.action_original) {
        tags.push(`<span class="ai-tag ai-tag-cool">已因近期操作降级为观望</span>`);
      }

      const canExec = x.executable && x.action !== 'hold';
      const cooled = x.action_adjust || (x.context || {}).relation === 'cooldown';
      return `
        <div class="ai-item${cooled ? ' ai-cooled' : ''}" data-fp="${esc(x.fingerprint)}">
          <div class="ai-item-h">
            <span class="ai-action" style="background:${st.bg};color:${st.color}">${st.icon} ${esc(x.action_label)}</span>
            <span class="ai-name">${esc(x.stock_name || x.stock_code)}</span>
            <span class="ai-code">${esc(x.stock_code)}</span>
            <span class="ai-qty">${x.quantity > 0 ? `${x.quantity} 股` : '—'}</span>
            <span class="ai-price">${x.current_price != null ? Number(x.current_price).toFixed(2) : '—'}</span>
            <span class="ai-conf" title="置信度">
              <i style="width:${conf}%"></i><b>${conf}</b>
            </span>
            <div class="ai-item-act">
              ${canExec ? `<button class="btn primary xs" onclick="aiExecSuggestion('${esc(x.fingerprint)}')">同意</button>` : ''}
              <button class="btn ghost xs" onclick="aiRejectSuggestion('${esc(x.fingerprint)}')">忽略</button>
            </div>
          </div>
          <div class="ai-tags">${tags.join('')}</div>
          <ul class="ai-reasons">${reasons}</ul>
        </div>`;
    }).join('');

    box.innerHTML = stats + ctxBar + `<div class="ai-list">${list}</div>`;
  }

  /** 一键同意 → 自动下单 */
  async function aiExecSuggestion(fp) {
    const item = document.querySelector(`.ai-item[data-fp="${fp}"]`);
    if (item) item.classList.add('ai-busy');
    try {
      const acc = window._tradeAcc || 'virtual';
      const j = await TQ.api('/api/v1/ai-advisor/execute?account_type=' + acc, {
        method: 'POST', body: JSON.stringify({ fingerprint: fp }),
      });
      if (j.code === 0) {
        if (item) {
          item.classList.remove('ai-busy');
          item.classList.add('ai-done');
          const act = item.querySelector('.ai-item-act');
          if (act) act.innerHTML = '<span class="ai-ok"><span class="tq-ico" data-ico="check"></span> 已成交</span>';
        }
        if (window.toast) window.toast(j.message || '已执行', 'ok');
        // 刷新持仓
        if (window.loadPositions) window.loadPositions(acc);
        if (window.loadTradeAll) window.loadTradeAll();
        if (window.renderPosPanel) window.renderPosPanel(acc);
      } else {
        if (item) item.classList.remove('ai-busy');
        if (window.toast) window.toast(j.message || '执行失败', 'error');
      }
    } catch (e) {
      if (item) item.classList.remove('ai-busy');
      if (window.toast) window.toast('执行失败：' + (e.message || e), 'error');
    }
  }

  /** 一键忽略 */
  async function aiRejectSuggestion(fp) {
    const item = document.querySelector(`.ai-item[data-fp="${fp}"]`);
    try {
      await TQ.api('/api/v1/ai-advisor/reject', {
        method: 'POST', body: JSON.stringify({ fingerprint: fp }),
      });
      if (item) {
        item.classList.add('ai-rejected');
        const act = item.querySelector('.ai-item-act');
        if (act) act.innerHTML = '<span class="ai-muted">已忽略</span>';
      }
    } catch (e) {
      if (window.toast) window.toast('操作失败', 'error');
    }
  }

  /** 刷新按钮 */
  function refreshAiAdvisor() {
    const box = document.getElementById('aiAdvisorBox');
    if (box) box.dataset.loaded = '';
    loadAiSuggestions(true);
  }

  window.loadAiSuggestions = loadAiSuggestions;
  window.refreshAiAdvisor = refreshAiAdvisor;
  window.aiExecSuggestion = aiExecSuggestion;
  window.aiRejectSuggestion = aiRejectSuggestion;
  window.renderAiSuggestions = renderAiSuggestions;
})();
