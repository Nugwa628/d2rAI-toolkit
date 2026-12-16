"""Rig fit by measured landmarks (numpy only; the Blender side is blender/rig_bl.py): any donor skeleton onto a mesh.

Everything is derived from the donor rig (names, parents, bind positions from `author rig`) and the mesh; there are no
joint positions or anatomy constants in here. Space is Blender's: z up, the monster faces -y, +x is its left ("L").

  classify(rig)                    -> classification: the donor skeleton read by topology and names
  measure_landmarks(verts, rig, c, absent) -> landmarks: per chain its root and tip measured on the mesh
  fit_joints(rig, c, lm, verts)    -> {bone: {"head": xyz, "tail": xyz}} for every bone of the donor
  regions(verts, c, lm, joints)    -> per vertex the chain whose body part it is (a limb, else the trunk)
  weight_gate(verts, dominant, c, joints) -> weight statistics and a pass flag

classification.json (schema 1; the clip lane reads this):
  {"schema": 1, "donor": str, "up": "z", "forward": "-y", "center_x": float,
   "chains": [{"id": "arm_L", "role": role, "side": "L"|"R"|"C", "root": bone, "bones": [bone, ...]}],
   "bones": {bone: {"role": role, "chain": chain id or null, "follows": chain id or null, "weighted": bool}}}
  role: "axial" (spine, neck, head: one chain "axial_C"), "arm", "leg", "wing", "tail" or "extra" (jaw, eyes, cloth,
  hair, attach points ...) or "none" (root bones). A bone with no name of its own takes its parent's role, except
  under an axial bone, where it is an "extra" (an unknown leaf such as an eyelid stays out of the trunk chain). A hip
  with a side word (hip_L) is a leg (the root of its leg chain), not trunk; `ignore` bones are never weighted. Every
  limb/wing/tail chain is a subtree whose root hangs off a bone of another role; ids of chains with the same role and
  side get "_0", "_1" ... from the most forward root. "chain" is the chain the bone is a member of; an extra "follows"
  the chain of its nearest chain ancestor and is placed relative to it. "weighted" bones may take skin weight (members
  of chains and jaw/tongue); landmarks.json "chains" gives which chains are "present" on the mesh (a chain the mesh
  has no limb for stays at rest and is not weighted, see `weighted_bones`).

landmarks.json: {"global": {"scale", "origin" (donor pelvis), "target" (its place on the mesh)}, "height": float,
  "chains": {id: {"present": bool, "root": xyz, "tip": xyz, "length": float, "donor_length": float, "neck": [donor f,
  measured f] (axial only), "reason": why the chain is absent (absent only), "dropped": true when the mesh had a part
  for it that another limb took and the spec does not list the role as absent (the weight gate fails on it)}}}.

Silhouettes from concept views are not used: the landmarks come from the mesh alone.
"""
import json
import math
import re
import sys
from pathlib import Path

import numpy as np

if __package__:
    from . import bvh_props
else:
    import bvh_props

SCHEMA = 1
C_MAT = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], float)   # D2R (x, y, z) -> Blender (x, -z, y)

ROLE_WORDS = [   # first match wins; words are the camel/underscore split of the bone name
    ("wing", {"wing"}),
    ("tail", {"tail"}),
    ("extra", {"attach", "handle", "cloth", "flag", "fauld", "hair", "deco", "decobones", "eye", "eyeball", "eyebrow",
               "eyelid", "brow", "ear", "earring", "lip", "cheek", "nostril", "zygo", "sneer", "rope", "bottle", "knot",
               "belt", "buckle", "chain", "jaw", "tongue", "tooth", "loin"}),
    ("arm", {"arm", "forearm", "upperarm", "clav", "clavicle", "shoulder", "hand", "wrist"}),
    ("leg", {"leg", "thigh", "calf", "ankle", "foot", "ball", "toe", "hoof", "paw", "knee", "shin"}),
    ("axial", {"spine", "neck", "head", "pelvis", "cog", "chest", "torso", "hip", "hips"}),
]
WEIGHTED_EXTRA = {"jaw", "tongue"}
SIDE_WORDS = {"l", "r", "left", "right"}
LATERAL_HIP = {"hip", "hips"}   # a hip with a side word (hip_L) is the root of its leg, not trunk
SNAP_EXTRA = {"eye", "eyeball"}   # extras pulled to the middle of the mesh around them
MOUTH_EXTRA = {"jaw", "tongue"}   # extras moved as one to the mouth landmark
SNAP_CAP = 0.05   # a weighted joint may move at most this share of the body height to get inside the mesh
OWN_PART = 0.9   # a bent limb joint centres in all the mesh around it when at least this share of it is the limb's part


def words(name):
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name)
    return [w for w in re.split(r"[^A-Za-z]+", s.lower()) if w and w not in ("bind", "jnt", "end", "base")]


def positions(rig):
    """Donor bone heads in Blender space, (n, 3)."""
    return np.array([(C_MAT @ np.array(b["world"])[:3, 3]) for b in rig["bones"]])


def _children(bones):
    kids = [[] for _ in bones]
    for i, b in enumerate(bones):
        if b["parent"] >= 0:
            kids[b["parent"]].append(i)
    return kids


def _depth(i, kids):
    return 1 + max((_depth(k, kids) for k in kids[i]), default=0)


def classify(rig):
    bones, P = rig["bones"], positions(rig)
    n, kids = len(bones), _children(bones)
    height = float(P[:, 2].max() - P[:, 2].min()) or 1.0
    order, seen = [], set()

    def visit(i):   # parents before children, whatever the file order
        if i in seen:
            return
        seen.add(i)
        if bones[i]["parent"] >= 0:
            visit(bones[i]["parent"])
        order.append(i)
    for i in range(n):
        visit(i)
    role, ws = [None] * n, [words(b["name"]) for b in bones]
    # rig.json "ignore" (monster.json `rig_ignore`): words of bones the fit leaves out, such as a second rig in the same
    # skeleton (diablo's spirit copy) or twist helpers; they stay in the export, unchained and unweighted
    ignore = {w.lower() for w in rig.get("ignore", ())}
    own = [next((r for r, w in ([("extra", ignore)] if ignore else []) + ROLE_WORDS if set(ws[i]) & w), None)
           for i in range(n)]
    own = ["leg" if r == "axial" and set(ws[i]) & SIDE_WORDS and not set(ws[i]) & (ROLE_WORDS[-1][1] - LATERAL_HIP)
           else r for i, r in enumerate(own)]
    trunk_below = [False] * n   # a bone named as trunk somewhere under this one
    for i in reversed(order):
        trunk_below[i] = any(own[c] == "axial" or trunk_below[c] for c in kids[i])
    for i in order:
        p = bones[i]["parent"]
        # an unnamed bone takes its parent's role, except under the trunk: an unknown leaf there is a face/body detail,
        # but an unknown bone between trunk bones (a thorax between cog and head) is trunk
        under_trunk = p >= 0 and role[p] == "axial"
        role[i] = own[i] or (("axial" if trunk_below[i] else "extra") if under_trunk else role[p] if p >= 0 else "none")
    axial = [i for i in range(n) if role[i] == "axial"]
    if not axial:
        raise ValueError("no spine/neck/head bones in the skeleton: not a body rig")
    aroot = min(axial, key=lambda i: _depth_up(i, bones))
    cx = float(P[aroot, 0])
    if not any(r == "tail" for r in role):   # no tail by name: the deepest central chain hanging behind the pelvis
        best = None
        for i in range(n):
            p = bones[i]["parent"]
            if role[i] == "extra" and p >= 0 and role[p] == "axial" and abs(P[i, 0] - cx) < 0.04 * height \
                    and P[i, 1] > P[aroot, 1] and not set(ws[i]) & WEIGHTED_EXTRA:
                d = _depth(i, kids)
                if d >= 3 and (best is None or d > best[0]):
                    best = (d, i)
        if best:
            stack = [best[1]]
            while stack:
                k = stack.pop()
                if role[k] == "extra":
                    role[k] = "tail"
                    stack += kids[k]
    chains, member = [], {}
    for i in order:
        p = bones[i]["parent"]
        if role[i] in ("arm", "leg", "wing", "tail", "axial") and (p < 0 or role[p] != role[i]):
            mem, stack = [], [i]
            while stack:
                k = stack.pop(0)
                mem.append(k)
                stack += [c for c in kids[k] if role[c] == role[i]]
            dx = float(P[mem, 0].mean() - cx)   # the side is the mean of the chain, not its root (shoulders sit at the spine)
            side = "C" if role[i] == "axial" or abs(dx) < 0.04 * height else ("L" if dx > 0 else "R")
            chains.append({"role": role[i], "side": side, "root": i, "mem": mem})
    for role_side in {(c["role"], c["side"]) for c in chains}:
        grp = sorted([c for c in chains if (c["role"], c["side"]) == role_side], key=lambda c: P[c["root"], 1])
        for k, c in enumerate(grp):
            c["id"] = "%s_%s" % role_side + ("_%d" % k if len(grp) > 1 else "")
    for c in chains:
        for k in c["mem"]:
            member[k] = c["id"]
    follows = {}
    for i in order:
        p = bones[i]["parent"]
        follows[i] = member.get(i) or (follows.get(p) if p >= 0 else None)
    return {
        "schema": SCHEMA, "donor": rig.get("donor", ""), "up": "z", "forward": "-y", "center_x": cx,
        "chains": [{"id": c["id"], "role": c["role"], "side": c["side"], "root": bones[c["root"]]["name"],
                    "bones": [bones[k]["name"] for k in c["mem"]]} for c in sorted(chains, key=lambda c: c["id"])],
        "bones": {bones[i]["name"]: {
            "role": role[i], "chain": member.get(i), "follows": follows[i],
            "weighted": i in member or bool(set(ws[i]) & WEIGHTED_EXTRA and follows[i] and not set(ws[i]) & ignore)}
            for i in range(n)},
    }


def _depth_up(i, bones):
    d = 0
    while bones[i]["parent"] >= 0:
        i, d = bones[i]["parent"], d + 1
    return d


# --- landmarks -------------------------------------------------------------------------------------------------------

def mean_shift(p, V, radius, iters=3):
    """Move p to the centre of the mesh vertices within `radius` (a few times): into the middle of the local mass."""
    p = np.array(p, float)
    for _ in range(iters):
        m = np.linalg.norm(V - p, axis=1) < radius
        if m.sum() < 8:
            break
        p = V[m].mean(axis=0)
    return p


def _rot(a, b):
    """Rotation matrix taking unit vector a to unit vector b."""
    v, c = np.cross(a, b), float(np.dot(a, b))
    if c < -0.999999:
        t = np.cross(a, [1.0, 0, 0] if abs(a[0]) < 0.9 else [0, 1.0, 0])
        t /= np.linalg.norm(t)
        return 2 * np.outer(t, t) - np.eye(3)
    k = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + k + k @ k / (1 + c)


def _donor_frame(rig, c, i):
    """(root, tip, members) of chain `i` in donor space: the tip is the farthest member or extra attached to a member.
    An attach point (a prop's socket, such as a weapon held out in front of the chest) is not part of the body."""
    bones, P = rig["bones"], positions(rig)
    idx = {b["name"]: k for k, b in enumerate(bones)}
    ch = c["chains"][i]
    mem = [idx[n] for n in ch["bones"]]
    ext = [k for k, b in enumerate(bones) if b["parent"] in mem and c["bones"][b["name"]]["chain"] is None
           and "attach" not in words(b["name"])]
    root = P[idx[ch["root"]]]
    pts = P[mem + ext]
    tip = pts[np.argmax(np.linalg.norm(pts - root, axis=1))]
    return root, tip, mem


def _global_map(rig, c, V, props=(), *, blender=False):
    """Uniform scale and offset taking the donor onto the mesh: feet to the mesh floor, head extras to its top. Vertices
    on a held prop (`props`, as measure_landmarks) are not the figure: a staff taller than the body is left out."""
    V = np.asarray(V, float)
    out = np.zeros(len(V), bool)
    for q in props:
        if bvh_props.is_mesh(q):
            # Fitted guard segments are available only after landmark measurement.
            out |= np.isfinite(bvh_props.distances(V, q, blender=blender))
            continue
        lo, hi = np.asarray(q["box"], float)
        out |= ((V >= lo) & (V <= hi)).all(axis=1)
    if (~out).sum() > 8:
        V = V[~out]
    bones, P = rig["bones"], positions(rig)
    idx = {b["name"]: k for k, b in enumerate(bones)}
    legs = [idx[n] for ch in c["chains"] if ch["role"] == "leg" for n in ch["bones"]]
    body = [idx[n] for ch in c["chains"] if ch["role"] in ("axial", "leg", "arm", "tail") for n in ch["bones"]]
    ext = [k for k, b in enumerate(bones) if c["bones"][b["name"]]["follows"] == "axial_C"
           and c["bones"][b["name"]]["chain"] is None]
    low = P[legs or body, 2].min()
    top = P[body + ext, 2].max()
    s = float((V[:, 2].max() - V[:, 2].min()) / max(top - low, 1e-6))
    origin = P[idx[c["chains"][[x["id"] for x in c["chains"]].index("axial_C")]["root"]]]
    zt = V[:, 2].min() + s * (origin[2] - low)
    band = np.abs(V[:, 2] - zt) < 0.03 * (V[:, 2].max() - V[:, 2].min())
    y = float(np.median(V[band, 1])) if band.sum() > 8 else float(V[:, 1].mean())
    return {"scale": s, "origin": origin.tolist(), "target": [_mirror_axis(V), y, zt]}


def _mirror_axis(V):
    """x of the mesh's symmetry plane: the candidate x whose mirror image lies best on the mesh (a missing arm or an
    asymmetric horn does not move it the way the mean or median would)."""
    S, Q = V[:: max(1, len(V) // 3000)], V[:: max(1, len(V) // 800)]
    lo, hi = np.quantile(S[:, 0], [0.2, 0.8])
    best = (-np.inf, float(np.median(S[:, 0])))
    for x in np.linspace(lo, hi, 41):
        M = Q * [-1, 1, 1] + [2 * x, 0, 0]
        d = np.sqrt(((M[:, None, :] - S[None, :, :]) ** 2).sum(-1)).min(axis=1)
        sc = -float(np.minimum(d, 0.03 * (S[:, 2].max() - S[:, 2].min())).mean())
        if sc > best[0]:
            best = (sc, float(x))
    return best[1]


def _g(p, gm):
    return (np.asarray(p) - gm["origin"]) * gm["scale"] + gm["target"]


def _cross_section(V, r, a, Lm, f):
    t = (V - r) @ a
    m = np.abs(t - f * Lm) < 0.02 * Lm
    if m.sum() < 20:
        return None
    rad = np.linalg.norm((V[m] - r) - np.outer(t[m], a), axis=1)
    return float(rad.mean())


MIN_LEN = 0.35     # a chain whose measured length is under this fraction of the donor's (scaled) is absent


def measure_landmarks(V, rig, c, absent=(), joints=None, props=(), *, prop_dir=".", blender=False):
    """Per chain, its root (snapped to the middle of the mesh at the donor's place) and tip (the extremity of the mesh
    vertices nearest to the chain, found by k-means on the chain axes starting from the donor's, limbs on their own side
    of the mesh); `present` is false when the mesh has no such limb, and `reason` then says why. A chain of a role in
    `absent` (the spec's anatomy, e.g. ("wing",)) is dropped before the fit; a limb whose measured axis turns more than
    90 degrees from the donor's lies on another body part (a spider's palp running back over a beetle's shell) and
    is dropped too, then the remaining chains are measured again without it.
    `joints` ({chain id: [[x, y, z], ...] root to tip, mesh frame}) hand-fits chains: they are used as given (present,
    no detection) and the others are measured around them. `props` ([{"chain": id, "box": [[x0, y0, z0], [x1, y1, z1]]}])
    assigns boxed vertices to the chain's end bone. Mesh entries specify mesh (relative to prop_dir), bone and
    max_distance, with optional guard_bones and body_clearance (see bvh_props)."""
    V = np.asarray(V, float)
    joints = {k: np.asarray(v, float) for k, v in (joints or {}).items()}
    bad = [k for k in joints if k not in {ch["id"] for ch in c["chains"]} or len(joints[k]) < 2]
    if bad:
        raise ValueError("joints: %s not a donor chain with at least 2 points (chains: %s)"
                         % (", ".join(bad), ", ".join(ch["id"] for ch in c["chains"])))
    normalized = []
    for q in props:
        if bvh_props.is_mesh(q):
            bone = c["bones"].get(q.get("bone"))
            if not bone or not q.get("mesh"):
                raise ValueError("bvh props require a mesh and a valid donor bone")
            chain = bone["chain"] or bone["follows"]
            if chain is None:
                raise ValueError("props: bone %s has no donor chain" % q["bone"])
            if q.get("chain", chain) != chain:
                raise ValueError("prop chain does not match target bone")
            normalized.append(dict(q, chain=chain, mesh=str((Path(prop_dir) / q["mesh"]).resolve())))
        else:
            normalized.append({"chain": q.get("chain"), "box": np.asarray(q["box"], float).tolist()})
    props = normalized
    bad = [str(q.get("chain")) for q in props if q.get("chain") not in {ch["id"] for ch in c["chains"]}]
    if bad:
        raise ValueError("props: %s not a donor chain" % ", ".join(bad))
    gm = _global_map(rig, c, V, props, blender=blender)
    H = float(V[:, 2].max() - V[:, 2].min())
    cx = float((c["center_x"] - gm["origin"][0]) * gm["scale"] + gm["target"][0])
    chs = c["chains"]
    fr = [_donor_frame(rig, c, i)[:2] for i in range(len(chs))]
    G0, GT = [_g(r_, gm) for r_, _ in fr], [_g(t_, gm) for _, t_ in fr]
    L0s = [float(np.linalg.norm(GT[i] - G0[i])) for i in range(len(chs))]
    drop = {j: "the spec says the monster has no %s" % ch["role"] for j, ch in enumerate(chs)
            if ch["role"] in absent and ch["role"] != "axial" and ch["id"] not in joints}
    fixed = {j: joints[ch["id"]] for j, ch in enumerate(chs) if ch["id"] in joints}
    while True:
        R, T, count, fresh = _kmeans(V, chs, G0, GT, L0s, H, cx, drop, fixed)
        wrong = {}
        for j, ch in enumerate(chs):
            if j in drop or j in fixed or not fresh[j] or ch["role"] == "axial":
                continue
            cos = float((T[j] - R[j]) @ (GT[j] - G0[j])) / max(float(np.linalg.norm(T[j] - R[j])) * L0s[j], 1e-9)
            if cos < 0:
                wrong[j] = "its axis turns %d degrees from the donor's: the mesh part there is another limb's" \
                    % round(math.degrees(math.acos(max(cos, -1.0))))
        if not wrong:
            break
        drop.update(wrong)
    lm = _landmarks(V, rig, c, gm, H, cx, G0, GT, L0s, R, T, count, fresh, drop, absent)
    for k, pts in joints.items():   # as given: no reason, no drop, the polyline kept for fit_joints
        e = lm["chains"][k]
        e.update(present=True, root=pts[0].tolist(), tip=pts[-1].tolist(), given=pts.tolist(),
                 length=float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum()))
        e.pop("reason", None)
        e.pop("dropped", None)
    if props:
        lm["props"] = props
    return lm


def _kmeans(V, chs, G0, GT, L0s, H, cx, drop, fixed=None):
    """(roots, tips, vertex counts, fresh flags) of the chains not in `drop`, which take no vertices."""
    R = [mean_shift(G0[i], V, 0.12 * max(L0s[i], 0.1 * H)) for i in range(len(chs))]
    for i, ch in enumerate(chs):
        if ch["side"] == "C":   # a central root sits on the symmetry plane (the nearest blob may be one leg's)
            R[i][0] = cx
    fixed = fixed or {}
    for j, pts in fixed.items():   # a hand-fitted chain: its own root and tip, never moved
        R[j] = pts[0].copy()
    T = [fixed[j][-1].copy() if j in fixed else GT[j] for j in range(len(chs))]
    mask = [np.zeros(len(V), bool) if j in drop else np.ones(len(V), bool) if ch["side"] == "C"
            else (V[:, 0] - cx) * (1 if ch["side"] == "L" else -1) > 0 for j, ch in enumerate(chs)]
    count, fresh = [0] * len(chs), [j not in drop for j in range(len(chs))]
    trunk = 0.2 * H   # radius of the trunk around its axis, re-measured every round
    for _ in range(6):   # k-means on bone segments: each vertex to the nearest chain axis, each tip to its farthest vertices
        D = np.full((len(V), len(chs)), np.inf)
        for j in range(len(chs)):
            D[mask[j], j] = _seg_dist(V[mask[j]], R[j], T[j])
            if chs[j]["role"] == "axial" and j not in drop:   # the trunk owns whatever lies within its own radius of its axis
                D[:, j] = np.where(D[:, j] < trunk, -1.0, D[:, j])
        own = np.argmin(D, axis=1)
        for j in range(len(chs)):
            if j in drop:
                continue
            A = V[own == j]
            count[j] = len(A)
            if j in fixed:
                fresh[j] = True
                continue
            fresh[j] = False
            if len(A) and chs[j]["role"] == "axial":   # the trunk: only what lies close to its axis (not a tail's far end)
                ax = T[j] - R[j]
                u = ax / max(np.linalg.norm(ax), 1e-9)
                A = A[np.linalg.norm((A - R[j]) - np.outer((A - R[j]) @ u, u), axis=1) < 0.25 * np.linalg.norm(ax)]
                if len(A):
                    trunk = float(np.percentile(_seg_dist(A, R[j], T[j]), 90))
            if len(A) >= 8:   # the tip: farthest assigned vertices (axial: within 60 degrees of the current axis); a few
                # stray vertices (a spike the limb's start axis grazes) do not move it
                rel = A - R[j]
                dist = np.linalg.norm(rel, axis=1)
                axis = T[j] - R[j]
                ok = rel @ axis > (0.5 if chs[j]["role"] == "axial" else 0.0) * dist * np.linalg.norm(axis)
                if chs[j]["role"] == "leg":   # a leg ends on the floor (the global map put the feet there)
                    low = ok & (A[:, 2] < V[:, 2].min() + 0.15 * H)
                    ok = low if low.any() else ok
                if ok.any() and dist[ok].max() > 0.1 * L0s[j]:
                    T[j] = A[ok][dist[ok] >= 0.97 * dist[ok].max()].mean(axis=0)
                    fresh[j] = True
                if chs[j]["role"] != "axial":   # the limb's base: into its mass near the donor's root (no drift onto a neighbour)
                    near = A[np.linalg.norm(A - G0[j], axis=1) < 0.25 * np.linalg.norm(T[j] - R[j])]
                    if len(near) >= 8:
                        R[j] = near.mean(axis=0)
    legs = [R[j] for j, ch in enumerate(chs) if ch["role"] == "leg" and fresh[j]]
    for j, ch in enumerate(chs):   # the pelvis sits above where the legs start, by the donor's offset (between the thighs is air)
        if ch["role"] == "axial" and legs:
            u = (T[j] - R[j]) / max(np.linalg.norm(T[j] - R[j]), 1e-9)
            dl = [G0[i] for i, o in enumerate(chs) if o["role"] == "leg" and fresh[i]]
            off = float((G0[j] - np.mean(dl, axis=0)) @ ((GT[j] - G0[j]) / max(L0s[j], 1e-9))) \
                * np.linalg.norm(T[j] - R[j]) / max(L0s[j], 1e-9)
            R[j] = R[j] + np.clip((np.mean(legs, axis=0) - R[j]) @ u + max(off, 0.0), -np.inf, 0.5 * np.linalg.norm(T[j] - R[j])) * u
    return R, T, count, fresh


def _landmarks(V, rig, c, gm, H, cx, G0, GT, L0s, R, T, count, fresh, drop, absent):
    chs = c["chains"]
    out = {}
    for i, ch in enumerate(chs):
        g0, gt, L0, r = G0[i], GT[i], L0s[i], np.array(R[i], float)
        d0 = (gt - g0) / max(L0, 1e-9)
        tipm = mean_shift(T[i], V, 0.04 * H, 2)
        if ch["side"] == "C":   # a central chain lies on the symmetry plane
            tipm[0] = r[0] = cx
        length = float(np.linalg.norm(tipm - r))
        a = (tipm - r) / max(length, 1e-9)
        reason = drop.get(i) or ("the donor chain has no length" if L0 <= 0 else
                                 "no mesh part found for it" if not fresh[i] or count[i] < 0.01 * len(V) else
                                 "the mesh part is %.2f of the donor's length (under %.2f)" % (length / L0, MIN_LEN)
                                 if length < MIN_LEN * L0 else None)
        if not reason and ch["role"] != "axial":   # a "limb" ending on another limb is that limb, not a new one
            for j, o in enumerate(chs):
                if j != i and o["role"] != "axial" and _seg_dist(tipm[None], R[j], T[j])[0] < 0.12 * H \
                        and np.linalg.norm(T[j] - R[j]) >= MIN_LEN * L0s[j] and count[j] > count[i]:
                    reason = "it ends on %s, which has more of the mesh" % o["id"]
        # a part the mesh has but the fit gave to another limb, not one the spec says is missing: the gate fails on it
        dropped = bool(reason) and ch["role"] not in absent and (i in drop or reason.startswith("it ends on"))
        present = not reason
        e = {"present": present, "root": r.tolist(), "tip": tipm.tolist() if present else gt.tolist(),
             "length": length if present else L0, "donor_length": L0}
        if reason:
            e["reason"] = reason
        if dropped:
            e["dropped"] = True
        if present and ch["role"] == "axial":   # the neck: the thinnest cross-section near the donor's neck
            idx = {b["name"]: k for k, b in enumerate(rig["bones"])}
            neck = [idx[n] for n in ch["bones"] if "neck" in words(n)]
            if neck:
                fn = float((_g(positions(rig)[min(neck, key=lambda k: _depth_up(k, rig["bones"]))], gm) - g0) @ d0 / L0)
                grid = [(f, _cross_section(V, r, a, length, f)) for f in np.arange(fn - 0.12, fn + 0.121, 0.01)]
                grid = [(f, s) for f, s in grid if s is not None]
                if grid:
                    e["neck"] = [fn, float(min(grid, key=lambda t: t[1])[0])]
        out[ch["id"]] = e
    return {"global": gm, "height": H, "center_x": cx, "chains": out}


# --- fit -------------------------------------------------------------------------------------------------------------

def fit_joints(rig, c, lm, V, snap=None, moves=None):
    """New head and tail for every donor bone. A chain's bones keep their place along the donor axis (fraction) and
    their offset from it, mapped onto the measured root->tip axis and centred in the mesh cross-section; absent chains
    and unclassified bones keep the donor's rest layout (global map); extras follow their chain. `snap(p)`, when given,
    returns p moved just inside the mesh; it is applied to the weighted bones only (cloth, chains and other extras stay
    where the fit put them) and `moves`, when given, receives each bone's move as a share of the body height."""
    V = np.asarray(V, float)
    bones, gm = rig["bones"], lm["global"]
    P = positions(rig)
    G = np.array([_g(p, gm) for p in P])
    N = G.copy()
    frame, bent, fixed = {}, [], set()
    H = lm["height"]
    for i, ch in enumerate(c["chains"]):
        info = lm["chains"][ch["id"]]
        if not info["present"]:
            continue
        root, tip, mem = _donor_frame(rig, c, i)
        g0, gt = _g(root, gm), _g(tip, gm)
        L0 = info["donor_length"]
        d0 = (gt - g0) / L0
        r, tp = np.array(info["root"]), np.array(info["tip"])
        Lm = float(np.linalg.norm(tp - r))
        a = (tp - r) / Lm
        R = _rot(d0, a)
        sc = Lm / L0
        frame[ch["id"]] = (R, sc)
        near = np.ones(len(V), bool) if ch["role"] == "axial" else _seg_dist(V, r, tp) < 0.25 * Lm
        if "given" in info:   # hand-fitted: each member at its donor fraction along the given polyline, as given
            pts = np.array(info["given"], float)
            cum = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))])
            for k in mem:
                f = min(max(float((G[k] - g0) @ d0) / L0, 0.0), 1.0) * cum[-1]
                N[k] = [np.interp(f, cum, pts[:, x]) for x in range(3)]
            fixed.update(mem)
            continue
        for k in mem:
            rel = G[k] - g0
            f = float(rel @ d0) / L0
            if "neck" in info:
                f = float(np.interp(f, [0, info["neck"][0], 1], [0, info["neck"][1], 1]))
            perp = R @ (rel - (rel @ d0) * d0) * sc
            p = r + f * Lm * a + perp
            if k != mem[0]:   # centre across the axis, in the mesh near it (a high donor knee must not sink into a shell)
                if ch["role"] != "axial":   # the bent alternative: centred in all the mesh there (chosen below)
                    bent.append((k, ch["id"], *_centre(V, p, r + f * Lm * a, a, Lm, np.ones(len(V), bool))))
                p = _centre(V, p, r + f * Lm * a, a, Lm, near)[0]
            if ch["side"] == "C":   # on the symmetry plane: an asymmetric detail (a raised arm, one big leg) does not pull it
                p[0] = lm["center_x"]
            N[k] = p
    if bent:   # a limb joint takes its bent place when nearly all the mesh there is the limb's own part in the near-axis
        # fit (a spider's knee stays bent, a knee by a shell does not)
        part = regions(V, c, lm, _bone_ends(bones, c, N, H))
        for k, cid, pb, m in bent:
            if m.sum() >= 8 and (part[m] == cid).mean() >= OWN_PART:
                N[k] = pb
    for k, b in enumerate(bones):
        info = c["bones"][b["name"]]
        if info["chain"] or not info["follows"] or info["follows"] not in frame:
            continue
        j = k   # the nearest ancestor that is a chain member
        while c["bones"][bones[j]["name"]]["chain"] is None:
            j = bones[j]["parent"]
        R, sc = frame[info["follows"]]
        N[k] = N[j] + sc * (R @ (G[k] - G[j]))
        if set(words(b["name"])) & SNAP_EXTRA:
            N[k] = mean_shift(N[k], V, 0.04 * H)
    for ch in c["chains"]:   # jaw and tongue move as one to the mouth: the jaw hinge sits inside the snout
        if ch["role"] == "axial" and lm["chains"][ch["id"]]["present"]:
            mb = [k for k, b in enumerate(bones) if set(words(b["name"])) & MOUTH_EXTRA
                  and c["bones"][b["name"]]["follows"] == ch["id"]]
            jaw = [k for k in mb if "jaw" in words(bones[k]["name"])]
            if jaw:
                delta = mouth_hinge(V, lm, ch["id"]) - N[jaw[0]]
                sub, todo, kids = set(), list(mb), _children(bones)
                while todo:   # with every bone under them (a mandible left behind would drag the jaw's tail away)
                    k = todo.pop()
                    if k not in sub:
                        sub.add(k)
                        todo += kids[k]
                for k in sub:
                    N[k] = N[k] + delta
    if snap:
        wb = set(weighted_bones(c, lm))
        for k, b in enumerate(bones):
            if b["name"] in wb and k not in fixed:   # hand-fitted joints stay where they were given
                q = np.asarray(snap(N[k]), float)
                if moves is not None:
                    moves[b["name"]] = float(np.linalg.norm(q - N[k])) / H
                N[k] = q
    return _bone_ends(bones, c, N, H)


def _bone_ends(bones, c, N, H):
    """{bone: {"head", "tail"}} from the joint positions N: a tail at the mean of the bone's children in its own chain
    (else all its children), a leaf a short step on from its parent."""
    kids = _children(bones)
    out = {}
    for k, b in enumerate(bones):
        mine = c["bones"][b["name"]]["chain"]
        own = [x for x in kids[k] if mine and c["bones"][bones[x]["name"]]["chain"] == mine] or kids[k]
        if own:
            tail = N[own].mean(axis=0)
        else:
            d = N[k] - N[b["parent"]] if b["parent"] >= 0 else np.array([0, 0, 1.0])
            tail = N[k] + d / max(np.linalg.norm(d), 1e-9) * 0.015 * H
        if np.linalg.norm(tail - N[k]) < 1e-3 * H:
            tail = N[k] + np.array([0, 0, 0.015 * H])
        out[b["name"]] = {"head": N[k].tolist(), "tail": tail.tolist()}
    return out


def _centre(V, p, base, a, Lm, own):
    """(p moved across the axis `a` to the mean of the `own` mesh in a thin slab around it, the slab's vertex mask). No
    mesh there: from the axis point `base` instead (the limb is straighter than the donor's)."""
    for it in range(2):
        t = (V - p) @ a
        m = own & (np.abs(t) < 0.04 * Lm) & (np.linalg.norm(V - p - np.outer(t, a), axis=1) < 0.25 * Lm)
        if m.sum() < 8 and it == 0:
            p = base
            t = (V - p) @ a
            m = own & (np.abs(t) < 0.04 * Lm) & (np.linalg.norm(V - p - np.outer(t, a), axis=1) < 0.25 * Lm)
        if m.sum() < 8:
            break
        q = V[m].mean(axis=0)
        p = p + (q - p) - ((q - p) @ a) * a
    return p, m


def mouth_hinge(V, lm, cid):
    """Jaw hinge landmark of the axial chain `cid` (see _mouth)."""
    return _mouth(V, lm, cid)[0]


def mouth_region(V, lm, cid):
    """Per vertex, whether the jaw and tongue may weight it: the head (head_mask) below the jaw hinge (along the height
    _mouth uses). The skull above the hinge and the body below the head belong to the trunk."""
    hinge, up, head, _ = _mouth(V, lm, cid)
    return head & ((np.asarray(V, float) - hinge) @ up <= 0)


def _mouth(V, lm, cid):
    """(jaw hinge, height direction, head mask, mouth mask) of the axial chain `cid`: the head is head_mask; its mouth
    is the forward-most cluster (the monster faces -y), at that cluster's height along the chain (along z when the trunk lies
    forward); the hinge sits 40% of the way from the head's centre to the mouth, on the symmetry plane."""
    V = np.asarray(V, float)
    e = lm["chains"][cid]
    r, a = np.array(e["root"]), np.array(e["tip"]) - np.array(e["root"])
    a = a / float(np.linalg.norm(a))
    fwd, up = _facing(a)
    hm = head_mask(V, lm, cid)
    head = V[hm]
    if not len(head):
        raise ValueError("mouth_hinge: no mesh beyond the neck of %s, so no head to put the jaw in (the trunk's tip is "
                         "past the mesh: check the donor matches the body plan)" % cid)
    s = V @ fwd
    front = hm & (s >= s[hm].max() - 0.1 * (s[hm].max() - s[hm].min()))
    mouth = V[front].mean(axis=0)
    ctr = head.mean(axis=0)
    ctr[0] = lm["center_x"]
    return ctr + 0.4 * ((mouth - ctr) @ fwd) * fwd + ((mouth - ctr) @ up) * up, up, hm, front


def head_mask(V, lm, cid):
    """Per vertex, whether it is in the head of the axial chain `cid`: the mesh beyond the neck, less a tenth of the
    chain (a snout hangs below it), and on an upright trunk what juts out in front of the face below that (a beak, a
    snout, a jutting jaw): the mesh within the head's own depth under the cut that lies ahead of everything in the band
    of that depth below it (the chest)."""
    V = np.asarray(V, float)
    e = lm["chains"][cid]
    r, a = np.array(e["root"]), np.array(e["tip"]) - np.array(e["root"])
    L = float(np.linalg.norm(a))
    a = a / L
    h, cut = (V - r) @ a, ((e["neck"][1] if "neck" in e else 0.85) - 0.1) * L
    head = h > cut
    fwd, up = _facing(a)
    if head.any() and up is a:   # a trunk lying forward has its face beyond the cut already
        d = float(h[head].max()) - cut
        s = V @ fwd
        chest = (h > cut - 2 * d) & (h <= cut - d)
        if chest.any():
            head |= (h > cut - d) & (s > s[chest].max())
    return head


def _facing(a):
    """(forward, height) directions for a trunk along unit `a`: forward is -y across the trunk and height the trunk;
    when the trunk itself lies forward (a quadruped) forward is -y and height the mesh's z."""
    fwd = np.array([0.0, -1.0, 0.0]) + a[1] * a
    if np.linalg.norm(fwd) < 0.5:
        return np.array([0.0, -1.0, 0.0]), np.array([0.0, 0.0, 1.0])
    return fwd / np.linalg.norm(fwd), a


def mouth_bones(c, lm):
    """The weighted jaw and tongue bones, with the axial chain each follows."""
    return {n: c["bones"][n]["follows"] for n in weighted_bones(c, lm) if set(words(n)) & MOUTH_EXTRA}


def weighted_bones(c, lm):
    """Bones that take skin weight: members of present chains, plus jaw/tongue that follow a present chain."""
    ok = {i for i, e in lm["chains"].items() if e["present"]}
    return sorted(n for n, b in c["bones"].items() if b["weighted"] and (b["chain"] or b["follows"]) in ok)


# --- weight gate -----------------------------------------------------------------------------------------------------

def _seg_dist(V, a, b):
    ab = b - a
    t = np.clip(((V - a) @ ab) / max(float(ab @ ab), 1e-12), 0, 1)
    return np.linalg.norm(V - (a + np.outer(t, ab)), axis=1)


def regions(V, c, lm, joints, *, matches=None):
    """Per vertex the chain whose body part it is: the nearest present limb (arm, leg, wing, tail) whose fitted bones
    lie within twice the limb's radius (its thinnest cross-section) and nearer than the trunk's,
    else the trunk (the axial chain).
    A shell or belly beyond every limb is the trunk's, however near a thigh's bone it is."""
    V = np.asarray(V, float)
    trunk = next(ch for ch in c["chains"] if ch["role"] == "axial")
    out = np.array([trunk["id"]] * len(V), object)
    best = np.min([_seg_dist(V, np.array(joints[n]["head"]), np.array(joints[n]["tail"])) for n in trunk["bones"]], axis=0)
    for ch in c["chains"]:
        e = lm["chains"][ch["id"]]
        if ch["role"] == "axial" or not e["present"]:
            continue
        r, tp = np.array(e["root"]), np.array(e["tip"])
        L = float(np.linalg.norm(tp - r))
        a = (tp - r) / max(L, 1e-9)
        rads = []   # the thinnest cross-section along it: a body wall over the limb's start does not widen it
        for f in (0.3, 0.5, 0.7, 0.9):
            t = (V - (r + f * L * a)) @ a
            perp = np.linalg.norm(V - (r + f * L * a) - np.outer(t, a), axis=1)
            m = (np.abs(t) < 0.04 * L) & (perp < 0.25 * L)
            if m.sum() >= 8:
                rads.append(float(perp[m].mean()))
        rad = float(np.median(rads)) if rads else 0.1 * L
        d = np.min([_seg_dist(V, np.array(joints[n]["head"]), np.array(joints[n]["tail"])) for n in ch["bones"]], axis=0)
        win = (d < 2 * rad) & (d < best)
        out[win], best[win] = ch["id"], d[win]
    for q in lm.get("props", []):   # a held prop is its hand's part, however far from the limb
        if bvh_props.is_mesh(q):
            continue
        lo, hi = np.array(q["box"])
        out[((V >= lo) & (V <= hi)).all(axis=1)] = q["chain"]
    if matches is None:
        matches = bvh_props.match_props(V, lm.get("props", ()), joints)
    for m in matches:
        out[m.assigned] = m.prop["chain"]
    return out


def prop_bones(c, lm, joints):
    """[(vertex box, end bone)] per boxed prop: the chain's weighted member farthest from its root (the hand)."""
    out = []
    for q in lm.get("props", []):
        if bvh_props.is_mesh(q):
            continue
        ch = next(x for x in c["chains"] if x["id"] == q["chain"])
        r = np.array(joints[ch["root"]]["head"])
        end = max((n for n in ch["bones"] if c["bones"][n]["weighted"]),
                  key=lambda n: np.linalg.norm(np.array(joints[n]["head"]) - r))
        out.append((np.array(q["box"], float), end))
    return out


def weight_gate(V, dominant, c, lm, joints, moves=None, *, matches=None):
    """`dominant[v]` is the bone with the largest weight on vertex v (None = unweighted). Each vertex belongs to the
    body part `regions` gives it; `agree` is the share of a part's vertices whose dominant bone is a member of that
    part's chain (jaw/tongue count for the axial chain), so a shell skinned to the legs fails. `absent` lists each chain
    left at rest and why (measure_landmarks); a `dropped` one (the mesh had a part for it that another chain took, and
    the spec does not list its role as absent) fails the gate. Passes when nothing is unweighted, the overall share is
    at least 0.85, every present chain owns vertices with a share of at least 0.5, nothing is dropped, no jaw or tongue
    bone is dominant outside its region (`mouth`: per bone its vertices and those outside `mouth_region`) and no snap
    (`moves`, share of the body height each weighted joint moved to get inside the mesh) exceeds SNAP_CAP."""
    V = np.asarray(V, float)
    ids = [i for i, e in lm["chains"].items() if e["present"]]
    if not ids:
        return {"unweighted": sum(d is None for d in dominant), "agree": 0.0, "chains": {}, "pass": False,
                "error": "no donor chain was found on the mesh, nothing to weight (check the donor matches the body plan)"}
    part = regions(V, c, lm, joints, matches=matches)
    own = np.array([(c["bones"][d]["chain"] or c["bones"][d]["follows"]) if d else None for d in dominant], object)
    unweighted = int(sum(d is None for d in dominant))
    per, hit = {}, 0
    for i in ids:
        m = part == i
        a = int((own[m] == i).sum())
        hit += a
        per[i] = {"vertices": int(m.sum()), "agree": round(a / m.sum(), 3) if m.sum() else None}
    share = hit / max(len(V), 1)
    ok = unweighted == 0 and share >= 0.85 and all(p["agree"] is not None and p["agree"] >= 0.5 for p in per.values())
    out = {"unweighted": unweighted, "agree": round(share, 3), "chains": per,
           "absent": {i: e.get("reason", "") for i, e in lm["chains"].items() if not e["present"]}}
    role = {ch["id"]: ch["role"] for ch in c["chains"]}
    dropped = sorted(i for i, e in lm["chains"].items() if e.get("dropped"))
    err = []
    if dropped:
        ok = False
        err.append("; ".join("%s dropped: %s" % (i, lm["chains"][i]["reason"]) for i in dropped)
                   + ". If the monster has no such part, add `absent: %s` to the brief (rig_bl.py --absent); otherwise "
                     "fix the mesh so the part is there" % ", ".join(sorted({role[i] for i in dropped})))
    mouth = {}   # the jaw and tongue weight the head below their hinge only (a jaw reaching into a shell or skull fails)
    for n, cid in mouth_bones(c, lm).items():
        m = np.array([d == n for d in dominant], bool)
        mouth[n] = {"vertices": int(m.sum()), "outside": int((m & ~mouth_region(V, lm, cid)).sum())}
    if mouth:
        out["mouth"] = mouth
        front = {}   # the jaw and tongue reach the front of the face (the mouth cluster), not only the back of the head
        for cid in sorted(set(mouth_bones(c, lm).values())):
            front[cid] = int(sum(dominant[i] in mouth for i in np.flatnonzero(_mouth(V, lm, cid)[3])))
        out["mouth_front"] = front
        if not all(front.values()):
            ok = False
            err.append("the jaw and tongue weight no vertex at the front of the face (the mouth, rigfit._mouth), so the "
                       "mouth would not open")
        bad = sorted(n for n, x in mouth.items() if x["outside"])
        if bad:
            ok = False
            err.append("%s weight%s %d vertices outside the head below the jaw hinge (rigfit.mouth_region)"
                       % (", ".join(bad), "s" if len(bad) == 1 else "", sum(mouth[n]["outside"] for n in bad)))
    if err:
        out["error"] = "; ".join(err)
    if moves is not None:   # a joint the snap had to move far is a fit error, not something to hide
        big = {n: round(m, 4) for n, m in moves.items() if m > SNAP_CAP}
        out.update(snap_cap=SNAP_CAP, snaps={n: round(m, 4) for n, m in sorted(moves.items()) if m > 0},
                   snap_max=round(max(moves.values(), default=0.0), 4), snaps_over_cap=big)
        ok = ok and not big
    out["pass"] = bool(ok)
    return out


# --- images ----------------------------------------------------------------------------------------------------------

def write_png(path, rgb):
    import struct
    import zlib
    h, w, _ = rgb.shape
    raw = b"".join(b"\0" + rgb[y].tobytes() for y in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                           + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def draw(path, V, joints, c=None, size=640, axes=(0, 1), panel_w=None):
    """One panel per horizontal axis in `axes` (0 = front: x, 1 = side: y) against z: the mesh as grey dots, bones as
    lines (one colour per chain), joint heads yellow."""
    V = np.asarray(V, float)
    lo, hi = V.min(axis=0), V.max(axis=0)
    pw = panel_w or size
    k = min((size - 40) / max(hi[2] - lo[2], 1e-6), (pw - 40) / max(max(hi[a] - lo[a] for a in axes), 1e-6))
    img = np.full((size, pw * len(axes), 3), 20, np.uint8)
    chains = sorted({b["chain"] or b["follows"] or "" for b in c["bones"].values()}) if c else [""]
    pal = [(255, 90, 90), (90, 255, 90), (90, 160, 255), (255, 170, 60), (220, 90, 255), (60, 230, 230)]

    def px(p, panel):
        a = axes[panel]
        return pw * panel + pw / 2 + (p[a] - (lo[a] + hi[a]) / 2) * k, size - 20 - (p[2] - lo[2]) * k

    def dot(x, y, col, r=0):
        x, y = int(round(x)), int(round(y))
        if 0 <= y - r and y + r < size and 0 <= x - r and x + r < img.shape[1]:
            img[y - r:y + r + 1, x - r:x + r + 1] = col
    for panel in range(len(axes)):
        for v in V[:: max(1, len(V) // 60000)]:
            dot(*px(v, panel), (90, 90, 90))
        for n, jt in joints.items():
            chain = (c["bones"][n]["chain"] or c["bones"][n]["follows"]) if c else None
            col = pal[chains.index(chain or "") % len(pal)]
            h, t = px(jt["head"], panel), px(jt["tail"], panel)
            for s in np.linspace(0, 1, 40):
                dot(h[0] + (t[0] - h[0]) * s, h[1] + (t[1] - h[1]) * s, col)
            dot(*h, (255, 255, 0), 1)
    write_png(path, img)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "classify":   # rigfit.py classify rig.json out.json
        Path(sys.argv[3]).write_text(json.dumps(classify(json.loads(Path(sys.argv[2]).read_text())), indent=1))
    else:
        raise SystemExit("usage: rigfit.py classify <rig.json> <classification.json>")
