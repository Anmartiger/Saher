"""Saher enclosure: tray + screw-on lid, printable on a Bambu Lab A1 without supports.
Build:  FreeCAD.AppImage freecadcmd hardware/case/case.py      (FreeCAD 1.x; writes STL + STEP next to this file)

Layout (X = length, Y = depth, front at Y=0, Z up)
  left bay   : ESP32 on its 30-pin expansion board, ports out of the left end wall (I/O window), 42 mm of
               headroom above the board for jumper wires
  right bay  : sensor bay behind a half-height divider so ESP32 heat stays away from the sensors.
               OLED in the front wall, MQ-7 and buzzer
               hang from the lid under grilles (MQ-7 heat leaves through the top)
The lid snaps on (7 hooks) and can also take 4 M3 screws. Two versions share it: saher-tray (desk, rubber feet) and saher-tray-wall + saher-hanger (wall).
  Wall: stick the hanger to the wall with double-sided tape (rail up, bevelled end on top), then lower the case
  onto it: a dovetail on the hanger slides into the channel on the case back until the case sits on the bevel.
Parts whose sizes vary between sellers are parameters below: MEASURE YOURS before printing.
"""
import math
import os

import FreeCAD as App
import MeshPart
import Part

V = App.Vector
OUT = os.environ.get("CASE_OUT") or os.path.dirname(os.path.abspath(__file__))

# ---------- measure your parts (mm) ----------
BOARD_L, BOARD_W = 72.0, 55.0  # expansion board PCB: long side, short side
STANDOFF = 6.0  # gap under the board for its solder joints
OLED_PCB_W, OLED_PCB_H = 27.5, 27.8  # OLED board, pin header on the top edge
OLED_ACT_W, OLED_ACT_H = 21.8, 10.9  # lit pixel area
OLED_ACT_TOP = 6.0  # from the OLED board's top edge to the top of the lit area
MQ7_D, MQ7_H = 20.0, 15.0  # MQ-7 metal-mesh cap: diameter, height above its board
BUZZER_D, BUZZER_H = 12.0, 9.5

# ---------- case ----------
L, W, H = 160.0, 82.0, 52.0  # tray outside; lid adds LID_T
WALL, FLOOR, R, LID_T = 2.4, 2.4, 8.0, 3.0
FIT = 0.25  # lid lip clearance
BAY = 84.0  # electronics bay inside length
DIV_X = WALL + BAY  # divider wall position
SX = (DIV_X + 2 + L - WALL) / 2  # sensor-bay centre X
OLED_Z = 30.0  # centre of the OLED window
MQ = (SX, 54.0)
BUZ = (148.0, 54.0)
BOSS = [(x, y) for x in (WALL + 3.6, L - WALL - 3.6) for y in (WALL + 3.6, W - WALL - 3.6)]
FONT_DIR = "/usr/share/fonts/truetype/"


def cyl(x, y, z, r, h, d=V(0, 0, 1)):
    return Part.makeCylinder(r, h, V(x, y, z), d)


def fuse(a, *rest):
    rest = [s for s in rest if s is not None]
    return a.fuse(rest).removeSplitter() if rest else a


def box(x, y, z, l, w, h):  # None for a zero-size box (pill slots have no straight part on one axis)
    return Part.makeBox(l, w, h, V(x, y, z)) if min(l, w, h) > 1e-6 else None


def rrect(x, y, z, l, w, h, r):  # rounded rectangle prism, vertical
    return fuse(*[s for s in (box(x + r, y, z, l - 2 * r, w, h), box(x, y + r, z, l, w - 2 * r, h)) if s],
                *[cyl(cx, cy, z, r, h) for cx in (x + r, x + l - r) for cy in (y + r, y + w - r)])


def rr_y(xc, y0, zc, w, h, r, depth):  # rounded rectangle through a wall facing Y (w along X)
    x0, z0 = xc - w / 2, zc - h / 2
    return fuse(*[s for s in (box(x0 + r, y0, z0, w - 2 * r, depth, h), box(x0, y0, z0 + r, w, depth, h - 2 * r)) if s],
                *[cyl(cx, y0, cz, r, depth, V(0, 1, 0)) for cx in (x0 + r, x0 + w - r) for cz in (z0 + r, z0 + h - r)])


def rr_x(x0, yc, zc, w, h, r, depth):  # rounded rectangle through a wall facing X (w along Y)
    y0, z0 = yc - w / 2, zc - h / 2
    return fuse(*[s for s in (box(x0, y0 + r, z0, depth, w - 2 * r, h), box(x0, y0, z0 + r, depth, w, h - 2 * r)) if s],
                *[cyl(x0, cy, cz, r, depth, V(1, 0, 0)) for cy in (y0 + r, y0 + w - r) for cz in (z0 + r, z0 + h - r)])


def text(s, font, height, xc, yc, z, depth):  # engraving tool, centred on (xc, yc)
    faces = []
    for char in Part.makeWireString(s, FONT_DIR, font, height, 0):
        if char:
            faces.append(Part.makeFace(char, "Part::FaceMakerBullseye"))
    sh = Part.makeCompound(faces)
    bb = sh.BoundBox
    sh.translate(V(xc - bb.Center.x, yc - bb.Center.y, z))
    return sh.extrude(V(0, 0, depth))


# ================= tray =================
tray = rrect(0, 0, 0, L, W, H, R)
tray = tray.makeChamfer(0.8, [e for e in tray.Edges if e.BoundBox.ZMax < 1e-6])  # no elephant foot
tray = tray.cut(rrect(WALL, WALL, FLOOR, L - 2 * WALL, W - 2 * WALL, H, R - WALL))

adds = [cyl(x, y, FLOOR, 3.5, H - FLOOR) for x, y in BOSS]  # lid screw bosses
adds.append(box(DIV_X, WALL, FLOOR, 2, W - 2 * WALL, 34 - FLOOR))  # divider, 16 mm wire gap above it

# expansion board: 4 corner pads + L-fences (no screws, so any hole pattern fits)
bx0, by0 = WALL + 2.5, (W - BOARD_W) / 2
FH = STANDOFF + 1.6 + 2.5
for xc, sx in ((bx0, -1), (bx0 + BOARD_L, 1)):
    for yc, sy in ((by0, -1), (by0 + BOARD_W, 1)):
        fx, fy, T, A = xc + sx * 0.4, yc + sy * 0.4, 1.6, 7.0
        adds += [box(min(fx - sx * A, fx + sx * T), min(fy, fy + sy * T), FLOOR, A + T, T, FH),
                 box(min(fx, fx + sx * T), min(fy - sy * A, fy + sy * T), FLOOR, T, A + T, FH),
                 box(min(fx, fx - sx * 7), min(fy, fy - sy * 7), FLOOR, 7, 7, STANDOFF)]

# OLED: glass rests on the front wall, side ribs locate it, chamfered ledge carries it (print-safe)
o_top = OLED_Z + OLED_ACT_H / 2 + OLED_ACT_TOP
o_bot = o_top - OLED_PCB_H
for s in (-1, 1):
    adds.append(box(SX + s * (OLED_PCB_W / 2 + 0.3) + (0 if s > 0 else -1.6), WALL, o_bot - 1.6, 1.6, 5, OLED_PCB_H + 1.6))
ledge = Part.Face(Part.makePolygon([V(0, WALL, o_bot), V(0, WALL + 5, o_bot), V(0, WALL + 5, o_bot - 1.6),
                                    V(0, WALL, o_bot - 6.6), V(0, WALL, o_bot)]))
ledge = ledge.extrude(V(OLED_PCB_W + 3.8, 0, 0))
ledge.translate(V(SX - (OLED_PCB_W + 3.8) / 2, 0, 0))
adds.append(ledge)

tray = fuse(tray, *adds)

cuts = [
    rr_x(-1, by0 + BOARD_W / 2, FLOOR + STANDOFF + 9, BOARD_W - 8, 21, 3, WALL + 2),  # I/O window
    rr_y(SX, -1, OLED_Z, OLED_ACT_W + 1.6, OLED_ACT_H + 1.6, 1, WALL + 2),  # OLED window
    rr_y(SX, -1, OLED_Z, OLED_ACT_W + 6, OLED_ACT_H + 6, 2.5, 1.6),  # bezel recess (1.6 - 1 = 0.6 deep)
]
cuts += [cyl(x, y, H - 12, 1.25, 12.1) for x, y in BOSS]  # M3 self-tapping pilot holes
cuts += [cyl(x, y, -0.1, 5.25, 1.1) for x in (14, L - 14) for y in (12, W - 12)]  # 10 mm rubber feet
for xc in (104, 124, 144):  # sensor bay: low intake slots, back wall
    for zc in (10, 16):
        cuts.append(rr_y(xc, W - WALL - 1, zc, 14, 2.6, 1.3, WALL + 2))
for yc in (42, 48, 54, 60, 66):  # sensor bay: tall slots, right end wall
    cuts.append(rr_x(L - WALL - 1, yc, 25, 2.6, 22, 1.3, WALL + 2))
for xc in (16, 34, 52):  # electronics bay: high exhaust slots, back wall (clear of the wall-mount spine)
    for zc in (38, 44):
        cuts.append(rr_y(xc, W - WALL - 1, zc, 14, 2.6, 1.3, WALL + 2))
band = rrect(-1, -1, 9.5, L + 2, W + 2, 1.2, R + 1).cut(rrect(0.6, 0.6, 9.5, L - 1.2, W - 1.2, 1.2, R - 0.6))
cuts.append(band)  # 0.6 mm accent groove around the base
tray = tray.cut(Part.makeCompound(cuts)).removeSplitter()

# ================= lid =================
TOP = H + LID_T
lid = rrect(0, 0, H, L, W, LID_T, R)
lid = lid.makeChamfer(1.0, [e for e in lid.Edges if e.BoundBox.ZMin > TOP - 1e-6])
o = WALL + FIT
lip = rrect(o, o, H - 5, L - 2 * o, W - 2 * o, 5, R - o).cut(
    rrect(o + 1.6, o + 1.6, H - 5, L - 2 * (o + 1.6), W - 2 * (o + 1.6), 5, R - o - 1.6))
lip = lip.cut(Part.makeCompound([cyl(x, y, H - 5, 4.0, 5) for x, y in BOSS]))


# Snap hooks: flexible arms whose barbs click into openings the tray already has (back vents, right-end
# vents, top of the I/O window). Release: press the barbs in through those openings with a small screwdriver.
def hook(nrm, wf, s, c, aw, bw, zc, e=1.2, ramp=2.0, t=1.4):
    """nrm: wall normal axis; wf: wall inner face; s: +1 if outside is +axis; c: centre along the wall;
    aw/bw: arm/barb width; zc: barb catch (flat top) height, just under the opening's top edge."""
    P = (lambda n, u, z: V(n, u, z)) if nrm == "x" else (lambda n, u, z: V(u, n, z))
    a0 = wf - s * FIT  # arm outer face, FIT away from the wall
    n0, n1 = sorted((a0, a0 - s * t))
    lo, hi = P(n0, c - aw / 2, zc - ramp), P(n1, c + aw / 2, H)
    arm = Part.makeBox(*(abs(hi[i] - lo[i]) for i in range(3)), V(*(min(lo[i], hi[i]) for i in range(3))))
    barb = Part.Face(Part.makePolygon([P(a0, c - bw / 2, zc), P(a0 + s * e, c - bw / 2, zc),
                                       P(a0, c - bw / 2, zc - ramp), P(a0, c - bw / 2, zc)]))
    barb = barb.extrude(P(0, bw, 0) - P(0, 0, 0))
    lo, hi = P(wf - s * 3, c - aw / 2 - 1, H - 5.1), P(wf, c + aw / 2 + 1, H)  # free the arm from the lip
    gap = Part.makeBox(*(abs(hi[i] - lo[i]) for i in range(3)), V(*(min(lo[i], hi[i]) for i in range(3))))
    return arm.fuse(barb), gap


hooks = [hook("y", W - WALL, 1, xc, 9, 8, 39.0) for xc in (16, 34, 52)]  # back vents (z 38 row)
hooks += [hook("x", L - WALL, 1, yc, 5, 1.4, 35.5) for yc in (42, 66)]  # right-end vents, clear of the buzzer
hooks += [hook("x", WALL, -1, W / 2 + dy, 6, 5, 27.6) for dy in (-15, 15)]  # I/O window top, middle left free for plugs
lip = lip.cut(Part.makeCompound([g for _, g in hooks]))
adds = [lip] + [h for h, _ in hooks]
for (cx, cy), d, h in ((MQ, MQ7_D, MQ7_H), (BUZ, BUZZER_D, BUZZER_H)):  # sensor sleeves, shorter than the part
    sl = h - 3
    adds.append(cyl(cx, cy, H - sl, d / 2 + 0.3 + 1.6, sl).cut(cyl(cx, cy, H - sl, d / 2 + 0.3, sl)))
    adds += [cyl(cx + (d / 2 + 0.3) * math.cos(a), cy + (d / 2 + 0.3) * math.sin(a), H - sl, 0.5, sl)
             for a in (0.785, 2.356, 3.927, 5.498)]  # crush ribs: press-fit grip
lid = fuse(lid, *adds)

cuts = []
for x, y in BOSS:  # countersunk M3 holes
    cuts += [cyl(x, y, H - 1, 1.7, LID_T + 2), Part.makeCone(1.7, 3.5, 1.8, V(x, y, TOP - 1.8))]
mx, my = MQ
cuts.append(cyl(mx, my, H - 1, 1.6, LID_T + 2))
cuts += [cyl(mx + rr * math.cos(a), my + rr * math.sin(a), H - 1, d / 2, LID_T + 2)
         for rr, n, d in ((5.0, 6, 2.4), (8.4, 12, 2.2)) for a in [2 * math.pi * i / n for i in range(n)]]
bx, by = BUZ
cuts.append(cyl(bx, by, H - 1, 1.0, LID_T + 2))
cuts += [cyl(bx + 3.2 * math.cos(a), by + 3.2 * math.sin(a), H - 1, 0.8, LID_T + 2)
         for a in [2 * math.pi * i / 6 for i in range(6)]]
for (cx, cy), r in ((MQ, 12.5), (BUZ, 8.0)):  # decorative engraved rings
    cuts.append(cyl(cx, cy, TOP - 0.5, r + 0.6, 1).cut(cyl(cx, cy, TOP - 0.5, r, 1)))
ex = DIV_X / 2
cuts.append(text("ﺮﻫﺎﺳ", "noto/NotoSansArabic-Bold.ttf", 13, ex, 47, TOP - 0.6, 1))  # ساهر
cuts.append(text("SAHER", "dejavu/DejaVuSans-Bold.ttf", 7, ex, 27, TOP - 0.6, 1))
lid = lid.cut(Part.makeCompound(cuts)).removeSplitter()

# ================= wall mount: dovetail channel on the tray back + taped hanger =================
CX, C0 = L / 2, 44.0  # dovetail centre; channel top (bevel starts here, rises 45 deg outward)


def prism_xy(pts, z0, h):  # vertical prism from an XY outline
    return Part.Face(Part.makePolygon([V(x, y, z0) for x, y in pts + pts[:1]])).extrude(V(0, 0, h))


above = Part.Face(Part.makePolygon([V(CX - 50, y, z) for y, z in
                                    ((W - 5, C0 - 5), (W + 20, C0 + 20), (W + 20, 200), (W - 5, 200), (W - 5, C0 - 5))]))
above = above.extrude(V(100, 0, 0))  # everything above the 45 deg bevel plane
# rail: 20 wide at its tip (near the case), 14 at the plate; channel = rail + 0.3 all round
rail = prism_xy([(CX - 10, W + 0.4), (CX + 10, W + 0.4), (CX + 6.9, W + 5.6), (CX - 6.9, W + 5.6)], C0 - 40, 100).cut(above)
chan = prism_xy([(CX - 10.77, W - 0.3), (CX + 10.77, W - 0.3), (CX + 7.29, W + 5.5), (CX - 7.29, W + 5.5)], -1, 100).cut(above)
tray_wall = fuse(tray, box(CX - 15, W - 1, 0, 30, 6.0, H)).cut(chan).removeSplitter()  # spine: 5 mm proud of the back
hanger = fuse(rr_y(CX, W + 5.4, H / 2, 60, H, 4, 3), rail)  # 60 x 52 mm taped face

# ================= export =================
for name, shp in (("tray", tray), ("tray-wall", tray_wall), ("lid", lid), ("hanger", hanger)):
    assert shp.isValid() and len(shp.Solids) == 1, f"{name}: invalid or not one solid"
    shp.exportStep(os.path.join(OUT, f"saher-{name}.step"))
    if name == "lid":  # print it top-down: flip so the A1 gets it bed-ready
        shp = shp.copy()
        shp.rotate(V(0, 0, 0), V(1, 0, 0), 180)
        shp.translate(V(0, W, TOP))
    if name == "hanger":  # taped face down on the bed: flattest surface for the tape
        shp = shp.copy()
        shp.rotate(V(0, 0, 0), V(1, 0, 0), -90)
        shp.translate(V(0, 0, -shp.BoundBox.ZMin))
    MeshPart.meshFromShape(Shape=shp, LinearDeflection=0.03, AngularDeflection=0.15).write(
        os.path.join(OUT, f"saher-{name}.stl"))
    print(f"{name}: {shp.BoundBox.XLength:.1f} x {shp.BoundBox.YLength:.1f} x {shp.BoundBox.ZLength:.1f} mm, "
          f"{shp.Volume / 1000:.1f} cm3")

# ================= MQ-7 shim rings (for caps smaller than MQ7_D) =================
# 5 mm tall: a 1 mm flange rests on the sleeve's open end, a 4 mm collar pushes in past the crush ribs.
# One ring per cap size; notches on the flange edge say which (1 notch = smallest). Print flange down.
RING_CAPS = (17.0, 17.5, 18.0, 18.5)  # MQ-7 cap diameters covered; measure yours and use the closest ring
rib_gap = MQ7_D + 0.6 - 1.0  # bore between the sleeve's crush ribs
rings = []
for n, cap in enumerate(RING_CAPS, 1):
    x = (n - 1) * 28
    r = fuse(cyl(x, 0, 0, MQ7_D / 2 + 1.9, 1.0), cyl(x, 0, 0, rib_gap / 2 + 0.1, 5.0))  # collar presses on the ribs
    r = r.cut(cyl(x, 0, -1, cap / 2 + 0.05, 7))
    for k in range(n):  # ID notches
        a = math.pi / 2 + (k - (n - 1) / 2) * 0.35
        r = r.cut(cyl(x + (MQ7_D / 2 + 1.9) * math.cos(a), (MQ7_D / 2 + 1.9) * math.sin(a), -1, 0.7, 3))
    assert r.isValid() and len(r.Solids) == 1
    rings.append(r)
    print(f"ring {n} ({n} notch{'es' if n > 1 else ''}): cap {cap} mm, wall {(rib_gap + 0.2 - cap) / 2:.2f} mm")
MeshPart.meshFromShape(Shape=Part.makeCompound(rings), LinearDeflection=0.02, AngularDeflection=0.1).write(
    os.path.join(OUT, "saher-mq7-rings.stl"))
