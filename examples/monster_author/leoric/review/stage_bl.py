# Stage gate renders 1 to 5, one fixed camera, light and background: 4 views plus close-ups.
# Leoric only (its parts, transforms, views); general form becomes `review stages` (#564).
"""Quality-loss stages 1-5 in Blender, one fixed camera / light / background for all.
blender -b -P stage_bl.py -- <stage 1..5> <out dir>   -> stage<N>_<name>_<view>.png (front, side, tq, back, head, chest, hilt)"""
import os
import bpy, sys, math, numpy as np
from mathutils import Matrix, Vector
A = sys.argv[sys.argv.index("--") + 1:]
N, OUT = int(A[0]), A[1]
R0 = os.environ["LEORIC_WORK"] + "/remake/"
NAMES = {1: "raw", 2: "assembled", 3: "gamemesh", 4: "baked", 5: "gentex"}
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
def load(path, names):
    with bpy.data.libraries.load(path) as (fd, td): td.objects = list(names)
    for o in td.objects: sc.collection.objects.link(o)
    return td.objects
def xform(o, f):
    x = np.load(R0 + f); s, R, t = float(x["s"]), x["R"], x["t"]
    o.matrix_world = Matrix([[*(s * R[i]), t[i]] for i in range(3)] + [[0, 0, 0, 1]]) @ o.matrix_world
def glb(f, xf):
    before = set(sc.objects); bpy.ops.import_scene.gltf(filepath=R0 + f)
    for o in set(sc.objects) - before:
        if o.type == "MESH" and o.parent is None: xform(o, xf)
# the sword as it sits in the concept pose: rest placement (build2) carried by the fitted arm pose (posefit / build2)
rig = load(os.environ["LEORIC_WORK"] + "/master.remake.blend", ["rig"])[0]
p = np.load(R0 + "pose_p.npy"); chain = Matrix.Identity(4)
def rotvec(v):
    v = Vector(v); a = v.length
    return Matrix.Identity(3) if a < 1e-12 else Matrix.Rotation(a, 3, v.normalized())
for i, b in enumerate(["R_UpperArm", "R_ForeArm", "R_Wrist"]):
    hl = rig.data.bones[b].head_local
    chain = chain @ Matrix.Translation(hl) @ rotvec(p[3*i:3*i+3]).to_4x4() @ Matrix.Translation(-hl)
bpy.data.objects.remove(rig)
ax = Vector((0.647, -0.758, 0.087)).normalized(); c = Vector((-1.46, -2.1, 4.58)); u1 = Vector((-0.491, -0.501, -0.713))
X = (u1 - u1.dot(ax) * ax).normalized(); Z = -ax; Y = Z.cross(X); G = c - 0.6 * ax
SW = chain @ Matrix(((X.x, Y.x, Z.x, G.x), (X.y, Y.y, Z.y, G.y), (X.z, Y.z, Z.z, G.z), (0, 0, 0, 1)))
print("GRIP", (SW @ Vector((0, 0, 0))).to_tuple(3), "TIP", (SW.to_3x3() @ Vector((0, 0, -1))).to_tuple(3))
if N == 0: sys.exit(0)
def sword(name):
    o = load(R0 + "sword2/sword_baked.blend", [name])[0]; o.matrix_world = SW @ o.matrix_world; return o
def mat(name, col=None, nrm=None, ao=None, gamma=False, grey=0.55):
    m = bpy.data.materials.new(name); m.use_nodes = True; nt = m.node_tree; bs = nt.nodes["Principled BSDF"]
    bs.inputs["Roughness"].default_value = 0.6
    def img(path, noncol):
        n = nt.nodes.new("ShaderNodeTexImage"); n.image = bpy.data.images.load(path)
        if noncol: n.image.colorspace_settings.name = "Non-Color"
        return n
    base = None
    if col:
        base = img(col, gamma)                         # a linear bake shown as-is (gamma: stored linear, read raw)
        if gamma:
            g = nt.nodes.new("ShaderNodeGamma"); g.inputs[1].default_value = 1.0
            nt.links.new(base.outputs[0], g.inputs[0]); base = g
    if ao:
        a = img(ao, True); mx = nt.nodes.new("ShaderNodeMix"); mx.data_type = "RGBA"; mx.blend_type = "MULTIPLY"
        mx.inputs[0].default_value = 1.0
        if base: nt.links.new(base.outputs[0], mx.inputs[6])
        else: mx.inputs[6].default_value = (grey, grey, grey, 1)
        nt.links.new(a.outputs[0], mx.inputs[7]); base = mx; base.outputs[0].hide = True
    if base: nt.links.new(base.outputs[2] if base.type == "MIX" else base.outputs[0], bs.inputs["Base Color"])
    else: bs.inputs["Base Color"].default_value = (grey, grey, grey, 1)
    if nrm:
        n = img(nrm, True); nm = nt.nodes.new("ShaderNodeNormalMap")
        nt.links.new(n.outputs[0], nm.inputs[1]); nt.links.new(nm.outputs[0], bs.inputs["Normal"])
    return m
def setmat(o, m):
    o.data.materials.clear(); o.data.materials.append(m)
    for pl in o.data.polygons: pl.material_index = 0
grey = mat("clay")
if N == 1:
    glb("body1536_tex.glb", "tb_xf.npz"); glb("head1536_tex.glb", "th_xf.npz"); sword("sword_hi")
    for o in sc.objects:
        if o.type == "MESH": setmat(o, grey)
elif N == 2:
    load(R0 + "stage1.blend", ["hi"]); sword("sword_hi")
    for o in sc.objects:
        if o.type == "MESH": setmat(o, grey)
else:
    lo = load(R0 + "stage1.blend", ["lo_body", "lo_head"]); sw = sword("sword_lo")
    tris = sum(sum(len(pl.vertices) - 2 for pl in o.data.polygons) for o in (*lo, sw))
    print("TRIS", tris, [len(o.data.polygons) for o in (*lo, sw)])
    for o, s in ((lo[0], "body"), (lo[1], "head"), (sw, "sword")):
        for pl in o.data.polygons: pl.use_smooth = True
        if N == 3: setmat(o, grey)
        AO = R0 + ("sword2/bake/sword_ao.png" if s == "sword" else "bake/%s_ao.png" % s)
        if N == 4: setmat(o, mat(s, None, R0 + "final/%s_normal.png" % s, AO))
        elif N == 5: setmat(o, mat(s, R0 + "final/%s_albedo.png" % s, R0 + "final/%s_normal.png" % s, AO))  # the generator texture, final
# fixed camera, light and background (the same numbers for every stage)
CTR, EXT = Vector((0.0, 0.0, 3.85)), 9.6
CLOSE = {"head": (Vector((0.45, -0.3, 7.45)), 2.0, (0, -1, 0)), "chest": (Vector((0.35, -0.3, 6.0)), 2.6, (0, -1, 0)),
         "hilt": (Vector((-1.32, -1.46, 4.55)), 2.6, (0.25, -1, 0.1))}
try: sc.render.engine = "BLENDER_EEVEE_NEXT"
except TypeError: sc.render.engine = "BLENDER_EEVEE"
sc.view_settings.view_transform = "Standard"
sc.render.resolution_x = sc.render.resolution_y = 1024
sc.world = bpy.data.worlds.new("w"); sc.world.use_nodes = True
bg = sc.world.node_tree.nodes["Background"]; bg.inputs[0].default_value = (0.023, 0.023, 0.027, 1); bg.inputs[1].default_value = 1.0
amb = bpy.data.objects.new("amb", bpy.data.lights.new("amb", "SUN")); amb.data.energy = 0.0
sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN")); sun.data.energy = 3.2; sc.collection.objects.link(sun)
sun.rotation_euler = Vector((-0.45, -0.8, 0.55)).normalized().to_track_quat("Z", "Y").to_euler()
fill = bpy.data.objects.new("fill", bpy.data.lights.new("fill", "SUN")); fill.data.energy = 1.2; sc.collection.objects.link(fill)
fill.rotation_euler = Vector((0.6, 0.5, 0.2)).normalized().to_track_quat("Z", "Y").to_euler()
for o in (sun, fill): o.data.angle = 0.2
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam")); sc.collection.objects.link(cam); sc.camera = cam
cam.data.type = "ORTHO"; cam.data.clip_end = 100
def shot(ctr, ext, d, tag):
    d = Vector(d).normalized(); cam.location = ctr + d * 30; cam.data.ortho_scale = ext
    cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
    sc.render.filepath = "%s/stage%d_%s_%s.png" % (OUT, N, NAMES[N], tag); bpy.ops.render.render(write_still=True)
for tag, d in (("front", (0, -1, 0)), ("side", (1, 0, 0)), ("tq", (0.7, -0.7, 0)), ("back", (0, 1, 0))):
    shot(CTR, EXT, d, tag)
for tag, (ctr, ext, d) in CLOSE.items():
    shot(ctr, ext, d, tag)
