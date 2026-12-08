#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""在 lottery 前端加「★ 四项统计分布指标回测」区块。

★★ 关键设计（★ 用户诉求）：
   - ★ **中奖概率类**与**统计分布类**必须**分开呈现**
   - ★ 中奖概率类：**固定写「不可提升（数学期望恒为负）」**
   - ★ 统计分布类：★ 给真实的「改前 / 改后 / 随机基线 / 显著性」
   - ★ **零 emoji**（★ 用 iconSvg + 纯文字标签）
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "hub" / "modules" / "lottery" / "web" / "app.js"


def main() -> int:
    src = JS.read_text(encoding="utf-8")

    # ── 1) 拉新接口 ──
    old = """  const [cov, wf] = await Promise.all([
    api('/api/lottery/coverage?target=2000'),
    api(`/api/lottery/walkforward?game=${encodeURIComponent(S.game)}`),
  ]);
  S.coverage = cov;
  S.wf = wf;"""
    new = """  const [cov, wf, mb] = await Promise.all([
    api('/api/lottery/coverage?target=2000'),
    api(`/api/lottery/walkforward?game=${encodeURIComponent(S.game)}`),
    api(`/api/lottery/metrics-backtest?game=${encodeURIComponent(S.game)}`)
      .catch(e => ({ ok: false, message: String(e && e.message || e) })),
  ]);
  S.coverage = cov;
  S.wf = wf;
  S.mb = mb;"""
    assert old in src, "拉取锚点没找到"
    src = src.replace(old, new, 1)

    # ── 2) 渲染新卡片 ──
    anchor = """      <div class="disclaim mt12"><strong>诚实声明：</strong>${esc(wf.honesty_note || '')}</div>
    </div>
  `;
}"""
    block = """      <div class="disclaim mt12"><strong>诚实声明：</strong>${esc(wf.honesty_note || '')}</div>
    </div>

    ${renderMetricsBacktest(mb)}
  `;
}

// ================================================================
// ★★ 四项统计分布指标回测（2026-12-07）
// —— ★ 「中奖概率类」与「统计分布类」**分开呈现**（★ 用户诉求）
// ================================================================
function renderMetricsBacktest(mb) {
  if (!mb || !mb.ok) {
    const why = (mb && mb.message) || '★ 回测数据不足';
    return `<div class="card mt12">
      <div class="section" style="margin-top:0">
        <div class="section-title">四项统计分布指标 · 独立回测</div>
        <div class="section-desc">和值 / 区间 / 奇偶 / 连号 —— 各自单独评估</div>
      </div>
      <div class="empty">${esc(why)}</div>
    </div>`;
  }
  const d = mb.data || {};
  const prob = mb.probability || {};

  const metricRow = (m) => {
    const better = m.improved;
    const sig = m.significant;
    const cls = sig ? 'green' : (better ? 'orange' : '');
    const deltaTxt = (m.delta > 0 ? '+' : '') + (typeof m.delta === 'number'
      ? (Math.abs(m.delta) < 1 ? m.delta.toFixed(4) : m.delta.toFixed(3)) : m.delta);
    return `<tr>
      <td><strong>${esc(m.label)}</strong><br><span class="fs11 muted">${esc(m.desc || '')}</span></td>
      <td class="mono">${fmtMetric(m.before)}</td>
      <td class="mono">${fmtMetric(m.after)}</td>
      <td class="mono ${better ? 'z-pos' : 'z-neg'}">${deltaTxt}</td>
      <td class="mono fs11">${fmtMetric(m.uniform_baseline)}</td>
      <td class="mono fs11">${(m.random_min ?? 0).toFixed(3)} ~ ${(m.random_max ?? 0).toFixed(3)}</td>
      <td>${cls ? `<span class="tag ${cls}">${sig ? '显著' : (better ? '有改善' : '没走强')}</span>`
                 : '<span class="tag">没走强</span>'}</td>
    </tr>`;
  };

  const metrics = (mb.metrics || []).map(metricRow).join('');
  const aux = (mb.aux_metrics || []).map(metricRow).join('');

  const probRows = (prob.metrics || []).map(m => `
    <tr>
      <td>${esc(m.label)}</td>
      <td><span class="tag">不可提升</span></td>
      <td class="fs11 muted">${esc(m.note || '')}</td>
    </tr>`).join('');

  return `<div class="card mt12">
    <div class="section" style="margin-top:0">
      <div class="section-title">四项统计分布指标 · 独立回测 · ${esc(mb.game_name || '')}</div>
      <div class="section-desc">训练 ${d.train_periods || 0} 期（${esc((d.train_range || []).join(' → '))}）→ 验证 ${d.valid_periods || 0} 期（${esc((d.valid_range || []).join(' → '))}）· 历史窗口 ${d.window || 0} 期</div>
    </div>

    <div class="section-title" style="margin-top:16px">★ 可改进：统计分布类指标</div>
    <div class="section-desc">${esc((mb.distribution_note || ''))}</div>
    <table class="v5-table" style="width:100%">
      <thead><tr>
        <th>指标</th><th>修改前</th><th>修改后</th><th>变化</th>
        <th>均匀基线</th><th>随机基线区间</th><th>判定</th>
      </tr></thead>
      <tbody>${metrics || '<tr><td colspan="7" class="muted">无数据</td></tr>'}</tbody>
    </table>
    ${aux ? `<div class="section-title" style="margin-top:16px">辅助口径：平均错号数（★ 更连续、★ 更容易看出细微差异）</div>
    <table class="v5-table" style="width:100%">
      <thead><tr>
        <th>指标</th><th>修改前</th><th>修改后</th><th>变化</th>
        <th>均匀基线</th><th>随机基线区间</th><th>判定</th>
      </tr></thead>
      <tbody>${aux}</tbody>
    </table>` : ''}
    <div class="disclaim mt12"><strong>结论：</strong>${esc((mb.summary || {}).verdict || '')}</div>
    ${(mb.summary || {}).aux_verdict ? `<div class="disclaim mt12">${esc(mb.summary.aux_verdict)}</div>` : ''}
  </div>

  <div class="card mt12">
    <div class="section" style="margin-top:0">
      <div class="section-title">★ 不可改进：中奖概率类指标</div>
      <div class="section-desc">${esc(prob.reason || '')}</div>
    </div>
    <table class="v5-table" style="width:100%">
      <thead><tr><th>指标</th><th>能否提升</th><th>说明</th></tr></thead>
      <tbody>${probRows}</tbody>
    </table>
    <div class="disclaim mt12"><strong>结论：</strong>${esc(prob.verdict || '')}</div>
    <div class="disclaim mt12">★ 本页所有数字都来自真实抓取的开奖记录（★ 源：中彩网 / 体彩官网 / 500彩票网），
      ★ **不生成任何假期号**。★ 统计分布类指标只反映「算法有没有算错」，
      ★ ★ **不改变中奖概率**。</div>
  </div>`;
}

function fmtMetric(v) {
  if (v === null || v === undefined) return '—';
  const n = Number(v);
  if (!isFinite(n)) return '—';
  if (Math.abs(n) >= 1000) return n.toFixed(0);
  if (Math.abs(n) >= 1) return n.toFixed(3);
  return n.toFixed(5);
}"""
    assert anchor in src, "渲染锚点没找到"
    src = src.replace(anchor, block, 1)

    JS.write_text(src, encoding="utf-8")
    print(f"== 已修改 {JS.relative_to(ROOT)} ==")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
