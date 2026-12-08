"""小说书写台 · 深度连贯性复查引擎（机械检查层）。

★ 为什么要有这一层（2026-12-04）：
  用户原话：「可以选取已经生成的小说，重新读取分析下小说信息的连贯性
  （如果不连贯可以打标有问题，小说书写台要重新修正）」。

  现有的 ``ai_helper.review_book`` 是**LLM 视角**的校验：它读摘要 + 首尾片段，
  靠语义判断找出问题。★ 但 LLM 在这类问题上**天然漏**：
    - 数值冲突（第 2 章「502 室」 vs 第 5 章「503 室」）—— 语义上都通
    - 时间线矛盾（「昨天」在两章里指向不同的日）—— 需要**建时间轴**才能看出来
    - 别名混用（「老王」/「王师傅」指同一人）—— 需要**跨章比对**
  → 所以这里做一层**纯机械**的检查：正则 + 集合运算，**不调 LLM**。
    机械检查不依赖模型心情，可复现、零幻觉。

★ 六类检查（每类都给出：问题类型 / 所在章 / 原文引用 / 对照依据 / 建议改法）：
    1. entity     实体一致性（人物名 / 地点 / 物品 / 称谓的别名与拼写）
    2. timeline   时间线（时间表达 → 时间轴 → 矛盾）
    3. number     数值一致性（金额 / 楼层 / 门牌 / 年龄 / 距离 / 数量）
    4. foreshadow 伏笔台账（埋了没 / 收没收）
    5. presence   人物在场一致性（离场后是否又出现）
    6. alias      称谓一致性（老王 / 王师傅 / 老哥跳变）

★ 输出统一结构（可直接存进 ``novel_reviews.issues``）：
    {
      "severity": "error" | "warning" | "tip",
      "layer": "entity" | "timeline" | "number" | "foreshadow" | "continuity",
      "where": "第3章 第2段",
      "quote": "三年前的那个夏天",
      "conflict_with": "第7章 第1段",
      "what": "时间线冲突",
      "fix": "把『三年前』改成『五年前』",
      "basis": "第7章第1段写『那是三年前的事』",
      "auto_fixable": true,
      "auto_fix": {"from": "502", "to": "503"},   # 仅 auto_fixable 时有
    }
"""
from __future__ import annotations

import re
from typing import Any

# ──────────────────────────────────────────────────────── 常量

#: 机械检查新增的层次（复用 craft.REVIEW_LAYERS 的 key 风格）
MECH_LAYERS = ["entity", "timeline", "number", "foreshadow", "continuity"]

#: 严重度排序（用于合并清单时排序）
SEVERITY_ORDER = {"error": 0, "warning": 1, "tip": 2}

#: 引文最大长度（任务要求 ≤30 字）
MAX_QUOTE = 30

#: 时间表达 → 相对天数的偏移表
#   ★ 用「天」为单位做统一换算，便于跨章比较。
REL_TIME_PATTERNS: list[tuple[re.Pattern[str], int, str]] = [
    # 绝对刻度（第N天 / 第N章）——单独处理
    (re.compile(r"今天|今日|当天"), 0, "今天"),
    (re.compile(r"昨天|昨日|昨儿"), -1, "昨天"),
    (re.compile(r"前天|前日"), -2, "前天"),
    (re.compile(r"大前天"), -3, "大前天"),
    (re.compile(r"明天|明日"), 1, "明天"),
    (re.compile(r"后天"), 2, "后天"),
    (re.compile(r"今晚|今早|今晨|今夜"), 0, "今天"),
    (re.compile(r"昨晚|昨早|昨夜"), -1, "昨天"),
]

#: 「N天前 / N天后 / N年前 / N个月前 / N周前」这类绝对偏移
ABS_TIME_RE = re.compile(
    r"(\d+|[一二两三四五六七八九十百]+)\s*"
    r"(天|日|周|个?星期|月|年|分钟|小时)\s*"
    r"(前|后|之前|之后|以前|以后)")

#: 第N天 / 第N章 / 第N节
ORD_TIME_RE = re.compile(r"第\s*(\d+)\s*(天|日|章|节|个?星期|晚)")

#: 相对时长（「十分钟后」「半小时后」「三天后」）
DUR_RE = re.compile(
    r"(\d+|[一二两三四五六七八九十半]+)\s*"
    r"(分钟|小时|钟头|天|周|个?星期|月|年)\s*(后|后|之后|以后|前|之前|以前)")

#: 数值型实体：门牌 / 楼层 / 金额 / 年龄 / 距离 / 数量
#   每类给一个「规范化 key」+ 一个「描述」。
NUMBER_RULES: list[dict[str, Any]] = [
    {
        "key": "room",
        "label": "门牌号",
        # 「502室」「502房」「502号房」「502房间」→ 502
        "re": re.compile(r"(\d{2,4})\s*(?:室|房|号房|房间|号室)"),
        "norm": lambda m: m.group(1),
        "unit": None,
    },
    {
        "key": "floor",
        "label": "楼层",
        "re": re.compile(r"(\d{1,3})\s*(?:楼|层)(?![层])"),
        "norm": lambda m: m.group(1),
        "unit": None,
    },
    {
        "key": "money",
        "label": "金额",
        "re": re.compile(
            r"(\d+(?:\.\d+)?)\s*(万元|万|元|块|人民币|块钱|¥|￥)"),
        "norm": lambda m: (
            f"{round(float(m.group(1)) * 10000)}" if m.group(2) in ("万", "万元")
            else f"{round(float(m.group(1)))}"),
        "unit": "元",
    },
    {
        "key": "age",
        "label": "年龄",
        # ★ 中文数字也要抓（「四十八岁」）—— 阿拉伯数字优先
        "re": re.compile(
            r"(\d{1,3}|[一二两三四五六七八九十百]{1,4})\s*(?:岁|周岁|年纪)"),
        "norm": lambda m: str(int(_cn_to_num(m.group(1)) or 0)),
        "unit": "岁",
    },
    {
        "key": "distance",
        "label": "距离",
        "re": re.compile(r"(\d+(?:\.\d+)?)\s*(公里|千米|米|里)"),
        "norm": lambda m: (
            f"{round(float(m.group(1)) * 1000)}" if m.group(2) in ("公里", "千米")
            else (f"{round(float(m.group(1)) * 500)}" if m.group(2) == "里"
                  else f"{round(float(m.group(1)) * 100)}"
                  if m.group(2) == "米" else m.group(1))),
        "unit": "cm",
    },
    {
        "key": "count",
        "label": "数量",
        "re": re.compile(r"(\d+)\s*(个|只|本|条|张|把|辆|份|间|位|名|块)"),
        "norm": lambda m: m.group(1),
        "unit": None,
    },
]

#: 门牌/楼层这类**同一事物**才可比的**锚点词**（否则「502 室」和「302 室」是两个地点）
ROOM_ANCHORS = ("家", "公寓", "楼", "大厦", "号楼", "小区", "单位", "院",
                "住处", "房子", "宿舍", "旅馆", "酒店", "别墅")

#: 不是「人」的常见锚点词（季节/时间/抽象词）—— 出现在称谓旁
#:   不代表「这个称谓指向了另一个人」。
_NON_PERSON_ANCHORS = frozenset((
    "夏天", "冬天", "春天", "秋天", "清晨", "傍晚", "夜里", "白天",
    "今天", "昨天", "明天", "上午", "下午", "晚上", "中间", "旁边",
    "时候", "地方", "身上", "手里", "眼前", "身后", "身上", "房间",
))

#: 数值归属对象的**类别**（★ 用类别而不是具体词归一化）
#:   例：「公寓楼下」「楼下」「502 室」→ 都归到「居住地」，
#:     否则同一个门牌会因为上下文措辞不同而被分成两组 → 漏报。
SCOPE_CLASSES: dict[str, tuple[str, ...]] = {
    "居住地": ("公寓", "小区", "家属院", "宿舍", "住处", "房子", "家里",
               "楼下", "楼上", "单元", "号楼", "别墅", "房间", "屋里"),
    "办公地": ("公司", "办公室", "写字楼", "工位", "车间", "柜台"),
    "店铺": ("店", "超市", "饭店", "餐馆", "酒楼", "书店", "医院", "药店",
             "市场", "商场", "摊位"),
    "场所": ("学校", "教室", "医院", "病房", "车站", "机场", "码头",
             "派出所", "法院", "公园", "图书馆"),
}

#: 称谓（对同一个人物的称呼）
#   ★ **关键**：`老X` 的 X 必须**恰好 1 个字**（中文里「老王」是姓+1字名），
#   且「X师傅」这类是**姓+名(1-2字)+称谓**。
#   贪心吃 2 个字会抓成「老王开」「王师傅把」这种跨词边界的串 → 误报。
_TITLE_SUFFIX = r"(?:师傅|老板|叔|婶|哥|姐|大夫|医生|老师|教授|队长|经理|总)"
TITLE_PATTERNS = [
    re.compile(r"老([\u4e00-\u9fff])"),                   # 老王
    re.compile(r"([\u4e00-\u9fff])([_TITLE_SUFFIX])"),    # 王师傅
    re.compile(r"([\u4e00-\u9fff]{2})([_TITLE_SUFFIX])"),  # 张明师傅
]
#: 称谓后缀（用于「同一姓 + 不同称谓」的分组）
TITLE_SUFFIXES = ("师傅", "老板", "叔", "婶", "哥", "姐", "大夫", "医生",
                  "老师", "教授", "队长", "经理", "总")


def surname_of(name: str) -> str:
    """从称谓里取出姓氏（单字）；取不到返回 ""。

    - 「老王」 → 王
    - 「王师傅」 → 王
    - 「张明师傅」 → 张
    - 「李婶」 → 李
    """
    n = (name or "").strip()
    if not n:
        return ""
    if n.startswith("老") and len(n) >= 2:
        c = n[1]
        return c if c in COMMON_SURNAMES else ""
    for suf in TITLE_SUFFIXES:
        if n.endswith(suf) and len(n) > len(suf):
            c = n[0]
            return c if c in COMMON_SURNAMES else ""
    return ""


def appellation_key(name: str) -> str:
    """称谓的「同一人键」：姓氏 + 归一化后缀。

    「老王」→ 王, 「王师傅」→ 王:师傅 —— 后缀不同则 key 不同，
    所以要**分别**交给 ``_alias_clusters`` 用 surname 聚簇。
    """
    return surname_of(name)

#: 常见姓氏（用于判断「老X」「X师傅」是否指同一人）
COMMON_SURNAMES = (
    "王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹彭曾"
    "肖田董袁潘于蒋蔡余杜叶程苏魏吕丁任沈姚卢姜崔钟谭陆汪范金石廖贾夏韦"
    "付方白邹孟熊秦邱江尹薛闫段雷侯龙史陶黎贺顾毛郝龚邵万钱严覃武戴莫孔向汤")

#: 离场/死亡/离开类关键词（在场一致性检查用）
EXIT_MARKERS = (
    "去世", "死了", "离世", "过世", "牺牲", "走了", "离开", "走了以后",
    "再也没有", "再也回不来", "下葬", "安葬", "入土", "远走", "出国了",
    "失踪", "不在了", "退场")

#: 中文数字 → 阿拉伯数字
CN_NUM = {"零": 0, "一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5,
          "六": 6, "七": 7, "八": 8, "九": 9, "十": 10, "百": 100,
          "半": 0.5}


def _cn_to_num(s: str) -> float | None:
    """把「十二」「二十」「三」这类中文数字转成数值（够用即可，不求完备）。"""
    s = (s or "").strip()
    if not s:
        return None
    if s in CN_NUM:
        return float(CN_NUM[s])
    if s.startswith("十"):
        rest = s[1:]
        if not rest:
            return 10.0
        v = CN_NUM.get(rest)
        return float(10 + v) if v is not None else None
    if "十" in s:
        head, _, tail = s.partition("十")
        h = CN_NUM.get(head)
        t = CN_NUM.get(tail, 1) if tail else 1
        if h is None:
            return None
        return float(h * 10 + t)
    if all(ch.isdigit() for ch in s):
        return float(s)
    return None


def _clip(s: str, n: int = MAX_QUOTE) -> str:
    """截断引文（≤ n 字）。"""
    t = re.sub(r"\s+", " ", (s or "").strip())
    return t if len(t) <= n else t[:n] + "…"


def _para_index(content: str, pos: int) -> int:
    """位置 → 段落号（1 起）。"""
    if not content:
        return 1
    return content[:pos].count("\n\n") + 1


def _where(chapter_index: Any, content: str, pos: int) -> str:
    """生成「第N章 第M段」定位串。"""
    return f"第{chapter_index}章 第{_para_index(content, pos)}段"


# ──────────────────────────────────────────────────────── 章节预处理

def _chapter_texts(chapters: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """把章节整理成统一的中间结构。"""
    out = []
    for c in chapters:
        content = str(c.get("content") or "")
        out.append({
            "index": int(c.get("chapter_index") or 0),
            "title": str(c.get("title") or ""),
            "content": content,
            "paras": [p for p in re.split(r"\n\s*\n", content) if p.strip()],
        })
    return out


# ──────────────────────────────────────────────────────── 1. 实体一致性

#: 通用名词/普通词（不是专名）—— ★ 用来挡掉滑动窗口跨词边界的碎片
_GENERIC_NOUNS = frozenset("""
男人 女人 女孩 男孩 老人 孩子 客人 主人 路人 众人 大家 自己 别人
骑手 司机 乘客 快递 警察 医生 护士 老师 学生 老板 师傅 经理 老板
头盔 雨衣 外套 衣服 鞋子 手机 钥匙 钱包 纸袋 袋子 盒子 箱子 照片
纸片 胶片 胶水 透明 雨水 雨点 雨声 灯光 灯光 手机 屏幕 门口 楼下
楼上 窗外 里面 外面 前面 后面 中间 旁边 远处 近处 身上 手上 脸上
声音 眼神 目光 表情 脸色 气息 呼吸 心跳 手指 肩膀 头发 眼睛 鼻子
嘴角 眉头 眼睛 额头 空气 味道 感觉 念头 想法 心思 情绪 时间 事情
东西 地方 房间 走廊 楼梯 电梯 大门 铁门 木门 窗户 玻璃 墙壁 地面
东西 力气 精神 意思 想法 表情 状态 情况 办法 样子 感觉
""".split())

#: 常见动词/形容词的「词尾」—— 专名很少以这些字结尾
_GENERIC_TAIL = frozenset(
    "的了着过是在和就也不有他她我你们这那什么怎么因为所以但如果虽然"
    "已经还是不是就是这样那样"
)


def _looks_like_proper_noun(s: str) -> bool:
    """判断一个候选串**像不像专名**（用于挡掉跨词边界的碎片）。

    ★ 实测踩过的坑：滑动窗口在「一小片透明胶」和「透明胶片」里造出
      「小片透」和「片透」，两者互为子串 → 被判成「同一实体的两种拼写」
      → **误报**。而「小片透」根本不是词。
    → 规则：
      1. 命中通用名词表 → 不是专名
      2. 含通用词尾（的/了/着…）→ 不是专名
      3. 含「量词 + 名词」结构（如「小片」「半截」）→ 不是专名
    """
    if s in _GENERIC_NOUNS:
        return False
    if any(t in s for t in _GENERIC_TAIL):
        return False
    # 「小片透」= 小 + 片 + 透 → 第一个字是常见修饰前缀（小/大/半/整/整）
    if s[0] in "小大半整全另整两几数某些":
        return False
    return True


def _extract_entities(chs: list[dict[str, Any]],
                      known: list[str] | None = None) -> dict[str, list[dict[str, Any]]]:
    """抽取全书出现的专名（人物 / 地点 / 物品）。

    算法：
      1. **种子**：已知人物名（人物卡 + 用户填的设定）—— 最可靠。
      2. **对白引号内的短串**：中文小说里人物名常出现在「」“”引号后的称呼。
      3. **2–3 字中文专名候选**：统计全书出现次数，
         只保留出现在**多个章节**、且不在停用词表里的串（频次 + 跨章过滤）。

    返回 ``{实体名: [出现位置...]}``。
    """
    from . import craft  # noqa: F401  (保持与其它模块一致的 import 风格)

    stop = set()
    # 常见非专名（代词、常用词、地名通用词）—— 别当实体
    for w in ("这个", "那个", "什么", "怎么", "为什么", "自己", "我们", "他们",
              "你们", "对方", "现在", "然后", "于是", "因为", "所以", "但是",
              "如果", "虽然", "已经", "还是", "不是", "就是", "这样", "那样",
              "这里", "那里", "东西", "时候", "事情", "地方", "眼睛", "声音",
              "时候", "所有", "一些", "很多", "知道", "觉得", "看见", "听见"):
        stop.add(w)

    hits: dict[str, list[dict[str, Any]]] = {}

    def _add(name: str, ch: dict[str, Any], pos: int) -> None:
        name = name.strip()
        if not name or len(name) < 2 or name in stop:
            return
        hits.setdefault(name, []).append({
            "chapter_index": ch["index"], "pos": pos,
            "where": _where(ch["index"], ch["content"], pos),
            "quote": _clip(ch["content"][max(0, pos - 12):pos + len(name) + 12]),
        })

    # 1) 种子：已知人物名
    seeds: list[str] = []
    for nm in (known or []):
        nm = str(nm or "").strip()
        if nm:
            seeds.append(nm)
    for ch in chs:
        for nm in seeds:
            for m in re.finditer(re.escape(nm), ch["content"]):
                _add(nm, ch, m.start())

    # 2) 对白前后引出的名字：「……，老王说」「……小陈」
    for ch in chs:
        for m in re.finditer(
                r"[「“\"]([^」”\"]{1,40})[」”\"][，,：:]?\s*"
                r"([\u4e00-\u9fff]{2,3})(?:说|问|答|道|喊|叫|笑|皱|点)",
                ch["content"]):
            nm = m.group(2)
            if nm in seeds:
                continue
            _add(nm, ch, m.start(2))

    # 3) 频次 + 跨章：2-3 字中文专名候选
    #    ★ 用**滑动窗口**（每次起 1 格）而不是 finditer 的不重叠贪心 ——
    #      不重叠会把「老王开」当成一个 3 字候选（跨了词边界）→ 误报。
    cand: dict[str, set[int]] = {}
    for ch in chs:
        text = ch["content"]
        for m in re.finditer(r"[\u4e00-\u9fff]+", text):
            run = m.group(0)
            for L in (2, 3):
                for i in range(0, len(run) - L + 1):
                    s = run[i:i + L]
                    if s in stop or s in seeds:
                        continue
                    if any(v in s for v in ("的", "了", "是", "在", "和", "就",
                                            "也", "不", "有", "他", "她",
                                            "我", "你", "们", "着", "过")):
                        continue
                    # ★★ 过滤「通用名词」—— 滑动窗口会跨词边界造出
                    #   「小片透」（来自「一小片透明胶」+「透明胶片」）这类
                    #   碎片。它们不是专名 → 参与别名聚类会**误报**。
                    if not _looks_like_proper_noun(s):
                        continue
                    cand.setdefault(s, set()).add(ch["index"])
    for s, chapter_ids in cand.items():
        if len(chapter_ids) >= 2:
            for ch in chs:
                for m in re.finditer(re.escape(s), ch["content"]):
                    _add(s, ch, m.start())
                    break
    return hits


def _alias_clusters(entities: dict[str, list[dict[str, Any]]],
                    known: list[str] | None = None) -> dict[str, list[str]]:
    """把疑似同一实体的**不同写法**聚成簇。

    算法（纯规则）：
      - **共享姓氏**：「老王」/「王师傅」/「王老板」→ 同姓 → 同簇
      - **名字包含**：「张明」与「明」…… 太宽，只在「姓+单字名」时启用
      - **已知人物名包含**：实体名里含已知人物名，或被它包含

    返回 ``{簇名: [写法, ...]}``，只含 ≥2 个写法的簇。
    """
    names = list(entities.keys())
    clusters: dict[str, list[str]] = {}
    used: set[str] = set()

    known_set = {str(x).strip() for x in (known or []) if str(x).strip()}

    # A) 共享姓氏
    by_surname: dict[str, list[str]] = {}
    for n in names:
        sur = surname_of(n)
        if sur:
            by_surname.setdefault(sur, []).append(n)
    for sur, group in by_surname.items():
        group = sorted(set(group))
        if len(group) >= 2:
            clusters[f"姓{sur}"] = group
            used.update(group)

    # B) 与已知人物名互相包含
    for kn in known_set:
        grp = [n for n in names if n != kn and (kn in n or n in kn)]
        if len(grp) >= 1:
            key = f"人物「{kn}」"
            prev = clusters.get(key, [])
            merged = sorted(set(prev + [kn] + grp))
            if len(merged) >= 2:
                clusters[key] = merged
                used.update(merged)

    return {k: v for k, v in clusters.items() if len(v) >= 2}


def check_entities(chs: list[dict[str, Any]],
                   known: list[str] | None = None) -> list[dict[str, Any]]:
    """1. 实体一致性：同一实体是否有别名混用 / 拼写不一致。

    判定：
      - 别名混用：同一「簇」里出现 ≥2 种写法，且**不是**在所有章节统一使用
        → error（读者会以为是两个人）
      - 拼写不一致：同音/近形的写法（去声调后相同、或去掉「老/小」后相同）
        → warning
    """
    issues: list[dict[str, Any]] = []
    entities = _extract_entities(chs, known)
    if not entities:
        return issues

    clusters = _alias_clusters(entities, known)
    for cname, variants in clusters.items():
        # 每个写法出现的章节集合
        chap_sets = {v: {o["chapter_index"] for o in entities.get(v, [])}
                     for v in variants}
        all_chaps = set().union(*chap_sets.values()) if chap_sets else set()
        # 判定：某写法只出现在部分章节 → 混用
        for v in variants:
            others = [o for o in variants if o != v]
            others_chaps = set().union(*[chap_sets[o] for o in others]) \
                if others else set()
            if not chap_sets[v] or not others_chaps:
                continue
            # 该写法独占的章节（别的写法从没出现过）
            exclusive = chap_sets[v] - others_chaps
            shared = chap_sets[v] & others_chaps
            if not exclusive:
                continue
            first = next(o for o in entities[v] if o["chapter_index"] in exclusive)
            other = next((o for o2 in variants if o2 != v
                          for o in entities[o2]
                          if o["chapter_index"] in (others_chaps - exclusive)),
                         None)
            issues.append({
                "severity": "error",
                "layer": "entity",
                "where": first["where"],
                "quote": first["quote"],
                "conflict_with": other["where"] if other else "",
                "what": f"实体称谓混用：{cname} 在不同章节用了不同写法",
                "fix": (f"统一成同一个写法（建议用 {variants[0]}）；"
                        f"把『{v}』改成『{variants[0]}』"),
                "basis": (f"{v} 出现在第 "
                          f"{sorted(chap_sets[v])[0]} 章起，"
                          f"而 {variants[0]} 出现在第 "
                          f"{sorted(chap_sets[variants[0]])[0]} 章；"
                          f"共 {len(variants)} 种写法：{'、'.join(variants)}"),
                "auto_fixable": True,
                "auto_fix": {"from": v, "to": variants[0]},
            })

    # 拼写不一致：去声调 / 去掉称谓前缀后相同
    def _norm(s: str) -> str:
        t = re.sub(r"^(老|小|阿|大)", "", s)
        return t

    variants_by_norm: dict[str, list[str]] = {}
    for n in entities:
        variants_by_norm.setdefault(_norm(n), []).append(n)
    for norm, group in variants_by_norm.items():
        group = sorted(set(group))
        if len(group) < 2 or norm in stop_names(entities):
            continue
        # 只在「同章节同时出现」时报拼写问题（否则已在上面报混用）
        chapters = {n: {o["chapter_index"] for o in entities[n]} for n in group}
        overlap = set.intersection(*chapters.values()) if chapters else set()
        if not overlap:
            continue
        first_n = group[0]
        o = entities[first_n][0]
        issues.append({
            "severity": "warning",
            "layer": "entity",
            "where": o["where"],
            "quote": o["quote"],
            "conflict_with": "",
            "what": f"同一实体有多种拼写：{'、'.join(group)}",
            "fix": f"统一拼写为其中一种（建议『{group[0]}』）",
            "basis": f"这些写法在第 {sorted(overlap)[0]} 章同时出现，指向同一实体",
            "auto_fixable": True,
            "auto_fix": {"from": group[-1], "to": group[0]},
        })
    return issues


def stop_names(entities: dict[str, list[dict[str, Any]]]) -> set[str]:
    """通用词黑名单（避免把「时候」「知道」当成实体）。"""
    bad = {"这个", "那个", "什么", "怎么", "自己", "我们", "他们", "你们",
           "对方", "现在", "然后", "于是", "因为", "所以", "但是", "如果",
           "虽然", "已经", "还是", "不是", "就是", "这样", "那样", "这里",
           "那里", "东西", "时候", "事情", "地方", "眼睛", "声音", "所有",
           "一些", "很多", "知道", "觉得", "看见", "听见", "样子", "意思",
           "感觉", "事情", "样子", "结果", "原因", "办法", "东西"}
    return {k for k in entities if k in bad}


# ──────────────────────────────────────────────────────── 2. 时间线

def _extract_time_marks(chs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """抽取所有时间表达 → 带偏移量的事件点。

    偏移量（天）以**每章推进一天**为默认假设：
      章节序号 → 基准日 = chapter_index - 1（章与章之间推进 1 天）。
    ★ 这是保守假设：只在「同一相对表达（昨天）在两章指向不同日」时才报矛盾。
    """
    marks: list[dict[str, Any]] = []
    for ch in chs:
        base = ch["index"] - 1
        content = ch["content"]
        for pat, off, label in REL_TIME_PATTERNS:
            for m in pat.finditer(content):
                marks.append({
                    "kind": "relative", "label": label, "offset": off,
                    "abs": base + off, "chapter_index": ch["index"],
                    "pos": m.start(), "raw": m.group(0),
                    "where": _where(ch["index"], content, m.start()),
                    "quote": _clip(content[max(0, m.start() - 10):m.end() + 10]),
                })
        for m in ABS_TIME_RE.finditer(content):
            n = _cn_to_num(m.group(1))
            if n is None:
                continue
            unit = m.group(2)
            mult = {"天": 1, "日": 1, "周": 7, "星期": 7, "月": 30,
                    "年": 365, "分钟": 0, "小时": 0}[unit]
            sign = -1 if m.group(3) in ("前", "之前", "以前") else 1
            off = sign * n * mult
            marks.append({
                "kind": "absolute", "label": f"{n}{unit}{m.group(3)}",
                "offset": off, "abs": base + off,
                "chapter_index": ch["index"], "pos": m.start(),
                "raw": m.group(0), "where": _where(ch["index"], content, m.start()),
                "quote": _clip(content[max(0, m.start() - 10):m.end() + 10]),
            })
        for m in ORD_TIME_RE.finditer(content):
            n = int(m.group(1))
            unit = m.group(2)
            if unit in ("天", "日"):
                abs_day = n
                off = abs_day - base
            else:
                # 第N章 —— 作为绝对刻度
                abs_day = n * 10
                off = None
            marks.append({
                "kind": "ordinal", "label": f"第{n}{unit}", "offset": off,
                "abs": abs_day, "chapter_index": ch["index"], "pos": m.start(),
                "raw": m.group(0), "where": _where(ch["index"], content, m.start()),
                "quote": _clip(content[max(0, m.start() - 10):m.end() + 10]),
            })
        for m in DUR_RE.finditer(content):
            n = _cn_to_num(m.group(1))
            if n is None:
                continue
            unit = m.group(2)
            mult = {"分钟": 1 / 1440, "小时": 1 / 24, "钟头": 1 / 24,
                    "天": 1, "周": 7, "星期": 7, "月": 30, "年": 365}[unit]
            sign = 1 if m.group(3) in ("后", "之后", "以后") else -1
            off = sign * n * mult
            marks.append({
                "kind": "duration", "label": f"{n}{unit}{m.group(3)}",
                "offset": off, "abs": base + off,
                "chapter_index": ch["index"], "pos": m.start(),
                "raw": m.group(0), "where": _where(ch["index"], content, m.start()),
                "quote": _clip(content[max(0, m.start() - 10):m.end() + 10]),
            })
    return marks


def _event_anchor(text: str, pos: int) -> str:
    """取时间表达附近的「事件锚点词」（同一件事的指称）。

    例：「三年前的那个夏天」→ 「夏天」；「昨天的事」→ 「事」。
    ★ 用途：跨章比对 —— 如果两处时间表达**指向同一个事件锚点**，
      但给出的**时间距离不同** → 矛盾。
    """
    lo = max(0, pos - 14)
    hi = min(len(text), pos + 22)
    ctx = text[lo:hi]
    # 「那个X」「那X」「这件事」「那天」等指称
    for m in re.finditer(r"那(?:个|件|次|场|段|天|年|些)?"
                         r"([\u4e00-\u9fff]{1,4})", ctx):
        w = m.group(1)
        if w and w not in ("些",):
            return w
    return ""


def check_timeline(chs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """2. 时间线矛盾。

    ★ 三条**确定性**规则（宁可漏报，不可误报）：

    **R1 锚点自洽**（同章内）：
      同章出现「昨天」与「N天前」，则两者事件日差必须恰好 = N-1 天。
      例：第3章「昨天」+「三天前」→ 事件日差应 = 2 天，不是就矛盾。

    **R2 事件锚点跨章冲突**（★ 最常见的续写 bug）：
      两章都出现「三年前的那个夏天」这种**带同一事件锚点**的时间表达，
      但**天数距离不同**（「三年前」 vs 「五年前」）→ 同一件事被两个不同
      的时间距离描述 → error。
      ★ 判据：事件锚点词相同（如「夏天」）+ 时间距离的**年数**不同。

    **R3 故事时间倒流**（跨章）：
      第 a 章说「三天前」的事件，在第 b 章（b>a）说成「昨天」，
      但按「每章推进 1 天」的假设两者应指向同一天。
      → 算「事件绝对日」：(a-1) - 3 与 (b-1) - 1，
        若 |两者| > 1 → 矛盾。
      ★ 只有当两处的事件锚点**相同**或**其一为空**时才报（避免回叙误报）。
    """
    issues: list[dict[str, Any]] = []
    marks = _extract_time_marks(chs)

    # 给每个时间点补上事件锚点
    for m in marks:
        ch = next((c for c in chs if c["index"] == m["chapter_index"]), None)
        m["anchor"] = _event_anchor(ch["content"], m["pos"]) if ch else ""

    # ── R1 锚点自洽（同章）──
    by_ch: dict[int, list[dict[str, Any]]] = {}
    for m in marks:
        by_ch.setdefault(m["chapter_index"], []).append(m)
    for ch_i, ms in by_ch.items():
        yest = [m for m in ms if m["label"] == "昨天"]
        for d in [m for m in ms if m["kind"] == "absolute"
                  and m["label"].endswith("天前")]:
            if not yest:
                continue
            y = yest[0]
            # 「昨天」事件日 = y["abs"]；「N天前」事件日 = d["abs"]
            # 正确关系：y["abs"] - d["abs"] == N-1
            n = int(round(-d["offset"]))
            expect = n - 1
            actual = y["abs"] - d["abs"]
            if abs(actual - expect) > 1.001:
                issues.append({
                    "severity": "error",
                    "layer": "timeline",
                    "where": d["where"],
                    "quote": d["quote"],
                    "conflict_with": y["where"],
                    "what": (f"时间线冲突：同章内「{d['raw']}」与「{y['raw']}」"
                             f"的时间差不自洽"),
                    "fix": (f"「{d['raw']}」与「{y['raw']}」"
                            f"在第{ch_i}章应相差 {expect} 天，"
                            f"实际推算相差 {actual:.0f} 天；"
                            f"改其中一个时间词"),
                    "basis": (f"第{ch_i}章同时出现「{y['raw']}」（{y['where']}）"
                              f"和「{d['raw']}」（{d['where']}）"),
                    "auto_fixable": False,
                })

    # ── R2 事件锚点跨章冲突 ──
    #   把「N年前/后」这类**大跨度**表达按「距离 + 锚点词」分组
    spans: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for m in marks:
        if m["kind"] != "absolute":
            continue
        mm = re.match(r"(\d+(?:\.\d+)?)(天|日|周|星期|月|年)", m["label"])
        if not mm:
            continue
        unit = mm.group(2)
        if unit not in ("年", "月"):     # 只对年/月尺度做跨章比对
            continue
        n = float(mm.group(1))
        if n < 1:
            continue
        if not m.get("anchor"):
            continue
        spans.setdefault((m["anchor"], unit), []).append(m)
    for (anchor, unit), group in spans.items():
        if len(group) < 2:
            continue
        # 同一锚点 + 同一单位 → 距离应该相同
        dists = {round(float(re.match(r"(\d+(?:\.\d+)?)",
                                     g["label"]).group(1)), 2) for g in group}
        if len(dists) < 2:
            continue
        # 多数派
        from collections import Counter
        cnt = Counter(round(float(re.match(r"(\d+(?:\.\d+)?)",
                                          g["label"]).group(1)), 2)
                      for g in group)
        base_val = cnt.most_common(1)[0][0]
        odd = [g for g in group
               if round(float(re.match(r"(\d+(?:\.\d+)?)",
                                       g["label"]).group(1)), 2) != base_val]
        good = next(g for g in group
                    if round(float(re.match(r"(\d+(?:\.\d+)?)",
                                            g["label"]).group(1)), 2) == base_val)
        for g in odd:
            issues.append({
                "severity": "error",
                "layer": "timeline",
                "where": g["where"],
                "quote": g["quote"],
                "conflict_with": good["where"],
                "what": (f"时间线冲突：同一件事（「{anchor}」）"
                         f"被描述成不同的时间距离"),
                "fix": (f"把「{g['raw']}」改成「{good['raw']}」"
                        f"（与第{good['chapter_index']}章保持一致）"),
                "basis": (f"第{good['chapter_index']}章写「{good['raw']}」，"
                          f"第{g['chapter_index']}章写「{g['raw']}」，"
                          f"指的都是「{anchor}」"),
                "auto_fixable": True,
                "auto_fix": {"from": g["raw"], "to": good["raw"]},
            })

    # ── R3 故事时间倒流（跨章）──
    rel = [m for m in marks if m["kind"] in ("relative", "absolute")
           and m.get("anchor")]
    for i in range(len(rel)):
        for j in range(i + 1, len(rel)):
            a, b = rel[i], rel[j]
            if a["chapter_index"] == b["chapter_index"]:
                continue
            if b["chapter_index"] < a["chapter_index"]:
                a, b = b, a
            if a["anchor"] != b["anchor"]:
                continue
            if a["label"] == b["label"]:
                continue
            delta = b["abs"] - a["abs"]
            if abs(delta) > 1.001:
                issues.append({
                    "severity": "error",
                    "layer": "timeline",
                    "where": b["where"],
                    "quote": b["quote"],
                    "conflict_with": a["where"],
                    "what": (f"时间线冲突：「{a['raw']}」与「{b['raw']}」"
                             f"指向同一件事「{a['anchor']}」，但推算的时间对不上"),
                    "fix": (f"统一两处的时间表述"
                            f"（第{a['chapter_index']}章「{a['raw']}」 vs "
                            f"第{b['chapter_index']}章「{b['raw']}」）"),
                    "basis": (f"第{a['chapter_index']}章「{a['raw']}」推算事件日 "
                              f"{a['abs']:.0f}；第{b['chapter_index']}章"
                              f"「{b['raw']}」推算事件日 {b['abs']:.0f}；"
                              f"相差 {delta:.0f} 天"),
                    "auto_fixable": False,
                })

    # ── R4 「第N天」刻度倒流 ──
    day_ords = [m for m in marks if m["kind"] == "ordinal"
                and m["label"].endswith(("天", "日"))]
    if len(day_ords) >= 2:
        by_day: dict[int, list[dict[str, Any]]] = {}
        for m in day_ords:
            by_day.setdefault(int(m["label"][1:-1]), []).append(m)
        for n, ms in by_day.items():
            chs_ids = sorted({m["chapter_index"] for m in ms})
            if len(chs_ids) >= 2:
                first = ms[0]
                issues.append({
                    "severity": "warning",
                    "layer": "timeline",
                    "where": first["where"],
                    "quote": first["quote"],
                    "conflict_with": ms[-1]["where"],
                    "what": f"时间刻度「{first['label']}」在多章重复出现",
                    "fix": (f"确认「第{n}天」指的是同一时刻；"
                            f"若是不同事件应换用不同表述"),
                    "basis": (f"第 {chs_ids[0]} 章与第 {chs_ids[-1]} 章"
                              f"都出现「{first['label']}」"),
                    "auto_fixable": False,
                })

    # ── R5 ★ 同一事件 + 同一距离，但跨章 ⇒ 时间轴漂移 ──
    #   例：第1章「三年前的那个夏天」→ 第3章又「三年前的那个夏天」。
    #   若每章推进 1 天，两次指向的绝对日差 = 2 天，但都写「三年前」
    #   → 说明**中间有 3 天没被叙述**，时间轴跳了 → warning
    #   （这不是硬矛盾，但值得让作者确认。）
    for (anchor, unit), group in spans.items():
        if len(group) < 2:
            continue
        chs_ids = sorted({g["chapter_index"] for g in group})
        if len(chs_ids) < 2:
            continue
        # 同距离（用 label 归一）
        labels = {g["label"] for g in group}
        if len(labels) < 2:
            first = group[0]
            last = group[-1]
            gap = last["chapter_index"] - first["chapter_index"]
            if gap >= 3:
                issues.append({
                    "severity": "warning",
                    "layer": "timeline",
                    "where": last["where"],
                    "quote": last["quote"],
                    "conflict_with": first["where"],
                    "what": (f"时间轴可能漂移：「{first['label']}」在第"
                             f"{first['chapter_index']}章和第"
                             f"{last['chapter_index']}章各出现一次，"
                             f"中间隔了 {gap} 章"),
                    "fix": (f"确认这两处指的是同一时刻；"
                            f"若是同一事件，中间的时间跨度要交代清楚"),
                    "basis": (f"第{first['chapter_index']}章「{first['raw']}」与"
                              f"第{last['chapter_index']}章「{last['raw']}」"
                              f"都指向「{anchor}」"),
                    "auto_fixable": False,
                })
    return issues


# ──────────────────────────────────────────────────────── 3. 数值一致性

def _extract_numbers(chs: list[dict[str, Any]]
                     ) -> dict[str, list[dict[str, Any]]]:
    """抽取数值型实体，按规则分组。"""
    out: dict[str, list[dict[str, Any]]] = {}
    for rule in NUMBER_RULES:
        items: list[dict[str, Any]] = []
        for ch in chs:
            for m in rule["re"].finditer(ch["content"]):
                raw = m.group(0)
                norm = rule["norm"](m)
                # 金额：跳过「一千」这种被中文数字写的（正则只抓阿拉伯数字）
                items.append({
                    "chapter_index": ch["index"], "pos": m.start(),
                    "raw": raw, "norm": norm,
                    "where": _where(ch["index"], ch["content"], m.start()),
                    "quote": _clip(ch["content"][max(0, m.start() - 12):m.end() + 12]),
                    "context": ch["content"][max(0, m.start() - 40):m.end() + 40],
                })
        out[rule["key"]] = items
    return out


def _anchor_of(context: str) -> str:
    """取上下文里的「同一事物」锚点词（地点/人物/物品线索）。"""
    for a in ROOM_ANCHORS:
        if a in context:
            return a
    # 退而求其次：取上下文里的中文专名（2-3 字，出现在括号/引号外）
    m = re.search(r"([\u4e00-\u9fff]{2,4})(?:的|楼|区|街|路|店|院)", context)
    return m.group(1) if m else ""


def _num_scope(it: dict[str, Any], key: str = "") -> str:
    """给数值划「归属对象」（scope）。

    ★ 这是数值一致性能不能用的关键：
      「502 室」和「503 室」只有在**指同一个地点**时才是矛盾。
    归属对象的取法（按优先级）：
      0. **年龄 → 人物**：数值前文里最近的人名/称谓
      1. **邻近的场景锚点词**（公寓/楼/家/店…）
      2. **邻近的专名/地名**（「XX公寓」「XX小区」）
      3. 空 → 全局 scope（只用于最保守的规则）
    """
    ctx = it.get("context") or ""
    # 0) 年龄 → 归属到人物（取数值**前面**最近的人名/称谓）
    if key == "age":
        raw = it.get("raw") or ""
        head = ctx.split(raw)[0] if raw and raw in ctx else ctx
        # 砍掉末尾的数词残留（「今年四十八」→ 「今年」）
        head = re.sub(r"[0-9０-９一二三四五六七八九十百千两]+$", "", head)
        head = re.sub(r"(今年|现在|当时|已经|刚|才)$", "", head)
        # ★ 只取**紧邻**的名字（2-3 字）
        m = re.search(r"([\u4e00-\u9fff]{2,3})$", head)
        if m:
            cand = re.sub(r"^(等|的|和|跟|与|在|他|她|我|你|这|那|是)$",
                          "", m.group(1))
            if len(cand) >= 2:
                return "人:" + cand
    # 1) 场景锚点 —— ★ 用**类别**而不是具体词：
    #    「公寓楼下」「楼下」「502室」指向同一个地方 → 归到「居住地」
    for cls, words in SCOPE_CLASSES.items():
        for w in words:
            if w in ctx:
                return cls
    # 2) 邻近专名（「XX公寓」「XX小区」「XX路」）
    m = re.search(r"([\u4e00-\u9fff]{2,4}?(?:公寓|小区|大厦|号楼|大楼|楼|巷|街|路|"
                  r"区|院|店|城|村|镇|学校|公司|医院|车站))", ctx)
    if m:
        return m.group(1)
    return ""


def check_numbers(chs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """3. 数值一致性。

    ★ 判定（**只在同一归属对象的前提下比较**，误报率优先）：
      - **门牌号 / 楼层**：同一归属对象（如都在讲「公寓」）下出现两个不同
        门牌 → error。★ 例：第2章「502室」 vs 第5章「503室」→ 报。
      - **年龄**：同一归属对象（人物）下不同章出现不同年龄 → error
      - **金额 / 距离 / 数量**：同一归属对象下不同值 → warning
        （这些数天然会变，只提示不判定）

    ★ 跨章距离容差：门牌/楼层/年龄允许 **±2 章**；
      再远就不比了（可能确实换了地方/换了人）。
    """
    issues: list[dict[str, Any]] = []
    data = _extract_numbers(chs)

    for key in ("room", "floor", "age", "money", "distance", "count"):
        items = data.get(key) or []
        if len(items) < 2:
            continue
        rule = next((r for r in NUMBER_RULES if r["key"] == key), None)
        label = rule["label"] if rule else key

        # 按归属对象分组
        groups: dict[str, list[dict[str, Any]]] = {}
        for it in items:
            sc = _num_scope(it, key)
            # 没归属对象的，单独归到 "__global__"（只跟同组的比）
            groups.setdefault(sc or "__global__", []).append(it)

        for sc, group in groups.items():
            norms = {it["norm"] for it in group}
            if len(norms) < 2:
                continue
            if sc == "__global__":
                # ★ 无归属对象 → 只在**相邻两章**内比，且只比门牌/楼层
                if key not in ("room", "floor"):
                    continue
                group = sorted(group, key=lambda x: (x["chapter_index"], x["pos"]))
                # 只比较相邻出现的两个（避免跨章串味）
                pairs: list[tuple[dict, dict]] = []
                for a, b in zip(group, group[1:]):
                    if b["chapter_index"] - a["chapter_index"] <= 2:
                        pairs.append((a, b))
                for a, b in pairs:
                    if a["norm"] == b["norm"]:
                        continue
                    issues.append({
                        "severity": "error",
                        "layer": "number",
                        "where": b["where"],
                        "quote": b["quote"],
                        "conflict_with": a["where"],
                        "what": (f"{label}不一致：第{a['chapter_index']}章写"
                                 f"「{a['raw']}」，第{b['chapter_index']}章写"
                                 f"「{b['raw']}」"),
                        "fix": f"把「{b['raw']}」改成「{a['raw']}」",
                        "basis": (f"两处描述同一场景（第{a['chapter_index']}章 vs "
                                  f"第{b['chapter_index']}章），{label}却不同"),
                        "auto_fixable": True,
                        "auto_fix": {"from": b["raw"], "to": a["raw"]},
                    })
                continue

            # 有归属对象 → 多数派为基准
            from collections import Counter
            cnt = Counter(it["norm"] for it in group)
            base_val = cnt.most_common(1)[0][0]
            good = next(it for it in group if it["norm"] == base_val)
            odd = [it for it in group if it["norm"] != base_val]
            if not odd:
                continue
            for it in odd:
                if abs(it["chapter_index"] - good["chapter_index"]) > 2:
                    continue
                issues.append({
                    "severity": "error" if key in ("room", "floor", "age")
                                else "warning",
                    "layer": "number",
                    "where": it["where"],
                    "quote": it["quote"],
                    "conflict_with": good["where"],
                    "what": (f"{label}不一致：同一处（「{sc}」）写成「{it['raw']}」，"
                             f"别处是「{good['raw']}」"),
                    "fix": f"把「{it['raw']}」改成「{good['raw']}」",
                    "basis": (f"第{good['chapter_index']}章写「{good['raw']}」，"
                              f"第{it['chapter_index']}章写「{it['raw']}」"
                              f"（归属对象：{sc}）"),
                    "auto_fixable": True,
                    "auto_fix": {"from": it["raw"], "to": good["raw"]},
                })
    return issues


# ──────────────────────────────────────────────────────── 4. 伏笔台账

def _foreshadow_items(book: dict[str, Any]) -> list[str]:
    """从书设定里取伏笔 / 解伏笔清单（支持字符串或 {text/name} 形式）。"""
    out: list[str] = []
    for k in ("foreshadows", "resolutions"):
        for item in (book.get(k) or []):
            if isinstance(item, dict):
                s = (item.get("text") or item.get("name")
                     or item.get("content") or item.get("title") or "")
            else:
                s = str(item)
            s = s.strip()
            if s:
                out.append(s)
    return out


def _keywords(text: str, n: int = 4) -> list[str]:
    """从伏笔描述里抽关键词（2-4 字中文块）。"""
    t = str(text or "")
    parts = re.split(r"[，,。；;：:、\s（）()「」“”\"']+", t)
    words: list[str] = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if len(p) <= 4:
            words.append(p)
        else:
            # 长句 → 抽 2-gram 片段
            words.extend(p[i:i + 3] for i in range(0, min(len(p), 12), 3))
    return [w for w in words if len(w) >= 2]


def check_foreshadows(chs: list[dict[str, Any]],
                      book: dict[str, Any]) -> list[dict[str, Any]]:
    """4. 伏笔台账。

    判定：
      - **填了但没埋**：伏笔描述的关键字在全书正文里**一次都搜不到** → error
        （用户填了伏笔，正文却完全没影 → 肯定漏了）
      - **埋了但没收**：`resolutions`（解伏笔）里的关键字在正文中搜不到 → error
        （说好要收的线，正文里没有收束）
      - **埋了没收（弱信号）**：伏笔关键字出现，但**只出现在它被埋的那一章**，
        之后再无回响，且没有对应的 resolutions 条目 → warning
    """
    issues: list[dict[str, Any]] = []
    full = "\n".join(ch["content"] for ch in chs)
    if not full.strip():
        return issues

    def _hit_chapters(kw: str) -> list[int]:
        return [ch["index"] for ch in chs if kw in ch["content"]]

    fs = book.get("foreshadows") or []
    rs = book.get("resolutions") or []

    # ── 填了但没埋 ──
    for item in fs:
        text = (item.get("text") if isinstance(item, dict)
                else str(item)) or ""
        text = str(text).strip()
        if not text:
            continue
        kws = _keywords(text)
        hit_any = [k for k in kws if k in full]
        if not hit_any:
            issues.append({
                "severity": "error",
                "layer": "foreshadow",
                "where": "全书",
                "quote": _clip(text),
                "conflict_with": "",
                "what": f"伏笔未埋：设定的伏笔「{text}」在正文里找不到任何对应",
                "fix": (f"在相关章节补写伏笔「{text}」的铺垫"
                        f"（建议用其中一处关键意象：{kws[0] if kws else text}）"),
                "basis": (f"全书 {len(chs)} 章共检索 "
                          f"{len(kws)} 个关键词（{'、'.join(kws[:5])}）"
                          f"，命中 0 处"),
                "auto_fixable": False,
            })
            continue
        # ── 埋了没收（弱信号）──
        matched = [k for k in kws if k in full]
        if not matched:
            continue
        # 是否在 resolutions 里有对应条目
        resolved = False
        for r in rs:
            rtext = (r.get("text") if isinstance(r, dict) else str(r)) or ""
            rtext = str(rtext).strip()
            if not rtext:
                continue
            rkws = _keywords(rtext)
            if any(k in full for k in rkws) and \
                    len(set(matched) & set(rkws)) >= 1:
                resolved = True
                break
        if resolved:
            continue
        first_hit = _hit_chapters(matched[0])
        if len(first_hit) <= 1:
            issues.append({
                "severity": "warning",
                "layer": "foreshadow",
                "where": (f"第{first_hit[0]}章" if first_hit else "全书"),
                "quote": _clip(matched[0]),
                "conflict_with": "",
                "what": f"伏笔已埋但未收：伏笔「{text}」只出现了一次，之后没有回响",
                "fix": (f"在后章补一处呼应或明确收束"
                        f"（解伏笔清单里也可以登记：{text}）"),
                "basis": (f"关键词「{matched[0]}」只出现在第 "
                          f"{first_hit} 章，共 {len(first_hit)} 处"),
                "auto_fixable": False,
            })

    # ── 说好要收的线，正文里没收 ──
    for item in rs:
        text = (item.get("text") if isinstance(item, dict) else str(item)) or ""
        text = str(text).strip()
        if not text:
            continue
        kws = _keywords(text)
        if kws and not any(k in full for k in kws):
            issues.append({
                "severity": "error",
                "layer": "foreshadow",
                "where": "全书",
                "quote": _clip(text),
                "conflict_with": "",
                "what": f"解伏笔缺失：设定的解伏笔「{text}」在正文里找不到",
                "fix": f"在对应章节补写「{text}」的收束",
                "basis": (f"检索关键词 {'、'.join(kws[:5])}，全书命中 0 处"),
                "auto_fixable": False,
            })
    return issues


# ──────────────────────────────────────────────────────── 5. 人物在场一致性

def check_presence(chs: list[dict[str, Any]],
                   known: list[str] | None = None) -> list[dict[str, Any]]:
    """5. 人物在场一致性。

    判定：
      - 某人物在第 N 章出现（名字出现）
      - 在第 N 章附近出现**离场/死亡/离开**类叙述
      - 之后（第 > N）又出现该人物 → error（人走了怎么又出现）
      - 若离场叙述在**上一章之后**才出现 → warning（顺序倒了：
        人已经出场了，才说「他走了」）
    """
    issues: list[dict[str, Any]] = []
    names = [str(n).strip() for n in (known or []) if str(n).strip()]
    if not names:
        # 没有人物卡 → 用高频 2-3 字专名兜底
        ents = _extract_entities(chs, None)
        names = [n for n, occ in ents.items()
                 if len({o["chapter_index"] for o in occ}) >= 2][:8]
    if not names:
        return issues

    for nm in names:
        appear: list[tuple[int, int, str]] = []   # (chapter, pos, quote)
        exits: list[tuple[int, int, str]] = []
        for ch in chs:
            for m in re.finditer(re.escape(nm), ch["content"]):
                appear.append((ch["index"], m.start(), _clip(
                    ch["content"][max(0, m.start() - 12):m.end() + 12])))
            for mk in EXIT_MARKERS:
                for m in re.finditer(re.escape(mk), ch["content"]):
                    # 离场词附近 30 字内出现该人名才算「这个人走了」
                    lo = max(0, m.start() - 30)
                    ctx = ch["content"][lo:m.end() + 30]
                    if nm in ctx:
                        exits.append((ch["index"], m.start(), _clip(ctx)))
        # ★ 去重：同一章里相邻的多个离场词（「搬走了」+「再也没有回来」）
        #   说的是同一件事 → 只保留一个，否则同一个问题会被报 N 次。
        exits.sort()
        dedup_exits: list[tuple[int, int, str]] = []
        for e in exits:
            if dedup_exits:
                pe = dedup_exits[-1]
                if pe[0] == e[0] and abs(pe[1] - e[1]) <= 40:
                    continue
            dedup_exits.append(e)
        exits = dedup_exits
        if not appear or not exits:
            continue
        appear.sort()
        for (ech, epos, equote) in exits:
            after = [a for a in appear if a[0] > ech]
            if after:
                ach, apos, aquote = after[0]
                issues.append({
                    "severity": "error",
                    "layer": "continuity",
                    "where": f"第{ach}章",
                    "quote": aquote,
                    "conflict_with": f"第{ech}章",
                    "what": f"人物在场矛盾：{nm} 在第{ech}章已经离场，第{ach}章又出现",
                    "fix": (f"给 {nm} 在第{ach}章安排一个合理的再登场交代"
                            f"（回返/回忆/他人转述），或改掉第{ach}章的出场"),
                    "basis": f"第{ech}章原文：「{equote}」",
                    "auto_fixable": False,
                })
            else:
                # 同章/之前出现过「离场」词，但人物还在 → 顺序倒了
                before_same = [a for a in appear if a[0] == ech]
                if before_same:
                    ach, apos, aquote = before_same[0]
                    if apos > epos:
                        issues.append({
                            "severity": "warning",
                            "layer": "continuity",
                            "where": f"第{ech}章",
                            "quote": equote,
                            "conflict_with": f"第{ech}章",
                            "what": f"离场交代顺序倒了：{nm} 先出场，之后才说已经走了",
                            "fix": "把离场交代挪到该人物出场之前",
                            "basis": f"同章内「{nm}」出现在离场叙述之前",
                            "auto_fixable": False,
                        })
    return issues


# ──────────────────────────────────────────────────────── 6. 称谓一致性

def _extract_appellations(chs: list[dict[str, Any]]
                          ) -> dict[str, list[dict[str, Any]]]:
    """抽取称谓（老王 / 王师傅 / 王老板 …）。"""
    out: dict[str, list[dict[str, Any]]] = {}
    for ch in chs:
        for pat in TITLE_PATTERNS:
            for m in pat.finditer(ch["content"]):
                full = m.group(0)
                out.setdefault(full, []).append({
                    "chapter_index": ch["index"], "pos": m.start(),
                    "where": _where(ch["index"], ch["content"], m.start()),
                    "quote": _clip(ch["content"][max(0, m.start() - 12):m.end() + 12]),
                })
    return out


def check_appellations(chs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """6. 称谓一致性。

    判定（★ 误报率优先，只报**确定**的跳变）：
      - **A 同姓多称谓**：同一姓氏下出现 ≥2 种称谓（「老王」/「王师傅」/「王老板」），
        且这些称谓**交替**使用（各有独占章节）→ warning。
        ★ 若某种称谓只在**第一次出场那一章**出现、之后统一用另一种 → 也报
          （这正是「前半本叫老王，后半本叫王师傅」的跳变）。
      - **B 同一称谓指向不同人**：同一个称谓在不同章，
        其上下文 8 字窗口里出现了**不同的专名锚点** → error。
        ★ 锚点取「紧跟在称谓后面的定语」或「称谓前的主语」——
          只看**紧邻**窗口，避免把整段文字都当候选。
    """
    issues: list[dict[str, Any]] = []
    app = _extract_appellations(chs)
    if not app:
        return issues

    # ── A) 同姓多称谓 ──
    by_surname: dict[str, list[str]] = {}
    for name in app:
        sur = surname_of(name)
        if sur:
            by_surname.setdefault(sur, []).append(name)
    for sur, group in by_surname.items():
        group = sorted(set(group))
        if len(group) < 2:
            continue
        usage = {n: sorted({o["chapter_index"] for o in app[n]}) for n in group}
        # 每种称谓的独占章节
        exclusive: dict[str, set[int]] = {}
        for n in group:
            others = set().union(*[set(usage[o]) for o in group if o != n]) \
                if len(group) > 1 else set()
            exclusive[n] = set(usage[n]) - others
        main = max(group, key=lambda n: len(usage[n]))
        for n in group:
            if n == main or not exclusive[n]:
                continue
            o = app[n][0]
            issues.append({
                "severity": "warning",
                "layer": "entity",
                "where": o["where"],
                "quote": o["quote"],
                "conflict_with": "",
                "what": f"称谓跳变：同一位「{sur}」姓人物被叫作 {n}，别处叫 {main}",
                "fix": f"统一称谓为「{main}」（或按语境明确这是两个人）",
                "basis": (f"「{n}」出现在第 {sorted(exclusive[n])[0]} 章，"
                          f"「{main}」出现在第 {sorted(usage[main])[0]} 章"),
                "auto_fixable": True,
                "auto_fix": {"from": n, "to": main},
            })

    # ── B) 同一称谓指向不同人 ──
    #   ★ 只在「**同一称谓**在**不同章**、且各自的紧邻上下文里
    #     出现了**不同的专名**」时才报。
    #   ★ 专名的判定：**必须**是「其它已知的实体名」或「明显的地名/物件名」，
    #     否则「老王开」「老王今」这种跨词边界的碎片会造成误报。
    known_entities = set(_extract_entities(chs, None).keys()) | \
        set(stop_names(_extract_entities(chs, None)))
    for name, occ in app.items():
        if len(occ) < 2:
            continue
        anchors: dict[str, set[int]] = {}
        for o in occ:
            ch = next((c for c in chs if c["index"] == o["chapter_index"]), None)
            if not ch:
                continue
            lo = max(0, o["pos"] - 6)
            hi = min(len(ch["content"]), o["pos"] + len(name) + 6)
            ctx = ch["content"][lo:hi]
            for m in re.finditer(r"[\u4e00-\u9fff]{2,3}", ctx):
                s = m.group(0)
                if s in name or s in TITLE_SUFFIXES:
                    continue
                if any(v in s for v in ("的", "了", "是", "在", "和", "就",
                                        "也", "不", "有", "他", "她", "我",
                                        "你", "们", "着", "过", "说", "道",
                                        "开", "今", "个", "上", "下", "把")):
                    continue
                # ★ 必须是**别的已知实体**（人物/地名），才算「不同的人」
                if s in known_entities and s != name and \
                        s not in _NON_PERSON_ANCHORS:
                    anchors.setdefault(s, set()).add(o["chapter_index"])
        if len(anchors) < 2:
            continue
        # 必须分属**不同章**（同章的上下文差异不算）
        by_ch = {k: sorted(v) for k, v in anchors.items()}
        chapter_sets = list(by_ch.values())
        if not chapter_sets:
            continue
        distinct_chapters = {c for cs in chapter_sets for c in cs}
        if len(distinct_chapters) < 2:
            continue
        keys = sorted(by_ch.keys(), key=lambda k: -len(by_ch[k]))[:4]
        if len(keys) < 2:
            continue
        o = occ[0]
        issues.append({
            "severity": "warning",
            "layer": "entity",
            "where": o["where"],
            "quote": o["quote"],
            "conflict_with": "",
            "what": f"称谓「{name}」在不同章节可能指不同的人",
            "fix": f"确认「{name}」在全书的指向，必要时换成更明确的称呼",
            "basis": f"紧邻上下文出现过的不同称呼对象：{'、'.join(keys)}",
            "auto_fixable": False,
        })
    return issues


# ──────────────────────────────────────────────────────── 汇总

def run_checks(chapters: list[dict[str, Any]],
               book: dict[str, Any] | None = None,
               *, known_names: list[str] | None = None) -> dict[str, Any]:
    """跑全部机械检查。返回 ``{issues, summary, stats}``。

    ★ 这是**纯函数**（不碰数据库、不调 LLM），可单测、可复现。
    """
    book = book or {}
    chs = _chapter_texts(chapters)
    if known_names is None:
        known_names = _known_names(book)

    issues: list[dict[str, Any]] = []
    issues += check_entities(chs, known_names)
    issues += check_timeline(chs)
    issues += check_numbers(chs)
    issues += check_foreshadows(chs, book)
    issues += check_presence(chs, known_names)
    issues += check_appellations(chs)

    issues = [i for i in issues if i.get("what")]
    issues.sort(key=lambda i: (SEVERITY_ORDER.get(i.get("severity", "tip"), 3),
                                i.get("layer", ""), i.get("where", "")))

    by_layer: dict[str, int] = {}
    by_sev: dict[str, int] = {}
    for i in issues:
        by_layer[i["layer"]] = by_layer.get(i["layer"], 0) + 1
        by_sev[i["severity"]] = by_sev.get(i["severity"], 0) + 1
    return {
        "issues": issues,
        "summary": (f"机械检查：{len(chs)} 章，"
                    f"{len(issues)} 条问题"
                    f"（严重 {by_sev.get('error', 0)} / "
                    f"警告 {by_sev.get('warning', 0)} / "
                    f"提示 {by_sev.get('tip', 0)}）"),
        "stats": {
            "chapters": len(chs),
            "issues": len(issues),
            "by_layer": by_layer,
            "by_severity": by_sev,
            "auto_fixable": sum(1 for i in issues if i.get("auto_fixable")),
        },
    }


def _known_names(book: dict[str, Any]) -> list[str]:
    """从书设定里取人物名（人物卡 + 原始设定）。"""
    names: list[str] = []
    cai = book.get("protagonist_ai") or {}
    chars = cai.get("characters") if isinstance(cai, dict) else cai
    if isinstance(chars, list):
        for c in chars:
            if isinstance(c, dict):
                nm = str(c.get("name") or "").strip()
                if nm:
                    names.append(nm)
            elif isinstance(c, str):
                names.append(c.strip())
    raw = str(book.get("protagonist") or "")
    if raw:
        # 从「老王，48岁，货车司机」这类设定里抠名字
        for part in re.split(r"[，,、；;\n]", raw):
            part = part.strip()
            m = re.match(r"^([\u4e00-\u9fff]{2,4})", part)
            if m and m.group(1) not in ("主人公", "主角", "男主", "女主"):
                names.append(m.group(1))
    # 去重保序
    seen: set[str] = set()
    out: list[str] = []
    for n in names:
        if n and n not in seen:
            seen.add(n)
            out.append(n)
    return out


def merge_issues(mech: list[dict[str, Any]],
                 llm: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """合并机械检查 + LLM 复核结果，去重并排序。

    去重规则：LLM 复核后如果把某条机械发现判为**误报**，
    那条机械 issue 会被标 ``status="false_positive"``（不再计入问题数）。
    """
    out: list[dict[str, Any]] = []
    for i in mech:
        d = dict(i)
        d.setdefault("source", "mechanical")
        d.setdefault("status", "open")
        out.append(d)
    for i in llm:
        d = dict(i)
        d.setdefault("source", "llm")
        d.setdefault("status", "open")
        d.setdefault("severity", "warning")
        d.setdefault("layer", "continuity")
        out.append(d)

    # ★ LLM 复核可以「否决」机械发现：LLM 返回 issues 里若含
    #   {"reject": "<机械 issue 的 key>", "reason": "..."} → 标记误报
    mech_keys = {m.get("issue_key") for m in mech if m.get("issue_key")}
    for d in out:
        rej = d.get("reject")
        if rej and rej in mech_keys:
            for m in out:
                if m.get("issue_key") == rej:
                    m["status"] = "false_positive"
                    m["reject_reason"] = d.get("reason") or d.get("what") or ""
    live = [d for d in out if d.get("status") != "false_positive"]
    live.sort(key=lambda i: (SEVERITY_ORDER.get(i.get("severity", "tip"), 3),
                             i.get("layer", ""), i.get("where", "")))
    return live


def issue_key(issue: dict[str, Any]) -> str:
    """给 issue 生成稳定 key（供 LLM 复核时引用）。"""
    return "|".join([
        str(issue.get("layer") or ""),
        str(issue.get("where") or ""),
        str(issue.get("what") or "")[:40],
    ])


def with_keys(issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """给每条 issue 附上 issue_key（供前端/存储引用）。"""
    out = []
    for i in issues:
        d = dict(i)
        d["issue_key"] = issue_key(d)
        out.append(d)
    return out
