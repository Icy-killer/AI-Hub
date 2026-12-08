"""电脑清洁管家 · AI 甄别。

★★ 职责边界（**AI 只给建议，不做决定**）：
   - 输入：启动项 + 后台进程 + 可清垃圾项的**结构化清单**
   - 输出：逐项 ``keep`` / ``disable`` / ``clean`` / ``unknown`` + ``reason``
   - ★ AI **不能**直接决定删除什么 —— 它的输出只是推荐，
     用户勾选后才走 ``POST /api/clean``

★★ Prompt 里的硬规则（写进 system prompt）：
   1. 用户自建的服务（``com.aihub.*`` 等）**绝对不要**建议关闭
   2. 系统自带项一律 ``keep``
   3. 每条建议**必须**给 ``reason``
   4. 回收站项只能 ``clean`` / ``keep``，不能 ``disable``

★ 失败必须**优雅降级**：AI 不可用 → 返回纯规则建议 + 说明降级原因，不崩。
"""
from __future__ import annotations

import json
import re
from typing import Any

from hub import ai_service

# ★ 建议动作
ACTIONS = ("keep", "disable", "clean", "unknown")

# ★ 用户自建前缀（AI prompt 里必须点名）
USER_PREFIXES = ("com.aihub.", "aihub.")

SYSTEM_PROMPT = """你是一个谨慎的「电脑清洁顾问」。你收到一份本机清单：
开机启动项（startup）、后台进程（process）、可清理的垃圾项（junk）。

请对**每一项**给一条建议，字段如下（严格 JSON 数组输出，不要输出别的）：
{
  "item_key": "原样返回清单里的 item_key",
  "action": "keep | disable | clean | unknown",
  "reason": "中文理由，一句话，必须有",
  "confidence": 0.0
}

action 的含义：
- keep    ：建议保留（不要动）
- disable ：建议关闭（只针对 startup / process）
- clean   ：建议清理（只针对 junk）
- unknown ：你判断不了，需要用户自己决定

★★★ 必须遵守的硬规则（违反即为错误答案）：
1. **凡 label 或 name 以 com.aihub. 或 aihub. 开头的项** —— 这些是**用户自己搭的服务**
   （例如 com.aihub.news-daily 是用户工作台的新闻日报）。
   对它们的 action **必须是 "keep"**，绝对不能建议关闭，理由里可以说明这是用户自建服务。
2. kind="startup" 且 source="system" 的项 → action 必须是 "keep"。
3. kind="startup" 且 source="user" 的项 → action 必须是 "keep"。
4. kind="process" 且 detail.system_process=true 的项 → action 必须是 "keep"。
5. kind="junk" 的项：risk="safe" 一般给 "clean"；risk="caution" 一般给 "clean" 或 "unknown"；
   risk="protected" 或 "manual" 一律 "unknown"（**人工判断**）。
6. **回收站项**（category="回收站"）→ 只能 "clean" 或 "unknown"，不能 "disable"。
7. 你只给**建议**，不要声称已经删除或关闭了任何东西。
8. 每一条都必须有 reason，且 reason 要是中文。

只输出 JSON 数组，不要 markdown 代码块，不要额外解释。"""


# ================================================================
# 1. 构造输入清单
# ================================================================
def build_inventory(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """把数据库里的 item 转成给 AI 的结构化清单。

    ★ 只把**值得甄别**的项送给 AI：
      - 系统自带项（source=system）自动 keep → 没必要问 AI（也省 token）
      - 用户自建项（source=user）也自动 keep，但**仍送给 AI**，
        让 prompt 的硬规则真的生效（验收要看 AI 没有建议关闭 com.aihub.*）
      - 进程只送内存占用较大的前 N 个
    """
    out: list[dict[str, Any]] = []
    proc_items: list[dict[str, Any]] = []
    for it in items:
        kind = it.get("kind", "")
        if kind == "process":
            proc_items.append(it)
            continue
        if kind not in ("startup", "junk"):
            continue
        if it.get("source") == "system" and kind == "startup":
            continue        # ★ 系统自带自动 keep，不问 AI
        out.append(_to_record(it))
    # 进程：按内存从大到小，取前 40 个
    proc_items.sort(key=lambda x: x.get("size_bytes") or 0, reverse=True)
    for it in proc_items[:40]:
        if it.get("source") == "system":
            continue        # ★ 系统进程自动 keep
        out.append(_to_record(it))
    return out


def _to_record(it: dict[str, Any]) -> dict[str, Any]:
    kind = it.get("kind", "")
    detail = it.get("detail") or {}
    rec: dict[str, Any] = {
        "item_key": it.get("item_key", ""),
        "name": it.get("name", ""),
        "kind": kind,
        "size_mb": round((it.get("size_bytes") or 0) / 1e6, 1),
        "vendor": it.get("vendor") or "",
        "risk": it.get("risk") or "manual",
        "desc": _describe(it, detail),
        "source": it.get("source") or "",
        "category": it.get("category") or "",
    }
    if kind == "startup":
        rec["run_at_load"] = detail.get("run_at_load")
        rec["keep_alive"] = detail.get("keep_alive")
        rec["program"] = (detail.get("program_arguments") or [""])[0]
    elif kind == "process":
        rec["rss_mb"] = detail.get("rss_mb")
        rec["cpu_percent"] = detail.get("cpu_percent")
    return rec


def _describe(it: dict[str, Any], detail: dict[str, Any]) -> str:
    kind = it.get("kind")
    if kind == "startup":
        args = detail.get("program_arguments") or []
        prog = " ".join(args[:2]) if args else ""
        bits = []
        if detail.get("run_at_load"):
            bits.append("登录即启动")
        if detail.get("keep_alive"):
            bits.append("崩溃后自动重启")
        tail = ("，" + "，".join(bits)) if bits else ""
        return f"启动项 {it.get('name')}{(' · ' + prog) if prog else ''}{tail}"
    if kind == "process":
        return (f"后台进程 {it.get('name')}，"
                f"常驻内存 {detail.get('rss_mb', 0)} MB，"
                f"CPU {detail.get('cpu_percent', 0)}%")
    return f"{it.get('category')}「{it.get('name')}」，{round((it.get('size_bytes') or 0)/1e6,1)} MB"


# ================================================================
# 2. 规则兜底（AI 不可用时用）
# ================================================================
def rule_advice(inventory: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """纯规则建议。**保守** —— 只在非常有把握时才给 disable/clean。"""
    out: list[dict[str, Any]] = []
    for rec in inventory:
        action = "unknown"
        reason = "规则无法判断，需要人工确认"
        name = (rec.get("name") or "").lower()
        label = name

        # 用户自建 → 永远 keep
        if any(label.startswith(p) for p in USER_PREFIXES):
            action, reason = "keep", "用户自建服务，不建议关闭"
        elif rec.get("source") == "user":
            action, reason = "keep", "用户自建项，不建议关闭"
        elif rec.get("source") == "system":
            action, reason = "keep", "系统自带项，不建议关闭"
        elif rec.get("kind") == "junk":
            if rec.get("risk") == "safe":
                action, reason = "clean", "缓存类文件，删除后应用会自动重建"
            elif rec.get("risk") == "caution":
                action, reason = "unknown", "可能有用的快照，建议人工看一眼"
            else:
                action, reason = "unknown", "需人工判断"
        elif rec.get("kind") == "startup":
            # 已知的常见可关项（保守白名单）
            if any(k in name for k in ("keystone", "googleupdater",
                                       "crashreporter", "shipagent")):
                action = "disable"
                reason = "已知的厂商后台更新器，一般可关"
            else:
                action, reason = "unknown", "第三方启动项，规则无法判断"
        elif rec.get("kind") == "process":
            action, reason = "unknown", "后台进程，规则无法判断"

        out.append({
            "item_key": rec.get("item_key", ""),
            "kind": rec.get("kind", ""),
            "action": action,
            "reason": reason,
            "confidence": 0.6 if action in ("keep", "clean") else 0.3,
            "rule_fallback": True,
            "ai_model": "",
            "ai_error": "",
        })
    return out


# ================================================================
# 3. 调 AI
# ================================================================
def _parse_ai_json(text: str) -> list[dict[str, Any]]:
    """从 AI 返回文本里抠出 JSON 数组（容忍 ```json 包裹和前后废话）。"""
    if not text:
        return []
    t = text.strip()
    # 去掉 markdown 代码块
    t = re.sub(r"^```(?:json)?\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    # 直接试
    try:
        data = json.loads(t)
        if isinstance(data, list):
            return [d for d in data if isinstance(d, dict)]
    except ValueError:
        pass
    # 找第一个 [ 到最后一个 ]
    i = t.find("[")
    j = t.rfind("]")
    if i >= 0 and j > i:
        try:
            data = json.loads(t[i:j + 1])
            if isinstance(data, list):
                return [d for d in data if isinstance(d, dict)]
        except ValueError:
            pass
    return []


async def advise(inventory: list[dict[str, Any]],
                 batch_size: int = 25,
                 ) -> dict[str, Any]:
    """AI 甄别主入口。

    ★ **分批调用**：163 项一次性发给模型，回答会超长被截断 →
      JSON 解析失败。所以按 ``batch_size`` 切批，每批一次调用，再合并。

    返回 ``{ok, advice:[...], ai_available, ai_model, error, source}``。
    ★ **任何 AI 异常都降级成规则建议**，绝不抛给上层。
    """
    if not inventory:
        return {"ok": True, "advice": [], "ai_available": True,
                "ai_model": "", "error": "", "source": "empty"}

    batches = [inventory[i:i + batch_size]
               for i in range(0, len(inventory), batch_size)]

    ai_available = True
    ai_model = ""
    errors: list[str] = []
    merged: list[dict[str, Any]] = []
    violations: list[str] = []
    used_ai = False
    ai_count = 0
    fb_count = 0

    for bi, batch in enumerate(batches):
        # ★★ 2026-12-06：★ payload 只给 AI **真正需要的字段**
        #   之前是把整条记录 json.dumps(indent=1) 塞进去 → ★ 路径很长 + 缩进换行
        #   → ★ 单批 payload 就能到几万 token → ★ AI 迟迟不返 / 超时
        #   ✓ 修法：只留必要字段，★ 且**不缩进**
        slim = []
        for _it in batch:
            slim.append({
                "item_key": _it.get("item_key"),
                "name": (_it.get("name") or "")[:70],
                "path": (_it.get("path") or "")[:110],
                "size_mb": _it.get("size_mb"),
                "risk": _it.get("risk"),
                "category": _it.get("category"),
                "kind": _it.get("kind"),
            })
        payload = json.dumps(slim, ensure_ascii=False, separators=(",", ":"))
        user_msg = (
            "以下是本机扫描出的清单，请**只对下面这批**逐项给建议：\n\n"
            f"{payload}\n\n"
            f"这批共 {len(batch)} 项，每一项都要有结果（item_key 原样返回）。"
            "再次强调：com.aihub.* 这类用户自建服务一律 keep。"
            "只输出 JSON 数组，不要任何解释文字。"
        )
        raw_advice: list[dict[str, Any]] = []
        try:
            resp = await ai_service.chat(
                [{"role": "system", "content": SYSTEM_PROMPT},
                 {"role": "user", "content": user_msg}],
                temperature=0.2,
                max_tokens=4000,
                timeout=180,
            )
            text = resp.get("text") or ""
            ai_model = ai_model or str(resp.get("model") or resp.get("provider") or "")
            raw_advice = _parse_ai_json(text)
            if not raw_advice:
                errors.append(f"第 {bi + 1} 批：AI 返回里没解析出 JSON 数组"
                              f"（回答可能超长被截断）")
        except Exception as e:       # noqa: BLE001
            ai_available = False
            errors.append(f"第 {bi + 1} 批 AI 调用失败：{e}")

        if not raw_advice:
            # ★ 这一批降级成规则建议（不崩，如实说明）
            fb = rule_advice(batch)
            fb_count += len(fb)
            merged.extend(fb)
            continue

        used_ai = True
        batch_merged = _merge_batch(batch, raw_advice, ai_model, violations)
        ai_count += sum(1 for r in batch_merged if not r.get("rule_fallback"))
        fb_count += sum(1 for r in batch_merged if r.get("rule_fallback"))
        merged.extend(batch_merged)

    # ★ 所有批次都失败 → 整体降级
    if not used_ai:
        return {
            "ok": True,
            "advice": rule_advice(inventory),
            "ai_available": ai_available,
            "ai_model": ai_model,
            "error": "；".join(errors) or "AI 不可用，已降级为规则建议",
            "source": "rule_fallback",
            "batches": len(batches),
        }

    return {
        "ok": True,
        "advice": merged,
        "ai_available": ai_available,
        "ai_model": ai_model,
        "error": "；".join(errors) if errors else "",
        "source": "ai",
        "rule_violations": violations,
        "batches": len(batches),
        "ai_advised": ai_count,
        "rule_fallback_count": fb_count,
    }


def _merge_batch(batch: list[dict[str, Any]],
                 raw_advice: list[dict[str, Any]],
                 ai_model: str,
                 violations: list[str]) -> list[dict[str, Any]]:
    """合并一批的 AI 结果 + ★ 硬规则复核。"""
    by_key = {r.get("item_key"): r for r in raw_advice if r.get("item_key")}
    merged: list[dict[str, Any]] = []

    for rec in batch:
        key = rec.get("item_key", "")
        name = (rec.get("name") or "")
        ai = by_key.get(key)
        if ai is None:
            fb = rule_advice([rec])[0]
            fb["ai_error"] = "AI 未给出该项建议，已用规则兜底"
            merged.append(fb)
            continue

        action = str(ai.get("action") or "unknown").strip().lower()
        if action not in ACTIONS:
            action = "unknown"
        reason = str(ai.get("reason") or "").strip()
        if not reason:
            fb = rule_advice([rec])[0]
            reason = fb["reason"]

        # ★★★ 硬规则复核：AI 建议关用户自建的东西 → 强制改回 keep
        if rec.get("kind") in ("startup", "process") and action == "disable":
            if (any(name.startswith(p) for p in USER_PREFIXES)
                    or rec.get("source") == "user"
                    or rec.get("source") == "system"):
                action = "keep"
                reason = (f"（已修正）{reason} —— 但这是用户自建/系统自带项，"
                          f"按规则不能建议关闭")
                violations.append(f"{key}: disable → keep")

        try:
            conf = float(ai.get("confidence") or 0.5)
        except (TypeError, ValueError):
            conf = 0.5
        conf = max(0.0, min(1.0, conf))

        merged.append({
            "item_key": key,
            "kind": rec.get("kind", ""),
            "action": action,
            "reason": reason,
            "confidence": conf,
            "rule_fallback": False,
            "ai_model": ai_model,
            "ai_error": "",
        })
    return merged
