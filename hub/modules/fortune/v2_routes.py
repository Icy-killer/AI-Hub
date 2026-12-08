"""★ 玄学命理 V2.0：★ 路由处理器（★ 2026-12-07）。

★★ 8 个标签（★ ★ 用户指定的顺序）
----------------------------------
★ 日报 → 周报 → 月报 → 季报 → 年报 → 问事 → 测运 → 录八字

★★ 两个入口
------------
★ 1. ★ ``/v2`` 与 ``/v2/<key>`` → ★ **整页**（★ ★ 左侧标签 + 右侧内容）
★ 2. ★ ``/v2/api/pane?key=<key>`` → ★ **HTML 片段**（★ ★ 供 AJAX 局部渲染）
"""
from __future__ import annotations

import datetime
from typing import Any

from . import divinations as D
from . import engine as E
from . import periods as P
from . import render as R
from . import render_period as RP
from . import render_v2 as V2
from . import service as SVC
from . import store


def _cast_results(cast_id: str) -> list[dict[str, Any]]:
    """★ ★ 从库里读回那一卦（★ ★ 结构沿用 V1.0，★ ★ 不重新实现）。"""
    if not cast_id or not cast_id.isdigit():
        return []
    rec = store.get_divination(int(cast_id))
    if not rec:
        return []
    res = dict(rec.get("result") or {})
    res.setdefault("system", rec.get("system"))
    res.setdefault("system_cn", rec.get("system"))
    res.setdefault("question", rec.get("question") or "")
    if rec.get("interpretation"):
        res["interpretation"] = rec["interpretation"]
    return [res]


def _pane_html(key: str, prof: dict[str, Any], reading: dict[str, Any],
               date_str: str, cycle: str,
               cast_id: str = "", system: str = "bagua",
               question: str = "", numbers: str = "",
               spread: str = "three", method: str = "time") -> str:
    """★ ★ 生成某个标签页的内容 HTML（★ ★ 片段，★ ★ 不含 <html>）。"""
    bz = store.get_bazi(prof.get("id")) if prof.get("id") else None

    if key in ("day", "week", "month", "quarter", "year"):
        # ★ ★ ★ 关键：★ ★ **key 就是周期**（★ ★ 不要用外层传进来的 cycle）★★
        #   ★ 否则 /v2/year 会拿 day 的数据渲染
        return V2.period_body(reading or {}, prof, key, date_str,
                              pid=str(prof.get("id") or ""), bazi=bz)

    if key == "bazi":
        return V2.bazi_body(prof, bz, date_str)

    if key == "divine":
        results = _cast_results(cast_id)
        return V2.divine_body(date_str, results=results, system=system,
                              question=question, numbers=numbers,
                              spread=spread, method=method)

    if key == "consult":
        # ★ ★ 2026-12-08：★ ★ 起卦并入问事（★ ★ system="none" 表示不占卜）★★ ★
        _cast = _cast_results(cast_id) if (cast_id and system and system != "none") else []
        return V2.consult_body(prof, reading, date_str, bazi=bz,
                               system=system or "none",
                               cast_results=_cast, question=question)

    return V2.period_body(reading or {}, prof, "day", date_str,
                          pid=str(prof.get("id") or ""), bazi=bz)


def handle_v2(path: str, q: dict[str, list[str]], prof: dict[str, Any],
              reading: dict[str, Any], date_str: str,
              cycle: str) -> tuple[str, int] | None:
    """★ V2.0 路由。★ ★ 返回 (html, status) 或 None（★ ★ 不是 V2 路径）。"""
    # ---- AJAX 片段 ----
    # ★ ★ 表单参数（★ ★ 测运页要靠它们回填与展示）
    cast_id = (q.get("cast") or [""])[0]
    system = (q.get("system") or ["bagua"])[0]
    question = (q.get("q") or [""])[0]
    numbers = (q.get("numbers") or [""])[0]
    spread = (q.get("spread") or ["three"])[0]
    method = (q.get("method") or ["time"])[0]

    if path == "/v2/api/pane":
        key = (q.get("key") or ["day"])[0]
        if key not in V2.TAB_KEYS:
            key = "day"
        html = _pane_html(key, prof, reading, date_str, cycle,
                          cast_id=cast_id, system=system, question=question,
                          numbers=numbers, spread=spread, method=method)
        return html, 200

    # ---- 整页 ----
    key = "day"
    if path.startswith("/v2/"):
        k = path[4:].strip("/")
        if k in V2.TAB_KEYS:
            key = k

    body = _pane_html(key, prof, reading, date_str, cycle,
                      cast_id=cast_id, system=system, question=question,
                      numbers=numbers, spread=spread, method=method)
    html = V2.shell(key, body,
                    profile_name=str(prof.get("name") or ""),
                    date_str=date_str)
    return html, 200
