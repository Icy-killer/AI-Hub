# 彩票预判模块

端口 **8923** · 路径 `hub/modules/lottery/` · 表前缀 `lottery_`

---

## ⚠️ 一句话声明

> 彩票开奖是**独立随机事件**，每一期都不受历史号码影响。
> 本模块输出的是**统计特征的排序参考**，**不是中奖概率**，也不构成任何投注建议。

---

## 四块内容

| 块 | 说明 | 入口 |
|---|---|---|
| **开奖数据** | 福彩/体彩**官方接口**真实抓取，近 210 期落库，可检索 | `fetcher.py` / `store.py` |
| **预测引擎** | 长周期回归压力 + 短周期频率趋势 综合打分 | `engine.py` |
| **玄学参考** | 河图五行 / 天干地支 / 洛书八卦 / 六十四卦（趣味层，权重 ≤15%） | `knowledge.py` |
| **AI 解读** | 可选，把统计结果组织成人话（不生成号码） | `ai_helper.py` |

---

## 数据源

### ① 中国福利彩票发行管理中心官网

```
https://www.cwl.gov.cn/cwl_admin/front/cwlkj/search/kjxx/findDrawNotice
  ?name=ssq|3d|qlc&issueCount=&pageNo=1&pageSize=300&systemType=PC
```

| 返回字段 | 映射到 |
|---|---|
| `code` | `issue`（期号） |
| `date` | `draw_date`（`2026-11-29(日)` → `2026-11-29`） |
| `red` | 红球 / 基本号 / 三位数字（逗号分隔） |
| `blue` | 蓝球 / 特别号 |
| `sales` | `sales`（销售额，元） |
| `poolmoney` | `pool`（奖池，元） |

> ⚠️ 该站**没有 CORS 头**，浏览器直连会被拦 → 必须服务端抓。
> `pageSize` 实测可到 300，一次请求够 200+ 期。

### ② 中国体育彩票官网

```
https://webapi.sporttery.cn/gateway/lottery/getHistoryPageListV1.qry
  ?gameNo=85&provinceId=0&pageSize=100&isVerify=1&pageNo=1
```

| gameNo | 玩法 |
|---|---|
| `85` | 超级大乐透 |
| `35` | 排列3 |
| `350133` | 排列5 |
| `04` | 7星彩 |

| 返回字段 | 映射到 |
|---|---|
| `lotteryDrawNum` | `issue` |
| `lotteryDrawTime` | `draw_date` |
| `lotteryDrawResult` | 号码（空格分隔；大乐透前 5 前区 + 后 2 后区） |
| `poolBalance` | `pool` |
| `totalSaleAmount` | `sales` |

> ⚠️ `pageSize` 上限实测 **100** → 取 200+ 期必须**翻页**（`pageNo` 递增 + 按期号去重）。

### 降级链

```
官方接口 → 重试(2次,指数退避) → 本地已有数据 → 离线真实快照(seed_data.json)
```

**种子数据不是编的假数据** —— 是从官方接口抓取后固化的**真实开奖结果快照**
（`tools/build_lottery_seed.py` 生成，7 个玩法 × 210 期，662 KB）。
断网时模块仍能给出「基于真实历史」的统计特征，并在响应里标 `data_source: "seed"`。

---

## 算法

### 长周期 —— 「概率趋同」的回归压力

窗口默认 **200 期**。每个号码的理论出现概率固定（双色球红球 6/33）。

```
E   = window × pick / pool_size          （超几何期望）
sd  = √(E × (1 - p)),  p = pick / pool_size
z   = (count - E) / sd
long_score = sigmoid(-z / 1.5)
```

- `z < 0`（出现太少）→ **欠账**，回归压力大 → 分数高
- `z > 0`（出现太多）→ **超载**，回落压力大 → 分数低
- 冷热分层：`z ≤ -0.8` 冷号·欠账 / `-0.2~0.2` 均衡 / `≥0.8` 超载

> 诚实说明：在独立同分布抽样下，**回归压力本身不产生可利用的预测优势**。
> 它量化的是「这个号码目前有多偏离均匀」。

### 短周期 —— 频率趋势

窗口默认 **30 期**。检测：

| 指标 | 含义 |
|---|---|
| `gap` | 遗漏期数（距上次出现） |
| `streak` | 连出次数 |
| `gap_mean` / `gap_var` | 出现间隔的均值 / 方差 |
| `recent_gap_mean` | 近期间隔（取最近 `max(3, short_window/3)` 个） |
| `trend_raw` | 升温/降温 = `1 - recent_gap_mean / gap_mean`，夹到 [-1,1] |
| `ewm_rate` | 指数平滑 `s_t = α·x_t + (1-α)·s_{t-1}`，α=0.3 |

```
short_score = 0.45·freq_score + 0.30·heat_score + 0.25·omission_score
```

### 综合

```
score = w_long·long_score + w_short·short_score      （默认 0.55 / 0.45）
final = score × (1 + mystic_boost)                    （玄学是乘性扰动，不是线性加）
```

玄学用**乘性**是为了不让它压过统计层；`mystic_boost ∈ [-0.15, 0.15]`。

### 位次独立玩法（排列3/5、7星彩）

**每位是独立的一次抽签** → 必须**按位次分别统计**，混在一起数没意义。
7星彩前 6 位是 0-9、**末位是 0-14**（官方数据实测确认），用 `per_position` 描述。

### 置信度（**不是中奖概率**）

```
confidence = 0.35·数据充足度 + 0.25·分布均匀度 + 0.40·口径一致性(Spearman)
```

「口径一致性」= 长周期排名与短周期排名的 Spearman 相关系数 —— 各统计口径互相
印证得越好，模型内部一致性越强。

---

## 玄学映射

**映射链**：号码 → 河图数 → 五行/阴阳 → 洛书数 → 八卦 → 六十四卦

| 层 | 依据 |
|---|---|
| 河图五行 | 「天一生水，地六成之；地二生火，天七成之；天三生木，地八成之；地四生金，天九成之；天五生土，地十成之」→ 1/6水 2/7火 3/8木 4/9金 5/10土 |
| 阴阳 | 河图奇数为阳、偶数为阴 |
| 天干地支 | 1 起算循环十干 / 十二支 |
| 洛书数 | 后天八卦数：坎1 坤2 震3 巽4 乾6 兑7 艮8 离9 |
| 先天数 | 先天八卦数：乾1 兑2 离3 震4 巽5 坎6 艮7 坤8 |
| 六十四卦 | 上卦取先天数、下卦取洛书数 → 京房纳甲卦名；**卦辞/断语复用 `fortune.yijing_data`**（不复制，避免两边漂移） |
| 生日关联 | 走 `fortune.birthinfo.pillars_from_birth` 算四柱 → 日主五行 → 喜用神五行 → 对应河图数 |

**玄学加分三条**（合计上限 ±0.15）：
1. 同五行号码**两两相生** → +0.05
2. 卦象断语吉/凶 → ±0.03~0.04
3. 落在河图**生数**（1-5）→ +0.02

号池越大玄学越勉强 → 权重按池子缩放（≤16 不缩，≤33 ×0.8，>33 ×0.6）。

---

## API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 健康检查 |
| GET | `/api/lottery/games` | 玩法列表 + 各自期数 |
| GET | `/api/lottery/draws?game=&limit=&from=&to=&issue=&number=&zone=` | 开奖记录检索 |
| GET | `/api/lottery/stats?game=&window=` | 统计总览（频次/冷热/遗漏/卡方） |
| GET | `/api/lottery/stats/numbers?game=&number=` | 单号画像 + 历史 |
| POST | `/api/lottery/predict` | 预测 |
| GET | `/api/lottery/mystic?game=&number=&birth=` | 玄学排序 / 单号解读 |
| POST | `/api/lottery/mystic` | `{numbers, birth}` → 玄学 + 生辰契合 |
| POST | `/api/lottery/fetch` | 手动触发抓取 |
| GET | `/api/lottery/fetch/log` | 抓取日志（可追溯） |
| GET | `/api/lottery/predictions` | 预测留档（用于回测） |

### predict 请求

```json
{
  "game": "ssq", "method": "comprehensive", "count": 0,
  "long_window": 200, "short_window": 30,
  "w_long": 0.55, "w_short": 0.45, "w_mystic": 0.10,
  "birth": "1990-01-01", "use_ai": false
}
```

### predict 响应（节选）

```json
{
  "game_name": "双色球", "method_label": "长短综合",
  "target_issue": "2026138", "last_issue": "2026137",
  "picks": { "red": [20,21,29,26,7,27], "blue": [14] },
  "confidence": 0.662,
  "confidence_note": "置信度 = 模型内部一致性分数（各统计口径互相吻合的程度），不是中奖概率。…",
  "data_source": "live", "draw_count": 210,
  "windows": { "long": 200, "short": 30 },
  "weights": { "long": 0.55, "short": 0.45, "mystic": 0.1 },
  "zones": [{ "zone":"red", "chi_square":34.25, "dof":32, "uniformity":0.483, … }],
  "detail": [{
    "number": 20, "rank": 1, "picked": true, "final_score": 0.6655,
    "long_z": -1.9, "long_count": 26, "long_expected": 36.36,
    "short_count": 7, "gap": 7, "streak": 2, "trend": "升温",
    "mystic_boost": 0.032,
    "reasons": [
      "长周期：近200期仅出现 26 次（期望 36.36），z=-1.9，回归压力大",
      "短周期：30期出现 7 次，遗漏 7 期，连出 2，升温（近间隔 3.9 vs 史均 6.76）",
      "玄学参考：雷地豫：和乐之象，宜预备而后动，顺势而兴"
    ]
  }],
  "disclaimer": "…", "mystic_disclaimer": "…"
}
```

---

## 文件

```
hub/modules/lottery/
├── __init__.py
├── paths.py          路径 + load_env()
├── knowledge.py      玩法规则 + 玄学映射表
├── store.py          SQLite 读写
├── fetcher.py        官方接口抓取（超时/重试/降级）
├── seed.py           离线快照兜底
├── engine.py         预测引擎（核心）
├── ai_helper.py      LLM 封装
├── server.py         FastAPI
├── seed_data.json    真实开奖结果快照（662 KB）
└── web/
    ├── index.html  style.css  app.js
    └── v5-*.css / v5-*.js   （与 hub/web 共享的 v5 令牌）
hub/migrations/051_lottery.sql
tools/build_lottery_seed.py   重建 seed_data.json
```

---

## 自测

```bash
cd ~/AI-Hub && .venv/bin/python hub/modules/lottery/server.py --port 8923
curl -s http://127.0.0.1:8923/health
curl -s -X POST http://127.0.0.1:8923/api/lottery/predict \
  -H 'Content-Type: application/json' -d '{"game":"ssq"}'
```

重建种子快照：

```bash
cd ~/AI-Hub && .venv/bin/python tools/build_lottery_seed.py
```

---

## ★ 2026-12-06 迭代：数据扩充 + 开票复盘 + 算法建议审批流

### ① 数据扩充（各玩法 → 3000 期目标）

**关键结论：不是「抓取能力不足」，是「历史本身就这么长」。**

| 玩法 | 库中期数 | 历史理论上限 | 完成度 | 3000 目标 | 结论 |
|---|---|---|---|---|---|
| 双色球 ssq | **3536** | 3722 | 95.0% | 达标 | 全量历史已在库 |
| 超级大乐透 dlt | **2957** | 3055 | 96.8% | **缺 43，数学上不成立** | 全量历史已在库 |
| 福彩3D 3d | **4830** | 5085 | 95.0% | 达标 | 全量历史已在库 |
| 七乐彩 qlc | **3020** | 3118 | 96.9% | 达标 | 全量历史已在库 |
| 排列3 pl3 | **7800** | 8056 | 96.8% | 达标 | 全量历史已在库 |
| 排列5 pl5 | **7800** | 8056 | 96.8% | 达标 | 全量历史已在库 |
| 7星彩 qxc | **3423** | 3528 | 97.0% | 达标 | 全量历史已在库 |

> **理论上限怎么算的**（不是拍脑袋）：
> 从**库内真实开奖日期的星期分布**反推开奖频率 ——
> 大乐透实测只落在**周一(986)/周三(987)/周六(984)**，
> 即每周 3 期 ≈ 156.54 期/年；排列3/5/3D 实测 7 个星期都有 ≈ 每天一期 365.25 期/年。
> 上限 = 已覆盖年数 × 开奖频率。
>
> ★ **大乐透 3000 期在数学上不成立**：2007-05-30 ~ 2026-12-05 共 7129 天
> ≈ 19.52 年 × 156.54 = **3055 期上限**，实际 2957 期 = 96.8%。
> 官方接口 `total` 字段自报 **2957**，翻完 `pageNo=1..30` 拿到 2957 个不重复期号，
> 与本地存量**完全一致** → 库里已是**全量历史**，不是缺口。
> ★ **绝不为了凑 3000 而造数据。**

**数据来源（每行都可追溯 `source` + `source_url`）**

| 源 | 覆盖 | 可靠性 |
|---|---|---|
| cwl（中国福彩官网） | ssq 2097 / 3d 4830 / qlc 2099 | 官方 |
| sporttery（中国体彩官网） | dlt 2957 / pl3 7800 / pl5 7800 / qxc 3423 | 官方 |
| 500com（500彩票网） | ssq 1439 / qlc 921 | 第三方补充 |

**做法**：归档表 `lottery_draws_archive`（33362 期真实底稿）**幂等合并**进运行表
`lottery_draws`（按 `(game, issue)` 去重），再重建展开表 `lottery_draw_numbers`。
脚本：`hub/scripts/lottery_merge_history.py`（`stats` / `merge` / `merge-dry`）。

> ★ 合并时发现并修掉一个**真实脏数据问题**：
> 运行表里有 840 行期号是**6 位**（如 `26137` 而不是 `2026137`），
> 与归档表的 7 位期号行是**同一期开奖**（号码、日期逐条一致），
> 导致同一期被存成两条。已按「归档表有正确 7 位对应行」核对后删除。

### ② 开票复盘

`GET /api/lottery/review?game=ssq` —— 把**上次测算**与**对应期实际开奖**逐项比对：

| 维度 | 内容 |
|---|---|
| 命中数分布 | 各区命中几个 + **组合数学基准**（期望命中数、P(恰好命中)） |
| 每个号码位准确率 | 位置型玩法（3D/排列3/排列5/七星彩）逐位比对，随机基准 1/10 |
| 特征对比 | 和值 / 奇偶 / 大小 / 区间 / 连号 / 重号：预测值 vs 实际值 |
| 偏差归因 | 区分「位置选号逻辑错」「区间/冷热判断错」「随机性正常波动」 |

落库表 `lottery_reviews`（快照当时的预测、命中明细、特征、归因、结论）。

> ★ **诚实性红线（每条复盘强制携带）**：
> 中奖概率完全由组合数学决定（双色球一等奖 1/17,721,088，大乐透 1/21,425,712），
> 各玩法返奖率约 50%，**长期净期望必为负**。
> 复盘里**必须**如实写出「这不改变负期望的数学事实」，
> 命中与未命中在统计上**不可区分**，不许让用户产生「算法能提高中奖率」的错觉。

### ③ 算法建议审批流

```
复盘 → 规则化分析 + AI 结构化建议(JSON) → 落库「待审」
                                              │
                        用户点「同意」 ────────┼──→ 写入算法库 → 预测流程立刻用上
                        用户点「拒绝」 ────────┘
```

| 阶段 | 表 | 说明 |
|---|---|---|
| 建议 | `lottery_algorithm_suggestions` | 落库即 `pending`，**绝不自动生效** |
| 算法库 | `lottery_algorithm_rules` | 版本化（v1.0/v1.1），只有 `enabled=1` 被引擎读 |
| 留痕 | `lottery_rule_decisions` | 同意/拒绝的完整历史 |

**每条建议卡片显示**：标题 / 类型（算法逻辑·玄学推测·参数调优）/ 变更内容
（具体到公式、权重、筛选条件）/ 依据（复盘证据 + 样本量 + 统计显著性）/ 风险提示 /
**同意·拒绝**两个按钮。

★ **AI 走 `ai_service.chat`**，返回**严格 JSON**；
★ 每条建议**强制追加**「不改变负期望」声明（AI 写没写都加，改不掉）；
★ AI 不可用时**降级**到规则化建议，保证审批流永远有东西可审。

**引擎怎么用上**：`engine.apply_algorithm_rules(game)` 读同 `kind` 的最新启用规则，
合并 `weights` / `params` / `filters`，叠加到打分里。
优先级：**调用方显式传参 > 算法库规则 > 内置默认值**。

### 新增 API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/lottery/coverage?target=3000` | 各玩法期数 vs 理论上限 vs 完成度 + 星期分布实证 |
| GET | `/api/lottery/review?game=&issue=` | 复盘最近一次开票 vs 上次测算 |
| GET | `/api/lottery/reviews?game=` | 历史复盘列表 |
| POST | `/api/lottery/suggestions` | 生成算法改进建议（**不自动入库**） |
| GET | `/api/lottery/suggestions?game=&status=` | 建议列表（审批卡片数据源） |
| POST | `/api/lottery/suggestions/{id}/decide` | 审批：`{decision: approved\|rejected, reason?}` |
| GET | `/api/lottery/rules?game=` | 算法库（已生效规则）+ 审核留痕 |
| POST | `/api/lottery/rules/{id}/toggle` | 启用/停用规则 |

### 新增文件

```
hub/migrations/070_lottery_review_rules.sql   4 张新表（幂等）
hub/modules/lottery/review.py                 复盘引擎
hub/modules/lottery/suggest.py                建议生成 + 审批
hub/scripts/lottery_merge_history.py          归档合并 + 期数统计
hub/scripts/lottery_ui_probe.py               CDP UI 探针（对比度 / 零 emoji）
```
