"""
📦 整机迁移包服务（Migration Bundle）

一个 zip 装下「老虎炒股」的全部家当，方便复制粘贴走：

    老虎炒股_迁移包_YYYYMMDD_HHMMSS.zip
    ├── README.md                 迁移说明（先看这个）
    ├── 使用说明.txt               APP 内置说明副本
    ├── 资料/
    │   ├── 需求清单.md            全部需求项 + 验收口径
    │   ├── 需求清单.json          机器可读
    │   ├── API清单.md             全部接口路径/方法/参数
    │   ├── API规格.json          OpenAPI 原始规格
    │   └── 使用手册.md            怎么用/怎么迁移/常见问题
    ├── 数据/
    │   ├── ai_trader.db           自选股/持仓/委托/研判记录
    │   ├── symbols_snapshot.json  股票符号表快照
    │   ├── industry_snapshot.json 行业映射快照
    │   └── dongtong/*.md          董通日报
    ├── 配置/
    │   ├── 配置模板.env           可复制的环境配置（密钥已脱敏）
    │   └── 运行时信息.json        版本/端口/引擎状态
    └── 导出/
        ├── 自选股.csv
        ├── 交易记录.csv
        └── 全量备份.json

设计原则：
    - 数据库用 SQLite 原生 backup API 复制（保证一致性，不锁库）
    - 密钥一律脱敏（不把 API Key 打进包里）
    - 全部文本用 UTF-8，CSV 带 BOM（Excel 打开不乱码）
"""

import io
import json
import os
import shutil
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.paths import data_dir
from app.services.requirements_service import APP_VERSION, REQUIREMENTS, grouped, stats

# ==================== 文案 ====================
_README = """# 🐯 老虎炒股 · 整机迁移包

本包包含 APP 的**全部数据与资料**，用于换机器 / 备份 / 交接。

- 导出时间：{exported_at}
- APP 版本：v{version}
- 数据条目：{counts}

## 📦 包内结构

```
资料/     需求清单 + API 清单 + OpenAPI 规格 + 使用手册   ← 看这一份就懂全部功能
数据/     数据库 + 符号表快照 + 行业快照 + 董通日报
配置/     环境配置模板（密钥已脱敏）+ 运行时信息
导出/     自选股 CSV / 交易记录 CSV / 全量备份 JSON（方便直接看）
```

## 🔁 迁移步骤（换新机器）

**方式 A：直接拷贝 APP（最简单）**

1. 把 `老虎炒股.app` 整个拷到新机器的「应用程序」文件夹
2. 双击启动 —— 首次运行会自动释放内置快照与董通日报
3. 想带上历史数据：把旧机器的 `~/Library/Application Support/老虎炒股/` 整个拷到新机器同名位置

**方式 B：用本迁移包还原数据**

1. 把本 zip 解压
2. 新机器装好 APP 并启动一次（生成数据目录）
3. 退出 APP
4. 把 `数据/ai_trader.db` 覆盖到 `~/Library/Application Support/老虎炒股/ai_trader.db`
5. 把 `数据/dongtong/` 里的日报拷到 `~/Library/Application Support/老虎炒股/dongtong/`
6. 重新启动 APP

**方式 C：只恢复数据（JSON 方式，跨版本更稳）**

1. 解压后取 `导出/全量备份.json`
2. 新机器上用「导出中心 → 全量备份」对应逻辑导入

## ⚠️ 密钥说明

`配置/配置模板.env` 中所有 API Key 已被**脱敏**（形如 `sk-cp-***`）。
换机器后如需启用 AI 研判，请在本机重新填入真实 Key
（编辑 `~/Library/Application Support/老虎炒股/.env`，或启动前用环境变量覆盖）。

## 📌 数据位置

macOS：`~/Library/Application Support/老虎炒股/`
Windows：`%APPDATA%/老虎炒股/`

---

🐯 老虎炒股 · 本地运行，数据不上传
⚠️ 所有分析结论由 AI 辅助生成，仅供研究参考，不构成投资建议
"""

_MANUAL = """# 📖 老虎炒股 · 使用手册

## 一、六个工作台

| 工作台 | 干什么 | 核心动作 |
|---|---|---|
| 🎯 **驾驶舱** | 全局总览 | 看大盘、持仓盈亏、自选股行情速览 |
| ⭐ **自选股** | 我的股票池 | 搜索添加（A股/港股）、自动打行业标签 |
| 🔬 **分析室** | 技术面 | K线、46项指标、支撑阻力、形态背离、七维评分 |
| 📊 **深度研判** | 基本面 | 九维评分、多方法估值、公司新闻、产业链 |
| 💹 **交易台** | 模拟操盘 | 持仓/委托/风控，港股支持碎股 |
| 🕰 **历史推演** | 情景分析 | 16类情景×概率×产业链传导 |
| 📚 **文档中心** | 全部资料 | 需求清单 + API 清单 + 迁移说明 |

## 二、搜索怎么用（零等待）

直接在自选股页输入框敲：

- **代码**：`600519` / `00700` / `700`
- **名称**：`贵州茅台` / `minimax` / `tesla`（**不区分大小写**）
- **拼音**：`gzmt` / `700`

匹配走本地索引，通常 **1–6 毫秒**出结果，不需要等。

## 三、行情与财报数据从哪来

| 数据 | 来源 | 说明 |
|---|---|---|
| 实时行情 | 新浪 `hq.sinajs.cn` | A股/港股/美股 |
| K线(前复权) | AKShare(A股) / 腾讯(港股) | |
| 港股财报三表 | 东方财富 `stock_financial_hk_report_em` | 资产负债表/利润表/现金流量表 |
| 港股财务指标 | 东方财富 36指标×9期 | ROE/ROIC/杜邦 |
| 个股新闻 | 东方财富搜索接口 | |
| 董通日报 | 本机内置 | 5 期，随包携带 |
| 行业分类 | 东方财富 `f100` | 自动打标 |

## 四、AI 研判怎么工作

**三个模型，各司其职**（`LLM_ROUTING_MODE` 决定路由）：

| 模型 | 底层 | 用途 |
|---|---|---|
| **本地模型** | LM Studio / Ollama / vLLM（OpenAI 兼容） | 快速筛选、盘中推演、离线可用 |
| **在线模型 1** | MiniMax M3.1-Flash | 深度研报、复杂推演（额度更省） |
| **在线模型 2** | MiniMax M3 | 深度研报、复杂推演（质量更高） |

两个在线模型是**独立通道**（各带各的 API Key）：
- 各自探活、分别显示状态，单个额度耗尽不影响另一个
- 引擎池按顺序轮转消耗额度，某个 Key 报额度错误会自动禁用并切下一个
- **本地模型需先启动 LM Studio 并在 GUI 里开启 Local Server**（新版 lms CLI 需先加载模型才能起服务）

**路由模式**：
- `auto`（推荐）：按任务类型自动选，本地优先 / 深度研判走在线
- `local`：只用本地模型（完全离线）
- `cloud`：只用在线模型

**配置格式**（`.env`）：
```
MINIMAX_ENGINES=MiniMax-M3.1-Flash:sk-cp-xxx,MiniMax-M3:sk-cp-yyy
#             ↑ 在线模型 1 的模型与 Key      ↑ 在线模型 2 的模型与 Key
```
顺序即槽位顺序：第一个是「在线模型 1」，第二个是「在线模型 2」。

## 五、风控参数（可在配置里改）

| 参数 | 默认 | 含义 |
|---|---|---|
| 单只最大仓位 | 20% | 超过拦截 |
| 日内最大亏损 | 10% | 熔断 |
| 总仓位上限 | 80% | 超过拦截 |
| 单行业最大占比 | 40% | 行业集中度告警（分散幻觉） |
| 佣金费率 | 万2.5 | 双边 |
| 印花税 | 千0.5 | 卖出单向 |

**行业集中度**为什么重要：10 只股票看起来分散，但如果 8 只都是同一个行业
（白酒/银行/半导体），本质是一笔押注 —— 行业系统性下跌时会一起亏。
单股 20% 上限挡不住这种情况。交易台顶部「仓位风控」面板会实时显示。



## 五之二、深度研判的缓存机制
- 研判结果缓存 **30 分钟**，同一只票重复研判**秒回**（不消耗 AI 额度）
- 缓存键含「最新K线日期 + 收盘价」→ **盘中价格变了会自动失效重算**，不会给过期结论
- 命中缓存时横幅显示「⚡ 缓存 · Ns 前」，通知也会提示未消耗额度
- 想强制重算：研判接口加 `?no_cache=true`，或点「清空研判缓存」
- 研判全程 8 个阶段实时进度：拉行情 → 算指标 → 读财报 → 九维评分 → 扫风险 → 汇新闻 → AI 推理 → 出报告

## 五之三、录入已持仓（真实账户）

真实账户的持仓是**买之前就有的**，成本与股数都是既成事实，
不能靠"模拟下单 → 成交"来产生。交易台顶部有「📥 录入已持仓」：

| 字段 | 说明 |
|---|---|
| 代码 | 港股可写 `00700` / `00700.HK` / `hk00700`，自动归一化 |
| 股数 | 固定值，不随模拟交易变动 |
| 成本价 | 按「成本币种」填 |
| 成本币种 | `CNY` 人民币（默认）/ `HKD` 港币 |

**批量粘贴**：每行 `代码,股数,成本价[,币种]`
```
00700.HK,100,384.0524
600519.SH,200,1450
03690.HK,500,88,HKD
```

### ★ 港股成本为什么用人民币

券商 App 显示的港股成本是**人民币**口径（如腾讯 396.2 港币 ≈ 335.0861 人民币），
但行情是港币 → 必须换算才能算盈亏。

- 录入时按实时汇率折算，并把汇率**锁定**进 `cost_fx_rate`
- 锁定后汇率波动**不会改写你的历史成本**（否则会看到"昨天赚今天亏"的假象）
- 成本用锁定汇率、现价用实时汇率 —— 与券商 App 完全一致
- 内部所有口径统一人民币：成本/现价/市值/盈亏/手续费/现金扣减

持仓表同时显示两种口径：`384.0524` / `451.4843 港币`。

## 五之四、双账户：实仓 vs 虚拟仓（v3.4）

系统把账户分成两个**完全独立**的视图：

| | 💭 虚拟账户 | 💰 实际账户 |
|---|---|---|
| 持仓来源 | 模拟交易产生 | 你手工「录入已持仓」 |
| 现金 | 初始 100 万，可设置、**可一键重置** | 你填真实券商账户的可用资金 |
| 作用 | 练手、验证策略 | 看真钱 |

**为什么必须分开**：虚拟盘的浮盈是「纸上」的，跟你真实账户的钱没关系。
混在一起看会误导 —— 纸上赚 10% 但实盘亏钱时，一个大数字会让人误判真实收益。

- 驾驶舱顶部：两张并排卡片（绿框=实仓，蓝框=虚拟）
- 交易台：分段 Tab 切换「💰 实仓 / 💭 虚拟仓」
- 虚拟账户重置只影响虚拟仓，实仓纹丝不动

## 五之五、LLM 引擎设置（v3.4）

文档中心 → 分区选「🤖 LLM 引擎设置」→ 点「➕ 录入新模型」。

可接入任意 **OpenAI 兼容** 服务（DeepSeek / Kimi / 通义 / 智谱 / OpenAI…）、
**本地 Ollama**、**Anthropic Claude**。填四项即可：

| 字段 | 说明 |
|---|---|
| 名称 | 显示名，如「我的DeepSeek」 |
| 模型名 | 如 `deepseek-chat` / `qwen3:8b` |
| 协议 | `openai` / `ollama` / `anthropic` |
| 接口地址 | 如 `https://api.deepseek.com/v1` |

Key 脱敏保存与展示。点「🔌 探活」会真实调接口，并列出该服务可用的模型清单。

## 五之六、实仓操作建议与情景推演（v3.6.2）

### 实仓的操作参考
交易台「💰 实仓」表现在有 **12 列**，除持仓数字外还给每只股票：
| 列 | 含义 |
|---|---|
| 技术分 | 7 维加权总分（0-100）+ 等级 |
| 目标价区间 | 支撑位 ~ 压力位（60 日关键位） |
| 止损位 | 现价 - 2×ATR（跌破就走） |
| 操作建议 | 建仓/持有/观望/减仓 + 最强维度 |

**点表头可排序**（标的/成本/现价/市值/盈亏/比例/技术分/目标/止损）—— 排序是「观察」的方式：
按技术分降序 = 技术面最强的排前面；按浮亏降序 = 亏得最多的排前面。

### 历史推演：先选情景，再推演
1. 进「历史推演」页 → 自动先算 **16 类情景概率**（基于新闻）
2. **点任意情景选中**（概率低的也能选，比如 0.9% 的「流动性危机」）
3. 点「🚀 开始推演」→ 推演就按你选的那一类情景来
4. 结果区顶部会显示「**本次推演使用的情景**」，确认没跑偏

「⚡ 快速推演」默认勾选 —— 跳过 AI 推理，几秒出结果；想看完整 AI 分析就取消勾选。

---

## 五之七、不同情景的推演结果为什么不同（v3.6.3）

### 以前为什么会「趋同」
同一只票、同一段历史，**量化指标是固定的**（区间涨跌、最高最低、回撤都一模一样）。
而提示词里只给了一张「情景概率列表」，没有任何东西要求 AI **按不同情景换判断口径**
→ 每次都写成同一套「区间复盘 + 通用纪律」。

### 现在怎么改的
| 改动 | 效果 |
|---|---|
| 选中的情景**排第一**且一定进提示词 | 原来只给 top5，你选中的常被漏掉 |
| 每个情景一段**专属推演指令**（16 条） | 强制 AI 按该情景特有的口径分析 |
| 每个情景一套**预期与纪律** | 预期收益 / 容忍回撤 / 仓位上限 / 重点指标 —— 数字层面就不同 |

结果区会显示这四个数字。比如同一只茅台同一区间：
- **流动性危机**：预期 -30%~-12%、容忍回撤 30%、仓位上限 8%
- **消费刺激**：预期 +10%~+30%、容忍回撤 16%、仓位上限 20%
- **AI 算力链**：预期 +10%~+40%、容忍回撤 28%、仓位上限 18%

### 推演结果紧跟按钮
「开始推演」按钮和推演结果在**同一张卡片**里，推演完自动滚动到按钮位置，
结果就在按钮正下方 —— 不用再翻到页面最底。

---

## 六、常见问题

**Q：双击没反应？**
A：首次启动要解包运行时，约 10–30 秒。看「活动监视器」里有没有「老虎炒股」进程。
若端口被占会自动顺延（8971 起），日志在 `~/Library/Application Support/老虎炒股/logs/`。

**Q：搜不到某只港股？**
A：先试代码（如 `00700`）；再试名称（不区分大小写）。
仍搜不到说明本地符号表缺它，会自动走腾讯兜底。

**Q：深度研判很慢？**
A：在线引擎排队时可达 2 分钟。可切本地引擎或用 `local` 模式。

**Q：数据存在哪？**
A：`~/Library/Application Support/老虎炒股/`，整个目录拷走即可迁移。

---

⚠️ 本软件输出的一切分析结论均由 AI 辅助生成，**仅供参考，不构成投资建议**。
"""

_DEFAULT_ENV_TEMPLATE = """# ============================================================
# 老虎炒股 · 环境配置模板
# 复制为 .env 后按实际修改
# 放置位置（任选其一）：
#   ~/Library/Application Support/老虎炒股/.env          ← 打包版推荐
#   <项目>/backend/.env                                ← 开发版
# ============================================================

# ---------- 应用 ----------
APP_NAME=AI-Trader Pro
DEBUG=False
API_PREFIX=/api/v1

# ---------- 数据库 ----------
DATABASE_URL=sqlite+aiosqlite:///./ai_trader.db

# ---------- 单用户模式（个人自用，免登录） ----------
LOCAL_SINGLE_USER_MODE=True
LOCAL_DEFAULT_USERNAME=tiger
DEFAULT_SIMULATED_CAPITAL=1000000

# ---------- 本地引擎：LM Studio / Ollama / vLLM ----------
# 方式一（OpenAI 兼容协议，推荐）：
LOCAL_LLM_PROVIDER=openai_compatible
LOCAL_LLM_BASE_URL=http://127.0.0.1:1235/v1
LOCAL_LLM_MODEL=qwen3.6-35b
LOCAL_LLM_API_KEY=sk-local
# 方式二（Ollama 原生）：
# LOCAL_LLM_PROVIDER=ollama
# OLLAMA_BASE_URL=http://localhost:11434
# LOCAL_MODEL_NAME=qwen3.6:35b
LOCAL_MODEL_ENABLED=True
LOCAL_TIMEOUT=240

# ---------- 在线引擎：MiniMax ----------
# ★ 两个在线模型 = 两个独立通道（各带各的 Key），顺序即槽位顺序：
#   第 1 个 → 「在线模型 1」，第 2 个 → 「在线模型 2」
#   格式：模型:Key[,模型:Key...]
# 获取地址：https://platform.minimaxi.com
MINIMAX_ENGINES=
MINIMAX_API_URL=https://api.minimaxi.com/v1/chat/completions
MINIMAX_MODEL=MiniMax-M3
CLOUD_TIMEOUT=120

# ---------- 路由策略 ----------
# auto = 本地优先失败降级在线 | local = 仅本地 | cloud = 仅在线
LLM_ROUTING_MODE=auto

# ---------- 行情数据源 ----------
MARKET_DATA_SOURCE=sina
QUOTE_CACHE_TTL=5

# ---------- 风控参数 ----------
DEFAULT_MAX_POSITION_RATIO=0.2
MAX_DAILY_LOSS_RATIO=0.1
MAX_TOTAL_EXPOSURE=0.8
COMMISSION_RATE=0.00025
STAMP_TAX_RATE=0.0005
"""

_USAGE_TXT = """🐯 老虎炒股 · 使用说明
================================

双击「老虎炒股」图标即可启动。

首次启动会：
  1. 在 ~/Library/Application Support/老虎炒股/ 建立数据目录
  2. 释放内置的董通日报与符号表快照
  3. 启动本地服务（端口 8971 起，被占用会自动顺延）
  4. 自动打开浏览器界面

若浏览器没有自动打开，请手动访问：
  http://127.0.0.1:8971/

数据位置：
  ~/Library/Application Support/老虎炒股/
    ai_trader.db           自选股 / 持仓 / 委托 / 推演记录
    symbols_snapshot.json  股票符号表快照
    industry_snapshot.json 行业映射快照
    dongtong/              董通日报
    logs/                  运行日志
    exports/               导出文件

数据迁移：把上面整个目录拷走即可。

卸载：删除 /Applications/老虎炒股.app 与上述数据目录。

说明：
  · 本应用完全本地运行，不上传任何数据
  · 行情与财报来自公开数据源（新浪 / 东方财富 / 腾讯）
  · 三个模型：本地模型（LM Studio）+ 在线模型 1 / 在线模型 2（MiniMax 双通道）
  · 本地模型需先启动 LM Studio 并开启 Local Server
  · 输出的分析结论仅供参考，不构成投资建议
"""


# ==================== 工具 ====================
def _mask_secret(v: Optional[str]) -> str:
    """脱敏：保留头尾，中间用 ***"""
    if not v:
        return ""
    s = str(v).strip()
    if len(s) <= 10:
        return "***"
    return f"{s[:6]}***{s[-4:]}"


# 只有这些键名才按密钥处理 —— 不能用「含 TOKEN/KEY 就脱敏」的粗暴规则，
# 否则 ACCESS_TOKEN_EXPIRE_MINUTES 这类普通配置会被写成 ***，
# pydantic 读成 int 失败 → APP 启动即崩（v3.0 首次验收踩到）。
_SECRET_KEY_EXACT = {
    "secret_key",
    "api_key",
    "apikey",
    "local_llm_api_key",
    "minimax_api_key",
    "access_key",
    "access_key_id",
    "access_key_secret",
    "password",
    "passwd",
    "token",
    "auth_token",
}


def _is_secret_key(key: str) -> bool:
    """判断某配置项是否为需要脱敏的密钥"""
    k = key.strip().lower()
    if k in _SECRET_KEY_EXACT:
        return True
    # 形如 XXX_API_KEY / XXX_SECRET / XXX_PASSWORD 的复合名
    if k.endswith(("_api_key", "_secret", "_password", "_access_key", "_token")):
        return True
    return False


def _mask_env_text(text: str) -> str:
    """对 .env 文本做逐行脱敏（只动真密钥，不动数值型配置）"""
    out_lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            out_lines.append(line)
            continue
        if "=" not in line:
            out_lines.append(line)
            continue
        k, _, v = line.partition("=")
        v = v.strip()

        # ★ 复合格式：MINIMAX_ENGINES=模型:key,模型:key
        #   不能整体当普通值处理，否则真实 Key 会原样打进迁移包。
        if k.strip().upper() == "MINIMAX_ENGINES" and v:
            masked_parts = []
            for part in v.split(","):
                part = part.strip()
                if not part:
                    continue
                if ":" in part:
                    model, _, key = part.partition(":")
                    masked_parts.append(f"{model}:{_mask_secret(key)}")
                else:
                    masked_parts.append(_mask_secret(part))
            out_lines.append(f"{k.strip()}={','.join(masked_parts)}")
            continue

        # 值长得像 sk- 开头的一律按密钥处理（不看键名，防止漏网）
        looks_like_key = v.startswith("sk-") or v.startswith("sk_")
        if v and (_is_secret_key(k) or looks_like_key):
            out_lines.append(f"{k.strip()}={_mask_secret(v)}")
        else:
            out_lines.append(f"{k.strip()}={v}")
    return "\n".join(out_lines)


def _req_md() -> str:
    """需求清单 → Markdown"""
    s = stats()
    lines = [
        "# 📋 老虎炒股 · 需求项全清单",
        "",
        f"- 版本：v{s['app_version']}",
        f"- 需求项总数：**{s['total']}** 项，覆盖 **{s['modules']}** 个模块",
        "",
    ]
    for g in grouped():
        lines.append(f"## {g['module']}（{g['count']} 项）")
        lines.append("")
        for it in g["items"]:
            tag = f" · 修复于 v{it['fixed']}" if it.get("fixed") else ""
            lines.append(f"### `{it['id']}` {it['title']}")
            lines.append("")
            lines.append(f"**需求**：{it['detail']}")
            lines.append("")
            lines.append(f"**验收口径**：{it['accept']}")
            lines.append("")
            lines.append(f"> 引入版本 v{it['since']}{tag}")
            lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("🐯 老虎炒股 · 本地运行，数据不上传")
    lines.append("")
    lines.append("⚠️ 所有分析结论由 AI 辅助生成，仅供研究参考，不构成投资建议")
    return "\n".join(lines)


def _routes_md(routes: List[Dict[str, Any]], by_tag: Dict[str, int]) -> str:
    """API 路由清单 → Markdown"""
    lines = [
        "# 🔌 老虎炒股 · API 清单",
        "",
        f"接口总数：**{len(routes)}** 个",
        "",
        "| 模块 | 接口数 |",
        "|---|---|",
    ]
    for tag, n in sorted(by_tag.items(), key=lambda kv: -kv[1]):
        lines.append(f"| {tag} | {n} |")
    lines.append("")

    current = None
    for r in routes:
        if r["tag"] != current:
            current = r["tag"]
            lines.append("")
            lines.append(f"## {current}")
            lines.append("")
            lines.append("| 方法 | 路径 | 说明 |")
            lines.append("|---|---|---|")
        lines.append(f"| `{r['method']}` | `{r['path']}` | {r['summary'] or r['description'][:40]} |")
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("Swagger 在线文档：启动 APP 后访问 `/docs`")
    lines.append("")
    lines.append("原始 OpenAPI 规格：`资料/API规格.json`")
    return "\n".join(lines)


# ==================== 数据打包 ====================
def _user_data_dir() -> Path:
    """用户数据目录（打包模式用），不存在则返回不存在的空路径"""
    p = Path.home() / "Library" / "Application Support" / "老虎炒股"
    return p


def _resolve_db_path() -> Path:
    """
    定位真实的 SQLite 数据库文件

    注意：开发模式下 .env 里 DATABASE_URL 可能是 `sqlite+aiosqlite:///./ai_trader.db`
    （相对当前工作目录），而 data_dir() 指向 backend/data —— 两者并不一致。
    所以这里优先从 settings.DATABASE_URL 解析绝对路径，兜底用 data_dir()。
    """
    from app.core.config import settings

    url = settings.DATABASE_URL or ""
    if url.startswith("sqlite"):
        raw = url.split("///", 1)[-1]
        if raw and raw not in (":memory:",):
            p = Path(raw)
            if not p.is_absolute():
                p = Path.cwd() / raw
            if p.exists():
                return p.resolve()
    p = data_dir() / "ai_trader.db"
    if p.exists():
        return p.resolve()
    return p


def _copy_db_to_zip(zipf: zipfile.ZipFile, src: Path, arcname: str) -> bool:
    """
    用 SQLite 原生 backup API 复制数据库到 zip
    （保证一致性快照，不锁库、不受 WAL 未合并影响）
    """
    if not src.exists():
        return False
    try:
        import sqlite3

        tmp = Path(os.environ.get("TMPDIR", "/tmp")) / f"tq_mig_{os.getpid()}.db"
        try:
            src_db = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
            dst_db = sqlite3.connect(str(tmp))
            with dst_db:
                src_db.backup(dst_db)
            dst_db.close()
            src_db.close()
            zipf.write(tmp, arcname)
            return True
        finally:
            try:
                tmp.unlink()
            except Exception:
                pass
    except Exception as e:
        print(f"[Migration] 数据库复制失败：{e}")
        # 退路：直接写文件
        try:
            zipf.write(src, arcname)
            return True
        except Exception:
            return False


def _add_bytes(zipf: zipfile.ZipFile, arcname: str, data: bytes) -> None:
    zipf.writestr(arcname, data)


def _add_text(zipf: zipfile.ZipFile, arcname: str, text: str) -> None:
    zipf.writestr(arcname, text.encode("utf-8"))


# ==================== 主入口 ====================
async def build_migration_bundle(
    db: AsyncSession,
    user_id: int,
    routes: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    构建整机迁移包

    Returns: {"filename":..., "content_type":..., "content": bytes}
    """
    from app.core.config import settings
    from app.services.export_service import (
        _collect_orders,
        _collect_positions,
        _collect_watchlist,
    )

    data = data_dir()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    # ---------- 采集业务数据（用于「导出/」目录的明文副本） ----------
    watch = await _collect_watchlist(db, user_id)
    pos = await _collect_positions(db, user_id)
    orders = await _collect_orders(db, user_id)

    # ---------- 路由清单 ----------
    if routes is None:
        try:
            from main import app as fastapi_app

            spec = fastapi_app.openapi()
            from app.api.v1.meta import _extract_routes

            routes = _extract_routes(spec)
        except Exception:
            routes = []
    by_tag: Dict[str, int] = {}
    for r in routes:
        by_tag[r["tag"]] = by_tag.get(r["tag"], 0) + 1

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zipf:
        # ---------- README ----------
        _add_text(zipf, "README.md", _README.format(
            exported_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            version=APP_VERSION,
            counts=(f"自选股 {len(watch)} 只 / 持仓 {len(pos)} 笔 / "
                    f"委托 {len(orders)} 笔"),
        ))

        # ---------- 资料 ----------
        _add_text(zipf, "资料/需求清单.md", _req_md())
        _add_text(zipf, "资料/需求清单.json", json.dumps(
            {"stats": stats(), "groups": grouped(), "flat": REQUIREMENTS},
            ensure_ascii=False, indent=2))
        _add_text(zipf, "资料/API清单.md", _routes_md(routes, by_tag))
        _add_text(zipf, "资料/API规格.json", json.dumps(
            _safe_openapi(), ensure_ascii=False, indent=2))
        _add_text(zipf, "资料/使用手册.md", _MANUAL)
        _add_text(zipf, "使用说明.txt", _USAGE_TXT)

        # ---------- 数据 ----------
        db_path = _resolve_db_path()
        db_ok = _copy_db_to_zip(zipf, db_path, "数据/ai_trader.db")
        if not db_ok:
            print(f"[Migration] ⚠️ 数据库未包含（路径：{db_path}）")

        for snap in ("symbols_snapshot.json", "industry_snapshot.json"):
            # 开发模式与打包模式的数据目录不同，两个位置都收（先到的优先）
            for base in (data, _resolve_db_path().parent, _user_data_dir()):
                p = base / snap
                if p.exists():
                    zipf.write(p, f"数据/{snap}")
                    break

        for dt_base in (data / "dongtong", _user_data_dir() / "dongtong"):
            if dt_base.exists():
                for f in sorted(dt_base.glob("*.md")):
                    zipf.write(f, f"数据/dongtong/{f.name}")
                if any(dt_base.glob("*.md")):
                    break

        # ---------- 历史备份（v3.4.1）----------
        # 带上最近几份自动备份，换机时多一层保险（万一主库有问题还能回滚）
        for bk_base in (data / "backups", _user_data_dir() / "backups"):
            if not bk_base.exists():
                continue
            bks = sorted(bk_base.glob("ai_trader.db.*.bak"), key=lambda p: p.stat().st_mtime, reverse=True)
            for f in bks[:5]:
                try:
                    zipf.write(f, f"数据/backups/{f.name}")
                except Exception:
                    continue
            if bks:
                break

        # ---------- 配置 ----------
        # 候选：数据目录/.env、backend/.env（开发模式）、cwd/.env
        env_candidates = [
            data / ".env",
            Path(__file__).resolve().parent.parent.parent / ".env",   # backend/.env
            Path.cwd() / ".env",
        ]
        env_found = False
        for env_p in env_candidates:
            try:
                if env_p.exists() and env_p.is_file():
                    _add_text(zipf, "配置/配置模板.env",
                              _mask_env_text(env_p.read_text(encoding="utf-8", errors="ignore")))
                    env_found = True
                    break
            except Exception:
                continue
        if not env_found:
            _add_text(zipf, "配置/配置模板.env", _DEFAULT_ENV_TEMPLATE)

        runtime = {
            "app": "老虎炒股",
            "version": APP_VERSION,
            "exported_at": datetime.now().isoformat(timespec="seconds"),
            "api_prefix": settings.API_PREFIX,
            "routing_mode": settings.LLM_ROUTING_MODE,
            "local_llm": {"provider": settings.LOCAL_LLM_PROVIDER,
                          "base_url": settings.LOCAL_LLM_BASE_URL,
                          "model": settings.LOCAL_LLM_MODEL},
            "cloud_engines": [
                {"model": (p.split(":", 1)[0] if ":" in p else settings.MINIMAX_MODEL),
                 "key": _mask_secret(p.split(":", 1)[1]) if ":" in p else ""}
                for p in (settings.MINIMAX_ENGINES or "").split(",") if p.strip()
            ],
            "risk": {
                "max_position_ratio": settings.DEFAULT_MAX_POSITION_RATIO,
                "max_daily_loss_ratio": settings.MAX_DAILY_LOSS_RATIO,
                "max_total_exposure": settings.MAX_TOTAL_EXPOSURE,
                "commission_rate": settings.COMMISSION_RATE,
                "stamp_tax_rate": settings.STAMP_TAX_RATE,
            },
            "counts": {"watchlist": len(watch), "positions": len(pos), "orders": len(orders)},
            "requirements": stats(),
            "api_total": len(routes),
        }
        _add_text(zipf, "配置/运行时信息.json", json.dumps(runtime, ensure_ascii=False, indent=2))

        # ---------- 导出（明文副本，方便直接看） ----------
        from app.services.export_service import _to_csv

        _add_bytes(zipf, "导出/自选股.csv", _to_csv({"自选股": watch}))
        _add_bytes(zipf, "导出/交易记录.csv", _to_csv({
            "当前持仓": pos, "委托记录": orders}))
        _add_text(zipf, "导出/全量备份.json", json.dumps({
            "meta": {"app": "老虎炒股", "version": APP_VERSION,
                     "exported_at": datetime.now().isoformat(timespec="seconds"),
                     "counts": {"watchlist": len(watch), "positions": len(pos),
                                "orders": len(orders)}},
            "watchlist": watch, "positions": pos, "orders": orders,
        }, ensure_ascii=False, indent=2))

    content = buf.getvalue()
    return {
        "filename": f"老虎炒股_迁移包_{stamp}.zip",
        "content_type": "application/zip",
        "content": content,
    }


def _safe_openapi() -> Dict[str, Any]:
    """取 OpenAPI 规格（失败则返回空壳）"""
    try:
        from main import app as fastapi_app

        return fastapi_app.openapi()
    except Exception:
        return {"openapi": "3.1.0", "info": {"title": "老虎炒股"}, "paths": {}}
