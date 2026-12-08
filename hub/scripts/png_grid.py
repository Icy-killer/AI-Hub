#!/usr/bin/env python3
"""PNG 像素采样（纯 zlib + struct 手写解码，不依赖 Pillow）。

用途：在**不能看图**的环境里，用数值证明「这页是浅色扁平」。

用法:
    .venv/bin/python hub/scripts/png_grid.py <png> [--cols 6] [--rows 4]
输出:
    每格中心点的 RGB、亮度(0-255)、以及整图亮度直方图统计。
"""
from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path


def read_png(path: str) -> tuple[int, int, list[list[tuple[int, int, int]]]]:
    data = Path(path).read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos = 8
    idat = bytearray()
    w = h = bitdepth = colortype = None
    plte = b""
    trns = b""
    while pos < len(data):
        (ln,) = struct.unpack(">I", data[pos:pos + 4])
        typ = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if typ == b"IHDR":
            w, h, bitdepth, colortype, _, _, interlace = struct.unpack(">IIBBBBB", body)
            if interlace:
                raise ValueError("interlaced PNG unsupported")
        elif typ == b"PLTE":
            plte = body
        elif typ == b"tRNS":
            trns = body
        elif typ == b"IDAT":
            idat += body
        elif typ == b"IEND":
            break
    if bitdepth != 8:
        raise ValueError(f"bit depth {bitdepth} unsupported")
    nch = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[colortype]
    raw = zlib.decompress(bytes(idat))
    stride = w * nch
    out: list[bytearray] = []
    prev = bytearray(stride)
    p = 0
    for _ in range(h):
        ft = raw[p]; p += 1
        line = bytearray(raw[p:p + stride]); p += stride
        if ft == 1:
            for i in range(nch, stride):
                line[i] = (line[i] + line[i - nch]) & 0xFF
        elif ft == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ft == 3:
            for i in range(stride):
                a = line[i - nch] if i >= nch else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 0xFF
        elif ft == 4:
            for i in range(stride):
                a = line[i - nch] if i >= nch else 0
                b = prev[i]
                c = prev[i - nch] if i >= nch else 0
                pp = a + b - c
                pa, pb, pc = abs(pp - a), abs(pp - b), abs(pp - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 0xFF
        out.append(line)
        prev = line
    # 归一化成 RGB 行
    rows: list[list[tuple[int, int, int]]] = []
    for line in out:
        row: list[tuple[int, int, int]] = []
        for x in range(w):
            px = line[x * nch:(x + 1) * nch]
            if colortype == 0:
                g = px[0]; row.append((g, g, g))
            elif colortype == 2:
                row.append((px[0], px[1], px[2]))
            elif colortype == 3:
                i = px[0]
                row.append((plte[i * 3], plte[i * 3 + 1], plte[i * 3 + 2]))
            elif colortype == 4:
                g = px[0]; row.append((g, g, g))
            else:
                row.append((px[0], px[1], px[2]))
        rows.append(row)
    return w, h, rows


def lum(c: tuple[int, int, int]) -> float:
    r, g, b = c
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def main() -> None:
    path = sys.argv[1]
    cols, rowsn = 6, 4
    args = sys.argv[2:]
    for i, a in enumerate(args):
        if a == "--cols":
            cols = int(args[i + 1])
        if a == "--rows":
            rowsn = int(args[i + 1])
    w, h, rows = read_png(path)
    print(f"# {path}  {w}x{h}  grid {cols}x{rowsn}")
    grid: list[list[tuple[int, int, int]]] = []
    for ry in range(rowsn):
        line = []
        for rx in range(cols):
            x = min(w - 1, int((rx + 0.5) * w / cols))
            y = min(h - 1, int((ry + 0.5) * h / rowsn))
            line.append(rows[y][x])
        grid.append(line)
    for ry, line in enumerate(grid):
        cells = []
        for (r, g, b) in line:
            cells.append(f"#{r:02X}{g:02X}{b:02X}({lum((r, g, b)):.0f})")
        print(f"  row{ry}: " + "  ".join(cells))
    # 全图统计
    lums = []
    step = max(1, (w * h) // 40000)
    for y in range(0, h, max(1, h // 400)):
        for x in range(0, w, max(1, w // 400)):
            lums.append(lum(rows[y][x]))
    lums.sort()
    n = len(lums)
    dark = sum(1 for v in lums if v < 90)
    mid = sum(1 for v in lums if 90 <= v < 160)
    light = sum(1 for v in lums if v >= 160)
    print(f"  全图亮度: min={lums[0]:.0f} p10={lums[n//10]:.0f} 中位={lums[n//2]:.0f} "
          f"p90={lums[n*9//10]:.0f} max={lums[-1]:.0f}")
    print(f"  像素占比: 暗(<90)={dark/n*100:.1f}%  中(90-160)={mid/n*100:.1f}%  "
          f"亮(>=160)={light/n*100:.1f}%")


if __name__ == "__main__":
    main()
