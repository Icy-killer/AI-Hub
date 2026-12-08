"""E书与壁纸下载中心 · ★ 下载队列（后台线程）。

**队列特性**
  - 每个下载任务跑在独立后台线程，主线程只读状态
  - 实时进度 / 速度 / 大小 / 状态（queued / running / done / failed / cancelled）
  - ★ 支持**暂停 / 继续 / 取消 / 重试**
  - ★ 下载完成后立刻做**初级安全检查**（见 ``safety.py``）
  - ★ 文件名清洗 + 重名自动改名 + 大小上限（超限直接失败，不写半个文件）
  - ★ **绝不执行**下载内容

**断点续传**：用 HTTP ``Range`` 头从 ``.part`` 文件续传；
  ★ 服务器不支持 Range（返回 200 而不是 206）时自动从头重下。
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from hub.modules.ebookwall import library as LIB
from hub.modules.ebookwall import paths as P
from hub.modules.ebookwall import safety as SAFE
from hub.modules.ebookwall import sources as SRC

#: 单个分片的读大小
CHUNK = 64 * 1024

# ★ 2026-12-07 下载重试参数
#   ★ 背景：★ NASA images-assets 实测**首包偶发慢到 70+ 秒**（★ 同一 URL 连测
#   ★ 第 1 次 73.2s、第 2 次 3.0s、第 3 次 3.1s）→ ★ 原来 30s 超时直接判 failed，
#   ★ 用户看到的是「下载失败」，★ 但其实 URL 是好的。
# ⇒ ★ 改成：★ 单次超时收紧到 20s、★ 失败自动重试 3 次、★ 每次退避递增。
#   ★ ★ 断点续传（.part + Range）保留，★ 所以重试不会从头下。
DL_TIMEOUT = 20          # ★ 单次连接/读取超时（秒）
DL_RETRIES = 3           # ★ 最多尝试次数
DL_BACKOFF = 1.6         # ★ 退避基数（秒）


class DownloadTask:
    """一个下载任务。"""

    def __init__(self, item: dict[str, Any]) -> None:
        self.id = uuid.uuid4().hex[:12]
        self.item = item
        self.kind: str = item.get("kind", "epub")
        self.title: str = item.get("title", "") or "未命名"
        self.source: str = item.get("source", "")
        self.source_name: str = item.get("source_name", "")
        self.url: str = item.get("download_url", "") or item.get("url", "")
        self.license: str = item.get("license", "")
        self.license_url: str = item.get("license_url", "")
        self.thumb: str = item.get("thumb", "")
        self.page_url: str = item.get("url", "")
        self.meta: dict[str, Any] = item.get("meta") or {}

        self.status = "queued"       # queued/running/paused/done/failed/cancelled
        self.error = ""
        self.downloaded = 0
        self.total = int(item.get("size") or 0)
        self.speed = 0.0             # 字节/秒
        self.started_at = 0.0
        self.finished_at = 0.0
        self.path: str = ""
        self.safety: dict[str, Any] | None = None
        self.attempts = 0
        self.cancelled = threading.Event()
        self.paused = threading.Event()
        self.thread: threading.Thread | None = None
        self._lock = threading.Lock()

    # ---- 序列化 ----
    def to_dict(self) -> dict[str, Any]:
        elapsed = (self.finished_at or time.time()) - self.started_at \
            if self.started_at else 0.0
        pct = 0
        if self.total > 0:
            pct = min(100, int(self.downloaded * 100 / self.total))
        elif self.status == "done":
            pct = 100
        return {
            "id": self.id,
            "title": self.title,
            "kind": self.kind,
            "source": self.source,
            "source_name": self.source_name,
            "url": self.url,
            "page_url": self.page_url,
            "license": self.license,
            "license_url": self.license_url,
            "license_missing": not bool(self.license.strip()),
            "thumb": self.thumb,
            "meta": self.meta,
            "status": self.status,
            "error": self.error,
            "downloaded": self.downloaded,
            "total": self.total,
            "total_text": P.human_size(self.total) if self.total else "未知",
            "downloaded_text": P.human_size(self.downloaded),
            "speed": round(self.speed, 1),
            "speed_text": f"{P.human_size(self.speed)}/s" if self.speed else "—",
            "percent": pct,
            "elapsed": round(elapsed, 1),
            "path": self.path,
            "safety": self.safety,
            "attempts": self.attempts,
        }


# ================================================================
# 任务队列
# ================================================================
class Queue:
    """内存态下载队列（不落库 —— 重启后历史在「已下载库」里）。"""

    def __init__(self) -> None:
        self._tasks: dict[str, DownloadTask] = {}
        self._order: list[str] = []
        self._lock = threading.Lock()

    def add(self, item: dict[str, Any]) -> DownloadTask:
        task = DownloadTask(item)
        with self._lock:
            self._tasks[task.id] = task
            self._order.append(task.id)
        self.start(task.id)
        return task

    def get(self, task_id: str) -> DownloadTask | None:
        with self._lock:
            return self._tasks.get(task_id)

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            ids = list(self._order)
            tasks = [self._tasks[i] for i in ids if i in self._tasks]
        return [t.to_dict() for t in tasks]

    def remove(self, task_id: str) -> bool:
        with self._lock:
            task = self._tasks.pop(task_id, None)
            if task:
                self._order.remove(task_id)
        if task and task.thread and task.thread.is_alive():
            task.cancelled.set()
        return task is not None

    # ---- 控制 ----
    def start(self, task_id: str) -> bool:
        task = self.get(task_id)
        if not task:
            return False
        if task.thread and task.thread.is_alive():
            return False
        task.cancelled.clear()
        task.paused.clear()
        task.status = "running"
        task.error = ""
        task.attempts += 1
        task.started_at = time.time()
        t = threading.Thread(target=self._run, args=(task,), daemon=True,
                            name=f"dl-{task.id}")
        task.thread = t
        t.start()
        return True

    def pause(self, task_id: str) -> bool:
        task = self.get(task_id)
        if not task or task.status != "running":
            return False
        task.paused.set()
        task.status = "paused"
        return True

    def resume(self, task_id: str) -> bool:
        task = self.get(task_id)
        if not task or task.status != "paused":
            return False
        task.paused.clear()
        task.status = "running"
        return True

    def cancel(self, task_id: str) -> bool:
        task = self.get(task_id)
        if not task:
            return False
        if task.status in ("done", "failed", "cancelled"):
            return False
        task.cancelled.set()
        task.paused.clear()
        task.status = "cancelled"
        task.error = "用户取消"
        # 清掉半成品
        try:
            if task.path:
                part = Path(task.path + ".part")
                if part.is_file():
                    part.unlink()
        except OSError:
            pass
        return True

    def retry(self, task_id: str) -> bool:
        task = self.get(task_id)
        if not task:
            return False
        if task.status == "running":
            return False
        task.downloaded = 0
        task.error = ""
        return self.start(task_id)

    # ---- 主循环 ----
    def _run(self, task: DownloadTask) -> None:
        try:
            self._download(task)
        except Exception as e:      # noqa: BLE001
            task.status = "failed"
            task.error = f"{type(e).__name__}: {e}"
            task.finished_at = time.time()
            try:
                if task.path:
                    part = Path(task.path + ".part")
                    if part.is_file():
                        part.unlink()
            except OSError:
                pass

    def _resolve_url(self, task: DownloadTask) -> tuple[str, str]:
        """★ Standard Ebooks 需要两步（令牌）。"""
        if task.meta.get("se_kind") == "standard_ebooks":
            url, err = SRC.se_resolve_download(task.url)
            if err:
                raise RuntimeError(err)
            return url, ""
        return task.url, ""

    def _pick_ext(self, task: DownloadTask, url: str) -> str:
        """★ 按类型与 URL 猜文件扩展名（没扩展名时用默认的）。"""
        import os
        base = os.path.basename(urllib.parse.urlparse(url).path)
        _, ext = os.path.splitext(base)
        ext = ext.lower()
        # ★ 有些站点的下载 URL 带查询串后缀（如 .mp3?token=）—— 取不到就按类型兜底
        if ext and len(ext) <= 6 and ext[1:].isalnum():
            return ext
        kind = (task.kind or "").lower()
        return {
            "epub": ".epub", "ebook": ".epub", "image": ".jpg",
            "document": ".pdf", "software": ".zip", "game": ".zip",
            "music": ".mp3",
        }.get(kind, ".bin")

    def _download(self, task: DownloadTask) -> None:
        url, err = self._resolve_url(task)
        if err:
            raise RuntimeError(err)
        if not url:
            raise RuntimeError("没有可下载的地址")

        # 目标路径（清洗 + 唯一化）
        directory = P.target_dir(task.kind)
        P.ensure_dirs()
        base = P.safe_filename(task.title, fallback="download")
        if not Path(base).suffix:
            base += self._pick_ext(task, url)
        target = P.unique_path(directory, base)
        part = target.with_suffix(target.suffix + ".part")
        task.path = str(target)

        limit = P.max_bytes_for(task.kind)
        headers = {"User-Agent": SRC._UA}
        # ★ 2026-12-07：★ 某些源（ccMixter 等）**有防盗链** ——
        #   �� Referer 就 403。⇒ 按来源补 Referer。
        referer = SRC._referer_for(url)
        if referer:
            headers["Referer"] = referer
        start_at = part.stat().st_size if part.is_file() else 0
        if start_at > 0:
            headers["Range"] = f"bytes={start_at}-"

        req = urllib.request.Request(url, headers=headers)
        # ★ 2026-12-07：★ 包一层重试（★ 单次超时收紧 + 退避）
        #   ★ 为什么要重试：★ 见 DL_RETRIES 注释 —— 同一 URL 首包可能慢到 70s。
        last_err: Exception | None = None
        r = None
        for attempt in range(1, DL_RETRIES + 1):
            try:
                r = urllib.request.urlopen(req, timeout=DL_TIMEOUT,
                                           context=SRC._SSL_CTX)
                break
            except urllib.error.HTTPError as e:
                # ★ 4xx/5xx 不重试（★ 4xx 是地址错了，★ 重试也没用）
                if e.code < 500:
                    raise RuntimeError(f"HTTP {e.code}") from e
                last_err = e
            except (urllib.error.URLError, OSError) as e:
                last_err = e
            if attempt < DL_RETRIES:
                if task.cancelled.is_set():
                    raise RuntimeError("已取消")
                # ★ 退避 + 保留 .part（★ 下次走 Range 续传）
                time.sleep(DL_BACKOFF * attempt)
        if r is None:
            raise RuntimeError(
                f"网络错误：{getattr(last_err, 'reason', last_err)}"
                f"（已重试 {DL_RETRIES} 次）") from last_err
        try:
            with r:
                code = r.status
                # ★ 服务器不支持 Range → 从头重下
                if start_at > 0 and code != 206:
                    start_at = 0
                    if part.is_file():
                        part.unlink()
                cr = r.headers.get("Content-Range")
                if cr and "/" in cr:
                    try:
                        task.total = int(cr.split("/")[-1])
                    except ValueError:
                        pass
                cl = r.headers.get("Content-Length")
                if cl and cl.isdigit():
                    task.total = int(cl)
                mode = "ab" if start_at > 0 else "wb"
                task.downloaded = start_at
                last_t = time.time()
                last_b = task.downloaded
                with part.open(mode) as f:
                    while True:
                        if task.cancelled.is_set():
                            raise RuntimeError("已取消")
                        # ★ 暂停：等用户继续
                        while task.paused.is_set() and not task.cancelled.is_set():
                            time.sleep(0.25)
                        chunk = r.read(CHUNK)
                        if not chunk:
                            break
                        f.write(chunk)
                        task.downloaded += len(chunk)
                        now = time.time()
                        if now - last_t >= 0.6:
                            task.speed = (task.downloaded - last_b) / (now - last_t)
                            last_t, last_b = now, task.downloaded
                        # ★ 大小上限 —— 立刻停，不写超限文件
                        if task.downloaded > limit:
                            raise RuntimeError(
                                f"超出大小上限（{P.human_size(task.downloaded)} > "
                                f"{P.human_size(limit)}），已中止")
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"HTTP {e.code}") from e
        except urllib.error.URLError as e:
            raise RuntimeError(f"网络错误：{e.reason}") from e

        if not part.is_file() or part.stat().st_size == 0:
            raise RuntimeError("下载得到空文件")

        # ★ 改名成正式文件
        if target.exists():
            target = P.unique_path(directory, target.name)
            task.path = str(target)
        part.rename(target)
        task.total = task.total or target.stat().st_size
        task.downloaded = target.stat().st_size
        task.speed = 0.0
        task.status = "done"
        task.finished_at = time.time()

        # ★★★ 2026-12-07 修：★ 写 .meta.json 侧车（★ 来源 / 许可 / 作者 / 页面地址）
        #   ★ 之前**从来没写过** → ★ 书库（library_with_safety）只能从侧车读来源，
        #   ★ 于是列表里 license/source/page_url 全空，
        #   ★ 安全检查还会误判「缺少许可信息 —— 无法确认使用授权范围」。
        #   ★ 下载时明明带着 NASA 的公有领域许可，★ 却在书库里丢了。
        LIB.write_meta(target, {
            "title": task.title,
            "kind": task.kind,
            "source": task.source,
            "source_name": task.source_name,
            "license": task.license,
            "license_url": task.license_url,
            "page_url": task.page_url,
            "thumb": task.thumb,
            "meta": task.meta or {},
            "downloaded_at": time.time(),
            "size": task.downloaded,
        })

        # ★ 立刻做初级安全检查
        try:
            task.safety = SAFE.assess_file(
                target, kind=task.kind, license_info=task.license)
        except Exception as e:      # noqa: BLE001
            task.safety = {
                "level": SAFE.LEVEL_NOTICE,
                "score": 0,
                "reasons": [(SAFE.LEVEL_NOTICE, f"安全检查失败：{e}")],
                "checks": {}, "size": task.downloaded, "magic": "unknown",
                "scanners": [], "scanner_note": "安全检查异常，未能完成",
                "path": str(target), "name": target.name, "kind": task.kind,
            }


QUEUE = Queue()
