"""出行游玩 · 知识库（品类 / 时段适配 / 方案模板）。

**这个文件是「匹配规则」的来源。**
核心思想：**时间窗 + 人员偏好 → 品类**。

比如「晚上 6 点-10 点」：
  - 按摩 → 营业到 24:00 → 匹配
  - KTV → 营业到 02:00 → 匹配
  - 景点（博物馆）→ 17:00 关门 → **不匹配**
  - 早市/早茶 → 11:00 才开 → **不匹配**

这样规则就能直接判断，不用问模型。
"""
from __future__ import annotations

from typing import Any

# ================================================================
# 1. 品类
# ================================================================
#: 品类 / 图标 / 建议时长(分) / 人均(元) / 适合同行者 / 适配节奏 / 说明
CATEGORIES: dict[str, dict[str, Any]] = {
    "景点": {
        "icon": "🏞️", "duration": 120, "cost": 80,
        "for": "情侣,朋友,亲子,独处", "pace": "慢",
        "desc": "公园、湿地、古村、博物馆。户外为主，白天最合适。",
    },
    "餐饮": {
        "icon": "🍽️", "duration": 90, "cost": 180,
        "for": "情侣,朋友,家人,独处", "pace": "中",
        "desc": "正餐、粤菜、本地私房菜。饭点前后 1 小时最舒服。",
    },
    "夜宵": {
        "icon": "🦐", "duration": 90, "cost": 120,
        "for": "朋友,情侣", "pace": "快",
        "desc": "大排档、烧烤、粥档、砂锅粥。夜里才热闹。",
    },
    "娱乐": {
        "icon": "🎳", "duration": 150, "cost": 200,
        "for": "朋友,情侣", "pace": "中",
        "desc": "桌游、密室、电玩城、Livehouse。适合一群人。",
    },
    "KTV": {
        "icon": "🎤", "duration": 150, "cost": 150,
        "for": "朋友,情侣", "pace": "快",
        "desc": "量贩式 KTV。晚上主场，唱歌解压。",
    },
    "按摩": {
        "icon": "💆", "duration": 90, "cost": 250,
        "for": "情侣,朋友,独处", "pace": "慢",
        "desc": "泰式/中式/足浴/SPA。跑完一天或加班后最解乏。",
    },
    "酒吧": {
        "icon": "🍸", "duration": 120, "cost": 200,
        "for": "朋友,情侣", "pace": "慢",
        "desc": "清吧、精酿、威士忌吧。适合聊天，微醺。",
    },
    "咖啡": {
        "icon": "☕", "duration": 60, "cost": 60,
        "for": "情侣,独处,朋友", "pace": "慢",
        "desc": "精品咖啡、烘焙店。下午茶时段。",
    },
    "购物": {
        "icon": "🛍️", "duration": 120, "cost": 300,
        "for": "家人,情侣", "pace": "中",
        "desc": "商圈、百货、免税。冬天和雨天备选。",
    },
    "亲子": {
        "icon": "🧸", "duration": 150, "cost": 150,
        "for": "亲子", "pace": "中",
        "desc": "乐园、海洋馆、农场、博物馆儿童区。带星宝优先。",
    },
    "运动": {
        "icon": "🏸", "duration": 90, "cost": 80,
        "for": "朋友,情侣", "pace": "快",
        "desc": "羽毛球、网球、游泳、健身。白天或傍晚。",
    },
    "酒店": {
        "icon": "🏨", "duration": 0, "cost": 500,
        "for": "情侣,家人,朋友", "pace": "慢",
        "desc": "过夜用。山顶民宿是偏好方向（约 500/晚）。",
    },
    "商圈": {
        "icon": "🏙️", "duration": 120, "cost": 150,
        "for": "情侣,朋友,家人", "pace": "中",
        "desc": "综合体、步行街。吃饭 + 逛街一条龙。",
    },
}

CATEGORY_ORDER = ["景点", "餐饮", "夜宵", "娱乐", "KTV", "按摩", "酒吧",
                   "咖啡", "购物", "亲子", "运动", "酒店", "商圈"]

#: 分类归属的大类，用于按目标筛选
GROUP_OF = {
    "景点": "sight", "亲子": "sight", "运动": "sight",
    "餐饮": "food", "夜宵": "food", "咖啡": "food",
    "娱乐": "play", "KTV": "play", "酒吧": "play", "按摩": "play",
    "购物": "shop", "商圈": "shop", "酒店": "stay",
}

# ================================================================
# 2. 时段适配
# ================================================================
#: 时段名 / 起 / 止 / 适配品类 / 说明
TIME_SLOTS: list[dict[str, Any]] = [
    {"name": "早餐", "from": 6.0, "to": 10.0,
     "cats": ["餐饮", "咖啡"], "desc": "早茶、早市、简餐"},
    {"name": "上午", "from": 9.0, "to": 12.0,
     "cats": ["景点", "亲子", "购物", "运动"], "desc": "户外与场馆的黄金时段"},
    {"name": "午餐", "from": 11.0, "to": 14.0,
     "cats": ["餐饮", "商圈"], "desc": "正餐"},
    {"name": "下午", "from": 13.0, "to": 17.0,
     "cats": ["景点", "咖啡", "购物", "亲子", "商圈"], "desc": "下午茶、闲逛"},
    {"name": "傍晚", "from": 17.0, "to": 19.0,
     "cats": ["餐饮", "运动", "商圈", "夜宵"], "desc": "饭点前后的活动"},
    {"name": "夜晚", "from": 19.0, "to": 23.0,
     "cats": ["KTV", "酒吧", "按摩", "娱乐", "夜宵", "餐饮"], "desc": "夜生活主场"},
    {"name": "深夜", "from": 22.0, "to": 26.0,
     "cats": ["夜宵", "KTV", "酒吧"], "desc": "宵夜、续摊"},
    {"name": "全天", "from": 0.0, "to": 24.0,
     "cats": CATEGORY_ORDER, "desc": "不限时段"},
]

#: 各类目的**建议营业时段**（小时，end 可以 >24 表示跨夜）
#: 地点库里的地点如果没写 open_from/open_to，就用这个兜底。
DEFAULT_HOURS: dict[str, tuple[float, float]] = {
    "景点": (9.0, 17.5),
    "亲子": (9.5, 18.0),
    "运动": (9.0, 22.0),
    # ★ 餐饮是一天两顿：午市 11:00-14:30 + 晚市 17:00-22:00。
    #   之前写 (11.0, 14.5) 只覆盖午市，导致「晚上 6 点」排不出吃饭的地方。
    "餐饮": (11.0, 22.0),
    "夜宵": (18.0, 26.0),
    "咖啡": (8.0, 22.0),
    "购物": (10.0, 22.0),
    "商圈": (10.0, 22.0),
    "娱乐": (13.0, 24.0),
    "KTV": (14.0, 26.0),
    "酒吧": (18.0, 26.0),
    "按摩": (11.0, 25.0),
    "酒店": (0.0, 24.0),
}

# ================================================================
# 3. 玩法目标模板
# ================================================================
#: code / 名称 / 图标 / 天数 / 时长 / 时段 / 品类组 / 需要车 / 需要住 / 节奏 / 描述
#: ★ ``cats`` 是**实际品类顺序**，不是分组 —— 顺序就是行程的先后。
#:   晚上的目标一律「餐饮在前，娱乐在后」：先吃饭，再玩。
GOAL_TEMPLATES: list[dict[str, Any]] = [
    {
        "code": "weekend_drive_1d", "name": "周末自驾 1 日游", "icon": "🚗",
        "days": 1, "duration_hours": 10, "start_hour": 8.0, "end_hour": 18.0,
        "cats": ["景点", "餐饮", "咖啡", "商圈"],
        "needs_car": 1, "needs_hotel": 0,
        "pace": "中", "budget": "中",
        "desc": "早上出发去一个近的地方，上午逛、下午玩、傍晚吃饭回来。",
    },
    {
        "code": "weekend_drive_2d", "name": "周末自驾 2 日游", "icon": "🛣️",
        "days": 2, "duration_hours": 32, "start_hour": 8.0, "end_hour": 20.0,
        "cats": ["景点", "餐饮", "咖啡", "景点", "商圈"],
        "needs_car": 1, "needs_hotel": 1,
        "pace": "中", "budget": "中",
        "desc": "两天一夜：第一天远一点看风景，晚上住一晚，第二天周边玩 + 吃。",
    },
    {
        "code": "night_out", "name": "夜间娱乐 4 小时", "icon": "🌃",
        "days": 1, "duration_hours": 4, "start_hour": 18.0, "end_hour": 22.0,
        "cats": ["餐饮", "按摩", "KTV", "酒吧", "夜宵", "娱乐"],
        "needs_car": 0, "needs_hotel": 0,
        "pace": "快", "budget": "中",
        "desc": "下班后放松一下：吃饭 + 按摩或 KTV，两三个小时。",
    },
    {
        "code": "date_night", "name": "二人约会之夜", "icon": "💕",
        "days": 1, "duration_hours": 4, "start_hour": 18.0, "end_hour": 22.0,
        "cats": ["餐饮", "咖啡", "酒吧", "按摩"],
        "needs_car": 0, "needs_hotel": 0,
        "pace": "慢", "budget": "中",
        "desc": "两个人：好一点的餐厅 + 散步/酒吧/按摩。",
    },
    {
        "code": "family_day", "name": "家庭亲子游", "icon": "🧸",
        "days": 1, "duration_hours": 8, "start_hour": 9.0, "end_hour": 17.0,
        "cats": ["亲子", "景点", "餐饮", "咖啡"],
        "needs_car": 1, "needs_hotel": 0,
        "pace": "慢", "budget": "中",
        "desc": "带星宝或长辈：节奏慢、车程短、有午休。",
    },
    {
        "code": "food_tour", "name": "美食探店半日", "icon": "🍜",
        "days": 1, "duration_hours": 5, "start_hour": 11.0, "end_hour": 16.0,
        "cats": ["餐饮", "餐饮", "咖啡", "夜宵"],
        "needs_car": 0, "needs_hotel": 0,
        "pace": "慢", "budget": "中",
        "desc": "一顿接一顿，专注吃。",
    },
    {
        "code": "relax_day", "name": "躺平放松日", "icon": "🍵",
        "days": 1, "duration_hours": 6, "start_hour": 10.0, "end_hour": 16.0,
        "cats": ["咖啡", "按摩", "商圈", "餐饮"],
        "needs_car": 0, "needs_hotel": 0,
        "pace": "慢", "budget": "高",
        "desc": "咖啡、按摩、书店，什么都不赶。",
    },
    {
        "code": "business_trip", "name": "商务招待", "icon": "🤝",
        "days": 1, "duration_hours": 5, "start_hour": 18.0, "end_hour": 23.0,
        "cats": ["餐饮", "咖啡", "酒吧", "娱乐"],
        "needs_car": 1, "needs_hotel": 0,
        "pace": "中", "budget": "高",
        "desc": "陪客户/朋友吃饭 + 消遣，要体面、安静、不吵。",
    },
]

# ================================================================
# 4. 节奏 → 每日安排点数
# ================================================================
PACE_SLOTS = {
    "慢": 3,      # 一天 3 个点（含吃饭）
    "中": 4,
    "快": 5,
}

#: 单程车程上限（分钟），超过就不排这一站
MAX_DRIVE_MIN = 90

#: 车内单次最长（公里）—— 极氪 7X 续航 500km，实际单程留一半余量
VEHICLE_RANGE_FACTOR = 0.5


def slot_for_hour(h: float) -> dict[str, Any]:
    """给一个钟点，找到对应的时段。"""
    hh = h % 24
    for s in TIME_SLOTS:
        if s["from"] <= hh < s["to"]:
            return s
    return TIME_SLOTS[-1]


def categories_for_window(start: float, end: float) -> list[str]:
    """一个时间窗里，哪些品类是「开着的」。

    规则：品类的营业时段与窗口有**至少 30 分钟交集**就算开着。
    ★ 营业时段可能跨夜（KTV 14:00→26:00），要在 -24/0/+24 三个平移上分别算。
    """
    out: list[str] = []
    for cat in CATEGORY_ORDER:
        df, dt = DEFAULT_HOURS.get(cat, (0.0, 24.0))
        opened = False
        for base in (-24.0, 0.0, 24.0):
            pf = df + base
            pt = dt + base
            lo = max(pf, start)
            hi = min(pt, end)
            if hi - lo >= 0.5:      # 至少 30 分钟
                opened = True
                break
        if opened:
            out.append(cat)
    return out


def hours_for(cat: str) -> tuple[float, float]:
    """品类的默认营业时段。"""
    return DEFAULT_HOURS.get(cat, (0.0, 24.0))
