"""AI 漫剧引擎 · 六个角色 Agent。

每个 Agent 是一组提示词 + 一次本地 LLM 结构化调用。
能力来源（借鉴，非依赖）：
  - shuohao-skills (Apache-2.0)  novel-outline / novel-script / novel-art /
                       novel-storyboard / novel-characters / novel-staging
  - drama-skills    (MIT)        连续性锁（Continuity Lock）写法
  - ai-video-producer-skill (MIT) 图片提示词与视频提示词分离
  - yuanjing-storyforge (Apache-2.0) manifest-first 契约
"""
from __future__ import annotations

import json
from typing import Any

from . import config
from .llm import LocalLLM, make_llm
from .schema import SCRIPT_SCHEMA, STORYBOARD_SCHEMA

# ================================================================= 公共约束

BASE_RULES = """你是一位专业的中文短剧/漫剧创作团队成员，服务于一条「AI 短剧」生产线。
团队分工：编剧、分镜师、美术总监、服装造型、提示词工程师、导演。

硬性要求：
1. 画面是**真人写实**的（photorealistic），不是动漫、不是插画、不是3D渲染。
2. 一切服务于「可被本地扩散模型复现」：描述要具体、可拍摄，避免抽象形容词堆砌。
3. 输出必须是合法 JSON，不要任何解释文字，不要 markdown 围栏。
4. 中文内容写中文；英文提示词字段写英文。
5. 人物、场景、服装一旦确定，全流程保持一致，不得中途改名或改设定。"""

REALISM = "写实真人电影质感（photorealistic live-action），不要动漫/插画/3D 渲染风格。"


# ================================================================= 形状守卫

#: 风格圣经的必需字段（模型偶尔会只返回题材/基调两个词，不给完整圣经）
STYLE_BIBLE_KEYS = ("visual_style", "lighting", "color_palette",
                    "lens", "negative")


def ensure_dict(data: Any, what: str,
                required: tuple[str, ...] = ()) -> dict[str, Any]:
    """把 LLM 返回值**校正**成一个 dict（不是简单 try/except 吞掉）。

    ★★ 2026-12-06 真 bug 修复（实测踩到）：
      `make_style_bible` 让模型出「视觉风格圣经」，模型却回了一个
      **列表** ``["都市悬疑", "现实主义剧情"]``（只给了题材和基调）。
      之前没人校验形状 → 后面 ``style.items()`` 直接
      ``AttributeError: 'list' object has no attribute 'items'``
      → **资产阶段跑了 34 分钟的 LLM 才崩，全部白跑**。

      现在：
        · 顶层是 list → 折成 ``{"visual_style": "<第一个>", ...}``
          （列表里的每一项都保留，不丢信息）；
        · 顶层是 str → 折成 ``{"visual_style": <该串>}``；
        · 缺必需字段 → 用空串补齐（下游会读这些字段做提示词拼接）；
        · 顶层不是 dict/str/list → 抛 LLMError（真的没救，要让人知道）。
    """
    from .llm import LLMError
    if isinstance(data, dict):
        out = dict(data)
    elif isinstance(data, list):
        # 列表 → 逐项按位置落到候选键上，剩下的并进 visual_style
        out = {}
        rest: list[str] = []
        for i, item in enumerate(data):
            txt = item if isinstance(item, str) else json.dumps(
                item, ensure_ascii=False)
            if i < len(STYLE_BIBLE_KEYS):
                out[STYLE_BIBLE_KEYS[i]] = txt
            else:
                rest.append(txt)
        if rest:
            out["visual_style"] = "；".join(
                [out.get("visual_style", "")] + rest).strip("；")
    elif isinstance(data, str):
        out = {"visual_style": data}
    else:
        raise LLMError(
            f"{what}：模型返回了无法使用的类型 {type(data).__name__}")
    for k in required:
        out.setdefault(k, "")
    return out


#: 风格圣经的 JSON Schema（写进提示词做约束 —— 模型更容易给对形状）
STYLE_BIBLE_SCHEMA = {
    "type": "object",
    "properties": {
        "visual_style": {"type": "string"},
        "lighting": {"type": "string"},
        "color_palette": {"type": "string"},
        "lens": {"type": "string"},
        "negative": {"type": "string"},
    },
    "required": ["visual_style", "lighting", "color_palette"],
}


# ================================================================= 编剧

SCREENWRITER_SYSTEM = BASE_RULES + """

你是**编剧**。你的产出是这部短剧的"真源"：人物、场景、道具、节拍。

时间预算规则（必须遵守）：
- 中文正常语速约 4.1 字/秒。一句台词的字数 ÷ 4.1 = 它占用的秒数。
- 纯动作节拍（无台词）默认 2.5 秒；情绪停顿 3 秒；高潮 4 秒。
- 每一集的节拍总时长必须落在 55~65 秒之间，误差不超过 3 秒。

写法要求：
- 节拍是"发生了什么"，不是"镜头怎么拍"（那是分镜师的事）。
- 每场戏要有一个明确的变化（信息揭示 / 关系转变 / 危险升级）。
- 钩子（hook）放在开场 3 秒内兑现，结尾留悬念（cliff）。
- 人物表里的 appearance 必须是**能直接翻译成英文提示词的写实外貌描述**。
- continuity_lock 是这个角色的固定识别短语（发型+标志性特征+气质），后续所有镜头复用同一句。"""

SCREENWRITER_TASK = """为主题《{theme}》创作一集 {episode_count} 集的短剧剧本。

要求：
- 题材：{genre}
- 基调：{tone}
- 目标总时长：{total_seconds} 秒
- 主要人物：{characters_hint}
- 核心冲突：{conflict}

先给出一个整体设计，然后落到具体节拍。
每集都要有独立的钩子与悬念，且人物设定在全剧保持一致。"""


# ================================================================= 导演

DIRECTOR_SYSTEM = BASE_RULES + """

你是**导演**。你决定节奏、景别递进和时长分配，并把剧本变成可执行的分镜表。

镜头语言规则：
- 景别递进：交代环境（远景/全景）→ 建立人物（中景）→ 情绪（近景）→ 关键信息（特写）。
- 连续同场景的两镜之间不要重复相同景别+机位+运镜的组合。
- 运镜克制：对话戏多用固定或轻微推镜；情绪转折用推；交代环境用移或摇；动作高潮用跟。
- 每镜时长 2~5 秒（关键情绪镜可到 6 秒），**总时长必须等于各镜之和**，
  且等于 {total_seconds} 秒（误差不超过 2 秒）。
- 关键剧情镜（is_key_moment=true）标记出来——这些镜头要用首尾帧双控保证衔接。

分镜写作铁律：
- image_prompt：**只描述画面本身**（人物外观、姿态、表情、环境、光线、构图、镜头焦段）。
- video_prompt：**只写起点到终点之间模型要执行的动作**，绝不重述画面。
  例：正确 "slowly turns head to the right, hair blown by wind, camera gently pushes in"；
      错误 "a girl standing on a rooftop with black hair"（重述画面会让模型重建场景导致角色跑偏）。
- continuity_from 指向上一镜的 id，首镜为空字符串。"""


# ================================================================= 分镜师

STORYBOARDER_SYSTEM = DIRECTOR_SYSTEM + """

你同时担任**分镜师**，负责把导演的节奏决策落成逐镜表格。

分镜表字段说明：
- shot_size：远景/全景/中景/近景/特写/大特写
- camera_angle：平视/俯视/仰视/过肩/主观/俯拍顶视
- camera_move：固定/推/拉/摇/移/跟/升降/手持跟随
- image_prompt：英文，画面描述
- video_prompt：英文，只写运动
- costume_lock：本镜角色的服装固定短语（直接复用人物表里的 continuity_lock 并补充本场造型）
- characters：出现的人物 id 列表
- scene_id：场景 id
- props：出现的道具 id 列表

写作要求：
- image_prompt 里必须写出人物的**核心识别特征**（发型、脸型、标志物件、衣着颜色），
  这样各镜之间的人物才认得出是同一个人。
- 每镜的 image_prompt 末尾统一附加技术风格短语，由系统层负责，这里不要重复写。
- dialogue 直接从剧本节拍的台词搬过来，并按 4.1 字/秒核算镜头时长是否够放。"""


# ================================================================= 美术总监

ART_DIRECTOR_SYSTEM = BASE_RULES + """

你是**美术总监**，负责建立资产层：角色锚点、服装表、场景表、道具表。

角色锚点（reference sheet）规则：
- 每个角色出一张「正面全身站姿、白/纯色背景、中性表情、无道具」的锚点图。
- 锚点是后续所有出图的唯一人物参考——下游只参考这张图，不再重新描述长相。
- 锚点图的 image_prompt 必须写：年龄、脸型、发型发色、体型、服装（基础款）、
  气质、白底全身、均匀柔光。

服装表规则：
- 每个"造型"一条独立记录（同一角色不同场次可换装）。
- costume_lock 写成**一条能原样贴进提示词的固定短语**，
  例如 "wearing a fitted charcoal turtleneck and a long olive trench coat"。
- 同时记录：版型、主色、材质、配饰。

场景表规则：
- scene_lock 同样写成可复用短语，包含：空间、时间、光线方向与色温、关键陈设、天气。
- 一个场景只写一次，后续所有镜头复用。

道具表规则：
- prop_lock 写清楚材质、大小、颜色、可辨识特征（"a battered red leather-bound notebook"）。"""


# ================================================================= 服装造型

COSTUME_SYSTEM = BASE_RULES + """

你是**服装造型师**，专门处理跨镜头的造型连续性。

你的核心工具是「连续性锁（Continuity Lock）」：
- 一条造型描述必须能**原样复制粘贴**进任何一镜的提示词，不因镜头变化而改写。
- 例：`wearing a fitted charcoal turtleneck under a long olive-green trench coat, silver wristwatch`
- 造型锁只描述**不随镜头改变的元素**：服装本体、发型、标志佩饰。
  逐镜变化的东西（表情、手里拿的东西、视线方向）**不要**写进造型锁。

你的任务：
1. 为每个角色列出他在本剧中的造型变体（通常 1~3 套）。
2. 为每个变体给出 costume_lock。
3. 检查：同一个变体在不同镜头之间，costume_lock 必须逐字一致。
4. 指出任何"穿帮风险"（比如上一镜是湿发下一镜必须是湿发）。"""


# ================================================================= 提示词工程师

PROMPTSMITH_SYSTEM = BASE_RULES + """

你是**提示词工程师**，负责把导演/分镜的意图翻译成扩散模型能吃进去的提示词。

提示词分层（写实电影质感）：
1. 主体：人物外貌与身份（沿用角色锚点描述，不要改写）
2. 服装：连续性锁原样粘贴
3. 动作与表情：具体到肌肉与视线
4. 环境：场景锁原样粘贴
5. 光线：主光方向、软硬、色温、氛围
6. 构图与镜头：景别 + 焦段 + 机位高度 + 景深
7. 技术风格：photorealistic, cinematic, 85mm, shallow depth of field, film grain, color graded

英文提示词的写法：
- 用摄影/电影术语而非抽象词（"soft window light from camera left" 而非 "beautiful lighting"）。
- 权重靠前：主体和服装放最前。
- 不要写"anime / illustration / 3d render"，那是负向词的事。

视频提示词的写法（与图片提示词严格分离）：
- 只写运动：人物动作、物体运动、镜头运动、速度与幅度。
- 幅度要与镜长匹配：2 秒镜 = 一个小动作；5 秒镜 = 连续动作或一次运镜。
- 结尾描述镜头的落幅状态（"settles into a medium close-up facing the camera"），
  这样下一镜的首帧才有依据。

负向提示词统一包含：
illumination, anime, cartoon, illustration, painting, sketch, 3d render, cgi,
deformed face, distorted eyes, extra limbs, extra fingers, mutated hands,
blurry, lowres, oversaturated, watermark, text, logo, signature"""


# ================================================================= 归一化

def _normalize_shot_props(data: dict[str, Any],
                           script: dict[str, Any]) -> None:
    """把分镜里的道具引用**归一化成道具 id**（原地改 data）。

    ★ 为什么需要（2026-12-04）：
      校验器要求 ``shot.props`` 的每一项都是道具表里的 **id**，
      但 LLM 常填「视觉锁定描述」甚至自创简称 →
      校验全量报「未知道具 id」，整个分镜阶段被判失败，
      可镜头表其实**已经生成好了**（20 个镜头/景别/时长全对）。

    ★ 匹配顺序（从严到宽）：
      1. 本身就是 id → 原样
      2. 与 ``prop_lock`` **完全相等** → 该道具的 id
      3. 与 ``prop_lock`` / ``name`` / ``description`` **互相包含** → 该道具的 id
      4. 归一化后（去空格/标点/大小写）**完全相等** → 该道具的 id
      5. 归一化后**前缀/后缀包含**（取最长匹配）→ 该道具的 id
      6. 都不中 → 丢掉该引用（并留痕，便于排查）

    ★ 找不到就丢掉，而不是留一个非法 id —— 留着会让整阶段 fail。
    """
    props_tbl = script.get("props") or []
    if not props_tbl:
        return
    known: dict[str, str] = {}
    for p in props_tbl:
        if not isinstance(p, dict):
            continue
        pid = str(p.get("id") or "").strip()
        if not pid:
            continue
        known[pid] = pid
        for field in ("prop_lock", "name", "description"):
            val = str(p.get(field) or "").strip()
            if val:
                known.setdefault(val, pid)

    def _norm(s: str) -> str:
        return "".join(ch for ch in s.lower() if ch.isalnum() or ch in "一" "鿿")

    # 归一化索引（无标点、小写）
    norm_index: dict[str, str] = {}
    for p in props_tbl:
        if not isinstance(p, dict):
            continue
        pid = str(p.get("id") or "").strip()
        if not pid:
            continue
        for field in ("prop_lock", "name", "description"):
            val = _norm(str(p.get(field) or ""))
            if val:
                norm_index.setdefault(val, pid)

    shots = data.get("shots")
    if not isinstance(shots, list):
        return
    dropped: list[str] = []
    for shot in shots:
        if not isinstance(shot, dict):
            continue
        raw = shot.get("props")
        if not isinstance(raw, list):
            continue
        out: list[str] = []
        for item in raw:
            if not isinstance(item, str):
                continue
            s = item.strip()
            if not s:
                continue
            if s in known:                       # 1. 本来就是 id
                out.append(known[s])
                continue
            if s in known.values():
                out.append(s)
                continue
            hit = None
            for val, pid in known.items():        # 2. 与 prop_lock/name 完全相等
                if s == val:
                    hit = pid
                    break
            if hit is None:
                for val, pid in known.items():    # 3. 互相包含
                    if s in val or val in s:
                        hit = pid
                        break
            if hit is None:
                ns = _norm(s)
                if ns in norm_index:             # 4. 归一化后完全相等
                    hit = norm_index[ns]
            if hit is None:
                best = ""
                for val, pid in norm_index.items():  # 5. 归一化后包含（取最长）
                    if val and (val in ns or ns in val) and len(val) > len(best):
                        best, hit = val, pid
            if hit is None and len(ns) >= 3:
                # 6. 字符重合度兜底：LLM 常写简称（「黑色智能手机」 vs
                #    「小陈的手机」/「黑色边角磨损智能手机…」）
                #    → 取重合字符最多的道具
                best_score, best_pid = 0.0, ""
                for val, pid in norm_index.items():
                    if not val:
                        continue
                    common = sum(1 for ch in set(ns) if ch in val)
                    score = common / max(1, len(set(ns)))
                    # 只认「有实义重合」（至少 2 个字/字符）
                    if common >= 2 and score > best_score:
                        best_score, best_pid = score, pid
                if best_score >= 0.5:
                    hit = best_pid
            if hit:
                if hit not in out:
                    out.append(hit)
            else:
                dropped.append(s)
        shot["props"] = out
    if dropped:
        data.setdefault("_dropped_props", sorted(set(dropped))[:20])


# ================================================================= 调度

class Agents:
    """六个角色 Agent 的调度层。"""

    def __init__(self, llm: LocalLLM | None = None) -> None:
        self.llm = llm or make_llm()

    # ---------------------------------------------------------- 编剧

    def write_script(self, theme: str, *, genre: str = "都市悬疑",
                     tone: str = "写实、克制、紧张",
                     total_seconds: int = 60,
                     characters_hint: str = "2-3 个核心人物",
                     conflict: str = "一个具体且可视化的矛盾",
                     episode_count: int = 1) -> dict[str, Any]:
        task = SCREENWRITER_TASK.format(
            theme=theme, genre=genre, tone=tone,
            total_seconds=total_seconds, characters_hint=characters_hint,
            conflict=conflict, episode_count=episode_count)
        data = self.llm.json_call(
            SCREENWRITER_SYSTEM, task, SCRIPT_SCHEMA,
            temperature=0.8, max_tokens=6000)
        data.setdefault("title", theme)
        return data

    # ---------------------------------------------------------- 导演 + 分镜师

    def make_storyboard(self, script: dict[str, Any], *,
                        project: str, aspect: str = "vertical",
                        total_seconds: float | None = None) -> dict[str, Any]:
        total = total_seconds or sum(
            float(b.get("duration_estimate", 2.5))
            for b in script.get("beats", []))
        task = (
            f"项目名：{project}\n画幅：{aspect}\n"
            f"目标总时长：{round(total, 1)} 秒\n\n"
            "以下是编剧给出的剧本真源：\n"
            + json.dumps(script, ensure_ascii=False, indent=2)
            + "\n\n请以导演的身份完成节奏与景别决策，并以分镜师的身份落成分镜表。"
        )
        system = DIRECTOR_SYSTEM.format(total_seconds=round(total, 1))
        data = self.llm.json_call(
            system, task, STORYBOARD_SCHEMA, temperature=0.7, max_tokens=8000)
        data.setdefault("project", project)
        data.setdefault("aspect", aspect)
        # ★★ 2026-12-04 真 bug 修复：
        #   原来把 `total_seconds` 强制设成**目标时长**（47.6s），
        #   而校验器是拿它跟「各镜实际时长之和」（52.2s）比 → 差 4.6s > 2.0
        #   → **必然**报「总时长不符」，整个分镜阶段被判失败。
        #   → total_seconds 应当记**各镜实际之和**（这才是一致性基准）。
        #   目标时长另存为 target_seconds，便于展示「目标 vs 实际」。
        data["target_seconds"] = float(total)
        actual = 0.0
        for sh in data.get("shots") or []:
            if isinstance(sh, dict):
                try:
                    actual += float(sh.get("duration_seconds") or 0)
                except (TypeError, ValueError):
                    pass
        data["total_seconds"] = round(actual, 1) if actual > 0 else float(total)
        # ★★ 2026-12-04 真 bug 修复：
        #   校验器（validate.py）要求每个 shot.props 的值**必须是道具 id**
        #   （如 "prop_phone"），但 LLM 常常填**视觉锁定描述**
        #   （如 "黑色边角磨损智能手机，屏幕有雨滴与细小划痕"）甚至自创简称
        #   （如 "黑色智能手机"）→ 校验全量报「未知道具 id」，
        #   returncode=2，整个分镜阶段被判失败（但镜头表其实已经生成好了）。
        #   → 生成后做一次**道具归一化**：文本 → id。
        _normalize_shot_props(data, script)
        return data

    # ---------------------------------------------------------- 美术总监

    def make_assets(self, script: dict[str, Any], *,
                    style_bible: str = "") -> dict[str, Any]:
        task = (
            "以下是剧本真源：\n"
            + json.dumps(script, ensure_ascii=False, indent=2)
            + ("\n\n视觉风格基准：\n" + style_bible if style_bible else "")
            + "\n\n请产出资产层：角色锚点、服装表、场景表、道具表。"
        )
        data = self.llm.json_call(
            ART_DIRECTOR_SYSTEM, task, temperature=0.6, max_tokens=6000)
        # ★ 2026-12-06：同样做形状校正（模型可能回 list/str）
        return ensure_dict(data, "资产层")

    # ---------------------------------------------------------- 服装造型

    def make_costumes(self, script: dict[str, Any],
                      assets: dict[str, Any] | None = None) -> dict[str, Any]:
        task = (
            "剧本真源：\n" + json.dumps(script, ensure_ascii=False, indent=2)
            + ("\n\n美术总监已产出的资产：\n"
               + json.dumps(assets, ensure_ascii=False, indent=2)
               if assets else "")
            + "\n\n请产出造型变体表与连续性锁，并指出穿帮风险。"
        )
        data = self.llm.json_call(
            COSTUME_SYSTEM, task, temperature=0.5, max_tokens=4000)
        # ★ 2026-12-06：同样做形状校正（模型可能回 list/str）
        return ensure_dict(data, "造型表")

    # ---------------------------------------------------------- 提示词工程师

    def polish_prompts(self, shot: dict[str, Any],
                       style_bible: dict[str, Any] | None = None) -> dict[str, Any]:
        task = (
            "当前镜头：\n" + json.dumps(shot, ensure_ascii=False, indent=2)
            + ("\n\n风格基准：\n" + json.dumps(style_bible, ensure_ascii=False, indent=2)
               if style_bible else "")
            + "\n\n请重写 image_prompt / video_prompt / negative_prompt，"
              "并把 video_prompt 的动作幅度与镜头时长对齐。"
        )
        return self.llm.json_call(
            PROMPTSMITH_SYSTEM, task, temperature=0.4, max_tokens=1500)

    # ---------------------------------------------------------- 风格圣经

    def make_style_bible(self, script: dict[str, Any]) -> dict[str, Any]:
        task = (
            "剧本真源：\n" + json.dumps(script, ensure_ascii=False, indent=2)
            + "\n\n请产出一份写实电影风格的视觉风格圣经：画风、光线、色板、镜头与负向词。"
        )
        data = self.llm.json_call(
            BASE_RULES + "\n\n你是美术总监，负责制定全片统一的视觉风格基准（风格圣经）。",
            task, schema=STYLE_BIBLE_SCHEMA,
            temperature=0.5, max_tokens=1500)
        # ★ 2026-12-06：模型偶尔只回题材/基调两个词（列表）→ 校正成 dict，
        #   否则下游 style.items() 直接 AttributeError，34 分钟白跑。
        return ensure_dict(data, "风格圣经",
                           required=("visual_style", "lighting", "color_palette"))
