"""Registro de minijuegos disponibles, en el orden en que aparecen en la sala."""

from games import cuatro, tateti

GAMES = [tateti.SPEC, cuatro.SPEC]
BY_ID = {g.id: g for g in GAMES}
