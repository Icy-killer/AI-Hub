-- 067 · 电脑清洁管家
--
-- 背景（2026-12-04）：
--   新服务「电脑清洁管家」。用户要：
--     1. 先探测系统（mac 还是 Windows）、磁盘、电源模式
--     2. 扫描本机垃圾文件 / 无用历史记录（缓存、日志、快照…）
--     3. 读取回收站信息，提示要不要清理
--     4. 全量读取后，把「文件 / 软件 / 文件夹」按体积从大到小排序，方便找最大的清理
--     5. 检查开机启动项 / 后台服务，**自动甄别**（调 AI），推荐哪些该关
--     6. 读电源信息，判断是不是开了性能/低电量模式
--
-- ★★★ 核心设计原则（安全第一）：
--   1. **扫描与删除分离** —— 扫描只报告；删除走独立接口且要显式勾选 + 二次确认。
--   2. **AI 只给建议，不做决定** —— `pcc_advice` 存的是「推荐」，实际动手看 `pcc_actions`。
--   3. **每次清理都留痕** —— 谁、什么时候、清了什么、原本多大、实际释放多少、失败原因。
--   4. 所有表 CREATE TABLE IF NOT EXISTS，可重复执行（幂等）。
--
-- 表设计：
--   pcc_scans  一次扫描 = 一行（进度/状态/统计）
--   pcc_items  扫描出的项目（垃圾项 / 应用 / 大文件 / 启动项 …）统一表
--   pcc_advice AI 逐项建议（对 pcc_items 的补充）
--   pcc_actions 清理动作日志（★ 唯一「真的动了手」的证据）

-- ── 扫描记录 ──────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS pcc_scans (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_id         TEXT NOT NULL,              -- 对外暴露的短 id（前端拿它轮询进度）
    status          TEXT NOT NULL DEFAULT 'running',
        -- running（后台跑着） / done（完成） / cancelled（被打断） / failed（异常）
    phase           TEXT NOT NULL DEFAULT 'init',
        -- init / junk / apps / bigfiles / startup / processes / trash / done
    percent         INTEGER NOT NULL DEFAULT 0, -- 0..100
    current         TEXT,                       -- 当前正在看什么（给人看的说明）
    total           INTEGER NOT NULL DEFAULT 0,
    os_name         TEXT,                       -- macOS / Windows / Linux
    os_version      TEXT,
    arch            TEXT,
    mode            TEXT NOT NULL DEFAULT 'full',
        -- preview（快速预览） / full（全量）
    -- ★ 扫描边界（防止把机器拖死）
    max_files       INTEGER NOT NULL DEFAULT 200000,
    max_seconds     INTEGER NOT NULL DEFAULT 180,
    files_scanned   INTEGER NOT NULL DEFAULT 0,
    truncated       INTEGER NOT NULL DEFAULT 0,  -- 1 = 触到上限/超时，结果不完整
    stats_json      TEXT,                       -- JSON：各类统计（条数/字节数/耗时）
    error           TEXT,                       -- ★ 失败原文（如实报，不吞）
    started_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    finished_at     TEXT,
    updated_at      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE INDEX IF NOT EXISTS idx_pcc_scans_scan_id
    ON pcc_scans (scan_id);
CREATE INDEX IF NOT EXISTS idx_pcc_scans_started
    ON pcc_scans (started_at);

-- ── 扫描出的项目 ──────────────────────────────────────────
-- ★ 一张表装所有种类（垃圾 / 应用 / 大文件 / 启动项 / 进程 / 回收站项），
--   用 `kind` 区分 —— 前端要按 kind 分组展示，一表够用且好查。
CREATE TABLE IF NOT EXISTS pcc_items (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_id         TEXT NOT NULL,              -- 归属哪次扫描
    kind            TEXT NOT NULL,
        -- junk（垃圾文件） / app（应用） / folder（文件夹） / bigfile（大文件）
        -- startup（开机启动项） / process（后台进程） / trash（回收站条目）
    item_key        TEXT NOT NULL,              -- 稳定标识（同一次扫描内唯一）
    name            TEXT NOT NULL,
    path            TEXT,                       -- 绝对路径（可空：进程没有）
    size_bytes      INTEGER NOT NULL DEFAULT 0,
    file_count      INTEGER NOT NULL DEFAULT 0,
    risk            TEXT NOT NULL DEFAULT 'manual',
        -- safe（缓存类，删了没事） / caution（可能有用的快照）
        -- manual（需人工判断） / protected（★ 保护目录，永不删）
    category        TEXT,                       -- 分类（应用缓存 / 日志 / 开发缓存 …）
    vendor          TEXT,                       -- 厂商（startup / app 用）
    source          TEXT,                       -- 来源类型 system / vendor / user
    detail_json     TEXT,                       -- JSON：额外信息（plist 内容、进程参数 …）
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE INDEX IF NOT EXISTS idx_pcc_items_scan_kind
    ON pcc_items (scan_id, kind);
CREATE INDEX IF NOT EXISTS idx_pcc_items_scan_risk
    ON pcc_items (scan_id, risk);
CREATE INDEX IF NOT EXISTS idx_pcc_items_key
    ON pcc_items (scan_id, item_key);

-- ── AI 甄别建议 ────────────────────────────────────────────
-- ★ 只是「推荐」。AI 不能直接决定删什么 —— 用户勾选后才会进 pcc_actions。
CREATE TABLE IF NOT EXISTS pcc_advice (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_id         TEXT NOT NULL,
    item_key        TEXT NOT NULL,              -- 对应 pcc_items.item_key
    kind            TEXT NOT NULL,              -- startup / process / junk
    action          TEXT NOT NULL DEFAULT 'unknown',
        -- keep（保留） / disable（建议关闭） / clean（建议清理） / unknown
    reason          TEXT,                       -- ★ 为什么（AI 必须给理由）
    confidence      REAL NOT NULL DEFAULT 0,    -- 0..1
    ai_model        TEXT,                       -- 哪个模型给的
    rule_fallback   INTEGER NOT NULL DEFAULT 0,-- 1 = AI 不可用，这条是规则兜底
    ai_error        TEXT,                       -- AI 失败原文（如实报）
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE INDEX IF NOT EXISTS idx_pcc_advice_scan
    ON pcc_advice (scan_id);
CREATE INDEX IF NOT EXISTS idx_pcc_advice_item
    ON pcc_advice (scan_id, item_key);

-- ── 清理动作日志（★ 唯一「真的动了手」的证据）────────────────
CREATE TABLE IF NOT EXISTS pcc_actions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    action_id       TEXT NOT NULL,              -- 一次清理请求的 id
    scan_id         TEXT,                       -- 来源扫描（可空：手填路径）
    item_key        TEXT,
    kind            TEXT NOT NULL,
    name            TEXT NOT NULL,
    path            TEXT,
    dry_run         INTEGER NOT NULL DEFAULT 0,  -- 1 = 试算，没真删
    status          TEXT NOT NULL DEFAULT 'planned',
        -- planned（试算）/ deleted（真删了）/ skipped（被保护规则拦下）
        -- failed（失败，如实报错）/ partial（删了一部分）
    size_before     INTEGER NOT NULL DEFAULT 0, -- 删除前的体积
    size_after      INTEGER NOT NULL DEFAULT 0,  -- 删除后实际释放的体积
    is_trash        INTEGER NOT NULL DEFAULT 0,  -- 1 = 回收站项（需额外确认）
    error           TEXT,                       -- ★ 失败原文
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE INDEX IF NOT EXISTS idx_pcc_actions_created
    ON pcc_actions (created_at);
CREATE INDEX IF NOT EXISTS idx_pcc_actions_action_id
    ON pcc_actions (action_id);
