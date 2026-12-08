/* 甘特图探针 · **旧版复现**（修前基线）。
   option 逐字抄自 v5-travel.js.bak-1206-1026 的 itineraryGantt，
   容器固定 .chart.lg = 320px（旧行为），行数/宽度由 window.__TV_PROBE 控制。
   返回 {rows, width, containerH, textCount, overlapCount, overlaps[]} */
(async () => {
  const cfg = window.__TV_PROBE || {};
  const N_DAYS = Number(cfg.days || 2);
  const WIDTH = Number(cfg.width || 700);

  // ---- 合成两日报告（与 probe_gantt.js 同一份数据，保证可比）----
  const report = {
    days: [
      { date: '2026-12-12', weekday: '周六', timeline: [
        { time: '09:30', end_time: '11:00', place: '民信老铺·清晖园店', category: '餐饮' },
        { time: '11:15', end_time: '13:00', place: '清晖园', category: '景点' },
        { time: '13:15', end_time: '14:45', place: '龙的船馆', category: '餐饮' },
        { time: '15:30', end_time: '17:30', place: '顺峰山公园', category: '景点' },
        { time: '18:00', end_time: '19:30', place: '大门公饭店·传统顺德菜', category: '餐饮' },
        { time: '20:00', end_time: '21:30', place: '某沐足馆', category: '按摩' },
      ]},
      { date: '2026-12-13', weekday: '周日', timeline: [
        { time: '09:30', end_time: '11:00', place: '仁信老铺', category: '餐饮' },
        { time: '11:15', end_time: '13:00', place: '逢简水乡', category: '景点' },
        { time: '13:30', end_time: '15:00', place: '大门公饭店·传统顺德菜', category: '餐饮' },
        { time: '15:30', end_time: '17:00', place: '陈村花卉世界', category: '景点' },
        { time: '18:00', end_time: '19:30', place: '某海鲜酒楼', category: '餐饮' },
      ]},
    ],
  };
  const rows = [];
  report.days.forEach((dy, di) => {
    const label = String(dy.date).slice(5).replace('-', '/') + ' ' + (dy.weekday || '');
    (dy.timeline || []).forEach((it) => {
      rows.push({ title: it.place, category: it.category, day: di + 1,
        day_label: label, start_at: it.time, end_at: it.end_time, cost: 0 });
    });
  });

  let box = document.getElementById('tvGanttProbe');
  if (!box) {
    box = document.createElement('div');
    box.id = 'tvGanttProbe';
    document.body.appendChild(box);
  }
  // ★ 旧行为：固定 .chart.lg（320px），宽度由探针控制
  box.className = 'chart lg';
  box.style.cssText = `position:fixed;left:8px;top:8px;width:${WIDTH}px;z-index:99999;background:#fff;`;

  const cats = [...new Set(rows.map(r => r.category || '其他'))];
  function _hhmm(s) {
    const t = String(s || ''); if (t.length < 5) return 0;
    const p = t.split(':'); const h = parseInt(p[0], 10); const m = parseInt(p[1] || '0', 10);
    return isNaN(h) ? 0 : h + (m || 0) / 60;
  }
  const CAT_TONE = { '景点': 'var(--ui-accent)', '餐饮': 'var(--ui-warn)', '夜宵': 'var(--ui-err)',
    '娱乐': 'var(--ui-purple)', 'KTV': 'var(--ui-info)', '按摩': 'var(--ui-ok)',
    '酒吧': 'var(--ui-text-3)', '咖啡': 'var(--ui-info)', '商圈': 'var(--ui-warn)',
    '亲子': 'var(--ui-ok)', '运动': 'var(--ui-accent)', '酒店': 'var(--ui-purple)' };

  // ---- ★ 旧版 option（逐字抄自 .bak）----
  const inst = window.V5Chart.init(box, {
    grid: { left: 4, right: 4, top: 26, bottom: 4, containLabel: true },
    tooltip: { trigger: 'item' },
    legend: { data: cats, top: 0, itemGap: 12, textStyle: { color: 'var(--ui-text-2)', fontSize: 11 } },
    xAxis: { type: 'value', min: 0, max: 24,
      axisLabel: { color: 'var(--ui-text-2)', fontSize: 9.5, formatter: (v) => v + ':00' },
      splitLine: { show: true } },
    yAxis: { type: 'category',
      data: rows.map((r, i) => {
        const dl = r.day_label || ('第' + r.day + '天');
        const first = i === 0 || rows[i - 1].day !== r.day;
        return first ? `${dl} ${r.start_at || ''}-${r.end_at || ''}`
                     : `　${r.start_at || ''}-${r.end_at || ''}`;
      }),
      inverse: true,
      axisLabel: { color: 'var(--ui-text-2)', fontSize: 9.5 } },
    series: [{ type: 'bar',
      data: rows.map((r) => {
        const s = _hhmm(r.start_at), e = _hhmm(r.end_at);
        const dur = e > s ? e - s : 1;
        const cat = r.category || '其他';
        return { value: [Math.max(0, Math.min(24, s)), Math.max(0.3, Math.min(24, dur))],
          name: cat, itemStyle: { color: CAT_TONE[cat] || 'var(--ui-accent)', borderRadius: 0 } };
      }),
      barMaxWidth: 15,
      label: { show: true, position: 'insideLeft', fontSize: 9, color: 'var(--ui-text-inv)',
        formatter: (p) => (rows[p.dataIndex].title || '').slice(0, 14) } }],
  });
  await new Promise(r => setTimeout(r, 900));

  // ---- 实测文字包围盒重叠 ----
  function measure() {
    const chart = window.V5Chart.get('tvGanttProbe') || inst;
    if (!chart) return { error: 'no chart instance' };
    const zr = chart.getZr();
    const list = zr.storage.getDisplayList(true) || [];
    const texts = [];
    for (const el of list) {
      let txt = '';
      if (el.style && typeof el.style.text === 'string') txt = el.style.text;
      else if (el._text !== undefined) txt = String(el._text);
      // ★ bar 的条内标题挂在 rect.textContent（zrender TSpan）上。
      //   textContent 的 getBoundingRect() 是**局部坐标**，必须叠加
      //   「父元素变换 × 自身变换」才是屏幕坐标 —— 否则所有标签都量在
      //   同一个原点附近，重叠数全是假的（实测踩过）。
      let tc = null;
      if (!txt || !txt.trim()) {
        tc = el.textContent || el._textContent;
        if (tc && tc.style && typeof tc.style.text === 'string') txt = tc.style.text;
        if (!txt || !txt.trim()) continue;
      }
      let ignore = false, p = el;
      while (p) { if (p.invisible || p.ignore) { ignore = true; break; } p = p.parent; }
      if (ignore) continue;
      let rect;
      try { rect = el.getBoundingRect().clone(); } catch (e) { continue; }
      if (tc) {
        // textContent 路径：局部 rect → 父变换 → 自身变换
        try {
          if (el.transform) rect.applyTransform(el.transform);
          else if (el.parent && el.parent.transform) rect.applyTransform(el.parent.transform);
          if (tc.transform) rect.applyTransform(tc.transform);
        } catch (e) { /* ignore */ }
      } else {
        try {
          if (el.transform) rect.applyTransform(el.transform);
          else if (el.parent && el.parent.transform) rect.applyTransform(el.parent.transform);
        } catch (e) { /* ignore */ }
      }
      texts.push({ t: txt.slice(0, 18), x: rect.x, y: rect.y, w: rect.width, h: rect.height });
    }
    const overlaps = [];
    for (let i = 0; i < texts.length; i++) {
      for (let j = i + 1; j < texts.length; j++) {
        const a = texts[i], b = texts[j];
        const ox = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x);
        const oy = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
        if (ox > 1 && oy > 1) overlaps.push({ a: a.t, b: b.t, ox: +ox.toFixed(1), oy: +oy.toFixed(1) });
      }
    }
    return { rows: rows.length, width: WIDTH, containerH: box.clientHeight,
             textCount: texts.length, overlapCount: overlaps.length,
             overlaps: overlaps.slice(0, 24) };
  }
  return measure();
})()