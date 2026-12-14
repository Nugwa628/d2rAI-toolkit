"""crop_rgba: crop a reference to a box and give it alpha from its flat background (needs numpy, Pillow, scipy)."""
from __future__ import annotations

from pathlib import Path


def crop_rgba(src, box, out, thr=28.0, drop_blue_glow=False) -> Path:
    """Crop `src` to box (x0, y0, x1, y1); alpha = colour distance to the corner colour > thr, largest component
    only, holes filled, edge blurred. `drop_blue_glow` weights a blue halo over the background down (the pilot's).
    Treat the crop as a FRONT view: quarter-turn profiles are not front views; centre on the trunk."""
    import numpy as np
    from PIL import Image, ImageFilter
    from scipy import ndimage
    x0, y0, x1, y1 = box
    im = np.asarray(Image.open(src).convert("RGB")).astype(float)
    bg = np.median(np.concatenate([im[:8, :8].reshape(-1, 3), im[:8, -8:].reshape(-1, 3)]), 0)
    c = im[y0:y1, x0:x1]
    if c.size == 0:
        raise ValueError("empty crop %r of an image sized %s" % (box, im.shape[1::-1]))
    dist = np.linalg.norm(c - bg, axis=2)
    if drop_blue_glow:
        dist = dist - 0.6 * np.clip(c[..., 2] - c[..., 0] - 25, 0, None)
    m = dist > thr
    lab, n = ndimage.label(m)
    if n:
        m = lab == (np.argmax(ndimage.sum(m, lab, range(1, n + 1))) + 1)
    m = ndimage.binary_fill_holes(ndimage.binary_opening(m, iterations=1))
    a = Image.fromarray((m * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.0))
    o = Image.fromarray(c.astype(np.uint8)).convert("RGBA")
    o.putalpha(a)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    o.save(out)
    return out
