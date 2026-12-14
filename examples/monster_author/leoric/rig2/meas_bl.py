# Labels the master's mesh islands (islands.npy: 0 body, 1 head, 2 sword).
# General helper.
import bpy, bmesh, os, numpy as np
from mathutils import Vector
ob=bpy.data.objects["body"]; arm=bpy.data.objects["rig"]; B=arm.data.bones
bm=bmesh.new(); bm.from_mesh(ob.data); bm.verts.ensure_lookup_table()
lab=-np.ones(len(bm.verts),int); k=0
for v in bm.verts:
    if lab[v.index]>=0: continue
    st=[v]; lab[v.index]=k
    while st:
        x=st.pop()
        for e in x.link_edges:
            o=e.other_vert(x)
            if lab[o.index]<0: lab[o.index]=k; st.append(o)
    k+=1
CO=np.array([v.co[:] for v in ob.data.vertices])
vg=[g.name for g in ob.vertex_groups]
W=np.zeros((len(CO),len(vg)))
for v in ob.data.vertices:
    for g in v.groups: W[v.index,g.group]=g.weight
for i in range(k):
    s=lab==i; c=CO[s]; dom=np.bincount(W[s].argmax(1),minlength=len(vg))
    print("ISL",i,s.sum(),c.min(0).round(2),c.max(0).round(2),[vg[j] for j in np.argsort(-dom)[:3]])
for n in ("R_UpperArm","R_ForeArm","R_Wrist","R_weapon_attach","L_Wrist","chest"):
    b=B[n]; print("BONE",n,np.round(b.head_local[:],3),np.round(b.tail_local[:],3))
ab=B["R_weapon_attach"]; print("d2r_offset" in ab, list(ab.keys()))
th=np.load(os.environ["LEORIC_WORK"] + "/anim/thumb_rest.npy"); print("THUMB",th)
np.save(os.environ["LEORIC_WORK"] + "/rig2/islands.npy", lab)
