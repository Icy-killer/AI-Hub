/**
 * 持仓分析图表（v3.6.9）—— 基于 ECharts
 *
 * 虎哥需求：「我需要更多的图表以更加直观」
 *
 * ★ 为什么用 ECharts 而不是自己画 SVG：
 *   项目里已经有 echarts.min.js + tq-common.js 的完整封装
 *   （initChart / resizeCharts / 统一配色 / tooltip 样式）
 *   → 复用它 = 交互更好（hover 看明细）、性能更高、维护成本低
 *
 * 配色：中国市场惯例 **涨红跌绿**（red=涨, green=跌）
 */
(function () {
  const TQ = window.TQ = window.TQ || {};

  // ★ 文字/线条颜色统一走「文字版」令牌（明暗双版），不再硬编码 hex
  //   → 浅色主题下轴文字/图例/标签都清晰可见
  //   ★ 令牌在**每次画图时**重新取 —— 主题切换（浅/暗）后颜色要跟着变，
  //     不能在模块加载时就把颜色定死。
  function tok() {
    return (window.TQFlat && window.TQFlat.tokens)
      ? window.TQFlat.tokens()
      : { text: '#16202A', text2: '#3D4A56', text3: '#55636F', text4: '#5F6B76',
          line: '#E5E6EB', line2: '#EEF0F3', surface: '#FFFFFF' };
  }
  function INK()   { return tok().text; }
  function INK2()  { return tok().text2; }
  function INK3()  { return tok().text3; }
  function INK4()  { return tok().text4; }
  function LINE()  { return tok().line; }
  function SURFACE() { return tok().surface; }

  const UP = '#C8102E';      // 涨 / 盈利
  const DOWN = '#0A8F5B';    // 跌 / 亏损
  const BLUE = '#005BAC';
  const AMBER = '#C88A00';

  const PALETTE = ['#005BAC', '#C8102E', '#0A8F5B', '#C88A00', '#6B4FBB',
    '#0093B0', '#D14C7C', '#5A6B7B', '#8B6F47', '#7C3AED'];

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }

  function num(v, d) {
    const n = Number(v);
    return Number.isFinite(n) ? n : (d || 0);
  }

  function fmt(v, digits) {
    const n = num(v);
    if (!Number.isFinite(n)) return '—';
    const d = digits == null ? 2 : digits;
    return n.toLocaleString('zh-CN', { minimumFractionDigits: d, maximumFractionDigits: d });
  }

  function fmtShort(v) {
    const n = num(v);
    if (!Number.isFinite(n)) return '—';
    const a = Math.abs(n);
    if (a >= 1e8) return (n / 1e8).toFixed(2) + '亿';
    if (a >= 1e4) return (n / 1e4).toFixed(1) + '万';
    return fmt(n, 0);
  }

  function empty(msg, h) {
    return `<div class="chart-empty" style="min-height:${h || 120}px">${esc(msg || '暂无数据')}</div>`;
  }

  /** 通用 tooltip 样式（扁平：无阴影，底色跟主题） */
  function tip() {
    return {
      backgroundColor: SURFACE(),
      borderColor: LINE(),
      borderWidth: 1,
      padding: [7, 10],
      textStyle: { color: INK(), fontSize: 12 },
      extraCssText: 'border-radius:6px',
    };
  }

  /**
   * 网格默认 —— ★ 图表做满整个框线
   *   containLabel:true 让 ECharts 自己给轴文字留位（文字不被裁）
   *   边距压到最小（4~8px），把空间全留给绘图区
   */
  function grid(o) {
    return Object.assign({ left: 4, right: 4, top: 8, bottom: 4, containLabel: true }, o || {});
  }

  function axisLabel() {
    return { fontSize: 10, color: INK3() };
  }

  function catAxis(data, o) {
    return Object.assign({
      type: 'category',
      data,
      axisLabel: Object.assign(axisLabel(), (o && o.axisLabel) || {}),
      axisLine: { lineStyle: { color: LINE() } },
      axisTick: { show: false },
      splitLine: { show: false },
    }, (o && o.extra) || {});
  }

  function valAxis(o) {
    return Object.assign({
      type: 'value',
      axisLabel: Object.assign(axisLabel(), (o && o.axisLabel) || {}),
      splitLine: { lineStyle: { color: '#F0F1F4' } },
      axisLine: { show: false },
      axisTick: { show: false },
    }, (o && o.extra) || {});
  }

  /**
   * 渲染一个图表到容器
   * @param {string} domId 容器 id
   * @param {object} option ECharts option
   */
  // ★ 自己维护实例池 —— 不能用 TQ.initChart
  //   原因：TQ.initChart 每次会 dispose 旧实例，而 dispose() 会**清空容器 DOM**
  //   → 连续 draw 4 个图时，后面的会把前面的容器清掉（实测只有第一个渲染成功）
  const _inst = {};

  /**
   * @param {string} domId
   * @param {object} option
   * @param {boolean} merge  ★ 2026-12-10 BUG1：
   *   false（默认）= setOption(opt, true) → **notMerge** → ECharts 会销毁并重建 canvas
   *        （DOM 里有 childList 变更 ⇒ 用户看到图表在闪）
   *   true = setOption(opt) → **merge** → ECharts 只改差异，canvas 不动（不闪）
   *        适合「结构不变、只是数值变了」的实时刷新。
   */
  function draw(domId, option, merge) {
    const el = document.getElementById(domId);
    if (!el || typeof echarts === 'undefined' || !option) return null;
    try {
      // ★ 扁平 + 满框线 + 文字令牌（trading 自己的一份，见 tq-flat.js）
      const opt = (window.TQFlat && window.TQFlat.flatAndFill)
        ? window.TQFlat.flatAndFill(option)
        : option;
      let c = _inst[domId];
      if (c && (c.isDisposed && c.isDisposed())) {
        c = null;
        _inst[domId] = null;
      }
      if (!c) {
        // 容器被 dispose 清空过 → 重新 init
        if (!el.querySelector('canvas')) {
          el.innerHTML = '';
        }
        // ★ ECharts init 要求容器**宽高都 > 0**，否则静默失败（实例建了但没 canvas）
        //   → 兜底给一个最小尺寸
        if (!el.offsetWidth) el.style.width = '100%';
        if (!el.offsetHeight) el.style.height = '168px';
        c = echarts.init(el);
        _inst[domId] = c;
      }
      // ★ merge 模式：不 notMerge → ECharts 只更新差异 → **canvas 不重建 → 不闪**
      c.setOption(opt, !merge);
      // ★ 登记（主题切换后要重画：文字令牌是运行时解析的）
      if (window.TQFlat && window.TQFlat.register) window.TQFlat.register(c, option);
      // ★★ 容器在隐藏的 view/容器里时 ECharts 不会生成 canvas（尺寸 0）
      //   → 延迟多帧后检查 + resize；还没有 canvas 就**重新 init**
      // ★ 2026-12-10 BUG1：**用 _inst 里的当前实例**，不要用捕获的 c ——
      //   否则并发 draw + dispose 时，旧定时器会 dispose 掉新实例 / 建出多余实例。
      [0, 80, 260, 600].forEach(ms => setTimeout(() => {
        try {
          const e2 = document.getElementById(domId);
          if (!e2) return;
          if (!e2.offsetWidth) e2.style.width = '100%';
          if (!e2.offsetHeight) e2.style.height = '168px';
          const cur = _inst[domId] || c;
          if (!e2.querySelector('canvas')) {
            // 还没有 canvas → 容器之前是隐藏的 → 重新 init
            try { cur.dispose(); } catch (err) { }
            const c2 = echarts.init(e2);
            c2.setOption(opt, true);
            if (window.TQFlat && window.TQFlat.register) window.TQFlat.register(c2, option);
            _inst[domId] = c2;
            return;
          }
          cur.resize();
        } catch (err) { }
      }, ms));
      return c;
    } catch (e) {
      return null;
    }
  }

  /** 页面切换/窗口变化时 resize 所有图表 */
  function resizeAll() {
    Object.values(_inst).forEach(c => { try { c && c.resize(); } catch (e) { } });
  }
  window.addEventListener('resize', resizeAll);

  /**
   * ★ 2026-12-10 BUG1：销毁某个图表实例
   *   场景：承载图表的 DOM 被 innerHTML 整体替换 → 旧实例挂在**已销毁**的 canvas 上
   *        → 必须 dispose 掉，否则 draw() 会复用一个失效实例（画不出图 / 报错）。
   * @param {string} domId
   */
  function dispose(domId) {
    const c = _inst[domId];
    if (!c) return;
    try { c.dispose(); } catch (e) { }
    delete _inst[domId];
  }

  // ==================== 各图表 option 生成器 ====================

  /** 🧭 盈亏贡献瀑布图 */
  function waterfallOption(items, opt) {
    opt = opt || {};
    const list = (items || []).slice(0, opt.limit || 8);
    if (!list.length) return null;
    // 算累计
    const base = [], plus = [], minus = [], total = [];
    let cum = 0;
    list.forEach(x => {
      const v = num(x.value);
      base.push(cum);
      plus.push(v > 0 ? v : 0);
      minus.push(v < 0 ? v : 0);
      cum += v;
      total.push(cum);
    });
    const names = list.map(x => x.label);
    return {
      animation: false,
      tooltip: Object.assign(tip(), {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        formatter: function (ps) {
          const i = ps[0].dataIndex;
          const v = num(list[i].value);
          const cumAfter = num(total[i]);
          return `<b>${esc(names[i])}</b><br/>贡献 ${v > 0 ? '+' : ''}${fmtShort(v)}` +
            `<br/>累计 ${cumAfter > 0 ? '+' : ''}${fmtShort(cumAfter)}`;
        },
      }),
      legend: {
        data: ['盈利贡献', '亏损拖累', '累计'],
        top: 0, itemHeight: 8, itemWidth: 12,
        textStyle: { fontSize: 10, color: INK3() },
      },
      grid: grid({ left: 4, right: 4, top: 26, bottom: 4 }),
      xAxis: catAxis(names, { extra: { axisLabel: { fontSize: 9, color: INK3(), interval: 0, rotate: names.length > 5 ? 24 : 0 } } }),
      yAxis: valAxis({ axisLabel: { fontSize: 9, color: INK3(), formatter: v => fmtShort(v) } }),
      series: [
        { name: '盈利贡献', type: 'bar', stack: 'w', data: plus, itemStyle: { color: UP }, barMaxWidth: 26 },
        { name: '亏损拖累', type: 'bar', stack: 'w', data: minus, itemStyle: { color: DOWN }, barMaxWidth: 26 },
        {
          name: '累计', type: 'line', data: total, smooth: false, showSymbol: true,
          symbolSize: 5, lineStyle: { width: 1.6, color: BLUE }, itemStyle: { color: BLUE },
          label: { show: true, position: 'top', fontSize: 9, color: INK2(), formatter: p => fmtShort(p.value) },
        },
      ],
    };
  }

  /** 仓位 × 盈亏率散点图 */
  function scatterOption(items, opt) {
    opt = opt || {};
    const list = (items || []).filter(x => x);
    if (!list.length) return null;
    const maxR = Math.max(...list.map(x => num(x.r, 3))) || 1;
    // ★ ECharts scatter 的 data 必须是数组或对象；symbolSize 回调收到的是**值数组**
    //   → 把 r 放到数组第 3 位 [x, y, r]
    const toArr = x => [num(x.x), num(x.y), num(x.r)];
    const sizeOf = v => {
      const r = Array.isArray(v) ? num(v[2]) : num(v);
      return 6 + (r / maxR) * 22;
    };
    return {
      animation: false,
      tooltip: Object.assign(tip(), {
        trigger: 'item',
        formatter: function (p) {
          const src = p.seriesName === '盈利持仓'
            ? list.filter(x => num(x.y) >= 0) : list.filter(x => num(x.y) < 0);
          const d = src[p.dataIndex];
          if (!d) return '';
          return `<b>${esc(d.label)}</b><br/>市值 ${fmtShort(d.x * 10000)}<br/>` +
            `盈亏率 ${num(d.y) > 0 ? '+' : ''}${fmt(d.y, 2)}%`;
        },
      }),
      legend: {
        data: ['盈利持仓', '亏损持仓'], top: 0, itemHeight: 8, itemWidth: 12,
        textStyle: { fontSize: 10, color: INK3() },
      },
      grid: grid({ left: 4, right: 4, top: 26, bottom: 4 }),
      xAxis: valAxis({
        name: opt.xTitle || '市值(万)', nameLocation: 'middle', nameGap: 24,
        nameTextStyle: { fontSize: 10, color: INK4() },
        axisLabel: { fontSize: 9, color: INK3() },
      }),
      yAxis: valAxis({
        name: opt.yTitle || '盈亏率%', nameTextStyle: { fontSize: 10, color: INK4() },
        axisLabel: { fontSize: 9, color: INK3(), formatter: v => v + '%' },
        // ★ Y 轴最小跨度：全 0 时给 ±3%，否则点全挤在一条线上像是坏了
        min: v => Math.min(v.min, -3),
        max: v => Math.max(v.max, 3),
      }),
      series: [
        {
          name: '盈利持仓', type: 'scatter', data: list.filter(x => num(x.y) >= 0).map(toArr),
          symbolSize: sizeOf,
          itemStyle: { color: UP, opacity: .82 },
          label: {
            show: true, position: 'top', fontSize: 9, color: INK3(),
            formatter: p => {
              const it = list.filter(x => num(x.y) >= 0)[p.dataIndex];
              return it ? it.short : '';
            },
          },
        },
        {
          name: '亏损持仓', type: 'scatter', data: list.filter(x => num(x.y) < 0).map(toArr),
          symbolSize: sizeOf,
          itemStyle: { color: DOWN, opacity: .82 },
          label: {
            show: true, position: 'bottom', fontSize: 9, color: INK3(),
            formatter: p => {
              const it = list.filter(x => num(x.y) < 0)[p.dataIndex];
              return it ? it.short : '';
            },
          },
        },
      ],
    };
  }

  /** 当日涨跌分布（纵向柱） */
  function vbarsOption(items, opt) {
    opt = opt || {};
    const list = (items || []).slice(0, opt.limit || 12);
    if (!list.length) return null;
    const names = list.map(x => x.short || x.label);
    const vals = list.map(x => num(x.value));
    return {
      animation: false,
      tooltip: Object.assign(tip(), {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        formatter: ps => {
          const i = ps[0].dataIndex;
          return `<b>${esc(list[i].label)}</b><br/>今日 ${vals[i] > 0 ? '+' : ''}${fmt(vals[i], 2)}%`;
        },
      }),
      grid: grid({ left: 4, right: 4, top: 8, bottom: 4 }),
      xAxis: catAxis(names, { extra: { axisLabel: { fontSize: 9, color: INK3(), interval: 0, rotate: names.length > 5 ? 26 : 0 } } }),
      yAxis: valAxis({ axisLabel: { fontSize: 9, color: INK3(), formatter: v => v + '%' } }),
      series: [{
        type: 'bar', data: vals, barMaxWidth: 30,
        itemStyle: {
          color: p => (num(p.value) > 0 ? UP : (num(p.value) < 0 ? DOWN : INK4())),
          borderRadius: [3, 3, 0, 0],
        },
        label: {
          show: true, position: 'top', fontSize: 9,
          // ★ 涨跌标签用「文字版」语义令牌（--red-text / --green-text，明暗双版）
          //   不用系列色 #C8102E / #0A8F5B —— 那些在浅底上做文字太浅，看不清
          color: p => (num(p.value) > 0 ? tok().red : (num(p.value) < 0 ? tok().green : tok().text2)),
          formatter: p => (num(p.value) > 0 ? '+' : '') + num(p.value).toFixed(1),
        },
      }],
    };
  }

  /** 🚨 风险仪表（双环） */
  /**
   * 🚨 风险仪表（双环）—— **纯 SVG 绘制**
   *
   * ★ 为什么不用 ECharts gauge：
   *   ECharts gauge 的 progress/axisLine/color 组合在暗色环上很容易画不出来
   *   （实测：canvas 存在但环是空的）→ 改用 SVG 自己画，可控且零依赖
   */
  function gaugeSvg(value, limit, label, size) {
    const v = num(value);
    const lim = num(limit) || 100;
    const sz = size || 92;
    const r = sz / 2 - 8;
    const cx = sz / 2, cy = sz / 2;
    const start = Math.PI * 0.75, end = Math.PI * 2.25;
    const span = end - start;
    const ratio = Math.max(0, Math.min(1.15, v / (lim * 1.5)));
    const over = v > lim;
    const near = !over && v / lim > 0.8;
    const color = over ? UP : (near ? AMBER : DOWN);

    const arc = (from, to, stroke, w) => {
      const x1 = cx + r * Math.cos(from), y1 = cy + r * Math.sin(from);
      const x2 = cx + r * Math.cos(to), y2 = cy + r * Math.sin(to);
      const large = (to - from) > Math.PI ? 1 : 0;
      return `<path d="M ${x1.toFixed(2)} ${y1.toFixed(2)} A ${r} ${r} 0 ${large} 1 ${x2.toFixed(2)} ${y2.toFixed(2)}" `
        + `fill="none" stroke="${stroke}" stroke-width="${w}" stroke-linecap="round"/>`;
    };
    // 上限刻度线
    const limRatio = Math.min(1, lim / (lim * 1.5));
    const la = start + span * limRatio;
    const tick = `<line x1="${(cx + (r + 5) * Math.cos(la)).toFixed(2)}" y1="${(cy + (r + 5) * Math.sin(la)).toFixed(2)}" `
      + `x2="${(cx + (r - 4) * Math.cos(la)).toFixed(2)}" y2="${(cy + (r - 4) * Math.sin(la)).toFixed(2)}" `
      + `stroke="${INK3()}" stroke-width="1.2"/>`;

    // ★ 布局：标题在环**上方**（环外），数值在环心，上限在环心下方
    //   原来全挤在环心 → 文字重叠
    // ★ 文字色：超限用「文字版」语义令牌 --red-text（明暗双版），
    //   不用系列色 UP(#C8102E) —— 暗色主题下只有 2.9:1，看不清
    const overText = tok().red;
    return `<svg class="chart-gauge-svg" viewBox="0 0 ${sz} ${sz + 14}" preserveAspectRatio="xMidYMid meet" style="width:${sz}px;height:${sz + 14}px">
      <text x="${cx}" y="9" text-anchor="middle" font-size="9" fill="${INK3()}">${esc(label)}</text>
      ${arc(start, end, LINE(), 8)}
      ${arc(start, start + span * ratio, color, 8)}
      ${tick}
      <text x="${cx}" y="${cy + 2}" text-anchor="middle" font-size="16" font-weight="700" fill="${over ? overText : INK()}">${fmt(v, 1)}%</text>
      <text x="${cx}" y="${cy + 15}" text-anchor="middle" font-size="8" fill="${INK4()}">上限 ${fmt(lim, 0)}%</text>
      ${over ? `<text x="${cx}" y="${sz + 10}" text-anchor="middle" font-size="8.5" fill="${overText}" font-weight="700"><span class="tq-ico" data-ico="warning"></span> 超限</text>` : ''}
    </svg>`;
  }

  /** 风险仪表组（两个环并排） */
  function gaugeGroup(single, singleMax, sector, sectorMax, extra) {
    return `<div class="gauge-row">
      ${gaugeSvg(single, singleMax, '最大单股占比')}
      ${gaugeSvg(sector, sectorMax, '最大行业占比')}
      ${extra ? `<div class="gauge-note">${extra}</div>` : ''}
    </div>`;
  }

  /** 行业分布（横向柱，ECharts 版） */
  function sectorOption(items, opt) {
    opt = opt || {};
    const list = (items || []).slice(0, opt.limit || 8);
    if (!list.length) return null;
    const names = list.map(x => x.label);
    const vals = list.map(x => num(x.value));
    return {
      animation: false,
      tooltip: Object.assign(tip(), {
        trigger: 'axis', axisPointer: { type: 'shadow' },
        formatter: ps => `<b>${esc(ps[0].axisValue)}</b><br/>占比 ${fmt(ps[0].data, 1)}%`,
      }),
      grid: grid({ left: 4, right: 46, top: 8, bottom: 4 }),
      xAxis: valAxis({ extra: { show: false } }),
      yAxis: catAxis(names, {
        extra: { inverse: true, axisLabel: { fontSize: 10, color: INK2() } },
      }),
      series: [{
        type: 'bar', data: vals, barMaxWidth: 15,
        itemStyle: { color: BLUE, borderRadius: [0, 3, 3, 0] },
        label: { show: true, position: 'right', fontSize: 10, color: INK2(), formatter: '{c}%' },
      }],
    };
  }

  /** 🍕 仓位分布（环形，ECharts 版） */
  function donutOption(items, opt) {
    opt = opt || {};
    const list = (items || []).filter(x => num(x.value) !== 0);
    if (!list.length) return null;
    return {
      animation: false,
      tooltip: Object.assign(tip(), {
        trigger: 'item',
        formatter: p => `<b>${esc(p.name)}</b><br/>市值 ${fmtShort(p.value)}<br/>占比 ${fmt(p.percent, 1)}%`,
      }),
      legend: {
        type: 'scroll', orient: 'vertical', right: 4, top: 'center',
        itemHeight: 8, itemWidth: 10, textStyle: { fontSize: 10, color: INK2() },
        formatter: n => n.length > 6 ? n.slice(0, 6) + '…' : n,
      },
      series: [{
        type: 'pie', radius: ['52%', '76%'], center: ['34%', '50%'],
        avoidLabelOverlap: true,
        itemStyle: { borderColor: '#fff', borderWidth: 2 },
        label: { show: false },
        emphasis: { label: { show: true, fontSize: 15, fontWeight: 'bold', formatter: '{c}%' } },
        data: list.map((x, i) => ({
          name: x.label, value: num(x.value),
          itemStyle: { color: PALETTE[i % PALETTE.length] },
        })),
      }],
    };
  }

  /** 📅 当日盈亏（横向柱，ECharts 版） */
  function hbarOption(items, opt) {
    opt = opt || {};
    const list = (items || []).slice(0, opt.limit || 8);
    if (!list.length) return null;
    const names = list.map(x => x.label);
    const vals = list.map(x => num(x.value));
    return {
      animation: false,
      tooltip: Object.assign(tip(), {
        trigger: 'axis', axisPointer: { type: 'shadow' },
        formatter: ps => `<b>${esc(ps[0].axisValue)}</b><br/>${fmt(ps[0].data, 0)}`,
      }),
      grid: grid({ left: 4, right: 58, top: 8, bottom: 4 }),
      xAxis: valAxis({ extra: { show: false } }),
      yAxis: catAxis(names, { extra: { inverse: true, axisLabel: { fontSize: 10, color: INK2() } } }),
      series: [{
        type: 'bar', data: vals, barMaxWidth: 15,
        itemStyle: {
          color: p => (num(p.value) > 0 ? UP : (num(p.value) < 0 ? DOWN : INK4())),
          borderRadius: p => (num(p.value) >= 0 ? [0, 3, 3, 0] : [3, 0, 0, 3]),
        },
        label: {
          show: true, position: 'right', fontSize: 10,
          color: p => (num(p.value) > 0 ? UP : DOWN),
          formatter: p => fmtShort(p.value),
        },
      }],
    };
  }

  TQCharts = {
    C: { UP, DOWN, BLUE, AMBER, INK: INK(), INK2: INK2(), INK3: INK3(), INK4: INK4(), LINE: LINE() },
    PALETTE, esc, fmt, fmtShort, num, empty, draw, resizeAll, dispose,
    waterfallOption, scatterOption, vbarsOption, gaugeSvg, gaugeGroup,
    sectorOption, donutOption, hbarOption,
  };
  window.TQCharts = TQCharts;
})();
