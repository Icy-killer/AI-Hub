#!/bin/bash
# AI 漫剧 · 模型下载（launchd 托管，断点续传）
#
# 由 ~/Library/LaunchAgents/com.manju.download.plist 调用。
# 每个仓库独立下载，失败不阻塞其余；已完成会跳过（hf CLI 自带断点续传）。
#
# 手动运行：bash ~/Documents/AI\ 漫剧/engine/download_models.sh

set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MODELS="$ROOT/models"
COMFY="${MANJU_COMFY_ROOT:-/Users/jiahu/WorkBuddy/2026-10-26-08-36-38/ai-image/ComfyUI}"
export PATH="/Users/jiahu/.local/bin:$PATH"
export HF_ENDPOINT="${HF_ENDPOINT:-https://hf-mirror.com}"
export HF_HUB_DISABLE_XET=1
export HF_HUB_ENABLE_HF_TRANSFER=0

mkdir -p "$MODELS" "$ROOT/logs"
log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$ROOT/logs/download.log"; }

log "=== 模型下载开始 ==="

# ── 1. Wan2.2 TI2V-5B MLX q8（19.6G，Apache-2.0，I2V）─────────
TARGET="$MODELS/Wan2.2-TI2V-5B-mlx-q8"
if [ -f "$TARGET/model.safetensors" ] && [ -f "$TARGET/t5_encoder.safetensors" ] \
   && [ -f "$TARGET/vae.safetensors" ]; then
  log "Wan2.2-MLX q8 已完成，跳过"
else
  log "下载 Wan2.2-TI2V-5B-mlx-q8 (19.6G) …"
  hf download Anes1032/Wan2.2-TI2V-5B-mlx-q8 --local-dir "$TARGET" \
    >> "$ROOT/logs/dl_wan_mlx.log" 2>&1 && log "  ✓ Wan2.2-MLX 完成" \
    || log "  ✗ Wan2.2-MLX 失败（见 dl_wan_mlx.log）"
fi

# ── 2. LTX-2.3 MLX q4（~27G，唯一支持首尾帧双控）────────────────
TARGET="$MODELS/ltx-2.3-mlx-q4"
NEEDED=(
  "transformer-distilled.safetensors"
  "ltx-2.3-22b-distilled-lora-384.safetensors"
  "connector.safetensors"
  "vae_decoder.safetensors"
  "vae_encoder.safetensors"
  "audio_vae.safetensors"
  "vocoder.safetensors"
  "tokenizer.json"
  "tokenizer_config.json"
  "config.json"
  "embedded_config.json"
  "generation_config.json"
  "quantize_config.json"
  "split_model.json"
)
MISSING=0
for f in "${NEEDED[@]}"; do
  [ -f "$TARGET/$f" ] || MISSING=$((MISSING+1))
done
if [ "$MISSING" -eq 0 ]; then
  log "ltx-2.3-mlx-q4 已完成，跳过"
else
  log "下载 ltx-2.3-mlx-q4 (~27G, 缺 $MISSING 个文件) …"
  INCS=()
  for f in "${NEEDED[@]}"; do INCS+=(--include "$f"); done
  hf download dgrauet/ltx-2.3-mlx-q4 "${INCS[@]}" --local-dir "$TARGET" \
    >> "$ROOT/logs/dl_ltx23.log" 2>&1 && log "  ✓ ltx-2.3 完成" \
    || log "  ✗ ltx-2.3 失败（见 dl_ltx23.log）"
fi

# ── 3. IP-Adapter（角色一致性）─────────────────────────────────
mkdir -p "$COMFY/models/ipadapter" "$COMFY/models/clip_vision"
if [ -f "$COMFY/models/ipadapter/ip_adapter.safetensors" ]; then
  log "IP-Adapter 权重已存在，跳过"
else
  log "下载 IP-Adapter ip_adapter.safetensors (0.98G) …"
  hf download XLabs-AI/flux-ip-adapter --include "ip_adapter.safetensors" \
    --local-dir "$COMFY/models/ipadapter" \
    >> "$ROOT/logs/dl_ipadapter.log" 2>&1 && log "  ✓ IP-Adapter 完成" \
    || log "  ✗ IP-Adapter 失败"
fi

if [ -f "$COMFY/models/clip_vision/sigclip_vision_patch14_384.safetensors" ]; then
  log "sigclip vision 已存在，跳过"
else
  log "下载 sigclip_vision_patch14_384 (0.86G) …"
  hf download Comfy-Org/sigclip_vision_384 \
    --include "sigclip_vision_patch14_384.safetensors" \
    --local-dir "$COMFY/models/clip_vision" \
    >> "$ROOT/logs/dl_sigclip.log" 2>&1 && log "  ✓ sigclip 完成" \
    || log "  ✗ sigclip 失败"
fi

log "=== 模型下载任务结束 ==="
log "当前占用："
du -sh "$MODELS"/* 2>/dev/null | sed 's/^/  /' | tee -a "$ROOT/logs/download.log"
