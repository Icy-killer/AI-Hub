#!/usr/bin/env python3
"""独立像素分析器：对给定 PNG 输出颜色多样性 / 边缘复杂度 / 主色占比。"""
import json
import struct
import sys
import zlib
from pathlib import Path


def read_png_rgb(path):
    data = Path(path).read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos, idat, w, h, bitdepth, colortype = 8, bytearray(), 0, 0, 0, 0
    plte = b""
    while pos < len(data):
        (ln,) = struct.unpack(">I", data[pos:pos + 4])
        typ = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if typ == b"IHDR":
            w, h, bitdepth, colortype = struct.unpack(">IIBB", body[:10])
        elif typ == b"PLTE":
            plte = body
        elif typ == b"IDAT":
            idat += body
        elif typ == b"IEND":
            break
    raw = zlib.decompress(bytes(idat))
    nch = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(colortype, 3)
    bpp = nch * (bitdepth // 8)
    stride = w * bpp
    out = bytearray(h * stride)
    prev = bytearray(stride)
    p = 0
    for y in range(h):
        ft = raw[p]; p += 1
        line = bytearray(raw[p:p + stride]); p += stride
        if ft == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif ft == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ft == 3:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 0xFF
        elif ft == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 0xFF
        out[y * stride:(y + 1) * stride] = line
        prev = line
    px = []
    for y in range(h):
        row = []
        base = y * stride
        for x in range(w):
            o = base + x * bpp
            if colortype == 3:
                idx = out[o]
                row.append((plte[idx * 3], plte[idx * 3 + 1], plte[idx * 3 + 2]))
            elif colortype in (0, 4):
                g = out[o]; row.append((g, g, g))
            else:
                row.append((out[o], out[o + 1], out[o + 2]))
        px.append(row)
    return w, h, px


def image_stats(path):
    w, h, px = read_png_rgb(path)
    colors, lum_sum, n = set(), 0, 0
    for y in range(0, h, 2):
        row = px[y]
        for x in range(0, w, 2):
            r, g, b = row[x]
            colors.add((r >> 3, g >> 3, b >> 3))
            lum_sum += (r * 299 + g * 587 + b * 114) // 1000
            n += 1
    tot, cnt = 0, 0
    for y in range(0, h, 3):
        row = px[y]
        for x in range(0, w - 3, 3):
            a, b = row[x], row[x + 3]
            la = (a[0] * 299 + a[1] * 587 + a[2] * 114) // 1000
            lb = (b[0] * 299 + b[1] * 587 + b[2] * 114) // 1000
            tot += abs(la - lb); cnt += 1
    edge = tot / max(1, cnt)
    freq = {}
    for y in range(0, h, 2):
        row = px[y]
        for x in range(0, w, 2):
            r, g, b = row[x]
            k = (r >> 3, g >> 3, b >> 3)
            freq[k] = freq.get(k, 0) + 1
    top = max(freq.values()) / max(1, n)
    return {
        "path": str(path), "size": f"{w}x{h}",
        "unique_colors": len(colors),
        "mean_luma": round(lum_sum / max(1, n), 1),
        "edge_complexity": round(edge, 2),
        "dominant_color_ratio": round(top, 3),
    }


if __name__ == "__main__":
    for p in sys.argv[1:]:
        try:
            print(json.dumps(image_stats(p), ensure_ascii=False, indent=2))
        except Exception as e:
            print(f"{p}: ERROR {e}")
