-- 050_manju_jobs.sql —— 本地漫剧 · 任务队列（把剪辑/生成任务「派下去」异步跑）
--
-- 用户原话：
--   「无法做剪辑任务下放」「找不到新建项目、删除项目」「视频优化也没有」
--
-- manju_tasks 是「引擎跑过什么」的留痕（同步调用的内部记录），
-- 本表 manju_jobs 才是**用户可见的队列**：排队 → 进行中 → 完成/失败/取消，
-- 带优先级、进度、耗时、失败原因，可取消、可重试、可批量派发。
--
-- 服务重启后仍然在：queued 的继续排，running 的标成「中断」等人重试。

CREATE TABLE IF NOT EXISTS manju_jobs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id      INTEGER REFERENCES manju_projects(id) ON DELETE CASCADE,
    kind            TEXT NOT NULL DEFAULT 'run',
        -- run      跑一个流水线阶段（可只跑某几镜）
        -- check    截断复检（不产出文件，快速体检）
        -- optimize 视频优化（单支成片转码/调色/导出）
        -- recut    剪辑重拼（按分镜把片段重接 + 转场 + 节奏）
        -- export   按平台预设导出
    stage           TEXT,                        -- script/storyboard/assets/keyframes/video/assemble/optimize
    title           TEXT,                        -- 界面显示的中文任务名，如「关键帧 S03」
    units           TEXT,                        -- JSON 数组：涉及哪些单元（S01/S02…）
    params          TEXT,                        -- JSON：档位/画幅/转场/导出参数…
    priority        INTEGER NOT NULL DEFAULT 1,  -- 0 低 / 1 普通 / 2 高
    status          TEXT NOT NULL DEFAULT 'queued',
        -- queued 排队 / running 进行中 / ok 完成 / failed 失败 / cancelled 已取消
    progress        REAL,                        -- 0..1；NULL = 不确定进度（引擎单步不可切分）
    progress_text   TEXT,                        -- 「7/30 张」「已用 42s」
    note            TEXT,                        -- 失败原因 / 结果摘要
    result          TEXT,                        -- JSON：结构化的执行结果
    attempts        INTEGER NOT NULL DEFAULT 0,
    elapsed_seconds REAL,
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    started_at      TEXT,
    finished_at     TEXT
);

CREATE INDEX IF NOT EXISTS idx_manju_jobs_status
    ON manju_jobs (status, priority DESC, id);
CREATE INDEX IF NOT EXISTS idx_manju_jobs_project
    ON manju_jobs (project_id, created_at DESC);
