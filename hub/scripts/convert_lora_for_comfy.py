#!/usr/bin/env python3
"""★ PEFT adapter → ComfyUI 可用的 FLUX LoRA 单文件。

★ 为什么需要转换
────────────────
训练脚本用 **PEFT** 存 adapter（`adapter_model.safetensors` + `adapter_config.json`），
而 ComfyUI 的 ``LoraLoaderModelOnly`` 要的是**一个 .safetensors 文件**，
键名形如 ``transformer.single_transformer_blocks.0.attn.to_q.lora_A.weight``。

★ 实测（本机 ComfyUI 0.43.0 `comfy/weight_adapter/lora.py`）：
  ComfyUI 的 ``diffusers2_lora`` 分支**原生支持** ``{x}.lora_B.weight`` +
  ``{x}.lora_A.weight`` —— 也就是 diffusers/PEFT 的键名本身。
  ⇒ 所以只要把 PEFT 的 ``base_model.model.`` 前缀去掉、
    再加 ComfyUI 认识的模型前缀（``transformer.`` / ``diffusion_model.``）即可。

★ 前缀选择：
  - FLUX 的 ``LoraLoaderModelOnly`` 挂在 **transformer**（diffusion model）上
    → 键前缀用 ``diffusion_model.``
  - ★ 但本机**已有的**可用 LoRA（xuebao_best.safetensors）用的是 ``transformer.``
    → ComfyUI 的 model_lora_keys_unet 会把两者都归到 unet（实测旧 LoRA 能用）
  ⇒ 做成**两种前缀都写**（同一份权重存两套键），★ 兼容性最好。

用法：
  /Users/jiahu/lora_train/trainenv/bin/python hub/scripts/convert_lora_for_comfy.py \
      --adapter /Users/jiahu/lora_train/output_id/xuebao_id_lora_000050.safetensors \
      --out "/Users/jiahu/Documents/AI use/Mod/comfyui/loras/xuebao_id_lora.safetensors"
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--adapter", required=True,
                    help="PEFT adapter 目录（含 adapter_model.safetensors）")
    ap.add_argument("--out", required=True, help="输出的 .safetensors 文件")
    ap.add_argument("--prefixes", default="transformer.,diffusion_model.")
    a = ap.parse_args()

    from safetensors.torch import load_file, save_file

    adir = Path(a.adapter)
    if adir.is_file():
        src = adir
        cfg_path = adir.with_name("adapter_config.json")
    else:
        src = adir / "adapter_model.safetensors"
        cfg_path = adir / "adapter_config.json"

    if not src.exists():
        raise SystemExit(f"找不到 adapter 权重：{src}")

    cfg = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.exists() else {}
    alpha = float(cfg.get("lora_alpha") or 32)
    r = int(cfg.get("r") or 32)

    tensors = load_file(str(src))
    print(f"读入 {len(tensors)} 个张量，alpha={alpha} rank={r}")

    # ★ 去掉 PEFT 的前缀
    cleaned: dict[str, object] = {}
    for k, v in tensors.items():
        nk = k
        for p in ("base_model.model.", "base_model.", "model."):
            if nk.startswith(p):
                nk = nk[len(p):]
                break
        cleaned[nk] = v

    # ★ 检查 lora_A / lora_B 配对
    a_keys = {k[:-len(".lora_A.weight")] for k in cleaned if k.endswith(".lora_A.weight")}
    b_keys = {k[:-len(".lora_B.weight")] for k in cleaned if k.endswith(".lora_B.weight")}
    paired = a_keys & b_keys
    print(f"配对模块 {len(paired)} 个（只有 A 的 {len(a_keys - b_keys)}，"
          f"只有 B 的 {len(b_keys - a_keys)}）")
    if not paired:
        raise SystemExit("没有找到 lora_A/lora_B 配对，格式不对")

    # ★ 写两套前缀
    out: dict[str, object] = {}
    for pfx in [p.strip() for p in a.prefixes.split(",") if p.strip()]:
        for k, v in cleaned.items():
            out[f"{pfx}{k}"] = v
    print(f"输出 {len(out)} 个键（前缀：{a.prefixes}）")

    outp = Path(a.out)
    outp.parent.mkdir(parents=True, exist_ok=True)
    # ★ ★ safetensors 要求张量是 contiguous 的 fp32/fp16
    import torch
    fixed = {}
    for k, v in out.items():
        fixed[k] = v.contiguous().to(torch.float16)
    save_file(fixed, str(outp), metadata={"lora_alpha": str(alpha)})
    print(f"已写出 {outp}  ({outp.stat().st_size/1024/1024:.1f} MB)")

    # ★ 顺便把 adapter_config 放在旁边（方便追溯）
    shutil.copy2(cfg_path, outp.with_suffix(".adapter_config.json"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
