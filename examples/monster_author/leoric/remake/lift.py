# The owner-approved uniform 25% albedo lift with a soft knee.
# General; `fidelity lift` is the tool.
"""Owner-approved uniform 25% albedo lift (sRGB values), hue and detail kept: every texel's RGB is scaled by one factor, and
the brightest channel runs through a soft knee from 0.85 so no highlight clips. final/<set>_albedo.base.png -> _albedo.png"""
import numpy as np
from PIL import Image
K, LIFT = 0.85, 1.25
def knee(x): return np.where(x < K, x, K + (1 - K) * (1 - np.exp(-(x - K) / (1 - K))))
for s in ("body", "head", "sword"):
    c = np.asarray(Image.open("final/%s_albedo.base.png" % s).convert("RGB")).astype(np.float32) / 255
    m = c.max(-1, keepdims=True); f = knee(m * LIFT) / np.maximum(m, 1e-6)
    out = c * f
    assert out.max() <= 1.0 + 1e-6
    cov = m[..., 0] > 0.01; L = lambda a: (a @ np.array([0.2126, 0.7152, 0.0722], np.float32))[cov]
    Image.fromarray((out * 255 + .5).astype(np.uint8)).save("final/%s_albedo.png" % s)
    print(s, "L median %.3f -> %.3f (x%.2f), clipped texels %d" % (np.median(L(c)), np.median(L(out)), np.median(L(out)) / np.median(L(c)), int((out >= 0.999).any(-1).sum())))
