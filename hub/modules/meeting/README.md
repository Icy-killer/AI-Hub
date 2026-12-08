# 会议录音 · 工作台模块

从 `~/WorkBuddy/2026-10-26-08-36-38/meeting-recorder` 迁入贾虎 AI 工作台。

## 定位

浏览器录音 → ffmpeg 切片 → 本地语音转写（Whisper）→ LLM 提炼动态内容块
→ 单文件可编辑 HTML 纪要 → 自动推 ima 知识库。含声纹识别与地名词典。

## 目录

| 路径 | 说明 |
|---|---|
| `hub/modules/meeting/` | 模块代码（本目录） |
| `hub/migrations/030_meeting.sql` | 数据库迁移脚本（5 张 `meeting_*` 表） |
| `assets/models/meeting/` | 本地语音模型 + 声纹模型（4.8G，已打包） |
| `data/hub.db` | 统一数据库（`meeting_*` 表） |
| `data/meeting/纪要/` | 纪要产物（HTML / MD / TXT / audio） |
| `data/meeting/_work/` | 转写缓存、切片中间件 |
| `data/.env` | **密钥唯一存放处**（工作台统一维护；模块不自建密钥文件） |
| `logs/meeting.log` | 服务日志 |

## 启动

```bash
./run.sh            # 前台
./run.sh --bg       # 后台
./run.sh --lan      # 局域网 + HTTPS（手机/iPad 录音）
```

或由工作台 supervisor 拉起：

```bash
/Users/jiahu/AI-Hub/.venv/bin/python server.py --port 8911
```

## 四条铁律的落实

1. **代码进 `hub/modules/meeting/`** —— 所有路径从 `mpaths.py` 推导
   （`HUB_ROOT = Path(__file__).resolve().parents[3]`），不写死绝对路径。
2. **数据进 `data/hub.db`** —— `meeting_sessions` / `meeting_transcripts` /
   `meeting_highlights` / `meeting_speakers` / `meeting_terms`。
   模块的 `_meta/*.data.json` 仍是渲染真源，每次落盘同步镜像进库。
3. **模型走工作台** —— `hub_ai.py` 调 `POST 127.0.0.1:8900/api/ai/chat`，
   工作台代发并注入密钥。**模块内没有明文密钥，也没有自己的密钥文件**（2026-11-27
   删掉了 `data/meeting/minimax_keys`）。云端 ASR（MiniMax `speech_to_text`）是另一套
   API，Key 从工作台 `data/.env` 读取；模型名也一律从 `GET /api/ai/runtime` 动态取。
4. **端口与命名** —— 端口 8911，注册表 `name: 会议录音`，`kind: service`。

## 启动与健康检查（2026-11-27 修）

工作台的启停逻辑会**同步**探活 `GET /api/status`，只给 2 秒。所以这个接口
做了一条硬约束：**请求路径上不许有任何网络 I/O**。

- AI 状态由后台线程（`hub_ai.start_health_refresher()`）每 20 秒刷成内存快照，
  `/api/status` 只读快照 → 稳定 1~2 毫秒；
- 工作台地址不通、甚至连不上（连接挂住）时，`/api/status` 依旧毫秒级返回，
  只是 `ai.state` 报 `down`；
- 曾经的反例：`/api/status` 同步打回工作台 `/api/ai/runtime`（20 秒超时），
  而工作台启停时事件循环被同步探测挡住 → 互相死等 → 每次启动都判「端口在监听，
  但 HTTP 无响应（degraded）」= 前端显示启动失败。

端口被占时进程会以退出码 2 结束，并在日志里写清「被谁占着」：

```
❌ 无法启动：绑定 127.0.0.1:8911 失败（[Errno 48] Address already in use）
  端口被占用：另一个会议录音实例（PID 4478，已运行 9 秒）
```

## 导入老数据

```bash
/Users/jiahu/AI-Hub/.venv/bin/python import_data.py --dry-run   # 只统计
/Users/jiahu/AI-Hub/.venv/bin/python import_data.py             # 导入 + 复制纪要文件
```

老数据源（只读，不删）：

- `~/Documents/会议纪要/_meta/*.data.json` → 会议 + 转写 + 要点
- `~/Documents/会议纪要/_meta/*.people.json` → 说话人观点
- `~/Documents/会议纪要/_meta/library.json` → 星标 / 置顶 / 标签
- `~/Documents/会议纪要/_trash/*.data.json` → 回收站的会议（`trashed=1`）
- `dictionary.py` 内置词典 → `meeting_terms`（3483 个词条）

## 本地语音模型

| 模型 | 大小 | 用途 |
|---|---|---|
| `faster-whisper-small` | 464M | 快速草稿 |
| `faster-whisper-medium` | 1.4G | 日常 |
| `faster-whisper-large-v3` | 2.9G | 正式会议（默认） |
| `cnceleb_resnet34.onnx` | 25M | 声纹识别（wespeaker） |

Apple Silicon 走 MPS 加速。实测：48 秒音频 large-v3 转写约 29 秒；
small 14.9 秒音频 2.1 秒出稿。

## 接口

| 路径 | 说明 |
|---|---|
| `GET /api/status` | 工作台统一状态（`status: running`） |
| `GET /health` | 健康检查别名 |
| `GET /api/minutes` | 纪要库 |
| `GET /api/recordings` | 录音归档 |
| `GET /api/speakers` | 声纹库 |
| `GET /api/progress` | 实时进度（转写/生成） |
| `POST /api/process` | 录音 → 纪要（multipart） |
| `GET /api/dictionary` | 词典管理 |

## 注意

- 长时间转写会占住 `PROC_LOCK`，此时其他请求返回 `busy`。
- `/api/status` 的 AI 段走 30 秒缓存：工作台健康检查只有 2 秒超时，
  实时刷新会形成「工作台 → 模块 → 工作台」回环。
- 原项目保留未删：`~/WorkBuddy/2026-10-26-08-36-38/meeting-recorder`。
