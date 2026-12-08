#!/usr/bin/env python3
"""
🐯 老虎炒股 · APP 运行时入口

被 PyInstaller 打包成 `老虎炒股.app/Contents/MacOS/老虎炒股` 后双击执行。

职责：
    1. 准备用户数据目录（~/Library/Application Support/老虎炒股）
    2. 首次运行：把内置的董通日报 / 符号表快照复制到数据目录
    3. 找一个空闲端口，启动 FastAPI（前端已挂在根路径 → 单端口）
    4. 自动打开浏览器
    5. 优雅退出（Ctrl+C / 关闭窗口 / 进程退出）

环境变量：
    TQ_DATA_DIR  用户数据目录（覆盖默认位置）
    TQ_WEB_DIR   前端静态资源目录（打包器注入）
    TQ_PORT      指定端口（默认自动选择）
    TQ_NO_BROWSER=1  不自动打开浏览器
"""
import json
import os
import re
import shutil
import atexit
import signal
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import List, Optional


# ==================== 基础工具 ====================
def log(msg: str) -> None:
    print(f"[老虎炒股] {msg}", flush=True)


def user_data_dir() -> Path:
    """用户数据目录（可写、持久化）"""
    env = os.environ.get("TQ_DATA_DIR")
    if env:
        p = Path(env)
    elif sys.platform == "darwin":
        p = Path.home() / "Library" / "Application Support" / "老虎炒股"
    elif os.name == "nt":
        p = Path(os.environ.get("APPDATA") or str(Path.home())) / "老虎炒股"
    else:
        p = Path.home() / ".tigerstock"
    p.mkdir(parents=True, exist_ok=True)
    return p


def find_port(preferred: int = 8971, span: int = 40) -> int:
    """
    从 preferred 起找一个**真正可绑定**的端口

    ★★ 坑（v3.2 踩到）：
       这里原本设了 SO_REUSEADDR —— 在 macOS 上它允许 bind() 绑到
       「已被其他进程 LISTEN」的端口（只对 TIME_WAIT 有效，但语义上被滥用），
       于是检测说「端口空闲」，真正 listen 时却报
       [Errno 48] address already in use → APP 直接退出。
       所以检测端口时**不能**设 SO_REUSEADDR。
    """
    soft_failed: List[int] = []
    for p in range(preferred, preferred + span):
        # ① 先用「能不能连上」判断有没有服务在跑
        #    （这个最准：TIME_WAIT 残留的端口连不上，能连上说明真有服务）
        if _port_has_service(p):
            continue
        # ② 再确认能不能 bind + listen
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            # ★ 不设 SO_REUSEADDR —— 否则会把已占用的端口误判为空闲
            try:
                s.bind(("127.0.0.1", p))
                s.listen(1)
                return p
            except OSError:
                # ★ 端口上有 TIME_WAIT 残留 → macOS 会拒绝 bind
                #   但这个端口**其实可以用**（TIME_WAIT 不影响 listen 新的服务），
                #   所以先记下来当候选，最后实在没别的再用它。
                soft_failed.append(p)
                continue
    # 兜底：优先用「只是 TIME_WAIT 残留」的第一个端口
    if soft_failed:
        return soft_failed[0]
    return preferred


def _port_has_service(port: int) -> bool:
    """该端口上是否真的有服务在监听（尝试连接）"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.35)
            s.connect(("127.0.0.1", port))
            return True
    except OSError:
        return False


# ==================== 单实例保护（v3.5.2）===================
INSTANCE_FILE = "instance.json"


def _instance_path() -> Path:
    """单实例标记文件（记录 PID + 端口）"""
    return user_data_dir() / INSTANCE_FILE


def read_instance() -> Optional[dict]:
    """读取已运行实例信息；进程还活着才算有效"""
    try:
        f = _instance_path()
        if not f.exists():
            return None
        info = json.loads(f.read_text(encoding="utf-8"))
        pid = int(info.get("pid") or 0)
        if pid <= 0:
            return None
        # 进程还在吗？
        os.kill(pid, 0)
        return info
    except (json.JSONDecodeError, ValueError, TypeError, OSError, ProcessLookupError):
        return None


def write_instance(pid: int, port: int) -> None:
    """登记当前实例"""
    try:
        # 先删旧的，避免并发写入产生半截文件
        _instance_path().unlink(missing_ok=True)
        _instance_path().write_text(
            json.dumps({"pid": pid, "port": port, "started_at": time.time()}),
            encoding="utf-8",
        )
    except Exception:
        pass


def clear_instance() -> None:
    """退出时清理标记"""
    try:
        _instance_path().unlink(missing_ok=True)
    except Exception:
        pass



def _instance_info_of(pid: int) -> Optional[dict]:
    """从进程命令行里解析端口（备用手段）"""
    try:
        out = subprocess.run(
            ["ps", "-p", str(pid), "-o", "command="],
            capture_output=True, text=True, timeout=3,
        ).stdout.strip()
        m = re.search(r"--port[= ](\d+)", out)
        if m:
            return {"pid": pid, "port": int(m.group(1))}
    except Exception:
        pass
    return None


def find_running_instances(exclude_pid: int = None) -> List[int]:
    """
    找出其他正在运行的实例 PID

    ★ 为什么需要：
       单实例标记 instance.json 只有 v3.5.2 才写。
       从旧版升级过来时标记不存在 → 检测不到已在跑的实例
       → 会起第二个实例抢端口（用户感觉"打不开"）。
       所以再扫一遍进程列表兜底。
    """
    me = exclude_pid if exclude_pid is not None else os.getpid()
    pids: List[int] = []
    try:
        out = subprocess.run(
            ["ps", "-Ao", "pid=,command="],
            capture_output=True, text=True, timeout=5,
        ).stdout
        for line in out.splitlines():
            line = line.strip()
            if not line:
                continue
            parts = line.split(None, 1)
            if len(parts) != 2:
                continue
            try:
                pid = int(parts[0])
            except ValueError:
                continue
            if pid == me:
                continue
            cmd = parts[1]
            if cmd.endswith("/MacOS/老虎炒股") or cmd.endswith("/MacOS/虎量化"):
                pids.append(pid)
    except Exception:
        pass
    return pids


# ★ v3.6.5 进程正常退出时的兜底清理
#   finally 块 / 信号处理器 / atexit 三重保险 → 标记文件绝不残留
def _atexit_cleanup() -> None:
    try:
        clear_instance()
    except Exception:
        pass


atexit.register(_atexit_cleanup)


def open_existing(url: str) -> int:
    """已有实例在跑 → 直接打开它的页面，退出本进程"""
    log("检测到已有实例在运行，直接打开现有页面")
    try:
        webbrowser.open(url)
    except Exception:
        pass
    return 0


def seed_data(target: Path) -> None:
    """首次运行：把 APP 内置的董通日报 / 快照 / 配置复制到用户数据目录（不覆盖已有）"""
    try:
        from app.core.paths import seed_builtin_data
        n = seed_builtin_data()
        if n:
            log(f"已释放内置资源 {n} 个文件")
    except Exception as e:
        log(f"内置资源释放失败（不影响启动）：{e}")


def seed_config(target: Path) -> bool:
    """
    首次运行：释放内嵌的配置到数据目录

    目的：换机器后不用重新配置 LLM 引擎。
    内嵌的 .env 含两个 MiniMax 在线模型的完整 Key，双击即可用。

    ★ 版本兼容（v3.1）：
       旧版（v3.0）释放的是**脱敏**配置（sk-cp-***xxxx），
       升级后如果只「不覆盖」，新机器就会一直拿着脱敏 Key → 在线模型全部 401。
       所以这里做一次「脱敏检测」：发现是脱敏版就用新版完整配置替换。

    Returns: True 表示配置被更新（需要重载引擎）
    """
    try:
        from app.core.paths import _resource_dir

        src = _resource_dir("config") / ".env"
        if not src.exists():
            return False
        dst = target / ".env"

        new_text = src.read_text(encoding="utf-8", errors="ignore")
        # 脱敏特征：值里带 ***
        new_masked = "***" in new_text

        if dst.exists():
            old_text = dst.read_text(encoding="utf-8", errors="ignore")
            old_masked = "***" in old_text
            if old_masked and not new_masked:
                # 旧的是脱敏版、新的有完整 Key → 升级替换
                shutil.copy2(src, dst)
                try:
                    os.chmod(dst, 0o600)
                except Exception:
                    pass
                log("检测到旧版脱敏配置，已升级为完整配置（在线模型 1/2 可直接用）")
                return True
            # 已有自己的配置 → 不覆盖
            return False

        shutil.copy2(src, dst)
        try:
            os.chmod(dst, 0o600)
        except Exception:
            pass
        if new_masked:
            log("已释放配置模板（密钥为脱敏值，请填入真实 Key 后重启生效）")
        else:
            log("已释放完整配置（在线模型 1/2 与本地模型均已就绪）")
        return True
    except Exception as e:
        log(f"配置释放失败（不影响启动）：{e}")
        return False


def reload_config_and_engines() -> None:
    """
    配置更新后重载 settings 与 LLM 引擎

    ★ 为什么需要：
       `settings` 与 dispatcher 都是 import 时创建的单例，
       而 seed_config() 是在之后执行的 → 本次启动仍持有旧（脱敏）配置。
       这里强制重建，让「首次运行即生效」，不用重启 APP。

    ★★ 关键：必须用 config.reload_settings()（它会**动态重算 .env 候选**），
       不能直接 Settings() —— class Config.env_file 是类属性，
       类定义时求值一次，那时 .env 还不存在 → 候选列表缺它 → 重载读旧文件。
    """
    try:
        from app.core.config import settings as _settings
        from app.core.config import reload_settings

        fresh = reload_settings()
        for f in type(_settings).model_fields:
            try:
                setattr(_settings, f, getattr(fresh, f))
            except Exception:
                pass

        # 重建引擎（读取新的 MINIMAX_ENGINES）
        from app.services.llm_engine import dispatcher

        dispatcher.__init__()  # type: ignore[misc]
        n = len(dispatcher.cloud_engine.engines)
        log(f"配置已重载，LLM 引擎已重建（在线槽位 {n} 个）")
    except Exception as e:
        log(f"配置重载失败（下次启动生效）：{e}")


def open_browser(url: str) -> None:
    if os.environ.get("TQ_NO_BROWSER") == "1":
        return
    for attempt in range(3):
        try:
            webbrowser.open(url)
            return
        except Exception:
            time.sleep(0.6)


# ==================== 浏览器监听 + 端口注销（v3.6.5）===================

def _browser_pids(port: int) -> List[int]:
    """
    找出「正在连接本服务端口」的浏览器进程 PID

    ★ 关键：必须**限定端口** ——
      不限定的话，用户开着任何一个网页都会被算作「浏览器还开着」，
      永远不会触发自动退出（虎哥场景：关掉标签页但浏览器还在 → 端口不释放）。
    """
    pids: List[int] = []
    try:
        out = subprocess.run(
            ["lsof", "-nP", "-iTCP", f":{port}", "-sTCP:ESTABLISHED"],
            capture_output=True, text=True, timeout=8,
        ).stdout
        for line in out.splitlines()[1:]:
            parts = line.split()
            if len(parts) < 2:
                continue
            name = parts[0]
            if not any(k in name.lower() for k in ("chrome", "safari", "firefox", "edge", "arc", "brave")):
                continue
            pids.append(int(parts[1]))
    except Exception:
        pass
    return pids


def watch_browser_and_exit(port: int, grace: int = 180) -> None:
    """
    ★ v3.6.5 浏览器全关 → 自动退出 APP → 端口注销

    虎哥反馈的顾虑：关掉浏览器后 APP 还活着，端口一直被占，
    下次启动端口被占就打不开。

    机制：
        ① 记录启动时「连着本端口的浏览器连接数」
        ② 每 3 秒检查一次：还有没有浏览器连着这个端口
        ③ 一旦从 >0 变成 0（说明用户关了页面），再等 grace 秒
           （给用户「刷新一下页面」的余地），仍为 0 → 优雅退出 → 端口释放

    ★ 宽限期很重要：用户可能只是切走标签页或刷新，不能立刻杀。
    ★ 只在「曾经有过浏览器连接」时才触发，避免误杀刚启动还没打开浏览器的实例。
    """
    time.sleep(20)          # 给浏览器启动留时间
    had_browser = False
    idle_since = 0.0

    while True:
        time.sleep(3)
        try:
            conns = _browser_pids(port)
        except Exception:
            return
        if conns:
            had_browser = True
            idle_since = 0.0
            continue
        if not had_browser:
            continue          # 从来没有过浏览器连接 → 不处理
        now = time.time()
        if idle_since == 0:
            idle_since = now
            continue
        if now - idle_since >= grace:
            log(f"浏览器已关闭 {grace} 秒，自动退出并释放端口 {port}")
            # 给自己发 SIGTERM → 走正常的优雅退出流程（清标记 + 释放端口）
            try:
                os.kill(os.getpid(), signal.SIGTERM)
            except Exception:
                pass
            return


# ==================== 主流程 ====================
def main() -> int:
    # ---------- 1. 数据目录 ----------
    data = user_data_dir()
    os.environ["TQ_DATA_DIR"] = str(data)
    for sub in ("dongtong", "logs", "exports"):
        (data / sub).mkdir(parents=True, exist_ok=True)
    log(f"数据目录：{data}")
    seed_data(data)
    if seed_config(data):
        # 配置刚被更新 → 重载 settings 与引擎（否则本次启动仍用旧配置）
        reload_config_and_engines()

    # ---------- 2. 单实例保护（v3.5.2）----------
    # ★ 为什么要这个：
    #   之前没有单实例检测 —— 用户双击第二次会起第二个进程去抢端口，
    #   结果：① 页面打开的是旧实例 ② 两个进程同时写同一个 SQLite 库
    #        ③ 端口被顺延到 8972+，用户以为"打不开"
    #   现在：已有实例在跑就直接打开它的页面，不再起新进程。
    # ★★★ v3.6.5 启动时先清理「指向死进程的脏标记」
    #   实测：打包版退出后 instance.json 仍残留（进程退了、端口释放了，
    #   但标记没清）→ 下次双击读到脏标记 → 走「僵尸清理」分支（多杀一次、多等 1.2s）
    #   虽然不至于打不开，但属于不干净的状态。
    #   这里直接：标记里的 PID 不在了 → 删掉标记。
    _stale = read_instance()
    if _stale is None:
        _f = _instance_path()
        if _f.exists():
            try:
                _f.unlink(missing_ok=True)
                log("已清理上次残留的实例标记")
            except Exception:
                pass

    existing = read_instance()
    if not existing:
        # 没有标记（旧版升级上来 / 标记丢了）→ 扫进程兜底
        others = find_running_instances()
        if others:
            for pid in others:
                info = _instance_info_of(pid)
                if info and info.get("port"):
                    log(f"检测到已在运行的实例（PID {pid}，端口 {info['port']}）")
                    return open_existing(f"http://127.0.0.1:{info['port']}/")
            for p in range(8971, 8990):
                try:
                    import urllib.request

                    with urllib.request.urlopen(f"http://127.0.0.1:{p}/health", timeout=1) as r:
                        if r.status == 200:
                            log(f"检测到已在运行的实例（端口 {p}）")
                            return open_existing(f"http://127.0.0.1:{p}/")
                except Exception:
                    continue
    if existing:
        port = int(existing.get("port") or 8971)
        # 确认它真的在响应（避免标记是脏的）
        try:
            import urllib.request

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as r:
                if r.status == 200:
                    log(f"已有实例在运行（PID {existing.get('pid')}，端口 {port}）")
                    return open_existing(f"http://127.0.0.1:{port}/")
        except Exception:
            pass
        # 进程还在但服务没响应 → 是卡死的僵尸实例，杀掉它再重启
        #   （不清掉的话它会一直占着端口，新实例只能顺延到 8972+，
        #     用户就会觉得"打不开"）
        stale_pid = int(existing.get("pid") or 0)
        if stale_pid > 0:
            log(f"检测到卡死的实例（PID {stale_pid}），正在清理…")
            try:
                os.kill(stale_pid, 9)
                time.sleep(1.2)
            except OSError:
                pass
        clear_instance()

    # ---------- 3. 端口 ----------
    port = int(os.environ.get("TQ_PORT") or find_port())
    os.environ["TQ_PORT"] = str(port)
    url = f"http://127.0.0.1:{port}/"
    log(f"服务地址：{url}")

    # ---------- 4. 启动 API ----------
    import uvicorn
    from main import app

    # ★ 端口兜底：万一 bind 仍失败（端口刚被别人抢走等），自动换端口重试，
    #   而不是让 APP 直接退出（用户会以为"双击没反应"）
    server = None
    server_thread = None
    for attempt in range(5):
        config = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            log_level="warning",
            access_log=False,
            lifespan="on",
        )
        server = uvicorn.Server(config)

        server_thread = threading.Thread(target=server.run, daemon=True)
        server_thread.start()

        # 等 1.5 秒看是否成功绑定
        for _ in range(6):
            if getattr(server, "started", False):
                break
            if not server_thread.is_alive():
                break
            time.sleep(0.25)

        if getattr(server, "started", False):
            break

        # 没起来 → 换端口重试
        log(f"端口 {port} 绑定失败，换下一个端口重试…")
        try:
            server.should_exit = True
        except Exception:
            pass
        port = find_port(port + 1)
        os.environ["TQ_PORT"] = str(port)
        url = f"http://127.0.0.1:{port}/"
        write_instance(os.getpid(), port)   # ★ 端口变了要同步更新标记
        server = None
        server_thread = None

    if server is None or server_thread is None:
        log("❌ 服务启动失败（端口连续被占用），请关闭其他老虎炒股实例后重试")
        clear_instance()
        return 1

    url = f"http://127.0.0.1:{port}/"

    # ★ v3.5.2 登记本实例（供下次双击时检测，避免起第二个实例）
    write_instance(os.getpid(), port)

    # ---------- 5. 等就绪再开浏览器 ----------
    def wait_and_open() -> None:
        for _ in range(60):
            if getattr(server, "started", False):
                break
            time.sleep(0.25)
        time.sleep(0.4)
        log("服务已就绪，正在打开浏览器…")
        open_browser(url)
        log(f"如未自动打开，请手动访问：{url}")

    threading.Thread(target=wait_and_open, daemon=True).start()

    # ★ v3.6.5 浏览器全关 → 自动退出 → 端口注销
    #   （可通过环境变量 TQ_KEEP_ALIVE=1 关闭，调试时有用）
    if os.environ.get("TQ_KEEP_ALIVE") != "1":
        threading.Thread(
            target=watch_browser_and_exit, args=(port,), daemon=True
        ).start()
        log("已启用「浏览器关闭即退出」模式（设 TQ_KEEP_ALIVE=1 可关闭）")

    # ---------- 5. 主线程驻留 ----------
    # ★ v3.6.0 处理 SIGTERM（Finder 强制退出 / 系统关机 / kill 命令）
    #   之前只处理 KeyboardInterrupt → 收到 SIGTERM 时会走默认行为直接死，
    #   finally 块不执行 → 标记文件残留 + 端口可能没释放干净。
    _stop = {"flag": False}

    def _on_term(signum, frame):
        _stop["flag"] = True
        # ★ v3.6.5 信号处理器里**立刻**清标记
        #   实测：打包版退出后 instance.json 仍残留 → 说明 finally 块没执行到
        #   （可能是 PyInstaller 编译后主循环被打断）
        #   在这里直接清最保险 —— 信号处理器一定跑。
        try:
            clear_instance()
        except Exception:
            pass

    for _sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(_sig, _on_term)
        except (ValueError, OSError):
            pass

    try:
        while True:
            time.sleep(0.4)
            if _stop["flag"]:
                log("收到退出信号，正在关闭…")
                break
            if not server_thread.is_alive():
                break
    except KeyboardInterrupt:
        log("收到退出信号，正在关闭…")
    finally:
        # ★★★ v3.6.5 先清标记，再做任何可能中断流程的操作
        #   原来 os._exit(0) 在 clear_instance() 之前 →
        #   服务线程没停就强退 → **标记文件残留** → 下次双击读到脏标记
        clear_instance()

        # 停服务
        try:
            server.should_exit = True
            server_thread.join(timeout=8)
        except Exception:
            pass
        # ★ v3.6.0 服务线程没停就强杀（避免残留线程占着端口）
        if server_thread.is_alive():
            try:
                os._exit(0)
            except Exception:
                pass
        # 确认端口已释放（等一小会儿再验）
        for _ in range(12):
            if not _port_has_service(port):
                break
            time.sleep(0.25)
        log("已退出")
    return 0


if __name__ == "__main__":
    sys.exit(main())
