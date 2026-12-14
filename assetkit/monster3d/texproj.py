"""Texture an authored monster's master from its approved concept sheets (the numpy side; Blender side: blender/texture_bl.py).

Each sheet is an orthographic view. Its camera (scale, centre, feet row) is fitted to the sheet's own silhouette, so no
per-view constants are written by hand. Every UV texel then takes the colour of each view that sees it (z-buffer depth
test), weighted by how squarely it faces that view. Marks the brief excludes are painted out of the sheets first (HSV
ranges, filled from the nearest clean pixel); texels no view sees fall back to a procedural fill. Masks (glow, ivory,
metal, ...) come from geometry boxes and colour classes named in the spec and drive the roughness / metal channels.

  py -3 -m assetkit.monster3d.texproj texture <master.blend> <spec.json> <out dir> [--size 2048]
  py -3 -m assetkit.monster3d.texproj project <prep.npz> <spec.json> <out dir>      (after texture_bl.py prep)
  py -3 -m assetkit.monster3d.texproj prep <mesh.npz> <out dir> [--size 2048] [--sets name=first:end,...]
        (a multi-set mesh: texture sets share the UV square, so texture_bl.py prep's one bake mixes them; this writes
        prep_<set>.npz per set for `project`, exact per texel; mesh.npz is mesh_bl.py's verts, faces, uv (per corner),
        sets from its per-face `mat` array or the --sets face ranges, triangles sorted by set as `author hd` wants)
  py -3 -m assetkit.monster3d.texproj compare <look.png> <sheet> <spec.json> [view]  (colour-match number)

spec.json (paths relative to the spec's folder):
  {"object": "<LOD0 mesh>", "high": "<HIGH mesh>",   or "high_npz": "refine/body_high.npz" (the texture phase sets it when
        the refine phase wrote one), "cage": 0.06, "ray": 0.12: the high-to-low bake of the tangent normal map and AO
        (texture_bl.py apply), at the --size the maps are exported at
   "views": [{"name": "front", "file": "ref/front.webp", "dir": "front"}, ...],     dir: front|back|left|right (+ "flip")
        "yaw": 35 turns the camera that many degrees about the vertical axis (a three-quarter sheet; the sign is fitted),
        "crop": [x0, y0, x1, y1] uses that part of the sheet (a close-up; keep some background in the corners; a marks sheet for it must match the cropped size) and
        "part": {"z": [6, 9]} (class box syntax) limits the mesh the camera is fitted to,
        "mark": true is a marks sheet (RGBA, alpha = where a mark is) painted over the result with the camera of "like": "<view>",
   "warp": 0.15,                           per-view too: how far the fitted camera may stretch / lean to match a different pose
   "min_overlap": 0.85, "overlap_tol": 0.01,   a view whose fitted overlap (the share of both silhouettes within overlap_tol x
        figure height of the other) stays below min_overlap is reported and not projected; the strict IoU is reported too
   "exclude": [{"h": [[0, 9], [160, 180]], "s": [70, 255], "v": [50, 255]}],        OpenCV HSV (h 0-179), optional
   "classes": {"glow": {"hsv": {"h": [[95, 125]], "s": [90, 255], "v": [160, 255]}, "rough": 0.3, "metal": 0},
               "claw": {"box": {"absx": [1.8, 9], "z": [-1, 5.3]}, "rough": 0.35}},
   "rough": 0.6}
A class applies where its colour test (on the projected albedo) and its box (on the texel's rest-pose position) both hold;
"keep": true keeps the procedural colour there instead of the projection. "thick": [0, 0.24] also tests the thickness (distance
an inward ray travels before it leaves the body: claws, spikes, horns are thin), baked by texture_bl.py prep.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage as ndi

# view name -> (direction the camera looks along, image-right axis) in Blender rest space (x = monster's left, -y forward, z up)
VIEWS = {"front": ((0, 1, 0), (1, 0, 0)), "back": ((0, -1, 0), (-1, 0, 0)),
         "left": ((-1, 0, 0), (0, 1, 0)), "right": ((1, 0, 0), (0, -1, 0))}


def camera(dirname: str, yaw: float = 0.0):
    d, r = (np.array(v, float) for v in VIEWS[dirname])
    if yaw:                                           # turn the camera about z
        c, s = np.cos(np.radians(yaw)), np.sin(np.radians(yaw))
        R = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
        d, r = R @ d, R @ r
    return d, r, np.cross(r, d)                       # right x forward = up


def sheet_mask(im: np.ndarray) -> np.ndarray:
    """The figure on a flat background: pixels far from the corner colour, largest blob only (drops insets), holes filled."""
    f = im.astype(np.int16)
    bg = np.median(np.concatenate([f[:8, :8].reshape(-1, 3), f[:8, -8:].reshape(-1, 3)]), 0)
    m = ndi.binary_opening(np.linalg.norm(f - bg, axis=2) > 14, iterations=2)
    lab, n = ndi.label(m)
    if n > 1:
        m = lab == (1 + int(np.argmax(ndi.sum(m, lab, range(1, n + 1)))))
    return ndi.binary_fill_holes(m)


def _splat(a, b, cam, shape, k=4, close=2):
    """Silhouette of projected points at 1/k resolution (closed, so a sparse vertex cloud reads as a filled shape)."""
    ppu, cx, feet = cam[:3]
    x = np.round((cx + a * ppu) / k).astype(int); y = np.round((feet - b * ppu) / k).astype(int)
    h, w = shape[0] // k + 1, shape[1] // k + 1
    ok = (x >= 0) & (x < w) & (y >= 0) & (y < h)
    s = np.zeros((h, w), bool); s[y[ok], x[ok]] = True
    return ndi.binary_fill_holes(ndi.binary_closing(s, iterations=close))


def surface_points(verts: np.ndarray, tris: np.ndarray, spacing: float, cap: int = 48) -> np.ndarray:
    """Points on every triangle, about `spacing` apart (world units): vertices alone are too sparse to read as a silhouette."""
    T = verts[tris]
    edge = np.linalg.norm(T[:, [1, 2, 0]] - T, axis=2).max(1)
    m = np.clip(np.ceil(edge / spacing).astype(int), 1, cap)
    out = [verts]
    for k in np.unique(m):
        g = np.array([(i, j) for i in range(k + 1) for j in range(k + 1 - i)], float) / k
        w = np.stack([g[:, 0], g[:, 1], 1 - g.sum(1)], 1)
        out.append(np.einsum("pk,tkc->tpc", w, T[m == k]).reshape(-1, 3))
    return np.vstack(out)


def overlap(a: np.ndarray, b: np.ndarray, tol: float = 0.01) -> float:
    """Share of both silhouettes (bool masks, same shape; b is the target) that lies within `tol` x b's height of the other.
    The one overlap metric: texproj gates views with it and qa.py gates concept views with it. A differently curled tail
    or splayed arm costs little; a shifted or mis-scaled camera costs a lot (1 % tolerance, 5 % offset fails)."""
    if not a.any() or not b.any():
        return 0.0
    it = max(int(round(tol * (np.ptp(np.nonzero(b)[0]) + 1))), 1)
    near_a, near_b = ndi.binary_dilation(a, iterations=it), ndi.binary_dilation(b, iterations=it)
    return float(((a & near_b).sum() + (b & near_a).sum()) / (a.sum() + b.sum()))


def fit_view(verts: np.ndarray, mask: np.ndarray, dirname: str, tris: np.ndarray = None, yaw: float = 0.0,
             yaw_search: float = None, warp: float = 0.0, tol: float = 0.01) -> dict:
    """Orthographic camera (ppu, cx, feet[, yaw]) that lays the mesh's silhouette over the sheet's. Several starts (scale
    from the silhouette's height, width and bounding area; offset from its bounding box and its centroid; both signs of
    a given yaw) each run a pattern search on scale and shift (and yaw, within +-yaw_search degrees, default 15 when a
    yaw is given), and the best overlap (IoU) wins. A start only has to be near: a horn or crest the mesh lacks, or a
    pose that differs, throws off the height alone. `warp` (0 = rigid) lets the horizontal scale vary by +-warp and the
    figure lean sideways by up to warp per unit of height: a sheet drawn in a slightly different pose than the mesh's rest
    pose (arms splayed, tail curled) is matched by that much, and the texture is stretched by no more.
    Returns the camera, the strict overlap "iou", and "overlap": the share of both silhouettes that lies within `tol` x
    the figure's height of the other (a tail curled differently costs the IoU a lot and the projection little)."""
    ys, xs = np.nonzero(mask)
    mh, mw = ys.max() - ys.min() + 1, xs.max() - xs.min() + 1
    yaw_search = (15.0 if yaw else 0.0) if yaw_search is None else yaw_search
    k0 = max(1, min(4, int(tol * mh)))                      # coarse grid cell <= tolerance, else tol is below one cell
    pts = verts
    if tris is not None:
        ppu0 = mh / max(np.ptp(verts[:, 2]), 1e-6)
        # cap: enough points per edge to reach the spacing across the whole sheet, so the fine grid stays filled
        pts = surface_points(verts, tris, k0 * 0.7 / ppu0, max(48, int(max(mask.shape) / (k0 * 0.7)) + 1))    # dense points on the surface, for the silhouette

    def score(c, k):
        tgt = mask[::k, ::k]
        _, r, u = camera(dirname, c[3])
        x, z = pts @ r, pts @ u
        s = _splat(x * c[4] + z * c[5], z, c, mask.shape, k, 2 * k0 // k)[:tgt.shape[0], :tgt.shape[1]]
        t = np.zeros_like(s); t[:tgt.shape[0], :tgt.shape[1]] = tgt[:s.shape[0], :s.shape[1]]
        return (s & t).sum() / max((s | t).sum(), 1)

    def search(c0, k, step):
        c, sc = c0.copy(), score(c0, k)
        while step[1] > 0.5:
            moved = False
            for i in range(6):
                if not step[i]:
                    continue
                for sgn in (-1, 1):
                    n = c.copy(); n[i] += sgn * step[i]
                    if (i == 3 and abs(n[3] - c0[3]) > yaw_search) or (i == 4 and abs(n[4] - 1) > warp) \
                            or (i == 5 and abs(n[5]) > warp):
                        continue
                    s = score(n, k)
                    if s > sc + 1e-6:
                        sc, c, moved = s, n, True
            if not moved:
                step /= 2
        return c, sc

    cy, cxm = ys.mean(), xs.mean()
    seeds = []
    for y0 in ([yaw, -yaw] if yaw else [0.0]):
        _, r, u = camera(dirname, y0)
        a, b = verts @ r, verts @ u
        pa, pb = max(np.ptp(a), 1e-6), max(np.ptp(b), 1e-6)
        for ppu in (mh / pb, mw / pa, np.sqrt(mh * mw / (pa * pb))):
            feet = ys.max() + 1 + b.min() * ppu
            for cx in ((xs.min() + xs.max()) / 2 - (a.min() + a.max()) / 2 * ppu, cxm - a.mean() * ppu):
                seeds.append(np.array([ppu, cx, feet, y0, 1.0, 0.0]))
    best, cam = -1.0, None
    for c0 in seeds:
        c, sc = search(c0, k0, np.array([0.04 * c0[0], 12.0, 12.0, 4.0 if yaw_search else 0.0, 0.04 if warp else 0.0, 0.04 if warp else 0.0]))
        if sc > best:
            best, cam = sc, c
    k = 1
    if k0 > 1:                                              # polish at full resolution: a coarse grid leaves +-k px
        cam, best = search(cam, 1, np.array([float(k0), float(k0), float(k0), 0.5 if yaw_search else 0.0, 0.01 if warp else 0.0, 0.01 if warp else 0.0]))
    _, r, u = camera(dirname, cam[3]); x, z = pts @ r, pts @ u
    tgt = mask[::k, ::k]
    m = _splat(x * cam[4] + z * cam[5], z, cam, mask.shape, k, 2 * k0 // k)[:tgt.shape[0], :tgt.shape[1]]
    t = tgt[:m.shape[0], :m.shape[1]]; m = m[:t.shape[0], :t.shape[1]]
    ov = overlap(m, t, tol)
    return {"ppu": float(cam[0]), "cx": float(cam[1]), "feet": float(cam[2]), "yaw": float(cam[3]), "aspect": float(cam[4]),
            "lean": float(cam[5]), "iou": float(best), "overlap": ov}


def pixels(pts: np.ndarray, dirname: str, cam: dict):
    """Image pixel (x, y) of world points under the fitted camera, and their depth along the view direction."""
    d, r, u = camera(dirname, cam.get("yaw", 0.0))
    a, b = pts @ r, pts @ u
    return cam["cx"] + (a * cam.get("aspect", 1.0) + b * cam.get("lean", 0.0)) * cam["ppu"], cam["feet"] - b * cam["ppu"], pts @ d


def zbuffer(verts: np.ndarray, tris: np.ndarray, dirname: str, cam: dict, shape) -> np.ndarray:
    """Nearest depth per pixel (inf = empty): a plain scanline-free rasteriser, one triangle at a time."""
    h, w = shape
    x, y, z = pixels(verts, dirname, cam)
    D = np.full((h, w), np.inf, np.float32)
    for t in tris:
        xs, ys, zs = x[t], y[t], z[t]
        x0, x1 = max(int(np.floor(xs.min())), 0), min(int(np.ceil(xs.max())), w - 1)
        y0, y1 = max(int(np.floor(ys.min())), 0), min(int(np.ceil(ys.max())), h - 1)
        if x0 > x1 or y0 > y1:
            continue
        den = (ys[1] - ys[2]) * (xs[0] - xs[2]) + (xs[2] - xs[1]) * (ys[0] - ys[2])
        if abs(den) < 1e-9:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1), np.arange(y0, y1 + 1))
        l0 = ((ys[1] - ys[2]) * (gx - xs[2]) + (xs[2] - xs[1]) * (gy - ys[2])) / den
        l1 = ((ys[2] - ys[0]) * (gx - xs[2]) + (xs[0] - xs[2]) * (gy - ys[2])) / den
        l2 = 1 - l0 - l1
        inside = (l0 >= -1e-6) & (l1 >= -1e-6) & (l2 >= -1e-6)
        zz = np.where(inside, l0 * zs[0] + l1 * zs[1] + l2 * zs[2], np.inf)
        sub = D[y0:y1 + 1, x0:x1 + 1]
        np.minimum(sub, zz, out=sub)
    return D


def paint_out(im: np.ndarray, rules: list) -> np.ndarray:
    """Replace pixels matching any HSV rule (OpenCV scale: h 0-179, s and v 0-255) with the nearest untouched pixel, softened."""
    if not rules:
        return im
    from skimage.color import rgb2hsv
    hsv = rgb2hsv(im / 255.0) * np.array([179, 255, 255])
    bad = np.zeros(im.shape[:2], bool)
    for r in rules:
        bad |= hsv_test(hsv, r)
    bad = ndi.binary_dilation(bad, iterations=3)
    return fill_from_valid(im.astype(np.float32), ~bad).astype(im.dtype)


def hsv_test(hsv: np.ndarray, rule: dict) -> np.ndarray:
    hh = np.zeros(hsv.shape[:2], bool)
    for lo, hi in rule.get("h", [[0, 179]]):
        hh |= (hsv[..., 0] >= lo) & (hsv[..., 0] <= hi)
    (s0, s1), (v0, v1) = rule.get("s", [0, 255]), rule.get("v", [0, 255])
    return hh & (hsv[..., 1] >= s0) & (hsv[..., 1] <= s1) & (hsv[..., 2] >= v0) & (hsv[..., 2] <= v1)


def fill_from_valid(img: np.ndarray, valid: np.ndarray, soften: float = 2.0) -> np.ndarray:
    """Every invalid pixel takes its nearest valid pixel's colour, then the filled part is blurred a little."""
    if valid.all() or not valid.any():
        return img
    idx = ndi.distance_transform_edt(~valid, return_distances=False, return_indices=True)
    out = img[tuple(idx)]
    blur = np.stack([ndi.gaussian_filter(out[..., c], soften) for c in range(out.shape[2])], -1)
    return np.where(valid[..., None], img, blur)


def load_sheet(path, flip=False, crop=None):
    im = np.asarray(Image.open(path).convert("RGB"))
    if flip:
        im = im[:, ::-1].copy()
    if crop:
        x0, y0, x1, y1 = crop
        im = im[y0:y1, x0:x1].copy()
    return im, sheet_mask(im)


def box_test(box: dict, pos: np.ndarray) -> np.ndarray:
    """Positions inside a box given as {"x"|"y"|"z"|"absx"|...: [lo, hi]} (the class box syntax)."""
    m = np.ones(pos.shape[:-1], bool)
    for ax, key in ((0, "x"), (1, "y"), (2, "z")):
        for kk, val in ((key, pos[..., ax]), ("abs" + key, np.abs(pos[..., ax]))):
            if kk in box:
                lo, hi = box[kk]; m &= (val >= lo) & (val <= hi)
    return m


def _sees(P, N, v, cam, D, mask):
    """Weight of each texel for a view: facing the camera, not behind something nearer, inside the sheet's figure."""
    px, py, td = pixels(P, v["dir"], cam)
    ix = np.clip(np.round(px).astype(int), 0, mask.shape[1] - 1); iy = np.clip(np.round(py).astype(int), 0, mask.shape[0] - 1)
    inner = ndi.binary_erosion(mask, iterations=3)                 # edge pixels carry the background
    eps = max(0.03, 4.0 / cam["ppu"])
    vis = (td - D[iy, ix] < eps) & inner[iy, ix]
    d = camera(v["dir"], cam.get("yaw", 0.0))[0]
    return px, py, np.clip(-(N @ d), 0, 1) ** 2 * vis, vis


def project(prep: dict, views: list, exclude=(), on_view=None, min_overlap=0.85, warp=0.0, tol=0.01):
    """prep: pos (S,S,3), nrm (S,S,3), cov (S,S) bool, verts (n,3), tris (m,3). views: [{name, file, dir, flip?, yaw?, crop?,
    part?, mark?, like?}]. Returns (albedo weighted by visibility, weight sum, per-view report). Texels with weight 0 are
    for the fallback. A view fitted below `min_overlap` is reported ("used": false) and left out; a marks view is painted over."""
    pos, nrm, cov = prep["pos"], prep["nrm"], prep["cov"].astype(bool)
    nrm = nrm / np.maximum(np.linalg.norm(nrm, axis=2, keepdims=True), 1e-6)
    P, N = pos[cov], nrm[cov]
    acc = np.zeros((len(P), 3), np.float32); wsum = np.zeros(len(P), np.float32); report = []
    fitted = {}; marks = []
    for v in views:
        if v.get("mark"):
            marks.append(v); continue
        im, mask = v["image"] if "image" in v else load_sheet(v["file"], v.get("flip", False), v.get("crop"))
        im = paint_out(im, exclude)
        verts, tris = prep["verts"], prep["tris"]
        if v.get("part"):                                          # fit to a part of the mesh (a close-up sheet)
            keep = box_test(v["part"], verts)[tris].all(1)
            tris = tris[keep]
            used = np.unique(tris); verts = verts[used]; tris = np.searchsorted(used, tris)
        cam = fit_view(verts, mask, v["dir"], tris, v.get("yaw", 0.0), v.get("yaw_search"), v.get("warp", warp), tol)
        rep = {"view": v["name"], **cam, "min_overlap": min_overlap, "used": cam["overlap"] >= min_overlap}
        if rep["used"]:
            D = zbuffer(prep["verts"], prep["tris"], v["dir"], cam, mask.shape)
            px, py, w, vis = _sees(P, N, v, cam, D, mask)
            if v.get("part"):
                w = w * box_test(v["part"], P)
            col = np.stack([ndi.map_coordinates(im[..., c].astype(np.float32), [py, px], order=1, mode="nearest")
                            for c in range(3)], -1) / 255
            acc += col * w[:, None]; wsum += w
            rep["visible"] = float((w > 0).mean())
            fitted[v["name"]] = (v, cam, D, mask)
        report.append(rep)
        if on_view:
            on_view(rep)
    out = np.zeros(cov.shape + (3,), np.float32); ws = np.zeros(cov.shape, np.float32)
    out[cov] = acc / np.maximum(wsum, 1e-6)[:, None]; ws[cov] = wsum
    for m in marks:                                               # marks sheet: RGBA in the frame of the view it names
        if m.get("like") not in fitted:
            report.append({"view": m["name"], "used": False}); continue
        v, cam, D, mask = fitted[m["like"]]
        rgba = np.asarray(Image.open(m["file"]).convert("RGBA"))
        if v.get("flip"):
            rgba = rgba[:, ::-1]
        if rgba.shape[:2] != mask.shape:
            raise SystemExit("marks sheet %s is %s, its view %s is %s" % (m["name"], rgba.shape[:2], m["like"], mask.shape))
        px, py, w, vis = _sees(P, N, v, cam, D, mask)
        samp = [ndi.map_coordinates(rgba[..., c].astype(np.float32), [py, px], order=1, mode="nearest") for c in range(4)]
        a = (samp[3] / 255) * np.clip(w * 2, 0, 1)
        flat = np.zeros(cov.shape, np.float32); flat[cov] = a
        col = np.zeros(cov.shape + (3,), np.float32); col[cov] = np.stack(samp[:3], -1) / 255
        out = out * (1 - flat[..., None]) + col * flat[..., None]
        ws = np.maximum(ws, flat)
        report.append({"view": m["name"], "used": True, "like": m["like"], "painted": float((a > 0.5).mean())})
    return out, ws, report


def texel_raster(verts, faces, uv, size, sel=None):
    """pos, nrm (size, size, 3) and cov (size, size) of the faces `sel` (one texture set; all when None) in their UVs, rows
    bottom-up as Blender's images (texture_bl.py prep's layout): each covered texel's rest position and normal (area-weighted
    vertex normals) by barycentric interpolation in the face whose UV triangle holds its centre. uv: (m, 3, 2) per corner."""
    from PIL import ImageDraw
    V, F, U = (np.asarray(x, np.float64) for x in (verts, faces, uv))
    F = F.astype(np.int64)
    fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    VN = np.zeros_like(V)
    for k in range(3):
        np.add.at(VN, F[:, k], fn)
    VN /= np.maximum(np.linalg.norm(VN, axis=1, keepdims=True), 1e-12)
    sel = np.arange(len(F)) if sel is None else np.asarray(sel, np.int64)
    im = Image.new("I", (size, size), 0)
    dr = ImageDraw.Draw(im)
    for j, f in enumerate(sel):                       # face ids, row = v * size (bottom-up)
        dr.polygon([(u * size, v * size) for u, v in U[f]], fill=j + 1)
    fid = np.asarray(im, np.int64) - 1
    cov = fid >= 0
    yy, xx = np.nonzero(cov)
    fi = sel[fid[yy, xx]]
    t = U[fi]
    v0, v1, v2 = t[:, 1] - t[:, 0], t[:, 2] - t[:, 0], np.stack([(xx + .5) / size, (yy + .5) / size], 1) - t[:, 0]
    d00, d01, d11 = (v0 * v0).sum(1), (v0 * v1).sum(1), (v1 * v1).sum(1)
    d20, d21 = (v2 * v0).sum(1), (v2 * v1).sum(1)
    den = d00 * d11 - d01 * d01
    den = np.where(np.abs(den) < 1e-18, 1e-18, den)
    bv, bw = (d11 * d20 - d01 * d21) / den, (d00 * d21 - d01 * d20) / den
    bc = np.clip(np.stack([1 - bv - bw, bv, bw], 1), 0, 1)   # edge texels whose centre falls just outside: clamp
    bc /= np.maximum(bc.sum(1, keepdims=True), 1e-12)
    pos, nrm = np.zeros((size, size, 3), np.float32), np.zeros((size, size, 3), np.float32)
    pos[yy, xx] = (V[F[fi]] * bc[..., None]).sum(1)
    nrm[yy, xx] = (VN[F[fi]] * bc[..., None]).sum(1)
    return pos, nrm, cov


def cmd_prep(mesh_npz, out, size=2048, sets=None):
    """prep_<set>.npz per texture set (module docstring): pos, nrm, cov of the set's faces; verts and every face (all
    sets occlude) for the z-buffer."""
    with np.load(mesh_npz) as d:
        V, F, U = d["verts"], d["faces"], d["uv"]
        mat = d["mat"] if "mat" in d else None
    if sets:
        groups = {n: np.arange(int(a), int(b)) for n, (a, b) in sets.items()}
    elif mat is not None:
        groups = {str(k): np.nonzero(mat == k)[0] for k in np.unique(mat)}
    else:
        groups = {"0": np.arange(len(F))}
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    for n, sel in groups.items():
        pos, nrm, cov = texel_raster(V, F, U, size, sel)
        np.savez_compressed(out / ("prep_%s.npz" % n), pos=pos, nrm=nrm, cov=cov, verts=V, tris=F)
        print("set %s: %d faces, %.0f%% of texels" % (n, len(sel), 100 * cov.mean()))
    return list(groups)


def procedural(shape, base, seed=7) -> np.ndarray:
    """Fallback fill: the mean projected colour with low-frequency noise (texels no sheet sees: soles, armpits, under-jaw)."""
    rng = np.random.default_rng(seed)
    n = ndi.zoom(rng.random((16, 16)), shape[0] / 16, order=3)[:shape[0], :shape[1]]
    return np.clip(np.asarray(base, np.float32) * (0.75 + 0.5 * n[..., None]), 0, 1)


def blend_fallback(proj, wsum, cov, keep=None, fallback=None):
    """Seen texels keep the projection; unseen ones take `fallback` (default: the projection's own colours spread over the
    hole by nearest fill, times procedural noise); then everything outside the UV islands is filled for texture filtering."""
    seen = wsum > 0.02
    if fallback is None:
        base = proj[seen & cov].mean(0) if (seen & cov).any() else np.array([0.3, 0.3, 0.3])
        fallback = (fill_from_valid(proj, seen, 6.0) * (0.85 + 0.3 * procedural(proj.shape[:2], 1.0)) if seen.any()
                    else procedural(proj.shape[:2], base))
    t = np.clip(wsum / 0.15, 0, 1)[..., None]
    alb = proj * t + fallback * (1 - t)
    if keep is not None:
        k = keep[..., None]; alb = alb * (1 - k) + fallback * k
    return fill_from_valid(alb, cov, 2.0)


def class_masks(spec: dict, alb: np.ndarray, pos: np.ndarray, cov: np.ndarray, thick: np.ndarray = None) -> dict:
    """name -> float mask (S,S): the class's colour test on the albedo times its box test on the rest-pose position times
    its thickness test (when the class has "thick" [lo, hi] and the prep baked a thickness map)."""
    from skimage.color import rgb2hsv
    hsv = rgb2hsv(np.clip(alb, 0, 1)) * np.array([179, 255, 255])
    out = {}
    for name, c in (spec.get("classes") or {}).items():
        m = hsv_test(hsv, c["hsv"]) if "hsv" in c else np.ones(cov.shape, bool)
        m &= box_test(c.get("box", {}), pos)
        if "thick" in c and thick is not None:
            m &= (thick >= c["thick"][0]) & (thick <= c["thick"][1])
        out[name] = ndi.gaussian_filter(m.astype(np.float32), 1.0) * cov
    return out


def rough_metal(spec: dict, masks: dict, shape):
    rough = np.full(shape, float(spec.get("rough", 0.6)), np.float32); metal = np.zeros(shape, np.float32)
    for name, m in masks.items():
        c = spec["classes"][name]
        if "rough" in c:
            rough = rough * (1 - m) + c["rough"] * m
        if "metal" in c:
            metal = metal * (1 - m) + c["metal"] * m
    return rough, metal


def colour_match(look: np.ndarray, ref: np.ndarray, sigma: float = 8.0) -> float:
    """Mean CIE76 colour difference (Lab) between two same-sized RGB images over the pixels both show as figure, after a
    blur of `sigma` px (so the scale pattern does not count, the colours do). 0 is identical; below ~10 reads as the same."""
    from skimage.color import rgb2lab
    both = ndi.binary_erosion(sheet_mask(look) & sheet_mask(ref), iterations=4)
    if not both.any():
        return float("nan")
    lab = [rgb2lab(np.stack([ndi.gaussian_filter(i[..., c].astype(float), sigma) for c in range(3)], -1) / 255)
           for i in (look, ref)]
    return float(np.linalg.norm(lab[0] - lab[1], axis=2)[both].mean())


# --- CLI -------------------------------------------------------------------------------------------------------------

def _spec(p):
    p = Path(p); s = json.loads(p.read_text())
    for v in s["views"]:
        v["file"] = str((p.parent / v["file"]).resolve())
    return s


def _png(path, a):
    Image.fromarray((np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8)).save(path)


def cmd_project(prep_npz, spec_path, out):
    spec = _spec(spec_path); out = Path(out); out.mkdir(parents=True, exist_ok=True)
    P = np.load(prep_npz)
    prep = {k: P[k] for k in ("pos", "nrm", "cov", "verts", "tris") + (("thick",) if "thick" in P else ())}
    for k in ("pos", "nrm", "cov", "thick"):
        if k not in prep:
            continue
        prep[k] = prep[k][::-1]                                     # Blender image rows run bottom-up
    proj, ws, rep = project(prep, spec["views"], spec.get("exclude", []), lambda r: print("view", r),
                           float(spec.get("min_overlap", 0.85)), float(spec.get("warp", 0.0)), float(spec.get("overlap_tol", 0.01)))
    cov = prep["cov"].astype(bool)
    alb = blend_fallback(proj, ws, cov)
    masks = class_masks(spec, alb, prep["pos"], cov, prep.get("thick"))
    keep = np.max([masks[n] for n, c in spec.get("classes", {}).items() if c.get("keep")] or [np.zeros(cov.shape)], 0)
    if keep.any():
        alb = blend_fallback(proj, ws, cov, keep)
    rough, metal = rough_metal(spec, masks, cov.shape)
    _png(out / "albedo.png", alb)
    _png(out / "roughness.png", np.repeat(rough[..., None], 3, 2))
    _png(out / "metal.png", np.repeat(metal[..., None], 3, 2))
    for n, m in masks.items():
        _png(out / ("mask_%s.png" % n), np.repeat(m[..., None], 3, 2))
    stats = {"views": rep, "projected": float((ws[cov] > 0.02).mean())}
    (out / "texture.json").write_text(json.dumps(stats, indent=1))
    print("projected %.0f%% of texels" % (100 * stats["projected"]))
    return stats


def cmd_compare(look, sheet, spec_path=None, view="front", flip=False):
    a = np.asarray(Image.open(look).convert("RGB")); b = np.asarray(Image.open(sheet).convert("RGB"))
    if flip:
        b = b[:, ::-1]
    ma, mb = (np.argwhere(sheet_mask(i)) for i in (a, b))
    crop = lambda i, m: i[m[:, 0].min():m[:, 0].max() + 1, m[:, 1].min():m[:, 1].max() + 1]  # noqa: E731
    a, b = crop(a, ma), crop(b, mb)
    h = 512; fit = lambda i: np.asarray(Image.fromarray(i).resize((max(int(i.shape[1] * h / i.shape[0]), 1), h)))  # noqa: E731
    a, b = fit(a), fit(b)
    w = min(a.shape[1], b.shape[1]); de = colour_match(a[:, :w], b[:, :w])
    pair = np.hstack([b, a])
    Image.fromarray(pair).save(str(Path(look).with_name(Path(look).stem + "_vs_sheet.png")))
    print("colour match dE76 %.2f" % de)
    return de, pair


def bake_args(spec, base) -> list:
    """texture_bl.py apply's high-to-low bake options from the spec: "high" (a mesh in the master) or "high_npz" (refine's
    high-poly, relative to the spec's folder), "cage" and "ray" (cage extrusion and max ray distance, Blender units)."""
    a = ["--high", spec["high"]] if "high" in spec else []
    if "high" not in spec and spec.get("high_npz"):
        p = Path(base) / spec["high_npz"]
        if not p.is_file():
            raise FileNotFoundError("texproj: no high-poly %s (the refine phase writes refine/body_high.npz)" % p)
        a = ["--high-npz", str(p)]
    for k in ("cage", "ray"):
        if k in spec:
            a += ["--" + k, "%g" % float(spec[k])]
    return a


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if not a or a[0] not in ("texture", "project", "compare", "prep"):
        raise SystemExit(__doc__)
    if a[0] == "prep":
        sets = {n: r.split(":") for n, r in (x.split("=", 1) for x in a[a.index("--sets") + 1].split(","))}             if "--sets" in a else None
        return cmd_prep(a[1], a[2], int(a[a.index("--size") + 1]) if "--size" in a else 2048, sets)
    if a[0] == "project":
        return cmd_project(*a[1:4])
    if a[0] == "compare":
        return cmd_compare(*a[1:])
    from assetkit.monster3d import common
    import subprocess
    master, spec_path, out = (str(Path(x).resolve()) for x in a[1:4])
    size = a[a.index("--size") + 1] if "--size" in a else "2048"
    bl = Path(__file__).parent / "blender" / "texture_bl.py"
    run = lambda *x: subprocess.run([str(common.BLENDER), "-b", *x], check=True)  # noqa: E731
    Path(out).mkdir(parents=True, exist_ok=True)
    spec = json.loads(Path(spec_path).read_text())
    extra = ["--object", spec["object"]] if "object" in spec else []
    run(master, "-noaudio", "--python", str(bl), "--", "prep", str(Path(out) / "prep.npz"), "--size", size, *extra)
    cmd_project(str(Path(out) / "prep.npz"), spec_path, out)
    hi = bake_args(spec, Path(spec_path).parent)
    run(master, "-noaudio", "--python", str(bl), "--", "apply", out, "--size", size, *extra, *hi)
    rep = json.loads((Path(out) / "texture.json").read_text())["views"]
    dirs = ",".join("%s:%.4f:%.4f" % (r["view"], *camera(v["dir"], r["yaw"])[0][:2])
                    for r, v in ((r, next(v for v in spec["views"] if v["name"] == r["view"])) for r in rep if "yaw" in r))
    run(master, "-noaudio", "--python", str(bl), "--", "look", str(Path(out) / "look.png"), "--dirs", dirs, *extra)
    pairs = []                                                      # QA sheet: concept sheet | look, one row per view
    for r in rep:
        if "yaw" not in r:
            continue
        v = next(v for v in spec["views"] if v["name"] == r["view"])
        sheet = Path(spec_path).parent / v["file"]
        if v.get("crop"):
            continue
        de, pair = cmd_compare(str(Path(out) / ("look_%s.png" % r["view"])), str(sheet), None, r["view"], v.get("flip", False))
        pairs.append(np.asarray(Image.fromarray(pair).resize((1024, max(int(pair.shape[0] * 1024 / pair.shape[1]), 1)))))
    if pairs:
        Image.fromarray(np.vstack(pairs)).save(str(Path(out) / "qa.png"))


if __name__ == "__main__":
    main()
