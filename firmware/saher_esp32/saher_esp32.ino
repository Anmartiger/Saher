// Saher sensor node (ESP32, board "ESP32 Dev Module"): reads the MQ-7 (CO), POSTs to the Saher agent,
// obeys its buzzer command, shows the state on a 0.96" SSD1306 OLED.
// Libraries: "Adafruit SSD1306" (+ "Adafruit GFX Library").
//
// Power: 5 V DC adapter -> 30-pin ESP32 expansion board (1 A+). Every part runs from 3V3 or a GPIO,
//   so the V jumper position doesn't matter.
//
// Wiring (each GPIO on the expansion board has a G / V / S row; one common ground)
//   MQ-7    VCC -> 3V3 pin      GND -> G (row 34)   AO -> S (row 34)   DO not connected
//           (3V3 supply: AO can never exceed 3.3 V, so no divider; ESP32 pins are not 5 V tolerant)
//   Buzzer  +   -> S (row 25)   - -> G (row 25)
//   OLED    VCC -> 3V3 pin      GND -> G      SCL -> S (row 22)      SDA -> S (row 21)   (I2C address 0x3C)
// Flashing: unplug the adapter before plugging the ESP32 into USB, so two supplies don't fight.
#include <WiFi.h>
#include <HTTPClient.h>
#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include "secrets.h"  // copy secrets.h.example -> secrets.h; never commit real WiFi passwords

#define MQ7_PIN 34     // ADC1 pin: ADC2 pins stop working while WiFi is on
#define BUZZER_PIN 25
// ponytail: raw-ADC fail-safe so the buzzer still sounds if the laptop/WiFi is down. Tune after calibration.
#define FAILSAFE_RAW 3000

Adafruit_SSD1306 oled(128, 64, &Wire, -1);  // SDA 21, SCL 22 (ESP32 defaults)
bool oledOk = false;
unsigned long intervalMs = 10000;
bool serverBuzzer = false;
String level = "--";
float ppm = NAN;

int readMq7() {  // average of 10 samples, 12-bit (0-4095)
  long sum = 0;
  for (int i = 0; i < 10; i++) { sum += analogRead(MQ7_PIN); delay(5); }
  return sum / 10;
}

// Screen: online -> server's ppm + level; offline -> raw ADC + local fail-safe state. English only (no Arabic font).
void show(int raw, bool online) {
  if (!oledOk) return;  // node keeps working without a screen
  oled.clearDisplay();
  oled.setTextColor(SSD1306_WHITE);
  oled.setTextSize(1); oled.setCursor(0, 0);
  oled.print(online ? "SAHER   online" : "SAHER   OFFLINE");
  oled.setTextSize(2); oled.setCursor(0, 14);
  if (online && !isnan(ppm)) { oled.print("CO "); oled.print((int)ppm); oled.print("ppm"); }
  else { oled.print("raw "); oled.print(raw); }
  oled.setCursor(0, 42);
  oled.print(online ? level : (raw >= FAILSAFE_RAW ? "ALARM" : "--"));
  oled.display();
}

void setup() {
  Serial.begin(115200);
  pinMode(BUZZER_PIN, OUTPUT);
  analogReadResolution(12);
  oledOk = oled.begin(SSD1306_SWITCHCAPVCC, 0x3C);
  if (!oledOk) Serial.println("OLED not found at 0x3C, running without screen");
  else { oled.clearDisplay(); oled.setTextColor(SSD1306_WHITE); oled.setTextSize(2); oled.setCursor(0, 20);
         oled.print("SAHER"); oled.display(); }
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.println("Saher node starting. MQ-7 needs ~20 min warm-up for stable readings.");
}

void loop() {
  int raw = readMq7();
  bool online = false;
  String body = "{\"co_raw\":" + String(raw) + ",\"source\":\"esp32\"}";

  if (WiFi.status() == WL_CONNECTED) {
    WiFiClient client;
    HTTPClient http;
    http.begin(client, SAHER_URL);
    http.addHeader("Content-Type", "application/json");
    http.setTimeout(4000);
    int code = http.POST(body);
    if (code == 200) {
      online = true;
      String r = http.getString();                 // {"buzzer": true, "interval": 10, "level": "NORMAL", "ppm": 12.3}
      serverBuzzer = r.indexOf("\"buzzer\": true") >= 0;
      int i = r.indexOf("\"interval\": ");
      if (i >= 0) intervalMs = constrain(r.substring(i + 12).toInt(), 10, 120) * 1000UL;
      i = r.indexOf("\"level\": \"");
      if (i >= 0) level = r.substring(i + 10, r.indexOf('"', i + 10));
      i = r.indexOf("\"ppm\": ");
      ppm = i >= 0 ? r.substring(i + 7).toFloat() : NAN;
    }
    Serial.printf("raw=%d -> HTTP %d\n", raw, code);
    http.end();
  } else {
    Serial.printf("raw=%d (WiFi down, local fail-safe only)\n", raw);
  }

  digitalWrite(BUZZER_PIN, (serverBuzzer || raw >= FAILSAFE_RAW) ? HIGH : LOW);
  show(raw, online);
  delay(intervalMs);
}
