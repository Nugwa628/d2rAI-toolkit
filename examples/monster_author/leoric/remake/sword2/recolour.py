# Guard and pommel shifted to the concept's gold: hue by median difference, S and V rank-mapped.
# General technique (doc: Texture); the masks are Leoric's.
"""Shift the generator texture's guard and pommel toward the concept's bronze-gold: hue by the difference of medians,
saturation and value mapped rank for rank onto the concept's distribution, so the shading, wear and filigree stay."""
import numpy as np, colorsys
from PIL import Image, ImageDraw
from scipy import ndimage
z = np.load("mask_tris.npz"); W, H = (int(x) for x in z["size"])
src = np.asarray(Image.open("tex_src.png").convert("RGB")).astype(np.float32) / 255
def hsv(a):
    mx = a.max(-1); mn = a.min(-1); d = np.maximum(mx - mn, 1e-5); r, g, b = np.moveaxis(a, -1, 0)
    h = np.where(mx == r, ((g - b) / d) % 6, np.where(mx == g, (b - r) / d + 2, (r - g) / d + 4)) / 6
    return h, (mx - mn) / np.maximum(mx, 1e-5), mx
def rgb(h, s, v):
    i = np.floor(h * 6) % 6; f = h * 6 - np.floor(h * 6); p, q, t = v * (1 - s), v * (1 - s * f), v * (1 - s * (1 - f))
    sel = [i == k for k in range(6)]
    r = np.select(sel, [v, q, p, p, t, v]); g = np.select(sel, [t, v, v, q, p, p]); b = np.select(sel, [p, p, t, v, v, q])
    return np.stack([r, g, b], -1)
def mask(tris):
    m = Image.new("L", (W, H), 0); d = ImageDraw.Draw(m)
    for t in tris: d.polygon([(u * W, (1 - v) * H) for u, v in t], fill=255)
    return ndimage.binary_dilation(np.asarray(m) > 0, iterations=3)      # cover the bake margin at chart edges
crop = np.asarray(Image.open("crop_front.png").convert("RGB")).astype(np.float32) / 255
def target(box):
    x0, y0, x1, y1 = box; a = crop[y0:y1, x0:x1].reshape(-1, 3); h, s, v = hsv(a); k = s > 0.25
    return h[k], s[k], v[k]
import sys
LIFT = (float(sys.argv[1]), float(sys.argv[2])) if len(sys.argv) > 2 else (0.0, 1.0)
out = src.copy(); report = {}
for name, box in (("guard", (25, 195, 235, 255)), ("pommel", (105, 52, 150, 90))):
    m = mask(z[name]); h, s, v = hsv(src[m]); th, ts, tv = target(box)
    dh = np.angle(np.mean(np.exp(2j * np.pi * th))) / (2 * np.pi) - np.angle(np.mean(np.exp(2j * np.pi * h))) / (2 * np.pi)
    def qmap(x, ref):   # rank-preserving: each texel keeps its place in the distribution (its shading and wear), on the concept's scale
        r = np.argsort(np.argsort(x)) / max(len(x) - 1, 1)
        return np.interp(r, np.linspace(0, 1, 257), np.quantile(ref, np.linspace(0, 1, 257)))
    # LIFT: the in-engine light and the metal shading darken and redden albedo against the concept's painted gold
    # (measured on the hilt render), so the target sits a little yellower and brighter
    h2 = (h + dh + LIFT[0] / 360) % 1; s2 = qmap(s, ts); v2 = np.clip(qmap(v, tv) * LIFT[1], 0, 1)
    out[m] = rgb(h2, s2, v2)
    report[name] = dict(texels=int(m.sum()), src_hsv=(round(float(np.median(h)) * 360), round(float(s.mean()), 2), round(float(v.mean()), 2)),
                        concept_hsv=(round(float(np.median(th)) * 360), round(float(ts.mean()), 2), round(float(tv.mean()), 2)))
Image.fromarray((out * 255 + 0.5).clip(0, 255).astype(np.uint8)).save("tex_gold.png"); print(report)
