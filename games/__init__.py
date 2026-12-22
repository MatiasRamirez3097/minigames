"""Registro de minijuegos disponibles, en el orden en que aparecen en la sala."""

from games import cuatro, dots, minas, tateti

GAMES = [tateti.SPEC, cuatro.SPEC, dots.SPEC, minas.SPEC]
BY_ID = {g.id: g for g in GAMES}
