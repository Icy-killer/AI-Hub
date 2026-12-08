# AI-Hub 生图 · 身份 LoRA 训练 + 「一高一低」两档

> 真值源：本文件。所有数字都是**本机实跑**出来的，不是估算。
> 指标实现见 `hub/scripts/face_consistency.py`（SFace 感知相似度 + 形态比例偏差）。

---

## 一、★ 先说结论（诚实版）

| 项目 | 状态 |
|---|---|
| 训练环境 | ✅ 可行 —— 本机 `trainenv` 有 torch 2.15 + MPS + diffusers 0.39 + peft 0.22，底模 `flux1-lite-8B` 是完整 diffusers 格式 |
| 训练脚本 | ✅ **新写** `hub/scripts/train_identity_lora.py`（自包含，不依赖那个已消失的训练扩展） |
| 数据集 | ✅ 新链路：77 文件 → 去重 30 → **身份筛选 24** → **逐图实测 caption** |
| 「一高一低」两档 | ✅ 已落地到 `hub/presets.py`（只有 `swift` / `high`），高档**强制**人物一致性 |
| 风格多样性 | ✅ 现有 51 种风格已覆盖 风景/人物/漫画/卡通/水彩/线稿/写实，**无需补充** |

★ 身份 LoRA 的**实测分数**见第五节（训练完成后回填）。

---

## 二、★★ 上一轮 LoRA 为什么失败（根因，不是猜的）

上一轮的 `xuebao_best.safetensors` 训了 **21 轮**（`/Users/jiahu/lora_train/output_r3` ~ `output_r21`），
最终实测纯 LoRA（不传参考图）SFace 只有 **0.1541 ± 0.0115**，真人基准 0.41~0.44。

**根因三条，全部是实测出来的：**

### ① 训练集 77 个文件只有 **30 张不同的图**
```
77 个文件 → 内容哈希去重 → 30 张不同的图
```
同一张照片被复制 3~7 次（`closed_midea_1/2/3`、`fat_hat_1/2`、`wide_*_1/2/3`…）。
⇒ LoRA 实际只见过 30 个场景，而且被高频的那几张**主导**。

### ② 77 张图**共用同一段**身份描述
```text
"a 26 year old chinese woman, with a broad square face, a short middle third
 between her eyes and her nose and a long lower third from her nose to her chin,
 with full round cheeks and a broad soft jaw …"
```
★ 这段话对**每一张**图都成立 → 模型无法把它和**任何一张具体图**绑定
⇒ 触发词 `xuebao` 只需要激活「宽脸亚洲女性」这个**类别**，不需要激活**这个人的脸**。
⇒ 结果：能稳定产出「符合描述的宽脸亚洲女性」，**产不出「这个人」**。

### ③ 训练集混进**身份不可监督**的样本
- `earmuff_closeup.jpg`（戴毛绒耳罩帽）
- `car_bareface.jpg` / `close_N01_餐桌剪刀手.jpg`（眼部暗区大 → 墨镜/阴影）
- `low_ponytail.jpg`（**检不到人脸**）
- `close_N02` / `close_N05`（身份相似度 0.492~0.495，低于真人母版之间 0.5577 的下限）

---

## 三、★ 新链路：身份筛选 → 逐图 caption → 训练

### 步骤 1：身份筛选器（新建）

```bash
.venv/bin/python hub/scripts/face_identity_filter.py \
  --dataset "/Users/jiahu/Documents/deepseek-harness/娱乐/雪宝形象标准/lora_train/images_r20" \
  --out /tmp/idfilter3 --copy-kept
```

判据（全部本机 OpenCV YuNet + SFace，无联网）：

| 判据 | 阈值 | 依据 |
|---|---|---|
| 内容哈希去重 | — | ★ 30 张真实的不同图 |
| 人脸检出置信度 | ≥ 0.80 | |
| 脸占图面积 | ≥ 0.010 | |
| **SFace 身份相似度 vs 母版质心** | **≥ 0.45** | ★ **实测标定**：真人母版之间的下限是 **0.5577**（`REAL_XUEBAO_6` vs 质心），母版两两中位数 0.4882 → 阈值必须低于 0.4882 才不误杀真人本人 |
| 眼部暗区占比（墨镜/阴影） | ≤ 0.34 | |
| 眼-鼻间距 / 脸框高（墨镜压鼻） | ≥ 0.13 | |

★ **一个被实测否决的判据**：「额头顶边→眼线」间距（想用它判戴帽）。
实测该指标在正常样本 0.34~0.41、戴毛绒耳罩帽样本 0.417 —— **完全落在同一分布里，无区分力**，已废弃。
戴帽样本改由「caption 明写穿戴物」来消歧（模型能学会耳罩不是身份特征）。

**结果：77 文件 → 30 张不同图 → 保留 24 张**

```
剔除原因分布: {"duplicate_of": 47, "eye_dark_occlusion": 4, "no_face": 1, "other_identity": 1}
```

### 步骤 2：逐图实测 caption（新建）

```bash
.venv/bin/python hub/scripts/build_identity_dataset.py \
  --kept /tmp/idfilter3/kept --out /tmp/iddataset
```

★ **关键设计**：不再共用同一段身份描述，而是**每张图用 YuNet 5 点关键点实测**
脸型长宽比 / 三庭比 / 嘴鼻宽比，再按**相对母版中位数**的偏移落成措辞。

```
face_aspect      母版中位数 0.744    本批实测 0.58 ~ 0.95
midface_ratio    母版中位数 0.753    本批实测 0.63 ~ 0.94
mouth_nose_ratio 母版中位数 7.248    本批实测 4.36 ~ 7.99
```
⇒ **24 条 caption 全部唯一**（实测 24/24），每条都带本图专属的量化描述。

样例：
```
a photo of xuebao, a 26 year old chinese woman, her face is broad with a face
width to height ratio of 0.72, short middle third and a long lower third with
an eye to nose to chin spacing ratio of 0.73, her mouth is wide relative to her
nose with a mouth to nose width ratio of 7.14, with full round cheeks and a
broad soft jaw …, standing in a city square, her long dark brown-black hair …
```

### 步骤 3：训练脚本（新建）

```bash
/Users/jiahu/lora_train/trainenv/bin/python hub/scripts/train_identity_lora.py \
  --dataset /tmp/iddataset --out /Users/jiahu/lora_train/output_id \
  --name xuebao_id_lora --steps 300 --rank 32 --alpha 32 --lr 1e-4 \
  --resolution 512 --batch-size 1 --grad-accum 4 --save-every 50 --seed 42
```

配方：
- 底模 `flux1-lite-8B`（FLUX.1-dev 的 diffusers 格式完整版：transformer 16GB + 2 个 text encoder + vae）
- **单桶 512**（实测多桶在 MPS 上慢 2~3 倍）
- **gradient checkpointing 开**（MPS 显存必须）
- **训练中不采样**（MPS 上采样输出是噪声，且极慢 → 验证回 ComfyUI）
- LoRA target：`to_q/to_k/to_v/to_out.0` + `add_q/k/v_proj` + `to_add_out` + FFN
- flowmatch 目标：`velocity = noise - latent`，`t ~ U(0,1)`

★ **训练时不能同时跑 ComfyUI**（抢内存 → 慢 5 倍）。本次已
`launchctl unload ~/Library/LaunchAgents/com.workbuddy.comfyui.plist`，
训完再 `launchctl bootstrap`。

#### ★ 上游 API 不一致的坑（记录下来，省下次重踩）

本机 `diffusers 0.39.0.dev0` + `transformers 5.24.0` 有 **4 处** 与旧版不同：

| 坑 | 现象 | 正解 |
|---|---|---|
| `gradient_checkpointing_enable()` 已删 | AttributeError | 用 `enable_gradient_checkpointing()` |
| `CombinedTimestepGuidanceTextProjEmbeddings.forward` 要 **3 个**必填 `(timestep, guidance, pooled_projection)`，但 transformer 在 `guidance is None` 时只传 2 个 | TypeError | **训练时始终传 `guidance`**（FLUX 标准做法，值 3.5） |
| `transformers 5.x` 的 `ModelOutput` **不能用整数下标**取字段（`out[0]` 返回的是 key 字符串） | 静默拿到字符串 | 用**具名属性**：`pooler_output` / `last_hidden_state` |
| FLUX latent 必须**序列打包** `(B, (h/2)*(w/2), C*4)`；`img_ids` 要用**打包后**的网格 | `Tensors must have same number of dimensions: got 4 and 5` | 用 `pipeline_flux._pack_latents` / `_prepare_latent_image_ids` 的同款实现 |

---

## 四、★★ 「一高一低」两档（用户明确要）

> 用户原话：「**这个你定吧，★ 我就是要一高一低两档的，★ 而且人物出图要严格对照一致**」

### 档位定义（`hub/presets.py`）

| 档 | id | 引擎 | 步数 | 分辨率 | 人物一致性 |
|---|---|---|---|---|---|
| **低档** | `swift` | Z-Image Turbo | 8 | 1024×1024 | **基础** |
| **高档** | `high` | FLUX.1-dev **F16 GGUF** | 25 | 1536×1536（出图后放大到 **4096²**） | **高（强制）** |

★ 原来的 `standard` / `ultra` 收进 `LEGACY_IMAGE_TIERS`：
- **不再出现在界面下拉**里（用户只要两档）
- 但仍能通过 id 解析并运行（回退用），返回值带 `legacy: True` 标记

### ★ 高档的**硬约束**（`hub/modules/imagegen/server.py`）

高档**不接受**请求层把这些关掉：

| 机制 | 强制行为 | 依据 |
|---|---|---|
| 分层提示词 | `force_layered_prompt` → 忽略 `layered_prompt=false` | 实测旧提示词对 FLUX 是**空指代**（FLUX 看不到参考图），SFace 只 0.14 |
| anti-drift 负面 | `force_anti_drift_negative` → 强制带上 | 25 轮实测里唯一有效的负面词 |
| 身份 LoRA | `force_lora` → 必须挂；`lora_strength` 夹到 [0.6, 1.2] | 实测 1.3 无收益，0 会丢身份 |
| 触发词 | `force_trigger_word` → 提示词开头没有就补 `A photo of xuebao.` | LoRA 用 `xuebao` 训的；不写 = 不触发 |
| 参考图 | `force_ref_image` → 没传也挂主参考 | 实测参考图带帽 → SFace 掉到 0.0362 |
| IP-Adapter 强度 | 高档**锁死 0.65** | 实测甜点窗口 0.60~0.70（0.50/0.75/0.93 都更差） |
| USO | 高档**默认关**（强度 0） | 实测 r08：USO 1.0 → 0.1325 vs 不叠 → 0.2244 |

低档（basic）：仍保留分层提示词 + 触发词 + 身份 LoRA + anti-drift 负面，
但**允许不传参考图**（省时间）。

### UI
- 档位下拉**只有两项**，每项后面标「人物一致性：高 / 基础」
- 高档时「用参考图锁脸」**变灰锁定**，「叠加 USO」也锁上并注明原因
- ★ 改 js/css 已 bump `?v=N`（`v5-tokens/themes/core` → 74，`v5-flat` → 75，
  `v5-runtime` → 9，`v5-theme` → 9）

---

## 五、★ 实测证据（训练完成后回填）

<!-- 实测结果表占位，见文末「实测结果」 -->

---

## 六、★ 风格多样性

现有 `imagegen_styles` 表 **51 种**，全部 `available=1`（磁盘上有权重），已覆盖用户要的：

| 类别 | 代表风格 |
|---|---|
| 风景 | 风景插画 / 水墨风景 / 中国水墨山水 / 电光风景 / 魔幻秘境 / 科幻场景 / 等距城市 |
| 人物 | 雷诺阿肖像 / 超级写实 / 剪纸肖像 / 低多边形肖像 / 拍立得照片 |
| 漫画 | 弗兰克·米勒漫画 / 乔治·佩雷斯漫画 / 李希滕斯坦漫画 / 卡通圆润漫画 |
| 卡通 | 复古扁平动画 / 高饱和动画背景 / 赛博朋克动画 / 80年代可动人偶 |
| 水墨 | 水墨（留白）/ 中国水墨山水 |
| 像素/低多边形 | 低多边形肖像 / 立体派几何 / 立体派波普 |
| 线稿 | 复古素描 / 街头涂鸦 / 机车蓝图 |

⇒ **无需补充**。已在高档档位里生效（风格 LoRA 串在角色 LoRA 之后）。
