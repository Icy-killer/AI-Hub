/* ============================================================
   出行游玩 · 图表
   —— 行程甘特图 / 费用构成饼图 / 品类雷达 / 偏好对比雷达
   —— 地点散点 / 天气曲线
   —— 配色全部走令牌
   ============================================================ */
(function (global) {
  'use strict';

  /* ================================================================
     ★ 2026-12-03 扁平化 + 满框线 + 文字令牌（chart-fix-a）
     ------------------------------------------------------------
     ① grid 贴边 + containLabel: true
     ② 轴/图例/标签文字用 var(--ui-text) / var(--ui-text-2) / var(--chart-text-N)
     ③ 不写 shadowBlur / shadowColor / effectShadow / 大圆角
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

  /* ---------- 品类配色（令牌） ---------- */
  const CAT_TONE = {
    '景点': 'var(--ui-accent)',
    '餐饮': 'var(--ui-warn)',
    '夜宵': 'var(--ui-err)',
    '娱乐': 'var(--ui-purple)',
    'KTV': 'var(--ui-info)',
    '按摩': 'var(--ui-ok)',
    '酒吧': 'var(--ui-text-3)',
    '咖啡': 'var(--ui-info)',
    '商圈': 'var(--ui-warn)',
    '亲子': 'var(--ui-ok)',
    '运动': 'var(--ui-accent)',
    '酒店': 'var(--ui-purple)',
    '天气': 'var(--ui-info)',
  };

  function toneOf(cat) {
    return CAT_TONE[cat] || 'var(--ui-accent)';
  }

  /* ================================================================
     1. 行程甘特图（每天的时间占用）
     ------------------------------------------------------------
     ★ 2026-12-06 字体堆叠修复（用户：「字体全部堆砌在一起」）：
       ① **容器高度随行数增长** —— 原来 .chart.lg 固定 320px，
          两日报告 14~18 行 → 每行只剩 ~17px，9.5px 的 y 轴标签
          （「12/12 周六 09:30-11:00」这种长文本）互相叠字。
          现在按 max(260, 64 + 行数×34) 撑高，行距 ≥34px。
       ② **y 轴标签精简** —— 日期只写每天第一行（原来如此），
          但时间区间缩短为「HH:MM」起点 + 类别短词，避免长串。
       ③ **条内标题防重叠** —— labelLayout.hideOverlap + 按条宽截断：
          短条（<1.2h）只写 6 字，长条最多 14 字；重叠的直接隐藏，
          tooltip 里仍有全名。
       ④ **天分隔线** —— markLine 标出每天起点 + 「第 N 天」角标，
          多日行程一眼分段。
     ================================================================ */
  function itineraryGantt(el, timeline, opts) {
    if (!global.V5Chart) return;
    const rows = timeline || [];
    if (!rows.length) {
      global.V5Chart.showEmpty(el, opts?.empty || '还没有行程安排');
      return null;
    }
    // 收集所有用到的类别（配色按类别固定）
    const cats = [...new Set(rows.map(r => r.category || '其他'))];

    // ★ ① 动态高度：每行至少 34px，最少 260px
    if (el && el.style) {
      const h = Math.max(260, 64 + rows.length * 34);
      el.style.height = h + 'px';
    }

    // ★ ④ 每天第一行的索引（画分隔线 + 角标用）
    const dayStarts = [];
    rows.forEach((r, i) => {
      if (i === 0 || rows[i - 1].day !== r.day) dayStarts.push(i);
    });

    // ★ ③ 条内标题：按条时长决定截断长度（短条写不下就少写）
    function barTitle(r) {
      const s = _hhmm(r.start_at), e = _hhmm(r.end_at);
      const dur = e > s ? e - s : 1;
      const t = String(r.title || '');
      const maxLen = dur >= 2.5 ? 14 : (dur >= 1.5 ? 9 : 6);
      return t.length > maxLen ? t.slice(0, maxLen) + '…' : t;
    }

    // Y 轴标签：每天第一行带日期，其余只写时间区间
    const yLabels = rows.map((r, i) => {
      const first = dayStarts.indexOf(i) >= 0;
      const dl = r.day_label || ('第' + r.day + '天');
      return first ? `${dl} ${r.start_at || ''}` : `　${r.start_at || ''}`;
    });

    // ★ ④ markLine：每天起点一条竖虚线 + 「第N天」标签
    const dayLines = dayStarts.filter(i => i > 0).map((i) => {
      const r = rows[i];
      return { xAxis: _hhmm(r.start_at), label: { formatter: r.day_label || ('第' + r.day + '天') } };
    });

    const inst = chartInit(el, {
      grid: grid({ top: LEGEND_TOP, right: 8 }),
      tooltip: {
        trigger: 'item',
        formatter: (p) => {
          const r = rows[p.dataIndex];
          return `<b>${r.title || ''}</b><br/>${r.day_label || ('第' + r.day + '天')} ` +
                 `${r.start_at || ''}-${r.end_at || ''}<br/>${r.category || ''}` +
                 (r.cost ? `<br/>花费 ¥${r.cost}` : '') +
                 (r.drive_min ? `<br/>车程 ${r.drive_min} 分钟` : '');
        },
      },
      legend: legend({ data: cats, top: 0, itemGap: 12 }),
      xAxis: {
        type: 'value', min: 0, max: 24,
        axisLabel: axisLabel({ fontSize: 9.5, formatter: (v) => v + ':00' }),
        splitLine: { show: true },
      },
      yAxis: {
        type: 'category',
        data: yLabels,
        inverse: true,
        // ★ ② 标签不再堆叠：行高撑开后天然不重叠；
        //   interval:0 强制每行都显示（默认 auto 会隔行隐藏）
        axisLabel: axisLabel({ fontSize: 9.5, interval: 0, margin: 8 }),
      },
      series: [{
        type: 'bar',
        // ★★ 2026-12-06 **真正的堆叠根因**：
        //   旧写法 value:[start, dur]（二维）在「y=category + x=value」下，
        //   ECharts 5.5 把第二维当 **y 维度值**（1.5 这种小数不是合法
        //   category 索引）→ 所有 bar 落到同一行 → 标签全挤在一起。
        //   （实测：不带 encode 的最小复现，3 条 bar 的 layout.y 全是 253.9）
        //   修法：value=[start, end, rowIdx] + encode:{x:[0,1], y:2}
        //   —— x 取区间两维，y 取行号（第三维）。实测三条 bar 的 y
        //   分别落在 74 / 163.9 / 253.9，各行其道。
        encode: { x: [0, 1], y: 2 },
        data: rows.map((r, ri) => {
          const s = _hhmm(r.start_at);
          const e0 = _hhmm(r.end_at);
          const e = e0 > s ? e0 : s + 1;
          const cat = r.category || '其他';
          return {
            value: [Math.max(0, Math.min(24, s)),
                    Math.max(s + 0.3, Math.min(24, e)), ri],
            name: cat,
            itemStyle: { color: toneOf(cat), borderRadius: 0 },
          };
        }),
        barMaxWidth: 16,
        barCategoryGap: '38%',
        label: {
          show: true, position: 'insideLeft', fontSize: 9,
          color: 'var(--ui-text-inv)',
          formatter: (p) => barTitle(rows[p.dataIndex]),
        },
        // ★ ③ 重叠保护：画完互相叠的标签直接隐藏（tooltip 兜底全名）
        labelLayout: { hideOverlap: true },
        // ★ ④ 天分隔线挂在第一条系列上
        markLine: dayLines.length ? {
          symbol: 'none',
          silent: true,
          lineStyle: { color: 'var(--ui-line-2)', type: 'dashed', width: 1 },
          // ★ 标签放「起点上方」—— 放终点（insideEndTop）会压到下一行的
          //   条内标题（实测 11px 重叠）。y 轴是 inverse，起点在左。
          label: { fontSize: 9, color: 'var(--ui-text-3)', position: 'start' },
          data: dayLines,
        } : undefined,
      }],
    });
    // ★ 容器高度变了 → 让实例按新尺寸重排
    if (inst && typeof inst.resize === 'function') {
      requestAnimationFrame(() => { try { inst.resize(); } catch (e) { /* ignore */ } });
    }
    return inst;
  }

  function _hhmm(s) {
    const t = String(s || '');
    if (t.length < 5) return 0;
    const p = t.split(':');
    const h = parseInt(p[0], 10);
    const m = parseInt(p[1] || '0', 10);
    if (isNaN(h)) return 0;
    return h + (m || 0) / 60;
  }

  /* ================================================================
     2. 费用构成饼图
     ================================================================ */
  function costPie(el, timeline, opts) {
    if (!global.V5Chart) return;
    const rows = timeline || [];
    const byCat = {};
    for (const r of rows) {
      const c = r.category || '其他';
      byCat[c] = (byCat[c] || 0) + (Number(r.cost) || 0);
    }
    const data = Object.keys(byCat)
      .filter(c => byCat[c] > 0)
      .map(c => ({
        name: c, value: Math.round(byCat[c]),
        itemStyle: { color: toneOf(c) },
      }));
    if (!data.length) {
      global.V5Chart.showEmpty(el, opts?.empty || '这条行程还没有花费');
      return null;
    }
    const rr = Math.max(40, Math.min(((el && el.clientHeight) || 260) * 0.44, 130));
    chartInit(el, {
      tooltip: {
        trigger: 'item',
        formatter: (p) => `${p.name}<br/>¥${p.value}（${p.percent}%）`,
      },
      legend: legend({ orient: 'vertical', right: 4, top: 'middle', itemGap: 9 }),
      series: [{
        type: 'pie',
        // ★ 像素半径 → 环做满框线
        radius: [Math.round(rr * 0.62), rr],
        center: ['38%', '50%'],
        // 扁平：无圆角、无边框、无阴影
        itemStyle: { borderRadius: 0, borderWidth: 0 },
        label: { show: false },
        labelLine: { show: false },
        emphasis: { scale: false, scaleSize: 0 },
        data,
      }],
    });
  }

  /* ================================================================
     3. 品类时间配比雷达
     ================================================================ */
  function categoryRadar(el, timeline, opts) {
    if (!global.V5Chart) return;
    const rows = timeline || [];
    if (!rows.length) {
      global.V5Chart.showEmpty(el, opts?.empty || '还没有行程安排');
      return null;
    }
    // 每个品类占的总时长（小时）
    const cats = [...new Set(rows.map(r => r.category || '其他'))];
    const byCat = {};
    for (const r of rows) {
      const c = r.category || '其他';
      const s = _hhmm(r.start_at);
      const e = _hhmm(r.end_at);
      const dur = e > s ? e - s : 1;
      byCat[c] = (byCat[c] || 0) + dur;
    }
    const values = cats.map(c => Math.round((byCat[c] || 0) * 10) / 10);
    const maxV = Math.max(...values, 1);

    chartInit(el, {
      tooltip: { trigger: 'item' },
      radar: {
        indicator: cats.map(c => ({ name: c, max: maxV * 1.2 })),
        // ★ 像素半径 → 雷达铺满框线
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
        data: [{ value: values, name: '时间配比', symbolSize: 4 }],
        lineStyle: { width: 2, color: 'var(--ui-accent)' },
        itemStyle: { color: 'var(--ui-accent)' },
        areaStyle: { opacity: .18, color: 'var(--ui-accent)' },
      }],
    });
  }

  /* ================================================================
     4. 同行人偏好对比雷达（叠加）
     ================================================================ */
  function preferenceRadar(el, profiles, opts) {
    if (!global.V5Chart) return;
    const rows = profiles || [];
    if (!rows.length) {
      global.V5Chart.showEmpty(el, opts?.empty || '还没有同行人偏好数据');
      return null;
    }
    // 维度取所有人偏好的并集
    const dims = [...new Set(rows.flatMap(p => (p.prefs || []).map(x => x.category)))];
    if (!dims.length) {
      global.V5Chart.showEmpty(el, opts?.empty || '还没有同行人偏好数据');
      return null;
    }
    const maxV = Math.max(...rows.flatMap(p => (p.prefs || []).map(x => Number(x.score) || 0)), 1);

    chartInit(el, {
      tooltip: { trigger: 'item' },
      legend: legend({ data: rows.map(r => r.name), top: 0, itemGap: 12 }),
      radar: {
        indicator: dims.map(d => ({ name: d, max: maxV * 1.15 })),
        // ★ 像素半径 → 雷达铺满框线
        radius: Math.max(46, Math.min(((el && el.clientHeight) || 320) * 0.36, 150)),
        center: ['50%', '54%'],
        axisName: { fontSize: 10, color: 'var(--ui-text-2)' },
        splitLine: { lineStyle: { color: 'var(--ui-line)', width: 1 } },
        axisLine: { lineStyle: { color: 'var(--ui-line)', width: 1 } },
        splitArea: { areaStyle: { color: ['transparent', 'var(--ui-line)'] } },
      },
      series: rows.map((p, i) => {
        const map = {};
        for (const x of (p.prefs || [])) map[x.category] = Number(x.score) || 0;
        return {
          name: p.name, type: 'radar',
          data: [{ value: dims.map(d => map[d] || 0), name: p.name, symbolSize: 3 }],
          lineStyle: { width: 2 },
          itemStyle: { color: 'var(--ui-accent)' },
          areaStyle: { opacity: .10 },
        };
      }),
    });
  }

  /* ================================================================
     5. 地点散点图（距离 × 花费，气泡 = 评分）
     —— 种子库没有经纬度时也能看：横轴距离、纵轴人均花费
     ================================================================ */
  function placeScatter(el, places, opts) {
    if (!global.V5Chart) return;
    const rows = places || [];
    if (!rows.length) {
      global.V5Chart.showEmpty(el, opts?.empty || '地点库还是空的');
      return null;
    }
    const cats = [...new Set(rows.map(p => p.category || '其他'))];

    chartInit(el, {
      grid: grid({ top: LEGEND_TOP }),
      tooltip: {
        trigger: 'item',
        formatter: (p) => {
          const r = rows[p.dataIndex];
          return `<b>${r.name || ''}</b><br/>${r.category || ''}` +
                 (r.distance_km ? `<br/>车程 ${r.distance_km} km` : '') +
                 (r.drive_min ? ` · ${r.drive_min} 分钟` : '') +
                 (r.avg_cost ? `<br/>人均 ¥${r.avg_cost}` : ' · 免费') +
                 (r.score ? `<br/>评分 ${r.score}` : '');
        },
      },
      legend: legend({ data: cats, top: 0, itemGap: 11 }),
      xAxis: {
        type: 'value', scale: true, name: '距离 km', nameTextStyle: nameStyle({ fontSize: 9.5 }),
        axisLabel: axisLabel({ fontSize: 9.5 }),
      },
      yAxis: {
        type: 'value', scale: true, name: '人均 ¥', nameTextStyle: nameStyle({ fontSize: 9.5 }),
        axisLabel: axisLabel({ fontSize: 9.5 }),
      },
      series: cats.map((c) => ({
        name: c, type: 'scatter',
        data: rows.filter(r => (r.category || '其他') === c).map(r => ({
          value: [Number(r.distance_km || 0), Number(r.avg_cost || 0)],
          name: r.name,
          symbolSize: Math.max(9, Math.min(24, (Number(r.score) || 4) * 4)),
        })),
        // 扁平：散点无阴影
        itemStyle: { color: toneOf(c), opacity: .85 },
        emphasis: { itemStyle: { opacity: 1, borderWidth: 0 } },
      })),
    });
  }

  /* ================================================================
     5b. 真实经纬度散点（有坐标时才用）
     ================================================================ */
  function geoScatter(el, places, opts) {
    if (!global.V5Chart) return;
    const rows = (places || []).filter(p => Number(p.lat) && Number(p.lng));
    if (!rows.length) {
      global.V5Chart.showEmpty(el, opts?.empty || '这些地点还没有经纬度信息');
      return null;
    }
    const cats = [...new Set(rows.map(p => p.category || '其他'))];
    chartInit(el, {
      grid: grid({ top: LEGEND_TOP }),
      tooltip: {
        trigger: 'item',
        formatter: (p) => {
          const r = rows[p.dataIndex];
          return `<b>${r.name || ''}</b><br/>${r.category || ''}` +
                 (r.score ? `<br/>评分 ${r.score}` : '');
        },
      },
      legend: legend({ data: cats, top: 0, itemGap: 12 }),
      xAxis: { type: 'value', scale: true, name: '经度', nameTextStyle: nameStyle({ fontSize: 9.5 }), axisLabel: axisLabel({ fontSize: 9.5 }) },
      yAxis: { type: 'value', scale: true, name: '纬度', nameTextStyle: nameStyle({ fontSize: 9.5 }), axisLabel: axisLabel({ fontSize: 9.5 }) },
      series: cats.map((c) => ({
        name: c, type: 'scatter',
        data: rows.filter(r => (r.category || '其他') === c).map(r => ({
          value: [Number(r.lng), Number(r.lat)], name: r.name,
          symbolSize: Math.max(9, Math.min(26, (Number(r.score) || 4) * 4)),
        })),
        // 扁平：散点无阴影
        itemStyle: { color: toneOf(c), opacity: .85 },
      })),
    });
  }

  /* ================================================================
     6. 天气曲线（温度 + 降水概率）
     ================================================================ */
  function weatherChart(el, days, opts) {
    if (!global.V5Chart) return;
    const rows = days || [];
    if (!rows.length) {
      global.V5Chart.showEmpty(el, opts?.empty || '拿不到天气数据');
      return null;
    }
    chartInit(el, {
      grid: grid({ top: LEGEND_TOP }),
      tooltip: { trigger: 'axis' },
      legend: legend({ data: ['最高温', '最低温', '降水概率'], top: 0, itemGap: 12 }),
      xAxis: {
        type: 'category',
        data: rows.map(d => `${d.date.slice(5)} ${d.weekday || ''}`),
        axisLabel: axisLabel({ fontSize: 9.5 }),
      },
      yAxis: [
        { type: 'value', name: '°C', nameTextStyle: nameStyle({ fontSize: 9.5 }), axisLabel: axisLabel({ fontSize: 9.5 }) },
        { type: 'value', name: '%', nameTextStyle: nameStyle({ fontSize: 9.5 }), axisLabel: axisLabel({ fontSize: 9.5 }), max: 100, splitLine: { show: false } },
      ],
      series: [
        { name: '最高温', type: 'line', data: rows.map(d => d.t_max), smooth: .3, symbolSize: 6,
          lineStyle: { width: 2, color: 'var(--ui-err)' }, itemStyle: { color: 'var(--ui-err)' } },
        { name: '最低温', type: 'line', data: rows.map(d => d.t_min), smooth: .3, symbolSize: 6,
          lineStyle: { width: 2, color: 'var(--ui-info)' }, itemStyle: { color: 'var(--ui-info)' } },
        { name: '降水概率', type: 'bar', yAxisIndex: 1, data: rows.map(d => d.rain_prob || 0),
          barMaxWidth: 16,
          // 扁平：无圆角、无阴影
          itemStyle: { color: 'var(--ui-accent-soft)', borderRadius: 0 },
          label: label({ show: true, position: 'top', fontSize: 9, formatter: (p) => p.value + '%' }) },
      ],
    });
  }

  global.V5Travel = {
    itineraryGantt, costPie, categoryRadar, preferenceRadar,
    placeScatter, geoScatter, weatherChart,
    toneOf, CAT_TONE, _hhmm,
  };
})(window);
