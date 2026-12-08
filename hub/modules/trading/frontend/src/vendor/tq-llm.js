/**
 * 🤖 LLM 引擎设置面板（v3.4）
 *
 * 虎哥需求：允许设置 LLM 引擎，包括录入新的模型。
 *
 * 面板分两块：
 *   ① 内置引擎（本地 LM Studio / 在线 MiniMax 1 / 在线 MiniMax 2）—— 只读，显示健康状态
 *   ② 自定义引擎（用户录入）—— 可增删改、探活、启停
 *
 * 自定义引擎支持三种协议：
 *   openai    —— OpenAI 兼容（DeepSeek / Kimi / 通义 / 智谱 / OpenAI…）
 *   ollama    —— 本地 Ollama
 *   anthropic —— Claude 原生
 */
(function () {
  const TQ = window.TQ = window.TQ || {};

  let _providers = [];
  let _presets = {};
  let _builtin = [];

  /** 加载自定义引擎 + 内置引擎状态 */
  async function loadLlmProviders() {
    const body = document.getElementById('docLlmBody');
    const sub = document.getElementById('docLlmSub');
    if (!body) return;
    try {
      const [pRes, presetRes] = await Promise.all([
        api('/api/v1/llm-providers'),
        api('/api/v1/llm-providers/presets'),
      ]);
      _providers = (pRes.data && pRes.data.items) || [];
      _presets = presetRes.data || {};
    } catch (e) {
      body.innerHTML = `<div class="empty sm"><div class="empty-ico"><span class="tq-ico" data-ico="bot"></span></div>加载失败</div>`;
      return;
    }

    // 内置引擎状态（走 /llm/health —— 该接口返回原始 JSON，不走 APIResponse 包装）
    try {
      const h = await api('/llm/health');
      _builtin = (h && h.models) || [];
    } catch (e) {
      _builtin = [];
    }

    if (sub) {
      sub.textContent = `内置 ${_builtin.length} 档 · 自定义 ${_providers.length} 个`;
    }
    renderLlmPanel();
  }

  function renderLlmPanel() {
    const body = document.getElementById('docLlmBody');
    if (!body) return;

    const builtinRows = _builtin.map((m) => {
      const ok = m.available;
      return `<tr>
        <td class="code"><b>${esc(m.name || '')}</b>
          <div class="sub2">${esc(m.model || '')}</div></td>
        <td><span class="bdg ${ok ? 'n' : 'g'}">${esc(m.status || (ok ? '可用' : '不可用'))}</span></td>
        <td class="sub">${esc(m.purpose || '')}</td>
      </tr>`;
    }).join('');

    const customRows = _providers.length ? _providers.map((p) => `
      <tr>
        <td class="code"><b>${esc(p.name)}</b>
          <div class="sub2">${esc(p.model)} · ${esc(p.base_url || '未填地址')}</div></td>
        <td><span class="bdg n">${esc((p.provider || '').toUpperCase())}</span></td>
        <td class="sub">${esc(p.api_key_hint || '无 Key')}</td>
        <td><span class="bdg ${p.enabled ? 'n' : 'g'}">${p.enabled ? '启用' : '停用'}</span></td>
        <td>
          <div class="row" style="gap:6px;flex-wrap:nowrap">
            <button class="btn plain sm" onclick="probeProvider(${p.id})"><span class="tq-ico" data-ico="info"></span> 探活</button>
            <button class="btn plain sm" onclick="openProviderForm(${p.id})">改</button>
            <button class="btn plain danger sm" onclick="deleteProvider(${p.id})">删</button>
          </div>
        </td>
      </tr>`).join('')
      : `<tr><td colspan="5"><div class="empty sm"><div class="empty-ico"><span class="tq-ico" data-ico="plus"></span></div>还没有自定义引擎<br>
          <span class="sub">点右上角「录入新模型」，可接 DeepSeek / Kimi / 通义 / 本地 Ollama 等任意 OpenAI 兼容服务</span></div></td></tr>`;

    body.innerHTML = `
      <div class="sec-title">① 内置引擎</div>
      <div class="scroll"><table>
        <thead><tr><th>引擎</th><th>状态</th><th>说明</th></tr></thead>
        <tbody>${builtinRows || '<tr><td colspan="3"><div class="empty sm">读取中…</div></td></tr>'}</tbody>
      </table></div>

      <div class="sec-title" style="margin-top:var(--sp-4)">② 自定义引擎（可录入新模型）</div>
      <div class="scroll"><table>
        <thead><tr><th>名称 / 模型</th><th>协议</th><th>Key</th><th>状态</th><th>操作</th></tr></thead>
        <tbody>${customRows}</tbody>
      </table></div>`;
  }

  /** 录入 / 修改引擎（表单用 prompt，够用且不打断） */
  function openProviderForm(pid) {
    const p = pid ? _providers.find(x => x.id === pid) : null;
    const name = prompt(p ? '引擎名称' : '引擎名称（如 我的DeepSeek）', p ? p.name : '');
    if (name === null) return;
    const model = prompt('模型名（如 deepseek-chat / qwen3:8b）', p ? p.model : '');
    if (model === null) return;

    const typeKeys = Object.keys(_presets || {});
    const typeHint = typeKeys.map(k => `${k}=${(_presets[k] || {}).label || k}`).join('  ');
    const provider = (prompt(`引擎协议（${typeHint}）`, p ? p.provider : 'openai') || 'openai').trim().toLowerCase();

    const ph = (_presets[provider] || {}).base_url_placeholder || 'https://api.example.com/v1';
    const baseUrl = prompt('接口地址 Base URL', p ? p.base_url : ph);
    if (baseUrl === null) return;

    let apiKey = '';
    if (p) {
      const k = prompt('API Key（留空表示不修改）', '');
      if (k === null) return;
      apiKey = k;
    } else {
      apiKey = prompt('API Key（可留空）', '') || '';
    }

    const body = {
      name: name.trim(), model: model.trim(), provider,
      base_url: (baseUrl || '').trim(), api_key: apiKey.trim(),
    };

    if (p) {
      api(`/api/v1/llm-providers/${p.id}`, { method: 'PUT', body }).then(j => {
        toast(j.message || '已保存', j.code === 0 ? 'ok' : 'err');
        if (j.code === 0) loadLlmProviders();
      });
    } else {
      api('/api/v1/llm-providers', { method: 'POST', body }).then(j => {
        toast(j.message || '已添加', j.code === 0 ? 'ok' : 'err');
        if (j.code === 0) loadLlmProviders();
      });
    }
  }

  /** 探活 */
  function probeProvider(pid) {
    toast('正在探活…');
    api(`/api/v1/llm-providers/${pid}/probe`, { method: 'POST' }).then(j => {
      const d = j.data || {};
      toast(d.message || j.message || '探活完成', d.ok ? 'ok' : 'err');
    });
  }

  /** 删除 */
  function deleteProvider(pid) {
    const p = _providers.find(x => x.id === pid);
    if (!p) return;
    if (!confirm(`删除引擎「${p.name}」？`)) return;
    api(`/api/v1/llm-providers/${pid}`, { method: 'DELETE' }).then(j => {
      toast(j.message || '已删除', j.code === 0 ? 'ok' : 'err');
      loadLlmProviders();
    });
  }

  window.loadLlmProviders = loadLlmProviders;
  window.openProviderForm = openProviderForm;
  window.probeProvider = probeProvider;
  window.deleteProvider = deleteProvider;
})();
