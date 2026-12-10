/*
 * Captura CSI (Channel State Information) y la envía por USB.
 *
 * Modo conectado: si settings.h tiene la contraseña correcta, se une a la red y
 *                 hace ping al router a 50 Hz (flujo constante, el mejor).
 * Modo pasivo:    sin contraseña, sintoniza el canal del router más fuerte y
 *                 escucha al emisor que más tramas con CSI genera.
 *
 * Salida: CSI,<ms>,<rssi>,<amp0>,...,<amp63>      Las líneas con '#' son estado.
 */
#include <Arduino.h>
#include <WiFi.h>
#include <math.h>
#include "esp_wifi.h"
#include "ping/ping_sock.h"
#include "lwip/ip_addr.h"
#include "settings.h"

#define FW_VERSION "1.0.0"

static const int kSubcarriers = 64;

struct Frame {
    uint32_t ms;
    int8_t rssi;
    uint8_t amp[kSubcarriers];
};

static QueueHandle_t frames;
static uint8_t targetMac[6];
static volatile bool locked = false;
static uint32_t lastFrameMs = 0;

// Fase de descubrimiento (modo pasivo): cuenta tramas por emisor.
struct Source { uint8_t mac[6]; uint32_t count; };
static Source sources[24];
static volatile int sourceCount = 0;

static void onCsi(void*, wifi_csi_info_t* info) {
    if (!info || !info->buf || info->len < kSubcarriers * 2) return;

    if (!locked) {
        for (int i = 0; i < sourceCount; i++) {
            if (memcmp(sources[i].mac, info->mac, 6) == 0) { sources[i].count++; return; }
        }
        if (sourceCount < 24) {
            memcpy(sources[sourceCount].mac, info->mac, 6);
            sources[sourceCount].count = 1;
            sourceCount++;
        }
        return;
    }

    if (memcmp(info->mac, targetMac, 6) != 0) return;
    uint32_t now = millis();
    if (now - lastFrameMs < 15) return;  // máximo ~65 tramas/s
    lastFrameMs = now;

    Frame f;
    f.ms = now;
    f.rssi = info->rx_ctrl.rssi;
    for (int i = 0; i < kSubcarriers; i++) {
        float im = info->buf[2 * i], re = info->buf[2 * i + 1];
        f.amp[i] = (uint8_t)sqrtf(im * im + re * re);
    }
    xQueueSend(frames, &f, 0);
}

static void enableCsi() {
    wifi_csi_config_t cfg = {};
    cfg.lltf_en = true;  // solo LLTF: 64 subportadoras en todas las tramas OFDM
    esp_wifi_set_promiscuous(true);
    esp_wifi_set_csi_config(&cfg);
    esp_wifi_set_csi_rx_cb(&onCsi, nullptr);
    esp_wifi_set_csi(true);
}

static void startPing(IPAddress gateway) {
    esp_ping_config_t cfg = ESP_PING_DEFAULT_CONFIG();
    ip_addr_t target;
    ipaddr_aton(gateway.toString().c_str(), &target);
    cfg.target_addr = target;
    cfg.count = ESP_PING_COUNT_INFINITE;
    cfg.interval_ms = 20;
    esp_ping_callbacks_t callbacks = {};
    esp_ping_handle_t handle;
    if (esp_ping_new_session(&cfg, &callbacks, &handle) == ESP_OK) esp_ping_start(handle);
}

static bool tryConnected() {
    if (strcmp(WIFI_PASSWORD, "TU_PASSWORD") == 0) return false;
    Serial.printf("# conectando a %s\n", WIFI_SSID);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    uint32_t t0 = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - t0 < 15000) delay(250);
    if (WiFi.status() != WL_CONNECTED) {
        WiFi.disconnect();
        return false;
    }
    WiFi.setSleep(false);
    memcpy(targetMac, WiFi.BSSID(), 6);
    locked = true;
    enableCsi();
    startPing(WiFi.gatewayIP());
    Serial.printf("# modo CONECTADO, canal %d, RSSI %d dBm\n", WiFi.channel(), WiFi.RSSI());
    return true;
}

static void startPassive() {
    Serial.println("# modo PASIVO: buscando redes 2.4 GHz");
    int n = WiFi.scanNetworks();
    if (n <= 0) {
        Serial.println("# no hay redes 2.4 GHz a la vista; reiniciando");
        delay(3000);
        ESP.restart();
    }
    for (int i = 0; i < n; i++)
        Serial.printf("# visible: \"%s\" canal %d, %d dBm\n",
                      WiFi.SSID(i).c_str(), (int)WiFi.channel(i), (int)WiFi.RSSI(i));
    int best = 0;
    for (int i = 1; i < n; i++)
        if (WiFi.RSSI(i) > WiFi.RSSI(best)) best = i;
    int channel = WiFi.channel(best);
    Serial.printf("# red mas fuerte: %s, canal %d, %d dBm\n",
                  WiFi.SSID(best).c_str(), channel, WiFi.RSSI(best));

    enableCsi();
    esp_wifi_set_channel(channel, WIFI_SECOND_CHAN_NONE);
    delay(8000);  // descubrimiento

    int top = -1;
    for (int i = 0; i < sourceCount; i++)
        if (top < 0 || sources[i].count > sources[top].count) top = i;
    if (top < 0) {
        Serial.println("# sin tramas con CSI; reiniciando");
        delay(2000);
        ESP.restart();
    }
    memcpy(targetMac, sources[top].mac, 6);
    locked = true;
    Serial.printf("# emisor elegido %02x:%02x:%02x:%02x:%02x:%02x (%.1f tramas/s)\n",
                  targetMac[0], targetMac[1], targetMac[2], targetMac[3], targetMac[4],
                  targetMac[5], sources[top].count / 8.0f);
}

void setup() {
    Serial.setTxBufferSize(4096);
    Serial.begin(921600);
    delay(300);
    Serial.println("# esp32-csi v" FW_VERSION);
    frames = xQueueCreate(16, sizeof(Frame));
    WiFi.mode(WIFI_STA);
    WiFi.persistent(false);
    if (!tryConnected()) startPassive();
}

void loop() {
    Frame f;
    if (xQueueReceive(frames, &f, pdMS_TO_TICKS(1000))) {
        char line[320];
        int p = snprintf(line, sizeof(line), "CSI,%lu,%d", (unsigned long)f.ms, f.rssi);
        for (int i = 0; i < kSubcarriers; i++)
            p += snprintf(line + p, sizeof(line) - p, ",%u", f.amp[i]);
        Serial.println(line);
    }
}
