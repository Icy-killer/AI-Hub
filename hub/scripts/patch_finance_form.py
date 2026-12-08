import pathlib

p = pathlib.Path('/Users/jiahu/AI-Hub/hub/modules/finance/web/app.js')
s = p.read_text(encoding="utf-8")

# ══════════════════════════════════════════════════════════════
# ★ 2026-12-03：收支录入大幅简化
# 用户反馈：「最关键的是整个收支录入的逻辑很复杂」
#
# 改前：收入 6 个字段全问（来源/金额/成员/性质/月份/备注）
#       支出 6 个字段全问（分类/金额/项目/成员/类型/日期）
#       → 每次记一笔都要做 6 个决定，其中大部分是**默认值**
#
# 改后：**3 个必填 + 高级项折叠**
#   · 收入：金额 / 来源 / 备注  ← 其它自动带出
#   · 支出：金额 / 分类 / 项目  ← 其它自动带出
#   · 「归属成员」「收入性质」「类型」「月份/日期」→ 收进「更多选项」
#   · 自动记忆上次选择（成员/性质/类型），下次直接带出
# ══════════════════════════════════════════════════════════════

old = """function openLedgerForm(kind) {
  const members = (S.summary && S.summary.members) || [];
  const cats = (S.meta && S.meta.budget_order) || EXPENSE_CATS;
  const m = ledgerMonth();
  const showInc = kind === 'income' || kind === 'both';
  const showExp = kind === 'expense' || kind === 'both';

  let fields = '';
  if (kind === 'both') {
    fields += `<div class="field full"><label class="field-label">这是 *</label>
      <select class="select" id="lgKind">
        <option value="income">收入</option>
        <option value="expense">支出</option>
      </select></div>`;
  }
  if (showInc) {
    fields += `<div class="field"><label class="field-label">收入来源 *</label>
      <select class="select" id="lgSource">
        ${INCOME_SOURCES.map(x => `<option>${x}</option>`).join('')}
      </select></div>
      <div class="field"><label class="field-label">金额 *</label>
        <input class="input" id="lgAmt" type="number" step="0.01" placeholder="0"></div>
      <div class="field"><label class="field-label">归属成员</label>
        <select class="select" id="lgMem"><option value="">—</option>
          ${members.map(x => `<option value="${x.id}">${esc(x.name)}</option>`).join('')}</select></div>
      <div class="field"><label class="field-label">收入性质</label>
        <select class="select" id="lgStable">
          <option value="1">稳定收入（工资等每月固定）</option>
          <option value="0">浮动收入（副业/奖金/收益）</option>
        </select>
        <div class="field-hint">稳定收入决定预算基数的可靠度。</div></div>
      <div class="field full"><label class="field-label">月份</label>
        <input class="input" id="lgMonth" value="${esc(m)}" placeholder="YYYY-MM">
        <div class="field-hint">默认当前月份；补记往月可以改这里。</div></div>
      <div class="field full"><label class="field-label">备注</label>
        <input class="input" id="lgNote" placeholder="例：12 月工资 / 稿费 / 基金分红"></div>`;
  }
  if (showExp) {
    fields += `<div class="field"><label class="field-label">支出分类 *</label>
      <select class="select" id="lgCat">${cats.map(c => `<option>${esc(c)}</option>`).join('')}</select></div>
      <div class="field"><label class="field-label">金额 *</label>
        <input class="input" id="lgAmtE" type="number" step="0.01" placeholder="0"></div>
      <div class="field"><label class="field-label">项目</label>
        <input class="input" id="lgItem" placeholder="例：超市买菜 / 物业费"></div>
      <div class="field"><label class="field-label">归属成员</label>
        <select class="select" id="lgMemE"><option value="">—</option>
          ${members.map(x => `<option value="${x.id}">${esc(x.name)}</option>`).join('')}</select></div>
      <div class="field full"><label class="field-label">类型</label>
        <select class="select" id="lgType">
          <option value="necessary">必要支出</option><option value="optional">可选支出</option></select></div>
      <div class="field full"><label class="field-label">日期</label>
        <input class="input" id="lgDate" type="date" value="${esc(m)}-01"></div>`;
  }

  openModal(kind === 'income' ? '记一笔收入' : kind === 'expense' ? '记一笔支出' : '记一笔',
    `<div class="form-grid">${fields}</div>`,
    `<button class="btn" data-act="close">取消</button>
     <button class="btn primary" data-act="lg-save">保存</button>`);"""

new = """/* ★ 2026-12-03：记住上次的选择（成员/性质/类型）—— 少做重复决定 */
const LG_PREF_KEY = 'fin.lastPrefs';
function _lgPrefs() {
  try {
    const v = JSON.parse(localStorage.getItem(LG_PREF_KEY) || '{}');
    return (v && typeof v === 'object') ? v : {};
  } catch (e) { return {}; }
}
function _lgSavePrefs(p) {
  try { localStorage.setItem(LG_PREF_KEY, JSON.stringify(p || {})); } catch (e) { /* ignore */ }
}

/* 记住上次选过的「来源/分类」→ 下次直接选中同一个 */
function _lgLastSource() {
  const p = _lgPrefs();
  return (p.src && INCOME_SOURCES.includes(p.src)) ? p.src : '工资';
}
function _lgLastCat() {
  const p = _lgPrefs();
  const cats = (S.meta && S.meta.budget_order) || EXPENSE_CATS;
  return (p.cat && cats.includes(p.cat)) ? p.cat : cats[0];
}

function openLedgerForm(kind) {
  const members = (S.summary && S.summary.members) || [];
  const cats = (S.meta && S.meta.budget_order) || EXPENSE_CATS;
  const m = ledgerMonth();
  const showInc = kind === 'income' || kind === 'both';
  const showExp = kind === 'expense' || kind === 'both';
  const pref = _lgPrefs();
  // ★ 默认成员：优先上次选的 → 家庭主成员 → 第一个
  const defMem = (pref.mem && members.some(x => String(x.id) === String(pref.mem)))
    ? pref.mem : ((members.find(x => x.is_primary) || members[0] || {}).id || '');

  let fields = '';
  if (kind === 'both') {
    fields += `<div class="field full"><label class="field-label">这是 *</label>
      <select class="select" id="lgKind">
        <option value="income">收入</option>
        <option value="expense">支出</option>
      </select></div>`;
  }
  if (showInc) {
    // ★ 顺序调整：**金额放第一个**（最常填），来源第二个
    fields += `<div class="field"><label class="field-label">金额 *</label>
        <input class="input lg-amount" id="lgAmt" type="number" step="0.01" inputmode="decimal" placeholder="0.00" autocomplete="off"></div>
      <div class="field"><label class="field-label">收入来源 *</label>
      <select class="select" id="lgSource">
        ${INCOME_SOURCES.map(x => `<option${x === _lgLastSource() ? ' selected' : ''}>${x}</option>`).join('')}
      </select></div>
      <div class="field full"><label class="field-label">备注</label>
        <input class="input" id="lgNote" placeholder="例：12 月工资" autocomplete="off"></div>
      <details class="lg-more" id="lgMoreInc">
        <summary class="lg-more-sum">更多选项（成员 · 性质 · 月份）</summary>
        <div class="form-grid lg-more-grid">
          <div class="field"><label class="field-label">归属成员</label>
            <select class="select" id="lgMem"><option value="">—</option>
              ${members.map(x => `<option value="${x.id}"${String(x.id) === String(defMem) ? ' selected' : ''}>${esc(x.name)}</option>`).join('')}</select></div>
          <div class="field"><label class="field-label">收入性质</label>
            <select class="select" id="lgStable">
              <option value="1"${pref.stable !== '0' ? ' selected' : ''}>稳定收入（工资等每月固定）</option>
              <option value="0"${pref.stable === '0' ? ' selected' : ''}>浮动收入（副业/奖金/收益）</option>
            </select>
            <div class="field-hint">稳定收入决定预算基数的可靠度。</div></div>
          <div class="field full"><label class="field-label">月份</label>
            <input class="input" id="lgMonth" value="${esc(m)}" placeholder="YYYY-MM" autocomplete="off">
            <div class="field-hint">默认当前月份；补记往月可以改这里。</div></div>
        </div>
      </details>`;
  }
  if (showExp) {
    fields += `<div class="field"><label class="field-label">金额 *</label>
        <input class="input lg-amount" id="lgAmtE" type="number" step="0.01" inputmode="decimal" placeholder="0.00" autocomplete="off"></div>
      <div class="field"><label class="field-label">支出分类 *</label>
      <select class="select" id="lgCat">${cats.map(c => `<option${c === _lgLastCat() ? ' selected' : ''}>${esc(c)}</option>`).join('')}</select></div>
      <div class="field full"><label class="field-label">项目</label>
        <input class="input" id="lgItem" placeholder="例：超市买菜" autocomplete="off"></div>
      <details class="lg-more" id="lgMoreExp">
        <summary class="lg-more-sum">更多选项（成员 · 类型 · 日期）</summary>
        <div class="form-grid lg-more-grid">
          <div class="field"><label class="field-label">归属成员</label>
            <select class="select" id="lgMemE"><option value="">—</option>
              ${members.map(x => `<option value="${x.id}"${String(x.id) === String(defMem) ? ' selected' : ''}>${esc(x.name)}</option>`).join('')}</select></div>
          <div class="field full"><label class="field-label">类型</label>
            <select class="select" id="lgType">
              <option value="necessary"${pref.type !== 'optional' ? ' selected' : ''}>必要支出</option>
              <option value="optional"${pref.type === 'optional' ? ' selected' : ''}>可选支出</option></select></div>
          <div class="field full"><label class="field-label">日期</label>
            <input class="input" id="lgDate" type="date" value="${esc(m)}-01"></div>
        </div>
      </details>`;
  }

  openModal(kind === 'income' ? '记一笔收入' : kind === 'expense' ? '记一笔支出' : '记一笔',
    `<div class="form-grid lg-form">${fields}</div>`,
    `<button class="btn" data-act="close">取消</button>
     <button class="btn primary" data-act="lg-save">保存</button>`);"""
assert old in s
s = s.replace(old, new)

p.write_text(s, encoding="utf-8")
print("✅ 录入表单已简化（3 必填 + 高级折叠 + 记住上次）")
