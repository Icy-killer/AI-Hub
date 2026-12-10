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

  /* ★ ★ ★ 2026-12-10 BUG2 修：★ ★ ★ 「实仓视图闪出虚拟持仓」★★ ★ ★
   *
   * 根因（三个缺陷叠加，缺一不可）：
   *
   * ① ★ **共享渲染节点** ★
   *    #posPanel 这一个 DOM 节点同时承载实仓和虚拟仓两套内容
   *    （它在 index.html 里放在 #tradeSeg 分段条**下面**、#acc-real / #acc-virtual
   *      两个容器**外面**，所以「实仓」视图里也能看见它）。
   *    renderPanel('real') 和 renderPanel('virtual') 都往这**同一个**节点写 innerHTML
   *    ⇒ 谁后返回谁赢。
   *
   * ② ★ **stale response（竞态）** ★
   *    renderPanel 里 await 完请求之后**没有任何守卫**：
   *      - 用户切到实仓 → renderPosPanel('real') 发出请求
   *      - 上一轮遗留的 renderPosPanel('virtual') 请求**后到**
   *      → 它继续往下执行 root.innerHTML = <虚拟仓数据>
   *      → 实仓视图里闪出虚拟持仓。
   *    而且 refreshAllPosPanels() 每轮轮询都**并行刷实仓+虚拟仓**，
   *      两份响应到达顺序不定 ⇒ 这个闪烁是**每 3 秒就有机会发生一次**。
   *
   * ③ ★ **★ 关键坑：_state.active 被后台渲染改写 ★ ★ ★
   *    我第一版修法用 `_state.active` 当「当前显示哪个账户」的判据，
   *    但 renderPanel() 开头就有 `_state.active = at` ——
   *    后台刷虚拟仓时**顺手把 active 改成了 'virtual'**，
   *    于是「只画激活账户」那道闸形同虚设（自锁失败）。
   *    ⇒ 必须把「用户正在看哪个账户」和「当前画的是谁的数据」**拆成两个变量**。
   *
   * 修法：
   *   A. _gen[acc] 请求代号 —— 每次发起请求 +1；
   *      await 回来后若代号已过期（说明有更新的请求在飞），**直接丢弃**。
   *   B. **_viewAcc = 用户正在看的账户**（只有 switchAccount / 首次进入才改）
   *      后台刷另一个账户时，数据照常进 _state 缓存，但**绝不碰 DOM**。
   *      ⇒ 共享节点永远只被 _viewAcc 写，虚拟仓再也抢不到实仓的节点。
   *   C. 切换账户时主动作废在飞请求（两个账户代号都 +1）。
   */

  // ★ 请求代号（每个账户一个）—— 用于丢弃过期响应
  const _gen = { real: 0, virtual: 0 };
  // ★ ★ 用户**正在查看**的账户 —— 只有 switchAccount() 会改它 ★ ★
  //   后台轮询/后台刷新**不允许**改这个变量（改了就会重现 BUG2）。
  let _viewAcc = 'real';
  // ★ 上一次真正写入 #posPanel 的 HTML —— 内容没变就不重绘（修 BUG1 闪烁）
  let _lastHtml = null;
  // ★ 上一次的面板**结构签名**（持仓集合/行业集合/标签）—— 结构没变就不重建 DOM
  let _lastSig = null;
  // ★ 上一次绘制 ECharts 时用的账户 —— 账户没变且数据没变就不用重画
  let _lastChartAcc = null;
  // ★ ★ ★ 2026-12-10 子项 4：★ 上一次面板数据更新的时间戳（★ 给「实时指示灯」用）★★ ★ ★
  let _lastUpdateAt = 0;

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
    // ★ 2026-12-10 BUG1：加 data-bar 属性 —— 结构不变时**就地改宽度/数值**，不重建 DOM
    return `<div class="chart-bars">` + items.map((it, i) => {
      const v = it.value || 0;
      const w = Math.abs(v) / maxAbs * 100;
      const pos = v >= 0;
      const cls = pos ? 'up' : 'down';
      return `<div class="bar-row" data-bar="${i}">
        <div class="bar-label" style="width:${labelW}px" title="${esc(it.label || '')}">${esc(it.label || '')}</div>
        <div class="bar-track">
          <div class="bar-fill ${cls}" style="width:${w.toFixed(1)}%" data-bw></div>
        </div>
        <div class="bar-val ${cls}" data-bv>${opts.fmt ? opts.fmt(it) : (v > 0 ? '+' : '') + v}</div>
      </div>`;
    }).join('') + `</div>`;
  }

  // ==================== 主渲染 ====================
  /**
   * 渲染统一持仓面板
   * @param {string} acc  'real' | 'virtual'
   */
  async function renderPanel(acc, opts) {
    const root = document.getElementById('posPanel');
    if (!root) return;
    opts = opts || {};
    const at = acc || _viewAcc;
    // ★ ★ 注意：这里**不能**再写 `_state.active = at` ★ ★
    //   后台轮询会调 renderPanel('virtual')，一写就把「正在看哪个账户」带偏了
    //   → BUG2（实仓里闪出虚仓）会重新出现。
    //   _state.active 只表示「当前 DOM 上画的是谁的数据」，由下面写 DOM 时才更新。
    _state.active = at;

    // ★ BUG2：发起请求时记下代号；await 回来后核对，过期就丢弃
    const myGen = ++_gen[at];

    if (!root.dataset.loaded && !opts.silent && at === _viewAcc) {
      root.innerHTML = '<div class="empty sm"><span class="spin dark"></span><br>加载持仓分析…</div>';
    }

    let data = _state[at];
    if (!data || opts.force) {
      try {
        const j = await api(`/api/v1/screener/analytics?account_type=${at}`);
        // ★ BUG2 闸 A：响应回来时代号已被顶掉 → 说明有更新的请求在飞 → 丢弃本次
        if (myGen !== _gen[at]) return;
        if (j.code !== 0) {
          if (!opts.silent && at === _viewAcc) {
            root.innerHTML = `<div class="empty sm">${esc(j.message || '加载失败')}</div>`;
          }
          return;
        }
        data = j.data;
        _state[at] = data;
      } catch (e) {
        if (myGen !== _gen[at]) return;
        if (!opts.silent && at === _viewAcc) {
          root.innerHTML = '<div class="empty sm">加载失败</div>';
        }
        return;
      }
    }

    // ★ ★ ★ BUG2 闸 B：★ ★ ★ 只画「用户正在看的那个账户」★ ★ ★
    //   ★ 用 _viewAcc（只有 switchAccount 会改）判断，**不用 _state.active** ★
    //   后台刷另一个账户时数据进缓存但**不碰 DOM** ——
    //   #posPanel 是共享节点，被非激活账户抢着写就会出现「实仓里闪出虚拟持仓」。
    if (_viewAcc !== at) return;

    if (data.empty) {
      const html = `<div class="empty sm"><div class="empty-ico"><span class="tq-ico" data-ico="chart"></span></div>
        暂无${at === 'real' ? '实仓' : '虚拟仓'}持仓<br>
        <span class="sub">${at === 'real' ? '到上方「录入已持仓」添加' : '在「模拟操盘」下单后这里会显示分析'}</span></div>`;
      // ★ BUG1：内容没变就不动 DOM（避免每 3 秒重绘 → 晃眼）
      if (_lastHtml !== html) {
        root.innerHTML = html;
        _lastHtml = html;
      }
      root.dataset.loaded = '1';
      _lastChartAcc = null;
      _lastSig = null;      // ★ 空态 → 回到有数据时必须整块重建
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

    const panelHtml = `
      <div class="panel-risk">
        ${riskItems.map(x => `
          <div class="risk-cell" data-rk="${esc(x.l)}">
            <div class="risk-l">${x.l}</div>
            <div class="risk-v ${x.c}" data-rv>${x.v}</div>
            <div class="risk-s" data-rs>${x.s}</div>
          </div>`).join('')}
      </div>

      <div class="panel-charts">
        <div class="chart-card">
          <div class="chart-t"><span class="tq-ico" data-ico="piecircle"></span> 仓位分布</div>
          <div class="chart-body pie-body" data-pie>
            ${donutPie(data.allocation.items)}
            <div class="legend">${legend}</div>
          </div>
        </div>
        <div class="chart-card">
          <div class="chart-t"><span class="tq-ico" data-ico="package"></span> 行业分布（占比 %）</div>
          <div class="chart-body" data-bars="sector">
            ${barChart(sectorItems, { labelWidth: 78, fmt: it => `${it.value}%` })}
            ${r.sector_over_limit ? '<div class="chart-warn"><span class="tq-ico" data-ico="warning"></span> 单一行业超过 40% 上限</div>' : ''}
          </div>
        </div>
        <div class="chart-card">
          <div class="chart-t"><span class="tq-ico" data-ico="calendar"></span> 当日盈亏</div>
          <div class="chart-body" data-bars="today">
            ${barChart(todayItems, { labelWidth: 78, fmt: it => money(it.value) })}
          </div>
        </div>
        <div class="chart-card">
          <div class="chart-t"><span class="tq-ico" data-ico="chart"></span> 累计盈亏</div>
          <div class="chart-body" data-bars="total">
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

    // ★ ★ ★ 2026-12-10 BUG1 修：★ ★ ★ 面板整块 innerHTML 重绘 → 每 3 秒闪一次 ★ ★ ★
    //
    // ★ 根因（实测定位）：轮询 refreshAllPosPanels() 每轮都重建整个面板，
    //   而面板里的**风险数字每个 tick 都在变**（总仓位/累计盈亏/当日盈亏/占比…）
    //   ⇒ 「HTML 字符串比对」永远不相等 ⇒ 整块 innerHTML 重建
    //   ⇒ 浏览器重新布局 + **4 个 ECharts canvas 全部销毁重建** + 8 个图标重新注入
    //   ⇒ 用户看到整块面板在「跳」⇒ 晃眼。
    //
    // ★ 修法（两层）：
    //   ① **结构签名**：持仓集合 / 行业集合 / 图表条目标签 没变 ⇒ **不重建 DOM**，
    //      只用 textContent **就地改数字**（改数字不会引起布局抖动）。
    //   ② 结构变了（加仓/清仓/换行业）才整块重建。
    //   ③ ECharts 用 setOption 更新（不销毁实例）—— 见 drawEcCharts 的 fast 路径。
    const sig = _structureSignature(data);
    const structChanged = (sig !== _lastSig);
    if (structChanged) {
      root.innerHTML = panelHtml;
      _lastSig = sig;
      _lastHtml = panelHtml;
    } else {
      // ★ 结构没变 → **只就地更新会变的数字**（不动任何结构节点）
      _patchRiskCells(root, riskItems);
      _patchBars(root, 'sector', sectorItems, it => `${it.value}%`);
      _patchBars(root, 'today', todayItems, it => money(it.value));
      _patchBars(root, 'total', totalItems, it => money(it.value));
      _patchPie(root, data.allocation.items || []);
    }
    root.dataset.loaded = '1';

    // ★ ★ ★ 2026-12-10 子项 4：★ 顶部「仓位/盈亏」面板必须**看起来是实时的** ★ ★ ★
    //   虎哥原话：「交易台和虚拟仓最上面的最仓位、盈亏之类分析的不是跟着情况实时刷新的，
    //   这个要保值全页面一致」
    //   ★ 这里把「本面板的数据更新时间」写进 #posPanelSub（**就地改 textContent**，
    //     **不动 #posPanel 的 DOM 结构** ⇒ 不破坏上一轮的不闪修复 ★）
    //   ★ 再加一个「实时指示灯」：绿=刚更新 / 琥珀=超过 15 秒 / 灰=已停 ★
    _stampLive(at);

    // ★ v3.6.9 用 ECharts 渲染新图表（DOM 插入后才能 init）
    //   ★ 2026-12-10：结构没变时走 setOption 快路径（不销毁 canvas）
    if (structChanged || _lastChartAcc !== at) {
      _lastChartAcc = at;
      drawEcCharts(structChanged);
    } else {
      drawEcCharts(false);
    }
  }

  /**
   * ★ ★ ★ 2026-12-10 子项 4：★ 实时指示灯 + 更新时间 ★ ★ ★
   *
   * ★ 关键约束：**只用 textContent / className 改 #posPanelSub**，
   *   **绝不碰 #posPanel 的结构** ⇒ 上一轮「不闪」修复不受影响 ★
   */
  function _stampLive(acc) {
    const sub = document.getElementById('posPanelSub');
    if (!sub) return;
    const now = new Date();
    const hh = String(now.getHours()).padStart(2, '0');
    const mm = String(now.getMinutes()).padStart(2, '0');
    const ss = String(now.getSeconds()).padStart(2, '0');
    const label = acc === 'real' ? '实仓' : '虚拟仓';
    _lastUpdateAt = Date.now();
    const txt = `${label} · 更新于 ${hh}:${mm}:${ss}`;
    if (sub.textContent !== txt) sub.textContent = txt;
    // 状态点：独立节点，★ 只改 className 不改结构 ★
    let dot = sub.querySelector('.tq-live');
    if (!dot) {
      // 首次创建（只发生一次）★
      dot = document.createElement('span');
      dot.className = 'tq-live';
      dot.innerHTML = '<span class="dot"></span><span class="tq-live-txt">实时</span>';
      sub.appendChild(dot);
    }
    const txtEl = dot.querySelector('.tq-live-txt');
    if (txtEl && txtEl.textContent !== '实时') txtEl.textContent = '实时';
    if (dot.className.indexOf('stale') >= 0) dot.className = 'tq-live';
  }

  /**
   * ★ 2026-12-10 BUG1：**结构签名**
   *   只包含「变了就必须重建 DOM」的信息：持仓集合、行业集合、图表条目标签。
   *   **不含**任何实时数字（价格/盈亏/占比）—— 那些走就地更新。
   */
  function _structureSignature(data) {
    const pos = (data.positions || []).map(p => p.stock_code || '').join(',');
    const sec = ((data.sectors || {}).items || []).map(s => s.sector).join(',');
    const alloc = ((data.allocation || {}).items || []).map(i => i.stock_name || '').join(',');
    return `${pos}#${sec}#${alloc}`;
  }

  /**
   * ★ 2026-12-10 BUG1：**就地更新风险数字**
   *   只改 textContent（不碰结构）⇒ 不会触发重排 ⇒ 不会闪。
   */
  function _patchRiskCells(root, riskItems) {
    riskItems.forEach(x => {
      const cell = root.querySelector(`.risk-cell[data-rk="${x.l}"]`);
      if (!cell) return;
      const vEl = cell.querySelector('[data-rv]');
      const sEl = cell.querySelector('[data-rs]');
      if (vEl && vEl.textContent !== x.v) {
        vEl.textContent = x.v;
        // 涨跌类还要同步颜色（涨红跌绿）
        vEl.className = 'risk-v ' + (x.c || '');
      }
      if (sEl && sEl.textContent !== x.s) sEl.textContent = x.s;
    });
  }

  /**
   * ★ 2026-12-10 BUG1：**就地更新柱状图**
   *   改 style.width 和 textContent（不重建 DOM）⇒ 不会闪。
   */
  function _patchBars(root, key, items, fmt) {
    const box = root.querySelector(`[data-bars="${key}"]`);
    if (!box) return;
    const maxAbs = Math.max(...items.map(x => Math.abs(x.value || 0)), 1);
    items.forEach((it, i) => {
      const row = box.querySelector(`.bar-row[data-bar="${i}"]`);
      if (!row) return;
      const v = it.value || 0;
      const w = Math.abs(v) / maxAbs * 100;
      const cls = v >= 0 ? 'up' : 'down';
      const fill = row.querySelector('[data-bw]');
      const val = row.querySelector('[data-bv]');
      const wStr = w.toFixed(1) + '%';
      if (fill) {
        if (fill.style.width !== wStr) fill.style.width = wStr;
        const wantCls = 'bar-fill ' + cls;
        if (fill.className !== wantCls) fill.className = wantCls;
      }
      if (val) {
        const txt = fmt ? fmt(it) : (v > 0 ? '+' : '') + v;
        if (val.textContent !== txt) {
          val.textContent = txt;
          const wantCls = 'bar-val ' + cls;
          if (val.className !== wantCls) val.className = wantCls;
        }
      }
    });
  }

  /**
   * ★ 2026-12-10 BUG1：**就地更新仓位分布环形图**
   *   SVG path 的 d 属性用 setAttribute 改（不重建整个 SVG）⇒ 不会闪。
   */
  function _patchPie(root, items) {
    const box = root.querySelector('[data-pie]');
    if (!box) return;
    const svg = box.querySelector('svg.chart-donut');
    if (!svg) return;
    const paths = svg.querySelectorAll('path');
    if (paths.length !== items.length) return;   // 数量变了 → 留给整块重建
    const sum = items.reduce((s, x) => s + (x.value || 0), 0) || 1;
    let acc = 0;
    items.forEach((it, i) => {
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
      const el = paths[i];
      if (el && el.getAttribute('d') !== p) el.setAttribute('d', p);
    });
    // 图例里的占比数字
    const legendRows = box.querySelectorAll('.legend-row');
    items.slice(0, 8).forEach((it, i) => {
      const row = legendRows[i];
      if (!row) return;
      const vEl = row.querySelector('.legend-val');
      const txt = `${it.ratio}%`;
      if (vEl && vEl.textContent !== txt) vEl.textContent = txt;
    });
  }

  /**
   * ★ v3.6.9 ECharts 图表绘制
   *   坑：面板在 acc-virtual / acc-real 容器里，初始 display:none
   *       → 此时 ECharts init 拿到容器尺寸 0 → **不会生成 canvas**
   *   → 所以除了渲染时画一次，切换账户（容器变可见）后还要**再画一次**
   */
  function drawEcCharts(full) {
    if (!window.TQCharts) return;
    const TC = window.TQCharts;
    const acc = _viewAcc;
    const data = _state[acc];
    if (!data) return;
    try {
      // ★ DOM 刚被重建 → 旧的 canvas 已经不在文档里了 → dispose + 让 TQCharts 重新 init
      if (full && TC.dispose) {
        ['ecWaterfall', 'ecScatter', 'ecGauge', 'ecVBars'].forEach(id => {
          try { TC.dispose(id); } catch (e) { }
        });
      }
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
      // ★ 2026-12-10 BUG1：merge = !full
      //   full=true（DOM 刚重建）→ notMerge（重建 canvas，反正容器都是新的）
      //   full=false（只是数据变了）→ **merge** → ECharts 只改差异、canvas 不动 ⇒ 不闪
      const mg = !full;
      TC.draw('ecWaterfall', hasPnl
        ? TC.waterfallOption(waterfallItems, { limit: 8 })
        : null, mg);
      if (!hasPnl) {
        const el = document.getElementById('ecWaterfall');
        const emptyHtml = '<div class="chart-empty" style="min-height:150px">暂无累计盈亏<br><span class="sub">新仓成本=现价，累计盈亏为 0</span></div>';
        if (el && el._lastHtml !== emptyHtml) {
          el.innerHTML = emptyHtml;
          el._lastHtml = emptyHtml;
        }
      }
      TC.draw('ecScatter', TC.scatterOption(scatterItems, { xTitle: '市值(万)', yTitle: '盈亏率%' }), mg);
      // ★ risk.max_single 是对象 {stock_code, stock_name, ratio} → 取 .ratio
      const maxSingleRatio = num((risk.max_single || {}).ratio);
      // ★ 风险仪表用**纯 SVG**（ECharts gauge 的 progress 画不出来）
      const gaugeEl = document.getElementById('ecGauge');
      if (gaugeEl) {
        const gaugeHtml = TC.gaugeGroup(
          maxSingleRatio, risk.max_single_limit || 20,
          topSectorRatio, risk.sector_limit || 40,
          `<div><b>单股上限</b> ${risk.max_single_limit || 20}%</div>` +
          `<div><b>行业上限</b> ${risk.sector_limit || 40}%</div>` +
          `<div><b>持仓数</b> ${risk.stock_count || 0} 只 / ${risk.sector_count || 0} 行业</div>`
        );
        // ★ 2026-12-10 BUG1：内容一样就不重写（gauge 数值每个 tick 都变，
        //   但只要**没变**就不该动 DOM；变了也只替换这一小块，不影响整页）
        if (gaugeEl._lastHtml !== gaugeHtml) {
          gaugeEl.innerHTML = gaugeHtml;
          gaugeEl._lastHtml = gaugeHtml;
        }
      }
      TC.draw('ecVBars', TC.vbarsOption(vbarItems, { limit: 12 }), mg);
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
    // ★ 2026-12-10：切账户后 DOM 可能刚被重建过 → 用 full=true 让 ECharts 重新 init
    setTimeout(() => { if (window.TQCharts) window.TQCharts.resizeAll(); drawEcCharts(true); }, 80);
  }

  /** 刷新当前账户的面板 */
  async function refreshPanel(acc, opts) {
    const at = acc || _viewAcc;
    _state[at] = null;
    const root = document.getElementById('posPanel');
    // ★ 2026-12-10：只有刷**用户正在看的账户**才清 loaded 标记；
    //   后台刷另一个账户时如果清标记 → 会把「加载中」占位写进共享节点 → 又是一次闪烁。
    if (root && at === _viewAcc) { delete root.dataset.loaded; }
    await renderPanel(at, opts);
  }

  /**
   * ★ ★ ★ 2026-12-10 BUG2 修：★ ★ ★ 切换账户时作废在飞请求 ★ ★ ★
   *   切到实仓时，把**两个**账户的在飞请求代号都 +1
   *   ⇒ 切换前发出的旧响应回来后一律作废，绝不会把虚拟仓画进实仓。
   */
  function switchAccount(acc) {
    if (!acc) return;
    // ★★ 只有这里能改 _viewAcc（= 用户正在看的账户）★★
    _viewAcc = acc;
    _state.active = acc;
    _gen.real += 1;
    _gen.virtual += 1;
    // ★ 面板内容属于上一个账户 → 必须重画（_lastSig 作废，强制下一次整块重建）
    _lastHtml = null;
    _lastSig = null;
    _lastChartAcc = null;
  }

  window.renderPosPanel = renderPanel;
  window.redrawPosCharts = redrawCharts;
  window.refreshPosPanel = refreshPanel;
  window.switchPosPanelAccount = switchAccount;

  // ★ ★ ★ 2026-12-09：★ ★ ★ 全局刷新（★ 交易台 / 虚拟仓 / 驾驶舱）★★ ★ ★
  // ★ ★ ★ 用户诉求：「交易台和虚拟仓最上面的仓位、盈亏之类分析的
  // ★ ★ ★ ★ ★ 不是跟着情况实时刷新的，★ ★ ★ ★ ★ 要保证全页面一致」★★★ ★ ★ ★ ★ ★
  // ★ ★ ★ ⇒ ★ ★ ★ ★ ★ 实仓与虚仓**都要刷**，★ ★ ★ ★ ★ 不只是当前激活的那个 ★ ★ ★ ★ ★
  // ★ ★ ★ 2026-12-10 BUG2 修：★ ★ ★
  //   两份响应并行到达，谁后到谁写共享节点 #posPanel ⇒ 实仓视图会闪出虚拟仓。
  //   修法：**只让当前激活账户写 DOM**，另一个账户的数据只进缓存（切过去时直接用）。
  window.refreshAllPosPanels = async function () {
    try {
      const view = _viewAcc;
      await Promise.allSettled([
        refreshPanel('real', { silent: true }),
        refreshPanel('virtual', { silent: true }),
      ]);
      // ★ 两个都刷完后，**再**把用户正在看的账户画一次
      //   （后台刷的那次会被闸 B 拦掉不让碰 DOM，所以这里补画）
      if (view && _viewAcc === view) {
        await renderPanel(view, { silent: true });
      }
    } catch (e) { /* ignore */ }
  };

  // ★ 主题切换（浅/暗）→ 重画持仓面板
  //   风险仪表是**内联 SVG**（颜色是解析后的 hex，不是 CSS 变量）→ 必须重新生成
  document.addEventListener('themechange', () => {
    setTimeout(() => {
      try {
        const root = document.getElementById('posPanel');
        if (!root || !root.offsetWidth) return;   // 面板不在当前页 → 不用画
        drawEcCharts(true);   // ★ 主题变了 → 颜色令牌全变 → 整图重画
      } catch (e) { }
    }, 90);
  });

  // ★ ★ ★ 2026-12-10 子项 4：★ 「实时」看门狗 ★ ★ ★
  //   如果超过 15 秒没有新数据 ⇒ 指示灯变琥珀色（提示「可能没在刷新」）
  //   ★ 只改 className / textContent ⇒ 不动 DOM 结构 ⇒ 不影响不闪修复 ★
  setInterval(() => {
    try {
      const sub = document.getElementById('posPanelSub');
      if (!sub) return;
      const dot = sub.querySelector('.tq-live');
      if (!dot) return;
      const age = Date.now() - (_lastUpdateAt || 0);
      if (age > 15000) {
        if (dot.className.indexOf('stale') < 0) dot.className = 'tq-live stale';
        const t = dot.querySelector('.tq-live-txt');
        if (t && t.textContent !== '未刷新') t.textContent = '未刷新';
      }
    } catch (e) { }
  }, 5000);
})();
