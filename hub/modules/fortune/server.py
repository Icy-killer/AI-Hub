#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""玄学命理 · HTTP 服务。

打开就是 HTML（不是 JSON），一个页面里能：
  - 切换周期（日 / 周 / 月 / **季** / 年）
  - 选择占卜体系并发起占卜（八卦 / 易经 / 大六壬 / 梅花 / 塔罗 / 星象）
  - 编辑八字档案、查看大运流年

接口：
  GET  /                     → 首页（HTML，默认运势页）
  GET  /reading              → 运势页（HTML）
  GET  /divine               → 占卜页（HTML）
  GET  /bazi                 → 八字档案页（HTML）
  GET  /history              → 历史推演页（HTML）
  GET  /api/reading?cycle=&date=   → JSON
  GET  /api/profile                → JSON
  GET  /api/bazi                   → JSON
  GET  /api/divinations?system=    → JSON
  POST /api/profile                → 保存命主档案（并重推八字）
  POST /api/divination             → 起一卦（并落库）
  GET  /health                     → JSON

用法：python3 server.py [--port 8913]
"""
from __future__ import annotations

import argparse
import asyncio
import datetime
import json
import os
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# 允许直接跑脚本：server.py → fortune/ → modules/ → hub/ → AI-Hub
ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hub import db                                   # noqa: E402
from hub import ai_service                          # noqa: E402
from hub.modules.fortune import ai_helper as CA     # noqa: E402
from hub.modules.fortune import divinations as D     # noqa: E402
from hub.modules.fortune import engine as E          # noqa: E402
from hub.modules.fortune import interpret as I       # noqa: E402
from hub.modules.fortune import paths as fp          # noqa: E402
from hub.modules.fortune import render as R           # noqa: E402
from hub.modules.fortune import render_period as RP    # noqa: E402
from hub.modules.fortune import periods as P           # noqa: E402
from hub.modules.fortune import service as svc       # noqa: E402
from hub.modules.fortune import store                # noqa: E402

CYCLES = [
    {"key": "day", "label": "日运"},
    {"key": "week", "label": "周运"},
    {"key": "month", "label": "月运"},
    {"key": "quarter", "label": "季运"},
    {"key": "year", "label": "年运"},
]

DEFAULT_PORT = 8913


# ---------------------------------------------------------------- 工具


def _today() -> str:
    return datetime.date.today().isoformat()


def _profile_or_default(profile_id: int | None = None) -> dict | None:
    """取档案：指定 id 就取指定的，否则取默认。"""
    if profile_id:
        p = store.get_profile(int(profile_id))
        if p:
            return p
    return store.default_profile()


def _as_bool(v, default: bool = False) -> bool:
    """宽松布尔：兼容 1/0、"1"/"0"、"true"/"false"/"on"/"" 。"""
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    t = str(v).strip().lower()
    if t in ("1", "true", "yes", "on", "y"):
        return True
    if t in ("0", "false", "no", "off", "n", ""):
        return False
    return default


def _parse_numbers(raw: str) -> list[int]:
    out = []
    for x in (raw or "").replace("，", ",").split(","):
        x = x.strip()
        if x.isdigit():
            out.append(int(x))
    return out


def _reading_payload(profile: dict, cycle: str, date_str: str,
                     with_ai: bool = False) -> dict:
    """算一个周期的运势并落库。

    默认**不调模型**（算分是确定性的、很快），复用库里已有的解读文案；
    解读文案走**异步**：先把结构化结果出来，解读在后台生成，
    前端轮询 `/api/interpretation?key=...` 取。
    """
    cached = store.get_reading(profile.get("id"), cycle, date_str) or {}
    r = svc.compute_reading(
        profile, cycle, date_str,
        with_ai=with_ai,
        cached_interpretation=cached.get("interpretation") or "",
    )
    # 异步启动解读（幂等：已有缓存就直接命中）
    try:
        job = svc.start_reading_interpretation(r, profile)
        r["interp_key"] = job.get("key", "")
        if job.get("status") == "done" and job.get("text"):
            r["interpretation"] = job["text"]
    except Exception:      # noqa: BLE001
        r["interp_key"] = ""

    # 图表需要的五行 / 流年
    r.setdefault("wuxing", {})
    if not r["wuxing"]:
        pillars = r.get("bazi_flow", {}).get("本命四柱", {}) or {}
        if pillars.get("day"):
            r["wuxing"] = E.pillar_wuxing(pillars)
    if not r.get("liunian"):
        dm = (r.get("bazi_flow", {}).get("本命四柱", {}) or {}).get("day", "")[:1]
        if dm:
            r["liunian"] = E.compute_liunian(dm)

    # ★ 图表数据：12 个月 × 6 维热力图 + 走势曲线（确定性算分，不调模型、不落库）
    try:
        r["monthly"] = svc.monthly_dims(profile, int(str(r["anchor_date"])[:4]))
    except Exception:       # noqa: BLE001
        r["monthly"] = []
    try:
        if cycle == "day":
            r["trend"] = svc.trend_series(profile, r["anchor_date"], 30)
        else:
            r["trend"] = [{"date": d.get("date"), "total": d.get("total")}
                          for d in (r.get("daily") or [])]
    except Exception:       # noqa: BLE001
        r["trend"] = r.get("daily") or []

    store.save_reading({
        "profile_id": profile.get("id"),
        "cycle": r["cycle"],
        "anchor_date": r["anchor_date"],
        "period_start": r["period_start"],
        "period_end": r["period_end"],
        "period_label": r["period_label"],
        "total_score": r["total_score"],
        "strongest": r["strongest"],
        "weakest": r["weakest"],
        "dimensions": r["dimensions"],
        "score_detail": r["score_detail"],
        "calendar": r["calendar"],
        "bazi_flow": r["bazi_flow"],
        "cast": r["cast"],
        "tarot": r["tarot"],
        "interpretation": r.get("interpretation", ""),
        "html": "",
        "source": "compute",
    })
    return r


# ---------------------------------------------------------------- 处理器


class Handler(BaseHTTPRequestHandler):
    server_version = "Xuanxue/2.0"

    def log_message(self, fmt, *a):     # 静音访问日志
        pass

    # ---- 输出 ----

    def _json(self, obj, code: int = 200):
        body = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _html(self, html: str, code: int = 200):
        body = html.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    # ---- 静态资源（v5 视觉层：css / 背景大图） ----
    _MIME = {
        ".css": "text/css; charset=utf-8",
        ".js": "application/javascript; charset=utf-8",
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".png": "image/png", ".webp": "image/webp",
        ".svg": "image/svg+xml", ".ico": "image/x-icon",
    }

    def _static(self, path: str) -> bool:
        """从模块 web/ 目录提供静态文件（/assets/*、/v5-core.css 等）。"""
        web_root = Path(__file__).resolve().parent / "web"
        if path in ("/v5-core.css", "/v5-tokens.css", "/v5-flat.css", "/v5-themes.css",
                        "/v5-theme.js", "/v5-particles.js",
                        "/v5-icons.js",
                        # ★ 2026-12-05 统一动效层（进度条纹 / 按下涟漪 / 状态脉冲）
                        "/v5-motion.css", "/v5-motion.js",
                        "/v5-motion-boot.js",
                        "/v5-ai.js",
                        "/v5-consult.js",
                        "/fortune-print.css",
                        "/fortune.css",
                        # ★ 2026-12-07：★ V2.0 样式（★ ★ 与 V1.0 并存）
                        "/fortune-v2.css"):
            rel = path.lstrip("/")
        elif path.startswith("/assets/"):
            rel = path.lstrip("/")
        else:
            return False
        full = os.path.normpath(str(web_root / rel))
        if not full.startswith(str(web_root) + os.sep):
            return False
        if not os.path.isfile(full):
            return False
        ctype = self._MIME.get(os.path.splitext(full)[1].lower(),
                               "application/octet-stream")
        with open(full, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        # ★ 2026-12-04 静态资源缓存策略（fortune-layout 改）：
        #   原来静态 CSS/JS **完全没有缓存头** → 浏览器走启发式缓存，
        #   用户「改了样式却看不到新版」就是这么来的（整页 HTML 是动态
        #   生成的，浏览器复用旧副本）。
        #   现在：
        #     · no-cache —— 允许缓存，但每次使用前**必须回源校验**
        #       （配合 ?v=N 版本号：URL 变了必然拿到新文件；
        #         URL 没变则回源比对 Last-Modified，内容变了就更新）
        #     · Last-Modified —— 给浏览器一个可校验的版本戳
        #   ★ 故意**不做 304 分支** —— 304 要省掉 Content-Length 且
        #     不能漏 end_headers，少写一处就是「响应体截断」的坑；
        #     这里的文件都很小（几十 KB），多传一次完全不值得冒险。
        self.send_header("Cache-Control", "no-cache, must-revalidate")
        try:
            self.send_header("Last-Modified",
                             self.date_time_string(os.path.getmtime(full)))
        except OSError:
            pass
        self.end_headers()
        self.wfile.write(body)
        return True

    def _redirect(self, to: str):
        self.send_response(302)
        self.send_header("Location", to)
        self.send_header("Content-Length", "0")
        self.end_headers()

    # ---- SSE（八字问诊流式诊断）----

    def _sse_start(self):
        """开一条 SSE 响应（text/event-stream）。

        ★ 本模块用的是 `http.server`（不是 FastAPI），所以 SSE 要手写。
          要点：
            · **不能**设 Content-Length（长度未知）
            · `X-Accel-Buffering: no` 防反向代理缓冲（否则前端看不到逐字效果）
            · 每条事件用 `data: {...}\n\n`，与 `ai_service.sse_line` 同协议
        """
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-transform")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()

    def _sse(self, payload: dict):
        """写一条 SSE 事件。"""
        try:
            self.wfile.write(
                ai_service.sse_line(payload).encode("utf-8"))
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            # 客户端提前断开（用户切页签 / 停止）—— 静默结束
            pass

    # ---- GET ----

    def do_GET(self):    # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        q = urllib.parse.parse_qs(parsed.query)
        try:
            if path == "/health":
                prof = _profile_or_default()
                return self._json({
                    "ok": True,
                    "app": "fortune",
                    "name": "玄学命理",
                    "date": _today(),
                    "cycles": [c["key"] for c in CYCLES],
                    "systems": list(D.SYSTEMS.keys()),
                    "has_profile": bool(prof),
                    "profile": (prof or {}).get("name"),
                    "db": str(db.paths.DB_FILE),
                })

            if path in ("/v5-core.css", "/v5-tokens.css", "/v5-flat.css",
                        "/v5-themes.css", "/v5-theme.js", "/v5-particles.js", "/v5-icons.js",
                        # ★ 2026-12-05 统一动效层
                        "/v5-motion.css", "/v5-motion.js",
                        "/v5-motion-boot.js",
                        "/v5-ai.js",
                        "/v5-consult.js",
                        "/fortune-print.css",
                        "/fortune.css",
                        "/fortune-v2.css") \
                    or path.startswith("/assets/"):
                # v5 视觉层静态资源
                if self._static(path):
                    return
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

            if path == "/favicon.ico":
                body = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'>"
                        "<circle cx='16' cy='16' r='15' fill='#2C2050'/>"
                        "<circle cx='16' cy='16' r='11' fill='none' stroke='#C9A6FF' "
                        "stroke-width='1.6'/>"
                        "<path d='M16 6v10l6 4' stroke='#C9A6FF' stroke-width='1.8' "
                        "fill='none' stroke-linecap='round'/></svg>").encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "image/svg+xml")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            # ★ ★ 2026-12-07：★ V2.0 路径（★ ★ 前缀式匹配，★ ★ 与 V1.0 并存）
            if path == "/v2" or path.startswith("/v2/") or path == "/v2/api/pane":
                # ★ ★ 测运：★ ★ 起卦与展示分离（★ ★ 与 V1.0 同语义）
                #   · go=1   → 起卦落库，★ ★ 302 到 ?cast=<id>（★ ★ 刷新不重复起卦）
                #   · cast=N → 读回那一卦显示
                if path == "/v2/divine" and q.get("go"):
                    cast_id = self._cast_and_store(q)
                    if cast_id:
                        clean = {k: v for k, v in q.items() if k not in ("go",)}
                        clean["cast"] = [str(cast_id)]
                        qs = urllib.parse.urlencode(clean, doseq=True)
                        self.send_response(302)
                        self.send_header("Location", "/v2/divine?" + qs)
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    # 起卦失败 → 去掉 go 回表单
                    q.pop("go", None)
                return self._html(self._render(path, q))

            if path in ("/", "/index.html", "/reading", "/divine", "/bazi",
                        "/history", "/consult", "/settings", "/events",
                        "/report"):
                # ★ 2026-12-04：起卦后重定向到**干净 URL**（去掉 go=1），
                #   否则刷新页面会再起一卦、同一次起卦落多条库记录。
                if path == "/divine" and q.get("go"):
                    cast_id = self._cast_and_store(q)
                    if cast_id:
                        clean = {k: v for k, v in q.items() if k not in ("go",)}
                        clean["cast"] = [str(cast_id)]
                        qs = urllib.parse.urlencode(clean, doseq=True)
                        self.send_response(302)
                        self.send_header("Location", "/divine?" + qs)
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    # 起卦失败 → 去掉 go 回表单，不留「刷新再起一次」的雷
                    q.pop("go", None)
                return self._html(self._render(path, q))

            if path == "/api/view":
                return self._html(self._render_view(q))
            if path == "/api/reading":
                return self._json(self._api_reading(q))
            if path == "/api/interpret":
                return self._json(self._api_interpret(q))
            if path == "/api/interpretation":
                return self._json(self._api_interpretation(q))
            if path == "/api/profile":
                pid = (q.get("pid") or [""])[0]
                prof = _profile_or_default(int(pid) if pid.isdigit() else None)
                return self._json({"ok": True, "profile": prof,
                                   "profiles": store.list_profiles()})
            if path == "/api/bazi":
                prof = _profile_or_default()
                if not prof:
                    return self._json({"ok": False, "error": "还没有命主档案"})
                bz = store.get_bazi(prof["id"])
                return self._json({"ok": True, "profile": prof, "bazi": bz})
            if path == "/api/divinations":
                system = (q.get("system") or [""])[0]
                return self._json({"ok": True,
                                   "items": store.list_divinations(system=system)})
            if path == "/api/casts":
                return self._json({"ok": True, "items": store.list_casts()})
            if path == "/api/history":
                cycle = (q.get("cycle") or [""])[0]
                return self._json({"ok": True,
                                   "items": store.list_readings(cycle=cycle)})
            if path == "/api/consult/history":
                pid = (q.get("pid") or [""])[0]
                prof = _profile_or_default(int(pid) if pid.isdigit() else None)
                pid2 = prof.get("id") if prof else None
                return self._json({
                    "ok": True,
                    "items": store.list_consults(profile_id=pid2, limit=40),
                })

            return self._json({"ok": False, "error": "没有这个接口"}, 404)
        except ValueError as e:
            return self._json({"ok": False, "error": str(e)}, 400)
        except Exception as e:       # noqa: BLE001
            import traceback
            traceback.print_exc()
            return self._json({"ok": False, "error": str(e)}, 500)

    # ---- POST ----

    def do_POST(self):   # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        ctype = (self.headers.get("Content-Type") or "").lower()
        payload: dict = {}
        if "application/x-www-form-urlencoded" in ctype:
            # ★ 2026-12-07：设置页用**原生表单**提交（★ 不用 JS fetch）。
            #   原生表单的好处：没有 JS 也能存、刷新不会重复提交、
            #   存完直接 302 回设置页看到「已保存」提示。
            payload = {k: v[0] for k, v in
                       urllib.parse.parse_qs(raw.decode("utf-8")).items()}
        else:
            try:
                payload = json.loads(raw.decode("utf-8") or "{}")
            except json.JSONDecodeError:
                return self._json({"ok": False, "error": "请求体不是合法 JSON"}, 400)

        try:
            if parsed.path == "/api/profile":
                # ★ 表单提交（设置页）→ 保存后 302 回设置页，
                #   带 ?saved=1 显示「已保存并重算」提示。
                if "application/x-www-form-urlencoded" in ctype:
                    payload = dict(payload)
                    payload["profile_id"] = payload.get("id") or ""
                    res = self._save_profile(payload)
                    if not res.get("ok"):
                        return self._json(res, 400)
                    back = "/settings?saved=1"
                    if res.get("profile_id"):
                        back += f"&pid={res['profile_id']}"
                    self.send_response(302)
                    self.send_header("Location", back)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return None
                return self._json(self._save_profile(payload))
            if parsed.path == "/api/profile/delete":
                return self._json(self._delete_profile(payload))
            if parsed.path == "/api/recompute":
                return self._json(self._recompute(payload))
            if parsed.path == "/api/divination":
                return self._json(self._run_divination(payload))
            if parsed.path == "/api/consult/stream":
                return self._consult_stream(payload)
            if parsed.path == "/api/consult/export":
                return self._consult_export(payload)
            return self._json({"ok": False, "error": "没有这个接口"}, 404)
        except ValueError as e:
            return self._json({"ok": False, "error": str(e)}, 400)
        except Exception as e:       # noqa: BLE001
            import traceback
            traceback.print_exc()
            return self._json({"ok": False, "error": str(e)}, 500)

    # ---- 业务 ----

    def _save_profile(self, payload: dict) -> dict:
        """保存命主档案（★ v3 修复「保存了但四柱不变」）。

        根因（旧逻辑）：
            表单会把**当前**四柱一起提交（bazi_year/month/day/hour 都非空），
            旧代码只在 `not all(pillars.values())` 时才按生辰重推，
            所以「改了出生日期 → 四柱仍用表单里的旧值」被原样存回去，
            看起来就是「保存成功但结果没变」。

        现在的规则（优先级从高到低）：
            1. `manual_pillars=1`（用户显式勾了「以手工四柱为准」）→ 用手工四柱
            2. 填了阳历出生日期 → **一律**按生辰重推四柱（覆盖表单里的旧值）
            3. 只填了四柱（没生辰）→ 用手工四柱
            4. 什么都没有 → 报错（不再返回 ok:true + null）

        重算后：四柱 / 五行 / 旺衰 / 喜忌 / 大运 / 流年全部写库，
        并与原档案大运逐项对照（一致就证明算法与原档案相符）。
        """
        from hub.modules.fortune import birthinfo as B

        # ★ 只有显式传了 profile_id 才更新那条档案；
        #   没传 = 新建（旧代码会退回默认命主，导致「新建」变成覆盖别人的档案）
        try:
            pid = int(str(payload.get("profile_id") or 0))
        except (TypeError, ValueError):
            pid = 0
        prof = store.get_profile(pid) if pid > 0 else None

        data = {
            "name": (payload.get("name") or "命主").strip(),
            "gender": payload.get("gender") or "男",
            "birth_date": (payload.get("birth_date") or "").strip(),
            "birth_time": (payload.get("birth_time") or "").strip(),
            "birth_place": (payload.get("birth_place") or "").strip(),
            "note": payload.get("note") or "",
        }
        pillars = {
            "year": (payload.get("bazi_year") or "").strip(),
            "month": (payload.get("bazi_month") or "").strip(),
            "day": (payload.get("bazi_day") or "").strip(),
            "hour": (payload.get("bazi_hour") or "").strip(),
        }
        manual = bool(_as_bool(payload.get("manual_pillars")))
        use_ts = _as_bool(payload.get("true_solar"), default=True)
        need_recompute = bool(data["birth_date"])
        if not data["birth_date"] and not pillars.get("day"):
            raise ValueError("没有可保存的内容：请填阳历出生日期，或至少填日柱")

        lunar = (payload.get("birth_lunar") or "").strip()
        ts_text = ""
        derived = None
        # ★ 填了生辰就按生辰重推（除非用户显式要求以手工四柱为准）
        if data["birth_date"] and not manual:
            computed = B.pillars_from_birth(
                data["birth_date"], data["birth_time"] or "12:00",
                data["birth_place"], true_solar=use_ts)
            if computed and (computed.get("四柱") or {}).get("day"):
                derived = computed
                for k, v in (computed.get("四柱") or {}).items():
                    pillars[k] = v            # ★ 覆盖，而不是「只在空的时候填」
                # ★ 2026-11-30 修「农历不跟着阳历变」：
                #   原来这里是 `if not lunar:` —— 只有提交上来的农历为空才重算。
                #   但表单里**预填了旧农历**，用户改完阳历点保存，
                #   农历永远是旧值 —— 看着像「保存了但没生效」。
                #   现在：只要按生辰重推了四柱，农历就**一律重算**；
                #   用户手填的农历只在「不按生辰重推」时才保留。
                computed_lunar = str(computed.get("农历") or "").strip()
                if computed_lunar:
                    lunar = computed_lunar
                ts = computed.get("真太阳时", {}) or {}
                ts_text = ts.get("真太阳时", "")
                data["birth_lunar"] = lunar
                data["true_solar"] = ts_text
                lng = ts.get("经度")
                if lng is not None:
                    data["longitude"] = lng
            else:
                raise ValueError("出生日期推不出日柱，请检查日期 / 时辰格式")
        elif data["birth_date"] and manual and not all(pillars.values()):
            raise ValueError("勾了「以手工四柱为准」，但四柱没填全")

        if data["birth_date"] and data["birth_time"]:
            try:
                sh, _ = B.shichen_of(int(data["birth_time"][:2]),
                                     int(data["birth_time"][3:5] or 0))
                data["shichen"] = sh
            except Exception:       # noqa: BLE001
                pass
        data["birth_lunar"] = lunar or data.get("birth_lunar", "")
        if ts_text:
            data["true_solar"] = ts_text

        data.update({
            "bazi_year": pillars.get("year", ""),
            "bazi_month": pillars.get("month", ""),
            "bazi_day": pillars.get("day", ""),
            "bazi_hour": pillars.get("hour", ""),
        })
        if pillars.get("day"):
            data["day_master"] = pillars["day"][0]
            data["day_element"] = E.GAN_WX.get(pillars["day"][0], "")

        if payload.get("is_default") is not None:
            data["is_default"] = 1 if _as_bool(payload.get("is_default")) else 0

        # 保存前先算一次，用来和原大运对照
        recompute = None
        if data["birth_date"]:
            try:
                probe = dict(prof or {})
                probe.update(data)
                recompute = svc.recompute_from_birth(
                    probe, data["birth_date"], data["birth_time"],
                    data["birth_place"], use_true_solar=use_ts)
            except Exception:       # noqa: BLE001
                recompute = None

        if prof:
            store.update_profile(prof["id"], data)
            profile_id = prof["id"]
            if data.get("is_default"):
                store.set_default_profile(profile_id)
        else:
            if not store.list_profiles():
                data["is_default"] = 1
            else:
                data["is_default"] = 1 if _as_bool(payload.get("is_default")) else 0
            data["source"] = "manual"
            profile_id = store.create_profile(data)
            if data.get("is_default"):
                store.set_default_profile(profile_id)

        prof = store.get_profile(profile_id) or {}
        bz = None
        if prof.get("bazi_day"):
            try:
                # 已有权威大运时保留（用户要求：改生辰要重算，但原大运留作对照）
                bz = svc.sync_bazi(prof)
            except Exception as e:      # noqa: BLE001
                return {"ok": False, "error": f"八字推算失败：{e}",
                        "profile_id": profile_id}
            # 命盘算完顺手把喜忌/旺衰写回档案行
            prof = store.get_profile(profile_id) or prof
        # 首页/运势页的分数按新命盘重算（清掉当天旧读数，避免看到旧分）
        try:
            store.delete_readings(profile_id)
        except Exception:       # noqa: BLE001
            pass
        return {"ok": True, "profile_id": profile_id, "bazi": bz,
                "recompute": recompute,
                "saved": {k: prof.get(k) for k in
                          ("name", "birth_date", "birth_time", "birth_place",
                           "birth_lunar", "true_solar", "bazi_year", "bazi_month",
                           "bazi_day", "bazi_hour", "strength", "xi", "ji")},
                "manual": manual}

    def _delete_profile(self, payload: dict) -> dict:
        pid = payload.get("profile_id")
        if not pid or not str(pid).isdigit():
            raise ValueError("缺少 profile_id")
        if len(store.list_profiles()) <= 1:
            raise ValueError("至少保留一个命主档案")
        store.delete_profile(int(pid))
        return {"ok": True, "profile_id": int(pid)}

    def _recompute(self, payload: dict) -> dict:
        """试算：不入库，只算 + 和原档案大运对照。"""
        from hub.modules.fortune import birthinfo as B
        pid = payload.get("profile_id") or None
        prof = _profile_or_default(pid) if pid else store.default_profile()
        probe = dict(prof or {})
        probe.update({
            "name": payload.get("name") or (prof or {}).get("name"),
            "gender": payload.get("gender") or (prof or {}).get("gender") or "男",
        })
        try:
            out = svc.recompute_from_birth(
                probe,
                (payload.get("birth_date") or "").strip(),
                (payload.get("birth_time") or "").strip(),
                (payload.get("birth_place") or "").strip(),
                use_true_solar=bool(payload.get("true_solar", True)))
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True, "recompute": out}

    def _run_divination(self, payload: dict) -> dict:
        prof = _profile_or_default()
        if not prof:
            return {"ok": False, "error": "还没有命主档案，先在八字档案页建一条"}
        system = (payload.get("system") or "bagua").strip()
        question = (payload.get("question") or "").strip()
        date_str = (payload.get("date") or _today()).strip()
        with_ai = bool(payload.get("ai"))
        options = {
            "numbers": _parse_numbers(payload.get("numbers") or ""),
            "spread": payload.get("spread") or "three",
            "method": payload.get("method") or "time",
            "seed": payload.get("seed") or "",
            "birth_date": payload.get("birth_date") or "",
        }
        result = svc.run_divination(prof, system, question, date_str, options,
                                    with_ai=False)
        # ★ 解读异步生成：结构化结果 0.1 秒就返回，解读后台跑
        job = svc.start_divination_interpretation(system, result, prof)
        result["interp_key"] = job.get("key", "")
        if job.get("status") == "done" and job.get("text"):
            result["interpretation"] = job["text"]
        store.save_divination({
            "profile_id": prof.get("id"),
            "system": system,
            "question": question,
            "query": {"date": date_str, **options},
            "result": result,
            "interpretation": result.get("interpretation", ""),
        })
        return {"ok": True, "result": result,
                "interp_key": result["interp_key"]}

    # ---- 八字问诊 ----

    def _consult_target(self, payload: dict) -> tuple[dict, dict | None]:
        """取命主 + 八字盘。

        ★ 支持指定 `profile_id`；不传就用默认命主。
        """
        pid = 0
        try:
            pid = int(str(payload.get("profile_id") or 0))
        except (TypeError, ValueError):
            pid = 0
        prof = _profile_or_default(pid) if pid else _profile_or_default()
        prof = prof or {}
        bz = store.get_bazi(prof["id"]) if prof.get("id") else None
        return prof, bz

    def _consult_context(self, profile: dict) -> list[dict]:
        """多轮追问的上下文：取该命主最近几轮问诊的「问题 + 结论」。"""
        pid = profile.get("id")
        if not pid:
            return []
        recs = store.list_consults(profile_id=int(pid), limit=6)
        return CA.history_from_records(recs, limit=6)

    def _consult_stream(self, payload: dict):
        """★ 八字问诊 · 流式诊断（SSE）。

        事件序列（与 `ai_service.sse_line` 同协议）：
          {"type":"stage","text":"正在读取你的八字…"}
          {"type":"delta","text":"…"}        逐段正文
          {"type":"done", "consult_id":N}    结束（已落库）
          {"type":"error","message":"…"}
        """
        question = str(payload.get("question") or "").strip()
        if not question:
            return self._json({"ok": False, "error": "问题不能为空"}, 400)

        prof, bz = self._consult_target(payload)

        # ---- ★ ★ 2026-12-08：★ ★ 起卦并入问事 ★ ★ ----
        # ★ ★ 用户：★ ★ 「测运和问事是一个事情，★ ★ 我问问题，★ ★ 给一些信息，★ ★ 然后算一算」★★ ★
        # ★ ★ ★ system="none"（★ 默认）→ ★ ★ 只按命盘与大运流年算 ★ ★ ★
        # ★ ★ ★ 选了术数 → ★ ★ **先起卦**，★ ★ ★ 卦象作为**补充依据**喂给 AI ★ ★ ★
        system = str(payload.get("system") or "none").strip() or "none"
        cast_results: list = []
        if system != "none":
              try:
                  cast_results = self._consult_cast(prof, system)
              except Exception as e:      # noqa: BLE001
                  print(f"[玄学] 起卦失败（★ 不影响问事）：{e}", flush=True)
                  cast_results = []
        history = self._consult_context(prof)

        self._sse_start()
        self._sse({"type": "stage", "text": "正在读取你的八字…"})

        if not bz or not (bz.get("pillars") or {}):
            self._sse({"type": "stage",
                       "text": "未找到完整八字档案，按通用传统命理口径解读…"})
        else:
            self._sse({"type": "stage",
                       "text": "正在分析五行旺衰与当前大运流年…"})

        self._sse({"type": "stage", "text": "正在结合你的问题推演…"})

        # ---- 流式吐正文 ----
        chunks: list[str] = []
        try:
            loop = asyncio.new_event_loop()
            try:
                asyncio.set_event_loop(loop)
                # ★ ★ 起卦时把卦象作为**补充依据**传进去 ★ ★
                agen = CA.consult_stream(question, prof, bz, history,
                                          cast_results=cast_results)

                async def _pump():
                    async for piece in agen:
                        chunks.append(piece)
                        self._sse({"type": "delta", "text": piece})

                loop.run_until_complete(_pump())
                # ★ 关闭前把异步生成器彻底收尾 ——
                #   否则 log 里会刷 "Task was destroyed but it is pending!"
                try:
                    loop.run_until_complete(agen.aclose())
                except Exception:   # noqa: BLE001
                    pass
            finally:
                try:
                    loop.close()
                finally:
                    asyncio.set_event_loop(None)
        except CA.ConsultAIError as e:
            self._sse({"type": "error", "message": str(e)})
            return
        except Exception as e:       # noqa: BLE001
            import traceback
            traceback.print_exc()
            self._sse({"type": "error",
                       "message": f"{type(e).__name__}: {e}"})
            return

        answer = "".join(chunks).strip()
        if not answer:
            self._sse({"type": "error", "message": "模型没有返回内容，请重试"})
            return

        # ---- 落库 ----
        sections = CA.parse_sections(answer)
        turn = len(history) + 1
        try:
            cid = store.save_consult({
                "profile_id": prof.get("id"),
                "profile_name": prof.get("name") or "命主",
                "question": question,
                "answer": answer,
                "sections": sections,
                "context": history,
                "turn": turn,
                "source": "ai",
            })
        except Exception:           # noqa: BLE001
            import traceback
            traceback.print_exc()
            cid = 0

        self._sse({"type": "done", "consult_id": cid,
                   "sections": sections, "turn": turn})

    def _consult_export(self, payload: dict):
        """★ 一键导出：Markdown / HTML。

        - 传 `consult_id` 导出单条
        - 传 `all=1` 导出该命主的全部问诊记录（合并成一份 Markdown）
        """
        fmt = str(payload.get("format") or "md").lower()
        if fmt in ("markdown", "mdown"):
            fmt = "md"
        if fmt in ("htm", "webpage"):
            fmt = "html"

        prof, bz = self._consult_target(payload)
        facts = CA.bazi_facts(prof, bz)

        cid = 0
        try:
            cid = int(str(payload.get("consult_id") or 0))
        except (TypeError, ValueError):
            cid = 0

        if cid:
            rec = store.get_consult(cid)
            if not rec:
                return self._json({"ok": False, "error": "找不到这条问诊记录"}, 404)
            records = [rec]
        else:
            pid = prof.get("id")
            records = store.list_consults(profile_id=int(pid) if pid else None,
                                          limit=50)
            if not records:
                return self._json({"ok": False, "error": "还没有问诊记录"}, 404)

        if fmt == "html":
            if len(records) == 1:
                body = CA.consult_to_html(records[0], facts)
            else:
                parts = []
                for r in records:
                    parts.append(CA.consult_to_html(r, facts))
                body = ("<!DOCTYPE html><html lang=\"zh-CN\"><head>"
                        "<meta charset=\"utf-8\"><title>八字问诊记录</title></head>"
                        "<body>" + "<hr>" .join(parts)
                        + "</body></html>")
            ctype = "text/html; charset=utf-8"
            ext = "html"
        else:
            if len(records) == 1:
                body = CA.consult_to_markdown(records[0], facts)
            else:
                parts = [CA.consult_to_markdown(r, facts) for r in records]
                body = ("# 八字问诊记录合集\n\n"
                        f"> 导出时间：{datetime.datetime.now():%Y-%m-%d %H:%M:%S}\n"
                        f"> 共 {len(records)} 条\n\n---\n\n"
                        + "\n\n---\n\n".join(parts))
            ctype = "text/markdown; charset=utf-8"
            ext = "md"

        data = body.encode("utf-8")
        name = str(prof.get("name") or "命主")
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M")
        filename = f"八字问诊-{name}-{stamp}.{ext}"
        try:
            from urllib.parse import quote
            fname_q = quote(filename)
        except Exception:           # noqa: BLE001
            fname_q = filename

        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Disposition",
                         f"attachment; filename=\"consult-{stamp}.{ext}\"; "
                         f"filename*=UTF-8''{fname_q}")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def _api_reading(self, q: dict) -> dict:
        cycle = (q.get("cycle") or ["day"])[0]
        date_str = (q.get("date") or [_today()])[0]
        prof = _profile_or_default()
        if not prof:
            return {"ok": False, "error": "还没有命主档案"}
        if not prof.get("bazi_day"):
            return {"ok": False, "error": "命主八字未填写，先在八字档案页填写"}
        r = _reading_payload(prof, cycle, date_str)
        return {"ok": True, "reading": r}

    def _api_interpretation(self, q: dict) -> dict:
        """取异步解读的状态 / 文本。

        前端轮询这个接口：
          - status=pending → 还在生成，2.5 秒后再问
          - status=done    → text 是完整解答
          - status=error   → 生成失败
        """
        key = (q.get("key") or [""])[0]
        if not key:
            return {"ok": False, "error": "缺少 key"}
        state = I.job_state(key)
        status = state.get("status", "idle")
        if status == "idle":
            # 可能已经在库里（进程重启过）
            text = I.get_cached(key)
            if text:
                return {"ok": True, "status": "done", "text": text,
                        "provider": "缓存"}
            # ★ ★ ★ 2026-12-08 修：★ ★ ★ idle **不是** pending ★ ★ ★
            # ★ ★ ★ idle = 「任务根本没在跑」（★ ★ ★ 比如没起卦、★ ★ ★
            # ★ ★ ★ 或后端进程重启过）。★ ★ ★
            # ★ ★ ★ 原来这里返回 pending，★ ★ ★ 前端会**永远轮询下去**，
            # ★ ★ ★ 用户看到的就是「★ ★ 一直显示等待 10~60 秒，★ ★ ★ 无反应」★★ ★ ★
            # ★ ★ ★ ⇒ ★ 现在明确报 error，★ ★ ★ 让前端停下来并给出原因 ★ ★ ★
            return {"ok": True, "status": "error", "text": "",
                    "error": "解读任务未启动（★ 请重新打开该页触发生成）"}
        return {
            "ok": True,
            "status": status,
            "text": state.get("text", ""),
            "error": state.get("error", ""),
            "provider": "工作台模型层",
        }

    def _api_interpret(self, q: dict) -> dict:
        """单独生成/刷新一个周期的解读文案（会调工作台的 AI，慢一点）。"""
        cycle = (q.get("cycle") or ["day"])[0]
        date_str = (q.get("date") or [_today()])[0]
        prof = _profile_or_default()
        if not prof:
            return {"ok": False, "error": "还没有命主档案"}
        if not prof.get("bazi_day"):
            return {"ok": False, "error": "命主八字未填写"}
        r = _reading_payload(prof, cycle, date_str, with_ai=True)
        return {"ok": True, "interpretation": r.get("interpretation", ""),
                "reading": r}

    # ---- 起卦（供 do_GET 重定向调用）----

    def _consult_cast(self, prof: dict, system: str) -> list:
        """★ ★ 问事页的起卦（★ ★ 2026-12-08 · ★ 「测运」并入「问事」）★ ★

        ★ ★ ★ 复用 ``svc.run_divination``，★ ★ ★ 但**不落库**（★ ★ ★
        ★ ★ ★ 问事里的卦象只是**补充依据**，★ ★ ★ 不是独立记录）★ ★ ★
        """
        try:
            opts = {"numbers": [], "spread": "three", "method": "time", "seed": ""}
            r = svc.run_divination(prof or {}, system, "", _today(), opts,
                                   with_ai=False)
            return [r] if r else []
        except Exception as e:      # noqa: BLE001
            print(f"[玄学] 问事起卦失败：{e}", flush=True)
            return []


    def _cast_and_store(self, q: dict) -> int:
        """按 query 起一卦并落库，返回记录 id；失败返回 0。"""
        prof = _profile_or_default() or {}
        system = (q.get("system") or ["bagua"])[0]
        question = (q.get("q") or [""])[0]
        numbers = (q.get("numbers") or [""])[0]
        spread = (q.get("spread") or ["three"])[0]
        method = (q.get("method") or ["time"])[0]
        date_str = (q.get("date") or [_today()])[0]
        try:
            opts = {
                "numbers": _parse_numbers(numbers),
                "spread": spread,
                "method": method,
                "seed": "",
            }
            r = svc.run_divination(prof, system, question, date_str, opts,
                                   with_ai=False)
            # 解读异步：结构化结果先出，解读后台生成
            job = svc.start_divination_interpretation(system, r, prof)
            r["interp_key"] = job.get("key", "")
            if job.get("status") == "done" and job.get("text"):
                r["interpretation"] = job["text"]
            return store.save_divination({
                "profile_id": prof.get("id"),
                "system": system,
                "question": question,
                "query": {"date": date_str, **opts},
                "result": r,
                "interpretation": r.get("interpretation", ""),
            })
        except Exception:      # noqa: BLE001
            return 0

    # ---- HTML ----

    def _render_view(self, q: dict) -> str:
        """前端标签切换用的片段接口：只返回内容区 HTML（不含外壳）。"""
        view = (q.get("view") or ["reading"])[0]
        cycle = (q.get("cycle") or ["day"])[0]
        date_str = (q.get("date") or [_today()])[0]
        if cycle not in E.CYCLES:
            cycle = "day"
        pid = (q.get("pid") or [""])[0]
        prof = _profile_or_default(int(pid) if pid else None) or {}

        if view == "divine":
            system = (q.get("system") or ["bagua"])[0]
            question = (q.get("q") or [""])[0]
            numbers = (q.get("numbers") or [""])[0]
            spread = (q.get("spread") or ["three"])[0]
            method = (q.get("method") or ["time"])[0]
            # ★ 2026-12-04：**切页签不再自动起卦**。
            #   原来这里是 `if question or numbers:` —— 用户从别的页签切过来，
            #   只要 URL 里还带着 q= 或 numbers=（上一轮填的），服务端就
            #   自动起了一卦，而且**不落库**（刷新就没了）。
            #   切页签是浏览行为，不该有副作用；起卦必须由用户点「起卦」触发。
            #   → 这里只把表单参数回填，起卦结果一律走 /divine?go=1。
            return R.divine_view([], system, question, date_str,
                                 numbers, spread, method)

        if view == "bazi":
            new_profile = (q.get("new") or ["0"])[0] in ("1", "true", "yes")
            if new_profile:
                return R.bazi_view({}, None, store.list_profiles(), None,
                                   new_profile=True)
            bz = store.get_bazi(prof.get("id")) if prof.get("id") else None
            return R.bazi_view(prof, bz, store.list_profiles())

        if view == "history":
            rows = store.list_readings(cycle=cycle, limit=80,
                                       profile_id=prof.get("id"))
            return R.history_view(rows, CYCLES, cycle)

        if view == "consult":
            bz = store.get_bazi(prof.get("id")) if prof.get("id") else None
            recs = store.list_consults(profile_id=prof.get("id"), limit=40)
            return R.consult_view(prof, bz, store.list_profiles(), recs)

        if view == "settings":
            new_profile = (q.get("new") or ["0"])[0] in ("1", "true", "yes")
            if new_profile:
                return RP.settings_view({}, None, store.list_profiles(),
                                        new_profile=True)
            bz = store.get_bazi(prof.get("id")) if prof.get("id") else None
            return RP.settings_view(prof, bz, store.list_profiles())

        if view == "events":
            bz = store.get_bazi(prof.get("id")) if prof.get("id") else None
            today = _today()
            start = (q.get("start") or [today])[0]
            end = (q.get("end") or [today])[0]
            items = []
            if bz:
                try:
                    items = P.predict_events(prof, bz, start, end, max_items=12)
                except Exception:      # noqa: BLE001
                    items = []
            return RP.events_view(prof, bz, start, end, items)

        reading = None
        if prof.get("bazi_day"):
            try:
                reading = _reading_payload(prof, cycle, date_str)
            except Exception:      # noqa: BLE001
                reading = None
        return R.reading_view(reading or {}, prof, CYCLES, cycle, date_str)

    def _render(self, path: str, q: dict) -> str:
        cycle = (q.get("cycle") or ["day"])[0]
        date_str = (q.get("date") or [_today()])[0]
        if cycle not in E.CYCLES:
            cycle = "day"
        pid = (q.get("pid") or [""])[0]
        prof = _profile_or_default(int(pid) if pid else None) or {}

        # ★★★ V2.0（★ 2026-12-07）★ ★ 左侧竖排标签 + 右侧内容区
        #   ★ ★ 提到最前面：★ ★ 否则会落到链尾的「运势页」兜底
        #   ★ V1.0 的路由一点没动，★ ★ 两版并存可对比
        if path == "/v2" or path.startswith("/v2/") or path == "/v2/api/pane":
            from hub.modules.fortune import v2_routes as V2R
            # ★★★ 2026-12-08 修正：★ ★ **周期由标签 key 决定**★★
            #   ★ 原来用 query 的 cycle（★ ★ 默认 "day"）★ ★
            #   ★ ⇒ ★ /v2/year 渲染的是「年报」，★ ★ 数据却是「日报」的 ★ ★
            v2_cycle = cycle
            if path == "/v2/api/pane":
                _k = (q.get("key") or ["day"])[0]
            else:
                _k = path[4:].strip("/") or "day"
            if _k in ("day", "week", "month", "quarter", "year"):
                v2_cycle = _k
            try:
                reading = _reading_payload(prof, v2_cycle, date_str)
            except Exception:      # noqa: BLE001
                reading = {}
            r = V2R.handle_v2(path, q, prof, reading, date_str, v2_cycle)
            if r is not None:
                html, code = r
                return html

        if path in ("/divine", "/v2/divine"):
            system = (q.get("system") or ["bagua"])[0]
            question = (q.get("q") or [""])[0]
            numbers = (q.get("numbers") or [""])[0]
            spread = (q.get("spread") or ["three"])[0]
            method = (q.get("method") or ["time"])[0]
            results = []
            # ★ 2026-12-04：起卦与展示彻底分开。
            #   · go=1   → 在 do_GET 里起卦并落库，然后 302 到 ?cast=<id>
            #   · cast=N → 从库里读回那一卦显示（**不再起卦**，刷新安全）
            #   · 都没有 → 只把 q/numbers 回填到表单，**绝不起卦**
            #   （原来这里是 `if question or numbers or q.get("go")` ——
            #     直接访问 /divine?q=xxx 就会莫名起一卦并落库。）
            cast_id = (q.get("cast") or [""])[0]
            if cast_id.isdigit():
                rec = store.get_divination(int(cast_id))
                if rec:
                    res = dict(rec.get("result") or {})
                    res.setdefault("system", rec.get("system"))
                    res.setdefault("system_cn", rec.get("system"))
                    res.setdefault("question", rec.get("question") or "")
                    if rec.get("interpretation"):
                        res["interpretation"] = rec["interpretation"]
                    results.append(res)
            body = R.divine_view(results, system, question, date_str,
                                 numbers, spread, method)
            return R.page("六术占卜", body, active="divine")

        if path == "/bazi":
            new_profile = (q.get("new") or ["0"])[0] in ("1", "true", "yes")
            if new_profile:
                prof = {}
                bz = None
            else:
                bz = store.get_bazi(prof.get("id")) if prof.get("id") else None
            recompute = None
            # 有生辰就自动给一份「按生辰重算」的对照（?recalc=0 可关掉）
            want = (q.get("recalc") or ["1"])[0] not in ("0", "false", "no")
            if want and not new_profile and prof.get("birth_date"):
                try:
                    recompute = svc.recompute_from_birth(
                        prof, prof.get("birth_date") or "",
                        prof.get("birth_time") or "",
                        prof.get("birth_place") or "",
                        use_true_solar=_as_bool(prof.get("true_solar"), True))
                except Exception:      # noqa: BLE001
                    recompute = None
            return R.page("八字档案",
                          R.bazi_view(prof, bz, store.list_profiles(), recompute,
                                      new_profile=new_profile),
                          active="bazi")

        if path == "/history":
            rows = store.list_readings(cycle=cycle, limit=80,
                                       profile_id=prof.get("id"))
            return R.page("历史推演", R.history_view(rows, CYCLES, cycle),
                          active="history")

        if path == "/consult":
            bz = store.get_bazi(prof.get("id")) if prof.get("id") else None
            recs = store.list_consults(profile_id=prof.get("id"), limit=40)
            return R.page("八字问诊",
                          R.consult_view(prof, bz, store.list_profiles(), recs),
                          active="consult")

        # ---- ★ 2026-12-07 新信息架构 ----
        # ★ 报告（日报/周报/月报/季报/年报）要用 reading，
        #   所以**先算好** reading 再分派到各个视图。
        reading = None
        if prof.get("bazi_day"):
            try:
                reading = _reading_payload(prof, cycle, date_str)
            except Exception as e:      # noqa: BLE001
                import traceback
                traceback.print_exc()
                reading = None

        if path == "/settings":
            new_profile = (q.get("new") or ["0"])[0] in ("1", "true", "yes")
            saved = (q.get("saved") or ["0"])[0] in ("1", "true", "yes")
            if new_profile:
                prof = {}
                bz = None
            else:
                bz = store.get_bazi(prof.get("id")) if prof.get("id") else None
            return R.page("设置",
                          RP.settings_view(prof, bz, store.list_profiles(),
                                           new_profile=new_profile, saved=saved),
                          active="settings")

        if path == "/events":
            bz = store.get_bazi(prof.get("id")) if prof.get("id") else None
            today = _today()
            start = (q.get("start") or [today])[0]
            end = (q.get("end") or [today])[0]
            items = []
            if bz:
                try:
                    items = P.predict_events(prof, bz, start, end, max_items=12)
                except Exception as e:      # noqa: BLE001
                    import traceback
                    traceback.print_exc()
                    items = []
            return R.page("事件推测",
                          RP.events_view(prof, bz, start, end, items),
                          active="events")

        if path == "/report":
            # ★ 日/周/月/季/年报 —— ★ 共用 render_period.period_report()
            bz = store.get_bazi(prof.get("id")) if prof.get("id") else None
            return R.page(f"{P.period_spec(cycle)['title']}",
                          RP.period_report(reading or {}, prof, cycle, date_str,
                                           pid=str(prof.get("id") or ""),
                                           bazi=bz),
                          active="reading")

        # 首页 / 运势页
        body = R.reading_view(reading or {}, prof, CYCLES, cycle, date_str)
        return R.page("运势推演", body, active="reading")


def _pillars_from_birth(data: dict) -> dict[str, str]:
    """按出生日期（阳历）+ 时辰推四柱。"""
    bd = data.get("birth_date")
    bt = data.get("birth_time") or "12:00"
    if not bd:
        return {}
    try:
        y, m, d = [int(x) for x in bd.split("-")]
        hh = int(str(bt).split(":")[0] or 12)
    except (ValueError, TypeError):
        return {}
    try:
        L = E.Solar.fromYmdHms(y, m, d, hh, 0, 0).getLunar()
    except Exception:      # noqa: BLE001
        return {}
    ec = L.getEightChar()
    return {
        "year": ec.getYear(), "month": ec.getMonth(),
        "day": ec.getDay(), "hour": ec.getTime(),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    a = ap.parse_args()

    fp.ensure_dirs()
    try:
        db.migrate(verbose=False)
    except Exception as e:      # noqa: BLE001
        print(f"[玄学] 数据库迁移失败：{e}", flush=True)

    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    print(f"[玄学] 服务已起 http://127.0.0.1:{a.port}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.shutdown()


if __name__ == "__main__":
    main()
