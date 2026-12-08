-- 030_manju_workflow.sql —— 本地漫剧 · 工作流升级（档位 / 参考素材 / 截断 / 修复）
--
-- 本次升级对应用户诉求：
--   「生图和漫剧有类似的工作流、脚本、图文、模型选择」
--   「直接用生成时间、质量来表达」（档位 → hub/presets.py）
--   「参考」（统一参考素材机制，角色复用本地生图角色库）
--   「最重要还有修复、截断状态」
--
-- 新增四张表（不动 020_manju.sql 里已有的表，避免破坏既有数据）：
--   manju_stage_state   阶段状态（待办/进行中/成功/失败/截断/已降级/未实现）
--   manju_truncations   截断项（含可操作处理动作）
--   manju_refs          参考素材（角色锚点/风格/场景/构图），角色**复用**生图角色库
--   manju_tasks         任务记录（修复/断点续跑/批量重试的过程留痕）

-- ---------------------------------------------------------------- 阶段状态
-- 一个项目每个阶段一行。status 取值见 store.STAGE_STATUSES。
CREATE TABLE IF NOT EXISTS manju_stage_state (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id      INTEGER NOT NULL REFERENCES manju_projects(id) ON DELETE CASCADE,
    stage           TEXT NOT NULL,               -- script/storyboard/assets/keyframes/video/audio/assemble
    status          TEXT NOT NULL DEFAULT 'pending',
        -- pending 待办 / running 进行中 / ok 成功 / failed 失败
        -- truncated 截断 / degraded 已降级 / unimplemented 未实现
    detail          TEXT,                        -- JSON: 产出摘要 / 错误信息
    tier            TEXT,                        -- 用的哪一档（swift/standard/ultra）
    elapsed_seconds REAL,
    meta            TEXT,                        -- JSON: 其余信息（产出数、单元进度…）
    updated_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (project_id, stage)
);

CREATE INDEX IF NOT EXISTS idx_manju_stage_state_project
    ON manju_stage_state (project_id);

-- ---------------------------------------------------------------- 截断
-- 每一处「内容被悄悄切掉」的地方都记一行，带可操作的处理动作。
CREATE TABLE IF NOT EXISTS manju_truncations (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id      INTEGER NOT NULL REFERENCES manju_projects(id) ON DELETE CASCADE,
    stage           TEXT NOT NULL,
    item_id         TEXT NOT NULL,               -- 如 S07.dialogue_overflow
    severity        TEXT NOT NULL DEFAULT 'warn', -- error / warn
    target          TEXT,                        -- 具体镜头/节拍 id
    title           TEXT,                        -- 中文标题
    detail          TEXT,                        -- 具体说明（带数字）
    actions         TEXT,                        -- JSON: [{id,label,kind,arg}]
    auto_fix        TEXT,                        -- 默认一键修复动作 id
    resolved        INTEGER NOT NULL DEFAULT 0,  -- 1=已处理
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (project_id, item_id)
);

CREATE INDEX IF NOT EXISTS idx_manju_truncations_project
    ON manju_truncations (project_id, stage, resolved);

-- ---------------------------------------------------------------- 参考素材
-- 统一「参考素材」概念：图片 + 用途标注 + 可选绑定对象。
-- kind: character 角色锚点 / style 风格参考 / scene 场景参考 / composition 构图参考
--
-- ⚠️ 角色**不另存一套**：source='imagegen' 的记录指向
--    imagegen_characters / imagegen_character_refs（本地生图模块的角色库）。
--    漫剧只是「绑定 + 取用」，避免两套角色数据打架。
CREATE TABLE IF NOT EXISTS manju_refs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id      INTEGER NOT NULL REFERENCES manju_projects(id) ON DELETE CASCADE,
    kind            TEXT NOT NULL DEFAULT 'character',
        -- character / style / scene / composition
    name            TEXT,                        -- 展示名
    file_path       TEXT,                        -- 图片绝对路径
    source          TEXT NOT NULL DEFAULT 'manual',
        -- manual 手动上传 / imagegen 复用生图角色库 / project 项目内产出
    character_id    TEXT,                        -- 复用时指向 imagegen_characters.id
    bind_target     TEXT,                        -- 绑定到本项目的角色 id（如 C01）
    note            TEXT,
    meta            TEXT,                        -- JSON: 其余信息
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE INDEX IF NOT EXISTS idx_manju_refs_project
    ON manju_refs (project_id, kind);

-- ---------------------------------------------------------------- 任务
-- 修复 / 断点续跑 / 批量重试的过程留痕。
-- mode: stage 阶段级 / unit 单元级 / element 元素级（补缺失）
CREATE TABLE IF NOT EXISTS manju_tasks (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id      INTEGER REFERENCES manju_projects(id) ON DELETE CASCADE,
    stage           TEXT NOT NULL,
    unit            TEXT,                        -- 单元 id（逗号分隔多个）
    mode            TEXT NOT NULL DEFAULT 'stage',
    status          TEXT NOT NULL DEFAULT 'running',
        -- running / ok / failed / degraded / cancelled
    attempts        INTEGER NOT NULL DEFAULT 0,   -- 已重试次数
    detail          TEXT,                        -- JSON: 引擎原始返回
    note            TEXT,
    started_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    finished_at     TEXT,
    elapsed_seconds REAL
);

CREATE INDEX IF NOT EXISTS idx_manju_tasks_project
    ON manju_tasks (project_id, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_manju_tasks_stage
    ON manju_tasks (stage, started_at DESC);
