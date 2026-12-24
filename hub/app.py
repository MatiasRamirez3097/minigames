"""Aplicación: menú, conexión y la sala donde se eligen y juegan los minijuegos.

Protocolo (mensajes JSON, uno por línea):
  hello  {name, version}                   ambos, al conectarse
  start  {game, opts, seed, starter}       anfitrión → invitado: empieza una ronda
  move   {move}                            jugada (el formato depende del juego)
  rematch                                  pedir revancha (con los dos, el anfitrión manda start)
  menu                                     anfitrión → invitado: volver al selector
  chat   {text}
  bye                                      salida voluntaria
"""

import math
import os
import queue
import random
import re
import socket
import sys
import time
import tkinter as tk

from core import net
from core.fx import mix
from core.sound import sound
from core.theme import (BG, DIM, F_BIG, F_KEY, F_LOG, F_NAME, F_OPT, F_SCORE,
                        F_SMALL, F_SUB, F_TEXT, F_TITLE, FAINT, P_COLOR, TEXT,
                        UI, WARN, spaced)
from games import BY_ID, GAMES
from hub.realtime import Runner, action_key

VERSION = "9.0"
GAME_W, GAME_H = 360, 300      # área mínima de juego; crece con la ventana
GAME_RESERVE = 112
GAME_KEYS = "1234567890qwe"    # teclas de la lista de juegos (la Q queda al lado del 1)             # alto de lo que va bajo el juego: estado, puntos y ayuda
F_LIST = (F_OPT[0], 13)   # lista de juegos del selector, un poco más chica que las opciones del menú


def resource(rel):
    """Ruta a un recurso, tanto corriendo el .py como dentro del .exe de PyInstaller."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, rel)


def clean_name(text):
    text = re.sub(r"[^\w\-. ]", "", str(text), flags=re.UNICODE).strip()
    return text[:16] or "anonimo"


class App:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("minijuegos · lan")
        self.root.configure(bg=BG)
        # Ventana grande de entrada (sin pasarse de la pantalla); el juego usa todo el lugar.
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        w, h = max(960, min(1440, int(sw * 0.9))), max(640, min(960, int(sh * 0.86)))
        self.root.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 2 - 20)}")
        self.root.minsize(960, 640)
        try:
            self._icon = tk.PhotoImage(file=resource(os.path.join("assets", "icon.png")))
            self.root.iconphoto(True, self._icon)
        except tk.TclError:
            pass

        self.events = queue.Queue()
        self.name_var = tk.StringVar(value=clean_name(socket.gethostname()))
        self.last_ip = ""

        self.state = "menu"
        self.keymap = {}
        self.pending = None      # Host o Connector en curso
        self.discovery = None
        self.found = {}          # (nombre, puerto) -> info
        self.conn = None
        self.view = None
        self.runner = None       # motor de la partida en tiempo real, si hay una

        self.status_text_label = None
        self.status_dot = None
        self.status_color = TEXT

        self.container = tk.Frame(self.root, bg=BG)
        self.container.pack(fill="both", expand=True, padx=36, pady=24)

        self.root.bind("<Key>", self._on_key)
        self.root.bind("<KeyRelease>", self._on_key_release)
        self.root.bind("<FocusOut>", self._on_focus_out)
        sound.start()
        # Indicador de sonido, siempre visible en la esquina; S lo prende y lo apaga.
        self.sound_label = tk.Label(self.root, text="", fg=DIM, bg=BG, font=F_SMALL,
                                    cursor="hand2")
        self.sound_label.bind("<Button-1>", lambda e: self.toggle_sound())
        self._sound_text()
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        self.root.after(50, self._poll)
        self.root.after(40, self._pulse)
        self.show_menu()

    def _sound_text(self):
        # Abajo a la derecha; en la sala va a la izquierda, porque a la derecha está el chat.
        if getattr(self, "state", "") == "sala":
            self.sound_label.place(relx=0.0, rely=1.0, x=12, y=-8, anchor="sw")
        else:
            self.sound_label.place(relx=1.0, rely=1.0, x=-12, y=-8, anchor="se")
        self.sound_label.configure(text="S  sonido " + ("sí" if sound.enabled else "no"),
                                   fg=DIM if sound.enabled else FAINT)
        self.sound_label.lift()

    def toggle_sound(self):
        sound.toggle()
        self._sound_text()
        if self.state == "sounds":
            self.show_sounds()               # actualizar el aviso de sonido apagado

    def run(self):
        self.root.mainloop()

    def quit(self):
        sound.stop()
        self._teardown()
        self.root.destroy()

    # ------------------------------------------------------------ utilidades UI

    def _clear(self, state, parent=None):
        for child in (parent or self.container).winfo_children():
            child.destroy()
        if parent is None:
            self.state = state
            if hasattr(self, "sound_label"):
                self._sound_text()
        self.keymap = {}
        self.status_text_label = None
        self.status_dot = None
        self.view = None
        self._stop_runner()

    def _stop_runner(self):
        if self.runner is not None:
            self.runner.stop()
            self.runner = None

    def column(self, parent=None, rely=0.5):
        """Columna centrada para las pantallas de menú."""
        col = tk.Frame(parent or self.container, bg=BG)
        col.place(relx=0.5, rely=rely, anchor="center")
        return col

    def label(self, parent, text, color=TEXT, font=F_TEXT, anchor="center", **pack):
        lbl = tk.Label(parent, text=text, fg=color, bg=BG, font=font,
                       justify="center" if anchor == "center" else "left")
        lbl.pack(anchor=anchor, **pack)
        return lbl

    def title(self, parent, text, color=TEXT):
        self.label(parent, spaced(text), color, F_SUB, pady=(0, 18))

    def button(self, parent, key, text, command, anchor="center", color=TEXT, font=F_OPT, **pack):
        """Opción: tecla tenue a la izquierda y texto; se ilumina al pasar el mouse."""
        row = tk.Frame(parent, bg=BG, cursor="hand2")
        row.pack(anchor=anchor, **pack)
        key_lbl = tk.Label(row, text=key.upper(), fg=DIM, bg=BG, font=F_KEY, width=6)
        key_lbl.pack(side="left")
        txt = tk.Label(row, text=text, fg=color, bg=BG, font=font)
        txt.pack(side="left")

        def on(_):
            key_lbl.configure(fg=P_COLOR[0])
            txt.configure(fg=mix(color, "#ffffff", 0.6))

        def off(_):
            key_lbl.configure(fg=DIM)
            txt.configure(fg=color)

        for w in (row, key_lbl, txt):
            w.bind("<Enter>", on)
            w.bind("<Leave>", off)

        def run():
            sound.play("ui_back" if key.lower() == "esc" else "ui_select")
            command()

        for w in (row, key_lbl, txt):
            w.bind("<Button-1>", lambda e: run())
        self.keymap[key.lower()] = run
        return row

    def entry(self, parent, var, width=20, justify="center", font=F_NAME):
        """Campo de texto minimalista: solo una línea debajo que se ilumina."""
        wrap = tk.Frame(parent, bg=BG)
        ent = tk.Entry(wrap, textvariable=var, width=width, font=font, fg=TEXT, bg=BG,
                       insertbackground=P_COLOR[0], relief="flat", highlightthickness=0,
                       justify=justify, selectbackground=mix(BG, P_COLOR[0], 0.4),
                       selectforeground="#ffffff")
        ent.pack(fill="x")
        line = tk.Frame(wrap, bg=DIM, height=1)
        line.pack(fill="x", pady=(2, 0))
        ent.bind("<FocusIn>", lambda e: line.configure(bg=P_COLOR[0]), add="+")
        ent.bind("<FocusOut>", lambda e: line.configure(bg=DIM), add="+")
        return wrap, ent

    def status_row(self, parent, anchor="center", **pack):
        row = tk.Frame(parent, bg=BG)
        row.pack(anchor=anchor, **pack)
        self.status_dot = tk.Label(row, text="●", fg=TEXT, bg=BG, font=(UI, 9))
        self.status_dot.pack(side="left", padx=(0, 8))
        self.status_text_label = tk.Label(row, text="", fg=TEXT, bg=BG, font=F_TEXT)
        self.status_text_label.pack(side="left")

    def set_status(self, text, color=TEXT):
        self.status_color = color
        if self.status_text_label is not None:
            self.status_text_label.configure(text=text, fg=color)

    def _pulse(self):
        if self.status_dot is not None:
            try:
                a = 0.35 + 0.65 * (0.5 + 0.5 * math.sin(time.monotonic() * 3))
                self.status_dot.configure(fg=mix(BG, self.status_color, a))
            except tk.TclError:
                self.status_dot = None
        self.root.after(40, self._pulse)

    def _on_key(self, event):
        if isinstance(event.widget, tk.Entry):
            if self.runner is not None:
                self.runner.release_all()
            if event.keysym == "Escape" and self.state == "sala":
                self.root.focus_set()
            return
        if self.runner is not None and action_key(event.keysym):
            self.runner.key(event.keysym, True)
            return
        if event.keysym in ("s", "S"):
            self.toggle_sound()
            return
        if event.keysym == "F11":
            full = not self.root.attributes("-fullscreen")
            self.root.attributes("-fullscreen", full)
            return
        if self.view is not None and self.view.keysym(event.keysym, True):
            return "break"            # que Tab no mueva el foco a otro campo
        if self.view is not None and event.char and self.view.key(event.char):
            return
        key = event.keysym.lower()
        if key == "escape":
            key = "esc"
        elif key == "return":
            key = "enter"
        elif event.char and event.char.isdigit():
            key = event.char
        action = self.keymap.get(key)
        if action:
            action()

    def _on_focus_out(self, _event):
        # Si la ventana entera pierde el foco, las teclas apretadas no van a recibir su
        # "soltar": se liberan todas. Un cambio de foco dentro de la ventana no cuenta.
        def check():
            try:
                if self.runner is not None and self.root.focus_displayof() is None:
                    self.runner.release_all()
            except (tk.TclError, KeyError):
                if self.runner is not None:
                    self.runner.release_all()
        self.root.after(30, check)

    def _on_key_release(self, event):
        if isinstance(event.widget, tk.Entry):
            return
        if self.runner is not None and action_key(event.keysym):
            self.runner.key(event.keysym, False)
        elif self.view is not None:
            self.view.keysym(event.keysym, False)

    def _teardown(self):
        """Cierra todo lo de red que esté activo."""
        if isinstance(self.pending, net.Host):
            self.pending.cancel()
        self.pending = None
        if self.discovery:
            self.discovery.stop()
            self.discovery = None
        if self.conn:
            self.conn.send("bye")
            self.conn.close()
            self.conn = None

    def to_menu(self):
        self._teardown()
        self.show_menu()

    # ------------------------------------------------------------------ menú

    def show_menu(self):
        self._clear("menu")
        col = self.column()

        from games.tateti import Logic as DemoLogic, View as DemoView
        _Demo(col, DemoLogic, DemoView).view.canvas.pack(pady=(0, 2))
        self.label(col, "minijuegos", mix(TEXT, "#ffffff", 0.4), F_TITLE)
        self.label(col, spaced("lan · p2p"), DIM, F_SUB, pady=(0, 14))

        self.label(col, "tu nombre", DIM, F_SMALL)
        wrap, ent = self.entry(col, self.name_var, 18)
        wrap.pack(pady=(2, 14))
        ent.bind("<Return>", lambda e: self.root.focus_set())

        opts = tk.Frame(col, bg=BG)
        opts.pack()
        self.button(opts, "1", "crear sala", self.start_host, anchor="w", pady=2)
        self.button(opts, "2", "buscar en la red", self.show_lobby, anchor="w", pady=2)
        self.button(opts, "3", "conectar por IP", self.show_manual, anchor="w", pady=2)
        self.button(opts, "4", "probar sonidos", self.show_sounds, anchor="w", pady=2)
        self.button(opts, "q", "salir", self.quit, anchor="w", pady=2)

        ips = net.local_ips()
        self.label(col, ips[0] if ips else "sin red detectada", FAINT if ips else WARN,
                   F_SMALL, pady=(12, 0))
        self.root.focus_set()

    def show_sounds(self):
        """Pantalla para escuchar todos los efectos, uno por uno."""
        self._clear("sounds")
        col = self.column()
        self.title(col, "sonidos")
        if not sound.ready:
            self.label(col, "preparando…", DIM, F_SMALL)
            self.root.after(200, lambda: self.state == "sounds" and self.show_sounds())
            return
        names = list(sound.bank)
        cols = 5
        grid = tk.Frame(col, bg=BG)
        grid.pack(pady=(0, 16))
        cells = []
        sel = {"i": 0}

        def paint():
            for k, lbl in enumerate(cells):
                lbl.configure(fg=P_COLOR[0] if k == sel["i"] else TEXT,
                              bg=mix(BG, P_COLOR[0], 0.12) if k == sel["i"] else BG)

        def play(k=None):
            if k is not None:
                sel["i"] = k
            paint()
            sound.play(names[sel["i"]])

        def move(dx, dy):
            i = sel["i"] + dx + dy * cols
            if 0 <= i < len(names):
                sel["i"] = i
                paint()

        for k, name in enumerate(names):
            lbl = tk.Label(grid, text=name.replace("_", " "), fg=TEXT, bg=BG, font=F_SMALL,
                           width=13, pady=3, cursor="hand2")
            lbl.grid(row=k // cols, column=k % cols, padx=2, pady=1)
            lbl.bind("<Button-1>", lambda e, k=k: play(k))
            cells.append(lbl)
        paint()
        self.label(col, "flechas elegir    enter o espacio  escuchar    S  sonido sí/no    "
                        "esc  volver", DIM, F_SMALL)
        if not sound.enabled:
            self.label(col, "el sonido está apagado: apretá S para prenderlo", WARN, F_SMALL,
                       pady=(8, 0))
        self.keymap.update({"left": lambda: move(-1, 0), "right": lambda: move(1, 0),
                            "up": lambda: move(0, -1), "down": lambda: move(0, 1),
                            "enter": play, "space": play,
                            "esc": lambda: (sound.play("ui_back"), self.to_menu())})
        self.root.focus_set()

    def my_name(self):
        name = clean_name(self.name_var.get())
        self.name_var.set(name)
        return name

    # -------------------------------------------------------------- anfitrión

    def start_host(self):
        name = self.my_name()
        self._clear("hosting")
        col = self.column()
        try:
            self.pending = net.Host(name, self.events)
        except OSError as exc:
            self.title(col, "error", WARN)
            self.label(col, "no se pudo abrir la sala", TEXT, F_OPT)
            self.label(col, str(exc), DIM, F_SMALL, pady=(4, 2))
            self.label(col, f"¿hay otra sala abierta en esta PC? (puerto {net.TCP_PORT})",
                       DIM, F_SMALL, pady=(0, 28))
            self.button(col, "esc", "volver", self.to_menu)
            return

        self.title(col, "anfitrión", P_COLOR[0])
        self.label(col, "tu oponente se conecta a", DIM, F_TEXT)
        ips = net.local_ips()
        if ips:
            for ip in ips:
                self.label(col, ip, P_COLOR[0], F_BIG, pady=(4, 0))
        else:
            self.label(col, "no se detectó ninguna red", WARN, F_OPT)
        self.label(col, "o te encuentra buscando en la red", DIM, F_SMALL, pady=(6, 30))
        self.status_row(col, pady=(0, 30))
        self.set_status("esperando oponente", TEXT)
        self.label(col, "si Windows pregunta por el firewall, permití el acceso en redes privadas",
                   FAINT, F_SMALL, pady=(0, 26))
        self.button(col, "esc", "cancelar", self.to_menu)

    # ------------------------------------------------------------------ lobby

    def show_lobby(self):
        self.my_name()
        self._clear("lobby")
        self.found = {}
        col = self.column()
        self.title(col, "salas en la red")
        try:
            self.discovery = net.Discovery(self.events)
        except OSError as exc:
            self.label(col, f"no se pudo escuchar la red: {exc}", WARN, F_SMALL)
        self.status_row(col, pady=(0, 20))
        self.set_status("buscando", TEXT)
        self.lobby_list = tk.Frame(col, bg=BG)
        self.lobby_list.pack(pady=(0, 28))
        footer = tk.Frame(col, bg=BG)
        footer.pack()
        self.button(footer, "i", "conectar por IP", self.show_manual, anchor="w", pady=3)
        self.button(footer, "esc", "volver", self.to_menu, anchor="w", pady=3)
        self._render_lobby()
        self.root.after(1000, self._lobby_tick)

    def _lobby_tick(self):
        if self.state != "lobby":
            return
        now = time.monotonic()
        stale = [k for k, v in self.found.items() if now - v["seen"] > 4]
        for k in stale:
            del self.found[k]
        if stale:
            self._render_lobby()
        self.root.after(1000, self._lobby_tick)

    def _on_found(self, info):
        key = (info["name"], info["port"])
        prev = self.found.get(key)
        # Si el anfitrión está en esta misma PC llega por loopback y por la LAN:
        # preferimos mostrar la IP de la LAN.
        if prev and info["ip"].startswith("127.") and not prev["ip"].startswith("127."):
            prev["seen"] = time.monotonic()
            return
        is_new = prev is None or prev["ip"] != info["ip"]
        self.found[key] = {**info, "seen": time.monotonic()}
        if is_new:
            self._render_lobby()

    def _render_lobby(self):
        for child in self.lobby_list.winfo_children():
            child.destroy()
        for k in [str(i) for i in range(1, 10)]:
            self.keymap.pop(k, None)
        if not self.found:
            self.label(self.lobby_list, "todavía nada…", FAINT, F_OPT)
            return
        for n, info in enumerate(list(self.found.values())[:9], start=1):
            row = self.button(self.lobby_list, str(n), info["name"],
                              lambda i=info: self.connect(i["ip"], i["port"]),
                              anchor="w", pady=3)
            tk.Label(row, text=f"   {info['ip']}", fg=DIM, bg=BG, font=F_SMALL).pack(side="left")

    # ------------------------------------------------------------ IP manual

    def show_manual(self):
        self.my_name()
        self._teardown()
        self._clear("manual")
        col = self.column()
        self.title(col, "conectar")
        self.label(col, "IP del anfitrión", DIM, F_SMALL)
        var = tk.StringVar(value=self.last_ip)
        wrap, ent = self.entry(col, var, 20, font=F_BIG)
        wrap.pack(pady=(2, 10))
        self.manual_error = self.label(col, "", WARN, F_SMALL, pady=(0, 24))

        def submit(_=None):
            text = var.get().strip()
            host, _, port = text.partition(":")
            if not host:
                self.manual_error.configure(text="escribí una IP, por ejemplo 192.168.1.15")
                return
            try:
                port = int(port) if port else net.TCP_PORT
            except ValueError:
                self.manual_error.configure(text="puerto inválido")
                return
            self.last_ip = text
            self.connect(host, port)

        ent.bind("<Return>", submit)
        ent.bind("<Escape>", lambda e: self.to_menu())
        self.label(col, "enter  conectar      esc  volver", DIM, F_SMALL)
        ent.focus_set()

    # ------------------------------------------------------------- conectar

    def connect(self, ip, port):
        self._teardown()
        self._clear("connecting")
        col = self.column()
        self.title(col, "conectando")
        self.label(col, ip, P_COLOR[1], F_BIG, pady=(0, 24))
        self.status_row(col, pady=(0, 28))
        self.set_status("esperando respuesta", TEXT)
        self.button(col, "esc", "cancelar", self.to_menu)
        self.pending = net.Connector(ip, port, self.events)

    def _on_connect_error(self, message):
        self._clear("connect_error")
        col = self.column()
        self.title(col, "sin conexión", WARN)
        self.label(col, message, TEXT, F_TEXT, pady=(0, 28))
        opts = tk.Frame(col, bg=BG)
        opts.pack()
        self.button(opts, "3", "probar otra IP", self.show_manual, anchor="w", pady=3)
        self.button(opts, "2", "buscar en la red", self.show_lobby, anchor="w", pady=3)
        self.button(opts, "esc", "menú", self.to_menu, anchor="w", pady=3)

    # ------------------------------------------------------------------- sala

    def open_sala(self, conn, ip, is_host):
        self.pending = None
        self.conn = conn
        self.is_host = is_host
        self.me = 0 if is_host else 1
        self.opp = 1 - self.me
        self.names = ["…", "…"]
        self.names[self.me] = self.my_name()
        self.ready = False            # handshake completo
        self.peer_gone = False
        self.esc_armed_until = 0
        self.scores = {g.id: [0, 0, 0] for g in GAMES}   # victorias p0, p1, empates
        self.rounds = {g.id: 0 for g in GAMES}
        self.best = {g.id: 0 for g in GAMES}     # juegos cooperativos: mejor progreso
        self.spec = GAMES[0]
        self.opt_idx = {g.id: g.default_idx() for g in GAMES}
        self.logic = None
        self.mode = None              # "selector" o "game"

        self._clear("sala")

        head = tk.Frame(self.container, bg=BG)
        head.pack(fill="x")
        self.me_label = tk.Label(head, text="", fg=P_COLOR[self.me], bg=BG, font=F_NAME)
        self.me_label.pack(side="left", anchor="n")
        self.opp_label = tk.Label(head, text="", fg=P_COLOR[self.opp], bg=BG, font=F_NAME)
        self.opp_label.pack(side="right", anchor="n")
        mid = tk.Frame(head, bg=BG)
        mid.pack(side="top")
        self.game_label = tk.Label(mid, text="", fg=DIM, bg=BG, font=F_SUB)
        self.game_label.pack()
        self.score_label = tk.Label(mid, text="", fg=TEXT, bg=BG, font=F_SCORE)
        self.score_label.pack()
        self.round_label = tk.Label(mid, text="", fg=DIM, bg=BG, font=F_SMALL)
        self.round_label.pack()

        body = tk.Frame(self.container, bg=BG)
        body.pack(fill="both", expand=True, pady=(8, 0))

        right = tk.Frame(body, bg=BG, width=330)
        right.pack(side="right", fill="y")
        right.pack_propagate(False)
        self.label(right, spaced("registro"), DIM, F_SUB, anchor="w", pady=(0, 8))
        # El chat se empaqueta abajo primero para que el registro no lo empuje fuera.
        self.chat_var = tk.StringVar()
        wrap, self.chat_entry = self.entry(right, self.chat_var, 30, justify="left", font=F_TEXT)
        wrap.pack(side="bottom", fill="x", pady=(0, 6))
        tk.Label(right, text="mensaje", fg=DIM, bg=BG, font=F_SMALL).pack(
            side="bottom", anchor="w", pady=(10, 0))
        self.log = tk.Text(right, bg=BG, fg=TEXT, font=F_LOG, relief="flat",
                           highlightthickness=0, wrap="word", height=10,
                           state="disabled", cursor="arrow", spacing1=3,
                           selectbackground=FAINT)
        self.log.pack(fill="both", expand=True)
        for tag, color in (("dim", DIM), ("faint", FAINT), ("sys", TEXT), ("err", WARN),
                           ("p0", P_COLOR[0]), ("p1", P_COLOR[1])):
            self.log.tag_configure(tag, foreground=color)
        self.chat_entry.bind("<Return>", self._send_chat)

        self.main = tk.Frame(body, bg=BG)
        self.main.pack(side="left", fill="both", expand=True, padx=(0, 30))
        self.resize_timer = None
        self.main.bind("<Configure>", self._on_main_resize)

        self.log_line(f"conectado con {ip}", "dim")
        self.conn.send("hello", name=self.my_name(), version=VERSION)
        self._clear_main()
        col = self.column(self.main, rely=0.4)
        self.status_row(col)
        self.set_status("sincronizando", TEXT)
        self._sala_keys()
        self.refresh_header()

    def _sala_keys(self):
        self.keymap["esc"] = self._esc_in_sala
        self.keymap["t"] = self.chat_entry.focus_set

    def _clear_main(self):
        if self.view is not None:
            self.view.canvas.destroy()
        self._clear("sala", self.main)
        self._sala_keys()

    def pname(self, p):
        return self.names[p]

    def log_line(self, text, tag="sys"):
        if tag == "err" and not getattr(self, "peer_gone", False):
            sound.play("error")
        stamp = time.strftime("%H:%M")
        self.log.configure(state="normal")
        self.log.insert("end", f"{stamp}   ", "faint")
        self.log.insert("end", text + "\n", tag)
        self.log.see("end")
        self.log.configure(state="disabled")

    def refresh_header(self):
        me, opp = self.me, self.opp
        self.me_label.configure(text=f"{self.pname(me)}")
        self.opp_label.configure(text=f"{self.pname(opp)}")
        if self.mode == "game" and self.spec.coop and self.logic is not None:
            self.game_label.configure(text=spaced(self.spec.name))
            self.score_label.configure(text=self.logic.header_text())
            best = self.best[self.spec.id]
            extra = f"     mejor: {self.spec.Logic.progress_label(best)}" if best else ""
            self.round_label.configure(text=spaced(f"partida {self.rounds[self.spec.id]}") + extra)
        elif self.mode == "game":
            sc = self.scores[self.spec.id]
            self.game_label.configure(text=spaced(self.spec.name))
            self.score_label.configure(text=f"{sc[me]}   ·   {sc[opp]}")
            extra = f"     empates {sc[2]}" if sc[2] else ""
            self.round_label.configure(text=spaced(f"ronda {self.rounds[self.spec.id]}") + extra)
        else:
            wins = [sum(s[p] for s in self.scores.values()) for p in (0, 1)]
            self.game_label.configure(text=spaced("sala"))
            self.score_label.configure(text=f"{wins[me]}   ·   {wins[opp]}")
            self.round_label.configure(text="victorias totales")

    def _esc_in_sala(self):
        if self.peer_gone or time.monotonic() < self.esc_armed_until:
            self.to_menu()
            return
        self.esc_armed_until = time.monotonic() + 2
        self.log_line("esc otra vez para salir de la sala", "dim")

    # --------------------------------------------------------------- selector

    def show_selector(self):
        self.mode = "selector"
        self.logic = None
        self.me_rematch = self.opp_rematch = False
        self._clear_main()
        self.refresh_header()
        col = self.column(self.main, rely=0.5)
        self.root.after(20, lambda: self._fit_column(col))

        if self.peer_gone:
            self.status_row(col, pady=(0, 10))
            self.set_status("conexión terminada", WARN)
            self.label(col, "esc  volver al menú", DIM, F_SMALL)
            return

        if self.is_host:
            text, color = "elegí un juego", P_COLOR[self.me]
        else:
            text, color = f"{self.pname(self.opp)} está eligiendo", P_COLOR[self.opp]
        self.label(col, spaced(text), color, F_SUB, pady=(0, 8))

        top = tk.Frame(col, bg=BG)
        top.pack(anchor="w")
        games_box = tk.Frame(top, bg=BG)
        games_box.pack(side="left", anchor="n")
        if self.is_host and self.spec.icon:
            size = 120
            preview = tk.Canvas(top, width=size, height=size, bg=BG, highlightthickness=0)
            preview.pack(side="left", anchor="n", padx=(36, 0), pady=(8, 0))
            self.spec.icon(preview, size)
        half = (len(GAMES) + 1) // 2              # la lista va en dos columnas
        list_cols = [tk.Frame(games_box, bg=BG) for _ in range(2)]
        list_cols[0].pack(side="left", anchor="n")
        list_cols[1].pack(side="left", anchor="n", padx=(18, 0))
        for n, spec in enumerate(GAMES, start=1):
            box = list_cols[0 if n <= half else 1]
            sc = self.scores[spec.id]
            selected = self.is_host and spec is self.spec
            color = P_COLOR[self.me] if selected else (TEXT if self.is_host else DIM)
            if self.is_host:
                row = self.button(box, GAME_KEYS[n - 1], spec.name,
                                  lambda s=spec: self._select_game(s),
                                  anchor="w", color=color, font=F_LIST, pady=(0, 0))
            else:
                row = tk.Frame(box, bg=BG)
                row.pack(anchor="w", pady=(0, 0))
                tk.Label(row, text="", bg=BG, font=F_KEY, width=6).pack(side="left")
                tk.Label(row, text=spec.name, fg=color, bg=BG, font=F_LIST).pack(side="left")
            if spec.coop:
                best = self.best[spec.id]
                record = f"   mejor: {spec.Logic.progress_label(best)}" if best else ""
            else:
                record = f"   {sc[self.me]} · {sc[self.opp]}" if sum(sc) else ""
            tk.Label(row, text=record, fg=DIM, bg=BG, font=F_SMALL).pack(side="left")

        if not self.is_host:
            self.status_row(col, pady=(26, 0))
            self.set_status("esperando", TEXT)
            return

        sub = tk.Frame(col, bg=BG)
        sub.pack(anchor="w", pady=(8, 0))
        tk.Label(sub, text="", bg=BG, font=F_KEY, width=6).pack(side="left")
        tk.Label(sub, text=self.spec.blurb, fg=DIM, bg=BG, font=F_SMALL).pack(side="left")

        opts = tk.Frame(col, bg=BG)
        opts.pack(anchor="w", pady=(4, 0))
        idx = self.opt_idx[self.spec.id]
        for key, opt in zip("zxcv", self.spec.options):
            value = opt.choices[idx[opt.key]][0]
            row = self.button(opts, key, f"‹ {value} ›", lambda o=opt: self._cycle_option(o),
                              anchor="w", font=F_TEXT, pady=1)
            tk.Label(row, text=f"   {opt.label}", fg=DIM, bg=BG, font=F_SMALL).pack(side="left")
        self.button(col, "enter", "jugar", lambda: self.host_start(self.spec),
                    anchor="w", color=P_COLOR[self.me], pady=(10, 0))

    def _fit_column(self, col):
        """Si la columna no entra centrada, la pega arriba para que no se corte el título."""
        try:
            if col.winfo_reqheight() > self.main.winfo_height():
                col.place_configure(rely=0, anchor="n")
        except tk.TclError:
            pass

    def _select_game(self, spec):
        if self.spec is spec:
            self.host_start(spec)   # segundo clic sobre el mismo juego: jugar
            return
        self.spec = spec
        self.show_selector()

    def _cycle_option(self, opt):
        idx = self.opt_idx[self.spec.id]
        idx[opt.key] = (idx[opt.key] + 1) % len(opt.choices)
        self.show_selector()

    def host_start(self, spec):
        if not self.is_host or not self.ready or self.peer_gone:
            return
        idx = dict(self.opt_idx[spec.id])
        seed = random.getrandbits(31)
        starter = self.rounds[spec.id] % 2
        self.conn.send("start", game=spec.id, opts=idx, seed=seed, starter=starter)
        self.apply_start(spec, idx, seed, starter)

    # ---------------------------------------------------------------- partida

    def apply_start(self, spec, idx, seed, starter):
        self.spec = spec
        self.opt_idx[spec.id] = dict(idx)
        self.rounds[spec.id] += 1
        self.logic = spec.Logic(spec.values(idx), seed, starter)
        self.round_scored = False
        self.me_rematch = self.opp_rematch = False
        self.mode = "game"
        sound.play("start")

        self._clear_main()
        self.game_area = self._game_area()
        self.view = spec.View(self.main, self.logic, self.me, self.try_move, *self.game_area)
        self.view.canvas.pack(pady=(4, 0))
        self.status_row(self.main, pady=(8, 0))
        self.info_label = tk.Label(self.main, text="", fg=TEXT, bg=BG, font=F_TEXT)
        self.info_label.pack()
        self.hint_label = tk.Label(self.main, text="", fg=DIM, bg=BG, font=F_SMALL)
        self.hint_label.pack(pady=(2, 0))
        self.keymap["r"] = self.request_rematch
        self.keymap["m"] = self.host_menu
        self.view.on_peek = self._send_peek
        self.view.on_log = self._log_entry
        self.peek_pending = self.peek_sent = None
        self.peek_timer = None
        self.desync_warned = False
        if spec.realtime:
            self.runner = Runner(self, self.logic, self.view, self.me, self.is_host, self.conn)

        opts = spec.describe(idx)
        who = "" if spec.realtime else f"  ·  empieza {self.pname(starter)}"
        self.log_line(f"{spec.name}{'  ·  ' + opts if opts else ''}  ·  ronda {self.rounds[spec.id]}"
                      + who, "dim")
        self.refresh()
        self.root.focus_set()

    # ---------------------------------------------------- tamaño del área de juego

    def _game_area(self):
        self.root.update_idletasks()
        w = self.main.winfo_width()
        h = self.main.winfo_height() - GAME_RESERVE
        return max(GAME_W, w), max(GAME_H, h)

    def _on_main_resize(self, _event):
        if self.resize_timer is not None:
            self.root.after_cancel(self.resize_timer)
        self.resize_timer = self.root.after(250, self._fit_view)

    def _fit_view(self):
        """Si la ventana cambió de tamaño, rearma la vista del juego para el lugar nuevo."""
        self.resize_timer = None
        if self.mode != "game" or self.view is None or not self.main.winfo_exists():
            return
        area = self._game_area()
        if max(abs(a - b) for a, b in zip(area, self.game_area)) < 16:
            return
        if self.view.animating:                  # no cortar un disparo a la mitad
            self.resize_timer = self.root.after(300, self._fit_view)
            return
        old = self.view
        new = self.spec.View(self.main, self.logic, self.me, self.try_move, *area)
        # Lo que la vista guarda y no está en la lógica: marcas del buscaminas, puntería.
        for attr in ("marks", "angle", "power", "weapon", "peeked"):
            if hasattr(old, attr) and hasattr(new, attr):
                setattr(new, attr, getattr(old, attr))
        new.on_peek, new.on_log = old.on_peek, old.on_log
        new.set_enabled(old.enabled)
        old.canvas.destroy()
        new.canvas.pack(pady=(4, 0), before=self.main.winfo_children()[0])
        self.view, self.game_area = new, area
        if self.runner is not None:
            self.runner.view = new
        new.redraw()
        self.refresh()

    def refresh(self):
        self.refresh_header()
        if self.mode != "game":
            return
        lg, me, opp = self.logic, self.me, self.opp
        pts = lg.points()
        info = f"{pts[me]}  ·  {pts[opp]}" if pts else ""
        extra = lg.info()
        self.info_label.configure(text=f"{info}{'     ' if info and extra else ''}{extra}")

        menu_hint = "   ·   M juegos" if self.is_host else ""
        if self.view.animating and not self.peer_gone:
            self.set_status("disparo en curso", TEXT)
            self.hint_label.configure(text="T mensaje" + menu_hint + "   ·   esc salir")
            return
        if self.peer_gone:
            self.set_status("conexión terminada", WARN)
            self.hint_label.configure(text="esc  volver al menú")
        elif lg.over:
            if self.spec.coop:
                self.set_status(lg.result_text(), P_COLOR[me] if lg.won else TEXT)
            elif lg.winner == me:
                self.set_status("ganaste", P_COLOR[me])
            elif lg.winner == opp:
                self.set_status(f"ganó {self.pname(opp)}", P_COLOR[opp])
            else:
                self.set_status("empate", TEXT)
            if self.me_rematch:
                hint = f"esperando a {self.pname(opp)}…"
            elif self.opp_rematch:
                hint = f"{self.pname(opp)} quiere revancha  ·  R aceptar"
            else:
                hint = "R revancha"
            self.hint_label.configure(text=hint + menu_hint + "   ·   esc salir")
        else:
            if self.spec.realtime:
                self.set_status("a jugar", P_COLOR[me])
            elif lg.turn == me:
                self.set_status("tu turno", P_COLOR[me])
            else:
                self.set_status(f"turno de {self.pname(opp)}", P_COLOR[opp])
            game_hint = f"{self.view.hint}   ·   " if self.view.hint else ""
            self.hint_label.configure(text=game_hint + "T mensaje" + menu_hint + "   ·   esc salir")

    def try_move(self, move):
        if self.mode != "game" or not self.ready or self.peer_gone:
            return
        if not self.logic.play(move, self.me):
            return
        self.conn.send("move", move=move)
        self._send_sync()
        self.view.moved(move, self.me)
        self._after_move_when_idle()

    def _after_move_when_idle(self):
        """Si la jugada se está animando, el resultado se muestra cuando termina."""
        if self.view.animating:
            self.view.on_idle = self._after_move
            self.refresh()
        else:
            self._after_move()

    def _send_sync(self):
        # El anfitrión manda una huella del estado tras cada jugada en los juegos que
        # simulan física por su cuenta; el invitado la compara con la suya.
        if self.is_host and self.conn and hasattr(self.logic, "digest"):
            self.conn.send("sync", n=self.logic.nmoves, h=self.logic.digest())

    def _send_peek(self, data):
        """Vista previa para el rival, como mucho 20 veces por segundo."""
        self.peek_pending = data
        if self.peek_timer is None:
            self._flush_peek()

    def _flush_peek(self):
        self.peek_timer = None
        if self.peek_pending is None or self.peek_pending == self.peek_sent:
            return
        if self.conn and not self.peer_gone and self.mode == "game":
            self.conn.send("peek", d=self.peek_pending)
        self.peek_sent = self.peek_pending
        self.peek_timer = self.root.after(50, self._flush_peek)

    def _log_entry(self, entry):
        if entry is None:
            return
        player, mine, other = entry
        if player is None:
            self.log_line(mine, "sys")
        elif player == self.me:
            self.log_line(mine, f"p{player}")
        else:
            self.log_line(other.format(self.pname(player)), f"p{player}")

    def _after_move(self):
        lg = self.logic
        if lg.over and not self.round_scored:
            self.round_scored = True
            sc = self.scores[self.spec.id]
            if self.spec.coop:
                self.best[self.spec.id] = max(self.best[self.spec.id], lg.progress())
                sound.play("win" if lg.won else "lose")
                self.log_line(lg.result_text(), "sys")
            elif lg.winner is None:
                sc[2] += 1
                sound.play("draw")
                self.log_line("empate", "sys")
            else:
                sc[lg.winner] += 1
                sound.play("win" if lg.winner == self.me else "lose")
                who = ("ganaste la partida" if lg.winner == self.me
                       else f"{self.pname(lg.winner)} gana la partida")
                self.log_line(who, f"p{lg.winner}")
        self.refresh()

    # ---------------------------------------------------- partida en tiempo real

    def on_realtime_events(self, events):
        if self.spec.coop and events:
            self.refresh_header()       # la oleada o las vidas pueden haber cambiado
        for ev in events:
            if not isinstance(ev, list) or not ev:
                continue
            try:
                entry = self.logic.event_log(ev)
            except (TypeError, ValueError, IndexError):
                entry = None
            self._log_entry(entry)

    def on_realtime_progress(self):
        self._after_move()

    def request_rematch(self):
        if (self.mode != "game" or not self.ready or self.peer_gone
                or not self.logic.over or self.me_rematch):
            return
        self.me_rematch = True
        self.conn.send("rematch")
        self.log_line("pediste revancha", "dim")
        self._maybe_rematch()

    def _maybe_rematch(self):
        if self.me_rematch and self.opp_rematch and self.is_host:
            self.host_start(self.spec)
        else:
            self.refresh()

    def host_menu(self):
        if not self.is_host or self.peer_gone or self.mode != "game":
            return
        self.conn.send("menu")
        self.show_selector()

    def _send_chat(self, _=None):
        text = self.chat_var.get().strip()[:200]
        self.chat_var.set("")
        if not text or self.peer_gone or not self.conn:
            return
        self.conn.send("chat", text=text)
        self.log_line(f"{self.my_name()}: {text}", f"p{self.me}")

    # --------------------------------------------------- mensajes del oponente

    def _on_message(self, msg):
        kind = msg["type"]
        if kind == "hello":
            if self.ready:
                return
            version = str(msg.get("version", "?"))
            self.names[self.opp] = clean_name(msg.get("name", ""))
            if version != VERSION:
                self._peer_lost(f"{self.pname(self.opp)} usa la versión {version} "
                                f"(vos la {VERSION}): actualicen los dos al mismo .exe")
                return
            self.ready = True
            sound.play("connect")
            self.log_line(f"{self.pname(self.opp)} entró a la sala", f"p{self.opp}")
            self.show_selector()
        elif not self.ready:
            return
        elif kind == "start":
            if self.is_host:
                return
            spec = BY_ID.get(msg.get("game"))
            idx, seed, starter = msg.get("opts"), msg.get("seed"), msg.get("starter")
            if (spec is None or not spec.valid_idx(idx) or not isinstance(seed, int)
                    or starter not in (0, 1)):
                self.log_line("el anfitrión pidió un juego desconocido (¿versiones distintas?)", "err")
                return
            self.apply_start(spec, idx, seed, starter)
        elif kind == "move":
            if self.mode != "game":
                return
            move = msg.get("move")
            if self.logic.play(move, self.opp):
                self._send_sync()
                self.view.moved(move, self.opp)
                self._after_move_when_idle()
            else:
                self.log_line(f"jugada inválida recibida ({move!r}), ignorada", "err")
        elif kind == "peek":
            if self.mode == "game" and self.view is not None:
                self.view.peek(msg.get("d"))
        elif kind == "sync":
            if self.is_host or self.mode != "game" or not hasattr(self.logic, "digest"):
                return
            if msg.get("n") == self.logic.nmoves and msg.get("h") != self.logic.digest():
                if not self.desync_warned:
                    self.desync_warned = True
                    self.log_line("las dos PCs quedaron con estados distintos: "
                                  "volvé a la lista de juegos y empiecen otra ronda", "err")
        elif kind in ("state", "in"):
            if self.mode != "game" or self.runner is None:
                return
            if kind == "state" and isinstance(msg.get("s"), dict):
                self.runner.on_state(msg["s"])
            elif kind == "in":
                self.runner.on_input(msg)
        elif kind == "rematch":
            if self.mode == "game" and self.logic.over and not self.opp_rematch:
                self.opp_rematch = True
                if not self.me_rematch:
                    sound.play("chat")
                    self.log_line(f"{self.pname(self.opp)} quiere revancha", f"p{self.opp}")
                self._maybe_rematch()
        elif kind == "menu":
            if not self.is_host:
                self.show_selector()
        elif kind == "chat":
            text = str(msg.get("text", ""))[:200].replace("\n", " ")
            if text:
                sound.play("chat")
                self.log_line(f"{self.pname(self.opp)}: {text}", f"p{self.opp}")
        elif kind == "bye":
            self._peer_lost(f"{self.pname(self.opp)} salió de la sala")

    def _peer_lost(self, reason):
        if self.peer_gone:
            return
        self.peer_gone = True
        sound.play("peer_left")
        if self.conn:
            self.conn.close()
            self.conn = None
        self.log_line(reason, "err")
        if self.runner is not None:
            self.runner.stop()
            self.runner.conn = None
        if self.mode == "game":
            self.view.set_enabled(False)
            self.refresh()
        else:
            self.show_selector()

    # ------------------------------------------------------- bucle de eventos

    def _poll(self):
        try:
            while True:
                kind, src, data = self.events.get_nowait()
                self._dispatch(kind, src, data)
        except queue.Empty:
            pass
        self.root.after(50, self._poll)

    def _dispatch(self, kind, src, data):
        if kind == "connected":
            conn, ip = data
            if src is self.pending and self.state in ("hosting", "connecting"):
                self.open_sala(conn, ip, is_host=isinstance(src, net.Host))
            else:
                conn.close()  # llegó tarde: el usuario ya canceló
        elif kind == "error":
            if src is self.pending and self.state == "connecting":
                self.pending = None
                self._on_connect_error(data)
        elif kind == "found":
            if src is self.discovery and self.state == "lobby":
                self._on_found(data)
        elif kind == "msg":
            if src is self.conn and self.state == "sala":
                self._on_message(data)
        elif kind == "disconnected":
            if src is self.conn and self.state == "sala":
                self._peer_lost("se perdió la conexión con el oponente")


class _Demo:
    """Tablerito del menú que se juega solo, en bucle."""

    MOVES = [(4, 0), (0, 1), (2, 0), (8, 1), (6, 0)]

    def __init__(self, parent, Logic, View):
        self.Logic = Logic
        self.logic = Logic({}, 0, 0)
        self.view = View(parent, self.logic, -1, lambda m: None, 124, 124)
        self.view.lw = 2
        self.view.fx.motes = []
        self.step = 0
        self.view.canvas.after(900, self._next)

    def _next(self):
        try:
            if not self.view.canvas.winfo_exists():
                return
        except tk.TclError:
            return
        if self.step < len(self.MOVES):
            move, player = self.MOVES[self.step]
            self.logic.play(move, player)
            self.view.moved(move, player)
            self.step += 1
            delay = 2600 if self.logic.over else 650
        else:
            self.logic = self.Logic({}, 0, 0)
            self.view.logic = self.logic
            self.view.placed_at.clear()
            self.view.win_at = None
            self.view.t0 = time.monotonic()
            self.step = 0
            delay = 1100
        self.view.canvas.after(delay, self._next)
