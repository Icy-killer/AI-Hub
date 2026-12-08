# 提示词库

这里是**提示词片段的单一真源**。引擎（`engine/manju/config.py`）从
`style/realistic.md` 与 `style/negative.md` 读取，其余片段供人工组合与复用。

| 文件 | 用途 | 被谁使用 |
|---|---|---|
| `style/realistic.md` | 写实技术风格短语 | 引擎自动追加到每张出图提示词 |
| `style/negative.md` | 统一负向词 | 引擎自动使用 |
| `character/anchor.md` | 角色锚点模板 | `images.py` 的 `character_anchor()` |
| `scene/environment.md` | 场景空景模板 | `images.py` 的 `scene_bg()` |
| `prop/object.md` | 道具图模板 | `images.py` 的 `prop_sheet()` |
| `video/motion.md` | 运动词库与写法 | 提示词工程师 agent 参考 |
| `video/aspect.md` | 横竖屏构图追加词 | `images.py` 的 `keyframe()` |
| `script/timing.md` | 时长换算规则 | 编剧/导演 agent 参考 |
| `storyboard/` | 分镜字段说明 | 分镜 agent 参考 |
