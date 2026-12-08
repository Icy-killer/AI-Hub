-- 020_manju.sql —— 本地漫剧模块数据表
--
-- 原项目：`~/Documents/AI 漫剧`（交付归档）+ `~/.manju`（运行数据根）。
-- 迁入工作台后：代码在 `hub/modules/manju/`，数据进 `data/hub.db`，
-- **产物文件本身留在原处**（`~/.manju/projects`、`~/.manju/output`），
-- 库里只存路径 —— 不搬 300M+ 的视频文件。
--
-- 表名带 manju_ 前缀。六张表：
--   manju_projects   项目（主题/类型/状态/当前阶段）
--   manju_scripts    剧本（人物表/场景表/道具表/节拍）
--   manju_storyboards 分镜（逐镜）
--   manju_assets     资产（角色锚点/服装/场景/道具/风格圣经）
--   manju_outputs    产出（关键帧/视频片段/成片/预览）
--   manju_runs       执行记录（哪一步/结果/耗时）

-- ---------------------------------------------------------------- 项目
CREATE TABLE IF NOT EXISTS manju_projects (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    slug            TEXT NOT NULL,               -- 目录名，如「雪宝图书馆」
    title           TEXT,                        -- 作品标题
    theme           TEXT,                        -- 主题/一句话创意
    genre           TEXT,                        -- 题材，如「都市写实」
    tone            TEXT,                        -- 基调
    aspect          TEXT DEFAULT 'vertical',     -- vertical / horizontal
    total_seconds   REAL,                        -- 目标总时长
    status          TEXT NOT NULL DEFAULT 'active',
        -- active / done / paused / failed
    stage           TEXT NOT NULL DEFAULT 'script',
        -- script / storyboard / assets / keyframes / video / assemble / done
    progress        TEXT,                        -- JSON: 各阶段完成情况 {stage: bool}
    source_root     TEXT,                        -- 项目目录绝对路径
    archive_root    TEXT,                        -- 归档目录（若有）
    note            TEXT,
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (slug)
);

CREATE INDEX IF NOT EXISTS idx_manju_projects_stage
    ON manju_projects (stage, status);
CREATE INDEX IF NOT EXISTS idx_manju_projects_updated
    ON manju_projects (updated_at DESC);

-- ---------------------------------------------------------------- 剧本
-- 剧本是流水线的**第一阶段真源**：人物表、场景表、道具表、节拍。
CREATE TABLE IF NOT EXISTS manju_scripts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id      INTEGER NOT NULL REFERENCES manju_projects(id) ON DELETE CASCADE,
    title           TEXT,
    logline         TEXT,                        -- 一句话故事
    genre           TEXT,
    tone            TEXT,
    total_seconds   REAL,
    characters      TEXT,                        -- JSON: [{id,name,role,appearance,continuity_lock,...}]
    scenes          TEXT,                        -- JSON: [{id,location,time_of_day,scene_lock,...}]
    props           TEXT,                        -- JSON: [{id,name,prop_lock,...}]
    beats           TEXT,                        -- JSON: [{id,action,dialogue,duration_estimate,beat_type}]
    style_guide     TEXT,                        -- JSON: 风格圣经（若与分镜同源）
    raw             TEXT,                        -- 原始 script.json 全文
    source_path     TEXT,                        -- 原 script.json 路径
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (project_id)
);

-- ---------------------------------------------------------------- 分镜
-- 分镜是**全流程唯一真源**：出图、视频、拼接三个阶段只读它。
CREATE TABLE IF NOT EXISTS manju_storyboards (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id      INTEGER NOT NULL REFERENCES manju_projects(id) ON DELETE CASCADE,
    shot_index      INTEGER NOT NULL,            -- 镜号序号（从 0 起）
    shot_id         TEXT NOT NULL,               -- 如 S01
    duration_seconds REAL,
    shot_size       TEXT,                        -- 远景/全景/中景/近景/特写/大特写
    camera_angle    TEXT,                        -- 平视/俯视/仰视/过肩/主观/俯拍顶视
    camera_move     TEXT,                        -- 固定/推/拉/摇/移/跟/升降/手持跟随
    action          TEXT,
    dialogue        TEXT,                        -- JSON: [{character,line}]
    characters      TEXT,                        -- JSON: [name]
    scene_id        TEXT,
    costume_lock    TEXT,
    props           TEXT,                        -- JSON: [prop]
    image_prompt    TEXT,                        -- 出图提示词（英文）
    video_prompt    TEXT,                        -- 视频提示词（英文，只写运动）
    negative_prompt TEXT,
    continuity_from TEXT,                        -- 上一镜 id
    continuity_mode TEXT,                        -- cut / chain
    is_key_moment   INTEGER DEFAULT 0,
    style_guide     TEXT,                        -- JSON: 风格圣经（仅存一份时冗余在此）
    source_path     TEXT,
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (project_id, shot_id)
);

CREATE INDEX IF NOT EXISTS idx_manju_storyboards_project
    ON manju_storyboards (project_id, shot_index);

-- ---------------------------------------------------------------- 资产
-- 角色锚点、服装造型、场景、道具、风格圣经。
CREATE TABLE IF NOT EXISTS manju_assets (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id      INTEGER NOT NULL REFERENCES manju_projects(id) ON DELETE CASCADE,
    kind            TEXT NOT NULL,
        -- character / costume / scene / prop / style / reference
    asset_id        TEXT,                        -- 角色/场景/道具 id，如 C01 / SC01
    name            TEXT,                        -- 名字
    role            TEXT,                        -- 角色定位 / 场景职能
    description     TEXT,                        -- 外貌 / 环境描述
    lock            TEXT,                        -- 连续性锁（continuity_lock / scene_lock / prop_lock）
    voice_tone      TEXT,                        -- 音色提示词
    file_path       TEXT,                        -- 锚点图/参考图路径
    meta            TEXT,                        -- JSON: 其余字段
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE INDEX IF NOT EXISTS idx_manju_assets_project
    ON manju_assets (project_id, kind);
CREATE UNIQUE INDEX IF NOT EXISTS idx_manju_assets_uniq
    ON manju_assets (project_id, kind, COALESCE(asset_id, ''), COALESCE(name, ''));

-- ---------------------------------------------------------------- 产出
-- 关键帧、视频片段、成片、预览图。**文件留在原处，库里只存路径。**
CREATE TABLE IF NOT EXISTS manju_outputs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id      INTEGER REFERENCES manju_projects(id) ON DELETE CASCADE,
    kind            TEXT NOT NULL,
        -- keyframe / clip / final / preview / subtitle / audio
    aspect          TEXT,                        -- vertical / horizontal
    shot_id         TEXT,                        -- 关键帧/片段归属的镜号
    path            TEXT NOT NULL,               -- 文件绝对路径
    duration_seconds REAL,
    size_bytes      INTEGER,
    width           INTEGER,
    height          INTEGER,
    meta            TEXT,                        -- JSON: 额外信息（如 chain 检查结果）
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE INDEX IF NOT EXISTS idx_manju_outputs_project
    ON manju_outputs (project_id, kind);
CREATE INDEX IF NOT EXISTS idx_manju_outputs_kind
    ON manju_outputs (kind, created_at DESC);
-- 同一个文件只登记一次（导入脚本可重复跑）
CREATE UNIQUE INDEX IF NOT EXISTS idx_manju_outputs_path
    ON manju_outputs (path);

-- ---------------------------------------------------------------- 执行记录
-- 每跑一步记一行：哪一步、成没成、花了多久。
CREATE TABLE IF NOT EXISTS manju_runs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id      INTEGER REFERENCES manju_projects(id) ON DELETE CASCADE,
    step            TEXT NOT NULL,
        -- script / storyboard / assets / keyframes / video / assemble / probe / doctor
    status          TEXT NOT NULL DEFAULT 'running',  -- running / ok / failed
    started_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    finished_at     TEXT,
    elapsed_seconds REAL,
    detail          TEXT,                        -- JSON: 产出摘要 / 错误
    note            TEXT
);

CREATE INDEX IF NOT EXISTS idx_manju_runs_project
    ON manju_runs (project_id, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_manju_runs_step
    ON manju_runs (step, started_at DESC);

-- ---------------------------------------------------------------- 阶段能力台账
-- 「这个阶段到底实现了没有」——**如实记录**，供界面显示已完成/未完成。
-- 这是本次迁移的核心诉求：半成品要如实标出来，而不是硬凑。
CREATE TABLE IF NOT EXISTS manju_stage_status (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    step            TEXT NOT NULL UNIQUE,        -- script / storyboard / ...
    name            TEXT NOT NULL,               -- 中文名，如「生成剧本」
    implemented     INTEGER NOT NULL DEFAULT 0,  -- 1=可用 0=未完成
    verified        INTEGER NOT NULL DEFAULT 0,  -- 1=有实测证据
    engine_entry    TEXT,                        -- 引擎里的子命令
    evidence        TEXT,                        -- 实测证据（一句话）
    known_gaps      TEXT,                        -- 已知不足
    sort_order      INTEGER NOT NULL DEFAULT 0
);

-- ---------------------------------------------------------------- 模块自述
-- 模块的路径与外部依赖（模型权重指向、ComfyUI 地址等）。
CREATE TABLE IF NOT EXISTS manju_meta (
    key             TEXT PRIMARY KEY,
    value           TEXT NOT NULL,
    updated_at      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
