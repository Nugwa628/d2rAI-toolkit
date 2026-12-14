# Stage 1: graft cuts (body skull/neck/hair, head's pauldron bits), game meshes, UVs, normal and AO bakes.
# Leoric only for the cut regions; the reduction and bake are the texture phase's job for new runs.
"""Stage 1: high poly (TRELLIS.2 1536 body, aligned to the approved rig's frame) -> game mesh (decimated), texture sets
(body, head+crown), UVs and bakes (normal, AO, concept colour) at 2048. argv: out.blend tris_body tris_head"""
import os
import bpy, bmesh, sys, math, numpy as np
from mathutils import Matrix, Vector
A = sys.argv[sys.argv.index("--") + 1:]
OUT, TB, TH = A[0], int(A[1]), int(A[2])
MINPART = int(A[3]) if len(A) > 3 else 300
VOX = {"lo_body": float(A[4]) if len(A) > 4 else 0.012, "lo_head": float(A[5]) if len(A) > 5 else 0.008}
R0 = os.environ["LEORIC_WORK"] + "/remake/"
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
bpy.ops.import_scene.gltf(filepath=R0 + "body1536_tex.glb")
hi = [o for o in sc.objects if o.type == "MESH"][0]; hi.name = "hi"
xf = np.load(R0 + "tb_xf.npz"); s, R, t = float(xf["s"]), xf["R"], xf["t"]
hi.matrix_world = Matrix([[*(s * R[i]), t[i]] for i in range(3)] + [[0, 0, 0, 1]]) @ hi.matrix_world
bpy.context.view_layer.objects.active = hi; hi.select_set(True)
bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
# the grip stub the generator left in the fist (the sword is a part of its own)
G = Vector((-1.325, -1.451, 0))
bm = bmesh.new(); bm.from_mesh(hi.data)
kill = [v for v in bm.verts if ((math.hypot(v.co.x - G.x, v.co.y - G.y) < 0.15 and 4.86 < v.co.z < 5.1) or
                                (math.hypot(v.co.x - G.x, v.co.y - G.y) < 0.075 and 4.5 < v.co.z <= 4.86))]
bmesh.ops.delete(bm, geom=kill, context="VERTS")
# drop tiny floating crumbs
bm.to_mesh(hi.data); bm.free()
print("HI", len(hi.data.polygons), "removed stub verts", len(kill))
# --- the head: TRELLIS.2 on the head close-up (crown, skull, hair), aligned by icp_head.py; the body's own head goes
def is_head(co):
    r = math.hypot(co.x - 0.5, co.y + 0.25)     # the skull and jaw below the crown too (else a second jaw shows under the graft)
    # all of the body's own skull, jaw, neck and hair curtain: the grafted head brings the only skull and neck
    return (co.z > 6.95 and r < 0.95) or (co.z > 6.63 and r < 0.55)    # below 6.63 the body's spine carries on from the head's
def face_hsv(o):
    """per-face colour of the generator's own texture at the face's UVs (sRGB as stored): (hue deg, sat, val) arrays"""
    me = o.data; bs = next(n for n in o.data.materials[0].node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    im = bs.inputs["Base Color"].links[0].from_node.image
    W, H = im.size; px = np.empty(W * H * 4, np.float32); im.pixels.foreach_get(px); px = px.reshape(H, W, 4)[..., :3]
    uv = np.empty(len(me.loops) * 2, np.float32); me.uv_layers.active.data.foreach_get("uv", uv); uv = uv.reshape(-1, 2)
    ls = np.empty(len(me.polygons), np.int64); me.polygons.foreach_get("loop_start", ls)
    u = np.clip((uv[ls, 0] % 1) * W, 0, W - 1).astype(int); v = np.clip((uv[ls, 1] % 1) * H, 0, H - 1).astype(int)
    c = px[v, u]; mx = c.max(1); mn = c.min(1); d = np.maximum(mx - mn, 1e-5); r, g, b_ = c.T
    hue = np.where(mx == r, ((g - b_) / d) % 6, np.where(mx == g, (b_ - r) / d + 2, (r - g) / d + 4)) * 60
    return hue, (mx - mn) / np.maximum(mx, 1e-5), mx
def hairlike(h, s, v): return (s < 0.32) & (v > 0.12) & (v < 0.58) & (h > 25) & (h < 70)   # grey-olive hair, darker than bone
def red_or_white(h, s, v): return (((h < 20) | (h > 340)) & (s > 0.35)) | ((v > 0.8) & (s < 0.15))
hue, sat, val = face_hsv(hi)
print("BODY hair-like faces near the neck", int(hairlike(hue, sat, val).sum()), "of", len(hue))
bm = bmesh.new(); bm.from_mesh(hi.data); bm.faces.ensure_lookup_table()
def body_cut(f):
    co = f.calc_center_median(); r = math.hypot(co.x - 0.5, co.y + 0.25); i = f.index
    return (is_head(co) or (6.2 < co.z and r < 0.75 and hairlike(hue[i], sat[i], val[i]))      # the body's hair curtain
            )
bmesh.ops.delete(bm, geom=[f for f in bm.faces if body_cut(f)], context="FACES")
bm.to_mesh(hi.data); bm.free()
bpy.ops.import_scene.gltf(filepath=R0 + "head1536_tex.glb")
hh = [o for o in sc.objects if o.type == "MESH" and o != hi][0]; hh.name = "hi_head"
xf = np.load(R0 + "th_xf.npz"); s, R, t = float(xf["s"]), xf["R"], xf["t"]
hh.matrix_world = Matrix([[*(s * R[i]), t[i]] for i in range(3)] + [[0, 0, 0, 1]]) @ hh.matrix_world
bpy.ops.object.select_all(action="DESELECT"); hh.select_set(True); bpy.context.view_layer.objects.active = hh
bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
hue, sat, val = face_hsv(hh)
bm = bmesh.new(); bm.from_mesh(hh.data); bm.faces.ensure_lookup_table()
def head_cut(f):    # keep the close-up's red neck cloth and medallions (the concept's collar); drop its white pauldron bits
    co = f.calc_center_median(); i = f.index
    r = math.hypot(co.x - 0.5, co.y + 0.25)
    return co.z < 6.30 or (co.z < 6.75 and r > 0.3 and val[i] > 0.6 and sat[i] < 0.18) or         (co.z < 6.85 and r > 0.18 and co.y > -0.25 and val[i] > 0.55 and sat[i] < 0.3
         and not hairlike(hue[i], sat[i], val[i]))     # pale specks at the back of the neck (spine is inside r 0.18)
bmesh.ops.delete(bm, geom=[f for f in bm.faces if head_cut(f)], context="FACES")
bm.to_mesh(hh.data); bm.free()
# --- low poly: welded copies, decimated to budget ------------------------------------------------------------------------
def low(src, name, n):
    o = src.copy(); o.data = src.data.copy(); o.name = name; sc.collection.objects.link(o)
    o.data.materials.clear()
    # a clean, closed surface first: the generator's thin sheets fold over when decimated (a third of the neighbouring
    # faces turned past 90 degrees), and a voxel remesh also gives paper-thin rags and hair a thickness of one voxel
    # the generator's surface is open (two-sided sheets), so it is given a skin first: solidified, then voxelised
    bpy.ops.object.select_all(action="DESELECT"); o.select_set(True); bpy.context.view_layer.objects.active = o
    so = o.modifiers.new("so", "SOLIDIFY"); so.thickness = VOX[name] * 1.6; so.offset = 0.0; so.use_even_offset = False
    bpy.ops.object.modifier_apply(modifier="so")
    rm = o.modifiers.new("rm", "REMESH"); rm.mode = "VOXEL"; rm.voxel_size = VOX[name]; rm.adaptivity = 0.0
    bpy.ops.object.modifier_apply(modifier="rm")
    print("REMESH", name, len(o.data.polygons))
    bm = bmesh.new(); bm.from_mesh(o.data)          # the import split the mesh at the generator's UV charts: weld it
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=2e-4)
    bm.verts.ensure_lookup_table()
    seen = set(); small = []
    for v0 in bm.verts:                             # flyaway crumbs and lone hairs: no room for them in a game mesh
        if v0.index in seen: continue
        comp, stack = [], [v0]; seen.add(v0.index)
        while stack:
            v = stack.pop(); comp.append(v)
            for e in v.link_edges:
                w = e.other_vert(v)
                if w.index not in seen: seen.add(w.index); stack.append(w)
        if len(comp) < MINPART: small += comp
    bmesh.ops.delete(bm, geom=small, context="VERTS")
    print("dropped", len(small), "verts in small parts")
    bm.to_mesh(o.data); bm.free()
    d = o.modifiers.new("dec", "DECIMATE"); d.ratio = n / len(o.data.polygons); d.use_collapse_triangulate = True
    bpy.ops.object.select_all(action="DESELECT"); o.select_set(True); bpy.context.view_layer.objects.active = o
    bpy.ops.object.modifier_apply(modifier="dec")
    for _ in range(3):
        if len(o.data.polygons) <= n * 1.05: break
        d = o.modifiers.new("dec", "DECIMATE"); d.ratio = n / len(o.data.polygons); d.use_collapse_triangulate = True
        bpy.ops.object.modifier_apply(modifier="dec")
    print("LO", name, len(o.data.polygons)); return o
lo = low(hi, "lo_body", TB); head = low(hh, "lo_head", TH)
# one high-poly bake source
bpy.ops.object.select_all(action="DESELECT"); hi.select_set(True); hh.select_set(True); bpy.context.view_layer.objects.active = hi
bpy.ops.object.join()
# --- materials, UVs ----------------------------------------------------------------------------------------------------
S = 2048
sets = {}
for o, nm in ((lo, "body"), (head, "head")):
    mt = bpy.data.materials.new("leoric_" + nm); mt.use_nodes = True
    o.data.materials.append(mt)
    while o.data.uv_layers: o.data.uv_layers.remove(o.data.uv_layers[0])
    o.data.uv_layers.new(name="UVMap")
    bpy.ops.object.select_all(action="DESELECT"); o.select_set(True); bpy.context.view_layer.objects.active = o
    bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.quads_convert_to_tris()
    bpy.ops.mesh.set_sharpness_by_angle(angle=math.radians(50))
    bpy.ops.object.mode_set(mode="OBJECT")
    import subprocess
    me = o.data; V = np.array([v.co[:] for v in me.vertices]); F = np.array([p.vertices[:] for p in me.polygons])
    np.savez(R0 + "bake/%s_lo.npz" % nm, v=V, f=F)
    r = subprocess.run([os.environ["M3D_TOOLS"] + "/venv-hunyuan21/Scripts/python.exe", R0 + "xatlas_run.py",
                        R0 + "bake/%s_lo.npz" % nm, R0 + "bake/%s_uv.npz" % nm, str(S)], capture_output=True, text=True)
    print(r.stdout, r.stderr[-500:])
    UV = np.load(R0 + "bake/%s_uv.npz" % nm)["uv"].reshape(-1, 2)
    me.uv_layers.active.data.foreach_set("uv", UV.ravel())
    bpy.ops.object.shade_smooth(keep_sharp_edges=True)
    imgs = {}
    for kind in ("nrm", "ao", "col"):
        im = bpy.data.images.new("%s_%s" % (nm, kind), S, S, alpha=False, float_buffer=(kind == "nrm"))
        im.colorspace_settings.name = "Non-Color" if kind != "col" else "sRGB"
        n = mt.node_tree.nodes.new("ShaderNodeTexImage"); n.image = im; n.name = kind
        imgs[kind] = (im, n)
    sets[nm] = (o, mt, imgs)
# --- bake --------------------------------------------------------------------------------------------------------------
import os
sc.render.engine = "CYCLES"; sc.cycles.device = os.environ.get("BAKE_DEV", "GPU")
prefs = bpy.context.preferences.addons["cycles"].preferences; prefs.compute_device_type = "OPTIX"; prefs.get_devices()
for d in prefs.devices: d.use = d.type != "CPU"
sc.cycles.samples = 4
bk = sc.render.bake; bk.use_selected_to_active = True; bk.cage_extrusion = 0.04; bk.max_ray_distance = 0.12; bk.margin = 6
for nm, (o, mt, imgs) in sets.items():
    for kind, btype in (("nrm", "NORMAL"), ("col", "DIFFUSE"), ("ao", "AO")):
        im, node = imgs[kind]
        for k2, (_i, n2) in imgs.items(): n2.select = False
        node.select = True; mt.node_tree.nodes.active = node
        bpy.ops.object.select_all(action="DESELECT"); hi.select_set(True); o.select_set(True); bpy.context.view_layer.objects.active = o
        if btype == "DIFFUSE":
            bk.use_pass_direct = False; bk.use_pass_indirect = False; bk.use_pass_color = True
        sc.cycles.samples = 64 if btype == "AO" else 4
        bpy.ops.object.bake(type=btype)
        im.filepath_raw = R0 + "bake/%s_%s.png" % (nm, kind); im.file_format = "PNG"
        im.save()
        print("BAKED", nm, kind)
bpy.ops.wm.save_as_mainfile(filepath=OUT)
