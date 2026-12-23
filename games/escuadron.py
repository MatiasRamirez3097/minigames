"""Escuadrón: tanques cooperativos contra oleadas de enemigos, en tiempo real.

Los dos jugadores arrancan juntos abajo, en un laberinto generado al azar.
Los enemigos entran por portales arriba, en oleadas cada vez más grandes;
buscan al jugador más cercano, rompen los ladrillos que les cortan el paso y
disparan cuando te tienen en línea. El equipo comparte una reserva de vidas.
Las balas de los jugadores atraviesan al compañero (no hay fuego amigo).

Red: el anfitrión simula todo, incluida la inteligencia de los enemigos. El
invitado manda hacia dónde se mueve y cuándo dispara. Los ladrillos viajan
completos en cada foto, como mapa de bits.
"""

import math
import random
from collections import deque

from games.base import GameLogic, GameSpec, Option

TILE, SUBC = 16, 8                  # casillero y pedazo de ladrillo
COLS, ROWS = 30, 22
W, H = COLS * TILE, ROWS * TILE     # 480 × 352
SC, SR = W // SUBC, H // SUBC       # 60 × 44 pedazos
HALF = 7                            # medio lado de un tanque (14 px: pasa por un casillero)
BULLET_HALF = 3                     # medio ancho de una bala (le pega a medio ladrillo)
BREACH_GIVE_UP = 4.0                # un enemigo que no logra romper el paso, busca otro
TICK = 1 / 60
DX, DY = (0, 1, 0, -1), (-1, 0, 1, 0)        # 0 arriba, 1 derecha, 2 abajo, 3 izquierda
DIR_OF = {"Up": 0, "Right": 1, "Down": 2, "Left": 3}
SPAWNS = ((11, ROWS - 2), (18, ROWS - 2))     # casilleros de inicio de cada jugador
PORTALS = ((2, 1), (15, 1), (27, 1))
PLAYER_SPEED, FAST_SPEED = 56.0, 80.0
BULLET_SPEED = 210.0
PLAYER_COOLDOWN = 0.22
RESPAWN_TIME, SPAWN_SHIELD = 2.0, 3.0
BREAK_FIRST, BREAK_WAVE = 2.5, 4.0
MATERIALIZE = 0.9
SPAWN_EVERY = 1.6
POWER_LIFE = 14.0
POWER_TIME = {"escudo": 20.0, "doble": 20.0, "velocidad": 20.0, "perforante": 15.0}
POWERS = ("escudo", "doble", "velocidad", "perforante", "vida")
POWER_NAME = {"escudo": "escudo", "doble": "doble disparo", "velocidad": "velocidad",
              "perforante": "perforante", "vida": "vida extra"}
# tipo: (velocidad, vida, recarga en s, velocidad de bala, probabilidad de soltar mejora)
ENEMY = {
    "explorador": (62.0, 1, 1.6, 200.0, 0.12),
    "blindado": (34.0, 3, 1.5, 190.0, 0.35),
    "tirador": (42.0, 1, 0.8, 260.0, 0.15),
    "jefe": (30.0, 10, 0.55, 230.0, 1.0),
}
RANGE = {"explorador": 8, "blindado": 8, "tirador": 16, "jefe": 12}   # alcance en casilleros
ENEMY_TYPES = tuple(ENEMY)
DIFFICULTY = {  # (cantidad, velocidad, recarga, azar al elegir camino, alcance)
    "fácil": (0.7, 0.85, 1.6, 0.25, 0.75),
    "normal": (1.0, 1.0, 1.0, 0.15, 1.0),
    "difícil": (1.25, 1.12, 0.75, 0.08, 1.25),
}


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def tile_center(c, r):
    return c * TILE + TILE / 2, r * TILE + TILE / 2


def bits_to_hex(bits):
    s = "".join("1" if b else "0" for b in bits)
    return format(int(s, 2), "x").zfill((len(s) + 3) // 4) if s else ""


def hex_to_bits(h, n):
    value = int(h, 16) if h else 0
    if value >> n:
        raise ValueError("mapa de bits demasiado largo")
    s = format(value, "b").zfill(n)
    return [ch == "1" for ch in s]


class Tank:
    __slots__ = ("x", "y", "d", "alive", "kind", "hp", "id", "cool", "spawn", "tx", "ty",
                 "wait", "breach", "shield", "respawn", "powers", "intent", "hits")

    def __init__(self, x, y, d, kind="jugador", id=0):
        self.x, self.y, self.d = x, y, d
        self.kind, self.id = kind, id
        self.alive = True
        self.hp = ENEMY[kind][1] if kind in ENEMY else 1
        self.cool = 0.0
        self.spawn = 0.0            # enemigo materializándose
        self.tx, self.ty = x, y     # enemigo: centro del casillero al que va
        self.wait = 0.0
        self.breach = False
        self.shield = 0.0           # jugador: invulnerable (al reaparecer)
        self.respawn = 0.0
        self.powers = {}            # mejora -> segundos restantes
        self.intent = ""
        self.hits = 0               # jugador: impactos que aguanta el escudo


class Bullet:
    __slots__ = ("id", "x", "y", "d", "side", "speed", "pierce", "owner")

    def __init__(self, id, x, y, d, side, speed, pierce=0, owner=-1):
        self.id, self.x, self.y, self.d = id, x, y, d
        self.side = side            # "p" jugadores, "e" enemigos
        self.speed, self.pierce, self.owner = speed, pierce, owner


class Logic(GameLogic):
    flip_p1 = False                 # cooperativo: los dos ven la cancha igual
    interpolate = True

    def __init__(self, options, seed, starter):
        super().__init__(options, seed, starter)
        self.total_waves = options["waves"]         # 0: sin fin
        self.diff = DIFFICULTY[options["difficulty"]]
        self.maze = bool(options["maze"])
        self.rng = random.Random(seed)
        self.tick = 0
        self.next_id = 1
        self.won = False
        self.lives = options["lives"]
        self.kills = [0, 0]
        self.events = []
        self._build_map(random.Random(seed ^ 0xA5A5))
        self.players = []
        for p in (0, 1):
            x, y = tile_center(*SPAWNS[p])
            t = Tank(x, y, 0)
            t.shield = SPAWN_SHIELD
            self.players.append(t)
        self.enemies = []
        self.bullets = []
        self.powerups = []          # [id, tipo, x, y, segundos restantes]
        self.wave = 0
        self.phase = "break"
        self.rest = BREAK_FIRST
        self.queue = []             # enemigos por aparecer en la oleada
        self.spawn_timer = 0.0
        self.portal_turn = 0
        self.dist = None
        self._update_dist()

    # --- mapa

    def _build_map(self, rng):
        grid = [[0] * COLS for _ in range(ROWS)]
        reserved = set()
        for c, r in SPAWNS:
            for dc in range(-2, 3):
                for dr in range(-3, 2):
                    reserved.add((c + dc, r + dr))
        for c, r in PORTALS:
            for dc in range(-2, 3):
                for dr in range(-1, 3):
                    reserved.add((c + dc, r + dr))
        segments = 30 if self.maze else 18
        half = COLS // 2
        for _ in range(segments):
            horizontal = rng.random() < 0.5
            length = rng.randint(2, 5)
            c0, r0 = rng.randrange(0, half), rng.randrange(1, ROWS - 1)
            kind = 2 if rng.random() < 0.14 else 1
            for k in range(length):
                c = c0 + (k if horizontal else 0)
                r = r0 + (0 if horizontal else k)
                if not (0 <= c < half and 0 <= r < ROWS) or (c, r) in reserved:
                    continue
                grid[r][c] = kind
        for r in range(ROWS):                       # simetría izquierda-derecha
            for c in range(half):
                grid[r][COLS - 1 - c] = grid[r][c]
        if not self._connected(grid):
            for r in range(ROWS):                   # el acero cortaba el paso: pasa a ladrillo
                for c in range(COLS):
                    if grid[r][c] == 2:
                        grid[r][c] = 1
        self.steel = [[grid[r][c] == 2 for c in range(COLS)] for r in range(ROWS)]
        self.bricks = [[grid[j // 2][i // 2] == 1 for i in range(SC)] for j in range(SR)]

    @staticmethod
    def _connected(grid):
        start = SPAWNS[0]
        seen = {start}
        todo = deque([start])
        while todo:
            c, r = todo.popleft()
            for d in range(4):
                n = (c + DX[d], r + DY[d])
                if 0 <= n[0] < COLS and 0 <= n[1] < ROWS and n not in seen \
                        and grid[n[1]][n[0]] != 2:
                    seen.add(n)
                    todo.append(n)
        return all(s in seen for s in SPAWNS) and all(p in seen for p in PORTALS)

    # --- consultas de colisión

    def solid_at(self, x0, y0, x1, y1):
        """¿El rectángulo toca pared o borde?"""
        if x0 < 0 or y0 < 0 or x1 > W or y1 > H:
            return True
        for j in range(int(y0 // SUBC), int((y1 - 0.001) // SUBC) + 1):
            row = self.bricks[j]
            for i in range(int(x0 // SUBC), int((x1 - 0.001) // SUBC) + 1):
                if row[i]:
                    return True
        for r in range(int(y0 // TILE), int((y1 - 0.001) // TILE) + 1):
            for c in range(int(x0 // TILE), int((x1 - 0.001) // TILE) + 1):
                if self.steel[r][c]:
                    return True
        return False

    def _tanks(self):
        for t in self.players:
            if t.alive:
                yield t
        yield from self.enemies

    def free_at(self, me, x, y):
        if self.solid_at(x - HALF, y - HALF, x + HALF, y + HALF):
            return False
        for t in self._tanks():
            if t is not me and abs(t.x - x) < 2 * HALF and abs(t.y - y) < 2 * HALF:
                return False
        return True

    def tile_clear(self, c, r):
        if not (0 <= c < COLS and 0 <= r < ROWS) or self.steel[r][c]:
            return False
        return not any(self.bricks[2 * r + j][2 * c + i] for j in (0, 1) for i in (0, 1))

    # --- interfaz del motor de tiempo real

    def local_state(self, p):
        return self.players[p].intent

    def local_move(self, p, s, keys):
        for k in ("Up", "Down", "Left", "Right"):
            if k in keys:
                return k
        return ""

    def apply_local(self, p, s):
        if s in ("", "Up", "Down", "Left", "Right"):
            self.players[p].intent = s

    def press(self, p, key):
        if key == "space":
            self._player_fire(p)

    def positions(self):
        pos = {}
        for p, t in enumerate(self.players):
            pos[f"p{p}"] = (t.x, t.y, t.d, t.alive, t.shield > 0 or t.hits > 0)
        for e in self.enemies:
            pos[f"e{e.id}"] = (e.x, e.y, e.kind, e.d, e.hp, e.spawn > 0)
        for b in self.bullets:
            pos[f"b{b.id}"] = (b.x, b.y, b.side, b.d)
        return pos

    def event_log(self, ev):
        kind = ev[0]
        if kind == "wave" and len(ev) == 2:
            return None, f"oleada {ev[1]}", None
        if kind == "down" and len(ev) == 2 and ev[1] in (0, 1):
            return ev[1], "te derribaron", "derribaron a {}"
        if kind == "pickup" and len(ev) == 3 and ev[1] in (0, 1) and ev[2] in POWER_NAME:
            name = POWER_NAME[ev[2]]
            return ev[1], f"agarraste {name}", "{} agarró " + name
        return None

    def points(self):
        return self.kills

    def info(self):
        return f"vidas {self.lives}"

    def header_text(self):
        if self.total_waves:
            return f"oleada {max(1, self.wave)} de {self.total_waves}"
        return f"oleada {max(1, self.wave)}"

    def result_text(self):
        if self.won:
            return f"¡sobrevivieron las {self.total_waves} oleadas!"
        return f"cayeron en la oleada {max(1, self.wave)}"

    def progress(self):
        return self.wave if not self.won else self.total_waves

    @staticmethod
    def progress_label(n):
        return f"oleada {n}"

    # --- simulación (solo en el anfitrión)

    def step(self):
        if self.over:
            return
        self.tick += 1
        if self.tick % 15 == 0:
            self._update_dist()
        self._waves()
        for p, t in enumerate(self.players):
            self._player_tick(p, t)
        for e in list(self.enemies):
            self._enemy_tick(e)
        self._bullets()
        self._powerups()
        self._check_end()

    # oleadas

    def _waves(self):
        if self.phase == "break":
            self.rest -= TICK
            if self.rest <= 0:
                self.wave += 1
                self.phase = "fight"
                self.queue = self._wave_list(self.wave)
                self.spawn_timer = 0.0
                self.events.append(["wave", self.wave])
            return
        self.spawn_timer -= TICK
        cap = min(7, 3 + self.wave // 2)
        if self.queue and self.spawn_timer <= 0 and len(self.enemies) < cap:
            for k in range(len(PORTALS)):
                c, r = PORTALS[(self.portal_turn + k) % len(PORTALS)]
                x, y = tile_center(c, r)
                if self.free_at(None, x, y):
                    self.portal_turn = (self.portal_turn + k + 1) % len(PORTALS)
                    kind = self.queue.pop(0)
                    e = Tank(x, y, 2, kind, self._id())
                    e.spawn = MATERIALIZE
                    self.enemies.append(e)
                    self.events.append(["portal", round(x), round(y)])
                    self.spawn_timer = SPAWN_EVERY
                    break
        if not self.queue and not self.enemies:
            self.events.append(["clear", self.wave])
            if self.total_waves and self.wave >= self.total_waves:
                self.over, self.won = True, True
                return
            self.phase = "break"
            self.rest = BREAK_WAVE

    def _wave_list(self, n):
        count = max(2, round((3 + 2 * n) * self.diff[0]))
        weights = [("explorador", 5), ("blindado", 0 if n < 2 else 2 + n // 3),
                   ("tirador", 0 if n < 3 else 2 + n // 4)]
        kinds = [k for k, w in weights if w]
        ws = [w for k, w in weights if w]
        out = [self.rng.choices(kinds, ws)[0] for _ in range(count)]
        if n % 5 == 0:
            out.append("jefe")
        return out

    def _id(self):
        self.next_id += 1
        return self.next_id

    # jugadores

    def _player_tick(self, p, t):
        if not t.alive:
            if self.lives > 0 or t.respawn > 0:
                t.respawn -= TICK
                if t.respawn <= 0 and self.lives > 0:
                    x, y = tile_center(*SPAWNS[p])
                    if self.free_at(t, x, y):
                        self.lives -= 1
                        t.x, t.y, t.d = x, y, 0
                        t.alive = True
                        t.shield = SPAWN_SHIELD
                        t.powers.clear()
                        t.hits = 0
                        self.events.append(["respawn", p])
            return
        t.cool -= TICK
        t.shield = max(0.0, t.shield - TICK)
        for k in list(t.powers):
            t.powers[k] -= TICK
            if t.powers[k] <= 0:
                del t.powers[k]
                if k == "escudo":
                    t.hits = 0
        d = DIR_OF.get(t.intent)
        if d is None:
            return
        if d % 2 != t.d % 2:                    # giro de 90°: alinear a medio casillero
            if d % 2 == 0:
                nx = round(t.x / SUBC) * SUBC
                if self.free_at(t, nx, t.y):
                    t.x = nx
            else:
                ny = round(t.y / SUBC) * SUBC
                if self.free_at(t, t.x, ny):
                    t.y = ny
        t.d = d
        speed = FAST_SPEED if "velocidad" in t.powers else PLAYER_SPEED
        self._slide(t, speed * TICK)

    def _slide(self, t, dist):
        """Avanza hasta `dist` en su dirección; si choca, se acerca lo que pueda."""
        while dist > 0:
            step = min(1.0, dist)
            nx, ny = t.x + DX[t.d] * step, t.y + DY[t.d] * step
            if not self.free_at(t, nx, ny):
                return False
            t.x, t.y = nx, ny
            dist -= step
        return True

    def _player_fire(self, p):
        t = self.players[p]
        if not t.alive or t.cool > 0 or self.over:
            return
        limit = 2 if "doble" in t.powers else 1
        if sum(1 for b in self.bullets if b.side == "p" and b.owner == p) >= limit:
            return
        t.cool = PLAYER_COOLDOWN
        pierce = 4 if "perforante" in t.powers else 0
        self._spawn_bullet(t, "p", BULLET_SPEED, pierce, p)

    def _spawn_bullet(self, t, side, speed, pierce=0, owner=-1):
        x, y = t.x + DX[t.d] * (HALF + 2), t.y + DY[t.d] * (HALF + 2)
        self.bullets.append(Bullet(self._id(), x, y, t.d, side, speed, pierce, owner))
        self.events.append(["shot", side])

    # enemigos

    def _update_dist(self):
        """Distancia por casilleros hasta el jugador vivo más cercano (el acero no se cruza)."""
        dist = [[None] * COLS for _ in range(ROWS)]
        todo = deque()
        for t in self.players:
            if t.alive:
                c, r = int(t.x // TILE), int(t.y // TILE)
                if dist[r][c] is None:
                    dist[r][c] = 0
                    todo.append((c, r))
        while todo:
            c, r = todo.popleft()
            for d in range(4):
                nc, nr = c + DX[d], r + DY[d]
                if 0 <= nc < COLS and 0 <= nr < ROWS and dist[nr][nc] is None \
                        and not self.steel[nr][nc]:
                    dist[nr][nc] = dist[r][c] + 1
                    todo.append((nc, nr))
        self.dist = dist

    def _enemy_tick(self, e):
        speed, _, reload, bspeed, _ = ENEMY[e.kind]
        if e.spawn > 0:
            e.spawn -= TICK
            return
        e.cool -= TICK
        target = self._aligned_player(e)
        if target is not None:
            want = target
            at_center = abs(e.x - e.tx) < 0.5 and abs(e.y - e.ty) < 0.5
            if want != e.d and at_center:
                e.d = want
            if want == e.d:
                self._enemy_fire(e, reload, bspeed)
        if e.breach:
            c, r = int(e.tx // TILE) + DX[e.d], int(e.ty // TILE) + DY[e.d]
            e.wait += TICK
            if self.tile_clear(c, r) or not (0 <= c < COLS and 0 <= r < ROWS) or self.steel[r][c]:
                e.breach = False
                e.wait = 0.0
                self._enemy_choose(e)
            elif e.wait > BREACH_GIVE_UP:
                e.breach = False
                e.wait = 0.0
                self._enemy_choose(e, avoid=e.d)
            else:
                self._enemy_fire(e, reload, bspeed)
            return
        step = speed * self.diff[1] * TICK
        dx, dy = e.tx - e.x, e.ty - e.y
        if abs(dx) + abs(dy) <= step:
            e.x, e.y = e.tx, e.ty
            self._enemy_choose(e)
            return
        nx = e.x + clamp(dx, -step, step)
        ny = e.y + clamp(dy, -step, step)
        if self._blocked_by_tank(e, nx, ny):
            e.wait += TICK
            if e.wait > 1.0:                # trabado contra otro tanque: probar otro camino
                e.wait = 0.0
                e.tx, e.ty = tile_center(int(e.x // TILE), int(e.y // TILE))
            return
        e.wait = 0.0
        e.x, e.y = nx, ny
        if self.rng.random() < 0.004 / self.diff[2]:
            self._enemy_fire(e, reload, bspeed)

    def _blocked_by_tank(self, e, x, y):
        for t in self._tanks():
            if t is not e and abs(t.x - x) < 2 * HALF and abs(t.y - y) < 2 * HALF:
                # solo bloquea si el otro está adelante, en la dirección de avance
                if (t.x - e.x) * (x - e.x) + (t.y - e.y) * (y - e.y) > 0:
                    return True
        return False

    def _enemy_choose(self, e, avoid=None):
        c, r = int(e.x // TILE), int(e.y // TILE)
        options = []
        for d in range(4):
            nc, nr = c + DX[d], r + DY[d]
            if 0 <= nc < COLS and 0 <= nr < ROWS and not self.steel[nr][nc] and d != avoid:
                options.append(d)
        if avoid is not None:                       # tras rendirse: preferir camino libre
            free = [d for d in options if self.tile_clear(c + DX[d], r + DY[d])]
            options = free or options
        if not options:
            return
        back = (e.d + 2) % 4
        if self.rng.random() < self.diff[3]:
            choices = [d for d in options if d != back] or options
            d = self.rng.choice(choices)
        else:
            best = None
            for d in options:
                v = self.dist[r + DY[d]][c + DX[d]]
                if v is None:
                    continue
                v += 0.6 if d == back else 0.0
                if best is None or v < best[0]:
                    best = (v, d)
            d = best[1] if best else self.rng.choice(options)
        e.d = d
        nc, nr = c + DX[d], r + DY[d]
        if self.tile_clear(nc, nr):
            e.tx, e.ty = tile_center(nc, nr)
        else:
            e.breach = True                 # ladrillo adelante: romperlo

    def _aligned_player(self, e):
        """Dirección hacia un jugador a tiro: misma fila o columna, sin acero en el medio."""
        reach = RANGE[e.kind] * TILE * self.diff[4]
        for t in self.players:
            if not t.alive or abs(t.x - e.x) + abs(t.y - e.y) > reach:
                continue
            if abs(t.x - e.x) < 6:
                d = 2 if t.y > e.y else 0
            elif abs(t.y - e.y) < 6:
                d = 1 if t.x > e.x else 3
            else:
                continue
            if self._steel_between(e.x, e.y, t.x, t.y):
                continue
            return d
        return None

    def _steel_between(self, x0, y0, x1, y1):
        n = int(max(abs(x1 - x0), abs(y1 - y0)) // TILE) + 1
        for k in range(n + 1):
            x = x0 + (x1 - x0) * k / n
            y = y0 + (y1 - y0) * k / n
            if self.steel[int(clamp(y, 0, H - 1) // TILE)][int(clamp(x, 0, W - 1) // TILE)]:
                return True
        return False

    def _enemy_fire(self, e, reload, bspeed):
        if e.cool > 0:
            return
        mine = sum(1 for b in self.bullets if b.side == "e" and b.owner == e.id)
        if mine >= (2 if e.kind == "jefe" else 1):
            return
        e.cool = reload * self.diff[2]
        self._spawn_bullet(e, "e", bspeed, 0, e.id)

    # balas

    def _bullets(self):
        alive = []
        for b in self.bullets:
            if self._bullet_tick(b):
                alive.append(b)
        self.bullets = alive
        # Balas de lados opuestos que se cruzan se anulan.
        ps = [b for b in self.bullets if b.side == "p"]
        es = [b for b in self.bullets if b.side == "e"]
        dead = set()
        for a in ps:
            for b in es:
                if b.id not in dead and abs(a.x - b.x) < 5 and abs(a.y - b.y) < 5:
                    dead.update((a.id, b.id))
                    self.events.append(["clash", round(a.x), round(a.y)])
                    break
        if dead:
            self.bullets = [b for b in self.bullets if b.id not in dead]

    def _bullet_tick(self, b):
        sub = 3
        for _ in range(sub):
            b.x += DX[b.d] * b.speed * TICK / sub
            b.y += DY[b.d] * b.speed * TICK / sub
            if not (0 <= b.x < W and 0 <= b.y < H):
                return False
            c, r = int(b.x // TILE), int(b.y // TILE)
            if self.steel[r][c]:
                if b.pierce:
                    self.steel[r][c] = False
                    self.events.append(["steel", c, r])
                return False
            hit = self._brick_hit(b)
            if hit:
                self._break(b, hit)
                if b.pierce:
                    b.pierce -= 1
                else:
                    return False
            if b.side == "p":
                for e in self.enemies:
                    if e.spawn <= 0 and abs(e.x - b.x) <= HALF and abs(e.y - b.y) <= HALF:
                        self._hit_enemy(e, b)
                        return False
            else:
                for p, t in enumerate(self.players):
                    if t.alive and abs(t.x - b.x) <= HALF and abs(t.y - b.y) <= HALF:
                        self._hit_player(p, t)
                        return False
        return True

    def _brick_hit(self, b):
        """Pedazos de ladrillo que toca la bala, contando su ancho."""
        if b.d % 2 == 0:                    # vertical: el ancho es horizontal
            i0, i1 = int((b.x - BULLET_HALF) // SUBC), int((b.x + BULLET_HALF) // SUBC)
            j = int(b.y // SUBC)
            cells = [(i, j) for i in range(i0, i1 + 1)]
        else:
            j0, j1 = int((b.y - BULLET_HALF) // SUBC), int((b.y + BULLET_HALF) // SUBC)
            i = int(b.x // SUBC)
            cells = [(i, j) for j in range(j0, j1 + 1)]
        cells = [(i, j) for i, j in cells if 0 <= i < SC and 0 <= j < SR]
        return cells if any(self.bricks[j][i] for i, j in cells) else None

    def _break(self, b, cells):
        """Rompe una franja de dos pedazos perpendicular a la bala, donde pegó."""
        if len(cells) == 1:                 # justo en el medio de un pedazo: sumar el vecino
            i, j = cells[0]
            if b.d % 2 == 0:
                cells.append((i - 1 if b.x < (i + 0.5) * SUBC else i + 1, j))
            else:
                cells.append((i, j - 1 if b.y < (j + 0.5) * SUBC else j + 1))
        for ci, cj in cells:
            if 0 <= ci < SC and 0 <= cj < SR:
                self.bricks[cj][ci] = False
        self.events.append(["brick", round(b.x), round(b.y)])

    def _hit_enemy(self, e, b):
        e.hp -= 1
        if e.hp > 0:
            self.events.append(["dent", round(e.x), round(e.y)])
            return
        self.enemies.remove(e)
        if b.owner in (0, 1):
            self.kills[b.owner] += 1
        self.events.append(["boom", round(e.x), round(e.y), e.kind])
        if self.rng.random() < ENEMY[e.kind][4]:
            kind = self.rng.choices(POWERS, (3, 3, 3, 2, 1))[0]
            self.powerups.append([self._id(), kind, e.tx, e.ty, POWER_LIFE])

    def _hit_player(self, p, t):
        if t.shield > 0:
            return
        if t.hits > 0:
            t.hits -= 1
            t.powers.pop("escudo", None)
            self.events.append(["absorb", p])
            return
        t.alive = False
        t.respawn = RESPAWN_TIME
        self.events.append(["boom", round(t.x), round(t.y), "jugador"])
        self.events.append(["down", p])

    # mejoras

    def _powerups(self):
        keep = []
        for pu in self.powerups:
            pu[4] -= TICK
            if pu[4] <= 0:
                continue
            taker = None
            for p, t in enumerate(self.players):
                if t.alive and abs(t.x - pu[2]) < 12 and abs(t.y - pu[3]) < 12:
                    taker = p
                    break
            if taker is None:
                keep.append(pu)
                continue
            kind = pu[1]
            t = self.players[taker]
            if kind == "vida":
                self.lives += 1
            else:
                t.powers[kind] = POWER_TIME[kind]
                if kind == "escudo":
                    t.hits = 1
            self.events.append(["pickup", taker, kind])
        self.powerups = keep

    def _check_end(self):
        if self.over:
            return
        if self.lives <= 0 and not any(t.alive for t in self.players):
            self.over, self.won = True, False
            self.events.append(["lost", self.wave])

    # --- red

    def snapshot(self, events=()):
        flat_bricks = [b for row in self.bricks for b in row]
        flat_steel = [b for row in self.steel for b in row]
        return {
            "k": self.tick, "ph": self.phase, "wv": self.wave, "lv": self.lives,
            "kl": list(self.kills), "rs": round(self.rest, 2),
            "p": [[round(t.x, 1), round(t.y, 1), t.d, int(t.alive),
                   int(t.shield > 0) + 2 * int(t.hits > 0), "".join(k[0] for k in sorted(t.powers))]
                  for t in self.players],
            "e": [[e.id, ENEMY_TYPES.index(e.kind), round(e.x, 1), round(e.y, 1), e.d, e.hp,
                   int(e.spawn > 0)] for e in self.enemies],
            "b": [[b.id, round(b.x, 1), round(b.y, 1), b.d, 0 if b.side == "p" else 1]
                  for b in self.bullets],
            "u": [[pu[0], POWERS.index(pu[1]), pu[2], pu[3]] for pu in self.powerups],
            "sb": bits_to_hex(flat_bricks), "st": bits_to_hex(flat_steel),
            "o": int(self.over), "won": int(self.won), "ev": list(events),
        }

    def load(self, s):
        try:
            bricks = hex_to_bits(str(s["sb"]), SC * SR)
            steel = hex_to_bits(str(s["st"]), COLS * ROWS)
            players = []
            for x, y, d, alive, sh, pw in s["p"][:2]:
                t = Tank(float(x), float(y), int(d) % 4)
                t.alive = bool(alive)
                t.shield = 1.0 if int(sh) & 1 else 0.0
                t.hits = 1 if int(sh) & 2 else 0
                t.powers = {name: 1.0 for name in POWER_TIME if name[0] in str(pw)}
                players.append(t)
            enemies = []
            for eid, kind, x, y, d, hp, sp in s["e"][:40]:
                e = Tank(float(x), float(y), int(d) % 4, ENEMY_TYPES[int(kind)], int(eid))
                e.hp, e.spawn = int(hp), (1.0 if sp else 0.0)
                enemies.append(e)
            bullets = [Bullet(int(bid), float(x), float(y), int(d) % 4, "p" if side == 0 else "e",
                              0.0) for bid, x, y, d, side in s["b"][:80]]
            powerups = [[int(uid), POWERS[int(k)], float(x), float(y), 1.0]
                        for uid, k, x, y in s["u"][:20]]
            if len(players) != 2:
                raise ValueError("jugadores")
            for v in [t.x for t in players + enemies] + [t.y for t in players + enemies]:
                if not math.isfinite(v):
                    raise ValueError("posición")
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            raise ValueError(f"estado inválido: {exc}") from None
        self.bricks = [bricks[j * SC:(j + 1) * SC] for j in range(SR)]
        self.steel = [steel[r * COLS:(r + 1) * COLS] for r in range(ROWS)]
        self.players, self.enemies, self.bullets, self.powerups = players, enemies, bullets, powerups
        self.tick = int(s.get("k", self.tick))
        self.phase = s.get("ph") if s.get("ph") in ("break", "fight") else "fight"
        self.wave = int(s.get("wv", self.wave))
        self.lives = int(s.get("lv", self.lives))
        self.kills = [int(v) for v in s.get("kl", self.kills)[:2]]
        self.rest = float(s.get("rs", 0))
        self.over = bool(s.get("o"))
        self.won = bool(s.get("won"))


SPEC = None   # se completa al final del archivo, cuando ya existe la vista
