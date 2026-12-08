"""彩票统计模块：算法改进建议生成 + 审批流。

流程
----
```
复盘结果 ──> 规则化分析 ──> AI 结构化建议(JSON) ──> 落库「待审」
                                                      │
                                    用户点「同意」 ────┼──> 写入算法库
                                    用户点「拒绝」 ────┘       │
                                                              ▼
                                                        预测流程真的用上
```

三条铁律
--------
1. **不自动写入算法库** —— 建议落库即 ``pending``，只有用户点同意才生效。
2. **每条建议必须带「不改变负期望」的声明** —— ``REQUIRED_DISCLAIMER``
   是硬性后缀，AI 返回的文本也会被追加，不允许被省略。
3. **建议的「变更内容」必须具体到公式/权重/筛选条件** ——
   引擎只接受结构化载荷（``weights`` / ``params`` / ``filters``），
   含糊的描述无法执行，也就不会被静默忽略。
"""
from __future__ import annotations

import json
import re
from typing import Any

from . import ai_helper, knowledge as K, review as R, store

#: ★ 强制声明（每条建议都会带上，AI 也改不掉）
REQUIRED_DISCLAIMER = (
    "本建议不改变彩票的数学事实：开奖是独立随机事件，中奖概率由组合数学决定，"
    "各玩法返奖率约 50%，长期净期望必为负。"
    "任何算法调整只影响「号码的排序与覆盖方式」，"
    "不会、也不可能提高单注中奖概率。"
    "同意本建议等于同意在算法库中记录一条可复算的规则，"
    "不等于认可它能带来收益。"
)

#: AI 建议生成用的系统提示词
SUGGEST_SYSTEM = """你是一个彩票统计模块的算法审稿人。

你的任务：根据给定的**真实复盘数据**，提出「算法逻辑 / 参数 / 玄学推测口径」的改进建议，
并以**严格 JSON** 输出。

绝对不能做的事：
1. 不能承诺或暗示任何方法能提高中奖率、必中、幸运号、吉利数字能提高概率
2. 不能把「玄学」（五行、卦象、生肖、幸运色）说成有预测效力 —— 只能标为「趣味层，口径不超过 15% 权重」
3. 不能编造复盘数据里没有的数字 —— 所有数字必须来自给定的复盘 JSON
4. 不能给出投注建议、金额建议、鼓励多买

必须做的事：
1. 变更内容要**具体到公式、权重、筛选条件**（例：long_window 200→300；w_long 0.55→0.60；增加「和值区间 [90,110]」筛选）
2. 依据要写清**样本量**与**统计显著性**。单期样本的结论必须明说「单期样本，统计上不可区分于随机波动」
3. 风险提示要具体（例：「提高集中度会提高方差，但期望不变」「短窗口调小会放大噪声」）
4. 每条建议末尾都要有 disclaimer 字段，写明「不改变负期望」

输出格式：**只输出一个 JSON 对象**，不要 markdown 代码块，不要任何解释文字：
{
  "suggestions": [
    {
      "title": "建议标题（20 字内）",
      "kind": "algorithm_logic | mystic | param",
      "change": {
        "summary": "一句话说明改什么",
        "weights": {"long": 0.55, "short": 0.45, "mystic": 0.10},
        "params": {"long_window": 200, "short_window": 30},
        "filters": [],
        "formula": "改动的计算公式或筛选条件（写清楚）"
      },
      "evidence": {
        "source": "复盘来源说明",
        "sample_size": 1,
        "sample_detail": "样本构成说明",
        "significance": "统计显著性说明（必须说明单期/多样本）",
        "observed": ["复盘里观察到的具体数字"]
      },
      "risk": "风险提示（具体）",
      "disclaimer": "不改变负期望的声明"
    }
  ]
}
"""


# ================================================================
# 规则化分析（不依赖 AI 也能给出建议骨架）
# ================================================================

def _rule_based_suggestions(rev: dict[str, Any]) -> list[dict[str, Any]]:
    """从复盘数据直接推出**可执行**的建议候选。

    这一层是**保底**：AI 不可用时也能给出结构合法的建议，
    保证审批流永远有东西可审。
    """
    game = rev.get("game", "")
    gname = rev.get("game_name", game)
    issue = rev.get("issue", "")
    hit = rev.get("hit") or {}
    pos = rev.get("positional") or {}
    attr = rev.get("attribution") or {}
    sample = 1

    out: list[dict[str, Any]] = []

    # ---- 建议 1：样本量不足 → 先扩大复盘样本，而不是调权重 ----
    out.append({
        "title": "扩大复盘样本后再议权重调整",
        "kind": "param",
        "change": {
            "summary": "把「单期复盘」升级为「滚动多期复盘」，样本量到 30 期再评估权重",
            "weights": {},
            "params": {"review_window": 30},
            "filters": [],
            "formula": "review_window = 30；对最近 30 期逐期计算命中数，"
                       "输出命中数的均值与分布，再与理论分布做卡方比较",
        },
        "evidence": {
            "source": f"{gname} 第 {issue} 期复盘",
            "sample_size": sample,
            "sample_detail": "当前仅 1 期实测样本",
            "significance": "单期样本在统计上无法区分「算法有效」与「随机波动」，"
                            "任何基于单期的权重调整都是过拟合噪声",
            "observed": [
                f"合计命中 {hit.get('total_hit')}/{hit.get('total_pick')}",
                f"命中率 {hit.get('hit_rate')}",
            ],
        },
        "risk": "调整 review_window 会增加复盘计算量，但不影响预测速度；"
                "若样本量不足就调权重，风险是把噪声当信号",
        "disclaimer": REQUIRED_DISCLAIMER,
    })

    # ---- 建议 2：位置型玩法 → 逐位口径校验 ----
    if pos:
        out.append({
            "title": "位置型玩法增加逐位口径校验",
            "kind": "algorithm_logic",
            "change": {
                "summary": "对排列/七星彩按位次分别做命中统计，并在复盘里标注逐位基准",
                "weights": {},
                "params": {"positional_baseline_check": True},
                "filters": [],
                "formula": "逐位准确率 accuracy = 命中位数 / 总位数；"
                           "与随机基准 1/10 比较，|accuracy - 0.1| > 0.05 时标记为待检验",
            },
            "evidence": {
                "source": f"{gname} 第 {issue} 期复盘（位置型玩法）",
                "sample_size": sample,
                "sample_detail": f"逐位 {pos.get('correct_positions')}/"
                                 f"{pos.get('total_positions')} 位",
                "significance": "单期单玩法样本量为 1，不具统计显著性",
                "observed": [
                    f"逐位准确率 {pos.get('accuracy')}（随机基准 {pos.get('baseline')}）",
                ],
            },
            "risk": "逐位校验只增加复盘维度，不改变选号逻辑；"
                    "若被误读为「准确率高说明位次逻辑有效」则属过度解读",
            "disclaimer": REQUIRED_DISCLAIMER,
        })

    # ---- 建议 3：玄学层口径上限固化 ----
    out.append({
        "title": "玄学层权重上限固化为硬约束",
        "kind": "mystic",
        "change": {
            "summary": "在引擎层把玄学 boost 的绝对值强制夹在 ±0.15，防止建议把趣味层放大",
            "weights": {"mystic": 0.10},
            "params": {"mystic_boost_cap": 0.15},
            "filters": [],
            "formula": "boost' = clamp(boost, -0.15, 0.15)；"
                       "final = base × (1 + boost')",
        },
        "evidence": {
            "source": f"{gname} 第 {issue} 期复盘（玄学层影响评估）",
            "sample_size": sample,
            "sample_detail": "本次复盘未观测到玄学层带来的可分辨优势",
            "significance": "玄学层无统计功效可言；固化上限是**约束**而非**优化**，"
                            "目的是防止它在参数调整中被误放大",
            "observed": [
                "归因主因：" + str(attr.get("main")),
            ],
        },
        "risk": "上限固化会略微削弱少数候选号的排序扰动，"
                "但这属于可接受的方差换确定性，不影响期望值（期望恒为负）",
        "disclaimer": REQUIRED_DISCLAIMER,
    })

    return out


# ================================================================
# AI 建议生成
# ================================================================

def _extract_json(text: str) -> dict[str, Any] | None:
    """从 AI 返回文本里抠出 JSON 对象（容忍 ```json 包裹与前后废话）。"""
    if not text:
        return None
    t = text.strip()
    # 去掉 markdown 围栏
    m = re.search(r"```(?:json)?\s*(.+?)```", t, re.S)
    if m:
        t = m.group(1).strip()
    # 直接找最外层 {...}
    start = t.find("{")
    if start < 0:
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(t)):
        ch = t[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(t[start:i + 1])
                except (ValueError, TypeError):
                    return None
    return None


def _normalize_suggestion(s: dict[str, Any], game: str,
                          review_id: int) -> dict[str, Any] | None:
    """把 AI 返回的一条建议规范化 —— ★ 强制补齐 disclaimer。"""
    if not isinstance(s, dict):
        return None
    title = str(s.get("title") or "").strip()
    if not title:
        return None
    kind = str(s.get("kind") or "algorithm_logic").strip()
    if kind not in ("algorithm_logic", "mystic", "param"):
        kind = "algorithm_logic"
    change = s.get("change")
    if not isinstance(change, dict):
        change = {}
    evidence = s.get("evidence")
    if not isinstance(evidence, dict):
        evidence = {}
    risk = str(s.get("risk") or "").strip()
    dis = str(s.get("disclaimer") or "").strip()
    # ★ 无论 AI 写没写，都追加硬声明
    if "负期望" not in dis and "返奖率" not in dis:
        dis = (dis + " " if dis else "") + REQUIRED_DISCLAIMER
    else:
        dis = dis + " " + REQUIRED_DISCLAIMER
    return {
        "title": title[:80],
        "kind": kind,
        "change": {
            "summary": str(change.get("summary") or "")[:400],
            "weights": change.get("weights") if isinstance(
                change.get("weights"), dict) else {},
            "params": change.get("params") if isinstance(
                change.get("params"), dict) else {},
            "filters": change.get("filters") if isinstance(
                change.get("filters"), list) else [],
            "formula": str(change.get("formula") or "")[:800],
        },
        "evidence": {
            "source": str(evidence.get("source") or "")[:300],
            "sample_size": _as_int(evidence.get("sample_size"), 1),
            "sample_detail": str(evidence.get("sample_detail") or "")[:400],
            "significance": str(evidence.get("significance") or "")[:600],
            "observed": [str(x)[:200] for x in
                         (evidence.get("observed") or [])][:12]
            if isinstance(evidence.get("observed"), list) else [],
        },
        "risk": risk[:600] or "未提供风险提示 —— 请谨慎评估后再同意",
        "disclaimer": dis,
        "game": game,
        "review_id": review_id,
    }


def _as_int(v: Any, default: int = 0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _review_payload(rev: dict[str, Any]) -> dict[str, Any]:
    """把复盘结果压成给 AI 的紧凑 JSON（★ 只给已算好的数字）。"""
    return {
        "game": rev.get("game"),
        "game_name": rev.get("game_name"),
        "issue": rev.get("issue"),
        "draw_date": rev.get("draw_date"),
        "prediction": rev.get("prediction"),
        "actual": rev.get("actual"),
        "hit": rev.get("hit"),
        "positional": rev.get("positional"),
        "features": rev.get("features"),
        "feature_delta": rev.get("feature_delta"),
        "attribution": rev.get("attribution"),
        "draw_count": (rev.get("prediction") or {}).get("draw_count"),
    }


async def generate_suggestions(rev: dict[str, Any], *, use_ai: bool = True,
                                persist: bool = True) -> dict[str, Any]:
    """★ 生成算法改进建议（**不自动写入算法库**）。

    返回：
        ``{"ok", "suggestions": [...], "ai_used": bool, "review_id"}``
    """
    if not rev.get("ok"):
        return {"ok": False, "error": rev.get("error") or "复盘数据不可用",
                "suggestions": []}

    game = str(rev.get("game") or "")
    # 先拿复盘 id（用于溯源）
    review_id = 0
    try:
        rows = store.list_reviews(game, limit=50)
        for r in rows:
            if str(r.get("issue")) == str(rev.get("issue")):
                review_id = int(r.get("id") or 0)
                break
    except Exception:       # noqa: BLE001
        review_id = 0

    # ---- 规则化保底建议 ----
    suggestions = _rule_based_suggestions(rev)
    ai_used = False
    ai_error = ""

    # ---- AI 建议 ----
    if use_ai:
        try:
            payload = _review_payload(rev)
            prompt = (
                "以下是彩票统计模块对最近一次开票的真实复盘数据（JSON）。\n"
                "请基于这些数字提出算法改进建议。\n\n"
                + json.dumps(payload, ensure_ascii=False, indent=2)
                + "\n\n★ 提醒：复盘样本量只有 1 期，"
                  "凡是基于单期的结论都必须明说统计上不可区分于随机波动。"
            )
            d = await ai_helper.chat(SUGGEST_SYSTEM, prompt,
                                     temperature=0.35, max_tokens=2600)
            text = str(d.get("text") or "")
            obj = _extract_json(text)
            ai_items: list[dict[str, Any]] = []
            if obj and isinstance(obj.get("suggestions"), list):
                ai_items = obj["suggestions"]
            elif obj and isinstance(obj.get("title"), str):
                ai_items = [obj]
            for it in ai_items:
                norm = _normalize_suggestion(it, game, review_id)
                if norm:
                    suggestions.append(norm)
            ai_used = bool(ai_items)
            if not ai_used:
                ai_error = "AI 返回内容无法解析为 JSON，已使用规则化建议"
        except Exception as e:      # noqa: BLE001 —— AI 不可用要降级
            ai_error = f"AI 不可用（{e}），已使用规则化建议"

    # ---- 落库（★ 全部 pending，绝不自动生效）----
    ids: list[int] = []
    if persist:
        for s in suggestions:
            try:
                sid = store.add_suggestion(
                    game=s.get("game", game),
                    title=s["title"],
                    kind=s["kind"],
                    change=s["change"],
                    evidence=s["evidence"],
                    risk_text=s.get("risk", ""),
                    disclaimer=s.get("disclaimer", ""),
                    review_id=review_id,
                    source="ai" if ai_used else "rule",
                )
                ids.append(sid)
            except Exception:       # noqa: BLE001
                continue

    return {
        "ok": True,
        "game": game,
        "game_name": rev.get("game_name"),
        "issue": rev.get("issue"),
        "review_id": review_id,
        "ai_used": ai_used,
        "ai_error": ai_error,
        "count": len(suggestions),
        "suggestion_ids": ids,
        "suggestions": suggestions,
        "disclaimer": REQUIRED_DISCLAIMER,
    }
