#!/usr/bin/env python3
"""给 style.css 追加「登录中心」的样式（扁平 + 素白）。

★ 硬要求（用户审美）：
  · 纯扁平 + 素白 —— 无拟物、无光晕、无渐变、无重投影、无毛玻璃
  · 文字色一律用**文字版令牌**（--ui-text / --ui-text-2 / --ui-text-3 /
    --ui-accent-text / --ui-ok-text / --ui-warn-text / --ui-err-text）
  · 明暗双主题都要好看
  · ★ 二维码**不加滤镜 / 圆角 / 阴影** —— 深色主题下也必须能扫

★ 追加（不是覆盖）→ style.css 的末尾，不动其它模块的样式。
"""
from __future__ import annotations

import sys
from pathlib import Path

CSS = Path(__file__).resolve().parents[1] / "web" / "style.css"

BLOCK = r"""

/* ================================================================
   ★ 2026-12-04 登录中心（设置页 · 扫码登录 → cookie 存 data/.env）
   ---------------------------------------------------------------
   设计：纯扁平 + 素白。
   · 无渐变 / 无光晕 / 无毛玻璃 / 无重投影
   · 文字色一律走文字版令牌（明暗自动切换）
   · ★ 二维码不加 filter / border-radius / box-shadow
     （后端已经烤了白边，再加任何装饰都会影响扫码识别）
   ================================================================ */

/* ---------- 顶部说明 ---------- */
.lc-intro {
  padding: 16px 18px;
  margin-bottom: 14px;
}
.lc-intro-main {
  display: flex;
  gap: 9px;
  align-items: flex-start;
  font-size: 13px;
  line-height: 1.7;
  color: var(--ui-text-2);
}
.lc-intro-main > svg { flex-shrink: 0; margin-top: 2px; color: var(--ui-accent-text); }
.lc-intro-main code {
  font-family: var(--mono, ui-monospace, SFMono-Regular, Menlo, monospace);
  font-size: 11.5px;
  padding: 1px 6px;
  border-radius: 4px;
  background: var(--ui-surface-2);
  color: var(--ui-text);
}
.lc-env {
  display: flex;
  gap: 9px;
  align-items: center;
  flex-wrap: wrap;
  margin-top: 11px;
  padding-top: 11px;
  border-top: 1px solid var(--ui-line);
}
.lc-env-label { font-size: 12px; color: var(--ui-text-3); }
.lc-env code {
  font-family: var(--mono, ui-monospace, SFMono-Regular, Menlo, monospace);
  font-size: 11.5px;
  color: var(--ui-text-2);
  word-break: break-all;
  flex: 1;
  min-width: 0;
}
.lc-env-state {
  font-size: 11px;
  padding: 2px 8px;
  border-radius: 999px;
  border: 1px solid var(--ui-line);
  color: var(--ui-text-3);
  white-space: nowrap;
}
.lc-env-state.on { color: var(--ui-ok-text); border-color: var(--ui-ok-text); }
.lc-env-state.off { color: var(--ui-warn-text); border-color: var(--ui-warn-text); }

/* ---------- 凭据总览 ---------- */
.lc-stats {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 18px;
}
.lc-stat {
  background: var(--ui-surface);
  border: 1px solid var(--ui-line);
  border-radius: var(--radius-sm);
  padding: 14px 16px;
}
.lc-stat-num {
  font-size: 24px;
  font-weight: 700;
  line-height: 1.1;
  color: var(--ui-text);
  font-variant-numeric: tabular-nums;
}
.lc-stat-den { font-size: 14px; font-weight: 500; color: var(--ui-text-3); }
.lc-stat-label { font-size: 12px; color: var(--ui-text-3); margin-top: 5px; line-height: 1.5; }

/* ---------- 站点卡片 ---------- */
.lc-sites {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(330px, 1fr));
  gap: 12px;
  margin-bottom: 6px;
}
.lc-site {
  display: flex;
  flex-direction: column;
  gap: 12px;
  background: var(--ui-surface);
  border: 1px solid var(--ui-line);
  border-radius: var(--radius-sm);
  padding: 14px 16px;
}
.lc-site.on { border-color: var(--ui-ok-text); }
.lc-site-main { flex: 1; min-width: 0; }
.lc-site-head {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
  margin-bottom: 6px;
}
.lc-site-name { font-size: 14px; font-weight: 650; color: var(--ui-text); }
.lc-site-len { font-size: 11px; color: var(--ui-text-3); font-variant-numeric: tabular-nums; }
.lc-site-note {
  font-size: 12px;
  line-height: 1.65;
  color: var(--ui-text-2);
  margin-bottom: 7px;
}
.lc-site-hint {
  display: flex;
  gap: 7px;
  align-items: baseline;
  flex-wrap: wrap;
}
.lc-hint-k { font-size: 11px; color: var(--ui-text-3); white-space: nowrap; }
.lc-site-hint code {
  font-family: var(--mono, ui-monospace, SFMono-Regular, Menlo, monospace);
  /* ★ 11px 下限 —— ui_deep_audit 会把 <11px 的文字记为「小字」 */
  font-size: 11px;
  color: var(--ui-text-3);
  word-break: break-all;
}
.lc-site-acts {
  display: flex;
  gap: 7px;
  flex-wrap: wrap;
  padding-top: 11px;
  border-top: 1px solid var(--ui-line);
}
.lc-site-acts .btn { display: inline-flex; align-items: center; gap: 5px; }

/* ---------- 状态徽标 ---------- */
.lc-badge {
  font-size: 11px;
  font-weight: 600;
  padding: 2px 9px;
  border-radius: 999px;
  border: 1px solid transparent;
  white-space: nowrap;
}
.lc-badge.ok {
  color: var(--ui-ok-text);
  border-color: var(--ui-ok-text);
  background: color-mix(in srgb, var(--ui-ok-text) 10%, transparent);
}
.lc-badge.off {
  color: var(--ui-text-3);
  border-color: var(--ui-line);
  background: var(--ui-surface-2);
}

/* ---------- 模型密钥行 ---------- */
.lc-key-row {
  display: flex;
  gap: 10px;
  align-items: center;
  padding: 10px 0;
  border-bottom: 1px solid var(--ui-line);
}
.lc-key-row:last-child { border-bottom: none; }
.lc-key-main { flex: 1; min-width: 0; display: flex; gap: 9px; align-items: baseline; flex-wrap: wrap; }
.lc-key-name { font-size: 13px; color: var(--ui-text); font-weight: 600; }
.lc-key-var {
  font-family: var(--mono, ui-monospace, SFMono-Regular, Menlo, monospace);
  /* ★ 11px 下限 —— ui_deep_audit 会把 <11px 的文字记为「小字」 */
  font-size: 11px;
  color: var(--ui-text-3);
}
.lc-empty {
  display: flex;
  gap: 8px;
  align-items: center;
  font-size: 12.5px;
  color: var(--ui-text-3);
  padding: 4px 0;
}
.lc-empty > svg { color: var(--ui-text-3); }

/* ---------- 一键清除区 ---------- */
.lc-danger-zone { padding: 4px 18px; }
.lc-danger-row {
  display: flex;
  gap: 14px;
  align-items: center;
  padding: 14px 0;
  flex-wrap: wrap;
}
.lc-danger-main { flex: 1; min-width: 220px; }
.lc-danger-title { font-size: 13.5px; font-weight: 650; color: var(--ui-text); }
.lc-danger-title-warn { color: var(--ui-err-text); }
.lc-danger-desc {
  font-size: 12px;
  line-height: 1.65;
  color: var(--ui-text-3);
  margin-top: 3px;
}
.lc-danger-sep { height: 1px; background: var(--ui-line); }
.lc-danger-note {
  display: flex;
  gap: 11px;
  align-items: flex-start;
  padding: 13px 15px;
  border: 1px solid var(--ui-err-text);
  border-radius: var(--radius-sm);
  background: color-mix(in srgb, var(--ui-err-text) 8%, transparent);
}
.lc-danger-note > svg { flex-shrink: 0; color: var(--ui-err-text); margin-top: 1px; }
.lc-danger-note-t { font-size: 13.5px; font-weight: 650; color: var(--ui-err-text); }
.lc-danger-note-s {
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--ui-text-2);
  margin-top: 5px;
}

/* ---------- 错误提示 ---------- */
.lc-error {
  display: flex;
  gap: 9px;
  align-items: flex-start;
  font-size: 12.5px;
  line-height: 1.65;
  color: var(--ui-err-text);
}
.lc-error > svg { flex-shrink: 0; margin-top: 1px; }

/* ================================================================
   弹层（扫码 / 手动粘贴 / 危险确认）
   ★ 扁平：无 backdrop-filter、无重投影
   ================================================================ */
.lc-dlg-mask {
  position: fixed;
  inset: 0;
  z-index: 600;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
  background: rgba(10, 14, 20, .42);
}
.lc-dlg {
  width: 460px;
  max-width: 100%;
  max-height: 88vh;
  overflow: auto;
  background: var(--ui-surface);
  border: 1px solid var(--ui-line);
  border-radius: var(--radius);
  box-shadow: 0 2px 8px rgba(0, 0, 0, .07);
  padding: 22px 24px 20px;
}
.lc-dlg-head { margin-bottom: 16px; }
.lc-dlg-title { font-size: 15.5px; font-weight: 680; color: var(--ui-text); }
.lc-dlg-sub { font-size: 12px; color: var(--ui-text-3); margin-top: 4px; line-height: 1.6; }
.lc-dlg-body { margin-bottom: 18px; }
.lc-dlg-foot { display: flex; gap: 9px; justify-content: flex-end; flex-wrap: wrap; }

/* ---------- 二维码加载态 ---------- */
.lc-qr-loading {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 9px;
  padding: 26px 12px;
  text-align: center;
}
.lc-spinner {
  width: 26px;
  height: 26px;
  border-radius: 50%;
  border: 2px solid var(--ui-line);
  border-top-color: var(--ui-accent-text);
  animation: lcSpin .8s linear infinite;
}
@keyframes lcSpin { to { transform: rotate(360deg); } }
.lc-qr-loading-t { font-size: 13.5px; font-weight: 620; color: var(--ui-text); }
.lc-qr-loading-s { font-size: 12px; color: var(--ui-text-3); line-height: 1.6; }

/* ---------- 二维码 ---------- */
.lc-qr-stage { display: flex; flex-direction: column; align-items: center; gap: 12px; }
/* ★ 二维码容器：只留白底，**不加圆角 / 阴影 / 滤镜** */
.lc-qr-box {
  background: #FFFFFF;
  padding: 10px;
  line-height: 0;
}
/* ★ 二维码本体：绝不加 filter / border-radius / box-shadow —— 会影响扫码
 * ★ 尺寸用**自然尺寸 160px**（后端烤好的图就是 160×160）。
 *   之前写 208px = 1.3 倍非整数缩放 + image-rendering:pixelated
 *   → 模块宽度忽宽忽窄（4px/2px 交替），实测 finder pattern 只认得出 1/3，
 *      扫码器会认得更差。
 *   → 用自然尺寸，像素 1:1 对应，模块边界绝对锐利。
 *   · 容器 .lc-qr-box 有 10px 白底 padding，再加图里自带的 16px 白边
 *     → 静区足够，扫码器认得。 */
.lc-qr-img {
  display: block;
  width: 160px;
  height: 160px;
  image-rendering: pixelated;
}
.lc-qr-status {
  display: flex;
  gap: 8px;
  align-items: center;
  font-size: 13px;
  font-weight: 600;
  color: var(--ui-text-2);
}
.lc-qr-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--ui-text-3);
  flex-shrink: 0;
}
.lc-qr-status.wait { color: var(--ui-text-2); }
.lc-qr-status.wait .lc-qr-dot { background: var(--ui-accent-text); }
.lc-qr-status.ok { color: var(--ui-ok-text); }
.lc-qr-status.ok .lc-qr-dot { background: var(--ui-ok-text); }
.lc-qr-status.err { color: var(--ui-err-text); }
.lc-qr-status.err .lc-qr-dot { background: var(--ui-err-text); }
.lc-qr-tip {
  font-size: 11.5px;
  color: var(--ui-text-3);
  text-align: center;
  line-height: 1.6;
}

/* ---------- 扫码成功 ---------- */
.lc-qr-done {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 9px;
  padding: 24px 12px;
  text-align: center;
}
.lc-qr-done > svg { color: var(--ui-ok-text); }
.lc-qr-done-t { font-size: 14.5px; font-weight: 650; color: var(--ui-ok-text); }
.lc-qr-done-s { font-size: 12px; color: var(--ui-text-3); line-height: 1.6; }

/* ---------- 手动粘贴 ---------- */
.lc-cookie-input {
  font-family: var(--mono, ui-monospace, SFMono-Regular, Menlo, monospace);
  font-size: 11.5px;
  line-height: 1.6;
  resize: vertical;
  word-break: break-all;
}

/* ---------- 窄屏 ---------- */
@media (max-width: 720px) {
  .lc-stats { grid-template-columns: 1fr; }
  .lc-sites { grid-template-columns: 1fr; }
  .lc-qr-img { width: 160px; height: 160px; }
}
"""


def main() -> int:
    src = CSS.read_text(encoding="utf-8")
    if ".lc-root" in src:
        print("⚠️  样式已经加过了，跳过")
        return 0
    CSS.write_text(src.rstrip() + "\n" + BLOCK, encoding="utf-8")
    print(f"✅ 追加登录中心样式：{CSS}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
