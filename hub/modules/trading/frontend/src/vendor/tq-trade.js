/**
 * 💹 行内交易（v3.6.6）
 *
 * 虎哥需求：「虚拟仓甚至可以直接在持仓股上面进行操作买卖等，甚至支持条件单」
 *
 * 实现：
 *   · 持仓行右侧加「卖 / 条件」按钮 → 弹出交易面板
 *   · 交易面板支持：立即买入 / 立即卖出 / **条件单**（价格/涨跌幅触发）
 *   · 条件单挂在后台，命中自动成交
 */
(function () {
  const TQ = window.TQ = window.TQ || {};

  let _ctx = null;   // {code, name, price, quantity, mode}

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, c =>
      ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function money(v) {
    if (v == null) return '—';
    return '¥' + Number(v).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  // ==================== 弹窗 ====================
  function openTradeDialog(opt) {
    _ctx = Object.assign({
      mode: 'sell',          // buy | sell
      quantity: 100,
      price: null,
      condType: 'price_below',
      condValue: null,
    }, opt || {});

    const c = _ctx;
    const isBuy = c.mode === 'buy';
    const maxSell = c.quantity || 0;

    const box = document.createElement('div');
    box.className = 'tq-modal-mask';
    box.innerHTML = `
      <div class="tq-modal">
        <div class="tq-modal-h">
          <div class="tq-modal-t">${isBuy ? '<span class="tq-ico" data-ico="chart"></span> 买入' : '<span class="tq-ico" data-ico="chart"></span> 卖出'} ${esc(c.name || '')}
            <span class="sub">${esc(c.code || '')}</span></div>
          <button class="btn plain sm" onclick="closeTradeDialog()"><span class="tq-ico" data-ico="x"></span></button>
        </div>
        <div class="tq-modal-b">
          <div class="tq-tabs">
            <div class="tq-tab ${isBuy ? 'on' : ''}" onclick="switchTradeMode('buy')">立即买入</div>
            <div class="tq-tab ${!isBuy ? 'on' : ''}" onclick="switchTradeMode('sell')">立即卖出</div>
            <div class="tq-tab" onclick="switchTradeMode('cond')"><span class="tq-ico" data-ico="info"></span> 条件单</div>
          </div>

          <div id="tqBody"></div>
        </div>
      </div>`;
    document.body.appendChild(box);
    box.addEventListener('click', e => { if (e.target === box) closeTradeDialog(); });
    renderBody();
  }

  function closeTradeDialog() {
    const m = document.querySelector('.tq-modal-mask');
    if (m) m.remove();
    _ctx = null;
  }

  function switchTradeMode(mode) {
    if (!_ctx) return;
    _ctx.mode = mode;
    document.querySelectorAll('.tq-tabs .tq-tab').forEach((t, i) => {
      const modes = ['buy', 'sell', 'cond'];
      t.classList.toggle('on', modes[i] === mode);
    });
    renderBody();
  }

  function renderBody() {
    const c = _ctx;
    const el = document.getElementById('tqBody');
    if (!el || !c) return;
    const isBuy = c.mode === 'buy';
    const price = c.price || 0;
    const maxQty = c.quantity || 0;

    if (c.mode === 'cond') {
      el.innerHTML = `
        <div class="hint" style="margin-bottom:var(--sp-2)">
          条件单挂在后台监控，命中条件后自动生成委托并成交（每 15 秒扫描一次）。
        </div>
        <div class="fld"><label>方向</label>
          <div class="row">
            <label class="tq-radio"><input type="radio" name="cdir" value="buy" ${c.condDir === 'sell' ? '' : 'checked'} onchange="c.condDir='buy'"> <span class="tq-ico" data-ico="chart"></span> 买入（跌到某价自动买）</label>
            <label class="tq-radio"><input type="radio" name="cdir" value="sell" ${c.condDir === 'sell' ? 'checked' : ''} onchange="c.condDir='sell'"> <span class="tq-ico" data-ico="chart"></span> 卖出（涨到某价自动卖）</label>
          </div>
        </div>
        <div class="fld"><label>触发条件</label>
          <select class="inp" id="cdType" onchange="c.condType=this.value">
            <option value="price_below" ${c.condType === 'price_below' ? 'selected' : ''}>价格 ≤ X（跌破买入 / 止损）</option>
            <option value="price_above" ${c.condType === 'price_above' ? 'selected' : ''}>价格 ≥ X（突破买入 / 止盈）</option>
            <option value="change_down" ${c.condType === 'change_down' ? 'selected' : ''}>当日跌幅 ≥ N%（杀跌买入）</option>
            <option value="change_up" ${c.condType === 'change_up' ? 'selected' : ''}>当日涨幅 ≥ N%（冲高卖出）</option>
          </select>
        </div>
        <div class="fld"><label>触发值</label>
          <input class="inp" id="cdValue" type="number" step="0.01"
                 value="${c.condValue != null ? c.condValue : (price ? price.toFixed(2) : '')}"
                 oninput="c.condValue=this.value?+this.value:null">
          <div class="hint" id="cdHint"></div>
        </div>
        <div class="fld"><label>数量（股）</label>
          <input class="inp" id="cdQty" type="number" min="1" step="100" value="${c.quantity || 100}"
                 oninput="c.quantity=+this.value||0">
          ${c.quantity ? `<div class="hint">当前持仓 ${c.quantity} 股</div>` : ''}
        </div>
        <div class="fld"><label>触发后的委托价（留空=按触发价）</label>
          <input class="inp" id="cdLimit" type="number" step="0.01" placeholder="留空 = 市价触发">
        </div>
        <div class="row" style="margin-top:var(--sp-3)">
          <button class="btn" onclick="submitConditionalOrder()"><span class="tq-ico" data-ico="info"></span> 创建条件单</button>
          <button class="btn plain" onclick="closeTradeDialog()">取消</button>
        </div>`;
      updateCondHint();
      return;
    }

    // 立即买卖
    const amt = price * (c.quantity || 0);
    el.innerHTML = `
      <div class="tq-price-row">
        <div><div class="sub">现价</div><div class="tq-price">${price ? price.toFixed(2) : '—'}</div></div>
        <div><div class="sub">${isBuy ? '可用现金' : '可卖数量'}</div>
        <div class="tq-price">${isBuy ? '—' : maxQty}</div></div>
        <div><div class="sub">预估金额</div><div class="tq-price">${money(amt)}</div></div>
      </div>
      <div class="fld"><label>数量（股）</label>
        <input class="inp" id="tqQty" type="number" min="1" step="100"
               value="${c.quantity || 100}" oninput="c.quantity=+this.value||0;updateTradeAmount()">
        ${!isBuy && maxQty ? `<div class="hint">当前持仓 ${maxQty} 股
          <button class="btn plain xs" onclick="c.quantity=${maxQty};document.getElementById('tqQty').value=${maxQty};updateTradeAmount()">全部</button>
          <button class="btn plain xs" onclick="c.quantity=Math.floor(${maxQty}/2);document.getElementById('tqQty').value=Math.floor(${maxQty}/2);updateTradeAmount()">半仓</button>
        </div>` : ''}
      </div>
      <div class="fld"><label>委托价（留空 = 市价）</label>
        <input class="inp" id="tqPrice" type="number" step="0.01" placeholder="留空 = 市价单"
               value="${c.price || ''}" oninput="c.price=this.value?+this.value:null;updateTradeAmount()">
      </div>
      <div class="row" style="margin-top:var(--sp-3)">
        <button class="btn" onclick="submitImmediateOrder()">${isBuy ? '<span class="tq-ico" data-ico="chart"></span> 确认买入' : '<span class="tq-ico" data-ico="chart"></span> 确认卖出'}</button>
        <button class="btn plain" onclick="closeTradeDialog()">取消</button>
      </div>`;
    updateTradeAmount();
  }

  function updateTradeAmount() {
    const c = _ctx;
    if (!c) return;
    const el = document.querySelector('.tq-price-row');
    if (!el) return;
    const p = c.price || 0;
    const cells = el.querySelectorAll('.tq-price');
    if (cells.length >= 3) cells[2].textContent = money(p * (c.quantity || 0));
  }

  function updateCondHint() {
    const c = _ctx;
    const h = document.getElementById('cdHint');
    if (!h || !c) return;
    const v = c.condValue;
    if (v == null) { h.textContent = ''; return; }
    const price = c.price || 0;
    if (c.condType === 'price_below' && price) {
      h.textContent = `现价 ${price.toFixed(2)}，比触发价高 ${((price / v - 1) * 100).toFixed(1)}%`;
    } else if (c.condType === 'price_above' && price) {
      h.textContent = `现价 ${price.toFixed(2)}，比触发价低 ${((v / price - 1) * 100).toFixed(1)}%`;
    } else {
      h.textContent = `涨跌幅达到 ${v}% 时触发`;
    }
  }

  // ==================== 提交 ====================
  async function submitImmediateOrder() {
    const c = _ctx;
    if (!c) return;
    const qty = c.quantity || 0;
    if (qty <= 0) { alert('请输入数量'); return; }
    const btn = document.querySelector('.tq-modal-b .btn');
    if (btn) { btn.disabled = true; btn.textContent = '提交中…'; }
    try {
      const j = await api('/api/v1/trade/orders', {
        method: 'POST',
        body: JSON.stringify({
          stock_code: c.code,
          direction: c.mode,
          quantity: qty,
          price: c.price || null,
        }),
      });
      if (j.code === 0) {
        toast(j.message || '委托已提交', 'ok');
        closeTradeDialog();
        if (window.refreshPosPanel) refreshPosPanel();
        loadOrders(); loadPositions('virtual');
      } else {
        alert('提交失败：' + (j.message || ''));
      }
    } catch (e) {
      alert('提交失败：' + (e.message || e));
    } finally {
      const b2 = document.querySelector('.tq-modal-b .btn');
      if (b2) { b2.disabled = false; }
    }
  }

  async function submitConditionalOrder() {
    const c = _ctx;
    if (!c) return;
    const qty = c.quantity || 0;
    const cv = c.condValue;
    if (qty <= 0) { alert('请输入数量'); return; }
    if (cv == null) { alert('请输入触发值'); return; }
    const limitEl = document.getElementById('cdLimit');
    const limit = limitEl && limitEl.value ? +limitEl.value : null;
    try {
      const j = await api('/api/v1/conditional-orders/', {
        method: 'POST',
        body: JSON.stringify({
          stock_code: c.code,
          stock_name: c.name,
          direction: c.condDir || 'buy',
          quantity: qty,
          condition_type: c.condType,
          trigger_value: cv,
          limit_price: limit,
          expires_days: 30,
        }),
      });
      if (j.code === 0) {
        toast('条件单已创建，后台监控中', 'ok');
        closeTradeDialog();
        if (window.loadConditionalOrders) loadConditionalOrders();
      } else {
        alert('创建失败：' + (j.message || ''));
      }
    } catch (e) {
      alert('创建失败：' + (e.message || e));
    }
  }

  // ==================== 条件单列表 ====================
  async function loadConditionalOrders() {
    const box = document.getElementById('condOrderBox');
    if (!box) return;
    try {
      const j = await api('/api/v1/conditional-orders/');
      if (j.code !== 0) { box.innerHTML = `<div class="empty sm">${esc(j.message || '加载失败')}</div>`; return; }
      const items = (j.data || {}).items || [];
      if (!items.length) {
        box.innerHTML = '<div class="empty sm"><div class="empty-ico"><span class="tq-ico" data-ico="info"></span></div>暂无条件单<br><span class="sub">在虚拟仓持仓行点「条件」即可创建</span></div>';
        return;
      }
      box.innerHTML = `<div class="scroll"><table>
        <thead><tr><th>标的</th><th>方向</th><th class="num">数量</th><th>触发条件</th>
          <th>状态</th><th class="num">触发价</th><th>操作</th></tr></thead>
        <tbody>${items.map(o => `<tr>
          <td class="code">${esc(o.stock_name)}<div class="sub2">${esc(o.stock_code)}</div></td>
          <td><span class="bdg ${o.direction === 'buy' ? 'n' : 'h'}">${o.direction === 'buy' ? '买入' : '卖出'}</span></td>
          <td class="num">${o.quantity}</td>
          <td class="sub">${esc(o.condition_label)}</td>
          <td><span class="bdg ${o.status === 'pending' ? 'n' : (o.status === 'triggered' ? 'b' : 'g')}">${esc(o.status_label)}</span></td>
          <td class="num">${o.triggered_price != null ? o.triggered_price.toFixed(2) : '—'}</td>
          <td>${o.status === 'pending' ? `<button class="btn danger sm" onclick="cancelConditionalOrder(${o.id})">撤销</button>` : '<span class="flat">—</span>'}</td>
        </tr>`).join('')}</tbody></table></div>`;
    } catch (e) {
      box.innerHTML = '<div class="empty sm">加载失败</div>';
    }
  }

  async function cancelConditionalOrder(id) {
    if (!confirm('确认撤销这条条件单？')) return;
    const j = await api(`/api/v1/conditional-orders/${id}`, { method: 'DELETE' });
    if (j.code === 0) { toast(j.message || '已撤销', 'ok'); loadConditionalOrders(); }
    else toast(j.message || '撤销失败', 'err');
  }

  // ==================== 对外 API ====================
  /** 从持仓行打开交易弹窗 */
  function openTrade(code, name, price, quantity, mode) {
    openTradeDialog({
      code, name, price, quantity,
      mode: mode || 'sell',
      condDir: mode === 'buy' ? 'buy' : 'sell',
    });
  }

  /** 打开条件单弹窗 */
  function openCondition(code, name, price, quantity) {
    openTradeDialog({
      code, name, price, quantity,
      mode: 'cond',
      condDir: 'sell',
      condType: 'price_above',
    });
  }

  window.openTradeDialog = openTradeDialog;
  window.openTrade = openTrade;
  window.openCondition = openCondition;
  window.closeTradeDialog = closeTradeDialog;
  window.switchTradeMode = switchTradeMode;
  window.submitImmediateOrder = submitImmediateOrder;
  window.submitConditionalOrder = submitConditionalOrder;
  window.updateTradeAmount = updateTradeAmount;
  window.updateCondHint = updateCondHint;
  window.loadConditionalOrders = loadConditionalOrders;
  window.cancelConditionalOrder = cancelConditionalOrder;
})();
