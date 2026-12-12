// Saher sensor node (ESP32, board "ESP32 Dev Module"): reads MQ-7 (CO) + DHT11, POSTs to the Saher agent,
// obeys its buzzer command. Libraries: "DHT sensor library" by Adafruit (+ "Adafruit Unified Sensor").
//
// Power: 5 V DC adapter -> breadboard power module, jumpers on BOTH rails set to 5V.
//   The MQ-7 heater draws ~150 mA, too much for the ESP32's 3.3 V pin, so it runs from the 5 V rail.
//   If the module has a barrel jack + AMS1117 regulator, a 5 V adapter there gives only ~4 V:
//   feed 5 V into the module's USB port instead, or use a 7-12 V adapter on the jack. Measure the rail first.
//
// Wiring
//   5V rail  -> ESP32 VIN, MQ-7 VCC          GND rail -> ESP32 GND, MQ-7 GND, DHT11 GND, buzzer -   (one common ground)
//   ESP32 3V3 -> DHT11 VCC
//   MQ-7 AO  -> 10k -> GPIO34, and GPIO34 -> 20k -> GND   (divider: 5 V max becomes 3.3 V max, ESP32 pins are not 5 V tolerant)
//   DHT11 DATA -> GPIO4
//   Active buzzer + -> GPIO25
// Flashing: unplug the adapter (or disconnect VIN) before plugging the ESP32 into USB, so two supplies don't fight.
#include <WiFi.h>
#include <HTTPClient.h>
#include <DHT.h>
#include "secrets.h"  // copy secrets.h.example -> secrets.h; never commit real WiFi passwords

#define MQ7_PIN 34     // ADC1 pin: ADC2 pins stop working while WiFi is on
#define BUZZER_PIN 25
#define DHT_PIN 4
#define DHT_TYPE DHT11 // DHT22 if that's what's on the board
// ponytail: raw-ADC fail-safe so the buzzer still sounds if the laptop/WiFi is down. Tune after calibration.
#define FAILSAFE_RAW 3000

DHT dht(DHT_PIN, DHT_TYPE);
unsigned long intervalMs = 10000;
bool serverBuzzer = false;

int readMq7() {  // average of 10 samples, 12-bit (0-4095)
  long sum = 0;
  for (int i = 0; i < 10; i++) { sum += analogRead(MQ7_PIN); delay(5); }
  return sum / 10;
}

String num(float v) { return isnan(v) ? "null" : String(v, 1); }

void setup() {
  Serial.begin(115200);
  pinMode(BUZZER_PIN, OUTPUT);
  analogReadResolution(12);
  dht.begin();
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.println("Saher node starting. MQ-7 needs ~20 min warm-up for stable readings.");
}

void loop() {
  int raw = readMq7();
  float t = dht.readTemperature(), h = dht.readHumidity();
  String body = "{\"co_raw\":" + String(raw) + ",\"temp\":" + num(t) + ",\"hum\":" + num(h) + ",\"source\":\"esp32\"}";

  if (WiFi.status() == WL_CONNECTED) {
    WiFiClient client;
    HTTPClient http;
    http.begin(client, SAHER_URL);
    http.addHeader("Content-Type", "application/json");
    http.setTimeout(4000);
    int code = http.POST(body);
    if (code == 200) {
      String r = http.getString();                 // {"buzzer": true, "interval": 10, "level": "..."}
      serverBuzzer = r.indexOf("\"buzzer\": true") >= 0;
      int i = r.indexOf("\"interval\": ");
      if (i >= 0) intervalMs = constrain(r.substring(i + 12).toInt(), 10, 120) * 1000UL;
    }
    Serial.printf("raw=%d t=%s h=%s -> HTTP %d\n", raw, num(t).c_str(), num(h).c_str(), code);
    http.end();
  } else {
    Serial.printf("raw=%d (WiFi down, local fail-safe only)\n", raw);
  }

  digitalWrite(BUZZER_PIN, (serverBuzzer || raw >= FAILSAFE_RAW) ? HIGH : LOW);
  delay(intervalMs);
}
