# The hand-designed motion of each clip (keys per bone), read by polish2_bl.py.
# Leoric only: the artist's animation.
# Leoric (#3117): the motion design. params(clip, frame 0..100) -> body parameters for polish_bl.py.
# Axes: Blender z up, Leoric faces -y, his right is -x. Euler (pitch, roll, yaw) in degrees about world x, y, z:
# pitch + = lean forward (top toward -y) / toe down, roll + = lean to his left (+x), yaw + = turn left.
import math
from mathutils import Vector, Matrix

def V(*a): return Vector(a)
R_ = math.radians
REST = {}
def init(Bn):
    for s in "RL":
        REST["ankle_" + s] = Bn[s + "_Foot"].head_local.copy()
    REST["chest"] = Bn["chest"].matrix_local.copy()

def smooth(x): x = min(1, max(0, x)); return x * x * (3 - 2 * x)
def smoother(x): x = min(1, max(0, x)); return x * x * x * (x * (6 * x - 15) + 10)
def herm(p0, p1, m0, m1, t):
    t2, t3 = t * t, t * t * t
    return (2 * t3 - 3 * t2 + 1) * p0 + (t3 - 2 * t2 + t) * m0 + (-2 * t3 + 3 * t2) * p1 + (t3 - t2) * m1
def cyc(phi, a, ph=0.0, k=1): return a * math.cos(2 * math.pi * k * (phi - ph))
def Rx(d): return Matrix.Rotation(R_(d), 3, "X")

# ---- feet: heel-to-toe roll, planted feet moving back at ground speed ---------------------------------------
HEEL = V(0, 0.15, -0.30)      # ground pivots relative to the ankle of a flat foot
BALL = V(0, -0.41, -0.30)
def on_pivot(piv, rel, th):
    R = Rx(th); return piv - R @ rel, R

# ---- walk ------------------------------------------------------------------------------------------------
# Velocity 4 (monstats) = 7.1 game units/s (native walks: velocity 3 plants feet at 5.3 u/s); unit scale 0.87,
# so 8.1 Blender units/s. WL is 18 frames at 25 fps = 0.72 s: 5.85 units per cycle, 0.0585 per Blender frame.
W_L = 5.85
W_BETA = 0.6                  # stance share of the cycle (heavy: long double support)
W_Y0 = -1.70                  # flat-ankle y at heel strike, relative to the rest ankle (forward)
W_TH_HEEL, W_TH_OFF = -16.0, 34.0
U_HEEL, U_ROLL = 0.14, 0.60
def w_stance(s, u):
    A = REST["ankle_" + s]; y = W_Y0 + u * W_BETA * W_L
    flat = V(A.x, A.y + y, A.z)
    if u < U_HEEL:
        th = W_TH_HEEL * (1 - (u / U_HEEL) ** 2)
        a, R = on_pivot(flat + HEEL, HEEL, th); Rt = R
    elif u > U_ROLL:
        th = W_TH_OFF * ((u - U_ROLL) / (1 - U_ROLL)) ** 1.6
        a, R = on_pivot(flat + BALL, BALL, th); Rt = Matrix.Identity(3)
    else:
        a, R, Rt = flat, Matrix.Identity(3), Matrix.Identity(3)
    return a, R, Rt
def w_swing(s, v):
    a0, _, _ = w_stance(s, 1.0); a1, _, _ = w_stance(s, 0.0)
    n = (1 - W_BETA) * 100; m = W_L / 100 * n                     # ground speed in swing-phase units
    y = herm(a0.y, a1.y, m * 0.8, m * 0.5, v)
    z = a0.z + (a1.z - a0.z) * smooth(v) + 0.62 * math.sin(math.pi * v ** 0.85) ** 1.2
    x = a0.x + (a1.x - a0.x) * v + (-0.08 if s == "R" else 0.08) * math.sin(math.pi * v)   # swing a touch outward
    th = herm(W_TH_OFF, W_TH_HEEL, 25.0, 0.0, v)
    bend = -W_TH_OFF * (1 - smooth(v / 0.4)) - 6 * smooth((v - 0.6) / 0.4)
    return V(x, y, z), Rx(th), Rx(th + bend)
def w_foot(s, phi):
    p = (phi + (0.0 if s == "R" else 0.5)) % 1.0
    if p < W_BETA: a, R, Rt = w_stance(s, p / W_BETA)
    else: a, R, Rt = w_swing(s, (p - W_BETA) / (1 - W_BETA))
    return {"ankle": a, "R": R, "Rtoe": Rt, "pole": V(-0.2 if s == "R" else 0.2, -1, 0)}

READY_P, READY_D = V(-0.35, -1.45, 5.3), V(0.06, -0.40, 0.92).normalized()

def lagged(fn, phi, lag): return fn((phi - lag) % 1.0)
def walk(f):
    phi = f / 100.0
    # weight: lowest just after each heel strike (0.06, 0.56), highest at mid stance
    bob = lambda q: -0.36 + 0.10 * math.cos(4 * math.pi * (q - 0.31))
    sway = lambda q: -0.13 * math.cos(2 * math.pi * (q - 0.30))            # over the stance foot (R at -x)
    cog = V(sway(phi) , 0.05 * math.sin(4 * math.pi * (phi - 0.08)), bob(phi))
    pel_yaw = cyc(phi, 9.0)                                                 # hip of the forward leg leads
    pel_roll = cyc(phi, 4.5, 0.30)                                          # swing-side hip drops
    # torso: counter-rotates against the pelvis, a few frames late; dips after the impact of each step
    t_yaw = -0.4 * cyc(phi, 9.0, 0.04)   # world: the spine is the cog's child, not the pelvis'
    t_roll = -0.35 * cyc(phi, 4.5, 0.34)
    t_pitch = 9.0 + 2.2 * math.cos(4 * math.pi * (phi - 0.10))
    head = (-6.0 - 2.0 * math.cos(4 * math.pi * (phi - 0.16)), 0.8 * cyc(phi, 4.5, 0.36), -0.8 * t_yaw)
    clav_r = (0, -1.5 * cyc(phi, 1, 0.1), 2.5 * cyc(phi, 1, 0.05)); clav_l = (0, -1.5 * cyc(phi, 1, 0.1), 2.5 * cyc(phi, 1, 0.05))
    # sword: carried with the chest; the tip sways sideways with the weight shift and dips after each step
    bd = READY_D.copy()
    tip_roll = 3.0 * math.cos(2 * math.pi * (phi - 0.42)); tip_pitch = 3.5 * math.cos(4 * math.pi * (phi - 0.20))
    bd = (Matrix.Rotation(R_(tip_roll), 3, "Y") @ Matrix.Rotation(R_(tip_pitch), 3, "X") @ bd).normalized()
    gp = READY_P + V(0, 0, -0.06 * math.cos(4 * math.pi * (phi - 0.18)))
    return {"cog": cog, "cog_rot": (0, 0, 0), "pelvis": (0, pel_roll, pel_yaw), "torso": (t_pitch, t_roll, t_yaw),
            "head": head, "clav_r": clav_r, "clav_l": clav_l, "grip": (gp, bd),
            "foot_R": w_foot("R", phi), "foot_L": w_foot("L", phi)}

# ---- cloth: damped springs driven by the body's acceleration and the legs ---------------------------------
DUR = {"walk": 0.72, "attack1": 0.64, "attack2": 0.80, "neutral": 0.96, "cast": 0.64, "gethit": 0.40, "death": 0.985, "dead": 1.0}
LOOP = {"walk", "neutral"}
def spring(drive, dt, period, zeta, loop):
    w = 2 * math.pi / period; th = drive[0]; v = 0.0; out = []
    for rep in range(4 if loop else 1):
        out = []
        for d in drive:
            v += (w * w * (d - th) - 2 * zeta * w * v) * dt; th += v * dt; out.append(th)
    return out
def deriv2(xs, dt, loop):
    n = len(xs); g = lambda i: xs[i % (n - 1)] if loop else xs[min(max(i, 0), n - 1)]
    return [(g(i + 1) - 2 * g(i) + g(i - 1)) / (dt * dt) for i in range(n)]
HIP = {"R": V(-0.35, -0.3, 4.3), "L": V(1.05, -0.3, 4.2)}
def thigh(p, s):
    a = p["foot_" + s]["ankle"]; h = HIP[s] + p["cog"]
    return math.degrees(math.atan2(a.y - h.y, h.z - a.z))
def cloth(clip, ps):
    dt = DUR[clip] / 100; loop = clip in LOOP
    ax = deriv2([p["cog"].x for p in ps], dt, loop); ay = deriv2([p["cog"].y for p in ps], dt, loop)
    ax = spring(ax, dt, 0.08, 1.0, loop); ay = spring(ay, dt, 0.08, 1.0, loop)          # tame finite-difference spikes
    tR = [thigh(p, "R") for p in ps]; tL = [thigh(p, "L") for p in ps]
    drag = 5.0 if clip == "walk" else 0.0
    groups = {   # bone: (pitch drive, roll drive, period, zeta)
        "C_backCloth_01": ([drag - .55 * y + .25 * max(r, l) for y, r, l in zip(ay, tR, tL)], [.5 * x for x in ax], .45, .3),
        "L_backCloth_01": ([drag - .55 * y + .35 * l for y, l in zip(ay, tL)], [.5 * x for x in ax], .40, .3),
        "R_backCloth_01": ([drag - .55 * y + .35 * r for y, r in zip(ay, tR)], [.5 * x for x in ax], .40, .3),
        "C_frontCloth_01": ([-.4 * y + .45 * min(r, l) for y, r, l in zip(ay, tR, tL)], [.4 * x for x in ax], .40, .35),
        "L_frontCloth_01": ([-.4 * y + .45 * l for y, l in zip(ay, tL)], [.4 * x for x in ax], .35, .35),
        "R_frontCloth_01": ([-.4 * y + .45 * r for y, r in zip(ay, tR)], [.4 * x for x in ax], .35, .35),
        "L_hipCloth": ([-.4 * y + .3 * l for y, l in zip(ay, tL)], [.5 * x for x in ax], .3, .3),
        "R_hipCloth": ([-.4 * y + .3 * r for y, r in zip(ay, tR)], [.5 * x for x in ax], .3, .3),
        "des_belt_flap_01": ([-.7 * y + .3 * r for y, r in zip(ay, tR)], [.7 * x for x in ax], .25, .25),
        "light_belt_flap_01": ([-.7 * y + .3 * l for y, l in zip(ay, tL)], [.7 * x for x in ax], .25, .25),
        "R_shoulderCloth": ([-.5 * y for y in ay], [.6 * x for x in ax], .3, .3),
        "L_shoulderCloth": ([-.5 * y for y in ay], [.6 * x for x in ax], .3, .3),
    }
    out = [dict() for _ in ps]
    for b, (dp, dr, per, z) in groups.items():
        rp, rr = spring(dp, dt, per, z, loop), spring(dr, dt, per, z, loop)
        child = b.replace("_01", "_02") if b.endswith("_01") else None
        cp, cr = spring(rp, dt, per * 0.8, z, loop), spring(rr, dt, per * 0.8, z, loop)
        for i in range(len(ps)):
            out[i][b] = (rp[i], rr[i], 0)
            if child: out[i][child] = (.6 * (cp[i] - rp[i]), .6 * (cr[i] - rr[i]), 0)
            if b == "C_backCloth_01": out[i]["C_backCloth_03"] = (.4 * (cp[i] - rp[i]), .4 * (cr[i] - rr[i]), 0)
    return out

# ---- keyed tracks: (frame, value, ease into this key); ease = ("io"), ("in", p) accelerate, ("out", p) decelerate
def ease(e, x):
    if e == "io": return smooth(x)
    if e == "io5": return smoother(x)
    if e == "lin": return x
    k, p = e
    return x ** p if k == "in" else 1 - (1 - x) ** p
def track(keys, f):
    if f <= keys[0][0]: return keys[0][1]
    for (f0, v0, _), (f1, v1, e) in zip(keys, keys[1:]):
        if f <= f1:
            x = ease(e, (f - f0) / (f1 - f0))
            if isinstance(v0, (tuple, list)): return tuple(a + (b - a) * x for a, b in zip(v0, v1))
            return v0 + (v1 - v0) * x
    return keys[-1][1]

# ---- combat stance (NU, and the ends of every action clip) ------------------------------------------------
ST_COG = (0.0, 0.0, -0.30); ST_TORSO = (8.0, 0.0, 0.0); ST_HEAD = (-6.0, 0.0, 0.0)
ST_FOOT = {"R": 0.35, "L": -0.35}
PIV = V(0.25, -0.3, 6.5)                     # shoulders' centre, chest-rest frame: grip arcs about it
ST_GRIP = (-46.0, 1.66, -0.35); ST_BLADE = 66.0
def grip_from(a, r, x, b, side=0.0):
    a, b, sd = R_(a), R_(b), R_(side)
    p = V(x, PIV.y - r * math.cos(a), PIV.z + r * math.sin(a))
    d = V(math.sin(sd), -math.cos(b) * math.cos(sd), math.sin(b) * math.cos(sd)).normalized()
    return p, d
def foot_at(s, y, lift, th, xo=0.0, pole=None):
    A = REST["ankle_" + s]; flat = V(A.x + xo, A.y + y, A.z)
    if th < 0: a, R = on_pivot(flat + HEEL, HEEL, th); Rt = R
    elif th > 0: a, R = on_pivot(flat + BALL, BALL, th); Rt = Matrix.Identity(3)
    else: a, R, Rt = flat, Matrix.Identity(3), Matrix.Identity(3)
    return {"ankle": a + V(0, 0, lift), "R": R, "Rtoe": Rt, "pole": V(*pole) if pole else V(-0.25 if s == "R" else 0.25, -1, 0)}

# ---- A1: two-handed overhead strike, hit on game frame 9 of 16 (Blender 56) --------------------------------
# anticipation (dip, load back onto the right leg, twist, sword back over the shoulder, hang), then the hips fire
# first, the chest, the arms, the blade last (whip); impact with a stomp of the front foot; overshoot, rebound, recover.
HIT = 56
A1 = {
    "cog": [(0, ST_COG, "io"), (10, (0.0, -0.03, -0.37), "io"), (34, (-0.12, 0.26, -0.40), "io"), (40, (-0.13, 0.28, -0.42), ("out", 2)),
            (HIT, (0.08, -0.62, -0.72), ("in", 1.6)), (62, (0.08, -0.66, -0.80), ("out", 2)), (72, (0.06, -0.60, -0.74), "io"), (100, ST_COG, "io5")],
    "pelvis": [(0, (0, 0, 0), "io"), (30, (-4, 0, -14), "io"), (35, (-4, 0, -15), "io"), (HIT - 2, (12, 0, 10), ("in", 1.5)), (62, (14, 0, 11), ("out", 2)),
               (100, (0, 0, 0), "io5")],
    "torso": [(0, ST_TORSO, "io"), (10, (11, 0, 2), "io"), (34, (-10, 4, -24), "io"), (40, (-12, 5, -27), ("out", 2)), (HIT, (38, -3, 6), ("in", 1.8)),
              (62, (44, -3, 8), ("out", 2)), (72, (38, -2, 6), "io"), (100, ST_TORSO, "io5")],
    "head": [(0, ST_HEAD, "io"), (34, (6, 0, 18), "io"), (40, (6, 0, 20), "io"), (HIT + 2, (-22, 0, -4), ("in", 1.8)), (64, (-25, 0, -4), ("out", 2)),
             (100, ST_HEAD, "io5")],
    "clav": [(0, 0.0, "io"), (34, 10.0, "io"), (40, 11.0, "io"), (HIT, -6.0, ("in", 2)), (100, 0.0, "io5")],
    "a": [(0, -46.0, "io"), (10, -52.0, "io"), (34, 106.0, "io"), (40, 110.0, ("out", 2)), (HIT, -20.0, ("in", 1.8)), (62, -30.0, ("out", 2)),
          (72, -25.0, "io"), (100, -46.0, "io5")],
    "r": [(0, 1.66, "io"), (34, 1.55, "io"), (40, 1.55, "io"), (HIT, 1.85, ("in", 1.8)), (62, 1.9, ("out", 2)), (100, 1.66, "io5")],
    "x": [(0, -0.35, "io"), (34, -0.45, "io"), (40, -0.45, "io"), (HIT, 0.05, ("in", 1.5)), (100, -0.35, "io5")],
    "b": [(0, 66.0, "io"), (10, 60.0, "io"), (34, 198.0, "io"), (40, 206.0, ("out", 2)), (HIT, 2.0, ("in", 2.0)), (62, -8.0, ("out", 2)),
          (72, -4.0, "io"), (100, 66.0, "io5")],
    "side": [(0, 0.0, "io"), (34, -8.0, "io"), (HIT, 0.0, ("in", 2)), (100, 0.0, "io")],
    "rp": [(0, (-1, 0.3, -0.6), "io"), (30, (-1, 0.0, -0.25), "io"), (42, (-1, 0.0, -0.25), "io"), (HIT, (-1, 0.3, -0.6), "io")],
    "lp": [(0, (1, 0.3, -0.6), "io"), (30, (1, -0.8, -0.2), "io"), (42, (1, -0.8, -0.2), "io"), (HIT, (1, 0.3, -0.6), "io")],
    "R_th": [(0, 0.0, "io"), (42, 0.0, "io"), (HIT, 22.0, ("in", 1.5)), (62, 24.0, ("out", 2)), (76, 0.0, "io")],
    "L_y": [(0, -0.35, "io"), (38, -0.25, "io"), (53, -1.25, ("out", 1.6)), (76, -1.25, "io"), (92, -0.35, "io")],
    "L_z": [(0, 0.0, "io"), (38, 0.0, "io"), (45, 0.55, ("out", 2)), (53, 0.0, ("in", 2)), (76, 0.0, "io"), (84, 0.3, ("out", 2)), (92, 0.0, ("in", 2))],
    "L_th": [(0, 0.0, "io"), (38, 0.0, "io"), (45, -10.0, "io"), (53, -12.0, "io"), (HIT, 0.0, ("in", 2)), (76, 0.0, "io"), (82, 10.0, "io"),
             (88, -6.0, "io"), (92, 0.0, ("in", 2))],
}
RP0, LP0 = (-1, 0.3, -0.6), (1, 0.3, -0.6)
def action(K, f):
    def T(k, d=None):
        return track(K[k], f) if k in K else d
    c = T("clav", 0.0); gp, bd = grip_from(T("a"), T("r"), T("x"), T("b"), T("side", 0.0))
    p = {"cog": V(*T("cog")), "cog_rot": T("cog_rot", (0, 0, 0)), "pelvis": T("pelvis", (0, 0, 0)), "torso": T("torso"),
         "head": T("head"), "jaw": (T("jaw", 0.0), 0, 0), "clav_r": (0, c, 0), "clav_l": (0, -c, 0), "grip": (gp, bd),
         "poles": (V(*T("rp", RP0)), V(*T("lp", LP0))),
         "foot_R": foot_at("R", T("R_y", ST_FOOT["R"]), T("R_z", 0.0), T("R_th", 0.0), pole=T("R_pole")),
         "foot_L": foot_at("L", T("L_y", ST_FOOT["L"]), T("L_z", 0.0), T("L_th", 0.0), pole=T("L_pole"))}
    if "gw" in K:
        gwp, gwd = K["grip_w"]; p["gw"] = T("gw"); p["grip_w"] = (V(*gwp), V(*gwd).normalized())
    return p
def attack1(f): return action(A1, f)

# ---- NU: combat stance, breathing (12 frames at speed 128 = 0.96 s, one breath, loops) -------------------------
def neutral(f):
    ph = f / 100.0; br = 0.5 - 0.5 * math.cos(2 * math.pi * ph)            # 0 exhaled .. 1 inhaled (at 0.5)
    lag = lambda d: 0.5 - 0.5 * math.cos(2 * math.pi * (ph - d))
    gp, bd = grip_from(-46.0 + 2.0 * lag(0.08), 1.66, -0.35, 66.0 - 3.0 * lag(0.14), 1.8 * math.sin(2 * math.pi * (ph - 0.2)))
    return {"cog": V(0.03 * math.sin(2 * math.pi * ph), 0, -0.30 - 0.04 * (1 - br)), "cog_rot": (0, 0, 0),
            "pelvis": (0, 1.2 * math.sin(2 * math.pi * ph), 0), "torso": (8.0 - 2.2 * br, -0.8 * math.sin(2 * math.pi * ph), 1.0 * math.sin(2 * math.pi * (ph - 0.1))),
            "head": (-6.0 + 2.5 * lag(0.12), 0, 3.0 * math.sin(2 * math.pi * (ph - 0.25))), "jaw": (2.0 * lag(0.1), 0, 0),
            "clav_r": (0, 2.5 * br, 0), "clav_l": (0, -2.5 * br, 0), "grip": (gp, bd),
            "foot_R": foot_at("R", ST_FOOT["R"], 0.0, 0.0), "foot_L": foot_at("L", ST_FOOT["L"], 0.0, 0.0)}

# ---- A2: diagonal cleave from over the right shoulder down across to his left; hit on game frame 7 of 20 (BF 35) -----
H2 = 35
A2 = {
    "cog": [(0, ST_COG, "io"), (18, (-0.10, 0.20, -0.40), "io"), (24, (-0.11, 0.22, -0.42), ("out", 2)), (H2, (0.14, -0.40, -0.66), ("in", 1.6)),
            (42, (0.16, -0.44, -0.72), ("out", 2)), (55, (0.12, -0.38, -0.66), "io"), (100, ST_COG, "io5")],
    "pelvis": [(0, (0, 0, 0), "io"), (16, (-3, 2, -18), "io"), (21, (-3, 2, -19), "io"), (H2 - 1, (8, -2, 16), ("in", 1.5)), (42, (9, -2, 18), ("out", 2)),
               (100, (0, 0, 0), "io5")],
    "torso": [(0, ST_TORSO, "io"), (18, (-6, 8, -32), "io"), (24, (-7, 9, -35), ("out", 2)), (H2, (30, -8, 24), ("in", 1.8)),
              (42, (34, -9, 30), ("out", 2)), (55, (30, -7, 24), "io"), (100, ST_TORSO, "io5")],
    "head": [(0, ST_HEAD, "io"), (18, (4, -3, 22), "io"), (24, (4, -3, 24), "io"), (H2 + 2, (-18, 4, -14), ("in", 1.8)), (46, (-20, 4, -16), ("out", 2)),
             (100, ST_HEAD, "io5")],
    "clav": [(0, 0.0, "io"), (18, 9.0, "io"), (24, 10.0, "io"), (H2, -6.0, ("in", 2)), (100, 0.0, "io5")],
    "a": [(0, -46.0, "io"), (18, 96.0, "io"), (24, 100.0, ("out", 2)), (H2, -24.0, ("in", 1.8)), (42, -32.0, ("out", 2)), (55, -28.0, "io"), (100, -46.0, "io5")],
    "r": [(0, 1.66, "io"), (18, 1.55, "io"), (24, 1.55, "io"), (H2, 1.60, ("in", 1.8)), (42, 1.62, ("out", 2)), (100, 1.66, "io5")],
    "x": [(0, -0.35, "io"), (18, -0.75, "io"), (24, -0.78, "io"), (H2, 0.40, ("in", 1.6)), (42, 0.40, ("out", 2)), (55, 0.25, "io"), (100, -0.35, "io5")],
    "b": [(0, 66.0, "io"), (18, 192.0, "io"), (24, 198.0, ("out", 2)), (H2, 0.0, ("in", 2.0)), (42, -10.0, ("out", 2)), (55, -6.0, "io"), (100, 66.0, "io5")],
    "side": [(0, 0.0, "io"), (18, -28.0, "io"), (24, -30.0, "io"), (H2, 34.0, ("in", 2.0)), (42, 42.0, ("out", 2)), (55, 30.0, "io"), (100, 0.0, "io5")],
    "rp": [(0, RP0, "io"), (14, (-1, 0.0, -0.25), "io"), (26, (-1, 0.0, -0.25), "io"), (H2, RP0, "io")],
    "lp": [(0, LP0, "io"), (14, (1, -0.8, -0.2), "io"), (26, (1, -0.8, -0.2), "io"), (H2, LP0, "io")],
    "R_th": [(0, 0.0, "io"), (24, 0.0, "io"), (H2, 18.0, ("in", 1.5)), (42, 20.0, ("out", 2)), (64, 0.0, "io")],
    "L_y": [(0, -0.35, "io"), (24, -0.35, "io"), (33, -0.85, ("out", 1.6)), (64, -0.85, "io"), (82, -0.35, "io")],
    "L_z": [(0, 0.0, "io"), (24, 0.0, "io"), (28, 0.35, ("out", 2)), (33, 0.0, ("in", 2)), (64, 0.0, "io"), (72, 0.25, ("out", 2)), (82, 0.0, ("in", 2))],
    "L_th": [(0, 0.0, "io"), (24, 0.0, "io"), (28, -8.0, "io"), (33, -10.0, "io"), (H2 + 1, 0.0, ("in", 2)), (64, 0.0, "io"), (70, 8.0, "io"),
             (78, -5.0, "io"), (82, 0.0, ("in", 2))],
}
def attack2(f): return action(A2, f)

# ---- SC: command: sword raised high with a roar, then driven point-first into the ground on game frame 11 (BF 69) ---
HS = 69
SC = {
    "cog": [(0, ST_COG, "io"), (8, (0, 0.02, -0.38), "io"), (34, (0, 0.10, -0.16), "io"), (52, (0, 0.12, -0.14), "io"),
            (HS, (0, -0.35, -0.78), ("in", 1.8)), (76, (0, -0.37, -0.84), ("out", 2)), (84, (0, -0.35, -0.80), "io"), (100, ST_COG, "io5")],
    "torso": [(0, ST_TORSO, "io"), (8, (12, 0, 0), "io"), (34, (-14, 0, 3), "io"), (52, (-16, 0, 3), "io"), (HS, (30, 0, 0), ("in", 2.0)),
              (76, (34, 0, 0), ("out", 2)), (100, ST_TORSO, "io5")],
    "head": [(0, ST_HEAD, "io"), (34, (-24, 0, 0), "io"), (52, (-26, 2, 0), "io"), (HS, (-6, 0, 0), ("in", 2)), (100, ST_HEAD, "io5")],
    "jaw": [(0, 0.0, "io"), (30, 0.0, "io"), (40, 22.0, ("out", 2)), (56, 20.0, "io"), (66, 6.0, "io"), (100, 0.0, "io")],
    "clav": [(0, 0.0, "io"), (34, 12.0, "io"), (52, 13.0, "io"), (HS, -4.0, ("in", 2)), (100, 0.0, "io5")],
    "a": [(0, -46.0, "io"), (8, -52.0, "io"), (34, 74.0, "io"), (52, 78.0, "io"), (HS, -62.0, ("in", 2.0)), (76, -66.0, ("out", 2)), (84, -64.0, "io"),
          (100, -46.0, "io5")],
    "r": [(0, 1.66, "io"), (34, 1.75, "io"), (52, 1.78, "io"), (HS, 1.75, ("in", 2)), (100, 1.66, "io5")],
    "x": [(0, -0.35, "io"), (34, 0.15, "io"), (52, 0.15, "io"), (HS, 0.1, "io"), (100, -0.35, "io5")],
    "b": [(0, 66.0, "io"), (34, 94.0, "io"), (52, 98.0, "io"), (60, 70.0, ("in", 1.5)), (HS, -28.0, ("in", 1.6)), (80, -28.0, "io"), (100, 66.0, "io5")],
    "rp": [(0, RP0, "io"), (30, (-1, -0.3, -0.4), "io"), (56, (-1, -0.3, -0.4), "io"), (HS, RP0, "io")],
    "lp": [(0, LP0, "io"), (30, (1, -0.3, -0.4), "io"), (56, (1, -0.3, -0.4), "io"), (HS, LP0, "io")],
    "R_th": [(0, 0.0, "io"), (52, 0.0, "io"), (HS, 10.0, ("in", 1.5)), (84, 0.0, "io")],
}
def cast(f): return action(SC, f)

# ---- GH: a heavy recoil (0.4 s): the hit snaps the chest back, the sword jerks up, the weight rocks back and returns --
GH = {
    "cog": [(0, ST_COG, "io"), (18, (0.04, 0.24, -0.38), ("out", 2.5)), (40, (0.03, 0.20, -0.40), "io"), (100, ST_COG, "io5")],
    "pelvis": [(0, (0, 0, 0), "io"), (18, (-4, 0, -6), ("out", 2.5)), (100, (0, 0, 0), "io5")],
    "torso": [(0, ST_TORSO, "io"), (16, (-10, -4, -12), ("out", 2.5)), (40, (-6, -3, -9), "io"), (100, ST_TORSO, "io5")],
    "head": [(0, ST_HEAD, "io"), (22, (-24, 0, -10), ("out", 2.2)), (48, (-14, 0, -6), "io"), (100, ST_HEAD, "io5")],
    "jaw": [(0, 0.0, "io"), (20, 14.0, ("out", 2)), (60, 4.0, "io"), (100, 0.0, "io")],
    "clav": [(0, 0.0, "io"), (16, 7.0, ("out", 2)), (100, 0.0, "io5")],
    "a": [(0, -46.0, "io"), (20, -30.0, ("out", 2.2)), (44, -36.0, "io"), (100, -46.0, "io5")],
    "r": [(0, 1.66, "io"), (20, 1.5, ("out", 2)), (100, 1.66, "io5")],
    "x": [(0, -0.35, "io"), (20, -0.45, ("out", 2)), (100, -0.35, "io5")],
    "b": [(0, 66.0, "io"), (24, 92.0, ("out", 2.0)), (50, 80.0, "io"), (100, 66.0, "io5")],
    "side": [(0, 0.0, "io"), (24, -8.0, ("out", 2)), (100, 0.0, "io5")],
    "L_y": [(0, -0.35, "io"), (10, -0.35, "io"), (22, -0.05, ("out", 2)), (100, -0.35, "io5")],
    "L_z": [(0, 0.0, "io"), (10, 0.0, "io"), (15, 0.18, ("out", 2)), (22, 0.0, ("in", 2)), (100, 0.0, "io")],
    "L_th": [(0, 0.0, "io"), (12, 6.0, "io"), (22, 0.0, ("in", 2)), (100, 0.0, "io")],
}
def gethit(f): return action(GH, f)

# ---- DT: recoil, the knees give, he kneels, topples forward onto his face; the sword falls flat at his right --------
DT_END = {"cog": (0.25, -1.40, -3.95), "cog_rot": (84, -6, 8), "torso": (6, 6, 10), "head": (0, 10, 38)}
DT = {
    "cog": [(0, ST_COG, "io"), (10, (0.0, 0.26, -0.28), ("out", 2.5)), (22, (0.05, 0.18, -0.85), "io"), (40, (0.10, -0.10, -1.95), ("in", 1.6)),
            (50, (0.10, -0.14, -1.98), "io"), (72, (0.22, -1.30, -3.90), ("in", 1.8)), (79, (0.24, -1.36, -3.78), ("out", 2)),
            (88, DT_END["cog"], ("in", 1.6)), (100, DT_END["cog"], "io")],
    "cog_rot": [(0, (0, 0, 0), "io"), (50, (6, 0, 0), "io"), (72, (80, -5, 7), ("in", 1.8)), (79, (76, -5, 7), ("out", 2)),
                (88, DT_END["cog_rot"], ("in", 1.6)), (100, DT_END["cog_rot"], "io")],
    "pelvis": [(0, (0, 0, 0), "io"), (10, (-5, 0, -4), ("out", 2)), (40, (8, 0, 0), "io"), (100, (0, 0, 0), "io")],
    "torso": [(0, ST_TORSO, "io"), (10, (-16, 0, -8), ("out", 2.5)), (22, (4, 4, -4), "io"), (40, (22, 6, 2), "io"), (50, (26, 7, 2), "io"),
              (72, (8, 6, 10), ("in", 1.8)), (100, DT_END["torso"], "io")],
    "head": [(0, ST_HEAD, "io"), (10, (-22, 0, -6), ("out", 2.5)), (30, (14, 6, 0), "io"), (50, (26, 8, 0), "io"), (72, (4, 8, 30), "io"),
             (80, (-6, 10, 40), ("out", 2)), (100, DT_END["head"], "io")],
    "jaw": [(0, 0.0, "io"), (10, 18.0, ("out", 2)), (40, 10.0, "io"), (80, 20.0, "io"), (100, 14.0, "io")],
    "clav": [(0, 0.0, "io"), (10, 6.0, "io"), (40, -4.0, "io"), (100, -2.0, "io")],
    "a": [(0, -46.0, "io"), (10, -30.0, ("out", 2)), (40, -72.0, "io"), (100, -80.0, "io")],
    "r": [(0, 1.66, "io"), (40, 1.8, "io"), (100, 1.85, "io")],
    "x": [(0, -0.35, "io"), (40, -0.4, "io"), (100, -0.6, "io")],
    "b": [(0, 66.0, "io"), (10, 84.0, ("out", 2)), (40, -10.0, "io"), (100, -20.0, "io")],
    "gw": [(0, 0.0, "io"), (52, 0.0, "io"), (80, 1.0, ("in", 2)), (100, 1.0, "io")],
    "grip_w": ((0.55, -4.55, 0.32), (-0.70, -0.71, 0.02)),
    "R_pole": [(0, (-0.25, -1, 0), "io"), (52, (-0.25, -1, -0.2), "io"), (76, (-0.1, -0.3, -1), "io")],
    "L_pole": [(0, (0.25, -1, 0), "io"), (52, (0.25, -1, -0.2), "io"), (76, (0.1, -0.3, -1), "io")],
    "R_y": [(0, 0.35, "io"), (10, 0.55, "io"), (40, 1.55, "io"), (52, 1.55, "io"), (76, 3.40, "io"), (100, 3.45, "io")],
    "R_z": [(0, 0.0, "io"), (40, 0.0, "io"), (76, 0.15, "io"), (100, 0.1, "io")],
    "R_th": [(0, 0.0, "io"), (10, 0.0, "io"), (40, 62.0, "io"), (76, 78.0, "io"), (100, 80.0, "io")],
    "L_y": [(0, -0.35, "io"), (10, 0.15, ("out", 2)), (40, 1.40, "io"), (52, 1.40, "io"), (76, 3.25, "io"), (100, 3.30, "io")],
    "L_z": [(0, 0.0, "io"), (5, 0.2, ("out", 2)), (10, 0.0, ("in", 2)), (40, 0.0, "io"), (76, 0.2, "io"), (100, 0.15, "io")],
    "L_th": [(0, 0.0, "io"), (10, 0.0, "io"), (40, 58.0, "io"), (76, 76.0, "io"), (100, 78.0, "io")],
}
def death(f): return action(DT, f)
def dead(f): return action(DT, 100)

def clip_params(clip):
    ps = [{"walk": walk, "attack1": attack1, "attack2": attack2, "neutral": neutral, "cast": cast, "gethit": gethit,
           "death": death, "dead": dead}[clip](f) for f in range(101)]
    for p, c in zip(ps, cloth(clip, ps)): p["cloth"] = c
    return ps
