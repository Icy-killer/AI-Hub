/* ============================================================
   AI-Hub · 健康医疗 · **扁平 SVG 示意图库**
   ---------------------------------------------------------------
   为什么不用 emoji：
     emoji 在 macOS 上会走 Apple 自己的彩色立体字体渲染，和
     整套扁平 UI 格格不入，而且无法表达"数据/时间轴/配比"这类
     信息。→ 一律用内联 SVG。

   为什么不用本地出图服务（imagegen）：
     本地 FLUX 出 1024×1024 要 ~400 秒，且是概率性的 —— 同
     一个问题两次出图不一样，做"示意图"不可靠。医疗示意图要的是
     **稳定、可读、可控**的示意图，不是插画。

   用法：
     HealthDiagrams.svg('sleep')      → SVG 字符串
     HealthDiagrams.pick(text, hints) → {key, svg, title, caption}
   ============================================================ */
(function (global) {
  'use strict';

  /* ---- 调色：全部用 currentColor / CSS 变量，明暗自动适配 ---- */
  const C = {
    accent: 'var(--ui-accent-text, #0B8159)',
    accentFill: 'var(--ui-accent-soft, rgba(11,129,89,.10))',
    warn: 'var(--t-warn, #B8791C)',
    warnFill: 'var(--t-warn-soft, rgba(184,121,28,.12))',
    alarm: 'var(--t-alarm, #C4472E)',
    alarmFill: 'var(--t-alarm-soft, rgba(196,71,46,.12))',
    ok: 'var(--ui-accent-text, #0B8159)',
    ink: 'var(--ui-text, #16202A)',
    ink2: 'var(--ui-text-2, #3D4A56)',
    ink3: 'var(--ui-text-3, #55636F)',
    line: 'var(--ui-line-2, rgba(16,28,38,.15))',
    lineSoft: 'var(--ui-line, rgba(16,28,38,.09))',
    surface: 'var(--ui-bg-elev, #F6F8FA)',
  };

  const W = 320, H = 180;

  function open(inner, extra) {
    return `<svg class="hc-dia" viewBox="0 0 ${W} ${H}" xmlns="http://www.w3.org/2000/svg"
      role="img" aria-hidden="true" preserveAspectRatio="xMidYMid meet"${extra || ''}>
${inner}
</svg>`;
  }

  /* ============================================================
     各个示意图
     ============================================================ */

  /* ---- 1. 睡眠：24 小时作息时间轴 ---- */
  function diaSleep() {
    let g = '';
    // 底轴
    g += `<line x1="28" y1="126" x2="292" y2="126" stroke="${C.line}" stroke-width="1"/>`;
    for (let h = 0; h <= 24; h += 3) {
      const x = 28 + (h / 24) * 264;
      g += `<line x1="${x}" y1="126" x2="${x}" y2="132" stroke="${C.line}" stroke-width="1"/>`;
      g += `<text x="${x}" y="145" fill="${C.ink3}" font-size="10" text-anchor="middle"
        font-family="system-ui,-apple-system,sans-serif">${h}</text>`;
    }
    g += `<text x="160" y="164" fill="${C.ink3}" font-size="10" text-anchor="middle"
      font-family="system-ui,-apple-system,sans-serif">一天 24 小时（建议睡眠 7–9 小时）</text>`;

    // 睡眠段（23:00 - 07:00）
    const sx = 28 + (23 / 24) * 264;
    const sw = (8 / 24) * 264;
    g += `<rect x="${sx}" y="108" width="${sw}" height="16" rx="4"
      fill="${C.accentFill}" stroke="${C.accent}" stroke-width="1.2"/>`;
    g += `<text x="${sx + sw / 2}" y="120" fill="${C.accent}" font-size="10"
      text-anchor="middle" font-weight="600" font-family="system-ui,-apple-system,sans-serif">睡眠 8h</text>`;

    // 三餐
    const meals = [[8, '早餐', C.ok], [12, '午餐', C.warn], [18, '晚餐', C.warn]];
    meals.forEach(([h, label, col]) => {
      const x = 28 + (h / 24) * 264;
      g += `<circle cx="${x}" cy="60" r="12" fill="${col === C.ok ? C.accentFill : C.warnFill}"
        stroke="${col}" stroke-width="1.2"/>`;
      g += `<text x="${x}" y="64" fill="${col}" font-size="10" text-anchor="middle"
        font-weight="600" font-family="system-ui,-apple-system,sans-serif">${label.slice(0, 1)}</text>`;
      g += `<text x="${x}" y="84" fill="${C.ink3}" font-size="9.5" text-anchor="middle"
        font-family="system-ui,-apple-system,sans-serif">${label}</text>`;
    });

    // 运动 / 屏幕
    const x2 = 28 + (19 / 24) * 264;
    g += `<rect x="${x2 - 22}" y="48" width="44" height="18" rx="4"
      fill="${C.warnFill}" stroke="${C.warn}" stroke-width="1.2"/>`;
    g += `<text x="${x2}" y="61" fill="${C.warn}" font-size="9.5" text-anchor="middle"
      font-family="system-ui,-apple-system,sans-serif">运动</text>`;
    const x3 = 28 + (21.5 / 24) * 264;
    g += `<rect x="${x3 - 24}" y="48" width="48" height="18" rx="4"
      fill="${C.alarmFill}" stroke="${C.alarm}" stroke-width="1.2"/>`;
    g += `<text x="${x3}" y="61" fill="${C.alarm}" font-size="9.5" text-anchor="middle"
      font-family="system-ui,-apple-system,sans-serif">屏幕</text>`;

    // 标题
    g += `<text x="20" y="26" fill="${C.ink}" font-size="12" font-weight="700"
      font-family="system-ui,-apple-system,sans-serif">建议作息时间轴</text>`;
    return open(g);
  }

  /* ---- 2. 饮食：餐盘配比图 ---- */
  function diaPlate() {
    const cx = 92, cy = 92, r = 58;
    let g = '';
    // 盘子外圈
    g += `<circle cx="${cx}" cy="${cy}" r="${r}" fill="${C.surface}" stroke="${C.line}" stroke-width="1"/>`;
    // 扇形（用 path 画扇区）
    const seg = (a0, a1, col, label, pct) => {
      const p0 = polar(cx, cy, r, a0), p1 = polar(cx, cy, r, a1);
      const large = (a1 - a0) > 180 ? 1 : 0;
      return `<path d="M ${cx} ${cy} L ${p0.x} ${p0.y} A ${r} ${r} 0 ${large} 0 ${p1.x} ${p1.y} Z"
        fill="${col}" stroke="${C.surface}" stroke-width="2"/>
        <text x="${label.x}" y="${label.y}" fill="${C.ink}" font-size="10.5" font-weight="600"
          text-anchor="middle" font-family="system-ui,-apple-system,sans-serif">${label.t}</text>
        <text x="${label.x}" y="${label.y + 13}" fill="${C.ink3}" font-size="9.5"
          text-anchor="middle" font-family="system-ui,-apple-system,sans-serif">${pct}</text>`;
    };
    g += seg(-90, 18, C.accentFill, { x: 62, y: 74, t: '蔬菜' }, '½ 餐盘');
    g += seg(18, 126, C.warnFill, { x: 122, y: 92, t: '蛋白' }, '¼ 餐盘');
    g += seg(126, 198, 'var(--ui-bg-sunken, #E3E8ED)', { x: 96, y: 136, t: '主食' }, '¼ 餐盘');
    g += seg(198, 270, C.alarmFill, { x: 46, y: 116, t: '油脂糖' }, '少量');

    // 右侧图例
    const legend = [['蔬菜', C.accentFill, C.accent], ['优质蛋白', C.warnFill, C.warn],
      ['全谷主食', 'var(--ui-bg-sunken, #E3E8ED)', C.ink2], ['油脂 / 糖', C.alarmFill, C.alarm]];
    g += `<text x="176" y="30" fill="${C.ink}" font-size="12" font-weight="700"
      font-family="system-ui,-apple-system,sans-serif">餐盘配比</text>`;
    legend.forEach((l, i) => {
      const y = 48 + i * 26;
      g += `<rect x="176" y="${y - 9}" width="13" height="13" rx="3" fill="${l[1]}"
        stroke="${l[2]}" stroke-width="1"/>`;
      g += `<text x="196" y="${y + 1}" fill="${C.ink2}" font-size="10.5"
        font-family="system-ui,-apple-system,sans-serif">${l[0]}</text>`;
    });
    g += `<text x="176" y="160" fill="${C.ink3}" font-size="9.5"
      font-family="system-ui,-apple-system,sans-serif">先吃蔬菜和蛋白，最后碳水</text>`;
    return open(g);
  }

  /* ---- 3. 运动：每周训练频次 ---- */
  function diaTraining() {
    let g = '';
    g += `<text x="20" y="26" fill="${C.ink}" font-size="12" font-weight="700"
      font-family="system-ui,-apple-system,sans-serif">每周训练频次（推荐）</text>`;
    const days = ['一', '二', '三', '四', '五', '六', '日'];
    const plan = [
      { t: '有氧', c: C.accentFill, s: C.accent, dur: '30 min' },
      { t: '力量', c: C.warnFill, s: C.warn, dur: '30 min' },
      { t: '有氧', c: C.accentFill, s: C.accent, dur: '30 min' },
      { t: '休息', c: 'var(--ui-bg-sunken, #E3E8ED)', s: C.ink3, dur: '拉伸' },
      { t: '力量', c: C.warnFill, s: C.warn, dur: '40 min' },
      { t: '户外', c: C.accentFill, s: C.accent, dur: '45 min' },
      { t: '休息', c: 'var(--ui-bg-sunken, #E3E8ED)', s: C.ink3, dur: '活动' },
    ];
    days.forEach((d, i) => {
      const x = 24 + i * 41, y = 52, w = 34, h = 46;
      g += `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="6"
        fill="${plan[i].c}" stroke="${plan[i].s}" stroke-width="1.2"/>`;
      g += `<text x="${x + w / 2}" y="${y + 20}" fill="${plan[i].s}" font-size="10.5"
        text-anchor="middle" font-weight="600" font-family="system-ui,-apple-system,sans-serif">${plan[i].t}</text>`;
      g += `<text x="${x + w / 2}" y="${y + 34}" fill="${C.ink3}" font-size="8.5"
        text-anchor="middle" font-family="system-ui,-apple-system,sans-serif">${plan[i].dur}</text>`;
      g += `<text x="${x + w / 2}" y="${y + 62}" fill="${C.ink3}" font-size="10"
        text-anchor="middle" font-family="system-ui,-apple-system,sans-serif">${d}</text>`;
    });
    // 汇总条
    g += `<rect x="24" y="132" width="272" height="14" rx="7" fill="${C.surface}" stroke="${C.lineSoft}" stroke-width="1"/>`;
    const segs = [[0, 124, C.accentFill, C.accent], [124, 186, C.warnFill, C.warn],
      [186, 248, C.accentFill, C.accent], [248, 272, 'var(--ui-bg-sunken, #E3E8ED)', C.ink3]];
    segs.forEach(s => {
      g += `<rect x="${24 + s[0]}" y="132" width="${s[1] - s[0]}" height="14" rx="7"
        fill="${s[2]}" stroke="${s[3]}" stroke-width="1"/>`;
    });
    g += `<text x="24" y="164" fill="${C.ink3}" font-size="9.5"
      font-family="system-ui,-apple-system,sans-serif">中强度 ≥150 分钟/周 · 力量训练 ≥2 次 · 每天步数 ≥6000</text>`;
    return open(g);
  }

  /* ---- 4. 血压：波动示意 ---- */
  function diaBloodPressure() {
    let g = '';
    g += `<text x="20" y="26" fill="${C.ink}" font-size="12" font-weight="700"
      font-family="system-ui,-apple-system,sans-serif">血压波动与目标区间</text>`;
    // 目标带 90-120
    const top = 40, h = 96, x0 = 40, x1 = 300;
    const y = (v) => top + h - ((v - 60) / (160 - 60)) * h;
    g += `<rect x="${x0}" y="${y(120)}" width="${x1 - x0}" height="${y(90) - y(120)}"
      fill="${C.accentFill}" stroke="${C.accent}" stroke-width="1"/>`;
    g += `<text x="${x1 - 4}" y="${y(120) + 14}" fill="${C.accent}" font-size="9.5"
      text-anchor="end" font-weight="600" font-family="system-ui,-apple-system,sans-serif">目标区 90–120</text>`;
    // 轴
    g += `<line x1="${x0}" y1="${top}" x2="${x0}" y2="${top + h}" stroke="${C.line}" stroke-width="1"/>`;
    [60, 90, 120, 160].forEach(v => {
      g += `<line x1="${x0 - 5}" y1="${y(v)}" x2="${x0}" y2="${y(v)}" stroke="${C.line}" stroke-width="1"/>`;
      g += `<text x="${x0 - 10}" y="${y(v) + 3.5}" fill="${C.ink3}" font-size="9.5"
        text-anchor="end" font-family="system-ui,-apple-system,sans-serif">${v}</text>`;
    });
    // 折线
    const pts = [[0, 118], [1, 124], [2, 131], [3, 138], [4, 128], [5, 119], [6, 113], [7, 106]];
    const d = pts.map((p, i) => `${i ? 'L' : 'M'} ${x0 + (p[0] / 7) * (x1 - x0)} ${y(p[1])}`).join(' ');
    g += `<path d="${d}" fill="none" stroke="${C.alarm}" stroke-width="2" stroke-linejoin="round"/>`;
    pts.forEach(p => {
      g += `<circle cx="${x0 + (p[0] / 7) * (x1 - x0)}" cy="${y(p[1])}" r="3"
        fill="${C.alarm}" stroke="var(--ui-bg-elev, #F6F8FA)" stroke-width="1.5"/>`;
    });
    g += `<text x="${x0}" y="${top + h + 18}" fill="${C.ink3}" font-size="9.5"
      font-family="system-ui,-apple-system,sans-serif">连续 7 天晨起血压（收缩压，mmHg）· 关注晨峰与夜间下降</text>`;
    return open(g);
  }

  /* ---- 5. 体重 / 代谢：体重曲线与目标体重 ---- */
  function diaWeight() {
    let g = '';
    g += `<text x="20" y="26" fill="${C.ink}" font-size="12" font-weight="700"
      font-family="system-ui,-apple-system,sans-serif">体重变化与目标区间</text>`;
    const x0 = 40, x1 = 300, top = 40, h = 96;
    const y = (v) => top + h - ((v - 55) / (95 - 55)) * h;
    // 目标带 BMI 正常上限
    g += `<rect x="${x0}" y="${y(72)}" width="${x1 - x0}" height="${y(60) - y(72)}"
      fill="${C.accentFill}" stroke="${C.accent}" stroke-width="1"/>`;
    g += `<text x="${x1 - 4}" y="${y(72) + 13}" fill="${C.accent}" font-size="9.5"
      text-anchor="end" font-weight="600" font-family="system-ui,-apple-system,sans-serif">目标体重区间</text>`;
    g += `<line x1="${x0}" y1="${top}" x2="${x0}" y2="${top + h}" stroke="${C.line}" stroke-width="1"/>`;
    [55, 60, 72, 95].forEach(v => {
      g += `<line x1="${x0 - 5}" y1="${y(v)}" x2="${x0}" y2="${y(v)}" stroke="${C.line}" stroke-width="1"/>`;
      g += `<text x="${x0 - 10}" y="${y(v) + 3.5}" fill="${C.ink3}" font-size="9.5"
        text-anchor="end" font-family="system-ui,-apple-system,sans-serif">${v}</text>`;
    });
    const pts = [[0, 84], [1, 82], [2, 79], [3, 77], [4, 74], [5, 72], [6, 69], [7, 67]];
    const d = pts.map((p, i) => `${i ? 'L' : 'M'} ${x0 + (p[0] / 7) * (x1 - x0)} ${y(p[1])}`).join(' ');
    g += `<path d="${d}" fill="none" stroke="${C.accent}" stroke-width="2" stroke-linejoin="round"/>`;
    pts.forEach(p => {
      g += `<circle cx="${x0 + (p[0] / 7) * (x1 - x0)}" cy="${y(p[1])}" r="3"
        fill="${C.accent}" stroke="var(--ui-bg-elev, #F6F8FA)" stroke-width="1.5"/>`;
    });
    g += `<text x="${x0}" y="${top + h + 18}" fill="${C.ink3}" font-size="9.5"
      font-family="system-ui,-apple-system,sans-serif">近 8 次体重（kg）· 每周下降 0.5–1 kg 更可持续</text>`;
    return open(g);
  }

  /* ---- 6. 血糖 / 代谢：血糖波动 ---- */
  function diaGlucose() {
    let g = '';
    g += `<text x="20" y="26" fill="${C.ink}" font-size="12" font-weight="700"
      font-family="system-ui,-apple-system,sans-serif">餐后血糖波动</text>`;
    const x0 = 40, x1 = 300, top = 42, h = 92;
    const y = (v) => top + h - ((v - 3) / (12 - 3)) * h;
    g += `<rect x="${x0}" y="${y(7.8)}" width="${x1 - x0}" height="${y(3.9) - y(7.8)}"
      fill="${C.accentFill}" stroke="${C.accent}" stroke-width="1"/>`;
    g += `<text x="${x1 - 4}" y="${y(7.8) + 13}" fill="${C.accent}" font-size="9.5"
      text-anchor="end" font-weight="600" font-family="system-ui,-apple-system,sans-serif">目标上限 7.8</text>`;
    g += `<line x1="${x0}" y1="${top}" x2="${x0}" y2="${top + h}" stroke="${C.line}" stroke-width="1"/>`;
    [3, 6, 9, 12].forEach(v => {
      g += `<line x1="${x0 - 5}" y1="${y(v)}" x2="${x0}" y2="${y(v)}" stroke="${C.line}" stroke-width="1"/>`;
      g += `<text x="${x0 - 10}" y="${y(v) + 3.5}" fill="${C.ink3}" font-size="9.5"
        text-anchor="end" font-family="system-ui,-apple-system,sans-serif">${v}</text>`;
    });
    // 两条：控制良好 vs 控制不佳
    const good = [[0, 5], [1, 8.5], [2, 6], [3, 5.4], [4, 4.8]];
    const bad = [[0, 6], [1, 11.2], [2, 9.4], [3, 7.2], [4, 6.4]];
    const path = (pts, col) => pts.map((p, i) =>
      `${i ? 'L' : 'M'} ${x0 + (p[0] / 4) * (x1 - x0)} ${y(p[1])}`).join(' ');
    g += `<path d="${path(bad, C.alarm)}" fill="none" stroke="${C.alarm}" stroke-width="2"
      stroke-dasharray="5 3"/>`;
    g += `<path d="${path(good, C.accent)}" fill="none" stroke="${C.accent}" stroke-width="2"/>`;
    g += `<text x="${x0 + 6}" y="${y(11.6)}" fill="${C.alarm}" font-size="9.5"
      font-family="system-ui,-apple-system,sans-serif">控制不佳</text>`;
    g += `<text x="${x0 + 6}" y="${y(4.2)}" fill="${C.accent}" font-size="9.5"
      font-family="system-ui,-apple-system,sans-serif">控制良好</text>`;
    g += `<text x="${x0}" y="${top + h + 18}" fill="${C.ink3}" font-size="9.5"
      font-family="system-ui,-apple-system,sans-serif">空腹 → 餐后 2 小时（mmol/L）</text>`;
    return open(g);
  }

  /* ---- 7. 红旗就医决策树 ---- */
  function diaRedFlag() {
    let g = '';
    g += `<text x="20" y="26" fill="${C.ink}" font-size="12" font-weight="700"
      font-family="system-ui,-apple-system,sans-serif">何时必须就医</text>`;
    const box = (x, y, w, h, col, fill, txt, tcol) =>
      `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="7" fill="${fill}" stroke="${col}"
        stroke-width="1.3"/><text x="${x + w / 2}" y="${y + h / 2 + 4}" fill="${tcol || C.ink}"
        font-size="10.5" text-anchor="middle" font-weight="600"
        font-family="system-ui,-apple-system,sans-serif">${txt}</text>`;
    g += box(16, 42, 76, 30, C.ink3, 'var(--ui-bg-sunken, #E3E8ED)', '出现症状');
    g += box(122, 42, 76, 30, C.warn, C.warnFill, '稳定 1 天');
    g += box(228, 42, 76, 30, C.alarm, C.alarmFill, '立即就医');
    g += `<line x1="92" y1="57" x2="118" y2="57" stroke="${C.line}" stroke-width="1.2"/>`;
    g += `<line x1="198" y1="57" x2="224" y2="57" stroke="${C.line}" stroke-width="1.2"/>`;
    g += `<text x="105" y="51" fill="${C.ink3}" font-size="9" text-anchor="middle"
      font-family="system-ui,-apple-system,sans-serif">是</text>`;
    g += `<text x="211" y="51" fill="${C.ink3}" font-size="9" text-anchor="middle"
      font-family="system-ui,-apple-system,sans-serif">否</text>`;
    // 红旗症状清单
    const flags = ['胸痛 / 呼吸困难', '一侧肢体无力麻木', '意识改变 / 剧烈头痛',
      '呕血 / 黑便', '持续高热不退'];
    g += `<text x="20" y="98" fill="${C.ink2}" font-size="10.5" font-weight="600"
      font-family="system-ui,-apple-system,sans-serif">红旗症状（出现任一即就医）</text>`;
    flags.forEach((f, i) => {
      const x = 20 + (i % 3) * 96, y = 108 + Math.floor(i / 3) * 26;
      g += `<circle cx="${x + 5}" cy="${y + 6}" r="3.5" fill="${C.alarmFill}" stroke="${C.alarm}" stroke-width="1"/>`;
      g += `<text x="${x + 14}" y="${y + 10}" fill="${C.ink2}" font-size="9.5"
        font-family="system-ui,-apple-system,sans-serif">${f}</text>`;
    });
    return open(g);
  }

  /* ---- 8. 体检报告解读：指标箭头概览 ---- */
  function diaMetrics() {
    let g = '';
    g += `<text x="20" y="26" fill="${C.ink}" font-size="12" font-weight="700"
      font-family="system-ui,-apple-system,sans-serif">关键指标一览</text>`;
    const rows = [
      ['收缩压', '128', 'mmHg', 'normal'],
      ['空腹血糖', '5.4', 'mmol/L', 'normal'],
      ['甘油三酯', '2.3', 'mmol/L', 'warn'],
      ['低密度脂蛋白', '3.9', 'mmol/L', 'bad'],
      ['尿酸', '421', 'μmol/L', 'warn'],
      ['BMI', '24.6', 'kg/m²', 'normal'],
    ];
    const badge = { normal: [C.accentFill, C.accent, '正常'], warn: [C.warnFill, C.warn, '偏高'], bad: [C.alarmFill, C.alarm, '偏高'] };
    rows.forEach((r, i) => {
      const y = 44 + i * 21;
      const b = badge[r[3]];
      g += `<text x="20" y="${y + 10}" fill="${C.ink2}" font-size="10"
        font-family="system-ui,-apple-system,sans-serif">${r[0]}</text>`;
      g += `<text x="140" y="${y + 10}" fill="${C.ink}" font-size="10.5" font-weight="600"
        text-anchor="end" font-family="system-ui,-apple-system,sans-serif">${r[1]}</text>`;
      g += `<text x="146" y="${y + 10}" fill="${C.ink3}" font-size="9"
        font-family="system-ui,-apple-system,sans-serif">${r[2]}</text>`;
      g += `<rect x="252" y="${y + 1}" width="52" height="14" rx="7" fill="${b[0]}" stroke="${b[1]}" stroke-width="1"/>`;
      g += `<text x="278" y="${y + 11}" fill="${b[1]}" font-size="9" text-anchor="middle"
        font-weight="600" font-family="system-ui,-apple-system,sans-serif">${b[2]}</text>`;
    });
    return open(g);
  }

  /* ---- 9. 复查时间线 ---- */
  function diaFollowup() {
    let g = '';
    g += `<text x="20" y="26" fill="${C.ink}" font-size="12" font-weight="700"
      font-family="system-ui,-apple-system,sans-serif">随访与复查安排</text>`;
    const line = 100;
    g += `<line x1="30" y1="${line}" x2="290" y2="${line}" stroke="${C.line}" stroke-width="1.4"/>`;
    const steps = [
      ['现在', '启动干预', C.accentFill, C.accent],
      ['1 个月', '看依从性', C.warnFill, C.warn],
      ['3 个月', '复查指标', C.warnFill, C.warn],
      ['6 个月', '评估方案', C.alarmFill, C.alarm],
    ];
    steps.forEach((s, i) => {
      const x = 40 + i * 68;
      g += `<circle cx="${x}" cy="${line}" r="9" fill="${s[2]}" stroke="${s[3]}" stroke-width="1.6"/>`;
      g += `<circle cx="${x}" cy="${line}" r="3.4" fill="${s[3]}"/>`;
      const up = i % 2 === 0;
      const ty = up ? line - 32 : line + 26;
      const lty = up ? line - 14 : line + 16;
      g += `<line x1="${x}" y1="${line + (up ? -9 : 9)}" x2="${x}" y2="${lty}" stroke="${s[3]}" stroke-width="1"/>`;
      g += `<text x="${x}" y="${ty}" fill="${C.ink}" font-size="10" text-anchor="middle"
        font-weight="700" font-family="system-ui,-apple-system,sans-serif">${s[0]}</text>`;
      g += `<text x="${x}" y="${ty + 13}" fill="${C.ink3}" font-size="9" text-anchor="middle"
        font-family="system-ui,-apple-system,sans-serif">${s[1]}</text>`;
    });
    g += `<text x="30" y="164" fill="${C.ink3}" font-size="9.5"
      font-family="system-ui,-apple-system,sans-serif">指标变化需要时间 —— 别在两周就下结论</text>`;
    return open(g);
  }

  /* ---- 10. 通用四象限（生活方式） ---- */
  function diaQuadrant() {
    let g = '';
    g += `<text x="20" y="26" fill="${C.ink}" font-size="12" font-weight="700"
      font-family="system-ui,-apple-system,sans-serif">生活方式四象限</text>`;
    const cells = [
      ['饮食', 24, 46, C.accentFill, C.accent],
      ['运动', 168, 46, C.warnFill, C.warn],
      ['睡眠', 24, 112, 'var(--ui-bg-sunken, #E3E8ED)', C.ink2],
      ['压力', 168, 112, C.alarmFill, C.alarm],
    ];
    cells.forEach(c => {
      g += `<rect x="${c[1]}" y="${c[2]}" width="128" height="54" rx="8"
        fill="${c[3]}" stroke="${c[4]}" stroke-width="1.2"/>`;
      g += `<text x="${c[1] + 14}" y="${c[2] + 22}" fill="${C.ink}" font-size="12" font-weight="700"
        font-family="system-ui,-apple-system,sans-serif">${c[0]}</text>`;
      g += `<rect x="${c[1] + 14}" y="${c[2] + 32}" width="60" height="7" rx="3.5"
        fill="var(--ui-bg, #EDF1F4)" stroke="${c[4]}" stroke-width="1"/>`;
      g += `<rect x="${c[1] + 14}" y="${c[2] + 32}" width="38" height="7" rx="3.5" fill="${c[4]}"/>`;
    });
    return open(g);
  }

  function polar(cx, cy, r, deg) {
    const rad = (deg - 90) * Math.PI / 180;
    return { x: cx + r * Math.cos(rad), y: cy + r * Math.sin(rad) };
  }

  /* ============================================================
     示意图注册表
     ============================================================ */
  const DIAGRAMS = {
    sleep: { svg: diaSleep, title: '作息时间轴参考', caption: '固定入睡时间比睡够时长更重要' },
    diet: { svg: diaPlate, title: '餐盘配比参考', caption: '蔬菜占一半，蛋白与主食各四分之一' },
    training: { svg: diaTraining, title: '每周训练频次参考', caption: '中强度有氧 ≥150 分钟/周，力量 ≥2 次' },
    bloodpressure: { svg: diaBloodPressure, title: '血压波动参考', caption: '连续 7 天晨起测量比单次更有意义' },
    weight: { svg: diaWeight, title: '体重管理参考', caption: '每周下降 0.5–1 kg 更可持续' },
    glucose: { svg: diaGlucose, title: '血糖控制参考', caption: '看餐后 2 小时是否回落到 7.8 以下' },
    redflag: { svg: diaRedFlag, title: '就医决策参考', caption: '命中任一红旗症状即就医' },
    metrics: { svg: diaMetrics, title: '指标一览参考', caption: '先把关键指标摆平，再谈生活方式' },
    followup: { svg: diaFollowup, title: '随访复查安排', caption: '给身体 3–6 个月时间' },
    quadrant: { svg: diaQuadrant, title: '生活方式四象限', caption: '饮食、运动、睡眠、压力一起改' },
  };

  /* ---- 关键词 → 示意图 的匹配表 ---- */
  const HINTS = [
    { key: 'redflag', kw: ['红旗', '就医', '急诊', '医院', '什么时候该看', '危险信号', '警示'] },
    { key: 'sleep', kw: ['睡眠', '失眠', '入睡', '作息', '熬夜', '早醒', '多梦', '午睡'] },
    { key: 'diet', kw: ['饮食', '吃', '餐', '营养', '蛋白', '热量', '减肥餐', '食物', '喝'] },
    { key: 'training', kw: ['运动', '训练', '锻炼', '健身', '跑步', '有氧', '力量', '体量', '步数'] },
    { key: 'bloodpressure', kw: ['血压', '收缩压', '舒张压', '高血压', 'sbp', 'dbp'] },
    { key: 'weight', kw: ['体重', 'bmi', '肥胖', '超重', '腰围', '减重', '减脂', '瘦身', '胖', '体脂'] },
    { key: 'glucose', kw: ['血糖', '糖化', '糖尿病', 'hba1c', '胰岛素', '空腹血糖'] },
    { key: 'followup', kw: ['复查', '随访', '复诊', '多久', '什么时候', '监测', '定期'] },
    { key: 'metrics', kw: ['指标', '体检', '报告', '解读', '异常', '偏高', '超标'] },
    { key: 'quadrant', kw: ['生活方式', '四象限', '习惯', '作息饮食'] },
  ];

  const HealthDiagrams = {
    /** 直接拿某张图的 SVG 字符串 */
    svg(key) {
      const d = DIAGRAMS[key];
      return d ? d.svg() : '';
    },

    /** 全部可用 key */
    keys() { return Object.keys(DIAGRAMS); },

    /**
     * 根据文本 + 提示选一张最相关的图。
     * @param {string} text   主文本（结论/建议全文）
     * @param {string[]} hints 额外的关键词（如分区标题）
     * @returns {{key:string, svg:string, title:string, caption:string}|null}
     */
    pick(text, hints) {
      const hay = ((text || '') + ' ' + (hints || []).join(' ')).toLowerCase();
      if (!hay.trim()) return null;
      let best = null, bestScore = 0;
      HINTS.forEach(h => {
        let score = 0;
        h.kw.forEach(k => {
          if (hay.includes(k.toLowerCase())) score += k.length >= 3 ? 2 : 1;
        });
        if (score > bestScore) { bestScore = score; best = h.key; }
      });
      if (!best) return null;
      const d = DIAGRAMS[best];
      return { key: best, svg: d.svg(), title: d.title, caption: d.caption };
    },

    /** 渲染成一个可直接插进 DOM 的 HTML 片段 */
    html(key, extraClass) {
      const d = DIAGRAMS[key];
      if (!d) return '';
      return `<figure class="hc-dia-fig ${extraClass || ''}">
        ${d.svg()}
        <figcaption class="hc-dia-cap">
          <span class="hc-dia-t">${d.title}</span>
          <span class="hc-dia-s">${d.caption}</span>
        </figcaption>
      </figure>`;
    },

    /**
     * 自动匹配 + 渲染 HTML。
     * @param {string} text
     * @param {string[]} hints
     */
    htmlFor(text, hints) {
      const p = this.pick(text, hints);
      if (!p) return '';
      return this.html(p.key);
    },
  };

  global.HealthDiagrams = HealthDiagrams;
})(window);
