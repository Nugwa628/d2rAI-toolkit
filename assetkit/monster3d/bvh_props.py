"""Rigid props in bind space. Mesh paths are relative to refine.json. GLB node transforms
and the glTF -> Blender axis conversion precede the optional 4x4 column-vector
`transform`. NPZ verts/faces are already in Blender axes. Distances use body units.

Inside max_distance, a guard bone segment wins if it is within body_clearance
of the prop's distance (including ties). The closest eligible prop wins, with
input order breaking exact ties. Weights are sparse per-vertex {bone: weight}.
"""
from pathlib import Path
from typing import NamedTuple

import numpy as np


def is_mesh(prop):
    return prop.get("mode") == "bvh" or "mesh" in prop


def reference(prop):
    if not prop.get("mesh"):
        raise ValueError("bvh prop requires a mesh path")
    path = Path(prop["mesh"])
    if path.suffix.lower() == ".glb":
        from .meshmath import read_glb
        v, f = read_glb(path)
        v = v[:, [0, 2, 1]] * [1, -1, 1]
    elif path.suffix.lower() == ".npz":
        with np.load(path) as data:
            if "verts" not in data or "faces" not in data:
                raise ValueError(f"{path}: expected verts and faces in prop mesh")
            v, f = data["verts"], data["faces"]
    else:
        raise ValueError(f"{path}: expected a .glb or .npz prop mesh")
    v = np.asarray(v, float)
    if not v.size or not f.size or v.ndim != 2 or v.shape[1] != 3 or f.ndim != 2 or f.shape[1] not in (3, 4):
        raise ValueError(f"{path}: empty or malformed prop mesh")
    if f.dtype.kind not in "iu" or f.min() < 0 or f.max() >= len(v):
        raise ValueError(f"{path}: invalid face indices")
    if f.shape[1] == 4:
        f = np.vstack((f[:, :3], f[:, [0, 2, 3]]))
    if "transform" in prop:
        m = np.asarray(prop["transform"], float)
        if m.shape != (4, 4) or not np.allclose(m[3], [0, 0, 0, 1]):
            raise ValueError("prop transform must be a 4x4 affine matrix")
        v = v @ m[:3, :3].T + m[:3, 3]
    if not np.isfinite(v).all():
        raise ValueError(f"{path}: non-finite prop coordinates")
    return v, f


def _dot(a, b):
    return np.einsum("...i,...i->...", a, b)


def _segment_sq(p, a, b):
    edge = b - a
    length = _dot(edge, edge)
    t = np.clip(_dot(p - a, edge) / np.where(length > 0, length, 1), 0, 1)
    delta = p - a - t[..., None] * edge
    return _dot(delta, delta)


def _triangle_sq(p, triangles):
    """Minimum over edges unless the orthogonal projection lies inside the face."""
    a, b, c = triangles.transpose(1, 0, 2)
    normal = np.cross(b - a, c - a)
    norm = _dot(normal, normal)
    inside = np.broadcast_to(norm > 0, (len(p), len(a))).copy()
    p = p[:, None, :]
    best = np.full(inside.shape, np.inf)
    for start, end in ((a, b), (b, c), (c, a)):
        inside &= _dot(p - start, np.cross(normal, end - start)) >= 0
        np.minimum(best, _segment_sq(p, start, end), out=best)
    plane = _dot(p - a, normal) ** 2 / np.where(norm > 0, norm, 1)
    return np.where(inside, plane, best).min(axis=1)


def distances(points, prop, *, blender=False):
    """Exact nearest surface distance within the inclusive cutoff, infinity outside."""
    v, f = reference(prop)
    limit = float(prop.get("max_distance", np.nan))
    if not np.isfinite(limit) or limit < 0:
        raise ValueError("prop max_distance must be finite and nonnegative")
    points = np.asarray(points, float)
    result = np.full(len(points), np.inf)
    if blender:
        from mathutils.bvhtree import BVHTree
        tree = BVHTree.FromPolygons(v.tolist(), f.tolist(), all_triangles=True)
        for i, p in enumerate(points):
            d = tree.find_nearest(tuple(p))[3]
            if d is not None and d <= limit:
                result[i] = d
        return result

    # Traverse a median-split AABB hierarchy in batches. Build only visited nodes.
    tri = v[f]
    centers = tri.mean(axis=1)

    def visit(ids, rows):
        t = tri[ids]
        p = points[rows]
        delta = np.maximum(np.maximum(t.min(axis=(0, 1)) - p, p - t.max(axis=(0, 1))), 0)
        rows = rows[_dot(delta, delta) <= np.minimum(result[rows], limit ** 2)]
        if not len(rows):
            return
        if len(ids) <= 32:
            for start in range(0, len(rows), 1024):
                batch = rows[start:start + 1024]
                result[batch] = np.minimum(result[batch], _triangle_sq(points[batch], t))
            return
        axis = np.ptp(centers[ids], axis=0).argmax()
        mid = len(ids) // 2
        ordered = ids[np.argpartition(centers[ids, axis], mid)]
        visit(ordered[:mid], rows)
        visit(ordered[mid:], rows)

    visit(np.arange(len(f)), np.arange(len(points)))
    np.sqrt(result, out=result)
    result[result > limit] = np.inf
    return result


class Match(NamedTuple):
    prop: dict
    distance: np.ndarray
    assigned: np.ndarray
    guarded: np.ndarray
    nearest_guard: np.ndarray


def match_props(points, props, joints, *, blender=False):
    """Resolve mesh props against fitted guard segments before changing any weights."""
    points = np.asarray(points, float)
    best = np.full(len(points), np.inf)
    owner = np.full(len(points), -1)
    matches = []
    for prop in filter(is_mesh, props):
        bone = prop.get("bone")
        guards = prop.get("guard_bones", [])
        if bone not in joints or not isinstance(guards, (list, tuple)) or bone in guards or set(guards) - joints.keys():
            raise ValueError(f"invalid prop bone {bone!r} or guard_bones {guards!r}")
        clearance = float(prop.get("body_clearance", 0))
        if not np.isfinite(clearance) or clearance < 0:
            raise ValueError("body_clearance must be finite and nonnegative")
        d = distances(points, prop, blender=blender)
        near = np.full(len(points), None, object)
        guard_d = np.full(len(points), np.inf)
        for name in guards:
            j = joints[name]
            g = np.sqrt(_segment_sq(points, np.asarray(j["head"]), np.asarray(j["tail"])))
            near[g < guard_d] = name
            guard_d = np.minimum(guard_d, g)
        guarded = np.isfinite(d) & (guard_d <= d + clearance)
        take = ~guarded & (d < best)
        best[take], owner[take] = d[take], len(matches)
        matches.append(Match(prop, d, take, guarded, near))
    for i, m in enumerate(matches):
        m.assigned[:] = owner == i
        m.guarded[owner >= 0] = False
    return matches


def assign_rigid(weights, matches):
    """Update sparse rows in place. Remove any pre-existing target influence on
    guarded vertices, preserving other ratios or falling back to the nearest guard."""
    for m in matches:
        bone = m.prop["bone"]
        for i in np.flatnonzero(m.assigned):
            weights[i] = {bone: 1.0}
        for i in np.flatnonzero(m.guarded):
            row = weights[i]
            if bone in row:
                rest = {k: w for k, w in row.items() if k != bone and w > 0}
                total = sum(rest.values())
                weights[i] = {k: w / total for k, w in rest.items()} if total else {m.nearest_guard[i]: 1.0}


def report(weights, match):
    """Audit actual final weights independently of assignment (one report per prop)."""
    bone = match.prop["bone"]
    ids = np.flatnonzero(match.assigned)
    split = sum(weights[i].get(bone) != 1.0 or any(k != bone and w != 0 for k, w in weights[i].items())
                for i in ids)
    leaks = sum(weights[i].get(bone, 0) != 0 for i in np.flatnonzero(match.guarded))
    return {"bone": bone, "assigned_count": len(ids), "split_verts": int(split), "leaked_guard_verts": int(leaks),
            "max_assigned_distance": float(match.distance[ids].max(initial=0))}
