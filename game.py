"""Lógica pura del tateti: sin red ni interfaz."""

WIN_LINES = (
    (0, 1, 2), (3, 4, 5), (6, 7, 8),  # filas
    (0, 3, 6), (1, 4, 7), (2, 5, 8),  # columnas
    (0, 4, 8), (2, 4, 6),             # diagonales
)


def other(mark):
    return "O" if mark == "X" else "X"


class Game:
    """Estado de una sesión: tablero actual, turno, ronda y marcador.

    Ambos jugadores mantienen una copia idéntica. Como las jugadas llegan
    en orden por TCP y la regla de quién empieza es determinística
    (alterna cada ronda), las dos copias nunca se desincronizan.
    """

    def __init__(self):
        self.round = 0
        self.score = {"X": 0, "O": 0, "draw": 0}
        self.new_round()

    def new_round(self):
        self.round += 1
        self.cells = [""] * 9
        self.starter = "X" if self.round % 2 == 1 else "O"
        self.turn = self.starter
        self.winner = None
        self.win_line = None
        self.over = False

    def can_play(self, index, mark):
        return (
            not self.over
            and mark == self.turn
            and isinstance(index, int)
            and not isinstance(index, bool)
            and 0 <= index < 9
            and self.cells[index] == ""
        )

    def play(self, index, mark):
        """Aplica una jugada. Devuelve False si no es válida."""
        if not self.can_play(index, mark):
            return False
        self.cells[index] = mark
        for line in WIN_LINES:
            if all(self.cells[i] == mark for i in line):
                self.winner = mark
                self.win_line = line
                self.over = True
                self.score[mark] += 1
                return True
        if all(self.cells):
            self.over = True
            self.score["draw"] += 1
        else:
            self.turn = other(mark)
        return True
