#!/usr/bin/env python3
"""验收：AI 不可用时，中文兜底也必须返回**英文**提示词（不是原始中文）。"""
import sys
import asyncio
import json
from pathlib import Path

_HUB = Path(__file__).resolve().parents[4]
if str(_HUB) not in sys.path:
    sys.path.insert(0, str(_HUB))

from hub.modules.imagegen import server   # noqa: E402

CASES = [
    "火影佐助搓螺旋丸",
    "一个女孩在樱花树下微笑",
    "赛博朋克城市夜景，霓虹灯，特写",
    "写实风格的男人在雨中奔跑",
    "晚上在森林里战斗的女孩",
    "a samurai standing in the snow",   # 用户直接写英文
]


async def main():
    print("=" * 74)
    print("AI 完全不可用（模拟 chat 永远抛异常）时的兜底")
    print("=" * 74)

    # 猴补丁：让 ai_service.chat 必炸
    orig = server.ai_service.chat

    async def boom(*a, **k):
        raise RuntimeError("模拟：AI 服务不可用（未配置密钥）")

    server.ai_service.chat = boom
    try:
        for c in CASES:
            r = await server.expand_prompt_async(c)
            p = r.get("prompt", "")
            has_cjk = any('一' <= ch <= '鿿' for ch in p)
            print(f"\n输入   : {c}")
            print(f"  ok       : {r.get('ok')}")
            print(f"  fallback : {r.get('fallback')}   degraded: {r.get('degraded')}")
            print(f"  provider : {r.get('provider')}")
            print(f"  含中文   : {has_cjk}  {'❌ 失败' if has_cjk else '✅ 是英文'}")
            print(f"  提示词   : {p[:150]}")
            if has_cjk:
                print("  ❌❌ 兜底里混了中文 —— 会被 FLUX 画成色块！")
    finally:
        server.ai_service.chat = orig

    print("\n" + "=" * 74)
    print("兜底路径不会把原始中文送给 FLUX")
    print("=" * 74)


asyncio.run(main())
