# 本地生图（imagegen）

把三块能力合并成一个模块，迁入贾虎 AI 工作台：

| 来源 | 位置 | 迁入后 |
|---|---|---|
| ComfyUI 引擎 | `~/WorkBuddy/.../ai-image/ComfyUI`（397MB，**不搬**） | 只做管控：启停 / 探活 / 模型盘点 |
| AI 生成控制台 | `~/WorkBuddy/AI综合办公台/assets/console` | 51 种中文化风格 → `imagegen_styles` |
| 雪宝出图 | `~/Documents/deepseek-harness/娱乐/雪宝形象标准` | 「专人专图」标签页 → `imagegen_characters` |

数据全在工作台统一库 `~/AI-Hub/data/hub.db`，表前缀 `imagegen_`。

## 目录

```
hub/modules/imagegen/
├── paths.py       路径与配置（全部环境变量可覆盖）
├── comfy.py       ComfyUI 管控 + 模型盘点 + 出图底座
├── workflows.py   四条工作流构建器
├── store.py       数据层（读写 imagegen_* 表）
├── styles.py      风格库（中文名对照表）
├── characters.py  角色档案（雪宝）
├── server.py      HTTP 服务 + API
├── scripts/       从雪宝项目迁入的 21 个 py 脚本 + style_cn.py
├── templates/     标签页 UI
└── assets/
```

## 端口

**8916**。注册表 id `imagegen`，category `creation`，theme 青蓝（bg1 `#0E2A3A` / bg2 `#06141D` / accent `#31C8F0`）。

```bash
~/AI-Hub/.venv/bin/python -m hub.modules.imagegen.server --port 8916
```

## 标签页

```
[ 文生图 ]  [ 专人专图 ]  [ 角色管理 ]  [ 修图 ]  [ 工作流 ]
```

- **文生图** —— 选档位/风格 → 填参数 → 出图；结果可下载 / 删除 / 重新生成 / 存为角色参考图
- **专人专图** —— 选角色 → 选场景/服装预设 → **勾选本次用哪些参考图**（不勾就用主参考）→ 出图
- **角色管理** —— 三步引导（传照片 → 填两句 → 保存）：列表（预览图/参考图数/已出图数/操作）、
  新建、编辑、参考图管理（批量上传/拖拽/删除单张/设主参考/按母版·脸部·场景分类）、
  删除二次确认 + 级联说明
- **修图** —— 4 种模式：局部重绘 / **扩图** / **消除** / **替换**。
  画布蒙版工具（画笔/橡皮/笔刷大小/清空/反选/隐藏蒙版）、重绘强度、风格、参考图，
  **前后并排对比** + **历史记录可回溯重跑**
- **工作流** —— 内置工作流表 + 模型清单 + 引擎状态 + 出图记录

### 出图进度

FLUX 高质量档要 4-8 分钟，同步等会让用户以为卡死。所以界面走**异步任务**：
`POST /api/generate/job` 立刻返回 `job_id`，前端每 0.8 秒轮询 `GET /api/job?id=`。

进度来源两路（`jobs.py` + `comfy.watch_progress`）：

1. **ComfyUI WebSocket**（首选）—— 真采样步数 `progress value/max`，阶段按节点名翻译成中文
   （加载主模型 / 编码提示词 / 采样出图 / 解码图像 / 保存成品）
2. **经验耗时估算**（兜底）—— WebSocket 不可用时用 `已用时间 / 预计耗时`

界面顶部有一条常驻进度条：阶段 + 百分比 + 已用/预计秒数 + 队列 + 「取消」按钮
（取消走 `comfy.cancel_prompt`，在跑就 interrupt，在排队就从队列删）。


## API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 服务 + ComfyUI + 模型统计 |
| GET | `/api/models` | **规整后的模型清单 + 缺失告警**（实时盘点） |
| GET | `/api/models/list` | 读库里的登记清单 |
| GET | `/api/styles` | 风格库 |
| GET | `/api/characters` | 角色档案 + 参考图 |
| GET | `/api/characters/detail?id=` | 单个角色详情（档案 + 参考图 + 出图日志 + 删除影响） |
| GET | `/api/characters/impact?id=` | 删除影响统计（参考图数 / 出图数 / 是否内置） |
| GET | `/api/characters/runs?id=` | 某角色的出图日志（用了哪些参考图） |
| POST | `/api/character/create` | **录入新角色**（含参考图上传路径） |
| POST | `/api/character/update` | 编辑角色（部分更新，`rebuild_prompt=true` 重建核心提示词） |
| POST | `/api/character/delete` | 删除角色（不带 `confirm` 先返回影响，二次确认后才真删） |
| POST | `/api/character/refs` | 给角色加参考图 |
| POST | `/api/character/ref/primary` | 设主参考 |
| POST | `/api/character/ref/update` | 改参考图（名称/类型/备注/权重） |
| POST | `/api/character/ref/delete` | 删参考图（顺带删磁盘文件，主参考自动补位） |
| GET | `/api/workflows` | 工作流定义 |
| GET | `/api/outputs` | 出图记录 |
| GET | `/api/stats` | 汇总统计 |
| GET | `/api/comfy` | 引擎状态 + 队列 |
| POST | `/api/generate` | **统一出图入口（同步）**（mode=t2i/character/i2i/inpaint；inpaint 再带 `sub_mode`） |
| POST | `/api/generate/job` | **异步出图**，立刻返回 `job_id`（界面用这个） |
| GET | `/api/job?id=` | 任务进度：状态 / 阶段 / 百分比 / 采样步 / 已用与预计秒数 / 队列 |
| GET | `/api/jobs` | 最近的任务列表 |
| POST | `/api/job/cancel` | 取消任务（精确到 prompt_id） |
| GET | `/api/inpaint/modes` | 修图模式清单（inpaint / outpaint / remove / replace）+ 默认重绘强度 |
| GET | `/api/inpaint/history` | 修图历史（含原图 before_url、参数、可重跑） |
| POST | `/api/output/delete` | 删一条出图记录（连磁盘文件） |
| POST | `/api/output/regenerate` | 按历史记录重跑（可带 `patch` 改种子/提示词等） |
| POST | `/api/inventory` | 手动触发模型盘点 |
| POST | `/api/sync` | 全量同步（模型+风格+工作流+角色） |
| POST | `/api/expand` | 用 `hub.ai` 的 LLM 扩写提示词 |
| POST | `/api/upload` | 上传原图/蒙版 |
| POST | `/api/comfy/start` \| `/stop` \| `/interrupt` | 引擎管控 |
| GET | `/media/<mode>/<file>` | 出图与参考图 |

## ★ 模型规整和对齐

盘点口径是**三方比对**：

1. **磁盘** —— 扫真实模型库 `~/Documents/AI use/Mod/comfyui/`（+ ComfyUI 装树自己的 `models/xlabs/`）
2. **ComfyUI 枚举** —— `GET /object_info` 拿各 Loader 节点实际认得的模型名（**权威**）
3. **工作流需求** —— `paths.REQUIRED_FOR_ENGINES` 列出的必需模型

状态：

- `ok` 可用 —— 磁盘有 **且** ComfyUI 认得
- `unverified` 未验证 —— 磁盘有但 ComfyUI 当前枚举认不出
- `missing` 缺失 —— ComfyUI 认得但磁盘找不到 / 工作流要但实际没有

### 盘点结果（2026-11-26）

| 状态 | 数量 |
|---|---|
| ✓ 可用 | **79** |
| ⚠ 未验证 | **2** |
| ✗ 缺失 | **0** |

按类型：lora 53 · clip_vision 6 · text_encoder 4 · diffusion_model 3 · ipadapter 3 · upscale 3 ·
vae 4 · checkpoint 1 · clip 2 · controlnet 1 · model_patch 1

**2 个未验证**（有文件但 ComfyUI 当前节点枚举认不出，不影响出图）：
`ipadapter/ip_adapter.safetensors`（SD3 架构，Flux 节点不收 — 但它正是我们软链过去的那份，
因为 `LoadFluxIPAdapter` 只认 `xlabs_ipadapters` 目录）、`ipadapter-flux/ip-adapter.bin`（非 safetensors）

**缺失告警**：空 —— 所有工作流需要的模型都在。

> `pixel_space` 曾被误报成缺失，那是 ComfyUI 的**内建伪模型**（不是磁盘文件），
> 已在 `comfy.BUILTIN_PSEUDO_MODELS` 里排除。

## ★ 踩过的坑（都是实测出来的，别改回去）

### 1. `weight_dtype` 在 MPS 上只能用 `"default"`

`fp8_e4m3fn_fast` 会报 `Undefined type Float8_e4m3fn`。
Z-Image Turbo 的 `UNETLoader` 必须 `"default"`。

### 2. IP-Adapter 权重结构必须匹配节点

`LoadFluxIPAdapter` 要的是**单个 Linear** 的 proj：`ip_adapter_proj_model.proj.weight`。
装树里曾放着一份 5.29GB 的 `ip-adapter.safetensors`，它的 proj 是 Sequential
（`proj.0.weight` / `proj.2.weight`），一跑就 `KeyError: 'ip_adapter_proj_model.proj.weight'`。

**已修**：把装树里那份改名备份为 `ip-adapter.safetensors.bak-wrong-structure`，
软链到结构正确的 `~/Documents/AI use/Mod/comfyui/ipadapter/ip_adapter.safetensors`（981MB）。

模块里有探针 `comfy.probe_ipadapter()` 专门查这个 —— 「文件在」≠「能用」。

### 3. IP-Adapter 的 clip_vision 必须是 768 维

IP-Adapter 的 `proj.weight` 是 `[16384, 768]`，要求视觉编码器输出 **768 维**。
用 `ViT-H-14_model.safetensors`（1280 维）会在投影时炸：
`mat1 and mat2 shapes cannot be multiplied (1x1024 and 768x16384)`。

**必须用** `clip-vit-large-patch14/model.safetensors`（`visual_projection` 输出 768）。

模块里有探针 `comfy.probe_ipadapter_pairing()` 查维度配对。

### 4. multipart 上传的文件名会把 Content-Type 行吞掉（★ 角色「保存不了」的真凶之一）

早先按 `;` 切 header、再 `token.strip('"')` 取 filename，会把后面的
`Content-Type` 行一起带进来：`testface.png"\r\nContent-Type: image/png`。
再用 `Path(fname).name` 取最后一段 —— 那一段正好是 `image/png` 里的 `png`，
于是磁盘上的图变成 `1795739232150-png`：**没有扩展名**，
`/media/` 返回 `application/octet-stream`，ComfyUI 的 LoadImage 也可能认不出格式。

**已修**：逐行解析 header，只在 `Content-Disposition` 行里取 filename；
`_save_upload()` 再按文件头补扩展名（PNG/JPEG/WebP/GIF/BMP）兜底。

### 5. 同名角色直接报错 = 用户「保存不了」

`slugify(name)` 是确定性的，同名角色 id 一样。以前第二次保存同名角色直接抛
「角色已存在」，界面只显示一行红字，没有任何恢复路径。
**已修**：`overwrite=true` 时按 id 覆盖（upsert），界面弹「覆盖同名角色」二次确认；
内置角色（雪宝）不允许覆盖。

### 6. 修图的蒙版有两个坑叠在一起

1. `LoadImage` 的 MASK 输出取自图片 **alpha 通道**，不是黑白灰度图 ——
   黑白蒙版 PNG 必须先过 `ImageToMask`（按 red/green/blue/alpha 通道）转成 MASK。
2. ComfyUI 的 inpaint 约定是 **mask=1 → 重绘该区域**
   （`VAEEncodeForInpaint` 内部 `m = 1.0 - mask`，把该区域像素抹零并加噪）——
   正好符合「白色 = 要重绘」的直觉，**不要取反**。

工作流用 `InpaintModelConditioning` + `ConditioningSetArea`（比单纯
`VAEEncodeForInpaint` 更适合 FLUX），KSampler 取 `latent_image = [inpaint, 2]`。

### 5. FLUX 的负向用 `ConditioningZeroOut`

不要再挂一个空 `CLIPTextEncode`。

### 6. FLUX 在 MPS 上很慢

25 步 1024×1024 实测 **456 秒**（≈7.6 分钟）。Z-Image Turbo 8 步只要 **198 秒**。
出图要等的话，默认给 Z-Image；FLUX 只在要质量时用。

### 7. ★ 场景预设里的代词会把参考图的性别带跑

新角色的默认场景预设本来写的是 `Her expression is calm and neutral ... she is centred`。
实测：拿一张**男性**参考图出图，出来的是**女性脸** —— 提示词里的 `she/her` 直接盖过了参考图。

修法：
1. 默认场景预设一律用**中性代词**（`the person` / `the expression` / `their`）
2. 角色加 `gender` 字段，只用它改代词
3. `_apply_gender_to_scenes()` 做代词替换时**必须按词边界 + 主语代词先于宾语** ——
   否则 `…, she stands…` 会被宾语规则先命中，变成 `…, her stands…`（实测踩到）

另外：**中文身份描述 FLUX 读不懂**，`_zh_to_en_identity()` 会把
「32 岁中国男性，IT 从业者」粗译成 `32 years old, a Chinese man, an IT professional`。

### 8. 「参考图」不是「AI 成品图」

雪宝原来的主参考是 `雪宝_4K_宽脸双马尾_4096.png` —— 那是一张 **AI 生成图**，
拿它当参考图等于「用 AI 的脸去锁 AI 的脸」，会把脸往通用网红脸拉。
正确素材是 ima 形象库-定稿的 `REAL_XUEBAO_*` 13 张**真人母版原图**。


## 数据表

| 表 | 内容 |
|---|---|
| `imagegen_models` | 模型登记表（★ 规整后的清单） |
| `imagegen_styles` | 风格库（51 种中文） |
| `imagegen_workflows` | 工作流定义 |
| `imagegen_outputs` | 出图记录 |
| `imagegen_characters` | 角色档案（雪宝 + 用户自己录入的） |
| `imagegen_character_refs` | 角色参考图 |
| `imagegen_character_runs` | 角色出图日志（记录每次用了哪些参考图） |

迁移脚本：`hub/migrations/020_imagegen.sql` + `021_imagegen_characters.sql`

## ★ 角色管理（录入 / 删除 / 新增）

「专人专图」不再只有雪宝一个 —— 用户可以自己录入角色（比如「我自己」）。

### 角色档案新增字段（`021_imagegen_characters.sql`）

| 字段 | 说明 |
|---|---|
| `face_features` | 脸部特征描述（提示词用） |
| `outfits` | 服装/发型预设 JSON：`[{id,name,prompt}]` |
| `locks` | 锁定项 JSON：`["不能被改掉的特征", ...]` |
| `notes` | 备注 |
| `is_builtin` | 是否内置角色（内置删除前要警告） |
| `status` | 启用/停用 |
| `gender` | male/female/neutral —— 只影响提示词代词 |

`imagegen_character_refs` 加了 `weight`（辅参考权重）和 `sort_order`（排序）。

### 录入角色

表单字段：角色名 / 展示名 / 身份描述（中文，**自动转英文**给 FLUX）/ 身份核心提示词 /
脸部特征描述 / 性别 / 锁定策略 / IP 强度 / 角色 LoRA / 服装发型预设 / 锁定项 / 备注 / **参考图多选上传**。

参考图落盘到 `data/outputs/imagegen/characters/<角色id>/`，登记进 `imagegen_character_refs`，
第一张自动设 `is_primary=1`。

### 删除角色

**两段式**：
1. `POST /api/character/delete`（不带 `confirm`）→ 返回影响统计（参考图数 / 出图记录数 / 出图日志数 / 是否内置）
2. 带 `confirm:true` → 真删：角色行 + 参考图行 + 出图日志行，并**删掉磁盘上的参考图文件**
   （`imagegen_outputs` 的历史记录保留，不删图）

内置角色（雪宝）弹层里会额外警告「删除后可以用『盘点同步』恢复」。

## ★ 雪宝档案

- 角色 id `xuebao`，LoRA `xuebao_best.safetensors`，强度 1.0
- 14 个场景预设（studio / smile / twintails / bun / ponytail / straight / beach / lake /
  city / forest / night / home / full / window）
- ★ **参考图 = ima 形象库-定稿的 13 张 `REAL_XUEBAO_*` 真人母版原图**
  （原来错用了 AI 生成的 4K 成品图 —— 那不是「形象标准照」）
  - 主参考：`REAL_XUEBAO_19_简约`（正面清晰、素颜中性闭口、光线干净）
  - 另有 3 张 `kind=face` 锁脸图作辅助（`C_ref19_face` / `D_dual_19_10` / 宽脸双马尾脸部细节）
- 身份核心提示词与脸部几何描述**逐字照搬**原项目 —— 原注释写明：
  ⛔ 绝不写嘴角/嘴唇形状描述，实测任何 `"corners ... level"` / `"upper lip thin"`
  都会让 FLUX 把嘴角画得更上扬（mouth_corner_y 从 -0.363 退化到 -0.232）

### 换参考图后的实测（2026-11-26）

同一 seed（20261126）、同一场景（studio）、同样 25 步 FLUX，只换参考图：

| | 旧（AI 成品图参考） | 新（真人母版参考） | 真人母版真值 |
|---|---|---|---|
| 脸宽高比 | 1.000 | 1.000 | 1.333 |
| 眼距/脸宽 | 0.826 | **1.005** | 1.586 |
| 眉距/脸宽 | 1.008 | **1.236** | 1.936 |
| 眼唇距/脸高 | 0.951 | **1.165** | 2.264 |
| 嘴宽/眼距 | 0.753 | **0.703** | 0.710 |
| 鼻长/脸高 | 0.702 | **0.633** | 0.658 |
| 与母版几何距离 | 0.711 | **0.583** | — |

**改善 18%**，所有指标都往母版方向走。旧参考图把脸往「窄长通用脸」拉
（正是 README 说的「颧骨凸出/两腮瘦」漂移）。


## 依赖

`hub/ai.py` 已有的 `httpx`、`PyYAML`、`Pillow` 全部够用，**没装新包**。
用的是标准库 `http.server`，没有引入 Web 框架。

## 自检

```bash
# 截图
~/AI-Hub/.venv/bin/python tools/shoot_imagegen.py --port 8916
# → logs/ui-shots/imagegen-{t2i,character,inpaint,workflow}.png

# 全局 API 自检
~/AI-Hub/.venv/bin/python tools/audit_apps.py
```
