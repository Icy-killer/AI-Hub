/* ============================================================
   家庭理财 · 图表
   —— 六大类资产配置 / 收支趋势 / 净资产曲线 / 预算执行 / 偏离雷达
   —— 配色全部走令牌（由 v5-chart.js 统一注入）
   ============================================================ */
(function (global) {
  'use strict';

  /* ================================================================
     ★ 2026-12-03 扁平化 + 满框线 + 文字令牌（chart-fix-a）
     ------------------------------------------------------------
     用户原话：
     > 「把整个工作台的图表都换成扁平风格的……图表做满整个框线
     >  （注意文字颜色和图表颜色，文字要清晰可见）；另外不需要光晕了」

     ★ 三条硬规则（模块自己的 option 必须遵守）：
       ① **grid 贴边 + containLabel: true**
          → 边距只留 4~6px，ECharts 自己按 containLabel 给轴文字留位。
            如果自己写 `left: 52` 这种大边距，containLabel 会在这个边距
            **里面**再留一次 → 绘图区被压掉一大块，「做满框线」就废了。
       ② **文字一律用「文字版」令牌**
          → 轴文字 / 图例文字 / 数据标签文字用 var(--ui-text) / var(--ui-text-2)
            / var(--chart-text-N)，**不要用系列色**（浅底上会瞎）。
       ③ **不写 shadowBlur / shadowColor / effectShadow / 大圆角**
          → 光晕一律不留。
     ================================================================ */

  /** 满框线网格：贴边 + containLabel（图例占位由 top 单独给） */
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

  /** 顶部图例占位：图例在 top:0 → grid.top 必须让出图例高度 */
  const LEGEND_TOP = 26;

  /** 坐标轴文字：统一用「文字版」令牌 */
  function axisLabel(o) {
    return Object.assign({ color: 'var(--ui-text-2)', fontSize: 10.5 }, o || {});
  }

  /** 轴名称文字 */
  function nameStyle(o) {
    return Object.assign({ color: 'var(--ui-text-2)', fontSize: 10.5 }, o || {});
  }

  /** 图例：文字用「文字版」令牌，不带阴影 */
  function legend(o) {
    return Object.assign({
      textStyle: { color: 'var(--ui-text-2)', fontSize: 11 },
      itemWidth: 10, itemHeight: 10,
      inactiveColor: 'var(--ui-text-4)',
    }, o || {});
  }

  /** 数据标签文字：文字版令牌 + 无阴影 */
  function label(o) {
    return Object.assign({ color: 'var(--ui-text-2)', fontSize: 10 }, o || {});
  }

  /**
   * 环形图「做满框线」用的像素半径。
   * ★ 为什么不用百分比：
   *   ECharts 的 pie radius 百分比是相对 **min(宽, 高)/2**。
   *   卡片是宽扁的（如 640×260），100% 也只有 130px 半径 →
   *   环直径 260px，两侧各空 190px → 看起来根本没「做满」。
   *   ⇒ 改成按**容器高度**算的像素半径，环就能顶到卡片上下边。
   * @param reserveBottom 底部要留给图例/标题的像素
   */
  function ringRadius(el, reserveBottom) {
    const h = (el && el.clientHeight) || 260;
    const res = reserveBottom == null ? 26 : reserveBottom;
    const r = Math.max(36, Math.min(h * 0.44, (h - res) / 2));
    return {
      outer: Math.round(r),
      inner: Math.round(r * 0.62),
    };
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

  /** 六大类资产的固定配色顺序（令牌色） */
  const CAT_ORDER = ['现金', '债券', '基金', '股市', '黄金', '外汇'];

  /** 类别 → 令牌色下标 */
  const CAT_IDX = {
    '现金': 0, '债券': 1, '基金': 2, '股市': 3, '黄金': 4, '外汇': 5,
  };

  /* ================================================================
     1. 资产配置环形图
     ================================================================ */
  function allocationDonut(el, byCategory, total, opts) {
    if (!global.V5Chart) return;
    opts = opts || {};
    const order = opts.order || CAT_ORDER;
    const data = [];
    for (const c of order) {
      const amt = Number(byCategory?.[c] || 0);
      if (amt > 0) {
        data.push({
          name: c,
          value: Math.round(amt * 100) / 100,
          __colorIdx: CAT_IDX[c] != null ? CAT_IDX[c] : data.length,
        });
      }
    }
    if (!data.length) {
      global.V5Chart.showEmpty(el, opts.empty || '还没有资产记录<br>在资产池里录入金额后这里就有图了');
      return null;
    }
    const R = ringRadius(el);
    chartInit(el, {
      tooltip: {
        trigger: 'item',
        formatter: (p) => `${p.name}<br/>${money(p.value)} 元（${p.percent}%）`,
      },
      // ★ 图例放**底部**横排 → 环可以居中且画得更大
      //   （原来图例在右侧竖排，环被挤到 38% 位置，左边空 128px）
      legend: legend({
        orient: 'horizontal', left: 'center', bottom: 0,
        itemGap: 10,
      }),
      series: [{
        type: 'pie',
        // ★ 像素半径 → 环能顶到卡片上下边（原来 50%~76% 两侧空 131px）
        radius: [R.inner, R.outer],
        center: ['50%', '46%'],
        avoidLabelOverlap: true,
        // 扁平：不要圆角、不要边框、不要阴影
        itemStyle: { borderRadius: 0, borderWidth: 0 },
        label: { show: false },
        labelLine: { show: false },
        emphasis: { scale: false, scaleSize: 0 },
        data,
      }],
    });
  }

  /* ================================================================
     2. 月度收支柱状图 + 趋势线
     ================================================================ */
  function incomeExpenseBars(el, months, opts) {
    if (!global.V5Chart) return;
    const rows = months || [];
    if (!rows.length) {
      global.V5Chart.showEmpty(el, opts?.empty || '还没有收支记录');
    return null;
    }
    const labels = rows.map(r => r.month);
    const inc = rows.map(r => Number(r.income || 0));
    const exp = rows.map(r => Number(r.expense || 0));
    const net = rows.map((r, i) => inc[i] - exp[i]);

    chartInit(el, {
      grid: grid({ top: LEGEND_TOP }),
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
      },
      legend: legend({ data: ['收入', '支出', '净结余'], top: 0, itemGap: 14 }),
      xAxis: {
        type: 'category',
        data: labels,
        axisLabel: axisLabel({ fontSize: 9.5, interval: 0 }),
      },
      yAxis: [
        { type: 'value', name: '元', nameTextStyle: nameStyle({ fontSize: 9.5 }), axisLabel: axisLabel({ fontSize: 9.5 }) },
        { type: 'value', name: '净结余', nameTextStyle: nameStyle({ fontSize: 9.5 }), axisLabel: axisLabel({ fontSize: 9.5 }), splitLine: { show: false } },
      ],
      series: [
        { name: '收入', type: 'bar', data: inc, barMaxWidth: 16, itemStyle: { borderRadius: 0 } },
        { name: '支出', type: 'bar', data: exp, barMaxWidth: 16, itemStyle: { borderRadius: 0 } },
        {
          name: '净结余', type: 'line', yAxisIndex: 1, data: net,
          smooth: .3, symbol: 'circle', symbolSize: 5,
          lineStyle: { width: 2 },
        },
      ],
    });
  }

  /* ================================================================
     3. 净资产累计曲线（面积图）
     ================================================================ */
  function netWorthLine(el, points, opts) {
    if (!global.V5Chart) return;
    const rows = points || [];
    if (rows.length < 2) {
      global.V5Chart.showEmpty(el, opts?.empty || '需要至少两个时间点才能画出曲线');
    return null;
    }
    const labels = rows.map(p => p.date);
    const vals = rows.map(p => Number(p.value || 0));

    chartInit(el, {
      grid: grid({ top: 8 }),
      tooltip: {
        trigger: 'axis',
        formatter: (ps) => {
          const p = ps[0];
          return `${p.axisValue}<br/>净资产：${money(p.data)} 元`;
        },
      },
      xAxis: { type: 'category', data: labels, boundaryGap: false, axisLabel: axisLabel({ fontSize: 9.5 }) },
      yAxis: {
        type: 'value', scale: true,
        axisLabel: axisLabel({ fontSize: 9.5, formatter: (v) => (Math.abs(v) >= 10000 ? (v / 10000).toFixed(0) + '万' : v) }),
      },
      series: [{
        type: 'line', data: vals, smooth: .28,
        symbol: 'none',
        lineStyle: { width: 2.4 },
        // 扁平：面积用**实色 + 透明度**，不要渐变
        areaStyle: { opacity: .14 },
      }],
    });
  }

  /* ================================================================
     4. 预算执行横向条形图
     ================================================================ */
  function budgetBars(el, rows, opts) {
    if (!global.V5Chart) return;
    const data = (rows || []).filter(r => Number(r.budget || 0) > 0 || Number(r.actual || 0) > 0);
    if (!data.length) {
      global.V5Chart.showEmpty(el, opts?.empty || '还没有预算数据');
    return null;
    }
    // 取最大的一个作为坐标轴上限
    const max = Math.max(...data.map(r => Math.max(Number(r.budget || 0), Number(r.actual || 0)))) || 1;

    chartInit(el, {
      grid: grid({ top: LEGEND_TOP, right: 44 }),
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        formatter: (ps) => {
          const r = data[ps[0].dataIndex];
          return `${r.category}<br/>预算 ${money(r.budget)} 元<br/>实际 ${money(r.actual)} 元` +
                 (r.over > 0 ? `<br/><span style="color:#F08A7C">超支 ${money(r.over)} 元</span>` : '');
        },
      },
      legend: legend({ data: ['预算', '实际'], top: 0, itemGap: 14 }),
      xAxis: {
        type: 'value', max: max * 1.15,
        axisLabel: axisLabel({ fontSize: 9.5, formatter: (v) => (v >= 10000 ? (v / 10000).toFixed(1) + '万' : v) }),
      },
      yAxis: {
        type: 'category',
        data: data.map(r => r.category).reverse(),
        axisLabel: axisLabel({ fontSize: 10.5 }),
      },
      series: [
        {
          name: '预算', type: 'bar', barMaxWidth: 9,
          data: data.map(r => Number(r.budget || 0)).reverse(),
          itemStyle: { borderRadius: 0, opacity: .5 },
        },
        {
          name: '实际', type: 'bar', barMaxWidth: 9,
          data: data.map(r => {
            const v = Number(r.actual || 0);
            return { value: v, itemStyle: { color: r.over > 0 ? 'var(--ui-err)' : 'var(--ui-accent)' } };
          }).reverse(),
          itemStyle: { borderRadius: 0 },
          label: label({
            show: true, position: 'right', fontSize: 9.5,
            formatter: (p) => money(p.value),
          }),
        },
      ],
    });
  }

  /* ================================================================
     5. 资产再平衡偏离度雷达
     ================================================================ */
  function driftRadar(el, rows, opts) {
    if (!global.V5Chart) return;
    const data = (rows || []).filter(r => r.category);
    if (!data.length) {
      global.V5Chart.showEmpty(el, opts?.empty || '还没有配置数据');
    return null;
    }
    const labels = data.map(r => r.label || r.category);
    const cur = data.map(r => Number(r.current_pct || 0));
    const tgt = data.map(r => Number(r.target_pct || 0));

    chartInit(el, {
      tooltip: {
        trigger: 'item',
        formatter: (ps) => {
          const i = ps[0].dataIndex;
          const r = data[i];
          return `${r.label || r.category}<br/>当前 ${r.current_pct}%<br/>目标 ${r.target_pct}%` +
                 `<br/>偏离 ${r.drift > 0 ? '+' : ''}${r.drift}%（${r.action}）`;
        },
      },
      legend: legend({ data: ['当前配置', '目标配比'], top: 0, itemGap: 14 }),
      radar: {
        indicator: labels.map(l => ({ name: l, max: Math.max(60, ...cur, ...tgt) * 1.15 })),
        // ★ 像素半径 → 雷达铺满框线（原来 64% 只用到 min(w,h)/2 的 64%，两侧各空 108px）
        radius: Math.max(50, Math.min(((el && el.clientHeight) || 320) * 0.40, 160)),
        center: ['50%', '58%'],
        // ★ 雷达轴名是**文字** → 必须用「文字版」令牌，不能用系列色
        axisName: { fontSize: 10.5, color: 'var(--ui-text-2)' },
        splitLine: { lineStyle: { color: 'var(--ui-line)', width: 1 } },
        axisLine: { lineStyle: { color: 'var(--ui-line)', width: 1 } },
        splitArea: { areaStyle: { color: ['transparent', 'var(--ui-line)'] } },
      },
      series: [
        {
          name: '当前配置', type: 'radar',
          data: [{ value: cur, name: '当前配置', symbolSize: 4 }],
          lineStyle: { width: 2, color: 'var(--ui-err)' },
          itemStyle: { color: 'var(--ui-err)' },
          areaStyle: { opacity: .18, color: 'var(--ui-err)' },
        },
        {
          name: '目标配比', type: 'radar',
          data: [{ value: tgt, name: '目标配比', symbolSize: 4 }],
          lineStyle: { width: 2, type: 'dashed', color: 'var(--ui-ok)' },
          itemStyle: { color: 'var(--ui-ok)' },
          areaStyle: { opacity: .10, color: 'var(--ui-ok)' },
        },
      ],
    });
  }

  /* ================================================================
     6. 沉淀计划阶梯（年度目标 vs 实际）
     ================================================================ */
  function savingsLadder(el, plan, opts) {
    if (!global.V5Chart) return;
    const rows = plan || [];
    if (!rows.length) {
      global.V5Chart.showEmpty(el, opts?.empty || '还没有沉淀计划');
    return null;
    }
    const labels = rows.map(r => r.label || r.category);
    const gap = rows.map(r => Math.abs(Number(r.gap || 0)));
    const share = rows.map(r => Number(r.share || 0));

    chartInit(el, {
      grid: grid({ top: LEGEND_TOP, right: 44 }),
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
      },
      legend: legend({ data: ['当前占比', '待补金额'], top: 0, itemGap: 14 }),
      xAxis: { type: 'category', data: labels, axisLabel: axisLabel({ fontSize: 9.5, interval: 0 }) },
      yAxis: [
        { type: 'value', name: '%', nameTextStyle: nameStyle({ fontSize: 9.5 }), axisLabel: axisLabel({ fontSize: 9.5 }) },
        { type: 'value', name: '元', nameTextStyle: nameStyle({ fontSize: 9.5 }), axisLabel: axisLabel({ fontSize: 9.5, formatter: (v) => (v >= 10000 ? (v / 10000).toFixed(0) + '万' : v) }), splitLine: { show: false } },
      ],
      series: [
        {
          name: '当前占比', type: 'bar', data: share, barMaxWidth: 20,
          itemStyle: { borderRadius: 0 },
          label: label({ show: true, position: 'top', fontSize: 9.5, formatter: (p) => p.value + '%' }),
        },
        {
          name: '待补金额', type: 'line', yAxisIndex: 1, data: gap,
          smooth: .3, symbol: 'circle', symbolSize: 5, lineStyle: { width: 2 },
        },
      ],
    });
  }

  /* ---------- 工具 ---------- */
  function money(n) {
    const v = Math.round(Number(n || 0));
    return '¥' + v.toLocaleString('zh-CN');
  }

  global.V5Fin = {
    allocationDonut, incomeExpenseBars, netWorthLine,
    budgetBars, driftRadar, savingsLadder,
    CAT_ORDER, CAT_IDX, money,
  };
})(window);
