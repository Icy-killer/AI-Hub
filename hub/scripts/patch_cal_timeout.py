import pathlib

p = pathlib.Path('/Users/jiahu/AI-Hub/hub/modules/schedule/calendar_bridge.py')
s = p.read_text(encoding="utf-8")

old = '''#: 这些日历本��就大，AppleScript 查询要 12~15 秒（与窗口大小无关），
#: 所以给更宽的超时，避免被当成「读不到」而跳过。
_SLOW_CALENDARS = {"工作", "计划的提醒事项"}'''

new = '''#: 这些日历本身就大，AppleScript 查询要 12~15 秒（与窗口大小无关），
#: 所以给更宽的超时，避免被当成「读不到」而跳过。
#:
#: ★ 2026-12-03 修正：**「Calendar」（CalDAV 账号日历）也必须算慢日历**。
#:   实测用户的**真实会议全在那个日历里**：
#:     12-03「线下柜机重点事项沟通」· 12-04「内销电商27年Q1新品拉通会」
#:     12-04「柜机经营体月度例会」· 12-14「家用空调事业部12月经营分析会」
#:   但它不在慢列表里 → 只有 12 秒超时 → **每次都被当成「读不到」跳过**
#:   → 用户看到「明天有会议却取不到数据」。
#:   放宽到 75 秒后实测能读到 28 条。
_SLOW_CALENDARS = {"工作", "计划的提醒事项", "Calendar", "中国大陆节假日"}

#: 慢日历的超时（秒）。CalDAV 账号同步最慢，给足时间。
_SLOW_TIMEOUT = 75.0

#: 普通日历超时（秒）。
_FAST_TIMEOUT = 20.0'''
assert old in s
s = s.replace(old, new)

old2 = """        # ★ 「工作」这类大日历本身就要 12~15 秒（跟窗口大小无关），
        #   所以给它更宽的超时；其余日历很快。
        timeout = 40.0 if cal in _SLOW_CALENDARS else 12.0
        ok, out = _run_osascript(
            _SCRIPT.replace("{days}", str(days)).replace("{cal}", _esc(cal)),
            timeout=timeout)
        if not ok:
            skipped.append(cal)
            continue"""
new2 = """        # ★ 「工作」/「Calendar」这类大日历要 12~40 秒（跟窗口大小无关），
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
            continue"""
assert old2 in s
s = s.replace(old2, new2)

p.write_text(s, encoding="utf-8")
print("✅ 超时策略已修（慢日历 75s + 失败重试）")
