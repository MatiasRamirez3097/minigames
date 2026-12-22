"""Minijuegos LAN: tateti, 4 en línea, dots y buscaminas para dos jugadores en la misma red.

Uso:  python main.py
"""

import sys


def main():
    if sys.platform == "win32":
        # Texto nítido en pantallas con escalado (evita que tkinter se vea borroso).
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass

    from hub.app import App
    App().run()


if __name__ == "__main__":
    main()
