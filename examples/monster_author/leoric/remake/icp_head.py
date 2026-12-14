# ICP of the head close-up onto the body's own head: th_xf.npz (seated lower by hand afterwards).
# Leoric only (head orientation and crop region); general form becomes `fidelity place` (#563).
import numpy as np
from scipy.spatial import cKDTree
from icp import umeyama
v = np.load("th.npz")["v"]
Rz = np.diag([-1.0, -1.0, 1.0])                  # the close-up faces +y
src = v[v[:, 2] > -0.22] @ Rz.T
b = np.load("tb_aligned_v.npy")
dst = b[(b[:, 2] > 7.1) & (np.hypot(b[:, 0] - 0.5, b[:, 1] + 0.25) < 0.95)]
rng = np.random.default_rng(0)
S = src[rng.choice(len(src), 30000, replace=False)]; D = dst[rng.choice(len(dst), min(30000, len(dst)), replace=False)]
s = (D[:, 2].max() - D[:, 2].min()) / (S[:, 2].max() - S[:, 2].min()); R = np.eye(3)
t = np.array([np.median(D[:, 0]) - s * np.median(S[:, 0]), np.median(D[:, 1]) - s * np.median(S[:, 1]), D[:, 2].max() - s * S[:, 2].max()])
kd = cKDTree(D)
for i in range(80):
    X = s * S @ R.T + t
    d, j = kd.query(X); d2, k = cKDTree(X).query(D)
    A = np.vstack([S[d < np.percentile(d, 85)], S[k[d2 < np.percentile(d2, 85)]]])
    B = np.vstack([D[j[d < np.percentile(d, 85)]], D[d2 < np.percentile(d2, 85)]])
    s, R, t = umeyama(A, B)
X = s * S @ R.T + t; d, _ = kd.query(X)
R = R @ Rz
print("s", s, "t", t, "median", np.median(d), "R", np.round(R, 3).tolist())
np.savez("th_xf.npz", s=s, R=R, t=t)
