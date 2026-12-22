"""Prueba la red de punta a punta en esta misma PC (loopback)."""

import queue
import socket
import unittest

from core import net


def free_port():
    with socket.socket() as s:
        s.bind(("", 0))
        return s.getsockname()[1]


def wait_for(q, kind, timeout=5):
    while True:
        event = q.get(timeout=timeout)
        if event[0] == kind:
            return event


class NetTest(unittest.TestCase):
    def test_host_and_guest_exchange_messages(self):
        host_q, guest_q = queue.Queue(), queue.Queue()
        host = net.Host("anfitrion", host_q, port=free_port())
        try:
            net.Connector("127.0.0.1", host.port, guest_q)
            _, _, (host_conn, _) = wait_for(host_q, "connected")
            _, _, (guest_conn, _) = wait_for(guest_q, "connected")

            guest_conn.send("hello", name="invitado")
            _, src, msg = wait_for(host_q, "msg")
            self.assertIs(src, host_conn)
            self.assertEqual(msg, {"type": "hello", "name": "invitado"})

            host_conn.send("move", cell=4)
            _, _, msg = wait_for(guest_q, "msg")
            self.assertEqual(msg, {"type": "move", "cell": 4})

            # Basura en el socket no rompe la conexión.
            guest_conn.sock.sendall(b"esto no es json\n[1,2]\n")
            guest_conn.send("chat", text="hola")
            _, _, msg = wait_for(host_q, "msg")
            self.assertEqual(msg["type"], "chat")

            guest_conn.close()
            _, src, _ = wait_for(host_q, "disconnected")
            self.assertIs(src, host_conn)
        finally:
            host.cancel()

    def test_connection_refused(self):
        q = queue.Queue()
        net.Connector("127.0.0.1", free_port(), q, timeout=5)
        _, _, message = wait_for(q, "error")
        self.assertIn("rechazada", message)

    def test_discovery_sees_host(self):
        q = queue.Queue()
        disc = net.Discovery(q)
        host = net.Host("visible", queue.Queue(), port=free_port())
        try:
            while True:
                _, _, info = wait_for(q, "found", timeout=5)
                if info["name"] == "visible":
                    break
            self.assertEqual(info["port"], host.port)
        finally:
            host.cancel()
            disc.stop()


if __name__ == "__main__":
    unittest.main()
