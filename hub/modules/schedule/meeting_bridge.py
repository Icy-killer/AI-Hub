"""个人行程日历 · 会议纪要桥接（从「会议录音」模块取待办 / 决策）。

**为什么单独一个文件**
------------------
会议纪要在 ``meeting_*`` 表 + ``data/meeting/纪要/*.md|html`` 文件里，
而本模块在 ``schedule_*`` 表里。两边语义不同：纪要里的待办是
「某次会议里说的行动项」，本模块要的是「我要做的事」。

所以这里做的是**翻译**，不是搬运：
    纪要待办  →  可执行待办（时间化、责任人明确、关联到具体会）

**双数据源（2026-12-05 扩展）**
-------------------------------
纪要现在有两个来源，桥接必须都读得到：

1. **数据库** ``meeting_highlights``（kind='todo' / 'decision'）
   —— 本地录音生成的纪要，字段已结构化（owner/deadline/priority）。
2. **纪要文件** ``data/meeting/纪要/<base>.md`` / ``.html``
   —— 外部导入的纪要（微信输入法等）也会落到这里。
   ★ 优先解析 ``.md``（结构简单、含「事项/责任人/优先级/截止」表格），
     没有 ``.md`` 才退回 ``.html``。

**关键能力：相对时间解析**
--------------------------
纪要里的截止时间经常是「下周二」「月底前」「柜机新品会前」这种相对说法。
直接存字符串，日历上就排不出来。这里把它们**解析成具体日期**，
解析不了就保留原文并标成「时间未定」—— 不硬编。

**责任人与决策的识别**
---------------------
责任人线索：``王工``/``李工``/``顾哥``/``磊哥``（后缀 工/哥/总）、
``王伟斌（王工）``（姓名 + 括号称呼）、``项目经理``/``负责人``/``产品经理``。
待办线索：``待测``/``待定``/``未定``/``待推进``/``需同步``/``缺位``/``暂不可``/``跟进``。
决策线索：``口径``/``确认``/``拍板``/``定为``/``按…要求``/``达成共识``/``会上共识``。

★ **识别不出就标「未明确」，绝不瞎猜责任人和日期。**
"""
from __future__ import annotations

import html as _html
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from hub import db

#: 中文数字 → 数字
_CN_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6,
           "七": 7, "八": 8, "九": 9, "十": 10, "十一": 11, "十二": 12,
           "日": 7, "天": 7}

#: 星期
_WEEKDAY = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6,
             "天": 6}

#: 「未明确」占位 —— 识别不出来就用它，**不空字符串**（空 = 没解析过）
UNKNOWN = "未明确"


# ================================================================
# 数据模型
# ================================================================

@dataclass
class MeetingTodo:
    """从纪要里提炼出来的一条待办 / 决策。"""

    content: str
    owner: str = ""
    deadline_raw: str = ""
    deadline: str = ""          # 解析出的具体日期 YYYY-MM-DD
    deadline_note: str = ""     # 解析不出来时的说明
    priority: str = "中"
    session_id: int = 0
    session_title: str = ""
    session_date: str = ""
    meeting_ref: str = ""       # 「XX会前」这种指代
    source: str = "meeting"     # meeting-db | meeting-file
    source_path: str = ""       # 来自文件时的路径
    kind: str = "todo"          # todo | decision
    title: str = ""             # 来自文件时的分组标题

    def to_dict(self) -> dict[str, Any]:
        return {
            "content": self.content,
            "task": self.content,          # 前端字段名对齐
            "owner": self.owner,
            "deadline_raw": self.deadline_raw,
            "deadline": self.deadline,
            "deadline_note": self.deadline_note,
            "priority": self.priority,
            "session_id": self.session_id,
            "session_title": self.session_title,
            "session_date": self.session_date,
            "meeting_ref": self.meeting_ref,
            "source": self.source,
            "source_path": self.source_path,
            "kind": self.kind,
            "title": self.title,
        }


# ================================================================
# 中文数字 / 时间解析
# ================================================================

def _cn_to_int(s: str) -> int | None:
    """中文数字 → 阿拉伯数字。支持 两/十二/二十/廿三。"""
    if not s:
        return None
    if s.isdigit():
        return int(s)
    if s in _CN_NUM:
        return _CN_NUM[s]
    # 廿X = 20+X
    if s.startswith("廿") and len(s) == 2 and s[1] in _CN_NUM:
        return 20 + _CN_NUM[s[1]]
    # 三十 / 三十二 / 二十 / 二十三
    if len(s) == 2 and s[1] == "十":
        return _CN_NUM.get(s[0], 0) * 10
    if len(s) == 3 and s[1] == "十":
        tens = _CN_NUM.get(s[0], 0) * 10
        ones = _CN_NUM.get(s[2], 0)
        return tens + ones
    if len(s) == 3 and s[2] == "十":
        # 二十三
        tens = _CN_NUM.get(s[0], 0) * 10
        ones = _CN_NUM.get(s[1], 0)
        return tens + ones
    return None


def parse_deadline(text: str, base: date | None = None) -> tuple[str, str]:
    """把「下周二」「12月3日前」「月底前」解析成日期。

    返回 (YYYY-MM-DD 或 "", 说明)。
    解析不出来就返回 ("", "时间未定：<原文>") —— **不硬编**。
    """
    base = base or date.today()
    t = (text or "").strip()
    if not t:
        return "", ""

    # ---- 明确日期：12月3日 / 12/3 / 12.3 / 2026-12-03 ----
    #     ★ 数字与「月/日」之间允许有空格（真实纪要里常见「3 月 5 日」）
    m = re.search(r"(\d{4})\s*[-/年]\s*(\d{1,2})\s*[-/月]\s*(\d{1,2})", t)
    if m:
        y, mo, d = (int(x) for x in m.groups())
        try:
            return date(y, mo, d).isoformat(), ""
        except ValueError:
            pass
    m = re.search(r"(\d{1,2})\s*[月/.]\s*(\d{1,2})\s*[日号]?", t)
    if m:
        mo, d = int(m.group(1)), int(m.group(2))
        y = base.year
        try:
            cand = date(y, mo, d)
        except ValueError:
            cand = None
        if cand:
            # 已经过去 → 认为是明年
            if (cand - base).days < -180:
                cand = date(y + 1, mo, d)
            return cand.isoformat(), ""
    # ---- 中文数字日期：3月5日 / 三月五日 / 十一月下旬方向讨论前 ----
    m = re.search(r"([一二三四五六七八九十]{1,3})\s*月\s*([一二三四五六七八九十]{1,3})\s*[日号]", t)
    if m:
        mo = _cn_to_int(m.group(1))
        d = _cn_to_int(m.group(2))
        if mo and d and 1 <= mo <= 12 and 1 <= d <= 31:
            y = base.year
            try:
                cand = date(y, mo, d)
            except ValueError:
                cand = None
            if cand:
                if (cand - base).days < -180:
                    cand = date(y + 1, mo, d)
                return cand.isoformat(), ""
    # ---- 「下个月十号」/「本月十号」/「下月15号」 ----
    m = re.search(r"(下个?月|本月|这个月|次月)\s*([一二三四五六七八九十]{1,3}|\d{1,2})\s*[日号]", t)
    if m:
        which, num = m.group(1), m.group(2)
        day = _cn_to_int(num)
        if day and 1 <= day <= 31:
            off = 1 if which.startswith("下") else (1 if which in ("次月",) else 0)
            mth = base.month + off
            yr = base.year + (mth - 1) // 12
            mth = (mth - 1) % 12 + 1
            try:
                return date(yr, mth, day).isoformat(), ""
            except ValueError:
                pass
    # ---- 「十一月下旬」/「月底前」这类「月 + 上/中/下旬」 ----
    m = re.search(r"([一二三四五六七八九十]{1,3}|\d{1,2})月\s*(上旬|中旬|下旬)", t)
    if m:
        mo = _cn_to_int(m.group(1))
        if mo and 1 <= mo <= 12:
            part = m.group(2)
            day = {"上旬": 8, "中旬": 18, "下旬": 25}[part]
            yr, mth = base.year, mo
            try:
                cand = date(yr, mth, day)
            except ValueError:
                cand = None
            if cand:
                if (cand - base).days < -180:
                    cand = date(yr + 1, mth, day)
                return cand.isoformat(), ""
    # ---- 下周三 / 这周五 / 周一 ----
    m = re.search(r"(下下|下|这|本|上)?(?:个)?(?:周|星期|礼拜)([一二三四五六日天])", t)
    if m:
        pref = m.group(1) or ""
        wd = _WEEKDAY.get(m.group(2), 0)
        delta = (wd - base.weekday()) % 7
        if pref in ("下", "下下"):
            delta += 7 * (2 if pref == "下下" else 1)
        elif pref == "上":
            delta -= 7
        elif delta == 0:
            delta = 0        # 「周一」= 本周一
        target = base + timedelta(days=delta)
        return target.isoformat(), ""

    # ---- N 天后 / N 周后 ----
    m = re.search(r"(\d+|[一二三四五六七八九十]+)\s*(天|日|周|个?月)后", t)
    if m:
        n = _cn_to_int(m.group(1))
        unit = m.group(2)
        if n:
            if unit in ("天", "日"):
                return (base + timedelta(days=n)).isoformat(), ""
            if unit == "周":
                return (base + timedelta(days=7 * n)).isoformat(), ""
            if "月" in unit:
                mth = base.month + n
                yr = base.year + (mth - 1) // 12
                mth = (mth - 1) % 12 + 1
                day = min(base.day, 28)
                return date(yr, mth, day).isoformat(), ""

    # ---- 月底 / 月初 / 本月底 ----
    if "月底" in t or "月末" in t:
        mth = base.month + (1 if "下" in t else 0)
        yr = base.year + (mth - 1) // 12
        mth = (mth - 1) % 12 + 1
        last = 31
        for d in (31, 30, 29, 28):
            try:
                date(yr, mth, d)
                last = d
                break
            except ValueError:
                continue
        return date(yr, mth, last).isoformat(), ""
    if "月初" in t:
        mth = base.month + (1 if "下" in t else 0)
        yr = base.year + (mth - 1) // 12
        mth = (mth - 1) % 12 + 1
        return date(yr, mth, 1).isoformat(), ""

    # ---- 「X会前」：指代某场会 ----
    m = re.search(r"([一-龥A-Za-z0-9]{2,12}?会|发布会|会议|评审会|复盘会)前", t)
    if m:
        return "", f"「{m.group(1)}」之前"

    if "今天" in t:
        return base.isoformat(), ""
    if "明天" in t:
        return (base + timedelta(days=1)).isoformat(), ""
    if "后天" in t:
        return (base + timedelta(days=2)).isoformat(), ""

    return "", f"时间未定：{t}"


# ================================================================
# 责任人识别
# ================================================================

#: 称呼后缀 —— 「王工」「李工」「顾哥」「磊哥」「虎哥」
_TITLE_SUFFIX = ("工", "哥", "总", "姐", "老师", "经理", "主管")

#: 岗位角色（不是名字，但确实是责任人）
_ROLE_WORDS = (
    "项目经理", "产品经理", "项目负责人", "负责人", "对接人", "牵头人",
    "设计负责人", "技术负责人", "产品负责人", "业务负责人",
)

#: ★ 「责任人」「责任人」这类**元词**出现在句子里时，意思是
#: 「（这个）责任人（还没定）」，**不是**责任人的名字。
#: 所以「明确责任人」「落实责任人」→ 不能当 owner。
_META_ROLE_WORDS = ("责任人", "负责人", "跟进人", "owner", "Owner", "OWNER")

#: 会议纪要里常见的「泛指责任方」—— 部门/团队名也算责任人线索
#: ★ 只保留**部门级**名词；「渠道」「产品」这类是业务对象不是部门。
_ORG_HINTS = (
    "企划", "电商业务", "业务", "营销", "财务", "售后安装", "GTM", "内销",
    "研发", "设计", "供应链", "生产", "工厂", "公关", "市场",
    "销售", "客服", "法务", "人力", "行政", "运营", "物流",
    "海外营销", "国内营销", "售后", "产品企划", "柜机经营体",
)

#: ★ 常见中文姓氏 —— 用于「X工 / X哥 / X总 / X姐」的精确识别。
#:   有姓氏表限定 → 「叫上顾哥」抽到「顾哥」，「化工」不会被误判。
_SURNAMES = frozenset(
    "王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹彭曾"
    "肖田董袁潘于蒋蔡余杜叶程苏魏吕丁任沈姚卢姜崔钟谭陆汪范金石廖贾夏韦付"
    "方白邹孟熊秦邱江尹薛闫段雷侯龙史陶黎贺顾毛郝龚邵万钱严覃武戴莫孔向汤"
    "赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜戚谢"
    "邹喻柏水窦章云苏潘葛奚范彭郎鲁韦昌马苗凤花方俞任袁柳酆鲍史唐费廉岑薛"
    "雷贺倪汤滕殷罗毕郝邬安常乐于时傅皮卞齐康伍余元卜顾孟平黄和穆萧尹姚邵"
    "湛汪祁毛禹狄米贝明臧计伏成戴谈宋茅庞熊纪舒屈项祝董梁杜阮蓝闵席季麻强"
    "贾路娄危江童颜郭梅盛林刁钟徐邱骆高夏蔡田樊胡凌霍虞万支柯昝管卢莫房裘"
    "缪干解应宗丁宣贲邓郁单杭洪包诸左石崔吉钮龚程嵇邢滑裴陆荣翁荀羊於惠甄"
    "曲家封芮羿储靳汲邴糜松井段富巫乌焦巴弓牧隗山谷车侯宓蓬全郗班仰秋仲"
    "伊宫宁仇栾暴甘钭厉戎祖武符刘景詹束龙叶幸司韶郜黎蓟薄印宿白怀蒲邰从鄂"
    "索咸籍赖卓蔺屠蒙池乔阴鬱胥能苍双闻莘党翟谭贡劳逄姬申扶堵冉宰郦雍郤璩"
    "桑桂濮牛寿通边扈燕冀郏浦尚农温别庄晏柴瞿阎充慕连茹习宦艾鱼容向古易"
    "慎戈廖庾终暨居衡步都耿满弘匡国文寇广禄阙东欧沃利蔚越夔隆师巩厍聂晁勾"
    "敖融冷訾辛阚那简饶空曾毋沙乜养鞠须丰巢关蒯相查后荆红游竺权逯盖益桓公"
    # ★ 补充：真实纪要里出现过的姓氏（磊哥/栋哥/建伟/翠珍…）
    "磊栋锋鹏斌杰涛波宁颖敏静丽军勇刚伟鑫琳佳宁欣悦彤博阳晨曦"
)

#: 「未明确」这类占位词，识别到就当没识别到
_UNKNOWN_TOKENS = ("未明确", "待定", "未定", "—", "-", "无", "N/A", "n/a",
                    "TBD", "tbd", "暂无", "待确认")

#: ★ 常见双字词 —— 不是人名，但很容易被「2-3 字姓名」规则误判。
#: （比如「话题（会上个人建议）」里的「话题」）
_NOT_A_NAME = frozenset((
    "会议", "本次", "当前", "以上", "结论", "数据", "定价", "成本", "口径",
    "方案", "目标", "规则", "标准", "价格", "时间", "责任", "话题", "产品",
    "渠道", "业务", "市场", "客户", "用户", "团队", "部门", "领导", "同事",
    "问题", "内容", "状态", "结果", "方向", "背景", "说明", "备注", "重点",
    "建议", "计划", "行动", "任务", "项目", "流程", "步骤", "举措", "策略",
    "打法", "定位", "卖点", "亮点", "痛点", "卖点", "指标", "口径值",
    "数字", "数值", "比例", "范围", "边界", "条件", "前提", "假设", "共识",
    "分歧", "风险", "问题点", "关注", "重点项", "选项", "路径", "版本",
    # 产品系列名（容易和「XX负责」里的 XX 混淆）
    "空气机", "酷省电", "全面风", "无风感", "风尊", "先耀", "手板", "白板",
))


def _is_unknown(tok: str) -> bool:
    """判断一个词是不是「没识别出来」的占位。"""
    t = (tok or "").strip()
    if not t:
        return True
    return t in _UNKNOWN_TOKENS


def extract_owner(text: str, strict: bool = False) -> str:
    """从一句话里抽责任人。

    识别顺序（先具体后笼统）：
    1. ``王伟斌（王工）`` → ``王伟斌（王工）``（姓名 + 括号称呼，最可靠）
    2. ``王工``/``李工``/``顾哥``/``磊哥`` → 单个称呼
    3. ``项目经理``/``负责人`` → 岗位
    4. 部门名（``企划、电商业务`` → 部门清单）

    ★ **精确度优先**：宁可漏掉也不要误报。
    - ``明确责任人``/``落实责任人`` → 「责任人」是元词，**不算** owner
    - ``渠道``/``产品`` 这类业务对象 → **不算** owner

    ``strict=True`` 时**只认高置信度线索**（真姓名 / 称呼 / 明确岗位），
    部门名和「XX牵头」这种笼统的**不算** —— 用于「DB 里 owner 为空，
    试着从正文补」的场合，宁可留空也不要填个可能错的部门。

    识别不出来返回 ``""``（**不瞎猜**）。
    """
    t = (text or "").strip()
    if not t:
        return ""

    # 1) 姓名（括号称呼）：王伟斌（王工）/ 李伟雄（李工）
    m = re.search(r"([一-龥]{2,4})\s*[（(]([^）)]{1,40})[）)]", t)
    if m:
        name, alias = m.group(1), m.group(2).strip()
        # 括号里必须是「称呼型」才算责任人，否则可能是别的注解
        if alias and alias[-1] in _TITLE_SUFFIX and not _is_unknown(alias):
            return f"{name}（{alias}）"
        # 纯姓名（2-3 字），排除明显的非人名词
        if len(name) in (2, 3) and name not in _NOT_A_NAME:
            return name

    # 2) 称呼：姓 + 工/哥/总/姐
    #    ★ 用**常见姓氏表**限定 → 「叫上顾哥」里的「顾哥」能抽到，
    #      而「化工」「工作」这种不会误判。
    for m in re.finditer(r"[一-龥]{1,3}(工|哥|总|姐)", t):
        word = m.group(0)
        # 贪婪匹配可能多吞字（如「叫上顾哥」）→ 从右往左找姓氏起点
        for i in range(len(word) - 1, 0, -1):
            cand = word[i:]
            if len(cand) >= 2 and cand[0] in _SURNAMES:
                return cand
        if len(word) >= 2 and word[0] in _SURNAMES:
            return word[:2]

    # 3) 岗位角色（★ 排除「明确责任人」这种元词用法）
    for w in _ROLE_WORDS:
        if w in t:
            # 「明确责任人」「落实责任人」→ 元词，不是 owner
            pre = t[:t.find(w)]
            if any(k in pre for k in ("明确", "落实", "指定", "补充", "确定",
                                      "厘清", "明确各", "待定", "未")):
                continue
            return w

    # 4) 「XX牵头」/「XX负责」/「XX对接」
    #    ★ XX 限 2-4 字；不能是「责任人/负责人」这类元词；
    #      更不能是「与GTM盘点风尊三当」这种把动词一起吞进去的长串。
    for m in re.finditer(r"([一-龥A-Za-z]{2,4})(牵头|负责|对接|主导)", t):
        cand = m.group(0)
        if any(k in cand for k in _META_ROLE_WORDS):
            continue
        # XX 里若含常见动词/介词，说明吞多了 → 跳过
        if any(k in m.group(1) for k in ("与", "和", "并", "及", "等", "把",
                                         "由", "为", "在", "对", "从", "到",
                                         "盘点", "讨论", "确认", "确定")):
            continue
        if strict:
            return ""      # ★ strict：笼统的部门+动词不算高置信度
        return cand

    # 5) 部门清单（顿号/逗号分隔）
    if strict:
        return ""              # ★ strict：部门名不算高置信度
    orgs = [o for o in _ORG_HINTS if o in t]
    if not orgs:
        return ""
    if len(orgs) == 1:
        return orgs[0]
    # 多个部门 → 只取**相邻的、用顿号/逗号连起来**的那串
    # （「财务、业务、企划、GTM」✓；「与GTM盘点风尊三当前销售情况」✗）
    orgs.sort(key=lambda o: t.find(o))
    best: list[str] = []
    for o in orgs:
        if best:
            gap = t[t.find(best[-1]) + len(best[-1]):t.find(o)]
            if not re.fullmatch(r"[、，,和及与/\s]*", gap):
                continue
        best.append(o)
    if not best:
        return ""
    return "、".join(best)


# ================================================================
# 「X会前」→ 用会议库里那场会的真实日期解析
# ================================================================

def _known_meeting_dates() -> list[tuple[str, str]]:
    """会议名 → 日期。从数据库 + 纪要文件两边收集。

    用于把「柜机新品会前」这种指代解析成具体日期。
    """
    out: list[tuple[str, str]] = []
    try:
        rows = db.query(
            "SELECT title, meta_date FROM meeting_sessions "
            "WHERE trashed=0 AND COALESCE(meta_date,'') != ''")
        for r in rows:
            d = dict(r)
            t = (d.get("title") or "").strip()
            if t and d.get("meta_date"):
                out.append((t, str(d["meta_date"])[:10]))
    except Exception:
        pass
    # 纪要文件（外部导入的纪要也会在这里）
    d = _minutes_dir()
    if d.exists():
        try:
            for md in sorted(d.glob("*.md")):
                m = re.match(r"^(\d{4}-\d{2}-\d{2})", md.stem)
                if not m:
                    continue
                ttl = re.sub(r"^\d{4}-\d{2}-\d{2}\s*", "", md.stem).strip()
                if ttl:
                    out.append((ttl, m.group(1)))
        except OSError:
            pass
    return out


def _resolve_meeting_ref(ref: str, known: list[tuple[str, str]]
                         ) -> tuple[str, str]:
    """「柜机新品会」→ 那场会的日期。

    匹配策略：会议名里**包含** ref，或 ref 包含会议名。
    命中多条时取**最近的一场**（>= 基准日的优先）。

    找不到就返回 ("", "") —— 不猜。
    """
    if not ref or not known:
        return "", ""
    ref = ref.strip()
    cands: list[str] = []
    for name, mdate in known:
        if not name or not mdate:
            continue
        if ref in name or name in ref:
            # 名字越接近（公共前缀越长）越可信
            cands.append(mdate)
    if not cands:
        return "", ""
    cands.sort()
    return cands[-1], ""


def parse_deadline_with_refs(text: str, base: date | None = None,
                             known: list[tuple[str, str]] | None = None
                             ) -> tuple[str, str]:
    """``parse_deadline`` + 「X会前」用真实会议日期兜底。

    返回 (YYYY-MM-DD 或 "", 说明)。
    """
    dl, note = parse_deadline(text, base)
    if dl:
        return dl, note
    # 从说明里找「「XXX」之前」→ 查会议库
    m = re.search(r"「(.+?)」之前", note or "")
    if not m:
        return dl, note
    ref = m.group(1)
    if known is None:
        known = _known_meeting_dates()
    mdate, _ = _resolve_meeting_ref(ref, known)
    if mdate:
        # 「X会前」→ 那场会**前一天**（当天做不完）
        try:
            d = date.fromisoformat(mdate) - timedelta(days=1)
            return d.isoformat(), f"「{ref}」之前（{mdate} 前一天）"
        except ValueError:
            return mdate, f"「{ref}」当天（{mdate}）"
    return dl, note

#: 待办标记 —— 出现即认为是「待办」
_TODO_MARKERS = (
    "待测", "待定", "未定", "待推进", "待共创", "需同步", "缺位", "暂不可",
    "跟进", "待补", "待确认", "待拉通", "待明确", "待定", "待闭环", "待跟进",
    "需补", "需跟进", "需拉通", "需确认", "需落实", "待落实", "待输出",
    "需要补", "尚未", "未明确", "待沟通", "待对齐", "待评审", "待定档",
)

#: 决策标记 —— 出现即认为是「决策」
_DECISION_MARKERS = (
    "口径", "拍板", "定为", "达成共识", "会上共识", "明确为", "确认", "要求",
    "不作为", "暂不可", "定为", "结论", "不再", "统一按", "按财务",
)

#: 「待办型」标题（Markdown 表格所在的小节）
_TODO_SECTION = ("后续", "行动项", "待办", "落地", "跟进", "遗留", "安排",
                 "分工", "下一步", "计划")
_DECISION_SECTION = ("决策", "共识", "结论", "拍板", "确定", "定案")


def _looks_like_todo(text: str) -> bool:
    return any(w in text for w in _TODO_MARKERS)


def _looks_like_decision(text: str) -> bool:
    return any(w in text for w in _DECISION_MARKERS)


# ================================================================
# 数据库来源
# ================================================================

def _db_session_rows(days_back: int) -> list[dict[str, Any]]:
    """最近的会议场次（数据库来源）。"""
    cutoff = (date.today() - timedelta(days=days_back)).isoformat()
    rows = db.query(
        "SELECT id, title, meta_date, created_at, base FROM meeting_sessions "
        "WHERE trashed=0 AND archived=0 "
        "AND (meta_date >= ? OR created_at >= ?) "
        "ORDER BY COALESCE(NULLIF(meta_date,''), created_at) DESC",
        (cutoff, cutoff),
    )
    return [dict(r) for r in rows]


def _session_base_date(d: dict[str, Any]) -> date:
    """取会议日期当基准；录错成 2024 的（session 1）回落到 created_at。"""
    base = None
    if d.get("meta_date"):
        try:
            base = date.fromisoformat(str(d["meta_date"])[:10])
        except ValueError:
            base = None
    if base and (date.today() - base).days > 60:
        ca = str(d.get("created_at") or "")
        try:
            cb = date.fromisoformat(ca[:10])
            base = cb if (date.today() - cb).days <= 60 else date.today()
        except ValueError:
            base = date.today()
    return base or date.today()


def _db_todos(days_back: int, limit: int) -> list[MeetingTodo]:
    """从 ``meeting_highlights``（kind='todo'）读待办。"""
    out: list[MeetingTodo] = []
    known = _known_meeting_dates()
    for s in _db_session_rows(days_back):
        rows = db.query(
            "SELECT content, owner, deadline, priority, title, group_name "
            "FROM meeting_highlights WHERE session_id=? AND kind='todo' "
            "ORDER BY ord", (s["id"],))
        base = _session_base_date(s)
        for r in rows:
            d = dict(r)
            content = (d.get("content") or "").strip()
            if not content:
                continue
            owner = (d.get("owner") or "").strip()
            if _is_unknown(owner):
                # ★ DB 里 owner 为空/「未明确」→ **不猜**。
                #   只在正文里有**高置信度**线索（真姓名 / 称呼）时才补；
                #   部门名、岗位这种笼统词不算 —— 那是「参与者」不是「责任人」。
                owner = extract_owner(content, strict=True)
            dl_raw = (d.get("deadline") or "").strip()
            if _is_unknown(dl_raw):
                dl_raw = ""
            dl, note = parse_deadline_with_refs(dl_raw, base, known)
            if not dl:
                # ★ 正文里带日期也试试（DB 的 deadline 常常是空的）
                dl2, note2 = parse_deadline_with_refs(content, base, known)
                if dl2:
                    dl, note = dl2, note2
                    dl_raw = dl_raw or note2
            meeting_ref = ""
            m = re.search(r"([一-龥A-Za-z0-9]{2,12}?会|发布会|会议)前", dl_raw)
            if m:
                meeting_ref = m.group(1)
            out.append(MeetingTodo(
                content=content[:300],
                owner=owner,
                deadline_raw=dl_raw,
                deadline=dl,
                deadline_note=note,
                priority=(d.get("priority") or "").strip() or "中",
                session_id=int(s["id"]),
                session_title=(s.get("title") or "").strip(),
                session_date=str(s.get("meta_date") or "")[:10],
                meeting_ref=meeting_ref,
                source="meeting-db",
                source_path="",
                kind="todo",
                title=(d.get("title") or "").strip(),
            ))
            if len(out) >= limit:
                return out
    return out


def _db_decisions(days_back: int, limit: int) -> list[MeetingTodo]:
    """从 ``meeting_highlights``（kind='decision'）读决策。"""
    out: list[MeetingTodo] = []
    for s in _db_session_rows(days_back):
        rows = db.query(
            "SELECT content, owner, title, group_name "
            "FROM meeting_highlights WHERE session_id=? AND kind='decision' "
            "ORDER BY ord", (s["id"],))
        base = _session_base_date(s)
        for r in rows:
            d = dict(r)
            content = (d.get("content") or "").strip()
            if not content:
                continue
            owner = (d.get("owner") or "").strip()
            if _is_unknown(owner):
                owner = extract_owner(content)
            out.append(MeetingTodo(
                content=content[:300],
                owner=owner,
                deadline_raw="",
                deadline="",
                deadline_note="",
                priority="中",
                session_id=int(s["id"]),
                session_title=(s.get("title") or "").strip(),
                session_date=str(s.get("meta_date") or "")[:10],
                meeting_ref="",
                source="meeting-db",
                source_path="",
                kind="decision",
                title=(d.get("title") or "").strip(),
            ))
            if len(out) >= limit:
                return out
    return out


# ================================================================
# 文件来源（外部导入的纪要 + 本地生成的 HTML）
# ================================================================

def _minutes_dir() -> Path:
    """纪要输出目录（和会议模块一致：data/meeting/纪要/）。"""
    # hub/modules/schedule/ -> hub/modules/ -> hub/ -> AI-Hub/
    root = Path(__file__).resolve().parents[3]
    return root / "data" / "meeting" / "纪要"


def _strip_tags(html_text: str) -> str:
    """把 HTML 变成纯文本（保留换行结构）。"""
    t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", html_text)
    t = re.sub(r"(?i)<br\s*/?>", "\n", t)
    t = re.sub(r"(?i)</(p|div|li|tr|h[1-6]|table|section)>", "\n", t)
    t = re.sub(r"(?i)</t[dh]>", " | ", t)
    t = re.sub(r"<[^>]+>", "", t)
    t = _html.unescape(t)
    t = re.sub(r"[ \t ]+", " ", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def _parse_md_table(lines: list[str], idx: int) -> tuple[list[list[str]], int]:
    """从 idx 行开始读一张 Markdown 表格，返回 (行, 下一行号)。"""
    rows: list[list[str]] = []
    header: list[str] | None = None
    i = idx
    while i < len(lines):
        raw = lines[i].strip()
        if not raw.startswith("|"):
            break
        cells = [c.strip() for c in raw.strip("|").split("|")]
        if header is None:
            header = cells
        elif all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
            pass                       # 分隔行
        else:
            rows.append(cells)
        i += 1
    if header and rows:
        rows.insert(0, header)
    return rows, i


def _table_col(rows: list[list[str]], *names: str) -> int:
    """在表格头里找列下标（支持「事项/内容/待办」「责任人/负责人/负责」…）。"""
    if not rows:
        return -1
    header = rows[0]
    for i, h in enumerate(header):
        hh = h.replace("*", "").strip()
        for n in names:
            if n in hh:
                return i
    return -1


def _md_extract(base_name: str, md_text: str, path: Path) -> tuple[list[MeetingTodo], list[MeetingTodo]]:
    """从一份 Markdown 纪要里抽待办 + 决策。

    识别策略：
    - 表格行（``| 事项 | 责任人 | 优先级 | 截止 |``）→ 待办
    - 「待决策事项」小节的 ``- **标题**：说明（责任人）`` → 决策
    - 「未明确」的单元格 → 尝试从事项正文抽责任人；抽不到就标「未明确」
    """
    todos: list[MeetingTodo] = []
    decisions: list[MeetingTodo] = []
    lines = md_text.splitlines()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", base_name)
    try:
        sdate = date(*map(int, m.groups())).isoformat() if m else ""
    except ValueError:
        sdate = ""
    base = date.fromisoformat(sdate) if sdate else date.today()
    # 标题 = 去掉日期前缀的文件名
    ttl = re.sub(r"^\d{4}-\d{2}-\d{2}\s*", "", base_name).strip()
    section = ""

    i = 0
    while i < len(lines):
        raw = lines[i]
        line = raw.strip()

        # 小节标题
        if line.startswith("#"):
            section = line.lstrip("#").strip()
            i += 1
            continue

        # 表格
        if line.startswith("|"):
            rows, i = _parse_md_table(lines, i)
            if len(rows) >= 2:
                c_task = _table_col(rows, "事项", "内容", "任务", "待办", "行动项")
                c_owner = _table_col(rows, "责任人", "负责", "owner", "跟进人")
                c_pri = _table_col(rows, "优先级", "priority", "重要")
                c_dl = _table_col(rows, "截止", "时间", "deadline", "期限", "完成时间")
                is_todo_sec = any(w in section for w in _TODO_SECTION)
                is_dec_sec = any(w in section for w in _DECISION_SECTION)
                for r in rows[1:]:
                    def cell(c: int) -> str:
                        return (r[c] if 0 <= c < len(r) else "").strip()
                    task = cell(c_task)
                    if not task or task in ("事项", "内容", "任务"):
                        continue
                    # 表格里若没有「事项」列，就跳（不是待办表）
                    if c_task < 0:
                        continue
                    owner = cell(c_owner)
                    if _is_unknown(owner):
                        owner = extract_owner(task)
                    dl_raw = cell(c_dl)
                    if _is_unknown(dl_raw):
                        dl_raw = ""
                    pri = cell(c_pri) or "中"
                    if pri not in ("高", "中", "低"):
                        pri = "中"
                    dl, note = parse_deadline_with_refs(dl_raw, base)
                    if not dl:
                        dl2, note2 = parse_deadline_with_refs(task, base)
                        if dl2:
                            dl, note, dl_raw = dl2, note2, dl_raw or note2
                    mref = ""
                    mm = re.search(r"([一-龥A-Za-z0-9]{2,12}?会|发布会|会议)前", dl_raw)
                    if mm:
                        mref = mm.group(1)
                    item = MeetingTodo(
                        content=task[:300],
                        owner=owner,
                        deadline_raw=dl_raw,
                        deadline=dl,
                        deadline_note=note,
                        priority=pri,
                        session_id=0,
                        session_title=ttl,
                        session_date=sdate,
                        meeting_ref=mref,
                        source="meeting-file",
                        source_path=str(path),
                        kind="todo",
                        title=section,
                    )
                    # 决策小节里的表格 → 决策；否则按内容线索分流
                    if is_dec_sec and not is_todo_sec:
                        item.kind = "decision"
                        item.priority = "中"
                        decisions.append(item)
                    elif is_todo_sec or _looks_like_todo(task) or dl_raw:
                        todos.append(item)
                    elif _looks_like_decision(task):
                        item.kind = "decision"
                        decisions.append(item)
            continue

        # 「- **标题**：说明（责任人）」列表项
        if line.startswith("- ") or line.startswith("* "):
            body = line[2:].strip()
            # ★ Markdown 任务列表：``- [x] 决策已拍板`` / ``- [ ] 待办``
            #   勾选的 → 决策；未勾选的 → 待办。
            checked = False
            mchk = re.match(r"^\[([ xX])\]\s*(.*)$", body)
            if mchk:
                checked = mchk.group(1).lower() == "x"
                body = mchk.group(2).strip()

            # ★ 「日期开头」的列表项 = 里程碑（3 月 5 日 批产 · 企划书口径）
            #   这类项目自带日期，是**最有用**的一批待办。
            mdate = re.match(
                r"^(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}[日号]?"
                r"|\d{1,2}\s*[月/]\s*\d{1,2}\s*[日号]?"
                r"|\d{1,2}\s*月\s*\d{1,2}\s*[日号])"
                r"\s*(.*)$", body)
            if mdate:
                raw_date, rest = mdate.group(1).strip(), mdate.group(2).strip()
                dl, note = parse_deadline(raw_date, base)
                if dl:
                    rest = rest.strip(" ··、,，。.")
                    # 「3 月 20 日 上市」→ 事项就是「上市」
                    task_txt = f"{raw_date} {rest}" if rest else raw_date
                    todos.append(MeetingTodo(
                        content=task_txt[:300],
                        owner=extract_owner(task_txt, strict=True),
                        deadline_raw=raw_date,
                        deadline=dl,
                        deadline_note=note,
                        priority="中",
                        session_id=0,
                        session_title=ttl,
                        session_date=sdate,
                        meeting_ref="",
                        source="meeting-file",
                        source_path=str(path),
                        kind="todo",
                        title=section or "时间节点",
                    ))
                    i += 1
                    continue

            # 去掉 markdown 强调
            mb = re.match(r"^\*\*(.+?)\*\*\s*[：:]\s*(.*)$", body)
            # ★ 有粗体标题 → 「标题：说明」；没有粗体 → 整条就是正文。
            #   （外部导入的纪要用 ``- [x] 定价口径：…`` 这种平铺写法）
            if mb:
                head, rest = mb.group(1).strip(), mb.group(2).strip()
            else:
                head, rest = "", body
            if True:
                owner = ""
                # 结尾的括号 —— 可能是责任人（短）或责任方清单（长）
                ma = re.search(r"[（(]([^）)]{1,40})[）)]\s*$", rest)
                if ma:
                    cand = ma.group(1).strip()
                    if not _is_unknown(cand):
                        owner = cand
                    rest = re.sub(r"[（(][^）)]{1,40}[）)]\s*$", "", rest).strip()
                if head and rest:
                    content = f"{head}：{rest}"
                else:
                    # ★ 没有粗体标题时，rest 可能以「：」开头（「定价口径：…」）
                    #   要把冒号去掉，别让内容变成「：定价口径：…」。
                    content = (rest or head).lstrip("：:").strip()
                is_dec = checked or any(w in section for w in _DECISION_SECTION)
                if not owner:
                    owner = extract_owner(content)
                item = MeetingTodo(
                    content=content[:300],
                    owner=owner,
                    deadline_raw="",
                    deadline="",
                    deadline_note="",
                    priority="中",
                    session_id=0,
                    session_title=ttl,
                    session_date=sdate,
                    meeting_ref="",
                    source="meeting-file",
                    source_path=str(path),
                    kind="decision" if is_dec else "todo",
                    title=section or head,
                )
                if item.kind == "decision":
                    decisions.append(item)
                elif checked:
                    # ★ ``- [ ] 还没做的事`` → 待办
                    todos.append(item)
                elif _looks_like_todo(content) or _looks_like_decision(content):
                    todos.append(item)
                elif any(w in section for w in _TODO_SECTION):
                    # 待办小节里的普通列表 → 待办
                    todos.append(item)
                else:
                    # ★ 既不在待办小节、也没有待办标记 → **不是待办**。
                    #   （图表说明、议程、参会人列表等都不该被当成待办）
                    pass
                i += 1
                continue

        i += 1

    return todos, decisions


def _file_todos_and_decisions(days_back: int, limit: int
                              ) -> tuple[list[MeetingTodo], list[MeetingTodo]]:
    """扫纪要目录，解析 ``.md``（优先）/ ``.html``（兜底）。"""
    todos: list[MeetingTodo] = []
    decisions: list[MeetingTodo] = []
    d = _minutes_dir()
    if not d.exists():
        return todos, decisions
    cutoff = date.today() - timedelta(days=days_back)
    try:
        files = sorted(d.glob("*.md"))
    except OSError:
        return todos, decisions

    for md in files:
        try:
            raw = md.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        base_name = md.stem
        m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", base_name)
        if m:
            try:
                sdate = date(*map(int, m.groups()))
            except ValueError:
                continue
            if sdate < cutoff:
                continue
        t, dec = _md_extract(base_name, raw, md)
        todos.extend(t)
        decisions.extend(dec)

    # ★ 没有 .md 的纪要 → 退回解析 .html
    try:
        md_stems = {p.stem for p in files}
        htmls = [p for p in sorted(d.glob("*.html")) if p.stem not in md_stems]
    except OSError:
        htmls = []
    for hp in htmls:
        m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", hp.stem)
        if m:
            try:
                sdate = date(*map(int, m.groups()))
            except ValueError:
                continue
            if sdate < cutoff:
                continue
        try:
            raw = hp.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        text = _strip_tags(raw)
        t, dec = _md_extract(hp.stem, text, hp)
        todos.extend(t)
        decisions.extend(dec)

    todos = todos[:limit]
    decisions = decisions[:limit]
    return todos, decisions


# ================================================================
# 对外接口
# ================================================================

def extract_meeting_todos(days_back: int = 45, limit: int = 80,
                          include_files: bool = True) -> list[MeetingTodo]:
    """从会议纪要里提炼待办。

    ★ 双来源：数据库 ``meeting_highlights`` + 纪要文件（外部导入 / 本地生成）。
    ★ 同一件事在两边都有时，按「数据库优先」去重（DB 字段更结构化）。
    """
    out = _db_todos(days_back, limit)
    if include_files:
        ft, _ = _file_todos_and_decisions(days_back, limit)
        seen = {_norm_key(t.content) for t in out}
        for t in ft:
            k = _norm_key(t.content)
            if k and k in seen:
                continue
            seen.add(k)
            out.append(t)
    return out[:limit]


def extract_meeting_decisions(days_back: int = 45, limit: int = 60,
                              include_files: bool = True) -> list[MeetingTodo]:
    """从会议纪要里提炼**决策事项**（和待办区分开，kind='decision'）。"""
    out = _db_decisions(days_back, limit)
    if include_files:
        _, fd = _file_todos_and_decisions(days_back, limit)
        seen = {_norm_key(t.content) for t in out}
        for t in fd:
            k = _norm_key(t.content)
            if k and k in seen:
                continue
            seen.add(k)
            out.append(t)
    return out[:limit]


def _norm_key(s: str) -> str:
    """归一化文本用于去重（去空白、标点、标号）。"""
    t = re.sub(r"[\s、，,。.：:；;！!？?（）()【】\[\]「」\"'“”‘’]+", "", s or "")
    return t[:60]


def meeting_context(session_id: int) -> dict[str, Any]:
    """某场会的纪要要点（用于给日程补上下文）。"""
    row = db.query_one(
        "SELECT id, title, meta_date, meeting_type, topic, summary, tags "
        "FROM meeting_sessions WHERE id=?", (session_id,))
    if not row:
        return {}
    d = dict(row)
    points = db.query(
        "SELECT title, content, owner FROM meeting_highlights "
        "WHERE session_id=? AND kind IN ('decision','key_point','risk') "
        "ORDER BY ord LIMIT 12", (session_id,))
    d["points"] = [dict(x) for x in points]
    return d


def list_sessions(days_back: int = 60, limit: int = 40) -> list[dict[str, Any]]:
    """最近的会议场次（给「关联到会议」用）。"""
    cutoff = (date.today() - timedelta(days=days_back)).isoformat()
    rows = db.query(
        "SELECT id, title, meta_date, meeting_type, topic, summary, tags "
        "FROM meeting_sessions WHERE trashed=0 AND archived=0 "
        "AND (meta_date >= ? OR created_at >= ?) "
        "ORDER BY COALESCE(NULLIF(meta_date,''), created_at) DESC LIMIT ?",
        (cutoff, cutoff, limit),
    )
    return [dict(r) for r in rows]


def list_minutes_files(days_back: int = 120) -> list[dict[str, Any]]:
    """纪要文件清单（给 UI 显示「来源文件」）。"""
    out: list[dict[str, Any]] = []
    d = _minutes_dir()
    if not d.exists():
        return out
    cutoff = date.today() - timedelta(days=days_back)
    try:
        files = sorted(d.glob("*.md"))
    except OSError:
        return out
    for md in files:
        m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", md.stem)
        sdate = ""
        if m:
            try:
                dt = date(*map(int, m.groups()))
            except ValueError:
                dt = None
            if dt and dt < cutoff:
                continue
            if dt:
                sdate = dt.isoformat()
        out.append({
            "name": md.stem,
            "path": str(md),
            "date": sdate,
            "title": re.sub(r"^\d{4}-\d{2}-\d{2}\s*", "", md.stem).strip(),
        })
    return out


def recognition_stats(days_back: int = 45, limit: int = 200
                      ) -> dict[str, Any]:
    """★ 识别率统计 —— 如实报，不修饰。

    返回每项的「总数 / 有责任人 / 有日期」以及来源拆分。
    """
    todos = extract_meeting_todos(days_back=days_back, limit=limit)
    decisions = extract_meeting_decisions(days_back=days_back, limit=limit)

    def _stat(items: list[MeetingTodo]) -> dict[str, Any]:
        n = len(items)
        own = sum(1 for t in items if t.owner and t.owner != UNKNOWN)
        dl = sum(1 for t in items if t.deadline)
        return {
            "total": n,
            "with_owner": own,
            "with_deadline": dl,
            "owner_rate": round(own / n, 3) if n else 0.0,
            "deadline_rate": round(dl / n, 3) if n else 0.0,
        }

    def _by_source(items: list[MeetingTodo]) -> dict[str, int]:
        out: dict[str, int] = {}
        for t in items:
            out[t.source] = out.get(t.source, 0) + 1
        return out

    return {
        "todos": _stat(todos),
        "decisions": _stat(decisions),
        "todos_by_source": _by_source(todos),
        "decisions_by_source": _by_source(decisions),
    }


if __name__ == "__main__":
    import json
    stats = recognition_stats()
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    todos = extract_meeting_todos()
    decs = extract_meeting_decisions()
    print("\n=== 待办样本 ===")
    for t in todos[:12]:
        print(f"[{t.source}] owner={t.owner!r} deadline={t.deadline!r} "
              f"raw={t.deadline_raw!r}\n   {t.content[:90]}")
    print("\n=== 决策样本 ===")
    for t in decs[:8]:
        print(f"[{t.source}] owner={t.owner!r}\n   {t.content[:100]}")
