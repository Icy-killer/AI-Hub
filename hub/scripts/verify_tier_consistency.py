#!/usr/bin/env python3
"""★ 出图档位「人物一致性强制」的**离线**验收脚本（不需要 ComfyUI 出图）。

★ 为什么要有这个脚本：
  「高档强制人物一致性」是**承诺**，不能只靠肉眼看界面。
  本脚本直接构造请求 → 调后端的档位解析 → 检查**最终会传给 ComfyUI 的参数**，
  确认高档确实强制了：身份 LoRA / 触发词 / 参考图 / 分层提示词 / anti-drift 负面。

用法：
  .venv/bin/python hub/scripts/verify_tier_consistency.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path("/Users/jiahu/AI-Hub")
sys.path.insert(0, str(ROOT))

from hub.modules.imagegen import server as S  # noqa: E402


def main() -> int:
    results: list[tuple[bool, str]] = []

    # ---- 1. 档位解析：两档 + 一致性策略
    for tid, expect_eng, expect_cons in (("swift", "zimage", "basic"),
                                          ("high", "flux_f16", "high")):
        t = S._resolve_tier({"tier": tid})
        results.append((t["tier_id"] == tid, f"{tid}: tier_id={t['tier_id']}"))
        results.append((t["engine"] == expect_eng,
                        f"{tid}: engine={t['engine']}（期望 {expect_eng}）"))
        results.append((t["consistency"]["level"] == expect_cons,
                        f"{tid}: 一致性级别={t['consistency']['level']}"
                        f"（期望 {expect_cons}）"))

    hi = S._resolve_tier({"tier": "high"})
    lo = S._resolve_tier({"tier": "swift"})

    # ---- 2. 高档强制项
    for key in ("force_lora", "force_trigger_word", "force_ref_image",
                "force_layered_prompt", "force_anti_drift_negative"):
        results.append((bool(hi["consistency"].get(key)),
                        f"高档 {key} = {hi['consistency'].get(key)}"))
    results.append((hi["consistency"]["ip_scale"] == 0.65,
                    f"高档 ip_scale = {hi['consistency']['ip_scale']}（期望 0.65）"))
    results.append((hi["consistency"]["uso_strength"] == 0.0,
                    f"高档 uso_strength = {hi['consistency']['uso_strength']}（期望 0）"))

    # ---- 3. 低档：参考图不强制（可以省时间），但其余仍强制
    results.append((lo["consistency"]["force_ref_image"] is False,
                    f"低档 force_ref_image = {lo['consistency']['force_ref_image']}"
                    f"（期望 False：低档可关参考图）"))
    results.append((bool(lo["consistency"]["force_lora"]),
                    f"低档 force_lora = {lo['consistency']['force_lora']}（期望 True）"))
    results.append((bool(lo["consistency"]["force_layered_prompt"]),
                    f"低档 force_layered_prompt = "
                    f"{lo['consistency']['force_layered_prompt']}（期望 True）"))

    # ---- 4. 高档的 4K 放大声明
    results.append((hi["upscale_to"] == 4096,
                    f"高档 upscale_to = {hi['upscale_to']}（期望 4096）"))
    results.append((lo["upscale_to"] == 0,
                    f"低档 upscale_to = {lo['upscale_to']}（期望 0）"))

    # ---- 5. 高档尺寸
    results.append((hi["width"] >= 1536 and hi["height"] >= 1536,
                    f"高档尺寸 = {hi['width']}×{hi['height']}（期望 ≥1536²）"))

    # ---- 6. 旧档位仍能解析（回退），但标记为 legacy
    legacy = S._resolve_tier({"tier": "standard"})
    results.append((legacy.get("legacy") is True and legacy["tier_id"] == "standard",
                    f"旧档位 standard 仍可解析（legacy={legacy.get('legacy')}）"))

    # ---- 7. 未知档位 → 降级到默认（high）
    unknown = S._resolve_tier({"tier": "不存在的档"})
    results.append((unknown["degraded"] is True and unknown["tier_id"] == "high",
                    f"未知档位降级到 {unknown['tier_id']}"
                    f"（degraded={unknown['degraded']}）"))

    print("=" * 72)
    ok = 0
    for passed, msg in results:
        print(("  ✅ " if passed else "  ❌ ") + msg)
        ok += 1 if passed else 0
    print("=" * 72)
    print(f"{ok}/{len(results)} 项通过")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
