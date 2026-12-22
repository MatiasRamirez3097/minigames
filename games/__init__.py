"""Registro de minijuegos disponibles, en el orden en que aparecen en la sala."""

from games import tateti

GAMES = [tateti.SPEC]
BY_ID = {g.id: g for g in GAMES}
