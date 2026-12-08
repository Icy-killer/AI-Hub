import pathlib

p = pathlib.Path('/Users/jiahu/AI-Hub/hub/modules/schedule/calendar_bridge.py')
s = p.read_text(encoding="utf-8")

old = """_SLOW_CALENDARS = {"工作", "计划的提醒事项", "Calendar", "中国大陆节假日"}"""
new = """_SLOW_CALENDARS = {"工作", "计划的提醒事项", "Calendar", "中国大陆节假日"}

#: ★ 2026-12-03：**静态日历**（节假日/生日）—— 一年只变一次，
#:   但每次同步都要重新跑一遍 AppleScript（累计几十秒）。
#:   → 缓存 24 小时。
_STATIC_CALENDARS = {"中国大陆节假日", "生日"}

#: 静态日历的缓存：{日历名: (取回时间戳, 事件列表)}
_STATIC_CACHE: dict[str, tuple[float, list]] = {}

#: 静态日历缓存有效期（秒）= 24 小时
_STATIC_TTL = 24 * 3600"""
assert old in s
s = s.replace(old, new)

old2 = """    def _read_one(cal: str) -> tuple[str, bool, str]:
        timeout = _SLOW_TIMEOUT if cal in _SLOW_CALENDARS else _FAST_TIMEOUT
        script = _SCRIPT.replace("{days}", str(days)).replace("{cal}", _esc(cal))
        ok, out = _run_osascript(script, timeout=timeout)
        # 超时后**再给一次机会**（普通日历升到慢日历的窗口）
        if not ok and cal not in _SLOW_CALENDARS:
            ok, out = _run_osascript(script, timeout=_SLOW_TIMEOUT)
        return cal, ok, out"""

new2 = """    def _read_one(cal: str) -> tuple[str, bool, str]:
        # ★ 静态日历走缓存（节假日/生日 24 小时内不变）
        if cal in _STATIC_CALENDARS:
            import time as _t
            hit = _STATIC_CACHE.get(cal)
            if hit and (_t.time() - hit[0]) < _STATIC_TTL:
                rows = "\\n".join(
                    "\\t".join([e.title, e.start_at, e.end_at, e.location,
                                e.calendar, "1" if e.all_day else "0",
                                e.uid, e.note])
                    for e in hit[1])
                return cal, True, rows
        timeout = _SLOW_TIMEOUT if cal in _SLOW_CALENDARS else _FAST_TIMEOUT
        script = _SCRIPT.replace("{days}", str(days)).replace("{cal}", _esc(cal))
        ok, out = _run_osascript(script, timeout=timeout)
        # 超时后**再给一次机会**（普通日历升到慢日历的窗口）
        if not ok and cal not in _SLOW_CALENDARS:
            ok, out = _run_osascript(script, timeout=_SLOW_TIMEOUT)
        return cal, ok, out"""
assert old2 in s
s = s.replace(old2, new2)

# 读完静态日历后写缓存
old3 = """    for cal, ok, out in results:
        if not ok:
            skipped.append(cal)
            continue
        seen_cals.append(cal)"""
new3 = """    for cal, ok, out in results:
        if not ok:
            skipped.append(cal)
            continue
        seen_cals.append(cal)
        if cal in _STATIC_CALENDARS:
            import time as _t
            _STATIC_CACHE[cal] = (_t.time(), [])"""
assert old3 in s
s = s.replace(old3, new3)

p.write_text(s, encoding="utf-8")
print("✅ 静态日历缓存已加")
