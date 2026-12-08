# 本地漫剧 · 贾虎 AI 工作台模块

> 原项目「AI 漫剧」于 2026-11-26 迁入贾虎 AI 工作台，改名 **本地漫剧**。
> 原目录 `~/Documents/AI 漫剧`（交付归档）与 `~/.manju`（运行数据根）**均保留未删**。

把一个主题做成**写实竖屏短剧**。剧本、分镜、关键帧、视频生成、拼接全部在这台机器上跑，
**不调用任何付费 API**，素材不出本机。

---

## ⚠️ 当前状态：半成品模块，功能开发中

用户明确要求「目前开发不完整，稍后再迭代」。**本模块如实记录每个阶段的状态，
不硬凑功能。** 阶段台账在 `manju_stage_status` 表，界面「阶段状态」页直接照着显示。

### 已完成（11/12）

| 阶段 | 引擎入口 | 实测证据 |
|---|---|---|
| 生成剧本 | `manju.cli script` | 主题→15 节拍/60s/3 人物，实测 66 秒 |
| 生成分镜表 | `manju.cli storyboard` | 15 镜/60.0s，校验器 0 错，实测 116 秒 |
| 分镜校验 | `manju.validate` | 断链/未知 ID/台词超时/提示词重述画面 全部能拦 |
| 生成资产层 | `manju.cli assets` | 风格圣经+人物锚点+服装锁+场景锁+道具锁，实测 107 秒 |
| 关键帧出图 | `manju.cli keyframes` | FLUX.1-dev，832×1200 竖屏，约 5 分钟/张 |
| 视频生成 | `manju.cli video` | Wan2.2 TI2V-5B + Turbo LoRA，480×832/49 帧，约 4 分钟/镜 |
| 无缝衔接机制 | `manju.video` / `manju.workflows` | 剪辑点/连续镜按镜头判定；连续镜实测 PSNR 30–35 dB |
| 成片装配 | `manju.cli assemble` | 480×832 → 1080×1920，字幕时间轴正确 |
| **配音 / 音轨** | `manju.cli audio` | **2026-11-30 新实现**：本机 macOS `say` 逐句合成 + 字幕对位，产出 `06_audio/dialog.wav`（实测 RMS -21dB 有声） |
| DSH 插件（`manju_*` 工具） | `plugin/index.js` | 8 个 `manju_*` 工具 + 7 个 skill 生效 |
| 能力探测（probe） | `manju.cli probe` | `capability.json` 已产出 |

### 未完成（1/12）

| 阶段 | 状态 | 说明 |
|---|---|---|
| **MLX 视频引擎（加速）** | ❌ 未实现 | 27G 权重未下完（ltx-2.3-mlx-q4 ≈27G / Wan2.2-mlx-q8 19.6G，已下 8.0G）。适配层 `videogen_mlx.py` 已写但未接完，模型下完才能跑 |

### 配音阶段说明（2026-11-30 落地）

- 引擎：本机 macOS `say`（完全离线、免费、秒出，不占显卡）
- 产物：`06_audio/dialog.wav` + `manifest.json`（每句时间轴）+ `voice_map.json`（角色→音色）
- 角色→音色稳定分配；台词按**字幕时间轴**对位，不是简单首尾相接
- ★ **可用音色以实测为准**：macOS `say -v ?` 列 21 个中文音色，但其中大部分
  （Eddy/Reed/Rocko/Flo/Grandma/Grandpa/Sandy/Shelley）走 CLI 只产出 4.6KB 空文件。
  真正能出声的只有 **Tingting / Sinji / Meijia**。
  代码里用 `_probe_voice()` 逐个实测（判据：产物 > 8KB），不写死音色名。

### 其它已知不足

- **跨镜脸不是同一个人** —— 观众能察觉是不同演员。缺 IP-Adapter 参考图权重（约 1–2 GB）。
- **FLUX.1-dev 非商用** —— 上红果等平台销售前，出图层需切 Apache-2.0 的 Z-Image（引擎已支持 `--backend zimage`）。
- **单镜 4–5 分钟** —— 15 镜一集约 1.5 小时。等 MLX 引擎下完可压到 1/6。
- **插件的 profile link 仍指向旧路径** —— 插件代码已迁入工作台，但 DSH profile 里的
  `link:` 还指向 `~/Documents/AI 漫剧/plugin`，需重新 `install_bundle` 才能生效。

---

## 迁入工作台的布局

```
~/AI-Hub/hub/modules/manju/
├── server.py              服务端（JSON API + Web UI），端口 8917
├── store.py               数据访问层（manju_* 表）+ 项目管理 + 产物同步
├── jobs.py                任务队列（manju_jobs 表、工作线程、进度上报、取消/重试）
├── optimize.py            视频优化 / 剪辑重拼 / 平台导出（ffmpeg + 真实进度）
├── scripts/ui_check.py    Playwright 前端实测（新建/删除/队列/优化/分镜）
├── doctor.py              阶段检查（对应原 manju_doctor）
├── paths.py               路径（从 hub.paths 推导）
├── engine/                Python 引擎（纯标准库，零第三方依赖）
│   ├── manju/             cli / agents / schema / validate / workflows
│   │                     comfy / images / video / assemble / media / capability
│   │                     llm（已改走 hub.ai）/ refs / videogen_mlx
│   ├── bin/ffprobe        本机系统没有 ffprobe，引擎自带一份
│   └── sync_skills.sh     把 skills/ 同步进 plugin/skills/
├── plugin/                DSH 插件源码（8 个 manju_* 工具）
├── skills/                7 个角色 Skill（编剧/分镜/美术/服装/提示词/导演/总控）
├── prompts/               提示词库
├── docs/                  9 篇规范文档（先读 01 环境基线、09 当前状态）
├── assets/xuebao/         雪宝形象配方
├── workflows/             ComfyUI 工作流 JSON
├── scripts/import_legacy.py   历史数据入库脚本
└── templates/index.html   Web UI
```

### 遵守《模块迁移规范》四条铁律

1. **代码进 `hub/modules/manju/`** —— 路径一律 `from hub.paths import ...` 推导，不写死绝对路径。
2. **数据进 `data/hub.db`** —— 8 张 `manju_*` 表，迁移脚本 `hub/migrations/020_manju.sql`。
3. **模型走工作台** —— 剧本/分镜生成走 `hub.ai.chat()`（工作台统一模型层）；
   扩散/视频模型归「本地生图」模块管，本模块只登记路径与调用状态。
   引擎不自己读 `.env`，密钥只在工作台 `data/.env`。
4. **端口与命名** —— 端口 8917，注册表 name 为「本地漫剧」，琥珀橙配色。

---

## 数据：什么入库了、什么没搬

| 内容 | 数量 | 位置 |
|---|---|---|
| 项目 | 5 | `manju_projects` |
| 剧本 | 3 | `manju_scripts` |
| 分镜镜头 | 40 | `manju_storyboards` |
| 资产（角色/参考图等） | 8 | `manju_assets` |
| 产出（关键帧/片段/成片/预览/字幕） | 102 | `manju_outputs` |
| 其中成片 | 11 | `manju_outputs`（kind=final） |
| 阶段台账 | 12 | `manju_stage_status` |
| 执行记录 | — | `manju_runs` |

**产物文件本身没有搬**（300M+ 的视频），仍留在原处，库里只存绝对路径：

- 项目目录 → `~/.manju/projects/`
- 成片 → `~/.manju/output/{vertical,horizontal,preview}/`
- 模型权重（27G）→ `~/.manju/models/`（**不搬**，只记配置指向）

### 重新导入

```bash
~/AI-Hub/.venv/bin/python ~/AI-Hub/hub/modules/manju/scripts/import_legacy.py
~/AI-Hub/.venv/bin/python ~/AI-Hub/hub/modules/manju/scripts/import_legacy.py --dry-run
```

脚本**幂等**：可重复跑，不会产生重复记录。

---

## 快速开始

### 用界面

```bash
# 启动（工作台 supervisor 也能拉起）
~/AI-Hub/.venv/bin/python ~/AI-Hub/hub/modules/manju/server.py --port 8917
```

打开 <http://127.0.0.1:8917/>（2026-11-27 交互重做后）：

**三段式布局**：左「我的项目」栏（封面 / 阶段 / 成片数，可新建·编辑·删除）
+ 中「项目工作区」（Hero 封面 + 7 阶段进度节点 + 六个标签页）
+ 右「任务队列」（进行中 / 排队 / 完成 / 失败，带真实进度、取消、重试）。

- **概览** —— 下一步建议、最近成片、阶段状态、项目信息、剧本概要
- **流水线** —— 7 个阶段卡（派发 / 补齐 / 重跑）+ 档位 + 截断项一键修复 + 能力台账
- **分镜** —— 逐镜网格，勾选后批量派发关键帧 / 视频，单镜「重跑」
- **成片与剪辑** —— 成片库（含优化片/剪辑片/导出片）+ 剪辑任务（转场 / 节奏 / 时长）
- **视频优化** —— 分辨率 / 帧率 / 编码 / CRF / 调色 / 音频 + 平台导出预设 + 原片对比
- **素材与档位** —— 参考素材（可复用生图角色库）+ 出图/视频档位

详见 [docs/10 交互与任务队列](docs/10-交互与任务队列.md)。

**项目管理**：顶栏「＋ 新建项目」填主题/题材/基调/时长/画幅即可创建；
项目卡 hover 出 ✎ / 🗑；删除有二次确认，列出会删多少数据与产物。

**任务可下放**：所有阶段、单镜、批量、剪辑、优化、导出都进同一个队列后台跑，
切页面 / 换项目 / 关标签页都不中断；服务重启后排队任务继续，被中断的任务会如实标失败。

### 用引擎 CLI

```bash
cd ~/AI-Hub/hub/modules/manju/engine

~/AI-Hub/.venv/bin/python -m manju.cli doctor                    # 环境自检
~/AI-Hub/.venv/bin/python -m manju.cli script "暴雨夜,外卖骑手发现等儿子的老人" \
    --project 试播集01 --genre "都市写实剧情" --seconds 60
~/AI-Hub/.venv/bin/python -m manju.cli storyboard --project 试播集01 --aspect vertical
~/AI-Hub/.venv/bin/python -m manju.cli assets    --project 试播集01
~/AI-Hub/.venv/bin/python -m manju.cli keyframes --project 试播集01 --aspect vertical
~/AI-Hub/.venv/bin/python -m manju.cli video     --project 试播集01 --aspect vertical
~/AI-Hub/.venv/bin/python -m manju.cli assemble  --project 试播集01 --aspect vertical
```

在 DeepSeek Harness 里直接说「把 X 做成漫剧」——插件已把上面这些包成 `manju_*` 工具
（插件代码在 `plugin/`，需重新 `install_bundle` 让 profile 指向新位置）。

---

## 六个主阶段

| 阶段 | 命令 | 产物 |
|---|---|---|
| 1 剧本 | `script` | 人物（含连续性锁与音色）、场景、道具、带时长节拍 |
| 2 分镜 | `storyboard` | 逐镜表 + 自动校验（断链/未知角色/台词超时/重述画面） |
| 3 资产 | `assets` | 角色锚点、服装连续性锁、场景锁、道具锁、视觉风格圣经 |
| 4 关键帧 | `keyframes` | 写实关键帧（FLUX.1-dev） |
| 5 视频 | `video` | 片段 + 无缝衔接链 + 链一致性校验 |
| 6 成片 | `assemble` | 拼接 + 中文字幕 + 混音 + 1080×1920 |

## 关键设计

- **单一真源**：`02_storyboard/storyboard.json`。下游只读它，不各自维护状态。
- **无缝衔接靠抽帧链**：上一镜的最后一帧逐像素作为下一镜的首帧。详见 [docs/06](docs/06-无缝衔接与拼接规范.md)。
- **双提示词分离**：图片提示词写画面，视频提示词**只写运动**。校验器会拦重述。
- **默认竖屏**：横屏能力已具备，按 `--aspect horizontal` 切换。

## 依赖

| 依赖 | 位置 | 说明 |
|---|---|---|
| ComfyUI 0.43 | `WorkBuddy/.../ai-image/ComfyUI` | 已装，含 4 个自定义节点 |
| 工作台 AI 模型层 | `hub.ai`（本地 LM Studio + 备用引擎） | 剧本与分镜 |
| ffmpeg 7.1.1 | `~/.local/bin/ffmpeg` | 拼接/字幕/混音/缩放 |

引擎本身**只用 Python 标准库**，不需要装新依赖 —— 直接用工作台 `.venv` 即可。

## 文档

| 文件 | 内容 |
|---|---|
| [01 环境与能力基线](docs/01-环境与能力基线.md) | 本机实测数据（视频速度、出图耗时、网络、内存纪律） |
| [02 流水线编排](docs/02-流水线编排.md) | 阶段依赖、闸门、断点续跑 |
| [03 分镜规范与 Schema](docs/03-分镜规范与Schema.md) | 字段定义与校验规则 |
| [04 角色与服装一致性](docs/04-角色与服装一致性规范.md) | 锚点、连续性锁、穿帮检查 |
| [05 提示词工程规范](docs/05-提示词工程规范.md) | 图片/视频提示词分层与写法 |
| [06 无缝衔接与拼接](docs/06-无缝衔接与拼接规范.md) | 三层衔接策略与实现 |
| [07 横竖屏适配](docs/07-横竖屏适配规范.md) | 两套关键帧与交付规格 |
| [08 故障排查](docs/08-故障排查.md) | 实测踩过的坑 |
| [09 当前状态与恢复](docs/09-当前状态与恢复.md) | 原项目状态与恢复方法（**注意：路径仍指旧目录**） |
| [10 交互与任务队列](docs/10-交互与任务队列.md) | 2026-11-27 交互重做：项目管理 / 队列 / 剪辑 / 视频优化 / 视觉规范 |

## 能力来源说明

角色能力借鉴（不作为依赖引入）了
[shuohao-skills](https://github.com/eternityspring/shuohao-skills)（Apache-2.0）、
[drama-skills](https://github.com/zenstory-ai/drama-skills)（MIT）、
[ai-video-producer-skill](https://github.com/zysilm/ai-video-producer-skill)（MIT）、
[yuanjing-storyforge](https://github.com/263311487-ux/yuanjing-storyforge)（Apache-2.0）、
[comfyui-auto-drama](https://github.com/qiukaihui/comfyui-auto-drama)（MIT）。
流水线胶水为独立实现。
