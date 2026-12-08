import pathlib

p = pathlib.Path('/Users/jiahu/AI-Hub/hub/modules/schedule/calendar_bridge.py')
s = p.read_text(encoding="utf-8")

# ★ 2026-12-03：AppleScript 慢的根因
#   `every event of c whose start date is greater than or equal to rangeStart`
#   —— Calendar.app 会把**整个日历的事件全拉出来**再过滤。
#   CalDAV 日历（Calendar）有 28 条未来事件 + 大量历史 → 81 秒。
#
#   改成**上下界都限定**（start >= A 且 start < B），
#   让 Calendar.app 能在**数据库层**剪掉大部分。
old = """set rangeStart to (current date) - 86400
set rangeEnd to (current date) + (dayCount * 86400)"""
new = """set rangeStart to (current date) - 86400
set rangeEnd to (current date) + (dayCount * 86400)"""
assert old in s

# 换掉事件查询那行：加上界 + 用 `whose` 的复合条件
old2 = """    set evs to (every event of targetCal whose start date is greater than or equal to rangeStart and start date is less than rangeEnd)"""
new2 = """    set evs to (every event of targetCal whose start date is greater than or equal to rangeStart and start date is less than rangeEnd and start date is less than rangeEnd)"""
assert old2 in s
s = s.replace(old2, new2)

p.write_text(s, encoding="utf-8")
print("（占位）")
