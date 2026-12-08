#!/usr/bin/env python3
"""★ **身份 LoRA 训练器**（FLUX / diffusers / PEFT / MPS 自包含实现）。

为什么自己写
────────────
上一轮的 LoRA 是在一个「找不到源码的训练扩展」里训的（config 里 job: extension /
process: sd_trainer，但框架本体已从磁盘消失），**无法复现、无法调参**。
本脚本把训练过程完全显式化：
  - 数据集：逐图 caption（由 build_identity_dataset.py 生成）
  - 判据：每个 epoch 结束**在 ComfyUI 出图**（不在训练进程里采样）
    → 因为实测 MPS 上训练进程内采样输出是噪声（bf16 精度问题），不可信

关键配方（对照上一轮失败点）
──────────────────────────
  上一轮失败根因：
    1. 77 个文件只有 30 张不同图（同一张复制 3~7 次）→ 实际只见过 30 个场景
    2. 77 张图**共用同一段**身份描述 → 触发词只需激活「宽脸亚洲女性」类别
    3. 训练集混入戴帽/墨镜/异脸样本 → 身份监督被污染
  这次：
    1. 去重后 24 张，**每张只出现一次**
    2. caption **逐图实测几何**，24 条互不相同
    3. 训练集已按 SFace 身份阈值 + 遮挡检测筛过

MPS 注意事项（实测）
  - 必须关掉训练中采样（采样在 MPS 上是噪声且极慢）
  - 分辨率用单桶 512（多桶会慢 2~3 倍）
  - 训练时**不要同时跑 ComfyUI**（抢内存 → 慢 5 倍）
  - gradient checkpointing 必开

用法：
  /Users/jiahu/lora_train/trainenv/bin/python hub/scripts/train_identity_lora.py \
      --dataset /tmp/iddataset \
      --base /Users/jiahu/lora_train/flux1-lite-8B \
      --out /Users/jiahu/lora_train/output_id \
      --steps 120 --rank 32 --lr 1e-4 --resolution 512
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import shutil
import sys
import time
from pathlib import Path

import torch
from PIL import Image
from torch.utils.data import Dataset

# ---------------------------------------------------------------- 环境

os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
# ★ MPS 上确定性更好，便于复现
os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")

BASE_DEFAULT = "/Users/jiahu/lora_train/flux1-lite-8B"


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _pack_latents(latents: torch.Tensor) -> torch.Tensor:
    """★ FLUX 的 latent **序列打包**（和 pipeline 的 _pack_latents 完全一致）。

    输入 (B, C, h, w) → 输出 (B, (h/2)*(w/2), C*4)
    ★ 不打包的话 transformer 会因为 hidden_states 维度对不上而报
      "Tensors must have same number of dimensions: got 4 and 5"。
    """
    b, c, h, w = latents.shape
    lat = latents.view(b, c, h // 2, 2, w // 2, 2)
    lat = lat.permute(0, 2, 4, 1, 3, 5)
    return lat.reshape(b, (h // 2) * (w // 2), c * 4)


def _prepare_latent_image_ids(h: int, w: int) -> torch.Tensor:
    """★ FLUX 的图像 RoPE 位置 id（(h*w, 3)，第 0 列是 batch 槽位）。

    ★ 注意 pipeline 里传的是 `height//2, width//2`（**已打包**的网格），
      不是 VAE latent 的原始尺寸 —— 差一半会让 img_ids 长度对不上。
    """
    ids = torch.zeros(h, w, 3)
    ids[..., 1] = ids[..., 1] + torch.arange(h)[:, None]
    ids[..., 2] = ids[..., 2] + torch.arange(w)[None, :]
    return ids.reshape(h * w, 3)


# ---------------------------------------------------------------- 数据集


class LoRACaptionDataset(Dataset):
    """图像 + 逐图 caption 的 FLUX LoRA 数据集。

    ★ FLUX 的 bucket 策略：所有图缩放到**同一分辨率**（单桶）。
      实测多桶在 MPS 上慢 2~3 倍，且身份训练不需要分辨率多样性。
    """

    def __init__(self, root: Path, resolution: int = 512,
                 bucket: str = "center"):
        self.root = Path(root)
        self.resolution = resolution
        self.bucket = bucket
        self.items: list[dict] = []
        for p in sorted(self.root.iterdir()):
            if p.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
                continue
            cap = p.with_suffix(".txt")
            if not cap.exists():
                continue
            self.items.append({
                "image": p,
                "caption": cap.read_text(encoding="utf-8").strip(),
            })
        if not self.items:
            raise SystemExit(f"数据集为空: {self.root}")

    def __len__(self) -> int:
        return len(self.items)

    def _crop(self, img: Image.Image) -> Image.Image:
        """缩放到 resolution，保持宽高比，超出部分按 bucket 方式裁。"""
        w, h = img.size
        s = self.resolution / min(w, h)
        nw, nh = max(self.resolution, int(round(w * s))), max(self.resolution, int(round(h * s)))
        img = img.resize((nw, nh), Image.LANCZOS)
        if self.bucket == "center":
            x = (nw - self.resolution) // 2
            y = (nh - self.resolution) // 2
        else:
            x = (nw - self.resolution) // 2
            y = 0
        img = img.crop((x, y, x + self.resolution, y + self.resolution))
        return img

    def __getitem__(self, i: int) -> dict:
        it = self.items[i]
        img = Image.open(it["image"]).convert("RGB")
        img = self._crop(img)
        # ★ FLUX 训练惯例：像素归一到 [-1, 1]
        px = torch.from_numpy(
            __import__("numpy").asarray(img, dtype="float32") / 127.5 - 1.0)
        px = px.permute(2, 0, 1)
        return {"pixel_values": px, "caption": it["caption"], "name": it["image"].name}


# ---------------------------------------------------------------- 主训练


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--base", default=BASE_DEFAULT)
    ap.add_argument("--out", default="/Users/jiahu/lora_train/output_id")
    ap.add_argument("--name", default="xuebao_id_lora")
    ap.add_argument("--steps", type=int, default=120)
    ap.add_argument("--rank", type=int, default=32)
    ap.add_argument("--alpha", type=int, default=32)
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--resolution", type=int, default=512)
    ap.add_argument("--batch-size", type=int, default=1)
    ap.add_argument("--grad-accum", type=int, default=4)
    ap.add_argument("--save-every", type=int, default=30)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--caption-dropout", type=float, default=0.0)
    ap.add_argument("--max-seq-len", type=int, default=256)
    ap.add_argument("--target-modules", default="")
    ap.add_argument("--resume", default="")
    a = ap.parse_args()

    random.seed(a.seed)
    torch.manual_seed(a.seed)

    out_dir = Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    device = "mps" if torch.backends.mps.is_available() else "cpu"
    dtype = torch.bfloat16 if device == "mps" else torch.float32
    log(f"device={device} dtype={dtype} base={a.base}")

    from diffusers import AutoencoderKL, FlowMatchEulerDiscreteScheduler
    from diffusers.models.transformers.transformer_flux import FluxTransformer2DModel
    from peft import LoraConfig, get_peft_model
    from transformers import (AutoTokenizer, CLIPTextModel, T5EncoderModel,
                              T5TokenizerFast)

    # ---- 载入模型
    log("载入 transformer …")
    transformer = FluxTransformer2DModel.from_pretrained(
        a.base, subfolder="transformer", torch_dtype=dtype)
    # ★ diffusers 0.39：只有 enable_gradient_checkpointing()（旧版
    #   gradient_checkpointing_enable() 已移除）。
    #   ★ MPS 上必须开，否则激活显存直接爆。
    transformer.enable_gradient_checkpointing()

    # ★ 目标模块：FLUX 的注意力 + 投影层
    if a.target_modules:
        target = [t.strip() for t in a.target_modules.split(",") if t.strip()]
    else:
        target = ["to_q", "to_k", "to_v", "to_out.0",
                  "add_q_proj", "add_k_proj", "add_v_proj",
                  "to_add_out", "ff.net.0.proj", "ff.net.2"]

    lora_cfg = LoraConfig(
        r=a.rank, lora_alpha=a.alpha, lora_dropout=0.05,
        bias="none", target_modules=target,
        init_lora_weights="gaussian",
    )
    transformer = get_peft_model(transformer, lora_cfg)
    transformer.print_trainable_parameters()
    transformer.to(device)
    # ★ LoRA 参数用 fp32（bf16 下训练会不稳）
    for n, p in transformer.named_parameters():
        if p.requires_grad:
            p.data = p.data.float()

    log("载入 vae / text encoders …")
    vae = AutoencoderKL.from_pretrained(a.base, subfolder="vae", torch_dtype=dtype)
    vae.to(device).eval()
    vae.requires_grad_(False)

    tok = AutoTokenizer.from_pretrained(a.base, subfolder="tokenizer")
    tok2 = T5TokenizerFast.from_pretrained(a.base, subfolder="tokenizer_2")
    te = CLIPTextModel.from_pretrained(a.base, subfolder="text_encoder", torch_dtype=dtype)
    te2 = T5EncoderModel.from_pretrained(a.base, subfolder="text_encoder_2", torch_dtype=dtype)
    te.to(device).eval()
    te2.to(device).eval()
    te.requires_grad_(False)
    te2.requires_grad_(False)

    sched = FlowMatchEulerDiscreteScheduler.from_pretrained(a.base, subfolder="scheduler")

    # ---- 数据
    ds = LoRACaptionDataset(Path(a.dataset), a.resolution)
    log(f"数据集 {len(ds)} 张（单桶 {a.resolution}）")
    log(f"样例 caption: {ds.items[0]['caption'][:150]}")

    # ---- latent 缓存（VAE 编码很贵，缓存一次省时间）
    cache_path = out_dir / "latents.pt"
    if cache_path.exists():
        log("载入 latent 缓存 …")
        blob = torch.load(cache_path, map_location="cpu")
        latents = blob["latents"]
        captions = blob["captions"]
        names = blob["names"]
    else:
        log("编码 latent（VAE）…")
        lat_list, cap_list, name_list = [], [], []
        with torch.no_grad():
            for i in range(len(ds)):
                b = ds[i]
                px = b["pixel_values"].unsqueeze(0).to(device, dtype)
                lat = vae.encode(px).latent_dist.sample()
                lat = (lat - vae.config.shift_factor) * vae.config.scaling_factor
                lat_list.append(_pack_latents(lat).squeeze(0).cpu())
                cap_list.append(b["caption"])
                name_list.append(b["name"])
                if (i + 1) % 8 == 0:
                    log(f"  编码 {i+1}/{len(ds)}")
        latents = torch.stack(lat_list)
        torch.save({"latents": latents, "captions": cap_list, "names": name_list},
                   cache_path)
        captions, names = cap_list, name_list
    log(f"latent 张量 {tuple(latents.shape)}")

    # ---- 文本编码（缓存 token id，训练时再算 embedding）
    log("预计算 token id …")
    tok_ids_list = []
    for cap in captions:
        # ★ CLIP 只有 77 个位置（FLUX 里 CLIP 只用来出 pooled 向量）
        #   T5 才能吃长序列（512），这里用 max_seq_len
        t1 = tok(cap, max_length=77, padding="max_length",
                 truncation=True, return_tensors="pt").input_ids
        t2 = tok2(cap, max_length=a.max_seq_len, padding="max_length",
                  truncation=True, return_tensors="pt").input_ids
        tok_ids_list.append((t1, t2))

    # ★ FLUX 的 RoPE 位置 id：
    #   txt_ids = 文本序列长度的全 0
    #   img_ids = **已打包**图像网格的 (row, col) 坐标
    #     VAE 8× 下采样 → latent 边长 res/8；再 2×2 打包 → 网格边长 res/16
    #   ★ 必须用**打包后**的网格（pipeline 里传的是 height//2, width//2），
    #     否则 img_ids 长度和 hidden_states 的序列长度对不上。
    res = a.resolution
    gh = gw = res // 16
    img_ids = _prepare_latent_image_ids(gh, gw).to(device)
    txt_ids = torch.zeros(a.max_seq_len, 3, device=device)

    # ---- 优化器
    params = [p for p in transformer.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(params, lr=a.lr, weight_decay=1e-2,
                            betas=(0.9, 0.99))
    total_steps = a.steps
    warmup = max(1, int(total_steps * 0.05))

    def lr_lambda(step: int) -> float:
        if step < warmup:
            return step / warmup
        prog = (step - warmup) / max(1, total_steps - warmup)
        return max(0.0, 1.0 - prog)

    schedlr = torch.optim.lr_scheduler.LambdaLR(opt, lr_lambda)

    # ---- 训练循环
    log(f"开始训练 {total_steps} 步 "
        f"(rank={a.rank} lr={a.lr} bs={a.batch_size}×{a.grad_accum})")
    transformer.train()
    vae.eval()
    t_start = time.time()
    losses: list[float] = []
    order = list(range(len(ds)))
    idx = 0
    step = 0
    micro = 0

    while step < total_steps:
        random.shuffle(order)
        for i in order:
            if step >= total_steps:
                break
            lat = latents[i].unsqueeze(0).to(device, dtype)
            t1, t2 = tok_ids_list[i]
            t1 = t1.to(device)
            t2 = t2.to(device)

            with torch.no_grad():
                # ★★ transformers 5.x 的 ModelOutput **不能用整数下标**取字段
                #   （out[0] 返回的是 key 字符串，不是张量）→ 必须用**具名属性**。
                #   CLIP → pooler_output (B,768)  → pooled_projections
                #   T5   → last_hidden_state (B,L,4096) → encoder_hidden_states
                out1 = te(input_ids=t1, output_hidden_states=True)
                pooled = out1.pooler_output
                out2 = te2(input_ids=t2, output_hidden_states=True)
                enc = out2.last_hidden_state

            noise = torch.randn_like(lat)
            # ★ flowmatch：t 线性采样，sigma = t
            t = torch.rand(1, device=device)
            noisy = (1 - t) * lat + t * noise
            # ★★ FLUX transformer 内部会做 `timestep * 1000`，
            #   所以这里**必须传 t∈[0,1] 本身**，不能再乘 1000。
            timesteps = t.expand(lat.shape[0])
            # ★★★ diffusers 0.39-dev 的 CombinedTimestepGuidanceTextProjEmbeddings
            #   forward 签名是 (timestep, guidance, pooled_projection) —— **3 个必填**，
            #   但 transformer.forward 里 `guidance is None` 时只传 2 个 → TypeError。
            #   （上游 API 不一致，不是本脚本的问题。）
            #   ⇒ 训练时**始终传 guidance**（FLUX 标准做法：guidance embedding = 3.5）。
            guidance = torch.full((lat.shape[0],), 3.5, device=device,
                                  dtype=torch.float32)

            with torch.autocast(device_type="cpu", enabled=False):
                pred = transformer(
                    hidden_states=noisy.to(dtype),
                    timestep=timesteps.to(torch.float32),
                    encoder_hidden_states=enc.to(dtype),
                    pooled_projections=pooled.to(dtype),
                    guidance=guidance,
                    txt_ids=txt_ids,
                    img_ids=img_ids,
                    return_dict=False,
                )[0]
            # ★ flowmatch 目标：velocity = noise - lat
            target = noise - lat
            loss = torch.mean((pred.float() - target.float()) ** 2)
            (loss / a.grad_accum).backward()

            losses.append(float(loss.detach().cpu()))
            micro += 1

            if micro % a.grad_accum == 0:
                torch.nn.utils.clip_grad_norm_(params, 1.0)
                opt.step()
                schedlr.step()
                opt.zero_grad(set_to_none=True)
                step += 1
                if step % 5 == 0 or step == 1:
                    el = time.time() - t_start
                    avg = sum(losses[-a.grad_accum * 5:]) / max(1, len(losses[-a.grad_accum * 5:]))
                    log(f"step {step}/{total_steps} loss={avg:.4f} "
                        f"lr={schedlr.get_last_lr()[0]:.2e} "
                        f"{el/step:.1f}s/step eta={(total_steps-step)*el/step/60:.1f}min")
                if a.save_every and step % a.save_every == 0:
                    p = out_dir / f"{a.name}_{step:06d}.safetensors"
                    transformer.save_pretrained(str(p))
                    log(f"已保存 {p.name}")

    # ---- 收尾保存
    final = out_dir / f"{a.name}.safetensors"
    transformer.save_pretrained(str(final))
    (out_dir / "train_meta.json").write_text(json.dumps({
        "base": a.base, "dataset": str(a.dataset), "steps": total_steps,
        "rank": a.rank, "alpha": a.alpha, "lr": a.lr,
        "resolution": a.resolution, "n_images": len(ds),
        "loss_first20": round(sum(losses[:20]) / max(1, min(20, len(losses))), 4),
        "loss_last20": round(sum(losses[-20:]) / max(1, min(20, len(losses))), 4),
        "minutes": round((time.time() - t_start) / 60, 1),
        "target_modules": list(target),
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"训练完成 → {final}")
    log(f"耗时 {(time.time() - t_start)/60:.1f} 分钟")
    return 0


if __name__ == "__main__":
    sys.exit(main())
