/* 甘特图探针：注入合成报告 → 画甘特图 → 实测文字包围盒重叠。
   返回 {rows, containerH, overlaps:[{a,b,dx,dy}], overlapCount} */
(async () => {
  // ---- 1. 合成一份两日报告（贴近用户实际场景：顺德，含幼儿）----
  const report = {
    days: [
      { date: '2026-12-12', weekday: '周六', timeline: [
        { time: '09:30', end_time: '11:00', place: '民信老铺·清晖园店', category: '餐饮', meal: '早餐' },
        { time: '11:15', end_time: '13:00', place: '清晖园', category: '景点' },
        { time: '13:15', end_time: '14:45', place: '龙的船馆', category: '餐饮', meal: '午餐' },
        { time: '15:30', end_time: '17:30', place: '顺峰山公园', category: '景点' },
        { time: '18:00', end_time: '19:30', place: '大门公饭店·传统顺德菜', category: '餐饮', meal: '晚餐' },
        { time: '20:00', end_time: '21:30', place: '某沐足馆', category: '按摩' },
      ]},
      { date: '2026-12-13', weekday: '周日', timeline: [
        { time: '09:30', end_time: '11:00', place: '仁信老铺', category: '餐饮', meal: '早餐' },
        { time: '11:15', end_time: '13:00', place: '逢简水乡', category: '景点' },
        { time: '13:30', end_time: '15:00', place: '大门公饭店·传统顺德菜', category: '餐饮', meal: '午餐' },
        { time: '15:30', end_time: '17:00', place: '陈村花卉世界', category: '景点' },
        { time: '18:00', end_time: '19:30', place: "某海鲜酒楼", category: '餐饮', meal: '晚餐' },
      ]},
    ],
  };

  // ---- 2. 翻译成甘特行（与 app.js ganttRowsFromReport 同构）----
  const rows = [];
  report.days.forEach((dy, di) => {
    const label = String(dy.date).slice(5).replace('-', '/') + ' ' + (dy.weekday || '');
    (dy.timeline || []).forEach((it) => {
      rows.push({ title: it.place, category: it.category, day: di + 1,
        day_label: label, start_at: it.time, end_at: it.end_time, cost: 0 });
    });
  });

  // ---- 3. 建容器并画（修前/修后同一入口）----
  const cfg = window.__TV_PROBE || {};
  const WIDTH = Number(cfg.width || 700);
  let box = document.getElementById('tvGanttProbe');
  if (!box) {
    box = document.createElement('div');
    box.id = 'tvGanttProbe';
    box.className = 'chart lg';           // ★ 和真实页面一样的固定 320px 类
    document.body.appendChild(box);
  }
  box.style.cssText = `position:fixed;left:8px;top:8px;width:${WIDTH}px;z-index:99999;background:#fff;`;
  const inst = window.V5Travel.itineraryGantt(box, rows, {});
  await new Promise(r => setTimeout(r, 900));   // 等渲染 + resize

  // ---- 4. 实测文字包围盒重叠（zrender display list）----
  function measure() {
    const chart = window.V5Chart.get('tvGanttProbe') || inst;
    if (!chart) return { error: 'no chart instance' };
    const zr = chart.getZr();
    const list = zr.storage.getDisplayList(true) || [];
    const texts = [];
    for (const el of list) {
      // 只量「有文字内容」的元素（TText / zrender Text / 带 style.text 的）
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
      // 跳过空状态/图例之外的不可见元素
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
    // 两两求交
    const overlaps = [];
    for (let i = 0; i < texts.length; i++) {
      for (let j = i + 1; j < texts.length; j++) {
        const a = texts[i], b = texts[j];
        const ox = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x);
        const oy = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
        if (ox > 1 && oy > 1) {   // >1px 才算真重叠（排除贴边）
          overlaps.push({ a: a.t, b: b.t, ox: +ox.toFixed(1), oy: +oy.toFixed(1) });
        }
      }
    }
    return { textCount: texts.length, overlapCount: overlaps.length,
             overlaps: overlaps.slice(0, 20),
             containerH: box.clientHeight };
  }

  const m = measure();
  m.rows = rows.length;
  m.width = WIDTH;
  return m;
})()