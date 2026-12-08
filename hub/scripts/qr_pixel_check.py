#!/usr/bin/env python3
"""二维码可扫性 · 像素分析。

判定标准（不依赖任何二维码解码库，纯像素）：
  1. **finder pattern 存在** —— 二维码三个定位角的特征行
     「黑-白-黑(3倍宽)-白-黑」，比例 1:1:3:1:1。
     左上 / 右上 / 左下各应命中一个。
  2. **黑白比例合理** —— 暗像素占比在 0.15~0.60（二维码典型值 ~0.35~0.45）。
     比例失衡（太黑/太白）说明图像损坏或被滤镜处理过。
  3. **静区（白边）存在** —— 最外圈应当是白色（QR 规范要求 4 模块静区）。

用法：
    .venv/bin/python hub/scripts/qr_pixel_check.py <png|data-url 文件>
"""
from __future__ import annotations

import base64
import io
import re
import sys
from pathlib import Path


def decode(data_url_or_path: str) -> bytes:
    s = data_url_or_path
    if s.startswith("data:"):
        m = re.match(r"data:image/[^;]+;base64,(.*)", s, re.S)
        if not m:
            raise ValueError("不是 data URL")
        return base64.b64decode(m.group(1))
    p = Path(s)
    if not p.is_file():
        p2 = Path("/tmp") / Path(s).name
        if p2.is_file():
            p = p2
        else:
            raise FileNotFoundError(s)
    return p.read_bytes()


def analyse(raw: bytes) -> dict:
    from PIL import Image
    im = Image.open(io.BytesIO(raw)).convert("L")
    w, h = im.size
    px = im.load()
    B = lambda x, y: 1 if px[x, y] < 128 else 0

    # ── 黑白比例 ──────────────────────────────────────────
    dark = sum(1 for y in range(h) for x in range(w) if B(x, y))
    ratio = dark / (w * h)

    # ── finder pattern 检测 ────────────────────────────────
    def runs(y: int) -> list[tuple[int, int]]:
        r: list[tuple[int, int]] = []
        c = B(0, y)
        n = 1
        for x in range(1, w):
            v = B(x, y)
            if v == c:
                n += 1
            else:
                r.append((c, n))
                c = v
                n = 1
        r.append((c, n))
        return r

    hits: list[tuple[int, int, int]] = []   # (y, x_start, unit)
    for y in range(h):
        rs = runs(y)
        for i in range(len(rs) - 4):
            seg = rs[i:i + 5]
            if [s[0] for s in seg] != [1, 0, 1, 0, 1]:
                continue
            u = seg[1][1]
            if u < 1:
                continue
            # 二维码 finder 的中心行特征是 **1:1:3:1:1**（模块数）。
            # 但实际渲染里模块宽 u px 时：外框 1 模块 ≈ u，
            # 中间 3 模块 ≈ 3u；因为像素取整 + 非整数缩放，
            # 实测外框会到 4px、白边 2px、中间 11px（比例 4:2:11:2:3）。
            # → 用**比例区间**判定，不要死抠等号。
            # 关键：中间那段（3 模块）必须是**最宽**的那一段。
            def near(v: int, target: float, tol: float) -> bool:
                return abs(v - target) <= tol
            widths = [s[1] for s in seg]
            ok = (near(seg[0][1], u, max(1.0, u * 0.6))
                  and near(seg[2][1], 3 * u, max(2.0, u * 1.5))
                  and near(seg[3][1], u, max(1.0, u * 0.6))
                  and near(seg[4][1], u, max(1.0, u * 0.6))
                  # 中间黑块必须是最宽的一段
                  and widths[2] >= max(widths[0], widths[4]))
            if ok:
                x_start = sum(s[1] for s in rs[:i])
                hits.append((y, x_start, u))
                # ★ 不 break —— 一行里可能有多个候选（三个 finder 可能同一行）

    # ── 把 hits 聚成 finder（按「连续多行 + 同一 x」聚类） ──
    #  真正的 finder 中心行会**连续多行**命中同一 x（7 模块高的方块）。
    #  数据区偶然命中的一般只有 1~3 行 → 用行数阈值把它们排除。
    #  ★ 一行可能有多个命中（三个 finder 同一行）→ 按 x 分桶再按行连号。
    buckets: dict[int, list[tuple[int, int, int]]] = {}
    for h_ in hits:
        buckets.setdefault(h_[1], []).append(h_)

    wide = []
    for x, lst in buckets.items():
        lst.sort()
        run: list[tuple[int, int, int]] = []
        for h_ in lst:
            if run and h_[0] - run[-1][0] <= 1:
                run.append(h_)
            else:
                if len(run) >= 5:
                    ys = [r[0] for r in run]
                    wide.append((sum(ys) // len(ys), x, run[0][2]))
                run = [h_]
        if len(run) >= 5:
            ys = [r[0] for r in run]
            wide.append((sum(ys) // len(ys), x, run[0][2]))

    # ── 静区检查 ─────────────────────────────────────────
    quiet = True
    for x in range(w):
        if B(x, 0) or B(x, h - 1):
            quiet = False
            break
    for y in range(h):
        if B(0, y) or B(w - 1, y):
            quiet = False
            break

    # ── 判定三个角的位置分布 ──────────────────────────────
    #   左上、右上、左下 各一个
    def classify(cands):
        if not cands:
            return 0
        mx = max(c[1] for c in cands)
        my = max(c[0] for c in cands)
        tol = max(8, mx // 3)
        tl = sum(1 for c in cands if c[1] < tol and c[0] < tol)
        tr = sum(1 for c in cands if c[1] > mx - tol and c[0] < tol)
        bl = sum(1 for c in cands if c[1] < tol and c[0] > my - tol)
        return min(tl, 1) + min(tr, 1) + min(bl, 1)

    corners = classify(wide)

    return {
        "size": f"{w}x{h}",
        "dark_ratio": round(ratio, 4),
        "ratio_ok": 0.15 <= ratio <= 0.60,
        "finder_groups": len(wide),
        "corners_found": corners,
        "quiet_zone": quiet,
        "finders_ok": corners >= 3,
        "scannable": (0.15 <= ratio <= 0.60) and corners >= 3 and quiet,
    }


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    raw = decode(sys.argv[1])
    res = analyse(raw)
    for k, v in res.items():
        print(f"{k:>16}: {v}")
    print()
    print("✅ 二维码可扫（finder pattern 齐全 + 黑白比例合理 + 有静区）"
          if res["scannable"] else "❌ 二维码不可扫")
    return 0 if res["scannable"] else 1


if __name__ == "__main__":
    sys.exit(main())
