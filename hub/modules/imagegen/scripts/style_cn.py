#!/usr/bin/env python3
"""本机出图引擎 51 个风格 LoRA 的中文名对照表。

用途：
  · 控制台页面在风格名旁边显示中文（原始文件名仍保留，便于查找与排错）
  · 主人用中文说「水墨」「浮世绘」也能对上对应风格

口径：
  · 中文名按 LoRA 文件名的实际含义翻译，不臆造
  · 拿不准的一律用直译或保留英文原名，不硬编
  · 键是文件名（不含 .safetensors），值是 (中文名, 一句话说明)

落盘位置：控制台交付 server.py 里的 STYLE_CN，页面渲染时按文件名查表。
"""

STYLE_CN = {
    "action_figure_80s":      ("80年代可动人偶", "复古塑料人偶质感的角色造型"),
    "add_details":           ("细节增强", "提升画面纹理与细节密度"),
    "anime_cyberpunk":       ("赛博朋克动画", "霓虹、机械感的高对比动画风"),
    "anime_mecha":           ("机甲动画", "动画风格的机甲与机器人"),
    "anime_retro_flat":      ("复古扁平动画", "平涂色块的老派动画风"),
    "anime_vibrant_backgrounds": ("高饱和动画背景", "背景浓烈鲜艳的动画画风"),
    "art_deco":              ("装饰艺术", "1920-30 年代几何与金属质感的装饰风"),
    "art_fantasy_digital":   ("数字幻想插画", "数字绘制的奇幻场景"),
    "chinese_gardens":       ("中式园林", "中国古典园林的景致与意境"),
    "cinematic_anthropomorphic": ("拟人电影感", "带电影质感的拟人角色"),
    "comic_frank_miller":    ("弗兰克·米勒漫画", "粗犷硬朗的美式英雄漫画风"),
    "comic_george_perez":    ("乔治·佩雷斯漫画", "写实细腻的超级英雄漫画风"),
    "comic_kirby":           ("卡通圆润漫画", "圆润可爱的卡通漫画风"),
    "comic_lichtenstein":    ("李希滕斯坦漫画", "高对比粗线条的波普漫画风"),
    "craft_action_figure":   ("手工玩偶", "黏土与手工材质的人偶"),
    "craft_origami":         ("折纸工艺", "折叠纸张构成的造型"),
    "craft_paper_animals":   ("纸艺动物", "纸折出来的动物造型"),
    "cubist_geometric":      ("立体派几何", "立体派式的几何切分"),
    "cubist_pop_art":        ("立体派波普", "高饱和的立体派波普风"),
    "cyberpunk_hazy_fog":    ("雾霭赛博朋克", "雾气弥漫的赛博朋克都市"),
    "electric_landscapes":   ("电光风景", "带电光与霓虹的风景画"),
    "ethereal_fantasy_glow": ("空灵幻境", "柔和发光、缥缈的幻想氛围"),
    "fantasy_digital_illustration": ("幻想数字插画", "数字笔触的奇幻插画"),
    "futuristic_headgear":   ("未来头饰", "科幻感的头盔与头饰设计"),
    "ink_wash_ce":           ("水墨（留白）", "中国水墨风格，重留白"),
    "isometric_cityscapes":  ("等距城市", "等轴测视角的城市景观"),
    "landscape_chinese_ink": ("中国水墨山水", "传统水墨山水画意境"),
    "landscape_illustration": ("风景插画", "装饰性的风景插画"),
    "landscape_ink_wash":    ("水墨风景", "水墨笔触的风景画"),
    "landscape_stalenhag":   ("魔幻秘境", "幽暗魔幻的幻想风景"),
    "low_poly_portrait":     ("低多边形肖像", "低多边形几何切面的头像"),
    "mech_blueprint":        ("机甲蓝图", "工程图纸风格的机甲设计"),
    "mecha_details_enhancer": ("机甲细节增强", "强化机甲机械结构细节"),
    "mecha_realistic_designs": ("写实机甲设计", "写实质感的机甲与机械"),
    "midjourney_mix_v6":     ("Midjourney 混合", "通用出片风格，辨识度高"),
    "neon_sci_fi_glow":      ("霓虹科幻光", "霓虹辉光的科幻氛围"),
    "origami_sculpture":     ("折纸雕塑", "折纸形态的立体雕塑"),
    "paper_animal_craft":    ("纸艺动物", "纸艺质感的动物"),
    "papercut_portrait":     ("剪纸肖像", "剪纸拼贴风格的人物肖像"),
    "photo_animal_portrait": ("动物写真", "写实摄影风格的动物肖像"),
    "photo_polaroid":        ("拍立得照片", "宝丽来照片的颗粒与白边"),
    "portrait_renoir":       ("雷诺阿肖像", "印象派油画质感的肖像"),
    "rainbow_paper":         ("彩虹纸艺", "彩虹色纸艺拼贴"),
    "retro_pulp_scifi":      ("复古 pulp 科幻", "老 pulp 杂志封面的科幻感"),
    "retro_whimsy":          ("复古童话", "怀旧 whimsical 的童话氛围"),
    "sci_fi_scenery":        ("科幻场景", "大片感的科幻环境"),
    "space_marine_armor":    ("星际战士装甲", "太空歌剧风格的动力装甲"),
    "street_art_graffiti":   ("街头涂鸦", "城市街头的喷绘涂鸦风"),
    "super_realism":         ("超级写实", "照片级真实感，细节扎实"),
    "toy_figure_starter":    ("玩具手办", "潮流手办玩偶的质感"),
    "vintage_sketch":        ("复古素描", "老照片般的手绘铅笔稿"),
}


def style_label(filename: str) -> str:
    """给一个 LoRA 文件名，返回页面上显示的标签。

    有中文名 → 「中文名 · 原名」
    没有中文名 → 「原名」（不编造）
    """
    key = filename
    if key.endswith(".safetensors"):
        key = key[:-len(".safetensors")]
    cn = STYLE_CN.get(key)
    if cn:
        return f"{cn[0]} · {key}"
    return key


def style_note(filename: str) -> str:
    """一句话说明；没有就返回空串。"""
    key = filename
    if key.endswith(".safetensors"):
        key = key[:-len(".safetensors")]
    cn = STYLE_CN.get(key)
    return cn[1] if cn else ""


if __name__ == "__main__":
    import os, sys
    d = "/Users/jiahu/Documents/AI use/Mod/comfyui/loras/flux-styles"
    files = sorted(f[:-len(".safetensors")] for f in os.listdir(d) if f.endswith(".safetensors"))
    missing = [f for f in files if f not in STYLE_CN]
    print(f"磁盘上 {len(files)} 个风格；表里 {len(STYLE_CN)} 条")
    if missing:
        print(f"⚠️ 缺中文名 {len(missing)} 个: {missing}")
    else:
        print("✅ 全部有中文名")
    for f in files:
        print(f"  {style_label(f):<44} {style_note(f)}")
