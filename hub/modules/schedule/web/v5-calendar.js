/* ============================================================
   个人行程日历 · 月历 / 周历 / 统计图表
   —— 独立文件，供 app.js 调用（V5Cal.*）
   —— 事件类型配色全部走令牌，不写死
   ============================================================ */
(function (global) {
  'use strict';

  /* ================================================================
     ★ 2026-12-03 扁平化 + 满框线 + 文字令牌（chart-fix-a）
     ------------------------------------------------------------
     ① grid 贴边 + containLabel: true
     ② 轴/图例/标题文字用 var(--ui-text) / var(--ui-text-2)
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

  /** 坐标轴文字：文字版令牌 */
  function axisLabel(o) {
    return Object.assign({ color: 'var(--ui-text-2)', fontSize: 10.5 }, o || {});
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

  const WEEK_CN = ['日', '一', '二', '三', '四', '五', '六'];

  /* ---------- 事件类型 → 令牌配色 ---------- */
  // kind: event / todo ；source: calendar / meeting / inbox / manual
  const KIND_STYLE = {
    event:  { c: 'var(--ui-accent)', b: 'var(--ui-accent-soft)',  label: '日程' },
    todo:   { c: 'var(--ui-info)',    b: 'var(--ui-info-soft)',    label: '待办' },
    meeting:{ c: 'var(--ui-purple)',  b: 'var(--ui-purple-soft)',  label: '会议' },
    done:   { c: 'var(--ui-text-3)',  b: 'var(--ui-line)',         label: '完成' },
  };

  function styleOf(ev) {
    if (ev.status === 'done') return KIND_STYLE.done;
    if (ev.source === 'meeting' && ev.kind === 'event') return KIND_STYLE.meeting;
    return ev.kind === 'todo' ? KIND_STYLE.todo : KIND_STYLE.event;
  }

  /* ---------- 日期工具 ---------- */
  function iso(d) {
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  }
  function parseIso(s) {
    const [y, m, d] = String(s || '').split('-').map(Number);
    return new Date(y || 1970, (m || 1) - 1, d || 1);
  }
  function addDays(s, n) {
    const d = parseIso(s);
    d.setDate(d.getDate() + n);
    return iso(d);
  }
  function todayIso() { return iso(new Date()); }

  /** 从事件里取日期（有 start_at 用 start_at，否则用 due_at） */
  function eventDate(ev) {
    const s = String(ev.start_at || '');
    if (s.length >= 10) return s.slice(0, 10);
    const d = String(ev.due_at || '');
    if (d.length >= 10) return d.slice(0, 10);
    return '';
  }
  /** 从事件里取 HH:MM */
  function eventTime(ev) {
    const s = String(ev.start_at || '');
    if (s.length >= 16) return s.slice(11, 16);
    if (s.length >= 10 && ev.all_day) return '00:00';
    return '';
  }
  function eventEnd(ev) {
    const s = String(ev.end_at || '');
    if (s.length >= 16) return s.slice(11, 16);
    const t = eventTime(ev);
    return t ? t : '';
  }

  function minutesOf(hhmm) {
    if (!hhmm) return null;
    const p = String(hhmm).split(':');
    const h = parseInt(p[0], 10), m = parseInt(p[1] || '0', 10);
    if (isNaN(h)) return null;
    return h * 60 + m;
  }

  function hhmmOf(min) {
    const h = Math.floor(min / 60), m = min % 60;
    return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}`;
  }

  /* ================================================================
     月历
     ================================================================ */
  /**
   * @param {object} opts { anchor:'YYYY-MM-DD' 今天, byDay:{}, today, onOpen }
   */
  function renderMonth(opts) {
    const byDay = opts.byDay || {};
    const anchor = opts.anchor || todayIso();
    const base = parseIso(anchor);
    const y = base.getFullYear(), mo = base.getMonth();

    // 月历从「本月 1 号所在周的周一」开始，铺 6 周
    const first = new Date(y, mo, 1);
    const dow = (first.getDay() + 6) % 7;         // 周一 = 0
    const start = new Date(y, mo, 1 - dow);

    let cells = '';
    let total = 0;
    for (let i = 0; i < 42; i++) {
      const dt = new Date(start.getFullYear(), start.getMonth(), start.getDate() + i);
      const d = iso(dt);
      const items = byDay[d] || [];
      total += items.length;
      const out = dt.getMonth() !== mo;
      const isToday = d === (opts.today || todayIso());

      // 多事件折叠成 +N
      const MAX = 3;
      const shown = items.slice(0, MAX);
      const more = items.length - shown.length;

      let evs = '';
      for (const ev of shown) {
        const st = styleOf(ev);
        const t = eventTime(ev);
        evs += `<div class="cal-ev ${ev.status === 'done' ? 'ev-done' : ''}"
                     style="--ev:${st.c};--evbg:${st.b}"
                     data-cal-ev="${ev.id}" title="${escapeAttr(ev.title)}">
                  ${t ? `<span class="ce-time">${t}</span>` : ''}${escapeHtml(ev.title)}
                </div>`;
      }
      if (more > 0) {
        evs += `<div class="cal-more" data-cal-more="${d}" data-more="${more}">+${more} 更多</div>`;
      }

      cells += `<div class="cal-cell ${out ? 'out' : ''} ${isToday ? 'today' : ''}"
                     data-date="${d}">
        <div class="cal-cell-num">
          <span>${dt.getDate()}</span>
          ${items.length ? `<span class="ccn-count">${items.length}</span>` : ''}
        </div>
        ${evs}
      </div>`;
    }

    let head = '';
    for (let i = 0; i < 7; i++) {
      const w = WEEK_CN[(i + 1) % 7];
      head += `<div class="${i >= 5 ? 'we' : ''}">${w}</div>`;
    }

    return {
      total,
      html: `<div class="cal-month">
        <div class="cal-month-head">${head}</div>
        <div class="cal-month-grid">${cells}</div>
      </div>`,
    };
  }

  /* ================================================================
     周历
     ================================================================ */
  /**
   * @param {object} opts { anchor, byDay, today, dayStart:0, dayEnd:24 }
   */
  function renderWeek(opts) {
    const byDay = opts.byDay || {};
    const anchor = opts.anchor || todayIso();
    const base = parseIso(anchor);
    const dow = (base.getDay() + 6) % 7;         // 周一 = 0
    const monday = addDays(anchor, -dow);
    const today = opts.today || todayIso();

    const days = [];
    for (let i = 0; i < 7; i++) days.push(addDays(monday, i));

    // 头部：时区 + 7 天
    let head = `<div class="cw-tz">时</div>`;
    for (const d of days) {
      const dt = parseIso(d);
      const isT = d === today;
      head += `<div class="cw-day ${isT ? 'today' : ''}">
        <div class="cwd-w">周${WEEK_CN[dt.getDay()]}</div>
        <div class="cwd-d">${dt.getMonth() + 1}/${dt.getDate()}</div>
      </div>`;
    }

    // 小时刻度
    const H0 = opts.dayStart != null ? opts.dayStart : 0;
    const H1 = opts.dayEnd != null ? opts.dayEnd : 24;
    const PX = 42;   // 每小时像素高度（与 CSS .cw-line height 对齐）
    let hours = '';
    for (let h = H0; h < H1; h++) hours += `<div class="cw-hour">${String(h).padStart(2, '0')}:00</div>`;

    // 7 列
    let cols = '';
    let total = 0;
    for (const d of days) {
      const items = (byDay[d] || []).slice();
      const isT = d === today;

      // 先算出每个事件的定位（时间 + 冲突泳道）
      const laid = [];
      // laneEnds[i] = 第 i 条泳道当前占用的结束时间
      const laneEnds = [];
      for (const ev of items) {
        const t = eventTime(ev);
        const te = eventEnd(ev);
        const m0 = minutesOf(t);
        const m1 = minutesOf(te);
        const startMin = m0 == null ? H0 * 60 : Math.max(H0 * 60, m0);
        const dur = (m1 != null && m1 > startMin) ? (m1 - startMin) : (ev.all_day ? 1440 : 60);
        const endMin = startMin + dur;

        // 找第一条已经空闲（结束时间 <= 本事件开始）的泳道
        let lane = laneEnds.findIndex(end => end <= startMin);
        if (lane < 0) {
          // 全被占用 → 新开一条泳道
          lane = laneEnds.length;
          laneEnds.push(endMin);
        } else {
          laneEnds[lane] = endMin;
        }
        laid.push({ ev, startMin, endMin, lane });
        total++;
      }
      // 同泳道总数 → 宽度（最多 3 条并排，再多就靠左挤）
      const laneCount = Math.min(3, Math.max(1, ...laid.map(x => x.lane + 1)));

      // 列骨架
      let col = `<div class="cw-col ${isT ? 'today' : ''}" data-date="${d}">`;
      for (let h = H0; h < H1; h++) col += `<div class="cw-line"></div>`;

      // 事件块（绝对定位）
      for (const it of laid) {
        const ev = it.ev;
        const st = styleOf(ev);
        const t = eventTime(ev);
        const te = eventEnd(ev);
        const top = (it.startMin - H0 * 60) / 60 * PX;
        const height = Math.max(18, (it.endMin - it.startMin) / 60 * PX - 2);
        const widthPct = 100 / laneCount;
        const leftPct = it.lane * widthPct;
        const timeTxt = t ? `${t}${te ? '–' + te : ''}` : '全天';
        col += `<div class="cw-ev ${ev.status === 'done' ? 'ev-done' : ''}"
                     style="--ev:${st.c};--evbg:${st.b};top:${top}px;height:${height}px;left:calc(${leftPct}% + 2px);width:calc(${widthPct}% - 4px)"
                     data-cal-ev="${ev.id}" data-cal-date="${d}"
                     title="${escapeAttr(ev.title)}">
                  <div class="cwe-t">${escapeHtml(ev.title)}</div>
                  ${height > 34 ? `<div class="cwe-time">${timeTxt}</div>` : ''}
                </div>`;
      }
      col += `</div>`;
      cols += col;
    }

    return {
      total,
      html: `<div class="cal-week" data-week-scroll="7">
        <div class="cal-week-head">${head}</div>
        <div class="cal-week-body">
          <div class="cw-hours">${hours}</div>
          <div class="cw-cols">${cols}</div>
        </div>
      </div>`,
    };
  }

  /* ================================================================
     日程统计图表
     ================================================================ */

  /** 待办完成率环形图 */
  function todoRing(el, stats) {
    if (!global.V5Chart) return;
    const total = (stats.total || 0);
    const done = (stats.done || 0);
    const active = (stats.active || 0);
    const pct = total ? Math.round(done / total * 100) : 0;
    // ★ 像素半径 → 环做满框线（原来 56%~80% 是相对 min(w,h)/2=95px，
    //   环直径 152px，卡片 474px 宽 → 左右各空 161px）
    const rr = Math.max(40, Math.min(((el && el.clientHeight) || 190) * 0.46, 110));
    chartInit(el, {
      title: {
        text: total ? pct + '%' : '—',
        subtext: total ? `${done}/${total} 已完成` : '暂无待办',
        left: 'center',
        top: '32%',
        textAlign: 'center',
        // ★ 标题/副标题是文字 → 用「文字版」令牌（之前用 --ui-text-3，对比度只有 1.86）
        textStyle: { color: 'var(--ui-text)', fontSize: 24, fontWeight: 600 },
        subtextStyle: { color: 'var(--ui-text-2)', fontSize: 10.5 },
      },
      series: [{
        type: 'pie',
        radius: [rr * 0.62, rr],
        center: ['50%', '54%'],
        avoidLabelOverlap: false,
        // 扁平：无圆角、无边框、无阴影
        itemStyle: { borderRadius: 0, borderWidth: 0 },
        label: { show: false },
        labelLine: { show: false },
        emphasis: { scale: false, scaleSize: 0 },
        data: [
          { name: '已完成', value: done, itemStyle: { color: 'var(--ui-ok)' } },
          { name: '进行中', value: active, itemStyle: { color: 'var(--ui-accent)' } },
        ],
      }],
    }, { height: 190 });
  }

  /** 连续打卡热力图（GitHub 风格）—— 用 DOM 画，天然跟随主题 */
  function streakHeat(el, days) {
    if (!el) return;
    const n = 53;                       // 53 周
    const cells = [];
    // 从今天所在周的周日开始往前推
    const end = new Date(); end.setHours(0, 0, 0, 0);
    const endDow = end.getDay();
    const start = new Date(end);
    start.setDate(end.getDate() - (n * 7 - 1 - endDow));

    const cnt = {};
    for (const d of (days || [])) {
      const k = String(d).slice(0, 10);
      cnt[k] = (cnt[k] || 0) + 1;
    }

    let max = 1;
    for (const k in cnt) if (cnt[k] > max) max = cnt[k];

    let html = '';
    let cursor = new Date(start);
    for (let w = 0; w < n; w++) {
      for (let d = 0; d < 7; d++) {
        const k = iso(cursor);
        const v = cnt[k] || 0;
        let lv = 0;
        if (v > 0) {
          const r = v / max;
          lv = r > 0.75 ? 4 : r > 0.45 ? 3 : r > 0.2 ? 2 : 1;
        }
        const future = cursor > end;
        html += `<div class="heat-cell" data-lv="${lv}" ${future ? 'style="opacity:.25"' : ''}
                     title="${k}${v ? ' · ' + v + ' 项' : ' · 无安排'}"></div>`;
        cursor.setDate(cursor.getDate() + 1);
      }
    }
    el.innerHTML = `<div class="heat-grid">${html}</div>`;
  }

  /** 未来 14 天的事件密度柱状图 */
  function densityBar(el, byDay, today) {
    if (!global.V5Chart) return;
    const days = [];
    for (let i = 0; i < 14; i++) days.push(addDays(today, i));
    const vals = days.map(d => (byDay[d] || []).length);
    if (!vals.some(v => v > 0)) {
      global.V5Chart.showEmpty(el, '未来两周还没有安排<br>月历里能直接看到哪天有事');
      return null;
    }
    chartInit(el, {
      grid: grid({ top: 14 }),
      xAxis: {
        type: 'category',
        data: days.map(d => {
          const dt = parseIso(d);
          return `${dt.getMonth() + 1}/${dt.getDate()}`;
        }),
        axisLabel: axisLabel({ fontSize: 9.5, interval: 0, rotate: 0 }),
      },
      yAxis: { type: 'value', minInterval: 1, axisLabel: axisLabel({ fontSize: 9.5 }) },
      series: [{
        type: 'bar',
        data: vals,
        barMaxWidth: 22,
        // 扁平：无圆角、无阴影
        itemStyle: { borderRadius: 0 },
        label: label({
          show: true, position: 'top', fontSize: 9.5,
          color: 'var(--ui-text-2)',
        }),
      }],
    }, { height: 168 });
  }

  /* ---------- 工具 ---------- */
  function escapeHtml(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function escapeAttr(s) {
    return escapeHtml(s);
  }

  global.V5Cal = {
    renderMonth, renderWeek, todoRing, streakHeat, densityBar,
    styleOf, eventDate, eventTime, eventEnd,
    iso, parseIso, addDays, todayIso, minutesOf, hhmmOf,
    KIND_STYLE, WEEK_CN,
  };
})(window);
