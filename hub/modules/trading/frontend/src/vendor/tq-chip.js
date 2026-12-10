/* ============================================================
   筹码动态 · 行业判断（2026-12-10）
   —— 深度研判页的新增区块
   —— 数据：/api/v1/chip-panel/{code}
   ============================================================ */

function chipPct(v) {
  if (v === null || v === undefined || isNaN(v)) return "—";
  return (Number(v) * 100).toFixed(1) + "%";
}

function chipNum(v) {
  if (v === null || v === undefined || isNaN(v)) return "—";
  return Number(v).toFixed(2);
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
    var d = await TQ.api("/api/v1/chip-panel/" + encodeURIComponent(code));
    renderDeepChip(d, code);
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

  /* ② 动态判断 */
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

  /* ③ 成本分布 */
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

  /* ④ 数据出处与免责 */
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

function chipKpi(label, value, sub) {
  return '<div class="kpi"><div class="kpi-l">' + esc(label) + '</div>' +
    '<div class="kpi-v">' + esc(value) + '</div>' +
    '<div class="kpi-s">' + esc(sub || "") + '</div></div>';
}
