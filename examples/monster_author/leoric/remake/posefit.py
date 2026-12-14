# Fits the old rig's right-arm pose to the concept's arm pose (pose_p.npy), for inverse skinning.
# Leoric only (a remake onto an existing rig).
"""Fit the rig's right-arm pose P so the posed old mesh (approved rest + weights) matches the new concept-pose mesh,
with the old sword's grip on the new fist's grip line, blade hanging down (as in concept/front.png)."""
import numpy as np
from scipy.spatial import cKDTree
from scipy.optimize import minimize
from scipy.spatial.transform import Rotation as Rot
o = np.load("old_body.npz"); bones = list(o["bones"]); par = list(o["par"]); head = o["head"]
groups = list(o["groups"]); W = o["W"]; co = o["co"]
NEW = np.load("tb_aligned_v.npy")
FREE = ["R_UpperArm", "R_ForeArm", "R_Wrist"]
G_NEW = np.array([-1.32, -1.46, 4.72])
ax = np.array([0.647, -0.758, 0.087]); c = np.array([-1.46, -2.1, 4.58]); u1 = np.array([-0.491, -0.501, -0.713])
def chain_mats(p):
    """world 4x4 per bone for params p"""
    R = {b: Rot.from_rotvec(p[3*i:3*i+3]).as_matrix() for i, b in enumerate(FREE)}
    M = {}
    def get(b):
        if b in M: return M[b]
        pm = get(par[bones.index(b)]) if par[bones.index(b)] else np.eye(4)
        L = np.eye(4)
        if b in R:
            h = head[bones.index(b)]; L[:3, :3] = R[b]; L[:3, 3] = h - R[b] @ h
        M[b] = pm @ L; return M[b]
    for b in bones: get(b)
    return M
gi = [bones.index(g) if g in bones else -1 for g in groups]
arm_bones = set()
for b in bones:
    x = b
    while x:
        if x in FREE: arm_bones.add(b); break
        x = par[bones.index(x)]
armcols = [i for i, g in enumerate(groups) if g in arm_bones]
armw = W[:, armcols].sum(1) / np.maximum(W.sum(1), 1e-9)
sword = (W[:, groups.index("R_Wrist")] > 0.99) & (co[:, 1] < -1.6)
fist = np.load("../anim/fistonly.npy")
sel = (armw > 0.6) & ~sword
OLD = co[sel]; Wsel = W[sel] / W[sel].sum(1, keepdims=True)
newarm = NEW[(NEW[:, 0] < -0.55) & (NEW[:, 2] > 4.3) & (NEW[:, 2] < 6.9) & (NEW[:, 1] < 0.2)]
kd = cKDTree(newarm)
rng = np.random.default_rng(0); pick = rng.choice(len(OLD), min(6000, len(OLD)), replace=False)
def pose_pts(M, P, Wp):
    out = np.zeros_like(P)
    for j, g in enumerate(gi):
        if g < 0 or not Wp[:, j].any(): continue
        Mb = M[bones[g]]
        out += Wp[:, j:j+1] * (P @ Mb[:3, :3].T + Mb[:3, 3])
    return out
def xf(M, b, p): Mb = M[b]; return p @ Mb[:3, :3].T + Mb[:3, 3]
def loss(p, verbose=False):
    M = chain_mats(p)
    X = pose_pts(M, OLD[pick], Wsel[pick])
    d, _ = kd.query(X); l_arm = np.mean(np.minimum(d, 0.5) ** 2)
    g = xf(M, "R_Wrist", c - 0.6 * ax); t = xf(M, "R_Wrist", c + 2.0 * ax) - g; t /= np.linalg.norm(t)
    w = M["R_Wrist"][:3, :3] @ u1
    l_grip = np.sum((g - G_NEW) ** 2); l_dir = np.sum((t - np.array([0, 0, -1])) ** 2); l_guard = w[1] ** 2
    if verbose: print("arm %.4f grip %.4f dir %.4f guard %.4f" % (l_arm, l_grip, l_dir, l_guard), "grip at", g.round(3), "blade", t.round(3))
    return l_arm + 2.0 * l_grip + 0.5 * l_dir + 0.05 * l_guard
best = None
for s in range(6):
    p0 = rng.normal(0, 0.4, 9) if s else np.zeros(9)
    r = minimize(loss, p0, method="Powell", options={"maxiter": 6000, "xtol": 1e-3, "ftol": 1e-6})
    if best is None or r.fun < best.fun: best = r
    print("start", s, r.fun)
loss(best.x, True)
np.save("pose_p.npy", best.x)
