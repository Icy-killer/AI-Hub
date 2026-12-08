/**
 * 📐 tq-flat.js —— 图表扁平化 + 满框线 + 文字令牌（trading 独立前端）
 *
 * ★ 为什么 trading 需要自己一份：
 *   trading 是独立前端，**不加载** hub/web/v5-chart.js（共享层），
 *   所以共享层的 flatAndFill() 在这里用不上 → 本文件提供等价实现。
 *
 * 做的事（与共享层 flatAndFill 保持一致）：
 *   ① 网格做满框线：grid 边距压到最小 + containLabel: true（轴文字不被裁）
 *   ② 文字用「文字版」令牌：轴/图例/数据标签 → --ui-text / --ui-text-2 / --ui-text-3
 *      （**绝不用系列色当文字色** —— 浅色主题下会瞎）
 *   ③ 去光晕：shadowBlur / shadowColor / shadowOffset* / effectShadow / text-shadow 全删
 *   ④ 去渐变：areaStyle 渐变 → 实色；radar splitArea 交替底色 → 单色
 *
 * 用法：
 *   const opt = TQFlat.flatAndFill(rawOption);
 *   chart.setOption(opt, true);
 */
(function () {
  const TQFlat = window.TQFlat = window.TQFlat || {};

  // ---------- 令牌解析（CSS 变量 → 具体颜色，canvas 不认 var()） ----------
  let _probe = null;
  function resolveColor(name, fallback) {
    let raw = '';
    try {
      raw = getComputedStyle(document.documentElement).getPropertyValue(name) || '';
    } catch (e) { raw = ''; }
    raw = String(raw).trim();
    if (!raw) return fallback || '#888';
    if (raw.charAt(0) === '#' || /^(rgb|hsl)/i.test(raw)) return raw;
    if (! _probe) {
      _probe = document.createElement('span');
      _probe.style.cssText = 'position:absolute;left:-9999px;top:0;width:1px;height:1px;pointer-events:none;';
      document.body.appendChild(_probe);
    }
    _probe.style.color = '';
    _probe.style.color = raw;
    const c = getComputedStyle(_probe).color;
    return c || fallback || '#888';
  }

  /** 当前主题下的「文字版」令牌集合 */
  function tokens() {
    return {
      text:  resolveColor('--ui-text', '#16202A'),
      text2: resolveColor('--ui-text-2', '#3D4A56'),
      text3: resolveColor('--ui-text-3', '#55636F'),
      text4: resolveColor('--ui-text-4', '#5F6B76'),
      line:  resolveColor('--ui-line', '#E5E6EB'),
      line2: resolveColor('--ui-line-2', '#EEF0F3'),
      // trading 自有的文字版语义令牌（明暗双版，tq-style.css 里定义）
      blue:  resolveColor('--blue-text', '#0B6E4A'),
      red:   resolveColor('--red-text', '#A8321F'),
      green: resolveColor('--green-text', '#1B7A52'),
      amber: resolveColor('--amber-text', '#8A5E12'),
      surface: resolveColor('--ui-surface-solid', '#FFFFFF'),
    };
  }

  // ---------- 通用工具 ----------
  function isObj(v) { return v && typeof v === 'object'; }

  /**
   * 递归清掉所有阴影/光晕字段
   * ★ 用「置 0」而不是「删键」：ECharts 在**没设值**时会用它的默认值
   *   （tooltip 默认 shadowBlur:10 / shadowColor:rgba(0,0,0,.2)）→ 删键等于恢复默认阴影。
   *   置 0 才是真的「没有阴影」。
   */
  function stripShadow(node, depth) {
    if (!isObj(node) || depth > 12) return;
    for (const key of Object.keys(node)) {
      const v = node[key];
      if (!isObj(v)) continue;
      if (key === 'shadowBlur') { node[key] = 0; continue; }
      if (key === 'shadowColor') { node[key] = 'rgba(0,0,0,0)'; continue; }
      if (key === 'shadowOffsetX' || key === 'shadowOffsetY') { node[key] = 0; continue; }
      stripShadow(v, depth + 1);
    }
  }

  /** 递归删掉 text-shadow（ECharts 里少见，但 itemStyle 可能带） */
  function stripTextShadow(node, depth) {
    if (!isObj(node) || depth > 12) return;
    for (const key of Object.keys(node)) {
      const v = node[key];
      if (!isObj(v)) continue;
      if (key === 'textShadow' || key === 'textShadowColor' ||
          key === 'textShadowBlur' || key === 'textShadowOffsetX' ||
          key === 'textShadowOffsetY') {
        delete node[key];
        continue;
      }
      stripTextShadow(v, depth + 1);
    }
  }

  /** 把渐变对象换成实色（取中段 colorStop） */
  function flattenGradient(c) {
    if (!isObj(c)) return c;
    if (Array.isArray(c.colorStops) && c.colorStops.length) {
      const mid = c.colorStops[Math.floor(c.colorStops.length / 2)];
      if (mid && mid.color) return mid.color;
    }
    return c;
  }

  /** rgba(...) → 去掉 alpha 的实色（面积图要实色，不要半透明叠色） */
  function opaque(c) {
    if (typeof c !== 'string') return c;
    const m = c.match(/^rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*(?:,\s*([\d.]+)\s*)?\)$/i);
    if (!m) return c;
    const r = Math.round(+m[1]), g = Math.round(+m[2]), b = Math.round(+m[3]);
    return `rgb(${r},${g},${b})`;
  }

  /**
   * 主入口：把一份 ECharts option 改造成「扁平 + 满框线 + 文字令牌」版
   * @param {object} opt 原始 option
   * @param {object} [tk] 令牌（不传则实时取）
   */
  TQFlat.flatAndFill = function (opt, tk) {
    if (!isObj(opt)) return opt;
    const t = tk || tokens();

    // ---- ① 网格做满框线 ----
    if (opt.grid) {
      const gs = Array.isArray(opt.grid) ? opt.grid : [opt.grid];
      gs.forEach(g => {
        if (!isObj(g)) return;
        g.containLabel = true;
        // ★ 多 grid 的图（K线/价格位置）用百分比定位 height/top，
        //   这时 left/right 压小即可，top/bottom 保留原定位
        const hasPct = (typeof g.top === 'string' && /%/.test(g.top)) ||
                       (typeof g.height === 'string' && /%/.test(g.height));
        if (g.left === undefined || g.left === 'auto') g.left = 4;
        if (g.right === undefined || g.right === 'auto') g.right = 4;
        if (!hasPct) {
          if (g.top === undefined || g.top === 'auto') g.top = 8;
          if (g.bottom === undefined || g.bottom === 'auto') g.bottom = 4;
        }
      });
    }

    // ---- ② 轴文字 / 轴线：文字令牌 + 扁平线 ----
    const fixAxis = (ax) => {
      if (!isObj(ax)) return;
      if (Array.isArray(ax)) { ax.forEach(fixAxis); return; }
      if (isObj(ax.axisLine)) {
        ax.axisLine.lineStyle = Object.assign({}, ax.axisLine.lineStyle, {
          color: ax.axisLine.lineStyle && ax.axisLine.lineStyle.color ? ax.axisLine.lineStyle.color : t.line,
          width: 1,
        });
      }
      if (isObj(ax.axisTick)) ax.axisTick.show = false;
      if (isObj(ax.splitLine)) {
        ax.splitLine.lineStyle = Object.assign({}, ax.splitLine.lineStyle, {
          width: 1,
          type: ax.splitLine.lineStyle && ax.splitLine.lineStyle.type ? ax.splitLine.lineStyle.type : [4, 4],
        });
      }
      if (isObj(ax.axisLabel)) {
        ax.axisLabel = Object.assign({}, ax.axisLabel, {
          color: t.text2,
          fontSize: ax.axisLabel.fontSize || 10,
        });
        delete ax.axisLabel.shadowBlur; delete ax.axisLabel.shadowColor;
      }
      if (isObj(ax.nameTextStyle)) {
        ax.nameTextStyle = Object.assign({}, ax.nameTextStyle, {
          color: t.text2,
        });
        delete ax.nameTextStyle.shadowBlur; delete ax.nameTextStyle.shadowColor;
      }
      // radar 的轴名
      if (isObj(ax.axisName)) {
        ax.axisName = Object.assign({}, ax.axisName, { color: t.text2 });
      }
    };
    fixAxis(opt.xAxis);
    fixAxis(opt.yAxis);

    // ---- ③ 图例文字 ----
    if (opt.legend) {
      const ls = Array.isArray(opt.legend) ? opt.legend : [opt.legend];
      ls.forEach(l => {
        if (!isObj(l)) return;
        l.textStyle = Object.assign({}, l.textStyle, {
          color: t.text2,
          fontSize: l.textStyle && l.textStyle.fontSize ? l.textStyle.fontSize : 10,
        });
        delete l.textStyle.shadowBlur; delete l.textStyle.shadowColor;
        if (isObj(l.itemStyle)) { delete l.itemStyle.shadowBlur; delete l.itemStyle.shadowColor; }
      });
    }

    // ---- ④ radar：交替底色 → 单色（扁平），去掉阴影 ----
    if (isObj(opt.radar)) {
      if (isObj(opt.radar.splitArea)) {
        opt.radar.splitArea.areaStyle = Object.assign({}, opt.radar.splitArea.areaStyle, {
          color: t.surface,
        });
      }
      if (isObj(opt.radar.axisLine)) {
        opt.radar.axisLine.lineStyle = Object.assign({}, opt.radar.axisLine.lineStyle, { width: 1 });
      }
      if (isObj(opt.radar.splitLine)) {
        opt.radar.splitLine.lineStyle = Object.assign({}, opt.radar.splitLine.lineStyle, { width: 1 });
      }
    }

    // ---- ⑤ tooltip：去 text-shadow，文字用令牌，背景跟主题 ----
    if (isObj(opt.tooltip)) {
      // ★ tooltip 文字色：**总是**用主题文字令牌。
      //   源码里硬编码的 '#1A1A1A' / '#666' 在暗色主题（底 #131C20）上只有 1.7~3:1，看不清。
      if (isObj(opt.tooltip.textStyle)) {
        opt.tooltip.textStyle = Object.assign({}, opt.tooltip.textStyle, {
          color: t.text,
        });
        delete opt.tooltip.textStyle.shadowBlur; delete opt.tooltip.textStyle.shadowColor;
      } else {
        opt.tooltip.textStyle = { color: t.text, fontSize: 12 };
      }
      // ★ ECharts **默认**给 tooltip 加阴影（shadowBlur:10 / shadowColor:rgba(0,0,0,.2)）
      //   → 显式清零，否则就是一层光晕
      opt.tooltip.shadowBlur = 0;
      opt.tooltip.shadowColor = 'rgba(0,0,0,0)';
      opt.tooltip.shadowOffsetX = 0;
      opt.tooltip.shadowOffsetY = 0;
      // 硬编码的白色 tooltip 底 → 跟主题（暗色主题下白底会瞎）
      // ★ 要同时匹配「rgba 白」和「纯白」——
      //   flatAndFill 会就地改写传进来的 option，第二次重画时已经是 '#FFFFFF'
      //   而不是 'rgba(255,255,255,.96)' → 只匹配前者会漏掉。
      if (typeof opt.tooltip.backgroundColor === 'string') {
        const bgStr = opt.tooltip.backgroundColor.trim();
        const isWhite = /rgba?\(255,\s*255,\s*255/.test(bgStr) ||
                        /^#f{3,6}$/i.test(bgStr) ||
                        /^white$/i.test(bgStr);
        if (isWhite) opt.tooltip.backgroundColor = t.surface;
      } else if (opt.tooltip.backgroundColor === undefined) {
        // 没设底色 → 显式用主题表面色（ECharts 默认白，暗色主题下会瞎）
        opt.tooltip.backgroundColor = t.surface;
      }
      if (typeof opt.tooltip.borderColor === 'string' &&
          /^#E5E6EB$/i.test(opt.tooltip.borderColor)) {
        opt.tooltip.borderColor = t.line;
      }
      // tooltip 容器不要阴影
      if (typeof opt.tooltip.extraCssText === 'string') {
        opt.tooltip.extraCssText = opt.tooltip.extraCssText
          .replace(/box-shadow:[^;]*;?/gi, '')
          .replace(/text-shadow:[^;]*;?/gi, '');
      }
    }

    // ---- ⑤b axisPointer：ECharts 默认给十字光标加了阴影（光晕）→ 清零 ----
    //   ★ 必须**同时**设顶层 option.axisPointer 和每个轴的 axis.axisPointer ——
    //     ECharts 会把两处合并，缺一处就用默认值（handle.shadowBlur:3）。
    const clearPointer = (ap) => {
      if (!isObj(ap)) return;
      ap.shadowBlur = 0;
      ap.shadowColor = 'rgba(0,0,0,0)';
      ap.shadowOffsetX = 0;
      ap.shadowOffsetY = 0;
      // ★ shadowStyle 不能删 —— 删了 ECharts 会补回默认（带一层淡影）
      ap.shadowStyle = Object.assign({}, ap.shadowStyle, { color: 'rgba(0,0,0,0)' });
      // ★ handle：ECharts 默认 handle.shadowBlur:3 / shadowColor:'#aaa'，
      //   虽然默认 show:false 不显示，但仍是「阴影」→ 显式置 0
      ap.handle = Object.assign({}, ap.handle, {
        shadowBlur: 0,
        shadowColor: 'rgba(0,0,0,0)',
        shadowOffsetX: 0,
        shadowOffsetY: 0,
      });
      ap.handle.shadowStyle = Object.assign({}, ap.handle.shadowStyle, { color: 'rgba(0,0,0,0)' });
    };
    // ★ 顶层 axisPointer：**总是**建一个并清零 ——
    //   ECharts 的 axisPointer 组件默认带 handle.shadowBlur:3 + shadowStyle 淡影，
    //   不显式覆盖就会用默认值（= 光晕）。
    if (!isObj(opt.axisPointer)) {
      opt.axisPointer = {};
    }
    {
      const aps = Array.isArray(opt.axisPointer) ? opt.axisPointer : [opt.axisPointer];
      aps.forEach(clearPointer);
      if (!Array.isArray(opt.axisPointer)) {
        // 保证 tooltip.axisPointer 也被清零（K线图的十字光标写在这里）
        if (isObj(opt.tooltip) && isObj(opt.tooltip.axisPointer)) {
          clearPointer(opt.tooltip.axisPointer);
        }
      }
    }
    // 轴级 axisPointer
    const fixAxisPointer = (ax) => {
      if (!isObj(ax)) return;
      if (Array.isArray(ax)) { ax.forEach(fixAxisPointer); return; }
      if (ax.axisPointer) {
        const aps = Array.isArray(ax.axisPointer) ? ax.axisPointer : [ax.axisPointer];
        aps.forEach(clearPointer);
      }
    };
    fixAxisPointer(opt.xAxis);
    fixAxisPointer(opt.yAxis);

    // ---- ⑤c radar 轴名：也用文字令牌 ----
    if (isObj(opt.radar) && isObj(opt.radar.axisName)) {
      opt.radar.axisName = Object.assign({}, opt.radar.axisName, { color: t.text2 });
    }

    // ---- ⑥ series：去渐变 / 去阴影 / 标签文字用令牌 ----
    if (Array.isArray(opt.series)) {
      opt.series.forEach(s => {
        if (!isObj(s)) return;
        // 面积图：渐变 → 实色；半透明 → 实色
        if (isObj(s.areaStyle)) {
          if (s.areaStyle.color !== undefined) {
            s.areaStyle.color = opaque(flattenGradient(s.areaStyle.color));
          }
          delete s.areaStyle.shadowBlur; delete s.areaStyle.shadowColor;
        }
        // 线 / 点
        if (isObj(s.lineStyle)) { delete s.lineStyle.shadowBlur; delete s.lineStyle.shadowColor; }
        if (isObj(s.itemStyle)) {
          if (s.itemStyle.color !== undefined && typeof s.itemStyle.color === 'object') {
            s.itemStyle.color = flattenGradient(s.itemStyle.color);
          }
          delete s.itemStyle.shadowBlur; delete s.itemStyle.shadowColor;
        }
        // 数据标签：文字用「文字版」令牌（不能用系列色）
        // ★ 调用方已经显式给了「文字版」颜色（常量或回调）时**保留** ——
        //   例如涨跌标签用 --red-text / --green-text（也是文字版令牌），
        //   强行覆盖成中性灰会丢掉涨跌语义。
        //   没给颜色时用中性文字令牌。
        if (isObj(s.label)) {
          if (s.label.color === undefined || s.label.color === null) {
            s.label.color = t.text2;
          }
          delete s.label.shadowBlur; delete s.label.shadowColor;
        }
        // markLine / markPoint 标签
        if (isObj(s.markLine) && isObj(s.markLine.label)) {
          s.markLine.label.color = t.text2;
        }
        if (isObj(s.markPoint) && isObj(s.markPoint.label)) {
          s.markPoint.label.color = t.text2;
        }
        if (isObj(s.emphasis)) {
          delete s.emphasis.shadowBlur; delete s.emphasis.shadowColor;
          if (isObj(s.emphasis.itemStyle)) { delete s.emphasis.itemStyle.shadowBlur; delete s.emphasis.itemStyle.shadowColor; }
        }
      });
    }

    // ---- ⑦ 全局去阴影 / 去文字阴影 ----
    stripShadow(opt, 0);
    stripTextShadow(opt, 0);

    return opt;
  };

  /**
   * 便捷：直接包一层 setOption
   * ★ 同时把 (chart, 原始 option) 记进登记表 ——
   *   主题切换（浅/暗）后文字令牌要重新解析，
   *   光靠 canvas 不重画是不会换色的 → 靠 themechange 事件重放一遍。
   */
  TQFlat.setOption = function (chart, opt) {
    if (!chart || !isObj(opt)) return;
    _reg.set(chart, opt);
    chart.setOption(TQFlat.flatAndFill(opt), true);
  };

  // ==================== 主题切换 → 重画所有图 ====================
  const _reg = new Map();   // chart → 原始 option
  TQFlat.register = function (chart, opt) {
    if (!chart || !isObj(opt)) return;
    _reg.set(chart, opt);
  };
  TQFlat.repaintAll = function () {
    _reg.forEach((opt, chart) => {
      try {
        if (chart && !(chart.isDisposed && chart.isDisposed())) {
          chart.setOption(TQFlat.flatAndFill(opt), true);
        }
      } catch (e) { }
    });
  };

  // v5-theme.js 会派发 themechange 事件（浅/暗/跟随系统）
  document.addEventListener('themechange', () => {
    // 等 CSS 变量生效再取色
    setTimeout(() => {
      try { TQFlat.repaintAll(); } catch (e) { }
      // 图表容器尺寸也可能随主题变 → 顺手 resize
      try {
        if (window.TQ && TQ.resizeCharts) TQ.resizeCharts();
        if (window.TQCharts && TQCharts.resizeAll) TQCharts.resizeAll();
      } catch (e) { }
    }, 60);
  });

  // 兜底：系统主题变化（prefers-color-scheme）也会触发
  try {
    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    if (mq && mq.addEventListener) {
      mq.addEventListener('change', () => setTimeout(() => TQFlat.repaintAll(), 80));
    }
  } catch (e) { }

  TQFlat.tokens = tokens;
  TQFlat.resolveColor = resolveColor;
})();
