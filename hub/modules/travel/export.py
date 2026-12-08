"""出行游玩 · 一键导出（HTML / Markdown）。

★ 用户原话（2026-12-04）：「最后就是输出的方案没有一键导出」。

★ 设计要点：
  1. **HTML 必须是自包含单文件** —— 图片用 **base64 内嵌**，
     拷到别的机器双击就能看（否则外链图全挂）。
  2. **Markdown** 给愿意看源码 / 贴进笔记的人。
  3. 导出内容要全：行程、每天的安排、地点、地址、电话、地图链接、配图。

★ 纯扁平 + 素白（和页面一致），不搞渐变/光晕。
"""
from __future__ import annotations

import base64
import html as _html
import io
from typing import Any

from hub.modules.travel import photos


def _esc(s: Any) -> str:
    return _html.escape(str(s if s is not None else ""))


def _money(v: Any) -> str:
    return str(v or "").strip()


# ================================================================
# HTML 导出
# ================================================================
_CSS = """
:root{--ink:#16202A;--ink2:#3D4A56;--ink3:#55636F;--line:#E2E7EC;--bg:#FFFFFF;--soft:#F6F7F9;--acc:#1E8C82;--acc-ink:#0F5F58}
*{box-sizing:border-box}
body{margin:0;padding:28px 20px 60px;background:#fff;color:var(--ink);
 font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;
 -webkit-font-smoothing:antialiased;line-height:1.65}
.wrap{max-width:1100px;margin:0 auto}
h1{font-size:26px;margin:0 0 6px}
h2{font-size:17px;margin:34px 0 12px;padding-bottom:8px;border-bottom:1px solid var(--line)}
h3{font-size:15px;margin:0 0 4px}
.kicker{color:var(--ink3);font-size:13px;margin-bottom:14px}
.lead{color:var(--ink2);margin:0 0 16px}
.facts{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0 4px}
.fact{border:1px solid var(--line);border-radius:8px;padding:6px 12px;font-size:13px;color:var(--ink2);background:var(--soft)}
.fact b{color:var(--ink)}
.day{border:1px solid var(--line);border-radius:10px;margin:14px 0;overflow:hidden}
.dayhead{display:flex;align-items:center;gap:14px;padding:12px 16px;background:var(--soft);border-bottom:1px solid var(--line)}
.dayd{font-size:26px;font-weight:600;line-height:1}
.daym{color:var(--ink3);font-size:12px}
.theme{font-weight:600;flex:1}
.dayc{font-size:13px;color:var(--ink2)}
.stops{display:flex;flex-direction:column}
.stop{display:flex;gap:16px;padding:16px;border-bottom:1px solid var(--line)}
.stop:last-child{border-bottom:none}
.stopimg{width:190px;min-width:190px;height:126px;object-fit:cover;border-radius:8px;background:var(--soft);border:1px solid var(--line)}
.nophoto{width:190px;min-width:190px;height:126px;border-radius:8px;border:1px dashed var(--line);
 background:var(--soft);color:var(--ink3);font-size:12px;display:flex;align-items:center;justify-content:center;text-align:center;padding:8px}
.stopbody{flex:1;min-width:0}
.stoph{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-bottom:6px}
.time{font-size:13px;color:var(--ink2);font-variant-numeric:tabular-nums;min-width:88px}
.place{font-size:15px;font-weight:600}
.tag{border:1px solid var(--line);border-radius:6px;padding:1px 8px;font-size:12px;color:var(--ink2);background:var(--soft)}
.addr{color:var(--ink2);font-size:13px;margin:3px 0}
.why{margin:6px 0 0;color:var(--ink2);font-size:13px}
.tip{margin:6px 0 0;font-size:13px;color:var(--ink2);border-left:3px solid var(--line);padding-left:10px}
.acts{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
.act{display:inline-flex;align-items:center;gap:5px;border:1px solid var(--line);border-radius:7px;
 padding:4px 10px;font-size:12px;color:var(--acc-ink);text-decoration:none;background:#fff}
.act:hover{border-color:var(--acc)}
.act.tel{color:var(--ink2)}
.card{border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin:10px 0}
.card p{margin:4px 0;color:var(--ink2);font-size:13px}
ul{margin:6px 0;padding-left:20px;color:var(--ink2)}
li{margin:3px 0;font-size:13px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:12px}
.pcard{border:1px solid var(--line);border-radius:10px;overflow:hidden;background:#fff}
.pcard img{width:100%;height:132px;object-fit:cover;display:block;background:var(--soft)}
.pbody{padding:10px 12px}
.pname{font-weight:600;font-size:14px}
.paddr{color:var(--ink3);font-size:12px;margin-top:2px}
.foot{margin-top:38px;padding-top:14px;border-top:1px solid var(--line);color:var(--ink3);font-size:12px}
@media print{body{padding:0}.acts a{color:var(--ink)}}
"""


def _place_photo_b64(photo: Any) -> str:
    """从一个 photo 描述里拿 base64（可能是 dict / 字符串 key / 完整 URL）。"""
    if not photo:
        return ""
    key = ""
    if isinstance(photo, dict):
        key = str(photo.get("key") or "")
        if photo.get("b64"):
            return str(photo["b64"])
        if photo.get("url", "").startswith("data:"):
            return str(photo["url"])
    elif isinstance(photo, str):
        key = photo
    if key:
        return photos.photo_b64(key)
    return ""


def _actions_for(it: dict[str, Any], actions: dict[str, Any]) -> dict[str, str]:
    """优先用后端算好的链接，没有就用地点信息现算。"""
    if actions:
        tels = actions.get("tels")
        if not tels and actions.get("tel"):
            tels = [actions["tel"]]
        return {
            "amap": str(actions.get("amap") or ""),
            "baidu": str(actions.get("baidu") or ""),
            "tel": str(actions.get("tel") or ""),
            "tels": [str(t) for t in (tels or []) if t],
        }
    from hub.modules.travel import geo_link
    return geo_link.place_actions(
        str(it.get("place") or it.get("name") or ""),
        str(it.get("address") or ""),
        str(it.get("phone") or it.get("tel") or ""),
        it.get("lat"), it.get("lng"),
    )


def build_html(report: dict[str, Any]) -> str:
    """生成自包含 HTML（图片 base64 内嵌）。"""
    r = report or {}
    out: list[str] = []
    A = out.append

    A('<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">')
    A('<meta name="viewport" content="width=device-width,initial-scale=1">')
    A(f'<title>{_esc(r.get("title") or "旅行报告")}</title>')
    A(f'<style>{_CSS}</style></head><body><div class="wrap">')

    city = str(r.get("city") or "")
    area = str(r.get("area") or "")
    A(f'<div class="kicker">{_esc(city)}{_esc(" · " + area) if area else ""} · 旅行报告</div>')
    A(f'<h1>{_esc(r.get("title") or "旅行报告")}</h1>')
    if r.get("headline"):
        A(f'<p class="lead">{_esc(r["headline"])}</p>')

    facts = [f'{len(r.get("days") or [])} 天',
             f'{len(r.get("activities") or [])} 种玩法']
    if (r.get("budget") or {}).get("total"):
        facts.append(str(r["budget"]["total"]))
    facts.append(f'{_count_stops(r)} 个地点')
    A('<div class="facts">'
      + "".join(f'<span class="fact">{_esc(x)}</span>' for x in facts)
      + '</div>')

    # ---- 每天 ----
    for dy in (r.get("days") or []):
        A('<section class="day">')
        A('<div class="dayhead">')
        A(f'<div><div class="dayd">{_esc(str(dy.get("date") or "")[-2:])}</div>'
          f'<div class="daym">{_esc(str(dy.get("date") or "")[:7])} '
          f'{_esc(dy.get("weekday") or "")}</div></div>')
        A(f'<div class="theme">{_esc(dy.get("theme") or "")}</div>')
        if dy.get("weather"):
            A(f'<div class="dayc">{_esc(dy["weather"])}</div>')
        A('</div><div class="stops">')
        for it in (dy.get("timeline") or []):
            A(_stop_html(it))
        A('</div></section>')

    # ---- 酒店 ----
    hotels = r.get("hotels") or []
    if hotels:
        A('<h2>住哪儿</h2><div class="grid">')
        for h in hotels:
            b64 = _place_photo_b64(h.get("photo"))
            A('<div class="pcard">')
            if b64:
                A(f'<img src="{b64}" alt="{_esc(h.get("name") or "")}">')
            A('<div class="pbody">')
            A(f'<div class="pname">{_esc(h.get("name") or "")}</div>')
            if h.get("address"):
                A(f'<div class="paddr">{_esc(h["address"])}</div>')
            if h.get("price"):
                A(f'<div class="paddr">{_esc(h["price"])}</div>')
            acts = _actions_for(h, h.get("actions") or {})
            A(_acts_html(acts))
            A('</div></div>')
        A('</div>')

    # ---- 预算 / 打包 / 提醒 ----
    budget = r.get("budget") or {}
    if budget.get("breakdown"):
        A('<h2>预算</h2><div class="card">')
        if budget.get("total"):
            A(f'<h3>{_esc(budget["total"])}</h3>')
        A('<ul>' + "".join(f'<li>{_esc(x)}</li>'
                           for x in budget["breakdown"]) + '</ul></div>')
    if r.get("packing"):
        A('<h2>要带的东西</h2><div class="card"><ul>'
          + "".join(f'<li>{_esc(x)}</li>' for x in r["packing"]) + '</ul></div>')
    if r.get("tips"):
        A('<h2>提醒</h2><div class="card"><ul>'
          + "".join(f'<li>{_esc(x)}</li>' for x in r["tips"]) + '</ul></div>')
    if r.get("alternatives"):
        A('<h2>换个走法</h2>')
        for a in r["alternatives"]:
            A('<div class="card"><h3>' + _esc(a.get("name") or "")
              + '</h3><p>' + _esc(a.get("why") or "") + '</p></div>')

    # ---- 真实地点清单（带配图）----
    places = r.get("places") or []
    if places:
        A(f'<h2>这次检索到的真实地点（{len(places)}）</h2><div class="grid">')
        for p in places:
            b64 = _place_photo_b64(p.get("photo"))
            A('<div class="pcard">')
            if b64:
                A(f'<img src="{b64}" alt="{_esc(p.get("name") or "")}">')
            A('<div class="pbody">')
            A(f'<div class="pname">{_esc(p.get("name") or "")}</div>')
            sub = " · ".join(x for x in [
                str(p.get("category") or ""),
                _money(p.get("avg_cost")),
                str(p.get("rating") or "")] if x)
            if sub:
                A(f'<div class="paddr">{_esc(sub)}</div>')
            if p.get("address"):
                A(f'<div class="paddr">{_esc(p["address"])}</div>')
            acts = _actions_for(p, p.get("actions") or {})
            A(_acts_html(acts))
            A('</div></div>')
        A('</div>')

    A('<div class="foot">由「出行游玩」模块导出于 '
      f'{_esc(str(r.get("exported_at") or ""))}'
      ' · 配图来自公开图片搜索，地址电话请在出发前再核对一次。</div>')
    A('</div></body></html>')
    return "".join(out)


def _count_stops(r: dict[str, Any]) -> int:
    n = 0
    for dy in (r.get("days") or []):
        n += len(dy.get("timeline") or [])
    return n


def _stop_html(it: dict[str, Any]) -> str:
    o: list[str] = ['<div class="stop">']
    b64 = _place_photo_b64(it.get("photo"))
    if b64:
        o.append(f'<img class="stopimg" src="{b64}" alt="{_esc(it.get("place") or "")}">')
    else:
        o.append('<div class="nophoto">暂无配图</div>')
    o.append('<div class="stopbody">')
    o.append('<div class="stoph">')
    t = str(it.get("time") or "")
    if it.get("end_time"):
        t += "-" + str(it.get("end_time"))
    o.append(f'<span class="time">{_esc(t)}</span>')
    o.append(f'<span class="place">{_esc(it.get("place") or it.get("title") or "")}</span>')
    for key, cls in (("category", "tag"), ("cost", "tag"), ("stay", "tag")):
        if it.get(key):
            o.append(f'<span class="{cls}">{_esc(it[key])}</span>')
    o.append('</div>')
    if it.get("address"):
        o.append(f'<div class="addr">{_esc(it["address"])}</div>')
    if it.get("drive"):
        o.append(f'<div class="addr">车程 {_esc(it["drive"])}</div>')
    if it.get("why"):
        o.append(f'<p class="why">{_esc(it["why"])}</p>')
    if it.get("tip"):
        o.append(f'<p class="tip"><b>现场提示：</b>{_esc(it["tip"])}</p>')
    acts = _actions_for(it, it.get("actions") or {})
    o.append(_acts_html(acts))
    o.append('</div></div>')
    return "".join(o)


def _svg(path: str, size: int = 12) -> str:
    """内联 SVG 图标（★ 不用 emoji —— 与页面统一走扁平单色图标）。"""
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" '
            f'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" '
            f'stroke-linejoin="round" aria-hidden="true">{path}</svg>')


_SVG_PIN = ('<path d="M12 21s7-5.6 7-11a7 7 0 1 0-14 0c0 5.4 7 11 7 11Z"/>'
            '<circle cx="12" cy="10" r="2.5"/>')
_SVG_PHONE = ('<path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1 1 .4 1.9.7 2.8a2 2 0 0 1-.5 2.1L8.1 9.9a16 16 0 0 0 6 6l1.3-1.2a2 2 0 0 1 2.1-.5c.9.3 1.8.6 2.8.7a2 2 0 0 1 1.7 2Z"/>')


def _acts_html(acts: dict[str, str]) -> str:
    """地图 / 拨号按钮（**带文字**，不是只有图标）。"""
    o = ['<div class="acts">']
    if acts.get("amap"):
        o.append(f'<a class="act" href="{_esc(acts["amap"])}" target="_blank" '
                 f'rel="noopener">{_svg(_SVG_PIN)} 高德地图</a>')
    if acts.get("baidu"):
        o.append(f'<a class="act" href="{_esc(acts["baidu"])}" target="_blank" '
                 f'rel="noopener">{_svg(_SVG_PIN)} 百度地图</a>')
    tels = acts.get("tels") or ([acts["tel"]] if acts.get("tel") else [])
    for t in tels:
        o.append(f'<a class="act tel" href="{_esc(t)}">{_svg(_SVG_PHONE)} 拨号 '
                 f'{_esc(str(t).replace("tel:", ""))}</a>')
    o.append('</div>')
    return "".join(o)


# ================================================================
# Markdown 导出
# ================================================================
def build_markdown(report: dict[str, Any]) -> str:
    r = report or {}
    o: list[str] = []
    A = o.append
    A(f'# {r.get("title") or "旅行报告"}')
    A("")
    kicker = " · ".join(x for x in [str(r.get("city") or ""),
                                    str(r.get("area") or "")] if x)
    if kicker:
        A(f'*{kicker} · 旅行报告*')
        A("")
    if r.get("headline"):
        A(str(r["headline"]))
        A("")
    A(f'- 天数：{len(r.get("days") or [])}')
    A(f'- 地点：{_count_stops(r)} 个')
    if (r.get("budget") or {}).get("total"):
        A(f'- 预算：{r["budget"]["total"]}')
    A("")
    for dy in (r.get("days") or []):
        A(f'## {dy.get("date") or ""} {dy.get("weekday") or ""}'
          f' · {dy.get("theme") or ""}')
        A("")
        for it in (dy.get("timeline") or []):
            t = str(it.get("time") or "")
            if it.get("end_time"):
                t += "-" + str(it.get("end_time"))
            A(f'### {t} {it.get("place") or it.get("title") or ""}')
            A("")
            meta = " · ".join(x for x in [
                str(it.get("category") or ""),
                str(it.get("cost") or ""),
                str(it.get("stay") or "")] if x)
            if meta:
                A(f'- {meta}')
            if it.get("address"):
                A(f'- 地址：{it["address"]}')
            if it.get("phone"):
                A(f'- 电话：{it["phone"]}')
            acts = _actions_for(it, it.get("actions") or {})
            if acts.get("amap"):
                A(f'- [高德地图]({acts["amap"]})')
            if acts.get("baidu"):
                A(f'- [百度地图]({acts["baidu"]})')
            tels = acts.get("tels") or ([acts["tel"]] if acts.get("tel") else [])
            for t in tels:
                A(f'- [拨号 {str(t).replace("tel:", "")}]({t})')
            if it.get("why"):
                A(f'- {it["why"]}')
            if it.get("tip"):
                A(f'- 现场提示：{it["tip"]}')
            A("")
    if r.get("hotels"):
        A("## 住哪儿")
        A("")
        for h in r["hotels"]:
            A(f'- **{h.get("name") or ""}**'
              + (f' · {h["address"]}' if h.get("address") else ""))
            acts = _actions_for(h, h.get("actions") or {})
            if acts.get("amap"):
                A(f'  - [高德地图]({acts["amap"]})')
            if acts.get("tel"):
                A(f'  - [拨号]({acts["tel"]})')
        A("")
    if (r.get("budget") or {}).get("breakdown"):
        A("## 预算")
        A("")
        for x in r["budget"]["breakdown"]:
            A(f'- {x}')
        A("")
    if r.get("packing"):
        A("## 要带的东西")
        A("")
        for x in r["packing"]:
            A(f'- {x}')
        A("")
    if r.get("tips"):
        A("## 提醒")
        A("")
        for x in r["tips"]:
            A(f'- {x}')
        A("")
    A("---")
    A("")
    A(f'*由「出行游玩」模块导出 · {r.get("exported_at") or ""}*')
    return "\n".join(o)
