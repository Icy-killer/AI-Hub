# 03 · 分镜规范与 Schema

`02_storyboard/storyboard.json` 是全流程**唯一真源**。

## 顶层

```jsonc
{
  "project": "试播集01",
  "aspect": "vertical",          // vertical | horizontal
  "total_seconds": 60.0,
  "style_guide": {
    "visual_style": "...", "lighting": "...", "color_palette": "...",
    "lens": "85mm lens", "negative": "..."
  },
  "shots": [ /* 见下 */ ]
}
```

## 镜头字段

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | string | ✅ | `S01` 递增；**全片唯一** |
| `duration_seconds` | number | ✅ | 2~7.5，落地到 4n+1 帧 |
| `shot_size` | enum | ✅ | 远景/全景/中景/近景/特写/大特写 |
| `camera_angle` | enum | — | 平视/俯视/仰视/过肩/主观/俯拍顶视 |
| `camera_move` | enum | — | 固定/推/拉/摇/移/跟/升降/手持跟随 |
| `action` | string | ✅ | 这一镜里发生什么（中文） |
| `dialogue` | array | — | `[{character, line}]`，character 用**角色 id** |
| `characters` | string[] | ✅ | 角色 **id** 列表 |
| `scene_id` | string | ✅ | 场景 id |
| `costume_lock` | string | — | 本镜的服装固定短语（英文） |
| `props` | string[] | — | 道具 id 列表 |
| `image_prompt` | string | ✅ | **英文**，只描述画面 |
| `video_prompt` | string | ✅ | **英文**，只写运动 |
| `negative_prompt` | string | — | 负向词 |
| `continuity_from` | string | ✅ | 上一镜 id；**首镜为空字符串** |
| `is_key_moment` | boolean | — | 关键剧情镜，用首尾帧双控 |

## 校验规则（`engine/manju/validate.py`）

| 规则 | 级别 | 消息 |
|---|---|---|
| 衔接链连续 | 错误 | `Sxx: continuity_from 断链` |
| 镜头 id 唯一 | 错误 | `镜头 id 重复：Sxx` |
| 时长在 2~8 秒 | 错误 | `Sxx: 时长 Xs 超出 2~8s` |
| 角色/场景/道具 id 存在 | 错误 | `Sxx: 未知角色 id 'x'` |
| 提示词非空 | 错误 | `Sxx: image_prompt 为空` |
| 视频提示词未重述画面 | 错误 | `Sxx: video_prompt 疑似重述画面` |
| 台词能装进镜头 | 错误 | `Sxx: 台词 '…' 需 Xs，超出镜头时长 Ys` |
| 总时长 = 各镜之和 | 错误 | `总时长不符：声明 Xs，各镜之和 Ys` |

校验失败时命令返回码为 **2**，产物仍会写出——方便先看再改。

## 名字 → id 归一化

LLM 天然爱写角色**名字**而不是 id。引擎在写盘前自动归一化
（`validate.normalize_ids`），并把改动记录在返回值 `renames` 里。

所以「小陈」会被改成 `char_xiaochen`。这是刻意的：下游按 id 找资产锚点。

## 时长 → 帧数

| 秒 | 帧数（4n+1） | @16fps |
|---|---|---|
| 2.0 | 33 | 2.06 s |
| 3.0 | 49 | 3.06 s |
| 4.0 | 65 | 4.06 s |
| 5.0 | 81 | 5.06 s |
| 7.5 | 121 | 7.56 s |

## 台词时长

中文语速 **4.1 字/秒**（含停顿）。一句 14 字 ≈ 3.4 秒。
校验阈值是「台词需时 ≤ 镜头时长 × 0.92」，留 8% 给换气。
