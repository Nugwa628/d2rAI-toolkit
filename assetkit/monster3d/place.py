"""Part placement: a re-generated part (head, hand, ...) made from a crop of a reference view lands in body space with no
hand step (numpy; Pillow and scipy only to read a reference image, see ref_mask).

  View.from_mask(mask, height, centre)       calibrate a reference view from its silhouette and the body height
  side_sign(view, body_v)                    which way the side view looks (image right = +y or -y), by silhouette overlap
  place_part(pv, crop, origin, side, front)  -> (placed verts, report): orientation, fit box, width, per-axis stretch
  icp(src, dst)                              -> (s, R, t, report): rigid ICP seating of a part on a body region (`fidelity place`)

Blender axes (meshmath): z up, the monster faces -y, feet at z = 0, +x is the viewer's right in the front view. Nothing is a
pixel constant: a view's scale and feet row come from its silhouette (the body is `height` tall, feet at the silhouette's bottom),
its trunk column from the silhouette at the trunk height (the same slice meshmath.normalise centres the body on). The part's
orientation is the quarter turn about z whose silhouette best matches the crop's; its box is the crop's silhouette box mapped to
world; its width is the front silhouette's over the part's height range, measured on the silhouette run nearest `at_x` (a
hand's wrist from the donor classification) or the trunk. `stretch` (largest over smallest axis scale) shows a part whose
proportions differ from its crop's: refine gates it against `max_stretch`.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

CELLS = 32          # resolution of the silhouette comparison
MIN_IOU = 0.5       # a placed part whose silhouette overlaps its crop less than this is reported as not matching
MAX_STRETCH = 1.25  # default refine.json `max_stretch`: largest over smallest axis scale of a placed part


@dataclass
class View:
    """A reference view: `ppu` pixels per unit, `feet` the row of z = 0, `cx` the column of the trunk, which is world
    `centre` (x for a front view, y for a side view). `sign` is +1 when image right is +axis, -1 when it is -axis."""
    ppu: float
    feet: float
    cx: float
    centre: float = 0.0
    sign: int = 1

    @classmethod
    def from_mask(cls, mask, height, centre=0.0, trunk=0.62, sign=1) -> "View":
        rows = np.nonzero(mask.any(1))[0]
        feet, top = rows.max() + 1.0, float(rows.min())
        ppu = (feet - top) / height
        r = int(round(feet - trunk * height * ppu))
        tol = max(1, int(0.005 * height * ppu))
        cols = np.nonzero(mask[max(r - tol, 0):r + tol + 1].any(0))[0]
        c = float(np.median(cols))
        for _ in range(3):                                   # as meshmath.trunk_centre: a lone arm or tail does not pull it
            near = cols[np.abs(cols - c) < 0.1 * height * ppu]
            if len(near):
                c = float(np.median(near))
        return cls(float(ppu), float(feet), c, float(centre), int(sign))

    def world(self, col, row):
        """(horizontal world coordinate, z) of image points."""
        return self.centre + self.sign * (np.asarray(col, float) - self.cx) / self.ppu, (self.feet - np.asarray(row, float)) / self.ppu

    def pixel(self, h, z):
        return self.cx + self.sign * (np.asarray(h, float) - self.centre) * self.ppu, self.feet - np.asarray(z, float) * self.ppu


def ref_mask(path, thr=28.0):
    """Silhouette of a reference image: its alpha when it has a transparent pixel (some image generators leave a few
    half-opaque rows on an opaque sheet), else the colour distance to the corner colour over `thr`; the largest component,
    holes filled."""
    from PIL import Image
    from scipy import ndimage
    im = Image.open(path)
    if im.mode in ("RGBA", "LA") and np.asarray(im.getchannel("A")).min() <= 128:
        m = np.asarray(im.getchannel("A")) > 128
    else:
        a = np.asarray(im.convert("RGB")).astype(float)
        bg = np.median(np.concatenate([a[:8, :8].reshape(-1, 3), a[:8, -8:].reshape(-1, 3)]), 0)
        m = np.linalg.norm(a - bg, axis=2) > thr
    lab, n = ndimage.label(m)
    if n:
        m = lab == (np.argmax(ndimage.sum(m, lab, range(1, n + 1))) + 1)
    return ndimage.binary_fill_holes(m)


def _occupancy(h, v, h0, h1, v0, v1, n=CELLS):
    """n x n grid (rows from the top: v1 down to v0) of cells holding at least one point, over the box."""
    ok = (h >= h0) & (h <= h1) & (v >= v0) & (v <= v1)
    c = np.minimum(((h[ok] - h0) / max(h1 - h0, 1e-12) * n).astype(int), n - 1)
    r = np.minimum(((v1 - v[ok]) / max(v1 - v0, 1e-12) * n).astype(int), n - 1)
    g = np.zeros((n, n), bool)
    g[r, c] = True
    return g


def _mask_cells(mask, n=CELLS):
    """The mask cropped to its own box, as an n x n grid of cells holding any mask pixel."""
    ys, xs = np.nonzero(mask)
    m = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    ri = np.linspace(0, m.shape[0], n + 1).astype(int)
    ci = np.linspace(0, m.shape[1], n + 1).astype(int)
    return np.array([[m[ri[i]:max(ri[i + 1], ri[i] + 1), ci[j]:max(ci[j + 1], ci[j] + 1)].any() for j in range(n)]
                     for i in range(n)])


def _iou(a, b):
    return float((a & b).sum() / max((a | b).sum(), 1))


def side_sign(mask, height, body_v, centre=0.0):
    """The side view's View: whether image right is +y or -y is the sign whose body projection overlaps the silhouette more."""
    best = None
    for s in (1, -1):
        view = View.from_mask(mask, height, centre, sign=s)
        col, row = view.pixel(body_v[:, 1], body_v[:, 2])
        n = 32
        g = _occupancy(col, -row, 0, mask.shape[1], -mask.shape[0], 0, n)
        ri = np.linspace(0, mask.shape[0], n + 1).astype(int)
        ci = np.linspace(0, mask.shape[1], n + 1).astype(int)
        m = np.array([[mask[ri[i]:ri[i + 1], ci[j]:ci[j + 1]].any() for j in range(n)] for i in range(n)])
        iou = _iou(g, m)
        if best is None or iou > best[0]:
            best = (iou, view)
    return best[1]


def _run(row_mask, c):
    """(first, last) column of the run of True that holds, or lies nearest to, column c."""
    cols = np.nonzero(row_mask)[0]
    if not len(cols):
        return None
    i = int(np.argmin(np.abs(cols - c)))
    lo = hi = i
    while lo > 0 and cols[lo - 1] == cols[lo] - 1:
        lo -= 1
    while hi + 1 < len(cols) and cols[hi + 1] == cols[hi] + 1:
        hi += 1
    return cols[lo], cols[hi]


def _spans(mask, r0, r1, c):
    """{row: (first, last) column} of the mask's component nearest (middle row, column c) within rows r0..r1: a claw's fingers
    are several runs in a row but one component with the palm and wrist above them."""
    from scipy import ndimage
    r0, r1 = max(r0, 0), min(r1, mask.shape[0] - 1)
    lab, _ = ndimage.label(mask[r0:r1 + 1])
    ys, xs = np.nonzero(lab)
    if not len(ys):
        return {}
    i = int(np.argmin(np.hypot(ys - (r1 - r0) / 2, xs - c)))
    ys, xs = np.nonzero(lab == lab[ys[i], xs[i]])
    return {int(r) + r0: (int(xs[ys == r].min()), int(xs[ys == r].max())) for r in np.unique(ys)}


def _rotz(v, k):
    c, s = [(1, 0), (0, 1), (-1, 0), (0, -1)][k % 4]
    return v @ np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]], float)


def place_part(pv, crop, origin, side, front=None, front_mask=None, at_x=None):
    """Place the part vertices `pv` (Blender axes, any scale, z up, any quarter turn) in body space.

    crop: bool mask of the part's silhouette in its crop (the crop's alpha); origin: (x0, y0) pixel of the crop's corner in the
    reference image `side` looks at. The part's quarter turn about z is the one whose side silhouette best matches the crop's;
    its silhouette box is mapped onto the crop's box in world (y and z from `side`); its width (x) is scaled so that it equals
    the `front` view's silhouette (`front_mask`) across the middle of its height range, or (no front view) the mean of the y
    and z scales. With `at_x` (world x of an off-centre part, a hand) the silhouette is the front mask's component nearest it
    over the part's rows and x is centred on it; else the run holding the trunk column, centred on the trunk. Without a front
    mask x is centred on `at_x` or the trunk. Returns (verts, report)."""
    ys, xs = np.nonzero(crop)
    if not len(ys):
        raise ValueError("place_part: the crop has no silhouette")
    x0, y0 = origin
    c0, c1, r0, r1 = xs.min() + x0, xs.max() + 1 + x0, ys.min() + y0, ys.max() + 1 + y0
    target = _mask_cells(crop)
    best = None
    for k in range(4):
        q = _rotz(pv, k)
        u = side.sign * q[:, 1]
        iou = _iou(_occupancy(u, q[:, 2], u.min(), u.max(), q[:, 2].min(), q[:, 2].max()), target)
        if best is None or iou > best[0]:
            best = (iou, k, q)
    iou, k, q = best
    u, z = side.sign * q[:, 1], q[:, 2]
    col = c0 + (u - u.min()) / (u.max() - u.min()) * (c1 - c0)           # the part's silhouette box onto the crop's, in pixels
    row = r1 - (z - z.min()) / (z.max() - z.min()) * (r1 - r0)
    out = np.empty_like(q)
    out[:, 1], out[:, 2] = side.world(col, row)
    sy, sz = (c1 - c0) / side.ppu / (u.max() - u.min()), (r1 - r0) / side.ppu / (z.max() - z.min())
    kx = (sy + sz) / 2
    cx = at_x if at_x is not None else 0.0 if front is None else front.centre
    out[:, 0] = (q[:, 0] - (q[:, 0].max() + q[:, 0].min()) / 2) * kx     # centred on 0 until cx is known
    if front is not None and front_mask is not None:
        ratios, mids = [], []
        c_at = float(front.pixel(cx, 0)[0])
        zlo, zhi = out[:, 2].min(), out[:, 2].max()
        h = (zhi - zlo) / 18
        span = None if at_x is None else _spans(front_mask, int(front.feet - zhi * front.ppu),
                                                 int(front.feet - zlo * front.ppu), c_at)
        for zz in np.linspace(zlo + 0.2 * (zhi - zlo), zhi - 0.2 * (zhi - zlo), 9):
            sel = out[np.abs(out[:, 2] - zz) < h, 0]
            r = int(round(front.feet - zz * front.ppu))
            run = span.get(r) if span is not None else _run(front_mask[r], c_at) if 0 <= r < front_mask.shape[0] else None
            w = np.percentile(sel, 99) - np.percentile(sel, 1) if len(sel) > 20 else 0
            if run and w > 0:
                ratios.append((run[1] - run[0] + 1) / front.ppu / w)
                mids.append(float(front.world((run[0] + run[1] + 1) / 2, 0)[0]))
        if ratios:
            kw = float(np.median(ratios))
            out[:, 0] *= kw
            kx *= kw
            if at_x is not None:                     # an off-centre part (a hand): x from its own silhouette run
                cx = float(np.median(mids))
    out[:, 0] += cx
    sc = (float(kx), float(sy), float(sz))
    rep = dict(turn=int(k) * 90, iou=iou, ok=bool(iou >= MIN_IOU), scale_y=sc[1], scale_z=sc[2], scale_x=sc[0],
               stretch=max(sc) / min(sc), box_px=[int(c0), int(r0), int(c1), int(r1)])
    return out, rep


# ---- ICP seating (`fidelity place`) -------------------------------------------------------------------------------

def umeyama(A: np.ndarray, B: np.ndarray, scale: bool = True):
    """s, R, t with s R A + t ~ B (least squares, a proper rotation)."""
    ma, mb = A.mean(0), B.mean(0); a, b = A - ma, B - mb
    U, S, Vt = np.linalg.svd(b.T @ a / len(A))
    D = np.eye(3); D[2, 2] = np.sign(np.linalg.det(U @ Vt))
    R = U @ D @ Vt
    s = float((S * np.diag(D)).sum() / ((a ** 2).sum() / len(A))) if scale else 1.0
    return s, R, mb - s * R @ ma


def icp(src: np.ndarray, dst: np.ndarray, iters: int = 60, scale: bool = True, init=None, sample: int = 40000, trim: float = 90):
    """Rigid (plus uniform scale) ICP of the part's vertices `src` onto the body region `dst`, matching both ways and
    dropping the worst (100 - trim)% of pairs each round. init (s, R, t) or None: centroids and bounding-box diagonals.
    Returns (s, R, t, report); the report's median and p90 residuals are in the body's units. It decides nothing."""
    from scipy.spatial import cKDTree
    rng = np.random.default_rng(0)
    S = src[rng.choice(len(src), min(sample, len(src)), replace=False)]
    D = dst[rng.choice(len(dst), min(sample, len(dst)), replace=False)]
    if init is None:
        s = float(np.linalg.norm(np.ptp(D, 0)) / np.linalg.norm(np.ptp(S, 0))) if scale else 1.0
        R = np.eye(3); t = D.mean(0) - s * S.mean(0)
    else:
        s, R, t = float(init[0]), np.asarray(init[1], float), np.asarray(init[2], float)
    kd = cKDTree(D)
    for _ in range(iters):
        X = s * S @ R.T + t
        d, j = kd.query(X); d2, k = cKDTree(X).query(D)
        a, b = d <= np.percentile(d, trim), d2 <= np.percentile(d2, trim)
        s, R, t = umeyama(np.vstack([S[a], S[k[b]]]), np.vstack([D[j[a]], D[b]]), scale)
    d, _ = kd.query(s * S @ R.T + t)
    return s, R, t, {"scale": round(s, 5), "median": round(float(np.median(d)), 5), "p90": round(float(np.percentile(d, 90)), 5),
                     "part_verts": int(len(src)), "body_verts": int(len(dst))}


def load_vertices(path) -> np.ndarray:
    """A mesh's vertices: an .npz with v, verts, vertices or co; a plain .glb (meshmath.read_glb, no extra package);
    else any mesh trimesh reads (obj, ply, a glb read_glb refuses)."""
    from pathlib import Path
    p = Path(path)
    if p.suffix == ".npz":
        with np.load(p) as z:
            key = next((k for k in ("v", "verts", "vertices", "co") if k in z), None)
            if key is None:
                raise SystemExit("place: %s has none of v, verts, vertices, co" % p)
            return np.asarray(z[key], float).reshape(-1, 3)
    if p.suffix.lower() == ".glb":
        from assetkit.monster3d import meshmath
        try:
            return np.asarray(meshmath.read_glb(p)[0], float)
        except ValueError:
            pass                                            # Draco, quantized ...: trimesh may still read it
    try:
        import trimesh
    except ImportError:
        raise SystemExit("place: %s needs trimesh (or give an .npz with v)" % p)
    m = trimesh.load(p, force="mesh")
    return np.asarray(m.vertices, float)
