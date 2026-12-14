# Translates the sword island by an offset (seat probe).
# Leoric only (island ids); superseded by `fidelity grip --seat`.
"""seat_bl.py -- out.blend dx,dy,dz : translate the sword island (islands.npy == 2) by the offset."""
import bpy, numpy as np, sys
import os
a=sys.argv[sys.argv.index("--")+1:]; off=np.array(list(map(float,a[1].split(","))))
ob=bpy.data.objects["body"]; lab=np.load(os.environ["LEORIC_WORK"] + "/rig2/islands.npy")
for v in ob.data.vertices:
    if lab[v.index]==2: v.co=(np.array(v.co[:])+off).tolist()
bpy.ops.wm.save_as_mainfile(filepath=a[0])
