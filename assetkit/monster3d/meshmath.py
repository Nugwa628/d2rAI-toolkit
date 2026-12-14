"""Pure-numpy parts of the monster mesh refine step (assetkit/monster3d/blender/mesh_bl.py): reading a glb, normalising a
generated body, measuring landmarks, the polar outline/ratio grid a part is morphed with, islands and the mesh gate.

No scipy and no bpy, so Blender's own Python can import it (mesh_bl.py loads it by path). Meshes are (verts (n,3) float,
faces (m,3) int). Blender axes: z up, the monster faces -y, feet at z = 0. Nothing here is tuned to one monster: heights are
fractions of the body height or measured landmarks, and every constant is a parameter.
"""
import json
import struct
from pathlib import Path

import numpy as np

_GLTF_FWD = {"+z": (0, -1), "-z": (0, 1), "+x": (1, 0), "-x": (-1, 0)}   # glTF forward axis -> (x, y) in Blender axes
_COMP = {5121: np.uint8, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
_NCOMP = {"SCALAR": 1, "VEC3": 3}


def _node_matrix(n):
    """4x4 (row-vector convention: p @ M) local matrix of a glTF node, from `matrix` or translation/rotation/scale."""
    if "matrix" in n:
        return np.array(n["matrix"], float).reshape(4, 4)        # glTF stores column-major, which read row-major is M.T
    x, y, z, w = n.get("rotation", (0, 0, 0, 1))
    k = np.sqrt(x * x + y * y + z * z + w * w) or 1.0
    x, y, z, w = x / k, y / k, z / k, w / k
    R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    M = np.eye(4)
    M[:3, :3] = R * np.array(n.get("scale", (1, 1, 1)), float)    # column j scaled: M = T R S as a column-vector matrix
    M[:3, 3] = n.get("translation", (0, 0, 0))
    return M.T


def read_glb(path):
    """Positions and triangles of every mesh of a plain .glb (float positions, no Draco/quantization/sparse accessors), joined,
    with the node hierarchy applied (translation, rotation, non-uniform scale or matrix). Handles interleaved (byteStride) and
    unindexed primitives. Anything else (another primitive mode, a required extension, an external buffer) raises ValueError."""
    raw = Path(path).read_bytes()
    if raw[:4] != b"glTF":
        raise ValueError("%s: not a binary glTF (.glb)" % path)
    js, blob, off = None, b"", 12
    while off + 8 <= len(raw):
        n, kind = struct.unpack_from("<II", raw, off)
        body = raw[off + 8:off + 8 + n]
        if kind == 0x4E4F534A:
            js = json.loads(body)
        elif kind == 0x004E4942 and not blob:
            blob = body
        off += 8 + n
    if js is None:
        raise ValueError("%s: no JSON chunk" % path)
    if js.get("extensionsRequired"):
        raise ValueError("%s: needs glTF extensions %s (plain glb only: no Draco or quantization)" % (path, js["extensionsRequired"]))

    def acc(i, want):
        a = js["accessors"][i]
        if a.get("sparse") or a.get("normalized") or "bufferView" not in a or a["componentType"] not in want:
            raise ValueError("%s: accessor %d is sparse, normalized, empty or of an unsupported type" % (path, i))
        bv = js["bufferViews"][a["bufferView"]]
        if js["buffers"][bv["buffer"]].get("uri"):
            raise ValueError("%s: external buffer (plain glb only)" % path)
        k, dt = _NCOMP[a["type"]], np.dtype(want[a["componentType"]])
        stride = bv.get("byteStride") or k * dt.itemsize
        start = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
        need = stride * (a["count"] - 1) + k * dt.itemsize
        if a["count"] and start + need > len(blob):
            raise ValueError("%s: accessor %d runs past the buffer" % (path, i))
        rows = np.lib.stride_tricks.as_strided(np.frombuffer(blob, np.uint8, len(blob) - start, start),
                                               (a["count"], k * dt.itemsize), (stride, 1))
        arr = np.ascontiguousarray(rows).view(dt).reshape(a["count"], k)
        return arr if k > 1 else arr[:, 0]

    def mesh(mi, M):
        out = []
        for p in js["meshes"][mi]["primitives"]:
            if p.get("mode", 4) != 4:
                raise ValueError("%s: primitive mode %s is not triangles" % (path, p.get("mode")))
            v = acc(p["attributes"]["POSITION"], {5126: np.float32}).astype(np.float64)
            v = (np.hstack([v, np.ones((len(v), 1))]) @ M)[:, :3]
            if "indices" in p:
                idx = acc(p["indices"], {5121: np.uint8, 5123: np.uint16, 5125: np.uint32}).astype(np.int64)
            else:
                idx = np.arange(len(v), dtype=np.int64)
            if len(idx) % 3:
                raise ValueError("%s: %d indices is not a whole number of triangles" % (path, len(idx)))
            out.append((v, idx.reshape(-1, 3)))
        return out

    parts = []

    def walk(ni, parent):
        n = js["nodes"][ni]
        M = _node_matrix(n) @ parent
        if "mesh" in n:
            parts.extend(mesh(n["mesh"], M))
        for c in n.get("children", []):
            walk(c, M)
    if js.get("nodes"):
        scene = js.get("scenes", [{}])[js.get("scene", 0)] if js.get("scenes") else {}
        kids = {c for n in js["nodes"] for c in n.get("children", [])}
        for r in scene.get("nodes", [i for i in range(len(js["nodes"])) if i not in kids]):
            walk(r, np.eye(4))
    else:
        for mi in range(len(js.get("meshes", []))):
            parts.extend(mesh(mi, np.eye(4)))
    if not parts:
        raise ValueError("%s: no mesh" % path)
    vs, fs, base = [], [], 0
    for v, f in parts:
        vs.append(v); fs.append(f + base); base += len(v)
    return np.concatenate(vs), np.concatenate(fs).astype(np.int32)


def trunk_centre(v, z, tol, win):
    """(x, y) of the trunk at height z: the median of the slice, refined to the points within win of it, so a lone arm or tail
    in the slice does not pull the centre."""
    s = v[np.abs(v[:, 2] - z) < tol][:, :2]
    c = np.median(s, 0)
    for _ in range(3):
        near = s[np.hypot(*(s - c).T) < win]
        if len(near):
            c = np.median(near, 0)
    return c


def normalise(v, height, forward="+z", offset=(0.0, 0.0), trunk=0.62):
    """glTF (y up) vertices -> Blender axes: facing -y, feet at z = 0, top at `height`, the trunk (a chest slice at `trunk` of the
    height, not the bounding box: a tail or a raised weapon would shift that) centred on x = y = 0 plus `offset`."""
    v = np.stack([v[:, 0], -v[:, 2], v[:, 1]], 1).astype(np.float64)
    fx, fy = _GLTF_FWD[forward]
    t = np.arctan2(-1, 0) - np.arctan2(fy, fx)
    c, s = np.cos(t), np.sin(t)
    v[:, :2] = v[:, :2] @ np.array([[c, s], [-s, c]])
    v[:, 2] -= v[:, 2].min()
    v *= height / v[:, 2].max()
    v[:, :2] -= trunk_centre(v, trunk * height, 0.005 * height, 0.1 * height)
    v[:, :2] += offset
    return v


def find_neck(v, lo=0.7, hi=0.85, band=0.15, dz=0.004):
    """The slimmest central slice (x extent times y extent) between lo and hi of the body height: (z, radius, (x, y) centre).
    `band` is the half-width (fraction of the height) of the central strip measured, which leaves out arms at that height;
    lo/hi bracket the neck (above hi the head's own top is slimmer), a spec gives them or `neck_z` outright."""
    H = v[:, 2].max()
    s = v[(np.abs(v[:, 0]) < band * H) & (v[:, 2] > lo * H) & (v[:, 2] < hi * H)]
    k = ((s[:, 2] - lo * H) / (dz * H)).astype(int)
    best = None
    for i in np.unique(k):
        b = s[k == i]
        if len(b) < 20:
            continue
        wx = np.percentile(b[:, 0], 99) - np.percentile(b[:, 0], 1)
        wy = np.percentile(b[:, 1], 99) - np.percentile(b[:, 1], 1)
        if best is None or wx * wy < best[0]:
            best = (wx * wy, lo * H + (i + 0.5) * dz * H, (wx + wy) / 4, b[:, :2].mean(0))
    if best is None:
        raise ValueError("no slice between %.2f and %.2f of the height" % (lo, hi))
    return best[1], best[2], best[3]


def radius_at(v, origin, axis, band=0.15, tol=0.004):
    """Mean radius of the body around `axis` in the slab through `origin` (`tol` of the height thick either side), the central
    strip of half-width `band` of the height only (which leaves out arms), measured like find_neck's slice."""
    H = v[:, 2].max() - v[:, 2].min()
    p = (v - origin) @ frame(origin, axis).T
    s = p[(np.abs(p[:, 2]) < tol * H) & (np.hypot(p[:, 0], p[:, 1]) < band * H)]
    if len(s) < 20:
        raise ValueError("no body at the region origin %s" % np.round(origin, 3).tolist())
    w = [np.percentile(s[:, i], 99) - np.percentile(s[:, i], 1) for i in (0, 1)]
    return float(sum(w) / 4)


def neck_region(landmarks, v, chain=None):
    """{"origin", "axis"} of the neck from the donor classification's landmarks (rigfit.measure_landmarks): the axial chain's
    measured neck slice (its fraction along root -> tip), re-centred on the body there, and the direction from it to the chain's
    tip (the head). None when the chain is absent or has no neck bone: the caller then falls back to find_neck (upright)."""
    ch = landmarks["chains"]
    e = ch.get(chain) if chain else next((c for k, c in sorted(ch.items()) if k.startswith("axial") and c.get("present")), None)
    if not e or not e.get("present") or "neck" not in e:
        return None
    return _on_chain(e, e["neck"][1], v, 0.15 * landmarks["height"])


def _on_chain(e, frac, v, near_r):
    """{"origin", "axis"}: the point `frac` of the way along the measured chain e (root -> tip), re-centred on the body points
    within `near_r` of the chain axis in its plane, and the direction from it to the tip."""
    r, tip = np.asarray(e["root"], float), np.asarray(e["tip"], float)
    u = (tip - r) / np.linalg.norm(tip - r)
    p = r + frac * np.linalg.norm(tip - r) * u
    rel = v - p
    t = rel @ u
    near = v[(np.abs(t) < 0.02 * e["length"]) & (np.linalg.norm(rel - np.outer(t, u), axis=1) < near_r)]
    if len(near) >= 20:                       # centred on the body in the chain's plane
        c = near.mean(0) - p
        p = p + c - (c @ u) * u
    a = tip - p
    return {"origin": p.tolist(), "axis": (a / np.linalg.norm(a)).tolist()}


def limb_region(landmarks, v, chain, frac):
    """{"origin", "axis", "band"} of a limb end (a hand at the wrist, a foot at the ankle) from the donor classification's
    landmarks: `frac` is the end joint's fraction along the donor chain (root -> tip); the axis runs to the measured tip. The
    body is measured within a tenth of the limb's length of its axis (`band`), so the trunk beside a hanging hand stays out."""
    e = landmarks["chains"].get(chain)
    if not e or not e.get("present"):
        raise ValueError("the body has no %s to graft onto%s" % (chain, ": " + e["reason"] if e and e.get("reason") else ""))
    reg = _on_chain(e, frac, v, 0.15 * e["length"])
    reg["band"] = 0.1 * e["length"] / landmarks["height"]
    return reg


def default_region(body, spec=None, **neck):
    """A graft region: axis, origin and the heights (relative to the origin, along the axis) of the morph and cuts, fractions of
    the body height. Where the spec gives `origin` (and `axis`, default +z) the reach is sized from the body's radius there and
    find_neck is not run; otherwise the origin is the measured upright neck. Any key of `spec` overrides one."""
    H = body[:, 2].max()
    spec = spec or {}
    if "origin" in spec:
        origin, axis = list(spec["origin"]), list(spec.get("axis", [0, 0, 1]))
        r = radius_at(body, np.asarray(origin, float), axis, spec.get("band", 0.15))
    else:
        z, r, xy = find_neck(body, **neck)
        origin, axis = [xy[0], xy[1], z], [0, 0, 1]
    reg = dict(origin=origin, axis=axis, h_full=0.0, h_end=0.031 * H, body_cut=-0.005 * H,
               part_cut=-0.026 * H, h_start=-0.057 * H, dz=0.004 * H, na=72, inset=0.97, sigma=(1.0, 1.5),
               reach_body=1.7 * r, reach_part=3.9 * r)
    reg["seam"] = (reg["part_cut"] - 0.01 * H, reg["h_end"] - 0.005 * H)
    reg["seam_fade"] = 0.01 * H
    reg.update(spec or {})
    return reg


def weld_indices(v, tol=1e-6):
    """Vertex groups keyed by position, ignoring duplicated vertices at UV seams."""
    d = float(np.linalg.norm(np.ptp(v, 0))) or 1.0
    _, inv = np.unique(np.round(np.asarray(v, float) / (tol * d)).astype(np.int64), axis=0, return_inverse=True)
    return inv.ravel()


def open_edges(v, f, tol=1e-6):
    """Edges used by one triangle only, after welding vertices within `tol` of the box diagonal (a glb splits its vertices
    at UV seams, which is not a hole)."""
    g = weld_indices(v, tol)[f]
    e = np.sort(np.concatenate([g[:, [0, 1]], g[:, [1, 2]], g[:, [2, 0]]]), 1)
    e = e[e[:, 0] != e[:, 1]]                                  # a triangle welded flat has no such edge
    _, c = np.unique(e[:, 0].astype(np.int64) * (int(g.max()) + 1) + e[:, 1], return_counts=True)
    return int((c == 1).sum())


def nearest_chain(p, landmarks, axes=(0, 1, 2)):
    """Per point, the id of the present measured chain (root -> tip segment) nearest to it, over the coordinates `axes`."""
    ids, d = [], []
    for k, e in sorted(landmarks["chains"].items()):
        if not e.get("present"):
            continue
        a, b = np.asarray(e["root"], float)[list(axes)], np.asarray(e["tip"], float)[list(axes)]
        t = np.clip((p - a) @ (b - a) / max(float((b - a) @ (b - a)), 1e-12), 0, 1)
        ids.append(k)
        d.append(np.linalg.norm(p - a - t[:, None] * (b - a), axis=1))
    return np.array(ids)[np.argmin(d, 0)]


def cut_faces(v, f, origin, axis, at, reach):
    """Faces a plane cut (normal `axis`, `at` along it from `origin`) removes from the mesh: those touching its far side that are
    connected, through far-side vertices, to the ring the cut makes (far vertices within `reach` of the cut point). A plane
    cut of the whole mesh would also take every other body part beyond the plane (the legs below a hanging hand's wrist)."""
    a = np.asarray(axis, float) / np.linalg.norm(axis)
    far = (v - origin) @ a > at
    ring = far & (np.linalg.norm(v - (np.asarray(origin, float) + at * a), axis=1) < reach)
    touch = far[f].any(1)
    g = f[touch].copy()
    near = ~far[g]
    g[near] = len(v) + np.arange(near.sum())                 # a near corner of its own: components join through far vertices
    lab, _ = islands(g, len(v) + int(near.sum()))
    m = np.zeros(len(f), bool)
    m[touch] = np.isin(lab[g[:, 0]], np.unique(lab[np.nonzero(ring)[0]]))
    return m


def frame(origin, axis):
    """Rotation matrix R with R @ axis = +z: local = (v - origin) @ R.T, back = local @ R + origin."""
    a = np.asarray(axis, float); a /= np.linalg.norm(a)
    v = np.cross(a, [0, 0, 1]); c = a[2]
    if np.linalg.norm(v) < 1e-9:
        return np.eye(3) if c > 0 else np.diag([1.0, -1, -1])
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + K + K @ K / (1 + c)


def outline(p, h0, dz, nz, na, reach):
    """Max radius per (height bin, angle bin) of local points p around the z axis, points within `reach` of it only; angle gaps
    are filled from the neighbouring angles."""
    R = np.zeros((nz, na))
    r = np.hypot(p[:, 0], p[:, 1])
    zi = np.rint((p[:, 2] - h0) / dz).astype(int)
    ok = (r < reach) & (zi >= 0) & (zi < nz)
    ai = ((np.arctan2(p[ok, 1], p[ok, 0]) + np.pi) / (2 * np.pi) * na).astype(int) % na
    np.maximum.at(R, (zi[ok], ai), r[ok])
    for _ in range(na):
        part = (R > 0).any(1) & ~(R > 0).all(1)
        if not part.any():
            break
        R[part] = np.where(R[part] > 0, R[part], np.maximum(np.roll(R[part], 1, 1), np.roll(R[part], -1, 1)))
    return R


def gauss(a, sigma):
    """gaussian_filter of a 2-D grid: nearest at the first axis' ends, wrapped on the second (the angle), 4 sigma wide."""
    for ax, s, mode in ((0, sigma[0], "edge"), (1, sigma[1], "wrap")):
        if s <= 0:
            continue
        w = int(4 * s + 0.5)
        k = np.exp(-0.5 * (np.arange(-w, w + 1) / s) ** 2); k /= k.sum()
        pad = [(0, 0), (0, 0)]; pad[ax] = (w, w)
        b = np.pad(a, pad, mode=mode)
        a = sum(kv * np.take(b, range(i, i + a.shape[ax]), axis=ax) for i, kv in enumerate(k))
    return a


def ratio_grid(Rb, Rp, hold_from, inset=0.97, sigma=(1.0, 1.5)):
    """Per (height, angle) factor that takes the part's radius to the body's: body outline / part outline (1 where either is
    missing). Rows from `hold_from` up repeat that row of the body outline (above the cut the body is its old head, whose
    outline is not wanted); `inset` keeps the part just inside the body so the cut leaves no lip. Smoothed, then sampled
    bilinearly by morph_part: a nearest-bin lookup terraces."""
    Rb = Rb.copy(); Rb[hold_from:] = Rb[hold_from]; Rb *= inset
    ratio = np.where((Rb > 0) & (Rp > 0), Rb / np.maximum(Rp, 1e-9), 1.0)
    return gauss(ratio, sigma)


def morph_part(p, ratio, h0, dz, h_full, h_end):
    """Scale local points p (below h_end) about the z axis by the ratio grid: full strength below h_full, none above h_end
    (smoothstep between), bilinear in height and angle."""
    out = p.copy()
    sel = p[:, 2] < h_end
    q = p[sel]
    nz, na = ratio.shape
    g = np.concatenate([ratio, ratio[:, :1]], 1)
    zi = np.clip((q[:, 2] - h0) / dz, 0, nz - 1)
    ai = np.mod((np.arctan2(q[:, 1], q[:, 0]) + np.pi) / (2 * np.pi) * na - 0.5, na)
    z0 = np.minimum(zi.astype(int), nz - 2) if nz > 1 else np.zeros(len(q), int)
    a0 = ai.astype(int); fz = zi - z0; fa = ai - a0
    z1 = np.minimum(z0 + 1, nz - 1)
    rr = (g[z0, a0] * (1 - fz) * (1 - fa) + g[z1, a0] * fz * (1 - fa) + g[z0, a0 + 1] * (1 - fz) * fa + g[z1, a0 + 1] * fz * fa)
    w = np.clip((h_end - q[:, 2]) / max(h_end - h_full, 1e-9), 0, 1); w = w * w * (3 - 2 * w)
    out[sel, :2] = q[:, :2] * (1 - w + w * rr)[:, None]
    return out


def join(a, b):
    return np.concatenate([a[0], b[0]]), np.concatenate([a[1], b[1] + len(a[0])]).astype(np.int32)


def islands(f, n):
    """Component label of each vertex (min-label propagation with pointer jumping), and the triangle count per label."""
    lab = np.arange(n)
    e = np.concatenate([f[:, [0, 1]], f[:, [1, 2]]])
    while True:
        m = np.minimum(lab[e[:, 0]], lab[e[:, 1]])
        new = lab.copy()
        np.minimum.at(new, e[:, 0], m); np.minimum.at(new, e[:, 1], m)
        new = new[new]
        if (new == lab).all():
            break
        lab = new
    return lab, np.bincount(lab[f[:, 0]], minlength=n)


def drop_islands(v, f, min_tris=None):
    """Keep the largest island (and, with min_tris, every island of at least that many triangles); vertices renumbered."""
    lab, cnt = islands(f, len(v))
    keep = f[cnt[lab[f[:, 0]]] >= (cnt.max() if min_tris is None else min(min_tris, cnt.max()))]
    used = np.unique(keep); remap = -np.ones(len(v), np.int64); remap[used] = np.arange(len(used))
    return v[used], remap[keep].astype(np.int32)


def gate(v, f, budget, floor=0.0, tol=None):
    """The mesh gate: closed (every edge shared by exactly two triangles), one main island, triangles within budget, nothing
    under the floor. Returns the numbers and `ok`."""
    tol = 1e-3 * (v[:, 2].max() - v[:, 2].min()) if tol is None else tol
    e = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), 1)
    _, c = np.unique(e[:, 0].astype(np.int64) * len(v) + e[:, 1], return_counts=True)
    lab, cnt = islands(f, len(v))
    isl = cnt[cnt > 0]
    g = dict(open_edges=int((c == 1).sum()), nonmanifold_edges=int((c > 2).sum()), islands=int(len(isl)),
             main_island_share=float(isl.max() / isl.sum()), triangles=int(len(f)), budget=int(budget),
             min_z=float(v[:, 2].min()), floor=float(floor))
    g["closed"] = g["open_edges"] == 0 and g["nonmanifold_edges"] == 0
    g["ok"] = bool(g["closed"] and g["islands"] == 1 and g["triangles"] <= budget and g["min_z"] >= floor - tol)
    return g
