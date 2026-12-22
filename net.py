"""Red LAN: conexión TCP directa entre los dos jugadores + descubrimiento por UDP.

Todo corre en hilos de fondo y se comunica con la interfaz a través de una
cola de eventos. Cada evento es una tupla (tipo, origen, datos), donde
"origen" es el objeto que lo generó; así la interfaz puede descartar
eventos viejos de conexiones que ya no le interesan.

Eventos:
    ("connected", origen, (Connection, ip))
    ("error", origen, mensaje)
    ("found", Discovery, {"ip", "port", "name"})
    ("msg", Connection, dict)
    ("disconnected", Connection, None)
"""

import json
import socket
import threading

TCP_PORT = 50505
DISCOVERY_PORT = 50506
MAGIC = "TATETI-P2P/1"
MAX_LINE = 8192


def local_ips():
    """IPs IPv4 de esta máquina (sin loopback)."""
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except socket.gaierror:
        pass
    # Truco para obtener la IP de la interfaz principal (no envía nada).
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ips.add(s.getsockname()[0])
    except OSError:
        pass
    ips = {ip for ip in ips if not ip.startswith("127.")}
    # Primero las direcciones de red privada típicas.
    return sorted(ips, key=lambda ip: (ip.startswith("169.254."), ip))


def broadcast_targets():
    targets = {"255.255.255.255", "127.0.0.1"}
    for ip in local_ips():
        # Broadcast dirigido asumiendo máscara /24, la más común en redes hogareñas.
        targets.add(ip.rsplit(".", 1)[0] + ".255")
    return targets


def _enable_keepalive(sock):
    """Detecta si el otro desaparece sin cerrar (cable desconectado, Wi-Fi caído)."""
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        if hasattr(socket, "SIO_KEEPALIVE_VALS"):  # Windows
            sock.ioctl(socket.SIO_KEEPALIVE_VALS, (1, 10000, 3000))
    except OSError:
        pass


class Connection:
    """Canal con el oponente: mensajes JSON, uno por línea."""

    def __init__(self, sock, events):
        self.sock = sock
        self.events = events
        self.closed = False
        self._send_lock = threading.Lock()
        self._state_lock = threading.Lock()
        sock.settimeout(None)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        _enable_keepalive(sock)

    def start(self):
        threading.Thread(target=self._reader, daemon=True).start()

    def send(self, type_, **data):
        if self.closed:
            return
        line = (json.dumps({"type": type_, **data}) + "\n").encode("utf-8")
        try:
            with self._send_lock:
                self.sock.sendall(line)
        except OSError:
            self._lost()

    def _reader(self):
        buf = b""
        try:
            while True:
                chunk = self.sock.recv(4096)
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    self._handle_line(line)
                if len(buf) > MAX_LINE:
                    break  # el otro lado manda basura
        except OSError:
            pass
        self._lost()

    def _handle_line(self, line):
        try:
            msg = json.loads(line.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return
        if isinstance(msg, dict) and isinstance(msg.get("type"), str):
            self.events.put(("msg", self, msg))

    def _shutdown(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()

    def _lost(self):
        with self._state_lock:
            if self.closed:
                return
            self.closed = True
        self._shutdown()
        self.events.put(("disconnected", self, None))

    def close(self):
        """Cierre voluntario: no genera evento 'disconnected'."""
        with self._state_lock:
            if self.closed:
                return
            self.closed = True
        self._shutdown()


class Host:
    """Anfitrión: escucha por TCP y anuncia la partida en la LAN."""

    def __init__(self, name, events, port=TCP_PORT):
        self.name = name
        self.events = events
        self._stop = threading.Event()
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            self.server.bind(("", port))
            self.server.listen(1)
        except OSError:
            self.server.close()
            raise
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()
        threading.Thread(target=self._announce, daemon=True).start()

    def _accept(self):
        try:
            sock, addr = self.server.accept()
        except OSError:
            return  # cancelado
        self.cancel()
        conn = Connection(sock, self.events)
        self.events.put(("connected", self, (conn, addr[0])))
        conn.start()

    def _announce(self):
        payload = json.dumps(
            {"magic": MAGIC, "name": self.name, "port": self.port}
        ).encode("utf-8")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            while not self._stop.is_set():
                for target in broadcast_targets():
                    try:
                        s.sendto(payload, (target, DISCOVERY_PORT))
                    except OSError:
                        pass
                self._stop.wait(1.0)

    def cancel(self):
        self._stop.set()
        try:
            self.server.close()
        except OSError:
            pass


class Discovery:
    """Escucha los anuncios de partidas en la LAN."""

    def __init__(self, events):
        self.events = events
        self._stop = threading.Event()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # Permite que varias instancias en la misma PC escuchen a la vez.
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            self.sock.bind(("", DISCOVERY_PORT))
        except OSError:
            self.sock.close()
            raise
        self.sock.settimeout(0.5)
        threading.Thread(target=self._listen, daemon=True).start()

    def _listen(self):
        while not self._stop.is_set():
            try:
                data, addr = self.sock.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                info = json.loads(data.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                continue
            if not isinstance(info, dict) or info.get("magic") != MAGIC:
                continue
            port = info.get("port")
            name = info.get("name")
            if not isinstance(port, int) or not 0 < port < 65536 or not isinstance(name, str):
                continue
            self.events.put(("found", self, {"ip": addr[0], "port": port, "name": name[:16]}))
        self.sock.close()

    def stop(self):
        self._stop.set()


class Connector:
    """Intento de conexión saliente a un anfitrión."""

    def __init__(self, ip, port, events, timeout=5.0):
        self.ip = ip
        self.port = port
        self.events = events
        self.timeout = timeout
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            sock = socket.create_connection((self.ip, self.port), timeout=self.timeout)
        except OSError as exc:
            self.events.put(("error", self, describe_error(exc)))
            return
        conn = Connection(sock, self.events)
        self.events.put(("connected", self, (conn, self.ip)))
        conn.start()


def describe_error(exc):
    if isinstance(exc, socket.timeout):
        return "tiempo de espera agotado (¿IP correcta? ¿firewall?)"
    if isinstance(exc, ConnectionRefusedError):
        return "conexión rechazada (no hay partida en esa IP)"
    if isinstance(exc, socket.gaierror):
        return "dirección inválida"
    return str(exc) or exc.__class__.__name__
