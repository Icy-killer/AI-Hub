# AI 漫剧

本地 AI 漫剧流水线：把一个主题做成竖屏短剧。剧本、分镜、关键帧、视频生成、拼接全部在这台机器上跑，**不调用任何付费 API**，素材不出本机。

## 五个阶段

| 阶段 | 产物 | 耗时（本机实测） |
|---|---|---|
| 剧本 | 人物表（含连续性锁与音色）、场景表、道具表、带时长的节拍 | 约 1 分钟 |
| 分镜 | 逐镜表：景别、机位、运镜、时长、画面提示词、运动提示词、衔接链 | 约 2 分钟 |
| 资产 | 角色锚点、服装连续性锁、场景锁、道具锁、视觉风格圣经 | 约 2 分钟 |
| 关键帧 | 写实关键帧（FLUX.1-dev，本地） | 约 5 分钟/张 |
| 视频 | 片段（Wan2.2 TI2V-5B，本地）+ 无缝衔接链 | 约 6–13 分钟/镜 |
| 成片 | 拼接 + 中文字幕 + 混音 + 1080×1920 竖屏 | 约 1 分钟 |

## 无缝衔接怎么保证

1. **抽帧链（默认全部镜头）**：上一镜的最后一帧被抽出，**逐像素**作为下一镜的首帧。这把「模型能不能接上」的概率问题降级成「文件拷贝」问题。
2. **双端帧锁（关键剧情镜）**：同时锁定尾帧，官方实测尾帧 PSNR 31–33 dB，视觉上就是目标图。
3. **交叉淡化兜底**：拼接处 0.3 秒淡化，掩盖 1–2 帧漂移。

## 画幅

竖屏（默认，1080×1920）和横屏（1920×1080）**各自出关键帧**，构图不同，不靠后期裁切。横屏能力已具备，按需切换。

## 依赖

- ComfyUI（本机已有）：FLUX.1-dev 出图、Wan2.2 TI2V-5B 出视频
- 本地 LLM（LM Studio）：剧本与分镜
- ffmpeg：拼接、字幕、混音、缩放

## 已知限制

- 视频生成是重计算。本机 ComfyUI/MPS 上单镜 4 步约 6–13 分钟，一集 60 秒（15 镜）需要数小时。MLX 引擎（`ltx-2-mlx`）下载完成后可显著提速，并支持首尾帧双控。
- FLUX.1-dev 权重为非商用授权。商用请切换出图后端到 Apache-2.0 的 Z-Image / Qwen-Image。
- 角色一致性依赖资产锚点 + 连续性锁 + 参考图，复用同一套资产时稳定；跨集复用需要重新确认锚点。

## 目录

所有内容在 `文稿/AI 漫剧`：`skills/`（角色能力）、`prompts/`、`engine/`（Python）、`workflows/`、`projects/`（每集一个目录）、`output/vertical` 与 `output/horizontal`（成片）。

---

能力来源说明：角色能力借鉴了 [shuohao-skills](https://github.com/eternityspring/shuohao-skills)（Apache-2.0）、[drama-skills](https://github.com/zenstory-ai/drama-skills)（MIT）、[ai-video-producer-skill](https://github.com/zysilm/ai-video-producer-skill)（MIT）与 [yuanjing-storyforge](https://github.com/263311487-ux/yuanjing-storyforge)（Apache-2.0）；流水线胶水为独立实现。
