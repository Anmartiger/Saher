"""Checks for the safety-critical parts: the rules engine and the human-approval gate. Run: python test_saher.py"""
import os

os.environ["SAHER_DB"] = ":memory:"
os.environ["NTFY_TOPIC_HOME"] = os.environ["NTFY_TOPIC_CONTACT"] = ""  # no pushes during tests
import tempfile
from pathlib import Path

import saher as s
import replay

s.REPORTS = Path(tempfile.mkdtemp())

# rules engine: thresholds from the Phase 1 proposal
assert s.level_of(10) == (0, "co")
assert s.level_of(35)[0] == 1 and s.level_of(20, rise_10m=15)[0] == 1
assert s.level_of(70)[0] == 2 and s.level_of(150)[0] == 2
assert s.level_of(151)[0] == 3 and s.level_of(40, rise_1m=50)[0] == 3
assert s.level_of(40, temp_rise_2m=8) == (3, "fire")
assert s.level_of(20, temp_rise_2m=10) == (0, "co")  # warm room alone is not a fire

# MQ-7 conversion is monotonic: more CO -> lower Rs -> higher pin voltage -> more ppm
assert s.mq7_ppm(500) < s.mq7_ppm(1500) < s.mq7_ppm(3000)

# the approval gate: no civil-defense report without a human "report" decision
s.run_agent = lambda *a, **k: None  # no LLM in tests
s.S["incident"] = None
s.on_reading({"co_ppm": 200, "source": "test"})
inc = s.S["incident"]
assert inc and s.buzzer_on()
aid = s.t_request_civil_defense_approval("test", inc=inc)["approval_id"]
try:
    s.t_send_civil_defense_report(aid, "x", inc=inc)
    raise AssertionError("report sent without approval")
except PermissionError:
    pass
s.decide(aid, "under_control")
try:
    s.t_send_civil_defense_report(aid, "x", inc=inc)
    raise AssertionError("report sent after 'under control'")
except PermissionError:
    pass

# can't close while dangerous or without "I'm safe"; can after both
try:
    s.t_close_incident("x", inc=inc)
    raise AssertionError("closed while dangerous")
except RuntimeError:
    pass
s.ack(inc)
assert not s.buzzer_on()  # "I'm safe" silences the buzzer
s.S["level"] = 0
assert s.t_close_incident("ok", inc=inc)["closed"] == inc and s.S["incident"] is None

# replay interpolation and judge-input parsing
assert replay.at([(0, 0, 20), (10, 100, 30)], 5) == (50.0, 25.0)
assert replay.parse_custom("0:10,30:80:25") == [(0, 10, 22.0), (30, 80, 25.0)]
print("all checks passed")
