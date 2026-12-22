"""Genera assets/icon.ico y assets/icon.png con el estilo de líneas de luz.

Python puro: dibuja con campos de distancia (brillo = decae con la distancia
al trazo) y escribe los PNG a mano con zlib.
"""

import math
import os
import struct
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "assets")

BG = (5, 7, 13)
GRID = (159, 220, 255)
X_COLOR = (61, 232, 255)
O_COLOR = (255, 92, 158)


def seg_dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def render(size):
    s = size
    w = max(0.9, s * 0.028)          # medio ancho del trazo
    glow = max(1.2, s * 0.045)       # alcance del brillo
    shapes = []                      # (función distancia, color, intensidad)

    a, b = s * 0.37, s * 0.63
    lo, hi = s * 0.12, s * 0.88
    for p in (a, b):
        shapes.append((lambda x, y, p=p: seg_dist(x, y, p, lo, p, hi), GRID, 0.55))
        shapes.append((lambda x, y, p=p: seg_dist(x, y, lo, p, hi, p), GRID, 0.55))

    # X arriba a la izquierda, O abajo a la derecha.
    cx, cy, d = s * 0.245, s * 0.245, s * 0.075
    shapes.append((lambda x, y: min(seg_dist(x, y, cx - d, cy - d, cx + d, cy + d),
                                    seg_dist(x, y, cx + d, cy - d, cx - d, cy + d)), X_COLOR, 1.0))
    ox, oy, r = s * 0.755, s * 0.755, s * 0.085
    shapes.append((lambda x, y: abs(math.hypot(x - ox, y - oy) - r), O_COLOR, 1.0))

    corner = s * 0.18
    rows = []
    for j in range(s):
        row = bytearray([0])  # filtro PNG "none"
        for i in range(s):
            x, y = i + 0.5, j + 0.5
            # Fondo: cuadrado redondeado con antialias.
            qx = max(abs(x - s / 2) - (s / 2 - corner), 0)
            qy = max(abs(y - s / 2) - (s / 2 - corner), 0)
            edge = math.hypot(qx, qy) - corner
            alpha = max(0.0, min(1.0, 0.5 - edge))
            r_, g_, b_ = BG
            for dist, col, k in shapes:
                dd = dist(x, y)
                core = max(0.0, min(1.0, w + 0.5 - dd))
                halo = math.exp(-max(0.0, dd - w) / glow) * 0.45
                v = k * max(core, halo)
                white = core * 0.45 * k
                r_ += (col[0] + (255 - col[0]) * white) * v
                g_ += (col[1] + (255 - col[1]) * white) * v
                b_ += (col[2] + (255 - col[2]) * white) * v
            row += bytes((min(255, int(r_)), min(255, int(g_)), min(255, int(b_)), int(alpha * 255)))
        rows.append(bytes(row))
    return png(s, s, b"".join(rows))


def png(w, h, raw):
    def chunk(kind, data):
        c = struct.pack(">I", len(data)) + kind + data
        return c + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9))
            + chunk(b"IEND", b""))


def ico(images):
    """ICO con imágenes PNG embebidas (soportado desde Windows Vista)."""
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, blobs = b"", b""
    for size, data in images:
        dim = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
        blobs += data
    return header + entries + blobs


def main():
    os.makedirs(OUT, exist_ok=True)
    images = [(s, render(s)) for s in (16, 24, 32, 48, 64, 128, 256)]
    with open(os.path.join(OUT, "icon.ico"), "wb") as f:
        f.write(ico(images))
    with open(os.path.join(OUT, "icon.png"), "wb") as f:
        f.write(dict(images)[64])
    print("ícono generado en", OUT)


if __name__ == "__main__":
    main()
