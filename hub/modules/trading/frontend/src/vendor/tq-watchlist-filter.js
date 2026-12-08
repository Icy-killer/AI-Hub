/**
 * 🎯 股池多维筛选器（v3.6.6）
 *
 * 虎哥需求：
 *   「自选股股池里面行业很明确，但是不同行业之间区隔导致整体筛选挑战和难度很大，
 *     需要有新的方法」
 *
 * 问题诊断：102 只股票、30+ 个行业，按行业分组看没问题，
 *   但要回答「AI 算力链上有哪些票」「今天跌超 3% 的有哪些」这类问题，
 *   光靠分组滚动根本没法筛。
 *
 * 解法（四个维度叠加）：
 *   ① **主题聚合** —— 把 30+ 个细分行业归成 8 大主题（AI算力 / 消费 / 医药 /
 *      周期资源 / 新能源 / 金融地产 / 制造 / 其他）→ 先按主题粗筛，再按行业细筛
 *   ② **行业多选** —— 勾选任意多个行业，OR 关系
 *   ③ **涨跌幅区间** —— 只看涨 / 只看跌 / 跌幅超 N%
 *   ④ **排序** —— 按涨跌幅 / 市值 / 技术分排
 */
(function () {
  const TQ = window.TQ = window.TQ || {};

  // ===== 主题映射（细分行业 → 大主题）=====
  const THEMES = {
    'AI算力/半导体': ['半导体', '消费电子', '光学光电子', '电子元件', '元件', '光学镜头',
      '通信设备', '计算机设备', 'IT服务', '软件服务', '资讯科技器材', '互联网', '专用设备',
      '机器人', '电子', '通信服务', '通信设备', 'AI算力', '互联网服务', '软件开发'],
    '新能源/电力': ['电网设备', '电力', '光伏设备', '风电设备', '电池', '能源金属',
      '电力设备', '电机', '照明', '电力'],
    '医药医疗': ['医疗器械', '化学制药', '生物制品', '中药', '医药商业', '医疗服务',
      '动物保健', '药品及生物科技', '医疗研发外包'],
    '消费': ['白酒', '非白酒', '食品饮料', '食品加工', '饮料乳品', '白色家电', '家庭电器及用品',
      '家电零部件', '专业零售', '养殖业', '农牧饲渔', '化妆品', '旅游', '物流', '纺织',
      '服装', '家居用品', '包装', '塑料', '商业百货', '酒店餐饮', '教育'],
    '金融地产': ['银行', '保险', '证券', '房地产开发', '房屋建设', '地产', '多元金融'],
    '周期资源': ['煤炭开采', '石油石化', '有色', '工业金属', '化学制品', '化学原料',
      '普钢', '建筑材料', '农化制品', '贵金属', '小金属', '钢铁', '采掘'],
    '汽车': ['乘用车', '汽车零部件', '汽车服务', '商用车'],
    '军工': ['航空装备', '军工电子', '航天', '航海装备', '地面兵装'],
    '基建公用': ['建筑装饰', '铁路公路', '基础建设', '公用事业', '环保', '装修建材'],
    '金融/其他': ['银行', '保险', '证券', '房地产开发', '多元金融', '综合', '贸易',
      '一般零售', '专业服务', '人力资源', '旅游及景区', '酒店餐饮', '餐饮', '教育'],
  };

  /** 细分行业 → 大主题 */
  function themeOf(industry) {
    if (!industry) return '未分类';
    for (const [theme, kws] of Object.entries(THEMES)) {
      for (const kw of kws) {
        if (industry.includes(kw)) return theme;
      }
    }
    return '其他';
  }

  // ===== 状态 =====
  const _f = {
    themes: new Set(),      // 选中的主题
    industries: new Set(),  // 选中的细分行业
    move: 'all',           // all | up | down | up3 | down3
    sort: 'default',       // default | chg | mv | name
    keyword: '',
  };

  let _all = [];           // 全量原始数据

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, c =>
      ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  // ===== 筛选 =====
  function filtered() {
    let list = _all.slice();
    if (_f.themes.size) {
      list = list.filter(x => _f.themes.has(themeOf(x.industry)));
    }
    if (_f.industries.size) {
      list = list.filter(x => _f.industries.has(x.industry || '未分类'));
    }
    if (_f.move === 'up') list = list.filter(x => (x.change_pct || 0) > 0);
    else if (_f.move === 'down') list = list.filter(x => (x.change_pct || 0) < 0);
    else if (_f.move === 'up3') list = list.filter(x => (x.change_pct || 0) >= 3);
    else if (_f.move === 'down3') list = list.filter(x => (x.change_pct || 0) <= -3);
    if (_f.keyword) {
      const k = _f.keyword.toUpperCase();
      list = list.filter(x =>
        (x.stock_code || '').toUpperCase().includes(k) ||
        (x.stock_name || '').toUpperCase().includes(k));
    }
    if (_f.sort === 'chg') list.sort((a, b) => (b.change_pct || 0) - (a.change_pct || 0));
    else if (_f.sort === 'mv') list.sort((a, b) => (b.market_value || 0) - (a.market_value || 0));
    else if (_f.sort === 'name') list.sort((a, b) => (a.stock_name || '').localeCompare(b.stock_name || ''));
    return list;
  }

  // ===== 渲染筛选条 =====
  function renderFilterBar() {
    const box = document.getElementById('wlFilterBar');
    if (!box) return;

    // 统计各主题 / 行业的数量
    const themeCnt = {};
    const indCnt = {};
    _all.forEach(x => {
      const t = themeOf(x.industry);
      themeCnt[t] = (themeCnt[t] || 0) + 1;
      const i = x.industry || '未分类';
      indCnt[i] = (indCnt[i] || 0) + 1;
    });
    const themes = Object.entries(themeCnt).sort((a, b) => b[1] - a[1]);
    const inds = Object.entries(indCnt).sort((a, b) => b[1] - a[1]);

    const moveOpts = [
      ['all', '全部'], ['up', '仅看涨'], ['down', '仅看跌'],
      ['up3', '涨超3%'], ['down3', '跌超3%'],
    ];
    const sortOpts = [
      ['default', '默认（行业分组）'], ['chg', '按涨跌幅'], ['mv', '按市值'], ['name', '按名称'],
    ];

    box.innerHTML = `
      <div class="wl-filter-row">
        <span class="wl-filter-l"><span class="tq-ico" data-ico="target"></span> 主题</span>
        <div class="wl-chips">
          ${themes.map(([t, n]) => `
            <span class="wl-chip ${_f.themes.has(t) ? 'on' : ''}" onclick="toggleWlTheme('${esc(t)}')">
              ${esc(t)}<i>${n}</i></span>`).join('')}
        </div>
      </div>
      <div class="wl-filter-row">
        <span class="wl-filter-l"><span class="tq-ico" data-ico="package"></span> 行业</span>
        <div class="wl-industry-box" id="wlIndustryBox">
          <div class="wl-chips" id="wlIndustryChips">
            ${( _wlIndExpanded ? inds : _wlTopIndustries(inds) ).map(([i, n]) => `
              <span class="wl-chip sm ${_f.industries.has(i) ? 'on' : ''}" onclick="toggleWlIndustry('${esc(i)}')">
                ${esc(i)}<i>${n}</i></span>`).join('')}
          </div>
          ${inds.length > 18 ? `<span class="wl-industry-toggle" onclick="toggleWlIndustryExpand()">${_wlIndExpanded ? '收起 ▴' : `展开全部 ${inds.length} 个 ▾`}</span>` : ''}
        </div>
      </div>
      <div class="wl-filter-row">
        <span class="wl-filter-l"><span class="tq-ico" data-ico="chart"></span> 涨跌</span>
        <select class="inp" style="width:auto;height:28px;font-size:var(--fs-12)" onchange="setWlMove(this.value)">
          ${moveOpts.map(([v, l]) => `<option value="${v}" ${_f.move === v ? 'selected' : ''}>${l}</option>`).join('')}
        </select>
        <span class="wl-filter-l"><span class="tq-ico" data-ico="swap"></span> 排序</span>
        <select class="inp" style="width:auto;height:28px;font-size:var(--fs-12)" onchange="setWlSort(this.value)">
          ${sortOpts.map(([v, l]) => `<option value="${v}" ${_f.sort === v ? 'selected' : ''}>${l}</option>`).join('')}
        </select>
        <input class="inp" id="wlKw" placeholder="搜索代码/名称" style="width:130px;height:28px;font-size:var(--fs-12)"
               oninput="setWlKeyword(this.value)" value="${esc(_f.keyword)}">
        <button class="btn plain sm" onclick="resetWlFilter()">清空筛选</button>
        <span class="wl-filter-stat" id="wlFilterStat"></span>
      </div>`;
    updateStat();
  }

  // ★ v3.6.7 收起态显示哪些行业：
  //   前 18 个（按股票数降序）+ **已选中的行业永远显示**（否则选了第 30 个行业，
  //   chip 消失但筛选还生效 → 用户会以为没选上）
  function _wlTopIndustries(inds) {
    const top = inds.slice(0, 18);
    if (!_f.industries.size) return top;
    const shown = new Set(top.map(x => x[0]));
    const extra = inds.filter(([i]) => _f.industries.has(i) && !shown.has(i));
    return top.concat(extra);
  }

  // ★ v3.6.7 行业区展开/收起
  //   ★ 63 个行业一次全渲染 → 一行放不下 → 硬切一半（原来 max-height:64px 的坑）
  //   现在：收起态只渲染**前 18 个**（按股票数降序，最常用）→ 整齐一行，不裁切
  //        展开态渲染全部 → 完整多行显示，不裁切
  let _wlIndExpanded = false;
  function toggleWlIndustryExpand() {
    _wlIndExpanded = !_wlIndExpanded;
    renderFilterBar();    // 重新渲染筛选条（保持当前筛选状态）
    applyFilter();        // 重新应用筛选
  }

  function updateStat() {
    const el = document.getElementById('wlFilterStat');
    if (!el) return;
    const n = filtered().length;
    const total = _all.length;
    const active = _f.themes.size + _f.industries.size + (_f.move !== 'all' ? 1 : 0) + (_f.sort !== 'default' ? 1 : 0) + (_f.keyword ? 1 : 0);
    el.innerHTML = active
      ? `<b>${n}</b> / ${total} 只（${active} 个筛选条件）`
      : `${total} 只`;
  }

  // ===== 交互 =====
  function toggleWlTheme(t) {
    if (_f.themes.has(t)) _f.themes.delete(t); else _f.themes.add(t);
    // 选主题时清掉行业筛选（避免双重限制导致空结果）
    if (_f.themes.size) _f.industries.clear();
    renderFilterBar();
    applyFilter();
  }

  function toggleWlIndustry(i) {
    if (_f.industries.has(i)) _f.industries.delete(i); else _f.industries.add(i);
    if (_f.industries.size) _f.themes.clear();
    renderFilterBar();
    applyFilter();
  }

  function setWlMove(v) { _f.move = v; updateStat(); applyFilter(); }
  function setWlSort(v) { _f.sort = v; updateStat(); applyFilter(); }
  function setWlKeyword(v) { _f.keyword = v.trim(); updateStat(); applyFilter(); }

  function resetWlFilter() {
    _f.themes.clear(); _f.industries.clear();
    _f.move = 'all'; _f.sort = 'default'; _f.keyword = '';
    renderFilterBar();
    applyFilter();
  }

  /** 把筛选结果应用到表格 */
  function applyFilter() {
    const list = filtered();
    // 复用 TBL 的渲染（watchlist 表）
    if (window.TBL && TBL.wl && typeof TBL.wl.setData === 'function') {
      TBL.wl.setData(list, 'ok');
    }
    const cnt = document.getElementById('wCount');
    if (cnt) cnt.textContent = `${list.length} 只`;
  }

  /** 载入全量数据（由 loadWatchlist 调用） */
  function setData(items) {
    _all = (items || []).map(x => Object.assign({}, x, {
      industry: x.industry || '',
    }));
    renderFilterBar();
  }

  window.wlFilter = { setData, themeOf, applyFilter, resetWlFilter };
  window.toggleWlTheme = toggleWlTheme;
  window.toggleWlIndustry = toggleWlIndustry;
  window.setWlMove = setWlMove;
  window.setWlSort = setWlSort;
  window.setWlKeyword = setWlKeyword;
  window.resetWlFilter = resetWlFilter;
  // ★ v3.6.7 展开/收起按钮是 inline onclick → 必须导出到 window
  //   （踩过：函数定义了但没导出 → 点按钮毫无反应）
  window.toggleWlIndustryExpand = toggleWlIndustryExpand;
})();
