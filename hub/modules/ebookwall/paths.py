"""下载中心 · 路径、容量上限与保存规则。

**全部路径从 ``hub.paths`` 推导**，不写死绝对路径。

★★ 安全约定：
   - 下载只落到 ``data/ebookwall/`` 下面，按类型分子目录
     （``epub/`` · ``images/`` · ``docs/`` · ``software/`` · ``games/`` · ``music/``）
   - 任何文件名都过 ``safe_filename()``（去非法字符、去路径分隔符）
   - 文件大小上限：EPUB ≤ ``MAX_EPUB_MB``，图片 ≤ ``MAX_IMAGE_MB``，
     其余类型 ≤ ``MAX_OTHER_MB``
   - ★ **只做静态检查** —— 绝不执行下载内容，绝不解压到工作区之外
"""
from __future__ import annotations

import re
from pathlib import Path

from hub import paths as hub_paths

MODULE_DIR = Path(__file__).resolve().parent

DEFAULT_PORT = 8928

# ── 容量上限（可配）─────────────────────────────────────────
MAX_EPUB_MB = 50          # EPUB 上限 50MB
MAX_IMAGE_MB = 30         # 图片上限 30MB
MAX_OTHER_MB = 200        # 资料 / 软件 / 游戏 / 音乐 上限 200MB
MAX_ENTRIES = 500         # 搜索结果单页最多返回条数

#: 压缩炸弹判定阈值：解压总大小 / 压缩文件大小 超过这个倍数 → 可疑
ZIP_BOMB_RATIO = 100.0
#: 解压后总大小上限（单个文件）
ZIP_MAX_UNCOMPRESSED_MB = 300
#: zip 内条目数上限
ZIP_MAX_ENTRIES = 5000

#: zip 内出现这些扩展名 → 可疑（脚本 / 可执行）
DANGEROUS_EXTS = {
    ".js", ".exe", ".sh", ".bat", ".cmd", ".vbs", ".ps1", ".com", ".scr",
    ".msi", ".dll", ".so", ".dylib", ".jar", ".apk", ".app", ".deb", ".rpm",
    ".hta", ".cpl", ".pif", ".reg", ".lnk", ".wsf", ".wsh", ".py", ".rb",
    ".php", ".jsp", ".asp",
}

#: 图片类型允许的扩展名
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tiff", ".tif", ".avif"}

#: EPUB 允许的容器名
EPUB_EXTS = {".epub"}

#: 资料文件允许的扩展名（★ 2026-12-07 新增）
DOC_EXTS = {".pdf", ".epub", ".mobi", ".azw3", ".djvu", ".txt", ".md",
            ".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx", ".csv",
            ".zip", ".tar", ".gz", ".7z", ".rtf", ".odt", ".ods"}

#: 软件允许的扩展名（★ 2026-12-07 新增）
SOFTWARE_EXTS = {".exe", ".msi", ".dmg", ".pkg", ".deb", ".rpm", ".appimage",
                 ".apk", ".zip", ".tar.gz", ".gz", ".bin", ".run", ".jar",
                 ".app", ".snap", ".flatpak"}

#: 游戏允许的扩展名（★ 2026-12-07 新增）
GAME_EXTS = {".exe", ".msi", ".dmg", ".zip", ".7z", ".rar", ".appimage",
             ".deb", ".rpm", ".apk", ".iso", ".html", ".swf", ".jar", ".nsi",
             ".exe.zip", ".gog", ".rom"}

#: 音乐允许的扩展名（★ 2026-12-07 新增）
MUSIC_EXTS = {".mp3", ".flac", ".wav", ".ogg", ".oga", ".m4a", ".aac", ".wma",
              ".opus", ".aiff", ".ape", ".mid", ".midi", ".mod", ".s3m"}


def data_dir() -> Path:
    """本模块的数据根目录（``~/AI-Hub/data/ebookwall/``）。"""
    return hub_paths.DATA_DIR / "ebookwall"


def epub_dir() -> Path:
    return data_dir() / "epub"


def image_dir() -> Path:
    return data_dir() / "images"


def doc_dir() -> Path:
    """资料文件（PDF / 论文 / 说明书）。"""
    return data_dir() / "docs"


def software_dir() -> Path:
    """软件安装包。"""
    return data_dir() / "software"


def game_dir() -> Path:
    """游戏。"""
    return data_dir() / "games"


def music_dir() -> Path:
    """音乐。"""
    return data_dir() / "music"


#: 资源类型 → 子目录
KIND_DIRS = {
    "epub": epub_dir,
    "ebook": epub_dir,
    "image": image_dir,
    "document": doc_dir,
    "software": software_dir,
    "game": game_dir,
    "music": music_dir,
}


def ensure_dirs() -> None:
    for d in (data_dir(), epub_dir(), image_dir(), doc_dir(),
              software_dir(), game_dir(), music_dir()):
        d.mkdir(parents=True, exist_ok=True)


def target_dir(kind: str) -> Path:
    """按类型给保存目录。

    ★ 未知类型一律落到 ``doc_dir()`` —— ★ 不落到图片目录，
    免得把 .pdf / .mp3 当图片处理（安全检查会误判）。
    """
    fn = KIND_DIRS.get((kind or "").strip().lower())
    return fn() if fn else doc_dir()


# ── 文件名清洗 ──────────────────────────────────────────────
#: Windows/macOS/Linux 通用非法字符
_ILLEGAL = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*]')
#: 连续空白 → 单空格
_WS = re.compile(r"\s+")


def safe_filename(name: str, *, fallback: str = "download",
                  max_len: int = 120) -> str:
    """把任意标题清洗成安全的文件名。

    规则：
      1. 去掉路径分隔符与控制字符（``/`` ``\\`` ``..`` 会被彻底移除）
      2. 连续空白压成一个空格，两端去空
      3. 去掉 Windows 保留名（CON / PRN / AUX / NUL / COM1..9 / LPT1..9）
      4. 长度截断到 ``max_len``（**按字符，不破坏扩展名**）
    """
    s = str(name or "")
    s = s.replace("\n", " ").replace("\r", " ")
    s = _ILLEGAL.sub("", s)
    # 去掉残留的 ".."（路径穿越残留）
    while ".." in s:
        s = s.replace("..", ".")
    s = _WS.sub(" ", s).strip(" .")
    if not s:
        s = fallback
    # Windows 保留名
    stem = s.split(".")[0].upper()
    if stem in {"CON", "PRN", "AUX", "NUL"} or \
            (len(stem) == 4 and stem[:3] in {"COM", "LPT"} and stem[3].isdigit()):
        s = "_" + s
    if len(s) > max_len:
        s = s[:max_len].strip(" .")
    return s or fallback


def unique_path(directory: Path, filename: str) -> Path:
    """重名自动改名：``a.epub`` → ``a (1).epub`` → ``a (2).epub``。"""
    p = directory / filename
    if not p.exists():
        return p
    stem = p.stem
    suffix = p.suffix
    for i in range(1, 1000):
        cand = directory / f"{stem} ({i}){suffix}"
        if not cand.exists():
            return cand
    return directory / f"{stem} ({999}){suffix}"


def max_bytes_for(kind: str) -> int:
    """该类型的下载大小上限（字节）。"""
    k = (kind or "").strip().lower()
    if k in ("epub", "ebook"):
        mb = MAX_EPUB_MB
    elif k == "image":
        mb = MAX_IMAGE_MB
    else:
        mb = MAX_OTHER_MB
    return mb * 1024 * 1024


def human_size(n: float) -> str:
    """字节 → 人类可读。"""
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if abs(n) < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} GB"
