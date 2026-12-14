# AO baked on the closed game mesh itself (two-sided high-poly sheets bake black).
# General technique; the texture phase bakes AO for new runs.
"""AO on the closed game mesh itself (the high-poly is two-sided sheets: an AO ray leaving a sheet's back runs into the
body and bakes black). Short distance for an 8-unit figure. blender -b -P aobake_bl.py"""
import bpy, os
R0 = os.environ["LEORIC_WORK"] + "/remake/"
def bake(blend, names, size):
    bpy.ops.wm.open_mainfile(filepath=blend); sc = bpy.context.scene
    if sc.world is None: sc.world = bpy.data.worlds.new("w")
    sc.world.light_settings.distance = 0.35
    sc.render.engine = "CYCLES"; sc.cycles.device = "GPU"; sc.cycles.samples = 128
    prefs = bpy.context.preferences.addons["cycles"].preferences; prefs.compute_device_type = "OPTIX"; prefs.get_devices()
    for d in prefs.devices: d.use = d.type != "CPU"
    sc.render.bake.use_selected_to_active = False; sc.render.bake.margin = 8
    keep = {n for n, _ in names}
    for o in bpy.data.objects: o.hide_render = o.name not in keep    # the high-poly would occlude the game mesh
    for on, key in names:
        o = bpy.data.objects[on]; mt = o.data.materials[0]
        im = bpy.data.images.new("ao_" + key, size, size, alpha=False); im.colorspace_settings.name = "Non-Color"
        n = mt.node_tree.nodes.new("ShaderNodeTexImage"); n.image = im
        for x in mt.node_tree.nodes: x.select = False
        n.select = True; mt.node_tree.nodes.active = n
        bpy.ops.object.select_all(action="DESELECT"); o.select_set(True); bpy.context.view_layer.objects.active = o
        bpy.ops.object.bake(type="AO")
        im.filepath_raw = R0 + "bake/%s_ao.png" % key; im.file_format = "PNG"; im.save(); print("AO", key)
bake(R0 + "stage1.blend", [("lo_body", "body"), ("lo_head", "head")], 2048)
# the sword's AO is baked by swordlo_bl.py (step 5)
