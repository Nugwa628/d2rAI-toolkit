# Cranium inside the crown toned to dark bone (seen from the top-down camera).
# Leoric only (position mask); `fidelity headcheck` finds the problem.
"""Cranium inside the crown (seen from the game's top-down camera) toned to dark aged bone; face and crown kept.
Region: above z 7.30 inside the crown ring (centre 0.5,-0.2, radius 0.42), weighted by paleness so the crown's own texels stay."""
import numpy as np
from PIL import Image
from scipy import ndimage
p = np.load("bake/head_pos.npy"); c = np.asarray(Image.open("final/head_albedo.gen.png").convert("RGB")).astype(np.float32) / 255
r = np.hypot(p[..., 0] - 0.5, p[..., 1] + 0.2); z = p[..., 2]
L = c @ np.array([0.2126, 0.7152, 0.0722], np.float32); s = (c.max(-1) - c.min(-1)) / np.maximum(c.max(-1), 1e-4)
sm = lambda x, a, b: np.clip((x - a) / (b - a), 0, 1)
R_, G_, B_ = np.moveaxis(c, -1, 0); red = sm(R_ / np.maximum(np.maximum(G_, B_), 1e-3), 1.4, 1.7) * (R_ > 0.3)
pale = sm(L, 0.16, 0.26) * (1 - sm(s, 0.45, 0.6))
# a red (pink in game light) patch sits at the back of the cranium from z 7.22, under the crown's rear arc
m = np.maximum(sm(z, 7.30, 7.38) * pale, sm(z, 7.20, 7.26) * (y_back := (p[..., 1] > -0.15)) * red) * sm(-r, -0.42, -0.38)
m = ndimage.gaussian_filter(m, 1.5) * (c.max(-1) > 0.004)
dark = np.array([0.12, 0.10, 0.08], np.float32)
out = c * (1 - m[..., None]) + dark * (0.6 + 0.5 * L[..., None] / 0.35) * m[..., None]
Image.fromarray((out.clip(0, 1) * 255 + .5).astype("uint8")).save("final/head_albedo.base.png")
print("cranium texels", int((m > 0.5).sum()), "L before %.2f after %.2f" % (np.median(L[m > 0.5]), np.median((out @ [0.2126, 0.7152, 0.0722])[m > 0.5])))
