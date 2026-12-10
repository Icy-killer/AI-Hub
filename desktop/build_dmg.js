// ★ macOS .dmg 手动打包（★ 2026-12-08，★ 2026-12-10 修 extraResource API）★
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
// ★ ★ ★ ★ ★ ★ ★ 2026-12-10 的三个坑 ★ ★ ★ ★ ★ ★ ★
// ----------------------------------------------
// ★ ① ★ ★ @electron/packager 18.x 的 ``extraResource`` **只接受字符串路径** ★ ★
// ★    （★ ★ 18.x 移除了 ``{from, to, filter}`` 对象形式 ★ ★），★ ★
// ★    ★ 而且它把资源复制到 ``Contents/Resources/<basename>`` ★ ★
// ★    ⇒ ★ 需要在磁盘上先拼出一个名为 ``backend`` 的目录，★ ★ 整目录交给它。★★
// ★    （★ 拼装逻辑见 ``stage_backend.js`` ★）
// ★ ② ★ ★ ``packager`` 返回的是**平台目录**（如 ``AI-Hub-darwin-arm64/``），★★
// ★    ★ 真正的 ``.app`` 在它里面，★ ★ 不解析就会 plutil 找不到文件。★★
// ★ ③ ★ ★ dmg 的临时镜像必须**按 app 大小动态给 -size** ★ ★
// ★    （★ 固定 4g 在 app 涨到 3.3GB 时会报「设备上无剩余空间」★★）★
// ★    ★ 且挂载点必须**可读写**（★ 用了 -readonly 会报「Read-only file system」★★）★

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
    // ★ ★ ★ ★ 必须显式 Number()：★ ★ ★ ★
    // ★ ★ ★ ★ awk 的输出是**字符串**，★ ★ ★ ★ 不转的话
    // ★ ★ ★ ★ ``human()`` 里的 ``n.toFixed()`` 会报「Cannot read properties of undefined」。★★★ ★ ★
    return Number(execSync(`du -sk "${p}" | awk '{print $1}'`,
      { encoding: 'utf8' }).trim()) * 1024;
  } catch { return 0; }
}

async function main() {
  const targetDir = path.join(DIST, 'mac');
  fs.mkdirSync(targetDir, { recursive: true });
  // ★ ★ ★ ``--skip-app``：★ ★ ★ 复用上次的 .app（★ ★ ★ 只重做 dmg，★ ★ ★ 调试快）★★ ★ ★
  const SKIP_APP = process.argv.includes('--skip-app');

  // ── 1. 预置打包资源 ──
  // ★ ★ @electron/packager 18.x 的 extraResource 只吃**字符串**（★ ★ 不再支持
  // ★ ★ {from,to,filter}），★ ★ 且复制到 Resources/<basename>。★ ★
  // ★ ★ ⇒ ★ 先在磁盘上拼出名为 ``backend`` 的目录，★ ★ 整目录交给它。★★
  console.log('★ 预置打包资源 …');
  execFileSync(process.execPath, [path.join(__dirname, 'stage_backend.js')],
    { stdio: 'inherit' });

  // ── 2. 打包 .app ──
  console.log('★ 打包 .app …');
  const { packager } = require('@electron/packager');
  const reuseApp = SKIP_APP
    ? fs.readdirSync(targetDir)
      .filter((n) => n.endsWith('-darwin-arm64'))
      .map((n) => path.join(targetDir, n, `${APP_NAME}.app`))
      .find((p) => fs.existsSync(p))
    : null;

  const appPaths = reuseApp ? [reuseApp] : await packager({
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
    // ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★
    // ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★
    // ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★
    // ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★
    // ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★
    // ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★
    // ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★
    extraResource: [path.join(DIST, '_res', 'backend')],
    appCategoryType: 'public.app-category.productivity',
    darwinDarkModeSupport: true,
  });

  // ★ ★ ★ packager 返回的是**平台目录**（如 ``AI-Hub-darwin-arm64/``），
  // ★ ★ ★ 真正的 .app 在它里面。★ ★ ★
  // ★ ★ ★ ★ 兼容两种：★ ★ ★ ① 返回的本身就是 .app ★ ★ ★
  // ★ ★ ★ ★             ② 返回的是目录，★ ★ ★ ★ .app 在里面。★★ ★ ★
  let appPath = appPaths[0];
  if (!appPath.endsWith('.app')) {
    const inner = fs.readdirSync(appPath)
      .filter((n) => n.endsWith('.app'))
      .map((n) => path.join(appPath, n));
    if (inner.length) appPath = inner[0];
  }
  console.log(`  ✅ ${appPath}  ${human(dirSize(appPath))}`);

  // ── 3. 写 Info.plist 里的中文名 ──
  const plist = path.join(appPath, 'Contents', 'Info.plist');
  sh('plutil', ['-replace', 'CFBundleDisplayName', '-string', '贾虎 AI 工作台', plist]);
  sh('plutil', ['-replace', 'CFBundleName', '-string', 'AI-Hub', plist]);
  console.log('  ✅ Info.plist 已更新');

  // ── 4. ★ ★ ★ 装「启动器 wrapper」★ ★ ★（★ ★ ★ 2026-12-10 加 ★ ★ ★）
  // ★ ★ ★ ★ 为什么要 wrapper：★★ ★ ★
  // ★ ★ ★ ★ 环境里只要有 ``ELECTRON_RUN_AS_NODE=1``，★★ ★ ★
  // ★ ★ ★ ★ Electron 的**启动器**会在加载任何 JS 之前就切成「纯 Node 模式」，★★ ★ ★
  // ★ ★ ★ ★ ⇒ ``require('electron')`` 直接报错，★★ ★ ★ 应用 **90ms 就 exit(0)**，★★ ★ ★
  // ★ ★ ★ ★ ⇒ 后端起不来、窗口也没有，★★ ★ ★ 表现为「AI-Hub 打不开」。★★ ★ ★
  // ★ ★ ★ ★ 这个变量是 DSH / 某些开发工具给子进程开 Node 模式时设的，★ ★ ★ ★
  // ★ ★ ★ ★ 从终端、脚本、自动化里启动应用时特别容易中招。★★★★ ★
  // ★ ★ ★ ★
  // ★ ★ ★ ★ 修法：★ ★ ★ **用一个小 wrapper 当 CFBundleExecutable**，★★ ★ ★
  // ★ ★ ★ ★ 它先把 ELECTRON_RUN_AS_NODE 摘掉，★★ ★ ★ 再 exec 真正的 Electron。★★★★ ★
  const macDir = path.join(appPath, 'Contents', 'MacOS');
  const realBin = path.join(macDir, APP_NAME);
  const realBin2 = path.join(macDir, APP_NAME + '.real');
  const wrapper = path.join(macDir, APP_NAME + '-launcher');
  fs.writeFileSync(wrapper, `#!/bin/sh
# ★ ★ ★ AI-Hub 启动器（★ ★ ★ 2026-12-10 加 ★ ★ ★）
# ★ ★ ★ 摘掉 ELECTRON_RUN_AS_NODE，★ ★ ★ 否则 Electron 会跑成纯 Node 模式而秒退。★★ ★ ★
unset ELECTRON_RUN_AS_NODE
export ELECTRON_RUN_AS_NODE
exec "$(dirname "$0")/${APP_NAME}.real" "$@"
`, { mode: 0o755 });
  // ★ ★ ★ ★ 幂等：★ ★ ★ ★ 重跑时 ``.real`` 已存在（★ ★ ★ 上次装过 wrapper ★ ★ ★），★★ ★ ★
  // ★ ★ ★ ★ 这时再 rename 会报 ENOENT。★★ ★ ★ ★ 先把 .real 挪回原位再装。★★ ★ ★
  if (fs.existsSync(realBin2) && !fs.existsSync(realBin)) {
    fs.renameSync(realBin2, realBin);
  }
  fs.renameSync(realBin, realBin2);
  sh('plutil', ['-replace', 'CFBundleExecutable', '-string', APP_NAME + '-launcher',
                path.join(appPath, 'Contents', 'Info.plist')]);
  console.log('  ✅ 已装启动器 wrapper（防 ELECTRON_RUN_AS_NODE 秒退）');

  // ── 5. ★ ★ ★ codesign（★ ★ ad-hoc 签名）★★ ★
  // ★ ★ ★ ★ 顺序很重要：★★ ★ ★ ★ 必须在「装 wrapper」**之后**、★★ ★ ★ ★
  // ★ ★ ★ ★ 在「做 dmg」**之前**。★★ ★ ★ ★
  // ★ ★ ★ ★ 改 bundle 会让已有签名失效，★★ ★ ★ ★ 所以签名必须是最后一步。★★ ★ ★ ★
  // ★ ★ ★ ★ ★ ★ ★ ★ 「--options runtime」不要加，★★ ★ ★ ★ 与 ad-hoc 签名冲突。★★ ★ ★ ★
  console.log('★ ad-hoc 签名 …');
  try {
    sh('codesign', ['--force', '--deep', '--sign', '-', appPath]);
    execFileSync('codesign', ['--verify', '--deep', '--strict', appPath],
      { stdio: ['ignore', 'pipe', 'pipe'] });
    console.log('  ✅ 签名校验通过');
  } catch (e) {
    console.error('  ★ 签名失败：', e.message);
    console.error('  ★ ★ ★ 若报「invalid destination for symbolic link in bundle」，★★ ★ ★');
    console.error('  ★ ★ ★ 说明 _internal 里有**绝对路径软链**，★★ ★ ★');
    console.error('  ★ ★ ★ 修法：stage_backend.js 会解引用它们，★ ★ ★ 重新跑一遍。★★ ★ ★');
    throw e;
  }

  // ── 6. 做 dmg ──
  // ★ ★ ★ 不再用 /tmp（★ 大 app 时 /tmp 会不够，★ 且 hdiutil 的临时镜像很吃空间）★★ ★
  const staging = fs.mkdtempSync(path.join(DIST, '_dmgwork-'));
  const outDmg = path.join(DIST, `${APP_NAME}-${VERSION}-macos-${process.arch}.dmg`);
  if (fs.existsSync(outDmg)) fs.unlinkSync(outDmg);

  // 6a. 临时可读写 dmg
  // ★ ★ ★ ★ 关键：★ ★ ★ ``-size`` 必须**按 app 实际大小动态算**，★★ ★ ★
  // ★ ★ ★ ★ 固定写 ``-size 4g`` 在 app 涨到 3.3GB 时会报「设备上无剩余空间」。★★★ ★ ★
  // ★ ★ ★ ★ 公式：★ app 实际大小 + 20% 余量 + 1GB（HFS+ 元数据/Applications 软链）★★ ★ ★
  const appBytes = dirSize(appPath);
  const needBytes = Math.ceil(appBytes * 1.2) + 1024 * 1024 * 1024;
  const sizeArg = `${Math.ceil(needBytes / (1024 * 1024 * 1024))}g`;
  console.log(`  ★ app ${human(appBytes)} → 镜像预留 ${sizeArg}`);
  const tmpDmg = path.join(staging, 'tmp.dmg');
  const appName = `${APP_NAME}.app`;
  // ★ ★ ★ ★ 仍用 ``hdiutil create``：★★ ★ ★
  // ★ ★ ★ ★ 新版 macOS 会对它打 deprecation 警告，★★ ★ ★
  // ★ ★ ★ ★ 但 ``diskutil image create from blank`` **不支持 ``-fs``/空镜像**，★★ ★ ★
  // ★ ★ ★ ★ （只有 from <源> 的形式），★ ★ ★ ★ 所以 hdiutil 仍是唯一能建空可写镜像的。★★★ ★ ★
  sh('hdiutil', ['create', '-srcfolder', staging, '-volname', APP_NAME,
                  '-fs', 'HFS+', '-format', 'UDRW', '-size', sizeArg, tmpDmg]);

  const mountPoint = path.join(staging, 'mnt');
  fs.mkdirSync(mountPoint);
  // ★ ★ ★ 必须**可读写**挂载：★ ★ ★
  // ★ ★ ★ ★ 之前用了 ``-readonly``，★ ★ ★ ★ 结果 ``cp`` 报「Read-only file system」。★★★ ★ ★
  // ★ ★ ★ ★ 我们要把 .app **拷进**镜像里，★ ★ ★ ★ 挂载点必须可写。★★ ★ ★
  // ★ ★ ★ ★ ★ 从 attach 的输出里抓 ``/dev/diskN``（★ ★ 后面压缩前要 eject 它）★★ ★ ★ ★ ★
  // ★ ★ ★ ★ ★ attach 的输出形如：★★ ★ ★ ★ ★
  // ★ ★ ★ ★ ★   /dev/disk10   GUID_partition_scheme ★ ★ ★ ★ ★
  // ★ ★ ★ ★ ★   /dev/disk10s2 Apple_HFS   <mountpoint> ★ ★ ★ ★ ★
  // ★ ★ ★ ★ ★ ⇒ ★ ★ 取**第一个** /dev/diskN（★ ★ 那是整盘设备）。★★★ ★ ★
  let tmpDevice = '';
  {
    const out = execFileSync('diskutil', ['image', 'attach', tmpDmg,
      '-mountOptions', 'nobrowse', '--mountPoint', mountPoint],
      { encoding: 'utf8', stdio: ['ignore', 'pipe', 'inherit'] });
    console.log('  ' + out.trim());
    const m = out.match(/\/dev\/disk(\d+)/);
    if (m) tmpDevice = `/dev/disk${m[1]}`;
  }
  console.log(`  ★ 临时镜像设备：${tmpDevice || '(未识别)'}`);

  try {
    // 6b. 拷 .app 进去 + 建 Applications 软链
    // ★ ★ ★ ★ 必须是 ``cp -a``：★ ★ ★
    // ★ ★ ★ ★ ``cp -R`` 会**解引用符号链接**，★ ★ ★
    // ★ ★ ★ ★ 把 Electron Framework 的版本化软链（Versions/A、B、C）拍平，★ ★ ★
    // ★ ★ ★ ★ 拍平后 Framework 结构就毁了，★ ★ ★ app 起来会崩。★★★ ★ ★
    execSync(`cp -a "${appPath}" "${mountPoint}/"`, { stdio: 'inherit' });
    fs.symlinkSync('/Applications', path.join(mountPoint, 'Applications'));

    // 6c. 压缩成最终 dmg
    // ★ ★ ★ 必须先**卸载**镜像才能转（★ ★ 挂载着的镜像转不了，★★ ★
    // ★ ★ ★ ★ 而且 hdiutil convert 会报「资源暂时不可用」——★ ★ ★
    // ★ ★ ★ ★ 那是设备还挂在 diskN 上没真正 detach。★★★ ★ ★）
    console.log('★ 压缩 dmg …');
    execSync(`diskutil unmount "${mountPoint}"`, { stdio: 'inherit' });
    // ★ ★ ★ ★ ★ 光 unmount 不够：★ ★ ★ ★
    // ★ ★ ★ ★ ★ 设备还挂在 ``diskN`` 上（只是卷没挂载），★ ★ ★ ★ ★
    // ★ ★ ★ ★ ★ 转换到 99% 时会报「Resource temporarily unavailable」。★★★ ★ ★
    // ★ ★ ★ ★ ★ ⇒ ★ ★ ★ 必须把**整个设备 eject 掉**。★★★★ ★
    if (tmpDevice) {
      try { execSync(`diskutil eject "${tmpDevice}"`, { stdio: 'inherit' }); } catch (_) {}
    }
    // ★ ★ ★ ★ 用 ``diskutil image create from``（★ ★ ★ hdiutil convert 已废弃 ★ ★ ★）
    // ★ ★ ★ ★ 它直接把源镜像转成目标格式，★ ★ ★ ★ 不要求源已 detach。★★ ★ ★
    execSync(`diskutil image create from --format UDZO "${tmpDmg}" "${outDmg}"`,
      { stdio: 'inherit' });
  } finally {
    // ★ ★ 兜底：★ 怕上面的 detach 已经成功，★ ★ 这里再 detach 一次会报错，★ ★ 忽略即可 ★ ★
    try {
      execSync(`diskutil unmount "${mountPoint}"`, { stdio: 'ignore' });
    } catch (_) { /* 已卸载 */ }
    fs.rmSync(staging, { recursive: true, force: true });
  }

  // ★ ★ ★ ★ ``statSync()`` 返回的是 Stats 对象，★ ★ ★ ★
  // ★ ★ ★ ★ 大小属性叫 ``.size``，★ ★ ★ ★ **不是** ``.st_size``（★ ★ ★ 那是 ``stat()`` 的别名）。★★★ ★ ★
  const size = fs.statSync(outDmg).size;
  console.log(`\n  ✅ 产物：${outDmg}`);
  console.log(`     ${human(size)}`);

  // ── 7. 校验：真的能挂载吗 ──
  console.log('\n★ 校验 dmg …');
  const checkMnt = fs.mkdtempSync(path.join(DIST, '_dmgcheck-'));
  sh('diskutil', ['image', 'attach', outDmg,
                   '-mountOptions', 'nobrowse,ro',
                   '--mountPoint', checkMnt]);
  try {
    const inside = fs.readdirSync(checkMnt);
    console.log('  ✅ 挂载成功，内容：', inside.join('、'));
    // ★ ★ ★ 顺手确认 .app 真的在里面、★ ★ ★ 而且后端可执行也在 ★ ★ ★
    const appIn = path.join(checkMnt, `${APP_NAME}.app`);
    if (fs.existsSync(appIn)) {
      const be = path.join(appIn, 'Contents', 'Resources', 'backend');
      console.log('  ★ backend 资源：', fs.existsSync(be) ? '✅ 在位' : '★ 缺失');
      const exe = path.join(be, 'aihub-backend', 'aihub-backend');
      console.log('  ★ 后端可执行：', fs.existsSync(exe) ? '✅ 在位' : '★ 缺失');
    } else {
      console.log('  ★ ★ ★ 镜像里没有 .app ★ ★ ★');
    }
  } finally {
    try { execSync(`diskutil unmount "${checkMnt}"`, { stdio: 'ignore' }); }
    catch (_) { /* 已卸载 */ }
    fs.rmSync(checkMnt, { recursive: true, force: true });
  }
}

main().catch((e) => {
  console.error('★ 失败：', e.message);
  process.exit(1);
});
