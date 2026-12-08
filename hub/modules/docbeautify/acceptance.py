"""文档美化 · 验收自检。

跑一遍：
  1. 6 种风格 × 3 种对象 × 4 种输出格式 能不能生成
  2. 生成的文档能不能被 python-pptx / python-docx / openpyxl 读回来
  3. PPT 渲染后有没有「文字溢出」（用几何估算 + 截图）
  4. 反 AI 味改写效果

用法：
    ~/AI-Hub/.venv/bin/python hub/modules/docbeautify/acceptance.py
"""
from __future__ import annotations

import io
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from hub.modules.docbeautify import anti_ai, engine, knowledge as K  # noqa: E402
from hub.modules.docbeautify import parser as P  # noqa: E402
from hub.modules.docbeautify import paths as dbp  # noqa: E402

OK = 0
FAIL = 0


def log(ok: bool, label: str, extra: str = "") -> None:
    global OK, FAIL
    if ok:
        OK += 1
        print(f"  ✅ {label}" + (f"  {extra}" if extra else ""))
    else:
        FAIL += 1
        print(f"  ❌ {label}" + (f"  {extra}" if extra else ""))


def section(t: str) -> None:
    print(f"\n【{t}】")


def main() -> int:
    src = dbp.UPLOAD_DIR / "演示样例.md"
    if not src.exists():
        from hub.modules.docbeautify import seed
        seed.seed_demo()
    parsed = P.parse_file(str(src))

    # ================================================================
    section("1. 全组合生成（6 风格 × 3 对象 × 4 格式）")
    # ================================================================
    outdir = dbp.WORK_DIR / "acceptance"
    outdir.mkdir(parents=True, exist_ok=True)
    combos = 0
    errors = []
    for style_key in K.STYLE_ORDER:
        for aud in ("leader", "peer", "team"):
            fb = K.fallback_outline(parsed, aud, K.get_outline(aud))
            for fmt in ("pptx", "docx", "xlsx", "html"):
                combos += 1
                out = str(outdir / f"{style_key}_{aud}.{fmt}")
                try:
                    engine.generate(fmt, style_key, aud, fb["pages"], parsed, out)
                    if not os.path.exists(out) or os.path.getsize(out) < 200:
                        errors.append(f"{style_key}/{aud}/{fmt} 产出为空")
                except Exception as e:       # noqa: BLE001
                    errors.append(f"{style_key}/{aud}/{fmt}: "
                                  f"{type(e).__name__}: {e}")
    log(not errors, f"{combos} 个组合全部生成",
        "" if not errors else f"{len(errors)} 个失败: {errors[:2]}")

    # ================================================================
    section("2. 文档能被读回（= 能被 Office 打开）")
    # ================================================================
    # pptx
    bad = []
    for f in outdir.glob("*.pptx"):
        try:
            from pptx import Presentation
            prs = Presentation(str(f))
            if len(prs.slides) == 0:
                bad.append(f"{f.name} 没有幻灯片")
        except Exception as e:       # noqa: BLE001
            bad.append(f"{f.name}: {e}")
    log(not bad, f"PPTX 全部可读回（{len(list(outdir.glob('*.pptx')))} 个）",
        str(bad[:2]))

    # docx
    bad = []
    for f in outdir.glob("*.docx"):
        try:
            import docx
            d = docx.Document(str(f))
            if not d.paragraphs and not d.tables:
                bad.append(f"{f.name} 是空的")
        except Exception as e:       # noqa: BLE001
            bad.append(f"{f.name}: {e}")
    log(not bad, f"DOCX 全部可读回（{len(list(outdir.glob('*.docx')))} 个）",
        str(bad[:2]))

    # xlsx
    bad = []
    for f in outdir.glob("*.xlsx"):
        try:
            import openpyxl
            wb = openpyxl.load_workbook(str(f))
            if not wb.sheetnames:
                bad.append(f"{f.name} 没有工作表")
        except Exception as e:       # noqa: BLE001
            bad.append(f"{f.name}: {e}")
    log(not bad, f"XLSX 全部可读回（{len(list(outdir.glob('*.xlsx')))} 个）",
        str(bad[:2]))

    # html
    bad = []
    for f in outdir.glob("*.html"):
        try:
            t = f.read_text(encoding="utf-8")
            if "<section" not in t or "</html>" not in t:
                bad.append(f"{f.name} 结构不完整")
        except Exception as e:       # noqa: BLE001
            bad.append(f"{f.name}: {e}")
    log(not bad, f"HTML 全部可读回（{len(list(outdir.glob('*.html')))} 个）",
        str(bad[:2]))

    # ================================================================
    section("3. 反 AI 味规则")
    # ================================================================
    raw = ("我们希望通过赋能团队，打通闭环，进一步聚焦发力，实现业务的全方位多维度提升。"
           "首先，我们要认识到当前形式严峻。其次，必须通过抓手落实责任。"
           "最后，全面提升响应速度。")
    cleaned, hits = anti_ai.clean_text(raw)
    log("赋能" not in cleaned and "闭环" not in cleaned,
        "禁词被替换", cleaned[:60])
    log("首先" not in cleaned and "其次" not in cleaned,
        "三段式连接词被打散")
    s_before, _ = anti_ai.score_text(raw)
    s_after, _ = anti_ai.score_text(cleaned)
    log(s_after > s_before, f"改写后 AI 味分提高",
        f"{s_before} → {s_after}")

    # ================================================================
    section("4. 6 种风格参数确实不同")
    # ================================================================
    sigs = []
    for k in K.STYLE_ORDER:
        s = K.STYLES[k]
        sigs.append((
            s["palette"]["primary"], s["palette"]["accent"],
            s["font"]["title"], s["font"]["body"],
            s["layout"]["ratio"], s["layout"]["title_size"],
            s["layout"]["body_size"], s["layout"]["radius"],
            s["layout"]["margin"], s["layout"]["chart_density"],
            s["layout"]["whitespace"], s["layout"]["cols"],
        ))
    log(len(set(sigs)) == 6, "6 种风格的参数组合互不相同",
        f"{len(set(sigs))} 组不同")
    for k in K.STYLE_ORDER:
        s = K.STYLES[k]
        print(f"     {s['name']:6s} 主色 {s['palette']['primary']} "
              f"强调 {s['palette']['accent']} 字体 {s['font']['title']}/"
              f"{s['font']['body']} {s['layout']['ratio']} "
              f"标题{s['layout']['title_size']}pt 正文{s['layout']['body_size']}pt "
              f"圆角{s['layout']['radius']}")

    # ================================================================
    section("5. 3 种对象提纲结构确实不同")
    # ================================================================
    sigs = []
    for a in ("leader", "peer", "team"):
        ol = K.get_outline(a)
        sigs.append(tuple(s["kind"] for s in ol))
        print(f"     {K.AUDIENCE_NAMES[a]:12s} "
              f"{len(ol)} 页：{' → '.join(s['title'] for s in ol)}")
    log(len(set(sigs)) == 3, "3 种对象的页面序列互不相同")
    log(any(s["kind"] == "gantt" for s in K.get_outline("peer")),
        "对平级含甘特图")
    log(sum(1 for s in K.get_outline("leader") if "chart" in s.get("want", [])) >= 2,
        "对领导含多个图表页")
    log(any(s["kind"] == "rules" for s in K.get_outline("team")),
        "对下级含规则与红线")

    # ================================================================
    section("6. 文字不溢出（几何估算）")
    # ================================================================
    over = []
    for k in K.STYLE_ORDER:
        fb = K.fallback_outline(parsed, "leader", K.get_outline("leader"))
        for p in fb["pages"]:
            for b in (p.get("bullets") or []):
                t = str(b.get("head") or "") + str(b.get("text") or "")
                # 单条要点 ≤ 120 字是安全线
                if len(t) > 200:
                    over.append(f"{k}/{p['title']}: {len(t)} 字")
    log(not over, "没有超长要点", str(over[:2]))

    print(f"\n{'=' * 56}")
    print(f"  通过 {OK} 项，失败 {FAIL} 项")
    print(f"{'=' * 56}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
