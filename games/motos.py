"""Motos de luz: cada moto avanza sola y deja una estela; pierde quien choca.

La cancha es una grilla. Con las flechas girás 90° (no se puede volver hacia
atrás); si apretás dos flechas muy seguidas se aplican en orden, una por
casillero. Quien choca contra una pared o cualquier estela le da el punto al otro; si
chocan los dos en el mismo paso, la ronda no da puntos. La velocidad sube durante la ronda.

Red: el anfitrión simula; en cada foto manda solo los casilleros nuevos de cada
estela, y el invitado las va armando.
"""

import math
import time
from collections import deque

from core.sound import sound
from core.fx import glow_dot, mix
from core.theme import BG, DIM, GRID, P_COLOR, UI
from games.base import GameLogic, GameSpec, GameView, Option

DIRS = {"Left": (-1, 0), "Right": (1, 0), "Up": (0, -1), "Down": (0, 1)}
READY_TICKS = 90            # cuenta regresiva antes de cada ronda (3 · 2 · 1)
END_TICKS = 100             # pausa después de un choque
RAMP_TICKS = 30 * 60        # la velocidad llega al máximo a los 30 s de ronda
MAX_QUEUE = 3


class Logic(GameLogic):
    flip_p1 = False         # los dos ven la misma cancha: cian a la izquierda, rosa a la derecha
    interpolate = False

    def __init__(self, options, seed, starter):
        super().__init__(options, seed, starter)
        self.target = options["rounds"]
        self.w, self.h = options["size"]
        self.v0, self.v1 = options["speed"]
        self.score = [0, 0]
        self.round = 0
        self.tick = 0
        self.events = []
        self.synced = [0, 0]
        self._new_round()

    # --- rondas

    def _new_round(self):
        self.round += 1
        w, h = self.w, self.h
        self.grid = bytearray(w * h)
        self.heads = [[w // 4, h // 2], [w - 1 - w // 4, h // 2]]
        self.dirs = [(1, 0), (-1, 0)]
        self.queues = [deque(), deque()]
        self.alive = [True, True]
        self.trails = [[tuple(self.heads[p])] for p in (0, 1)]
        for p in (0, 1):
            x, y = self.heads[p]
            self.grid[y * w + x] = p + 1
        self.synced = [0, 0]
        self.progress = 0.0
        self.round_ticks = 0
        self.phase = "ready"
        self.pause = READY_TICKS

    def speed(self):
        t = min(1.0, self.round_ticks / RAMP_TICKS)
        return self.v0 + (self.v1 - self.v0) * t

    # --- simulación (solo en el anfitrión)

    def step(self):
        if self.over:
            return
        self.tick += 1
        if self.pause:
            self.pause -= 1
            if not self.pause:
                if self.phase == "ready":
                    self.phase = "run"
                elif self.phase == "end":
                    self._new_round()
                    self.events.append(["new", self.round])
            return
        self.round_ticks += 1
        self.progress += self.speed() / 60
        while self.progress >= 1 and self.phase == "run":
            self.progress -= 1
            self._advance()

    def _advance(self):
        w, h = self.w, self.h
        nxt = []
        for p in (0, 1):
            q = self.queues[p]
            if q:
                self.dirs[p] = q.popleft()
            dx, dy = self.dirs[p]
            nxt.append((self.heads[p][0] + dx, self.heads[p][1] + dy))
        crashed = [False, False]
        for p in (0, 1):
            x, y = nxt[p]
            if not (0 <= x < w and 0 <= y < h) or self.grid[y * w + x]:
                crashed[p] = True
        if nxt[0] == nxt[1]:                                  # de frente al mismo casillero
            crashed = [True, True]
        if nxt[0] == tuple(self.heads[1]) and nxt[1] == tuple(self.heads[0]):
            crashed = [True, True]                            # se cruzan de frente
        for p in (0, 1):
            if crashed[p]:
                continue
            x, y = nxt[p]
            self.heads[p] = [x, y]
            self.grid[y * w + x] = p + 1
            self.trails[p].append((x, y))
        if not any(crashed):
            return
        for p in (0, 1):
            if crashed[p]:
                self.alive[p] = False
                x, y = self.heads[p]
                self.events.append(["crash", p, x, y])
        self.progress = 0.0
        if all(crashed):
            winner = -1
        else:
            winner = 1 if crashed[0] else 0
            self.score[winner] += 1
        self.events.append(["round", winner])
        if winner >= 0 and self.score[winner] >= self.target:
            self.over, self.winner = True, winner
        self.phase = "end"
        self.pause = END_TICKS

    def press(self, p, key):
        d = DIRS.get(key)
        if d is None or self.over or self.phase == "end" or not self.alive[p]:
            return
        q = self.queues[p]
        last = q[-1] if q else self.dirs[p]
        if d == last or d == (-last[0], -last[1]) or len(q) >= MAX_QUEUE:
            return
        q.append(d)

    # --- interfaz del motor de tiempo real (sin control continuo)

    def local_state(self, p):
        return None

    def local_move(self, p, s, keys):
        return None

    def apply_local(self, p, s):
        pass

    def positions(self):
        pos = {}
        for p in (0, 1):
            x, y = self.heads[p]
            f = self.progress if self.alive[p] and self.phase == "run" else 0.0
            dx, dy = self.dirs[p]
            pos[f"h{p}"] = (x + dx * f, y + dy * f, self.alive[p])
        return pos

    def event_log(self, ev):
        if len(ev) == 2 and ev[0] == "round":
            if ev[1] in (0, 1):
                return ev[1], "punto tuyo", "punto para {}"
            if ev[1] == -1:
                return None, "empate: chocaron los dos", None
        return None

    def points(self):
        return self.score

    def info(self):
        return "" if self.over else f"a {self.target} puntos"

    # --- red

    def snapshot(self, events=(), full=False):
        cells, starts = [], []
        for p in (0, 1):
            start = 0 if full else self.synced[p]
            flat = []
            for x, y in self.trails[p][start:]:
                flat += (x, y)
            cells.append(flat)
            starts.append(start)
            if not full:
                self.synced[p] = len(self.trails[p])
        return {
            "k": self.tick, "r": self.round, "ph": self.phase, "ps": self.pause,
            "pg": round(self.progress, 3),
            "h": [[self.heads[p][0], self.heads[p][1], self.dirs[p][0], self.dirs[p][1],
                   int(self.alive[p])] for p in (0, 1)],
            "n": starts, "c": cells, "sc": list(self.score),
            "o": int(self.over), "wn": self.winner, "ev": list(events),
        }

    def load(self, s):
        try:
            rnd = int(s["r"])
            phase = s["ph"] if s["ph"] in ("ready", "run", "end") else "run"
            heads, dirs, alive = [], [], []
            for x, y, dx, dy, a in s["h"][:2]:
                if not (0 <= int(x) < self.w and 0 <= int(y) < self.h):
                    raise ValueError("cabeza fuera de la cancha")
                if (int(dx), int(dy)) not in DIRS.values():
                    raise ValueError("dirección")
                heads.append([int(x), int(y)])
                dirs.append((int(dx), int(dy)))
                alive.append(bool(a))
            new = []
            for p in (0, 1):
                flat = s["c"][p]
                if len(flat) % 2 or len(flat) > 2 * self.w * self.h:
                    raise ValueError("estela")
                cells = [(int(flat[i]), int(flat[i + 1])) for i in range(0, len(flat), 2)]
                if any(not (0 <= x < self.w and 0 <= y < self.h) for x, y in cells):
                    raise ValueError("estela fuera de la cancha")
                new.append((max(0, int(s["n"][p])), cells))
            score = [int(v) for v in s["sc"][:2]]
            if len(heads) != 2 or len(score) != 2:
                raise ValueError("tamaños")
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            raise ValueError(f"estado inválido: {exc}") from None
        if rnd != self.round:
            self.round = rnd
            self.trails = [[], []]
        for p in (0, 1):
            start, cells = new[p]
            self.trails[p] = self.trails[p][:start] + cells
        self.heads, self.dirs, self.alive = heads, dirs, alive
        self.phase, self.pause = phase, int(s.get("ps", 0))
        self.progress = float(s.get("pg", 0.0))
        self.tick = int(s.get("k", self.tick))
        self.score = score
        self.over = bool(s.get("o"))
        self.winner = s.get("wn") if s.get("wn") in (0, 1) else None


# ---------------------------------------------------------------------- vista


class View(GameView):
    ambient = 0
    hint = "flechas: girar"

    def __init__(self, parent, logic, me, on_move, width, height):
        lg = logic
        self.cell = min(width / lg.w, height / lg.h)
        self.x0 = (width - self.cell * lg.w) / 2
        self.y0 = (height - self.cell * lg.h) / 2
        self.round_drawn = None
        self.runs = [[], []]          # ítems por tramo recto de cada estela
        self.run_start = [None, None]
        self.run_dir = [None, None]
        self.drawn = [0, 0]
        self.dead_drawn = [False, False]
        super().__init__(parent, logic, me, on_move, width, height)
        self.canvas.configure(cursor="")
        self._build()

    def center(self, x, y):
        return self.x0 + (x + 0.5) * self.cell, self.y0 + (y + 0.5) * self.cell

    def _build(self):
        c, lg, k = self.canvas, self.logic, self.cell
        x1, y1 = self.x0 + lg.w * k, self.y0 + lg.h * k
        faint = mix(BG, GRID, 0.06)
        for i in range(4, lg.w, 4):
            x = self.x0 + i * k
            c.create_line(x, self.y0, x, y1, fill=faint, tags="static")
        for i in range(4, lg.h, 4):
            y = self.y0 + i * k
            c.create_line(self.x0, y, x1, y, fill=faint, tags="static")
        for col, wd in ((mix(BG, GRID, 0.12), 7), (mix(BG, GRID, 0.35), 3), (GRID, 1.2)):
            c.create_rectangle(self.x0, self.y0, x1, y1, outline=col, width=wd, tags="static")
        self.head_items = []
        for p in (0, 1):
            color = P_COLOR[p]
            seg = [c.create_line(0, 0, 0, 0, fill=col, width=wd, capstyle="round",
                                 tags=("head", f"trail{p}"))
                   for col, wd in self._layers(color)]
            r = k * 0.55
            dot = [c.create_oval(0, 0, 0, 0, fill=col, outline="", tags="head")
                   for col in (mix(BG, color, 0.25), mix(color, "#ffffff", 0.7))]
            self.head_items.append((seg, dot, r))
        self.countdown = c.create_text(0, 0, text="", fill=GRID, tags="head",
                                       font=(UI, max(18, int(k * 5)), "bold"))
        self.you = c.create_text(0, 0, text="", fill=DIM, tags="head",
                                 font=(UI, max(9, int(k * 1.6))))

    def _layers(self, color, dim=False):
        k = self.cell
        if dim:
            return ((mix(BG, color, 0.07), k * 1.6), (mix(BG, color, 0.2), k * 0.9),
                    (mix(BG, color, 0.38), max(1.0, k * 0.35)))
        return ((mix(BG, color, 0.16), k * 1.8), (mix(BG, color, 0.55), k * 1.0),
                (mix(color, "#ffffff", 0.5), max(1.0, k * 0.4)))

    def _clear_trails(self):
        for p in (0, 1):
            for items in self.runs[p]:
                for item in items:
                    self.canvas.delete(item)
            self.runs[p] = []
            self.run_start[p] = self.run_dir[p] = None
            self.drawn[p] = 0
            self.dead_drawn[p] = False

    def _new_run(self, p, cell):
        c = self.canvas
        items = [c.create_line(0, 0, 0, 0, fill=col, width=wd, capstyle="round",
                               tags=(f"layer{i}", f"trail{p}"))
                 for i, (col, wd) in enumerate(self._layers(P_COLOR[p], not self.logic.alive[p]))]
        self.runs[p].append(items)
        self.run_start[p] = cell
        self.run_dir[p] = None

    def _sync_trails(self):
        lg, c = self.logic, self.canvas
        if self.round_drawn != lg.round:
            self.round_drawn = lg.round
            self._clear_trails()
        created = False
        for p in (0, 1):
            trail = lg.trails[p]
            if len(trail) < self.drawn[p]:        # el invitado recibió una estela recortada
                self._clear_trails()
                return self._sync_trails()
            for i in range(self.drawn[p], len(trail)):
                cell = trail[i]
                if i == 0:
                    self._new_run(p, cell)
                    created = True
                else:
                    prev = trail[i - 1]
                    d = (cell[0] - prev[0], cell[1] - prev[1])
                    if self.run_dir[p] is None:
                        self.run_dir[p] = d
                    elif d != self.run_dir[p]:
                        self._new_run(p, prev)
                        self.run_dir[p] = d
                        created = True
                a, b = self.center(*self.run_start[p]), self.center(*cell)
                for item in self.runs[p][-1]:
                    c.coords(item, *a, *b)
            self.drawn[p] = len(trail)
            if not lg.alive[p] and not self.dead_drawn[p]:
                self.dead_drawn[p] = True             # la estela del que chocó se apaga
                for items in self.runs[p]:
                    for item, (col, wd) in zip(items, self._layers(P_COLOR[p], True)):
                        c.itemconfigure(item, fill=col, width=wd)
        if created:
            for i in range(3):
                c.tag_raise(f"layer{i}")
            c.tag_raise("head")

    def _sounds(self):
        """Cuenta regresiva, largada y giros de tu moto, a partir del estado."""
        lg = self.logic
        prev = getattr(self, "_snd", None)
        n = max(1, math.ceil(lg.pause / (READY_TICKS / 3))) if lg.phase == "ready" else 0
        mine = lg.dirs[self.me] if self.me in (0, 1) else None
        now = (lg.round, lg.phase, n, mine)
        self._snd = now
        if prev is None or lg.over:
            return
        if lg.phase == "ready" and n != prev[2]:
            sound.play("countdown")
        elif lg.phase != "ready" and prev[1] == "ready" and now[0] == prev[0]:
            sound.play("go")
        elif mine != prev[3] and lg.phase != "ready" and now[0] == prev[0]:
            sound.play("turn")

    def draw(self, pos, local):
        c, lg, k = self.canvas, self.logic, self.cell
        self._sounds()
        self._sync_trails()
        for p in (0, 1):
            seg, dot, r = self.head_items[p]
            hx, hy, alive = pos.get(f"h{p}", (*lg.heads[p], lg.alive[p]))
            trail = lg.trails[p]
            if not trail or not alive:
                for item in seg + dot:
                    c.itemconfigure(item, state="hidden")
                continue
            for item in seg + dot:
                c.itemconfigure(item, state="normal")
            a = self.center(*trail[-1])
            b = self.center(hx, hy)
            for item in seg:
                c.coords(item, *a, *b)
            for item, f in zip(dot, (1.6, 0.75)):
                c.coords(item, b[0] - r * f, b[1] - r * f, b[0] + r * f, b[1] + r * f)
        # Cuenta regresiva y quién es quién antes de arrancar.
        if lg.phase == "ready" and not lg.over:
            n = max(1, math.ceil(lg.pause / (READY_TICKS / 3)))
            c.coords(self.countdown, self.x0 + lg.w * k / 2, self.y0 + lg.h * k / 2)
            c.itemconfigure(self.countdown, text=str(n))
            if self.me in (0, 1):
                hx, hy = self.center(*lg.heads[self.me])
                c.coords(self.you, hx, hy - k * 2.6)
                c.itemconfigure(self.you, text="vos", fill=P_COLOR[self.me])
        else:
            c.itemconfigure(self.countdown, text="")
            c.itemconfigure(self.you, text="")

    def effects(self, events):
        lg = self.logic
        for ev in events:
            try:
                if ev[0] == "crash":
                    _, p, x, y = ev
                    sound.play("crash")
                    cx, cy = self.center(x, y)
                    self.fx.burst([(cx, cy)], P_COLOR[p], count=40, speed=(30, 150),
                                  spread=0.03, life=(0.4, 1.0))
                    self.fx.ripple(cx, cy, P_COLOR[p], 4, self.cell * 9, dur=0.7)
                elif ev[0] == "round":
                    w = ev[1]
                    if w in (0, 1):
                        text = "punto tuyo" if w == self.me else "punto rival"
                        color = P_COLOR[w]
                    else:
                        text, color = "empate", GRID
                    if lg.over:
                        continue
                    self._float_text(text, color)
            except (TypeError, ValueError, IndexError):
                continue

    def _float_text(self, text, color):
        born = time.monotonic()
        lg, k = self.logic, self.cell
        x, y = self.x0 + lg.w * k / 2, self.y0 + lg.h * k / 2
        font = (UI, max(12, int(k * 2.6)), "bold")

        def anim(c, now):
            t = (now - born) / 1.4
            if t >= 1:
                return False
            c.create_text(x, y - 18 * t, text=text, fill=mix(color, BG, t * t), font=font,
                          tags="fx")
            return True

        self.fx.animate(anim)


SPEC = GameSpec(
    id="motos",
    name="motos de luz",
    blurb="tiempo real: girá con las flechas y no choques ninguna estela",
    logic=Logic,
    view=View,
    realtime=True,
    options=[
        Option("rounds", "puntos para ganar", [("3", 3), ("5", 5), ("7", 7)], default=1),
        Option("size", "cancha", [("chica", (48, 36)), ("media", (60, 45)),
                                  ("grande", (72, 54))], default=1),
        Option("speed", "velocidad", [("normal", (9, 16)), ("rápida", (12, 21))]),
    ],
)
