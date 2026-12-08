"""视频片段生成 + 无缝衔接链。

三条衔接策略（分层）：
  L1 抽帧链（默认 100% 镜头）：A 的最后一帧 → B 的 start_image，逐像素一致。
  L2 双端锁（关键剧情镜）：B 同时锁 end_image = C 的首帧。
  L3 crossfade（兜底）：拼接时 0.3s 交叉淡化。

铁律：I2V 的 video_prompt 只写"要加什么运动"，绝不重述画面——
      重述会让模型重建场景，角色与场景会跑偏。
"""
from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import config, media, workflows
from .comfy import ComfyClient
from .schema import Shot


@dataclass
class ClipResult:
    shot_id: str
    path: Path
    frames: int
    seconds: float
    seconds_taken: float
    start_frame_path: Path | None = None
    last_frame_path: Path | None = None
    meta: dict[str, Any] = field(default_factory=dict)


class VideoGenerator:
    def __init__(self, client: ComfyClient | None = None,
                 tier_name: str | None = None,
                 aspect: str = "vertical") -> None:
        self.client = client or ComfyClient()
        self.tier = config.tier(tier_name or config.VIDEO_TIER)
        self.aspect = aspect

    # ------------------------------------------------------------ 规格

    def resolution(self) -> tuple[int, int]:
        """按画幅换算生成分辨率（竖屏时宽高互换）。"""
        w, h = self.tier.width, self.tier.height
        if self.aspect == "vertical":
            return h, w
        return w, h

    def frames_for(self, seconds: float) -> int:
        return config.frames_for(seconds)

    # ------------------------------------------------------------ 生成

    def generate_clip(self, shot: Shot, keyframe: Path,
                      out_dir: Path,
                      start_frame: Path | None = None,
                      negative: str = "") -> ClipResult:
        """生成一个镜头片段。

        start_frame 非空时，用它作为首帧（这就是 L1 抽帧链：A 的尾帧 → B 的首帧）。
        """
        out_dir.mkdir(parents=True, exist_ok=True)
        w, h = self.resolution()
        frames = self.frames_for(shot.duration)

        # 首帧：优先用上一镜尾帧，否则用本镜关键帧
        if start_frame and start_frame.exists():
            img_name = self.client.upload_image(start_frame)
        else:
            img_name = self.client.upload_image(keyframe)

        prompt = shot.video_prompt or shot.get("action", "")
        resolved = self.client.resolve_models([
            ("UNETLoader", "unet_name", workflows.WAN_UNET),
            ("CLIPLoader", "clip_name", workflows.WAN_CLIP),
            ("VAELoader", "vae_name", workflows.WAN_VAE),
        ])
        lora_name = self.tier.lora
        if lora_name:
            lora_name = self.client.resolve_models([
                ("LoraLoaderModelOnly", "lora_name", lora_name),
            ])[("LoraLoaderModelOnly", "lora_name")]

        wf = workflows.wan_image_to_video(
            img_name, prompt, negative,
            width=w, height=h, frames=frames,
            steps=self.tier.steps, cfg=self.tier.cfg,
            sampler=self.tier.sampler, scheduler=self.tier.scheduler,
            lora=lora_name, lora_strength=self.tier.lora_strength,
            prefix=f"manju/clip/{shot.id}")
        wf["1"]["inputs"]["unet_name"] = resolved[("UNETLoader", "unet_name")]
        wf["2"]["inputs"]["clip_name"] = resolved[("CLIPLoader", "clip_name")]
        wf["3"]["inputs"]["vae_name"] = resolved[("VAELoader", "vae_name")]

        import time
        t0 = time.time()
        files = self.client.run(wf, timeout=14400)
        elapsed = time.time() - t0
        if not files:
            raise RuntimeError(f"镜头 {shot.id} 未产出视频")

        src = files[0]
        dest = out_dir / f"{shot.id}.mp4"
        shutil.copy2(src, dest)

        last_png = out_dir / f"{shot.id}_last.png"
        try:
            media.extract_last_frame(dest, last_png)
        except Exception:  # noqa: BLE001
            last_png = None  # type: ignore[assignment]

        return ClipResult(
            shot_id=shot.id, path=dest, frames=frames,
            seconds=config.seconds_for(frames),
            seconds_taken=round(elapsed, 1),
            last_frame_path=last_png if last_png and last_png.exists() else None,
            meta={"width": w, "height": h, "steps": self.tier.steps,
                  "tier": self.tier.name},
        )


# ------------------------------------------------------------ 编排

def should_chain(prev_shot: Shot, cur_shot: Shot) -> bool:
    """判断这一镜是否应该「接上一镜的尾帧」而不是用自己关键帧。

    电影语言的基本事实：**剪辑点是故意的**。全景切特写本来就该跳，
    强行无缝会把分镜设计的景别递进全部抹平。

    判定顺序：
    1. 镜头显式声明了 `continuity_mode`（cut / chain）→ 听它的
    2. 否则用启发式：同场景 + 同景别 + 同机位 → 视为连续镜（长镜头切段）
    3. 其余一律视为剪辑点，用本镜关键帧
    """
    mode = str(cur_shot.get("continuity_mode") or "").lower()
    if mode == "chain":
        return True
    if mode == "cut":
        return False
    # 未声明 → 启发式
    return (
        cur_shot.scene_id
        and cur_shot.scene_id == prev_shot.scene_id
        and str(cur_shot.get("shot_size") or "") == str(prev_shot.get("shot_size") or "")
        and str(cur_shot.get("camera_angle") or "") == str(prev_shot.get("camera_angle") or "")
        and str(cur_shot.get("camera_move") or "") == str(prev_shot.get("camera_move") or "")
    )


def generate_sequence(shots: list[Shot],
                      keyframe_dir: Path,
                      clip_dir: Path,
                      tier_name: str | None = None,
                      aspect: str = "vertical",
                      negative: str = "",
                      resume: bool = True,
                      skip_missing: bool = True,
                      chain_all: bool = False,
                      engine: str = "comfy",
                      h3_resolution: str = "768P",
                      min_fps: int = 30,
                      output_preset: str = "1080p",
                      on_progress=None) -> list[ClipResult]:
    """按分镜顺序生成全部片段。

    衔接策略：
    - `should_chain()` 为真的镜头（连续镜）→ 用上一镜尾帧作首帧，保证无缝
    - 其余镜头（剪辑点，绝大多数）→ 用本镜自己的关键帧，保留分镜设计的构图

    resume=True 时跳过已存在的片段（断点续跑）。
    skip_missing=True 时跳过还没有关键帧的镜头（允许关键帧与视频并行推进）。
    chain_all=True 强制全部链接（仅调试用，会破坏景别设计）。
    """
    # ★★ 2026-12-05：支持 **MiniMax H3** 引擎（云端，2K + 原生音频）
    #   engine="h3" → 走 H3VideoGenerator（hub/h3_video.py）
    #   engine="comfy" → 本地 Wan2.2（原来的路）
    if engine == "h3":
        from . import videogen_h3
        gen = videogen_h3.H3VideoGenerator(
            tier_name=tier_name or "h3", aspect=aspect,
            resolution=h3_resolution, min_fps=min_fps,
            output_preset=output_preset)
    else:
        gen = VideoGenerator(tier_name=tier_name, aspect=aspect)
    results: list[ClipResult] = []
    prev_last: Path | None = None
    prev_shot: Shot | None = None
    skipped: list[str] = []
    chained: list[str] = []
    cut: list[str] = []

    for i, shot in enumerate(shots, 1):
        dest = clip_dir / f"{shot.id}.mp4"
        if resume and dest.exists():
            last = clip_dir / f"{shot.id}_last.png"
            r = ClipResult(
                shot_id=shot.id, path=dest, frames=gen.frames_for(shot.duration),
                seconds=config.seconds_for(gen.frames_for(shot.duration)),
                seconds_taken=0.0,
                last_frame_path=last if last.exists() else None,
                meta={"resumed": True})
            results.append(r)
            prev_last = r.last_frame_path
            prev_shot = shot
            if on_progress:
                on_progress(i, len(shots), shot.id, "跳过(已存在)")
            continue

        kf = keyframe_dir / f"{shot.id}.png"
        if not kf.exists():
            cands = sorted(keyframe_dir.glob(f"{shot.id}_*.png"))
            if not cands:
                if skip_missing:
                    skipped.append(shot.id)
                    if on_progress:
                        on_progress(i, len(shots), shot.id, "跳过(关键帧未就绪)")
                    continue
                raise FileNotFoundError(f"缺少关键帧：{kf}")
            kf = cands[0]

        use_chain = bool(prev_shot) and prev_last is not None and (
            chain_all or should_chain(prev_shot, shot))
        start = prev_last if use_chain else None
        if use_chain:
            chained.append(shot.id)
            note = "生成中(接上一镜尾帧)"
        else:
            cut.append(shot.id)
            note = "生成中(用本镜关键帧)"
        if on_progress:
            on_progress(i, len(shots), shot.id, note)

        if engine == "h3":
            # ★ H3 的 generate_clip 签名是 (shot, keyframe, out_dir, start_frame, end_frame, negative)
            r = gen.generate_clip(shot, kf, clip_dir, start_frame=start, negative=negative)
        else:
            r = gen.generate_clip(shot, kf, clip_dir, start_frame=start,
                                  negative=negative)
        results.append(r)
        prev_last = r.last_frame_path
        prev_shot = shot
        if on_progress:
            on_progress(i, len(shots), shot.id, f"完成 {r.seconds_taken}s")

    print(f"衔接策略：剪辑点 {len(cut)} 镜 {cut}", flush=True)
    print(f"          连续镜 {len(chained)} 镜 {chained or '（无）'}", flush=True)
    if skipped:
        print(f"⚠️ 以下镜头关键帧未就绪，已跳过：{', '.join(skipped)}", flush=True)
        print("   出完关键帧后重跑本命令即可补齐。", flush=True)
    return results


def verify_chain(clips: list[ClipResult]) -> list[dict[str, Any]]:
    """校验无缝链：A 的尾帧是否与 B 的首帧逐像素一致。

    做法：从 A 的尾帧 PNG 与 B 视频的首帧分别取出，比较平均绝对差。
    """
    import subprocess
    checks: list[dict[str, Any]] = []
    for prev, cur in zip(clips, clips[1:]):
        if not prev.last_frame_path or not prev.last_frame_path.exists():
            checks.append({"from": prev.shot_id, "to": cur.shot_id,
                           "checked": False, "reason": "缺少尾帧"})
            continue
        tmp = cur.path.with_suffix(".first.png")
        try:
            media.extract_first_frame(cur.path, tmp)
            a = prev.last_frame_path
            # 用 ffmpeg 的 PSNR 对比两张图
            p = subprocess.run(
                [media.FFMPEG, "-hide_banner", "-i", str(a), "-i", str(tmp),
                 "-lavfi", "psnr", "-f", "null", "-"],
                capture_output=True, text=True, timeout=300)
            psnr = None
            for line in (p.stderr or "").splitlines():
                if "PSNR" in line and "average" in line:
                    psnr = line.split("average:")[1].split()[0]
                    break
            diff = None
            if psnr not in (None, "inf"):
                try:
                    diff = round(10 ** (-float(psnr) / 20), 4)
                except ValueError:
                    diff = None
            checks.append({
                "from": prev.shot_id, "to": cur.shot_id, "checked": True,
                "psnr": psnr, "rmse": diff,
                "identical": psnr == "inf",
            })
        except Exception as e:  # noqa: BLE001
            checks.append({"from": prev.shot_id, "to": cur.shot_id,
                           "checked": False, "reason": str(e)})
        finally:
            tmp.unlink(missing_ok=True)
    return checks
