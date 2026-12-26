#!/usr/bin/env python3
"""Send SYNTHETIC sensor readings to Saher, exactly like the ESP32 does.
Used for testing, the demo video, and when the real sensor isn't available. Every reading is tagged
source=synthetic so it is never confused with real data.

  python replay.py slow_rise            # a named scenario
  python replay.py --custom "0:10,30:80,60:200"   # judge's own input: seconds:ppm, linearly interpolated
  python replay.py --list
"""
import argparse, json, sys, time, urllib.request

# (second, CO ppm). Points are interpolated, so curves are smooth.
SCENARIOS = {
    "normal":    [(0, 6), (180, 9)],
    "slow_rise": [(0, 10), (60, 30), (120, 45), (180, 75), (240, 95), (300, 110)],
    "sudden":    [(0, 20), (30, 40), (60, 45), (75, 120), (90, 175), (240, 190)],
    "recovery":  [(0, 60), (30, 85), (90, 40), (150, 12), (300, 8)],
    "dropout":   [(0, 12), (30, 14)],  # then silence -> watchdog says "home unmonitored"
}


def parse_custom(s):
    pts = []
    for part in s.split(","):
        f = [float(x) for x in part.split(":")]
        if len(f) != 2:
            raise ValueError(f"bad point {part!r}: use seconds:ppm")
        pts.append((f[0], f[1]))
    return sorted(pts)


def at(pts, t):
    if t <= pts[0][0]:
        return pts[0][1]
    for (t0, a), (t1, b) in zip(pts, pts[1:]):
        if t <= t1:
            k = (t - t0) / (t1 - t0) if t1 > t0 else 1
            return round(a + (b - a) * k, 1)
    return pts[-1][1]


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
        ppm = at(pts, t)
        body = json.dumps({"co_ppm": ppm, "source": "synthetic"}).encode()
        req = urllib.request.Request(a.url, data=body, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                reply = json.load(r)
            print(f"t={t:5.0f}s  CO={ppm:6.1f} ppm  -> {reply['level']:8}  buzzer={reply['buzzer']}")
        except OSError as e:
            print(f"t={t:5.0f}s  server not reachable: {e}")
        time.sleep(a.every)
    print("scenario finished (readings stop now)")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("stopped")
