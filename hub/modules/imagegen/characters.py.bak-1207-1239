"""贾虎 AI 工作台 · 本地生图 · 角色档案（专人专图）。

「专人专图」= 固定某个角色形象出图，保持人设一致。
雪宝的角色档案从原项目 ``~/Documents/deepseek-harness/娱乐/雪宝形象标准/`` 迁入，
母版图从 ``成品/`` 目录导入到 ``imagegen_character_refs``。

场景预设（景别/场景/服装）从原项目的 ``出图.py`` 迁过来，
中文名 + 英文提示词一一对应。
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

from . import paths, store

# ---------------------------------------------------------------- 雪宝身份核心

XUEBAO_HAIR_LONG = (
    "Her hair is long and dark brown-black, straight and smooth, parted to one side, "
    "falling past her shoulders in a simple natural way, a few soft wispy strands at the forehead "
    "and beside her cheeks, the ends slightly tapered and resting straight down. "
)

XUEBAO_HAIR_TWINT = (
    "Her dark brown-black hair is parted down the middle and tied into two low pigtails, "
    "one on each side of her head, the pigtails hanging down past her shoulders "
    "with soft loose waves and wispy flyaway strands at the ends, "
    "her ears fully visible, two plain black hair ties. "
)

XUEBAO_HAIR_BUN = (
    "Her dark brown-black hair is gathered up into a high messy bun on top of her head, "
    "the rest of her hair loose and soft around her face, "
    "a few wispy strands escaping at the temples and the nape of her neck, "
    "her ears fully visible, a plain beige scrunchie holding the bun. "
)

XUEBAO_HAIR_LOW = (
    "Her dark brown-black hair is swept back off her face and tied into a low ponytail "
    "at the nape of her neck, a few soft wispy strands left loose around her temples and cheeks, "
    "her ears fully visible, the ponytail hanging down her back with soft loose waves at the ends. "
)

XUEBAO_IDENTITY = (
    "Studio portrait photograph of the SAME woman as in the reference photo. "
    "Keep her face exactly as it appears in the reference photo - same features, same nose, "
    "same age, same slim youthful build. Do not change her face, do not make her older, "
    "do not make her fuller. "
    + XUEBAO_HAIR_LONG
)

# ⛔ 绝不写嘴角/嘴唇形状描述：实测任何 "corners ... level" / "upper lip thin" 描述
#    都会让 FLUX 把嘴角画得更上扬（mouth_corner_y 从 -0.363 退化到 -0.232）。
XUEBAO_FACE = (
    "Her jaw is soft with no sharp angle, "
    "her chin broad and rounded rather than pointed, "
    "her cheeks full so that the lower part of her face is as wide as the upper part, "
    "her mouth notably wide, wider than her nose, her lips relaxed and gently closed, "
    "her nose broad with wide nostrils, "
    "her upper lip thin and her lower lip full, the features of her face generous rather than small. "
    "Her face is broad and square rather than long, the space between her eyes and her nose short, "
    "and the distance from her nose to her chin long. "
)

XUEBAO_NEUTRAL = "Her expression is calm and neutral, her lips gently closed, no smile. "
XUEBAO_SMILE = (
    "She smiles with her teeth showing, a soft closed-lip smile that lifts her cheeks "
    "slightly while her eyes stay narrow and relaxed, the upper lids still low over her eyes. "
)
XUEBAO_STUDIO = (
    "A medium shot, she is centred and her head occupies only a small part of the frame, "
    "generous empty space above her head and around her shoulders, the camera at a normal distance. "
    "Plain light grey seamless studio background, soft even studio lighting, "
    "85mm portrait lens, natural skin texture with fine pores, sharp focus on the eyes, "
    "wearing a plain white crew-neck top. "
)

# 场景预设：id → (中文名, 英文提示词, 尺寸)
XUEBAO_SCENES: dict[str, dict[str, Any]] = {
    "studio": {
        "name": "影棚 · 素颜中性",
        "size": "832x1216",
        "prompt": XUEBAO_IDENTITY.replace(XUEBAO_HAIR_LONG, XUEBAO_HAIR_TWINT)
        + XUEBAO_FACE + XUEBAO_NEUTRAL + XUEBAO_STUDIO,
    },
    "smile": {
        "name": "影棚 · 微笑",
        "size": "832x1216",
        "prompt": XUEBAO_IDENTITY.replace(XUEBAO_HAIR_LONG, XUEBAO_HAIR_TWINT)
        + XUEBAO_FACE + XUEBAO_SMILE + XUEBAO_STUDIO,
    },
    "twintails": {
        "name": "双马尾 · 中性",
        "size": "832x1216",
        "prompt": XUEBAO_IDENTITY.replace(XUEBAO_HAIR_LONG, XUEBAO_HAIR_TWINT)
        + XUEBAO_FACE + XUEBAO_NEUTRAL + XUEBAO_STUDIO,
    },
    "bun": {
        "name": "丸子头 · 中性",
        "size": "832x1216",
        "prompt": XUEBAO_IDENTITY.replace(XUEBAO_HAIR_LONG, XUEBAO_HAIR_BUN)
        + XUEBAO_FACE + XUEBAO_NEUTRAL + XUEBAO_STUDIO,
    },
    "ponytail": {
        "name": "低马尾 · 中性",
        "size": "832x1216",
        "prompt": XUEBAO_IDENTITY.replace(XUEBAO_HAIR_LONG, XUEBAO_HAIR_LOW)
        + XUEBAO_FACE + XUEBAO_NEUTRAL + XUEBAO_STUDIO,
    },
    "straight": {
        "name": "直发披肩 · 日常",
        "size": "1024x1024",
        "prompt": XUEBAO_IDENTITY + XUEBAO_FACE + XUEBAO_NEUTRAL
        + "Casual medium shot, she wears a plain dark grey round-neck t-shirt, "
          "her straight dark hair hanging naturally down past her shoulders, "
          "plain light grey wall behind her, soft natural window light from the side, "
          "35mm lens, natural skin texture with fine pores.",
    },
    "beach": {
        "name": "海边 · 藏青吊带",
        "size": "832x1216",
        "prompt": XUEBAO_IDENTITY + XUEBAO_FACE + XUEBAO_NEUTRAL
        + "Medium shot, she stands on a seaside balcony in bright daylight, "
          "wearing a deep navy spaghetti-strap top, looking at the camera, blue sea behind her. "
          "35mm lens, natural skin texture, sharp focus on the eyes.",
    },
    "lake": {
        "name": "湖边 · 灰开衫白裙",
        "size": "832x1216",
        "prompt": XUEBAO_IDENTITY + XUEBAO_FACE + XUEBAO_SMILE
        + "Medium-full shot, she leans on a metal railing by a calm lake holding an iced drink, "
          "wearing a grey open cardigan over a white square-neck dress that reaches to her ankles, "
          "bright natural daylight, green trees behind. 35mm lens, natural skin texture.",
    },
    "city": {
        "name": "街头 · 驼色风衣",
        "size": "832x1216",
        "prompt": XUEBAO_IDENTITY + XUEBAO_FACE + XUEBAO_NEUTRAL
        + "Full body street style photo, she walks toward the camera wearing a camel "
          "double-breasted long trench coat over dark clothing, a city lawn behind, "
          "warm backlight, 85mm lens at f/2.8, cinematic warm grade.",
    },
    "forest": {
        "name": "林间 · 白纱长裙",
        "size": "832x1216",
        "prompt": XUEBAO_IDENTITY + XUEBAO_FACE + XUEBAO_SMILE
        + "Full body photo, she stands in a sunlit woodland clearing wearing a white sheer "
          "dress that reaches to her ankles, dappled light through the trees, "
          "35mm lens, natural skin texture.",
    },
    "night": {
        "name": "夜街 · 冲锋衣毛线帽",
        "size": "1024x1024",
        "prompt": XUEBAO_IDENTITY + XUEBAO_FACE + XUEBAO_SMILE
        + "Night outdoor photo, she wears a black technical shell jacket and a white fleece-lined "
          "trapper hat with ear flaps, warm streetlight and neon signage blurred behind, "
          "50mm lens at f/1.8, high-ISO grain.",
    },
    "home": {
        "name": "居家 · 灰T恤自拍",
        "size": "1024x1024",
        "prompt": XUEBAO_IDENTITY + XUEBAO_FACE + XUEBAO_NEUTRAL
        + "Casual selfie-style photo, she wears a plain grey t-shirt, hair loosely pulled back, "
          "soft warm indoor lighting, a simple room background slightly blurred, "
          "35mm lens, phone camera look.",
    },
    "full": {
        "name": "全身 · 白T灰裙",
        "size": "832x1216",
        "prompt": XUEBAO_IDENTITY + XUEBAO_FACE + XUEBAO_NEUTRAL
        + "Full body photograph, she stands straight facing the camera, arms relaxed at her sides, "
          "about eight heads tall from the top of her head to the floor, her legs are noticeably long, "
          "her torso is short, narrow shoulders, a slim defined waist, slim even hips, "
          "an elegant symmetrical silhouette, wearing a plain white crew-neck t-shirt tucked into "
          "a light grey pleated midi skirt with simple grey flat shoes, "
          "plain light grey seamless backdrop, soft even lighting, 35mm lens.",
    },
    "window": {
        "name": "窗边 · 炭灰上衣",
        "size": "1024x1024",
        "prompt": XUEBAO_IDENTITY + XUEBAO_FACE + XUEBAO_SMILE
        + "Medium close-up portrait, she wears a dark charcoal grey top with visible buttons, "
          "sitting by a large window with lush green trees and grass outside, "
          "warm natural daylight from the side, long straight black hair falling over her shoulders, "
          "natural skin texture, 50mm lens.",
    },
}

# 母版图（从 成品/ 导入，按用途分）
XUEBAO_MASTER_IMPORT: list[dict[str, str]] = [
    {"name": "雪宝_4K成品_4096x4096", "kind": "master", "note": "4K 母版 · 4096×4096"},
    {"name": "雪宝_4K_双马尾_4096", "kind": "master", "note": "4K 母版 · 双马尾"},
    {"name": "雪宝_4K_宽脸双马尾_4096", "kind": "master", "note": "4K 母版 · 宽脸双马尾"},
    {"name": "雪宝_4K成品_脸部细节", "kind": "face", "note": "脸部细节参考"},
    {"name": "雪宝_4K_双马尾_脸部细节", "kind": "face", "note": "脸部细节 · 双马尾"},
    {"name": "雪宝_4K_宽脸双马尾_脸部细节", "kind": "face", "note": "脸部细节 · 宽脸双马尾"},
    {"name": "雪宝_4K成品_预览", "kind": "scene", "note": "1024 预览"},
    {"name": "最终对比_R20", "kind": "scene", "note": "最终对比版 R20"},
]

# ★ 真 人 母版（ima 形象库-定稿）—— 这才是「形象标准照」
#   原项目 README 明确写：
#   「ima 形象库-定稿 里的 REAL_XUEBAO_* 13 张母版原图（高分辨率、多角度、真实无修图）
#     才是最优素材。之前一直只用了 雪宝形象档案-照片NN 那 21 张，导致训练集角度单一、
#     LoRA 一直在"颧骨凸出/两腮瘦"方向漂移。」
#   所以入库的参考图必须换成这批真人母版，而不是 AI 生成的成品图。
XUEBAO_REAL_MASTERS: list[dict[str, str]] = [
    {"file": "REAL_XUEBAO_19_简约_20261023.jpg", "kind": "master",
     "note": "真人母版 · 室内窗边 · 素颜中性闭口 · 正面清晰（★主参考）"},
    {"file": "REAL_XUEBAO_20_居家_20261023.jpg", "kind": "master",
     "note": "真人母版 · 室内 · 素颜中性闭口 · 正面近脸"},
    {"file": "REAL_XUEBAO_13_日常_20261023.jpg", "kind": "master",
     "note": "真人母版 · 街拍树林 · 微笑闭口 · 三分侧"},
    {"file": "REAL_XUEBAO_18_户外_20261023.jpg", "kind": "master",
     "note": "真人母版 · 户外秋光 · 正面 · 毛绒耳罩帽"},
    {"file": "REAL_XUEBAO_6_优雅_20261023.jpg", "kind": "master",
     "note": "真人母版 · 室内白西装 · 中性闭口"},
    {"file": "REAL_XUEBAO_8_优雅_20261023.jpg", "kind": "master",
     "note": "真人母版 · 户外侧望 · 微笑闭口"},
    {"file": "REAL_XUEBAO_11_学院_20261023.jpg", "kind": "master",
     "note": "真人母版 · 户外学院风 · 微笑闭口"},
    {"file": "REAL_XUEBAO_2_休闲_20261023.jpg", "kind": "master",
     "note": "真人母版 · 户外休闲 · 露齿笑"},
    {"file": "REAL_XUEBAO_3_夏日_20261023.jpg", "kind": "master",
     "note": "真人母版 · 海边 · 露齿笑"},
    {"file": "REAL_XUEBAO_9_通勤_20261023.jpg", "kind": "master",
     "note": "真人母版 · 户外通勤 · 露齿笑"},
    {"file": "REAL_XUEBAO_14_都市_20261023.jpg", "kind": "master",
     "note": "真人母版 · 街头驼色风衣 · 露齿笑"},
    {"file": "REAL_XUEBAO_16_法式_20261023.jpg", "kind": "master",
     "note": "真人母版 · 室内毛绒耳罩帽 · 露齿笑"},
    {"file": "REAL_XUEBAO_21_街头_20261023.jpg", "kind": "master",
     "note": "真人母版 · 街头牛仔 · 露齿笑"},
]

# 主参考选哪张：REAL_XUEBAO_19（正面清晰、光线干净、素颜中性闭口、无遮挡）
XUEBAO_PRIMARY_MASTER = "REAL_XUEBAO_19_简约_20261023.jpg"

# 脸部锁脸图（AI 生成的细节图）—— 保留作 kind=face 辅助，不当主参考
XUEBAO_FACE_HELPERS: list[tuple[str, str, str, str]] = [
    ("output", "C_ref19_face.png", "face", "锁脸参考图（辅助，不作主参考）"),
    ("output", "D_dual_19_10.png", "face", "双参考对比图（辅助）"),
    ("成品", "雪宝_4K_宽脸双马尾_脸部细节", "face", "AI 脸部细节参考（辅助）"),
]


# ---------------------------------------------------------------- 导入

def character_dir(cid: str) -> Path:
    """角色的素材目录（工作台自己管，不写进 ComfyUI 的 output）。"""
    d = paths.OUTPUT_DIR / "characters" / cid
    d.mkdir(parents=True, exist_ok=True)
    return d


def import_xuebao() -> dict[str, Any]:
    """把雪宝角色档案 + **真人母版**导入工作台数据库。

    ★ 参考图换成 ima 形象库-定稿的 13 张 ``REAL_XUEBAO_*`` 真人母版
    （原来入库的是 AI 生成的 4K 成品图，不是「形象标准照」）。
    """
    src = paths.XUEBAO_HOME
    if not src.exists():
        return {"ok": False, "message": f"雪宝原项目目录不存在：{src}"}

    store.save_character({
        "id": "xuebao",
        "name": "雪宝",
        "display_name": "雪宝",
        "description": (
            "真人照片级虚拟人物。25-26 岁东北女性，直发/双马尾，"
            "宽方圆脸、饱满面颊、宽嘴。角色 LoRA 路线，"
            "13 张真人母版（ima 形象库-定稿）。"
        ),
        "prompt_core": XUEBAO_IDENTITY + XUEBAO_FACE,
        "face_features": XUEBAO_FACE,
        "negative": "",
        "lora_file": "xuebao_best.safetensors",
        "lora_strength": 1.0,
        "ref_strategy": "lora",
        # ★★ 2026-12-05 实测标定：ip_scale 0.60~0.70 是最佳窗口
        #   （0.50 / 0.75 / 0.93 都更差）。取中值 0.65。
        #   多 seed 复测：ip0.60 → 感知 0.2229 ± 0.0593（5 seed）
        #                  ip0.75 → 感知 0.1631 ± 0.0939（5 seed）
        "ip_scale": 0.65,
        "source_path": str(src),
        "is_builtin": 1,
        "status": "active",
        "gender": "female",
        "notes": (
            "内置角色。参考图 = ima 形象库-定稿的 13 张 REAL_XUEBAO_* 真人母版原图；"
            "主参考 REAL_XUEBAO_19_简约（正面清晰、素颜中性闭口）。"
        ),
        "outfits": [
            {"id": "casual", "name": "休闲便装",
             "prompt": "wearing a plain white crew-neck t-shirt"},
            {"id": "office", "name": "通勤西装",
             "prompt": "wearing a dark navy blazer over a white shirt"},
            {"id": "elegant", "name": "优雅白西装",
             "prompt": "wearing a crisp white tailored suit"},
            {"id": "trench", "name": "驼色风衣",
             "prompt": "wearing a camel double-breasted long trench coat over dark clothing"},
            {"id": "dress", "name": "白色长裙",
             "prompt": "wearing a white sheer dress that reaches to her ankles"},
            {"id": "street", "name": "街头牛仔",
             "prompt": "wearing a denim jacket over a white t-shirt"},
            {"id": "academy", "name": "学院风",
             "prompt": "wearing a grey open cardigan over a white square-neck dress"},
            {"id": "winter", "name": "冬日冲锋衣",
             "prompt": "wearing a black technical shell jacket and a white fleece-lined trapper hat"},
        ],
        "locks": [
            "宽方圆脸，颧骨不明显，下颌柔和无锐角",
            "饱满面颊，脸颊宽度不小于上半脸宽度",
            "宽鼻、鼻翼宽",
            "下巴偏宽偏圆，不收尖",
            "黑长直发（可换双马尾/丸子头/低马尾，不改发色）",
        ],
        "extra": {
            "scenes": {
                k: {"name": v["name"], "size": v["size"], "prompt": v["prompt"]}
                for k, v in XUEBAO_SCENES.items()
            },
            "hair_variants": {
                "long": XUEBAO_HAIR_LONG,
                "twintails": XUEBAO_HAIR_TWINT,
                "bun": XUEBAO_HAIR_BUN,
                "ponytail": XUEBAO_HAIR_LOW,
            },
            "expression": {
                "neutral": XUEBAO_NEUTRAL,
                "smile": XUEBAO_SMILE,
            },
            # ★★★ 2026-12-05 实测标定（写在**代码**里而不是数据库 ——
            #   import_xuebao() 每次服务启动都会覆盖整个角色档案，
            #   只改数据库的话重启就没了）。
            #   ① trigger_word：LoRA 就是用 `xuebao` 这个词训的
            #      （lora_train/images_r20 的 77 张 caption 全部以它开头），
            #      提示词里不写它 = 不触发触发词地加载角色 LoRA。
            "trigger_word": "xuebao",
            #   ② use_training_template：实测**不要开**
            #      （"a close-up photo of xuebao..." 会让人脸在画面里变大，
            #        反而偏离母版构图；且场景预设是 medium shot，构图冲突）。
            "use_training_template": False,
            #   ③ composition_anchor：实测对 FLUX **无效**
            #      （写「脸占五分之一」生成出来脸占比 0.255 → 0.258，几乎没变；
            #        脸的大小由身份机制决定，不由提示词决定）→ 默认不开。
            "composition_anchor": "",
        },
    })

    # 参考图：先清掉旧的，避免重复导入
    from hub import db
    db.execute("DELETE FROM imagegen_character_refs WHERE character_id=?", ("xuebao",))

    dest_dir = character_dir("xuebao")
    imported: list[str] = []

    # ★ 13 张真人母版（形象标准照）
    real_dir = src / "photos_real"
    for item in XUEBAO_REAL_MASTERS:
        cand = real_dir / item["file"]
        if not cand.exists():
            continue
        dest = dest_dir / cand.name
        if not dest.exists():
            shutil.copy2(cand, dest)
        store.add_character_ref("xuebao", {
            "name": cand.stem,
            "file_path": str(dest),
            "preview_url": f"/media/characters/xuebao/{dest.name}",
            "kind": item["kind"],
            "note": item["note"],
            "is_primary": 1 if item["file"] == XUEBAO_PRIMARY_MASTER else 0,
        })
        imported.append(cand.name)

    # 脸部细节锁脸图（辅助，不作主参考）
    for sub, fname, kind, note in XUEBAO_FACE_HELPERS:
        p = src / sub / (fname if fname.endswith(".png") else f"{fname}.png")
        if not p.exists():
            continue
        dest = dest_dir / p.name
        if not dest.exists():
            shutil.copy2(p, dest)
        store.add_character_ref("xuebao", {
            "name": p.stem,
            "file_path": str(dest),
            "preview_url": f"/media/characters/xuebao/{dest.name}",
            "kind": kind,
            "note": note,
            "is_primary": 0,
        })
        imported.append(p.name)

    return {
        "ok": True,
        "message": (
            f"雪宝档案已导入，参考图 {len(imported)} 张"
            f"（13 张真人母版 + {len(imported) - 13} 张锁脸辅助）"
        ),
        "refs": imported,
        "real_masters": sum(1 for i in imported if i.startswith("REAL_XUEBAO_")),
        "primary": XUEBAO_PRIMARY_MASTER,
        "scenes": len(XUEBAO_SCENES),
    }


# ---------------------------------------------------------------- 通用角色

def slugify(name: str) -> str:
    """角色 id：中文名转拼音不现实，直接用「时间戳+短哈希」保证唯一。"""
    import hashlib
    import re
    base = re.sub(r"[^0-9a-zA-Z_-]+", "", name).lower()[:16]
    h = hashlib.sha1(name.encode("utf-8")).hexdigest()[:6]
    return f"{base}_{h}" if base else f"char_{h}"


# 中文身份描述 → 英文提示词片段（FLUX 只吃英文）
_ZH_IDENTITY: list[tuple[str, str]] = [
    ("东北", "from northeast China"), ("北京", "from Beijing"), ("上海", "from Shanghai"),
    ("广东", "from Guangdong"), ("四川", "from Sichuan"),
    ("IT", "an IT professional"),
    ("工程师", "an engineer"), ("设计师", "a designer"), ("老师", "a teacher"),
    ("医生", "a doctor"), ("学生", "a student"), ("老板", "a business owner"),
    ("户外", "who loves outdoor activities"), ("摄影", "a photography enthusiast"),
    ("健身", "who works out at the gym"), ("创业", "an entrepreneur"),
]
_ZH_AGE = re.compile(r"(\d{2})\s*岁")


def _zh_to_en_identity(description: str, gender: str = "neutral") -> str:
    """把中文身份描述粗译成英文提示词片段。

    只做关键词映射 —— 用户可以直接在「身份核心提示词」里写更准的英文。
    """
    g = GENDER_PRONOUNS.get(gender, GENDER_PRONOUNS["neutral"])
    desc = description.strip()
    if not desc:
        return ""
    # 已经全是英文/数字/标点 → 原样用
    if not re.search(r"[一-鿿]", desc):
        return desc

    parts: list[str] = []
    m = _ZH_AGE.search(desc)
    if m:
        parts.append(f"{m.group(1)} years old")
    if gender == "male":
        parts.append("a Chinese man")
    elif gender == "female":
        parts.append("a Chinese woman")
    else:
        parts.append("a Chinese person")
    for zh, en in _ZH_IDENTITY:
        if zh in desc and en not in parts:
            parts.append(en)
    return ", ".join(parts)


def _apply_gender_to_scenes(scenes: dict[str, Any], gender: str) -> dict[str, Any]:
    """把场景预设里的中性代词换成对应性别。

    ⚠️ 必须按词边界替换，且**主语代词先于宾语/物主代词** ——
    否则 "she stands" 会被宾语规则先命中，变成 "her stands"。
    """
    if gender == "neutral":
        return scenes
    g = GENDER_PRONOUNS.get(gender, GENDER_PRONOUNS["neutral"])
    # 顺序有讲究：主语代词 → 宾语 → 物主
    subs: list[tuple[str, str]] = [
        (r"\bShe\b", g["subj"].capitalize()),
        (r"\bshe\b", g["subj"]),
        (r"\bHers\b", g["poss"].capitalize()),
        (r"\bhers\b", g["poss"]),
        (r"\bHer\b", g["poss"].capitalize()),
        (r"\bher\b", g["poss"]),
        (r"\bHim\b", g["obj"].capitalize()),
        (r"\bhim\b", g["obj"]),
    ]
    out: dict[str, Any] = {}
    for k, v in (scenes or {}).items():
        if not isinstance(v, dict):
            out[k] = v
            continue
        nv = dict(v)
        p = str(nv.get("prompt") or "")
        for pat, rep in subs:
            p = re.sub(pat, rep, p)
        nv["prompt"] = p
        out[k] = nv
    return out


def default_scene(name: str) -> dict[str, Any]:
    """给新角色一个默认场景预设。

    ⚠️ 措辞必须**性别中性**（用 they / their）——
    早先用 "she / her" 写死了女性，FLUX 会把男性参考图直接带成女性脸。
    """
    return {
        "studio": {
            "name": "影棚 · 中性",
            "size": "1024x1024",
            "prompt": (
                f"Studio portrait photograph of the SAME person as in the reference photo. "
                f"Keep the face exactly as in the reference photo. "
                f"The expression is calm and neutral, lips gently closed, no smile. "
                f"A medium shot, the person is centred and their head occupies only a small part "
                f"of the frame, generous empty space above the head and around the shoulders. "
                f"Plain light grey seamless studio background, soft even studio lighting, "
                f"85mm portrait lens, natural skin texture with fine pores, "
                f"sharp focus on the eyes, wearing a plain white crew-neck top."
            ),
        },
        "portrait": {
            "name": "近景 · 特写",
            "size": "1024x1024",
            "prompt": (
                f"Studio portrait photograph of the SAME person as in the reference photo. "
                f"Keep the face exactly as in the reference photo. "
                f"The expression is calm and neutral, lips gently closed. "
                f"Close-up head-and-shoulders portrait, the face fills most of the frame, "
                f"plain light grey seamless background, soft even studio lighting, "
                f"85mm portrait lens, natural skin texture with fine pores, "
                f"sharp focus on the eyes, wearing a plain white crew-neck top."
            ),
        },
        "daily": {
            "name": "日常 · 便装",
            "size": "832x1216",
            "prompt": (
                f"Studio portrait photograph of the SAME person as in the reference photo. "
                f"Keep the face exactly as in the reference photo. "
                f"Casual medium shot, wearing a plain dark grey round-neck t-shirt, "
                f"plain light grey wall behind, soft natural window light from the side, "
                f"35mm lens, natural skin texture with fine pores."
            ),
        },
    }


# 性别 → 提示词里的代词（FLUX 对英文代词很敏感）
GENDER_PRONOUNS: dict[str, dict[str, str]] = {
    "male": {"subj": "he", "obj": "him", "poss": "his", "be": "is"},
    "female": {"subj": "she", "obj": "her", "poss": "her", "be": "is"},
    "neutral": {"subj": "they", "obj": "them", "poss": "their", "be": "are"},
}


def default_prompt_core(name: str, description: str = "", gender: str = "neutral") -> str:
    """给新角色一个能跑的默认身份提示词。

    结构照抄雪宝的写法：身份锚定 + 人物描述。
    ``gender`` 只影响代词，避免写死 she/he 把参考图带偏。
    """
    g = GENDER_PRONOUNS.get(gender, GENDER_PRONOUNS["neutral"])
    who = description.strip() or f"the person named {name}"
    return (
        f"Studio portrait photograph of the SAME person as in the reference photo. "
        f"Keep the face exactly as it appears in the reference photo - same features, "
        f"same nose, same age, same build. Do not change the face. "
        f"This person is {who}. "
        f"Natural skin texture with fine pores, sharp focus on the eyes, "
        f"85mm portrait lens, soft even studio lighting, "
        f"plain light grey seamless studio background."
    )



def create_character(payload: dict[str, Any]) -> dict[str, Any]:
    """录入新角色（用户可以加「我自己」）。

    payload:
        name          角色名（必填）
        display_name  展示名（默认同 name）
        description   身份描述
        prompt_core   身份提示词（默认自动生成）
        face_features 脸部特征描述
        outfits       服装/发型预设 [{id,name,prompt}]
        locks         锁定项 [str]
        notes         备注
        lora_file     角色 LoRA（可空）
        ref_strategy  lora / ipadapter / uso / none
        ip_scale      IP-Adapter 强度
        refs          参考图 [{name, file_path, kind, note, is_primary}]
    """
    name = str(payload.get("name") or "").strip()
    if not name:
        raise ValueError("角色名不能为空")

    cid = str(payload.get("id") or slugify(name))
    existing = store.get_character(cid)
    if existing:
        # 允许「覆盖同名角色」：重名直接保存会变成死路（用户以为保存不了）
        if not payload.get("overwrite"):
            raise ValueError(
                f"已经有同名角色「{existing.get('display_name') or existing.get('name')}」了。"
                f"要覆盖它就传 overwrite=true，或者换一个角色名。"
            )
        if int(existing.get("is_builtin") or 0) and not payload.get("allow_builtin"):
            raise ValueError("这是内置角色，不能覆盖。换一个角色名，或者先删掉它。")

    description = str(payload.get("description") or "")
    gender = str(payload.get("gender") or "neutral").lower()
    if gender not in GENDER_PRONOUNS:
        gender = "neutral"

    # 描述是中文时，FLUX 读不懂 —— 转成英文身份句 + 代词
    en_desc = str(payload.get("description_en") or "").strip()
    if not en_desc:
        en_desc = _zh_to_en_identity(description, gender)

    prompt_core = str(payload.get("prompt_core") or "").strip() or \
        default_prompt_core(name, en_desc, gender)
    face_features = str(payload.get("face_features") or "")

    # 脸部特征拼进核心提示词（出图时真正生效）
    if face_features:
        prompt_core = prompt_core + " " + face_features

    outfits = payload.get("outfits") or []
    if not isinstance(outfits, list):
        outfits = []

    scenes = payload.get("scenes")
    if not isinstance(scenes, dict) or not scenes:
        scenes = default_scene(name)
    # 场景预设里的代词按性别改写（默认场景是中性代词，改性别时一并改）
    if gender != "neutral":
        scenes = _apply_gender_to_scenes(scenes, gender)


    store.save_character({
        "id": cid,
        "name": name,
        "display_name": str(payload.get("display_name") or name),
        "description": description,
        "prompt_core": prompt_core,
        "face_features": face_features,
        "negative": str(payload.get("negative") or ""),
        "lora_file": str(payload.get("lora_file") or ""),
        "lora_strength": float(payload.get("lora_strength") or 1.0),
        "ref_strategy": str(payload.get("ref_strategy") or "ipadapter"),
        "ip_scale": float(payload.get("ip_scale") or 0.8),
        "source_path": str(payload.get("source_path") or ""),
        "notes": str(payload.get("notes") or ""),
        "outfits": outfits,
        "locks": payload.get("locks") or [],
        "gender": gender,
        "is_builtin": 0,
        "status": "active",
        "extra": {
            "scenes": scenes,
            "expression": {},
        },
    })

    # 参考图入库（文件已经上传到角色目录）
    dest_dir = character_dir(cid)
    added = 0
    for ref in payload.get("refs") or []:
        src_path = Path(str(ref.get("file_path") or ""))
        if not src_path.exists():
            continue
        dest = dest_dir / src_path.name
        if src_path.resolve() != dest.resolve() and not dest.exists():
            shutil.copy2(src_path, dest)
        store.add_character_ref(cid, {
            "name": str(ref.get("name") or src_path.stem),
            "file_path": str(dest),
            "preview_url": f"/media/characters/{cid}/{dest.name}",
            "kind": str(ref.get("kind") or "master"),
            "note": str(ref.get("note") or ""),
            "is_primary": int(ref.get("is_primary", 0)),
        })
        added += 1

    # 没有主参考就把第一张提上来
    refs = store.list_character_refs(cid)
    if refs and not any(r["is_primary"] for r in refs):
        store.set_primary_ref(cid, refs[0]["id"])

    return {
        "ok": True,
        "id": cid,
        "name": name,
        "refs": added,
        "character": store.get_character(cid),
    }


def update_character(cid: str, patch: dict[str, Any]) -> dict[str, Any]:
    """编辑角色档案（部分更新）。"""
    ch = store.get_character(cid)
    if not ch:
        raise ValueError(f"找不到角色：{cid}")

    fields = {
        "name": "name", "display_name": "display_name", "description": "description",
        "prompt_core": "prompt_core", "face_features": "face_features",
        "negative": "negative", "lora_file": "lora_file", "notes": "notes",
        "status": "status",
    }
    for key, col in fields.items():
        if key in patch and patch[key] is not None:
            ch[col] = str(patch[key])

    for key in ("lora_strength", "ip_scale"):
        if key in patch and patch[key] is not None:
            ch[key] = float(patch[key])
    for key in ("outfits", "locks"):
        if key in patch and isinstance(patch[key], list):
            ch[key] = patch[key]
    if "ref_strategy" in patch and patch["ref_strategy"]:
        ch["ref_strategy"] = str(patch["ref_strategy"])
    if "gender" in patch and patch["gender"]:
        gender = str(patch["gender"]).lower()
        if gender in GENDER_PRONOUNS:
            old_gender = ch.get("gender", "neutral")
            ch["gender"] = gender
            # 只改「默认那套中性代词」的预设 —— 用户手写的场景不动
            # （手写场景可能自带 she/her，乱改会把 "she stands" 变成 "her stands"）
            if old_gender == "neutral" and gender != "neutral":
                ch["extra"] = dict(ch.get("extra") or {})
                scenes = ch["extra"].get("scenes") or {}
                if scenes and all(
                    "the same person as in the reference photo" in
                    str(v.get("prompt", "")).lower()
                    and " she " not in str(v.get("prompt", "")).lower()
                    and " her " not in str(v.get("prompt", "")).lower()
                    for v in scenes.values() if isinstance(v, dict)
                ):
                    ch["extra"]["scenes"] = _apply_gender_to_scenes(scenes, gender)
    # 描述改了 → 重建核心提示词（把中文描述换成英文）
    if patch.get("rebuild_prompt"):
        en_desc = str(patch.get("description_en") or "").strip() or _zh_to_en_identity(
            str(patch.get("description") or ch.get("description") or ""),
            ch.get("gender", "neutral"),
        )
        core = default_prompt_core(ch["name"], en_desc, ch.get("gender", "neutral"))
        if ch.get("face_features"):
            core = core + " " + ch["face_features"]
        ch["prompt_core"] = core
    if "extra" in patch and isinstance(patch["extra"], dict):
        ch["extra"].update(patch["extra"])

    store.save_character(ch)
    return {"ok": True, "character": store.get_character(cid)}



def build_character_prompt(
    character: dict[str, Any],
    *,
    scene: str | None = None,
    extra: str = "",
    expression: str | None = None,
    outfit: str | None = None,
) -> tuple[str, int, int]:
    """拼「专人专图」的最终提示词。

    返回 (prompt, width, height)
    """
    extra_cfg = character.get("extra") or {}
    scenes = extra_cfg.get("scenes") or {}
    core = character.get("prompt_core") or ""

    if scene and scene in scenes:
        sc = scenes[scene]
        prompt = sc.get("prompt") or core
        size = sc.get("size", "1024x1024")
    else:
        prompt = core
        size = "1024x1024"

    if expression:
        exprs = extra_cfg.get("expression") or {}
        # 场景自带表情时，替换掉（粗略：去掉原表情句，附加新表情）
        prompt = prompt
        if exprs.get(expression):
            prompt = prompt + " " + exprs[expression]

    # 服装/发型预设
    if outfit:
        for o in character.get("outfits") or []:
            if str(o.get("id")) == str(outfit) and o.get("prompt"):
                prompt = prompt + " " + str(o["prompt"])
                break

    if extra:
        prompt = prompt + " " + extra

    try:
        w, h = (int(x) for x in size.lower().split("x"))
    except ValueError:
        w, h = 1024, 1024
    return prompt, w, h


# ---------------------------------------------------------------- ★ 身份锁提示词 v2
#
# ★★ 为什么要有这一层（2026-12-05 实测）：
#   FLUX **看不到参考图** —— 只有 IP-Adapter 弱地注入了一点身份信息。
#   原来的提示词第一句是 "Studio portrait photograph of the SAME woman as in
#   the reference photo"，对 FLUX 来说 "the reference photo" 是**空指代**，
#   模型只能把它当普通英文短语处理 → 身份锚定形同虚设。
#   实测（SFace 感知相似度）：母版 vs 基线生成图 = 0.14，
#   而「同一个真人不同照片」= 0.41~0.57 → 生成的根本不是同一个人。
#
# ★ 所以身份必须**用文字本身写死**，而不是靠「参照某张图」：
#   ① 身份锚独立成段，放在最前面（FLUX/T5 对开头更敏感）
#   ② 用**可判定的具体特征**代替「和参考图一样」
#   ③ 场景/服装描述与身份描述**分层**，场景不污染身份
#   ④ 负面词加 anti-drift（防止「漂成另一个人」）

# ★ 身份锚：措辞刻意加重（exactly / identical / not a different person）
IDENTITY_ANCHOR = (
    "A photographic portrait of one specific real person, "
    "and it is exactly the same person in every detail. "
    "This is the identical person, not a lookalike, not a similar-looking person, "
    "not an actress, not a model, not a different individual. "
)

# ★ 五官硬特征（把「宽方圆脸/宽嘴/宽鼻」写成可判定的形状描述）
IDENTITY_FEATURES = (
    "Her face is broad and square rather than long, wide at the cheekbones "
    "and wide at the jaw, with a soft jawline that has no sharp corner. "
    "Her chin is broad and rounded, never pointed or narrow. "
    "Her cheeks are full and round, so the lower half of her face is as wide "
    "as the upper half, with no hollow cheekbones. "
    "Her eyes are small and narrow with low upper eyelids, "
    "set fairly close together, spaced about one eye-width apart. "
    "Her nose is broad and flat with wide visible nostrils. "
    "Her mouth is noticeably wide, wider than the width of her nose, "
    "with a full lower lip. "
    "The distance from her eyes to her nose is short, "
    "and the distance from her nose to her chin is long. "
)

# ★ 身份段里的年龄/性别锚（FLUX 很容易把年龄画老）
IDENTITY_DEMOGRAPHIC = (
    "She is a 25 year old young Chinese woman with a slim youthful build, "
    "youthful soft skin, no wrinkles, no makeup, no beauty filter. "
)

# ★★ anti-drift 负面词：专门防「漂成另一个人」
ANTI_DRIFT_NEGATIVE = (
    "different person, another person, a different woman, not the same person, "
    "changed face, altered face, different face, generic face, "
    "different ethnicity, different nationality, different age, older woman, "
    "young child, mature woman, face swap, different identity, "
    "lookalike, doppelganger, twin sister, celebrity face, "
    "sharp chin, pointed chin, narrow face, hollow cheeks, high cheekbones, "
    "thin nose, small mouth, narrow lips, double eyelid surgery, "
    "heavy makeup, glamour retouch, plastic surgery look, "
    "different hairstyle color, blonde hair, brown hair, short hair, curly hair"
)


# ★★★ 构图锚（2026-12-05 实测加的）
#   ★ 母版是 900x1200 竖版，人脸占**图宽 19.7%**；
#     训练集 77 张图的人脸占图宽中位数 **19.3%**（范围 13.8%~39.9%）。
#   ★ 但生成出来的人脸一直占 **25.5%** —— 落在训练分布的偏边缘。
#     训练文档写得很清楚：「用大头贴脸（0.16）会生成"怼脸大脸"」——
#     构图比例必须跟真人一致，LoRA 才对得上。
#   ★ 「her head occupies only a small part of the frame」这种软描述 FLUX 不听，
#     必须给**可量化的构图词**（full body / knees up / wide shot / 全身）。
COMPOSITION_ANCHOR = (
    "Full body photograph, she is standing and her entire body from head to toe is "
    "fully inside the frame, her head is small in the frame, the face occupies only "
    "about one fifth of the width of the image, wide shot, "
    "generous empty space above her head and on both sides, "
    "the camera is far away at a normal distance. "
)

# ★★★ 训练 caption 模板（2026-12-05 从 lora_train/images_r20 实测统计）
#   ★ 77 张训练图的 caption 是一套**高度固定的模板**：
#       77/77  "a photo of xuebao, a 26 year old chinese woman, with a broad square face"
#       75/77  "a close-up photo of xuebao"      ← 开头
#       77/77  "lips gently closed"
#       67/77  "with full round cheeks and a broad soft jaw so that her lower face
#                is as wide as her upper face"
#       47/77  "a short middle third between her eyes and her nose and a long lower
#                third from her nose to her chin"
#       39/77  "a visible double eyelid crease and a broad nose with wide nostrils"
#       35/77  "natural skin texture with fine pores"
#   ★ LoRA 学的是这套**固定措辞**，提示词越贴近这套模板，越落进它见过的分布。
#     → 这比「换个说法描述同一张脸」有效得多。
TRAINING_TEMPLATE_IDENTITY = (
    "a close-up photo of xuebao, a 26 year old chinese woman, "
    "with a broad square face, a short middle third between her eyes and her nose "
    "and a long lower third from her nose to her chin, "
    "with full round cheeks and a broad soft jaw so that her lower face is as wide "
    "as her upper face, with a visible double eyelid crease and a broad nose with "
    "wide nostrils, lips gently closed, natural skin texture with fine pores, "
)


def build_layered_character_prompt(
    character: dict[str, Any],
    *,
    scene: str | None = None,
    extra: str = "",
    expression: str | None = None,
    outfit: str | None = None,
) -> tuple[str, str, int, int]:
    """★ 分层提示词构造：身份段 / 表情段 / 服装段 / 场景段 各自独立。

    返回 (prompt, negative, width, height)

    ★ 与 :func:`build_character_prompt` 的区别：
      - 旧的：直接拼场景预设的整条 prompt（身份和场景混在一起）
      - 新的：**身份段独立且前置**，场景描述放最后（FLUX 对后面的词权重更低
        → 场景不会把身份冲掉）
    """
    extra_cfg = character.get("extra") or {}
    scenes = extra_cfg.get("scenes") or {}
    core = character.get("prompt_core") or ""
    face_features = character.get("face_features") or ""

    # ★★★ 角色 LoRA 的**触发词**（2026-12-05 实测发现的关键点）
    #   雪宝的 LoRA（xuebao_best = output_r20 的 50 步 checkpoint）是用
    #   **77 张图、每张 caption 都以 `xuebao` 开头**训练出来的：
    #     "a photo of xuebao, a 26 year old chinese woman, with a broad square face..."
    #   → LoRA 的身份信息**绑定在这个 token 上**。
    #   ★ 原来的提示词从头到尾没出现过 `xuebao`
    #     → 等于**不触发触发词**地加载角色 LoRA，身份强度大打折扣。
    #   ★ 触发词放在提示词**最前面**（训练时它就在 caption 开头）。
    trigger = str(extra_cfg.get("trigger_word") or "").strip()

    if scene and scene in scenes:
        sc = scenes[scene]
        scene_prompt = sc.get("prompt") or ""
        size = sc.get("size", "1024x1024")
    else:
        scene_prompt = core
        size = "1024x1024"

    # ---- 把场景预设里的身份句**剥掉**（避免和身份段重复、互相稀释）----
    identity_phrases = [
        "Studio portrait photograph of the SAME woman as in the reference photo. ",
        "Studio portrait photograph of the SAME person as in the reference photo. ",
        "Keep her face exactly as it appears in the reference photo - same features, "
        "same nose, same age, same slim youthful build. ",
        "Do not change her face, do not make her older, do not make her fuller. ",
        "Keep the face exactly as in the reference photo. ",
        "Keep the face exactly as it appears in the reference photo - same features, "
        "same nose, same age, same build. Do not change the face. ",
    ]
    body = scene_prompt
    for ph in identity_phrases:
        body = body.replace(ph, "")
    # 剥完通常还剩一段角色专属的发型描述（那是**身份的一部分**，要留下）

    # ---- 剥掉场景里重复的脸部特征句（避免同一段描述出现 3 遍）----
    #   ★ 场景预设的 prompt 里已经含一遍 XUEBAO_FACE，角色档案的 face_features
    #     又是一遍，如果身份段再写一遍 → 同一句出现三遍，
    #     既浪费 token 又会**过度加权**（把脸推成「特征堆积」的怪脸）。
    dup_phrases = [
        "Her jaw is soft with no sharp angle, her chin broad and rounded rather than "
        "pointed, her cheeks full so that the lower part of her face is as wide as the "
        "upper part, her mouth notably wide, wider than her nose, her lips relaxed and "
        "gently closed, her nose broad with wide nostrils, her upper lip thin and her "
        "lower lip full, the features of her face generous rather than small. ",
        "Her face is broad and square rather than long, the space between her eyes and "
        "her nose short, and the distance from her nose to her chin long. ",
    ]
    for ph in dup_phrases:
        body = body.replace(ph, "")
    # ★ 2026-12-05：场景 preset 里若含整段 FACE（老场景仍有），也剥掉
    #   → ★ 避免身份特征出现两遍（既超长又「过度加权」把脸推成怪脸）
    body = body.replace(XUEBAO_FACE, " ")
    body = " ".join(body.split())

    # ---- ① 身份段（前置，独立）----
    #   ★ 结构**对齐训练 caption**：训练时是
    #     "a photo of xuebao, a 26 year old chinese woman, with a broad square face, ..."
    #   → 这里用同样的句式和同样的用词顺序，LoRA 才认得出这是它训练过的分布。
    if trigger:
        # ★ 用训练 caption 的**原句**（LoRA 学的是这套措辞）
        if extra_cfg.get("use_training_template"):
            identity = TRAINING_TEMPLATE_IDENTITY
        else:
            identity = (
                f"A photo of {trigger}. "
                f"A 26 year old Chinese woman with a broad square face, "
                f"a short middle third between her eyes and her nose and a long lower third "
                f"from her nose to her chin, with full round cheeks and a broad soft jaw "
                f"so that her lower face is as wide as her upper face, "
                f"with a visible double eyelid crease and a broad nose with wide nostrils. "
            )
    else:
        identity = IDENTITY_ANCHOR + IDENTITY_DEMOGRAPHIC + IDENTITY_FEATURES
    # ★★★ 2026-12-05：档案里的 `face_features`（100 词）与上面的身份段（70 词）
    #   **内容高度重复**（都在写宽方圆脸 / 饱满面颊 / 宽鼻 / 下巴不收尖）
    #   → 两者同时出现 = 多 100 词（≈140 token）→ ★ 顶破 T5 的 512 截断
    #   → ★ 而且同一段脸特征写两遍会**过度加权**，把脸推成「特征堆积」的怪脸
    #   ✓ 修法：默认**不追加** face_features（身份段已覆盖），
    #     需要时用 extra.append_face_features = True 打开。
    #   ★（FACE 常量本身保留，供「只要脸特征、不要完整身份段」的场合。）
    ff = ""
    if extra_cfg.get("append_face_features"):
        ff = face_features.strip()
        if ff and ff not in identity:
            identity = identity + " " + ff

    # ---- ①b 发型段（★ 2026-12-05 新增）
    #   ★ 场景 preset 现在**只存场景**（不含身份/脸/发型），
    #     发型由场景的 `hair` 字段指定（如 library → "bun"）。
    #   ★ 必须在身份段之后、表情段之前 —— 发型属于「她是谁」的一部分，
    #     放太后面会被 T5 截断掉。
    HAIR_SEGMENTS = {
        "long": XUEBAO_HAIR_LONG,
        "twintails": XUEBAO_HAIR_TWINT,
        "bun": XUEBAO_HAIR_BUN,
        "ponytail": XUEBAO_HAIR_LOW,
    }
    hair_text = ""
    _sc = scenes.get(scene) or {}
    _hair_key = str(_sc.get("hair") or "").strip()
    if _hair_key in HAIR_SEGMENTS:
        hair_text = HAIR_SEGMENTS[_hair_key].strip()
    elif _hair_key and _hair_key not in HAIR_SEGMENTS:
        # 自定义发型（直接写英文描述）
        hair_text = _hair_key

    # ---- ② 表情段 ----
    exprs = extra_cfg.get("expression") or {}
    expr_text = ""
    if expression and exprs.get(expression):
        expr_text = str(exprs[expression]).strip()

    # ---- ③ 服装段 ----
    outfit_text = ""
    if outfit:
        for o in character.get("outfits") or []:
            if str(o.get("id")) == str(outfit) and o.get("prompt"):
                outfit_text = str(o["prompt"]).strip()
                break

    # ---- ④ 场景段（最后，权重最低）----
    parts = [identity]
    if hair_text:
        parts.append(hair_text)
    if expr_text:
        parts.append(expr_text)
    if outfit_text:
        parts.append(outfit_text)
    # ★ 构图锚（可选，用角色档案 extra.composition_anchor 开关）
    comp = extra_cfg.get("composition_anchor")
    if comp:
        parts.append(str(comp).strip())
    scene_tail = " ".join(body.split())
    # ★ 构图锚启用时，**去掉场景里冲突的景别措辞**
    #   （"A medium shot, she is centred and her head occupies only a small part
    #     of the frame" 会和 "Full body photograph" 直接矛盾 → FLUX 取中间的
    #     折中值 = 现在的 25.5%，正是我们要修的）
    if comp:
        for frag in (
            "A medium shot, she is centred and her head occupies only a small part "
            "of the frame, generous empty space above her head and around her shoulders, "
            "the camera at a normal distance. ",
            "A medium shot, she is centred and her head occupies only a small part "
            "of the frame, ",
        ):
            scene_tail = scene_tail.replace(frag, "")
    if scene_tail:
        parts.append(scene_tail)
    if extra:
        parts.append(str(extra).strip())

    prompt = " ".join(p for p in parts if p).strip()

    # ---- 负向：档案里的 + anti-drift ----
    neg_bits = [str(character.get("negative") or "").strip(), ANTI_DRIFT_NEGATIVE]
    negative = ", ".join(b for b in neg_bits if b)

    try:
        w, h = (int(x) for x in size.lower().split("x"))
    except ValueError:
        w, h = 1024, 1024
    return prompt, negative, w, h


