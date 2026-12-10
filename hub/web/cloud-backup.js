/* 云备份面板（2026-12-10）—— 挂在设置页 → 云备份 tab
 * ★ 2026-12-10 重做：★ ★ ★
 *   · 配置能回显（★ ★ ★ 原来 State.cloudConfig 从没被填过，★ ★ ★ 表单永远空白）★★ ★ ★
 *   · 「立即备份」真备份+上传（★ ★ ★ 原来叫「上传当前备份」，★ ★ ★ 语义不清）★★ ★ ★
 *   · 「从云端恢复」真恢复（★ ★ ★ 原来只下载到 /tmp，★ ★ ★ 没导入数据库）★★ ★ ★
 *   · 备份历史（时间 / 大小 / 版本）+ 删除
 */
(function () {
  const CB = window.CB = window.CB || {};

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  function human(n) {
    n = Number(n) || 0;
    const u = ['B', 'KB', 'MB', 'GB', 'TB'];
    let i = 0;
    while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
    return n.toFixed(1) + u[i];
  }

  function fmtTime(v) {
    if (!v) return '';
    // ★ AList 返回的是 RFC3339；local 返回的是 unix 时间戳
    if (typeof v === 'number') {
      const d = new Date(v * 1000);
      if (isNaN(d.getTime())) return String(v);
      return d.toLocaleString('zh-CN', { hour12: false });
    }
    const s = String(v).replace('T', ' ').replace(/\.\d+Z?$/, '').replace(/Z$/, '');
    return s;
  }

  /* ---------- 渲染 ---------- */
  CB.render = function () {
    const backends = State.cloudBackends || [];
    const cur = State.cloudBackend || '';
    let html = '<div class="cloud-wrap">';

    /* ── ① 存储通道 ── */
    html += '<div class="cloud-sec"><div class="cloud-sec-h">存储通道</div>';
    html += '<div class="cloud-hint">备份会上传到下面选的空间。'
      + 'AList 可以一次把百度/阿里/夸克等网盘都挂上；WebDAV 适合坚果云或 NAS；'
      + '本地目录适合已经在挂载的 NAS 或外置盘。</div>';

    if (!backends.length) {
      html += '<div class="cloud-empty">加载中…</div>';
    } else {
      html += '<div class="cloud-bs">';
      for (const b of backends) {
        const on = b.id === cur ? ' on' : '';
        html += '<button class="cloud-b' + on + '" data-cb-pick="' + esc(b.id) + '">';
        html += '<div class="cloud-b-t">' + esc(b.label) + '</div>';
        html += '<div class="cloud-b-d">' + esc(b.hint || '') + '</div>';
        html += '<div class="cloud-b-s">' + (b.configured ? '已配置' : '待配置') + '</div>';
        html += '</button>';
      }
      html += '</div>';
    }

    const curB = backends.find(b => b.id === cur);
    if (curB) html += CB.renderForm(curB);

    /* ── ② 操作区 ── */
    html += '<div class="cloud-sec"><div class="cloud-sec-h">立即备份 / 恢复</div>';
    html += '<div class="cloud-hint">'
      + '「立即备份」会把统一库 + 各模块数据打包上传到云端 '
      + '<code>/AI-Hub-备份</code> 目录。'
      + '换电脑时，在新机器上装好同一个网盘通道，点「从云端恢复」即可把数据搬回来。'
      + '</div>';
    html += '<div class="cloud-acts">';
    html += '<button class="btn primary" data-cb-upload>立即备份到云端</button>';
    html += '<button class="btn" data-cb-refresh>刷新列表</button>';
    html += '<button class="btn" data-cb-test>测试连接</button>';
    html += '</div>';
    html += '<div id="cbMsg" class="cloud-msg"></div>';
    html += '</div>';

    /* ── ③ 备份历史 ── */
    html += '<div class="cloud-sec"><div class="cloud-sec-h">备份历史</div>';
    html += '<div class="cloud-hint">下面是已经上传过的备份包（新的在最前）。'
      + '点「恢复」会下载到本机并覆盖当前数据；点「删除」会删掉云端那份。</div>';
    html += '<div id="cbFiles" class="cloud-files">';
    const files = State.cloudFiles || [];
    if (files.length) {
      for (const f of files) {
        html += '<div class="cloud-f">';
        html += '<div class="cloud-f-n">' + esc(f.name);
        if (f.version) html += '<span class="cloud-f-v">' + esc(f.version) + '</span>';
        html += '</div>';
        html += '<div class="cloud-f-m">' + human(f.size);
        if (f.modified) html += ' · ' + esc(fmtTime(f.modified));
        html += '</div>';
        html += '<button class="btn sm" data-cb-restore="' + esc(f.name) + '">恢复</button>';
        html += '<button class="btn sm" data-cb-del="' + esc(f.name) + '">删除</button>';
        html += '</div>';
      }
    } else {
      html += '<div class="cloud-empty">还没有云端备份。点上面的「立即备份到云端」开始。</div>';
    }
    html += '</div></div>';

    return html;
  };

  /* ---------- 配置表单 ---------- */
  CB.renderForm = function (b) {
    const cfg = State.cloudConfig || {};
    let html = '<div class="cloud-form">';
    const F = (label, key, ph, type) => {
      html += '<div class="cloud-fld"><label>' + esc(label) + '</label>';
      html += '<input class="inp" type="' + (type || 'text') + '" ';
      html += 'placeholder="' + esc(ph || '') + '" data-cb-field="' + esc(key) + '" ';
      html += 'value="' + esc(cfg[key] || '') + '" /></div>';
    };
    if (b.id === 'alist') {
      html += '<div class="cloud-tip">AList 一次挂载所有网盘。'
        + '<b>填用户名密码</b>最省事（会自动换 token，token 过期了也不用管）；'
        + '如果 AList 开着二次验证，就打开管理页复制 Token 填下面。</div>';
      html += '<div class="cloud-acts" style="margin:0 0 10px">';
      html += '<button class="btn sm" data-cb-open-alist>打开 AList 管理页</button>';
      html += '</div>';
      F('AList 地址', 'url', 'http://127.0.0.1:5244');
      F('用户名', 'username', 'admin');
      html += '<div class="cloud-fld"><label>密码'
        + (cfg.has_password ? '（已保存，留空则不改）' : '') + '</label>';
      html += '<input class="inp" type="password" placeholder="admin 密码" '
        + 'data-cb-field="password" value="" /></div>';
      html += '<div class="cloud-fld"><label>Token（可选，填了就用它）'
        + (cfg.has_token ? '（已保存，留空则不改）' : '') + '</label>';
      html += '<input class="inp" type="password" placeholder="alist_xxx" '
        + 'data-cb-field="token" value="" /></div>';
    } else if (b.id === 'webdav') {
      F('WebDAV 地址', 'url', 'https://dav.jianguoyun.com/dav/');
      F('用户名', 'username', '你的账号');
      html += '<div class="cloud-fld"><label>密码 / 应用密码'
        + (cfg.has_password ? '（已保存，留空则不改）' : '') + '</label>';
      html += '<input class="inp" type="password" data-cb-field="password" value="" /></div>';
    } else if (b.id === 'local') {
      F('本地目录', 'path', '/Volumes/NAS 或 /Users/你/NAS');
    } else if (b.id === 's3') {
      F('Endpoint', 'endpoint', 'https://s3.example.com');
      F('Bucket', 'bucket', 'my-bucket');
      F('Access Key', 'access_key', '');
      html += '<div class="cloud-fld"><label>Secret Key'
        + (cfg.has_secret ? '（已保存，留空则不改）' : '') + '</label>';
      html += '<input class="inp" type="password" data-cb-field="secret_key" value="" /></div>';
    }
    html += '<button class="btn primary" data-cb-save>保存配置</button>';
    html += '</div>';
    return html;
  };

  /* ---------- 数据 ---------- */
  CB.load = async function (backend) {
    try {
      const d = await api('/api/cloud/backends');
      State.cloudBackends = (d && d.backends) || [];
      if (!State.cloudBackend && State.cloudBackends.length) {
        State.cloudBackend = State.cloudBackends[0].id;
      }
      if (backend) State.cloudBackend = backend;
      if (State.cloudBackend) {
        /* ★ 配置回显（★ ★ ★ 原来从没调过这个接口，★ ★ ★ 表单永远是空的）★★ ★ ★ */
        try {
          const c = await api('/api/cloud/config?backend='
            + encodeURIComponent(State.cloudBackend));
          State.cloudConfig = (c && c.config) || {};
        } catch (e) {
          State.cloudConfig = {};
        }
        const f = await api('/api/cloud/list', {
          method: 'POST',
          body: JSON.stringify({ backend: State.cloudBackend }),
        });
        State.cloudFiles = (f && f.items) || [];
      }
    } catch (e) {
      State.cloudFiles = [];
    }
  };

  /* ---------- 事件 ---------- */
  CB.bind = function (root) {
    root.querySelectorAll('[data-cb-pick]').forEach((el) => {
      el.onclick = async () => {
        State.cloudBackend = el.getAttribute('data-cb-pick');
        await CB.load(State.cloudBackend);
        render();
      };
    });

    const save = root.querySelector('[data-cb-save]');
    if (save) {
      save.onclick = async () => {
        const params = {};
        root.querySelectorAll('[data-cb-field]').forEach((el) => {
          const v = el.value.trim();
          /* ★ ★ ★ 空值**不提交**（★ ★ ★ 否则会把已保存的密码擦掉）★★ ★ ★ */
          if (v) params[el.getAttribute('data-cb-field')] = v;
        });
        const r = await api('/api/cloud/configure', {
          method: 'POST',
          body: JSON.stringify({ backend: State.cloudBackend, params }),
        });
        CB.msg(r && r.ok ? '已保存' : (r && r.detail) || '保存失败', r && r.ok);
        await CB.load();
        render();
      };
    }

    const up = root.querySelector('[data-cb-upload]');
    if (up) {
      up.onclick = async () => {
        up.disabled = true;
        up.textContent = '备份并上传中…（可能要几分钟）';
        CB.msg('正在打包并上传，请稍候…', null);
        try {
          const r = await api('/api/cloud/backup-and-upload', {
            method: 'POST',
            body: JSON.stringify({ backend: State.cloudBackend }),
          });
          const ok = !!(r && r.ok);
          const b = (r && r.backup) || {};
          CB.msg(ok
            ? ('已备份并上传：' + (r.remote || '') + '（' + human(b.bytes) + '）')
            : ((r && (r.error || (r.upload && r.upload.error))) || '上传失败'), ok);
          await CB.load();
          render();
        } catch (e) {
          CB.msg('上传失败：' + (e && e.message ? e.message : String(e)), false);
          up.disabled = false;
          up.textContent = '立即备份到云端';
          return;
        }
        up.disabled = false;
        up.textContent = '立即备份到云端';
      };
    }

    const oa = root.querySelector('[data-cb-open-alist]');
    if (oa) {
      oa.onclick = () => {
        const base = (State.cloudConfig && State.cloudConfig.url)
          || 'http://127.0.0.1:5244';
        window.open(base + '/@manage', '_blank');
      };
    }

    const rf = root.querySelector('[data-cb-refresh]');
    if (rf) rf.onclick = async () => { await CB.load(); render(); };

    const ts = root.querySelector('[data-cb-test]');
    if (ts) {
      ts.onclick = async () => {
        ts.disabled = true;
        try {
          const r = await api('/api/cloud/probe', {
            method: 'POST',
            body: JSON.stringify({ backend: State.cloudBackend }),
          });
          CB.msg(r && r.ok
            ? ('连接正常，' + ((r.items || []).length) + ' 个文件')
            : ('连不上：' + ((r && r.error) || '未知错误')), !!(r && r.ok));
        } finally {
          ts.disabled = false;
        }
      };
    }

    /* ★ ★ ★ 从云端恢复：★ ★ ★ 下载 + 真的导入数据库 ★ ★ ★ */
    root.querySelectorAll('[data-cb-restore]').forEach((el) => {
      el.onclick = async () => {
        const name = el.getAttribute('data-cb-restore');
        if (!window.confirm('确定用云端备份「' + name + '」恢复吗？\n\n'
          + '这会覆盖本机当前的数据。')) return;
        el.disabled = true;
        const old = el.textContent;
        el.textContent = '恢复中…';
        CB.msg('正在下载并恢复，请稍候…', null);
        try {
          const r = await api('/api/cloud/restore', {
            method: 'POST',
            body: JSON.stringify({
              backend: State.cloudBackend,
              remote_name: name,
              keep_config: true,
            }),
          });
          const ok = !!(r && r.ok);
          CB.msg(ok
            ? ('已从云端恢复：' + ((r.restore && r.restore.restored_files) || 0)
               + ' 个附件，数据库 ' + human((r.restore && r.restore.db_bytes) || 0)
               + '　★ 请重启工作台让新数据完全生效 ★')
            : ((r && (r.detail || r.error)) || '恢复失败'), ok);
        } catch (e) {
          CB.msg('恢复失败：' + (e && e.message ? e.message : String(e)), false);
        }
        el.disabled = false;
        el.textContent = old;
      };
    });

    /* ★ ★ ★ 删除云端备份 ★ ★ ★ */
    root.querySelectorAll('[data-cb-del]').forEach((el) => {
      el.onclick = async () => {
        const name = el.getAttribute('data-cb-del');
        if (!window.confirm('确定删掉云端备份「' + name + '」吗？')) return;
        el.disabled = true;
        try {
          const r = await api('/api/cloud/delete', {
            method: 'POST',
            body: JSON.stringify({ backend: State.cloudBackend, remote_name: name }),
          });
          CB.msg(r && r.ok ? ('已删除：' + name)
            : ((r && (r.error || r.detail)) || '删除失败'), !!(r && r.ok));
          await CB.load();
          render();
        } catch (e) {
          CB.msg('删除失败：' + (e && e.message ? e.message : String(e)), false);
          el.disabled = false;
        }
      };
    });
  };

  CB.msg = function (text, ok) {
    const el = document.getElementById('cbMsg');
    if (!el) return;
    el.textContent = text || '';
    el.className = 'cloud-msg' + (ok === false ? ' bad' : (ok ? ' good' : ''));
  };
})();
