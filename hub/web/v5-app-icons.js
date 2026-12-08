/* ================================================================
   AI 工作台 · 16 个服务的简笔 SVG 图标（统一风格）
   ---------------------------------------------------------------
   ★ 单色描边 currentColor → 自动适配明暗主题
   ★ viewBox 统一 0 0 64 64，主体占框 78%~92%（几何 + 光栅双重校验）
   ★ 无渐变 / 无阴影 / 无多色填充
   ★ 描边按图标大小分别定：主轮廓 2.1~2.9，细节线细于主轮廓
     （小图形主描边更粗，大图形更细 —— 这样 16 个渲染出来的
       墨迹面积才能拉平，见 WIDTHS 表）
   ★ 跨图标墨迹一致性比值 max/min < 1.30
   ---------------------------------------------------------------
   真源：hub/scripts/gen_app_icons.py（改图标请改那里再重跑）
   验收：hub/scripts/check_app_icons.py
   ================================================================ */

window.APP_ICONS = {
  trading: '<svg viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M6 4v48h52" stroke-width="1.8"/><rect x="15" y="30" width="8" height="13" rx="1.5"/><rect x="29" y="22" width="8" height="18" rx="1.5"/><rect x="43" y="12" width="8" height="25" rx="1.5"/><path d="M19 23v7M33 17v5M47 7v5" stroke-width="1.8"/><path d="M12 40l11-9 10 5 15-14"/><path d="M44 22h6v6" stroke-width="1.8"/></svg>',
  meeting: '<svg viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><rect x="14" y="6" width="20" height="32" rx="10"/><path d="M19 12h10M19 18h10M19 24h10M19 30h10" stroke-width="1.7"/><path d="M6 26v4a18 18 0 0 0 36 0v-4"/><path d="M24 48v8"/><path d="M14 56h20"/><path d="M42 22a9 9 0 0 1 0 20" stroke-width="1.7"/><path d="M50 16a17 17 0 0 1 0 32" stroke-width="1.7"/></svg>',
  news: '<svg viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="8" width="56" height="48" rx="3"/><path d="M46 8v8a4 4 0 0 0 4 4h6" stroke-width="1.4"/><path d="M11 17h26" stroke-width="1.4"/><path d="M40 25v24" stroke-width="1.4"/><path d="M13 42l7-14 6 9 5-6 6 11" stroke-width="1.4"/><path d="M45 33h9" stroke-width="1.4"/></svg>',
  plant: '<svg viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"><path d="M32 52V12"/><path d="M32 30c-10 0-17-7-17-15 9-2 17 4 17 15Z"/><path d="M32 39c10 0 17-7 17-15-9-2-17 4-17 15Z"/><path d="M18 19l12 9M46 28L34 37" stroke-width="2"/><path d="M5 52h54"/><path d="M23 56h18M27 60h10" stroke-width="2"/></svg>',
  fortune: '<svg viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><circle cx="32" cy="32" r="28"/><path d="M32 4a14 14 0 0 0 0 28 14 14 0 0 1 0 28"/><circle cx="32" cy="18" r="4" fill="currentColor" fill-opacity="0.10"/><circle cx="32" cy="46" r="4"/></svg>',
  schedule: '<svg viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><path d="M18 4v10M46 4v10"/><rect x="6" y="10" width="52" height="48" rx="4"/><path d="M6 24h52" stroke-width="1.4"/><path d="M32 24v34" stroke-width="1.4"/><path d="M6 40h14" stroke-width="1.4"/><rect x="11" y="28" width="7" height="7" rx="1.5" fill="currentColor" fill-opacity="0.35" stroke="none"/></svg>',
  finance: '<svg viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"><path d="M8 33l13-13 9 9 16-18"/><path d="M38 11h8v8" stroke-width="2"/><ellipse cx="32" cy="43" rx="20" ry="7.5"/><path d="M12 43v6c0 4.1 9 7.5 20 7.5s20-3.4 20-7.5v-6" stroke-width="2"/><path d="M15 55v3c0 3.7 7.6 6.5 17 6.5s17-2.8 17-6.5v-3" stroke-width="2"/></svg>',
  travel: '<svg viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="2.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="32" cy="32" r="28"/><path d="M42 22L37 37l-15 5 5-15Z"/><path d="M42 22L37 37l5-15Z" fill="currentColor" fill-opacity="0.10"/></svg>',
  health: '<svg viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M32 56S6 40 6 23a13 13 0 0 1 26-5 13 13 0 0 1 26 5c0 17-26 33-26 33Z"/><path d="M12 30h9l4-9 6 18 5-11 4 6h12"/><path d="M32 18v8M28 22h8" stroke-width="1.8"/></svg>',
  lottery: '<svg viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="2.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="22" cy="34" r="16"/><path d="M22 22v6M22 40v6M10 34h6M28 34h6" stroke-width="1.9"/><circle cx="48" cy="26" r="10"/><path d="M48 20v3M48 29v3M42 26h3M51 26h3" stroke-width="1.9"/><path d="M50 44l2.6 5.4 5.9.8-4.3 4.1 1 5.9-5.2-2.8-5.2 2.8 1-5.9-4.3-4.1 5.9-.8Z" stroke-width="1.9"/></svg>',
  novel: '<svg viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M32 16v36"/><path d="M32 21C26 16 17 13 6 16v32c11-3 20 0 26 4"/><path d="M32 21c6-5 15-8 26-5v32c-11-3-20 0-26 4"/><path d="M12 26h13M12 34h10" stroke-width="1.5"/><path d="M38 4l20 20-10 10-20-20Z"/><path d="M28 14l20 20" stroke-width="1.5"/></svg>',
  novel_publisher: '<svg viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="2.9" stroke-linecap="round" stroke-linejoin="round"><path d="M4 30L58 6 38 58l-9-19Z"/><path d="M29 39L58 6" stroke-width="2"/><path d="M29 39l-6 10" stroke-width="2"/><path d="M8 50h14M4 58h10M40 40l8 8" stroke-width="2"/></svg>',
  handwriting: '<svg viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M4 18c6-8 12-8 18 0s12 8 18 0 12-8 18 0"/><path d="M4 32c6-8 12-8 18 0s12 8 18 0 12-8 18 0"/><path d="M4 46c6-8 12-8 18 0s12 8 18 0 12-8 18 0"/><path d="M52 34l8 8-24 18-12 4 4-12Z"/><path d="M44 42l-6 16" stroke-width="1.5"/></svg>',
  imagegen: '<svg viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="8" width="48" height="44" rx="4"/><path d="M12 42l9-13 7 9 6-7 10 11" stroke-width="1.6"/><circle cx="40" cy="20" r="4" stroke-width="1.6"/><path d="M40 46l14-14 6 6-14 14-8 2Z"/><path d="M54 32l6 6" stroke-width="1.6"/></svg>',
  manju: '<svg viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="2.7" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="16" width="56" height="32" rx="3"/><path d="M12 10v6M32 10v6M52 10v6" stroke-width="1.9"/><path d="M12 48v6M32 48v6M52 48v6" stroke-width="1.9"/><circle cx="32" cy="29" r="6"/><path d="M25 40c0-4 3-7 7-7s7 3 7 7" stroke-width="1.9"/></svg>',
  docbeautify: '<svg viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M10 4h26l18 18v34a4 4 0 0 1-4 4H10a4 4 0 0 1-4-4V8a4 4 0 0 1 4-4Z"/><path d="M36 4v14a4 4 0 0 0 4 4h14" stroke-width="1.5"/><path d="M14 30h20M14 38h26M14 46h16" stroke-width="1.5"/><path d="M52 18l2.4 6.2 6.6.6-5 4.4 1.5 6.5-5.5-3.4-5.5 3.4 1.5-6.5-5-4.4 6.6-.6Z" stroke-width="1.5"/></svg>',
  pccleaner: '<svg viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><rect x="6" y="39" width="52" height="18" rx="3"/><circle cx="46" cy="48" r="2.4" fill="currentColor" stroke="none"/><path d="M13 48h15" stroke-width="1.7"/><path d="M26 36L45 11"/><path d="M18 36l6 6-5 6-6-6Z" stroke-width="1.7"/><path d="M52 22l2 5.4 5.4 2-5.4 2L52 36.8l-2-5.4-5.4-2 5.4-2Z" stroke-width="1.7" fill="currentColor" fill-opacity="0.14"/></svg>',
};

/* 取图标 SVG；size 为像素边长（默认 64） */
window.appIconSvg = function (id, size) {
  const s = window.APP_ICONS[id];
  if (!s) return '';
  return s.replace('<svg ', `<svg width="${size || 64}" height="${size || 64}" `);
};
