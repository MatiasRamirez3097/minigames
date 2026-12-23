"""Artillería por turnos con terreno destructible.

Dos tanques sobre un terreno generado al azar. En tu turno apuntás (ángulo y
potencia), elegís arma y disparás; el proyectil sigue una trayectoria con
gravedad y viento, que cambia en cada turno. Las explosiones dejan cráteres y
sacan vida según la distancia; si el suelo de un tanque desaparece, el tanque
cae. Pierde la ronda quien se queda sin vida.

Red: la jugada es solo [ángulo, potencia, arma]. Las dos PCs simulan el mismo
disparo con la misma física y el mismo viento (que sale de la semilla), así que
llegan al mismo terreno sin enviarlo. digest() resume el estado para verificarlo.
"""

import hashlib
import math
import random

from games.base import GameLogic, GameSpec, Option

W, H = 540, 405
G = 300.0                       # gravedad, px/s²
SPEED_PER_POWER = 5.0           # potencia 100 → 500 px/s
WIND_ACCEL = 9.0                # px/s² por punto de viento
DT = 1 / 120
MAX_TIME = 14.0
BARREL = 16
TANK_HALF = 11
TANK_HIT_R = 11                 # radio en que el proyectil impacta directo al tanque
FLOOR = H - 4                   # el terreno nunca baja de acá
WEAPONS = ("normal", "racimo", "excavadora", "pesado")
AMMO = {"normal": None, "racimo": 2, "excavadora": 2, "pesado": 1}
BLAST = {"normal": (26, 40), "racimo": (16, 20), "excavadora": (58, 10), "pesado": (44, 62)}
CLUSTER_SPREAD = (-90.0, -45.0, 0.0, 45.0, 90.0)
WEAPON_NAME = {"normal": "disparo normal", "racimo": "racimo", "excavadora": "excavadora",
               "pesado": "pesado"}


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


class Logic(GameLogic):
    def __init__(self, options, seed, starter):
        super().__init__(options, seed, starter)
        self.seed = seed
        self.target = options["rounds"]
        self.rugged = options["terrain"]
        self.wind_max = options["wind"]
        self.first = starter
        self.score = [0, 0]
        self.round = 0
        self.shots = 0                  # disparos de toda la partida (para el viento)
        self.nmoves = 0
        self.last_shot = None
        self._new_round()

    # --- rondas y terreno

    def _new_round(self):
        self.round += 1
        rng = random.Random(self.seed * 7 + self.round * 104729)
        amp = 78 if self.rugged else 40
        waves = [(rng.uniform(0.004, 0.009), rng.uniform(0, 6.283), amp * rng.uniform(0.65, 1)),
                 (rng.uniform(0.012, 0.022), rng.uniform(0, 6.283), amp * 0.42),
                 (rng.uniform(0.03, 0.05), rng.uniform(0, 6.283), amp * 0.12)]
        base = H * 0.64
        self.ground = [clamp(base - sum(a * math.sin(f * x + ph) for f, ph, a in waves),
                             H * 0.27, FLOOR - 16) for x in range(W)]
        xs = [rng.randint(45, 120), W - rng.randint(45, 120)]
        for x in xs:                    # una plataforma chica para que el tanque apoye
            lo, hi = x - TANK_HALF - 3, x + TANK_HALF + 3
            level = sum(self.ground[lo:hi + 1]) / (hi - lo + 1)
            for i in range(lo, hi + 1):
                self.ground[i] = level
        self.tanks = [[float(x), 0.0] for x in xs]
        self._settle()
        self.hp = [100, 100]
        self.ammo = [dict(AMMO), dict(AMMO)]
        self.aim = [(45, 60), (135, 60)]
        self.turn = (self.first + self.round - 1) % 2
        self._roll_wind()

    def _roll_wind(self):
        rng = random.Random(self.seed * 13 + self.shots * 7919 + 1)
        self.wind = rng.randint(-self.wind_max, self.wind_max) if self.wind_max else 0

    def ground_at(self, x):
        return self.ground[int(clamp(x, 0, W - 1))]

    def _settle(self):
        """Cada tanque apoya en el punto más alto del suelo debajo de él."""
        for t in self.tanks:
            lo, hi = int(t[0]) - TANK_HALF + 3, int(t[0]) + TANK_HALF - 3
            t[1] = min(self.ground_at(x) for x in range(lo, hi + 1))

    def pivot(self, p, tanks=None):
        x, y = (tanks or self.tanks)[p]
        return x, y - 8

    def muzzle(self, p, angle, tanks=None):
        px, py = self.pivot(p, tanks)
        a = math.radians(angle)
        return px + math.cos(a) * BARREL, py - math.sin(a) * BARREL

    # --- jugadas

    def can_play(self, move, player):
        if self.over or player != self.turn:
            return False
        if not isinstance(move, (list, tuple)) or len(move) != 3:
            return False
        angle, power, weapon = move
        if not all(isinstance(v, int) and not isinstance(v, bool) for v in (angle, power)):
            return False
        if not (0 <= angle <= 180 and 10 <= power <= 100) or weapon not in WEAPONS:
            return False
        left = self.ammo[player][weapon]
        return left is None or left > 0

    def play(self, move, player):
        if not self.can_play(move, player):
            return False
        angle, power, weapon = move
        if self.ammo[player][weapon] is not None:
            self.ammo[player][weapon] -= 1
        self.aim[player] = (angle, power)
        self.nmoves += 1
        self.last_shot = self._shoot(player, angle, power, weapon)
        self.shots += 1
        self._after_shot(player)
        return True

    # --- física del disparo

    def _shoot(self, p, angle, power, weapon):
        shot = {
            "player": p, "weapon": weapon, "wind": self.wind, "round": self.round,
            "pre_ground": list(self.ground), "pre_tanks": [tuple(t) for t in self.tanks],
            "pre_hp": list(self.hp), "paths": [], "blasts": [],
        }
        x, y = self.muzzle(p, angle)
        a = math.radians(angle)
        v = power * SPEED_PER_POWER
        vx, vy = math.cos(a) * v, -math.sin(a) * v
        impacts = []                        # (t, x, y, radio, daño)
        r, dmg = BLAST[weapon]
        if weapon == "racimo":
            path, end = self._fly(0.0, x, y, vx, vy, split=True)
            shot["paths"].append(path)
            if end and end[0] == "split":
                _, t0, sx, sy, svx, svy = end
                for dvx in CLUSTER_SPREAD:
                    sub, hit = self._fly(t0, sx, sy, svx + dvx, svy * 0.6)
                    shot["paths"].append(sub)
                    if hit:
                        impacts.append((hit[1], hit[2], hit[3], r, dmg))
            elif end:
                impacts.append((end[1], end[2], end[3], r, dmg))
        else:
            path, hit = self._fly(0.0, x, y, vx, vy)
            shot["paths"].append(path)
            if hit:
                impacts.append((hit[1], hit[2], hit[3], r, dmg))
        impacts.sort(key=lambda i: i[0])
        for t, bx, by, br, bd in impacts:
            hurt = self._blast(bx, by, br, bd)
            shot["blasts"].append((round(t, 4), round(bx, 2), round(by, 2), br, hurt))
        self._settle()
        shot["post_tanks"] = [tuple(t) for t in self.tanks]
        shot["post_hp"] = list(self.hp)
        end_t = max([pth[-1][0] for pth in shot["paths"] if pth] + [b[0] for b in shot["blasts"]]
                    + [0.0])
        shot["duration"] = end_t
        return shot

    def _fly(self, t, x, y, vx, vy, split=False):
        """Vuela un proyectil. Devuelve (camino [(t, x, y)], fin): fin es ("hit", t, x, y),
        ("split", t, x, y, vx, vy) o None si se fue de la cancha."""
        path = [(round(t, 4), round(x, 2), round(y, 2))]
        ax = self.wind * WIND_ACCEL
        steps = 0
        while t < MAX_TIME:
            t += DT
            steps += 1
            vx += ax * DT
            vy += G * DT
            x += vx * DT
            y += vy * DT
            if steps % 2 == 0:
                path.append((round(t, 4), round(x, 2), round(y, 2)))
            if split and vy >= 0:
                path.append((round(t, 4), round(x, 2), round(y, 2)))
                return path, ("split", t, x, y, vx, vy)
            if x < -60 or x > W + 60 or y > H + 30:
                path.append((round(t, 4), round(x, 2), round(y, 2)))
                return path, None
            for tx, ty in self.tanks:
                if (x - tx) ** 2 + (y - (ty - 5)) ** 2 < TANK_HIT_R ** 2:
                    path.append((round(t, 4), round(x, 2), round(y, 2)))
                    return path, ("hit", t, x, y)
            if 0 <= x < W and y >= self.ground[int(x)]:
                y = self.ground[int(x)]
                path.append((round(t, 4), round(x, 2), round(y, 2)))
                return path, ("hit", t, x, y)
        return path, None

    def _blast(self, bx, by, r, dmg):
        """Cráter y daño. Devuelve el daño a cada tanque."""
        for x in range(max(0, int(bx - r)), min(W, int(bx + r) + 1)):
            dy = math.sqrt(max(0.0, r * r - (x - bx) ** 2))
            bottom = min(FLOOR, by + dy)
            if self.ground[x] < bottom:
                self.ground[x] = bottom
        hurt = [0, 0]
        for p, (tx, ty) in enumerate(self.tanks):
            d = math.hypot(tx - bx, (ty - 5) - by)
            k = 1 - d / (r + 14)
            if k > 0 and self.hp[p] > 0:
                hurt[p] = min(self.hp[p], int(math.ceil(dmg * k)))
                self.hp[p] -= hurt[p]
        return hurt

    def _after_shot(self, p):
        dead = [h <= 0 for h in self.hp]
        shot = self.last_shot
        shot["round_end"] = None
        if any(dead):
            winner = -1 if all(dead) else (1 if dead[0] else 0)
            shot["round_end"] = winner
            if winner >= 0:
                self.score[winner] += 1
                if self.score[winner] >= self.target:
                    self.over, self.winner = True, winner
                    return
            self._new_round()
            return
        self.turn = 1 - p
        self._roll_wind()

    # --- resto de la interfaz

    def points(self):
        return self.score

    def info(self):
        return "" if self.over else f"a {self.target} rondas"

    def digest(self):
        """Huella del estado para verificar que las dos PCs siguen iguales."""
        data = (",".join(str(int(g * 10)) for g in self.ground)
                + f"|{self.hp}|{self.score}|{self.round}|{self.turn}|{self.wind}"
                + f"|{[(int(x * 10), int(y * 10)) for x, y in self.tanks]}")
        return hashlib.md5(data.encode()).hexdigest()[:12]


SPEC = None   # se completa al final del archivo, cuando ya existe la vista
