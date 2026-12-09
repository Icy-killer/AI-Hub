/**
 * 📊 统一持仓面板（v3.6.6）
 *
 * 虎哥需求：
 *   1. 实仓 / 虚拟仓**界面信息一致** —— 仓位风险、行业判断、趋势逻辑
 *      用饼状图、柱状图表示
 *   2. 持仓要能看到**当日涨跌、成交量额** + 累计盈亏
 *   3. 虚拟仓能在持仓行上直接买卖 + 支持条件单
 *
 * 实现：**一个组件，两个账户类型**。
 *   实仓和虚仓调用同一个 renderPanel(accountType)，
 *   数据来自 /api/v1/screener/analytics?account_type=xxx
 *   → 结构必然一致，只是数据不同。
 */
(function () {
  const TQ = window.TQ = window.TQ || {};

  const _state = {
    real: null,
    virtual: null,
    active: 'real',
  };

  // ==================== 图表工具（纯 CSS / SVG，无外部库）===================
  const PALETTE = [
    '#005BAC', '#C8102E', '#0F8A5F', '#E8A33D', '#6B4FBB',
    '#0093B0', '#D14C7C', '#5A6B7B', '#8B6F47', '#2E7D32',
  ];

  function colorAt(i) { return PALETTE[i % PALETTE.length]; }

  // ★ v3.6.9 安全转数字（行情字段可能是 null / 字符串 / '—'）
  function num(v) {
    const n = Number(v);
    return Number.isFinite(n) ? n : 0;
  }

  // ★ v3.6.9 安全转数字（行情字段可能是 null / 字符串 / '—'）
  /** 环形饼图（仓位分布） */
  function donutPie(items, total) {
    if (!items || !items.length) return '<div class="chart-empty">暂无持仓</div>';
    const sum = total || items.reduce((s, x) => s + (x.value || 0), 0) || 1;
    let acc = 0;
    const segs = items.map((it, i) => {
      const frac = (it.value || 0) / sum;
      const a0 = acc * 360 - 90;
      acc += frac;
      const a1 = acc * 360 - 90;
      const large = frac > 0.5 ? 1 : 0;
      const p = [
        `M 50 50 L ${50 + 40 * Math.cos(a0 * Math.PI / 180)} ${50 + 40 * Math.sin(a0 * Math.PI / 180)}`,
        `A 40 40 0 ${large} 1 ${50 + 40 * Math.cos(a1 * Math.PI / 180)} ${50 + 40 * Math.sin(a1 * Math.PI / 180)}`,
        'Z',
      ].join(' ');
      return `<path d="${p}" fill="${colorAt(i)}" stroke="${(window.TQFlat && TQFlat.tokens ? TQFlat.tokens().surface : '#FFFFFF')}" stroke-width="1.2"/>`;
    }).join('');
    return `<svg viewBox="0 0 100 100" class="chart-donut">
      ${segs}
      <circle cx="50" cy="50" r="26" fill="${(window.TQFlat && TQFlat.tokens ? TQFlat.tokens().surface : '#FFFFFF')}"/>
      <text x="50" y="47" text-anchor="middle" class="donut-c1">${items.length}</text>
      <text x="50" y="60" text-anchor="middle" class="donut-c2">只持仓</text>
    </svg>`;
  }

  /** 横向柱状图（行业分布 / 盈亏） */
  function barChart(items, opts) {
    opts = opts || {};
    if (!items || !items.length) return '<div class="chart-empty">暂无数据</div>';
    const maxAbs = Math.max(...items.map(x => Math.abs(x.value || 0)), 1);
    const labelW = opts.labelWidth || 74;
    return `<div class="chart-bars">` + items.map((it, i) => {
      const v = it.value || 0;
      const w = Math.abs(v) / maxAbs * 100;
      const pos = v >= 0;
      const cls = pos ? 'up' : 'down';
      return `<div class="bar-row">
        <div class="bar-label" style="width:${labelW}px" title="${esc(it.label || '')}">${esc(it.label || '')}</div>
        <div class="bar-track">
          <div class="bar-fill ${cls}" style="width:${w.toFixed(1)}%"></div>
        </div>
        <div class="bar-val ${cls}">${opts.fmt ? opts.fmt(it) : (v > 0 ? '+' : '') + v}</div>
      </div>`;
    }).join('') + `</div>`;
  }

  // ==================== 主渲染 ====================
  /**
   * 渲染统一持仓面板
   * @param {string} acc  'real' | 'virtual'
   */
  async function renderPanel(acc) {
    const root = document.getElementById('posPanel');
    if (!root) return;
    const at = acc || _state.active;
    _state.active = at;

    if (!root.dataset.loaded) {
      root.innerHTML = '<div class="empty sm"><span class="spin dark"></span><br>加载持仓分析…</div>';
    }

    let data = _state[at];
    if (!data) {
      try {
        const j = await api(`/api/v1/screener/analytics?account_type=${at}`);
        if (j.code !== 0) {
          root.innerHTML = `<div class="empty sm">${esc(j.message || '加载失败')}</div>`;
          return;
        }
        data = j.data;
        _state[at] = data;
      } catch (e) {
        root.innerHTML = '<div class="empty sm">加载失败</div>';
        return;
      }
    }

    if (data.empty) {
      root.innerHTML = `<div class="empty sm"><div class="empty-ico"><span class="tq-ico" data-ico="chart"></span></div>
        暂无${at === 'real' ? '实仓' : '虚拟仓'}持仓<br>
        <span class="sub">${at === 'real' ? '到上方「录入已持仓」添加' : '在「模拟操盘」下单后这里会显示分析'}</span></div>`;
      return;
    }

    const r = data.risk || {};
    const adv = data.advice || {};

    // ---- 风险指标条 ----
    const maxSingle = r.max_single || {};
    const topSec = r.top_sector || {};
    const riskItems = [
      { l: '总仓位', v: money(r.total_exposure), s: `${r.stock_count} 只 · ${r.sector_count} 个行业`, c: '' },
      { l: '累计盈亏', v: (r.total_pnl > 0 ? '+' : '') + money(r.total_pnl), s: `${r.total_pnl_pct > 0 ? '+' : ''}${r.total_pnl_pct}%`, c: r.total_pnl >= 0 ? 'up' : 'down' },
      { l: '当日盈亏', v: (r.today_pnl > 0 ? '+' : '') + money(r.today_pnl), s: '今日', c: r.today_pnl >= 0 ? 'up' : 'down' },
      {
        l: '最大单股', v: `${maxSingle.stock_name || '—'} ${maxSingle.ratio || 0}%`,
        s: `上限 ${r.max_single_limit}%`, c: r.single_over_limit ? 'down' : '',
      },
      {
        l: '最大行业', v: `${topSec.sector || '—'} ${topSec.ratio || 0}%`,
        s: `上限 ${r.sector_limit}% · ${topSec.stock_count || 0} 只`, c: r.sector_over_limit ? 'down' : '',
      },
    ];

    // ---- 饼图图例 ----
    const legend = (data.allocation.items || []).slice(0, 8).map((it, i) => `
      <div class="legend-row">
        <span class="legend-dot" style="background:${colorAt(i)}"></span>
        <span class="legend-name">${esc(it.stock_name)}</span>
        <span class="legend-val">${it.ratio}%</span>
      </div>`).join('');

    // ---- 行业柱图 ----
    const sectorItems = (data.sectors.items || []).slice(0, 8).map(s => ({
      label: s.sector, value: s.ratio, raw: s,
    }));

    // ---- 当日盈亏柱图 ----
    const todayItems = (data.today_pnl.items || [])
      .slice().sort((a, b) => (b.value || 0) - (a.value || 0))
      .map(x => ({ label: x.stock_name, value: x.value, raw: x }));

    // ---- 累计盈亏柱图 ----
    const totalItems = (data.total_pnl.items || [])
      .slice().sort((a, b) => Math.abs(b.value || 0) - Math.abs(a.value || 0))
      .map(x => ({ label: x.stock_name, value: x.value, raw: x }));

    // ---- 趋势与技术面列表 ----
    // ★ v3.6.9 新增图表数据
    const _pos = data.positions || [];
    const _allocTotal = (data.allocation || {}).total || 1;
    // 瀑布图：按累计盈亏贡献排序
    const waterfallItems = _pos
      .map(p => ({ label: p.stock_name || p.stock_code, value: num(p.unrealized_pnl) }))
      .sort((a, b) => Math.abs(b.value) - Math.abs(a.value))
      .slice(0, 8);
    // 散点图：市值(万) × 盈亏率(%)，半径按仓位占比
    const scatterItems = _pos.map((p, i) => ({
      label: p.stock_name || p.stock_code,
      short: (p.stock_name || p.stock_code).slice(0, 4),
      x: num(p.market_value) / 10000,
      y: num(p.unrealized_pnl_pct),
      r: 2.5 + (num(p.market_value) / (_allocTotal || 1)) * 26,
      color: num(p.unrealized_pnl) >= 0 ? '#C8102E' : '#0A8F5B',
    }));
    // 风险仪表：最大行业占比
    const topSectorRatio = ((data.sectors || {}).top || {}).ratio || 0;
    // 当日涨跌分布
    const vbarItems = _pos.map(p => ({
      label: p.stock_name || p.stock_code,
      short: (p.stock_name || p.stock_code).slice(0, 3),
      value: num(p.today_pnl_pct),
      display: (num(p.today_pnl_pct) > 0 ? '+' : '') + num(p.today_pnl_pct).toFixed(1),
    })).sort((a, b) => b.value - a.value);

    const trendRows = (data.positions || []).map(p => {
      const a = adv[p.stock_code] || {};
      const score = a.score;
      return `<tr>
        <td class="code">${esc(p.stock_name)}<div class="sub2">${esc(p.stock_code)}</div></td>
        <td class="num" style="font-weight:700;color:${scoreColor(score)}">${score != null ? score.toFixed(1) : '—'}<div class="sub2">${esc(a.grade || '')}</div></td>
        <td class="sub">${esc(a.action || '—')}<div class="sub2">${a.best ? `最强 ${esc(a.best)}` : ''}${a.worst ? ` · 最弱 ${esc(a.worst)}` : ''}</div></td>
        <td class="num">${fmt(a.support)}<div class="sub2">支撑</div></td>
        <td class="num">${fmt(a.resistance)}<div class="sub2">压力</div></td>
        <td class="num">${fmt(a.stop_loss)}<div class="sub2">止损</div></td>
      </tr>`;
    }).join('');

    root.innerHTML = `
      <div class="panel-risk">
        ${riskItems.map(x => `
          <div class="risk-cell">
            <div class="risk-l">${x.l}</div>
            <div class="risk-v ${x.c}">${x.v}</div>
            <div class="risk-s">${x.s}</div>
          </div>`).join('')}
      </div>

      <div class="panel-charts">
        <div class="chart-card">
          <div class="chart-t"><span class="tq-ico" data-ico="piecircle"></span> 仓位分布</div>
          <div class="chart-body pie-body">
            ${donutPie(data.allocation.items)}
            <div class="legend">${legend}</div>
          </div>
        </div>
        <div class="chart-card">
          <div class="chart-t"><span class="tq-ico" data-ico="package"></span> 行业分布（占比 %）</div>
          <div class="chart-body">
            ${barChart(sectorItems, { labelWidth: 78, fmt: it => `${it.value}%` })}
            ${r.sector_over_limit ? '<div class="chart-warn"><span class="tq-ico" data-ico="warning"></span> 单一行业超过 40% 上限</div>' : ''}
          </div>
        </div>
        <div class="chart-card">
          <div class="chart-t"><span class="tq-ico" data-ico="calendar"></span> 当日盈亏</div>
          <div class="chart-body">
            ${barChart(todayItems, { labelWidth: 78, fmt: it => money(it.value) })}
          </div>
        </div>
        <div class="chart-card">
          <div class="chart-t"><span class="tq-ico" data-ico="chart"></span> 累计盈亏</div>
          <div class="chart-body">
            ${barChart(totalItems, { labelWidth: 78, fmt: it => money(it.value) })}
          </div>
        </div>
      </div>

      <div class="panel-charts">
        <div class="chart-card">
          <div class="chart-t"><span class="tq-ico" data-ico="scale"></span> 盈亏贡献拆解（瀑布图）</div>
          <div class="chart-body ec-body"><div id="ecWaterfall" class="ec-chart"></div></div>
          <div class="chart-note">红=贡献盈利 · 绿=拖累 · 蓝线=累计 · hover 看明细</div>
        </div>
        <div class="chart-card">
          <div class="chart-t"><span class="tq-ico" data-ico="target"></span> 仓位 × 盈亏率分布</div>
          <div class="chart-body ec-body"><div id="ecScatter" class="ec-chart"></div></div>
          <div class="chart-note">横轴=持仓市值 · 纵轴=累计盈亏率 · 圆越大=仓位越重</div>
        </div>
        <div class="chart-card">
          <div class="chart-t"><span class="tq-ico" data-ico="warning"></span> 风险仪表</div>
          <div class="chart-body ec-body"><div id="ecGauge" class="ec-chart"></div></div>
          <div class="chart-note">左=最大单股占比 · 右=最大行业占比 · 超限变红</div>
        </div>
        <div class="chart-card">
          <div class="chart-t"><span class="tq-ico" data-ico="chart"></span> 当日涨跌分布</div>
          <div class="chart-body ec-body"><div id="ecVBars" class="ec-chart"></div></div>
          <div class="chart-note">红=上涨 · 绿=下跌 · 当日收益率(%)</div>
        </div>
      </div>

      <div class="panel-trend">
        <div class="chart-t"><span class="tq-ico" data-ico="ruler"></span> 趋势与技术面（每只持仓的支撑/压力/止损）</div>
        <div class="scroll"><table>
          <thead><tr><th>标的</th><th class="num">技术分</th><th>操作建议</th>
            <th class="num">支撑位</th><th class="num">压力位</th><th class="num">止损位</th></tr></thead>
          <tbody>${trendRows || '<tr><td colspan="6"><div class="empty sm">暂无数据</div></td></tr>'}</tbody>
        </table></div>
      </div>`;

    root.dataset.loaded = '1';

    // ★ v3.6.9 用 ECharts 渲染新图表（DOM 插入后才能 init）
    drawEcCharts();
  }

  /**
   * ★ v3.6.9 ECharts 图表绘制
   *   坑：面板在 acc-virtual / acc-real 容器里，初始 display:none
   *       → 此时 ECharts init 拿到容器尺寸 0 → **不会生成 canvas**
   *   → 所以除了渲染时画一次，切换账户（容器变可见）后还要**再画一次**
   */
  function drawEcCharts() {
    if (!window.TQCharts) return;
    const TC = window.TQCharts;
    const acc = _state.active;
    const data = _state[acc];
    if (!data) return;
    try {
      const _pos = data.positions || [];
      const _allocTotal = (data.allocation || {}).total || 1;
      const waterfallItems = _pos
        .map(p => ({ label: p.stock_name || p.stock_code, value: num(p.unrealized_pnl) }))
        .sort((a, b) => Math.abs(b.value) - Math.abs(a.value))
        .slice(0, 8);
      const scatterItems = _pos.map((p) => ({
        label: p.stock_name || p.stock_code,
        short: (p.stock_name || p.stock_code).slice(0, 4),
        x: num(p.market_value) / 10000,
        y: num(p.unrealized_pnl_pct),
        r: num(p.market_value) / (_allocTotal || 1),
        color: num(p.unrealized_pnl) >= 0 ? '#C8102E' : '#0A8F5B',
      }));
      const topSectorRatio = ((data.sectors || {}).top || {}).ratio || 0;
      const vbarItems = _pos.map(p => ({
        label: p.stock_name || p.stock_code,
        short: (p.stock_name || p.stock_code).slice(0, 3),
        value: num(p.today_pnl_pct),
      })).sort((a, b) => b.value - a.value);
      const risk = data.risk || {};

      // 全部盈亏为 0（新仓成本=现价）→ 图表无意义 → 给明确提示
      const hasPnl = waterfallItems.some(x => Math.abs(num(x.value)) > 0.01);
      TC.draw('ecWaterfall', hasPnl
        ? TC.waterfallOption(waterfallItems, { limit: 8 })
        : null);
      if (!hasPnl) {
        const el = document.getElementById('ecWaterfall');
        if (el) el.innerHTML = '<div class="chart-empty" style="min-height:150px">暂无累计盈亏<br><span class="sub">新仓成本=现价，累计盈亏为 0</span></div>';
      }
      TC.draw('ecScatter', TC.scatterOption(scatterItems, { xTitle: '市值(万)', yTitle: '盈亏率%' }));
      // ★ risk.max_single 是对象 {stock_code, stock_name, ratio} → 取 .ratio
      const maxSingleRatio = num((risk.max_single || {}).ratio);
      // ★ 风险仪表用**纯 SVG**（ECharts gauge 的 progress 画不出来）
      const gaugeEl = document.getElementById('ecGauge');
      if (gaugeEl) {
        gaugeEl.innerHTML = TC.gaugeGroup(
          maxSingleRatio, risk.max_single_limit || 20,
          topSectorRatio, risk.sector_limit || 40,
          `<div><b>单股上限</b> ${risk.max_single_limit || 20}%</div>` +
          `<div><b>行业上限</b> ${risk.sector_limit || 40}%</div>` +
          `<div><b>持仓数</b> ${risk.stock_count || 0} 只 / ${risk.sector_count || 0} 行业</div>`
        );
      }
      TC.draw('ecVBars', TC.vbarsOption(vbarItems, { limit: 12 }));
    } catch (e) {
      console.warn('[posPanel] ECharts 渲染失败', e);
    }
  }

  function scoreColor(s) {
    if (s == null) return 'var(--ink3)';
    if (s >= 62) return 'var(--red)';
    if (s >= 45) return 'var(--amber)';
    return 'var(--green)';
  }

  /** ★ v3.6.9 切账户后重画图表（容器从隐藏变可见 → 需要 resize） */
  function redrawCharts() {
    setTimeout(() => { if (window.TQCharts) window.TQCharts.resizeAll(); drawEcCharts(); }, 80);
  }

  /** 刷新当前账户的面板 */
  async function refreshPanel(acc) {
    const at = acc || _state.active;
    _state[at] = null;
    const root = document.getElementById('posPanel');
    if (root) { delete root.dataset.loaded; }
    await renderPanel(at);
  }

  window.renderPosPanel = renderPanel;
  window.redrawPosCharts = redrawCharts;
  window.refreshPosPanel = refreshPanel;

  // ★ ★ ★ 2026-12-09：★ ★ ★ 全局刷新（★ 交易台 / 虚拟仓 / 驾驶舱）★★ ★ ★
  // ★ ★ ★ 用户诉求：「交易台和虚拟仓最上面的仓位、盈亏之类分析的
  // ★ ★ ★ ★ ★ 不是跟着情况实时刷新的，★ ★ ★ ★ ★ 要保证全页面一致」★★★ ★ ★ ★ ★ ★
  // ★ ★ ★ ⇒ ★ ★ ★ ★ ★ 实仓与虚仓**都要刷**，★ ★ ★ ★ ★ 不只是当前激活的那个 ★ ★ ★ ★ ★
  window.refreshAllPosPanels = async function () {
    try {
      await Promise.allSettled([
        refreshPanel('real'),
        refreshPanel('virtual'),
      ]);
    } catch (e) { /* ignore */ }
  };

  // ★ 主题切换（浅/暗）→ 重画持仓面板
  //   风险仪表是**内联 SVG**（颜色是解析后的 hex，不是 CSS 变量）→ 必须重新生成
  document.addEventListener('themechange', () => {
    setTimeout(() => {
      try {
        const root = document.getElementById('posPanel');
        if (!root || !root.offsetWidth) return;   // 面板不在当前页 → 不用画
        drawEcCharts();
      } catch (e) { }
    }, 90);
  });
})();
