"""下载中心 · 服务入口。

端口 8928。★ **模块 id 仍是 ``ebookwall``、端口仍是 8928** —— 只是**显示名**
改成了「下载中心」（改名会断链，不改）。

**五块内容**
----------
1. **搜索 / 浏览** —— ★ 6 类资源（图片壁纸 / 电纸书 / 资料文件 / 软件 / 游戏 /
   音乐），来自**公开源 + 搜索引擎目录**。★ 每条结果都带**许可信息**与
   **来源性质标记**。
2. **下载队列** —— 后台线程下载，实时进度 / 速度 / 状态，可暂停 / 取消 / 重试。
3. **已下载库** —— 缩略图网格 + ★ 初级安全评级 + EPUB 目录预览。
4. **来源与引擎目录** —— ★ 81 条源 / 搜索引擎，每条带**性质 / 需 key /
   可直连 / 本机实测状态**。
5. **环境** —— 各源是否可用、是否需要 API key、限流与配额提示。

★★ 诚实性红线（全部守得住）：
   - ★ **不伪装合法性** —— 未经授权的来源在界面上就标「未经授权」
   - ★ **不破解 DRM** —— 不提供任何 DRM 破解工具 / 教程 / 指引
   - ★ **不投递恶意文件** —— 下载后走静态初检（★ **只是静态初检，不是杀毒结果**）
   - ★ **不自动下载** —— 全部要用户点；三层确认机制不可绕过
   - ★ **需要 API key 的源如实标注**并给申请链接，绝不假装可用
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from hub.modules.ebookwall import directory as DIR
from hub.modules.ebookwall import downloader as DL
from hub.modules.ebookwall import extra_sources as EX
from hub.modules.ebookwall import library as LIB
from hub.modules.ebookwall import paths as P
from hub.modules.ebookwall import safety as SAFE
from hub.modules.ebookwall import sources as SRC

APP_NAME = "下载中心"
VERSION = "v2.0"

HERE = Path(__file__).resolve().parent
WEB_DIR = HERE / "web"

app = FastAPI(title=APP_NAME, version=VERSION)


# ================================================================
# 健康检查
# ================================================================
@app.get("/health")
def health() -> dict[str, Any]:
    """工作台探活。"""
    return {
        "ok": True,
        "app": APP_NAME,
        "version": VERSION,
        "port": P.DEFAULT_PORT,
        "data_dir": str(P.data_dir()),
    }


@app.get("/")
def index() -> Any:
    """前端首页。"""
    f = WEB_DIR / "index.html"
    if not f.is_file():
        return HTMLResponse("<h1>前端文件缺失</h1>", status_code=500)
    return FileResponse(str(f))


# ================================================================
# 搜索 / 浏览
# ================================================================
@app.get("/api/search")
def api_search(q: str = Query("", description="关键词（★ 浏览模式可空）"),
               kind: str = Query("epub", description="epub / image / document / software / game / music"),
               sources: str = Query("", description="来源 id，逗号分隔"),
               browse: bool = Query(False, description="★ 浏览模式（允许空关键词）"),
               limit: int = Query(40, ge=1, le=100),
               size: str = Query("", description="尺寸档位 id"),
               category: str = Query("", description="类别 id"),
               sort: str = Query("", description="排序 id"),
               platform: str = Query("", description="平台 id"),
               genre: str = Query("", description="流派 id"),
               license: str = Query("", description="授权 id"),
               format: str = Query("", description="格式 id"),
               language: str = Query("", description="语言 id"),
               color: str = Query("", description="颜色 id"),
               aspect: str = Query("", description="★ 比例：landscape / portrait / square")) -> dict[str, Any]:
    """跨来源搜索 / 浏览。★ 不可达的源会如实出现在 ``errors`` 里。"""
    src_list = [s.strip() for s in sources.split(",") if s.strip()]
    # ★ 筛选维度的键名 —— ★ 与 ``extra_sources.filter_items`` 保持一致
    filters = {
        "size_id": size, "category_id": category, "sort_id": sort,
        "platform_id": platform, "genre_id": genre, "license_id": license,
        "format_id": format, "language_id": language, "color": color,
        "aspect": aspect,
    }
    filters = {k: v for k, v in filters.items() if v}
    return SRC.search(q, kind=kind, sources=src_list or None, limit=limit,
                      browse=browse, filters=filters or None)


@app.get("/api/filters")
def api_filters(kind: str = Query("image", description="资源类型")) -> dict[str, Any]:
    """★ 各类资源的**筛选维度**（尺寸 / 类别 / 平台 / 流派 / 授权 / 格式 / 语言）。"""
    k = SRC._resolve_kind(kind)
    return {"kind": k, "filters": EX.filters_for(k),
            "kinds": [{"id": kk, "label": DIR.KIND_LABELS.get(kk, kk)}
                      for kk in DIR.KINDS]}


# ================================================================
# ★ 网盘资源（★ 用户提供的 mac-gm.com）
# ================================================================
@app.get("/api/netdisk")
def api_netdisk(q: str = Query("", description="关键词"),
                 category: str = Query("", description="站点分类 id"),
                 limit: int = Query(40, ge=1, le=200),
                 login: bool = Query(False, description="★ 顺便查登录状态")) -> dict[str, Any]:
    """★ 网盘资源搜索（★ 走本地目录缓存，★ 不打站点）。

    ★ 目录缓存由 ``tools/macgm_crawl.py`` 生成（★ 站点是 JS 渲染的）。
    """
    from hub.modules.ebookwall import netdisk as ND
    rows, err = ND.search(q, limit=limit, category=category)
    items = ND.to_items(rows)
    out: dict[str, Any] = {
        "items": items,
        "total": len(items),
        "query": q,
        "errors": ([err] if err else []),
        "catalog": ND.catalog_info(),
    }
    if login:
        out["login"] = ND.login_state()
    return out


@app.get("/api/netdisk/resolve")
def api_netdisk_resolve(url: str = Query(..., description="详情页 URL")) -> dict[str, Any]:
    """★ 取某个条目的**网盘直链 + 提取码**。

    ★ ★ 走的是浏览器会话（★ 站点对直接 HTTP 会拒连），
    ★ 所以这个接口**比较慢**（★ 要过验证码），★ 而且**有 1 天缓存**。
    """
    from hub.modules.ebookwall import netdisk as ND
    item = {"url": url, "href": url.replace(ND.BASE, "").lstrip("/")}
    pan, err = ND.resolve_pan(item)
    if err:
        raise HTTPException(status_code=400, detail=err)
    return {"ok": True, "pan": pan}


@app.get("/api/netdisk/login")
def api_netdisk_login() -> dict[str, Any]:
    """★ 看网盘源的登录状态（★ UI 上显示「已登录 / 未登录 / 没配账号」）。"""
    from hub.modules.ebookwall import netdisk as ND
    return ND.login_state()


# ================================================================
# ★ mac-gm 账号 / 目录设置（★ 工作台设置项）
# ================================================================
@app.get("/api/macgm/account")
def api_macgm_account() -> dict[str, Any]:
    """★ mac-gm 账号状态（★ ★ **绝不回显明文密码** · ★ 只回显掩码）。"""
    from hub.modules.ebookwall import macgm_settings as MS
    return MS.account_info()


@app.post("/api/macgm/account")
def api_macgm_account_save(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """★ 保存 mac-gm 账号（★ ★ 密码**只写** data/.env · ★ **不回显**）。"""
    from hub.modules.ebookwall import macgm_settings as MS
    try:
        info = MS.save_account(str(payload.get("user") or ""),
                               str(payload.get("password") or ""))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "account": info}


@app.post("/api/macgm/relogin")
def api_macgm_relogin() -> dict[str, Any]:
    """★ 「重新登录」（★ 走浏览器 + 验证码 OCR）。"""
    from hub.modules.ebookwall import macgm_settings as MS
    return MS.relogin()


@app.get("/api/macgm/catalog")
def api_macgm_catalog() -> dict[str, Any]:
    """★ 目录状态（★ 条数 / 分类数 / 爬取时间 / 补漏进度）。"""
    from hub.modules.ebookwall import macgm_settings as MS
    return MS.catalog_status()


@app.post("/api/macgm/crawl")
def api_macgm_crawl(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """★ 「重新爬取」（★ ★ 后台跑 · ★ 不阻塞）。"""
    from hub.modules.ebookwall import macgm_settings as MS
    mode = str(payload.get("mode") or "all")
    try:
        return MS.start_crawl(mode=mode,
                              delay=float(payload.get("delay") or 2.5),
                              pages=int(payload.get("pages") or 0))
    except Exception as e:      # noqa: BLE001
        raise HTTPException(status_code=500,
                            detail=f"★ 启动爬虫失败：{type(e).__name__}: {e}")


@app.get("/api/macgm/crawl/progress")
def api_macgm_crawl_progress() -> dict[str, Any]:
    """★ 爬取进度（★ UI 轮询）。"""
    from hub.modules.ebookwall import macgm_settings as MS
    return MS.crawl_progress()


@app.post("/api/macgm/catalog/build")
def api_macgm_catalog_build() -> dict[str, Any]:
    """★ 把 JSONL 转成最终 catalog（★ 爬完手动点一次也行）。"""
    from hub.modules.ebookwall import macgm_settings as MS
    try:
        return {"ok": True, "result": MS.build_catalog()}
    except Exception as e:      # noqa: BLE001
        raise HTTPException(status_code=500,
                            detail=f"★ 生成目录失败：{type(e).__name__}: {e}")


@app.get("/api/reverse-search")
def api_reverse_search(image_url: str = Query(..., description="★ 要搜的图片 URL"),
                       keyword: str = Query("", description="★ 附带关键词")) \
        -> dict[str, Any]:
    """★ **以图搜图**（★ 用户点名要「找更多的方式」）。

    ★ 走各引擎的**公开入口**（★ 不需要 key）：
      - ★ 本机实测可达：★ Bing 视觉搜索 · ★ Yandex 图片
      - ★ 本机被线路层重置（★ 换网络环境即可用）：★ Google Lens ·
        IQDB · ASCII2D · SauceNAO · TinEye
    ★ 返回的是**搜索入口链接**（★ 不代下载、不托管图片）。
    """
    from hub.modules.ebookwall import new_sources as NS
    items, err = NS.reverse_search(image_url, keyword)
    return {
        "items": items,
        "total": len(items),
        "query": {"image_url": image_url, "keyword": keyword},
        "errors": ([err] if err else []),
        "engines": [{"id": sid, "name": name, "note": note}
                    for sid, name, _u, note in NS.REVERSE_SEARCH_ENGINES],
    }


@app.get("/api/directory")
def api_directory(kind: str = Query("", description="资源类型，空 = 全部"),
                  nature: str = Query("", description="性质，空 = 全部"),
                  status: str = Query("", description="本机实测状态，空 = 全部"),
                  q: str = Query("", description="关键词过滤")) -> dict[str, Any]:
    """★ 来源与搜索引擎总目录（81 条）。

    每条带：名称 / 类型 / 官网 URL / **是否需要 key** / **能否直连下载** /
    **本机实测状态** / **来源性质**。
    """
    entries = DIR.all_entries()
    if kind:
        k = SRC._resolve_kind(kind)
        entries = [e for e in entries if e["kind"] == k]
    if nature:
        entries = [e for e in entries if e["nature"] == nature]
    if status:
        entries = [e for e in entries if e["status"] == status]
    if q:
        ql = q.strip().lower()
        entries = [e for e in entries
                   if ql in e["name"].lower() or ql in (e.get("note") or "").lower()
                   or ql in " ".join(e.get("tags") or []).lower()]
    return {
        "entries": entries,
        "total": len(entries),
        "stats": DIR.stats(),
        "kinds": [{"id": kk, "label": DIR.KIND_LABELS.get(kk, kk)} for kk in DIR.KINDS],
        "natures": [{"id": nid, "label": lbl}
                    for nid, (lbl, _c) in DIR.NATURE_LABELS.items()],
        "red_lines": [{"title": t, "detail": d} for t, d in DIR.RED_LINES],
    }


@app.get("/api/sources")
def api_sources() -> dict[str, Any]:
    """各来源的状态（是否可用 / 是否需要 key / 限流说明）。"""
    return {
        "sources": SRC.source_status(),
        "limits": {
            "epub_max_mb": P.MAX_EPUB_MB,
            "image_max_mb": P.MAX_IMAGE_MB,
            "zip_bomb_ratio": P.ZIP_BOMB_RATIO,
            "zip_max_uncompressed_mb": P.ZIP_MAX_UNCOMPRESSED_MB,
            "zip_max_entries": P.ZIP_MAX_ENTRIES,
        },
        "scanners": SAFE.external_scanners(),
        "scanner_note": (
            "本模块只做**静态检查**（magic bytes / 压缩炸弹 / 路径穿越 / "
            "脚本条目 / 超大文件 / 许可缺失），"
            + ("环境里有 " + ", ".join(SAFE.external_scanners())
               + "，但本模块未调用外部扫描器 —— 结果仍属初级判断。"
               if SAFE.external_scanners()
               else "环境里没有 clamav / yara —— **这不是杀毒结果**。")
        ),
        "data_dir": str(P.data_dir()),
        "directory_total": DIR.stats()["total"],
    }


# ================================================================
# 下载队列
# ================================================================
@app.get("/api/downloads")
def api_downloads() -> dict[str, Any]:
    """下载队列快照。"""
    return {"tasks": DL.QUEUE.list()}


@app.post("/api/downloads")
def api_add_download(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """加入下载队列。请求体就是一条搜索结果（含 ``download_url``）。"""
    url = str(payload.get("download_url") or payload.get("url") or "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="缺少 download_url")
    # ★ 只允许 http/https
    if not url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="只支持 http/https 地址")
    item = {
        "id": payload.get("id", ""),
        "source": payload.get("source", ""),
        "source_name": payload.get("source_name", ""),
        "kind": payload.get("kind", "epub"),
        "title": payload.get("title") or "未命名",
        "authors": payload.get("authors", ""),
        "language": payload.get("language", ""),
        "url": payload.get("url", ""),
        "license": payload.get("license", ""),
        "license_url": payload.get("license_url", ""),
        "thumb": payload.get("thumb", ""),
        "download_url": url,
        "size": payload.get("size", 0),
        "meta": payload.get("meta") or {},
    }
    task = DL.QUEUE.add(item)
    return {"ok": True, "task": task.to_dict()}


@app.post("/api/downloads/{task_id}/{action}")
def api_download_action(task_id: str, action: str) -> dict[str, Any]:
    """队列操作：``pause`` / ``resume`` / ``cancel`` / ``retry``。"""
    fn = {"pause": DL.QUEUE.pause, "resume": DL.QUEUE.resume,
          "cancel": DL.QUEUE.cancel, "retry": DL.QUEUE.retry}.get(action)
    if not fn:
        raise HTTPException(status_code=400, detail=f"未知操作：{action}")
    if not DL.QUEUE.get(task_id):
        raise HTTPException(status_code=404, detail="任务不存在")
    ok = fn(task_id)
    task = DL.QUEUE.get(task_id)
    return {"ok": ok, "task": task.to_dict() if task else None}


@app.post("/api/downloads/{task_id}/remove")
def api_download_remove(task_id: str) -> dict[str, Any]:
    """把任务从队列里移除（不动已下载的文件）。"""
    if not DL.QUEUE.remove(task_id):
        raise HTTPException(status_code=404, detail="任务不存在")
    return {"ok": True}


# ================================================================
# 已下载库
# ================================================================
@app.get("/api/library")
def api_library() -> dict[str, Any]:
    """已下载库 + 安全评级。"""
    items = LIB.library_with_safety()
    by_kind: dict[str, int] = {}
    for it in items:
        by_kind[it["kind"]] = by_kind.get(it["kind"], 0) + 1
    return {
        "items": items,
        "total": len(items),
        "epub_count": sum(1 for i in items if i["kind"] == "epub"),
        "image_count": sum(1 for i in items if i["kind"] == "image"),
        "document_count": by_kind.get("document", 0),
        "software_count": by_kind.get("software", 0),
        "game_count": by_kind.get("game", 0),
        "music_count": by_kind.get("music", 0),
        "by_kind": by_kind,
        "data_dir": str(P.data_dir()),
        "epub_dir": str(P.epub_dir()),
        "image_dir": str(P.image_dir()),
    }


@app.get("/api/library/epub-toc")
def api_epub_toc(path: str = Query(..., description="EPUB 绝对路径")) -> dict[str, Any]:
    """★ EPUB 目录预览（解析 OPF / spine / nav / ncx）。"""
    p = Path(path).expanduser()
    try:
        p.resolve().relative_to(P.data_dir().resolve())
    except (ValueError, OSError):
        raise HTTPException(status_code=400, detail="只能读取 ebookwall 数据目录下的文件")
    if not p.is_file():
        raise HTTPException(status_code=404, detail="文件不存在")
    return LIB.parse_epub(p)


@app.post("/api/library/delete")
def api_library_delete(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """从库里删除一个文件。"""
    path = str(payload.get("path") or "")
    if not path:
        raise HTTPException(status_code=400, detail="缺少 path")
    ok, err = LIB.delete_item(path)
    if not ok:
        raise HTTPException(status_code=400, detail=err)
    return {"ok": True}


@app.post("/api/library/reveal")
def api_library_reveal(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """在文件管理器里打开所在文件夹。"""
    path = str(payload.get("path") or "")
    if not path:
        raise HTTPException(status_code=400, detail="缺少 path")
    ok, info = LIB.reveal_folder(path)
    if not ok:
        raise HTTPException(status_code=400, detail=info)
    return {"ok": True, "folder": info}


# ================================================================
# 安全检查（可对任意文件单独跑一次）
# ================================================================
@app.post("/api/safety/check")
def api_safety_check(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """对一个已下载文件重新跑一次初级安全检查。"""
    path = str(payload.get("path") or "")
    if not path:
        raise HTTPException(status_code=400, detail="缺少 path")
    p = Path(path).expanduser()
    try:
        p.resolve().relative_to(P.data_dir().resolve())
    except (ValueError, OSError):
        raise HTTPException(status_code=400, detail="只能检查 ebookwall 数据目录下的文件")
    if not p.is_file():
        raise HTTPException(status_code=404, detail="文件不存在")
    kind = str(payload.get("kind") or ("epub" if p.suffix.lower() == ".epub"
                                       else "image"))
    lic = str(payload.get("license") or "")
    return SAFE.assess_file(p, kind=kind, license_info=lic)


@app.post("/api/safety/preview")
def api_safety_preview(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """★ 下载**前**的预判（只看来源声明）。"""
    kind = str(payload.get("kind") or "epub")
    return SAFE.assess_preview(
        str(payload.get("magic") or ""), kind=kind,
        size=int(payload.get("size") or 0),
        license_info=str(payload.get("license") or ""))


# ================================================================
# 静态资源
# ================================================================
@app.get("/v5-{name}.js")
@app.get("/v5-{name}.css")
def shared_asset(name: str, request: Request) -> Any:
    """共享层资源（图标 / 主题 / 令牌）。★ 只允许纯文件名，防目录穿越。"""
    if "/" in name or "\\" in name or name.startswith("."):
        raise HTTPException(status_code=404, detail="共享资源不存在")
    raw_path = request.url.path
    suffix = ".js" if raw_path.endswith(".js") else ".css"
    fname = f"v5-{name}{suffix}"
    src = WEB_DIR / fname
    if src.is_file():
        return FileResponse(str(src))
    raise HTTPException(status_code=404, detail=f"共享资源不存在：{fname}")


if WEB_DIR.is_dir():
    # ★ mount 必须放在所有 API 路由之后
    app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")


# ================================================================
# 入口
# ================================================================
def main() -> None:
    ap = argparse.ArgumentParser(description="E书与壁纸下载中心服务")
    ap.add_argument("--port", type=int, default=P.DEFAULT_PORT)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()

    import uvicorn
    P.ensure_dirs()
    print("=" * 62)
    print(f"  {APP_NAME} · 本地服务已启动")
    print(f"  本机访问:    http://{args.host}:{args.port}")
    print(f"  保存目录:    {P.data_dir()}")
    print(f"  大小上限:    EPUB {P.MAX_EPUB_MB}MB / 图片 {P.MAX_IMAGE_MB}MB")
    print(f"  安全检查:    静态检查（magic bytes / 压缩炸弹 / 路径穿越 / "
          f"脚本条目 / 超大文件）")
    print(f"  外部扫描器:  {', '.join(SAFE.external_scanners()) or '无（仅静态检查）'}")
    print("=" * 62)
    sys.stdout.flush()
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
