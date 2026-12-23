"""Hockey de aire 1v1 en tiempo real.

Mesa vertical con un arco en cada borde: el jugador 0 defiende abajo y el 1
arriba (la vista del 1 se dibuja girada, así cada uno se ve abajo). Cada uno
mueve su mazo con las cuatro flechas dentro de su mitad. El disco frena un poco
con el roce; pegarle con el mazo en movimiento lo hace salir más fuerte.
Después de cada gol saca quien lo recibió.

Red: el invitado mueve su mazo en su PC y manda la posición; el anfitrión hace
que el mazo la siga con una velocidad máxima (así nadie se teletransporta) y
simula el disco.
"""

import math
import time

from core.sound import sound
from core.fx import glow_lines, mix
from core.theme import BG, GRID, P_COLOR, UI
from games.base import GameLogic, GameSpec, GameView, Option

W, H = 300, 460
MR, PR = 21, 13                 # radios del mazo y del disco
MALLET_SPEED = 470              # con las flechas
FOLLOW_SPEED = MALLET_SPEED * 1.7   # tope con que el mazo sigue la posición recibida
FRICTION = 0.9965               # por paso
E_WALL, E_MALLET = 0.88, 0.95
SUB = 4                         # subpasos de física por paso
TICK = 1 / 60
PAUSE_START, PAUSE_GOAL = 60, 75
HOME = ((W / 2, H - 70), (W / 2, 70))


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def zone(p, x, y):
    """Acota una posición del mazo a la mitad de su dueño."""
    x = clamp(x, MR, W - MR)
    if p == 0:
        y = clamp(y, H / 2 + MR, H - MR)
    else:
        y = clamp(y, MR, H / 2 - MR)
    return x, y


class Logic(GameLogic):
    flip_p1 = True
    interpolate = True

    def __init__(self, options, seed, starter):
        super().__init__(options, seed, starter)
        self.target = options["goals"]
        self.max_speed = options["speed"]
        self.goal_w = options["goal"]
        self.tick = 0
        self.score = [0, 0]
        self.mallets = [list(HOME[0]), list(HOME[1])]
        self.targets = [list(HOME[0]), list(HOME[1])]
        self.mvel = [(0.0, 0.0), (0.0, 0.0)]
        self.puck = None                # [x, y, vx, vy] o None durante la pausa
        self.serve = starter
        self.pause = PAUSE_START
        self.last_hit = [-99, -99]
        self.events = []

    # --- interfaz del motor de tiempo real

    def local_state(self, p):
        return tuple(self.targets[p])

    def local_move(self, p, s, keys):
        dx = ("Right" in keys) - ("Left" in keys)
        dy = ("Down" in keys) - ("Up" in keys)
        if dx and dy:
            dx, dy = dx * 0.7071, dy * 0.7071
        x, y = zone(p, s[0] + dx * MALLET_SPEED * TICK, s[1] + dy * MALLET_SPEED * TICK)
        return round(x, 1), round(y, 1)

    def apply_local(self, p, s):
        if isinstance(s, (list, tuple)) and len(s) == 2 and all(is_num(v) for v in s):
            self.targets[p] = list(zone(p, float(s[0]), float(s[1])))

    def press(self, p, key):
        pass

    def positions(self):
        pos = {f"m{p}": tuple(self.mallets[p]) for p in (0, 1)}
        if self.puck is not None:
            pos["k"] = (self.puck[0], self.puck[1])
        return pos

    def event_log(self, ev):
        if len(ev) == 3 and ev[0] == "goal" and ev[1] in (0, 1):
            return ev[1], "gol tuyo", "gol de {}"
        return None

    def points(self):
        return self.score

    def info(self):
        return "" if self.over else f"a {self.target} goles"

    # --- simulación (solo en el anfitrión)

    def step(self):
        if self.over:
            return
        self.tick += 1
        # Los mazos siguen su objetivo con velocidad máxima.
        moves = []
        for p in (0, 1):
            mx, my = self.mallets[p]
            tx, ty = self.targets[p]
            dx, dy = tx - mx, ty - my
            dist = math.hypot(dx, dy)
            cap = FOLLOW_SPEED * TICK
            if dist > cap:
                dx, dy = dx / dist * cap, dy / dist * cap
            moves.append((dx, dy))
            self.mvel[p] = (dx / TICK, dy / TICK)
        if self.pause:
            for p in (0, 1):
                self.mallets[p][0] += moves[p][0]
                self.mallets[p][1] += moves[p][1]
            self.pause -= 1
            if not self.pause:
                self._serve()
            return
        for _ in range(SUB):
            for p in (0, 1):
                self.mallets[p][0] += moves[p][0] / SUB
                self.mallets[p][1] += moves[p][1] / SUB
            if self._substep():
                return
        pk = self.puck
        pk[2] *= FRICTION
        pk[3] *= FRICTION
        sp = math.hypot(pk[2], pk[3])
        if sp > self.max_speed:
            pk[2], pk[3] = pk[2] / sp * self.max_speed, pk[3] / sp * self.max_speed

    def _serve(self):
        y = H * 0.72 if self.serve == 0 else H * 0.28
        self.puck = [W / 2, y, 0.0, 0.0]
        for p in (0, 1):                      # que el disco no aparezca encima de un mazo
            mx, my = self.mallets[p]
            d = math.hypot(mx - W / 2, my - y)
            if d < MR + PR + 2:
                self.mallets[p][0] = clamp(W / 2 + (MR + PR + 4) * (1 if mx >= W / 2 else -1),
                                           MR, W - MR)

    def _substep(self):
        pk = self.puck
        dt = TICK / SUB
        pk[0] += pk[2] * dt
        pk[1] += pk[3] * dt
        half = self.goal_w / 2
        in_mouth = abs(pk[0] - W / 2) < half
        # Paredes laterales.
        if pk[0] < PR:
            pk[0], pk[2] = PR, abs(pk[2]) * E_WALL
            self._wall(pk[0], pk[1])
        elif pk[0] > W - PR:
            pk[0], pk[2] = W - PR, -abs(pk[2]) * E_WALL
            self._wall(pk[0], pk[1])
        # Fondos: rebota salvo en la boca del arco.
        if not in_mouth:
            if pk[1] < PR:
                pk[1], pk[3] = PR, abs(pk[3]) * E_WALL
                self._wall(pk[0], pk[1])
            elif pk[1] > H - PR:
                pk[1], pk[3] = H - PR, -abs(pk[3]) * E_WALL
                self._wall(pk[0], pk[1])
        # Postes del arco: puntos donde termina la pared.
        for px in (W / 2 - half, W / 2 + half):
            for py in (0, H):
                dx, dy = pk[0] - px, pk[1] - py
                d = math.hypot(dx, dy)
                if 0 < d < PR:
                    nx, ny = dx / d, dy / d
                    pk[0], pk[1] = px + nx * PR, py + ny * PR
                    vn = pk[2] * nx + pk[3] * ny
                    if vn < 0:
                        pk[2] -= (1 + E_WALL) * vn * nx
                        pk[3] -= (1 + E_WALL) * vn * ny
        # Mazos.
        for p in (0, 1):
            mx, my = self.mallets[p]
            dx, dy = pk[0] - mx, pk[1] - my
            d = math.hypot(dx, dy)
            if d >= MR + PR:
                continue
            if d == 0:
                dx, dy, d = 0.0, (-1.0 if p == 0 else 1.0), 1.0
            nx, ny = dx / d, dy / d
            pk[0], pk[1] = mx + nx * (MR + PR), my + ny * (MR + PR)
            vx, vy = self.mvel[p]
            vn = (pk[2] - vx) * nx + (pk[3] - vy) * ny
            if vn < 0:
                pk[2] -= (1 + E_MALLET) * vn * nx
                pk[3] -= (1 + E_MALLET) * vn * ny
                if -vn > 80 and self.tick - self.last_hit[p] > 6:
                    self.last_hit[p] = self.tick
                    self.events.append(["hit", round(pk[0]), round(pk[1]), p,
                                        min(1.0, round(-vn / 900, 2))])
        # Si un mazo lo aprieta contra una pared, lo vuelve a meter en la mesa.
        pk[0] = clamp(pk[0], PR, W - PR)
        if not in_mouth:
            pk[1] = clamp(pk[1], PR, H - PR)
        # Gol: el disco cruzó entero la línea de fondo por la boca del arco.
        if pk[1] < -PR:
            return self._goal(0, pk[0])
        if pk[1] > H + PR:
            return self._goal(1, pk[0])
        return False

    def _wall(self, x, y):
        sp = math.hypot(self.puck[2], self.puck[3])
        if sp > 260:
            self.events.append(["wall", round(x), round(y), min(1.0, round(sp / 900, 2))])

    def _goal(self, scorer, x):
        self.score[scorer] += 1
        self.events.append(["goal", scorer, round(clamp(x, 0, W))])
        self.puck = None
        self.serve = 1 - scorer               # saca el que recibió el gol
        if self.score[scorer] >= self.target:
            self.over, self.winner = True, scorer
        else:
            self.pause = PAUSE_GOAL
        return True

    # --- red

    def snapshot(self, events=()):
        return {
            "k": self.tick,
            "pk": None if self.puck is None else [round(v, 1) for v in self.puck],
            "m": [[round(v, 1) for v in self.mallets[p]] for p in (0, 1)],
            "sc": list(self.score), "ps": self.pause,
            "o": int(self.over), "wn": self.winner, "ev": list(events),
        }

    def load(self, s):
        try:
            pk = s["pk"]
            if pk is not None:
                pk = [float(v) for v in pk[:4]]
                if len(pk) != 4 or not all(math.isfinite(v) for v in pk):
                    raise ValueError("disco")
            mallets = [[float(v) for v in m[:2]] for m in s["m"][:2]]
            score = [int(v) for v in s["sc"][:2]]
            if len(mallets) != 2 or any(len(m) != 2 for m in mallets) or len(score) != 2:
                raise ValueError("tamaños")
            if not all(math.isfinite(v) for m in mallets for v in m):
                raise ValueError("mazos")
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            raise ValueError(f"estado inválido: {exc}") from None
        self.puck = pk
        self.mallets = mallets
        self.score = score
        self.pause = int(s.get("ps", 0))
        self.tick = int(s.get("k", self.tick))
        self.over = bool(s.get("o"))
        self.winner = s.get("wn") if s.get("wn") in (0, 1) else None


# ---------------------------------------------------------------------- vista

PUCK = "#e8f4ff"


class View(GameView):
    ambient = 0
    hint = "flechas: mover el mazo"

    def __init__(self, parent, logic, me, on_move, width, height):
        self.s = min(width / W, height / H)
        self.flip = me == 1
        super().__init__(parent, logic, me, on_move, int(W * self.s) + 2, int(H * self.s) + 2)
        self.canvas.configure(cursor="")
        self._build()

    def tx(self, x, y):
        if self.flip:
            x, y = W - x, H - y
        return x * self.s + 1, y * self.s + 1

    def _build(self):
        c, s, lg = self.canvas, self.s, self.logic
        half = lg.goal_w / 2
        # Bordes: laterales y tramos de fondo a cada lado de los arcos.
        walls = [(0, 0, 0, H), (W, 0, W, H),
                 (0, 0, W / 2 - half, 0), (W / 2 + half, 0, W, 0),
                 (0, H, W / 2 - half, H), (W / 2 + half, H, W, H)]
        glow_lines(c, [(*self.tx(a, b), *self.tx(x, y)) for a, b, x, y in walls], GRID, 2, 0.55,
                   "static")
        # Arcos en el color de quien los defiende.
        for p, y in ((0, H), (1, 0)):
            glow_lines(c, [(*self.tx(W / 2 - half, y), *self.tx(W / 2 + half, y))],
                       P_COLOR[p], 2.5, 0.95, "static")
        faint = mix(BG, GRID, 0.14)
        c.create_line(*self.tx(0, H / 2), *self.tx(W, H / 2), fill=faint, width=1.5, tags="static")
        r = 46 * s
        cx, cy = self.tx(W / 2, H / 2)
        c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=faint, width=1.5, tags="static")
        for p, y in ((0, H), (1, 0)):              # áreas frente a cada arco
            gx, gy = self.tx(W / 2, y)
            rr = (half + 22) * s
            start = 180 if gy < cy else 0         # el semicírculo mira hacia la mesa
            c.create_arc(gx - rr, gy - rr, gx + rr, gy + rr, start=start, extent=180,
                         style="arc", outline=mix(BG, P_COLOR[p], 0.22), width=1.5, tags="static")
        self.mallet_items = []
        for p in (0, 1):
            color = P_COLOR[p]
            rings = []
            for col, k in ((mix(BG, color, 0.1), 1.45), (mix(BG, color, 0.3), 1.18),
                           (color, 1.0), (mix(BG, color, 0.35), 0.62),
                           (mix(color, "#ffffff", 0.6), 0.34)):
                rings.append((c.create_oval(0, 0, 0, 0, fill=col, outline=""), MR * s * k))
            self.mallet_items.append(rings)
        self.puck_items = [(c.create_oval(0, 0, 0, 0, fill=col, outline=""), PR * s * k)
                           for col, k in ((mix(BG, PUCK, 0.08), 1.9), (mix(BG, PUCK, 0.25), 1.35),
                                          (mix(BG, PUCK, 0.9), 1.0), (mix(PUCK, BG, 0.25), 0.55))]

    def _place(self, items, x, y):
        cx, cy = self.tx(x, y)
        for item, r in items:
            self.canvas.coords(item, cx - r, cy - r, cx + r, cy + r)

    def draw(self, pos, local):
        lg = self.logic
        for p in (0, 1):
            x, y = pos.get(f"m{p}", lg.mallets[p])
            if p == self.me and local is not None:
                x, y = local
            self._place(self.mallet_items[p], x, y)
        if "k" in pos:
            self._place(self.puck_items, *pos["k"])
            for item, _ in self.puck_items:
                self.canvas.itemconfigure(item, state="normal")
        else:
            for item, _ in self.puck_items:
                self.canvas.itemconfigure(item, state="hidden")

    def effects(self, events):
        for ev in events:
            try:
                kind = ev[0]
                if kind == "hit":
                    _, x, y, p, k = ev
                    sound.play("hit_hard" if k > 0.45 else "hit_soft", 0.6 + 0.5 * min(1, k))
                    cx, cy = self.tx(x, y)
                    self.fx.ripple(cx, cy, P_COLOR[p], PR * self.s, (PR + 18 + 30 * k) * self.s,
                                   dur=0.35)
                    if k > 0.45:
                        self.fx.burst([(cx, cy)], P_COLOR[p], count=int(8 + 14 * k),
                                      speed=(30, 120), spread=0.02, life=(0.2, 0.5))
                elif kind == "wall":
                    _, x, y, k = ev
                    sound.play("wall", 0.4 + 0.6 * min(1, k))
                    self.fx.burst([self.tx(x, y)], PUCK, count=int(4 + 8 * k), speed=(20, 80),
                                  spread=0.02, life=(0.15, 0.4))
                elif kind == "goal":
                    _, scorer, x = ev
                    sound.play("goal")
                    edge = 0 if scorer == 0 else H
                    cx, cy = self.tx(x, edge)
                    self.fx.ripple(cx, cy, P_COLOR[scorer], 6, 130 * self.s, dur=0.9)
                    self.fx.burst([(cx, cy)], P_COLOR[scorer], count=55, speed=(40, 170))
                    self._float_text("¡gol!", P_COLOR[scorer])
            except (TypeError, ValueError, IndexError):
                continue

    def _float_text(self, text, color):
        born = time.monotonic()
        x, y = self.tx(W / 2, H / 2)
        font = (UI, max(12, int(18 * self.s)), "bold")

        def anim(c, now):
            t = (now - born) / 1.1
            if t >= 1:
                return False
            c.create_text(x, y - 22 * t, text=text, fill=mix(color, BG, t * t), font=font,
                          tags="fx")
            return True

        self.fx.animate(anim)


SPEC = GameSpec(
    id="hockey",
    name="hockey de aire",
    blurb="tiempo real: mové el mazo con las flechas y metela en el arco rival",
    logic=Logic,
    view=View,
    realtime=True,
    options=[
        Option("goals", "goles para ganar", [("5", 5), ("7", 7), ("10", 10)], default=1),
        Option("speed", "velocidad del disco", [("normal", 650), ("rápida", 850)]),
        Option("goal", "arco", [("normal", 96), ("ancho", 128)]),
    ],
)
