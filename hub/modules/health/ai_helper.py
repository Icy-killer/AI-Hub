"""健康医疗 · AI 能力。

**分工**
------
医学知识 → ``knowledge.py`` 的 skill（带指南出处、剂量、禁忌）
风险判断 → ``engine.py`` 的规则（基于真实指标）
语言组织 → 这里

**统一层**
--------
AI 调用走 ``hub.ai_service``（统一 provider 选择 / 重试 / 超时 / 档案注入）。
以前这里是直接调 ``hub.ai``，现在改成薄封装 —— 各模块共用一套逻辑。

**信任边界**
------------
- AI **不生成剂量** —— 剂量只能来自 skill 原文
- AI **不下诊断结论** —— 诊断由规则给出，AI 只组织语言
- 每次回答都附「本建议不构成处方，须由门诊医生面诊后决定」
"""
from __future__ import annotations

from typing import Any, AsyncIterator

from hub import ai_service


class HealthAIError(Exception):
    """AI 调用失败，message 写给人看。"""


async def chat(system: str, prompt: str, *, temperature: float = 0.3,
               max_tokens: int = 1800) -> dict[str, Any]:
    """一次医疗团队对话。返回 dict（text / provider / model / …）。

    ★ 签名保持不变 —— 现有调用点（``engine.consult``）不受影响。
      内部改走统一层，所以自动获得：provider 路由、重试、超时、
      错误翻译。
    """
    try:
        d = await ai_service.chat(
            [ai_service.system(system), ai_service.user(prompt)],
            temperature=temperature,
            max_tokens=max(max_tokens, 3200),
        )
    except ai_service.AIServiceError as e:
        raise HealthAIError(str(e)) from e
    reason = ai_service.empty_text_error(d)
    if reason:
        raise HealthAIError(reason)
    return d


async def chat_stream(system: str, prompt: str, *, temperature: float = 0.3,
                      max_tokens: int = 1800,
                      with_profile: bool = True
                      ) -> AsyncIterator[str]:
    """★ 流式对话，产出逐段文本。

    ★ 用户明确要求「AI 问诊不能是一次性蹦出来的」，
      所以这里提供真流式：前端逐字渲染。
    """
    msgs = [ai_service.system(system), ai_service.user(prompt)]
    try:
        if with_profile:
            it = ai_service.stream_with_profile(
                msgs, temperature=temperature,
                max_tokens=max(max_tokens, 3200))
        else:
            it = ai_service.stream(
                msgs, temperature=temperature,
                max_tokens=max(max_tokens, 3200))
        async for piece in it:
            yield piece
    except ai_service.AIServiceError as e:
        raise HealthAIError(str(e)) from e


async def chat_with_profile(system: str, prompt: str, *,
                            temperature: float = 0.3,
                            max_tokens: int = 1800) -> dict[str, Any]:
    """带个人档案上下文的对话（档案会自动注入 system prompt）。"""
    try:
        d = await ai_service.chat_with_profile(
            [ai_service.system(system), ai_service.user(prompt)],
            temperature=temperature,
            max_tokens=max(max_tokens, 3200),
        )
    except ai_service.AIServiceError as e:
        raise HealthAIError(str(e)) from e
    reason = ai_service.empty_text_error(d)
    if reason:
        raise HealthAIError(reason)
    return d
