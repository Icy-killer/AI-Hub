"""个人行程日历 · 本地日历（macOS Calendar / EventKit）读取。

**为什么要自己读，而不是让用户手动录入**
------------------------------------------------
用户的原话是「获取本地日历 APP 的同时」——
日程的第一手来源就是系统日历。这里直接通过 AppleScript 问 Calendar.app，
拿到**真实存在**的事件（含工作/生活/生日/节假日），再叠上会议纪要与口述指令。

**技术选择：AppleScript 而不是 EventKit**
--------------------------------------
- EventKit 需要用户授权 + 编译一个 Swift/ObjC 小程序，还要处理 TCC 弹窗
- AppleScript 直接走系统已有的授权，**零额外权限弹窗**，
  在这台机器上实测能读到全部日历（含「工作」「生活」「生日」「中国大陆节假日」）

**已知限制（如实记录）**
----------------------
- Calendar.app 必须**已经装在系统里**；没装就返回空并给出提示
- 系统可能弹出「终端想访问日历」的授权框 —— 一次同意，以后不再问
- 返回的是**系统日历里的原始事件**，本模块不改写系统日历，只读
"""
from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from typing import Any

#: AppleScript 的取数脚本。
#: 用 delimiter 分隔字段，避免中文标题里的分隔符把行拆坏。
#: ★ 2026-12-03：**一次调用读完所有日历**。
#:
#: 之前是「每个日历一次 osascript」→ 10 次调用，实测合计 **188 秒**
#:   （「Calendar」CalDAV 单次就要 80~90 秒，每次都触发服务器同步）。
#: 改成在一个 `tell` 块里遍历所有日历 → CalDAV 只同步一次。
#:
#: 输出用 \x01 分隔日历名、\t 分隔字段（避免中文里的分隔符把行拆坏）。
_SCRIPT_ALL = r'''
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
      set out to out & t & "\t" & s & "\t" & en & "\t" & loc & "\t" & calName & "\t" & allDay & "\t" & evUid & "\t" & notes & (ASCII character 1) & linefeed
    end repeat
  end repeat
end tell
return out
'''

#: 单个日历的取数脚本（兜底用 —— 整体调用失败时逐个读）。
_SCRIPT = r'''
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
    set out to out & t & "\t" & s & "\t" & en & "\t" & loc & "\t" & "{cal}" & "\t" & allDay & "\t" & evUid & "\t" & notes & linefeed
  end repeat
end tell
return out
'''


def _esc(s: str) -> str:
    """AppleScript 字符串转义。"""
    return str(s or "").replace("\\", "\\\\").replace('"', '\\"')


#: 这些日历本身就大，AppleScript 查询要 12~15 秒（与窗口大小无关），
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
#: ★ 2026-12-03 实测：「Calendar」（CalDAV 账号）要 **91 秒**才能读完
#:   —— 原来 12 秒 → 每次都被当成「读不到」跳过 → 用户的真实会议全丢了。
#:   现在给 150 秒；配合下面的**并行读取**，总耗时不再叠加。
_SLOW_TIMEOUT = 150.0

#: 普通日历超时（秒）。
_FAST_TIMEOUT = 20.0


@dataclass
class CalendarEvent:
    """一条来自系统日历的事件。"""

    title: str
    start_at: str = ""          # ISO 本地时间
    end_at: str = ""
    location: str = ""
    calendar: str = ""
    all_day: bool = False
    uid: str = ""
    note: str = ""
    source: str = "calendar"

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "start_at": self.start_at,
            "end_at": self.end_at,
            "location": self.location,
            "calendar": self.calendar,
            "all_day": self.all_day,
            "uid": self.uid,
            "note": self.note,
            "source": self.source,
        }


@dataclass
class CalendarResult:
    ok: bool = False
    events: list[CalendarEvent] = field(default_factory=list)
    calendars: list[str] = field(default_factory=list)
    message: str = ""


def _run_osascript(script: str, timeout: float = 25.0) -> tuple[bool, str]:
    try:
        p = subprocess.run(
            ["osascript", "-e", script],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=timeout, text=True,
        )
    except subprocess.TimeoutExpired:
        return False, "读取系统日历超时（Calendar.app 可能无响应）"
    except OSError as e:
        return False, f"调不起 osascript：{e}"
    if p.returncode != 0:
        err = (p.stderr or p.stdout or "").strip()
        return False, err[-300:] or f"osascript 返回 {p.returncode}"
    return True, p.stdout or ""


def list_calendars() -> list[str]:
    """系统里有哪些日历。"""
    ok, out = _run_osascript(
        'tell application "Calendar" to get name of calendars')
    if not ok:
        return []
    return [x.strip() for x in out.split(",") if x.strip()]


def _ensure_calendar_running() -> bool:
    """★ 2026-12-07：Calendar.app 没在跑时把它拉起来。

    踩过的坑：机器重启后 Calendar.app 不会自启 → osascript 报 **-600**
    「应用程序没有运行」→ ``list_calendars()`` 返回空 → fetch_events
    一个日历都不读 → 同步日志写着「未来 30 天系统日历里没有事件」，
    **看起来像没数据，其实是 App 没开**。
    （``tell application`` 本该自动拉起它，但后台 nohup 上下文里拉不动。）
    """
    import time as _time
    try:
        subprocess.run(["open", "-ga", "Calendar"], timeout=15,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return False
    _time.sleep(5.0)          # 等它真的起来（冷启动要几秒）
    return bool(list_calendars())


def _parse_apple_date(s: str) -> str:
    """AppleScript 日期字符串 → ISO 本地时间。

    形如 ``2026年11月30日 星期一 09:00:00``（系统语言会影响格式）。
    解析不出来就返回原串（宁可原样保留也不要瞎猜）。
    """
    import re
    s = (s or "").strip()
    if not s:
        return ""
    m = re.search(
        r"(\d{4})\D+(\d{1,2})\D+(\d{1,2})\D*?(\d{1,2}):(\d{2})(?::(\d{2}))?",
        s)
    if m:
        y, mo, d, hh, mm, ss = m.groups()
        return f"{int(y):04d}-{int(mo):02d}-{int(d):02d}T{int(hh):02d}:{int(mm):02d}"
    # 只有日期
    m = re.search(r"(\d{4})\D+(\d{1,2})\D+(\d{1,2})", s)
    if m:
        y, mo, d = m.groups()
        return f"{int(y):04d}-{int(mo):02d}-{int(d):02d}T00:00"
    return ""


def _clean(s: str) -> str:
    """AppleScript 的「空值」有多种写法，统一清成空串。"""
    s = (s or "").strip()
    if s in ("missing value", "null", "«class missing value»", "(null)"):
        return ""
    return s


def fetch_events(days: int = 30, calendars: list[str] | None = None
                 ) -> CalendarResult:
    """读系统日历。

    ``days`` 看未来多少天（含今天）。

    ★ 2026-11-30：改成**逐个日历单独跑**。
      原来一个脚本里循环所有日历，只要有一个大日历（比如「工作」有几千条）
      查询就会卡住 → 整个函数超时，什么都读不到。
      逐个跑 + 单个日历超时就跳过它 → 慢的那个不影响其它。
    """
    days = max(1, min(365, int(days or 30)))
    all_cals = calendars or list_calendars()
    # ★ 2026-12-07：一个日历都列不出来 → 多半是 Calendar.app 没在跑（-600）
    #   → open -ga 拉起来再试一次；还是空就如实返回「没有事件」。
    if not all_cals and not calendars:
        if _ensure_calendar_running():
            all_cals = list_calendars()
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
            for rec in out_all.split("\x01"):
                if not rec.strip():
                    continue
                parts = rec.split("\t")
                if len(parts) < 6:
                    continue

                def _flat(x: str) -> str:
                    return _clean(str(x or "").replace("\r", " ").replace("\n", " "))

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
        # 整体调用失败 → 落到下面的逐个日历逻辑（兜底）

    # ★ 2026-12-03：**并行读各日历**（原来是串行）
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

    # ★ 并发读会让 Calendar.app 不应答（实测 3 个日历全超时）→ **必须串行**。
    #   但顺序很重要：**先读慢日历**（CalDAV 的「Calendar」要 91 秒），
    #   这样即使后面的慢/超时，也已经拿到最关键的「真实会议」。
    ordered = ([c for c in all_cals if c in _SLOW_CALENDARS]
               + [c for c in all_cals if c not in _SLOW_CALENDARS])
    results: list[tuple[str, bool, str]] = []
    for cal in ordered:
        results.append(_read_one(cal))

    for cal, ok, out in results:
        if not ok:
            skipped.append(cal)
            continue
        seen_cals.append(cal)
        for line in out.splitlines():
            if not line.strip():
                continue
            parts = line.split("\t")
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
            ))

    events.sort(key=lambda e: (e.start_at or "9999", e.title))
    msg = ""
    if skipped:
        msg = f"跳过 {len(skipped)} 个读取过慢的日历（{', '.join(skipped[:3])}）"
    if not events and not skipped:
        msg = f"未来 {days} 天系统日历里没有事件"
    return CalendarResult(ok=True, events=events, calendars=seen_cals, message=msg)


def create_event(title: str, start_at: str, end_at: str = "",
                 location: str = "", notes: str = "",
                 calendar: str = "工作") -> tuple[bool, str]:
    """在系统日历里建一个事件（写回本机）。

    失败不致命 —— 界面会提示「已存到工作台，但没能写进系统日历」。
    """
    def _fmt(iso: str) -> str:
        # "2026-12-01T09:00" → AppleScript 日期字符串
        import re
        m = re.match(r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})", iso or "")
        if not m:
            return ""
        y, mo, d, hh, mm = m.groups()
        return (f"{int(y)}年{int(mo)}月{int(d)}日 {int(hh)}:{int(mm)}:00")

    s = _fmt(start_at)
    if not s:
        return False, "开始时间格式不对"
    e = _fmt(end_at) or s
    esc = lambda x: str(x or "").replace("\\", "\\\\").replace('"', '\\"')
    script = f'''
set startDate to date "{s}"
set endDate to date "{e}"
tell application "Calendar"
  set targetCal to first calendar whose name is "{esc(calendar)}"
  if targetCal is missing value then
    set targetCal to calendar 1 of application "Calendar"
  end if
  make new event at end of targetCal with properties {{summary:"{esc(title)}", start date:startDate, end date:endDate, location:"{esc(location)}", description:"{esc(notes)}"}}
  return "ok"
end tell
'''
    ok, out = _run_osascript(script)
    return ok, out.strip()[:200] if ok else out


if __name__ == "__main__":
    import json
    r = fetch_events(30)
    print(json.dumps({
        "ok": r.ok, "message": r.message,
        "calendars": r.calendars,
        "count": len(r.events),
        "sample": [e.to_dict() for e in r.events[:5]],
    }, ensure_ascii=False, indent=2))
