// ★ Windows .exe 打包（★ 2026-12-09 定稿）
//
// ★ ★ 为什么用 electron-builder ★ ★
// -----------------------------------------------
// ★ 纯 JS 方案（★ ★ @electron/packager + electron-installer-windows）★ ★
// ★ ★ ★ 都不行：★★ ★ ★
// ★ ★ ★ · electron-installer-windows 走的是 **Squirrel**，★ ★ ★
// ★ ★ ★   它要 **mono + nuget.exe**，★ ★ ★ Windows 上默认没有 ★ ★ ★
// ★ ★ ★ · 自己写 NSIS 脚本太脆 ★ ★ ★
//
// ★ ★ ⇒ ★ ★ 用 electron-builder 的 **nsis target** ★ ★
// ★ ★ ★ 它的 iconv-corefoundation 问题是 **dmg-builder** 拉的，★ ★ ★
// ★ ★ ★ ⇒ ★ ★ package.json 的 overrides 把它标成 optional，★ ★ ★
// ★ ★ ★ ⇒ ★ ★ Windows 上 npm 会跳过（★ ★ ★ 不再 EBADPLATFORM）★★★ ★ ★
//
// ★ ★ macOS 那条线**不用** electron-builder，★ ★ ★
// ★ ★ ★ 用 @electron/packager + hdiutil（★ ★ ★ 见 pack_dmg.js）★★★ ★ ★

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

function main() {
  fs.mkdirSync(DIST, { recursive: true });

  // ── 1. electron-builder 配置（★ ★ ★ 只做 nsis，★ ★ ★ 不碰 dmg）★★★ ★ ★
  const cfgPath = path.join(__dirname, 'electron-builder.win.yml');
  if (!fs.existsSync(cfgPath)) {
    console.error('  ★ 缺配置文件：', cfgPath);
    process.exit(1);
  }

  // ★ ★ ★ 后端与配置要在 extraResources 里，★ ★ ★
  // ★ ★ ★ 先确认它们在（★ ★ ★ CI 上可能没打出来）★★ ★ ★
  const backendSrc = path.join(DIST, 'backend', 'aihub-backend');
  const configSrc = path.join(DIST, '_stage', 'app', 'config');
  for (const [label, p] of [['backend', backendSrc], ['config', configSrc]]) {
    if (!fs.existsSync(p)) {
      console.error(`  ★ 缺 ${label}：${p}`);
      process.exit(1);
    }
  }
  console.log('  ✅ 后端与配置都在位');

  // ── 2. 打 nsis ──
  console.log('★ 打 Windows nsis …');
  const env = {
    ...process.env,
    ELECTRON_MIRROR: process.env.ELECTRON_MIRROR
      || 'https://npmmirror.com/mirrors/electron/',
    ELECTRON_BUILDER_BINARIES_MIRROR:
      process.env.ELECTRON_BUILDER_BINARIES_MIRROR
      || 'https://npmmirror.com/mirrors/electron-builder-binaries/',
  };
  // ★ ★ ★ Windows 上的两个坑（★ ★ ★ 2026-12-09）★★★ ★ ★
  // ★ ★ ★ ① npx 是 ``npx.cmd``（★ ★ ★ 无扩展名的 ``npx`` → ENOENT）★★★ ★ ★
  // ★ ★ ★ ② ``execFileSync`` 不能直接跑 ``.cmd``（★ ★ ★ → EINVAL），★★ ★ ★
  // ★ ★ ★    ★ ★ ★ 必须走 shell ★ ★ ★
  // ★ ★ ★ ⇒ ★ ★ Windows 用 ``shell: true`` + ``npx.cmd`` ★ ★ ★
  const isWin = process.platform === 'win32';
  const NPX = isWin ? 'npx.cmd' : 'npx';
  execFileSync(NPX, [
    'electron-builder', '--win', 'nsis', '--x64', '--publish', 'never',
    '--config', cfgPath,
  ], { cwd: __dirname, stdio: 'inherit', env, shell: isWin });

  // ── 3. 报产物 ──
  const outDir = path.join(DIST, 'win-builder');
  const exes = fs.existsSync(outDir)
    ? fs.readdirSync(outDir).filter((n) => n.toLowerCase().endsWith('.exe'))
    : [];
  if (!exes.length) {
    console.error('  ★ 没生成 .exe，目录内容：',
      fs.existsSync(outDir) ? fs.readdirSync(outDir) : '(目录不存在)');
    process.exit(1);
  }
  for (const n of exes) {
    const p = path.join(outDir, n);
    console.log(`  ✅ 产物：${p}  ${human(fs.statSync(p).size)}`);
  }
}

try {
  main();
} catch (e) {
  console.error('★ 失败：', e && e.stack ? e.stack.slice(0, 1500) : e);
  if (e && e.code) console.error('  ★ code:', e.code);
  if (e && e.message) console.error('  ★ msg :', String(e.message).slice(0, 500));
  process.exit(1);
}
