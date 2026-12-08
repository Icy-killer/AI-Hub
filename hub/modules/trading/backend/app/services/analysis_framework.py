"""
深度分析框架知识库

本模块把从 ima 知识库提炼的分析方法论结构化为可执行的评分规则。
方法论来源（虎哥 EMBA 24 班课件 + 方锦财投研体系）：

1. 欧阳良宜《公司金融》—— 估值方法适用边界、DCF三阶段模型、
   《财务诡计》十三招会计操纵与"蛛丝马迹"识别信号
2. 刘柏霄《估值》—— 故事-数字-估值三段论、风险价格评估、
   资本成本分析、Excel建模实践
3. 张平《宏观展望、产业演进与价值创造》—— P/E三段拆分
   （行业基础PE + 运营PE + 技术PE + 商业模式PE + 成长机会PE）、
   两阶段增长模型、未见之因素（企业家能力/数据AI化/网络期权）
4. 方锦财投研体系 —— DCF + Porter + 护城河 + 风险信号四段式报告框架、
   杜邦ROE拆解、财务造假识别清单
5. 晨星多尔西《股市真规则》—— 护城河/财务健康/管理层/成长性/估值 五维评分卡

设计原则：
    - 每个信号都有明确的量化阈值，不做主观打分
    - 每个结论都可追溯到具体指标与判定依据
    - 缺失数据用"数据不足"标记，不臆造数值
"""

from typing import Dict, List, Any, Optional


# ==================== 一、估值方法适用边界 ====================
# 来源：欧阳良宜《公司金融》4.1
VALUATION_METHOD_MATRIX = {
    "FCFF": {
        "适合": "大部分竞争性行业、周期性较弱企业、一般制造业/服务业",
        "不适合": "长期垄断性行业、每股收益为负公司、项目性较强公司（房地产）",
    },
    "P/E": {
        "适合": "盈利相对稳定的周期性较强行业（因账面价值相对稳定，也适合重组型公司）",
        "不适合": "账面价值重置成本变动快的公司、固定资产较少的服务行业",
    },
    "P/B": {
        "适合": "周期性较强行业、重组型公司",
        "不适合": "账面价值重置成本变动快、固定资产较少的服务行业",
    },
    "NAV": {
        "适合": "自然资源性企业（石油/木材/铁矿储备丰富）、不动产密集企业",
        "不适合": "组织价值较大的公司（管理/制度/组织带来 1+1>2 效果）",
    },
    "EV/EBITDA": {
        "适合": "资本密集、准垄断或具巨额商誉的收购型公司",
        "不适合": "固定资产更新变化较快的公司（因折旧摊销压低账面利润）",
    },
    "PEG": {
        "适合": "IT 等成长性较高的企业",
        "不适合": "成熟行业",
    },
    "DDM": {
        "适合": "公用事业等成熟、稳定分红的企业",
        "不适合": "分红很少或不稳定的公司",
    },
    "FCFE": {
        "适合": "银行、保险等运用负债创造价值的金融企业",
        "不适合": "资本结构变化非常快的公司",
    },
}


def select_valuation_methods(characteristics: Dict[str, Any]) -> List[Dict[str, str]]:
    """
    根据公司特征推荐适用的估值方法

    Args:
        characteristics: {
            "profit_positive": bool,          # 净利润是否为正
            "cyclical": str,                  # cyclical / stable / growth
            "asset_heavy": bool,              # 资产密集型
            "has_dividend": bool,             # 稳定分红
            "is_financial": bool,             # 金融企业
            "is_natural_resource": bool,      # 自然资源
            "is_monopoly": bool,              # 长期垄断
        }
    """
    recs: List[Dict[str, str]] = []

    def add(method: str, reason: str):
        m = VALUATION_METHOD_MATRIX[method]
        recs.append({
            "method": method,
            "suitable_for": m["适合"],
            "not_suitable_for": m["不适合"],
            "reason": reason,
        })

    if characteristics.get("profit_positive", True):
        if characteristics.get("cyclical") == "cyclical":
            add("P/E", "盈利为正且周期性较强，P/E 可配合账面价值判断")
        elif characteristics.get("cyclical") == "growth":
            add("PEG", "成长性较高，PEG 同时反映 PE 与增速")
    else:
        recs.append({
            "method": "P/S 或 EV/EBITDA",
            "suitable_for": "净利润为负时使用",
            "not_suitable_for": "需警惕亏损是否结构性",
            "reason": "净利润为负，P/E 失效，改用收入或 EBITDA 口径",
        })

    if characteristics.get("is_financial"):
        add("FCFE", "金融企业依靠负债创造价值，FCFF 不适用")
    else:
        if characteristics.get("asset_heavy") and not characteristics.get("is_natural_resource"):
            add("EV/EBITDA", "资产密集/资本密集，折旧摊销压低账面利润")
        if not characteristics.get("is_monopoly"):
            add("FCFF", "竞争性行业适用 FCFF 折现")
        if characteristics.get("is_natural_resource"):
            add("NAV", "资源储备的价值需单独评估")

    if characteristics.get("has_dividend"):
        add("DDM", "分红稳定，DDM 可作为交叉验证")

    if not recs:
        add("FCFF", "默认使用 FCFF（竞争性企业的通用框架）")

    return recs


# ==================== 二、财务健康六项危险信号 ====================
# 来源：晨星多尔西《股市真规则》财务健康检查 + 方锦财财报造假识别
FINANCIAL_HEALTH_SIGNALS = {
    "ar_growth_exceeds_revenue": {
        "name": "应收账款增速远超营收",
        "threshold": "应收账款增速 > 营收增速 + 15个百分点",
        "severity": "critical",
        "explanation": "赊销压货或提前确认收入的典型信号",
        "source": "《财务诡计》2.1 提前确认销售收入",
    },
    "negative_operating_cashflow": {
        "name": "经营现金流持续为负",
        "threshold": "连续 2 个报告期经营净现金流 < 0，且与净利润严重背离",
        "severity": "critical",
        "explanation": "利润没有现金支撑，盈利质量存疑",
        "source": "《财务诡计》提前确认销售收入·造假的蛛丝马迹",
    },
    "cashflow_vs_profit_mismatch": {
        "name": "经营净现金流与利润严重不匹配",
        "threshold": "经营现金流/净利润 < 0.5 且连续 2 期",
        "severity": "warning",
        "explanation": "中国上市公司常见，需排查收入确认政策",
        "source": "《财务诡计》造假的蛛丝马迹",
    },
    "related_party_abnormal": {
        "name": "关联交易异常",
        "threshold": "关联销售/采购占比 > 30% 且毛利率显著偏离同行",
        "severity": "critical",
        "explanation": "可能通过关联方虚增收入或调节利润",
        "source": "证券稽查眼中的财务操纵",
    },
    "ar_turnover_deterioration": {
        "name": "应收账款周转天数大幅增长",
        "threshold": "周转天数同比增加 > 20% 或放宽收款条件",
        "severity": "warning",
        "explanation": "放宽信用政策换取收入，收入质量下降",
        "source": "《财务诡计》造假的蛛丝马迹",
    },
    "inventory_pledge_or_writeoff": {
        "name": "存货成本注销后毛利率显著增加",
        "threshold": "大额存货跌价准备计提 + 毛利率异常上升",
        "severity": "critical",
        "explanation": "通过洗掉成本虚增毛利",
        "source": "《财务诡计》大数据视角的财务报表",
    },
    "seasonal_profit_stability": {
        "name": "同行业绩大幅起落时公司盈利始终稳定",
        "threshold": "行业波动 > 20% 而公司净利率波动 < 3%",
        "severity": "warning",
        "explanation": "疑似通过会计调节平滑利润",
        "source": "《财务诡计》大数据视角的财务报表",
    },
    "receivable_recourse_disclosed": {
        "name": "报表附注披露带追索权的应收账款",
        "threshold": "定性信号：附注存在带追索权应收账款",
        "severity": "warning",
        "explanation": "可能将融资款伪装为经营现金流入",
        "source": "《财务诡计》2.7 现金流造假的逻辑",
    },
    "cashflow_exceeds_revenue": {
        "name": "经营现金流规模显著超过销售收入和成本",
        "threshold": "经营现金流 > 营收 × 1.5 且存货/应收无法解释",
        "severity": "critical",
        "explanation": "可能存在融资现金流入错记为经营现金流入",
        "source": "《财务诡计》2.7 现金流造假的逻辑",
    },
    "ceo_asset_writeoff": {
        "name": "新任CEO上任前后的巨额资产注销",
        "threshold": "定性信号：高管更替同期大额资产减值",
        "severity": "warning",
        "explanation": "可能为后续业绩腾挪空间",
        "source": "《财务诡计》大数据视角的财务报表",
    },
}


# ==================== 三、会计操纵十三招 ====================
# 来源：欧阳良宜《公司金融》会计操纵十三招（引自《财务诡计》）
ACCOUNTING_MANIPULATION_13 = [
    {"category": "收入支出类", "name": "提前确认未来销售收入", "detection": "经营净现金流与利润严重不匹配"},
    {"category": "收入支出类", "name": "推迟记录当期费用", "detection": "净利润率异常高于同行"},
    {"category": "收入支出类", "name": "虚构销售收入", "detection": "应收账款增速远超营收"},
    {"category": "收入支出类", "name": "挥泪大甩卖拉收入", "detection": "毛利率与存货周转同步异常"},
    {"category": "收入支出类", "name": "故意遗漏会计项目", "detection": "报表附注披露口径变更"},
    {"category": "收入支出类", "name": "推迟确认当期销售收入", "detection": "季度收入分布异常均匀"},
    {"category": "收入支出类", "name": "提前记录未来费用", "detection": "跨期费用递延"},
    {"category": "现金流类", "name": "将融资现金流入错记为经营现金流入", "detection": "经营现金流异常高于营收"},
    {"category": "现金流类", "name": "将正常经营现金流出记录为投资活动", "detection": "投资活动现金流长期大额流出"},
    {"category": "现金流类", "name": "借助收购或处置业务夸大经营活动现金流", "detection": "并购当期现金流异常"},
    {"category": "现金流类", "name": "借助不可持续的业务夸大经营活动现金流", "detection": "非经常损益占比过高"},
    {"category": "核心指标类", "name": "提供夸大业绩的误导性指标（ARPU、同店增长）", "detection": "非GAAP指标与GAAP背离"},
    {"category": "核心指标类", "name": "歪曲资产负债表指标掩盖经营业绩下滑", "detection": "资产结构突变"},
]


# ==================== 四、护城河五类 ====================
# 来源：晨星多尔西《股市真规则》
MOAT_TYPES = {
    "无形资产": {
        "signals": ["品牌溢价（毛利率高于同行5pct以上）", "专利/牌照/配方", "特许经营权"],
        "durability": "强（消费品牌护城河通常持久）",
    },
    "转换成本": {
        "signals": ["客户迁移成本高", "系统深度嵌入业务流程", "数据/工作流沉淀"],
        "durability": "中强（B2B软件/平台）",
    },
    "网络效应": {
        "signals": ["用户增长自我强化", "双边市场", "份额随时间集中"],
        "durability": "最强（但需警惕政策反垄断）",
    },
    "成本优势": {
        "signals": ["规模经济（单位成本持续下降）", "范围经济", "独特地理位置/资源", "工艺优势"],
        "durability": "中（会被技术变革颠覆）",
    },
    "高效分销系统": {
        "signals": ["渠道效率高于同行", "直营占比高", "库存周转快"],
        "durability": "中（强品牌可复制时失效）",
    },
}


# ==================== 五、P/E 三段拆分框架 ====================
# 来源：张平《宏观展望、产业演进与价值创造》
PE_DECOMPOSITION = {
    "formula": "P/E = 行业基础P/E + 运营P/E + 技术P/E + 商业模式P/E + 未来增长机会P/E",
    "components": {
        "行业基础P/E": {
            "driver": "宏观和产业要素的叠加（通过同行业可比公司P/E抽离）",
            "how_to_measure": "行业中位数 PE，剔除异常值",
        },
        "运营P/E": {
            "driver": "不同经营方法带来的估值溢价",
            "how_to_measure": "毛利率、周转率、费用率等运营指标对标同业",
        },
        "技术P/E": {
            "driver": "不同技术水平带来的溢价",
            "how_to_measure": "研发强度、产品迭代速度、技术壁垒对标",
        },
        "商业模式P/E": {
            "driver": "不同商业模式带来的估值差异",
            "how_to_measure": "通过已有案例库总结不同模式对应的P/E",
        },
        "未来增长机会P/E": {
            "driver": "隐含增长价值 PVGO",
            "how_to_measure": "P = EPS/R + PVGO（朱武祥，2001）",
        },
    },
    "unseen_factors": [
        {"name": "企业家能力", "desc": "新组合、技术创新冲动和洞见未查之需求——有定义企业价值空间的能力"},
        {"name": "数据AI化的多种可能性", "desc": "数据AI化形成持续创新的新台阶"},
        {"name": "嵌入经济社会网络的期权", "desc": "创新优势物种的商业模式期权"},
    ],
    "key_insight": (
        "国际科技公司隐含增长价值通常在55%以上，国内公司在80%以上，"
        "明显高于国际——意味着A股的成长溢价里很大一块是「预期」而非「兑现」，"
        "分析时必须区分「故事」与「数字」的兑现进度"
    ),
}


# ==================== 六、杜邦分析 ROE 拆解 ====================
# 来源：方锦财 CBWYTZ 经营分析体系
DUPONT_FORMULA = {
    "roe": "ROE = 净利率 × 总资产周转率 × 权益乘数",
    "components": {
        "净利率": {
            "meaning": "盈利能力",
            "decompose": "毛利率 - 期间费用率 - 税率影响",
            "benchmark": "与同行业、同商业模式对比",
            "signal": "毛利率提升来自提价还是缩成本？可持续性差异极大",
        },
        "总资产周转率": {
            "meaning": "运营效率",
            "decompose": "收入 / 总资产",
            "benchmark": "轻资产公司应高于重资产公司",
            "signal": "周转率持续下降 = 资产端效率恶化",
        },
        "权益乘数": {
            "meaning": "财务杠杆",
            "decompose": "总资产 / 净资产",
            "benchmark": "一般 1-3 倍，超过 4 倍需警惕",
            "signal": "杠杆高 + ROE 高 = 可能靠加杠杆而非经营改善",
        },
    },
    "quality_check": [
        "ROE 提升是靠净利率、周转率还是加杠杆？三者质量差异极大",
        "经营现金流/净利润 是否 ≥ 0.8（利润含金量）",
        "扣非净利润占比（是否靠非经常性损益）",
        "ROE 与 ROIC 的差值（是否为资本效率问题）",
    ],
}


# ==================== 七、成长性分析框架 ====================
# 来源：晨星多尔西《股市真规则》+ EMBA 宏观经济
GROWTH_ANALYSIS = {
    "growth_sources": [
        {"type": "内生增长", "desc": "现有业务的市场份额提升或渗透率提高", "quality": "高"},
        {"type": "外延增长", "desc": "并购、产能扩张、新业务线", "quality": "需甄别（协同真伪）"},
        {"type": "价格提升", "desc": "提价能力（品牌/供需）", "quality": "高但有天花板"},
        {"type": "成本下降", "desc": "规模效应/工艺改进/原材料下降", "quality": "中（周期性）"},
    ],
    "lifecycle": {
        "导入期": "特征：市场小、增长快、盈利不确定。估值方法：EV/Sales 或期权定价",
        "成长期": "特征：增速高、竞争加剧、需大量资本。估值方法：PEG + 成长空间测算",
        "成熟期": "特征：增速放缓、现金流稳定。估值方法：DCF/FCFF + DDM",
        "衰退期": "特征：负增长、产能过剩。估值方法：清算价值 NAV + 周期位置",
    },
    "seven_year_itch": (
        "多年实证研究显示科技企业上市时隐含未来7年行业成长的贴现，"
        "需重点监控上市后第5-7年的成长兑现情况"
    ),
}


# ==================== 八、管理层三维评估 ====================
# 来源：晨星多尔西《股市真规则》管理层评估
MANAGEMENT_EVALUATION = {
    "ability": {
        "name": "能力",
        "questions": [
            "管理层的战略与实际资源配置是否一致？",
            "是否在优势业务上持续加码、劣势业务上收缩？",
            "资本配置记录：过去5年重大投资的回报率如何？",
        ],
    },
    "integrity": {
        "name": "诚信",
        "questions": [
            "承诺是否兑现？（看历史承诺与实际）",
            "是否有过会计差错更正、监管问询？",
            "信息披露是否清晰透明，避免话术式披露？",
        ],
    },
    "shareholder_alignment": {
        "name": "股东导向",
        "questions": [
            "是否重视分红与回购？",
            "是否频繁股权融资稀释股东？",
            "管理层持股比例与股价利益绑定程度？",
        ],
    },
}


# ==================== 九、风险信号清单 ====================
# 来源：方锦财实战框架 + 宏观政策风险
RISK_CATEGORIES = {
    "宏观风险": ["宏观经济周期下行", "货币政策收紧/流动性收紧", "汇率大幅波动", "通胀超预期"],
    "政策风险": ["行业政策转向（如集采、限价）", "监管新规冲击", "产业政策不确定性", "税收政策变化"],
    "公司风险": ["财务造假信号（见财务健康清单）", "管理层变动/治理动荡", "大股东质押风险", "商誉减值风险"],
    "行业风险": ["产能过剩/价格战", "技术路线变革（被颠覆）", "上下游集中度过高", "替代品威胁"],
    "市场风险": ["估值处于历史高位", "拥挤交易（机构持仓集中）", "流动性风险", "系统性风险"],
}


# ==================== 十、分析维度定义（对应 7 维雷达升级） ====================
ANALYSIS_DIMENSIONS_V2 = {
    "technical": {
        "name": "技术面",
        "weight": 0.15,
        "sub_items": ["趋势结构（MA5/10/20 排列）", "动量（多周期收益率）", "波动率（振幅/ATR）", "量价配合", "关键位（支撑压力）"],
        "data_source": "K线（新浪日K/分钟K）",
    },
    "valuation": {
        "name": "估值面",
        "weight": 0.20,
        "sub_items": ["PE/PB/PS/EV-EBITDA 分位", "适用估值方法识别", "P/E 三段拆解", "DCF 内在价值与安全边际", "同业横向对比"],
        "data_source": "行情 + 可比公司",
        "note": "新增维度，源自 EMBA 估值体系",
    },
    "fundamental": {
        "name": "基本面",
        "weight": 0.18,
        "sub_items": ["营收/净利润增速", "杜邦 ROE 三因子拆解", "毛利率与净利率趋势", "现金流含金量", "负债结构与偿债能力"],
        "data_source": "财报三表",
    },
    "quality": {
        "name": "财务健康",
        "weight": 0.12,
        "sub_items": ["六项危险信号排查", "现金流/利润匹配度", "应收账款质量", "关联交易", "商誉与减值风险"],
        "data_source": "财报 + 附注",
        "note": "新增维度，源自《财务诡计》",
    },
    "moat": {
        "name": "护城河",
        "weight": 0.10,
        "sub_items": ["护城河类型识别", "护城河持续性", "同业份额变化", "定价权证据（毛利率溢价）"],
        "data_source": "同业对比 + 行业数据",
        "note": "新增维度，源自晨星五维",
    },
    "fund_flow": {
        "name": "资金面",
        "weight": 0.12,
        "sub_items": ["北向资金净流入", "主力资金流向", "量比换手", "大宗交易", "融资融券余额"],
        "data_source": "资金流接口",
    },
    "sentiment": {
        "name": "情绪面",
        "weight": 0.05,
        "sub_items": ["新闻舆情情感", "研报评级分布", "社交热度", "市场宽度"],
        "data_source": "情报采集",
    },
    "policy": {
        "name": "政策面",
        "weight": 0.05,
        "sub_items": ["行业政策方向", "政策催化时点", "监管风险"],
        "data_source": "政策资讯",
    },
    "market": {
        "name": "大盘环境",
        "weight": 0.03,
        "sub_items": ["指数趋势", "市场宽度", "风险偏好", "流动性"],
        "data_source": "指数行情",
    },
}


def build_full_framework() -> Dict[str, Any]:
    """导出完整分析框架（供 API/前端展示与方法论追溯）"""
    return {
        "valuation_methods": VALUATION_METHOD_MATRIX,
        "financial_health_signals": FINANCIAL_HEALTH_SIGNALS,
        "accounting_manipulation": ACCOUNTING_MANIPULATION_13,
        "moat_types": MOAT_TYPES,
        "pe_decomposition": PE_DECOMPOSITION,
        "dupont": DUPONT_FORMULA,
        "growth_analysis": GROWTH_ANALYSIS,
        "management": MANAGEMENT_EVALUATION,
        "risk_categories": RISK_CATEGORIES,
        "dimensions": ANALYSIS_DIMENSIONS_V2,
    }
