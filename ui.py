"""Interfaz minimalista de líneas de luz con tkinter."""

import math
import os
import queue
import re
import socket
import sys
import time
import tkinter as tk

import net
from fx import BG, DIM, FAINT, GRID, MARK_COLOR, TEXT, WARN, X_COLOR, O_COLOR, BoardView, mix
from game import Game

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

VERSION = "2.0"
BOARD = 360


def resource(rel):
    """Ruta a un recurso, tanto corriendo el .py como dentro del .exe de PyInstaller."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel)


def spaced(text):
    return "  ".join(text) if len(text) < 10 else " ".join(text)


def clean_name(text):
    text = re.sub(r"[^\w\-. ]", "", str(text), flags=re.UNICODE).strip()
    return text[:16] or "anonimo"


class App:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("tateti · lan")
        self.root.configure(bg=BG)
        self.root.geometry("1000x700")
        self.root.minsize(960, 620)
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
        self.game = None
        self.board = None

        self.status_text_label = None
        self.status_dot = None
        self.status_color = TEXT

        self.container = tk.Frame(self.root, bg=BG)
        self.container.pack(fill="both", expand=True, padx=36, pady=24)

        self.root.bind("<Key>", self._on_key)
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        self.root.after(50, self._poll)
        self.root.after(40, self._pulse)
        self.show_menu()

    def run(self):
        self.root.mainloop()

    def quit(self):
        self._teardown()
        self.root.destroy()

    # ------------------------------------------------------------ utilidades UI

    def _clear(self, state):
        for child in self.container.winfo_children():
            child.destroy()
        self.state = state
        self.keymap = {}
        self.status_text_label = None
        self.status_dot = None
        self.board = None

    def column(self):
        """Columna centrada para las pantallas de menú."""
        col = tk.Frame(self.container, bg=BG)
        col.place(relx=0.5, rely=0.5, anchor="center")
        return col

    def label(self, parent, text, color=TEXT, font=F_TEXT, anchor="center", **pack):
        lbl = tk.Label(parent, text=text, fg=color, bg=BG, font=font,
                       justify="center" if anchor == "center" else "left")
        lbl.pack(anchor=anchor, **pack)
        return lbl

    def title(self, parent, text, color=TEXT):
        self.label(parent, spaced(text), color, F_SUB, pady=(0, 18))

    def button(self, parent, key, text, command, anchor="center", **pack):
        """Opción: tecla tenue a la izquierda y texto; se ilumina al pasar el mouse."""
        row = tk.Frame(parent, bg=BG, cursor="hand2")
        row.pack(anchor=anchor, **pack)
        key_lbl = tk.Label(row, text=key.upper(), fg=DIM, bg=BG, font=F_KEY, width=4)
        key_lbl.pack(side="left")
        txt = tk.Label(row, text=text, fg=TEXT, bg=BG, font=F_OPT)
        txt.pack(side="left")

        def on(_):
            key_lbl.configure(fg=X_COLOR)
            txt.configure(fg=mix(TEXT, "#ffffff", 0.6))

        def off(_):
            key_lbl.configure(fg=DIM)
            txt.configure(fg=TEXT)

        for w in (row, key_lbl, txt):
            w.bind("<Enter>", on)
            w.bind("<Leave>", off)
            w.bind("<Button-1>", lambda e: command())
        self.keymap[key.lower()] = command
        return row

    def entry(self, parent, var, width=20, justify="center", font=F_NAME):
        """Campo de texto minimalista: solo una línea debajo que se ilumina."""
        wrap = tk.Frame(parent, bg=BG)
        ent = tk.Entry(wrap, textvariable=var, width=width, font=font, fg=TEXT, bg=BG,
                       insertbackground=X_COLOR, relief="flat", highlightthickness=0,
                       justify=justify, selectbackground=mix(BG, X_COLOR, 0.4),
                       selectforeground="#ffffff")
        ent.pack(fill="x")
        line = tk.Frame(wrap, bg=DIM, height=1)
        line.pack(fill="x", pady=(2, 0))
        ent.bind("<FocusIn>", lambda e: line.configure(bg=X_COLOR), add="+")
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
            if event.keysym == "Escape" and self.state == "game":
                self.board.canvas.focus_set()
            return
        key = event.keysym.lower()
        if key == "escape":
            key = "esc"
        elif event.char and event.char.isdigit():
            key = event.char
        action = self.keymap.get(key)
        if action:
            action()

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

        logo = _DemoBoard(col)
        logo.view.canvas.pack(pady=(0, 2))
        self.label(col, "tateti", mix(TEXT, "#ffffff", 0.4), F_TITLE)
        self.label(col, spaced("lan · p2p"), DIM, F_SUB, pady=(0, 22))

        self.label(col, "tu nombre", DIM, F_SMALL)
        wrap, ent = self.entry(col, self.name_var, 18)
        wrap.pack(pady=(2, 22))
        ent.bind("<Return>", lambda e: self.root.focus_set())

        opts = tk.Frame(col, bg=BG)
        opts.pack()
        self.button(opts, "1", "crear partida", self.start_host, anchor="w", pady=3)
        self.button(opts, "2", "buscar en la red", self.show_lobby, anchor="w", pady=3)
        self.button(opts, "3", "conectar por IP", self.show_manual, anchor="w", pady=3)
        self.button(opts, "q", "salir", self.quit, anchor="w", pady=3)

        ips = net.local_ips()
        self.label(col, ips[0] if ips else "sin red detectada", FAINT if ips else WARN,
                   F_SMALL, pady=(20, 0))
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
            self.label(col, "no se pudo abrir la partida", TEXT, F_OPT)
            self.label(col, str(exc), DIM, F_SMALL, pady=(4, 2))
            self.label(col, f"¿hay otra partida abierta en esta PC? (puerto {net.TCP_PORT})",
                       DIM, F_SMALL, pady=(0, 28))
            self.button(col, "esc", "volver", self.to_menu)
            return

        self.title(col, "anfitrión", X_COLOR)
        self.label(col, "tu oponente se conecta a", DIM, F_TEXT)
        ips = net.local_ips()
        if ips:
            for ip in ips:
                self.label(col, ip, X_COLOR, F_BIG, pady=(4, 0))
        else:
            self.label(col, "no se detectó ninguna red", WARN, F_OPT)
        self.label(col, "o te encuentra buscando en la red", DIM, F_SMALL, pady=(6, 30))
        self.status_row(col, pady=(0, 30))
        self.set_status("esperando oponente", TEXT)
        self.label(col, "jugás con  X", DIM, F_SMALL)
        self.label(col, "si Windows pregunta por el firewall, permití Python en redes privadas",
                   FAINT, F_SMALL, pady=(4, 26))
        self.button(col, "esc", "cancelar", self.to_menu)

    # ------------------------------------------------------------------ lobby

    def show_lobby(self):
        self.my_name()
        self._clear("lobby")
        self.found = {}
        col = self.column()
        self.title(col, "partidas en la red")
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
        self.label(col, ip, O_COLOR, F_BIG, pady=(0, 24))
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

    # ---------------------------------------------------------------- partida

    def start_game(self, conn, ip, is_host):
        self.pending = None
        self.conn = conn
        self.game = Game()
        self.me = "X" if is_host else "O"
        self.opp_mark = "O" if is_host else "X"
        self.opp_name = "…"
        self.opp_ip = ip
        self.ready = False          # handshake completo
        self.me_rematch = False
        self.opp_rematch = False
        self.peer_gone = False
        self.esc_armed_until = 0
        self.hover = None

        self._clear("game")

        # Encabezado: nombre · marcador · nombre
        head = tk.Frame(self.container, bg=BG)
        head.pack(fill="x")
        self.me_label = tk.Label(head, text="", fg=MARK_COLOR[self.me], bg=BG, font=F_NAME)
        self.me_label.pack(side="left")
        self.opp_label = tk.Label(head, text="", fg=MARK_COLOR[self.opp_mark], bg=BG, font=F_NAME)
        self.opp_label.pack(side="right")
        mid = tk.Frame(head, bg=BG)
        mid.pack(side="top")
        self.score_label = tk.Label(mid, text="", fg=TEXT, bg=BG, font=F_SCORE)
        self.score_label.pack()
        self.round_label = tk.Label(mid, text="", fg=DIM, bg=BG, font=F_SMALL)
        self.round_label.pack()

        body = tk.Frame(self.container, bg=BG)
        body.pack(fill="both", expand=True, pady=(10, 0))

        left = tk.Frame(body, bg=BG)
        left.pack(side="left", anchor="n")
        self.board = BoardView(left, BOARD, self._board_state)
        cv = self.board.canvas
        cv.configure(cursor="hand2")
        cv.pack()
        cv.bind("<Button-1>", self._on_board_click)
        cv.bind("<Motion>", lambda e: self._set_hover(self.board.cell_at(e.x, e.y)))
        cv.bind("<Leave>", lambda e: self._set_hover(None))
        self.status_row(left, pady=(6, 2))
        self.hint_label = tk.Label(left, text="", fg=DIM, bg=BG, font=F_SMALL,
                                   wraplength=BOARD, justify="center")
        self.hint_label.pack()

        right = tk.Frame(body, bg=BG)
        right.pack(side="left", fill="both", expand=True, padx=(36, 0), pady=(18, 0))
        self.label(right, spaced("registro"), DIM, F_SUB, anchor="w", pady=(0, 8))
        # El chat se empaqueta abajo primero para que el registro no lo empuje fuera.
        self.chat_var = tk.StringVar()
        wrap, chat = self.entry(right, self.chat_var, 30, justify="left", font=F_TEXT)
        wrap.pack(side="bottom", fill="x", pady=(0, 6))
        tk.Label(right, text="mensaje", fg=DIM, bg=BG, font=F_SMALL).pack(
            side="bottom", anchor="w", pady=(10, 0))
        self.log = tk.Text(right, bg=BG, fg=TEXT, font=F_LOG, relief="flat",
                           highlightthickness=0, wrap="word", height=10,
                           state="disabled", cursor="arrow", spacing1=3,
                           selectbackground=FAINT)
        self.log.pack(fill="both", expand=True)
        for tag, color in (("dim", DIM), ("faint", FAINT), ("sys", TEXT), ("err", WARN),
                           ("X", X_COLOR), ("O", O_COLOR)):
            self.log.tag_configure(tag, foreground=color)

        chat.bind("<Return>", self._send_chat)

        for i in range(9):
            self.keymap[str(i + 1)] = lambda i=i: self.try_move(i)
        self.keymap["r"] = self.request_rematch
        self.keymap["esc"] = self._esc_in_game
        self.keymap["t"] = chat.focus_set

        self.log_line(f"conectado con {ip}", "dim")
        self.conn.send("hello", name=self.my_name(), version=VERSION)
        self.set_status("sincronizando", TEXT)
        self.refresh()
        cv.focus_set()

    def _board_state(self):
        g = self.game
        my_turn = self.ready and not self.peer_gone and not g.over and g.turn == self.me
        return {"game": g, "hover": self.hover if my_turn else None,
                "hover_mark": self.me if my_turn else None}

    def log_line(self, text, tag="sys"):
        stamp = time.strftime("%H:%M")
        self.log.configure(state="normal")
        self.log.insert("end", f"{stamp}   ", "faint")
        self.log.insert("end", text + "\n", tag)
        self.log.see("end")
        self.log.configure(state="disabled")

    def refresh(self):
        g = self.game
        me, opp = self.my_name(), self.opp_name
        self.me_label.configure(text=f"{me}  ·  {self.me}")
        self.opp_label.configure(text=f"{self.opp_mark}  ·  {opp}")
        self.score_label.configure(text=f"{g.score[self.me]}   ·   {g.score[self.opp_mark]}")
        self.round_label.configure(text=spaced(f"ronda {g.round}") +
                                   (f"     empates {g.score['draw']}" if g.score["draw"] else ""))

        if self.peer_gone:
            self.set_status("conexión terminada", WARN)
            self.hint_label.configure(text="esc  volver al menú")
        elif not self.ready:
            self.hint_label.configure(text="")
        elif g.over:
            if g.winner == self.me:
                self.set_status("ganaste", MARK_COLOR[self.me])
            elif g.winner:
                self.set_status(f"ganó {opp}", MARK_COLOR[self.opp_mark])
            else:
                self.set_status("empate", TEXT)
            if self.me_rematch:
                hint = f"esperando a {opp}…"
            elif self.opp_rematch:
                hint = f"{opp} quiere revancha  ·  R aceptar"
            else:
                hint = "R revancha   ·   esc salir"
            self.hint_label.configure(text=hint)
        else:
            if g.turn == self.me:
                self.set_status("tu turno", MARK_COLOR[self.me])
            else:
                self.set_status(f"turno de {opp}", MARK_COLOR[self.opp_mark])
            self.hint_label.configure(text="clic o 1–9   ·   T mensaje   ·   esc salir")

    def _on_board_click(self, event):
        self.board.canvas.focus_set()
        cell = self.board.cell_at(event.x, event.y)
        if cell is not None:
            self.try_move(cell)

    def _set_hover(self, cell):
        self.hover = cell

    def try_move(self, index):
        if not self.ready or self.peer_gone:
            return
        if not self.game.can_play(index, self.me):
            return
        self.game.play(index, self.me)
        self.board.placed(index, self.me)
        self.conn.send("move", cell=index)
        self.log_line(f"{self.my_name()} juega en {index + 1}", self.me)
        self._after_move()

    def _after_move(self):
        g = self.game
        if g.over:
            self.board.won(g)
            if g.winner == self.me:
                self.log_line("ganaste la ronda", self.me)
            elif g.winner:
                self.log_line(f"{self.opp_name} gana la ronda", self.opp_mark)
            else:
                self.log_line("empate", "sys")
        self.refresh()

    def request_rematch(self):
        if not self.ready or self.peer_gone or not self.game.over or self.me_rematch:
            return
        self.me_rematch = True
        self.conn.send("rematch")
        self.log_line("pediste revancha", "dim")
        self._maybe_new_round()

    def _maybe_new_round(self):
        if self.me_rematch and self.opp_rematch:
            self.me_rematch = self.opp_rematch = False
            self.game.new_round()
            self.board.reset()
            starter = self.my_name() if self.game.starter == self.me else self.opp_name
            self.log_line(f"ronda {self.game.round}  ·  empieza {starter}", "dim")
        self.refresh()

    def _send_chat(self, _=None):
        text = self.chat_var.get().strip()[:200]
        self.chat_var.set("")
        if not text or self.peer_gone or not self.conn:
            return
        self.conn.send("chat", text=text)
        self.log_line(f"{self.my_name()}: {text}", self.me)

    def _esc_in_game(self):
        if self.peer_gone or time.monotonic() < self.esc_armed_until:
            self.to_menu()
            return
        self.esc_armed_until = time.monotonic() + 2
        self.log_line("esc otra vez para salir", "dim")

    # --------------------------------------------------- mensajes del oponente

    def _on_message(self, msg):
        kind = msg["type"]
        if kind == "hello":
            if self.ready:
                return
            self.opp_name = clean_name(msg.get("name", ""))
            self.ready = True
            self.log_line(f"{self.opp_name} entró a la partida", self.opp_mark)
            starter = self.my_name() if self.game.starter == self.me else self.opp_name
            self.log_line(f"ronda 1  ·  empieza {starter}", "dim")
            self.refresh()
        elif not self.ready:
            return
        elif kind == "move":
            cell = msg.get("cell")
            if self.game.play(cell, self.opp_mark):
                self.board.placed(cell, self.opp_mark)
                self.log_line(f"{self.opp_name} juega en {cell + 1}", self.opp_mark)
                self._after_move()
            else:
                self.log_line(f"jugada inválida recibida ({cell!r}), ignorada", "err")
        elif kind == "rematch":
            if self.game.over and not self.opp_rematch:
                self.opp_rematch = True
                if not self.me_rematch:
                    self.log_line(f"{self.opp_name} quiere revancha", self.opp_mark)
                self._maybe_new_round()
        elif kind == "chat":
            text = str(msg.get("text", ""))[:200].replace("\n", " ")
            if text:
                self.log_line(f"{self.opp_name}: {text}", self.opp_mark)
        elif kind == "bye":
            self._peer_lost(f"{self.opp_name} salió de la partida")

    def _peer_lost(self, reason):
        if self.peer_gone:
            return
        self.peer_gone = True
        if self.conn:
            self.conn.close()
            self.conn = None
        self.log_line(reason, "err")
        self.refresh()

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
                self.start_game(conn, ip, is_host=isinstance(src, net.Host))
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
            if src is self.conn and self.state == "game":
                self._on_message(data)
        elif kind == "disconnected":
            if src is self.conn and self.state == "game":
                self._peer_lost("se perdió la conexión con el oponente")


class _DemoBoard:
    """Tablerito del menú que se juega solo, en bucle."""

    MOVES = [(4, "X"), (0, "O"), (2, "X"), (8, "O"), (6, "X")]

    def __init__(self, parent):
        self.game = Game()
        self.view = BoardView(parent, 120, lambda: {"game": self.game}, line_width=2,
                              ambient=False)
        self.step = 0
        self.view.canvas.after(900, self._next)

    def _next(self):
        try:
            if not self.view.canvas.winfo_exists():
                return
        except tk.TclError:
            return
        if self.step < len(self.MOVES):
            i, mark = self.MOVES[self.step]
            self.game.play(i, mark)
            self.view.placed(i, mark)
            self.step += 1
            if self.game.over:
                self.view.won(self.game)
                delay = 2600
            else:
                delay = 650
        else:
            self.game = Game()
            self.view.reset()
            self.step = 0
            delay = 1100
        self.view.canvas.after(delay, self._next)
