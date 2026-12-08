"""
🧪 CDP 测试基类（v3.6.0）

★ 为什么要这个：
   之前的测试脚本各自 `subprocess.Popen` 开 Chrome，退出时只
   `pkill -f "remote-debugging-port=PORT"` —— **只杀主进程**。
   Chrome 会派生几十个子进程（渲染器/GPU/工具进程），
   主进程一死，子进程变孤儿继续占着内存。

   实测后果：一次会话泄漏 **104 个 Chrome 进程 / 10 GB 内存**。

修法：
   1. 用 `start_new_session=True` 让 Chrome 自成**进程组**
   2. 退出时 `os.killpg(组ID, SIGTERM)` → 整组一起收
   3. 超时未死再 `SIGKILL`
   4. 全局 `atexit` 兜底 —— 脚本异常退出也不留残留
"""
import atexit
import os
import signal
import subprocess
import sys
import time
from typing import List, Optional

CHROME = (
    "/Users/jiahu/Library/Caches/ms-playwright/chromium-1248/"
    "chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"
)

# 全局登记所有开过的进程组，atexit 时统一清理
_LIVE_GROUPS: List[int] = []


def _kill_group(pgid: int, sig: int = signal.SIGTERM) -> None:
    """杀整个进程组"""
    try:
        os.killpg(pgid, sig)
    except (ProcessLookupError, PermissionError, OSError):
        pass


def _cleanup_all() -> None:
    """atexit 兜底：把所有登记过的 Chrome 进程组收干净"""
    for pgid in list(_LIVE_GROUPS):
        _kill_group(pgid, signal.SIGTERM)
    if _LIVE_GROUPS:
        time.sleep(0.6)
        for pgid in list(_LIVE_GROUPS):
            _kill_group(pgid, signal.SIGKILL)
    _LIVE_GROUPS.clear()


atexit.register(_cleanup_all)


def launch_chrome(port: int, user_data_dir: str, headless: bool = True,
                  window: str = "1500,1000") -> subprocess.Popen:
    """
    启动一个受管的 Chrome

    ★ start_new_session=True → 子进程独立进程组
      退出时整组 kill，不会留孤儿渲染器进程
    """
    args = [
        CHROME,
        f"--remote-debugging-port={port}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-timer-throttling",
        "--disable-renderer-backgrounding",
        "--disable-backgrounding-occluded-windows",
        f"--window-size={window}",
        f"--user-data-dir={user_data_dir}",
    ]
    if headless:
        args.insert(2, "--headless=new")
    args.insert(3, "--disable-gpu")

    proc = subprocess.Popen(
        args,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,   # ★ 独立进程组
    )
    # 登记进程组（proc.pid 就是组长）
    try:
        pgid = os.getpgid(proc.pid)
        _LIVE_GROUPS.append(pgid)
    except OSError:
        pass
    return proc


def kill_chrome(proc: Optional[subprocess.Popen] = None,
                port: Optional[int] = None) -> None:
    """
    彻底关闭 Chrome（连同所有子进程）

    顺序：先 SIGTERM 整组 → 等 0.8s → 还活着就 SIGKILL
    """
    if proc is not None:
        try:
            pgid = os.getpgid(proc.pid)
            _kill_group(pgid, signal.SIGTERM)
            try:
                proc.wait(timeout=2.5)
            except subprocess.TimeoutExpired:
                _kill_group(pgid, signal.SIGKILL)
                try:
                    proc.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    pass
        except OSError:
            pass

    # 双保险：按端口再扫一遍（万一进程组信息丢了）
    if port:
        subprocess.run(
            ["pkill", "-9", "-f", f"remote-debugging-port={port}"],
            capture_output=True,
        )


def chrome_process_count() -> int:
    """当前残留的测试 Chrome 进程数（用于自检）"""
    r = subprocess.run(
        ["pgrep", "-f", "Google Chrome for Testing"],
        capture_output=True, text=True,
    )
    return len([x for x in r.stdout.split() if x.strip()])


def kill_all_test_chrome() -> int:
    """清理机器上所有残留的测试 Chrome（不影响正式版 Chrome）"""
    r = subprocess.run(
        ["pgrep", "-f", "Google Chrome for Testing"],
        capture_output=True, text=True,
    )
    pids = [x.strip() for x in r.stdout.split() if x.strip()]
    n = 0
    for pid in pids:
        try:
            pgid = os.getpgid(int(pid))
            _kill_group(pgid, signal.SIGKILL)
            n += 1
        except (ValueError, OSError):
            pass
    return n


class ChromeSession:
    """上下文管理器：with ChromeSession(port) as cs: ... 自动清理"""

    def __init__(self, port: int, window: str = "1500,1000", headless: bool = True):
        self.port = port
        self.window = window
        self.headless = headless
        self.proc: Optional[subprocess.Popen] = None
        self.user_data_dir = f"/tmp/tq_cdp_{port}_{int(time.time())}"

    def __enter__(self) -> "ChromeSession":
        self.proc = launch_chrome(self.port, self.user_data_dir,
                                  headless=self.headless, window=self.window)
        return self

    def __exit__(self, *exc) -> None:
        kill_chrome(self.proc, self.port)
        self.proc = None
