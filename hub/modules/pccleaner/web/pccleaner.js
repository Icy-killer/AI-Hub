/* ============================================================
   电脑清洁管家 · 前端逻辑
   ------------------------------------------------------------
   ★ 依赖（模块页各自引入，不是工作台全局）：
       /vendor/echarts.min.js  →  window.echarts
       /v5-chart.js            →  window.V5Chart
       /v5-icons.js            →  window.iconSvg
   ★ 图表一律走 V5Chart.init() —— 它内部已经做了
     flatAndFill（扁平化 + 满框线 + 文字版令牌）。
     ★ 所以这里**绝对不要**自己写 boxShadow / shadowBlur /
       areaStyle.linearGradient —— 会被 flattenOption 打回，
       也和「纯扁平 + 素白」的用户审美直接冲突。
   ★ 零 emoji：图标一律 iconSvg(key, size, cls)。
   ============================================================ */
(function () {
  'use strict';

  /* ==========================================================
     0. 常量
     ========================================================== */

  var API = '';                 // 同源，走模块自己的 FastAPI
  var POLL_MS = 700;            // 扫描进度轮询间隔
  var MAX_DRILL_DEPTH = 4;      // 目录钻取最大层级（防跑飞）

  /** 可清理分类 → 中文名 / 图标 / 配色令牌 */
  var CATS = {
    cache:   { label: '缓存',     icon: 'database',  token: '--t-accent' },
    logs:    { label: '日志',     icon: 'file',      token: '--ui-info' },
    trash:   { label: '回收站',   icon: 'trash',     token: '--ui-warn' },
    snapshot: { label: '快照',    icon: 'layers',    token: '--ui-purple' },
    other:   { label: '其他',     icon: 'package',   token: '--ui-text-3' },
    safe:    { label: '安全可清', icon: 'checkcircle', token: '--ui-ok' },
    caution: { label: '需谨慎',   icon: 'warning',   token: '--ui-warn' },
    manual:  { label: '需人工判断', icon: 'shield',  token: '--ui-err' },
  };

  /** 风险等级 → 徽标 class */
  function riskClass(risk) {
    var r = String(risk || '').toLowerCase();
    if (r === 'safe') return 'safe';
    if (r === 'caution' || r === 'medium') return 'caution';
    if (r === 'manual' || r === 'high' || r === 'danger' ||
        r === 'protected' || r === 'unknown') return 'manual';
    return '';
  }

  /** verdict → 中文 */
  var VERDICT = {
    keep:    { label: '建议保留', cls: 'keep' },
    disable: { label: '建议关闭', cls: 'disable' },
    clean:   { label: '建议清理', cls: 'clean' },
    unknown: { label: '不确定',   cls: 'unknown' },
  };

  /* ==========================================================
     1. 全局状态
     ========================================================== */

  var S = {
    sys: null,
    result: null,          // /api/scan/result 的返回
    junk: [],              // 垃圾文件
    apps: [],              // 应用（按大小降序）
    folders: [],           // 大目录（体积 TOP）
    bigFiles: [],          // 大文件
    startup: [],           // 启动项
    processes: [],         // 后台进程
    trash: null,           // 回收站
    power: null,           // 电源

    selected: {},          // id -> true
    selectedOrder: [],     // 勾选顺序（决定确认弹窗的展示顺序）
    trashSelected: false,  // 回收站是否被勾上
    trashAcked: false,     // 用户是否确认了「清空回收站」

    donutFilter: null,     // 饼图点选后的分类过滤
    procFilter: null,      // 进程图点选后的过滤
    drillPath: null,       // 条形图钻取路径
    drillStack: [],        // 钻取面包屑
    drillRows: null,       // 钻取返回的子项

    scanning: false,
    scanId: null,
    pollTimer: null,
    mockMode: false,       // ★ 后端没起来时走 mock
    advice: [],
    adviceAdded: {},       // 已被「加入待清理」的建议 id
    // ★★ 2026-12-07 · 三段式（★ 扫描 → 建议 → 执行）
    stage: 'scan',         // 当前所在阶段
    stageDone: { scan: false, advise: false, execute: false },
    lastResult: null,      // ★ 上次清理的结果（★ 执行完的结果清单）
  };

  /* ==========================================================
     ★★ 三段式流程（★ 2026-12-07）
     ------------------------------------------------------------
     ★ 用户原话：「每次跑完又不知道怎么清理」
     ★ 修法：把流程显式拆成三段，用户永远知道自己在哪一段、下一步该干什么：
       ① 扫描 —— 只报告，**不删任何东西**
       ② 建议 —— AI 逐项甄别 + 风险等级 + 「为什么建议删」
       ③ 执行 —— 你勾选 → 二次确认 → 逐项执行 → **结果清单**
     ========================================================== */

  var STAGES = ['scan', 'advise', 'execute'];

  function setStage(stage) {
    if (STAGES.indexOf(stage) < 0) return;
    S.stage = stage;
    S.stageDone[stage] = true;
    var idx = STAGES.indexOf(stage);
    var steps = document.querySelectorAll('.pcc-step');
    for (var i = 0; i < steps.length; i++) {
      var s = STAGES[i];
      steps[i].classList.toggle('is-active', s === stage);
      steps[i].classList.toggle('is-done', !!S.stageDone[s] && s !== stage);
      steps[i].classList.toggle('is-passed', i < idx);
    }
    // ★ 进度条
    var fill = el('pccStepFill');
    if (fill) fill.style.width = (idx / (STAGES.length - 1) * 100) + '%';
    // ★ 只显示当前阶段的面板（★ 避免一次铺满屏）
    var panels = document.querySelectorAll('.pcc-stage');
    for (var k = 0; k < panels.length; k++) {
      var p = STAGES.indexOf(panels[k].getAttribute('data-stage'));
      panels[k].classList.toggle('is-hidden', p !== idx);
    }
    // ★ 滚到当前阶段
    var cur = document.querySelector('.pcc-stage[data-stage="' + stage + '"]');
    if (cur && cur.scrollIntoView) {
      cur.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }

  /* ==========================================================
     2. Mock 数据（★ 后端没起来时的兜底）
     ------------------------------------------------------------
     范围：只覆盖**前端渲染所需的字段结构**，让 UI 在
     后端还在开发时就能完整跑起来、能验收。
     切换逻辑：任何一个 API 请求失败 → 该次响应整体 fallback 到
     mock，并置 S.mockMode = true，页面顶部挂一条「演示数据」提示。
     ★ 后端一旦可用（任一接口返回 ok:true），后续请求继续走真后端。
     ========================================================== */

  function mockSys() {
    return {
      ok: true, os: 'macOS', os_version: '15.3 (24D70)', arch: 'arm64',
      hostname: 'MacBook-Pro-本地',
      cpu: 'Apple M3 Pro (12 核)',
      memory_total_mb: 36864,
      disk: { total_gb: 1024, used_gb: 742.6, free_gb: 281.4, percent: 72.5 },
      power: { mode: 'lowpower', on_battery: false, details: '已开启低电量模式' },
    };
  }

  function mockResult() {
    var junk = [];
    var kinds = [
      ['cache', '用户缓存', '/Users/demo/Library/Caches/Chrome/Default', 812, 'safe'],
      ['cache', '系统缓存', '/Library/Caches/com.apple.QuickLook.thumbnailcache', 431, 'safe'],
      ['logs', '应用日志', '/Users/demo/Library/Logs/WeChat/2026-12.log', 268, 'safe'],
      ['logs', '崩溃报告', '/Users/demo/Library/Logs/DiagnosticReports', 96, 'safe'],
      ['cache', 'Xcode 派生数据', '/Users/demo/Library/Developer/Xcode/DerivedData', 1240, 'caution'],
      ['snapshot', '本地快照', '/System/Volumes/Data/.MobileBackups', 3120, 'caution'],
      ['other', '旧版安装包', '/Users/demo/Downloads/installer-2.1.4.dmg', 188, 'manual'],
      ['other', '未知大文件', '/Users/demo/Downloads/archive-2019.zip', 640, 'manual'],
    ];
    kinds.forEach(function (k, i) {
      junk.push({
        id: 'junk-' + i, path: k[2], name: k[1],
        size_mb: k[3], risk: k[4], kind: k[0], desc: k[1] + '（演示数据）',
      });
    });

    var apps = [
      { name: 'Microsoft Excel', path: '/Applications/Microsoft Excel.app', size_mb: 2860, vendor: 'Microsoft' },
      { name: 'Adobe Photoshop 2024', path: '/Applications/Adobe Photoshop 2024.app', size_mb: 4120, vendor: 'Adobe' },
      { name: 'Xcode', path: '/Applications/Xcode.app', size_mb: 11800, vendor: 'Apple' },
      { name: '微信', path: '/Applications/WeChat.app', size_mb: 940, vendor: 'Tencent' },
      { name: 'Google Chrome', path: '/Applications/Google Chrome.app', size_mb: 620, vendor: 'Google' },
      { name: 'Slack', path: '/Applications/Slack.app', size_mb: 480, vendor: 'Salesforce' },
      { name: 'Figma', path: '/Applications/Figma.app', size_mb: 356, vendor: 'Figma' },
      { name: '网易云音乐', path: '/Applications/NeteaseMusic.app', size_mb: 288, vendor: 'NetEase' },
      { name: 'Postman', path: '/Applications/Postman.app', size_mb: 244, vendor: 'Postman' },
      { name: 'Terminal', path: '/System/Applications/Utilities/Terminal.app', size_mb: 92, vendor: 'Apple' },
    ];

    var bigFiles = [
      { path: '/Users/demo/Movies/2024-recording.mov', size_mb: 8420, mtime: '2026-11-02' },
      { path: '/Users/demo/Downloads/ubuntu-24.04-desktop.iso', size_mb: 5100, mtime: '2026-10-18' },
      { path: '/Users/demo/Movies/backup-2019.mov', size_mb: 3860, mtime: '2019-08-11' },
      { path: '/Users/demo/Pictures/raw/IMG_8842.CR3', size_mb: 2480, mtime: '2026-06-21' },
      { path: '/Users/demo/Downloads/数据集-v3.zip', size_mb: 1220, mtime: '2026-12-01' },
      { path: '/Users/demo/Movies/家庭录像-春节.mp4', size_mb: 980, mtime: '2026-02-14' },
    ];

    var startup = [
      { label: '钉钉', path: '/Applications/DingTalk.app', vendor: '钉钉', kind: 'login_item', run_at_load: true, size_mb: 320 },
      { label: '企业微信', path: '/Applications/WeCom.app', vendor: '腾讯', kind: 'login_item', run_at_load: true, size_mb: 286 },
      { label: '网易云音乐', path: '/Applications/NeteaseMusic.app', vendor: '网易', kind: 'launch_agent', run_at_load: true, size_mb: 288 },
      { label: 'Google Drive', path: '/Applications/Google Drive.app', vendor: 'Google', kind: 'login_item', run_at_load: true, size_mb: 210 },
      { label: 'Adobe Genuine Service', path: '/Library/LaunchAgents/com.adobe.genuine.client.plist', vendor: 'Adobe', kind: 'launch_agent', run_at_load: false, size_mb: 4 },
    ];

    var processes = [
      { pid: 412, name: 'Xcode', cpu: 42.5, mem_mb: 6140, cmd: '/Applications/Xcode.app/Contents/MacOS/Xcode' },
      { pid: 901, name: 'Photoshop', cpu: 28.1, mem_mb: 3480, cmd: '/Applications/Adobe Photoshop 2024.app' },
      { pid: 233, name: 'WeChat', cpu: 6.4, mem_mb: 1240, cmd: '/Applications/WeChat.app' },
      { pid: 655, name: 'DingTalk', cpu: 4.9, mem_mb: 980, cmd: '/Applications/DingTalk.app' },
      { pid: 118, name: 'Spotify', cpu: 3.2, mem_mb: 640, cmd: '/Applications/Spotify.app' },
      { pid: 88, name: 'Slack', cpu: 2.1, mem_mb: 520, cmd: '/Applications/Slack.app' },
    ];

    var trash = {
      count: 14,
      total_mb: 2260,
      items: [
        { name: '旧项目备份.zip', path: '/Users/demo/.Trash/old.zip', size_mb: 1180, mtime: '2026-11-20' },
        { name: 'screenshots', path: '/Users/demo/.Trash/screenshots', size_mb: 640, mtime: '2026-12-01' },
        { name: '安装包.dmg', path: '/Users/demo/.Trash/setup.dmg', size_mb: 320, mtime: '2026-09-08' },
      ],
    };

    var folders = [
      { name: 'Downloads', path: '/Users/demo/Downloads', size_mb: 8420, file_count: 312 },
      { name: 'Movies', path: '/Users/demo/Movies', size_mb: 6150, file_count: 48 },
      { name: 'Documents', path: '/Users/demo/Documents', size_mb: 1240, file_count: 826 },
    ];

    return {
      ok: true,
      junk: junk, apps: apps, big_files: bigFiles, folders: folders,
      startup: startup, processes: processes, trash: trash,
      power: mockSys().power,
    };
  }

  function mockDrill(path) {
    var base = path || '/';
    var names = ['子目录 A', '子目录 B', '大文件.dat', '说明.txt', '媒体缓存', '归档包.zip'];
    var out = [];
    for (var i = 0; i < 6; i++) {
      out.push({
        name: names[i],
        path: base.replace(/\/$/, '') + '/' + names[i],
        size_mb: Math.round(120 + (i * 87) % 900),
      });
    }
    out.sort(function (a, b) { return b.size_mb - a.size_mb; });
    return { ok: true, children: out };
  }

  /* ---- 各接口的 mock 兜底（★ 后端没起来 / 返回空时用） ---- */

  function mockAppsPayload() {
    return { ok: true, apps: mockResult().apps };
  }
  function mockBigFilesPayload() {
    return { ok: true, big_files: mockResult().big_files };
  }
  function mockStartupPayload() {
    var r = mockResult();
    return { ok: true, startup: r.startup, processes: r.processes };
  }
  function mockTrashPayload() {
    return { ok: true, trash: mockResult().trash };
  }
  function mockJunkPayload() {
    return { ok: true, items: mockResult().junk };
  }

  function mockAdvice() {
    return {
      ok: true,
      advice: [
        { id: 'a-1', name: 'Xcode 派生数据', kind: 'cache', verdict: 'clean', reason: '属于可再生的编译缓存，删除后下次编译会自动重建，不影响工程文件。', size_mb: 1240 },
        { id: 'a-2', name: '应用日志', kind: 'logs', verdict: 'clean', reason: '日志只用于排障，超过 30 天的记录已无回溯价值。', size_mb: 268 },
        { id: 'a-3', name: '旧版安装包', kind: 'other', verdict: 'disable', reason: '若确认不再需要该版本，可删除；否则建议保留以备回滚。', size_mb: 188 },
        { id: 'a-4', name: 'Adobe Genuine Service', kind: 'startup', verdict: 'disable', reason: '仅用于授权校验的后台常驻项，关闭不影响正常使用。', size_mb: 4 },
        { id: 'a-5', name: '本地快照', kind: 'snapshot', verdict: 'keep', reason: 'Time Machine 快照是系统回滚的依赖，删除会丢失历史恢复点。', size_mb: 3120 },
        { id: 'a-6', name: '钉钉', kind: 'startup', verdict: 'keep', reason: '该启动项常用，关闭后需要手动打开，影响日常沟通效率。', size_mb: 320 },
      ],
    };
  }

  /* ==========================================================
     2.5 归一化层（★ 后端实际返回形状 ≠ 任务书契约）
     ------------------------------------------------------------
     ★ 后端 live 实现的字段名跟任务书给的契约不完全一样：
         契约              实际后端
         size_mb           size_bytes
         id                item_key
         apps[]            items[]
         big_files[]       items[]
         trash.count       summary.item_count
         trash.total_mb    summary.total_mb
         verdict           action
         sys.disk{...}     disks:[{...}]
         sys.os_version    system.os_version
     → 这里做一层**双向兼容**：两种形状都能吃，
       前端内部一律用「契约形状」（size_mb / id / apps / ...）。
     ========================================================== */

  /** 字节 → MB */
  function bytesToMb(b) {
    var n = Number(b);
    if (!isFinite(n) || n <= 0) return 0;
    return n / (1024 * 1024);
  }

  /** 取「大小」：兼容 size_mb / size_bytes / size */
  function pickSizeMb(o) {
    if (!o) return 0;
    if (o.size_mb != null) return Number(o.size_mb) || 0;
    if (o.size_bytes != null) return bytesToMb(o.size_bytes);
    if (o.size != null) return Number(o.size) || 0;
    return 0;
  }

  /** 取「身份」：兼容 id / item_key / key */
  function pickId(o, fallback) {
    if (!o) return fallback || '';
    return String(o.id || o.item_key || o.key || fallback || '');
  }

  /** 取「名称」 */
  function pickName(o, fallback) {
    if (!o) return fallback || '';
    return String(o.name || o.label || o.title || fallback || '');
  }

  /** 取「路径」 */
  function pickPath(o) {
    if (!o) return '';
    return String(o.path || o.item_path || o.file_path || '');
  }

  /** 取「修改时间」 */
  function pickMtime(o) {
    if (!o) return '';
    var v = o.mtime || o.modified || o.mtime_text || o.updated_at || '';
    if (!v) {
      var d = o.detail || {};
      v = d.mtime || d.modified || '';
    }
    return String(v);
  }

  /** 垃圾类别：后端用 category / detail.category，契约用 kind */
  function pickJunkKind(o) {
    var k = (o && (o.kind || o.category)) || '';
    k = String(k).toLowerCase();
    if (k.indexOf('cache') >= 0 || k.indexOf('缓存') >= 0) return 'cache';
    if (k.indexOf('log') >= 0 || k.indexOf('日志') >= 0) return 'logs';
    if (k.indexOf('trash') >= 0 || k.indexOf('回收站') >= 0) return 'trash';
    if (k.indexOf('snapshot') >= 0 || k.indexOf('快照') >= 0) return 'snapshot';
    return 'other';
  }

  /** 归一化 sysinfo */
  function normSys(raw) {
    if (!raw) return null;
    var sys = raw.system || raw;
    var disk = raw.disk || null;
    if (!disk && raw.disks && raw.disks.length) {
      // 后端给的是数组 → 取「占用比例最高」的那个（通常是用户卷）
      var ds = raw.disks.slice().sort(function (a, b) {
        return (Number(b.used_percent) || 0) - (Number(a.used_percent) || 0);
      });
      disk = ds[0];
    }
    var memTotal = raw.memory_total_mb;
    if (memTotal == null) memTotal = sys.memory_total_mb;
    var power = raw.power || null;
    var pwMode = '';
    var pwDetails = '';
    if (power) {
      pwMode = power.mode || power.performance_mode || power.power_mode || '';
      pwDetails = power.details || power.performance_note || (power.notes && power.notes[0]) || '';
      // macOS 没有「性能模式开关」→ 只在低电量/电池时标黄
      if (!pwMode) pwMode = power.low_power_mode ? '省电模式' : (power.on_battery ? '电池供电' : '正常');
    }
    return {
      ok: true,
      os: raw.os || sys.os_name || '—',
      os_version: sys.os_version || '',
      arch: sys.arch || '',
      hostname: sys.hostname || '本机',
      cpu: sys.cpu || '',
      cpu_cores: sys.cpu_cores || 0,
      memory_total_mb: memTotal || 0,
      memory_used_mb: raw.memory_used_mb,
      disk: disk ? {
        total_gb: Number(disk.total_gb) || (bytesToMb(disk.total) / 1024),
        used_gb: Number(disk.used_gb) || (bytesToMb(disk.used) / 1024),
        free_gb: Number(disk.free_gb) || (bytesToMb(disk.free) / 1024),
        percent: Number(disk.percent || disk.used_percent) || 0,
        mount: disk.mount || '',
      } : { total_gb: 0, used_gb: 0, free_gb: 0, percent: 0 },
      power: power ? {
        mode: pwMode, on_battery: !!power.on_battery, details: pwDetails,
        low_power_mode: !!power.low_power_mode,
      } : null,
    };
  }

  /** 归一化「垃圾项」 */
  function normJunk(o, i) {
    var d = o.detail || {};
    return {
      id: pickId(o, 'junk-' + i),
      item_key: o.item_key || o.id || ('junk-' + i),
      name: pickName(o, '未命名项'),
      path: pickPath(o),
      size_mb: pickSizeMb(o),
      risk: o.risk || 'manual',
      kind: pickJunkKind(o),
      desc: o.desc || d.desc || o.category || '',
      vendor: o.vendor || '',
      source: o.source || '',
    };
  }

  /** 归一化「应用」 */
  function normApp(o, i) {
    return {
      id: pickId(o, 'app-' + i),
      name: pickName(o, '未命名应用'),
      path: pickPath(o),
      size_mb: pickSizeMb(o),
      vendor: o.vendor || '',
    };
  }

  /** 归一化「大文件」 */
  function normBigFile(o, i) {
    return {
      id: pickId(o, 'big-' + i),
      path: pickPath(o),
      name: pickName(o, ''),
      size_mb: pickSizeMb(o),
      mtime: pickMtime(o),
    };
  }

  /** 归一化「大目录」（后端 kind=folder） */
  function normFolder(o, i) {
    return {
      id: pickId(o, 'folder-' + i),
      item_key: o.item_key || o.id || ('folder-' + i),
      name: pickName(o, '未命名目录'),
      path: pickPath(o),
      size_mb: pickSizeMb(o),
      file_count: o.file_count || 0,
    };
  }

  /** 归一化「启动项」 */
  function normStartup(o, i) {
    var d = o.detail || {};
    return {
      id: pickId(o, 'startup-' + i),
      item_key: o.item_key || o.id || ('startup-' + i),
      label: pickName(o, '未命名启动项'),
      name: pickName(o, '未命名启动项'),
      path: pickPath(o),
      vendor: o.vendor || '',
      kind: o.kind || d.kind || 'startup',
      source: o.source || '',
      run_at_load: o.run_at_load !== undefined ? !!o.run_at_load : (d.run_at_load !== false),
      size_mb: pickSizeMb(o),
    };
  }

  /** 归一化「后台进程」 */
  function normProcess(o, i) {
    var d = o.detail || {};
    return {
      id: pickId(o, 'proc-' + i),
      item_key: o.item_key || o.id || ('proc-' + i),
      pid: o.pid || d.pid || 0,
      name: pickName(o, '未命名进程'),
      cpu: Number(o.cpu != null ? o.cpu : d.cpu) || 0,
      mem_mb: pickSizeMb(o),
      cmd: o.cmd || d.cmd || pickPath(o),
    };
  }

  /** 归一化「回收站」
   *  ★ macOS 的 TCC 隐私保护会挡住 ~/.Trash → 后端如实报告「读不到」，
   *    这里必须**原样显示**，绝不能显示成「回收站是空的」（那是骗人）。 */
  function normTrash(raw) {
    if (!raw) return null;
    var items = (raw.items || []).map(function (it, i) {
      var d = it.detail || {};
      return {
        id: pickId(it, 'trash-' + i),
        item_key: it.item_key || it.id || ('trash-' + i),
        name: pickName(it, '未命名'),
        path: pickPath(it),
        size_mb: pickSizeMb(it),
        mtime: pickMtime(it),
      };
    });
    var sum = raw.summary || {};
    var totalMb = raw.total_mb;
    if (totalMb == null) totalMb = sum.total_mb;
    if (totalMb == null) totalMb = bytesToMb(sum.total_bytes || raw.total_bytes);
    var count = raw.count;
    if (count == null) count = sum.item_count;
    if (count == null) count = items.length;

    // ★ 读不到的情况：把后端的话原样带上来
    var errors = raw.errors || [];
    var vols = raw.volumes || [];
    var blocked = [];
    vols.forEach(function (v) {
      if (v && v.exists && v.accessible === false && v.error) {
        blocked.push({ path: v.path, error: v.error });
      }
    });
    var prompt = raw.prompt || '';
    if (!prompt && errors.length) prompt = errors.join('；');
    var unreadable = !!prompt || blocked.length > 0;

    return {
      count: count,
      total_mb: Number(totalMb) || 0,
      items: items,
      errors: errors,
      blocked: blocked,
      prompt: prompt,
      unreadable: unreadable,
      volumes: vols,
    };
  }

  /** 归一化「AI 建议」：verdict / action 都认 */
  function normAdvice(raw) {
    var list = (raw && raw.advice) || [];
    return list.map(function (a, i) {
      var verdict = a.verdict || a.action || 'unknown';
      var sizeMb = pickSizeMb(a);
      if (!sizeMb && a.size_mb != null) sizeMb = Number(a.size_mb) || 0;
      return {
        id: pickId(a, 'adv-' + i),
        item_key: a.item_key || a.id || '',
        name: pickName(a, '未命名项'),
        kind: a.kind || '',
        verdict: verdict,
        reason: a.reason || '',
        size_mb: sizeMb,
        confidence: a.confidence,
      };
    });
  }

  /** 归一化「扫描结果」：兼容 {junk,apps,...} 与 {items,counts} */
  function normScanResult(raw) {
    if (!raw) return { junk: [], apps: [], big_files: [], startup: [], processes: [], trash: null, power: null };
    var out = {
      junk: [], apps: [], folders: [], big_files: [], startup: [], processes: [],
      trash: null, power: null,
    };
    if (raw.trash) out.trash = normTrash(raw.trash);
    if (raw.power) out.power = raw.power;

    // ---- 形状 A：任务书契约（分好组的数组） ----
    if (raw.junk || raw.apps || raw.big_files || raw.startup || raw.processes) {
      out.junk = (raw.junk || []).map(normJunk);
      out.apps = (raw.apps || []).map(normApp);
      out.folders = (raw.folders || []).map(normFolder);
      out.big_files = (raw.big_files || []).map(normBigFile);
      out.startup = (raw.startup || []).map(normStartup);
      out.processes = (raw.processes || []).map(normProcess);
      return out;
    }

    // ---- 形状 B：后端实际（一个 items 大表 + kind 分类） ----
    var items = raw.items || [];
    items.forEach(function (it, i) {
      var k = String(it.kind || '').toLowerCase();
      if (k === 'junk') out.junk.push(normJunk(it, i));
      else if (k === 'app') out.apps.push(normApp(it, i));
      else if (k === 'folder') out.folders.push(normFolder(it, i));
      else if (k === 'bigfile') out.big_files.push(normBigFile(it, i));
      else if (k === 'startup') out.startup.push(normStartup(it, i));
      else if (k === 'process') out.processes.push(normProcess(it, i));
      else if (k === 'trash') {
        if (!out.trash) out.trash = normTrash({ items: [] });
        out.trash.items.push(normTrash({ items: [it] }).items[0]);
      }
    });
    out.apps.sort(function (a, b) { return b.size_mb - a.size_mb; });
    out.folders.sort(function (a, b) { return b.size_mb - a.size_mb; });
    out.big_files.sort(function (a, b) { return b.size_mb - a.size_mb; });
    return out;
  }

  /* ==========================================================
     3. API 层（带 mock 兜底）
     ========================================================== */

  function withTimeout(ms) {
    var ctl = new AbortController();
    var t = setTimeout(function () { ctl.abort(); }, ms);
    return { signal: ctl.signal, clear: function () { clearTimeout(t); } };
  }

  /**
   * 调后端；失败则返回 fallback（mock）。
   * @returns {Promise<{data:any, mocked:boolean}>}
   */
  function call(path, fallback, opts) {
    opts = opts || {};
    var to = withTimeout(opts.timeout || 12000);
    var init = { method: opts.method || 'GET', signal: to.signal, headers: {} };
    if (opts.body !== undefined) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(opts.body);
    }
    return fetch(API + path, init)
      .then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.json();
      })
      .then(function (data) {
        to.clear();
        if (!data || typeof data !== 'object') throw new Error('bad payload');
        if (data.ok === false) throw new Error('api not ok');
        return { data: data, mocked: false };
      })
      .catch(function (err) {
        to.clear();
        if (opts.noMock) throw err;
        setMockMode(true);
        return { data: fallback, mocked: true };
      });
  }

  function setMockMode(on) {
    if (S.mockMode === on) return;
    S.mockMode = on;
    var el = document.getElementById('listSub');
    if (!el) return;
    var badge = document.createElement('span');
    badge.className = 'pcc-badge pcc-badge-warn';
    badge.id = 'mockBadge';
    badge.textContent = '演示数据';
    if (on) {
      el.appendChild(document.createTextNode(' · '));
      el.appendChild(badge);
    } else {
      var old = document.getElementById('mockBadge');
      if (old) old.remove();
    }
  }

  /* ==========================================================
     4. 工具函数
     ========================================================== */

  /** 人类可读大小 */
  function humanSize(mb) {
    var n = Number(mb);
    if (!isFinite(n) || n <= 0) return '0 B';
    if (n < 1) return (n * 1024).toFixed(0) + ' KB';
    if (n < 1024) return (n < 10 ? n.toFixed(1) : Math.round(n)) + ' MB';
    var gb = n / 1024;
    if (gb < 1024) return (gb < 10 ? gb.toFixed(2) : gb.toFixed(1)) + ' GB';
    return (gb / 1024).toFixed(2) + ' TB';
  }

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function ico(key, size, cls) {
    if (typeof window.iconSvg !== 'function') return '';
    return window.iconSvg(key, size || 15, cls || '');
  }

  function el(id) { return document.getElementById(id); }

  function byId(list, id) {
    for (var i = 0; i < (list || []).length; i++) {
      if (list[i] && list[i].id === id) return list[i];
    }
    return null;
  }

  /* ==========================================================
     5. 数字滚动动画（requestAnimationFrame 从旧值滚到新值）
     ========================================================== */

  function animNum(node, from, to, fmt, dur) {
    if (!node) return;
    var t0 = performance.now();
    var d = dur == null ? 520 : dur;
    if (from === to) { node.textContent = fmt(to); return; }
    function step(now) {
      var p = Math.min(1, (now - t0) / d);
      // ease-out
      var e = 1 - Math.pow(1 - p, 3);
      node.textContent = fmt(from + (to - from) * e);
      if (p < 1) requestAnimationFrame(step);
      else node.textContent = fmt(to);
    }
    requestAnimationFrame(step);
  }

  function readNum(node, fallback) {
    if (!node) return fallback;
    var v = parseFloat(String(node.textContent).replace(/[^\d.-]/g, ''));
    return isFinite(v) ? v : fallback;
  }

  /* ==========================================================
     6. 系统概览
     ========================================================== */

  function renderOverview() {
    var sys = S.sys;
    if (!sys) return;

    el('sysHostname').textContent = sys.hostname || '本机';

    var badge = el('sysOsBadge');
    badge.hidden = false;
    badge.className = 'pcc-badge pcc-badge-ok';
    badge.textContent = (sys.os || '—') + (sys.os_version ? ' ' + sys.os_version : '');

    var meta = [sys.arch || '', sys.cpu || ''].filter(Boolean).join(' · ');
    el('sysMeta').textContent = meta || '—';

    var kv = el('sysKv');
    kv.innerHTML = '';
    var kvItems = [
      ['架构', sys.arch || '—'],
      ['内存总量', humanSize(sys.memory_total_mb)],
    ];
    if (sys.disk) kvItems.push(['磁盘总量', humanSize(sys.disk.total_gb * 1024)]);
    kvItems.forEach(function (pair) {
      var d = document.createElement('span');
      d.className = 'pcc-kv';
      d.innerHTML = esc(pair[0]) + ' <b>' + esc(pair[1]) + '</b>';
      kv.appendChild(d);
    });

    // 内存（memory_total_mb 是总量，这里只有总量 → 展示总量 + 后端给的其它字段）
    var memUsed = sys.memory_used_mb;
    if (memUsed != null) {
      animNum(el('memUsed'), 0, memUsed, function (v) { return humanSize(v); });
      el('memSub').textContent = '共 ' + humanSize(sys.memory_total_mb);
    } else {
      el('memUsed').textContent = humanSize(sys.memory_total_mb);
      el('memSub').textContent = '总量';
    }

    el('cpuName').textContent = sys.cpu || '—';
    el('cpuSub').textContent = sys.cpu_cores ? (sys.cpu_cores + ' 核') : '—';

    // 电源
    var pw = sys.power || S.power || {};
    var pb = el('powerBadge');
    var onBatt = !!pw.on_battery;
    pb.className = 'pcc-badge ' + (onBatt ? 'pcc-badge-warn' : 'pcc-badge-ok');
    pb.textContent = pw.mode || (onBatt ? '电池供电' : '已接电源');
    el('powerSub').textContent = pw.details || (onBatt ? '电池供电中' : '外接电源');

    // 磁盘环形图
    var disk = sys.disk || { percent: 0, used_gb: 0, total_gb: 0 };
    var pct = Number(disk.percent) || 0;
    animNum(el('diskPercent'), readNum(el('diskPercent'), 0), pct, function (v) {
      return Math.round(v) + '%';
    });
    renderDiskChart(disk);
  }

  /** 磁盘占用环形图 */
  function renderDiskChart(disk) {
    var used = Number(disk.used_gb) || 0;
    var free = Number(disk.free_gb) || 0;
    var total = Number(disk.total_gb) || 0;
    if (!total) { free = Math.max(0, total - used); }

    var t = window.V5Chart ? V5Chart.theme() : null;
    var usedColor = t ? t.warn : '#EDBB63';
    var freeColor = t ? t.surface : '#eee';

    V5Chart.init('chartDisk', {
      series: [{
        type: 'pie',
        radius: ['70%', '88%'],
        center: ['50%', '50%'],
        avoidLabelOverlap: false,
        label: { show: false },
        labelLine: { show: false },
        itemStyle: { borderColor: 'transparent', borderWidth: 0 },
        data: [
          { name: '已用', value: used, itemStyle: { color: usedColor } },
          { name: '可用', value: free, itemStyle: { color: freeColor } },
        ],
      }],
      animationDuration: 600,
    }, { height: 152 });
  }

  /* ==========================================================
     7. 图表 1：可清理空间构成（饼图 donut）
     ========================================================== */

  function catBreakdown() {
    var map = { cache: 0, logs: 0, trash: 0, snapshot: 0, other: 0 };
    (S.junk || []).forEach(function (j) {
      var k = map[j.kind] !== undefined ? j.kind : 'other';
      map[k] += Number(j.size_mb) || 0;
    });
    if (S.trash) map.trash += Number(S.trash.total_mb) || 0;
    return map;
  }

  function renderDonut() {
    var map = catBreakdown();
    var t = V5Chart.theme();
    var colorOf = {
      cache: t.accent, logs: t.info, trash: t.warn,
      snapshot: t.purple, other: t.text3,
    };
    var data = [];
    Object.keys(CATS).forEach(function (k) {
      if (map[k] > 0) {
        data.push({
          name: CATS[k].label, kind: k, value: Math.round(map[k]),
          itemStyle: { color: colorOf[k] },
        });
      }
    });
    if (!data.length) {
      V5Chart.init('chartDonut', { __empty: true }, { empty: '暂无可清理项，先扫描一次' });
      renderDonutLegend([]);
      return;
    }

    var selected = S.donutFilter;
    V5Chart.init('chartDonut', {
      tooltip: {
        trigger: 'item',
        formatter: function (p) {
          return p.name + '<br/>' + humanSize(p.value) + ' (' + p.percent + '%)';
        },
      },
      legend: { show: false },
      series: [{
        type: 'pie',
        radius: ['52%', '78%'],
        center: ['50%', '50%'],
        avoidLabelOverlap: true,
        itemStyle: { borderColor: 'transparent', borderWidth: 2 },
        label: {
          show: true,
          formatter: '{b}',
          fontSize: 11,
          color: t.text2,
        },
        labelLine: { length: 8, length2: 8, lineStyle: { color: t.line2 } },
        emphasis: {
          scale: true,
          scaleSize: 4,
          itemStyle: { borderWidth: 2 },
        },
        selectedMode: 'single',
        selectedOffset: 5,
        data: data,
      }],
      animationDuration: 620,
      animationEasing: 'cubicOut',
    }, { height: 248 });

    // 点选联动：饼图 → 清单过滤
    var inst = V5Chart.get('chartDonut');
    if (inst && !inst.__pccBound) {
      inst.__pccBound = true;
      inst.on('click', function (p) {
        var kind = p.data && p.data.kind;
        if (!kind) return;
        S.donutFilter = (S.donutFilter === kind) ? null : kind;
        renderDonut();
        renderList();
      });
    }

    renderDonutLegend(data);
  }

  function renderDonutLegend(data) {
    var box = el('donutLegend');
    box.innerHTML = '';
    var total = data.reduce(function (a, b) { return a + b.value; }, 0);
    data.forEach(function (d) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'pcc-lg-item' + (S.donutFilter === d.kind ? ' on' : '');
      b.innerHTML =
        '<span class="pcc-lg-sw" style="background:' + (d.itemStyle.color || '#888') + '"></span>' +
        '<span>' + esc(d.name) + '</span>' +
        '<span class="pcc-lg-val">' + humanSize(d.value) + '</span>';
      b.addEventListener('click', function () {
        S.donutFilter = (S.donutFilter === d.kind) ? null : d.kind;
        renderDonut();
        renderList();
      });
      box.appendChild(b);
    });
    el('donutSub').textContent = total
      ? ('共 ' + humanSize(total) + ' · 点击扇区可筛选下方清单')
      : '点击扇区可筛选下方清单';

    var chip = el('donutFilterChip');
    if (S.donutFilter) {
      chip.hidden = false;
      el('donutFilterText').textContent = '筛选：' + CATS[S.donutFilter].label;
    } else {
      chip.hidden = true;
    }
  }

  /* ==========================================================
     8. 图表 2：清理优先级漏斗（漏斗图）
     ========================================================== */

  function funnelData() {
    var safe = 0, caution = 0, manual = 0, countSafe = 0, countCaution = 0, countManual = 0;
    (S.junk || []).forEach(function (j) {
      var r = riskClass(j.risk);
      var sz = Number(j.size_mb) || 0;
      if (r === 'safe') { safe += sz; countSafe++; }
      else if (r === 'caution') { caution += sz; countCaution++; }
      else { manual += sz; countManual++; }
    });
    // 漏斗必须单调收敛：safe → caution → manual
    var s2 = Math.min(safe, caution || safe);
    var s3 = Math.min(s2, manual || s2);
    return {
      rows: [
        { name: '安全可清', value: Math.round(safe), count: countSafe, kind: 'safe' },
        { name: '需谨慎', value: Math.round(s2), count: countCaution, kind: 'caution' },
        { name: '需人工判断', value: Math.round(s3), count: countManual, kind: 'manual' },
      ],
      total: safe + caution + manual,
    };
  }

  function renderFunnel() {
    var f = funnelData();
    var t = V5Chart.theme();
    var colorOf = { safe: t.ok, caution: t.warn, manual: t.err };

    if (!f.total) {
      V5Chart.init('chartFunnel', { __empty: true }, { empty: '暂无垃圾项，先扫描一次' });
      renderFunnelLegend([]);
      return;
    }

    V5Chart.init('chartFunnel', {
      tooltip: {
        trigger: 'item',
        formatter: function (p) {
          return p.name + '<br/>' + humanSize(p.value) + ' · ' + (p.data.count || 0) + ' 项';
        },
      },
      legend: { show: false },
      series: [{
        type: 'funnel',
        left: '6%',
        right: '6%',
        top: 12,
        bottom: 12,
        minSize: '22%',
        maxSize: '100%',
        sort: 'none',
        gap: 3,
        label: {
          show: true,
          position: 'inside',
          formatter: function (p) { return p.name + '  ' + humanSize(p.value); },
          fontSize: 11,
          color: t.text,
        },
        labelLine: { show: false },
        itemStyle: { borderColor: 'transparent', borderWidth: 0 },
        emphasis: { label: { fontSize: 11.5 } },
        data: f.rows.map(function (r) {
          return {
            name: r.name, value: r.value, count: r.count, kind: r.kind,
            itemStyle: { color: colorOf[r.kind] },
          };
        }),
      }],
      animationDuration: 620,
      animationEasing: 'cubicOut',
    }, { height: 248 });

    var inst = V5Chart.get('chartFunnel');
    if (inst && !inst.__pccBound) {
      inst.__pccBound = true;
      inst.on('click', function (p) {
        var kind = p.data && p.data.kind;
        if (!kind) return;
        S.donutFilter = (S.donutFilter === kind) ? null : kind;
        renderFunnel();
        renderDonut();
        renderList();
      });
    }

    renderFunnelLegend(f.rows);
  }

  function renderFunnelLegend(rows) {
    var box = el('funnelLegend');
    box.innerHTML = '';
    var t = V5Chart.theme();
    var colorOf = { safe: t.ok, caution: t.warn, manual: t.err };
    rows.forEach(function (r) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'pcc-lg-item' + (S.donutFilter === r.kind ? ' on' : '');
      b.innerHTML =
        '<span class="pcc-lg-sw" style="background:' + colorOf[r.kind] + '"></span>' +
        '<span>' + esc(r.name) + '</span>' +
        '<span class="pcc-lg-val">' + r.count + ' 项 · ' + humanSize(r.value) + '</span>';
      b.addEventListener('click', function () {
        S.donutFilter = (S.donutFilter === r.kind) ? null : r.kind;
        renderFunnel();
        renderDonut();
        renderList();
      });
      box.appendChild(b);
    });
  }

  /* ==========================================================
     9. 图表 3：空间占用 TOP（横向条形，可钻取）
     ========================================================== */

  function topRows() {
    // 钻取优先：显示钻取层的子项；否则用「应用 + 大目录」列表
    if (S.drillRows && S.drillRows.length) {
      return S.drillRows.map(function (r) {
        return { name: r.name, size_mb: Number(r.size_mb) || 0, path: r.path };
      });
    }
    var out = [];
    (S.apps || []).forEach(function (a) {
      out.push({ name: a.name, size_mb: Number(a.size_mb) || 0, path: a.path, type: 'app' });
    });
    // ★ 后端还提供「文件夹体积」分区（kind=folder）—— 一起进 TOP
    (S.folders || []).forEach(function (f) {
      out.push({ name: f.name, size_mb: Number(f.size_mb) || 0, path: f.path, type: 'folder' });
    });
    out.sort(function (a, b) { return b.size_mb - a.size_mb; });
    return out.slice(0, 10);
  }

  function renderTop() {
    var rows = topRows();
    var t = V5Chart.theme();
    if (!rows.length) {
      V5Chart.init('chartTop', { __empty: true }, { empty: '暂无应用数据，先扫描一次' });
      renderTopLegend([]);
      return;
    }
    // 从大到小画（ECharts 横向条形 y 轴是自下而上，所以反转）
    var names = rows.map(function (r) { return r.name; }).reverse();
    var vals = rows.map(function (r) { return Math.round(r.size_mb); }).reverse();
    var kinds = rows.map(function (r) { return r.type || 'app'; }).reverse();

    V5Chart.init('chartTop', {
      tooltip: {
        trigger: 'item',
        formatter: function (p) { return p.name + '<br/>' + humanSize(p.value); },
      },
      legend: { show: false },
      grid: { left: 4, right: 46, top: 6, bottom: 4, containLabel: true },
      xAxis: { type: 'value', show: false, axisLabel: { show: false } },
      yAxis: {
        type: 'category',
        data: names,
        axisLabel: { fontSize: 11, color: t.text2, width: 116, overflow: 'truncate' },
        axisLine: { show: false },
        axisTick: { show: false },
      },
      series: [{
        type: 'bar',
        data: vals.map(function (v, i) {
          return {
            value: v,
            itemStyle: {
              color: kinds[i] === 'folder' ? t.info : t.accent,
              borderRadius: [0, 3, 3, 0],
            },
          };
        }),
        barMaxWidth: 16,
        itemStyle: { color: t.accent, borderRadius: [0, 3, 3, 0] },
        emphasis: { itemStyle: { color: t.accent } },
        label: {
          show: true, position: 'right', fontSize: 11, color: t.text3,
          formatter: function (p) { return humanSize(p.value); },
        },
      }],
      animationDuration: 620,
      animationEasing: 'cubicOut',
    }, { height: 248 });

    // ★ 点选 → 钻取（调 /api/apps/drill）
    var inst = V5Chart.get('chartTop');
    if (inst && !inst.__pccBound) {
      inst.__pccBound = true;
      inst.on('click', function (p) {
        var idx = names.indexOf(p.name);
        if (idx < 0) return;
        var row = rows.slice().reverse()[idx];
        drillInto(row);
      });
    }

    renderTopLegend(rows);
    renderBreadcrumb();
  }

  function drillInto(row) {
    if (!row || !row.path) return;
    if (S.drillStack.length >= MAX_DRILL_DEPTH) {
      toast('已达到最大钻取层级（' + MAX_DRILL_DEPTH + ' 层）', 'err');
      return;
    }
    var path = row.path;
    S.drillStack.push({ name: row.name, path: path });
    S.drillPath = path;
    loadDrill(path);
  }

  function loadDrill(path) {
    call('/api/apps/drill?path=' + encodeURIComponent(path), mockDrill(path))
      .then(function (r) {
        var d = r.data || {};
        var list = d.children || d.items || [];
        S.drillRows = list.map(function (c, i) {
          return {
            name: pickName(c, '未命名'),
            path: pickPath(c),
            size_mb: pickSizeMb(c),
            id: pickId(c, 'child-' + i),
            is_dir: !!c.is_dir,
            protected: !!c.protected,
          };
        });
        renderTop();
      });
  }

  function renderBreadcrumb() {
    var box = el('topBreadcrumb');
    if (!S.drillStack.length) { box.hidden = true; box.innerHTML = ''; return; }
    box.hidden = false;
    box.innerHTML = '';
    var root = document.createElement('button');
    root.type = 'button';
    root.className = 'pcc-crumb';
    root.textContent = '全部应用';
    root.addEventListener('click', function () {
      S.drillStack = [];
      S.drillPath = null;
      S.drillRows = null;
      renderTop();
    });
    box.appendChild(root);
    S.drillStack.forEach(function (b, i) {
      var sep = document.createElement('span');
      sep.className = 'pcc-crumb-sep';
      sep.textContent = ' / ';
      box.appendChild(sep);
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'pcc-crumb' + (i === S.drillStack.length - 1 ? ' cur' : '');
      btn.textContent = b.name;
      btn.title = b.path;
      btn.addEventListener('click', function () {
        S.drillStack = S.drillStack.slice(0, i + 1);
        S.drillPath = S.drillStack.length ? S.drillStack[S.drillStack.length - 1].path : null;
        if (S.drillPath) loadDrill(S.drillPath);
        else { S.drillRows = null; renderTop(); }
      });
      box.appendChild(btn);
    });
  }

  function renderTopLegend(rows) {
    var box = el('topLegend');
    box.innerHTML = '';
    var t = V5Chart.theme();
    var total = rows.reduce(function (a, b) { return a + b.size_mb; }, 0);
    var b = document.createElement('span');
    b.className = 'pcc-lg-item';
    b.style.cursor = 'default';
    b.innerHTML = '<span>合计</span><span class="pcc-lg-val">' + humanSize(total) + '</span>';
    box.appendChild(b);
    if (S.drillPath) {
      var hint = document.createElement('span');
      hint.className = 'pcc-lg-item';
      hint.style.cursor = 'default';
      hint.innerHTML = '<span>已钻取 ' + esc(S.drillStack.length) + ' 层</span>';
      box.appendChild(hint);
    }
    el('topSub').textContent = S.drillPath
      ? '当前层级：' + (S.drillStack.length ? S.drillStack[S.drillStack.length - 1].name : '')
      : '点击条形可下钻查看目录内容';
  }

  /* ==========================================================
     10. 图表 4：启动项与后台进程（按内存占用）
     ========================================================== */

  function procRows() {
    var out = [];
    (S.processes || []).forEach(function (p) {
      out.push({
        name: p.name, size_mb: Number(p.mem_mb) || 0,
        sub: 'PID ' + p.pid + ' · CPU ' + (Number(p.cpu) || 0).toFixed(1) + '%',
        type: 'process',
      });
    });
    (S.startup || []).forEach(function (s) {
      out.push({
        name: s.label, size_mb: Number(s.size_mb) || 0,
        sub: '启动项 · ' + (s.vendor || ''),
        type: 'startup',
      });
    });
    out.sort(function (a, b) { return b.size_mb - a.size_mb; });
    return out.slice(0, 12);
  }

  function renderProc() {
    var rows = procRows();
    var t = V5Chart.theme();
    if (!rows.length) {
      V5Chart.init('chartProc', { __empty: true }, { empty: '暂无进程数据，先扫描一次' });
      renderProcLegend([]);
      return;
    }
    var names = rows.map(function (r) { return r.name; }).reverse();
    var vals = rows.map(function (r) { return Math.round(r.size_mb); }).reverse();
    var types = rows.map(function (r) { return r.type; }).reverse();

    V5Chart.init('chartProc', {
      tooltip: {
        trigger: 'item',
        formatter: function (p) {
          var r = rows.slice().reverse()[p.dataIndex];
          return p.name + '<br/>' + humanSize(p.value) + (r ? '<br/>' + r.sub : '');
        },
      },
      legend: { show: false },
      grid: { left: 4, right: 46, top: 6, bottom: 4, containLabel: true },
      xAxis: { type: 'value', show: false, axisLabel: { show: false } },
      yAxis: {
        type: 'category',
        data: names,
        axisLabel: { fontSize: 11, color: t.text2, width: 116, overflow: 'truncate' },
        axisLine: { show: false },
        axisTick: { show: false },
      },
      series: [{
        type: 'bar',
        data: vals.map(function (v, i) {
          return {
            value: v,
            itemStyle: { color: types[i] === 'startup' ? t.info : t.accent, borderRadius: [0, 3, 3, 0] },
          };
        }),
        barMaxWidth: 14,
        label: {
          show: true, position: 'right', fontSize: 11, color: t.text3,
          formatter: function (p) { return humanSize(p.value); },
        },
      }],
      animationDuration: 620,
      animationEasing: 'cubicOut',
    }, { height: 248 });

    var inst = V5Chart.get('chartProc');
    if (inst && !inst.__pccBound) {
      inst.__pccBound = true;
      inst.on('click', function (p) {
        var idx = names.indexOf(p.name);
        if (idx < 0) return;
        var row = rows.slice().reverse()[idx];
        S.procFilter = (S.procFilter === row.name) ? null : row.name;
        renderProc();
        renderList();
      });
    }

    renderProcLegend(rows);
  }

  function renderProcLegend(rows) {
    var box = el('procLegend');
    box.innerHTML = '';
    var t = V5Chart.theme();
    var total = rows.reduce(function (a, b) { return a + b.size_mb; }, 0);
    var b = document.createElement('span');
    b.className = 'pcc-lg-item';
    b.style.cursor = 'default';
    b.innerHTML = '<span>合计 ' + rows.length + ' 项</span><span class="pcc-lg-val">' + humanSize(total) + '</span>';
    box.appendChild(b);
    if (S.procFilter) {
      var f = document.createElement('span');
      f.className = 'pcc-lg-item on';
      f.innerHTML = '<span>筛选：' + esc(S.procFilter) + '</span>';
      box.appendChild(f);
    }
    el('procSub').textContent = '按内存占用排序（点击可筛清单）';
  }

  /* ==========================================================
     11. 清单区（可勾选）
     ========================================================== */

  /** 当前应该出现在清单里的垃圾项（受饼图 / 漏斗图 / 进程图过滤影响） */
  function visibleJunk() {
    var list = S.junk || [];
    if (S.donutFilter) {
      if (S.donutFilter === 'trash') return [];   // 回收站是独立分区
      list = list.filter(function (j) {
        var k = j.kind || 'other';
        return k === S.donutFilter;
      });
    }
    return list;
  }

  function selectedIds() {
    return S.selectedOrder.slice();
  }

  /** ★ 后端 clean 要的是 item_key（不是前端内部 id） */
  function cleanItemIds() {
    var out = [];
    selectedIds().forEach(function (id) {
      var j = findSelected(id);
      if (j) out.push(j.item_key || j.id);
    });
    return out;
  }

  /** 在「垃圾项 + 回收站项」里找被勾中的那条 */
  function findSelected(id) {
    var j = byId(S.junk, id);
    if (j) return j;
    var tr = S.trash;
    if (tr) {
      var hit = null;
      (tr.items || []).forEach(function (it, i) {
        if ((it.item_key || ('trash-' + i)) === id) hit = it;
      });
      if (hit) {
        return {
          id: id, item_key: hit.item_key || id,
          name: hit.name, path: hit.path,
          size_mb: Number(hit.size_mb) || 0,
          risk: 'manual', kind: 'trash', isTrash: true,
        };
      }
    }
    return null;
  }

  /** 被勾中的项里有没有回收站项 */
  function hasTrashSelected() {
    return selectedIds().some(function (id) {
      var j = findSelected(id);
      return !!(j && j.isTrash);
    });
  }

  function selectedBytesMb() {
    var total = 0;
    selectedIds().forEach(function (id) {
      var j = findSelected(id);
      if (j) total += Number(j.size_mb) || 0;
    });
    return total;
  }

  function renderList() {
    var box = el('listSections');
    box.innerHTML = '';

    var junk = visibleJunk();
    var anyFilter = !!(S.donutFilter || S.procFilter);

    // ---- 分区 1：垃圾文件 ----
    box.appendChild(section({
      id: 'junk',
      icon: 'trash',
      title: '垃圾文件',
      items: junk,
      total: junk.reduce(function (a, b) { return a + (Number(b.size_mb) || 0); }, 0),
      riskKey: 'risk',
      filterNote: anyFilter ? '（已筛选）' : '',
    }));

    // ---- 分区 2：回收站 ----
    if (S.trash) {
      var tr = S.trash;
      var trashRows = (tr.items || []).map(function (it, i) {
        return {
          // ★ id 用 item_key —— 后端 clean 按 item_key 找
          id: it.item_key || ('trash-' + i),
          item_key: it.item_key || ('trash-' + i),
          name: it.name, path: it.path,
          size_mb: Number(it.size_mb) || 0,
          risk: 'manual', kind: 'trash',
          desc: '回收站 · ' + (it.mtime || ''),
          isTrash: true,
        };
      });
      box.appendChild(section({
        id: 'trash',
        icon: 'trash',
        title: '回收站',
        items: trashRows,
        total: Number(tr.total_mb) || 0,
        riskKey: 'risk',
        extra: tr.unreadable
          ? '读不到'
          : ((tr.count || trashRows.length) + ' 项'),
        banner: tr.unreadable ? trashBanner(tr) : null,
        emptyText: tr.unreadable
          ? '回收站读不到 —— 不是空的，是没权限读'
          : '回收站是空的',
      }));
    }

    // ---- 分区 3：大文件（可排序表） ----
    if (S.bigFiles && S.bigFiles.length) {
      box.appendChild(bigFileSection(S.bigFiles));
    }

    // ---- 分区 4：启动项 ----
    if (S.startup && S.startup.length) {
      var st = S.startup.map(function (s, i) {
        return {
          id: 'startup-' + i,
          name: s.label, path: s.path,
          size_mb: Number(s.size_mb) || 0,
          risk: 'caution', kind: 'startup',
          desc: '启动项 · ' + (s.vendor || '') + (s.run_at_load ? ' · 开机自启' : ''),
        };
      });
      box.appendChild(section({
        id: 'startup', icon: 'power', title: '启动项',
        items: st,
        total: st.reduce(function (a, b) { return a + b.size_mb; }, 0),
        riskKey: 'risk',
      }));
    }

    // ---- 分区 5：后台进程 ----
    if (S.processes && S.processes.length) {
      var pr = S.processes
        .filter(function (p) { return !S.procFilter || p.name === S.procFilter; })
        .map(function (p, i) {
          return {
            id: 'proc-' + i,
            name: p.name, path: p.cmd || '',
            size_mb: Number(p.mem_mb) || 0,
            risk: 'caution', kind: 'process',
            desc: 'PID ' + p.pid + ' · CPU ' + (Number(p.cpu) || 0).toFixed(1) + '%',
          };
        });
      box.appendChild(section({
        id: 'process', icon: 'layers', title: '后台进程',
        items: pr,
        total: pr.reduce(function (a, b) { return a + b.size_mb; }, 0),
        riskKey: 'risk',
      }));
    }

    if (!box.children.length) {
      var e = document.createElement('div');
      e.className = 'pcc-empty';
      e.textContent = '还没有数据，点「开始扫描」或「快速预览」';
      box.appendChild(e);
    }

    renderSelBar();
    renderTotalReclaimable();
  }

  function section(opt) {
    var sec = document.createElement('div');
    sec.className = 'pcc-sec';
    sec.id = 'sec-' + opt.id;

    var head = document.createElement('div');
    head.className = 'pcc-sec-head';
    head.innerHTML =
      '<div class="pcc-sec-title">' + ico(opt.icon, 15) + '<span>' + esc(opt.title) + '</span>' +
      '<span class="pcc-sec-count">（' + (opt.items.length) + '）' + esc(opt.filterNote || '') + '</span></div>' +
      '<div class="pcc-sec-size">' + humanSize(opt.total) + '</div>';
    if (opt.extra) {
      var ex = document.createElement('span');
      ex.className = 'pcc-sec-count';
      ex.style.marginLeft = '8px';
      ex.textContent = opt.extra;
      head.appendChild(ex);
    }
    sec.appendChild(head);

    // ★ 提示横幅（如「回收站读不到」）—— 如实显示后端给的话
    if (opt.banner) {
      var bnr = document.createElement('div');
      bnr.className = 'pcc-banner';
      bnr.innerHTML = opt.banner;
      sec.appendChild(bnr);
    }

    var rows = document.createElement('div');
    rows.className = 'pcc-rows';
    opt.items.forEach(function (it) {
      rows.appendChild(rowNode(it));
    });
    if (!opt.items.length) {
      var e = document.createElement('div');
      e.className = 'pcc-empty';
      e.textContent = opt.emptyText || '这一类暂时没有内容';
      rows.appendChild(e);
    }
    sec.appendChild(rows);
    return sec;
  }

  /** 回收站读不到的提示（后端原话，不加工） */
  function trashBanner(tr) {
    var txt = tr.prompt || '';
    var extra = (tr.blocked || []).map(function (b) {
      return b.path + ' —— ' + b.error;
    }).join('；');
    if (!txt && extra) txt = extra;
    // ★★★ 2026-12-06：读不到回收站时，★ 直接给「一键申请权限」按钮
    //   → ★ 而不是只丢一句「没权限读」让用户自己猜
    // ★★★ 2026-12-07：★ 「申请权限」按钮 → 真弹窗 + 跳设置（★ 不只是跳面板）
    var state = (tr.summary && tr.summary.state) || '';
    var btn = state === 'blocked' || state === 'partial'
      ? '<button class="btn sm" data-act="pcc-ask-perm" ' +
        'style="flex:0 0 auto;margin-left:8px">申请权限</button>'
      : '';
    return ico('warning', 15) +
      '<span style="flex:1">' + esc(txt) + '</span>' + btn;
  }

  function rowNode(it) {
    var r = document.createElement('div');
    r.className = 'pcc-row' + (S.selected[it.id] ? ' sel' : '');
    r.setAttribute('data-item-id', it.id);
    r.setAttribute('data-kind', it.kind || '');

    var cb = document.createElement('input');
    cb.type = 'checkbox';
    cb.checked = !!S.selected[it.id];
    cb.setAttribute('aria-label', '选择 ' + it.name);
    cb.addEventListener('change', function () {
      if (cb.checked) {
        S.selected[it.id] = true;
        if (S.selectedOrder.indexOf(it.id) < 0) S.selectedOrder.push(it.id);
      } else {
        delete S.selected[it.id];
        var i = S.selectedOrder.indexOf(it.id);
        if (i >= 0) S.selectedOrder.splice(i, 1);
      }
      r.classList.toggle('sel', !!S.selected[it.id]);
      renderSelBar();
    });
    r.appendChild(cb);

    var ic = document.createElement('span');
    ic.className = 'pcc-row-ico';
    ic.innerHTML = ico(CATS[it.kind] ? CATS[it.kind].icon : 'file', 15);
    r.appendChild(ic);

    var main = document.createElement('div');
    main.className = 'pcc-row-main';
    main.innerHTML =
      '<div class="pcc-row-name">' + esc(it.name) + '</div>' +
      '<div class="pcc-row-path" title="' + esc(it.path) + '">' + esc(it.path) + '</div>';
    r.appendChild(main);

    var right = document.createElement('div');
    right.className = 'pcc-row-right';
    var risk = document.createElement('span');
    risk.className = 'pcc-risk ' + riskClass(it.risk);
    risk.textContent = riskLabel(it.risk);
    right.appendChild(risk);
    var sz = document.createElement('span');
    sz.className = 'pcc-row-size';
    sz.textContent = humanSize(it.size_mb);
    right.appendChild(sz);
    r.appendChild(right);

    return r;
  }

  function riskLabel(risk) {
    var r = String(risk || '').toLowerCase();
    if (r === 'safe') return '安全';
    if (r === 'caution' || r === 'medium') return '谨慎';
    if (r === 'protected') return '受保护';
    if (r === 'manual' || r === 'high' || r === 'danger') return '需判断';
    if (r === 'unknown') return '不确定';
    return '—';
  }

  /* ---- 大文件表（可排序） ---- */
  var bigSort = { key: 'size_mb', dir: -1 };

  function bigFileSection(files) {
    var sec = document.createElement('div');
    sec.className = 'pcc-sec';
    sec.id = 'sec-bigfiles';

    var head = document.createElement('div');
    head.className = 'pcc-sec-head';
    head.innerHTML =
      '<div class="pcc-sec-title">' + ico('file', 15) + '<span>大文件</span>' +
      '<span class="pcc-sec-count">（' + files.length + '）</span></div>';
    sec.appendChild(head);

    var wrap = document.createElement('div');
    wrap.className = 'pcc-table-wrap';
    var table = document.createElement('table');
    table.className = 'pcc-table';
    table.id = 'bigTable';

    var thead = document.createElement('thead');
    thead.innerHTML =
      '<tr>' +
      '<th class="sortable" data-sort="path">路径</th>' +
      '<th class="sortable" data-sort="size_mb">大小</th>' +
      '<th class="sortable" data-sort="mtime">修改时间</th>' +
      '</tr>';
    wrap.appendChild(table);
    table.appendChild(thead);

    var tbody = document.createElement('tbody');
    table.appendChild(tbody);

    var sorted = files.slice().sort(function (a, b) {
      var k = bigSort.key;
      var av = a[k], bv = b[k];
      if (typeof av === 'number' && typeof bv === 'number') return (av - bv) * bigSort.dir;
      return String(av).localeCompare(String(bv)) * bigSort.dir;
    });

    sorted.forEach(function (f) {
      var tr = document.createElement('tr');
      tr.innerHTML =
        '<td class="pcc-td-name" title="' + esc(f.path) + '">' + esc(f.path) + '</td>' +
        '<td class="pcc-td-size">' + humanSize(f.size_mb) + '</td>' +
        '<td class="pcc-td-date">' + esc(f.mtime || '—') + '</td>';
      tbody.appendChild(tr);
    });

    thead.addEventListener('click', function (ev) {
      var th = ev.target.closest ? ev.target.closest('th.sortable') : null;
      if (!th) return;
      var k = th.getAttribute('data-sort');
      if (bigSort.key === k) bigSort.dir = -bigSort.dir;
      else { bigSort.key = k; bigSort.dir = (k === 'size_mb') ? -1 : 1; }
      renderList();
    });

    sec.appendChild(wrap);
    return sec;
  }

  function renderSelBar() {
    var n = selectedIds().length + (S.trashSelected ? 1 : 0);
    el('selCount').textContent = n;
    var sz = el('selSize');
    var from = readNum(sz, 0);
    // 大小用文本滚（单位会变，用字节数滚更准）
    var targetBytes = selectedBytesMb() * 1024 * 1024;
    animNum(sz, from, targetBytes, function (v) { return humanSize(v / 1024 / 1024); }, 380);

    var btn = el('btnClean');
    btn.disabled = n === 0;
    // 有回收站项被选中时，必须先勾「确认清空回收站」
    var hasTrash = hasTrashSelected();
    if (hasTrash && !S.trashAcked) {
      btn.disabled = true;
      btn.title = '回收站项需要单独勾选「我确认清空回收站」';
    } else {
      btn.title = '';
    }
    el('trashConfirmWrap').style.opacity = hasTrash || S.trashSelected ? '1' : '.55';
  }

  function renderTotalReclaimable() {
    var map = catBreakdown();
    var total = 0;
    Object.keys(map).forEach(function (k) { total += map[k]; });
    var node = el('totalReclaimable');
    var from = readNum(node, 0);
    animNum(node, from, total, function (v) { return humanSize(v); }, 480);
    el('totalReclaimableSub').textContent = total
      ? '来自 ' + Object.keys(map).filter(function (k) { return map[k] > 0; }).length + ' 类'
      : '等待扫描';
  }

  /* ==========================================================
     12. 扫描流程
     ========================================================== */

  function startScan() {
    if (S.scanning) return;
    setScanUI(true, '准备扫描…');
    call('/api/scan/start', { ok: true, scan_id: 'mock-scan-1' }, { method: 'POST', timeout: 15000 })
      .then(function (r) {
        S.scanId = (r.data && r.data.scan_id) || 'mock-scan-1';
        pollScan();
      })
      .catch(function () {
        // 后端彻底不可用 → 走一次假的进度动画，让 UI 仍然完整可演示
        mockScan();
      });
  }

  /** 后端的 phase 是代码（scanning/sizing/…），current 是中文进度描述 */
  var PHASE_TEXT = {
    scanning: '扫描文件',
    sizing: '统计大小',
    apps: '统计应用',
    startup: '检查启动项',
    processes: '盘点后台进程',
    trash: '读取回收站',
    done: '完成',
    completed: '完成',
    idle: '准备中',
    pending: '排队中',
  };

  function phaseText(d) {
    var p = String(d.phase || '');
    var t = PHASE_TEXT[p.toLowerCase()];
    if (t) return t;
    // 后端直接给中文的话就用它
    if (/[一-龥]/.test(p)) return p;
    return p ? (p.charAt(0).toUpperCase() + p.slice(1)) : '扫描中';
  }

  function pollScan() {
    if (!S.scanId) return;
    call('/api/scan/progress?scan_id=' + encodeURIComponent(S.scanId),
         { ok: true, percent: 0, phase: 'scanning', current: '', total: 0, status: 'running' },
         { timeout: 20000 })
      .then(function (r) {
        var d = r.data || {};
        var pct = Math.max(0, Math.min(100, Number(d.percent) || 0));
        var cur = d.current;
        // current 可能是数字（契约）也可能是中文描述（后端）
        var curTxt = (typeof cur === 'string') ? cur : '';
        var curNum = (typeof cur === 'number') ? cur : null;
        var total = (typeof d.total === 'number' && d.total > 0) ? d.total : null;

        var label = phaseText(d);
        if (curTxt) label = curTxt;

        updateScanUI(pct, label, curNum, total);

        // 后端说扫描完了
        var status = String(d.status || '').toLowerCase();
        if (status === 'done' || status === 'completed' || status === 'finished' || pct >= 100) {
          finishScan();
          return;
        }
        // ★ 后端线程死了但状态还是 running → 别无限轮询，提示用户
        if (d.alive === false && S.pollTicks > 6) {
          el('scanSub').textContent = '扫描似乎停住了（后端无响应），可点「重新扫描」或先用「快速预览」';
          stopPolling();
          return;
        }
        S.pollTicks = (S.pollTicks || 0) + 1;
        S.pollTimer = setTimeout(pollScan, POLL_MS);
      });
  }

  function stopPolling() {
    S.scanning = false;
    if (S.pollTimer) { clearTimeout(S.pollTimer); S.pollTimer = null; }
    el('scanBarTrack').classList.remove('running');
    el('btnScan').disabled = false;
    el('btnScan').textContent = '重新扫描';
  }

  /** 后端没起来时的假进度（只是让 UI 动画链路能跑通） */
  function mockScan() {
    var pct = 0;
    var phases = ['扫描缓存', '统计应用', '查找大文件', '检查启动项', '盘点后台进程'];
    var timer = setInterval(function () {
      pct += 8 + Math.random() * 12;
      if (pct >= 100) pct = 100;
      var ph = phases[Math.min(phases.length - 1, Math.floor(pct / 21))];
      updateScanUI(pct, ph, Math.round(pct), 100);
      if (pct >= 100) {
        clearInterval(timer);
        finishScan();
      }
    }, 320);
    S.pollTimer = timer;
  }

  function updateScanUI(pct, phase, current, total) {
    var bar = el('scanBar');
    bar.style.width = pct + '%';
    el('scanPercent').textContent = Math.round(pct) + '%';
    el('scanPhase').textContent = phase;
    var cnt = el('scanCount');
    if (total != null && current != null) cnt.textContent = current + ' / ' + total;
    else if (current != null && typeof current === 'number') cnt.textContent = String(current);
    else cnt.textContent = Math.round(pct) + '%';
    el('scanProgressWrap').hidden = false;
    el('scanBarTrack').classList.add('running');
    el('scanSub').textContent = '正在扫描：' + phase;
  }

  function setScanUI(on, phase) {
    el('scanProgressWrap').hidden = !on;
    el('scanBarTrack').classList.toggle('running', !!on);
    el('btnScan').disabled = !!on;
    el('btnScan').textContent = on ? '扫描中…' : '开始扫描';
    if (phase) el('scanPhase').textContent = phase;
  }

  function finishScan() {
    S.scanning = false;
    if (S.pollTimer) { clearTimeout(S.pollTimer); S.pollTimer = null; }
    el('scanBarTrack').classList.remove('running');
    el('btnScan').disabled = false;
    el('btnScan').textContent = '重新扫描';
    el('scanSub').textContent = '扫描完成，可以开始勾选要清理的项';
    var line = el('scanResultLine');
    line.hidden = false;
    line.textContent = '扫描完成 · ' + new Date().toLocaleTimeString();
    loadResult();
    /* ★★ 2026-12-07 · 三段式：★ 扫描完成 → 自动跳到「建议」段
       （★ 但**不自动**跑 AI —— ★ AI 建议要用户点头才跑） */
    setStage('advise');
  }

  function loadResult() {
    // ★★ 2026-12-06：★ 扫描结果可能很大（20 万文件 → 500 项 + 聚合）
    //   → ★ 默认 12 秒超时**不够** → ★ 超时后回落到 mock
    //   → ★ 用户看到的就是「/Users/demo/...」的假数据 ★★
    //   ✓ 修法：这里给 60 秒
    call('/api/scan/result', mockResult(), { timeout: 60000 })
      .then(function (r) {
        var d = normScanResult(r.data);
        // ★ mock 兜底时不要覆盖已有真数据
        if (r.mocked && (S.junk.length || S.apps.length)) return;
        S.result = d;
        S.junk = d.junk;
        S.apps = d.apps.length ? d.apps : S.apps;
        S.folders = d.folders.length ? d.folders : S.folders;
        S.bigFiles = d.big_files.length ? d.big_files : S.bigFiles;
        S.startup = d.startup.length ? d.startup : S.startup;
        S.processes = d.processes.length ? d.processes : S.processes;
        if (d.trash) S.trash = d.trash;
        if (d.power && S.sys) { S.sys.power = S.sys.power || d.power; renderOverview(); }
        // 清理掉已经不存在的勾选
        var ids = {};
        S.junk.forEach(function (j) { ids[j.id] = true; });
        S.selectedOrder = S.selectedOrder.filter(function (id) { return ids[id]; });
        var sel = {};
        S.selectedOrder.forEach(function (id) { sel[id] = true; });
        S.selected = sel;
        renderDonut();
        renderFunnel();
        renderTop();
        renderProc();
        renderList();
      });
  }

  /** 快速预览（不跑完整扫描） */
  function quickPreview() {
    call('/api/scan/preview', { ok: true, items: (mockResult().junk || []).slice(0, 6), scanned_at: '' },
        { timeout: 40000 })
      .then(function (r) {
        var items = (r.data && r.data.items) || [];
        S.junk = items.map(normJunk);
        renderDonut();
        renderFunnel();
        renderList();
        el('scanSub').textContent = '快速预览完成（' + S.junk.length + ' 项）';
        toast('快速预览完成：' + S.junk.length + ' 项', 'ok');
      });
  }

  /* ==========================================================
     13. AI 甄别
     ========================================================== */

  function runAdvisor() {
    var btn = el('btnAdvisor');
    btn.disabled = true;
    btn.textContent = '分析中…';
    var sub = el('advisorSub');
    var oldSub = sub.textContent;
    sub.textContent = 'AI 正在逐项甄别，可能要 1 分钟左右，请稍候…';

    // ★ 后端要分批调 AI（163 项 / 7 批）→ 超时给到 150 秒
    call('/api/advisor', mockAdvice(), {
      method: 'POST',
      body: S.scanId ? { scan_id: S.scanId } : {},
      timeout: 150000,
    })
      .then(function (r) {
        S.advice = normAdvice(r.data);
        renderAdvice();
        var src = (r.data && r.data.source) || '';
        el('advisorSub').textContent = '已分析 ' + S.advice.length + ' 项'
          + (src === 'rule_fallback' ? '（AI 暂不可用，已用规则建议兜底）' : '')
          + '（建议仅供参考，最终由你决定）';
        btn.disabled = false;
        btn.textContent = '重新生成建议';
        /* ★★ 2026-12-07 · 三段式：★ 建议段完成 → 显示底部「去勾选」 */
        var foot = el('adviceFoot');
        var note = el('adviceNote');
        if (foot) {
          foot.hidden = false;
          if (note) {
            note.textContent = '★ 这些只是建议。★ 真正要删什么，由你在下一段勾选决定；'
              + '点「加入待清理」的会直接进勾选列表。';
          }
          var nx = el('btnAdviceNext');
          if (nx && !nx.dataset.bound) {
            nx.dataset.bound = '1';
            nx.addEventListener('click', function () { setStage('execute'); });
          }
        }
      })
      .catch(function (err) {
        btn.disabled = false;
        btn.textContent = 'AI 分析';
        sub.textContent = oldSub;
        toast('分析失败：' + (err && err.message ? err.message : '后端未响应'), 'err');
      });
  }

  function renderAdvice() {
    var box = el('adviceList');
    box.innerHTML = '';
    if (!S.advice.length) {
      box.innerHTML = '<div class="pcc-empty">没有可用的建议</div>';
      return;
    }
    S.advice.forEach(function (a) {
      var v = VERDICT[a.verdict] || VERDICT.unknown;
      var d = document.createElement('div');
      d.className = 'pcc-adv';
      d.setAttribute('data-advice-id', a.id || '');
      d.innerHTML =
        '<div>' +
        '<div class="pcc-adv-name">' +
        '<span>' + esc(a.name) + '</span>' +
        '<span class="pcc-verdict ' + v.cls + '">' + esc(v.label) + '</span>' +
        (a.size_mb ? '<span class="pcc-lg-val">' + humanSize(a.size_mb) + '</span>' : '') +
        '</div>' +
        '<div class="pcc-adv-reason">' + esc(a.reason || '') + '</div>' +
        '</div>' +
        '<div class="pcc-adv-action"></div>';

      var act = d.querySelector('.pcc-adv-action');
      if (a.verdict === 'disable' || a.verdict === 'clean') {
        var b = document.createElement('button');
        b.type = 'button';
        b.className = 'btn sm';
        b.textContent = '加入待清理';
        b.addEventListener('click', function () {
          addAdviceToClean(a, b);
        });
        act.appendChild(b);
      } else {
        var s = document.createElement('span');
        s.className = 'pcc-adv-added';
        s.textContent = a.verdict === 'keep' ? '保留不动' : '需要你判断';
        act.appendChild(s);
      }
      box.appendChild(d);
    });
  }

  /** ★ 建议关闭/清理 → 加入待清理（只是勾选，仍需最终确认） */
  function addAdviceToClean(a, btn) {
    // 在垃圾项里找同名/同 item_key 的项；找不到就造一个待清理条目
    var found = null;
    S.junk.forEach(function (j) {
      if (found) return;
      if (a.item_key && j.item_key === a.item_key) found = j;
      else if (j.name === a.name) found = j;
    });
    if (!found) {
      found = {
        id: 'adv-' + a.id,
        item_key: a.item_key || ('adv-' + a.id),
        name: a.name, path: '(AI 建议 · ' + (a.kind || 'unknown') + ')',
        size_mb: Number(a.size_mb) || 0,
        risk: a.verdict === 'clean' ? 'safe' : 'caution',
        kind: a.kind === 'cache' || a.kind === 'logs' ? a.kind : 'other',
        desc: 'AI 建议：' + (a.verdict === 'clean' ? '建议清理' : '建议关闭'),
        fromAdvice: true,
      };
      S.junk.push(found);
    }
    S.selected[found.id] = true;
    if (S.selectedOrder.indexOf(found.id) < 0) S.selectedOrder.push(found.id);
    S.adviceAdded[a.id] = true;
    btn.disabled = true;
    btn.textContent = '已加入';
    renderList();
    toast('已加入待清理清单，请核对后再执行', 'ok');
  }

  /* ==========================================================
     14. 清理（★ 危险操作：逐项勾选 + 二次确认）
     ========================================================== */

  function openConfirm() {
    var ids = selectedIds();
    if (!ids.length) {
      toast('请先勾选要清理的项目', 'err');
      return;
    }
    var list = el('confirmList');
    list.innerHTML = '';
    var total = 0;
    ids.forEach(function (id) {
      var j = findSelected(id);
      if (!j) return;
      total += Number(j.size_mb) || 0;
      var li = document.createElement('li');
      li.innerHTML =
        '<span class="cf-name" title="' + esc(j.path) + '">' + esc(j.name) + '</span>' +
        '<span class="cf-size">' + humanSize(j.size_mb) + '</span>';
      list.appendChild(li);
    });

    var warn = el('confirmWarn');
    warn.innerHTML = ico('warning', 15) +
      '<span>即将删除 <b>' + ids.length + '</b> 项，共 <b>' + humanSize(total) + '</b>。' +
      '<b>此操作不可撤销</b>，被删除的文件不会进入回收站，无法恢复。</span>';

    el('confirmSize').textContent = humanSize(total);
    el('confirmAck').checked = false;
    el('confirmOk').disabled = true;

    var modal = el('confirmModal');
    modal.hidden = false;
    modal.setAttribute('data-open', '1');
  }

  function closeConfirm() {
    var modal = el('confirmModal');
    modal.hidden = true;
    modal.removeAttribute('data-open');
  }

  function doClean() {
    var ids = selectedIds();
    if (!ids.length) {
      toast('没有选中任何项目', 'err');
      return;
    }
    if (!el('confirmAck').checked) {
      toast('请先勾选「我已知晓此操作不可撤销」', 'err');
      return;
    }
    var body = {
      scan_id: S.scanId || '',
      item_ids: cleanItemIds(),
      confirm: true,
      confirm_trash: !!S.trashSelected,
    };
    el('confirmOk').disabled = true;
    el('confirmOk').textContent = '清理中…';

    // ★ 后端不在时**绝不能**真的发删除请求 → 这里统一拦一层
    call('/api/clean', { ok: true, freed_mb: 0, failed: [] }, {
      method: 'POST', body: body, timeout: 60000, noMock: true,
    })
      .then(function (r) {
        var d = r.data || {};
        var sum = d.summary || {};
        closeConfirm();
        el('confirmOk').textContent = '确认清理';
        el('confirmOk').disabled = true;
        var freedMb = d.freed_mb != null ? d.freed_mb : (sum.freed_mb || 0);
        var failed = (d.failed || []).length + (sum.failed || 0);

        // ★★★ 粉碎动画（★ 用户诉求：「点一下就整个粉碎动画效果启动」）
        //   → 先对**被删项**逐个播碎裂，再播一次彩带
        try {
          var ids2 = cleanItemIds();
          var nodes = [];
          if (ids2 && ids2.length) {
            var rows = document.querySelectorAll('[data-item-id]');
            for (var i = 0; i < rows.length; i++) {
              var rid = rows[i].getAttribute('data-item-id');
              if (rid && ids2.indexOf(rid) >= 0) nodes.push(rows[i]);
            }
          }
          if (window.V5Shatter) {
            var n = Math.min(nodes.length, 14);
            for (var k = 0; k < n; k++) {
              (function (node, delay) {
                setTimeout(function () {
                  V5Shatter.shatter(node, { pieces: 22, duration: 1000 });
                }, delay);
              })(nodes[k], k * 55);
            }
            if (nodes.length) {
              setTimeout(function () {
                var t = el('toastWrap');
                V5Shatter.confetti(t || document.body, { count: 38 });
              }, n * 55 + 180);
            }
          }
        } catch (e) { /* 动画失败不影响清理 */ }

        toast('清理完成，释放 ' + humanSize(freedMb) + (failed ? '（' + failed + ' 项失败）' : ''), 'ok');
        S.selected = {};
        S.selectedOrder = [];
        S.trashSelected = false;
        S.trashAcked = false;
        el('trashConfirm').checked = false;
        loadResult();
        /* ★★ 2026-12-07 · 执行完要有**明确的结果清单**（★「不知道怎么清理」的正解）
           → 成功 / 失败 / 跳过 三类分开列，★ 并给出「可撤销」的准确说法 */
        renderCleanResult(d);
      })
      .catch(function (err) {
        closeConfirm();
        el('confirmOk').textContent = '确认清理';
        el('confirmOk').disabled = true;
        var msg = (err && err.message) ? err.message : '后端未响应';
        toast('清理失败：' + msg, 'err');
      });
  }

  /* ==========================================================
     ★★ 15. 执行结果清单（★ 2026-12-07）
     ------------------------------------------------------------
     ★ 用户原话：「每次跑完又不知道怎么清理」
     ★ 修法：执行完必须给一张**明确的清单**：
       · 成功（已删除，释放了多少）
       · 失败（为什么失败，原文）
       · 跳过（为什么跳过 —— 保护清单 / 没勾 confirm_trash…）
     ★ 并**如实**说明能不能撤销：
       · 删的是缓存 → 软链删（rmtree），**多数可以重新生成**（可撤销）
       · 删的是回收站内容 → **真没了**（不可撤销）
     ========================================================== */

  var RESULT_STATUS = {
    deleted: { label: '已删除', cls: 'ok', icon: 'checkcircle' },
    failed: { label: '失败', cls: 'err', icon: 'warning' },
    skipped: { label: '跳过', cls: 'warn', icon: 'info' },
    planned: { label: '试算', cls: 'info', icon: 'info' },
  };

  function renderCleanResult(d) {
    var card = el('cardResult');
    if (!card) return;
    var results = d.results || [];
    var sum = d.summary || {};
    S.lastResult = d;

    var ok = results.filter(function (r) { return r.status === 'deleted'; });
    var bad = results.filter(function (r) { return r.status === 'failed'; });
    var skip = results.filter(function (r) { return r.status === 'skipped'; });
    var trashDone = ok.filter(function (r) { return r.is_trash; });
    var normal = ok.filter(function (r) { return !r.is_trash; });

    card.hidden = false;
    var sub = el('resultSub');
    if (sub) {
      sub.textContent = '共 ' + results.length + ' 项 · 已删除 ' + ok.length +
        ' · 失败 ' + bad.length + ' · 跳过 ' + skip.length +
        ' · 释放 ' + humanSize(sum.freed_mb || 0) +
        '（' + new Date().toLocaleTimeString() + '）';
    }

    /* ---- 三个数字（★ 等宽数字，★ 科技感靠「精确」不靠「花哨」） ---- */
    var stats = el('resultStats');
    if (stats) {
      stats.innerHTML =
        '<div class="pcc-rstat is-ok"><div class="pcc-rstat-v num">' + ok.length +
        '</div><div class="pcc-rstat-k">已删除</div></div>' +
        '<div class="pcc-rstat is-err"><div class="pcc-rstat-v num">' + bad.length +
        '</div><div class="pcc-rstat-k">失败</div></div>' +
        '<div class="pcc-rstat is-warn"><div class="pcc-rstat-v num">' + skip.length +
        '</div><div class="pcc-rstat-k">跳过</div></div>' +
        '<div class="pcc-rstat"><div class="pcc-rstat-v num">' +
        humanSize(sum.freed_mb || 0) + '</div><div class="pcc-rstat-k">实际释放</div></div>';
    }

    /* ---- 逐项清单 ---- */
    var list = el('resultList');
    if (!list) return;
    list.innerHTML = '';
    if (!results.length) {
      list.innerHTML = '<div class="pcc-empty">没有执行任何项目</div>';
    }
    results.forEach(function (r) {
      var st = RESULT_STATUS[r.status] || { label: r.status, cls: 'info', icon: 'info' };
      var row = document.createElement('div');
      row.className = 'pcc-ritem is-' + st.cls;
      var size = r.size_after != null ? r.size_after : (r.size_before || 0);
      row.innerHTML =
        '<span class="pcc-ritem-ic">' + ico(st.icon, 13) + '</span>' +
        '<span class="pcc-ritem-name">' + esc(r.name || r.path || '(无名)') + '</span>' +
        '<span class="pcc-ritem-st">' + esc(st.label) + '</span>' +
        '<span class="pcc-ritem-size num">' + (size ? humanSize(size / 1e6) : '—') + '</span>' +
        (r.error ? '<span class="pcc-ritem-err">' + esc(r.error) + '</span>' : '');
      list.appendChild(row);
    });

    /* ---- 底部：★ 准确说明「能不能撤销」 ---- */
    var foot = el('resultFoot');
    if (foot) {
      var bits = [];
      if (normal.length) {
        bits.push('已删除的 ' + normal.length +
          ' 项是缓存/日志类，★ **多数能自己重新生成**（相当于可撤销）；' +
          '如果删掉了重要的东西，去「废纸篓」看看还在不在。');
      }
      if (trashDone.length) {
        bits.push('★ 回收站里的 ' + trashDone.length +
          ' 项是**真正清空**，**不可撤销**。');
      }
      if (bad.length) {
        bits.push('失败 ' + bad.length +
          ' 项 —— 多数是权限不足；给运行本服务的程序授予「完全磁盘访问权限」后再试。');
      }
      if (skip.length) {
        bits.push('跳过 ' + skip.length +
          ' 项 —— 保护清单里的东西**永远不会删**（这是硬约束）。');
      }
      foot.innerHTML = bits.map(function (b) {
        return '<div class="pcc-rfoot-line">' + ico('info', 13) + '<span>' +
          b.replace(/\*\*(.+?)\*\*/g, '<b>$1</b>') + '</span></div>';
      }).join('') +
        '<div class="pcc-rfoot-act">' +
        '<button class="btn sm" id="btnResultAgain">再扫一次</button>' +
        '<button class="btn sm" id="btnResultLogs">看动作日志</button></div>';
      var again = el('btnResultAgain');
      if (again) {
        again.addEventListener('click', function () {
          setStage('scan');
          startScan();
        });
      }
      var logs = el('btnResultLogs');
      if (logs) {
        logs.addEventListener('click', function () {
          toast('动作日志：GET /api/actions（每次真实删除都有记录）', 'info');
        });
      }
    }

    setStage('execute');
    if (card.scrollIntoView) card.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  /* ==========================================================
     16. Toast
     ========================================================== */

  function toast(msg, kind) {
    var wrap = el('toastWrap');
    var d = document.createElement('div');
    d.className = 'pcc-toast ' + (kind || '');
    d.innerHTML = ico(kind === 'err' ? 'warning' : 'checkcircle', 15) + '<span>' + esc(msg) + '</span>';
    wrap.appendChild(d);
    setTimeout(function () {
      d.style.transition = 'opacity .25s ease-out';
      d.style.opacity = '0';
      setTimeout(function () { if (d.parentNode) d.parentNode.removeChild(d); }, 280);
    }, 3600);
  }

  /* ==========================================================
     16. 启动
     ========================================================== */

  function bindUI() {
    el('btnScan').addEventListener('click', function () {
      S.scanning = true;
      setStage('scan');
      startScan();
    });
    el('btnPreview').addEventListener('click', quickPreview);
    el('btnAdvisor').addEventListener('click', runAdvisor);

    /* ★★ 2026-12-07 · 权限区块按钮 */
    var bpr = el('btnPermRequest');
    if (bpr) bpr.addEventListener('click', requestAllPermissions);
    var bpc = el('btnPermRecheck');
    if (bpc) {
      bpc.addEventListener('click', function () {
        toast('正在重新检测权限…', 'info');
        loadPermCard();
      });
    }

    /* ★★ 2026-12-07 · 三段式：★ 点步骤条切段 */
    var stepEls = document.querySelectorAll('.pcc-step');
    for (var si = 0; si < stepEls.length; si++) {
      (function (node) {
        node.addEventListener('click', function () {
          var st = node.getAttribute('data-stage');
          if (st) setStage(st);
        });
      })(stepEls[si]);
    }

    /* ★★ 2026-12-07 · 执行结果卡收起 */
    var brc = el('btnResultClose');
    if (brc) {
      brc.addEventListener('click', function () {
        var c = el('cardResult');
        if (c) c.hidden = true;
      });
    }

    el('btnSelectSafe').addEventListener('click', function () {
      visibleJunk().forEach(function (j) {
        if (riskClass(j.risk) === 'safe') {
          S.selected[j.id] = true;
          if (S.selectedOrder.indexOf(j.id) < 0) S.selectedOrder.push(j.id);
        }
      });
      renderList();
    });
    el('btnClearSel').addEventListener('click', function () {
      S.selected = {};
      S.selectedOrder = [];
      S.trashSelected = false;
      el('trashConfirm').checked = false;
      renderList();
    });
    el('btnSelectAll').addEventListener('click', function () {
      visibleJunk().forEach(function (j) {
        S.selected[j.id] = true;
        if (S.selectedOrder.indexOf(j.id) < 0) S.selectedOrder.push(j.id);
      });
      renderList();
    });
    el('btnDryRun').addEventListener('click', function () {
      var ids = selectedIds();
      if (!ids.length) { toast('请先勾选要清理的项目', 'err'); return; }
      call('/api/clean/dryrun', { ok: true, would_free_mb: selectedBytesMb(), items: [] }, {
        method: 'POST',
        body: { scan_id: S.scanId || '', item_ids: cleanItemIds() },
        noMock: true,
      })
        .then(function (r) {
          var d = r.data || {};
          var sum = d.summary || {};
          var mb = d.would_free_mb != null ? d.would_free_mb : (sum.freed_mb || 0);
          toast('试算：可释放 ' + humanSize(mb) + '（未删除任何文件）', 'ok');
        })
        .catch(function () {
          toast('试算失败：后端未响应（未删除任何文件）', 'err');
        });
    });

    el('trashConfirm').addEventListener('change', function () {
      S.trashAcked = el('trashConfirm').checked;
      var tr = S.trash;
      if (S.trashAcked) {
        // 勾了确认 → 自动把回收站项加入选择
        if (tr) {
          (tr.items || []).forEach(function (it, i) {
            var id = it.item_key || ('trash-' + i);
            S.selected[id] = true;
            if (S.selectedOrder.indexOf(id) < 0) S.selectedOrder.push(id);
          });
        }
        S.trashSelected = true;
      } else {
        S.trashSelected = false;
        var keep = S.selectedOrder.filter(function (id) {
          var j = findSelected(id);
          return !(j && j.isTrash);
        });
        S.selectedOrder = keep;
        var sel = {};
        keep.forEach(function (id) { sel[id] = true; });
        S.selected = sel;
      }
      renderList();
    });

    el('btnClean').addEventListener('click', openConfirm);
    el('confirmCancel').addEventListener('click', closeConfirm);
    el('confirmBg').addEventListener('click', closeConfirm);
    el('confirmX').addEventListener('click', closeConfirm);
    el('confirmAck').addEventListener('change', function () {
      el('confirmOk').disabled = !el('confirmAck').checked;
    });
    el('confirmOk').addEventListener('click', doClean);

    el('donutFilterClear').innerHTML = ico('x', 12);
    el('donutFilterClear').addEventListener('click', function () {
      S.donutFilter = null;
      renderDonut();
      renderFunnel();
      renderList();
    });

    // ★★★ 2026-12-06：回收站横幅的「一键申请权限」（★ 委托，★ 横幅是动态渲染的）
    document.addEventListener('click', function (e) {
      var btn = e.target && e.target.closest
        ? e.target.closest('[data-act="pcc-ask-perm"]') : null;
      if (!btn) return;
      e.preventDefault();
      e.stopPropagation();
      // ★ 2026-12-07：★ 走模块自己的申请流程（★ 真弹窗 + 跳设置）
      requestAllPermissions();
    });

    // Esc 关闭弹窗
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && !el('confirmModal').hidden) closeConfirm();
    });
  }

  /* ==========================================================
     ★★ 14.5 权限状态区块（★ 2026-12-07）
     ------------------------------------------------------------
     ★ 用户原话：「权限拿不到，回收站都读取不了，
       当然权限是整个工作台拿到的，要快速弹窗申请出来」

     ★ 设计：
       · 权限状态查**本模块自己的** ``/api/permissions``
         （★ 里面是**实测**：真的去读 ~/.Trash 试一次）
       · 「申请权限」按钮 → ``POST /api/permissions/request``
         → ★ macOS 会**真的弹管理员授权框** + **打开系统设置面板**
       · ★ 诚实：完全磁盘访问的开关**必须用户手动点**，
         前端要如实说明，**不能显示「已授权」**
     ========================================================== */

  var PERM_STATE = null;

  function loadPermCard() {
    var card = el('pccPermCard');
    if (!card) return;
    call('/api/permissions', null, { timeout: 25000, noMock: true })
      .then(function (r) {
        if (!r.data || !r.data.items) return;
        PERM_STATE = r.data;
        card.hidden = false;
        renderPermCard(r.data);
      })
      .catch(function () {
        // ★ 后端没这个接口 → 退回工作台统一权限中心（★ 只读复用）
        var HUB = (location.protocol + '//' + location.hostname + ':8900');
        fetch(HUB + '/api/permissions')
          .then(function (x) { return x.json(); })
          .then(function (d) {
            if (!d || !d.items) return;
            card.hidden = false;
            renderPermCard({
              os: d.os || '',
              items: d.items.map(function (it) {
                return {
                  id: it.id, name: it.name, status: it.status,
                  detail: it.detail, scope: it.scope, panel: it.panel,
                  needed_for: '', why: '',
                  can_grant_in_code: false, can_prompt_in_code: true,
                  grant_note: '★ 只能跳到设置面板，开关必须你自己点开。',
                };
              }),
              summary: d.summary || {},
              trash: null,
              hub_center: { available: true, summary: d.summary, app: d.app },
            });
          })
          .catch(function () { card.hidden = true; });
      });
  }

  var PERM_STATUS = {
    granted: { label: '已授权', cls: 'ok' },
    denied: { label: '未授权', cls: 'denied' },
    missing: { label: '不存在', cls: 'missing' },
    browser: { label: '页面内授权', cls: 'browser' },
  };

  function renderPermCard(d) {
    var sub = el('pccPermSub');
    var su = d.summary || {};
    if (sub) {
      sub.textContent = (su.granted || 0) + ' 项已授权 · ' +
        (su.denied || 0) + ' 项未授权 · 共 ' + (su.total || 0) + ' 项' +
        (d.os ? '（' + d.os + '）' : '');
    }

    /* ---- 回收站专项（★ 用户最在意的那条） ---- */
    var note = el('pccPermNote');
    if (note) {
      var t = d.trash;
      if (t && t.status && t.status !== 'ok') {
        note.hidden = false;
        note.className = 'pcc-perm-note is-' + (t.status === 'blocked' ? 'denied' : 'warn');
        note.innerHTML = ico(t.status === 'blocked' ? 'warning' : 'info', 14) +
          '<span>' + esc(t.message) + '</span>' +
          (t.locations || []).map(function (loc) {
            return '<div class="pcc-perm-loc"><code>' + esc(loc.path) + '</code>' +
              '<span>' + (loc.readable ? '可读 · ' + loc.item_count + ' 项'
                : (loc.exists ? esc(loc.error || '读不到') : '不存在')) + '</span></div>';
          }).join('');
      } else if (t) {
        note.hidden = false;
        note.className = 'pcc-perm-note is-ok';
        note.innerHTML = ico('checkcircle', 14) + '<span>' + esc(t.message) + '</span>';
      } else {
        note.hidden = true;
      }
    }

    /* ---- 逐项列表 ---- */
    var list = el('pccPermList');
    if (!list) return;
    list.innerHTML = '';
    (d.items || []).forEach(function (it) {
      var st = PERM_STATUS[it.status] || { label: it.status, cls: 'missing' };
      var box = document.createElement('div');
      box.className = 'pcc-perm-item is-' + st.cls;
      var main = document.createElement('div');
      main.style.flex = '1';
      main.style.minWidth = '0';
      var need = it.needed_for ? (' · 用于' + it.needed_for) : '';
      main.innerHTML = '<div class="pcc-perm-name">' + esc(it.name) + '</div>' +
        '<div class="pcc-perm-detail">' + esc(it.detail || '') + '</div>' +
        (need ? '<div class="pcc-perm-need">' + esc(need) + '</div>' : '') +
        (it.grant_note ? '<div class="pcc-perm-note-line">' + esc(it.grant_note) + '</div>' : '');
      box.appendChild(main);

      /* 动作按钮：★ 按「能不能在代码里做到」给不同的按钮 */
      var act = document.createElement('button');
      act.className = 'pcc-perm-act' + (it.status === 'granted' ? ' is-ok' : '');
      if (it.status === 'granted') {
        act.textContent = st.label;
        act.disabled = true;
      } else if (it.can_prompt_in_code) {
        act.textContent = '申请';
      } else if (it.panel) {
        act.textContent = '去设置';
      } else {
        act.textContent = '说明';
        act.disabled = false;
      }
      act.addEventListener('click', function () {
        if (it.status === 'granted') return;
        if (it.can_prompt_in_code) {
          requestPermission(it.id);
        } else if (it.panel) {
          requestPanel(it.id);
        } else {
          toast(it.grant_note || it.scope || '这一项需要手动配置', 'info');
        }
      });
      box.appendChild(act);
      list.appendChild(box);
    });
  }

  /** ★ 申请某一项权限（★ 会真的弹系统授权框 / 打开设置面板） */
  function requestPermission(panelId) {
    toast('正在拉起系统授权…', 'info');
    call('/api/permissions/request', null, {
      method: 'POST', body: { action: 'admin' }, timeout: 200000, noMock: true,
    })
      .then(function (r) {
        var d = r.data || {};
        if (d.ok) {
          toast(d.message || '管理员授权成功', 'ok');
        } else {
          toast(d.error || '授权没成功', 'err');
        }
        if (panelId) requestPanel(panelId);
        loadPermCard();
      })
      .catch(function (e) {
        toast('申请失败：' + ((e && e.message) || e), 'err');
      });
  }

  /** ★ 只跳设置面板（★ 不假装授权成功） */
  function requestPanel(panelId) {
    call('/api/permissions/request', null, {
      method: 'POST', body: { action: 'panel', panel_id: panelId },
      timeout: 30000, noMock: true,
    })
      .then(function (r) {
        var d = r.data || {};
        if (d.ok) {
          toast((d.message || '已打开设置面板') +
            ' —— ★ 开关要你自己点开，并重启运行本服务的程序', 'ok');
        } else {
          toast(d.error || '打不开设置', 'err');
        }
        loadPermCard();
      })
      .catch(function (e) {
        toast('打不开设置：' + ((e && e.message) || e), 'err');
      });
  }

  /** ★★ 一键申请（★ 顶部的「申请权限」按钮） */
  function requestAllPermissions() {
    var btn = el('btnPermRequest');
    if (btn) { btn.disabled = true; btn.textContent = '申请中…'; }
    toast('正在拉起系统授权并打开设置面板…', 'info');
    call('/api/permissions/request', null, {
      method: 'POST', body: { action: 'all' }, timeout: 200000, noMock: true,
    })
      .then(function (r) {
        var d = r.data || {};
        (d.steps || []).forEach(function (st) {
          toast(st.step + '：' + (st.message || (st.ok ? '完成' : '失败')),
            st.ok ? 'ok' : 'err');
        });
        if (d.note) {
          var note = el('pccPermNote');
          if (note) {
            note.hidden = false;
            note.className = 'pcc-perm-note is-warn';
            note.innerHTML = ico('info', 14) + '<span>' + esc(d.note) + '</span>';
          }
        }
        loadPermCard();
      })
      .catch(function (e) {
        toast('申请失败：' + ((e && e.message) || e), 'err');
      })
      .then(function () {
        if (btn) { btn.disabled = false; btn.textContent = '申请权限'; }
      });
  }

  function boot() {
    // 图标占位（顶栏图标按钮）
    var x = el('confirmX');
    if (x && !x.innerHTML.trim()) x.innerHTML = ico('x', 14);

    bindUI();

    // ★★ 2026-12-07 · 三段式：★ 初始停在「扫描」段
    setStage('scan');

    // 系统信息
    call('/api/sysinfo', mockSys(), { timeout: 20000 })
      .then(function (r) {
        S.sys = normSys(r.data);
        renderOverview();
      });

    // 其它分区的数据（后端可能还在开发 → 各自兜底）
    call('/api/junk?risk=safe', mockJunkPayload(), { timeout: 30000 })
      .then(function (r) { S.junkSafeOnly = ((r.data && r.data.items) || []).map(normJunk); });
    call('/api/apps', mockAppsPayload(), { timeout: 30000 })
      .then(function (r) {
        var d = r.data || {};
        var list = d.apps || d.items || [];
        if (!list.length && S.apps.length) return;   // 后端还没扫 → 保留首屏 mock
        S.apps = list.map(normApp);
        renderTop();
      });
    call('/api/folders', { ok: true, items: [] }, { timeout: 30000 })
      .then(function (r) {
        var d = r.data || {};
        var list = d.items || d.folders || [];
        S.folders = list.map(normFolder);
        renderTop();
      });
    call('/api/bigfiles?min_mb=200', mockBigFilesPayload(), { timeout: 40000 })
      .then(function (r) {
        var d = r.data || {};
        var list = d.files || d.items || [];
        if (!list.length && S.bigFiles.length) return;
        S.bigFiles = list.map(normBigFile);
        renderList();
      });
    call('/api/startup', mockStartupPayload(), { timeout: 30000 })
      .then(function (r) {
        var d = r.data || {};
        var st = d.startup || [], pr = d.processes || [];
        if (!st.length && !pr.length && (S.startup.length || S.processes.length)) return;
        S.startup = st.map(normStartup);
        S.processes = pr.map(normProcess);
        renderProc();
        renderList();
      });
    call('/api/trash', mockTrashPayload(), { timeout: 30000 })
      .then(function (r) {
        var d = r.data || {};
        var tr = d.trash || d;
        if (tr && !tr.items && !tr.summary && !tr.count && S.trash) return;
        S.trash = normTrash(tr);
        renderList();
      });
    call('/api/power', { ok: true, power: mockSys().power }, { timeout: 20000 })
      .then(function (r) {
        var p = (r.data && r.data.power) || r.data || null;
        S.power = p;
        if (S.sys && p) {
          S.sys.power = normSys({ power: p, system: {}, os: '' }).power || S.sys.power;
          renderOverview();
        }
      });

    // ★★★ 2026-12-06：首屏给一份 mock 结果，★ **但立刻触发真实扫描**
    //   用户诉求：「每次打开进行电脑分析（引擎要内置 AI，并且能够自动识别到
    //   mac 或者 Windows 系统）」
    //   ★ 之前的实现只有手动点「开始扫描」才扫 → ★ 打开页面看到的是假数据
    var m = mockResult();
    S.junk = m.junk; S.apps = m.apps; S.bigFiles = m.big_files;
    S.folders = m.folders;
    S.startup = m.startup; S.processes = m.processes; S.trash = m.trash;
    renderDonut();
    renderFunnel();
    renderTop();
    renderProc();
    renderList();

    // ★★ 自动开始真实扫描（★ 打开即分析，不用手点）
    setTimeout(function () {
      try {
        if (typeof startScan === 'function') startScan();
      } catch (e) { /* 忽略 */ }
    }, 260);

    // ★★ 权限体检卡片（★ 2026-12-06）
    setTimeout(function () {
      try { if (typeof loadPermCard === 'function') loadPermCard(); }
      catch (e) { /* 忽略 */ }
    }, 420);

    // 窗口尺寸变化 → 图表 resize
    window.addEventListener('resize', function () {
      if (window.V5Chart) V5Chart.resize();
    });

    window.__PCC_READY = true;
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
