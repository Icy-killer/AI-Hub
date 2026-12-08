/* ============================================================
   医疗健康 · 图表
   —— 指标趋势折线 / 九维健康雷达 / 代谢综合征因子雷达
   —— 指标分布热力图 / 体检时间轴
   —— 配色全部走令牌
   ============================================================ */
(function (global) {
  'use strict';

  /* ================================================================
     ★ 2026-12-03 扁平化 + 满框线 + 文字令牌（chart-fix-a）
     ------------------------------------------------------------
     三条硬规则：
       ① grid 贴边 + containLabel: true（边距只留 4~6px）
       ② 轴/图例/标签文字用 var(--ui-text) / var(--ui-text-2) / var(--chart-text-N)
       ③ 不写 shadowBlur / shadowColor / effectShadow
     ================================================================ */

  /** 满框线网格 */
  function grid(opts) {
    const o = opts || {};
    return {
      left: o.left != null ? o.left : 4,
      right: o.right != null ? o.right : 4,
      top: o.top != null ? o.top : 4,
      bottom: o.bottom != null ? o.bottom : 4,
      containLabel: true,
    };
  }

  /** 顶部图例占位高度 */
  const LEGEND_TOP = 26;

  /** 坐标轴文字：文字版令牌 */
  function axisLabel(o) {
    return Object.assign({ color: 'var(--ui-text-2)', fontSize: 10.5 }, o || {});
  }

  /** 轴名称文字 */
  function nameStyle(o) {
    return Object.assign({ color: 'var(--ui-text-2)', fontSize: 10.5 }, o || {});
  }

  /** 图例：文字版令牌 + 无阴影 */
  function legend(o) {
    return Object.assign({
      textStyle: { color: 'var(--ui-text-2)', fontSize: 11 },
      itemWidth: 10, itemHeight: 10,
      inactiveColor: 'var(--ui-text-4)',
    }, o || {});
  }

  /** 数据标签文字 */
  function label(o) {
    return Object.assign({ color: 'var(--ui-text-2)', fontSize: 10 }, o || {});
  }

  /* ================================================================
     ★ 去「悬浮提示框」和「轴指示器」的光晕（chart-fix-a）
     ------------------------------------------------------------
     ★ 为什么要模块自己补这一层：
       共享层 v5-chart.js 的 flatAndFill 只清了
         - tooltip.**textStyle**.shadowBlur   ✅
         - axisLabel / nameTextStyle / legend / series 的阴影 ✅
       但 **没有清**：
         - tooltip 自身的 shadowBlur（ECharts 默认 shadowBlur:10 / rgba(0,0,0,.2)）
         - axisPointer.handle 的 shadowBlur（ECharts 默认 shadowBlur:3 / #aaa）
       这两个就是用户说的「光晕」——鼠标一移上去，浮层就带着一圈黑影。
       ⇒ 这里把 tooltip / axisPointer 的阴影显式清零。
     ================================================================ */
  function noGlow(opt) {
    if (!opt || typeof opt !== 'object') return opt;
    // tooltip 面板阴影
    const tps = Array.isArray(opt.tooltip) ? opt.tooltip : (opt.tooltip ? [opt.tooltip] : []);
    tps.forEach((tp) => {
      if (!tp) return;
      // ★ 用 **0** 覆盖，而不是 delete。
      //   delete 掉 shadowBlur → ECharts 会用回自己的默认值
      //   （shadowBlur:10 / rgba(0,0,0,.2)）→ 光晕又回来了。
      tp.shadowBlur = 0;
      tp.shadowColor = 'transparent';
      tp.shadowOffsetX = 0;
      tp.shadowOffsetY = 0;
      if (tp.extraCssText) {
        tp.extraCssText = tp.extraCssText
          .replace(/box-shadow:[^;]*;?/gi, '')
          .replace(/text-shadow:[^;]*;?/gi, '');
      }
    });
    // axisPointer（十字准星 / 指示器）阴影
    // ★ 如果 option 里**没写** axisPointer，ECharts 会自己造一个默认的
    //   （handle.shadowBlur:3 / #aaa）→ 鼠标移上去十字准星自带光晕。
    //   ⇒ 这里主动补一个「无阴影」的 axisPointer，把默认值压掉。
    if (!opt.axisPointer) {
      opt.axisPointer = { handle: { shadowBlur: 0, shadowColor: 'transparent' } };
    }
    const aps = Array.isArray(opt.axisPointer) ? opt.axisPointer
              : (opt.axisPointer ? [opt.axisPointer] : []);
    aps.forEach((ap) => {
      if (!ap) return;
      ap.shadowBlur = 0;
      ap.shadowColor = 'transparent';
      ap.shadowOffsetX = 0;
      ap.shadowOffsetY = 0;
      if (ap.handle && typeof ap.handle === 'object') {
        ap.handle.shadowBlur = 0;
        ap.handle.shadowColor = 'transparent';
        ap.handle.shadowOffsetX = 0;
        ap.handle.shadowOffsetY = 0;
        ap.handle.style = Object.assign({}, ap.handle.style || {}, { shadowBlur: 0 });
      }
    });
    return opt;
  }

  /**
   * 本模块统一的图表初始化入口。
   * ★ 先跑 noGlow()：把 tooltip 面板 / axisPointer 的阴影清掉
   *   （共享层 flatAndFill 只清了 textStyle 的阴影，没清这两个）。
   */
  function chartInit(el, option, opts) {
    return global.V5Chart.init(el, noGlow(option), opts);
  }

  /* ---------- 指标分类配色（令牌） ---------- */
  const CAT_TONE = {
    '人体测量': 'var(--ui-accent)',
    '血脂': 'var(--ui-err)',
    '肝功': 'var(--ui-warn)',
    '肾功能': 'var(--ui-info)',
    '血糖': 'var(--ui-purple)',
    '血常规': 'var(--ui-ok)',
    '感染免疫': 'var(--ui-warn)',
    '其他': 'var(--ui-text-3)',
  };

  function toneOf(cat) {
    return CAT_TONE[cat] || 'var(--ui-accent)';
  }

  /**
   * 每条线一个颜色 —— 同一分类里有多条线时也要能分开。
   * 先按分类取令牌色，同分类的第 2/3 条做明度阶梯。
   */
  function lineColors(codes, byCode) {
    const used = {};
    return codes.map((c) => {
      const cat = (byCode[c][0] || {}).category || '';
      const base = toneOf(cat);
      const n = used[cat] || 0;
      used[cat] = n + 1;
      if (n === 0) return { color: base, lineStyle: { width: 2.4 } };
      // 同分类的兄弟线：加浅/加深
      const shade = n === 1 ? 'var(--ui-text-3)' : 'var(--ui-info)';
      return { color: shade, lineStyle: { width: 2, type: n === 2 ? 'dashed' : 'solid' } };
    });
  }

  /* ================================================================
     1. 多指标趋势折线（BMI / 尿酸 / 甘油三酯 等）
     ================================================================ */
  function trendLines(el, series, opts) {
    if (!global.V5Chart) return;
    const rows = series || [];
    if (rows.length < 2) {
      global.V5Chart.showEmpty(el, opts?.empty || '至少要有两次体检才能看出走势');
      return null;
    }
    // 所有指标共用的时间轴
    const dates = [...new Set(rows.map(r => r.date))].sort();

    const byCode = {};
    for (const r of rows) (byCode[r.code] = byCode[r.code] || []).push(r);
    const codes = Object.keys(byCode);

    // ★ 双 Y 轴：单位量级差太多的指标（尿酸 ~440 vs 甘油三酯 ~1.8）
    //   分开放到两个轴上，否则小的会被压成一条直线。
    const maxVal = (c) => Math.max(...byCode[c].map(r => Number(r.value) || 0), 0);
    const allMax = Math.max(...codes.map(maxVal), 0);
    const SMALL_MAX = 60;      // 低于这个值算「小量级」
    const bigCodes = codes.filter(c => maxVal(c) > SMALL_MAX);
    const smallCodes = codes.filter(c => maxVal(c) <= SMALL_MAX);
    const useDual = bigCodes.length && smallCodes.length;

    const yAxis = useDual ? [
      {
        type: 'value',
        scale: true,
        axisLabel: axisLabel({ fontSize: 9.5, formatter: (v) => (v >= 1000 ? (v / 1000).toFixed(1) + 'k' : v) }),
        max: allMax * 1.12,
      },
      {
        type: 'value',
        scale: true,
        axisLabel: axisLabel({ fontSize: 9.5 }),
        splitLine: { show: false },
      },
    ] : [{
      type: 'value', scale: true, axisLabel: axisLabel({ fontSize: 9.5 }),
    }];

    const legendNames = codes.map(c => byCode[c][0].name);
    const colors = lineColors(codes, byCode);

    chartInit(el, {
      grid: grid({ top: LEGEND_TOP, right: useDual ? 8 : 4 }),
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'cross', label: { backgroundColor: 'var(--ui-accent)' } },
      },
      legend: legend({
        type: 'scroll', top: 0, itemGap: 12, data: legendNames,
      }),
      xAxis: {
        type: 'category',
        data: dates.map(d => String(d).slice(0, 7)),
        axisLabel: axisLabel({ fontSize: 9.5 }),
      },
      yAxis,
      series: codes.map((c, ci) => {
        const pts = byCode[c];
        const name = pts[0].name;
        const map = {};
        for (const p of pts) map[p.date] = p.value;
        const data = dates.map(d => (map[d] != null ? map[d] : null));
        const isBig = bigCodes.includes(c);
        const lc = colors[ci];
        const s = {
          name, type: 'line', data,
          smooth: .25, connectNulls: true,
          symbol: 'circle', symbolSize: 6,
          lineStyle: Object.assign({ color: lc.color }, lc.lineStyle || {}),
          itemStyle: { color: lc.color },
          // 异常点标红
          markPoint: {
            symbol: 'circle', symbolSize: 9,
            itemStyle: { color: 'var(--ui-err)' },
            label: { show: false },
            data: pts.filter(p => p.flag && p.flag !== 'normal')
              .map(p => ({ coord: [String(p.date).slice(0, 7), p.value], value: p.value })),
          },
        };
        if (useDual) s.yAxisIndex = isBig ? 0 : 1;
        return s;
      }),
    });
  }

  /* ================================================================
     2. 九维健康评分雷达
     ================================================================ */
  function healthRadar(el, dims, opts) {
    if (!global.V5Chart) return;
    const rows = dims || [];
    if (!rows.length) {
      global.V5Chart.showEmpty(el, opts?.empty || '还没有评分数据');
      return null;
    }
    chartInit(el, {
      tooltip: { trigger: 'item' },
      radar: {
        indicator: rows.map(r => ({ name: r.name, max: 100 })),
        // ★ 像素半径 → 雷达铺满框线（原来 64% 两侧各空 ~60px）
        radius: Math.max(50, Math.min(((el && el.clientHeight) || 320) * 0.40, 160)),
        center: ['50%', '54%'],
        // ★ 雷达轴名是文字 → 用文字版令牌
        axisName: { fontSize: 10, color: 'var(--ui-text-2)' },
        splitLine: { lineStyle: { color: 'var(--ui-line)', width: 1 } },
        axisLine: { lineStyle: { color: 'var(--ui-line)', width: 1 } },
        splitArea: { areaStyle: { color: ['transparent', 'var(--ui-line)'] } },
      },
      series: [{
        type: 'radar',
        data: [{
          value: rows.map(r => Math.max(0, Math.min(100, Number(r.score || 0)))),
          name: '健康评分',
          symbolSize: 4,
        }],
        lineStyle: { width: 2, color: 'var(--ui-accent)' },
        itemStyle: { color: 'var(--ui-accent)' },
        areaStyle: { opacity: .18, color: 'var(--ui-accent)' },
      }],
    });
  }

  /* ================================================================
     3. 代谢综合征因子雷达（TG / HDL / 血压 / 腰围 / 血糖）
     ================================================================ */
  function metabolicRadar(el, factors, opts) {
    if (!global.V5Chart) return;
    const rows = factors || [];
    if (!rows.length) {
      global.V5Chart.showEmpty(el, opts?.empty || '还没有代谢因子数据');
      return null;
    }
    // 每个因子：实际值 vs 参考上限 → 归一化成 0-100（100 = 刚好达标）
    const indicators = rows.map(r => ({
      name: r.name,
      max: 100,
    }));
    const actual = rows.map(r => {
      const lim = Number(r.limit || 0);
      const val = Number(r.value || 0);
      if (!lim) return 50;
      return Math.max(0, Math.min(120, 100 - (val / lim - 1) * 60));
    });

    chartInit(el, {
      tooltip: {
        trigger: 'item',
        formatter: () => rows.map((r, i) =>
          `${r.name}：${r.value} ${r.unit || ''}<br/>参考上限 ${r.limit} ${r.unit || ''}`
        ).join('<br/>'),
      },
      legend: legend({ data: ['实际水平'], top: 0 }),
      radar: {
        indicator: indicators,
        // ★ 像素半径 → 雷达铺满框线
        radius: Math.max(50, Math.min(((el && el.clientHeight) || 320) * 0.38, 150)),
        center: ['50%', '54%'],
        axisName: { fontSize: 10, color: 'var(--ui-text-2)' },
        splitLine: { lineStyle: { color: 'var(--ui-line)', width: 1 } },
        axisLine: { lineStyle: { color: 'var(--ui-line)', width: 1 } },
        splitArea: { areaStyle: { color: ['transparent', 'var(--ui-line)'] } },
      },
      series: [{
        type: 'radar',
        data: [{ value: actual, name: '实际水平', symbolSize: 5 }],
        lineStyle: { width: 2, color: 'var(--ui-err)' },
        itemStyle: { color: 'var(--ui-err)' },
        areaStyle: { opacity: .16, color: 'var(--ui-err)' },
      }],
    });
  }

  /* ================================================================
     4. 指标分布热力图（年份 × 指标）
     ================================================================ */
  function metricHeatmap(el, rows, opts) {
    if (!global.V5Chart) return;
    const data = rows || [];
    if (!data.length) {
      global.V5Chart.showEmpty(el, opts?.empty || '还没有指标数据');
      return null;
    }
    // 坐标：x = 指标，y = 年份
    const codes = [...new Set(data.map(r => r.code))];
    const codeName = {};
    for (const r of data) codeName[r.code] = r.name;
    const years = [...new Set(data.map(r => String(r.date).slice(0, 4)))].sort();

    const points = [];
    for (const r of data) {
      const xi = codes.indexOf(r.code);
      const yi = years.indexOf(String(r.date).slice(0, 4));
      if (xi < 0 || yi < 0) continue;
      // ★ 归一化：相对「参考上限」的偏离度。
      //   直接用原值会让尿酸(440)和甘油三酯(1.8)没法放在同一个色阶里。
      const val = Number(r.value || 0);
      const refHigh = Number(r.ref_high || 0);
      const refLow = Number(r.ref_low || 0);
      let dev;
      if (refHigh) {
        dev = val / refHigh;                       // >1 = 超上限
      } else if (refLow) {
        dev = refLow / Math.max(val, 0.001);       // <1 = 低于下限
      } else {
        dev = 1;                                   // 没有参考范围 → 中性
      }
      points.push([xi, yi, Number(dev.toFixed(3)), r.flag]);
    }

    const maxV = Math.max(...points.map(p => p[2]), 1.2);

    // ★ 热力图格子的填充色由 visualMap 决定（浅绿→深红），
    //   文字色必须**跟着格子走**，否则深红格上的深色字完全看不见。
    //   做法：按格子的实际归一化值，插值出它大概的底色明度，
    //   然后选深字（--ui-text）还是白字（--ui-text-inv）。
    const HEAT_STOPS = [
      { at: 0.00, c: [188, 235, 196] },   // --ui-ok-soft  浅
      { at: 0.40, c: [46, 160, 96] },     // --ui-ok       中
      { at: 0.70, c: [198, 132, 36] },    // --ui-warn
      { at: 1.00, c: [190, 59, 50] },     // --ui-err      深
    ];
    const heatColor = (t) => {
      const u = Math.max(0, Math.min(1, t));
      let i = 0;
      while (i < HEAT_STOPS.length - 2 && u > HEAT_STOPS[i + 1].at) i++;
      const a = HEAT_STOPS[i], b = HEAT_STOPS[i + 1];
      const r = (u - a.at) / Math.max(0.0001, b.at - a.at);
      return [
        Math.round(a.c[0] + (b.c[0] - a.c[0]) * r),
        Math.round(a.c[1] + (b.c[1] - a.c[1]) * r),
        Math.round(a.c[2] + (b.c[2] - a.c[2]) * r),
      ];
    };
    const lumOf = (c) => 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
    const labelColorFor = (t) => {
      const c = heatColor(t);
      // 与黑/白分别算对比度，取高的那个（WCAG 相对亮度）
      const L = lumOf(c);
      const rel = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
      const Lc = 0.2126 * rel(c[0]) + 0.7152 * rel(c[1]) + 0.0722 * rel(c[2]);
      const crDark = (Lc + 0.05) / (L + 0.05);          // vs 纯黑
      const crLight = (1.05) / (Lc + 0.05);             // vs 纯白
      return crDark >= crLight ? '#16202A' : '#FFFFFF';
    };

    const vmin = 0.7, vmax = Math.max(1.35, maxV);
    // 每格带上自己的 label 颜色
    const heatData = points.map((p) => {
      const t = (p[2] - vmin) / Math.max(0.0001, vmax - vmin);
      return {
        value: [p[0], p[1], p[2]],
        label: { color: labelColorFor(t) },
      };
    });

    chartInit(el, {
      grid: grid({ top: 8, bottom: 44 }),
      tooltip: {
        formatter: (p) => {
          const r = data.find(x =>
            x.code === codes[p.value[0]] && String(x.date).slice(0, 4) === years[p.value[1]]);
          if (!r) return '';
          const bad = r.flag && r.flag !== 'normal';
          return `<b>${r.name}</b><br/>${r.date}<br/>${r.value} ${r.unit || ''}` +
                 `<br/>参考 ${r.ref_text || (r.ref_low + '-' + r.ref_high)}` +
                 (bad ? `<br/><span style="color:#F08A7C">${r.flag}</span>` : '');
        },
      },
      xAxis: {
        type: 'category', data: codes.map(c => codeName[c]),
        axisLabel: axisLabel({ fontSize: 9.5, rotate: 34 }),
        splitArea: { show: true },
      },
      yAxis: {
        type: 'category', data: years,
        axisLabel: axisLabel({ fontSize: 9.5 }),
        splitArea: { show: true },
      },
      visualMap: {
        min: vmin, max: vmax,
        calculable: true, orient: 'horizontal', left: 'center', bottom: 0,
        itemWidth: 12, itemHeight: 90,
        // visualMap 的 min/max 文字也是文字 → 用文字版令牌
        textStyle: { fontSize: 9.5, color: 'var(--ui-text-2)' },
        inRange: { color: ['var(--ui-ok-soft)', 'var(--ui-ok)', 'var(--ui-warn)', 'var(--ui-err)'] },
        text: ['超标', '正常'],
      },
      series: [{
        type: 'heatmap',
        data: heatData,
        label: {
          show: true, fontSize: 9,
          formatter: (p) => {
            const r = data.find(x =>
              x.code === codes[p.value[0]] && String(x.date).slice(0, 4) === years[p.value[1]]);
            return r ? (r.value > 0 ? Math.round(r.value * 10) / 10 : '') : '';
          },
        },
        itemStyle: { borderWidth: 1, borderColor: 'var(--ui-bg)' },
        // ★ 去光晕：原来 emphasis 里有 shadowBlur: 8 → hover 时一圈黑影
        emphasis: { itemStyle: { borderWidth: 2, borderColor: 'var(--ui-text-2)' } },
      }],
    });
  }

  /* ================================================================
     5. 体检时间轴（DOM 画，带异常标记）
     ================================================================ */
  function examTimeline(el, exams, opts) {
    if (!el) return;
    const rows = exams || [];
    if (!rows.length) {
      el.innerHTML = `<div class="chart-empty">还没有体检记录</div>`;
      return;
    }
    const sorted = rows.slice().sort((a, b) => (b.date || '').localeCompare(a.date || ''));
    el.innerHTML = `<div class="tl">` + sorted.map(e => {
      const findings = e.key_findings || [];
      const abnormal = findings.length;
      return `<div class="tl-item ${abnormal ? 'abnormal' : ''}">
        <div class="tli-date">${esc(e.date || '')}${e.hospital ? ' · ' + esc(e.hospital) : ''}</div>
        <div class="tli-name">${esc(String(e.conclusion || '').slice(0, 90))}</div>
        ${findings.length ? `<div style="margin-top:5px;display:flex;flex-wrap:wrap;gap:5px">
          ${findings.slice(0, 6).map(f => `<span class="tli-flag">${esc(f)}</span>`).join('')}
        </div>` : '<div class="tli-flag normal">无异常发现</div>'}
      </div>`;
    }).join('') + `</div>`;
  }

  /* ================================================================
     6. ★ 小倍数图（small multiples）
     ------------------------------------------------------------
     用户原话：「趋势的图表分析非常的不直观，真实都是单纯堆积」

     解法：**一个指标一张独立小图**。
     每张小图只有一条线 + 异常点标红 + 参考区间用浅色带。
     点开某张 → 展开成大图（带坐标轴、数据表）。
     ================================================================ */
  function smallMultiple(el, item, opts) {
    if (!global.V5Chart || !el) return;
    const pts = (item && item.points) || [];
    if (pts.length < 2) {
      global.V5Chart.showEmpty(el, '数据不足');
      return null;
    }
    const dates = pts.map(p => String(p.date || '').slice(0, 10));
    const vals = pts.map(p => Number(p.value) || 0);

    // 参考区间浅色带
    const lo = Number(item.ref_low) || 0;
    const hi = Number(item.ref_high) || 0;
    const hasRef = !!(lo || hi);

    // Y 轴范围：把参考区间也纳入，否则带会跑出画布
    const vMin = Math.min(...vals, hasRef && lo ? lo : Infinity);
    const vMax = Math.max(...vals, hasRef && hi ? hi : -Infinity);
    const pad = (vMax - vMin) * 0.18 || Math.abs(vMax * 0.1) || 1;

    const abnormalAll = pts
      .map((p, i) => ({ p, i }))
      .filter(x => x.p.flag && x.p.flag !== 'normal')
      .map(x => ({ coord: [x.i, Number(x.p.value) || 0], value: x.p.value }));

    // ★ 异常点标红：**只标最近的 3 个**。
    //   否则一个连续 5 年都超标的指标会变成一整排红点，
    //   线本身反而看不见了 —— 那就失去「小倍数」的意义。
    const abnormal = abnormalAll.length > 3
      ? abnormalAll.slice(-3) : abnormalAll;

    const option = {
      // ★ 小倍数图没有坐标轴（show:false）→ 边距贴边即可，
      //   containLabel 对隐藏轴无影响，仍然保持 true 兜底。
      grid: { left: 2, right: 2, top: 2, bottom: 2, containLabel: true },
      tooltip: {
        trigger: 'axis',
        backgroundColor: 'var(--ui-surface-2)',
        borderColor: 'var(--ui-line-2)',
        textStyle: { color: 'var(--ui-text)', fontSize: 11 },
        formatter: (params) => {
          const p = params[0];
          if (!p) return '';
          const raw = pts[p.dataIndex] || {};
          const fl = raw.flag && raw.flag !== 'normal'
            ? `<span style="color:var(--ui-err)">（${esc(raw.flag)}）</span>` : '';
          const refTxt = hasRef
            ? `<br/>参考 ${lo || '—'} ~ ${hi || '—'}` : '';
          return `${esc(dates[p.dataIndex])}<br/>`
            + `${esc(item.name)} <b>${p.value}</b> ${esc(item.unit || '')}${fl}`
            + refTxt;
        },
      },
      xAxis: {
        type: 'category', data: dates, show: false, boundaryGap: false,
      },
      yAxis: {
        type: 'value', show: false,
        min: vMin - pad, max: vMax + pad,
      },
      series: [{
        name: item.name,
        type: 'line',
        data: vals,
        smooth: .3,
        symbol: 'circle',
        symbolSize: 5,
        showSymbol: pts.length <= 14,
        lineStyle: { width: 2, color: 'var(--ui-accent)' },
        itemStyle: { color: 'var(--ui-accent)' },
        // ★ 扁平：面积用**实色 + 透明度**，不要 linear 渐变
        areaStyle: {
          color: 'rgba(110,214,168,.22)',
        },
        // 参考区间浅色带
        markArea: hasRef ? {
          silent: true,
          itemStyle: { color: 'rgba(110,214,168,.10)' },
          data: [[{ yAxis: lo || vMin - pad }, { yAxis: hi || vMax + pad }]],
        } : undefined,
        // 异常点标红
        markPoint: abnormal.length ? {
          symbol: 'circle', symbolSize: 9,
          itemStyle: { color: 'var(--ui-err)' },
          label: { show: false },
          data: abnormal,
        } : undefined,
      }],
    };
    return chartInit(el, option);
  }

  /* ================================================================
     7. ★ 展开大图（单指标，带坐标轴 + 参考带）
     ================================================================ */
  function singleMetric(el, item, opts) {
    if (!global.V5Chart || !el) return;
    const pts = (item && item.points) || [];
    if (pts.length < 2) {
      global.V5Chart.showEmpty(el, '数据不足');
      return null;
    }
    const dates = pts.map(p => String(p.date || '').slice(0, 7));
    const vals = pts.map(p => Number(p.value) || 0);
    const lo = Number(item.ref_low) || 0;
    const hi = Number(item.ref_high) || 0;
    const hasRef = !!(lo || hi);

    const abnormal = pts
      .map((p, i) => ({ p, i }))
      .filter(x => x.p.flag && x.p.flag !== 'normal')
      .map(x => ({ coord: [x.i, Number(x.p.value) || 0], value: x.p.value }));

    return chartInit(el, {
      grid: grid({ top: 8 }),
      tooltip: {
        trigger: 'axis',
        backgroundColor: 'var(--ui-surface-2)',
        borderColor: 'var(--ui-line-2)',
        textStyle: { color: 'var(--ui-text)', fontSize: 11 },
      },
      xAxis: {
        type: 'category', data: dates,
        axisLabel: axisLabel({ fontSize: 10 }),
      },
      yAxis: {
        type: 'value', scale: true,
        axisLabel: axisLabel({ fontSize: 10 }),
        name: item.unit || '',
        nameTextStyle: nameStyle({ fontSize: 10 }),
      },
      series: [{
        name: item.name,
        type: 'line',
        data: vals,
        smooth: .25,
        symbol: 'circle',
        symbolSize: 7,
        lineStyle: { width: 2.6, color: 'var(--ui-accent)' },
        itemStyle: { color: 'var(--ui-accent)' },
        // ★ 扁平：实色面积，不要 linear 渐变
        areaStyle: {
          color: 'rgba(110,214,168,.20)',
        },
        markArea: hasRef ? {
          silent: true,
          itemStyle: { color: 'rgba(110,214,168,.10)' },
          label: { show: true, position: 'insideTopLeft', fontSize: 9,
                   color: 'var(--ui-text-2)',
                   formatter: `参考 ${lo || '—'}~${hi || '—'}` },
          data: [[{ yAxis: lo || 0 }, { yAxis: hi || 0 }]],
        } : undefined,
        markPoint: abnormal.length ? {
          symbol: 'circle', symbolSize: 10,
          itemStyle: { color: 'var(--ui-err)' },
          label: { show: false },
          data: abnormal,
        } : undefined,
      }],
    });
  }

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  global.V5Health = {
    trendLines, healthRadar, metabolicRadar, metricHeatmap, examTimeline,
    smallMultiple, singleMetric,
    toneOf, CAT_TONE, esc,
  };
})(window);
