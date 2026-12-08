"""植物看台 · 养护方案计算引擎（★ 核心：养护参数是「算出来的」，不是用户填的）。

设计原则（用户原话）：
    「养护风格、浇水频繁与否是根据植物、地址、天气决定的，不是跟着我的风格走的」

所以这个模块是**纯计算**，不调用 LLM、不让用户选风格：

    输入： 植物品种习性（内置知识库） + 当地实时天气（weather.py） + 季节（日期）
           + 这株自己的记录（上次浇水/施肥、盆径、摆放位置）
      ↓
    输出： 一份可解释的养护方案 CarePlan
           - 浇水间隔（天）+ 今天该不该浇 + 每条依据的乘积算式
           - 施肥间隔 + 肥料类型（或「停肥」+ 为什么）
           - 光照位置建议（随天气变：阴天挪近窗、烈日拉纱帘）
           - 湿度要求 / 是否喷雾
           - 本季节风险提示（梅雨根腐、暖气房叶尖焦枯、寒潮冻伤…）
           - 换盆时机

只有「品种 + 住址」是用户必须提供的；其余全部由这里算。

为什么不用 LLM 算：同样的输入必须得到同样的结果，而且必须能向用户解释
「为什么是 11 天」。LLM 做不到稳定复现，也会编造依据。
LLM 只负责「把算出来的方案说得更像人话」（ai_helper 里做）。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

# ================================================================
# 1. 品种习性知识库
# ================================================================
# 字段含义：
#   drought        耐旱性 0~1（越大越耐旱，越大浇水间隔越长）
#   base_days      「基准浇水间隔」——22℃、湿度 50%、生长季、室内条件下的天数
#   fert_days      生长季施肥间隔（天）
#   fert_type      肥料类型
#   light_need     光照需求 0~1（0 = 耐阴，1 = 全日照）
#   humidity       适宜空气湿度下限（%）
#   cold_c         低于这个温度有冻伤/停长风险
#   heat_c         高于这个温度有灼伤/休眠风险
#   seasons        生长季（"春"/"夏"/"秋"/"冬"）
#   spray          是否建议喷雾增湿
#   risks          这个品种常见的坑
#   repot_months   适合换盆的月份
#   soil           配土建议

PLANT_TRAITS: dict[str, dict[str, Any]] = {
    "龟背竹": dict(
        category="观叶", drought=0.35, base_days=7, fert_days=30,
        fert_type="稀释 1/2 通用液肥（氮略高，促新叶）",
        light_need=0.5, humidity=60, cold_c=10, heat_c=32,
        seasons=("春", "夏", "秋"), spray=True,
        risks=("叶尖焦枯", "根腐", "介壳虫"),
        repot_months=(3, 4, 5), soil="疏松透气、干湿循环快的天南星科土",
        aliases=("monstera", "蓬莱蕉", "电线莲"),
    ),
    "琴叶榕": dict(
        category="观叶", drought=0.45, base_days=9, fert_days=30,
        fert_type="均衡液肥，浓度减半",
        light_need=0.8, humidity=50, cold_c=12, heat_c=33,
        seasons=("春", "夏", "秋"), spray=False,
        risks=("掉叶（搬动/冷风）", "叶斑病", "红蜘蛛"),
        repot_months=(4, 5), soil="透气颗粒土，忌板结",
        aliases=("fiddle", "lyrata", "大叶榕"),
    ),
    "多肉": dict(
        category="多肉", drought=0.9, base_days=21, fert_days=60,
        fert_type="低氮多肉专用肥（春秋各 1 次即可）",
        light_need=0.9, humidity=35, cold_c=5, heat_c=35,
        seasons=("春", "秋"), spray=False,
        risks=("浇水过多烂根", "缺光徒长", "夏季闷热黑腐"),
        repot_months=(3, 4, 9, 10), soil="颗粒 60% 以上的多肉土",
        aliases=("桃蛋", "echeveria", "景天", "石莲", "肉肉", "仙人掌", "多肉植物"),
    ),
    "薄荷": dict(
        category="香草", drought=0.25, base_days=3, fert_days=21,
        fert_type="稀释氮肥（采摘后补一次）",
        light_need=0.7, humidity=50, cold_c=5, heat_c=35,
        seasons=("春", "夏", "秋"), spray=False,
        risks=("缺水立蔫", "徒长", "红蜘蛛"),
        repot_months=(3, 4, 9), soil="保水但排水好的普通营养土",
        aliases=("mint", "留兰香", "香草"),
    ),
    "铜钱草": dict(
        category="水生", drought=0.05, base_days=2, fert_days=30,
        fert_type="水培营养液，1/4 浓度",
        light_need=0.55, humidity=70, cold_c=8, heat_c=35,
        seasons=("春", "夏", "秋"), spray=False,
        risks=("缺水就趴", "水质碱化叶缘焦", "藻类"),
        repot_months=(4, 5, 6), soil="塘泥 / 水培（保持水面没过根）",
        aliases=("hydrocotyle", "金钱草", "香菇草"),
    ),
    "绿萝": dict(
        category="观叶", drought=0.5, base_days=8, fert_days=30,
        fert_type="稀释通用液肥",
        light_need=0.4, humidity=55, cold_c=10, heat_c=33,
        seasons=("春", "夏", "秋"), spray=True,
        risks=("叶黄（水多）", "红蜘蛛"),
        repot_months=(3, 4, 5), soil="普通营养土",
        aliases=("pothos", "黄金葛"),
    ),
    "虎皮兰": dict(
        category="观叶", drought=0.95, base_days=21, fert_days=60,
        fert_type="低浓度多肉肥",
        light_need=0.5, humidity=35, cold_c=8, heat_c=35,
        seasons=("春", "夏"), spray=False,
        risks=("浇水多烂根", "叶面灰尘影响光合"),
        repot_months=(4, 5), soil="颗粒土，宁干勿湿",
        aliases=("sansevieria", "虎尾兰", "千岁兰"),
    ),
    "芦荟": dict(
        category="多肉", drought=0.9, base_days=18, fert_days=60,
        fert_type="低氮肥",
        light_need=0.8, humidity=35, cold_c=5, heat_c=35,
        seasons=("春", "夏", "秋"), spray=False,
        risks=("积水烂根", "暴晒晒伤"),
        repot_months=(3, 4, 9), soil="砂质颗粒土",
        aliases=("aloe",),
    ),
    "发财树": dict(
        category="观叶", drought=0.85, base_days=14, fert_days=45,
        fert_type="稀释均衡肥",
        light_need=0.55, humidity=45, cold_c=10, heat_c=33,
        seasons=("春", "夏", "秋"), spray=False,
        risks=("浇水多烂根", "冷风掉叶"),
        repot_months=(4, 5), soil="疏松透气，盆底必须排水好",
        aliases=("pachira", "马拉巴栗"),
    ),
    "文竹": dict(
        category="观叶", drought=0.3, base_days=6, fert_days=30,
        fert_type="极稀液肥",
        light_need=0.4, humidity=60, cold_c=8, heat_c=30,
        seasons=("春", "夏", "秋"), spray=True,
        risks=("空气干黄叶", "积水烂根"),
        repot_months=(3, 4), soil="疏松腐叶土",
        aliases=("asparagus", "云竹"),
    ),
    "栀子": dict(
        category="开花", drought=0.35, base_days=5, fert_days=21,
        fert_type="酸性肥（硫酸亚铁 + 磷钾）",
        light_need=0.75, humidity=60, cold_c=5, heat_c=32,
        seasons=("春", "夏", "秋"), spray=True,
        risks=("缺铁黄叶", "花蕾掉落", "红蜘蛛"),
        repot_months=(3, 4), soil="酸性土 pH 5.5~6.5",
        aliases=("gardenia", "黄栀"),
    ),
    "月季": dict(
        category="开花", drought=0.4, base_days=5, fert_days=14,
        fert_type="磷钾为主的开花肥",
        light_need=0.95, humidity=50, cold_c=0, heat_c=35,
        seasons=("春", "夏", "秋"), spray=False,
        risks=("黑斑病", "红蜘蛛", "蚜虫"),
        repot_months=(2, 3, 11), soil="肥沃疏松，喜肥但怕积水",
        aliases=("rose", "玫瑰", "蔷薇"),
    ),
    "蕨类": dict(
        category="蕨类", drought=0.12, base_days=4, fert_days=30,
        fert_type="极稀液肥",
        light_need=0.3, humidity=75, cold_c=10, heat_c=30,
        seasons=("春", "夏", "秋"), spray=True,
        risks=("空气干焦叶", "直晒灼伤"),
        repot_months=(3, 4, 5), soil="腐叶土，保持微湿",
        aliases=("fern", "铁线蕨", "鸟巢蕨", "波士顿蕨"),
    ),
    "吊兰": dict(
        category="观叶", drought=0.45, base_days=7, fert_days=30,
        fert_type="稀释均衡肥",
        light_need=0.5, humidity=50, cold_c=8, heat_c=33,
        seasons=("春", "夏", "秋"), spray=False,
        risks=("叶尖焦（氟/干旱）", "徒长"),
        repot_months=(3, 4, 9), soil="普通营养土",
        aliases=("chlorophytum", "挂兰"),
    ),
    "白掌": dict(
        category="观叶", drought=0.2, base_days=5, fert_days=30,
        fert_type="稀释均衡肥",
        light_need=0.45, humidity=60, cold_c=12, heat_c=33,
        seasons=("春", "夏", "秋"), spray=True,
        risks=("一缺水就垂头", "根腐"),
        repot_months=(3, 4, 5), soil="疏松保水土",
        aliases=("spathiphyllum", "一帆风顺"),
    ),
    "橡皮树": dict(
        category="观叶", drought=0.6, base_days=10, fert_days=30,
        fert_type="稀释均衡肥",
        light_need=0.7, humidity=50, cold_c=12, heat_c=34,
        seasons=("春", "夏", "秋"), spray=False,
        risks=("低温掉叶", "叶面积灰"),
        repot_months=(4, 5), soil="疏松营养土",
        aliases=("ficus elastica", "黑金刚"),
    ),
    "兰花": dict(
        category="开花", drought=0.55, base_days=8, fert_days=30,
        fert_type="兰花专用薄肥",
        light_need=0.45, humidity=60, cold_c=12, heat_c=32,
        seasons=("春", "夏", "秋"), spray=True,
        risks=("水多烂根", "闷根", "介壳虫"),
        repot_months=(3, 4, 10), soil="树皮 / 水苔，透气第一",
        aliases=("orchid", "蝴蝶兰", "国兰"),
    ),
    "罗勒": dict(
        category="香草", drought=0.3, base_days=3, fert_days=21,
        fert_type="稀释氮肥",
        light_need=0.85, humidity=50, cold_c=12, heat_c=35,
        seasons=("春", "夏", "秋"), spray=False,
        risks=("缺水打蔫", "低温停长", "蚜虫"),
        repot_months=(4, 5, 6), soil="疏松营养土",
        aliases=("basil", "九层塔", "香草"),
    ),
    "散尾葵": dict(
        category="观叶", drought=0.3, base_days=6, fert_days=30,
        fert_type="稀释均衡肥",
        light_need=0.55, humidity=65, cold_c=12, heat_c=33,
        seasons=("春", "夏", "秋"), spray=True,
        risks=("空气干叶尖枯", "红蜘蛛"),
        repot_months=(4, 5), soil="保水性好的营养土",
        aliases=("areca", "黄椰子"),
    ),
    "绣球": dict(
        category="开花", drought=0.15, base_days=3, fert_days=14,
        fert_type="磷钾开花肥",
        light_need=0.6, humidity=60, cold_c=0, heat_c=32,
        seasons=("春", "夏", "秋"), spray=False,
        risks=("缺水立刻萎蔫", "烈日灼叶"),
        repot_months=(2, 3, 9), soil="保水肥沃土",
        aliases=("hydrangea", "八仙花"),
    ),
}

# ★ 2026-11-30 补全品种库：把扩展库合并进来。
#   原库只有 20 个品种，用户反馈「很多植物没有纳入」。
#   扩展库在 traits_data.py（单独文件，避免 care.py 顶到几千行）。
#   合并规则：**本文件的条目优先**（它们是手工校准过的），
#   同名时扩展库不覆盖，只补充本文件没有的品种。
try:
    from .traits_data import ALL as _EXTENDED_TRAITS
except ImportError:      # 单独跑这个文件时（不作为包导入）
    from traits_data import ALL as _EXTENDED_TRAITS  # type: ignore

for _k, _v in _EXTENDED_TRAITS.items():
    PLANT_TRAITS.setdefault(_k, _v)

# ★★ 2026-12-06：★ 大植物库（305 种）→ 习性traits 桥接
#   ★ 用户：★「植物库要至少扩充 5 倍」
#   ★ plant_library.py 里每种植物都有完整养护档案（★ 光照/浇水/施肥/温度/湿度）
#   ★ 这里把它翻译成 care.py 认识的 traits 格式（★ 这样养护计划才会更准）
#   ★ 规则：★ 手工校准过的品种优先（★ setdefault 不覆盖）
try:
    from . import plant_library as _pl_mod
except ImportError:
    import plant_library as _pl_mod  # type: ignore

# ★ ★ 关键：★ plant_library 的 PLANT_LIB 是由 _bootstrap() 灌的
#   （★ 各组数据在 _LEAF_ROWS / _FLOW_ROWS 等变量里）
_pl_mod._bootstrap()
_PLANT_LIB = _pl_mod.PLANT_LIB

#: 光照档位 → light_need（0=耐阴 … 1=全日照）
_LIGHT_MAP = {"耐阴": 0.2, "弱": 0.3, "中": 0.5, "强": 0.85}
#: 分类 → traits 里的 category 名
_CAT_MAP = {
    "多肉": "多肉", "观叶": "观叶", "开花": "开花", "香草": "香草",
    "果树蔬菜": "其它", "水培": "水生", "特殊": "其它",
}


def _bridge_trait(p: dict[str, Any]) -> dict[str, Any]:
    """★ 把植物档案翻译成 traits。"""
    cat = _CAT_MAP.get(str(p.get("cat") or ""), "其它")
    # ★ 耐旱性：从浇水间隔推（★ 间隔越长越耐旱）
    w = int(p.get("water") or 7)
    drought = max(0.1, min(0.95, (w - 3) / 27.0))
    # ★ 温度区间 → 冷热阈值
    t = str(p.get("temp") or "15-28")
    try:
        lo, hi = [float(x) for x in t.split("-")[:2]]
    except Exception:
        lo, hi = 12.0, 30.0
    return {
        "category": cat,
        "drought": round(drought, 2),
        "base_days": w,
        "fert_days": int(p.get("feed") or 30),
        "fert_type": "稀释通用液肥" if int(p.get("feed") or 30) > 0 else "不用施肥",
        "light_need": _LIGHT_MAP.get(str(p.get("light") or "中"), 0.5),
        "humidity": int(p.get("humid") or 55),
        "cold_c": lo - 2,
        "heat_c": hi + 3,
        # ★ 生长季：★ 用档案的阶段推断
        "seasons": ("春", "夏", "秋"),
        "spray": int(p.get("humid") or 55) >= 60,
        "risks": tuple(p.get("tips") or ())[:4],
        "repot_months": (3, 4, 5, 9, 10),
        "soil": str(p.get("soil") or "疏松透气土"),
        "aliases": tuple(x for x in (str(p.get("alias") or "").split("/") if p.get("alias") else []) if x),
        # ★ 新增字段（★ 供「更丰富的自动待办」用）
        "level": int(p.get("level") or 2),
        "prop": str(p.get("prop") or ""),
        "bloom": str(p.get("bloom") or ""),
        "fruit": str(p.get("fruit") or ""),
        "pet_safe": bool(p.get("pet_safe", True)),
        "toxic": bool(p.get("toxic", False)),
        "lib_cat": str(p.get("cat") or ""),
    }


# ★ 合并策略：★ **新库覆盖同名**（★ 新库字段更全，★ 且带 level/pet_safe 等）
#   ★ 但**保留原库手工校准过的浇水/施肥间隔**（★ 那些是逐个核对过的）
for _pk, _pv in _PLANT_LIB.items():
    _nt = _bridge_trait(_pv)
    _old = PLANT_TRAITS.get(_pk)
    if _old:
        # ★ 手工校准过的核心参数优先
        for _k in ("drought", "base_days", "fert_days", "light_need",
                   "humidity", "cold_c", "heat_c", "spray"):
            if _k in _old and _old[_k] is not None:
                _nt[_k] = _old[_k]
        # ★ 但别名要合并（★ 原库的别名更全）
        _nt["aliases"] = tuple(dict.fromkeys(
            list(_nt.get("aliases") or ()) + list(_old.get("aliases") or ())))
        if _old.get("soil"):
            _nt["soil"] = _old["soil"]
        if _old.get("risks"):
            _nt["risks"] = tuple(dict.fromkeys(
                list(_nt.get("risks") or ()) + list(_old["risks"])))
    PLANT_TRAITS[_pk] = _nt

# 类别兜底（品种不在库里时用）
CATEGORY_TRAITS: dict[str, dict[str, Any]] = {
    "观叶": dict(drought=0.4, base_days=7, fert_days=30,
                 fert_type="稀释均衡液肥", light_need=0.5, humidity=55,
                 cold_c=10, heat_c=33, seasons=("春", "夏", "秋"),
                 spray=False, risks=(), repot_months=(3, 4, 5),
                 soil="疏松透气营养土"),
    "多肉": dict(drought=0.9, base_days=20, fert_days=60,
                 fert_type="低氮多肉肥", light_need=0.9, humidity=35,
                 cold_c=5, heat_c=35, seasons=("春", "秋"), spray=False,
                 risks=("浇水过多烂根",), repot_months=(3, 4, 9, 10),
                 soil="颗粒土"),
    "开花": dict(drought=0.4, base_days=5, fert_days=18,
                 fert_type="磷钾开花肥", light_need=0.8, humidity=50,
                 cold_c=5, heat_c=33, seasons=("春", "夏", "秋"), spray=False,
                 risks=(), repot_months=(2, 3, 9), soil="肥沃营养土"),
    "香草": dict(drought=0.3, base_days=3, fert_days=21,
                 fert_type="稀释氮肥", light_need=0.75, humidity=50,
                 cold_c=8, heat_c=35, seasons=("春", "夏", "秋"), spray=False,
                 risks=("缺水打蔫",), repot_months=(3, 4, 9), soil="营养土"),
    "水生": dict(drought=0.05, base_days=2, fert_days=30,
                 fert_type="水培营养液 1/4 浓度", light_need=0.55, humidity=70,
                 cold_c=8, heat_c=35, seasons=("春", "夏", "秋"), spray=False,
                 risks=("缺水立刻倒伏",), repot_months=(4, 5, 6),
                 soil="塘泥 / 水培"),
    "蕨类": dict(drought=0.15, base_days=4, fert_days=30,
                 fert_type="极稀液肥", light_need=0.3, humidity=75,
                 cold_c=10, heat_c=30, seasons=("春", "夏", "秋"), spray=True,
                 risks=("空气干焦叶",), repot_months=(3, 4, 5), soil="腐叶土"),
    "其它": dict(drought=0.45, base_days=7, fert_days=30,
                 fert_type="稀释均衡液肥", light_need=0.5, humidity=50,
                 cold_c=8, heat_c=33, seasons=("春", "夏", "秋"), spray=False,
                 risks=(), repot_months=(3, 4, 5), soil="营养土"),
}

SEASON_OF_MONTH = {12: "冬", 1: "冬", 2: "冬", 3: "春", 4: "春", 5: "春",
                   6: "夏", 7: "夏", 8: "夏", 9: "秋", 10: "秋", 11: "秋"}
SEASON_NAME = {"春": "春季", "夏": "夏季", "秋": "秋季", "冬": "冬季"}


# ================================================================
# 2. 找品种习性
# ================================================================

def _blob(specimen: dict[str, Any]) -> str:
    return " ".join(str(specimen.get(k) or "") for k in
                    ("name", "species", "category", "note")).lower()


def find_traits(specimen: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """按名称/学名/备注匹配最合适的习性。返回 (traits, 依据说明)。

    ★ 2026-11-30 修「具体品种被通用条目抢走」：
      「蝴蝶兰」既是「兰花」的别名、又是独立条目，两者长度都是 3。
      原来的「取最长匹配」在**长度相同时按字典序**，于是「兰花」赢了 ——
      结果蝴蝶兰被按普通兰花的参数算，湿度/光照/施肥全不对。
      现在：**长度相同时优先命中「品种名本身」**（更具体），
      别名只作为「名字里没有该品种」时的兜底。
    """
    blob = _blob(specimen)
    best_key = ""
    best_key_len = 0
    best_is_name = False
    for key, t in PLANT_TRAITS.items():
        names = [key, *t.get("aliases", ())]
        for idx, n in enumerate(names):
            n = str(n)
            if not n or n.lower() not in blob:
                continue
            is_name = (idx == 0)          # 命中的是品种名本身（更具体）
            ln = len(n)
            # 胜出条件：更长 > 同长但命中的是品种名 > 同长同性质（先到先得）
            if ln > best_key_len or (ln == best_key_len and is_name and not best_is_name):
                best_key = n
                best_key_len = ln
                best_is_name = is_name
                matched = key
    if best_key:
        t = dict(PLANT_TRAITS[matched])
        t["matched"] = matched
        t["matched_by"] = best_key
        t["source"] = f"品种库·{matched}（按「{best_key}」匹配）"
        _apply_cultivation(t, specimen)
        return t, t["source"]

    cat = str(specimen.get("category") or "其它")
    base = dict(CATEGORY_TRAITS.get(cat) or CATEGORY_TRAITS["其它"])
    base["matched"] = f"{cat}（通用）"
    base["matched_by"] = cat
    base["source"] = f"品种库没收录这个品种，按类别「{cat}」的通用习性推算"
    _apply_cultivation(base, specimen)
    return base, base["source"]


def _apply_cultivation(t: dict[str, Any], specimen: dict[str, Any]) -> None:
    """把「栽培方式」折算进习性参数。

    ★ 2026-11-30 新增。用户指出「富贵竹可以水培也可以种土壤」——
      同一个品种，两种养法的**浇水间隔差 2~3 倍**（水培水量足但蒸发快，
      土培盆土保水但盆大蒸发慢），所以栽培方式不是标签，是**计算因子**。

    标本里写了 cultivation 就用它；没写就取品种默认；
    都没有就按「土培」算（最保守）。
    """
    from . import knowledge_data as K

    cult = str(specimen.get("cultivation") or specimen.get("cult") or "").strip()
    if not cult:
        cult = str(t.get("cult") or "").strip()
    if not cult:
        cult = "土培"
    if cult not in K.CULTIVATION:
        cult = "土培"

    info = K.CULTIVATION[cult]
    t["cultivation"] = cult
    t["cultivation_desc"] = info["desc"]
    t["cultivation_note"] = info["note"]
    t["water_hint"] = info["water_hint"]

    # 基准浇水间隔按方式缩放
    try:
        base = float(t.get("base_days") or 7)
    except (TypeError, ValueError):
        base = 7
    t["base_days"] = max(1.0, round(base * float(info["water_mult"]), 1))
    try:
        hum = float(t.get("humidity") or 55)
    except (TypeError, ValueError):
        hum = 55
    t["humidity"] = max(20, min(95, round(hum * float(info["humidity_mult"]))))
    try:
        fert = int(t.get("fert_days") or 30)
    except (TypeError, ValueError):
        fert = 30
    t["fert_days"] = max(7, int(round(fert * float(info["fert_mult"]))))

    # 生育期（结果期/采收期…）
    stages = list(t.get("stages") or [])
    if not stages:
        stages = list(K.PLANT_STAGES.get(str(t.get("matched") or ""), ()))
    t["stages"] = stages
    t["stage"] = stages[0] if stages else ""
    t["is_fruit"] = bool(t.get("fruit")) or bool(K.FRUIT_BEARING and str(t.get("matched") or "") in K.FRUIT_BEARING)
    t["is_harvest"] = bool(t.get("harvest")) or bool(K.HERB_HARVEST and str(t.get("matched") or "") in K.HERB_HARVEST)
    t["pollination"] = str(t.get("pollination") or "")
    t["fruit_tip"] = str(t.get("fruit_tip") or t.get("harvest_tip") or "")


# ================================================================
# 3. 天气 → 系数
# ================================================================

def light_habit_text(need: float) -> str:
    """把 0~1 的光照需求翻译成人话（给「光照需求」字段预填）。"""
    try:
        n = float(need)
    except (TypeError, ValueError):
        n = 0.5
    if n >= 0.85:
        return "全日照（每天 6 小时以上直射）"
    if n >= 0.65:
        return "充足直射到半直射"
    if n >= 0.45:
        return "明亮散射光，忌正午直晒"
    if n >= 0.3:
        return "半阴，忌直晒"
    return "耐阴，室内明亮处即可"


def _piecewise(v: float, table: list[tuple[float, float]]) -> float:
    """按阈值表取系数（table 升序）。"""
    for limit, factor in table:
        if v < limit:
            return factor
    return table[-1][1]


def _temp_factor(t: float) -> float:
    """温度越高蒸发越快 → 间隔越短。"""
    return _piecewise(t, [(3, 2.3), (8, 1.8), (13, 1.45), (17, 1.28),
                          (22, 1.0), (27, 0.84), (31, 0.72), (999, 0.64)])


def _humidity_factor(h: float) -> float:
    """空气越湿，土干得越慢 → 间隔越长。"""
    return _piecewise(h, [(25, 0.65), (40, 0.8), (55, 0.95),
                          (70, 1.12), (80, 1.24), (999, 1.32)])


def _rain_factor(w: dict[str, Any]) -> tuple[float, str]:
    """阴雨天土壤不蒸发 + 湿度高 → 放宽。"""
    if not w or not w.get("ok"):
        return 1.0, ""
    cond = str(w.get("condition") or "")
    precip = _f(w.get("precip_mm"))
    rain_pct = _f(w.get("rain_chance_pct"))
    sunny = any(k in cond for k in ("晴",))
    rainy = any(k in cond for k in ("雨", "雪", "雷"))
    if rainy or precip >= 1.0:
        return 1.18, f"今天{cond or '有降水'}（{precip:g}mm），土干得慢 ×1.18"
    if rain_pct >= 60:
        return 1.1, f"今天降水概率 {rain_pct:g}%，先压一压 ×1.1"
    if sunny and _f(w.get("uv_index")) >= 7:
        return 0.92, f"晴天且紫外线强（UV {_f(w.get('uv_index')):g}），蒸发快 ×0.92"
    return 1.0, ""


def _f(v: Any, default: float = 0.0) -> float:
    try:
        if v is None or v == "":
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


# ================================================================
# 4. 主计算
# ================================================================

@dataclass
class CarePlan:
    """某株植物「今天」的针对性养护方案（全部由输入算出，可解释）。"""
    specimen_id: int = 0
    plant_name: str = ""
    species_matched: str = ""
    category: str = "观叶"
    season: str = ""
    today: str = ""

    # 浇水
    water_days: int = 7
    water_formula: str = ""
    water_reasons: list[str] = field(default_factory=list)
    days_since_water: int | None = None
    water_due_in: int | None = None
    water_action: str = ""          # 今天该浇 / 再等 2 天 / …
    water_hint: str = ""            # 没有浇水记录时的提示
    water_urgent: bool = False

    # 施肥
    fert_days: int = 0
    fert_type: str = ""
    fert_action: str = ""
    fert_reasons: list[str] = field(default_factory=list)

    # 光照 / 位置
    light_position: str = ""
    light_reason: str = ""
    position_short: str = ""      # 短地点（给「摆放位置」预填，用户可直接采用）

    # 湿度
    humidity_need: str = ""
    humidity_advice: str = ""
    spray: bool = False

    # 风险 / 换盆
    risks: list[dict[str, str]] = field(default_factory=list)
    repot: str = ""
    repot_reason: str = ""

    # 元信息
    basis: list[str] = field(default_factory=list)
    weather_ok: bool = False
    weather_text: str = ""
    one_line: str = ""              # 卡片上一句话
    confidence: str = "中"

    # ---- 栽培方式 / 生育期 / 病虫害（2026-11-30 新增）----
    cultivation: str = ""           # 水培 / 土培 / 半水培
    cultivation_note: str = ""      # 这种养法要注意什么
    stage: str = ""                 # 当前生育期（花期/结果期/采收期…）
    stage_name: str = ""
    stage_focus: str = ""           # 这个阶段最该做的两件事
    stage_tip: str = ""             # 这个阶段的坑
    is_fruit: bool = False          # 结果类 → 要授粉管理
    is_harvest: bool = False        # 采收类 → 要掐尖采收
    pollination: str = ""           # 怎么授粉
    fruit_tip: str = ""             # 结果/采收的额外建议
    pest_warnings: list[dict[str, Any]] = field(default_factory=list)
    pest_advice: list[dict[str, Any]] = field(default_factory=list)
    extra_tips: list[str] = field(default_factory=list)

    # ★★ 2026-12-06：★ 自动待办清单（★ richer auto todos）
    auto_tasks: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "specimen_id": self.specimen_id,
            "plant_name": self.plant_name,
            "species_matched": self.species_matched,
            "category": self.category,
            "season": self.season,
            "today": self.today,
            "water_days": self.water_days,
            "water_formula": self.water_formula,
            "water_reasons": self.water_reasons,
            "days_since_water": self.days_since_water,
            "water_due_in": self.water_due_in,
            "water_action": self.water_action,
            "water_hint": self.water_hint,
            "water_urgent": self.water_urgent,
            "fert_days": self.fert_days,
            "fert_type": self.fert_type,
            "fert_action": self.fert_action,
            "fert_reasons": self.fert_reasons,
            "light_position": self.light_position,
            "light_reason": self.light_reason,
            "position_short": self.position_short,
            "humidity_need": self.humidity_need,
            "humidity_advice": self.humidity_advice,
            "spray": self.spray,
            "risks": self.risks,
            "repot": self.repot,
            "repot_reason": self.repot_reason,
            "basis": self.basis,
            "weather_ok": self.weather_ok,
            "weather_text": self.weather_text,
            "one_line": self.one_line,
            "confidence": self.confidence,
            # 栽培方式 / 生育期 / 病虫害（2026-11-30）
            "cultivation": self.cultivation,
            "cultivation_note": self.cultivation_note,
            "stage": self.stage,
            "stage_name": self.stage_name,
            "stage_focus": self.stage_focus,
            "stage_tip": self.stage_tip,
            "is_fruit": self.is_fruit,
            "is_harvest": self.is_harvest,
            "pollination": self.pollination,
            "fruit_tip": self.fruit_tip,
            "pest_warnings": self.pest_warnings,
            "pest_advice": self.pest_advice,
            "extra_tips": self.extra_tips,
            "auto_tasks": self.auto_tasks,
        }


def season_of(d: date) -> str:
    return SEASON_OF_MONTH.get(d.month, "春")


# ================================================================
# 4.9 ★★ 2026-12-06 · 丰富的自动待办（★ 用户诉求）
# ================================================================
# ★ 用户：★「植物的自动待办要更丰富一些」
#
# ★ 原来自动待办只有「浇水 / 施肥」两类 → ★ 太少，★ 养护动作被漏掉
# ★ 这里按 **植物档案 + 季节 + 生长阶段 + 栽培方式** 推导出一整套清单：
#     浇水 / 施肥 / 喷雾 / 转盆 / 修剪 / 换盆 / 松土 / 擦叶
#     巡检 / 采收 / 授粉 / 通风 / 挪位 / 防寒 / 换水 / 补营养液 / 拍照
#
# ★ 每条待办带：
#     kind    待办类型（★ 与 plant_tasks.kind 对齐）
#     title   标题（★ 带植物名）
#     due     建议日期（★ 今天 / N 天后）
#     why     为什么（★ 可解释）
#     pri     优先级 high / mid / low


def _auto_next(spec: dict[str, Any], col: str, days: int) -> int | None:
    """★ 距上次某项操作过了多少天（★ 没有记录 → None）。"""
    raw = str(spec.get(col) or "").strip()
    if not raw:
        return None
    try:
        last = date.fromisoformat(raw[:10])
    except Exception:
        return None
    return (date.today() - last).days


def build_auto_tasks(specimen: dict[str, Any], traits: dict[str, Any],
                     plan: "CarePlan | None" = None,
                     today: date | None = None) -> list[dict[str, Any]]:
    """★ 按档案 + 季节 + 阶段，推导这株植物该做的养护事项。"""
    d = today or date.today()
    name = str(specimen.get("name") or "植物")
    out: list[dict[str, Any]] = []

    def add(kind: str, title: str, due_days: int, why: str = "",
            pri: str = "mid") -> None:
        out.append({
            "kind": kind,
            "title": title,
            "due": (d + timedelta(days=due_days)).isoformat(),
            "why": why,
            "pri": pri,
        })

    light = str(traits.get("light_need") or 0.5)
    humid_need = int(traits.get("humidity") or 55)
    base_days = int(traits.get("base_days") or 7)
    fert_days = int(traits.get("fert_days") or 30)
    cat = str(traits.get("category") or "观叶")
    cultivation = str(specimen.get("cultivation") or traits.get("cultivation") or "土培")
    season = str(plan.season) if plan else ""
    stages = list(traits.get("stages") or ())
    level = int(traits.get("level") or 2)
    pet_safe = bool(traits.get("pet_safe", True))
    toxic = bool(traits.get("toxic", False))

    # ---- ① 浇水（★ 已有，★ 但这里也补一条「按间隔」的常规提醒）----
    if plan is not None:
        due_in = plan.water_due_in
        if plan.water_action and ("今天" in str(plan.water_action)
                                  or "该浇" in str(plan.water_action)):
            add("浇水", f"浇水 · {name}", 0,
                "；".join(plan.water_reasons[:2]) or f"已 {base_days} 天未浇", "high")
        elif due_in is not None and due_in <= 1:
            add("浇水", f"浇水 · {name}", 0,
                f"距上次浇水已 {plan.days_since_water} 天（周期 {base_days} 天）", "mid")
        elif plan.water_urgent:
            add("浇水", f"浇水 · {name}", 0, plan.water_action, "high")

    # ---- ② 施肥 ----
    if plan is not None and fert_days > 0:
        since_f = _auto_next(specimen, "last_fertilized", 0)
        if since_f is None or since_f >= fert_days:
            add("施肥", f"施肥 · {name}", 0,
                (f"距上次施肥已 {since_f} 天" if since_f is not None
                 else "还没有施肥记录")
                + f"（周期 {fert_days} 天，{traits.get('fert_type') or '通用液肥'}）",
                "mid")

    # ---- ③ 喷雾增湿（★ 喜湿的植物）----
    if humid_need >= 60 and (plan is None or plan.humidity_advice):
        add("喷雾", f"叶面喷雾 · {name}", 0,
            plan.humidity_advice if plan else f"适宜湿度 {humid_need}%，当前偏低",
            "low")

    # ---- ④ 转盆（★ 防偏冠）----
    add("转盆", f"转盆 · {name}", 14,
        f"每 14 天转 90°，避免枝叶偏向一边（{light} 光环境）", "low")

    # ---- ⑤ 修剪 ----
    if "花期" in stages or "结果期" in stages or cat == "开花":
        add("修剪", f"花后修剪 · {name}", 3,
            "花后剪掉残花与徒长枝，能促下一茬", "mid")
    elif cat in ("观叶", "特殊"):
        add("修剪", f"修剪枯叶 · {name}", 21, "摘除黄叶老叶，保持株型整洁", "low")

    # ---- ⑥ 换盆（★ 按月份 + 生长阶段）----
    if d.month in (3, 4, 5, 9, 10):
        add("换盆", f"换盆 · {name}", 0,
            f"{d.month} 月是换盆好时候（{traits.get('soil') or '疏松土'}）", "low")

    # ---- ⑦ 松土（★ 土培）----
    if cultivation == "土培":
        add("松土", f"松土 · {name}", 30, "每 30 天松一次表土，透气排水", "low")

    # ---- ⑧ 擦叶（★ 大叶观叶）----
    if cat == "观叶" and level <= 3:
        add("擦叶", f"擦叶片 · {name}", 20, "大叶观叶类每 20 天擦一次，除尘更透气", "low")

    # ---- ⑨ 病虫害巡检 ----
    add("检查", f"检查病虫害 · {name}", 14,
        f"每 14 天巡检一次（易发：{'、'.join(list(traits.get('risks') or ())[:2]) or '蚜虫、红蜘蛛'}）",
        "mid")

    # ---- ⑩ 水培专属 ----
    if cultivation == "水培":
        add("换水", f"换水 · {name}", 3 if season == "夏" else 7,
            "水培每 3~7 天换水（夏季 3 天）", "mid")
        add("营养液", f"浇营养液 · {name}", 15,
            "换水时补营养液，别只换清水", "mid")

    # ---- ⑪ 结果类 ----
    if "结果期" in stages or traits.get("fruit"):
        add("采收", f"采收 · {name}", 3,
            f"进入结果期，及时采收（{traits.get('fruit') or '果实'}）", "mid")
        if cat == "果树蔬菜":
            add("疏果", f"疏果 · {name}", 7, "坐果后每果只留 1~2 个，株型才健康", "low")

    # ---- ⑫ 授粉 ----
    if cat in ("果树蔬菜", "开花") and (
            "花期" in stages or traits.get("fruit")):
        add("授粉", f"人工授粉 · {name}", 2,
            "阳台/室内没有蜂蝶，摇一摇植株或棉签蘸粉授粉", "low")

    # ---- ⑬ 通风 ----
    if season == "夏":
        add("通风", f"通风 · {name}", 0, "闷热天气每天开窗通风，防红蜘蛛和霉菌", "mid")

    # ---- ⑭ 挪位（★ 按光照需求）----
    if plan is not None and plan.light_position:
        add("挪位", f"调整摆放 · {name}", 0,
            f"光照需求：{plan.light_position}（{plan.light_reason}）", "mid")

    # ---- ⑮ 防寒 ----
    if season in ("冬", "春") and int(traits.get("cold_c") or 10) >= 5:
        add("防寒", f"防寒保暖 · {name}", 0,
            f"适宜温度下限 {traits.get('cold_c')}℃，冷天挪到室内避风处", "mid")

    # ---- ⑯ 宠物安全提醒（★ 有毒的植物）----
    if toxic and not pet_safe:
        add("提醒", f"远离宠物 · {name}", 0,
            "这株对猫狗有毒，放在宠物够不到的位置", "mid")

    # ---- ⑰ 拍照记录 ----
    add("拍照", f"拍照记录 · {name}", 7, "每周拍一张，横向对比能看出长势", "low")

    # ---- ⑱ 根部检查（★ 兰花 / 水培 / 多肉）----
    if cultivation == "水培" or cat in ("特殊", "多肉"):
        add("查根", f"检查根系 · {name}", 30,
            "根发黑发软就是烂根，要及时处理", "low")

    # ---- ⑲ 支撑（★ 藤蔓 / 高杆）----
    if str(specimen.get("height_cm") or 0) and float(specimen.get("height_cm") or 0) > 30:
        add("支撑", f"搭支架 · {name}", 0,
            f"株高 {specimen.get('height_cm')}cm，需要支撑防倒伏", "low")

    # ---- ⑳ 采药提醒（★ 开花类的花后）----
    if "花期" in stages:
        add("采种", f"采收种子 · {name}", 30,
            "花后留种的话，等种子成熟再采", "low")

    # ★ 排序：★ 优先级 → 日期
    order = {"high": 0, "mid": 1, "low": 2}
    out.sort(key=lambda x: (order.get(x.get("pri", "mid"), 1), x.get("due", "")))
    return out


def compute_plan(specimen: dict[str, Any], weather: dict[str, Any] | None = None,
                 today: date | None = None) -> dict[str, Any]:
    """★ 核心：算出这株植物今天该怎样养。

    ``specimen`` 需要 name / species / category / location / light /
    water_freq / fert_freq / pot_size / height_cm / last_watered / last_fertilized
    ``weather`` 是 weather.fetch_weather 的返回（可以 ok=False，那就退化成
    「只按品种 + 季节」的通用方案，并在 basis 里说明）。
    """
    d = today or date.today()
    w = weather if (weather and weather.get("ok")) else {}
    traits, trait_src = find_traits(specimen)
    season = season_of(d)
    is_growing = season in traits.get("seasons", ("春", "夏", "秋"))

    name = str(specimen.get("name") or "这株植物")
    category = str(specimen.get("category") or traits.get("category") or "其它")
    plan = CarePlan(
        specimen_id=int(specimen.get("id") or 0),
        plant_name=name,
        species_matched=str(traits.get("matched") or ""),
        category=category,
        season=SEASON_NAME.get(season, season),
        today=d.isoformat(),
        weather_ok=bool(w),
    )

    # ---------------- 天气数值（没有天气就用「普通室内」假设） -------------
    if w:
        temp = _f(w.get("temp_c"), 22.0)
        hum = _f(w.get("humidity"), 50.0)
        tmax = _f(w.get("today_max_c"), temp)
        tmin = _f(w.get("today_min_c"), temp)
        cond = str(w.get("condition") or "")
        weather_text = (f"{w.get('location') or '当地'} {temp:g}℃，湿度 {hum:g}%，"
                        f"{cond}，今日 {tmin:g}~{tmax:g}℃")
    else:
        temp, hum, tmax, tmin, cond = 22.0, 50.0, 24.0, 20.0, ""
        weather_text = "没拿到当地天气，先按普通室内（22℃ / 湿度 50%）推算"

    # ---------------- ① 浇水间隔 ----------------
    base = _f(traits.get("base_days"), 7.0)
    f_temp = _temp_factor(temp)
    f_hum = _humidity_factor(hum)
    f_rain, rain_reason = _rain_factor(w)
    f_drought = 0.55 + 0.9 * _f(traits.get("drought"), 0.4)
    f_season = 1.0
    season_reason = ""
    if not is_growing:
        f_season = 1.9 if category == "多肉" else 1.45
        season_reason = (f"{plan.season}不在{plan.species_matched or category}的"
                         f"生长季，代谢慢 ×{f_season:g}")
    elif category == "多肉" and season == "夏":
        f_season = 1.5
        season_reason = "多肉夏季半休眠，控水 ×1.5"

    # 室内/室外：阳台、露台、室外、庭院 风大蒸发快
    loc = str(specimen.get("location") or "")
    outdoor = any(k in loc for k in ("阳台", "露台", "室外", "庭院", "院子", "门口", "天台"))
    f_place = 0.88 if outdoor else 1.1
    place_reason = ("摆在阳台/室外，通风好蒸发快 ×0.88" if outdoor
                    else "室内通风弱，土干得慢 ×1.1")

    days = base * f_temp * f_hum * f_season * f_drought * f_rain * f_place
    days = int(max(1, min(45, round(days))))

    plan.water_days = days
    plan.water_formula = (f"{base:g} 天 × 温度{f_temp:g} × 湿度{f_hum:g} × "
                          f"耐旱{f_drought:g}" +
                          (f" × 季节{f_season:g}" if f_season != 1.0 else "") +
                          f" × 浇水{f_rain:g} × 位置{f_place:g} ≈ {days} 天")

    plan.water_reasons = [
        f"品种：{trait_src}；耐旱性 {_f(traits.get('drought')):.2f}"
        f"（基准 {base:g} 天）",
        f"温度 {temp:g}℃ → ×{f_temp:g}" if w else "没有实时温度，按 22℃ 取 ×1.0",
        f"空气湿度 {hum:g}% → ×{f_hum:g}" if w else "没有实时湿度，按 50% 取 ×1.0",
        season_reason or f"{plan.season}正是它的生长季，按常规 → ×1.0",
        place_reason,
    ]
    if rain_reason:
        plan.water_reasons.append(rain_reason)

    # 用户历史记录可覆盖基准（用户实际观察到的节奏更可信）
    hist_freq = _f(specimen.get("water_freq"), 0)
    if hist_freq > 0 and abs(hist_freq - days) >= 3 and category != "水生":
        # 用 0.6 历史 + 0.4 计算，避免历史值把天气影响吃掉
        blended = int(max(1, min(45, round(hist_freq * 0.6 + days * 0.4))))
        if blended != days:
            plan.water_reasons.append(
                f"参考你给这株记过的 {hist_freq:g} 天节奏，"
                f"按 6:4 折中成 {blended} 天")
            plan.water_formula += f" → 与你的历史节奏折中 → {blended} 天"
            days = blended
            plan.water_days = days

    # 上次浇水 → 今天该不该浇
    last = str(specimen.get("last_watered") or "").strip()
    if last:
        try:
            ld = datetime.strptime(last[:10], "%Y-%m-%d").date()
            since = (d - ld).days
            if since is not None and since < 0:   # 记录日期在未来 → 当成未知
                since = None
            plan.days_since_water = since
            due_in = days - since if since is not None else None
            plan.water_due_in = due_in
            if due_in is None:
                raise ValueError("日期不可用")
            if due_in <= 0:
                plan.water_urgent = due_in <= -2
                plan.water_action = ("今天该浇了" if due_in == 0
                                     else f"已经晚了 {-due_in} 天，尽快浇")
            elif due_in == 1:
                plan.water_action = "今天不用浇，明天浇"
            else:
                nxt = d.toordinal() + due_in
                nxt_d = date.fromordinal(nxt)
                plan.water_action = (f"今天不用浇，再过 {due_in} 天"
                                     f"（{nxt_d.month}/{nxt_d.day}）")
        except ValueError:
            plan.days_since_water = None
    if plan.days_since_water is None:
        plan.water_action = f"约 {days} 天浇一次"
        plan.water_hint = "还没记过浇水日期 —— 记一次就能算出下次具体哪天"

    # ---------------- ② 施肥 ----------------
    fert_base = _f(traits.get("fert_days"), 30)
    plan.fert_type = str(traits.get("fert_type") or "稀释均衡肥")
    if not is_growing:
        plan.fert_days = 0
        plan.fert_action = f"{plan.season}停肥"
        plan.fert_reasons.append(
            f"{plan.season}不是生长季，根系吸收弱，施肥容易烧根 → 停肥")
    elif temp < 12:
        plan.fert_days = 0
        plan.fert_action = "低温停肥（等回到 15℃ 以上）"
        plan.fert_reasons.append(f"当前 {temp:g}℃，低于 12℃ 施肥无意义且伤根")
    elif temp > 32:
        plan.fert_days = 0
        plan.fert_action = "高温停肥"
        plan.fert_reasons.append(f"当前 {temp:g}℃ 高温，根系半休眠，停肥")
    else:
        f = 1.0
        if season == "夏":
            f = 0.85
        elif season == "冬":
            f = 1.4
        plan.fert_days = int(max(7, round(fert_base * f)))
        plan.fert_reasons.append(
            f"{plan.species_matched or category}生长季施肥基准 {fert_base:g} 天"
            + (f"，{plan.season}调整 ×{f:g}" if f != 1.0 else ""))
        lf = str(specimen.get("last_fertilized") or "").strip()
        if lf:
            try:
                lfd = datetime.strptime(lf[:10], "%Y-%m-%d").date()
                gap = (d - lfd).days
                if gap < 0:          # 记录日期在未来 → 当成没记
                    raise ValueError("未来日期")
                left = plan.fert_days - gap
                plan.fert_action = (f"今天可以施肥（距上次 {gap} 天）" if left <= 0
                                    else f"再过 {left} 天施肥（距上次 {gap} 天）")
            except ValueError:
                plan.fert_action = f"每 {plan.fert_days} 天一次"
        else:
            plan.fert_action = f"每 {plan.fert_days} 天一次（还没记上次施肥）"

    # ---------------- ③ 光照 / 摆放位置（★ 随天气变） ----------------
    need = _f(traits.get("light_need"), 0.5)
    if need >= 0.85:
        pos = "南向阳台 / 露台全日照位置"
    elif need >= 0.65:
        pos = "南窗或东窗 30~80cm 内，充足直射或半直射"
    elif need >= 0.45:
        pos = "东窗 / 南窗 1 米内，明亮散射光，避开正午直晒"
    elif need >= 0.3:
        pos = "北窗或离窗 1~2 米的明亮处，忌直晒"
    else:
        pos = "室内明亮散射光处，离窗 2 米也够，忌直晒"

    light_bits: list[str] = [f"光照需求 {need:.2f} → {pos}"]
    if w:
        uv = _f(w.get("uv_index"))
        if need < 0.6 and uv >= 7:
            pos += "；今天紫外线强，加一层纱帘"
            light_bits.append(f"今天 UV {uv:g} 偏强，需遮一层")
        elif any(k in cond for k in ("阴", "雨", "雪")):
            pos += "；今天光照弱，可以临时往窗边挪 30~50cm"
            light_bits.append(f"今天{cond}，光照不足，挪近窗")
        if tmin <= _f(traits.get("cold_c"), 10):
            pos += "；避开窗缝冷风，别贴玻璃"
            light_bits.append(f"今日最低 {tmin:g}℃ 接近它的耐寒下限，防冷风")
        if tmax >= _f(traits.get("heat_c"), 33):
            pos += "；正午遮阴，别晒到叶片发烫"
            light_bits.append(f"今日最高 {tmax:g}℃ 超过耐热上限，防灼伤")
    plan.light_position = pos
    plan.light_reason = "；".join(light_bits)
    plan.position_short = (
        "南向阳台 / 露台" if need >= 0.85 else
        "南窗边" if need >= 0.65 else
        "东窗 / 南窗 1 米内" if need >= 0.45 else
        "北窗或离窗 1~2 米处" if need >= 0.3 else
        "室内明亮处")

    # ---------------- ④ 湿度 ----------------
    need_h = _f(traits.get("humidity"), 55)
    plan.humidity_need = f"{need_h:g}% 以上"
    plan.spray = bool(traits.get("spray")) and hum < need_h
    if not w:
        plan.humidity_advice = f"适宜湿度 {need_h:g}% 以上（没拿到实时湿度，按经验养护）"
    elif hum >= need_h + 10:
        plan.spray = False
        plan.humidity_advice = (f"当前湿度 {hum:g}% 已经够（它只要 {need_h:g}%），"
                                f"别喷雾，重点通风防病")
    elif hum >= need_h:
        plan.humidity_advice = f"当前湿度 {hum:g}% 刚好够（{need_h:g}%），不用额外加湿"
    else:
        gap = need_h - hum
        plan.humidity_advice = (f"当前湿度 {hum:g}% 比它需要的 {need_h:g}% 低 "
                                f"{gap:g}%，"
                                + ("每天早晚各喷雾一次，或旁边放水盘"
                                   if plan.spray else "可在旁边放一盆水提高局部湿度"))

    # ---------------- ⑤ 季节 / 天气风险 ----------------
    risks: list[dict[str, str]] = []
    cold_c = _f(traits.get("cold_c"), 10)
    heat_c = _f(traits.get("heat_c"), 33)
    if tmin <= cold_c:
        risks.append({"level": "高", "title": f"低温风险（{tmin:g}℃ ≤ 耐寒 {cold_c:g}℃）",
                      "why": f"{plan.season}夜间可能到 {tmin:g}℃，"
                             f"{plan.species_matched or name}容易停长甚至冻伤",
                      "todo": "搬离窗缝/门口，别在晚上浇水；水温接近室温再用"})
    if tmax >= heat_c:
        risks.append({"level": "高", "title": f"高温风险（{tmax:g}℃ ≥ 耐热 {heat_c:g}℃）",
                      "why": "高温下根系半休眠，水多就闷根",
                      "todo": "正午遮阴、加强通风，浇水改到清晨"})
    if w and (any(k in cond for k in ("雨", "雷")) or _f(w.get("precip_mm")) >= 1):
        risks.append({"level": "高", "title": "连阴雨·根腐风险",
                      "why": f"今天{cond}，湿度 {hum:g}%，土长时间不干",
                      "todo": "停浇、垫高花盆、开窗通风；发现叶黄立即脱盆查根"})
    if hum <= 40:
        risks.append({"level": "中", "title": "空气干燥·红蜘蛛与叶尖焦",
                      "why": f"湿度只有 {hum:g}%",
                      "todo": "叶背喷水、检查叶背有没有细密蛛网"})
    if not outdoor and plan.season == "冬季":
        risks.append({"level": "中", "title": "暖气房·叶尖焦枯",
                      "why": "室内供暖后空气干、温差大",
                      "todo": "远离暖气/空调出风口，托盘放湿石子"})
    if plan.season == "夏季" and category == "多肉":
        risks.append({"level": "中", "title": "多肉度夏·黑腐",
                      "why": "夏季多肉半休眠，闷湿最容易黑腐",
                      "todo": "控水、遮阴 50%、加强通风，别在叶心积水"})
    trait_risks = list(traits.get("risks", ()))
    if trait_risks and len(risks) < 4:
        risks.append({
            "level": "低",
            "title": f"{plan.species_matched or category}常见问题",
            "why": "、".join(trait_risks),
            "todo": "每周翻一次叶背和盆土，早发现好处理",
        })
    seen: set[str] = set()
    uniq: list[dict[str, str]] = []
    for r in risks:
        key = str(r.get("title") or "")
        # 「连阴雨·根腐风险」和「根腐（龟背竹常见）」算同一件事
        for token in ("根腐", "叶尖焦", "黑腐", "红蜘蛛", "冻伤", "灼伤", "徒长"):
            if token in key:
                key = token
                break
        if key in seen:
            continue
        seen.add(key)
        uniq.append(r)
    plan.risks = uniq[:5]

    # ---------------- ⑥ 换盆 ----------------
    months = tuple(traits.get("repot_months") or (3, 4, 5))
    if d.month in months:
        plan.repot = f"现在（{d.month} 月）就适合换盆"
        plan.repot_reason = f"{plan.species_matched or category}的换盆窗口在 {months} 月"
    else:
        plan.repot = f"等 {months[0]} 月前后再换盆"
        plan.repot_reason = (f"{plan.species_matched or category}换盆窗口是 {months} 月，"
                             f"现在换缓苗慢")
    ph = _f(specimen.get("height_cm"))
    pot = str(specimen.get("pot_size") or "")
    pot_num = _f("".join(ch for ch in pot if ch.isdigit() or ch == "."))
    if ph and pot_num and ph / pot_num >= 8:
        plan.repot_reason += (f"；植株 {ph:g}cm、盆 {pot_num:g}cm，冠幅已明显大于盆，"
                              f"建议换大 2~4cm 的盆")

    # ---------------- ⑦ 汇总 ----------------
    plan.basis = [f"品种匹配：{plan.species_matched or category}"]
    if w:
        plan.basis.append(f"天气（{w.get('source') or '实时'}）：{weather_text}")
    else:
        plan.basis.append("天气：未取到，按普通室内假设")
    plan.basis.append(f"日期：{d.isoformat()}（{plan.season}）")
    plan.weather_text = weather_text
    plan.confidence = "高" if w else "中"

    # ---------------- ⑧ 栽培方式 / 生育期 / 病虫害（2026-11-30）----------
    _decorate_plan(plan, traits, specimen, d)

    if plan.water_due_in is not None:
        plan.one_line = plan.water_action + " · 约 " + str(days) + " 天一次"
    else:
        plan.one_line = f"约 {days} 天浇一次 · 记一次浇水就能算准日子"
    return plan.to_dict()


def _decorate_plan(plan: CarePlan, traits: dict[str, Any],
                    specimen: dict[str, Any], d: date) -> None:
    """补上「栽培方式 / 生育期 / 病虫害 / 额外建议」。

    ★ 2026-11-30 新增。用户反馈「建议太机械化」——
      同一株植物在**花期**和**生长期**该做的事完全不同，
      果实类还要**授粉**，采收类要**掐尖**。
      这些不进公式，但必须进建议。
    """
    from . import knowledge_data as K

    # ---- 栽培方式 ----
    plan.cultivation = str(traits.get("cultivation") or "土培")
    plan.cultivation_note = str(traits.get("cultivation_note") or "")
    if plan.cultivation:
        plan.basis.append(f"栽培方式：{plan.cultivation}")

    # ---- 生育期 ----
    stage_key = str(traits.get("stage") or "")
    stages = list(traits.get("stages") or [])
    # 季节与生育期对不上时，用季节里最合适的那一个
    if stages:
        season = plan.season[:1]
        pick = next((s for s in stages if season in str(K.STAGES.get(s, {}).get("name", ""))),
                    stage_key or stages[0])
        stage_key = pick
    st = K.STAGES.get(stage_key) or {}
    plan.stage = stage_key
    plan.stage_name = str(st.get("name") or stage_key)
    plan.stage_focus = str(st.get("focus") or "")
    plan.stage_tip = str(st.get("tip") or "")
    if plan.stage_name:
        plan.basis.append(f"生育期：{plan.stage_name}")

    # ---- 结果 / 采收 ----
    plan.is_fruit = bool(traits.get("is_fruit"))
    plan.is_harvest = bool(traits.get("is_harvest"))
    plan.pollination = str(traits.get("pollination") or "")
    plan.fruit_tip = str(traits.get("fruit_tip") or "")
    if plan.is_fruit:
        plan.basis.append("结果类：按结果期口径给建议（含授粉）")
    if plan.is_harvest:
        plan.basis.append("采收类：按采收期口径给建议（含掐尖）")

    # ---- 病虫害：把「风险」翻译成「能做什么」----
    risks = [str(r) for r in (traits.get("risks") or ())]
    for r in risks[:6]:
        key = None
        for alias, k in K._PEST_ALIASES.items():
            if alias in r:
                key = k
                break
        if not key:
            continue
        p = K.pest_detail(key)
        if not p:
            continue
        plan.pest_warnings.append({
            "key": key,
            "name": p["name"],
            "severity": p["severity"],
        })
        plan.pest_advice.append({
            "key": key,
            "name": p["name"],
            "severity": p["severity"],
            "cause": p["cause"],
            "steps": list(p["steps"]),
            "prevent": list(p["prevent"]),
            "medicine": p["medicine"],
        })

    # ---- 额外建议（去机械化）----
    extra: list[str] = []
    if plan.stage_focus:
        extra.append(f"【{plan.stage_name}】{plan.stage_focus}")
    if plan.stage_tip:
        extra.append(plan.stage_tip)
    if plan.pollination:
        extra.append(f"授粉：{plan.pollination}")
    if plan.fruit_tip:
        extra.append(plan.fruit_tip)
    if plan.cultivation_note:
        extra.append(f"{plan.cultivation}要点：{plan.cultivation_note}")
    if traits.get("water_hint"):
        extra.append(f"浇水判断：{traits['water_hint']}")
    if plan.cultivation == "水培":
        extra.append("水培换水时**顺便补营养液**，别只换清水。")
    plan.extra_tips = extra

    # ★★ 2026-12-06：★ **丰富的自动待办**（★ 用户：★「自动待办要更丰富一些」）
    #   ★ 原来只有「浇水 / 施肥」两类 → ★ 现在按植物档案 + 季节 + 阶段
    #     自动推导 8~14 类养护事项（★ 转盆/修剪/喷雾/巡检/采收/授粉/松土/擦叶…）
    plan.auto_tasks = build_auto_tasks(specimen, traits, plan, d)


# ================================================================
# 5. 「养护风格」不再由用户选 —— 由这些植物 + 天气算出来
# ================================================================

def suggest_style(plans: list[dict[str, Any]]) -> dict[str, Any]:
    """由全部植物的方案反推出「系统建议的养护风格」。

    用户不需要选，系统告诉他：你这一批植物在这个地方，实际需要怎样的照看强度。
    """
    if not plans:
        return {"style": "还没有植物，先录一株", "basis": [], "detail": ""}

    water = [int(p.get("water_days") or 7) for p in plans]
    avg = sum(water) / len(water)
    urgent = [p for p in plans if p.get("water_urgent")]
    fert = [int(p.get("fert_days") or 0) for p in plans]
    fert_on = [x for x in fert if x > 0]

    if avg <= 4:
        style = "偏「勤照看」"
        freq = "每 2~3 天就要看一次土"
    elif avg <= 9:
        style = "偏「规律照看」"
        freq = "每周检查一次，按干湿决定浇不浇"
    elif avg <= 16:
        style = "偏「宽松照看」"
        freq = "每 10~14 天看一次即可"
    else:
        style = "偏「宁干勿湿」"
        freq = "半个月看一次就行，最容易犯的错是浇太勤"

    detail_each = "、".join(
        f"{p.get('plant_name') or '植物'} {p.get('water_days')} 天" for p in plans[:6])
    basis = [
        f"你这 {len(plans)} 株算出来的平均浇水间隔是 {avg:.1f} 天（{detail_each}）",
        f"其中 {len(urgent)} 株最近需要马上处理" if urgent else "目前没有急件",
        (f"需要施肥的有 {len(fert_on)} 株，间隔 {min(fert_on)}~{max(fert_on)} 天"
         if fert_on else "当前季节全部停肥"),
    ]
    if plans[0].get("weather_text"):
        basis.append("依据天气：" + str(plans[0]["weather_text"]))
    return {
        "style": style,
        "freq": freq,
        "basis": basis,
        "detail": f"系统建议：{style} —— {freq}。这个结论是按每株的品种习性 + 你当地实时天气 + 当前季节算出来的，不是预设风格。",
    }
