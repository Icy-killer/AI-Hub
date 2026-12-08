"""新闻讯息 · AI 辅助。

**模型一律走工作台的 `hub.ai`**，本模块不自己读 `.env`、不自己配 API key。

用途：
  - 对采集到的条目做摘要（提要 / 观察）
  - 对条目做栏目分类与分级（[官]/[权威]/[二手]）
  - 生成中性视角的「编者观察」（旧品牌名已去掉）

AI 不可用时**降级为不调用**（返回 None），绝不阻塞出报。
"""
from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from hub.ai import AIError, ai
from hub import ai_service


def _run(coro: Any) -> Any:
    """在同步上下文里跑异步调用。"""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    # 已在事件循环里（例如 FastAPI 请求内）——丢到线程里跑
    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(lambda: asyncio.run(coro)).result()


def _complete(prompt: str, *, temperature: float, max_tokens: int) -> str:
    """统一层的一次性调用（同步包装）。

    ★ 新闻摘要/分类是**批处理**任务，不需要档案上下文 ——
      所以走 ``ai_service.chat``（不注入档案），保持轻量。
    """
    try:
        d = _run(ai_service.chat(
            [{"role": "user", "content": prompt}],
            temperature=temperature,
            max_tokens=max_tokens,
        ))
    except Exception:                   # noqa: BLE001 — AI 不可用不该阻塞出报
        raise
    return str(d.get("text") or "")


def _extract_json(text: str) -> Any:
    """从模型输出里抠出 JSON（容忍 ```json 包裹和前后废话）。"""
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(.+?)```", t, re.S)
    if m:
        t = m.group(1).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass
    # 退化：找第一个 { 或 [ 到最后一个 }
    for op, cl in (("{", "}"), ("[", "]")):
        i, j = t.find(op), t.rfind(cl)
        if i != -1 and j > i:
            try:
                return json.loads(t[i:j + 1])
            except json.JSONDecodeError:
                continue
    return None


# ---------------------------------------------------------------- 对外


def summarize(title: str, body: str, max_words: int = 60) -> str | None:
    """把一条新闻压成一句话提要。失败返回 None。"""
    prompt = (
        "你是中文新闻编辑。把下面这条新闻压成一句不超过 "
        f"{max_words} 字的中文提要，只讲事实，不要评论，不要加前缀。\n\n"
        f"标题：{title}\n正文：{body}"
    )
    try:
        text = _complete(prompt, temperature=0.3, max_tokens=300)
    except (AIError, Exception):        # noqa: BLE001 — AI 不可用不该阻塞出报
        return None
    return text.strip() or None


def editor_note(title: str, body: str, max_words: int = 90) -> str | None:
    """生成一段中性「编者观察」。**不含任何品牌名或特定视角署名**。"""
    prompt = (
        "你是中文报纸的评论员。就下面这条新闻写一段观察，"
        f"不超过 {max_words} 字。语气克制、就事论事，"
        "不要出现任何个人/机构/产品的名字作为署名，不要提到日报名称，"
        "不要使用任何专有标识或品牌名。只输出观察正文。\n\n"
        f"标题：{title}\n正文：{body}"
    )
    try:
        text = _complete(prompt, temperature=0.6, max_tokens=400).strip()
    except Exception:                   # noqa: BLE001
        return None
    # 双保险：模型偶尔会跑偏塞进品牌名
    from .render import neutralize
    return neutralize(text) or None


def classify(title: str, body: str) -> tuple[str, str] | None:
    """返回 (栏目, 分级)。分级 ∈ 官 / 权威 / 二手。失败返回 None。"""
    prompt = (
        "判断下面这条中文新闻的栏目与来源分级。\n"
        "栏目只能从这些里选一个：产业与经营 / 本地·区域 / AI与科技 / 国际地缘与大宗 / 政经·民生·生态。\n"
        "分级只能从这些里选一个：官 / 权威 / 二手。\n"
        '只输出 JSON，形如 {"section":"AI与科技","grade":"权威"}。\n\n'
        f"标题：{title}\n正文：{body}"
    )
    try:
        text = _complete(prompt, temperature=0.1, max_tokens=200)
    except Exception:                   # noqa: BLE001
        return None
    d = _extract_json(text)
    if not isinstance(d, dict):
        return None
    section = str(d.get("section") or "").strip()
    grade = str(d.get("grade") or "").strip()
    if section not in ("产业与经营", "本地·区域", "AI与科技",
                       "国际地缘与大宗", "政经·民生·生态"):
        section = "政经·民生·生态"
    if grade not in ("官", "权威", "二手"):
        grade = "二手"
    return section, grade


def last_ai_info() -> tuple[str, str]:
    """返回最近一次调用用的 (provider, model)，用于记录到跑批日志。"""
    cfg = ai.config()
    route = str(cfg.get("route") or "local")
    model = ""
    for p in cfg.get("providers", []):
        if p.get("id") == route:
            model = str(p.get("model") or "")
            break
    return route, model
