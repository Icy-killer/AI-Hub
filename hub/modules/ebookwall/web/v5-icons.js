/* ================================================================
   ★ 2026-12-04 扁平单色图标库
   ---------------------------------------------------------------
   用户反馈：「各个图标现在还是拟物风格+光晕特效，
   我说了要全部换扁平风格+无光晕的，而且图标有明显的 iPhone 化 感觉」

   ★ 根因：用的是 **emoji**（💼🌿📈🎨🎬⚙️📊📋…）。
     emoji 在 macOS/iOS 上由系统渲染成 **Apple 立体拟物图标**
     （有高光、有阴影、有圆角渐变）→ 这就是「iPhone 化感觉」的来源。
     ★ emoji 不是「图标」，是「贴纸」—— 换个系统就长得不一样。

   → 改用**内联 SVG**：
     · 1.5px 描边（stroke），无填充 → 纯扁平线条图标
     · 24×24 网格，currentColor 跟随主题文字色
     · 无渐变、无阴影、无高光 → 永远不会「拟物」
     · 跨平台完全一致
   ================================================================ */

/* 每个图标：24×24 viewBox，stroke=currentColor，无 fill */
const ICON_PATHS = {
  /* —— 导航 / 一级页签 —— */
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  briefcase: '<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M3 12h18"/>',
  leaf: '<path d="M11 20A7 7 0 0 1 9.8 6.1C15.5 5 17 4.48 19 2c1 2 2 4.18 2 8 0 5.5-4.78 10-10 10Z"/><path d="M2 21c0-3 1.85-5.36 5.08-6"/>',
  chart: '<path d="M3 3v16a2 2 0 0 0 2 2h16"/><path d="M7 15l3.5-4 3 3L20 7"/>',
  palette: '<path d="M12 21a9 9 0 1 1 0-18c4.97 0 9 3.58 9 8 0 2.21-1.79 4-4 4h-1.5a2 2 0 0 0-1.5 3.33A2 2 0 0 1 12 21Z"/><circle cx="7.5" cy="11.5" r="1"/><circle cx="10.5" cy="7.5" r="1"/><circle cx="15" cy="8.5" r="1"/>',
  film: '<rect x="2" y="4" width="20" height="16" rx="2"/><path d="M7 4v16M17 4v16M2 9h5M2 15h5M17 9h5M17 15h5"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.6h.09A1.65 1.65 0 0 0 10 3.09V3a2 2 0 1 1 4 0v.09A1.65 1.65 0 0 0 15 4.6a1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9v.09A1.65 1.65 0 0 0 20.91 10H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z"/>',

  /* —— 应用卡片 —— */
  calendar: '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>',
  money: '<circle cx="12" cy="12" r="9"/><path d="M15 9.5a3 3 0 0 0-3-1.5c-1.66 0-3 1-3 2.25S12.34 12.5 14 12.5s3 1 3 2.25-1.34 2.25-3 2.25a3 3 0 0 1-3-1.5M12 6.5v11"/>',
  compass: '<circle cx="12" cy="12" r="9"/><path d="M16.24 7.76 14.12 14.12 7.76 16.24 9.88 9.88 16.24 7.76Z"/>',
  stethoscope: '<path d="M6 3v6a4 4 0 0 0 8 0V3"/><path d="M6 3H4M14 3h2"/><path d="M10 13v2a5 5 0 0 0 5 5 3 3 0 0 0 3-3v-2"/><circle cx="18" cy="12" r="2"/>',
  dice: '<rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="8.5" cy="8.5" r="1.2"/><circle cx="15.5" cy="8.5" r="1.2"/><circle cx="12" cy="12" r="1.2"/><circle cx="8.5" cy="15.5" r="1.2"/><circle cx="15.5" cy="15.5" r="1.2"/>',
  package: '<path d="m7.5 4.27 9 5.15M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/><path d="m3.3 7 8.7 5 8.7-5M12 22V12"/>',
  book: '<path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2Z"/>',
  chartbar: '<path d="M3 3v16a2 2 0 0 0 2 2h16"/><rect x="7" y="12" width="3" height="5" rx="1"/><rect x="12" y="8" width="3" height="9" rx="1"/><rect x="17" y="5" width="3" height="12" rx="1"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 16v-4M12 8h.01"/>',
  sliders: '<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6"/>',
  clipboard: '<rect x="8" y="2" width="8" height="4" rx="1"/><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/><path d="M9 12h6M9 16h4"/>',
  refresh: '<path d="M21 12a9 9 0 1 1-2.64-6.36M21 3v6h-6"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>',
  box: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  dot: '<circle cx="12" cy="12" r="4"/>',
  circle: '<circle cx="12" cy="12" r="8"/>',
  play: '<path d="m6 3 14 9-14 9V3Z"/>',
  stop: '<rect x="6" y="6" width="12" height="12" rx="2"/>',
  trash: '<path d="M3 6h18M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/>',
  food: '<path d="M4 3v7a3 3 0 0 0 6 0V3M7 10v11M16 3c-1.5 2-2 4-2 6s.5 3 2 3 2-1 2-3-.5-4-2-6ZM16 12v9"/>',
  coffee: '<path d="M4 8h13v6a5 5 0 0 1-5 5H9a5 5 0 0 1-5-5V8Z"/><path d="M17 9h1.5a2.5 2.5 0 0 1 0 5H17M6 2v3M10 2v3M14 2v3"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  arrow: '<path d="M5 12h14M12 5l7 7-7 7"/>',
  chat: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2Z"/>',
  bell: '<path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9M13.7 21a2 2 0 0 1-3.4 0"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/>',
  shield: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/>',
  database: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.66 3.58 3 8 3s8-1.34 8-3V5M4 12c0 1.66 3.58 3 8 3s8-1.34 8-3"/>',
  moon: '<path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8Z"/>',
  flask: '<path d="M9 3h6M10 3v6.5L4.6 18a2 2 0 0 0 1.7 3h11.4a2 2 0 0 0 1.7-3L14 9.5V3"/><path d="M7 15h10"/>',

  /* —— 2026-12-04 扩充：各模块残留 emoji 的扁平替身 ——
     全部 24×24 / stroke-only / 无填充无渐变无阴影 */

  /* 通用状态 / 提示 */
  warning: '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17h.01"/>',
  ban: '<circle cx="12" cy="12" r="9"/><path d="m5.6 5.6 12.8 12.8"/>',
  checkcircle: '<circle cx="12" cy="12" r="9"/><path d="m8.5 12 2.5 2.5 4.5-5"/>',
  alarm: '<circle cx="12" cy="13" r="8"/><path d="M12 9v4l2.5 2M5 3 2.5 6M19 3l2.5 3"/>',
  pin: '<path d="M12 21s7-5.6 7-11a7 7 0 1 0-14 0c0 5.4 7 11 7 11Z"/><circle cx="12" cy="10" r="2.5"/>',
  bulb: '<path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2h5c0-.8.4-1.5 1-2A6 6 0 0 0 12 3Z"/>',
  sparkle: '<path d="m12 3 1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3Z"/><path d="m18.5 15.5.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8.8-2.2Z"/>',

  /* 医疗 */
  scale: '<path d="M12 3v18M7 21h10"/><path d="M5 7h14l-2.2 6.5a4 4 0 0 1-7.6 0L7 7Z"/>',
  heartbeat: '<path d="M3 12h4l2-5 4 10 2-5h6"/>',
  ambulance: '<rect x="2" y="6" width="13" height="12" rx="2"/><path d="M15 10h3.5L21 13v5h-6"/><circle cx="6.5" cy="18.5" r="2"/><circle cx="17.5" cy="18.5" r="2"/><path d="M8 9v6M5 12h6"/>',
  microscope: '<path d="M6 21h12M8 21a4 4 0 0 0 8 0"/><path d="M9 3h3v6a3 3 0 0 1-6 0"/><path d="M11 9h3l4 8H7l4-8Z"/>',
  capsule: '<path d="M10.5 20.5 3.5 13.5a5 5 0 0 1 7-7l7 7a5 5 0 0 1-7 7Z"/><path d="m7 10 7 7"/>',
  dna: '<path d="M5 3c0 6 14 6 14 12M19 3c0 6-14 6-14 12M5 21c0-3 14-3 14-6"/><path d="M8 7h8M6.5 12h11M8 17h8"/>',
  doctor: '<circle cx="9" cy="7" r="3.2"/><path d="M3 20a6 6 0 0 1 12 0"/><path d="M17 9h6M20 6v6"/>',
  clipboardcheck: '<rect x="8" y="2" width="8" height="4" rx="1"/><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/><path d="m9 13 2 2 4-4"/>',

  /* 文档 / 内容 */
  file: '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8Z"/><path d="M14 3v5h5"/><path d="M9 13h6M9 17h4"/>',
  files: '<path d="M9 3H7a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h1"/><path d="M15 3h-2M15 3v4M15 3l4 4v10a2 2 0 0 1-2 2h-4a2 2 0 0 1-2-2"/><path d="M13 13h4M13 17h3"/>',
  upload: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="M7 9l5-5 5 5M12 4v12"/>',
  download: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="M7 11l5 5 5-5M12 16V4"/>',
  attachment: '<path d="M21 11.5 12.3 20.2a5 5 0 0 1-7-7l8.7-8.6a3.3 3.3 0 0 1 4.7 4.7l-8.7 8.6a1.7 1.7 0 0 1-2.4-2.4l8-8"/>',
  pen: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
  books: '<path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2Z"/><path d="M9 7h7M9 11h5"/>',
  notebook: '<path d="M6 3h12a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Z"/><path d="M8 3v18M11 8h6M11 12h6"/>',
  scissors: '<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M20 4 8.1 15.9M14.5 14.5 20 20M8.1 8.1 12 12"/>',
  wand: '<path d="m15 4 5 5M3 21 17.5 6.5"/><path d="M13 6 5 14l5 5 8-8Z"/><path d="M18 3v3M21.5 6.5h-3M18 10v3M21.5 13.5h-3"/>',
  pipeline: '<path d="M6 3v6M18 15v6"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="12" r="3"/><path d="M9 12h6"/>',
  gearfill: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M19.1 4.9 17 7M7 17l-2.1 2.1"/>',
  eye: '<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/>',
  layers: '<path d="m12 2 9 5-9 5-9-5 9-5Z"/><path d="m3 12 9 5 9-5M3 17l9 5 9-5"/>',
  tag: '<path d="M20.6 13.4 12 22l-9-9V3h10l7.6 7.6a2 2 0 0 1 0 2.8Z"/><circle cx="7.5" cy="7.5" r="1.3"/>',
  bookmark: '<path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2Z"/>',

  /* 出行 */
  car: '<path d="M5 17h14M6.5 17a1.8 1.8 0 1 1-3.6 0 1.8 1.8 0 0 1 3.6 0ZM21 17a1.8 1.8 0 1 1-3.6 0 1.8 1.8 0 0 1 3.6 0Z"/><path d="M3.5 17v-4l2-5.2A2 2 0 0 1 7.4 6h9.2a2 2 0 0 1 1.9 1.8l2 5.2v4"/><path d="M4 12h16"/>',
  location: '<path d="M12 21s7-5.6 7-11a7 7 0 1 0-14 0c0 5.4 7 11 7 11Z"/><circle cx="12" cy="10" r="2.5"/>',
  key: '<circle cx="8" cy="15" r="4"/><path d="m10.8 12.2 8-8 2 2-1.5 1.5 1.5 1.5-2 2-1.5-1.5-1.5 1.5-2-2"/><path d="m15.5 8.5 2 2"/>',
  phone: '<rect x="6" y="2" width="12" height="20" rx="2.5"/><path d="M11 18.5h2"/>',
  mountain: '<path d="m2 20 6.5-11 3.5 6 2.5-4L22 20Z"/><path d="m8.5 9 2 3.5"/>',
  shoe: '<path d="M2 17h20v2a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2Z"/><path d="M2 17V9.5c0-.6.5-1 1.1-1 .9 0 1.6.6 2 1.5l.8 2.2c.3.8 1 1.3 1.9 1.3H14a4 4 0 0 1 4 4"/>',
  karaoke: '<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 10a7 7 0 0 0 14 0"/><path d="M12 17v4M8.5 21h7"/>',
  massage: '<circle cx="12" cy="6" r="3"/><path d="M6 21v-4a6 6 0 0 1 12 0v4"/><path d="M9 12h6"/>',
  swimsuit: '<circle cx="12" cy="5" r="2.5"/><path d="M4 22c0-4 3.6-7 8-7s8 3 8 7"/><path d="M7 17h10"/>',
  plane: '<path d="M2 12 21 4l-5 8 5 8-19-8Z"/>',
  map: '<path d="m3 6 6-3 6 3 6-3v15l-6 3-6-3-6 3Z"/><path d="M9 3v15M15 6v15"/>',
  suitcase: '<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M9 7V5a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2"/><path d="M3 12h18"/>',
  ticket: '<path d="M3 9a2 2 0 0 0 0 6v3a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-3a2 2 0 0 0 0-6V6a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2Z"/><path d="M13 5v2M13 11v2M13 17v2"/>',

  /* 财务 */
  wallet: '<path d="M19 7V5a2 2 0 0 0-2-2H5a2 2 0 0 0 0 4h14a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5"/><circle cx="16.5" cy="13" r="1.2"/>',
  bank: '<path d="M3 9.5 12 4l9 5.5"/><path d="M5 10v8M9.5 10v8M14.5 10v8M19 10v8"/><path d="M3 21h18"/>',
  graduation: '<path d="M2 9 12 4l10 5-10 5Z"/><path d="M6 11.5V16c0 1.7 2.7 3 6 3s6-1.3 6-3v-4.5"/><path d="M22 9v6"/>',
  users: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0"/><path d="M16.5 5.2a3.5 3.5 0 0 1 0 6.6M17.5 14.5a6.5 6.5 0 0 1 4 5.5"/>',
  phonebook: '<path d="M6 3h12a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Z"/><path d="M8 7h8M8 11h8M8 15h5"/>',
  ruler: '<path d="M3.5 16.5 16.5 3.5l4 4-13 13Z"/><path d="m7 13 2 2M10 10l2 2M13 7l2 2"/>',
  lifebuoy: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4"/><path d="m5.6 5.6 3.8 3.8M14.6 14.6l3.8 3.8M18.4 5.6l-3.8 3.8M9.4 14.6l-3.8 3.8"/>',
  handdrag: '<path d="M11 5a1.5 1.5 0 0 1 3 0v6"/><path d="M14 11V9.5a1.5 1.5 0 0 1 3 0V12"/><path d="M17 12v-1a1.5 1.5 0 0 1 3 0v5a6 6 0 0 1-6 6h-1a6 6 0 0 1-6-6v-3"/><path d="M8 12V9.5a1.5 1.5 0 0 0-3 0V16"/><path d="M5 14v-1.5a1.5 1.5 0 0 0-3 0V16a6 6 0 0 0 2 4.5"/>',
  ladder: '<path d="M7 3v18M17 3v18"/><path d="M7 7h10M7 12h10M7 17h10"/>',
  swap: '<path d="M7 4v14M4 15l3 3 3-3M17 20V6M14 9l3-3 3 3"/>',
  list: '<path d="M8 6h13M8 12h13M8 18h13"/><path d="M3.5 6h.01M3.5 12h.01M3.5 18h.01"/>',
  piechart: '<path d="M21 12A9 9 0 1 1 12 3v9Z"/><path d="M15.5 3.6A9 9 0 0 1 20.4 8.5H12Z"/>',
  piecircle: '<circle cx="12" cy="12" r="9"/><path d="M12 3v9h9"/>',
  grid4: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><circle cx="17.5" cy="17.5" r="3.5"/>',
  water: '<path d="M12 3s6 6.3 6 10.2A6 6 0 0 1 6 13.2C6 9.3 12 3 12 3Z"/><path d="M9.5 13.5a2.5 2.5 0 0 0 2.5 2.5"/>',
  weather: '<circle cx="9" cy="9" r="3.5"/><path d="M9 2v1.5M9 14.5V16M2 9h1.5M14.5 9H16M4.2 4.2l1 1M12.8 12.8l1 1M13.8 4.2l-1 1M5.2 12.8l-1 1"/><path d="M11 20h7.5a3 3 0 0 0 0-6 4 4 0 0 0-7.6 1.3A2.4 2.4 0 0 0 11 20Z"/>',

  /* 其它 */
  calendarclock: '<path d="M16 2v4M8 2v4M3 10h18"/><path d="M3 6a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v4H3Z"/><circle cx="12" cy="15" r="4"/><path d="M12 13v2l1.5 1"/>',
  eyeopen: '<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/>',
  bot: '<rect x="4" y="7" width="16" height="12" rx="3"/><path d="M12 3v4M9 12h.01M15 12h.01M9.5 16h5"/><circle cx="12" cy="3" r="1.2"/>',
  sparkles: '<path d="m11 3 1.7 4.6L17.5 9l-4.8 1.4L11 15l-1.7-4.6L4.5 9l4.8-1.4L11 3Z"/><path d="m18 14 .9 2.4 2.4.9-2.4.9-.9 2.4-.9-2.4-2.4-.9 2.4-.9L18 14Z"/>',
  circlecheck: '<circle cx="12" cy="12" r="9"/><path d="m8.5 12 2.5 2.5 4.5-5"/>',
  circlewarn: '<circle cx="12" cy="12" r="9"/><path d="M12 7.5v5M12 16h.01"/>',
  redcircle: '<circle cx="12" cy="12" r="8.5"/>',
  target: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1.4"/>',
  bookmarktabs: '<path d="M4 4h16v16l-8-4-8 4Z"/>',
  fire: '<path d="M12 22a6 6 0 0 0 6-6c0-5-4-6-4-10 0 0-3 1.5-3 5 0 2-1.5 2.5-2 1.5-.5-1 0-2.5 0-2.5S5 12 5 16a7 7 0 0 0 7 6Z"/>',
  flame: '<path d="M12 22a6 6 0 0 0 6-6c0-5-4-6-4-10 0 0-3 1.5-3 5 0 2-1.5 2.5-2 1.5-.5-1 0-2.5 0-2.5S5 12 5 16a7 7 0 0 0 7 6Z"/>',
  ricebowl: '<path d="M4 11h16a8 8 0 0 1-8 8 8 8 0 0 1-8-8Z"/><path d="M8 7c0-1.5 2-1.5 2-3M13 7c0-1.5 2-1.5 2-3"/><path d="M3 21h18"/>',
  camera: '<path d="M3 8a2 2 0 0 1 2-2h2.5L9 4h6l1.5 2H19a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/><circle cx="12" cy="13" r="4"/>',
  sticky: '<path d="M15.5 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V8.5Z"/><path d="M15 3v6h6"/>',
  link: '<path d="M10 13a4 4 0 0 0 5.7.4l3-3a4 4 0 0 0-5.7-5.7l-1.7 1.7"/><path d="M14 11a4 4 0 0 0-5.7-.4l-3 3a4 4 0 0 0 5.7 5.7l1.7-1.7"/>',
  stack: '<rect x="3" y="3" width="12" height="12" rx="2"/><path d="M9 21h10a2 2 0 0 0 2-2V9"/>',
  save: '<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2Z"/><path d="M17 21v-8H7v8M7 3v5h8"/>',
  history: '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l4 2"/>',
  crystal: '<path d="m12 2 7 5-3 13H8L5 7Z"/><path d="M5 7h14M12 2v18"/>',
  sparkle2: '<path d="m12 3 2.2 6.8L21 12l-6.8 2.2L12 21l-2.2-6.8L3 12l6.8-2.2L12 3Z"/>',
  receipt: '<path d="M5 3h14v18l-2.3-1.6L14.4 21l-2.4-1.6L9.6 21l-2.3-1.6L5 21Z"/><path d="M9 8h6M9 12h6M9 16h3"/>',
  run: '<circle cx="14.5" cy="4" r="2"/><path d="M13.5 21 12 16l-3-3-1 5-3 1"/><path d="m12 13 3-3 1.5 2.5L20 13"/><path d="m8 11 3-2 2.5 1"/>',

  /* —— 2026-12-04 扩充 2：后端下发文本里的 emoji —— */
  /* 风险色块（🟠🟡🟢🔴⚪）→ 同心圆环，靠 currentColor 着色 */
  circlewarnfill: '<circle cx="12" cy="12" r="8.5" fill="currentColor" stroke="none" opacity=".22"/><circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="4" fill="currentColor" stroke="none"/>',
  /* 水 / 盐 / 蔬菜 / 肉 / 情绪 */
  droplet: '<path d="M12 3s6 6.3 6 10.2A6 6 0 0 1 6 13.2C6 9.3 12 3 12 3Z"/>',
  salt: '<path d="M4 9h16l-1.6 10.2a2 2 0 0 1-2 1.8H7.6a2 2 0 0 1-2-1.8Z"/><path d="M8 9V5h8v4"/>',
  veg: '<path d="M12 21c-3.9 0-7-3-7-7 4.5 0 7 2.5 7 7Z"/><path d="M12 21V9c0-3 2-6 6-6 0 4.5-2.5 7-6 7"/>',
  meat: '<path d="M6 18a4 4 0 0 1 0-8 5 5 0 0 1 5-5 5 5 0 0 1 5 5 4 4 0 0 1-4 4H9a3 3 0 0 0-3 3Z"/><path d="M4 20a4 4 0 0 0 4 4"/>',
  smile: '<circle cx="12" cy="12" r="9"/><path d="M8.5 14.5a4.5 4.5 0 0 0 7 0"/><path d="M9 9.5h.01M15 9.5h.01"/>',
  neutral: '<circle cx="12" cy="12" r="9"/><path d="M8.5 14.5h7"/><path d="M9 9.5h.01M15 9.5h.01"/>',
  sad: '<circle cx="12" cy="12" r="9"/><path d="M8.5 9.5a4.5 4.5 0 0 0 7 0"/><path d="M9 14.5h.01M15 14.5h.01"/>',
  relaxed: '<circle cx="12" cy="12" r="9"/><path d="M8 13.5a5 5 0 0 0 8 0"/><path d="M9 9.5h.01M15 9.5h.01"/>',
  anxious: '<circle cx="12" cy="12" r="9"/><path d="M8 14a4.5 4.5 0 0 1 8 0"/><path d="M9 9.5h.01M15 9.5h.01"/>',
  /* 财务 */
  cash: '<rect x="2" y="6" width="20" height="12" rx="2"/><circle cx="12" cy="12" r="2.8"/><path d="M6 10v4M18 10v4"/>',
  bond: '<path d="M6 3h12v18l-3-2-3 2-3-2-3 2Z"/><path d="M9 8h6M9 12h6"/>',
  basket: '<path d="M4 9h16l-1.5 10a2 2 0 0 1-2 1.7H7.5a2 2 0 0 1-2-1.7Z"/><path d="m8 9 3-5M16 9l-3-5"/><path d="M9.5 13v4M14.5 13v4"/>',
  gold: '<circle cx="12" cy="12" r="9"/><path d="M12 7v10M9.5 9.5h4a1.8 1.8 0 0 1 0 3.5h-4M9.5 16h4"/>',
  forex: '<path d="M4 7h13M10.5 4v3"/><path d="M6.5 7c0 4 1.5 7 5.5 9"/><path d="M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z"/><path d="M14 10h4"/>',
  spending: '<circle cx="12" cy="12" r="9"/><path d="M15.5 8.5a3.5 3.5 0 0 0-3.5-1.5c-1.4 0-2.5.8-2.5 2s1.1 2 2.5 2 2.5.8 2.5 2-1.1 2-2.5 2a3.5 3.5 0 0 1-3.5-1.5"/><path d="M12 5v14"/>',
  sleep: '<path d="M17 17H9a5 5 0 0 1 0-10h1"/><path d="M11 3 8 6l3 3"/><path d="M13 17v4M11 21h4"/>',
  gift: '<rect x="3" y="8" width="18" height="4" rx="1"/><path d="M5 12v8a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-8"/><path d="M12 8v13"/><path d="M12 8S10.5 3 8 3a2.5 2.5 0 0 0 0 5M12 8s1.5-5 4-5a2.5 2.5 0 0 1 0 5"/>',
  ferris: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.5 2"/><path d="M12 3a9 9 0 0 1 9 9M12 21a9 9 0 0 1-9-9"/>',
  chair: '<path d="M7 11V5a2 2 0 0 1 2-2h6a2 2 0 0 1 2 2v6"/><path d="M5 11h14v3a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2Z"/><path d="M7 16v5M17 16v5"/>',
  sprout: '<path d="M12 21v-8"/><path d="M12 13C12 9 9 7 5 7c0 4 3 6 7 6Z"/><path d="M12 13c0-3 2.5-5 7-5 0 3-3 5-7 5Z"/>',
  briefcase2: '<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M3 12h18"/>',

  /* —— ★ 2026-12-07 粒子效果图标（8 种 + 关闭态）——
     —— 全部 stroke-only，与全站图标系统同一风格，零 emoji。 */
  /* 关闭态：菱形划掉（表示「粒子已关闭」） */
  particlesoff: '<path d="M12 3.5 20.5 12 12 20.5 3.5 12Z"/><path d="M3.5 3.5 20.5 20.5"/>',
  /* 飘尘：三个大小不一的浮尘点 */
  dust: '<circle cx="7" cy="9" r="1.2"/><circle cx="14.5" cy="6" r="0.9"/><circle cx="11" cy="16" r="1.4"/><path d="M18 14.5h.01M4.5 17.5h.01"/>',
  /* 光点连线：三点连线 */
  network: '<circle cx="5.5" cy="6.5" r="1.6"/><circle cx="18" cy="9" r="1.6"/><circle cx="9" cy="18" r="1.6"/><path d="M6.8 7.6 16.6 8.5M17 10.4 10.2 16.9M7.6 8.1 8.4 16.4"/>',
  /* 气泡上浮：两个空心圆 */
  bubble: '<circle cx="9.5" cy="14" r="4"/><circle cx="16.5" cy="7.5" r="2.6"/>',
  /* 星点闪烁：四角星 */
  star: '<path d="M12 3.5 13.7 9.4 19.6 11 13.7 12.7 12 18.5 10.3 12.7 4.4 11 10.3 9.4Z"/>',
  /* 雨滴：三道斜线 */
  rain: '<path d="M7 5.5 5.5 11M12 3.5 10.5 9M17 5.5 15.5 11M7 12.5 5.5 18M12 10.5 10.5 16M17 12.5 15.5 18"/>',
  /* 雪花：六角 */
  snow: '<path d="M12 2.5v19M4.2 7.2l15.6 9.6M19.8 7.2 4.2 16.8"/><path d="M12 6.5 9.8 4.7M12 6.5l2.2-1.8M12 17.5l-2.2 1.8M12 17.5l2.2 1.8"/>',
  /* 流光：三条横向光带 */
  flow: '<path d="M3 7h9M3 12h13M3 17h7"/><path d="M16 7h5M19 12h2M13 17h8"/>',
  /* 萤火虫：圆 + 两根触角 */
  firefly: '<circle cx="12" cy="13" r="4"/><path d="M12 9V6M9.5 6.5 12 4M14.5 6.5 12 4M9.5 13H6.5M14.5 13h3"/>',
};

/* emoji → 图标 key 的映射（迁移用；不认识的一律回落到 package） */
const ICON_FROM_EMOJI = {
  '☀️': 'sun', '☀': 'sun',
  '💼': 'briefcase', '🌿': 'leaf', '📈': 'chart', '🎨': 'palette',
  '🎬': 'film', '⚙️': 'gear', '⚙': 'gear',
  '📅': 'calendar', '💰': 'money', '🧭': 'compass', '🩺': 'stethoscope',
  '🎱': 'dice', '📦': 'package', '📜': 'book', '📊': 'chartbar',
  'ℹ️': 'info', 'ℹ': 'info', '🎛️': 'sliders', '📋': 'clipboard',
  '↻': 'refresh', '✕': 'x', '✖': 'x', '🟢': 'dot',
  '🍽': 'food', '☕': 'coffee', '✓': 'check', '✚': 'plus',
  '▶': 'play', '⏹': 'stop', '🗑': 'trash', '🔍': 'search',
  '💬': 'chat', '🔔': 'bell', '🕘': 'clock', '📁': 'folder',
  '🛡': 'shield', '💾': 'database', '🧩': 'box', '🎯': 'compass',
  /* —— 2026-12-04 补全：工作台实际用到的 emoji —— */
  '🧠': 'chat', '💬': 'chat', '🧬': 'shield', '📁': 'folder',
  '⚠️': 'info', '⚠': 'info', '⚪': 'dot', '🔍': 'search',
  '🧹': 'trash', '🛠': 'gear', '🛠️': 'gear', '💻': 'box',
  '🗂': 'folder', '🗃': 'folder', '🗄': 'database', '📤': 'package',
  '📥': 'package', '🔧': 'gear', '🔨': 'gear', '⚡': 'sun',
  '🎯': 'compass', '🏆': 'chartbar', '📈': 'chart', '📉': 'chart',
  '🧪': 'flask', '💊': 'stethoscope', '🏥': 'stethoscope',
  '🧘': 'leaf', '🏃': 'chartbar', '🚗': 'package', '✈': 'compass',
  '🌙': 'moon', '⭐': 'sun', '✨': 'sun', '🎯': 'compass',

  /* —— 2026-12-04 扩充：health / finance / lottery / plant / schedule /
     travel / docbeautify / handwriting 各模块残留 emoji 的映射 ——
     ★ 只增不改：已有 key 的 path 一律不动。 */
  /* 通用状态 */
  '⚠️': 'warning', '⚠': 'warning', '❗': 'warning',
  '⛔': 'ban', '🚫': 'ban',
  '✅': 'checkcircle', '☑️': 'checkcircle', '✔️': 'check',
  '❌': 'x', '✗': 'x',
  '⏰': 'alarm', '⏳': 'clock', '🕘': 'history',
  '💡': 'bulb', '✨': 'sparkle', '🔮': 'crystal',
  '📌': 'sticky', '🔴': 'redcircle', '🔗': 'link',
  '🧠': 'chat', '🤖': 'bot', '☺': 'users', '👥': 'users',
  '🔥': 'fire', '🎯': 'target', '📊': 'chartbar', '📈': 'chart',

  /* 医疗 */
  '🩺': 'doctor', '⚕': 'doctor', '⚖️': 'scale', '⚖': 'scale',
  '❤️': 'heartbeat', '💗': 'heartbeat', '🫀': 'heartbeat',
  '💊': 'capsule', '🔬': 'microscope', '🚨': 'alarm',
  '🧬': 'dna', '📎': 'attachment', '📤': 'upload', '📥': 'download',
  '📄': 'file', '📋': 'clipboard', '📚': 'books', '📷': 'camera',
  '✍️': 'pen', '✍': 'pen', '📝': 'notebook', '📖': 'book',
  '🍚': 'ricebowl', '🍽': 'food', '🥗': 'food',
  '🧪': 'flask', '🏥': 'ambulance', '🚑': 'ambulance',

  /* 财务 */
  '🛟': 'lifebuoy', '🏦': 'bank', '🏠': 'bank', '🎓': 'graduation',
  '📞': 'phonebook', '📐': 'ruler', '🖐': 'handdrag', '🪜': 'ladder',
  '⇅': 'swap', '⇄': 'swap', '↻': 'refresh', '⌕': 'search',
  '👛': 'wallet', '💳': 'wallet', '🧾': 'receipt',

  /* 出行 */
  '🍜': 'food', '🏞️': 'mountain', '🏞': 'mountain', '🦶': 'shoe',
  '💆': 'massage', '🎤': 'karaoke', '🥾': 'shoe', '🏃': 'run',
  '🚗': 'car', '🚕': 'car', '🚌': 'car', '📍': 'location',
  '🔑': 'key', '📱': 'phone', '🧳': 'suitcase', '🎫': 'ticket',
  '☕': 'coffee', '🏊': 'swimsuit', '🏄': 'swimsuit',

  /* 文档 / 植物 / 手写 */
  '✂': 'scissors', '⚙': 'gearfill', '⬆': 'upload', '⬇': 'download',
  '🌿': 'leaf', '🌱': 'leaf', '🌳': 'leaf',
  '🔧': 'gear', '🪛': 'gear', '🧹': 'trash',
  '🌗': 'moon', '🌤': 'weather', '🌥': 'weather', '⛅': 'weather',
  '🎲': 'dice', '🔄': 'refresh', '🔁': 'refresh',
  '🌙': 'moon', '🧘': 'leaf', '🥗': 'food', '🏃': 'run', '🩹': 'doctor',
  '💪': 'run', '🏃‍♀️': 'run', '🚶': 'run', '🧠‍⚕️': 'doctor',

  /* —— 2026-12-04 扩充 2：后端下发文本里的 emoji —— */
  '🟠': 'circlewarnfill', '🟡': 'circlewarnfill', '🟢': 'checkcircle',
  '⚪': 'circle', '⚫': 'circle',
  '💧': 'droplet', '🧂': 'salt', '🥬': 'veg', '🥦': 'veg', '🍖': 'meat',
  '🍗': 'meat', '😊': 'smile', '😄': 'smile', '😐': 'neutral',
  '😔': 'sad', '😞': 'sad', '😌': 'relaxed', '😰': 'anxious', '😟': 'anxious',
  '💵': 'cash', '📜': 'bond', '🧺': 'basket', '🥇': 'gold', '💱': 'forex',
  '💸': 'spending', '💤': 'sleep', '🎁': 'gift', '🎡': 'ferris', '🪑': 'chair',
  '🌱': 'sprout', '💼': 'briefcase2', '🧳': 'suitcase', '🏦': 'bank',
  '📱': 'phone', '🛡️': 'shield', '📊': 'chartbar', '💰': 'money',
  '❌': 'x', '🚫': 'ban', 'ℹ️': 'info', 'ℹ': 'info',
  '🥚': 'package', '🍰': 'food', '🧦': 'package',

  /* —— 2026-12-04 扩充 3：覆盖到 U+2190-2BFF 后新出现的真 emoji —— */
  '⌚': 'clock', '⌛': 'clock', '⏳': 'clock', '⏰': 'alarm',
  '①': 'dot', '②': 'dot', '③': 'dot', '④': 'dot', '⑤': 'dot',
  '⑥': 'dot', '⑦': 'dot', '⑧': 'dot', '⑨': 'dot', '⑩': 'dot',
  '✔️': 'check', '✔': 'check', '☑️': 'checkcircle', '☑': 'checkcircle',
  '✘': 'x', '✖': 'x', '❎': 'x', '❌': 'x',
  'ℹ️': 'info', 'ℹ': 'info', '⚠️': 'warning', '⚠': 'warning',
  '♠': 'package', '♣': 'package', '♥': 'heartbeat', '♦': 'package',
  '⌘': 'gear', '⏏': 'play', '⏵': 'play', '⏸': 'stop',
};

/**
 * 生成扁平单色 SVG 图标。
 * @param {string} key  图标 key（ICON_PATHS 里的）
 * @param {number} size 像素尺寸
 * @param {string} cls  附加 class
 */
function iconSvg(key, size, cls) {
  const d = ICON_PATHS[key] || ICON_PATHS.package;
  const s = size || 18;
  return `<svg class="ico ${cls || ''}" width="${s}" height="${s}" viewBox="0 0 24 24"
    fill="none" stroke="currentColor" stroke-width="1.6"
    stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
}

/** emoji → 图标 key（找不到就回落 package） */
function iconKeyFromEmoji(emoji) {
  const e = String(emoji || '').trim();
  if (ICON_PATHS[e]) return e;
  return ICON_FROM_EMOJI[e] || ICON_FROM_EMOJI[e.replace(/️$/, '')] || 'package';
}

/** 直接把 emoji 换成 SVG */
function iconFromEmoji(emoji, size, cls) {
  return iconSvg(iconKeyFromEmoji(emoji), size, cls);
}

if (typeof window !== 'undefined') {
  window.ICON_PATHS = ICON_PATHS;
  window.ICON_FROM_EMOJI = ICON_FROM_EMOJI;
  window.iconSvg = iconSvg;
  window.iconKeyFromEmoji = iconKeyFromEmoji;
  window.iconFromEmoji = iconFromEmoji;
}
