"""Advisory probes for a selected mesh region or matching pre-rig texture crops."""
import argparse
import json
from pathlib import Path

import numpy as np

from assetkit.monster3d import fidelity, meshmath


def _edge_hits(tri, other):
    """First interior edge hit per pair, in the edge-to-triangle direction."""
    start = tri
    edge = np.roll(tri, -1, axis=-2) - start
    origin = other[..., :1, :]
    u = other[..., 1:2, :] - origin
    v = other[..., 2:3, :] - origin
    p = np.cross(edge, v)
    det = (u * p).sum(-1)
    scale = np.linalg.norm(edge, axis=-1) * np.linalg.norm(u, axis=-1) * np.linalg.norm(v, axis=-1)
    valid = np.abs(det) > scale * 1e-10
    inv = 1.0 / np.where(valid, det, 1.0)
    delta = start - origin
    s = (delta * p).sum(-1) * inv
    q = np.cross(delta, u)
    t = (edge * q).sum(-1) * inv
    along = (v * q).sum(-1) * inv
    hit = valid & (s >= 0) & (t >= 0) & (s + t <= 1) & (along > 1e-8) & (along < 1 - 1e-8)
    if hit.any():
        points = start + along[..., None] * edge
        return points[hit][0]
    return None


def _crossing(a, b):
    """One non-coplanar surface crossing. Bounding spheres prune the exact edge tests."""
    from scipy.spatial import cKDTree

    if len(a) > len(b):
        a, b = b, a
    centres = b.mean(axis=1)
    tree = cKDTree(centres)
    b_radius = np.linalg.norm(b - centres[:, None, :], axis=2).max()
    lo, hi = b.min(axis=1), b.max(axis=1)
    a_centres = a.mean(axis=1)
    radii = np.linalg.norm(a - a_centres[:, None, :], axis=2).max(axis=1)
    for tri, centre, radius in zip(a, a_centres, radii):
        ids = np.asarray(tree.query_ball_point(centre, radius + b_radius), dtype=int)
        ids = ids[((hi[ids] >= tri.min(axis=0)) & (lo[ids] <= tri.max(axis=0))).all(axis=1)]
        if len(ids):
            candidates = b[ids]
            pairs = np.broadcast_to(tri, candidates.shape)
            hit = _edge_hits(pairs, candidates)
            if hit is None:
                hit = _edge_hits(candidates, pairs)
            if hit is not None:
                return hit.tolist()
    return None


def _face_components(faces):
    """Label faces connected by full welded edges, ignoring point contact."""
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import connected_components

    edges = np.sort(faces[:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2), axis=1)
    order = np.lexsort(edges.T)
    ordered = edges[order]
    same_edge = (ordered[:-1] == ordered[1:]).all(axis=1) & (ordered[:-1, 0] != ordered[:-1, 1])
    a = order[:-1][same_edge] // 3
    b = order[1:][same_edge] // 3
    graph = csr_matrix((np.ones(len(a), bool), (a, b)), shape=(len(faces), len(faces)))
    return connected_components(graph, directed=False)[1]


def geometry(verts, faces, bounds, part, limb):
    """Trace two surface points inside a box that excludes the intended attachment."""
    lo, hi = np.asarray(bounds, float).reshape(2, 3)
    anchors = np.asarray([part, limb], float)
    if not np.isfinite([lo, hi, *anchors]).all() or np.any(lo >= hi):
        raise ValueError("region must have finite lower and upper corners")
    if not ((anchors >= lo) & (anchors <= hi)).all():
        raise ValueError("part and limb anchors must be within the region")
    inside = ((verts >= lo) & (verts <= hi)).all(axis=1)
    local = faces[inside[faces].all(axis=1)]
    if not len(local):
        raise ValueError("no complete triangles in the region; expand the box")
    used, indices = np.unique(local, return_inverse=True)
    v = verts[used]
    welded = meshmath.weld_indices(v)
    local_indices = indices.reshape(local.shape)
    f = welded[local_indices]
    labels = _face_components(f)
    counts = np.bincount(labels)
    distance = np.linalg.norm(anchors[:, None] - v, axis=2)
    nearest = distance.argmin(axis=1)
    part_vertex, limb_vertex = welded[nearest]
    if part_vertex == limb_vertex:
        raise ValueError("both anchors select the same local vertex; choose points farther apart")
    components = [np.unique(labels[(f == vertex).any(axis=1)]) for vertex in (part_vertex, limb_vertex)]
    if any(len(component) != 1 for component in components):
        raise ValueError("anchor lands on a corner shared by separate surfaces; choose a vertex on one surface")
    part_label, limb_label = (component[0] for component in components)
    shared = bool(part_label == limb_label)
    # shortcut: coplanar contact and crossings within one connected surface still need viewport inspection.
    crossing = None if shared else _crossing(v[local_indices[labels == part_label]], v[local_indices[labels == limb_label]])
    flags = []
    if shared:
        flags.append("Possible fused/shared surface inside the region")
    if crossing is not None:
        flags.append("Possible intersection between the selected surfaces")
    return {
        "triangles": len(local),
        "anchors": {
            name: {"vertex": v[index].tolist(), "distance": float(distance[i, index]),
                   "component_triangles": int(counts[label])}
            for i, (name, index, label) in enumerate(zip(("part", "limb"), nearest, (part_label, limb_label)))
        },
        "shared_surface": shared,
        "crossing": crossing,
        "flags": flags,
    }


def _edge_strength(rgb, mask, axis):
    pair = mask[:, 1:] & mask[:, :-1] if axis == 1 else mask[1:] & mask[:-1]
    if not pair.any():
        return None
    return float(np.abs(np.diff(rgb, axis=axis))[pair].mean())


def texture(rgba, reference=None):
    """Compare unlit, equally framed crops in byte RGBA. Alpha selects covered pixels."""
    rgb = rgba[..., :3].astype(np.float32) / 255
    covered = rgba[..., 3] >= 250
    if not covered.any():
        raise ValueError("crop has no opaque texels")
    brightness = fidelity.luma(rgb)
    summary = {"texels": int(covered.sum()), "luminance": fidelity.pct(brightness[covered])}
    flags = []
    dark = float(np.percentile(brightness[covered], 90)) < 0.12
    if reference is not None:
        if reference.shape != rgba.shape:
            raise ValueError("candidate and reference crops must have the same dimensions")
        ref = reference[..., :3].astype(np.float32) / 255
        matched = covered & (reference[..., 3] >= 250)
        if not matched.any():
            raise ValueError("crops have no opaque pixels in common")
        ref_brightness = fidelity.luma(ref)[matched]
        baked_brightness = brightness[matched]
        ref_median = float(np.median(ref_brightness))
        dark |= ref_median >= 0.18 and np.median(baked_brightness) < ref_median * 0.5
        baked_mean = float(baked_brightness.mean())
        # Below this floor, quantization can dominate a brightness-matched contrast measurement.
        gain = float(ref_brightness.mean()) / baked_mean if baked_mean >= 8 / 255 else None
        summary["compared_texels"] = int(matched.sum())
        summary["reference_luminance"] = fidelity.pct(ref_brightness)
        detail = {}
        for name, axis in (("horizontal", 1), ("vertical", 0)):
            source = _edge_strength(ref, matched, axis)
            baked = _edge_strength(rgb, matched, axis)
            matched_detail = baked * gain if baked is not None and gain is not None else None
            detail[name] = {"reference": source, "candidate": baked, "candidate_gain_matched": matched_detail}
            if source is not None and source >= 0.03 and matched_detail is not None and matched_detail < source * 0.35:
                flags.append(f"Possible projection smear: much less {name} detail than the reference")
        summary["edge_strength"] = detail
    if dark:
        flags.append("Very dark unlit colour; check the source and bake")
    summary["flags"] = flags
    return summary


def _mesh(path):
    if path.suffix.lower() == ".glb":
        verts, faces = meshmath.read_glb(path)
        return verts[:, [0, 2, 1]] * [1, -1, 1], faces  # Blender axes, without normalising scale or origin
    if path.suffix.lower() == ".npz":
        with np.load(path) as z:
            return z["verts"], z["faces"]
    raise ValueError("expected a .glb or refine .npz mesh")


def _rgba(path):
    from PIL import Image

    with Image.open(path) as image:
        return np.asarray(image.convert("RGBA"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="probe", required=True)
    mesh = sub.add_parser("geometry", help="look for a local connection or crossing between two chosen surfaces")
    mesh.add_argument("mesh", type=Path)
    mesh.add_argument("--region", type=float, nargs=6, required=True, metavar="XYZ")
    mesh.add_argument("--part", type=float, nargs=3, required=True, metavar="XYZ")
    mesh.add_argument("--limb", type=float, nargs=3, required=True, metavar="XYZ")
    bake = sub.add_parser("texture", help="inspect an unlit crop for dark colour and detail loss")
    bake.add_argument("candidate", type=Path)
    bake.add_argument("--reference", type=Path, help="matching unlit source crop")
    args = parser.parse_args()
    try:
        if args.probe == "geometry":
            report = geometry(*_mesh(args.mesh), args.region, args.part, args.limb)
        else:
            report = texture(_rgba(args.candidate), _rgba(args.reference) if args.reference else None)
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
