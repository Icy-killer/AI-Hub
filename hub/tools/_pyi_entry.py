"""★ PyInstaller 入口（★ 2026-12-08 · ★ v4：★ 首次启动导入配置）。

★★ ★★ 关键：★ ★ ★ 配置要进**数据库**，★ ★ ★ 不是文件 ★ ★ ★
----------------------------------------------
★★ ★ 后端读 AI 配置走 ``db.get_setting("ai")``（★ ★ SQLite 的 hub_settings 表）★★
★★ ★ ★ 光把 settings.json 拷到用户目录**没用** ★ ★ ★（★ ★ 我犯过这个错）★★
★★ ⇒ ★ 首次启动时：★ ★ 把安装包里的 settings.json **导入数据库** ★ ★

★★ ★★ 顺便：★ ★ 把 API key 写进用户目录的密钥文件 ★ ★
--------------------------------------
★★ 后端取 key 的顺序（★ ★ ``hub/ai.py::ProviderConfig.api_key``）★★：
★★   1. ★ ★ ``os.environ[api_key_env]`` ★ ★（★ ★ Electron 主进程已设）★★
★★   2. ★ ★ ``~/.clawpilot/<name>`` ★ ★
★★   3. ★ ★ ★ **本模块新增**：★★ ★ ★ ``<用户数据目录>/keys/<ENV_NAME>`` ★ ★ ★
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def _bootstrap() -> None:
    """★ ★ 把项目根加进 sys.path，★ ★ 并修好打包后的路径。"""
    here = Path(__file__).resolve()
    for cand in (here.parent, here.parent.parent,
                 here.parent / "_internal", here.parent.parent / "_internal"):
        if (cand / "hub" / "__init__.py").exists():
            sys.path.insert(0, str(cand))
            return
    src_root = Path("/Users/jiahu/AI-Hub")
    if (src_root / "hub" / "__init__.py").exists():
        sys.path.insert(0, str(src_root))


def user_data_dir() -> Path:
    """★ ★ 用户数据目录（★ ★ 跨平台）★ ★"""
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    elif os.name == "nt":
        base = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    return base / "AI-Hub"


def _redirect_data() -> None:
    """★ ★ ★ 把**数据相关路径**指到用户目录 ★ ★ ★

    ★ ★ 资源（assets / web）★ ★ **留在安装包里** ★ ★（★ ★ 那里是只读的，★ ★ 但只读没问题）★★

    ★ ★ ★ ★ 2026-12-10 修（★ ★ ★ 装版云备份凭据写错位置的根因）：★★ ★ ★
    ★ ★ ★ 原来**只改** ``paths.DATA_DIR``，★ ★ ★
    ★ ★ ★ ★ ★ 而 ``paths.ENV_FILE`` / ``paths.DB_FILE`` 是**导入时的常量**，★★ ★ ★
    ★ ★ ★ ★ ★ 重定向后它们**还指着源码树**（★ ★ ★ `/Users/jiahu/AI-Hub/data/.env`）★★★ ★ ★
    ★ ★ ★ ⇒ ★ ★ ★ 装版在设置页填的 AList 地址/密码，★★ ★ ★
    ★ ★ ★ ★ ★ **写进了源码树的 .env**，★★ ★ ★
    ★ ★ ★ ★ ★ 装版自己的数据目录里**永远没有** CLOUD_* 键（★ ★ ★ 装版重启就丢）★★★ ★ ★
    ★ ★ ★ ⇒ ★ ★ ★ 现在**三个一起改**：★★ ★ ★
    ★ ★ ★ ★ ★ · ``DATA_DIR``  —— 数据根目录 ★ ★ ★ ★ ★
    ★ ★ ★ ★ ★ · ``ENV_FILE``  —— 凭据文件（★ ★ ★ 云备份凭据就在这）★★ ★ ★ ★ ★
    ★ ★ ★ ★ ★ · ``DB_FILE``   —— 统一库 ★ ★ ★ ★ ★
    """
    try:
        from hub import paths
    except Exception:
        return

    ud = user_data_dir()
    ud.mkdir(parents=True, exist_ok=True)
    for sub in ("data", "exports", "logs", "keys"):
        (ud / sub).mkdir(parents=True, exist_ok=True)

    data_dir = ud / "data"
    try:
        paths.DATA_DIR = data_dir
    except Exception as e:
        print(f"[aihub] ★ DATA_DIR 重定向失败: {e}")
        return

    # ★ ★ ★ ★ 凭据文件跟着走（★ ★ ★ ★ 云备份的 AList 地址/token 就在这里）★★★ ★ ★
    try:
        paths.ENV_FILE = data_dir / ".env"
    except Exception as e:
        print(f"[aihub] ★ ENV_FILE 重定向失败: {e}")
    # ★ ★ ★ ★ 统一库跟着走（★ ★ ★ ★ 与 DATA_DIR / "hub.db" 保持一致）★★★ ★ ★
    try:
        paths.DB_FILE = data_dir / "hub.db"
    except Exception as e:
        print(f"[aihub] ★ DB_FILE 重定向失败: {e}")

    os.environ["AIHUB_HOME"] = str(ud)
    os.environ["AIHUB_DATA_DIR"] = str(data_dir)
    # ★ ★ ★ 模块进程也靠这个环境变量找统一库（★ ★ ★ 别让它落回老库）★★★ ★ ★
    os.environ["AIHUB_DB_FILE"] = str(data_dir / "hub.db")
    print(f"[aihub] 数据目录 → {paths.DATA_DIR}")
    print(f"[aihub] 凭据文件 → {paths.ENV_FILE}")


def _import_config() -> None:
    """★ ★ ★ 首次启动：★ ★ 把安装包里的配置导入数据库 ★ ★ ★

    ★ ★ 只在**数据库里还没有 ``ai`` 配置**时导入，★ ★
    ★ ★ ★ 避免覆盖用户后来在设置页改的东西 ★ ★
    """
    # ★ ★ 找安装包里的 settings.json ★ ★
    here = Path(__file__).resolve()
    cands = [
        here.parent / "config" / "settings.json",          # ★ _internal/config/
        here.parent.parent / "config" / "settings.json",
        here.parent.parent.parent / "backend" / "config" / "settings.json",
        Path("/Applications/AI-Hub.app/Contents/Resources/backend/config/settings.json"),
    ]
    src = next((c for c in cands if c.exists()), None)
    if not src:
        print("[aihub] 没找到安装包里的 settings.json（★ 跳过导入）")
        return

    try:
        from hub import db
    except Exception as e:
        print(f"[aihub] ★ 导入配置失败（★ db 不可用）: {e}")
        return

    # ★ ★ 已有配置就不覆盖 ★ ★
    try:
        cur = db.get_setting("ai", None)
    except Exception:
        cur = None
    if cur:
        # ★ ★ 但**补上缺失的 provider**（★ ★ 升级场景）★★
        pass

    try:
        data = json.loads(src.read_text(encoding="utf-8"))
        settings = data.get("settings") or {}
    except Exception as e:
        print(f"[aihub] ★ 读 settings.json 失败: {e}")
        return

    imported = []
    for k, v in settings.items():
        if k in ("ai", "ai.default_provider"):
            try:
                if db.get_setting(k, None) in (None, ""):
                    db.set_setting(k, v)
                    imported.append(k)
            except Exception as e:
                print(f"[aihub] ★ 导入 {k} 失败: {e}")
        else:
            # ★ ★ 偏好类设置：★ ★ 已有就不覆盖 ★ ★
            try:
                if db.get_setting(k, None) in (None, ""):
                    db.set_setting(k, v)
                    imported.append(k)
            except Exception:
                pass
    if imported:
        print(f"[aihub] 已导入配置：{', '.join(imported)}")

    # ★ ★ ★ **把 key 写进用户目录的密钥文件** ★ ★ ★
    # ★ ★ 后端的 api_key 兜底会找 ``<数据目录>/keys/<ENV>`` ★ ★
    ud = user_data_dir()
    key_dir = ud / "keys"
    key_dir.mkdir(parents=True, exist_ok=True)
    ai = settings.get("ai")
    if isinstance(ai, str):
        try:
            ai = json.loads(ai)
        except Exception:
            ai = None
    if isinstance(ai, dict):
        for p in ai.get("providers") or []:
            env_name = p.get("api_key_env")
            key = p.get("api_key")
            if not env_name or not key:
                continue
            try:
                (key_dir / env_name).write_text(key, encoding="utf-8")
                os.environ.setdefault(env_name, key)
            except OSError:
                pass



def paths_root() -> Path:
    """★ ★ 找到 hub 包的父目录（★ ★ 打包后是 ``_internal``）★ ★"""
    here = Path(__file__).resolve()
    for cand in (here.parent / "_internal", here.parent.parent / "_internal",
                 here.parent, here.parent.parent):
        if (cand / "hub" / "__init__.py").exists():
            return cand
    return here.parent.parent



def _run_module_mode(entry: str = "") -> int:
    """★ ★ ★ 以「某个模块的服务」身份启动 ★ ★ ★

    ★ ★ supervisor 起的命令形如：★★ ★ ★
    ★ ★   ``<aihub-backend> <安装包>/hub/modules/<id>/server.py --port 9013`` ★ ★ ★
    ★ ★ ★ PyInstaller 冻结的主程序默认只会起 hub，★ ★ ★ 所以这里**手动转发** ★ ★ ★
    ★ ★ ★ ⇒ ★ 用 runpy 把那个 server.py 当主模块跑 ★ ★ ★
    """
    _bootstrap()
    os.environ.setdefault("PYTHONUNBUFFERED", "1")
    _redirect_data()

    # ★ ★ entry 可能是**路径**，★ ★ 也可能是**模块名** ★ ★
    entry_s = str(entry or (sys.argv[1] if len(sys.argv) > 1 else "")).strip()
    looks_like_path = entry_s.endswith(".py") or "/" in entry_s
    target = Path(entry_s) if looks_like_path else None
    if target is not None and not target.exists():
        print(f"[aihub!] 模块入口不存在：{target}")
        return 1
    # ★ ★ ★ 打包后 ``server.py`` 可能是**目录** ★ ★ ★
    if target is not None and target.is_dir():
        inner = target / target.name          # ★ server.py/server.py ★
        if inner.is_file():
            target = inner
        else:
            cands = sorted(target.glob("*.py"))
            if cands:
                target = cands[0]
            else:
                print(f"[aihub!] 模块目录里没有 .py：{target}")
                return 1
    if target is not None:
        for parent in target.parents:
            if (parent / "hub" / "__init__.py").exists():
                sys.path.insert(0, str(parent))
                break
        if target.parent.exists():
            sys.path.insert(0, str(target.parent))

    # ★ ★ argv 要还原成「脚本 + 它的参数」★★ ★
    # ★ ★ 从 argv 里挑出属于模块的参数（★ ★ 过滤掉 .py 路径本身）★★ ★
    mod_args: list[str] = []
    skip_next = False
    for i, a in enumerate(sys.argv[1:]):
        if skip_next:
            skip_next = False
            mod_args.append(a)
            continue
        if target is not None and a.endswith(".py"):
            continue
        if a in ("--port", "--host"):
            mod_args.append(a)
            skip_next = True
            continue
        mod_args.append(a)
    # ★ ★ ★ 2026-12-09：★ ★ ★ 加 faulthandler（★ ★ ★ 卡住时自动 dump 栈）★★★ ★ ★
    # ★ ★ ★ ★ ★ 模块 import 可能卡在网络/IO，★ ★ ★ ★ ★ 有了它就能定位 ★ ★ ★ ★ ★
    # ★ ★ ★ 2026-12-09 修：★ ★ ★ **绝对不能 exit=True** ★ ★ ★
    # ★ ★ ★ （★ ★ ★ 之前是 exit=True，★ ★ ★ ★ ★ 模块服务正常跑着，★ ★ ★ ★ ★
    # ★ ★ ★ ★ ★ 25 秒后被 faulthandler **杀掉**，★ ★ ★ ★ ★
    # ★ ★ ★ ★ ★ ⇒ ★ ★ ★ ★ ★ supervisor 看到「进程已退出但端口未监听」★★ ★ ★ ★ ★
    # ★ ★ ★ ★ ★ ⇒ ★ ★ ★ ★ ★ 这正是用户说的「★ ★ ★ ★ 股市服务压根无法启动」★★ ★ ★ ★ ★）★★ ★ ★ ★
    # ★ ★ ★ ⇒ ★ ★ ★ 只 dump 栈，★ ★ ★ **不退出** ★ ★ ★
    try:
        import faulthandler
        faulthandler.dump_traceback_later(25, exit=False)
    except Exception:      # noqa: BLE001
        pass
    sys.argv = [str(target)] + mod_args
    print(f"[aihub] 模块模式：{target.name if target is not None else entry_s} "
          f"{' '.join(sys.argv[1:])}")
    try:
        # ★ ★ ★ 2026-12-08 修：★ ★ ★ **不能用 runpy** ★ ★ ★
        # PyInstaller 冻结后 ``runpy.run_path`` 会报：
        #   ImportError: can't find '__main__' module
        # （冻结环境禁止动态加载 .py 文件）
        # ⇒ ★ 改成：**按包路径 import 模块**，★ 再直接调它的 ``main()``
        # ★ ★ ★ 2026-12-08 修：★ ★ ★ **不能用 runpy** ★ ★ ★
        # PyInstaller 冻结后 ``runpy.run_path`` 会报：
        #   ImportError: can't find '__main__' module
        # （冻结环境禁止动态加载 .py 文件）
        # ⇒ ★ 改成：**用 importlib 的 spec 直接加载这个 .py 文件**
        # ⇒ ★ ★ 模块的 server.py 是**数据文件**（★ add-data 带进来的）★★ ★
        # ⇒ ★ ★ 所以不能按包名 import，★ ★ 要按文件路径加载 ★ ★
        # ★ ★ ★ 2026-12-08 修：★ ★ ★ **不能按文件路径加载** ★ ★ ★
        # --------------------------------------------
        # ★ PyInstaller 冻结后，★ ★ ★ ``hub/modules/**/*.py`` ★ ★ ★
        # ★ ★ ★ 会被收进归档（★ ★ ★ 磁盘上**看不到 .py 文件**）★★ ★ ★
        # ★ ★ ★ ⇒ ★ ★ ★ 按路径加载必然失败 ★ ★ ★
        # ★ ★ ★ ⇒ ★ ★ ★ 改成**按模块名 import** ★ ★ ★
        # ★ ★ ★ （★ ★ ★ build_backend.py 已把它们全加进 hidden-imports）★★ ★ ★
        import importlib
        mod = None
        # ★ ★ 优先用环境变量给的模块名（★ ★ 最明确）★★ ★
        mod_name = os.environ.get("AIHUB_MODULE_NAME", "").strip()
        if not mod_name:
            # ★ ★ 从路径推：★ ★ ``_internal/hub/modules/fortune/server.py`` ★ ★
            # ★ ★        → ``hub.modules.fortune.server`` ★ ★
            try:
                rel = target.relative_to(paths_root())
                parts = list(rel.with_suffix("").parts)
                if parts and parts[-1] == "server":
                    parts = parts[:-1]
                mod_name = ".".join(parts)
            except Exception:      # noqa: BLE001
                mod_name = ""
        if mod_name:
            try:
                # ★ ★ ★ 关键：★ ★ ★ 把模块的**子模块注册到顶层命名空间** ★ ★ ★
                # ★ ★ ★ （★ ★ ★ meeting 等模块用了 ``import config`` / ``import store``
                # ★ ★ ★ 这种**同目录绝对 import**，★ ★ ★
                # ★ ★ ★ ★ ★ 打包后 .py 收进归档，★ ★ ★ ★ ★ sys.path 找不到，★★ ★ ★ ★ ★
                # ★ ★ ★ ★ ★ ⇒ ★ ★ 把子模块 import 出来，★ ★ ★ ★ ★
                # ★ ★ ★ ★ ★   再塞进 sys.modules 的**顶层名**，★★ ★ ★ ★ ★
                # ★ ★ ★ ★ ★   ★ ★ 这样 ``import config`` 就能命中 ★ ★ ★ ★ ★）
                try:
                    import importlib as _il
                    import pkgutil as _pu
                    _pkg_name = mod_name.rsplit(".", 1)[0] if "." in mod_name else ""
                    _pkg = _il.import_module(_pkg_name)
                    for _mi in _pu.iter_modules(getattr(_pkg, "__path__", [])):
                        # ★ ★ ★ 跳过测试脚本与私有模块 ★ ★ ★
                        # ★ ★ ★ （★ ★ ★ travel 里有 ``_test_localmode_report.py``，★★ ★ ★
                        # ★ ★ ★ ★ ★ 它 import 时会**发 HTTP 请求**，★ ★ ★ ★ ★
                        # ★ ★ ★ ★ ★ 不跳过的话模块**永远起不来**）★★★ ★ ★
                        if _mi.name.startswith("_"):
                            continue
                        if _mi.name.startswith("test") or _mi.name.endswith("_test"):
                            continue
                        _sub = f"{_pkg_name}.{_mi.name}"
                        try:
                            _m = _il.import_module(_sub)
                            sys.modules.setdefault(_mi.name, _m)
                        except Exception:      # noqa: BLE001
                            pass
                except Exception as e:      # noqa: BLE001
                    print(f"[aihub!] 注册子模块失败：{e}")
                mod = importlib.import_module(mod_name)
            except Exception as e:      # noqa: BLE001
                print(f"[aihub!] import {mod_name} 失败：{e}")
                mod = None
        if mod is None:
            # ★ ★ 兜底：★ ★ 从模块 id 反推（★ ★ fortune → hub.modules.fortune.server）★★ ★
            guess = os.environ.get("AIHUB_MODULE_ID", "").strip()
            if guess:
                for cand in (f"hub.modules.{guess}.server",
                             f"hub.modules.{guess}",
                             f"hub.modules.{guess.replace('-', '_')}.server"):
                    try:
                        mod = importlib.import_module(cand)
                        break
                    except Exception:      # noqa: BLE001
                        continue
        if mod is None:
            print(f"[aihub!] 无法加载模块（★ 试过 {mod_name}）")
            return 1
        main = getattr(mod, "main", None)
        if callable(main):
            main()
        else:
            print(f"[aihub!] 模块 {mod_name} 没有 main()")
            return 1
        mod = importlib.util.module_from_spec(spec)
        # ★ ★ 注册到 sys.modules，★ ★ 否则模块内的相对 import 会失败 ★ ★
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        main = getattr(mod, "main", None)
        if callable(main):
            main()
        else:
            print(f"[aihub!] 模块 {target.name} 没有 main()")
            return 1
    except SystemExit as e:
        return int(e.code or 0)
    except Exception as e:      # noqa: BLE001
        print(f"[aihub!] 模块启动失败：{type(e).__name__}: {e}")
        return 1
    return 0


def main() -> int:
    # ★ ★ ★ **模块模式**：★ ★ ★ 被当成「某个模块的服务」启动时 ★ ★ ★
    # ★ ★ supervisor 会用 ``<后端可执行> <模块的 server.py> --port N`` ★ ★ ★
    # ★ ★ ★ 这时**不能**起 hub，★ ★ ★ 要把参数转交给那个模块 ★ ★ ★
    # ★ ★ ★ 模块模式的判定：★ ★ ★ **靠环境变量**，★ ★ ★ 不靠 argv ★ ★ ★
    # ★ ★ ★ 原因：★ ★ ★ PyInstaller 冻结后 sys.argv 会被它自己处理（★ ★ ★
    # ★ ★ ★ 参数可能被吞掉/改写，★ ★ ★ 靠 argv 判断**不可靠**）★★★ ★ ★
    # ★ ★ ★ supervisor 启动模块服务时，★ ★ ★ 设 AIHUB_MODULE_ENTRY ★ ★ ★
    module_entry = (os.environ.get("AIHUB_MODULE_ENTRY", "").strip()
                    or os.environ.get("AIHUB_MODULE_NAME", "").strip())
    if module_entry:
        return _run_module_mode(module_entry)
    # ★ ★ 兼容：★ ★ 源码模式下直接传 .py 路径 ★ ★
    if len(sys.argv) > 1 and sys.argv[1].endswith(".py") and "--port" in sys.argv:
        return _run_module_mode(sys.argv[1])

    _bootstrap()
    os.environ.setdefault("PYTHONUNBUFFERED", "1")
    _redirect_data()

    port = int(os.environ.get("AIHUB_PORT") or "8900")
    host = os.environ.get("AIHUB_HOST") or "127.0.0.1"

    import uvicorn
    from hub.server import app

    # ★ ★ ★ 配置导入**必须等建表完成** ★ ★ ★
    # ★ ★ 上一版在 uvicorn.run 之前同步跑，★ ★ ★ 那时 hub_settings 表还没建 ★ ★ ★
    # ★ ★ ⇒ ★ get_setting 直接抛「no such table」，★ ★ ★ 配置写不进去 ★ ★ ★
    # ★ ★ ⇒ ★ 改成挂到 FastAPI 的 startup 钩子（★ ★ 建表迁移都在那之后）★★ ★ ★
    @app.on_event("startup")
    async def _import_settings_after_migrate() -> None:
        try:
            _import_config()
        except Exception as e:      # noqa: BLE001
            print(f"[aihub] ★ 导入配置失败: {e}")

    print(f"[aihub] 启动 http://{host}:{port}")
    uvicorn.run(app, host=host, port=port, log_level="info")
    return 0


if __name__ == "__main__":
    sys.exit(main())
