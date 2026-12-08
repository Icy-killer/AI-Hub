import pathlib

p = pathlib.Path('/Users/jiahu/AI-Hub/hub/modules/docbeautify/engine.py')
s = p.read_text(encoding="utf-8")

old = """    if not bullets:
        add_text(slide, x, y, w, h, "原文未提供这部分内容", 14, pal["text2"],
                 align="center", anchor="middle")
        return"""

new = """    if not bullets:
        # ★ 2026-12-03：占位提示**不要撑满整块内容区**。
        #   原来它垂直居中铺满 h → 底边压到页脚，
        #   和右下角的页码「4 / 8」**重叠 100%**（验收器实测）。
        #   → 只放在内容区上半部分的一行，高度给 0.08h，
        #     既能说明「这页没内容」，又不会碰页码。
        ph = max(int(h * 0.08), 200000)
        add_text(slide, x, y + int(h * 0.30), w, ph,
                 "原文未提供这部分内容", 14, pal["text2"],
                 align="center", anchor="middle")
        return"""
assert old in s
s = s.replace(old, new)

p.write_text(s, encoding="utf-8")
print("✅ 占位提示已避让页码")
