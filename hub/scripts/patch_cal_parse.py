import pathlib

p = pathlib.Path('/Users/jiahu/AI-Hub/hub/modules/schedule/calendar_bridge.py')
s = p.read_text(encoding="utf-8")

old = """    for cal, ok, out in results:
        if not ok:
            skipped.append(cal)
            continue
        seen_cals.append(cal)
        _static_rows: list = []
        for line in out.splitlines():
            if not line.strip():
                continue
            parts = line.split("\\t")
            if len(parts) < 6:
                continue
            title = parts[0].strip()
            if not title:
                continue"""

new = """    # ★ 2026-12-03：解析改用 \\x01 分隔**记录**（不是按行）
    #   —— 事件标题里可能带换行符（实测「Calendar」日历的会议标题就有），
    #   按行解析会把一条事件劈成两半，第二半字段不足被丢掉。
    for cal, ok, out in results:
        if not ok:
            skipped.append(cal)
            continue
        seen_cals.append(cal)
        _static_rows: list = []
        for rec in out.split("\\x01"):
            if not rec.strip():
                continue
            parts = rec.split("\\t")
            if len(parts) < 6:
                continue
            # 标题里的换行/回车压成空格（避免污染排版）
            title = parts[0].replace("\\r", " ").replace("\\n", " ").strip()
            if not title:
                continue"""
assert old in s
s = s.replace(old, new)

# 其余字段也要清掉换行
old2 = """            ev = CalendarEvent(
                title=_clean(title),
                start_at=_parse_apple_date(parts[1]),
                end_at=_parse_apple_date(parts[2]),
                location=_clean(parts[3]),
                calendar=_clean(parts[4]) or cal,
                all_day=parts[5].strip() == "1",
                uid=_clean(parts[6]) if len(parts) > 6 else "",
                note=_clean(parts[7])[:500] if len(parts) > 7 else "",
            )"""
new2 = """            def _flat(x: str) -> str:
                return _clean(str(x or "").replace("\\r", " ").replace("\\n", " "))

            ev = CalendarEvent(
                title=_flat(title),
                start_at=_parse_apple_date(parts[1]),
                end_at=_parse_apple_date(parts[2]),
                location=_flat(parts[3]),
                calendar=_flat(parts[4]) or cal,
                all_day=parts[5].strip() == "1",
                uid=_flat(parts[6]) if len(parts) > 6 else "",
                note=_flat(parts[7])[:500] if len(parts) > 7 else "",
            )"""
assert old2 in s
s = s.replace(old2, new2)

p.write_text(s, encoding="utf-8")
print("✅ 解析已改为 \\x01 分隔 + 压掉换行")
