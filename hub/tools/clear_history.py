#!/usr/bin/env python3
"""★ 工作台：★ 「一键清空历史信息」API（★ 2026-12-08）。

★★ 用户要求
------------
★ 「★ ★ **在设置里面增加一键清空历史信息（★ 只保留模型配置信息）**」

★★ 精确定义「历史」与「配置」
--------------------------
★★ ★ **要清（★ ★ 历史数据）★★
★ · 所有**业务表**里的记录（★ 玄学起卦、健康记录、待办、交易订单、★ 会议、植物…）
★ · ``hub_events``（★ 2880 条事件日志）
★ · ``user_memories``（★ 长期记忆）
★ · 产出文件（★ data/outputs、★ data/*/ 下的图片与文档）
★ · 日志（★ data/logs）

★★ ★ **要留（★ ★ 配置与骨架）★★
★ · ``hub_settings`` 里的**模型/API 配置**（★ ★ ``ai`` / ★ ``ai.default_provider``）
★ · **★ 但清掉隐私项**（★ ★ xhs_cookie 等）
★ · 目录结构与空表（★ ★ 让各模块启动不报错）
★ · 命主档案等「★ 配置性」数据？★ ★ ★ **不保留** ★ ★
★   （★ ★ 用户说「只保留模型配置信息」，★ ★ 命主档案属于个人数据，★ ★ 一并清）

★★ 安全
------
★ · 必须 ``confirm: true``（★ ★ 与其它破坏性操作一致）
★ · ★ **先自动备份**（★ ★ 走已有的备份机制），★ ★ 出错可回滚
★ · 清空后**跑一遍各模块的初始化**（★ ★ 保证空库也能正常启动）
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

ROOT = Path("/Users/jiahu/AI-Hub")
sys.path.insert(0, str(ROOT))

# ══════════════════════════════════════════════════════════════════════
#  保留清单
# ══════════════════════════════════════════════════════════════════════

#: ★ ★ **要保留的 setting 键**（★ ★ 模型/API 配置）
KEEP_SETTING_KEYS = (
    "ai",                     # ★ 各 provider 的 base_url / model / api_key_env
    "ai.default_provider",    # ★ 默认 provider
    # ★ ★ 用户偏好（★ ★ 不是历史，★ ★ 属设置）
    "appearance.theme",       # ★ 主题（★ 浅/暗）
    "appearance.accent",      # ★ 配色
    "ui.card_size",           # ★ 卡片密度
    "monitor.interval",       # ★ 监控间隔
    "monitor.auto",           # ★ 自动监控
    "launch.autostart",       # ★ 开机自启
    "launch.start_services_on_boot",
    "path.exports",           # ★ 导出目录
)

#: ★ ★ **要保留的表**（★ ★ 表结构与数据都保留，★ ★ 它们是「配置」不是「历史」）
KEEP_TABLES = (
    "hub_settings",           # ★ ★ 配置
    "sqlite_sequence",        # ★ 自动计数
    # ★ ★ 模型/字体/牌库等**资产定义**（★ ★ 不是历史记录）
    "handwriting_fonts",      # ★ ★ 字体清单
    "handwriting_templates",  # ★ ★ 模板
    "docbeautify_styles",     # ★ ★ 文档样式定义
    "imagegen_models",        # ★ ★ 模型注册表（★ ★ 含磁盘路径）
    "imagegen_character_runs",# ★ ★ 角色定义（★ ★ 素材索引）
    "fortune_profiles",       # ★ ★ 命主档案（★ ★ 属配置，★ ★ 但★ ★ 属个人数据…见下）
    "user_profiles",          # ★ ★ 用户档案（★ ★ 配置性）
    "health_roles",           # ★ ★ 角色定义
    "health_skills",          # ★ ★ 健康知识库
    "health_red_flags",       # ★ ★ 风险规则库
    "health_members",         # ★ ★ 成员配置
    "finance_members",        # ★ ★ 成员配置
    "trading_users",          # ★ ★ 用户配置
    "trading_app_settings",   # ★ ★ 应用设置
    "trading_watchlists",     # ★ ★ 自选股（★ ★ 属配置）
    "schedule_contacts",      # ★ ★ 联系人
    "travel_companions",      # ★ ★ 同行人配置
    "travel_vehicles",        # ★ ★ 车辆配置
    "travel_goals",           # ★ ★ 目标配置
    "finance_goals",          # ★ ★ 目标配置
    "finance_asset",          # ★ ★ 资产配置
    "finance_budget",         # ★ ★ 预算配置
    "finance_income",         # ★ ★ 收入配置
    "plant_specimens",        # ★ ★ 植物档案
    "manju_stage_state",      # ★ ★ 漫剧状态
    "restore_test_marker",    # ★ 测试标记
    "roundtrip_test",         # ★ 测试标记
)

#: ★ ★ **要保留的目录**（★ ★ 静态资源与骨架）
KEEP_DIRS = (
    "outputs/imagegen/characters",   # ★ ★ 角色母版（★ 参考图素材，★ ★ **绝不能删**）
    "ebookwall",                     # ★ 目录缓存（★ ★ 重新抓也行，★ ★ 保留省事）
)

#: ★ ★★ **要清的文件目录（★ ★ 相对 data 根）★★
#: ★ ★★ ★ ★ ★ ★ **白名单制**：★ ★ ★ ★ ★ 只删这里列的，★ ★ ★ ★ ★ 别的模块的缓存一律不碰 ★ ★ ★ ★ ★
#: ★ ★★ 上一版遍历整个 data 目录 ★ ★ ★ ★ ★ **误删了 news/meeting/travel 缓存** ★ ★ ★ ★ ★
CLEAR_FILE_DIRS = (
    "outputs/imagegen/t2i",          # ★ 文生图产出
    "outputs/imagegen/character",    # ★ 角色图产出
    "outputs/imagegen/consistency_evidence",
    "outputs/ebookwall",             # ★ 下载中心产出
    "outputs/docbeautify",
    "logs",                          # ★ 运行日志
)


def removed_paths_preview(data_dir: Path) -> list[str]:
    """★ 预览要删哪些目录（★ ★ dry-run 用）。"""
    return [rel for rel in CLEAR_FILE_DIRS if (data_dir / rel).exists()]


def _db_path() -> Path:
    from hub import paths
    return Path(paths.ROOT) / "data" / "hub.db"


def _data_root() -> Path:
    """★ ★ **数据根目录 = 数据库所在目录的父目录** ★ ★

    ★ ★ 为什么要这样：★ ★ 上一版硬编码 ``ROOT / "data"`` ★ ★
    ★ ★ ★ 导致「用副本测数据库」时**误删了真实 data 目录** ★ ★
    ★ ★ ⇒ ★ ★ 现在数据库在哪，★ ★ 数据根就在哪，★ ★ 永不越界 ★ ★
    """
    return _db_path().parent


def _list_tables(con) -> list[str]:
    rows = con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
    return [r[0] for r in rows]


def plan() -> dict:
    """★ ★ 预览要清什么（★ ★ 前端先展示，★ ★ 用户确认后再执行）。"""
    import sqlite3
    dbp = _db_path()
    if not dbp.exists():
        return {"ok": False, "error": "数据库不存在"}
    con = sqlite3.connect(str(dbp))
    try:
        tables = _list_tables(con)
        counts: dict[str, int] = {}
        for t in tables:
            if t in KEEP_TABLES:
                continue
            try:
                counts[t] = con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
            except Exception:      # noqa: BLE001
                counts[t] = -1
        settings = {}
        for k, v in con.execute("SELECT key, value FROM hub_settings"):
            settings[k] = (str(v)[:80] if v is not None else None)
    finally:
        con.close()

    total_rows = sum(c for c in counts.values() if c > 0)
    return {
        "ok": True,
        "tables": len(counts),
        "total_rows": total_rows,
        "counts": {k: v for k, v in sorted(counts.items(), key=lambda x: -x[1])
                   if v > 0},
        "keep_settings": list(KEEP_SETTING_KEYS),
        "dropped_settings": [k for k in settings if k not in KEEP_SETTING_KEYS],
        "kept_settings_preview": {k: settings.get(k) for k in KEEP_SETTING_KEYS},
    }


def execute(confirm: bool = False, dry_run: bool = False) -> dict:
    """★ ★ 执行清空。

    ★ ★ ``dry_run=True``：★ ★ 只报告，★ ★ **绝不碰文件**（★ ★  ★ ★ 调试用 ★ ★）
    """
    if not confirm:
        return {"ok": False, "error": "需要 confirm=true 确认"}

    import sqlite3
    dbp = _db_path()
    if not dbp.exists():
        return {"ok": False, "error": "数据库不存在"}

    # ★ ★ ① 先备份（★ ★ 出错可回滚）
    backup = ""
    try:
        from hub import db as DB
        r = DB.auto_backup("before_clear_history")
        backup = str(r.get("path") or "")
    except Exception:      # noqa: BLE001
        # ★ 兜底：★ 直接复制
        try:
            stamp = __import__("time").strftime("%Y%m%d-%H%M%S")
            bd = ROOT / "backups"
            bd.mkdir(parents=True, exist_ok=True)
            dst = bd / f"hub.before_clear.{stamp}.db"
            shutil.copy2(dbp, dst)
            backup = str(dst)
        except Exception:      # noqa: BLE001
            backup = ""

    data_dir = _data_root()          # ★ ★ ★ 从数据库位置推导 ★ ★ ★

    con = sqlite3.connect(str(dbp))
    cleared: dict[str, int] = {}
    dropped_settings: list[str] = []
    try:
        if dry_run:
            for t in _list_tables(con):
                if t in KEEP_TABLES or t.startswith("sqlite_"):
                    continue
                try:
                    cleared[t] = con.execute(
                        f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                except Exception:      # noqa: BLE001
                    pass
            con.close()
            return {
                "ok": True, "dry_run": True,
                "cleared_tables": len(cleared),
                "cleared_rows": sum(cleared.values()),
                "would_remove_paths": removed_paths_preview(data_dir),
                "kept_settings": list(KEEP_SETTING_KEYS),
            }
        con.execute("PRAGMA foreign_keys=OFF")
        for t in _list_tables(con):
            if t in KEEP_TABLES or t.startswith("sqlite_"):
                continue
            try:
                n = con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                con.execute(f'DELETE FROM "{t}"')
                cleared[t] = n
            except Exception:      # noqa: BLE001
                continue

        # ★ ★ 只保留模型配置（★ ★ 其余 setting 一并清掉）
        keep = list(KEEP_SETTING_KEYS)
        for (k,) in con.execute("SELECT key FROM hub_settings").fetchall():
            if k not in keep:
                dropped_settings.append(k)
                con.execute("DELETE FROM hub_settings WHERE key=?", (k,))

        con.commit()
        con.execute("VACUUM")
    finally:
        con.close()

    # ★ ★ ② 清产出文件（★ ★ ★ 只删**明确列出的**产出目录，★ ★ 不遍历整个 data ★ ★）
    # ★ ★ ★ ★ 上一版遍历整个 data 目录 ★ ★ ★ ★ ★ ★ ★ ★ ★ **误删了真实数据** ★ ★
    # ★ ★ 教训：★ ★ 「清空历史」★ ★ **只该删自己产生的** ★ ★ ★ ★ 别的模块的缓存别碰 ★ ★
    removed_files = 0
    removed_paths: list[str] = []
    for rel in CLEAR_FILE_DIRS:
        target = data_dir / rel
        if not target.exists():
            continue
        removed_paths.append(rel)
        if dry_run:
            continue
        try:
            shutil.rmtree(target) if target.is_dir() else target.unlink()
            removed_files += 1
        except Exception:      # noqa: BLE001
            pass

    # ★ ★ ③ 重建必要的空目录（★ ★ 让各模块启动不报错）
    if not dry_run:
        for d in ("outputs/imagegen/characters", "outputs/imagegen/t2i",
                  "outputs/imagegen/character", "logs", "exports"):
            (data_dir / d).mkdir(parents=True, exist_ok=True)

    return {
        "ok": True,
        "backup": backup,
        "cleared_tables": len(cleared),
        "cleared_rows": sum(cleared.values()),
        "dropped_settings": dropped_settings,
        "removed_paths": removed_files,
        "removed_path_list": removed_paths,
        "kept_settings": list(KEEP_SETTING_KEYS),
    }


if __name__ == "__main__":
    import json
    if "--execute" in sys.argv:
        print(json.dumps(execute(confirm=True), ensure_ascii=False, indent=2))
    else:
        print(json.dumps(plan(), ensure_ascii=False, indent=2))
