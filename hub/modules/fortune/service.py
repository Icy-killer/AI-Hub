"""玄学命理 · 业务服务层。

把「推算内核（engine / divinations）」与「数据层（store）」接起来，
并负责调用工作台统一的 AI（`hub.ai`）生成解读文案。

**模型只走工作台**，模块自己不读任何密钥。
"""
from __future__ import annotations

import asyncio
import datetime
import json
from typing import Any

from hub import ai as hub_ai

from . import divinations as D
from . import engine as E
from . import paths as fp
from . import store

# ---------------------------------------------------------------- 周期


def compute_reading(profile: dict[str, Any], cycle: str, date_str: str,
                    with_tarot: bool = True,
                    with_ai: bool = False,
                    cached_interpretation: str = "") -> dict[str, Any]:
    """算某个周期的运势。

    周期越长的口径：
      - day     ：取当天
      - week    ：取该周 7 天平均
      - month   ：取该月（节气月）代表日均值
      - quarter ：取该季度内 12 个代表日的均值（★新增）
      - year    ：取该年 12 个代表日的均值

    `with_ai=True` 才调模型生成解读；否则复用 `cached_interpretation`
    （上层从库里读来的旧解读），这样**算分很快**，模型只在需要时出文案。
    """
    if cycle not in E.CYCLES:
        raise ValueError(f"未知周期：{cycle}")
    bounds = E.cycle_bounds(cycle, date_str)
    sample_days = E.cycle_anchor_days(cycle, date_str)

    pillars = _pillars_of(profile)
    day_gan = (pillars.get("day") or "")[:1]
    if not day_gan:
        raise ValueError("命主八字未填写，无法推演")

    wx = E.pillar_wuxing(pillars)
    calibration = _calibration_of(profile)

    deck = E.load_deck(str(fp.tarot_deck_path()))
    cn_map = E.load_tarot_cn(str(fp.tarot_cn_path()))

    def _zh(card: dict[str, Any]) -> dict[str, Any]:
        """补上中文牌名与中文关键词（牌库自带中文对照）。"""
        info = cn_map.get(card.get("name")) or {}
        if isinstance(info, str):
            info = {"cn_name": info}
        out = dict(card)
        out["cn_name"] = info.get("cn_name") or card.get("name")
        out["cn_keywords"] = info.get("kw") or card.get("keywords")
        out["cn_action"] = info.get("act") or card.get("action", "")
        out["cn_meaning"] = info.get("cn_meaning") or card.get("meaning", "")
        return out

    daily = []
    for ds in sample_days:
        L = E.lunar_of(ds)
        cal = E.calendar_of(ds)
        cast = E.liuren_cast(ds, cache_dir=str(fp.CAST_CACHE_DIR))
        ss_day = E.shishen_of(day_gan, cal["干支日"][0])
        ss_month = E.shishen_of(day_gan, cal["干支月"][0])
        ss_year = E.shishen_of(day_gan, cal["干支年"][0])
        ss_hide = [E.shishen_of(day_gan, h) for h in E.ZHI_HIDE.get(cal["干支日"][1], [])]
        n = {"day": 2, "week": 3, "month": 5, "quarter": 6, "year": 10}.get(cycle, 2)
        tarot = [_zh(c) for c in E.draw_tarot(deck, f"{ds}|{cycle}", n)] if with_tarot else []
        scores, detail = E.score_dims(
            pillars, wx, ss_day, ss_month, ss_year,
            cast, tarot, cal, ss_hide, cycle=cycle, calibration=calibration,
        )
        daily.append({
            "date": ds, "calendar": cal, "cast": cast, "tarot": tarot,
            "scores": scores, "detail": detail,
            "total": E.weighted_total(scores),
            "ss": {"day": ss_day, "month": ss_month, "year": ss_year, "hide": ss_hide},
        })

    # 汇总
    dims = {}
    for d in E.DIMS:
        dims[d] = round(sum(x["scores"][d] for x in daily) / len(daily), 1)
    total = round(sum(dims[d] * E.WEIGHT[d] for d in E.DIMS), 1)
    strongest = max(dims, key=dims.get)
    weakest = min(dims, key=dims.get)

    # 分数明细取样本首日（口径最完整）
    first = daily[0]
    cal = first["calendar"]
    cast = first["cast"]

    # 大运 / 流年
    dayun = _dayun_of(profile, pillars)
    cur_year = int(date_str.split("-")[0])
    liunian = next((x for x in _liunian_list(profile, pillars)
                    if x["year"] == cur_year), {})

    bazi_flow = {
        "本命四柱": pillars,
        "日主": day_gan,
        "大运": dayun,
        "当前大运": _current_dayun(dayun, cur_year),
        "流年": liunian,
        "流月": cal.get("干支月"),
        "流日": cal.get("干支日"),
        "流年十神": first["ss"]["year"],
        "流月十神": first["ss"]["month"],
        "流日十神": first["ss"]["day"],
    }

    reading = {
        "profile_id": profile.get("id"),
        "cycle": cycle,
        "anchor_date": date_str,
        "period_start": bounds["start"],
        "period_end": bounds["end"],
        "period_label": bounds["label"],
        "total_score": total,
        "strongest": strongest,
        "weakest": weakest,
        "dimensions": dims,
        "score_detail": first["detail"],
        "calendar": cal,
        "bazi_flow": bazi_flow,
        "cast": cast,
        "tarot": first["tarot"],
        "source": "compute",
        "sample_days": sample_days,
        "daily": daily,
    }
    reading["interpretation"] = (
        build_reading_interpretation(reading) if with_ai
        else (cached_interpretation or _reading_facts(reading)))
    return reading


def build_reading_interpretation(reading: dict[str, Any]) -> str:
    """周期运势的解读文案。

    先用**确定性规则**生成事实骨架（数字必须准确），
    再交给工作台 AI 润色成通顺的中文。
    AI 失败时直接返回骨架，不阻塞出数。
    """
    facts = _reading_facts(reading)
    prompt = (
        "你是命理顾问，为下面这份运势推演写一段中文解读。\n"
        "要求：\n"
        "1. 只用给定事实，不要编造数字、日期、干支；\n"
        "2. 说清「哪一维最强、哪一维最弱、该做什么、该避什么」；\n"
        "3. 200–350 字，分 2–3 段，口语化但有依据；\n"
        "4. 不要用 markdown 标题、不要列表符号。\n\n"
        f"事实：\n{facts}\n"
    )
    text = _ai_text(prompt)
    return text or facts


def _reading_facts(reading: dict[str, Any]) -> str:
    dims = reading.get("dimensions", {})
    lines = [
        f"周期：{reading.get('period_label')}（{reading.get('cycle')}）",
        f"综合分：{reading.get('total_score')}（{E.band_of(reading.get('total_score') or 0)}档）",
        f"最强：{reading.get('strongest')}；最弱：{reading.get('weakest')}",
        "六维：" + "、".join(f"{k} {dims.get(k)}" for k in E.DIMS),
    ]
    cal = reading.get("calendar", {})
    if cal:
        lines.append(f"历法：{cal.get('干支年')}年 {cal.get('干支月')}月 {cal.get('干支日')}日，"
                     f"{cal.get('农历')}，{cal.get('节气')}，{cal.get('建除')}日，"
                     f"冲{cal.get('chong')}煞{cal.get('sha')}")
        if cal.get("yi"):
            lines.append(f"宜：{'、'.join(cal['yi'][:4])}")
        if cal.get("ji"):
            lines.append(f"忌：{'、'.join(cal['ji'][:4])}")
    bf = reading.get("bazi_flow", {})
    if bf:
        lines.append(f"本命：{' '.join((bf.get('本命四柱') or {}).values())}，日主{bf.get('日主')}")
        cd = bf.get("当前大运")
        if cd:
            lines.append(f"大运：{cd.get('ganzhi')}（{cd.get('start')}-{cd.get('end')}）")
        ln = bf.get("流年")
        if ln:
            lines.append(f"流年：{ln.get('year')} {ln.get('ganzhi')}（{ln.get('shishen')}）")
    cast = reading.get("cast", {})
    if cast:
        sc = cast.get("san_chuan", {}) or {}
        tr = []
        for k in ("初傳", "中傳", "末傳"):
            v = sc.get(k)
            if v:
                parts = list(v) + ["", "", "", ""]
                tr.append(f"{k}{parts[0]}·{parts[2]}")
        lines.append(f"大六壬：{'、'.join(cast.get('geju', []) or []) or '课体不显'}；"
                     f"三传 {' → '.join(tr)}")
    tarot = reading.get("tarot") or []
    if tarot:
        lines.append("塔罗：" + "、".join(
            f"{c.get('cn_name') or c.get('name')}{'逆' if c.get('reversed') else '正'}"
            for c in tarot[:4]))
    return "\n".join(lines)


# ---------------------------------------------------------------- 八字档案


def pillars_of(profile: dict[str, Any]) -> dict[str, str]:
    return _pillars_of(profile)


def _pillars_of(profile: dict[str, Any]) -> dict[str, str]:
    p = {
        "year": profile.get("bazi_year") or "",
        "month": profile.get("bazi_month") or "",
        "day": profile.get("bazi_day") or "",
        "hour": profile.get("bazi_hour") or "",
    }
    return {k: v for k, v in p.items() if v}


def _calibration_of(profile: dict[str, Any]) -> dict[str, Any]:
    raw = profile.get("calibration")
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {}
    return {}


def _dayun_of(profile: dict[str, Any], pillars: dict[str, str]) -> dict[str, Any]:
    """大运：优先用档案里已存的，否则按八字重算。

    ★ 重算时必须用**真太阳时**的出生时刻 + 出生地经度，
      否则起运岁数会差好几年（大运整段错位）。
    """
    bz = store.get_bazi(profile.get("id") or 0) if profile.get("id") else None
    if bz and bz.get("dayun"):
        dy = bz["dayun"]
        if isinstance(dy, dict) and dy.get("list"):
            return dy
    gender = 1 if (profile.get("gender") or "男") == "男" else 0
    dy = E.compute_dayun(pillars, gender, profile.get("birth_date") or "",
                         **_birth_time_args(profile))
    # 补十神
    dm = (pillars.get("day") or "")[:1]
    if dm:
        for item in dy.get("list", []):
            item["shishen"] = E.shishen_of(dm, item["ganzhi"][0])
    return dy


def _birth_time_args(profile: dict[str, Any]) -> dict[str, Any]:
    """大运重算用的出生时刻参数（真太阳时校正后）。"""
    from . import birthinfo as B
    bd = profile.get("birth_date") or ""
    bt = profile.get("birth_time") or ""
    if not bd:
        return {}
    ts = B.true_solar_time(bd, bt or "12:00",
                           B.longitude_of(profile.get("birth_place") or ""))
    dt = ts.get("_dt")
    if not dt:
        return {}
    return {
        "birth_hour": dt.hour,
        "birth_minute": dt.minute,
        "longitude": ts.get("经度"),
    }


def _liunian_list(profile: dict[str, Any], pillars: dict[str, str]) -> list[dict[str, Any]]:
    dm = (pillars.get("day") or "")[:1]
    if not dm:
        return []
    bz = store.get_bazi(profile.get("id") or 0) if profile.get("id") else None
    if bz and bz.get("liunian"):
        li = bz["liunian"]
        if isinstance(li, list) and li:
            return li
    return E.compute_liunian(dm)


def _current_dayun(dayun: dict[str, Any], year: int) -> dict[str, Any] | None:
    for item in (dayun or {}).get("list", []):
        s, e = item.get("start"), item.get("end")
        if s and e and s <= year <= e:
            return item
    return None


def build_bazi(profile: dict[str, Any],
               dayun_override: dict[str, Any] | None = None) -> dict[str, Any]:
    """算完整八字盘：四柱 / 五行旺衰 / 大运 / 流年。

    `dayun_override`：已有权威大运时直接采用（如从原档案导入的）。
    """
    pillars = _pillars_of(profile)
    if not pillars.get("day"):
        raise ValueError("命主八字未填写")

    wx = E.pillar_wuxing(pillars)
    dm = pillars["day"][0]
    de = E.GAN_WX.get(dm, "")
    strength = E.wuxing_strength(wx, de, pillars)
    dayun = dayun_override or _dayun_of(profile, pillars)
    liunian = _liunian_list(profile, pillars)
    shishen = {
        "年干": E.shishen_of(dm, pillars["year"][0]) if pillars.get("year") else "",
        "月干": E.shishen_of(dm, pillars["month"][0]) if pillars.get("month") else "",
        "日干": "日主",
        "时干": E.shishen_of(dm, pillars["hour"][0]) if pillars.get("hour") else "",
        "日支藏干": [E.shishen_of(dm, h) for h in E.ZHI_HIDE.get(pillars["day"][1], [])],
    }
    rank = sorted(wx, key=lambda k: -wx[k])
    return {
        "profile_id": profile.get("id"),
        "pillars": pillars,
        "day_master": dm,
        "day_element": de,
        "strength": strength["strength"],
        "season": strength["twelve_stage"],
        "wuxing": wx,
        "wuxing_rank": rank,
        "wuxing_detail": strength["detail"],
        "dayun": dayun,
        "dayun_start_year": dayun.get("start_year"),
        "dayun_start_month": dayun.get("start_month"),
        "liunian": liunian,
        "shishen": shishen,
        "note": f"{strength['strength']}·{dm}{de}日主，"
                f"喜{''.join(strength['xi'])}、忌{''.join(strength['ji'])}",
    }


def sync_bazi(profile: dict[str, Any],
              dayun_override: dict[str, Any] | None = None) -> dict[str, Any]:
    """算完八字并写回库（fortune_profiles + fortune_bazi）。"""
    data = build_bazi(profile, dayun_override=dayun_override)
    prof_id = profile.get("id")
    if prof_id:
        store.upsert_bazi(prof_id, data)
        store.update_profile(prof_id, {
            "day_master": data["day_master"],
            "day_element": data["day_element"],
            "strength": data["strength"],
            "season": data["season"],
            "xi": ",".join(_xi_list(data)),
            "ji": ",".join(_ji_list(data)),
        })
    return data


def recompute_from_birth(profile: dict[str, Any],
                         birth_date: str, birth_time: str = "",
                         birth_place: str = "",
                         use_true_solar: bool = True) -> dict[str, Any]:
    """按填写的生辰**重算**四柱 / 五行 / 旺衰 / 喜忌 / 大运 / 流年。

    返回 {"四柱", "五行", "旺衰", "喜用", "忌神", "大运", "流年",
          "真太阳时", "农历", "时辰", "对照": {...}}
    """
    from . import birthinfo as B

    info = B.pillars_from_birth(birth_date, birth_time or "12:00",
                                birth_place, true_solar=use_true_solar)
    if not info:
        raise ValueError("出生日期无法解析，请检查格式")
    pillars = info["四柱"]
    if not pillars.get("day"):
        raise ValueError("推不出日柱")

    gender = 1 if (profile.get("gender") or "男") == "男" else 0
    ts = info.get("真太阳时", {})
    dt = None
    try:
        from . import birthinfo as B2
        dt = B2.true_solar_time(birth_date, birth_time or "12:00",
                                B2.longitude_of(birth_place)).get("_dt")
    except Exception:      # noqa: BLE001
        dt = None

    dy_args = {}
    if dt:
        dy_args = {"birth_hour": dt.hour, "birth_minute": dt.minute}
    dayun = E.compute_dayun(pillars, gender, birth_date, **dy_args)
    dm = pillars["day"][0]
    for item in dayun.get("list", []):
        item["shishen"] = E.shishen_of(dm, item["ganzhi"][0])

    wx = E.pillar_wuxing(pillars)
    de = E.GAN_WX.get(dm, "")
    strength = E.wuxing_strength(wx, de, pillars)
    liunian = E.compute_liunian(dm)

    # 与原档案大运对照
    orig = store.get_bazi(profile.get("id") or 0) if profile.get("id") else None
    compare = B.compare_dayun((orig or {}).get("dayun"), dayun)

    xi = _xi_list({"wuxing": wx, "day_element": de,
                   "strength": strength["strength"]})
    ji = _ji_list({"wuxing": wx, "day_element": de,
                   "strength": strength["strength"]})
    return {
        "四柱": pillars,
        "五行": wx,
        "旺衰": strength["strength"],
        "旺衰明细": strength["detail"],
        "月令": strength["twelve_stage"],
        "喜用": xi,
        "忌神": ji,
        "大运": dayun,
        "流年": liunian,
        "真太阳时": ts,
        "农历": info.get("农历", ""),
        "时辰": info.get("时辰", ""),
        "节气": info.get("节气", ""),
        "对照": compare,
    }


def start_reading_interpretation(reading: dict[str, Any],
                                  profile: dict[str, Any]) -> dict[str, Any]:
    """启动周期运势的异步解读（后台跑，前端轮询取）。"""
    from . import interpret as I
    payload = {
        "cycle": reading.get("cycle"),
        "anchor_date": reading.get("anchor_date"),
        "dimensions": reading.get("dimensions"),
        "total_score": reading.get("total_score"),
        "strongest": reading.get("strongest"),
        "weakest": reading.get("weakest"),
        "calendar": reading.get("calendar"),
        "bazi_flow": reading.get("bazi_flow"),
        "cast": reading.get("cast"),
        "tarot": reading.get("tarot"),
    }
    key = I.cache_key("reading", payload, (profile or {}).get("id"))
    state = I.start_job(key, "reading",
                        I.build_reading_job(reading, profile or {}),
                        profile, meta=payload)
    return {"key": key, **state}


def start_divination_interpretation(system: str, result: dict[str, Any],
                                    profile: dict[str, Any] | None = None
                                    ) -> dict[str, Any]:
    """启动占卜的异步解读。"""
    from . import interpret as I
    payload = {"system": system, "result": result}
    key = I.cache_key("divination", payload, (profile or {}).get("id"))
    state = I.start_job(key, "divination",
                        I.build_divination_job(system, result, profile),
                        profile, meta={"system": system})
    return {"key": key, **state}


def _xi_list(data: dict[str, Any]) -> list[str]:
    wx = data.get("wuxing", {})
    dm = data.get("day_element", "")
    if not dm:
        return []
    strength = data.get("strength", "")
    if strength == "身弱":
        return [dm, E._inverse_sheng(dm)]
    if strength == "身强":
        return [E.SHENG.get(dm, ""), E.KE.get(dm, "")]
    return sorted(wx, key=lambda k: -wx.get(k, 0))[:2]


def _ji_list(data: dict[str, Any]) -> list[str]:
    dm = data.get("day_element", "")
    if not dm:
        return []
    strength = data.get("strength", "")
    if strength == "身弱":
        return [E.KE.get(dm, ""), E._inverse_ke(dm)]
    if strength == "身强":
        return [dm, E._inverse_sheng(dm)]
    wx = data.get("wuxing", {})
    return sorted(wx, key=lambda k: wx.get(k, 0))[:2]


# ---------------------------------------------------------------- 占卜


def run_divination(profile: dict[str, Any], system: str, question: str = "",
                   date_str: str = "", options: dict[str, Any] | None = None,
                   with_ai: bool = True) -> dict[str, Any]:
    """跑一次占卜。算法确定性，解读走工作台 AI。"""
    options = options or {}
    date_str = date_str or datetime.date.today().isoformat()
    y, m, d = D._parse_date(date_str)
    ds = f"{y:04d}-{m:02d}-{d:02d}"

    if system == "bagua":
        result = D.bagua_divination(question, ds, options.get("numbers"))
    elif system == "yijing":
        result = D.yijing_divination(question, ds, options.get("numbers"))
    elif system == "liuren":
        result = D.liuren_divination(
            question, ds, cache_dir=str(fp.CAST_CACHE_DIR))
    elif system == "meihua":
        result = D.meihua_divination(question, ds, options.get("numbers"),
                                     options.get("method") or "time")
    elif system == "tarot":
        result = D.tarot_divination(
            question, ds, options.get("spread") or "three",
            options.get("seed") or "",
            deck=E.load_deck(str(fp.tarot_deck_path())),
            cn_map=E.load_tarot_cn(str(fp.tarot_cn_path())))
    elif system == "astro":
        result = D.astro_divination(question, ds, options.get("birth_date") or "")
    else:
        raise ValueError(f"未知占卜体系：{system}")

    interpretation = ""
    if with_ai:
        interpretation = build_divination_interpretation(system, result, profile)
    result["interpretation"] = interpretation
    result["question"] = question
    return result


def build_divination_interpretation(system: str, result: dict[str, Any],
                                    profile: dict[str, Any] | None = None) -> str:
    """占卜解读文案：事实骨架 + AI 润色。"""
    facts = _divination_facts(system, result)
    if profile:
        pillars = _pillars_of(profile)
        if pillars.get("day"):
            facts += f"\n命主八字：{' '.join(pillars.values())}，日主{pillars['day'][0]}"
    prompt = (
        f"你是{facts and ''}玄学占卜顾问。下面是一次「{D.SYSTEMS.get(system, {}).get('cn', system)}」"
        "的推算结果，请写一段中文解读。\n"
        "要求：\n"
        "1. 只依据给定事实，不要编造卦名、牌名、干支、数字；\n"
        "2. 说清「象上指向什么、该做什么、该避什么」；\n"
        "3. 180–300 字，口语化、具体；\n"
        "4. 不要 markdown 标题、不要列表。\n\n"
        f"事实：\n{facts}\n"
    )
    text = _ai_text(prompt)
    return text or facts


def _divination_facts(system: str, r: dict[str, Any]) -> str:
    if system == "bagua":
        b = r.get("本卦", {})
        c = r.get("变卦", {})
        return "\n".join([
            f"起卦：{r.get('method')}，数字 {r.get('numbers')}",
            f"本卦：{b.get('name')}（上{b.get('上卦象')}下{b.get('下卦象')}），"
            f"上卦{b.get('上卦五行')}、下卦{b.get('下卦五行')}",
            f"动爻：{r.get('moving_yao_name')}",
            f"变卦：{c.get('name')}",
            f"互卦：{r.get('互卦')}",
            f"五行生克（本卦）：{r.get('五行生克', {}).get('本卦')}",
            f"五行生克（变卦）：{r.get('五行生克', {}).get('变卦')}",
            f"卦宫：{r.get('卦宫')}",
            f"卦辞：{b.get('卦辞')}；象辞：{b.get('象辞')}",
        ])
    if system == "yijing":
        return "\n".join([
            f"起卦数字：{r.get('numbers')}",
            f"本卦：{r.get('本卦')}",
            f"卦辞：{r.get('卦辞')}",
            f"象辞：{r.get('象辞')}",
            f"动爻：{r.get('动爻')}",
            f"变卦：{r.get('变卦')}（{r.get('变卦卦辞')}）",
            f"卦宫：{r.get('卦宫')}；卦序：{r.get('卦序')}",
        ])
    if system == "liuren":
        tr = "；".join(
            f"{t.get('位')} {t.get('地支')}·{t.get('天将')}·{t.get('六亲')}"
            for t in r.get("三传", []))
        return "\n".join([
            f"起课：{r.get('日期') or r.get('date')} {r.get('节气')}，"
            f"农历{r.get('农历月')}，{r.get('日干支')}日 {r.get('时干支')}时",
            f"课体：{'、'.join(r.get('格局', []) or []) or '不显'}；日马：{r.get('日马')}",
            f"三传：{tr}",
            f"小六壬简断：{r.get('小六壬简断')}",
        ])
    if system == "meihua":
        ti = r.get("体用生克", {})
        return "\n".join([
            f"起卦：{r.get('起卦')}",
            f"本卦：{r.get('本卦')}；互卦：{r.get('互卦')}；变卦：{r.get('变卦')}",
            f"动爻：{r.get('动爻')}",
            f"体卦：{r.get('体卦', {}).get('卦')}（{r.get('体卦', {}).get('五行')}）；"
            f"用卦：{r.get('用卦', {}).get('卦')}（{r.get('用卦', {}).get('五行')}）",
            f"体用生克：{ti.get('关系')} —— {ti.get('结论')}（{ti.get('释义')}）",
            f"卦辞：{r.get('卦辞')}",
        ])
    if system == "tarot":
        lines = [f"牌阵：{r.get('牌阵')}"]
        for p in r.get("牌位", []):
            lines.append(f"{p.get('位置')}：{p.get('牌')}（{p.get('正逆位')}）"
                         f" 关键词 {'、'.join(p.get('关键词', []))}；{p.get('提示')}")
        lines.append(f"主导花色：{r.get('主导元素')}；逆位 {r.get('逆位数')} 张")
        return "\n".join(lines)
    if system == "astro":
        lines = [
            f"太阳星座：{r.get('太阳星座', {}).get('name')}（{r.get('太阳星座', {}).get('element')}象）",
            f"上升：{r.get('上升星座', {}).get('name')}；天顶：{r.get('天顶星座', {}).get('name')}",
        ]
        for p in r.get("日月五星", []):
            lines.append(f"{p.get('行星')}落{p.get('落座')}：{p.get('解读')}")
        lines.append("宫位要点：" + "；".join(
            f"{h.get('宫')}{h.get('宫主星')}" for h in r.get("宫位", [])[:4]))
        return "\n".join(lines)
    return json.dumps(r, ensure_ascii=False)[:1200]


# ---------------------------------------------------------------- AI 桥接


def _ai_text(prompt: str) -> str:
    """调工作台统一的 AI。失败返回空串（不阻塞出数）。"""
    try:
        res = asyncio.run(_chat(prompt))
        return (res or "").strip()
    except Exception:      # noqa: BLE001
        return ""


async def _chat(prompt: str) -> str:
    result = await hub_ai.ai.chat(
        [
            {"role": "system", "content": "你是懂干支、五行、卦象的中文命理顾问，回答务实、具体、不编造。"},
            {"role": "user", "content": prompt},
        ],
        temperature=0.75,
    )
    return result.text


async def interpret_async(prompt: str) -> str:
    """给 HTTP 线程用的异步解读入口（内部自己跑事件循环）。"""
    try:
        res = await hub_ai.ai.chat(
            [
                {"role": "system", "content": "你是懂干支、五行、卦象的中文命理顾问，回答务实、具体、不编造。"},
                {"role": "user", "content": prompt},
            ],
            temperature=0.75,
        )
        return (res.text or "").strip()
    except Exception:      # noqa: BLE001
        return ""


# ---------------------------------------------------------------- 图表数据（确定性）

def monthly_dims(profile: dict[str, Any], year: int,
                 day: int = 15) -> list[dict[str, Any]]:
    """12 个月 × 6 维（每月取 15 日为代表日）——给月度热力图用。

    纯确定性算分，**不调模型、不落库**。
    """
    out: list[dict[str, Any]] = []
    for m in range(1, 13):
        ds = f"{int(year):04d}-{m:02d}-{day:02d}"
        try:
            r = compute_reading(profile, "day", ds, with_ai=False)
            out.append({
                "month": m, "date": ds,
                "dims": r.get("dimensions") or {},
                "total": r.get("total_score"),
            })
        except Exception:       # noqa: BLE001
            out.append({"month": m, "date": ds, "dims": {}, "total": None})
    return out


def trend_series(profile: dict[str, Any], start_date: str,
                 days: int = 30) -> list[dict[str, Any]]:
    """从 `start_date` 起连续 `days` 天的综合分走势——给曲线图用。"""
    out: list[dict[str, Any]] = []
    try:
        d0 = datetime.date.fromisoformat(start_date)
    except Exception:       # noqa: BLE001
        d0 = datetime.date.today()
    for i in range(days):
        ds = (d0 + datetime.timedelta(days=i)).isoformat()
        try:
            r = compute_reading(profile, "day", ds, with_ai=False)
            out.append({"date": ds, "total": r.get("total_score")})
        except Exception:       # noqa: BLE001
            out.append({"date": ds, "total": None})
    return out


def delete_profile_data(profile_id: int) -> None:
    """删命主档案（连带八字行）。解读缓存按 key 保留，不影响别的命主。"""
    store.delete_profile(int(profile_id))
