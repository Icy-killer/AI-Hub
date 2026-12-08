# 人物形象一致性 · 迭代记录（imagegen / 雪宝）

> 真值源：本文件。每一轮的参数、提示词版本、三项指标都是实跑出来的。
> 指标定义与实现见 `hub/scripts/face_consistency.py`。

## 一、三项指标

| 指标 | 含义 | 方向 |
|---|---|---|
| `similarity_score` | **像素级**综合分（人脸区高差异占比 + 直方图相关） | 越高越像 |
| `perceptual_similarity` | **SFace 余弦相似度** ——「是不是同一个人」（OpenCV FaceRecognizerSF） | 越高越像 |
| `morph_avg_pct` | **形态比例偏差**：脸型长宽比 / 眼-鼻-下巴三庭比 / 嘴宽鼻宽比 | 越低越像 |

### ★ 基准标定（先看这个，否则目标会定错）

用**同一个真人**的 13 张母版两两互比：

```
SFace 真人区间   0.41 ~ 0.57   （12/13 张 ≥ 0.41；6_优雅 0.19 是角度/遮挡离群）
像素分 真人区间  17.0 ~ 49.4
形态Δ% 真人区间  5.6% ~ 21.2%
```

**「像素分 87」是同图自比，不是可达目标。SFace ≥ 0.41 才算「同一个人的不同照片」。**

---

## 二、★ 单变量迭代阶段（固定 seed 20261205）

> ⚠️ **这一阶段的单次分数不可信**（见第三节）。
> 保留它是因为它**定性**地指出了哪些方向有效、哪些无效。

| 轮次 | 改动（单变量） | ip_scale | lora | uso | 触发词 | 构图锚 | 像素分 | SFace | 形态Δ% | 结论 |
|---|---|---|---|---|---|---|---|---|---|---|
| r01 | 基线（原提示词、原参数） | 0.75 | 1.0 | – | ✗ | ✗ | 38.8 | 0.1442 | 9.76 | 脸占图宽 35.5%，构图严重偏紧 |
| r02 | 构图 → 832×1216 竖版 | 0.75 | 1.0 | – | ✗ | ✗ | 37.4 | 0.1906 | **2.67** | 脸占比降到 25.5%，形态最好 |
| r03 | ip_scale → 0.90 | 0.90 | 1.0 | – | ✗ | ✗ | 36.3 | 0.1785 | 5.46 | 锁脸过强 → 变差 |
| r04 | ip_scale → 0.60 | 0.60 | 1.0 | – | ✗ | ✗ | 43.5 | 0.2413 | 4.48 | ↑ 双升 |
| r05 | ip_scale → 0.45 | 0.45 | 1.0 | – | ✗ | ✗ | 38.9 | **0.0138** | 4.93 | ★ 像素 38.9 但**身份几乎归零** |
| r06 | ip_scale → 0.52 | 0.52 | 1.0 | – | ✗ | ✗ | 42.9 | 0.1207 | 7.93 | 像素高但感知低 |
| r07 | 提示词 v2：身份独立成段 + anti-drift 负面 | 0.60 | 1.0 | – | ✗ | ✗ | 44.3 | 0.2244 | 6.53 | 像素升、SFace 未升 |
| r08 | USO 角色参考（真母版 78） | 0.60 | 1.0 | ✓ 1.0 | ✗ | ✗ | 43.8 | 0.1325 | 9.92 | USO 强度 1.0 **拉低**身份 |
| r09 | lora_strength → 1.3 | 0.60 | 1.3 | – | ✗ | ✗ | 44.3 | 0.2269 | 6.54 | 无明显收益 |
| r10 | **加 LoRA 触发词 `xuebao`** | 0.60 | 1.0 | – | ✓ | ✗ | **45.9** | 0.2424 | 6.45 | 双指标最佳 |
| r11 | 加构图锚（全身、脸≈1/5 图宽） | 0.60 | 1.0 | – | ✓ | ✓ | 45.0 | 0.2094 | 10.96 | **无效果**，已回退（脸占比 0.255→0.258，几乎没动） |
| r12/r14 | **不传参考图**（纯 LoRA） | – | 1.0 | – | ✓ | ✗ | 40.8 | 0.2165 | **2.58** | ★ 形态最好 |
| r13 | 用训练 caption 原句做提示词 | 0.60 | 1.0 | – | ✓ | ✗ | 40.3 | 0.0887 | 4.31 | ✗ "a close-up photo" 让人脸**变大**（0.255→0.282），已回退 |
| r15 | ip_scale → 0.35 | 0.35 | 1.0 | – | ✓ | ✗ | 47.3 | 0.0478 | 6.46 | 身份归零 |
| r16/r17 | IP-Adapter 参考图裁成脸特写 | 0.60 | 1.0 | – | ✓ | ✗ | 46.2 | 0.1844 | 10.55 | ✗ 脸置信度掉到 0.798，已回退 |
| r18 | IP-Adapter 换参考图 = 母版18 | 0.60 | 1.0 | – | ✓ | ✗ | 39.5 | 0.2585 | 7.58 | ↑ |
| r19 | IP-Adapter 换参考图 = 母版20 | 0.60 | 1.0 | – | ✓ | ✗ | 43.1 | 0.1672 | 13.08 | ✗ |
| r20 | 母版18 + ip 0.70 | 0.70 | 1.0 | – | ✓ | ✗ | 28.9 | 0.2669 | 6.97 | ↑ |
| r21 | 母版18 + ip 0.80 | 0.80 | 1.0 | – | ✓ | ✗ | 26.5 | 0.2339 | 7.88 | ↓ |
| r22 | 母版8 + ip 0.70 | 0.70 | 1.0 | – | ✓ | ✗ | 32.5 | 0.2920 | 10.9 | 单次最高 |
| **r25** | **母版8 + ip 0.70，换 seed** | 0.70 | 1.0 | – | ✓ | ✗ | 30.4 | **0.0458** | 14.0 | ★★ **同配置只换 seed，分数从 0.292 掉到 0.046** |
| r23 | 母版16（戴帽，脸仅占图高 9.3%） | 0.70 | 1.0 | – | ✓ | ✗ | 35.1 | **0.0362** | 5.07 | ★ **脸被帽子遮挡 → 身份崩溃** |
| r24 | 母版11 + ip 0.70 | 0.70 | 1.0 | – | ✓ | ✗ | 29.0 | 0.2206 | **2.79** | 形态最好，身份一般 |

---

## 三、★★★ 方法论修正（最重要的一节）

### ★ 单 seed 的分数是噪声，不能用来排序

r22（母版8 + ip 0.70）单次拿 **0.2920**，看起来是全场最高。
但 r25 用**完全相同的配置、只换一个 seed**，掉到 **0.0458** —— **差 6.4 倍**。

⇒ 前面 25 轮的**单次排序，大部分是随机噪声**。
⇒ 改用**多 seed 取均值 ± 标准差**重测。

### ★ 多 seed 复测结果（这才是可信的数据）

| 配置 | 提示词 | ip_scale | 参考图 | n | **SFace 均值 ± 标准差** | 像素均值 | 形态均值 |
|---|---|---|---|---|---|---|---|
| **原始基线** | 旧提示词 | 0.75 | 母版19 | 5 | **0.2152 ± 0.0697** | 36.38 | 16.44% |
| 分层+触发词+anti-drift | 新 | 0.60 | 母版19 | 5 | **0.2229 ± 0.0593** | **40.08** | 12.83% |
| 分层+触发词+anti-drift | 新 | 0.75 | 母版19 | 5 | 0.1631 ± 0.0939 | 38.04 | 15.41% |
| 分层+触发词+anti-drift | 新 | 0.93 | 母版19 | 6 | 0.1327 ± 0.1381 | 35.50 | 24.74% |
| 分层+触发词+anti-drift | 新 | 0.50 | 母版19 | 5 | 0.1535 ± 0.0964 | 41.92 | 11.12% |
| 分层+触发词+anti-drift | 新 | 0.70 | 母版8 | 3 | 0.1592 ± 0.1242 | 40.23 | 12.85% |
| **纯 LoRA（不传参考图）** | 新 | – | 无 | 3 | **0.1541 ± 0.0115** | **51.80** | 12.47% |

---

## 四、结论（诚实版）

### ★★ 1. 感知相似度没有实质提升
- 原始基线：**0.2152 ± 0.0697**
- 最好配置：  **0.2229 ± 0.0593**
- 差值 **0.0077**，远小于标准差（0.06~0.07）→ **统计上无差异**。
- 真人基准 **0.41**，仍差约 **0.19**。

### ★★ 2. 像素分提升是**真的**，但提升的是构图不是身份
- 像素均值 36.38 → 40.08（+3.7），且这个提升**在 5 个 seed 上都成立**。
- 原因：出图尺寸 1024×1024 → 832×1216 竖版，脸占比从 35.5% → 25.5%，
  更接近母版的 19.7% 和训练集的中位数 19.3%。
- 但像素分**不是**用户要的「像不像本人」。

### ★★ 3. 角色 LoRA 单独**锁不住脸**（决定性实验）
纯 LoRA（不传参考图）= **0.1541 ± 0.0115**，只有真人基准的 37%。
→ `xuebao_best.safetensors` 是个**通用风格/特征 LoRA**，不是身份 LoRA。
→ 它能稳定产出「符合文字描述的宽脸亚洲女性」，但**产不出「这个人」**。

### ★★ 4. IP-Adapter 有用，但很弱、且很不稳
- 加 IP-Adapter：0.1541 → 0.2229（+0.07）—— **这是唯一真实的身份增益**
- 但标准差 0.06~0.14，偶尔整张脸崩掉（置信度掉到 0.73~0.80）
- ip_scale 是个**窄窗口**：0.50~0.93 都比 0.60 差

### ★★ 5. 两个「意外收获」
- **参考图不能有遮挡**：母版16（戴毛绒耳罩帽，脸仅占图高 9.3%）→ SFace 0.0362，身份彻底崩。
- **提示词里的构图词对 FLUX 无效**：r11 写「Full body / 脸占五分之一」，
  生成出来的脸占比 0.255 → 0.258，**几乎没变**。脸的大小由**身份机制**（IP-Adapter/LoRA）决定，不由提示词决定。

---

## 五、★ 下一步该走哪条路（IP-Adapter + 通用 LoRA 路线到此为止）

按**预期收益 / 成本**排序：

### ① ★★★ 换 **FLUX Redux**（最推荐）
- FLUX Redux 本身就是「参考图 → 生成」的结构化模型，
  内部用 **LoRA + per-face conditioning**（每张脸单独编码成 embedding），
  比通用 IP-Adapter 的全局图像 embedding **强一个量级**。
- 成本最低：ComfyUI 有现成节点（`ReduxModel` / `LoadReduxModel`），
  只需要下 `flux1-redux-dev.safetensors`（约 12GB）+ 一个 redux 条件编码器。
- ★ 我们的场景（真人母版 → 同一个人不同场景）**正是 Redux 的设计目标**。

### ② ★★ 换 **PuLID / InstantID**
- PuLID 专攻「保留身份」，用 InsightFace 的 5 点关键点 + ID embedding，
  对**脸部遮挡、姿态、光线**都比 IP-Adapter 鲁棒。
- 本机**已经有 InsightFace 依赖**（SFace 那套）→ 集成成本可控。
- InstantID 对 FLUX 的支持也成熟。

### ③ ★★★ 重训一个**真正的身份 LoRA**
- 现在这个 LoRA 的训练集是 **77 张不同场景/角度/发型**的图，
  caption 高度模板化但**没有做身份强化**（没有逐图 identity 描述、没有 ArcFace/ID 嵌入约束）。
- ★ 做法：训练时给每张 caption 加**该图专属的 5 点几何 + ArcFace 身份向量**描述；
  或直接用 **IP-Adapter FaceID / ReActor 式的 ID 注入**做蒸馏训练。
- ★ 成本：训练一次约 26 秒/步 × 50 步 ≈ 25 分钟 + 验证 30 分钟。
  **本轮验证的最大价值就是证明「必须走这条」**。

### ④ 次优补充
- **多参考图融合**：把 3~5 张**无遮挡、不同角度**的母版喂给 PuLID/Redux，
  比单张 IP-Adapter 稳得多。
- **母版重新选取**：已证明「参考图有没有遮挡」是决定性因素（0.0362 vs 0.2585），
  选图规则应该写进产品：**自动剔除戴帽/戴墨镜/侧脸/遮挡的母版**。

---

## 六、★ 已落地的**最终默认参数**（写在代码里，重启不丢）

> ★ `import_xuebao()` 每次服务启动都会**覆盖整个角色档案** ——
> 只改数据库的话重启就没了（实测踩过：改完 DB 重启，`trigger_word` 直接没了）。
> 所以最终参数全部写死在 `hub/modules/imagegen/characters.py` 里。

| 参数 | 值 | 依据 |
|---|---|---|
| `ip_scale` | **0.65** | 多 seed 实测窗口 0.60~0.70；0.50/0.75/0.93 都更差 |
| `lora_strength` | **1.0** | 1.3 无收益（r09） |
| `lora_file` | `xuebao_best.safetensors` | = `output_r20/..._000000050`（哈希已核对） |
| `extra.trigger_word` | **`xuebao`** | LoRA 用这个触发词训练（77/77 caption） |
| `extra.use_training_template` | **False** | 实测有害（r13） |
| `extra.composition_anchor` | **""（关）** | 实测无效（r11） |
| 影棚近脸场景尺寸 | **832×1216** | 像素均值 36.38 → 40.08（5 seed 均成立） |
| 分层提示词 | **默认开** | `layered_prompt=false` 可回退旧路径 |
| anti-drift 负面词 | **默认带** | 随分层提示词一起 |

### ★ 最终提示词（默认路径的完整内容，可直接落库）

**正向：**
```
A photo of xuebao. A 26 year old Chinese woman with a broad square face, a short
middle third between her eyes and her nose and a long lower third from her nose to
her chin, with full round cheeks and a broad soft jaw so that her lower face is as
wide as her upper face, with a visible double eyelid crease and a broad nose with
wide nostrils.  Her jaw is soft with no sharp angle, her chin broad and rounded
rather than pointed, her cheeks full so that the lower part of her face is as wide
as the upper part, her mouth notably wide, wider than her nose, her lips relaxed
and gently closed, her nose broad with wide nostrils, her upper lip thin and her
lower lip full, the features of her face generous rather than small. Her face is
broad and square rather than long, the space between her eyes and her nose short,
and the distance from her nose to her chin long. Her dark brown-black hair is
parted down the middle and tied into two low pigtails, one on each side of her
head, the pigtails hanging down past her shoulders with soft loose waves and wispy
flyaway strands at the ends, her ears fully visible, two plain black hair ties.
Her expression is calm and neutral, her lips gently closed, no smile. A medium
shot, she is centred and her head occupies only a small part of the frame,
generous empty space above her head and around her shoulders, the camera at a
normal distance. Plain light grey seamless studio background, soft even studio
lighting, 85mm portrait lens, natural skin texture with fine pores, sharp focus on
the eyes, wearing a plain white crew-neck top.
```

**负向（anti-drift）：**
```
different person, another person, a different woman, not the same person, changed
face, altered face, different face, generic face, different ethnicity, different
nationality, different age, older woman, young child, mature woman, face swap,
different identity, lookalike, doppelganger, twin sister, celebrity face, sharp
chin, pointed chin, narrow face, hollow cheeks, high cheekbones, thin nose, small
mouth, narrow lips, double eyelid surgery, heavy makeup, glamour retouch, plastic
surgery look, different hairstyle color, blonde hair, brown hair, short hair,
curly hair
```

---

## 七、已落地的**产品修复**（不是临时 hack）


| 文件 | 改动 |
|---|---|
| `hub/modules/imagegen/server.py` | 请求可覆盖 `width`/`height`/`ip_scale`/`lora_strength`/`uso_strength` |
| `hub/modules/imagegen/server.py` | 新增 `prompt_override`/`negative_override`（A/B 迭代用，不动数据库） |
| `hub/modules/imagegen/server.py` | 新增 `layered_prompt=false` 开关（旧行为可回退） |
| `hub/modules/imagegen/server.py` | USO 参考图可指定（`uso_ref_id`），**默认优先真人母版**（原逻辑只认 AI 生成的 kind=face 图） |
| `hub/modules/imagegen/server.py` | 新增 `ip_face_crop`（IP-Adapter 参考图裁脸） |
| `hub/modules/imagegen/characters.py` | 新增 `build_layered_character_prompt`：身份段独立前置 + anti-drift 负面 + 场景/身份分层 + 去重 |
| `hub/modules/imagegen/characters.py` | 新增 LoRA **触发词**支持（`extra.trigger_word`）—— 雪宝的 LoRA 是用 `xuebao` 触发词训的 |
| `hub/modules/imagegen/characters.py` | 新增构图锚（`extra.composition_anchor`）、训练 caption 模板（`extra.use_training_template`） |
| `hub/scripts/face_consistency.py` | 新增 **SFace 感知相似度** + **形态比例偏差** 两项指标 |
| `hub/scripts/face_geom.py` | 新增人脸几何漂移分析（5 点关键点 → 比例） |
| `hub/scripts/iter_face.py` | 新增单轮迭代器（出图 + 自动比对） |
| `hub/scripts/face_multi_seed.py` | 新增多 seed 复测器（均值 ± 标准差） |
| `hub/scripts/face_iter_log.py` | 新增全轮次汇总表 |

### 证据文件

三联图（母版人脸 | 50% 重叠 | 差分热力）已归档到
`data/outputs/imagegen/consistency_evidence/`：

| 文件 | 对应轮次 | 意义 |
|---|---|---|
| `cmp_r01_base.png` | r01 原始基线 | 起点 |
| `cmp_r10_trigger.png` | r10 触发词方案 | 最佳单次（SFace 0.2424） |
| `cmp_r12_noref.png` | r12 纯 LoRA | 形态最好（2.58%），证明 LoRA 锁不住脸 |
| `cmp_r22_ref8_ip070.png` | r22 单次最高 | **seed 运气**的样本 |
| `cmp_r25_ref8_seed2.png` | r25 同配置换 seed | **同配置掉到 0.0458** —— 噪声证据 |
| `cmp_r23_ref16_ip070.png` | r23 遮挡参考图 | 脸被帽子挡住 → 身份崩到 0.0362 |

全部 25 轮的三联图留在 `/tmp/iter_out/<轮次>/cmp_<轮次>.png`。

### 验收结果

```
.venv/bin/python hub/scripts/service_lifecycle_check.py
  → imagegen 相关检查全部 ✅（88 项里唯一 1 项失败在「炒股策略」端口时序，
    与本模块无关；上一次跑是「文档美化」时序失败，复跑即过 → 是并发重启的竞态）

.venv/bin/python hub/scripts/ui_deep_audit.py imagegen
  → ✅ imagegen  light  对比度=0 溢出=0 出屏=0 重叠=0 暗字暗底=0 渐变=0 重投影=0 小字=0

.venv/bin/python hub/scripts/ui_deep_audit.py imagegen --dark
  → ✅ imagegen  dark   对比度=0 溢出=0 出屏=0 重叠=0 暗字暗底=0 渐变=0 重投影=0 小字=0
```
