"""Blender side of the fidelity tools (assetkit.monster3d.fidelity; guide: docs/monster-fidelity-tools.md).

  blender -b <master.blend> -noaudio --python fidelity_bl.py -- islands --min-faces N [--keep 3] [--object NAME] [--report r.json] [--save out.blend]
  blender -b <master.blend> -noaudio --python fidelity_bl.py -- weights --save out.blend [--object NAME]
        [--wrist R_Wrist[,L_Wrist] --wrist-radius R [--wrist-extend E]] [--arm-reach R --cloth-bone chest [--arm-bones a,b]]
        [--to-rest] [--max-hops 2] [--cut-bridges] [--limb-words arm,hand,...]
        [--envelope b1,b2 --envelope-radius R [--envelope-blend 0.15]] [--smooth N [--smooth-alpha 0.5] [--rigid b1,b2]] [--report r.json]
  blender -b <master.blend> -noaudio --python fidelity_bl.py -- grip --hand R_Wrist --weapon-material sword [--object NAME]
        [--min-sectors 7] [--max-gap G] [--reach R] [--grip-half H] [--seat [--save out.blend]] [--report r.json]
  blender -b <master.blend> -noaudio --python fidelity_bl.py -- grip --two-hand --hand R_Wrist --off-hand L_Wrist --weapon-material sword
        --spacing D --toward x,y,z --actions a,b [--weapon-bone B] [--pole dx,dy,dz] [--pole-angle deg] [--tol 0.02] [--save out.blend]
  blender -b <master.blend> -noaudio --python fidelity_bl.py -- gripframes --hand R_Wrist --weapon-material sword --thumb x,y,z
        [--tip x,y,z] [--max-angle 30] [--off-hand L_Wrist --off-centre x,y,z [--off-tol 0.1]] [--actions a,b] [--step 1] [--report r.json]
  blender -b <master.blend> -noaudio --python fidelity_bl.py -- colbake --out dir [--high NAME] [--object NAME] [--size 2048] [--cage 0.06] [--ray 0.12]
  blender -b <master.blend> -noaudio --python fidelity_bl.py -- pbrbake --out dir [--kinds albedo,roughness,metal] [--high NAME] [--object NAME] [--size 2048] [--cage 0.06] [--ray 0.12]

The mesh is --object, else the mesh in collection LOD0, else the object named "body"; the rig is its armature (or "rig").
Every line meant for the caller starts with FID. grip and gripframes exit 1 when the check fails.
"""
import importlib.util
import json
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

A = sys.argv[sys.argv.index("--") + 1:]
CMD = A[0]

spec = importlib.util.spec_from_file_location("fidelity", Path(__file__).resolve().parents[1] / "fidelity.py")
fid = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fid)


def opt(name, default=None):
    return A[A.index(name) + 1] if name in A else default


def need(name):
    v = opt(name)
    if v is None:
        raise SystemExit("%s needs %s" % (CMD, name))
    return v


def target():
    if opt("--object"):
        return bpy.data.objects[opt("--object")]
    c = bpy.data.collections.get("LOD0")
    o = next((o for o in c.objects if o.type == "MESH"), None) if c else None
    return o or bpy.data.objects["body"]


def rig_of(o):
    return o.find_armature() or bpy.data.objects.get("rig")


def report(rep):
    if opt("--report"):
        Path(opt("--report")).write_text(json.dumps(rep, indent=1), encoding="utf-8")
    print("FID", CMD, json.dumps(rep)[:4000])


def seg_dist(p, a, b):
    ab = b - a
    t = max(0.0, min(1.0, (p - a).dot(ab) / max(ab.length_squared, 1e-12)))
    return (p - (a + ab * t)).length


def dominant(o, v):
    return o.vertex_groups[max(v.groups, key=lambda g: g.weight).group].name if v.groups else None


def set_only(o, ids, bone):
    vg = o.vertex_groups.get(bone) or o.vertex_groups.new(name=bone)
    for i in ids:
        for g in list(o.data.vertices[i].groups):
            o.vertex_groups[g.group].remove([i])
    vg.add(list(ids), 1.0, "REPLACE")


# ---------------------------------------------------------------- islands
def cmd_islands():
    o = target()
    thr, keep = int(need("--min-faces")), int(opt("--keep", 3))
    mats = [m.name if m else "" for m in o.data.materials] or [""]
    bm = bmesh.new(); bm.from_mesh(o.data); bm.faces.ensure_lookup_table()
    seen, isl = set(), []
    for f in bm.faces:                                    # faces joined through shared edges
        if f.index in seen:
            continue
        st, fs = [f], []
        seen.add(f.index)
        while st:
            x = st.pop(); fs.append(x)
            for e in x.edges:
                for y in e.link_faces:
                    if y.index not in seen:
                        seen.add(y.index); st.append(y)
        isl.append(fs)
    isl.sort(key=len, reverse=True)

    def info(fs):
        P = np.array([v.co[:] for x in fs for v in x.verts])
        vs = {v.index for x in fs for v in x.verts}
        bones = {}
        for i in vs:
            d = dominant(o, o.data.vertices[i])
            if d:
                bones[d] = bones.get(d, 0) + 1
        return {"faces": len(fs), "material": mats[min(fs[0].material_index, len(mats) - 1)],
                "centre": [round(x, 3) for x in P.mean(0)], "diag": round(float(np.linalg.norm(np.ptp(P, 0))), 3),
                "bones": sorted(bones, key=bones.get, reverse=True)[:3]}
    gone = [fs for fs in isl[keep:] if len(fs) < thr]      # the `keep` largest parts stay whatever their size
    rep = {"islands": len(isl), "faces": len(bm.faces), "kept": [info(fs) for fs in isl[:keep]], "min_faces": thr,
           "removed": [info(fs) for fs in gone], "removed_faces": sum(len(fs) for fs in gone),
           "left_islands": len(isl) - len(gone), "saved": None}
    if gone and opt("--save"):
        bmesh.ops.delete(bm, geom=[f for fs in gone for f in fs], context="FACES")
        bm.to_mesh(o.data); o.data.update()
        bpy.ops.wm.save_as_mainfile(filepath=opt("--save"))
        rep["saved"] = opt("--save")
    bm.free()
    report(rep)


# ---------------------------------------------------------------- weights
def cmd_weights():
    o = target(); rig = rig_of(o); vs = o.data.vertices
    bpy.context.view_layer.update()                       # the pose evaluated, so pose bones give their posed heads
    to_rest = "--to-rest" in A
    if to_rest and rig.data.pose_position != "POSE":
        raise SystemExit("--to-rest: the rig is at rest; pose it as the mesh was authored (the mesh data sits in that pose)")
    mw, rw = o.matrix_world, rig.matrix_world

    def seg(name, ext=0.0):
        """A bone's head and tail in world space, in the frame the mesh data sits in (the pose for --to-rest, else rest)."""
        if to_rest:
            a, b = rig.pose.bones[name].head, rig.pose.bones[name].tail
        else:
            a, b = rig.data.bones[name].head_local, rig.data.bones[name].tail_local
        a, b = rw @ a, rw @ b
        return a, b + (b - a).normalized() * ext

    W = [mw @ v.co for v in vs]
    rep, fixed = {}, set()
    # 1. the closed hand: every vertex near a wrist follows that wrist alone (fingers and fist stay on it)
    if opt("--wrist"):
        R, E = float(need("--wrist-radius")), float(opt("--wrist-extend", 0))
        for wn in opt("--wrist").split(","):
            a, b = seg(wn, E)
            ids = [i for i, p in enumerate(W) if i not in fixed and seg_dist(p, a, b) < R]
            set_only(o, ids, wn); fixed |= set(ids); rep["wrist_" + wn] = len(ids)
    # 2. cloth an arm bone drives from farther than the arm can reach goes to the cloth bone; this runs BEFORE the return to
    # rest below, so the moved cloth is carried to rest by the body, not left where the posed arm put it
    if opt("--arm-reach"):
        R, cloth = float(opt("--arm-reach")), need("--cloth-bone")
        arms = opt("--arm-bones").split(",") if opt("--arm-bones") else \
            [b.name for b in rig.data.bones if any(w in b.name.lower() for w in ("upperarm", "forearm"))]
        segs = {n: seg(n) for n in arms if n in rig.data.bones}
        ids = [v.index for v in vs if v.index not in fixed and dominant(o, v) in segs and seg_dist(W[v.index], *segs[dominant(o, v)]) > R]
        set_only(o, ids, cloth); rep["arm_cloth_to_" + cloth] = len(ids)
    # 3. back to rest by inverse skinning (top 4 weights, normalised), then the rig at rest
    if to_rest:
        skin = {b.name: rig.pose.bones[b.name].matrix @ b.matrix_local.inverted() for b in rig.data.bones}
        gn = {g.index: g.name for g in o.vertex_groups}
        n = 0
        for v in vs:
            ws = sorted(((g.weight, gn[g.group]) for g in v.groups if g.weight > 1e-4 and gn[g.group] in skin), reverse=True)[:4]
            s = sum(w for w, _ in ws)
            if s <= 0:
                continue
            M = Matrix(((0,) * 4,) * 4)
            for w, nm in ws:
                M = M + skin[nm] * (w / s)
            v.co = mw.inverted() @ rw @ (M.inverted() @ (rw.inverted() @ mw @ v.co)); n += 1
        for pb in rig.pose.bones:
            pb.matrix_basis = Matrix.Identity(4)
        bpy.context.view_layer.update()
        rep["to_rest"] = n
    parent = {b.name: b.parent.name if b.parent else None for b in rig.data.bones}
    K = int(opt("--max-hops", 2))
    words = tuple(opt("--limb-words").split(",")) if opt("--limb-words") else fid.LIMB_WORDS
    hop = lambda x, y: fid.hops(x, y, parent, words) if x in parent and y in parent else 0
    # 4. weights on bones more than K steps from the vertex's main limb bone pull it into a sliver between the two
    if "--max-hops" in A:
        gname = {g.index: g.name for g in o.vertex_groups}; trimmed = 0
        for v in vs:
            if len(v.groups) < 2:
                continue
            main = dominant(o, v)
            far = [g.group for g in v.groups if hop(main, gname[g.group]) > K]
            for gi in far:
                o.vertex_groups[gi].remove([v.index])
            trimmed += bool(far)
            tot = sum(g.weight for g in v.groups)
            for g in v.groups:
                g.weight /= max(tot, 1e-9)
        rep["trimmed_vertices"] = trimmed
    # 5. faces fusing a limb to what it is more than K steps from (a remesh joined cloth to a limb it touched) stretch into
    # panels when the limb moves: cut them. Spine, neck and head bones never count (hops 0), so the trunk stays whole
    if "--cut-bridges" in A:
        dom = {v.index: dominant(o, v) for v in vs if v.groups}
        bm = bmesh.new(); bm.from_mesh(o.data); cut, pairs = [], {}
        for f in bm.faces:
            ns = sorted({dom.get(v.index) for v in f.verts} - {None})
            if len(ns) > 1 and max(hop(x, y) for x in ns for y in ns) > K:
                cut.append(f); pairs[",".join(ns)] = pairs.get(",".join(ns), 0) + 1
        vl = list(bm.verts)                               # the delete renumbers survivors and drops loose vertices
        bmesh.ops.delete(bm, geom=cut, context="FACES")
        remap = {i: k for k, i in enumerate(i for i, v in enumerate(vl) if v.is_valid)}
        fixed = {remap[i] for i in fixed if i in remap}
        bm.to_mesh(o.data); bm.free(); o.data.update(); vs = o.data.vertices
        rep["bridges_cut"] = len(cut); rep["bridge_pairs"] = dict(sorted(pairs.items(), key=lambda x: -x[1])[:8])
    # 6. limb envelopes: armour around a listed bone moves rigidly with it (blended with the parent over the first
    # --envelope-blend of the bone and with a listed child over the last), so a raised arm carries its plates instead of
    # tearing them between the limb and the trunk. A vertex goes to the nearest listed bone within --envelope-radius
    env = set()
    if opt("--envelope"):
        names = opt("--envelope").split(",")
        bad = [n for n in names if n not in rig.data.bones]
        if bad:
            raise SystemExit("--envelope: no bone %s in the rig" % ", ".join(bad))
        Rr = float(need("--envelope-radius")); Bf = float(opt("--envelope-blend", 0.15))
        segs = {n: (rw @ rig.data.bones[n].head_local, rw @ rig.data.bones[n].tail_local) for n in names}   # the mesh is at rest by now
        X = np.array([(mw @ v.co)[:] for v in vs])
        def sd(n):
            a, b = (np.array(x[:]) for x in segs[n]); ab = b - a
            t = np.clip((X - a) @ ab / max(ab @ ab, 1e-12), 0, 1)
            return np.linalg.norm(X - a - t[:, None] * ab, axis=1), t
        D = {n: sd(n) for n in names}
        near = np.argmin(np.stack([D[n][0] for n in names]), axis=0); dmin = np.min(np.stack([D[n][0] for n in names]), axis=0)
        # one listed child per parent (an arm chain); with two, the last listed one gets the blend
        child = {rig.data.bones[n].parent.name: n for n in names if rig.data.bones[n].parent and rig.data.bones[n].parent.name in names}
        gidx = lambda n: (o.vertex_groups.get(n) or o.vertex_groups.new(name=n)).index
        for i in np.flatnonzero(dmin < Rr):
            if i in fixed:
                continue
            n = names[near[i]]; t = D[n][1][i]; ws = {n: 1.0}
            par = rig.data.bones[n].parent.name if rig.data.bones[n].parent else None
            if par and t < Bf:
                ws[par] = 0.5 * (1 - t / Bf); ws[n] = 1 - ws[par]
            elif n in child and t > 1 - Bf:
                ws[child[n]] = 0.5 * (t - (1 - Bf)) / Bf; ws[n] = 1 - ws[child[n]]
            for g in list(vs[i].groups):
                o.vertex_groups[g.group].remove([int(i)])
            for nm, w in ws.items():
                o.vertex_groups[gidx(nm)].add([int(i)], w, "REPLACE")
            env.add(int(i))
        rep["envelope"] = len(env)
    # 7. Laplacian weight smoothing: neighbours on different bones stretch the faces between them when the bones part
    # (a robe between the legs, a collar between neck and chest). The wrist fists, the envelopes and vertices mainly on a
    # --rigid bone (head, feet, the weapon's hand) keep their weights
    if opt("--smooth"):
        it = int(opt("--smooth")); al = float(opt("--smooth-alpha", 0.5))
        rigid = set(opt("--rigid").split(",")) if opt("--rigid") else set()
        if rigid - {b.name for b in rig.data.bones}:
            raise SystemExit("--rigid: no bone %s in the rig" % ", ".join(sorted(rigid - {b.name for b in rig.data.bones})))
        G = len(o.vertex_groups); Nv = len(vs); Wm = np.zeros((Nv, G))
        for v in vs:
            for g in v.groups:
                Wm[v.index, g.group] = g.weight
        gi = {g.name: g.index for g in o.vertex_groups}
        keep = np.zeros(Nv, bool); keep[list(fixed | env)] = True
        for n in rigid & set(gi):
            keep |= Wm[:, gi[n]] > 0.5
        E = np.array([e.vertices[:] for e in o.data.edges], dtype=int).reshape(-1, 2)
        cnt = np.bincount(E.ravel(), minlength=Nv); deg = np.maximum(cnt, 1)
        keep |= cnt == 0                                  # a vertex with no edges would only decay
        for _ in range(it):
            acc = np.zeros_like(Wm); np.add.at(acc, E[:, 0], Wm[E[:, 1]]); np.add.at(acc, E[:, 1], Wm[E[:, 0]])
            Wn = (1 - al) * Wm + al * acc / deg[:, None]; Wm[~keep] = Wn[~keep]
        Wm[Wm < 0.01] = 0
        if "--max-hops" in A:   # the passes spread weight back onto far bones: the hop limit again, on what they moved
            gnames = [g.name for g in sorted(o.vertex_groups, key=lambda g: g.index)]
            rep["trimmed_after_smooth"] = fid.trim_hops(Wm, gnames, parent, K, words, np.flatnonzero(~keep))
        for i in np.flatnonzero(~keep):
            for g in list(vs[i].groups):
                o.vertex_groups[g.group].remove([int(i)])
            for j in np.flatnonzero(Wm[i]):
                o.vertex_groups[int(j)].add([int(i)], float(Wm[i, j]), "REPLACE")
        rep["smoothed"] = int((~keep).sum())
    # 8. what the export keeps, always: the top 4 influences per vertex, normalised
    limited = 0
    for v in o.data.vertices:
        gs = sorted(((g.weight, g.group) for g in v.groups), reverse=True)
        for _, gi in gs[4:]:
            o.vertex_groups[gi].remove([v.index])
        limited += len(gs) > 4
        tot = sum(g.weight for g in v.groups)
        for g in v.groups:
            g.weight /= max(tot, 1e-9)
    rep["limited_to_4"] = limited
    bpy.ops.wm.save_as_mainfile(filepath=need("--save"))
    rep["saved"] = need("--save")
    report(rep)


# ---------------------------------------------------------------- grip
def _weapon_and_hand(o, hand, wm):
    mats = [m.name if m else "" for m in o.data.materials]
    wi = {i for i, n in enumerate(mats) if wm.lower() in n.lower()}
    vm = np.zeros(len(o.data.vertices), int)
    for p in o.data.polygons:
        for vi in p.vertices:
            vm[vi] = p.material_index
    weapon = np.isin(vm, list(wi))
    fist = np.array([not weapon[v.index] and dominant(o, v) == hand for v in o.data.vertices])
    return weapon, fist


def _axis_frame(ax):
    up = np.array([0, 0, 1.0]) if abs(ax[2]) < 0.9 else np.array([1.0, 0, 0])
    e1 = np.cross(ax, up); e1 /= np.linalg.norm(e1)
    return e1, np.cross(ax, e1)


def _wrap(F, G, ax, half, rg, reach):
    """Around the grip slab |t| <= half at G: the 45-degree sectors whose hand vertices come within rg + reach of the axis,
    the largest of the 8 nearest radii (inf where a sector is empty), and the nearest hand vertex's gap to the grip surface."""
    e1, e2 = _axis_frame(ax)
    t = (F - G) @ ax; radial = (F - G) - t[:, None] * ax; r = np.linalg.norm(radial, axis=1); q = np.abs(t) <= half
    if not q.any():
        return 0, float("inf"), float("inf")
    sec = (np.degrees(np.arctan2(radial[q] @ e2, radial[q] @ e1)) % 360 // 45).astype(int)
    near = np.full(8, np.inf)
    np.minimum.at(near, sec, r[q])
    return int((near < rg + reach).sum()), float(near.max()), float(r[q].min() - rg)


def cmd_twohand():
    """The off hand on the main hand's grip, in every frame of the chosen clips: its wrist head is put on the posed weapon
    axis, --spacing along it (positive toward --toward) from the main grip point (the main wrist head projected onto the
    axis), by a 2-bone IK on the off arm with a pole; the arm's rotations are keyed on every integer frame and every
    frame the clip already has a key on. The axis follows --weapon-bone (default --hand): name the weapon's own bone when
    the clips key it apart from the hand (a staff bone under the wrist), or the axis is off by that bone's turn. The report gives each clip's worst miss and the off wrist's worst distance
    from the axis; it never fails the call. The artist picks spacing, pole and clips and checks the result with
    gripframes."""
    o = target(); rig = rig_of(o)
    hand, off, wm = need("--hand"), need("--off-hand"), need("--weapon-material")
    spacing = float(need("--spacing")); toward = _vec("--toward")
    pole = _vec("--pole") if opt("--pole") else np.array([0.0, 1.0, 0.0])       # from the off shoulder; default behind
    tol = float(opt("--tol", 0.02))
    def fail(why):            # a usage error: nothing was solved
        report({"hand": hand, "off_hand": off, "pass": False, "why": why}); sys.exit(1)
    if not rig:
        fail("the mesh has no armature")
    wb = opt("--weapon-bone", hand)
    for b in (hand, off, wb):
        if b not in rig.data.bones:
            fail("no bone %r in the rig" % b)
    fore = rig.data.bones[off].parent; upper = fore.parent if fore else None
    if not fore or not upper:
        fail("%s needs a forearm and an upper arm above it" % off)
    chain = [upper.name, fore.name]
    acts = opt("--actions", "").split(",") if opt("--actions") else []
    if not acts or any(x not in bpy.data.actions for x in acts):
        fail("--actions: name the clips to solve (have: %s)" % ",".join(a.name for a in bpy.data.actions))
    pose0 = rig.data.pose_position                 # the file's own, put back before --save
    rig.data.pose_position = "REST"; bpy.context.view_layer.update()
    V = np.array([(o.matrix_world @ v.co)[:] for v in o.data.vertices])
    weapon, _ = _weapon_and_hand(o, hand, wm)
    if weapon.sum() < 3:
        fail("no weapon vertices (material %r)" % wm)
    S = V[weapon]; c = S.mean(0); ax0 = np.linalg.svd(S - c, full_matrices=False)[2][0]
    if (toward - c) @ ax0 < 0:
        ax0 = -ax0
    rw = rig.matrix_world
    delta = lambda n: rw @ rig.pose.bones[n].matrix @ rig.data.bones[n].matrix_local.inverted() @ rw.inverted()
    sc = bpy.context.scene
    tgt = bpy.data.objects.new("twohand_target", None); pl = bpy.data.objects.new("twohand_pole", None)
    sc.collection.objects.link(tgt); sc.collection.objects.link(pl)
    ik = rig.pose.bones[fore.name].constraints.new("IK")
    ik.target, ik.pole_target, ik.chain_count = tgt, pl, 2
    ik.pole_angle = np.radians(float(opt("--pole-angle", 0)))
    ad = rig.animation_data or rig.animation_data_create()
    was = {"action": ad.action, "slot": getattr(ad, "action_slot", None), "nla": ad.use_nla, "frame": sc.frame_current,
           "sub": sc.frame_subframe, "pose": pose0}                      # the file's own state, put back before --save
    ad.use_nla = False
    rig.data.pose_position = "POSE"
    def axis_now():
        D = np.array(delta(wb)); a = D[:3, :3] @ ax0
        return (D @ np.append(c, 1.0))[:3], a / np.linalg.norm(a)

    def setf(f):
        fi = int(np.floor(f)); sc.frame_set(fi, subframe=float(f - fi))

    def aim(f):
        setf(f)
        cP, aP = axis_now(); head = np.array(rw @ rig.pose.bones[hand].head)
        T = cP + aP * ((head - cP) @ aP) + aP * spacing
        tgt.location = Vector(T.tolist())
        pl.location = (rw @ rig.pose.bones[upper.name].head) + Vector(pole.tolist())
        bpy.context.view_layer.update()
        return T
    solved, per = {}, {}
    for name in acts:
        act = bpy.data.actions[name]; ad.action = act
        if getattr(act, "slots", None):
            ad.action_slot = act.slots[0]
        f0, f1 = act.frame_range
        keyed = {round(kp.co[0], 4) for fc in act.fcurves for kp in fc.keyframe_points if f0 <= kp.co[0] <= f1}
        solved[name] = []
        for f in sorted(set(range(int(np.ceil(f0)), int(np.floor(f1)) + 1)) | keyed):
            T = aim(f)
            solved[name].append((f, T, [rig.pose.bones[n].matrix.copy() for n in chain]))
    rig.pose.bones[fore.name].constraints.remove(ik)
    bpy.data.objects.remove(tgt); bpy.data.objects.remove(pl)
    worst = (0.0, None)
    for name in acts:
        act = bpy.data.actions[name]; ad.action = act
        if getattr(act, "slots", None):
            ad.action_slot = act.slots[0]
        prev = {}
        for f, T, mats in solved[name]:
            setf(f)
            for n, m in zip(chain, mats):
                pb = rig.pose.bones[n]; pb.matrix = m; bpy.context.view_layer.update()
                if pb.rotation_mode == "QUATERNION":
                    q = pb.rotation_quaternion.copy()
                    if n in prev and q.dot(prev[n]) < 0:
                        q.negate(); pb.rotation_quaternion = q    # one hemisphere: no flip between keys
                    prev[n] = q.copy(); pb.keyframe_insert("rotation_quaternion", frame=f)
                else:
                    pb.keyframe_insert("rotation_euler", frame=f)
                if not rig.data.bones[n].use_connect:
                    pb.keyframe_insert("location", frame=f)
        mx = ax_mx = 0.0
        for f, T, _ in solved[name]:                      # read back what was keyed
            setf(f)
            w = np.array(rw @ rig.pose.bones[off].head)
            d = float(np.linalg.norm(w - T)); mx = max(mx, d)
            cP, aP = axis_now(); r = w - cP
            ax_mx = max(ax_mx, float(np.linalg.norm(r - aP * (r @ aP))))
            if d > worst[0]:
                worst = (d, "%s:%g" % (name, f))
        per[name] = {"frames": len(solved[name]), "off_wrist_max": round(mx, 4), "off_axis_max": round(ax_mx, 4)}
    rep = {"hand": hand, "off_hand": off, "weapon_bone": wb, "chain": chain, "spacing": spacing, "tol": tol, "actions": per,
           "worst": round(worst[0], 4), "worst_at": worst[1], "pass": bool(worst[0] <= tol)}
    if not rep["pass"]:
        rep["advice"] = "the off wrist misses its grip point by %.3f at %s (out of reach, or a bad pole)" % worst
    ad.action = was["action"]
    if hasattr(ad, "action_slot"):            # assigning an action may pick a slot: put back the file's, unset included
        ad.action_slot = was["slot"]
    ad.use_nla, rig.data.pose_position = was["nla"], was["pose"]
    sc.frame_set(was["frame"], subframe=was["sub"])
    for name in acts:                         # a solved clip that is no longer assigned would not be saved
        act = bpy.data.actions[name]
        if act.users == 0:
            act.use_fake_user = True
    if opt("--save"):
        bpy.ops.wm.save_as_mainfile(filepath=opt("--save")); rep["saved"] = opt("--save")
    report(rep)                               # advice only: the artist reads the miss and decides


def cmd_grip():
    if "--two-hand" in A:
        return cmd_twohand()
    o = target(); rig = rig_of(o)
    hand, wm = need("--hand"), need("--weapon-material")
    if opt("--save") and "--seat" not in A:
        raise SystemExit("grip: --save writes the seated weapon; it needs --seat")
    prev = rig.data.pose_position if rig else None
    if rig:
        rig.data.pose_position = "REST"                   # bind pose: the mesh data as it is
    V = np.array([(o.matrix_world @ v.co)[:] for v in o.data.vertices])
    weapon, fist = _weapon_and_hand(o, hand, wm)
    rep = {"hand": hand, "weapon_material": wm, "weapon_verts": int(weapon.sum()), "hand_verts": int(fist.sum())}
    if not weapon.any() or not fist.any():
        rep["pass"] = False; rep["why"] = "no weapon vertices (material %r) or none dominated by %s" % (wm, hand)
        report(rep); sys.exit(1)
    S, F = V[weapon], V[fist]
    c = S.mean(0)
    ax = np.linalg.svd(S - c, full_matrices=False)[2][0]  # the weapon's long axis
    H = F.mean(0)
    G = c + ((H - c) @ ax) * ax                           # grip centre: the axis point nearest the hand
    t = (F - G) @ ax
    half = float(opt("--grip-half", 0)) or float(np.percentile(np.abs(t), 50))
    ts = (S - G) @ ax; rs = np.linalg.norm((S - G) - ts[:, None] * ax, axis=1)
    rg = float(np.median(rs[np.abs(ts) <= half])) if (np.abs(ts) <= half).any() else float(np.median(rs))
    # a sector counts only when the hand closes on it: its nearest vertex within 1.5 grip radii of the grip surface. A wider
    # reach passes a grip that lies beside a fist (the gauntlet's cuff around it, the finger curl elsewhere)
    reach = float(opt("--reach", 0)) or 1.5 * rg
    min_sec = int(opt("--min-sectors", 7)); max_gap = float(opt("--max-gap", 0.5 * rg))
    if "--seat" in A:
        # the finger curl: the line along the weapon axis that the hand wraps in the most sectors, with the smallest worst
        # sector radius, never cutting into the fingers by more than a quarter of the grip radius
        e1, e2 = _axis_frame(ax); ext = float(np.ptp(F, axis=0).max()); best = None
        steps = np.arange(-0.6, 0.6001, 0.02) * ext
        for a in steps:
            for b in steps:
                P = H + a * e1 + b * e2                   # H - G is across the axis: the weapon keeps its place along it
                n, worst, gap = _wrap(F, P, ax, half, rg, reach)
                if gap < -0.25 * rg:
                    continue
                if best is None or (n, -worst) > best[0]:
                    best = ((n, -worst), P)
        if best is None:
            rep["pass"] = False; rep["why"] = "--seat: no line through the hand clears the fingers"
            report(rep); sys.exit(1)
        P = best[1]; off = P - G
        rep["seat_offset"] = [round(x, 4) for x in off]
        mw_inv = o.matrix_world.inverted()
        for i in np.flatnonzero(weapon):
            o.data.vertices[i].co = mw_inv @ Vector((V[i] + off).tolist())
        o.data.update(); S = S + off; c = c + off; G = G + off
    sectors, worst, gap = _wrap(F, G, ax, half, rg, reach)
    rep.update({"grip_centre": [round(x, 3) for x in G], "axis": [round(x, 3) for x in ax], "grip_half": round(half, 3),
                "grip_radius": round(rg, 4), "sectors_45deg": sectors, "worst_sector_radius": round(worst, 4),
                "min_gap": round(gap, 4), "min_sectors": min_sec, "max_gap": round(max_gap, 4), "reach": round(reach, 4),
                "pass": bool(sectors >= min_sec and gap <= max_gap)})
    if not rep["pass"]:
        rep["why"] = "hand closes on %d of 8 sectors (need %d), nearest hand vertex %.3f off the grip surface (limit %.3f)%s" % (
            sectors, min_sec, gap, max_gap, "" if "--seat" in A else "; --seat finds the finger curl")
    if opt("--save"):
        if rep["pass"]:                                   # only a seat that passes is written, with the rig as it was
            if rig:
                rig.data.pose_position = prev
            bpy.ops.wm.save_as_mainfile(filepath=opt("--save")); rep["saved"] = opt("--save")
        else:
            rep["why"] += "; not saved"
    report(rep)
    sys.exit(0 if rep["pass"] else 1)


def _vec(name):
    return np.array([float(x) for x in need(name).split(",")])


def _kabsch(P, Q):
    """The rigid transform (R, t) taking points P onto Q."""
    cp, cq = P.mean(0), Q.mean(0)
    U, _, Vt = np.linalg.svd((P - cp).T @ (Q - cq))
    d = np.sign(np.linalg.det(Vt.T @ U.T))
    R = Vt.T @ np.diag([1, 1, d]) @ U.T
    return R, cq - R @ cp


def cmd_gripframes():
    """Every frame of every action: the angle between the thumb (a rest-pose direction carried by the hand bone) and the
    weapon's grip-to-tip axis, and, with --off-hand, how far the off hand's closed-fist centre is from the weapon axis."""
    o = target(); rig = rig_of(o)
    hand, wm = need("--hand"), need("--weapon-material")
    def fail(why):
        report({"hand": hand, "pass": False, "why": why}); sys.exit(1)
    if not rig:
        fail("the mesh has no armature")
    off = opt("--off-hand")
    for b in [hand] + ([off] if off else []):
        if b not in rig.data.bones:
            fail("no bone %r in the rig" % b)
    thumb = _vec("--thumb"); thumb /= np.linalg.norm(thumb)
    max_ang = float(opt("--max-angle", 30)); step = int(opt("--step", 1))
    rig.data.pose_position = "REST"; bpy.context.view_layer.update()
    V0 = np.array([(o.matrix_world @ v.co)[:] for v in o.data.vertices])
    weapon, _ = _weapon_and_hand(o, hand, wm)
    if weapon.sum() < 3:
        fail("no weapon vertices (material %r)" % wm)
    S0 = V0[weapon]; c0 = S0.mean(0); ax0 = np.linalg.svd(S0 - c0, full_matrices=False)[2][0]
    tip = _vec("--tip") if opt("--tip") else S0[np.argmax(np.abs((S0 - c0) @ ax0))]
    if (tip - c0) @ ax0 < 0:
        ax0 = -ax0                                        # the axis points at the tip
    oc = _vec("--off-centre") if off else None
    off_tol = float(opt("--off-tol", 0.1))
    def bone_action(a):
        try:
            return any(fc.data_path.startswith("pose.bones[") for fc in a.fcurves)
        except AttributeError:                            # a layered action the legacy fcurves view cannot read: keep it
            return True
    acts = opt("--actions").split(",") if opt("--actions") else [a.name for a in bpy.data.actions if bone_action(a)]
    missing = [a for a in acts if a not in bpy.data.actions]
    if missing:
        fail("no action %s" % ", ".join(missing))
    rw = rig.matrix_world; ad = rig.animation_data or rig.animation_data_create()
    ad.use_nla = False                                    # each action alone, not mixed with NLA strips (not saved)
    rig.data.pose_position = "POSE"
    pose_m = lambda n: np.array(rw @ rig.pose.bones[n].matrix @ rig.data.bones[n].matrix_local.inverted() @ rw.inverted())
    if not acts:
        report({"hand": hand, "pass": False, "why": "no actions to check"}); sys.exit(1)
    worst, off_worst, per = (0.0, None), (0.0, None), {}
    co = np.empty(len(V0) * 3)
    for name in acts:
        act = bpy.data.actions[name]; ad.action = act
        if getattr(act, "slots", None):
            ad.action_slot = act.slots[0]                 # Blender 4.4+: an action animates nothing without its slot
        f0, f1 = (int(round(x)) for x in act.frame_range); wa, wo = 0.0, 0.0
        for f in range(f0, f1 + 1, step):
            bpy.context.scene.frame_set(f)
            me = o.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
            if len(me.vertices) != len(V0):
                fail("a modifier changes the vertex count (%d -> %d); apply or disable it" % (len(V0), len(me.vertices)))
            me.vertices.foreach_get("co", co); o.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh_clear()
            P = co.reshape(-1, 3) @ np.array(o.matrix_world)[:3, :3].T + np.array(o.matrix_world)[:3, 3]
            R, t = _kabsch(S0, P[weapon]); ax = R @ ax0; c = R @ c0 + t
            Mh = pose_m(hand); th = Mh[:3, :3] @ thumb
            ang = float(np.degrees(np.arccos(np.clip(th @ ax / np.linalg.norm(th), -1, 1))))
            wa = max(wa, ang)
            if ang > worst[0]:
                worst = (ang, "%s:%d" % (name, f))
            if off:
                Mo = pose_m(off); p = Mo[:3, :3] @ oc + Mo[:3, 3]; d = (p - c) - ((p - c) @ ax) * ax
                dist = float(np.linalg.norm(d)); wo = max(wo, dist)
                if dist > off_worst[0]:
                    off_worst = (dist, "%s:%d" % (name, f))
        per[name] = {"thumb_max_deg": round(wa, 1)} | ({"off_hand_max": round(wo, 4)} if off else {})
    rep = {"hand": hand, "max_angle": max_ang, "thumb_worst_deg": round(worst[0], 1), "thumb_worst_at": worst[1], "actions": per}
    ok = worst[0] <= max_ang
    if off:
        rep.update({"off_hand": off, "off_tol": off_tol, "off_worst": round(off_worst[0], 4), "off_worst_at": off_worst[1]})
        ok = ok and off_worst[0] <= off_tol
    rep["pass"] = bool(ok)
    report(rep)
    sys.exit(0 if ok else 1)


# ---------------------------------------------------------------- colour bake through emission
CHANNELS = {"albedo": ("Base Color", "sRGB"), "roughness": ("Roughness", "Non-Color"), "metal": ("Metallic", "Non-Color")}


def _emit_bake(kinds):
    """Each kind's Principled input of the high-poly onto LOD0's UVs through EMIT (Cycles' DIFFUSE colour pass is base
    colour x (1 - metallic), which bakes metal parts too dark; emission returns the input as it is), one image per
    texture set, saved as <kind>.png (set i>0: set<i>_<kind>.png), the names the texture phase reads."""
    lo = target()
    hc = bpy.data.collections.get("HIGH")
    hi = bpy.data.objects[opt("--high")] if opt("--high") else next((x for x in hc.objects if x.type == "MESH"), None) if hc else None
    if hi is None:
        raise SystemExit("%s needs --high NAME or a mesh in collection HIGH" % CMD)
    out = Path(need("--out")); out.mkdir(parents=True, exist_ok=True)
    size = int(opt("--size", 2048))
    sc = bpy.context.scene; sc.render.engine = "CYCLES"; sc.cycles.samples = 4
    emit = []
    for m in hi.data.materials:
        nt = m.node_tree
        bs = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
        dst = next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL")
        em = nt.nodes.new("ShaderNodeEmission"); nt.links.new(em.outputs[0], dst.inputs["Surface"])
        sv = nt.nodes.new("ShaderNodeMath"); sv.operation = "ADD"; sv.inputs[1].default_value = 0.0
        emit.append((nt, bs, em, sv))
    hi.hide_set(False); hi.hide_render = False
    mats = [m for m in lo.data.materials if m]
    files = []
    for kind in kinds:
        socket, space = CHANNELS[kind]
        for nt, bs, em, sv in emit:
            for l in list(em.inputs["Color"].links) + list(sv.inputs[0].links):
                nt.links.remove(l)
            src = bs.inputs[socket]
            if src.links and kind != "albedo":       # a scalar input: through a float socket, so a colour link is
                nt.links.new(src.links[0].from_socket, sv.inputs[0])   # converted as the Principled input converts it
                nt.links.new(sv.outputs[0], em.inputs["Color"])
            elif src.links:
                nt.links.new(src.links[0].from_socket, em.inputs["Color"])
            else:
                v = src.default_value
                em.inputs["Color"].default_value = tuple(v) if hasattr(v, "__len__") else (v, v, v, 1.0)
        nodes = []
        for i, m in enumerate(mats):
            im = bpy.data.images.new("%s_%d" % (kind, i), size, size, alpha=False); im.colorspace_settings.name = space
            n = m.node_tree.nodes.new("ShaderNodeTexImage"); n.image = im
            for x in m.node_tree.nodes:
                x.select = False
            n.select = True; m.node_tree.nodes.active = n; nodes.append(n)
        bpy.ops.object.select_all(action="DESELECT")
        hi.select_set(True); lo.select_set(True); bpy.context.view_layer.objects.active = lo
        bpy.ops.object.bake(type="EMIT", use_selected_to_active=True, cage_extrusion=float(opt("--cage", 0.06)),
                            max_ray_distance=float(opt("--ray", 0.12)), margin=8)
        for i, (m, n) in enumerate(zip(mats, nodes)):
            p = out / (("set%d_" % i if i else "") + kind + ".png")
            n.image.filepath_raw = str(p); n.image.file_format = "PNG"; n.image.save(); files.append(str(p))
            m.node_tree.nodes.remove(n)
    report({"high": hi.name, "sets": len(mats), "kinds": list(kinds), "files": files})


def cmd_colbake():
    _emit_bake(["albedo"])


def cmd_pbrbake():
    """The generator's PBR (base colour, roughness, metal) onto the game mesh's UVs: the texture phase's input images."""
    kinds = opt("--kinds", "albedo,roughness,metal").split(",")
    if set(kinds) - set(CHANNELS):
        raise SystemExit("pbrbake --kinds: %s" % ",".join(sorted(CHANNELS)))
    _emit_bake(kinds)


{"islands": cmd_islands, "weights": cmd_weights, "grip": cmd_grip, "gripframes": cmd_gripframes, "colbake": cmd_colbake, "pbrbake": cmd_pbrbake}[CMD]()
