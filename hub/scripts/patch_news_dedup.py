import pathlib

p = pathlib.Path('/Users/jiahu/AI-Hub/hub/modules/news/compose.py')
s = p.read_text(encoding="utf-8")

helper = '''# ================================================================
# ★ 2026-12-03：语义级去重
# ---------------------------------------------------------------
# 用户反馈：「有很多新闻持续反复出现，而且长期不迭代」
#
# 问题：标题前 40 字当指纹，对**流水账快讯**完全无效。
#   「财联社12月2日电，截至目前，南向资金净买入额达40亿港元。」
#   「财联社12月2日电，截至目前，南向资金净买入额达30亿港元。」
#   「财联社12月2日电，日本内阁批准新一轮经济刺激方案。」
# → 前 40 字几乎一样 → 指纹相同 → 全被判成「重复」，或全都被留下。
#
# 解法：**剥掉新闻腔模板**再比。
#   - 去掉「财联社12月2日电」这类「媒体+日期+电」前缀
#   - 去掉「截至目前」「数据显示」「业内人士表示」等引导语
#   - 去掉所有数字和标点
#   - 只留实词主体
# → 剥完之后：「南向资金净买入额达40亿港元」vs「…30亿港元」
#   数字被剥 → 变成同一件事 → 判成重复。
# ================================================================

#: 常见的「新闻腔」引导语/模板 —— 去重前先剥掉
_NOISE_PATTERNS = [
    r"^[\u4e00-\u9fa5]{2,6}\d{1,2}月\d{1,2}日[电讯消息]{0,2}[，,：:]\s*",
    r"^[\u4e00-\u9fa5]{2,6}(记者|通讯员)?\s*电\s*[，,：:]\s*",
    r"^(据|从|记者从|据报道)[^，,。]{0,12}[，,：:]\s*",
    r"^【[^】]{0,20}】\s*",
    r"^\[[^\]]{0,20}\]\s*",
    r"^(截至目前|截至今日|截至当地时间|近日|日前|今天|昨日|昨天|本周|上周|本月|上月)[，,：:]?\s*",
    r"^(数据显示|数据表明|报告显示|消息人士称|知情人士称|业内人士表示|专家表示|据外媒报道)\s*",
    r"^(快讯|独家|重磅|突发|关注|置顶|热榜)\s*[|｜:：]\s*",
]

#: 纯数字/字母的「壳」—— 剥完只剩这些说明没有实词主体，不可作指纹
_SHELL_RE = re.compile(r"^[0-9A-Za-z%\.\s\-—–·/、，,。:：;；!！?？()（）\\[\\]【】]+$")


def _semantic_key(title: str) -> str:
    """把标题压成「实词主体」指纹。

    流水账快讯（财联社/格隆汇那种）剥掉模板后只剩主干，
    于是「同一件事的不同数字版本」会得到同一个指纹 → 被正确判成重复。
    """
    t = str(title or "").strip()
    if not t:
        return ""
    for pat in _NOISE_PATTERNS:
        t = re.sub(pat, "", t)
    # 去掉所有数字（40亿 vs 30亿 → 同一件事）
    t = re.sub(r"\\d+(?:\\.\\d+)?\\s*(?:亿|万|千|百|元|股|吨|公里|%|个百分点|倍|人|家|台|款|项|条)?", "", t)
    # 去掉标点和空白
    t = re.sub(r"[\\s\\u3000，,。.、；;：:！!？?（）()《》「」『』【】\\[\\]“”\"'‘’/\\\\|｜—–\\-~·]+", "", t)
    return t[:28]


def _is_shell_key(k: str) -> bool:
    """指纹剥完只剩数字/字母 → 没有实词主体，不能用来判重。"""
    return not k or bool(_SHELL_RE.match(k))


'''

anchor = "def _recent_seen_keys(days: int = 5, exclude_date: str = \"\") -> set[str]:"
assert anchor in s
assert "_semantic_key" not in s
s = s.replace(anchor, helper + anchor, 1)

# ① 跨期指纹也用语义键
old = """        t = re.sub(r"\\s+", "", str(r["title"] or ""))
        if t:
            keys.add(t[:40])
        u = str(r["url"] or "").strip()
        if u:
            keys.add(u)
    return keys"""
new = """        t = re.sub(r"\\s+", "", str(r["title"] or ""))
        if t:
            keys.add(t[:40])
            # ★ 语义指纹（流水账快讯的救星）
            sk = _semantic_key(str(r["title"] or ""))
            if not _is_shell_key(sk):
                keys.add("sem:" + sk)
        u = str(r["url"] or "").strip()
        if u:
            keys.add(u)
    return keys"""
assert old in s
s = s.replace(old, new)

# ② _is_dup_of_recent 加语义判断
old2 = """def _is_dup_of_recent(it: dict[str, Any], seen: set[str]) -> bool:
    \"\"\"判断一条采集结果是否在最近几期出现过。\"\"\"
    if not seen:
        return False
    t = re.sub(r"\\s+", "", str(it.get("title") or ""))
    if t and t[:40] in seen:
        return True
    u = str(it.get("url") or "").strip()
    if u and u in seen:
        return True
    return False"""
new2 = """def _is_dup_of_recent(it: dict[str, Any], seen: set[str]) -> bool:
    \"\"\"判断一条采集结果是否在最近几期出现过。\"\"\"
    if not seen:
        return False
    t = re.sub(r"\\s+", "", str(it.get("title") or ""))
    if t and t[:40] in seen:
        return True
    u = str(it.get("url") or "").strip()
    if u and u in seen:
        return True
    # ★ 语义级判重（剥掉新闻腔模板后比实词主体）
    sk = _semantic_key(str(it.get("title") or ""))
    if not _is_shell_key(sk) and ("sem:" + sk) in seen:
        return True
    return False"""
assert old2 in s
s = s.replace(old2, new2)

# ③ 同期去重也用语义键
old3 = """    def _fingerprint(x: dict[str, Any]) -> str:
        t = re.sub(r"\\s+", "", str(x.get("title") or ""))
        return t[:40] or str(x.get("url") or "").strip()"""
new3 = """    def _fingerprint(x: dict[str, Any]) -> str:
        t = re.sub(r"\\s+", "", str(x.get("title") or ""))
        fp = t[:40] or str(x.get("url") or "").strip()
        # ★ 语义指纹也进同期去重表（流水账的不同数字版本）
        sk = _semantic_key(str(x.get("title") or ""))
        if not _is_shell_key(sk):
            fp = fp + "\\n" + sk
        return fp"""
assert old3 in s
s = s.replace(old3, new3)

p.write_text(s, encoding="utf-8")
print("✅ 语义级去重已接入 compose.py")
