#!/usr/bin/env python3
"""Send SYNTHETIC sensor readings to Saher, exactly like the ESP32 does.
Used for testing, the demo video, and when the real sensor isn't available. Every reading is tagged
source=synthetic so it is never confused with real data.

  python replay.py slow_rise            # a named scenario
  python replay.py --custom "0:10,30:80,60:200"   # judge's own input: seconds:ppm[:tempC], linearly interpolated
  python replay.py --list
"""
import argparse, json, sys, time, urllib.request

# (second, CO ppm, temp C). Points are interpolated, so curves are smooth.
SCENARIOS = {
    "normal":    [(0, 6, 21), (180, 9, 22)],
    "slow_rise": [(0, 10, 22), (60, 30, 23), (120, 45, 23), (180, 75, 24), (240, 95, 24), (300, 110, 24)],
    "sudden":    [(0, 20, 22), (30, 40, 22), (60, 45, 22), (75, 120, 23), (90, 175, 23), (240, 190, 23)],
    "fire":      [(0, 15, 22), (40, 40, 24), (80, 60, 33), (120, 90, 41), (240, 120, 48)],
    "recovery":  [(0, 60, 23), (30, 85, 23), (90, 40, 22), (150, 12, 21), (300, 8, 21)],
    "dropout":   [(0, 12, 22), (30, 14, 22)],  # then silence -> watchdog says "home unmonitored"
}


def parse_custom(s):
    pts = []
    for part in s.split(","):
        f = [float(x) for x in part.split(":")]
        if len(f) not in (2, 3):
            raise ValueError(f"bad point {part!r}: use seconds:ppm or seconds:ppm:temp")
        pts.append((f[0], f[1], f[2] if len(f) == 3 else 22.0))
    return sorted(pts)


def at(pts, t):
    if t <= pts[0][0]:
        return pts[0][1:]
    for (t0, *a), (t1, *b) in zip(pts, pts[1:]):
        if t <= t1:
            k = (t - t0) / (t1 - t0) if t1 > t0 else 1
            return tuple(round(x + (y - x) * k, 1) for x, y in zip(a, b))
    return pts[-1][1:]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scenario", nargs="?", default="slow_rise")
    ap.add_argument("--custom")
    ap.add_argument("--url", default="http://127.0.0.1:8000/reading")
    ap.add_argument("--every", type=float, default=3, help="seconds between readings")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    if a.list:
        return print("\n".join(SCENARIOS))
    if not a.custom and a.scenario not in SCENARIOS:
        sys.exit(f"unknown scenario {a.scenario!r}; choose from: {', '.join(SCENARIOS)}")
    pts = parse_custom(a.custom) if a.custom else SCENARIOS[a.scenario]
    t0 = time.time()
    while (t := time.time() - t0) <= pts[-1][0]:
        ppm, temp = at(pts, t)
        body = json.dumps({"co_ppm": ppm, "temp": temp, "hum": 40, "source": "synthetic"}).encode()
        req = urllib.request.Request(a.url, data=body, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                reply = json.load(r)
            print(f"t={t:5.0f}s  CO={ppm:6.1f} ppm  T={temp:4.1f}C  -> {reply['level']:8}  buzzer={reply['buzzer']}")
        except OSError as e:
            print(f"t={t:5.0f}s  server not reachable: {e}")
        time.sleep(a.every)
    print("scenario finished (readings stop now)")


if __name__ == "__main__":
    main()
