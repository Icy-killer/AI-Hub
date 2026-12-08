/* ============================================================
   AI-Hub · v5 图表封装（ECharts）
   —— 所有模块共用的唯一图表入口
   —— 设计原则：
      1. 配色只从 CSS 令牌取（--ui-accent / --ui-ok / --ui-err / --ui-warn /
         --ui-text-3 / --ui-line ...），绝不写死十六进制；
      2. 切主题（dark ↔ light）自动重绘；
      3. window resize 自动 resize；
      4. 无数据时给出可读的「空状态」而不是白板。
   用法：
       <div class="chart" id="c1"></div>
       V5Chart.init('c1', option);
       V5Chart.spark('c2', [1,2,3]);
   ============================================================ */
(function (global) {
  'use strict';

  const instances = new Map();   // id -> { inst, option, el }
  let resizeBound = false;
  let themeBound = false;

  /* ---------- 令牌读取 ---------- */

  /** 读一个 CSS 变量的计算值 */
  function token(name, fallback) {
    const v = getComputedStyle(document.documentElement).getPropertyValue(name);
    const s = String(v || '').trim();
    return s || fallback || '#888';
  }

  /**
   * 读一个令牌的「真实颜色值」。
   * ⚠️ ECharts 画在 canvas 上，不认 CSS 的 var() —— 必须拿到解析后的颜色，
   *    否则颜色会是空/黑。所以这里统一走一个临时元素把 var() 解析掉。
   */
  let probe = null;
  function resolveColor(name, fallback) {
    // 传入的可能是一个 CSS 变量名，也可能是已经带 var() 的颜色串
    let raw = String(name || '').trim();
    if (raw.charAt(0) === '-' && raw.charAt(1) === '-') {
      raw = token(raw, '');
    }
    if (!raw) return fallback || '#888';
    // 已经是具体颜色 → 直接返回
    if (raw.charAt(0) === '#' || /^(rgb|hsl)/i.test(raw)) return raw;
    // var(...) 引用 → 用探针解析
    if (!probe) {
      probe = document.createElement('span');
      probe.style.cssText = 'position:absolute;left:-9999px;top:0;width:1px;height:1px;pointer-events:none;';
      document.body.appendChild(probe);
    }
    probe.style.color = '';
    probe.style.color = raw;
    const c = getComputedStyle(probe).color;
    return c || fallback || '#888';
  }

  /**
   * 图表配色方案 —— 全部来自令牌。
   * 顺序固定，保证同一张图在不同页面颜色对应关系一致。
   */
  function theme() {
    const t = {
      accent:  resolveColor('--ui-accent', '#6FD6A8'),
      ok:      resolveColor('--ui-ok', '#4FD1A0'),
      err:     resolveColor('--ui-err', '#F08A7C'),
      warn:    resolveColor('--ui-warn', '#EDBB63'),
      info:    resolveColor('--ui-info', '#6BB8E8'),
      purple:  resolveColor('--ui-purple', '#B49AEC'),
      text:    resolveColor('--ui-text', '#E6EDF0'),
      text2:   resolveColor('--ui-text-2', '#A8B6BD'),
      text3:   resolveColor('--ui-text-3', '#9BAAB1'),
      line:    resolveColor('--ui-line', 'rgba(255,255,255,.09)'),
      line2:   resolveColor('--ui-line-2', 'rgba(255,255,255,.15)'),
      surface: resolveColor('--ui-surface-solid', '#131C20'),
      bg:      resolveColor('--ui-bg', '#0B1013'),
      // ★ 2026-12-03 文字版图表色（浅底要压深，否则坐标轴文字看不清）
      chartText: [
        resolveColor('--chart-text-1', '#045C96'),
        resolveColor('--chart-text-2', '#046A80'),
        resolveColor('--chart-text-3', '#046B44'),
        resolveColor('--chart-text-4', '#8A5205'),
        resolveColor('--chart-text-5', '#5B2CB0'),
      ],
    };
    // 分类色板：从品牌色出发做明度阶梯，再补两三个状态色。
    // 用 mix 保证亮色主题下也能透出底色。
    t.series = [
      t.accent,
      t.ok,
      t.warn,
      t.err,
      mix(t.accent, '#ffffff', .35),
      mix(t.accent, '#000000', .35),
      mix(t.ok, '#ffffff', .3),
      mix(t.err, '#ffffff', .3),
    ];
    return t;
  }

  /** 两个颜色按比例混合（支持 #rgb / #rrggbb / rgba()） */
  function mix(c1, c2, ratio) {
    const a = parseColor(c1), b = parseColor(c2);
    if (!a || !b) return c1;
    const r = Math.round(a[0] + (b[0] - a[0]) * ratio);
    const g = Math.round(a[1] + (b[1] - a[1]) * ratio);
    const bl = Math.round(a[2] + (b[2] - a[2]) * ratio);
    const al = a[3] + (b[3] - a[3]) * ratio;
    return `rgba(${r},${g},${bl},${al.toFixed(3)})`;
  }

  function parseColor(c) {
    const s = String(c || '').trim();
    let m = s.match(/^#([0-9a-f]{3})$/i);
    if (m) {
      const h = m[1];
      return [parseInt(h[0] + h[0], 16), parseInt(h[1] + h[1], 16), parseInt(h[2] + h[2], 16), 1];
    }
    m = s.match(/^#([0-9a-f]{6})$/i);
    if (m) {
      const n = parseInt(m[1], 16);
      return [(n >> 16) & 255, (n >> 8) & 255, n & 255, 1];
    }
    m = s.match(/rgba?\(([^)]+)\)/i);
    if (m) {
      const p = m[1].split(',').map(x => parseFloat(x));
      return [p[0] || 0, p[1] || 0, p[2] || 0, p.length > 3 ? p[3] : 1];
    }
    return null;
  }

  /* ---------- 基础 ---------- */

  function echarts() { return global.echarts; }

  function resolve(id) {
    if (typeof id === 'string') return document.getElementById(id);
    return id;
  }

  /** 空状态：画一个居中的说明，不是白板 */
  function emptyOption(text, t) {
    return {
      backgroundColor: 'transparent',
      title: {
        text: text || '暂无数据',
        left: 'center', top: 'center',
        textStyle: { color: t.text3, fontSize: 12.5, fontWeight: 400 },
      },
      series: [],
      animation: false,
    };
  }

  /**
   * 空状态用 DOM 画 —— 比 ECharts 的 title 稳：
   * 文字居中、可换行、跟着主题走。
   */
  function showEmpty(el, text) {
    // 先毁掉旧的实例（它往 el 里塞过 canvas）
    const rec = instances.get(el.id || el);
    if (rec && rec.inst) {
      try { rec.inst.dispose(); } catch (e) { /* 已销毁 */ }
      instances.delete(el.id || el);
    }
    el.innerHTML = `<div class="chart-empty">${text || '暂无数据'}</div>`;
    el.classList.add('chart-is-empty');
  }

  function clearEmpty(el) {
    const e = el.querySelector('.chart-empty');
    if (e) e.remove();
    el.classList.remove('chart-is-empty');
  }

  /**
   * 初始化图表。
   * @param {string|HTMLElement} id  容器 id 或元素
   * @param {object} option          ECharts option（可含 __empty 标记）
   * @param {object} opts            { height, empty }
   */
  /**
   * ★ 2026-12-03 全局图表扁平化 + 满框线（用户要求）
   * ------------------------------------------------------------
   * 用户原话：
   * > 「把整个工作台的图表都换成扁平风格的，现在拟物风格的不要了，
   * >  图表做满整个框线（注意文字颜色和图表颜色，文字要清晰可见）；
   * >  另外不需要光晕了，不好看」
   *
   * 这一层在 applyTheme 之后跑，对**所有**图表生效：
   *   ① 满框线：grid 贴边 + containLabel（轴文字不被裁）
   *   ② 文字清晰：轴/图例/标签文字统一用「文字版」令牌，不用系列色
   *   ③ 去光晕：shadowBlur / effectShadow / text-shadow 全清
   */
  function flatAndFill(opt, t) {
    if (!opt || typeof opt !== 'object') return opt;

    // ---- ① 网格做满框线 ----
    if (opt.grid) {
      const g = Array.isArray(opt.grid) ? opt.grid : [opt.grid];
      g.forEach((gg) => {
        if (!gg) return;
        // containLabel：让 ECharts 自动给轴文字留位 → 文字不被裁
        gg.containLabel = true;
        // 边距压到最小（文字位置由 containLabel 自己算）
        if (gg.left === undefined || gg.left === 'auto') gg.left = 4;
        if (gg.right === undefined || gg.right === 'auto') gg.right = 4;
        if (gg.top === undefined || gg.top === 'auto') gg.top = 8;
        if (gg.bottom === undefined || gg.bottom === 'auto') gg.bottom = 4;
      });
    }

    // ---- ② 文字用「文字版」令牌 ----
    /* ★ 2026-12-07：★ 11 → 12.5（★ 用户说「看不清字」；★ 图表轴标签是全站
       ★ 小字的最大来源，★ fortune 一个页面就有 253 个 SVG 文本） */
    const axisText = { color: t.text2, fontSize: 12.5 };
    const axisTextStrong = { color: t.text, fontSize: 12.5 };
    const labelText = { color: t.text, fontSize: 12.5 };

    const fixAxis = (ax) => {
      if (!ax || typeof ax !== 'object') return;
      if (Array.isArray(ax)) { ax.forEach(fixAxis); return; }
      // 轴线/刻度：细、淡（扁平）
      if (ax.axisLine) { ax.axisLine.lineStyle = Object.assign({}, ax.axisLine.lineStyle, { width: 1 }); }
      if (ax.axisTick) { ax.axisTick.show = false; }
      if (ax.splitLine) {
        ax.splitLine.lineStyle = Object.assign({}, ax.splitLine.lineStyle, {
          width: 1, type: [4, 4],
        });
      }
      // 轴文字
      if (ax.axisLabel) {
        ax.axisLabel = Object.assign({}, ax.axisLabel, {
          color: axisText.color,
          fontSize: axisText.fontSize,
        });
        delete ax.axisLabel.shadowBlur;
        delete ax.axisLabel.shadowColor;
      }
      if (ax.nameTextStyle) {
        ax.nameTextStyle = Object.assign({}, ax.nameTextStyle, {
          color: axisTextStrong.color, fontSize: axisTextStrong.fontSize,
        });
        delete ax.nameTextStyle.shadowBlur;
        delete ax.nameTextStyle.shadowColor;
      }
    };
    fixAxis(opt.xAxis);
    fixAxis(opt.yAxis);

    // 图例文字
    if (opt.legend) {
      const lg = Array.isArray(opt.legend) ? opt.legend : [opt.legend];
      lg.forEach((l) => {
        if (!l) return;
        l.textStyle = Object.assign({}, l.textStyle, {
          color: axisTextStrong.color, fontSize: axisTextStrong.fontSize,
        });
        delete l.textStyle.shadowBlur;
        delete l.textStyle.shadowColor;
        // 图例标记不要立体边框
        if (l.itemStyle) { delete l.itemStyle.shadowBlur; delete l.itemStyle.shadowColor; }
      });
    }

    // ---- ③ 去光晕（series 层）----
    const stripShadow = (node, depth) => {
      if (!node || typeof node !== 'object' || depth > 10) return;
      for (const key of Object.keys(node)) {
        const v = node[key];
        if (!v || typeof v !== 'object') continue;
        if (key === 'shadowBlur') { node[key] = 0; continue; }
        if (key === 'shadowColor') { node[key] = 'transparent'; continue; }
        if (key === 'shadowOffsetX' || key === 'shadowOffsetY') { node[key] = 0; continue; }
        if (key === 'emphasis' || key === 'blur' || key === 'select') {
          if (v && typeof v === 'object') {
            v.shadowBlur = 0; v.shadowColor = 'transparent';
            v.shadowOffsetX = 0; v.shadowOffsetY = 0;
          }
        }
        stripShadow(v, depth + 1);
      }
    };
    stripShadow(opt, 0);

    // ---- ④ 数据标签文字清晰 ----
    if (Array.isArray(opt.series)) {
      opt.series.forEach((s) => {
        if (!s) return;
        // 面积图不要渐变（扁平）
        if (s.areaStyle && s.areaStyle.color &&
            typeof s.areaStyle.color === 'object') {
          const g = s.areaStyle.color;
          if (g.colorStops && g.colorStops.length) {
            const mid = g.colorStops[Math.floor(g.colorStops.length / 2)];
            if (mid && mid.color) s.areaStyle.color = mid.color;
          }
        }
        // 线图的 symbol 不要发光
        if (s.itemStyle) { s.itemStyle.shadowBlur = 0; s.itemStyle.shadowColor = 'transparent'; }
        if (s.lineStyle) { s.lineStyle.shadowBlur = 0; s.lineStyle.shadowColor = 'transparent'; }
        // 标签文字
        // ★ 2026-12-03：**强制**用文字版令牌 —— 模块自己写 color:var(--seriesColor)
        //   在浅底上只有 2~3:1（看不清）。
        //   例外：label 在**色块内部**（背景是系列色）时保持原色。
        if (s.label && typeof s.label === 'object') {
          const inside = s.label.position === 'inside' || s.label.position === 'insideLeft'
                      || s.label.position === 'insideRight' || s.label.position === 'insideTop'
                      || s.label.position === 'insideBottom';
          s.label = Object.assign({}, s.label, {
            color: inside ? (s.label.color || labelText.color) : labelText.color,
          });
          s.label.shadowBlur = 0; s.label.shadowColor = 'transparent';
        }
        // tooltip 文字
        if (s.tooltip && s.tooltip.textStyle) {
          s.tooltip.textStyle = Object.assign({}, s.tooltip.textStyle, {
            color: s.tooltip.textStyle.color || t.text,
          });
          s.tooltip.textStyle.shadowBlur = 0;
          s.tooltip.textStyle.shadowColor = 'transparent';
        }
      });
    }

    // tooltip 整体（全局级）
    // ★★ 2026-12-03 关键坑（agent 实测）：光晕必须**置 0**，不能 delete ——
    //   ECharts 默认 shadowBlur:10 / rgba(0,0,0,.2)，
    //   delete 掉属性它会**用回自己的默认值 10** → 浮层自带一圈黑影。
    if (opt.tooltip) {
      const tps = Array.isArray(opt.tooltip) ? opt.tooltip : [opt.tooltip];
      tps.forEach((tp) => {
        if (!tp) return;
        if (tp.textStyle) {
          tp.textStyle = Object.assign({}, tp.textStyle, { color: tp.textStyle.color || t.text });
          tp.textStyle.shadowBlur = 0;
          tp.textStyle.shadowColor = 'transparent';
        }
        tp.shadowBlur = 0;
        tp.shadowColor = 'transparent';
        if (tp.extraCssText) {
          tp.extraCssText = tp.extraCssText
            .replace(/box-shadow:[^;]*;?/gi, '')
            .replace(/text-shadow:[^;]*;?/gi, '');
        }
      });
    }

    // ---- axisPointer：手柄默认带 shadowBlur:3 的光晕 ----
    if (opt.axisPointer) {
      const aps = Array.isArray(opt.axisPointer) ? opt.axisPointer : [opt.axisPointer];
      aps.forEach((ap) => {
        if (!ap) return;
        ap.lineStyle = Object.assign({}, ap.lineStyle, { width: 1 });
        ap.shadowBlur = 0;
        ap.shadowColor = 'transparent';
        if (ap.handle) {
          ap.handle.shadowBlur = 0;
          ap.handle.shadowColor = 'transparent';
          ap.handle.borderWidth = 1;
        }
      });
    }

    // ---- radar：axisName（雷达轴名）不受文字令牌管辖 ----
    if (opt.radar) {
      const rs = Array.isArray(opt.radar) ? opt.radar : [opt.radar];
      rs.forEach((rd) => {
        if (!rd) return;
        if (rd.axisName) {
          rd.axisName = Object.assign({}, rd.axisName, {
            color: axisTextStrong.color, fontSize: axisTextStrong.fontSize,
          });
          delete rd.axisName.shadowBlur;
          delete rd.axisName.shadowColor;
        }
        if (rd.name) rd.name = Object.assign({}, rd.name, { color: axisTextStrong.color });
        if (rd.splitLine) rd.splitLine.lineStyle = Object.assign({}, rd.splitLine.lineStyle, { width: 1 });
        if (rd.axisLine) rd.axisLine.lineStyle = Object.assign({}, rd.axisLine.lineStyle, { width: 1 });
        // 交替底色是拟物感 → 关掉
        if (rd.splitArea) rd.splitArea.show = false;
      });
    }

    // ---- visualMap：色阶图两端的文字 ----
    if (opt.visualMap) {
      const vms = Array.isArray(opt.visualMap) ? opt.visualMap : [opt.visualMap];
      vms.forEach((vm) => {
        if (!vm) return;
        if (vm.textStyle) {
          vm.textStyle = Object.assign({}, vm.textStyle, {
            color: axisText.color, fontSize: axisText.fontSize,
          });
          delete vm.textStyle.shadowBlur;
          delete vm.textStyle.shadowColor;
        }
      });
    }

    return opt;
  }

  function init(id, option, opts) {
    const el = resolve(id);
    if (!el) return null;
    const ec = echarts();
    if (!ec) {
      // ECharts 没加载出来 —— 降级成一句提示，不要静默空白
      el.innerHTML = '<div class="chart-fallback">图表组件未加载</div>';
      return null;
    }
    opts = opts || {};
    const t = theme();

    // 高度：opts.height 优先；否则用 CSS 类给的固定高度
    if (opts.height && !el.style.height) el.style.height = opts.height + 'px';
    if (!el.style.height && !el.classList.contains('sm') &&
        !el.classList.contains('md') && !el.classList.contains('lg') &&
        !el.classList.contains('xl')) {
      el.style.height = '220px';
    }

    // 空状态是 DOM 画的 → 初始化前先清掉
    const prevEmpty = el.querySelector('.chart-empty');
    if (prevEmpty) {
      prevEmpty.remove();
      el.classList.remove('chart-is-empty');
    }

    // 注册表统一存 { inst, option, opts, el }
    const key = el.id || el;
    let rec = instances.get(key);
    // ★ 2026-12-03（agent 实测）：容器被换掉时必须 dispose 重建 ——
    //   很多模块用 `container.innerHTML = ...` 整块替换 DOM，
    //   旧容器已从文档里移除，但 ECharts 实例还活着 → init 复用
    //   「挂在已移除节点上的旧实例」→ 新容器永远没有 canvas。
    if (rec && rec.el && rec.el !== el) {
      try { rec.inst && !rec.inst.isDisposed() && rec.inst.dispose(); } catch (e) { /* ignore */ }
      rec = null;
    }
    if (!rec || !rec.inst || rec.inst.isDisposed()) {
      rec = { inst: ec.init(el, null, { renderer: 'canvas' }), option: null, opts: {}, el };
      instances.set(key, rec);
    }
    rec.option = option;
    rec.opts = opts;
    rec.el = el;
    rec.theme = t;

    const inst = rec.inst;
    const opt = rec.option;
    if (!opt || (opt.__empty === true)) {
      clearEmpty(el);
      inst.setOption(emptyOption(opts.empty || '暂无数据', t), true);
    } else {
      clearEmpty(el);
      // ★ 顺序：applyTheme(注色) → flatAndFill(扁平+满框线+文字色) → flattenOption(剥渐变阴影)
      inst.setOption(flattenOption(flatAndFill(applyTheme(opt, t), t)), true);
    }

    bindResize();
    bindTheme();
    return inst;
  }

  /**
   * 把 option 里所有 var(--xxx) 颜色换成真实色值。
   * ECharts 画在 canvas 上，认不出 CSS 变量 —— 不换就是空白。
   */
  function resolveVars(node, depth) {
    depth = (depth || 0);
    if (!node || depth > 8) return node;
    if (typeof node === 'string') {
      return node.indexOf('var(') >= 0 ? resolveColor(node, node) : node;
    }
    if (Array.isArray(node)) {
      return node.map(x => resolveVars(x, depth + 1));
    }
    if (typeof node === 'object') {
      const out = {};
      for (const k in node) {
        const v = node[k];
        if (k === 'color' && typeof v === 'string' && v.indexOf('var(') >= 0) {
          out[k] = resolveColor(v, v);
        } else if (k === 'fill' && typeof v === 'string' && v.indexOf('var(') >= 0) {
          out[k] = resolveColor(v, v);
        } else if (k === 'itemStyle' || k === 'lineStyle' || k === 'areaStyle' ||
                   k === 'textStyle' || k === 'axisLabel' || k === 'axisLine' ||
                   k === 'axisTick' || k === 'splitLine' || k === 'borderColor') {
          out[k] = resolveVars(v, depth + 1);
        } else if (typeof v === 'object' && v !== null) {
          out[k] = resolveVars(v, depth + 1);
        } else {
          out[k] = v;
        }
      }
      return out;
    }
    return node;
  }

  /** 把令牌色注入 option（只覆盖明确标记的字段） */
/* ============================================================
     ★ 扁平化后处理（2026-12-02）
     ------------------------------------------------------------
     用户原话：
     > 「把所有的图表、配图等都做成扁平风格吧，拟物风格+光晕效果太难看了，
     >  用纯扁平风格+素白的效果，有点类似当初 iPhone6S 的主题」

     图表的拟物感来自三处，这里统一剥掉：
       ① 渐变填充（LinearGradient / RadialGradient）→ 换成实色
       ② 阴影（shadowBlur / shadowColor / shadowOffsetX/Y）→ 去掉
       ③ 立体效果（borderRadius 过大、effectShadow、symbol 渐变）→ 收敛

     ★ 用**递归遍历**而不是逐个 series 处理 ——
       图表 option 的结构很深（series[i].data[j].itemStyle…），
       漏一层就会出现「半扁平半拟物」的割裂感。
     ============================================================ */
  function flattenOption(opt) {
    if (!opt || typeof opt !== 'object') return opt;

    // 渐变对象 → 取一个代表色（取中间的 stop）
    const gradToColor = (g) => {
      if (!g || typeof g !== 'object') return null;
      if (g.colorStops && g.colorStops.length) {
        const mid = g.colorStops[Math.floor(g.colorStops.length / 2)];
        if (mid && mid.color) return mid.color;
      }
      return null;
    };

    const walk = (node, depth) => {
      if (!node || typeof node !== 'object' || depth > 12) return;

      for (const key of Object.keys(node)) {
        const v = node[key];
        if (!v || typeof v !== 'object') continue;

        // ① 渐变 → 实色
        if (v.type === 'linear' || v.type === 'radial') {
          const c = gradToColor(v);
          if (c) { node[key] = c; continue; }
        }
        // ② 阴影 → 去掉
        // ★★ 2026-12-03 关键修正（agent 实测）：必须**置 0**，不能 delete ——
        //   ECharts 对缺省的阴影字段会**回填自己的默认值**
        //   （tooltip shadowBlur:10 / rgba(0,0,0,.2)；axisPointer.handle shadowBlur:3/#aaa）
        //   → delete 掉 = 光晕又回来了。
        if (key === 'shadowBlur' || key === 'shadowColor' ||
            key === 'shadowOffsetX' || key === 'shadowOffsetY' ||
            key === 'effectShadow' || key === 'emphasis' && v.shadowBlur) {
          if (key === 'emphasis') {
            v.shadowBlur = 0; v.shadowColor = 'transparent';
            v.shadowOffsetX = 0; v.shadowOffsetY = 0;
            delete v.focus;
            continue;
          }
          if (key === 'shadowBlur') { node[key] = 0; continue; }
          if (key === 'shadowColor') { node[key] = 'transparent'; continue; }
          if (key === 'shadowOffsetX' || key === 'shadowOffsetY') { node[key] = 0; continue; }
          delete node[key];
          continue;
        }
        // ③ 圆角收敛（iOS 扁平风的圆角不超过 6）
        if (key === 'borderRadius' && typeof v === 'number') {
          node[key] = Math.min(v, 6);
          continue;
        }
        // ④ 渐变背景的坐标轴/区域样式
        if (key === 'areaStyle' && v && typeof v === 'object') {
          if (v.color && typeof v.color === 'object') {
            const c = gradToColor(v.color);
            if (c) v.color = c;
          }
          v.shadowBlur = 0; v.shadowColor = 'transparent';
        }
        // ⑤ 文字阴影
        if (key === 'textStyle' && v && typeof v === 'object') {
          v.shadowBlur = 0; v.shadowColor = 'transparent';
          v.shadowOffsetX = 0; v.shadowOffsetY = 0;
        }
        // ⑥ 3D 投影
        if (key === 'z' && typeof v === 'number' && v > 2) {
          node[key] = 2;
          continue;
        }

        walk(v, depth + 1);
      }
    };

    walk(opt, 0);

    // 顶层兜底
    delete opt.backgroundColor;
    if (opt.backgroundColor && typeof opt.backgroundColor === 'object') {
      const c = gradToColor(opt.backgroundColor);
      if (c) opt.backgroundColor = c;
    }
    return opt;
  }

  function applyTheme(option, t) {
    const o = resolveVars(Object.assign({}, option));
    const text = { color: t.text2, fontSize: 12.5 };
    o.backgroundColor = 'transparent';
    o.textStyle = Object.assign({}, o.textStyle || {}, { color: t.text2, fontFamily: 'inherit' });

    // 通用坐标轴
    ['xAxis', 'yAxis'].forEach(k => {
      const ax = o[k];
      if (!ax) return;
      const one = Array.isArray(ax) ? ax : [ax];
      one.forEach(a => {
        a.axisLine = Object.assign({}, a.axisLine || {}, { lineStyle: { color: t.line2 } });
        a.axisTick = Object.assign({}, a.axisTick || {}, { lineStyle: { color: t.line2 } });
        a.axisLabel = Object.assign({}, a.axisLabel || {}, { color: t.text3 });
        a.splitLine = Object.assign({}, a.splitLine || {}, { lineStyle: { color: t.line } });
        a.nameTextStyle = Object.assign({}, a.nameTextStyle || {}, { color: t.text3 });
      });
    });

    if (o.legend) {
      o.legend = Object.assign({}, o.legend, { textStyle: { color: t.text3, fontSize: 12.5 } });
    }
    if (o.tooltip) {
      o.tooltip = Object.assign({}, o.tooltip, {
        backgroundColor: t.surface,
        borderColor: t.line2,
        textStyle: { color: t.text, fontSize: 12 },
        // ★ 2026-12-03 去掉 box-shadow —— 那是一层明显的光晕（用户：「不需要光晕了」）。
        //   扁平风格只留圆角，不加投影。
        extraCssText: 'border-radius:8px;',
      });
    }
    if (o.title) {
      o.title = Object.assign({}, o.title, {
        textStyle: Object.assign({ color: t.text, fontSize: 13 }, o.title.textStyle || {}),
        subtextStyle: Object.assign({ color: t.text3, fontSize: 11 }, o.title.subtextStyle || {}),
      });
    }
    // series 默认取令牌色（已经显式给了颜色的不动）
    if (Array.isArray(o.series)) {
      o.series = o.series.map((s, i) => {
        if (!s || s.__noColor) return s;
        const ns = Object.assign({}, s);
        // 已有明确颜色 → 保留
        const hasLine = s.lineStyle && s.lineStyle.color;
        const hasItem = s.itemStyle && s.itemStyle.color;
        if (hasLine || hasItem) {
          if (!ns.lineStyle) ns.lineStyle = Object.assign({}, s.lineStyle || {});
          if (!ns.itemStyle) ns.itemStyle = Object.assign({}, s.itemStyle || {});
          return ns;
        }
        const c = (s.__colorIdx != null) ? t.series[s.__colorIdx % t.series.length] : t.series[i % t.series.length];
        ns.lineStyle = Object.assign({}, ns.lineStyle || {}, { color: c });
        ns.itemStyle = Object.assign({}, ns.itemStyle || {}, { color: c });
        return ns;
      });
    }
    return o;
  }

  /** 迷你走势线（sparkline）—— 卡片里的小图 */
  function spark(id, data, opts) {
    const el = resolve(id);
    if (!el) return null;
    opts = opts || {};
    const vals = (data || []).map(v => Number(v)).filter(v => !isNaN(v));
    if (!vals.length) {
      showEmpty(el, opts.empty || '暂无数据');
      return null;
    }
    const t = theme();
    const c = opts.color || t.accent;
    return init(id, {
      grid: { left: 2, right: 2, top: 4, bottom: 2 },
      xAxis: { type: 'category', show: false, boundaryGap: false, data: vals.map((_, i) => i) },
      yAxis: { type: 'value', show: false, min: 'dataMin', max: 'dataMax' },
      series: [{
        type: 'line', data: vals, smooth: .35, symbol: 'none',
        lineStyle: { width: 2, color: c },
        areaStyle: { color: mix(c, 'transparent', .78) },
        __noColor: true,
      }],
      animationDuration: 500,
    }, { height: opts.height || 34 });
  }

  /** 响应式：window resize */
  function bindResize() {
    if (resizeBound) return;
    resizeBound = true;
    let raf = 0;
    global.addEventListener('resize', () => {
      if (raf) cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => { resizeAll(); });
    });
  }

  function resizeAll() {
    instances.forEach(rec => {
      if (rec && rec.inst && !rec.inst.isDisposed()) rec.inst.resize();
    });
  }

  /** 切主题 → 重新 setOption（配色换掉） */
  function bindTheme() {
    if (themeBound) return;
    themeBound = true;
    document.addEventListener('themechange', () => {
      // 下一帧再执行，确保 CSS 变量已经切好
      requestAnimationFrame(() => { redrawAll(); });
    });
    // 兜底：有些模块直接改 html[data-theme]，不发 themechange
    const html = document.documentElement;
    let last = html.getAttribute('data-theme');
    setInterval(() => {
      const now = html.getAttribute('data-theme');
      if (now !== last) { last = now; requestAnimationFrame(() => { redrawAll(); }); }
    }, 400);
  }

  function redrawAll() {
    const t = theme();
    instances.forEach((rec, key) => {
      if (!rec || !rec.inst) { instances.delete(key); return; }
      if (rec.inst.isDisposed()) { instances.delete(key); return; }
      rec.theme = t;
      const opt = rec.option;
      if (!opt || opt.__empty === true) {
        rec.inst.setOption(emptyOption((rec.opts || {}).empty || '暂无数据', t), true);
      } else {
        rec.inst.setOption(flattenOption(applyTheme(opt, t)), true);
      }
    });
  }

  /** 销毁某个容器上的图表（内容重绘前调用） */
  function disposeIn(container) {
    if (!container) return;
    instances.forEach((rec, key) => {
      if (!rec || !rec.inst || !rec.el) return;
      if (container.contains(rec.el)) {
        try { rec.inst.dispose(); } catch (e) { /* 已销毁 */ }
        instances.delete(key);
      }
    });
  }

  function disposeAll() {
    instances.forEach(rec => {
      try { if (rec && rec.inst && !rec.inst.isDisposed()) rec.inst.dispose(); } catch (e) { /* noop */ }
    });
    instances.clear();
  }

  global.V5Chart = {
    init, spark, theme, mix, parseColor,
    showEmpty, clearEmpty,
    resize: resizeAll,
    disposeIn, disposeAll, redrawAll,
    get: function (id) {
      const rec = instances.get(typeof id === 'string' ? id : (id && id.id));
      return rec ? rec.inst : null;
    },
  };
})(window);
