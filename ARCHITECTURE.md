# 贾虎 AI 工作台 · 架构设计（基座）

> 2026-11-25 定案。这是**地基**，之后每个功能都以「模块」形式往里装。

---

## 一、定位与原则

**贾虎 AI 工作台**是一个本地优先（local-first）的个人 AI 工作台基座。它本身不实现业务，
只提供三件事：

1. **统一编排**：声明式注册所有本地 AI 应用，一键启停、状态可见、健康可查
2. **统一基建**：数据层、AI 接入、备份还原、日志、配置——所有模块共享
3. **统一界面**：深度微信风格的三栏壳，模块以卡片形式接入，视觉与交互一致

### 六条硬原则

| # | 原则 | 落地方式 |
|---|---|---|
| 1 | **声明式注册，不硬编码** | 新增应用只改 `registry.yaml`，不改任何代码 |
| 2 | **老代码不破坏** | 接入完成前，老目录原样保留；接入完成后才允许删除 |
| 3 | **零构建步骤** | 前端原生 JS + 现代 CSS，改完刷新即生效，不引入 npm/node_modules |
| 4 | **数据不迁移** | 老库（ai_trader.db 等）保持独立，工作台只读聚合，不侵入 |
| 5 | **失败可诊断** | 每个服务有独立日志、健康探针、启动超时提示，不静默失败 |
| 6 | **基建不耦合** | 基座不认识任何具体业务；模块通过注册表接入，互相之间也应解耦 |

---

## 二、目录结构

```
~/AI-Hub/                       ← 唯一根目录（自包含，可整体搬移）
├── registry.yaml               ← 应用注册表（声明式，新增应用只改这里）
├── ARCHITECTURE.md             ← 本文件
├── hub/                        ← 编排器（FastAPI 服务）
│   ├── server.py               ← HTTP 入口 + API 路由
│   ├── registry.py             ← 注册表加载/校验
│   ├── supervisor.py           ← 进程管理器（启停/健康/日志）
│   ├── db.py                   ← 统一 SQLite 数据层
│   ├── ai.py                   ← AI 接入中间层（多 provider）
│   ├── backup.py               ← 打包备份 / 还原
│   ├── settings.py             ← 配置读写
│   └── web/                    ← 微信风格前端
│       ├── index.html
│       ├── app.js
│       └── style.css
├── modules/                    ← 业务模块（自建功能装这里）
│   └── plant/                  ← 植物养护（八模块）
├── apps/                       ← 外部应用接入点（软链，不搬动原代码）
├── data/                       ← 统一数据层
│   ├── hub.db                  ← 主库
│   └── hub.db-wal / -shm
├── logs/                       ← 各服务运行日志
├── backups/                    ← 备份包
└── bin/                        ← 命令行入口
    ├── hub                     ← 启动工作台
    ├── hubctl                  ← 启停/状态/备份（CLI）
```

### 目录约定

- `apps/` 只放**软链**，指向老目录。接入完成后，代码迁入 `modules/<name>/`，软链删除
- `data/` 只放工作台自身与新模块的数据。老库不动
- `logs/<app_id>.log` 每个服务一份，追加写入，滚动上限 5MB
- 所有路径由 `Path(__file__).resolve().parent` 推导，**不写死绝对路径**，整体可搬移

---

## 三、注册表契约（registry.yaml）

注册表是**唯一的应用真相源**。schema 由 `registry.py` 校验，字段缺失或非法直接报错并指出条目。

```yaml
version: 1

apps:
  - id: trader                    # 唯一标识，[a-z0-9_-]
    name: 虎量化 AI-Trader         # 显示名
    category: invest              # 分组，见下方分类表
    icon: 📈
    purpose: AI 选股、行情分析     # 一句话用途
    desc: 全自动 AI 炒股系统        # 详细描述
    kind: service                 # service | page | native | module
    path: /Users/jiahu/WorkBuddy/股票/AI-Trader   # 源码位置
    entry: backend/run.sh         # 启动入口（相对 path）
    args: ["serve"]
    port: 8000                    # 健康探测端口
    health: /docs                 # 健康探测路径
    url: http://127.0.0.1:8000    # 打开地址
    builtin: false                # true=基座自带，不进注册表
    managed: true                 # true=由工作台管理进程
    stop_hint: 在它自己的终端按 Ctrl+C
```

### 字段语义

| 字段 | 必填 | 说明 |
|---|---|---|
| `id` | ✅ | 唯一键，日志/数据库/备份都用它 |
| `name` | ✅ | UI 显示名 |
| `category` | ✅ | 分组，决定左侧导航位置 |
| `kind` | ✅ | `service`=本地服务 / `page`=纯前端页 / `native`=桌面 app / `module`=内置模块 |
| `path` | service/native 必填 | 源码目录绝对路径 |
| `entry` | service 必填 | 启动脚本，相对 `path` |
| `args` | | 启动参数列表 |
| `port` + `health` | service 必填 | 端口 + 健康探测路径；探测失败即视为未运行 |
| `url` | | 点击打开的地址；`page` 类必填 |
| `managed` | | 是否由工作台拉起进程。`false` 表示只展示状态（如 ComfyUI 自带 launchd） |
| `python` | | 启动时用 `python <entry>` 而非直接执行 |

### 分类表（category）

| 值 | 图标 | 含义 |
|---|---|---|
| `today` | ☀️ | 今日概览（基座自带） |
| `work` | 💼 | 工作 |
| `life` | 🌿 | 生活 |
| `invest` | 📈 | 投资 |
| `creation` | 🎨 | 创作 |
| `media` | 🎬 | 音视频 |
| `system` | ⚙️ | 系统与引擎 |

分类在 `hub/registry.py` 里定义（`CATEGORIES` 常量），前端按此顺序渲染左导航。

---

## 四、进程管理（supervisor.py）

### 状态机

```
unknown ──探测──▶ running / stopped
                      │            │
                      └─启动失败──▶ failed（记录 stderr 摘要）
```

**探测优先于进程表**：用 `socket` 连 `port` 判断是否在监听。这比 `ps` 可靠——
服务可能由别的终端、launchd 或 IDE 启动，工作台照样能正确显示「在跑」。

### 关键行为

- **启动**：`subprocess.Popen` 脱离父进程（`start_new_session=True`），日志重定向到 `logs/<id>.log`
- **停止**：只停**自己启动的**进程（记录 pid）；外部进程给提示，不强杀
- **启动超时**：默认 30s，轮询健康探测；超时则标记 failed 并给出日志尾部 20 行
- **幂等**：已在运行则启动操作直接返回成功，不重复拉起

### 健康探测

`GET http://127.0.0.1:<port><health>`，超时 2s，期望 200。
非 200 但有响应（如 404）也算「进程在」——但会在 UI 上标注 ⚠️ 降级。

---

## 五、数据层（db.py）

统一 SQLite，**WAL 模式**，一个文件 `data/hub.db`。

### 设计原则

- **新模块的数据进 hub.db**，按模块前缀分表（`plant_*`、`ai_*`、`hub_*`）
- **老库不迁移**：AI-Trader 继续用 `~/Library/Application Support/老虎炒股/ai_trader.db`，
  工作台通过只读查询做聚合展示
- **迁移机制**：`hub/migrations/NNN_name.sql` 顺序执行，记录在 `hub_schema_migrations` 表，
  已执行的不会重复跑

### 内置表

| 表 | 用途 |
|---|---|
| `hub_schema_migrations` | 迁移记录 |
| `hub_settings` | 键值配置（工作台自身设置） |
| `hub_events` | 事件流水（启动/停止/错误/备份），供时间线展示 |
| `hub_backups` | 备份包索引 |

---

## 六、AI 接入（ai.py）

### 目标

**所有模块调同一个接口，不直接碰模型。**

```python
from hub import ai
r = await ai.chat([{"role": "user", "content": "你好"}])
print(r.text)
```

### Provider 抽象

```
Provider (基类)
├── LocalLMStudio   # http://127.0.0.1:1235/v1  ← 本机优先，离线可用
├── OpenAICompat    # 任意 OpenAI 兼容端点（云端 / vLLM / Ollama）
├── Anthropic       # Claude
└── Custom           # 自定义 HTTP
```

### 路由策略

1. **默认 `local`**：本机 LM Studio，离线、免费、不上传数据
2. **自动降级**：本地不可用 → 按配置顺序试下一个
3. **绝不静默失败**：降级记录到 `hub_events`，UI 可见「这次是云端算的」

### 配置

存 `hub_settings`，结构：

```json
{
  "ai": {
    "route": "local",
    "providers": [
      {"id": "lmstudio", "type": "local", "base_url": "http://127.0.0.1:1235/v1",
       "model": "qwen3.5-9b-the-defiant-fable", "priority": 0},
      {"id": "minimax", "type": "openai", "base_url": "...", "model": "...",
       "api_key_env": "MINIMAX_API_KEY", "priority": 1}
    ]
  }
}
```

`api_key` 只存**环境变量名**，不存明文密钥。

---

## 七、备份与还原（backup.py）

### 打包内容

```
aihub-backup-20261125-153000.zip
├── manifest.json          # 版本、时间、包含项、文件清单+校验和
├── registry.yaml          # 注册表快照
├── db/hub.db              # 数据库
├── config/                # 工作台配置（不含明文密钥）
└── modules/               ← 可选：模块源码（按开关）
```

### 还原流程

1. 解压到临时目录
2. 校验 `manifest.json` 每项 sha256
3. 备份当前状态为 `pre-restore-<ts>`（失败可回滚）
4. 覆盖数据/配置
5. 重启工作台

### 安全

- 密钥不入包（只存环境变量名）
- 还原前自动留 `pre-restore` 快照
- 校验失败即中止，不做部分覆盖

---

## 八、前端（深度微信风格）

### 布局

```
┌──────────┬──────────────────────────────┬─────────────┐
│          │  顶部栏（标题 + 搜索 + 设置）  │             │
│  左侧    ├──────────────────────────────┤  右侧详情   │
│  导航    │                              │  浮层       │
│  (会话栏)│  内容区                       │  (可折叠)   │
│          │  · 今日概览卡片               │             │
│  · 今天  │  · 模块卡片网格               │  点击卡片   │
│  · 工作  │  · 状态灯 / 一键启停          │  展开详情   │
│  · 生活  │                              │             │
│  · 投资  │                              │             │
│  · 创作  │                              │             │
│  · 系统  │                              │             │
│          │                              │             │
│  ⚙设置   │                              │             │
└──────────┴──────────────────────────────┴─────────────┘
```

### 视觉规范

| 元素 | 值 |
|---|---|
| 主色 | `#07C160`（微信绿） |
| 次色 | `#576B95`（微信链接蓝） |
| 页面底 | `#EDEDED`（浅）/ `#191919`（深） |
| 卡片 | `#FFFFFF` / `#2C2C2C`，圆角 8px |
| 侧栏 | 毛玻璃 `backdrop-filter: blur(20px)`，宽 260px |
| 字号 | 13/14/15/17px 四级 |
| 阴影 | `0 1px 2px rgba(0,0,0,.04)`，hover 提亮 |
| 状态灯 | 运行=绿 / 停止=灰 / 失败=红 / 降级=黄 |

### 交互

- **三栏**：左导航常驻 + 中间内容 + 右侧详情浮层（点卡片展开，Esc 关闭）
- **卡片网格**：模块卡片 2–3 列自适应，hover 抬升
- **状态即时反馈**：启动按钮 → 进度圈 → 状态灯变绿 → 自动刷新数据
- **暗色模式**：`prefers-color-scheme` 自动跟随，也可手动锁定
- **响应式**：<1100px 收右栏为抽屉；<760px 收左栏为图标条

---

## 九、模块接入流程（未来每个功能）

1. 在 `modules/<name>/` 写代码，或先在老目录开发
2. 在 `registry.yaml` 加一条（`kind: module`）
3. 数据库表加前缀 `plant_*` / `xxx_*`，写一条迁移
4. 前端加一个卡片渲染分支（若需要专属视图）
5. 接入验收通过 → 删除老代码与老执行库

---

## 十、当前批次（第一期）交付清单

- [ ] `~/AI-Hub/` 骨架 + registry.yaml（含首批 16 个应用登记）
- [ ] hub 编排器（启停/状态/健康/日志）
- [ ] 统一 SQLite 数据层 + 迁移机制
- [ ] AI 接入中间层（LocalLMStudio 打通）
- [ ] 备份/还原
- [ ] 微信风格三栏前端基座
- [ ] 首批真实服务接通：AI-Trader / ComfyUI / LM Studio
- [ ] 端到端验收
