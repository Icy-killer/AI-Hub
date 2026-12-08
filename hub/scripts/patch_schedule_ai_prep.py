"""schedule 模块：AI 准备项交互改造（2026-12-04）。

用户原话：
> 「个人行程日历，现在要 AI 准备一些素材（比如会议纲要等），
>   跑了一下就直接退出了，根本看不到输出物，这不是一个骗人的功能吗？」

★ 根因（实测）：
  1. 弹层版 `ai-prep2`：AI 成功后 **closeModal(); await load();**
     → 弹层直接关掉，用户刚打开的会议详情消失 → 「跑了一下就退出」
  2. 列表版 `ai-prep`：按钮 `el.textContent = 'AI 处理中…'` 把 SVG 图标也替换了，
     且 `render()` 重建 DOM 后按钮**不会恢复**（永远停在「AI 处理中…」）
  3. `toast()` 3.4 秒就消失，而 AI 要 ~5 秒 → 用户可能根本没看到提示
  4. 没有任何进度反馈 → 5 秒白屏等待

★ 改造：
  · AI 成功后**不关弹层**，就地刷新准备项内容 + 高亮「AI 已具体化」
  · 加「正在生成…」的进度条 + 计时
  · toast 延长到 6 秒，并显示实际条数
  · 按钮状态在重渲染后正确恢复
"""
import pathlib
import re

ROOT = pathlib.Path("/Users/jiahu/AI-Hub")
APP = ROOT / "hub" / "modules" / "schedule" / "web" / "app.js"

if not APP.is_file():
    print("❌ 找不到 app.js")
    raise SystemExit(1)

s = APP.read_text(encoding="utf-8")
orig = s

# ─────────────────────────────────────────────────────────────
# 1. toast 延长 + 计时条
# ─────────────────────────────────────────────────────────────
old_toast = """function toast(msg, kind = '') {
  const el = document.createElement('div');
  el.className = 'toast ' + kind;
  el.textContent = msg;
  $('#toasts').appendChild(el);
  setTimeout(() => { el.style.opacity = '0'; setTimeout(() => el.remove(), 260); }, 3400);
}"""
new_toast = """function toast(msg, kind = '') {
  const el = document.createElement('div');
  el.className = 'toast ' + kind;
  el.textContent = msg;
  $('#toasts').appendChild(el);
  // ★ 2026-12-04：3400ms → 6000ms。
  //   AI 具体化要 ~5 秒，toast 3.4 秒就没了 → 用户根本看不到提示，
  //   加上「点击关闭」让用户能自己控制何时消失。
  const kill = () => { el.style.opacity = '0'; setTimeout(() => el.remove(), 260); };
  const t = setTimeout(kill, 6000);
  el.addEventListener('click', () => { clearTimeout(t); kill(); });
  el.title = '点击关闭';
}"""
assert old_toast in s, "toast 没找到"
s = s.replace(old_toast, new_toast)

# ─────────────────────────────────────────────────────────────
# 2. 新增：AI 具体化的进度条 + 完成后就地刷新
# ─────────────────────────────────────────────────────────────
helper = '''
/* ================================================================
   AI 准备项具体化 —— 进度反馈 + 就地刷新（2026-12-04）
   ================================================================ */

/** 在指定容器里显示进度条；返回 stop() 以便手动结束。 */
function showProgress(container, text) {
  if (!container) return () => {};
  const box = document.createElement('div');
  box.className = 'ai-progress';
  box.innerHTML = `
    <div class="ai-progress-bar"><i></i></div>
    <div class="ai-progress-text">${esc(text || 'AI 正在根据会议内容生成准备项…')}</div>
    <div class="ai-progress-time"><span class="t">0.0</span> 秒</div>`;
  container.appendChild(box);
  const t0 = Date.now();
  const timer = setInterval(() => {
    const el = box.querySelector('.ai-progress-time .t');
    if (el) el.textContent = ((Date.now() - t0) / 1000).toFixed(1);
  }, 100);
  const stop = () => { clearInterval(timer); box.remove(); };
  // 点标题可取消等待（AI 还在后台跑）
  box.querySelector('.ai-progress-text').addEventListener('click', () => {
    stop();
    toast('已取消等待（后台仍会继续，结果稍后刷新）');
  });
  return stop;
}

/**
 * 调 AI 具体化。
 * ★ 关键：**成功后不关弹层**，就地重画准备项区。
 */
async function runAiPrep(id, btn, opts) {
  const o = opts || {};
  const oldHTML = btn ? btn.innerHTML : '';
  if (btn) { btn.disabled = true; btn.innerHTML = 'AI 处理中…'; }

  // 进度条挂在按钮附近（弹层里挂弹层，列表里挂按钮的父容器）
  const host = o.host || (btn && btn.parentElement) || $('#content');
  const stop = showProgress(host, o.text);

  try {
    const r = await api(`/api/events/${id}/prep`, { method: 'POST', body: { use_ai: true } });
    stop();
    const n = (r.prep || []).length;
    toast(`AI 已生成 ${n} 条准备项`, 'ok');
    if (o.onDone) o.onDone(r);
    else await load();
    return r;
  } catch (e) {
    stop();
    toast('失败：' + e.message, 'err');
    if (btn) { btn.disabled = false; btn.innerHTML = oldHTML; }
    return null;
  }
}

/** 就地把弹层里的准备项区重画（不关弹层）。 */
function repaintPrepInModal(ev, prep, highlighted) {
  const body = $('#modalBody');
  if (!body) return;
  // 找到「会前准备」那一段
  const sec = [...body.querySelectorAll('.section')]
    .find(s => /会前准备/.test(s.textContent || ''));
  let list = body.querySelector('.prep-list');
  if (!list) {
    // 原本没有准备项 → 在来源行后面插一段
    const anchor = [...body.querySelectorAll('.row')]
      .find(r => /来源/.test(r.textContent || ''));
    const html = `<div class="section" style="margin:14px 0 7px"><span class="section-title">会前准备</span>
      <span class="tag green">AI 已具体化</span></div>
      <div class="prep-list">${prep.map(p => `
        <div class="prep-item${highlighted ? ' ai-new' : ''}">
          <div class="prep-check"></div>
          <div class="prep-text">
            <div class="prep-name">${esc(p.item)}</div>
            <div class="prep-why">${escE(p.why || '')}</div>
          </div>
        </div>`).join('')}</div>`;
    const tmp = document.createElement('div');
    tmp.innerHTML = html;
    const nodes = [...tmp.children];
    if (anchor) {
      nodes.forEach(n => anchor.after(n));
      anchor.after(nodes[0]);
      // after 会倒序 → 修正
      nodes.reverse().forEach(n => anchor.after(n));
    } else {
      body.prepend(nodes[nodes.length - 1]);
      nodes.slice(0, -1).reverse().forEach(n => body.prepend(n));
    }
    return;
  }
  list.innerHTML = prep.map(p => `
    <div class="prep-item${highlighted ? ' ai-new' : ''}">
      <div class="prep-check"></div>
      <div class="prep-text">
        <div class="prep-name">${esc(p.item)}</div>
        <div class="prep-why">${escE(p.why || '')}</div>
      </div>
    </div>`).join('');
  if (highlighted) {
    const sec2 = [...body.querySelectorAll('.section')]
      .find(x => /会前准备/.test(x.textContent || ''));
    if (sec2 && !sec2.querySelector('.tag.green')) {
      sec2.insertAdjacentHTML('beforeend', '<span class="tag green">AI 已具体化</span>');
    }
  }
}
'''

# 插到 toast 函数之后
anchor = "// ================================================================\n// 数据\n"
assert anchor in s, "数据段锚点没找到"
s = s.replace(anchor, helper + "\n" + anchor, 1)

# ─────────────────────────────────────────────────────────────
# 3. 列表版 ai-prep：改用 runAiPrep
# ─────────────────────────────────────────────────────────────
old_prep = """    case 'ai-prep': {
      el.disabled = true; el.textContent = 'AI 处理中…';
      try {
        await api(`/api/events/${id}/prep`, { method: 'POST', body: { use_ai: true } });
        toast('已按这次会议具体化准备项', 'ok');
        await load();
      } catch (e) { toast('失败：' + e.message, 'err'); el.disabled = false; el.innerHTML = iconSvg('bot', 13) + ' AI 具体化'; }
      break;
    }"""
new_prep = """    case 'ai-prep': {
      // ★ 2026-12-04：改用 runAiPrep（进度条 + 恢复按钮状态）
      await runAiPrep(id, el, { text: 'AI 正在根据会议内容生成准备项…' });
      break;
    }"""
assert old_prep in s, "ai-prep 没找到"
s = s.replace(old_prep, new_prep)

# ─────────────────────────────────────────────────────────────
# 4. 弹层版 ai-prep2：**不关弹层**，就地刷新
# ─────────────────────────────────────────────────────────────
old_prep2 = """      if (a === 'ai-prep2') {
        b.disabled = true; b.textContent = 'AI 处理中…';
        try {
          await api(`/api/events/${id}/prep`, { method: 'POST', body: { use_ai: true } });
          toast('已具体化', 'ok');
          closeModal(); await load();
        } catch (e) { toast('失败：' + e.message, 'err'); b.disabled = false; b.innerHTML = iconSvg('bot', 13) + ' AI 具体化准备项'; }
      }"""
new_prep2 = """      if (a === 'ai-prep2') {
        // ★★ 2026-12-04：**不关弹层**（原来 closeModal() → 用户「跑完就退出」）
        //   → 就地把准备项重画 + 标「AI 已具体化」+ 高亮
        await runAiPrep(id, b, {
          text: 'AI 正在根据会议内容生成准备项…',
          host: $('#modalBody'),
          onDone: async (r) => {
            const ev = (S.data && S.data.events || []).find(x => String(x.id) === String(id));
            repaintPrepInModal(ev, r.prep || [], true);
            // 背景数据也更新（列表页下次渲染就是新的）
            if (ev) ev.prep_items = r.prep || [];
            await load();
            // load() 之后弹层还在（load 只换 #content），把按钮恢复
            b.disabled = false;
            b.innerHTML = iconSvg('bot', 13, '') + ' 重新具体化';
          },
        });
      }"""
assert old_prep2 in s, "ai-prep2 没找到"
s = s.replace(old_prep2, new_prep2)

# ─────────────────────────────────────────────────────────────
# 5. 列表页的「AI 具体化」按钮：render 后状态要正确
#    （原来 el.textContent='AI 处理中…' 把 SVG 也没了，且不恢复）
# ─────────────────────────────────────────────────────────────
APP.write_text(s, encoding="utf-8")
print(f"✅ app.js 已改（{len(orig)} → {len(s)} 字节）")
