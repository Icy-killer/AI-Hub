"""雪宝关键帧渲染 —— 真人原照 + IP-Adapter 双参考路线。

与通用 `images.py` 的区别：
1. 参考图固定用**真人原照**（不是 AI 母版——母版会把"AI 味"锁进脸）
2. 严格套用雪宝出图铁律（不写五官/痣/嘴/胖词）
3. 全身/中景镜带身材句，胸像/特写不带
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import agents_xuebao as ax
from . import config, refs
from .comfy import ComfyClient
from .schema import Shot


class XueBaoRenderer:
    """雪宝关键帧渲染器。"""

    def __init__(self, client: ComfyClient | None = None,
                 ipadapter_weight: float = 0.85) -> None:
        self.client = client or ComfyClient()
        # 0.85：锁脸要强。之前试播集用 0.75 时脸还是会飘，
        # 但太高会让表情僵住 —— 0.85 是"脸稳 + 表情活"的折中。
        self.ipadapter_weight = ipadapter_weight
        self._ref_cache: dict[str, str] = {}

    def ipadapter_available(self) -> bool:
        """检查 IP-Adapter 链路是否就绪。

        需要三样：
        1. ComfyUI 的 IPAdapterAdvanced 节点已加载
        2. ipadapter 权重存在
        3. CLIP Vision 编码器存在（节点用正则匹配文件名，
           要 ViT-H-14 / ViT-bigG / clip.vit.large 这类名字）
        """
        from . import workflows
        try:
            if not self.client.list_options("IPAdapterUnifiedLoader", "preset"):
                return False
        except Exception:  # noqa: BLE001
            return False
        root = config.COMFY_ROOT / "models"
        ipa = root / "ipadapter"
        if not any(ipa.glob("*.safetensors")):
            return False
        cv_dir = root / "clip_vision"
        import re
        pattern = re.compile(
            r"(ViT\.bigG\.14.*39B\.b160k|ipadapter.*sdxl|sdxl.*model|"
            r"ViT\.H\.14.*s32B\.b79K|ipadapter.*sd15|sd1.?5.*model|"
            r"clip\.vit\.large\.patch14\.336)", re.IGNORECASE)
        return any(pattern.search(f.name) for f in cv_dir.glob("*.safetensors"))

    # ------------------------------------------------------------ 参考图

    def _upload_reference(self, path: Path) -> str:
        key = str(path)
        if key not in self._ref_cache:
            self._ref_cache[key] = self.client.upload_image(path)
        return self._ref_cache[key]

    def _reference_for(self, shot: Shot, ref_dir: Path) -> Path | None:
        """按镜头内容选参考图。"""
        if not ref_dir.exists():
            return None
        by_name = {p.name: p for p in ref_dir.glob("*.jpg")}
        action = (shot.get("action") or "").lower()

        # 背影镜 → 背面图（配 HER FACE IS COMPLETELY NOT VISIBLE）
        if "seen from behind" in action or "her back" in action:
            back = by_name.get("CHR_XUEBAO_BACK_v010.jpg")
            if back:
                return back
        # 侧脸镜 → 3/4 侧脸母版
        if "three-quarter" in action or "profile" in action:
            prof = by_name.get("CHR_XUEBAO_PROFILE_R_v010.jpg")
            if prof:
                return prof
        # 全身镜 → 全身正面母版（比例参考）
        if shot.get("shot_size") == "全景":
            body = by_name.get("CHR_XUEBAO_BODYPROP_01_front_v010.jpg")
            if body:
                return body
        # 默认：真人专业形象照（最强身份源）
        return (by_name.get("REAL_照片19_Midea年会形象照.jpg")
                or next(iter(by_name.values()), None))

    # ------------------------------------------------------------ 渲染

    def render(self, shot: Shot, out_path: Path, ref_dir: Path,
               seed: int | None = None) -> Path:
        """渲染一镜的关键帧。"""
        from . import workflows

        # 提示词：分镜里已含人物锁/场景锁/道具锁/身材句/风格
        prompt = shot.image_prompt

        # 铁律自检（双保险：分镜生成时查过一次，这里再查）
        low = prompt.lower()
        for bad in ax.FORBIDDEN:
            if ax._has_word(low, bad):
                raise ValueError(f"{shot.id}: 提示词违反铁律：{bad!r}")

        # IP-Adapter 链路没就绪时**绝不能**传 reference_image ——
        # 否则 ComfyUI 会在 IPAdapterUnifiedLoader 里抛
        # "ClipVision model not found."，整个 prompt 失败。
        reference_name = None
        if self.ipadapter_available():
            ref = self._reference_for(shot, ref_dir)
            if ref:
                reference_name = self._upload_reference(ref)

        wf = workflows.flux_text_to_image(
            prompt, ax.NEGATIVE, 832, 1200, 20, seed,
            f"manju/xuebao/{shot.id}",
            reference_image=reference_name,
            ipadapter_weight=self.ipadapter_weight)

        # 动态解析模型名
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
        if reference_name:
            cv = self.client.resolve_models([
                ("CLIPVisionLoader", "clip_name", workflows.IPADAPTER_CLIP_VISION),
            ])
            wf["22"]["inputs"]["clip_name"] = cv[("CLIPVisionLoader", "clip_name")]

        files = self.client.run(wf, timeout=3600)
        if not files:
            raise RuntimeError(f"{shot.id}: 出图未产出文件")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(files[0].read_bytes())
        return out_path

    def render_all(self, storyboard_path: Path, out_dir: Path,
                   ref_dir: Path, only: list[str] | None = None,
                   force: bool = False) -> dict[str, Any]:
        sb = json.loads(storyboard_path.read_text(encoding="utf-8"))
        shots = [Shot(s) for s in sb["shots"]]
        out_dir.mkdir(parents=True, exist_ok=True)
        made: list[str] = []
        failed: list[str] = []
        for i, shot in enumerate(shots, 1):
            if only and shot.id not in only:
                continue
            dest = out_dir / f"{shot.id}.png"
            if dest.exists() and not force:
                made.append(str(dest))
                continue
            print(f"[{i}/{len(shots)}] 渲染 {shot.id} …", flush=True)
            try:
                self.render(shot, dest, ref_dir)
                made.append(str(dest))
            except Exception as e:  # noqa: BLE001
                print(f"  ❌ {shot.id}: {e}", file=__import__("sys").stderr)
                failed.append(f"{shot.id}: {e}")
        return {"ok": not failed, "made": made, "failed": failed,
                "ipadapter_weight": self.ipadapter_weight}
