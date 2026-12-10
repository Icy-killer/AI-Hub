# -*- coding: utf-8 -*-
# 盘面推演层（2026-12-09）
# 借鉴 HeiGeAi/HeiGe-SuanMing 的 12 步推演骨架：
#   "脚本算准 + 方法论逐层展开 + 每个结论标注依据"
# 解决用户反馈的 "日周月季年报波澜不惊 / 结论太固化"

from __future__ import annotations

from typing import Any

STAGE_TEXT = {
    "长": "初生之气，如芽未展",
    "沐浴": "稚嫩不定，易受外扰",
    "冠带": "初具规模，可担事",
    "临官": "临事有位，力气正盛",
    "帝旺": "极盛之时，盛极将转",
    "衰": "盛势已过，力道渐退",
    "病": "力有不逮，需外助",
    "死": "气机将尽，转入下一轮",
    "墓": "收藏入库，静待时机",
    "绝": "气尽将绝，绝处逢生",
    "胎": "初萌待养，根基未固",
    "养": "涵养待发，条件渐备",
}

WX_DOMAIN = {
    "木": "事业生长、规划与伸展",
    "火": "表达、热度与名声",
    "土": "根基、承载与稳定",
    "金": "决断、规则与收益",
    "水": "流动、思考与迁移",
}

SS_REL = {
    "生我": "外部给你支撑，这一层比较顺",
    "我生": "你在往外输出，累但有产出",
    "克我": "外部有压制，需要留意边界",
    "我克": "事在你手里，主动权较强",
    "同我": "同辈助力，但资源也分散",
}

DASH = "—"


def _rel_of(day_element: str, other_element: str) -> str:
    SHENG = {"木": "火", "火": "土", "土": "金", "金": "水", "水": "木"}
    KE = {"木": "土", "土": "水", "水": "火", "火": "金", "金": "木"}
    if not day_element or not other_element:
        return "同我"
    if day_element == other_element:
        return "同我"
    if SHENG.get(day_element) == other_element:
        return "我生"
    if SHENG.get(other_element) == day_element:
        return "生我"
    if KE.get(day_element) == other_element:
        return "我克"
    if KE.get(other_element) == day_element:
        return "克我"
    return "同我"


def _wx_of_ganzhi(gz: str) -> tuple:
    GAN_WX = {"甲": "木", "乙": "木", "丙": "火", "丁": "火", "戊": "土",
              "己": "土", "庚": "金", "辛": "金", "壬": "水", "癸": "水"}
    ZHI_WX = {"子": "水", "丑": "土", "寅": "木", "卯": "木", "辰": "土", "巳": "火",
              "午": "火", "未": "土", "申": "金", "酉": "金", "戌": "土", "亥": "水"}
    if not gz or len(gz) < 2:
        return ("", "")
    return (GAN_WX.get(gz[0], ""), ZHI_WX.get(gz[1], ""))



def _as_dict(v):
    """★ ★ ★ db 里有些字段是 JSON 字符串（★ ★ ★ 如 pillars）★★ ★ ★
    ★ ★ ★ 统一转成 dict，★ ★ ★ 拿不到就返回空 dict ★ ★ ★
    """
    if isinstance(v, dict):
        return v
    if isinstance(v, str) and v.strip():
        try:
            import json as _json
            r = _json.loads(v)
            return r if isinstance(r, dict) else {}
        except Exception:
            return {}
    return {}

def build_paipan_layers(reading: dict, cycle: str = "", date_str: str = "",
                        bazi: dict = None) -> list:
    """构造盘面推演层（每层带 basis 依据）"""
    bf = reading.get("bazi_flow") or {}
    # ★ ★ ★ bazi 由调用方直接传（★ ★ ★ store.get_bazi 的结果，★★ ★ ★ ★ ★ 最准）★★ ★ ★ ★ ★
    if bazi:
        bf = dict(bf)
        bf["bazi"] = bazi
    # ★ ★ ★ bazi_flow 里的四柱键是「本命四柱」（★ ★ ★ 不是 bazi）★★ ★ ★
    bz = bf.get("bazi") or {}
    pillars = _as_dict(bz.get("pillars")) or _as_dict(bf.get("本命四柱"))
    shishen = (_as_dict(bf.get("十神") or bf.get("shishen"))
              or _as_dict(bz.get("shishen")))
    cur_dy = bf.get("当前大运") or {}
    ln = bf.get("流年") or {}
    # bazi_flow 可能没有大运流年（reading 为空时），用 bazi 的 dayun/liunian 自己找
    if not cur_dy or not ln:
        try:
            import datetime as _dt
            import json as _j
            _now = int(date_str[:4]) if date_str else _dt.date.today().year
            _dy = _as_dict(bz.get("dayun"))
            _ln = bz.get("liunian") or []
            if isinstance(_ln, str):
                try:
                    _ln = _j.loads(_ln)
                except Exception:
                    _ln = []
            for _d in (_dy.get("list") or []):
                if int(_d.get("start") or 0) <= _now <= int(_d.get("end") or 0):
                    cur_dy = {"ganzhi": _d.get("ganzhi"), "shishen": _d.get("shishen")}
                    break
            for _y in (_ln or []):
                if int(_y.get("year") or 0) == _now:
                    ln = {"ganzhi": _y.get("ganzhi"), "shishen": _y.get("shishen")}
                    break
        except Exception:
            pass

    # ★ ★ ★ 旺衰与喜忌自己算（★ ★ ★ db 里没存，★ ★ ★ 引擎能算）★★ ★ ★
    day_master = pillars.get("day", "")[:1]
    day_element = ""
    strength = ""
    stage = ""
    detail = {}
    xi = []
    ji = []
    note = bz.get("note") or ""
    if not xi and note:
        import re as _re
        _m = _re.search("[\\u559c]([\\u4e00-\\u9fa5]{2})", note)
        if _m:
            xi = list(_m.group(1))
        _m2 = _re.search("[\\u5fcc]([\\u4e00-\\u9fa5]{2})", note)
        if _m2:
            ji = list(_m2.group(1))
    rank = []
    try:
        from hub.modules.fortune import engine as _E
        wx = _as_dict(bz.get("wuxing"))
        if not wx:
            wx = _as_dict(bf.get("五行") or bf.get("wuxing"))
        if not wx:
            wx = _as_dict(bf.get("五行分布"))
        if wx and day_master:
            day_element = bz.get("day_element") or ""
            if not day_element:
                # ★ ★ ★ 用引擎自己的五行映射 ★ ★ ★
                for _g, _e in (("甲", "木"), ("乙", "木"), ("丙", "火"), ("丁", "火"),
                              ("戊", "土"), ("己", "土"), ("庚", "金"), ("辛", "金"),
                              ("壬", "水"), ("癸", "水")):
                    if _g == day_master:
                        day_element = _e
                        break
            st = _E.wuxing_strength(wx, day_element, pillars)
            strength = bz.get("strength") or st.get("strength", "")
            stage = bz.get("season") or st.get("twelve_stage", "")
            detail = st.get("detail", {}) or {}
            if not xi:
                xi = st.get("xi", [])
            if not ji:
                ji = st.get("ji", [])
            rank = sorted(wx, key=lambda k: -wx[k])
    except Exception as _ee:
        print("[paipan] 引擎计算失败:", _ee)
        pass

    layers = []

    # 一、盘面基础
    pz_txt = "　".join(f"{k}:{v}" for k, v in pillars.items() if v)
    if pz_txt:
        stage_note = STAGE_TEXT.get(stage, "")
        wx_txt = ("，五行以" + "、".join(rank[:2]) + "最重") if len(rank) >= 2 else ""
        body = (f"四柱 {pz_txt}。日主 {day_master}{day_element}，判为{strength}，"
                f"月令处「{stage or DASH}」")
        if stage_note:
            body += f"（{stage_note}）"
        body += wx_txt + "。"
        layers.append({
            "title": "一、盘面基础",
            "body": body,
            "basis": f"四柱 {pz_txt}；日主 {day_master}；旺衰 {strength}；十二长生 {stage or DASH}",
        })

    # 二、旺衰（真实数值，不同盘不同数）
    # 引擎算出的 detail 要保留（db 里没这字段，覆盖就成空了）
    detail = bz.get("strength_detail") or bz.get("detail") or detail
    if detail:
        same = float(detail.get("帮身") or 0)
        opp = float(detail.get("耗身") or 0)
        tot = same + opp
        ratio = (same / tot) if tot else 0.5
        parts = []
        for k in ("同类(比劫)", "印", "食伤", "财", "官杀"):
            v = float(detail.get(k) or 0)
            if v > 0:
                parts.append(f"{k}{v:.0%}")
        body = f"帮身 {same:.0%}、耗身 {opp:.0%}，同侧比值 {ratio:.0%}，据此定{strength}。"
        if parts:
            body += "其中 " + "、".join(parts) + " 构成这个比例。"
        layers.append({
            "title": "二、旺衰判定",
            "body": body,
            "basis": "五行力量明细：比劫·印 帮身，食伤·财·官杀 耗身",
        })

    # 三、用神喜忌
    # 不要覆盖引擎算出的 xi/ji（db 里没这字段，覆盖就成空了）
    xi = bz.get("xi") or xi
    ji = bz.get("ji") or ji
    if xi or ji:
        xi_txt = "、".join(f"{e}（{WX_DOMAIN.get(e, DASH)}）" for e in xi)
        ji_txt = "、".join(f"{e}（{WX_DOMAIN.get(e, DASH)}）" for e in ji)
        why = ("身弱要帮，忌再耗" if strength == "身弱" else
               "身强要泄，忌再助" if strength == "身强" else
               "中和取强扶弱")
        xi0 = xi[0] if xi else ""
        ji0 = ji[0] if ji else ""
        body = (f"喜用 {xi_txt or DASH}；忌 {ji_txt or DASH}。{why}。"
                f"落到日常，把力气往「{WX_DOMAIN.get(xi0, DASH)}」这类方向使，"
                f"少在「{WX_DOMAIN.get(ji0, DASH)}」这类方向较劲。")
        layers.append({
            "title": "三、用神喜忌",
            "body": body,
            "basis": f"旺衰 {strength} 推出喜用 {xi_txt}、忌 {ji_txt}" + (f"；{note}" if note else ""),
        })

    # 四、大运流年（最有区分度）
    dy_gz = cur_dy.get("ganzhi") or ""
    dy_ss = cur_dy.get("shishen") or ""
    ln_gz = ln.get("ganzhi") or ""
    ln_ss = ln.get("shishen") or ""
    if dy_gz or ln_gz:
        bits = []
        bases = []
        if dy_gz:
            dw, _bw = _wx_of_ganzhi(dy_gz)
            rel = _rel_of(day_element, dw) if dw else ""
            tone = SS_REL.get(rel, "")
            bits.append(f"大运 {dy_gz}" + (f"（{dy_ss}）" if dy_ss else "")
                        + (f"，属{dw}，{rel}日主，{tone}" if dw else ""))
            bases.append(f"大运 {dy_gz} {dy_ss}")
        if ln_gz:
            lw, _lbw = _wx_of_ganzhi(ln_gz)
            rel = _rel_of(day_element, lw) if lw else ""
            tone = SS_REL.get(rel, "")
            bits.append(f"流年 {ln_gz}" + (f"（{ln_ss}）" if ln_ss else "")
                        + (f"，属{lw}，{rel}日主，{tone}" if lw else ""))
            bases.append(f"流年 {ln_gz} {ln_ss}")
        layers.append({
            "title": "四、大运流年",
            "body": ("；".join(bits) + "。大运是十年底色，流年是这一年的落点，"
                     "看事要把两层叠起来。"),
            "basis": "；".join(bases),
        })

    # 五、十神结构
    if shishen:
        bits = []
        for k, v in shishen.items():
            if isinstance(v, list):
                v = "、".join(str(x) for x in v)
            bits.append(f"{k}{v}")
        hid = shishen.get("日支藏干") or []
        if hid:
            bits.append("日支藏 " + "、".join(str(x) for x in hid) + "（最贴近日常的一层）")
        layers.append({
            "title": "五、十神结构",
            "body": "、".join(bits) + "。",
            "basis": "四柱十神（以日主为基准）",
        })

    return layers


def render_paipan_layers(reading: dict, cycle: str = "", date_str: str = "",
                         bazi: dict = None) -> str:
    """把推演层渲染成 HTML 区块"""
    from html import escape as esc
    layers = build_paipan_layers(reading, cycle, date_str, bazi)
    if not layers:
        return ""
    rows = []
    for l in layers:
        rows.append('<div class="v2-txt-item">')
        rows.append(f'<div class="v2-txt-k">{esc(l["title"])}</div>')
        rows.append(f'<div class="v2-txt-v">{esc(l["body"])}</div>')
        rows.append(f'<div class="v2-txt-basis">{esc(l["basis"])}</div>')
        rows.append("</div>")
    return ('<section class="v2-sec">'
            '  <div class="v2-sec-h"><h2>盘面推演</h2>'
            '    <span class="v2-sec-note">逐层展开，每条都标依据</span></div>'
            '  <div class="v2-txt-list">' + "".join(rows) + "</div>"
            "</section>")
