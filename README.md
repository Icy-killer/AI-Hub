# 贾虎 AI 工作台

本地优先的个人 AI 工作台基座。**只做三件事**：统一编排、统一基建、统一界面。

- 架构设计见 [ARCHITECTURE.md](ARCHITECTURE.md)
- 唯一根目录：`~/AI-Hub/`，自包含可整体搬移

---

## 快速开始

```bash
~/AI-Hub/bin/hub --bg        # 后台启动
open http://127.0.0.1:8900   # 打开工作台
```

停止：`~/AI-Hub/bin/hub --stop`
状态：`~/AI-Hub/bin/hub --status`

---

## AI 引擎维护

设置 → AI 引擎，可以完全手动维护：

| 操作 | 说明 |
|---|---|
| **新增引擎** | 填 id、显示名、类型、接口地址、默认模型、密钥环境变量名、优先级 |
| **编辑** | 改任意字段 |
| **删除** | 删掉一个引擎（至少保留一个） |
| **设为默认** | 指定哪个引擎优先用 |
| **选择模型** | 拉取该引擎的模型列表，下拉选一个作为默认大模型 |
| **测试对话** | 实际发一条请求，看能不能正常回答 |

支持的类型：本机 LM Studio / OpenAI 兼容 / Claude / 自定义端点。

**密钥只存环境变量名**，不存明文，也不进备份包。

接口：

```bash
curl -s localhost:8900/api/ai/config                       # 全部配置
curl -s localhost:8900/api/ai/health                       # 逐个探活
curl -s localhost:8900/api/ai/models/lmstudio              # 列模型
curl -s -X POST localhost:8900/api/ai/providers -d '{...}'  # 新增
curl -s -X PATCH localhost:8900/api/ai/providers/lmstudio -d '{...}'  # 改
curl -s -X DELETE localhost:8900/api/ai/providers/xxx      # 删
curl -s -X POST localhost:8900/api/ai/providers/xxx/model -d '{"model":"..."}'  # 选模型
```

---

## 卡片设计（海报式）

每张卡片是一张**完整的海报**，不是「图标 + 文字条」的拼贴：

```
┌─────────────────────────────┐
│  ▓ 光斑 + 网格 + 启动图氛围   │  ← app-poster（底图层）
│         ┌────┐             │
│         │ 图标 │             │  ← app-hero（玻璃底座 + 透明图标）
│         └────┘             │
├─────────────────────────────┤
│ 虎量化 AI-Trader      v3.6.7 │  ← app-info（统一信息栏）
│ AI 选股、行情分析、策略回测    │
│ ◷ 2026-11-24  ⚯ 8000  [启动] │
└─────────────────────────────┘
```

### 专属配色

每个应用在注册表里配一套色，卡片用它做渐变底 + 光斑 + 强调色：

```yaml
theme:
  bg1: "#0B2A1E"      # 渐变起点（深）
  bg2: "#071A16"      # 渐变终点（更深）
  accent: "#2FE38A"  # 强调色：版本徽章、按钮、光晕
  ink: "#F2FFF8"     # 文字色（浅色底用深色文字）
```

**对比度保障**：文字永远用 `--ink` + 文字阴影，底图再花也不影响可读性。

### 透明图标

ComfyUI 出的图标自带深色底板，直接贴海报上很突兀。用 rembg 抠成透明 PNG：

```bash
~/AI-Hub/.venv/bin/python ~/AI-Hub/tools/make_icons.py
```

产出在 `assets/icons/cut/`，工作台优先用这份。图标自带的圆角底板用 CSS 统一画（`.app-hero::before`），保证 16 个图标视觉语言一致。

---

## 折叠分区

「今天」页不再把应用重复列三遍，改成**可折叠分区**：

| 分区 | 默认 | 内容 |
|---|---|---|
| 🟢 正在运行 | 展开 | 在线的服务 |
| ⚠️ 需要处理 | 展开 | 启动失败或降级 |
| ⚪ 未运行 | 展开 | 停着的，点启动即可 |
| 📦 全部应用 | **折叠** | 注册表里的每一个（默认收起，避免重复） |

点标题栏折叠/展开，右上角有该组的批量操作。

---

## 深层星尘（背景粒子）

左上角是一片**星尘**——刻意压到「几乎注意不到」的程度：

| 维度 | 设计 |
|---|---|
| **速度** | 3 秒位移约 14px，约等于静止。只是在呼吸，不是在动 |
| **密度** | 34 颗星，稀疏 |
| **亮度** | 基础透明度 0.16，鼠标静止 2.6 秒后进一步衰减 |
| **交互** | 鼠标有动作时微微显现（energy 0→1），停下就隐去 |
| **惊喜** | 随机一颗「信号星」亮起，向外扩一圈极淡的涟漪 |

**设计原则：它是背景，不是主角。** 用户不该「注意到」它，只该感觉到界面「有生命」。

- 纯 Canvas，无依赖，`hub/web/particles.js`
- 跟随主题色（切主题会重建）
- 页面隐藏时自动停（省电）
- 控制台可调：`__aihubParticles.stop()` / `.start()` / `.build()`

---

## 界面说明

### 三栏布局

- **左栏** — 导航（今天 / 工作 / 生活 / 投资 / 创作 / 影音 / 系统 / 设置），带运行数徽章
- **中间** — 内容区。卡片有图标横幅、状态灯、端口、一键启停
- **右侧** — 详情浮层。点任意卡片滑出：运行状态、HTTP、PID、日志、操作按钮
- **顶部** — 刷新 / 一键全启

### 服务舞台（全屏内嵌）

点服务卡片上的 **⛶** 按钮：

- 服务没起会先自动启动
- 在工作台内**全屏显示**该服务（iframe 嵌入）
- 顶栏可：**返回工作台** / 重新加载 / 最小化 / 独立窗口打开
- 按 `Esc` 也能退回

---

## 命令行

```bash
~/AI-Hub/bin/hubctl status           # 所有应用状态
~/AI-Hub/bin/hubctl list             # 注册表清单
~/AI-Hub/bin/hubctl start <id>       # 启动
~/AI-Hub/bin/hubctl stop <id>        # 停止
~/AI-Hub/bin/hubctl start-all        # 一键全启
~/AI-Hub/bin/hubctl log <id> 100     # 看日志
~/AI-Hub/bin/hubctl ai "你好"         # 问本机模型
~/AI-Hub/bin/hubctl backup "说明"    # 备份
~/AI-Hub/bin/hubctl backups          # 列备份
~/AI-Hub/bin/hubctl restore <file>   # 还原
```

---

## 加一个新应用（不写代码）

编辑 `registry.yaml`，加一条，重载即可：

```yaml
  - id: myapp
    name: 我的应用
    category: work          # today|work|life|invest|creation|media|system
    icon: 🎯
    purpose: 一句话用途
    desc: 详细说明
    kind: service           # service | page | native | module
    path: /绝对/路径
    entry: run.sh           # 启动入口（相对 path）
    args: [serve]
    port: 8901
    health: /health         # 健康探测路径
    url: http://127.0.0.1:8901
    managed: true
```

然后在页面「设置 → 注册表」点**重新加载**。

### 字段速查

| 字段 | 必填 | 说明 |
|---|---|---|
| `id` | ✅ | 唯一键，小写字母/数字/`_`/`-` |
| `name` `category` `kind` | ✅ | 显示名 / 分组 / 形态 |
| `path` | service·native | 源码目录（不存在会报错） |
| `entry` | service | 启动脚本，相对 path |
| `port` + `health` | service | 健康探测 |
| `url` | page | 打开地址 |
| `managed` | | `false` = 只看状态，不代管进程 |
| `managed_only` | | `true` = 无本地入口，纯外部服务（如 LM Studio） |
| `python` + `python_bin` | | 用指定解释器跑 `.py` |
| `env` | | 额外环境变量 |

**校验**：启动时全量校验，错误信息精确到「哪一条哪个字段」。端口冲突会警告。

---

## AI 接入

所有模块走同一层，不直接碰模型：

```python
from hub import ai
r = await ai.chat([{"role": "user", "content": "你好"}])
print(r.text)
```

Provider 优先级：`local`（LM Studio）→ 降级到下一个，并在事件流水里记录降级。

页面「设置 → AI 接入」可改配置、探活、切默认模型。
**密钥只存环境变量名**，不进备份包。

---

## 数据

统一 SQLite：`data/hub.db`（WAL 模式）

| 表 | 用途 |
|---|---|
| `hub_settings` | 工作台配置 |
| `hub_events` | 事件流水 |
| `hub_backups` | 备份索引 |
| `hub_schema_migrations` | 迁移记录 |

**老库不动**：AI-Trader 继续用自己的 `ai_trader.db`，工作台只读聚合。
新模块的表加自己的前缀（`plant_*` 等），迁移脚本放 `hub/migrations/NNN_xxx.sql`。

---

## 前端自检

改动前端后跑一遍，防止「设置打不开」这类问题再次溜过去：

```bash
~/AI-Hub/.venv/bin/python ~/AI-Hub/tools/ui_test.py
```

用真实 Chrome 跑 9 组、24 项检查：加载、设置页、6 个设置标签、AI 引擎增删改、
模型列表、详情浮层、分类导航、服务舞台、深色模式、JS 错误捕获。
截图落在 `logs/ui-shots/`。加 `--headed` 可以看着它跑。

---

## 图标生成

图标和启动图都用本机 ComfyUI 生成（Z-Image Turbo，1024×1024 / 1600×900）：

```bash
# 应用图标（方图）
~/AI-Hub/.venv/bin/python ~/AI-Hub/tools/gen_icons.py

# 启动图（横幅，带中文标题）
~/AI-Hub/.venv/bin/python ~/AI-Hub/tools/gen_banners.py

# 高清模式（FLUX.1-dev，慢但更好）
~/AI-Hub/.venv/bin/python ~/AI-Hub/tools/gen_icons.py --hd
```

产出在 `assets/icons/` 和 `assets/banners/`，工作台自动读取。
改完点设置页的「重新加载」或刷新浏览器即可。

---

## 资料位置

设置页可查可改，每个路径都能一键在访达中显示：

| 项 | 默认位置 |
|---|---|
| 数据目录 | `~/AI-Hub/data` |
| 日志目录 | `~/AI-Hub/logs` |
| 备份目录 | `~/AI-Hub/backups` |
| 模块目录 | `~/AI-Hub/modules` |
| 模块产出 | `~/AI-Hub/data/modules` |
| 导出目录 | `~/AI-Hub/exports` |

---

## 备份 / 还原

页面「设置 → 备份与还原」，或 `hubctl backup` / `hubctl restore`。

包内容：`manifest.json`（含每文件 sha256）+ `registry.yaml` + `db/hub.db` + `config/` + `modules/`

保障：
- 还原前自动留 `pre-restore` 快照，失败可回滚
- 每个文件校验 sha256，**不符即中止，不做部分覆盖**
- 明文密钥不入包

---

## 加一个内置模块

1. 代码放 `modules/<name>/`
2. `registry.yaml` 加一条，`kind: module`
3. 数据表加 `<name>_` 前缀，写一条迁移
4. 接入验收通过后，删除老代码目录

---

## 排障

```bash
tail -50 ~/AI-Hub/logs/<app_id>.log     # 某个服务的日志
tail -50 ~/AI-Hub/logs/hub.log          # 工作台自身日志
~/AI-Hub/bin/hubctl status              # 端口占用情况
```

| 现象 | 原因 |
|---|---|
| 状态灯灰的但服务在跑 | `port` 写错，或 `managed_only` 没设 |
| 启动后「端口未监听」 | 看该服务日志，通常是解释器/依赖问题 |
| 状态「降级运行」 | 端口在听但 HTTP 探测失败 → `health` 路径不对 |
| 停止不掉 | 进程不是工作台启动的（`managed: false`），不强杀是刻意的 |

---

## 端口占用表

| 端口 | 服务 |
|---|---|
| 8900 | **工作台自身** |
| 8000 | 虎量化 AI-Trader |
| 8777 | 手写字迹模仿 |
| 8779 | AI 生成控制台 |
| 8790 | 会议录音纪要 |
| 8793 | 玄枢运势 |
| 8820 | 新闻日报 |
| 8188 | ComfyUI |
| 1235 | LM Studio |
