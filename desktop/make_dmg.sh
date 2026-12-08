#!/bin/bash
# ★ 把 .app 打成 .dmg（★ 2026-12-08）
#
# ★ ★ 做法（★ ★ 单阶段，★ ★ 最稳）★★
# -------------------------------------
# ★ 1. ★ 建一个 staging 目录，★ ★ 里面放 .app + Applications 软链
# ★ 2. ★ ``hdiutil create -srcfolder staging -format UDZO`` 直接出压缩 dmg
# ★ ★ 不需要 UDRW → convert 两阶段（★ ★ macOS 27 上那两步都已废弃）★★
#
# ★ 用法：★ bash desktop/make_dmg.sh [架构 arm64|x64]

set -u
cd "$(dirname "$0")/.." || exit 1

ARCH="${1:-arm64}"
APP="dist/mac-arm64/AI-Hub.app"
[ "$ARCH" = "x64" ] && APP="dist/mac-x64/AI-Hub.app"

if [ ! -d "$APP" ]; then
  echo "  ★ 找不到 $APP（★ 先跑 electron-builder --mac dir）"
  exit 1
fi

OUT="dist/AI-Hub-1.0.0-macos-${ARCH}.dmg"
STAGE=$(mktemp -d /tmp/aihub-stage-XXXXXX)

echo "  ★ 1/3 准备 staging …"
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"

echo "  ★ 2/3 打 dmg …"
rm -f "$OUT"
hdiutil create \
  -srcfolder "$STAGE" \
  -volname "AI-Hub" \
  -fs HFS+ \
  -format UDZO \
  -imagekey zlib-level=9 \
  "$OUT"

echo "  ★ 3/3 清理与校验 …"
rm -rf "$STAGE"

if [ ! -f "$OUT" ]; then
  echo "  ★ 失败：没生成 dmg"
  exit 1
fi
SIZE=$(du -h "$OUT" | cut -f1)
echo ""
echo "  ✅ 产物：$OUT  ($SIZE)"

CHECK=$(mktemp -d /tmp/aihub-check-XXXXXX)
if diskutil image attach "$OUT" -mountPoint "$CHECK" -readOnly -noBrowse >/dev/null 2>&1; then
  echo "  ✅ 挂载成功，内容：$(ls "$CHECK" | tr '\n' ' ')"
  du -sh "$CHECK/AI-Hub.app" 2>/dev/null | awk '{print "  ✅ 应用大小：" $1}'
  diskutil unmount "$CHECK" >/dev/null 2>&1 || true
else
  hdiutil attach "$OUT" -nobrowse -readonly -mountpoint "$CHECK" >/dev/null 2>&1 && {
    echo "  ✅ 挂载成功，内容：$(ls "$CHECK" | tr '\n' ' ')"
    hdiutil detach "$CHECK" >/dev/null 2>&1 || true
  }
fi
rm -rf "$CHECK"
