<p align="center">
  <img src="docs/img/banner.png" alt="Saher (ساهر): it stays up while you sleep. An AI agent that watches a home's air all night." width="100%">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/agent-Claude%20Haiku%205.5-0F1733" alt="Agent: Claude Haiku 5.5">
  <img src="https://img.shields.io/badge/sensor-ESP32%20%2B%20MQ--7-1C2750" alt="Sensor: ESP32 + MQ-7">
  <img src="https://img.shields.io/badge/alerts-ntfy-EF8A2B" alt="Alerts: ntfy">
  <img src="https://img.shields.io/badge/weather-Open--Meteo-3A9468" alt="Weather: Open-Meteo">
  <img src="https://img.shields.io/badge/civil%20defense-human%20approval%20only-C8372D" alt="Civil defense: human approval only">
</p>

<p align="center">
  <b>Team Obsibyte</b> · RoboCraft 2.0.0, Phase 2 · Emergency &amp; Crisis Management track<br>
  📄 <a href="docs/technical-description.en.pdf">Technical description</a> (<a href="docs/technical-description.ar.pdf">العربية</a>) ·
  🗂️ <a href="docs/data-source.en.pdf">Data source statement</a> (<a href="docs/data-source.ar.pdf">العربية</a>)
</p>

---

## 1 · What Saher does

Saher watches a home's air all night. When carbon monoxide from a heater builds up, it wakes the family. If nobody
answers, it tells a trusted person outside the home. Then it prepares a civil-defense report, and a **human** decides
whether to send it.

<p align="center"><img src="docs/img/arch.png" alt="Architecture: the ESP32 in the living room sends readings over HTTP to Saher's brain (a fixed rules engine plus the Claude agent), which uses Open-Meteo, SQLite and ntfy to reach the household and the emergency contact. A human approves before any report goes to civil defense." width="100%"></p>

## 2 · Danger levels and escalation

<p align="center"><img src="docs/img/levels.png" alt="Four levels: NORMAL below 35 ppm, WARNING 35 to 70 ppm, DANGER 70 to 150 ppm, CRITICAL above 150 ppm or a fast rise. Steps: alert the family, buzzer, emergency contact, a human decides, report and 911." width="100%"></p>

> [!IMPORTANT]
> The approval gate is enforced **in code**, not only in the prompt: `send_civil_defense_report` refuses to run until a
> person presses «🚒 بلّغ الدفاع المدني» for that approval. `test_saher.py` checks it.

## 3 · Requirements
- Python 3.10+ and an Anthropic API key (Claude Haiku 5.5)
- The free **ntfy** app on a phone (Android / iOS), for the alerts and approval buttons
- Hardware: ESP32 on a 30-pin expansion board + MQ-7 (CO) + 0.96" OLED + active buzzer, powered by a 5 V DC adapter
  (wiring in [hardware/wiring.png](hardware/wiring.png) and at the top of `firmware/saher_esp32/saher_esp32.ino`). Without it, `replay.py` sends the same readings.

## 4 · Run in 4 steps
```bash
python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
cp .env.example .env        # add your API key and two random ntfy topic names
python saher.py             # prints the dashboard address
```
4. In the ntfy app, subscribe to both topics from `.env`, and open the dashboard address in a browser.
   The phone must be on the same WiFi as the computer so the notification buttons can reach it.

## 5 · Try this first (2 minutes)
With the ESP32 connected, its readings arrive on their own. To try Saher without the hardware, send test readings
from a second terminal:
```bash
python replay.py sudden     # CO climbs, then jumps +75 ppm in 15 s -> CRITICAL
```
What you should see:
1. On the dashboard, the level goes WARNING → CRITICAL and the buzzer flag turns on.
2. The agent sends a Jordanian-Arabic alert with an **«أنا بخير»** ("I'm safe") button.
3. Nobody answers, so it messages the emergency contact.
4. **Human approval:** a notification and the dashboard show «🚒 بلّغ الدفاع المدني» (report to civil defense) and
   «👍 الوضع تحت السيطرة» (under control). Nothing goes to civil defense until a person presses one.
5. Press "report": the report is saved in `reports/` and shared with a 📞 911 button.
6. Press «أنا بخير», then run `python replay.py recovery`: the agent closes the incident with a final report.

**Other inputs:** `python replay.py --list` shows all scenarios. To try your own curve, run
`python replay.py --custom "0:10,30:90,60:220"` (seconds:ppm). Press «🌙 ابدأ خطة الليلة» on the dashboard to watch
the agent plan the night from the weather forecast. For a shorter demo, set `SAHER_ESCALATE_AFTER=30` in `.env`.

**No API key or no internet?** Saher also runs on a local model through [Ollama](https://ollama.com): start it with
`OLLAMA_CONTEXT_LENGTH=16384 ollama serve`, run `ollama pull qwen3:14b`, then use the four local-model lines in
`.env.example`. Our demo video was recorded this way with a Qwen3 14B model. The rules, tools and approval gate are the same.

## 6 · Real sensor
Flash `firmware/saher_esp32/saher_esp32.ino` with the board set to "ESP32 Dev Module" (copy `secrets.h.example` to
`secrets.h` first). Wiring and power notes are at the top of the file.

> [!WARNING]
> Power the MQ-7 from the **3V3** pin, never a V (5 V) pin: its AO wire goes straight to GPIO34, which takes 3.3 V at most.

Let the MQ-7 warm up for 20 minutes in clean air, then run `python saher.py calibrate` and put the printed `MQ7_R0` in `.env`.

## 7 · Checks
`python test_saher.py` checks the thresholds, the approval gate and the close rules.

## 8 · Data
The main data is **live readings from our own sensor** (ESP32 + MQ-7), tagged `source=esp32`. Readings from
`replay.py` are a synthetic backup for when the sensor isn't connected, and are tagged `source=synthetic`. The home
profile (`home.json`) is made up. No personal data is used. The full statement is in
[docs/data-source.en.pdf](docs/data-source.en.pdf).

## 9 · Documents
| | English | العربية |
|---|---|---|
| Technical description (2 pages) | [PDF](docs/technical-description.en.pdf) | [PDF](docs/technical-description.ar.pdf) |
| Data source statement | [PDF](docs/data-source.en.pdf) | [PDF](docs/data-source.ar.pdf) |

The PDFs and the README images are built from the HTML files in `docs/` with `docs/build.sh` (needs Chromium).
