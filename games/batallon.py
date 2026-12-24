"""Batallón: artillería por equipos de 4 tanques, en tiempo real con turnos.

Cada equipo tiene 4 tanques y los turnos se alternan entre equipos; dentro de
cada equipo rotan los tanques. En tu turno manejás (gastando combustible),
apuntás y disparás antes de que se acabe el tiempo. Las explosiones hacen
cráteres y empujan a los tanques; caer de muy alto lastima y el agua del
fondo los destruye. Gana el equipo al que le queda algún tanque.

El terreno es un mapa de bits de celdas de 4×4, así puede tener cuevas,
salientes, islas y puentes. Se genera con la semilla compartida, así que no
viaja por la red: cada cráter viaja como un evento chico ("c", x, y, radio)
que las dos PCs aplican igual, y cada foto lleva una huella del terreno para
detectar diferencias.

Red: el anfitrión simula todo. Los dos mandan las teclas que tienen
apretadas como "control continuo"; solo cuentan las del equipo en turno.
"""

import math
import random
import time
import tkinter as tk
import zlib

from core.sound import sound
from core.fx import mix
from core.theme import BG, DIM, GRID, P_COLOR, TEXT, UI, WARN
from games.base import GameLogic, GameSpec, GameView, Option

W, H = 2800, 1000                   # mundo, en unidades
CELL = 4
GW, GH = W // CELL, H // CELL       # 700 × 250 celdas
WATER = H - 70                      # nivel inicial del agua
TICK = 1 / 60

MAP_KINDS = ("montañas", "islas", "cavernas", "cañón", "puentes")


# --- terreno


class Terrain:
    """Celdas sólidas (1) o vacías (0), fila por fila."""

    def __init__(self):
        self.g = bytearray(GW * GH)

    def cell(self, cx, cy):
        return 0 <= cx < GW and 0 <= cy < GH and self.g[cy * GW + cx]

    def solid(self, x, y):
        return self.cell(math.floor(x / CELL), math.floor(y / CELL))

    def fill_column(self, cx, top, bottom=GH):
        """Llena la columna cx desde la fila top hasta bottom (sin incluirla)."""
        if not 0 <= cx < GW:
            return
        top, bottom = max(0, int(top)), min(GH, int(bottom))
        if bottom > top:
            self.g[top * GW + cx:bottom * GW + cx:GW] = b"\x01" * (bottom - top)

    def fill_row(self, cy, x0, x1):
        """Llena la fila cy entre las x (en unidades del mundo) x0 y x1."""
        if not 0 <= cy < GH:
            return
        a, b = max(0, int(x0 / CELL)), min(GW, int(x1 / CELL) + 1)
        if b > a:
            self.g[cy * GW + a:cy * GW + b] = b"\x01" * (b - a)

    def clear_column(self, cx, top, bottom):
        if not 0 <= cx < GW:
            return
        top, bottom = max(0, int(top)), min(GH, int(bottom))
        if bottom > top:
            self.g[top * GW + cx:bottom * GW + cx:GW] = bytes(bottom - top)

    def _disc(self, x, y, r, value):
        """Celdas cuyo centro cae dentro del círculo. Solo enteros: idéntico en las dos PCs."""
        x, y, r = int(x), int(y), int(r)
        cx0, cx1 = max(0, (x - r) // CELL), min(GW - 1, (x + r) // CELL)
        cy0, cy1 = max(0, (y - r) // CELL), min(GH - 1, (y + r) // CELL)
        rr = r * r
        g = self.g
        for cy in range(cy0, cy1 + 1):
            dy = cy * CELL + CELL // 2 - y
            row = cy * GW
            for cx in range(cx0, cx1 + 1):
                dx = cx * CELL + CELL // 2 - x
                if dx * dx + dy * dy <= rr:
                    g[row + cx] = value
        return cx0, cy0, cx1, cy1

    def carve(self, x, y, r):
        """Cráter. Devuelve la caja de celdas tocadas (cx0, cy0, cx1, cy1)."""
        return self._disc(x, y, r, 0)

    def add(self, x, y, r):
        return self._disc(x, y, r, 1)

    def digest(self):
        return zlib.crc32(self.g)


def _profile(rng, base, amps, n=GW):
    """Línea ondulada: base + suma de senos con fases al azar, una altura por columna."""
    waves = [(a, rng.uniform(0.5, 1.5) * f, rng.uniform(0, math.tau)) for a, f in amps]
    return [base + sum(a * math.sin(cx * f + ph) for a, f, ph in waves) for cx in range(n)]


def _blob_line(t, rng, x0, y0, x1, y1, r0, r1, carve=True, jitter=6):
    """Una tira de círculos de (x0, y0) a (x1, y1), en unidades del mundo."""
    n = max(2, int(math.hypot(x1 - x0, y1 - y0) / 6))
    for k in range(n + 1):
        f = k / n
        x = x0 + (x1 - x0) * f + rng.uniform(-jitter, jitter)
        y = y0 + (y1 - y0) * f + rng.uniform(-jitter, jitter)
        r = r0 + (r1 - r0) * f
        (t.carve if carve else t.add)(x, y, r)


def gen_montanas(t, rng):
    top = _profile(rng, GH * 0.52, [(GH * 0.16, 0.006), (GH * 0.07, 0.019), (GH * 0.025, 0.06)])
    for cx in range(GW):
        t.fill_column(cx, top[cx])
    # Salientes y cuevas cerca de la superficie, y algunas islas en el aire.
    for _ in range(rng.randint(5, 8)):
        cx = rng.randrange(30, GW - 30)
        y = top[cx] * CELL + rng.uniform(25, 90)
        _blob_line(t, rng, cx * CELL, y, cx * CELL + rng.uniform(-160, 160),
                   y + rng.uniform(-10, 30), rng.uniform(18, 28), rng.uniform(14, 24))
    for _ in range(rng.randint(2, 3)):
        x = rng.uniform(300, W - 300)
        y = rng.uniform(160, 340)
        _blob_line(t, rng, x - rng.uniform(60, 120), y, x + rng.uniform(60, 120),
                   y + rng.uniform(-15, 15), 20, 16, carve=False, jitter=2)


def gen_islas(t, rng):
    n = rng.randint(5, 6)
    span = W / n
    bumps = _profile(rng, 0, [(12, 0.05), (5, 0.17)], GW)
    for k in range(n):
        c = span * (k + 0.5) + rng.uniform(-span * 0.12, span * 0.12)
        hw = span * rng.uniform(0.3, 0.42)
        peak = rng.uniform(H * 0.36, H * 0.6)
        tilt = rng.uniform(-0.25, 0.25)
        sharp = rng.uniform(2.6, 4.5)            # más alto: más chata arriba
        for cx in range(int((c - hw) / CELL), int((c + hw) / CELL) + 1):
            if not 0 <= cx < GW:
                continue
            d = (cx * CELL - c) / hw
            if abs(d) >= 1:
                continue
            top = peak + (WATER + 40 - peak) * abs(d) ** sharp + tilt * d * 60 + bumps[cx]
            t.fill_column(cx, top / CELL)
        # A veces, una saliente que vuela sobre el agua o una cueva.
        if rng.random() < 0.6:
            side = rng.choice((-1, 1))
            x = c + side * hw * 0.7
            y = peak + (WATER - peak) * 0.35
            _blob_line(t, rng, x, y, x + side * rng.uniform(60, 110), y + rng.uniform(-5, 15),
                       15, 10, carve=False, jitter=2)
        if rng.random() < 0.5:
            y = peak + (WATER - peak) * 0.55
            _blob_line(t, rng, c - hw * 0.3, y, c + hw * 0.25, y + rng.uniform(-10, 10), 18, 16)
    for _ in range(rng.randint(2, 4)):          # piedras flotando entre islas
        x = rng.uniform(200, W - 200)
        y = rng.uniform(H * 0.2, H * 0.4)
        _blob_line(t, rng, x - 40, y, x + 40, y + rng.uniform(-10, 10), 16, 14, carve=False,
                   jitter=2)


def gen_cavernas(t, rng):
    floor = _profile(rng, GH * 0.72, [(GH * 0.06, 0.01), (GH * 0.03, 0.04)])
    ceil = _profile(rng, GH * 0.2, [(GH * 0.07, 0.012), (GH * 0.03, 0.05)])
    for cx in range(GW):
        t.fill_column(cx, floor[cx])
        t.fill_column(cx, 0, ceil[cx])
    # Columnas que unen techo y piso, con huecos.
    for k in range(rng.randint(4, 6)):
        cx = int(GW * (k + 0.5) / 6 + rng.uniform(-30, 30))
        cx = max(10, min(GW - 10, cx))
        w = rng.uniform(40, 64)
        x = cx * CELL
        wob = rng.uniform(0, math.tau)
        top_cy, bot_cy = int(ceil[cx]) - 1, int(floor[cx]) + 1
        for cy in range(top_cy, bot_cy):
            f = (cy - top_cy) / max(1, bot_cy - top_cy)
            # Más ancha arriba y abajo (como estalactita y estalagmita que se unen).
            ww = w * (0.55 + 0.6 * (2 * f - 1) ** 2) + 6 * math.sin(cy * 0.11 + wob)
            off = 10 * math.sin(cy * 0.05 + wob)
            t.fill_row(cy, x + off - ww / 2, x + off + ww / 2)
        if rng.random() < 0.6:                  # un túnel que la atraviesa
            y = rng.uniform(ceil[cx] * CELL + 70, floor[cx] * CELL - 40)
            _blob_line(t, rng, x - 60, y, x + 60, y, 15, 15)
    # Repisas intermedias.
    for _ in range(rng.randint(4, 6)):
        x = rng.uniform(150, W - 150)
        cx = int(x / CELL)
        y = (ceil[cx] + floor[cx]) / 2 * CELL + rng.uniform(-50, 30)
        _blob_line(t, rng, x - rng.uniform(70, 130), y, x + rng.uniform(70, 130),
                   y + rng.uniform(-12, 12), 11, 8, carve=False, jitter=1.5)
    # Grietas en el piso que bajan al agua.
    for _ in range(rng.randint(1, 2)):
        x = rng.uniform(500, W - 500)
        cx = int(x / CELL)
        _blob_line(t, rng, x, floor[cx] * CELL - 10, x + rng.uniform(-40, 40), H, 26, 30)


def gen_canon(t, rng):
    left_top = _profile(rng, GH * 0.38, [(GH * 0.05, 0.02), (GH * 0.02, 0.07)])
    right_top = _profile(rng, GH * 0.38, [(GH * 0.05, 0.02), (GH * 0.02, 0.07)])
    a = rng.uniform(0.34, 0.4) * GW
    b = rng.uniform(0.6, 0.66) * GW
    for cx in range(GW):
        if cx < a:
            top = left_top[cx] + max(0, cx - (a - 40)) ** 1.6 * 0.08
        elif cx > b:
            top = right_top[cx] + max(0, (b + 40) - cx) ** 1.6 * 0.08
        else:
            continue
        t.fill_column(cx, top)
    # Repisas en las paredes del cañón y una plataforma en el medio.
    for side, edge in ((-1, a), (1, b)):
        for k in range(rng.randint(1, 2)):
            y = rng.uniform(H * 0.5, H * 0.78)
            x = edge * CELL
            _blob_line(t, rng, x, y, x - side * rng.uniform(60, 110), y + rng.uniform(-8, 8),
                       12, 10, carve=False)
    mid = (a + b) / 2 * CELL
    y = rng.uniform(H * 0.46, H * 0.62)
    _blob_line(t, rng, mid - rng.uniform(70, 110), y, mid + rng.uniform(70, 110), y, 16, 16,
               carve=False)
    # Cuevas en las mesetas.
    for _ in range(rng.randint(2, 4)):
        x = rng.choice((rng.uniform(150, a * CELL - 120), rng.uniform(b * CELL + 120, W - 150)))
        cx = int(x / CELL)
        top = (left_top if cx < a else right_top)[cx] * CELL
        y = top + rng.uniform(60, 160)
        _blob_line(t, rng, x - 70, y, x + 70, y + rng.uniform(-20, 20), 18, 22)


def gen_puentes(t, rng):
    n = rng.randint(5, 6)
    span = W / n
    tops = []
    for k in range(n):
        c = span * (k + 0.5) + rng.uniform(-span * 0.1, span * 0.1)
        hw = span * rng.uniform(0.16, 0.24)
        top = rng.uniform(H * 0.32, H * 0.62)
        tops.append((c, hw, top))
        wl, wr = rng.uniform(0, math.tau), rng.uniform(0, math.tau)
        flare = rng.uniform(-0.35, 0.3)          # se ensancha o se angosta hacia abajo
        bumps = _profile(rng, 0, [(6, 0.12), (3, 0.35)], GW)
        top_cy = int(top / CELL)
        for cy in range(top_cy, GH):
            f = (cy - top_cy) / max(1, GH - top_cy)
            left = c - hw * (1 + flare * f) - 12 * math.sin(cy * 0.09 + wl)
            right = c + hw * (1 + flare * f) + 12 * math.sin(cy * 0.08 + wr)
            if f < 0.06:                         # bordes de arriba redondeados
                cut = hw * 0.25 * (1 - f / 0.06) ** 2
                left, right = left + cut, right - cut
            t.fill_row(cy, left, right)
        for cx in range(int((c - hw) / CELL), int((c + hw) / CELL) + 1):
            if 0 <= cx < GW and bumps[cx] < 0:
                t.fill_column(cx, top_cy + bumps[cx] / CELL, top_cy)
    # Puentes entre mesas vecinas, con un poco de comba.
    for (c0, hw0, t0), (c1, hw1, t1) in zip(tops, tops[1:]):
        x0, x1 = c0 + hw0 * 0.6, c1 - hw1 * 0.6
        sag = rng.uniform(10, 40)
        steps = int((x1 - x0) / 5)
        for k in range(steps + 1):
            f = k / steps
            x = x0 + (x1 - x0) * f
            y = t0 + (t1 - t0) * f + sag * math.sin(math.pi * f) + 4
            t.add(x, y, 7)
    # Un arco o una cueva en algunas mesas.
    for c, hw, top in tops:
        if rng.random() < 0.5:
            y = top + rng.uniform(80, 160)
            _blob_line(t, rng, c - hw * 0.5, y, c + hw * 0.5, y, 22, 20)


GENERATORS = {"montañas": gen_montanas, "islas": gen_islas, "cavernas": gen_cavernas,
              "cañón": gen_canon, "puentes": gen_puentes}


def make_terrain(kind, seed):
    rng = random.Random(f"{seed}-{kind}")
    t = Terrain()
    GENERATORS[kind](t, rng)
    return t


def surfaces(t, cx, water=WATER, headroom=4):
    """Filas donde un tanque puede apoyarse en la columna cx (celda vacía sobre una sólida)."""
    out = []
    g = t.g
    limit = min(GH - 1, int(water / CELL) - 6)
    for cy in range(headroom, limit):
        if g[(cy + 1) * GW + cx] and not g[cy * GW + cx]:
            if all(not g[(cy - k) * GW + cx] for k in range(1, headroom)):
                out.append(cy + 1)          # fila de la celda sólida
    return out


# --- reglas

TEAM = 4                            # tanques por equipo
KEYS = ("Left", "Right", "Up", "Down", "space")
G = 330.0                           # gravedad de tanques y minas
SHOT_G = 300.0
DRIVE_SPEED = 42.0
FUEL = 150                          # unidades que se pueden manejar por turno
MAX_CLIMB = 5                       # escalón máximo que sube un tanque
MAX_STEP_DOWN = 6
FALL_SAFE, FALL_DMG = 250.0, 0.14   # velocidad de caída sin daño y daño por unidad extra
ANGLE_SPEED = 55.0
ANGLE_MIN, ANGLE_MAX = -20.0, 85.0
CHARGE_TIME = 1.4
SHOT_MIN, SHOT_MAX = 140.0, 640.0
RETREAT = 3.0                       # segundos para alejarse después de disparar
SETTLE_MIN = 0.6
SUDDEN_TURNS, RISE = 24, 14         # desde ese turno el agua sube RISE por turno
CURSOR_SPEED = 420.0
WIND_ACC = (0.0, 45.0, 95.0)
WEAPONS = ("cañón", "racimo", "pesado", "perforador", "mina", "bombardeo")
AMMO = {"cañón": None, "racimo": 3, "pesado": 1, "perforador": 2, "mina": 2, "bombardeo": 1}
WEAPON_KEY = {"cañón": "C", "racimo": "R", "pesado": "P", "perforador": "D", "mina": "M",
              "bombardeo": "B"}
SHOT_KINDS = ("cañón", "racimo", "pesado", "perforador", "bomba", "bomblet")
BLAST = {"cañón": (26, 45), "racimo": (22, 30), "bomblet": (14, 18), "pesado": (46, 70),
         "bomba": (24, 35), "perforador": (16, 25), "mina": (30, 45), "tanque": (20, 15)}
PHASES = ("aim", "fly", "retreat", "settle", "end")


class Tank:
    __slots__ = ("x", "y", "team", "hp", "alive", "face", "angle", "air", "vx", "vy")

    def __init__(self, x, y, team, hp):
        self.x, self.y, self.team, self.hp = x, y, team, hp
        self.alive = True
        self.face = 1 if x < W / 2 else -1
        self.angle = 35.0
        self.air = False
        self.vx = self.vy = 0.0


class Shot:
    __slots__ = ("id", "x", "y", "vx", "vy", "kind", "owner", "t")

    def __init__(self, id, x, y, vx, vy, kind, owner):
        self.id, self.x, self.y, self.vx, self.vy = id, x, y, vx, vy
        self.kind, self.owner, self.t = kind, owner, 0.0


class Mine:
    __slots__ = ("id", "x", "y", "vx", "vy", "air", "arm", "trig")

    def __init__(self, id, x, y, vx, vy):
        self.id, self.x, self.y, self.vx, self.vy = id, x, y, vx, vy
        self.air = True
        self.arm = 1.5
        self.trig = None


class Logic(GameLogic):
    flip_p1 = False
    interpolate = True

    def __init__(self, options, seed, starter):
        super().__init__(options, seed, starter)
        kind = options.get("map", "azar")
        if kind not in GENERATORS:
            kind = random.Random(f"{seed}-mapa").choice(MAP_KINDS)
        self.map_kind = kind
        self.terrain = make_terrain(kind, seed)
        self.turn_time = float(options.get("time", 45))
        self.max_hp = int(options.get("hp", 100))
        self.wind_level = int(options.get("wind", 1))
        self.rng = random.Random(f"{seed}-viento")
        self.tanks = self._spawn(random.Random(f"{seed}-tanques"))
        self.team_idx = [[i for i, t in enumerate(self.tanks) if t.team == team]
                         for team in (0, 1)]
        self.next_slot = [0, 0]
        self.shots, self.mines, self.pending = [], [], []
        self.ammo = [dict(AMMO), dict(AMMO)]
        self.weapon = ["cañón", "cañón"]
        self.held = [[0] * 5, [0] * 5]
        self.prev_space = [0, 0]
        self.space_pending = False
        self.water = float(WATER)
        self.tick = 0
        self.turns = 0
        self.uid = 0
        self.events = []
        self.desync_warned = False
        self.turn_team = starter
        self.active = self.team_idx[starter][0]
        self._start_turn(first=True)

    # --- armado

    def _spawn(self, rng):
        """8 lugares repartidos a lo ancho; los equipos se mezclan al azar."""
        t = self.terrain
        slots = 2 * TEAM
        teams = [0] * TEAM + [1] * TEAM
        rng.shuffle(teams)
        tanks = []
        margin = GW * 0.04
        for k in range(slots):
            a = margin + (GW - 2 * margin) * k / slots
            b = margin + (GW - 2 * margin) * (k + 1) / slots
            spot = None
            for tries in range(480):
                if tries < 80:
                    cx = int(rng.uniform(a + 3, b - 3))
                else:                              # sin lugar en esa franja: cualquiera
                    cx = rng.randrange(10, GW - 10)
                opts = [cy for cy in surfaces(t, cx) if tries >= 80 or self._wide_enough(cx, cy)]
                if opts:
                    spot = self._fit(cx * CELL + CELL / 2, rng.choice(opts) * CELL - 0.5)
                    if spot:
                        break
            if spot is None:                       # último recurso: una repisa artificial
                x, y = a * CELL, 300.0
                t.fill_row(int(y / CELL) + 1, x - 14, x + 14)
                spot = (x, y)
            tanks.append(Tank(spot[0], spot[1], teams[k], 0))
        for tk in tanks:
            tk.hp = self.max_hp
        return tanks

    def _fit(self, x, y):
        """Sube el tanque lo justo para que no quede metido en una pendiente."""
        for up in range(0, 9):
            if self.body_free(x, y - up):
                return (x, y - up) if self.supported(x, y - up) else None
        return None

    def _wide_enough(self, cx, cy):
        g = self.terrain.g
        for dx in (-2, -1, 1, 2):
            c = cx + dx
            if not 0 <= c < GW:
                return False
            # Piso cerca (a lo sumo 2 celdas de desnivel) y aire arriba.
            if not any(g[(cy + dy) * GW + c] for dy in (-1, 0, 1, 2) if 0 <= cy + dy < GH):
                return False
            if any(g[(cy - k) * GW + c] for k in range(2, 4)):
                return False
        return True

    def _id(self):
        self.uid += 1
        return self.uid

    # --- geometría

    def body_free(self, x, y):
        s = self.terrain.solid
        for dy in (0.0, 4.0, 8.0, 11.0):
            for dx in (-6.0, 0.0, 6.0):
                if s(x + dx, y - dy):
                    return False
        return True

    def grounded(self, x, y):
        s = self.terrain.solid
        return s(x - 5, y + 1) or s(x, y + 1) or s(x + 5, y + 1)

    # --- control continuo (las teclas apretadas)

    def local_state(self, p):
        return tuple(self.held[p])

    def local_move(self, p, s, keys):
        return tuple(int(k in keys) for k in KEYS)

    def apply_local(self, p, s):
        if isinstance(s, (list, tuple)) and len(s) == 5 and all(v in (0, 1) for v in s):
            self.held[p] = [int(bool(v)) for v in s]

    def press(self, p, key):
        if key == "shift" and p == self.turn_team and self.phase == "aim" and not self.over:
            self._cycle_weapon(p)

    def _cycle_weapon(self, team):
        i = WEAPONS.index(self.weapon[team])
        for k in range(1, len(WEAPONS) + 1):
            w = WEAPONS[(i + k) % len(WEAPONS)]
            left = self.ammo[team][w]
            if left is None or left > 0:
                if w != self.weapon[team]:
                    self.weapon[team] = w
                    self.charging, self.power = False, 0.0
                    self.events.append(["weapon", team, w])
                return

    # --- turnos

    def _start_turn(self, first=False):
        self.phase = "aim"
        self.timer = self.turn_time
        self.retreat = 0.0
        self.settle_t = 0.0
        self.fuel = float(FUEL)
        self.power = 0.0
        self.charging = False
        self.drive_acc = 0.0
        self.fired = False
        self.prev_space = [self.held[0][4], self.held[1][4]]
        self.space_pending = False
        level = WIND_ACC[max(0, min(2, self.wind_level))]
        self.wind = round(self.rng.uniform(-1, 1) * level, 2) if level else 0.0
        tk = self.tanks[self.active]
        self.cursor = tk.x
        left = self.ammo[self.turn_team][self.weapon[self.turn_team]]
        if left is not None and left <= 0:
            self.weapon[self.turn_team] = "cañón"
        self.events.append(["turn", self.turn_team, self.active])

    def _end_turn(self):
        alive = self.points()
        if alive[0] == 0 or alive[1] == 0:
            self.over = True
            self.phase = "end"
            self.winner = None if alive[0] == alive[1] else (0 if alive[0] else 1)
            self.events.append(["end", -1 if self.winner is None else self.winner])
            return
        self.turns += 1
        if self.turns >= SUDDEN_TURNS:
            self.water -= RISE
            self.events.append(["rise", round(self.water), int(self.turns == SUDDEN_TURNS)])
        self.turn_team = 1 - self.turn_team
        idx = self.team_idx[self.turn_team]
        for k in range(len(idx)):
            slot = (self.next_slot[self.turn_team] + 1 + k) % len(idx)
            if self.tanks[idx[slot]].alive:
                self.next_slot[self.turn_team] = slot
                self.active = idx[slot]
                break
        self._start_turn()

    def points(self):
        return [sum(1 for t in self.tanks if t.alive and t.team == team) for team in (0, 1)]

    def info(self):
        return ""

    # --- paso de simulación

    def step(self):
        if self.over:
            return
        self.tick += 1
        team = self.turn_team
        hold = self.held[team]
        tk = self.tanks[self.active]
        if hold[4] and not self.prev_space[team]:
            self.space_pending = True       # se guarda aunque el tanque esté en el aire
        elif not hold[4]:
            self.space_pending = False
        space_down = self.space_pending
        space_up = not hold[4] and self.prev_space[team]
        self.prev_space = [self.held[0][4], self.held[1][4]]
        if self.phase == "aim":
            self.timer -= TICK
            if tk.alive and not tk.air:
                self._control(tk, team, hold, space_down, space_up)
            elif not tk.alive:
                self.phase = "settle"
            if self.phase == "aim" and self.timer <= 0:
                self.events.append(["timeout", team])
                self.phase = "settle"
        elif self.phase == "retreat":
            self.retreat -= TICK
            if tk.alive and not tk.air:
                self._drive(tk, hold[1] - hold[0])
            if self.retreat <= 0 or not tk.alive:
                self.phase = "settle"
        self._physics()
        busy = self.shots or self.pending or any(m.trig is not None for m in self.mines)
        if self.phase == "fly" and not busy:
            if tk.alive:
                self.phase, self.retreat = "retreat", RETREAT
            else:
                self.phase = "settle"
        if self.phase == "settle":
            quiet = not busy and not any(t.air for t in self.tanks if t.alive) and \
                not any(m.air for m in self.mines)
            self.settle_t = self.settle_t + TICK if quiet else 0.0
            if self.settle_t >= SETTLE_MIN:
                self._end_turn()

    def _control(self, tk, team, hold, space_down, space_up):
        weapon = self.weapon[team]
        move = hold[1] - hold[0]
        if weapon == "bombardeo":
            self.cursor = max(0.0, min(float(W), self.cursor + move * CURSOR_SPEED * TICK))
            if space_down:
                self._fire(tk, team, weapon)
            return
        if move and not self.charging:
            self._drive(tk, move)
        tk.angle = max(ANGLE_MIN, min(ANGLE_MAX, tk.angle + (hold[2] - hold[3]) *
                                      ANGLE_SPEED * TICK))
        if weapon == "mina":
            if space_down:
                self._fire(tk, team, weapon)
            return
        if hold[4] and (self.charging or space_down):
            self.charging = True
            self.power = min(1.0, self.power + TICK / CHARGE_TIME)
            if self.power >= 1.0:
                self._fire(tk, team, weapon)
        elif space_up and self.charging:
            self._fire(tk, team, weapon)

    def _drive(self, tk, move):
        if not move:
            self.drive_acc = 0.0
            return
        tk.face = 1 if move > 0 else -1
        self.drive_acc += DRIVE_SPEED * TICK
        while self.drive_acc >= 1.0:
            self.drive_acc -= 1.0
            if self.fuel <= 0:
                self.drive_acc = 0.0
                return
            nx = tk.x + tk.face
            ny = None
            for up in range(MAX_CLIMB + 1):
                if self.body_free(nx, tk.y - up):
                    ny = tk.y - up
                    break
            if ny is None or not -60 < nx < W + 60:
                self.drive_acc = 0.0
                return
            tk.x, tk.y = nx, ny
            self.fuel -= 1
            if not self.grounded(tk.x, tk.y):
                for down in range(1, MAX_STEP_DOWN + 1):
                    if self.grounded(tk.x, tk.y + down) and self.body_free(tk.x, tk.y + down):
                        tk.y += down
                        break
                else:                               # se cayó por un borde
                    tk.air, tk.vx, tk.vy = True, tk.face * DRIVE_SPEED * 0.8, 0.0
                    self.drive_acc = 0.0
                    return

    def _fire(self, tk, team, weapon):
        left = self.ammo[team][weapon]
        if left is not None:
            if left <= 0:
                return
            self.ammo[team][weapon] = left - 1
        owner = self.active
        if weapon == "bombardeo":
            for k, dx in enumerate((-34, 0, 34)):
                self.shots.append(Shot(self._id(), self.cursor + dx, -60.0 - 30 * k,
                                       0.0, 90.0, "bomba", owner))
        elif weapon == "mina":
            self.mines.append(Mine(self._id(), tk.x + tk.face * 10, tk.y - 8,
                                   tk.face * 70.0, -70.0))
        else:
            a = math.radians(tk.angle)
            speed = SHOT_MIN + (SHOT_MAX - SHOT_MIN) * self.power
            ca, sa = math.cos(a) * tk.face, math.sin(a)
            self.shots.append(Shot(self._id(), tk.x + ca * 13, tk.y - 9 - sa * 13,
                                   ca * speed, -sa * speed, weapon, owner))
        self.events.append(["fire", owner, weapon, round(self.power, 2)])
        self.charging, self.power, self.fired = False, 0.0, True
        self.phase = "fly"

    # --- física

    def _physics(self):
        for p in list(self.pending):
            p[0] -= TICK
            if p[0] <= 0:
                self.pending.remove(p)
                self._explode(p[1], p[2], p[3], p[4])
        for shot in list(self.shots):
            self._shot_step(shot)
        for mine in list(self.mines):
            self._mine_step(mine)
        for i, tk in enumerate(self.tanks):
            if tk.alive:
                self._tank_step(i, tk)

    def supported(self, x, y):
        """Apoyado: hay piso abajo, o algo le impide bajar (trabado contra una pared)."""
        return self.grounded(x, y) or not self.body_free(x, y + 1)

    def _tank_step(self, i, tk):
        if not tk.air and not self.supported(tk.x, tk.y):
            tk.air, tk.vx, tk.vy = True, 0.0, 0.0
        if tk.air:
            tk.vy = min(900.0, tk.vy + G * TICK)
            tk.vx *= 0.995
            dx, dy = tk.vx * TICK, tk.vy * TICK
            n = int(max(abs(dx), abs(dy)) / 1.5) + 1
            sx, sy = dx / n, dy / n
            for _ in range(n):
                if sx:
                    if self.body_free(tk.x + sx, tk.y):
                        tk.x += sx
                    else:
                        tk.vx, sx = -tk.vx * 0.2, 0.0
                if sy > 0:
                    if self.body_free(tk.x, tk.y + sy):
                        tk.y += sy
                    elif not self.grounded(tk.x, tk.y + sy) and self._unwedge(tk, sy):
                        continue                    # rozó una pared: se corre y sigue cayendo
                    else:
                        self._land(i, tk)
                        break
                elif sy < 0:
                    if self.body_free(tk.x, tk.y + sy):
                        tk.y += sy
                    else:
                        tk.vy, sy = 0.0, 0.0
        if tk.alive and tk.y > self.water:
            self.events.append(["splash", round(tk.x), round(self.water)])
            self._kill(i, "agua")

    def _unwedge(self, tk, sy):
        for dx in (1.0, -1.0, 2.0, -2.0):
            if self.body_free(tk.x + dx, tk.y + sy):
                tk.x += dx
                tk.y += sy
                return True
        return False

    def _land(self, i, tk):
        impact = tk.vy
        for _ in range(6):                          # apoyarlo bien sobre el piso
            if self.grounded(tk.x, tk.y) or not self.body_free(tk.x, tk.y + 0.5):
                break
            tk.y += 0.5
        tk.air, tk.vx, tk.vy = False, 0.0, 0.0
        if impact > FALL_SAFE:
            dmg = int(round((impact - FALL_SAFE) * FALL_DMG))
            if dmg > 0:
                self._hurt(i, tk, dmg, "caída")

    def _hurt(self, i, tk, dmg, cause):
        tk.hp -= dmg
        self.events.append(["hurt", i, dmg])
        if tk.hp <= 0:
            self._kill(i, cause)

    def _kill(self, i, cause):
        tk = self.tanks[i]
        if not tk.alive:
            return
        tk.alive, tk.hp = False, 0
        self.events.append(["kill", i, cause])
        if cause != "agua":
            r, dmg = BLAST["tanque"]
            self.pending.append([0.45, tk.x, tk.y - 4, r, dmg])

    def _shot_step(self, s):
        s.t += TICK
        s.vx += self.wind * TICK
        s.vy += SHOT_G * TICK
        if s.kind == "racimo" and s.vy > 0 and s.t > 0.35:
            self.shots.remove(s)
            self.events.append(["split", round(s.x), round(s.y)])
            for k in (-2, -1, 0, 1, 2):
                self.shots.append(Shot(self._id(), s.x, s.y, s.vx * 0.6 + k * 55,
                                       -90.0 - abs(k) * 12, "bomblet", s.owner))
            return
        dx, dy = s.vx * TICK, s.vy * TICK
        n = int(max(abs(dx), abs(dy)) / 3) + 1
        for _ in range(n):
            s.x += dx / n
            s.y += dy / n
            if s.y >= self.water:
                self.shots.remove(s)
                self.events.append(["splash", round(s.x), round(self.water)])
                return
            if not -400 < s.x < W + 400:
                self.shots.remove(s)
                return
            hit = self.terrain.solid(s.x, s.y)
            if not hit:
                for i, tk in enumerate(self.tanks):
                    if (tk.alive and (i != s.owner or s.t > 0.25) and abs(s.x - tk.x) <= 8
                            and tk.y - 13 <= s.y <= tk.y + 1):
                        hit = True
                        break
            if hit:
                self.shots.remove(s)
                self._impact(s)
                return

    def _impact(self, s):
        if s.kind == "perforador":
            d = math.hypot(s.vx, s.vy) or 1.0
            ux, uy = s.vx / d, s.vy / d
            x0, y0 = s.x, s.y
            steps = 16
            for k in range(steps + 1):
                x, y = x0 + ux * 7 * k, y0 + uy * 7 * k
                if y >= self.water:
                    break
                xi, yi = int(round(x)), int(round(y))
                self.terrain.carve(xi, yi, 11)
                self.events.append(["c", xi, yi, 11])
            self.events.append(["dig", round(x0), round(y0), round(x), round(y)])
            r, dmg = BLAST["perforador"]
            self._explode(x, y, r, dmg)
            return
        r, dmg = BLAST[s.kind]
        self._explode(s.x, s.y, r, dmg)

    def _explode(self, x, y, r, dmg):
        xi, yi, ri = int(round(x)), int(round(y)), int(r)
        self.terrain.carve(xi, yi, ri)
        self.events.append(["c", xi, yi, ri])
        self.events.append(["x", xi, yi, ri])
        reach = r + 12
        for i, tk in enumerate(self.tanks):
            if not tk.alive:
                continue
            cx, cy = tk.x, tk.y - 5
            d = math.hypot(cx - x, cy - y)
            if d >= reach:
                continue
            k = 1 - d / reach
            if d < 1:
                ux, uy = 0.0, -1.0
            else:
                ux, uy = (cx - x) / d, (cy - y) / d
            push = (120 + 260 * r / 46) * k
            tk.air = True
            tk.vx, tk.vy = ux * push, uy * push - 90 * k
            self._hurt(i, tk, max(1, int(round(dmg * min(1.0, k * 1.25)))), "explosión")
        for m in self.mines:
            if math.hypot(m.x - x, m.y - y) < r + 8 and (m.trig is None or m.trig > 0.05):
                m.trig = 0.05

    def _mine_step(self, m):
        if m.air:
            m.vy += G * TICK
            dx, dy = m.vx * TICK, m.vy * TICK
            n = int(max(abs(dx), abs(dy)) / 2) + 1
            for _ in range(n):
                if self.terrain.solid(m.x + dx / n, m.y):
                    m.vx, dx = 0.0, 0.0
                else:
                    m.x += dx / n
                if dy > 0 and self.terrain.solid(m.x, m.y + dy / n + 1):
                    # Apoyarla justo sobre la celda que tocó, así "apoyada" y "aterrizó"
                    # coinciden y no queda oscilando.
                    m.y = math.floor((m.y + dy / n + 1) / CELL) * CELL - 0.5
                    m.air, m.vx, m.vy = False, 0.0, 0.0
                    break
                if dy < 0 and self.terrain.solid(m.x, m.y + dy / n - 3):
                    m.vy, dy = 0.0, 0.0
                    continue
                m.y += dy / n
        elif not self.terrain.solid(m.x, m.y + 1):
            m.air, m.vy = True, 0.0
        if m.y > self.water or not -400 < m.x < W + 400:
            self.mines.remove(m)
            return
        m.arm -= TICK
        if m.trig is None and m.arm <= 0:
            for tk in self.tanks:
                if tk.alive and abs(tk.x - m.x) < 20 and abs(tk.y - 5 - m.y) < 22:
                    m.trig = 0.7
                    self.events.append(["beep", m.id])
                    break
        if m.trig is not None:
            m.trig -= TICK
            if m.trig <= 0:
                self.mines.remove(m)
                r, dmg = BLAST["mina"]
                self._explode(m.x, m.y - 2, r, dmg)

    # --- red

    def positions(self):
        pos = {}
        for i, tk in enumerate(self.tanks):
            pos[f"t{i}"] = (tk.x, tk.y, tk.team, tk.alive, tk.hp, tk.face, tk.angle, tk.air)
        for s in self.shots:
            pos[f"s{s.id}"] = (s.x, s.y, SHOT_KINDS.index(s.kind), s.vx, s.vy)
        for m in self.mines:
            pos[f"m{m.id}"] = (m.x, m.y, 2 if m.trig is not None else int(m.arm <= 0))
        pos["c"] = (self.cursor, 0.0)
        return pos

    def snapshot(self, events=()):
        return {
            "k": self.tick, "ph": self.phase, "tt": self.turn_team, "ac": self.active,
            "tm": round(self.timer, 2), "rt": round(self.retreat, 2), "wd": self.wind,
            "pw": round(self.power, 3), "ch": int(self.charging), "fu": round(self.fuel),
            "cx": round(self.cursor, 1), "wt": round(self.water, 1), "tn": self.turns,
            "wp": [WEAPONS.index(w) for w in self.weapon],
            "am": [[-1 if a[w] is None else a[w] for w in WEAPONS] for a in self.ammo],
            "t": [[round(t.x, 1), round(t.y, 1), t.hp, int(t.alive), t.face,
                   round(t.angle, 1), int(t.air)] for t in self.tanks],
            "s": [[s.id, round(s.x, 1), round(s.y, 1), SHOT_KINDS.index(s.kind),
                   round(s.vx), round(s.vy)] for s in self.shots],
            "m": [[m.id, round(m.x, 1), round(m.y, 1),
                   2 if m.trig is not None else int(m.arm <= 0)] for m in self.mines],
            "tg": self.terrain.digest(),
            "o": int(self.over), "wn": self.winner, "ev": list(events),
        }

    def load(self, s):
        try:
            tanks = []
            for (x, y, hp, alive, face, angle, air), old in zip(s["t"], self.tanks):
                tk = Tank(float(x), float(y), old.team, int(hp))
                tk.alive, tk.face = bool(alive), 1 if int(face) > 0 else -1
                tk.angle, tk.air = float(angle), bool(air)
                tanks.append(tk)
            if len(tanks) != len(self.tanks):
                raise ValueError("tanques")
            shots = []
            for sid, x, y, kind, vx, vy in s["s"][:60]:
                shots.append(Shot(int(sid), float(x), float(y), float(vx), float(vy),
                                  SHOT_KINDS[int(kind)], -1))
            mines = []
            for mid, x, y, st in s["m"][:20]:
                m = Mine(int(mid), float(x), float(y), 0.0, 0.0)
                m.air, m.arm = False, (0.0 if int(st) else 1.0)
                m.trig = 0.5 if int(st) == 2 else None
                mines.append(m)
            phase = s["ph"]
            if phase not in PHASES:
                raise ValueError("fase")
            turn_team, active = int(s["tt"]), int(s["ac"])
            if turn_team not in (0, 1) or not 0 <= active < len(tanks):
                raise ValueError("turno")
            weapon = [WEAPONS[int(i)] for i in s["wp"][:2]]
            ammo = [{w: (None if int(v) < 0 else int(v)) for w, v in zip(WEAPONS, a)}
                    for a in s["am"][:2]]
            nums = [float(s[k]) for k in ("tm", "rt", "wd", "pw", "fu", "cx", "wt")]
            for v in nums + [t.x for t in tanks] + [t.y for t in tanks] + \
                    [sh.x for sh in shots] + [sh.y for sh in shots]:
                if not math.isfinite(v):
                    raise ValueError("número")
            carves = []
            events = s.get("ev")
            if not isinstance(events, list):
                events = s["ev"] = []
            for ev in events:
                if isinstance(ev, list) and ev and ev[0] == "c":
                    carves.append((int(ev[1]), int(ev[2]), max(0, min(80, int(ev[3])))))
            digest = int(s["tg"])
            winner = s.get("wn")
            if winner not in (0, 1, None) or len(weapon) != 2 or len(ammo) != 2:
                raise ValueError("partida")
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            raise ValueError(f"estado inválido: {exc}") from None
        for x, y, r in carves:
            self.terrain.carve(x, y, r)
        if digest != self.terrain.digest() and not self.desync_warned:
            self.desync_warned = True
            events.append(["desync"])
        self.tanks, self.shots, self.mines = tanks, shots, mines
        self.phase, self.turn_team, self.active = phase, turn_team, active
        self.timer, self.retreat, self.wind, self.power, self.fuel, self.cursor, \
            self.water = nums
        self.charging = bool(s.get("ch"))
        self.weapon, self.ammo = weapon, ammo
        self.tick = int(s.get("k", self.tick))
        self.turns = int(s.get("tn", self.turns))
        self.over = bool(s.get("o"))
        self.winner = winner

    def event_log(self, ev):
        kind = ev[0]
        if kind == "kill" and len(ev) == 3 and 0 <= ev[1] < len(self.tanks):
            team = self.tanks[ev[1]].team
            how = {"agua": "se hundió", "caída": "se estrelló"}.get(ev[2], "fue destruido")
            return team, f"un tanque tuyo {how}", "un tanque de {} " + how
        if kind == "rise" and len(ev) == 3 and ev[2]:
            return None, "¡empieza a subir el agua!", None
        if kind == "desync":
            return None, "las dos PCs quedaron con terrenos distintos", None
        return None


# --- vista

TERRAIN = "#7fd4ff"
WATER_COLOR = "#2f7dff"
WEAPON_NAME = {"cañón": "cañón", "racimo": "racimo", "pesado": "mortero pesado",
               "perforador": "perforador", "mina": "mina", "bombardeo": "bombardeo"}
SHOT_COLOR = {"cañón": "#fff3d6", "racimo": "#ffd27a", "pesado": "#ff9a5c",
              "perforador": "#c8ff6a", "bomba": "#ffd27a", "bomblet": "#ffe08a"}
CODE_RGB = (BG, mix(BG, TERRAIN, 0.13), mix(BG, TERRAIN, 0.32), TERRAIN)


def _rgb(color):
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


class View(GameView):
    animated = False
    ambient = 0

    def __init__(self, parent, logic, me, on_move, width, height):
        self.s = height / H
        if W * self.s < width:
            self.s = width / W
        self.vw, self.vh = int(width), int(H * self.s)
        super().__init__(parent, logic, me, on_move, self.vw, self.vh)
        self.canvas.configure(cursor="")
        self.cam = None
        self.fx_list = []           # efectos en coordenadas del mundo
        self.trails = {}            # disparo -> últimas posiciones
        self.items = {}             # clave -> ítems del canvas
        self.last_turn = None
        self.minimap_dirty = 0.0
        self.started = time.monotonic()
        self.co_cache, self.st_cache = {}, {}
        self.frame = 0
        self._build_terrain()
        self._build_static()

    # --- terreno

    def _codes_region(self, cx0, cy0, cx1, cy1):
        """0 vacío, 1 interior, 2 cerca del borde, 3 borde (celdas de la caja, inclusive)."""
        g, codes = self.logic.terrain.g, self.codes
        ex0, ey0, ex1, ey1 = max(0, cx0 - 3), max(0, cy0 - 3), min(GW - 1, cx1 + 3), min(GH - 1, cy1 + 3)
        for cy in range(ey0, ey1 + 1):
            row = cy * GW
            up = row - GW if cy > 0 else None
            down = row + GW if cy < GH - 1 else None
            for cx in range(ex0, ex1 + 1):
                i = row + cx
                if not g[i]:
                    codes[i] = 0
                elif ((up is None or not g[up + cx]) or (down is not None and not g[down + cx])
                      or cx == 0 or not g[i - 1] or cx == GW - 1 or not g[i + 1]):
                    codes[i] = 3
                else:
                    codes[i] = 1
        for cy in range(max(0, ey0 + 1), min(GH, ey1)):
            row = cy * GW
            for cx in range(max(1, ex0 + 1), min(GW - 1, ex1)):
                i = row + cx
                if codes[i] == 1 and (codes[i - 1] == 3 or codes[i + 1] == 3 or
                                      codes[i - GW] == 3 or codes[i + GW] == 3 or
                                      (cx > 1 and codes[i - 2] == 3) or
                                      (cx < GW - 2 and codes[i + 2] == 3) or
                                      (cy > 1 and codes[i - 2 * GW] == 3) or
                                      (cy < GH - 2 and codes[i + 2 * GW] == 3)):
                    codes[i] = 2

    def _ppm(self, x0, y0, w, h):
        codes, colmap, rowmap = self.codes, self.colmap, self.rowmap
        sub = colmap[x0:x0 + w]
        out = bytearray(w * h * 3)
        last_r, line = None, None
        for j in range(h):
            r = rowmap[y0 + j]
            if r != last_r:
                rowcodes = codes[r * GW:(r + 1) * GW]
                row = bytes(map(rowcodes.__getitem__, sub))
                buf = bytearray(w * 3)
                for ch in range(3):
                    buf[ch::3] = row.translate(self.tr[ch])
                last_r, line = r, bytes(buf)
            out[j * w * 3:(j + 1) * w * 3] = line
        return b"P6 %d %d 255\n" % (w, h) + bytes(out)

    def _build_terrain(self):
        self.iw, self.ih = int(W * self.s), int(H * self.s)
        k = CELL * self.s
        self.colmap = [min(GW - 1, int(x / k)) for x in range(self.iw)]
        self.rowmap = [min(GH - 1, int(y / k)) for y in range(self.ih)]
        rgb = [_rgb(col) for col in CODE_RGB]
        self.tr = [bytes.maketrans(bytes(range(4)), bytes(c[ch] for c in rgb)) for ch in range(3)]
        self.codes = bytearray(GW * GH)
        self._codes_region(0, 0, GW - 1, GH - 1)
        self.terrain_img = tk.PhotoImage(data=self._ppm(0, 0, self.iw, self.ih), format="ppm")
        self.terrain_item = self.canvas.create_image(0, 0, image=self.terrain_img, anchor="nw",
                                                     tags="terrain")
        self.shown_digest = self.logic.terrain.digest()

    def _repaint(self, x, y, r):
        """Vuelve a pintar la zona de un cráter."""
        cx0, cy0 = max(0, int((x - r) // CELL) - 1), max(0, int((y - r) // CELL) - 1)
        cx1, cy1 = min(GW - 1, int((x + r) // CELL) + 1), min(GH - 1, int((y + r) // CELL) + 1)
        self._codes_region(cx0, cy0, cx1, cy1)
        k = CELL * self.s
        px0, py0 = max(0, int((cx0 - 3) * k)), max(0, int((cy0 - 3) * k))
        px1, py1 = min(self.iw, int((cx1 + 4) * k) + 1), min(self.ih, int((cy1 + 4) * k) + 1)
        if px1 > px0 and py1 > py0:
            self.terrain_img.put(self._ppm(px0, py0, px1 - px0, py1 - py0), to=(px0, py0))
        self.minimap_dirty = time.monotonic()

    # --- elementos fijos

    def _build_static(self):
        c, s = self.canvas, self.s
        wy = WATER * s
        self.water_rect = c.create_rectangle(0, wy, self.vw, self.vh + 2, outline="",
                                             fill=mix(BG, WATER_COLOR, 0.22))
        self.water_line = c.create_line(0, wy, self.vw, wy, fill=mix(BG, WATER_COLOR, 0.8),
                                        width=2, smooth=True)
        self.water_glow = c.create_line(0, wy, self.vw, wy, fill=mix(BG, WATER_COLOR, 0.35),
                                        width=7, smooth=True)
        c.tag_lower(self.water_glow)
        c.tag_lower("terrain")
        # Minimapa arriba al centro.
        self.mm_w = min(260, int(self.vw * 0.3))
        self.mm_h = int(self.mm_w * H / W)
        self.mm_x, self.mm_y = (self.vw - self.mm_w) // 2, 8
        self.mm_img = None
        self.mm_item = c.create_image(self.mm_x, self.mm_y, anchor="nw", tags="hud")
        c.create_rectangle(self.mm_x - 1, self.mm_y - 1, self.mm_x + self.mm_w + 1,
                           self.mm_y + self.mm_h + 1, outline=mix(BG, GRID, 0.35), tags="hud")
        self.mm_view = c.create_rectangle(0, 0, 0, 0, outline=mix(BG, TEXT, 0.6), tags="hud")
        self.mm_water = c.create_line(0, 0, 0, 0, fill=mix(BG, WATER_COLOR, 0.7), tags="hud")
        self.mm_dots = [c.create_rectangle(0, 0, 0, 0, outline="", fill=P_COLOR[tk.team],
                                           tags="hud") for tk in self.logic.tanks]
        self._minimap()
        f = max(9, int(10 * min(1.4, s / 0.62)))
        self.timer_text = c.create_text(self.vw / 2, self.mm_y + self.mm_h + 22, text="",
                                        fill=TEXT, font=(UI, f + 6), tags="hud")
        self.wind_text = c.create_text(self.vw / 2, self.mm_y + self.mm_h + 46, text="",
                                       fill=DIM, font=(UI, f), tags="hud")
        self.wind_arrow = c.create_line(0, 0, 0, 0, fill=GRID, width=2, arrow="last",
                                        tags="hud")
        self.team_text = [c.create_text(14 if k == 0 else self.vw - 14, 22, text="",
                                        anchor="w" if k == 0 else "e", fill=P_COLOR[k],
                                        font=(UI, f), tags="hud") for k in (0, 1)]
        self.team_bars = [[(c.create_rectangle(0, 0, 0, 0, outline=mix(BG, P_COLOR[k], 0.4),
                                               fill=mix(BG, P_COLOR[k], 0.08), tags="hud"),
                            c.create_rectangle(0, 0, 0, 0, outline="", fill=P_COLOR[k],
                                               tags="hud"))
                           for _ in range(TEAM)] for k in (0, 1)]
        self.weapon_text = c.create_text(self.vw / 2, self.vh - 34, text="", fill=TEXT,
                                         font=(UI, f + 1), tags="hud")
        self.help_text = c.create_text(self.vw / 2, self.vh - 14, text="", fill=DIM,
                                       font=(UI, max(8, f - 1)), tags="hud")
        self.fuel_bg = c.create_rectangle(0, 0, 0, 0, outline=mix(BG, TEXT, 0.3), tags="hud")
        self.fuel_bar = c.create_rectangle(0, 0, 0, 0, outline="", fill=mix(BG, TEXT, 0.6),
                                           tags="hud")
        self.font = (UI, f)
        self.hud_cache = {}

    def _minimap(self):
        t = self.logic.terrain.g
        w, h = self.mm_w, self.mm_h
        cols = [min(GW - 1, int(x * GW / w)) for x in range(w)]
        on, off = bytes(_rgb(mix(BG, TERRAIN, 0.45))), bytes(_rgb(mix(BG, GRID, 0.04)))
        out = bytearray()
        for y in range(h):
            r = min(GH - 1, int(y * GH / h)) * GW
            for cx in cols:
                out += on if t[r + cx] else off
        self.mm_img = tk.PhotoImage(data=b"P6 %d %d 255\n" % (w, h) + bytes(out), format="ppm")
        self.canvas.itemconfigure(self.mm_item, image=self.mm_img)
        self.minimap_dirty = 0.0

    def _co(self, item, *coords):
        """coords() solo si cambió: tocar un ítem obliga a repintar su zona."""
        q = tuple(round(v * 2) for v in coords)
        if self.co_cache.get(item) != q:
            self.co_cache[item] = q
            self.canvas.coords(item, *coords)

    def _st(self, item, state):
        if self.st_cache.get(item) != state:
            self.st_cache[item] = state
            self.canvas.itemconfigure(item, state=state)

    def _hud(self, key, item, **kw):
        if self.hud_cache.get(key) != kw:
            self.hud_cache[key] = kw
            self.canvas.itemconfigure(item, **kw)

    # --- coordenadas

    def sx(self, x):
        return (x - self.cam) * self.s

    def sy(self, y):
        return y * self.s

    def _focus(self, pos):
        lg = self.logic
        shots = [v for k, v in pos.items() if k[0] == "s"]
        if shots:
            return sum(v[0] for v in shots) / len(shots)
        if lg.phase == "aim" and lg.weapon[lg.turn_team] == "bombardeo":
            return pos.get("c", (lg.cursor,))[0]
        tk = pos.get(f"t{lg.active}")
        return tk[0] if tk else W / 2

    # --- cuadro a cuadro

    def draw(self, pos, local):
        lg, c, s = self.logic, self.canvas, self.s
        now = time.monotonic()
        # Terreno: si en el invitado cambió sin evento visto (no debería), repintar todo.
        span = self.vw / s
        target = min(max(0.0, self._focus(pos) - span / 2), max(0.0, W - span))
        if self.cam is None:
            self.cam = target
        elif abs(target - self.cam) * s < 0.6:
            self.cam = target                   # llegó: quieta, así no se repinta todo
        else:
            self.cam += (target - self.cam) * 0.09
        # Cámara redondeada a píxeles: la imagen del terreno se mueve solo si cambia,
        # porque moverla obliga a repintar todo el canvas.
        self.cam = round(self.cam * s) / s
        px = -round(self.cam * s)
        if px != getattr(self, "terrain_px", None):
            self.terrain_px = px
            c.coords(self.terrain_item, px, 0)
        wy = lg.water * s
        self._co(self.water_rect, 0, wy, self.vw, self.vh + 2)
        self.frame += 1
        if self.frame % 4 == 0 or px != getattr(self, "wave_px", None):
            self.wave_px = px
            wave = []
            for k in range(0, 33):
                x = self.vw * k / 32
                wave += [x, wy + 2.2 * math.sin(now * 2.2 + (x / s + self.cam) * 0.03)]
            c.coords(self.water_line, *wave)
            c.coords(self.water_glow, *wave)
        self._draw_tanks(pos, now)
        self._draw_shots(pos)
        self._draw_mines(pos, now)
        self._draw_aim(pos, now)
        self._draw_fx(now)
        self._draw_hud(pos, now)
        if self.minimap_dirty and now - self.minimap_dirty > 0.25:
            self._minimap()
        if self.fx_list or self.frame % 30 == 0:
            c.tag_raise("hud")

    def _tank_items(self, key, team):
        items = self.items.get(key)
        if items is None:
            c = self.canvas
            col = P_COLOR[team]
            items = self.items[key] = {
                "glow": c.create_polygon(0, 0, 0, 0, outline=mix(BG, col, 0.3), fill="",
                                         width=5),
                "body": c.create_polygon(0, 0, 0, 0, outline=col, fill=mix(BG, col, 0.16),
                                         width=1.6),
                "dome": c.create_line(0, 0, 0, 0, fill=col, width=1.6),
                "barrel": c.create_line(0, 0, 0, 0, fill=mix(col, "#ffffff", 0.3), width=2.4,
                                        capstyle="round"),
                "hp": c.create_text(0, 0, text="", fill=mix(BG, col, 0.85), font=self.font),
                "mark": c.create_polygon(0, 0, 0, 0, fill=col, outline=""),
            }
        return items

    def _draw_tanks(self, pos, now):
        c, s, lg = self.canvas, self.s, self.logic
        for i in range(len(lg.tanks)):
            v = pos.get(f"t{i}")
            if v is None:
                continue
            x, y, team, alive, hp, face, angle = v[:7]
            it = self._tank_items(f"t{i}", team)
            X, Y = self.sx(x), self.sy(y)
            k = s * 1.45
            col = P_COLOR[team] if alive else mix(BG, P_COLOR[team], 0.3)
            body = [X - 9 * k, Y, X + 9 * k, Y, X + 7 * k, Y - 5 * k, X - 7 * k, Y - 5 * k]
            self._co(it["glow"], *body)
            self._co(it["body"], *body)
            self._co(it["dome"], X - 5 * k, Y - 5 * k, X - 3 * k, Y - 9 * k, X + 3 * k,
                     Y - 9 * k, X + 5 * k, Y - 5 * k)
            a = math.radians(angle)
            bx, by = X, Y - 8 * k
            self._co(it["barrel"], bx, by, bx + math.cos(a) * face * 12 * k,
                     by - math.sin(a) * 12 * k)
            state = "normal" if alive else "hidden"
            for name in ("barrel", "hp", "glow"):
                self._st(it[name], state)
            if not alive:
                self._hud(("dead", i), it["body"], outline=col)
                self._st(it["mark"], "hidden")
                continue
            self._co(it["hp"], X, Y - 22 * k)
            self._hud(("hp", i), it["hp"], text=str(max(0, int(hp))))
            active = i == lg.active and lg.phase in ("aim", "retreat") and not lg.over
            if active:
                bob = 3 * math.sin(now * 5)
                top = Y - 32 * k + bob
                self._co(it["mark"], X - 5 * k, top, X + 5 * k, top, X, top + 6 * k)
                self._st(it["mark"], "normal")
            else:
                self._st(it["mark"], "hidden")

    def _draw_shots(self, pos):
        c, s = self.canvas, self.s
        seen = set()
        for key, v in pos.items():
            if key[0] != "s":
                continue
            seen.add(key)
            x, y, kind = v[0], v[1], SHOT_KINDS[int(v[2])]
            trail = self.trails.setdefault(key, [])
            trail.append((x, y))
            del trail[:-14]
            it = self.items.get(key)
            if it is None:
                col = SHOT_COLOR[kind]
                r = (4.5 if kind in ("pesado",) else 2.5 if kind == "bomblet" else 3.4) * s * 1.2
                it = self.items[key] = {
                    "trail": c.create_line(0, 0, 0, 0, fill=mix(BG, col, 0.4), width=2,
                                           smooth=True),
                    "dot": c.create_oval(0, 0, 0, 0, fill=col, outline=""),
                    "r": r,
                }
            r = it["r"]
            X, Y = self.sx(x), self.sy(y)
            if Y < 0:                           # fuera de pantalla por arriba: flechita
                Y = 6
            c.coords(it["dot"], X - r, Y - r, X + r, Y + r)
            if len(trail) > 1:
                c.coords(it["trail"], *[v for px, py in trail for v in (self.sx(px), self.sy(py))])
        for key in [k for k in self.items if k[0] == "s" and k not in seen]:
            for name in ("trail", "dot"):
                c.delete(self.items[key][name])
            del self.items[key]
            self.trails.pop(key, None)

    def _draw_mines(self, pos, now):
        c, s = self.canvas, self.s
        seen = set()
        for key, v in pos.items():
            if key[0] != "m":
                continue
            seen.add(key)
            x, y, state = v[0], v[1], int(v[2])
            it = self.items.get(key)
            if it is None:
                it = self.items[key] = {
                    "body": c.create_oval(0, 0, 0, 0, outline="#ffb36b", width=1.5,
                                          fill=mix(BG, "#ffb36b", 0.2)),
                    "led": c.create_oval(0, 0, 0, 0, outline="", fill="#ff5a5a"),
                }
            X, Y = self.sx(x), self.sy(y)
            r = 4 * s * 1.2
            c.coords(it["body"], X - r, Y - r, X + r, Y + r * 0.4)
            rate = 12 if state == 2 else 2.5
            on = state > 0 and math.sin(now * rate * math.tau / 2) > 0
            c.coords(it["led"], X - 1.6, Y - r - 2, X + 1.6, Y - r + 1)
            c.itemconfigure(it["led"], state="normal" if on else "hidden")
        for key in [k for k in self.items if k[0] == "m" and k not in seen]:
            c.delete(self.items[key]["body"])
            c.delete(self.items[key]["led"])
            del self.items[key]

    def _draw_aim(self, pos, now):
        c, s, lg = self.canvas, self.s, self.logic
        key = None
        v = pos.get(f"t{lg.active}")
        if not lg.over and lg.phase == "aim" and v is not None:
            key = (round(v[0]), round(v[1]), v[5], round(v[6]), round(lg.power, 2),
                   lg.charging, lg.weapon[lg.turn_team], round(pos.get("c", (0,))[0]),
                   round(self.cam))
        if key == getattr(self, "aim_key", None):
            return
        self.aim_key = key
        c.delete("aim")
        if lg.over or lg.phase != "aim":
            return
        team = lg.turn_team
        v = pos.get(f"t{lg.active}")
        if v is None or not v[3]:
            return
        x, y, _, _, _, face, angle = v[:7]
        col = P_COLOR[team]
        weapon = lg.weapon[team]
        if weapon == "bombardeo":
            cx = self.sx(pos.get("c", (lg.cursor,))[0])
            c.create_line(cx, 0, cx, self.vh, fill=mix(BG, col, 0.35), dash=(4, 6), tags="aim")
            for dx in (-34, 0, 34):
                X = cx + dx * s
                c.create_line(X - 6, 64, X + 6, 64, fill=col, width=2, tags="aim")
                c.create_line(X, 58, X, 70, fill=col, width=2, tags="aim")
            return
        if weapon == "mina":
            return
        a = math.radians(angle)
        X, Y = self.sx(x), self.sy(y - 9)
        for k in range(3, 9):
            px = X + math.cos(a) * face * k * 8 * s * 1.2
            py = Y - math.sin(a) * k * 8 * s * 1.2
            r = 1.6
            c.create_oval(px - r, py - r, px + r, py + r, fill=mix(BG, col, 0.9 - k * 0.07),
                          outline="", tags="aim")
        if lg.charging:
            w = 46 * s * 1.2
            bx, by = self.sx(x) - w / 2, self.sy(y) + 10 * s
            c.create_rectangle(bx, by, bx + w, by + 5, outline=mix(BG, col, 0.5), tags="aim")
            c.create_rectangle(bx, by, bx + w * lg.power, by + 5, outline="",
                               fill=mix(col, "#ffd27a", lg.power), tags="aim")

    def _draw_hud(self, pos, now):
        c, lg = self.canvas, self.logic
        # Minimapa: vista actual, agua y tanques.
        kx, ky = self.mm_w / W, self.mm_h / H
        span = self.vw / self.s
        self._co(self.mm_view, self.mm_x + self.cam * kx, self.mm_y,
                 self.mm_x + (self.cam + span) * kx, self.mm_y + self.mm_h)
        wy = self.mm_y + lg.water * ky
        self._co(self.mm_water, self.mm_x, wy, self.mm_x + self.mm_w, wy)
        for i, item in enumerate(self.mm_dots):
            v = pos.get(f"t{i}")
            if v is None or not v[3]:
                self._st(item, "hidden")
                continue
            X, Y = self.mm_x + round(v[0] * kx), self.mm_y + round(v[1] * ky)
            big = 2.5 if i == lg.active else 1.6
            self._co(item, X - big, Y - big * 1.6, X + big, Y)
            self._st(item, "normal")
        # Equipos: tanques vivos y vida de cada uno.
        for team in (0, 1):
            alive = sum(1 for t in lg.tanks if t.alive and t.team == team)
            who = "vos" if team == self.me else "rival"
            self._hud(("team", team), self.team_text[team],
                      text=f"{who}  ·  {alive} tanque{'s' if alive != 1 else ''}")
            idx = lg.team_idx[team]
            for k, (bg, bar) in enumerate(self.team_bars[team]):
                tk = lg.tanks[idx[k]]
                w = 70
                x0 = 14 if team == 0 else self.vw - 14 - w
                y0 = 36 + k * 11
                self._co(bg, x0, y0, x0 + w, y0 + 5)
                frac = max(0, tk.hp) / lg.max_hp if tk.alive else 0
                self._co(bar, x0, y0, x0 + w * frac, y0 + 5)
        # Tiempo y viento.
        if lg.over:
            timer = ""
        elif lg.phase == "aim":
            timer = str(max(0, math.ceil(lg.timer)))
        elif lg.phase == "retreat":
            timer = f"retirada {max(0, math.ceil(lg.retreat))}"
        else:
            timer = ""
        col = P_COLOR[lg.turn_team]
        self._hud("timer", self.timer_text, text=timer,
                  fill=WARN if lg.phase == "aim" and lg.timer < 6 else col)
        wind = lg.wind
        level = max(WIND_ACC) or 1
        if wind:
            self._hud("wind", self.wind_text, text="viento")
            L = 10 + 50 * abs(wind) / level
            cx, cy = self.vw / 2, self.mm_y + self.mm_h + 62
            d = 1 if wind > 0 else -1
            self._co(self.wind_arrow, cx - d * L / 2, cy, cx + d * L / 2, cy)
            self._st(self.wind_arrow, "normal")
        else:
            self._hud("wind", self.wind_text, text="sin viento")
            self._st(self.wind_arrow, "hidden")
        # Arma y combustible del equipo en turno.
        team = lg.turn_team
        weapon = lg.weapon[team]
        ammo = lg.ammo[team][weapon]
        mine = team == self.me
        if lg.over:
            wtext, help_text = "", ""
        else:
            wtext = WEAPON_NAME[weapon] + ("" if ammo is None else f"  ×{ammo}")
            if not mine:
                wtext = f"turno del rival  ·  {wtext}"
            if weapon == "bombardeo":
                help_text = "← → mover la mira   ·   Espacio soltar bombas   ·   Shift arma"
            elif weapon == "mina":
                help_text = "← → manejar   ·   Espacio dejar mina   ·   Shift arma"
            else:
                help_text = "← → manejar   ·   ↑ ↓ ángulo   ·   Espacio cargar y disparar   ·   Shift arma"
            if not mine or lg.phase != "aim":
                help_text = ""
        self._hud("weapon", self.weapon_text, text=wtext, fill=col if mine else DIM)
        self._hud("help", self.help_text, text=help_text)
        show_fuel = lg.phase in ("aim", "retreat") and not lg.over
        w = 90
        x0, y0 = self.vw / 2 - w / 2, self.vh - 52
        self._co(self.fuel_bg, x0, y0, x0 + w, y0 + 4)
        self._co(self.fuel_bar, x0, y0, x0 + w * max(0.0, lg.fuel) / FUEL, y0 + 4)
        for item in (self.fuel_bg, self.fuel_bar):
            self._st(item, "normal" if show_fuel else "hidden")

    # --- efectos (en coordenadas del mundo)

    def _add_fx(self, kind, x, y, **kw):
        self.fx_list.append({"kind": kind, "x": x, "y": y, "born": time.monotonic(), **kw})

    def _draw_fx(self, now):
        c, s = self.canvas, self.s
        c.delete("wfx")
        keep = []
        for e in self.fx_list:
            t = now - e["born"]
            X, Y = self.sx(e["x"]), self.sy(e["y"])
            kind = e["kind"]
            if kind == "boom":
                life = 0.7
                if t > life:
                    continue
                k = t / life
                r = e["r"] * s
                if k < 0.35:
                    rr = r * (0.6 + 1.2 * k)
                    c.create_oval(X - rr, Y - rr, X + rr, Y + rr, outline="",
                                  fill=mix("#fff3d6", BG, k / 0.35), tags="wfx")
                rr = r * (0.8 + 1.4 * k)
                c.create_oval(X - rr, Y - rr, X + rr, Y + rr, outline=mix(e["col"], BG, k),
                              width=2, tags="wfx")
                for vx, vy in e["parts"]:
                    px = X + vx * t * s
                    py = Y + (vy * t + 160 * t * t) * s
                    c.create_line(px, py, px - vx * 0.03 * s, py - vy * 0.03 * s,
                                  fill=mix(e["col"], BG, k), width=2, tags="wfx")
            elif kind == "splash":
                life = 0.9
                if t > life:
                    continue
                k = t / life
                for vx, vy in e["parts"]:
                    px = X + vx * t * s
                    py = Y + (vy * t + 300 * t * t) * s
                    c.create_oval(px - 1.5, py - 1.5, px + 1.5, py + 1.5, outline="",
                                  fill=mix(WATER_COLOR, BG, k), tags="wfx")
            elif kind == "text":
                life = 1.4
                if t > life:
                    continue
                k = t / life
                c.create_text(X, Y - 30 * k * s - 20, text=e["text"], fill=mix(e["col"], BG, k * k),
                              font=(UI, max(9, int(11 * s / 0.62)), "bold"), tags="wfx")
            elif kind == "dig":
                life = 0.6
                if t > life:
                    continue
                k = t / life
                c.create_line(X, Y, self.sx(e["x1"]), self.sy(e["y1"]),
                              fill=mix("#c8ff6a", BG, k), width=3, tags="wfx")
            elif kind == "banner":
                life = 1.6
                if t > life:
                    continue
                k = t / life
                c.create_text(self.vw / 2, self.vh * 0.36 - 14 * k, text=e["text"],
                              fill=mix(e["col"], BG, k * k),
                              font=(UI, max(14, int(20 * s / 0.62)), "bold"), tags="wfx")
            keep.append(e)
        self.fx_list = keep

    def effects(self, events):
        lg = self.logic
        for ev in events:
            try:
                kind = ev[0]
                if kind == "c":
                    self._repaint(int(ev[1]), int(ev[2]), int(ev[3]))
                elif kind == "x":
                    _, x, y, r = ev
                    sound.play("boom_huge" if r >= 40 else "boom_big" if r >= 22 else
                               "boom_small")
                    rnd = random.Random(x * 31 + y)
                    parts = [(rnd.uniform(-1, 1) * (60 + 4 * r), rnd.uniform(-1.2, 0.3) *
                              (60 + 4 * r)) for _ in range(10 + r // 3)]
                    self._add_fx("boom", x, y, r=r, col="#ffd27a", parts=parts)
                elif kind == "splash":
                    sound.play("drop")
                    rnd = random.Random(int(ev[1]))
                    parts = [(rnd.uniform(-70, 70), rnd.uniform(-220, -90)) for _ in range(14)]
                    self._add_fx("splash", ev[1], ev[2], parts=parts)
                elif kind == "hurt" and 0 <= ev[1] < len(lg.tanks):
                    tk = lg.tanks[ev[1]]
                    self._add_fx("text", tk.x, tk.y - 18, text=f"-{ev[2]}",
                                 col=mix(P_COLOR[tk.team], "#ffffff", 0.3))
                elif kind == "kill" and 0 <= ev[1] < len(lg.tanks):
                    sound.play("player_down")
                elif kind == "fire":
                    w = ev[2]
                    sound.play({"perforador": "missile", "mina": "place",
                                "bombardeo": "alarm"}.get(w, "art_fire"))
                elif kind == "split":
                    sound.play("shot_soft")
                elif kind == "dig":
                    _, x0, y0, x1, y1 = ev
                    self._add_fx("dig", x0, y0, x1=x1, y1=y1)
                elif kind == "beep":
                    sound.play("mark")
                elif kind == "weapon":
                    sound.play("weapon")
                elif kind == "timeout":
                    sound.play("ui_back")
                elif kind == "rise" and ev[2]:
                    sound.play("alarm")
                    self._add_fx("banner", 0, 0, text="¡sube el agua!", col=WATER_COLOR)
                elif kind == "turn":
                    team = ev[1]
                    mine = team == self.me
                    sound.play("go" if mine else "countdown")
                    self._add_fx("banner", 0, 0, text="tu turno" if mine else "turno del rival",
                                 col=P_COLOR[team])
            except (TypeError, ValueError, IndexError, KeyError):
                continue

    def redraw(self):
        pass


SPEC = GameSpec(
    id="batallon",
    name="batallón",
    blurb="por turnos: 4 tanques por equipo en mapas grandes que se rompen",
    logic=Logic,
    view=View,
    realtime=True,
    options=[
        Option("map", "mapa", [("al azar", "azar"), ("montañas", "montañas"),
                               ("islas", "islas"), ("cavernas", "cavernas"),
                               ("cañón", "cañón"), ("puentes", "puentes")]),
        Option("time", "turno", [("30 s", 30), ("45 s", 45), ("60 s", 60)], default=1),
        Option("hp", "vida", [("100", 100), ("150", 150)]),
        Option("wind", "viento", [("suave", 1), ("fuerte", 2), ("sin viento", 0)]),
    ],
)
