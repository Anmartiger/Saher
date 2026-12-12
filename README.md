# ساهر Saher: "يسهر عليك وانت نايم"

An AI agent that watches a home's air at night, wakes the family when carbon monoxide builds up from a heater,
tells a trusted person outside the home if nobody answers, and prepares a civil-defense report that a
**human** decides whether to send. Team Obsibyte · RoboCraft 2.0.0 · Emergency & Crisis Management track.

## Requirements
- Python 3.10+ and an Anthropic API key (Claude Haiku 5.5)
- The free **ntfy** app on a phone (Android / iOS), used for alerts and approval buttons
- Hardware: ESP32 + MQ-7 (CO) + DHT11 + active buzzer, powered by a 5 V DC adapter through a breadboard power module
  (wiring in `firmware/saher_esp32/saher_esp32.ino`). Without it, `replay.py` sends the same readings.

## Run in 4 steps
```bash
python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
cp .env.example .env        # add your API key and two random ntfy topic names
python saher.py             # prints the dashboard address
```
4. In the ntfy app, subscribe to both topics from `.env`. Open the dashboard address in a browser.
   The phone must be on the same WiFi as the computer so the notification buttons can reach it.

## Try this first (2 minutes)
In a second terminal:
```bash
python replay.py sudden     # CO climbs, then jumps +75 ppm in 15 s -> CRITICAL
```
What you should see:
1. The level goes WARNING → CRITICAL on the dashboard, and the buzzer flag turns on.
2. The agent sends a Jordanian-Arabic alert with an **«أنا بخير»** button.
3. Nobody answers, so it messages the emergency contact.
4. **Human approval:** a notification and the dashboard show «🚒 بلّغ الدفاع المدني» / «👍 الوضع تحت السيطرة».
   Nothing goes to civil defense until a person presses one (enforced in code, not just in the prompt).
5. Press "report": the report is saved in `reports/` and shared with a 📞 911 button.
6. Press «أنا بخير», then run `python replay.py recovery`: the agent closes the incident with a final report.

Other inputs: `python replay.py --list`, or your own curve with `python replay.py --custom "0:10,30:90,60:220"`
(seconds:ppm[:tempC]). A temperature jump with CO (`python replay.py fire`) switches the instructions to fire mode.
Press «🌙 ابدأ خطة الليلة» on the dashboard to see the agent plan the night from the weather forecast.

For a shorter demo, set `SAHER_ESCALATE_AFTER=30` in `.env`.

## Real sensor
Flash `firmware/saher_esp32/saher_esp32.ino` with board "ESP32 Dev Module" (copy `secrets.h.example` to `secrets.h`
first). Wiring and power notes are at the top of the file: measure the breadboard 5 V rail before connecting the MQ-7. Let the MQ-7 warm up for 20 minutes in clean air, then run `python saher.py calibrate` and put the
printed `MQ7_R0` in `.env`.

## Checks
`python test_saher.py` checks the thresholds, the approval gate and the close rules.

## Data
Readings from `replay.py` are **synthetic** and tagged `source=synthetic`. The home profile (`home.json`) is
synthetic. Real readings come only from our own test sensor. No personal data is used.

## Documents
Technical description: [English](docs/technical-description.en.pdf) · [العربية](docs/technical-description.ar.pdf).
Data source statement: [English](docs/data-source.en.pdf) · [العربية](docs/data-source.ar.pdf).
The PDFs are built from the HTML files next to them with `docs/build.sh` (Chromium).
