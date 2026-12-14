# Blender: a glb's world-space vertices to an npz, for alignment.
# General helper.
import bpy, sys, numpy as np
a=sys.argv[sys.argv.index("--")+1:]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=a[0])
obs=[o for o in bpy.context.scene.objects if o.type=="MESH"]
V=[];F=[];b=0
for o in obs:
    m=o.data; co=np.array([o.matrix_world @ v.co for v in m.vertices]); V.append(co)
    m.calc_loop_triangles(); t=np.array([lt.vertices[:] for lt in m.loop_triangles]); F.append(t+b); b+=len(co)
np.savez(a[1],v=np.vstack(V),f=np.vstack(F)); print("N",b,sum(len(f) for f in F), [o.name for o in obs])
