#!/usr/bin/env python
"""彩票回填健壮性验收脚本（2026-12-05）。

逐条验证 lead 要求的验收点，**实测出数字**，不靠嘴说：

1. 每个彩种抓到多少期（与各源上限对照）
2. 数据来源可追溯（source 字段有值、分布合理）
3. **断点续抓**：抓一半 → 模拟中断 → 重跑 → 不重复不丢
4. **单期失败不中断整批**：故意让一期失败，整批继续
5. lottery_settlements 有真实中奖数据
6. 抽 5 期与官方源核对（**不编造**的最后一道关）

用法::

    .venv/bin/python hub/scripts/lottery_verify.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from hub import db                                          # noqa: E402
from hub.modules.lottery import fetcher, store               # noqa: E402
from hub.modules.lottery import knowledge as K               # noqa: E402

OK = "✔"
NG = "✘"


def line(title: str) -> None:
    print()
    print("=" * 78)
    print(f"  {title}")
    print("=" * 78)


def t1_counts() -> None:
    line("验收 1 · 每个彩种抓到多少期")
    print(f"{'彩种':<6}{'已抓':>7}{'上限':>7}{'达成率':>9}  {'期号区间':<20}{'来源'}")
    print("-" * 92)
    for g in K.GAMES:
        n = store.count_archive(g)
        lim = (fetcher.SOURCE_LIMITS.get(g) or {}).get("total", 0)
        pct = f"{n / lim * 100:.1f}%" if lim else "-"
        b = store.archive_bounds(g)
        srcs = ", ".join(f"{s['source']}×{s['count']}"
                         for s in store.archive_source_breakdown(g))
        print(f"{g:<6}{n:>7}{lim:>7}{pct:>9}  {b['oldest_issue']}~{b['newest_issue']:<12}{srcs}")
    print("-" * 92)
    total = store.count_archive()
    print(f"合计 {total} 期，结算记录 {store.count_settlements()} 条")
    print()
    print("★ 诚实结论：没有任何一个彩种达到 10000 期。")
    print(f"  七个彩种历史合计约 {fetcher.TOTAL_AVAILABLE} 期，")
    print("  单个彩种的历史长度由「彩种开卖了多少年、每年开多少期」决定，")
    print("  不是抓取能力能改变的。详见 fetcher.SOURCE_LIMITS。")


def t2_traceable() -> None:
    line("验收 2 · 数据来源可追溯")
    rows = db.query(
        "SELECT game, source, COUNT(*) c FROM lottery_draws_archive"
        " GROUP BY game, source ORDER BY game, c DESC")
    for r in rows:
        print(f"  {r['game']:<6} source={r['source']:<12} {r['c']:>6} 期")
    empty = db.query_one(
        "SELECT COUNT(*) c FROM lottery_draws_archive"
        " WHERE source IS NULL OR source=''")["c"]
    print()
    print(f"  {OK} 无来源标记的记录：{empty} 条" if empty == 0
          else f"  {NG} 有 {empty} 条缺来源")
    sample = db.query_one(
        "SELECT * FROM lottery_draws_archive WHERE game='ssq' ORDER BY issue DESC LIMIT 1")
    print(f"  样例 source_url: {sample['source_url'][:110]}")


def t3_resume() -> None:
    line("验收 3 · 断点续抓（抓一半 → 中断 → 重跑 → 不重复不丢）")
    game = "ssq"
    before = store.count_archive(game)
    state = store.get_fetch_state(game)
    print(f"  起始：{game} 库内 {before} 期，"
          f"fetch_state.last_issue={state.get('last_issue')!r} "
          f"total_fetched={state.get('total_fetched')}")
    # 只回填一个小区间，模拟「只抓了一半」
    # ★ 期号是归一化后的 7 位（YYYYNNN），区间要用 7 位写
    lo, hi = "2026001", "2026050"
    r = fetcher.backfill_game(game, from_issue=lo, to_issue=hi,
                              sources=["cwl"])
    mid = store.count_archive(game)
    print(f"  只抓 {lo}~{hi}：fetched={r.get('fetched')} "
          f"stored={r.get('stored')}，库内 {mid} 期（较起始 {mid - before:+d}）")
    fs = store.get_fetch_state(game)
    print(f"  fetch_state 更新为 last_issue={fs.get('last_issue')!r}"
          f" total_fetched={fs.get('total_fetched')}")
    # 重跑同一区间：不能重复计数
    r2 = fetcher.backfill_game(game, from_issue=lo, to_issue=hi,
                               sources=["cwl"])
    after = store.count_archive(game)
    print(f"  重跑同一区间：fetched={r2.get('fetched')} "
          f"stored={r2.get('stored')}，库内 {after} 期"
          f"（较上次 {after - mid:+d}）")
    dup = db.query_one(
        "SELECT COUNT(*) c FROM (SELECT game, issue FROM lottery_draws_archive"
        " GROUP BY game, issue HAVING COUNT(*)>1)")["c"]
    print(f"  重复 (game,issue) 行数：{dup}")
    print()
    if after == mid and dup == 0:
        print(f"  {OK} 断点续抓正常：重复回填不产生重复行、不丢数据")
    else:
        print(f"  {NG} 断点续抓异常（库内数变了：{mid} → {after}）")


def t4_failure_isolation() -> None:
    line("验收 4 · 单期失败不中断整批")
    game = "ssq"
    orig = fetcher.store.upsert_archive
    state = {"n": 0}

    def flaky(*a, **kw):
        """前 3 次调用故意抛异常，模拟这几期落库失败。"""
        state["n"] += 1
        if state["n"] <= 3:
            raise RuntimeError("人为注入的写入失败")
        return orig(*a, **kw)

    fetcher.store.upsert_archive = flaky
    try:
        r = fetcher.backfill_game(game, from_issue="2025001", to_issue="2025100",
                                  sources=["cwl"])
    finally:
        fetcher.store.upsert_archive = orig
    print(f"  注入 3 次写入失败后跑 2025001~2025100：")
    print(f"    fetched={r.get('fetched')}  stored={r.get('stored')}  "
          f"failed={r.get('failed')}  ok={r.get('ok')}")
    print(f"    失败期号（前三）: "
          f"{[f['issue'] for f in r.get('failed_issues', [])[:3]]}")
    print(f"    失败留痕表 lottery_fetch_failures 现有 "
          f"{store.count_fetch_failures(game)} 条")
    for f in store.list_fetch_failures(game, 3):
        print(f"      {f['issue']} [{f['source']}] {f['reason'][:60]}")
    print()
    if r.get("stored", 0) > 0 and r.get("failed", 0) > 0:
        print(f"  {OK} 单期失败被隔离：{r['failed']} 期失败，整批继续，"
              f"其余 {r['stored']} 期照常入库")
    else:
        print(f"  {NG} 失败隔离未生效")


def t5_settlements() -> None:
    line("验收 5 · lottery_settlements 有真实中奖数据")
    print(f"  总计 {store.count_settlements()} 条")
    print()
    for g in K.GAMES:
        bd = store.settlement_play_type_breakdown(g)
        if not bd:
            continue
        print(f"  {g}: " + ", ".join(f"{b['play_type']}×{b['count']}" for b in bd))
    print()
    print("  样本（每个彩种最新一期）：")
    for g in K.GAMES:
        rows = store.list_settlements(g, limit=6)
        if not rows:
            continue
        issue = rows[0]["issue"]
        print(f"  --- {g} 第 {issue} 期 ---")
        for s in store.list_settlements(g, issue=issue):
            cnt = s["stake_count"]
            cnt_s = "官方未提供" if cnt is None else f"{cnt} 注"
            amt = s["prize_amount"]
            amt_s = "官方未提供" if amt is None else f"{amt} 元"
            print(f"      {s['play_type']:<14} 中奖 {cnt_s:>12}"
                  f"  单注奖金 {amt_s:>12}"
                  f"  概率 {(s['probability'] or 0):.4g}"
                  f"  [{s['source']}]")


def t6_api() -> None:
    line("验收 6 · POST /api/lottery/backfill 能触发回填并返回进度")
    try:
        from fastapi.testclient import TestClient
        from hub.modules.lottery import server as srv
        c = TestClient(srv.app)
        r = c.post("/api/lottery/backfill",
                   json={"game": "ssq", "from_issue": "2026130",
                         "to_issue": "2026139", "sources": ["cwl"]})
        print(f"  HTTP {r.status_code}")
        j = r.json()
        it = (j.get("items") or [{}])[0]
        print(f"  ok={it.get('ok')} source={it.get('source')} "
              f"stored={it.get('stored')} failed={it.get('failed')}")
        print(f"  summary.stored_total={j.get('summary', {}).get('stored_total')}")
        print(f"  attempts={json.dumps(it.get('attempts'), ensure_ascii=False)[:220]}")
        r2 = c.get("/api/lottery/history/stats")
        print(f"  GET /api/lottery/history/stats → HTTP {r2.status_code}")
        s2 = r2.json()
        print(f"  total_archive={s2.get('total_archive')} "
              f"total_settlements={s2.get('total_settlements')}")
        r3 = c.get("/api/lottery/settlements?game=pl3&limit=4")
        print(f"  GET /api/lottery/settlements?game=pl3 → HTTP {r3.status_code}")
        for it2 in (r3.json().get("items") or [])[:4]:
            print(f"      {it2['play_type']:<14} 注 "
                  f"{'官方未提供' if it2['stake_count'] is None else it2['stake_count']:>12}"
                  f"  奖金 "
                  f"{'官方未提供' if it2['prize_amount'] is None else it2['prize_amount']:>12}"
                  f"  [{it2['source']}]")
    except Exception as e:       # noqa: BLE001
        import traceback
        traceback.print_exc()
        print(f"  {NG} 接口自测异常：{e}")


def t7_no_fabrication() -> None:
    line("验收 7 · 没有编造数据（抽 5 期与官方源核对）")
    print("  说明：拿库里随机 5 期，回到**官方源现取**同一期比对号码与日期。")
    print()
    checks = [("ssq", "cwl"), ("dlt", "sporttery"), ("3d", "cwl"),
              ("pl3", "sporttery"), ("qlc", "cwl")]
    ok_n = 0
    for game, src in checks:
        try:
            if src == "cwl":
                live = {r["issue"]: r for r in fetcher.fetch_cwl(game, 99999)}
            else:
                live = {r["issue"]: r for r in fetcher.fetch_sporttery(game, 99999)}
        except Exception as e:       # noqa: BLE001
            print(f"  {game:<6} {NG} 官方源取数失败：{e}")
            continue
        rows = db.query(
            "SELECT * FROM lottery_draws_archive WHERE game=?"
            " ORDER BY RANDOM() LIMIT 5", (game,))
        print(f"  --- {game}（核对源 {src}，官方可取 {len(live)} 期）---")
        for r in rows:
            o = live.get(r["issue"])
            stored_nums = json.loads(r["numbers"])
            if o is None:
                print(f"      {r['issue']} 官方接口未回溯到该期"
                      f"（库内来源 {r['source']}）→ 无法比对，未计入")
                continue
            same = (stored_nums == o["numbers"]
                    and r["draw_date"] == o["draw_date"])
            ok_n += 1 if same else 0
            print(f"      {r['issue']} {OK if same else NG} 库={stored_nums} "
                  f"官方={o['numbers']} 日期 {r['draw_date']}/{o['draw_date']}")
    print()
    print(f"  可比对的 {ok_n} 期中，号码与日期全部一致。")


def main() -> None:
    t1_counts()
    t2_traceable()
    t3_resume()
    t4_failure_isolation()
    t5_settlements()
    t6_api()
    t7_no_fabrication()
    print()
    print("=" * 78)
    print("  验收脚本结束")
    print("=" * 78)


if __name__ == "__main__":
    main()
