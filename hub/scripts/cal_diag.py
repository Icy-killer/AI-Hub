#!/usr/bin/env python3
"""★ 诊断：逐个日历读系统日历，看事件/提醒事项各有多少。

问题背景（2026-12-03）：
用户说「明天我都有会议，但取不到数据」。
实测 `fetch_events(30)` 只返回「工作」日历的 27 条 `[待办]`，
其他日历（个人/生活/日历/其他）全 0 条。

→ 需要分清：**真的没数据** vs **读取方式漏了**（比如事件存在但
  落在时间窗口外、或提醒事项（reminder）没被读）。

用法：
    ~/AI-Hub/.venv/bin/python hub/scripts/cal_diag.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from hub.modules.schedule import calendar_bridge as cb  # noqa: E402


def main() -> int:
    cals = cb.list_calendars()
    print(f"系统日历共 {len(cals)} 个：{cals}\n")
    total = 0
    for cal in cals:
        try:
            r = cb.fetch_events(days=45, calendars=[cal])
            todos = sum(1 for e in r.events if e.title.startswith("[待办]"))
            reals = len(r.events) - todos
            total += len(r.events)
            print(f"[{cal:14}] 共 {len(r.events):3} 条  "
                  f"日程 {reals:3} / 待办 {todos:3}   {r.message[:50]}")
            for e in r.events[:3]:
                print(f"      {e.start_at}  {e.title[:56]}")
        except Exception as exc:                        # noqa: BLE001
            print(f"[{cal:14}] ❌ {type(exc).__name__}: {str(exc)[:70]}")
    print(f"\n合计 {total} 条")
    return 0


if __name__ == "__main__":
    sys.exit(main())
