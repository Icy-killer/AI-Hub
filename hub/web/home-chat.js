/* ============================================================
   ★ 首页顶部 AI 对话框（★ ★ 2026-12-09）★★ ★
   —— 用户诉求：「首页就是各个服务，★ ★ ★ 最上面留一个 AI 交流的对话框，
   ★ ★ ★ 可以选择模型和思考深度，★ ★ ★ 我正常沟通就行」★★★ ★ ★
   ============================================================ */

/* 思考深度 → temperature 映射（★ ★ ★ 深度越高越啰嗦）★ ★ ★ */
const THINK_DEPTHS = [
  ['fast', '快速', 0.3],
  ['normal', '标准', 0.7],
  ['deep', '深入', 0.95],
];

/** 首页顶部的 AI 对话框 */
function renderHomeChat() {
  const provs = (State.aiConfig?.providers || []).filter(p => p.has_key || p.enabled !== false);
  const opts = (provs.length ? provs : (State.aiConfig?.providers || []))
    .map(p => `<option value="${esc(p.id)}">${esc(p.label || p.id)}</option>`).join('');
  const depths = THINK_DEPTHS.map(([id, label]) =>
    `<option value="${id}">${label}</option>`).join('');

  return `<div class="home-chat card">
    <div class="home-chat-head">
      <span class="home-chat-title">${iconSvg('spark', 16)} AI 助手</span>
      <span class="home-chat-sub">直接说话就行，★ ★ ★ 也能问工作台里的数据</span>
      <span class="home-chat-tools">
        <select class="select sm" id="hcProvider" title="使用引擎">${opts}</select>
        <select class="select sm" id="hcDepth" title="思考深度">${depths}</select>
      </span>
    </div>
    <div class="home-chat-body" id="hcBody">
      <div class="home-chat-log" id="hcLog"></div>
      <div class="home-chat-input">
        <textarea class="textarea" id="hcInput" rows="2"
          placeholder="说点什么…（Enter 发送，Shift+Enter 换行）"></textarea>
        <button class="btn primary" id="hcSend">发送</button>
      </div>
    </div>
  </div>`;
}

/* ---- 首页 AI 对话框的交互绑定 ---- */
function bindHomeChat(root) {
  const box = root.querySelector('.home-chat');
  if (!box) return;
  const input = box.querySelector('#hcInput');
  const btn = box.querySelector('#hcSend');
  const log = box.querySelector('#hcLog');
  if (!input || !btn || !log) return;
  if (box.dataset.bound) return;
  box.dataset.bound = '1';

  let ctrl = null;

  function push(role, text) {
    const row = document.createElement('div');
    row.className = 'hc-msg hc-' + role;
    row.textContent = text;
    log.appendChild(row);
    log.scrollTop = log.scrollHeight;
    return row;
  }

  async function send() {
    const q = input.value.trim();
    if (!q) return;
    input.value = '';
    push('me', q);
    const bot = push('ai', '');
    btn.disabled = true;
    btn.textContent = '思考中…';

    const prov = box.querySelector('#hcProvider')?.value || '';
    const depth = box.querySelector('#hcDepth')?.value || 'normal';
    const temp = (THINK_DEPTHS.find(d => d[0] === depth) || THINK_DEPTHS[1])[2];

    try {
      ctrl = new AbortController();
      const res = await fetch('/api/chat/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          message: q,
          provider_id: prov || undefined,
          temperature: temp,
          with_profile: true,
          with_longterm: true,
          session_id: 'home',
        }),
        signal: ctrl.signal,
      });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const reader = res.body.getReader();
      const dec = new TextDecoder('utf-8');
      let buf = '';
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let idx;
        while ((idx = buf.indexOf('\n')) >= 0) {
          const line = buf.slice(0, idx).replace(/\r$/, '');
          buf = buf.slice(idx + 1);
          if (!line.startsWith('data:')) continue;
          const raw = line.slice(5).trim();
          if (!raw || raw === '[DONE]') continue;
          let ev;
          try { ev = JSON.parse(raw); } catch (e) { continue; }
          if (ev.type === 'delta' && ev.text) {
            bot.textContent += ev.text;
            log.scrollTop = log.scrollHeight;
          } else if (ev.type === 'error') {
            bot.textContent = '（出错了：' + (ev.message || '') + '）';
          }
        }
      }
      if (!bot.textContent) bot.textContent = '（没有回复）';
    } catch (e) {
      if (e && e.name === 'AbortError') {
        bot.textContent += '（已停止）';
      } else {
        bot.textContent = '（出错了：' + String(e && e.message || e) + '）';
      }
    } finally {
      btn.disabled = false;
      btn.textContent = '发送';
    }
  }

  btn.addEventListener('click', send);
  input.addEventListener('keydown', function (e) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      send();
    }
  });
}