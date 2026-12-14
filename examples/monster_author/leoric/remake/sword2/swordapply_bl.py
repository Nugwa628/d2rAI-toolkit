# Puts the recoloured texture back on the sword.
# Leoric only.
import os
import bpy
R0 = os.environ["LEORIC_WORK"] + "/remake/sword2/"
o = bpy.data.objects["sword_t2"]; bs = next(n for n in o.data.materials[0].node_tree.nodes if n.type == "BSDF_PRINCIPLED")
n = bs.inputs["Base Color"].links[0].from_node; n.image = bpy.data.images.load(R0 + "tex_gold.png")
bpy.ops.wm.save_as_mainfile(filepath=R0 + "sword_t2_gold.blend"); print("GOLD saved")
