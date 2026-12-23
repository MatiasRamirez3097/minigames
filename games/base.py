"""Interfaz común de los minijuegos.

Cada juego define:
  - una Lógica pura (estado, jugadas válidas, ganador) que se puede testear sola;
  - una Vista que dibuja en un canvas y traduce clics en jugadas;
  - un GameSpec con nombre, descripción y opciones configurables.

Jugadores: 0 = anfitrión, 1 = invitado. Las jugadas son valores JSON
(int, lista...) porque viajan por la red; la lógica debe rechazar
cualquier cosa malformada que llegue del otro lado.
"""

import tkinter as tk

from core.fx import Effects
from core.theme import BG


def is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


class Option:
    def __init__(self, key, label, choices, default=0):
        self.key = key
        self.label = label
        self.choices = choices      # [(texto, valor), ...]
        self.default = default


class GameSpec:
    def __init__(self, id, name, blurb, logic, view, options=(), icon=None, realtime=False,
                 coop=False):
        self.id = id
        self.name = name
        self.blurb = blurb
        self.Logic = logic
        self.View = view
        self.options = list(options)
        self.icon = icon          # icon(canvas, size): dibujo chico para el selector
        # Tiempo real: en vez de jugadas por turnos, el anfitrión simula y manda
        # fotos del estado. La interfaz que implementan Logic y View está
        # descrita en hub/realtime.py.
        self.realtime = realtime
        # Cooperativo: los dos juegan del mismo lado. Logic expone won (bool),
        # result_text(), progress() (número a mejorar, ej. la oleada) y progress_label(n).
        self.coop = coop

    def default_idx(self):
        return {o.key: o.default for o in self.options}

    def valid_idx(self, idx):
        if not isinstance(idx, dict):
            return False
        for o in self.options:
            v = idx.get(o.key)
            if not is_int(v) or not 0 <= v < len(o.choices):
                return False
        return True

    def values(self, idx):
        return {o.key: o.choices[idx[o.key]][1] for o in self.options}

    def describe(self, idx):
        return "  ·  ".join(o.choices[idx[o.key]][0] for o in self.options)


class GameLogic:
    """Estado de una ronda. Ambos lados tienen una copia idéntica."""

    def __init__(self, options, seed, starter):
        self.turn = starter
        self.over = False
        self.winner = None   # 0, 1, o None (empate) cuando over

    def can_play(self, move, player):
        raise NotImplementedError

    def play(self, move, player):
        """Aplica la jugada. Devuelve False si no es válida."""
        raise NotImplementedError

    def points(self):
        """Puntos de la ronda [p0, p1] para juegos que los cuentan, si no None."""
        return None

    def info(self):
        """Texto corto extra para mostrar bajo el tablero."""
        return ""


class GameView:
    """Canvas del juego. La sesión llama a moved() con cada jugada aplicada."""

    animated = False   # True si el juego se redibuja entero en cada cuadro
    ambient = 22       # partículas de polvo de fondo (0 en tableros que llenan el canvas)
    hint = ""          # ayuda extra del juego para mostrar bajo el tablero
    # Mientras una jugada se está animando no se puede jugar, y la sala espera a que
    # termine para mostrar el resultado (llamando a on_idle).
    animating = False

    def __init__(self, parent, logic, me, on_move, width, height):
        self.logic = logic
        self.me = me
        self.on_move = on_move
        self.enabled = True
        self.canvas = tk.Canvas(parent, width=width, height=height, bg=BG,
                                highlightthickness=0, cursor="hand2")
        self.canvas.bind("<Motion>", lambda e: self.hover_at(e.x, e.y))
        self.canvas.bind("<Leave>", lambda e: self.hover_at(None, None))
        self.canvas.bind("<Button-1>", lambda e: self.click_at(e.x, e.y))
        self.canvas.bind("<Button-3>", lambda e: self.right_click_at(e.x, e.y))
        self.fx = Effects(self.canvas, ambient=self.ambient,
                          on_frame=self.on_frame if self.animated else None)
        # Los asigna la sala:
        self.on_idle = None    # on_idle(): terminó la animación de una jugada
        self.on_peek = None    # on_peek(datos): mandar al rival una vista previa (no es jugada)
        self.on_log = None     # on_log((jugador, texto si es mío, texto del otro con {}))

    def interactive(self):
        return (self.enabled and not self.animating and not self.logic.over
                and self.logic.turn == self.me)

    def set_enabled(self, enabled):
        self.enabled = enabled
        self.redraw()

    # Para implementar en cada juego:
    def redraw(self):
        pass

    def on_frame(self, now):
        pass

    def hover_at(self, x, y):
        pass

    def click_at(self, x, y):
        pass

    def right_click_at(self, x, y):
        pass

    def moved(self, move, player):
        self.redraw()

    def key(self, char):
        """Teclas numéricas durante la partida. Devuelve True si las usó."""
        return False

    def keysym(self, sym, down):
        """Teclas con nombre (flechas, espacio, Tab), al apretar y al soltar.
        Devuelve True si las usó."""
        return False

    def peek(self, data):
        """Vista previa que mandó el rival (por ejemplo, hacia dónde apunta)."""
        pass

    def finish_animation(self):
        """Termina de golpe la animación en curso (llega otra jugada encima)."""
        pass
