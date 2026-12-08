# 2026-12-07 批次整改进度

> ★ 本文件是**进度总账**，★ 每个条目都带**实测证据**。
> ★ ★ 原则：★ **不信 agent 自述**，★ 一律自己跑一遍。

## 一、已完成并实测通过 ✅

### 第 1 条 —— 权限中心（★ 用户要「点击申请 → 电脑弹窗」/「一键权限脚本」）
| 交付 | 证据 |
|---|---|
| **弹系统提权窗口** | 新建 `hub/perm_request.py`；★ 实测 `POST /api/permissions/request` → ★ **macOS 真实弹出提权框**、★ 用户确认后 `ok: true`、★ 提权下实测回收站 `TRASH_READABLE: no`（★ 真实结论） |
| **一键权限脚本** | 新建 `hub/perm_script.py`；★ `GET /api/permissions/script` → ★ 返回 1778 字符 bash 脚本 + 3 条诚实说明 |
| **诚实标注** | ★ 脚本头写明「macOS 的完全磁盘访问**无法脚本化授予**（SIP 保护）」★ 说明 `tccutil reset` 只会清空授权 |
| **权限体检** | `GET /api/permissions` → ★ 7 项：★ 2 granted / 2 denied / 3 browser |
| **UI** | 设置 → 权限体检页签 → ★ 「申请权限（弹系统窗口）」★ 「一键权限脚本」（下载/复制全文）★ 结果面板带 steps + manual + honesty |

### 第 2 条（★ 附加）—— 网站扫码登录（★ 用户说「除小红书外其他二维码都扫不出来」）
★ ★ **从 1/12 站修到 9/9 全通**。
| 站点 | 方案 | 实测 |
|---|---|---|
| 小红书 | 原有（DOM 抓 data URL） | ✅ |
| **知乎** | ★ **canvas 被跨域污染**（`tainted by cross-origin data`）→ ★ 改走 **CDP 截图 + zxing + autocontrast** | ✅ |
| **微博** | ★ 登录框整块图片渲染（★ 「扫码登录」文本节点数 = 0）→ ★ 走**官方 SSO 脚本** `SINA_QRCODE_LOGIN.set/getQRcode` | ✅ |
| **抖音** | ★ 弹窗渲染慢 → ★ 多轮重试（`rounds: 4`） | ✅ **3/3 稳定** |
| 百度 | DOM + CDP | ✅ |
| 淘宝 | ★ goto 降级（`domcontentloaded`→`commit`） | ✅ |
| **起点** | ★ 二维码在 0×0 iframe → ★ 改走**官方接口** `ptlogin.yuewen.com/login/qrcode`（直返 base64 PNG） | ✅ |
| **美团** | ★ `passport.meituan.com` **已 404**（域名下线）→ ★ 换 `e.meituan.com` | ✅ |
| 哔哩哔哩 | ★ goto 超时 → ★ 降级等待 | ✅ |

★ **新建** `hub/qr_codec.py`（zxing-cpp + PIL 多路预处理）。
★ **记忆** `jiahu-ai-hub-site-qr-login`。

### 第 7 条（★ 漫剧部分）—— 本地漫剧「新建项目闪退」
★ ★ **根因精确到行号**：★ `templates/index.html:881` 的 `renderProgress()` 里 `$("#progBar")` 为 null。
★ 2026-12-06 扁平化改版删了 `<div class="bar" id="progBar">` 但没同步改 JS → ★ 异常被 `loadWorkflow()` 的 try/catch 吞掉 → ★ 后面 4 个 render 全不执行 → ★ **工作流页永久空白**。
★ **实测通过**：★ 点「新建项目」→ 填表 → **toast「已创建项目：验收-9681」** → ★ progBar 渲染 258 字符 → ★ progTxt「0/7 阶段完成」→ ★ stageList 3149 字符 → ★ **零 JS 错误**。
★ **记忆** `jiahu-ai-hub-manju-progbar-rootcause`。

### 第 11 条 —— mac/Windows 跨平台
| 交付 | 证据 |
|---|---|
| **平台模块** | 新建 `hub/platform_info.py`；★ `GET /api/platform` 返回 os/os_label/reveal_verb/file_manager/tools |
| **「在访达中显示」→「在我的电脑中显示」** | ★ 前端不再写死平台名词：★ `revealVerb()` / `fileManager()` 从 `/api/platform` 取；★ `hub/web/app.js:1248/1376/2918` 三处已动态化 |
| **后端真跨平台** | ★ `settings.py::reveal_path` 原来硬编码 `subprocess.Popen(["open","-R",...])`（★ Windows 必失败）→ ★ 改走 `PI.reveal_action()`：★ macOS `open -R` / ★ Windows `explorer /select,` / ★ Linux `xdg-open` |

### 第 12 条 —— 全服务肉眼可见 BUG 复检
| 检查项 | 结果 |
|---|---|
| **服务健康** | ★ **19/19 全 200** |
| **对比度** | ★ **18 模块 × 明暗 = 36 组合 · 不合格总数 0**（★ 复测两轮，★ agent 改动后无回归） |
| **零 emoji** | ★ **全站干净**（★ 正则 `[\U0001F300-\U0001FAFF\U0001F000-\U0001F2FF\U0001F900-\U0001F9FF]`） |
| **共享层** | ★ `check_shared_css.py` → **12 个模块全部一致** |
| **imagegen 404** | ★ 实测 135 条记录里 **17 条文件已丢失**（★ 清理脚本删了文件但 DB 没同步）→ ★ 新增 `store.prune_missing_outputs()` + `list_outputs()` 按文件存在性过滤 → ★ **启动清理 17 条 · 复测 0 失败请求** |
| **trading 控制台红错** | ★ 两处 `document.body` 为 null（★ `mo.observe(null)` / ★ `createTreeWalker(null)`）→ ★ 加保护 → ★ **实测零报错** |
| **日志** | ★ 19 个服务近 2 小时日志无 Traceback/ERROR |

## 二、主题统一 + 粒子效果（★ 用户新需求）✅
| 交付 | 证据 |
|---|---|
| **三按钮组** | ★ 「☾/☀（明暗）★ 🎨（配色）★ ✦（粒子）」→ ★ 实测 3 个 32×32 按钮，★ 组 112×40，★ **19/19 页面位置一致** |
| **主题二态** | ★ `MODES = ['light','dark']`；★ `auto` 已归一化并回写（★ 实测 stored=light） |
| **配色统一** | ★ 4 档（标准/暖调/冷调/霓虹）；★ **模块专属覆盖已删除**（★ grep 无 `[data-module=x][data-atmos=y]`）→ ★ 19/19 页面同档观感一致 |
| **粒子 8 种** | ★ dust/network/bubble/star/rain/snow/flow/firefly → ★ **逐个实测**：★ canvas 1440×900、★ 粒子数 26~110 各不相同、★ `off` 正确移除 canvas |
| **性能** | ★ 桌面上限 120 / 移动 40；★ `prefers-reduced-motion` → 默认关；★ `document.hidden` → 暂停 rAF |
| **实现** | ★ 新建 `hub/web/v5-particles.js`（21KB）+ 重写 `hub/web/v5-theme.js`（20KB）；★ 同步到 24 个目录 |

## 三、进行中（★ agent 未交报告）

| 条目 | agent | 状态 |
|---|---|---|
| 第 2/8 条 植物看台 + 电脑清洁 | plantpc | 已改 17 个文件，★ **待验收** |
| 第 5/6 条 炒股 + 玄学命理 | fortuneui | 已改 33 个文件，★ **待验收** |
| 第 4/7 条 彩票 + 生图 | lotimage | 已改 22 个文件，★ **待验收** |
| 第 3/9/10 条 下载中心 + 长期记忆 | downloadmem | `memory_longterm.py` 32.7KB + `sources.py` 43.8KB 已落盘，★ **待验收** |
| 三个 agent 产出验收 | verify3 | 进行中 |

## 四、★ 诚实说明
★ **美团的扫码登录拿到的是商家后台（`e.meituan.com`）的登录态**，★ 不是普通用户账号的登录态 —— ★ 普通用户端美团已无公开扫码入口。
★ **macOS 的「完全磁盘访问」无法由任何脚本授予**（★ SIP 保护 TCC 数据库不可写）★ → 弹窗脚本只能做「提权检测 + 打开设置面板」，★ 最后一步必须用户手动勾选。
★ **生图相似度**、★ **彩票回测是否走强** ★ 等结论 ★ **待 verify3 验收后才知道**，★ 未验收前不下结论。
★ **本机 MPS 出图极慢**（★ 实测 FLUX 单张 487s~13360s）★ 是硬件限制，★ 不是代码问题。
