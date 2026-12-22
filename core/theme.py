"""Paleta y tipografías compartidas por toda la interfaz."""

BG = "#05070d"
GRID = "#9fdcff"
TEXT = "#c3d2e0"
DIM = "#4b5d70"
FAINT = "#18222f"
WARN = "#ff6b6b"

# Jugador 0 = anfitrión (cian), jugador 1 = invitado (rosa).
P_COLOR = ("#3de8ff", "#ff5c9e")

UI = "Segoe UI"
F_TITLE = ("Segoe UI Light", 34)
F_SUB = (UI, 9)
F_TEXT = (UI, 11)
F_OPT = ("Segoe UI Light", 15)
F_KEY = (UI, 9)
F_SMALL = (UI, 9)
F_BIG = ("Segoe UI Light", 28)
F_NAME = ("Segoe UI Semilight", 15)
F_SCORE = ("Segoe UI Light", 26)
F_LOG = (UI, 10)


def spaced(text):
    return "  ".join(text) if len(text) < 10 else " ".join(text)
