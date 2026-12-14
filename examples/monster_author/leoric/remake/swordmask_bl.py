# The sword's base-colour texture and its guard and pommel UV triangles, masked by position.
# Leoric only.
"""export the sword's base-colour texture and the UV triangles of its guard and pommel (by position in the sword frame)"""
import os
import bpy, numpy as np
R0 = os.environ["LEORIC_WORK"] + "/remake/sword2/"
o = bpy.data.objects["sword_t2"]; me = o.data
bs = next(n for n in me.materials[0].node_tree.nodes if n.type == "BSDF_PRINCIPLED")
im = bs.inputs["Base Color"].links[0].from_node.image; im.filepath_raw = R0 + "tex_src.png"; im.file_format = "PNG"; im.save()
c = np.empty(len(me.polygons) * 3, np.float32); me.polygons.foreach_get("center", c); c = c.reshape(-1, 3)
ax, z = np.abs(c[:, 0]), c[:, 2]
pommel = z > 0.33
guard = (z < -0.22) & (z > -0.70) & ((ax > 0.36) | (z > -0.56))
tri = np.empty(len(me.loops), np.int64); uv = np.empty(len(me.loops) * 2, np.float32)
me.uv_layers.active.data.foreach_get("uv", uv); uv = uv.reshape(-1, 2)
ls = np.empty(len(me.polygons), np.int64); me.polygons.foreach_get("loop_start", ls)
lt = np.empty(len(me.polygons), np.int64); me.polygons.foreach_get("loop_total", lt); assert (lt == 3).all()
idx = ls[:, None] + np.arange(3)
np.savez(R0 + "mask_tris.npz", guard=uv[idx[guard]], pommel=uv[idx[pommel]], size=np.array(im.size))
print("MASK guard", guard.sum(), "pommel", pommel.sum(), "of", len(c))
