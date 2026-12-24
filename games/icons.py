"""Íconos de luz de cada juego para el selector de la sala."""

from core.fx import glow_arc, glow_circle, glow_dot, glow_lines, mix
from core.theme import BG, GRID, P_COLOR

X, O = P_COLOR


def tateti(c, s):
    m, k = s * 0.14, (s - s * 0.28) / 3
    lines = []
    for i in (1, 2):
        p = m + i * k
        lines += [(p, m, p, s - m), (m, p, s - m, p)]
    glow_lines(c, lines, GRID, 1.5, 0.6)
    cx, cy, d = m + k / 2, m + k / 2, k * 0.22
    glow_lines(c, [(cx - d, cy - d, cx + d, cy + d), (cx + d, cy - d, cx - d, cy + d)], X, 2)
    glow_arc(c, m + k * 1.5, m + k * 1.5, k * 0.24, 90, -359.9, O, 2)
    cx = cy = m + k * 2.5
    glow_lines(c, [(cx - d, cy - d, cx + d, cy + d), (cx + d, cy - d, cx - d, cy + d)], X, 2)


def cuatro(c, s):
    m = s * 0.14
    cols, rows = 4, 4
    k = (s - 2 * m) / cols
    glow_lines(c, [(m - 3, m, m - 3, s - m + 3), (s - m + 3, m, s - m + 3, s - m + 3),
                   (m - 3, s - m + 3, s - m + 3, s - m + 3)], GRID, 1.5, 0.55)
    discs = {(3, 0): O, (3, 1): X, (3, 2): X, (2, 1): O, (2, 2): X, (1, 2): O, (3, 3): O}
    for r in range(rows):
        for col in range(cols):
            cx, cy = m + (col + 0.5) * k, m + (r + 0.5) * k
            rr = k * 0.32
            color = discs.get((r, col))
            if color:
                c.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, fill=mix(BG, color, 0.16),
                              outline="")
                glow_circle(c, cx, cy, rr, color, 1.5)
            else:
                c.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, outline=mix(BG, GRID, 0.14))


def dots(c, s):
    m, n = s * 0.16, 3
    k = (s - 2 * m) / n
    pt = lambda r, col: (m + col * k, m + r * k)
    c.create_rectangle(*pt(0, 0), *pt(1, 1), fill=mix(BG, X, 0.14), outline="")
    c.create_rectangle(*pt(1, 1), *pt(2, 2), fill=mix(BG, O, 0.14), outline="")
    glow_lines(c, [(*pt(0, 0), *pt(0, 1)), (*pt(1, 0), *pt(1, 1)), (*pt(0, 0), *pt(1, 0)),
                   (*pt(0, 1), *pt(1, 1)), (*pt(0, 2), *pt(0, 3))], X, 1.5, 0.9)
    glow_lines(c, [(*pt(1, 1), *pt(1, 2)), (*pt(2, 1), *pt(2, 2)), (*pt(1, 2), *pt(2, 2)),
                   (*pt(2, 1), *pt(1, 1)), (*pt(3, 0), *pt(3, 1)), (*pt(2, 3), *pt(3, 3))],
               O, 1.5, 0.9)
    for r in range(n + 1):
        for col in range(n + 1):
            glow_dot(c, *pt(r, col), 2, GRID, 0.8)


def minas(c, s):
    m, n = s * 0.12, 5
    k = (s - 2 * m) / n
    opened = {(0, 0): 1, (0, 1): 1, (1, 0): 2, (1, 1): None, (2, 0): None, (2, 1): 3,
              (3, 0): 1, (0, 3): 2, (4, 4): 1, (4, 3): None}
    mines = {(1, 2): X, (3, 2): O, (2, 4): X}
    colors = {1: "#6fb6ff", 2: "#6be3a4", 3: "#ffcf6b"}
    for r in range(n):
        for col in range(n):
            x, y = m + col * k, m + r * k
            box = (x + 1, y + 1, x + k - 1, y + k - 1)
            if (r, col) in mines:
                color = mines[(r, col)]
                c.create_rectangle(*box, fill=mix(BG, color, 0.16), outline="")
                glow_dot(c, x + k / 2, y + k / 2, k * 0.14, color)
            elif (r, col) in opened:
                c.create_rectangle(*box, fill="#070a11", outline="")
                v = opened[(r, col)]
                if v:
                    c.create_text(x + k / 2, y + k / 2, text=str(v), fill=colors[v],
                                  font=("Segoe UI", max(7, int(k * 0.42)), "bold"))
            else:
                c.create_rectangle(*box, fill="#0c131d", outline="#172231")


def rompemuros(c, s):
    m = s * 0.12
    k = (s - 2 * m) / 6
    glow_lines(c, [(m - 2, m - 4, m - 2, s - m + 4), (s - m + 2, m - 4, s - m + 2, s - m + 4)],
               GRID, 1.5, 0.55)
    for i in range(6):                       # muros de cada lado, con un hueco
        x = m + i * k
        if i != 2:
            c.create_rectangle(x + 1, m, x + k - 1, m + k * 0.3, fill=mix(BG, O, 0.3),
                               outline=mix(BG, O, 0.8))
        if i != 4:
            c.create_rectangle(x + 1, s - m - k * 0.3, x + k - 1, s - m, fill=mix(BG, X, 0.3),
                               outline=mix(BG, X, 0.8))
    for r, row in enumerate(("011110", "110011")):   # ladrillos del centro
        for i, ch in enumerate(row):
            if ch == "1":
                x, y = m + i * k, s / 2 - k * 0.55 + r * k * 0.6
                c.create_rectangle(x + 2, y, x + k - 2, y + k * 0.45,
                                   fill=mix(BG, GRID, 0.2), outline=mix(BG, GRID, 0.7))
    glow_lines(c, [(s * 0.3, s - m - k * 1.1, s * 0.52, s - m - k * 1.1)], X, 2.5)
    glow_lines(c, [(s * 0.5, m + k * 1.1, s * 0.72, m + k * 1.1)], O, 2.5)
    glow_dot(c, s * 0.62, s * 0.66, s * 0.03, X)


def motos(c, s):
    m = s * 0.12
    k = (s - 2 * m) / 12
    faint = mix(BG, GRID, 0.08)
    for i in range(3, 12, 3):
        c.create_line(m + i * k, m, m + i * k, s - m, fill=faint)
        c.create_line(m, m + i * k, s - m, m + i * k, fill=faint)
    c.create_rectangle(m, m, s - m, s - m, outline=mix(BG, GRID, 0.4))
    pt = lambda x, y: (m + (x + 0.5) * k, m + (y + 0.5) * k)
    cyan = [(1, 8), (5, 8), (5, 3), (9, 3), (9, 5)]
    pink = [(11, 6), (7, 6), (7, 10), (3, 10)]
    for path, color in ((cyan, X), (pink, O)):
        lines = [(*pt(*a), *pt(*b)) for a, b in zip(path, path[1:])]
        glow_lines(c, lines, color, 2)
        glow_dot(c, *pt(*path[-1]), k * 0.45, color)


def hockey(c, s):
    m = s * 0.12
    w, h = s - 2 * m, s - 2 * m
    g = w * 0.36
    cx = s / 2
    glow_lines(c, [(m, m, m, s - m), (s - m, m, s - m, s - m),
                   (m, m, cx - g / 2, m), (cx + g / 2, m, s - m, m),
                   (m, s - m, cx - g / 2, s - m), (cx + g / 2, s - m, s - m, s - m)],
               GRID, 1.5, 0.55)
    glow_lines(c, [(cx - g / 2, m, cx + g / 2, m)], O, 1.2, 0.5)
    glow_lines(c, [(cx - g / 2, s - m, cx + g / 2, s - m)], X, 1.2, 0.5)
    faint = mix(BG, GRID, 0.18)
    c.create_line(m, s / 2, s - m, s / 2, fill=faint)
    r = w * 0.16
    c.create_oval(cx - r, s / 2 - r, cx + r, s / 2 + r, outline=faint)
    for x, y, color, r in ((s * 0.42, s * 0.76, X, w * 0.085), (s * 0.6, s * 0.24, O, w * 0.085)):
        c.create_oval(x - r * 1.5, y - r * 1.5, x + r * 1.5, y + r * 1.5, fill=mix(BG, color, 0.15),
                      outline="")
        c.create_oval(x - r, y - r, x + r, y + r, fill=color, outline="")
        c.create_oval(x - r * 0.4, y - r * 0.4, x + r * 0.4, y + r * 0.4,
                      fill=mix(color, "#ffffff", 0.6), outline="")
    glow_dot(c, s * 0.5, s * 0.6, w * 0.05, "#e8f4ff")


def artilleria(c, s):
    import math as _m
    m = s * 0.08
    ground = [(x, s * 0.72 - s * 0.16 * _m.sin(x / s * 5.2 + 0.4) - s * 0.05 * _m.sin(x / s * 13))
              for x in range(int(m), int(s - m) + 1, 4)]
    flat = [v for xy in ground for v in xy]
    c.create_polygon(*flat, s - m, s - m, m, s - m, fill=mix(BG, "#7fd4ff", 0.07), outline="")
    glow_lines(c, [(*a, *b) for a, b in zip(ground, ground[1:])], "#7fd4ff", 1.5, 0.7)

    def tank(x, color, ang):
        y = min(gy for gx, gy in ground if abs(gx - x) < 8)
        body = [(x - 9, y), (x + 9, y), (x + 6, y - 5), (x - 6, y - 5), (x - 9, y)]
        a = _m.radians(ang)
        lines = [(*p, *q) for p, q in zip(body, body[1:])]
        lines.append((x, y - 6, x + _m.cos(a) * 13, y - 6 - _m.sin(a) * 13))
        glow_lines(c, lines, color, 1.4, 0.8)
        return x + _m.cos(a) * 13, y - 6 - _m.sin(a) * 13

    sx, sy = tank(s * 0.2, X, 50)
    tank(s * 0.8, O, 135)
    arc = [(sx + i * 6, sy - i * 5.2 + i * i * 0.42) for i in range(0, 12)]
    for (x0, y0), (x1, y1) in zip(arc, arc[1:]):
        c.create_line(x0, y0, x1, y1, fill=mix(BG, X, 0.5), dash=(2, 3))
    glow_dot(c, *arc[-1], s * 0.022, "#ffd27a")


def escuadron(c, s):
    m = s * 0.1
    brick = "#ff9a5c"
    glow_lines(c, [(m, m, s - m, m), (s - m, m, s - m, s - m), (s - m, s - m, m, s - m),
                   (m, s - m, m, m)], GRID, 1.2, 0.45)
    b = s * 0.06
    for gx, gy in ((0.2, 0.46), (0.26, 0.46), (0.32, 0.46), (0.62, 0.46), (0.68, 0.46),
                   (0.74, 0.46), (0.2, 0.52), (0.74, 0.52)):
        x, y = s * gx, s * gy
        c.create_rectangle(x, y, x + b - 1, y + b - 1, fill=mix(BG, brick, 0.2),
                           outline=mix(BG, brick, 0.65))

    def tank(cx, cy, color, up):
        h = s * 0.065
        c.create_rectangle(cx - h - 3, cy - h - 3, cx + h + 3, cy + h + 3,
                           fill=mix(BG, color, 0.1), outline="")
        for side in (-1, 1):
            x = cx + side * (h - 0.5)
            c.create_line(x, cy - h, x, cy + h, fill=mix(BG, color, 0.7), width=2.5)
        k = h - 2.5
        c.create_rectangle(cx - k, cy - k, cx + k, cy + k, fill=mix(BG, color, 0.2),
                           outline=color, width=1.5)
        d = -1 if up else 1
        c.create_line(cx, cy, cx, cy + d * (h + 4), fill=mix(BG, color, 0.3), width=5,
                      capstyle="round")
        c.create_line(cx, cy, cx, cy + d * (h + 4), fill=mix(color, "#ffffff", 0.35),
                      width=2, capstyle="round")
        c.create_oval(cx - 2.5, cy - 2.5, cx + 2.5, cy + 2.5, fill=color, outline="")

    tank(s * 0.38, s * 0.78, X, True)
    tank(s * 0.62, s * 0.78, O, True)
    tank(s * 0.28, s * 0.24, "#c8ff6a", False)
    tank(s * 0.5, s * 0.24, "#ffd84d", False)
    tank(s * 0.72, s * 0.24, "#b48cff", False)
    c.create_line(s * 0.38, s * 0.6, s * 0.38, s * 0.66, fill=mix(BG, "#e8fbff", 0.4), width=2)
    glow_dot(c, s * 0.38, s * 0.6, s * 0.016, "#e8fbff")
    c.create_line(s * 0.5, s * 0.36, s * 0.5, s * 0.31, fill=mix(BG, "#ffb36b", 0.4), width=2)
    glow_dot(c, s * 0.5, s * 0.37, s * 0.016, "#ffb36b")


def nebulosa(c, s):
    import random as _r
    rng = _r.Random(3)
    m = s * 0.1
    glow_lines(c, [(m, m, s - m, m), (s - m, m, s - m, s - m), (s - m, s - m, m, s - m),
                   (m, s - m, m, m)], GRID, 1.2, 0.45)
    for _ in range(26):
        x, y = rng.uniform(m + 3, s - m - 3), rng.uniform(m + 3, s - m - 3)
        c.create_rectangle(x, y, x + 1.5, y + 1.5, fill="#5d6d8c", outline="")

    def poly(pts, cx, cy, color, k=0.2):
        flat = [v for px, py in pts for v in (cx + px, cy + py)]
        c.create_polygon(*flat, fill=mix(BG, color, k), outline=color, width=1.6)

    for gx, gy in ((0.3, 0.24), (0.5, 0.18), (0.7, 0.24)):
        cx, cy = s * gx, s * gy
        c.create_oval(cx - 10, cy - 10, cx + 10, cy + 10, fill=mix(BG, "#c8ff6a", 0.08),
                      outline="")
        poly([(-6, -4), (6, -4), (0, 7)], cx, cy, "#c8ff6a")
    for k, (bx, by) in enumerate(((0.44, 0.4), (0.56, 0.42), (0.5, 0.48))):
        r = 2.6
        x, y = s * bx, s * by
        c.create_oval(x - r, y - r, x + r, y + r, fill="#ffd9b0", outline="#ffb36b")
    for p, gx in ((0, 0.38), (1, 0.62)):
        color = X if p == 0 else O
        cx, cy = s * gx, s * 0.76
        c.create_oval(cx - 13, cy - 13, cx + 13, cy + 13, fill=mix(BG, color, 0.09), outline="")
        c.create_line(cx, cy + 5, cx, cy + 13, fill="#ffb36b", width=2.5, capstyle="round")
        poly([(0, -10), (8, 7), (0, 3), (-8, 7)], cx, cy, color, 0.22)
        c.create_line(cx, cy - 16, cx, cy - 24, fill=mix(color, "#ffffff", 0.5), width=2,
                      capstyle="round")


def batallon(c, s):
    """Dos islas sobre el agua, con tanques de los dos equipos y una saliente."""
    import math as _m
    terrain, water = "#7fd4ff", "#2f7dff"
    m = s * 0.06
    wy = s * 0.8
    c.create_rectangle(m, wy, s - m, s - m, fill=mix(BG, water, 0.2), outline="")
    glow_lines(c, [(m, wy, s - m, wy)], water, 1.2, 0.6)
    islands = []
    for cx, hw, peak in ((0.28, 0.24, 0.5), (0.74, 0.2, 0.42)):
        pts = []
        for k in range(0, 25):
            d = k / 12 - 1
            x = s * (cx + d * hw)
            y = s * (peak + (0.84 - peak) * abs(d) ** 3.2) - s * 0.012 * _m.sin(k * 1.7)
            pts.append((x, y))
        islands.append(pts)
        flat = [v for xy in pts for v in xy]
        c.create_polygon(*flat, fill=mix(BG, terrain, 0.12), outline="")
        glow_lines(c, [(*a, *b) for a, b in zip(pts, pts[1:])], terrain, 1.4, 0.7)
    # Saliente con cueva en la isla de la izquierda.
    cave = s * 0.035
    c.create_oval(s * 0.22 - cave * 1.6, s * 0.64 - cave, s * 0.22 + cave * 1.6, s * 0.64 + cave,
                  fill=BG, outline=mix(BG, terrain, 0.7))

    def tank(pts, frac, color, ang):
        x, y = pts[int(frac * (len(pts) - 1))]
        body = [(x - 7, y), (x + 7, y), (x + 5, y - 4), (x - 5, y - 4), (x - 7, y)]
        a = _m.radians(ang)
        lines = [(*p, *q) for p, q in zip(body, body[1:])]
        lines.append((x, y - 5, x + _m.cos(a) * 10, y - 5 - _m.sin(a) * 10))
        glow_lines(c, lines, color, 1.2, 0.8)

    tank(islands[0], 0.38, X, 45)
    tank(islands[0], 0.62, X, 30)
    tank(islands[1], 0.42, O, 140)
    tank(islands[1], 0.6, O, 120)
    arc = [(s * 0.5 + i * 4.5, s * 0.3 - i * 1.2 + i * i * 0.35) for i in range(-8, 9)]
    for (x0, y0), (x1, y1) in zip(arc, arc[1:]):
        c.create_line(x0, y0, x1, y1, fill=mix(BG, X, 0.5), dash=(2, 3))
    glow_dot(c, *arc[-1], s * 0.02, "#ffd27a")
