# Stage 2: the new mesh into the approved rig by inverse skinning; sword rigid on R_Wrist.
# Leoric only (a remake onto an existing rig); `clips reapply` (#565) covers re-binding clips.
"""Stage 2 (PREVIEW skin for the owner gate, not the final re-skin): open a copy of the approved master, put the new game
mesh in: pose the rig's right arm to the concept pose (posefit.py), weights carried from the approved mesh posed the same
way, the new mesh brought back to the rig's rest pose by inverse skinning; the new sword rigid on R_Wrist where the
approved sword sat. argv: stage1.blend sword.blend out_master.blend paint_dir"""
import os
import bpy, sys, numpy as np
from mathutils import Matrix, Vector
A = sys.argv[sys.argv.index("--") + 1:]
ST1, SW, OUT, PD = A
R0 = os.environ["LEORIC_WORK"] + "/remake/"
sc = bpy.context.scene
rig = bpy.data.objects["rig"]; old = bpy.data.objects["body"]
FREE = ["R_UpperArm", "R_ForeArm", "R_Wrist"]
p = np.load(R0 + "pose_p.npy")
def rotvec(v):
    v = Vector(v); a = v.length
    return Matrix.Identity(3) if a < 1e-12 else Matrix.Rotation(a, 3, v.normalized())
# pose: world rotation about each free bone's head, composed down the chain (as posefit.py)
rig.data.pose_position = "POSE"
for pb in rig.pose.bones: pb.matrix_basis = Matrix.Identity(4)
bpy.context.view_layer.update()
chain = Matrix.Identity(4)
for i, b in enumerate(FREE):
    bone = rig.data.bones[b]
    h = chain @ bone.head_local            # where the head is after the parents moved (all parents in FREE chain)
    L = Matrix.Translation(bone.head_local) @ rotvec(p[3*i:3*i+3]).to_4x4() @ Matrix.Translation(-bone.head_local)
    chain = chain @ L
    rig.pose.bones[b].matrix = chain @ bone.matrix_local
    bpy.context.view_layer.update()
# the approved mesh in that pose, as a static mesh with its weights
dg = bpy.context.evaluated_depsgraph_get()
ref = bpy.data.objects.new("ref_posed", bpy.data.meshes.new_from_object(old.evaluated_get(dg)))
sc.collection.objects.link(ref)
for g in old.vertex_groups: ref.vertex_groups.new(name=g.name)
for v in old.data.vertices:
    for g in v.groups: ref.vertex_groups[g.group].add([v.index], g.weight, "REPLACE")
# new parts
with bpy.data.libraries.load(ST1) as (fd, td): td.objects = ["lo_body", "lo_head"]
with bpy.data.libraries.load(SW) as (fd, td2): td2.objects = ["sword_lo"]
col0 = old.users_collection[0]
new = []
for o in td.objects:
    col0.objects.link(o); new.append(o)
sword = td2.objects[0]; col0.objects.link(sword)
for o in new:
    for g in old.vertex_groups: o.vertex_groups.new(name=g.name)
    dt = o.modifiers.new("dt", "DATA_TRANSFER"); dt.object = ref; dt.use_vert_data = True
    dt.data_types_verts = {"VGROUP_WEIGHTS"}; dt.vert_mapping = "POLYINTERP_NEAREST"
    dt.layers_vgroup_select_src = "ALL"; dt.layers_vgroup_select_dst = "NAME"
    bpy.context.view_layer.objects.active = o; bpy.ops.object.modifier_apply(modifier="dt")
# the fist: in the concept pose every body vertex around the right hand follows R_Wrist alone, so the hand stays on the
# wrist back in rest (it had been given to the chest by the reach rule below and stayed behind) and the grip can sit in it
wb = rig.pose.bones["R_Wrist"]; fa, fb = wb.head, wb.tail + (wb.tail - wb.head).normalized() * 0.35
FIST_R = 0.40; fist = {}
for o in new[:1]:
    rw = o.vertex_groups.get("R_Wrist") or o.vertex_groups.new(name="R_Wrist"); ids = []
    for v in o.data.vertices:
        ab = fb - fa; t = max(0.0, min(1.0, (v.co - fa).dot(ab) / ab.length_squared))
        if (v.co - (fa + ab * t)).length < FIST_R: ids.append(v.index)
    for i in ids:
        for g in list(o.data.vertices[i].groups): o.vertex_groups[g.group].remove([i])
    rw.add(ids, 1.0, "REPLACE"); fist[o.name] = set(ids); print("FIST", o.name, len(ids))
for o in new:
    # (runs before inverse skinning, so a vertex moved to the chest is carried to rest by the chest, not the arm)
    # cloth behind an arm took that arm's weights from the nearest old surface and flew out as a black panel when the arm
    # moved: anything an arm bone drives from farther than ARM_REACH follows the chest instead
    ARM_REACH = 0.45
    arm = [n for n in ("R_UpperArm", "R_ForeArm", "L_UpperArm", "L_ForeArm") if n in o.vertex_groups]   # wrists keep their fingers
    chest = o.vertex_groups.get("chest") or o.vertex_groups.new(name="chest"); moved = 0
    for v in o.data.vertices:
        if not v.groups: continue
        g = max(v.groups, key=lambda g: g.weight); nm = o.vertex_groups[g.group].name
        if nm not in arm or v.index in fist.get(o.name, ()): continue
        bn = rig.pose.bones[nm]; a0, b0 = bn.head, bn.tail; ab = b0 - a0    # concept pose: before inverse skinning
        t = max(0.0, min(1.0, (v.co - a0).dot(ab) / max(ab.length_squared, 1e-9)))
        if (v.co - (a0 + ab * t)).length > ARM_REACH:
            for gg in list(v.groups): o.vertex_groups[gg.group].remove([v.index])
            chest.add([v.index], 1.0, "REPLACE"); moved += 1
    print("REACH", o.name, "arm-weighted cloth moved to chest", moved)
# inverse skinning: concept pose -> rest
names = [b.name for b in rig.data.bones]
skin = {b.name: (rig.pose.bones[b.name].matrix @ b.matrix_local.inverted()) for b in rig.data.bones}
for o in new:
    gn = {g.index: g.name for g in o.vertex_groups}
    for v in o.data.vertices:
        ws = [(g.weight, gn[g.group]) for g in v.groups if g.weight > 1e-4 and gn[g.group] in skin]
        ws = sorted(ws, reverse=True)[:4]
        s = sum(w for w, _ in ws)
        if s <= 0: continue
        M = Matrix(((0,)*4,)*4)
        for w, n in ws:
            M = M + skin[n] * (w / s)
        v.co = M.inverted() @ v.co
    # keep only the top 4 weights, normalised
    for v in o.data.vertices:
        gs = sorted(((g.weight, g.group) for g in v.groups), reverse=True)
        for w, gi in gs[4:]: o.vertex_groups[gi].remove([v.index])
    print("REPOSED", o.name, len(o.data.vertices))
    if o is new[0]: FC = sum((o.data.vertices[i].co for i in fist[o.name]), Vector()) / max(len(fist[o.name]), 1)   # before any cut reindexes
    # the voxel remesh fused cloth to limbs it only touched (cape to the left forearm, skirt between the thighs): faces whose
    # corners follow bones 3+ steps apart in the hierarchy stretch into flat black panels when the clip moves the limb
    import bmesh
    def chain(n):
        out = []; b = rig.data.bones.get(n)
        while b: out.append(b.name); b = b.parent
        return out
    LIMB = ("UpperArm", "ForeArm", "Wrist", "Thigh", "Calf", "Foot", "kneePad", "armPad")
    def hops(x, y):
        # only a limb moves away from what it is fused to; spine, deadSpine, neck and helmet bones move together in the clips
        if not any(k in x or k in y for k in LIMB): return 0
        cx, cy = chain(x), chain(y); com = next((n for n in cx if n in cy), None)
        return 99 if com is None else cx.index(com) + cy.index(com)
    # a vertex's minor weights on bones far from its main one (hand and thigh both, where the arm hung at the hip) pull it
    # into a sliver between the two once the clip moves them apart: keep only weights within 2 hops of the main bone
    gname = {g.index: g.name for g in o.vertex_groups}; trimmed = 0
    for v in o.data.vertices:
        if len(v.groups) < 2: continue
        main = gname[max(v.groups, key=lambda g: g.weight).group]
        far = [g.group for g in v.groups if hops(main, gname[g.group]) >= 3]
        for gi in far: o.vertex_groups[gi].remove([v.index])
        trimmed += bool(far)
        tot = sum(g.weight for g in v.groups)
        for g in v.groups: g.weight /= tot
    print("TRIMMED", o.name, trimmed)
    dom = {}
    for v in o.data.vertices:
        if v.groups: dom[v.index] = o.vertex_groups[max(v.groups, key=lambda g: g.weight).group].name
    bm = bmesh.new(); bm.from_mesh(o.data); cut = []; pairs = {}
    for f in bm.faces:
        ns = {dom.get(v.index) for v in f.verts} - {None}
        if len(ns) > 1 and max(hops(x, y) for x in ns for y in ns) >= 3: cut.append(f); pairs[tuple(sorted(ns))] = pairs.get(tuple(sorted(ns)), 0) + 1
    bmesh.ops.delete(bm, geom=cut, context="FACES"); bm.to_mesh(o.data); bm.free()
    print("BRIDGES", o.name, "faces cut", len(cut), sorted(pairs.items(), key=lambda x: -x[1])[:8])
for pb in rig.pose.bones: pb.matrix_basis = Matrix.Identity(4)
rig.data.pose_position = "REST"; bpy.context.view_layer.update()
bpy.data.objects.remove(ref)
# sword where the approved one sat, rigid on R_Wrist
ax = Vector((0.647, -0.758, 0.087)).normalized(); c = Vector((-1.46, -2.1, 4.58)); u1 = Vector((-0.491, -0.501, -0.713))
X = (u1 - u1.dot(ax) * ax).normalized(); Z = -ax; Y = Z.cross(X)
G = c - 0.6 * ax
# seat the grip (sword frame z -0.22..0.33 along Z) on the fist's centre in rest
fc = FC
G_old = G.copy(); G = fc - Z * 0.055
print("GRIP moved by %.3f, fist centre" % (G - G_old).length, tuple(round(x, 3) for x in fc))
sword.matrix_world = Matrix(((X.x, Y.x, Z.x, G.x), (X.y, Y.y, Z.y, G.y), (X.z, Y.z, Z.z, G.z), (0, 0, 0, 1)))
bpy.context.view_layer.objects.active = sword; sword.select_set(True)
bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
vg = sword.vertex_groups.new(name="R_Wrist"); vg.add(list(range(len(sword.data.vertices))), 1.0, "REPLACE")
if not sword.data.uv_layers:
    bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=1.15, island_margin=0.004); bpy.ops.object.mode_set(mode="OBJECT")
# materials: one texture set each (body, head, sword)
def mat(name, setn):
    mt = bpy.data.materials.new(name); mt.use_nodes = True; nt = mt.node_tree
    bs = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    def tex(kind, cs):
        n = nt.nodes.new("ShaderNodeTexImage"); n.image = bpy.data.images.load(PD + "/%s_%s.png" % (setn, kind))
        n.image.colorspace_settings.name = cs; return n
    a = tex("albedo", "sRGB"); nt.links.new(a.outputs["Color"], bs.inputs["Base Color"])
    nm = nt.nodes.new("ShaderNodeNormalMap"); nn = tex("normal", "Non-Color")
    nt.links.new(nn.outputs["Color"], nm.inputs["Color"]); nt.links.new(nm.outputs["Normal"], bs.inputs["Normal"])
    o = tex("orm", "Non-Color"); o.name = "orm"
    return mt
for o, setn in ((new[0], "body"), (new[1], "head"), (sword, "sword")):
    o.data.materials.clear(); o.data.materials.append(mat("leoric_" + setn, setn))
    for f in o.data.polygons: f.material_index = 0
    o.parent = rig
    if not any(m.type == "ARMATURE" for m in o.modifiers):
        am = o.modifiers.new("Armature", "ARMATURE"); am.object = rig
# replace the approved mesh
oldname = old.name
bpy.data.objects.remove(old)
bpy.ops.object.select_all(action="DESELECT")
for o in (new[0], new[1], sword): o.select_set(True)
bpy.context.view_layer.objects.active = new[0]
bpy.ops.object.join(); new[0].name = oldname
bpy.ops.object.shade_smooth()
print("MASTER", new[0].name, len(new[0].data.polygons), "faces", len(new[0].data.vertices), "verts", [m.name for m in new[0].data.materials])
bpy.ops.wm.save_as_mainfile(filepath=OUT)
