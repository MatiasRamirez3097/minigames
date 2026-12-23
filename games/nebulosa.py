"""Nebulosa: naves cooperativas con scroll vertical, en tiempo real.

Los dos jugadores vuelan juntos contra oleadas de enemigos que entran en
formaciones. Cada sector termina con un jefe que tiene partes que se rompen
por separado y cambia de patrón de disparo al perder vida. Las mejoras caen de
algunos enemigos (y de las formaciones derribadas enteras). El equipo comparte
las vidas; cada uno lleva su puntaje.

Controles: flechas para mover, Espacio mantenido para disparar, Shift para el
pulso (borra las balas enemigas y daña a todos).

Red: el anfitrión simula todo. El invitado mueve su nave en su propia PC (para
que responda al instante) y manda su posición, si está disparando y el número
de vida de la nave (gen): así, cuando reaparece, el anfitrión no toma por buena
una posición de la vida anterior.
"""

import math
import random
import time
import tkinter as tk

from core.sound import sound
from core.fx import mix
from core.theme import BG, DIM, GRID, P_COLOR, TEXT, UI
from games.base import GameLogic, GameSpec, GameView, Option

W, H = 400, 480
TICK = 1 / 60
SHIP_SPEED = 210.0
SHIP_HIT = 3.5                  # radio de la nave para las balas (chico, como en el género)
SHIP_BODY = 9.0                 # radio para chocar con enemigos
SPAWN = ((W * 0.38, H - 50), (W * 0.62, H - 50))
GUN_COOLDOWN = 0.1
BULLET_SPEED = 520.0
MISSILE_EVERY = 0.45
MISSILE_SPEED = 300.0
LASER_DPS = 16.0
LASER_HALF = 7
RESPAWN_TIME = 1.8
SPAWN_SHIELD = 3.0
PULSE_START, PULSE_MAX = 2, 5
SPECIAL_TIME = 15.0
SCROLL = 30.0                   # velocidad del fondo (y de los asteroides)
ITEM_SPEED = 45.0
MAX_ENEMY_BULLETS = 420
SECTOR_WAVES = 44.0             # segundos de oleadas antes del jefe
BREAK_FIRST, BREAK_SECTOR = 2.5, 4.0

ITEMS = ("arma", "laser", "misiles", "escudo", "pulso", "vida")
ITEM_NAME = {"arma": "mejor arma", "laser": "láser", "misiles": "misiles", "escudo": "escudo",
             "pulso": "pulso extra", "vida": "vida extra"}
ITEM_WEIGHTS = (4, 2, 2, 2, 1.5, 0.6)
# tipo: (radio, vida, puntos, probabilidad de soltar mejora)
ENEMY = {
    "zumbador": (8, 2, 50, 0.0),
    "kamikaze": (9, 4, 80, 0.06),
    "minador": (11, 10, 150, 0.25),
    "fragata": (14, 25, 300, 0.35),
    "torreta": (12, 18, 200, 0.3),
}
ENEMY_TYPES = tuple(ENEMY)
BOSSES = ("crucero", "nucleo", "colmena")
BOSS_NAME = {"crucero": "crucero", "nucleo": "núcleo", "colmena": "colmena"}
BOSS_HP = {"crucero": 900, "nucleo": 1100, "colmena": 1000}
BOSS_CORE_R = {"crucero": 26, "nucleo": 22, "colmena": 24}
PART_R = 14
BOSS_Y = 95
DIFFICULTY = {   # (cantidad de enemigos, velocidad de sus balas, cadencia de disparo)
    "fácil": (0.8, 0.8, 0.7),
    "normal": (1.0, 1.0, 1.0),
    "difícil": (1.2, 1.15, 1.35),
}


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


class Ship:
    __slots__ = ("x", "y", "alive", "gen", "shield", "hits", "level", "special", "special_t",
                 "pulses", "cool", "mcool", "fire", "respawn", "laser_on")

    def __init__(self, x, y):
        self.x, self.y = x, y
        self.alive = True
        self.gen = 0
        self.shield = SPAWN_SHIELD      # invulnerable al aparecer
        self.hits = 0                   # escudo: aguanta un impacto
        self.level = 0                  # arma: 0 simple, 1 doble, 2 triple, 3 quíntuple
        self.special = ""               # "laser" o "misiles" mientras dure
        self.special_t = 0.0
        self.pulses = PULSE_START
        self.cool = 0.0
        self.mcool = 0.0
        self.fire = False
        self.respawn = 0.0
        self.laser_on = False


class Enemy:
    __slots__ = ("id", "kind", "x", "y", "vx", "vy", "hp", "maxhp", "t", "cool", "pat", "form",
                 "burst", "x0", "phase", "locked")

    def __init__(self, id, kind, x, y, hp_scale=1.0):
        self.id, self.kind, self.x, self.y = id, kind, x, y
        self.vx = self.vy = 0.0
        self.maxhp = self.hp = max(1, round(ENEMY[kind][1] * hp_scale))
        self.t = 0.0
        self.cool = 1.0
        self.pat = ""
        self.form = None
        self.burst = 0
        self.x0 = x
        self.phase = 0.0
        self.locked = False


class Shot:
    """Bala: de un jugador (owner 0/1; kind 0 bala, 1 misil) o enemiga (owner -1;
    kind 0 chica, 1 orbe, 2 mina)."""
    __slots__ = ("id", "x", "y", "vx", "vy", "kind", "owner", "dmg", "age")

    def __init__(self, id, x, y, vx, vy, kind=0, owner=-1, dmg=1.0):
        self.id, self.x, self.y, self.vx, self.vy = id, x, y, vx, vy
        self.kind, self.owner, self.dmg = kind, owner, dmg
        self.age = 0.0


class Boss:
    __slots__ = ("kind", "x", "y", "hp", "maxhp", "t", "parts", "entering", "cd", "spin",
                 "beam", "beam_t", "beam_a")

    def __init__(self, kind, scale):
        self.kind = kind
        self.x, self.y = W / 2, -70.0
        self.maxhp = self.hp = round(BOSS_HP[kind] * scale)
        self.t = 0.0
        if kind == "crucero":
            offsets = [(-62, 8), (62, 8)]
            part_hp = 90
        elif kind == "colmena":
            offsets = [(-72, -2), (0, 26), (72, -2)]
            part_hp = 80
        else:
            offsets = [(0, 0)] * 4          # escudos que giran: la posición sale del ángulo
            part_hp = 70
        self.parts = [[ox, oy, round(part_hp * scale)] for ox, oy in offsets]
        self.entering = True
        self.cd = {}
        self.spin = 0.0
        self.beam = 0                       # 0 apagado, 1 aviso, 2 disparando
        self.beam_t = 0.0
        self.beam_a = 0.0                   # grados respecto de "hacia abajo"

    def phase(self):
        f = self.hp / self.maxhp
        return 0 if f > 0.66 else 1 if f > 0.33 else 2

    def part_pos(self, k):
        if self.kind == "nucleo":
            a = self.t * 1.4 + k * math.pi / 2
            return self.x + 46 * math.cos(a), self.y + 46 * math.sin(a)
        ox, oy, _ = self.parts[k]
        return self.x + ox, self.y + oy


class Logic(GameLogic):
    flip_p1 = False                     # cooperativo: los dos ven la cancha igual
    interpolate = True

    def __init__(self, options, seed, starter):
        super().__init__(options, seed, starter)
        self.total = options["sectors"]                 # 0: sin fin
        self.diff = DIFFICULTY[options["difficulty"]]
        self.lives = options["lives"]
        self.rng = random.Random(seed)
        self.tick = 0
        self.next_id = 1
        self.won = False
        self.score = [0, 0]
        self.events = []
        self.ships = [Ship(*SPAWN[0]), Ship(*SPAWN[1])]
        self.enemies = []
        self.pshots = []
        self.eshots = []
        self.items = []                 # [id, tipo, x, y]
        self.boss = None
        self.sector = 1
        self.phase = "break"            # break, waves, boss
        self.rest = BREAK_FIRST
        self.clock = 0.0                # tiempo dentro del sector
        self.queue = []                 # (segundo, función de aparición, argumentos)
        self.forms = {}                 # formación -> [vivos, derribados por jugadores, última x, y]

    # --- interfaz del motor de tiempo real

    def local_state(self, p):
        sh = self.ships[p]
        return (round(sh.x, 1), round(sh.y, 1), int(sh.fire), sh.gen)

    def local_move(self, p, s, keys):
        sh = self.ships[p]
        if not (isinstance(s, (list, tuple)) and len(s) == 4) or s[3] != sh.gen or not sh.alive:
            x, y = sh.x, sh.y               # nave nueva (reapareció) o muerta: tomar la del juego
        else:
            x, y = s[0], s[1]
        if sh.alive:
            dx = ("Right" in keys) - ("Left" in keys)
            dy = ("Down" in keys) - ("Up" in keys)
            if dx and dy:
                dx, dy = dx * 0.7071, dy * 0.7071
            x = clamp(x + dx * SHIP_SPEED * TICK, 10, W - 10)
            y = clamp(y + dy * SHIP_SPEED * TICK, 14, H - 12)
        return (round(x, 1), round(y, 1), int("space" in keys and sh.alive), sh.gen)

    def apply_local(self, p, s):
        if not (isinstance(s, (list, tuple)) and len(s) == 4 and all(is_num(v) for v in s)):
            return
        sh = self.ships[p]
        if int(s[3]) != sh.gen or not sh.alive:
            return                          # posición de una vida anterior
        sh.x = clamp(float(s[0]), 10, W - 10)
        sh.y = clamp(float(s[1]), 14, H - 12)
        sh.fire = bool(s[2])

    def press(self, p, key):
        if key == "shift":
            self._pulse(p)

    def positions(self):
        pos = {}
        for p, sh in enumerate(self.ships):
            pos[f"s{p}"] = (sh.x, sh.y, sh.alive, int(sh.shield > 0) + 2 * int(sh.hits > 0),
                            sh.level, sh.special, sh.laser_on)
        for e in self.enemies:
            pos[f"e{e.id}"] = (e.x, e.y, e.kind, e.hp, e.maxhp)
        for b in self.pshots:
            pos[f"b{b.id}"] = (b.x, b.y, b.kind, b.owner)
        for b in self.eshots:
            pos[f"x{b.id}"] = (b.x, b.y, b.kind)
        for uid, kind, x, y in self.items:
            pos[f"u{uid}"] = (x, y, kind)
        bo = self.boss
        if bo is not None:
            pos["B"] = (bo.x, bo.y, bo.kind, bo.hp, bo.maxhp, tuple(pt[2] for pt in bo.parts),
                        bo.beam, bo.beam_a, bo.entering, bo.t)
        return pos

    def event_log(self, ev):
        kind = ev[0]
        if kind == "sector" and len(ev) == 2:
            return None, f"sector {ev[1]}", None
        if kind == "boss" and len(ev) == 2 and ev[1] in BOSS_NAME:
            return None, f"¡se acerca el {BOSS_NAME[ev[1]]}!", None
        if kind == "bossdown" and len(ev) == 4 and ev[3] in BOSS_NAME:
            return None, f"{BOSS_NAME[ev[3]]} destruido", None
        if kind == "down" and len(ev) == 4 and ev[1] in (0, 1):
            return ev[1], "te derribaron", "derribaron a {}"
        if kind == "pickup" and len(ev) == 3 and ev[1] in (0, 1) and ev[2] in ITEM_NAME:
            name = ITEM_NAME[ev[2]]
            return ev[1], f"agarraste {name}", "{} agarró " + name
        return None

    def points(self):
        return self.score

    def info(self):
        return f"vidas {self.lives}"

    def header_text(self):
        total = f" de {self.total}" if self.total else ""
        boss = "  ·  jefe" if self.phase == "boss" else ""
        return f"sector {self.sector}{total}{boss}"

    def result_text(self):
        if self.won:
            return f"¡atravesaron los {self.total} sectores!"
        return f"cayeron en el sector {self.sector}"

    def progress(self):
        return self.total if self.won else self.sector

    @staticmethod
    def progress_label(n):
        return f"sector {n}"

    # --- utilidades

    def _id(self):
        self.next_id += 1
        return self.next_id

    def _hp_scale(self):
        return 1 + 0.12 * (self.sector - 1)

    def _target(self, x, y):
        """Nave viva más cercana (o None)."""
        best = None
        for sh in self.ships:
            if sh.alive:
                d = (sh.x - x) ** 2 + (sh.y - y) ** 2
                if best is None or d < best[0]:
                    best = (d, sh)
        return best[1] if best else None

    def _eshot(self, x, y, angle, speed, kind=0):
        if len(self.eshots) >= MAX_ENEMY_BULLETS:
            return
        sp = speed * self.diff[1]
        self.eshots.append(Shot(self._id(), x, y, math.cos(angle) * sp, math.sin(angle) * sp,
                                kind))

    def _aimed(self, x, y, speed, n=1, spread=0.0, kind=0):
        t = self._target(x, y)
        base = math.atan2(t.y - y, t.x - x) if t else math.pi / 2
        for k in range(n):
            off = (k - (n - 1) / 2) * spread
            self._eshot(x, y, base + off, speed, kind)

    def _fan(self, x, y, n, spread, speed, kind=0, center=math.pi / 2):
        for k in range(n):
            a = center + (k - (n - 1) / 2) * (spread / max(1, n - 1))
            self._eshot(x, y, a, speed, kind)

    def _ring(self, x, y, n, speed, offset=0.0, kind=1):
        for k in range(n):
            self._eshot(x, y, offset + 2 * math.pi * k / n, speed, kind)

    def _ready(self, holder, key, every):
        """Temporizador de disparo: True cada `every` segundos (ajustado por la dificultad)."""
        holder[key] = holder.get(key, every * 0.5) - TICK
        if holder[key] <= 0:
            holder[key] = every / self.diff[2]
            return True
        return False

    # --- simulación (solo en el anfitrión)

    def step(self):
        if self.over:
            return
        self.tick += 1
        self._director()
        for p, sh in enumerate(self.ships):
            self._ship_tick(p, sh)
        self._move_pshots()
        for e in list(self.enemies):
            self._enemy_tick(e)
        if self.boss is not None:
            self._boss_tick(self.boss)
        self._move_eshots()
        self._bodies()
        self._items()
        if self.lives <= 0 and not any(sh.alive for sh in self.ships):
            self.over, self.won = True, False
            self.events.append(["lost", self.sector])

    # sectores y oleadas

    def _director(self):
        if self.phase == "break":
            self.rest -= TICK
            if self.rest <= 0:
                self.phase = "waves"
                self.clock = 0.0
                self.queue = self._sector_script()
                self.events.append(["sector", self.sector])
            return
        if self.phase == "waves":
            self.clock += TICK
            while self.queue and self.queue[0][0] <= self.clock:
                _, fn, args = self.queue.pop(0)
                fn(*args)
            if not self.queue and (not self.enemies or self.clock > SECTOR_WAVES + 8):
                self.phase = "boss"
                kind = BOSSES[(self.sector - 1) % len(BOSSES)]
                self.boss = Boss(kind, 1 + 0.3 * (self.sector - 1))
                self.events.append(["boss", kind])

    def _sector_script(self):
        rng = self.rng
        out = []
        t = 1.0
        gap = 3.3 / self.diff[0]
        n = self.sector
        kinds = [("formacion", 5), ("kamikazes", 2 + (n > 1)), ("fragata", 1 + (n > 1)),
                 ("minador", 1 + (n > 2)), ("torretas", 0 if n < 2 else 2)]
        while t < SECTOR_WAVES:
            kind = rng.choices([k for k, w in kinds if w], [w for k, w in kinds if w])[0]
            out.extend(self._wave(kind, t))
            t += gap * rng.uniform(0.8, 1.25)
        out.sort(key=lambda e: e[0])
        return out

    def _wave(self, kind, t):
        rng, n, cnt = self.rng, self.sector, self.diff[0]
        out = []
        if kind == "formacion":
            size = round((5 + n // 2) * cnt)
            form = self._id()
            pattern = rng.choice(("seno", "arco"))
            side = rng.choice((-1, 1))
            x0 = rng.uniform(70, W - 70)
            y0 = rng.uniform(50, 140)
            self.forms[form] = [size, 0, 0.0, 0.0]
            for k in range(size):
                out.append((t + k * 0.28, self._spawn_zumbador, (pattern, x0, y0, side, form)))
        elif kind == "kamikazes":
            for k in range(max(1, round((3 + n // 2) * cnt))):
                out.append((t + k * 0.45, self._spawn_simple,
                            ("kamikaze", rng.uniform(30, W - 30))))
        elif kind == "fragata":
            for k in range(1 + (n > 2 and rng.random() < 0.5)):
                out.append((t + k * 1.2, self._spawn_simple, ("fragata", rng.uniform(60, W - 60))))
        elif kind == "minador":
            out.append((t, self._spawn_minador, (rng.choice((-1, 1)), rng.uniform(60, 150))))
        elif kind == "torretas":
            for k in range(2):
                out.append((t + k * 0.9, self._spawn_simple, ("torreta", rng.uniform(40, W - 40))))
        return out

    def _spawn_zumbador(self, pattern, x0, y0, side, form):
        if pattern == "seno":
            e = Enemy(self._id(), "zumbador", x0, -14, self._hp_scale())
            e.vy = 110
        else:
            x = -16 if side > 0 else W + 16
            e = Enemy(self._id(), "zumbador", x, y0, self._hp_scale())
            e.vx = 160 * side
        e.pat, e.form, e.x0 = pattern, form, x0
        e.cool = self.rng.uniform(1.0, 3.0)
        self.enemies.append(e)

    def _spawn_simple(self, kind, x):
        e = Enemy(self._id(), kind, x, -18, self._hp_scale())
        if kind == "kamikaze":
            e.vy = 90
        elif kind == "fragata":
            e.vy = 70
            e.phase = self.rng.uniform(70, 170)       # altura donde se queda
            e.vx = self.rng.choice((-30, 30))
            e.cool = 1.4
        elif kind == "torreta":
            e.vy = SCROLL * 1.6
            e.cool = 1.2
        self.enemies.append(e)

    def _spawn_minador(self, side, y):
        e = Enemy(self._id(), "minador", -16 if side > 0 else W + 16, y, self._hp_scale())
        e.vx = 70 * side
        e.cool = 0.8
        self.enemies.append(e)

    # naves

    def _ship_tick(self, p, sh):
        if not sh.alive:
            sh.respawn -= TICK
            if sh.respawn <= 0 and self.lives > 0:
                self.lives -= 1
                sh.x, sh.y = SPAWN[p]
                sh.alive = True
                sh.gen += 1
                sh.shield = SPAWN_SHIELD
                sh.fire = False
                self.events.append(["respawn", p])
            return
        sh.shield = max(0.0, sh.shield - TICK)
        if sh.special:
            sh.special_t -= TICK
            if sh.special_t <= 0:
                sh.special = ""
        sh.cool -= TICK
        sh.mcool -= TICK
        sh.laser_on = bool(sh.fire and sh.special == "laser")
        if not sh.fire:
            return
        if sh.laser_on:
            self._laser(p, sh)
        elif sh.cool <= 0:
            sh.cool = GUN_COOLDOWN
            spreads = ((0,), (-5, 5), (-8, 0, 8), (-16, -8, 0, 8, 16))[sh.level]
            for k, deg in enumerate(spreads):
                if sh.level == 1:
                    x, a = sh.x + deg, -math.pi / 2
                else:
                    x, a = sh.x, -math.pi / 2 + math.radians(deg)
                self.pshots.append(Shot(self._id(), x, sh.y - 10, math.cos(a) * BULLET_SPEED,
                                        math.sin(a) * BULLET_SPEED, 0, p, 1.0))
        if sh.special == "misiles" and sh.mcool <= 0:
            sh.mcool = MISSILE_EVERY
            for side in (-1, 1):
                self.pshots.append(Shot(self._id(), sh.x + 9 * side, sh.y, 60 * side, -160, 1, p,
                                        2.0))

    def _laser(self, p, sh):
        dmg = LASER_DPS * TICK
        for e in list(self.enemies):
            if e.y < sh.y and abs(e.x - sh.x) < ENEMY[e.kind][0] + LASER_HALF:
                self._hurt_enemy(e, dmg, p)
        bo = self.boss
        if bo is not None and not bo.entering:
            for k, part in enumerate(bo.parts):
                px, py = bo.part_pos(k)
                if part[2] > 0 and py < sh.y and abs(px - sh.x) < PART_R + LASER_HALF:
                    self._hurt_part(bo, k, dmg, p)
            if bo.y < sh.y and abs(bo.x - sh.x) < BOSS_CORE_R[bo.kind] + LASER_HALF:
                self._hurt_boss(bo, dmg, p)

    def _pulse(self, p):
        sh = self.ships[p]
        if not sh.alive or sh.pulses <= 0 or self.over:
            return
        sh.pulses -= 1
        sh.shield = max(sh.shield, 1.2)
        self.eshots.clear()
        self.events.append(["pulse", p, round(sh.x), round(sh.y)])
        for e in list(self.enemies):
            self._hurt_enemy(e, 8, p)
        if self.boss is not None and not self.boss.entering:
            self._hurt_boss(self.boss, 40, p)

    def _kill_ship(self, p, sh):
        if sh.shield > 0:
            return
        if sh.hits > 0:
            sh.hits = 0
            sh.shield = 1.0
            self.events.append(["absorb", p])
            return
        sh.alive = False
        sh.fire = sh.laser_on = False
        sh.respawn = RESPAWN_TIME
        sh.level = max(0, sh.level - 1)
        sh.special = ""
        self.events.append(["down", p, round(sh.x), round(sh.y)])

    # balas de los jugadores

    def _move_pshots(self):
        keep = []
        for b in self.pshots:
            b.age += TICK
            if b.kind == 1:                             # misil: busca al más cercano
                tgt = self._missile_target(b)
                if tgt is not None:
                    want = math.atan2(tgt[1] - b.y, tgt[0] - b.x)
                    cur = math.atan2(b.vy, b.vx)
                    turn = (want - cur + math.pi) % (2 * math.pi) - math.pi
                    cur += clamp(turn, -5 * TICK, 5 * TICK)
                    sp = min(MISSILE_SPEED, math.hypot(b.vx, b.vy) + 500 * TICK)
                    b.vx, b.vy = math.cos(cur) * sp, math.sin(cur) * sp
            b.x += b.vx * TICK
            b.y += b.vy * TICK
            if not (-20 < b.x < W + 20 and -20 < b.y < H + 20) or b.age > 3:
                continue
            if not self._pshot_hits(b):
                keep.append(b)
        self.pshots = keep

    def _missile_target(self, b):
        best = None
        for e in self.enemies:
            d = (e.x - b.x) ** 2 + (e.y - b.y) ** 2
            if best is None or d < best[0]:
                best = (d, (e.x, e.y))
        bo = self.boss
        if bo is not None and not bo.entering:
            d = (bo.x - b.x) ** 2 + (bo.y - b.y) ** 2
            if best is None or d < best[0]:
                best = (d, (bo.x, bo.y))
        return best[1] if best else None

    def _pshot_hits(self, b):
        for e in self.enemies:
            r = ENEMY[e.kind][0] + 3
            if abs(e.x - b.x) < r and abs(e.y - b.y) < r and \
                    (e.x - b.x) ** 2 + (e.y - b.y) ** 2 < r * r:
                self._hurt_enemy(e, b.dmg, b.owner)
                return True
        bo = self.boss
        if bo is None or bo.entering:
            return False
        for k, part in enumerate(bo.parts):
            if part[2] <= 0:
                continue
            px, py = bo.part_pos(k)
            if (px - b.x) ** 2 + (py - b.y) ** 2 < (PART_R + 3) ** 2:
                self._hurt_part(bo, k, b.dmg, b.owner)
                return True
        r = BOSS_CORE_R[bo.kind] + 3
        if (bo.x - b.x) ** 2 + (bo.y - b.y) ** 2 < r * r:
            self._hurt_boss(bo, b.dmg, b.owner)
            return True
        return False

    def _hurt_enemy(self, e, dmg, owner):
        if e not in self.enemies:
            return
        e.hp -= dmg
        if e.hp > 0:
            return
        self.enemies.remove(e)
        if owner in (0, 1):
            self.score[owner] += ENEMY[e.kind][2]
        self.events.append(["boom", round(e.x), round(e.y), e.kind])
        if e.form is not None and e.form in self.forms:
            f = self.forms[e.form]
            f[0] -= 1
            f[1] += 1 if owner in (0, 1) else 0
            f[2], f[3] = e.x, e.y
            self._form_done(e.form)
        elif self.rng.random() < ENEMY[e.kind][3]:
            self._drop(e.x, e.y)

    def _form_done(self, form):
        alive, killed, x, y = self.forms[form]
        if alive > 0:
            return
        size = killed
        del self.forms[form]
        if size >= 4:                       # formación derribada entera (o casi): premio
            self._drop(x, y, "arma" if self.rng.random() < 0.6 else None)

    def _drop(self, x, y, kind=None):
        if kind is None:
            kind = self.rng.choices(ITEMS, ITEM_WEIGHTS)[0]
        self.items.append([self._id(), kind, clamp(x, 14, W - 14), y])

    # enemigos

    def _enemy_tick(self, e):
        e.t += TICK
        k = e.kind
        if k == "zumbador":
            if e.pat == "seno":
                e.y += e.vy * TICK
                e.x = e.x0 + 60 * math.sin(e.t * 2.2)
            else:
                e.vy += 60 * TICK
                e.x += e.vx * TICK
                e.y += e.vy * TICK
            if self.sector >= 2 and self._ready_enemy(e, 3.2):
                self._aimed(e.x, e.y, 130)
        elif k == "kamikaze":
            if e.t < 0.7:
                e.y += e.vy * TICK
            else:
                if not e.locked or e.t < 1.2:
                    tgt = self._target(e.x, e.y)
                    if tgt is not None:
                        a = math.atan2(tgt.y - e.y, tgt.x - e.x)
                        sp = 260 * self.diff[1]
                        e.vx, e.vy = math.cos(a) * sp, math.sin(a) * sp
                    e.locked = True
                e.x += e.vx * TICK
                e.y += e.vy * TICK
        elif k == "fragata":
            if e.y < e.phase:
                e.y += e.vy * TICK
            elif e.t > 16:
                e.y += 60 * TICK                        # se va
            else:
                e.x += e.vx * TICK
                if e.x < 40 or e.x > W - 40:
                    e.vx = -e.vx
                    e.x = clamp(e.x, 40, W - 40)
            if e.burst > 0:
                e.cool -= TICK
                if e.cool <= 0:
                    e.burst -= 1
                    e.cool = 0.12
                    self._aimed(e.x, e.y + 10, 150)
            elif e.y > 0 and self._ready_enemy(e, 2.2):
                e.burst = 3
                e.cool = 0.0
        elif k == "minador":
            e.x += e.vx * TICK
            if 0 < e.x < W and self._ready_enemy(e, 1.3):
                self._eshot(e.x, e.y + 8, math.pi / 2, 60, kind=2)
        elif k == "torreta":
            e.y += e.vy * TICK
            if 20 < e.y < H - 140 and self._ready_enemy(e, 1.8):
                self._aimed(e.x, e.y, 140, n=3, spread=0.22)
        if e.y > H + 30 or e.y < -60 or e.x < -50 or e.x > W + 50:
            self.enemies.remove(e)
            if e.form is not None and e.form in self.forms:
                self.forms[e.form][0] -= 1
                self._form_done(e.form)

    def _ready_enemy(self, e, every):
        e.cool -= TICK
        if e.cool <= 0:
            e.cool = every / self.diff[2] * self.rng.uniform(0.85, 1.15)
            return True
        return False

    # jefe

    def _boss_tick(self, bo):
        bo.t += TICK
        if bo.entering:
            bo.y += 50 * TICK
            if bo.y >= BOSS_Y:
                bo.y = BOSS_Y
                bo.entering = False
            return
        if bo.kind == "nucleo":
            bo.x = W / 2 + 80 * math.sin(bo.t * 0.6)
            bo.y = BOSS_Y + 18 * math.sin(bo.t * 1.2)
        else:
            bo.x = W / 2 + (100 if bo.kind == "crucero" else 70) * math.sin(bo.t * 0.45)
        ph = bo.phase()
        cd = bo.cd
        if bo.kind == "crucero":
            for k, part in enumerate(bo.parts):
                if part[2] > 0 and self._ready(cd, f"t{k}", 1.6):
                    self._aimed(*bo.part_pos(k), 150, n=3, spread=0.2)
            if self._ready(cd, "fan", 2.0 if ph == 0 else 1.6):
                self._fan(bo.x, bo.y + 20, 7, math.radians(70), 130)
            if ph >= 1 and self._ready(cd, "spiral", 0.09):
                bo.spin += 0.35
                self._eshot(bo.x, bo.y, bo.spin, 115, kind=1)
            if ph == 2:
                self._beam(bo)
        elif bo.kind == "nucleo":
            if ph == 0 and self._ready(cd, "ring", 1.8):
                bo.spin += 0.2
                self._ring(bo.x, bo.y, 16, 110, bo.spin)
            if ph >= 1 and self._ready(cd, "spiral", 0.11 if ph == 1 else 0.09):
                bo.spin += 0.23 if ph == 1 else -0.27        # en la fase 3 gira al revés
                arms = 3
                for a in range(arms):
                    self._eshot(bo.x, bo.y, bo.spin + a * 2 * math.pi / arms, 120, kind=1)
            if ph == 2 and self._ready(cd, "aim", 1.5):
                self._aimed(bo.x, bo.y, 170, n=3, spread=0.15)
        else:
            hatches = [k for k, part in enumerate(bo.parts) if part[2] > 0]
            swarm = sum(1 for e in self.enemies if e.kind == "zumbador")
            for k in hatches:
                if self._ready(cd, f"h{k}", 3.5) and swarm < 8:
                    x, y = bo.part_pos(k)
                    e = Enemy(self._id(), "zumbador", x, y, self._hp_scale())
                    e.pat, e.vy, e.x0 = "seno", 100, x
                    e.cool = 2.0
                    self.enemies.append(e)
                    swarm += 1
            if self._ready(cd, "fan", 2.2):
                self._aimed(bo.x, bo.y + 16, 140, n=5, spread=0.16)
            if ph >= 1 and self._ready(cd, "rain", 0.25):
                self._eshot(bo.x + self.rng.uniform(-30, 30), bo.y + 20,
                            math.pi / 2 + self.rng.uniform(-0.6, 0.6), 125)
            if ph == 2 and self._ready(cd, "ring", 2.2):
                self._ring(bo.x, bo.y, 12, 105, self.rng.random())

    def _beam(self, bo):
        """Rayo del crucero: aviso de un segundo y después barre de un lado al otro."""
        bo.beam_t -= TICK
        if bo.beam == 0:
            if bo.beam_t <= 0:
                bo.beam, bo.beam_t, bo.beam_a = 1, 1.0, -40.0
                self.events.append(["beam"])
        elif bo.beam == 1:
            if bo.beam_t <= 0:
                bo.beam, bo.beam_t = 2, 2.4
        else:
            bo.beam_a = -40 + 80 * (1 - bo.beam_t / 2.4)
            a = math.radians(90 + bo.beam_a)
            ox, oy = bo.x, bo.y + 22
            dx, dy = math.cos(a), math.sin(a)
            for p, sh in enumerate(self.ships):
                if not sh.alive:
                    continue
                vx, vy = sh.x - ox, sh.y - oy
                along = vx * dx + vy * dy
                if along > 0 and abs(vx * dy - vy * dx) < 9:
                    self._kill_ship(p, sh)
            if bo.beam_t <= 0:
                bo.beam, bo.beam_t = 0, 4.0

    def _hurt_part(self, bo, k, dmg, owner):
        part = bo.parts[k]
        part[2] -= dmg
        if part[2] <= 0:
            part[2] = 0
            x, y = bo.part_pos(k)
            if owner in (0, 1):
                self.score[owner] += 500
            self.events.append(["part", round(x), round(y)])

    def _hurt_boss(self, bo, dmg, owner):
        if self.boss is not bo:
            return
        bo.hp -= dmg
        if bo.hp > 0:
            return
        self.boss = None
        for p in (0, 1):
            self.score[p] += 2000
        self.events.append(["bossdown", round(bo.x), round(bo.y), bo.kind])
        self.eshots.clear()
        self._drop(bo.x - 20, bo.y)
        self._drop(bo.x + 20, bo.y)
        if self.total and self.sector >= self.total:
            self.over, self.won = True, True
            return
        self.events.append(["clear", self.sector])
        self.sector += 1
        self.phase = "break"
        self.rest = BREAK_SECTOR

    # balas enemigas, choques y mejoras

    def _move_eshots(self):
        keep = []
        ships = [(p, sh) for p, sh in enumerate(self.ships) if sh.alive]
        for b in self.eshots:
            b.age += TICK
            b.x += b.vx * TICK
            b.y += b.vy * TICK
            if b.kind == 2 and b.age > 1.6:             # la mina explota en abanico
                self.events.append(["mine", round(b.x), round(b.y)])
                for k in range(6):
                    a = k * math.pi / 3 + 0.3
                    sp = 110 * self.diff[1]
                    keep.append(Shot(self._id(), b.x, b.y, math.cos(a) * sp, math.sin(a) * sp))
                continue
            if not (-10 < b.x < W + 10 and -10 < b.y < H + 10):
                continue
            r = SHIP_HIT + (4.5 if b.kind else 3)
            hit = False
            for p, sh in ships:
                if sh.alive and abs(sh.x - b.x) < r and abs(sh.y - b.y) < r and \
                        (sh.x - b.x) ** 2 + (sh.y - b.y) ** 2 < r * r:
                    self._kill_ship(p, sh)
                    hit = True
                    break
            if not hit:
                keep.append(b)
        self.eshots = keep[-MAX_ENEMY_BULLETS:]

    def _bodies(self):
        for p, sh in enumerate(self.ships):
            if not sh.alive:
                continue
            for e in list(self.enemies):
                r = ENEMY[e.kind][0] + SHIP_BODY
                if (e.x - sh.x) ** 2 + (e.y - sh.y) ** 2 < r * r:
                    self._kill_ship(p, sh)
                    self._hurt_enemy(e, 6, p)
                    if not sh.alive:
                        break
            bo = self.boss
            if sh.alive and bo is not None:
                r = BOSS_CORE_R[bo.kind] + SHIP_BODY
                if (bo.x - sh.x) ** 2 + (bo.y - sh.y) ** 2 < r * r:
                    self._kill_ship(p, sh)

    def _items(self):
        keep = []
        for it in self.items:
            it[3] += ITEM_SPEED * TICK
            if it[3] > H + 20:
                continue
            taker = None
            for p, sh in enumerate(self.ships):
                if sh.alive and (sh.x - it[2]) ** 2 + (sh.y - it[3]) ** 2 < 18 ** 2:
                    taker = p
                    break
            if taker is None:
                keep.append(it)
                continue
            sh, kind = self.ships[taker], it[1]
            if kind == "arma":
                if sh.level < 3:
                    sh.level += 1
                else:
                    self.score[taker] += 500
            elif kind in ("laser", "misiles"):
                sh.special, sh.special_t = kind, SPECIAL_TIME
            elif kind == "escudo":
                sh.hits = 1
            elif kind == "pulso":
                sh.pulses = min(PULSE_MAX, sh.pulses + 1)
            elif kind == "vida":
                self.lives += 1
            self.events.append(["pickup", taker, kind])
        self.items = keep

    # --- red

    def snapshot(self, events=()):
        bo = self.boss
        return {
            "k": self.tick, "sc": self.sector, "ph": self.phase, "lv": self.lives,
            "pt": list(self.score), "rs": round(self.rest, 2),
            "s": [[round(sh.x, 1), round(sh.y, 1), int(sh.alive), sh.gen,
                   int(sh.shield > 0) + 2 * int(sh.hits > 0), sh.level, sh.special,
                   sh.pulses, int(sh.laser_on)] for sh in self.ships],
            "e": [[e.id, ENEMY_TYPES.index(e.kind), round(e.x, 1), round(e.y, 1),
                   round(e.hp, 1), e.maxhp] for e in self.enemies],
            "b": [[b.id, round(b.x), round(b.y), b.kind, b.owner] for b in self.pshots],
            "x": [[b.id, round(b.x), round(b.y), b.kind] for b in self.eshots],
            "u": [[uid, ITEMS.index(kind), round(x), round(y)] for uid, kind, x, y in self.items],
            "B": None if bo is None else [
                BOSSES.index(bo.kind), round(bo.x, 1), round(bo.y, 1), round(bo.hp, 1),
                bo.maxhp, [round(pt[2], 1) for pt in bo.parts], bo.beam, round(bo.beam_a, 1),
                int(bo.entering), round(bo.t, 3)],
            "o": int(self.over), "won": int(self.won), "ev": list(events),
        }

    def load(self, s):
        try:
            ships = []
            for row in s["s"][:2]:
                x, y, alive, gen, flags, level, special, pulses, laser = row
                sh = Ship(float(x), float(y))
                sh.alive, sh.gen = bool(alive), int(gen)
                sh.shield = 1.0 if int(flags) & 1 else 0.0
                sh.hits = 1 if int(flags) & 2 else 0
                sh.level = clamp(int(level), 0, 3)
                sh.special = special if special in ("", "laser", "misiles") else ""
                sh.pulses, sh.laser_on = int(pulses), bool(laser)
                ships.append(sh)
            if len(ships) != 2:
                raise ValueError("naves")
            enemies = []
            for eid, kind, x, y, hp, maxhp in s["e"][:80]:
                e = Enemy(int(eid), ENEMY_TYPES[int(kind)], float(x), float(y))
                e.hp, e.maxhp = float(hp), int(maxhp)
                enemies.append(e)
            pshots = [Shot(int(i), float(x), float(y), 0, 0, int(k) % 2, int(o) % 2)
                      for i, x, y, k, o in s["b"][:300]]
            eshots = [Shot(int(i), float(x), float(y), 0, 0, int(k) % 3)
                      for i, x, y, k in s["x"][:MAX_ENEMY_BULLETS + 50]]
            items = [[int(i), ITEMS[int(k)], float(x), float(y)] for i, k, x, y in s["u"][:30]]
            boss = None
            if s.get("B") is not None:
                kind, x, y, hp, maxhp, parts, beam, beam_a, entering, t = s["B"]
                boss = Boss(BOSSES[int(kind)], 1.0)
                boss.x, boss.y, boss.hp, boss.maxhp = float(x), float(y), float(hp), int(maxhp)
                if len(parts) != len(boss.parts):
                    raise ValueError("partes del jefe")
                for pt, hp_part in zip(boss.parts, parts):
                    pt[2] = float(hp_part)
                boss.beam, boss.beam_a = int(beam), float(beam_a)
                boss.entering, boss.t = bool(entering), float(t)
            for v in [sh.x for sh in ships] + [sh.y for sh in ships] + \
                    [e.x for e in enemies] + [e.y for e in enemies]:
                if not math.isfinite(v):
                    raise ValueError("posición")
            if boss is not None and not (math.isfinite(boss.x) and math.isfinite(boss.y)):
                raise ValueError("posición del jefe")
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            raise ValueError(f"estado inválido: {exc}") from None
        self.ships, self.enemies, self.pshots, self.eshots = ships, enemies, pshots, eshots
        self.items, self.boss = items, boss
        self.tick = int(s.get("k", self.tick))
        self.sector = int(s.get("sc", self.sector))
        self.phase = s.get("ph") if s.get("ph") in ("break", "waves", "boss") else "waves"
        self.lives = int(s.get("lv", self.lives))
        self.score = [int(v) for v in s.get("pt", self.score)[:2]]
        self.rest = float(s.get("rs", 0))
        self.over, self.won = bool(s.get("o")), bool(s.get("won"))


# --- vista

ENEMY_COLOR = {"zumbador": "#c8ff6a", "kamikaze": "#ff5a5a", "minador": "#b48cff",
               "fragata": "#ffd84d", "torreta": "#ff9a5c"}
# Nada enemigo usa los colores de los jugadores (cian y rosa), para no confundir.
BOSS_COLOR = {"crucero": "#ff7a45", "nucleo": "#c792ff", "colmena": "#9dff6a"}
ESHOT_COLOR = ("#ffb36b", "#ffe45c", "#ff5a5a")
ITEM_GLYPH = {"arma": "A", "laser": "L", "misiles": "M", "escudo": "E", "pulso": "P", "vida": "+"}
ITEM_COLOR = {"arma": "#ffffff", "laser": "#ffe45c", "misiles": "#ff9a5c", "escudo": "#7fe8ff",
              "pulso": "#b48cff", "vida": "#ff5c9e"}
ROCK = "#6b7a8f"
SHAPES = {   # figuras de los enemigos, centradas en 0,0 (unidades de la cancha)
    "zumbador": [(-7, -5), (7, -5), (0, 8)],
    "kamikaze": [(0, 11), (-7, -8), (0, -3), (7, -8)],
    "minador": [(10 * math.cos(a), 10 * math.sin(a)) for a in
                [math.pi / 6 + k * math.pi / 3 for k in range(6)]],
    "fragata": [(-15, -6), (15, -6), (10, 8), (3, 8), (0, 12), (-3, 8), (-10, 8)],
    "torreta": [(-6, -6), (6, -6), (6, 6), (-6, 6)],
}


class View(GameView):
    ambient = 0
    hint = "flechas: mover · espacio: disparar · shift: pulso"

    def __init__(self, parent, logic, me, on_move, width, height):
        self.s = min(width / W, height / H)
        super().__init__(parent, logic, me, on_move, int(W * self.s) + 2, int(H * self.s) + 2)
        self.canvas.configure(cursor="")
        self.groups = {}        # clave -> [tag, última x, última y, datos]
        self.dots = {}          # balas: clave -> ítem
        self.hp_seen = {}
        self.boss_items = None
        self.started = time.monotonic()
        self._build()

    def t(self, x, y):
        return x * self.s + 1, y * self.s + 1

    # --- fijo

    def _build(self):
        c = self.canvas
        self.cw, self.ch = self.t(W, H)
        rng = random.Random(4)
        self.layers = []
        for speed, count, colors in ((14, 70, ("#3a4660", "#2c3548")),
                                     (38, 34, ("#8fa3c8", "#5d6d8c", "#c8d6f0"))):
            img = tk.PhotoImage(width=int(self.cw) + 1, height=int(self.ch) + 1)
            for _ in range(count):
                x, y = rng.randrange(1, int(self.cw)), rng.randrange(1, int(self.ch))
                size = 1 if speed < 20 or rng.random() < 0.7 else 2
                img.put(rng.choice(colors), to=(x, y, x + size, y + size))
            items = [c.create_image(0, 0, anchor="nw", image=img, tags="bg"),
                     c.create_image(0, -self.ch, anchor="nw", image=img, tags="bg")]
            self.layers.append((img, items, speed))
        c.create_rectangle(1, 1, self.cw, self.ch, outline=mix(BG, GRID, 0.5), tags="bg")
        self.beam_items = [c.create_line(0, 0, 0, 0, fill=col, width=w, state="hidden",
                                         capstyle="round")
                           for col, w in ((mix(BG, "#ff7a45", 0.25), 16 * self.s),
                                          (mix(BG, "#ff7a45", 0.7), 7 * self.s),
                                          ("#fff0e0", 2.5))]
        self.beam_warn = c.create_line(0, 0, 0, 0, fill="#ff7a45", width=1, dash=(4, 4),
                                       state="hidden")
        self.bar_bg = c.create_rectangle(0, 0, 0, 0, fill=mix(BG, GRID, 0.3), outline="",
                                         state="hidden", tags="hud")
        self.bar = c.create_rectangle(0, 0, 0, 0, fill="#ff7a45", outline="", state="hidden",
                                      tags="hud")
        self.bar_text = c.create_text(self.cw / 2, 9, text="", fill=TEXT, font=(UI, 9),
                                      state="hidden", tags="hud")
        self.hud = c.create_text(8, self.ch - 6, anchor="sw", fill=DIM, font=(UI, 10),
                                 tags="hud")
        self.banner = c.create_text(self.cw / 2, self.ch * 0.42, fill=TEXT,
                                    font=(UI, max(13, int(17 * self.s))), tags="hud")

    # --- grupos (naves, enemigos, mejoras): se crean una vez y se mueven con move()

    def _group(self, key, x, y, make):
        g = self.groups.get(key)
        cx, cy = self.t(x, y)
        if g is None:
            tag = "g" + key
            data = make(tag, cx, cy)
            g = self.groups[key] = [tag, cx, cy, data]
            return g
        dx, dy = cx - g[1], cy - g[2]
        if dx or dy:
            self.canvas.move(g[0], dx, dy)
            g[1], g[2] = cx, cy
        return g

    def _poly(self, tag, cx, cy, pts, color, fill_k=0.18, width=1.6, scale=1.0):
        flat = []
        for px, py in pts:
            flat += [cx + px * self.s * scale, cy + py * self.s * scale]
        return self.canvas.create_polygon(*flat, fill=mix(BG, color, fill_k), outline=color,
                                          width=width, tags=tag)

    def _halo(self, tag, cx, cy, r, color, k=0.1):
        r *= self.s
        return self.canvas.create_oval(cx - r, cy - r, cx + r, cy + r, fill=mix(BG, color, k),
                                       outline="", tags=tag)

    def _make_ship(self, p):
        color = P_COLOR[p]

        def make(tag, cx, cy):
            c, s = self.canvas, self.s
            d = {"laser": [c.create_line(cx, cy, cx, 0, fill=col, width=w, state="hidden",
                                         tags=tag, capstyle="round")
                           for col, w in ((mix(BG, color, 0.25), 13 * s),
                                          (mix(BG, color, 0.75), 5 * s),
                                          (mix(color, "#ffffff", 0.7), 2))]}
            d["halo"] = self._halo(tag, cx, cy, 15, color, 0.09)
            d["flame"] = c.create_line(cx, cy + 6 * s, cx, cy + 14 * s, fill="#ffb36b",
                                       width=3 * s, capstyle="round", tags=tag)
            d["body"] = self._poly(tag, cx, cy, [(0, -12), (9, 8), (0, 4), (-9, 8)], color,
                                   0.22, 1.8)
            d["core"] = c.create_oval(cx - 2.2, cy - 2.2, cx + 2.2, cy + 2.2, fill="#ffffff",
                                      outline="", tags=tag)
            r = 16 * s
            d["shield"] = c.create_oval(cx - r, cy - r, cx + r, cy + r, outline="#7fe8ff",
                                        width=1.5, dash=(3, 2), state="hidden", tags=tag)
            d["label"] = c.create_text(cx, cy - 22 * s, text="vos", fill=color, font=(UI, 9),
                                       state="hidden", tags=tag)
            d["state"] = "normal"
            return d
        return make

    def _make_enemy(self, kind):
        color = ENEMY_COLOR[kind]

        def make(tag, cx, cy):
            d = {}
            if kind == "torreta":
                rock = [(16 * math.cos(a) * (0.8 + 0.25 * math.sin(a * 3)),
                         16 * math.sin(a) * (0.8 + 0.25 * math.sin(a * 3)))
                        for a in [k * math.pi / 5 for k in range(10)]]
                self._poly(tag, cx, cy, rock, ROCK, 0.35, 1.2)
            d["body"] = self._poly(tag, cx, cy, SHAPES[kind], color)
            if kind in ("minador", "fragata", "torreta"):
                r = 2.6 * self.s
                self.canvas.create_oval(cx - r, cy - r, cx + r, cy + r, fill=color, outline="",
                                        tags=tag)
            d["color"] = color
            return d
        return make

    def _make_item(self, kind):
        color = ITEM_COLOR[kind]

        def make(tag, cx, cy):
            r = 9 * self.s
            self.canvas.create_polygon(cx, cy - r, cx + r, cy, cx, cy + r, cx - r, cy,
                                       fill=mix(BG, color, 0.15), outline=color, width=1.5,
                                       tags=tag)
            self.canvas.create_text(cx, cy, text=ITEM_GLYPH[kind], fill=color,
                                    font=(UI, max(8, int(10 * self.s)), "bold"), tags=tag)
            return {}
        return make

    def _drop_group(self, key):
        g = self.groups.pop(key)
        self.canvas.delete(g[0])
        self.hp_seen.pop(key, None)

    # --- jefe

    def _make_boss(self, kind, cx, cy):
        c, s = self.canvas, self.s
        color = BOSS_COLOR[kind]
        tag = "boss"
        d = {"kind": kind, "x": cx, "y": cy, "parts": [], "color": color}
        self._halo(tag, cx, cy, 60 if kind != "nucleo" else 40, color, 0.06)
        if kind == "crucero":
            self._poly(tag, cx, cy, [(-84, -12), (84, -12), (62, 14), (26, 28), (-26, 28),
                                     (-62, 14)], color, 0.14, 2)
            c.create_line(cx - 70 * s, cy, cx + 70 * s, cy, fill=mix(BG, color, 0.4), tags=tag)
            offsets = [(-62, 8), (62, 8)]
        elif kind == "colmena":
            self._poly(tag, cx, cy, [(-100, -10), (-88, -18), (88, -18), (100, -10), (100, 8),
                                     (88, 16), (-88, 16), (-100, 8)], color, 0.12, 2)
            for k in range(-3, 4):
                x = cx + k * 26 * s
                c.create_line(x, cy - 16 * s, x, cy + 14 * s, fill=mix(BG, color, 0.35),
                              tags=tag)
            offsets = [(-72, -2), (0, 26), (72, -2)]
        else:
            offsets = []
        for ox, oy in offsets:
            px, py = cx + ox * s, cy + oy * s
            r = PART_R * s
            ring = c.create_oval(px - r, py - r, px + r, py + r, fill=mix(BG, color, 0.2),
                                 outline=color, width=1.8, tags=tag)
            dot = c.create_oval(px - 4 * s, py - 4 * s, px + 4 * s, py + 4 * s, fill=color,
                                outline="", tags=tag)
            d["parts"].append((ring, dot))
        core_r = BOSS_CORE_R[kind] * s
        d["core"] = [c.create_oval(cx - core_r * k, cy - core_r * k, cx + core_r * k,
                                   cy + core_r * k, fill=mix(BG, color, f), outline=o,
                                   width=1.8, tags=tag)
                     for k, f, o in ((1.0, 0.2, color), (0.6, 0.45, color), (0.28, 1.0, ""))]
        if kind == "nucleo":                            # escudos que giran
            d["shields"] = [c.create_oval(0, 0, 0, 0, fill=mix(BG, color, 0.25), outline=color,
                                          width=1.8) for _ in range(4)]
        return d

    def _draw_boss(self, b):
        x, y, kind, hp, maxhp, parts, beam, beam_a, entering, bt = b
        c, s = self.canvas, self.s
        cx, cy = self.t(x, y)
        d = self.boss_items
        if d is None or d["kind"] != kind:
            self._drop_boss()
            d = self.boss_items = self._make_boss(kind, cx, cy)
        else:
            c.move("boss", cx - d["x"], cy - d["y"])
            d["x"], d["y"] = cx, cy
        for k, hp_part in enumerate(parts):
            if k < len(d["parts"]):
                ring, dot = d["parts"][k]
                broken = hp_part <= 0
                c.itemconfigure(ring, outline=mix(BG, "#8a8a8a", 0.5) if broken else d["color"],
                                fill=mix(BG, "#8a8a8a", 0.12) if broken else
                                mix(BG, d["color"], 0.2))
                c.itemconfigure(dot, state="hidden" if broken else "normal")
            elif "shields" in d:
                item = d["shields"][k]
                if hp_part <= 0:
                    c.itemconfigure(item, state="hidden")
                    continue
                a = bt * 1.4 + k * math.pi / 2
                px, py = self.t(x + 46 * math.cos(a), y + 46 * math.sin(a))
                r = PART_R * s * 0.8
                c.coords(item, px - r, py - r, px + r, py + r)
                c.itemconfigure(item, state="normal")
        key = "B"
        flash = self.hp_seen.get(key, hp) > hp
        self.hp_seen[key] = hp
        c.itemconfigure(d["core"][0], outline="#ffffff" if flash else d["color"])
        # barra de vida
        frac = max(0.0, hp / maxhp) if maxhp else 0
        x0, x1 = self.cw * 0.15, self.cw * 0.85
        c.coords(self.bar_bg, x0, 16, x1, 20)
        c.coords(self.bar, x0, 16, x0 + (x1 - x0) * frac, 20)
        c.itemconfigure(self.bar, fill=d["color"])
        c.itemconfigure(self.bar_text, text=BOSS_NAME[kind])
        for item in (self.bar_bg, self.bar, self.bar_text):
            c.itemconfigure(item, state="normal")
        # rayo del crucero
        if beam:
            a = math.radians(90 + beam_a)
            ox, oy = self.t(x, y + 22)
            far = 1.6 * H * s
            ex, ey = ox + math.cos(a) * far, oy + math.sin(a) * far
            if beam == 1:
                c.coords(self.beam_warn, ox, oy, ex, ey)
                c.itemconfigure(self.beam_warn, state="normal")
                for item in self.beam_items:
                    c.itemconfigure(item, state="hidden")
            else:
                c.itemconfigure(self.beam_warn, state="hidden")
                for item in self.beam_items:
                    c.coords(item, ox, oy, ex, ey)
                    c.itemconfigure(item, state="normal")
        else:
            self._hide_beam()

    def _hide_beam(self):
        for item in self.beam_items + [self.beam_warn]:
            self.canvas.itemconfigure(item, state="hidden")

    def _drop_boss(self):
        if self.boss_items is not None:
            self.canvas.delete("boss")
            for item in self.boss_items.get("shields", []):
                self.canvas.delete(item)
            self.boss_items = None
            self.hp_seen.pop("B", None)
        for item in (self.bar_bg, self.bar, self.bar_text):
            self.canvas.itemconfigure(item, state="hidden")
        self._hide_beam()

    # --- cuadro

    def _loop_sounds(self, pos):
        """Disparos, láser y rayo del jefe: se deducen del estado, no son eventos."""
        keys = {k for k in pos if k[0] in "bx"}
        new = keys - getattr(self, "_snd_bullets", keys)
        self._snd_bullets = keys
        kinds = {(k[0], pos[k][2]) for k in new}
        if ("b", 0) in kinds:
            sound.play("shot_soft")
        if ("b", 1) in kinds:
            sound.play("missile")
        if any(k[0] == "x" for k in kinds):
            sound.play("enemy_shot", 0.7)
        if any(pos[k][6] for k in pos if k[0] == "s" and pos[k][2]):
            sound.play("laser")
        beam = pos["B"][6] if "B" in pos else 0
        prev = getattr(self, "_snd_beam", 0)
        if beam != prev:
            if beam == 1:
                sound.play("beam_warn")
            elif beam == 2:
                sound.play("beam")
        self._snd_beam = beam

    def draw(self, pos, local):
        c, s, lg = self.canvas, self.s, self.logic
        now = time.monotonic()
        self._loop_sounds(pos)
        el = now - self.started
        for img, items, speed in self.layers:              # estrellas
            off = (el * speed * s) % self.ch
            c.coords(items[0], 0, off)
            c.coords(items[1], 0, off - self.ch)
        seen = set()
        for key, v in pos.items():
            kind = key[0]
            try:
                if kind == "s":
                    p = int(key[1:])
                    x, y, alive, flags, level, special, laser = v
                    if p == self.me and local is not None and alive:
                        x, y = local[0], local[1]
                    seen.add(key)
                    g = self._group(key, x, y, self._make_ship(p))
                    d = g[3]
                    state = "normal" if alive else "hidden"
                    if d["state"] != state:
                        c.itemconfigure(g[0], state=state)
                        d["state"] = state
                    if not alive:
                        continue
                    cx, cy = g[1], g[2]
                    for item in d["laser"]:
                        if laser:
                            c.coords(item, cx, cy - 12 * s, cx, 1)
                        c.itemconfigure(item, state="normal" if laser else "hidden")
                    flick = 8 + 5 * math.sin(now * 40 + p)
                    c.coords(d["flame"], cx, cy + 6 * s, cx, cy + (6 + flick) * s)
                    c.itemconfigure(d["shield"], state="normal" if flags else "hidden",
                                    dash=(3, 2) if flags & 1 else ())
                    c.itemconfigure(d["label"], state="normal" if p == self.me and
                                    (el < 4 or flags & 1) else "hidden")
                elif kind == "e":
                    x, y, ek, hp, maxhp = v
                    seen.add(key)
                    g = self._group(key, x, y, self._make_enemy(ek))
                    if self.hp_seen.get(key, hp) > hp:
                        c.itemconfigure(g[3]["body"], outline="#ffffff")
                        g[3]["flash"] = True
                    elif g[3].get("flash"):
                        c.itemconfigure(g[3]["body"], outline=g[3]["color"])
                        g[3]["flash"] = False
                    self.hp_seen[key] = hp
                elif kind == "u":
                    x, y, ik = v
                    seen.add(key)
                    self._group(key, x, y, self._make_item(ik))
                elif kind == "x":
                    x, y, bk = v
                    seen.add(key)
                    bx, by = self.t(x, y)
                    r = (2.8, 4.2, 4.6)[bk] * s
                    item = self.dots.get(key)
                    if item is None:
                        # Un solo ítem relleno y sin borde por bala: tkinter redibuja todo en
                        # cada cuadro y el borde casi duplica el costo de cada óvalo.
                        col = ESHOT_COLOR[bk]
                        if bk == 2:
                            item = c.create_oval(0, 0, 0, 0, fill=mix(BG, col, 0.3),
                                                 outline=col, width=1.5)
                        else:
                            item = c.create_oval(0, 0, 0, 0, fill=mix(col, "#ffffff", 0.35),
                                                 outline="")
                        self.dots[key] = item
                    c.coords(item, bx - r, by - r, bx + r, by + r)
                elif kind == "b":
                    x, y, bk, owner = v
                    seen.add(key)
                    bx, by = self.t(x, y)
                    item = self.dots.get(key)
                    if item is None:
                        col = mix(P_COLOR[owner % 2], "#ffffff", 0.5 if bk == 0 else 0.15)
                        item = self.dots[key] = c.create_rectangle(0, 0, 0, 0, fill=col,
                                                                   outline="")
                    half = (1.2 if bk == 0 else 2.0) * s
                    c.coords(item, bx - half, by, bx + half, by + (9 if bk == 0 else 6) * s)
            except (TypeError, ValueError, KeyError, IndexError):
                continue
        for key in [k for k in self.groups if k not in seen]:
            self._drop_group(key)
        for key in [k for k in self.dots if k not in seen]:
            c.delete(self.dots.pop(key))
        if "B" in pos:
            try:
                self._draw_boss(pos["B"])
            except (TypeError, ValueError, KeyError, IndexError):
                pass
        elif self.boss_items is not None or self.canvas.itemcget(self.bar, "state") != "hidden":
            self._drop_boss()
        c.tag_raise("hud")
        self._hud(el)

    def _hud(self, el):
        lg, c = self.logic, self.canvas
        me = lg.ships[self.me] if self.me in (0, 1) else lg.ships[0]
        hearts = "♥" * min(lg.lives, 10) + (f" +{lg.lives - 10}" if lg.lives > 10 else "")
        weapon = ("simple", "doble", "triple", "abanico")[clamp(me.level, 0, 3)]
        extra = f" · {ITEM_NAME[me.special]}" if me.special else ""
        c.itemconfigure(self.hud, text=f"vidas {hearts or '—'}   pulsos {'◆' * me.pulses or '—'}"
                                       f"   arma {weapon}{extra}")
        if lg.over:
            text = ""
        elif lg.phase == "break":
            text = f"sector {lg.sector}  ·  {max(0, math.ceil(lg.rest))}"
        elif not me.alive and lg.lives > 0:
            text = "reapareciendo…"
        elif not me.alive:
            text = "sin vidas: tu compañero sigue solo"
        else:
            text = ""
        c.itemconfigure(self.banner, text=text)

    # --- efectos

    def effects(self, events):
        s = self.s
        for ev in events:
            try:
                kind = ev[0]
                if kind == "boom":
                    x, y = self.t(ev[1], ev[2])
                    color = ENEMY_COLOR.get(ev[3], "#ffffff")
                    big = ev[3] in ("fragata", "torreta", "minador")
                    sound.play("boom_big" if big else "boom_small")
                    self.fx.ripple(x, y, color, 3, (34 if big else 20) * s, dur=0.4)
                    self.fx.burst([(x, y)], color, count=26 if big else 12, speed=(30, 130),
                                  life=(0.2, 0.55))
                elif kind == "down" and ev[1] in (0, 1):
                    sound.play("player_down")
                    x, y = self.t(ev[2], ev[3])
                    self.fx.ripple(x, y, P_COLOR[ev[1]], 4, 50 * s, dur=0.6)
                    self.fx.burst([(x, y)], P_COLOR[ev[1]], count=40, speed=(30, 170))
                elif kind == "pulse" and ev[1] in (0, 1):
                    sound.play("pulse")
                    x, y = self.t(ev[2], ev[3])
                    self.fx.ripple(x, y, P_COLOR[ev[1]], 10, H * s, dur=0.7)
                    self.fx.ripple(x, y, "#ffffff", 4, H * s * 0.6, dur=0.5)
                elif kind == "mine":
                    sound.play("boom_small", 0.6)
                    x, y = self.t(ev[1], ev[2])
                    self.fx.ripple(x, y, ESHOT_COLOR[2], 3, 16 * s, dur=0.3)
                elif kind == "part":
                    sound.play("part_break")
                    x, y = self.t(ev[1], ev[2])
                    self.fx.ripple(x, y, "#ffffff", 4, 36 * s, dur=0.45)
                    self.fx.burst([(x, y)], "#ffd27a", count=30, speed=(30, 150))
                elif kind == "bossdown":
                    sound.play("boom_huge")
                    x, y = self.t(ev[1], ev[2])
                    color = BOSS_COLOR.get(ev[3], "#ffffff")
                    for k in range(3):
                        self.fx.ripple(x, y, color if k != 1 else "#ffffff", 6,
                                       (90 + 50 * k) * s, dur=0.7 + 0.3 * k)
                    pts = [(x + dx * s, y + dy * s) for dx, dy in
                           ((0, 0), (-50, 8), (50, 8), (-25, 20), (25, 20))]
                    self.fx.burst(pts, color, count=90, speed=(40, 220), life=(0.4, 1.1))
                    self._float_text(f"{BOSS_NAME[ev[3]]} destruido", color)
                elif kind == "pickup" and ev[1] in (0, 1):
                    sound.play("pickup")
                    sh = self.logic.ships[ev[1]]
                    x, y = self.t(sh.x, sh.y)
                    self.fx.ripple(x, y, ITEM_COLOR.get(ev[2], TEXT), 4, 28 * s, dur=0.4)
                elif kind == "absorb" and ev[1] in (0, 1):
                    sound.play("absorb")
                    sh = self.logic.ships[ev[1]]
                    x, y = self.t(sh.x, sh.y)
                    self.fx.ripple(x, y, "#7fe8ff", 14 * s, 32 * s, dur=0.35)
                elif kind == "sector":
                    sound.play("wave")
                    self._float_text(f"sector {ev[1]}", TEXT)
                elif kind == "boss" and ev[1] in BOSS_NAME:
                    sound.play("alarm")
                    self._float_text(f"¡se acerca el {BOSS_NAME[ev[1]]}!",
                                     BOSS_COLOR[ev[1]])
                elif kind == "clear":
                    sound.play("box")
                    self._float_text("¡sector superado!", "#c8ff6a")
            except (TypeError, ValueError, IndexError, KeyError):
                continue

    def _float_text(self, text, color):
        born = time.monotonic()
        x, y = self.cw / 2, self.ch * 0.34
        font = (UI, max(13, int(17 * self.s)), "bold")

        def anim(c, now):
            t = (now - born) / 1.8
            if t >= 1:
                return False
            c.create_text(x, y - 16 * t, text=text, fill=mix(color, BG, t * t), font=font,
                          tags="fx")
            return True

        self.fx.animate(anim)


SPEC = GameSpec(
    id="nebulosa",
    name="nebulosa",
    blurb="cooperativo en tiempo real: naves contra oleadas y jefes, con scroll vertical",
    logic=Logic,
    view=View,
    realtime=True,
    coop=True,
    options=[
        Option("sectors", "sectores", [("3", 3), ("5", 5), ("sin fin", 0)]),
        Option("difficulty", "dificultad", [("fácil", "fácil"), ("normal", "normal"),
                                            ("difícil", "difícil")], default=1),
        Option("lives", "vidas del equipo", [("3", 3), ("5", 5), ("8", 8)], default=1),
    ],
)
