"""关键帧与资产图生成。

出图引擎：FLUX.1-dev GGUF（写实最强；权重非商用，商用切 Z-Image/Qwen-Image）。
角色一致性：IP-Adapter（基础版，无 InsightFace 依赖 → Apple Silicon 零坑）
            + 连续性锁 + 正面全身锚点流程。
"""
from __future__ import annotations

import shutil
import time
from pathlib import Path
from typing import Any

from . import config, workflows
from .comfy import ComfyClient
from .schema import Shot


class ImageGenerator:
    def __init__(self, client: ComfyClient | None = None,
                 backend: str = "flux",
                 ipadapter_weight: float = 0.75) -> None:
        self.client = client or ComfyClient()
        self.backend = backend
        # IP-Adapter 权重：太大脸会僵，太小锁不住。0.7~0.85 是写实区间
        self.ipadapter_weight = ipadapter_weight

    def _steps(self) -> int:
        """出图步数（★ 2026-12-06：统一走 config，不再各处硬编码 20）。

        FLUX.1-dev 的硬约束是 **24 步 / cfg=1.0**；
        Z-Image Turbo 是 8 步蒸馏模型（步数给多了反而糊）。
        """
        if self.backend == "zimage":
            return config.ZIMAGE_STEPS
        return config.IMAGE_STEPS

    # ------------------------------------------------------------ 底层

    def _generate(self, prompt: str, negative: str, width: int, height: int,
                  steps: int, seed: int | None, prefix: str,
                  reference_image: str | None = None) -> Path:
        if self.backend == "zimage":
            wf = workflows.zimage_text_to_image(
                prompt, negative, width, height, steps, seed, prefix)
            resolved = self.client.resolve_models([
                ("UNETLoader", "unet_name", workflows.ZIMAGE_UNET),
                ("CLIPLoader", "clip_name", workflows.ZIMAGE_CLIP),
                ("VAELoader", "vae_name", workflows.ZIMAGE_VAE),
            ])
            wf["1"]["inputs"]["unet_name"] = resolved[("UNETLoader", "unet_name")]
            wf["2"]["inputs"]["clip_name"] = resolved[("CLIPLoader", "clip_name")]
            wf["3"]["inputs"]["vae_name"] = resolved[("VAELoader", "vae_name")]
        else:
            wf = workflows.flux_text_to_image(
                prompt, negative, width, height, steps, seed, prefix,
                reference_image=reference_image,
                ipadapter_weight=self.ipadapter_weight)
            resolved = self.client.resolve_models([
                ("UnetLoaderGGUF", "unet_name", workflows.FLUX_UNET),
                ("DualCLIPLoaderGGUF", "clip_name1", workflows.FLUX_CLIP1),
                ("DualCLIPLoaderGGUF", "clip_name2", workflows.FLUX_CLIP2),
                ("VAELoader", "vae_name", workflows.FLUX_VAE),
            ])
            wf["1"]["inputs"]["unet_name"] = resolved[("UnetLoaderGGUF", "unet_name")]
            wf["2"]["inputs"]["clip_name1"] = resolved[("DualCLIPLoaderGGUF", "clip_name1")]
            wf["2"]["inputs"]["clip_name2"] = resolved[("DualCLIPLoaderGGUF", "clip_name2")]
            wf["3"]["inputs"]["vae_name"] = resolved[("VAELoader", "vae_name")]
            if reference_image:
                # IP-Adapter 相关模型名动态解析
                cv = self.client.resolve_models([
                    ("CLIPVisionLoader", "clip_name",
                     workflows.IPADAPTER_CLIP_VISION),
                ])
                wf["22"]["inputs"]["clip_name"] = cv[("CLIPVisionLoader", "clip_name")]
        files = self.client.run(wf, timeout=config.COMFY_TIMEOUT)
        if not files:
            # ★★ 2026-12-06：ComfyUI 其实已经把图生成出来了（只是引擎等超时），
            #   先去输出目录**捞现成的**再报错 —— 避免白白重跑一次 3 小时的出图。
            salvaged = self._salvage_output(prefix)
            if salvaged:
                return salvaged
            raise RuntimeError(f"出图未产出文件：{prefix}")
        return files[0]

    @staticmethod
    def _salvage_output(prefix: str) -> Path | None:
        """从 ComfyUI 输出目录捞一张已经生成好的图（按前缀匹配，取最新）。

        ★ ComfyUI 的命名规则（实测）：
          ``filename_prefix = "manju/kf/S01"`` →
          目录 ``output/manju/kf/``，文件名 ``S01_00006_.png``
          （末段是自增计数器，用来避免覆盖同名文件）。
          所以「前缀」要拆成 **目录部分** + **文件名前缀部分** 两段来匹配。

        实测（本机 MPS）：单张 FLUX 关键帧耗时 487s ~ 13360s，波动极大，
        引擎等待超时后图其实已经躺在输出目录里了 → 直接捞，不重跑。
        """
        try:
            p = Path(prefix)
            # prefix 形如 manju/kf/S01 → 目录 output/manju/kf/，文件前缀 "S01_"
            stem = p.name
            out_dir = config.COMFY_OUTPUT / p.parent
            if not out_dir.exists():
                return None
            cands = [f for f in out_dir.glob(f"{stem}_*")
                     if f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")]
            if not cands:
                return None
            newest = max(cands, key=lambda x: x.stat().st_mtime)
            print(f"  ↳ 捞到已生成的图：{newest}", flush=True)
            return newest
        except Exception:  # noqa: BLE001
            return None

    def _save(self, src: Path, dest: Path) -> Path:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        return dest

    # ------------------------------------------------------------ 对外

    def style_suffix(self, style_guide: dict[str, Any] | None) -> str:
        """把风格圣经拼成技术风格短语。"""
        if not style_guide:
            return config.STYLE_REALISTIC
        parts = [
            style_guide.get("visual_style", ""),
            style_guide.get("lighting", ""),
            style_guide.get("lens", "85mm lens"),
            style_guide.get("color_palette", ""),
        ]
        extra = ", ".join(p for p in parts if p)
        base = extra if extra else config.STYLE_REALISTIC
        return _dedupe_segments(f"{base}, {config.STYLE_REALISTIC}")

    def negative(self, style_guide: dict[str, Any] | None) -> str:
        base = config.NEGATIVE_PHOTO
        if style_guide and style_guide.get("negative"):
            base = f"{base}, {style_guide['negative']}"
        return base

    def character_anchor(self, character: dict[str, Any],
                         style_suffix: str,
                         negative: str,
                         width: int = 1024,
                         height: int = 1536,
                         seed: int | None = None,
                         prefix: str = "manju/anchor") -> Path:
        """角色锚点：正面全身、纯色背景、中性表情、无道具。

        后续所有出图只参考这张图——这是文件级一致性，比模型级更可控。
        IP-Adapter 也靠这张图把脸钉住。
        """
        prompt = (
            f"{character.get('image_prompt') or character.get('appearance','')}, "
            f"{character.get('continuity_lock','')}, "
            "plain solid light grey background, even soft studio lighting, "
            "sharp focus on face, photorealistic live-action photograph, "
            f"{style_suffix}"
        )
        out = self._generate(prompt, negative, width, height,
                             self._steps(), seed, prefix)
        return out

    def generate_anchors(self, assets: dict[str, Any],
                         style_suffix: str, negative: str,
                         anchor_dir: Path,
                         force: bool = False) -> dict[str, str]:
        """为所有角色生成锚点图，返回 {角色id: 路径}。"""
        anchor_dir.mkdir(parents=True, exist_ok=True)
        layer = _asset_layer(assets)
        made: dict[str, str] = {}
        for c in layer.get("character_reference_sheets", []) or []:
            cid = str(c.get("id", ""))
            if not cid:
                continue
            dest = anchor_dir / f"{cid}.png"
            if dest.exists() and not force:
                made[cid] = str(dest)
                continue
            neg = _english_only(str(c.get("negative_prompt") or "")) or negative
            prompt = (str(c.get("image_prompt") or "") + ", "
                      + style_suffix)
            try:
                p = self._generate(prompt, neg, 1024, 1536,
                                   self._steps(), None,
                                   f"manju/anchor/{cid}")
                dest.write_bytes(p.read_bytes())
                made[cid] = str(dest)
            except Exception as e:  # noqa: BLE001
                print(f"  ❌ 锚点 {cid}: {e}", flush=True)
        return made

    def scene_bg(self, scene: dict[str, Any], style_suffix: str,
                 negative: str, width: int = 1536, height: int = 1024,
                 seed: int | None = None) -> Path:
        prompt = (
            f"empty environment plate of {scene.get('location','')}, "
            f"{scene.get('lighting','')}, {scene.get('time_of_day','')}, "
            f"{scene.get('scene_lock','')}, no people, no characters, "
            f"cinematic establishing shot, photorealistic, {style_suffix}"
        )
        return self._generate(prompt, negative, width, height,
                               self._steps(), seed, "manju/scene")

    def prop_sheet(self, prop: dict[str, Any], style_suffix: str,
                   negative: str, width: int = 1024, height: int = 1024,
                   seed: int | None = None) -> Path:
        prompt = (
            f"product photo of {prop.get('description','')}, "
            f"{prop.get('prop_lock','')}, single object centered, "
            f"plain background, studio lighting, photorealistic, {style_suffix}"
        )
        return self._generate(prompt, negative, width, height,
                               self._steps(), seed, "manju/prop")

    def keyframe(self, shot: Shot, style_suffix: str, negative: str,
                 aspect: str = "vertical", seed: int | None = None,
                 script: dict[str, Any] | None = None,
                 assets: dict[str, Any] | None = None,
                 anchor_dir: Path | None = None,
                 use_ipadapter: bool = True) -> Path:
        """分镜关键帧。

        ⚠️ 不能只信 LLM 写的 image_prompt——实测 15 镜里 9 镜因为 prompt 漏了
        场景/人物锁而跑偏（雨夜巷子变成白天门口、室内客厅；亚洲老人变成白人）。
        所以这里由引擎**强制注入**场景锁 + 人物连续性锁 + 服装锁 + 光线锚点。

        anchor_dir 提供时，用角色锚点做 IP-Adapter 参考图 —— 跨镜角色一致性的关键：
        文字锁只能保证"同类型同发型"，参考图才能保证"同一个人"。
        """
        prompt = build_keyframe_prompt(shot, script, assets, style_suffix, aspect)
        w, h = _keyframe_size(aspect)

        reference = None
        if anchor_dir and use_ipadapter and self.ipadapter_available():
            ref = pick_reference_anchor(shot, anchor_dir)
            if ref:
                reference = self.client.upload_image(ref)

        return self._generate(prompt, negative, w, h, self._steps(), seed,
                              f"manju/kf/{shot.id}",
                              reference_image=reference)

    def ipadapter_available(self) -> bool:
        """检查 IP-Adapter 权重与节点是否就绪（缺了就退回纯文字锁）。"""
        if self.backend != "flux":
            return False
        try:
            opts = self.client.list_options("IPAdapterUnifiedLoader", "preset")
            if not opts:
                return False
            ipa = config.COMFY_ROOT / "models" / "ipadapter" / "ip_adapter.safetensors"
            cv = (config.COMFY_ROOT / "models" / "clip_vision"
                  / "sigclip_vision_patch14_384.safetensors")
            return ipa.exists() and cv.exists()
        except Exception:  # noqa: BLE001
            return False


def pick_reference_anchor(shot: Shot, anchor_dir: Path) -> Path | None:
    """为一个镜头挑选 IP-Adapter 参考图。

    优先用**画面主体**的角色（第一个出场角色）——IP-Adapter 对单主体最稳，
    多张参考图反而会互相污染。
    """
    if not anchor_dir or not anchor_dir.exists():
        return None
    for cid in shot.characters:
        for ext in (".png", ".jpg", ".jpeg"):
            p = anchor_dir / f"{cid}{ext}"
            if p.exists():
                return p
    return None


# ---------------------------------------------------------------- 提示词组装


def _keyframe_size(aspect: str) -> tuple[int, int]:
    return (832, 1200) if aspect == "vertical" else (1200, 832)


def _dedupe_segments(prompt: str) -> str:
    """按逗号分段去重（忽略大小写与首尾空白），保留首次出现的顺序。"""
    seen: set[str] = set()
    out: list[str] = []
    for seg in prompt.split(","):
        key = seg.strip().lower()
        if not key or key in seen:
            continue
        # 子串包含的短片段也去掉（如已有 "85mm lens" 就不再加 "85mm"）
        if any(key in s for s in seen if s != key and len(key) < len(s)):
            continue
        seen.add(key)
        out.append(seg.strip())
    return ", ".join(out)


_CJK = __import__("re").compile(r"[\u4e00-\u9fff]")


def _english_only(text: str) -> str:
    """丢掉含中文的片段——英文 CLIP 对中文理解弱，混进去反而干扰。"""
    if not text or _CJK.search(text):
        return ""
    return text.strip()


# 场景/光线锚点：每个关键帧都必须带，防止 LLM 漏写导致场景漂移
def _scene_anchor(shot: Shot, script: dict[str, Any] | None,
                  assets: dict[str, Any] | None) -> str:
    parts: list[str] = []

    # 优先用美术总监产出的英文场景描述
    if assets:
        envs = (assets.get("environment_visuals") or {})
        env = envs.get(shot.scene_id) or {}
        if env.get("description"):
            parts.append(str(env["description"]))
        elif env.get("key_elements"):
            parts.append(str(env["key_elements"]))

    # 再补剧本里的英文场景锁
    if script:
        scenes = {s.get("id"): s for s in script.get("scenes", []) or []}
        sc = scenes.get(shot.scene_id) or {}
        if sc.get("scene_lock"):
            parts.append(str(sc["scene_lock"]))
        # location / lighting 若已是英文也带上（中文丢弃）
        for key in ("location", "lighting", "time_of_day"):
            v = _english_only(str(sc.get(key) or ""))
            if v:
                parts.append(v)

    return ", ".join(p for p in parts if p)


def _asset_layer(assets: dict[str, Any] | None) -> dict[str, Any]:
    """兼容两种资产结构：顶层 `asset_layer` 或平铺。"""
    if not assets:
        return {}
    if isinstance(assets.get("asset_layer"), dict):
        return assets["asset_layer"]
    return assets


def _character_anchor_prompts(assets: dict[str, Any] | None) -> dict[str, str]:
    """角色 id → 锚点图提示词。

    ★★ 2026-12-06 真 bug 修复（实测踩到）：
      美术总监 Agent 实际返回的角色锚点字段名是
      ``character_anchors`` + ``character_id``（实测产物 assets.json 就是这样），
      而这里只认 ``character_reference_sheets`` + ``id``。
      → 结果：**所有角色的锚点提示词被静默丢掉**（不报错、不崩），
        关键帧提示词只能退回用剧本里的 continuity_lock，
        跨镜角色一致性直接失效（模块自己文档里记的「五」号已知不足）。
      → 现在把几种实际出现过的字段名都认掉。
    """
    out: dict[str, str] = {}
    layer = _asset_layer(assets)
    # 认所有可能出现的「角色锚点列表」字段名
    lists: list[Any] = []
    for key in ("character_reference_sheets", "character_anchors",
                "characters", "character_visuals_list"):
        v = layer.get(key)
        if isinstance(v, list):
            lists.append(v)
    for lst in lists:
        for c in lst:
            if not isinstance(c, dict):
                continue
            # 认所有可能出现的「角色 id」字段名
            cid = str(c.get("id") or c.get("character_id")
                      or c.get("char_id") or "")
            p = str(c.get("image_prompt") or c.get("description")
                    or c.get("prompt") or "")
            if cid and p:
                out[cid] = p
    # 兼容旧的 character_visuals 结构（dict 形态）
    for cid, v in (assets or {}).get("character_visuals", {}).items():
        if cid not in out and isinstance(v, dict) and v.get("description"):
            out[cid] = str(v["description"])
    return out


def _character_anchors(shot: Shot, script: dict[str, Any] | None,
                       assets: dict[str, Any] | None) -> str:
    if not script:
        return ""
    chars = {c.get("id"): c for c in script.get("characters", []) or []}
    anchor_prompts = _character_anchor_prompts(assets)
    out = []
    for cid in shot.characters:
        c = chars.get(cid)
        if not c:
            continue
        # 优先用美术总监的锚点描述（更完整），其次用连续性锁
        desc = _english_only(anchor_prompts.get(cid, ""))
        if not desc:
            desc = _english_only(str(c.get("continuity_lock") or ""))
        if not desc:
            desc = _english_only(str(c.get("appearance") or ""))
        if desc:
            out.append(desc)
    return "; ".join(out)


def build_keyframe_prompt(shot: Shot, script: dict[str, Any] | None,
                          assets: dict[str, Any] | None,
                          style_suffix: str, aspect: str = "vertical") -> str:
    """组装关键帧提示词：画面 + 人物锁 + 服装锁 + 场景锁 + 构图 + 风格。

    顺序即权重：主体与场景放前面，技术风格放最后。
    最后统一按逗号去重，避免同一短语重复拉高权重。
    """
    layers: list[str] = []

    # 1. 分镜给的画面描述（主体动作与表情）
    if shot.image_prompt:
        layers.append(shot.image_prompt.strip().rstrip("."))

    # 2. 人物身份锁（强制，防止脸/族裔/年龄漂移）
    chars = _character_anchors(shot, script, assets)
    if chars:
        layers.append(chars)

    # 3. 服装锁（若已含在人物锚点里就不再重复）
    costume = _english_only(str(shot.get("costume_lock") or ""))
    if costume and costume.lower() not in (chars or "").lower():
        layers.append(costume if costume.lower().startswith(("wearing", "in "))
                      else f"wearing {costume}")

    # 4. 场景锁（强制，防止场景漂移）
    scene = _scene_anchor(shot, script, assets)
    if scene:
        layers.append(scene)

    # 5. 构图
    if aspect == "vertical":
        layers.append("vertical composition, subject centered in the lower third, "
                      "clean headroom at top, 9:16 framing")
    else:
        layers.append("horizontal composition, subject on the left third, "
                      "depth to the right, 16:9 framing")

    # 6. 技术风格
    layers.append(style_suffix)

    return _dedupe_segments(", ".join(p for p in layers if p))


def is_text_only_shot(shot: Shot) -> bool:
    """纯文字卡镜头（黑屏字幕）——不走扩散模型。"""
    ip = shot.image_prompt.lower()
    return ("black screen" in ip or "黑屏" in shot.image_prompt
            or "text fades" in ip or "字幕浮现" in shot.image_prompt)


def build_text_card_prompt(shot: Shot, aspect: str = "vertical") -> str:
    """文字卡不需要场景与人物锚点。"""
    return shot.image_prompt or "black screen with centered subtitle"
