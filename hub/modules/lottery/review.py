"""彩票统计模块：开票复盘引擎。

职责
----
把「**上一次测算**」和「**对应期实际开奖**」放在一起逐项比对，产出**结构化复盘**：

1. **命中数分布** —— 各区命中几个（大乐透分前/后区，七乐彩分基本/特别号，
   双色球分红/蓝球），并给出**组合数学基准**（随机瞎猜的期望命中数）。
2. **每个号码位的准确率** —— 位置型玩法（3D/排列3/排列5/七星彩）逐位比对。
3. **特征对比** —— 和值 / 奇偶 / 大小 / 区间 / 连号 / 重号，
   预测值 vs 实际值。
4. **偏差归因** —— 区分「位置选号逻辑错」「区间/冷热判断错」
   「随机性正常波动」，并给出**统计显著性**说明。

诚实性红线
----------
★ 彩票是独立随机事件，中奖概率由**组合数学**决定，返奖率约 50%，
  **净期望必为负**。任何复盘都**不得**暗示算法能提高中奖率。
  每条复盘强制携带 ``REVIEW_DISCLAIMER``。

本模块**不生成号码**，只做「已发生事实 vs 已存预测」的核对。
"""
from __future__ import annotations

import json
import math
from typing import Any

from . import knowledge as K
from . import store

# ================================================================
# 常量
# ================================================================

#: ★ 每条复盘强制携带的诚实性声明
REVIEW_DISCLAIMER = (
    "彩票开奖是独立随机事件，每期开奖与历史开奖在概率上相互独立，"
    "不存在「上期没出这期就该出」的规律。中奖概率完全由组合数学决定"
    "（双色球一等奖 1/17,721,088，大乐透一等奖 1/21,425,712），"
    "各玩法返奖率约 50%，长期净期望必为负。"
    "本次复盘中命中的号码属于随机波动，未命中的号码同样属于随机波动，"
    "两者在统计上不可区分。"
    "本复盘不改变、也不可能改变这个数学事实，"
    "它只用于检查预测流程有没有「算错」或「口径不一致」，"
    "不构成任何投注建议。"
)

#: 各玩法各区的组合数学基准（随机瞎猜的期望命中数）
#: 结构：{game: {zone_key: {"pool": 号池, "pick": 选号个数, "expect": 期望命中}}}
#: 期望命中 = pick × (每期开出个数 / pool)
_ZONE_BASE = {
    "ssq":  {"red": {"pool": 33, "pick": 6, "draw": 6},
             "blue": {"pool": 16, "pick": 1, "draw": 1}},
    "dlt":  {"front": {"pool": 35, "pick": 5, "draw": 5},
             "back": {"pool": 12, "pick": 2, "draw": 2}},
    "3d":   {"digit": {"pool": 10, "pick": 3, "draw": 3}},
    "qlc":  {"red": {"pool": 30, "pick": 7, "draw": 7},
             "blue": {"pool": 30, "pick": 1, "draw": 1}},
    "pl3":  {"digit": {"pool": 10, "pick": 3, "draw": 3}},
    "pl5":  {"digit": {"pool": 10, "pick": 5, "draw": 5}},
    "qxc":  {"digit": {"pool": 10, "pick": 7, "draw": 7}},
}


def _jload(v: Any, default: Any) -> Any:
    if isinstance(v, str):
        try:
            return json.loads(v)
        except (ValueError, TypeError):
            return default
    return v if v is not None else default


# ================================================================
# 特征计算（和值 / 奇偶 / 大小 / 区间 / 连号 / 重号）
# ================================================================

def _zone_feature(nums: list[int], zone: dict[str, Any]) -> dict[str, Any]:
    """算一组号码的统计特征。

    区间按号池三等分切，这样跨玩法的区间比例可以横向比。
    """
    nums = [int(n) for n in nums]
    lo, hi = int(zone.get("min", 0)), int(zone.get("max", 9))
    span = max(hi - lo + 1, 1)
    third = max(span // 3, 1)
    zones = [
        (lo, lo + third - 1),
        (lo + third, lo + 2 * third - 1),
        (lo + 2 * third, hi),
    ]
    dist = [0, 0, 0]
    for n in nums:
        for zi, (a, b) in enumerate(zones):
            if a <= n <= b:
                dist[zi] += 1
                break
    odd = sum(1 for n in nums if n % 2 == 1)
    # 连号：相邻差为 1 的对数
    srt = sorted(nums)
    consec = sum(1 for a, b in zip(srt, srt[1:]) if b - a == 1)
    # 重号：相对上一期的重复个数由调用方算（这里只给本组信息）
    mid = lo + span / 2.0
    return {
        "sum": sum(nums),
        "count": len(nums),
        "odd": odd,
        "even": len(nums) - odd,
        "odd_ratio": round(odd / len(nums), 4) if nums else 0.0,
        "big": sum(1 for n in nums if n > mid),
        "small": sum(1 for n in nums if n <= mid),
        "avg": round(sum(nums) / len(nums), 2) if nums else 0.0,
        "zone_dist": dist,
        "zone_ratio": [round(x / len(nums), 4) if nums else 0.0 for x in dist],
        "consecutive_pairs": consec,
        "has_consecutive": consec > 0,
        "span": (max(nums) - min(nums)) if nums else 0,
        "distinct": len(set(nums)),
    }


def _feature_delta(pred: dict[str, Any], actual: dict[str, Any]) -> dict[str, Any]:
    """预测特征 vs 实际特征的差值（实际 - 预测）。"""
    out: dict[str, Any] = {}
    for k in ("sum", "odd", "even", "big", "small", "consecutive_pairs", "span"):
        if k in pred and k in actual:
            out[k] = {
                "predicted": pred[k],
                "actual": actual[k],
                "delta": actual[k] - pred[k],
            }
    if "zone_dist" in pred and "zone_dist" in actual:
        out["zone_dist"] = {
            "predicted": pred["zone_dist"],
            "actual": actual["zone_dist"],
            "delta": [a - b for a, b in
                      zip(actual["zone_dist"], pred["zone_dist"])],
        }
    if "odd_ratio" in pred and "odd_ratio" in actual:
        out["odd_ratio"] = {
            "predicted": pred["odd_ratio"],
            "actual": actual["odd_ratio"],
            "delta": round(actual["odd_ratio"] - pred["odd_ratio"], 4),
        }
    return out


# ================================================================
# 命中比对
# ================================================================

def _hit_zone(picked: list[int], actual: list[int]) -> dict[str, Any]:
    """单区命中明细。"""
    p = [int(x) for x in (picked or [])]
    a = [int(x) for x in (actual or [])]
    aset = set(a)
    hit = sorted(set(p) & aset)
    miss = sorted(set(p) - aset)
    return {
        "picked": p,
        "actual": sorted(a),
        "hit_count": len(hit),
        "hit_numbers": hit,
        "miss_numbers": miss,
        "extra_numbers": sorted(aset - set(p)),   # 开了但没选中的
    }


def _base_expect(game: str, zone_key: str, pick: int) -> dict[str, Any]:
    """随机瞎猜的期望命中数 + 对应概率（组合数学）。"""
    b = _ZONE_BASE.get(game, {}).get(zone_key)
    if not b:
        return {"expect_hits": None, "note": "该区无组合数学基准"}
    pool, draw = int(b["pool"]), int(b["draw"])
    expect = pick * draw / pool if pool else 0.0
    # P(命中 k 个) = C(draw,k)*C(pool-draw,pick-k) / C(pool,pick)
    probs: dict[str, float] = {}
    denom = math.comb(pool, pick) if pool >= pick else 0
    for k in range(0, min(draw, pick) + 1):
        num = math.comb(draw, k) * math.comb(pool - draw, pick - k)
        probs[str(k)] = round(num / denom, 6) if denom else 0.0
    return {
        "expect_hits": round(expect, 3),
        "pool": pool,
        "pick": pick,
        "hit_distribution": probs,
        "note": "组合数学基准：独立随机下该区命中数的理论分布",
    }


# ================================================================
# 位置型玩法：逐位准确率
# ================================================================

def _positional_accuracy(pred_nums: list[int],
                         actual_nums: list[int]) -> dict[str, Any]:
    """逐位比对（3D / 排列3 / 排列5 / 七星彩）。

    「每位独立抽签」→ 每位单独看命中率；整体「全位命中」的概率是
    (1/pool)^位数，这是组合数学的确定事实。
    """
    p = [int(x) for x in (pred_nums or [])]
    a = [int(x) for x in (actual_nums or [])]
    n = max(len(p), len(a))
    per_pos: list[dict[str, Any]] = []
    correct = 0
    for i in range(n):
        pv = p[i] if i < len(p) else None
        av = a[i] if i < len(a) else None
        ok = (pv is not None and av is not None and pv == av)
        if ok:
            correct += 1
        per_pos.append({"position": i + 1, "predicted": pv,
                        "actual": av, "hit": ok})
    acc = round(correct / n, 4) if n else 0.0
    pool = 10
    return {
        "positions": per_pos,
        "correct_positions": correct,
        "total_positions": n,
        "accuracy": acc,
        "baseline": 1.0 / pool,
        "baseline_note": (f"每位是独立抽签，随机基准准确率 1/{pool} = "
                          f"{round(1.0 / pool, 4)}"),
    }


# ================================================================
# 归因
# ================================================================

def _attribute(hit_info: dict[str, Any], feat_delta: dict[str, Any],
               positional: dict[str, Any] | None,
               total_picks: int) -> dict[str, Any]:
    """偏差归因：把「为什么没中」拆成三类。

    - ``position_logic``   位置型玩法的选号逻辑偏差
    - ``zone_or_heat``     区间 / 冷热判断偏差
    - ``random_fluctuation`` 随机性正常波动（★ 多数情况落在这里）
    """
    reasons: list[dict[str, Any]] = []
    # ---- 1. 随机性（先看命中是否在理论分布的常见范围里）----
    random_share = 0.5
    over = 0
    for zk, z in (hit_info.get("zones") or {}).items():
        base = z.get("baseline") or {}
        dist = base.get("hit_distribution") or {}
        k = str(z.get("hit_count"))
        p = float(dist.get(k, 0.0))
        # P(命中数 >= 实测命中) —— 实测命中越罕见，越可能不是纯波动
        tail = sum(float(v) for kk, v in dist.items() if int(kk) >= z.get("hit_count", 0))
        if tail <= 0.05:
            over += 1
        reasons.append({
            "zone": zk,
            "hit_count": z.get("hit_count"),
            "p_exact": p,
            "p_at_least": round(tail, 6),
            "verdict": ("罕见（低于 5% 尾概率）" if tail <= 0.05
                        else ("常见（落在随机常见范围）" if tail >= 0.20
                              else "边界（尾概率 5%~20%）")),
        })
    if over == 0:
        random_share = max(random_share, 0.7)

    # ---- 2. 位置型 ----
    if positional:
        acc = positional.get("accuracy", 0.0)
        base_acc = positional.get("baseline", 0.1)
        if acc > base_acc * 1.5:
            reasons.append({
                "type": "position_logic",
                "finding": (f"逐位准确率 {acc}（{positional['correct_positions']}/"
                            f"{positional['total_positions']} 位）高于随机基准 "
                            f"{base_acc}"),
                "but": "单期样本极小（仅 1 期 × 几位），不具统计显著性",
            })
        else:
            reasons.append({
                "type": "position_logic",
                "finding": (f"逐位准确率 {acc}（{positional['correct_positions']}/"
                            f"{positional['total_positions']} 位）不高于随机基准 "
                            f"{base_acc}"),
                "but": "符合独立随机预期，位置选号逻辑未见系统性偏差",
            })

    # ---- 3. 区间 / 冷热 ----
    zone_hit = sum(1 for z in (hit_info.get("zones") or {}).values()
                   if z.get("hit_count", 0) > 0)
    zone_total = len(hit_info.get("zones") or {})
    if feat_delta:
        sum_d = (feat_delta.get("sum") or {}).get("delta")
        if sum_d is not None:
            verdict = ("和值偏高" if sum_d > 0 else
                       ("和值偏低" if sum_d < 0 else "和值吻合"))
            reasons.append({
                "type": "zone_or_heat",
                "finding": f"{verdict}：预测 {(feat_delta['sum']['predicted'])} "
                           f"→ 实际 {feat_delta['sum']['actual']}"
                           f"（差 {sum_d}）",
                "but": "和值是多个独立随机数的和，其分布本身方差很大，"
                       "单期偏离属正常波动",
            })
    if zone_total:
        reasons.append({
            "type": "zone_or_heat",
            "finding": f"{zone_total} 个区中有 {zone_hit} 个区至少命中 1 个号码",
            "but": "各区命中是否落在理论分布内见上；单期无法分离"
                   "「区间判断」与「随机波动」",
        })

    # ---- 4. 总体结论 ----
    # 归因权重：随机性占主导是**诚实**的默认结论
    if random_share >= 0.7:
        main = "random_fluctuation"
        main_text = ("主要归因：随机性正常波动。"
                     "本期各区命中数均落在独立随机下的理论分布常见范围内，"
                     "未发现位置逻辑或区间判断的系统性偏差。")
    else:
        main = "mixed"
        main_text = ("部分归因：存在偏离随机常见范围的区，"
                     "但单期样本不足以判定为系统性偏差。")
    return {
        "main": main,
        "main_text": main_text,
        "reasons": reasons,
        "note": ("归因基于**单期**样本。单期在统计上无法区分"
                 "「算法有效」与「随机波动」，要判断是否存在系统性偏差，"
                 "需要累积足够多期做样本外检验（当前模块的 backtest 入口）。"),
    }


# ================================================================
# 主入口：复盘
# ================================================================

def _find_prediction(game: str, issue: str) -> dict[str, Any] | None:
    """找「针对该期的最近一次测算」。

    优先 lottery_predictions 里 target_issue == issue 的最新一条；
    没有就退而取「该期开奖之前、created_at 最新」的一条（预测期号可能填错
    或为空，但时间上确实在开奖前做的测算）。
    """
    rows = store.list_predictions(game, limit=200)
    exact = [r for r in rows if str(r.get("target_issue") or "") == issue]
    if exact:
        return exact[0]
    # 退路：开奖日之前创建的最近一条
    draw = store.get_draw(game, issue)
    if not draw:
        return None
    dd = str(draw.get("draw_date") or "")
    before = [r for r in rows
              if str(r.get("created_at") or "")[:10] <= dd]
    if before:
        return before[0]
    return None


def review(game: str = "ssq", issue: str = "",
           prediction: dict[str, Any] | None = None) -> dict[str, Any]:
    """复盘最近一次开票 vs 上次测算。

    参数：
        game        玩法代码
        issue       期号；留空 = 该玩法最新一期
        prediction  指定要复盘的预测快照；留空 = 自动找最近一次测算
    """
    game = str(game or "ssq").lower()
    g = K.get_game(game)

    # ---- 1. 定位实际开奖 ----
    if issue:
        draw = store.get_draw(game, issue)
    else:
        latest = store.latest_issue(game)
        draw = store.get_draw(game, latest) if latest else None
    if not draw:
        return {
            "ok": False,
            "game": game,
            "game_name": g["name"],
            "error": f"{g['name']} 没有找到开奖记录（期号 {issue or '最新'}）",
            "disclaimer": REVIEW_DISCLAIMER,
        }
    issue = str(draw["issue"])

    # ---- 2. 定位预测 ----
    pred = prediction if prediction is not None else _find_prediction(game, issue)
    if not pred:
        return {
            "ok": False,
            "game": game,
            "game_name": g["name"],
            "issue": issue,
            "error": (f"{g['name']} 第 {issue} 期没有对应的测算记录，"
                      f"无法复盘。请先做一次预测再复盘。"),
            "disclaimer": REVIEW_DISCLAIMER,
        }

    picks = _jload(pred.get("picks"), {})
    if isinstance(picks, list):          # 兼容老数据：picks 曾存数组
        picks = {"red": picks}
    actual_zones = _jload(draw.get("zones"), {})
    actual_nums = [int(n) for n in (_jload(draw.get("numbers"), []) or [])]

    # ---- 3. 逐区命中 ----
    zones_info: dict[str, Any] = {}
    total_pick = 0
    total_hit = 0
    for zone in g["zones"]:
        zk = zone["key"]
        pick_nums = [int(x) for x in (picks.get(zk) or [])]
        act_nums = [int(x) for x in (actual_zones.get(zk) or [])]
        if not act_nums:
            # zones 缺失时用 numbers 按玩法切分兜底
            act_nums = actual_nums
        hi = _hit_zone(pick_nums, act_nums)
        hi["label"] = zone.get("label", zk)
        hi["baseline"] = _base_expect(game, zk, len(pick_nums))
        hi["positional"] = bool(zone.get("positional"))
        zones_info[zk] = hi
        total_pick += len(pick_nums)
        total_hit += hi["hit_count"]

    # ---- 4. 逐位准确率（位置型玩法） ----
    positional: dict[str, Any] | None = None
    for zone in g["zones"]:
        if zone.get("positional"):
            zk = zone["key"]
            positional = _positional_accuracy(
                picks.get(zk) or [], actual_zones.get(zk) or actual_nums)
            break

    # ---- 5. 特征对比 ----
    features: dict[str, Any] = {}
    feature_delta: dict[str, Any] = {}
    for zone in g["zones"]:
        zk = zone["key"]
        pick_nums = [int(x) for x in (picks.get(zk) or [])]
        act_nums = [int(x) for x in (actual_zones.get(zk) or [])]
        pf = _zone_feature(pick_nums, zone)
        af = _zone_feature(act_nums, zone)
        features[zk] = {"label": zone.get("label", zk),
                         "predicted": pf, "actual": af}
        feature_delta[zk] = _feature_delta(pf, af)

    # ---- 6. 重号（相对上一期） ----
    prev = store.get_draw(game, _prev_issue(game, issue))
    if prev:
        prev_zones = _jload(prev.get("zones"), {})
        repeat: dict[str, Any] = {}
        for zone in g["zones"]:
            zk = zone["key"]
            pa = set(int(x) for x in (prev_zones.get(zk) or []))
            ca = set(int(x) for x in (actual_zones.get(zk) or []))
            if pa:
                repeat[zk] = {
                    "prev": sorted(pa),
                    "current": sorted(ca),
                    "repeat_count": len(pa & ca),
                    "repeat_numbers": sorted(pa & ca),
                    "predicted_repeat": len(
                        set(int(x) for x in (picks.get(zk) or [])) & pa),
                }
        if repeat:
            features["_repeat"] = repeat

    # ---- 7. 归因 ----
    attribution = _attribute({"zones": zones_info}, feature_delta,
                             positional, total_pick)

    # ---- 8. 结论 ----
    hit_summary = {
        "total_pick": total_pick,
        "total_hit": total_hit,
        "hit_rate": round(total_hit / total_pick, 4) if total_pick else 0.0,
        "zones": {zk: {
            "label": z["label"],
            "hit_count": z["hit_count"],
            "hit_numbers": z["hit_numbers"],
            "miss_numbers": z["miss_numbers"],
            "expect_hits": z["baseline"].get("expect_hits"),
            "p_exact": z["baseline"].get("hit_distribution", {}).get(
                str(z["hit_count"])),
        } for zk, z in zones_info.items()},
    }

    conclusion_text = _conclusion_text(game, g, issue, hit_summary,
                                       positional, feature_delta)

    summary = {
        "conclusion": conclusion_text,
        "numbers": hit_summary,
        "attribution": attribution,
        "suggestions": _review_suggestions(hit_summary, positional,
                                           feature_delta, attribution),
    }

    # ---- 9. 落库 ----
    review_id = 0
    save_error = ""
    try:
        review_id = store.save_review(
            game=game, issue=issue,
            prediction_id=int(pred.get("id") or 0),
            algorithm=f"engine:{pred.get('method') or 'unknown'}@v1.0",
            method=str(pred.get("method") or ""),
            predicted=picks, actual={"zones": actual_zones,
                                     "numbers": actual_nums},
            hit=hit_summary, accuracy=positional or {},
            features=features, feature_delta=feature_delta,
            attribution=attribution, summary=summary,
            confidence=float(pred.get("confidence") or 0.0),
            disclaimer=REVIEW_DISCLAIMER,
        )
    except Exception as e:      # noqa: BLE001 —— 落库失败不影响返回，但要说出来
        save_error = str(e)

    return {
        "ok": True,
        "game": game,
        "game_name": g["name"],
        "issue": issue,
        "draw_date": draw.get("draw_date"),
        "review_id": review_id,
        "save_error": save_error,
        "prediction": {
            "id": pred.get("id"),
            "method": pred.get("method"),
            "created_at": pred.get("created_at"),
            "target_issue": pred.get("target_issue"),
            "confidence": pred.get("confidence"),
            "draw_count": pred.get("draw_count"),
            "data_source": pred.get("data_source"),
            "picks": picks,
        },
        "actual": {"zones": actual_zones, "numbers": actual_nums},
        "hit": hit_summary,
        "positional": positional,
        "features": features,
        "feature_delta": feature_delta,
        "attribution": attribution,
        "summary": summary,
        "disclaimer": REVIEW_DISCLAIMER,
    }


def _prev_issue(game: str, issue: str) -> str:
    """上一期的期号（取开奖表里紧邻的一期）。"""
    rows = store.list_draws(game, limit=2, issue="")
    # list_draws 是倒序；直接查库里更稳
    import sqlite3
    from hub import db
    row = db.query_one(
        "SELECT issue FROM lottery_draws WHERE game=? AND issue<? "
        "ORDER BY issue DESC LIMIT 1", (game, issue))
    return str(row["issue"]) if row else ""


def _conclusion_text(game: str, g: dict[str, Any], issue: str,
                     hit: dict[str, Any], positional: dict[str, Any] | None,
                     feat_delta: dict[str, Any]) -> str:
    """把结论写成一段人话（★ 必须带负期望声明）。"""
    parts: list[str] = []
    parts.append(f"{g['name']} 第 {issue} 期复盘：")
    for zk, z in (hit.get("zones") or {}).items():
        exp = z.get("expect_hits")
        exp_s = f"（随机期望 {exp} 个）" if exp is not None else ""
        parts.append(
            f"{z['label']}命中 {z['hit_count']} 个"
            f"{'：命中 ' + '、'.join(str(x) for x in z['hit_numbers']) if z['hit_numbers'] else '：无命中'}"
            f"{exp_s}")
    if positional:
        parts.append(
            f"逐位准确率 {positional['accuracy']}（{positional['correct_positions']}/"
            f"{positional['total_positions']} 位，随机基准 {positional['baseline']}）")
    parts.append(
        f"合计命中 {hit['total_hit']}/{hit['total_pick']}，"
        f"命中率 {hit['hit_rate']}")
    parts.append(
        "★ 结论：以上命中与未命中在统计上不可区分，"
        "这是独立随机事件在单期上的正常表现；"
        "本次复盘不改变返奖率约 50%、净期望为负的数学事实。")
    return " ".join(parts)


def _review_suggestions(hit: dict[str, Any],
                        positional: dict[str, Any] | None,
                        feat_delta: dict[str, Any],
                        attribution: dict[str, Any]) -> list[str]:
    """复盘衍生的**流程性**建议（不是「提高中奖率」的承诺）。"""
    out: list[str] = []
    for zk, z in (hit.get("zones") or {}).items():
        exp = z.get("expect_hits")
        if exp is None:
            continue
        if z["hit_count"] > exp:
            out.append(f"{z['label']}命中 {z['hit_count']} 个，高于随机期望 "
                       f"{exp}：属随机波动，可作为「长周期回归压力」口径"
                       f"的一次验证样本，但不足以支持任何策略变更。")
        elif z["hit_count"] < exp:
            out.append(f"{z['label']}命中 {z['hit_count']} 个，低于随机期望 "
                       f"{exp}：同样属随机波动；若反复出现且样本量足够，"
                       f"再考虑检查该区打分口径是否与理论口径一致。")
        else:
            out.append(f"{z['label']}命中 {z['hit_count']} 个，恰等于随机期望 "
                       f"{exp}：完全符合理论分布。")
    if positional:
        out.append(
            f"位置型玩法逐位准确率 {positional['accuracy']}，"
            f"随机基准 {positional['baseline']}："
            f"若要评估位置选号逻辑是否有系统性偏差，"
            f"需累积多期做样本外检验，而非依据单期。")
    out.append(
        "建议：继续保持「先留档、后复盘」的流程，"
        "累积到足够样本量后统一检验，"
        "不要基于单期结果调整权重（那是过拟合噪声）。")
    return out
