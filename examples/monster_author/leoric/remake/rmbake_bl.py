# The generator's roughness and metal baked from the raw mesh onto the game meshes.
# General; becomes `fidelity pbrbake` (#563).
"""roughness and metal of the generator's PBR, baked from the raw mesh onto the game meshes (bake/<set>_rough.png, _metal.png)"""
import os
import bpy
R0 = os.environ["LEORIC_WORK"] + "/remake/"
bpy.ops.wm.open_mainfile(filepath=R0 + "stage1.blend"); sc = bpy.context.scene
hi = bpy.data.objects["hi"]
sc.render.engine = "CYCLES"; sc.cycles.device = "GPU"; sc.cycles.samples = 4
prefs = bpy.context.preferences.addons["cycles"].preferences; prefs.compute_device_type = "OPTIX"; prefs.get_devices()
for d in prefs.devices: d.use = d.type != "CPU"
bk = sc.render.bake; bk.use_selected_to_active = True; bk.cage_extrusion = 0.04; bk.max_ray_distance = 0.12; bk.margin = 6
def emit_metal(on):
    for m in hi.data.materials:
        nt = m.node_tree; bs = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"); out = next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL")
        if on:
            m["keep"] = 1; em = nt.nodes.new("ShaderNodeEmission"); em.name = "metal_emit"
            met = bs.inputs["Metallic"]
            if met.links: nt.links.new(met.links[0].from_socket, em.inputs["Color"])
            else: em.inputs["Color"].default_value = (met.default_value,) * 3 + (1,)
            nt.links.new(em.outputs[0], out.inputs["Surface"])
        else:
            nt.links.new(bs.outputs[0], out.inputs["Surface"])
for on, key in (("lo_body", "body"), ("lo_head", "head")):
    o = bpy.data.objects[on]; mt = o.data.materials[0]
    for kind, bt in (("rough", "ROUGHNESS"), ("metal", "EMIT")):
        emit_metal(bt == "EMIT")
        im = bpy.data.images.new(key + kind, 2048, 2048, alpha=False); im.colorspace_settings.name = "Non-Color"
        n = mt.node_tree.nodes.new("ShaderNodeTexImage"); n.image = im
        for x in mt.node_tree.nodes: x.select = False
        n.select = True; mt.node_tree.nodes.active = n
        bpy.ops.object.select_all(action="DESELECT"); hi.select_set(True); o.select_set(True); bpy.context.view_layer.objects.active = o
        bpy.ops.object.bake(type=bt)
        im.filepath_raw = R0 + "bake/%s_%s.png" % (key, kind); im.file_format = "PNG"; im.save(); mt.node_tree.nodes.remove(n)
        print("BAKED", key, kind)
    emit_metal(False)
