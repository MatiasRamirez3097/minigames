"""Tateti clásico."""

import math
import time

from core.sound import sound
from core.fx import clamp01, ease_out, glow_arc, glow_line, glow_lines, mix
from core.theme import GRID, P_COLOR
from games.base import GameLogic, GameSpec, GameView, is_int

WIN_LINES = (
    (0, 1, 2), (3, 4, 5), (6, 7, 8),
    (0, 3, 6), (1, 4, 7), (2, 5, 8),
    (0, 4, 8), (2, 4, 6),
)


class Logic(GameLogic):
    def __init__(self, options, seed, starter):
        super().__init__(options, seed, starter)
        self.cells = [None] * 9
        self.win_line = None

    def can_play(self, move, player):
        return (not self.over and player == self.turn and is_int(move)
                and 0 <= move < 9 and self.cells[move] is None)

    def play(self, move, player):
        if not self.can_play(move, player):
            return False
        self.cells[move] = player
        for line in WIN_LINES:
            if all(self.cells[i] == player for i in line):
                self.over, self.winner, self.win_line = True, player, line
                return True
        if all(c is not None for c in self.cells):
            self.over = True
        else:
            self.turn = 1 - player
        return True


class View(GameView):
    animated = True
    DRAW_X = 0.38
    DRAW_O = 0.48

    def __init__(self, parent, logic, me, on_move, width, height):
        self.size = min(width, height, 640) - 40
        self.margin = 20
        self.cell = self.size / 3
        self.lw = 3
        self.hover = None
        self.placed_at = {}
        self.win_at = None
        self.t0 = time.monotonic()
        self.grid_color = GRID
        side = self.size + 2 * self.margin
        super().__init__(parent, logic, me, on_move, side, side)

    def center(self, i):
        m, c = self.margin, self.cell
        return m + (i % 3 + 0.5) * c, m + (i // 3 + 0.5) * c

    def cell_at(self, x, y):
        if x is None:
            return None
        col = int((x - self.margin) // self.cell)
        row = int((y - self.margin) // self.cell)
        return row * 3 + col if 0 <= col < 3 and 0 <= row < 3 else None

    def hover_at(self, x, y):
        self.hover = self.cell_at(x, y)

    def click_at(self, x, y):
        cell = self.cell_at(x, y)
        if cell is not None and self.interactive():
            self.on_move(cell)

    def key(self, char):
        if char in "123456789":
            if self.interactive():
                self.on_move(int(char) - 1)
            return True
        return False

    def moved(self, move, player):
        now = time.monotonic()
        self.placed_at[move] = now
        sound.play("place")
        cx, cy = self.center(move)
        self.fx.ripple(cx, cy, P_COLOR[player], self.cell * 0.18, self.cell * 0.58)
        lg = self.logic
        if lg.over:
            self.win_at = now
            if lg.win_line:
                (ax, ay), (bx, by) = self.center(lg.win_line[0]), self.center(lg.win_line[2])
                pts = [(ax + (bx - ax) * k / 10, ay + (by - ay) * k / 10) for k in range(11)]
                self.fx.burst(pts, P_COLOR[lg.winner], count=70)

    def on_frame(self, now):
        c = self.canvas
        lg = self.logic
        c.delete("static")
        mg, s, cell = self.margin, self.size, self.cell

        # La grilla se tiñe suavemente con el color de quien juega.
        if lg.over:
            target = mix(GRID, P_COLOR[lg.winner], 0.4) if lg.winner is not None else GRID
        else:
            target = mix(GRID, P_COLOR[lg.turn], 0.35)
        self.grid_color = mix(self.grid_color, target, 0.08)

        breath = 0.62 + 0.1 * math.sin(now * 1.5)
        intro = now - self.t0
        mid, inset = mg + s / 2, 10
        grid = []
        for k in (1, 2):
            pos = mg + k * cell
            p = ease_out((intro - 0.12 * k) / 0.7)
            if p > 0:
                half = (s / 2 - inset) * p
                grid.append((pos, mid - half, pos, mid + half))
            p2 = ease_out((intro - 0.12 * k - 0.15) / 0.7)
            if p2 > 0:
                half = (s / 2 - inset) * p2
                grid.append((mid - half, pos, mid + half, pos))
        glow_lines(c, grid, self.grid_color, self.lw - 1, breath, "static")

        if self.hover is not None and self.interactive() and lg.cells[self.hover] is None:
            self._mark(self.hover, self.me, 1.0, 0.22 + 0.08 * math.sin(now * 4))

        win_t = now - self.win_at if self.win_at else None
        for i, p in enumerate(lg.cells):
            if p is None:
                continue
            dur = self.DRAW_X if p == 0 else self.DRAW_O
            born = self.placed_at.get(i)
            progress = 1.0 if born is None else clamp01((now - born) / dur)
            strength = 1.0
            if lg.over and win_t is not None:
                fade = ease_out(win_t / 0.6)
                if lg.win_line and i in lg.win_line:
                    strength = 1.0 + 0.25 * math.sin(now * 3.5) * fade
                else:
                    strength = 1.0 - 0.7 * fade
            self._mark(i, p, progress, strength)

        if lg.over and lg.win_line and win_t is not None:
            p = ease_out(win_t / 0.45)
            (ax, ay), (bx, by) = self.center(lg.win_line[0]), self.center(lg.win_line[2])
            ext = cell * 0.32
            ln = math.hypot(bx - ax, by - ay)
            ux, uy = (bx - ax) / ln, (by - ay) / ln
            ax, ay, bx, by = ax - ux * ext, ay - uy * ext, bx + ux * ext, by + uy * ext
            glow_line(c, (ax, ay, ax + (bx - ax) * p, ay + (by - ay) * p),
                      P_COLOR[lg.winner], self.lw, 0.9 + 0.15 * math.sin(now * 3.5), "static")

    def _mark(self, i, player, progress, strength):
        c = self.canvas
        cx, cy = self.center(i)
        color = P_COLOR[player]
        if player == 0:   # X
            d = self.cell * 0.2
            p1, p2 = clamp01(progress * 2), clamp01(progress * 2 - 1)
            strokes = []
            if p1 > 0:
                e = ease_out(p1)
                strokes.append((cx - d, cy - d, cx - d + 2 * d * e, cy - d + 2 * d * e))
            if p2 > 0:
                e = ease_out(p2)
                strokes.append((cx + d, cy - d, cx + d - 2 * d * e, cy - d + 2 * d * e))
            glow_lines(c, strokes, color, self.lw, strength, "static")
        else:             # O
            glow_arc(c, cx, cy, self.cell * 0.22, 90, -360 * ease_out(progress),
                     color, self.lw, strength, "static")


SPEC = GameSpec(
    id="tateti",
    name="tateti",
    blurb="tres en línea en un tablero de 3×3",
    logic=Logic,
    view=View,
)
