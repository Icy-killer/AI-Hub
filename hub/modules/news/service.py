"""新闻讯息 · HTTP 服务。

路由：
    GET  /                    **当期报纸**（直接看版面，不用再点按钮）
    GET  /portal              ★ **信息门户首页**（2026-12-10 大改版新入口）
    GET  /portal/article/<id> ★ 文章详情页
    GET  /history             **历史期数列表页**（HTML）
    GET  /report/<date>       某一期报纸（date 形如 2026-11-22）
    GET  /img/<file>          配图（模块素材目录）
    GET  /thumb/<file>        长图 PNG
    GET  /api/latest          最新一期的元信息 + 头条 + 提要
    GET  /api/issues          历史期数列表（JSON）
    GET  /api/issue/<id>      某一期的元信息
    GET  /api/stats           数据统计
    GET  /api/sources         来源库
    GET  /api/hotlist         热榜（?date=&platform=）
    GET  /api/report/<date>   日报 HTML（直接读库）
    GET  /api/registry        采集源登记表
    POST /api/generate        触发一次出报

    ★ 门户 API（`/api/portal/*`）：
    GET  /api/portal/feed            新闻流 JSON
    GET  /api/portal/ticker          滚动词条 JSON
    GET  /api/portal/categories      类目 + 计数 + 订阅态
    GET  /api/portal/subscriptions   关注列表
    GET  /api/portal/analyze/<id>    ★ AI 大白话剖析（带缓存）
    GET  /api/portal/stats           门户统计
    POST /api/portal/subscribe       关注 / 取消关注

数据全部来自工作台统一库 `data/hub.db`。
"""
from __future__ import annotations

import argparse
import html as H
import json
import urllib.parse
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

# 允许以 `python3 hub/modules/news/service.py` 直接跑
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    __package__ = "hub.modules.news"

from hub import db                                     # noqa: E402
from hub.modules.news import paths, store               # noqa: E402
from hub.modules.news import portal                     # noqa: E402
from hub.modules.news.render import neutralize_deep    # noqa: E402
from hub.modules.news.sources_map import describe as describe_sources  # noqa: E402

DEFAULT_PORT = 8912

# 配图素材目录（服务 /img/<file>）
IMAGE_DIR = paths.IMAGES_DIR

# 图片白名单：只服务这两个目录里的真实文件
IMAGE_ROOTS = (paths.IMAGES_DIR, paths.ASSETS_DIR)


def _extract_headline(html: str) -> dict[str, Any]:
    """从日报 HTML 里抽出报头信息（兼容老 HTML 与新 HTML）。"""
    import re

    def grab(pat: str, default: str = "") -> str:
        m = re.search(pat, html, re.S)
        return re.sub(r"<[^>]+>", "", m.group(1)).strip() if m else default

    title = grab(r'<h1>(.*?)</h1>') or grab(r"<title>(.*?)</title>")
    en = grab(r'<div class="en">(.*?)</div>')
    issue = grab(r'<span class="c">(.*?)</span>')
    window = grab(r"<span>采集窗口\s*(.*?)</span>")
    lead_h = grab(r'<div class="lead">.*?<h3>(.*?)</h3>')
    lead_kicker = grab(r'<div class="kicker">(.*?)</div>')
    briefs = [re.sub(r"<[^>]+>", "", b).strip()
              for b in re.findall(r"<li><b>\d+</b>(.*?)</li>", html)]
    return {
        "name": title, "en": en, "issue": issue, "window": window,
        "headline": lead_h, "kicker": lead_kicker, "briefs": briefs,
    }


# ★ v5 氛围层（新闻纸版专用）
#   —— 报纸本身就是一整张纸面，body 抽掉会毁掉 A3 版式，
#      所以这里用 v5-paper 模式：大图只做背景氛围，纸面照旧。
V5_LAYER = (
    '<div class="v5-backdrop"></div>\n'
    '<div class="v5-grid"></div>\n'
    '<div class="v5-vignette"></div>\n'
    '<script>\n'
    '(function(){\n'
    '  var bd=document.querySelector(".v5-backdrop");\n'
    '  if(!bd) return;\n'
    '  var bg="/assets/bg-news.jpg";\n'
    '  bd.style.setProperty("--v5-bg",\'url("\'+bg+\'")\');\n'
    '  bd.style.backgroundImage=\'url("\'+bg+\'")\';\n'
    '  bd.style.setProperty("--v5-scrim","0.50");\n'
    '  bd.style.setProperty("--v5-bright","0.88");\n'
    '  bd.style.setProperty("--v5-sat","0.70");\n'
    '  document.body.classList.add("v5-on");\n'
    '  document.body.classList.add("v5-paper");\n'
    '  var img=new Image();\n'
    '  img.onload=function(){bd.classList.add("v5-bg-ready");};\n'
    '  img.src=bg;\n'
    '})();\n'
    '</script>\n'
    # ★ 2026-12-05 统一交互动效层（window.V5Motion）——
    #   按钮按下涟漪 / 进度条纹 / 状态脉冲 / 交错进场
    '<script src="/v5-motion.js?v=1"></script>\n'
    # ★ 2026-12-05 列表进场接线（全站共用一份）
    '<script src="/v5-motion-boot.js?v=1"></script>\n'
    # ★ 2026-12-07 统一「外观」按钮组 + 页面粒子背景引擎
    #   —— 粒子引擎必须在 v5-theme.js 之前（后者要调 V5Particles.set）
    '<script src="/v5-icons.js?v=77"></script>\n'
    '<script src="/v5-particles.js?v=1"></script>\n'
    '<script src="/v5-theme.js?v=11"></script>'
)


# ---------------------------------------------------------------- 版面自适应补丁
# ★ 2026-12-03：报纸 HTML 是**出报时存进库的快照**，内联的 CSS 也是当时的版本。
#   只改 templates/a3-landscape.css 的话，已经出过的那几期还是老样子：
#   工具条和纸面（固定 1585px 的 A3）都会冲出视口右边界。
#   → 在每次出页面时补一份补丁，保证**所有期数**都自适应。
#
#   两处改动：
#   ① 工具条：宽度跟着视口走（原来是写死的 1585px），窄了会换行。
#      工具条是屏幕上的应用外壳，不是纸面的一部分 —— 报纸的米白底/朱砂红/墨字
#      一概不动。
#   ② 纸面：屏幕上按视口宽度**等比缩放**（CSS zoom，排版级缩放，
#      内部 3 栏宽度、字号阶梯、分页估算全不变）；打印时 @media print 复位 1:1，
#      PDF 仍是 A3 原尺寸。
LAYOUT_FIX_CSS = (
    "<style id='news-layout-fix'>\n"
    "/* 工具条：屏幕外壳，宽度跟视口走 */\n"
    ".toolbar{\n"
    "  width:auto !important; max-width:100% !important;\n"
    "  flex-wrap:wrap !important; gap:6px 12px !important;\n"
    "}\n"
    "@media (max-width:620px){ .toolbar a{ margin-left:0 !important; margin-right:10px; } }\n"
    "/* 纸面：屏幕等比缩放，打印复原 */\n"
    ".page{ zoom:var(--paper-zoom,1) !important; }\n"
    "@media print{ .page{ zoom:1 !important; } }\n"
    # ★★★ 2026-12-06 对比度修复（★ 暗色主题下 5 处 r=3.56）：
    #   ★ 报纸 HTML 是**出报时存进库的快照**，★ 内联 CSS 也是当时的版本
    #   → ★ 改 templates/a3-landscape.css **对已出的期数无效**。
    #   ★ 所以同样用这个「每次出页面都补」的机制。
    #   ★ 问题：.toolbar 的底是**半透明**米色 rgba(251,248,241,.8)，
    #   ★ 暗色主题下父底是深色 → 合成成 rgb(203,202,197) 的灰，
    #   ★ 深墨字 #6B6455 压这个灰只有 **3.56:1**。
    #   ⇒ 工具条是**纸面上的实体外壳**，★ 改成不透明米色，
    #   ★ 两种主题下都是「米色纸面 + 深墨字」≈ 6.1:1，★ 稳定达标。
    "/* 对比度：工具条用不透明纸面底（★ 半透明底在暗色下会合成成灰） */\n"
    ".toolbar{ background:#FBF8F1 !important; }\n"
    "/* 报头/期次等小字：★ 同样确保用不透明底上的深墨 */\n"
    ".toolbar a, .toolbar .tb-pick, .tb-date{ color:#6B6455 !important; }\n"
    "</style>\n"
)

LAYOUT_FIX_JS = (
    "<script id='news-zoom'>\n"
    "(function(){\n"
    "  var PAPER_W=1585, MARGIN=16;\n"
    "  function fit(){\n"
    "    var vw=Math.max(document.documentElement.clientWidth||0, window.innerWidth||0);\n"
    "    if(!vw) return;\n"
    "    var z=(vw-MARGIN)/PAPER_W;\n"
    "    if(z>1) z=1;\n"
    "    if(z<0.35) z=0.35;\n"
    "    document.documentElement.style.setProperty('--paper-zoom', String(z));\n"
    "  }\n"
    "  fit();\n"
    "  window.addEventListener('resize', fit);\n"
    "  window.addEventListener('orientationchange', fit);\n"
    "  if(window.ResizeObserver){ new ResizeObserver(fit).observe(document.documentElement); }\n"
    "})();\n"
    "</script>"
)


class Handler(BaseHTTPRequestHandler):
    server_version = "NewsBrief/3.0"
    out_dir: Path = paths.ISSUES_DIR

    def log_message(self, fmt: str, *args: Any) -> None:
        print("[news] " + (fmt % args), flush=True)

    # ---- 基础响应 ----

    def _json(self, obj: Any, code: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path: Path, ctype: str) -> None:
        if not path.exists() or not path.is_file():
            self._json({"ok": False, "error": "not found"}, 404)
            return
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def _html(self, html: str, code: int = 200) -> None:
        data = html.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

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
        web_root = (Path(__file__).resolve().parent / "web").resolve()
        if path in ("/v5-core.css", "/v5-tokens.css", "/v5-themes.css",
                        "/v5-flat.css", "/v5-theme.js", "/v5-icons.js",
                        # ★ 2026-12-07 页面粒子背景引擎（8 种效果 + 关闭）
                        "/v5-particles.js",
                        # ★ 2026-12-05 统一动效层（进度条纹 / 按下涟漪 / 状态脉冲）
                        "/v5-motion.css", "/v5-motion.js",
                        "/v5-motion-boot.js",
                        # ★ 2026-12-10 信息门户版式与交互脚本
                        "/portal.css", "/portal.js"):
            rel = path.lstrip("/")
        elif path.startswith("/assets/"):
            rel = path.lstrip("/")
        else:
            return False
        full = (web_root / rel).resolve()
        try:
            full.relative_to(web_root)
        except ValueError:
            return False
        if not full.is_file():
            return False
        ctype = self._MIME.get(full.suffix.lower(),
                               "application/octet-stream")
        data = full.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)
        return True

    # ---- 路由 ----

    def do_GET(self) -> None:           # noqa: N802
        path = self.path.split("?")[0]
        query = ""
        if "?" in self.path:
            query = self.path.split("?", 1)[1]
        try:
            if path in ("/v5-core.css", "/v5-tokens.css", "/v5-themes.css",
                        "/v5-flat.css", "/v5-theme.js", "/v5-icons.js",
                        "/v5-particles.js",
                        "/v5-motion.css", "/v5-motion.js",
                        "/v5-motion-boot.js",
                        # ★ 2026-12-10 信息门户专用版式与交互
                        "/portal.css", "/portal.js") or path.startswith("/assets/"):
                # v5 视觉层静态资源
                if self._static(path):
                    return
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

            # ★ 2026-12-10 信息门户（新入口）——
            #   ★ 报纸版式保留在 /report/<date>，门户是主入口。
            if path in ("/portal", "/portal/"):
                self._portal(query)
                return

            if path.startswith("/portal/article/"):
                self._portal_article(path.rsplit("/", 1)[-1])
                return

            # ★ 门户 API
            if path.startswith("/api/portal/"):
                self._api_portal(path[len("/api/portal/"):], query)
                return

            if path in ("/api/latest", "/api/latest/"):
                self._api_latest()
                return

            if path == "/api/issues":
                self._json({"ok": True, "issues": store.list_issues()})
                return

            if path == "/api/registry":
                self._json({"ok": True, "sources": describe_sources()})
                return

            if path.startswith("/api/issue/"):
                issue_id = int(path.rsplit("/", 1)[-1])
                row = db.query_one(
                    "SELECT id, issue_no, header_date, window, title, subtitle, "
                    "source_count, html_bytes, png_path, png_bytes, layout, "
                    "status, created_at FROM news_issues WHERE id=?", (issue_id,))
                if not row:
                    self._json({"ok": False, "error": "not found"}, 404)
                    return
                d = dict(row)
                d["items"] = store.items_of(issue_id)
                d["ok"] = True
                self._json(d)
                return

            if path == "/api/stats":
                self._json({"ok": True, "stats": store.stats()})
                return

            if path == "/api/sources":
                self._json({"ok": True, "sources": store.all_sources()})
                return

            if path == "/api/hotlist":
                self._api_hotlist()
                return

            if path.startswith("/api/report/"):
                date = path.rsplit("/", 1)[-1]
                html = self._report_html(date)
                if not html:
                    self._json({"ok": False, "error": "not found"}, 404)
                    return
                # ★ 2026-12-03：这是工具条上「下载 HTML」的目标。
                #   下载下来的也是一份报纸快照，读者用浏览器打开时同样会
                #   遇到「工具条/纸面冲出屏幕」，所以这里也补同一份自适应补丁
                #   （补丁是纯 CSS+JS 内联，下载下来的文件照样自带）。
                self._html(self._with_layout_fix(html))
                return

            # ── 历史期数列表页 ──
            if path in ("/history", "/history/", "/history.html"):
                self._history()
                return

            # ── 某一期报纸（按报头日）──
            if path.startswith("/report/"):
                self._report_page(path.rsplit("/", 1)[-1])
                return

            # ── 某一期 PDF（A3 横版，可直接打印）──
            if path.startswith("/pdf/"):
                self._pdf(path.rsplit("/", 1)[-1])
                return

            # ── 配图 ──
            if path.startswith("/img/"):
                self._image(path.rsplit("/", 1)[-1])
                return

            if path.startswith("/thumb/"):
                self._file(paths.SHOTS_DIR / path.split("/")[-1], "image/png")
                return

            if path in ("/", "/index.html"):
                # ★ 2026-12-03：支持 ?date=YYYY-MM-DD 翻历史期
                want_date = ""
                for kv in query.split("&"):
                    if kv.startswith("date="):
                        want_date = urllib.parse.unquote(kv[5:]).strip()
                        break
                self._index(want_date)
                return

            if path == "/health":
                self._json({"ok": True, "service": "news", "stats": store.stats()})
                return

            self._json({"ok": False, "error": "not found", "path": path}, 404)
        except Exception as e:          # noqa: BLE001
            self._json({"ok": False, "error": str(e)}, 500)

    def do_POST(self) -> None:          # noqa: N802
        path = self.path.split("?")[0]
        # ★ 2026-12-10 门户：关注 / 取消关注
        if path == "/api/portal/subscribe":
            try:
                length = int(self.headers.get("Content-Length") or 0)
                payload = json.loads(self.rfile.read(length) or b"{}") \
                    if length else {}
            except Exception:           # noqa: BLE001
                payload = {}
            self._json(portal.api_subscribe(payload))
            return
        if path == "/api/generate":
            try:
                length = int(self.headers.get("Content-Length") or 0)
                payload = json.loads(self.rfile.read(length) or b"{}") \
                    if length else {}
            except Exception:           # noqa: BLE001
                payload = {}
            try:
                from hub.modules.news.pipeline import generate
                res = generate(payload.get("date"),
                               hot_n=int(payload.get("hot_n") or 12))
                self._json({"ok": True, **res})
            except Exception as e:      # noqa: BLE001
                self._json({"ok": False, "error": str(e)}, 500)
            return
        self._json({"ok": False, "error": "not found"}, 404)

    # ---- 具体处理 ----

    # ★ ★ ★ 2026-12-10 信息门户 ★ ★ ★

    def _portal(self, query: str = "") -> None:
        """门户首页（信息门户）。"""
        from urllib.parse import parse_qs, urlparse
        q = parse_qs(query)
        category = (q.get("cat") or ["all"])[0] or "all"
        src = (q.get("source") or [""])[0]
        kw = (q.get("q") or [""])[0]
        self._html(portal.render_portal(category=category, query=kw, source=src))

    def _portal_article(self, raw_id: str) -> None:
        """文章详情页 `/portal/article/<id>`。"""
        try:
            item_id = int(raw_id)
        except ValueError:
            self._json({"ok": False, "error": "bad id"}, 400)
            return
        html = portal.render_article(item_id)
        if not html:
            self._json({"ok": False, "error": "not found"}, 404)
            return
        self._html(html)

    def _api_portal(self, sub: str, query: str) -> None:
        """门户 API 分发。"""
        from urllib.parse import parse_qs, urlparse
        q = parse_qs(urlparse(self.path).query)
        if sub == "feed":
            self._json(portal.api_feed(q))
            return
        if sub == "ticker":
            self._json(portal.api_ticker())
            return
        if sub == "categories":
            self._json(portal.api_categories())
            return
        if sub == "subscriptions":
            self._json(portal.api_subscriptions())
            return
        if sub == "stats":
            self._json(portal.api_stats())
            return
        if sub.startswith("analyze/"):
            try:
                item_id = int(sub.rsplit("/", 1)[-1])
            except ValueError:
                self._json({"ok": False, "error": "bad id"}, 400)
                return
            force = (q.get("force") or ["0"])[0] in ("1", "true", "yes")
            self._json(portal.api_analyze(item_id, force=force))
            return
        self._json({"ok": False, "error": "not found"}, 404)

    def _report_html(self, header_date: str) -> str | None:
        row = db.query_one(
            "SELECT html FROM news_issues WHERE header_date=?", (header_date,))
        if row and row["html"]:
            return row["html"]
        p = paths.issue_html_path(header_date)
        if p.exists():
            return p.read_text(encoding="utf-8")
        return None

    def _pdf(self, key: str) -> None:
        """某一期的 A3 横版 PDF。"""
        header_date = key.strip()
        if header_date.endswith(".pdf"):
            header_date = header_date[:-4]
        if header_date.startswith("day-"):
            header_date = header_date[4:]
        p = paths.SHOTS_DIR / f"day-{header_date}-a3.pdf"
        if not p.exists():
            p = paths.SHOTS_DIR / f"day-{header_date}.pdf"
        self._file(p, "application/pdf")

    def _image(self, file_name: str) -> None:
        """服务配图。

        只允许模块素材目录下的真实文件（防目录穿越）。
        """
        name = Path(file_name).name
        if not name or name != file_name:
            self._json({"ok": False, "error": "bad name"}, 400)
            return
        for root in IMAGE_ROOTS:
            p = root / name
            if p.exists() and p.is_file():
                ctype = "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
                if p.suffix.lower() in (".webp", ".gif", ".svg"):
                    ctype = f"image/{p.suffix.lower().lstrip('.')}"
                self._file(p, ctype)
                return
        # 允许 images/ 子目录
        for root in IMAGE_ROOTS:
            p = root / "images" / name
            if p.exists() and p.is_file():
                ctype = "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
                self._file(p, ctype)
                return
        self._json({"ok": False, "error": "image not found", "name": name}, 404)

    def _api_latest(self) -> None:
        issue = store.latest_issue()
        if not issue:
            self._json({"ok": False, "error": "尚无日报产物"}, 404)
            return
        items = store.items_of(issue["id"])
        by_sec: dict[str, list[dict[str, Any]]] = {}
        for it in items:
            by_sec.setdefault(it["section"], []).append(it)

        headline = (by_sec.get("headline") or [{}])[0]
        briefs = [it["title"] for it in by_sec.get("brief", [])]

        self._json({
            "ok": True,
            "date": issue["header_date"],
            "title": issue["title"],
            "name": issue["title"],
            "issue": issue["issue_no"],
            "issue_no": issue["issue_no"],
            "window": issue["window"],
            "headline": headline.get("title", ""),
            "kicker": headline.get("kicker", ""),
            "briefs": briefs,
            "sourceCount": issue["source_count"],
            "layout": issue["layout"],
            "reportUrl": f"/report/{issue['header_date']}",
            "apiReportUrl": f"/api/report/{issue['header_date']}",
            "historyUrl": "/history",
            "thumbUrl": (f"/thumb/{Path(issue['png_path']).name}"
                         if issue.get("png_path") else ""),
            "htmlBytes": issue["html_bytes"],
            "createdAt": issue["created_at"],
        })

    def _api_hotlist(self) -> None:
        from urllib.parse import parse_qs, urlparse
        q = parse_qs(urlparse(self.path).query)
        date = (q.get("date") or [""])[0]
        platform = (q.get("platform") or [""])[0] or None
        if not date:
            dates = store.hotlist_dates(1)
            date = dates[0] if dates else ""
        rows = store.hotlist_of(date, platform)
        self._json({"ok": True, "date": date, "items": rows})

    # ---- 首页 = 当期报纸 ----

    def _index(self, date: str = "") -> None:
        """首页直接渲染当期报纸（不再要额外点一次）。

        ★ 2026-12-03：支持 ``?date=YYYY-MM-DD`` 翻看历史期次
          （之前无论带什么参数都只返回最新一期 → 用户以为「没更新」）。
        """
        issue = None
        if date:
            issue = store.issue_by_date(date)
        if not issue:
            issue = store.latest_issue()
        if not issue:
            self._html(
                "<!DOCTYPE html><html lang=zh-CN><head><meta charset=utf-8>"
                "<title>新闻讯息</title><style>body{font-family:'Songti SC',serif;"
                "background:#F4EFE3;color:#16130E;padding:60px;text-align:center}"
                "h1{letter-spacing:8px}</style></head><body>"
                "<h1>新闻讯息</h1><p>尚无日报产物。</p></body></html>")
            return

        html = self._report_html(issue["header_date"])
        if not html:
            self._html("<!DOCTYPE html><html lang=zh-CN><head><meta charset=utf-8>"
                       "<title>新闻讯息</title></head><body><p>本期报纸正文缺失。</p>"
                       "</body></html>")
            return

        # 给报纸插一条极简工具条（打印时隐藏）
        html = self._inject_toolbar(html, issue["header_date"],
                                    issue.get("issue_no", "") or "")
        self._html(html)

    def _with_layout_fix(self, html: str) -> str:
        """给存库的报纸快照补上「版面自适应」补丁。

        ★ 2026-12-03：报纸 HTML 是**出报时存进库的快照**，内联的 CSS 也是
        那时的版本 —— 只改 templates/a3-landscape.css 的话，已经出过的那几期
        还是老样子（工具条/纸面照样冲出视口右边界）。
        所以在**每次出页面**的时候补一份补丁，保证所有期数都自适应：
          · 工具条宽度跟着视口走（不再是写死的 1585px）
          · 纸面按视口等比缩放（CSS zoom，打印时 @media print 复位 1:1）
        补丁是纯内联 CSS+JS，放在页面自己的 <style> **之后**，优先级最高；
        下载下来的 HTML 也会自带这份补丁。
        """
        # viewport 改成跟随设备宽度。
        #   存库的快照里写的是 width=1585（纸面宽），手机上浏览器会把视口
        #   拉到 1585px，屏幕缩放就完全失效（用户看到被放大的纸面，还得手缩）。
        html = re.sub(r'<meta\s+name=["\']viewport["\']\s+content=["\']'
                      r'width=\d+,initial-scale=1["\']\s*/?>',
                      '<meta name="viewport" content="width=device-width,initial-scale=1">',
                      html, count=1)
        if "news-layout-fix" in html:
            return html
        return html.replace("</head>", LAYOUT_FIX_CSS + "</head>", 1)

    def _inject_toolbar(self, html: str, header_date: str,
                        issue_no: str = "") -> str:
        """在报纸 HTML 里插入极简工具条 + v5 氛围层。

        ★ 2026-12-03：加 ``issue_no`` + 期次下拉（翻看历史期次）。
        """
        from hub.modules.news.render import render_toolbar
        bar = render_toolbar(
            header_date,
            issue_no=issue_no,
            pdf_url=f"/pdf/{header_date}",
            download_url=f"/api/report/{header_date}",
            issues=store.list_issues(30))
        # 插在 <body> 之后、纸面之前
        idx = html.find("<body>")
        if idx < 0:
            return html
        cut = idx + len("<body>")
        head = html[:cut]
        if "/v5-tokens.css" not in head:
            # v5 令牌层（语义 + 主题）必须在 v5-core.css 之前，
            # 模块自己的 <style> 仍然最后生效，所以版式一寸不动。
            head = head.replace(
                "</head>",
                '<link rel="stylesheet" href="/v5-tokens.css?v=77">\n'
                '<link rel="stylesheet" href="/v5-themes.css?v=77">\n'
                '<link rel="stylesheet" href="/v5-core.css?v=77">\n'
                '<link rel="stylesheet" href="/v5-flat.css?v=77">\n'
                # ★ 2026-12-05 统一交互动效层 —— 必须在 v5-flat.css 之后
                '<link rel="stylesheet" href="/v5-motion.css?v=77">\n</head>', 1)
        # 给报纸加 data-module，让 L2 主题色能定位到 news
        if "data-module" not in head:
            head = head.replace("<body>", '<body data-module="news">', 1)
            # 同时挂到 <html>，让 --ui-* 语义层在根元素就解析成 news 的品牌色
            head = re.sub(r'<html([^>]*)>',
                          lambda m: '<html' + (m.group(1) if 'data-module' in m.group(1)
                               else m.group(1).rstrip() + ' data-module="news" data-theme="light"') + '>',
                          head, count=1)
        head = self._with_layout_fix(head)
        return (head + "\n" + bar + "\n"
                + V5_LAYER + "\n" + LAYOUT_FIX_JS + "\n" + html[cut:])


    # ---- 某一期报纸 ----

    def _report_page(self, key: str) -> None:
        """`/report/<date>` —— 修好原来的路径 bug。

        原实现是 `self.out_dir / path.split("/")[-1]`，文件实际叫
        `day-<date>.html`，所以直接 404。现在按报头日解析：
        - `2026-11-22`  → 当期报纸
        - `day-2026-11-22.html` → 兼容老文件名
        """
        key = key.strip()
        if not key:
            self._json({"ok": False, "error": "bad date"}, 400)
            return

        header_date = key
        if key.endswith(".html"):
            header_date = key[:-5]
        if header_date.startswith("day-"):
            header_date = header_date[4:]
        # 只接受 YYYY-MM-DD 形态
        parts = header_date.split("-")
        if len(parts) != 3 or not all(p.isdigit() for p in parts):
            self._json({"ok": False, "error": "bad date", "date": key}, 400)
            return

        html = self._report_html(header_date)
        if not html:
            self._json({"ok": False, "error": "not found", "date": header_date}, 404)
            return
        html = self._inject_toolbar(html, header_date)
        self._html(html)

    # ---- 历史期数列表页 ----

    def _history(self) -> None:
        """历史期数列表页（HTML）。

        每期显示：期号 / 报头日期 / 信源数 / 条目数 / 发布时间 / 缩略图。
        """
        issues = store.list_issues(limit=200)
        stats = store.stats()

        cards: list[str] = []
        for it in issues:
            iid = it["id"]
            hdate = it["header_date"]
            n_items = db.query_one(
                "SELECT COUNT(*) AS n FROM news_items WHERE issue_id=?", (iid,))
            n_items = int(n_items["n"]) if n_items else 0
            n_src = db.query_one(
                "SELECT COUNT(*) AS n FROM news_sources WHERE issue_id=?", (iid,))
            n_src = int(n_src["n"]) if n_src else 0

            thumb = ""
            png_path = it.get("png_path") or ""
            if png_path:
                p = Path(png_path)
                if not p.exists():
                    cand = paths.SHOTS_DIR / f"day-{hdate}-a3.png"
                    if cand.exists():
                        p = cand
                if p.exists():
                    thumb = (f'<div class="h-thumb"><img src="/thumb/{p.name}" '
                             f'alt="{hdate} 版面缩略图" loading="lazy" '
                             f'onerror="this.parentNode.style.display=\'none\';">'
                             f'</div>')

            created = (it.get("created_at") or "")[:16]
            cards.append(
                f'<a class="h-card" href="/report/{hdate}">'
                f'<div class="h-meta">'
                f'<span class="h-issue">{H.escape(it.get("issue_no") or "—")}</span>'
                f'<span class="h-date">{H.escape(hdate)}</span>'
                f'</div>'
                f'{thumb}'
                f'<div class="h-line">信源 {n_src} 个 · 条目 {n_items} 条</div>'
                f'<div class="h-foot">发布于 {H.escape(created) or "—"} · '
                f'版式 {H.escape(it.get("layout") or "a3-landscape")}</div>'
                f'</a>')

        if not cards:
            body = '<div class="h-empty">尚无历史期数。</div>'
        else:
            body = "".join(cards)

        self._html(f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>新闻讯息 · 历史期数</title>
<style>
body{{margin:0;padding:28px 20px 48px;background:#F4EFE3;color:#16130E;
 font-family:"Songti SC","STSong","PingFang SC",Georgia,serif;}}
.wrap{{max-width:1080px;margin:0 auto;}}
header{{border-top:4px solid #16130E;border-bottom:2px solid #16130E;
 padding:14px 0 12px;margin-bottom:18px;display:flex;
 align-items:baseline;justify-content:space-between;gap:16px;flex-wrap:wrap}}
h1{{margin:0;font-size:34px;letter-spacing:10px}}
.en{{font-size:11px;letter-spacing:4px;color:#8B8070;font-family:Georgia,serif}}
.sub{{font-size:12px;color:#7A7060;letter-spacing:.5px}}
a.back{{font-size:12px;color:#6B6455;text-decoration:none;
 border-bottom:1px dotted #A8503C;letter-spacing:1px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(238px,1fr));
 gap:16px}}
.h-card{{display:block;text-decoration:none;color:inherit;background:#FBF8F1;
 border:1px solid #D8CFBB;border-top:2.5px solid #16130E;padding:12px 14px 11px;
 transition:transform .12s ease,box-shadow .12s ease}}
.h-card:hover{{transform:translateY(-2px);box-shadow:0 5px 16px rgba(40,30,16,.16)}}
.h-meta{{display:flex;justify-content:space-between;align-items:baseline;
 border-bottom:1px solid #E0D9C8;padding-bottom:6px;margin-bottom:8px}}
.h-issue{{color:#A8503C;font-weight:700;font-size:13px;letter-spacing:1px}}
.h-date{{font-size:15px;font-weight:700;font-variant-numeric:tabular-nums}}
.h-thumb{{margin:0 0 8px;background:#EFE9DC;border:1px solid #E0D9C8}}
.h-thumb img{{display:block;width:100%;max-height:132px;object-fit:cover;
 object-position:top center}}
.h-line{{font-size:12px;color:#3A352C;line-height:1.6}}
.h-foot{{font-size:10.8px;color:#8B8070;margin-top:5px;letter-spacing:.3px}}
.h-empty{{padding:40px;text-align:center;color:#A9A093;border:1px dashed #C6BCA6}}
footer{{margin-top:26px;border-top:1px solid #C6BCA6;padding-top:8px;
 font-size:11px;color:#8B8070;display:flex;justify-content:space-between}}
</style></head><body><div class="wrap">
<header>
 <div>
  <h1>历史期数</h1>
  <div class="en">ARCHIVE · NEWS BRIEFING</div>
 </div>
 <div class="sub">累计 {stats["issues"]} 期 · {stats["items"]} 条目 ·
  {stats["sources"]} 来源 · 最新 {stats["latest_date"] or "—"}</div>
 <a class="back" href="/">← 回到当期报纸</a>
</header>
<div class="grid">{body}</div>
<footer><span>新闻讯息 · 历史期数</span><span>工作台新闻讯息</span></footer>
</div></body></html>""")


def main() -> None:
    ap = argparse.ArgumentParser(description="新闻讯息服务")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()

    paths.ensure_dirs()
    # 跑迁移，但**不因别的模块的迁移失败而启动不了**——
    # 新闻模块的表已建好，别人的迁移出错不该让本服务起不来。
    try:
        db.migrate(verbose=False)
    except Exception as e:              # noqa: BLE001
        print(f"[news] ⚠️  迁移未全部完成（不影响本服务）：{e}")
        if not db.table_exists("news_issues"):
            raise
    stats = store.stats()
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"[news] 监听 http://{args.host}:{args.port}")
    print(f"[news] 数据库 {db.paths.DB_FILE}")
    print(f"[news] 库存：{stats['issues']} 期 / {stats['items']} 条目 / "
          f"{stats['sources']} 来源 / {stats['hotlist']} 热榜")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[news] 已停止")


if __name__ == "__main__":
    main()
