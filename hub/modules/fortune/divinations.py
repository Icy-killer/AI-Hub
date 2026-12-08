"""玄学命理 · 六种占卜体系（确定性算法）。

全部**基于干支 / 五行 / 卦象**推导，同样的输入永远给同样的结果。
AI 只负责最后的「解读文案」，卦象本身不经过模型。

体系：
  1. bagua   八卦       —— 先天/后天卦、装卦、动爻、变卦、五行生克
  2. yijing  易经       —— 六十四卦、卦辞、爻辞
  3. liuren  大六壬/小六壬 —— 起课、三宫、天地盘、四课三传
  4. meihua  梅花易数   —— 时间起卦/数字起卦、体用生克
  5. tarot   塔罗占卜   —— 牌阵、抽牌、牌意
  6. astro   星象星座   —— 星座、宫位、日月五星
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
from typing import Any

from . import engine as E
from .yijing_data import YIJING_64, YIJING_ORDER  # noqa: E402

# ---------------------------------------------------------------- 八卦基础

# 三爻（自下而上）：0=阴 1=阳
# 乾☰ 阳阳阳 / 兑☱ 阳阳阴 / 离☲ 阳阴阳 / 震☳ 阳阴阴
# 巽☴ 阴阳阳 / 坎☵ 阴阳阴 / 艮☶ 阴阴阴 / 坤☷ 阴阴阳
BAGUA_NAMES = {
    (1, 1, 1): "乾", (0, 0, 1): "坤", (1, 0, 0): "震", (0, 1, 1): "巽",
    (0, 1, 0): "坎", (0, 0, 0): "艮", (1, 0, 1): "离", (1, 1, 0): "兑",
}
BAGUA_NATURE = {
    "乾": "天", "坤": "地", "震": "雷", "巽": "风",
    "坎": "水", "艮": "山", "离": "火", "兑": "泽",
}
BAGUA_ELEMENT = {
    "乾": "金", "兑": "金", "离": "火", "震": "木",
    "巽": "木", "坎": "水", "艮": "土", "坤": "土",
}
BAGUA_ATTR = {
    "乾": "健", "坤": "顺", "震": "动", "巽": "入",
    "坎": "陷", "艮": "止", "离": "丽", "兑": "悦",
}
# 后天八卦数（洛书）
HOU_TIAN_NUM = {"坎": 1, "艮": 8, "震": 3, "巽": 4, "离": 9, "坤": 2, "兑": 7, "乾": 6}
# 先天八卦数（伏羲八卦）
XIAN_TIAN_NUM = {"乾": 1, "兑": 2, "离": 3, "震": 4, "巽": 5, "坎": 6, "艮": 7, "坤": 8}
# 八卦对应的六十四卦序（京房八宫卦首）
BAGUA_PALACE = {
    "乾": ["乾为天", "天风姤", "天山遁", "天地否", "风地观", "山地剥", "火地晋", "火天大有"],
    "坎": ["坎为水", "水泽节", "水雷屯", "水火既济", "泽火革", "雷火丰", "地火明夷", "地水师"],
    "艮": ["艮为山", "山火贲", "山天大畜", "山泽损", "火泽睽", "天泽履", "风泽中孚", "风山渐"],
    "震": ["震为雷", "雷地豫", "雷水解", "雷风恒", "地风升", "水风井", "泽风大过", "雷火丰"],
    "巽": ["巽为风", "风天小畜", "风火家人", "风雷益", "天雷无妄", "火雷噬嗑", "山雷颐", "山风蛊"],
    "离": ["离为火", "火山旅", "火风鼎", "火水未济", "山水蒙", "风水涣", "天水讼", "天火同人"],
    "坤": ["坤为地", "地雷复", "地泽临", "地天泰", "雷天大壮", "泽天夬", "水天需", "水地比"],
    "兑": ["兑为泽", "泽水困", "泽地萃", "泽山咸", "水山蹇", "地山谦", "雷山小过", "雷泽归妹"],
}
# 八宫卦序（六十四卦由八卦宫排出来）
PALACE_ORDER = ["乾", "坎", "艮", "震", "巽", "离", "坤", "兑"]

# 三爻编码（**自下而上**，最低位在左）
# 乾 ☰ = 阳阳阳；兑 ☱ = 阳阳阴；离 ☲ = 阳阴阳；震 ☳ = 阳阴阴；
# 巽 ☴ = 阴阳阳；坎 ☵ = 阴阳阴；艮 ☶ = 阴阴阴；坤 ☷ = 阴阴阳
BAGUA_NAMES_INV = {
    "乾": 0b111, "兑": 0b011, "离": 0b101, "震": 0b001,
    "巽": 0b110, "坎": 0b010, "艮": 0b000, "坤": 0b100,
}

# 六十四卦名 → (上卦, 下卦)
# 卦名首字 = 上卦之象，次字 = 下卦之象；如「天风姤」= 上乾(天) 下巽(风)
_NATURE_TO_TRIGRAM = {v: k for k, v in BAGUA_NATURE.items()}


def _build_hex_index() -> dict:
    """建 (上卦, 下卦) → 卦名 的索引。"""
    idx = {}
    for gname in YIJING_64:
        if len(gname) < 2:
            continue
        if len(gname) == 3 and gname[1] == "为":
            tri = gname[0]
            idx[(tri, tri)] = gname
            continue
        up = _NATURE_TO_TRIGRAM.get(gname[0])
        low = _NATURE_TO_TRIGRAM.get(gname[1])
        if up and low:
            idx[(up, low)] = gname
    return idx


_HEX_INDEX = _build_hex_index()


def _hex_name(upper: str, lower: str) -> str:
    """按上下卦查六十四卦名。"""
    return _HEX_INDEX.get((upper, lower),
                           f"{BAGUA_NATURE[upper]}{BAGUA_NATURE[lower]}卦")


def _yao_name(yao: int, upper: str, lower: str) -> str:
    """爻名：初/二/三/四/五/上。"""
    names = {1: "初", 2: "二", 3: "三", 4: "四", 5: "五", 6: "上"}
    idx = 6 - yao if yao <= 3 else yao
    return f"{names[idx]}爻"


def _trigram(lines: list[int]) -> str:
    """三爻（自下而上）→ 卦名。"""
    if len(lines) != 3:
        raise ValueError("三爻")
    return BAGUA_NAMES[(lines[0], lines[1], lines[2])]


# ---------------------------------------------------------------- 1. 八卦

def bagua_divination(question: str = "", date_str: str = "",
                     numbers: list[int] | None = None,
                     method: str = "number") -> dict[str, Any]:
    """八卦占卜：先天/后天卦、装卦、动爻、变卦、五行生克。

    起卦：
      - number：给两个数字（缺省用日期数字），单数除以 8 取余为上卦，双数取下卦，
                动爻 = (和 mod 6) 或 0 则 6
      - time  ：用日期的干支数（先天八卦数）起卦
    """
    y, m, d = _parse_date(date_str)
    nums = list(numbers or [])
    if not nums:
        nums = [y + m + d, y * m + d]
    a, b = int(nums[0]), int(nums[1])
    if a <= 0 or b <= 0:
        a, b = abs(a) or 1, abs(b) or 1

    upper_num = a % 8 or 8
    lower_num = b % 8 or 8
    moving = (a + b) % 6 or 6

    up = _num_to_trigram(upper_num, "hou")
    low = _num_to_trigram(lower_num, "hou")
    lines = _trigram_lines(low) + _trigram_lines(up)     # 自下而上 6 爻

    # 装卦：变爻翻转
    new_lines = list(lines)
    new_lines[moving - 1] = 1 - new_lines[moving - 1]
    lower_changed = new_lines[:3]
    upper_changed = new_lines[3:]
    changed_lower = _trigram(lower_changed)
    changed_upper = _trigram(upper_changed)
    changed_name = f"{changed_upper}{changed_lower}卦"

    gua_name = _hex_name(up, low)
    yj = YIJING_64.get(gua_name, {})

    # 先天卦（由动爻与先天数反推）
    xian = _xian_tian_hex(lines)

    # 五行生克
    up_el = BAGUA_ELEMENT[up]
    low_el = BAGUA_ELEMENT[low]
    chg_up_el = BAGUA_ELEMENT[changed_upper]
    chg_low_el = BAGUA_ELEMENT[changed_lower]
    relation = _wuxing_relation(low_el, up_el)
    changed_relation = _wuxing_relation(chg_low_el, chg_up_el)

    # 互卦（2·3·4 与 3·4·5）
    hu_lower = _trigram(lines[1:4])
    hu_upper = _trigram(lines[2:5])
    hu_name = f"{hu_upper}{hu_lower}卦"

    # ★ 2026-11-30：给出**明确的吉凶定档 + 一句话行动结论**。
    #   原来只给「卦象 + 卦辞」——那是**复述经典**，不是断事。
    #   用户要的是「所以这次到底行不行、该怎么做」。
    grade, grade_line = _bagua_verdict(gua_name, relation, moving)

    return {
        "system": "bagua",
        "system_cn": "八卦占卜",
        "question": question,
        "date": f"{y:04d}-{m:02d}-{d:02d}",
        "method": "数字起卦" if method == "number" else "时间起卦",
        "numbers": [a, b],
        "moving_yao": moving,
        "moving_yao_name": _yao_name(moving, up, low),
        "本卦": {
            "name": gua_name,
            "上卦": up, "上卦象": BAGUA_NATURE[up], "上卦五行": up_el,
            "下卦": low, "下卦象": BAGUA_NATURE[low], "下卦五行": low_el,
            "上卦数": HOU_TIAN_NUM[up], "下卦数": HOU_TIAN_NUM[low],
            "先天卦": xian,
            "卦辞": yj.get("judgement", ""),
            "象辞": yj.get("image", ""),
            "建议": yj.get("advice", ""),
            "六爻": ["阳" if x else "阴" for x in lines],
        },
        "互卦": hu_name,
        "变卦": {
            "name": changed_name,
            "上卦": changed_upper, "下卦": changed_lower,
            "上卦五行": chg_up_el, "下卦五行": chg_low_el,
        },
        "五行生克": {
            "本卦": relation,
            "变卦": changed_relation,
        },
        "卦宫": _palace_of(up, low),
        # ★ 2026-11-30：吉凶定档 + 断语（前端会用它渲染醒目结论）
        "定档": grade,
        "断语": grade_line,
        "摘要": f"{gua_name}（上{BAGUA_NATURE[up]}下{BAGUA_NATURE[low]}）"
                f"，{_yao_name(moving, up, low)}动，变{changed_name}。"
                f"{yj.get('judgement', '')}",
    }


def _num_to_trigram(n: int, order: str = "hou") -> str:
    table = HOU_TIAN_NUM if order == "hou" else XIAN_TIAN_NUM
    for g, v in table.items():
        if v == n:
            return g
    return "乾"


def _trigram_lines(tri: str) -> list[int]:
    """八卦 → 三爻（自下而上 0=阴 1=阳）。

    BAGUA_NAMES_INV 的 bit0 = 下爻、bit1 = 中爻、bit2 = 上爻，
    所以直接按位取，不用 format（format 是高位在前）。
    """
    v = BAGUA_NAMES_INV[tri]
    return [(v >> i) & 1 for i in range(3)]


BAGUA_NAMES_INV = {
    "乾": 0b111, "兑": 0b011, "离": 0b101, "震": 0b001,
    "巽": 0b110, "坎": 0b010, "艮": 0b000, "坤": 0b100,
}


def _xian_tian_hex(lines: list[int]) -> str:
    """由六爻反推先天八卦名（先天数：乾1兑2离3震4巽5坎6艮7坤8）。"""
    lower = _trigram(lines[:3])
    upper = _trigram(lines[3:])
    up_x = next(g for g, v in XIAN_TIAN_NUM.items() if v == _xian_num(upper))
    low_x = next(g for g, v in XIAN_TIAN_NUM.items() if v == _xian_num(lower))
    return f"{up_x}{low_x}（先天）"


def _xian_num(tri: str) -> int:
    inv = {v: k for k, v in XIAN_TIAN_NUM.items()}
    return XIAN_TIAN_NUM[tri]


def _trigram_from_lines(lines: list[int]) -> str:
    return BAGUA_NAMES[(lines[0], lines[1], lines[2])]


def _palace_of(up: str, low: str) -> str:
    """京房八宫归属。"""
    gname = _hex_name(up, low)
    meta = YIJING_64.get(gname) or {}
    palace = meta.get("palace")
    if palace:
        return f"{palace}宫 · {gname}"
    return gname


def _wuxing_relation(lower_el: str, upper_el: str) -> str:
    """下卦对卦的五行关系。"""
    if E.SHENG.get(lower_el) == upper_el:
        return f"下{lower_el}生上{upper_el}：下生上，卦气顺行"
    if E.SHENG.get(upper_el) == lower_el:
        return f"上{upper_el}生下{lower_el}：上生下，卦气相养"
    if E.KE.get(lower_el) == upper_el:
        return f"下{lower_el}克上{upper_el}：下克上，事有阻力"
    if E.KE.get(upper_el) == lower_el:
        return f"上{upper_el}克下{lower_el}：上克下，外压内守"
    if lower_el == upper_el:
        return f"{lower_el}比和：卦气平和"
    return "—"


# ================================================================
# 卦象吉凶定档（★ 2026-11-30：把「复述卦辞」升级成「明确断事」）
# ================================================================
# 原来「摘要」只是「泽天夬（上泽下天），四爻动，变兑离卦。扬于王庭…」——
# 这是把《易经》原文念一遍，没回答「这次到底行不行」。
# 现在按传统卦象吉凶分档，并给一句能照着做的结论。

#: 卦名 → (定档, 一句话断语)。取自通行本卦象吉凶（吉/中平/凶）。
_HEX_GRADE: dict[str, tuple[str, str]] = {
    "乾为天": ("大吉", "刚健中正、六爻皆利，宜主动进取"),
    "坤为地": ("大吉", "柔顺承载、守成之象，宜顺不宜先"),
    "屯雷水": ("中平", "初生艰难、动则有阻，宜先备后进"),
    "山水蒙": ("中平", "蒙昧未明，宜求教明示，不宜自决"),
    "水天需": ("大吉", "需时而待，时机一到自然成"),
    "天水讼": ("凶", "争讼是非之象，宜退让求和，忌争到底"),
    "地水师": ("凶", "兴师动众之象，宜有备而来，忌仓促出兵"),
    "水地比": ("大吉", "亲比相辅，宜结盟借势，忌孤立"),
    "风天小畜": ("中平", "小有积蓄未成大器，宜积不宜散"),
    "天泽履": ("中平", "履虎尾，谨慎则安，忌躁进"),
    "地天泰": ("大吉", "天地交泰，上下通达，诸事顺遂"),
    "天地否": ("凶", "天地不交，闭塞不通，宜守宜退"),
    "天火同人": ("大吉", "同心协力之象，宜合作成事"),
    "火天大有": ("大吉", "大有所得，丰盛之象，宜进取"),
    "地山谦": ("大吉", "谦逊得众，愈谦愈得，宜以退为进"),
    "雷地豫": ("中平", "和乐有备，宜顺时而动，忌沉溺安逸"),
    "泽雷随": ("中平", "随时而动，从善如流则通"),
    "山风蛊": ("凶", "积弊待整之象，宜整顿修治，忌拖延"),
    "地泽临": ("大吉", "临事以正，阳气渐长，宜主动进取"),
    "风地观": ("中平", "观望省思，宜先看后动"),
    "火雷噬嗑": ("中平", "啃硬物之象，宜用强断事，但需依法度"),
    "山火贲": ("中平", "文饰之象，宜修饰外表，不宜虚饰内里"),
    "山地剥": ("凶", "阴剥阳尽，根基被损，宜止损守成"),
    "地雷复": ("中平", "一阳来复，转机初现，宜循序渐进"),
    "天雷无妄": ("大吉", "无妄则通，守正则吉，忌投机取巧"),
    "山天大畜": ("大吉", "大有蓄积，宜厚积而后发"),
    "山雷颐": ("中平", "养正宜慎，饮食言语皆当节制"),
    "泽风大过": ("凶", "栋梁过重，超出承载，宜减负求助"),
    "坎为水": ("凶", "重险叠至，宜谨守待时，忌涉险深入"),
    "离为火": ("中平", "明丽而附，光明相继，宜柔顺附丽"),    "泽山咸": ("中平", "感应相与，宜以诚待人，忌强求"),
    "雷风恒": ("大吉", "恒久之道，守常持久则通"),
    "天山遁": ("中平", "退避之象，宜暂时退守，勿强出头"),
    "雷天大壮": ("大吉", "阳刚壮盛，宜果决进取，忌恃力蛮干"),
    "火地晋": ("大吉", "日出地上，晋升之象，宜进取有功"),
    "地火明夷": ("凶", "光明受伤，宜韬晦自守，忌锋芒外露"),
    "风火家人": ("大吉", "齐家正位，各安其分则吉"),
    "火泽睽": ("凶", "乖离背违，宜求同存异，忌强行相合"),
    "水山蹇": ("凶", "蹇难阻滞，宜西南求援，忌独行"),
    "雷水解": ("大吉", "雷雨作解，险难消散，宜趁早脱困"),
    "山泽损": ("凶", "损下益上，宜损小利以全大，忌损益失当"),
    "风雷益": ("大吉", "损上益下，增益之象，宜有所付出"),
    "泽天夬": ("中平", "决断之象，五阳决一阴，宜刚决但防过刚"),
    "天风姤": ("中平", "不期而遇，偶遇之象，宜慎防小人"),
    "泽地萃": ("大吉", "聚集之象，宜聚合众力，共成大事"),
    "地风升": ("大吉", "积小成高，渐进上升之象，宜循序"),
    "泽水困": ("凶", "困穷之象，宜节流守志，忌妄动求变"),
    "水风井": ("中平", "井养不穷，宜守常待时，忌频繁改动"),
    "泽火革": ("中平", "变革之象，宜时机成熟时动，忌躁改"),
    "火风鼎": ("大吉", "鼎新之象，宜建立新局、稳固根本"),
    "震为雷": ("中平", "震动惊扰，宜及时应对，忌拖沓"),
    "艮为山": ("中平", "静止之象，宜稳住不动，忌强求进展"),
    "风山渐": ("大吉", "渐进有序，如木渐长，宜按部就班"),
    "雷泽归妹": ("凶", "归妹非正，位置不当，宜守分勿越"),
    "雷火丰": ("大吉", "丰大盛满，宜乘势而进，但防日昃"),
    "火山旅": ("凶", "行旅在外不定，宜柔顺自守，忌妄求"),
    "巽为风": ("中平", "柔顺入微，宜以谦逊渐进"),
    "兑为泽": ("中平", "和悦相说，宜以和悦待人，忌谄媚"),
    "风水涣": ("凶", "涣散之象，宜聚拢人心，忌放任离散"),
    "水泽节": ("大吉", "节以制度，有度则通，宜立规矩"),
    "风泽中孚": ("大吉", "诚信中孚，中心诚信则感通"),
    "雷山小过": ("中平", "飞鸟遗音，宜谨小慎微，忌大动作"),
    "水火既济": ("大吉", "事已成位，宜守成防乱"),
    "火水未济": ("凶", "事未竟而未成，宜谨慎续进，忌躁进"),
}


def _bagua_verdict(gua_name: str, relation: str,
                   moving: int) -> tuple[str, str]:
    """卦象 → (吉凶定档, 一句话断语)。

    定档优先看**卦象本身的传统吉凶**；
    动爻在下卦（1~3 爻，主内、主动）时略偏「事在人为」，
    在上卦（4~6 爻，主外、被动）时略偏「受制于外」。
    """
    grade, line = _HEX_GRADE.get(gua_name, ("中平", "卦象平和，按常理行事"))
    adj = ""
    if moving and moving <= 3:
        adj = "，变在内在己，主动权在你"
    elif moving and moving >= 4:
        adj = "，变在外在彼，结果多受外界左右"
    if relation and "克上" in relation:
        adj += "；下克上，事有阻力，要顶住"
    elif relation and ("生上" in relation or "相养" in relation):
        adj += "；卦气顺行，助力在旁"
    elif relation and "比和" in relation:
        adj += "；卦气平和，不添变故"
    return grade, line + adj


# ---------------------------------------------------------------- 2. 易经

YIJING_64_NAMES = list(YIJING_64.keys())


def yijing_divination(question: str = "", date_str: str = "",
                      numbers: list[int] | None = None) -> dict[str, Any]:
    """易经占：起卦得动爻，查六十四卦卦辞与爻辞。"""
    y, m, d = _parse_date(date_str)
    nums = list(numbers or [])
    if not nums:
        nums = [y + m + d, y * m + d]
    a, b = int(nums[0]), int(nums[1])
    a, b = abs(a) or 1, abs(b) or 1

    up = _num_to_trigram(a % 8 or 8, "hou")
    low = _num_to_trigram(b % 8 or 8, "hou")
    moving = (a + b) % 6 or 6
    lines = _trigram_lines(low) + _trigram_lines(up)
    new_lines = list(lines)
    new_lines[moving - 1] = 1 - new_lines[moving - 1]
    changed = f"{_trigram(new_lines[3:])}{_trigram(new_lines[:3])}卦"

    gua = _hex_name(up, low)
    yj = YIJING_64.get(gua, {"judgement": "", "image": "", "advice": ""})
    changed_name = changed.replace("卦", "")
    yj_changed = YIJING_64.get(changed_name, {})

    # 卦序（京房八宫序里的位置）
    order = _gu_order_of(gua)

    return {
        "system": "yijing",
        "system_cn": "易经占",
        "question": question,
        "date": f"{y:04d}-{m:02d}-{d:02d}",
        "numbers": [a, b],
        "本卦": gua,
        "卦辞": yj.get("judgement", ""),
        "象辞": yj.get("image", ""),
        "大象": yj.get("advice", ""),
        "动爻": _yao_name(moving, up, low),
        "变卦": changed_name,
        "变卦卦辞": yj_changed.get("judgement", ""),
        "六爻": [
            {"位": _yao_name(i + 1, up, low), "阴阳": "阳" if x else "阴",
             "动": (i + 1) == moving}
            for i, x in enumerate(lines)
        ],
        "上卦": up, "下卦": low,
        "卦宫": _palace_of(up, low),
        "卦序": order,
        "摘要": f"得{gua}卦，{_yao_name(moving, up, low)}动，变{changed_name}。"
                f"卦辞：{yj.get('judgement', '')}",
    }


def _gu_order_of(gua: str) -> str:
    """六十四卦宫位序（如「乾宫·第1卦」）。"""
    meta = YIJING_64.get(gua) or {}
    palace = meta.get("palace", "")
    try:
        no = YIJING_ORDER.index(gua) + 1
    except ValueError:
        no = 0
    if palace and no:
        return f"{palace}宫·通行本第{no}卦"
    if no:
        return f"通行本第{no}卦"
    return ""


# ---------------------------------------------------------------- 3. 六壬

def liuren_divination(question: str = "", date_str: str = "",
                      cast: dict[str, Any] | None = None,
                      cache_dir: str | None = None) -> dict[str, Any]:
    """大六壬 + 小六壬简断。"""
    y, m, d = _parse_date(date_str)
    ds = f"{y:04d}-{m:02d}-{d:02d}"
    c = cast or E.liuren_cast(ds, cache_dir=cache_dir)
    san = c.get("san_chuan", {}) or {}

    # 三宫：干方/支方/人元
    sangong = {
        "干方": {"干支": c.get("day_ganzhi", ""),
                "天将": E._tianjiang_of((c.get("day_ganzhi", "") or "子")[1:2]),
                "六亲": E._liuqin_of((c.get("day_ganzhi", "") or "子")[1:2])},
        "支方": {"干支": (c.get("day_ganzhi", "") or "子")[1:2],
                "天将": E._tianjiang_of((c.get("day_ganzhi", "") or "子")[1:2]),
                "六亲": E._liuqin_of((c.get("day_ganzhi", "") or "子")[1:2])},
        "人元": {"干支": c.get("day_ganzhi", ""),
                "天将": E._tianjiang_of((c.get("hour_ganzhi", "") or "子")[1:2]),
                "六亲": E._liuqin_of((c.get("hour_ganzhi", "") or "子")[1:2])},
    }

    # 三传释义
    trans = []
    for k in ("初傳", "中傳", "末傳"):
        v = san.get(k)
        if not v:
            continue
        parts = list(v) + ["", "", "", ""]
        zhi, tj, lq, dun = parts[0], parts[1], parts[2], parts[3]
        trans.append({
            "位": k, "地支": zhi, "天将": tj, "六亲": lq, "遁干": dun,
            "含义": _liuren_meaning(lq, tj, zhi),
        })

    # 大六壬完整课体（含四课）
    si_ke = c.get("si_ke", {}) or {}
    classes = []
    if isinstance(si_ke, dict):
        for k, v in si_ke.items():
            classes.append({"课": k, "内容": v})

    return {
        "system": "liuren",
        "system_cn": "大六壬 / 小六壬",
        "question": question,
        "date": ds,
        "节气": c.get("jieqi", ""),
        "农历月": c.get("cmonth", ""),
        "日干支": c.get("day_ganzhi", ""),
        "时干支": c.get("hour_ganzhi", ""),
        "格局": c.get("geju", []),
        "日马": c.get("ri_ma", ""),
        "三宫": sangong,
        "四课": classes,
        "三传": trans,
        "天地盘": c.get("tian_di_pan", {}),
        "地转天盘": c.get("di_zhuan", {}),
        "小六壬简断": c.get("xiaoliuren_brief", ""),
        "降级": bool(c.get("degraded")),
        "摘要": (f"大六壬课体 {'、'.join(c.get('geju', []) or []) or '不显'}；"
                 f"三传 " + " → ".join(f"{t['地支']}({t['六亲']})" for t in trans)
                 + f"。{c.get('xiaoliuren_brief', '')}"),
    }


def _liuren_meaning(liuqin: str, tianjiang: str, zhi: str) -> str:
    """六亲 + 天将 → 断语（确定性映射表）。"""
    lq = {
        "子孙": "子孙为福德之神，主平安喜乐、消除忧疑；子孙旺则病轻、官讼散。",
        "妻财": "妻财为财帛之神，主钱财货物、生意经营；财爻旺则进财，逢空破则破财。",
        "官鬼": "官鬼为克我之神，主官职、忧疑、疾病；鬼旺则事阻，遇合则解。",
        "兄弟": "兄弟为同辈之神，主竞争、破耗、分夺；兄动则财易散。",
        "父母": "父母为长辈文书之神，主消息、文书、庇护；父动则有文书或长辈之事。",
    }
    tj = {
        "贵人": "贵人临，主助力与体面，事有人扶持。",
        "青龙": "青龙主喜事、酒色、财喜；临之则有喜讯。",
        "朱雀": "朱雀主口舌、文书、争辩；临之宜慎言。",
        "六合": "六合主和合、婚姻、交易；临之易成。",
        "勾陈": "勾陈主田土、迟滞、纠缠；临之事多拖延。",
        "螣蛇": "螣蛇主虚惊、怪异、缠绕；临之防意外。",
    }
    txt = lq.get(liuqin, "")
    if tianjiang:
        txt += tj.get(tianjiang, "")
    if zhi in ("寅", "申", "巳", "亥"):
        txt += f"{zhi}为四孟之地，事有变数。"
    elif zhi in ("子", "午", "卯", "酉"):
        txt += f"{zhi}为四仲之地，事在正中。"
    return txt


# ---------------------------------------------------------------- 4. 梅花易数

def meihua_divination(question: str = "", date_str: str = "",
                       numbers: list[int] | None = None,
                       method: str = "time") -> dict[str, Any]:
    """梅花易数：时间起卦 / 数字起卦，体用生克。

    时间起卦：
      上卦 = (年支数 + 月 + 日) mod 8   （年支序数，子1丑2…）
      下卦 = (年支数 + 月 + 日 + 时支数) mod 8
      动爻 = (年支数 + 月 + 日 + 时支数) mod 6
    数字起卦：两个数分别取上下卦，和取动爻。
    """
    y, m, d = _parse_date(date_str)
    numbers = [int(x) for x in (numbers or []) if str(x).strip() != ""]

    if method == "number" or (method == "auto" and numbers):
        nums = numbers or [y + m + d, y * m + d]
        a, b = abs(int(nums[0])) or 1, abs(int(nums[1])) or 1
        up = _num_to_trigram(a % 8 or 8, "hou")
        low = _num_to_trigram(b % 8 or 8, "hou")
        moving = (a + b) % 6 or 6
        source = f"数字起卦（{a}, {b}）"
        detail = {"上卦数": a % 8 or 8, "下卦数": b % 8 or 8, "动爻": moving}
    else:
        L = E.lunar_of(f"{y:04d}-{m:02d}-{d:02d}")
        yz = L.getYearInGanZhiByLiChun()[1]
        hour_zhi = L.getTimeInGanZhi()[1]
        year_num = E.ZHI.index(yz) + 1
        hour_num = E.ZHI.index(hour_zhi) + 1
        s1 = (year_num + m + d) % 8 or 8
        s2 = (year_num + m + d + hour_num) % 8 or 8
        moving = (year_num + m + d + hour_num) % 6 or 6
        up = _num_to_trigram(s1, "hou")
        low = _num_to_trigram(s2, "hou")
        source = "时间起卦（年支+月+日 / +时支）"
        detail = {"年支序": year_num, "月": m, "日": d, "时支序": hour_num,
                  "上卦数": s1, "下卦数": s2, "动爻": moving}

    lines = _trigram_lines(low) + _trigram_lines(up)
    new_lines = list(lines)
    new_lines[moving - 1] = 1 - new_lines[moving - 1]
    changed = f"{_trigram(new_lines[3:])}{_trigram(new_lines[:3])}卦"

    # 体用：动爻所在之卦为用，另一卦为体
    moving_in_upper = moving > 3
    body = up if moving_in_upper else low      # 不动者为体
    use = low if moving_in_upper else up       # 动者为用
    body_el = BAGUA_ELEMENT[body]
    use_el = BAGUA_ELEMENT[use]
    relation = _ti_yong_relation(body_el, use_el)

    gua = _hex_name(up, low)
    yj = YIJING_64.get(gua, {})

    return {
        "system": "meihua",
        "system_cn": "梅花易数",
        "question": question,
        "date": f"{y:04d}-{m:02d}-{d:02d}",
        "起卦": source,
        "起卦明细": detail,
        "本卦": gua,
        "变卦": changed,
        "互卦": f"{_trigram(lines[2:5])}{_trigram(lines[1:4])}卦",
        "动爻": _yao_name(moving, up, low),
        "体卦": {"卦": body, "五行": body_el, "象": BAGUA_NATURE[body]},
        "用卦": {"卦": use, "五行": use_el, "象": BAGUA_NATURE[use]},
        "体用生克": relation,
        "卦辞": yj.get("judgement", ""),
        "象辞": yj.get("image", ""),
        "六爻": ["阳" if x else "阴" for x in lines],
        "摘要": f"{gua}，{_yao_name(moving, up, low)}动，变{changed}。"
                f"体{body}({body_el})用{use}({use_el})，{relation['结论']}",
    }


def _ti_yong_relation(body_el: str, use_el: str) -> dict[str, str]:
    """体用生克判定。"""
    if body_el == use_el:
        return {"关系": "比和", "结论": "体用比和，事稳，须主动求变方能成",
                "吉凶": "吉", "释义": "体用同为一线，力量均衡，宜守中待时。"}
    if E.SHENG.get(use_el) == body_el:
        return {"关系": "用生体", "结论": "用生体，外来助力，事有所成",
                "吉凶": "吉", "释义": "用卦生体卦，外助明显，谋事多顺。"}
    if E.SHENG.get(body_el) == use_el:
        return {"关系": "体生用", "结论": "体生用，泄气费力，求助反耗己",
                "吉凶": "凶", "释义": "体卦生用卦，自身力量被消耗，不宜再投入。"}
    if E.KE.get(use_el) == body_el:
        return {"关系": "用克体", "结论": "用克体，外来压力大于助力，事有阻",
                "吉凶": "凶", "释义": "用卦克体卦，阻力明显，宜退守待时。"}
    if E.KE.get(body_el) == use_el:
        return {"关系": "体克用", "结论": "体克用，自身力量占优，可成但须费神",
                "吉凶": "吉", "释义": "体卦克用卦，自身主动权在手，谋事可为。"}
    return {"关系": "—", "结论": "—", "吉凶": "平", "释义": "—"}


# ---------------------------------------------------------------- 5. 塔罗

TAROT_SPREADS = {
    "single": {"name": "单牌指引", "count": 1,
               "positions": ["核心指引"]},
    "three": {"name": "过去·现在·未来", "count": 3,
              "positions": ["过去", "现在", "未来"]},
    "sao": {"name": "现状·行动·结果", "count": 3,
            "positions": ["现状", "行动", "结果"]},
    "celtic": {"name": "凯尔特十字", "count": 10,
               "positions": ["现状", "阻碍", "根基", "过去", "顶点",
                             "未来", "自我", "环境", "希望与恐惧", "结果"]},
    "horseshoe": {"name": "马蹄阵", "count": 7,
                  "positions": ["现状", "阻碍", "过去", "可能的未来", "障碍",
                                "建议", "结果"]},
}


# 塔罗花色中文
SUIT_CN = {"wands": "权杖", "cups": "圣杯", "swords": "宝剑", "pentacles": "星币"}


def tarot_divination(question: str = "", date_str: str = "",
                     spread: str = "three", seed: str = "",
                     deck: list[dict[str, Any]] | None = None,
                     cn_map: dict[str, Any] | None = None) -> dict[str, Any]:
    """塔罗占卜：牌阵、抽牌、牌意解读。"""
    y, m, d = _parse_date(date_str)
    sp = TAROT_SPREADS.get(spread, TAROT_SPREADS["three"])
    deck = deck or []
    if not deck:
        deck = E.builtin_deck()
    cn_map = cn_map or {}

    seed_text = seed or f"{y:04d}-{m:02d}-{d:02d}|{spread}|{question}"
    cards = E.draw_tarot(deck, seed_text, sp["count"])

    positions = []
    for i, c in enumerate(cards):
        pos_name = sp["positions"][i] if i < len(sp["positions"]) else f"第{i + 1}张"
        # 中文牌库结构：{"cn_name": "星币三", "kw": [...], "act": "..."}
        cninfo = cn_map.get(c["name"]) or {}
        if isinstance(cninfo, str):
            cninfo = {"cn_name": cninfo}
        cn_name = cninfo.get("cn_name") or c["name"]
        keywords = cninfo.get("kw") or c["keywords"]
        action = cninfo.get("act") or c.get("action", "")
        positions.append({
            "位置": pos_name,
            "牌": cn_name,
            "牌名": c["name"],
            "正逆位": "逆位" if c["reversed"] else "正位",
            "关键词": keywords,
            "牌意": c.get("meaning", ""),
            "提示": action,
            "花色": SUIT_CN.get(c.get("suit") or "", "大阿卡纳"),
        })

    # 元素统计
    suit_count: dict[str, int] = {}
    for c in cards:
        s = c.get("suit") or "大阿卡纳"
        suit_count[s] = suit_count.get(s, 0) + 1
    dominant = max(suit_count, key=suit_count.get) if suit_count else ""
    dominant_cn = SUIT_CN.get(dominant, "大阿卡纳") if dominant else ""
    rev_count = sum(1 for c in cards if c["reversed"])

    return {
        "system": "tarot",
        "system_cn": "塔罗占卜",
        "question": question,
        "date": f"{y:04d}-{m:02d}-{d:02d}",
        "牌阵": sp["name"],
        "牌阵key": spread,
        "抽牌种子": seed_text,
        "牌位": positions,
        "元素统计": {SUIT_CN.get(k, "大阿卡纳"): v for k, v in suit_count.items()},
        "主导元素": dominant_cn,
        "逆位数": rev_count,
        "摘要": "；".join(f"{p['位置']}·{p['牌']}{p['正逆位']}" for p in positions),
    }


# ---------------------------------------------------------------- 6. 星象星座

ZODIAC = [
    {"name": "白羊座", "en": "Aries", "element": "火", "ruler": "火星",
     "date": "3/21–4/19", "keywords": ["冲动", "开拓", "直率"],
     "advice": "宜速战速决，忌硬碰硬。"},
    {"name": "金牛座", "en": "Taurus", "element": "土", "ruler": "金星",
     "date": "4/20–5/20", "keywords": ["稳", "实", "恋旧"],
     "advice": "宜守成蓄力，忌频繁改弦。"},
    {"name": "双子座", "en": "Gemini", "element": "风", "ruler": "水星",
     "date": "5/21–6/21", "keywords": ["灵", "变", "多话"],
     "advice": "宜多线并行，忌虎头蛇尾。"},
    {"name": "巨蟹座", "en": "Cancer", "element": "水", "ruler": "月亮",
     "date": "6/22–7/22", "keywords": ["柔", "念旧", "护家"],
     "advice": "宜经营内圈，忌情绪决策。"},
    {"name": "狮子座", "en": "Leo", "element": "火", "ruler": "太阳",
     "date": "7/23–8/22", "keywords": ["张", "亮", "主导"],
     "advice": "宜主动出牌，忌过度张扬。"},
    {"name": "处女座", "en": "Virgo", "element": "土", "ruler": "水星",
     "date": "8/23–9/22", "keywords": ["细", "务", "挑"],
     "advice": "宜收尾纠错，忌苛责自己。"},
    {"name": "天秤座", "en": "Libra", "element": "风", "ruler": "金星",
     "date": "9/23–10/23", "keywords": ["衡", "和", "审"],
     "advice": "宜协商定案，忌反复权衡。"},
    {"name": "天蝎座", "en": "Scorpio", "element": "水", "ruler": "冥王星",
     "date": "10/24–11/22", "keywords": ["深", "破", "执"],
     "advice": "宜深挖一层，忌半途收手。"},
    {"name": "射手座", "en": "Sagittarius", "element": "火", "ruler": "木星",
     "date": "11/23–12/21", "keywords": ["阔", "冲", "远方"],
     "advice": "宜放开格局，忌言过其实。"},
    {"name": "摩羯座", "en": "Capricorn", "element": "土", "ruler": "土星",
     "date": "12/22–1/19", "keywords": ["实", "韧", "算"],
     "advice": "宜长期主义，忌急功近利。"},
    {"name": "水瓶座", "en": "Aquarius", "element": "风", "ruler": "天王星",
     "date": "1/20–2/18", "keywords": ["独", "新", "叛"],
     "advice": "宜守独特判断，忌强求共识。"},
    {"name": "双鱼座", "en": "Pisces", "element": "水", "ruler": "海王星",
     "date": "2/19–3/20", "keywords": ["感", "融", "散"],
     "advice": "宜安顿内心，忌边界模糊。"},
]

# 宫位（十二宫）
HOUSES = [
    {"num": 1, "name": "第一宫·自我", "domain": "个性、外表、身体"},
    {"num": 2, "name": "第二宫·财帛", "domain": "收入、积蓄、价值观"},
    {"num": 3, "name": "第三宫·沟通", "domain": "表达、学习、短途"},
    {"num": 4, "name": "第四宫·家庭", "domain": "家宅、母亲、根基"},
    {"num": 5, "name": "第五宫·子女", "domain": "创造、恋爱、娱乐"},
    {"num": 6, "name": "第六宫·工作", "domain": "日常、职责、健康"},
    {"num": 7, "name": "第七宫·婚姻", "domain": "伴侣、合作、契约"},
    {"num": 8, "name": "第八宫·共享", "domain": "深层资源、转化、隐秘"},
    {"num": 9, "name": "第九宫·远行", "domain": "高等教育、信念、远方"},
    {"num": 10, "name": "第十宫·事业", "domain": "事业、社会成就、名声"},
    {"num": 11, "name": "第十一宫·社群", "domain": "朋友、团体、愿望"},
    {"num": 12, "name": "第十二宫·隐秘", "domain": "潜意识、隐退、疗愈"},
]

# 五星（占星常用）
PLANETS = [
    {"name": "太阳", "en": "Sun", "keywords": ["核心、自我、生命力"]},
    {"name": "月亮", "en": "Moon", "keywords": ["情绪、感受、记忆"]},
    {"name": "水星", "en": "Mercury", "keywords": ["思维、沟通、变通"]},
    {"name": "金星", "en": "Venus", "keywords": ["关系、审美、价值"]},
    {"name": "火星", "en": "Mars", "keywords": ["行动、欲望、战斗力"]},
]


def astro_divination(question: str = "", date_str: str = "",
                     birth_date: str = "") -> dict[str, Any]:
    """星象星座：星座、宫位、日月五星。"""
    y, m, d = _parse_date(date_str)
    bd = birth_date or f"{y:04d}-{m:02d}-{d:02d}"
    by, bm, bdd = _parse_date(bd)

    sign = _zodiac_of(bm, bdd)
    rising = _zodiac_of((bm + 2) % 12 or 12, 1)   # 简化：按月推移一宫
    mc = _zodiac_of((bm + 9) % 12 or 12, 1)        # 简化：第十宫

    # 五星落座（确定性：以日期数字取模落在哪个星座）
    planets = []
    for i, p in enumerate(PLANETS):
        idx = (by + bm + bdd + i * 3) % 12
        psign = ZODIAC[idx]
        planets.append({
            "行星": p["name"], "英文": p["en"], "落座": psign["name"],
            "元素": psign["element"], "守护星": psign["ruler"],
            "关键词": p["keywords"],
            "解读": f"{p['name']}落{psign['name']}，{p['keywords'][0]}能量走"
                    f"{psign['element']}性路线，宜发挥{psign['keywords'][1]}。",
        })

    # 十二宫
    houses = []
    for i, h in enumerate(HOUSES):
        hsign = ZODIAC[(ZODIAC.index(sign) + i) % 12]
        houses.append({
            "宫": h["name"], "序号": h["num"], "宫主星": hsign["name"],
            "领域": h["domain"],
        })

    aspects = _aspects_of(date_str)

    return {
        "system": "astro",
        "system_cn": "星象星座",
        "question": question,
        "date": f"{y:04d}-{m:02d}-{d:02d}",
        "出生日": bd,
        "太阳星座": sign,
        "上升星座": rising,
        "天顶星座": mc,
        "五行强弱": _zodiac_element_balance(sign),
        "宫位": houses,
        "日月五星": planets,
        "相位": aspects,
        "摘要": f"太阳{sign['name']}（{sign['element']}象），"
                f"{sign['advice']}"
                f"本月主题落在{_theme_of(date_str)}。",
    }


def _zodiac_of(m: int, d: int) -> dict[str, Any]:
    """按公历日期取星座。"""
    md = m * 100 + d
    edges = [(321, 419, 0), (420, 520, 1), (521, 621, 2), (622, 722, 3),
             (723, 822, 4), (823, 922, 5), (923, 1023, 6), (1024, 1122, 7),
             (1123, 1221, 8), (1222, 1231, 9), (101, 119, 9), (120, 218, 10),
             (219, 320, 11)]
    for lo, hi, idx in edges:
        if lo <= md <= hi:
            return ZODIAC[idx]
    return ZODIAC[0]


def _zodiac_element_balance(sign: dict[str, Any]) -> dict[str, Any]:
    counts = {"火": 0, "土": 0, "风": 0, "水": 0}
    counts[sign["element"]] = 3
    counts["土" if sign["element"] == "火" else "火"] = 1
    return counts


def _aspects_of(date_str: str) -> list[dict[str, str]]:
    """相位（日月五星两两角度，确定性）。"""
    out = []
    names = [p["name"] for p in PLANETS]
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            h = hashlib.md5(f"{date_str}|{names[i]}|{names[j]}".encode()).hexdigest()
            deg = int(h[:2], 16) % 12 * 30 + int(h[2:4], 16) % 30
            if deg >= 300 or deg <= 60:
                kind = "合相"
            elif 60 < deg <= 150:
                kind = "拱相"
            elif 150 < deg <= 210:
                kind = "对分相"
            else:
                kind = "刑相"
            out.append({"关系": f"{names[i]}–{names[j]}", "角度": f"{deg}°", "相位": kind})
    return out[:10]


def _theme_of(date_str: str) -> str:
    y, m, d = _parse_date(date_str)
    topics = ["整理想法", "处理关系", "推进工作", "照看身体",
              "整理财务", "学习新事", "启动计划", "收尾复盘"]
    return topics[(y + m + d) % len(topics)]


# ---------------------------------------------------------------- 统一入口

SYSTEMS = {
    "bagua":  {"cn": "八卦占卜", "desc": "先天/后天卦、装卦、动爻、变卦、五行生克"},
    "yijing": {"cn": "易经占",   "desc": "六十四卦卦辞、爻辞、卦宫序"},
    "liuren": {"cn": "大六壬/小六壬", "desc": "起课、三宫、四课三传、天地盘"},
    "meihua": {"cn": "梅花易数", "desc": "时间/数字起卦、体用生克"},
    "tarot":  {"cn": "塔罗占卜", "desc": "牌阵、抽牌、牌意解读"},
    "astro":  {"cn": "星象星座", "desc": "星座、宫位、日月五星、相位"},
}


def _parse_date(date_str: str) -> tuple[int, int, int]:
    if not date_str:
        today = datetime.date.today()
        return today.year, today.month, today.day
    parts = str(date_str).split("-")
    try:
        return int(parts[0]), int(parts[1]), int(parts[2])
    except (IndexError, ValueError):
        today = datetime.date.today()
        return today.year, today.month, today.day
