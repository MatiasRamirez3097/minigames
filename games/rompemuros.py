"""Rompemuros: rompebloques 1v1 en tiempo real.

Cada jugador defiende su borde con una paleta y, detrás, un muro de ladrillos.
Si una bola atraviesa un hueco del muro y toca tu borde, es gol del rival.
En el centro hay ladrillos que hacen de obstáculo; algunos dan mejoras a quien
tocó la bola por última vez. Gana el primero en llegar a la cantidad de goles.

Coordenadas lógicas: cancha de W×H; el jugador 0 defiende abajo (y = H) y el
jugador 1 arriba (y = 0). La vista del jugador 1 se dibuja girada 180° para
que cada uno se vea siempre abajo.

Red: el anfitrión simula (step) y manda fotos del estado (snapshot); el
invitado las carga (load) y solo controla su paleta. La disposición de los
ladrillos sale de la semilla, así que no hace falta enviarla.
"""

import math
import random
import time

from core.sound import sound
from core.fx import glow_lines, mix
from core.theme import BG, DIM, GRID, P_COLOR, UI
from games.base import GameLogic, GameSpec, GameView, Option

W, H = 400, 520
R = 5                         # radio de la bola
TICK = 1 / 60
PAD_T = 8                     # grosor de la paleta
PAD_Y = (H - 46, 38)          # borde superior de cada paleta
PAD_W, PAD_W_LONG = 72, 112
PAD_SPEED = 430
WALL_Y = (H - 16, 8)
WALL_H = 8
WALL_N = 10
ROWS, COLS = 6, 10
LONG_TICKS = 10 * 60
AUTO_LAUNCH = 3 * 60
PAUSE_START = int(0.8 * 60)
PAUSE_GOAL = int(1.2 * 60)
MAX_BALLS = 6
POWERS = ("larga", "extra", "reparar", "rapida")
POWER_NAME = {"larga": "paleta larga", "extra": "bola extra",
              "reparar": "muro reparado", "rapida": "tiro rápido"}


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


class Ball:
    __slots__ = ("id", "x", "y", "vx", "vy", "owner", "held", "held_t")

    def __init__(self, id, owner):
        self.id, self.owner = id, owner
        self.x = self.y = self.vx = self.vy = 0.0
        self.held, self.held_t = True, 0


def bounce(ball, rx, ry, rw, rh):
    """Choque bola-rectángulo. Rebota alejándose del rectángulo; True si hubo contacto."""
    cx = clamp(ball.x, rx, rx + rw)
    cy = clamp(ball.y, ry, ry + rh)
    dx, dy = ball.x - cx, ball.y - cy
    if dx * dx + dy * dy > R * R:
        return False
    if dx == 0 and dy == 0:            # el centro quedó adentro: volver por donde vino
        if abs(ball.vy) >= abs(ball.vx):
            ball.vy = -ball.vy
        else:
            ball.vx = -ball.vx
        return True
    if abs(dx) > abs(dy):
        ball.vx = math.copysign(abs(ball.vx), dx)
        ball.x = cx + math.copysign(R, dx)
    else:
        ball.vy = math.copysign(abs(ball.vy), dy)
        ball.y = cy + math.copysign(R, dy)
    return True


class Logic(GameLogic):
    flip_p1 = True          # cada uno se ve abajo
    interpolate = True

    def __init__(self, options, seed, starter):
        super().__init__(options, seed, starter)
        self.target = options["goals"]
        self.base = options["speed"]
        self.powers_on = options["powers"]
        self.rng = random.Random(seed ^ 0x5F3759DF)
        self.tick = 0
        self.goals = [0, 0]
        self.pad_x = [W / 2, W / 2]
        self.pad_w = [PAD_W, PAD_W]
        self.long_until = [0, 0]
        self.fast_next = [False, False]
        self.wall_rects = [[(i * 40 + 1.5, WALL_Y[p], 37, WALL_H) for i in range(WALL_N)]
                           for p in (0, 1)]
        self.walls = [[True] * WALL_N for _ in (0, 1)]
        self.bricks = []          # (x, y, w, h, mejora|None, fila)
        self.alive = []
        self._build(random.Random(seed))
        self.balls = []
        self.next_id = 1
        self.pause = PAUSE_START
        self.events = []

    def _build(self, rng):
        """Ladrillos del centro: la mitad de arriba al azar y la de abajo girada 180°,
        así los dos lados son idénticos y nadie tiene ventaja."""
        top = H / 2 - ROWS / 2 * 22
        cells = {}
        for r in range(ROWS // 2):
            for c in range(COLS):
                if rng.random() < 0.78:
                    power = None
                    if self.powers_on and rng.random() < 0.18:
                        power = rng.choice(POWERS)
                    cells[(r, c)] = power
                    cells[(ROWS - 1 - r, COLS - 1 - c)] = power
        for (r, c), power in sorted(cells.items()):
            self.bricks.append((c * 40 + 2, top + r * 22 + 4, 36, 14, power, r))
            self.alive.append(True)

    # --- paletas (cada lado mueve la suya; el anfitrión además recibe la del invitado)

    def clamp_pad(self, p, x):
        half = self.pad_w[p] / 2
        return clamp(x, half, W - half)

    def move_paddle(self, p, direction, dt=TICK):
        self.pad_x[p] = self.clamp_pad(p, self.pad_x[p] + direction * PAD_SPEED * dt)

    def paddle_after(self, p, x, direction, dt=TICK):
        """Dónde queda una paleta en x tras moverse: lo usa el invitado para la suya."""
        return self.clamp_pad(p, x + direction * PAD_SPEED * dt)

    def held_pos(self, p, x):
        """Posición de una bola sostenida por la paleta p ubicada en x."""
        return x, (PAD_Y[0] - R - 1 if p == 0 else PAD_Y[1] + PAD_T + R + 1)

    # --- interfaz del motor de tiempo real (hub/realtime.py)

    def local_state(self, p):
        return self.pad_x[p]

    def local_move(self, p, x, keys):
        return self.paddle_after(p, x, ("Right" in keys) - ("Left" in keys))

    def apply_local(self, p, x):
        self.set_paddle(p, x)

    def press(self, p, key):
        if key == ("Up" if p == 0 else "Down"):     # hacia el rival: lanzar
            self.launch(p)

    def positions(self):
        pos = {f"b{b.id}": (b.x, b.y, b.owner, b.held) for b in self.balls}
        for p in (0, 1):
            pos[f"p{p}"] = (self.pad_x[p], self.pad_w[p])
        return pos

    def event_log(self, ev):
        if len(ev) == 3 and ev[0] == "goal" and ev[1] in (0, 1):
            return ev[1], "gol tuyo", "gol de {}"
        return None

    def set_paddle(self, p, x):
        if is_num(x):
            self.pad_x[p] = self.clamp_pad(p, float(x))

    def launch(self, p):
        for ball in self.balls:
            if ball.held and ball.owner == p:
                self._fire(ball, p)
                return True
        return False

    def _fire(self, ball, p):
        ang = self.rng.uniform(-0.35, 0.35)
        direction = -1 if p == 0 else 1
        ball.vx = math.sin(ang) * self.base
        ball.vy = direction * math.cos(ang) * self.base
        ball.held = False

    def _hold_pos(self, ball):
        o = ball.owner
        ball.x = self.pad_x[o]
        ball.y = PAD_Y[0] - R - 1 if o == 0 else PAD_Y[1] + PAD_T + R + 1

    def _spawn(self, p, held=True):
        ball = Ball(self.next_id, p)
        self.next_id += 1
        self._hold_pos(ball)
        self.balls.append(ball)
        if not held:
            self._fire(ball, p)
        return ball

    # --- simulación (solo en el anfitrión)

    def step(self):
        if self.over:
            return
        self.tick += 1
        for p in (0, 1):
            if self.long_until[p] and self.tick >= self.long_until[p]:
                self.long_until[p] = 0
                self.pad_w[p] = PAD_W
                self.pad_x[p] = self.clamp_pad(p, self.pad_x[p])
        if self.pause:
            self.pause -= 1
            if not self.pause:
                for p in (0, 1):
                    self._spawn(p)
            return
        for ball in list(self.balls):
            if ball.held:
                self._hold_pos(ball)
                ball.held_t += 1
                if ball.held_t >= AUTO_LAUNCH:
                    self._fire(ball, ball.owner)
                continue
            for _ in range(2):
                if self._advance(ball, TICK / 2):
                    return          # hubo gol: las bolas se reinician

    def _advance(self, ball, dt):
        ball.x += ball.vx * dt
        ball.y += ball.vy * dt
        if ball.x < R:
            ball.x, ball.vx = R, abs(ball.vx)
        elif ball.x > W - R:
            ball.x, ball.vx = W - R, -abs(ball.vx)

        for p in (0, 1):
            toward = ball.vy > 0 if p == 0 else ball.vy < 0
            if toward and self._touches_paddle(ball, p):
                self._paddle_hit(ball, p)
                return False

        for i, (x, y, w, h, power, _row) in enumerate(self.bricks):
            if self.alive[i] and bounce(ball, x, y, w, h):
                self.alive[i] = False
                self.events.append(["brick", round(x + w / 2), round(y + h / 2), ball.owner])
                if power:
                    self._power(ball.owner, power)
                return False

        for p in (0, 1):
            for i, (x, y, w, h) in enumerate(self.wall_rects[p]):
                if self.walls[p][i] and bounce(ball, x, y, w, h):
                    self.walls[p][i] = False
                    self.events.append(["wall", round(x + w / 2), round(y + h / 2), p])
                    return False

        if ball.y < -R:
            return self._goal(0, ball.x)
        if ball.y > H + R:
            return self._goal(1, ball.x)
        return False

    def _touches_paddle(self, ball, p):
        x0 = self.pad_x[p] - self.pad_w[p] / 2
        cx = clamp(ball.x, x0, x0 + self.pad_w[p])
        cy = clamp(ball.y, PAD_Y[p], PAD_Y[p] + PAD_T)
        return (ball.x - cx) ** 2 + (ball.y - cy) ** 2 <= R * R

    def _paddle_hit(self, ball, p):
        # El ángulo depende de dónde pega: en el centro sale derecha, en la punta, abierta.
        off = clamp((ball.x - self.pad_x[p]) / (self.pad_w[p] / 2), -1, 1)
        ang = off * 1.05
        speed = math.hypot(ball.vx, ball.vy)
        speed = clamp(speed * 1.03, self.base, self.base * 1.5)
        if self.fast_next[p]:
            self.fast_next[p] = False
            speed = min(speed * 1.4, self.base * 1.9)
        direction = -1 if p == 0 else 1
        ball.vx = math.sin(ang) * speed
        ball.vy = direction * math.cos(ang) * speed
        ball.y = PAD_Y[0] - R if p == 0 else PAD_Y[1] + PAD_T + R
        ball.owner = p
        self.events.append(["hit", round(ball.x), round(ball.y), p])

    def _power(self, p, kind):
        if kind == "larga":
            self.pad_w[p] = PAD_W_LONG
            self.long_until[p] = self.tick + LONG_TICKS
            self.pad_x[p] = self.clamp_pad(p, self.pad_x[p])
        elif kind == "extra":
            if len(self.balls) < MAX_BALLS:
                self._spawn(p, held=False)
        elif kind == "reparar":
            broken = [i for i, ok in enumerate(self.walls[p]) if not ok]
            if broken:
                i = min(broken, key=lambda k: abs(k - (WALL_N - 1) / 2))
                self.walls[p][i] = True
        elif kind == "rapida":
            self.fast_next[p] = True
        self.events.append(["pow", kind, p])

    def _goal(self, scorer, x):
        self.goals[scorer] += 1
        self.events.append(["goal", scorer, round(x)])
        self.balls.clear()
        self.fast_next = [False, False]
        if self.goals[scorer] >= self.target:
            self.over, self.winner = True, scorer
        else:
            self.pause = PAUSE_GOAL
        return True

    # --- red

    def snapshot(self, events=()):
        return {
            "k": self.tick,
            "b": [[b.id, round(b.x, 1), round(b.y, 1), round(b.vx, 1), round(b.vy, 1),
                   b.owner, int(b.held)] for b in self.balls],
            "p": [[round(self.pad_x[p], 1), self.pad_w[p]] for p in (0, 1)],
            "c": "".join("1" if a else "0" for a in self.alive),
            "w": ["".join("1" if a else "0" for a in self.walls[p]) for p in (0, 1)],
            "g": list(self.goals),
            "ps": self.pause,
            "o": int(self.over),
            "wn": self.winner,
            "ev": list(events),
        }

    def load(self, s):
        """Carga una foto del anfitrión (en el invitado). Lanza ValueError si es inválida."""
        try:
            balls = []
            for bid, x, y, vx, vy, owner, held in s["b"][:MAX_BALLS * 2]:
                b = Ball(int(bid), 1 if owner == 1 else 0)
                b.x, b.y, b.vx, b.vy = float(x), float(y), float(vx), float(vy)
                b.held = bool(held)
                balls.append(b)
            pads = [(float(x), float(w)) for x, w in s["p"][:2]]
            alive, walls = str(s["c"]), [str(v) for v in s["w"][:2]]
            goals = [int(v) for v in s["g"][:2]]
            if len(alive) != len(self.alive) or len(pads) != 2 or len(walls) != 2 \
                    or any(len(v) != WALL_N for v in walls) or len(goals) != 2:
                raise ValueError("tamaños")
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"estado inválido: {exc}") from None
        self.tick = int(s.get("k", self.tick))
        self.balls = balls
        for p in (0, 1):
            self.pad_x[p], self.pad_w[p] = pads[p]
            self.walls[p] = [ch == "1" for ch in walls[p]]
        self.alive = [ch == "1" for ch in alive]
        self.goals = goals
        self.pause = int(s.get("ps", 0))
        self.over = bool(s.get("o"))
        self.winner = s.get("wn") if s.get("wn") in (0, 1) else None

    def points(self):
        return self.goals

    def info(self):
        return "" if self.over else f"a {self.target} goles"


# ---------------------------------------------------------------------- vista

ROW_COLORS = ("#9fdcff", "#b9c6ff", "#d6b8ff")


class View(GameView):
    ambient = 0
    hint = "← → mover   ·   ↑ lanzar"

    def __init__(self, parent, logic, me, on_move, width, height):
        self.s = min(width / W, height / H)
        self.flip = me == 1
        self.brick_items = {}
        self.wall_items = {}
        self.ball_items = {}        # id -> (ítems, color)
        self.pad_items = []
        super().__init__(parent, logic, me, on_move, int(W * self.s) + 2, int(H * self.s) + 2)
        self.canvas.configure(cursor="")
        self._build()

    # --- coordenadas: el jugador 1 ve la cancha girada 180°

    def tx(self, x, y):
        if self.flip:
            x, y = W - x, H - y
        return x * self.s + 1, y * self.s + 1

    def trect(self, x, y, w, h):
        x0, y0 = self.tx(x, y)
        x1, y1 = self.tx(x + w, y + h)
        return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)

    def _build(self):
        c = self.canvas
        lg = self.logic
        # Bordes laterales con brillo; arriba y abajo son los arcos de cada uno.
        left = (*self.tx(0, 0), *self.tx(0, H))
        right = (*self.tx(W, 0), *self.tx(W, H))
        glow_lines(c, [left, right], GRID, 2, 0.5, "static")
        for p in (0, 1):
            y = H - 1 if p == 0 else 1
            c.create_line(*self.tx(0, y), *self.tx(W, y), fill=mix(BG, P_COLOR[p], 0.45),
                          dash=(3, 5), tags="static")
        mid = H / 2
        c.create_line(*self.tx(8, mid), *self.tx(W - 8, mid), fill=mix(BG, GRID, 0.08),
                      dash=(2, 8), tags="static")
        for i in range(len(lg.bricks)):
            if lg.alive[i]:
                self._draw_brick(i)
        for p in (0, 1):
            for i in range(WALL_N):
                if lg.walls[p][i]:
                    self._draw_wall(p, i)
        for p in (0, 1):
            color = P_COLOR[p]
            items = []
            for col, extra in ((mix(BG, color, 0.12), 12), (mix(BG, color, 0.35), 5),
                               (color, 0), (mix(color, "#ffffff", 0.55), -4)):
                width = max(1.5, PAD_T * self.s + extra)
                items.append(c.create_line(0, 0, 0, 0, fill=col, width=width, capstyle="round"))
            self.pad_items.append(items)

    def _draw_brick(self, i):
        c = self.canvas
        x, y, w, h, power, row = self.logic.bricks[i]
        color = ROW_COLORS[min(row, ROWS - 1 - row)]
        box = self.trect(x, y, w, h)
        items = [c.create_rectangle(*box, fill=mix(BG, color, 0.2), outline=mix(BG, color, 0.7),
                                    tags="static")]
        if power:
            cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
            r = h * self.s * 0.22
            items.append(c.create_oval(cx - r * 1.8, cy - r * 1.8, cx + r * 1.8, cy + r * 1.8,
                                       fill=mix(BG, "#ffffff", 0.18), outline="", tags="static"))
            items.append(c.create_oval(cx - r, cy - r, cx + r, cy + r, fill="#ffffff",
                                       outline="", tags="static"))
        self.brick_items[i] = items

    def _draw_wall(self, p, i):
        x, y, w, h = self.logic.wall_rects[p][i]
        color = P_COLOR[p]
        self.wall_items[(p, i)] = [self.canvas.create_rectangle(
            *self.trect(x, y, w, h), fill=mix(BG, color, 0.3), outline=mix(BG, color, 0.8),
            tags="static")]

    def _sync_blocks(self):
        lg, c = self.logic, self.canvas
        for i, ok in enumerate(lg.alive):
            if ok and i not in self.brick_items:
                self._draw_brick(i)
            elif not ok and i in self.brick_items:
                for item in self.brick_items.pop(i):
                    c.delete(item)
        for p in (0, 1):
            for i, ok in enumerate(lg.walls[p]):
                key = (p, i)
                if ok and key not in self.wall_items:
                    self._draw_wall(p, i)
                elif not ok and key in self.wall_items:
                    for item in self.wall_items.pop(key):
                        c.delete(item)

    def draw(self, pos, local):
        """pos: posiciones de Logic.positions(); local: x de la paleta propia."""
        c = self.canvas
        self._sync_blocks()
        lg = self.logic
        pads = [pos.get(f"p{p}", (lg.pad_x[p], lg.pad_w[p])) for p in (0, 1)]
        if self.me in (0, 1) and local is not None:
            pads[self.me] = (local, pads[self.me][1])
        balls = []
        for key, value in pos.items():
            if key[0] != "b":
                continue
            x, y, owner, held = value
            if held and owner == self.me and local is not None:
                x, y = lg.held_pos(owner, local)   # la bola acompaña la paleta propia
            balls.append((int(key[1:]), x, y, owner))
        for p, (x, w) in enumerate(pads):
            y = PAD_Y[p] + PAD_T / 2
            a, b = self.tx(x - w / 2 + PAD_T / 2, y), self.tx(x + w / 2 - PAD_T / 2, y)
            for item in self.pad_items[p]:
                c.coords(item, *a, *b)
        seen = set()
        for bid, x, y, owner in balls:
            seen.add(bid)
            entry = self.ball_items.get(bid)
            color = P_COLOR[owner]
            if entry is None or entry[1] != color:
                if entry:
                    for item in entry[0]:
                        c.delete(item)
                entry = ([c.create_oval(0, 0, 0, 0, fill=col, outline="")
                          for col in (mix(BG, color, 0.12), mix(BG, color, 0.4),
                                      mix(color, "#ffffff", 0.55))], color)
                self.ball_items[bid] = entry
            cx, cy = self.tx(x, y)
            for item, k in zip(entry[0], (2.8, 1.7, 1.0)):
                r = R * self.s * k
                c.coords(item, cx - r, cy - r, cx + r, cy + r)
        for bid in list(self.ball_items):
            if bid not in seen:
                for item in self.ball_items.pop(bid)[0]:
                    c.delete(item)

    def effects(self, events):
        """Efectos visuales de los eventos de la simulación."""
        for ev in events:
            try:
                kind = ev[0]
                if kind == "brick":
                    _, x, y, owner = ev
                    sound.play("brick")
                    self.fx.burst([self.tx(x, y)], P_COLOR[owner], count=10, speed=(20, 80),
                                  spread=0.02, life=(0.25, 0.6))
                elif kind == "wall":
                    _, x, y, p = ev
                    sound.play("brick")
                    cx, cy = self.tx(x, y)
                    self.fx.burst([(cx, cy)], P_COLOR[p], count=14, speed=(30, 100),
                                  spread=0.02, life=(0.3, 0.7))
                    self.fx.ripple(cx, cy, P_COLOR[p], 4, 26 * self.s, dur=0.4)
                elif kind == "hit":
                    _, x, y, p = ev
                    sound.play("hit_soft")
                    self.fx.ripple(*self.tx(x, y), P_COLOR[p], 3, 18 * self.s, dur=0.35)
                elif kind == "goal":
                    _, scorer, x = ev
                    sound.play("goal")
                    edge = 0 if scorer == 0 else H
                    cx, cy = self.tx(x, edge)
                    self.fx.ripple(cx, cy, P_COLOR[scorer], 6, 120 * self.s, dur=0.9)
                    self.fx.burst([(cx, cy)], P_COLOR[scorer], count=50, speed=(40, 160))
                    self._float_text("¡gol!", P_COLOR[scorer], *self.tx(W / 2, H / 2))
                elif kind == "pow":
                    _, power, p = ev
                    sound.play("powerup")
                    x = self.logic.pad_x[p]
                    y = PAD_Y[p] - 18 if p == 0 else PAD_Y[p] + 26
                    self._float_text(POWER_NAME.get(power, power), P_COLOR[p], *self.tx(x, y))
            except (TypeError, ValueError, IndexError, KeyError):
                continue

    def _float_text(self, text, color, x, y):
        born = time.monotonic()
        font = (UI, max(9, int(13 * self.s)), "bold")

        def anim(c, now):
            t = (now - born) / 1.1
            if t >= 1:
                return False
            c.create_text(x, y - 22 * t, text=text, fill=mix(color, BG, t * t), font=font,
                          tags="fx")
            return True

        self.fx.animate(anim)


SPEC = GameSpec(
    id="rompemuros",
    name="rompemuros",
    blurb="tiempo real: defendé tu muro y meté la bola en el arco rival",
    logic=Logic,
    view=View,
    realtime=True,
    options=[
        Option("goals", "goles para ganar", [("3", 3), ("5", 5), ("7", 7)]),
        Option("speed", "velocidad", [("normal", 300), ("rápida", 380)]),
        Option("powers", "mejoras", [("sí", True), ("no", False)]),
    ],
)
