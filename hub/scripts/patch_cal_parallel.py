import pathlib

p = pathlib.Path('/Users/jiahu/AI-Hub/hub/modules/schedule/calendar_bridge.py')
s = p.read_text(encoding="utf-8")

# ① 超时再放宽
old = """_SLOW_TIMEOUT = 75.0"""
new = """#: ★ 2026-12-03 实测：「Calendar」（CalDAV 账号）要 **91 秒**才能读完
#:   —— 原来 12 秒 → 每次都被当成「读不到」跳过 → 用户的真实会议全丢了。
#:   现在给 150 秒；配合下面的**并行读取**，总耗时不再叠加。
_SLOW_TIMEOUT = 150.0"""
assert old in s
s = s.replace(old, new)

# ② 并行读各日历
old2 = """    for cal in all_cals:
        # ★ 「工作」/「Calendar」这类大日历要 12~40 秒（跟窗口大小无关），
        #   所以给更宽的超时；其余日历很快。
        timeout = _SLOW_TIMEOUT if cal in _SLOW_CALENDARS else _FAST_TIMEOUT
        ok, out = _run_osascript(
            _SCRIPT.replace("{days}", str(days)).replace("{cal}", _esc(cal)),
            timeout=timeout)
        # ★ 超时后**再给一次机会**（更宽的窗口）——
        #   CalDAV 日历偶尔会因为网络同步慢而第一次读不到。
        if not ok and cal not in _SLOW_CALENDARS:
            ok, out = _run_osascript(
                _SCRIPT.replace("{days}", str(days)).replace("{cal}", _esc(cal)),
                timeout=_SLOW_TIMEOUT)
        if not ok:
            skipped.append(cal)
            continue
        seen_cals.append(cal)
        for line in out.splitlines():
            if not line.strip():
                continue
            parts = line.split("\\t")
            if len(parts) < 6:
                continue
            title = parts[0].strip()
            if not title:
                continue
            events.append(CalendarEvent(
                title=_clean(title),
                start_at=_parse_apple_date(parts[1]),
                end_at=_parse_apple_date(parts[2]),
                location=_clean(parts[3]),
                calendar=_clean(parts[4]) or cal,
                all_day=parts[5].strip() == "1",
                uid=_clean(parts[6]) if len(parts) > 6 else "",
                note=_clean(parts[7])[:500] if len(parts) > 7 else "",
            ))"""

new2 = """    # ★ 2026-12-03：**并行读各日历**（原来是串行）
    #   串行时总耗时 = 各日历之和（「工作」40s +「Calendar」91s + …）
    #   → 同步要 2 分钟以上，用户点一次等两分钟。
    #   并行后 = 最慢的那个（≈91s）。
    #   ★ 「Calendar」要 91 秒（CalDAV 账号同步慢），
    #     原来只给 12 秒 → **每次都被当成「读不到」跳过** → 真实会议全丢。
    def _read_one(cal: str) -> tuple[str, bool, str]:
        timeout = _SLOW_TIMEOUT if cal in _SLOW_CALENDARS else _FAST_TIMEOUT
        script = _SCRIPT.replace("{days}", str(days)).replace("{cal}", _esc(cal))
        ok, out = _run_osascript(script, timeout=timeout)
        # 超时后**再给一次机会**（普通日历升到慢日历的窗口）
        if not ok and cal not in _SLOW_CALENDARS:
            ok, out = _run_osascript(script, timeout=_SLOW_TIMEOUT)
        return cal, ok, out

    results: list[tuple[str, bool, str]] = []
    if len(all_cals) > 1:
        try:
            import concurrent.futures as _cf
            with _cf.ThreadPoolExecutor(max_workers=min(6, len(all_cals))) as ex:
                futs = {ex.submit(_read_one, c): c for c in all_cals}
                for fu in _cf.as_completed(futs):
                    try:
                        results.append(fu.result())
                    except Exception:                # noqa: BLE001
                        results.append((futs[fu], False, ""))
        except Exception:                            # noqa: BLE001
            results = []
    if not results:
        # 线程池不可用 → 退回串行
        for cal in all_cals:
            results.append(_read_one(cal))

    for cal, ok, out in results:
        if not ok:
            skipped.append(cal)
            continue
        seen_cals.append(cal)
        for line in out.splitlines():
            if not line.strip():
                continue
            parts = line.split("\\t")
            if len(parts) < 6:
                continue
            title = parts[0].strip()
            if not title:
                continue
            events.append(CalendarEvent(
                title=_clean(title),
                start_at=_parse_apple_date(parts[1]),
                end_at=_parse_apple_date(parts[2]),
                location=_clean(parts[3]),
                calendar=_clean(parts[4]) or cal,
                all_day=parts[5].strip() == "1",
                uid=_clean(parts[6]) if len(parts) > 6 else "",
                note=_clean(parts[7])[:500] if len(parts) > 7 else "",
            ))"""
assert old2 in s
s = s.replace(old2, new2)

p.write_text(s, encoding="utf-8")
print("✅ 并行读取 + 超时放宽已接入")
