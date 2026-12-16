"""Re-apply clips onto a re-bound master: the numpy half of `clips_bl.py dump / reapply`.

  blender -b old.blend -noaudio --python clips_bl.py -- dump <src.npz> [--actions walk,attack1]
  python -m assetkit.monster3d reapply donor <donor> <src.npz> [--clips walk,attack1] [--fps 25]
  python -m assetkit.monster3d reapply chains <donor> <src.npz> --onto <export/bind.npz> --classification <rig/classification.json>
                                              [--clips death] [--ignore words]
  blender -b new.blend -noaudio --python clips_bl.py -- reapply <src.npz> --save <out.blend> [--actions walk,attack1] [--delta]

A source (src.npz) holds bone names, parents, the bind world matrices and, per clip, the posed world matrices at every
whole and keyed frame, all in D2R space (y up, column vectors: the master's export space, author_bl.py). `dump` writes one
from a master's actions; `reapply donor` from the donor's own clips (assetkit.view.gr2, the root's translation dropped
as the engine drops it).

For native donors, absolute transfer requires compatible binds. Use --delta on reapply for divergent binds.
A master dump re-apply keeps world-space motion, bone by bone with the same name: each bone's posed D2R frame turns exactly as the
source's (its rotation is the source's; the D2R bind frames are what the rig fit kept from the donor, so this is the
rest-axis correction: a bone whose rest pose changed still points where the source pointed). Translations keep the
target's own bone lengths: a bone's local offset is the target's bind offset plus the source's offset change from its
bind, scaled by the two skeletons' size ratio (summed bone lengths). An animated bone scale is carried as each bone's
own scale channel, by name (keyed only on bones that scale); the worlds are taken with scale at 1. The source holds every whole frame and every keyed frame, fractional
ones included, so a key between frames survives. A clip re-applied onto the same bind comes back unchanged. Bones the
source lacks stay at the target's bind relative to their parent. The result is keyed on the source's frames, one
quaternion hemisphere per bone; polish it by hand.
"""
import argparse
import sys
from pathlib import Path

import numpy as np


def rigid(W):
    W = np.array(W, float)
    U, _, Vt = np.linalg.svd(W[:3, :3])
    W[:3, :3] = U @ Vt
    return W


def size(bind, parent):
    """Sum of the bones' lengths (head to parent head): the skeleton's size for the translation ratio. It does not
    change when only the rest pose changes."""
    P = np.asarray(bind)[:, :3, 3]
    return float(sum(np.linalg.norm(P[i] - P[p]) for i, p in enumerate(parent) if p >= 0)) or 1.0


def bind_pose_divergence(src_names, src_bind, tgt_names, tgt_bind, *, active=None):
    """World-space geodesic angle in degrees for each shared name, ignoring scale."""
    source = {n: rigid(m)[:3, :3] for n, m in zip(src_names, src_bind)
              if active is None or n in active}
    angles = {}
    for name, target in zip(tgt_names, tgt_bind):
        if name in source:
            relative = source[name].T @ rigid(target)[:3, :3]
            angles[name] = float(np.degrees(np.arccos(np.clip((np.trace(relative) - 1) / 2, -1, 1))))
    return angles


def guard_donor_orientations(src_names, src_bind, tgt_names, tgt_bind, threshold_deg=35.0, *, active=None):
    if not 0 <= threshold_deg <= 180:
        raise ValueError("bind threshold must be in [0, 180] degrees")
    angles = bind_pose_divergence(src_names, src_bind, tgt_names, tgt_bind, active=active)
    bad = [f"{name} {a:.1f}°" for name, a in angles.items() if a > threshold_deg + 1e-6]
    if bad:
        raise ValueError(f"Absolute donor transfer exceeds {threshold_deg:g}° bind divergence "
                         f"({', '.join(bad)}). Use bind-relative delta retargeting or author the clip.")


def delta_retarget_orientations(src_bind, src_worlds, tgt_bind):
    """Apply source world turn from bind to target bind. Inputs are aligned rigid 3x3 or 4x4
    matrices, optionally batched over frames and bones. Returns rotation blocks only."""
    source, pose, target = (np.asarray(m)[..., :3, :3] for m in (src_bind, src_worlds, tgt_bind))
    return pose @ source.swapaxes(-1, -2) @ target


def retarget(src_names, src_parent, src_bind, src_worlds, tgt_names, tgt_parent, tgt_bind,
             *, orientation="rebind", threshold_deg=35.0, active=None):
    """Target worlds (frames, bones, 4, 4). 'rebind' preserves a master's authored world
    poses across rest edits. Use 'donor' for guarded absolute transfer or 'delta' for bind-relative.
    The guard covers only channels selected for keying. Retain the full hierarchy for local transforms."""
    if orientation == "donor":
        guard_donor_orientations(src_names, src_bind, tgt_names, tgt_bind, threshold_deg, active=active)
    elif orientation not in ("rebind", "delta"):
        raise ValueError("orientation must be rebind, donor or delta")
    src_bind = np.array([rigid(m) for m in src_bind])
    tgt_bind = np.array([rigid(m) for m in tgt_bind])
    si = {n: i for i, n in enumerate(src_names)}
    k = size(tgt_bind, tgt_parent) / size(src_bind, src_parent)

    def local(W, parent, i):
        p = parent[i]
        return W[i] if p < 0 else np.linalg.inv(W[p]) @ W[i]
    order = topo(tgt_parent)
    out = np.zeros((len(src_worlds), len(tgt_names), 4, 4))
    for f, SW in enumerate(src_worlds):
        SW = np.array([rigid(m) for m in SW])
        TW = out[f]
        for i in order:
            p = tgt_parent[i]
            lb = local(tgt_bind, tgt_parent, i)
            j = si.get(tgt_names[i])
            if j is None:
                TW[i] = lb if p < 0 else TW[p] @ lb
                continue
            delta = local(SW, src_parent, j)[:3, 3] - local(src_bind, src_parent, j)[:3, 3]
            t_local = lb[:3, 3] + k * delta
            head = t_local if p < 0 else (TW[p] @ np.append(t_local, 1.0))[:3]
            TW[i] = np.eye(4)
            if orientation == "delta":
                TW[i][:3, :3] = delta_retarget_orientations(src_bind[j], SW[j], tgt_bind[i])
            else:
                TW[i][:3, :3] = SW[j][:3, :3]
            TW[i][:3, 3] = head
    return out


def local_scale(src_names, src_scale, tgt_names):
    """(frames, target bones, 3): each bone's own scale channel in the source, by name; 1 where the source lacks the
    bone or has no scale. reapply keys it as is, so a scaled parent shears its children as it did in the source."""
    si = {n: i for i, n in enumerate(src_names)}
    S = np.asarray(src_scale, float)
    out = np.ones((len(S), len(tgt_names), 3))
    for t, n in enumerate(tgt_names):
        if n in si:
            out[:, t] = S[:, si[n]]
    return out


def merge_frames(whole, keyed):
    """Sorted sample frames: the whole frames, the clip end and every keyed frame as authored; only exact repeats
    (within 1e-6) are merged."""
    out = []
    for f in sorted(set(float(x) for x in whole) | set(float(x) for x in keyed)):
        if not out or f - out[-1] > 1e-6:
            out.append(f)
    return out


def topo(parent):
    """Bone indices parents first."""
    done, order = set(), []
    while len(order) < len(parent):
        for i, p in enumerate(parent):
            if i not in done and (p < 0 or p in done):
                done.add(i)
                order.append(i)
    return order


def lock_at_bind(parent_world, child_world, rel_bind):
    """The parent's matrix (pose space, 4x4) that keeps a child held at its bind offset `rel_bind` (the child's bind matrix
    in its parent's bind frame) at `child_world`'s orientation; the parent keeps its position. native.bind_lock: a weapon
    modelled at rest in the fist stays at its bind and the hand turns instead, so the weapon keeps the donor's pose."""
    out = np.array(parent_world, float)
    out[:3, :3] = np.asarray(child_world, float)[:3, :3] @ np.linalg.inv(np.asarray(rel_bind, float)[:3, :3])
    return out


def hemisphere(Q):
    """Quaternions (frames, 4) flipped so consecutive ones have a positive dot product."""
    Q = np.array(Q, float)
    for f in range(1, len(Q)):
        if np.dot(Q[f], Q[f - 1]) < 0:
            Q[f] = -Q[f]
    return Q


def save_source(path, names, parent, bind, clips, donor=None, mapped=None):
    """clips: {name: (frames (n,), worlds (n, bones, 4, 4)[, scale channels (n, bones, 3)])}; the worlds are posed
    with every scale channel at 1, the scale channels carried apart."""
    arrays = {"names": np.array(names), "parent": np.array(parent), "bind": np.asarray(bind, float),
              "clips": np.array(sorted(clips))}
    for c, (fr, W, *S) in clips.items():
        arrays["frames_" + c] = np.asarray(fr, float)
        arrays["worlds_" + c] = np.asarray(W, float)
        if S and S[0] is not None:
            arrays["scale_" + c] = np.asarray(S[0], float)
    if donor is not None:
        arrays["donor"] = donor
        arrays["mapped"] = names if mapped is None else mapped
    np.savez(path, **arrays)


def load_source(path):
    with np.load(path) as z:
        clips = {str(c): (z["frames_" + str(c)], z["worlds_" + str(c)], z["scale_" + str(c)] if "scale_" + str(c) in z else None)
                 for c in z["clips"]}
        return [str(n) for n in z["names"]], [int(p) for p in z["parent"]], z["bind"], clips


def donor_clips(donor, wanted=None, fps=25.0):
    """The donor's bones (author.donor_skeleton) and its own clips: posed worlds at every 1/fps of each clip."""
    from assetkit.monster3d import common
    from assetkit.monster3d.author import donor_skeleton, prefetch
    from assetkit.view import gr2
    prefetch(donor)
    d = common.D2R / "hd/character/enemy" / donor
    bones = donor_skeleton(donor)
    names = [b["name"] for b in bones]
    sk = gr2.Skeleton(_skeleton_tree(d / "skeleton" / (donor + ".skeleton")))
    if sk.names != names:
        raise SystemExit("%s: skeleton and bind disagree on bone order" % donor)
    clip_set = gr2.load_clips((d / "animation" / "combined.animations").read_bytes(), sk)
    pick = [c for c in clip_set if wanted is None or c in wanted]
    if wanted and set(wanted) - set(pick):
        raise SystemExit("%s has no clip %s; clips: %s" % (donor, ",".join(sorted(set(wanted) - set(pick))),
                                                            ", ".join(sorted(clip_set))))
    clips = {}
    for c in pick:
        fr = sample_frames(clip_set[c].duration, fps)
        clips[c] = (fr, np.array([gr2.pose_at(sk, clip_set[c], float(f) / fps).worlds for f in fr]))
    return bones, clips


def donor_source(donor, out, wanted=None, fps=25.0):
    """The donor's own clips as a source: posed worlds at every 1/fps of each clip (frames 0..n)."""
    bones, clips = donor_clips(donor, wanted, fps)
    names = [b["name"] for b in bones]
    save_source(out, names, [b["parent"] for b in bones], [b["world"] for b in bones], clips, donor)
    print("source %s: %d bones, clips %s -> %s" % (donor, len(names), ", ".join(clips), out))


# --- another skeleton's clips, by chains ----------------------------------------------------------------------------------

def _rot_between(u, v):
    """The smallest rotation (3x3) taking direction u to direction v."""
    u, v = u / (np.linalg.norm(u) or 1.0), v / (np.linalg.norm(v) or 1.0)
    c, ax = float(u @ v), np.cross(u, v)
    s = np.linalg.norm(ax)
    if s < 1e-9:
        if c > 0:
            return np.eye(3)
        p = np.cross(u, [1.0, 0, 0] if abs(u[0]) < 0.9 else [0, 1.0, 0])
        p /= np.linalg.norm(p)
        return 2 * np.outer(p, p) - np.eye(3)
    k = ax / s
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + s * K + (1 - c) * K @ K


def chain_paths(cls, names, parent, heads):
    """{chain id: (role, side, [bone index along the chain's main line, root first])}; heads in any one space."""
    from assetkit.monster3d import clips as _clips
    idx = {n: i for i, n in enumerate(names)}
    par = {n: (names[parent[i]] if parent[i] >= 0 else None) for i, n in enumerate(names)}
    hd = {n: tuple(heads[i]) for i, n in enumerate(names)}
    out = {}
    for c in cls["chains"]:
        mem = [b for b in c["bones"] if b in idx]
        if len(mem) < 2 or c["root"] not in idx:
            continue
        out[c["id"]] = (c["role"], c["side"], [idx[b] for b in _clips._path(c["root"], set(mem), par, hd)])
    return out


def pelvis(paths, parent):
    """The trunk's root: the deepest common ancestor (inclusive) of the axial chain's root and the leg chains' roots
    (diablo: root_main above the spine; megademon1: cog, the first bone of its axial line)."""
    def up(i):
        out = []
        while i >= 0:
            out.append(i)
            i = parent[i]
        return out
    roots = [v[2][0] for v in paths.values() if v[0] in ("axial", "leg")]
    ax = [v[2][0] for v in paths.values() if v[0] == "axial"]
    if not ax:
        return None
    common = set(up(ax[0]))
    for r in roots:
        common &= set(up(r))
    return next((i for i in up(ax[0]) if i in common), None)


def chain_map(src, tgt):
    """{target bone: source bone} by chains: each target chain takes the source chain of its role and side (the n-th of
    several, in id order), and each bone on its main line the source bone at the nearest fraction of the line's
    length; the pelvis (`pelvis`) maps to the source's. src / tgt: (paths, heads, parent)."""
    (sp, sh, spar), (tp, th, tpar) = src, tgt

    def fracs(path, H):
        d = np.r_[0, np.cumsum([np.linalg.norm(H[b] - H[a]) for a, b in zip(path, path[1:])])]
        return d / (d[-1] or 1.0)
    sP, tP = pelvis(sp, spar), pelvis(tp, tpar)
    sp = {k: (v[0], v[1], [i for i in v[2] if i != sP]) for k, v in sp.items()}     # the pelvis maps apart
    tp = {k: (v[0], v[1], [i for i in v[2] if i != tP]) for k, v in tp.items()}
    by = {}
    for cid in sorted(sp):
        by.setdefault(sp[cid][:2], []).append(cid)
    seen, out = {}, {}
    for cid in sorted(tp):
        role, side, path = tp[cid]
        k = seen.get((role, side), 0)
        seen[(role, side)] = k + 1
        cands = by.get((role, side)) or by.get((role, "C"))
        if not cands:
            continue
        spath = sp[cands[min(k, len(cands) - 1)]][2]
        sf, tf = fracs(spath, sh), fracs(path, th)
        if len(path) < 2 or len(spath) < 2:
            continue
        for b, f in zip(path, tf):
            out[b] = spath[int(np.argmin(np.abs(sf - f)))]
    if sP is not None and tP is not None:
        out[tP] = sP
    return out


def chain_retarget(src_bind, src_parent, src_worlds, tgt_bind, tgt_parent, bone_map, pelvis):
    """Target worlds (frames, bones, 4, 4) for source worlds of another skeleton. A mapped bone turns as its source bone
    turns from the source's bind, after a rest alignment taking the target bone's rest direction onto its source's
    (the two binds need not share a pose); an unmapped one rides rigidly on its parent. Every head is placed from its
    parent with the target's own bone offset; the pelvis (target, source) moves as the source's does, scaled by the
    two pelvis heights (y up)."""
    sB = np.array([rigid(m) for m in src_bind])
    tB = np.array([rigid(m) for m in tgt_bind])
    tkids = [[] for _ in tgt_parent]
    for i, p in enumerate(tgt_parent):
        if p >= 0:
            tkids[p].append(i)
    inv = {}
    for t, s in bone_map.items():
        inv.setdefault(s, t)

    def tdir(i):
        ks = [k for k in tkids[i] if k in bone_map] or tkids[i]
        if ks:
            return tB[ks[0]][:3, 3] - tB[i][:3, 3]
        return tB[i][:3, 3] - tB[tgt_parent[i]][:3, 3] if tgt_parent[i] >= 0 else np.array([0, 1.0, 0])
    A = {}
    for t, s in bone_map.items():
        ks = [k for k in tkids[t] if k in bone_map]
        if ks:
            sd = sB[bone_map[ks[0]]][:3, 3] - sB[s][:3, 3]
        elif tgt_parent[t] in bone_map:
            sd = sB[s][:3, 3] - sB[bone_map[tgt_parent[t]]][:3, 3]
        else:
            sd = tdir(t)
        A[t] = _rot_between(tdir(t), sd) if np.linalg.norm(sd) > 1e-6 else np.eye(3)
    tp_, sp_ = pelvis
    k = (tB[tp_][1, 3] / sB[sp_][1, 3]) if abs(sB[sp_][1, 3]) > 1e-6 else 1.0
    order = topo(tgt_parent)
    out = np.zeros((len(src_worlds), len(tgt_parent), 4, 4))
    for f, SW in enumerate(src_worlds):
        SW = np.array([rigid(m) for m in SW])
        TW = out[f]
        for i in order:
            p = tgt_parent[i]
            lb = tB[i] if p < 0 else np.linalg.inv(tB[p]) @ tB[i]
            TW[i] = lb if p < 0 else TW[p] @ lb
            s = bone_map.get(i)
            if s is not None:
                TW[i][:3, :3] = SW[s][:3, :3] @ sB[s][:3, :3].T @ A[i] @ tB[i][:3, :3]
            if i == tp_:
                TW[i][:3, 3] = tB[i][:3, 3] + k * (SW[sp_][:3, 3] - sB[sp_][:3, 3])
    return out


def chains_source(donor, out, onto_bind, onto_cls, wanted=None, fps=25.0, ignore=()):
    """The donor's clips retargeted by chains onto another skeleton (onto_bind: an export's bind.npz; onto_cls: its rig
    classification.json), written as a reapply source in the target's own names, so `clips_bl.py` takes it as it takes
    the target donor's own clips."""
    import json
    from assetkit.monster3d import rigfit
    bones, clips = donor_clips(donor, wanted, fps)
    sb = [dict(b, world=rigid(b["world"]).tolist()) for b in bones]
    scls = rigfit.classify({"bones": sb, "ignore": list(ignore)})
    with np.load(onto_bind) as z:
        tn, tpar, tB = [str(n) for n in z["names"]], [int(p) for p in z["parent"]], np.array(z["world"], float)
    tcls = json.loads(Path(onto_cls).read_text(encoding="utf-8"))
    spar = [b["parent"] for b in bones]
    sB = np.array([rigid(b["world"]) for b in bones])
    sp = chain_paths(scls, [b["name"] for b in bones], spar, sB[:, :3, 3])
    tp = chain_paths(tcls, tn, tpar, tB[:, :3, 3])
    bm = chain_map((sp, sB[:, :3, 3], spar), (tp, tB[:, :3, 3], tpar))
    pel = pelvis(tp, tpar)
    if pel is None or pel not in bm:
        raise SystemExit("chains: no trunk to map (the target's axial chain or the donor's)")
    res = {c: (fr, chain_retarget(sB, spar, W, tB, tpar, bm, (pel, bm[pel]))) for c, (fr, W) in clips.items()}
    save_source(out, tn, tpar, tB, res, donor, [tn[i] for i in bm])
    print("source %s by chains onto %d bones (%d mapped; chains %s), clips %s -> %s"
          % (donor, len(tn), len(bm), ", ".join(sorted({tp[c][0] + "_" + tp[c][1] for c in tp})), ", ".join(res), out))


def sample_frames(duration, fps):
    """Frames 0, 1, ... at fps up to the clip's end, with the end itself as the last (fractional) frame."""
    end = max(duration * fps, 1.0)
    fr = list(np.arange(0.0, np.floor(end + 1e-6) + 1.0))
    if end - fr[-1] > 1e-6:
        fr.append(end)
    return np.array(fr)


def _skeleton_tree(path):
    from assetkit.formats import d2r_model as dm
    return dm.parse_tree(dm.Gr2File.read(Path(path).read_bytes()))["Skeletons"][0]


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m assetkit.monster3d reapply", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("donor", help="the donor's own clips as a reapply source")
    d.add_argument("donor")
    d.add_argument("out")
    d.add_argument("--clips", default=None)
    d.add_argument("--fps", type=float, default=25.0)
    c = sub.add_parser("chains", help="another skeleton's clips, mapped by rig chains onto a fitted master's skeleton")
    c.add_argument("donor")
    c.add_argument("out")
    c.add_argument("--onto", required=True, help="the master export's bind.npz")
    c.add_argument("--classification", required=True, help="the master's rig/classification.json")
    c.add_argument("--clips", default=None)
    c.add_argument("--fps", type=float, default=25.0)
    c.add_argument("--ignore", default="", help="name words of the donor's bones to leave out of its chains")
    a = ap.parse_args(argv)
    if a.cmd == "chains":
        chains_source(a.donor, a.out, a.onto, a.classification, a.clips.split(",") if a.clips else None, a.fps,
                      [w for w in a.ignore.split(",") if w])
        return 0
    donor_source(a.donor, a.out, a.clips.split(",") if a.clips else None, a.fps)
    return 0


if __name__ == "__main__":
    sys.exit(main())
