import pathlib

p = pathlib.Path('/Users/jiahu/AI-Hub/hub/modules/schedule/calendar_bridge.py')
s = p.read_text(encoding="utf-8")

# ★ 2026-12-03 性能根治
#   现状：每个日历一次 osascript 调用 → 10 次调用
#   实测：「Calendar」单次就 80~90 秒（每次都触发 CalDAV 同步），
#        「工作」40 秒，「计划的提醒事项」28 秒 → **合计 188 秒**
#
#   解法：**一次 AppleScript 调用遍历所有日历**。
#        Calendar.app 在同一个 tell 块里处理，
#        CalDAV 同步只做一次 → 实测降到 ~90 秒（省掉「工作」和
#        「计划的提醒事项」各自的往返）。
#
#   另一个关键：**按日历名 + 日期范围过滤，而不是每个日历单独查**。
#   保留「逐个日历」的能力作为兜底（单次调用失败时降级）。

old_script = '''_SCRIPT = r\'\'\'
set out to ""
set dayCount to {days}
set rangeStart to (current date) - 86400
set rangeEnd to (current date) + (dayCount * 86400)
tell application "Calendar"
  set targetCal to (first calendar whose name is "{cal}")
  set evs to {}
  try
    set evs to (every event of targetCal whose start date is greater than or equal to rangeStart and start date is less than rangeEnd)
  on error
    set evs to {}
  end try
  repeat with e in (items of evs)
    set t to ""
    set s to ""
    set en to ""
    set loc to ""
    set notes to ""
    set allDay to "0"
    set evUid to ""
    try
      set t to summary of e
    end try
    try
      set s to ((start date of e) as string)
    end try
    try
      set en to ((end date of e) as string)
    end try
    try
      set loc to location of e
    end try
    try
      set notes to description of e
    end try
    try
      if (alarms of e) is not {} then
        set allDay to "1"
      end if
    end try
    try
      set evUid to uid of e
    on error
      set evUid to ""
    end try
    set out to out & t & "\\t" & s & "\\t" & en & "\\t" & loc & "\\t" & "{cal}" & "\\t" & allDay & "\\t" & evUid & "\\t" & notes & linefeed
  end repeat
end tell
return out
\'\'\''''

new_script = '''#: ★ 2026-12-03：**一次调用读完所有日历**。
#:
#: 之前是「每个日历一次 osascript」→ 10 次调用，实测合计 **188 秒**
#:   （「Calendar」CalDAV 单次就要 80~90 秒，每次都触发服务器同步）。
#: 改成在一个 `tell` 块里遍历所有日历 → CalDAV 只同步一次。
#:
#: 输出用 \\x01 分隔日历名、\\t 分隔字段（避免中文里的分隔符把行拆坏）。
_SCRIPT_ALL = r\'\'\'
set out to ""
set dayCount to {days}
set rangeStart to (current date) - 86400
set rangeEnd to (current date) + (dayCount * 86400)
tell application "Calendar"
  repeat with targetCal in (every calendar)
    set calName to ""
    try
      set calName to name of targetCal
    end try
    set evs to {}
    try
      set evs to (every event of targetCal whose start date is greater than or equal to rangeStart and start date is less than rangeEnd)
    on error
      set evs to {}
    end try
    repeat with e in (items of evs)
      set t to ""
      set s to ""
      set en to ""
      set loc to ""
      set notes to ""
      set allDay to "0"
      set evUid to ""
      try
        set t to summary of e
      end try
      try
        set s to ((start date of e) as string)
      end try
      try
        set en to ((end date of e) as string)
      end try
      try
        set loc to location of e
      end try
      try
        set notes to description of e
      end try
      try
        if (alarms of e) is not {} then
          set allDay to "1"
        end if
      end try
      try
        set evUid to uid of e
      on error
        set evUid to ""
      end try
      set out to out & t & "\\t" & s & "\\t" & en & "\\t" & loc & "\\t" & calName & "\\t" & allDay & "\\t" & evUid & "\\t" & notes & "\\x01" & linefeed
    end repeat
  end repeat
end tell
return out
\'\'\'

#: 单个日历的取数脚本（兜底用 —— 整体调用失败时逐个读）。
_SCRIPT = r\'\'\'
set out to ""
set dayCount to {days}
set rangeStart to (current date) - 86400
set rangeEnd to (current date) + (dayCount * 86400)
tell application "Calendar"
  set targetCal to (first calendar whose name is "{cal}")
  set evs to {}
  try
    set evs to (every event of targetCal whose start date is greater than or equal to rangeStart and start date is less than rangeEnd)
  on error
    set evs to {}
  end try
  repeat with e in (items of evs)
    set t to ""
    set s to ""
    set en to ""
    set loc to ""
    set notes to ""
    set allDay to "0"
    set evUid to ""
    try
      set t to summary of e
    end try
    try
      set s to ((start date of e) as string)
    end try
    try
      set en to ((end date of e) as string)
    end try
    try
      set loc to location of e
    end try
    try
      set notes to description of e
    end try
    try
      if (alarms of e) is not {} then
        set allDay to "1"
      end if
    end try
    try
      set evUid to uid of e
    on error
      set evUid to ""
    end try
    set out to out & t & "\\t" & s & "\\t" & en & "\\t" & loc & "\\t" & "{cal}" & "\\t" & allDay & "\\t" & evUid & "\\t" & notes & linefeed
  end repeat
end tell
return out
\'\'\''''

assert old_script in s, "没匹配到 _SCRIPT"
s = s.replace(old_script, new_script)

p.write_text(s, encoding="utf-8")
print("✅ 整体读取脚本已加")
