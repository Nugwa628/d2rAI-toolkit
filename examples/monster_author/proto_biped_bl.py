"""A crude, original test monster for the authored-monster route: capsules on a donor skeleton, flat colours, simple
keyed clips. It proves the pipeline (both renderers, every mode, timing) before any real art is made.

  blender -b <rig.blend> -noaudio --python proto_biped_bl.py -- <out.blend> [--profile megademon1]

<rig.blend> comes from `author_bl.py rig`. The profile names the donor's bones for the spine, legs, arms and head.
"""
import math
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector

PROFILES = {
    "megademon1": {
        "spine": ["pelvis", "DemonSpine_spine0", "DemonSpine_spine1", "DemonSpine_spine3", "chest", "DemonNeck_neck0",
                  "DemonNeck_neck1", "DemonNeck_neck2"],
        "head": "DemonNeck_neck2",
        "cog": "cog",
        "leg": ["{s}_DemonLeg_Thigh", "{s}_DemonLeg_Calf", "{s}_DemonLeg_Ankle", "{s}_DemonLeg_Foot", "{s}_DemonLeg_Ball",
                "{s}_DemonLeg_Toe_END"],
        "arm": ["{s}_DemonClav_Clavicle", "{s}_DemonArm_UpperArm", "{s}_DemonArm_ForeArm", "{s}_DemonArm_Wrist",
                "{s}_DemonArm_Wrist_END"],
        "radius": {"spine": 0.9, "head": 1.0, "leg": [0.55, 0.42, 0.3, 0.25, 0.2], "arm": [0.35, 0.38, 0.3, 0.32]},
    },
}
COLOURS = [(150, 40, 35), (90, 25, 30), (200, 150, 90), (60, 60, 70), (230, 200, 60)]   # skin, dark, horn, cloth, eyes


def tile_uv(k):
    """UV centre of colour tile k in a 1 x len(COLOURS) strip."""
    return ((k + 0.5) / len(COLOURS), 0.5)


def capsule(bm, a, b, r, group, colour, groups, uv_layer):
    d = b - a
    n = d.length
    if n < 1e-4:
        return
    rot = d.to_track_quat("Z", "Y").to_matrix().to_4x4()
    m = Matrix.Translation(a) @ rot
    res = bmesh.ops.create_cone(bm, cap_ends=True, segments=12, radius1=r, radius2=r * 0.85, depth=n,
                                matrix=m @ Matrix.Translation((0, 0, n / 2)))
    sph = bmesh.ops.create_uvsphere(bm, u_segments=12, v_segments=8, radius=r, matrix=Matrix.Translation(a))
    for v in res["verts"] + sph["verts"]:
        groups[v] = group
    for f in {f for v in res["verts"] + sph["verts"] for f in v.link_faces}:
        for lp in f.loops:
            lp[uv_layer].uv = tile_uv(colour)


def build_mesh(rig, prof):
    rest = {b.name: b.head_local.copy() for b in rig.data.bones}
    bm = bmesh.new()
    uv_layer = bm.loops.layers.uv.new("UVMap")
    groups = {}
    sp = [n for n in prof["spine"] if n in rest]
    for a, b in zip(sp, sp[1:]):
        capsule(bm, rest[a], rest[b], prof["radius"]["spine"], a, 0, groups, uv_layer)
    for s in ("L", "R"):
        leg = [n.format(s=s) for n in prof["leg"]]
        for k, (a, b) in enumerate(zip(leg, leg[1:])):
            capsule(bm, rest[a], rest[b], prof["radius"]["leg"][k], a, 1 if k < 2 else 2, groups, uv_layer)
        arm = [n.format(s=s) for n in prof["arm"]]
        for k, (a, b) in enumerate(zip(arm, arm[1:])):
            capsule(bm, rest[a], rest[b], prof["radius"]["arm"][k], a, 0 if k < 3 else 2, groups, uv_layer)
    head = rest[prof["head"]]
    hs = bmesh.ops.create_uvsphere(bm, u_segments=16, v_segments=12, radius=prof["radius"]["head"],
                                   matrix=Matrix.Translation(head + Vector((0, -0.2, 0.6))))
    horns = []
    for s in (-1, 1):   # two horns, so facing reads in every direction
        c = bmesh.ops.create_cone(bm, cap_ends=True, segments=8, radius1=0.25, radius2=0.02, depth=1.4,
                                  matrix=Matrix.Translation(head + Vector((0.55 * s, 0.1, 1.5))) @ Matrix.Rotation(-0.5 * s, 4, "Y"))
        horns += c["verts"]
    eyes = []
    for s in (-1, 1):
        e = bmesh.ops.create_uvsphere(bm, u_segments=8, v_segments=6, radius=0.18,
                                      matrix=Matrix.Translation(head + Vector((0.35 * s, -1.05, 0.75))))
        eyes += e["verts"]
    for vs, col in ((hs["verts"], 0), (horns, 2), (eyes, 4)):
        for v in vs:
            groups[v] = prof["head"]
        for f in {f for v in vs for f in v.link_faces}:
            for lp in f.loops:
                lp[uv_layer].uv = tile_uv(col)
    me = bpy.data.meshes.new("proto")
    order = {v: i for i, v in enumerate(bm.verts)}
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new("proto_lod0", me)
    bpy.data.collections["LOD0"].objects.link(ob)
    names = sorted(set(groups.values()))
    vg = {n: ob.vertex_groups.new(name=n) for n in names}
    for v, i in order.items():
        vg[groups[v]].add([i], 1.0, "REPLACE")
    ob.parent = rig
    mod = ob.modifiers.new("rig", "ARMATURE")
    mod.object = rig
    return ob


def material(ob, out_dir):
    img = bpy.data.images.new("proto_albedo", len(COLOURS) * 8, 8)
    px = np.zeros((8, len(COLOURS) * 8, 4), np.float32)
    for k, c in enumerate(COLOURS):
        px[:, k * 8:(k + 1) * 8, :3] = np.array(c) / 255
    px[..., 3] = 1
    img.pixels.foreach_set(px.ravel())
    img.filepath_raw = str(Path(out_dir) / "proto_albedo.png")
    img.file_format = "PNG"
    img.save()
    mt = bpy.data.materials.new("proto")
    mt.use_nodes = True
    nt = mt.node_tree
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    tex.interpolation = "Closest"
    bsdf = nt.nodes["Principled BSDF"]
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.8
    ob.data.materials.append(mt)


# --- clips: world-axis turns about each bone's rest joint (like the donor's own fitted clips) -------------------------

def basis(rig, name, R, shift=Vector()):
    """matrix_basis of a pose bone for a turn R (3x3, armature axes) about its rest head, plus a shift."""
    rb = rig.data.bones[name].matrix_local
    h = rb.translation
    D = Matrix.Translation(h + shift) @ R.to_4x4() @ Matrix.Translation(-h)
    return rb.inverted() @ D @ rb


def aim(rig, a, b, target):
    """The turn that points bone a's rest segment (a -> b) along `target`."""
    hb = rig.data.bones
    return (hb[b].head_local - hb[a].head_local).rotation_difference(Vector(target).normalized()).to_matrix()


def rot(axis, deg):
    return Matrix.Rotation(math.radians(deg), 3, axis)


def key_pose(rig, frame, pose):
    for pb in rig.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.matrix_basis = Matrix.Identity(4)
    for name, mb in pose.items():
        pb = rig.pose.bones[name]
        pb.matrix_basis = mb
    for name in pose:
        pb = rig.pose.bones[name]
        pb.keyframe_insert("rotation_quaternion", frame=frame)
        pb.keyframe_insert("location", frame=frame)


def make_clips(rig, prof):
    S = lambda s, n: n.format(s=s)          # noqa: E731
    leg = {s: [S(s, n) for n in prof["leg"]] for s in "LR"}
    arm = {s: [S(s, n) for n in prof["arm"]] for s in "LR"}
    side = {s: (1 if rig.data.bones[arm[s][1]].head_local.x > 0 else -1) for s in "LR"}
    hang = {s: aim(rig, arm[s][1], arm[s][2], (0.35 * side[s], -0.1, -1)) for s in "LR"}

    def pose(cog=Vector(), lean=0.0, legs=(0, 0), knees=(0, 0), arms=(0, 0), raise_=(0, 0), elbows=(0, 0), fall=0.0):
        P = {}
        P[prof["cog"]] = basis(rig, prof["cog"], rot("X", fall), cog)
        P[prof["spine"][1]] = basis(rig, prof["spine"][1], rot("X", lean))
        for k, s in enumerate("LR"):
            P[leg[s][0]] = basis(rig, leg[s][0], rot("X", legs[k]))
            P[leg[s][1]] = basis(rig, leg[s][1], rot("X", knees[k]))
            P[arm[s][1]] = basis(rig, arm[s][1], rot("X", arms[k]) @ rot("Y", raise_[k] * side[s]) @ hang[s])
            P[arm[s][2]] = basis(rig, arm[s][2], rot("X", elbows[k]))
        return P

    clips = {
        "neutral": [(0, pose()), (12, pose(cog=Vector((0, 0, -0.12)), lean=-4, elbows=(-10, -10))), (24, pose())],
        "walk": [(0, pose(legs=(-28, 24), knees=(0, 30), arms=(25, -25))),
                 (6, pose(cog=Vector((0, 0, 0.12)), legs=(0, 0), knees=(30, 0))),
                 (12, pose(legs=(24, -28), knees=(30, 0), arms=(-25, 25))),
                 (18, pose(cog=Vector((0, 0, 0.12)), legs=(0, 0), knees=(0, 30))),
                 (24, pose(legs=(-28, 24), knees=(0, 30), arms=(25, -25)))],
        "attack1": [(0, pose()), (7, pose(lean=8, arms=(0, 70), raise_=(0, 40), elbows=(0, -60))),
                    (10, pose(lean=-14, arms=(0, -80), elbows=(0, 0))), (20, pose())],
        "skill1": [(0, pose()), (10, pose(lean=10, arms=(-40, -40), raise_=(60, 60), elbows=(-40, -40))),
                   (14, pose(lean=-10, arms=(-85, -85), raise_=(20, 20))), (20, pose())],
        "gethit": [(0, pose()), (4, pose(lean=20, arms=(15, 15), raise_=(30, 30))), (10, pose())],
        "death": [(0, pose()), (8, pose(lean=25, knees=(30, 30), arms=(30, 30))),
                  (22, pose(cog=Vector((0, -1.0, -3.2)), fall=80, arms=(60, 60), raise_=(40, 40))),
                  (30, pose(cog=Vector((0, -1.2, -3.6)), fall=88, arms=(70, 70), raise_=(50, 50)))],
        "dead": [(0, pose(cog=Vector((0, -1.2, -3.6)), fall=88, arms=(70, 70), raise_=(50, 50))),
                 (1, pose(cog=Vector((0, -1.2, -3.6)), fall=88, arms=(70, 70), raise_=(50, 50)))],
    }
    rig.animation_data_create()
    for name, keys in clips.items():
        act = bpy.data.actions.new(name)
        act.use_fake_user = True
        rig.animation_data.action = act
        for f, P in keys:
            key_pose(rig, f, P)
    rig.animation_data.action = bpy.data.actions["neutral"]


def main():
    a = sys.argv[sys.argv.index("--") + 1:]
    out = Path(a[0]).resolve()
    prof = PROFILES[a[a.index("--profile") + 1] if "--profile" in a else "megademon1"]
    rig = bpy.data.objects["rig"]
    ob = build_mesh(rig, prof)
    material(ob, out.parent)
    make_clips(rig, prof)
    bpy.ops.wm.save_as_mainfile(filepath=str(out))
    print("proto: %d vertices -> %s" % (len(ob.data.vertices), out))


main()
