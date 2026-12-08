/* ============================================================
 * ★★ 2026-12-06 · 出差视图 + 票务录入（★ 用户第 6 条）
 * ------------------------------------------------------------
 * 「对有可能出差的行程，还要单独罗列出来，
 *   结合目的地天气，进行着装建议，行程建议；
 *   未来我还可以输入机票、高铁等信息」
 *
 * ★ 设计原则（★ 与全站一致）：
 *   · 纯扁平 + 素白（★ 无拟物/光晕/渐变/重投影/毛玻璃）
 *   · 零 emoji（★ 图标走 iconSvg）
 *   · 明暗双主题（★ 只用 --ui-* 文字令牌，★ 不用 --ui-border）
 * ============================================================ */

const TRIP_VIEWS = {
  trips: '出差行程',
  tickets: '票务管理',
  dedupe: '去重合并',
};

/* ---------- 工具 ---------- */
function tripIco(k, size = 16) {
  return (window.iconSvg ? iconSvg(k, size) : '');
}

function fmtDay(s) {
  if (!s) return '—';
  const d = String(s).slice(0, 10);
  const t = d.split('-');
  return t.length === 3 ? `${t[1]}/${t[2]}` : d;
}

function tripWeekday(s) {
  if (!s) return '';
  const d = new Date(String(s).slice(0, 10) + 'T00:00:00');
  if (isNaN(d.getTime())) return '';
  return WEEK_CN[d.getDay()];
}

async function loadTrips() {
  const r = await api('/api/trips?days_ahead=45&with_weather=1');
  S.trips = r && r.trips ? r.trips : [];
  return S.trips;
}

/* ============================================================
 * 出差视图
 * ============================================================ */
async function renderTrips() {
  await loadTrips();
  const list = S.trips || [];
  if (!list.length) {
    return `<div class="trip-empty">
      <div class="trip-empty-ico">${tripIco('suitcase', 30)}</div>
      <div class="trip-empty-t">近 45 天没有识别到出差行程</div>
      <div class="trip-empty-d">
        多日行程、目的地与常驻城市不同、或标题含「出差 / 航班 / 高铁 / 酒店」时会被自动识别。<br>
        也可以到「票务管理」手动录入机票或高铁票，系统会自动挂到对应行程。
      </div>
    </div>`;
  }
  return `<div class="trips-wrap">
    <div class="trips-note">
      ${tripIco('info', 14)}
      <span>以下行程按「出差」特征自动识别（多日 / 异地 / 票务 / 关键词）。天气来自 open-meteo 实测数据。</span>
    </div>
    ${list.map(tripCard).join('')}
  </div>`;
}

function tripCard(t) {
  const wx = t.weather || {};
  const days = wx.days || [];
  const first = days[0] || {};
  const last = days[days.length - 1] || {};
  const tmin = days.length ? Math.min(...days.map(d => Number(d.tmin ?? 99))) : null;
  const tmax = days.length ? Math.max(...days.map(d => Number(d.tmax ?? -99))) : null;
  const rain = days.some(d => Number(d.pop || 0) >= 40);
  const tickets = t.tickets || [];
  const dress = t.dress_advice || t.dress || '';
  const guide = t.guide_advice || t.guide || '';
  const kind = t.kind || 'trip';

  const wxLine = days.length
    ? `${Math.round(tmin)}~${Math.round(tmax)}℃`
      + (rain ? ' · 有雨' : '')
      + (first.desc ? ` · ${first.desc}` : '')
    : '（未取到预报）';

  return `<div class="trip-card">
    <div class="trip-head">
      <div class="trip-dest">
        <span class="trip-ico">${tripIco(kind === 'flight' ? 'plane' : 'suitcase', 18)}</span>
        <span class="trip-city">${esc(t.dest || '未识别目的地')}</span>
      </div>
      <div class="trip-when">
        <span class="trip-date">${fmtDay(t.start)} – ${fmtDay(t.end)}</span>
        <span class="trip-days">${t.days || 1} 天</span>
      </div>
    </div>

    <div class="trip-tags">
      <span class="trip-tag">${tripIco('weather', 13)} ${esc(wxLine)}</span>
      ${t.detect_reason ? `<span class="trip-tag soft">${esc(t.detect_reason)}</span>` : ''}
      ${(t.event_ids || []).length ? `<span class="trip-tag soft">${tripIco('calendar', 13)} 关联 ${(t.event_ids || []).length} 个日程</span>` : ''}
      ${tickets.length ? `<span class="trip-tag soft">${tripIco('ticket', 13)} ${tickets.length} 张票</span>` : ''}
    </div>

    ${days.length ? `<div class="trip-days-strip">
      ${days.slice(0, 10).map(d => `<div class="trip-day">
        <div class="td-w">${tripWeekday(d.date)}</div>
        <div class="td-d">${fmtDay(d.date)}</div>
        <div class="td-t">${Math.round(Number(d.tmin ?? 0))}° / ${Math.round(Number(d.tmax ?? 0))}°</div>
        <div class="td-s">${esc(d.desc || '')}</div>
      </div>`).join('')}
    </div>` : ''}

    ${tickets.length ? `<div class="trip-tickets">
      ${tickets.map(tk => `<div class="trip-tk">
        <span class="tk-ico">${tripIco(tk.kind === 'train' ? 'car' : 'plane', 14)}</span>
        <span class="tk-code">${esc(tk.number || '—')}</span>
        <span class="tk-route">${esc(tk.from_station || '')}${tk.from_station && tk.to_station ? ' → ' : ''}${esc(tk.to_station || '')}</span>
        <span class="tk-time">${esc((tk.date || '') + ' ' + (tk.dep_time || '')).trim()}</span>
      </div>`).join('')}
    </div>` : ''}

    ${dress ? `<div class="trip-advice">
      <div class="ta-h">${tripIco('sparkles', 14)} 着装与行程建议 <span class="ta-badge">AI 建议</span></div>
      <div class="ta-b">${esc(dress).replace(/\n/g, '<br>')}</div>
    </div>` : `<button class="trip-ask" onclick="askTripAdvice('${esc(t.dest || '')}','${esc(t.start || '')}','${esc(t.end || '')}')">
      ${tripIco('sparkles', 14)} 生成着装与行程建议
    </button>`}

    ${guide ? `<div class="trip-advice">
      <div class="ta-h">${tripIco('map', 14)} 交通衔接攻略 <span class="ta-badge">AI 建议</span></div>
      <div class="ta-b">${esc(guide).replace(/\n/g, '<br>')}</div>
    </div>` : ''}
  </div>`;
}

async function askTripAdvice(dest, start, end) {
  if (!dest) { toast('缺少目的地', 'err'); return; }
  toast('正在生成建议…');
  try {
    const r = await api('/api/trips/advice', {
      method: 'POST',
      body: { dest, start, end, kind: 'dress' },
    });
    if (!r || !r.content) { toast('没生成出内容', 'err'); return; }
    S.trips = S.trips || [];
    const t = S.trips.find(x => (x.dest || '') === dest);
    if (t) t.dress_advice = r.content;
    render();
    toast('建议已生成', 'ok');
  } catch (e) {
    toast('生成失败：' + e.message, 'err');
  }
}

/* ============================================================
 * 票务管理
 * ============================================================ */
async function renderTickets() {
  let items = [];
  try {
    const r = await api('/api/tickets');
    items = (r && r.items) || [];
  } catch (e) { /* 无 */ }
  S.tickets = items;

  return `<div class="tk-wrap">
    <div class="tk-form">
      <div class="tk-form-h">${tripIco('plus', 15)} 录入票务</div>
      <div class="tk-form-grid">
        <label class="tk-f"><span>类型</span>
          <select id="tkKind">
            <option value="flight">机票</option>
            <option value="train">高铁</option>
          </select>
        </label>
        <label class="tk-f"><span>航班 / 车次</span><input id="tkCode" placeholder="如 MU5102 / G1234"></label>
        <label class="tk-f"><span>承运</span><input id="tkCarrier" placeholder="航空公司 / 铁路"></label>
        <label class="tk-f"><span>出发地</span><input id="tkFrom" placeholder="城市"></label>
        <label class="tk-f"><span>到达地</span><input id="tkTo" placeholder="城市"></label>
        <label class="tk-f"><span>出发时间</span><input id="tkDep" type="datetime-local"></label>
        <label class="tk-f"><span>到达时间</span><input id="tkArr" type="datetime-local"></label>
        <label class="tk-f"><span>座位</span><input id="tkSeat" placeholder="如 12A / 05车12F"></label>
        <label class="tk-f"><span>关联行程 ID</span><input id="tkEvent" placeholder="可留空"></label>
        <label class="tk-f wide"><span>备注</span><input id="tkNote" placeholder="选填"></label>
      </div>
      <div class="tk-form-act">
        <button class="btn pri" onclick="saveTicket()">${tripIco('check', 14)} 保存票务</button>
        <span class="tk-hint">保存后会自动挂到对应目的地行程，并可生成交通衔接攻略。</span>
      </div>
    </div>

    <div class="tk-list-h">${tripIco('ticket', 15)} 已录票务 <span class="tk-n">${items.length}</span></div>
    ${items.length ? `<div class="tk-list">${items.map(tkRow).join('')}</div>`
      : `<div class="tk-empty">还没有票务记录</div>`}
  </div>`;
}

function tkRow(tk) {
  return `<div class="tk-row">
    <span class="tk-r-ico">${tripIco(tk.kind === 'train' ? 'car' : 'plane', 16)}</span>
    <div class="tk-r-main">
      <div class="tk-r-code">${esc(tk.number || '—')}<span class="tk-r-carrier">${esc(tk.carrier || '')}</span></div>
      <div class="tk-r-route">${esc(tk.from_station || '—')} ${tripIco('arrow', 12)} ${esc(tk.to_station || '—')}</div>
    </div>
    <div class="tk-r-time">
      <div>${esc((tk.date || '') + ' ' + (tk.dep_time || '')).trim()}</div>
      <div class="tk-r-arrive">${esc((tk.date || '') + ' ' + (tk.arr_time || '')).trim()}</div>
    </div>
    <div class="tk-r-seat">${esc(tk.seat || '')}</div>
    <button class="btn ghost sm" title="生成落地攻略" onclick="askTicketGuide(${tk.id})">${tripIco('map', 13)} 攻略</button>
    <button class="tk-r-del" title="删除" onclick="delTicket(${tk.id})">${tripIco('trash', 14)}</button>
  </div>`;
}

/* ★ 票务 → 落地攻略（AI，结合目的地真实天气；标「AI 建议」） */
async function askTicketGuide(id) {
  const tk = (S.tickets || []).find(x => Number(x.id) === Number(id));
  if (!tk) { toast('找不到这张票', 'err'); return; }
  const dest = String(tk.dest_city || tk.to_station || '').trim();
  if (!dest) { toast('票上没填到达地，认不出目的地', 'err'); return; }
  toast('正在结合天气生成攻略…');
  try {
    const r = await api('/api/trips/advice', {
      method: 'POST',
      body: { dest, start: tk.date || '', end: tk.date || '', kind: 'guide',
              ticket_id: Number(tk.id), force: false },
    });
    if (!r || !r.content) { toast('没生成出内容', 'err'); return; }
    /* 挂到对应出差卡上（按目的地匹配） */
    const trips = (S.trips && S.trips.length) ? S.trips : await loadTrips();
    const t = (trips || []).find(x => String(x.dest || '') === dest
      || String(x.dest || '') && dest.indexOf(String(x.dest)) >= 0);
    if (t) t.guide_advice = r.content;
    toast('攻略已生成' + (t ? '' : '（没匹配到出差卡，去出差视图看）'), 'ok');
    render();
  } catch (e) {
    toast('攻略失败：' + e.message, 'err');
  }
}

async function saveTicket() {
  const dep = $('#tkDep').value || '';   /* ★ datetime-local → "YYYY-MM-DDTHH:MM" */
  const arr = $('#tkArr').value || '';
  const body = {
    kind: $('#tkKind').value,
    number: $('#tkCode').value.trim(),
    carrier: $('#tkCarrier').value.trim(),
    from_station: $('#tkFrom').value.trim(),
    to_station: $('#tkTo').value.trim(),
    date: dep.slice(0, 10),
    dep_time: dep.slice(11, 16),
    arr_time: arr.slice(11, 16),
    dest_city: $('#tkTo').value.trim(),
    seat: $('#tkSeat').value.trim(),
    event_id: Number($('#tkEvent').value || 0),
    note: $('#tkNote').value.trim(),
  };
  if (!body.number && !body.from_station) { toast('至少填航班/车次或出发地', 'err'); return; }
  try {
    await api('/api/tickets', { method: 'POST', body });
    toast('已保存', 'ok');
    render();
  } catch (e) {
    toast('保存失败：' + e.message, 'err');
  }
}

async function delTicket(id) {
  if (!confirm('删除这张票务？')) return;
  try {
    await api('/api/tickets/' + id, { method: 'DELETE' });
    toast('已删除', 'ok');
    render();
  } catch (e) {
    toast('删除失败：' + e.message, 'err');
  }
}

/* ============================================================
 * 去重合并（★ 可查看 + 可撤销）
 * ============================================================ */
async function renderDedupe() {
  let items = [];
  try {
    const r = await api('/api/dedupe/merges?limit=80');
    items = (r && r.items) || [];
  } catch (e) { /* 无 */ }
  S.merges = items;

  return `<div class="dd-wrap">
    <div class="dd-h">
      ${tripIco('layers', 15)} 合并记录 <span class="dd-n">${items.length}</span>
      <button class="btn ghost sm" onclick="scanDup()">${tripIco('search', 13)} 扫描全库重复</button>
      <button class="btn pri sm" onclick="applyDup()">${tripIco('check', 13)} 合并疑似重复</button>
    </div>
    <div class="dd-note">
      写入前会把新信息与已有日程比对（标题相似 + 时间重叠 + 人员地点线索）。
      判定为同一件事的**合并成一条**，来源全部保留；<b>误判可在这里撤销</b>。
      「合并疑似重复」对<b>存量数据</b>跑一遍扫描并真的合并 —— 每条都留记录、都可撤销。
    </div>
    ${items.length ? `<div class="dd-list">${items.map(ddRow).join('')}</div>`
      : `<div class="tk-empty">还没有合并记录</div>`}
  </div>`;
}

function ddRow(m) {
  const undone = m.status === 'undone';
  return `<div class="dd-row${undone ? ' undone' : ''}">
    <div class="dd-main">
      <div class="dd-title">${esc(m.dup_title || m.kept_title || '—')}</div>
      <div class="dd-kept">合并进：${esc(m.kept_title || '—')} <span class="dd-score">${Number(m.score || 0).toFixed(2)}</span></div>
      <div class="dd-why">${esc(m.reason || '')}</div>
    </div>
    ${undone ? '<span class="dd-state">已撤销</span>'
      : `<button class="dd-undo" onclick="undoMerge(${m.id})">${tripIco('refresh', 13)} 撤销</button>`}
  </div>`;
}

async function undoMerge(id) {
  if (!confirm('撤销这次合并？被合并的内容会作为一条独立日程插回。')) return;
  try {
    await api('/api/dedupe/merges/' + id + '/undo', { method: 'POST' });
    toast('已撤销', 'ok');
    render();
  } catch (e) {
    toast('撤销失败：' + e.message, 'err');
  }
}

async function scanDup() {
  toast('扫描中…');
  try {
    const r = await api('/api/dedupe/scan', { method: 'POST', body: { limit: 800 } });
    toast('发现 ' + ((r && r.count) || 0) + ' 组疑似重复', 'ok');
    render();
  } catch (e) {
    toast('扫描失败：' + e.message, 'err');
  }
}

/* ★ 存量去重：扫描 → 真的合并（每条写 merges 记录，可撤销） */
async function applyDup() {
  if (!confirm('扫描全库并把疑似重复合并成一条？每条都会留记录，可在下方撤销。')) return;
  toast('扫描并合并中…');
  try {
    const r = await api('/api/dedupe/apply', { method: 'POST', body: { limit: 800 } });
    toast(`扫出 ${r.scanned || 0} 组，合并 ${r.merged || 0} 条${r.skipped ? `（${r.skipped} 条此前已合并）` : ''}`, 'ok');
    render();
  } catch (e) {
    toast('合并失败：' + e.message, 'err');
  }
}

window.renderTrips = renderTrips;
window.renderTickets = renderTickets;
window.renderDedupe = renderDedupe;
window.askTripAdvice = askTripAdvice;
window.askTicketGuide = askTicketGuide;
window.saveTicket = saveTicket;
window.delTicket = delTicket;
window.undoMerge = undoMerge;
window.scanDup = scanDup;
window.applyDup = applyDup;
