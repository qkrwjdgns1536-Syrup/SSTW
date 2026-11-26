# -*- coding: utf-8 -*-
"""순수 Python으로 앱 아이콘(icon.ico)을 생성한다. (외부 의존 없음)"""
import binascii
import os
import struct
import zlib

S = 256  # 마스터 캔버스


def clamp(v, lo=0.0, hi=1.0):
    return max(lo, min(hi, v))


def smooth(edge0, edge1, x):
    t = clamp((x - edge0) / (edge1 - edge0))
    return t * t * (3 - 2 * t)


def rounded_rect_alpha(x, y, x1, y1, x2, y2, r):
    # 사인 부호 기반 SDF
    cx = (x1 + x2) / 2
    cy = (y1 + y2) / 2
    hw = (x2 - x1) / 2 - r
    hh = (y2 - y1) / 2 - r
    dx = abs(x - cx) - hw
    dy = abs(y - cy) - hh
    d = (max(dx, 0.0) ** 2 + max(dy, 0.0) ** 2) ** 0.5 + min(max(dx, dy), 0.0) - r
    return smooth(1.0, -1.0, d)


def circle_alpha(x, y, cx, cy, r):
    d = ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5 - r
    return smooth(1.0, -1.0, d)


def ring_alpha(x, y, cx, cy, r, w):
    d = abs(((x - cx) ** 2 + (y - cy) ** 2) ** 0.5 - r)
    return smooth(w / 2 + 1.0, w / 2 - 1.0, d)


def seg_alpha(x, y, x1, y1, x2, y2, w):
    vx, vy = x2 - x1, y2 - y1
    L2 = vx * vx + vy * vy
    t = 0.0 if L2 == 0 else clamp(((x - x1) * vx + (y - y1) * vy) / L2)
    px, py = x1 + t * vx, y1 + t * vy
    d = ((x - px) ** 2 + (y - py) ** 2) ** 0.5 - w / 2
    return smooth(1.0, -1.0, d)


def over(dst, color, a):
    r, g, b = color
    dr, dg, db, da = dst
    na = a + da * (1 - a)
    if na <= 0:
        return (0, 0, 0, 0)
    nr = (r * a + dr * da * (1 - a)) / na
    ng = (g * a + dg * da * (1 - a)) / na
    nb = (b * a + db * da * (1 - a)) / na
    return (nr, ng, nb, na)


def draw_master():
    C_BG = (0x20, 0x22, 0x2C)
    C_BG2 = (0x2A, 0x2D, 0x3A)
    C_ACC = (0xF5, 0xC5, 0x42)
    C_WHITE = (0xF2, 0xF4, 0xF8)

    cx = cy = S / 2
    ring_r, ring_w = 86, 16
    px = []
    for y in range(S):
        row = []
        for x in range(S):
            c = (0.0, 0.0, 0.0, 0.0)
            # 둥근 사각 타일
            a_tile = rounded_rect_alpha(x + 0.5, y + 0.5, 8, 8, S - 8, S - 8, 58)
            c = over(c, C_BG, a_tile)
            # 시계 링
            a_ring = ring_alpha(x + 0.5, y + 0.5, cx, cy, ring_r, ring_w)
            c = over(c, C_ACC, a_ring * a_tile)
            # 안쪽 원판 (약간 밝게)
            a_face = circle_alpha(x + 0.5, y + 0.5, cx, cy, ring_r - ring_w / 2)
            c = over(c, C_BG2, a_face * 0.6 * a_tile)
            # 시계 눈금 (12/3/6/9)
            for ang in range(4):
                import math
                th = math.radians(90 * ang)
                tx = cx + math.cos(th) * (ring_r - ring_w - 12)
                ty = cy - math.sin(th) * (ring_r - ring_w - 12)
                a_t = circle_alpha(x + 0.5, y + 0.5, tx, ty, 8)
                c = over(c, C_ACC, a_t * a_tile)
            # 시침 (10시 방향) / 분침 (2시 방향)
            a_h = seg_alpha(x + 0.5, y + 0.5, cx, cy, cx - 34, cy - 34, 18)
            c = over(c, C_WHITE, a_h * a_tile)
            a_m = seg_alpha(x + 0.5, y + 0.5, cx, cy, cx + 48, cy - 14, 14)
            c = over(c, C_WHITE, a_m * a_tile)
            # 중심 점
            a_c = circle_alpha(x + 0.5, y + 0.5, cx, cy, 11)
            c = over(c, C_ACC, a_c * a_tile)
            row.append(c)
        px.append(row)
    return px


def resize(px, size):
    n = len(px)
    step = n / size
    out = []
    for y in range(size):
        row = []
        y0, y1 = int(y * step), max(int(y * step) + 1, int((y + 1) * step))
        for x in range(size):
            x0, x1 = int(x * step), max(int(x * step) + 1, int((x + 1) * step))
            rs = gs = bs = as_ = cnt = 0.0
            for yy in range(y0, min(y1, n)):
                for xx in range(x0, min(x1, n)):
                    r, g, b, a = px[yy][xx]
                    rs += r * a
                    gs += g * a
                    bs += b * a
                    as_ += a
                    cnt += 1
            if as_ <= 0:
                row.append((0, 0, 0, 0))
            else:
                row.append((int(rs / as_), int(gs / as_), int(bs / as_), int(as_ / cnt * 255)))
        out.append(row)
    return out


def png_bytes(px):
    size = len(px)
    raw = b""
    for row in px:
        raw += b"\x00"
        for r, g, b, a in row:
            raw += bytes((int(r), int(g), int(b), int(a)))

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", binascii.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
            chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def build_ico(images):
    count = len(images)
    out = struct.pack("<HHH", 0, 1, count)
    offset = 6 + 16 * count
    entries = b""
    data = b""
    for size, png in images:
        dim = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png), offset)
        offset += len(png)
        data += png
    return out + entries + data


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    assets = os.path.join(os.path.dirname(here), "assets")
    os.makedirs(assets, exist_ok=True)

    master = draw_master()
    sizes = [16, 24, 32, 48, 64, 128, 256]
    images = []
    for s in sizes:
        px = resize(master, s)
        images.append((s, png_bytes(px)))

    ico = build_ico(images)
    ico_path = os.path.join(assets, "icon.ico")
    with open(ico_path, "wb") as f:
        f.write(ico)
    with open(os.path.join(assets, "icon.png"), "wb") as f:
        f.write(images[-1][1])
    print("icon.ico written:", ico_path, f"({len(ico)} bytes)")


if __name__ == "__main__":
    main()
