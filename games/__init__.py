"""Registro de minijuegos disponibles, en el orden en que aparecen en la sala."""

from games import artilleria, cuatro, dots, escuadron, hockey, icons, minas, motos, rompemuros, tateti

GAMES = [tateti.SPEC, cuatro.SPEC, dots.SPEC, minas.SPEC, rompemuros.SPEC, motos.SPEC, hockey.SPEC, artilleria.SPEC, escuadron.SPEC]
BY_ID = {g.id: g for g in GAMES}

for _spec in GAMES:
    _spec.icon = getattr(icons, _spec.id)
