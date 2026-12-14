"""Score one generated mesh against reference images (the provider benchmark, docs/monster-providers.md).

  python -m assetkit.monster3d.gen.bench MESH.glb --front FRONT_RGBA.png [--side SIDE_RGBA.png] [--up y|z] [--sheet OUT.png]

Prints JSON: the mesh gate numbers (meshmath.gate on the raw mesh: topology and triangle count; the floor is not
judged) and the silhouette overlap (qa.iou) of the mesh seen from the front and from the side against the references'
alpha masks. A side profile has no known facing, so both are tried and the better kept. Needs numpy and Pillow.
"""
from __future__ import annotations

import argparse
import json

import numpy as np
from PIL import Image, ImageDraw

from assetkit.monster3d import meshmath, qa

LIGHT = np.array([0.3, 0.5, 0.8]) / np.linalg.norm([0.3, 0.5, 0.8])


def to_z_up(v, up):
    """glTF writers are y-up (front +z); Blender axes are z-up (front -y)."""
    return v if up == "z" else np.stack([v[:, 0], -v[:, 2], v[:, 1]], 1)


def project(v, f, axis, n=512):
    """Shaded orthographic render (painter's order) as an RGBA image; axis 'front' looks along +y, 'side' along -x."""
    a, b, d = (0, 2, 1) if axis == "front" else (1, 2, 0)    # screen x, screen y (up), depth axis
    p = v[:, [a, b]].copy()
    lo, hi = p.min(0), p.max(0)
    s = (n - 8) / max(hi - lo)
    p = (p - lo) * s + 4
    tri = v[f]
    nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    nrm /= np.linalg.norm(nrm, axis=1, keepdims=True) + 1e-12
    dirv = np.zeros(3)
    dirv[d] = -1.0 if axis == "front" else 1.0               # towards the camera
    shade = np.clip(np.abs(nrm @ (0.5 * dirv + 0.5 * LIGHT)), 0.1, 1)
    order = np.argsort(-(tri[:, :, d].mean(1)) if axis == "front" else tri[:, :, d].mean(1))
    im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    for i in order:
        q = p[f[i]]
        g = int(40 + 200 * shade[i])
        dr.polygon([(q[0, 0], n - q[0, 1]), (q[1, 0], n - q[1, 1]), (q[2, 0], n - q[2, 1])], fill=(g, g, g, 255))
    return im


def score(mesh, front, side=None, up="y", sheet=None) -> dict:
    v, f = meshmath.read_glb(mesh)
    v = to_z_up(v, up)
    g = meshmath.gate(v, f, 52000, floor=float(v[:, 2].min()))
    out = {"gate": {k: g[k] for k in ("closed", "open_edges", "nonmanifold_edges", "islands", "main_island_share", "triangles")}}
    tiles = []
    for name, ref in (("front", front), ("side", side)):
        if not ref:
            continue
        r = qa.silhouette(Image.open(ref))
        im = project(v, f, name)
        m = qa.silhouette(im)
        best = max((qa.iou(m, r), False), (qa.iou(m[:, ::-1], r), True))
        out["iou_" + name] = round(best[0], 3)
        tiles.append(im.transpose(Image.FLIP_LEFT_RIGHT) if best[1] else im)
    if sheet and tiles:
        sh = Image.new("RGBA", (512 * len(tiles), 512), (60, 60, 60, 255))
        for i, t in enumerate(tiles):
            sh.alpha_composite(t, (512 * i, 0))
        sh.convert("RGB").save(sheet)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mesh")
    ap.add_argument("--front", required=True)
    ap.add_argument("--side")
    ap.add_argument("--up", default="y", choices=("y", "z"))
    ap.add_argument("--sheet")
    a = ap.parse_args(argv)
    print(json.dumps(score(a.mesh, a.front, a.side, a.up, a.sheet), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
