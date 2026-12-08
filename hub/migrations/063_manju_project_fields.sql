-- 063 · 本地漫剧项目补字段
--
-- 背景（2026-12-04）：
--   新建项目表单让用户填了「主要角色」「核心冲突」，但 manju_projects 表
--   **没有这两列** → 用户填的内容**静默丢失**（存不进去）。
--   同时引擎 `manju script --characters/--conflict` 拿不到值，
--   只能吃硬编码默认值（"2-3 个核心人物" / "一个具体且可视化的矛盾"），
--   生成的剧本和用户想要的完全对不上。
--
--   同时 aspect/genre/tone/total_seconds 已有，但 store.create_project
--   需要真正把它们写进来。

ALTER TABLE manju_projects ADD COLUMN characters TEXT;   -- 主要角色（人物提示）
ALTER TABLE manju_projects ADD COLUMN conflict   TEXT;   -- 核心冲突（一句话）
ALTER TABLE manju_projects ADD COLUMN episode_count INTEGER DEFAULT 1; -- 集数
