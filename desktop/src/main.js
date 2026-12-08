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

const { app, BrowserWindow, shell, dialog } = require('electron');
const { spawn } = require('child_process');
const path = require('path');
const fs = require('fs');
const http = require('http');
const os = require('os');

const HUB_PORT = 8900;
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

// ── 启动后端 ─────────────────────────────────────────────────
async function startBackend() {
  const resRoot = process.resourcesPath || path.join(__dirname, '..');

  const alive = await probeHub();
  if (alive) {
    log('[hub] 检测到已运行的后端，直接复用');
    return true;
  }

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

app.on('window-all-closed', () => {
  stopBackend();
  if (process.platform !== 'darwin') app.quit();
});

app.on('before-quit', stopBackend);
