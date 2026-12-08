# 玄学命理 · 模块说明

原项目 `~/WorkBuddy/AI综合办公台/projects/玄学推测`（玄枢运势）迁入工作台，
改名「玄学命理」，数据并入 `data/hub.db`，功能大幅扩展。

## 目录

```
hub/modules/fortune/
├── paths.py          模块路径（全部从 hub.paths 推导）
├── engine.py         推算内核：干支/五行/十神/大运/流年/万年历/六维评分
├── divinations.py    六种占卜体系（确定性算法）
├── yijing_data.py    六十四卦数据表（卦辞/象辞/断语）
├── deck_builtin.py   内置精简牌库（降级用）
├── store.py          数据存取（读写真实 hub.db，表前缀 fortune_）
├── service.py        业务层：推算 + 落库 + 调工作台 AI 出解读
├── theme.py          主题色（v3「宣纸墨朱」：纸 / 墨 / 朱砂 / 鎏金 / 青瓷）
├── charts.py         16 个纯 SVG 图表（零依赖、零构建）
├── render.py         HTML 渲染（宣纸底 + 玻璃压膜 + 朱批，v3 信息架构）
├── server.py         HTTP 服务（端口 8913）
├── assets/           塔罗牌库（78 张 RWS + 中文对照）
└── scripts/
    ├── import_legacy.py  历史数据导入（原项目 → hub.db）
    ├── ui_test.py        Playwright 前端自检（截图）
    └── shots_v3.py       v3 验收：截图 + 八字保存回归 + 确定性 + 配色对比
```

## 数据表（`data/hub.db`，前缀 `fortune_`）

| 表 | 内容 |
|---|---|
| `fortune_profiles` | 命主档案：姓名/性别/生辰(阳历+农历)/时辰/出生地/四柱/喜忌/默认标志 |
| `fortune_bazi` | 八字详情：四柱 JSON、五行分布与旺衰、大运、流年、十神 |
| `fortune_readings` | 各周期推演结果（日/周/月/季/年），含六维分数与解读文案 |
| `fortune_divinations` | 占卜记录（八卦/易经/六壬/梅花/塔罗/星象） |
| `fortune_casts` | 每日大六壬课缓存（原 `daily_cast/*.json`） |

迁移脚本：`hub/migrations/020_fortune.sql`

## 五种周期

`/api/reading?cycle=day|week|month|quarter|year&date=YYYY-MM-DD`

| 周期 | 取样 | 说明 |
|---|---|---|
| day | 1 天 | 当天 |
| week | 7 天 | ISO 周（周一起） |
| month | 30 天 | 自然月 |
| **quarter** | 13 天 | **自然季度（新增）** |
| year | 13 天 | 自然年，均匀抽样 |

六维分数 = 结构底分(0–50) + 周期分(0–30) + 课象分(−10~+15) + 牌象微调(−5~+8) + 日历微调(−5~+8)，
加权总分为 事业/财运/健康 各 0.20 + 爱情/人际 各 0.15 + 友谊 0.10。

## 六种占卜

全部**基于干支/五行/卦象的确定性算法** —— 同样的输入永远给同样的结果。
AI 只负责最后的解读文案，不参与推算。

| 体系 | 实现程度 | 内容 |
|---|---|---|
| 八卦 | 真算 | 先天/后天卦、装卦、动爻、变卦、互卦、五行生克、卦宫 |
| 易经 | 真算 | 六十四卦全表、卦辞、象辞、爻辞、动爻变卦、京房八宫序 |
| 大六壬/小六壬 | 真算 | 起课（节气+农历月+日时干支）、四课三传、天地盘、三宫、六亲天将、简断 |
| 梅花易数 | 真算 | 时间起卦/数字起卦、体用生克、互卦变卦、吉凶判定 |
| 塔罗占卜 | 真算 | 5 种牌阵（单牌/三张/凯尔特十字/马蹄阵等）、78 张牌、正逆位、牌意 |
| 星象星座 | 简化 | 十二星座、上升/天顶、十二宫宫主星、日月五星落座、相位 |

## 接口

```
GET  /                       首页（HTML）
GET  /reading?cycle=&date=   运势页（HTML）
GET  /divine?system=&q=      占卜页（HTML）
GET  /bazi                   八字档案页（HTML）
GET  /history?cycle=         历史推演页（HTML）
GET  /api/reading?cycle=&date=     JSON
GET  /api/interpret?cycle=&date=   JSON（调 AI 重新出解读，较慢）
GET  /api/profile  /api/bazi  /api/divinations  /api/casts  /api/history
POST /api/profile            保存命主档案（填生辰会自动推四柱 + 重算大运流年）
POST /api/divination         起一卦（system/question/date/numbers/spread/method/ai）
GET  /health
```

## 模型

解读文案走工作台统一模型层，模块内不存任何密钥：

```python
from hub import ai as hub_ai
await hub_ai.ai.chat([...])
```

**算分不调模型**（确定性、快），需要新文案时走 `/api/interpret` 或 `?ai=1`。

## 依赖

```
lunar_python==1.4.9    # 农历/干支/节气/万年历
kinliuren==0.1.2.9     # 大六壬起课
```

装在工作台自己的 venv：`~/AI-Hub/.venv/`

## 脚本

```bash
# 导入原项目数据（只读原目录，不删不改）
~/AI-Hub/.venv/bin/python hub/modules/fortune/scripts/import_legacy.py
~/AI-Hub/.venv/bin/python hub/modules/fortune/scripts/import_legacy.py --dry-run

# 前端自检（Playwright，截图到 logs/fortune-shots/）
~/AI-Hub/.venv/bin/python hub/modules/fortune/scripts/ui_test.py

# 启动服务
~/AI-Hub/.venv/bin/python hub/modules/fortune/server.py --port 8913
```

## 口径自检

`engine.self_check()` 校验三段：
① 锚点 2000-01-01 = 戊午 ② 出生日日柱 ③ 目标日日柱。

## 界面（v3）

**配色**：宣纸米白 + 焦墨 + 朱砂 + 鎏金 + 青瓷（见 `theme.py`，设计理由见 `docs/DESIGN-v3.md`）。
彻底替换 v2 的深紫渐变（平均亮度 54 → 247）。

**图表**：16 个纯 SVG，全部有标题 / 图例 / 数值标注，尺寸从 340 到 760 宽：

| 图表 | 尺寸 | 用在哪 |
|---|---|---|
| score_gauge 综合分仪表 | 250×156 | 运势页 hero |
| radar 六维雷达 | 490×490 | 运势页（独立大图） |
| score_breakdown 六维构成拆解 | 700×~400 | 运势页 |
| daily_curve 走势曲线 | 760×300 | 运势页 / 历史页 |
| month_heatmap 12月×6维热力 | 660×410 | 运势页 |
| dayun_liunian_dual 大运×流年双轴 | 760×380 | 运势页 / 八字页 |
| gan_zhi_bars 流年干支力量 | 760×320 | 运势页 / 八字页 |
| wuxing_donut 五行环形 | 340×340 | 八字页 |
| wuxing_bars 五行强弱柱 | 520×300 | 八字页 |
| wuxing_cycle 五行生克关系 | 540×520 | 八字页 |
| shishen_bars 十神力量 | 520×330 | 八字页 |
| dayun_curve 大运走势 | 760×330 | 八字页 |
| confidence_meter 占卜置信度 | 440×150 | 占卜页 |
| hexagram 卦象 | 340×270 | 八卦 / 易经 |
| tarot_spread 牌阵 | 动态 | 塔罗 |
| ti_yong_graph 体用生克 | 460×236 | 梅花 |

验收：`~/AI-Hub/.venv/bin/python hub/modules/fortune/scripts/shots_v3.py`
（截图落在 `docs/after/`，改前对照在 `docs/before/`）
