"""家庭理财系统 · AI 能力。

**分工（和 schedule 模块一样的原则）**
----------------------------------
算术（预算、配置、年化）→ ``engine.py`` 的规则，可复算、可解释
解读（为什么超支、这个配置适合我吗、下一步做什么）→ 这里

**信任边界**
------------
AI 只给建议，不直接改数字。所有建议都会落进 ``finance_advice`` 表，
用户点「采纳」才生效。
"""
from __future__ import annotations

import json
import re
from datetime import date
from typing import Any, AsyncIterator

from hub import ai_service

from hub.modules.finance import knowledge as K


class FinanceAIError(Exception):
    """AI 调用失败，message 写给人看。"""


async def _chat(messages: list[dict[str, str]], *, temperature: float = 0.5,
                max_tokens: int = 1600) -> dict[str, Any]:
    """走统一层（``hub.ai_service``）：统一 provider 路由 / 重试 / 超时。

    ★ 外部函数签名一律不变 —— 这里只是把底层换掉。
      档案上下文由统一层按需注入（各模块的 ``ask`` 走 ``chat_with_profile``）。
    """
    try:
        d = await ai_service.chat(
            messages,
            temperature=temperature,
            max_tokens=max(max_tokens, 3200),
        )
    except ai_service.AIServiceError as e:
        raise FinanceAIError(str(e)) from e
    reason = ai_service.empty_text_error(d)
    if reason:
        raise FinanceAIError(reason)
    return d


async def _chat_profile(messages: list[dict[str, str]], *, temperature: float = 0.5,
                        max_tokens: int = 1600) -> dict[str, Any]:
    """带个人档案的对话。

    ★ 「问答」要注入档案 —— 模型得知道用户的风险偏好、收入结构、
      家庭情况，才谈得上「结合这个家庭真实的财务数据」。
    """
    try:
        d = await ai_service.chat_with_profile(
            messages,
            temperature=temperature,
            max_tokens=max(max_tokens, 3200),
        )
    except ai_service.AIServiceError as e:
        raise FinanceAIError(str(e)) from e
    reason = ai_service.empty_text_error(d)
    if reason:
        raise FinanceAIError(reason)
    return d


# ================================================================
# 1. 财务诊断
# ================================================================
_DIAG_SYSTEM = """你是一位资深家庭理财顾问，服务对象是一位 34 岁的制造业管理者（美的集团 GTM 部长），
家里四口人（妻子、女儿、母亲）。他的偏好是**简洁直接、数据支撑、结果导向**，
讨厌浮夸和冗长说教。

请基于给定的家庭财务数据做诊断，要求：
1. **开门见山**：第一句就给结论，不要铺垫。
2. **数据说话**：每个判断都要引用具体数字（金额/百分比）。
3. **可执行**：每条建议都要有具体动作，不要"建议理性消费"这种废话。
4. **不越界**：不要虚构没给的数据，不要给具体股票代码或买卖点。
5. **口语化中文**，用短句，可以用「～」这种轻松语气。

输出 Markdown，结构：
## 一句话结论
## 三个最该改的地方（每条：问题 → 数字依据 → 具体动作）
## 做得好、继续保持的地方（1-2 条）
"""


async def diagnose(summary: dict[str, Any], budget: dict[str, Any],
                   health: dict[str, Any]) -> dict[str, Any]:
    """给家庭财务状况做一次诊断。"""
    ctx = {
        "月份": budget.get("month"),
        "收入": summary.get("income", {}).get("total"),
        "稳定收入": summary.get("income", {}).get("stable"),
        "支出": summary.get("expense", {}).get("total"),
        "成员自由额度": summary.get("free_allocated"),
        "本月沉淀": summary.get("net_saved"),
        "储蓄率%": summary.get("saving_rate"),
        "总资产": summary.get("total_assets"),
        "预算规则": budget.get("rule_name"),
        "储蓄目标": budget.get("saving_target"),
        "预算明细": [
            {"分类": r["category"], "预算": r["budget"], "实际": r["actual"],
             "超支": r["over"], "类型": r["kind"]}
            for r in budget.get("rows", [])
        ],
        "体检分数": health.get("score"),
        "体检等级": health.get("grade"),
        "体检问题": [{"标题": i["title"], "详情": i["detail"]}
                     for i in health.get("issues", [])],
        "年化": health.get("summary", {}).get("annualized"),
        "年化目标": K.TARGET_ANNUAL_RETURN,
    }
    try:
        res = await _chat([
            {"role": "system", "content": _DIAG_SYSTEM},
            {"role": "user", "content": "家庭财务数据：\n"
             + json.dumps(ctx, ensure_ascii=False, indent=1)
             + "\n\n请做诊断。"},
        ], temperature=0.4, max_tokens=1800)
    except FinanceAIError as e:
        raise FinanceAIError(str(e))
    return {"text": res.get("text", ""),
            "provider": res.get("provider", ""),
            "model": res.get("model", "")}


# ================================================================
# 2. 资产配置建议
# ================================================================
_ALLOC_SYSTEM = """你是一位资产配置顾问，擅长把复杂的家庭财务讲成人话。

给定：家庭总资产、风险画像、目标年化、以及一套系统算出来的六大类目标配比。

请输出：
1. **这套配比合不合适** —— 针对这个家庭的实际情况说（年龄、孩子小、有房贷/没有、有没有保险）
2. **预期年化能不能到目标** —— 如果到不了，诚实说，并给出两条现实路径
3. **再平衡怎么做** —— 具体到先动哪一类、动多少
4. **一个风险提醒** —— 最重要的一条

要求：简洁、数据支撑、给具体数字。不要虚构行情，不要推荐具体产品。
"""


async def allocation_advice(sol: dict[str, Any], summary: dict[str, Any]) -> dict[str, Any]:
    ctx = {
        "总资产": sol.get("total"),
        "风险画像": sol.get("profile_label"),
        "画像说明": sol.get("profile_desc"),
        "目标年化": sol.get("target_return"),
        "预期年化": sol.get("expected_return"),
        "预期波动": sol.get("expected_volatility"),
        "能否达标": sol.get("achievable"),
        "当前配置%": sol.get("current_pct"),
        "目标配置": [
            {"类别": r["label"], "目标%": r["target_pct"], "当前%": r["current_pct"],
             "偏离": r["drift"], "动作": r["action"], "理由": r["reason"]}
            for r in sol.get("rows", [])
        ],
        "月收入": summary.get("income", {}).get("total"),
        "月支出": summary.get("expense", {}).get("total"),
        "家庭人数": len(summary.get("members") or []),
        "孩子月龄提示": "女儿 2024-12-29 出生，目前不足 2 岁",
    }
    try:
        res = await _chat([
            {"role": "system", "content": _ALLOC_SYSTEM},
            {"role": "user", "content": "配置方案：\n"
             + json.dumps(ctx, ensure_ascii=False, indent=1)
             + "\n\n请给建议。"},
        ], temperature=0.4, max_tokens=1600)
    except FinanceAIError as e:
        raise FinanceAIError(str(e))
    return {"text": res.get("text", ""),
            "provider": res.get("provider", ""),
            "model": res.get("model", "")}


# ================================================================
# 3. 问答
# ================================================================
_ASK_SYSTEM = """你是家庭理财助理，回答要**结合这个家庭真实的财务数据**，
不要泛泛而谈。回答简短、具体、可执行。

**数据边界**：只能引用给到的数据。没给的数据（比如具体房价、具体基金代码）
不要编造，需要就明确说「这个我这边没有数据」。
"""


async def ask(question: str, context: dict[str, Any]) -> dict[str, Any]:
    q = str(question or "").strip()
    if not q:
        raise FinanceAIError("问题不能为空")
    try:
        res = await _chat_profile([
            {"role": "system", "content": _ASK_SYSTEM},
            {"role": "user", "content": "我的家庭财务状况：\n"
             + json.dumps(context, ensure_ascii=False, indent=1)
             + f"\n\n问题：{q}"},
        ], temperature=0.4, max_tokens=1200)
    except FinanceAIError as e:
        raise FinanceAIError(str(e))
    return {"answer": res.get("text", ""),
            "provider": res.get("provider", ""),
            "model": res.get("model", "")}

async def ask_stream(question: str, context: dict[str, Any]
                     ) -> AsyncIterator[str]:
    """★ 流式问答（逐段文本）。签名与 ``ask`` 对齐。"""
    q = str(question or "").strip()
    if not q:
        raise FinanceAIError("问题不能为空")
    try:
        it = ai_service.stream_with_profile(
            [{"role": "system", "content": _ASK_SYSTEM},
             {"role": "user", "content": "我的家庭财务状况：\n"
              + json.dumps(context, ensure_ascii=False, indent=1)
              + f"\n\n问题：{q}"}],
            temperature=0.4, max_tokens=3200)
        async for piece in it:
            yield piece
    except ai_service.AIServiceError as e:
        raise FinanceAIError(str(e)) from e
