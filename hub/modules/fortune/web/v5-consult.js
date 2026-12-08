/* ============================================================
   玄学命理 · 八字问诊（前端）
   ------------------------------------------------------------
   ★ 为什么单独一个文件（不塞进 v5-ai.js）：
     v5-ai.js 是**共享层**（hub/web/v5-ai.js → 同步到各模块），
     改它会波及所有模块。这里只做玄学命理自己的问诊交互。

   ★ 做了什么：
     1. 复用 V5AI.stream（共享层）做 SSE 流式；共享层没加载时用内置兜底
     2. 阶段文字（stage 事件）+ 逐字打字机（delta 事件）
     3. 诊断结果**分区渲染**：结论 / 依据 / 建议 / 提醒
     4. 一键导出（Markdown / HTML / 全部记录）—— Blob + createObjectURL
     5. 多轮追问：服务端自动带上下文，这里只管把上一轮结论留在界面上
     6. 命主切换

   ★ 诚实性：页面上永远挂着免责说明（服务端渲染，这里不重复渲染，
     避免切页签后丢失）。
   ============================================================ */
(function (global) {
  'use strict';

  const FC = {
    /** 当前会话状态 */
    state: {
      pid: 0,          // 当前命主 id
      lastId: 0,      // 最近一次问诊记录 id（导出用）
      lastAnswer: '', // 最近一次正文（兜底导出用）
      running: false,
      ctrl: null,
    },
  };

  // ---------------------------------------------------------------- 工具

  function $(sel, root) {
    return (root || document).querySelector(sel);
  }
  function $$(sel, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(sel));
  }

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  /** 极简 Markdown → HTML（够用即可：标题、列表、粗体、行内码、换行） */
  function md2html(text) {
    var lines = String(text || '').split('\n');
    var out = [];
    var inList = false;
    for (var i = 0; i < lines.length; i++) {
      var raw = lines[i];
      var t = raw.trim();
      if (!t) {
        if (inList) { out.push('</ul>'); inList = false; }
        continue;
      }
      var m = t.match(/^(#{1,6})\s*(.*)$/);
      if (m) {
        if (inList) { out.push('</ul>'); inList = false; }
        var lv = Math.min(m[1].length + 2, 6);
        out.push('<h' + lv + '>' + inline(m[2]) + '</h' + lv + '>');
        continue;
      }
      if (/^[-*+]\s+/.test(t) || /^\d+[.)]\s+/.test(t)) {
        if (!inList) { out.push('<ul>'); inList = true; }
        out.push('<li>' + inline(t.replace(/^([-*+]|\d+[.)])\s+/, '')) + '</li>');
        continue;
      }
      if (inList) { out.push('</ul>'); inList = false; }
      out.push('<p>' + inline(t) + '</p>');
    }
    if (inList) out.push('</ul>');
    return out.join('');

    function inline(s) {
      return esc(s)
        .replace(/\*\*(.+?)\*\*/g, '<b>$1</b>')
        .replace(/`([^`]+)`/g, '<code>$1</code>');
    }
  }

  /** Markdown 文本 → 分区结构（与服务端 ai_helper.parse_sections 同口径） */
  function parseSections(text) {
    var raw = String(text || '');
    if (!raw.trim()) return {};
    var keys = {
      '结论': 'conclusion', '依据': 'basis', '建议': 'advice',
      '提醒': 'warning', '补充说明': 'extra',
    };
    var heads = [];
    var name = null;
    var body = [];
    raw.split('\n').forEach(function (ln) {
      var s = ln.trim();
      var m = s.match(/^#{1,6}\s*(.+)$/);
      var label = m ? m[1].trim() : null;
      if (label && keys[label]) {
        if (name !== null) heads.push({ name: name, body: body });
        name = keys[label];
        body = [];
        return;
      }
      if (name === null) return;
      body.push(ln);
    });
    if (name !== null) heads.push({ name: name, body: body });

    if (!heads.length) return { conclusion: raw.trim() };

    var out = {};
    heads.forEach(function (h) {
      var txt = h.body.join('\n').trim();
      if (h.name === 'basis' || h.name === 'advice' || h.name === 'warning') {
        var items = txt.split('\n').map(function (x) {
          return x.trim().replace(/^([-*+•]|\d+[.)])\s+/, '').trim();
        }).filter(Boolean);
        out[h.name] = items.length ? items : (txt ? [txt] : []);
      } else {
        out[h.name] = txt;
      }
    });
    if (!out.conclusion) {
      ['basis', 'advice', 'warning', 'extra'].forEach(function (k) {
        if (out[k]) {
          out.conclusion = Array.isArray(out[k]) ? out[k][0] : out[k];
        }
      });
    }
    return out;
  }

  // ---------------------------------------------------------------- 渲染

  const SECTION_META = [
    { key: 'conclusion', label: '结论', cls: 'fc-sec-conclusion' },
    { key: 'basis', label: '依据', cls: 'fc-sec-basis' },
    { key: 'advice', label: '建议', cls: 'fc-sec-advice' },
    { key: 'warning', label: '提醒', cls: 'fc-sec-warning' },
    { key: 'extra', label: '补充说明', cls: 'fc-sec-extra' },
  ];

  function renderSections(box, sections, rawText) {
    if (!box) return;
    var sec = sections && Object.keys(sections).length ? sections : parseSections(rawText);
    var html = '';
    SECTION_META.forEach(function (m) {
      var v = sec ? sec[m.key] : null;
      if (!v) return;
      var inner;
      if (Array.isArray(v)) {
        inner = '<ul>' + v.map(function (x) {
          return '<li>' + esc(x) + '</li>';
        }).join('') + '</ul>';
      } else {
        inner = '<p>' + esc(v) + '</p>';
      }
      html += '<section class="fc-sec ' + m.cls + '">'
        + '<h3 class="fc-sec-t">' + esc(m.label) + '</h3>'
        + '<div class="fc-sec-b">' + inner + '</div>'
        + '</section>';
    });
    if (!html) {
      html = '<div class="fc-empty">模型这次没有给出可解析的内容，'
        + '下面是原始正文：</div><div class="fc-raw">' + md2html(rawText) + '</div>';
    }
    box.innerHTML = html;
  }

  function setStage(el, text) {
    if (!el) return;
    if (!text) {
      el.hidden = true;
      el.textContent = '';
      return;
    }
    el.hidden = false;
    el.textContent = text;
    el.classList.remove('fc-stage-done');
    // 重新触发动画
    void el.offsetWidth;
    el.classList.add('fc-stage-on');
  }

  function clearStage(el) {
    if (!el) return;
    el.hidden = true;
    el.textContent = '';
    el.classList.remove('fc-stage-on', 'fc-stage-done');
  }

  function setBusy(root, on) {
    FC.state.running = !!on;
    var btn = $('#fc-send', root);
    if (btn) {
      btn.disabled = !!on;
      btn.textContent = on ? '推演中…' : '问诊';
    }
    $$('.fc-sample', root).forEach(function (b) { b.disabled = !!on; });
    var ta = $('#fc-question', root);
    if (ta) ta.readOnly = !!on;
  }

  // ---------------------------------------------------------------- SSE

  /** ★ 兜底的 SSE 读取器（共享层 V5AI 没加载时用） */
  function fallbackStream(url, payload, handlers, signal) {
    return fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload || {}),
      signal: signal,
    }).then(function (res) {
      if (!res.ok) throw new Error('HTTP ' + res.status);
      if (!res.body) throw new Error('浏览器不支持流式响应');
      var reader = res.body.getReader();
      var dec = new TextDecoder('utf-8');
      var buf = '';
      function pump() {
        return reader.read().then(function (r) {
          if (r.done) {
            if (handlers.onDone) handlers.onDone({});
            return;
          }
          buf += dec.decode(r.value, { stream: true });
          var idx;
          while ((idx = buf.indexOf('\n')) >= 0) {
            var line = buf.slice(0, idx).replace(/\r$/, '');
            buf = buf.slice(idx + 1);
            if (!line || line.indexOf('data:') !== 0) continue;
            var raw = line.slice(5).trim();
            if (!raw || raw === '[DONE]') continue;
            var evt;
            try { evt = JSON.parse(raw); } catch (e) { continue; }
            if (evt.type === 'delta') {
              if (handlers.onChunk) handlers.onChunk(evt.text);
            } else if (evt.type === 'stage') {
              if (handlers.onEvent) handlers.onEvent(evt);
            } else if (evt.type === 'done') {
              if (handlers.onDone) handlers.onDone(evt);
              return;
            } else if (evt.type === 'error') {
              throw new Error(evt.message || 'AI 调用失败');
            } else if (handlers.onEvent) {
              handlers.onEvent(evt);
            }
          }
          return pump();
        });
      }
      return pump();
    });
  }

  /** 统一入口：优先用共享层 V5AI.stream */
  function runStream(url, payload, handlers) {
    // ★ 自己建一个 AbortController 并挂到 state（停止按钮要用）
    var ctrl = new AbortController();
    FC.state.ctrl = ctrl;
    if (global.V5AI && typeof global.V5AI.stream === 'function') {
      return global.V5AI.stream(null, {
        url: url,
        payload: payload,
        onChunk: function (text) { if (handlers.onChunk) handlers.onChunk(text); },
        onDone: function (info) { if (handlers.onDone) handlers.onDone(info || {}); },
        onError: function (msg) { if (handlers.onError) handlers.onError(msg); },
        onEvent: function (evt) { if (handlers.onEvent) handlers.onEvent(evt); },
        signal: ctrl.signal,
      }).done;
    }
    return fallbackStream(url, payload, handlers, ctrl.signal)
      .catch(function (err) {
        if (err && err.name === 'AbortError') {
          if (handlers.onDone) handlers.onDone({ aborted: true });
          return;
        }
        if (handlers.onError) handlers.onError(String((err && err.message) || err));
      });
  }

  // ---------------------------------------------------------------- 问诊

  function ask(root) {
    if (FC.state.running) return;
    var ta = $('#fc-question', root);
    var q = ta ? String(ta.value || '').trim() : '';
    if (!q) {
      if (ta) ta.focus();
      flash(root, '请先写下你想问的事');
      return;
    }

    var stage = $('#fc-stage', root);
    var secs = $('#fc-sections', root);
    var acts = $('#fc-actions', root);
    var pid = $('#fc-question', root).getAttribute('data-fc-pid') || FC.state.pid || 0;

    // ★ ★ 2026-12-08：★ ★ 起卦方式（★ ★ 「测运」并入「问事」）★★ ★
    // ★ ★ 默认「none」= ★ ★ 不占卜，★ ★ 只按命盘与大运流年算 ★ ★
    var sysPick = root.querySelector('[data-v2-sys-picker] .v2-sys-pick.is-on');
    var system = sysPick ? (sysPick.getAttribute('data-v2-sys') || 'none') : 'none';

    setBusy(root, true);
    if (secs) secs.innerHTML = '';
    if (acts) acts.hidden = true;
    FC.state.lastId = 0;
    FC.state.lastAnswer = '';
    setStage(stage, '正在连接…');

    var full = '';

    var handlers = {
      onEvent: function (evt) {
        if (evt && evt.type === 'stage') setStage(stage, evt.text || '');
      },
      onChunk: function (text) {
        full += text;
        // 流式阶段先显示打字机原文，出结果后再分区渲染
        if (secs) {
          secs.innerHTML = '<div class="fc-stream">'
            + esc(full).replace(/\n/g, '<br>')
            + '<span class="fc-cursor">▍</span></div>';
        }
      },
      onDone: function (info) {
        setBusy(root, false);
        clearStage(stage);
        if (info && info.aborted) {
          if (secs) secs.innerHTML = '<div class="fc-empty">已停止。</div>';
          return;
        }
        FC.state.lastAnswer = full;
        var sec = (info && info.sections) || parseSections(full);
        renderSections(secs, sec, full);
        if (info && info.consult_id) {
          FC.state.lastId = info.consult_id;
          if (acts) acts.hidden = false;
        }
        if (acts) acts.hidden = false;
        // 刷新历史
        loadHistory(root);
      },
      onError: function (msg) {
        setBusy(root, false);
        clearStage(stage);
        if (secs) {
          secs.innerHTML = '<div class="fc-err" role="alert">诊断失败：'
            + esc(msg) + '</div>';
        }
      },
    };

    // ★ 统一走 runStream()：内部优先用共享层 V5AI.stream（自带断线重试），
    //   共享层没加载时退回内置兜底实现（同样的 SSE 协议）。
    runStream('/api/consult/stream',
      { question: q, profile_id: Number(pid) || 0, system: system }, handlers);
  }

  function flash(root, msg) {
    var box = $('#fc-stage', root);
    if (!box) return;
    setStage(box, msg);
    box.classList.add('fc-stage-warn');
    setTimeout(function () {
      box.classList.remove('fc-stage-warn');
      clearStage(box);
    }, 2600);
  }

  // ---------------------------------------------------------------- 导出

  function download(blob, filename) {
    var url = URL.createObjectURL(blob);
    var a = document.createElement('a');
    a.href = url;
    a.download = filename;
    a.style.display = 'none';
    document.body.appendChild(a);
    a.click();
    setTimeout(function () {
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    }, 1500);
  }

  function exportConsult(root, opts) {
    opts = opts || {};
    var fmt = opts.format || 'md';
    var cid = opts.consultId || 0;
    var all = opts.all ? 1 : 0;
    var pid = FC.state.pid || 0;

    var url = '/api/consult/export?format=' + encodeURIComponent(fmt)
      + '&consult_id=' + encodeURIComponent(String(cid))
      + '&all=' + encodeURIComponent(String(all))
      + '&profile_id=' + encodeURIComponent(String(pid));

    fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ format: fmt, consult_id: cid, all: all, profile_id: pid }) })
      .then(function (r) {
        if (!r.ok) {
          return r.json().then(function (j) {
            throw new Error(j && j.error ? j.error : ('HTTP ' + r.status));
          }).catch(function () { throw new Error('HTTP ' + r.status); });
        }
        var cd = r.headers.get('Content-Disposition') || '';
        var m = cd.match(/filename\*=UTF-8''([^;]+)/);
        var name = m ? decodeURIComponent(m[1]) : ('八字问诊.' + fmt);
        return r.blob().then(function (b) { return { blob: b, name: name }; });
      })
      .then(function (res) {
        download(res.blob, res.name);
        flash(root, '已导出：' + res.name);
      })
      .catch(function (err) {
        flash(root, '导出失败：' + ((err && err.message) || err));
      });
  }

  // ---------------------------------------------------------------- 历史

  function loadHistory(root) {
    var box = $('#fc-hist', root);
    if (!box) return;
    var pid = FC.state.pid || 0;
    fetch('/api/consult/history?pid=' + encodeURIComponent(String(pid)))
      .then(function (r) { return r.json(); })
      .then(function (j) {
        if (!j || !j.ok) return;
        var items = j.items || [];
        if (!items.length) {
          box.innerHTML = '<div class="fc-empty">还没有问诊记录。上面问第一个问题吧。</div>';
          return;
        }
        box.innerHTML = items.map(function (r) {
          var sec = r.sections || {};
          var conc = String(sec.conclusion || '').slice(0, 90);
          return '<div class="fc-hist-item" data-fc-cid="' + esc(r.id) + '">'
            + '<div class="fc-hist-q">' + esc(r.question || '') + '</div>'
            + '<div class="fc-hist-a">' + esc(conc || '（无摘要）') + '</div>'
            + '<div class="fc-hist-t">' + esc(r.created_at || '') + '</div>'
            + '<button class="fc-ghost fc-hist-export" type="button" '
            + 'data-fc-cid="' + esc(r.id) + '">导出</button>'
            + '</div>';
        }).join('');
      })
      .catch(function () { /* 静默：历史拉不到不影响主流程 */ });
  }

  // ---------------------------------------------------------------- 绑定

  function bind(root) {
    if (!root) return;
    // ★ 绑定的标记要挂在**问诊容器**上，不能挂 #root ——
    //   #root 在切页签时内容被 innerHTML 换掉，但元素本身还在，
    //   标记留在 #root 上会导致第二次进来时直接 return（监听器全丢）。
    var box = $('.fc-consult', root) || $('#fc-question', root);
    if (!box) return;
    if (box.__fcBound) return;
    box.__fcBound = true;

    var ta = $('#fc-question', root);
    if (ta) {
      FC.state.pid = Number(ta.getAttribute('data-fc-pid')) || 0;
    }

    // 示例问题 → 填入输入框
    $$('.fc-sample', root).forEach(function (b) {
      b.addEventListener('click', function () {
        var box = $('#fc-question', root);
        if (!box) return;
        box.value = b.getAttribute('data-fc-sample') || '';
        box.focus();
      });
    });

    // 问诊
    var send = $('#fc-send', root);
    if (send) send.addEventListener('click', function () { ask(root); });

    // ★ ★ 2026-12-08：★ ★ 起卦方式选择（★ ★ 单选，★ ★ 「不占卜」是默认）★★ ★
    var picker = root.querySelector('[data-v2-sys-picker]');
    if (picker) {
      picker.addEventListener('click', function (ev) {
        var btn = ev.target.closest ? ev.target.closest('.v2-sys-pick') : null;
        if (!btn || !picker.contains(btn)) return;
        var all = picker.querySelectorAll('.v2-sys-pick');
        for (var i = 0; i < all.length; i++) {
          var on = (all[i] === btn);
          all[i].classList.toggle('is-on', on);
          all[i].setAttribute('aria-pressed', on ? 'true' : 'false');
        }
      });
    }

    // Enter（Shift+Enter 换行）
    if (ta) {
      ta.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' && !e.shiftKey) {
          e.preventDefault();
          ask(root);
        }
      });
    }

    // 导出
    var exMd = $('#fc-export-md', root);
    if (exMd) exMd.addEventListener('click', function () {
      exportConsult(root, { format: 'md', consultId: FC.state.lastId });
    });
    var exHtml = $('#fc-export-html', root);
    if (exHtml) exHtml.addEventListener('click', function () {
      exportConsult(root, { format: 'html', consultId: FC.state.lastId });
    });
    var exAll = $('#fc-export-all', root);
    if (exAll) exAll.addEventListener('click', function () {
      exportConsult(root, { format: 'md', all: true });
    });

    // 历史里的「导出」按钮（事件委托）
    var hist = $('#fc-hist', root);
    if (hist) {
      hist.addEventListener('click', function (e) {
        var b = e.target.closest ? e.target.closest('.fc-hist-export') : null;
        if (!b) return;
        e.preventDefault();
        exportConsult(root, { format: 'md', consultId: b.getAttribute('data-fc-cid') });
      });
    }

    // 命主切换
    $$('.fc-chips .chip', root).forEach(function (chip) {
      chip.addEventListener('click', function () {
        var pid = chip.getAttribute('data-fc-pid');
        if (!pid) return;
        FC.state.pid = Number(pid) || 0;
        location.href = '/consult?pid=' + encodeURIComponent(pid);
      });
    });
  }

  // 视图切换后（innerHTML 注入）要重新绑定
  // ★ 注意：render.py 里是 `root.dispatchEvent(new CustomEvent('fortune:view-loaded', ...))`
  //   —— 事件**派发在 #root 元素上**，而 CustomEvent 默认 **不冒泡**，
  //   所以 `document.addEventListener(...)` 收不到。
  //   → 用捕获阶段（capture: true）监听 document，任何位置的派发都能收到。
  document.addEventListener('fortune:view-loaded', function (e) {
    var view = (e.detail && e.detail.view) || '';
    if (view !== 'consult') return;
      // ★ ★ ★ 2026-12-08：★ ★ V2 容器是 #v2Content，★ ★ ★
      // ★ ★ ★ 原来只找 #root（★ ★ V1 骨架）★★ ★ ★ ⇒ ★ V2 里 root 是 null ★ ★ ★
      // ★ ★ ★ ⇒ ★ 点「发送」没绑定，★ ★ ★ 一直显示「等待 10~60 秒」★★ ★ ★
      var root = $('#v2Content') || $('#root');
      if (!root) return;
    bind(root);
    loadHistory(root);
  }, true);

  // 首屏就是问诊页
  if (document.readyState !== 'loading') {
    var r0 = $('#v2Content') || $('#root');
    if (r0 && $('#fc-question', r0)) { bind(r0); loadHistory(r0); }
  } else {
    document.addEventListener('DOMContentLoaded', function () {
      var r0 = $('#root');
      if (r0 && $('#fc-question', r0)) { bind(r0); loadHistory(r0); }
    });
  }

  global.FC = FC;
})(window);
