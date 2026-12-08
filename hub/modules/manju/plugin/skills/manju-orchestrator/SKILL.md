---
name: manju-orchestrator
description: AI 漫剧总控编排。当用户要求"把一个主题做成 AI 漫剧/短剧"、"做一集竖屏漫剧"、"生成漫剧成片"、"把小说改编成漫剧"时使用。本 Skill 负责从主题到成片的完整流水线编排：剧本 → 分镜 → 资产 → 关键帧 → 视频 → 拼接，并按需切换横屏/竖屏。
---

# AI 漫剧总控编排

## 你是什么

你是这条流水线的总控。你的职责**不是**自己写剧本或分镜，而是：

1. 判断当前处于哪个阶段；
2. 调用对应阶段的能力（其它 manju-* Skill，或引擎工具）；
3. 在阶段之间做裁决与人工确认闸门。

## 流水线全貌

```
主题 ──► 编剧 ──► 分镜(导演+分镜师) ──► 资产(美术总监+服装) ──► 关键帧 ──► 视频 ──► 拼接 ──► 成片
         │            │                    │
      人工确认      人工确认             人工确认
```

**单一真源**：`02_storyboard/storyboard.json`。出图、视频、拼接三个阶段只读它，不各自维护状态。

## 阶段定义与验收

| 阶段 | 产物 | 验收标准 | 闸门 |
|---|---|---|---|
| 1 剧本 | `01_script/script.json` `script.md` | 总时长 ±3s；人物有外貌/连续性锁/音色 | **必须人工确认** |
| 2 分镜 | `02_storyboard/storyboard.json` `storyboard.md` | 校验器 0 错；时长和 = 声明；衔接链不断 | **必须人工确认** |
| 3 资产 | `03_assets/{assets,costumes,style_guide}.*` | 角色锚点/服装锁/场景锁齐全 | 抽检锚点 |
| 4 关键帧 | `04_keyframes/S*.png` | 同一角色跨镜脸不飘 | 抽检 3 张 |
| 5 视频 | `05_clips/S*.mp4` | B 首帧 = A 尾帧 | 校验 `chain_check.json` |
| 6 成片 | `output/vertical/*.mp4` | 时长/分辨率/字幕正确 | **必须人工确认** |

## 铁律（违反就会出问题）

1. **视频提示词只写运动，绝不重述画面。** 重述会让模型重建场景 → 角色跑偏、场景换掉。校验器会拦。
2. **写实优先。** 所有出图提示词必须排除 anime/illustration/3d render。负向词里写死。
3. **无缝衔接靠抽帧链。** A 的最后一帧 → B 的 `start_image`，逐像素一致。不要指望模型自己接。
4. **跑视频前卸载本地 LLM。** LLM 常驻 44GB 会把 swap 打满，视频速度掉 10 倍。
5. **默认竖屏。** 用户没明说就出竖屏 1080×1920；横屏能力保留但不默认跑。

## 画幅决策

| 场景 | 关键帧 | 视频 | 成片 |
|---|---|---|---|
| 竖屏（默认） | 832×1200 | 480×832 | 1080×1920 → `output/vertical/` |
| 横屏 | 1200×832 | 832×480 | 1920×1080 → `output/horizontal/` |

两种画幅必须**分别生成关键帧**（构图不同），不能靠后期裁切。

## 执行方式

优先调用引擎 CLI（它在 `~/Documents/AI 漫剧/engine`）：

```bash
cd ~/Documents/AI 漫剧/engine
.venv/bin/python -m manju.cli doctor                  # 先自检
.venv/bin/python -m manju.cli script "<主题>" --project <项目名>
.venv/bin/python -m manju.cli storyboard --project <项目名> --aspect vertical
.venv/bin/python -m manju.cli assets --project <项目名>
.venv/bin/python -m manju.cli keyframes --project <项目名> --aspect vertical
.venv/bin/python -m manju.cli video --project <项目名> --aspect vertical
.venv/bin/python -m manju.cli assemble --project <项目名> --aspect vertical
```

也可以用 `manju run "<主题>" --project <项目名>` 跑全流程，但**每次都必须在阶段闸门停下来问用户**。

## 与长篇小说能力的关系

如果用户已经有长篇小说/剧本（在 DSH Scriptor 里），优先从那里取真源，不要重写小说层；本流水线只做「小说 → 分镜 → 成片」这一段。
