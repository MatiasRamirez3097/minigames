# tateti-p2p

Tateti para dos jugadores en la misma red LAN, con estética minimalista de líneas de luz.
Python puro (solo librería estándar), no necesita internet ni servidor.

## Jugar

En las dos PCs (necesitan Python 3.10+):

```
python main.py
```

- **Anfitrión:** `[1] crear partida`. Juega con X y ve su IP en pantalla.
- **Invitado:** `[2] buscar partidas en la LAN` y elige la partida, o `[3] conectar por IP`.

Controles en partida: clic o teclas `1`-`9` · `T` chat · `R` revancha · `ESC` dos veces para salir.
Quién empieza alterna en cada ronda.

## Ejecutable (.exe)

Para jugar sin tener Python instalado:

```
powershell -ExecutionPolicy Bypass -File build.ps1
```

Genera `dist\tateti.exe` (~11 MB), un solo archivo que se copia a la otra PC y se abre con doble clic.
Como no está firmado, Windows puede mostrar "Windows protegió su PC": hacé clic en
**Más información → Ejecutar de todas formas**.

## Red

| Puerto | Protocolo | Uso |
|---|---|---|
| 50505 | TCP | la partida (mensajes JSON, uno por línea) |
| 50506 | UDP | anuncio de partidas por broadcast |

La primera vez Windows puede pedir permiso de firewall para Python: permitilo en **redes privadas**.
Si la búsqueda automática no encuentra la partida (algunas redes bloquean el broadcast), usá conexión por IP.

## Archivos

- `main.py`: punto de entrada
- `game.py`: reglas del juego (tablero, turnos, victoria, marcador)
- `net.py`: conexión TCP, descubrimiento UDP
- `ui.py`: pantallas de la interfaz (tkinter)
- `fx.py`: efectos visuales: brillo, tablero animado, partículas

## Tests

```
python -m unittest discover -s tests
```
