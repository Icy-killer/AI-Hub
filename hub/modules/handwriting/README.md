# 仿手写稿（handwriting）

> 贾虎 AI 工作台 · 创作类模块 · 端口 **8914**
> 迁自「手写模拟器」(`/Users/jiahu/WorkBuddy/手写模拟器`，原端口 8777，原项目**保留未删**）

把印刷体改成手写笔迹：笔画级扰动（旋转/平移/笔压/基线起伏/洇染/涂改），
可从照片提取个人笔迹建字体，并填进打印好的试卷。

**全程本地离线**，不调用任何云端 API。

---

## 一、目录

```
hub/modules/handwriting/
├── config.py             模块路径（全部由 hub.paths 推导）
├── store.py              数据存取（写工作台统一库 hub.db）
├── run.sh                启动脚本（支持 --test / --uicheck / --fonts）
├── engine/               渲染引擎
│   ├── core.py           字体注册表 + 笔画提取 + 扰动 + 上墨
│   ├── layout.py         排版（中文避头尾规则）
│   ├── page.py           整页合成
│   ├── punctuation.py    标点**形状**重绘（句号空心环 → 实心墨点）
│   ├── punct_position.py 标点**位置**规则（分类 + 偏移）
│   ├── punct_metrics.py  标点**实测**（逐字体量墨迹框，算修正量）
│   ├── effects.py        洇染/笔压/沉纸/字形变化
│   ├── synth.py          缺字部件合成
│   ├── guides.py         作业本横线检测
│   ├── handwriting.py    手写照片识别（RapidOCR，本地）
│   ├── docx.py           Word 文档解析
│   └── types.py          数据类型
├── server/app.py         FastAPI 服务
├── web/                  前端（index.html / app.js / style.css）
├── tools/                工具脚本
│   ├── scan_fonts.py         扫描系统字体 + 登记字体库
│   ├── import_handwriting_data.py  老数据导入
│   ├── measure_punct.py      字体标点位置实测
│   ├── verify_punct.py       全字体标点位置自检
│   ├── check_period.py       句号实心度全字体自检
│   ├── render_evidence.py    出证据图（整页手写稿）
│   ├── check_ui.py           界面检查（DevTools 协议，零依赖）
│   ├── ui_verify.py          界面深度自检（Playwright）
│   ├── stage_check.py        工作台舞台内嵌检查
│   └── make_my_font.py / extract_glyphs.py / make_papers.py ...
├── assets/papers/        31 种稿纸/试卷模板
└── tests/                45 个测试
```

字体文件在**工作台共享资产目录**：

```
AI-Hub/assets/fonts/handwriting/    40 款字体（555MB）+ fonts.json 元数据
```

---

## 二、数据（工作台统一数据库 `data/hub.db`）

四张表，前缀 `handwriting_`：

| 表 | 内容 |
|---|---|
| `handwriting_fonts` | 字体库（开源手写体 + 系统字体 + 个人笔迹字体 + 元数据） |
| `handwriting_templates` | 稿纸 / 试卷模板（31 种） |
| `handwriting_tasks` | 填字任务记录（每次渲染一条） |
| `handwriting_sessions` | 使用记录 |

迁移脚本：`hub/migrations/020_handwriting.sql`。
老数据导入：`python tools/import_handwriting_data.py --src /Users/jiahu/WorkBuddy/手写模拟器`

---

## 三、★ 标点位置修正

### 问题

中文标点在字框里有固定位置，但**大多数手写体不遵守**：

| 类别 | 应该在 | 实际情况 |
|---|---|---|
| `。`，、；：` | **左下** | 多数手写体画在 em 框**垂直居中**，看着「漂」在字中间 |
| `“”‘’` | **右上** | 有的画全高、有的画得偏下 |
| `（）《》` | **左上** | 有的垂到基线以下 |

实测数据（`tools/measure_punct.py`）：Iansui 的句号底边比汉字底边**高 68px**；
Xiaolai 高 11px；Yozai 高 5px。只有 LXGW 文楷（教科书楷体）本来就画对。

### 做法

**逐字体实测**，不是拍脑袋定一个固定偏移：

1. `engine/punct_metrics.py` 用 PIL 渲染每个标点，量它的**墨迹外框**，
   跟参照汉字「国」的墨迹外框对比，算出该往上下挪多少像素。
2. 区分**短符号**（引号：落在字高上部 40% 处）与**全高符号**（括号：顶与汉字顶齐）。
3. 垂到基线以下的**画坏了**的符号（有些字体借用外来字形）拉回字框。
4. 修正量按字号线性缩放，并有 45% 字高的上限，不跟字体设计打架。

`engine/page.py` 的 `_punct_position_offset()` 在画每个标点时套用这个量。

### 前端（字体库预览）

浏览器预览用 CSS：`engine/punct_position.py` 的 `wrap_punct()` 把标点包成
`<span class="hw-punct hw-punct-lower_left">`，CSS 按类别给 `transform: translateY()`。

### 验证

```bash
# 全字体标点位置自检（40 款）
python tools/verify_punct.py --json ../../logs/punct-verify.json

# 句号实心度自检（40 款）
python tools/check_period.py --json ../../logs/period-check.json

# 出对照图（修正前 / 修正后）
python tools/render_evidence.py --font Yozai-Regular.ttf --out ../../logs/evidence.png
```

实测结果：**40 / 40 通过**。

---

## 四、★ 句号：空心环 → 实心

项目记忆里的教训「字体句号是空心环」**实测确认**：

- **34 / 40** 款字体的句号原始字形是空心环（洞占墨迹最高 **76%**）。
- `engine/punctuation.py` 的 `fix_punctuation()` 把它们**重绘成实心墨点**，
  笔画的粗细按周围手写字实测（`_stroke_weight`）。
- 重绘后 **40 / 40 全部为实心**（洞占比 0%）。

顺带修了冒号：原来 `dash_mask` 把 `：` 的两个点连成**一根竖条**，
现在按连通域拆开、**两点分别重绘**（`tools/check_period.py` 同款逻辑）。

---

## 五、字体库

### 系统扫描结果

`tools/scan_fonts.py --scan-system` 扫 `/System/Library/Fonts/`、
`/System/Library/Fonts/Supplemental/`、`/Library/Fonts/`、`~/Library/Fonts/`：

**本机没有任何中文手写 / 楷体 / 行楷字体**。系统里只有印刷体
（STHeiti、Hiragino Sans GB、Songti SC、Arial Unicode），
已登记为「印刷」类，**可作缺字回退**。

### 开源手写体（40 款，OFL 优先）

| 风格 | 数量 | 代表 |
|---|---|---|
| 楷体 | 12 | **霞鹜文楷**（GB / GB Lite / Mono / 细 / 中）、江西拙楷、演示悠然小楷、猫啃硬笔楷书 |
| 手写 | 22 | 小赖字体、悠哉字体（Yozai）、秋水书体、芫荽、芝麻行书、龙藏体、清松手写体、晓声通秋茄 |
| 毛笔 | 3 | 漓雨手书、马善政楷书、包参谋慧庭 |
| 卡通 | 3 | 站酷快乐体、站酷小薇、站酷快乐体圆润版、阿朱泡泡体 |

其中 **26 款是 OFL 许可**（可自由使用/修改），其余标注「仅个人使用」。
每款都记了：名称、家族名、风格标签、许可、来源 URL、字形数、汉字数。

> 版权：优先 OFL。标「personal」的字体仅供个人使用，UI 上有提示。

### 登记与扩充

```bash
python tools/scan_fonts.py --register          # 登记开源手写体
python tools/scan_fonts.py --register-system   # 登记系统字体
python tools/scan_fonts.py --list              # 看清单
```

新增字体只要放进 `AI-Hub/assets/fonts/handwriting/`，再跑一次 `--register` 即可。

---

## 六、接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 服务状态 + 数据库统计 |
| GET | `/api/fonts` | 字体库清单（来自 hub.db） |
| GET | `/api/papers` | 纸张背景 |
| GET | `/api/templates` | 模板（hub.db） |
| GET | `/api/history` | 任务流水 + 会话 |
| GET | `/api/punct/check?font=` | **标点位置实测 + 对照图** |
| POST | `/api/render` | 渲染一页 → PNG |
| POST | `/api/render/pdf` | 渲染文档 → PDF |
| POST | `/api/docx` | 解析 Word |
| POST | `/api/font/extract` | 从照片建个人笔迹字体 |
| POST | `/api/handwriting/recognise` | 识别手写照片（本地 OCR） |
| POST | `/api/guides/detect` | 检测作业本横线 |
| POST | `/api/pdf/background` | PDF 栅格化成纸 |

---

## 七、自检

```bash
# 单元 + 集成测试（45 个）
.venv/bin/python -m pytest tests/ -v

# 界面检查（零依赖，DevTools 协议）
python tools/check_ui.py --url http://127.0.0.1:8914

# 界面深度自检（Playwright，含标点与 JS 错误）
python tools/ui_verify.py --url http://127.0.0.1:8914

# 工作台舞台内嵌检查
python tools/stage_check.py --hub http://127.0.0.1:8900
```

**历史教训已落实**：前端 JS 崩了服务端不报错 —— 所以
`ui_verify.py` 主动监听 `pageerror` 与 `console error`，**一条都不许漏**。
当前状态：**0 条 JS 错误**。

---

## 八、启动

```bash
./run.sh            # 默认 8914
./run.sh 9000       # 指定端口
./run.sh --test     # 跑测试
./run.sh --uicheck  # 浏览器界面自检
./run.sh --fonts    # 扫描并登记字体
```

工作台注册表条目（`registry.yaml`）：

```yaml
- id: handwriting
  name: 仿手写稿
  category: creation
  kind: service
  path: /Users/jiahu/AI-Hub/hub/modules/handwriting
  entry: run.sh
  args: ["8914"]
  port: 8914
  health: /api/health
```
