-- 贾虎 AI 工作台 · 本地生图模块 · 角色管理扩展
-- 需求：角色可录入 / 删除 / 新增（专人专图不止雪宝）

-- ============================================================
-- 角色档案：补齐「录入新角色」需要的字段
-- ============================================================
-- 原有字段：id / name / display_name / description / prompt_core / negative /
--            lora_file / lora_strength / ref_strategy / ip_scale / source_path / extra
-- 新增字段：
--   face_features  脸部特征描述（提示词用）—— ⚠️ 铁律：绝不写嘴角/嘴唇形状描述
--   outfits        服装/发型预设（JSON 数组：[{id,name,prompt}]）
--   locks          锁定项（JSON 数组：出图时不能被改掉的特征描述）
--   notes          备注
--   is_builtin     是否内置角色（内置角色删除前要警告）
--   status         启用/停用
ALTER TABLE imagegen_characters ADD COLUMN face_features TEXT NOT NULL DEFAULT '';
ALTER TABLE imagegen_characters ADD COLUMN outfits       TEXT NOT NULL DEFAULT '[]';
ALTER TABLE imagegen_characters ADD COLUMN locks         TEXT NOT NULL DEFAULT '[]';
ALTER TABLE imagegen_characters ADD COLUMN notes         TEXT NOT NULL DEFAULT '';
ALTER TABLE imagegen_characters ADD COLUMN is_builtin    INTEGER NOT NULL DEFAULT 0;
ALTER TABLE imagegen_characters ADD COLUMN status        TEXT NOT NULL DEFAULT 'active';
-- gender：male/female/neutral —— 只影响提示词里的代词
-- ⚠️ 踩过的坑：场景预设里写死 "she / her" 会把男性参考图直接带成女性脸
ALTER TABLE imagegen_characters ADD COLUMN gender        TEXT NOT NULL DEFAULT 'neutral';

-- ============================================================
-- 角色参考图：支持「辅参考」选择与排序
-- ============================================================
ALTER TABLE imagegen_character_refs ADD COLUMN weight REAL NOT NULL DEFAULT 1.0;
ALTER TABLE imagegen_character_refs ADD COLUMN sort_order INTEGER NOT NULL DEFAULT 0;

-- ============================================================
-- 角色出图：记录用了哪些参考图（便于「选哪些参考图出图」回溯）
-- ============================================================
CREATE TABLE IF NOT EXISTS imagegen_character_runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id  TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    scene         TEXT NOT NULL DEFAULT '',
    prompt        TEXT NOT NULL DEFAULT '',
    ref_ids       TEXT NOT NULL DEFAULT '[]',   -- JSON 数组：本次用的参考图 id
    ref_names     TEXT NOT NULL DEFAULT '[]',   -- JSON 数组：参考图名
    output_id     INTEGER NOT NULL DEFAULT 0,   -- imagegen_outputs.id
    file_path     TEXT NOT NULL DEFAULT '',
    seed          INTEGER NOT NULL DEFAULT 0,
    duration_ms   INTEGER NOT NULL DEFAULT 0,
    status        TEXT NOT NULL DEFAULT 'ok'
);
CREATE INDEX IF NOT EXISTS idx_imagegen_runs_char ON imagegen_character_runs(character_id);
