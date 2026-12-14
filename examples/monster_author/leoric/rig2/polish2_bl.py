# Re-applies the 8 approved clips from motion.py; left hand solved on the grip; cloth clamp; knees above ground.
# Leoric tuning; re-applying clips becomes `clips reapply` (#565), the off hand `fidelity grip --two-hand` (#563).
# Leoric (#3117) animation polish: hand-designed motion on the rig, keyed on every frame.
#   blender -b in.blend --python polish_bl.py -- <out.blend> <clip> [<clip> ...]
# Each clip is a function of time that returns body parameters (cog, pelvis, torso, head, clavicles), foot plans
# (heel-to-toe roll, planted feet locked to the ground at gameplay speed) and a two-handed grip; one solver turns
# the parameters into bone rotations (leg IK, arm IK onto one grip, cloth springs) and keys them.
import bpy, math, sys
import os
from mathutils import Vector, Matrix, Quaternion, Euler
D = os.environ["LEORIC_WORK"] + "/anim"
sys.path.insert(0, D)
from common_arm import align, EXT
import motion as MO

arm = bpy.data.objects["rig"]; P = arm.pose.bones; Bn = arm.data.bones
def V(*a): return Vector(a)
def upd(): bpy.context.view_layer.update()
def q_euler(e): return Euler([math.radians(x) for x in e], "XYZ").to_quaternion()
def rot_about(pb, p, q):
    pb.matrix = Matrix.Translation(p) @ q.to_matrix().to_4x4() @ Matrix.Translation(-p) @ pb.matrix; upd()
def rot(name, e):
    if any(abs(x) > 1e-6 for x in e): rot_about(P[name], P[name].head.copy(), q_euler(e))
def aim(pb, tgt):
    rot_about(pb, pb.head.copy(), pb.matrix.col[1].xyz.normalized().rotation_difference(tgt))
REACH = [0.0, None]
def ik(up, lo, T, pole):
    a, b = P[up], P[lo]; H = a.head.copy(); l1, l2 = Bn[up].length, Bn[lo].length
    d = T - H
    if d.length / (l1 + l2) > REACH[0]: REACH[0] = d.length / (l1 + l2); REACH[1] = (up, FRAME[0])
    dist = min(d.length, (l1 + l2) * 0.999); u = d.normalized()
    pl = (pole - u * pole.dot(u)).normalized()
    c = math.acos(max(-1, min(1, (l1 * l1 + dist * dist - l2 * l2) / (2 * l1 * dist))))
    K = H + l1 * (u * math.cos(c) + pl * math.sin(c))
    aim(a, (K - H).normalized()); aim(b, (H + u * dist - K).normalized())
def set_world_rot(pb, rest_bone, R):
    cur = (pb.matrix.to_3x3() @ rest_bone.matrix_local.to_3x3().inverted()).to_quaternion()
    rot_about(pb, pb.head.copy(), R.to_quaternion() @ cur.inverted())

# the wrist's roll about the forearm goes into the forearm's own roll (the elbow does not move), so the hand turning on
# the grip does not wring the wrist into a candy-wrapper horn; the wrist keeps its world orientation
TWIST = {}
def untwist(fa, wr, k=float(__import__("os").environ.get("LEO_UNTWIST", "1.0"))):
    if k <= 0: return
    Mw = P[wr].matrix.copy(); Mf = P[fa].matrix.to_3x3()
    Rr = Bn[fa].matrix_local.to_3x3().inverted() @ Bn[wr].matrix_local.to_3x3()
    D = (Mf.inverted() @ Mw.to_3x3() @ Rr.inverted()).to_quaternion()
    T = Quaternion((D.w, 0, D.y, 0)).normalized()                   # twist about the forearm's own y axis
    ang = 2 * math.acos(max(-1, min(1, abs(T.w))))
    TWIST[fa] = max(TWIST.get(fa, 0), math.degrees(ang))
    Tk = Quaternion().slerp(T, k)
    qw = (Mf @ Tk.to_matrix() @ Mf.inverted()).to_quaternion()
    rot_about(P[fa], P[fa].head.copy(), qw); P[wr].matrix = Mw; upd()

# sword and hands (rig2): the sword's measured axis and grip point; the left hand's curled fist (fix_bl.py) closes on the
# same grip below the right fist, its curl axis along the blade and its thumb toward the tip like the right thumb
import json
HJ = json.load(open(os.environ["LEORIC_WORK"] + "/rig2/hands.json"))
D0 = V(*HJ["u"])
wb = Bn["R_Wrist"]; H0 = (wb.tail_local - wb.head_local).normalized(); G0 = V(*HJ["G0"])
lb = Bn["L_Wrist"]; HL = V(*HJ["HL"]); LT = -V(*HJ["lat"]); CL = V(*HJ["C"])          # LT: left thumb side
DL = float(__import__("os").environ.get("LEO_DL", "0.34"))                            # right fist centre -> left curl centre
GRIP = {}
HANG = ["C_frontCloth_01"]; HANG_G = float(__import__('os').environ.get('LEO_HANG', '0.7'))
KNEE_Z = 0.15; KNEES = [0]
CGAIN = {}; CLOTHPEAK = float(__import__('os').environ.get('LEO_CLOTHPEAK', '45'))
CLOTHMAX = float(__import__('os').environ.get('LEO_CLOTHMAX', '35'))
RPDOWN = float(__import__('os').environ.get('LEO_RPDOWN', '0'))
def hands(gp, bd, rpole=V(-1, 0.3, -0.6), lpole=V(1, 0.3, -0.6)):
    sh = P["R_UpperArm"].head
    k = RPDOWN; rpole = V(rpole.x * (1 - k), rpole.y, rpole.z - k)     # tuck the armoured elbow down (bulky sleeve)
    hx = gp - sh; hx = (hx - bd * hx.dot(bd)).normalized()
    R = align(D0, H0, bd, hx).to_matrix()
    ik("R_UpperArm", "R_ForeArm", gp - R @ (G0 - wb.head_local), rpole)
    set_world_rot(P["R_Wrist"], wb, R)
    gp = (P["R_Wrist"].matrix @ wb.matrix_local.inverted()) @ G0                     # the grip where the right fist really is
    gl = gp - bd * DL
    shl = P["L_UpperArm"].head; hl = gl - shl; hl = (hl - bd * hl.dot(bd)).normalized()
    RL = align(LT, HL, bd, hl).to_matrix()
    ik("L_UpperArm", "L_ForeArm", gl - RL @ (CL - lb.head_local), lpole)
    set_world_rot(P["L_Wrist"], lb, RL)
    untwist("L_ForeArm", "L_Wrist")
    # measured: where the left curl centre landed vs the grip axis (reach limits)
    ML = P["L_Wrist"].matrix @ lb.matrix_local.inverted(); cl = ML @ CL
    d = (cl - gp); rad = (d - bd * d.dot(bd)).length
    GRIP[FRAME[0]] = rad + max(0.0, (cl - gl).dot(bd) ** 2) ** 0.5 * 0

SPINE = (("spine_01", .2), ("spine_02", .25), ("spine_03", .25), ("chest", .3))
CLOTH = [n for n in (b.name for b in Bn) if "Cloth" in n or "belt_flap" in n]
order = [b for b in Bn if b.parent is None]; i = 0
while i < len(order): order += list(order[i].children); i += 1
NAMES = [b.name for b in order]

FRAME = [0]
def pose(p):
    for pb in P:
        pb.rotation_mode = "QUATERNION"; pb.rotation_quaternion = (1, 0, 0, 0); pb.location = (0, 0, 0); pb.scale = (1, 1, 1)
    upd()
    c = P["cog"]; c.matrix = Matrix.Translation(p["cog"]) @ c.matrix; upd()
    rot("cog", p["cog_rot"]); rot("pelvis", p["pelvis"])
    for n, w in SPINE: rot(n, [x * w for x in p["torso"]])
    rot("neck_01", [x * .5 for x in p["head"]]); rot("head", [x * .5 for x in p["head"]])
    rot("jaw", p.get("jaw", (0, 0, 0)))
    rot("R_Clavicle", p["clav_r"]); rot("L_Clavicle", p["clav_l"])
    for sd in "RL":
        f = p["foot_" + sd]
        ik(sd + "_Thigh", sd + "_Calf", f["ankle"], f["pole"])
        if (arm.matrix_world @ P[sd + "_Calf"].head).z < KNEE_Z:     # lying down: the knee bent through the floor
            # the leg straightens toward the foot: the knee stays on the line from hip to ankle, both above the ground
            h = P[sd + "_Thigh"].head.copy(); L = (Bn[sd + "_Thigh"].length + Bn[sd + "_Calf"].length)
            kz = (arm.matrix_world @ P[sd + "_Calf"].head).z
            w = min(1.0, (KNEE_Z - kz) / 0.4)             # blended by how far the knee sinks: no pop
            T = f["ankle"].lerp(h + (f["ankle"] - h).normalized() * L, w); T.z = max(T.z, 0.1)
            ik(sd + "_Thigh", sd + "_Calf", T, f["pole"]); KNEES[0] += 1
        set_world_rot(P[sd + "_Foot"], Bn[sd + "_Foot"], f["R"])
        set_world_rot(P[sd + "_Ball"], Bn[sd + "_Ball"], f["Rtoe"])
    M = P["chest"].matrix @ Bn["chest"].matrix_local.inverted()
    gp, bd = p["grip"]; gp, bd = M @ gp, (M.to_3x3() @ bd).normalized()
    if p.get("gw", 0) > 0:                       # blend toward a grip fixed in the world (the sword on the ground)
        w = p["gw"]; gp = gp.lerp(p["grip_w"][0], w); bd = bd.lerp(p["grip_w"][1], w).normalized()
    hands(gp, bd, *p.get("poles", ()))
    # the cloth springs overshoot on a sudden hit or fall (a panel flipped 170 deg in gethit); a soft clamp keeps small
    # swings as they are and bounds each axis at CLOTHMAX
    for n, e in p.get("cloth", {}).items(): rot(n, [CLOTHMAX * math.tanh(x * CGAIN.get(n, 1.0) / CLOTHMAX) for x in e])
    # the front tabard hangs: its chain root is turned part of the way from where the pelvis carries it toward straight
    # down (the springs' swing stays on top), so a forward lean does not lift it into a plank
    # scaled by how upright the torso is: lying dead, "down" would push the panel through the ground
    up = max(0.0, (P["chest"].head - P["spine_01"].head).normalized().z)
    for n in HANG:
        pb = P[n]; d = (pb.tail - pb.head).normalized()
        aim(pb, d.lerp(V(0, 0, -1), HANG_G * up).normalized())
    return {n: (P[n].location.copy(), P[n].rotation_quaternion.copy()) for n in NAMES}

def bake(clip):
    arm.animation_data.action = None
    frames = []; ps = list(MO.clip_params(clip))
    # per clip and cloth bone: a spring whose peak passes CLOTHPEAK is scaled down whole (its shape and timing kept), so a
    # hit does not pin the cloth at the clamp for the whole clip
    CGAIN.clear(); peak = {}
    for p in ps:
        for n, e in p.get("cloth", {}).items(): peak[n] = max(peak.get(n, 0), max(abs(x) for x in e))
    for n, v in peak.items(): CGAIN[n] = min(1.0, CLOTHPEAK / v) if v > 0 else 1.0
    big = {n: round(v) for n, v in peak.items() if v > CLOTHPEAK}
    if big: print("CLOTH gain", clip, big)
    for i, p in enumerate(ps): FRAME[0] = i; frames.append(pose(p))
    act = bpy.data.actions.get(clip)
    if act: bpy.data.actions.remove(act)
    act = bpy.data.actions.new(clip); act.use_fake_user = True; arm.animation_data.action = act
    if act.slots: arm.animation_data.action_slot = act.slots[0]
    prev = {}
    for f, vals in enumerate(frames):
        for n, (loc, q) in vals.items():
            if n in prev and q.dot(prev[n]) < 0: q = -q
            prev[n] = q; pb = P[n]
            pb.location = loc; pb.rotation_quaternion = q
            pb.keyframe_insert("location", frame=f); pb.keyframe_insert("rotation_quaternion", frame=f)
    for fc in act.fcurves:
        for k in fc.keyframe_points: k.interpolation = "LINEAR"
    print("KNEES lifted", clip, KNEES[0]); KNEES[0] = 0
    print("BAKED %s reach %.3f" % (clip, REACH[0]), REACH[1], "left-grip miss max %.3f at %s" % max((v, k) for k, v in GRIP.items())); REACH[0] = 0; GRIP.clear()

argv = sys.argv[sys.argv.index("--") + 1:]
MO.init(Bn)
for clip in argv[1:]: bake(clip)
print("TWIST max deg", {k: round(v, 1) for k, v in TWIST.items()})
bpy.ops.wm.save_as_mainfile(filepath=argv[0])
