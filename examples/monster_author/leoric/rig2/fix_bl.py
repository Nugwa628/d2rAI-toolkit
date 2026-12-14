# Weights: robe off the clavicle, rigid sleeve/forearm/fist envelopes, smoothing, cloth chain, local cuts, sword seat.
# Leoric tuning; the guards are `fidelity weights` (--envelope, --smooth) and `fidelity grip --seat`.
"""Leoric (#3117) rig fixes on the approved remake mesh.
   blender -b master.remake.blend -P fix_bl.py -- <out.blend> [curl_deg] [knuckle_s] [curl_r]
1 sword: grip axis seated through the fist's finger curl (G0 = wrist tail + 0.7 along the hand: the clips' grip point),
  direction unchanged (thumb rule unchanged: the sword stays rigid on R_Wrist).
2 grip bone: R_weapon_attach moved into the fist (head on the grip axis at G0), direction and bind offset kept.
3 weights: arm and clavicle weights moved off the head graft's collar and off cloth far from the arm, to the chest.
4 left hand: fingers curled into a fist around a grip (a bend about the hand's lateral axis), rigid on L_Wrist."""
import bpy, numpy as np, sys, json, math
import os
from mathutils import Vector, Matrix
a = sys.argv[sys.argv.index("--") + 1:]
OUT = a[0]; CURL = float(a[1]) if len(a) > 1 else 200.0; SK = float(a[2]) if len(a) > 2 else 0.38; CR = float(a[3]) if len(a) > 3 else 0.12
R2 = os.environ["LEORIC_WORK"] + "/rig2/"
ob = bpy.data.objects["body"]; arm = bpy.data.objects["rig"]; Bn = arm.data.bones
lab = np.load(R2 + "islands.npy"); CO = np.array([v.co[:] for v in ob.data.vertices]); N = len(CO)
vg = [g.name for g in ob.vertex_groups]
W = np.zeros((N, len(vg)))
for v in ob.data.vertices:
    for g in v.groups: W[v.index, g.group] = g.weight
J = {n: i for i, n in enumerate(vg)}
W0 = W.copy()
def col(n):
    global W
    if n not in J:
        ob.vertex_groups.new(name=n); J[n] = len(vg); vg.append(n); W = np.hstack([W, np.zeros((N, 1))])   # one new column
    return J[n]
for n in ("chest", "L_Wrist", "R_Wrist", "L_Clavicle", "R_Clavicle", "R_ForeArm", "R_UpperArm"): col(n)

# 1 sword
S = lab == 2; c0 = CO[S].mean(0); u = np.linalg.svd(CO[S] - c0)[2][0]
if abs(((CO[S] - c0) @ u).max()) < abs(((CO[S] - c0) @ u).min()): u = -u
wb = Bn["R_Wrist"]; H0 = np.array((wb.tail_local - wb.head_local).normalized()); G0 = np.array(wb.tail_local) + H0 * 0.7
near = c0 + u * ((G0 - c0) @ u); off = G0 - near
CO[S] += off; print("SWORD offset", off.round(3), "axis", u.round(3), "grip param", round(float((G0 - c0) @ u), 3))

# 2 grip bone into the fist
bpy.context.view_layer.objects.active = arm; bpy.ops.object.mode_set(mode="EDIT")
eb = arm.data.edit_bones["R_weapon_attach"]; vec = eb.tail - eb.head; eb.use_connect = False
eb.head = Vector(G0.tolist()); eb.tail = eb.head + vec
bpy.ops.object.mode_set(mode="OBJECT")
# the export writes bind = matrix_local @ d2r_offset: moving the bone moves the bind with it (the D2R attach point)

# 3 weights
Bj = {b.name: (np.array(b.head_local), np.array(b.tail_local)) for b in Bn}
def segd(P, n):
    h, t = Bj[n]; ab = t - h; s = np.clip((P - h) @ ab / (ab @ ab), 0, 1); return np.linalg.norm(P - h - np.outer(s, ab), axis=1), s
def ramp(x, a, b): return np.clip((x - a) / (b - a), 0, 1)
ch = J["chest"]; moved = {}
def give(mask_w, frm, to):
    j = J[frm]; w = W[:, j] * mask_w; W[:, j] -= w; W[:, to] += w; moved[frm] = moved.get(frm, 0) + float(w.sum())
head = lab == 1; body = lab == 0
for s in "LR":
    for n in (s + "_UpperArm", s + "_ForeArm", s + "_Wrist"):
        if n in J: give(head.astype(float), n, ch)                     # the collar never follows an arm
    d, t = segd(CO, s + "_Clavicle"); give(head * (1 - 0.5 * t), s + "_Clavicle", ch)   # collar: chest near the neck
    # cloth far from an arm bone goes to the chest (left arm is bare bone, right arm is armoured)
    lim = {"L": (0.30, 0.50), "R": (0.95, 1.35)}[s]
    for n in (s + "_UpperArm", s + "_ForeArm"):
        d, _ = segd(CO, n); give(body * ramp(d, *lim), n, ch)
    d, _ = segd(CO, s + "_Clavicle"); give(body * ramp(d, 0.70, 1.00), s + "_Clavicle", ch)
import os
# right sleeve: armour within the sleeve envelope moves rigidly with the upper arm (blend to the clavicle at the cap), so
# raising the sword overhead carries the plates instead of tearing them between arm and chest; kept out of smoothing
ua_h, ua_t = Bj["R_UpperArm"]; ax_ = (ua_t - ua_h) / np.linalg.norm(ua_t - ua_h); Lua = np.linalg.norm(ua_t - ua_h)
x_ = CO - ua_h; s_ = x_ @ ax_; rad_ = np.linalg.norm(x_ - np.outer(s_, ax_), axis=1)
RS = float(os.environ.get("LEO_SLEEVE_R", "0.80")) if "os" in dir() else 0.80
sleeve = body & (s_ > -0.15) & (s_ < Lua + 0.10) & (rad_ < RS) & (CO[:, 0] < -0.45)
wu = ramp(s_, -0.15, 0.30)
for jn in range(W.shape[1]): W[sleeve, jn] = 0
W[sleeve, J["R_UpperArm"]] = wu[sleeve]; W[sleeve, J["R_Clavicle"]] = 1 - wu[sleeve]
# the sleeve's outer plates stand off the arm (inverse skinning opened them): pull plates beyond r0 toward the arm axis
R0 = float(os.environ.get("LEO_SLEEVE_R0", "0.40")); K = float(os.environ.get("LEO_SLEEVE_K", "1.0"))
far_ = sleeve & (rad_ > R0)
if K < 1 and far_.any():
    radial_ = x_ - np.outer(s_, ax_); u_ = radial_ / np.maximum(rad_, 1e-9)[:, None]
    CO[far_] = (ua_h + np.outer(s_, ax_) + u_ * (R0 + (rad_ - R0) * K)[:, None])[far_]
print("SLEEVE pulled in", int(far_.sum()), "r0", R0, "k", K)
print("SLEEVE verts", int(sleeve.sum()))
# right forearm: its armour had been given to R_Wrist (the fist rule reached up the forearm), so it swung with the wrist
# when the sword turned overhead; the forearm envelope follows R_ForeArm, blending to the upper arm at the elbow and to
# the wrist at the cuff; the fist itself (around G0) stays on R_Wrist
fa_h, fa_t = Bj["R_ForeArm"]; fax = (fa_t - fa_h) / np.linalg.norm(fa_t - fa_h); Lfa = np.linalg.norm(fa_t - fa_h)
xf = CO - fa_h; sf = (xf @ fax) / Lfa; rf = np.linalg.norm(xf - np.outer(xf @ fax, fax), axis=1)
fore = body & (sf > -0.15) & (sf < 1.0) & (rf < 0.60) & (np.linalg.norm(CO - G0, axis=1) > 0.40) & ~sleeve
for jn in range(W.shape[1]): W[fore, jn] = 0
wa = ramp(sf, -0.15, 0.15); wc = ramp(sf, 0.75, 1.0)
W[fore, J["R_UpperArm"]] = (1 - wa)[fore]; W[fore, J["R_ForeArm"]] = (wa * (1 - wc))[fore]; W[fore, J["R_Wrist"]] = (wa * wc)[fore]
print("FOREARM verts", int(fore.sum()))
# left forearm (bare bone): its vertices blended forearm, wrist and chest, so the hand turning on the grip wrung it into a
# flat ribbon; it moves rigidly with L_ForeArm, blending to the upper arm at the elbow and halfway to the wrist at the cuff
for n in ("L_ForeArm", "L_UpperArm"): col(n)
la_h, la_t = Bj["L_ForeArm"]; lax = (la_t - la_h) / np.linalg.norm(la_t - la_h); Lla = np.linalg.norm(la_t - la_h)
xl = CO - la_h; sl = (xl @ lax) / Lla; rl = np.linalg.norm(xl - np.outer(xl @ lax, lax), axis=1)
RLF = float(os.environ.get("LEO_LFORE_R", "0.45"))
armw = sum(W0[:, J[n]] for n in ("L_UpperArm", "L_ForeArm", "L_Wrist") if n in J and J[n] < W0.shape[1])
LAW = float(os.environ.get("LEO_LFORE_W", "0.5"))
lfore = body & (sl > -0.10) & (sl < 1.0) & (rl < RLF) & (W[:, J["L_Wrist"]] <= 0.5) & (armw > LAW) if RLF > 0 else np.zeros(N, bool)   # the arm's own vertices, not the robe beside it
for jn in range(W.shape[1]): W[lfore, jn] = 0
wa = ramp(sl, -0.10, 0.10); wc = 0.5 * ramp(sl, 0.85, 1.0)
W[lfore, J["L_UpperArm"]] = (1 - wa)[lfore]; W[lfore, J["L_ForeArm"]] = (wa * (1 - wc))[lfore]; W[lfore, J["L_Wrist"]] = (wa * wc)[lfore]
print("LFOREARM verts", int(lfore.sum()))
# left upper arm (bare bone) the same way, from a third of the way down (the shoulder keeps its smooth blend to the chest)
lu_h, lu_t = Bj["L_UpperArm"]; lux = (lu_t - lu_h) / np.linalg.norm(lu_t - lu_h); Llu = np.linalg.norm(lu_t - lu_h)
xu = CO - lu_h; su = (xu @ lux) / Llu; ru = np.linalg.norm(xu - np.outer(xu @ lux, lux), axis=1)
RLU = float(os.environ.get("LEO_LUA_R", "0"))          # tried 0.40: tore the shoulder (107 edges), off
lua = body & (su > 0.2) & (su < 1.0) & (ru < RLU) & (armw > LAW) & ~lfore if RLU > 0 else np.zeros(N, bool)
for jn in range(W.shape[1]): W[lua, jn] = 0
wsh = ramp(su, 0.2, 0.45); W[lua, J["L_UpperArm"]] = wsh[lua]; W[lua, ch] = (1 - wsh)[lua]
lfore = lfore | lua
print("LUPPERARM verts", int(lua.sum()))
# front tabard: the long centre panel was rigid on the pelvis and thighs and stuck out like a plank when he leaned; it
# goes onto the rig's front cloth chain (C_frontCloth_01-03, keyed by the clips' cloth springs and hung by the solver),
# blended off the leg core so the panel's back does not leave the legs
for n in ("C_frontCloth_01", "C_frontCloth_02", "C_frontCloth_03"): col(n)
legd = np.min([segd(CO, n)[0] for n in ("L_Thigh", "R_Thigh", "L_Calf", "R_Calf")], axis=0)
TX0, TX1 = map(float, os.environ.get("LEO_TAB_X", "0.30,0.85").split(","))
tab = body & (CO[:, 2] < 4.15) & (CO[:, 1] < -0.30) & (CO[:, 0] > TX0) & (CO[:, 0] < TX1)
wt = (ramp(legd, 0.22, 0.38) * ramp(4.15 - CO[:, 2], 0.0, 0.5))[tab]          # full cloth off the legs, below the belt
z = CO[tab, 2]
c1 = ramp(z, 3.3, 3.9); c3 = 1 - ramp(z, 2.5, 3.1); c2 = 1 - c1 - c3
Wt = W[tab] * (1 - wt)[:, None]
Wt[:, J["C_frontCloth_01"]] += wt * c1; Wt[:, J["C_frontCloth_02"]] += wt * c2; Wt[:, J["C_frontCloth_03"]] += wt * c3
W[tab] = Wt
print("TABARD verts", int(tab.sum()), "mean cloth weight %.2f" % float(wt.mean()))
# robe on a calf follows the thigh (the skirt does not bend at the knee); only the leg itself keeps the calf
for s_ in "LR":
    d, _ = segd(CO, s_ + "_Calf"); give(body * ramp(d, 0.40, 0.55), s_ + "_Calf", J[s_ + "_Thigh"])
# Laplacian weight smoothing: neighbours on different bones stretch the faces between them when the bones part
import os
ITER = int(os.environ.get("LEO_SMOOTH", "12")); ALPHA = 0.5
E = np.array([e.vertices[:] for e in ob.data.edges])
rigid = np.zeros(N, bool)
for n in ("R_Wrist", "L_Wrist", "L_Foot", "R_Foot", "L_Ball", "R_Ball", "head", "Helmet", "jaw"):
    if n in J: rigid |= W[:, J[n]] > 0.5
rigid |= lab == 2
rigid |= sleeve | fore | lfore
free = ~rigid
deg = np.bincount(E.ravel(), minlength=N).astype(float); deg[deg == 0] = 1
for it in range(ITER):
    acc = np.zeros_like(W); np.add.at(acc, E[:, 0], W[E[:, 1]]); np.add.at(acc, E[:, 1], W[E[:, 0]])
    Wn = (1 - ALPHA) * W + ALPHA * acc / deg[:, None]
    W[free] = Wn[free]
    # never across islands: edges are within islands already
print("SMOOTH", ITER, "free verts", int(free.sum()))
print("MOVED to chest", {k: round(v, 1) for k, v in moved.items()})

# 4 left hand curl
lw = Bn["L_Wrist"]; h = np.array(lw.head_local); HL = np.array((lw.tail_local - lw.head_local).normalized())
hand = body & (W[:, J["L_Wrist"]] > 0.5)
P = CO[hand]; s = (P - h) @ HL
tipo = P[s > s.max() - 0.3] - h; tipo -= np.outer(tipo @ HL, HL); mid = P[np.abs(s - 0.1) < 0.1] - h; mid -= np.outer(mid @ HL, HL)
c = tipo.mean(0) - mid.mean(0); c -= HL * (c @ HL); c /= np.linalg.norm(c)            # palm side: where the claws already curl
lat = np.cross(HL, c)
ko = P[np.abs(s - SK) < 0.06] - h; ko -= np.outer(ko @ HL, HL); ok = ko.mean(0)            # finger centreline at the knuckles
nk = ok @ c
L = 0.74 - SK                                                                            # finger length past the knuckles
R = CR; C_ = h + HL * SK + ok + c * R                                                    # bend centre (the grip axis in rest)
phi_max = math.radians(CURL)
new = CO.copy(); idx = np.flatnonzero(hand)
for k, i in enumerate(idx):
    if s[k] <= SK: continue
    x = CO[i] - h; lt = x @ lat; n = x @ c - nk
    rho = R - n; phi = (s[k] - SK) / L * phi_max
    new[i] = C_ - c * rho * math.cos(phi) + HL * rho * math.sin(phi) + lat * (lt - ok @ lat)
CO = new
# whole hand rigid on L_Wrist
W[hand] = 0; W[hand, J["L_Wrist"]] = 1
json.dump({"HL": HL.tolist(), "palm": c.tolist(), "lat": lat.tolist(), "C": C_.tolist(), "h": h.tolist(), "u": u.tolist(), "G0": G0.tolist()},
          open(R2 + "hands.json", "w"))
print("LHAND n", hand.sum(), "palm", c.round(3), "lat", lat.round(3), "centre", C_.round(3))

# write back: top 4, drop < 0.01, normalise
for v in ob.data.vertices: v.co = CO[v.index].tolist()
W[W < 0.01] = 0
for i in range(N):
    r = W[i]; o = np.argsort(-r); r[o[4:]] = 0; t = r.sum(); W[i] = r / t if t > 0 else r
for j, n in enumerate(vg):
    g = ob.vertex_groups[n]; g.remove(list(range(N)))
    nz = np.flatnonzero(W[:, j] > 0)
    for i in nz: g.add([int(i)], float(W[i, j]), "REPLACE")
ob.data.update()
# 5 the elbow "beak": a sheet of long sliver faces on the right forearm, below the elbow, that juts out flat (inverse
# skinning from the concept pose stretched the elbow lames); its faces are cut and their loose vertices removed
import bmesh
FA = np.array([list(p.vertices) for p in ob.data.polygons]); C0 = np.array(CO)
EL = np.stack([np.linalg.norm(C0[FA[:, i]] - C0[FA[:, (i + 1) % 3]], axis=1) for i in range(3)], 1).max(1)
domn = np.array(vg)[W0.argmax(1)]
armd = np.isin(domn[FA], ["R_ForeArm", "R_UpperArm", "R_Wrist"]).any(1)
beak = (EL > 0.4) & armd & (C0[FA].mean(1)[:, 2] < 5.55) & (lab[FA[:, 0]] == 0)
bm = bmesh.new(); bm.from_mesh(ob.data); bm.faces.ensure_lookup_table()
bmesh.ops.delete(bm, geom=[bm.faces[i] for i in np.flatnonzero(beak)], context="FACES_ONLY")
loose = [v for v in bm.verts if not v.link_faces]; bmesh.ops.delete(bm, geom=loose, context="VERTS")
bm.faces.ensure_lookup_table(); seen = set(); small = []
for f in bm.faces:
    if f.index in seen: continue
    comp = [f]; seen.add(f.index); k = 0
    while k < len(comp):
        for e in comp[k].edges:
            for g in e.link_faces:
                if g.index not in seen: seen.add(g.index); comp.append(g)
        k += 1
    if len(comp) < 30: small += comp
bmesh.ops.delete(bm, geom=small, context="FACES"); print("SMALL island faces cut", len(small))
bm.to_mesh(ob.data); ob.data.update(); print("BEAK faces cut", int(beak.sum()), "loose verts", len(loose))
arm.data.pose_position = "POSE"
bpy.ops.wm.save_as_mainfile(filepath=OUT)
