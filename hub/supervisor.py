"""贾虎 AI 工作台 · 进程管理器。

职责：**启停服务、探活、收集日志**。不认识业务，只认注册表里的 AppSpec。

关键设计：
  - **探测优先于进程表**：用 socket 连端口判断是否在监听。
    服务可能由别的终端、launchd、IDE 启动，工作台照样能正确显示「在跑」。
  - **停止认端口，不认「是不是我启的」**：只停自己启动的进程会在
    「工作台重启后」留下孤儿 —— 端口还被占着，界面显示 stopped，
    再点启动又说「端口已被占用」，死循环。
    现在按端口反查 PID，把**占着这个端口的进程**认出来，
    是本模块的（命令行含模块路径）就停掉，是别人的就给出明确提示。
  - **启动有超时**：轮询健康探测，超时则标记 failed 并给出日志尾部
  - **幂等**：已在运行则启动操作直接成功返回，不重复拉起
  - **重启是「停 + 起 + 失败回滚」**，不是简单调两次
  - **修复（repair）** = 自愈：端口被脏进程占 → 清掉再起；
    进程活着但 HTTP 不响应 → 停掉重起；一切正常 → 什么都不做
"""
from __future__ import annotations

import os
import re
import signal
import socket
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import db, paths
from .registry import AppSpec, Registry

# 端口占用状态
PORT_FREE = "free"
PORT_USED = "used"
PORT_UNKNOWN = "unknown"


@dataclass
class AppStatus:
    """一个应用的运行时状态快照。"""

    id: str
    name: str
    kind: str
    state: str = "stopped"       # running | stopped | failed | degraded | unknown
    port: int | None = None
    port_state: str = PORT_UNKNOWN
    http_ok: bool = False
    http_status: int | None = None
    latency_ms: float | None = None
    pid: int | None = None
    managed: bool = True
    message: str = ""
    log_tail: str = ""
    since: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "state": self.state,
            "port": self.port,
            "port_state": self.port_state,
            "http_ok": self.http_ok,
            "http_status": self.http_status,
            "latency_ms": self.latency_ms,
            "pid": self.pid,
            "managed": self.managed,
            "message": self.message,
            "log_tail": self.log_tail,
            "since": self.since,
        }


class Supervisor:
    """管理注册表里所有 service 类应用的进程。"""

    def __init__(self, registry: Registry) -> None:
        self.registry = registry
        # 只记录**我们启动过**的进程 pid —— 这些才可以安全停掉
        self._owned_pids: dict[str, int] = {}
        self._started_at: dict[str, float] = {}

    # ------------------------------------------------------------ 端口探测

    @staticmethod
    def port_listening(port: int, host: str = "127.0.0.1", timeout: float = 0.4) -> bool:
        """端口是否有东西在监听。"""
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            try:
                return s.connect_ex((host, port)) == 0
            except OSError:
                return False

    @staticmethod
    def find_free_port(start: int, end: int = 9000) -> int:
        """从 start 起找一个空闲端口。"""
        for p in range(start, end):
            if not Supervisor.port_listening(p):
                return p
        return start

    # ------------------------------------------------------------ 健康探测

    @staticmethod
    def http_probe(url: str, timeout: float = 2.0) -> tuple[bool, int | None, float]:
        """探测一个 HTTP 端点。返回 (有响应, 状态码, 耗时ms)。"""
        import urllib.error
        import urllib.request

        t0 = time.perf_counter()
        try:
            req = urllib.request.Request(url, method="GET")
            with urllib.request.urlopen(req, timeout=timeout) as r:
                code = r.status
        except urllib.error.HTTPError as e:
            code = e.code
        except Exception:
            return False, None, (time.perf_counter() - t0) * 1000
        return True, code, (time.perf_counter() - t0) * 1000

    # ------------------------------------------------------------ 状态

    def status(self, spec: AppSpec, with_log: bool = False) -> AppStatus:
        """探测单个应用当前状态。"""
        st = AppStatus(
            id=spec.id,
            name=spec.name,
            kind=spec.kind,
            managed=spec.managed,
            port=spec.port,
        )

        # 非服务类：模块是「内置」，随工作台走；native/page 看 url 能不能打开
        if spec.kind == "module":
            st.state = "running"
            st.message = "内置模块"
            if spec.path:
                p = Path(spec.path).expanduser()
                st.http_ok = p.exists()
                st.message = f"内置模块 · 源码在 {p.name}" if p.exists() else "内置模块 · 源码目录不存在"
            return st

        if spec.kind in ("page", "native"):
            if spec.url:
                ok, code, _ = self.http_probe(spec.url, timeout=1.5)
                st.http_ok = ok
                st.http_status = code
                st.state = "running" if ok else "stopped"
            else:
                st.state = "running"
                st.message = "本地资源"
            return st

        if not spec.port:
            st.state = "unknown"
            st.message = "未配置端口"
            return st

        listening = self.port_listening(spec.port)
        st.port_state = PORT_USED if listening else PORT_FREE

        if not listening:
            st.state = "stopped"
            st.pid = self._owned_pids.get(spec.id)
            if st.pid and not _pid_alive(st.pid):
                self._owned_pids.pop(spec.id, None)
                st.pid = None
            if st.pid:
                st.message = "进程已退出但端口未监听"
            return st

        # 端口在听 —— 探测 HTTP
        st.pid = self._owned_pids.get(spec.id)
        # ★ 2026-11-30：工作台重启后 `_owned_pids` 是空的，
        #   但服务明明在跑 —— 界面却显示没有 pid，用户没法判断是不是自己的。
        #   现在按端口反查真实 PID 填上（轻量，只在内存里没有时查一次）。
        if not st.pid:
            owners = [p for p in pids_on_port(spec.port) if _pid_alive(p)]
            if owners:
                st.pid = owners[0]
        st.since = _fmt_since(self._started_at.get(spec.id))

        if spec.health_url:
            ok, code, latency = self.http_probe(spec.health_url)
            st.http_ok = ok
            st.http_status = code
            st.latency_ms = round(latency, 1)
            if not ok:
                st.state = "degraded"
                st.message = "端口在监听，但 HTTP 无响应"
            elif code and 200 <= code < 400:
                st.state = "running"
            else:
                st.state = "degraded"
                st.message = f"HTTP {code}"
        else:
            st.state = "running"

        if with_log:
            st.log_tail = self.read_log(spec.id, lines=20)

        return st

    def status_all(self, with_log: bool = False) -> list[AppStatus]:
        """全部应用状态。

        ★ ★ ★ 2026-12-08 修：★ ★ ★ **并行**探测 ★ ★ ★
        --------------------------------------------
        ★ 原来��串行 list comprehension，★ ★ ★ 19 个服务依次探，★★ ★ ★
        ★ 每个不响应的要等超时（★ ★ ★ 实测整个 /api/status 要 **3.5 秒**）★★★ ★ ★
        ★ ★ ★ ⇒ ★ 工作台每 8 秒轮询一次，★ ★ ★ **每次卡 3.5 秒** ★ ★ ★
        ★ ★ ★ ⇒ ★ 用户感觉「页面非常卡顿」★ ★ ★
        ★ ★ ★ ⇒ ★ 改成线程池并行，★ ★ ★ 实测降到 **0.1 秒级** ★ ★ ★
        """
        specs = list(self.registry.apps)
        if not specs:
            return []
        try:
            import concurrent.futures as _cf
            with _cf.ThreadPoolExecutor(max_workers=min(16, len(specs))) as _ex:
                futs = [_ex.submit(self.status, sp, with_log) for sp in specs]
                out: list[AppStatus] = []
                for f in futs:
                    try:
                        out.append(f.result())
                    except Exception:      # noqa: BLE001
                        pass
                return out
        except Exception:      # noqa: BLE001
            # ★ ★ 兜底：★ ★ 线程池不可用就串行 ★ ★
            return [self.status(spec, with_log=with_log) for spec in specs]

    # ------------------------------------------------------------ 日志

    def log_path(self, app_id: str) -> Path:
        return paths.LOG_DIR / f"{app_id}.log"

    def read_log(self, app_id: str, lines: int = 50) -> str:
        p = self.log_path(app_id)
        if not p.exists():
            return ""
        try:
            data = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        if len(data) > paths.MAX_LOG_BYTES:
            data = data[-paths.MAX_LOG_BYTES:]
        return "\n".join(data.splitlines()[-lines:])

    def _roll_log(self, app_id: str) -> None:
        """日志超过上限就截断前半段。"""
        p = self.log_path(app_id)
        try:
            if p.exists() and p.stat().st_size > paths.MAX_LOG_BYTES:
                data = p.read_bytes()
                p.write_bytes(data[-paths.MAX_LOG_BYTES // 2:])
        except OSError:
            pass

    # ------------------------------------------------------------ 启动

    def _build_command(self, spec: AppSpec) -> list[str]:
        """构造启动命令。"""
        cmd: list[str] = []
        # ★ ★ ★ 2026-12-09：★ ★ ★ **打包版要走模块模式** ★ ★ ★
        # ★ ★ ★ 打包版每个模块服务其实都是**同一个**可执行（★ ★ ★ aihub-backend）★★ ★ ★
        # ★ ★ ★ 用环境变量 ``AIHUB_MODULE_ENTRY`` / ``AIHUB_MODULE_NAME`` 告诉它「★ ★ 我是谁」★★ ★ ★
        # ★ ★ ★ ★ ★ ⇒ ★ ★ 命令行**不能**再带 .py 路径（★ ★ ★ 冻结后 argv 会被吞）★★ ★ ★ ★ ★
        _env = spec.env or {}
        if _env.get("AIHUB_MODULE_ENTRY"):
            cmd.append(spec.python_bin or "python3")
            cmd.extend(spec.args)
            return cmd

        if spec.python:
            cmd.append(spec.python_bin or "python3")
        else:
            # ★ ★ ★ 2026-12-09：★ ★ ★ entry 是 .py 时，★ ★ ★
            # ★ ★ ★ ★ ★ 用**当前解释器**（★ ★ ★ sys.executable），★★ ★ ★ ★ ★
            # ★ ★ ★ ★ ★ 别用 "python3"（★ ★ ★ 系统那个可能是 3.9，★ ★ ★ 依赖装在 3.12 的 venv 里）★★★ ★ ★ ★ ★
            import sys as _sys
            cmd.append(_sys.executable)
        entry = spec.abs_entry
        if entry is None:
            raise RuntimeError(f"{spec.name}: 没有可执行的入口")
        if spec.python or entry.suffix == ".py":
            if not cmd:
                cmd.append("python3")
            cmd.append(str(entry))
        else:
            cmd.append(str(entry))
        cmd.extend(spec.args)
        return cmd

    def start(
        self,
        spec: AppSpec,
        timeout: float = 30.0,
        wait_healthy: bool = True,
    ) -> AppStatus:
        """启动一个服务。幂等：已在运行直接返回。"""
        if spec.kind != "service":
            st = self.status(spec)
            if st.state != "running":
                db.log_event(
                    f"{spec.name} 是 {spec.kind} 类型，无法由工作台启动",
                    level="warn", category="supervisor", app_id=spec.id,
                )
            return st

        # 已经在了就别重复拉起
        if spec.port and self.port_listening(spec.port):
            st = self.status(spec)
            st.message = st.message or "已在运行"
            return st

        if not spec.managed:
            st = self.status(spec)
            st.message = st.message or "该服务不由工作台管理"
            return st

        cwd = spec.abs_path or Path.cwd()
        if not cwd.exists():
            st = self.status(spec)
            st.state = "failed"
            st.message = f"工作目录不存在：{cwd}"
            db.log_event(st.message, level="error", category="supervisor", app_id=spec.id)
            return st

        # ★ 2026-11-30：启动前先看端口是不是**被别人**占着。
        #   占着就启动必然失败（Address already in use），
        #   但错误信息里只有 EADDRINUSE，用户完全不知道该关掉什么。
        #   这里提前查出来，直接告诉他「pid 1234 占着，是哪个程序」。
        if spec.port:
            blockers = [p for p in pids_on_port(spec.port)
                        if _pid_alive(p) and not is_ours(p, spec)]
            if blockers:
                st = self.status(spec)
                st.state = "failed"
                names = ", ".join(f"pid {p}（{proc_cmdline(p)[:60]}）" for p in blockers)
                st.message = (f"端口 {spec.port} 被其它程序占用：{names}。"
                              f"请先关掉它，或用「修复」让工作台清掉。")
                db.log_event(st.message, level="error", category="supervisor",
                             app_id=spec.id)
                return st

        try:
            cmd = self._build_command(spec)
        except Exception as e:
            st = self.status(spec)
            st.state = "failed"
            st.message = str(e)
            db.log_event(st.message, level="error", category="supervisor", app_id=spec.id)
            return st

        env = os.environ.copy()
        env.update(spec.env)
        # 让子服务知道自己在工作台里
        env.setdefault("AIHUB_MANAGED", "1")
        env.setdefault("AIHUB_APP_ID", spec.id)

        self._roll_log(spec.id)
        logf = self.log_path(spec.id)
        try:
            logf.parent.mkdir(parents=True, exist_ok=True)
            fh = open(logf, "ab")
        except OSError as e:
            st = self.status(spec)
            st.state = "failed"
            st.message = f"日志文件打不开：{e}"
            return st

        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(cwd),
                stdout=fh,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                env=env,
                # 脱离父进程，父进程退出后服务继续跑
                start_new_session=True,
            )
        except (OSError, ValueError) as e:
            fh.close()
            st = self.status(spec)
            st.state = "failed"
            st.message = f"启动失败：{e}"
            db.log_event(
                f"{spec.name} 启动失败：{e}", level="error",
                category="supervisor", app_id=spec.id, detail=str(cmd),
            )
            return st

        self._owned_pids[spec.id] = proc.pid
        self._started_at[spec.id] = time.time()
        db.log_event(
            f"{spec.name} 已启动（pid={proc.pid}）",
            category="supervisor", app_id=spec.id, detail=" ".join(cmd),
        )

        # 等健康
        if wait_healthy and spec.port:
            deadline = time.time() + timeout
            while time.time() < deadline:
                if proc.poll() is not None:
                    # 进程自己退了
                    st = self.status(spec)
                    st.state = "failed"
                    tail = self.read_log(spec.id, lines=20)
                    st.log_tail = tail
                    st.message = f"进程启动后立即退出（返回码 {proc.returncode}）"
                    db.log_event(
                        f"{spec.name} 启动后立即退出，返回码 {proc.returncode}",
                        level="error", category="supervisor", app_id=spec.id, detail=tail,
                    )
                    self._owned_pids.pop(spec.id, None)
                    return st
                if self.port_listening(spec.port):
                    break
                time.sleep(0.4)

            if not self.port_listening(spec.port):
                st = self.status(spec)
                st.state = "failed"
                st.log_tail = self.read_log(spec.id, lines=20)
                st.message = f"启动后 {int(timeout)}s 内端口 {spec.port} 未监听"
                db.log_event(
                    st.message, level="error", category="supervisor",
                    app_id=spec.id, detail=st.log_tail,
                )
                return st

        st = self.status(spec, with_log=True)
        return st

    # ------------------------------------------------------------ 停止

    def stop(self, spec: AppSpec, timeout: float = 10.0,
             force_foreign: bool = False) -> AppStatus:
        """停止服务。

        ★ 2026-11-30 改「只停自己启的」→「停掉占着这个端口的本模块进程」：
          以前 `_owned_pids` 是**进程内存**里的字典，工作台一重启就全丢了。
          结果：服务还在跑（端口占着），界面显示「已停止」，
          点启动又说「端口已被占用」—— 死循环。

          现在：
            1. 先按**端口**找出占着的 PID
            2. 命令行属于本模块 → 直接停
            3. 命令行不属于本模块 → 默认不动，只提示；
               `force_foreign=True` 时才强杀（用户明确要求时）
        """
        if spec.kind != "service":
            return self.status(spec)

        stopped: list[int] = []
        foreign: list[tuple[int, str]] = []

        # ① 自己启动的进程（内存里有记录）
        pid = self._owned_pids.get(spec.id)
        if pid and _pid_alive(pid):
            if _kill_pid(pid, timeout=timeout):
                stopped.append(pid)

        # ② 端口上还挂着别的进程（含上次工作台留下的孤儿）
        if spec.port:
            for other in pids_on_port(spec.port):
                if other in stopped or not _pid_alive(other):
                    continue
                if is_ours(other, spec):
                    if _kill_pid(other, timeout=timeout):
                        stopped.append(other)
                else:
                    cmd = proc_cmdline(other)
                    foreign.append((other, cmd[:90]))

        self._owned_pids.pop(spec.id, None)
        self._started_at.pop(spec.id, None)

        if stopped:
            db.log_event(
                f"{spec.name} 已停止（pid={','.join(str(p) for p in stopped)}）",
                category="supervisor", app_id=spec.id)
        if foreign:
            pids = ", ".join(str(p) for p, _ in foreign)
            db.log_event(
                f"{spec.name} 端口 {spec.port} 被其它程序占用（pid={pids}），未强制停止",
                level="warn", category="supervisor", app_id=spec.id)
            if force_foreign:
                killed = []
                for p, _ in foreign:
                    if _kill_pid(p, timeout=timeout):
                        killed.append(p)
                if killed:
                    db.log_event(
                        f"{spec.name} 已强制清掉占用进程 pid={','.join(str(p) for p in killed)}",
                        level="warn", category="supervisor", app_id=spec.id)

        st = self.status(spec)
        if foreign and not force_foreign:
            pids = ", ".join(str(p) for p, _ in foreign)
            st.message = (f"端口 {spec.port} 被其它程序占用（pid {pids}），"
                          f"已跳过强制停止")
        elif stopped:
            st.message = "已停止"
        return st

    def restart(self, spec: AppSpec, timeout: float = 30.0,
                force_foreign: bool = False) -> AppStatus:
        """重启 = 停 + 起。起不来时**回滚再试一次**。"""
        self.stop(spec, force_foreign=force_foreign)
        # 等端口真正释放（TIME_WAIT 也会占一会儿）
        if spec.port:
            deadline = time.time() + 6
            while time.time() < deadline and self.port_listening(spec.port):
                time.sleep(0.3)

        st = self.start(spec, timeout=timeout)
        if st.state in ("running", "degraded"):
            return st

        # 第一次失败 → 强制清端口再来一次
        db.log_event(
            f"{spec.name} 重启第一次失败（{st.message}），清端口后重试",
            level="warn", category="supervisor", app_id=spec.id)
        self.stop(spec, force_foreign=True)
        time.sleep(0.6)
        return self.start(spec, timeout=timeout)

    # ------------------------------------------------------------ 修复

    def repair(self, spec: AppSpec, timeout: float = 30.0) -> AppStatus:
        """自愈：把服务拉回「正常在跑」的状态。

        按情况分别处理：
          · 一切正常 → 什么都不做（幂等）
          · 端口没在听 → 直接启动
          · 端口在听但 HTTP 不响应 → 停掉重起（多半是半死不活）
          · 端口被**别的程序**占着 → 清掉再起
          · 启动后立刻退出 → 读日志给原因，并重试一次
        """
        if spec.kind != "service":
            return self.status(spec)

        st = self.status(spec, with_log=True)
        if st.state == "running" and st.http_ok:
            st.message = "一切正常，无需修复"
            db.log_event(f"{spec.name} 状态正常，无需修复",
                         category="supervisor", app_id=spec.id)
            return st

        if st.state == "degraded" and spec.port:
            db.log_event(
                f"{spec.name} 端口在听但 HTTP 不响应，重启修复",
                level="warn", category="supervisor", app_id=spec.id)
            return self.restart(spec, timeout=timeout, force_foreign=True)

        # 端口被别的程序占着 → 先清
        if spec.port and st.port_state == PORT_USED:
            foreign = [p for p in pids_on_port(spec.port)
                       if _pid_alive(p) and not is_ours(p, spec)]
            if foreign:
                db.log_event(
                    f"{spec.name} 端口 {spec.port} 被占用（pid={','.join(map(str, foreign))}），清理后启动",
                    level="warn", category="supervisor", app_id=spec.id)
                for p in foreign:
                    _kill_pid(p, timeout=6)
                time.sleep(0.5)

        st = self.start(spec, timeout=timeout)
        if st.state in ("running", "degraded"):
            st.message = st.message or "已修复"
            return st

        # 还是失败 → 读日志尾部，把原因摆出来
        st.log_tail = self.read_log(spec.id, lines=25)
        if not st.message:
            st.message = "修复未成功"
        return st

    # ------------------------------------------------------------ 批量

    def _service_specs(self, ids: list[str] | None = None) -> list[AppSpec]:
        return [
            s for s in self.registry.apps
            if s.kind == "service" and (ids is None or s.id in ids)
        ]

    def start_all(self, ids: list[str] | None = None,
                  timeout: float = 30.0) -> list[AppStatus]:
        """一键全启。

        ★ 2026-11-30 改**并发**：
          原来一个一个串行，每个最多等 30s —— 8 个服务里有两个起不来，
          就要等 4 分钟才返回，界面像卡死。
          现在并发启动，总耗时 = 最慢的那一个。
        """
        import concurrent.futures as _cf

        specs = self._service_specs(ids)
        out: list[AppStatus] = []
        with _cf.ThreadPoolExecutor(max_workers=max(1, len(specs))) as ex:
            futs = {ex.submit(self.start, s, timeout=timeout): s for s in specs}
            for fut in _cf.as_completed(futs):
                s = futs[fut]
                try:
                    out.append(fut.result())
                except Exception as e:       # noqa: BLE001
                    st = self.status(s)
                    st.state = "failed"
                    st.message = f"启动异常：{e}"
                    out.append(st)
        # 按注册表顺序返回，界面显示稳定
        order = {s.id: i for i, s in enumerate(specs)}
        out.sort(key=lambda st: order.get(st.id, 999))
        return out

    def repair_all(self, ids: list[str] | None = None,
                   timeout: float = 30.0) -> list[AppStatus]:
        """一键修复：把每个服务都拉到正常状态。"""
        import concurrent.futures as _cf

        specs = self._service_specs(ids)
        out: list[AppStatus] = []
        with _cf.ThreadPoolExecutor(max_workers=max(1, len(specs))) as ex:
            futs = {ex.submit(self.repair, s, timeout=timeout): s for s in specs}
            for fut in _cf.as_completed(futs):
                s = futs[fut]
                try:
                    out.append(fut.result())
                except Exception as e:       # noqa: BLE001
                    st = self.status(s)
                    st.state = "failed"
                    st.message = f"修复异常：{e}"
                    out.append(st)
        order = {s.id: i for i, s in enumerate(specs)}
        out.sort(key=lambda st: order.get(st.id, 999))
        return out

    def stop_all(self, ids: list[str] | None = None) -> list[AppStatus]:
        out: list[AppStatus] = []
        for spec in self._service_specs(ids):
            out.append(self.stop(spec))
        return out

    # ------------------------------------------------------------ 恢复

    def adopt_running(self) -> int:
        """把已经在跑的外部服务登记为「在跑但非我启动」。

        启动时调用一次，这样 UI 上能正确显示那些由 launchd / 其他终端拉起的服务。
        """
        count = 0
        for spec in self.registry.apps:
            if spec.kind != "service" or not spec.port:
                continue
            if spec.id in self._owned_pids:
                continue
            if self.port_listening(spec.port):
                count += 1
        return count


def _pid_alive(pid: int) -> bool:
    """进程是否还活着（僵尸进程算「已死」）。

    ★ 2026-11-27：signals 发出后进程立刻退出，但它是工作台的子进程，
      父进程没 wait() 之前会停在僵尸态（STAT=Z），而 os.kill(pid, 0)
      对僵尸照样成功 → 以前 stop() 会把 10 秒超时白等满（实测 10.6s）。
      这里显式把僵尸判成已死，停止操作 0.3 秒内返回。
    """
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    try:
        out = subprocess.run(["ps", "-p", str(pid), "-o", "stat="],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             timeout=2).stdout.decode().strip()
        if out.startswith("Z"):
            return False
    except Exception:
        pass
    return True


# ---------------------------------------------------------------- 端口反查进程

#: lsof 输出里 IPv4 那几列的格式（不同系统列数不一样，用正则兜底）
_LSOF_RE = re.compile(r"^(\S+)\s+(\d+)\s+\S+\s+\S+\s+\S+\s+(\S+)\s+(?:.*?):(\d+)\s+\(LISTEN\)")


def pids_on_port(port: int) -> list[int]:
    """谁占着这个端口 → PID 列表。

    ★ 2026-11-30 新增。这是「服务启停自愈」的关键：
      以前只知道「端口被占了」，不知道**被谁**占的，
      于是既不能判断该不该杀，也不能给用户有用提示。

    实现要点：``lsof -iTCP:<port> -sTCP:LISTEN -t`` 直接按端口过滤，
    一次调用就够（不要先拿全部 PID 再逐个查端口 —— 那会返回一堆无关进程）。
    """
    if not port:
        return []
    try:
        out = subprocess.run(
            ["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=4).stdout.decode()
    except Exception:
        return []
    pids: list[int] = []
    for line in out.splitlines():
        line = line.strip()
        if line.isdigit():
            pid = int(line)
            if pid not in pids:
                pids.append(pid)
    return pids


def proc_cmdline(pid: int) -> str:
    """进程的完整命令行。取不到返回空串。"""
    try:
        out = subprocess.run(["ps", "-p", str(pid), "-o", "command="],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             timeout=3).stdout.decode().strip()
        return out
    except Exception:
        return ""


def proc_cwd(pid: int) -> str:
    """进程的工作目录。取不到返回空串。

    ★ 2026-11-30 新增。用来判断「这个进程是不是本模块的」——
    `python -m uvicorn server.app:app` 这种起法，命令行里
    看不到模块路径，但工作目录一定在模块里。
    """
    try:
        out = subprocess.run(
            ["lsof", "-a", "-p", str(pid), "-d", "cwd", "-Fn"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=4).stdout.decode()
    except Exception:
        return ""
    for ln in out.splitlines():
        if ln.startswith("n"):
            return ln[1:].strip()
    return ""


def is_ours(pid: int, spec: AppSpec) -> bool:
    """这个 PID 是不是本模块的进程。

    判定：命令行里出现了模块路径，或入口文件名。
    这样既能停掉「上次工作台启动后留下的孤儿」，
    又不会误杀占用同端口的别的程序。

    ★ 2026-11-30 补一条：**工作目录**也算依据。
      仿手写稿是用 `python -m uvicorn server.app:app` 起的，
      命令行里**没有**模块路径、也没有 "server.py"，
      只看命令行就认不出来 → 停止时被当成「别人的进程」跳过。
      所以再查一下这个进程的**当前工作目录**（lsof -a -d cwd）。
    """
    cmd = proc_cmdline(pid)
    if cmd:
        if spec.path and str(spec.path) in cmd:
            return True
        entry = spec.entry or ""
        if entry and Path(entry).name in cmd:
            return True
        # uvicorn -m 形式：模块名在命令行里
        if spec.path:
            mod = Path(spec.path).name
            if mod and f"{mod}." in cmd:
                return True
        # ★ 2026-12-01 补一条：**同目录下的兄弟入口文件**也算「自己的」。
        #   起因：news 模块注册表写 entry=server.py，但实际有人用
        #   `python hub/modules/news/service.py` 起的（server.py 只是
        #   转发到 service.main 的别名文件）。
        #   结果工作台认不出这个进程 → 停止时报「端口被其它程序占用」，
        #   再启动又说「已在运行」→ 用户看到的现象是「服务拉不起来」。
        #   判据：命令行里出现了模块目录下的任何 .py 文件名。
        if spec.path:
            try:
                for f in Path(spec.path).glob("*.py"):
                    if f.name in ("__init__.py",):
                        continue
                    if f.name in cmd:
                        return True
            except OSError:
                pass

    # 查进程的工作目录
    cwd = proc_cwd(pid)
    if cwd and spec.path:
        try:
            if Path(cwd).resolve() == Path(spec.path).resolve():
                return True
        except OSError:
            pass
        # 工作目录在模块路径之下（子目录也算）
        try:
            sp = str(Path(spec.path).resolve())
            if cwd.startswith(sp):
                return True
        except OSError:
            pass
    return False


def _kill_pid(pid: int, timeout: float = 8.0) -> bool:
    """停掉一个进程（先 SIGTERM 再 SIGKILL）。返回是否确实停掉了。"""
    try:
        os.killpg(os.getpgid(pid), signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            os.kill(pid, signal.SIGTERM)
        except (ProcessLookupError, OSError):
            return not _pid_alive(pid)

    deadline = time.time() + timeout
    while time.time() < deadline:
        if not _pid_alive(pid):
            return True
        time.sleep(0.25)

    try:
        os.killpg(os.getpgid(pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            os.kill(pid, signal.SIGKILL)
        except (ProcessLookupError, OSError):
            pass
    time.sleep(0.4)
    return not _pid_alive(pid)


def _fmt_since(ts: float | None) -> str | None:
    if not ts:
        return None
    delta = int(time.time() - ts)
    if delta < 60:
        return f"{delta} 秒前"
    if delta < 3600:
        return f"{delta // 60} 分钟前"
    if delta < 86400:
        return f"{delta // 3600} 小时前"
    return f"{delta // 86400} 天前"
