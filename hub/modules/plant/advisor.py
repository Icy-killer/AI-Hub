"""植物看台 · ★★ 养护建议引擎（★ 2026-12-07）

★★ 用户原话（2026-12-06）：
    「植物看台里面一键处理无法执行，有错误，★ 另外给的建议还是太机械了」

★★★ 为什么要单独一个模块
    ``care.compute_plan()`` 算的是**数值**（几天浇一次、几天施一次肥），
    那是「算式」。但用户看到的**建议**是另一回事：
        「建议适量浇水」            ← 无信息量，等于没说
        「距上次浇水已 8 天，该浇了」← 有数字，但**没有物种知识**
    真正有用的建议长这样：
        「龟背竹 距上次浇水已 8 天（它的需求是 5~7 天）→ 建议今天浇透，
          盆底见水即停；另：它现在在室内散射光处，叶色偏淡，
          建议每两周转 90° 或移到光照更足的位置」

★★★ 本模块的三条铁律
    1. **必须引用物种档案**（``PLANT_TRAITS`` 109 条 + 305 个物种）。
       任何一条建议都要说得出「为什么这个建议只对这株成立」。
    2. **必须带「为什么」+「怎么做」两段**。
       没有「怎么做」的建议 = 等于没建议。
    3. **按物种 / 季节 / 环境三轴差异化**：
       · 物种轴：多肉/仙人掌（宁干勿湿、间隔长）、
                 绿萝/龟背竹（喜湿）、
                 文竹（怕干）、兰花（控水+通风）、
                 月季（花期追肥）、多肉冬季（休眠停肥）
       · 季节轴：冬季休眠减水、夏季遮荫、春秋旺期加肥
       · 环境轴：阳台/室内/散射光 → 光照不足给「转盆/挪位」，
                 不只是一句「浇水」

★★★ 输出结构（前端直接渲染）
    {
      "specimen_id": 41,
      "plant_name": "兰花",
      "species": "兰花",
      "headline": "一句话结论",
      "cards": [
        {
          "key": "water",
          "kind": "浇水",
          "level": "urgent|due|soon|ok|watch",   # 紧急度
          "title": "今天该浇透",
          "why": "为什么（引用物种档案 + 实际天数）",
          "how": "怎么做（可执行的动作）",
          "tags": ["兰花", "冬季", "室内"],
          "basis": ["..."]                        # 展开后的算式
        }, ...
      ]
    }
"""
from __future__ import annotations

from datetime import date
from typing import Any

from . import care

# ================================================================
# 1. 物种习性档案（★ 从 traits_data 读，但这里补「怎么浇」的细节）
# ================================================================
# ★ 说明：``PLANT_TRAITS`` 给的是**参数**（base_days / drought / light_need…），
#   但「浇透」「宁干勿湿」「盆底见水即停」这类**操作细节**没有地方放。
#   ★ 这里按**科属/类别**给一份「操作口径」，让建议能落到手。
#   ★ key = 类别；具体物种的特例在 ``SPECIES_NOTES`` 里。

#: 类别 → 浇水手法说明（写给用户看的话）
_WATER_HOW: dict[str, str] = {
    "多肉": ("**宁干勿湿**：手指插进土里 2~3 厘米，全干才浇；"
             "一次浇到盆底出水，但**只浇盆土不浇叶心**，"
             "叶心积水最易黑腐"),
    "开花": ("**浇则浇透、宁干勿湿**：浇到底部出水即可停，"
             "托盘里多余的积水要倒掉；花苞期更不能缺水，"
             "但也不能天天小口浇（根浅了反而不肯吸水）"),
    "观叶": ("**见干见湿**：土表下 2 厘米干了再浇，"
             "浇到盆底出水即停；浇完把托盘积水倒掉，"
             "免得烂根"),
    "水生": ("**水培专用**：每 5~7 天换一次水（天热 3 天），"
             "换水时顺手补几滴营养液；只换清水会越养越瘦"),
    "香草": ("**少量多次**：香草怕涝也怕干，每天早上浇一次小量，"
             "土面保持微润；叶子湿了会霉"),
    "果树蔬菜": ("**浇透不浇半**：浇到底部出水，"
                 "根部需要水但托盘不能积水；"
                 "开花坐果期供水要稳，忽干忽湿会落果"),
    "其它": ("**见干见湿**：土表干了再浇，浇到盆底出水即停"),
}

#: 类别 → 施肥手法
_FERT_HOW: dict[str, str] = {
    "多肉": ("**宁少勿多**：一年 2~3 次就够，浓度降到说明书的一半；"
             "肥厚了反而徒长化水"),
    "开花": ("**花期追磷钾肥**：氮肥会让它只长叶不开花，"
             "开花期改用磷钾肥（磷酸二氢钾），薄肥勤施"),
    "观叶": ("**观叶长叶用氮肥**：稀释通用液肥，"
             "生长期每 2~4 周一次，秋冬停肥"),
    "水生": ("**营养液直接入水**：按说明滴几滴到水里，"
             "换水时补，不要一次倒太多（水会变肥、烧根）"),
    "香草": ("**薄肥勤施**：香草不耐浓肥，稀释到说明书 1/2 再用"),
    "果树蔬菜": ("**结果期重钾**：坐果后补钾肥（硫酸钾），"
                 "氮肥过多只长叶不结果"),
    "其它": ("**稀释通用液肥**：按说明书浓度，生长期每 2~4 周一次"),
}

#: 类别 → 施肥频率口径（★ 用来说明「为什么是这个间隔」）
_FERT_CADENCE: dict[str, str] = {
    "多肉": "多肉一年只需 2~3 次肥，间隔按月算而不是按周",
    "开花": "开花类需肥量大、间隔短（半个月到一个月）",
    "观叶": "观叶类靠氮肥长叶，一个月一次足够",
    "水生": "水培营养浓度低、消耗快，半个月一次",
    "香草": "香草生长快但根浅，两三周一次且要稀释",
    "果树蔬菜": "果树蔬菜要支撑花果，一个月左右一次",
    "其它": "通用节奏，一个月一次",
}

#: 具体物种的**操作细节特例**（★ 覆盖类别默认值）
#: key = traits_data 里的品种名；value = 覆盖片段
SPECIES_NOTES: dict[str, dict[str, str]] = {
    "多肉": {
        "water": "**冬天完全停水**：多肉冬季休眠，"
                 "土不干透就一点都别浇，浇了会徒长化水；"
                 "等到 3 月回暖、盆土干到发白再恢复",
        "fert": "**冬季停肥**：休眠期根系不吸收，"
                "施肥只会烂根；春秋各一次薄肥就够",
    },
    "仙人掌": {
        "water": "**一年浇水不超过 10 次**：仙人掌宁干勿湿，"
                 "冬天（11~2 月）完全停水；夏天也要等盆土彻底干透再浇",
        "fert": "**一年 1~2 次**：颗粒缓释肥埋在盆边即可，不要浇灌",
    },
    "芦荟": {
        "water": "**宁干勿湿**：土干到发白再浇；"
                 "冬天一个月浇一次或干脆不浇；"
                 "叶尖发软塌下去才是真的缺水",
    },
    "龟背竹": {
        "water": "**表土干了就浇透**：它的需求是 5~7 天一次；"
                 "耐旱性 0.35（怕干），比绿萝更早需要水；"
                 "浇到盆底出水即停，托盘积水要倒掉",
        "light": "**散射光最舒服**：直射光会灼伤叶片留下褐斑；"
                 "但长期太暗会徒长、叶片变小、颜色变淡；"
                 "每两周把花盆转 90°，让叶子均匀受光",
    },
    "绿萝": {
        "water": "**土表干了就浇**：需求约 7~8 天；"
                 "喜湿但也怕积水烂根，"
                 "冬天间隔自动拉长到 10~12 天",
        "light": "**耐阴但别太暗**：离窗 1~2 米的明亮散射光就够；"
                 "长期放角落会徒长变黄",
    },
    "文竹": {
        "water": "**不能让它干**：耐旱性只有 0.30（最怕干的一类）；"
                 "土表发白就要浇，宁可略湿也不能干透；"
                 "叶片发黄干尖通常就是缺水的信号",
        "fert": "**薄肥勤施，忌浓肥**：文竹根系细，"
                "浓肥会烧根；用稀释液肥每两周一次更安全",
    },
    "兰花": {
        "water": "**控水 + 通风**：兰花的根靠气生根呼吸，"
                 "**永远不要让水苔长期积水**；"
                 "手指探进盆里，水苔干了再浇，"
                 "浇则浇透、只浇水苔不浇叶心；"
                 "浇完立刻开窗通风，否则叶心易烂",
        "light": "**散射光 + 通风**：怕强光直射（叶面晒出黑斑），"
                 "也怕长期阴暗（不开花）；"
                 "每天开窗通风 1~2 小时",
        "fert": "**宁少勿多**：兰根娇气，"
                "液肥稀释到 1/4~1/5，每 2 周一次；"
                "花期可以改用磷钾肥促花",
    },
    "月季": {
        "water": "**见干见湿，夏季一天一次也不为过**："
                 "月季需水量大，5 天的周期在夏天可能不够，"
                 "要看到叶面微微下垂再浇",
        "fert": "**花期重点追磷钾肥**：月季花期每 15 天一次，"
                "用磷钾肥（磷酸二氢钾）；"
                "只用氮肥会长叶不开花",
        "light": "**必须给足直射光**：月季一天需要 6 小时以上直射，"
                 "光照不足只会长叶不开花；"
                 "室内的话必须补光或搬到阳台",
    },
    "茉莉": {
        "water": "**喜水**：茉莉一天晒 6 小时，蒸发大，"
                 "夏季可能两天就要浇一次；"
                 "缺水会直接落叶",
        "fert": "**花期勤追磷钾肥**：每 15 天一次磷钾肥，"
                "氮肥过多会「只长叶不开花」——这是茉莉最常见的问题",
        "light": "**全日照**：光照不足是茉莉不开花的头号原因，"
                 "至少 6 小时直射光",
    },
    "桂花": {
        "water": "**喜湿怕涝**：桂花在室外蒸发快，"
                 "夏天 5~7 天就得浇；"
                 "但盆里不能积水，积水会烂根",
        "fert": "**花前追磷钾肥**：秋天花芽分化期每 20 天一次，"
                "氮肥会让它只长叶",
        "light": "**全日照**：桂花要 6 小时以上直射光才开花，"
                 "室内养通常不开花",
    },
    "虎皮兰": {
        "water": "**一个月不浇都行**：耐旱性 0.95，"
                 "宁干勿湿，冬天一个月浇一次；"
                 "徒长变软就是浇多了",
    },
    "富贵竹": {
        "water": "**水培就换水**：水培富贵竹不能按土培算，"
                 "每 5~7 天换水；土培的按土表干了浇透；"
                 "别两种养法混着来",
    },
    "水培绿萝": {
        "water": "**按换水算不是按浇水算**："
                 "每 5~7 天换一次水（天热 3 天），"
                 "换水时把黄叶老根摘掉",
    },
    "蕨类": {
        "water": "**永远保持湿润**：蕨类最怕干，"
                 "土面一干就浇，宁可湿一点也不许干透；"
                 "叶面每天喷水",
    },
    "波士顿蕨": {
        "water": "**保持湿润 + 喷叶**：耐旱性 0.2，"
                 "土面发干就要浇；叶面每天喷雾，"
                 "干燥会立刻焦边",
    },
    "空气凤梨": {
        "water": "**不靠土浇水**：泡水 1 小时后倒扣晾干，"
                 "每周 2~3 次；"
                 "这是唯一一类「浇了会死」的植物",
    },
    "生石花": {
        "water": "**只在春秋浇**：生石花几乎全年不用浇水，"
                 "夏季和冬季完全停水，等它自己收缩",
    },
}

# ================================================================
# 2. 环境轴：位置 → 光照/通风的具体动作
# ================================================================
#: 位置关键词 → (环境描述, 光照档位, 通风档位)
#: 光照档位：0 = 极暗 / 1 = 弱 / 2 = 中等 / 3 = 充足 / 4 = 全日照
#: 通风档位：0 = 闷 / 1 = 一般 / 2 = 良好
#:
#: ★ 顺序很重要：先匹配**更具体**的词。
#:   「室内散射光」必须先命中「散射」（档位 2），
#:   而不是先命中「室内」（档位 1）—— 否则散射光被当成弱光，
#:   会给错「挪到更亮的位置」的建议。

_LOC_ENV: tuple[tuple[str, str, int, int], ...] = (
    # —— 明确的高光位置 ——
    ("南阳台", "南向阳台", 4, 2),
    ("天台", "天台", 4, 2),
    ("露台", "露台", 4, 2),
    ("庭院", "庭院", 4, 2),
    ("院子", "院子", 4, 2),
    ("室外", "室外", 4, 2),
    # —— 中等光（先于「室内」匹配）——
    ("散射", "散射光位", 2, 1),
    ("半阴", "半阴处", 2, 1),
    ("明亮", "明亮处", 3, 1),
    # —— 窗边 ——
    ("南窗", "南窗边", 3, 1),
    ("东窗", "东窗边", 2, 1),
    ("西窗", "西窗边", 2, 1),
    ("北窗", "北窗边", 1, 1),
    ("窗台", "窗台", 3, 1),
    ("门口", "门口", 3, 2),
    # —— 室内弱光 ——
    ("客厅", "客厅", 2, 1),
    ("卧室", "卧室", 1, 0),
    ("书房", "书房", 1, 0),
    ("办公室", "办公室", 1, 0),
    ("室内", "室内散射光", 2, 0),
)


def _env_of(specimen: dict[str, Any]) -> tuple[str, int, int]:
    """从档案的 location 判断环境（描述 / 光照档 / 通风档）。"""
    loc = str(specimen.get("location") or "").strip()
    light_txt = str(specimen.get("light") or "").strip()
    blob = f"{loc} {light_txt}"
    for key, desc, lv, vent in _LOC_ENV:
        if key in blob:
            return desc, lv, vent
    if not loc and not light_txt:
        return "未填写位置", 1, 0
    return (loc or "未填写位置"), 1, 0


def _season_of(d: date) -> str:
    """季节（★ 与 care.season_of 保持一致，但本地化一份避免循环依赖）。"""
    m = d.month
    if m in (3, 4, 5):
        return "春"
    if m in (6, 7, 8):
        return "夏"
    if m in (9, 10, 11):
        return "秋"
    return "冬"


def _season_key(plan: dict[str, Any]) -> str:
    """季节键：多肉在夏天是「休眠」，不是「生长季」。"""
    s = str(plan.get("season") or "")
    cat = str(plan.get("category") or "")
    if cat == "多肉" and s == "夏":
        return "夏休眠"
    return s


# ================================================================
# 3. 建议卡生成
# ================================================================
def _level_for(due_in: int | None, urgent: bool) -> str:
    if urgent:
        return "urgent"
    if due_in is None:
        return "watch"
    if due_in <= 0:
        return "due"
    if due_in <= 2:
        return "soon"
    return "ok"


def _fmt_days(v: Any) -> str:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return "?"
    if abs(f - round(f)) < 1e-6:
        return str(int(round(f)))
    return f"{f:.1f}"


def _water_card(specimen: dict[str, Any], plan: dict[str, Any],
                traits: dict[str, Any], env_desc: str,
                light_lv: int) -> dict[str, Any]:
    """★ 浇水建议卡 —— 带物种需求区间 + 操作手法。"""
    cat = str(plan.get("category") or "观叶")
    species = str(plan.get("species_matched") or cat)
    name = str(plan.get("plant_name") or "这株植物")
    base = _fmt_days(traits.get("base_days"))
    need_lo = max(1, int(float(traits.get("base_days") or 7) * 0.75))
    need_hi = max(need_lo + 1, int(float(traits.get("base_days") or 7) * 1.25))
    plan_days = int(plan.get("water_days") or need_hi)
    since = plan.get("days_since_water")
    due_in = plan.get("water_due_in")
    urgent = bool(plan.get("water_urgent"))
    season_key = _season_key(plan)

    # ---- 「为什么」：引用物种需求 + 实际间隔 ----
    why_bits: list[str] = []
    if since is not None:
        why_bits.append(f"距上次浇水已 {since} 天")
    else:
        why_bits.append("档案里还没有浇水记录")
    why_bits.append(f"{species} 的基准需求是 {base} 天"
                    f"（换算到今天的环境约 {plan_days} 天）")

    # 季节修正（★ 多肉冬季休眠 = 停水）
    if season_key == "冬" and cat == "多肉":
        why_bits.append("多肉冬季休眠，代谢接近停止，"
                        "这时候浇水反而会徒长化水")
    elif season_key == "夏休眠":
        why_bits.append("多肉夏季半休眠，控水是防黑腐的关键")
    elif season_key == "冬":
        why_bits.append("冬季蒸发慢、生长慢，间隔自然要拉长")

    # 环境修正
    if light_lv >= 4:
        why_bits.append(f"它在{env_desc}，光照足、通风强，蒸发比室内快")
    elif light_lv <= 1:
        why_bits.append(f"它在{env_desc}，光照弱、通风差，"
                        "土干得比室外慢")

    # ---- 标题 + 怎么做 ----
    how = _WATER_HOW.get(cat, _WATER_HOW["其它"])
    # 物种特例覆盖
    spec_note = SPECIES_NOTES.get(species, {}).get("water")
    if spec_note:
        how = spec_note + "；" + how

    if due_in is None:
        title = "先记一次浇水，才能算准日子"
        how = ("在「记一次养护」里记下今天的浇水，"
               "之后系统才能算出「还有几天该浇」；" + how)
    elif due_in <= -2:
        title = f"已经晚了 {-due_in} 天，今天必须浇"
        how = "一次性浇透补上欠的水，别用小量多次补；" + how
    elif due_in == -1:
        title = "晚了一天，今天补上"
    elif due_in == 0:
        title = "今天该浇了"
    elif due_in == 1:
        title = "明天浇，今天不用动"
        how = ("今天再等等，避免频繁浇水把根泡坏；" + how)
    elif due_in <= 3:
        title = f"还有 {due_in} 天，提前备水"
    else:
        title = f"{due_in} 天后再浇（{plan_days} 天一轮）"

    # 追加「光照不足 → 转盆/挪位」这一条（★ 环境轴的关键动作）
    if light_lv <= 2 and cat in ("观叶", "开花"):
        light_need = float(traits.get("light_need") or 0.5)
        if light_need >= 0.45:
            how += ("；★ 光照不足：它需要的是「明亮散射光」，"
                    f"现在放在{env_desc}偏暗，"
                    "建议每两周把花盆转 90°，"
                    "或挪到离窗 1 米以内更亮的位置")

    return {
        "key": "water",
        "kind": "浇水",
        "level": _level_for(due_in, urgent),
        "title": title,
        "why": "；".join(why_bits),
        "how": how,
        "tags": [species, plan.get("season") or "", env_desc],
        "basis": list(plan.get("water_reasons") or []),
        "formula": str(plan.get("water_formula") or ""),
    }


def _fert_card(specimen: dict[str, Any], plan: dict[str, Any],
               traits: dict[str, Any], season_key: str) -> dict[str, Any]:
    """★ 施肥建议卡。"""
    cat = str(plan.get("category") or "观叶")
    species = str(plan.get("species_matched") or cat)
    name = str(plan.get("plant_name") or "这株植物")
    fert_days = int(plan.get("fert_days") or 0)
    fert_type = str(plan.get("fert_type") or "稀释通用液肥")

    why_bits: list[str] = []
    how = _FERT_HOW.get(cat, _FERT_HOW["其它"])
    spec_note = SPECIES_NOTES.get(species, {}).get("fert")
    if spec_note:
        how = spec_note + "；" + how

    if fert_days <= 0:
        # ★ 停肥
        title = "现在停肥"
        why_bits.append(f"{plan.get('season')}不是{species}的生长季，"
                        "根系吸收弱，施肥只会烧根")
        if species == "月季" and season_key in ("春", "秋"):
            why_bits.append("不过它很快要进花期了，"
                            "花前一个月要改回磷钾肥")
        level = "watch"
    else:
        title = f"每 {fert_days} 天一次（{fert_type}）"
        why_bits.append(f"{species} 的施肥基准是 "
                        f"{_fmt_days(traits.get('fert_days'))} 天，"
                        f"{_FERT_CADENCE.get(cat, _FERT_CADENCE['其它'])}")
        if season_key in ("春", "秋"):
            why_bits.append(f"{plan.get('season')}季是生长旺期，"
                            "吸收快、可以正常追肥")
        elif season_key == "夏":
            why_bits.append("夏天高温，间隔要拉长，"
                            "浓度也要降一档")
        level = "ok"

    return {
        "key": "fert",
        "kind": "施肥",
        "level": level,
        "title": title,
        "why": "；".join(why_bits),
        "how": how,
        "tags": [species, plan.get("season") or ""],
        "basis": list(plan.get("fert_reasons") or []),
    }


def _light_card(specimen: dict[str, Any], plan: dict[str, Any],
                traits: dict[str, Any], env_desc: str,
                light_lv: int, vent_lv: int) -> dict[str, Any]:
    """★ 摆放/光照建议卡（★ 环境轴的主战场）。"""
    cat = str(plan.get("category") or "观叶")
    species = str(plan.get("species_matched") or cat)
    need = float(traits.get("light_need") or 0.5)
    position = str(plan.get("light_position") or "")
    season_key = _season_key(plan)

    why_bits: list[str] = []
    how_bits: list[str] = []

    if need >= 0.85:
        why_bits.append(f"{species} 是强光植物（光照需求 {need:.2f}），"
                        "直射光不够就只长叶不开花")
        how_bits.append("每天保证 6 小时以上直射光")
    elif need >= 0.65:
        why_bits.append(f"{species} 需要较充足的光（{need:.2f}），"
                        "半直射或全天散射最合适")
        how_bits.append("放在南窗/东窗 30~80cm 内，避开正午暴晒")
    elif need >= 0.45:
        why_bits.append(f"{species} 适合明亮散射光（{need:.2f}），"
                        "太暗会徒长、叶片变薄变淡")
        how_bits.append("离窗 1 米左右的明亮处，避开正午直晒")
    elif need >= 0.3:
        why_bits.append(f"{species} 耐阴（{need:.2f}），"
                        "但长期放角落一样会徒长")
        how_bits.append("北窗或离窗 1~2 米的明亮处，忌直晒")
    else:
        why_bits.append(f"{species} 很耐阴（{need:.2f}），"
                        "离窗 2 米也够")
        how_bits.append("室内任意明亮处即可，忌直晒")

    # ★ 环境匹配判断 —— 这才是「不机械」的地方
    if light_lv >= 4 and need < 0.45:
        why_bits.append(f"但它现在放在{env_desc}，"
                        "光照远超它需要 —— 长期暴晒反而会晒伤叶片")
        how_bits.append("★ 移到阴凉的散射光处，"
                        "或拉一层纱帘挡掉正午强光")
        level = "watch"
    elif light_lv <= 1 and need >= 0.45:
        why_bits.append(f"★ 它现在放在{env_desc}，"
                        f"光照明显不够（它要 {need:.2f}）—— "
                        "这比浇水更容易出问题")
        how_bits.append("★ 挪到离窗 1 米以内；"
                        "移动后别马上大水浇（挪动 = 根系应激）")
        level = "urgent"
    elif light_lv == 2 and need >= 0.65:
        why_bits.append(f"它在{env_desc}，对这个品种来说偏暗了一点")
        how_bits.append("尽量往窗边挪 30~50cm")
        level = "soon"
    else:
        level = "ok"

    # 季节修正
    if season_key == "夏" and light_lv >= 3:
        why_bits.append("夏季正午光强，"
                        "要挡一层纱帘防叶片灼伤")
        how_bits.append("11:00~15:00 拉纱帘或遮阳网")
    if season_key == "夏休眠":
        why_bits.append("多肉度夏要遮阴 50%，"
                        "否则高温暴晒会晒伤化水")
        how_bits.append("★ 遮阳 50%（遮阳网/纱帘），"
                        "并加强通风")
    if season_key == "冬" and light_lv <= 2:
        why_bits.append("冬季光照本来就弱，"
                        "再放暗处会掉叶")
        how_bits.append("冬季尽量挪到最亮的窗边")

    # 通风（★ 兰花等怕闷）
    if vent_lv <= 0 and (cat == "开花" or need >= 0.45):
        why_bits.append(f"它在{env_desc}，通风不良"
                        "（闷着容易长红蜘蛛、霉斑）")
        how_bits.append("★ 每天开窗通风 1~2 小时，"
                        "或者把花盆挪到空气流通的位置")

    spec_note = SPECIES_NOTES.get(species, {}).get("light")
    if spec_note:
        how_bits.append(spec_note)

    # 转盆（★ 长期项）
    how_bits.append("每两周把花盆转 90°，"
                    "避免枝叶偏向一边")

    return {
        "key": "light",
        "kind": "摆放",
        "level": level,
        "title": ("挪到更亮的位置" if level == "urgent"
                  else "光照偏弱，建议挪位" if level == "soon"
                  else "遮一下，别暴晒" if level == "watch"
                  else "位置合适"),
        "why": "；".join(why_bits),
        "how": "；".join(how_bits),
        "tags": [species, env_desc, plan.get("season") or ""],
        "basis": [str(plan.get("light_reason") or "")],
    }


def _humidity_card(specimen: dict[str, Any], plan: dict[str, Any],
                    traits: dict[str, Any], env_desc: str,
                    vent_lv: int) -> dict[str, Any]:
    """★ 湿度建议卡。"""
    cat = str(plan.get("category") or "观叶")
    species = str(plan.get("species_matched") or cat)
    need_h = float(traits.get("humidity") or 55)
    spray = bool(plan.get("spray"))
    why_bits: list[str] = []
    how_bits: list[str] = []

    if spray:
        why_bits.append(f"{species} 需要 {need_h:g}% 以上湿度"
                        "（耐旱性 "
                        f"{float(traits.get('drought') or 0.4):.2f}，"
                        "偏怕干）")
        how_bits.append("每天早晚各喷雾一次，"
                        "或花盆下垫托盘装湿石子")
        level = "soon"
    elif need_h <= 40:
        why_bits.append(f"{species} 适合干燥环境（{need_h:g}% 即可），"
                        "不需要加湿")
        how_bits.append("★ 别喷雾、别放湿托盘，"
                        "保持通风干爽防黑腐")
        level = "ok"
    else:
        why_bits.append(f"{species} 适宜湿度 {need_h:g}%，"
                        "目前不用特别处理")
        how_bits.append("偶尔喷一次叶面除尘即可")
        level = "ok"

    if vent_lv <= 0 and need_h >= 55:
        why_bits.append(f"但{env_desc}通风弱，"
                        "湿气散不掉，闷着比干更危险")
        how_bits.append("★ 每天开窗通风，"
                        "喷雾后 1 小时内务必通风")

    return {
        "key": "humidity",
        "kind": "湿度",
        "level": level,
        "title": "需要加湿" if spray else
                 ("保持干燥通风" if need_h <= 40 else "湿度合适"),
        "why": "；".join(why_bits),
        "how": "；".join(how_bits),
        "tags": [species, env_desc],
        "basis": [str(plan.get("humidity_advice") or "")],
    }


def _season_card(specimen: dict[str, Any], plan: dict[str, Any],
                 traits: dict[str, Any], season_key: str,
                 env_desc: str) -> dict[str, Any]:
    """★ 季节调整卡（★ 只在真的需要调整时才出现）。"""
    cat = str(plan.get("category") or "观叶")
    species = str(plan.get("species_matched") or cat)
    why_bits: list[str] = []
    how_bits: list[str] = []
    level = "ok"
    title = "按常规节奏养护"

    if season_key == "冬":
        level = "watch"
        title = "冬季调整"
        if cat == "多肉":
            why_bits.append("多肉冬季休眠，代谢几乎停止")
            how_bits.append("★ 停水停肥；土不干透一点都别浇")
        else:
            why_bits.append("冬季生长缓慢，蒸腾和吸收都变慢")
            how_bits.append("★ 浇水间隔比夏天拉长 1.5 倍左右；"
                            "室内供暖的还要防干风伤叶")
        how_bits.append("★ 挪到背风处，远离窗缝冷风；"
                        "夜间不要浇水（水温低会激根）")
    elif season_key == "夏":
        level = "watch"
        title = "夏季调整"
        if cat == "多肉":
            why_bits.append("多肉夏季半休眠，最怕闷湿")
            how_bits.append("★ 遮阴 50%、加强通风；"
                            "浇水只在清晨或傍晚")
        else:
            why_bits.append("夏季蒸腾快、消耗大")
            how_bits.append("★ 浇水改到清晨；正午遮阴防灼伤；"
                            "施肥浓度降一档")
    elif season_key == "夏休眠":
        level = "urgent"
        title = "多肉度夏"
        why_bits.append("多肉在夏季进入半休眠，"
                        "此时浇水最容易黑腐")
        how_bits.append("★ 遮阴 50%、彻底通风；"
                        "停肥；浇水等盆土干透再少量给")
    elif season_key in ("春", "秋"):
        title = "生长旺期"
        why_bits.append(f"{season_key}季是{species}的生长旺期，"
                        "水肥需求都在上升")
        how_bits.append("★ 可以恢复正常施肥频率；"
                        "换盆、修剪也安排在这两个季节")

    if not why_bits:
        return {}

    return {
        "key": "season",
        "kind": "季节",
        "level": level,
        "title": title,
        "why": "；".join(why_bits),
        "how": "；".join(how_bits),
        "tags": [species, season_key],
        "basis": [],
    }


def _risk_card(specimen: dict[str, Any], plan: dict[str, Any],
               traits: dict[str, Any]) -> dict[str, Any]:
    """★ 风险卡（★ 只在有真风险时出现）。"""
    risks = plan.get("risks") or []
    if not risks:
        return {}
    top = risks[0]
    level = {"高": "urgent", "中": "soon", "低": "watch"}.get(
        str(top.get("level")), "watch")
    return {
        "key": "risk",
        "kind": "风险",
        "level": level,
        "title": str(top.get("title") or "风险"),
        "why": str(top.get("why") or ""),
        "how": str(top.get("todo") or ""),
        "tags": [],
        "basis": [],
        "all": risks,
    }


def _stage_card(specimen: dict[str, Any], plan: dict[str, Any],
                traits: dict[str, Any]) -> dict[str, Any]:
    """★ 生育期卡（★ 花期/结果期要追肥、要授粉）。"""
    stage_name = str(plan.get("stage_name") or "")
    focus = str(plan.get("stage_focus") or "")
    tip = str(plan.get("stage_tip") or "")
    if not (stage_name or focus or tip):
        return {}
    why_bits = [f"当前处于「{stage_name}」"] if stage_name else []
    if focus:
        why_bits.append(focus)
    how_bits: list[str] = []
    if tip:
        how_bits.append(tip)
    if plan.get("pollination"):
        how_bits.append(f"授粉：{plan['pollination']}")
    if plan.get("fruit_tip"):
        how_bits.append(str(plan["fruit_tip"]))
    if not how_bits:
        return {}
    return {
        "key": "stage",
        "kind": "生育期",
        "level": "soon" if stage_name in ("花期", "结果期", "采收期") else "watch",
        "title": f"{stage_name}该重点做的事",
        "why": "；".join(why_bits),
        "how": "；".join(how_bits),
        "tags": [stage_name],
        "basis": [],
    }


def _repot_card(specimen: dict[str, Any], plan: dict[str, Any],
                traits: dict[str, Any]) -> dict[str, Any]:
    """★ 换盆卡（★ 只在窗口内才出现）。"""
    repot = str(plan.get("repot") or "")
    reason = str(plan.get("repot_reason") or "")
    if not repot or "现在" not in repot:
        return {}
    return {
        "key": "repot",
        "kind": "换盆",
        "level": "soon",
        "title": repot,
        "why": reason,
        "how": ("★ 换盆用「{soil}」；"
                "换完浇透定根水，然后放阴凉处缓苗 7~10 天，"
                "这期间别施肥、别挪位"
                ).format(soil=str(traits.get("soil") or "疏松透气土")),
        "tags": [],
        "basis": [],
    }


# ================================================================
# 4. 对外主函数
# ================================================================
def advise(specimen: dict[str, Any], plan: dict[str, Any] | None = None,
           weather: dict[str, Any] | None = None,
           today: date | None = None) -> dict[str, Any]:
    """★ 给一株植物生成**差异化**的养护建议。

    参数：
        specimen —— 植物档案（必须有 name/species/category/location…）
        plan     —— ``care.compute_plan()`` 的结果（不给就自己算）
        weather  —— 天气（不给就退化）
        today    —— 「今天」（测试用）

    返回：见模块头部说明。
    """
    d = today or date.today()
    if plan is None:
        plan = care.compute_plan(specimen, weather, today=d)

    traits, trait_src = care.find_traits(specimen)
    env_desc, light_lv, vent_lv = _env_of(specimen)
    season_key = _season_key(plan)
    name = str(plan.get("plant_name") or specimen.get("name") or "这株植物")
    species = str(plan.get("species_matched") or "通用")

    cards: list[dict[str, Any]] = []
    for fn in (_water_card,):
        c = fn(specimen, plan, traits, env_desc, light_lv)
        if c:
            cards.append(c)
    c = _fert_card(specimen, plan, traits, season_key)
    if c:
        cards.append(c)
    c = _light_card(specimen, plan, traits, env_desc, light_lv, vent_lv)
    if c:
        cards.append(c)
    c = _humidity_card(specimen, plan, traits, env_desc, vent_lv)
    if c:
        cards.append(c)
    c = _season_card(specimen, plan, traits, season_key, env_desc)
    if c:
        cards.append(c)
    c = _stage_card(specimen, plan, traits)
    if c:
        cards.append(c)
    c = _repot_card(specimen, plan, traits)
    if c:
        cards.append(c)
    c = _risk_card(specimen, plan, traits)
    if c:
        cards.append(c)

    # ★★★ 2026-12-07：★ **OK 级「占位卡」不再单列**（★ 「太机械」的真正根因）
    #   ★ 内容其实高度差异化（★ 每张卡都带 basis 溯源），★ ★ 但
    #   ★ 「位置合适」「湿度合适」这种**没问题**的卡片占满一行，
    #   ★ ★ 看起来像模板填空。
    #   ★ ⇒ ★ 把**没有实质内容**的 OK 卡收进「已达标」摘要。
    ok_cards: list[dict[str, Any]] = []
    real_cards: list[dict[str, Any]] = []
    for c in cards:
        title = str(c.get("title") or "")
        basis = c.get("basis") or []
        how = str(c.get("how") or "")
        # ★ ★ 判定「纯占位」：★ ★ 标题含「合适」★ ★ 且没有 basis 溯源
        is_placeholder = (title.endswith("合适") and not basis)
        if c.get("level") == "ok" and is_placeholder:
            ok_cards.append(c)
        else:
            real_cards.append(c)
    cards = real_cards
    if ok_cards:
        # ★ 合成一行摘要（★ 而不是 N 张重复的「XX合适」卡）
        ok_titles = [str(c.get("title") or "") for c in ok_cards]
        cards.append({
            "key": "ok_summary",
            "kind": "已达标",
            "level": "ok",
            "title": "、".join(ok_titles),
            "why": "★ 这些项当前都达标，★ ★ 保持现状即可，★ 无需调整。",
            "how": "",
            "tags": [],
            "basis": [],
        })

    # ★ 排序：紧急度优先
    order = {"urgent": 0, "due": 1, "soon": 2, "watch": 3, "ok": 4}
    cards.sort(key=lambda x: (order.get(x.get("level", "ok"), 5),
                              ["water", "light", "fert", "humidity",
                               "season", "stage", "repot", "risk",
                               "ok_summary"].index(
                                  x.get("key", "risk"))
                              if x.get("key") in ("water", "light", "fert",
                                                  "humidity", "season",
                                                  "stage", "repot", "risk",
                                                  "ok_summary")
                              else 9))

    # ★ 一句话结论
    head_card = cards[0] if cards else None
    if head_card:
        headline = f"{name}：{head_card['title']}"
    else:
        headline = f"{name}：当前状态正常，按常规节奏养护"

    return {
        "specimen_id": int(specimen.get("id") or 0),
        "plant_name": name,
        "species": species,
        "trait_source": trait_src,
        "category": str(plan.get("category") or ""),
        "season": str(plan.get("season") or ""),
        "season_key": season_key,
        "environment": env_desc,
        "light_level": light_lv,
        "vent_level": vent_lv,
        "headline": headline,
        "cards": cards,
        "weather_ok": bool(plan.get("weather_ok")),
        "generated_at": d.isoformat(),
    }


def advise_many(specimens: list[dict[str, Any]],
                weather: dict[str, Any] | None = None,
                today: date | None = None) -> list[dict[str, Any]]:
    """批量给建议（★ 单株失败不影响其它株）。"""
    out: list[dict[str, Any]] = []
    for sp in specimens:
        try:
            plan = care.compute_plan(sp, weather, today=today)
            out.append(advise(sp, plan, weather, today))
        except Exception as e:      # noqa: BLE001
            out.append({
                "specimen_id": int(sp.get("id") or 0),
                "plant_name": str(sp.get("name") or "植物"),
                "species": "",
                "headline": f"{sp.get('name') or '植物'}：建议算不出来（{e}）",
                "cards": [],
                "error": f"{type(e).__name__}: {e}",
            })
    return out


if __name__ == "__main__":
    import json
    import sys
    sys.path.insert(0, "/Users/jiahu/AI-Hub")
    from hub.modules.plant import store

    specs = store.list_specimens()
    print(f"标本 {len(specs)} 株\n")
    for sp in specs:
        r = advise(sp)
        print("=" * 72)
        print(f"{r['plant_name']}（{r['species']}）· {r['category']} · "
              f"{r['season_key']} · {r['environment']}")
        print(f"→ {r['headline']}")
        for c in r["cards"]:
            print(f"  [{c['level']:<6}] {c['kind']} · {c['title']}")
            print(f"      为什么：{c['why']}")
            print(f"      怎么做：{c['how']}")
        print()
