# AI-Hub 长周期开发守护 · 使用说明

> 解决两件事：
> **① token 烧光了别停** —— 额度到顶自动暂停，恢复后自动继续；
> **② 长任务断了能接上** —— 每个子任务独立状态机，重跑从断点继续。

---

## 一、三个文件是什么

| 文件 | 作用 |
|---|---|
| `hub/scripts/token_watch.py` | **token 监控**：盯 MiniMax 额度窗口，把「还剩多少、什么时候重置」写进状态文件 |
| `hub/scripts/dev_orchestrator.py` | **任务编排**：按清单跑子任务，带状态机、断点续跑、优雅暂停 |
| `hub/scripts/GUARD.md` | 这个文件 |

配套的两个状态文件（都在 `~/.dsh/state/`）：

| 文件 | 谁写 | 内容 |
|---|---|---|
| `aihub-dev-guard.json` | `token_watch.py` | 额度快照：各窗口已用百分比、重置倒计时、是否在等待 |
| `aihub-dev-progress.json` | `dev_orchestrator.py` | 每个子任务的状态、尝试次数、错误、历史 |

任务清单：`~/.dsh/state/aihub-dev-tasks.yaml`（自己改这个文件就能改守护脚本要跑什么）。

---

## 二、五分钟上手

```bash
cd /Users/jiahu/AI-Hub
PY=./.venv/bin/python

# 1. 生成任务清单模板
$PY hub/scripts/dev_orchestrator.py init

# 2. 编辑清单（也可以跳过这步，先看默认示例）
$EDITOR ~/.dsh/state/aihub-dev-tasks.yaml

# 3. 查一次额度，看清楚现在什么状态
$PY hub/scripts/token_watch.py

# 4. 看任务进度
$PY hub/scripts/dev_orchestrator.py status

# 5. 跑（★ 可以反复运行，已完成的会自动跳过）
$PY hub/scripts/dev_orchestrator.py run
```

★ ★ ★ **第 5 步是幂等的**：进程被杀、token 用尽、机器重启之后，
**再跑一次同样的命令**，就会从断点继续，已经 `done` 的任务不会重做。★ ★ ★

---

## 三、token 监控（token_watch.py）

### 3.1 它查什么

官方**只读**接口（不消耗任何 token，放心轮询）：

```
GET https://api.minimax.cn/backend/account/token_plan/remains_percent
Authorization: Bearer <订阅 Key>
```

官方文档：<https://platform.minimax.cn/docs/m-plan/usage-rules>

返回里 `model_remains` 是**数组**，每种模型一个独立窗口：

| 字段 | 含义 |
|---|---|
| `model_name` | `general`（文本模型）/ `video`（视频模型） |
| `current_interval_used_percent` | **5 小时窗口已用**，字符串 `"18%"` |
| `current_interval_status` | `1`=正常 `2`=已耗尽 `3`=不限量 |
| `end_time` / `remains_time` | 5 小时窗口重置时刻 / 还差多少毫秒 |
| `current_weekly_used_percent` | **7 天窗口已用** |
| `current_weekly_status` | 同上 |
| `weekly_end_time` / `weekly_remains_time` | 7 天窗口重置时刻 / 倒计时 |

> ★ ★ ★ **坑**：百分比是**字符串** `"18%"`，直接 `int()` 会抛异常。
> ★ ★ ★ 脚本里用 `int(x.rstrip('%'))` 处理，还容忍 `None` / `"-1"`（-1 = 该档不计数）。★ ★ ★

### 3.2 Key 从哪来

按顺序找，谁先命中用谁：

1. 命令行 `--api-key`
2. 环境变量 `MINIMAX_CN_API_KEY` / `MINIMAX_API_KEY`
3. `~/Library/Application Support/AI-Hub/keys/MINIMAX_CN_API_KEY`
4. `~/Library/Application Support/AI-Hub/keys/MINIMAX_API_KEY`
5. `~/.dsh/dsh-config-manager/vault/.credentials.yaml`（在 `refs` 里找）

### 3.3 常用命令

```bash
$PY hub/scripts/token_watch.py                    # 查一次（人看的报表）
$PY hub/scripts/token_watch.py --quiet            # 只出一行 JSON（给脚本调）
$PY hub/scripts/token_watch.py --model general    # 只看文本模型额度池
$PY hub/scripts/token_watch.py --interval-threshold 80 --weekly-threshold 90
$PY hub/scripts/token_watch.py --watch --interval 600    # 循环（★ 交给 launchd）
$PY hub/scripts/token_watch.py --watch --until-reset      # 等到额度恢复为止
```

### 3.4 阈值怎么配

| 阈值 | 默认 | 含义 |
|---|---|---|
| `--interval-threshold` | 80% | 5 小时窗口已用 ≥ 80% ⇒ 暂停 |
| `--weekly-threshold` | 90% | 7 天窗口已用 ≥ 90% ⇒ 暂停 |

编排器侧对应 `--token-threshold` / `--weekly-threshold`（默认值一致）。

**为什么是 80%？** 5 小时窗口是「先恢复」的那个，留 20% 余量给长任务的收尾。

---

## 四、任务编排（dev_orchestrator.py）

### 4.1 任务清单长什么样

`~/.dsh/state/aihub-dev-tasks.yaml`：

```yaml
tasks:
  - id: fix-login                 # 唯一标识
    title: 修复扫码登录            # 给人看
    goal: 登录中心扫码后拿不到 cookie   # 给 LM 看
    acceptance:                   # 验收标准（清单）
      - curl 登录中心返回 200
      - 截图显示 cookie 列表
    depends_on: []                # 依赖的其它任务 id
    runner: local                 # local | command | none
    prompt: "写一个 Python 函数解析 cookie 字符串"
    outputs:                      # 产出物（做完检查是否存在）
      - /Users/jiahu/AI-Hub/out/fix-login/result.md
    log: /Users/jiahu/AI-Hub/out/fix-login/run.log
    max_retries: 3
    retryable: true               # 可选，显式指定是否可重试
```

三种 runner：

| runner | 干什么 |
|---|---|
| `local` | 派给**本地 LM**（LM Studio，不限 token）——适合写函数、起草稿这类小活 |
| `command` | 跑一条 shell 命令 ——适合跑测试、跑构建 |
| `none` | 只登记状态，人工执行 |

### 4.2 状态机

```
pending ──► running ──┬──► done      （完成，不再重做）
                       ├──► failed    （失败，看 retryable 决定要不要重来）
                       ├──► blocked   （token 不够，等额度恢复后自动继续）
                       └──► skipped   （依赖没满足）
```

★ `blocked` 和 `failed` **不是一回事**：
- `blocked` = 环境没到位（额度），**等一下就能继续**
- `failed` = 任务本身有问题，**要人来看**

### 4.3 失败重试策略

| 类型 | 例子 | 会不会自动重试 |
|---|---|---|
| **可重试** | 网络错误、连接被拒、超时、限流(429/503)、本地 LM 没起来、空回复 | ✅ 会 |
| **不可重试** | 语法错误、ImportError、KeyError、验收不通过 | ❌ 不会 |

怎么判的：

1. 先看错误文本里的**不可重试特征**（优先）
2. 再看**可重试特征**
3. 都没有 ⇒ 看**退出码**（`7`=`curl 连不上`、`28`=`curl 超时`、`124`=`timeout 命令超时`…）
4. 都不匹配 ⇒ **不可重试**（保守：宁可让人来看一眼）

> ★ ★ ★ **为什么要有退出码兜底**：`curl -s` 会**吞掉**错误消息，
> ★ ★ ★ stderr 是空的，光看文本分不出「网络错」和「代码错」。★★ ★ ★
> ★ ★ ★ 退出码 7 = 连不上主机，是明确的网络信号。★ ★ ★

任务清单里可以写 `retryable: true/false` **显式覆盖**判定。

### 4.4 常用命令

```bash
$PY hub/scripts/dev_orchestrator.py status                    # 看进度（不改任何东西）
$PY hub/scripts/dev_orchestrator.py run                       # 跑（幂等，自动续跑）
$PY hub/scripts/dev_orchestrator.py run --task fix-login      # 只跑某个
$PY hub/scripts/dev_orchestrator.py run --task fix-login --force   # 强制重跑
$PY hub/scripts/dev_orchestrator.py pause                     # 暂停
$PY hub/scripts/dev_orchestrator.py resume                    # 恢复
```

---

## 五、本地 LM（简单任务不烧 token）

### 5.1 端点

```
OpenAI 兼容： http://127.0.0.1:1235/v1
chat:         http://127.0.0.1:1235/v1/chat/completions
models:       http://127.0.0.1:1235/v1/models
```

★ ★ ★ **端口是 1235，不是 1234** —— 1234 上没有监听。★ ★ ★
★ ★ ★ 已加载的模型里包含 `qwen4-35b-a3b-uncensored`（用户指定要用的那个）。★ ★ ★

### 5.2 ★★ 两个必踩的坑 ★★

**坑 1：`max_tokens` 太小 → 只出思考不出答案**

```python
# ★ 这样会拿到空回复 ★
{"max_tokens": 20}
# → content = ""，但 completion_tokens_details.reasoning_tokens = 20
#   ⇒ token 全被 reasoning 吃掉了，没剩给正式回答

# ★ 这样才对 ★
{"max_tokens": 4000}
```

脚本默认 `max_tokens=4000`、`temperature=0.1`、超时 300s。

**坑 2：空回复不能算成功**

脚本会检查 `content` 非空，为空就判失败（并提示调大 `max_tokens`）。
> ★ 本地模型幻觉率不低，**关键任务别只信它** —— 产物要人工过一遍。

### 5.3 实测速度

简单问答 **2.5 秒**返回 —— 比预想快很多，「简单任务派本地 LM」完全可行。

---

## 六、后台常驻（launchd）

不要占着终端前台。用 launchd 托管 `token_watch.py --watch`：

```bash
# plist 已生成在 hub/scripts/com.aihub.token-watch.plist
cp hub/scripts/com.aihub.token-watch.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.aihub.token-watch.plist
```

| 操作 | 命令 |
|---|---|
| 装上 | `launchctl load ~/Library/LaunchAgents/com.aihub.token-watch.plist` |
| 卸掉 | `launchctl unload ~/Library/LaunchAgents/com.aihub.token-watch.plist` |
| 看日志 | `tail -f ~/Library/Application Support/AI-Hub/logs/token-watch.log` |

★ 轮询间隔默认 600 秒（10 分钟）—— 只读接口，随便轮询也不烧 token。

---

## 七、常见故障排查

| 症状 | 原因 | 怎么办 |
|---|---|---|
| `★ 查询失败: 网络错误` | 网络抖了 / 接口挂了 | **不用管**，脚本不会崩，下轮自动重试；监控挂了**不挡**开发 |
| `接口报错 status_code=1016` | key 无效 | `cat "$HOME/Library/Application Support/AI-Hub/keys/MINIMAX_CN_API_KEY"` 看看 |
| `找不到 MiniMax API Key` | key 文件不在预期位置 | `--api-key` 显式传 |
| 任务一直是 `blocked` | 额度真的到顶了 | 等窗口重置（`status` 会显示还差多少秒），或调低阈值 |
| 任务一直是 `failed` | 代码/命令有问题 | 看 `aihub-dev-progress.json` 里的 `last_error` 和任务的 `log` 文件 |
| `Local LM 连不上 127.0.0.1:1235` | LM Studio 没开 / server 没起 | 打开 LM Studio → Developer → Start Server（端口设 **1235**） |
| `Local LM 返回空内容` | `max_tokens` 太小 | 调大（脚本默认 4000） |
| 本地模型不响应 | 模型没加载 | `curl http://127.0.0.1:1235/v1/models` 看列表 |
| 重跑把已完成的又做了一遍 | 用了 `--force`，或进度文件被删 | 去掉 `--force`；进度文件在 `~/.dsh/state/aihub-dev-progress.json` |

### 日志在哪

| 什么 | 哪 |
|---|---|
| token 监控日志 | `~/Library/Application Support/AI-Hub/logs/token-watch.log` |
| 编排器日志 | `~/.dsh/state/aihub-dev-out/<任务id>.log`（清单里 `log` 字段指定） |
| 任务状态 | `~/.dsh/state/aihub-dev-progress.json` |
| 额度快照 | `~/.dsh/state/aihub-dev-guard.json` |

---

## 八、需要用户配合的事

1. **MiniMax 订阅 Key**：要 `MINIMAX_CN_API_KEY`（国内版）。
   本机已有：`~/Library/Application Support/AI-Hub/keys/MINIMAX_CN_API_KEY` ✅
2. **LM Studio 常开**且 Developer Server 跑在 **1235** 端口 ✅（已验证）
3. **守护进程常驻**：把 `com.aihub.token-watch.plist` 装进 `~/Library/LaunchAgents/`
   （**这一步需要用户自己执行**，脚本不擅自改用户的 launchd）
4. **任务清单要人填**：守护脚本只负责「按清单跑 + 断点续跑」，
   **写什么任务、验收标准是什么，得人来定**。

---

## 九、实测记录（2026-12-10）

| 项 | 结果 |
|---|---|
| MiniMax 用量接口 | ✅ HTTP 200，字段与文档一致 |
| 本地 LM `qwen4-35b-a3b-uncensored` | ✅ 已加载，2.5s 返回 |
| token 状态文件生成 | ✅ `~/.dsh/state/aihub-dev-guard.json` |
| 任务跑通（local + command） | ✅ 都 done |
| 断点续跑 | ✅ 重跑跳过已完成的 |
| token 不足 → blocked | ✅ 任务不执行，标记 blocked |
| 额度恢复 → 自动继续 | ✅ 同一任务变 done |
| 失败分类（网络 vs 代码） | ✅ 正确区分 |
| 暂停标记 | ✅ 生效 |
| 依赖未满足 → skipped | ✅ |
| 查不到官方接口的情况 | 不适用 —— **官方接口确实存在且可用** |
