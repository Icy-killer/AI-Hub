"""给 fortune 补上主题切换按钮（与其它 8 个模块一致）。

★ 2026-12-04：fortune 是唯一没有 `data-v5-theme-btn` 的模块
  → 用户「没法把深色切回浅色」。

★ 用法（fortune agent 改完 render.py 后跑）：
    .venv/bin/python hub/scripts/patch_fortune_theme_btn.py
"""
import pathlib
import sys

ROOT = pathlib.Path("/Users/jiahu/AI-Hub")
render = ROOT / "hub" / "modules" / "fortune" / "render.py"

if not render.is_file():
    print("❌ 找不到 render.py")
    raise SystemExit(1)

s = render.read_text(encoding="utf-8")

# ── ① 页头加主题按钮 ───────────────────────────────────────
old = """<button class="v5-theme-btn" data-v5-atmos-btn title="氛围">🎨</button>"""
new = """<button class="v5-theme-btn" data-v5-theme-btn title="切换明暗" aria-label="切换明暗"></button>
    <button class="v5-theme-btn" data-v5-atmos-btn title="氛围"></button>"""

if old in s:
    s = s.replace(old, new)
    print("✅ 已加主题按钮（并去掉氛围按钮里的 emoji）")
elif "data-v5-theme-btn" in s:
    print("ℹ️ 主题按钮已存在，跳过")
else:
    print("❌ 没找到页头按钮的锚点 —— 需要人工检查 render.py 的 page()")
    sys.exit(1)

render.write_text(s, encoding="utf-8")
print("✅ render.py 已更新")
