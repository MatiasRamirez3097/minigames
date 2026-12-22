"""Motor de partidas en tiempo real.

Modelo de red (pensado para LAN):
  - El anfitrión es la autoridad: simula a 60 pasos por segundo y manda una
    foto del estado ("state") cada 2 pasos, con los eventos ocurridos.
  - Cada jugador mueve su propia paleta en su PC, así responde al instante.
    El invitado manda la posición de su paleta ("pad") y el pedido de lanzar
    ("launch"); el anfitrión la acota a la cancha y la usa para los choques.
  - El invitado dibuja interpolando entre las dos últimas fotos: va un paso de
    red atrás (~33 ms) pero se ve suave, sin saltos.
"""

import time
from collections import deque

TICK = 1 / 60
SEND_EVERY = 2          # pasos de simulación entre fotos enviadas (30 por segundo)
ARROWS = ("Left", "Right", "Up")


class Runner:
    def __init__(self, app, logic, view, me, is_host, conn):
        self.app = app
        self.logic = logic
        self.view = view
        self.me = me
        self.is_host = is_host
        self.conn = conn
        self.keys = set()
        self.running = True
        self.acc = 0.0
        self.last = time.perf_counter()
        self.since_send = 0
        self.outbox = []                # eventos a incluir en la próxima foto
        self.local_x = logic.pad_x[me]  # paleta propia del invitado (predicción local)
        self.sent_x = None
        self.snaps = deque(maxlen=2)    # (hora de llegada, balls, pads) en el invitado
        self.reported_goals = list(logic.goals)
        self.over_reported = False
        self.frame_ms = deque(maxlen=240)
        self._loop()

    # --- entrada

    def key(self, keysym, down):
        if keysym not in ARROWS:
            return
        if not down:
            self.keys.discard(keysym)
            return
        if keysym == "Up" and "Up" not in self.keys:
            self._launch()
        self.keys.add(keysym)

    def release_all(self):
        self.keys.clear()

    def _launch(self):
        if not self.running or self.logic.over:
            return
        if self.is_host:
            self.logic.launch(self.me)
        elif self.conn:
            self.conn.send("launch")

    def direction(self):
        d = ("Right" in self.keys) - ("Left" in self.keys)
        # El jugador 1 ve la cancha girada 180°: su izquierda es la derecha lógica.
        return -d if self.me == 1 else d

    # --- red

    def on_pad(self, x):
        if self.is_host:
            self.logic.set_paddle(1 - self.me, x)

    def on_launch(self):
        if self.is_host and self.running:
            self.logic.launch(1 - self.me)

    def on_state(self, snap):
        if self.is_host:
            return
        try:
            self.logic.load(snap)
        except ValueError as exc:
            self.app.log_line(f"estado inválido recibido: {exc}", "err")
            return
        balls = {b.id: (b.x, b.y, b.owner, b.held) for b in self.logic.balls}
        pads = [(self.logic.pad_x[p], self.logic.pad_w[p]) for p in (0, 1)]
        self.snaps.append((time.perf_counter(), balls, pads))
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
        self.view.canvas.after(max(1, int((TICK - spent) * 1000)), self._loop)

    def _tick(self):
        lg = self.logic
        d = self.direction()
        if self.is_host:
            if d:
                lg.move_paddle(self.me, d)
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
            if lg.over:
                self.running = False
        else:
            # También se reacomoda sin teclas: la paleta puede cambiar de largo.
            self.local_x = lg.paddle_after(self.me, self.local_x, d)
            if self.local_x != self.sent_x and self.conn:
                self.sent_x = self.local_x
                self.conn.send("pad", x=round(self.local_x, 1))

    def _events(self, events):
        self.view.effects(events, self.app.pname)
        self.app.on_realtime_events(events)

    def _check_progress(self):
        lg = self.logic
        if lg.goals != self.reported_goals or (lg.over and not self.over_reported):
            self.reported_goals = list(lg.goals)
            if lg.over:
                self.over_reported = True
                self.running = False      # se sigue dibujando, pero ya no se simula ni se envía
            self.app.on_realtime_progress()

    # --- dibujo

    def _render(self, now):
        lg = self.logic
        if self.is_host:
            balls = [(b.id, b.x, b.y, b.owner) for b in lg.balls]
            pads = [(lg.pad_x[p], lg.pad_w[p]) for p in (0, 1)]
        else:
            balls, pads = self._interpolated(now)
            # La paleta propia se dibuja donde la tiene el jugador, sin esperar a la red.
            pads[self.me] = (self.local_x, lg.pad_w[self.me])
        self.view.draw(balls, pads)

    def _interpolated(self, now):
        lg = self.logic
        if not self.snaps:
            return [], [(lg.pad_x[p], lg.pad_w[p]) for p in (0, 1)]
        t1, balls1, pads1 = self.snaps[-1]
        if len(self.snaps) < 2:
            return self._held_fix(balls1, {}, 1.0), list(pads1)
        t0, balls0, pads0 = self.snaps[0]
        span = max(1e-3, t1 - t0)
        a = min(1.0, (now - t1) / span)
        pads = [(p0[0] + (p1[0] - p0[0]) * a, p1[1]) for p0, p1 in zip(pads0, pads1)]
        return self._held_fix(balls1, balls0, a), pads

    def _held_fix(self, balls1, balls0, a):
        out = []
        for bid, (x1, y1, owner, held) in balls1.items():
            if held and owner == self.me:
                # Bola en la paleta propia: acompaña la paleta local.
                out.append((bid, *self.logic.held_pos(owner, self.local_x), owner))
                continue
            prev = balls0.get(bid)
            if prev is None:
                out.append((bid, x1, y1, owner))
            else:
                x0, y0 = prev[0], prev[1]
                out.append((bid, x0 + (x1 - x0) * a, y0 + (y1 - y0) * a, owner))
        return out

    def fps(self):
        if not self.frame_ms:
            return 0.0
        avg = sum(self.frame_ms) / len(self.frame_ms)
        return 1000 / avg if avg else 0.0
