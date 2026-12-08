import pathlib

p = pathlib.Path('/Users/jiahu/AI-Hub/hub/modules/health/engine.py')
s = p.read_text(encoding="utf-8")

helper = '''

# ================================================================
# ★ 2026-12-03：多角色会诊路由（智能分流）
# ---------------------------------------------------------------
# 用户反馈：「最核心的沟通交流和问题陈列，现在反倒是被忽略了」
# → 让用户自己勾选角色是**负担**（首屏 543px 全是「谁来答」）。
# → 改成：**AI 自动判断该拉哪几个角色**，用户不用管。
#
# 设计：
#   1. 关键词打分 → 每个角色算一个分数（主答 + 辅助）
#   2. 主答角色**一定**入选（它是这次的核心回答者）
#   3. 辅助角色只在**分数达到阈值**时加入（避免全员出动）
#   4. 返回建议的**原因**，前端显示「已自动安排：主诊医师 + 临床药师」
# ================================================================

#: 辅助角色入选阈值（分数 ≥ 这个值才加入会诊）
_ASSIST_THRESHOLD = 6

#: 各角色的「关联角色」—— 某类问题天然需要谁搭伙
#: （主答角色 → 建议一起拉的辅助角色）
_ROLE_PARTNERS: dict[str, list[str]] = {
    "physician": ["advisor"],        # 诊断 → 顾问讲明白
    "pharmacist": ["physician"],      # 用药 → 医师定方向
    "nutritionist": ["coach"],        # 吃 → 运动配合
    "coach": ["nutritionist"],        # 动 → 吃配合
    "nurse": ["advisor"],
    "advisor": [],
}

#: 红旗症状 → 必须加入的角色（急症场景，顾问 + 医师一起上）
_RED_FLAG_ROLES = ("advisor", "physician")


def route_team(text: str, explicit: str = "") -> dict[str, Any]:
    """★ 2026-12-03：判断这一轮该由**哪几个角色**一起答。

    返回::

        {
          "primary": "physician",        # 主答角色 key
          "team": ["physician", "advisor"],  # 全部参与的角色 key
          "reasons": {"physician": "命中「尿酸/要紧吗」"},
        }

    ★ 比老的 `route_role()` 多了「会诊组」的概念。
    ★ 老函数保留（多处以 role_key 单选为主），这里给前端用。
    """
    roles = {r["key"]: r for r in store.list_roles()}
    t = (text or "").lower()

    # ---- ① 用户显式指定 → 就用他指定的 ----
    if explicit and explicit in roles:
        return {"primary": explicit, "team": [explicit], "reasons": {}}

    # ---- ② 关键词打分 ----
    scores: dict[str, int] = {}
    hits: dict[str, list[str]] = {}
    for key, words in ROUTE_RULES:
        sc = 0
        got: list[str] = []
        for w in words:
            if w.lower() in t:
                sc += 3
                got.append(w)
        if sc:
            scores[key] = sc
            hits[key] = got

    # 症状词 → 顾问（先问诊）
    if any(w in t for w in _SYMPTOM_WORDS):
        scores["advisor"] = scores.get("advisor", 0) + 4

    if not scores:
        return {"primary": "advisor", "team": ["advisor"],
                "reasons": {"advisor": "默认由健康顾问先接住"}}

    # ---- ③ 主答 = 分数最高（症状优先给顾问）----
    best = max(scores, key=lambda k: scores[k])
    if "advisor" in scores and scores["advisor"] >= scores.get(best, 0):
        # 顾问分不低 → 问诊优先
        if any(w in t for w in _SYMPTOM_WORDS):
            best = "advisor"

    team: list[str] = [best]
    reasons: dict[str, str] = {
        best: ("命中「%s」" % "、".join(hits[best][:3])) if hits.get(best)
              else "主诊角色",
    }

    # ---- ④ 辅助角色：分数达阈值 + 关联角色 ----
    for key, sc in sorted(scores.items(), key=lambda x: -x[1]):
        if key == best or sc < _ASSIST_THRESHOLD:
            continue
        if key not in team:
            team.append(key)
            reasons[key] = "同时命中「%s」" % "、".join(hits[key][:2])
    for partner in _ROLE_PARTNERS.get(best, []):
        if partner in roles and partner not in team:
            team.append(partner)
            reasons[partner] = "%s 的搭档" % roles[best].get("name", best)

    # ---- ⑤ 最多 3 位（太多就没人看得完）----
    if len(team) > 3:
        keep = team[:3]
        for k in team[3:]:
            reasons.pop(k, None)
        team = keep

    return {"primary": best, "team": team, "reasons": reasons}

'''
anchor = "def route_role(text: str, explicit: str = \"\") -> dict[str, Any]:"
assert anchor in s
s = s.replace(anchor, helper + "\n" + anchor, 1)

p.write_text(s, encoding="utf-8")
print("✅ route_team 已加")
