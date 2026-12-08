"""
新闻与情报服务模块

为「深度研判」和「历史推演」提供新闻输入：
    1. 公司新闻 —— 东方财富个股新闻搜索（0.17s，含标题/摘要/来源/日期）
    2. 董通日报 —— ima 知识库「Macmini」库里的每日全网信息采集（58 信源交叉验证）
    3. 产业链传导 —— 基于新闻做多级产业链推理（AI→算力→设备→电力→原材料→成本端）

设计要点：
    · 所有新闻带来源与时间，不确定就标注不确定
    · 产业链图谱是静态知识 + 动态新闻匹配，LLM 负责判断传导强度
    · 董通日报通过 ima MCP 抓取（本地 Agent 侧），后端提供落盘读取通道
"""

import json
import os
import re
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from app.core.cache import cache_get, cache_set
from app.core.paths import data_dir

CACHE_KEY_NEWS = "news:stock:{code}"
NEWS_TTL = 1800  # 30 分钟


# ==================== 产业链图谱 ====================
# 节点：行业关键词 → {上游: [...], 下游: [...], 传导逻辑}
# 用于把一条新闻拆成「谁受益、谁受损」的链条
SUPPLY_CHAIN_GRAPH: Dict[str, Dict[str, Any]] = {
    "AI算力": {
        "keywords": ["AI", "算力", "大模型", "GPU", "英伟达", "数据中心", "智算", "推理", "训练"],
        "upstream": ["GPU/AI芯片", "光模块", "服务器", "液冷", "PCB", "存储芯片", "电源"],
        "downstream": ["电力设备", "IDC", "运营商", "软件服务"],
        "cost_drivers": ["铜", "电", "锡", "稀土"],
        "logic": "AI 需求爆发 → 算力硬件订单增加 → 上游芯片/光模块/服务器受益 → "
                 "机房电力与散热需求上升 → 电力设备与铜等原材料需求上升 → "
                 "用铜/用电企业的成本端承压（毛利率受挤压）",
    },
    "新能源": {
        "keywords": ["新能源", "光伏", "储能", "锂电", "电池", "风电", "氢能", "充电桩"],
        "upstream": ["锂矿", "正极材料", "负极材料", "电解液", "隔膜", "硅料", "多晶硅"],
        "downstream": ["整车", "电站运营", "电网", "家居储能"],
        "cost_drivers": ["碳酸锂", "铜", "铝", "多晶硅"],
        "logic": "装机需求增长 → 组件/电池排产提升 → 上游材料价格易涨 → "
                 "中游制造毛利率波动 → 下游电站与整车成本上升",
    },
    "医药": {
        "keywords": ["创新药", "医药", "集采", "医保", "CXO", "疫苗", "License-out"],
        "upstream": ["原料药", "CXO", "实验耗材"],
        "downstream": ["医院", "药店", "商业"],
        "cost_drivers": ["原材料", "研发费用"],
        "logic": "政策（集采/医保）变动 → 中游药企价格与毛利承压或释放 → "
                 "上游 CXO 订单与原料需求同步变化",
    },
    "地产链": {
        "keywords": ["地产", "楼市", "限购", "房贷", "保交楼", "土拍", "房价"],
        "upstream": ["水泥", "钢材", "玻璃", "工程机械"],
        "downstream": ["家电", "家居", "建材", "物业", "银行"],
        "cost_drivers": ["钢材", "水泥", "玻璃"],
        "logic": "地产销售与开工回升 → 上游建材与工程机械需求改善 → "
                 "家居家电装修链需求滞后受益；若仅融资宽松而销售未起，则建材弹性有限",
    },
    "消费": {
        "keywords": ["消费", "以旧换新", "国补", "社零", "补贴", "促消费"],
        "upstream": ["食品饮料", "家电", "汽车", "纺织服饰"],
        "downstream": ["零售", "电商", "餐饮", "旅游"],
        "cost_drivers": ["原材料", "物流"],
        "logic": "补贴/以旧换新落地 → 家电汽车销量提升 → 上游排产与原材料需求增加 → "
                 "渠道端受益分化取决于谁能把补贴做成可复制门店动作",
    },
    "出口链": {
        "keywords": ["出口", "关税", "海外", "汇率", "海运费", "订单转移", "东南亚"],
        "upstream": ["纺织服装", "家电", "机械设备", "电子"],
        "downstream": ["外贸", "港口物流", "跨境电商"],
        "cost_drivers": ["海运费", "原材料", "汇率"],
        "logic": "关税/汇率/运费三头收紧 → 出口链毛利率与订单能见度下降 → "
                 "产能向东南亚转移，国内上游需求同步走弱",
    },
    "资源周期": {
        "keywords": ["铜价", "油价", "煤炭", "大宗", "涨价", "减产", "库存", "OPEC", "铜", "原油"],
        "upstream": ["矿业", "油气开采"],
        "downstream": ["电力", "化工", "机械", "有色加工", "家电"],
        "cost_drivers": ["铜", "原油", "煤炭", "天然气"],
        "logic": "资源涨价 → 中游制造（化工/机械/有色加工/家电）成本上升 → "
                 "毛利率承压；资源股自身盈利弹性最大；电力成本上行压制火电盈利",
    },
    "半导体": {
        "keywords": ["半导体", "芯片", "晶圆", "光刻", "存储", "封测", "国产替代"],
        "upstream": ["设备", "材料", "EDA", "硅片"],
        "downstream": ["消费电子", "汽车电子", "服务器", "工控"],
        "cost_drivers": ["硅", "电子特气", "电力"],
        "logic": "国产替代/AI 存储需求 → 设备与材料订单增加 → 上游国产化率提升；"
                 "但产能扩张会加剧中游价格竞争，压缩毛利",
    },
    "金融地产": {
        "keywords": ["降准", "降息", "LPR", "社融", "信贷", "货币政策", "国补", "化债"],
        "upstream": ["银行", "券商", "保险"],
        "downstream": ["地产", "基建", "消费"],
        "cost_drivers": ["利率", "不良率"],
        "logic": "货币政策宽松 → 银行息差与保险投资收益承压 → 券商受益于成交放大 → "
                 "地产与基建链获得估值修复（基本面需销售数据验证）",
    },
    "军工": {
        "keywords": ["军工", "国防", "军贸", "航天", "导弹", "装备"],
        "upstream": ["特种材料", "元器件"],
        "downstream": ["主机厂", "军贸代理"],
        "cost_drivers": ["原材料", "汇率"],
        "logic": "地缘冲突 → 军贸订单与补库需求 → 主机厂订单增加 → "
                 "上游特种材料与元器件放量",
    },
}

# 反向：行业关键词 → 归属的产业链主题
_INDUSTRY_TO_THEME: Dict[str, List[str]] = {
    "电池": ["新能源"], "光伏设备": ["新能源"], "风电设备": ["新能源"],
    "能源金属": ["新能源"], "电池化学品": ["新能源"], "电机": ["新能源"],
    "软件开发": ["AI算力"], "计算机设备": ["AI算力", "半导体"],
    "通信设备": ["AI算力"], "光模块": ["AI算力"], "半导体": ["半导体"],
    "元件": ["半导体"], "光学光电子": ["半导体"], "消费电子": ["半导体"],
    "化学制品": ["资源周期"], "石油石化": ["资源周期"], "有色金属": ["资源周期"],
    "煤炭": ["资源周期"], "贵金属": ["资源周期"], "工业金属": ["资源周期"],
    "白色家电": ["消费"], "黑色家电": ["消费"], "小家电": ["消费"],
    "家电零部件": ["消费"], "汽车整车": ["消费", "新能源"], "汽车零部件": ["新能源"],
    "商贸零售": ["消费"], "食品饮料": ["消费"], "白酒": ["消费"],
    "房地产开发": ["地产链"], "装修建材": ["地产链"], "水泥建材": ["地产链"],
    "工程建设": ["地产链"], "家居用品": ["地产链"], "银行": ["金融地产"],
    "证券": ["金融地产"], "保险": ["金融地产"], "房地产服务": ["地产链"],
    "医药生物": ["医药"], "化学制药": ["医药"], "生物制品": ["医药"],
    "医疗器械": ["医药"], "中药": ["医药"], "医药商业": ["医药"],
    "国防军工": ["军工"], "航天航空": ["军工"], "军工电子": ["军工"],
    "纺织服装": ["出口链"], "家用电器": ["出口链"], "通用设备": ["出口链"],
    "机械设备": ["出口链"], "小家电": ["出口链"], "包装材料": ["出口链"],
    "电力": ["AI算力", "资源周期"], "电网设备": ["AI算力"], "燃气": ["资源周期"],
    "互联网": ["AI算力"], "软件服务": ["AI算力"], "资讯科技": ["AI算力"],
    "家庭电器及用品": ["消费"], "汽车": ["消费"], "食物饮品": ["消费"],
    "原材料": ["资源周期"], "石油及天然气": ["资源周期"],
    "软件服务": ["AI算力"], "物业服务": ["地产链"], "地产": ["地产链"],
}


def themes_for_industry(industry: Optional[str]) -> List[str]:
    """行业 → 产业链主题"""
    if not industry:
        return []
    ind = industry.strip()
    if ind in _INDUSTRY_TO_THEME:
        return list(_INDUSTRY_TO_THEME[ind])
    for key, themes in _INDUSTRY_TO_THEME.items():
        if key in ind:
            return list(themes)
    return []


def themes_for_keywords(keywords: List[str]) -> List[str]:
    """关键词集合 → 产业链主题（按命中关键词数排序）"""
    if not keywords:
        return []
    text = " ".join(keywords)
    scored: List[tuple] = []
    for name, cfg in SUPPLY_CHAIN_GRAPH.items():
        hits = [k for k in cfg["keywords"] if k and k in text]
        if hits:
            scored.append((len(hits), name, hits))
    scored.sort(reverse=True)
    return [{"theme": n, "hits": h} for _, n, h in scored]


class NewsService:
    """新闻服务"""

    # ==================== 个股新闻 ====================
    async def get_stock_news(self, stock_code: str, name: Optional[str] = None,
                             limit: int = 12) -> List[Dict[str, Any]]:
        """
        拉取个股相关新闻（东财，含标题/摘要/来源/时间）

        策略：优先用公司简称搜（代码搜会混入泛财经新闻），
        再用简称/代码做相关性过滤，只保留真正提到该公司的条目。
        """
        cache_key = CACHE_KEY_NEWS.format(code=stock_code)
        cached = await cache_get(cache_key)
        if cached:
            return cached

        pure = (stock_code or "").split(".")[0]
        # 关键词优先级：公司简称 > 代码
        queries = []
        if name:
            clean = name.replace("－", "-").replace("—", "-").strip()
            # 去掉后缀标记：-W / -S / -B / -R
            clean = re.sub(r"-(W|S|B|R|SW)$", "", clean).strip()
            if clean and clean != name:
                queries.append(clean)
            queries.append(name)
        queries.append(pure)

        rows: List[Dict[str, Any]] = []
        seen_codes = set()
        for kw in queries:
            if not kw:
                continue
            got = await self._search_em_news(kw, limit=limit * 2)
            for r in got:
                c = str(r.get("code") or "")
                if c in seen_codes:
                    continue
                seen_codes.add(c)
                rows.append(r)
            if len(rows) >= limit * 2:
                break

        # 相关性过滤：标题或摘要里必须出现公司名/简称/代码
        rel = self._filter_relevant(rows, name, pure)

        out: List[Dict[str, Any]] = []
        for r in rel[:limit]:
            title = str(r.get("title") or "").strip()
            if not title:
                continue
            out.append({
                "title": title,
                "content": str(r.get("content") or "").strip()[:300],
                "date": str(r.get("date") or ""),
                "media": str(r.get("mediaName") or ""),
                "url": str(r.get("url") or ""),
                "source": "东方财富个股新闻",
            })

        await cache_set(cache_key, out, ttl=NEWS_TTL)
        return out

    @staticmethod
    async def _search_em_news(keyword: str, limit: int = 20) -> List[Dict[str, Any]]:
        """东方财富新闻搜索（原始返回）"""
        try:
            import httpx

            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.get(
                    "https://search-api-web.eastmoney.com/search/jsonp",
                    params={
                        "cb": "",
                        "param": json.dumps({
                            "uid": "", "keyword": keyword, "type": ["cmsArticleWebOld"],
                            "client": "web", "clientType": "web", "clientVersion": "curr",
                            "param": {"cmsArticleWebOld": {
                                "searchScope": "default", "sort": "time",
                                "pageIndex": 1, "pageSize": limit,
                                "preTag": "", "postTag": "",
                            }},
                        }),
                        "_": "1",
                    },
                    headers={"User-Agent": "Mozilla/5.0"},
                )
                data = resp.json()
            return ((data.get("result") or {}).get("cmsArticleWebOld")) or []
        except Exception as e:
            print(f"[NewsService] 新闻搜索失败 {keyword}: {e}")
            return []

    @staticmethod
    def _filter_relevant(rows: List[Dict[str, Any]], name: Optional[str],
                         pure: str) -> List[Dict[str, Any]]:
        """
        按公司名/代码过滤相关性

        分两档：
            A 档 —— 标题直接含公司简称/代码（强相关，优先）
            B 档 —— 摘要含公司名（弱相关，补充）
        ETF 行情类噪音（标题含"ETF"且不含公司名）会被 B 档规则剔除。
        """
        if not name:
            return rows
        clean = name.replace("－", "-").replace("—", "-").strip()
        short = re.sub(r"-(W|S|B|R|SW)$", "", clean).strip()
        keys = {k for k in [short, clean, pure] if k and len(k) >= 2}
        # 前 2 字简写（如"宁德时代"→"宁德"）
        if len(short) >= 3:
            keys.add(short[:2])

        strong, weak = [], []
        for r in rows:
            title = str(r.get("title") or "")
            content = str(r.get("content") or "")
            in_title = any(k in title for k in keys)
            in_content = any(k in content for k in keys)
            if in_title:
                strong.append(r)
            elif in_content:
                # B 档：摘要提及但标题是泛财经 → 排除 ETF/指数行情类噪音
                if "ETF" in title or "指数" in title and "成分" not in title:
                    continue
                weak.append(r)
        return strong + weak

    # ==================== 董通日报 ====================
    async def get_dongtong_daily(self, days: int = 3) -> List[Dict[str, Any]]:
        """
        读取本地落盘的董通日报（由 ima 侧同步到 data/dongtong/ 目录）

        文件命名：董通日报_YYYY-MM-DD.md
        """
        base_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
            str(data_dir()), "dongtong")
        if not os.path.isdir(base_dir):
            return []
        out: List[Dict[str, Any]] = []
        for fn in sorted(os.listdir(base_dir), reverse=True)[:days * 2]:
            if not fn.endswith(".md"):
                continue
            path = os.path.join(base_dir, fn)
            try:
                with open(path, "r", encoding="utf-8") as f:
                    text = f.read()
            except Exception:
                continue
            out.append({
                "date": fn.replace("董通日报_", "").replace(".md", ""),
                "file": path,
                "text": text,
                "items": self._parse_dongtong(text),
            })
            if len(out) >= days:
                break
        return out

    @staticmethod
    def _parse_dongtong(text: str) -> List[Dict[str, str]]:
        """
        解析董通日报正文 → 结构化要闻条目

        版式特征（2026-10-29 定稿版）：
            「今 夜 发 生」「三 大 焦 点」「产业 与 经营」「AI 与 科 技」
            「国际 地缘 与 大宗」「董 通 观 察」等栏目，条目为「标题 + 正文」
        """
        items: List[Dict[str, str]] = []
        # 按空行切段，保留含来源标注的段落
        for block in re.split(r"\n\s*\n", text):
            b = block.strip()
            if len(b) < 30:
                continue
            # 来源行特征：「来源：」或「新华社」/「Reuters」等 + 日期
            if not re.search(r"(来源[:：]|新华社|路透|Reuters|CNBC|中新经纬|第一财经|证券时报|"
                             r"人民日报|经济日报|中国证券报|界面新闻|华尔街|智通财经|"
                             r"10-\d{2}|09-\d{2}|\d{2}-\d{2})", b):
                continue
            lines = [l.strip() for l in b.split("\n") if l.strip()]
            if not lines:
                continue
            title = lines[0][:120]
            body = " ".join(lines[1:])[:400]
            # 取来源与时间
            src = ""
            m = re.search(r"(来源[:：][^\n]{0,60})", b)
            if m:
                src = m.group(1)[:80]
            else:
                src = lines[-1][:80] if len(lines) > 1 else ""
            items.append({"title": title, "content": body, "source": src, "raw": b[:600]})
        return items[:80]

    # ==================== 产业链传导 ====================
    async def analyze_chain(
        self,
        news_items: List[Dict[str, Any]],
        industry: Optional[str] = None,
        stock_code: str = "",
    ) -> Dict[str, Any]:
        """
        基于新闻做产业链多级传导推理

        委托给 scenario_service.build_chain（与历史推演同一套结构与图谱）。
        """
        try:
            from app.services.scenario_service import scenario_service
            return await scenario_service.build_chain(news_items, industry)
        except Exception as e:
            print(f"[NewsService] 产业链传导失败: {e}")
            return {"themes": [], "chain": [], "nodes": [], "links": [],
                    "beneficiaries": [], "cost_pressure": [], "raw_hits": []}

    # ==================== 汇总 ====================
    async def gather(self, stock_code: str, name: Optional[str] = None,
                     industry: Optional[str] = None,
                     with_daily: bool = True) -> Dict[str, Any]:
        """汇总某标的的全部新闻输入（个股新闻 + 董通日报 + 产业链传导）"""
        stock_news = await self.get_stock_news(stock_code, name)
        daily: List[Dict[str, Any]] = []
        if with_daily:
            daily = await self.get_dongtong_daily(days=2)

        # 合并成统一条目做传导分析
        merged_news = list(stock_news)
        for d in daily:
            for it in d.get("items", [])[:25]:
                merged_news.append({
                    "title": it.get("title", ""),
                    "content": it.get("content", ""),
                    "date": d.get("date", ""),
                    "media": "董通日报",
                    "source": it.get("source", "董通日报"),
                })

        chain = await self.analyze_chain(merged_news, industry, stock_code)
        return {
            "stock_news": stock_news,
            "daily": [{"date": d["date"], "items": d.get("items", [])[:20]} for d in daily],
            "chain": chain,
            "total": len(merged_news),
        }


news_service = NewsService()
