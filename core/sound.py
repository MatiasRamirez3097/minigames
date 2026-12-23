"""Sonido: efectos sintetizados por código y un mezclador propio.

No hay archivos de audio: cada efecto se arma al arrancar (en un hilo aparte)
con ondas cuadradas, triangulares, senoidales y ruido, con su envolvente.

La librería estándar de Python en Windows (winsound) reproduce un solo sonido
a la vez y el siguiente corta al anterior. Para que suenen varios juntos (un
disparo y una explosión, por ejemplo) hay un mezclador propio: un hilo suma
las voces activas en bloques cortos y los manda a la placa con la API waveOut
de Windows (ctypes, sin dependencias). En otros sistemas, o si la placa no
abre, todo queda en silencio sin romper nada.

Uso: sound.play("nombre"), sound.toggle(), sound.enabled.
"""

import array
import collections
import json
import math
import os
import random
import sys
import threading
import time

RATE = 22050
BLOCK = 384                 # muestras por bloque (~17 ms); 3 bloques en cola ≈ 52 ms
QUEUE = 3
MAX_VOICES = 10
MASTER = 0.55

# --- síntesis


def _env(n, attack, release):
    """Envolvente lineal de ataque y caída exponencial suave."""
    a = max(1, int(attack * RATE))
    out = []
    for i in range(n):
        if i < a:
            out.append(i / a)
        else:
            t = (i - a) / max(1, n - a)
            out.append((1 - t) ** release)
    return out


def _osc(wave, phase, rng):
    p = phase % 1.0
    if wave == "square":
        return 1.0 if p < 0.5 else -1.0
    if wave == "pulse":                     # cuadrada angosta: más "chiptune"
        return 1.0 if p < 0.25 else -0.6
    if wave == "tri":
        return 4 * p - 1 if p < 0.5 else 3 - 4 * p
    if wave == "saw":
        return 2 * p - 1
    if wave == "noise":
        return rng.uniform(-1, 1)
    return math.sin(2 * math.pi * p)


def tone(f0, dur, wave="square", vol=0.5, f1=None, attack=0.004, release=1.6,
         vibrato=0.0, vib_rate=7.0, delay=0.0, seed=1, crush=0):
    """Un tono con barrido de frecuencia de f0 a f1 (exponencial) y envolvente."""
    rng = random.Random(seed)
    n = int(dur * RATE)
    env = _env(n, attack, release)
    f1 = f1 or f0
    out = [0.0] * int(delay * RATE)
    phase = 0.0
    hold = 0.0
    held = 0.0
    for i in range(n):
        t = i / n
        f = f0 * (f1 / f0) ** t
        if vibrato:
            f *= 1 + vibrato * math.sin(2 * math.pi * vib_rate * i / RATE)
        phase += f / RATE
        if wave == "noise" and crush:       # ruido "grueso": cambia cada tanto
            hold += f / RATE
            if hold >= 1:
                hold -= 1
                held = rng.uniform(-1, 1)
            s = held
        else:
            s = _osc(wave, phase, rng)
        out.append(s * env[i] * vol)
    return out


def mix(*parts):
    n = max(len(p) for p in parts)
    out = [0.0] * n
    for p in parts:
        for i, v in enumerate(p):
            out[i] += v
    return out


def seq(notes, wave="square", vol=0.4, step=0.07, dur=None, release=1.4):
    """Arpegio: lista de frecuencias (o None para silencio)."""
    parts = []
    for k, f in enumerate(notes):
        if f:
            parts.append(tone(f, dur or step * 1.6, wave, vol, delay=k * step, release=release))
    return mix(*parts)


def note(n):
    """Frecuencia de la nota midi n."""
    return 440.0 * 2 ** ((n - 69) / 12)


def to_pcm(samples, gain=1.0):
    peak = max(1e-6, max(abs(v) for v in samples)) if samples else 1
    k = gain * 0.95 / max(1.0, peak)        # nunca recorta
    return array.array("h", (int(v * k * 32767) for v in samples))


# --- banco de sonidos
#
# Cada receta devuelve una lista de muestras. Las que se repiten mucho tienen
# variantes con un poco de diferencia de tono, para que no suenen idénticas.
# (volumen relativo, intervalo mínimo entre repeticiones en s, máximo de voces)

C4, E4, G4, C5, E5, G5, C6 = (note(n) for n in (60, 64, 67, 72, 76, 79, 84))


def _bank():
    b = {}

    def add(name, fn, gain=1.0, gap=0.0, voices=3, variants=1):
        b[name] = ([to_pcm(fn(k), gain) for k in range(variants)], gap, voices)

    j = lambda k: 1 + 0.04 * (k - 1)       # desvío de tono por variante

    # menú y sala
    add("ui_move", lambda k: tone(1500, 0.03, "tri", 0.4, 1700), 0.35, 0.03, 2)
    add("ui_select", lambda k: mix(tone(880, 0.05, "pulse", 0.35),
                                   tone(1320, 0.07, "pulse", 0.35, delay=0.045)), 0.55, 0.05)
    add("ui_back", lambda k: mix(tone(990, 0.05, "pulse", 0.35),
                                 tone(660, 0.08, "pulse", 0.35, delay=0.045)), 0.5, 0.05)
    add("toggle", lambda k: tone(700, 0.06, "tri", 0.5, 1050), 0.5)
    add("connect", lambda k: seq([C5, E5, G5, C6], "pulse", 0.35, 0.06), 0.55)
    add("peer_left", lambda k: seq([G5, E5, C5, G4], "tri", 0.45, 0.08), 0.6)
    add("chat", lambda k: mix(tone(1760, 0.05, "sine", 0.5), tone(2350, 0.08, "sine", 0.5,
                                                                    delay=0.06)), 0.45, 0.2)
    add("error", lambda k: mix(tone(220, 0.12, "square", 0.3), tone(185, 0.16, "square", 0.3,
                                                                     delay=0.1)), 0.45, 0.5)
    add("start", lambda k: mix(tone(330, 0.35, "saw", 0.25, 990, release=1.0),
                               seq([C5, G5, C6], "pulse", 0.25, 0.09, release=1.2)), 0.6)
    add("win", lambda k: mix(seq([C5, E5, G5, C6, None, G5, C6], "pulse", 0.33, 0.085),
                             seq([C4, None, None, G4, None, None, C5], "tri", 0.4, 0.085,
                                 dur=0.3)), 0.7)
    add("lose", lambda k: seq([G4, note(66), note(65), note(64)], "tri", 0.45, 0.16,
                              dur=0.3), 0.6)
    add("draw", lambda k: seq([E5, None, E5], "tri", 0.4, 0.09), 0.5)

    # por turnos
    add("place", lambda k: mix(tone(520 * j(k), 0.08, "tri", 0.6, 380), tone(
        2400, 0.02, "noise", 0.15)), 0.6, 0.04, 2, 3)
    add("drop", lambda k: tone(900, 0.16, "tri", 0.4, 300), 0.45, 0.05, 2)
    add("land", lambda k: mix(tone(140 * j(k), 0.14, "sine", 0.8, 70),
                              tone(900, 0.05, "noise", 0.25, crush=1)), 0.42, 0.05, 2, 3)
    add("line", lambda k: tone(660 * j(k), 0.07, "pulse", 0.35, 990), 0.45, 0.04, 2, 3)
    add("box", lambda k: seq([E5, G5, C6], "pulse", 0.3, 0.05), 0.55, 0.08)
    add("reveal", lambda k: tone(1200 * j(k), 0.035, "tri", 0.5, 900), 0.35, 0.02, 3, 3)
    add("mine_found", lambda k: mix(tone(160, 0.25, "noise", 0.5, 60, crush=1),
                                    seq([G5, C6], "pulse", 0.3, 0.07)), 0.7, 0.1)
    add("mark", lambda k: tone(1900, 0.025, "square", 0.25), 0.3, 0.03)

    # golpes y cosas que se rompen
    add("hit_soft", lambda k: tone(440 * j(k), 0.06, "square", 0.4, 330), 0.45, 0.03, 3, 3)
    add("hit_hard", lambda k: mix(tone(660 * j(k), 0.07, "square", 0.4, 440),
                                  tone(3000, 0.03, "noise", 0.3)), 0.55, 0.03, 3, 3)
    add("wall", lambda k: tone(300 * j(k), 0.04, "tri", 0.5, 240), 0.35, 0.04, 2, 3)
    add("brick", lambda k: mix(tone(1800 * j(k), 0.05, "noise", 0.4, 600, crush=1),
                               tone(980 * j(k), 0.05, "pulse", 0.2)), 0.4, 0.03, 4, 3)
    add("goal", lambda k: mix(tone(110, 0.5, "noise", 0.4, 40, crush=1, release=1.2),
                              seq([C5, E5, G5, C6, G5, C6], "pulse", 0.3, 0.07)), 0.75, 0.3)
    add("powerup", lambda k: seq([C5, E5, G5, C6, E5 * 2], "pulse", 0.3, 0.04), 0.55, 0.1)
    add("countdown", lambda k: tone(660, 0.12, "pulse", 0.4), 0.5, 0.2)
    add("go", lambda k: tone(1320, 0.25, "pulse", 0.4), 0.55, 0.2)
    add("turn", lambda k: tone(780 * j(k), 0.03, "tri", 0.4), 0.3, 0.03, 2, 3)
    add("crash", lambda k: mix(tone(900, 0.6, "noise", 0.6, 60, crush=1, release=1.3),
                               tone(160, 0.5, "square", 0.25, 50)), 0.8, 0.2)

    # disparos y explosiones
    add("shot", lambda k: tone(1400 * j(k), 0.07, "square", 0.3, 500), 0.28, 0.05, 3, 3)
    add("shot_soft", lambda k: tone(1800 * j(k), 0.04, "pulse", 0.25, 900), 0.24, 0.07, 2, 3)
    add("enemy_shot", lambda k: tone(520 * j(k), 0.06, "pulse", 0.3, 300), 0.2, 0.08, 2, 3)
    add("missile", lambda k: tone(300, 0.18, "noise", 0.4, 1500, crush=1), 0.25, 0.15, 2)
    add("laser", lambda k: tone(220, 0.12, "saw", 0.3, 230, vibrato=0.04, vib_rate=30,
                                release=0.6), 0.22, 0.1, 1)
    add("boom_small", lambda k: mix(tone(1500 * j(k), 0.22, "noise", 0.6, 120, crush=1),
                                    tone(130 * j(k), 0.18, "sine", 0.5, 50)), 0.36, 0.04, 4, 3)
    add("boom_big", lambda k: mix(tone(900 * j(k), 0.6, "noise", 0.7, 50, crush=1,
                                       release=1.2),
                                  tone(90, 0.5, "sine", 0.7, 35)), 0.85, 0.1, 3, 2)
    add("boom_huge", lambda k: mix(tone(700, 1.3, "noise", 0.7, 30, crush=1, release=1.0),
                                   tone(70, 1.1, "sine", 0.8, 25, release=1.0),
                                   tone(1400, 0.3, "noise", 0.4, 200, delay=0.25, crush=1)),
        1.0, 0.4, 1)
    add("player_down", lambda k: mix(tone(800, 0.5, "noise", 0.6, 70, crush=1),
                                     tone(660, 0.45, "square", 0.25, 110)), 0.8, 0.2)
    add("absorb", lambda k: tone(400, 0.2, "sine", 0.5, 1200, vibrato=0.05, vib_rate=20),
        0.5, 0.1)
    add("pulse", lambda k: mix(tone(80, 0.9, "sine", 0.8, 40, release=1.1),
                               tone(2000, 0.7, "noise", 0.4, 100, crush=1),
                               tone(200, 0.6, "saw", 0.3, 1600, release=1.4)), 0.9, 0.2, 1)
    add("pickup", lambda k: seq([G5, C6, E5 * 2], "pulse", 0.3, 0.045), 0.5, 0.08)
    add("wave", lambda k: seq([C5, None, G4, C5], "tri", 0.45, 0.09), 0.55, 0.5)
    add("alarm", lambda k: mix(*[tone(f, 0.22, "square", 0.3, delay=0.25 * i)
                                 for i, f in enumerate((880, 660, 880, 660))]), 0.55, 1.0, 1)
    add("beam_warn", lambda k: tone(300, 0.9, "saw", 0.35, 900, release=0.3), 0.45, 0.5, 1)
    add("beam", lambda k: tone(120, 1.2, "saw", 0.4, 110, vibrato=0.08, vib_rate=40,
                               release=0.5), 0.5, 1.0, 1)
    add("part_break", lambda k: mix(tone(1200, 0.4, "noise", 0.6, 80, crush=1),
                                    seq([C6, G5], "pulse", 0.3, 0.06)), 0.7, 0.1)
    add("weapon", lambda k: tone(1000, 0.05, "pulse", 0.3, 1500), 0.4, 0.05)
    add("fall", lambda k: tone(500, 0.35, "tri", 0.4, 120), 0.45, 0.2)
    add("art_fire", lambda k: mix(tone(160, 0.25, "noise", 0.6, 60, crush=1),
                                  tone(220, 0.2, "square", 0.3, 90)), 0.65, 0.1)
    return b


# --- reproducción


class _Null:
    """Salida muda: en otros sistemas o si la placa no abre."""

    def write(self, data):
        time.sleep(BLOCK / RATE)

    def close(self):
        pass


class _WaveOut:
    """Salida por waveOut de Windows, con QUEUE bloques que se reciclan."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes as wt
        self.ct = ctypes
        winmm = ctypes.WinDLL("winmm")
        self.winmm = winmm

        class WAVEFORMATEX(ctypes.Structure):
            _fields_ = [("wFormatTag", wt.WORD), ("nChannels", wt.WORD),
                        ("nSamplesPerSec", wt.DWORD), ("nAvgBytesPerSec", wt.DWORD),
                        ("nBlockAlign", wt.WORD), ("wBitsPerSample", wt.WORD),
                        ("cbSize", wt.WORD)]

        class WAVEHDR(ctypes.Structure):
            _fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", wt.DWORD),
                        ("dwBytesRecorded", wt.DWORD), ("dwUser", ctypes.c_size_t),
                        ("dwFlags", wt.DWORD), ("dwLoops", wt.DWORD),
                        ("lpNext", ctypes.c_void_p), ("reserved", ctypes.c_size_t)]

        self.WAVEHDR = WAVEHDR
        fmt = WAVEFORMATEX(1, 1, RATE, RATE * 2, 2, 16, 0)
        self.h = ctypes.c_void_p()
        res = winmm.waveOutOpen(ctypes.byref(self.h), 0xFFFFFFFF, ctypes.byref(fmt), 0, 0, 0)
        if res != 0:
            raise OSError(f"waveOutOpen {res}")
        try:
            winmm.timeBeginPeriod(1)            # que los sleep cortos sean cortos
        except Exception:
            pass
        self.bufs, self.hdrs = [], []
        size = BLOCK * 2
        for _ in range(QUEUE):
            buf = ctypes.create_string_buffer(size)
            hdr = WAVEHDR()
            hdr.lpData = ctypes.cast(buf, ctypes.c_void_p)
            hdr.dwBufferLength = size
            winmm.waveOutPrepareHeader(self.h, ctypes.byref(hdr), ctypes.sizeof(hdr))
            hdr.dwFlags |= 1                    # WHDR_DONE: libre para llenar
            self.bufs.append(buf)
            self.hdrs.append(hdr)
        self.next = 0

    def write(self, data):
        k = self.next
        hdr = self.hdrs[k]
        while not hdr.dwFlags & 1:              # esperar a que la placa lo termine
            time.sleep(0.002)
        self.ct.memmove(self.bufs[k], data, len(data))
        self.winmm.waveOutWrite(self.h, self.ct.byref(hdr), self.ct.sizeof(hdr))
        self.next = (k + 1) % QUEUE

    def close(self):
        try:
            self.winmm.waveOutReset(self.h)
            for hdr in self.hdrs:
                self.winmm.waveOutUnprepareHeader(self.h, self.ct.byref(hdr),
                                                  self.ct.sizeof(hdr))
            self.winmm.waveOutClose(self.h)
            self.winmm.timeEndPeriod(1)
        except Exception:
            pass


def _prefs_path():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "minijuegos-lan", "prefs.json")


class Sound:
    def __init__(self):
        self.enabled = True
        self.bank = {}
        self.ready = False
        self.voices = []                    # [muestras, posición, ganancia, nombre]
        self.last = {}
        self.lock = threading.Lock()
        self.running = False
        self.out = None
        self.error = None
        self.blocks = 0
        self.mix_time = 0.0
        self.rng = random.Random()
        self.counts = collections.Counter()     # sonidos que llegaron a sonar (diagnóstico)
        self._load_prefs()

    # preferencias

    def _load_prefs(self):
        try:
            with open(_prefs_path(), encoding="utf-8") as f:
                self.enabled = bool(json.load(f).get("sound", True))
        except (OSError, ValueError, AttributeError):
            pass

    def _save_prefs(self):
        try:
            path = _prefs_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            data = {}
            if os.path.exists(path):
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
            data["sound"] = self.enabled
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f)
        except (OSError, ValueError):
            pass

    def toggle(self):
        self.enabled = not self.enabled
        if not self.enabled:
            with self.lock:
                self.voices.clear()
        self._save_prefs()
        if self.enabled:
            self.play("toggle")
        return self.enabled

    # arranque

    def start(self, output=None):
        """Arma el banco y abre la salida en un hilo aparte (no demora la ventana)."""
        if self.running:
            return
        self.running = True
        threading.Thread(target=self._run, args=(output,), daemon=True).start()

    def _run(self, output):
        try:
            self.bank = _bank()
            self.ready = True
            if output is not None:
                self.out = output
            elif sys.platform == "win32":
                self.out = _WaveOut()
            else:
                self.out = _Null()
        except Exception as exc:            # sin placa de sonido: seguir en silencio
            self.error = str(exc)
            self.out = _Null()
        silence = bytes(BLOCK * 2)
        while self.running:
            if not self.voices:
                self.out.write(silence)
                continue
            t0 = time.perf_counter()
            data = self._mix()
            self.mix_time += time.perf_counter() - t0
            self.blocks += 1
            self.out.write(data)
        self.out.close()

    def stop(self):
        self.running = False

    # reproducción

    def play(self, name, gain=1.0):
        if not (self.enabled and self.ready):
            return
        entry = self.bank.get(name)
        if entry is None:
            return
        variants, gap, max_voices = entry
        now = time.monotonic()
        if now - self.last.get(name, -1.0) < gap:
            return
        with self.lock:
            same = [v for v in self.voices if v[3] == name]
            if len(same) >= max_voices:
                self.voices.remove(same[0])         # corta la más vieja del mismo sonido
            if len(self.voices) >= MAX_VOICES:
                self.voices.pop(0)
            pcm = variants[self.rng.randrange(len(variants))]
            self.voices.append([pcm, 0, gain * MASTER, name])
            self.counts[name] += 1
        self.last[name] = now

    def _mix(self):
        with self.lock:
            voices = list(self.voices)
        acc = [0] * BLOCK
        finished = []
        for v in voices:
            pcm, pos, gain, _ = v
            chunk = pcm[pos:pos + BLOCK]
            if gain == 1.0:
                for i, s in enumerate(chunk):
                    acc[i] += s
            else:
                for i, s in enumerate(chunk):
                    acc[i] += s * gain
            v[1] = pos + BLOCK
            if v[1] >= len(pcm):
                finished.append(v)
        if finished:
            with self.lock:
                for v in finished:
                    if v in self.voices:
                        self.voices.remove(v)
        out = array.array("h", (32767 if s > 32767 else -32768 if s < -32768 else int(s)
                                for s in acc))
        return out.tobytes()


sound = Sound()
