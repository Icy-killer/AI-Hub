"""文档美化 · 种子数据。

把内置的 6 种风格写进 DB（可被界面扩展），
并准备一份演示用的原文样例，方便第一次进来就有东西可看。

★ 幂等：重复跑不会重复写，也不会覆盖用户改过的。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from hub.modules.docbeautify import knowledge as K
from hub.modules.docbeautify import store

DEMO_DOC = """# 2026 年 Q3 平台改版工作汇报

## 目标
本次改版的目标是把用户从打开页面到完成核心操作的时间压到 2 分钟以内，同时把移动端崩溃率降到 0.5% 以下。

## 关键成果
改版后首屏加载从 3.8 秒降到 1.2 秒，页面加载提升 68.4%。注册转化率 3.1%，比改版前提升 12.3%。7 月和 8 月的线上事故一共 2 起，其中 1 起已定位到第三方 SDK。

## 投入产出
本次改版投入 14 人天前端、6 人天设计、5 人天测试，总计 25 人天。改版后单用户跳出率下降 9.7%，按当前日活估算，每月节省服务器成本 4.2 万元。

## 里程碑
- 6月10日 完成视觉稿评审，设计侧交付
- 7月1日 移动端基础框架切换完成
- 8月15日 灰度发布 20% 流量
- 9月5日 全量发布

## 风险
三方支付 SDK 的新版本在低端机上仍有 1.2% 的崩溃率，目前通过灰度开关控制。灰度期间需要每日盯盘。

## 决策项
需要确认是否把 Web 端也纳入本次改版范围，预计额外 8 人天。这一项需要在 6月5日 前定下来，否则会错过 7月1日的窗口。

## 协作需求
需要数据团队在 6月20日 前提供埋点方案，需要测试团队在 7月10日 前补充低端机兼容用例。

## 规则与红线
不允许在本次改版中引入新的第三方库。所有新依赖必须经过架构组评审。不得修改支付链路的任何逻辑。

## 关键注意项
低端机（内存小于 2G）必须走降级方案，不要直接复用高清素材。灰度期间不要随便改埋点字段，改了会导致数据对不上。

## 操作步骤
第一步，先在测试环境部署灰度包，确认 3.2 版本。第二步，把监控面板切到新版埋点。第三步，灰度 20% 流量观察 48 小时。
"""


def seed_styles() -> int:
    """把内置风格写进 DB。"""
    n = 0
    for i, key in enumerate(K.STYLE_ORDER):
        s = K.STYLES[key]
        store.save_style(key, s["name"], s["summary"], s["audience_hint"],
                         s["palette"], s["layout"], s["font"], sort_order=i)
        n += 1
    return n


def seed_demo() -> str:
    """写一份演示原文，返回路径。"""
    from hub.modules.docbeautify import paths as db_paths
    p = db_paths.UPLOAD_DIR / "演示样例.md"
    p.write_text(DEMO_DOC, encoding="utf-8")
    return str(p)


def main() -> None:
    n = seed_styles()
    p = seed_demo()
    print(f"已写入 {n} 种风格")
    print(f"演示原文：{p}")


if __name__ == "__main__":
    main()
