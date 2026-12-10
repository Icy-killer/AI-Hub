// ★ Electron 主进程（★ 2026-12-08）
//
// ★ 职责：
//   1. ★ 找到打包进来的 Python 后端（★ resources/backend）
//   2. ★ 拉起它（★ hub.server + 各模块服务）
//   3. ★ 打开工作台窗口（★ 指向本地 hub）
//   4. ★ 退出时干净地关掉子进程
//
// ★ ★ 设计要点 ★ ★
//   · 后端进程**独立于 Electron**，★ ★ 窗口崩了后端还活着
//   · 后端端口固定 8900（★ ★ 与开发环境一致，★ ★ 省得改配置）
//   · 首次启动时若端口被占，★ ★ 先探测健康接口，★ ★ 能连就复用
//   · ★ ★ **数据目录在用户目录**（★ ★ 安装包只读，★ ★ 不能写自己的安装目录）★★

// ★ ★ ★ Electron 的 utility / renderer 子进程**也会加载主进程脚本** ★ ★ ★
// ★ ★ 必须提前退出，★ ★ 否则每个 helper 都会去拉后端（★ ★ 端口冲突、★ ★ 进程混乱）★★
// ★ ★ 判据：★ ★ ``process.type`` ★ ★ —— 主进程是 ``browser``，★ ★ helper 是 ``utility`` / ``renderer`` ★ ★
// ★ ★ ★ ★ ★ 2026-12-10 修（★ ★ ★ **应用秒退的真凶** ★ ★ ★）★ ★ ★ ★ ★
// ★ ★ ★ 环境里如果带着 ``ELECTRON_RUN_AS_NODE=1``，★★ ★ ★
// ★ ★ ★ Electron 的**启动器**会在**加载任何 JS 之前**就切成「纯 Node 模式」，★★ ★ ★
// ★ ★ ★ 此时 ``require('electron')`` 直接报 "Cannot find module 'electron'"，★★ ★ ★
// ★ ★ ★ ⇒ 应用 **90ms 就 exit(0)**，★ ★ ★ 后端起不来、窗口也没有。★★ ★ ★
// ★ ★ ★
// ★ ★ ★ ★ 所以 JS 里 ``delete process.env.*`` **太晚了**（启动器早就分支了）。★★ ★ ★
// ★ ★ ★ ★ 正确做法：**自己重新 exec 一次**，★ ★ ★ 把这个变量从环境里摘掉。★★★★ ★
// ★ ★ ★ （用 ``_AIHUB_RESPAWNED`` 防递归；★ ★ ★ 只在「确实是 Node 模式」时才重启。）
if (process.env.ELECTRON_RUN_AS_NODE && !process.env._AIHUB_RESPAWNED) {
  const { spawnSync } = require('child_process');
  const env = Object.assign({}, process.env);
  delete env.ELECTRON_RUN_AS_NODE;
  env._AIHUB_RESPAWNED = '1';
  const r = spawnSync(process.execPath, process.argv.slice(1), {
    env,
    stdio: 'inherit',
  });
  process.exit(r.status === null ? 1 : r.status);
}
delete process.env.ELECTRON_RUN_AS_NODE;

// ★ ★ ★ Electron 的 utility / renderer 子进程**也会加载主进程脚本** ★ ★ ★
// ★ ★ 必须提前退出，★ ★ 否则每个 helper 都会去拉后端（★ ★ 端口冲突、★ ★ 进程混乱）★★
// ★ ★ 判据：★ ★ ``process.type`` ★ ★ —— 主进程是 ``browser`，★ ★ helper 是 ``utility`` / ``renderer`` ★ ★
if (process.type !== 'browser') {
  process.exit(0);
}

const { app, BrowserWindow, shell, dialog } = require('electron');
const { spawn } = require('child_process');
const path = require('path');
const fs = require('fs');
const http = require('http');
const os = require('os');

// ★ ★ ★ 打包版用**自己的端口**（★ ★ 8901）★★★ ★
// ★ ★ 为什么要分开：★ ★ 开发时 8900 跑着开发版 hub，★ ★ 打包版若也用 8900，
// ★ ★ ★ 两个 hub 抢同一个端口，★ ★ ★ 前端轮询会来回串，★ ★ ★ 表现为「频繁闪动」★★★ ★
// ★ ★ 8901 是给**安装版**用的，★ ★ 跟开发环境完全隔离 ★ ★
const HUB_PORT = Number(process.env.AIHUB_PORT || 8901);
// ★ ★ ★ 模块服务的端口偏移（★ ★ 8910-8928 → 9010-9028）★★★ ★
const PORT_OFFSET = Number(process.env.AIHUB_PORT_OFFSET || 100);
const HUB_URL = `http://127.0.0.1:${HUB_PORT}/`;
const LOG = path.join(os.tmpdir(), 'aihub-electron.log');

let backendProc = null;
let mainWindow = null;

// ── 日志（★ Electron 的 stdout 在 GUI 进程里看不到，★ ★ 写文件）──
function log(...a) {
  const line = a.map((x) => (typeof x === 'string' ? x : JSON.stringify(x))).join(' ');
  try { fs.appendFileSync(LOG, line + '\n'); } catch (e) { /* ignore */ }
  console.log(line);
}

// ── 找后端可执行文件 ─────────────────────────────────────────
function backendCandidates(resRoot) {
  return [
    // ★ 打包后：★ extraResources 把 aihub-backend/ 的内容平铺进 backend/ ★ ★
    // ⇒ ★ 可执行是 backend/aihub-backend，★ ★ 依赖在 backend/_internal ★ ★
    path.join(resRoot, 'backend', 'aihub-backend'),
    path.join(resRoot, 'backend', 'aihub-backend.exe'),
    // ★ 兼容「目录在 backend/aihub-backend/」的另一种布局
    path.join(resRoot, 'backend', 'aihub-backend', 'aihub-backend'),
    path.join(resRoot, 'backend', 'aihub-backend', 'aihub-backend.exe'),
  ];
}

function findBackend(resRoot) {
  for (const c of backendCandidates(resRoot)) {
    try { if (fs.existsSync(c)) return c; } catch (e) { /* ignore */ }
  }
  return null;
}

// ── 后端健康探测 ─────────────────────────────────────────────
function probeHub(timeoutMs = 1200) {
  return new Promise((resolve) => {
    const req = http.get(`${HUB_URL}api/health`, (res) => {
      res.resume();
      resolve(res.statusCode === 200);
    });
    req.on('error', () => resolve(false));
    req.setTimeout(timeoutMs, () => { req.destroy(); resolve(false); });
  });
}

// ── 用户数据目录 ─────────────────────────────────────────────
function userDataDir() {
  if (process.platform === 'darwin') {
    return path.join(os.homedir(), 'Library', 'Application Support', 'AI-Hub');
  }
  if (process.platform === 'win32') {
    return path.join(process.env.APPDATA || path.join(os.homedir(), 'AppData', 'Roaming'), 'AI-Hub');
  }
  return path.join(process.env.XDG_DATA_HOME || path.join(os.homedir(), '.local', 'share'), 'AI-Hub');
}

// ── ★ ★ 装载 API key（★ ★ 首次启动时从安装包带过来）★★ ──
function loadApiKeys(resRoot) {
  // ★ ★ key 文件在 ``backend/config/keys/<ENV_NAME>`` ★ ★
  const keyDir = path.join(resRoot, 'backend', 'config', 'keys');
  let loaded = 0;
  try {
    if (!fs.existsSync(keyDir)) return loaded;
    for (const f of fs.readdirSync(keyDir)) {
      const val = fs.readFileSync(path.join(keyDir, f), 'utf8').trim();
      if (!val) continue;
      // ★ ★ 设进进程环境变量，★ ★ 后端 ``api_key_env`` 就读得到 ★ ★
      process.env[f] = val;
      loaded++;
      log('[hub] 已装载 API key:', f);
    }
  } catch (e) {
    log('[hub!] 装载 API key 失败:', e.message);
  }
  // ★ ★ 顺便把配置导进用户数据目录（★ ★ 后端启动时会读）★★
  try {
    const src = path.join(resRoot, 'backend', 'config', 'settings.json');
    const ud = userDataDir();
    fs.mkdirSync(path.join(ud, 'data'), { recursive: true });
    if (fs.existsSync(src)) {
      fs.copyFileSync(src, path.join(ud, 'data', 'settings.json'));
      log('[hub] 配置已导入用户目录');
    }
  } catch (e) {
    log('[hub!] 导入配置失败:', e.message);
  }
  return loaded;
}


/**
 * ★ ★ ★ 清理占用 HUB_PORT 的**孤儿后端**（★ 2026-12-10）★ ★ ★
 *
 * ★ ★ ★ 为什么需要：★ ★ ★
 * --------------------
 * ★ ★ ★ 上一次运行留下的 aihub-backend 进程可能还占着 8901，★ ★ ★
 * ★ ★ ★ 而 main.js 的 probeHub() 只要探测到有应答就「直接复用」。★★ ★ ★ ★ ★
 * ★ ★ ★ ⇒ ★ ★ ★ 新起的那个后端 bind 失败（errno 48）★ ★ ★ ★ ★
 * ★ ★ ★ ⇒ ★ ★ ★ 旧进程随后退出 ⇒ ★ ★ ★ ★ ★ 8901 没人应答，★★ ★ ★ ★ ★
 * ★ ★ ★ ⇒ ★ ★ ★ ★ ★ 用户看到「工作台打不开」★★ ★ ★ ★ ★
 *
 * ★ ★ ★ 修法：★ ★ ★ 探测到应答时，★ ★ ★ ★ ★
 * ★ ★ ★   ① 确认它是**本安装包的后端**（★ ★ ★ 路径匹配）★★ ★ ★ ★ ★
 * ★ ★ ★   ② 不是的话（★ ★ ★ 或者路径对不上）★★ ★ ★ ★ ★ ⇒ ★ ★ ★ ★ ★ 杀掉它 ★ ★ ★ ★ ★
 */
function killOrphanBackend(port) {
  try {
    const { execSync } = require('child_process');
    const out = execSync(
      `lsof -ti:${port} 2>/dev/null || true`, { encoding: 'utf-8' }).trim();
    if (!out) return 0;
    const pids = out.split(/\s+/).filter(Boolean);
    let killed = 0;
    for (const pid of pids) {
      try {
        // ★ ★ ★ 只杀**同路径的 aihub-backend**，★ ★ ★ 不碰别人的程序 ★ ★ ★
        const cmd = `ps -p ${pid} -o command= 2>/dev/null || true`;
        const cl = execSync(cmd, { encoding: 'utf-8' }).trim();
        if (/aihub-backend/.test(cl)) {
          process.kill(Number(pid), 'SIGKILL');
          killed++;
        }
      } catch (e) { /* ignore */ }
    }
    if (killed) log(`[hub] 清理了 ${killed} 个残留后端进程（端口 ${port}）`);
    return killed;
  } catch (e) {
    return 0;
  }
}

// ── 启动后端 ─────────────────────────────────────────────────
async function startBackend() {
  const resRoot = process.resourcesPath || path.join(__dirname, '..');

  // ★ ★ ★ 关键：★ ★ 先装载 API key，★ ★ ★ 否则后端起来也是「未设置」★★ ★
  loadApiKeys(resRoot);

  const alive = await probeHub();
  if (alive) {
    // ★ ★ ★ 2026-12-10：★ ★ ★ 可能是**残留的孤儿后端**（★ ★ ★ 上次运行留下的）★★ ★ ★
    // ★ ★ ★ 直接复用会导致新后端 bind 失败（errno 48），★ ★ ★ ★ ★ 旧进程退出后 8901 没人应答。★★ ★ ★
    // ★ ★ ★ ⇒ ★ ★ ★ ★ ★ 先清掉它，★ ★ ★ ★ ★ 再重新探测，★★ ★ ★ ★ ★
    killOrphanBackend(HUB_PORT);
    await new Promise((r) => setTimeout(r, 1200));
    const stillAlive = await probeHub();
    if (stillAlive) {
      log('[hub] 检测到已运行的后端，直接复用');
      return true;
    }
    log('[hub] 残留后端已清理，★ 启动自己的');
  }
  log('[hub] 端口', HUB_PORT, '空闲，★ 启动自己的后端');

  const exe = findBackend(resRoot);
  if (!exe) {
    log('[hub] ★ 找不到后端可执行（★ 查找过：' +
        backendCandidates(resRoot).join(' | ') + '）');
    dialog.showErrorBox(
      '找不到后端',
      '安装包里的后端程序缺失。\n请重新下载安装包，或联系维护者。'
    );
    return false;
  }

  // ★ ★ cwd：★ ★ 找代码所在目录 ★ ★
  // ★ ★ 打包后 hub 代码在 ``backend/_internal/hub``（★ PyInstaller 的 _internal 结构）★★
  const candidates = [
    path.join(resRoot, 'backend', '_internal'),
    path.join(resRoot, 'backend'),
    path.join(resRoot, 'backend', 'hub'),
  ];
  const cwd = candidates.find((d) => fs.existsSync(path.join(d, 'hub'))) || candidates[0];

  log('[hub] 启动后端:', exe);
  log('[hub] cwd:', cwd);

  backendProc = spawn(exe, [], {
    cwd,
    stdio: ['ignore', 'pipe', 'pipe'],
    env: {
      ...process.env,
      AIHUB_PORT: String(HUB_PORT),
      // ★ ★ ★ 端口偏移（★ ★ 2026-12-08）★★★ ★
      // ★ ★ ★ 模块服务的端口整体 +100（★ 8913 → 9013）★★ ★ ★
      // ★ ★ ★ ⇒ ★ **打包版与开发版完全隔离** ★ ★ ★
      // ★ ★ ★ ⇒ ★ 两个 hub 不会抢同一个端口、★ ★ ★ 不会抢同一个数据库 ★ ★ ★
      // ★ ★ ★ ⇒ ★ 用户看到的「频繁闪动 / 服务状态乱」★ ★ ★ 彻底解决 ★ ★ ★
      AIHUB_PORT_OFFSET: String(PORT_OFFSET),
      PYTHONUNBUFFERED: '1',
      // ★ ★ ★ 关键：★ ★ 清掉 ELECTRON_RUN_AS_NODE ★ ★ ★
      // ★ ★ 它会让子进程以纯 Node 模式跑，★ ★ Python 没事，★ ★ 但不能传给 Electron 自己 ★ ★
      ELECTRON_RUN_AS_NODE: '',
    },
  });

  backendProc.stdout.on('data', (d) => log('[hub] ' + String(d).trim()));
  backendProc.stderr.on('data', (d) => log('[hub!] ' + String(d).trim()));
  backendProc.on('error', (e) => log('[hub!] 启动失败:', e.message));
  backendProc.on('exit', (code, sig) => {
    log('[hub] 后端退出:', code, sig);
    backendProc = null;
  });

  // ★ 等后端就绪（★ 最多 60 秒）
  for (let i = 0; i < 120; i++) {
    await new Promise((r) => setTimeout(r, 500));
    if (await probeHub(800)) {
      log('[hub] 后端就绪');
      return true;
    }
  }
  log('[hub] 后端启动超时（★ 60 秒）');
  return false;
}

// ── 窗口 ─────────────────────────────────────────────────────
function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1080,
    minHeight: 680,
    title: '贾虎 AI 工作台',
    backgroundColor: '#faf9f7',
    titleBarStyle: process.platform === 'darwin' ? 'hiddenInset' : 'default',
    webPreferences: {
      nodeIntegration: false,
      contextIsolation: true,
      sandbox: true,
    },
  });

  mainWindow.loadURL(HUB_URL);

  // ★ 外部链接走系统浏览器（★ 不要在应用里开新窗口）
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    shell.openExternal(url);
    return { action: 'deny' };
  });

  mainWindow.on('closed', () => { mainWindow = null; });
}

// ── 生命周期 ─────────────────────────────────────────────────
app.whenReady().then(async () => {
  log('[hub] Electron 就绪 · v' + process.versions.electron);
  const ok = await startBackend();
  if (ok) createWindow();
  else {
    log('[hub] ★ 后端没起来，★ 弹窗告知');
    dialog.showErrorBox('启动失败', '后端服务没能启动，请查看日志文件：\n' + LOG);
  }

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

function stopBackend() {
  if (backendProc) {
    try { backendProc.kill('SIGTERM'); } catch (e) { /* ignore */ }
    backendProc = null;
  }
}

// ★ ★ ★ 窗口全关 ≠ 应用退出 ★ ★ ★
// ★ ★ macOS 上关掉窗口后应用还活着，★ ★ ★ 但如果这里就杀后端，
// ★ ★ ★ 用户再点 Dock 图标重新打开时，★ ★ ★ 后端已经没了 → 页面空白 ★ ★ ★
// ⇒ ★ ★ 只在**真正退出**时（★ ★ before-quit）才停后端 ★ ★
app.on('window-all-closed', () => {
  // ★ ★ macOS 惯例：★ ★ 关窗口不退出应用 ★ ★
  if (process.platform !== 'darwin') {
    stopBackend();
    app.quit();
  }
});

app.on('before-quit', stopBackend);
