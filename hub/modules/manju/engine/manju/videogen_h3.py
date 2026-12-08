"""MiniMax H3 视频生成器（云端，接口与 `video.VideoGenerator` 对齐）。

用户诉求（2026-12-05）：
    「快速视频、**minimax H3 的极高标准视频**」

★ 为什么需要它：
  - 漫剧此前**只有本地 Wan2.2**（无音频、低分辨率、慢）
  - MiniMax H3 云端 API 实测：**768P/4 秒 ≈ 82~94 秒出片**，**带原生音轨**，
    支持 **2K**，支持**首尾帧双控**（图生视频）
  - ★ 「极高标准」档就是它（presets.py 的 VIDEO_TIERS["ultra"]）

★ 与本地路线的差异：
  - 本地：I2V（关键帧 → 视频），帧数受 4n+1 约束
  - H3：首帧/尾帧各传一张 URL，时长 4~15 秒整数
  - ★ H3 的提示词要求：**只写要加什么运动**，与本地一致（见 video.py 顶部铁律）
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from . import config, media
from .schema import Shot


class H3VideoGenerator:
    """MiniMax H3 视频生成器。"""

    def __init__(self, tier_name: str | None = None,
                 aspect: str = "vertical",
                 resolution: str | None = None,
                 prefer_cn: bool = False,
                 min_fps: int = 30,
                 output_preset: str = "1080p",
                 lock_character: bool = True) -> None:
        self.tier = config.tier(tier_name or config.VIDEO_TIER)
        self.aspect = aspect
        self.prefer_cn = prefer_cn
        # ★ 分辨率：tier 里没给就用 2K（极高标准档）
        self.resolution = str(resolution or "2K").upper()
        # ★★ 输出规格（用户：帧率≥30、清晰度足够、分横竖屏）
        #   H3 实测输出 **24fps** → 必须插帧到 30
        self.min_fps = int(min_fps or 30)
        self.output_preset = str(output_preset or "1080p")
        # ★★ 首尾帧双控（★ 2026-12-06 实测：角色一致性 0.0132 → 0.2027，提升 15 倍）
        #   ★ 尾帧 = 首帧（同一张关键帧）→ 锁死角色 + 片段可无缝衔接
        self.lock_character = bool(lock_character)

    # ------------------------------------------------------------ 规格

    def ratio(self) -> str:
        """画幅 → H3 的 ratio 参数。

        ★ H3 支持 adaptive / 21:9 / 16:9 / 4:3 / 1:1 / 3:4 / 9:16
        ★ 竖屏（9:16）横屏（16:9）直接对得上，其余归到最接近的原生比例
        """
        return "9:16" if self.aspect == "vertical" else "16:9"

    def duration_for(self, seconds: float) -> int:
        """H3 时长必须是 **4~15 的整数秒**。"""
        return max(4, min(15, int(round(float(seconds)))))

    # ------------------------------------------------------------ 生成

    def generate_clip(self, shot: Shot, keyframe: Path,
                      out_dir: Path,
                      start_frame: Path | None = None,
                      end_frame: Path | None = None,
                      negative: str = "") -> Any:
        """生成一个镜头。

        ★ ``keyframe`` → 首帧；``start_frame`` → 上一镜尾帧（衔接链用）
        ★ ``end_frame`` → 尾帧（双端锁，L2 策略）
        """
        from hub import h3_video

        dest = out_dir / f"{shot.id}.mp4"
        # ★ 首帧优先级：衔接链的上一镜尾帧 > 本镜关键帧
        first = start_frame or keyframe
        if not first or not Path(first).exists():
            raise FileNotFoundError(f"缺少首帧：{first}")

        prompt = str(shot.video_prompt or "").strip()
        if not prompt:
            prompt = str(shot.image_prompt or "").strip()
        if not prompt:
            raise ValueError(f"镜头 {shot.id} 没有 video_prompt")

        # ★ 首帧/尾帧：H3 官方支持 **URL 或 base64**
        #   → ★ 本地关键帧直接 base64 内联（hub/h3_video.py 的 _as_url 自动处理）
        #   → ★ **不需要公网图床**（实测跑通：768P/4 秒图生视频 ≈ 95 秒）
        first_url = str(first)
        end_url = str(end_frame) if end_frame and Path(end_frame).exists() else None
        # ★★ 2026-12-06 实测（角色一致性）：
        #   仅首帧        → 关键帧 0.2084 → 视频帧 0.0132（★ 掉 94%，角色漂了）
        #   首尾帧双控    → 关键帧 0.2084 → 视频帧 0.2027（★ 只掉 3%，锁住了）
        #   ★ 尾帧缺省时用首帧（= 锁死角色 + 片段首尾回到原姿态 → 可无缝衔接）
        if end_url is None and self.lock_character and first_url:
            end_url = first_url

        t0 = time.time()
        h3_video.generate(
            prompt, dest,
            model="MiniMax-H3",
            resolution=self.resolution,
            duration=self.duration_for(shot.duration),
            ratio=self.ratio(),
            first_frame_url=first_url,
            last_frame_url=end_url,
            generate_audio=True,
            prefer_cn=self.prefer_cn,
        )
        took = time.time() - t0

        # ★★ 规格后处理：H3 出的是 24fps → 插帧到 30 + 放大到目标分辨率
        #   ★ 音频必须保留（H3 的原生音频是这档的卖点）
        try:
            from . import video_spec
            final = out_dir / f"{shot.id}_final.mp4"
            info = video_spec.ensure_spec(
                dest, final, min_fps=self.min_fps,
                preset=self.output_preset, aspect=self.aspect)
            if info.get("action") == "transcode":
                dest.replace(final)
        except Exception:       # noqa: BLE001
            pass      # ★ 规格处理失败也要保留原片（不要让整条流水线挂掉）

        last_png = out_dir / f"{shot.id}_last.png"
        try:
            media.extract_last_frame(dest, last_png)
        except Exception:       # noqa: BLE001
            pass

        from .video import ClipResult
        return ClipResult(
            shot_id=shot.id,
            path=dest,
            frames=0,
            seconds=self.duration_for(shot.duration),
            seconds_taken=took,
            start_frame_path=Path(first) if Path(first).exists() else None,
            last_frame_path=last_png if last_png.exists() else None,
            meta={"engine": "minimax_h3", "resolution": self.resolution,
                  "ratio": self.ratio(), "audio": True,
                  "min_fps": self.min_fps, "output_preset": self.output_preset},
        )


def _public_url(path: Path | str) -> str:
    """（兼容入口）把本地图片变成 H3 能用的引用。

    ★ 2026-12-05 实测：H3 官方支持 **base64 内联**（限制：单张 ≤30MB）
    → ★ 所以本地文件**不需要公网图床**，直接转 data URL 即可。
    """
    from hub import h3_video
    return h3_video._as_url(path)


def engine_status() -> dict[str, Any]:
    """H3 引擎可用性。"""
    try:
        from hub import h3_video
        ok = h3_video.available()
    except Exception:       # noqa: BLE001
        ok = False
    return {
        "engine": "minimax_h3",
        "available": ok,
        "note": ("已配置 MiniMax API Key" if ok
                 else "未配置 MINIMAX_API_KEY / MINIMAX_CN_API_KEY"),
        "resolutions": list(("480P", "768P", "1080P", "2K", "4K")),
        "models": ["MiniMax-H3", "MiniMax-H3-Highspeed", "MiniMax-H3-Max"],
    }
