#!/usr/bin/env python3
"""ساهر Saher: a night-time carbon-monoxide safety agent for one home.

One process does everything:
  * HTTP server   ESP32 (or replay.py) POSTs readings to /reading; people use the dashboard at /
  * rules engine  fixed thresholds decide the danger level (the LLM never changes them)
  * agent         Claude plans the night and handles each incident by calling real tools
Run:  python saher.py          (see README.md)
"""
import html, json, os, re, socket, sqlite3, sys, threading, time, urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
if (HERE / ".env").exists():
    for line in (HERE / ".env").read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

E = os.environ.get
PORT = int(E("SAHER_PORT", "8000"))
MODEL = E("SAHER_MODEL", "claude-haiku-5-5")
THINK = {"thinking": {"type": "disabled"}} if E("SAHER_THINKING") == "off" else {}  # faster on a local model
NTFY = E("NTFY_SERVER", "https://ntfy.sh")
TOPIC_HOME, TOPIC_CONTACT = E("NTFY_TOPIC_HOME", ""), E("NTFY_TOPIC_CONTACT", "")
ESCALATE_AFTER = int(E("SAHER_ESCALATE_AFTER", "120"))  # s without "I'm safe" before the emergency contact is told
LAT, LON = float(E("SAHER_LAT", "32.55")), float(E("SAHER_LON", "35.85"))  # default: Irbid
# MQ-7 calibration knobs. Run `python saher.py calibrate` in clean air and put the printed R0 in .env
MQ7_RL, MQ7_R0 = float(E("MQ7_RL", "10000")), float(E("MQ7_R0", "10000"))
MQ7_VC = float(E("MQ7_VC", "3.3"))  # MQ-7 module supply: 3V3 pin, so AO can never exceed the ESP32's 3.3 V
PROFILE = json.loads((HERE / "home.json").read_text(encoding="utf-8"))
REPORTS = HERE / "reports"
REPORTS.mkdir(exist_ok=True)

LEVELS = ["NORMAL", "WARNING", "DANGER", "CRITICAL"]
LEVELS_AR = ["طبيعي", "تنبيه", "خطر", "حرج"]


# ---------------------------------------------------------------- database
DB = sqlite3.connect(E("SAHER_DB", str(HERE / "saher.db")), check_same_thread=False)
LOCK = threading.RLock()
DB.executescript("""
CREATE TABLE IF NOT EXISTS readings(ts REAL, co_ppm REAL, co_raw REAL, source TEXT);
CREATE TABLE IF NOT EXISTS events(ts REAL, incident INTEGER, kind TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS incidents(id INTEGER PRIMARY KEY, started REAL, hazard TEXT, max_level INTEGER,
                                     acked INTEGER DEFAULT 0, status TEXT DEFAULT 'open', report TEXT);
CREATE TABLE IF NOT EXISTS approvals(id INTEGER PRIMARY KEY, incident INTEGER, created REAL, summary TEXT,
                                     decision TEXT, decided REAL);
""")


def q(sql, *args):
    with LOCK:
        rows = DB.execute(sql, args).fetchall()
        DB.commit()
        return rows


def log(kind, detail, incident=None):
    detail = detail if isinstance(detail, str) else json.dumps(detail, ensure_ascii=False)
    q("INSERT INTO events VALUES(?,?,?,?)", time.time(), incident, kind, detail)
    print(f"[{datetime.now():%H:%M:%S}] {kind}: {detail}", flush=True)


# live state (guarded by LOCK)
S = {"level": 0, "ppm": None, "source": None, "interval": 60,
     "last_ts": 0.0, "incident": None, "silenced": -1, "force_buzzer": False, "unmonitored": False}


# ---------------------------------------------------------------- rules engine (fixed, never set by the LLM)
def mq7_ppm(raw):
    """ESP32 12-bit ADC reading -> CO ppm using the MQ-7 datasheet curve.
    ponytail: constant 5 V heater (no 5 V/1.4 V cycling) and a single-point R0, so values are approximate;
    a certified CO sensor replaces this in a real product."""
    v = min(max(raw / 4095 * 3.3, 0.01), MQ7_VC - 0.01)
    rs = MQ7_RL * (MQ7_VC - v) / v
    return round(99.042 * (rs / MQ7_R0) ** -1.518, 1)


def level_of(ppm, rise_1m=0.0, rise_10m=0.0):
    """Thresholds from the Phase 1 proposal (UL 2034 alarm points with an earlier safety margin)."""
    if ppm > 150 or rise_1m >= 50:
        return 3
    if ppm >= 70:
        return 2
    if ppm >= 35 or rise_10m >= 15:
        return 1
    return 0


def value_ago(col, secs, now):
    r = q(f"SELECT {col} FROM readings WHERE ts BETWEEN ? AND ? AND {col} IS NOT NULL ORDER BY ts DESC LIMIT 1",
          now - secs - 60, now - secs)
    return r[0][0] if r else None


def buzzer_on():
    with LOCK:
        return (S["level"] >= 2 or S["force_buzzer"]) and S["level"] > S["silenced"]


def on_reading(d):
    now = time.time()
    if d.get("co_ppm") is not None:
        ppm = float(d["co_ppm"])
    elif d.get("co_raw") is not None:
        ppm = mq7_ppm(float(d["co_raw"]))
    else:
        raise ValueError("reading needs co_ppm or co_raw")
    q("INSERT INTO readings(ts, co_ppm, co_raw, source) VALUES(?,?,?,?)", now, ppm, d.get("co_raw"),
      d.get("source", "esp32"))

    p1, p10 = value_ago("co_ppm", 60, now), value_ago("co_ppm", 600, now)
    lvl = level_of(ppm, ppm - p1 if p1 is not None else 0, ppm - p10 if p10 is not None else 0)
    with LOCK:
        if S["unmonitored"]:
            S["unmonitored"] = False
            log("sensor_back", "القراءات رجعت", S["incident"])
        prev, inc = S["level"], S["incident"]
        S.update(level=lvl, ppm=ppm, source=d.get("source", "esp32"), last_ts=now)
        if lvl != prev:
            log("level", f"{LEVELS[prev]} -> {LEVELS[lvl]} ({ppm} ppm)", inc)
        if lvl >= 1 and inc is None:
            start_incident(lvl)
        elif inc is not None:
            q("UPDATE incidents SET max_level=MAX(max_level,?) WHERE id=?", lvl, inc)
    return {"buzzer": buzzer_on(), "interval": S["interval"], "level": LEVELS[lvl], "ppm": round(ppm, 1)}


def start_incident(lvl):
    inc = q("INSERT INTO incidents(started,hazard,max_level) VALUES(?,'co',?) RETURNING id", time.time(), lvl)[0][0]
    S.update(incident=inc, silenced=-1, force_buzzer=False)
    log("incident_open", f"#{inc} {LEVELS[lvl]}", inc)
    threading.Thread(target=incident_worker, args=(inc,), daemon=True).start()


def incident_open(inc):
    return q("SELECT status FROM incidents WHERE id=?", inc)[0][0] == "open"


def ack(inc):
    q("UPDATE incidents SET acked=1 WHERE id=?", inc)
    with LOCK:
        S["silenced"], S["force_buzzer"] = S["level"], False
    log("ack", "أهل البيت ضغطوا «أنا بخير»", inc)


def decide(aid, decision):
    if decision not in ("report", "under_control"):
        raise ValueError("decision must be report or under_control")
    r = q("UPDATE approvals SET decision=?, decided=? WHERE id=? AND decision IS NULL RETURNING incident",
          decision, time.time(), aid)
    if r:
        log("human_decision", f"approval #{aid}: {decision}", r[0][0])


def watchdog():
    """A silent sensor on a cold night is itself a hazard: say so instead of staying quiet."""
    while True:
        time.sleep(5)
        with LOCK:
            stale = S["last_ts"] and time.time() - S["last_ts"] > max(3 * S["interval"], 30)
            if not stale or S["unmonitored"]:
                continue
            S["unmonitored"] = True
        log("sensor_lost", "ما في قراءات من الحساس", S["incident"])
        try:
            ntfy(TOPIC_HOME, "ساهر: البيت بلا مراقبة", "الحساس وقف عن الإرسال. تفقدوا الكهربا أو الجهاز، "
                 "وإذا الصوبة شغالة طفوها لحد ما يرجع.", 4)
        except Exception as e:
            log("ntfy_error", repr(e))


# ---------------------------------------------------------------- external tools
def lan_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


BASE = E("SAHER_PUBLIC_URL") or f"http://{lan_ip()}:{PORT}"


def ntfy(topic, title, msg, priority=3, actions=()):
    """Push notification through ntfy (replaces Telegram, which is blocked). Buttons call back into this server."""
    if not topic:
        raise RuntimeError("ntfy topic not configured (NTFY_TOPIC_HOME / NTFY_TOPIC_CONTACT in .env)")
    body = json.dumps({"topic": topic, "title": title, "message": msg, "priority": priority,
                       "actions": list(actions)[:3]}).encode()
    req = urllib.request.Request(NTFY, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.load(r).get("id")


def http_btn(label, path):
    return {"action": "http", "label": label, "url": BASE + path, "method": "POST", "clear": True}


def view_btn(label, url):
    return {"action": "view", "label": label, "url": url}


def situation(inc=None):
    rows = q("SELECT ts, co_ppm FROM readings WHERE ts>=? ORDER BY ts", time.time() - 600)
    trend, last = [], 0.0
    for ts, p in rows:
        if ts - last >= 30:
            trend.append(f"{datetime.fromtimestamp(ts):%H:%M:%S} {p}ppm")
            last = ts
    i = q("SELECT started, hazard, max_level, acked FROM incidents WHERE id=?", inc)[0] if inc else None
    with LOCK:
        out = {"time": f"{datetime.now():%H:%M:%S}", "level": LEVELS[S["level"]],
               "co_ppm": S["ppm"], "data_source": S["source"],
               "buzzer_on": buzzer_on(), "sensor_online": not S["unmonitored"],
               "monitoring_interval_s": S["interval"]}
    if i:
        out.update(incident=inc, seconds_since_start=int(time.time() - i[0]), worst_level=LEVELS[i[2]],
                   household_pressed_im_safe=bool(i[3]),
                   approvals=[{"approval_id": a, "decision": d or "pending"}
                              for a, d in q("SELECT id, decision FROM approvals WHERE incident=?", inc)])
    out["last_10_min"] = trend[-20:]
    return out


def t_get_situation(inc=None):
    return {**situation(inc), "home": PROFILE}


def t_get_weather_forecast(inc=None):
    url = (f"https://api.open-meteo.com/v1/forecast?latitude={LAT}&longitude={LON}"
           "&hourly=temperature_2m,wind_speed_10m&forecast_hours=14&timezone=auto")
    with urllib.request.urlopen(url, timeout=10) as r:
        h = json.load(r)["hourly"]
    temps = h["temperature_2m"]
    return {"source": "open-meteo.com", "min_temp_c_next_14h": min(temps),
            "hourly": [f"{t[-5:]} {c}C wind {w}km/h" for t, c, w in zip(h["time"], temps, h["wind_speed_10m"])]}


def t_set_monitoring_interval(seconds, inc=None):
    seconds = int(min(max(seconds, 10), 120))
    with LOCK:
        S["interval"] = seconds
    return f"sensor will now report every {seconds}s"


def t_send_message(to, text, urgent=False, inc=None):
    if to == "household":
        btns = [http_btn("✅ أنا بخير", f"/ack/{inc}")] if inc else []
        return {"sent": ntfy(TOPIC_HOME, "ساهر", text, 5 if urgent else 3, btns + [view_btn("لوحة ساهر", BASE)])}
    if to == "emergency_contact":
        return {"sent": ntfy(TOPIC_CONTACT, "ساهر: تنبيه طوارئ", text, 5, [view_btn("لوحة ساهر", BASE)])}
    raise ValueError("to must be household or emergency_contact")


def t_sound_buzzer(inc=None):
    with LOCK:
        S["force_buzzer"], S["silenced"] = True, -1
    return "buzzer will sound on the next sensor cycle"


def t_request_civil_defense_approval(summary, inc=None):
    if S["level"] < 2:
        raise RuntimeError("civil defense approval is only offered at DANGER or CRITICAL")
    aid = q("INSERT INTO approvals(incident,created,summary) VALUES(?,?,?) RETURNING id", inc, time.time(), summary)[0][0]
    btns = [http_btn("🚒 بلّغ الدفاع المدني", f"/decide/{aid}?d=report"),
            http_btn("👍 الوضع تحت السيطرة", f"/decide/{aid}?d=under_control"), view_btn("لوحة ساهر", BASE)]
    log("approval_requested", f"#{aid}: {summary}", inc)
    out = {"approval_id": aid, "decision": "pending", "note": "a human decides; use wait to see the answer"}
    try:  # the buttons are also on the dashboard, so a failed push doesn't lose the approval
        for topic in (TOPIC_HOME, TOPIC_CONTACT):
            if topic:
                ntfy(topic, "ساهر: بدنا قرارك", summary, 5, btns)
    except Exception as e:
        out["push_error"] = f"{e} (approval still shown on the dashboard)"
    return out


def t_send_civil_defense_report(approval_id, report_markdown, inc=None):
    r = q("SELECT decision FROM approvals WHERE id=? AND incident=?", approval_id, inc)
    if not r or r[0][0] != "report":
        raise PermissionError("blocked: no human approved reporting to civil defense for this approval_id")
    path = REPORTS / f"incident-{inc}-civil-defense.md"
    path.write_text(report_markdown, encoding="utf-8")
    msg = "تقرير الحادثة جاهز، اتصل بالدفاع المدني 911 واقرأ لهم التقرير."
    for topic in (TOPIC_HOME, TOPIC_CONTACT):
        if topic:
            ntfy(topic, "ساهر: تقرير للدفاع المدني", msg, 5,
                 [view_btn("📞 اتصل 911", "tel:911"), view_btn("📄 التقرير", f"{BASE}/reports/{path.name}")])
    return {"saved": str(path.name), "shared_with": "household + emergency contact", "call": "911"}


def t_wait(seconds=30, inc=None):
    seconds = int(min(max(seconds, 5), 120))
    snap = lambda: (S["level"], S["unmonitored"],
                    q("SELECT acked FROM incidents WHERE id=?", inc)[0][0] if inc else 0,
                    tuple(q("SELECT decision FROM approvals WHERE incident=?", inc)) if inc else ())
    before, end = snap(), time.time() + seconds
    while time.time() < end:
        time.sleep(1)
        if snap() != before:
            return {"woke_because": "situation changed", **situation(inc)}
    return {"woke_because": "time elapsed", **situation(inc)}


def t_close_incident(report_markdown, inc=None):
    i = q("SELECT acked FROM incidents WHERE id=?", inc)[0]
    if S["level"] != 0 or not i[0]:
        raise RuntimeError("cannot close: level must be NORMAL and the household must have pressed «I'm safe»")
    path = REPORTS / f"incident-{inc}.md"
    path.write_text(report_markdown, encoding="utf-8")
    q("UPDATE incidents SET status='closed', report=? WHERE id=?", path.name, inc)
    with LOCK:
        S.update(incident=None, silenced=-1, force_buzzer=False)
    log("incident_closed", path.name, inc)
    return {"closed": inc, "report": path.name}


def obj(props, req=()):
    return {"type": "object", "properties": props, "required": list(req)}


TOOLS = {
    "get_situation": ("Live readings, danger level from the rules engine, 10-minute trend, incident state, home profile.",
                      obj({}), t_get_situation),
    "get_weather_forecast": ("Tonight's hourly temperature/wind for the home's location (Open-Meteo API).",
                             obj({}), t_get_weather_forecast),
    "set_monitoring_interval": ("Set how often the sensor reports (10-120 s). Faster on cold nights.",
                                obj({"seconds": {"type": "integer"}}, ["seconds"]), t_set_monitoring_interval),
    "send_message": ("Push a message to the household's phones or to the pre-approved emergency contact. "
                     "Household messages carry an «I'm safe» button.",
                     obj({"to": {"type": "string", "enum": ["household", "emergency_contact"]},
                          "text": {"type": "string"}, "urgent": {"type": "boolean"}}, ["to", "text"]), t_send_message),
    "sound_buzzer": ("Sound the buzzer in the home now (reversible; silenced when someone presses «I'm safe»).",
                     obj({}), t_sound_buzzer),
    "request_civil_defense_approval": ("Ask the household and the emergency contact to decide: report to civil "
                                       "defense, or 'under control'. The summary is what the human sees.",
                                       obj({"summary": {"type": "string"}}, ["summary"]),
                                       t_request_civil_defense_approval),
    "send_civil_defense_report": ("Save and share the incident report with 911 call button. Only works after a human "
                                  "chose 'report' on that approval_id.",
                                  obj({"approval_id": {"type": "integer"}, "report_markdown": {"type": "string"}},
                                      ["approval_id", "report_markdown"]), t_send_civil_defense_report),
    "wait": ("Wait up to 120 s; returns early when the level, «I'm safe» or a human decision changes.",
             obj({"seconds": {"type": "integer"}}), t_wait),
    "close_incident": ("Close the incident with a final report. Only allowed when level is NORMAL and the household "
                       "pressed «I'm safe».", obj({"report_markdown": {"type": "string"}}, ["report_markdown"]),
                       t_close_incident),
}
NIGHT_TOOLS = ["get_situation", "get_weather_forecast", "set_monitoring_interval", "send_message"]
INCIDENT_TOOLS = ["get_situation", "send_message", "sound_buzzer", "request_civil_defense_approval",
                  "send_civil_defense_report", "wait", "close_incident"]

SYSTEM = f"""You are Saher (ساهر), an AI agent that protects one home at night from carbon monoxide from heaters.

How the system works:
- A fixed rules engine sets the danger level (NORMAL / WARNING / DANGER / CRITICAL) from the CO sensor.
  You never change thresholds. At DANGER and above the buzzer sounds automatically.
- You plan, communicate, escalate and document by calling tools. Every tool call has a real effect.

Escalation policy:
- WARNING: tell the household what to do (ventilate, check the heater). If nobody presses «I'm safe» within
  {ESCALATE_AFTER} s, sound the buzzer.
- DANGER or worse and no «I'm safe» within {ESCALATE_AFTER} s of the alert: message the emergency contact with the
  readings, the room and the number of occupants.
- CRITICAL: request civil-defense approval immediately, but not below CRITICAL: keep waiting and re-checking.
  Only after a human chose "report" may you call send_civil_defense_report with a complete report (address, readings and their trend, occupants, start time).
- What people should do: open windows, turn off the heater, leave the room.

Hard limits: never contact civil defense without human approval; never give medical advice (only civil-defense
safety instructions); never control the gas or the heater; never close an incident on your own judgement alone.

Style: messages to people are short, in Jordanian Arabic dialect (e.g. «افتحوا الشبابيك وطفّوا الصوبة هلأ»),
with the reading in numbers. Arabic letters only, no other language. The gas is «أول أكسيد الكربون».
- To the household: the reading, the room, and what to do now (heater off, windows open, get the vulnerable people out first).
- To the emergency contact: nobody at home is answering, the reading, the room, how many people and who is vulnerable,
  and ask them to go there now.
- Approval summary: the reading and its trend, who is inside, what you already tried, then ask: «نبلّغ الدفاع المدني؟».
- Reports: address, start time, the readings with their times, occupants, and every action taken, one per line.
Work in steps: check the situation, act, wait, re-check, until the job is done.
With every tool call, also write one short sentence in Jordanian Arabic saying why you are taking this step.
All home data is synthetic test data."""


# ---------------------------------------------------------------- the agent loop
def run_agent(goal, tool_names, inc=None, done=lambda: True, max_turns=60):
    import anthropic  # imported here so the rules engine and dashboard work without the SDK installed

    client = anthropic.Anthropic()
    specs = [{"name": n, "description": TOOLS[n][0], "input_schema": TOOLS[n][1]} for n in tool_names]
    msgs = [{"role": "user", "content": goal}]
    for _ in range(max_turns):
        if inc is None and S["incident"]:
            return  # an incident has its own agent: the night planner steps aside
        r = client.messages.create(model=MODEL, max_tokens=4096, system=SYSTEM, tools=specs, messages=msgs, **THINK)
        msgs.append({"role": "assistant", "content": r.content})
        for b in r.content:
            if b.type == "text" and (say := b.text.replace("</think>", "").strip(" \n«»")):
                log("agent", say, inc)
        if r.stop_reason == "tool_use":
            results = []
            for b in r.content:
                if b.type != "tool_use":
                    continue
                try:
                    if b.name not in tool_names:
                        raise KeyError(f"unknown tool {b.name}")
                    out, err = TOOLS[b.name][2](inc=inc, **b.input), False
                except Exception as e:
                    out, err = f"ERROR: {e}", True
                text = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)
                log("tool", {"tool": b.name, "input": b.input, "ok": not err, "result": text[:300]}, inc)
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": text, "is_error": err})
            msgs.append({"role": "user", "content": results})
        elif r.stop_reason in ("end_turn", "stop_sequence") and not done():
            msgs.append({"role": "user", "content": "The incident is still open. Keep handling it "
                                                    "(use wait to monitor, then act)."})
        elif r.stop_reason not in ("end_turn", "stop_sequence"):
            raise RuntimeError(f"agent stopped: {r.stop_reason}")
        else:
            return
    raise RuntimeError("agent hit max_turns")


def incident_worker(inc):
    with LOCK:
        lvl = S["level"]
    goal = (f"Incident #{inc} just opened: level {LEVELS[lvl]}. Handle it from now until it is "
            "resolved: protect the people in the home, escalate according to policy, and close the incident "
            "with a report once it is safe.")
    try:
        run_agent(goal, INCIDENT_TOOLS, inc, done=lambda: not incident_open(inc))
    except Exception as e:
        log("agent_error", repr(e), inc)
        if incident_open(inc):
            fallback_incident(inc)


def fallback_incident(inc):
    """Same protocol without the LLM (no internet / no API key), so the home is never left unprotected."""
    log("fallback", "LLM unavailable: rule-based protocol", inc)
    t0, told_home, told_contact, aid, reported = time.time(), False, False, None, False

    def safe(fn, *a, **k):
        try:
            return fn(*a, inc=inc, **k)
        except Exception as e:
            log("fallback_error", repr(e), inc)

    while incident_open(inc):
        s = situation(inc)
        lvl = LEVELS.index(s["level"])
        if not told_home:
            told_home = True
            safe(t_send_message, "household", f"⚠️ أول أكسيد الكربون {s['co_ppm']} ppm ({LEVELS_AR[lvl]}). "
                 "افتحوا الشبابيك وطفّوا الصوبة واطلعوا من الغرفة، وبعدين اضغطوا «أنا بخير».", urgent=lvl >= 2)
        if lvl >= 2 and not s["household_pressed_im_safe"] and not told_contact and time.time() - t0 > ESCALATE_AFTER:
            told_contact = True
            safe(t_send_message, "emergency_contact", f"ما حدا رد في {PROFILE['address']}: CO {s['co_ppm']} ppm، "
                 f"{PROFILE['occupants']} ساكنين. الرجاء تفقّدهم فورًا.")
        if lvl >= 3 and aid is None:
            r = safe(t_request_civil_defense_approval, f"أول أكسيد الكربون وصل {s['co_ppm']} ppm "
                     "(خطر اختناق). نبلّغ الدفاع المدني؟")
            aid = r and r["approval_id"]
        if aid and not reported and any(a["decision"] == "report" for a in s.get("approvals", [])):
            reported = True
            safe(t_send_civil_defense_report, aid, f"# تقرير حادثة #{inc}\n\nالعنوان: {PROFILE['address']}\n"
                 f"الساكنين: {PROFILE['occupants']}\nالخطر: أول أكسيد الكربون\nآخر القراءات:\n" +
                 "\n".join(f"- {x}" for x in s["last_10_min"]))
        if lvl == 0 and s["household_pressed_im_safe"]:
            safe(t_close_incident, f"# حادثة #{inc} (وضع احتياطي بدون نموذج لغوي)\n\n" +
                 "\n".join(f"- {x}" for x in s["last_10_min"]))
        time.sleep(2)


def night_plan():
    try:
        run_agent("Your goal: protect this home from heating hazards tonight. Make tonight's plan and carry it out "
                  "(e.g. check the forecast, choose the monitoring rate, on a cold night send a bedtime "
                  "reminder: heater off before sleeping, or a window slightly open). "
                  "Take each step once. When the plan is in place, finish with one short sentence in Arabic: the rules "
                  "engine keeps watching all night and calls you if CO rises.",
                  NIGHT_TOOLS)
    except Exception as e:
        log("agent_error", repr(e))
        try:  # fallback: proposal rule, cold night (< 5 C) -> read every 10 s
            cold = t_get_weather_forecast()["min_temp_c_next_14h"] < 5
            t_set_monitoring_interval(10 if cold else 60)
        except Exception as e2:
            log("fallback_error", repr(e2))


# ---------------------------------------------------------------- HTTP: sensor endpoint, buttons, dashboard
def dash():
    inc = S["incident"]
    pending = q("SELECT a.id, a.summary, a.created FROM approvals a JOIN incidents i ON i.id=a.incident "
                "WHERE a.decision IS NULL AND i.status='open' ORDER BY a.id DESC")
    return {"state": situation(inc), "incident": inc,
            "series": q("SELECT ts, co_ppm FROM readings WHERE ts>=? ORDER BY ts", time.time() - 900),
            "pending": [{"id": i, "summary": m, "created": c} for i, m, c in pending],
            "events": [{"ts": ts, "incident": i, "kind": k, "detail": d}
                       for ts, i, k, d in q("SELECT ts, incident, kind, detail FROM events ORDER BY ts DESC LIMIT 60")],
            "reports": [p.name for p in sorted(REPORTS.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)[:6]]}


STATIC = HERE / "static"
TYPES = {".html": "text/html; charset=utf-8", ".svg": "image/svg+xml", ".css": "text/css", ".js": "text/javascript"}


REPORT_PAGE = """<!doctype html><html dir="rtl" lang="ar"><meta charset="utf-8"><title>تقرير ساهر</title>
<style>body{background:#0F1733;color:#E9ECF7;font:19px/1.75 "IBM Plex Sans Arabic","Noto Sans Arabic",system-ui;margin:40px auto;max-width:820px;padding:0 24px;white-space:pre-line}
h1{color:#F5E6C8;font-size:30px;margin:0}b{color:#EF8A2B}</style>{}</html>"""


class H(BaseHTTPRequestHandler):
    def send(self, code, body, ctype="application/json; charset=utf-8"):
        body = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def done(self):  # forms from the dashboard go back to it; ntfy buttons just need a 200
        if "text/html" in self.headers.get("Accept", ""):
            self.send_response(303)
            self.send_header("Location", "/")
            self.end_headers()
        else:
            self.send(200, '{"ok":true}')

    def do_GET(self):
        p = urlparse(self.path).path
        if p == "/api/dash":
            return self.send(200, json.dumps(dash(), ensure_ascii=False))
        if p == "/api/state":
            return self.send(200, json.dumps(situation(S["incident"]), ensure_ascii=False))
        f = STATIC / ("index.html" if p == "/" else Path(p).name)  # .name strips any ../
        if f.suffix in TYPES and f.exists():
            return self.send(200, f.read_bytes(), TYPES[f.suffix])
        if p.startswith("/reports/"):
            f = REPORTS / Path(p).name  # .name strips any ../
            if f.exists():
                md = html.escape(f.read_text(encoding="utf-8"))
                md = re.sub(r"^#+ (.*)$", r"<h1>\1</h1>", re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", md), flags=re.M)
                return self.send(200, REPORT_PAGE.replace("{}", md), TYPES[".html"])
        self.send(404, '{"error":"not found"}')

    def do_POST(self):
        u = urlparse(self.path)
        parts = u.path.strip("/").split("/")
        try:
            if parts == ["reading"]:
                n = int(self.headers.get("Content-Length", 0))
                return self.send(200, json.dumps(on_reading(json.loads(self.rfile.read(n) or b"{}"))))
            if parts[0] == "ack" and len(parts) == 2 and parts[1].isdigit():
                ack(int(parts[1]))
            elif parts[0] == "decide" and len(parts) == 2 and parts[1].isdigit():
                decide(int(parts[1]), parse_qs(u.query).get("d", [""])[0])
            elif parts == ["plan"]:
                threading.Thread(target=night_plan, daemon=True).start()
            else:
                return self.send(404, '{"error":"not found"}')
            self.done()
        except (ValueError, TypeError, json.JSONDecodeError) as e:
            self.send(400, json.dumps({"error": str(e)}))

    def log_message(self, *a):  # keep the console for agent events
        pass


def calibrate():
    """Average the last 2 minutes of raw MQ-7 readings taken in clean air -> R0 (MQ-7 clean-air Rs/R0 ~ 27.5)."""
    raws = [r[0] for r in q("SELECT co_raw FROM readings WHERE co_raw IS NOT NULL AND ts>=?", time.time() - 120)]
    if not raws:
        sys.exit("no raw readings in the last 2 minutes: run the server with the ESP32 in clean air first")
    v = min(max(sum(raws) / len(raws) / 4095 * 3.3, 0.01), MQ7_VC - 0.01)
    print(f"{len(raws)} readings -> put this in .env:  MQ7_R0={MQ7_RL * (MQ7_VC - v) / v / 27.5:.0f}")


if __name__ == "__main__":
    if sys.argv[1:2] == ["calibrate"]:
        calibrate()
        sys.exit()
    threading.Thread(target=watchdog, daemon=True).start()
    print(f"Saher is up.  Dashboard: {BASE}/   Sensor endpoint: POST {BASE}/reading   Model: {MODEL}")
    if not (TOPIC_HOME and TOPIC_CONTACT):
        print("WARNING: set NTFY_TOPIC_HOME and NTFY_TOPIC_CONTACT in .env or no notifications will be sent")
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
