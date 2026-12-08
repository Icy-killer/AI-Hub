-- 仿手写稿（handwriting）· 数据表
--
-- 迁自「手写模拟器」(/Users/jiahu/WorkBuddy/手写模拟器)。
-- 老数据（字体库、纸张库、渲染记录）由 tools/import_handwriting_data.py 导入。
--
-- 四张表：
--   handwriting_fonts      字体库（个人笔迹建的字体 + 开源手写体 + 元数据）
--   handwriting_templates  稿纸/试卷模板
--   handwriting_tasks      填字任务记录
--   handwriting_sessions   使用记录

CREATE TABLE IF NOT EXISTS handwriting_fonts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    path        TEXT NOT NULL UNIQUE,          -- 字体文件绝对路径
    name        TEXT NOT NULL,                 -- 显示名（中文优先）
    family      TEXT DEFAULT '',               -- 字体家族名
    style       TEXT DEFAULT '',               -- 风格标签：手写/楷体/毛笔/卡通
    note        TEXT DEFAULT '',               -- 一句话说明
    licence     TEXT DEFAULT 'unknown',        -- ofl / apache / personal / unknown
    source      TEXT DEFAULT '',               -- 来源分类：bundled / system / personal
    source_url  TEXT DEFAULT '',               -- 下载地址
    bytes       INTEGER DEFAULT 0,
    glyphs      INTEGER DEFAULT 0,             -- 总字形数
    cjk         INTEGER DEFAULT 0,             -- 汉字数
    tags        TEXT DEFAULT '',               -- 逗号分隔的附加标签
    is_personal INTEGER DEFAULT 0,            -- 1 = 由照片提取的个人笔迹字体
    personal    TEXT DEFAULT '',               -- 个人笔迹说明（家族名 / 源照片）
    photo       TEXT DEFAULT '',               -- 来源照片路径
    params      TEXT DEFAULT '',               -- 构建参数（JSON）
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_handwriting_fonts_style   ON handwriting_fonts(style);
CREATE INDEX IF NOT EXISTS idx_handwriting_fonts_source  ON handwriting_fonts(source);
CREATE INDEX IF NOT EXISTS idx_handwriting_fonts_personal ON handwriting_fonts(is_personal);

CREATE TABLE IF NOT EXISTS handwriting_templates (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    path       TEXT NOT NULL UNIQUE,           -- 纸张图片路径
    name       TEXT NOT NULL,
    kind       TEXT DEFAULT 'paper',           -- paper | template | exam
    width      INTEGER DEFAULT 0,
    height     INTEGER DEFAULT 0,
    note       TEXT DEFAULT '',
    meta       TEXT DEFAULT '',                -- JSON
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_handwriting_templates_kind ON handwriting_templates(kind);

CREATE TABLE IF NOT EXISTS handwriting_tasks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    kind        TEXT DEFAULT 'render',          -- render | pdf | font_build | extract
    text        TEXT DEFAULT '',
    chars       INTEGER DEFAULT 0,
    font        TEXT DEFAULT '',
    paper       TEXT DEFAULT '',
    seed        INTEGER,
    pages       INTEGER DEFAULT 1,
    params      TEXT DEFAULT '',                -- JSON
    output      TEXT DEFAULT '',                -- 产物路径
    duration_ms INTEGER DEFAULT 0,
    status      TEXT DEFAULT 'ok',
    note        TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_handwriting_tasks_ts   ON handwriting_tasks(ts);
CREATE INDEX IF NOT EXISTS idx_handwriting_tasks_kind ON handwriting_tasks(kind);

CREATE TABLE IF NOT EXISTS handwriting_sessions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    ended_at   TEXT,
    agent      TEXT DEFAULT 'user',
    tasks      INTEGER DEFAULT 0,
    meta       TEXT DEFAULT ''                  -- JSON
);

CREATE INDEX IF NOT EXISTS idx_handwriting_sessions_started ON handwriting_sessions(started_at);
