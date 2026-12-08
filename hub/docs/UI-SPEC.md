# AI-Hub UI 规范（2026-12-02 定版）

> 这份规范是从「文档美化模块」的实际验收里提炼出来的。
> 用户明确说过：「我看你刚刚优化的文档美化就好了很多」——
> 那不是文档美化有什么魔法，而是它**同时满足了下面全部条件**。

---

## 一、基准风格：iPhone 6S

| 维度 | 要求 | 反例 |
|---|---|---|
| 拟物 | **无** | 内阴影高光、材质渐变、立体边框 |
| 光晕 | **无** | `box-shadow: 0 0 40px`、径向光斑 |
| 渐变 | **无**（除纯装饰性图表） | `linear-gradient(135deg, ...)` 做按钮底 |
| 重投影 | **无** | `0 10px 40px rgba(0,0,0,.2)` |
| 面 | **纯色 + 1px 描边** | 半透明毛玻璃铺满全屏 |
| 阴影 | 只有一层极淡 | 多层叠加 |
| 圆角 | 统一（14px 大 / 9px 小） | 每个组件不一样 |

**基线数值**（直接抄）：
```css
--flat-bg:      #F2F3F5;   /* 页面底 */
--flat-surface: #FFFFFF;   /* 卡片面 */
--flat-line:    rgba(0,0,0,.08);
--flat-line-2:  rgba(0,0,0,.13);
--flat-shadow-1: 0 1px 2px rgba(0,0,0,.045);
--flat-radius:    14px;
--flat-radius-sm:  9px;
```

---

## 二、三层令牌（**不要写死颜色**）

```
L1  hub/web/v5-tokens.css   --ui-*      语义令牌（跨主题不变）
L2  hub/web/v5-themes.css   --t-*       主题色（跟随主题变）
L3  hub/web/v5-flat.css     --flat-*    扁平材质（最后加载，覆盖层）
```

### ★ 文字色必须用「文字版」令牌

这是本规范里**最容易踩、后果最严重**的一条。

| 用途 | ❌ 不能用 | ✅ 必须用 |
|---|---|---|
| 正文 | `--accent`（品牌色） | `--ui-text` / `--ui-text-2` |
| 强调文字 | `--t-accent` | `--ui-accent-text` |
| 成功/警告/错误 | `--ui-ok` / `--ui-warn` | `--ui-ok-text` / `--ui-warn-text` |
| 信息/紫 | `--ui-info` / `--ui-purple` | `--ui-info-text` / `--ui-purple-text` |
| 图表配色 | 浅色版本 | 另配 `*_TEXT` 深色版本 |

**原因**：品牌色/状态色是给**底色、描边、图表**用的，亮度高；
当文字色用在白底上常常只有 **1.5~2.9:1**，直接看不清。

**实测过的真实案例**：

| 案例 | 原值 | 对比度 | 修法 |
|---|---|---|---|
| finance `.kpi-cta` | `--accent` `#C9A961` | 1.48 | `--accent-text` `#8A6420` |
| finance 资产标签 | 后端 `color:"#6FB6E8"` | 2.02 | 后端加 `text_color` 字段 |
| finance 状态标签 | `--ui-info` `#17629A`（浅主题） | 2.02 | `--ui-info-text` |
| trading `.radar-s` | `TECH_COLORS` 橙 `#E8890C` | 2.62 | `TECH_COLORS_TEXT` 深橙 |
| meeting `.btn.ghost` | `--t-accent` 青绿 `#24A8A1` | 2.92 | `--ui-accent-text` |
| fortune `.fate-dm` | `#FFF6E6` 象牙白 | **1.07** | `--ui-text` |
| 玄学 `.fate-grade` | `#F3D28C` 浅金 | 1.46 | `#8A6420` |

★ **规律**：凡是「浅色文字 + 浅色底」都是深底专用色遗留，亮色主题下必瞎。

---

## 三、交互原则

### 3.1 入口必须可见
用户反馈过：「**我甚至找不到哪儿里录入收入情况**」。

> **每个功能至少要有 2 个入口**：
> 1. 导航里的专门视图
> 2. 常用页面上的直接按钮（卡片可点、按钮带文字说明）

且入口按钮要写明「点了会发生什么」（`＋ 记一笔收入` 而不是只有 `＋`）。

### 3.2 不许「只有外壳没有内容」
**后端有路由 ≠ 功能存在**。

必须做这个差集检查：
```python
routes = {}   # 后端 @app.get/post/delete
for m in re.finditer(r'@app\.(get|post|delete|put|patch)\(\s*"([^"]+)"', srv):
    routes.setdefault(m.group(2), set()).add(m.group(1).upper())
used = set(re.findall(r"api\(\s*[`'\"]([^`'\"]+)", js))
# 后端有、前端没用 = 用户点不到的功能
```

**已用这个方法抓到的真实缺失**：finance 的 `/api/income`（后端+数据库都有 6 条数据，前端从没调用）。

### 3.3 空状态要引导，不能只有空白
```
「还没有成长记录」              ← ❌ 用户不知道下一步
「还没有成长记录，点右上角写下第一篇」  ← ✅
```

### 3.4 默认值要有用
> finance 记账视图默认落在**有数据的最近月份**，不是当前月。
> 否则用户点进来看到空表，会以为功能坏了。

---

## 四、流程示意感

用户明确要「把流程示意感做的再强一些」。

**达标形态**（文档美化模块的做法）：
- 页首常驻 **6 步流程条**，已完成段落染主色
- 步骤之间有**连接线**（`::before`，2px 高）
- 当前步骤**脉冲动画**（`animation: db-pulse 1.5s infinite`）
- 配套**进度条 + 实时消息 + 阶段日志**

```css
.db-flowstep::before {
  top: 15px; right: 50%; left: -50%; height: 2px;
}
.db-flowstep.done::before,
.db-flowstep.active::before { background: var(--accent); }
.db-flowstep.active .db-ficon { animation: db-pulse 1.5s infinite; }
```

---

## 五、验收清单（**每改一个模块都要跑**）

```bash
cd ~/AI-Hub
.venv/bin/python hub/scripts/ui_audit.py              # 全量体检
.venv/bin/python hub/scripts/ui_audit.py travel       # 单模块
.venv/bin/python hub/scripts/ui_audit.py --dark       # 含暗色主题
.venv/bin/python hub/scripts/service_lifecycle_check.py   # 回归（应 72/72）
```

### 体检脚本查什么
1. **像素采样**判亮暗（暗像素 > 30% 报警）
2. **对比度** < 3.0 报警（渐变底色参与合成）
3. **4xx** / **JS 错误**
4. **孤儿路由**（后端有、前端没入口）
5. 每个 tab 都测一遍

### ★ 审计脚本踩过的坑（别再踩）
| 坑 | 现象 | 正解 |
|---|---|---|
| 底色在 fixed 的 `.v5-backdrop` 上 | 满屏 1.27:1 假警报 | 往上找不到就去查 `.v5-backdrop` |
| 渐变底色 | 朱红渐变+象牙白字报 1.09 | 解析 `backgroundImage` 首个色标参与合成 |
| 隐藏元素 | `.v5-grid` 已 `display:none` 仍算渐变 | 排除不可见元素 |
| `var(--x, 兜底)` | 兜底值没生效 | 实测 computed 值，别推理 |
| Pillow 12+ | `getdata()` 废弃警告 | `get_flattened_data()` |

### 手动验收（脚本查不到的）
- [ ] **逐个点击**每个 `[data-act]`（每次刷新页面，避免前一个弹窗遮挡后面的）
- [ ] 用 `document.elementFromPoint()` 判断按钮**是否被遮挡**
- [ ] **走完表单提交** → 查数据库确认真的落库
- [ ] **清理测试数据**
- [ ] 7 个视口（1512 / 1920 / 1280 / 1024 / 820 / 390 / 360）不塌
- [ ] 暗色主题也测（**暗色 accent 是浅色，白字会瞎**）

---

## 五·补、正当例外（不是所有「深色」都是 bug）

| 模块 | 例外 | 理由 |
|---|---|---|
| **news 报纸** | 宣纸底（`rgb(251,248,241)` 米白）+ 朱砂红 + 深墨字 | 报纸是**印刷品**，宣纸质感是它的传统排版特色，不是暗色主题残留。正文对比度 ~14:1，可读性极好 |

★ 判据：**采样看是「有意的设计色」还是「主题没跟上」**。
- 报纸 = 米白底 + 深墨字 → 有意设计 ✅
- 玄学 `.fate-dm` = 白底 + 象牙白字 → 主题没跟上 ❌

---

## 六、共享层改动的流程

```bash
cd ~/AI-Hub
.venv/bin/python hub/scripts/sync_shared_css.py    # 同步副本 + bump 版本号
```

★ **必须 bump 版本号**，否则浏览器用缓存 → 「改了没生效」。

★ **不要写出 `?v=?v=N`** —— 双重 query 会被浏览器整体忽略，缓存永不失效。
（这个 bug 真实发生过，12 个文件中招。）

---

## 七、诚实性红线（各模块通用）

| 模块 | 要求 |
|---|---|
| 出行 | 地点必须来自真实检索清单；不编造店名/地址/电话/评分；没有的写「原文未提及」 |
| 健康 | 医疗内容精准 + 有指南出处 + 注明「不构成处方」；档案的过敏/忌口绝不能违反 |
| 彩票 | 中奖概率由组合数学决定，返奖率约 50%，**净期望必为负** —— 必须如实显示 |
| 玄学 | 结论性表达但不承诺结果 |
| 文档美化 | 原文没有的信息写「原文未提及」 |

★ 通用原则：**宁可说「不知道」，也不要编。**


---

## 七、图表扁平化规范（2026-12-03 新增）

用户要求：
> 「把整个工作台的图表都换成扁平风格的，现在拟物风格的不要了，
> 图表做满整个框线（注意文字颜色和图表颜色，文字要清晰可见）；
> 另外不需要光晕了，不好看」

### 7.1 四条硬性要求
| # | 要求 | 判定 |
|---|---|---|
| 1 | **扁平**：无渐变填充、无阴影、无光晕、无立体边框 | 同一 series 的像素必须是单一色 |
| 2 | **做满框线**：绘图区用满容器 | ECharts：grid 贴边 + `containLabel:true`；SVG：`width:100%` 不封顶 |
| 3 | **文字清晰**：轴/图例/标签文字用**文字版令牌** | 对比度 ≥ 3.0 |
| 4 | **去光晕** | 所有 `shadowBlur` 必须是 **0**（不是 undefined） |

### 7.2 ★ 光晕必须「置 0」不能「delete」
```js
// ❌ 错：delete 掉 ECharts 会用回自己的默认值 10
delete tp.shadowBlur;
// ✅ 对：显式置 0
tp.shadowBlur = 0;
tp.shadowColor = 'transparent';
```
★ 涉及的默认值：tooltip `shadowBlur:10/rgba(0,0,0,.2)`、
axisPointer.handle `shadowBlur:3/#aaa`。

### 7.3 文字版令牌
| 用途 | 令牌 |
|---|---|
| 轴标签 | `--ui-text-2` |
| 图例/标题 | `--ui-text` |
| 图表专用色阶 | `--chart-text-1..5`（明暗双版） |

★ **系列色只能做填充/描边**，当文字色在浅底上只有 2~3:1。
★ 例外：`label.position` 是 `inside*` 时（在色块内部）保留原色。

### 7.4 验收命令
```bash
cd ~/AI-Hub
.venv/bin/python hub/scripts/chart_audit.py              # 渐变/光晕/填满/text-shadow
.venv/bin/python hub/scripts/chart_flat_probe.py health # 像素采样：单一色 + 文字对比度
.venv/bin/python hub/scripts/chart_fill_probe.py        # 墨迹 bbox 离四边距离
.venv/bin/python hub/scripts/ui_deep_audit.py --dark    # 整体 UI
```

★ `chart_audit.py` 的三个判据坑（都踩过）：
1. 用 `.chart-card` 当分母算填满率 → 卡片有标题，必然不满 → 只测 `.chart`
2. 用面积算填满率 → SVG 等比缩放上下留白是**正确行为** → 只测横向
3. 正方形 viewBox 的仪表盘在窄容器里不满宽 → `vbRatio` 0.9~1.1 跳过
