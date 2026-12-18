"""Generate the app icons (PNG) without external dependencies.

Design: blue rounded background with a 2x2 grid of answer tiles, the
top-left tile marked with a check. Run: python tools/make_icons.py
"""

import pathlib
import struct
import zlib

OUT = pathlib.Path(__file__).resolve().parent.parent / "static" / "icons"

BG = (59, 91, 219)
TILES = [(255, 255, 255), (12, 166, 120), (240, 140, 0), (174, 62, 201)]
CHECK = (43, 147, 72)


def png(path, w, h, pixels):
    raw = b"".join(b"\x00" + bytes(c for px in row for c in px) for row in pixels)

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    data += chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
    path.write_bytes(data)


def inside_rounded(x, y, x0, y0, x1, y1, r):
    if not (x0 <= x < x1 and y0 <= y < y1):
        return False
    cx = min(max(x, x0 + r), x1 - r - 1)
    cy = min(max(y, y0 + r), y1 - r - 1)
    return (x - cx) ** 2 + (y - cy) ** 2 <= r * r


def near_segment(px, py, ax, ay, bx, by, width):
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    qx, qy = ax + t * dx, ay + t * dy
    return (px - qx) ** 2 + (py - qy) ** 2 <= width * width


def icon(size):
    s = size / 100.0
    pad, gap = 18 * s, 6 * s
    tile = (100 * s - 2 * pad - gap) / 2
    rows = []
    for y in range(size):
        row = []
        for x in range(size):
            color = BG
            for k in range(4):
                tx = pad + (k % 2) * (tile + gap)
                ty = pad + (k // 2) * (tile + gap)
                if inside_rounded(x, y, tx, ty, tx + tile, ty + tile, 5 * s):
                    color = TILES[k]
                    if k == 0 and (
                        near_segment(x, y, tx + tile * .22, ty + tile * .52, tx + tile * .42, ty + tile * .72, 3.2 * s)
                        or near_segment(x, y, tx + tile * .42, ty + tile * .72, tx + tile * .78, ty + tile * .30, 3.2 * s)
                    ):
                        color = CHECK
            row.append(color)
        rows.append(row)
    return rows


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for size in (180, 192, 512):
        png(OUT / f"icon-{size}.png", size, size, icon(size))
        print("wrote", OUT / f"icon-{size}.png")
