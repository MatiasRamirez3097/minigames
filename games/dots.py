"""Dots (timbiriche): quien cierra un cuadrado se lo queda y vuelve a jugar."""

import random
import time

from core.sound import sound
from core.fx import glow_dot, glow_lines, mix
from core.theme import BG, FAINT, GRID, P_COLOR
from games.base import GameLogic, GameSpec, GameView, Option, is_int


class Logic(GameLogic):
    def __init__(self, options, seed, starter):
        super().__init__(options, seed, starter)
        n = self.n = options["size"]
        self.h = [[None] * n for _ in range(n + 1)]       # h[fila][col]: n+1 filas de n líneas
        self.v = [[None] * (n + 1) for _ in range(n)]     # v[fila][col]: n filas de n+1 líneas
        self.boxes = [[None] * n for _ in range(n)]
        self.count = [0, 0]
        self.last = None
        self.last_boxes = []

    def _parse(self, move):
        if not (isinstance(move, list) and len(move) == 3):
            return None
        kind, r, c = move
        if not (is_int(r) and is_int(c)):
            return None
        if kind == "h" and 0 <= r <= self.n and 0 <= c < self.n:
            return self.h, r, c
        if kind == "v" and 0 <= r < self.n and 0 <= c <= self.n:
            return self.v, r, c
        return None

    def can_play(self, move, player):
        if self.over or player != self.turn:
            return False
        parsed = self._parse(move)
        return parsed is not None and parsed[0][parsed[1]][parsed[2]] is None

    def _closed(self, r, c):
        return (self.h[r][c] is not None and self.h[r + 1][c] is not None
                and self.v[r][c] is not None and self.v[r][c + 1] is not None)

    def play(self, move, player):
        if not self.can_play(move, player):
            return False
        lines, r, c = self._parse(move)
        lines[r][c] = player
        self.last = (move[0], r, c)
        if move[0] == "h":
            around = [(r - 1, c), (r, c)]
        else:
            around = [(r, c - 1), (r, c)]
        self.last_boxes = []
        for br, bc in around:
            if 0 <= br < self.n and 0 <= bc < self.n and self.boxes[br][bc] is None \
                    and self._closed(br, bc):
                self.boxes[br][bc] = player
                self.count[player] += 1
                self.last_boxes.append((br, bc))
        if sum(self.count) == self.n * self.n:
            self.over = True
            if self.count[0] != self.count[1]:
                self.winner = 0 if self.count[0] > self.count[1] else 1
        elif not self.last_boxes:
            self.turn = 1 - player
        return True

    def points(self):
        return self.count

    def info(self):
        left = self.n * self.n - sum(self.count)
        return f"quedan {left}" if left and not self.over else ""


class View(GameView):
    def __init__(self, parent, logic, me, on_move, width, height):
        n = logic.n
        self.sp = min((width - 60) / n, (height - 40) / n)
        self.x0 = (width - self.sp * n) / 2
        self.y0 = (height - self.sp * n) / 2
        self.hover = None
        super().__init__(parent, logic, me, on_move, width, height)
        self.redraw()

    def pt(self, r, c):
        return self.x0 + c * self.sp, self.y0 + r * self.sp

    def coords(self, kind, r, c):
        if kind == "h":
            return (*self.pt(r, c), *self.pt(r, c + 1))
        return (*self.pt(r, c), *self.pt(r + 1, c))

    def line_at(self, x, y):
        if x is None:
            return None
        n = self.logic.n
        gx, gy = (x - self.x0) / self.sp, (y - self.y0) / self.sp
        cands = []
        r, c = round(gy), int(gx // 1)
        if 0 <= r <= n and 0 <= c < n:
            cands.append((abs(gy - r), ["h", r, c]))
        c, r = round(gx), int(gy // 1)
        if 0 <= c <= n and 0 <= r < n:
            cands.append((abs(gx - c), ["v", r, c]))
        if not cands:
            return None
        dist, move = min(cands, key=lambda t: t[0])
        return move if dist < 0.35 else None

    def hover_at(self, x, y):
        move = self.line_at(x, y)
        if move != self.hover:
            self.hover = move
            self.redraw()

    def click_at(self, x, y):
        move = self.line_at(x, y)
        if move is not None and self.interactive() and self.logic.can_play(move, self.me):
            self.on_move(move)

    def redraw(self):
        c, lg, sp = self.canvas, self.logic, self.sp
        c.delete("static")
        n = lg.n

        for r in range(n):
            for col in range(n):
                p = lg.boxes[r][col]
                if p is not None:
                    x, y = self.pt(r, col)
                    c.create_rectangle(x + 4, y + 4, x + sp - 4, y + sp - 4, outline="",
                                       fill=mix(BG, P_COLOR[p], 0.14), tags="static")
                    cx, cy = x + sp / 2, y + sp / 2
                    rr = sp * 0.07
                    c.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, outline="",
                                  fill=mix(BG, P_COLOR[p], 0.6), tags="static")

        owned = ([], [])
        for kind, lines in (("h", lg.h), ("v", lg.v)):
            for r, row in enumerate(lines):
                for col, p in enumerate(row):
                    xy = self.coords(kind, r, col)
                    if p is None:
                        c.create_line(*xy, fill=FAINT, width=1, dash=(2, 6), tags="static")
                    else:
                        owned[p].append(xy)
        for p in (0, 1):
            glow_lines(c, owned[p], P_COLOR[p], 2, 0.9, "static")

        if self.hover and self.interactive() and lg.can_play(self.hover, self.me):
            glow_lines(c, [self.coords(*self.hover)], P_COLOR[self.me], 2, 0.3, "static")

        dot_r = max(2.0, sp * 0.045)
        for r in range(n + 1):
            for col in range(n + 1):
                glow_dot(c, *self.pt(r, col), dot_r, GRID, 0.8, "static")

    def moved(self, move, player):
        lg = self.logic
        self.redraw()
        xy = self.coords(*lg.last)
        color = P_COLOR[player]
        born = time.monotonic()

        def flash(c, now):
            t = (now - born) / 0.5
            if t >= 1:
                return False
            # Termina igual que el núcleo de la línea, así al desaparecer no hay salto.
            c.create_line(*xy, fill=mix(color, "#ffffff", 0.7 * (1 - t)),
                          width=2 + 6 * (1 - t), capstyle="round", tags="fx")
            return True

        self.fx.animate(flash)
        sound.play("box" if lg.last_boxes else "line")
        for br, bc in lg.last_boxes:
            x, y = self.pt(br, bc)
            cx, cy = x + self.sp / 2, y + self.sp / 2
            self.fx.ripple(cx, cy, color, self.sp * 0.2, self.sp * 0.75)
            self.fx.burst([(cx, cy)], color, count=18, speed=(15, 70), spread=0.1,
                          life=(0.4, 0.9))
        if lg.over and lg.winner is not None:
            mine = [(r, col) for r in range(lg.n) for col in range(lg.n)
                    if lg.boxes[r][col] == lg.winner]
            pts = []
            for r, col in random.sample(mine, min(12, len(mine))):
                x, y = self.pt(r, col)
                pts.append((x + self.sp / 2, y + self.sp / 2))
            self.fx.burst(pts, P_COLOR[lg.winner], count=90)


SPEC = GameSpec(
    id="dots",
    name="dots",
    blurb="uní puntos; cerrar un cuadrado te lo da y volvés a jugar",
    logic=Logic,
    view=View,
    options=[Option("size", "cuadrados",
                    [("3×3", 3), ("4×4", 4), ("5×5", 5), ("6×6", 6), ("8×8", 8)], default=1)],
)
