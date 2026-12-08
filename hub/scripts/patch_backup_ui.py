"""工作台备份页 UI 改造（2026-12-04）。

用户原话：
> 「现在设置里面备份，打包好的备份文件看不到在哪儿里，无法打开，
> 更没有一键恢复的脚本，我需要打包，移动到其他电脑，然后一键还原的！」

★ 现状问题（实测）：
  1. `State.backupDir` 硬编码成假的 `'backups/'` → 用户按它找**根本找不到**
  2. 没有「打开文件夹」按钮
  3. 没有「下载 zip」→ 打包好了但拿不走
  4. 没有「上传 zip 还原」→ 搬到新电脑后**根本没法用包还原** ← 最关键
  5. 没有一键脚本的入口

★ 本脚本只改前端（hub/web/app.js + hub/web/style.css）。
   后端接口由 backup-backend agent 补：
     GET  /api/backup/list              → 多了 dir 字段
     GET  /api/backup/{f}/download      → 下载 zip（FileResponse 流式）
     POST /api/backup/open-dir         → 打开 Finder
     POST /api/backup/upload/restore    → 上传 zip 还原
     GET  /api/backup/restore-script    → 一键脚本内容（可直接复制）
"""
import pathlib
import re

ROOT = pathlib.Path("/Users/jiahu/AI-Hub")
APP = ROOT / "hub" / "web" / "app.js"
CSS = ROOT / "hub" / "web" / "style.css"

# ═══════════════════════════════════════════════════════════════
# 一、app.js
# ═══════════════════════════════════════════════════════════════
s = APP.read_text(encoding="utf-8")
orig_len = len(s)

# ── 1. State.backupDir 不再硬编码 ─────────────────────────────
old = "  backupDir: 'backups/',"
new = "  backupDir: '',          /* ★ 由 /api/backup/list 返回的真实目录填 */"
assert old in s, "backupDir 初始值没找到"
s = s.replace(old, new)

# ── 2. loadBackups 记录真实目录 ───────────────────────────────
old2 = """async function loadBackups() {
  const d = await api('/api/backup/list');
  State.backups = d.backups || [];
}"""
new2 = """async function loadBackups() {
  const d = await api('/api/backup/list');
  State.backups = d.backups || [];
  // ★ 2026-12-04：记录**真实**目录（原来是硬编码的假 'backups/'）
  State.backupDir = d.dir || State.backupDir || '';
  State.backupScriptUrl = d.restore_script_url || '';
}"""
assert old2 in s, "loadBackups 没找到"
s = s.replace(old2, new2)

# ── 3. 备份页顶部：真实路径 + 打开文件夹 + 一键脚本 ──────────────
old3 = """      <div class="muted" style="font-size:12px;margin-top:8px;display:flex;align-items:center;gap:10px;flex-wrap:wrap">
        <span>包会存到 <code class="mono">${esc(State.backupDir || 'backups/')}</code>，
        直接拷走这个 .zip 文件即可。</span>
        <button class="btn sm" data-act="backup-cleanup">清理过期包（保留 3 天）</button>
      </div>
    </div>"""
new3 = """      <!-- ★★ 2026-12-04：真实路径 + 打开文件夹 + 迁移向导 -->
      <div class="bk-dir">
        <div class="bk-dir-t">包存在这里</div>
        <div class="bk-dir-p">
          <code class="mono" id="bkDirPath">${esc(State.backupDir || '读取中…')}</code>
          <button class="btn sm" data-act="backup-open-dir" title="在访达里打开这个文件夹">打开文件夹</button>
          <button class="btn sm" data-act="backup-copy-dir" title="复制路径">复制路径</button>
        </div>
        <div class="bk-dir-note">
          把这个 <code class="mono">.zip</code> 拷到另一台电脑 → 在那边用「上传备份包还原」或一键脚本恢复。
        </div>
      </div>
      <div class="muted" style="font-size:12px;margin-top:10px;display:flex;align-items:center;gap:10px;flex-wrap:wrap">
        <button class="btn sm" data-act="backup-cleanup">清理过期包（保留 3 天）</button>
        <span class="muted">共 ${State.backups.length} 个包</span>
      </div>
    </div>

    <!-- ★★ 2026-12-04：迁移向导（打包 → 拷走 → 一键还原）-->
    <div class="card" style="margin-bottom:16px">
      <div class="bk-opts-title" style="margin-bottom:10px">搬到另一台电脑</div>
      <div class="bk-steps">
        <div class="bk-step">
          <div class="bk-step-n">1</div>
          <div class="bk-step-b">
            <b>在这台机器打包</b>
            <i>上面的「打包」按钮，选好要带的内容</i>
          </div>
        </div>
        <div class="bk-step">
          <div class="bk-step-n">2</div>
          <div class="bk-step-b">
            <b>把 .zip 拷过去</b>
            <i>拷贝到 U 盘 / 网盘 / AirDrop 都行</i>
          </div>
        </div>
        <div class="bk-step">
          <div class="bk-step-n">3</div>
          <div class="bk-step-b">
            <b>在新电脑上还原</b>
            <i>两种方式，任选</i>
            <div class="bk-step-ops">
              <button class="btn sm primary" data-act="backup-upload-restore">上传备份包还原</button>
              <button class="btn sm" data-act="backup-script">看一键还原脚本</button>
            </div>
          </div>
        </div>
      </div>
      <input type="file" id="bkUploadInput" accept=".zip,application/zip" style="display:none">
    </div>"""
assert old3 in s, "备份页路径区没找到"
s = s.replace(old3, new3)

# ── 4. 备份列表：加「下载」按钮 + 完整文件名 ──────────────────
old4 = """        html += `<div class="backup-item">
          <span class="backup-name">${esc(b.filename)}</span>
          <span class="backup-meta">${fmtTime(b.ts)} · ${fmtSize(b.size_bytes)}${b.note ? ' · ' + esc(b.note) : ''}</span>
          <span class="backup-tags">${tags.map(t => `<span class="tag">${t}</span>`).join('')}</span>
          <button class="btn sm" data-act="restore" data-file="${esc(b.filename)}">还原</button>
          <button class="btn sm danger" data-act="delbackup" data-file="${esc(b.filename)}">删除</button>
        </div>`;"""
new4 = """        html += `<div class="backup-item">
          <span class="backup-name" title="${esc(b.filename)}">${esc(b.filename)}</span>
          <span class="backup-meta">${fmtTime(b.ts)} · ${fmtSize(b.size_bytes)}${b.note ? ' · ' + esc(b.note) : ''}</span>
          <span class="backup-tags">${tags.map(t => `<span class="tag">${t}</span>`).join('')}</span>
          <!-- ★ 2026-12-04：加「下载」—— 打包好了得能拿走 -->
          <a class="btn sm" data-act="backup-download" data-file="${esc(b.filename)}"
             href="/api/backup/${encodeURIComponent(b.filename)}/download"
             download="${esc(b.filename)}">下载</a>
          <button class="btn sm" data-act="restore" data-file="${esc(b.filename)}">还原</button>
          <button class="btn sm danger" data-act="delbackup" data-file="${esc(b.filename)}">删除</button>
        </div>`;"""
assert old4 in s, "备份列表项没找到"
s = s.replace(old4, new4)

# ── 5. 新增 action 处理 ─────────────────────────────────────
# 找到 onAction 的 switch 结束位置：插入到 'backup-cleanup' 附近
old5 = """  if (!confirm('清理超过 3 天的备份包？\\n\\n（最新的 3 个一定会保留）')) return;"""
new5 = """  if (!confirm('清理超过 3 天的备份包？\\n\\n（最新的 3 个一定会保留）')) return;"""
assert old5 in s

# 在 onAction 函数里加 case —— 先找到 'backup-now' 的 case
old6 = """  if (State.backupOpts) {"""
# 直接在 backup-cleanup 的 handler 函数之后插入新函数
anchor = "async function loadBackups() {"
helpers = '''/* ================================================================
   备份 · 迁移相关动作（2026-12-04）
   ================================================================ */

/** 打开备份目录（访达 / 文件管理器）。 */
async function openBackupDir() {
  try {
    const r = await api('/api/backup/open-dir', { method: 'POST', body: {} });
    toast('已打开：' + (r.dir || State.backupDir), 'ok');
  } catch (e) {
    toast('打开失败：' + e.message, 'err');
    // 兜底：把路径显示出来让用户自己复制
    const el = $('#bkDirPath');
    if (el) { el.style.outline = '2px solid var(--ui-err-text)'; }
  }
}

/** 复制备份目录路径。 */
async function copyBackupDir() {
  const dir = State.backupDir || '';
  if (!dir) { toast('还没读到目录路径', 'err'); return; }
  try {
    await navigator.clipboard.writeText(dir);
    toast('路径已复制', 'ok');
  } catch (e) {
    // 兜底：选中文字让用户自己复制
    const el = $('#bkDirPath');
    if (el) {
      const r = document.createRange();
      r.selectNodeContents(el);
      const sel = window.getSelection();
      sel.removeAllRanges(); sel.addRange(r);
    }
    toast('已选中路径，按 ⌘C 复制', 'ok');
  }
}

/** 上传备份包并还原（搬到新电脑后的主路径）。 */
function uploadBackupRestore() {
  const inp = $('#bkUploadInput');
  if (!inp) { toast('上传控件缺失', 'err'); return; }
  inp.value = '';
  inp.onchange = async () => {
    const f = inp.files && inp.files[0];
    if (!f) return;
    if (!/\\.zip$/i.test(f.name)) { toast('请选 .zip 备份包', 'err'); return; }
    const mb = (f.size / 1048576).toFixed(0);
    if (!confirm(`用「${f.name}」（${mb}MB）还原？\\n\\n`
      + '· 会覆盖当前工作台的数据和代码\\n'
      + '· 还原前会自动留一份回滚快照\\n'
      + '· 建议先关掉正在跑的模块服务')) {
      return;
    }
    const fd = new FormData();
    fd.append('file', f);
    toast('上传中…（大文件可能要几分钟）');
    try {
      const r = await fetch('/api/backup/upload/restore', { method: 'POST', body: fd });
      const j = await r.json();
      if (!r.ok || j.ok === false) {
        throw new Error((j.detail && (j.detail.message || j.detail)) || ('HTTP ' + r.status));
      }
      toast('还原完成，正在重载…', 'ok');
      setTimeout(() => location.reload(), 1600);
    } catch (e) {
      toast('还原失败：' + e.message, 'err');
    }
  };
  inp.click();
}

/** 弹出一键还原脚本。 */
async function showRestoreScript() {
  const box = $('#bkScriptBox');
  try {
    const r = await api('/api/backup/restore-script');
    const txt = r.script || r.content || '';
    const path = r.path || '';
    if (!box) { toast('脚本已生成：' + path, 'ok'); return; }
    box.innerHTML = `
      <div class="bk-script-h">
        <b>一键还原脚本</b>
        <span class="muted fs11">${esc(path ? '已存到 ' + path : '')}</span>
      </div>
      <pre class="bk-script-pre">${esc(txt)}</pre>
      <div class="bk-script-ops">
        <button class="btn sm" data-act="backup-copy-script">复制脚本</button>
        <button class="btn sm" data-act="backup-script-usage">怎么用？</button>
        <button class="btn sm" data-act="backup-script-close">收起</button>
      </div>
      <div class="bk-script-usage" id="bkScriptUsage" style="display:none">
        <b>在新电脑上：</b>
        <ol>
          <li>把备份包（.zip）放到一个你能找到的目录，比如 <code class="mono">~/Downloads</code></li>
          <li>把上面的脚本存成 <code class="mono">restore.py</code></li>
          <li>终端里运行：<code class="mono">python3 restore.py ~/Downloads/aihub-backup-xxxx.zip</code></li>
          <li>脚本会先打印包里的内容让你确认，再还原；<code class="mono">--dry-run</code> 只看不还原</li>
          <li>还原完按提示重新启动工作台</li>
        </ol>
      </div>`;
    box.style.display = 'block';
    box.querySelector('[data-act="backup-copy-script"]').onclick = async () => {
      try { await navigator.clipboard.writeText(txt); toast('脚本已复制', 'ok'); }
      catch (e) { toast('复制失败，请手动选中复制', 'err'); }
    };
    box.querySelector('[data-act="backup-script-usage"]').onclick = () => {
      const u = box.querySelector('#bkScriptUsage');
      if (u) u.style.display = u.style.display === 'none' ? 'block' : 'none';
    };
    box.querySelector('[data-act="backup-script-close"]').onclick = () => { box.style.display = 'none'; };
    box.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  } catch (e) {
    toast('取脚本失败：' + e.message, 'err');
  }
}

'''
assert anchor in s
s = s.replace(anchor, helpers + anchor, 1)

APP.write_text(s, encoding="utf-8")
print(f"✅ app.js 已改（{orig_len} → {len(s)} 字节）")

# ═══════════════════════════════════════════════════════════════
# 二、style.css
# ═══════════════════════════════════════════════════════════════
css = CSS.read_text(encoding="utf-8")
css += """

/* ================================================================
   备份页 · 迁移向导（2026-12-04）
   ================================================================ */
.bk-dir {
  margin-top: 14px;
  padding: 12px 14px;
  border: 1px solid var(--flat-line-2, rgba(0,0,0,.08));
  border-radius: 10px;
  background: var(--ui-surface-2, rgba(0,0,0,.02));
}
.bk-dir-t { font-size: 12px; color: var(--text-3); margin-bottom: 6px; }
.bk-dir-p { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.bk-dir-p code {
  flex: 1;
  min-width: 220px;
  font-size: 12px;
  padding: 5px 9px;
  border-radius: 6px;
  background: var(--ui-surface-solid, #fff);
  border: 1px solid var(--flat-line-2, rgba(0,0,0,.08));
  word-break: break-all;
  user-select: all;
}
.bk-dir-note { margin-top: 8px; font-size: 11.5px; color: var(--text-3); line-height: 1.6; }

/* 迁移三步 */
.bk-steps { display: flex; gap: 10px; flex-wrap: wrap; }
.bk-step {
  flex: 1 1 200px;
  display: flex; gap: 10px;
  padding: 11px 13px;
  border: 1px solid var(--flat-line-2, rgba(0,0,0,.08));
  border-radius: 10px;
  background: var(--ui-surface-solid, #fff);
}
.bk-step-n {
  flex-shrink: 0;
  width: 22px; height: 22px;
  border-radius: 50%;
  display: grid; place-items: center;
  font-size: 12px; font-weight: 700;
  background: var(--ui-accent-soft, rgba(47,163,107,.12));
  color: var(--ui-accent-text, #0B8159);
}
.bk-step-b { min-width: 0; }
.bk-step-b b { display: block; font-size: 12.5px; margin-bottom: 2px; }
.bk-step-b i { font-style: normal; font-size: 11.5px; color: var(--text-3); line-height: 1.55; display: block; }
.bk-step-ops { margin-top: 8px; display: flex; gap: 6px; flex-wrap: wrap; }

/* 一键脚本 */
.bk-script-box {
  margin-top: 12px;
  padding: 12px 14px;
  border: 1px solid var(--flat-line-2, rgba(0,0,0,.08));
  border-radius: 10px;
  background: var(--ui-surface-2, rgba(0,0,0,.02));
}
.bk-script-h { display: flex; align-items: baseline; gap: 10px; margin-bottom: 8px; }
.bk-script-h b { font-size: 13px; }
.bk-script-pre {
  margin: 0 0 9px;
  padding: 11px 13px;
  max-height: 300px;
  overflow: auto;
  border-radius: 8px;
  background: var(--ui-surface-solid, #fff);
  border: 1px solid var(--flat-line-2, rgba(0,0,0,.08));
  font-family: var(--mono, ui-monospace, SFMono-Regular, Menlo, monospace);
  font-size: 11.5px;
  line-height: 1.6;
  white-space: pre;
}
.bk-script-ops { display: flex; gap: 7px; flex-wrap: wrap; }
.bk-script-usage {
  margin-top: 10px;
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--ui-surface-solid, #fff);
  border: 1px solid var(--flat-line-2, rgba(0,0,0,.08));
  font-size: 12px;
  line-height: 1.75;
}
.bk-script-usage ol { margin: 6px 0 0; padding-left: 20px; }
.bk-script-usage code {
  font-family: var(--mono, ui-monospace, SFMono-Regular, Menlo, monospace);
  font-size: 11.5px;
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--ui-surface-2, rgba(0,0,0,.05));
}
"""
CSS.write_text(css, encoding="utf-8")
print("✅ style.css 已加样式")
