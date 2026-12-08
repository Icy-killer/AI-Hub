# 小说发布工具

把小说书写台里已经写好的小说，**可选地**加工成能发到知乎 / 小红书 / 抖音的素材，
再**可选地**发布出去。

服务端口：**8926** · 数据表：`novel_pub_*`（工作台统一库 `data/hub.db`）

---

## ★★ 核心原则（用户反复强调）

### 1. 一切都是「可选择型」

**一篇小说不会跑一遍所有任务。** 用户勾了哪几步才跑哪几步。

| 步骤 | key | 做什么 | 预计耗时 |
|---|---|---|---|
| 连贯性复查 | `consistency` | 调小说书写台的复查引擎；有问题就**打标并停在这里** | 10-60 秒 |
| 摘要分镜方案 | `summary_plan` | 把全书关键信息压成漫画分镜（LLM） | **秒级** |
| 生成封面 | `cover` | 1-2 张竖版封面（FLUX） | 5-12 分钟/张 |
| 生成摘要漫画图 | `summary_images` | 按分镜方案出图 | 5-12 分钟/张 |
| 合成漫画视频 | `video` | 漫画图 → 竖版视频 | 几分钟 |
| 添加配乐 | `music` | 给视频加配乐 | 几十秒 |
| 打标进漫剧流程 | `manju` | 建漫剧项目（带全书梗概） | 秒级 |

★ `summary_plan` 与 `summary_images` **拆成两步**：先秒级出分镜方案，
用户**看过方案再决定**要不要花 5-12 分钟/张去出图。

### 2. 本地模型很贵

FLUX.1-dev FP8 出图 **5-6 分钟/张**（Z-Image Turbo 93-198 秒）。
→ 默认**不勾**任何出图步骤；勾了 `consistency` **绝不会**顺带调生图。
→ 出图是**异步**的：提交完立刻返回 job_id，前端轮询看进度。

### 3. 发布前必须人工确认

`POST /api/tasks/{id}/publish` **必须**显式传 `confirm: true`，否则 400 拒绝。
→ 这是外部副作用操作（发到公开平台），不能让「跑一遍任务」顺手就发了。

---

## 数据模型

### `novel_pub_tasks` —— 一个「发布任务」= 一本小说 × 一个平台 × 一组勾选的步骤

| 列 | 说明 |
|---|---|
| `book_slug` | 关联 `novel_books.slug` |
| `platform` | `xhs` / `zhihu` / `douyin` |
| `status` | `draft`/`running`/`preview`/`ready`/`published`/`failed`/`skipped` |
| `title` / `body` | 发布文案（用户可改） |
| `images_json` | 产物：配图路径数组 |
| `video_path` | 产物：视频 |
| **`steps_json`** | **★ 用户勾选了哪些步骤**（见下） |
| `options_json` | 平台特有选项（如知乎的问题 URL） |
| `preview_path` | 预览产物 |
| `published_url` / `published_id` / `publish_log` | 发布后回读 |
| `flagged` / `flag_reason` | 连贯性打标 |

**`steps_json` 形状**：
```json
{"consistency": true, "summary_plan": false, "cover": false,
 "summary_images": false, "video": false, "music": false, "manju": false}
```
★ 这份 JSON 只回答「**要跑什么**」，不回答「跑到哪了」——
执行状态在 `novel_pub_step_runs` 里。两者分开，才能做到
「只跑勾选的」+「能续跑」+「能单步重跑」三件事同时成立。

### `novel_pub_step_runs` —— 每步的执行记录

`(task_id, step)` 唯一。记 `status` / `started_at` / `finished_at` /
`duration_ms` / `result_json` / `error` / `message`。
★ `error` **如实存平台原文**，不吞。

### `novel_pub_comic_plans` —— 摘要漫画分镜方案

`(task_id)` 唯一。可反复重生成（`summary_plan` 用 force 重跑）。

---

## 步骤执行器怎么保证三件事

代码在 `steps.py`。

### 「只跑勾选的」

- `run_step()` 开头检查 `task["steps"][step]`；没勾 → **直接拒绝**并说明。
- `run_selected()` 只遍历 `store.selected_steps()`，即**勾了的**那些。
- `summary_images` 等依赖步骤**不会自动补跑** —— 依赖不满足时报错
  「请先跑那一步」。自动补跑就违背了「你要自己决定跑什么」。

### 「能续跑」

- 每步执行前查 `step_runs`：状态是 `done` → **跳过**（不重跑）。
- 每步**完成后立刻落库**（结果 + 耗时 + 状态），
  → 中途断电/失败，已完成的步骤成果还在。
- 出错的那步 `status=failed`，**只重跑这一步**，其余不动。

### 「能单独重跑」

- `POST /api/tasks/{id}/steps/{step}` body `{"force": true}` →
  无视「已完成跳过」与「未勾选」两条限制，强制重跑这一步。
- `force` **不绕过依赖检查** —— 依赖不满足还是报错。

### 出图（异步）

- `cover` / `summary_images` 提交后**立刻返回** job 列表（含预计秒数）。
- `GET /api/tasks/{id}/steps/{step}/poll` 轮询：
  - 终态 = `ok` / `error` / `cancelled`（★ cancelled 也是终态，
    否则步骤会永远卡在「进行中」）。
  - 完成后把图收进任务目录，并合并进 `images_json`。

---

## 摘要漫画图的分镜方案怎么生成

`comic.py`。

1. **喂料** —— 书名 / 类型 / 梗概 / 主题 / 主人公 + 各章梗概
   （没摘要就用正文开头 220 字）。
2. **LLM 出分镜**（`hub.ai_service.chat()`，async 返回 dict，取 `r["text"]`）。
   系统提示词要求：**每张图只讲一个点**、`image_prompt` 用英文、
   `caption` 是中文台词、`point` 是关键信息、顺序要有叙事性。
3. **解析** —— 容忍 ```` ```json ```` 包裹和前后废话；解析失败**如实报错**
   并把原始返回带上。
4. **统一风格尾巴** —— 所有分镜都补上同一段漫画风格后缀
   （`STYLE_SUFFIX`），保证一套图看起来是同一部作品。
5. **落库** —— `novel_pub_comic_plans`，返回给前端展示。

★ 每张分镜：画面提示词（英文，给扩散模型）+ 中文台词 + 中文要点。

---

## 各平台的发布策略

| 平台 | 真发默认 | 为什么 |
|---|---|---|
| 小红书 | **开** | 发布脚本成熟，登录态可注入，风险可控 |
| 知乎 | **关** | 反爬严格、有封号风险 → 默认只做「准备 + 预览 + 复制正文」 |
| 抖音 | **关** | 需要创作者平台账号权限，且有作品审核 |

三个平台都是**三段式**：`prepare`（准备素材）→ `preview`（预览，用户确认）
→ `publish`（真发，`confirm=true` 才执行）→ `readback`（回读链接）。

### 小红书
- 复用 `~/.dsh/profiles/desktop/node_modules/dsh-video-pipeline/skills/
  xiaohongshu-skills/scripts/publish_pipeline.py`
- ★ **必须用 `/Users/jiahu/AI-Hub/.venv/bin/python`**（系统 python3 是 3.9，
  脚本用了 3.10+ 语法）。
- ★ **必须先注入 cookie**：skill 用它自己的 Chrome profile，读不到我们
  统一存的 cookie → 用 `cookie_bridge.inject_cookie_to_browser()` 经 CDP
  `Network.setCookie` 注入（不碰 Chrome 的加密 Cookie 文件）。
- 标题上限 **38 字符位**（中文按 2 算 → 实际 ≤19 个汉字）。
- 退出码：0 = 成功，1 = 没登录，2 = 出错。

### 知乎
- 知乎**不是发帖，是回答/回复某个问题** → 必须先选一个问题。
- 搜索：`GET https://www.zhihu.com/api/v4/search_v3`（要 cookie）。
- 配图上限 **2 张**（用户原话：「回答回复 + 1~2 张配图」）。
- 真发布**故意不实现**（接口有签名校验）→ 明确报错并引导手动粘贴。
  ★ 这是有意为之 —— 不做一个大概率被拦、还可能封号的自动点击。

### 抖音
- 漫画图序列 → 视频（每张图一段，带转场）→ 加配乐 → 发布。
- 视频合成优先调 manju 的装配能力，不可用时**降级**为 ffmpeg zoompan。

---

## 跨模块对接

### 小说书写台（8925）—— 连贯性复查

调 `GET /api/books/{slug}/consistency`。
★ **该 API 可能还不存在**（由另一个 agent 提供）→ 此时**优雅降级**：
返回「连贯性复查功能不可用，跳过」，**不崩**。

有问题时 → `flagged=1` + `flag_reason` 写清问题清单，**停在这一步**。

### 本机生图（8916）

`POST /api/generate/job` → `{"job_id": ...}`；
`GET /api/job?id=...` → `{"job": {"status","result","error",...}}`。
封面 832×1216；摘要漫画图 832×1216。

### 本地漫剧（8917）

`POST /api/projects/create` → 把小说的梗概 / 主题 / 主人公 / 各章梗概
灌进漫剧项目（`theme` / `characters` / `conflict` / `note`），
返回项目 slug → 前端给「去漫剧模块继续加工」的跳转。

---

## 登录态（三态）

`login_state.py` → `hub.site_login._verify_cookie` 去站点探测：

| 状态 | 含义 |
|---|---|
| `none` | 没有 cookie → 去「设置 → 登录中心」扫码 |
| `guest` | **有 cookie 但是游客态**（没真正登录 / 没授权） |
| `ok` | 真的登录了 |

★ 「有 cookie」≠「已登录」：小红书游客态也会下发 `web_session`，
只看键名会**误判成已登录**。

★ cookie 注入的一个坑（已修）：`Network.setCookie` 传**不带点的**
`domain`（`xiaohongshu.com`）时，Chrome 按 host-only 处理，
CDP 回报 `success` 但 cookie **根本没落盘**（读不回来）→ 注入"成功"了却没用。
必须用**带点的** `domain`（`.xiaohongshu.com`）才能 domain-wide 落盘、
覆盖所有子域。`cookie_bridge` 现在会**注入后回读校验**。

---

## API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/overview` | 步骤定义 + 平台 + 登录态 + 引擎 |
| GET | `/api/platforms` | 平台清单 |
| GET | `/api/login/{platform}` | 某平台登录态（三态） |
| GET | `/api/browser-login/{platform}` | 发布浏览器里的登录态（只回数量） |
| GET | `/api/books` | 小说书写台的书 |
| GET | `/api/zhihu/search?q=` | 搜知乎问题 |
| GET | `/api/tasks` | 任务列表 |
| POST | `/api/tasks` | 新建任务 |
| GET | `/api/tasks/{id}` | 任务详情 |
| PATCH | `/api/tasks/{id}` | 改文案 / 改勾选 / 改选项 |
| DELETE | `/api/tasks/{id}` | 删任务 |
| POST | `/api/tasks/{id}/steps/run` | ★ **只跑勾选的步骤** |
| POST | `/api/tasks/{id}/steps/{step}` | 单步执行 / 重跑（`force`） |
| GET | `/api/tasks/{id}/steps/{step}/poll` | 轮询异步出图 |
| GET | `/api/tasks/{id}/steps` | 步骤状态清单 |
| GET | `/api/tasks/{id}/comic-plan` | 摘要漫画分镜方案 |
| GET | `/api/tasks/{id}/preview` | 预览（文案 + 图 + 检查结果） |
| POST | `/api/tasks/{id}/prepare` | 准备发布素材（不外发） |
| POST | `/api/tasks/{id}/publish` | ★ **真发布（需 `confirm=true`）** |
| GET | `/health` | 健康检查 |

---

## 运行

```bash
.venv/bin/python hub/modules/novel_publisher/server.py --port 8926
```

在 `registry.yaml` 注册（端口 8926），工作台可一键启停。
