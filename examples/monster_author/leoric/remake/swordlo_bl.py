# Game sword: voxel skin, 1,500 tris, xatlas UVs, bakes from the raw sword (normal, colour, rough, metal, AO).
# General shape; the bakes become `fidelity pbrbake` (#563).
"""TRELLIS.2 sword (gold-recoloured) -> game mesh: closed voxel skin, decimated, xatlas UVs; bakes from the raw mesh:
tangent normal, base colour, roughness, metal (emission trick) and AO (game mesh alone). Saves sword2/sword_baked.blend
with sword_hi and sword_lo, maps in sword2/bake. argv: tris"""
import os
import bpy, bmesh, sys, math, subprocess, numpy as np
A = sys.argv[sys.argv.index("--") + 1:]; N = int(A[0]); S = 1024
R0 = os.environ["LEORIC_WORK"] + "/remake/"; D = R0 + "sword2/"
bpy.ops.wm.open_mainfile(filepath=D + "sword_t2_gold.blend"); sc = bpy.context.scene
hi = bpy.data.objects["sword_t2"]; hi.name = "sword_hi"
lo = hi.copy(); lo.data = hi.data.copy(); lo.name = "sword_lo"; sc.collection.objects.link(lo); lo.data.materials.clear()
bpy.ops.object.select_all(action="DESELECT"); lo.select_set(True); bpy.context.view_layer.objects.active = lo
so = lo.modifiers.new("so", "SOLIDIFY"); so.thickness = 0.008; so.offset = 0.0; bpy.ops.object.modifier_apply(modifier="so")
rm = lo.modifiers.new("rm", "REMESH"); rm.mode = "VOXEL"; rm.voxel_size = 0.006; bpy.ops.object.modifier_apply(modifier="rm")
print("REMESH", len(lo.data.polygons))
for _ in range(4):
    if len(lo.data.polygons) <= N * 1.03: break
    d = lo.modifiers.new("dec", "DECIMATE"); d.ratio = N / len(lo.data.polygons); d.use_collapse_triangulate = True
    bpy.ops.object.modifier_apply(modifier="dec")
bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT"); bpy.ops.mesh.quads_convert_to_tris()
bpy.ops.mesh.normals_make_consistent(inside=False); bpy.ops.mesh.set_sharpness_by_angle(angle=math.radians(40))
bpy.ops.object.mode_set(mode="OBJECT")
me = lo.data; V = np.array([v.co[:] for v in me.vertices]); F = np.array([p.vertices[:] for p in me.polygons])
np.savez(D + "bake/sword_lo.npz", v=V, f=F)
r = subprocess.run([os.environ["M3D_TOOLS"] + "/venv-hunyuan21/Scripts/python.exe", R0 + "xatlas_run.py",
                    D + "bake/sword_lo.npz", D + "bake/sword_uv.npz", str(S)], capture_output=True, text=True); print(r.stdout)
if not me.uv_layers: me.uv_layers.new()
me.uv_layers.active.data.foreach_set("uv", np.load(D + "bake/sword_uv.npz")["uv"].reshape(-1, 2).ravel())
bpy.ops.object.shade_smooth(keep_sharp_edges=True)
print("LO sword", len(me.polygons), "tris")
ml = bpy.data.materials.new("leoric_sword"); ml.use_nodes = True; me.materials.append(ml)
sc.render.engine = "CYCLES"; sc.cycles.device = "GPU"; sc.cycles.samples = 8
prefs = bpy.context.preferences.addons["cycles"].preferences; prefs.compute_device_type = "OPTIX"; prefs.get_devices()
for d in prefs.devices: d.use = d.type != "CPU"
if sc.world is None: sc.world = bpy.data.worlds.new("w")
sc.world.light_settings.distance = 0.12
bk = sc.render.bake; bk.cage_extrusion = 0.02; bk.max_ray_distance = 0.05; bk.margin = 6
hm = hi.data.materials[0]; hb = next(n for n in hm.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
def bake(kind, btype, selected=True):
    im = bpy.data.images.new("sword_" + kind, S, S, alpha=False, float_buffer=kind == "nrm")
    im.colorspace_settings.name = "sRGB" if kind == "col" else "Non-Color"
    n = ml.node_tree.nodes.new("ShaderNodeTexImage"); n.image = im
    for x in ml.node_tree.nodes: x.select = False
    n.select = True; ml.node_tree.nodes.active = n
    bk.use_selected_to_active = selected; hi.hide_render = not selected
    bpy.ops.object.select_all(action="DESELECT"); lo.select_set(True); bpy.context.view_layer.objects.active = lo
    if selected: hi.select_set(True)
    sc.cycles.samples = 128 if btype == "AO" else 8
    bpy.ops.object.bake(type=btype)
    im.filepath_raw = D + "bake/sword_%s.png" % kind; im.file_format = "PNG"; im.save(); ml.node_tree.nodes.remove(n)
    print("BAKED", kind)
bake("nrm", "NORMAL")
bk.use_pass_direct = bk.use_pass_indirect = False; bk.use_pass_color = True
bake("col", "DIFFUSE")
bake("rough", "ROUGHNESS")
met = hb.inputs["Metallic"]                                 # metal: wired into emission for one bake
src = met.links[0].from_socket if met.links else None
em = hm.node_tree.nodes.new("ShaderNodeEmission"); out = next(n for n in hm.node_tree.nodes if n.type == "OUTPUT_MATERIAL")
keep = out.inputs["Surface"].links[0].from_socket
if src: hm.node_tree.links.new(src, em.inputs["Color"])
else: em.inputs["Color"].default_value = (met.default_value,) * 3 + (1,)
hm.node_tree.links.new(em.outputs[0], out.inputs["Surface"])
bake("metal", "EMIT")
hm.node_tree.links.new(keep, out.inputs["Surface"])
bake("ao", "AO", selected=False)
hi.hide_render = False
bpy.ops.wm.save_as_mainfile(filepath=D + "sword_baked.blend")
