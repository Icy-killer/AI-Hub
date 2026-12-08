-- 042_plant_cultivation.sql
--
-- 植物看台 v2（2026-11-30）
--
-- 用户反馈：
--   · 「富贵竹可以水培也可以种土壤」→ 栽培方式必须**记录在档案里**，
--     而且要**参与计算**（土培/水培的浇水间隔差 2~3 倍）
--   · 「柠檬树肯定非常需要结果子」→ 要能标记这是**结果类 / 采收类**
--   · 「对病虫害的治理缺失」→ 健康观察要能挂上病虫害
--
-- 本次新增：
--   plant_specimens.cultivation   栽培方式（水培/土培/半水培）
--   plant_specimens.growth_goal   栽培目标（观赏/结果/采收/复叶）
--   plant_specimens.pests         JSON：该株当前/易患病虫害
--   plant_health_observations.pest_key  观察记录关联的病虫害

ALTER TABLE plant_specimens ADD COLUMN cultivation TEXT DEFAULT '土培';
ALTER TABLE plant_specimens ADD COLUMN growth_goal  TEXT DEFAULT '';
ALTER TABLE plant_specimens ADD COLUMN pests         TEXT DEFAULT '';

ALTER TABLE plant_health_observations ADD COLUMN pest_key TEXT DEFAULT '';

CREATE INDEX IF NOT EXISTS idx_plant_spec_cultivation ON plant_specimens(cultivation);
