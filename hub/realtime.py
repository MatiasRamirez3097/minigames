"""Motor de partidas en tiempo real.

Modelo de red (pensado para LAN):
  - El anfitrión es la autoridad: simula a 60 pasos por segundo y manda una
    foto del estado ("state") cada 2 pasos, con los eventos ocurridos.
  - El invitado manda sus entradas ("in"): las teclas que aprieta (k) y, en los
    juegos con control continuo, el estado de su control (s), que mueve en su
    propia PC para que responda al instante.
  - El invitado dibuja interpolando entre las dos últimas fotos: va un paso de
    red atrás (~33 ms) pero se ve suave, sin saltos.

Interfaz que implementa la lógica de un juego en tiempo real:
  flip_p1            True si el jugador 1 ve la cancha girada 180° (las flechas se invierten)
  interpolate        True para interpolar posiciones en el invitado
  step()             avanza un paso de simulación (solo el anfitrión)
  snapshot(events)   foto del estado para mandar; load(foto) la aplica (ValueError si es inválida)
  events             eventos pendientes del último paso: listas con el tipo primero
  local_state(p)     estado del control continuo de p (None si el juego no tiene)
  local_move(p, s, keys) -> nuevo estado tras un paso con esas flechas apretadas
  apply_local(p, s)  el anfitrión aplica el estado de control de p (validándolo)
  press(p, key)      acción al apretar una flecha (en coordenadas de la cancha), "space" o "shift"
  positions()        {clave: (x, y, ...)} de lo que se mueve, para interpolar
  event_log(ev)      (jugador o None, texto si es mío, texto si es del otro con {}) o None
  points()           puntos de la partida [p0, p1]
La vista implementa draw(positions, local) y effects(events).
"""

import time
from collections import deque

TICK = 1 / 60
SEND_EVERY = 2          # pasos de simulación entre fotos enviadas (30 por segundo)
ARROWS = ("Left", "Right", "Up", "Down")
ACTION_KEYS = ARROWS + ("space", "shift")   # teclas del motor (Espacio dispara, Shift: especial)
KEYSYM_ALIAS = {"Shift_L": "shift", "Shift_R": "shift"}


def action_key(keysym):
    """Nombre de la tecla para el motor, o None si el motor no la usa."""
    k = KEYSYM_ALIAS.get(keysym, keysym)
    return k if k in ACTION_KEYS else None
MIRROR = {"Left": "Right", "Right": "Left", "Up": "Down", "Down": "Up"}


class Runner:
    def __init__(self, app, logic, view, me, is_host, conn):
        self.app = app
        self.logic = logic
        self.view = view
        self.me = me
        self.is_host = is_host
        self.conn = conn
        self.flip = bool(getattr(logic, "flip_p1", False)) and me == 1
        self.keys = set()               # flechas apretadas, en coordenadas de la cancha
        self.running = True
        self.acc = 0.0
        self.last = time.perf_counter()
        self.since_send = 0
        self.outbox = []                # eventos a incluir en la próxima foto
        self.local = logic.local_state(me)   # control propio del invitado (predicción local)
        self.sent = None
        self.snaps = deque(maxlen=2)    # (hora de llegada, posiciones) en el invitado
        self.reported = list(logic.points())
        self.over_reported = False
        self.frame_ms = deque(maxlen=240)
        self._loop()

    # --- entrada

    def key(self, keysym, down):
        keysym = action_key(keysym)
        if keysym is None:
            return
        k = MIRROR.get(keysym, keysym) if self.flip else keysym
        if not down:
            self.keys.discard(k)
            return
        if k not in self.keys:          # la repetición automática del teclado no cuenta
            self._press(k)
        self.keys.add(k)

    def release_all(self):
        self.keys.clear()

    def _press(self, k):
        if not self.running or self.logic.over:
            return
        if self.is_host:
            self.logic.press(self.me, k)
        elif self.conn:
            self.conn.send("in", k=k)

    # --- red

    def on_input(self, msg):
        if not self.is_host or not self.running:
            return
        opp = 1 - self.me
        if msg.get("k") in ACTION_KEYS:
            self.logic.press(opp, msg["k"])
        if "s" in msg:
            self.logic.apply_local(opp, msg["s"])

    def on_state(self, snap):
        if self.is_host:
            return
        try:
            self.logic.load(snap)
        except ValueError as exc:
            self.app.log_line(f"estado inválido recibido: {exc}", "err")
            return
        self.snaps.append((time.perf_counter(), self.logic.positions()))
        events = snap.get("ev") or []
        if isinstance(events, list):
            self._events(events[:200])
        self._check_progress()

    def stop(self):
        self.running = False

    # --- bucle

    def _loop(self):
        try:
            if not self.view.canvas.winfo_exists():
                return
        except Exception:
            return
        start = time.perf_counter()
        dt = min(0.1, start - self.last)
        self.last = start
        if self.running:
            self.acc += dt
            while self.acc >= TICK:
                self.acc -= TICK
                self._tick()
        try:
            self._render(start)
        except Exception as exc:     # un cuadro roto no debe congelar la partida
            self.app.log_line(f"error al dibujar: {exc}", "err")
        spent = time.perf_counter() - start
        self.frame_ms.append(dt * 1000)
        # En la ventana y no en el canvas: si la vista se rearma (cambio de tamaño),
        # el canvas viejo se destruye y con él sus temporizadores.
        self.view.canvas.winfo_toplevel().after(max(1, int((TICK - spent) * 1000)), self._loop)

    def _tick(self):
        lg = self.logic
        if self.is_host:
            own = lg.local_state(self.me)
            if own is not None:
                lg.apply_local(self.me, lg.local_move(self.me, own, self.keys))
            lg.step()
            if lg.events:
                events, lg.events = lg.events, []
                self.outbox.extend(events)
                self._events(events)
            self.since_send += 1
            if self.since_send >= SEND_EVERY or lg.over:
                self.since_send = 0
                if self.conn:
                    self.conn.send("state", s=lg.snapshot(self.outbox))
                self.outbox = []
            self._check_progress()
        elif self.local is not None:
            # También sin teclas: el juego puede reacomodar el control (por ejemplo, al
            # cambiar el largo de la paleta).
            self.local = lg.local_move(self.me, self.local, self.keys)
            if self.local != self.sent and self.conn:
                self.sent = self.local
                self.conn.send("in", s=self.local)

    def _events(self, events):
        self.view.effects(events)
        self.app.on_realtime_events(events)

    def _check_progress(self):
        lg = self.logic
        pts = list(lg.points())
        if pts != self.reported or (lg.over and not self.over_reported):
            self.reported = pts
            if lg.over:
                self.over_reported = True
                self.running = False      # se sigue dibujando, pero ya no se simula ni se envía
            self.app.on_realtime_progress()

    # --- dibujo

    def _render(self, now):
        lg = self.logic
        if self.is_host:
            pos, local = lg.positions(), lg.local_state(self.me)
        else:
            pos = self._interpolated(now) if lg.interpolate else lg.positions()
            local = self.local
        self.view.draw(pos, local)

    def _interpolated(self, now):
        if not self.snaps:
            return self.logic.positions()
        t1, pos1 = self.snaps[-1]
        if len(self.snaps) < 2:
            return dict(pos1)
        t0, pos0 = self.snaps[0]
        a = min(1.0, (now - t1) / max(1e-3, t1 - t0))
        out = {}
        for key, v1 in pos1.items():
            v0 = pos0.get(key)
            if v0 is None:
                out[key] = v1
            else:
                out[key] = (v0[0] + (v1[0] - v0[0]) * a,
                            v0[1] + (v1[1] - v0[1]) * a) + tuple(v1[2:])
        return out

    def fps(self):
        if not self.frame_ms:
            return 0.0
        avg = sum(self.frame_ms) / len(self.frame_ms)
        return 1000 / avg if avg else 0.0
