# Rigid ICP (Umeyama) of the generated body onto the approved rig's mesh: tb_xf.npz.
# General; becomes `place` (#563).
import numpy as np, sys
from scipy.spatial import cKDTree
def umeyama(A,B):  # find s,R,t: s R A + t ~ B
    ma,mb=A.mean(0),B.mean(0); a,b=A-ma,B-mb
    U,S,Vt=np.linalg.svd(b.T@a/len(A)); D=np.eye(3); D[2,2]=np.sign(np.linalg.det(U@Vt))
    R=U@D@Vt; s=(S*np.diag(D)).sum()/((a**2).sum()/len(A)); return s,R,mb-s*R@ma
def icp(src,dst,iters=60,rot=True):
    rng=np.random.default_rng(0)
    S=src[rng.choice(len(src),min(40000,len(src)),replace=False)]; D=dst[rng.choice(len(dst),min(40000,len(dst)),replace=False)]
    # init: bbox
    s=(D[:,2].max()-D[:,2].min())/(S[:,2].max()-S[:,2].min()); R=np.eye(3)
    t=np.array([np.median(D[:,0])-s*np.median(S[:,0]), np.median(D[:,1])-s*np.median(S[:,1]), D[:,2].min()-s*S[:,2].min()])
    kd=cKDTree(D)
    for i in range(iters):
        X=s * S @ R.T + t
        d,j=kd.query(X); kx=cKDTree(X); d2,k=kx.query(D)
        keep=d<np.percentile(d,90); keep2=d2<np.percentile(d2,90)
        A=np.vstack([S[keep],S[k[keep2]]]); B=np.vstack([D[j[keep]],D[keep2]])
        s2,R2,t2=umeyama(A,B)
        if not rot: R2=np.eye(3)
        s,R,t=s2,R2,t2
    X=s * S @ R.T + t; d,_=kd.query(X)
    return s,R,t,np.median(d)
if __name__=="__main__":
    o=np.load("old_body.npz"); W=o["W"]; g=list(o["groups"])
    co=o["co"]; sword=(W[:,g.index("R_Wrist")]>0.99)&(co[:,1]<-1.6)
    print("old sword verts", sword.sum())
    dst=co[~sword]
    src=np.load(sys.argv[1])["v"]
    s,R,t,err=icp(src,dst)
    print("s",s,"R",np.round(R,3).tolist(),"t",t,"median err",err)
    np.savez(sys.argv[2],s=s,R=R,t=t)
