/* ============================================================
   ⏱ 当天分时（2026-12-10 · 子项 5）

   虎哥需求：「交易台最好能看到当天不同时间下的 K 图」
   ⇒ 要**分钟级**分时，不是日 K。

   数据源：GET /api/v1/market/intraday?stock_code=&period=
   （后端：A股→东财分钟线，港股→腾讯分时，东财限流自动降级腾讯）

   画法（★ 不用 ECharts，纯 SVG ★）：
     ★ 为什么不用 ECharts：
       交易台已经有 4 个 ECharts 实例（ecWaterfall/ecScatter/ecGauge/ecVBars），
       再加一个 ECharts 会带来 canvas 生命周期与 resize 的麻烦；
       而分时图本身很简单（一条价格线 + 一条均价线 + 一条昨收基准线），
       SVG 手写反而更轻、更可控、也不会干扰上一轮的「不闪」修复。
   ============================================================ */
(function () {
  const TQ = window.TQ = window.TQ || {};

  // ★ 当前正在看的标的 + 数据缓存（避免重复请求）
  let _code = '';
  let _period = '1';
  let _data = null;
  let _loading = false;

  function el(id) { return document.getElementById(id); }

  function num(v) {
    const n = Number(v);
    return Number.isFinite(n) ? n : null;
  }

  /** ★ 载入分时 ★ */
  async function loadIntraday(code, period) {
    const wrap = el('intraWrap');
    if (!wrap) return;
    code = String(code || '').trim();
    if (!code) {
      wrap.innerHTML = '<div class="empty sm">先在上方选一只持仓或输入代码，再点「加载分时」</div>';
      return;
    }
    _code = code;
    if (period) _period = period;

    if (_loading) return;
    _loading = true;
    wrap.innerHTML = '<div class="empty sm"><span class="spin dark"></span><br>读取当天分时…</div>';
    const sub = el('intraSub');
    try {
      const j = await TQ.api('/api/v1/market/intraday?stock_code=' +
        encodeURIComponent(code) + '&period=' + encodeURIComponent(_period));
      _loading = false;
      if (j.code !== 0 || !j.data || !j.data.ok) {
        wrap.innerHTML = '<div class="empty sm">' +
          esc((j.data && j.data.error) || j.message || '分时数据暂时拿不到') +
          '<br><span class="sub">数据源限流时会出现这种情况，稍后再试</span></div>';
        if (sub) sub.textContent = '—';
        return;
      }
      _data = j.data;
      renderIntraday();
    } catch (e) {
      _loading = false;
      wrap.innerHTML = '<div class="empty sm">分时数据暂时拿不到：' +
        esc(String(e && e.message || e)) + '</div>';
      if (sub) sub.textContent = '—';
    }
  }

  /** ★ 渲染分时图（★ 纯 SVG ★） */
  function renderIntraday() {
    const wrap = el('intraWrap');
    if (!wrap || !_data) return;
    const pts = (_data.points || []).filter(p => num(p.close) !== null);
    const sub = el('intraSub');

    if (!pts.length) {
      wrap.innerHTML = '<div class="empty sm">今天还没有分时数据</div>';
      return;
    }

    const prevClose = num(_data.prev_close);
    const prices = [];
    for (const p of pts) {
      prices.push(num(p.close));
      const a = num(p.avg);
      if (a !== null) prices.push(a);
    }
    if (prevClose !== null) prices.push(prevClose);

    let min = Math.min.apply(null, prices);
    let max = Math.max.apply(null, prices);
    // ★ 上下留白 5%，否则价格线会贴边 ★
    const span = (max - min) || (max * 0.01) || 1;
    min -= span * 0.05;
    max += span * 0.05;

    const W = 1000, H = 260, PL = 58, PR = 14, PT = 12, PB = 26;
    const iw = W - PL - PR, ih = H - PT - PB;
    const n = pts.length;

    const xOf = (i) => PL + (n <= 1 ? iw / 2 : (i / (n - 1)) * iw);
    const yOf = (v) => PT + ih - ((v - min) / (max - min)) * ih;

    // ★ 价格线（分时）★ ★ ★
    let pricePath = '';
    let avgPath = '';
    for (let i = 0; i < n; i++) {
      const c = num(pts[i].close);
      pricePath += (i ? ' L' : 'M') + xOf(i).toFixed(1) + ' ' + yOf(c).toFixed(1);
      const a = num(pts[i].avg);
      if (a !== null) avgPath += (i ? ' L' : 'M') + xOf(i).toFixed(1) + ' ' + yOf(a).toFixed(1);
    }

    // ★ 昨收基准线（虚线）★★ ★ ★
    let baseLine = '';
    if (prevClose !== null && prevClose >= min && prevClose <= max) {
      const y = yOf(prevClose);
      baseLine = '<line x1="' + PL + '" y1="' + y.toFixed(1) + '" x2="' + (W - PR) +
        '" y2="' + y.toFixed(1) + '" stroke="var(--ink4)" stroke-width="1" stroke-dasharray="4 4"/>' +
        '<text x="' + (W - PR) + '" y="' + (y - 4).toFixed(1) +
        '" text-anchor="end" font-size="11" fill="var(--ink4)">昨收 ' +
        prevClose.toFixed(2) + '</text>';
    }

    // ★ 右侧价格刻度（5 档）★ ★ ★
    let ticks = '';
    for (let i = 0; i <= 4; i++) {
      const v = min + (max - min) * (i / 4);
      const y = yOf(v);
      const pctTxt = prevClose ? ((v - prevClose) / prevClose * 100).toFixed(2) + '%' : '';
      ticks += '<line x1="' + PL + '" y1="' + y.toFixed(1) + '" x2="' + (W - PR) +
        '" y2="' + y.toFixed(1) + '" stroke="var(--line)" stroke-width="1" opacity="0.5"/>' +
        '<text x="' + (PL - 6) + '" y="' + (y + 4).toFixed(1) +
        '" text-anchor="end" font-size="11" fill="var(--ink3)">' + v.toFixed(2) + '</text>' +
        '<text x="' + (W - PR + 4) + '" y="' + (y + 4).toFixed(1) +
        '" text-anchor="start" font-size="11" fill="var(--ink4)">' + pctTxt + '</text>';
    }

    // ★ 时间刻度（首、中、末）★★ ★ ★
    let tlabels = '';
    const idxs = n > 2 ? [0, Math.floor((n - 1) / 2), n - 1] : [0, n - 1];
    for (const i of idxs) {
      const t = String(pts[i].time || '');
      const hhmm = t.length >= 5 ? t.slice(-5).replace(':', ':') : t;
      const anchor = i === 0 ? 'start' : (i === n - 1 ? 'end' : 'middle');
      tlabels += '<text x="' + xOf(i).toFixed(1) + '" y="' + (H - 8) +
        '" text-anchor="' + anchor + '" font-size="11" fill="var(--ink3)">' + hhmm + '</text>';
    }

    // ★ 当前点（最后一根）★★ ★ ★
    const lastClose = num(pts[n - 1].close);
    const lastX = xOf(n - 1), lastY = yOf(lastClose);
    const upClass = prevClose !== null ? (lastClose >= prevClose ? 'up' : 'down') : '';
    const curColor = upClass === 'up' ? 'var(--red-text)' :
      (upClass === 'down' ? 'var(--green-text)' : 'var(--ui-accent,#005BAC)');

    const svg =
      '<svg viewBox="0 0 ' + W + ' ' + H + '" class="intra-chart" preserveAspectRatio="none" ' +
      'style="height:260px;width:100%" role="img" aria-label="当天分时走势图">' +
      ticks + baseLine +
      '<path d="' + avgPath + '" fill="none" stroke="var(--amber,#E8A33D)" stroke-width="1.6"/>' +
      '<path d="' + pricePath + '" fill="none" stroke="' + curColor + '" stroke-width="1.8"/>' +
      '<circle cx="' + lastX.toFixed(1) + '" cy="' + lastY.toFixed(1) + '" r="3" fill="' + curColor + '"/>' +
      tlabels +
      '</svg>';

    const chg = prevClose !== null ? (lastClose - prevClose) : null;
    const chgPct = prevClose ? (chg / prevClose * 100) : null;

    let html = svg;
    html += '<div class="intra-legend">';
    html += '<span><i style="background:' + curColor + '"></i>价格</span>';
    html += '<span><i style="background:var(--amber,#E8A33D)"></i>均价（累计额/累计量）</span>';
    if (prevClose !== null) {
      html += '<span><i style="background:var(--ink4)"></i>昨收 ' + prevClose.toFixed(2) + '</span>';
    }
    html += '<span>最新 <b class="' + upClass + '">' + lastClose.toFixed(2) +
      (chgPct !== null ? ' (' + (chgPct >= 0 ? '+' : '') + chgPct.toFixed(2) + '%)' : '') +
      '</b></span>';
    html += '<span>' + n + ' 个数据点 · ' + (_data.source || '') + '</span>';
    html += '</div>';

    wrap.innerHTML = html;
    if (sub) {
      sub.textContent = (_data.date || '') + ' · ' + _period + ' 分钟 · ' + n + ' 点';
    }
  }

  /** ★ 切换周期 ★ */
  async function setIntraPeriod(p) {
    _period = String(p || '1');
    const sel = el('intraPeriod');
    if (sel) sel.value = _period;
    if (_code) await loadIntraday(_code, _period);
  }

  window.loadIntraday = loadIntraday;
  window.renderIntraday = renderIntraday;
  window.setIntraPeriod = setIntraPeriod;
})();
