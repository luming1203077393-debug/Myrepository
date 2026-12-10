# -*- coding: utf-8 -*-
"""生成 app.ico（纯标准库，不依赖 Pillow）—— 圆角绿底 + 白色对勾"""
import math
import os
import struct

S = 64          # 输出尺寸
SS = 4          # 超采样倍数
GREEN = (22, 163, 74)
WHITE = (255, 255, 255)


def rounded_alpha(x, y, w, h, r):
    """圆角矩形的覆盖率，x/y 为像素中心坐标"""
    cx = min(max(x, r), w - r)
    cy = min(max(y, r), h - r)
    d = math.hypot(x - cx, y - cy)
    return max(0.0, min(1.0, r - d + 0.5))


def seg_dist(px, py, ax, ay, bx, by):
    vx, vy = bx - ax, by - ay
    wx, wy = px - ax, py - ay
    t = 0.0 if (vx * vx + vy * vy) == 0 else max(0.0, min(1.0, (wx * vx + wy * vy) / (vx * vx + vy * vy)))
    return math.hypot(px - (ax + t * vx), py - (ay + t * vy))


def render(size):
    px = []
    for y in range(size):
        row = []
        for x in range(size):
            cx, cy = x + 0.5, y + 0.5
            a = rounded_alpha(cx, cy, size, size, size * 0.22)
            col = GREEN
            # 对勾：两段粗线
            t = size * 0.075                      # 半线宽
            d1 = seg_dist(cx, cy, size * 0.28, size * 0.53, size * 0.44, size * 0.68)
            d2 = seg_dist(cx, cy, size * 0.44, size * 0.68, size * 0.73, size * 0.34)
            d = min(d1, d2)
            if d < t + 0.5:
                k = max(0.0, min(1.0, (t + 0.5 - d)))
                col = tuple(round(GREEN[i] + (WHITE[i] - GREEN[i]) * k) for i in range(3))
            row.append((col[0], col[1], col[2], round(a * 255)))
        px.append(row)
    return px


def downsample(px, ss, out):
    res = []
    n = ss * ss
    for y in range(out):
        row = []
        for x in range(out):
            r = g = b = a = 0
            for dy in range(ss):
                for dx in range(ss):
                    p = px[y * ss + dy][x * ss + dx]
                    r += p[0] * p[3]
                    g += p[1] * p[3]
                    b += p[2] * p[3]
                    a += p[3]
            if a:
                row.append((round(r / a), round(g / a), round(b / a), round(a / n)))
            else:
                row.append((0, 0, 0, 0))
        res.append(row)
    return res


def write_ico(path, imgs):
    n = len(imgs)
    header = struct.pack("<HHH", 0, 1, n)
    entries, blobs, offset = b"", [], 6 + 16 * n
    for size, px in imgs:
        xor = bytearray()
        for y in range(size - 1, -1, -1):          # bottom-up
            for x in range(size):
                r, g, b, a = px[y][x]
                xor += bytes((b, g, r, a))
        mask_row = ((size + 31) // 32) * 4
        and_mask = bytes(mask_row * size)           # 全 0 = 不透明
        dib = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, 0, 0, 0, 0, 0) \
            + bytes(xor) + and_mask
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32,
                               len(dib), offset)
        offset += len(dib)
        blobs.append(dib)
    with open(path, "wb") as f:
        f.write(header + entries + b"".join(blobs))


def write_png(path, px, size):
    import zlib
    raw = b""
    for y in range(size):
        raw += b"\x00" + b"".join(bytes(p[:3]) + bytes((p[3],)) for p in px[y])
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 9))
    png += chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    imgs = []
    for size in (16, 32, 48, 64, 128, 256):
        big = render(size * SS)
        imgs.append((size, downsample(big, SS, size)))
    out = os.path.join(here, "app.ico")
    write_ico(out, imgs)
    print("生成", out, os.path.getsize(out), "bytes")
    write_png(os.path.join(here, "app_icon_preview.png"), imgs[-1][1], 256)
    print("预览图 app_icon_preview.png")
