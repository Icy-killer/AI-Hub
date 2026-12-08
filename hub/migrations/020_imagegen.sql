-- 贾虎 AI 工作台 · 本地生图模块
-- 模块：imagegen（本地生图）
-- 来源：ComfyUI 引擎 + AI 生成控制台 + 雪宝出图

-- ============================================================
-- 模型登记表（★ 规整后的模型清单）
-- ============================================================
CREATE TABLE IF NOT EXISTS imagegen_models (
    id           TEXT PRIMARY KEY,           -- 唯一标识，如 unet:z_image_turbo_int8_convrot
    name         TEXT NOT NULL,              -- 显示名
    kind         TEXT NOT NULL,              -- checkpoint/unet/clip/vae/lora/embedding/clip_vision/controlnet/ipadapter/upscale/diffusion_model/text_encoder/model_patch
    filename     TEXT NOT NULL,              -- 实际文件名（ComfyUI 枚举用的名字）
    path         TEXT NOT NULL DEFAULT '',   -- 完整路径
    size_bytes   INTEGER NOT NULL DEFAULT 0,
    supports     TEXT NOT NULL DEFAULT '',   -- 支持能力，逗号分隔：t2i,i2i,video,ipadapter,upscale
    status       TEXT NOT NULL DEFAULT 'unverified',  -- ok可用 / missing缺失 / unverified未验证
    note         TEXT NOT NULL DEFAULT '',
    last_checked TEXT NOT NULL DEFAULT '',   -- 最近盘点时间
    created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_imagegen_models_kind   ON imagegen_models(kind);
CREATE INDEX IF NOT EXISTS idx_imagegen_models_status ON imagegen_models(status);

-- ============================================================
-- 风格库（51 种中文化风格）
-- ============================================================
CREATE TABLE IF NOT EXISTS imagegen_styles (
    id          TEXT PRIMARY KEY,            -- 风格 key（LoRA 文件名去后缀）
    name        TEXT NOT NULL,               -- 中文名
    en_name     TEXT NOT NULL DEFAULT '',    -- 英文原名
    note        TEXT NOT NULL DEFAULT '',    -- 一句话说明
    lora_file   TEXT NOT NULL DEFAULT '',    -- LoRA 相对文件名（flux-styles/xxx.safetensors）
    available   INTEGER NOT NULL DEFAULT 1,  -- 磁盘上是否还在
    sort_order  INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_imagegen_styles_sort ON imagegen_styles(sort_order);

-- ============================================================
-- 工作流定义
-- ============================================================
CREATE TABLE IF NOT EXISTS imagegen_workflows (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    kind        TEXT NOT NULL DEFAULT 't2i',  -- t2i/i2i/inpaint/video
    description TEXT NOT NULL DEFAULT '',
    prompt_json TEXT NOT NULL DEFAULT '{}',  -- ComfyUI API 格式的工作流（不含可变参数）
    params      TEXT NOT NULL DEFAULT '{}',  -- 默认参数 JSON
    tags        TEXT NOT NULL DEFAULT '',
    built_in    INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- ============================================================
-- 出图记录
-- ============================================================
CREATE TABLE IF NOT EXISTS imagegen_outputs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    mode          TEXT NOT NULL DEFAULT 't2i',   -- t2i 文生图 / character 专人专图 / i2i 图生图 / inpaint 修图
    prompt        TEXT NOT NULL DEFAULT '',
    negative      TEXT NOT NULL DEFAULT '',
    model_id      TEXT NOT NULL DEFAULT '',
    style_id      TEXT NOT NULL DEFAULT '',
    character_id  TEXT NOT NULL DEFAULT '',      -- 角色档案 id
    workflow_id   TEXT NOT NULL DEFAULT '',
    seed          INTEGER NOT NULL DEFAULT 0,
    width         INTEGER NOT NULL DEFAULT 1024,
    height        INTEGER NOT NULL DEFAULT 1024,
    steps         INTEGER NOT NULL DEFAULT 0,
    file_path     TEXT NOT NULL DEFAULT '',       -- 落到工作台的绝对路径
    file_name     TEXT NOT NULL DEFAULT '',
    preview_url   TEXT NOT NULL DEFAULT '',       -- 服务内相对 URL
    size_bytes    INTEGER NOT NULL DEFAULT 0,
    duration_ms   INTEGER NOT NULL DEFAULT 0,
    status        TEXT NOT NULL DEFAULT 'ok',     -- ok / failed
    error         TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_imagegen_outputs_created ON imagegen_outputs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_imagegen_outputs_mode    ON imagegen_outputs(mode);
CREATE INDEX IF NOT EXISTS idx_imagegen_outputs_char    ON imagegen_outputs(character_id);

-- ============================================================
-- 角色档案（专人专图：雪宝等）
-- ============================================================
CREATE TABLE IF NOT EXISTS imagegen_characters (
    id           TEXT PRIMARY KEY,           -- 如 xuebao
    name         TEXT NOT NULL,              -- 雪宝
    display_name TEXT NOT NULL DEFAULT '',   -- 展示名
    description  TEXT NOT NULL DEFAULT '',
    prompt_core  TEXT NOT NULL DEFAULT '',   -- 身份核心提示词（FLUX 英文）
    negative     TEXT NOT NULL DEFAULT '',   -- 反向提示词
    lora_file    TEXT NOT NULL DEFAULT '',   -- 角色 LoRA
    lora_strength REAL NOT NULL DEFAULT 1.0,
    ref_strategy TEXT NOT NULL DEFAULT 'lora', -- lora / ipadapter / uso / none
    ip_scale     REAL NOT NULL DEFAULT 0.75,
    source_path  TEXT NOT NULL DEFAULT '',   -- 原项目目录
    extra        TEXT NOT NULL DEFAULT '{}', -- JSON：场景/服装/景别预设
    created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- ============================================================
-- 角色参考图
-- ============================================================
CREATE TABLE IF NOT EXISTS imagegen_character_refs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id TEXT NOT NULL,
    name         TEXT NOT NULL DEFAULT '',
    file_path    TEXT NOT NULL DEFAULT '',   -- 本地绝对路径
    preview_url  TEXT NOT NULL DEFAULT '',   -- 服务内相对 URL
    kind         TEXT NOT NULL DEFAULT 'master',  -- master母版 / face脸 / body全身 / scene场景
    note         TEXT NOT NULL DEFAULT '',
    is_primary   INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    FOREIGN KEY (character_id) REFERENCES imagegen_characters(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_imagegen_refs_char ON imagegen_character_refs(character_id);
