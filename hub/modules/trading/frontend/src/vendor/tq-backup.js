/**
 * 💾 备份与恢复面板（v3.4.1）
 *
 * 为什么做这个：
 *   虎哥清理桌面/数据包时，APP 的桌面副本被删 → 双击打不开；
 *   期间还误清空了持仓与委托记录。
 *   所以除了「自动备份」，还要给一个**看得见、能操作**的入口。
 *
 * 面板内容：
 *   ① 数据健康自检（库是不是空的？有没有备份可救）
 *   ② 历史备份列表（时间 + 大小 + 恢复按钮）
 *   ③ 立即备份
 */
(function () {
  const TQ = window.TQ = window.TQ || {};

  let _backups = [];
  let _status = {};

  async function loadBackupStatus() {
    const body = document.getElementById('docBackupBody');
    const sub = document.getElementById('docBackupSub');
    if (!body) return;
    try {
      const [st, list] = await Promise.all([
        api('/api/v1/backup/status'),
        api('/api/v1/backup/list'),
      ]);
      _status = st.data || {};
      _backups = (list.data && list.data.items) || [];
    } catch (e) {
      body.innerHTML = `<div class="empty sm"><div class="empty-ico"><span class="tq-ico" data-ico="save"></span></div>加载失败</div>`;
      return;
    }

    if (sub) {
      sub.textContent = `数据库 ${fmtSize(_status.db_size)} · ${_backups.length} 份备份`;
    }

    const warn = _status.empty
      ? `<div class="risk-alert"> ${esc(_status.hint || '数据库为空')}</div>`
      : `<div class="ep-box" style="margin-bottom:var(--sp-3)">
           <div class="ep-title"><span class="tq-ico" data-ico="check"></span> 数据正常</div>
           <div class="ep-row"><span>自选股</span><b>${_status.watchlist_count ?? '—'} 只</b></div>
           <div class="ep-row"><span>持仓记录</span><b>${_status.position_count ?? '—'} 条</b></div>
           <div class="ep-row"><span>数据库大小</span><b>${fmtSize(_status.db_size)}</b></div>
           <div class="ep-note"><span class="tq-ico" data-ico="bulb"></span> APP 每次启动都会自动备份一次（保留最近 20 份），
             存在数据目录的 <code>backups/</code> 文件夹里。</div>
         </div>`;

    const rows = _backups.length ? _backups.map((b) => `
      <tr>
        <td class="code"><b>${esc(b.name)}</b><div class="sub2">${esc(b.mtime)}</div></td>
        <td class="num">${fmtSize(b.size)}</td>
        <td><button class="btn plain sm" onclick="restoreBackup('${esc(b.name)}')">恢复</button></td>
      </tr>`).join('')
      : `<tr><td colspan="3"><div class="empty sm"><div class="empty-ico"><span class="tq-ico" data-ico="save"></span></div>还没有备份<br>
          <span class="sub">点右上角「<span class="tq-ico" data-ico="package"></span> 立即备份」创建第一份</span></div></td></tr>`;

    body.innerHTML = `${warn}
      <div class="sec-title">历史备份（${_backups.length} 份）</div>
      <div class="scroll"><table>
        <thead><tr><th>备份文件</th><th class="num">大小</th><th>操作</th></tr></thead>
        <tbody>${rows}</tbody>
      </table></div>`;
  }

  function fmtSize(n) {
    if (!n) return '0 B';
    if (n < 1024) return n + ' B';
    if (n < 1024 * 1024) return (n / 1024).toFixed(1) + ' KB';
    return (n / 1024 / 1024).toFixed(1) + ' MB';
  }

  function runBackupNow() {
    toast('正在备份…');
    api('/api/v1/backup/run', { method: 'POST' }).then(j => {
      toast(j.message || (j.code === 0 ? '备份完成' : '备份失败'), j.code === 0 ? 'ok' : 'err');
      loadBackupStatus();
    });
  }

  function restoreBackup(name) {
    if (!confirm(`用备份「${name}」覆盖当前数据库？\n\n· 当前数据会先自动备份一份（before-restore）\n· 恢复后需要重启 APP 生效\n\n确定继续？`)) return;
    api('/api/v1/backup/restore', { method: 'POST', body: { name } }).then(j => {
      toast(j.message || (j.code === 0 ? '已恢复' : '恢复失败'), j.code === 0 ? 'ok' : 'err');
      if (j.code === 0) {
        setTimeout(() => location.reload(), 1500);
      }
    });
  }

  window.loadBackupStatus = loadBackupStatus;
  window.runBackupNow = runBackupNow;
  window.restoreBackup = restoreBackup;
})();
