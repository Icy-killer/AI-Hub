import pathlib

p = pathlib.Path('/Users/jiahu/AI-Hub/hub/modules/docbeautify/engine.py')
s = p.read_text(encoding="utf-8")

old = """        body_top = int(H * 0.042) + head_h + int(H * 0.03)
        body_h = H - body_top - M"""

new = """        body_top = int(H * 0.042) + head_h + int(H * 0.03)
        # ★ 2026-12-03：内容区底部必须**给页码留位置**。
        #   原来 `body_h = H - body_top - M` → 内容区一直顶到页面底部，
        #   而页码画在 `H - 4.5%`（右下角）→ **表格/图表压到页码上**
        #   （验收器实测第 6 页：表格列文字「12月 / 0 / 0 / 2.5」与页码
        #   「6 / 8」重叠 76%）。
        #   → 底部预留 6.5% 给页脚（页码 + 留白）。
        FOOTER_H = int(H * 0.065)
        body_h = H - body_top - M - FOOTER_H"""
assert old in s
s = s.replace(old, new)

# 页码位置也对齐到新的页脚区
old2 = """        if kind != "cover":
            add_text(slide, M, H - int(H * 0.045), CONTENT_W, int(H * 0.03),
                     f"{pi + 1} / {len(pages)}", body_pt - 3, pal["text2"],
                     align="right")"""
new2 = """        if kind != "cover":
            add_text(slide, M, H - int(H * 0.045), CONTENT_W, int(H * 0.03),
                     f"{pi + 1} / {len(pages)}", body_pt - 3, pal["text2"],
                     align="right")
            # ★ 页脚分隔线（视觉上把内容区和页码分开，
            #   避免读者把页码误当成内容）
            add_box(slide, M, H - int(H * 0.055), CONTENT_W,
                    max(int(H * 0.0015), 9000), fill=pal["line"])"""
assert old2 in s
s = s.replace(old2, new2)

p.write_text(s, encoding="utf-8")
print("✅ 内容区已给页码留位")
