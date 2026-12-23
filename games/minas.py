"""Buscaminas 1v1, modo Banderas.

Tablero compartido y jugadas por turnos. El objetivo es *encontrar* minas:
si destapás una mina te la quedás y volvés a jugar; si destapás un número
(o un área vacía) pasa el turno. Gana quien junte más de la mitad de las
minas. La cantidad de minas es siempre impar, así nunca hay empate.

Las minas se generan con la semilla que manda el anfitrión, así las dos
PCs arman exactamente el mismo tablero sin tener que enviarlo.
"""

import random
import time

from core.sound import sound
from core.fx import glow_dot, mix
from core.theme import BG, GRID, P_COLOR, UI
from games.base import GameLogic, GameSpec, GameView, Option, is_int

NUMBER_COLOR = {1: "#6fb6ff", 2: "#6be3a4", 3: "#ffcf6b", 4: "#b28cff",
                5: "#ff9b6b", 6: "#6be3e3", 7: "#e6e6e6", 8: "#9fb0c0"}
HIDDEN = "#0c131d"
HIDDEN_EDGE = "#172231"
OPEN = "#070a11"


def mine_count(w, h, density):
    n = max(3, round(w * h * density))
    return n if n % 2 == 1 else n + 1


class Logic(GameLogic):
    def __init__(self, options, seed, starter):
        super().__init__(options, seed, starter)
        self.w, self.h = options["size"]
        self.total = mine_count(self.w, self.h, options["density"])
        self.need = self.total // 2 + 1
        cells = random.Random(seed).sample(range(self.w * self.h), self.total)
        self.mines = {(i // self.w, i % self.w) for i in cells}
        self.near = [[self._count(r, c) for c in range(self.w)] for r in range(self.h)]
        self.revealed = [[False] * self.w for _ in range(self.h)]
        self.owner = {}              # mina -> jugador que la encontró
        self.found = [0, 0]
        self.last = None
        self.last_revealed = []
        self.last_was_mine = False

    def neighbors(self, r, c):
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                rr, cc = r + dr, c + dc
                if (dr or dc) and 0 <= rr < self.h and 0 <= cc < self.w:
                    yield rr, cc

    def _count(self, r, c):
        return sum((n in self.mines) for n in self.neighbors(r, c))

    def _parse(self, move):
        if isinstance(move, list) and len(move) == 2 and all(is_int(v) for v in move):
            r, c = move
            if 0 <= r < self.h and 0 <= c < self.w:
                return r, c
        return None

    def can_play(self, move, player):
        if self.over or player != self.turn:
            return False
        cell = self._parse(move)
        return cell is not None and not self.revealed[cell[0]][cell[1]]

    def play(self, move, player):
        if not self.can_play(move, player):
            return False
        r, c = self._parse(move)
        self.last = (r, c)
        if (r, c) in self.mines:
            self.revealed[r][c] = True
            self.owner[(r, c)] = player
            self.found[player] += 1
            self.last_revealed = [(r, c)]
            self.last_was_mine = True
            if self.found[player] >= self.need:
                self.over, self.winner = True, player
            return True   # encontró una mina: vuelve a jugar

        # Número o área vacía: se destapa (en cascada si es 0) y pasa el turno.
        self.last_was_mine = False
        self.last_revealed = []
        stack = [(r, c)]
        while stack:
            cr, cc = stack.pop()
            if self.revealed[cr][cc]:
                continue
            self.revealed[cr][cc] = True
            self.last_revealed.append((cr, cc))
            if self.near[cr][cc] == 0:
                for n in self.neighbors(cr, cc):
                    if not self.revealed[n[0]][n[1]] and n not in self.mines:
                        stack.append(n)
        self.turn = 1 - player
        return True

    def points(self):
        return self.found

    def info(self):
        if self.over:
            return ""
        left = self.total - sum(self.found)
        return f"quedan {left} minas  ·  gana con {self.need}"


class View(GameView):
    # El polvo flotando sobre 256 celdas obliga a repintar todo el tablero en cada cuadro.
    ambient = 0
    hint = "clic derecho: marcar"

    def __init__(self, parent, logic, me, on_move, width, height):
        lg = logic
        self.cell = int(min((width - 20) / lg.w, (height - 16) / lg.h))
        self.x0 = (width - self.cell * lg.w) / 2
        self.y0 = (height - self.cell * lg.h) / 2
        self.font = (UI, max(8, int(self.cell * 0.42)), "bold")
        self.hover = None
        self.win_shown = False
        # Marcas personales: solo las ve este jugador, no viajan por la red
        # y no cuentan como jugada. Sirven para recordar dónde sospechás una mina.
        self.marks = set()
        super().__init__(parent, logic, me, on_move, width, height)
        self.redraw()

    def right_click_at(self, x, y):
        cell = self.cell_at(x, y)
        if cell is None or not self.enabled or self.logic.over:
            return
        if self.logic.revealed[cell[0]][cell[1]]:
            return
        self.marks ^= {cell}
        sound.play("mark")
        self.redraw()

    def _flag(self, r, c):
        cv = self.canvas
        color = P_COLOR[self.me] if self.me in (0, 1) else GRID
        cx, cy = self.center(r, c)
        k = self.cell
        px, top, bottom = cx - k * 0.14, cy - k * 0.28, cy + k * 0.26
        cv.create_line(px, top, px, bottom, fill=mix(BG, color, 0.7), width=max(1, k * 0.06),
                       tags="static")
        cv.create_polygon(px, top, px + k * 0.34, top + k * 0.13, px, top + k * 0.26,
                          fill=mix(BG, color, 0.55), outline=color, tags="static")

    def rect(self, r, c, inset=1):
        x, y = self.x0 + c * self.cell, self.y0 + r * self.cell
        return x + inset, y + inset, x + self.cell - inset, y + self.cell - inset

    def center(self, r, c):
        return self.x0 + (c + 0.5) * self.cell, self.y0 + (r + 0.5) * self.cell

    def cell_at(self, x, y):
        if x is None:
            return None
        c, r = int((x - self.x0) // self.cell), int((y - self.y0) // self.cell)
        return (r, c) if 0 <= r < self.logic.h and 0 <= c < self.logic.w else None

    def hover_at(self, x, y):
        cell = self.cell_at(x, y)
        if cell == self.hover:
            return
        self.hover = cell
        self._place_hover()

    def _place_hover(self):
        c = self.canvas
        lg = self.logic
        if (self.hover is None or not self.interactive()
                or lg.revealed[self.hover[0]][self.hover[1]]):
            c.itemconfigure("hover", state="hidden")
            return
        c.coords("hover", *self.rect(*self.hover, inset=1))
        c.itemconfigure("hover", state="normal")
        c.tag_raise("hover")

    def click_at(self, x, y):
        cell = self.cell_at(x, y)
        if cell is not None and self.interactive() and self.logic.can_play(list(cell), self.me):
            self.on_move(list(cell))

    def redraw(self):
        c, lg = self.canvas, self.logic
        c.delete("static")
        dot_r = self.cell * 0.13
        for r in range(lg.h):
            for col in range(lg.w):
                box = self.rect(r, col)
                if not lg.revealed[r][col]:
                    c.create_rectangle(*box, fill=HIDDEN, outline=HIDDEN_EDGE, tags="static")
                    if (r, col) in self.marks and not lg.over:
                        self._flag(r, col)
                    elif lg.over and (r, col) in lg.mines:
                        cx, cy = self.center(r, col)
                        c.create_oval(cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r,
                                      fill=mix(BG, GRID, 0.3), outline="", tags="static")
                    continue
                owner = lg.owner.get((r, col))
                if owner is not None:
                    c.create_rectangle(*box, fill=mix(BG, P_COLOR[owner], 0.16),
                                       outline=mix(BG, P_COLOR[owner], 0.3), tags="static")
                    glow_dot(c, *self.center(r, col), dot_r, P_COLOR[owner], 1.0, "static")
                    continue
                c.create_rectangle(*box, fill=OPEN, outline=OPEN, tags="static")
                n = lg.near[r][col]
                if n:
                    c.create_text(*self.center(r, col), text=str(n), fill=NUMBER_COLOR[n],
                                  font=self.font, tags="static")

        if lg.last is not None:
            who = lg.owner.get(lg.last)
            if who is None:
                who = lg.turn if lg.over else 1 - lg.turn
            c.create_rectangle(*self.rect(*lg.last, inset=1), outline=P_COLOR[who], width=1.5,
                               tags="static")

        c.delete("hover")
        c.create_rectangle(0, 0, 0, 0, outline=P_COLOR[self.me] if self.me in (0, 1) else GRID,
                           width=1.5, state="hidden", tags="hover")
        self._place_hover()

    def moved(self, move, player):
        lg = self.logic
        self.marks.difference_update(lg.last_revealed)   # lo destapado ya no necesita marca
        self.redraw()
        r, c = lg.last
        cx, cy = self.center(r, c)
        color = P_COLOR[player]
        sound.play("mine_found" if lg.last_was_mine else "reveal")
        if lg.last_was_mine:
            self.fx.ripple(cx, cy, color, self.cell * 0.3, self.cell * 2.2, dur=0.8)
            self.fx.burst([(cx, cy)], color, count=26, speed=(20, 90), spread=0.05,
                          life=(0.4, 1.0))
        else:
            # Brillo que recorre las celdas recién destapadas, del clic hacia afuera.
            cells = sorted(lg.last_revealed, key=lambda rc: abs(rc[0] - r) + abs(rc[1] - c))
            born = time.monotonic()
            boxes = [(self.rect(rr, cc, inset=1), abs(rr - r) + abs(cc - c)) for rr, cc in cells]
            tint = mix(BG, color, 0.55)

            def sweep(cv, now):
                t = now - born
                alive = False
                for box, dist in boxes:
                    k = (t - dist * 0.025) / 0.35
                    if 0 <= k < 1:
                        cv.create_rectangle(*box, outline=mix(tint, OPEN, k), width=1,
                                            tags="fx")
                        alive = True
                    elif k < 0:
                        alive = True
                return alive

            self.fx.animate(sweep)

        if lg.over and not self.win_shown and lg.winner is not None:
            self.win_shown = True
            pts = [self.center(*m) for m, p in lg.owner.items() if p == lg.winner]
            self.fx.burst(pts, P_COLOR[lg.winner], count=100)


SPEC = GameSpec(
    id="minas",
    name="buscaminas",
    blurb="modo banderas: encontrá más de la mitad de las minas",
    logic=Logic,
    view=View,
    options=[
        Option("size", "tablero", [("9×9", (9, 9)), ("12×12", (12, 12)), ("16×16", (16, 16))],
               default=1),
        Option("density", "dificultad", [("fácil", 0.12), ("media", 0.17), ("difícil", 0.22)],
               default=1),
    ],
)
