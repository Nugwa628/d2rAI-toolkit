# Per-clip edge stretch against rest, located by bone pair, worst frames listed.
# General; becomes `review stretch` (#564).
"""per-edge stretch over clips; report bone pairs of edges > LIM x and save per-vertex max ratio. args: out.npz [clips]"""
import bpy, numpy as np, sys, collections
a=sys.argv[sys.argv.index("--")+1:]; out=a[0]; clips=a[1].split(",") if len(a)>1 else [x.name for x in bpy.data.actions]
ob=bpy.data.objects["body"]; arm=bpy.data.objects["rig"]; arm.data.pose_position="POSE"; sc=bpy.context.scene
me=ob.data; E=np.array([e.vertices[:] for e in me.edges]); R=np.array([v.co[:] for v in me.vertices])
L0=np.linalg.norm(R[E[:,0]]-R[E[:,1]],axis=1)+1e-6
vg=[g.name for g in ob.vertex_groups]
dom=np.array([vg[max(v.groups,key=lambda g:g.weight).group] if v.groups else "-" for v in me.vertices])
vmax=np.zeros(len(R)); pairs=collections.Counter(); emax=np.zeros(len(E))
for c in clips:
    act=bpy.data.actions[c]; arm.animation_data.action=act
    if act.slots: arm.animation_data.action_slot=act.slots[0]
    worst=0
    for f in range(0,101,4):
        sc.frame_set(f); dg=bpy.context.evaluated_depsgraph_get(); m2=ob.evaluated_get(dg).to_mesh()
        P=np.empty(len(R)*3); m2.vertices.foreach_get("co",P); P=P.reshape(-1,3); ob.evaluated_get(dg).to_mesh_clear()
        r=np.linalg.norm(P[E[:,0]]-P[E[:,1]],axis=1)/L0
        emax=np.maximum(emax,r); worst=max(worst,r.max()); ex=np.maximum(0,r*L0-1.5*L0); exs=max(exs if 'exs' in dir() else 0, ex.sum())
        vis=max(vis if 'vis' in dir() else 0, int((ex>0.1).sum()))
    print("CLIP",c,"max %.1f"%worst, "excess %.1f visible-edges %d"%(exs,vis)); exs=0; vis=0
bad=emax>3
for i in np.flatnonzero(bad):
    p=tuple(sorted((dom[E[i,0]],dom[E[i,1]]))); pairs[p]+=1
for i in range(len(E)):
    vmax[E[i,0]]=max(vmax[E[i,0]],emax[i]); vmax[E[i,1]]=max(vmax[E[i,1]],emax[i])
print("EDGES >3:",bad.sum(),"of",len(E))
for p,n in pairs.most_common(25): print("PAIR",p,n)
np.savez(out,vmax=vmax,emax=emax,E=E)
