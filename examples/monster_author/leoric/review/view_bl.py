# Textured workbench views of a master at an action frame, optional zoom box.
# General; `review look` (#564) covers the exported unit.
"""blender -b master.blend -P view_bl.py -- out_prefix action|rest frame [views] [size] [zoom cx,cy,cz,scale]: textured workbench views."""
import bpy, sys
from mathutils import Vector, Matrix
a = sys.argv[sys.argv.index("--") + 1:]
out, act, fr = a[0], a[1], int(a[2]); views = (a[3] if len(a) > 3 else "front,tq,side,back").split(",")
size = int(a[4]) if len(a) > 4 else 800
arm = bpy.data.objects["rig"]; sc = bpy.context.scene; arm.data.pose_position = "POSE"
if act == "rest":
    arm.animation_data.action = None
    for pb in arm.pose.bones: pb.matrix_basis = Matrix()
else:
    arm.animation_data.action = bpy.data.actions[act]
    if bpy.data.actions[act].slots: arm.animation_data.action_slot = bpy.data.actions[act].slots[0]
sc.frame_set(fr)
sc.render.engine = "BLENDER_WORKBENCH"; sh = sc.display.shading
sh.light = "STUDIO"; sh.color_type = "TEXTURE"; sh.show_cavity = False; import os
sh.show_backface_culling = bool(os.environ.get("CULL"))
sc.render.resolution_x = sc.render.resolution_y = size; sc.render.film_transparent = False
sc.world = bpy.data.worlds.new("w"); sc.world.color = (0.16, 0.16, 0.17)
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam")); sc.collection.objects.link(cam); sc.camera = cam
cam.data.type = "ORTHO"
if len(a) > 5:
    cx, cy, cz, s = map(float, a[5].split(",")); ctr = Vector((cx, cy, cz)); ext = s
else:
    ob = bpy.data.objects["body"]; dg = bpy.context.evaluated_depsgraph_get(); me = ob.evaluated_get(dg).to_mesh()
    import numpy as np
    co = np.array([v.co[:] for v in me.vertices]); lo, hi = co.min(0), co.max(0)
    ctr = Vector(((lo + hi) / 2).tolist()); ext = float(max(hi - lo)) * 1.05
cam.data.ortho_scale = ext
V = {"front": (0, -1, 0), "side": (-1, 0, 0), "lside": (1, 0, 0), "tq": (-0.7, -0.7, 0.3), "tql": (0.7, -0.7, 0.3), "back": (0, 1, 0), "top": (0, -0.3, 1), "game": (-0.5, -0.7, 0.55), "f30": (0, -0.87, 0.5), "f30r": (-0.5, -0.75, 0.5), "f30l": (0.5, -0.75, 0.5)}
for n in views:
    d = Vector(V[n]).normalized(); cam.location = ctr + d * 20
    cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
    sc.render.filepath = "%s_%s.png" % (out, n); bpy.ops.render.render(write_still=True)
