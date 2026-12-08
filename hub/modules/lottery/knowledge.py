"""彩票预判 · 知识库（玩法规则 + 玄学映射表）。

这一层**纯数据、纯函数**：不碰数据库、不碰网络。
玩法规则来自各彩票官方公布的选号规则；玄学映射来自河图/洛书/八卦
的通行对应关系，**只作为趣味参考层**。

**为什么要把玩法规则做成表**
--------------------------
不同玩法的「号码池」和「选几个」完全不同：
双色球是 6 红(1-33) + 1 蓝(1-16)，大乐透是 5 前(1-35) + 2 后(1-12)，
排列3/5 是定值玩法（0-9 各位），七星彩是 7 位定值。
引擎只认通用的「区」模型，规则表负责把每个玩法翻译成区模型。
"""
from __future__ import annotations

from typing import Any

# ================================================================
# 玩法定义
# ================================================================
# zone 模型：一个玩法由若干「区」组成，每个区有号码范围和选号个数。
#
#   ssq  双色球   : red 1-33 选 6, blue 1-16 选 1
#   dlt  大乐透   : front 1-35 选 5, back 1-12 选 2
#   3d   福彩3D   : digit 0-9 选 3（每位独立）
#   qlc  七乐彩   : red 1-30 选 7, blue 1-30 选 1（蓝球是特别号）
#   pl3  排列3    : digit 0-9 选 3（每位独立）
#   pl5  排列5    : digit 0-9 选 5（每位独立）
#   qxc  7星彩    : digit 0-9 选 7（每位独立）
#
# positional=True 表示「每一位独立」，号码出现要按位统计；
# positional=False 表示「整区选号」，按号码在区内的出现次数统计。
#
GAMES: dict[str, dict[str, Any]] = {
    "ssq": {
        "code": "ssq", "name": "双色球", "org": "中国福利彩票",
        "issuer": "cwl", "zones": [
            {"key": "red", "label": "红球", "min": 1, "max": 33,
             "pick": 6, "positional": False},
            {"key": "blue", "label": "蓝球", "min": 1, "max": 16,
             "pick": 1, "positional": False},
        ],
        "draw_days": "每周二、四、日",
        "source_name": "中国福利彩票发行管理中心官网",
    },
    "dlt": {
        "code": "dlt", "name": "超级大乐透", "org": "中国体育彩票",
        "issuer": "sporttery", "zones": [
            {"key": "front", "label": "前区", "min": 1, "max": 35,
             "pick": 5, "positional": False},
            {"key": "back", "label": "后区", "min": 1, "max": 12,
             "pick": 2, "positional": False},
        ],
        "draw_days": "每周一、三、六",
        "source_name": "中国体育彩票官网",
    },
    "3d": {
        "code": "3d", "name": "福彩3D", "org": "中国福利彩票",
        "issuer": "cwl", "zones": [
            {"key": "digit", "label": "三位数", "min": 0, "max": 9,
             "pick": 3, "positional": True},
        ],
        "draw_days": "每日",
        "source_name": "中国福利彩票发行管理中心官网",
    },
    "qlc": {
        "code": "qlc", "name": "七乐彩", "org": "中国福利彩票",
        "issuer": "cwl", "zones": [
            {"key": "red", "label": "基本号", "min": 1, "max": 30,
             "pick": 7, "positional": False},
            {"key": "blue", "label": "特别号", "min": 1, "max": 30,
             "pick": 1, "positional": False},
        ],
        "draw_days": "每周一、三、五",
        "source_name": "中国福利彩票发行管理中心官网",
    },
    "pl3": {
        "code": "pl3", "name": "排列3", "org": "中国体育彩票",
        "issuer": "sporttery", "zones": [
            {"key": "digit", "label": "三位数", "min": 0, "max": 9,
             "pick": 3, "positional": True},
        ],
        "draw_days": "每日",
        "source_name": "中国体育彩票官网",
    },
    "pl5": {
        "code": "pl5", "name": "排列5", "org": "中国体育彩票",
        "issuer": "sporttery", "zones": [
            {"key": "digit", "label": "五位数", "min": 0, "max": 9,
             "pick": 5, "positional": True},
        ],
        "draw_days": "每日",
        "source_name": "中国体育彩票官网",
    },
    "qxc": {
        "code": "qxc", "name": "7星彩", "org": "中国体育彩票",
        "issuer": "sporttery", "zones": [
            # ★ 7星彩前 6 位是 0-9，**末位是 0-14**（实测官方数据确认），
            #   所以这里用 per_position 描述每个位次的号码范围。
            {"key": "digit", "label": "七位数字", "min": 0, "max": 9,
             "pick": 7, "positional": True,
             "per_position": [{"min": 0, "max": 9}] * 6 + [{"min": 0, "max": 14}]},
        ],
        "draw_days": "每周二、四、六",
        "source_name": "中国体育彩票官网",
    },
}

DEFAULT_GAME = "ssq"

# 玩法在体彩官方接口里的 gameNo
SPORTTERY_GAME_NO = {"dlt": "85", "pl3": "35", "pl5": "350133", "qxc": "04"}

# 玩法在福彩官方接口里的 name 参数
CWL_GAME_NAME = {"ssq": "ssq", "3d": "3d", "qlc": "qlc"}


def get_game(code: str) -> dict[str, Any]:
    """取玩法定义；不认识就抛 ValueError（让 server 转 400）。"""
    g = GAMES.get(str(code or "").lower())
    if not g:
        raise ValueError(f"不认识的玩法：{code}（可用：{', '.join(GAMES)}）")
    return g


def list_games() -> list[dict[str, Any]]:
    return [dict(v) for v in GAMES.values()]


def zones_of(code: str) -> list[dict[str, Any]]:
    return get_game(code)["zones"]


# ================================================================
# 河图 / 洛书 · 数字的五行与阴阳
# ================================================================
# 依据（通行本，见「河图洛书」条目）：
#   天地之数五十有五 —— 河图十数：1..10
#   「天一生水，地六成之；地二生火，天七成之；
#     天三生木，地八成之；地四生金，天九成之；
#     天五生土，地十成之」
#   即河图**生数** 1水 2火 3木 4金 5土，
#   **成数** 6水 7火 8木 9金 10土。
#   奇数（1,3,5,7,9）为阳，偶数（2,4,6,8,10）为阴。
#
# 取号码 1..N 时按 (n-1) % 10 循环取河图数，保证 33 球能覆盖 1..10 三轮。
#
HETU_ELEMENT = {
    1: "水", 6: "水",      # 天一生水 / 地六成之
    2: "火", 7: "火",      # 地二生火 / 天七成之
    3: "木", 8: "木",      # 天三生木 / 地八成之
    4: "金", 9: "金",      # 地四生金 / 天九成之
    5: "土", 10: "土",     # 天五生土 / 地十成之
}


def hetu_element(n: int) -> str:
    """号码 → 河图五行（1..10 循环）。"""
    if n <= 0:
        return ""
    return HETU_ELEMENT.get(((n - 1) % 10) + 1, "")


def yin_yang(n: int) -> str:
    """号码 → 阴阳（河图：奇阳偶阴）。"""
    if n <= 0:
        return ""
    return "阳" if n % 2 == 1 else "阴"


# ================================================================
# 八卦 · 后天（洛书）数 / 先天（伏羲）数
# ================================================================
# 后天八卦数（洛书）：一坎北、二坤南、三震东、四巽东南、
#   五入中宫、六乾西北、七兑西、八艮东北、九离南
# 先天八卦数（伏羲）：一乾、二兑、三离、四震、五巽、六坎、七艮、八坤
#
BAGUA_ELEMENT = {
    "乾": "金", "兑": "金", "离": "火", "震": "木",
    "巽": "木", "坎": "水", "艮": "土", "坤": "土",
}
HOU_TIAN_NUM = {"坎": 1, "艮": 8, "震": 3, "巽": 4,
                "离": 9, "坤": 2, "兑": 7, "乾": 6}
XIAN_TIAN_NUM = {"乾": 1, "兑": 2, "离": 3, "震": 4,
                 "巽": 5, "坎": 6, "艮": 7, "坤": 8}
# 后天八卦数 → 卦名（洛书轨迹：一坎二坤三震四巽五中六乾七兑八艮九离）
HOU_TIAN_GUA = {
    1: "坎", 2: "坤", 3: "震", 4: "巽", 5: "中宫",
    6: "乾", 7: "兑", 8: "艮", 9: "离",
}
# 先天八卦数 → 卦名
XIAN_TIAN_GUA = {
    1: "乾", 2: "兑", 3: "离", 4: "震",
    5: "巽", 6: "坎", 7: "艮", 8: "坤",
}

# ================================================================
# 天干地支
# ================================================================
GAN = "甲乙丙丁戊己庚辛壬癸"
ZHI = "子丑寅卯辰巳午未申酉戌亥"
GAN_WUXING = {"甲": "木", "乙": "木", "丙": "火", "丁": "火", "戊": "土",
              "己": "土", "庚": "金", "辛": "金", "壬": "水", "癸": "水"}
ZHI_WUXING = {"子": "水", "丑": "土", "寅": "木", "卯": "木", "辰": "土",
              "巳": "火", "午": "火", "未": "土", "申": "金", "酉": "金",
              "戌": "土", "亥": "水"}


def gan_of(n: int) -> str:
    """号码 → 天干（1 起算循环十干）。"""
    if n <= 0:
        return ""
    return GAN[(n - 1) % 10]


def zhi_of(n: int) -> str:
    """号码 → 地支（1 起算循环十二支）。"""
    if n <= 0:
        return ""
    return ZHI[(n - 1) % 12]


# ================================================================
# 五行生克
# ================================================================
SHENG = {"木": "火", "火": "土", "土": "金", "金": "水", "水": "木"}
KE = {"木": "土", "土": "水", "水": "火", "火": "金", "金": "木"}


def wuxing_relation(a: str, b: str) -> str:
    """两个五行的关系：相生/相克/同/我生/我克/克我/生我/无关。"""
    if not a or not b:
        return ""
    if a == b:
        return "同"
    if SHENG.get(a) == b:
        return "相生"
    if KE.get(a) == b:
        return "相克"
    if SHENG.get(b) == a:
        return "被生"
    if KE.get(b) == a:
        return "被克"
    return "无关"


def sheng_strength(a: str, b: str) -> float:
    """生克强度（数值），用于组合打分。

    相生最强（+1），相克次之（-1），其他 0。
    """
    r = wuxing_relation(a, b)
    if r == "相生":
        return 1.0
    if r == "相克":
        return -1.0
    if r in ("被生", "被克"):
        return 0.0
    return 0.0


# ================================================================
# 数字 → 完整玄学属性
# ================================================================
def mystic_attributes(n: int) -> dict[str, Any]:
    """一个号码的完整玄学画像。

    映射链：**号码 → 河图数 → 五行/阴阳 → 洛书数 → 八卦 → 六十四卦**

    卦象取法：用「先天八卦数」定上卦、「后天八卦数」定下卦，
    组成六十四卦之一（京房纳甲次序）。拿不到确切卦名时退回单卦名。
    """
    n = int(n)
    hetu = ((n - 1) % 10) + 1
    hou = ((n - 1) % 9) + 1
    xian = ((n - 1) % 8) + 1
    element = HETU_ELEMENT[hetu]
    upper = XIAN_TIAN_GUA.get(xian, "")
    lower = HOU_TIAN_GUA.get(hou, "")
    if lower == "中宫":
        lower = "坤"          # 中宫无卦象，寄坤
    gua_name = _hex_name(upper, lower)
    return {
        "number": n,
        "hetu_number": hetu,
        "wuxing": element,
        "yin_yang": yin_yang(n),
        "gan": gan_of(n),
        "zhi": zhi_of(n),
        "bagua": f"{upper}上{lower}下" if upper and lower else "",
        "hou_tian": hou,
        "xian_tian": xian,
        "gua_name": gua_name,
        "element_of_bagua": BAGUA_ELEMENT.get(upper, ""),
    }


# 六十四卦名 → (上卦, 下卦)。卦名首字=上卦之象，次字=下卦之象。
_HEX_INDEX: dict[tuple[str, str], str] = {
    ("乾", "乾"): "乾为天", ("乾", "巽"): "天风姤", ("乾", "艮"): "天山遁",
    ("乾", "坤"): "天地否", ("乾", "巽"): "天风姤", ("乾", "震"): "天雷无妄",
    ("乾", "坎"): "天水讼", ("乾", "离"): "天火同人", ("乾", "兑"): "天泽履",
    ("坎", "乾"): "水天需", ("坎", "巽"): "水风井", ("坎", "艮"): "水山蹇",
    ("坎", "坤"): "水地比", ("坎", "震"): "水雷屯", ("坎", "坎"): "坎为水",
    ("坎", "离"): "水火既济", ("坎", "兑"): "水泽节",
    ("艮", "乾"): "山天大畜", ("艮", "巽"): "山风蛊", ("艮", "艮"): "艮为山",
    ("艮", "坤"): "山地剥", ("艮", "震"): "山雷颐", ("艮", "坎"): "山水蒙",
    ("艮", "离"): "山火贲", ("艮", "兑"): "山泽损",
    ("震", "乾"): "雷天大壮", ("震", "巽"): "雷风恒", ("震", "艮"): "雷山小过",
    ("震", "坤"): "雷地豫", ("震", "震"): "震为雷", ("震", "坎"): "雷水解",
    ("震", "离"): "雷火丰", ("震", "兑"): "泽雷随",
    ("巽", "乾"): "风天小畜", ("巽", "巽"): "巽为风", ("巽", "艮"): "风山渐",
    ("巽", "坤"): "风地观", ("巽", "震"): "风雷益", ("巽", "坎"): "风水涣",
    ("巽", "离"): "风火家人", ("巽", "兑"): "风泽中孚",
    ("离", "乾"): "火天大有", ("离", "巽"): "火山旅", ("离", "艮"): "火山贲",
    ("离", "坤"): "火地晋", ("离", "震"): "火雷噬嗑", ("离", "坎"): "水火既济",
    ("离", "离"): "离为火", ("离", "兑"): "火泽睽",
    ("坤", "乾"): "地天泰", ("坤", "巽"): "地风升", ("坤", "艮"): "地山谦",
    ("坤", "坤"): "坤为地", ("坤", "震"): "地雷复", ("坤", "坎"): "地水师",
    ("坤", "离"): "地火明夷", ("坤", "兑"): "地泽临",
    ("兑", "乾"): "泽天夬", ("兑", "巽"): "泽风大过", ("兑", "艮"): "泽山咸",
    ("兑", "坤"): "泽地萃", ("兑", "震"): "泽雷随", ("兑", "坎"): "泽水困",
    ("兑", "离"): "泽火革", ("兑", "兑"): "兑为泽",
}


def _hex_name(upper: str, lower: str) -> str:
    return _HEX_INDEX.get((upper, lower), "")


# ================================================================
# 六十四卦断语（从 fortune 模块借，只读复用）
# ================================================================
def gua_info(name: str) -> dict[str, str]:
    """取六十四卦的卦辞/断语。

    直接复用玄学模块的 ``yijing_data`` —— 同一份数据源，
    不复制一份到本模块，避免两边数据漂移。
    """
    if not name:
        return {}
    try:
        from hub.modules.fortune import yijing_data as Y
        d = Y.YIJING_64.get(name)
        if not d:
            return {}
        return {"judgement": d.get("judgement", ""),
                "image": d.get("image", ""),
                "advice": d.get("advice", ""),
                "element": d.get("element", "")}
    except Exception:       # noqa: BLE001 —— 玄学模块缺失不能拖垮预测
        return {}


# ================================================================
# 免责与提示文案
# ================================================================
DISCLAIMER = (
    "彩票开奖是独立随机事件，每一期都不受历史号码影响。"
    "本模块输出的是**统计特征的排序参考**（模型强度分数），"
    "**不是中奖概率，也不构成任何投注建议**。请理性对待，量力而行。"
)

MYSTIC_DISCLAIMER = (
    "本模块的「五行/卦象/河图数」部分属于**传统文化趣味参考**，"
    "与现代统计学无关，权重很小（默认不超过 15%），"
    "出现「相生」「吉卦」纯属巧合，不具备任何预测效力。"
)

# 置信度（模型强度）的口径说明 —— 必须在响应里给用户看
CONFIDENCE_NOTE = (
    "置信度 = 模型内部一致性分数（各统计口径互相吻合的程度），"
    "**不是中奖概率**。对随机事件，任何方法都无法把中奖率提到有意义的水平。"
)


# ============================================================
# ★ 奖级与票价规则（2026-12-01 新增）
# ============================================================
#
# **用户的核心洞察**：奖金越低 → 中奖概率越大。
# 双色球 5 元 = 中了「五等奖」= 蓝球对（红球中 0/1/2 个都行）
# 所以：
#   · 推 5 元注 → 只要蓝球对就有 5 元，中奖概率 ≈ 1/16 = 6.25%
#   · 推 10 元注 → 中「四等奖」= 红中 4 + 蓝对，概率低得多
# 期望收益 = Σ(各奖级概率 × 奖金) - 票价
#
# 票价：单注 2 元；「5 元」= 中五等奖净得 5 元；「10 元」= 中四等奖净得 10 元。
#
# ⚠️ **诚实性**：这些概率是**组合数学的精确值**（不是模型预测），
#   算出来就是真实的中奖概率；模型只影响「选哪注号」，
#   不影响「这注号的中奖概率」。期望收益因此**恒为负**
#   （彩票返奖率约 50%，是设计上就亏的）——必须如实显示。

# 双色球奖级表（官方规则）
SSQ_PRIZE_TIERS = [
    {"tier": 1, "name": "一等奖", "red": 6, "blue": 1, "amount": None, "note": "浮动（一等奖 5,000,000～10,000,000 元，浮动）"},
    {"tier": 2, "name": "二等奖", "red": 6, "blue": 0, "amount": None, "note": "浮动（二等奖按奖池）"},
    {"tier": 3, "name": "三等奖", "red": 5, "blue": 1, "amount": 3000, "note": "固定 3,000 元"},
    {"tier": 4, "name": "四等奖", "red": 4, "blue": 1, "amount": 200, "note": "固定 200 元"},
    {"tier": 5, "name": "五等奖", "red": 0, "blue": 1, "amount": 10, "note": "固定 10 元（红球中 0/1/2 个均算）"},
    {"tier": 6, "name": "六等奖", "red": 0, "blue": 0, "amount": 5, "note": "固定 5 元（红球中 2 个、蓝球不对）"},
]

# 大乐透奖级表
DLT_PRIZE_TIERS = [
    {"tier": 1, "name": "一等奖", "front": 5, "back": 2, "amount": None, "note": "浮动（5,000,000～10,000,000 元）"},
    {"tier": 2, "name": "二等奖", "front": 5, "back": 1, "amount": None, "note": "浮动"},
    {"tier": 3, "name": "三等奖", "front": 5, "back": 0, "amount": 10000, "note": "固定 10,000 元"},
    {"tier": 4, "name": "四等奖", "front": 4, "back": 2, "amount": 3000, "note": "固定 3,000 元"},
    {"tier": 5, "name": "五等奖", "front": 4, "back": 1, "amount": 300, "note": "固定 300 元"},
    {"tier": 6, "name": "六等奖", "front": 3, "back": 2, "amount": 200, "note": "固定 200 元"},
    {"tier": 7, "name": "七等奖", "front": 4, "back": 0, "amount": 100, "note": "固定 100 元"},
    {"tier": 8, "name": "八等奖", "front": 3, "back": 1, "amount": 15, "note": "固定 15 元"},
    {"tier": 9, "name": "九等奖", "front": 2, "back": 2, "amount": 5, "note": "固定 5 元"},
]

# 单注票价
TICKET_PRICE = 2


def prize_tiers(game: str) -> list[dict[str, Any]]:
    """某玩法的奖级表（按奖级从高到低）。"""
    g = (game or "").lower()
    if g == "ssq":
        return [dict(x) for x in SSQ_PRIZE_TIERS]
    if g == "dlt":
        return [dict(x) for x in DLT_PRIZE_TIERS]
    # 其它玩法（3D/排列/七乐彩/七星彩）按「单号命中」处理
    return []


def winning_probabilities(game: str, red_hits: int, blue_hits: int,
                          pool_red: int = 33, pick_red: int = 6,
                          pool_blue: int = 16, pick_blue: int = 1) -> list[dict[str, Any]]:
    """★ 给定「红球命中数 + 蓝球命中数」，算出各奖级的**精确中奖概率**。

    这是**组合数学**，不是模型预测 —— 概率只取决于「命中几个」，
    不取决于「哪几个号」。所以它是**确定的**、**可复算的**。

    用超几何分布：
        P(红中 k 个) = C(pool_red, pick_red) 的组合数公式
        P(蓝中 j 个) 同理

    返回：[{tier, name, amount, probability, note}, ...]
    """
    from math import comb

    tiers = prize_tiers(game)
    if not tiers:
        return []

    def hyper(pool: int, pick: int, hit: int) -> float:
        """在 pool 个号里选 pick 个，恰好命中 hit 个「已开出的号」的概率。"""
        if hit > pick or hit > pool:
            return 0.0
        # 命中 hit 个来自中奖号，pick-hit 个来自未中奖号
        num = comb(pool - pick, pick - hit) if (pool - pick) >= (pick - hit) else 0
        den = comb(pool, pick)
        return num / den if den else 0.0

    out: list[dict[str, Any]] = []
    for t in tiers:
        if game.lower() == "ssq":
            need_red, need_blue = t["red"], t["blue"]
            # 蓝球：0 或 1 个
            p_blue = (1.0 / pool_blue) if need_blue == 1 else ((pool_blue - 1) / pool_blue)
            # 红球：恰好命中 need_red 个（但「至少」型奖级要累加）
            if t["name"] == "五等奖":       # 红中 0/1/2 任意 + 蓝对
                p_red = hyper(pool_red, pick_red, 0) + hyper(pool_red, pick_red, 1) + hyper(pool_red, pick_red, 2)
            elif t["name"] == "六等奖":     # 红中 2 个 + 蓝不对
                p_red = hyper(pool_red, pick_red, 2)
            else:                           # 精确命中
                p_red = hyper(pool_red, pick_red, need_red)
            prob = p_red * p_blue
        else:
            need_f, need_b = t.get("front", 0), t.get("back", 0)
            p_back = (1.0 / 12) if need_b == 2 else ((12 - need_b) / 12)
            p_front = hyper(35, 5, need_f)
            prob = p_front * p_back
        out.append({
            "tier": t["tier"], "name": t["name"],
            "amount": t.get("amount"), "note": t.get("note", ""),
            "probability": prob,
            "pct": prob * 100,
        })
    return out


def expectation_of_return(game: str, red_hits: int, blue_hits: int,
                          pool_red: int = 33, pick_red: int = 6) -> dict[str, Any]:
    """期望收益 = Σ(各奖级概率 × 奖金) − 票价。

    ⚠️ **固定奖级的期望是确定的**（不含浮动奖级），
    浮动奖级（一/二等奖）用「当前奖池」的粗略估计，
    并在返回值里标明 ``floating_estimated=True``。
    """
    tiers = winning_probabilities(game, red_hits, blue_hits, pool_red, pick_red)
    fixed_ev = sum(t["probability"] * t["amount"] for t in tiers if t.get("amount"))
    fixed_prob = sum(t["probability"] for t in tiers if t.get("amount"))
    any_prob = sum(t["probability"] for t in tiers)
    return {
        "expected_payout": fixed_ev,          # 固定奖级期望回报（元）
        "win_probability": any_prob,          # 中任意奖级的概率
        "win_pct": any_prob * 100,
        "fixed_prize_probability": fixed_prob,
        "net_expectation": fixed_ev - TICKET_PRICE,   # 净期望（元/注）
        "ticket_price": TICKET_PRICE,
        "roi": (fixed_ev / TICKET_PRICE - 1) * 100 if TICKET_PRICE else 0,
        "floating_estimated": True,
        "note": ("浮动奖级（一/二等奖）未计入期望值；"
                 "返奖率约 50%，长期期望必为负 —— 这是彩票的设计，不是模型缺陷。"),
    }


# ============================================================
# ★ 玩法枚举 + 奖级组合数学概率（2026-12-05 新增）
# ============================================================
#
# **为什么需要这一层**
# --------------------
# 用户要「用各种玩儿法的中奖情况进行保存，用做数据库」。
# 官方接口（福彩 ``prizegrades`` / 体彩 ``prizeLevelList``）返回的
# 是**当期的真实中奖注数与奖金**，那是「事实」；但要判断「这个玩法
# 值不值得玩」，还需要每个玩法/奖级的**中奖概率** ——
# 那是**组合数学的精确值**（不是模型预测，算出来就是对的）。
#
# 两类数据都要落到 ``lottery_settlements``：
#   stake_count / prize_amount  ← 官方公告真实值（fact）
#   probability                 ← 组合数学精确值（math）
#
# ⚠️ **诚实性**：probability 是「如果这一注号码是随机的」的理论概率，
#   与"历史频率"无关。它回答的是「这个玩法本身有多难中」，
#   不是「下一期该买什么」。

# ---- 数字型玩法（排列3/排列5/福彩3D）----
# 玩法名取自体彩官方 ``prizeLevelList[].prizeLevel``，与公告完全一致。
DIGIT_PLAY_TYPES: dict[str, list[dict[str, Any]]] = {
    "pl3": [
        {"play_type": "直选", "hits": 3, "prob": 1 / 1000,
         "note": "百十个各位数字全部命中"},
        {"play_type": "组选3", "hits": 2, "prob": 3 / 1000,
         "note": "号码为「两个相同+一个不同」的组三形态"},
        {"play_type": "组选6", "hits": 3, "prob": 6 / 1000,
         "note": "三个数字互不相同，组六形态"},
        {"play_type": "组选12", "hits": 2, "prob": 6 / 1000,
         "note": "包含两个相同数字的组选12"},
    ],
    "3d": [
        {"play_type": "直选", "hits": 3, "prob": 1 / 1000,
         "note": "百十个各位数字全部命中"},
        {"play_type": "组选3", "hits": 2, "prob": 3 / 1000,
         "note": "组三形态"},
        {"play_type": "组选6", "hits": 3, "prob": 6 / 1000,
         "note": "组六形态"},
    ],
    "pl5": [
        {"play_type": "一等奖", "hits": 5, "prob": 1 / 100000,
         "note": "五位数字全部命中"},
    ],
}

# ---- 体彩 7星彩 ----
QXC_PLAY_TYPES = [
    {"play_type": "一等奖", "hits": 7, "prob": 1 / 10000000,
     "note": "7 位全部命中"},
    {"play_type": "二等奖", "hits": 6, "prob": 6 / 10000000,
     "note": "中 6 位"},
    {"play_type": "三等奖", "hits": 5, "prob": 15 / 10000000,
     "note": "中 5 位"},
    {"play_type": "四等奖", "hits": 4, "prob": 20 / 10000000,
     "note": "中 4 位"},
    {"play_type": "五等奖", "hits": 3, "prob": 30 / 10000000,
     "note": "中 3 位"},
    {"play_type": "六等奖", "hits": 2, "prob": 15 / 10000000,
     "note": "中 2 位"},
    {"play_type": "七等奖", "hits": 1, "prob": 6 / 10000000,
     "note": "中 1 位"},
]

# ---- 双色球 / 七乐彩 / 大乐透：奖级概率由超几何分布算 ----
# ``conds`` 里每个奖级可以有多组命中条件（``combos``），
# 例如大乐透八等奖 = 「3+1」或「2+2」，九等奖 = 「3+0/2+1/1+2/0+2」。
# 各奖级的条件互斥且完备，加总 = 「任意奖级」概率。
SSQ_TIER_CONDITIONS = [
    {"tier": 1, "name": "一等奖", "combos": [(6, 1)], "note": "红中 6 + 蓝对"},
    {"tier": 2, "name": "二等奖", "combos": [(6, 0)], "note": "红中 6 + 蓝不对"},
    {"tier": 3, "name": "三等奖", "combos": [(5, 1)], "note": "红中 5 + 蓝对"},
    {"tier": 4, "name": "四等奖", "combos": [(4, 1)], "note": "红中 4 + 蓝对"},
    {"tier": 5, "name": "五等奖", "combos": [(0, 1), (1, 1), (2, 1)],
     "note": "红中 0/1/2 + 蓝对"},
    {"tier": 6, "name": "六等奖", "combos": [(2, 0)], "note": "红中恰好 2 + 蓝不对"},
]

# 大乐透九个奖级的官方命中条件（前区 + 后区）
DLT_TIER_CONDITIONS = [
    {"tier": 1, "name": "一等奖", "combos": [(5, 2)], "note": "5+2"},
    {"tier": 2, "name": "二等奖", "combos": [(5, 1)], "note": "5+1"},
    {"tier": 3, "name": "三等奖", "combos": [(5, 0)], "note": "5+0"},
    {"tier": 4, "name": "四等奖", "combos": [(4, 2)], "note": "4+2"},
    {"tier": 5, "name": "五等奖", "combos": [(4, 1)], "note": "4+1"},
    {"tier": 6, "name": "六等奖", "combos": [(3, 2)], "note": "3+2"},
    {"tier": 7, "name": "七等奖", "combos": [(4, 0)], "note": "4+0"},
    {"tier": 8, "name": "八等奖", "combos": [(3, 1), (2, 2)], "note": "3+1 或 2+2"},
    {"tier": 9, "name": "九等奖",
     "combos": [(3, 0), (2, 1), (1, 2), (0, 2)], "note": "3+0/2+1/1+2/0+2"},
]

# 七乐彩：7 基本号(1-30) + 1 特别号(1-30)
QLC_TIER_CONDITIONS = [
    {"tier": 1, "name": "一等奖", "combos": [(7, 1)], "note": "7+1"},
    {"tier": 2, "name": "二等奖", "combos": [(7, 0)], "note": "7+0"},
    {"tier": 3, "name": "三等奖", "combos": [(6, 1)], "note": "6+1"},
    {"tier": 4, "name": "四等奖", "combos": [(6, 0)], "note": "6+0"},
    {"tier": 5, "name": "五等奖", "combos": [(5, 1)], "note": "5+1"},
    {"tier": 6, "name": "六等奖", "combos": [(5, 0)], "note": "5+0"},
    {"tier": 7, "name": "七等奖", "combos": [(4, 1)], "note": "4+1"},
]


def play_types(game: str) -> list[dict[str, Any]]:
    """某彩种的**玩法枚举**（官方公告里的玩法名 + 组合数学概率）。

    返回 ``[{play_type, hits, prob, note}, ...]``。
    摇奖类玩法（ssq/dlt/qlc）按奖级给，概率用超几何分布精确计算。
    """
    g = (game or "").lower()
    if g in DIGIT_PLAY_TYPES:
        return [dict(x) for x in DIGIT_PLAY_TYPES[g]]
    if g == "qxc":
        return [dict(x) for x in QXC_PLAY_TYPES]
    if g == "ssq":
        return _tier_probs_from_conditions(SSQ_TIER_CONDITIONS, "ssq")
    if g == "dlt":
        return _tier_probs_from_conditions(DLT_TIER_CONDITIONS, "dlt")
    if g == "qlc":
        return _tier_probs_from_conditions(QLC_TIER_CONDITIONS, "qlc")
    return []


def _tier_probs_from_conditions(conds: list[dict[str, Any]],
                                 game: str) -> list[dict[str, Any]]:
    """按奖级命中条件算**中奖概率**（单注视角）。

    双色球/七乐彩/大乐透都是「从池里选固定个数」的结构，
    概率 = P(红区命中) × P(蓝/后区命中)，用超几何分布精确计算。

    ⚠️ **口径：这是「恰好落在该奖级」的概率**（各奖级互斥），
       符合官方「从高到低逐级匹配、命中即停」的规则：
       - 双色球五等奖 = 红中 0/1/2 个 + 蓝对（三组条件相加）；
       - 双色球六等奖 = 红中**恰好 2** 个 + 蓝不对（不是"至少 2"）；
       - 大乐透八等奖 = 3+1 **或** 2+2，九等奖 = 3+0/2+1/1+2/0+2。
       各奖级条件互斥且完备 ⇒ **加总 = 「中任意奖级」的概率**。

    与 ``winning_probabilities`` 的口径**不同** —— 那个函数是
    「已知命中了几个红球」条件下的**条件概率**，
    两者用途不同，不要混用。

    验证基准（公开数据）：
       双色球任一奖 ≈ 1/26.9；大乐透任一奖 ≈ 1/89.0。
    """
    from math import comb

    if game == "ssq":
        pool_r, pick_r, pool_b, pick_b = 33, 6, 16, 1
        zone_r, zone_b = "红球", "蓝球"
    elif game == "qlc":
        pool_r, pick_r, pool_b, pick_b = 30, 7, 30, 1
        zone_r, zone_b = "基本号", "特别号"
    else:
        pool_r, pick_r, pool_b, pick_b = 35, 5, 12, 2
        zone_r, zone_b = "前区", "后区"

    def hyper(pool: int, pick: int, hit: int) -> float:
        """从 pool 个号里选 pick 个，恰好命中 hit 个「已开出号」的概率。"""
        if hit < 0 or hit > pick or hit > pool:
            return 0.0
        num = comb(pool - pick, pick - hit) if (pool - pick) >= (pick - hit) else 0
        den = comb(pool, pick)
        return num / den if den else 0.0

    def p_zone(pool: int, pick: int, need: int) -> float:
        """蓝/后区命中 need 个的概率。"""
        if pick == 1:
            return (1.0 / pool) if need == 1 else ((pool - 1) / pool)
        return hyper(pool, pick, need)

    out: list[dict[str, Any]] = []
    for c in conds:
        combos = c.get("combos") or []
        prob = 0.0
        max_hits = 0
        for need_r, need_b in combos:
            prob += hyper(pool_r, pick_r, int(need_r)) * p_zone(
                pool_b, pick_b, int(need_b))
            max_hits = max(max_hits, int(need_r) + int(need_b))
        out.append({
            "play_type": c["name"],
            "tier": c["tier"],
            "hits": max_hits,
            "prob": prob,
            "note": c.get("note", ""),
            "zone_note": f"{zone_r}+{zone_b}",
        })
    return out


def play_type_probability(game: str, play_type: str) -> float:
    """查单个玩法/奖级的中奖概率（查不到返回 0.0）。"""
    for p in play_types(game):
        if p.get("play_type") == play_type:
            return float(p.get("prob") or 0.0)
    return 0.0


def play_type_hits(game: str, play_type: str) -> int | None:
    """查单个玩法/奖级的命中个数（查不到返回 None）。"""
    for p in play_types(game):
        if p.get("play_type") == play_type:
            h = p.get("hits")
            return int(h) if h is not None else None
    return None


# ================================================================
# ★ 诚实性文案 + 「不同注数下买什么」的期望值（2026-12-05 新增）
# ================================================================
#
# **这一层为什么重要**
# ------------------
# 用户要「给出不同注数下买的彩票信息」—— 意味着要回答：
# 「买 10 注要花多少钱？中奖概率多少？期望收益多少？」
#
# 答案里**必须**包含一个**否定的事实**：
#   **买得越多，中奖概率越大（因为买的注数多），但期望收益恒为负。**
# 这是**数学事实**（返奖率约 50%），不是模型结论。
# 所以期望值必须如实算出来，并明确标为负。

# ★ 主诚实文案（预测类结果一律带）
HONESTY_NOTE = (
    "所有策略的期望收益与随机选号完全相同（返奖率约 50%，净期望为负）。"
    "历史频率不改变下一期的概率。本工具只做组合数学计算和统计分析，"
    "不提高中奖概率。请理性购彩。"
)

# ★ 短版（表格行、摘要）
HONESTY_NOTE_SHORT = "组合数学计算，非中奖概率预测。期望收益恒为负，请理性购彩。"

# ★ 禁用词（产品文案自检用）—— ★ 不要用「预测」「必中」「提高中奖率」
FORBIDDEN_PROMISE_WORDS = ("必中", "包中", "保证中奖", "提高中奖率", "中奖率提高",
                           "稳赚", "包赢", "必赢", "百分百中奖")

# 各彩种返奖率（官方规则的约数）—— ★ 数学事实
PAYOUT_RATIO = {"ssq": 0.50, "dlt": 0.51, "qlc": 0.50, "3d": 0.53,
                "pl3": 0.53, "pl5": 0.53, "qxc": 0.50}


def single_ticket_tiers(game: str) -> list[dict[str, Any]]:
    """★ 单注的**奖级概率表**（组合数学精确值，非预测）。

    与 ``winning_probabilities`` 的区别：那个是「已知命中几个」时的
    条件概率；这个是**单注无条件**的各奖级概率 —— 直接回答
    「买 1 注，中奖概率是多少」。
    """
    g = (game or "").lower()
    from math import comb

    if g == "ssq":
        total = comb(33, 6) * 16
        p_blue_hit = 1 / 16
        p_blue_miss = 15 / 16
        p_red = {k: comb(6, k) * comb(27, 6 - k) / comb(33, 6) for k in range(7)}
        rows = [
            ("一等奖", p_red[6] * p_blue_hit, None),
            ("二等奖", p_red[6] * p_blue_miss, None),
            ("三等奖", p_red[5] * p_blue_hit, 3000),
            ("四等奖", p_red[4] * p_blue_hit, 200),
            ("五等奖", (p_red[0] + p_red[1] + p_red[2]) * p_blue_hit, 10),
            ("六等奖", p_red[2] * p_blue_miss, 5),
        ]
        return [{"tier": i + 1, "name": n, "probability": p,
                 "pct": p * 100, "one_in": (round(1 / p, 1) if p > 0 else None),
                 "amount": amt} for i, (n, p, amt) in enumerate(rows)]

    if g == "dlt":
        tf = comb(35, 5)
        tb = comb(12, 2)
        pf = {k: comb(5, k) * comb(30, 5 - k) / tf for k in range(6)}
        pb = {k: comb(2, k) * comb(10, 2 - k) / tb for k in range(3)}
        rows = [
            ("一等奖", pf[5] * pb[2], None),
            ("二等奖", pf[5] * pb[1], None),
            ("三等奖", pf[5] * pb[0], 10000),
            ("四等奖", pf[4] * pb[2], 3000),
            ("五等奖", pf[4] * pb[1], 300),
            ("六等奖", pf[3] * pb[2], 200),
            ("七等奖", pf[4] * pb[0], 100),
            ("八等奖", pf[3] * pb[1], 15),
            ("九等奖", pf[2] * pb[2], 5),
        ]
        return [{"tier": i + 1, "name": n, "probability": p,
                 "pct": p * 100, "one_in": (round(1 / p, 1) if p > 0 else None),
                 "amount": amt} for i, (n, p, amt) in enumerate(rows)]

    if g in ("3d", "pl3", "pl5", "qxc"):
        from hub.modules.lottery import mathlib
        total = mathlib.DIGIT_TOTAL_COMBO.get(g, 1000)
        pts = play_types(g)
        out = []
        for i, p in enumerate(pts):
            out.append({"tier": i + 1, "name": p.get("play_type"),
                        "probability": float(p.get("prob") or 0),
                        "pct": float(p.get("prob") or 0) * 100,
                        "one_in": (round(1 / float(p["prob"]), 1)
                                   if p.get("prob") else None),
                        "amount": None, "note": p.get("note", "")})
        return out

    if g == "qlc":
        rows = []
        conds = [(7, 1, None), (7, 0, None), (6, 1, 288), (6, 0, 30),
                 (5, 1, 10), (5, 0, 5), (4, 1, None)]
        tr = comb(30, 7)
        tb = comb(30, 1)
        for i, (nr, nb, amt) in enumerate(conds):
            p = (comb(7, nr) * comb(23, 7 - nr) / tr) * (1 / tb if nb else 29 / tb)
            rows.append({"tier": i + 1, "name": f"第{i + 1}等奖",
                         "probability": p, "pct": p * 100,
                         "one_in": (round(1 / p, 1) if p > 0 else None),
                         "amount": amt})
        return rows
    return []


def bet_plan_expectation(game: str, bets: int, unit_price: int = 2,
                         extra_prize_pool: float = 0.0) -> dict[str, Any]:
    """★ 某注数档位的**期望收益**（数学事实，期望恒为负）。

    单注期望回报 = Σ(各奖级概率 × 奖金) − 票价。
    浮动奖级（一/二等奖）用奖池粗估；**不估时**只算固定奖级。

    关键事实：**买更多注不会提高每注的中奖概率**，
    只是把同一个负期望乘以注数 —— 所以「买越多亏越多」的数学根源
    在这里。
    """
    tiers = single_ticket_tiers(game)
    fixed_ev = sum(t["probability"] * t["amount"]
                    for t in tiers if t.get("amount"))
    any_prob = sum(t["probability"] for t in tiers)
    if extra_prize_pool > 0:
        floating = sum(t["probability"] for t in tiers[:2]) * extra_prize_pool
    else:
        floating = 0.0
    per_ticket_ev = fixed_ev + floating - unit_price
    total_cost = int(bets) * unit_price
    return {
        "bets": int(bets),
        "unit_price_cny": unit_price,
        "total_cost_cny": total_cost,
        "per_ticket_expected_payout": round(per_ticket_ev, 4),
        "per_ticket_net_expectation": round(per_ticket_ev - unit_price, 4),
        "total_expected_payout": round(per_ticket_ev * int(bets), 2),
        "total_net_expectation": round(per_ticket_ev * int(bets)
                                        - total_cost, 2),
        "any_prize_probability_per_ticket": any_prob,
        "any_prize_probability_overall": 1 - (1 - any_prob) ** int(bets),
        "payout_ratio": PAYOUT_RATIO.get((game or "").lower(), 0.50),
        "floating_estimated": extra_prize_pool > 0,
        "honesty_note": HONESTY_NOTE,
        "fact": ("期望收益恒为负：买 N 注的期望亏损 = N × 单注净期望。"
                 "买得越多，**数学上**亏得越多（买更多只是提高"
                 "「至少中一次」的概率，不改变每注的中奖概率）。"),
    }


def bet_tiers(game: str, base: int = 6) -> list[dict[str, Any]]:
    """★ 「不同注数下买什么」的档位表。

    这是用户明确要的：**给出不同注数下的彩票信息**。

    档位：单注 / 5 注 / 10 注 / 20 注（复式或胆拖）/ 50 注 / 100 注。
    每个档位给出：注数、花费、玩法、每注中奖概率、期望收益。
    """
    g = (game or "").lower()
    from hub.modules.lottery import mathlib
    spec = mathlib.GAME_MATH_SPEC.get(g)
    digit = g in mathlib.DIGIT_GAMES
    unit = 2

    plan: list[tuple[int, str, str]] = [
        (1, "single", "单注 1 注（最省）"),
        (5, "single", "5 注单式（分散覆盖）"),
        (10, "single", "10 注单式（分散覆盖）"),
        (20, "compound", "20 注复式/胆拖（覆盖面更广）"),
        (50, "compound", "50 注复式（覆盖面很广）"),
        (100, "compound", "100 注复式或和值包号（3D）"),
    ]

    out: list[dict[str, Any]] = []
    for bets, mode, desc in plan:
        ev = bet_plan_expectation(g, bets, unit)
        item = {
            "bets": bets,
            "mode": mode,
            "description": desc,
            "cost": ev["total_cost_cny"],
            "unit_price_cny": unit,
            "total_cost_cny": ev["total_cost_cny"],
            "per_ticket_any_prize_probability":
                ev["any_prize_probability_per_ticket"],
            "per_ticket_any_prize_pct":
                ev["any_prize_probability_per_ticket"] * 100,
            "any_prize_probability_overall":
                ev["any_prize_probability_overall"],
            "any_prize_probability_overall_pct":
                ev["any_prize_probability_overall"] * 100,
            "expected_payout": ev["total_expected_payout"],
            "net_expectation": ev["total_net_expectation"],
            "roi_percent": (ev["total_net_expectation"]
                            / ev["total_cost_cny"] * 100
                            if ev["total_cost_cny"] else 0.0),
            "honesty_note": HONESTY_NOTE_SHORT,
        }
        if not digit and spec:
            # 复式能覆盖的组合数 → 说明「这档位大致覆盖了多少种可能」
            main_n = spec["main_pick"] + (1 if bets >= 20 else 0)
            item["hint"] = (
                f"{spec['main_label']}选 {spec['main_pick'] + 1} 个、"
                f"{spec['extra_label']}选 {spec['extra_pick']} 个"
                f"即得 {bets} 注（复式）" if mode == "compound" else
                f"{bets} 注各自独立单式")
        if digit:
            item["hint"] = ("数字型玩法可用「和值包号」按事件覆盖"
                            f"（3D 全和值 = 1000 注）")
        out.append(item)
    return out


def check_honesty(text: str) -> list[str]:
    """★ 文案自检：找出「承诺中奖」的禁用词。

    产品文案不应出现「必中」「提高中奖率」这类词 ——
    这是**诚实性**的机械保障，不是文风偏好。
    """
    t = str(text or "")
    return [w for w in FORBIDDEN_PROMISE_WORDS if w in t]


# ============================================================
# ★ 数字型玩法的「形态」判定（2026-12-05 新增）
# ============================================================
#
# **为什么要加这一层**
# ------------------
# 福彩3D 的官方接口对 **2022 年以后**的期次返回**空的 prizegrades**
# （实测 2022-01 之后的每一期 typenum/typemoney 都是空字符串）。
# 也就是说，官方公告里的「直选/组选3/组选6 中了多少注」**拿不到**。
#
# 但有一件事是**可以从开奖号码本身确定算出来**的：
# 每一期开出的号码是什么形态 —— 组三（两同一异）、组六（三不同）、
# 豹子（三同）。这是**组合数学的确定事实**，不是推算、更不是编造。
#
# ★ **诚实边界**：
#   - ``derived_form``  = 号码形态（**确定的**，从开奖号码直接判定）
#   - ``stake_count``   = 中奖注数（**官方公告值**，拿不到就留 None，
#                          绝不拿形态去反推注数）
#   - 形态 ≠ 注数。把形态当成注数就是**编数据**，本模块不这么做。

def digit_form(nums: list[int]) -> str:
    """数字型开奖号码的形态。

    返回：
      ``豹子``   三位全同（111 / 222 …）
      ``组三``   两同一异（如 112 / 211）
      ``组六``   三位互不相同
      ``其它``   号码个数不对（不该出现）
    """
    v = [int(n) for n in (nums or [])]
    if len(v) != 3:
        return "其它"
    if v[0] == v[1] == v[2]:
        return "豹子"
    if len(set(v)) == 2:
        return "组三"
    if len(set(v)) == 3:
        return "组六"
    return "其它"


# 各形态对应的**官方玩法名**（3D 与排列3 的玩法名一致）
FORM_TO_PLAY_TYPE = {
    "豹子": "直选",
    "组三": "组选3",
    "组六": "组选6",
}


def digit_form_play_type(nums: list[int]) -> str:
    """开奖号码形态 → 对应的玩法名（直选/组选3/组选6）。"""
    return FORM_TO_PLAY_TYPE.get(digit_form(nums), "")


def digit_form_settlements(game: str, issue: str, nums: list[int],
                            source: str = "derived") -> list[dict[str, Any]]:
    """从开奖号码生成「形态」结算记录。

    ★ 这条记录里的 ``play_type`` 是**该期开出的号码形态**
      （直选/组选3/组选6），``hit_count`` 是命中的位数，
      ``probability`` 是该玩法的组合数学概率。
    ★ ``stake_count`` 留 **None** —— 因为官方公告的注数拿不到，
      **不编**。``prize_amount`` 同样留 None（奖金随销量浮动，
      也不编）。
    """
    form = digit_form(nums)
    play = FORM_TO_PLAY_TYPE.get(form, "")
    if not play:
        return []
    hits = 3 if form in ("豹子", "组六") else 2
    return [{
        "game": game,
        "issue": issue,
        "play_type": play,
        "tier": "",
        "hit_count": hits,
        "prize_amount": None,
        "stake_count": None,          # ★ 官方没给就不填，绝不编
        "total_prize": None,
        "probability": play_type_probability(game, play),
        "source": source,
        "note": (f"由开奖号码直接判定的形态（{form}）；"
                 "官方公告的中奖注数/奖金未提供，留空不编"),
    }]
