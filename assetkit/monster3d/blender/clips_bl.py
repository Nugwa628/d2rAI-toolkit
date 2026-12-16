"""Blender side of the parametric clip library (assetkit.monster3d.clips): one action per clip of the monster config.

  blender -b master.blend -noaudio --python clips_bl.py -- clips <monster.json> <classification.json> [--report r.json] [--landmarks landmarks.json] [--native <donor>=<src.npz> ...]
  blender -b master.blend -noaudio --python clips_bl.py -- bind <bind.npz>
  blender -b master.blend -noaudio --python clips_bl.py -- sheet <monster.json> <out dir> [view yaw degrees] [size px]
  blender -b old.blend -noaudio --python clips_bl.py -- dump <src.npz> [--actions a,b]
  blender -b new.blend -noaudio --python clips_bl.py -- reapply <src.npz> --save <out.blend> [--actions a,b] [--delta]

clips   makes (and saves into the master) an action per clip name in "modes" (and "aliases" values), from
        blender/clip_templates.json on the skeleton the rig fit classified (rigfit.py classification.json, schema 1).
        Poses are keyed at fractions of the clip (action frames 0..100); the export and the classic render stretch the
        action to the mode's length, so the attack's contact key sits at event frame / frames and a cast's release key
        likewise (a key moved into the 0.2..0.9 window is printed and in --report "moved_events"). An optional "style": {"weight", "speed", "aggression"} (default 1) in the monster config scales
        the clips; there is no per-monster code. The death fall is grounded: the root is lowered until the posed mesh
        touches z = 0 (the master's LOD0 meshes); `author hd` moves that root translation onto the root's children,
        as the game ignores the root's own (knowledge/hd-graphics.md E1).
        With --native (a `reapply donor` source), a mode with "from" plays the donor's own clip instead: retargeted, the
        donor's second rig (rig_ignore, native.skip) left out, native.posture {role: w} keeping the monster's carriage,
        "span" and "from_event" timing it (clips.native_plan). "secondary": {"chains": [role_side, ...]} then adds spring
        follow-through and a travelling wave to those chains in every clip (key_secondary; settings per role in
        clip_templates.json "secondary").
        native.bind_lock [bone, ...]: in native clips each listed bone (a weapon modelled at rest in the fist) stays at its
        bind and its parent (the hand) turns so the bone keeps the donor's world pose. native.ground [clip, ...]: those
        clips are lifted frame by frame so the posed mesh (all but its lowest GROUND_PCT percent) stays on z = 0, keyed on
        the root's direct children (the game ignores the root's translation, knowledge/hd-graphics.md E1): a bulkier
        master's native death no longer sinks into the floor.
dump    writes the master's actions as a reapply source; reapply keys them onto this master's own bind
        (assetkit/monster3d/reapply.py: world-space motion per bone, the target's bone lengths, every whole and keyed frame).
sheet   renders every mode's frames (3/4 view, frame i at i / frames of the action like the classic render) into
        <out>/<MODE>_<i>.png; `python -m assetkit.monster3d clipsheet` joins them with the event frames boxed.
"""
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from assetkit.monster3d import clips, motion, reapply  # noqa: E402

C = Matrix(((1, 0, 0, 0), (0, 0, -1, 0), (0, 1, 0, 0), (0, 0, 0, 1)))   # D2R -> Blender, as author_bl.py
CI = C.inverted()
AX = {"x": Vector((1, 0, 0)), "y": Vector((0, 1, 0)), "z": Vector((0, 0, 1))}


def args():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if not a:
        raise SystemExit(__doc__)
    return a


def rig_object():
    ob = bpy.data.objects.get("rig")
    if ob is None or ob.type != "ARMATURE":
        raise SystemExit("the master has no armature named 'rig'")
    return ob


def body_meshes():
    col = bpy.data.collections.get("LOD0")
    objs = [o for o in (col.all_objects if col else bpy.data.objects) if o.type == "MESH"]
    return objs


def lowest(meshes):
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    z = 1e9
    for ob in meshes:
        ev = ob.evaluated_get(dg)
        me = ev.to_mesh()
        z = min(z, min((ev.matrix_world @ v.co).z for v in me.vertices))
        ev.to_mesh_clear()
    return z


def apply(rig, pose):
    """Rotations about rest axes of the rig: the bone's own frame turns M^-1 q M (M = the bone's rest rotation)."""
    for pb in rig.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.location = (0, 0, 0)
    for n, spec in pose.items():
        pb = rig.pose.bones[n]
        M = rig.data.bones[n].matrix_local.to_3x3()
        q = Quaternion()
        for ax, deg in spec.get("rot", []):
            q = Quaternion(AX[ax], math.radians(deg)) @ q
        pb.rotation_quaternion = (M.inverted() @ q.to_matrix() @ M).to_quaternion()
        if "loc" in spec:
            pb.location = M.inverted() @ Vector(spec["loc"])


def key_pose(rig, t, pose, ground, meshes, cog):
    apply(rig, pose)
    if ground:
        dz = -lowest(meshes)
        pose = clips.merge(pose, {b: {"rot": [], "loc": (0, 0, dz)} for b in cog})
        apply(rig, pose)
    for pb in rig.pose.bones:
        pb.keyframe_insert("rotation_quaternion", frame=t * 100, group=pb.name)
        pb.keyframe_insert("location", frame=t * 100, group=pb.name)


GROUND_PCT = 0.3     # percent of the posed mesh's lowest vertices native.ground lets under the floor (stray tips)


def _frames(act):
    return sorted({round(kp.co[0], 4) for fc in act.fcurves for kp in fc.keyframe_points})


def _at(f):
    fi = math.floor(f)
    bpy.context.scene.frame_set(fi, subframe=f - fi)


def bind_lock(rig, act, bones):
    """native.bind_lock (module docstring): every keyed frame, each bone back to its bind and its parent turned
    (reapply.lock_at_bind) so the bone keeps its world orientation. Every frame is read before any key is written: a
    bone without a key of its own on a frame would otherwise read the keys just written (see ground_native)."""
    use_action(rig, act)
    frames, prev = _frames(act), {}
    seen = []
    for f in frames:
        _at(f)
        seen.append({n: (np.array(rig.pose.bones[n].parent.matrix), np.array(rig.pose.bones[n].matrix)) for n in bones})
    for f, mats in zip(frames, seen):
        _at(f)
        for n in bones:
            pb = rig.pose.bones[n]
            par = pb.parent
            rel = np.array(par.bone.matrix_local.inverted() @ pb.bone.matrix_local)
            M = reapply.lock_at_bind(*mats[n], rel)
            pb.rotation_quaternion, pb.location, pb.scale = (1, 0, 0, 0), (0, 0, 0), (1, 1, 1)
            s0 = par.scale.copy()
            par.matrix = Matrix(M.tolist())
            par.scale = s0
            bpy.context.view_layer.update()
            q = par.rotation_quaternion.copy()
            if n in prev and q.dot(prev[n]) < 0:      # one hemisphere: no flip between keys
                q.negate()
                par.rotation_quaternion = q
            prev[n] = q
            for b in (par, pb):
                b.keyframe_insert("rotation_quaternion", frame=f, group=b.name)
                b.keyframe_insert("location", frame=f, group=b.name)


def ground_native(rig, act, meshes):
    """native.ground (module docstring); returns the largest lift. Two passes: every frame's lowest point and root-child
    matrices are read before any key is written. Frames are the union of all keys (secondary keys its chains every 1/25 s);
    a root child without its own key there would read the lift just keyed on its neighbours and stack another on it."""
    use_action(rig, act)
    frames, lows, seen = _frames(act), [], []
    kids = [pb for pb in rig.pose.bones if pb.parent and pb.parent.parent is None]
    for f in frames:
        _at(f)
        bpy.context.view_layer.update()
        dg = bpy.context.evaluated_depsgraph_get()
        z = []
        for ob in meshes:
            ev = ob.evaluated_get(dg)
            me = ev.to_mesh()
            z += [(ev.matrix_world @ v.co).z for v in me.vertices]
            ev.to_mesh_clear()
        lows.append(float(np.percentile(z, GROUND_PCT)))
        seen.append([(pb.matrix.copy(), pb.scale.copy()) for pb in kids])
    lift = clips.ground_lift(lows)
    up = rig.matrix_world.inverted().to_3x3() @ Vector((0, 0, 1))      # world z in the rig's pose space
    for f, dz, mats in zip(frames, lift, seen):
        _at(f)
        for pb, (m, s0) in zip(kids, mats):
            pb.matrix = Matrix.Translation(up * dz) @ m
            pb.scale = s0
            pb.keyframe_insert("location", frame=f, group=pb.name)
        bpy.context.view_layer.update()
    return max(lift, default=0.0)


def describe_rig(rig, cls, present=None):
    parents = {b.name: (b.parent.name if b.parent else None) for b in rig.data.bones}
    heads = {b.name: tuple(rig.matrix_world @ b.head_local) for b in rig.data.bones}
    return clips.describe(cls, parents, heads, present)


def cmd_clips(a):
    mc = json.loads(Path(a[0]).read_text(encoding="utf-8"))
    cls = json.loads(Path(a[1]).read_text(encoding="utf-8"))
    T = clips.load_templates()
    rig = rig_object()
    present = json.loads(Path(a[a.index("--landmarks") + 1]).read_text(encoding="utf-8"))["chains"] if "--landmarks" in a else None
    desc = describe_rig(rig, cls, present)
    meshes = body_meshes()
    names = sorted({m["clip"] for m in clips.hd_modes(mc).values()} | set(mc.get("aliases", {}).values()))
    for old in list(bpy.data.actions):
        bpy.data.actions.remove(old)
    rig.animation_data_create()
    report = {"posture": desc["posture"], "gait": desc["gait"], "limbs": [(l["role"], l["side"]) for l in desc["limbs"]],
              "moved_events": [], "clips": {}}
    plan = clips.native_plan(mc) if "--native" in a else {}
    srcs, mapped, hashes = {}, {}, {}
    report["spec_sha256"] = motion.sha(Path(a[0]))
    holds = {m["clip"] for mode, m in clips.hd_modes(mc).items() if mode == "DD"}

    def record(name, selector, donor, source, targets):
        if donor not in mapped:  # old caches and arbitrary action dumps are usable for study only
            return
        paths = {rig.pose.bones[b].path_from_id(p) for b in mapped[donor].intersection(targets)
                 for p in ("rotation_quaternion", "location", "scale")}
        keys = motion.curves(bpy.data.actions[name], paths, name in holds)
        transfers = report["clips"][name].setdefault("transfers", {})
        # A role override replaces its predecessor even if the new curve happens to match.
        for previous in transfers.values():
            previous["curves"] = {k: v for k, v in previous["curves"].items() if k.rsplit("[", 1)[0] not in paths}
        transfers[selector] = {
            "donor": donor, "source": source, "sha256": hashes[donor], "curves": keys}

    for i, x in enumerate(a):                     # --native <donor>=<src.npz>, once per donor
        if x == "--native":
            d, _, path = a[i + 1].partition("=")
            srcs[d] = reapply.load_source(path)
            with np.load(path) as cache:
                if "donor" in cache and str(cache["donor"]) == d and "mapped" in cache:
                    mapped[d] = set(cache["mapped"])
                    hashes[d] = motion.sha(Path(path))
    missing = sorted({p["donor"] for p in plan.values()} - set(srcs))
    if missing:
        raise SystemExit("clips: no --native source for donor %s" % ", ".join(missing))
    if plan:
        from assetkit.monster3d import rigfit
        bones, offs = d2r_bones(rig)
        ignore = {w.lower() for w in mc.get("rig_ignore", ())} | {w.lower() for w in mc.get("native", {}).get("skip", ())}
        skip = {b.name for b in bones if set(rigfit.words(b.name)) & ignore}
        posture = {}
        for c in cls["chains"]:
            for key in (c["role"], "%s_%s" % (c["role"], c["side"])):
                if key in mc.get("native", {}).get("posture", {}):
                    posture.update({b: float(mc["native"]["posture"][key]) for b in c["bones"]})
        report["native"] = {"skip": len(skip), "posture": len(posture)}
    for name in names:
        if name in plan:
            key_native(rig, bones, offs, srcs[plan[name]["donor"]], name, plan[name], skip, posture)
            report["clips"][name] = {"kind": clips.clip_kind(T, name), "native": plan[name]}
            record(name, "body", plan[name]["donor"], plan[name]["from"], {b.name for b in bones} - skip)
            print("clip", name, "native", plan[name], flush=True)
            continue
        keys = clips.clip_keys(T, desc, name, clips.hd_modes(mc), mc.get("style"), report["moved_events"])
        act = bpy.data.actions.new(name)
        act.use_fake_user = True
        rig.animation_data.action = act
        for t, pose, ground in keys:
            key_pose(rig, t, pose, ground, meshes, desc["cog"])
        loop = bool(T["clips"][clips.clip_kind(T, name) or "neutral"].get("loop"))
        for fc in act.fcurves:
            pts = fc.keyframe_points
            for kp in pts:
                kp.interpolation = "BEZIER"
            if loop:      # explicit matched tangents: no ease at the seam (the outer end handles matter only under a Cycles modifier)
                ts, vs = [kp.co[0] for kp in pts], [kp.co[1] for kp in pts]
                for i, (kp, m) in enumerate(zip(pts, clips.loop_slopes(ts, vs))):
                    kp.handle_left_type = kp.handle_right_type = "FREE"
                    dl = (ts[i] - ts[i - 1]) / 3 if i else (ts[1] - ts[0]) / 3
                    dr = (ts[i + 1] - ts[i]) / 3 if i < len(pts) - 1 else dl
                    kp.handle_left = (ts[i] - dl, vs[i] - m * dl)
                    kp.handle_right = (ts[i] + dr, vs[i] + m * dr)
        act.frame_range = (0, 100)
        act.use_frame_range = True
        report["clips"][name] = {"kind": clips.clip_kind(T, name), "keys": [round(k[0], 4) for k in keys]}
        print("clip", name, report["clips"][name], flush=True)
    native = mc.get("native", {})
    lock = native.get("bind_lock", [])
    bad = [b for b in lock if b not in rig.data.bones or not rig.data.bones[b].parent]
    if bad:
        raise SystemExit("clips: native.bind_lock: %s not a bone with a parent" % ", ".join(bad))
    for name in (n for n in names if n in plan and lock):
        bind_lock(rig, bpy.data.actions[name], lock)
        print("bind_lock", name, lock, flush=True)
    role_donors = native.get("chains", {})
    unknown = sorted(set(native.get("chain_clips", {})) - set(role_donors))
    if unknown:
        raise SystemExit("clips: native.chain_clips selectors must also be in native.chains: %s" % ", ".join(unknown))
    if role_donors:
        missing = sorted(set(role_donors.values()) - set(srcs))
        if missing:
            raise SystemExit("clips: no --native source for chain donor %s" % ", ".join(missing))
        if not plan:
            bones, offs = d2r_bones(rig)
        for role, donor in role_donors.items():
            cb = {b for c in cls["chains"] if role in (c["role"], "%s_%s" % (c["role"], c["side"])) for b in c["bones"]
                  if b in rig.data.bones}
            if not cb:
                raise SystemExit("clips: native.chains names role %s, which the rig has no chain of" % role)
            src = srcs[donor]
            source_clips = src[3]
            for name in names:
                loop = bool(T["clips"][clips.clip_kind(T, name) or "neutral"].get("loop"))
                d = clips.chain_donor_for_role(mc, role, name, source_clips)
                key_chain_donor(rig, bones, offs, src, d, bpy.data.actions[name], cb, clips.clip_length(mc, name), loop,
                                clips.calm_at(clips.calm(mc, name)[0], 0.0), clips.chain_rest_pull(mc, name),
                                orientation=clips.native_orientation(mc))
                record(name, role, donor, d, cb)
                print("chains", role, name, "<-", donor, d, flush=True)
        report["native_chains"] = role_donors
    for n in report["moved_events"]:
        print("EVENT MOVED clip %(clip)s: frame %(frame)d of %(frames)d is t=%(wanted)s, key placed at %(key)s" % n, flush=True)
    if mc.get("secondary", {}).get("chains"):
        chains = secondary_chains(rig, cls, mc["secondary"], T,
                                  set(mc.get("rig_ignore", ())) | set(mc.get("native", {}).get("skip", ())))
        mods = [(md, md.show_viewport) for o in bpy.data.objects if o.type == "MESH" for md in o.modifiers]
        for md, _ in mods:                       # the springs read bones only: no mesh evaluation per step
            md.show_viewport = False
        rig.data.pose_position = "POSE"
        for name in names:
            act = bpy.data.actions[name]
            use_action(rig, act)
            length = clips.clip_length(mc, name)
            loop = bool(T["clips"][clips.clip_kind(T, name) or "neutral"].get("loop"))
            key_secondary(rig, act, chains, length, loop, mc["secondary"], clips.calm(mc, name)[1], mc.get("aliases"))
            print("secondary", name, "%.2fs" % length, "loop" if loop else "", [c["name"] for c in chains], flush=True)
        for md, v in mods:
            md.show_viewport = v
        report["secondary"] = [c["name"] for c in chains]
    ground = mc.get("native", {}).get("ground", [])
    if set(ground) - set(names):
        raise SystemExit("clips: native.ground: no clip %s" % ", ".join(sorted(set(ground) - set(names))))
    if ground:
        rig.data.pose_position = "POSE"
        report["grounded"] = {n: round(ground_native(rig, bpy.data.actions[n], meshes), 4) for n in ground}
        print("grounded", report["grounded"], flush=True)
    for mode, m in mc["modes"].items():          # every event frame lies inside its clip
        for f in m.get("events", {}):
            clips.event_check(int(f), int(m["frames"]), m["clip"])
    for name, entry in report["clips"].items():
        # Grounding and secondary motion layer over the keyed channels. Fingerprint the fitted result.
        final = motion.curves(bpy.data.actions[name], hold=name in holds)
        for transfer in entry.get("transfers", {}).values():
            transfer["curves"] = {k: final[k] for k in transfer["curves"] if k in final}
    rig.animation_data.action = bpy.data.actions[names[0]]
    bpy.ops.wm.save_mainfile()
    if "--report" in a:
        Path(a[a.index("--report") + 1]).write_text(json.dumps(report, indent=1))
    print("CLIPS done", desc["posture"], desc["gait"], [n for n in names])


def cmd_sheet(a):
    import mathutils
    M = json.loads(Path(a[0]).read_text(encoding="utf-8"))
    out = Path(a[1]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    yaw = math.radians(float(a[2]) if len(a) > 2 else 45)
    sc, rig = bpy.context.scene, rig_object()
    vis = set(body_meshes())
    for o in sc.objects:
        o.hide_render = o.type == "MESH" and o not in vis
    sc.render.engine = "BLENDER_WORKBENCH"
    sh = sc.display.shading
    sh.light = "STUDIO"
    sh.color_type = "SINGLE"
    sh.single_color = (0.55, 0.52, 0.5)
    sh.show_cavity = True
    sc.render.resolution_x = sc.render.resolution_y = int(a[3]) if len(a) > 3 else 300
    sc.world = sc.world or bpy.data.worlds.new("w")
    sc.world.color = (0.12, 0.12, 0.13)
    hs = [rig.matrix_world @ b.head_local for b in rig.data.bones]
    lo, hi = [min(v[i] for v in hs) for i in range(3)], [max(v[i] for v in hs) for i in range(3)]
    h = max(hi[i] - lo[i] for i in range(3))
    mid = mathutils.Vector([(lo[i] + hi[i]) / 2 for i in range(3)])
    cam = bpy.data.objects.new("acam", bpy.data.cameras.new("acam"))
    sc.collection.objects.link(cam)
    sc.camera = cam
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = 1.9 * h
    d = mathutils.Vector((-math.sin(yaw), math.cos(yaw), -0.35)).normalized()
    cam.location = mid - 4 * h * d
    cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    cam.data.clip_end = 20 * h
    for mode, m in M["modes"].items():
        act = bpy.data.actions[m["clip"]]
        rig.animation_data.action = act
        f0, f1 = act.frame_range
        nf = int(m["frames"])
        for i in range(nf):
            fr = f0 + (f1 - f0) * (i / nf if nf > 1 else 0.0)
            fi = math.floor(fr)
            sc.frame_set(fi, subframe=fr - fi)
            sc.render.filepath = str(out / ("%s_%02d.png" % (mode, i)))
            bpy.ops.render.render(write_still=True)
    print("SHEET done")


def d2r_bones(rig):
    """Bones in d2r_index order with their bind offsets (author_bl.py `rig`)."""
    bones = sorted(rig.data.bones, key=lambda b: b["d2r_index"])
    return bones, [Matrix([list(r) for r in np.array(b["d2r_offset"]).reshape(4, 4)]) for b in bones]


def pick_actions(a):
    want = a[a.index("--actions") + 1].split(",") if "--actions" in a else None
    acts = [x for x in bpy.data.actions if want is None or x.name in want]
    if want and set(want) - {x.name for x in acts}:
        raise SystemExit("no action %s" % ",".join(sorted(set(want) - {x.name for x in acts})))
    return acts


def use_action(rig, act):
    for pb in rig.pose.bones:                           # a channel this action does not key keeps the last action's value
        pb.location, pb.scale = (0, 0, 0), (1, 1, 1)
        pb.rotation_quaternion, pb.rotation_euler = (1, 0, 0, 0), (0, 0, 0)
    rig.animation_data_create()
    rig.animation_data.action = act
    if hasattr(act, "slots") and act.slots:            # Blender 4.4+: an action animates nothing until its slot is set
        rig.animation_data.action_slot = act.slots[0]


def cmd_bind(a):
    """names, parent and the bind world matrices (D2R space, like export's bind.npz) for `reapply chains --onto`."""
    rig = rig_object()
    bones, offs = d2r_bones(rig)
    names = [b.name for b in bones]
    np.savez(a[0], names=np.array(names), parent=np.array([names.index(b.parent.name) if b.parent else -1 for b in bones]),
             world=np.array([np.array(CI @ b.matrix_local @ o) for b, o in zip(bones, offs)]))
    print("BIND", len(names), "bones ->", a[0])


def cmd_dump(a):
    rig = rig_object()
    rig.data.pose_position = "POSE"
    bones, offs = d2r_bones(rig)
    names = [b.name for b in bones]
    parent = [names.index(b.parent.name) if b.parent else -1 for b in bones]
    bind = [np.array(CI @ b.matrix_local @ o) for b, o in zip(bones, offs)]
    out = {}
    sc = bpy.context.scene
    for act in pick_actions(a):
        use_action(rig, act)
        f0, f1 = (float(x) for x in act.frame_range)
        fr = [f0 + i for i in range(int(math.floor(f1 - f0 + 1e-6)) + 1)]   # whole frames from the range's start
        keyed = {k.co[0] for fc in act.fcurves for k in fc.keyframe_points if f0 - 1e-6 <= k.co[0] <= f1 + 1e-6}
        fr = reapply.merge_frames(fr + [f1], keyed)                         # and every key between, fractional ones too
        sfc = [fc for fc in act.fcurves if fc.data_path.endswith(".scale")]
        S = None
        if sfc:                         # the scale channels apart, then the worlds with scale muted at 1
            S = []
            for f in fr:
                sc.frame_set(int(math.floor(f)), subframe=f - math.floor(f))
                S.append([list(rig.pose.bones[b.name].scale) for b in bones])
            for fc in sfc:
                fc.mute = True
            for pb in rig.pose.bones:
                pb.scale = (1, 1, 1)
        W = []
        for f in fr:
            sc.frame_set(int(math.floor(f)), subframe=f - math.floor(f))
            W.append([np.array(CI @ rig.pose.bones[b.name].matrix @ o) for b, o in zip(bones, offs)])
        for fc in sfc:
            fc.mute = False
        out[act.name] = (fr, W, S)
        print("dump", act.name, len(fr), "frames", flush=True)
    reapply.save_source(a[0], names, parent, bind, out)


def put_keys(act, pb, prop, frames, vals):
    """Key pb.<prop> at every frame as given. keyframe_insert merges keys closer than 0.01 frame, which would move a
    fractional source key; so one insert makes the curves (and the action's slot), then the points are written."""
    setattr(pb, prop, vals[0])
    pb.keyframe_insert(prop, frame=float(frames[0]))
    path = pb.path_from_id(prop)
    for i in range(len(vals[0])):
        fc = act.fcurves.find(path, index=i)
        kp = fc.keyframe_points
        kp.clear()
        kp.add(len(frames))
        for k, f, v in zip(kp, frames, vals):
            k.co = (float(f), float(v[i]))
            k.interpolation = "BEZIER"
            k.handle_left_type = k.handle_right_type = "AUTO_CLAMPED"
        kp.handles_recalc()                     # not fc.update(): that merges keys closer than 0.01 frame too


def retarget(rig, bones, offs, src, name, skip=(), *, orientation="donor"):
    """The source clip `name` keyed in this rig's terms, per source frame: {bone: (quats, locs, scales)} and the frames.
    World-space motion per bone (reapply.retarget); bones in `skip` are left out (they stay at the rig's rest)."""
    names = [b.name for b in bones]
    parent = [names.index(b.parent.name) if b.parent else -1 for b in bones]
    bind = [np.array(CI @ b.matrix_local @ o) for b, o in zip(bones, offs)]
    s_names, s_parent, s_bind, s_clips = src
    if name not in s_clips:
        raise SystemExit("the source has no clip %s" % name)
    fr, SW, SS = s_clips[name]
    TW = reapply.retarget(s_names, s_parent, s_bind, SW, names, parent, bind, orientation=orientation,
                          active=set(names) - set(skip))
    LS = reapply.local_scale(s_names, SS, names) if SS is not None else np.ones((len(fr), len(names), 3))
    Q = {b.name: [] for b in bones}
    L = {b.name: [] for b in bones}
    S = {b.name: [] for b in bones}
    for f in range(len(fr)):
        P = {}                      # armature-space pose matrices (scale at 1), parents first
        for i in reapply.topo(parent):
            b = bones[i]
            P[i] = C @ Matrix(TW[f][i].tolist()) @ offs[i].inverted()
            base = b.matrix_local if parent[i] < 0 else (
                P[parent[i]] @ bones[parent[i]].matrix_local.inverted() @ b.matrix_local)
            basis = base.inverted() @ P[i]
            Q[b.name].append(list(basis.to_quaternion()))
            L[b.name].append(list(basis.to_translation()))
            S[b.name].append(list(LS[f][i]))
    out = {}
    for b in bones:
        if b.name not in skip:
            out[b.name] = (reapply.hemisphere(Q[b.name]), L[b.name], S[b.name])
    return list(fr), out


def key_channels(act, rig, frames, chans):
    for n, (qs, ls, ss) in chans.items():
        pb = rig.pose.bones[n]
        pb.rotation_mode = "QUATERNION"
        channels = [("rotation_quaternion", qs), ("location", ls)]
        if any(max(abs(v - 1.0) for v in sc) > 1e-4 for sc in ss):         # scale keys only where the clip scales
            channels.append(("scale", ss))
        for prop, vals in channels:
            put_keys(act, pb, prop, frames, vals)
        pb.scale = (1, 1, 1)


def cmd_reapply(a):
    rig = rig_object()
    rig.data.pose_position = "POSE"
    bones, offs = d2r_bones(rig)
    src = reapply.load_source(a[0])
    with np.load(a[0]) as cache:
        orientation = "donor" if "donor" in cache else "rebind"
    if "--delta" in a:
        orientation = "delta"
    want = a[a.index("--actions") + 1].split(",") if "--actions" in a else sorted(src[3])
    missing = [b.name for b in bones if b.name not in src[0]]
    if missing:
        print("bones the source lacks (kept at bind):", ", ".join(missing))
    for name in want:
        fr, chans = retarget(rig, bones, offs, src, name, orientation=orientation)
        old = bpy.data.actions.get(name)
        if old is not None:
            bpy.data.actions.remove(old)
        act = bpy.data.actions.new(name)
        act.use_fake_user = True
        use_action(rig, act)
        key_channels(act, rig, fr, chans)
        act.frame_range = (float(fr[0]), float(fr[-1]))
        act.use_frame_range = True
        print("REAPPLY", name, len(fr), "frames", flush=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(Path(a[a.index("--save") + 1]).resolve()))
    print("REAPPLY done")


# --- native clips and secondary motion (clips --native / --secondary) --------------------------------------------------

def _lerp_frames(fr, vals, s, quat=False):
    """vals sampled at source frames fr, read at source frame s (nlerp for quaternions, one hemisphere already)."""
    if len(fr) < 2:
        return list(vals[0])
    j = max(0, min(len(fr) - 2, int(np.searchsorted(fr, s, side="right")) - 1))
    w = 0.0 if fr[j + 1] == fr[j] else min(max((s - fr[j]) / (fr[j + 1] - fr[j]), 0.0), 1.0)
    v = [(1 - w) * x + w * y for x, y in zip(vals[j], vals[j + 1])]
    if quat:
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        v = [x / n for x in v]
    return v


def key_native(rig, bones, offs, src, name, plan, skip, posture):
    """Action `name` (frames 0..100) from the donor's clip plan["from"]: retargeted, the span and contact anchor of
    clips.warp, and each bone in `posture` ({bone: w}) turned only w of the way from its rest (a donor that stoops
    keeps the monster's own carriage)."""
    fr, chans = retarget(rig, bones, offs, src, plan["from"], skip, orientation=plan.get("orientation", "donor"))
    fr = np.array(fr, float)
    span = plan["span"]
    if plan.get("fit"):
        span = clips.fit_span(span, plan["anchor"], (fr[-1] - fr[0]) / 25.0, *plan["fit"])
        if span != plan["span"]:
            print("clips: %s plays %s [%.3f, %.3f] of the native clip (no faster than %.2fx)"
                  % (name, plan["from"], span[0], span[1], plan["fit"][1]))
    n = max(31, int(round((span[1] - span[0]) * (len(fr) - 1) * 2)) + 1)
    us = [j / (n - 1) for j in range(n)]
    sf = [fr[0] + clips.warp(u, span, plan["anchor"]) * (fr[-1] - fr[0]) for u in us]
    out = {}
    for b, (qs, ls, ss) in chans.items():
        Q = [_lerp_frames(fr, qs, s, True) for s in sf]
        w = posture.get(b)
        if w is not None:
            Q = [list(Quaternion().slerp(Quaternion(q), w)) for q in Q]
        out[b] = (reapply.hemisphere(Q), [_lerp_frames(fr, ls, s) for s in sf], [_lerp_frames(fr, ss, s) for s in sf])
    old = bpy.data.actions.get(name)
    if old is not None:
        bpy.data.actions.remove(old)
    act = bpy.data.actions.new(name)
    act.use_fake_user = True
    use_action(rig, act)
    key_channels(act, rig, [u * 100 for u in us], out)
    act.frame_range = (0, 100)
    act.use_frame_range = True
    return act


def key_chain_donor(rig, bones, offs, src, dclip, act, chain_bones, length, loop, scale=1.0, pose=1.0,
                    *, orientation="donor"):
    """Re-key `chain_bones` of action `act` from donor clip `dclip`, retargeted: a loop plays
    whole donor cycles (the seam meets), a one-shot the donor clip no faster than clips.MAX_RATE around its middle
    (clips.fit_span). `scale` < 1 shrinks the motion about its own mean pose (an idle keeps the posture, not the
    beat). `pose` < 1 turns that mean pose part of the way back to the rest pose (clips.chain_rest_pull), the motion about it
    kept. The rest of the action is kept."""
    fr, chans = retarget(rig, bones, offs, src, dclip, {b.name for b in bones} - set(chain_bones),
                         orientation=orientation)
    fr = np.array(fr, float)
    dur = (fr[-1] - fr[0]) / 25.0
    n = max(31, int(round(length * 25 * 2)) + 1)
    us = [j / (n - 1) for j in range(n)]
    if loop:
        cyc = max(1, round(length / dur)) if dur > 0 else 1
        sf = [fr[0] + ((u * cyc) % 1.0 if u < 1 else 1.0) * (fr[-1] - fr[0]) for u in us]
    else:
        span = clips.fit_span([0.0, 1.0], None, dur, length)
        sf = [fr[0] + clips.warp(u, span) * (fr[-1] - fr[0]) for u in us]
    out = {b: (reapply.hemisphere([_lerp_frames(fr, qs, x, True) for x in sf]), [_lerp_frames(fr, ls, x) for x in sf],
               [_lerp_frames(fr, ss, x) for x in sf]) for b, (qs, ls, ss) in chans.items()}
    if scale < 1.0:
        for b, (qs, ls, ss) in out.items():
            mq = Quaternion(np.mean(np.array(qs, float), 0)).normalized()
            ml, ms = np.mean(np.array(ls, float), 0), np.mean(np.array(ss, float), 0)
            out[b] = ([list(mq.slerp(Quaternion(q), scale)) for q in qs], [list(ml + (np.array(x) - ml) * scale) for x in ls],
                      [list(ms + (np.array(x) - ms) * scale) for x in ss])
    if pose < 1.0:
        for b, (qs, ls, ss) in out.items():
            mq = Quaternion(np.mean(np.array(qs, float), 0)).normalized()
            back = Quaternion().slerp(mq, pose) @ mq.inverted()
            out[b] = ([list(back @ Quaternion(q)) for q in qs], ls, ss)
    paths = {rig.pose.bones[b].path_from_id(p) for b in out for p in ("rotation_quaternion", "location", "scale")}
    for fc in [f for f in act.fcurves if f.data_path in paths]:
        act.fcurves.remove(fc)
    f0, f1 = act.frame_range
    use_action(rig, act)
    key_channels(act, rig, [f0 + u * (f1 - f0) for u in us], out)


def _chain_order(rig, bones):
    inside = set(bones)
    depth = {b: len(rig.data.bones[b].parent_recursive) for b in bones}
    out = sorted(bones, key=lambda b: depth[b])
    roots = [b for b in out if rig.data.bones[b].parent is None or rig.data.bones[b].parent.name not in inside]
    return out, roots


def key_secondary(rig, act, chains, length, loop, cfg, calm=1.0, aliases=None):
    """Spring follow-through plus a travelling idle wave on each chain (wings, tails, cloth) of action `act`: every
    chain bone's tail is a damped point pulled toward where its parent carries it (inertia, drag and settling), the
    swing soft-clamped (clips.soft_clamp); amp and limit are the chain's tip totals, split down its depth growing
    toward the tip (clips.whip_share: the root stays with the body, the tip whips); its target sways by clips.wave_deg about body axes carried by the chain's
    parent. Loops simulate two cycles first and key the third, so the seam meets; one-shots settle on the first pose
    first. Keys every 1/25 s over the action's frame range: the chains' own keys (native wing beats) are the base the
    springs and waves ride on, written back with them. `calm` (clips.calm: a number or (start, end) over the clip)
    scales the waves and the spring swing: 0 leaves the clip's own keys. A role's "drape" ({clip: factor or (start,
    end)}) turns each bone toward the ground (clips.drape_dir), so a chain lies down with a body lying in death."""
    sc = bpy.context.scene
    f0, f1 = act.frame_range
    hz, key_hz = 60.0, 25.0
    dt = 1.0 / hz
    warm = 2 * length if loop else 1.0
    steps = int(round((warm + length) * hz))
    rec = {}
    for ch in chains:
        rec[ch["name"]] = {b: [] for b in ch["bones"]}
    rest = {b.name: b.matrix_local for b in rig.data.bones}
    floor = min(b.head_local.z for b in rig.data.bones)   # the feet at rest, in armature space like the pose
    state = {}
    key_times = [k / key_hz for k in range(int(math.floor(length * key_hz + 1e-6)) + 1)]
    if key_times[-1] < length - 1e-6:
        key_times.append(length)
    nxt = 0                                       # the next key time to record: exactly one sample per key
    for st in range(steps + 1):
        t = st * dt - warm
        u = (t % length) / length if loop else min(max(t, 0.0), length) / length
        fr = f0 + u * (f1 - f0)
        fi = math.floor(fr)
        sc.frame_set(int(fi), subframe=fr - fi)
        record = nxt < len(key_times) and (t >= key_times[nxt] - dt / 2 or st == steps)
        k_calm = clips.calm_at(calm, u)
        if record:
            nxt += 1
        for ch in chains:
            c = ch["cfg"]
            F = {}
            for k, b in enumerate(ch["order"]):
                pbone = rig.data.bones[b].parent
                Pp = F[pbone.name] if pbone.name in F else rig.pose.bones[pbone.name].matrix
                base0 = Pp @ rest[pbone.name].inverted() @ rest[b]
                basis = rig.pose.bones[b].matrix_basis.copy()   # the clip's own keys (native wing beats): springs ride them
                base = base0 @ basis
                if b in ch["roots"] and ch.get("follow"):     # a root grown out of a limb rides on it, part of the way
                    fb, fw = ch["follow"]
                    on = rig.pose.bones[fb].matrix @ rest[fb].inverted() @ rest[b] @ basis
                    q = base.to_quaternion().slerp(on.to_quaternion(), fw)
                    base = Matrix.Translation(base.translation.lerp(on.translation, fw)) @ q.to_matrix().to_4x4()
                body = (Pp @ rest[pbone.name].inverted()).to_quaternion()
                R = Quaternion()
                tt = t if loop else max(t, 0.0)
                for wv in c.get("waves", ()):
                    cyc = max(1, round(length / wv["period"])) if loop else length / wv["period"]
                    deg = clips.wave_deg(tt % length if loop else tt, length, cyc, wv["amp"] * ch["amp"] * ch["share"][b] * k_calm,
                                         ch["depth"][b], wv.get("step", 0), ch["phase"] + wv.get("phase", 0))
                    ax = body @ AX[wv["axis"]] * (ch["mirror"] if wv["axis"] in "yz" else 1)
                    R = Quaternion(ax, math.radians(deg)) @ R
                T = Matrix.Translation(base.translation) @ R.to_matrix().to_4x4() @ Matrix.Translation(-base.translation) @ base
                head = T.translation
                ln = rig.data.bones[b].length
                tgt = T @ Vector((0, ln, 0))
                x, xp = state.get((ch["name"], b), (tgt.copy(), tgt.copy()))
                if t < -warm + dt / 2:
                    x, xp = tgt.copy(), tgt.copy()
                xn = x + (x - xp) * (1 - c["damping"]) + (tgt - x) * c["stiffness"] + Vector((0, 0, -c.get("gravity", 0.0))) * dt * dt
                d0, d1 = (tgt - head).normalized(), (xn - head).normalized()
                ang = math.degrees(d0.angle(d1, 0.0))
                lim = clips.soft_clamp(ang, c["limit"] * ch["share"][b]) * k_calm
                if ang > 1e-6:
                    d1 = d0.slerp(d1, lim / ang) if ang < 179 else d0
                xn = head + d1 * ln
                state[(ch["name"], b)] = (xn, x)
                sw = d0.rotation_difference(d1)
                F[b] = Matrix.Translation(head) @ sw.to_matrix().to_4x4() @ Matrix.Translation(-head) @ T
                k_drape = clips.calm_at(clips.by_clip(c.get("drape", {}), aliases, act.name, 0.0), u)
                if k_drape > 0:                               # lying down: the chain lies on the ground, not in arches
                    d = F[b] @ Vector((0, ln, 0)) - head
                    q = d.rotation_difference(Vector(clips.drape_dir(tuple(d), k_drape, head.z - floor)))
                    F[b] = Matrix.Translation(head) @ q.to_matrix().to_4x4() @ Matrix.Translation(-head) @ F[b]
                if record:
                    rec[ch["name"]][b].append(base0.inverted() @ F[b])     # the pose basis: playback starts from base0
    nk = len(key_times)
    frames = [f0 + (kt / length) * (f1 - f0) for kt in key_times]
    for ch in chains:
        for b in ch["bones"]:
            ms = rec[ch["name"]][b][:nk]
            if loop:
                ms[-1] = ms[0]
            pb = rig.pose.bones[b]
            pb.rotation_mode = "QUATERNION"
            for fc in [f for f in act.fcurves if f.data_path in (pb.path_from_id("rotation_quaternion"), pb.path_from_id("location"))]:
                act.fcurves.remove(fc)
            put_keys(act, pb, "rotation_quaternion", frames, reapply.hemisphere([list(m.to_quaternion()) for m in ms]))
            if any(m.translation.length > 1e-6 for m in ms):          # a followed root moves off its parent
                put_keys(act, pb, "location", frames, [list(m.translation) for m in ms])


def secondary_chains(rig, cls, spec, T, ignore=()):
    """The chains named in the monster's "secondary": {"chains": ["wing_L", "tail_R", ...]} (role_side), each with its
    role's settings from clip_templates.json "secondary" (overridden per role by spec["roles"]). "follow":
    {"tail_L": {"bone": <limb bone>, "weight": w}} carries a chain's root w of the way as if fixed to a limb it grows out of (side
    tails rooted on the thighs), so the skin between them does not stretch into a sheet when the limb swings."""
    from assetkit.monster3d import rigfit
    ignore = {w.lower() for w in ignore}
    roles = dict(T.get("secondary", {}).get("roles", {}))
    for r, v in spec.get("roles", {}).items():
        roles[r] = {**roles.get(r, {}), **v}
    out = []
    for c in cls["chains"]:
        key = "%s_%s" % (c["role"], c["side"])
        if key not in spec.get("chains", ()):
            continue
        if c["role"] not in roles:
            raise SystemExit("secondary: no settings for role %s" % c["role"])
        bones = [b for b in c["bones"] if b in rig.data.bones]
        order, roots = _chain_order(rig, bones)
        depth = {b: len(rig.data.bones[b].parent_recursive) - min(len(rig.data.bones[r].parent_recursive) for r in roots) for b in bones}
        tip = max(bones, key=lambda b: (rig.matrix_world @ rig.data.bones[b].tail_local).length)
        mirror = 1 if (rig.data.bones[tip].tail_local.x >= 0) else -1
        fol = spec.get("follow", {}).get(key)
        if fol is None and ignore:      # a root hung on a skipped bone (diablo's spirit spine) stays up when the body falls
            par = rig.data.bones[roots[0]].parent
            if par is not None and set(rigfit.words(par.name)) & ignore:
                # the body's axial chain first: a side tail rides the pelvis, not a leg (#570: tails stuck to the legs)
                body = next((bb for bb in ([x for cc in cls["chains"] if cc["role"] == r for x in cc["bones"]
                                            if x in rig.data.bones and not set(rigfit.words(x)) & ignore]
                                           for r in ("axial", "leg")) if bb), [])
                if body:
                    h = rig.data.bones[roots[0]].head_local
                    fol = {"bone": min(body, key=lambda x: (rig.data.bones[x].head_local - h).length), "weight": 1.0}
                    print("secondary: %s follows %s (its root's parent %s is skipped)" % (key, fol["bone"], par.name))
        if fol and fol["bone"] not in rig.data.bones:
            raise SystemExit("secondary: %s follows %s, which the rig lacks" % (key, fol["bone"]))
        out.append({"name": key, "bones": bones, "order": order, "roots": set(roots), "depth": depth, "cfg": roles[c["role"]],
                    "follow": (fol["bone"], float(fol.get("weight", 1.0))) if fol else None,
                    "phase": clips.chain_phase(key), "amp": 0.85 + 0.3 * clips.chain_phase(key[::-1]),
                    "mirror": mirror, "share": clips.whip_share(depth)})
    return out


def cmd_curves(a):
    Path(a[0]).write_text(json.dumps({act.name: motion.curves(act, hold=True) for act in bpy.data.actions}))


if __name__ == "__main__":
    a = args()
    {"clips": cmd_clips, "curves": cmd_curves, "sheet": cmd_sheet, "dump": cmd_dump, "reapply": cmd_reapply, "bind": cmd_bind}[a[0]](a[1:])
