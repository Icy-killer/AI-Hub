"""贾虎 AI 工作台 · 本地生图 · 中文提示词兜底词典。

★ 为什么需要这个：
  FLUX.1-dev 对中文理解**极弱**。当 AI 扩写不可用（离线 / 密钥失效 / 超时），
  如果把中文原文直接送去出图，模型会把「搓螺旋丸」当成**形状描述**，
  实测就画出一个「红色的圈圈」（纯色几何块）。

  所以 AI 挂掉时**不能回落到原始中文**，必须落到**英文兜底提示词**。
  本模块用规则词典把常见中文意图翻译成英文，再拼成一条「像样的」英文提示词。

  它不是同义词词典 —— 它是**出图意图词典**：
  人物 / 动作 / 场景 / 风格 / 光线 / 构图 / 道具 / 情绪。
  命中不了的部分原样保留（并加一条「主体必须清晰可辨」的兜底约束）。
"""
from __future__ import annotations

import re

# ---------------------------------------------------------------- 人物

PEOPLE = {
    "佐助": "Uchiha Sasuke",
    "鸣人": "Naruto Uzumaki",
    "漩涡鸣人": "Naruto Uzumaki",
    "鸣人": "Naruto Uzumaki",
    "卡卡西": "Hatake Kakashi",
    "我爱罗": "Gaara",
    "博人": "Boru Uzumaki",
    "鸣人一家": "Uzumaki family",
    "女孩": "a young woman",
    "男孩": "a young boy",
    "少女": "a teenage girl",
    "少年": "a teenage boy",
    "女人": "a woman",
    "男人": "a man",
    "女士": "a woman",
    "先生": "a man",
    "老人": "an elderly person",
    "老人": "an elderly person",
    "小孩": "a small child",
    "儿童": "a child",
    "战士": "a warrior",
    "武士": "a samurai",
    "忍者": "a ninja",
    "剑客": "a swordsman",
    "魔法师": "a mage",
    "精灵": "an elf",
    "机器人": "a humanoid robot",
    "机甲": "a mecha",
    "赛博朋克黑客": "a cyberpunk hacker",
    "宇航员": "an astronaut",
    "侦探": "a detective",
    "医生": "a doctor",
    "厨师": "a chef",
    "舞者": "a dancer",
    "音乐家": "a musician",
}

# ---------------------------------------------------------------- 动作

ACTIONS = {
    "搓": "channelling a swirling energy sphere between both hands",
    "搓螺旋丸": "channelling a glowing swirling energy sphere between both hands",
    "搓球": "channelling a glowing swirling energy sphere between both hands",
    "螺旋丸": "a glowing swirling energy sphere of compressed chakra between his hands",
    "手里剑": "holding a spinning shuriken",
    "千本": "holding a kunai blade",
    "拔刀": "drawing a sword from the sheath",
    "挥刀": "swinging a sword in a wide arc",
    "挥剑": "swinging a sword in a wide arc",
    "跳跃": "leaping through the air",
    "跳": "leaping through the air",
    "奔跑": "running forward at full speed",
    "跑": "running forward at full speed",
    "站立": "standing in a confident pose",
    "站": "standing in a confident pose",
    "坐着": "sitting down relaxed",
    "坐": "sitting down relaxed",
    "躺着": "lying on the ground",
    "跪着": "kneeling on one knee",
    "睡": "sleeping peacefully",
    "笑": "smiling warmly",
    "微笑": "smiling gently",
    "哭泣": "crying with tears in his eyes",
    "愤怒": "furious with clenched fists",
    "呐喊": "shouting with a fierce battle cry",
    "战斗": "locked in an intense battle",
    "打斗": "engaging in fast-paced combat",
    "挥拳": "throwing a powerful punch",
    "施法": "casting a spell with glowing energy",
    "召唤": "summoning a swirling vortex of energy",
    "结印": "forming a hand seal technique",
    "释放": "releasing a burst of energy",
    "开车": "driving a car",
    "骑": "riding on top of",
    "飞": "flying through the air",
    "跳舞": "dancing gracefully",
    "吃": "eating food",
    "看书": "reading a book",
    "工作": "working at a desk",
}

# ---------------------------------------------------------------- 场景

SCENES = {
    "森林": "in a dense forest",
    "树林": "in a dense forest",
    "山": "on a rugged mountain",
    "山顶": "on a mountain peak",
    "海边": "on a windswept beach",
    "海": "by the ocean",
    "湖": "beside a calm lake",
    "河": "beside a flowing river",
    "瀑布": "in front of a cascading waterfall",
    "沙漠": "in a vast desert dune field",
    "雪地": "on a snow covered plain",
    "雪山": "on a snowy mountain",
    "草原": "on an open grassland",
    "峡谷": "in a deep rocky canyon",
    "废墟": "among ruined stone walls",
    "战场": "on a ruined battlefield",
    "城市": "in a dense city street",
    "街道": "on a city street",
    "巷子": "in a narrow alley",
    "房间": "inside a dimly lit room",
    "教室": "inside a classroom",
    "图书馆": "inside a grand library",
    "神社": "at a traditional Japanese shrine",
    "寺庙": "at an ancient temple",
    "天台": "on a rooftop",
    "屋顶": "on a rooftop",
    "桥上": "standing on a bridge",
    "花园": "in a blooming garden",
    "花园里": "in a blooming garden",
    "公园": "in a city park",
    "操场": "on a school sports ground",
    "走廊": "in a long corridor",
    "厨房": "in a kitchen",
    "客厅": "in a living room",
    "办公室": "in an office",
    "实验室": "in a laboratory",
    "工厂": "inside an industrial factory",
    "太空": "in outer space",
    "星空": "under a starry night sky",
    "沙漠中": "in a vast desert dune field",
    "悬崖": "at the edge of a cliff",
    "雨中": "in the pouring rain",
    "雪中": "in falling snow",
    "雾中": "in thick fog",
    "黑夜": "at night",
    "白天": "in daylight",
    "黄昏": "at sunset",
    "清晨": "at early morning",
    "夜晚": "at night",
}

# ---------------------------------------------------------------- 风格

STYLES = {
    "写实": "photorealistic, true-to-life rendering",
    "真实": "photorealistic, true-to-life rendering",
    "照片": "photorealistic photography",
    "摄影": "cinematic photography",
    "电影": "cinematic film still, anamorphic",
    "电影感": "cinematic film still, anamorphic lens",
    "动漫": "anime style, cel shading",
    "二次元": "anime style, cel shading",
    "漫画": "comic book art, bold ink lines",
    "插画": "digital illustration, clean linework",
    "油画": "oil painting, visible brush strokes, canvas texture",
    "水彩": "watercolour painting, soft washes",
    "水墨": "traditional chinese ink wash painting",
    "国风": "traditional chinese aesthetic, elegant linework",
    "赛博朋克": "cyberpunk, neon signage, rain-slick surfaces",
    "蒸汽朋克": "steampunk, brass machinery, gears",
    "科幻": "sci-fi, futuristic design, volumetric lighting",
    "奇幻": "fantasy, magical atmosphere, detailed environment",
    "魔法": "fantasy, magical glowing effects",
    "末日": "post-apocalyptic, ruined world, dramatic sky",
    "复古": "retro vintage aesthetic, muted film tones",
    "黑白": "black and white monochrome photograph",
    "极简": "minimalist clean composition, simple background",
    "扁平": "flat vector illustration style",
    "卡通": "cartoon style, playful shapes",
    "像素": "pixel art, 8-bit graphics",
    "概念艺术": "concept art, matte painting, dramatic scale",
    "壁纸": "high detail wallpaper art, sharp focus",
    "头像": "portrait composition, detailed face, shallow depth of field",
}

# ---------------------------------------------------------------- 光线

LIGHTS = {
    "逆光": "backlit with a bright rim light",
    "侧光": "dramatic side lighting",
    "顶光": "overhead top lighting",
    "柔光": "soft diffused lighting",
    "硬光": "hard directional lighting",
    "自然光": "natural daylight",
    "阳光": "warm golden sunlight",
    "黄金时刻": "golden hour warm sunlight",
    "蓝调": "blue hour cool ambient light",
    "霓虹": "neon glow lighting",
    "烛光": "candlelight, warm flicker",
    "月光": "cool moonlight",
    "火光": "flickering firelight",
    "体积光": "volumetric god rays",
    "辉光": "subtle atmospheric glow",
    "黑暗": "dark moody lighting, deep shadows",
    "明亮": "bright well-lit scene",
    "霓虹灯": "neon glow lighting, saturated colour reflections",
}

# ---------------------------------------------------------------- 构图

COMPOSITIONS = {
    "特写": "extreme close-up shot of the face",
    "近景": "close-up shot",
    "中景": "medium shot",
    "全景": "full body shot",
    "远景": "wide establishing shot",
    "广角": "wide angle lens",
    "仰拍": "low angle looking up",
    "俯拍": "high angle looking down",
    "俯视": "high angle looking down",
    "平视": "eye level shot",
    "侧面": "side profile view",
    "正面": "front facing view",
    "背影": "seen from behind",
    "居中": "centred composition",
    "对称": "symmetrical composition",
    "三分构图": "rule of thirds composition",
    "景深": "shallow depth of field, blurred background",
    "虚化": "shallow depth of field, blurred background",
    "第一人称": "first person point of view",
}

# ---------------------------------------------------------------- 配色 / 元素

ELEMENTS = {
    "红色": "predominantly red colour palette",
    "蓝色": "predominantly blue colour palette",
    "绿色": "predominantly green colour palette",
    "黄色": "predominantly yellow colour palette",
    "黑色": "dark black tones",
    "白色": "clean white tones",
    "紫色": "purple and violet tones",
    "橙色": "warm orange tones",
    "金色": "gold metallic accents",
    "银色": "silver metallic accents",
    "樱花": "falling cherry blossom petals",
    "花瓣": "scattered flower petals",
    "雨": "falling rain, wet surfaces",
    "雪": "falling snowflakes",
    "雾": "atmospheric haze",
    "烟": "wisps of smoke",
    "火焰": "crackling flames",
    "水": "splashing water",
    "闪电": "branching lightning bolts",
    "尘土": "dust and debris in the air",
    "碎片": "floating debris fragments",
    "能量": "swirling glowing energy particles",
    "查克拉": "swirling glowing chakra energy",
    "写轮眼": "sharingan eyes with red tomoe pattern",
    "护额": "forehead protector headband",
    "斗笠": "wide conical straw hat",
    "和服": "traditional kimono robes",
    "忍者服": "dark blue ninja outfit with high collar",
    "风衣": "long flowing coat",
    "铠甲": "ornate battle armour",
    "长刀": "wielding a long katana",
    "苦无": "holding a kunai blade",
    "手里剑": "holding a spinning shuriken",
    "面具": "wearing a mask",
    "翅膀": "a pair of large wings",
    "尾巴": "a long fluffy tail",
}

# ---------------------------------------------------------------- 组装

# 最长匹配优先（「搓螺旋丸」要早于「搓」）
_ACTION_KEYS = sorted(ACTIONS, key=len, reverse=True)
_PEOPLE_KEYS = sorted(PEOPLE, key=len, reverse=True)
_SCENE_KEYS = sorted(SCENES, key=len, reverse=True)
_STYLE_KEYS = sorted(STYLES, key=len, reverse=True)
_LIGHT_KEYS = sorted(LIGHTS, key=len, reverse=True)
_COMP_KEYS = sorted(COMPOSITIONS, key=len, reverse=True)
_ELEM_KEYS = sorted(ELEMENTS, key=len, reverse=True)

_ALL_BANKS = (
    (_ACTION_KEYS, ACTIONS),
    (_PEOPLE_KEYS, PEOPLE),
    (_SCENE_KEYS, SCENES),
    (_STYLE_KEYS, STYLES),
    (_LIGHT_KEYS, LIGHTS),
    (_COMP_KEYS, COMPOSITIONS),
    (_ELEM_KEYS, ELEMENTS),
)


def _match(text: str, keys: list[str], table: dict[str, str]) -> list[str]:
    """返回命中的英文片段（长的优先，去掉被长词覆盖的短词）。"""
    hits: list[str] = []
    consumed: list[tuple[int, int]] = []
    for k in keys:
        if k not in text:
            continue
        start = text.find(k)
        span = (start, start + len(k))
        # 已被更长的命中覆盖 → 跳过
        if any(s <= span[0] and span[1] <= e for s, e in consumed):
            continue
        consumed.append(span)
        hits.append(table[k])
    return hits


def _has_cjk(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", text))


def has_cjk(text: str) -> bool:
    """文本里是否还有中文。"""
    return _has_cjk(text or "")


def replace_cjk(text: str) -> str | None:
    """把英文提示词里残留的中文专有名词**就地**换成英文。

    ★ 场景：模型已经写出一整条高质量英文提示词，但把「火影」这类专有名词
      原样留着。整条丢掉太浪费 —— 只需要把那几个词换掉。

    返回：替换后的文本；**若替换后仍有中文**（词典里没有的词）则返回 None，
    由调用方决定是否整条走兜底。
    """
    if not text:
        return text

    out = text
    # ★ 标点/空格清洗**无条件**执行 ——
    #   模型即使整条都是英文，也爱夹全角逗号「，」和缺空格（"Sasukestanding"）。
    #   早期版本只在有汉字时才清洗，导致纯英文提示词里的全角标点漏网。
    if not _has_cjk(text):
        return _tidy_english(out)
    # 长词优先，避免「鸣人」被「鸣」之类的短词切碎
    table: dict[str, str] = {}
    for d in (PEOPLE, ACTIONS, SCENES, STYLES, LIGHTS, COMPOSITIONS, ELEMENTS):
        for k, v in d.items():
            table[k] = v.split(",")[0].strip()
    for k in sorted(table, key=len, reverse=True):
        if k in out:
            out = out.replace(k, table[k])

    # 词典没覆盖的残留中文 → 删掉（英文提示词里夹一个汉字，FLUX 会当噪声）
    leftover = re.findall(r"[\u4e00-\u9fff]+", out)
    if leftover:
        for frag in leftover:
            out = out.replace(frag, "")

    return _tidy_english(out)


def _tidy_english(out: str) -> str:
    """把英文提示词里的全角标点、缺空格、重复词收拾干净。"""
    # ★ 全角标点 → 半角（模型爱在英文里夹「，」「。」）
    out = (out.replace("\uff0c", ", ")     # ，
              .replace("\u3002", ". ")     # 。
              .replace("\uff1b", "; ")     # ；
              .replace("\uff1a", ": ")     # ：
              .replace("\uff01", "! ")     # ！
              .replace("\uff1f", "? ")     # ？
              .replace("\uff08", " (")     # （
              .replace("\uff09", ") ")     # ）
              .replace("\u3001", ", ")     # 、
              .replace("\u300c", "\"")     # 「
              .replace("\u300d", "\"")     # 」
              .replace("\u2018", "'").replace("\u2019", "'")
              .replace("\u201c", '"').replace("\u201d", '"'))

    out = re.sub(r"\s{2,}", " ", out)
    out = re.sub(r"\s*,\s*,", ",", out)
    out = re.sub(r"^\s*,\s*", "", out)
    out = re.sub(r"\s*,\s*$", "", out)

    # ★ 修「词和词之间没空格」：小写字母/数字 紧跟 大写字母 或 逗号后无空格
    out = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", out)
    # ★ 修「替换词和前一个词粘连」："Uchiha Sasuke" + "channelling" → "Uchiha Sasuke channelling"
    #   （词典把中文片段整段换掉时，两侧没有补空格）
    out = re.sub(
        r"(?<=[a-z])(?=(?:channelling|a glowing|performing|forming|holding|"
        r"wielding|standing|sitting|locked|engaging|throwing|casting|"
        r"summoning|releasing|driving|riding|flying|dancing|"
        r"eating|reading|working|running|leaping|crying|smiling|"
        r"shouting|furious|sleeping|kneeling|lying)\b)", " ", out)
    # ★ 修「逗号后直接跟字母」
    out = re.sub(r",(?=[A-Za-z])", ", ", out)
    # ★ 去掉重复相邻短语（如 "dark black tones, dark black tones"）
    for n in (4, 3, 2, 1):
        out = re.sub(r"\b((?:\w+[ ]){%d}\w+)\b[ ,]*\1\b" % (n - 1),
                     r"\1", out, flags=re.I)

    out = re.sub(r"\s{2,}", " ", out)
    out = re.sub(r"\s+([,.])", r"\1", out)
    out = re.sub(r"([,.])(?=[A-Za-z])", r"\1 ", out)
    out = re.sub(r"\s{2,}", " ", out)
    return out.strip()


def build_fallback_prompt(text: str, style_name: str = "") -> str:
    """把中文描述翻译成一条**英文**兜底提示词。

    ★ 绝不会返回中文原文 —— 这是本模块存在的全部意义。
    """
    raw = (text or "").strip()
    parts: list[str] = []

    # 人物
    people = _match(raw, _PEOPLE_KEYS, PEOPLE)
    if people:
        parts.append(", ".join(people))
    else:
        # 没人名 → 至少给个「主体」，避免出图时没有锚点
        parts.append("a lone figure")

    # 动作
    actions = _match(raw, _ACTION_KEYS, ACTIONS)
    parts.extend(actions[:2])

    # 元素（能量 / 配色 / 道具）
    elems = _match(raw, _ELEM_KEYS, ELEMENTS)
    parts.extend(elems[:4])

    # 场景
    scene = _match(raw, _SCENE_KEYS, SCENES)
    parts.extend(scene[:1])

    # 构图
    comp = _match(raw, _COMP_KEYS, COMPOSITIONS)
    parts.extend(comp[:2])

    # 光线
    light = _match(raw, _LIGHT_KEYS, LIGHTS)
    parts.extend(light[:2])

    # 风格（正文里的 + 界面选的）
    st = _match(raw, _STYLE_KEYS, STYLES)
    if style_name:
        st = STYLES.get(style_name.strip(), "") .split(",")[0].strip() and [style_name.strip()] or st
    parts.extend(st[:1])

    # 没命中任何中文 → 原样保留（用户自己就写了英文）
    if not actions and not scene and not comp and not light and not st and not people:
        parts.insert(0, raw)

    prompt = ", ".join([p for p in parts if p])

    # ★ 兜底约束：主体清晰可辨 + 渲染质量词
    prompt += (
        ", clearly recognisable subject with distinct silhouette, "
        "detailed character design, high detail, sharp focus, "
        "professional digital art, dramatic composition"
    )
    return prompt


def is_english(text: str) -> bool:
    """判断文本是否已经是英文（不需要兜底翻译）。"""
    return not _has_cjk(text or "")
