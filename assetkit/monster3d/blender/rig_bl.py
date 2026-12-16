"""Blender side of the rig fit (numpy side: assetkit/monster3d/rigfit.py, which holds the classification schema).

  blender -b <rig.blend> -noaudio --python rig_bl.py -- <rig.json> <mesh.npz> <work dir> [--tris 40000] [--absent wing,tail] [--fit refine.json]

rig.blend is made by author_bl.py rig from rig.json (`author rig`). mesh.npz holds `verts` (n, 3) and `faces` (m, 3 or 4)
in Blender space: z up, the monster facing -y, +x its left, feet at the donor's scale or any (the fit scales to the mesh).
The armature is fitted to the mesh (bones keep their roll via align_roll), the mesh is skinned by bone heat to the fitted
bones only (islands bone heat skips take their nearest vertex's weights; a vertex it gives to a limb but outside
every limb's part, rigfit.regions, or to the jaw or tongue but outside the head below their hinge, rigfit.mouth_region, goes to the nearest
trunk bone). --absent names the chain roles the monster does
not have (the spec's anatomy); those donor chains stay at rest. The work folder gets:
  classification.json, landmarks.json, joints.json (head/tail per bone), gate.json (the weight gate, see rigfit.weight_gate,
  plus the share of joint heads inside the mesh, and each snap: how far a weighted joint moved to get inside, over the body height;
  a move over rigfit.SNAP_CAP fails the gate), overlay.png (front and side, joints over the mesh), stress.png
  (rest and stress pose side by side, front view), fit.blend (the fitted master with the skinned mesh in LOD0).
Exit code 1 when the weight gate fails.
"""
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from assetkit.monster3d import bvh_props, rigfit


def apply_mesh_props(body, matches, dominant):
    """Replace affected rows only and verify Blender's stored weights."""
    vs = body.data.vertices
    affected = np.flatnonzero(np.logical_or.reduce([m.assigned | m.guarded for m in matches])).tolist()

    def read_weights():
        return {i: {body.vertex_groups[g.group].name: g.weight for g in vs[i].groups} for i in affected}

    original = read_weights()
    weights = original.copy()
    bvh_props.assign_rigid(weights, matches)
    for i, row in weights.items():
        if row != original[i]:
            for name in original[i]:
                body.vertex_groups[name].remove([i])
            for name, weight in row.items():
                (body.vertex_groups.get(name) or body.vertex_groups.new(name=name)).add([i], weight, "REPLACE")
    actual = read_weights()
    for i, row in actual.items():
        dominant[i] = max(row, key=row.get) if row else None
    return [bvh_props.report(actual, m) for m in matches]


def main():
    a = sys.argv[sys.argv.index("--") + 1:]
    rig_json, mesh_npz, work = a[0], a[1], Path(a[2])
    tris = int(a[a.index("--tris") + 1]) if "--tris" in a else 0
    absent = tuple(a[a.index("--absent") + 1].split(",")) if "--absent" in a else ()
    fit_path = Path(a[a.index("--fit") + 1]) if "--fit" in a else None
    fit = json.loads(fit_path.read_text(encoding="utf-8")) if fit_path else {}
    work.mkdir(parents=True, exist_ok=True)
    rig = json.loads(Path(rig_json).read_text())
    z = np.load(mesh_npz)
    me = bpy.data.meshes.new("body")
    me.from_pydata(z["verts"].tolist(), [], z["faces"].tolist())
    me.shade_smooth()   # from_pydata faces are flat: the export would split every corner (3 vertices per triangle)
    me.update()
    body = bpy.data.objects.new("body", me)
    bpy.data.collections["LOD0"].objects.link(body)
    if tris and len(me.polygons) > tris:
        bpy.context.view_layer.objects.active = body
        body.select_set(True)
        dec = body.modifiers.new("dec", "DECIMATE")
        dec.ratio = tris / len(me.polygons)
        bpy.ops.object.modifier_apply(modifier="dec")
    V = np.array([v.co[:] for v in body.data.vertices])

    tree = BVHTree.FromObject(body, bpy.context.evaluated_depsgraph_get())

    def inside(p):   # ray parity along three axes, majority
        votes = 0
        for d in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
            hits, o = 0, Vector(p)
            for _ in range(64):
                loc = tree.ray_cast(o, Vector(d))[0]
                if loc is None:
                    break
                hits, o = hits + 1, loc + Vector(d) * 1e-5
            votes += hits % 2
        return votes >= 2

    def snap(p):   # a joint outside the mesh goes just inside the nearest surface point (the caller caps and reports it)
        if inside(p):
            return p
        loc, nrm = tree.find_nearest(Vector(p))[:2]
        if loc is None:
            return p
        d = -nrm if inside(loc - nrm * 1e-3) else nrm
        return np.array(loc + d * 0.005 * (V[:, 2].max() - V[:, 2].min()))

    cls = rigfit.classify(rig)
    moves = {}
    try:
        lm = rigfit.measure_landmarks(V, rig, cls, absent, fit.get("joints"), fit.get("props", ()),
                                      prop_dir=fit_path.parent if fit_path else ".", blender=True)
        joints = rigfit.fit_joints(rig, cls, lm, V, snap, moves)
        matches = bvh_props.match_props(V, lm.get("props", ()), joints, blender=True)
    except (ValueError, OSError) as e:   # a fit the mesh cannot carry (no head for the jaw): fail the gate with the reason
        (work / "gate.json").write_text(json.dumps({"pass": False, "error": str(e)}, indent=1))
        print("RIGFIT gate", json.dumps({"pass": False, "error": str(e)}))
        sys.exit(1)
    for name, obj in (("classification", cls), ("landmarks", lm), ("joints", joints)):
        (work / (name + ".json")).write_text(json.dumps(obj, indent=1))

    # fit the armature, each bone keeping its roll as close to the donor's as the new direction allows
    arm = bpy.data.objects["rig"]
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    for n, j in joints.items():
        b = arm.data.edit_bones[n]
        z_axis = b.z_axis.copy()
        b.use_connect = False
        b.head, b.tail = Vector(j["head"]), Vector(j["tail"])
        b.align_roll(z_axis)
    bpy.ops.object.mode_set(mode="OBJECT")

    # bone heat to the fitted bones only, then nearest-vertex weights for the islands it skips
    wb = set(rigfit.weighted_bones(cls, lm))
    keep = {b.name: b.use_deform for b in arm.data.bones}
    for b in arm.data.bones:
        b.use_deform = b.name in wb
    bpy.ops.object.select_all(action="DESELECT")
    body.select_set(True)
    arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.parent_set(type="ARMATURE_AUTO")
    for b in arm.data.bones:
        b.use_deform = keep[b.name]
    vs = body.data.vertices
    bare = [v.index for v in vs if not any(g.weight > 1e-4 for g in v.groups)]
    if bare and len(bare) < len(vs):   # nothing weighted at all (no chain found): the gate fails on it below
        from mathutils.kdtree import KDTree
        sb = set(bare)
        kd = KDTree(len(vs) - len(bare))
        for v in vs:
            if v.index not in sb:
                kd.insert(v.co, v.index)
        kd.balance()
        for i in bare:
            for g in vs[kd.find(vs[i].co)[1]].groups:
                body.vertex_groups[g.group].add([i], g.weight, "REPLACE")
    # what the export keeps: the top 4 weights per vertex, normalised (so the gate and stress.png show what ships)
    bpy.context.view_layer.objects.active = body
    bpy.ops.object.vertex_group_limit_total(group_select_mode="ALL", limit=4)
    bpy.ops.object.vertex_group_normalize_all(group_select_mode="ALL", lock_active=False)
    for box, end in rigfit.prop_bones(cls, lm, joints):   # a held prop follows the hand alone
        for i in np.nonzero(((V >= box[0]) & (V <= box[1])).all(axis=1))[0].tolist():
            for g in list(vs[i].groups):
                body.vertex_groups[g.group].remove([i])
            (body.vertex_groups.get(end) or body.vertex_groups.new(name=end)).add([i], 1.0, "REPLACE")
    names = {g.index: g.name for g in body.vertex_groups}
    dominant = [names[max(v.groups, key=lambda g: g.weight).group] if v.groups else None for v in vs]
    # a vertex skinned to a limb but outside every limb's part (a shell over the thighs), or to the jaw or tongue but
    # outside the head below their hinge (a front shell, the skull), goes to the nearest trunk bone
    part = rigfit.regions(V, cls, lm, joints, matches=matches)
    trunk = next(ch for ch in cls["chains"] if ch["role"] == "axial")
    tb = [n for n in trunk["bones"] if n in wb]
    mouth = rigfit.mouth_bones(cls, lm)
    jawok = rigfit.mouth_region(V, lm, trunk["id"]) if mouth else np.zeros(len(V), bool)
    fix = [i for i, d in enumerate(dominant) if d and (d in mouth and not jawok[i] or part[i] == trunk["id"]
           and cls["bones"][d]["chain"] not in (None, trunk["id"]))]
    mouth_fix = sum(dominant[i] in mouth for i in fix)
    if fix and tb:
        D = np.array([rigfit._seg_dist(V[fix], np.array(joints[n]["head"]), np.array(joints[n]["tail"])) for n in tb])
        for i, k in zip(fix, D.argmin(axis=0)):
            for g in list(vs[i].groups):
                body.vertex_groups[g.group].remove([i])
            (body.vertex_groups.get(tb[k]) or body.vertex_groups.new(name=tb[k])).add([i], 1.0, "REPLACE")
            dominant[i] = tb[k]
    # bone heat may give the jaw nothing at the mouth (a small skull under a crown): the mouth front below the hinge
    # then goes to the jaw, so it can open
    jaw = next((n for n, cid in mouth.items() if cid == trunk["id"] and "jaw" in rigfit.words(n)), None)
    jaw_filled = 0
    if jaw:
        front = np.flatnonzero(rigfit._mouth(V, lm, trunk["id"])[3] & jawok).tolist()
        if not any(dominant[i] in mouth for i in front):
            for i in front:
                for g in list(vs[i].groups):
                    body.vertex_groups[g.group].remove([i])
                (body.vertex_groups.get(jaw) or body.vertex_groups.new(name=jaw)).add([i], 1.0, "REPLACE")
                dominant[i] = jaw
            jaw_filled = len(front)
    # Mesh props run last. Audit actual groups after all corrections.
    if matches:
        reports = apply_mesh_props(body, matches, dominant)
    gate = rigfit.weight_gate(V, dominant, cls, lm, joints, moves, matches=matches)
    if matches:
        gate["props"] = reports
        if any(not r["assigned_count"] or r["split_verts"] or r["leaked_guard_verts"] for r in gate["props"]):
            gate["pass"] = False
            gate["error"] = (gate.get("error", "") + " Check empty, split or leaking mesh props in gate.json").strip()
    gate["jaw_filled"] = jaw_filled
    gate["trunk_filled"] = len(fix) - mouth_fix if tb else 0
    gate["mouth_filled"] = mouth_fix if tb else 0
    gate["islands_filled"] = len(bare) if len(bare) < len(vs) else 0
    if vs and len(bare) == len(vs):
        gate.setdefault("error", "bone heat weighted no vertex (joints outside a thin mesh, or the donor does not match)")
    gate["max_influences"] = max((len(v.groups) for v in vs), default=0)

    present = {i for i, e in lm["chains"].items() if e["present"]}
    heads = [n for n in wb if (cls["bones"][n]["chain"] or cls["bones"][n]["follows"]) in present]
    ins = {n: inside(joints[n]["head"]) for n in heads}
    gate["joints_inside"] = round(sum(ins.values()) / max(len(heads), 1), 3)
    gate["joints_inside_by_chain"] = {}
    for n, ok in ins.items():
        k = cls["bones"][n]["chain"] or cls["bones"][n]["follows"]
        t = gate["joints_inside_by_chain"].setdefault(k, [0, 0])
        t[0] += ok
        t[1] += 1
    gate["joints_outside"] = sorted(n for n, ok in ins.items() if not ok)
    (work / "gate.json").write_text(json.dumps(gate, indent=1))
    rigfit.draw(work / "overlay.png", V, {n: joints[n] for n in wb}, cls, panel_w=480)

    # stress pose: arms/wings swing out, legs kick forward, the head turns; rendered front view next to rest
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="POSE")
    for ch in cls["chains"]:
        if not lm["chains"][ch["id"]]["present"] or ch["role"] == "tail":
            continue
        sgn = -1 if ch["side"] == "R" else 1
        axis, ang = {"arm": ((0, 1, 0), -50 * sgn), "wing": ((0, 1, 0), -30 * sgn), "leg": ((1, 0, 0), -35),
                     "axial": ((0, 0, 1), 25)}[ch["role"]]
        neck = [n for n in ch["bones"] if "neck" in rigfit.words(n)]
        pb = arm.pose.bones[(neck or [ch["root"]])[0] if ch["role"] == "axial" else ch["root"]]
        h = arm.matrix_world @ pb.head
        rot = Matrix.Translation(h) @ Matrix.Rotation(math.radians(ang), 4, axis) @ Matrix.Translation(-h)
        pb.matrix = rot @ pb.matrix
        bpy.context.view_layer.update()
    bpy.ops.object.mode_set(mode="OBJECT")
    ev = body.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
    S = np.array([v.co[:] for v in ev.vertices])
    both = np.concatenate([V, S + [(V[:, 0].max() - V[:, 0].min()) * 1.6, 0, 0]])
    rigfit.draw(work / "stress.png", both, {}, None, axes=(0,), panel_w=1280)
    for pb in arm.pose.bones:   # fit.blend keeps the rest pose: bakes and clips start from the bind, not the stress pose
        pb.matrix_basis.identity()
    bpy.ops.wm.save_as_mainfile(filepath=str(work / "fit.blend"))
    print("RIGFIT gate", json.dumps(gate))
    if not gate["pass"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
