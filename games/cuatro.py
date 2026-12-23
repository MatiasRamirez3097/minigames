"""4 en línea: las fichas caen por gravedad; gana quien alinea cuatro."""

import time

from core.sound import sound
from core.fx import ease_in, glow_circle, glow_lines, mix
from core.theme import BG, GRID, P_COLOR
from games.base import GameLogic, GameSpec, GameView, Option, is_int

DIRECTIONS = ((0, 1), (1, 0), (1, 1), (1, -1))


class Logic(GameLogic):
    def __init__(self, options, seed, starter):
        super().__init__(options, seed, starter)
        self.cols, self.rows = options["size"]
        self.grid = [[None] * self.cols for _ in range(self.rows)]   # grid[fila][col], fila 0 arriba
        self.win_cells = None
        self.last = None

    def drop_row(self, col):
        for r in range(self.rows - 1, -1, -1):
            if self.grid[r][col] is None:
                return r
        return None

    def can_play(self, move, player):
        return (not self.over and player == self.turn and is_int(move)
                and 0 <= move < self.cols and self.drop_row(move) is not None)

    def play(self, move, player):
        if not self.can_play(move, player):
            return False
        r = self.drop_row(move)
        self.grid[r][move] = player
        self.last = (r, move)
        for dr, dc in DIRECTIONS:
            run = [(r, move)]
            for sign in (1, -1):
                rr, cc = r + dr * sign, move + dc * sign
                while 0 <= rr < self.rows and 0 <= cc < self.cols and self.grid[rr][cc] == player:
                    run.append((rr, cc))
                    rr, cc = rr + dr * sign, cc + dc * sign
            if len(run) >= 4:
                self.win_cells = sorted(run)
                self.over, self.winner = True, player
                return True
        if all(self.grid[0][c] is not None for c in range(self.cols)):
            self.over = True
        else:
            self.turn = 1 - player
        return True


class View(GameView):
    def __init__(self, parent, logic, me, on_move, width, height):
        lg = logic
        self.cell = min((width - 40) / lg.cols, (height - 30) / lg.rows)
        self.x0 = (width - self.cell * lg.cols) / 2
        self.y0 = (height - self.cell * lg.rows) / 2 + 6
        self.hover = None
        self.falling = set()        # celdas cuya ficha todavía está cayendo
        self.win_shown = False
        super().__init__(parent, logic, me, on_move, width, height)
        self.redraw()

    def center(self, r, c):
        return self.x0 + (c + 0.5) * self.cell, self.y0 + (r + 0.5) * self.cell

    def col_at(self, x):
        if x is None:
            return None
        c = int((x - self.x0) // self.cell)
        return c if 0 <= c < self.logic.cols else None

    def hover_at(self, x, y):
        c = self.col_at(x)
        if c != self.hover:
            self.hover = c
            self.redraw()

    def click_at(self, x, y):
        c = self.col_at(x)
        if c is not None and self.interactive():
            self.on_move(c)

    def key(self, char):
        if char.isdigit() and 1 <= int(char) <= self.logic.cols:
            if self.interactive():
                self.on_move(int(char) - 1)
            return True
        return False

    def disc(self, cx, cy, player, strength=1.0):
        color = P_COLOR[player]
        r = self.cell * 0.34
        self.canvas.create_oval(cx - r, cy - r, cx + r, cy + r, outline="",
                                fill=mix(BG, color, 0.16 * min(1, strength)), tags="static")
        glow_circle(self.canvas, cx, cy, r, color, 2.5, strength, "static")

    def redraw(self):
        c, lg, cell = self.canvas, self.logic, self.cell
        c.delete("static")
        x1, y1 = self.x0 + cell * lg.cols, self.y0 + cell * lg.rows
        can = self.interactive()

        if can and self.hover is not None:
            c.create_rectangle(self.x0 + self.hover * cell, self.y0, self.x0 + (self.hover + 1) * cell,
                               y1, fill=mix(BG, P_COLOR[self.me], 0.05), outline="", tags="static")

        frame = [(self.x0 - 6, self.y0 - 6, self.x0 - 6, y1 + 6),
                 (x1 + 6, self.y0 - 6, x1 + 6, y1 + 6),
                 (self.x0 - 6, y1 + 6, x1 + 6, y1 + 6)]
        glow_lines(c, frame, GRID, 2, 0.55, "static")

        slot = mix(BG, GRID, 0.12)
        rs = cell * 0.34
        wins = set(lg.win_cells or ())
        for r in range(lg.rows):
            for col in range(lg.cols):
                cx, cy = self.center(r, col)
                p = lg.grid[r][col]
                if p is None or (r, col) in self.falling:
                    c.create_oval(cx - rs, cy - rs, cx + rs, cy + rs, outline=slot, width=1.2,
                                  tags="static")
                    continue
                strength = 1.0
                if self.win_shown and lg.winner is not None and (r, col) not in wins:
                    strength = 0.4
                self.disc(cx, cy, p, strength)

        if can and self.hover is not None:
            r = lg.drop_row(self.hover)
            if r is not None:
                cx, cy = self.center(r, self.hover)
                glow_circle(c, cx, cy, rs, P_COLOR[self.me], 2, 0.28, "static")

        if self.win_shown and lg.win_cells:
            (ax, ay), (bx, by) = self.center(*lg.win_cells[0]), self.center(*lg.win_cells[-1])
            glow_lines(c, [(ax, ay, bx, by)], P_COLOR[lg.winner], 3, 0.95, "static")

    def moved(self, move, player):
        r, col = self.logic.last
        self.falling.add((r, col))
        tx, ty = self.center(r, col)
        start_y = self.y0 - self.cell * 0.6
        dur = 0.22 + 0.035 * r
        born = time.monotonic()
        self.redraw()
        sound.play("drop")

        def fall(c, now):
            t = (now - born) / dur
            if t >= 1:
                self.falling.discard((r, col))
                sound.play("land")
                self.fx.ripple(tx, ty, P_COLOR[player], self.cell * 0.3, self.cell * 0.7)
                self._maybe_show_win()
                self.redraw()
                return False
            y = start_y + (ty - start_y) * ease_in(t)
            rr = self.cell * 0.34
            color = P_COLOR[player]
            c.create_oval(tx - rr, y - rr, tx + rr, y + rr, outline="",
                          fill=mix(BG, color, 0.16), tags="fx")
            glow_circle(c, tx, y, rr, color, 2.5, 1.0, "fx")
            return True

        self.fx.animate(fall)

    def _maybe_show_win(self):
        lg = self.logic
        if lg.over and not self.falling and not self.win_shown:
            self.win_shown = True
            if lg.win_cells:
                pts = [self.center(r, c) for r, c in lg.win_cells]
                self.fx.burst(pts, P_COLOR[lg.winner], count=80)


SPEC = GameSpec(
    id="cuatro",
    name="4 en línea",
    blurb="las fichas caen; alineá cuatro antes que tu rival",
    logic=Logic,
    view=View,
    options=[Option("size", "tablero", [("7×6", (7, 6)), ("8×7", (8, 7)), ("9×7", (9, 7))])],
)
