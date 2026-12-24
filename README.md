# minijuegos LAN

Centro de minijuegos para dos jugadores en la misma red LAN, con estética
minimalista de líneas de luz. Python puro (solo librería estándar): no necesita
internet ni servidor.

| Juego | Reglas | Opciones |
|---|---|---|
| **tateti** | tres en línea en 3×3 | — |
| **4 en línea** | las fichas caen; alineá cuatro | 7×6, 8×7, 9×7 |
| **dots** | uní puntos; cerrar un cuadrado te lo da y volvés a jugar | 3×3 a 8×8 |
| **buscaminas** (modo banderas) | tablero compartido por turnos: destapar una mina te la da y volvés a jugar; gana quien encuentra más de la mitad | 9×9, 12×12, 16×16 · fácil, media, difícil |
| **rompemuros** (tiempo real) | cada uno defiende su borde con una paleta y un muro de ladrillos; si la bola entra por un hueco del muro es gol del rival. Los ladrillos del centro con punto blanco dan mejoras: paleta larga, bola extra, muro reparado, tiro rápido | 3, 5 o 7 goles · normal, rápida · mejoras sí/no |
| **motos de luz** (tiempo real) | cada moto avanza sola y deja una estela; con las flechas girás 90°. Quien choca contra una pared o una estela le da el punto al otro; si chocan los dos, nadie suma | 3, 5 o 7 puntos · cancha chica, media, grande · normal, rápida |
| **hockey de aire** (tiempo real) | mové tu mazo con las flechas dentro de tu mitad y metela en el arco rival; pegarle con el mazo en movimiento la hace salir más fuerte | 5, 7 o 10 goles · disco normal o rápido · arco normal o ancho |
| **artillería** (por turnos) | apuntá con las flechas y disparale al tanque rival sobre un terreno con montañas; el viento cambia en cada turno, las explosiones dejan cráteres y si el suelo desaparece el tanque cae. Armas: normal, racimo, excavadora y pesado | 1, 2 o 3 rondas · terreno montañoso o suave · viento suave, fuerte o sin viento |
| **escuadrón** (cooperativo, tiempo real) | los dos juntos contra oleadas de tanques enemigos en un laberinto con ladrillos que se rompen y acero. Enemigos: explorador, blindado (aguanta 3 tiros), tirador (dispara de lejos) y un jefe cada 5 oleadas. Vidas compartidas, sin fuego amigo; algunos enemigos sueltan mejoras (escudo, doble disparo, velocidad, perforante, vida extra) | 5, 10 o sin fin · fácil, normal, difícil · 3, 5 u 8 vidas · mapa abierto o laberinto |
| **nebulosa** (cooperativo, tiempo real) | naves con scroll vertical contra oleadas en formación (zumbadores, kamikazes, minadores, fragatas, torretas sobre asteroides); cada sector termina con un jefe (crucero, núcleo o colmena) con partes que se rompen y fases. Mejoras: arma de 4 niveles, láser, misiles que buscan, escudo, pulso y vida extra | 3, 5 o sin fin sectores · fácil, normal, difícil · 3, 5 u 8 vidas |
| **batallón** (por turnos, tiempo real) | 4 tanques por equipo en mapas grandes (unas 3 pantallas de ancho, con cámara y minimapa) con cuevas, islas, salientes y puentes que se rompen. En tu turno manejás un tanque por las pendientes con combustible limitado, apuntás y disparás; después tenés unos segundos para retirarte. Las explosiones empujan, las caídas lastiman y el agua destruye; en los turnos finales el agua sube. Armas: cañón, racimo, mortero pesado, perforador (cava un túnel), mina y bombardeo. Gana el último equipo con tanques | mapa al azar, montañas, islas, cavernas, cañón o puentes · turno de 30, 45 o 60 s · vida 100 o 150 · viento suave, fuerte o sin viento |

## Jugar

Con el ejecutable (no hace falta tener Python): abrí `minijuegos.exe` en las dos PCs.
Con Python 3.10+: `python main.py`.

1. Una PC elige **crear sala** y muestra su IP.
2. La otra elige **buscar en la red** (la sala aparece sola) o **conectar por IP**.
3. En la sala, el anfitrión elige juego (teclas `1`-`0` y `Q`) y opciones; se puede cambiar de juego sin reconectar.

Controles: clic sobre el tablero (en tateti y 4 en línea también teclas `1`-`9`) ·
`R` revancha · `M` volver a la lista de juegos (anfitrión) · `T` escribir en el chat ·
`ESC` dos veces para salir · `F11` pantalla completa. Quién empieza alterna en cada ronda.
El área de juego se agranda con la ventana.
En el buscaminas, clic derecho pone una marca personal (solo la ves vos).
En rompemuros: `←` `→` mueven la paleta y `↑` lanza la bola (cada uno se ve abajo).
En motos de luz las flechas giran la moto; en hockey de aire mueven el mazo.
En artillería: `←` `→` ángulo, `↑` `↓` potencia, `Espacio` dispara y `Tab` cambia de arma.
En escuadrón: flechas para moverte y `Espacio` para disparar.
En nebulosa: flechas para moverte, `Espacio` mantenido dispara y `Shift` lanza el pulso
(borra las balas enemigas).
En batallón: `←` `→` manejan, `↑` `↓` cambian el ángulo, `Espacio` mantenido carga la
potencia y al soltarlo dispara, `Shift` cambia de arma (en el bombardeo las flechas
mueven la mira).
En los cooperativos (escuadrón, nebulosa) la sala guarda la mejor oleada (o sector)
alcanzado en vez de victorias.

### Sonido

`S` prende y apaga el sonido en cualquier pantalla (la preferencia se guarda en
`%APPDATA%\minijuegos-lan\prefs.json`). En el menú, `4` abre una pantalla para escuchar
todos los efectos uno por uno. Los efectos se sintetizan por código al arrancar (no hay
archivos de audio) y un mezclador propio los manda a Windows, así suenan varios a la vez.
Cada PC hace sonar lo que ve: el sonido no viaja por la red.

Las dos PCs tienen que usar la **misma versión**: si no, la sala avisa y no deja jugar.

## Ejecutable (.exe)

```
powershell -ExecutionPolicy Bypass -File build.ps1
```

Genera `dist\minijuegos.exe` (~11 MB), un solo archivo que se copia a la otra PC.
Como no está firmado, Windows puede mostrar "Windows protegió su PC": hacé clic en
**Más información → Ejecutar de todas formas**.

## Red

| Puerto | Protocolo | Uso |
|---|---|---|
| 50505 | TCP | la sala (mensajes JSON, uno por línea) |
| 50506 | UDP | anuncio de salas por broadcast |

La primera vez Windows puede pedir permiso de firewall: permitilo en **redes privadas**
(y la red tiene que figurar como Privada, no Pública). Si la búsqueda automática no
encuentra la sala (algunas redes bloquean el broadcast), usá conexión por IP.

Protocolo: `hello` (nombre y versión), `start` (el anfitrión manda juego, opciones y
una semilla aleatoria: así el buscaminas genera el mismo tablero en las dos PCs),
`move`, `rematch`, `menu`, `chat`, `bye`. Cada lado valida las jugadas del otro con la
misma lógica.

Los juegos en tiempo real (rompemuros, motos de luz, hockey de aire, escuadrón, nebulosa, batallón) usan el motor de
`hub/realtime.py`: el anfitrión simula a 60 pasos por segundo y manda el estado
(`state`) 30 veces por segundo; el invitado manda sus entradas (`in`: las flechas que
aprieta y, si el juego tiene control continuo, la posición de su paleta o mazo, que
mueve en su PC para que responda al instante) y dibuja interpolando entre estados.

En artillería la jugada es solo ángulo, potencia y arma: las dos PCs simulan el mismo
disparo y llegan al mismo terreno. Tras cada jugada el anfitrión manda una huella del
estado (`sync`); si no coincide con la del invitado, la sala lo avisa. Mientras apuntás,
el rival ve tu cañón moverse (`peek`, que no cuenta como jugada).

En batallón el mapa no viaja por la red: las dos PCs lo generan con la misma semilla.
Cada cráter viaja como evento dentro del estado y cada estado lleva una huella del
terreno; si no coincide, la sala lo avisa.

## Código

```
main.py         punto de entrada
core/           net.py (TCP + descubrimiento UDP), fx.py (brillo y animaciones), theme.py,
                sound.py (efectos sintetizados y mezclador)
hub/app.py      menú, conexión y sala
hub/realtime.py motor de los juegos en tiempo real
games/          base.py (interfaz común), un archivo por juego, icons.py
tests/          tests de lógica de cada juego y de la red
tools/          make_icon.py (genera el ícono)
```

Agregar un juego: un archivo en `games/` con su `Logic`, su `View` y un `SPEC`,
registrado en `games/__init__.py`.

## Tests

```
python -m unittest discover -s tests
```
