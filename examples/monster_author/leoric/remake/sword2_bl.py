# The generated sword into its local frame (grip centre at origin, guard along X), sized to the concept.
# Leoric only (frame by hand); `place` (#563) helps.
"""TRELLIS.2 sword (from closeups/sword.png) -> the sword's local frame (grip centre at origin, +Z to the pommel, guard
along X), sized to the concept front view; saved as sword2/sword_t2.blend (object sword_t2) and rendered alone."""
import os
import bpy, sys, numpy as np
from mathutils import Matrix, Vector
R0 = os.environ["LEORIC_WORK"] + "/remake/"
bpy.ops.wm.read_factory_settings(use_empty=True); sc = bpy.context.scene
with bpy.data.libraries.load(R0 + "stage1.blend") as (fd, td): td.objects = ["lo_body"]
H = max((td.objects[0].matrix_world @ Vector(c)).z for c in td.objects[0].bound_box) - \
    min((td.objects[0].matrix_world @ Vector(c)).z for c in td.objects[0].bound_box)
bpy.ops.import_scene.gltf(filepath=R0 + "sword2/sword1536_tex.glb")
o = next(x for x in sc.objects if x.type == "MESH"); o.name = "sword_t2"
bpy.ops.object.select_all(action="DESELECT"); o.select_set(True); bpy.context.view_layer.objects.active = o
bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
v = np.empty(len(o.data.vertices) * 3, np.float32); o.data.vertices.foreach_get("co", v); v = v.reshape(-1, 3)
ext = v.max(0) - v.min(0); print("SWORD raw extent", ext.round(3))
L_px, FIG_px, GRIP_FRAC = 700.0, 1011.0, 0.14        # front.png: sword pommel-to-tip 700 px, figure 1011 px; grip centre 14% down
s = H * L_px / FIG_px / ext[2]
top = v[:, 2].max(); cx, cy = (v[:, 0].max() + v[:, 0].min()) / 2, (v[:, 1].max() + v[:, 1].min()) / 2
g = Vector((cx, cy, top - GRIP_FRAC * ext[2]))
o.matrix_world = Matrix.Scale(s, 4) @ Matrix.Translation(-g); bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
print("SWORD figure height", round(H, 3), "scale", round(s, 3), "length", round(ext[2] * s, 3), "faces", len(o.data.polygons))
bpy.ops.wm.save_as_mainfile(filepath=R0 + "sword2/sword_t2.blend")
