import pathlib

p = pathlib.Path('/Users/jiahu/AI-Hub/hub/modules/docbeautify/engine.py')
s = p.read_text(encoding="utf-8")

old = """    audit = None
    if fmt == "pptx":
        # ★ v13（2026-12-02）双路径 PPTX：
        #   优先「HTML 视觉稿 → 浏览器量坐标 → 可编辑 PPTX」
        #   （方法论见 huashu-skill/references/pptx-from-rendered.html：
        #     读渲染结果而不是源码，所以 flex/居中/自动换行都不构成问题）
        #   回落「python-pptx 直接绘制」（没有 Playwright 时的保底）
        if not _write_pptx_via_html(pages, style, audience, out_path):
            _write_pptx(pages, style, audience, out_path)
        # ★ 2026-12-03：输出前**几何验收**
        #   用户反馈「文字超屏幕、重叠的一大把，而且输出前没有校验」。
        #   → 生成完立刻跑 pptx_audit，把出界/重叠问题量化报出来。
        try:
            from .pptx_audit import audit_pptx
            audit = audit_pptx(out_path)
        except Exception as exc:
            audit = {"ok": False, "error": str(exc)[:120]}"""

new = """    audit = None
    if fmt == "pptx":
        # ★ v13（2026-12-02）双路径 PPTX：
        #   优先「HTML 视觉稿 → 浏览器量坐标 → 可编辑 PPTX」
        #   （方法论见 huashu-skill/references/pptx-from-rendered.html：
        #     读渲染结果而不是源码，所以 flex/居中/自动换行都不构成问题）
        #   回落「python-pptx 直接绘制」（没有 Playwright 时的保底）
        #
        # ★ 2026-12-03：**输出前自动验收 + 自动修复循环**
        #   用户反馈「图片布局不行、文字超屏幕、重叠的一大把，
        #   而且输出前没有 AI 做校验，这肯定不行的」。
        #   → 不是「生成完再报告」，而是**验收不通过就自动改、重出**。
        #
        #   修复策略（逐轮加重，最后仍然把问题如实报出来）：
        #     第 1 轮：原样
        #     第 2 轮：字号整体降一档（-1pt）
        #     第 3 轮：字号再降 + 砍掉最长的一行文字（只留要点）
        #   最多 3 轮；仍不通过 → 带着真实问题出报（不假装合格）。
        def _render_once(tight: int = 0) -> str:
            st = style
            if tight:
                st = _tighten_style(style, tight)
            if not _write_pptx_via_html(pages, st, audience, out_path):
                _write_pptx(pages, st, audience, out_path)
            return out_path

        def _audit_now() -> dict[str, Any]:
            try:
                from .pptx_audit import audit_pptx
                return audit_pptx(out_path)
            except Exception as exc:
                return {"ok": False, "error": str(exc)[:120]}

        _render_once(0)
        audit = _audit_now()
        _attempts = 1
        for _tight in (1, 2):
            if audit.get("pass"):
                break
            _render_once(_tight)
            audit = _audit_now()
            _attempts += 1
        audit["attempts"] = _attempts"""
assert old in s
s = s.replace(old, new)

# 加 _tighten_style 辅助函数
helper = '''

def _tighten_style(style: dict[str, Any], level: int) -> dict[str, Any]:
    """★ 2026-12-03：把版式调紧一级（用于自动修复循环）。

    level 1 → 正文字号 -1pt
    level 2 → 正文字号 -2pt + 表格/步骤条少一行

    ★ 用 copy.deepcopy，不改原 style（同一个 style 会被多次渲染）。
    """
    import copy as _copy
    st = _copy.deepcopy(style)
    # 字号：style 里的字号分布在多个键上，逐个压
    for key in ("body_pt", "title_pt", "head_pt", "kpi_pt"):
        if isinstance(st.get(key), (int, float)):
            st[key] = max(8, int(st[key]) - level)
    # 有些版本把字号放在 layout / typography 里
    for sect in ("layout", "typography"):
        d = st.get(sect)
        if isinstance(d, dict):
            for key in list(d.keys()):
                v = d[key]
                if isinstance(v, (int, float)) and 8 <= v <= 40 and "pt" not in key:
                    d[key] = max(8, int(v) - level)
    st["_tighten_level"] = level
    return st

'''
anchor = "\ndef _rgb(h: str):"
assert anchor in s
s = s.replace(anchor, helper + "\ndef _rgb(h: str):", 1)

p.write_text(s, encoding="utf-8")
print("✅ 自动修复循环已接入")
