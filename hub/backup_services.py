"""贾虎 AI 工作台 · 备份服务清单。

★ 2026-12-04 新增。用户原话：
  「备份的时候应该可以选择服务，有些无法平移的服务就不需要备份
    （比如本地图片和本地漫剧这样），通过勾选，灵活备份，灵活恢复的」

三层设计（lead 明确要求）
------------------------
每个服务拆成**三层**，让用户能分别勾：

1. **code（代码）** —— ``hub/modules/<name>/``
   很小（几 MB），**可以备份**，换机器后不用重写。
2. **data（数据）** —— ``data/hub.db`` 里的 ``<name>_*`` 表 + ``data/<name>/``
   **可以备份**，是真正值钱的东西（记录、配置、用户数据）。
3. **output（本地产物）** —— ``data/outputs/<name>/``、``~/.manju/projects/``、
   ``assets/models/``……
   **不可迁移**：产物是这台机器生成的，且体积巨大；模型权重跟本机绑定
   （MLX 要 Apple Silicon、CUDA 要 N 卡）。→ **默认不勾**，并标注原因。

★ 所以「本地生图 / 本地漫剧」不是整个不备份，而是：
  - 代码 ✅ 备份
  - 配置与记录 ✅ 备份
  - 图片/视频产物 ❌ 不备份（默认不勾，标注原因）

★ 「按服务勾选」与 ``scope`` **并存**：
  - ``scope`` 管**数据/配置/代码/密钥**这一维（data / all / full）
  - 服务勾选管**哪些模块**那一维
  两者正交，可以任意组合。

体积预估
--------
现场扫盘算出来（不是猜的）。扫描有 60 秒缓存，避免每次打开备份页都全盘 stat。
"""
from __future__ import annotations

import os
import sqlite3
import time
from pathlib import Path
from typing import Any

from . import paths

# ─────────────────────────────────────────────────────────── 体积缓存
_SIZE_CACHE: dict[str, tuple[float, int]] = {}
_SIZE_TTL = 60.0


def _cache_get(key: str) -> int | None:
    hit = _SIZE_CACHE.get(key)
    if not hit:
        return None
    ts, val = hit
    if time.time() - ts > _SIZE_TTL:
        return None
    return val


def _cache_put(key: str, val: int) -> int:
    _SIZE_CACHE[key] = (time.time(), val)
    return val


def _walk_size(p: Path) -> int:
    total = 0
    if not p.exists():
        return 0
    if p.is_file():
        try:
            return p.stat().st_size
        except OSError:
            return 0
    for dirpath, dirnames, filenames in os.walk(p):
        dirnames[:] = [d for d in dirnames
                       if d not in ("__pycache__", ".venv", "node_modules",
                                    ".git", "__MACOSX", ".cache")]
        for fn in filenames:
            try:
                total += (Path(dirpath) / fn).stat().st_size
            except OSError:
                continue
    return total


def dir_size(rel: str) -> int:
    """相对 ROOT 的目录体积（字节）。带 60 秒缓存。"""
    key = f"dir::{rel}"
    hit = _cache_get(key)
    if hit is not None:
        return hit
    return _cache_put(key, _walk_size(paths.ROOT / rel))


def file_size(rel: str) -> int:
    """相对 ROOT 的文件体积（字节）。带 60 秒缓存。"""
    key = f"file::{rel}"
    hit = _cache_get(key)
    if hit is not None:
        return hit
    return _cache_put(key, _walk_size(paths.ROOT / rel))


def abs_size(abs_path: str) -> int:
    """外部绝对路径的体积（字节）。带 60 秒缓存。

    ★ 用于 ``~/.manju/projects`` 这种在工作台目录之外的东西。
    """
    key = f"abs::{abs_path}"
    hit = _cache_get(key)
    if hit is not None:
        return hit
    return _cache_put(key, _walk_size(Path(abs_path).expanduser()))


def table_bytes(prefix: str) -> int:
    """某前缀的表在数据库里占多少字节（按行数 × 平均行长估算）。

    ★ 精确字节要读 dbstat 虚表，sqlite 不一定编译了那个扩展。
      这里按 48 字节/行估算，够用户判断量级。
    """
    key = f"tbl::{prefix}"
    hit = _cache_get(key)
    if hit is not None:
        return hit
    total = 0
    if not paths.DB_FILE.exists():
        return _cache_put(key, 0)
    try:
        c = sqlite3.connect(f"file:{paths.DB_FILE}?mode=ro", uri=True)
        try:
            names = [r[0] for r in c.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%'")]
            for t in names:
                if prefix and not t.startswith(prefix):
                    continue
                try:
                    n = c.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                    total += n * 48
                except Exception:
                    continue
        finally:
            c.close()
    except Exception:
        pass
    return _cache_put(key, total)


# ─────────────────────────────────────────────────────────── 不可迁移原因
REASON_MODEL = ("含本机模型权重（MLX 需 Apple Silicon / CUDA 需 N 卡），"
                "跨设备基本跑不起来，目标机自己下载更靠谱")
REASON_OUTPUT = ("产物是这台机器生成的图片/视频（体积大、机器绑定），"
                 "搬到别的电脑上用不上")
REASON_FONT = ("字体体积很大（555MB），且多数系统自带相似字体；"
               "确实需要可以勾上")

# ★ 三层标签（前端分组用）
LAYER_CODE = "code"
LAYER_DATA = "data"
LAYER_OUTPUT = "output"


def _svc(key: str, name: str, layer: str, desc: str, *,
         migratable: bool = True, reason: str = "", default: bool = True,
         data_dirs: tuple[str, ...] = (),
         data_files: tuple[str, ...] = (),
         code_dirs: tuple[str, ...] = (),
         abs_dirs: tuple[str, ...] = (),
         table_prefix: str | None = None,
         asset_dirs: tuple[str, ...] = (),
         restore: str = "files") -> dict[str, Any]:
    """建一条服务清单。

    layer: code / data / output
      · code   → code_dirs（相对 ROOT）
      · data   → data_dirs / data_files / table_prefix
      · output → data_dirs / abs_dirs（不可迁移）
    """
    return {
        "key": key,
        "name": name,
        "layer": layer,
        "desc": desc,
        "migratable": migratable,
        "reason": reason,
        "default": default,
        "data_dirs": list(data_dirs),
        "data_files": list(data_files),
        "code_dirs": list(code_dirs),
        "abs_dirs": list(abs_dirs),
        "table_prefix": table_prefix,
        "asset_dirs": list(asset_dirs),
        "restore": restore,
    }


# ─────────────────────────────────────────────────────────── 服务清单
#
# 顺序 = 前端展示顺序（按 layer 分组）。
SERVICES: list[dict[str, Any]] = [
    # ================= 工作台自身 =================
    _svc("hub.db", "工作台数据库", LAYER_DATA,
         "所有服务的记录都在这个库里（116 张表）",
         table_prefix="", restore="db"),
    _svc("hub.config", "工作台配置", LAYER_DATA,
         "注册表、设置项、偏好",
         data_files=("registry.yaml",), restore="files"),
    _svc("hub.web", "工作台前端", LAYER_CODE,
         "界面与共享样式层（换机器后界面保持一致）",
         code_dirs=("hub/web",), restore="files"),
    _svc("hub.modules", "全部模块源码", LAYER_CODE,
         "所有模块的 Python/前端代码（换机器后不用重写）",
         code_dirs=("hub/modules",), restore="files"),

    # ================= 可迁移的模块（代码 + 数据）=================
    _svc("trading", "炒股策略", LAYER_DATA,
         "持仓、自选、情报与 LLM 决策记录",
         table_prefix="trading_", data_dirs=("data/trading",), restore="db"),
    _svc("meeting", "会议录音", LAYER_DATA,
         "会议纪要、逐字稿、说话人（不含语音模型权重）",
         table_prefix="meeting_", data_dirs=("data/meeting",), restore="db"),
    _svc("news", "新闻讯息", LAYER_DATA,
         "每日报纸、采集到的条目与来源",
         table_prefix="news_", data_dirs=("data/news",), restore="db"),
    _svc("plant", "植物看台", LAYER_DATA,
         "植物档案、养护计划、日记与日历",
         table_prefix="plant_", data_dirs=("data/plant",), restore="db"),
    _svc("fortune", "玄学命理", LAYER_DATA,
         "八字档案、大运流年、占卜记录",
         table_prefix="fortune_", data_dirs=("data/fortune",), restore="db"),
    _svc("schedule", "个人行程日历", LAYER_DATA,
         "行程、提醒、联系人",
         table_prefix="schedule_", data_dirs=("data/schedule",), restore="db"),
    _svc("finance", "家庭理财系统", LAYER_DATA,
         "资产、收支、预算、目标",
         table_prefix="finance_", data_dirs=("data/finance",), restore="db"),
    _svc("travel", "出行游玩", LAYER_DATA,
         "行程规划、景点收藏、同行人",
         table_prefix="travel_", data_dirs=("data/travel",), restore="db"),
    _svc("health", "健康医疗", LAYER_DATA,
         "体检、用药、指标与家人档案",
         table_prefix="health_", data_dirs=("data/health",), restore="db"),
    _svc("lottery", "彩票预判", LAYER_DATA,
         "开奖记录、走势与预测",
         table_prefix="lottery_", data_dirs=("data/lottery",), restore="db"),
    _svc("handwriting", "仿手写稿", LAYER_DATA,
         "手写任务、字体设置、模板",
         table_prefix="handwriting_", data_dirs=("data/handwriting",),
         restore="db"),
    _svc("docbeautify", "文档美化", LAYER_DATA,
         "样式库、评分与任务记录",
         table_prefix="docbeautify_", data_dirs=("data/docbeautify",),
         restore="db"),

    # ================= 本地生图：配置可迁移，产物不可迁移 =================
    _svc("imagegen.config", "本地生图 · 配置与记录", LAYER_DATA,
         "风格、角色、模型清单、生成历史（数据都很小）",
         table_prefix="imagegen_", restore="db"),
    _svc("imagegen.code", "本地生图 · 源码", LAYER_CODE,
         "生图模块代码",
         code_dirs=("hub/modules/imagegen",), restore="files"),
    _svc("imagegen.output", "本地生图 · 图片产物", LAYER_OUTPUT,
         "生成的图片文件",
         migratable=False, reason=REASON_OUTPUT, default=False,
         data_dirs=("data/outputs/imagegen",), restore="files"),

    # ================= 本地漫剧：配置可迁移，产物不可迁移 =================
    _svc("manju.config", "本地漫剧 · 剧本与配置", LAYER_DATA,
         "剧本、分镜、角色锚点、任务记录",
         table_prefix="manju_", restore="db"),
    _svc("manju.code", "本地漫剧 · 源码", LAYER_CODE,
         "漫剧模块代码",
         code_dirs=("hub/modules/manju",), restore="files"),
    _svc("manju.output", "本地漫剧 · 成片与素材", LAYER_OUTPUT,
         "生成的视频与关键帧",
         migratable=False, reason=REASON_OUTPUT, default=False,
         data_dirs=("data/outputs/manju",),
         abs_dirs=("~/.manju/projects", "~/.manju/output"), restore="files"),

    # ================= 资源 =================
    _svc("assets.icons", "图标与横幅", LAYER_DATA,
         "应用图标、封面图（43MB + 24MB）",
         asset_dirs=("assets/icons", "assets/banners"), restore="files"),
    _svc("assets.fonts", "字体资源", LAYER_DATA,
         "仿手写稿等用到的字体（555MB，很占地方）",
         migratable=True, default=False, reason=REASON_FONT,
         asset_dirs=("assets/fonts",), restore="files"),

    # ================= 模型（只清单，不含权重）=================
    _svc("models.manifest", "本地模型清单", LAYER_DATA,
         "只记「有哪些模型、多大、版本」—— 不含权重",
         default=True, restore="none"),
]

BY_KEY: dict[str, dict[str, Any]] = {s["key"]: s for s in SERVICES}


# ─────────────────────────────────────────────────────────── 体积估算
def estimate_service(svc: dict[str, Any]) -> int:
    """单个服务的体积估算（字节）。"""
    try:
        total = 0
        for d in svc["data_dirs"]:
            total += dir_size(d)
        for f in svc["data_files"]:
            total += file_size(f)
        for d in svc["code_dirs"]:
            total += dir_size(d)
        for d in svc["abs_dirs"]:
            total += abs_size(d)
        for d in svc["asset_dirs"]:
            total += dir_size(d)
        if svc["table_prefix"] is not None:
            total += table_bytes(svc["table_prefix"])
        return total
    except Exception:
        return 0


def list_services(include_sizes: bool = True) -> list[dict[str, Any]]:
    """列出全部可备份的服务（给前端勾选用）。"""
    out: list[dict[str, Any]] = []
    for s in SERVICES:
        item = dict(s)
        item["size_bytes"] = estimate_service(s) if include_sizes else 0
        item["path_count"] = (len(s["data_dirs"]) + len(s["data_files"])
                              + len(s["code_dirs"]) + len(s["abs_dirs"])
                              + len(s["asset_dirs"]))
        out.append(item)
    return out


def default_keys() -> list[str]:
    """默认勾选的服务 key。"""
    return [s["key"] for s in SERVICES if s["default"]]


def selectable_keys() -> list[str]:
    """全部可勾选的 key。"""
    return [s["key"] for s in SERVICES]


def resolve_keys(keys: Any = None) -> list[str]:
    """把用户给的 key 列表解析成一组**有效**的服务 key。

    - None / 空 → 默认勾选
    - 含未知 key → 抛 ValueError（明确报错，别静默忽略）
    - 重复去重，保留清单顺序
    """
    if not keys:
        return default_keys()
    if isinstance(keys, str):
        keys = [k.strip() for k in keys.split(",") if k.strip()]
    out: list[str] = []
    unknown: list[str] = []
    for k in keys:
        k = str(k).strip()
        if not k:
            continue
        if k in BY_KEY:
            if k not in out:
                out.append(k)
        else:
            unknown.append(k)
    if unknown:
        raise ValueError(
            "未知的备份服务：" + "、".join(unknown)
            + "（可用：" + ", ".join(selectable_keys()) + "）")
    return out


def describe_manifest_services(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """从 manifest 里读出「这个包带了哪些服务」（还原时提示用）。"""
    included = manifest.get("services") or []
    out: list[dict[str, Any]] = []
    for k in included:
        s = BY_KEY.get(k)
        if s:
            out.append({"key": k, "name": s["name"],
                        "migratable": s["migratable"], "reason": s["reason"],
                        "layer": s["layer"]})
        else:
            out.append({"key": k, "name": k, "migratable": True,
                        "reason": "", "layer": "unknown"})
    return out


def keys_in_layer(layer: str) -> list[str]:
    return [s["key"] for s in SERVICES if s["layer"] == layer]
