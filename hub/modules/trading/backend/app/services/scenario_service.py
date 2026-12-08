"""
情景推演服务模块（v2.6 重写）

解决"历史推演太简单和纯粹"的问题：
    旧 —— 只有 4 个历史区间预设，跑一段 K 线，LLM 写 250 字复盘
    新 —— ① 12+ 类情景预设（周期股 / 需求暴增 / 政策 / 供给冲击 / 流动性…）
           ② 结合新闻给每个情景打分 → 概率化，默认选最大概率
           ③ 产业链多级传导推理（AI→算力→设备→电力→铜→用铜企业成本冲击）
           ④ 每个情景带「触发信号 / 观测指标 / 反向风险」

情景概率怎么算：
    新闻关键词命中 → 情景基础分（先验）
    + 标的所属行业与情景的匹配度
    + 当前市场环境（大盘趋势/波动率/量能）
    → 归一化为概率（softmax）

产业链传导（与 news_service 共用图谱）：
    AI 需求 → 算力硬件 → 设备 → 电力 → 原材料（铜）→ 用铜企业成本
"""

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from app.services.news_service import (
    SUPPLY_CHAIN_GRAPH,
    news_service,
    themes_for_industry,
)


# ==================== 情景预设库 ====================
# 每个情景：
#   keywords  触发关键词（命中新闻 → 概率上升）
#   drivers   驱动因子（用于计算匹配度）
#   indicators 观测指标（推演时该看什么）
#   horizon   观察窗口
#   base_prob 基础先验概率权重
SCENARIO_PRESETS: Dict[str, Dict[str, Any]] = {
    # ---------- 宏观 / 系统性 ----------
    "macro_recovery": {
        "name": "宏观复苏 · 顺周期回暖",
        "category": "宏观",
        "keywords": ["复苏", "回暖", "宽松", "降准", "降息", "刺激", "扩内需", "社融",
                     "PMI", "荣枯线", "补库", "政策底", "专项债"],
        "drivers": ["信贷投放", "财政发力", "地产销售", "库存周期", "消费复苏"],
        "indicators": ["社融增速", "PMI 新订单", " PPI 环比", "M1-M2 剪刀差", "地产高频成交"],
        "horizon": "1-3 个月",
        "base_prob": 1.0,
        "desc": "信用扩张与财政发力共振，顺周期板块估值修复，周期股盈利弹性最大。",
    },
    "liquidity_crisis": {
        "name": "流动性危机 · 踩踏下跌",
        "category": "宏观",
        "keywords": ["流动性", "踩踏", "爆仓", "违约", "债务", "赎回", "挤兑", "危机",
                     "千股跌停", "熔断", "信用风险", "非银"],
        "drivers": ["杠杆水平", "信用事件", "赎回压力", "监管收紧"],
        "indicators": ["融资余额", "质押平仓线", "同业存单利率", "北向资金", "成交额萎缩"],
        "horizon": "1-8 周",
        "base_prob": 0.6,
        "desc": "杠杆资金去化与信用事件共振，先杀估值再杀盈利，流动性最好的票先跌。",
    },
    "policy_turn": {
        "name": "政策转向 · 预期重估",
        "category": "政策",
        "keywords": ["政策", "新政", "国常会", "政治局", "部委", "监管", "窗口指导",
                     "国补", "以旧换新", "专项债", "减税", "补贴", "收官"],
        "drivers": ["政策力度", "执行节奏", "资金来源", "受益范围"],
        "indicators": ["政策原文口径", "资金拨付进度", "试点范围", "行业标准"],
        "horizon": "1-2 个月",
        "base_prob": 1.2,
        "desc": "政策从定调到落地，注意「不是新规则」与「真金白银」的差别，别把收官当加码。",
    },
    "export_shock": {
        "name": "出口冲击 · 关税与运费三头收紧",
        "category": "外部",
        "keywords": ["关税", "出口管制", "制裁", "反倾销", "贸易救济", "海运费", "运费",
                     "汇率", "结汇", "脱钩", "禁令", "加征"],
        "drivers": ["关税税率", "海外需求", "运费", "汇率", "产能转移"],
        "indicators": ["出口金额同比", "CCFI 运价", "人民币汇率", "海外订单能见度"],
        "horizon": "1-2 个季度",
        "base_prob": 1.0,
        "desc": "关税/运费/汇率三头收紧，出口链毛利与订单能见度双降，产能转移加速。",
    },
    "fx_shock": {
        "name": "汇率异动 · 出口结汇重估",
        "category": "外部",
        "keywords": ["汇率", "人民币", "贬值", "升值", "结汇", "外汇", "美元指数"],
        "drivers": ["美元指数", "中美利差", "资本流动"],
        "indicators": ["美元兑人民币", "远期结汇价差", "出口企业汇兑损益"],
        "horizon": "1-3 个月",
        "base_prob": 0.8,
        "desc": "人民币贬值利好出口收入但抬高进口成本，是「一松一紧」的对冲结构，不是单边利好。",
    },
    "geopolitics": {
        "name": "地缘冲击 · 避险与军工",
        "category": "外部",
        "keywords": ["冲突", "战争", "袭击", "军演", "制裁", "封锁", "海峡", "军事",
                     "地缘", "军贸", "中东"],
        "drivers": ["冲突烈度", "能源通道安全", "避险情绪"],
        "indicators": ["布伦特原油", "黄金", "军工订单", "油运指数"],
        "horizon": "1-6 周",
        "base_prob": 0.8,
        "desc": "地缘冲突推升能源与避险资产，军工与油运受益，但成本端与风险偏好同时恶化。",
    },

    # ---------- 行业 / 产业 ----------
    "cyclic_boom": {
        "name": "周期上行 · 涨价与补库共振",
        "category": "周期",
        "keywords": ["涨价", "上涨", "供不应求", "紧缺", "扩产", "补库", "去库存",
                     "库存低位", "创新高", "减产", "涨价函", "提价"],
        "drivers": ["库存周期", "产能利用率", "现货价格", "需求弹性"],
        "indicators": ["产品报价", "行业开工率", "库存天数", "龙头提价公告"],
        "horizon": "1-2 个季度",
        "base_prob": 1.0,
        "desc": "周期品最经典的路径：价格涨 → 库存去 → 补库 → 涨价 → 业绩弹性释放。",
    },
    "demand_surge": {
        "name": "需求暴增 · 量价齐升",
        "category": "需求",
        "keywords": ["需求", "订单", "满产", "排产", "供不应求", "交付", "扩产",
                     "超预期", "放量", "抢货", "紧缺", "景气"],
        "drivers": ["终端需求", "订单能见度", "产能瓶颈", "库存周转"],
        "indicators": ["在手订单", "月度排产", "产能利用率", "渠道反馈"],
        "horizon": "1-2 个季度",
        "base_prob": 1.2,
        "desc": "需求端超预期，量价齐升。关键是分辨是终端需求还是渠道抢货。",
    },
    "tech_breakthrough": {
        "name": "技术突破 · 新赛道重估",
        "category": "科技",
        "keywords": ["发布", "突破", "首发", "量产", "国产替代", "新品", "专利",
                     "开源", "大模型", "算力", "AI", "机器人", "芯片", "创新高"],
        "drivers": ["技术代差", "落地节奏", "资本开支周期", "渗透率"],
        "indicators": ["新品出货", "客户导入", "资本开支", "招标中标"],
        "horizon": "3-12 个月",
        "base_prob": 1.3,
        "desc": "技术突破带来的是长期渗透率故事，短期看订单与产能，中期看份额。",
    },
    "capacity_expand": {
        "name": "产能扩张 · 中游被挤压",
        "category": "供给",
        "keywords": ["扩产", "投产", "产能", "新建", "增产", "基地", "项目开工",
                     "IPO", "定增", "价格战", "内卷"],
        "drivers": ["在建产能", "资本开支", "行业集中度", "需求增速"],
        "indicators": ["新增产能", "行业开工率", "产品价格", "同业资本开支"],
        "horizon": "2-4 个季度",
        "base_prob": 0.9,
        "desc": "全行业扩产 → 中游价格战 → 毛利率下行，龙头靠份额和成本曲线活下来。",
    },
    "raw_material_cost": {
        "name": "原材料成本冲击 · 毛利承压",
        "category": "成本",
        "keywords": ["铜价", "油价", "煤炭", "涨价", "原材料", "成本", "减产", "库存",
                     "OPEC", "锂价", "碳酸锂", "天然气"],
        "drivers": ["原材料价格", "成本传导能力", "库存周期", "套保比例"],
        "indicators": ["铜/油价", "公司毛利率", "存货周转", "提价函"],
        "horizon": "1-2 个季度",
        "base_prob": 1.0,
        "desc": "上游涨价而中游无法提价 → 毛利率受压；传导能力强的龙头反而扩大份额。",
    },
    "competition_intensify": {
        "name": "竞争加剧 · 价格战与份额争夺",
        "category": "竞争",
        "keywords": ["价格战", "降价", "内卷", "同质化", "新进入者", "补贴战",
                     "抢夺", "份额", "整改", "反垄断"],
        "drivers": ["同业动作", "产能投放", "渠道政策", "差异化程度"],
        "indicators": ["同业降价公告", "毛利率变化", "渠道返利", "市占率"],
        "horizon": "2-4 个季度",
        "base_prob": 0.9,
        "desc": "同质化行业里，头部打价格战收割份额，二线先死。",
    },
    "regulatory_shift": {
        "name": "监管转向 · 合规成本重估",
        "category": "政策",
        "keywords": ["监管", "新规", "合规", "处罚", "整顿", "标准", "注册", "准入",
                     "反垄断", "数据安全"],
        "drivers": ["监管口径", "合规成本", "行业集中度", "过渡期"],
        "indicators": ["新规实施日", "整改清单", "合规投入", "行业出清"],
        "horizon": "1-4 个季度",
        "base_prob": 0.9,
        "desc": "监管变化先杀估值再给机会：短期合规成本上升，长期利好合规龙头。",
    },
    "credit_event": {
        "name": "信用事件 · 单一主体暴雷",
        "category": "信用",
        "keywords": ["暴雷", "违约", "债务逾期", "破产", "重整", "质押", "冻结",
                     "立案", "处罚", "财务造假", "退市"],
        "drivers": ["杠杆水平", "现金流质量", "关联方", "审计意见"],
        "indicators": ["货币资金/短债", "商誉占比", "应收账款账龄", "审计意见"],
        "horizon": "1-3 个月",
        "base_prob": 0.7,
        "desc": "信用事件是硬伤，直接击穿估值，需要区分是行业性还是主体性问题。",
    },
    "ai_chain": {
        "name": "AI 算力链 · 多级传导",
        "category": "产业链",
        "keywords": ["AI", "算力", "大模型", "GPU", "数据中心", "智算", "推理", "训练",
                     "液冷", "光模块", "存储", "PUE", "电力", "铜", "IDC"],
        "drivers": ["AI 资本开支", "算力需求", "电力供给", "上游材料价格"],
        "indicators": ["云厂商 capex", "服务器出货", "数据中心用电", "铜价"],
        "horizon": "2-6 个季度",
        "base_prob": 1.5,
        "desc": "AI 需求 → 算力硬件 → 机房电力与散热 → 铜等材料 → 用铜企业成本端冲击。",
    },
    "consumption_boom": {
        "name": "消费刺激 · 补贴与场景双轮",
        "category": "需求",
        "keywords": ["以旧换新", "国补", "消费券", "促消费", "补贴", "社零", "零售",
                     "家电下乡", "以旧", "换新", "补贴款"],
        "drivers": ["补贴力度", "额度节奏", "能效门槛", "渠道承接能力"],
        "indicators": ["补贴拨付进度", "高能效产品零售额", "以旧换新销量", "额度剩余"],
        "horizon": "1-3 个月",
        "base_prob": 1.3,
        "desc": "补贴是收官部署不是新规则；真正的分化在谁能把补贴做成可复制的门店动作。",
    },
}

# 保留旧的历史区间预设（兼容已有调用）
HISTORY_SCENES: Dict[str, Dict[str, Any]] = {
    "2015": {"name": "2015 股灾", "start": "2015-06-12", "end": "2015-08-26",
             "context": "2015年A股杠杆牛市崩塌，千股跌停，流动性危机"},
    "2020": {"name": "2020 疫情冲击", "start": "2020-01-20", "end": "2020-03-23",
             "context": "新冠疫情全球蔓延，市场恐慌性下跌后快速反弹"},
    "2024": {"name": "2024 政策底行情", "start": "2024-01-22", "end": "2024-02-05",
             "context": "2024年初小微盘股流动性危机，政策组合拳救市"},
    "2018": {"name": "2018 贸易战", "start": "2018-03-22", "end": "2018-10-19",
             "context": "中美贸易摩擦持续升级，指数逐级下台阶"},
}


def _softmax(scores: Dict[str, float], temperature: float = 1.6) -> Dict[str, float]:
    """
    归一化为概率

    temperature 越大越平缓（保留尾部情景可见），越小越集中。
    1.6 的经验值：命中 3-5 个关键词的情景约 30-45%，其余分布在 0-15%，
    既能看出主线，也不会让 0% 的情景看起来"完全不可能"。
    """
    if not scores:
        return {}
    import math
    vals = list(scores.values())
    mx = max(vals)
    exps = {k: math.exp((v - mx) / temperature) for k, v in scores.items()}
    total = sum(exps.values()) or 1.0
    return {k: round(v / total * 100, 1) for k, v in exps.items()}


class ScenarioService:
    """情景推演服务"""

    # ==================== 情景概率 ====================
    async def score_scenarios(
        self,
        news_items: List[Dict[str, Any]],
        industry: Optional[str] = None,
        indicators: Optional[Dict[str, Any]] = None,
        themes: Optional[List[str]] = None,
        stock_name: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        结合新闻给每个情景打概率

        打分维度：
            1. 新闻关键词命中数（主）
            2. 情景 base_prob 先验
            3. 行业与情景的匹配度
            4. 命中的产业链主题与情景的契合度
            5. 新闻与标的的相关性（个股新闻权重高于泛市场新闻）
            6. 市场环境（大盘趋势 / 波动率 / 量能）修正
        """
        text_parts: List[str] = []
        # 个股新闻权重更高：分开累积
        own_text_parts: List[str] = []
        for n in (news_items or []):
            t = n.get("title", "")
            c = n.get("content", "")
            text_parts.append(t)
            text_parts.append(c)
            # 来自董通日报（泛市场新闻）的权重低于个股新闻
            if n.get("media") == "董通日报" or n.get("source") == "董通日报":
                continue
            own_text_parts.append(t)
            own_text_parts.append(c)
        text = " ".join(text_parts)
        own_text = " ".join(own_text_parts)

        ind = indicators or {}
        theme_set = set(themes or [])

        # 行业 → 情景亲和度（同一个行业的不同情景权重不同）
        industry_affinity = {
            "白酒": {"macro_recovery": 1.4, "consumption_boom": 1.5, "credit_event": 1.2,
                     "competition_intensify": 1.3, "policy_turn": 0.3},
            "白酒Ⅱ": {"macro_recovery": 1.4, "consumption_boom": 1.5, "credit_event": 1.2,
                    "competition_intensify": 1.3, "policy_turn": 0.3},
            "食品饮料": {"macro_recovery": 1.3, "consumption_boom": 1.4, "policy_turn": 0.4},
            "银行": {"macro_recovery": 1.5, "policy_turn": 1.3, "credit_event": 1.4,
                     "liquidity_crisis": 1.2},
            "保险": {"macro_recovery": 1.3, "policy_turn": 1.2},
            "证券": {"liquidity_crisis": 1.3, "macro_recovery": 1.4, "policy_turn": 1.3},
            "电池": {"raw_material_cost": 1.5, "capacity_expand": 1.4, "demand_surge": 1.3,
                     "tech_breakthrough": 1.2},
            "光伏设备": {"capacity_expand": 1.6, "raw_material_cost": 1.4, "policy_turn": 1.3},
            "半导体": {"ai_chain": 1.6, "tech_breakthrough": 1.4, "export_shock": 1.2},
            "软件开发": {"ai_chain": 1.5, "tech_breakthrough": 1.4},
            "计算机设备": {"ai_chain": 1.6, "export_shock": 1.2},
            "通信设备": {"ai_chain": 1.6, "export_shock": 1.3},
            "白色家电": {"consumption_boom": 1.5, "export_shock": 1.3, "raw_material_cost": 1.2,
                     "policy_turn": 0.8},
            "家用电器": {"consumption_boom": 1.5, "export_shock": 1.3, "policy_turn": 0.8},
            "房地产开发": {"policy_turn": 1.5, "macro_recovery": 1.4, "credit_event": 1.3},
            "煤炭": {"cyclic_boom": 1.5, "raw_material_cost": 1.3},
            "石油石化": {"raw_material_cost": 1.4, "geopolitics": 1.5},
            "有色金属": {"cyclic_boom": 1.5, "raw_material_cost": 1.4},
            "化学制品": {"raw_material_cost": 1.4, "capacity_expand": 1.3},
            "医药生物": {"policy_turn": 1.3, "regulatory_shift": 1.4},
            "汽车整车": {"demand_surge": 1.3, "competition_intensify": 1.3, "raw_material_cost": 1.3},
            "电力": {"ai_chain": 1.4, "raw_material_cost": 1.4},
            "互联网": {"ai_chain": 1.4, "tech_breakthrough": 1.3, "macro_recovery": 1.2},
            "软件服务": {"ai_chain": 1.4, "tech_breakthrough": 1.3},
            "国防军工": {"geopolitics": 1.6},
            "专用设备": {"capacity_expand": 1.3, "demand_surge": 1.3},
            "通用设备": {"capacity_expand": 1.3, "export_shock": 1.2},
            "电网设备": {"ai_chain": 1.5, "policy_turn": 1.2},
        }
        aff_map = industry_affinity.get((industry or "").strip(), {})

        # 产业链主题 → 情景亲和度
        theme_affinity = {
            "AI算力": {"ai_chain": 1.8, "tech_breakthrough": 1.3, "raw_material_cost": 1.2},
            "新能源": {"capacity_expand": 1.4, "raw_material_cost": 1.4, "demand_surge": 1.3},
            "资源周期": {"cyclic_boom": 1.6, "raw_material_cost": 1.5},
            "消费": {"consumption_boom": 1.6, "macro_recovery": 1.3},
            "出口链": {"export_shock": 1.6, "fx_shock": 1.4},
            "金融地产": {"macro_recovery": 1.4, "policy_turn": 1.3, "liquidity_crisis": 1.3},
            "医药": {"regulatory_shift": 1.4, "policy_turn": 1.2},
            "地产链": {"policy_turn": 1.5, "macro_recovery": 1.3},
            "军工": {"geopolitics": 1.7},
            "半导体": {"ai_chain": 1.6, "tech_breakthrough": 1.4, "export_shock": 1.3},
        }

        raw: Dict[str, float] = {}
        hits_map: Dict[str, List[str]] = {}
        own_hits_map: Dict[str, List[str]] = {}

        for key, cfg in SCENARIO_PRESETS.items():
            hits = [k for k in cfg["keywords"] if k and k in text]
            hits_map[key] = hits
            if not hits:
                continue

            # 行业 + 主题亲和度（决定这个情景对这只票是否"适用"）
            aff = aff_map.get(key, 0)
            theme_aff = max((theme_affinity.get(th, {}).get(key, 0) for th in theme_set),
                            default=0)
            relevance = max(aff, theme_aff)

            # 个股新闻命中（强信号）与泛市场新闻命中（弱信号）分开计
            own_hits = [k for k in hits if k in own_text]
            own_hits_map[key] = own_hits

            if own_hits:
                # 个股新闻直接命中 → 强信号
                weak_hits = [h for h in hits if h not in own_hits]
                score = len(own_hits) * 3.0 + len(weak_hits) * 0.8 + cfg["base_prob"]
            elif relevance > 0:
                # 只有泛市场新闻命中，但该情景与标的行业/主题相关 → 中等信号
                score = len(hits) * 1.0 + cfg["base_prob"]
            else:
                # 只有泛市场新闻命中，且与该标的无关（如白酒 vs 国补家电政策）→ 弱信号
                score = len(hits) * 0.25 + cfg["base_prob"] * 0.5

            score *= (1 + aff * 0.5)
            for th in theme_set:
                score *= (1 + theme_affinity.get(th, {}).get(key, 0) * 0.4)
            raw[key] = score

        # 没有任何命中 → 用 base_prob 给一个先验分布
        if not raw:
            for key, cfg in SCENARIO_PRESETS.items():
                raw[key] = cfg["base_prob"] * 0.3

        # 市场环境修正
        trend = str(ind.get("trend") or "")
        vol = ind.get("volatility_annual")
        if "下跌" in trend or "空头" in trend:
            raw["liquidity_crisis"] = raw.get("liquidity_crisis", 0) + 1.5
            raw["macro_recovery"] = raw.get("macro_recovery", 0) * 0.6
        elif "上涨" in trend or "多头" in trend:
            raw["macro_recovery"] = raw.get("macro_recovery", 0) + 1.2
            raw["liquidity_crisis"] = raw.get("liquidity_crisis", 0) * 0.5
        if vol and vol > 45:
            raw["liquidity_crisis"] = raw.get("liquidity_crisis", 0) + 0.8
            raw["credit_event"] = raw.get("credit_event", 0) + 0.5

        probs = _softmax(raw)

        out: List[Dict[str, Any]] = []
        for key, cfg in SCENARIO_PRESETS.items():
            p = probs.get(key, 0)
            # 未命中任何新闻信号的，给一个 1% 的底噪（表示"理论上可能但当前无证据"）
            if not hits_map.get(key):
                p = max(p, 1.0)
            out.append({
                "key": key,
                "name": cfg["name"],
                "category": cfg["category"],
                "desc": cfg["desc"],
                "probability": round(p, 1),
                "hits": hits_map.get(key, []),
                "drivers": cfg["drivers"],
                "indicators": cfg["indicators"],
                "horizon": cfg["horizon"],
                "matched": bool(hits_map.get(key)),
            })
        # 归一化后重新排序
        total = sum(o["probability"] for o in out) or 1.0
        for o in out:
            o["probability"] = round(o["probability"] / total * 100, 1)
        out.sort(key=lambda x: -x["probability"])
        return out

    # ==================== 产业链传导 ====================
    async def build_chain(
        self,
        news_items: List[Dict[str, Any]],
        industry: Optional[str] = None,
    ) -> Dict[str, Any]:
        """构建产业链传导图（多级 + 受益/受损）"""
        from app.services.news_service import themes_for_keywords

        titles = [n.get("title", "") for n in (news_items or [])]
        contents = [n.get("content", "") for n in (news_items or [])]
        joined = " ".join(titles + contents)

        # 命中主题（关键词命中优先，行业兜底）
        hit = themes_for_keywords(titles + contents)
        theme_names = [h["theme"] for h in hit]
        for t in themes_for_industry(industry):
            if t not in theme_names:
                theme_names.append(t)

        # 方向判定
        pos = sum(1 for w in ["上涨", "大涨", "增长", "放量", "突破", "扩产", "订单", "超预期",
                              "创新高", "受益", "支持", "补贴", "加码", "提价", "涨价", "紧缺",
                              "量产", "突破", "落地"] if w in joined)
        neg = sum(1 for w in ["下跌", "暴跌", "承压", "回落", "亏损", "下滑", "风险", "冲击",
                              "限制", "制裁", "关税", "衰退", "减产", "内卷", "价格战",
                              "违约", "暴雷", "退市", "调查"] if w in joined)

        nodes: List[Dict[str, Any]] = []
        links: List[Dict[str, Any]] = []
        for i, name in enumerate(theme_names[:3]):
            cfg = SUPPLY_CHAIN_GRAPH.get(name)
            if not cfg:
                continue
            direction = "利好" if pos >= neg else ("利空" if neg > 0 else "中性")
            level = i + 1
            nodes.append({
                "id": f"n{i}",
                "level": level,
                "theme": name,
                "direction": direction,
                "label": name,
                "detail": cfg["logic"],
                "upstream": cfg["upstream"],
                "downstream": cfg["downstream"],
                "cost_drivers": cfg["cost_drivers"],
                "hits": next((h["hits"] for h in hit if h["theme"] == name), []),
            })
            # 连边：上游 → 主题 → 下游
            for j, up in enumerate(cfg["upstream"][:4]):
                links.append({
                    "source": f"u{i}_{j}", "target": f"n{i}",
                    "label": "供给受益" if direction == "利好" else "需求走弱",
                    "kind": "upstream",
                })
            for j, dn in enumerate(cfg["downstream"][:4]):
                links.append({
                    "source": f"n{i}", "target": f"d{i}_{j}",
                    "label": "传导" if direction == "利好" else "收缩",
                    "kind": "downstream",
                })
            for j, cd in enumerate(cfg["cost_drivers"][:3]):
                links.append({
                    "source": f"c{i}_{j}", "target": f"d{i}_{j}" if j < len(cfg["downstream"]) else f"n{i}",
                    "label": "成本冲击", "kind": "cost",
                })
                nodes.append({
                    "id": f"c{i}_{j}", "level": level + 1, "theme": name,
                    "direction": "利空", "label": cd, "detail": f"{cd} 涨价 → 中游成本上升",
                    "kind": "cost_driver",
                })

        return {
            "nodes": nodes,
            "links": links,
            "themes": theme_names[:3],
            "direction": "利好" if pos >= neg else "利空",
            "pos_hits": pos,
            "neg_hits": neg,
            "summary": self._chain_summary(theme_names[:3], pos, neg),
        }

    @staticmethod
    def _chain_summary(themes: List[str], pos: int, neg: int) -> str:
        if not themes:
            return "未识别到明确的产业链传导主线"
        direction = "利好" if pos >= neg else "利空"
        parts = []
        for t in themes:
            cfg = SUPPLY_CHAIN_GRAPH.get(t)
            if cfg:
                parts.append(f"{t}：{cfg['logic']}")
        head = f"当前新闻主线偏向「{direction}」方向。" if (pos or neg) else "新闻信号偏中性。"
        return head + " ".join(parts[:2])


scenario_service = ScenarioService()
