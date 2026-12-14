# Albedo bake through emission (Cycles' diffuse pass darkens metal).
# General; `fidelity colbake` is the tool, `fidelity pbrbake` (#563) adds roughness and metal.
"""Albedo bake through emission. Cycles' DIFFUSE colour pass is base colour x (1 - metallic), so the generator's metal parts
(armour, crown, blade) were baked up to 2x too dark; emission returns the base colour as it is (sRGB image in, sRGB out).
args: blend hi_name lo:key[,lo:key] out_dir"""
import bpy, sys
a = sys.argv[sys.argv.index("--") + 1:]; blend, hiname, pairs, D = a[0], a[1], a[2], a[3]
bpy.ops.wm.open_mainfile(filepath=blend); sc = bpy.context.scene; hi = bpy.data.objects[hiname]
sc.render.engine = "CYCLES"; sc.cycles.device = "GPU"; sc.cycles.samples = 4
prefs = bpy.context.preferences.addons["cycles"].preferences; prefs.compute_device_type = "OPTIX"; prefs.get_devices()
for d in prefs.devices: d.use = d.type != "CPU"
bk = sc.render.bake; bk.use_selected_to_active = True; bk.cage_extrusion = float(a[4]); bk.max_ray_distance = float(a[5]); bk.margin = 6
for m in hi.data.materials:
    nt = m.node_tree; bs = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"); out = next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL")
    em = nt.nodes.new("ShaderNodeEmission"); bc = bs.inputs["Base Color"]
    if bc.links: nt.links.new(bc.links[0].from_socket, em.inputs["Color"])
    else: em.inputs["Color"].default_value = bc.default_value
    nt.links.new(em.outputs[0], out.inputs["Surface"])
hi.hide_render = False
for p in pairs.split(","):
    on, key = p.split(":"); o = bpy.data.objects[on]; mt = o.data.materials[0]; S = 2048
    im = bpy.data.images.new(key + "col", S, S, alpha=False); im.colorspace_settings.name = "sRGB"
    n = mt.node_tree.nodes.new("ShaderNodeTexImage"); n.image = im
    for x in mt.node_tree.nodes: x.select = False
    n.select = True; mt.node_tree.nodes.active = n
    bpy.ops.object.select_all(action="DESELECT"); hi.select_set(True); o.select_set(True); bpy.context.view_layer.objects.active = o
    bpy.ops.object.bake(type="EMIT")
    im.filepath_raw = D + "%s_col.png" % key; im.file_format = "PNG"; im.save(); print("BAKED", key)
