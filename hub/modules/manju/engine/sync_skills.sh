#!/bin/bash
# 把 skills/ 同步到 plugin/skills/（插件随包分发 skill，源目录是唯一真源）
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
rm -rf "$ROOT/plugin/skills"/*
mkdir -p "$ROOT/plugin/skills"
for d in "$ROOT/skills/"*/; do cp -R "$d" "$ROOT/plugin/skills/$(basename "$d")"; done
echo "已同步 $(ls "$ROOT/plugin/skills" | wc -l | tr -d ' ') 个 skill 到 plugin/skills/"
