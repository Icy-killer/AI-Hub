// ★ macOS .app + .dmg 打包（★ 2026-12-08）
//
// ★ ★ 与 Windows 共用 @electron/packager ★ ★
// ★ ★ ★ 不用 electron-builder（★ ★ 它的 dmg-license → iconv-corefoundation
// ★ ★ ★ 在 macOS 27 上**不被允许加载**，★ ★ ★ 在 Windows 上**装不上**）★★★ ★ ★
// ★ ★ ⇒ ★ ★ .app 用 packager 打，★ ★ .dmg 用 hdiutil 手工做 ★ ★

const { packager } = require('@electron/packager');
const { execFileSync, execSync } = require('child_process');
const fs = require('fs');
const path = require('path');
const os = require('os');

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
  try {
    return execSync(`du -sk "${p}" | awk '{print $1}'`, { encoding: 'utf8' }).trim() * 1024;
  } catch (e) { return 0; }
}

async function main() {
  fs.mkdirSync(DIST, { recursive: true });

  console.log('★ 打 .app …');
  const arch = process.argv[2] || process.arch;
  const paths = await packager({
    dir: __dirname,
    out: path.join(DIST, `mac-${arch}`),
    name: APP_NAME,
    appVersion: VERSION,
    appBundleId: 'com.jiahu.aihub',
    platform: 'darwin',
    arch: arch,
    icon: path.join(__dirname, 'build', 'icon.icns'),
    overwrite: true,
    prune: true,
    // ★ ★ ★ ★ ★ ★ ★ @electron/packager 18 的 extraResource 语义与 electron-builder **不同** ★ ★ ★ ★ ★ ★ ★
    // ★ ★ ★ ★ 它会把 from **作为一个子目录**放进 to，★ ★ ★ ★ 做不到「平铺」★★ ★ ★ ★
    // ★ ★ ★ ★ ⇒ ★ ★ ★ ★ 改成：**打完之后手工拷进 Resources/** ★ ★ ★ ★
    // ★ ★ ★ ★ ★ （★ ★ ★ ★ 后端要平铺成 ``Resources/backend/aihub-backend`` ★ ★ ★ ★ ★ ★）
    // ★ ★ ★ ★ ★ （★ ★ ★ ★ main.js 的 backendCandidates 就是按这个布局找的）★★ ★ ★ ★
    appCategoryType: 'public.app-category.productivity',
    darwinDarkModeSupport: true,
  });

  // ★ ★ ★ packager 的输出结构（★ ★ ★ mac）★★ ★ ★
  // ★ ★ ★   <out>/AI-Hub-darwin-arm64/AI-Hub.app  ★ ★ ★
  // ★ ★ ★   —— 目录里**再套一层 .app** ★ ★ ★
  // ★ ★ ★ ⇒ ★ ★ ★ 真正要用的 .app 是**里面那个** ★ ★ ★
  const rawPath = paths[0];
  let appPath = rawPath;
  if (!rawPath.endsWith('.app')) {
    const inner = fs.readdirSync(rawPath)
      .map((n) => path.join(rawPath, n))
      .find((p) => p.endsWith('.app') && fs.statSync(p).isDirectory());
    if (inner) appPath = inner;
  }
  // ★ ★ 统一改名为 AI-Hub.app（★ ★ ★ dmg 里也好看）★★ ★
  const finalPath = path.join(path.dirname(appPath), 'AI-Hub.app');
  if (appPath !== finalPath) {
    fs.rmSync(finalPath, { recursive: true, force: true });
    fs.renameSync(appPath, finalPath);
    console.log(`  ★ 重命名：${path.basename(appPath)} → AI-Hub.app`);
  }
  appPath = finalPath;
  console.log(`  ✅ ${appPath}  ${human(dirSize(appPath))}`);

  // ── 拷后端与配置进 Resources ──
  const resRoot = path.join(appPath, 'Contents', 'Resources');
  console.log('★ 拷后端进 Resources …');
  fs.rmSync(path.join(resRoot, 'backend'), { recursive: true, force: true });
  fs.mkdirSync(path.join(resRoot, 'backend'), { recursive: true });
  fs.cpSync(path.join(DIST, 'backend', 'aihub-backend'),
            path.join(resRoot, 'backend'), { recursive: true });
  fs.cpSync(path.join(DIST, '_stage', 'app', 'config'),
            path.join(resRoot, 'backend', 'config'), { recursive: true });
  console.log('  ✅ 后端已就位');

  // ★ ★ 写中文显示名 ★ ★
  // ★ ★ ★ packager 打出来的 .app 名带平台后缀（★ ★ AI-Hub-darwin-arm64.app）★★ ★ ★
  const plist = path.join(appPath, 'Contents', 'Info.plist');
  if (!fs.existsSync(plist)) {
    console.log('  ★ Info.plist 不在预期位置，★ ★ 实际路径：', plist);
  }
  try {
    execFileSync('plutil', ['-replace', 'CFBundleDisplayName', '-string', '贾虎 AI 工作台', plist]);
    execFileSync('plutil', ['-replace', 'CFBundleName', '-string', 'AI-Hub', plist]);
    console.log('  ✅ Info.plist 已更新');
  } catch (e) { /* ignore */ }

  // ★ ★ 打 dmg ★ ★
  console.log('★ 打 .dmg …');
  const staging = fs.mkdtempSync(path.join(os.tmpdir(), 'aihub-dmg-'));
  try {
    execFileSync('cp', ['-R', appPath, staging]);
    fs.symlinkSync('/Applications', path.join(staging, 'Applications'));
    const out = path.join(DIST, `${APP_NAME}-${VERSION}-macos-${arch}.dmg`);
    if (fs.existsSync(out)) fs.unlinkSync(out);
    execFileSync('hdiutil', [
      'create', '-srcfolder', staging, '-volname', 'AI-Hub', '-fs', 'HFS+',
      '-format', 'UDZO', '-imagekey', 'zlib-level=9', out,
    ], { stdio: 'inherit' });
    console.log(`\n  ✅ 产物：${out}`);
    console.log(`     ${human(fs.statSync(out).size)}`);
  } finally {
    fs.rmSync(staging, { recursive: true, force: true });
  }
}

main().catch((e) => {
  console.error('★ 失败：', e && e.stack ? e.stack.slice(0, 900) : e);
  process.exit(1);
});
