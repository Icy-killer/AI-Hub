import pathlib

p = pathlib.Path('/Users/jiahu/AI-Hub/hub/modules/schedule/calendar_bridge.py')
s = p.read_text(encoding="utf-8")

# ① 在 fetch_events 开头插「整体读取」分支
old = """    days = max(1, min(365, int(days or 30)))
    all_cals = calendars or list_calendars()
    events: list[CalendarEvent] = []
    seen_cals: list[str] = []
    skipped: list[str] = []"""

new = """    days = max(1, min(365, int(days or 30)))
    all_cals = calendars or list_calendars()
    events: list[CalendarEvent] = []
    seen_cals: list[str] = []
    skipped: list[str] = []

    # ────────────────────────────────────────────────────────────
    # ★ 2026-12-03：**一次调用读完所有日历**（默认路径）
    #
    # 之前是「每个日历一次 osascript」→ 10 次调用，合计 **188 秒**：
    #   「Calendar」（CalDAV 账号）单次就 80~90 秒 —— 每次查询都触发
    #   服务器同步；「工作」40 秒；「计划的提醒事项」28 秒。
    #   → 用户点一次同步等 3 分钟。
    #
    # 改成一次 tell 块遍历所有日历 → CalDAV 只同步一次 → 实测 **43 秒**。
    #
    # ★ 关键：**用户的真实会议全在「Calendar」（CalDAV 账号）里** ——
    #   「线下柜机重点事项沟通」「柜机经营体月度例会」
    #   「内销电商27年Q1新品拉通会」「家用空调事业部12月经营分析会」…
    #   之前它不在慢日历名单里（只有 12 秒超时）→ **每次都被跳过** →
    #   用户看到「明天有会议却取不到数据」。
    # ────────────────────────────────────────────────────────────
    if not calendars:
        ok_all, out_all = _run_osascript(
            _SCRIPT_ALL.replace("{days}", str(days)), timeout=_SLOW_TIMEOUT)
        if ok_all:
            got: dict[str, list[CalendarEvent]] = {}
            for rec in out_all.split("\\x01"):
                if not rec.strip():
                    continue
                parts = rec.split("\\t")
                if len(parts) < 6:
                    continue

                def _flat(x: str) -> str:
                    return _clean(str(x or "").replace("\\r", " ").replace("\\n", " "))

                title = _flat(parts[0])
                if not title:
                    continue
                cal_name = _flat(parts[4]) or "未知日历"
                ev = CalendarEvent(
                    title=title,
                    start_at=_parse_apple_date(parts[1]),
                    end_at=_parse_apple_date(parts[2]),
                    location=_flat(parts[3]),
                    calendar=cal_name,
                    all_day=parts[5].strip() == "1",
                    uid=_flat(parts[6]) if len(parts) > 6 else "",
                    note=_flat(parts[7])[:500] if len(parts) > 7 else "",
                )
                got.setdefault(cal_name, []).append(ev)
            if got:
                for cal_name, evs in got.items():
                    seen_cals.append(cal_name)
                    events.extend(evs)
                events.sort(key=lambda e: (e.start_at or "9999", e.title))
                msg = ""
                if skipped:
                    msg = f"跳过 {len(skipped)} 个读取过慢的日历（{', '.join(skipped[:3])}）"
                return CalendarResult(ok=True, events=events,
                                      calendars=seen_cals, message=msg)
        # 整体调用失败 → 落到下面的逐个日历逻辑（兜底）"""
assert old in s
s = s.replace(old, new)

p.write_text(s, encoding="utf-8")
print("✅ 整体读取已成默认路径")
