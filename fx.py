"""Efectos visuales: líneas de luz con brillo, animaciones y partículas.

tkinter no tiene blur ni transparencias, así que el brillo se simula
dibujando cada trazo varias veces: capas anchas y oscuras por fuera
(el halo) y una fina y clara en el centro (el núcleo).
"""

import math
import random
import time
import tkinter as tk
from functools import lru_cache

# ------------------------------------------------------------------ paleta

BG = "#05070d"
GRID = "#9fdcff"
X_COLOR = "#3de8ff"   # cian
O_COLOR = "#ff5c9e"   # rosa
TEXT = "#c3d2e0"
DIM = "#4b5d70"
FAINT = "#18222f"
WARN = "#ff6b6b"

MARK_COLOR = {"X": X_COLOR, "O": O_COLOR}


def _rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def mix(a, b, t):
    """Interpola entre dos colores hex (t=0 → a, t=1 → b)."""
    t = 0.0 if t < 0 else 1.0 if t > 1 else t
    ra, ga, ba = _rgb(a)
    rb, gb, bb = _rgb(b)
    return "#%02x%02x%02x" % (round(ra + (rb - ra) * t),
                              round(ga + (gb - ga) * t),
                              round(ba + (bb - ba) * t))


@lru_cache(maxsize=4096)
def glow_layers(color, width, strength):
    """Capas (color, ancho) de afuera hacia adentro para simular brillo."""
    s = strength
    return (
        (mix(BG, color, 0.06 * s), width + 18),
        (mix(BG, color, 0.12 * s), width + 11),
        (mix(BG, color, 0.26 * s), width + 6),
        (mix(BG, color, 0.85 * s), width + 1.5),
        (mix(BG, mix(color, "#ffffff", 0.6), min(1.0, s)), max(1.0, width * 0.55)),
    )


def _q(strength):
    # Cuantiza para aprovechar la caché de glow_layers.
    return round(max(0.0, strength) * 20) / 20


def glow_line(c, coords, color, width=3, strength=1.0):
    glow_lines(c, [coords], color, width, strength)


def glow_lines(c, lines, color, width=3, strength=1.0):
    """Varios trazos capa por capa, así un halo no tapa el núcleo de otro trazo."""
    if strength <= 0.01 or not lines:
        return
    for col, w in glow_layers(color, width, _q(strength)):
        for coords in lines:
            c.create_line(*coords, fill=col, width=w, capstyle="round", joinstyle="round")


def glow_arc(c, cx, cy, r, start, extent, color, width=3, strength=1.0):
    if strength <= 0.01 or abs(extent) < 0.5:
        return
    extent = max(-359.9, min(359.9, extent))
    for col, w in glow_layers(color, width, _q(strength)):
        c.create_arc(cx - r, cy - r, cx + r, cy + r, start=start, extent=extent,
                     style="arc", outline=col, width=w)


def ease_out(t):
    t = 0.0 if t < 0 else 1.0 if t > 1 else t
    return 1 - (1 - t) ** 3


def clamp01(t):
    return 0.0 if t < 0 else 1.0 if t > 1 else t


# ------------------------------------------------------------------ tablero

class BoardView:
    """Tablero animado. Lee el estado con `get_state()` en cada cuadro:

        {"game": Game, "hover": índice|None, "hover_mark": "X"|"O"|None}
    """

    FPS_MS = 25
    DRAW_X = 0.38   # segundos que tarda en trazarse una X
    DRAW_O = 0.48

    def __init__(self, parent, size, get_state, line_width=3, ambient=True):
        self.size = size
        self.margin = max(16, size // 16)
        self.cell = size / 3
        self.lw = line_width
        self.get_state = get_state
        total = size + 2 * self.margin
        self.canvas = tk.Canvas(parent, width=total, height=total, bg=BG,
                                highlightthickness=0)
        self.t0 = time.monotonic()
        self.grid_color = GRID
        self.placed_at = {}
        self.win_at = None
        self.particles = []
        self.ripples = []
        self.ambient = []
        if ambient:
            for _ in range(22):
                self.ambient.append(self._new_mote(random.uniform(0, total)))
        self._tick()

    # --- eventos del juego

    def reset(self):
        self.t0 = time.monotonic()
        self.placed_at.clear()
        self.win_at = None

    def placed(self, index, mark):
        now = time.monotonic()
        self.placed_at[index] = now
        cx, cy = self.center(index)
        self.ripples.append((cx, cy, now, MARK_COLOR[mark]))

    def won(self, game):
        self.win_at = time.monotonic()
        if not game.win_line:
            return
        color = MARK_COLOR[game.winner]
        (ax, ay), (bx, by) = self.center(game.win_line[0]), self.center(game.win_line[2])
        for _ in range(70):
            t = random.random()
            ang = random.uniform(0, 2 * math.pi)
            speed = random.uniform(20, 120)
            self.particles.append({
                "x": ax + (bx - ax) * t, "y": ay + (by - ay) * t,
                "vx": math.cos(ang) * speed, "vy": math.sin(ang) * speed,
                "born": self.win_at + t * 0.35, "life": random.uniform(0.7, 1.6),
                "color": color,
            })

    # --- geometría

    def center(self, index):
        m, c = self.margin, self.cell
        return m + (index % 3 + 0.5) * c, m + (index // 3 + 0.5) * c

    def cell_at(self, x, y):
        col = int((x - self.margin) // self.cell)
        row = int((y - self.margin) // self.cell)
        if 0 <= col < 3 and 0 <= row < 3:
            return row * 3 + col
        return None

    # --- animación

    def _new_mote(self, y=None):
        total = self.size + 2 * self.margin
        return {"x": random.uniform(0, total), "y": total + 5 if y is None else y,
                "vy": random.uniform(4, 12), "phase": random.uniform(0, 6.28),
                "r": random.choice((1, 1, 1.5, 2))}

    def _tick(self):
        try:
            if not self.canvas.winfo_exists():
                return
        except tk.TclError:
            return  # la ventana se cerró
        # Se reprograma antes de dibujar: un error en un cuadro no congela la animación.
        self.canvas.after(self.FPS_MS, self._tick)
        try:
            self.render()
        except tk.TclError:
            pass

    def render(self):
        c = self.canvas
        now = time.monotonic()
        st = self.get_state()
        game = st["game"]
        c.delete("all")
        dt = self.FPS_MS / 1000
        mg, s, cell = self.margin, self.size, self.cell

        # Polvo de luz flotando de fondo.
        for m in self.ambient:
            m["y"] -= m["vy"] * dt
            if m["y"] < -5:
                m.update(self._new_mote())
            a = 0.25 + 0.2 * math.sin(now * 1.3 + m["phase"])
            col = mix(BG, GRID, a)
            r = m["r"]
            c.create_oval(m["x"] - r, m["y"] - r, m["x"] + r, m["y"] + r, fill=col, outline="")

        # Ondas al jugar.
        alive = []
        for (x, y, born, color) in self.ripples:
            t = (now - born) / 0.7
            if t < 1:
                alive.append((x, y, born, color))
                r = cell * (0.18 + 0.4 * ease_out(t))
                glow_arc(c, x, y, r, 0, 359.9, color, 1, 0.55 * (1 - t))
        self.ripples = alive

        # Vista previa al pasar el mouse.
        hover, hover_mark = st.get("hover"), st.get("hover_mark")
        if hover is not None and hover_mark and not game.cells[hover]:
            pulse = 0.22 + 0.08 * math.sin(now * 4)
            self._draw_mark(c, hover, hover_mark, 1.0, pulse)

        # La grilla se tiñe suavemente con el color de quien juega.
        if game.over:
            target = MARK_COLOR[game.winner] if game.winner else GRID
            target = mix(GRID, target, 0.4)
        else:
            target = mix(GRID, MARK_COLOR[game.turn], 0.35)
        self.grid_color = mix(self.grid_color, target, 0.08)

        breath = 0.62 + 0.1 * math.sin(now * 1.5)
        intro = now - self.t0
        inset = 10
        mid = mg + s / 2
        grid = []
        for k in (1, 2):
            pos = mg + k * cell
            p = ease_out((intro - 0.12 * k) / 0.7)
            if p > 0:
                half = (s / 2 - inset) * p
                grid.append((pos, mid - half, pos, mid + half))
            p2 = ease_out((intro - 0.12 * k - 0.15) / 0.7)
            if p2 > 0:
                half = (s / 2 - inset) * p2
                grid.append((mid - half, pos, mid + half, pos))
        glow_lines(c, grid, self.grid_color, self.lw - 1, breath)

        # Fichas.
        win_t = now - self.win_at if self.win_at else None
        for i, mark in enumerate(game.cells):
            if not mark:
                continue
            dur = self.DRAW_X if mark == "X" else self.DRAW_O
            born = self.placed_at.get(i)
            progress = 1.0 if born is None else clamp01((now - born) / dur)
            strength = 1.0
            if game.over and win_t is not None:
                fade = ease_out(win_t / 0.6)
                if game.win_line and i in game.win_line:
                    strength = 1.0 + 0.25 * math.sin(now * 3.5) * fade
                else:
                    strength = 1.0 - 0.7 * fade
            self._draw_mark(c, i, mark, progress, strength)

        # Línea de victoria: barrido de un extremo al otro.
        if game.over and game.win_line and win_t is not None:
            p = ease_out(win_t / 0.45)
            (ax, ay), (bx, by) = self.center(game.win_line[0]), self.center(game.win_line[2])
            ext = cell * 0.32
            ln = math.hypot(bx - ax, by - ay)
            ux, uy = (bx - ax) / ln, (by - ay) / ln
            ax, ay, bx, by = ax - ux * ext, ay - uy * ext, bx + ux * ext, by + uy * ext
            ex, ey = ax + (bx - ax) * p, ay + (by - ay) * p
            glow_line(c, (ax, ay, ex, ey), MARK_COLOR[game.winner], self.lw,
                      0.9 + 0.15 * math.sin(now * 3.5))

        # Chispas.
        alive = []
        for pt in self.particles:
            age = now - pt["born"]
            if age < 0:
                alive.append(pt)
                continue
            if age > pt["life"]:
                continue
            alive.append(pt)
            k = age / pt["life"]
            x = pt["x"] + pt["vx"] * age * (1 - 0.5 * k)
            y = pt["y"] + pt["vy"] * age * (1 - 0.5 * k)
            col = mix(BG, mix(pt["color"], "#ffffff", 0.4), 1 - k)
            r = 1.8 * (1 - k) + 0.6
            c.create_oval(x - r, y - r, x + r, y + r, fill=col, outline="")
        self.particles = alive

    def _draw_mark(self, c, index, mark, progress, strength):
        cx, cy = self.center(index)
        color = MARK_COLOR[mark]
        if mark == "X":
            d = self.cell * 0.2
            p1, p2 = clamp01(progress * 2), clamp01(progress * 2 - 1)
            strokes = []
            if p1 > 0:
                e = ease_out(p1)
                strokes.append((cx - d, cy - d, cx - d + 2 * d * e, cy - d + 2 * d * e))
            if p2 > 0:
                e = ease_out(p2)
                strokes.append((cx + d, cy - d, cx + d - 2 * d * e, cy - d + 2 * d * e))
            glow_lines(c, strokes, color, self.lw, strength)
        else:
            r = self.cell * 0.22
            glow_arc(c, cx, cy, r, 90, -360 * ease_out(progress), color, self.lw, strength)
