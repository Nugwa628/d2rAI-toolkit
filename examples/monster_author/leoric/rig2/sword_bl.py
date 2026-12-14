# Sword grip axis against the fist and thumb (seat probe).
# Leoric only (its fist and thumb bones); superseded by `fidelity grip`.
import bpy, numpy as np
import os
from mathutils import Vector
ob=bpy.data.objects["body"]; arm=bpy.data.objects["rig"]; B=arm.data.bones
lab=np.load(os.environ["LEORIC_WORK"] + "/rig2/islands.npy")
CO=np.array([v.co[:] for v in ob.data.vertices]); S=CO[lab==2]; c0=S.mean(0)
u=np.linalg.svd(S-c0)[2][0]; t=(S-c0)@u
if abs(t.max())<abs(t.min()): u=-u; t=-t   # u toward the longer end (tip)
print("axis",u.round(3),"c0",c0.round(3),"t",t.min().round(2),t.max().round(2))
for a in np.arange(t.min(),t.max(),0.1):
    m=(t>=a)&(t<a+0.1);
    if m.sum(): d=S[m]-c0-np.outer(t[m],u); r=np.linalg.norm(d,axis=1); print("%.2f n=%3d rmax=%.3f"%(a,m.sum(),r.max()))
th=np.load(os.environ["LEORIC_WORK"] + "/anim/thumb_rest.npy"); print("TH",th.tolist())
tv=th[1]-th[0]; print("thumb-vs-tip angle", np.degrees(np.arccos(tv@u/np.linalg.norm(tv))))
wb=B["R_Wrist"]; print("wrist tail",wb.tail_local[:], "dist wrist tail to axis param", (np.array(wb.tail_local)-c0)@u)
# fist verts = body verts dominated by R_Wrist
vg=[g.name for g in ob.vertex_groups]; ri=vg.index("R_Wrist")
F=[v.index for v in ob.data.vertices if lab[v.index]==0 and any(g.group==ri and g.weight>0.5 for g in v.groups)]
FC=CO[F]; ft=(FC-c0)@u; print("fist n",len(F),"t range",ft.min().round(2),ft.max().round(2),"centre",FC.mean(0).round(3))
lw=B["L_Wrist"]; print("Lwrist", lw.head_local[:], lw.tail_local[:])
for n in ("deadSpine_01","deadSpine_02","deadSpine_03","Helmet","helmet_neck","neck_02","L_Clavicle","two_hand_weapon_attach_main"):
    print("PAR",n,B[n].parent.name, np.round(B[n].head_local[:],2))
