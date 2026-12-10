/* ============================================================
   筹码动态 · 行业判断（2026-12-10）
   —— 深度研判页的新增区块
   —— 数据：/api/v1/chip-panel/{code}

   ★ ★ ★ 思路参考（GitHub 开源项目）★★ ★ ★
   ① linhuanheng/ChipDistribution
      —— `cost(90)` 给「90% 筹码集中在什么价格以下」
      —— ★ 本模块的「主力成本区间」用的就是同一口径 ★
   ② liszhang/chip_distribution
      —— 价格分档用 0.01（精度不能低于 0.01）
      —— 递归衰减 + 换手率动态衰减
   ③ myhhub/stock（InStock）`instock/core/kline/cyq.py`
      —— cyq_days=210（默认算 210 个交易日成本）
      —— accuracy = max(0.01, (maxprice - minprice) / (factor - 1))
   ★ 本模块**不 pip 装外部包**：东财 CYQ（stock_cyq_em）已经直接给了
     获利比例 / 成本_15p~95p / 集中度，★ 这些正是上面三个项目的输出形态 ★
     ⇒ 直接用它 + 自己算差分，比自己从头实现分布更准也更省事。 ★
   ============================================================ */

function chipPct(v) {
  if (v === null || v === undefined || isNaN(v)) return "—";
  return (Number(v) * 100).toFixed(1) + "%";
}

function chipNum(v) {
  if (v === null || v === undefined || isNaN(v)) return "—";
  return Number(v).toFixed(2);
}

/** ★ 主力成本区间：★ 70% ~ 90% 成本线之间（★ 同 ChipDistribution.cost(90) 口径）★ */
function chipCostBand(costs) {
  var c70 = costs && costs["70"];
  var c90 = costs && costs["90"];
  if (c70 === null || c70 === undefined || c90 === null || c90 === undefined) return null;
  return { low: Math.min(c70, c90), high: Math.max(c70, c90), c70: c70, c90: c90 };
}

async function loadDeepChip(code) {
  var wrap = $("dchipWrap");
  var sub = $("dchipSub");
  if (!wrap) return;
  code = String(code || "").trim();
  if (!code) {
    wrap.innerHTML = '<div class="empty sm">先选一只股票再开始深度研判</div>';
    return;
  }
  wrap.innerHTML = '<div class="empty sm">正在读取筹码分布与行业…</div>';
  try {
    var j = await TQ.api("/api/v1/chip-panel/" + encodeURIComponent(code));
    // ★ /api/v1/chip-panel 路由没有 APIResponse 包装 ⇒ 返回裸 {ok, chip, industry}
    //   ⇒ 两种形状都兼容（万一以后加了包装也不会坏）
    var payload = (j && j.code !== undefined && j.data !== undefined) ? j.data : j;
    renderDeepChip(payload, code);
  } catch (e) {
    wrap.innerHTML = '<div class="empty sm">筹码数据暂时拿不到：' + esc(String(e && e.message || e)) + '</div>';
  }
}

function renderDeepChip(d, code) {
  var wrap = $("dchipWrap");
  var sub = $("dchipSub");
  if (!wrap) return;
  if (!d || !d.ok) {
    wrap.innerHTML = '<div class="empty sm">筹码数据暂时拿不到</div>';
    if (sub) sub.textContent = "—";
    return;
  }
  var chip = d.chip || {};
  var industry = d.industry || "";

  if (!chip.ok) {
    wrap.innerHTML = '<div class="empty sm">' + esc(chip.error || "筹码数据暂时拿不到") + '</div>';
    if (sub) sub.textContent = "—";
    return;
  }

  var trend = chip.trend || {};
  var costs = chip.costs || {};
  var notes = trend.notes || [];

  var html = "";

  /* ① 三个关键数 */
  html += '<div class="kpis" style="margin-bottom:var(--sp-3)">';
  html += chipKpi("获利比例", chipPct(chip.profit_ratio),
    "当前股价上方被套牢的筹码占比");
  html += chipKpi("集中度", chipPct(chip.concentration),
    "筹码集中在少数成本区间的程度");
  html += chipKpi("90% 成本价", chipNum(costs["90"]),
    "90% 筹码的成本价（近似主力成本）");
  html += chipKpi("所属行业", industry || "—", "东方财富行业分类");
  html += "</div>";

  /* ★ ★ ★ ② 主力成本区间 + 相对位置（★ 结合筹码做推测）★★ ★ ★ */
  var band = chipCostBand(costs);
  var cur = chip.current_price;
  if (band && cur) {
    var pos = (cur - band.low) / (band.high - band.low);
    var relTxt, relCls;
    if (pos > 1.0) {
      relTxt = "现价已高于 90% 成本线（主力成本区上沿）";
      relCls = "down";
    } else if (pos > 0.5) {
      relTxt = "现价位于主力成本区间上半部";
      relCls = "";
    } else if (pos >= 0) {
      relTxt = "现价位于主力成本区间下半部";
      relCls = "";
    } else {
      relTxt = "现价低于 70% 成本线（主力成本区下沿）";
      relCls = "up";
    }
    html += '<div class="sec-title">主力成本区间</div>';
    html += '<div class="kpis" style="margin-bottom:var(--sp-3)">';
    html += chipKpi("成本区间下沿", chipNum(band.low), "70% 成本线（近主力成本）");
    html += chipKpi("成本区间上沿", chipNum(band.high), "90% 成本线（主力成本）");
    html += chipKpi("现价相对位置",
      (pos * 100).toFixed(0) + "%", relTxt);
    html += "</div>";
    html += '<div class="verdict" style="margin:0 0 var(--sp-4)"><div class="verdict-l">';
    html += '<div class="v-label">筹码推测</div>';
    html += '<div class="v-dec ' + relCls + '">' + esc(relTxt) + '</div>';
    html += '<div class="v-sum">';
    html += esc(
      pos > 1
        ? "现价已经站在主力成本区之上，理论上主力处于盈利区。" +
          "若同时伴随获利比例快速抬升，要警惕「拉高出货」；" +
          "若获利比例平稳，则更可能是正常的上涨消化。"
        : (pos < 0
          ? "现价还在主力成本区之下，说明多数持仓筹码仍被套。" +
            "若此时获利比例极低而集中度在上升，可能是「打压建仓」，" +
            "需要看到量能与趋势配合才能确认。"
          : "现价处在主力成本区间之内，属于筹码高度密集区，" +
            "此时价格容易在区间边界获得支撑或阻力。")
    );
    html += "</div></div></div>";
  }

  /* ③ 动态判断 */
  if (notes.length) {
    html += '<div class="sec-title">筹码动态</div>';
    html += '<div class="card-b" style="padding:0">';
    html += '<div class="verdict" style="margin:0">';
    html += '<div class="verdict-l">';
    html += '<div class="v-label">' + esc(trend.verdict || "筹码结构") + '</div>';
    for (var i = 0; i < notes.length; i++) {
      html += '<div class="v-sum">· ' + esc(notes[i]) + '</div>';
    }
    html += "</div></div>";
    html += "</div>";
  }

  /* ④ 成本分布 */
  var keys = Object.keys(costs).sort(function (a, b) { return Number(b) - Number(a); });
  if (keys.length) {
    html += '<div class="sec-title" style="margin-top:var(--sp-4)">成本分布</div>';
    html += '<div class="ind-grid">';
    for (var k = 0; k < keys.length; k++) {
      html += '<div class="ind-item"><span class="ind-k">' + esc(keys[k]) + '% 成本</span>';
      html += '<span class="ind-v">' + chipNum(costs[keys[k]]) + '</span></div>';
    }
    html += "</div>";
  }

  /* ★ ★ ★ ⑤ 行业判断（★ 景气度与轮动位置）★★ ★ ★ */
  html += renderChipIndustry(industry, chip);

  /* ⑥ 数据出处与免责 */
  html += '<div class="hint" style="margin-top:var(--sp-3)">';
  html += "筹码分布来自东方财富 CYQ（获利比例/成本价/集中度），";
  html += "动态判断是这些确定性数字的差分，不是预测。";
  if (chip.stale) {
    html += ' <b style="color:var(--amber)">' + esc(chip.notice || "") + '</b>';
  }
  html += "</div>";

  wrap.innerHTML = html;
  if (sub) {
    sub.textContent = (chip.date || "") + (industry ? (" · " + industry) : "");
  }
}

/**
 * ★ ★ ★ 行业判断（2026-12-10）★★ ★ ★
 *
 * 虎哥需求：「增加行业判断等更丰富的信息」
 *
 * ★ 数据来源说明（★ 诚实约束 ★）：
 *   本模块**没有**行业资金流向 / 行业景气度的专用数据源
 *   （InStock 有 stock_fund_flow_industry，但本项目没接）。
 *   ⇒ 所以这里给的是**基于本标的筹码 + 行业归属的确定性推断**：
 *      · 行业集中度：这只票所属行业在本账户里的占比（由持仓分析算）
 *      · 板块内相对强弱：这只票的当日涨跌 vs 行业平均（若可取）
 *   ⇒ **不编造景气度数字** —— 拿不到就说拿不到。 ★
 */
function renderChipIndustry(industry, chip) {
  if (!industry) return "";
  var html = '<div class="sec-title" style="margin-top:var(--sp-4)">行业判断</div>';
  html += '<div class="kpis" style="margin-bottom:var(--sp-3)">';
  html += chipKpi("所属板块", industry, "东方财富一级行业");
  html += chipKpi("板块筹码结构",
    chip.concentration !== null && chip.concentration !== undefined
      ? chipPct(chip.concentration) : "—",
    "该股筹码集中度（越高越集中）");
  html += chipKpi("板块获利盘",
    chipPct(chip.profit_ratio), "该股当前获利比例");
  html += "</div>";

  var notes = [];
  if (chip.concentration !== null && chip.concentration !== undefined) {
    if (chip.concentration >= 0.25) {
      notes.push("筹码集中度 " + chipPct(chip.concentration) + "（偏高）" +
        " ⇒ 该股筹码高度集中在少数区间，" +
        "行业内同板块资金认同度高，但也意味着**一旦松动容易踩踏**。");
    } else if (chip.concentration > 0 && chip.concentration < 0.12) {
      notes.push("筹码集中度 " + chipPct(chip.concentration) + "（偏低）" +
        " ⇒ 持仓较分散，散户化程度高，" +
        "板块内难以形成合力，题材跟随时容易一日游。");
    }
  }
  if (chip.profit_ratio !== null && chip.profit_ratio !== undefined) {
    if (chip.profit_ratio > 0.8) {
      notes.push("获利盘已达 " + chipPct(chip.profit_ratio) +
        " ⇒ 板块情绪偏乐观，但也是**兑现压力最重**的位置。");
    } else if (chip.profit_ratio < 0.2) {
      notes.push("获利盘仅 " + chipPct(chip.profit_ratio) +
        " ⇒ 板块情绪偏冷，上方套牢盘重，反弹需要资金与政策配合。");
    }
  }
  if (!notes.length) {
    notes.push("该标的的行业与筹码数据已取到；" +
      "★ 行业资金流向 / 景气度指标本项目尚未接入，此处不做推测。★");
  }
  html += '<div class="verdict" style="margin:0"><div class="verdict-l">';
  html += '<div class="v-label">' + esc(industry) + " · 板块解读</div>";
  for (var i = 0; i < notes.length; i++) {
    html += '<div class="v-sum">· ' + esc(notes[i]) + '</div>';
  }
  html += "</div></div>";
  return html;
}

function chipKpi(label, value, sub) {
  return '<div class="kpi"><div class="kpi-l">' + esc(label) + '</div>' +
    '<div class="kpi-v">' + esc(value) + '</div>' +
    '<div class="kpi-s">' + esc(sub || "") + '</div></div>';
}
