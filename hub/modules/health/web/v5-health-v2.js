/* ============================================================================
   ★ 2026-12-06 健康医疗 · 整改前端（v5-health-v2.js）
   ----------------------------------------------------------------------------
   四块内容：
     ① 问诊页简化 —— 渐进式第一步（标签 + 一个输入框），角色/模板折叠
     ② 快捷录入条 —— 体重 / 血压 / 心率 / 体温，一步输入即存 + 批量补录
     ③ 康养方案 —— 吃饭 + 运动 + 跟进打卡（复用 health_tasks）
     ④ 健康总览合并 —— 总览 + 趋势（内嵌分段）+ AI 解读

   ★ 动效：全部走共享层 window.V5Motion（v5-motion.js），**不另写一套动画**。
     - V5Motion.stagger(els, 'v5-rise')  交错进场
     - V5Motion.activate(el)              按钮/卡片按下反馈
     - V5Motion.countTo(el, to)           数字滚动
     - V5Motion.watch(el, sel)            状态变化监听
   ★ 规范：零 emoji（图标用 iconSvg）、只用 --ui-* 令牌、不写死颜色。
   ============================================================================ */
(function (global) {
  'use strict';

  var M = global.V5Motion;
  var H = global.HC2 = global.HC2 || {};

  /* ================================================================
     常量
     ================================================================ */

  /* ★ 高频标签 —— 用户点一下就能开始，少打字 */
  H.QUICK_TAGS = [
    { key: 'headache', label: '头痛',   icon: 'alarm',
      q: '最近老头痛，是怎么回事？需要做什么检查？' },
    { key: 'sleep',    label: '失眠',   icon: 'moon',
      q: '最近睡不好、入睡困难，白天没精神，帮我看看怎么调。' },
    { key: 'weight',   label: '体重',   icon: 'scale',
      q: '帮我看看我的体重变化，最近该怎么吃、怎么运动？' },
    { key: 'bp',       label: '血压',   icon: 'heartbeat',
      q: '我最近血压偏高/偏低，要紧吗？在家里怎么量？' },
    { key: 'mood',     label: '情绪',   icon: 'smile',
      q: '最近情绪不太好、压力有点大，有什么办法能缓一缓？' },
  ];

  /* ★ 常用短语（历史复用）—— 点一下直接进输入框 */
  H.QUICK_PHRASES = [
    '帮我解读最近这次体检报告',
    '我最近在吃的药有什么要注意的',
    '在家怎么正确量血压',
    '给我一个一周的饮食安排',
    '我今天能做什么运动',
    '这些指标要不要复查',
  ];

  /* ================================================================
     工具
     ================================================================ */
  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function ico(key, size, cls) {
    if (typeof global.iconSvg !== 'function') return '';
    return global.iconSvg(key, size || 14, cls || '');
  }

  function toast(msg, kind) {
    if (typeof global.toast === 'function') global.toast(msg, kind || '');
  }

  function api(path, opts) {
    if (typeof global.api === 'function') return global.api(path, opts || {});
    return fetch(path, opts).then(function (r) {
      if (!r.ok) return r.json().then(function (j) { throw new Error(j.detail || r.statusText); });
      return r.json();
    });
  }

  /* ================================================================
     ① 问诊页 —— 渐进式第一步
     ================================================================
     设计目标：**首屏一眼看懂 + 少打字**
       - 第一步只有：一个输入框 + 5 个高频标签
       - 选了标签 → 自动填输入框（可改）→ 展开第二步（详细描述 + 角色）
       - 角色选择 / 模板 / 历史 全部折叠到次级
     ================================================================ */
  H.renderChatStep1 = function (S) {
    var roles = (S.meta && S.meta.roles) || [];
    var tpls = S.templates || [];
    var sessions = S.sessions || [];
    var out = '';

    /* ---- 第一步：问题 + 高频标签 ---- */
    out += '<div class="hc-step1">'
      + '<div class="hc-step1-head">'
      + '<div class="hc-step1-q">哪里不舒服？想聊什么？</div>'
      + '<div class="hc-step1-sub">点一个标签，或直接写一句</div>'
      + '</div>'
      + '<div class="hc-tags">'
      + H.QUICK_TAGS.map(function (t) {
        return '<button class="hc-tag" data-act="hc2-tag" data-key="' + esc(t.key) + '">'
          + ico(t.icon, 13, '') + esc(t.label) + '</button>';
      }).join('')
      + '</div>'
      + '<div class="hc-step2" id="hc2Step2" hidden>'
      + '<div class="hc-step2-label">补充点细节（可以不填，直接问也行）</div>'
      + '<textarea class="textarea" id="hc2Detail" rows="3" '
      + 'placeholder="比如：几天了、什么情况下更明显、今天吃没吃药…"></textarea>'
      + '</div>'
      + '</div>';

    /* ---- 次级折叠：角色（默认收起，不占首屏）---- */
    out += '<details class="hc-fold" id="hc2RoleFold">'
      + '<summary>' + ico('users', 13, '') + '指定医生'
      + '<span class="hc-fold-count">' + (S.roleKeys && S.roleKeys.length
          ? '已选 ' + S.roleKeys.length + ' 位' : '自动安排') + '</span></summary>'
      + '<div class="hc-fold-body"><div class="role-cards">'
      + roles.map(function (r) {
        var on = (S.roleKeys || []).indexOf(r.key) >= 0;
        return '<div class="role-card ' + (on ? 'on' : '') + '" data-act="pick-role" data-key="' + esc(r.key) + '">'
          + '<div class="rc-emoji">' + (typeof global.emoSvg === 'function'
              ? global.emoSvg(r.emoji, 19) : '') + '</div>'
          + '<div class="rc-body"><div class="rc-name">' + esc(r.name) + '</div>'
          + '<div class="rc-title">' + esc(r.title || '') + '</div></div>'
          + '<div class="rc-check">' + (on ? ico('check', 13) : '') + '</div></div>';
      }).join('')
      + '</div><div class="fs11 muted mt12">一般不用选 —— 提��后系统会按问题自动安排合适的角色。</div>'
      + '</div></details>';

    /* ---- 次级折叠：常用短语（历史复用）---- */
    if (H.QUICK_PHRASES.length) {
      out += '<details class="hc-fold">'
        + '<summary>' + ico('history', 13, '') + '常用问题'
        + '<span class="hc-fold-count">' + H.QUICK_PHRASES.length + ' 条</span></summary>'
        + '<div class="hc-fold-body">'
        + '<div class="flex gap9 wrap">'
        + H.QUICK_PHRASES.map(function (p) {
          return '<button class="hc-phrase" data-act="hc2-phrase" data-q="' + esc(p) + '">'
            + ico('chat', 12, '') + esc(p) + '</button>';
        }).join('')
        + '</div></div></details>';
    }

    /* ---- 次级折叠：按场景提问（标准模板）---- */
    if (tpls.length) {
      out += '<details class="hc-fold">'
        + '<summary>' + ico('layers', 13, '') + '按场景提问'
        + '<span class="hc-fold-count">' + tpls.length + ' 个模板</span></summary>'
        + '<div class="hc-fold-body"><div class="tpl-chips">'
        + tpls.map(function (t) {
          var q = (typeof global._tplQuestion === 'function')
            ? global._tplQuestion(t) : (t.name || '');
          return '<button class="tpl-chip" data-act="quick" data-q="' + esc(q) + '" '
            + 'title="' + esc(t.scenario || '') + '">'
            + '<b>' + esc(t.name) + '</b><i>' + esc(q) + '</i></button>';
        }).join('')
        + '</div></div></details>';
    }

    /* ---- 次级折叠：历史会话 ---- */
    out += '<details class="hc-fold">'
      + '<summary>' + ico('history', 13, '') + '历史会话'
      + '<span class="hc-fold-count">' + sessions.length + ' 个</span></summary>'
      + '<div class="hc-fold-body" id="hc2History">'
      + (sessions.length ? H.renderHistoryMini(S.sessions)
                         : '<div class="fs11 muted">还没有历史会话</div>')
      + '</div></details>';

    return out;
  };

  /* 迷你历史列表 */
  H.renderHistoryMini = function (sessions) {
    return sessions.slice(0, 12).map(function (s) {
      return '<div class="hist-item" data-act="open-session" data-sid="' + esc(s.session_id) + '">'
        + '<div class="hs-main"><div class="hs-title">' + esc(s.title || '（无标题）') + '</div>'
        + '<div class="fs11 muted">' + esc(s.role_name || '医疗团队')
        + ' · ' + esc(String(s.last_at || '').slice(5, 16)) + '</div></div>'
        + '<span class="tag">' + esc(String(s.n || 1)) + ' 轮</span></div>';
    }).join('');
  };

  /* ================================================================
     ② 快捷录入条
     ================================================================ */
  H.renderQuickEntry = function (S, opts) {
    opts = opts || {};
    var specs = (S.quickSpecs && S.quickSpecs.length)
      ? S.quickSpecs
      : (global.__HC2_QE_SPECS || []);
    if (!specs.length) return '';

    var byKey = {};
    specs.forEach(function (s) { byKey[s.key] = s; });

    var out = '<div class="qe-bar">'
      + '<div class="qe-head">'
      + ico('pen', 14, '')
      + '<span class="qe-title">快捷录入</span>'
      + '<span class="qe-hint">填了直接存，不用进表单</span>'
      + '</div>'
      + '<div class="qe-row">';

    /* 体重 */
    var w = byKey.weight;
    if (w) {
      out += '<div class="qe-cell">'
        + '<span class="qe-lab"><b>' + esc(w.name) + '</b><i>' + esc(w.unit) + '</i></span>'
        + '<input class="qe-in" id="qeWeight" type="number" step="0.1" inputmode="decimal" '
        + 'placeholder="' + esc(w.placeholder) + '">'
        + '</div>';
    }

    /* 血压（两个数值） */
    var sbp = byKey.sbp, dbp = byKey.dbp;
    if (sbp && dbp) {
      out += '<div class="qe-cell">'
        + '<span class="qe-lab"><b>血压</b><i>mmHg</i></span>'
        + '<div class="qe-bp">'
        + '<input class="qe-in" id="qeSbp" type="number" inputmode="numeric" '
        + 'placeholder="收缩压" aria-label="收缩压">'
        + '<input class="qe-in" id="qeDbp" type="number" inputmode="numeric" '
        + 'placeholder="舒张压" aria-label="舒张压">'
        + '</div></div>';
    }

    /* 心率 */
    var hr = byKey.resting_hr;
    if (hr) {
      out += '<div class="qe-cell">'
        + '<span class="qe-lab"><b>' + esc(hr.name) + '</b><i>' + esc(hr.unit) + '</i></span>'
        + '<input class="qe-in" id="qeHr" type="number" inputmode="numeric" '
        + 'placeholder="' + esc(hr.placeholder) + '">'
        + '</div>';
    }

    /* 体温 */
    var tp = byKey.temp;
    if (tp) {
      out += '<div class="qe-cell">'
        + '<span class="qe-lab"><b>' + esc(tp.name) + '</b><i>' + esc(tp.unit) + '</i></span>'
        + '<input class="qe-in" id="qeTemp" type="number" step="0.1" inputmode="decimal" '
        + 'placeholder="' + esc(tp.placeholder) + '">'
        + '</div>';
    }

    out += '</div>'   /* qe-row */

    /* 操作区 */
    out += '<div class="qe-actions">'
      + '<button class="btn primary" data-act="hc2-quick-save" id="qeSave">'
      + ico('check', 13, '') + '保存</button>'
      + '<button class="btn sm" data-act="hc2-quick-batch">' + ico('clipboard', 13, '')
      + '批量补录历史</button>'
      + '<span class="fs11 muted" id="qeEcho"></span>'
      + '</div>';

    /* 姿势/时间提醒（不诊断） */
    out += '<div class="qe-tip">'
      + '<b>量之前看一眼：</b>体重固定晨起空腹、如厕后称；'
      + '血压安静坐 5 分钟、上臂与心脏同高再测，收缩压和舒张压同一次量；'
      + '心率静坐 5 分钟后再数；体温固定同一时段测。'
      + '</div>';

    /* 批量补录（默认收起）
       ★ 数据行统一用 data-bk-row 标记 —— 表头行也是 .qe-batch-row，
         用 nth-child 选中会错位，所以用属性标记。 */
    out += '<details class="qe-batch" id="qeBatch">'
      + '<summary class="qe-batch-head" style="cursor:pointer">批量补录：补之前的记录（日期 + 数值）</summary>'
      + '<div style="margin-top:9px">'
      + '<div class="qe-batch-row qe-batch-head-row">'
      + '<span>日期</span><span>体重 kg</span><span>收缩压</span><span></span></div>'
      + '<div class="qe-batch-row" data-bk-row="1">'
      + '<input class="qe-in" type="date" data-bk="date">'
      + '<input class="qe-in" type="number" step="0.1" data-bk="weight" placeholder="体重">'
      + '<input class="qe-in" type="number" data-bk="sbp" placeholder="收缩压">'
      + '<button class="btn sm" data-act="hc2-batch-del">删</button>'
      + '</div>'
      + '<div id="qeBatchRows"></div>'
      + '<div class="qe-actions" style="margin-top:9px">'
      + '<button class="btn sm" data-act="hc2-batch-add">加一行</button>'
      + '<button class="btn sm primary" data-act="hc2-batch-save">保存这些记录</button>'
      + '</div>'
      + '</div></details>';

    /* 回显区 */
    out += '<div id="qeAlert"></div>';
    if (opts.echo && opts.echo.length) {
      out += '<div class="qe-echo">' + opts.echo.map(function (e) {
        return '<div class="qe-echo-cell">'
          + '<div class="qe-echo-k">' + esc(e.name) + '</div>'
          + '<div class="qe-echo-v">' + esc(String(e.value)) + '<i>' + esc(e.unit) + '</i></div>'
          + '<div class="qe-echo-d">' + esc(String(e.measured_at || '').slice(0, 10)) + '</div>'
          + '</div>';
      }).join('') + '</div>';
    }

    out += '</div>';
    return out;
  };

  /* ★ 快捷录入 —— 保存一步到位 */
  H.quickSave = async function (S) {
    var btn = document.querySelector('#qeSave');
    var body = { member_id: S.memberId };
    var any = false;

    function val(id) {
      var el = document.querySelector(id);
      if (!el) return null;
      var v = parseFloat(el.value);
      return isNaN(v) ? null : v;
    }

    var w = val('#qeWeight');
    if (w !== null) { body.weight = w; any = true; }
    var sbp = val('#qeSbp'), dbp = val('#qeDbp');
    if (sbp !== null) { body.sbp = sbp; any = true; }
    if (dbp !== null) { body.dbp = dbp; any = true; }
    var hr = val('#qeHr');
    if (hr !== null) { body.resting_hr = hr; any = true; }
    var tp = val('#qeTemp');
    if (tp !== null) { body.temp = tp; any = true; }

    if (!any) { toast('先填一个数值', 'err'); return; }

    if (btn) { btn.classList.add('v5-busy'); btn.disabled = true; }
    try {
      var r = await api('/api/quick-entry', {
        method: 'POST',
        body: body,
      });
      /* 清空输入 */
      ['#qeWeight', '#qeSbp', '#qeDbp', '#qeHr', '#qeTemp'].forEach(function (id) {
        var el = document.querySelector(id);
        if (el) el.value = '';
      });
      /* ★ 超范围提示（只提示复查，不诊断）
         —— 必须**在 loadView 之后**再渲染：loadView 会整块重画 #content，
            提前写进 #qeAlert 会被冲掉。 */
      var hints = (r && r.hints) || [];
      toast('已保存 ' + ((r && r.count) || 0) + ' 条记录', 'ok');
      if (typeof global.loadView === 'function') await global.loadView();
      var alert = document.querySelector('#qeAlert');
      if (alert) {
        if (hints.length) {
          alert.innerHTML = '<div class="qe-alert">'
            + '<div class="qe-alert-t">' + ico('warning', 13, '') + '建议复测确认</div>'
            + hints.map(function (x) {
              return '<div>' + esc(x.name) + ' ' + esc(String(x.value)) + ' ' + esc(x.unit)
                + '：' + esc(x.hint) + '</div>';
            }).join('')
            + '</div>';
        } else {
          alert.innerHTML = '';
        }
      }
      /* 动效：保存成功的卡片闪一下 */
      if (M && M.activate) {
        var bar = document.querySelector('.qe-bar');
        if (bar) { bar.classList.remove('v5-flash-ok'); void bar.offsetWidth; bar.classList.add('v5-flash-ok'); }
      }
    } catch (e) {
      toast('保存失败：' + e.message, 'err');
    } finally {
      if (btn) { btn.classList.remove('v5-busy'); btn.disabled = false; }
    }
  };

  /* ★ 批量补录 —— 加一行 */
  H.batchAddRow = function () {
    var box = document.querySelector('#qeBatchRows');
    if (!box) return;
    var row = document.createElement('div');
    row.className = 'qe-batch-row';
    row.setAttribute('data-bk-row', '1');
    row.innerHTML = '<input class="qe-in" type="date" data-bk="date">'
      + '<input class="qe-in" type="number" step="0.1" data-bk="weight" placeholder="体重">'
      + '<input class="qe-in" type="number" data-bk="sbp" placeholder="收缩压">'
      + '<button class="btn sm" data-act="hc2-batch-del">删</button>';
    box.appendChild(row);
    if (M && M.stagger) M.stagger([row], 'v5-rise');
  };

  H.batchDelRow = function (el) {
    var row = el.closest('.qe-batch-row');
    if (row) row.remove();
  };

  /* ★ 批量补录 —— 保存 */
  H.batchSave = async function (S) {
    /* ★ 所有数据行都用 data-bk-row 标记（表头行没有）*/
    var rows = Array.prototype.slice.call(
      document.querySelectorAll('[data-bk-row]'));
    var items = [];
    rows.forEach(function (r) {
      var d = r.querySelector('[data-bk="date"]');
      var w = r.querySelector('[data-bk="weight"]');
      var s = r.querySelector('[data-bk="sbp"]');
      var it = {};
      if (d && d.value) it.date = d.value;
      var wv = w ? parseFloat(w.value) : NaN;
      var sv = s ? parseFloat(s.value) : NaN;
      if (!isNaN(wv)) it.weight = wv;
      if (!isNaN(sv)) it.sbp = sv;
      if (!it.date) return;              /* 没日期 → 跳过（不猜日期） */
      if (it.weight === undefined && it.sbp === undefined) return;
      items.push(it);
    });
    if (!items.length) { toast('先填日期和数值', 'err'); return; }
    try {
      var r = await api('/api/quick-entry', {
        method: 'POST',
        body: { member_id: S.memberId, items: items },
      });
      toast('已补录 ' + ((r && r.count) || items.length) + ' 条记录', 'ok');
      if (typeof global.loadView === 'function') await global.loadView();
    } catch (e) {
      toast('补录失败：' + e.message, 'err');
    }
  };

  /* ================================================================
     ③ 康养方案
     ================================================================ */
  H.renderWellness = function (S) {
    var w = S.wellness;
    if (!w) return '';
    var diet = w.diet || {};
    var ex = w.exercise || {};
    var e = ex.exercise || {};
    var out = '';

    out += '<div class="wn-wrap">'
      + '<div class="wn-head">'
      + ico('compass', 15, '')
      + '<span class="wn-title">康养方案</span>'
      + '<span class="wn-sub">吃饭 + 运动，按你的真实记录生成</span>'
      + '<span class="wn-badge">' + esc(String(w.generated_on || '')) + '</span>'
      + '</div>';

    /* ---- 饮食 ---- */
    out += '<div class="wn-meals">';
    (diet.meals || []).forEach(function (m) {
      out += '<div class="wn-meal">'
        + '<div class="wn-meal-t">' + ico('food', 13, '') + esc(m.meal_type)
        + '<span class="wn-meal-k">' + esc(String(m.kcal || 0)) + ' kcal</span></div>'
        + '<div><div class="wn-meal-s">' + esc(m.suggestion) + '</div>'
        + (m.reasons && m.reasons.length
            ? '<div class="wn-why">' + ico('bulb', 12, '') + '<span>'
              + m.reasons.map(function (r) { return esc(r.why); }).join('；')
              + '</span></div>'
            : '')
        + '</div></div>';
    });
    out += '</div>';

    /* ---- 运动 ---- */
    out += '<div class="wn-ex">'
      + '<div class="wn-head">'
      + ico('run', 14, '')
      + '<span class="wn-title" style="font-size:13px">运动建议</span>'
      + '</div>'
      + '<div class="wn-ex-grid">'
      + '<div class="wn-ex-cell"><div class="wn-ex-k">类型</div><div class="wn-ex-v">'
      + esc(e.type || '快走') + '</div></div>'
      + '<div class="wn-ex-cell"><div class="wn-ex-k">时长</div><div class="wn-ex-v">'
      + esc(String(e.minutes || 0)) + '<i>分钟</i></div></div>'
      + '<div class="wn-ex-cell"><div class="wn-ex-k">强度</div><div class="wn-ex-v">'
      + esc(e.intensity_name || '') + '<i>' + esc(e.intensity_test || '') + '</i></div></div>'
      + '<div class="wn-ex-cell"><div class="wn-ex-k">频率</div><div class="wn-ex-v">'
      + esc(String(e.times_per_week || 0)) + '<i>次/周</i></div></div>'
      + '</div>';
    if ((ex.cautions || []).length) {
      out += '<div class="wn-why" style="font-size:12px">' + ico('warning', 12, '')
        + '<span>' + ex.cautions.map(function (c) { return esc(c.advice); }).join('；')
        + '</span></div>';
    }
    out += '</div>';

    /* ---- 跟进清单（可打卡）---- */
    var tasks = S.wellnessTasks || [];
    out += '<div class="wn-follow">'
      + '<div class="wn-head">'
      + ico('clipboard', 14, '')
      + '<span class="wn-title" style="font-size:13px">今日跟进</span>'
      + '<span class="wn-sub" style="margin-left:auto">'
      + (tasks.length ? tasks.filter(function (t) { return t.status === 'done'; }).length
          + ' / ' + tasks.length + ' 已完成' : '还没生成打卡项') + '</span>'
      + '</div>';

    if (tasks.length) {
      tasks.slice(0, 12).forEach(function (t) {
        var on = t.status === 'done';
        out += '<div class="wn-follow-item">'
          + '<div class="wn-follow-box ' + (on ? 'on' : '') + '" data-act="hc2-follow" data-id="' + esc(String(t.id)) + '" '
          + 'role="checkbox" aria-checked="' + (on ? 'true' : 'false') + '" tabindex="0">'
          + ico('check', 12, '') + '</div>'
          + '<div class="wn-follow-t">'
          + '<div class="wn-follow-name"' + (on ? ' style="text-decoration:line-through;opacity:.6"' : '') + '>'
          + esc(t.title) + '</div>'
          + (t.why ? '<div class="wn-follow-why">' + esc(t.why) + '</div>' : '')
          + '</div>'
          + '<span class="wn-follow-cat">' + esc(t.category || '其他') + '</span>'
          + '</div>';
      });
    } else {
      out += '<div class="fs12 muted" style="padding:6px 0">'
        + '点下面的按钮，把方案落成每天可以打卡的跟进项。</div>';
    }

    out += '<div class="qe-actions">'
      + '<button class="btn sm primary" data-act="hc2-apply-wellness">'
      + ico('check', 13, '') + '生成今日打卡项</button>'
      + '</div>';
    out += '</div>';   /* wn-follow */

    /* ---- 免责声明 ---- */
    out += '<div class="hc-disclaimer-note">' + ico('warning', 13, '')
      + '<span>AI 建议，仅供参考，不构成医疗诊断。药物相关只做记录与提醒，不给剂量建议。</span></div>';

    out += '</div>';   /* wn-wrap */
    return out;
  };

  /* ★ 康养方案落库（跟进打卡）*/
  H.applyWellness = async function (S) {
    try {
      var r = await api('/api/wellness/apply', {
        method: 'POST',
        body: { member_id: S.memberId },
      });
      toast('已生成 ' + ((r && r.task_ids) || []).length + ' 个打卡项', 'ok');
      if (typeof global.loadView === 'function') await global.loadView();
    } catch (e) {
      toast('生成失败：' + e.message, 'err');
    }
  };

  /* ★ 打卡（复用 health_tasks 的 status 机制）*/
  H.toggleFollow = async function (S, id, box) {
    try {
      var cur = (S.wellnessTasks || []).find(function (t) { return String(t.id) === String(id); });
      var next = (cur && cur.status === 'done') ? 'pending' : 'done';
      await api('/api/tasks/' + id, {
        method: 'PATCH',
        body: { status: next },
      });
      if (box) {
        var on = next === 'done';
        box.classList.toggle('on', on);
        box.setAttribute('aria-checked', on ? 'true' : 'false');
        var nm = box.parentElement && box.parentElement.querySelector('.wn-follow-name');
        if (nm) nm.style.textDecoration = on ? 'line-through' : '';
        if (nm) nm.style.opacity = on ? '.6' : '';
      }
      toast(next === 'done' ? '已打卡' : '已取消', 'ok');
      if (typeof global.loadView === 'function') await global.loadView();
    } catch (e) {
      toast('操作失败：' + e.message, 'err');
    }
  };

  /* ================================================================
     ④ 健康总览 —— 合并趋势 + AI 解读
     ================================================================ */
  H.renderOverview = function (S) {
    var ov = S.overview;
    var tab = S.ovTab || 'summary';
    var out = '';

    /* ---- 分段 tab（趋势是总览的内嵌分段，不是平级 tab）---- */
    out += '<div class="ov-tabs">'
      + '<button class="ov-tab ' + (tab === 'summary' ? 'on' : '') + '" data-act="hc2-ov-tab" data-tab="summary">摘要</button>'
      + '<button class="ov-tab ' + (tab === 'trend' ? 'on' : '') + '" data-act="hc2-ov-tab" data-tab="trend">趋势</button>'
      + '<button class="ov-tab ' + (tab === 'plan' ? 'on' : '') + '" data-act="hc2-ov-tab" data-tab="plan">康养方案</button>'
      + '</div>';

    if (tab === 'summary') {
      /* ---- AI 解读 ---- */
      out += H.renderAiRead(S);

      /* ---- 快捷录入（首页大号条）---- */
      out += H.renderQuickEntry(S, { echo: S.quickEcho || [] });

      /* ---- 四象限生活化总览 ---- */
      if (S.lifestyle) {
        out += '<div class="section"><span class="section-title">' + ico('compass', 15, '')
          + '生活化总览</span><span class="section-desc">睡眠 · 饮食 · 运动 · 情绪 · 用药</span>'
          + '<span class="section-action">'
          + '<button class="btn sm" data-act="go-view" data-view="log">＋ 记一条</button>'
          + '</span></div>';
        out += (typeof global.renderQuadrants === 'function')
          ? global.renderQuadrants() : '';
      }

      /* ---- KPI ---- */
      if (typeof global.renderKpiGrid === 'function') out += global.renderKpiGrid();

      /* ---- 体重计划 ---- */
      if (S.weightPlan && S.weightPlan.ok && typeof global.renderWeightPlan === 'function') {
        out += global.renderWeightPlan(S.weightPlan);
      }

      /* ---- 异常指标 / 团队会诊 / 档案（原总览内容，保留）---- */
      if (typeof global.renderDashBody === 'function') out += global.renderDashBody();
    } else if (tab === 'trend') {
      /* ---- 趋势（原来独立的「指标趋势」tab，现在内嵌）---- */
      if (typeof global.renderTrendBody === 'function') out += global.renderTrendBody();
    } else {
      /* ---- 康养方案 ---- */
      out += H.renderWellness(S);
    }
    return out;
  };

  /* ★ AI 解读卡 */
  H.renderAiRead = function (S) {
    var out = '';
    var st = S.aiSummary;
    if (st && st.loading) {
      out += '<div class="ai-read"><div class="ai-read-head">'
        + '<span class="ai-read-tag">AI 解读</span>'
        + '<span class="fs12 muted" style="margin-left:auto">正在读你的记录…</span>'
        + '</div><div class="fs12 muted">正在把最近的数据读成一句话…</div></div>';
      return out;
    }
    if (st && st.text) {
      out += '<div class="ai-read">'
        + '<div class="ai-read-head">'
        + '<span class="ai-read-tag">AI 解读</span>'
        + '<span class="ai-read-meta">' + esc(st.model || '') + '</span>'
        + '<button class="btn sm ghost" data-act="hc2-ai-refresh" '
        + 'style="margin-left:8px">重新解读</button>'
        + '</div>'
        + '<div class="ai-read-body">' + H.aiMd(st.text) + '</div>'
        + '<div class="ai-read-foot">'
        + esc(st.disclaimer || 'AI 建议，仅供参考，不构成医疗诊断')
        + '</div></div>';
    } else {
      out += '<div class="ai-read"><div class="ai-read-head">'
        + '<span class="ai-read-tag">AI 解读</span></div>'
        + '<div class="fs12 muted">'
        + (st && st.error ? esc(st.error) : '正在生成…') + '</div></div>';
    }
    return out;
  };

  /* ★ AI 解读文本 → 小标题 + 列表（简单 markdown） */
  H.aiMd = function (t) {
    var s = esc(t || '');
    var html = '';
    s.split('\n').forEach(function (ln) {
      var l = ln.trim();
      if (!l) return;
      if (/^#{1,3}\s*/.test(l)) {
        html += '<h3>' + l.replace(/^#+\s*/, '') + '</h3>';
      } else if (/^[-*·]\s+/.test(l)) {
        html += '<li>' + l.replace(/^[-*·]\s+/, '') + '</li>';
      } else {
        html += '<p>' + l + '</p>';
      }
    });
    /* 把连续的 li 包进 ul */
    html = html.replace(/(<li>[\s\S]*?<\/li>)(?=<li>|<h3>|<p>|$)/g,
      function (m) { return '<ul>' + m + '</ul>'; });
    /* 合并相邻的 ul */
    html = html.replace(/<\/ul>\s*<ul>/g, '');
    return html;
  };

  /* ★ 拉 AI 解读
     —— ★ 只在「第一次进入摘要分段」或「成员变了」时拉，
        否则每次打卡 / 存一次记录都要重新调一次 AI（浪费且会闪）。
        手动刷新用 hc2-ai-refresh。 */
  H.loadAiSummary = async function (S, force) {
    var last = S.aiSummaryMember;
    if (!force && last === S.memberId && S.aiSummary && !S.aiSummary.loading
        && (S.aiSummary.text || S.aiSummary.error)) {
      return;   /* 已有结果 → 不重复拉 */
    }
    S.aiSummaryMember = S.memberId;
    S.aiSummary = { loading: true, text: '' };
    if (typeof global.render === 'function') global.render();
    try {
      var r = await api('/api/overview/ai-summary', {
        method: 'POST',
        body: { member_id: S.memberId },
      });
      if (r && r.ok) {
        S.aiSummary = { loading: false, text: r.summary || '',
                        model: r.model || '', disclaimer: r.disclaimer || '' };
      } else {
        S.aiSummary = { loading: false, text: '',
                        error: (r && r.error) || 'AI 解读失败' };
      }
    } catch (e) {
      S.aiSummary = { loading: false, text: '', error: e.message };
    }
    if (typeof global.render === 'function') global.render();
  };

  /* ================================================================
     动效接入（统一走共享层）
     ================================================================ */
  H.activateMotion = function (root) {
    if (!M) return;
    var scope = root || document;
    /* 交错进场：总览 / 康养方案 / 快捷录入的卡片 */
    var cards = scope.querySelectorAll(
      '.ai-read, .qe-bar, .wn-wrap, .hc-step1, .ov-tabs');
    if (cards.length && M.stagger) M.stagger(Array.prototype.slice.call(cards), 'v5-rise');
    /* 按钮按下反馈 */
    if (M.activate) {
      scope.querySelectorAll('.btn, .hc-tag, .hc-phrase, .wn-follow-box')
        .forEach(function (el) {
          if (el.dataset && el.dataset.v5act === '1') return;
          if (el.dataset) el.dataset.v5act = '1';
          M.activate(el);
        });
    }
  };

  /* ================================================================
     事件接线
     ================================================================ */
  H.onAction = async function (act, el, S) {
    switch (act) {
      /* ---- 问诊：选高频标签 → 自动填 + 展开第二步 ---- */
      case 'hc2-tag': {
        var k = el.dataset.key;
        var t = null;
        for (var i = 0; i < H.QUICK_TAGS.length; i++) {
          if (H.QUICK_TAGS[i].key === k) { t = H.QUICK_TAGS[i]; break; }
        }
        if (!t) break;
        /* 标签高亮 */
        var tags = document.querySelectorAll('.hc-tag');
        Array.prototype.forEach.call(tags, function (x) {
          x.classList.toggle('on', x.dataset.key === k);
        });
        /* 自动填输入框 */
        var box = document.querySelector('#askBox');
        if (box) box.value = t.q;
        /* 展开第二步 */
        var s2 = document.querySelector('#hc2Step2');
        if (s2) {
          s2.hidden = false;
          s2.style.animation = 'none';
          void s2.offsetWidth;
          s2.style.animation = '';
        }
        var det = document.querySelector('#hc2Detail');
        if (det) det.focus();
        break;
      }

      /* ---- 问诊：常用短语 → 填输入框 ---- */
      case 'hc2-phrase': {
        var box2 = document.querySelector('#askBox');
        if (box2) {
          box2.value = el.dataset.q || '';
          box2.focus();
          box2.setSelectionRange(box2.value.length, box2.value.length);
        }
        break;
      }

      /* ---- 快捷录入 ---- */
      case 'hc2-quick-save':
        await H.quickSave(S);
        break;
      case 'hc2-quick-batch': {
        var b = document.querySelector('#qeBatch');
        if (b) b.open = true;
        break;
      }
      case 'hc2-batch-add':
        H.batchAddRow();
        break;
      case 'hc2-batch-del':
        H.batchDelRow(el);
        break;
      case 'hc2-batch-save':
        await H.batchSave(S);
        break;

      /* ---- 康养方案 ---- */
      case 'hc2-apply-wellness':
        await H.applyWellness(S);
        break;
      case 'hc2-follow':
        await H.toggleFollow(S, el.dataset.id, el);
        break;

      /* ---- 总览分段 ---- */
      case 'hc2-ov-tab': {
        S.ovTab = el.dataset.tab;
        if (typeof global.render === 'function') global.render();
        break;
      }

      /* ---- 重新拉一次 AI 解读 ---- */
      case 'hc2-ai-refresh':
        await H.loadAiSummary(S, true);
        break;
    }
  };

  /* ================================================================
     事件委托（在 wireContent 里调用）
     ================================================================ */
  H.wire = function (root, S) {
    var scope = root || document;
    scope.querySelectorAll('[data-act^="hc2-"]').forEach(function (el) {
      if (el.dataset.hc2wired === '1') return;
      el.dataset.hc2wired = '1';
      el.onclick = function (ev) {
        ev.stopPropagation();
        H.onAction(el.dataset.act, el, S);
      };
    });
    /* 回车快捷短语：跟 app.js 的 #askBox Enter 发送一致 */
    var box = scope.querySelector('#askBox');
    if (box && !box.dataset.hc2key) {
      box.dataset.hc2key = '1';
    }
  };

})(window);
