<h1 align="center">Detector Wi-Fi</h1>

<p align="center">
  Detecta movimiento humano <strong>solo con la señal Wi-Fi</strong>: un <strong>ESP32</strong> mide la <em>Channel State Information</em> (CSI) del router y un detector en Python decide si alguien se mueve. Sin cámaras ni sensores.<br>
  <a href="https://darkatov.github.io/esp32-csi/"><strong>Teoría completa y documentación »</strong></a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-1.0.0-0b6bcb" alt="Versión 1.0.0">
  <img src="https://img.shields.io/badge/ESP32-Arduino-E7352C?logo=espressif&logoColor=fff" alt="ESP32">
  <img src="https://img.shields.io/badge/PlatformIO-build-F5822A?logo=platformio&logoColor=fff" alt="PlatformIO">
  <img src="https://img.shields.io/badge/Python-3-3776AB?logo=python&logoColor=fff" alt="Python 3">
  <img src="https://img.shields.io/badge/Wi--Fi-2.4%20GHz%20CSI-555" alt="Wi-Fi CSI">
</p>

## Cómo funciona

Cada trama Wi-Fi llega al receptor por muchos caminos (directo y rebotes). El chip estima el canal en 64 subportadoras OFDM para poder decodificarla: esa estimación es la CSI. Cuando una persona se mueve, cambia la longitud de los caminos que rebotan en su cuerpo y la forma del canal oscila. El detector mide esa oscilación.

```
Router ──ondas 2,4 GHz──► habitación (rebotes + persona) ──► ESP32 (CSI) ──USB──► detector.py
```

La explicación completa (ondas electromagnéticas, multitrayecto, OFDM, CSI, interacción con el cuerpo, zonas de Fresnel, procesado y modelo) está en la **[página del proyecto](https://darkatov.github.io/esp32-csi/)**.

## Características

- **Firmware ESP32** que extrae la CSI del LLTF (64 subportadoras) y la envía por USB a 921 600 baudios.
- **Dos modos**: conectado (ping al router a 50 Hz, flujo estable) o pasivo (sin contraseña, escucha el emisor más activo).
- **Detector en Python** con calibración robusta (mediana + MAD), sensibilidad ajustable, histéresis y aviso sonoro.
- **Modelo entrenable** en un minuto: regresión logística en Python puro, validada con datos no vistos.
- **Una sola dependencia** en el PC: `pyserial`.

## Requisitos

- Placa ESP32 (probado en AZ-Delivery DevKitC V4, ESP32-WROOM-32).
- Cable micro-USB **de datos** (muchos cables solo cargan).
- Red Wi-Fi de **2,4 GHz**.
- Python 3.9+ y PlatformIO.

## Instalación

```bash
git clone https://github.com/DARKATOV/esp32-csi.git
cd esp32-csi
pip install platformio -r requirements.txt
cp include/settings.example.h include/settings.h   # Windows: copy
```

Edita `include/settings.h` con tu red y contraseña (no se sube a Git) y flashea:

```bash
pio run -t upload
```

## Uso

```bash
python detector.py               # calibra 15 s quieto y detecta
python detector.py --sens 2      # más sensible (menor = más sensible; por defecto 3)
python detector.py --entrenar    # graba 30 s quieto + 30 s movimiento y entrena
python detector.py --port COM5   # fuerza el puerto serie
```

Coloca router y ESP32 en lados opuestos de la habitación (2–5 m) y no los muevas después de calibrar.

## Estructura

| Ruta | Contenido |
|---|---|
| `src/main.cpp` | Firmware: captura CSI, modos conectado/pasivo, salida serie |
| `include/settings.example.h` | Plantilla de configuración Wi-Fi |
| `detector.py` | Detector, calibración y entrenamiento |
| `docs/` | Página del proyecto (GitHub Pages) |

## Limitaciones

Detecta **movimiento**, no presencia quieta. No localiza ni cuenta personas. Es sensible a cambios en la habitación y a movimiento en estancias contiguas. La versión 1.0.0 está probada de forma básica, sin validación sistemática.

---

<p align="center">© ATO LABS · DARKATOV. Todos los derechos reservados.</p>
