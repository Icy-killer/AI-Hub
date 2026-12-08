// ★ 用 Electron 的 Node 跑 electron-builder（★ ★ 绕开 Node 24 的库签名限制）★
const { spawn } = require('child_process');
const path = require('path');
const eb = path.join(__dirname, 'node_modules', '.bin', 'electron-builder');
const args = process.argv.slice(2);
console.log('[run] electron-builder', args.join(' '));
const r = spawn(eb, args, { stdio: 'inherit', cwd: __dirname, shell: false });
r.on('exit', c => process.exit(c));
