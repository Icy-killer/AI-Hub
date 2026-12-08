import pathlib

p = pathlib.Path('/Users/jiahu/AI-Hub/hub/modules/travel/engine.py')
s = p.read_text(encoding="utf-8")

helper = '''
# ================================================================
# ★ 2026-12-04：未成年人安全约束
# ---------------------------------------------------------------
# 用户反馈（真实案例）：
# > 「当我选择了贾煜辰一起，居然推荐我们去酒吧，
# >   两岁不到的小朋友，我带她去酒吧？？？方案极其荒谬。」
#
# 根因：`has_child` 只判断「有没有小孩」，**完全不看年龄**；
#      而且「通用规则」那段会放行任何品类。
#
# 修法：
#   1. 从 notes 里解析出生日期（数据里本来就有：「2024-12-29 生，不足 2 岁」）
#   2. 算出每个人的年龄 → 标 `is_minor`（<18）/ `is_toddler`（<6）
#   3. **硬禁清单**：未成年人 / 学龄前 → 这些品类一律不推
#   4. 有幼儿时，行程长度、时段也要收敛（半天内、不选太吵的地方）
# ================================================================

#: ★ 未成年人 / 学龄前**绝对不推荐**的品类
#:   （酒吧 / 夜店 / KTV 成人场 / 按摩 / 沐足 —— 都不适合小孩）
MINOR_FORBIDDEN_CATS = {
    "酒吧", "夜宵", "按摩", "沐足", "KTV", "娱乐", "夜生活",
}

#: ★ 学龄前（<6 岁）额外排除
TODDLER_FORBIDDEN_CATS = {
    "酒吧", "夜宵", "按摩", "沐足", "KTV", "娱乐", "夜生活",
    "购物", "电竞", "桌游",
}

#: 从 notes 里抠出生日期 → (年, 月, 日)
_BIRTH_RE = re.compile(r"(19|20)\\d{2}\\s*[-/年]\\s*(\\d{1,2})\\s*[-/月]\\s*(\\d{1,2})")


def _parse_birth(notes: str) -> tuple[int, int, int] | None:
    """从 notes 文本里解析出生日期。

    数据里长这样：「星宝｜2024-12-29 生，不足 2 岁」「1992-01-03 生｜…」
    """
    m = _BIRTH_RE.search(str(notes or ""))
    if not m:
        return None
    try:
        return int(m.group(1)), int(m.group(2)), int(m.group(3))
    except ValueError:
        return None


def _age_from_birth(birth: tuple[int, int, int] | None,
                     today: tuple[int, int, int] | None = None) -> float | None:
    """按年-月-日算周岁（含月份差）。"""
    if not birth:
        return None
    y, m, d = birth
    if not today:
        import datetime as _dt
        t = _dt.date.today()
        today = (t.year, t.month, t.day)
    ty, tm, td = today
    age = ty - y
    if (tm, td) < (m, d):
        age -= 1
    return float(age)


def companion_ages(companions: list[dict[str, Any]],
                   today: tuple[int, int, int] | None = None) -> list[dict[str, Any]]:
    """给每个同行人算年龄（从 notes 的出生日期）。"""
    out: list[dict[str, Any]] = []
    for c in companions or []:
        b = _parse_birth(c.get("notes") or "")
        age = _age_from_birth(b, today)
        out.append({
            "id": c.get("id"),
            "name": c.get("name"),
            "relation": c.get("relation"),
            "birth": b,
            "age": age,
            "is_minor": (age is not None and age < 18),
            "is_toddler": (age is not None and age < 6),
        })
    return out


def forbidden_cats_for(ages: list[dict[str, Any]]) -> set[str]:
    """根据在场人员，算出**绝对禁止**的品类。"""
    bad: set[str] = set()
    for a in ages:
        if a.get("is_minor"):
            bad |= MINOR_FORBIDDEN_CATS
        if a.get("is_toddler"):
            bad |= TODDLER_FORBIDDEN_CATS
    return bad

'''
anchor = "\ndef suitable_categories(cons: dict[str, Any]) -> list[str]:"
assert anchor in s
s = s.replace(anchor, helper + "\n" + anchor, 1)

p.write_text(s, encoding="utf-8")
print("✅ 年龄感知 + 禁入清单已加")
