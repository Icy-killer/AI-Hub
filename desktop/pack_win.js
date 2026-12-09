// ★ Windows .exe 打包（★ 2026-12-08）
//
// ★ ★ 为什么不用 electron-builder ★ ★
// -----------------------------------------------
// ★ electron-builder → dmg-builder → dmg-license → iconv-corefoundation
// ★ ★ 那个包的 ``os: ["darwin"]`` ★ ★
// ★ ★ ⇒ ★ Windows 上 ``npm install`` 直接 **EBADPLATFORM** 失败 ★ ★
// ★ ★ ⇒ ★ 而且 macOS 27 上官方签名的 Node **也不许加载**它（★ 之前的坑）★★★ ★ ★
//
// ★ ★ 改用两个纯 JS 工具 ★ ★
// -----------------------
// ★ · ``@electron/packager`` → ★ ★ 打目录（★ ★ mac/win 通用，★ ★ 无原生模块）★★ ★
// ★ · ``electron-installer-windows`` → ★ ★ 生成 .exe（★ ★ NSIS）★★ ★
// ★ ★ Windows 的 exe 其实只是一个 **自解压安装包**，★ ★ 里面装的是那个目录 ★ ★

const { packager } = require('@electron/packager');
const { createWindowsInstaller } = require('electron-installer-windows');
const { execFileSync } = require('child_process');
const fs = require('fs');
const path = require('path');

const ROOT = path.resolve(__dirname, '..');
const DIST = path.join(ROOT, 'dist');
const APP_NAME = 'AI-Hub';
const VERSION = '1.0.0';

function human(n) {
  const u = ['B', 'KB', 'MB', 'GB'];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return `${n.toFixed(1)}${u[i]}`;
}

function dirSize(p) {
  let total = 0;
  const walk = (d) => {
    let items = [];
    try { items = fs.readdirSync(d, { withFileTypes: true }); } catch (e) { return; }
    for (const it of items) {
      const fp = path.join(d, it.name);
      if (it.isDirectory()) walk(fp);
      else { try { total += fs.statSync(fp).size; } catch (e) { /* ignore */ } }
    }
  };
  walk(p);
  return total;
}

async function main() {
  fs.mkdirSync(DIST, { recursive: true });

  // ── 1. 打目录 ──
  console.log('★ 打 Windows 目录 …');
  const paths = await packager({
    dir: __dirname,
    out: path.join(DIST, 'win'),
    name: APP_NAME,
    appVersion: VERSION,
    appBundleId: 'com.jiahu.aihub',
    platform: 'win32',
    arch: 'x64',
    icon: path.join(__dirname, 'build', 'icon.ico'),
    overwrite: true,
    prune: true,
    // ★ ★ 后端与配置放进 resources ★ ★
    // ★ ★ ★ packager 18 的 extraResource **不支持 filter**（★ ★ 那是 electron-builder 的语法）★★ ★
    // ★ ★ ★ 也不接受嵌套的 to（★ ★ 会把对象丢给 path.basename）★★ ★
    // ★ ★ ★ ⇒ ★ ★ 只用三项，★ ★ ★ to 都是 Resources 下的**单层**路径 ★ ★ ★
    extraResource: [
      { from: path.join(DIST, '_stage', 'app'), to: 'backend_hub' },
      { from: path.join(DIST, 'backend', 'aihub-backend'), to: 'backend' },
      { from: path.join(DIST, '_stage', 'app', 'config'), to: 'backend_config' },
    ],
    win32metadata: {
      CompanyName: '贾虎',
      FileDescription: '贾虎 AI 工作台',
      ProductName: '贾虎 AI 工作台',
      InternalName: APP_NAME,
    },
  });

  const appDir = paths[0];
  console.log(`  ✅ ${appDir}  ${human(dirSize(appDir))}`);

  // ── 拷后端与配置（★ Windows：★ ★ 资源在 exe 同级目录）★★ ★
  console.log('★ 拷后端 …');
  fs.rmSync(path.join(appDir, 'backend'), { recursive: true, force: true });
  fs.mkdirSync(path.join(appDir, 'backend'), { recursive: true });
  // ★ ★ ★ Windows 上**没有 cp 命令**（★ ★ ★ 那是 Unix 的）★★ ★ ★
  // ★ ★ ★ ⇒ ★ ★ ★ 用 Node 的 fs.cpSync（★ ★ ★ Node 16.7+，★ ★ ★ 跨平台）★★ ★ ★
  fs.cpSync(path.join(DIST, 'backend', 'aihub-backend'),
            path.join(appDir, 'backend'), { recursive: true });
  fs.cpSync(path.join(DIST, '_stage', 'app', 'config'),
            path.join(appDir, 'backend', 'config'), { recursive: true });
  console.log('  ✅ 后端已就位');

  // ── 2. 生成 .exe ──
  console.log('★ 生成 .exe（NSIS）…');
  const outDir = path.join(DIST, 'win-installer');
  fs.mkdirSync(outDir, { recursive: true });

  const exePath = await createWindowsInstaller({
    appDirectory: appDir,
    outputDirectory: outDir,
    authors: '贾虎',
    description: '贾虎 AI 工作台 · 本地优先的 AI 工作台',
    exeName: '贾虎 AI 工作台',
    setupExe: `${APP_NAME}-${VERSION}-windows-x64.exe`,
    setupIcon: path.join(__dirname, 'build', 'icon.ico'),
    uninstallDisplayName: '贾虎 AI 工作台',
    shortcutName: '贾虎 AI 工作台',
    language: '2052',           // ★ ★ 简体中文（★ 2052 = zh-CN）★★ ★
    allowToChangeInstallationDirectory: true,
    oneClick: false,
    perMachine: false,
    createDesktopShortcut: true,
    createStartMenuShortcut: true,
  });

  console.log(`\n  ✅ 产物：${exePath}`);
  try {
    console.log(`     ${human(fs.statSync(exePath).size)}`);
  } catch (e) { /* ignore */ }
}

main().catch((e) => {
  console.error('★ 失败：', e && e.stack ? e.stack.slice(0, 800) : e);
  process.exit(1);
});
