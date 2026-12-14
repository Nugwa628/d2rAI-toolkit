"""Skinning check of a stage: how far the posed mesh's edges stretch from a posed reference.

  python -m assetkit.monster3d.s5_stretch [--monster <monster.json>] <stage overlay dir> [--clips neutral,walk,...] [--step 0.05]
        [--json <out>] [--reference-clip CLIP] [--part-bone BONE] [--folder hd/character/enemy/...]

Every clip of the stage's combined.animations is sampled every --step seconds with assetkit.view's own pose and skin code
(what the viewer and the web bundle draw), on LOD0. Per sample: each triangle edge's posed length over its length
after skinning the skeleton's rest pose. Use --reference-clip (for example neutral) to skin frame 0 of that clip instead.
The results are advisory and depend on the reference pose. Reference edges of length 1e-5 or less are excluded.
A limb smear (one leg pulled into a long streak) shows as edges stretched far beyond 1. Reported
per clip, for the sample with the most excess length (sum over body edges of max(0, posed - 1.5 x reference), model units:
many tiny edges stretched a little count little, a long smear counts a lot): that excess, the p99.9 and max ratio, and
the share of body edges above 1.5 and 2.0 (the part bone's
vertices, the rigid part, are left out: they are rigid). The unit folder and the part bone come from the monster config
(folder, part_bone) unless --folder / --part-bone are given; without either, the first folder under the overlay that holds a
torso_lod0.model is used.
"""
import json
import sys
from pathlib import Path

import numpy as np

from assetkit.monster3d import common
from assetkit.view import gr2


NO_USABLE_EDGES = "no usable stretch edges in the reference pose"

def unit_dir(overlay, folder=None) -> Path:
    folder = folder or (common.FOLDER if common.MONSTER["name"] else "")
    if folder:
        return Path(overlay) / folder
    return next(Path(overlay).rglob("torso_lod0.model")).parent


def load(overlay, folder=None):
    d = unit_dir(overlay, folder)
    meshes, sk = gr2.load_meshes((d / "torso_lod0.model").read_bytes())
    clips = gr2.load_clips((d / "animation" / "combined.animations").read_bytes(), sk)
    return meshes, sk, clips


def edges(tris):
    e = np.vstack([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    e.sort(1)
    return np.unique(e, axis=0)


def body_vertices(mesh, part_bone):
    if part_bone in mesh.bones:
        pb = mesh.bones.index(part_bone)
        return ~((mesh.joints[:, 0] == pb) & (mesh.weights[:, 0] > 0.99))
    return None


def edge_lengths(reference, posed, pairs, body=None):
    """Reference and posed lengths, with a mask for body edges whose reference length supports a ratio."""
    reference_lengths = np.linalg.norm(reference[pairs[..., 0]] - reference[pairs[..., 1]], axis=-1)
    posed_lengths = np.linalg.norm(posed[pairs[..., 0]] - posed[pairs[..., 1]], axis=-1)
    usable = reference_lengths > 1e-5
    if body is not None:
        usable &= body[pairs].all(axis=-1)
    return reference_lengths, posed_lengths, usable


def edge_stretch(bind, posed, tris, body=None, limit=1.5):
    """Per usable body edge: posed / reference length and max(0, posed - limit x reference)."""
    lb, lp, usable = edge_lengths(bind, posed, edges(np.asarray(tris)), body)
    lb, lp = lb[usable], lp[usable]
    return lp / lb, np.maximum(lp - limit * lb, 0)


def reference_pose(sk, clips, reference_clip=None):
    if reference_clip is not None and reference_clip not in clips:
        raise SystemExit("no reference clip %s; clips: %s" % (reference_clip, ", ".join(sorted(clips))))
    return gr2.pose_at(sk, clips.get(reference_clip), 0.0)


def check(overlay, names=None, step=0.05, part_bone="", folder=None, *, reference_clip=None):
    meshes, sk, clips = load(overlay, folder)
    return check_loaded(meshes, sk, clips, names, step, part_bone, reference_clip=reference_clip)


def check_loaded(meshes, sk, clips, names=None, step=0.05, part_bone="", *, reference_clip=None):
    ref_pose = reference_pose(sk, clips, reference_clip)
    references = []
    for m in meshes:
        if m.joints is None:
            continue
        references.append((m, gr2.skin(m, sk, ref_pose)[0], body_vertices(m, part_bone)))
    out = {}
    for name, clip in clips.items():
        if names and name not in names:
            continue
        worst = None
        for t in np.arange(0, clip.duration + 1e-6, step):
            pose = gr2.pose_at(sk, clip, float(t))
            ratios, excess = [], []
            for m, reference, body in references:
                P, _n, _t = gr2.skin(m, sk, pose)
                r_, ex_ = edge_stretch(reference, P, m.tris, body)
                ratios.append(r_)
                excess.append(ex_)
            if not ratios or not any(r.size for r in ratios):
                raise SystemExit(NO_USABLE_EDGES)
            r = np.concatenate(ratios)
            ex = float(np.concatenate(excess).sum())
            row = {"excess": round(ex, 2), "t": round(float(t), 3), "p999": round(float(np.percentile(r, 99.9)), 3), "max": round(float(r.max()), 2),
                   "over1_5": round(float((r > 1.5).mean()), 5), "over2": round(float((r > 2.0).mean()), 5)}
            if worst is None or row["excess"] > worst["excess"]:
                worst = row
        out[name] = {"duration": round(clip.duration, 3), "worst": worst}
    return out


def main():
    a = sys.argv[1:]

    def opt(name, default):
        if name not in a:
            return default
        index = a.index(name) + 1
        if index >= len(a) or a[index].startswith("--"):
            raise SystemExit("%s requires a value" % name)
        return a[index]

    names = opt("--clips", None)
    res = check(a[0], names.split(",") if names else None, float(opt("--step", "0.05")),
                opt("--part-bone", common.MONSTER.get("part_bone") or ""), opt("--folder", None),
                reference_clip=opt("--reference-clip", None))
    print(json.dumps(res, indent=1))
    if "--json" in a:
        Path(opt("--json", "")).write_text(json.dumps(res, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
