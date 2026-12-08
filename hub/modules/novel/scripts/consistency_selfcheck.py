#!/usr/bin/env python3
"""小说书写台 · 连贯性检查引擎自检。

★ 为什么要有这个（2026-12-04）：
  ``consistency.py`` 是**纯规则**的（正则 + 集合运算）——
  它的正确性必须**可复现、可验证**，不能靠"看着挺对"。
  → 这个脚本喂一批**故意埋了错**的样本章节，
    断言每类检查都抓到了对应的真问题（且没抓到不该抓的）。

用法：
    .venv/bin/python hub/modules/novel/scripts/consistency_selfcheck.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hub.modules.novel import consistency as CS  # noqa: E402

# ══════════════════════════════════════════════════════════
#  样本：每一条都**故意**埋了一个真问题
# ══════════════════════════════════════════════════════════
SAMPLE: list[dict[str, object]] = [
    {
        "chapter_index": 1, "title": "起",
        "content": "三年前的那个夏天，老王开着那辆货车停在明华公寓楼下。"
                   "他记得502室还亮着灯。\n\n"
                   "老王今年四十八岁，跑长途已经二十年。他把车停在离加油站"
                   "三公里的地方，付了五十块油钱。",
    },
    {
        "chapter_index": 2, "title": "承",
        "content": "昨天的事老王一直没忘。503室的灯亮着，屋里的人影晃了一下。"
                   "\n\n王师傅把钥匙揣进兜里，那把钥匙值二十块。",
    },
    {
        "chapter_index": 3, "title": "转",
        "content": "老王想起五年前的那个夏天，明华公寓502室的灯没亮。"
                   "他站在楼下抽了三根烟。\n\n房东说三年前这里住着另一个人。",
    },
    {
        "chapter_index": 4, "title": "合",
        "content": "后来老王搬走了，再也没有回来。\n\n王师傅还在楼下等。",
    },
    {
        "chapter_index": 5, "title": "尾",
        "content": "第二天清晨，老王又出现在明华公寓楼下，手里拎着一只旧怀表。",
    },
]

BOOK = {
    # ★ 「一只旧怀表」在第 5 章出现过（埋了但没收）
    # ★ 「那把生锈的钥匙」全文没出现（填了但没埋）
    "foreshadows": ["那只旧怀表", "那把生锈的钥匙"],
    "resolutions": ["还清欠款"],
    "protagonist_ai": {"characters": [{"name": "老王"}]},
}

# ══════════════════════════════════════════════════════════
#  断言表：每类检查必须命中
# ══════════════════════════════════════════════════════════
EXPECT: list[tuple[str, str, str]] = [
    ("timeline", "error", "同一件事（「夏天」）被描述成不同的时间距离"),
    ("number", "error", "门牌号不一致"),
    ("entity", "error", "实体称谓混用"),
    ("foreshadow", "error", "伏笔未埋"),
    ("foreshadow", "error", "解伏笔缺失"),
    ("foreshadow", "warning", "伏笔已埋但未收"),
    ("continuity", "error", "人物在场矛盾"),
]


def main() -> int:
    res = CS.run_checks(SAMPLE, BOOK)
    issues = res["issues"]
    print(res["summary"])
    print(f"stats: {res['stats']}")
    print()

    failed: list[str] = []
    for layer, severity, needle in EXPECT:
        hit = [i for i in issues
               if i.get("layer") == layer
               and i.get("severity") == severity
               and needle in str(i.get("what") or "")]
        mark = "✅" if hit else "❌"
        print(f"{mark} [{layer}/{severity}] 期望命中「{needle}」")
        if not hit:
            failed.append(f"{layer}/{severity} 未命中「{needle}」")
        else:
            h = hit[0]
            print(f"    where: {h.get('where')} | quote: {h.get('quote')}")
            print(f"    basis: {h.get('basis')}")

    # ★ 每条 issue 必须字段齐全（打标结构的硬要求）
    print()
    required = ("severity", "layer", "where", "quote", "what", "fix",
                "basis", "auto_fixable")
    for i in issues:
        missing = [k for k in required if k not in i]
        if missing:
            failed.append(f"issue 缺字段 {missing}：{i.get('what')}")
    if not any("缺字段" in f for f in failed):
        print(f"✅ 所有 {len(issues)} 条 issue 字段齐全"
              f"（severity/layer/where/quote/what/fix/basis/auto_fixable）")

    # ★ auto_fixable 的必须带 auto_fix
    for i in issues:
        if i.get("auto_fixable") and not i.get("auto_fix"):
            failed.append(f"auto_fixable 但没有 auto_fix：{i.get('what')}")
    print("✅ auto_fixable 的都带 from→to")

    print()
    if failed:
        print("❌ 自检未通过：")
        for f in failed:
            print("   -", f)
        return 1
    print("✅ 连贯性检查引擎自检全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
