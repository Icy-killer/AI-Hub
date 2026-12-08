"""家庭理财系统 · 知识库（资产类别 / 预算分类 / 规则）。

**这个文件是「可解释」的来源。**
每个资产类别都带着：
  - 预期年化（用于反推达到 5% 的配比）
  - 波动率（风险）
  - 流动性（急用钱能不能拿回来）
  - 建议区间（系统在这个区间内给建议）
  - 说明文案（前端展示 + AI 的依据）

**预期年化是「历史经验区间」，不是承诺。**
系统用它反推配置比例，但会明确告诉用户这是假设。
"""
from __future__ import annotations

from typing import Any

# ================================================================
# 1. 六大资产类别
# ================================================================
#: category / 显示名 / 预期年化% / 波动率% / 流动性(0~1) / 建议下限% / 建议上限% / 说明
ASSET_CLASSES: dict[str, dict[str, Any]] = {
    "现金": {
        "label": "现金",
        "icon": "💵",
        "exp_return": 1.8,      # 货基/存款/货币基金
        "volatility": 0.5,
        "liquidity": 1.0,
        "min_pct": 5.0,
        "max_pct": 20.0,
        "color": "#6FB6E8", "text_color": "var(--ui-info-text)",
        "desc": "活期 + 货币基金 + 短期理财。急用钱 1 天到账，是全家的安全垫。",
    },
    "债券": {
        "label": "债券",
        "icon": "📜",
        "exp_return": 3.2,      # 利率下行 + 信用债
        "volatility": 2.0,
        "liquidity": 0.7,
        "min_pct": 10.0,
        "max_pct": 40.0,
        "color": "#9BD77A", "text_color": "var(--ui-ok-text)",
        "desc": "国债 / 政金债 / 纯债基金。波动小、票息稳，是压舱石。",
    },
    "基金": {
        "label": "基金",
        "icon": "🧺",
        "exp_return": 6.5,      # 宽基 + 红利 + QDII
        "volatility": 15.0,
        "liquidity": 0.5,
        "min_pct": 5.0,
        "max_pct": 35.0,
        "color": "#B79BE8", "text_color": "var(--ui-purple-text)",
        "desc": "指数基金 / 红利低波 / QDII。用定投摊平成本，长期跑赢通胀。",
    },
    "股市": {
        "label": "股市",
        "icon": "📈",
        "exp_return": 9.0,      # 权益长期均值
        "volatility": 22.0,
        "liquidity": 0.4,
        "min_pct": 0.0,
        "max_pct": 45.0,
        "color": "#E8B15C", "text_color": "var(--ui-warn-text)",
        "desc": "A 股 + 港股 + 权益仓位。收益最高也最颠，占比要跟年龄和心态匹配。",
    },
    "黄金": {
        "label": "黄金",
        "icon": "🥇",
        "exp_return": 4.5,      # 抗通胀 + 避险
        "volatility": 14.0,
        "liquidity": 0.5,
        "min_pct": 0.0,
        "max_pct": 20.0,
        "color": "#E8C07A", "text_color": "var(--ui-warn-text)",
        "desc": "黄金 ETF / 实物。对冲通胀和极端风险，经济不好的时候最抗跌。",
    },
    "外汇": {
        "label": "外汇",
        "icon": "💱",
        "exp_return": 3.0,      # 汇率波动，长期不确定
        "volatility": 6.0,
        "liquidity": 0.3,
        "min_pct": 0.0,
        "max_pct": 15.0,
        "color": "#7FBF5E", "text_color": "var(--ui-ok-text)",
        "desc": "美元 / 港币等外币资产。分散单一货币风险，也服务海外消费。",
    },
}

#: 展示顺序
ASSET_ORDER = ["现金", "债券", "基金", "股市", "黄金", "外汇"]

#: 系统要反推的目标年化（用户要求 5%）
TARGET_ANNUAL_RETURN = 5.0

# ================================================================
# 2. 预算分类
# ================================================================
#: 分类 / 图标 / 建议占收入比% / 类型 / 说明
BUDGET_CATEGORIES: dict[str, dict[str, Any]] = {
    "吃饭": {
        "icon": "🍚", "pct": 12.0, "kind": "necessary",
        "desc": "买菜做饭 + 外食。家里做饭为主，外食控制在月 4 次以内。",
    },
    "房租": {
        "icon": "🏠", "pct": 20.0, "kind": "fixed",
        "desc": "房租或房贷。有房贷的话这一项不动，它决定了安全垫厚度。",
    },
    "交通": {
        "icon": "🚗", "pct": 6.0, "kind": "necessary",
        "desc": "油费 / 电费 / 保养 / 停车。极氪 7X 与问界 M9 的电费和保养。",
    },
    "外出": {
        "icon": "✈️", "pct": 6.0, "kind": "optional",
        "desc": "出差 / 探亲 / 日常外出。雷嘉诚夫妇同行的行程也算这里。",
    },
    "游玩": {
        "icon": "🎡", "pct": 5.0, "kind": "optional",
        "desc": "旅行 / 娱乐 / 周末自驾。给雪宝和星宝的体验类开销。",
    },
    "医疗": {
        "icon": "🏥", "pct": 3.0, "kind": "necessary",
        "desc": "体检 / 药品 / 就诊。星宝疫苗、母亲健康都算这里。",
    },
    "教育": {
        "icon": "📚", "pct": 4.0, "kind": "necessary",
        "desc": "星宝的托育 / 学费 / 兴趣班，贾虎的 EMBA 学费。",
    },
    "人情": {
        "icon": "🎁", "pct": 4.0, "kind": "optional",
        "desc": "红包 / 礼物 / 请客。节日和亲戚往来的礼金。",
    },
    "通讯": {
        "icon": "📱", "pct": 1.5, "kind": "fixed",
        "desc": "话费 / 宽带 / 订阅服务。",
    },
    "保险": {
        "icon": "🛡️", "pct": 4.0, "kind": "fixed",
        "desc": "重疾 / 医疗 / 意外 / 定期寿险。家庭财务的防火墙，年缴。",
    },
    "其他": {
        "icon": "📦", "pct": 4.0, "kind": "optional",
        "desc": "临时开销。季度复盘时归类到具体项。",
    },
}

BUDGET_ORDER = ["吃饭", "房租", "交通", "外出", "游玩", "医疗",
                "教育", "人情", "通讯", "保险", "其他"]

# ================================================================
# 3. 预算规则
# ================================================================
#: 规则名 / 描述 / 各桶占比(%) / 适用说明
BUDGET_RULES: dict[str, dict[str, Any]] = {
    "50/30/20": {
        "name": "50/30/20 法则",
        "desc": "50% 必要开销 + 30% 想要 + 20% 储蓄投资。经典、够用、上手快。",
        "buckets": {"必要": 50.0, "想要": 30.0, "储蓄": 20.0},
        "saving_pct": 20.0,
    },
    "60/20/20": {
        "name": "60/20/20 稳健型",
        "desc": "孩子小、房贷重的时候用。必要开销压到 60%，储蓄守住 20%。",
        "buckets": {"必要": 60.0, "想要": 20.0, "储蓄": 20.0},
        "saving_pct": 20.0,
    },
    "50/20/30": {
        "name": "50/20/30 积累型",
        "desc": "想把年化收益做起来。储蓄投资拉到 30%，靠定投和资产配置拉收益。",
        "buckets": {"必要": 50.0, "想要": 20.0, "储蓄": 30.0},
        "saving_pct": 30.0,
    },
    "自定义": {
        "name": "自定义",
        "desc": "完全按自己的分类比例来。改哪个类就改哪条。",
        "buckets": {},
        "saving_pct": 20.0,
    },
}

# ================================================================
# 4. 收入来源
# ================================================================
INCOME_SOURCES = [
    {"name": "工资", "stable": 1, "icon": "💼", "note": "贾虎 · 美的 GTM 部长"},
    {"name": "奖金", "stable": 0, "icon": "🎯", "note": "年终奖 / 绩效包"},
    {"name": "分红", "stable": 0, "icon": "🏦", "note": "股息分红"},
    {"name": "理财收益", "stable": 0, "icon": "📊", "note": "基金/股票/黄金浮盈"},
    {"name": "副业", "stable": 0, "icon": "🌱", "note": "写作 / 咨询 / 顾问"},
    {"name": "其他", "stable": 0, "icon": "💼", "note": ""},
]

# ================================================================
# 5. 风险画像
# ================================================================
RISK_PROFILES = {
    "conservative": {"label": "保守型", "desc": "回撤超过 5% 就睡不着觉",
                     "equity_cap": 25.0, "gold_min": 5.0, "bond_min": 30.0},
    "balanced": {"label": "平衡型", "desc": "能接受 10% 波动，长期不动",
                 "equity_cap": 40.0, "gold_min": 5.0, "bond_min": 20.0},
    "growth": {"label": "进取型", "desc": "波动 20% 也不慌，只看 5 年维度",
               "equity_cap": 55.0, "gold_min": 0.0, "bond_min": 10.0},
}

# ================================================================
# 6. 工具
# ================================================================
def asset_summary() -> list[dict[str, Any]]:
    """六大类的完整信息（前端表格 / AI 依据）。"""
    return [{"category": c, **ASSET_CLASSES[c]} for c in ASSET_ORDER]


def category_kind(cat: str) -> str:
    return BUDGET_CATEGORIES.get(cat, {}).get("kind", "optional")


def default_budget_pct(rule: str = "50/30/20") -> dict[str, float]:
    """按规则给出各分类的建议占比。

    - 必要/固定 类按 `pct` 归到「必要」桶
    - optional 类按 `pct` 归到「想要」桶
    - 储蓄桶的钱不属于支出预算，直接扣掉
    """
    r = BUDGET_RULES.get(rule) or BUDGET_RULES["50/30/20"]
    need_pct = float(r["buckets"].get("必要", 50.0))
    want_pct = float(r["buckets"].get("想要", 30.0))
    out: dict[str, float] = {}
    for cat, meta in BUDGET_CATEGORIES.items():
        out[cat] = float(meta["pct"])
    # 归一化到 必要桶 / 想要桶 的总额
    need_sum = sum(v for k, v in out.items() if category_kind(k) == "necessary")
    want_sum = sum(v for k, v in out.items() if category_kind(k) == "optional")
    if need_sum > 0:
        for k in list(out):
            if category_kind(k) == "necessary":
                out[k] = out[k] / need_sum * need_pct
    if want_sum > 0:
        for k in list(out):
            if category_kind(k) == "optional":
                out[k] = out[k] / want_sum * want_pct
    return out
