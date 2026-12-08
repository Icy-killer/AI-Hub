"""E书与壁纸下载中心 · ★ 初级安全判断（静态检查）。

★★ 这是「**初级**」判断，不是杀毒软件。诚实地说清楚它做了什么、没做什么：

**做了（静态分析，不执行任何东西）**
  1. **magic bytes 校验** —— 文件头是否真的像它声称的类型
     （EPUB = ZIP ``PK\\x03\\x04``；PNG = ``\\x89PNG``；JPEG = ``\\xff\\xd8\\xff``；WebP = ``RIFF....WEBP``）
  2. **压缩包炸弹** —— EPUB（ZIP）解压后总大小 / 条目数 / 压缩比
  3. **路径穿越** —— ZIP 内条目名含 ``../``、绝对路径、盘符
  4. **脚本 / 可执行** —— ZIP 内含 ``.js/.exe/.sh/.bat/.vbs/.ps1`` 等
  5. **超大文件** —— 超过该类型的下载上限
  6. **许可缺失** —— 没有许可信息 → 提醒（不是「危险」，是「注意」）

**没做（明确说明）**
  - ✗ **不做病毒扫描**：环境里没有 clamav/yara 时就只做静态检查（如实报告）
  - ✗ **不解压到磁盘**：只在内存里读 ZIP 目录与少量条目，绝不写到工作区外
  - ✗ **不执行**：下载内容永远不会被运行、不会被打开、不会被脚本化
  - ✗ **不判断内容是否合法**：版权判断依赖来源的许可声明，不做司法认定
  - ✗ **不做语义级恶意检测**：不判断 EPUB 正文里有没有钓鱼链接

**分级**：``安全 / 注意 / 可疑 / 高危``，每条都带**具体理由**。
"""
from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

from hub.modules.ebookwall import paths as P

# ── 评级（从好到坏）─────────────────────────────────────────
LEVELS = ["安全", "注意", "可疑", "高危"]
LEVEL_SAFE, LEVEL_NOTICE, LEVEL_SUSPECT, LEVEL_DANGER = LEVELS

#: 各种检查的权重（累加后落到分级）
#: 满分 100；<25 安全，<50 注意，<80 可疑，否则高危
_SAFE_MAX = 25
_NOTICE_MAX = 50
_SUSPECT_MAX = 80


def _score_to_level(score: int) -> str:
    if score < _SAFE_MAX:
        return LEVEL_SAFE
    if score < _NOTICE_MAX:
        return LEVEL_NOTICE
    if score < _SUSPECT_MAX:
        return LEVEL_SUSPECT
    return LEVEL_DANGER


# ── magic bytes ────────────────────────────────────────────
def detect_magic(path: Path) -> str:
    """读文件头判断**真实**类型。返回 ``zip/png/jpeg/webp/gif/pdf/text/empty/unknown``。"""
    try:
        with path.open("rb") as f:
            head = f.read(16)
    except OSError:
        return "unknown"
    if not head:
        return "empty"
    if head[:4] == b"PK\x03\x04":
        return "zip"
    if head[:4] == b"PK\x05\x06":
        return "zip"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if head[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if head[:4] == b"%PDF":
        return "pdf"
    if head[:2] == b"BM":
        return "bmp"
    if head[:4] in (b"II*\x00", b"MM\x00*"):
        return "tiff"
    if head[4:12] in (b"ftypavif", b"ftypavis"):
        return "avif"
    # 文本？全在可打印范围
    try:
        head.decode("utf-8")
        return "text"
    except UnicodeDecodeError:
        return "unknown"


def _magic_matches(kind: str, magic: str) -> bool:
    """声明类型与实际 magic 是否一致。"""
    if kind == "epub":
        return magic == "zip"          # EPUB 就是 ZIP 容器
    if kind == "image":
        return magic in {"png", "jpeg", "webp", "gif", "bmp", "tiff", "avif"}
    return True


def _magic_label(magic: str) -> str:
    return {
        "zip": "ZIP 容器", "png": "PNG 图片", "jpeg": "JPEG 图片",
        "webp": "WebP 图片", "gif": "GIF 图片", "bmp": "BMP 图片",
        "tiff": "TIFF 图片", "avif": "AVIF 图片", "pdf": "PDF 文档",
        "text": "纯文本", "empty": "空文件", "unknown": "未知类型",
    }.get(magic, magic)


# ── 可选的外部扫描器 ────────────────────────────────────────
def external_scanners() -> list[str]:
    """探测环境里可用的外部扫描器（clamav / yara）。

    ★ 没有就如实返回空列表 —— 上层据此说明「只做了静态检查」。
    """
    found: list[str] = []
    for name, args in (("clamav", ["clamdscan", "--version"]),
                       ("yara", ["yara", "--version"])):
        import shutil
        import subprocess
        exe = shutil.which(args[0])
        if not exe:
            continue
        try:
            r = subprocess.run([exe, args[1]], capture_output=True, timeout=10)
            if r.returncode == 0:
                found.append(name)
        except (OSError, subprocess.SubprocessError):
            continue
    return found


# ── EPUB / ZIP 深度检查 ─────────────────────────────────────
def inspect_zip(path: Path) -> dict[str, Any]:
    """在**内存里**检查 ZIP 结构（绝不落盘解压）。

    返回条目名列表、总大小、条目数、压缩比，以及发现的问题。
    """
    out: dict[str, Any] = {
        "ok": False, "entries": [], "entry_count": 0,
        "uncompressed": 0, "compressed": 0, "ratio": 0.0,
        "issues": [], "has_container": False, "has_opf": False,
        "mimetype_ok": False, "mimetype_value": "",
    }
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
            out["entry_count"] = len(infos)
            names: list[str] = []
            uncompressed = 0
            compressed = 0
            for inf in infos:
                names.append(inf.filename)
                uncompressed += inf.file_size
                compressed += inf.compress_size
            out["entries"] = names[:400]
            out["uncompressed"] = uncompressed
            out["compressed"] = compressed
            out["ratio"] = (uncompressed / compressed) if compressed > 0 else 0.0

            # 1) mimetype 条目必须是 application/epub+zip（EPUB 规范要求）
            try:
                mt = z.read("mimetype")
                out["mimetype_value"] = mt.decode("utf-8", "replace").strip()
                out["mimetype_ok"] = out["mimetype_value"] == "application/epub+zip"
            except KeyError:
                out["mimetype_value"] = ""

            # 2) 结构完整性
            out["has_container"] = "META-INF/container.xml" in names
            out["has_opf"] = any(n.lower().endswith(".opf") for n in names)
            out["ok"] = True
    except zipfile.BadZipFile:
        out["issues"].append("不是合法的 ZIP 容器（可能已损坏或被伪装）")
    except OSError as e:
        out["issues"].append(f"无法读取 ZIP：{e}")
    except Exception as e:      # noqa: BLE001
        out["issues"].append(f"ZIP 解析异常：{e}")
    return out


def _scan_zip_entries(names: list[str], ratio: float, total_uncompressed: int,
                      entry_count: int) -> list[tuple[int, str]]:
    """逐条检查 ZIP 内条目。返回 ``[(扣分, 理由)]``。"""
    issues: list[tuple[int, str]] = []

    # 1) 路径穿越
    traversal: list[str] = []
    absolute: list[str] = []
    for n in names:
        low = n.replace("\\", "/")
        if ".." in low.split("/"):
            traversal.append(n)
        elif low.startswith("/") or (len(low) > 1 and low[1] == ":"):
            absolute.append(n)
    if traversal:
        issues.append((45, f"ZIP 内含路径穿越条目（{len(traversal)} 个），"
                          f"例如：{traversal[0]}"))
    if absolute:
        issues.append((25, f"ZIP 内含绝对路径条目（{len(absolute)} 个），"
                          f"例如：{absolute[0]}"))

    # 2) 脚本 / 可执行
    scripts = [n for n in names
               if Path(n).suffix.lower() in P.DANGEROUS_EXTS]
    if scripts:
        exts = sorted({Path(n).suffix.lower() for n in scripts})
        issues.append((35, f"ZIP 内含脚本 / 可执行文件（{len(scripts)} 个，"
                          f"类型 {', '.join(exts)}），例如：{scripts[0]}"))

    # 3) 压缩炸弹
    if ratio > P.ZIP_BOMB_RATIO:
        issues.append((40, f"压缩比异常（解压后是压缩包的 {ratio:.0f} 倍），"
                          f"疑似压缩包炸弹"))
    if total_uncompressed > P.ZIP_MAX_UNCOMPRESSED_MB * 1024 * 1024:
        issues.append((25, f"解压后总大小 {P.human_size(total_uncompressed)} "
                          f"超过上限 {P.ZIP_MAX_UNCOMPRESSED_MB}MB"))
    if entry_count > P.ZIP_MAX_ENTRIES:
        issues.append((20, f"ZIP 内条目数 {entry_count} 超过上限 {P.ZIP_MAX_ENTRIES}"))

    return issues


# ── 主入口 ──────────────────────────────────────────────────
def assess_file(path: Path, *, kind: str, license_info: str = "",
                expected_mime: str = "") -> dict[str, Any]:
    """对一个**已落盘**的文件做初级安全评估。

    :param path: 文件路径
    :param kind: ``epub`` 或 ``image``
    :param license_info: 许可信息文本（空 = 缺失）
    :param expected_mime: 来源声称的 MIME（用于交叉验证）
    """
    result: dict[str, Any] = {
        "path": str(path),
        "name": path.name,
        "kind": kind,
        "level": LEVEL_NOTICE,
        "score": 0,
        "reasons": [],          # [(级别, 理由)] —— UI 直接显示
        "checks": {},           # 各项检查的结构化结果
        "size": 0,
        "magic": "unknown",
        "scanners": [],
        "scanner_note": "",
        "epub": None,
    }
    try:
        size = path.stat().st_size
    except OSError as e:
        result["reasons"].append((LEVEL_DANGER, f"无法读取文件：{e}"))
        result["level"] = LEVEL_DANGER
        result["score"] = 100
        return result
    result["size"] = size

    issues: list[tuple[int, str]] = []

    # 1) 大小上限
    limit = P.max_bytes_for(kind)
    if size > limit:
        issues.append((40, f"文件大小 {P.human_size(size)} 超过该类型上限 "
                            f"{P.human_size(limit)}"))
    if size == 0:
        issues.append((50, "文件为空（0 字节）"))

    # 2) magic bytes
    magic = detect_magic(path)
    result["magic"] = magic
    result["checks"]["magic"] = {
        "detected": magic,
        "label": _magic_label(magic),
        "matched": _magic_matches(kind, magic),
    }
    if not _magic_matches(kind, magic):
        issues.append((45, f"类型不符：文件头显示是「{_magic_label(magic)}」，"
                            f"与声明的 {kind} 不符"))

    # 3) EPUB 深度检查
    if kind == "epub":
        zi = inspect_zip(path)
        result["epub"] = zi
        if not zi["ok"]:
            issues.append((45, "EPUB 容器无法解析（不是合法 ZIP）"))
        else:
            issues.extend(_scan_zip_entries(zi["entries"], zi["ratio"],
                                           zi["uncompressed"], zi["entry_count"]))
            if not zi["mimetype_ok"]:
                issues.append((20, "缺少合法的 mimetype 条目"
                                    "（EPUB 规范要求 application/epub+zip）"))
            if not zi["has_container"]:
                issues.append((20, "缺少 META-INF/container.xml（EPUB 结构不完整）"))
            if not zi["has_opf"]:
                issues.append((10, "未找到 OPF 书目文件"))
            result["checks"]["zip"] = {
                "entry_count": zi["entry_count"],
                "uncompressed": zi["uncompressed"],
                "ratio": round(zi["ratio"], 1),
                "mimetype": zi["mimetype_value"],
                "has_container": zi["has_container"],
                "has_opf": zi["has_opf"],
            }

    # 4) 许可缺失（提醒级，不算危险）
    if not license_info or not license_info.strip():
        issues.append((8, "缺少许可信息 —— 无法确认使用授权范围"))

    # 5) 外部扫描器
    scanners = external_scanners()
    result["scanners"] = scanners
    if scanners:
        result["scanner_note"] = ("检测到 " + ", ".join(scanners)
                                  + "，但本模块**只做静态检查**，未调用外部扫描器")
    else:
        result["scanner_note"] = ("环境里没有 clamav / yara —— "
                                  "本次**仅做静态检查**，不是杀毒结果")

    # 汇总
    score = sum(s for s, _ in issues)
    result["score"] = min(100, score)
    result["level"] = _score_to_level(result["score"])
    for s, why in issues:
        if s >= 45:
            lv = LEVEL_DANGER
        elif s >= 25:
            lv = LEVEL_SUSPECT
        elif s >= 15:
            lv = LEVEL_NOTICE
        else:
            lv = LEVEL_NOTICE
        result["reasons"].append((lv, why))
    if not result["reasons"]:
        result["reasons"].append((LEVEL_SAFE,
                                  "未发现异常：类型相符、大小合规、"
                                  "无路径穿越、无脚本条目"))
    return result


def assess_preview(magic: str, *, kind: str, size: int,
                   license_info: str = "") -> dict[str, Any]:
    """下载**前**的预判（只看来源声明，不看内容）。

    用于「下载前先看一眼」—— 用户点下载时先看到许可与预期。
    """
    issues: list[tuple[int, str]] = []
    limit = P.max_bytes_for(kind)
    if size and size > limit:
        issues.append((40, f"来源声明的大小 {P.human_size(size)} 已超过上限 "
                            f"{P.human_size(limit)}"))
    if not license_info.strip():
        issues.append((8, "来源未提供许可信息"))
    score = min(100, sum(s for s, _ in issues))
    return {
        "level": _score_to_level(score),
        "score": score,
        "reasons": [(LEVEL_NOTICE, w) for _, w in issues],
        "size": size,
        "magic": magic,
        "scanner_note": "下载前预判：只看来源声明与声明大小，内容检查在下载后进行",
    }
