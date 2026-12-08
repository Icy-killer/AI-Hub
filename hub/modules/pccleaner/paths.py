"""电脑清洁管家 · 路径、扫描边界与**保护清单**。

**全部路径从 ``hub.paths`` 推导**，不写死绝对路径。

★★ 本文件是「安全第一」的落地处：
   - ``PROTECTED_DIRS``：系统目录 / 用户数据目录，**永远不删**
   - ``PROTECTED_FILE_PATTERNS``：钥匙串、.app 本体等文件级保护
   - ``is_protected()``：删除前**再校验一遍**的唯一入口
     （scanner 生成的清单只是「建议」，cleaner 删之前必须重新过这道闸）

扫描边界（防止把机器拖死）：
   - ``MAX_FILES``：一次扫描最多遍历多少个文件（默认 20 万）
   - ``MAX_SECONDS``：一次扫描最多跑多久（默认 180 秒）
   - 两者任一触顶 → 标记 ``truncated``，如实告诉用户「结果不完整」
"""
from __future__ import annotations

import os
import platform
from pathlib import Path

from hub import paths as hub_paths

MODULE_DIR = Path(__file__).resolve().parent

DEFAULT_PORT = 8927

# ── 扫描边界 ────────────────────────────────────────────────
MAX_FILES = 200_000        # 一次扫描最多遍历的文件数
MAX_SECONDS = 180          # 一次扫描最长秒数
MAX_SECONDS_PREVIEW = 20   # 快速预览最长秒数
DRILL_MAX_FILES = 50_000   # 钻取单个目录时的上限
BIGFILE_MIN_MB = 200       # 「大文件」默认门槛

# ── 操作系统判定 ────────────────────────────────────────────
IS_MAC = platform.system() == "Darwin"
IS_WINDOWS = platform.system() == "Windows"
IS_LINUX = platform.system() == "Linux"

HOME = Path.home()


# ================================================================
# ★ 保护清单
# ================================================================
def _safe_set(paths: list[str]) -> set[str]:
    out: set[str] = set()
    for p in paths:
        try:
            out.add(os.path.normpath(os.path.expanduser(p)))
        except Exception:       # noqa: BLE001
            continue
    return out


# ── 1. 系统目录：任何情况下都不碰 ───────────────────────────
# ★ 注意：``/private`` 在列表里，但 ``/tmp`` / ``/var`` 是它的符号链接 ——
#   判断时用「**不解析符号链接**的原始路径」，所以 ``/tmp`` 不会被
#   ``/private`` 误伤（``_norm`` 用 abspath 而非 realpath）。
SYSTEM_PROTECTED = [
    "/System", "/Library", "/usr", "/bin", "/sbin", "/etc", "/var", "/opt",
    "/private", "/dev", "/cores", "/Applications", "/Network",
    "/Volumes/Preboot", "/Volumes/Recovery", "/Volumes/VM",
]

# ★ 这些是「准系统目录」—— 只在**删除**时保护；
#   扫描时（如 ``/tmp`` 找陈旧文件）要能进去看。
#   → 单独拆出来，由 ``_norm`` 的 realpath 兜底判断。
QUASI_SYSTEM_SCAN_OK = {"/tmp", "/var/folders", "/private/tmp"}

# ── 2. 用户数据目录：用户的文件不是「垃圾」 ────────────────
USER_DATA_PROTECTED = [
    "~/Documents", "~/Desktop", "~/Downloads", "~/Pictures", "~/Movies",
    "~/Music", "~/Public", "~/Library/Keychains", "~/Library/Mobile Documents",
    "~/Library/CloudStorage", "~/Library/Messages", "~/Library/Mail",
    "~/Library/Application Support/AddressBook", "~/Library/Calendars",
    "~/Library/Reminders", "~/Library/Preferences/com.apple.loginwindow.plist",
]

# ── 3. 平台相关保护 ────────────────────────────────────────
if IS_MAC:
    EXTRA_PROTECTED = [
        "~/Library/Preferences", "~/Library/Containers/com.apple.mail",
        "/System/Volumes/Data/private/var/db", "~/Library/Group Containers",
    ]
else:
    EXTRA_PROTECTED = [
        "~/AppData/Roaming/Microsoft", "~/AppData/Local/Microsoft",
        "~/Documents and Settings", "C:/Windows", "C:/Program Files",
        "C:/Program Files (x86)", "C:/ProgramData",
    ]

PROTECTED_DIRS = _safe_set(SYSTEM_PROTECTED + USER_DATA_PROTECTED + EXTRA_PROTECTED)

# ── 4. 文件级保护：即使在允许清理的目录里，这些文件也不删 ──
PROTECTED_FILE_PATTERNS = [
    ".app", ".framework", ".bundle", ".pkg", ".dmg", ".mpkg",
    ".keychain", ".kdbx", ".pem", ".key", ".p12", ".cer",
]

# ── 5. 文件名黑名单：数据库 / 索引 / 状态文件（删了软件要重建）──
PROTECTED_FILE_NAMES = {
    "index", "index.db", "data.db", "database", "preferences",
    "prefs.plist", "state.json", "settings.json", "config.json",
}


def _norm(p: str | os.PathLike[str]) -> str:
    """规范化路径（不要求存在）。"""
    try:
        return os.path.normpath(os.path.abspath(os.path.expanduser(str(p))))
    except Exception:       # noqa: BLE001
        return str(p)


def is_protected(path: str | os.PathLike[str], *, for_delete: bool = True,
                 ) -> tuple[bool, str]:
    """★ 判断一个路径是否受保护。返回 ``(是否保护, 原因)``。

    这是**删除前的最后一道闸**。规则：
      1. 路径本身在保护目录里 → 保护
      2. 路径**位于**某个保护目录**之内**（如 ``~/Downloads/x/y``）→ 保护
      3. 扩展名命中保护后缀（``.app`` 本体等）→ 保护
      4. 文件名命中黑名单（数据库/索引）→ 保护

    ★ ``for_delete=False`` 时只做**软**判断（只查目录级保护，不查扩展名/文件名）——
      用来给「只读清单」用（比如列出 ``/Applications`` 下的应用体积）。
      这时返回的 ``risk`` 仍然是 ``protected``，**不代表可以删**。
    """
    p = _norm(path)
    if not p or p in ("/", ""):
        return True, "根目录"

    # 0) 准系统目录（/tmp 等）：扫描可以进；目录本身删不掉，
    #    但**里面的单个过期文件是可删的**（否则 /tmp 永远清不掉）
    if p in QUASI_SYSTEM_SCAN_OK:
        if not for_delete:
            return False, ""
        return True, f"系统临时目录（目录本身不可删除）：{p}"
    for quasi in QUASI_SYSTEM_SCAN_OK:
        if p.startswith(quasi + os.sep):
            # 目录本身 → 保护；里面的东西 → 放行（由扩展名/文件名规则继续把关）
            if not for_delete:
                return False, ""
            continue

    # 1/2：目录保护（注意前缀匹配要带分隔符，避免 /LibraryX 误判）
    for prot in PROTECTED_DIRS:
        if p == prot:
            return True, f"保护目录：{prot}"
        if p.startswith(prot + os.sep):
            return True, f"位于保护目录内：{prot}"

    if not for_delete:
        return False, ""

    # 3：扩展名保护
    suffix = Path(p).suffix.lower()
    if suffix in PROTECTED_FILE_PATTERNS:
        return True, f"受保护的文件类型：{suffix}"

    # 4：文件名黑名单
    if Path(p).name.lower() in PROTECTED_FILE_NAMES:
        return True, f"受保护的文件名：{Path(p).name}"

    return False, ""


def is_protected_dir(path: str | os.PathLike[str]) -> bool:
    """只要是受保护目录（或在其中）就 True。"""
    return is_protected(path)[0]


# ================================================================
# 垃圾候选路径（★ 全部是「缓存类」，删了会自己重建）
# ================================================================
def _cands() -> list[dict[str, str]]:
    """返回候选清理点。``pattern`` 支持 ``*``（只匹配一层目录名）。"""
    h = str(HOME)
    mac: list[dict[str, str]] = [
        {"pattern": f"{h}/Library/Caches/*", "category": "应用缓存", "risk": "safe"},
        {"pattern": f"{h}/Library/Logs/*", "category": "日志文件", "risk": "safe"},
        {"pattern": f"{h}/Library/Saved Application State/*",
         "category": "应用状态快照", "risk": "caution"},
        {"pattern": f"{h}/Library/Application Support/*/Cache",
         "category": "应用内置缓存", "risk": "safe"},
        {"pattern": f"{h}/Library/Application Support/Code/Cache",
         "category": "VS Code 缓存", "risk": "safe"},
        {"pattern": f"{h}/Library/Developer/Xcode/DerivedData",
         "category": "Xcode 编译产物", "risk": "safe"},
        {"pattern": f"{h}/Library/Developer/Xcode/Archives",
         "category": "Xcode 归档", "risk": "manual"},
        {"pattern": f"{h}/Library/Developer/CoreSimulator/Caches",
         "category": "模拟器缓存", "risk": "safe"},
        {"pattern": f"{h}/Library/Containers/*/Data/Library/Caches",
         "category": "沙盒应用缓存", "risk": "safe"},
        {"pattern": f"{h}/Library/Caches/com.google.Chrome/*",
         "category": "Chrome 缓存", "risk": "safe"},
        {"pattern": f"{h}/Library/Caches/Microsoft Edge/*",
         "category": "Edge 缓存", "risk": "safe"},
        {"pattern": f"{h}/Library/Caches/com.apple.Safari/*",
         "category": "Safari 缓存", "risk": "caution"},
        {"pattern": f"{h}/Library/Caches/com.tencent.xinWeChat",
         "category": "微信缓存", "risk": "caution"},
        {"pattern": f"{h}/Library/Caches/com.tencent.WeWorkMac",
         "category": "企业微信缓存", "risk": "caution"},
        {"pattern": f"{h}/.npm/_cacache", "category": "npm 缓存", "risk": "safe"},
        {"pattern": f"{h}/.cache/pip", "category": "pip 缓存", "risk": "safe"},
        {"pattern": f"{h}/.gradle/caches", "category": "Gradle 缓存", "risk": "safe"},
        {"pattern": f"{h}/.m2/repository", "category": "Maven 仓库", "risk": "safe"},
        {"pattern": f"{h}/.cargo/registry/cache", "category": "Cargo 缓存", "risk": "safe"},
        {"pattern": f"{h}/.cache/huggingface", "category": "HuggingFace 缓存", "risk": "caution"},
        {"pattern": f"{h}/Library/Application Support/Google/Chrome/Default/Application Cache",
         "category": "Chrome 网页缓存", "risk": "safe"},
        {"pattern": f"{h}/.Trash/*", "category": "回收站", "risk": "caution"},
    ]
    win: list[dict[str, str]] = [
        {"pattern": f"{h}/AppData/Local/Temp/*", "category": "临时文件", "risk": "safe"},
        {"pattern": f"{h}/AppData/Local/Microsoft/Windows/INetCache",
         "category": "IE/系统网页缓存", "risk": "safe"},
        {"pattern": f"{h}/AppData/Local/Microsoft/Windows/Explorer",
         "category": "缩略图缓存", "risk": "safe"},
        {"pattern": f"{h}/AppData/Local/Google/Chrome/User Data/Default/Cache",
         "category": "Chrome 缓存", "risk": "safe"},
        {"pattern": f"{h}/AppData/Local/Microsoft/Edge/User Data/Default/Cache",
         "category": "Edge 缓存", "risk": "safe"},
        {"pattern": f"{h}/AppData/Roaming/npm-cache", "category": "npm 缓存", "risk": "safe"},
        {"pattern": f"{h}/AppData/Local/pip/Cache", "category": "pip 缓存", "risk": "safe"},
        {"pattern": f"{h}/.gradle/caches", "category": "Gradle 缓存", "risk": "safe"},
        {"pattern": f"{h}/$Recycle.Bin", "category": "回收站", "risk": "caution"},
    ]
    return mac if IS_MAC else win


JUNK_CANDIDATES = _cands()


# ── 用户一级目录（体积排序用；★ 只看不删）──────────────────
def user_top_dirs() -> list[Path]:
    h = HOME
    names = ["Desktop", "Documents", "Downloads", "Movies", "Music",
             "Pictures", "Public", "Applications", "Library"]
    return [h / n for n in names if (h / n).exists()]


def app_dirs() -> list[Path]:
    out: list[Path] = []
    for p in (Path("/Applications"), HOME / "Applications"):
        if p.is_dir():
            out.append(p)
    return out


# ── 开机启动项目录 ──────────────────────────────────────────
def launch_dirs() -> list[Path]:
    """默认扫描的启动项目录（★ 不含系统自带的 900+ 项）。"""
    h = HOME
    if IS_MAC:
        # ★ 注意：``/System/Library/LaunchAgents`` 有 900+ 个系统项，
        #   全列出来会把清单淹没，而且它们全是系统自带、不该动 → 默认不扫。
        return [
            h / "Library/LaunchAgents",
            Path("/Library/LaunchAgents"),
            Path("/Library/LaunchDaemons"),
        ]
    return [
        h / "AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup",
        Path(r"C:/ProgramData/Microsoft/Windows/Start Menu/Programs/Startup"),
    ]


def system_launch_dirs() -> list[Path]:
    """系统自带的启动项目录（单独列，不进默认清单）。"""
    if IS_MAC:
        return [
            Path("/System/Library/LaunchAgents"),
            Path("/System/Library/LaunchDaemons"),
        ]
    return [Path(r"C:/Windows/System32/Tasks")]


# ── 临时目录 ────────────────────────────────────────────────
def temp_dirs() -> list[Path]:
    if IS_MAC:
        return [Path("/tmp"), Path("/private/tmp"), Path("/var/folders")]
    return [Path(os.environ.get("TEMP", r"C:/Windows/Temp"))]


# ── 回收站目录 ──────────────────────────────────────────────
def trash_dirs() -> list[Path]:
    """macOS 有 ``~/.Trash`` + 各卷的 ``.Trashes/<uid>``；Windows 有 ``$Recycle.Bin``。"""
    if IS_MAC:
        out: list[Path] = [HOME / ".Trash"]
        uid = os.getuid()
        # 挂载卷里的回收站
        for base in (Path("/Volumes"),):
            if base.is_dir():
                try:
                    for vol in base.iterdir():
                        if vol.is_dir():
                            out.append(vol / ".Trashes" / str(uid))
                except OSError:
                    continue
        return out
    return [Path(r"C:/$Recycle.Bin")]


def data_dir() -> Path:
    return hub_paths.DATA_DIR / "pccleaner"


def ensure_dirs() -> None:
    data_dir().mkdir(parents=True, exist_ok=True)
