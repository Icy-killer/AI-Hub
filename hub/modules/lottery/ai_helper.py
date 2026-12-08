"""彩票预判 · AI 能力。

**分工**
-------
统计特征 → ``engine.py`` 的算法（可复算，确定性）
玄学属性 → ``knowledge.py`` 的映射表（固定表）
语言组织 → 这里

**信任边界**
------------
- AI **不生成号码** —— 号码只能来自引擎的统计排序
- AI **不给中奖概率** —— 只能说「这是统计特征描述」
- AI **不把玄学说成科学** —— 每次都带上玄学免责声明
- AI 不可用时降级为纯规则文案，接口照样返回
"""
from __future__ import annotations

from typing import Any

from hub import ai_service


class LotteryAIError(Exception):
    """AI 调用失败，message 写给人看。"""


SYSTEM = """你是一个彩票数据分析师。

**你的角色**：把已经算好的统计结果翻译成人话，让用户看懂每个号码被排序出来的理由。

**绝对不能做的事**：
1. 不能自己编造或修改号码 —— 号码和分数都是上游算好的，你只负责解释
2. 不能给出「中奖概率」「必中」「大概率」「机会很大」这类说法 —— 彩票是独立随机事件，历史数据无法预测未来
3. 不能把玄学（五行、卦象）说成有预测效力 —— 必须标注为「趣味参考」
4. 不能给出投注建议、金额建议、鼓励多买
5. 不能暗示这些号码比随机选号更容易中奖 —— **选号方式完全不改变中奖概率**
6. 不能暗示长期玩下去能回本或赚钱 —— **返奖率约 50%，净期望必然为负**

**必须做到的事**：
- 开头第一句就说清楚：这只是统计特征的排序参考，不是中奖概率
- 结尾必须明确写：净期望为负、长期投入必然亏损、不构成投注建议

**风格**：简洁、有条理，用列表。不要说教，风险提示要具体（给出期望收益的数字），不要空泛地说「注意风险」。
"""


async def chat(system: str, prompt: str, *, temperature: float = 0.4,
               max_tokens: int = 1600) -> dict[str, Any]:
    """调一次 LLM。失败抛 ``LotteryAIError``（上层降级）。"""
    try:
        d = await ai_service.chat(
            [{"role": "system", "content": system},
             {"role": "user", "content": prompt}],
            temperature=temperature, max_tokens=max(max_tokens, 3200))
    except ai_service.AIServiceError as e:
        raise LotteryAIError(str(e)) from e
    reason = ai_service.empty_text_error(d)
    if reason:
        raise LotteryAIError(reason)
    return d


async def chat_stream(system: str, prompt: str, *, temperature: float = 0.4,
                      max_tokens: int = 1600) -> AsyncIterator[str]:
    """★ 流式 AI 解读（逐段文本）。签名与 ``chat`` 对齐。"""
    try:
        it = ai_service.stream(
            [{"role": "system", "content": system},
             {"role": "user", "content": prompt}],
            temperature=temperature, max_tokens=max(max_tokens, 3200))
        async for piece in it:
            yield piece
    except ai_service.AIServiceError as e:
        raise LotteryAIError(str(e)) from e


def build_prompt(payload: dict[str, Any]) -> str:
    """把排序结果拼成给 LLM 的提示词。

    ★ 只给引擎算好的数字，不让模型自己推理号码。
    ★ 一定要把**期望收益**的数字也喂进去 —— 否则 AI 只会说
      「这些号码很有特征」，不会告诉用户净期望是负的。
    """
    import json
    lines = [
        f"玩法：{payload.get('game_name')}（{payload.get('game')}）",
        f"目标期号（仅作标签，不代表能预测）：{payload.get('target_issue')}",
        f"排序方法：{payload.get('method_label')}",
        f"依据期数：{payload.get('draw_count')}，数据来源：{payload.get('data_source')}",
        f"模型强度（内部一致性分数，**不是中奖概率**）：{payload.get('confidence')}",
        "",
        "排序号码：",
    ]
    picks = payload.get("picks") or {}
    for zone, nums in picks.items():
        lines.append(f"  {zone}: {', '.join(str(x) for x in nums)}")

    # ★ 期望收益 —— 让 AI 能说出具体的亏损数字
    groups = payload.get("groups") or []
    if groups:
        ex = groups[0].get("expectation") or {}
        lines.append("")
        lines.append("★ 期望收益（组合数学的确定值，与选哪几个号无关）：")
        lines.append(f"  单注票价：¥{ex.get('ticket_price', 2)}")
        lines.append(f"  中任意奖级的概率：{ex.get('win_pct', 0):.3f}%")
        lines.append(f"  每注期望回报：¥{ex.get('expected_payout', 0):.3f}")
        lines.append(f"  每注净期望：¥{ex.get('net_expectation', 0):.3f}")
        lines.append(f"  ROI：{ex.get('roi', 0):.1f}%")
        lines.append(f"  注数：{len(groups)}，合计投入 ¥{len(groups) * ex.get('ticket_price', 2):.0f}，"
                     f"合计净期望 ¥{len(groups) * ex.get('net_expectation', 0):.2f}")
        lines.append(f"  说明：{ex.get('note', '')}")

    lines.append("")
    lines.append("各区统计要点（卡方/均匀度/期望）：")
    for z in payload.get("zones") or []:
        lines.append(
            f"  {z.get('label')}({z.get('zone')}): 号池 {z.get('pool_size')}，"
            f"每期选 {z.get('pick')}，期初 {z.get('long_window_used')} 期，"
            f"卡方 {z.get('chi_square')}（自由度 {z.get('dof')}），"
            f"均匀度 {z.get('uniformity')}")
    lines.append("")
    lines.append("入选号码的逐个依据（最多列 8 个）：")
    detail = [d for d in (payload.get("detail") or []) if d.get("picked")]
    for d in detail[:8]:
        lines.append(f"  - {d.get('number')}（{d.get('zone_label')}）：")
        for r in (d.get("reasons") or []):
            lines.append(f"      · {r}")
    lines.append("")
    lines.append("请输出：")
    lines.append("1. 第一句先点明：这是统计特征的排序参考，不是中奖概率，也不是下期预测")
    lines.append("2. 一段 3-5 句的总览：这些号码的共同统计特征是什么")
    lines.append("3. 逐个号码的解读（简短，每个 1-2 句）")
    lines.append("4. 结尾一段「期望收益」：必须引用上面给出的净期望数字，"
                 "写明「每注净期望为负、长期投入必然亏损」，并说明选号方式不改变中奖概率、"
                 "本内容不构成投注建议")
    lines.append("")
    lines.append(f"原始数据(JSON)：{json.dumps(
        {'picks': picks, 'detail': detail[:8]}, ensure_ascii=False)}")
    return "\n".join(lines)
