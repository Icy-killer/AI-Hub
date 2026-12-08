// ★ macOS .dmg 手动打包（★ 2026-12-08）
//
// ★ ★ 为什么不用 electron-builder 的 dmg target ★ ★
// -----------------------------------------------
// ★ electron-builder 的 ``dmg-builder`` → ``dmg-license`` → ``iconv-corefoundation``
// ★ ★ 会加载一个**原生模块**，★ ★ 而 macOS 27 上**官方签名的 Node 不允许加载
// ★ ★ adhoc 签名的原生模块**（★ ★ Team ID 不匹配）★★
// ★ ⇒ ★ 直接抛「code signature not valid for use in process」
//
// ★ ★ 解法 ★ ★
// --------
// ★ 1. ★ 用 ``@electron/packager`` 打出 ``.app``（★ ★ 纯 JS，★ ★ 无原生模块问题）★★
// ★ 2. ★ 用 ``hdiutil`` 挂载一个临时 dmg，★ ★ 拷进 .app，★ ★ 再压成最终 dmg
//
// ★ ★ 好处 ★ ★
// · 不依赖 dmg-builder（★ ★ 绕开 iconv）★★
// · 完全控制 dmg 布局（★ ★ 可以做「拖到 Applications」的视觉）★★
// · macOS 原生 hdiutil，★ ★ 产物标准

const { execFileSync, execSync } = require('child_process');
const fs = require('fs');
const path = require('path');
const os = require('os');

const ROOT = path.resolve(__dirname, '..');
const DIST = path.join(ROOT, 'dist');
const BUILD = path.join(__dirname, 'build');
const APP_NAME = 'AI-Hub';
const VERSION = '1.0.0';

function sh(cmd, args, opts = {}) {
  console.log('  $', [cmd, ...args].join(' '));
  return execFileSync(cmd, args, { stdio: 'inherit', ...opts });
}

function human(n) {
  const u = ['B', 'KB', 'MB', 'GB'];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return `${n.toFixed(1)}${u[i]}`;
}

function dirSize(p) {
  try {
    return execSync(`du -sk "${p}" | awk '{print $1}'`, { encoding: 'utf8' }).trim() * 1024;
  } catch { return 0; }
}

async function main() {
  const targetDir = path.join(DIST, 'mac');
  fs.mkdirSync(targetDir, { recursive: true });

  // ── 1. 打包 .app（★ ★ @electron/packager，★ ★ 纯 JS）──
  console.log('★ 打包 .app …');
  const { packager } = require('@electron/packager');
  const appPaths = await packager({
    dir: __dirname,
    out: targetDir,
    name: APP_NAME,
    appVersion: VERSION,
    appBundleId: 'com.jiahu.aihub',
    platform: 'darwin',
    arch: process.arch,
    icon: path.join(BUILD, 'icon.icns'),
    overwrite: true,
    // ★ ★ 后端与资源放 extraResource（★ ★ mac 上进 Contents/Resources）★★
    extraResource: [
      { from: path.join(DIST, '_stage', 'app'), to: 'backend/hub', filter: ['**/*'] },
      { from: path.join(DIST, 'backend', 'aihub-backend'), to: 'backend', filter: ['**/*'] },
    ],
    appCategoryType: 'public.app-category.productivity',
    darwinDarkModeSupport: true,
  });

  const appPath = appPaths[0];
  console.log(`  ✅ ${appPath}  ${human(dirSize(appPath))}`);

  // ── 2. 写 Info.plist 里的中文名与图标 ──
  const plist = path.join(appPath, 'Contents', 'Info.plist');
  sh('plutil', ['-replace', 'CFBundleDisplayName', '-string', '贾虎 AI 工作台', plist]);
  sh('plutil', ['-replace', 'CFBundleName', '-string', 'AI-Hub', plist]);
  console.log('  ✅ Info.plist 已更新');

  // ── 3. 做 dmg ──
  const staging = fs.mkdtempSync(path.join(os.tmpdir(), 'aihub-dmg-'));
  const outDmg = path.join(DIST, `${APP_NAME}-${VERSION}-macos-${process.arch}.dmg`);
  if (fs.existsSync(outDmg)) fs.unlinkSync(outDmg);

  // 3a. 先做一个临时的只读 dmg 当挂载点
  const tmpDmg = path.join(staging, 'tmp.dmg');
  const appName = `${APP_NAME}.app`;
  sh('hdiutil', ['create', '-srcfolder', staging, '-volname', APP_NAME,
                  '-fs', 'HFS+', '-format', 'UDRW', '-size', '4g', tmpDmg]);

  const mountPoint = path.join(staging, 'mnt');
  fs.mkdirSync(mountPoint);
  sh('hdiutil', ['attach', tmpDmg, '-nobrowse', '-readonly', '-mountpoint', mountPoint]);

  try {
    // 3b. 拷 .app 进去 + 建 Applications 软链
    execSync(`cp -R "${appPath}" "${mountPoint}/"`, { stdio: 'inherit' });
    fs.symlinkSync('/Applications', path.join(mountPoint, 'Applications'));

    // 3c. 压缩成最终 dmg
    console.log('★ 压缩 dmg …');
    execSync(`hdiutil convert "${tmpDmg}" -format UDZO -imagekey zlib-level=9 -o "${outDmg}"`,
      { stdio: 'inherit' });
  } finally {
    execSync(`hdiutil detach "${mountPoint}"`, { stdio: 'inherit' });
    fs.rmSync(staging, { recursive: true, force: true });
  }

  const size = fs.statSync(outDmg).size;
  console.log(`\n  ✅ 产物：${outDmg}`);
  console.log(`     ${human(size)}`);

  // ── 4. 校验：真的能挂载吗 ──
  console.log('\n★ 校验 dmg …');
  const checkMnt = fs.mkdtempSync(path.join(os.tmpdir(), 'aihub-check-'));
  sh('hdiutil', ['attach', outDmg, '-nobrowse', '-readonly', '-mountpoint', checkMnt]);
  const inside = fs.readdirSync(checkMnt);
  console.log('  ✅ 挂载成功，内容：', inside.join('、'));
  sh('hdiutil', ['detach', checkMnt]);
  fs.rmSync(checkMnt, { recursive: true, force: true });
}

main().catch((e) => {
  console.error('★ 失败：', e.message);
  process.exit(1);
});
