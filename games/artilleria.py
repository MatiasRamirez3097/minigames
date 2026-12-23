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
            "player": p, "weapon": weapon, "wind": self.wind, "round": self.round, "angle": angle,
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


# ---------------------------------------------------------------------- vista

import bisect
import time

from core.sound import sound
from core.fx import glow_lines, mix
from core.theme import BG, DIM, GRID, P_COLOR, TEXT, UI
from games.base import GameView

TERRAIN = "#7fd4ff"
ANGLE_SPEED = 55.0      # grados por segundo con la flecha apretada
POWER_SPEED = 38.0      # potencia por segundo
FALL_TIME = 0.35
ROUND_HOLD = 1.7


class View(GameView):
    ambient = 0
    hint = "← → ángulo  ·  ↑ ↓ potencia  ·  espacio disparar  ·  tab arma"

    def __init__(self, parent, logic, me, on_move, width, height):
        self.held = set()
        self.weapon = "normal"
        self.angle, self.power = (logic.aim[me] if me in (0, 1) else (45, 60))
        self.peeked = {}                 # puntería del rival en vivo: p -> (ángulo, potencia, arma)
        self.anim = None
        self.disp_ground = None
        self.last_frame = time.monotonic()
        # Misma escala en los dos ejes: si el área no es 4:3, el canvas se ajusta.
        scale = min(width / W, height / H)
        super().__init__(parent, logic, me, on_move, int(W * scale), int(H * scale))
        self.canvas.configure(cursor="")
        self.sx = self.sy = scale
        self._show_logic()
        self.fx.animate(self._frame)     # bucle permanente: puntería, tanques y disparos

    # --- coordenadas

    def pt(self, x, y):
        return x * self.sx, y * self.sy

    # --- terreno

    def _show_logic(self):
        lg = self.logic
        self.disp_ground = list(lg.ground)
        self.disp_tanks = [tuple(t) for t in lg.tanks]
        self.disp_hp = list(lg.hp)
        self.disp_wind = lg.wind
        self._draw_terrain()

    def _draw_terrain(self):
        c = self.canvas
        c.delete("terrain")
        g = self.disp_ground
        pts = []
        for x in range(0, W, 3):
            pts += self.pt(x, g[x])
        pts += self.pt(W - 1, g[W - 1])
        fill = pts + [*self.pt(W, H), *self.pt(0, H)]
        c.create_polygon(*fill, fill=mix(BG, TERRAIN, 0.07), outline="", tags="terrain")
        for col, wd in ((mix(BG, TERRAIN, 0.12), 9), (mix(BG, TERRAIN, 0.35), 4),
                        (TERRAIN, 1.6)):
            c.create_line(*pts, fill=col, width=wd, tags="terrain")
        c.tag_lower("terrain")

    # --- entrada

    def keysym(self, sym, down):
        if sym not in ("Left", "Right", "Up", "Down", "space", "Tab"):
            return False
        if not down:
            self.held.discard(sym)
            return True
        if sym in self.held:
            return True                  # repetición automática del teclado
        self.held.add(sym)
        if not self.interactive():
            return True
        if sym == "space":
            self.on_move([int(round(self.angle)), int(round(self.power)), self.weapon])
        elif sym == "Tab":
            self._next_weapon()
        return True

    def _next_weapon(self):
        ammo = self.logic.ammo[self.me]
        i = WEAPONS.index(self.weapon)
        for k in range(1, len(WEAPONS) + 1):
            w = WEAPONS[(i + k) % len(WEAPONS)]
            if ammo[w] is None or ammo[w] > 0:
                if w != self.weapon:
                    sound.play("weapon")
                self.weapon = w
                break
        self._peek_out()

    def _peek_out(self):
        if self.on_peek and self.interactive():
            self.on_peek([int(round(self.angle)), int(round(self.power)), self.weapon])

    def peek(self, data):
        if (isinstance(data, list) and len(data) == 3 and isinstance(data[0], int)
                and isinstance(data[1], int) and data[2] in WEAPONS):
            self.peeked[1 - self.me if self.me in (0, 1) else 1] = (
                clamp(data[0], 0, 180), clamp(data[1], 10, 100), data[2])

    # --- jugadas

    def moved(self, move, player):
        self.finish_animation()
        shot = self.logic.last_shot
        self.peeked.pop(player, None)
        if player == self.me:
            self.angle, self.power = move[0], move[1]
        self.anim = {"shot": shot, "start": time.monotonic(), "applied": 0,
                     "hp": list(shot["pre_hp"]), "trail_t": 0.0, "phase": "fly"}
        self.disp_ground = list(shot["pre_ground"])
        self.disp_tanks = list(shot["pre_tanks"])
        self.disp_hp = list(shot["pre_hp"])
        self.disp_wind = shot["wind"]
        self._draw_terrain()
        self.animating = True
        sound.play("art_fire")

    def finish_animation(self):
        if self.anim is None:
            return
        self.anim = None
        self.animating = False
        self._show_logic()
        self._fix_weapon()
        if self.on_idle:
            cb, self.on_idle = self.on_idle, None
            cb()

    def _fix_weapon(self):
        if self.me not in (0, 1):
            return
        left = self.logic.ammo[self.me][self.weapon]
        if left is not None and left <= 0:
            self.weapon = "normal"

    def set_enabled(self, enabled):
        self.enabled = enabled

    def redraw(self):
        pass

    # --- cuadro a cuadro

    def _frame(self, c, now):
        dt = min(0.1, now - self.last_frame)
        self.last_frame = now
        if self.anim is not None:
            self._step_anim(c, now)
        elif self.interactive():
            self._steer(dt)
        self._draw_tanks(c)
        self._draw_hud(c)
        return True

    def _steer(self, dt):
        before = (int(round(self.angle)), int(round(self.power)))
        h = self.held
        # El ángulo se mide como en matemática: ← lo abre hacia la izquierda.
        self.angle = clamp(self.angle + (("Left" in h) - ("Right" in h)) * ANGLE_SPEED * dt, 0, 180)
        self.power = clamp(self.power + (("Up" in h) - ("Down" in h)) * POWER_SPEED * dt, 10, 100)
        if (int(round(self.angle)), int(round(self.power))) != before:
            self._peek_out()

    def _step_anim(self, c, now):
        a = self.anim
        shot = a["shot"]
        t = now - a["start"]
        blasts = shot["blasts"]
        # Explosiones que ya ocurrieron: cráter, daño y efectos.
        while a["applied"] < len(blasts) and blasts[a["applied"]][0] <= t:
            bt, bx, by, br, hurt = blasts[a["applied"]]
            a["applied"] += 1
            self._carve(bx, by, br)
            for p in (0, 1):
                a["hp"][p] -= hurt[p]
            self.disp_hp = list(a["hp"])
            self._explode(bx, by, br, shot["weapon"], hurt)
        # Proyectiles en vuelo, con su estela.
        flying = False
        for path in shot["paths"]:
            if not path or t < path[0][0]:
                flying = flying or bool(path)
                continue
            times = [p[0] for p in path]
            i = bisect.bisect_right(times, t)
            if i >= len(path):
                continue
            flying = True
            t0, x0, y0 = path[i - 1]
            t1, x1, y1 = path[i]
            k = (t - t0) / max(1e-6, t1 - t0)
            x, y = x0 + (x1 - x0) * k, y0 + (y1 - y0) * k
            trail = [self.pt(px, py) for _, px, py in path[max(0, i - 24):i]] + [self.pt(x, y)]
            color = P_COLOR[shot["player"]]
            if len(trail) > 1:
                flat = [v for xy in trail for v in xy]
                c.create_line(*flat, fill=mix(BG, color, 0.35), width=2, tags="fx")
            if y < 0:                    # fuera de la pantalla por arriba: flechita
                px, _ = self.pt(x, 0)
                c.create_polygon(px - 5, 9, px + 5, 9, px, 2, fill=color, outline="", tags="fx")
            else:
                cx, cy = self.pt(x, y)
                for col, r in ((mix(BG, color, 0.3), 5), (mix(color, "#ffffff", 0.7), 2.2)):
                    c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=col, outline="", tags="fx")
        end = shot["duration"] + 0.15
        if t < end or flying:
            return
        # Caída de los tanques al suelo nuevo.
        k = (t - end) / FALL_TIME
        pre, post = shot["pre_tanks"], shot["post_tanks"]
        if not a.get("fell") and any(post[p][1] - pre[p][1] > 4 for p in (0, 1)):
            a["fell"] = True
            sound.play("fall")
        self.disp_tanks = [(post[p][0], pre[p][1] + (post[p][1] - pre[p][1]) * min(1.0, k))
                           for p in (0, 1)]
        if k < 1:
            return
        if shot["round_end"] is not None:
            if a["phase"] != "hold":
                a["phase"] = "hold"
                a["hold"] = now
                self._round_over(shot["round_end"])
            if now - a["hold"] < ROUND_HOLD and not self.logic.over:
                return
        self.finish_animation()

    def _carve(self, bx, by, r):
        g = self.disp_ground
        for x in range(max(0, int(bx - r)), min(W, int(bx + r) + 1)):
            dy = math.sqrt(max(0.0, r * r - (x - bx) ** 2))
            bottom = min(FLOOR, by + dy)
            if g[x] < bottom:
                g[x] = bottom
        self._draw_terrain()

    def _explode(self, bx, by, r, weapon, hurt):
        cx, cy = self.pt(bx, by)
        if weapon == "pesado":
            sound.play("boom_huge")
        elif weapon == "racimo":
            sound.play("boom_small")
        else:
            sound.play("boom_big")
        color = "#ffd27a" if weapon != "excavadora" else TERRAIN
        self.fx.burst([(cx, cy)], color, count=int(14 + r * 0.8), speed=(30, 40 + r * 3),
                      spread=0.03, life=(0.3, 0.9))
        self.fx.ripple(cx, cy, color, 3, r * 1.4 * self.sx, dur=0.55, strength=0.8)
        born = time.monotonic()
        rr = r * self.sx

        def flash(c, now):
            k = (now - born) / 0.28
            if k >= 1:
                return False
            rad = rr * (0.5 + 0.6 * k)
            c.create_oval(cx - rad, cy - rad, cx + rad, cy + rad,
                          fill=mix(BG, "#fff3d6", 0.85 * (1 - k)), outline="", tags="fx")
            return True

        self.fx.animate(flash)
        for p in (0, 1):
            if hurt[p]:
                tx, ty = self.disp_tanks[p]
                self._float_text(f"-{hurt[p]}", P_COLOR[p], *self.pt(tx, ty - 30), size=12)

    def _round_over(self, winner):
        if not self.logic.over:
            sound.play("goal" if winner in (0, 1) else "draw")
        if winner in (0, 1):
            mine = winner == self.me
            if self.on_log:
                self.on_log((winner, "ronda tuya", "ronda para {}"))
            text = "ronda tuya" if mine else "ronda perdida"
            color = P_COLOR[winner]
        else:
            if self.on_log:
                self.on_log((None, "ronda empatada: cayeron los dos", None))
            text, color = "empate", GRID
        if not self.logic.over:
            self._float_text(text, color, *self.pt(W / 2, H * 0.3), size=20, life=ROUND_HOLD)

    def _float_text(self, text, color, x, y, size=14, life=1.1):
        born = time.monotonic()
        font = (UI, size, "bold")

        def anim(c, now):
            t = (now - born) / life
            if t >= 1:
                return False
            c.create_text(x, y - 18 * t, text=text, fill=mix(color, BG, t * t), font=font,
                          tags="fx")
            return True

        self.fx.animate(anim)

    # --- tanques y datos en pantalla

    def _draw_tanks(self, c):
        lg = self.logic
        for p in (0, 1):
            color = P_COLOR[p] if self.disp_hp[p] > 0 else mix(BG, P_COLOR[p], 0.35)
            x, y = self.disp_tanks[p]
            if p == self.me and self.anim is None:
                angle = self.angle
            elif p in self.peeked and self.anim is None and lg.turn == p:
                angle = self.peeked[p][0]
            elif self.anim is not None and self.anim["shot"]["player"] == p:
                angle = self.anim["shot"]["angle"]
            else:
                angle = lg.aim[p][0]
            a = math.radians(angle)
            px, py = x, y - 8
            body = [(x - TANK_HALF, y), (x + TANK_HALF, y), (x + 8, y - 6), (x - 8, y - 6),
                    (x - TANK_HALF, y)]
            dome = [(x - 6, y - 6), (x - 4, y - 10), (x + 4, y - 10), (x + 6, y - 6)]
            barrel = [(px, py), (px + math.cos(a) * BARREL, py - math.sin(a) * BARREL)]
            lines = []
            for poly in (body, dome, barrel):
                for (x0, y0), (x1, y1) in zip(poly, poly[1:]):
                    lines.append((*self.pt(x0, y0), *self.pt(x1, y1)))
            glow_lines(c, lines, color, 1.6, 0.75, "fx")

    def _draw_hud(self, c):
        lg = self.logic
        w = 130
        for p in (0, 1):
            x0 = 14 if p == 0 else W * self.sx - 14 - w
            y0 = 14
            hp = max(0, self.disp_hp[p])
            color = P_COLOR[p]
            c.create_rectangle(x0, y0, x0 + w, y0 + 6, outline=mix(BG, color, 0.4),
                               fill=mix(BG, color, 0.08), tags="fx")
            if hp:
                c.create_rectangle(x0, y0, x0 + w * hp / 100, y0 + 6, outline="",
                                   fill=color, tags="fx")
            label = f"{hp}" + ("  vos" if p == self.me else "")
            c.create_text(x0 if p == 0 else x0 + w, y0 + 18, text=label,
                          anchor="w" if p == 0 else "e", fill=mix(BG, color, 0.85),
                          font=(UI, 9), tags="fx")
        # Viento.
        wind = self.disp_wind
        cx = W * self.sx / 2
        if wind:
            length = 8 + abs(wind) * 6
            d = 1 if wind > 0 else -1
            x0, x1 = cx - d * length / 2, cx + d * length / 2
            c.create_line(x0, 20, x1, 20, fill=GRID, width=2, tags="fx")
            c.create_polygon(x1, 20, x1 - d * 7, 15, x1 - d * 7, 25, fill=GRID, outline="",
                             tags="fx")
            text = f"viento {abs(wind)}"
        else:
            text = "sin viento"
        c.create_text(cx, 36, text=text, fill=DIM, font=(UI, 9), tags="fx")
        # Puntería y arma propias.
        if self.me in (0, 1) and not lg.over:
            mine = lg.turn == self.me and self.anim is None and self.enabled
            x, y = self.disp_tanks[self.me]
            ammo = lg.ammo[self.me][self.weapon]
            weapon = WEAPON_NAME[self.weapon] + ("" if ammo is None else f" ×{ammo}")
            color = P_COLOR[self.me] if mine else DIM
            tx, ty = self.pt(x, y + 16)
            ty = min(ty, H * self.sy - 22)
            tx = clamp(tx, 70, W * self.sx - 70)
            c.create_text(tx, ty, text=f"{int(round(self.angle))}°   ·   {int(round(self.power))}%",
                          fill=color, font=(UI, 10), tags="fx")
            c.create_text(tx, ty + 15, text=weapon, fill=mix(BG, color, 0.8), font=(UI, 9),
                          tags="fx")
        opp = 1 - self.me if self.me in (0, 1) else 1
        if opp in self.peeked and lg.turn == opp and self.anim is None and not lg.over:
            a, pw, wp = self.peeked[opp]
            x, y = self.disp_tanks[opp]
            tx, ty = self.pt(x, y + 16)
            tx = clamp(tx, 70, W * self.sx - 70)
            c.create_text(tx, min(ty, H * self.sy - 22), text=f"{a}°   ·   {pw}%",
                          fill=mix(BG, P_COLOR[opp], 0.7), font=(UI, 10), tags="fx")


SPEC = GameSpec(
    id="artilleria",
    name="artillería",
    blurb="por turnos: apuntá, calculá el viento y volá el terreno del rival",
    logic=Logic,
    view=View,
    options=[
        Option("rounds", "rondas para ganar", [("1", 1), ("2", 2), ("3", 3)], default=1),
        Option("terrain", "terreno", [("montañoso", True), ("suave", False)]),
        Option("wind", "viento", [("suave", 4), ("fuerte", 10), ("sin viento", 0)]),
    ],
)
