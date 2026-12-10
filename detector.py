"""Detector de movimiento por Wi-Fi: lee CSI del ESP32 por USB.

    python detector.py              calibra con la habitación quieta y detecta
    python detector.py --entrenar   graba "quieto" y "movimiento" y entrena un modelo
    python detector.py --sens 2     más sensible (por defecto 3; menor = más sensible)
"""
import argparse
import json
import math
import statistics
import sys
import threading
import time
from collections import deque
from pathlib import Path

__version__ = "1.0.0"

MODEL_FILE = Path(__file__).with_name("modelo.json")
WINDOW_S = 1.0


def beep():
    """Pitido por los altavoces del PC, sin frenar la lectura de datos."""
    try:
        import winsound
    except ImportError:
        print("\a", end="", flush=True)
        return
    threading.Thread(target=winsound.Beep, args=(1500, 300), daemon=True).start()


def parse(line):
    """'CSI,ms,rssi,a0..a63' -> lista de amplitudes normalizadas, o None."""
    if not line.startswith("CSI,"):
        return None
    parts = line.strip().split(",")
    if len(parts) != 67:
        return None
    try:
        amps = [int(x) for x in parts[3:]]
    except ValueError:
        return None
    # Subportadoras útiles del LLTF (fuera: las 2 primeras, no válidas en el ESP32,
    # y las bandas de guarda 27-37, que llegan a cero)
    useful = amps[2:27] + amps[38:64]
    mean = sum(useful) / len(useful)
    if mean <= 0:
        return None
    return [a / mean for a in useful]  # normalizar elimina el control de ganancia


class Features:
    """Mide cuánto cambia la forma de la señal en la última ventana."""

    def __init__(self):
        self.frames = deque()  # (t, vector, diferencia con el anterior)

    def add(self, t, vec):
        prev = self.frames[-1][1] if self.frames else vec
        diff = sum(abs(a - b) for a, b in zip(vec, prev)) / len(vec)
        self.frames.append((t, vec, diff))
        while self.frames and t - self.frames[0][0] > WINDOW_S:
            self.frames.popleft()

    def value(self):
        if len(self.frames) < 5:
            return None
        columns = zip(*(f[1] for f in self.frames))
        spread = statistics.fmean(statistics.pstdev(c) for c in columns)
        diffs = sorted(f[2] for f in self.frames)
        jitter = diffs[len(diffs) // 2]  # mediana: ignora picos sueltos
        return [math.log(spread + 1e-6), math.log(jitter + 1e-6)]


def sigmoid(z):
    return 1 / (1 + math.exp(-max(-30, min(30, z))))


def train(quiet, moving, epochs=600, rate=0.2):
    """Regresión logística: aprende a separar 'quieto' de 'movimiento'."""
    data = [(x, 0) for x in quiet] + [(x, 1) for x in moving]
    n = len(data[0][0])
    mean = [statistics.fmean(x[i] for x, _ in data) for i in range(n)]
    std = [statistics.pstdev([x[i] for x, _ in data]) or 1 for i in range(n)]
    scaled = [([(x[i] - mean[i]) / std[i] for i in range(n)], y) for x, y in data]
    w, b = [0.0] * n, 0.0
    for _ in range(epochs):
        gw, gb = [0.0] * n, 0.0
        for x, y in scaled:
            err = sigmoid(sum(wi * xi for wi, xi in zip(w, x)) + b) - y
            gw = [g + err * xi for g, xi in zip(gw, x)]
            gb += err
        w = [wi - rate * g / len(scaled) for wi, g in zip(w, gw)]
        b -= rate * gb / len(scaled)
    return {"mean": mean, "std": std, "w": w, "b": b}


def predict(model, x):
    z = model["b"] + sum(
        w * (v - m) / s for v, m, s, w in zip(x, model["mean"], model["std"], model["w"])
    )
    return sigmoid(z)


# ── Puerto serie ─────────────────────────────────────────────────────────────
def open_port(name):
    import serial
    from serial.tools import list_ports

    if not name:
        found = [p.device for p in list_ports.comports() if p.vid in (0x10C4, 0x1A86)]
        if not found:
            sys.exit("No encuentro el ESP32. Conéctalo por USB.")
        name = found[0]
    port = serial.Serial()
    port.port, port.baudrate, port.timeout = name, 921600, 1
    port.dtr = port.rts = False
    try:
        port.open()
    except serial.SerialException as e:
        sys.exit(f"No puedo abrir {name} (¿otro programa lo usa?): {e}")
    return port


def stream(port):
    """Genera (t, valor) unas 5 veces por segundo."""
    feats, last_out, last_data = Features(), 0.0, time.time()
    while True:
        line = port.readline().decode("utf-8", "replace")
        now = time.time()
        if line.startswith("#"):
            print(line.rstrip())
        vec = parse(line)
        if vec:
            last_data = now
            feats.add(now, vec)
            if now - last_out >= 0.2:
                value = feats.value()
                if value:
                    last_out = now
                    yield now, value
        elif now - last_data > 20:
            print("# sin datos CSI en 20 s: pulsa el botón EN de la placa")
            last_data = now


def record(source, seconds, label):
    for s in range(3, 0, -1):
        print(f"{label} en {s}...", flush=True)
        time.sleep(1)
    source.port.reset_input_buffer()
    samples, start = [], None
    for t, value in source.stream:
        start = start or t
        samples.append(value)
        print(f"\r  grabando {label}: {seconds - (t - start):4.0f} s ", end="", flush=True)
        if t - start >= seconds:
            break
    print()
    return samples


class Source:
    def __init__(self, port):
        self.port, self.stream = port, stream(port)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", help="p. ej. COM15 (se detecta solo)")
    ap.add_argument("--entrenar", action="store_true", help="grabar datos y entrenar")
    ap.add_argument("--sens", type=float, default=3.0, help="menor = más sensible")
    args = ap.parse_args()

    source = Source(open_port(args.port))
    print("Esperando señal del ESP32 (hasta 30 s)...")
    next(source.stream)

    if args.entrenar:
        input("Paso 1: sal de la habitación o quédate totalmente quieto. Pulsa Enter.")
        quiet = record(source, 30, "QUIETO")
        input("Paso 2: camina y mueve los brazos entre el router y la placa. Pulsa Enter.")
        moving = record(source, 30, "MOVIMIENTO")
        cut_q, cut_m = int(len(quiet) * 0.75), int(len(moving) * 0.75)
        model = train(quiet[:cut_q], moving[:cut_m])
        tests = [(x, False) for x in quiet[cut_q:]] + [(x, True) for x in moving[cut_m:]]
        hits = sum((predict(model, x) > 0.5) == y for x, y in tests)
        print(f"Acierto con datos no usados al entrenar: {100 * hits / len(tests):.0f} %")
        MODEL_FILE.write_text(json.dumps(model))
        print(f"Modelo guardado en {MODEL_FILE.name}. Ejecuta: python detector.py")
        return

    model = json.loads(MODEL_FILE.read_text()) if MODEL_FILE.exists() else None
    if model:
        print("Usando tu modelo entrenado (borra modelo.json para volver a calibrar).")
    else:
        input("Pulsa Enter y quédate quieto 15 s para calibrar.")
        base = record(source, 15, "QUIETO")
        mids = [statistics.median(b[i] for b in base) for i in range(2)]
        # Desviación robusta (MAD): un movimiento suelto al calibrar no la dispara
        devs = [
            max(1.4826 * statistics.median(abs(b[i] - mids[i]) for b in base), 0.05)
            for i in range(2)
        ]

    print("Detectando. Ctrl+C para salir.\n")
    hold_until, streak = 0.0, 0
    for t, value in source.stream:
        if model:
            level = predict(model, value)
            active = level > 0.5
        else:
            score = max((value[i] - mids[i]) / devs[i] for i in range(2))
            level = max(0.0, min(1.0, score / (2 * args.sens)))
            active = score > args.sens
        streak = streak + 1 if active else 0
        if streak >= 2:  # dos lecturas seguidas
            if t > hold_until:
                beep()  # pitido al empezar a moverse
            hold_until = t + 1.5
        bar = "█" * int(level * 30)
        state = "*** MOVIMIENTO ***" if t < hold_until else "quieto"
        print(f"\r{bar:<30} {state:<20}", end="", flush=True)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nFin.")
