/* 云备份面板（2026-12-10）—— 挂在设置页 → 云备份 tab */
(function () {
  const CB = window.CB = window.CB || {};

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  function human(n) {
    n = Number(n) || 0;
    const u = ['B', 'KB', 'MB', 'GB'];
    let i = 0;
    while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
    return n.toFixed(1) + u[i];
  }

  /* ---------- 渲染 ---------- */
  CB.render = function () {
    const backends = State.cloudBackends || [];
    const cur = State.cloudBackend || '';
    let html = '<div class="cloud-wrap">';

    html += '<div class="cloud-sec"><div class="cloud-sec-h">存储通道</div>';
    html += '<div class="cloud-hint">备份会上传到下面选的空间。';
    html += 'AList 可以一次把百度/阿里/夸克等网盘都挂上；WebDAV 适合坚果云或 NAS；';
    html += '本地目录适合已经在挂载的 NAS 或外置盘。</div>';

    if (!backends.length) {
      html += '<div class="cloud-empty">还没有配置存储通道。先在下面选一种。</div>';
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

    html += '<div class="cloud-sec"><div class="cloud-sec-h">云端备份</div>';
    html += '<div class="cloud-hint">下面是已经上传过的备份包。点「恢复」会下载到本地，再走备份还原流程导入。</div>';
    html += '<div id="cbFiles" class="cloud-files">';
    if (State.cloudFiles && State.cloudFiles.length) {
      for (const f of State.cloudFiles) {
        html += '<div class="cloud-f">';
        html += '<div class="cloud-f-n">' + esc(f.name) + '</div>';
        html += '<div class="cloud-f-m">' + human(f.size);
        if (f.modified) html += ' · ' + esc(String(f.modified));
        html += '</div>';
        html += '<button class="btn sm" data-cb-restore="' + esc(f.name) + '">恢复</button>';
        html += '</div>';
      }
    } else {
      html += '<div class="cloud-empty">还没有云端备份。点下面的「上传当前备份」开始。</div>';
    }
    html += '</div>';

    html += '<div class="cloud-acts">';
    html += '<button class="btn primary" data-cb-upload>上传当前备份</button>';
    html += '<button class="btn" data-cb-refresh>刷新列表</button>';
    html += '<button class="btn" data-cb-test>测试连接</button>';
    html += '</div>';
    html += '<div id="cbMsg" class="cloud-msg"></div>';
    html += '</div>';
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
        + '<b>填用户名密码</b>最省事；'
        + '如果 AList 开着二次验证，'
        + '就打开管理页复制 Token 填下面。</div>';
      html += '<div class="cloud-acts" style="margin:0 0 10px">';
      html += '<button class="btn sm" data-cb-open-alist>打开 AList 管理页</button>';
      html += '</div>';
      F('AList 地址', 'url', 'http://127.0.0.1:5244');
      F('用户名', 'username', 'admin');
      F('密码', 'password', '', 'password');
      F('Token（可选，填了就用它）', 'token', 'alist_xxx', 'password');
    } else if (b.id === 'webdav') {
      F('WebDAV 地址', 'url', 'https://dav.jianguoyun.com/dav/');
      F('用户名', 'username', '你的账号');
      F('密码 / 应用密码', 'password', '', 'password');
    } else if (b.id === 'local') {
      F('本地目录', 'path', '/Volumes/NAS 或 /Users/你/NAS');
    } else if (b.id === 's3') {
      F('Endpoint', 'endpoint', 'https://s3.example.com');
      F('Bucket', 'bucket', 'my-bucket');
      F('Access Key', 'access_key', '');
      F('Secret Key', 'secret_key', '', 'password');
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
          params[el.getAttribute('data-cb-field')] = el.value.trim();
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
        up.textContent = '上传中…';
        try {
          const r = await api('/api/cloud/backup-and-upload', {
            method: 'POST',
            body: JSON.stringify({ backend: State.cloudBackend }),
          });
          CB.msg(r && r.ok ? ('已上传：' + (r.remote || ''))
            : (r && r.error) || '上传失败', r && r.ok);
          await CB.load();
          render();
        } finally {
          up.disabled = false;
          up.textContent = '上传当前备份';
        }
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
        const r = await api('/api/cloud/probe', {
          method: 'POST',
          body: JSON.stringify({ backend: State.cloudBackend }),
        });
        CB.msg(r && r.ok
          ? ('连接正常，' + ((r.items || []).length) + ' 个文件')
          : ('连不上：' + ((r && r.error) || '未知错误')), !!(r && r.ok));
      };
    }

    root.querySelectorAll('[data-cb-restore]').forEach((el) => {
      el.onclick = async () => {
        const name = el.getAttribute('data-cb-restore');
        el.disabled = true;
        el.textContent = '下载中…';
        const r = await api('/api/cloud/download', {
          method: 'POST',
          body: JSON.stringify({
            backend: State.cloudBackend,
            remote_name: name,
            dest: '/tmp/aihub-cloud-restore.zip',
          }),
        });
        CB.msg(r && r.ok ? ('已下载到 ' + r.path)
          : (r && r.error) || '下载失败', !!(r && r.ok));
        el.disabled = false;
        el.textContent = '恢复';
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
