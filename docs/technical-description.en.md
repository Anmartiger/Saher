# Saher (ساهر): Technical Description
Team Obsibyte · RoboCraft 2.0.0 Phase 2 · Emergency & Crisis Management track

## 1. Architecture
```
 Bedroom                              Home laptop / Raspberry Pi (saher.py, one Python process)
 ESP32 + MQ-7 (CO) + DHT11  ──HTTP POST /reading──►  Rules engine ──level──► Agent (Claude Haiku 5.5)
   + active buzzer          ◄──{buzzer, interval}──   (fixed thresholds)       │ calls tools
 5 V adapter → breadboard power module                  SQLite log            ▼
                                                     Open-Meteo · ntfy push (+ buttons) · reports/ · buzzer
                                                     Dashboard (browser) ◄── human approval ──► phones (ntfy app)
```

- **Sensor node (ESP32):** reads the MQ-7 and DHT11 every 10–120 s, POSTs the raw values, and switches the buzzer
  on the server's answer. It also has its own fail-safe: a very high raw MQ-7 value sounds the buzzer even
  when WiFi or the laptop is down.
- **Rules engine (code, not the LLM):** converts the raw reading to ppm, then sets the level:
  NORMAL < 35 ppm · WARNING 35–70 ppm or +15 ppm in 10 min · DANGER 70–150 ppm ·
  CRITICAL > 150 ppm, +50 ppm in 1 min, or a temperature rise of 8 °C in 2 min while CO ≥ 35 ppm (hazard = **fire**).
  The thresholds come from the UL 2034 alarm points, with an earlier margin. At DANGER and above the buzzer sounds
  automatically.
- **Agent:** when the level leaves NORMAL, an incident opens and the agent gets a goal (*"handle this incident until
  it is resolved"*). It plans its own steps in a tool-calling loop: check the situation, message the family, wait,
  re-check, escalate, ask for approval, write the report, and close the incident. A second goal (*"protect this
  home tonight"*) makes it read the weather forecast, choose the sensor rate and send a bedtime reminder.
- **Watchdog:** if the sensor goes silent, it pushes "the home is unmonitored" instead of staying quiet.
- **Fallback:** if the LLM is unreachable (no internet, no key, an error), a rule-based copy of the same protocol takes
  over the open incident, so the home is never left without escalation.
- **Dashboard:** a live chart, the level, the agent's event log, pending approvals with buttons, and the reports.

## 2. External tools and their roles
| Tool | Real call | Role |
|---|---|---|
| Anthropic Claude API | HTTPS | Planning, tool choice, Jordanian-Arabic messages, incident reports |
| ntfy.sh | HTTPS push | Alerts to the household and emergency-contact phones; action buttons («أنا بخير», approve / reject) call back into Saher |
| Open-Meteo | HTTPS | Tonight's hourly forecast; a cold night (< 5 °C) means faster monitoring and a bedtime reminder |
| ESP32 sensor + buzzer | HTTP on the LAN | Real CO/temperature readings; the buzzer is the physical action in the home |
| SQLite + `reports/` | Local | Readings, events, approvals and incident reports (audit trail) |

There are no stub tools: every tool performs a network call, a physical action or a database write, and its result
comes back to the model.

## 3. Language model and why
**Claude Haiku 5.5** (`claude-haiku-5-5`, set with `SAHER_MODEL`). Reasons: reliable multi-step tool use, good
Arabic dialect writing, low latency in an emergency, and a very low price ($0.10 / $0.50 per million input / output
tokens). The LLM never decides the danger level. It decides *what to do and say* inside limits that the code enforces.

## 4. Human approval point

- **Where:** the `request_civil_defense_approval` tool. It is offered only at DANGER or CRITICAL, and the policy
  asks for it immediately at CRITICAL or fire.
- **What the human sees:** the agent's summary (readings, trend, hazard type, occupants), on the household's and
  the emergency contact's phones and on the dashboard. There are two buttons: **«🚒 بلّغ الدفاع المدني»** (report to
  civil defense) or **«👍 الوضع تحت السيطرة»** (under control).
- **Enforced in code:** `send_civil_defense_report` raises `PermissionError` unless a human chose "report" for that
  approval ID. "Under control" or no answer blocks it. `test_saher.py` checks this.
- **After approval:** the report is saved, and it is pushed to both phones with a **📞 911** call button and a link
  to the report. A person makes the call: Saher does not contact civil defense itself.

## 5. What is done and what is not (honest status)
**Done:** the ESP32 firmware (MQ-7 + DHT11 + buzzer, with a local fail-safe); the rules engine with rate-of-rise and
fire detection; the incident agent with escalation (family → buzzer → emergency contact → approval → report → close);
the night-plan agent using the forecast; the ntfy alerts with working buttons; the approval gate; the sensor-loss
watchdog; the LLM-free fallback; the dashboard; synthetic replay scenarios plus custom input for testing; automated
checks for the thresholds, the approval gate and the close rules.

**Changed from Phase 1 (same problem and same path, different parts):**

- MQ-2 smoke sensor **dropped**, so only the MQ-7 measures CO. Fire is inferred from a fast temperature rise together
  with CO, not from smoke.
- Telegram replaced by **ntfy** (free, no account, works in Jordan, supports action buttons).
- MQTT/Mosquitto replaced by **plain HTTP** (one less server to run; the reply carries the buzzer command).
- DHT22 → **DHT11** (the board we have; one line in the firmware switches it back).
- Power: a 5 V DC adapter through a breadboard power module.

**Not done:**

- The exhaust-fan relay. The buzzer is the only physical action.
- The morning nightly summary report. Reports are written per incident.
- The 60-night synthetic dataset and the 10 virtual homes. We use 6 replay scenarios plus custom curves, and one
  synthetic home.
- MQ-7 accuracy is approximate: the heater is not cycled (5 V/1.4 V) and calibration is single-point. A certified CO
  sensor is needed in a real product.
- No login on the dashboard or the buttons. They are meant for the home LAN, and the ntfy topic names act as shared
  secrets.

## 6. Estimated monthly running cost (one home)
| Item | Estimate |
|---|---|
| Claude Haiku 5.5: 30 night plans (~15k input / 1.5k output tokens each) + ~5 incidents (~300k / 8k each) ≈ 2M input + 85k output tokens | **≈ $0.25** |
| ntfy.sh (free tier) and Open-Meteo (free for non-commercial use) | $0 |
| Electricity: ESP32 + MQ-7 heater (~1 W) and a Raspberry Pi (~5 W), all night | < 0.5 JD |
| **Total running cost** | **under $1 / month** |
| One-time hardware (approximate local prices): ESP32, MQ-7, DHT11, buzzer, breadboard, power module, adapter | ≈ 15–20 JD |

A commercial version would add an Open-Meteo paid plan (or a self-hosted copy) and a self-hosted ntfy server.
