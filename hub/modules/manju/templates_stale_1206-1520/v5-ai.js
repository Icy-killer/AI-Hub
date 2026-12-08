/* ============================================================
   AI-Hub · 视觉系统 v5 · **流式 AI 对话组件**
   —— 所有模块共用一套流式体验（逐字渲染 / 思考中 / 停止 / 断线重试）

   用法：
     V5AI.stream(el, {
       url: '/api/chat/stream',
       payload: { message: '你好' },
       onChunk: (text, all) => { ... },   // 每段增量
       onDone:  (info) => { ... },        // 结束（info = {latency_ms}）
       onError: (msg) => { ... },         // 出错（msg 是人话）
       onStart: () => { ... },            // 开始
     });

   ★ 为什么用 fetch + ReadableStream 而不是 EventSource：
     EventSource 只支持 GET，且不能自定义请求头。我们要 POST JSON、
     还要带用户档案上下文，所以用 fetch 读 SSE 行。

   ★ 断线重连：
     失败时如果还没收到过内容，自动重试（指数退避，最多 2 次）。
     已经吐过内容就不重试 —— 拼接两段残缺的话比直接报错更糟。
   ============================================================ */
(function (global) {
  'use strict';

  const V5AI = {
    /** 全局默认：重试次数 */
    maxRetries: 2,
    /** 重试退避基数（毫秒） */
    retryDelay: 800,

    /**
     * 发起一次流式对话。
     * @param {HTMLElement} el      承载输出的容器
     * @param {Object} opts
     *   url      —— 流式接口地址
     *   payload  —— POST 的 JSON body
     *   headers  —— 额外请求头
     *   onChunk(text, all)   每收到一段增量
     *   onDone(info)         正常结束
     *   onError(message)     出错
     *   onStart()             开始
     *   onRetry(attempt, err) 重试前
     *   onEvent(evt)          **其它类型的事件**（如彩票的 result 事件）
     *   signal                外部 AbortSignal（停止按钮）
     * @returns {{abort: Function, done: Promise}}
     */
    async stream(el, opts) {
      const o = Object.assign({
        url: '/api/chat/stream',
        payload: {},
        headers: {},
        onChunk: null,
        onDone: null,
        onError: null,
        onStart: null,
        onRetry: null,
        onEvent: null,
        onMemory: null,     /* ★ 长期记忆沉淀事件（{"type":"memory",...}） */
        signal: null,
      }, opts || {});

      const ctrl = new AbortController();
      // 外部 signal 也要能停
      if (o.signal) {
        if (o.signal.aborted) ctrl.abort();
        else o.signal.addEventListener('abort', () => ctrl.abort(), { once: true });
      }

      let attempt = 0;
      let got = '';          // 已经收到的全部文字
      let started = false;

      const run = async () => {
        // ---- 第一次（或重试）开始 ----
        if (!started) {
          started = true;
          if (o.onStart) { try { o.onStart(); } catch (e) { console.warn(e); } }
        }

        const res = await fetch(o.url, {
          method: 'POST',
          headers: Object.assign({ 'Content-Type': 'application/json' }, o.headers || {}),
          body: JSON.stringify(o.payload || {}),
          signal: ctrl.signal,
        });

        if (!res.ok) {
          // HTTP 层错误 → 尽量读出后端给的 detail
          let msg = `HTTP ${res.status}`;
          try {
            const j = await res.json();
            if (j && j.detail) msg = String(j.detail);
          } catch (e) { /* 不是 JSON就算了 */ }
          throw new Error(msg);
        }
        if (!res.body) throw new Error('浏览器不支持流式响应');

        // ---- 逐行读 SSE ----
        const reader = res.body.getReader();
        const decoder = new TextDecoder('utf-8');
        let buf = '';

        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += decoder.decode(value, { stream: true });

          // SSE 以空行分隔事件。这里按行处理更稳（有些实现不用空行分隔）
          let idx;
          while ((idx = buf.indexOf('\n')) >= 0) {
            const line = buf.slice(0, idx).replace(/\r$/, '');
            buf = buf.slice(idx + 1);
            if (!line) continue;
            if (!line.startsWith('data:')) continue;

            const raw = line.slice(5).trim();
            if (!raw) continue;
            if (raw === '[DONE]') {
              if (o.onDone) { try { o.onDone({}); } catch (e) { console.warn(e); } }
              return;
            }

            let evt;
            try { evt = JSON.parse(raw); }
            catch (e) { continue; }        // 半行/坏 JSON → 跳过

            if (evt.type === 'delta' && evt.text) {
              got += evt.text;
              if (o.onChunk) { try { o.onChunk(evt.text, got); } catch (e) { console.warn(e); } }
            } else if (evt.type === 'done') {
              if (o.onDone) { try { o.onDone(evt); } catch (e) { console.warn(e); } }
              return;
            } else if (evt.type === 'error') {
              throw new Error(evt.message || 'AI 调用失败');
            } else if (evt.type === 'memory') {
              // ★ 2026-12-07 长期记忆沉淀 —— 服务端在流结束前发的事件
              //   ★ 告诉用户「系统在学了」（★ 不打扰，只弹一次提示）
              if (o.onMemory) {
                try { o.onMemory(evt); } catch (e) { console.warn(e); }
              }
              if (o.onEvent) {
                try { o.onEvent(evt); } catch (e) { console.warn(e); }
              }
            } else if (o.onEvent) {
              // ★ 其它类型的事件（如彩票的 {"type":"result", ...}）
              try { o.onEvent(evt); } catch (e) { console.warn(e); }
            }
          }
        }

        // 流正常结束但没收到 done 事件 → 视作完成
        if (o.onDone) { try { o.onDone({}); } catch (e) { console.warn(e); } }
      };

      const done = (async () => {
        while (true) {
          try {
            await run();
            return;
          } catch (err) {
            if (err && err.name === 'AbortError') {
              // 用户主动停止 —— 不算错误
              if (o.onDone) { try { o.onDone({ aborted: true }); } catch (e) { console.warn(e); } }
              return;
            }
            // 已经吐过内容 → 不重试（拼接残缺回复比报错更糟）
            if (got || attempt >= this.maxRetries) {
              if (o.onError) {
                try { o.onError(String(err && err.message || err)); } catch (e) { console.warn(e); }
              }
              return;
            }
            attempt += 1;
            if (o.onRetry) {
              try { o.onRetry(attempt, err); } catch (e) { console.warn(e); }
            }
            await new Promise(r => setTimeout(r, this.retryDelay * attempt));
          }
        }
      })();

      return { abort: () => ctrl.abort(), done };
    },

    /**
     * 把流式文本渲染进容器（逐字）。
     * @param {HTMLElement} box      文本容器
     * @param {string} text         增量文字
     * @param {Object} opts
     *   markdown(text) → html      可选：自定义渲染（默认纯文本）
     *   cursor                  是否显示闪烁光标
     * @returns {string} 渲染后的完整 html
     */
    render(box, text, opts) {
      const o = Object.assign({ markdown: null, cursor: true }, opts || {});
      if (!box) return '';
      const html = o.markdown ? o.markdown(text) : escapeHtml(text);
      box.innerHTML = html + (o.cursor ? '<span class="v5ai-cursor">▍</span>' : '');
      // 保持滚动在底部
      const scroller = box.closest('.chat-wrap, .v5ai-scroll') || box.parentElement;
      if (scroller) scroller.scrollTop = scroller.scrollHeight;
      return html;
    },

    /**
     * 造一个「思考中」的气泡。
     * @returns {HTMLElement}
     */
    thinking(label) {
      const d = document.createElement('div');
      d.className = 'v5ai-thinking';
      d.innerHTML = `<span class="v5ai-dot"></span><span class="v5ai-dot"></span>`
        + `<span class="v5ai-dot"></span><span class="v5ai-think-text">`
        + `${escapeHtml(label || '思考中…')}</span>`;
      return d;
    },

    /**
     * 造一个「停止」按钮（点了就 abort）。
     * @param {Function} onAbort
     * @returns {HTMLElement}
     */
    stopButton(onAbort) {
      const b = document.createElement('button');
      b.className = 'btn sm v5ai-stop';
      b.type = 'button';
      b.textContent = '■ 停止';
      b.addEventListener('click', () => {
        b.disabled = true;
        b.textContent = '已停止';
        if (onAbort) onAbort();
      });
      return b;
    },
  };

  function escapeHtml(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  global.V5AI = V5AI;
})(window);
