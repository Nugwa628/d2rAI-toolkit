# Object-space position baked into each UV layout, for position masks (cranium.py).
# General helper.
"""Bake each game mesh's object-space position into its UV layout (bake/<set>_pos.exr), for zone painting."""
import bpy, os
R0 = os.environ["LEORIC_WORK"] + "/remake/"
bpy.ops.wm.open_mainfile(filepath=R0 + "stage1.blend")
sc = bpy.context.scene; sc.render.engine = "CYCLES"; sc.cycles.device = "CPU"; sc.cycles.samples = 1
sc.render.bake.use_selected_to_active = False; sc.render.bake.margin = 6
for nm, on in (("body", "lo_body"), ("head", "lo_head")):
    o = bpy.data.objects[on]
    mt = bpy.data.materials.new("pos"); mt.use_nodes = True; nt = mt.node_tree
    for n in list(nt.nodes): nt.nodes.remove(n)
    g = nt.nodes.new("ShaderNodeNewGeometry"); e = nt.nodes.new("ShaderNodeEmission"); out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(g.outputs["Position"], e.inputs["Color"]); nt.links.new(e.outputs["Emission"], out.inputs["Surface"])
    im = bpy.data.images.new(nm + "_pos", 2048, 2048, float_buffer=True); im.colorspace_settings.name = "Non-Color"
    t = nt.nodes.new("ShaderNodeTexImage"); t.image = im; nt.nodes.active = t
    o.data.materials[0] = mt
    bpy.ops.object.select_all(action="DESELECT"); o.select_set(True); bpy.context.view_layer.objects.active = o
    bpy.ops.object.bake(type="EMIT")
    im.filepath_raw = R0 + "bake/%s_pos.exr" % nm; im.file_format = "OPEN_EXR"; im.save()
    print("POS", nm)
