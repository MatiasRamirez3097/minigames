"""Efectos visuales: líneas de luz con brillo, ondas, chispas y polvo de fondo.

tkinter no tiene blur ni transparencias, así que el brillo se simula
dibujando cada trazo varias veces: capas anchas y oscuras por fuera
(el halo) y una fina y clara en el centro (el núcleo).
"""

import math
import random
import time
import tkinter as tk
from functools import lru_cache

from core.theme import BG, GRID


def _rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


@lru_cache(maxsize=8192)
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


def glow_line(c, coords, color, width=3, strength=1.0, tags=()):
    glow_lines(c, [coords], color, width, strength, tags)


def glow_lines(c, lines, color, width=3, strength=1.0, tags=()):
    """Varios trazos capa por capa, así un halo no tapa el núcleo de otro trazo."""
    if strength <= 0.01 or not lines:
        return
    for col, w in glow_layers(color, width, _q(strength)):
        for coords in lines:
            c.create_line(*coords, fill=col, width=w, capstyle="round",
                          joinstyle="round", tags=tags)


def glow_arc(c, cx, cy, r, start, extent, color, width=3, strength=1.0, tags=()):
    if strength <= 0.01 or abs(extent) < 0.5:
        return
    extent = max(-359.9, min(359.9, extent))
    for col, w in glow_layers(color, width, _q(strength)):
        c.create_arc(cx - r, cy - r, cx + r, cy + r, start=start, extent=extent,
                     style="arc", outline=col, width=w, tags=tags)


def glow_circle(c, cx, cy, r, color, width=3, strength=1.0, tags=()):
    glow_arc(c, cx, cy, r, 90, -359.9, color, width, strength, tags)


def glow_dot(c, x, y, r, color, strength=1.0, tags=()):
    """Punto luminoso (para los vértices de Dots, minas, etc.)."""
    s = strength
    for k, rr in ((0.16, r * 2.2), (0.45, r * 1.5)):
        col = mix(BG, color, k * s)
        c.create_oval(x - rr, y - rr, x + rr, y + rr, fill=col, outline="", tags=tags)
    col = mix(BG, mix(color, "#ffffff", 0.5), min(1.0, s))
    c.create_oval(x - r, y - r, x + r, y + r, fill=col, outline="", tags=tags)


def ease_out(t):
    t = 0.0 if t < 0 else 1.0 if t > 1 else t
    return 1 - (1 - t) ** 3


def ease_in(t):
    t = 0.0 if t < 0 else 1.0 if t > 1 else t
    return t * t


def clamp01(t):
    return 0.0 if t < 0 else 1.0 if t > 1 else t


class Effects:
    """Bucle de animación de un canvas.

    Dibuja con tags propios, así cada juego puede dibujar su tablero
    estático una sola vez y solo se redibujan las capas animadas:
      "amb"  polvo de luz de fondo (siempre debajo de todo)
      "fx"   ondas, chispas y animaciones temporales (siempre arriba)
    `on_frame(now)` se llama en cada cuadro para juegos que se animan enteros.
    """

    FRAME_MS = 25

    def __init__(self, canvas, ambient=22, on_frame=None):
        self.c = canvas
        self.on_frame = on_frame
        self.w = int(canvas.cget("width"))
        self.h = int(canvas.cget("height"))
        self.ripples = []
        self.particles = []
        self.anims = []
        self.motes = [self._mote(random.uniform(0, self.h)) for _ in range(ambient)]
        self._fx_drawn = False
        self._last = time.monotonic()
        self._tick()

    # --- API

    def ripple(self, x, y, color, r0, r1, dur=0.7, strength=0.6):
        self.ripples.append((x, y, color, r0, r1, dur, strength, time.monotonic()))

    def burst(self, points, color, count=60, speed=(20, 120), spread=0.35, life=(0.7, 1.6)):
        """Chispas que salen de `points` (se reparten al azar entre ellos)."""
        now = time.monotonic()
        for n in range(count):
            x, y = points[n % len(points)]
            ang = random.uniform(0, 2 * math.pi)
            sp = random.uniform(*speed)
            self.particles.append({
                "x": x, "y": y, "vx": math.cos(ang) * sp, "vy": math.sin(ang) * sp,
                "born": now + random.uniform(0, spread), "life": random.uniform(*life),
                "color": color,
            })

    def animate(self, fn):
        """fn(canvas, now) dibuja con tags="fx" y devuelve False cuando terminó."""
        self.anims.append(fn)

    # --- bucle

    def _mote(self, y=None):
        return {"x": random.uniform(0, self.w), "y": self.h + 5 if y is None else y,
                "vy": random.uniform(4, 12), "phase": random.uniform(0, 6.28),
                "r": random.choice((1, 1, 1.5, 2))}

    def busy(self):
        return bool(self.on_frame or self.motes or self.ripples or self.particles
                    or self.anims or self._fx_drawn)

    def _tick(self):
        try:
            if not self.c.winfo_exists():
                return
        except tk.TclError:
            return  # la ventana se cerró
        start = time.perf_counter()
        try:
            if self.busy():
                self._frame()
        except tk.TclError:
            pass
        finally:
            # El próximo cuadro se programa recién al terminar este, descontando lo que
            # tardó: si un cuadro es lento no se acumula atraso ni se satura la CPU.
            spent = int((time.perf_counter() - start) * 1000)
            try:
                self.c.after(max(8, self.FRAME_MS - spent), self._tick)
            except tk.TclError:
                pass

    def _frame(self):
        c = self.c
        now = time.monotonic()
        dt = min(0.1, now - self._last)
        self._last = now

        if self.on_frame:
            self.on_frame(now)

        if not self.motes:
            self._frame_fx(now)
            return
        c.delete("amb")
        for m in self.motes:
            m["y"] -= m["vy"] * dt
            if m["y"] < -5:
                m.update(self._mote())
            col = mix(BG, GRID, 0.25 + 0.2 * math.sin(now * 1.3 + m["phase"]))
            r = m["r"]
            c.create_oval(m["x"] - r, m["y"] - r, m["x"] + r, m["y"] + r,
                          fill=col, outline="", tags="amb")
        c.tag_lower("amb")
        self._frame_fx(now)

    def _frame_fx(self, now):
        c = self.c
        c.delete("fx")
        alive = []
        for rp in self.ripples:
            x, y, color, r0, r1, dur, strength, born = rp
            t = (now - born) / dur
            if t >= 1:
                continue
            alive.append(rp)
            r = r0 + (r1 - r0) * ease_out(t)
            # Anillo sin halo. Se apaga hacia un tono tenue de su color y no hacia el
            # fondo: sin transparencias, un anillo casi negro se vería sobre zonas claras.
            col = mix(BG, color, 0.22 + (strength - 0.22) * (1 - t))
            c.create_oval(x - r, y - r, x + r, y + r, outline=col, width=1.5, tags="fx")
        self.ripples = alive

        self.anims = [fn for fn in self.anims if fn(c, now)]

        alive = []
        for pt in self.particles:
            age = now - pt["born"]
            if age > pt["life"]:
                continue
            alive.append(pt)
            if age < 0:
                continue
            k = age / pt["life"]
            x = pt["x"] + pt["vx"] * age * (1 - 0.5 * k)
            y = pt["y"] + pt["vy"] * age * (1 - 0.5 * k)
            col = mix(BG, mix(pt["color"], "#ffffff", 0.4), 1 - k)
            r = 1.8 * (1 - k) + 0.6
            c.create_oval(x - r, y - r, x + r, y + r, fill=col, outline="", tags="fx")
        self.particles = alive
        # Recordar si quedó algo dibujado, para borrarlo en el próximo cuadro aunque
        # ya no haya efectos activos.
        self._fx_drawn = bool(self.ripples or self.anims or self.particles)
