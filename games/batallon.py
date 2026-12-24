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
import zlib

from games.base import GameLogic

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
        space_down = hold[4] and not self.prev_space[team]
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
