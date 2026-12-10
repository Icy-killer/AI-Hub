// ★ ★ ★ 打包资源预置（★ 2026-12-10）★ ★ ★
//
// ★ ★ 为什么需要这个脚本 ★ ★
// --------------------------
// ★ @electron/packager 18.x 的 ``extraResource`` **只接受字符串路径**（★ ★ 不再支持
// ★ ★ ``{from, to, filter}`` 对象形式 ★ ★），★★ ★ 而且它会把资源复制到
// ★ ★ ``Contents/Resources/<basename>`` ★ ★ —— ★ ★ ★ 目录名就是 basename ★ ★ ★
//
// ★ ⇒ ★ 我们需要的最终布局是：★ ★
// ★     Contents/Resources/backend/aihub-backend        ← PyInstaller 可执行
// ★     Contents/Resources/backend/_internal/...        ← PyInstaller 依赖
// ★     Contents/Resources/backend/hub/...              ← hub 代码（模块用）
// ★     Contents/Resources/backend/config/...           ← 配置与 API key
//
// ★ ⇒ ★ 办法：★ ★ **先在磁盘上拼出一个名为 ``backend`` 的目录**，★ ★
// ★ ★ ★ 然后把它的路径（字符串）交给 extraResource。★ ★ ★
// ★ ★ ★ basename 就是 ``backend``，★ ★ ★ 复制过去就是 ``Resources/backend/``。★ ★ ★
//
// ★ ★ ★ 附带处理：★ ★ ★
// ★   1. ★ PyInstaller 的「嵌套目录」坑：★ 静态文件被包成同名目录，★ 真文件在目录里 ★
// ★      ⇒ ★ 这里做一次「拍平」：★ 目录里有同名真文件就拍出来 ★
// ★   2. ★ 绝对路径符号链接：★ 会让 codesign 报「invalid destination for symbolic
// ★      link in bundle」，★ ★ ★ 这里统一解引用成实体文件 ★ ★ ★

const fs = require('fs');
const path = require('path');
const { execSync } = require('child_process');

const ROOT = path.resolve(__dirname, '..');
const DIST = path.join(ROOT, 'dist');
const STAGE_RES = path.join(DIST, '_res');

function human(n) {
  const u = ['B', 'KB', 'MB', 'GB'];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return `${n.toFixed(1)}${u[i]}`;
}

// ── 1. 拷一个目录（★ ★ ★ 用 cp -a ★ ★ ★，★ 不要用 cp -R ★ ★ ★）──
// ★ ★ ★ cp -R 会**解引用符号链接**，★ 把 Electron Framework 的版本化软链拍平，
// ★ ★ ★ 拍平后 Framework 的版本号目录结构就毁了，★ app 会起不来。★★★ ★ ★
function copyDir(src, dst) {
  if (!fs.existsSync(src)) return false;
  fs.mkdirSync(path.dirname(dst), { recursive: true });
  execSync(`cp -a "${src}" "${dst}"`, { stdio: 'inherit' });
  return true;
}

// ── 2. ★ ★ ★ 「嵌套目录」拍平 ★ ★ ★
// PyInstaller 把静态资源（.html/.css/.js）打包成**同名目录**，
// ★ 真文件在目录里面：★ ``web/index.html/index.html`` ★
// ★ ⇒ 拍平成 ``web/index.html`` ★
function flattenNestedDirs(root) {
  let changed = 0;
  let dir;
  while ((dir = findNestedDir(root)) !== null) {
    const inner = path.join(dir, path.basename(dir));
    let innerStat = null;
    try { innerStat = fs.statSync(inner); } catch (_) { innerStat = null; }
    if (!innerStat || !innerStat.isDirectory()) break;
    // ★ 把内层内容搬到外层（同名则跳过）★
    let innerEntries = [];
    try { innerEntries = fs.readdirSync(inner); } catch (_) { break; }
    for (const entry of innerEntries) {
      const from = path.join(inner, entry);
      const to = path.join(dir, entry);
      if (fs.existsSync(to)) continue;
      try { fs.renameSync(from, to); } catch (_) { /* 跨设备等 */ }
    }
    try { fs.rmSync(inner, { recursive: true, force: true }); } catch (_) {}
    changed++;
    if (changed > 5000) break;
  }
  return changed;
}

function findNestedDir(root) {
  let stack = [root];
  while (stack.length) {
    const d = stack.pop();
    let entries;
    try { entries = fs.readdirSync(d, { withFileTypes: true }); } catch (_) { continue; }
    for (const e of entries) {
      if (!e.isDirectory()) continue;
      const p = path.join(d, e.name);
      // ★ 同名目录里有同名条目 ⇒ 就是 PyInstaller 的嵌套目录 ★
      const inner = path.join(p, e.name);
      let innerStat = null;
      try { innerStat = fs.statSync(inner); } catch (_) { innerStat = null; }
      if (innerStat && innerStat.isDirectory()) return p;
      stack.push(p);
    }
  }
  return null;
}

// ── 3. ★ ★ ★ 解引用所有符号链接 ★ ★ ★
// 绝对路径软链会让 codesign 失败：★「invalid destination for symbolic link in bundle」
// ★ 相对软链留在 bundle 内部是安全的，★ 但为了稳妥（★ 且 dmg 里路径会变 ★），
// ★ ★ ★ 统一换成实体文件。★★ ★
function derefSymlinks(root) {
  let n = 0;
  let abs = 0;
  let entries;
  try {
    entries = execSync(`find "${root}" -type l -print`, { encoding: 'utf8' })
      .split('\n').filter(Boolean);
  } catch (_) { return { n: 0, abs: 0 }; }

  for (const link of entries) {
    const target = fs.readlinkSync(link);
    if (path.isAbsolute(target)) abs++;
    let real;
    try { real = fs.realpathSync(link); } catch (_) { continue; }
    if (!fs.existsSync(real)) continue;
    try {
      fs.copyFileSync(real, link + '.derefed');
      fs.unlinkSync(link);
      fs.renameSync(link + '.derefed', link);
      n++;
    } catch (_) {}
  }
  return { n, abs };
}

function dirSize(p) {
  try {
    return execSync(`du -sk "${p}" | awk '{print $1}'`, { encoding: 'utf8' }).trim() * 1024;
  } catch (_) { return 0; }
}

function main() {
  console.log('★ 预置打包资源 …');

  const backendSrc = path.join(DIST, 'backend', 'aihub-backend');
  const appSrc = path.join(DIST, '_stage', 'app');

  if (!fs.existsSync(backendSrc)) {
    console.error('  ★ 缺后端：', backendSrc, '★ 先跑 build_backend');
    process.exit(1);
  }
  if (!fs.existsSync(appSrc)) {
    console.error('  ★ 缺 staging：', appSrc, '★ 先跑 build_desktop --stage-only');
    process.exit(1);
  }

  // ★ ★ ★ 清干净重建 ★ ★ ★
  fs.rmSync(STAGE_RES, { recursive: true, force: true });
  const resBackend = path.join(STAGE_RES, 'backend');
  fs.mkdirSync(resBackend, { recursive: true });

  // ── 3a. PyInstaller 后端：★ 可执行 + _internal 平铺进 backend/ ★
  // ★ 「aihub-backend」目录里的内容要**平铺**到 backend/ 下：★★ ★
  // ★   backend/aihub-backend        ← 可执行
  // ★   backend/_internal/...        ← 依赖
  // ★ ★ ★ main.js 的 backendCandidates 找的正是 ``backend/aihub-backend`` ★ ★ ★
  console.log('  ★ 拷后端（PyInstaller 产物）…');
  copyDir(backendSrc, resBackend);
  // ★ copyDir 把整个 aihub-backend/ 拷成了 backend/aihub-backend/ ★
  // ★ main.js 也兼容这个布局（``backend/aihub-backend/aihub-backend``），★ ★
  // ★ 但 config/keys 要在 ``backend/config/``（main.js 的 loadApiKeys 找它）★★
  console.log('  ✅ 后端就位');

  // ── 3b. hub 代码 + 配置 → backend/hub/ 与 backend/config/ ──
  // ★ ★ ★ 注意：★ 「嵌套目录」坑在这里最致命 ★ ★ ★
  // ★ ★ ★ 静态资源（index.html/css/js）被 PyInstaller/打包打成同名目录，★★ ★ ★
  // ★ ★ ★ 模块的 web_dir 定位必须能穿透这层嵌套。★★ ★ ★
  console.log('  ★ 拷 hub 代码与配置 …');
  copyDir(path.join(appSrc, 'hub'), path.join(resBackend, 'hub'));
  copyDir(path.join(appSrc, 'config'), path.join(resBackend, 'config'));
  copyDir(path.join(appSrc, 'registry.yaml'), path.join(resBackend, 'registry.yaml'));
  copyDir(path.join(appSrc, 'assets'), path.join(resBackend, 'assets'));
  console.log('  ✅ hub 代码与配置就位');

  // ── 3c. 拍平嵌套目录 ──
  console.log('  ★ 拍平 PyInstaller 嵌套目录 …');
  const flattened = flattenNestedDirs(resBackend);
  console.log(`  ✅ 拍平 ${flattened} 个嵌套目录`);

  // ── 3d. 解引用符号链接 ──
  console.log('  ★ 解引用符号链接（codesign 需要）…');
  const deref = derefSymlinks(resBackend);
  console.log(`  ✅ 解引用 ${deref.n} 个软链（其中绝对路径 ${deref.abs} 个）`);

  // ── 3e. 校验 ──
  const exe = path.join(resBackend, 'aihub-backend', 'aihub-backend');
  const exeFlat = path.join(resBackend, 'aihub-backend');
  const realExe = fs.existsSync(exeFlat) && fs.statSync(exeFlat).isFile() ? exeFlat
    : (fs.existsSync(exe) ? exe : null);
  console.log(`  ★ 后端可执行：${realExe ? path.relative(resBackend, realExe) : '★ 找不到'}`);
  console.log(`  ★ 总大小：${human(dirSize(resBackend))}`);
  console.log(`\n  ✅ 资源就位：${STAGE_RES}/backend`);
  console.log(`     ★ extraResource 用这个字符串路径（★ ★ ★ basename 是 backend ★ ★ ★）`);
}

try {
  main();
} catch (e) {
  console.error('★ 失败：', e && e.stack ? e.stack.slice(0, 2000) : e);
  process.exit(1);
}
