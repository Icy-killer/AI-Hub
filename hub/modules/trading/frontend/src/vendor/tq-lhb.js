/* ============================================================
   🐉 龙虎榜建议 · 勾选批量录入（2026-12-10）

   虎哥需求：
     「自选股的股池录入对近期的龙虎榜进行建议，
       我可以选择甚至意见框选就录入」

   实现：
     · 数据源复用已有的 GET /api/v1/dragon-tiger（★ 不另写采集 ★）
       → 服务端已经算好「建议分 / 净买额 / 换手率 / 上榜后表现」
     · 前端渲染成**可勾选**的列表（多选 checkbox）
     · 勾选后 → POST /api/v1/watchlist/batch → 一次批量录入股池
     · 也能**一键全选 / 反选 / 只选高分**

   ★ 复用既有接口的好处：龙虎榜的限流降级、缓存、评分规则
     都在服务端一处，前端不重复实现 ⇒ 不会出现两套口径。 ★
   ============================================================ */
(function () {
  const TQ = window.TQ = window.TQ || {};

  // ★ 已勾选的代码集合（跨刷新保留，避免每次重拉丢失选择）
  const _sel = new Set();
  // ★ 上次渲染出来的列表（用于「全选 / 反选」）
  let _items = [];
  let _loaded = false;

  function moneyY(v) {
    var n = Number(v || 0);
    var abs = Math.abs(n);
    if (abs >= 1e8) return (n / 1e8).toFixed(2) + ' 亿';
    if (abs >= 1e4) return (n / 1e4).toFixed(1) + ' 万';
    return n.toFixed(0);
  }

  function pct(v) {
    if (v === null || v === undefined || isNaN(v)) return '—';
    return (Number(v) >= 0 ? '+' : '') + Number(v).toFixed(2) + '%';
  }

  /** ★ 载入龙虎榜候选（★ 复用 /api/v1/dragon-tiger ★） */
  async function loadLhbSuggest() {
    var wrap = document.getElementById('lhbWrap');
    var sub = document.getElementById('lhbSub');
    if (!wrap) return;
    wrap.innerHTML = '<div class="empty sm"><span class="spin dark"></span><br>读取龙虎榜…</div>';
    try {
      var j = await TQ.api('/api/v1/dragon-tiger?limit=40');
      // ★ 注意：/api/v1/dragon-tiger 路由**没有** APIResponse 包装，
      //   返回的是裸 {ok, count, items} ⇒ 不能按 j.code/j.data 取。
      //   （但为了以后可能加包装，这里两种都兼容 ★）
      var payload = (j && j.code !== undefined && j.data !== undefined) ? j.data : j;
      if (!payload || !payload.ok) {
        _items = [];
        wrap.innerHTML = '<div class="empty sm">' +
          esc((payload && payload.error) || (j && j.message) || '龙虎榜暂时拿不到') +
          '<br><span class="sub">数据源限流时会出现这种情况，稍后再试</span></div>';
        if (sub) sub.textContent = '—';
        return;
      }
      _items = payload.items || [];
      _loaded = true;
      renderLhb();
      if (sub) {
        sub.textContent = (payload.start || '') + ' ~ ' + (payload.end || '') +
          ' · ' + _items.length + ' 只';
      }
    } catch (e) {
      _items = [];
      wrap.innerHTML = '<div class="empty sm">龙虎榜暂时拿不到：' +
        esc(String(e && e.message || e)) + '</div>';
      if (sub) sub.textContent = '—';
    }
  }

  /** ★ 渲染可勾选的龙虎榜列表 */
  function renderLhb() {
    var wrap = document.getElementById('lhbWrap');
    if (!wrap) return;
    if (!_items.length) {
      wrap.innerHTML = '<div class="empty sm">近期没有龙虎榜数据</div>';
      updateLhbCount();
      return;
    }
    var html = '';
    html += '<div class="lhb-toolbar">';
    html += '<label class="sub" style="display:flex;align-items:center;gap:5px;cursor:pointer;user-select:none">';
    html += '<input type="checkbox" id="lhbAll" style="width:auto;margin:0" onchange="lhbToggleAll(this.checked)">';
    html += '全选</label>';
    html += '<button class="btn plain sm" onclick="lhbSelectHigh()">只选高分（≥30）</button>';
    html += '<button class="btn plain sm" onclick="lhbClearSel()">清空选择</button>';
    html += '<button class="btn sm" onclick="lhbAddSelected()">➕ 录入勾选到股池</button>';
    html += '<span class="sub" id="lhbCount">已选 0 只</span>';
    html += '</div>';

    html += '<div class="scroll"><table class="lhb-table"><thead><tr>';
    html += '<th style="width:34px"></th><th>代码</th><th>名称</th><th>上榜日</th>';
    html += '<th class="num">净买额</th><th class="num">涨跌幅</th><th class="num">换手率</th>';
    html += '<th class="num">建议分</th><th>上榜原因</th>';
    html += '</tr></thead><tbody>';
    for (var i = 0; i < _items.length; i++) {
      var it = _items[i];
      var checked = _sel.has(it.code) ? ' checked' : '';
      var up = Number(it.pct || 0) >= 0;
      html += '<tr>';
      html += '<td><input type="checkbox" class="lhb-ck" data-code="' + esc(it.code) + '"' +
        checked + ' onchange="lhbToggle(this)" style="width:auto;margin:0" aria-label="选择 ' +
        esc(it.name || it.code) + '"></td>';
      html += '<td class="code">' + esc(it.code) + '</td>';
      html += '<td>' + esc(it.name || '—') + '</td>';
      html += '<td class="sub">' + esc(it.date || '—') + '</td>';
      html += '<td class="num ' + (Number(it.net_buy || 0) >= 0 ? 'up' : 'down') + '">' +
        (Number(it.net_buy || 0) >= 0 ? '+' : '') + moneyY(it.net_buy) + '</td>';
      html += '<td class="num ' + (up ? 'up' : 'down') + '">' + pct(it.pct) + '</td>';
      html += '<td class="num">' + (it.turnover ? Number(it.turnover).toFixed(1) + '%' : '—') + '</td>';
      html += '<td class="num"><b>' + fmtScore(it.score) + '</b></td>';
      html += '<td class="sub2" title="' + esc(it.reason || '') + '">' +
        esc(trunc(it.reason || '—', 22)) + '</td>';
      html += '</tr>';
    }
    html += '</tbody></table></div>';
    html += '<div class="hint" style="margin-top:var(--sp-2)">' +
      '★ 建议分是服务端按「净买额 / 占成交比 / 换手率 / 上榜后表现」算的确定性排序，' +
      '<b>不是买卖建议</b>。勾选后点「录入勾选到股池」批量加入自选股。' +
      '</div>';
    wrap.innerHTML = html;
    updateLhbCount();
  }

  function trunc(s, n) {
    s = String(s || '');
    return s.length > n ? s.slice(0, n) + '…' : s;
  }

  function fmtScore(v) {
    if (v === null || v === undefined || isNaN(v)) return '—';
    var n = Number(v);
    var cls = n >= 30 ? 'up' : (n >= 10 ? '' : 'down');
    return '<span class="' + cls + '">' + n.toFixed(1) + '</span>';
  }

  function lhbToggle(ck) {
    var code = ck.getAttribute('data-code');
    if (!code) return;
    if (ck.checked) _sel.add(code); else _sel.delete(code);
    updateLhbCount();
  }

  function lhbToggleAll(on) {
    for (var i = 0; i < _items.length; i++) {
      if (on) _sel.add(_items[i].code); else _sel.delete(_items[i].code);
    }
    var boxes = document.querySelectorAll('#lhbWrap .lhb-ck');
    for (var j = 0; j < boxes.length; j++) boxes[j].checked = on;
    updateLhbCount();
  }

  function lhbSelectHigh() {
    for (var i = 0; i < _items.length; i++) {
      if (Number(_items[i].score || 0) >= 30) _sel.add(_items[i].code);
    }
    var boxes = document.querySelectorAll('#lhbWrap .lhb-ck');
    for (var j = 0; j < boxes.length; j++) {
      var code = boxes[j].getAttribute('data-code');
      boxes[j].checked = code ? _sel.has(code) : false;
    }
    updateLhbCount();
  }

  function lhbClearSel() {
    _sel.clear();
    var boxes = document.querySelectorAll('#lhbWrap .lhb-ck');
    for (var j = 0; j < boxes.length; j++) boxes[j].checked = false;
    updateLhbCount();
  }

  function updateLhbCount() {
    var el = document.getElementById('lhbCount');
    if (el) el.textContent = '已选 ' + _sel.size + ' 只';
  }

  /** ★ 把勾选的录入股池（★ 批量接口，一次请求 ★） */
  async function lhbAddSelected() {
    if (!_sel.size) { toast('请先勾选要录入的标的', 'err'); return; }
    var items = [];
    for (var i = 0; i < _items.length; i++) {
      var it = _items[i];
      if (!_sel.has(it.code)) continue;
      items.push({
        stock_code: it.code,
        stock_name: it.name || null,
        industry: null,
      });
    }
    if (!items.length) { toast('请先勾选要录入的标的', 'err'); return; }
    try {
      var j = await TQ.api('/api/v1/watchlist/batch', {
        method: 'POST',
        body: JSON.stringify({ items: items, on_exist: 'skip' }),
      });
      if (j.code === 0) {
        toast(j.message || ('已录入 ' + items.length + ' 只'), 'ok');
        _sel.clear();
        renderLhb();
        if (window.loadWatchlist) loadWatchlist(true);
        if (window.loadIndustry) loadIndustry();
      } else {
        toast(j.message || '录入失败', 'err');
      }
    } catch (e) {
      toast('录入失败：' + String(e && e.message || e), 'err');
    }
  }

  window.loadLhbSuggest = loadLhbSuggest;
  window.lhbToggle = lhbToggle;
  window.lhbToggleAll = lhbToggleAll;
  window.lhbSelectHigh = lhbSelectHigh;
  window.lhbClearSel = lhbClearSel;
  window.lhbAddSelected = lhbAddSelected;
})();
