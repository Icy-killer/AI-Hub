"""贾虎 AI 工作台 · 应用注册表。

**声明式注册的加载与校验。** 新增应用只改 `registry.yaml`，不改任何代码。

设计要点：
  - 加载失败要说清「哪一条、哪个字段、为什么」，而不是抛一个栈
  - 校验失败就拒绝启动（宁可不起，也别半残）
  - 注册表只描述「应用是什么」，不描述「怎么跑」——那是 supervisor 的事
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from . import paths

# 分组定义：决定左侧导航的顺序与显示。
# key 是 registry.yaml 里写的 category，值是 (显示名, 图标, 说明)
CATEGORIES: list[tuple[str, str, str]] = [
    ("today", "☀️", "今日概览"),
    ("work", "💼", "工作"),
    ("life", "🌿", "生活"),
    ("invest", "📈", "投资"),
    ("creation", "🎨", "创作"),
    ("media", "🎬", "音视频"),
    ("system", "⚙️", "系统与引擎"),
]
CATEGORY_ORDER = [c[0] for c in CATEGORIES]
CATEGORY_META = {c[0]: {"icon": c[1], "desc": c[2]} for c in CATEGORIES}

# 应用形态
KINDS = {"service", "page", "native", "module"}

# id 合法性：只允许小写字母、数字、下划线、连字符
_ID_MAX = 64


class RegistryError(Exception):
    """注册表有问题。message 里必须写清是哪条、哪个字段。"""


@dataclass
class AppSpec:
    """一个已注册应用的完整描述。"""

    id: str
    name: str
    category: str
    icon: str = "📦"
    purpose: str = ""
    desc: str = ""
    kind: str = "service"
    path: str = ""
    entry: str = ""
    args: list[str] = field(default_factory=list)
    port: int | None = None
    health: str = "/"
    url: str = ""
    managed: bool = True
    python: bool = False
    python_bin: str = ""
    stop_hint: str = ""
    builtin: bool = False
    env: dict[str, str] = field(default_factory=dict)
    managed_only: bool = False   # True = 只看状态，不提供启动入口
    theme: dict[str, str] = field(default_factory=dict)   # 卡片专属配色
    dev_date: str = ""           # 开发时间
    version: str = ""            # 版本号
    raw: dict[str, Any] = field(default_factory=dict)

    # ---- 派生属性 ----

    @property
    def abs_path(self) -> Path | None:
        return Path(self.path).expanduser() if self.path else None

    @property
    def abs_entry(self) -> Path | None:
        """启动入口的绝对路径。"""
        if not self.path:
            return None
        base = Path(self.path).expanduser()
        return base / self.entry if self.entry else base

    @property
    def is_service(self) -> bool:
        return self.kind == "service"

    @property
    def health_url(self) -> str | None:
        if not self.port:
            return None
        base = self.url.rstrip("/") if self.url else f"http://127.0.0.1:{self.port}"
        # url 若已含路径则只补 health 的尾段
        if self.url and self.url.rstrip("/") != f"http://127.0.0.1:{self.port}":
            return base + self.health
        return base + (self.health if self.health.startswith("/") else "/" + self.health)

    def to_dict(self) -> dict[str, Any]:
        """给前端用的精简描述（不含本地绝对路径的敏感信息）。"""
        return {
            "id": self.id,
            "name": self.name,
            "category": self.category,
            "icon": self.icon,
            "purpose": self.purpose,
            "desc": self.desc,
            "kind": self.kind,
            "url": self.url,
            "port": self.port,
            "managed": self.managed,
            "builtin": self.builtin,
            "stop_hint": self.stop_hint,
            "theme": self.theme,
            "dev_date": self.dev_date,
            "version": self.version,
        }


@dataclass
class Registry:
    """加载后的注册表。"""

    version: int
    apps: list[AppSpec]
    source_file: Path
    warnings: list[str] = field(default_factory=list)

    def by_id(self, app_id: str) -> AppSpec | None:
        for a in self.apps:
            if a.id == app_id:
                return a
        return None

    def remove(self, app_id: str) -> AppSpec | None:
        """从注册表里移除一个应用（并写回文件）。

        返回被移除的条目；找不到返回 ``None``。
        写回时**保留原有 YAML 结构**（只动 apps 列表），不重新序列化整个文件 ——
        否则注释和字段顺序全丢，diff 会变得没法看。
        """
        spec = self.by_id(app_id)
        if spec is None:
            return None
        self.apps = [a for a in self.apps if a.id != app_id]
        _rewrite_apps(self.source_file, app_id)
        return spec

    def restore(self, entry: dict[str, Any]) -> bool:
        """把一个条目加回注册表（撤销删除用）。"""
        if self.by_id(entry.get("id", "")):
            return False
        self.apps.append(_parse_app(entry, len(self.apps)))
        _rewrite_apps(self.source_file, None, append=entry)
        return True

    def by_category(self, category: str) -> list[AppSpec]:
        return [a for a in self.apps if a.category == category]

    def grouped(self) -> list[dict[str, Any]]:
        """按 CATEGORIES 顺序分组，供前端渲染左导航。"""
        out: list[dict[str, Any]] = []
        for cat in CATEGORY_ORDER:
            items = self.by_category(cat)
            if not items:
                continue
            out.append({
                "category": cat,
                "icon": CATEGORY_META[cat]["icon"],
                "desc": CATEGORY_META[cat]["desc"],
                "apps": [a.to_dict() for a in items],
            })
        # 兜底：注册了但没在 CATEGORIES 里的分类
        known = set(CATEGORY_ORDER)
        for a in self.apps:
            if a.category not in known:
                for g in out:
                    if g["category"] == a.category:
                        g["apps"].append(a.to_dict())
                        break
                else:
                    out.append({
                        "category": a.category,
                        "icon": "📦",
                        "desc": "",
                        "apps": [a.to_dict()],
                    })
        return out


# ---------------------------------------------------------------- 校验

def _require(entry: dict[str, Any], field_name: str, where: str) -> Any:
    if field_name not in entry or entry[field_name] in (None, ""):
        raise RegistryError(f"{where}: 缺少必填字段 `{field_name}`")
    return entry[field_name]


def _validate_id(app_id: str, where: str) -> None:
    if len(app_id) > _ID_MAX:
        raise RegistryError(f"{where}: id 太长（{len(app_id)} > {_ID_MAX}）")
    ok = all(c.islower() or c.isdigit() or c in "_-" for c in app_id)
    if not ok:
        raise RegistryError(
            f"{where}: id `{app_id}` 非法——只允许小写字母、数字、下划线、连字符"
        )


def _parse_app(entry: dict[str, Any], idx: int) -> AppSpec:
    where = f"apps[{idx}]"
    if not isinstance(entry, dict):
        raise RegistryError(f"{where}: 每条应用必须是字典，实际是 {type(entry).__name__}")

    app_id = str(_require(entry, "id", where))
    _validate_id(app_id, where)

    kind = str(entry.get("kind", "service"))
    if kind not in KINDS:
        raise RegistryError(
            f"{where} (id={app_id}): kind `{kind}` 非法，只能是 {sorted(KINDS)}"
        )

    category = str(_require(entry, "category", where))
    if category not in CATEGORY_META:
        raise RegistryError(
            f"{where} (id={app_id}): category `{category}` 未定义，"
            f"可用：{sorted(CATEGORY_META)}"
        )

    name = str(_require(entry, "name", where))

    port = entry.get("port")
    if port is not None:
        try:
            port = int(port)
        except (TypeError, ValueError):
            raise RegistryError(f"{where} (id={app_id}): port 必须是数字，实际 {port!r}")
        if not (1 <= port <= 65535):
            raise RegistryError(f"{where} (id={app_id}): port {port} 超出合法范围")

    path = str(entry.get("path") or "")
    managed_only = bool(entry.get("managed_only", False))
    if kind in ("service", "native") and not path and not managed_only:
        raise RegistryError(
            f"{where} (id={app_id}): kind=`{kind}` 必须有 `path` 字段"
        )
    if path:
        p = Path(path).expanduser()
        if not p.exists():
            raise RegistryError(
                f"{where} (id={app_id}): path 不存在 —— {p}"
            )

    entry_path = str(entry.get("entry") or "")
    if kind == "service" and not entry_path and not managed_only:
        raise RegistryError(
            f"{where} (id={app_id}): kind=`service` 必须有 `entry` 字段"
        )
    if entry_path and path:
        full = Path(path).expanduser() / entry_path
        if not full.exists():
            raise RegistryError(
                f"{where} (id={app_id}): entry 不存在 —— {full}"
            )

    if kind == "service" and not port:
        raise RegistryError(
            f"{where} (id={app_id}): kind=`service` 必须有 `port` 字段"
        )

    url = str(entry.get("url") or "")
    if kind == "page" and not url:
        raise RegistryError(
            f"{where} (id={app_id}): kind=`page` 必须有 `url` 字段"
        )

    args = entry.get("args") or []
    if isinstance(args, str):
        args = [args]
    if not isinstance(args, list):
        raise RegistryError(f"{where} (id={app_id}): args 必须是列表")

    env = entry.get("env") or {}
    if not isinstance(env, dict):
        raise RegistryError(f"{where} (id={app_id}): env 必须是字典")

    return AppSpec(
        id=app_id,
        name=name,
        category=category,
        icon=str(entry.get("icon") or "📦"),
        purpose=str(entry.get("purpose") or ""),
        desc=str(entry.get("desc") or ""),
        kind=kind,
        path=path,
        entry=entry_path,
        args=[str(a) for a in args],
        port=port,
        health=str(entry.get("health") or "/"),
        url=url,
        managed=bool(entry.get("managed", True)),
        python=bool(entry.get("python", False)),
        python_bin=str(entry.get("python_bin") or ""),
        stop_hint=str(entry.get("stop_hint") or ""),
        builtin=bool(entry.get("builtin", False)),
        env={str(k): str(v) for k, v in env.items()},
        managed_only=bool(entry.get("managed_only", False)),
        theme={str(k): str(v) for k, v in (entry.get("theme") or {}).items()},
        dev_date=str(entry.get("dev_date") or ""),
        version=str(entry.get("version") or ""),
        raw=entry,
    )


# ---------------------------------------------------------------- 加载

#: ★ ★ ★ 端口偏移（★ ★ 环境变量 ``AIHUB_PORT_OFFSET``）★★★ ★
#: ★ ★ 默认 0（★ 开发版）★ ★；★ ★ 桌面版设成 100（★ ★ 8913 → 9013）★ ★ ★
def port_offset() -> int:
    """★ ★ 当前进程生效的端口偏移。★ ★

    ★ ★ 为什么要有：★ ★ ★ 打包版与开发版端口重叠会互相串扰 ★ ★ ★
    ★ ★ ★ ⇒ ★ 前端频繁闪动 / 服务状态错乱 / 两个 hub 抢同一数据库 ★ ★ ★
    """
    import os
    try:
        return int(os.environ.get("AIHUB_PORT_OFFSET") or "0")
    except ValueError:
        return 0


def _apply_port_offset(spec: "AppSpec", off: int) -> None:
    """★ ★ 把偏移应用到 spec（★ ★ 端口、★ ★ 命令行参数、★ ★ URL 都算）★★ ★"""
    if not off:
        return
    # 1. 端口字段
    if spec.port:
        spec.port += off
    # 2. 命令行参数里的 --port N
    if spec.args:
        new_args: list[Any] = []
        i = 0
        while i < len(spec.args):
            a = spec.args[i]
            new_args.append(a)
            # ★ ★ 形如 ``--port`` 后跟一个数字 ★ ★
            if a == "--port" and i + 1 < len(spec.args):
                try:
                    # ★ ★ 保持**字符串**类型（★ ★ 服务端 argparse 收字符串更稳）★★ ★
                    new_args.append(str(int(spec.args[i + 1]) + off))
                except (TypeError, ValueError):
                    new_args.append(spec.args[i + 1])
                i += 2
                continue
            # ★ ★ 形如 ``--port=8913`` ★ ★
            if isinstance(a, str) and a.startswith("--port="):
                try:
                    new_args.append(f"--port={int(a.split('=', 1)[1]) + off}")
                except ValueError:
                    new_args.append(a)
                i += 1
                continue
            i += 1
        spec.args = new_args
    # 3. URL
    if spec.url and spec.port:
        for old in range(spec.port - off, spec.port):
            if f":{old}" in spec.url:
                spec.url = spec.url.replace(f":{old}", f":{spec.port}")
                break


def load(path: Path | None = None) -> Registry:
    """加载并校验注册表。任何问题都抛 RegistryError，且信息要能定位到具体条目。"""
    # ★ ★ ★ 2026-12-09：★ ★ ★ 注册表有**多个可能位置** ★ ★ ★
    # ★ ★ ★ · 开发环境：★ ★ ★ <ROOT>/registry.yaml ★ ★ ★
    # ★ ★ ★ · 打包后：★ ★ ★ <ROOT>/registry.yaml **可能是目录**（★ ★ ★ PyInstaller 收的）★★ ★ ★
    # ★ ★ ★ ★ ★   里面才有真正的 registry.yaml ★ ★ ★ ★ ★
    # ★ ★ ★ · 打包后：★ ★ ★ <ROOT>/hub/registry.yaml（★ ★ ★ build_desktop 拷的）★★ ★ ★
    # ★ ★ ★ ⇒ ★ ★ ★ 依次试，★ ★ ★ 找到第一个能解析的就用 ★ ★ ★
    candidates: list[Path] = []
    if path is not None:
        candidates.append(path)
    else:
        candidates.append(paths.REGISTRY_FILE)
        _root = paths.ROOT
        candidates.append(_root / "registry.yaml" / "registry.yaml")
        candidates.append(_root / "hub" / "registry.yaml")
        candidates.append(_root / "hub" / "registry.yaml" / "registry.yaml")

    reg_file: Path | None = None
    for _c in candidates:
        if not _c.exists():
            continue
        if _c.is_dir():
            _inner = _c / _c.name
            if _inner.is_file():
                reg_file = _inner
                break
            continue
        reg_file = _c
        break
    if reg_file is None:
        raise RegistryError("注册表文件不存在（找过："
                            + " | ".join(str(c) for c in candidates) + "）")

    try:
        raw = yaml.safe_load(reg_file.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise RegistryError(f"注册表 YAML 解析失败：{e}") from e

    if not isinstance(raw, dict):
        raise RegistryError(f"注册表顶层必须是字典，实际是 {type(raw).__name__}")

    version = raw.get("version", 1)
    entries = raw.get("apps")
    if not isinstance(entries, list):
        raise RegistryError("注册表缺少 `apps` 列表，或它不是列表")

    apps: list[AppSpec] = []
    seen: dict[str, int] = {}
    warnings: list[str] = []

    for idx, e in enumerate(entries):
        spec = _parse_app(e, idx)
        if spec.id in seen:
            raise RegistryError(
                f"apps[{idx}]: id `{spec.id}` 与 apps[{seen[spec.id]}] 重复"
            )
        seen[spec.id] = idx
        apps.append(spec)

    # ★ ★ ★ 应用端口偏移（★ ★ 桌面版与开发版隔离）★★★ ★
    off = port_offset()
    if off:
        for spec in apps:
            _apply_port_offset(spec, off)

    # ★ ★ ★ 打包版的模块路径要指向**安装包内部** ★ ★ ★
    # ★ ★ registry.yaml 里的 path 是**开发机的绝对路径**（★ /Users/xxx/AI-Hub/...）★★ ★
    # ★ ★ ⇒ ★ 打包版启动服务时会去找开发机目录 ★ ★ ★ ⇒ ★ 启动失败 ★ ★ ★
    # ★ ★ ⇒ ★ 改成相对 hub 包的路径（★ ★ 打包后 hub 在 _internal/hub）★★ ★
    if off:
        import sys as _sys
        for spec in apps:
            if not spec.path:
                continue
            old_path = Path(spec.path).expanduser()
            # ★ ★ 找 ``<hub包父目录>/hub/modules/<id>`` ★ ★
            for cand in (paths.ROOT / "hub" / "modules" / spec.id,
                         paths.ROOT / "modules" / spec.id):
                if cand.exists():
                    spec.path = str(cand)
                    break
            else:
                # ★ ★ 兜底：★ ★ 从旧 path 里取 modules 之后的部分 ★ ★
                try:
                    rel = old_path.relative_to(old_path.parents[1])
                    cand = paths.ROOT / "hub" / rel
                    if cand.exists():
                        spec.path = str(cand)
                except Exception:      # noqa: BLE001
                    pass

            # ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★
            # ★ ★ ★ 关键三件事（★ ★ 打包版起模块服务的全部要点）★★★ ★
            # ★ ★ ★ ① python_bin 指向开发机的 .venv，★ ★ 打包版没有 venv ★ ★
            # ★ ★ ★    ⇒ 改用**当前进程的解释器**（★ 打包后就是 aihub-backend）★★ ★
            # ★ ★ ★ ② 模块入口靠 ``AIHUB_MODULE_ENTRY`` 传（★ ★ 冻结后 argv 会被吞）★★ ★
            # ★ ★ ★ ③ 命令行里的 .py 路径要**去掉**（★ 免得被当脚本参数）★★ ★
            # ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★ ★
            # ★ ★ ★ 2026-12-09：★ ★ ★ **不要**用 ``if spec.python:`` 把关 ★ ★ ★
            # ★ ★ ★ （★ ★ ★ handwriting 的 registry 里**没有** ``python:`` 字段，★★ ★ ★
            # ★ ★ ★ ★ ★ 整个 env 赋值块被跳过，★ ★ ★ ★ ★ 模块名/入口都没设）★★★ ★ ★
            # ★ ★ ★ ⇒ ★ ★ ★ 只要有模块路径就都要设 ★ ★ ★
            if spec.path:
                spec.python_bin = _sys.executable
                spec.env = dict(spec.env or {})
                # ★ ★ ★ 入口路径按 registry 的 entry 字段算，★ ★ ★
                # ★ ★ ★ 不能硬编码 server.py（★ ★ ★ handwriting 是 main_entry.py）★★★ ★ ★
                _entry_file = (spec.entry or "server.py").strip()
                entry_path = paths.ROOT / "hub" / "modules" / spec.id / _entry_file
                if entry_path.exists():
                    spec.env["AIHUB_MODULE_ENTRY"] = str(entry_path)
                # ★ ★ ★ 2026-12-08：★ ★ ★ 同时给**模块名** ★ ★ ★
                # ★ ★ ★ （★ ★ ★ 打包后磁盘上**没有 .py 文件**（★ ★ ★ 收进归档了）★★ ★ ★
                # ★ ★ ★ ★ ★ ⇒ ★ ★ ★ 只能按模块名 import ★ ★ ★ ★ ★
                # ★ ★ ★ 模块名按 registry 的 entry 字段推导，★ ★ ★
                # ★ ★ ★ 不能硬编码 ``.server``（★ ★ ★ handwriting 的入口是 main_entry.py）★★★ ★ ★
                _entry = _entry_file
                if _entry.endswith(".py"):
                    _entry = _entry[:-3]
                # ★ ★ ★ 入口在子目录时（★ ★ ★ 如 server/app.py）★ ★ ★ ★ ★
                # ★ ★ ★ 模块名要带上子包：★ ★ ★ hub.modules.<id>.server.app ★ ★ ★ ★ ★
                _entry = _entry.replace("/", ".").replace("\\", ".")
                spec.env["AIHUB_MODULE_NAME"] = f"hub.modules.{spec.id}.{_entry}"
                spec.env["AIHUB_MODULE_ID"] = spec.id
                # ★ ★ ★ 2026-12-10 修：★ ★ ★ **告诉模块服务统一库在哪** ★ ★ ★
                # ★ ★ ★ 打包版里模块服务是**独立进程**，★ ★ ★ 拿不到 hub.paths 的重定向，★★ ★ ★
                # ★ ★ ★ 而 trading 自己的路径解析在冻结态会退回老的独立库（ai_trader.db），★★ ★ ★
                # ★ ★ ★ ⇒ 用户看到「自选股/持仓全空」，★ ★ ★ 其实数据在统一库里好好的。★★ ★ ★
                # ★ ★ ★ ⇒ 这里把 hub.db 的**真实位置**传给模块进程。★★ ★ ★
                # ★ ★ ★ 注意用 DATA_DIR 而不是 DB_FILE：★★ ★ ★
                # ★ ★ ★ DATA_DIR 是**运行时**算的（_redirect_data 会改它），★★ ★ ★
                # ★ ★ ★ DB_FILE 是导入时的常量，★ ★ ★ 重定向之后它**还是旧值**。★★ ★ ★
                try:
                    _db_file = Path(paths.DATA_DIR) / "hub.db"
                    spec.env["AIHUB_DB_FILE"] = str(_db_file)
                    spec.env["AIHUB_DATA_DIR"] = str(paths.DATA_DIR)
                except Exception:
                    pass
                spec.args = [a for a in spec.args
                             if not (isinstance(a, str) and a.endswith(".py"))]

    # 端口冲突检查：两个应用抢同一端口会让状态灯永远互相干扰
    by_port: dict[int, list[str]] = {}
    for a in apps:
        if a.port:
            by_port.setdefault(a.port, []).append(a.id)
    for port, ids in by_port.items():
        if len(ids) > 1:
            warnings.append(
                f"端口 {port} 被多个应用占用：{', '.join(ids)}——状态灯会互相干扰"
            )

    return Registry(
        version=int(version),
        apps=apps,
        source_file=reg_file,
        warnings=warnings,
    )


def load_or_empty(path: Path | None = None) -> Registry:
    """加载失败时返回空注册表而不是炸掉——给只读场景用（如图例渲染）。"""
    try:
        return load(path)
    except RegistryError:
        return Registry(version=0, apps=[], source_file=path or paths.REGISTRY_FILE)


# ---------------------------------------------------------------- 注册表写回

def _rewrite_apps(reg_file: Path, remove_id: str | None = None,
                  append: dict[str, Any] | None = None) -> None:
    """改注册表文件里的 apps 列表，尽量保住原来的排版和注释。

    做法：按「顶层缩进 2 空格 + ``- id:``」切块，
    删掉/追加目标块，其余原样写回。注释和字段顺序都不动。
    """
    text = reg_file.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)

    # 找 apps: 之后所有条目块的起止
    start = None
    for i, ln in enumerate(lines):
        if ln.startswith("apps:"):
            start = i + 1
            break
    if start is None:
        raise RegistryError("注册表里找不到 `apps:`")
    # 条目块：从 "  - id:" 开始，到下一个同级条目为止
    # （顶层键如 "  # ====" 注释块仍属于最后一个条目）
    blocks: list[tuple[int, int, str]] = []   # (起, 止, id)
    cur_start = None
    cur_id = ""
    for i in range(start, len(lines)):
        ln = lines[i]
        if ln.startswith("  - "):
            if cur_start is not None:
                blocks.append((cur_start, i, cur_id))
            cur_start = i
            cur_id = ""
            if ln.startswith("  - id:"):
                cur_id = ln[len("  - id:"):].strip()
        elif cur_start is not None:
            # 非同级条目：属于当前块的尾部（注释/空行/嵌套字段）
            continue
        else:
            # apps 之后遇到顶层键 → 结束
            if ln.strip() and not ln.startswith(" "):
                break
    if cur_start is not None:
        blocks.append((cur_start, len(lines), cur_id))

    if remove_id:
        kept = [b for b in blocks if b[2] != remove_id]
        if len(kept) == len(blocks):
            raise RegistryError(f"注册表里没有 id=`{remove_id}` 的条目")
        # 删掉目标块，其余原样保留
        drop = next((b for b in blocks if b[2] == remove_id), None)
        if drop is not None:
            s, e, _ = drop
            lines = lines[:s] + lines[e:]
        else:
            raise RegistryError(f"注册表里没有 id=`{remove_id}` 的条目")

    if append:
        # 追加一个条目。safe_dump 默认不带换行分隔多个键，要用
        # explicit_start / 自己拼，或者用 yaml.dump 后再修缩进。
        new_block = yaml.safe_dump(
            append, allow_unicode=True, sort_keys=False,
            default_flow_style=False, width=4096)
        # 缩进成列表项：首行 "  - key: value"，其余行 "    key: value"
        # （列表项本身占 2 空格，键值还要再缩进 2 空格）
        chunk_lines = new_block.rstrip("\n").split("\n")
        chunk = ["  - " + chunk_lines[0] + "\n"]
        for ln in chunk_lines[1:]:
            chunk.append("    " + ln + "\n")

        # ★ 必须插在 apps 列表**内部**（最后一个条目块之后），
        # 不能追加到文件末尾 —— 末尾可能有顶层注释/键，追加会破坏列表结构。
        if blocks:
            insert_at = blocks[-1][1]        # 最后一个块的结束行
            # 往前跳过尾随的空行，插在最后一条实际内容之后
            while insert_at > start and not lines[insert_at - 1].strip():
                insert_at -= 1
        else:
            insert_at = start
        lines = lines[:insert_at] + chunk + lines[insert_at:]

    reg_file.write_text("".join(lines), encoding="utf-8")
