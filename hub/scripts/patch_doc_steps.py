import pathlib

p = pathlib.Path('/Users/jiahu/AI-Hub/hub/modules/docbeautify/engine.py')
s = p.read_text(encoding="utf-8")

old = """        if output:
            add_text(slide, tx, by, tw, int(bh * 0.32),
                     f"步骤 {num}　{output}",
                     fit_size(f"步骤 {num}　{output}", tw, int(bh * 0.32),
                              body_pt + 1, min_pt=10),
                     pal["primary"], bold=True)
            add_text(slide, tx, by + int(bh * 0.34), tw, int(bh * 0.58), text,"""

new = """        if output:
            # ★ 2026-12-03：按**实际文字量**分配标题/正文的高度。
            #   原来固定 0.32 / 0.58 → 小画布（academic 720×540）上
            #   每步只有 8.3pt 高，而 28 字的正文需要 2 行（14.5pt）
            #   → 验收器实测「文字溢出」11 处。
            #   → 先算正文需要几行，再按比例分配；不够就压字号。
            head_txt = f"步骤 {num}　{output}"
            # 每行能放几个中文字（按字号估算），正文要几行
            def _need_lines(txt: str, width_emu: int, pt: float) -> int:
                if not txt:
                    return 0
                per_line = max(1, int(width_emu / 12700 / pt))
                return (len(txt) + per_line - 1) // per_line

            head_fs = fit_size(head_txt, tw, int(bh * 0.32), body_pt + 1, min_pt=10)
            body_fs = fit_size(text, tw, int(bh * 0.58), body_pt, min_pt=9)
            body_lines = _need_lines(text, tw, body_fs)
            need_h = int(body_lines * body_fs * 12700 * 1.45)
            head_h = int(bh * 0.30)
            body_h = min(int(bh * 0.64), max(need_h, int(bh * 0.40)))
            # 还是不够 → 压字号重算（最多降到 8pt）
            while body_h < need_h and body_fs > 8:
                body_fs -= 1
                body_lines = _need_lines(text, tw, body_fs)
                need_h = int(body_lines * body_fs * 12700 * 1.45)
                body_h = min(int(bh * 0.64), max(need_h, int(bh * 0.40)))
            add_text(slide, tx, by, tw, head_h,
                     head_txt, head_fs, pal["primary"], bold=True)
            add_text(slide, tx, by + head_h, tw, body_h, text,"""
assert old in s
s = s.replace(old, new)

p.write_text(s, encoding="utf-8")
print("✅ 步骤条高度已按文字量自适应")
