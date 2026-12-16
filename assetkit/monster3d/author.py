"""The authored-monster route: one Blender master -> native HD unit and classic (Legacy) DCC/COF art.

  python -m assetkit.monster3d author rig    --monster <monster.json> <rig.json>
  python -m assetkit.monster3d author hd     --monster <monster.json> <export dir> <stage dir>
  python -m assetkit.monster3d author index  --monster <monster.json> <stage dir> <model_lod_desc.bin>
  python -m assetkit.monster3d author legacy --monster <monster.json> <render dir> <data dir>
  python -m assetkit.monster3d author check  --monster <monster.json> <stage dir> <data dir>
  python -m assetkit.monster3d author sheet  --monster <monster.json> <stage dir> <data dir> <out.png> [--modes A1,DT]
  python -m assetkit.monster3d author manifest --monster <monster.json> <master.blend> <export dir> <stage dir> <data dir> <out.json>
  python -m assetkit.monster3d author run <work dir> [--from PHASE] [--only PHASE]    (resumable phases, see run.py)
  python -m assetkit.monster3d author approve <work dir>                              (the owner's concept sign-off)

Unlike the sprite-fitting route (docs/monster-sprite-to-3d.md) nothing is fitted to an old sprite: the mesh, rig and
clips are authored in Blender (assetkit/monster3d/blender/author_bl.py: rig, export, render) on a donor skeleton, and both
renderers are built from the same master. docs/monster-authoring.md is the guide.

The monster config adds to MONSTER_DEFAULTS:
  "modes":  {"NU": {"clip": "neutral", "frames": 8, "speed": 168, "events": {"7": 1}}, ...}: per classic mode the
            master's action (= the donor clip slot it fills), the classic frame count and COF speed (fps = 25 x speed /
            256; the HD clip lasts frames / fps) and COF frame events (1 attack, 2 missile, 3 sound, 4 skill).
  "aliases": {"walk2": "walk", ...}: donor clip slots filled with another clip; a slot named nowhere hosts a mode clip
            the donor has no slot for, else the master's "neutral" action held still.
  "legacy": {"comp": "tr", "style": "lit", "wclass": "hth", "dirs": 8, "canvas": [w, h], "anchor": [x, y],
            "palette": "act1", "alpha": 0.5, "light": {...}}: classic output settings (author_bl.py render).

rig     dumps the donor skeleton (names, parents, bind world matrices) for author_bl.py rig.
hd      runs s0_base for the donor, then puts the master's export in: every LOD's mesh and weights, the maps (BC3
        albedo, DXT5nm normal, ORM), every clip slot (lengths from "modes"), the state machine's bindings, the unit
        scale. Writes <stage>/overlay like the other stage scripts. A master with several materials (export.json "sets")
        gets one texture set per material: one triangle group each, the first named like the donor's maps
        (<name>_alb.texture), set i > 0 as <name>_s<i>_alb.texture, each bound to a copy of the donor's material.
        A root bone's clip translation (a death-grounding lift) moves onto its children: the game ignores it (E1).
index   adds the unit's torso.model to a model_lod_desc.bin with its own records (a new path that is not there loads and is
        never drawn).
legacy  turns author_bl.py render's frames into <data>/global/monsters/<token>/<comp>/<token><comp><style><mode><wclass>.dcc,
        <data>/global/monsters/<token>/cof/<token><mode><wclass>.cof and an identity palshift.dat; the palette's
        indices 1..224 (the same in every act), alpha cut, 4 codes per cell.
sheet   HD (assetkit.view) above Legacy for every mode at its event frame (else the middle one), classic direction order.
manifest records how the files were made: the toolkit commit, Blender's version, the sha256 of the monster config, the
        master and the export, and the path, size and sha256 of every file under <stage>/overlay and <data>.
check   cross-checks the two: clip lengths against COF frames and speed, events, directions, COF boxes against frames.
"""
import json
import shutil
import sys
from pathlib import Path

import numpy as np

from assetkit.monster3d import common, hd_walk

MODE_IDS = {"DT": 0, "NU": 1, "WL": 2, "GH": 3, "A1": 4, "A2": 5, "BL": 6, "SC": 7, "S1": 8, "S2": 9, "S3": 10,
            "S4": 11, "DD": 12, "KB": 13, "SQ": 14, "RN": 15}
KINDS = {"AlbedoTexture": "alb", "NormalTexture": "nrm", "ORMTexture": "orm", "ThicknessTexture": "sss", "MaskTexture": "msk"}
PALETTE_LAST = 224          # indices above differ per act palette


def mode_length(m: dict) -> float:
    from assetkit.monster3d import clips
    return clips.mode_length(m)


def prefetch(donor: str):
    """The donor unit's files into common.D2R when that folder is assetkit's CASC cache (assetkit.view.casc); a plain extract
    already has them."""
    try:
        from assetkit.view import casc
        root = casc.from_site()
    except Exception:  # noqa: BLE001  (no game configured: common.D2R must be a full extract)
        return
    base = "data/hd/character/enemy/%s" % donor
    want = [base + ".json", base + "/%s_state_machine.json" % donor, base + "/animation/combined.animations",
            base + "/skeleton/%s.skeleton" % donor, base + "/animation/combined.timelines"]
    want += [base + "/%s_lod%d.model" % (s, k) for s in ("torso", "base_body") for k in range(5)]
    unit = root.find(base + ".json")
    if unit is not None:
        dep = json.loads(Path(unit).read_text(encoding="utf-8"))["dependencies"]
        want += [d["path"] for k in ("textures", "json", "models", "skeletons") for d in dep.get(k, [])]
    for p in want:
        root.find(p)


def donor_skeleton(donor: str):
    from assetkit.formats import d2r_model as dm
    path = common.D2R / "hd/character/enemy" / donor / "skeleton" / (donor + ".skeleton")
    tree = dm.parse_tree(dm.Gr2File.read(path.read_bytes()))
    out = []
    for b in tree["Skeletons"][0]["Bones"]:
        inv = np.array(b["InverseWorldTransform"], float).reshape(4, 4).T     # stored row-vector; column form here
        out.append({"name": b["Name"], "parent": int(b["ParentIndex"]), "world": np.linalg.inv(inv).tolist()})
    return out


def rigid(W):
    """W (4x4) with its 3x3 made orthonormal (the nearest, by polar decomposition: no scale or shear); translation
    kept. An already rigid W comes back unchanged."""
    W = np.array(W, float)
    U, _, Vt = np.linalg.svd(W[:3, :3])
    W[:3, :3] = U @ Vt
    return W


def stretch(W):
    """W's scale-shear in its own frame: W = rigid(W) @ stretch(W) (3x3)."""
    W = np.asarray(W, float)
    return rigid(W)[:3, :3].T @ W[:3, :3]


def write_track(cw, tr, motion, F):
    """motion (q, p, ts) from the master rewrites the track: it is unit scale against the master's bind, and set_track
    resets the donor's scale curve, so the bind-scale fix F would only shrink the bone (I @ F = the bind's inverse
    scale). F (clip_scale_fix) applies to a track left on the donor's clip."""
    if motion is not None:
        cw.set_track(tr, *motion)
    elif F is not None:
        cw.scale_track(tr, F)


def clip_scale_fix(donor_world, bind_world):
    """The 3x3 that `hd` right-multiplies a bone's clip scale-shear by when the master's bind lacks the donor bind's
    scale (fit_bones dropped it), so the donor clip's scale relative to the bind is kept; None when nothing to fix."""
    F = np.linalg.inv(stretch(donor_world)) @ stretch(bind_world)
    return None if np.abs(F - np.eye(3)).max() < 1e-4 else F


def root_to_children(quat, pos, parent, rest):
    """D2R ignores the root bone's translation (knowledge/hd-graphics.md E1): a death lift or bob keyed on a parentless
    bone shows in Blender and is lost in game. Each parentless bone goes back to its rest translation `rest[i]` and its
    direct children carry the difference in its frame (child += R^T (t - rest)), so every other bone's world pose is
    unchanged. quat (T, n, 4) xyzw and pos (T, n, 3) are local per bone (clip_<name>.npz); parent (n,) with -1 for a root.
    Returns (pos, {root index: (largest move, number of children)}); a root without children keeps the move it loses.
    Every parentless bone counts as a root (a loose prop root as well): the game drops each one's translation."""
    Q, P = np.asarray(quat, float), np.array(pos, float)
    moved = {}
    for r in [i for i, p in enumerate(parent) if p < 0]:
        d = P[:, r] - np.asarray(rest[r], float)
        m = float(np.abs(d).max()) if len(d) else 0.0
        if m < 1e-6:
            continue
        kids = [i for i, p in enumerate(parent) if p == r]
        x, y, z, w = Q[:, r].T
        R = np.stack([np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], -1),
                      np.stack([2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)], -1),
                      np.stack([2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)], -1)], 1)
        local = np.einsum("tji,tj->ti", R, d)
        for c in kids:
            P[:, c] += local
        P[:, r] = rest[r]
        moved[r] = (m, len(kids))
    return P, moved


def fit_bones(bones):
    """The donor's bones as the fit's start: binds rigid. A donor bone may bind with scale (megademon1's wing membranes
    at 4-7x); the fitted master's bind must be rigid for `hd` to rewrite it, so the scale is dropped here, and `hd`
    divides it out of that bone's clip scale curves (clip_scale_fix)."""
    return [dict(b, world=rigid(b["world"]).tolist()) for b in bones]


def cmd_rig(a):
    m = common.need_monster()
    prefetch(m["donor"])
    bones = fit_bones(donor_skeleton(m["donor"]))
    out = {"donor": m["donor"], "scale": float(m.get("scale", 1.0)), "bones": bones}
    if m.get("rig_ignore"):
        out["ignore"] = list(m["rig_ignore"])   # rigfit.classify leaves bones with these name words out of the fit
    Path(a[0]).write_text(json.dumps(out))
    print("rig: %s, %d bones -> %s" % (m["donor"], len(bones), a[0]))


# --- hd --------------------------------------------------------------------------------------------------------------

def absorb_islands(pos, T, side, so, sl):
    """`side` (per vertex: 1 secondary, 0 limb, -1 neither; `so`/`sl` its secondary and limb weight) with each island
    flipped to the side around it: a connected region of one side (vertices welded by position across UV seams) that
    only the other side borders and that holds no vertex wholly on its own side. Lucion's knee had 13 leg-surface
    vertices just over half on a side tail: cut with the tail, they flew off the shin as grey slivers in walk (#570).
    The tails themselves hold vertices wholly on the tail, so they stay."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    _, wid = np.unique(np.asarray(pos), axis=0, return_inverse=True)
    wid = wid.ravel()
    n = int(wid.max()) + 1
    ws = np.full(n, -1)
    ws[wid] = side                                   # welded copies share their weights, so their side
    tot = np.where(so + sl > 0, so + sl, 1)
    pure = {1: np.zeros(n, bool), 0: np.zeros(n, bool)}
    pure[1][wid[so / tot >= 0.99]] = True
    pure[0][wid[(sl / tot >= 0.99) & (so + sl > 0)]] = True
    E = wid[np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]])]
    E = E[E[:, 0] != E[:, 1]]
    E = np.concatenate([E, E[:, ::-1]])
    flip = np.zeros(n, bool)
    for s in (0, 1):
        m = (ws[E[:, 0]] == s) & (ws[E[:, 1]] == s)
        _, lab = connected_components(coo_matrix((np.ones(m.sum()), (E[m, 0], E[m, 1])), shape=(n, n)), directed=False)
        lab = np.where(ws == s, lab, -1)
        out_e = E[(lab[E[:, 0]] >= 0) & (lab[E[:, 1]] < 0)]       # edges leaving a region
        keep = set(lab[out_e[ws[out_e[:, 1]] != 1 - s, 0]].tolist()) | set(lab[pure[s] & (ws == s)].tolist())
        for c in set(lab[out_e[:, 0]].tolist()) - keep:
            flip |= lab == c
    out = side.copy()
    f = flip[wid] & (side >= 0)
    out[f] = 1 - side[f]
    return out


def split_secondary(lod, own, limb):
    """The LOD (dict of pos, nrm, uv, tris, bone_idx, weights, ...) with secondary chains (`own`: tails, wings) cut
    from the limb chains (`limb`: legs, arms) they grew into. Each vertex goes to the side holding more of its weight
    and keeps only that side's weights; a vertex a triangle of the other side also uses is copied for that side, its
    weights the other side's vertices' of that triangle. A generated master fuses a side tail into the leg it hangs
    beside: shared weights dragged the tail with the knee, split weights tore a sheet between them (#570).
    Returns (new lod dict, vertices copied, vertices whose weights changed)."""
    I, W, T = np.asarray(lod["bone_idx"]), np.array(lod["weights"], float), np.asarray(lod["tris"])
    o, li = np.isin(I, list(own)), np.isin(I, list(limb))
    so, sl = (W * o).sum(1), (W * li).sum(1)
    side = np.where(so + sl <= 0, -1, (so > sl).astype(int))      # 1 secondary, 0 limb, -1 neither
    side = absorb_islands(np.asarray(lod["pos"]), T, side, so, sl)

    def keep(w, i, s):
        w = w * ~(np.isin(i, list(limb)) if s == 1 else np.isin(i, list(own)))
        t = w.sum()
        return w / t if t > 0 else None
    out_w, changed = W.copy(), 0
    for v in np.nonzero(side >= 0)[0]:
        w = keep(W[v], I[v], side[v])
        if w is not None and not np.allclose(w, W[v]):
            out_w[v], changed = w, changed + 1
    ts = side[T]
    tside = np.where((ts == 1).sum(1) > (ts == 0).sum(1), 1, 0)
    copies, extra_i, extra_w, src = {}, [], [], []
    T2 = T.copy()
    for f in np.nonzero(((ts == 1).any(1)) & ((ts == 0).any(1)))[0]:
        s = tside[f]
        mates = [v for v in T[f] if side[v] == s]
        for c, v in enumerate(T[f]):
            if side[v] in (-1, s):
                continue
            if (v, s) not in copies:
                w = keep(W[v], I[v], s)
                if w is None:                         # nothing of this side on it: its triangle-mates' weights
                    i, w = I[mates[0]], out_w[mates[0]]
                else:
                    i = I[v]
                copies[(v, s)] = len(W) + len(src)
                src.append(v)
                extra_i.append(i)
                extra_w.append(w)
            T2[f, c] = copies[(v, s)]
    new = dict(lod)
    if src:
        for key in ("pos", "nrm", "uv"):
            new[key] = np.concatenate([np.asarray(lod[key]), np.asarray(lod[key])[src]])
        new["bone_idx"] = np.concatenate([I, np.array(extra_i, I.dtype)])
        out_w = np.concatenate([out_w, np.array(extra_w)])
    new["weights"], new["tris"] = out_w.astype(np.asarray(lod["weights"]).dtype), T2
    return new, len(src), changed


def add_bones(bones, full, want) -> list:
    """Append to a model's skeleton (list of bone Objs) the bones named in `want` that it lacks, ancestors first, copied
    from the unit's full skeleton `full`. A donor's model skeleton holds only the bones its own mesh uses (Diablo's torso
    has no spirit wings): without them the master's wing weights fell back to the root and the wings rode the body
    rigidly whatever their keys did (#570). Returns the names added."""
    from assetkit.formats import d2r_model as dm
    idx = {b["Name"]: i for i, b in enumerate(bones)}
    fidx = {b["Name"]: i for i, b in enumerate(full)}
    added = []

    def need(n):
        if n in idx:
            return idx[n]
        b = full[fidx[n]]
        p = int(b["ParentIndex"])
        pi = need(full[p]["Name"]) if p >= 0 else -1
        c = dm.Obj(b.td, dict(b.f))
        c["ParentIndex"] = pi
        idx[n] = len(bones)
        bones.append(c)
        added.append(n)
        return idx[n]
    for n in want:
        if n in fidx:
            need(n)
    return added


def set_bind(bones, worlds: dict) -> list:
    """Rewrite a GR2 skeleton (list of bone Objs) to bind world matrices `worlds` {name: 4x4 column-vector}: every bone
    whose own or parent's matrix changed gets a new rest Transform (rigid: position + orientation) and inverse world
    transform. Returns the names rewritten."""
    from assetkit.formats import d2r_model as dm
    from assetkit.monster3d.s5_death import mat_q
    W = {}
    for b in bones:
        inv = np.array(b["InverseWorldTransform"], float).reshape(4, 4).T
        W[b["Name"]] = np.linalg.inv(inv)
    names = [b["Name"] for b in bones]
    changed = {n for n in names if n in worlds and np.abs(worlds[n] - W[n]).max() > 1e-4}
    done = []
    for b in bones:
        n, p = b["Name"], int(b["ParentIndex"])
        pn = names[p] if p >= 0 else None
        if n not in changed and pn not in changed:
            continue
        Wn = worlds.get(n, W[n])
        Wp = worlds.get(pn, W[pn]) if pn else np.eye(4)
        L = np.linalg.inv(Wp) @ Wn
        if np.abs(np.linalg.norm(L[:3, :3], axis=0) - 1).max() > 1e-3:
            raise SystemExit("bone %s: its bind is scaled or sheared; only rigid binds can be rewritten" % n)
        tr = b["Transform"]
        b["Transform"] = dm.Transform(tr.flags | 3, tuple(float(x) for x in L[:3, 3]), tuple(float(x) for x in mat_q(L[:3, :3])),
                                      (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0))
        b["InverseWorldTransform"] = [float(x) for x in np.linalg.inv(Wn).T.ravel()]
        done.append(n)
    return done


def body_mesh(tree, material=None) -> str:
    """The donor mesh the master's mesh replaces (its material is kept): the one with material `material`, else the
    largest."""
    meshes = tree["Meshes"]
    if material:
        for me in meshes:
            mb = me["MaterialBindings"]
            if mb and mb[0]["Material"]["Name"] == material:
                return me["Name"]
        raise SystemExit("no donor mesh with material %s" % material)
    return max(meshes, key=lambda me: len(me["PrimaryVertexData"]["Vertices"].obj or []))["Name"]


def bind_states(sm, wclass, modes, host, skills=None):
    """Bind every state to the monster's weapon class, and a mode's state to its clip for every class. `skills`
    ({skill index: {"name", "clips", "loop"?, "state"?}}, monster.json): the monster's own sequence-mode skills (the port's
    LucionDash, PrimeBolt). Each prefers its "state" id among the donor's sequence states, then falls back to a
    free state. The donor's states carry the transitions, so none is added. A skill state left unbound plays
    nothing: the unit glides through the skill (#570: Lucion's dash)."""
    for st in sm["states"]:
        # the game looks a state up by the monster's weapon class (monstats2 BaseW): a donor bound to another class
        # (skeleton1: 1hs) leaves the monster with no animation state at all
        b = st.get("animationBindings") or {}
        if b and wclass not in b:
            b[wclass] = next(iter(b.values()))
        for mode, mm in modes.items():
            if st["modeId"] == MODE_IDS[mode] or (mode == "WL" and st["modeId"] == 100 and st["_name"] == "Walk"):
                bound = next((h for h, c in host.items() if c == mm["clip"]), mm["clip"])
                st["animationBindings"] = {k: [bound] for k in st["animationBindings"]}
    skills = skills or {}
    free = {st["stateId"]: st for st in sm["states"] if st["modeId"] == MODE_IDS["SQ"]}
    assigned = {}
    for idx, v in skills.items():
        if "state" in v:
            st = free.pop(int(v["state"]), None)
            if st is not None:
                assigned[idx] = st

    for idx in skills:
        if idx in assigned:
            continue
        st = next((s for s in free.values() if s["skillIndex"] == int(idx)), None)
        if st is not None:
            assigned[idx] = free.pop(st["stateId"])

    skill_ids = {int(idx) for idx in skills}
    remaining = iter(sorted(free.values(), key=lambda st: st["skillIndex"] in skill_ids))
    for idx, v in skills.items():
        st = assigned.get(idx) or next(remaining, None)
        if st is None:
            raise SystemExit("hd: no sequence state left for skill %s (%s)" % (idx, v.get("name")))
        st.update(skillIndex=int(idx), stepIndex=0, _name=v.get("name", st["_name"]),
                  loopCount=0 if v.get("loop") else 1)
        st["animationBindings"] = {wclass: [next((h for h, c in host.items() if c == x), x) for x in v["clips"]]}


def set_stem(name: str, i: int) -> str:
    """Texture file stem of texture set i: the donor-named one for set 0."""
    return name if i == 0 else "%s_s%d" % (name, i)


def _clone(x):
    from assetkit.formats import d2r_model as dm
    if isinstance(x, dm.Obj):
        return dm.Obj(x.td, {k: _clone(v) for k, v in x.f.items()})
    return [_clone(v) for v in x] if isinstance(x, list) else x


def listed(tree, key, obj):
    """obj added to the file's root list `key` (Materials, Textures) unless that list already holds it."""
    if not any(x is obj for x in tree[key]):
        tree[key].append(obj)


def hidden_groups(me):
    """Group indices of mesh `me` the game never draws: its ExtendedData.MaterialSets are alternative looks (diablo's
    body / body_burned, each set {FirstIndex, Count} a run of groups over the same triangles) and the game draws one
    set, set 0 by default. A donor's sets kept on a mesh split into part groups hid every group past set 0: Lucion's
    head (#570). Vanilla: a mesh of disjoint part groups (batdemon1 body / wings) has no sets."""
    try:
        sets = me["ExtendedData"].obj["MaterialSets"] or []
    except (KeyError, TypeError, AttributeError):
        return []
    if not sets:
        return []
    first = sets[0]
    shown = set(range(int(first["FirstIndex"]), int(first["FirstIndex"]) + int(first["Count"])))
    return [i for i in range(len(me["PrimaryTopology"]["Groups"])) if i not in shown]


def unlisted(tree):
    """[(mesh, group's material, what)] for every material group whose material, or a texture of it, is missing from
    the file's root Materials / Textures lists (every vanilla model lists them), or that a material set hides."""
    bad = []
    for me in tree["Meshes"]:
        if len({(g["TriFirst"], g["TriCount"]) for g in me["PrimaryTopology"]["Groups"]}) > 1:   # part groups
            for i in hidden_groups(me):
                bad.append((me["Name"], me["MaterialBindings"][me["PrimaryTopology"]["Groups"][i]["MaterialIndex"]]["Material"]["Name"],
                            "hidden by the mesh's MaterialSets"))
        for g in me["PrimaryTopology"]["Groups"]:
            mat = me["MaterialBindings"][g["MaterialIndex"]]["Material"]
            if not any(x is mat for x in tree["Materials"]):
                bad.append((me["Name"], mat["Name"], "material"))
            for mp in mat["Maps"]:
                t = mp["Map"].get("Texture")
                if t is not None and not any(x is t for x in tree["Textures"]):
                    bad.append((me["Name"], mat["Name"], "texture " + str(t["FromFileName"]).split("/")[-1]))
    return bad


def split_sets(me, mat, n, folder, name, tree=None):
    """Mesh `me` (its triangles sorted by texture set, `mat` each triangle's set) -> one topology group and one material
    binding per set; binding i is a copy of the donor's material with its maps on set i's textures (as vanilla scarab1's
    body and gore groups). With `tree` (the model file), every copy and its textures join the file's root lists."""
    topo = me["PrimaryTopology"]
    g0, b0 = topo["Groups"][0], me["MaterialBindings"][0]
    groups, binds, first = [], [], 0
    for i in range(n):
        cnt = int((mat == i).sum())
        g = _clone(g0)
        g["MaterialIndex"], g["TriFirst"], g["TriCount"] = i, first, cnt
        first += cnt
        if cnt:     # a LOD without triangles of set i gets no zero-triangle group (its binding stays: indices are stable)
            groups.append(g)
        b = _clone(b0)
        b["Material"]["Name"] = "%s_set%d" % (b0["Material"]["Name"], i)
        for mp in b["Material"]["Maps"]:
            if mp["Usage"] in KINDS and mp["Map"].get("Texture"):
                mp["Map"]["Texture"]["FromFileName"] = "data/%s/%s_%s.texture" % (folder, set_stem(name, i), KINDS[mp["Usage"]])
        binds.append(b)
    if first != len(mat) or np.any(np.diff(mat) < 0):
        raise SystemExit("hd: the triangles are not sorted by texture set")
    topo["Groups"], me["MaterialBindings"] = groups, binds
    try:                     # part groups, all drawn: no alternative material sets (the donor's would show set 0 only)
        me["ExtendedData"].obj["MaterialSets"] = []
    except (KeyError, TypeError, AttributeError):
        pass
    if tree is not None:     # vanilla lists every bound material and texture in the file's root lists
        for bb in binds:
            listed(tree, "Materials", bb["Material"])
            for mp in bb["Material"]["Maps"]:
                if mp["Map"].get("Texture"):
                    listed(tree, "Textures", mp["Map"]["Texture"])


def write_set(folder_dir, stem, exp, maps, size, specular, usages, report):
    """One texture set's BC3 files (<stem>_alb|nrm|orm|sss|msk.texture, the usages the donor's material has) from the
    export's images in `maps` (kind -> file), flat where it has none."""
    from assetkit.formats import d2r_texture
    from assetkit.monster3d.s5_build import dxt5nm
    from PIL import Image

    def img(kind, mode="RGB"):
        return np.asarray(Image.open(exp / maps[kind]).convert(mode).resize((size, size), Image.LANCZOS)) if kind in maps else None

    alb = img("albedo")
    nrm = img("normal")
    rough = img("roughness", "L")
    orm = img("orm")                                                # R occlusion, G roughness, B metal (texproj apply)
    spec = int(round(255 * specular))
    px = {"alb": np.dstack([alb if alb is not None else np.full((size, size, 3), 128, np.uint8),
                            np.full((size, size), 255, np.uint8)]),
          "nrm": dxt5nm(nrm) if nrm is not None else np.tile(np.array([255, 128, 0, 128], np.uint8), (size, size, 1)),
          "orm": np.dstack([orm if orm is not None else np.dstack([
                                np.full((size, size), 255, np.uint8),
                                rough if rough is not None else np.full((size, size), 209, np.uint8),
                                np.zeros((size, size), np.uint8)]),
                            np.full((size, size), spec, np.uint8)]),
          "sss": np.tile(np.array([0, 0, 0, 255], np.uint8), (size, size, 1)),
          "msk": np.tile(np.array([0, 0, 0, 255], np.uint8), (size, size, 1))}
    got = {}
    for usage in usages:
        kind = KINDS[usage]
        d2r_texture.write_bc3(folder_dir / ("%s_%s.texture" % (stem, kind)), px[kind], int(np.log2(size)) + 1, linear=kind != "alb")
        got[kind] = maps.get({"alb": "albedo", "nrm": "normal", "orm": "orm" if "orm" in maps else "roughness"}.get(kind, ""), "flat")
    report.append({"stem": stem, "maps": got})


def cmd_hd(a):
    from assetkit.formats import d2r_mesh, d2r_model as dm
    from assetkit.monster3d import s0_base
    m = hd_walk.with_duration(common.need_monster())
    exp, stage = Path(a[0]), Path(a[1])
    info = json.loads((exp / "export.json").read_text())
    sets = info.get("sets") or [{"material": "", "maps": info.get("maps", {})}]
    if stage.exists():
        shutil.rmtree(stage)
    prefetch(m["donor"])
    s0_base.main([str(stage)])
    out, folder, name = stage / "overlay", common.FOLDER, common.NAME
    base = json.loads((stage / "build.json").read_text())
    bind = np.load(exp / "bind.npz")
    names, parent = [str(n) for n in bind["names"]], [int(p) for p in bind["parent"]]
    donor = {b["name"]: np.array(b["world"]) for b in donor_skeleton(m["donor"])}
    worlds = {n: np.array(W) for n, W in zip(names, bind["world"])}
    moved = sorted(n for n in names if np.abs(worlds[n] - donor[n]).max() > 1e-3)
    report = {"unit": common.UNIT, "donor": m["donor"], "moved_bones": moved, "lods": [], "clips": {}}
    if moved:       # the master's proportions: its own skeleton beside the models, every LOD's skeleton the same
        donor_dir = "hd/character/enemy/%s" % m["donor"]
        sk_rel = "%s/skeleton/%s.skeleton" % (folder, name)
        g, tree = d2r_mesh.load_model(common.D2R / donor_dir / "skeleton" / ("%s.skeleton" % m["donor"]))
        set_bind(tree["Skeletons"][0]["Bones"], worlds)
        d2r_mesh.write_model(g, tree, out / sk_rel)
        unit_path = out / common.UNIT_JSON
        unit = json.loads(unit_path.read_text(encoding="utf-8"))
        for e in unit["entities"]:
            for c in e["components"]:
                if c["type"] == "SkeletonDefinitionComponent":
                    c["filename"] = "data/" + sk_rel
        dep = unit["dependencies"]
        dep["skeletons"] = [{"path": "data/" + sk_rel}]
        unit_path.write_text(json.dumps(unit, separators=(",", ":")), encoding="utf-8")
        print("skeleton: %d bones moved -> %s" % (len(moved), sk_rel))
    own, limb = set(), set()       # secondary chains (tails, wings) and the limbs that must not drag them
    cls_path = Path(m.get("_source") or ".").parent / "rig" / "classification.json"
    if m.get("secondary", {}).get("chains") and cls_path.is_file():
        idx = {n: i for i, n in enumerate(names)}
        sec = set(m["secondary"]["chains"])
        for c in json.loads(cls_path.read_text(encoding="utf-8"))["chains"]:
            key = "%s_%s" % (c["role"], c["side"]) if c.get("side") else c["role"]
            dst = own if (key in sec or c["role"] in sec) else limb if c["role"] in ("leg", "arm") else None
            if dst is not None:
                dst.update(idx[b] for b in c["bones"] if b in idx)
        limb -= own
    full = d2r_mesh.load_model(common.D2R / "hd/character/enemy" / m["donor"] / "skeleton" / (m["donor"] + ".skeleton"))[1]
    full = full["Skeletons"][0]["Bones"]
    for k in range(5):
        lod = np.load(exp / ("lod%d.npz" % k))
        path = out / folder / ("torso_lod%d.model" % k)
        g, tree = d2r_mesh.load_model(path)
        lod = dict(lod)
        if own:
            lod, n_cut, n_iso = split_secondary(lod, own, limb)
            print("lod %d: secondary chains cut from the limbs: %d vertices copied, %d reweighted" % (k, n_cut, n_iso))
        I, Wt = lod["bone_idx"].copy(), lod["weights"]
        used = sorted(set(I[Wt > 0].ravel().tolist()))
        added = add_bones(tree["Skeletons"][0]["Bones"], full, [names[b] for b in used])
        if added:
            print("lod %d: %d skinned bones added to the model skeleton (%s ...)" % (k, len(added), ", ".join(added[:4])))
        if moved:
            set_bind(tree["Skeletons"][0]["Bones"], worlds)
        have = {b["Name"] for b in tree["Skeletons"][0]["Bones"]}
        sub = {}
        for b in used:      # a bone this LOD's skeleton lacks: its nearest ancestor that it has
            j = b
            while names[j] not in have:
                j = parent[j]
                if j < 0:
                    raise SystemExit("lod %d: no ancestor of %s in the model skeleton" % (k, names[b]))
            sub[b] = j
        binding = sorted(set(sub.values()))
        pos_in = {b: i for i, b in enumerate(binding)}
        I2 = np.vectorize(lambda b: pos_in.get(sub.get(b, binding[0]), 0))(I)
        body = body_mesh(tree, m.get("body_material"))
        d2r_mesh.replace_with_mesh(tree, body, lod["pos"], lod["nrm"], lod["uv"], lod["tris"], bone_idx=I2, weights=Wt,
                                   bones=[names[b] for b in binding])
        if len(sets) > 1:
            split_sets(next(me for me in tree["Meshes"] if me["Name"] == body), lod["mat"], len(sets), folder, name, tree)
        bad = unlisted(tree)
        if bad:
            raise SystemExit("lod %d: groups the game would not draw: %s" % (k, bad))
        size = d2r_mesh.write_model(g, tree, path)
        report["lods"].append({"lod": k, "vertices": len(lod["pos"]), "triangles": len(lod["tris"]),
                               "bindings": len(binding), "bytes": size})
        print("lod %d: %d vertices, %d triangles, %d bones" % (k, len(lod["pos"]), len(lod["tris"]), len(binding)))

    # maps: what the donor's material uses, from the master's images (flat where the master has none), per texture set
    size = int(m.get("atlas", 2048))
    for i, st in enumerate(sets):
        write_set(out / folder, set_stem(name, i), exp, st["maps"], size, float(m.get("specular", 1.0)), base.get("maps", []),
                  report.setdefault("sets", []))
    if len(sets) > 1:       # the unit loads every set's textures
        unit_path = out / common.UNIT_JSON
        unit = json.loads(unit_path.read_text(encoding="utf-8"))
        have = {t["path"] for t in unit["dependencies"]["textures"]}
        unit["dependencies"]["textures"] += [{"path": "data/%s/%s_%s.texture" % (folder, set_stem(name, i), KINDS[u])}
                                             for i in range(1, len(sets)) for u in base.get("maps", [])
                                             if "data/%s/%s_%s.texture" % (folder, set_stem(name, i), KINDS[u]) not in have]
        unit_path.write_text(json.dumps(unit, separators=(",", ":")), encoding="utf-8")
    report["maps"] = report["sets"][0]["maps"]
    # clips: every slot of the donor's file
    from assetkit.monster3d.s5_death import ClipWriter
    anim = out / folder / "animation" / "combined.animations"
    g = dm.Gr2File.read(anim.read_bytes())
    tree = dm.parse_tree(g)
    cw = ClipWriter(tree)
    from assetkit.monster3d.clips import hd_modes, reserved_slots
    rest = [worlds[n][:3, 3] for n in names]
    length = {mm["clip"]: mode_length(mm) for mm in hd_modes(m).values()}
    if "hd_walk" in m:
        length.update(dict.fromkeys(("walk", "walk2"), m["modes"]["WL"]["hd_length"]))
    aliases = m.get("aliases", {})
    clips = {p.stem[5:]: p for p in exp.glob("clip_*.npz")}
    if "neutral" not in clips:
        raise SystemExit("the master has no 'neutral' action")
    idx = {n: i for i, n in enumerate(names)}
    fix = {n: F for n in names if n in donor and (F := clip_scale_fix(donor[n], worlds[n])) is not None}
    # a mode clip the donor's file has no slot for (skeleton1 has no "cast"): carried in a spare slot, its state bound to it
    slots = [an["Name"] for an in tree["Animations"]]
    spare = [s for s in slots if s not in reserved_slots(m)]
    spare.sort(key=lambda s: not s.startswith("skill"))
    host = {}
    for clip in sorted({mm["clip"] for mm in hd_modes(m).values()} - set(slots)):
        if not spare:
            raise SystemExit("hd: the donor's animations have no slot for %s and no spare one" % clip)
        host[spare.pop(0)] = clip
    for an in tree["Animations"]:
        slot = an["Name"]
        src = host.get(slot) or (slot if slot in clips else aliases.get(slot))
        held = src not in clips
        c = np.load(clips["neutral" if held else src])
        L = length.get(slot) or length.get(src) or float(an["Duration"])
        ts, Q, P = (c["times"][:1], c["quat"][:1], c["pos"][:1]) if held else (c["times"] * L, c["quat"], c["pos"])
        P, moved = root_to_children(Q, P, parent, rest)
        for tg in an["TrackGroups"]:
            for tr in tg["TransformTracks"]:
                i = idx.get(tr["Name"])
                write_track(cw, tr, None if i is None else (Q[:, i], P[:, i], ts), fix.get(tr["Name"]))
        an["Duration"] = float(L)
        report["clips"][slot] = {"from": "neutral (held)" if held else src, "length": round(L, 4), "samples": len(ts)}
        for r, (mv, kids) in moved.items():
            report["clips"][slot].setdefault("root_moved", {})[names[r]] = round(mv, 4)
            print("hd: clip %s: %s's translation (up to %.3f) moved onto its %d children (E1: the game ignores it)%s"
                  % (slot, names[r], mv, kids, "" if kids else ": NONE, the move is lost"), flush=True)
    d2r_mesh.write_model(g, tree, anim)

    # state machine: a mode's state plays its clip only (the donor's walk picks between walk and walk2)
    sm_path = out / folder / ("%s_state_machine.json" % name)
    sm = json.loads(sm_path.read_text(encoding="utf-8"))
    bind_states(sm, m.get("legacy", {}).get("wclass", "hth"), m["modes"], host, m.get("skills"))
    sm_path.write_text(json.dumps(sm, indent=1), encoding="utf-8")

    # unit scale: the torso entity carries the master's d2r_scale
    unit_path = out / common.UNIT_JSON
    unit = json.loads(unit_path.read_text(encoding="utf-8"))
    s = float(info.get("scale", 1.0))
    torso = next(e for e in unit["entities"] if e["name"] == "entity_torso")
    torso["components"] = [c for c in torso["components"] if c["type"] != "TransformDefinitionComponent"]
    if abs(s - 1.0) > 1e-6:
        torso["components"].append({"type": "TransformDefinitionComponent", "name": "entity_torso_TransformDefinition",
                                    "position": {"x": 0.0, "y": 0.0, "z": 0.0},
                                    "orientation": {"x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0},
                                    "scale": {"x": s, "y": s, "z": s}, "inheritOnlyPosition": False})
    from assetkit.monster3d.vfx_wiring import wire_events
    if "hd_walk" in m:
        wl = m["modes"]["WL"]
        classic = int(wl["frames"]) * 256 / (25 * int(wl["speed"]))
        report["hd_walk"] = hd_walk.configure_walk(unit, m["hd_walk"], classic)
    if m.get("vfx"):
        source = common.D2R / "hd/character/enemy" / m["donor"] / "animation/combined.timelines"
        timeline = json.loads(source.read_text(encoding="utf-8-sig")) if source.exists() else {
            "type": "AnimationTimelines", "name": "AnimationTimelines", "timelines": {},
            "dependencies": {k: [] for k in unit["dependencies"]}}
        lengths = {an["Name"]: an["Duration"] for an in tree["Animations"]}
        wire_events(unit, timeline, m["vfx"], lengths, names, host)
        report["vfx_slots"] = host
        anim.with_suffix(".timelines").write_text(json.dumps(timeline, indent=1), encoding="utf-8")
    unit_path.write_text(json.dumps(unit, separators=(",", ":")), encoding="utf-8")
    report["scale"] = s
    lods = [np.load(exp / ("lod%d.npz" % k)) for k in range(5)]
    report["bounds"] = [(lods[0]["pos"].min(0) * s).tolist(), (lods[0]["pos"].max(0) * s).tolist()]
    (stage / "author.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print("hd: unit %s, clips %s" % (common.UNIT, ", ".join("%s<-%s" % (k, v["from"]) for k, v in report["clips"].items())))


def cmd_index(a):
    """Add (or replace) the unit's model in a model_lod_desc.bin: its own records, read from the stage's LOD files."""
    from assetkit.formats import d2r_mesh, model_lod_desc
    common.need_monster()
    stage, table = Path(a[0]), Path(a[1])
    folder = stage / "overlay" / common.FOLDER
    lods = []
    for k in range(5):
        _g, tree = d2r_mesh.load_model(folder / ("torso_lod%d.model" % k))
        meshes = []
        for me in tree["Meshes"]:
            ed = me["ExtendedData"].obj
            meshes.append({"bounds": (tuple(ed["bbMin"]), tuple(ed["bbMax"])), "layer": 1,
                           "bones": len(me["BoneBindings"]), "format": 0x04})
        lods.append({"flipbook": 0, "meshes": meshes})
    lo = np.min([mm["bounds"][0] for l in lods for mm in l["meshes"]], 0)
    hi = np.max([mm["bounds"][1] for l in lods for mm in l["meshes"]], 0)
    path = "data/%s/torso.model" % common.FOLDER
    data = model_lod_desc.add_own(table.read_bytes(), {path: {"bounds": (tuple(lo), tuple(hi)), "model_type": 256, "lods": lods}})
    table.write_bytes(data)
    print("index: %s (%d LODs) in %s" % (path, len(lods), table))


# --- legacy ----------------------------------------------------------------------------------------------------------

def palette(name: str) -> np.ndarray:
    """256 RGB rows of data/global/palette/<name>/pal.dat (stored B, G, R)."""
    p = common.D2R / "global" / "palette" / name / "pal.dat"
    if not p.is_file():
        from assetkit.view import casc
        p = casc.from_site().find("data/global/palette/%s/pal.dat" % name)
        if p is None:
            raise SystemExit("no palette %s" % name)
    return np.frombuffer(Path(p).read_bytes()[:768], np.uint8).reshape(256, 3)[:, ::-1].copy()


def quantise(rgba: np.ndarray, pal: np.ndarray, alpha: float) -> np.ndarray:
    """(h, w, 4) uint8 -> palette indices 1..224 by CIELAB distance; 0 where alpha < `alpha`."""
    from skimage.color import rgb2lab
    lab_pal = rgb2lab(pal[1:PALETTE_LAST + 1][None].astype(float) / 255)[0]
    a = rgba[..., 3].astype(float) / 255
    rgb = rgba[..., :3].astype(float) / 255 / np.maximum(a, 1e-6)[..., None]      # un-premultiply the edge
    on = a >= alpha
    out = np.zeros(rgba.shape[:2], np.uint8)
    if on.any():
        lab = rgb2lab(np.clip(rgb[on], 0, 1)[None])[0]
        d = ((lab[:, None, :] - lab_pal[None]) ** 2).sum(2)
        out[on] = 1 + d.argmin(1)
    return out


def cmd_legacy(a):
    from PIL import Image
    from assetkit.formats import cof, dcc
    m = common.need_monster()
    L = m.get("legacy", {})
    rdir, data = Path(a[0]), Path(a[1])
    only = set(a[3].split(",")) if a[2:3] == ["--only"] else set()
    info = json.loads((rdir / "render.json").read_text())
    token, comp, style, wc = m["token"], L.get("comp", "tr"), L.get("style", "lit"), L.get("wclass", "hth")
    pal = palette(L.get("palette", "act1"))
    ss, (ax, ay) = int(info["ss"]), info["anchor"]
    mdir = data / "global" / "monsters" / token
    (mdir / comp).mkdir(parents=True, exist_ok=True)
    (mdir / "cof").mkdir(parents=True, exist_ok=True)
    report = {}
    for mode, mm in m["modes"].items():
        if only and mode not in only:
            continue
        if mode not in info["modes"]:
            raise SystemExit("mode %s was not rendered" % mode)
        nf, dirs = int(mm["frames"]), int(L.get("dirs", 8))
        frames_by_dir, box = [], [10 ** 6, -10 ** 6, 10 ** 6, -10 ** 6]
        for d in range(dirs):
            frames = []
            for f in range(nf):
                im = Image.open(rdir / mode / ("d%d_f%02d.png" % (d, f))).convert("RGBA")
                arr = np.asarray(im).astype(np.float32)
                arr[..., :3] *= arr[..., 3:] / 255                  # premultiplied, so the box filter keeps edges clean
                small = arr.reshape(arr.shape[0] // ss, ss, arr.shape[1] // ss, ss, 4).mean((1, 3))
                idx = quantise(np.clip(small, 0, 255).astype(np.uint8), pal, float(L.get("alpha", 0.5)))
                ys, xs = np.nonzero(idx)
                if len(xs) == 0:
                    ys, xs = np.array([ay]), np.array([ax])
                x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
                crop = idx[y0:y1, x0:x1]
                frames.append((int(x0 - ax), int(y0 - ay), int(x1 - x0), int(y1 - y0), crop.tobytes()))
                box = [min(box[0], x0 - ax), max(box[1], x1 - ax), min(box[2], y0 - ay), max(box[3], y1 - ay)]
            frames_by_dir.append(frames)
        stats = {}
        blob = dcc.encode(frames_by_dir, pal.tolist(), stats)
        (mdir / comp / ("%s%s%s%s%s.dcc" % (token, comp, style, mode.lower(), wc))).write_bytes(blob)
        events = {int(k): int(v) for k, v in mm.get("events", {}).items()}
        c = cof.write_cof(nf, dirs, int(mm["speed"]), tuple(int(v) for v in box), [(comp, wc)], events)
        (mdir / "cof" / ("%s%s%s.cof" % (token, mode.lower(), wc))).write_bytes(c)
        report[mode] = {"frames": nf, "dirs": dirs, "box": [int(v) for v in box], "dcc_bytes": len(blob),
                        "cells_reduced": stats.get("reduced", 0)}
        print("legacy %s: %d x %d frames, box %s, %d bytes, %d cells reduced" % (
            mode, dirs, nf, report[mode]["box"], len(blob), stats.get("reduced", 0)), flush=True)
    (mdir / "cof" / "palshift.dat").write_bytes(bytes(range(256)) * 8)
    (data / ("legacy_%s.json" % common.NAME)).write_text(json.dumps(report, indent=1))


# --- check -----------------------------------------------------------------------------------------------------------

def cmd_check(a):
    """The HD clips and the classic files agree: length = frames / fps, events, directions."""
    from assetkit.formats import d2r_model as dm, dcc
    from assetkit.view import classic
    m = hd_walk.with_duration(common.need_monster())
    L = m.get("legacy", {})
    stage, data = Path(a[0]), Path(a[1])
    rep = stage / "author.json"
    if m.get("vfx") and not rep.is_file():
        raise SystemExit(f"check: missing {rep} for VFX slot mapping. Run author hd first.")
    report = json.loads(rep.read_text(encoding="utf-8")) if rep.is_file() else {}
    tree = dm.parse_tree(dm.Gr2File.read((stage / "overlay" / common.FOLDER / "animation" / "combined.animations").read_bytes()))
    dur = {an["Name"]: float(an["Duration"]) for an in tree["Animations"]}
    for slot, v in report.get("clips", {}).items():  # a clip carried in a spare slot has that slot's length
        dur.setdefault(v["from"], dur.get(slot, -1))
    token, comp, style, wc = m["token"], L.get("comp", "tr"), L.get("style", "lit"), L.get("wclass", "hth")
    bad = []
    for mode, mm in m["modes"].items():
        mdir = data / "global" / "monsters" / token
        c = classic.read_cof((mdir / "cof" / ("%s%s%s.cof" % (token, mode.lower(), wc))).read_bytes())
        d = dcc.decode((mdir / comp / ("%s%s%s%s%s.dcc" % (token, comp, style, mode.lower(), wc))).read_bytes())
        want = {int(k): int(v) for k, v in mm.get("events", {}).items()}
        got = {i: e for i, e in enumerate(c.events) if e}
        checks = {"cof frames": c.frames == int(mm["frames"]), "cof speed": c.speed == int(mm["speed"]),
                  "events": got == want, "dcc dirs": len(d) == c.dirs, "dcc frames": all(len(x[4]) == c.frames for x in d),
                  "hd length": abs(dur.get(mm["clip"], -1) - mode_length(mm)) < 1e-3}
        bad += ["%s: %s" % (mode, k) for k, ok in checks.items() if not ok]
        print(mode, " ".join("%s=%s" % (k, "ok" if ok else "BAD") for k, ok in checks.items()))
    if m.get("vfx") or "hd_walk" in m:
        unit = json.loads((stage / "overlay" / common.UNIT_JSON).read_text(encoding="utf-8"))
    if m.get("vfx"):
        from assetkit.monster3d.vfx_wiring import check_events
        path = stage / "overlay" / common.FOLDER / "animation/combined.timelines"
        host = report.get("vfx_slots", {})
        check_events(unit, json.loads(path.read_text(encoding="utf-8")), m["vfx"], dur, host)
    if "hd_walk" in m:
        hd_walk.configure_walk(unit, m["hd_walk"], None, check=True)
        for slot in ("walk", "walk2"):
            if slot in dur and abs(dur[slot] - m["modes"]["WL"]["hd_length"]) >= 1e-3:
                bad.append(slot + ": hd length")
    have = set(dur)
    from modkit.hd import unresolved_bindings
    for f in (stage / "overlay" / common.FOLDER).glob("*_state_machine.json"):    # every skill state plays a clip
        sm = json.loads(f.read_text(encoding="utf-8-sig"))
        bad += ["%s: state %s binds undeclared animation '%s'" % (f.name, s, n) for s, n in unresolved_bindings(sm)]
        for st in sm["states"]:
            if str(st["skillIndex"]) in m.get("skills", {}):
                got = [c for cs in (st.get("animationBindings") or {}).values() for c in cs]
                if not got or [c for c in got if c not in have]:
                    bad.append("skill %s state %s: binds %s (clips: %s)" % (st["skillIndex"], st["_name"], got, "missing" if got else "none"))
    for f in sorted((stage / "overlay" / common.FOLDER).glob("*.model")):    # every group drawable in game
        for mesh, matn, what in unlisted(dm.parse_tree(dm.Gr2File.read(f.read_bytes()))):
            bad.append("%s %s: %s: %s" % (f.name, mesh, matn, what))
    if bad:
        raise SystemExit("check failed: " + ", ".join(bad))
    print("check: all modes agree")


# classic direction (0 SW, 1 NW, 2 NE, 3 SE, 4 S, 5 W, 6 N, 7 E) -> assetkit.view facing key (0 = screen bottom, clockwise)
VIEW_KEY = {0: 1, 1: 3, 2: 5, 3: 7, 4: 0, 5: 2, 6: 4, 7: 6}


SHEET_TILE, SHEET_LABEL, SHEET_LEGACY_BG = 180, 24, 60   # `sheet` layout (assetkit.monster3d.qa reads the sheet back): tile px, label strip px, Legacy grey


def cmd_sheet(a):
    """HD (assetkit.view) over Legacy (the DCC as built) for each mode at one frame, the 8 directions in classic order."""
    import subprocess
    import tempfile
    from PIL import Image, ImageDraw
    from assetkit.formats import dcc
    m = hd_walk.with_duration(common.need_monster())
    L = m.get("legacy", {})
    stage, data, out = Path(a[0]), Path(a[1]), Path(a[2])
    modes = [x for x in (a[a.index("--modes") + 1].split(",") if "--modes" in a else m["modes"])]
    pal = palette(L.get("palette", "act1"))
    token, comp, style, wc = m["token"], L.get("comp", "tr"), L.get("style", "lit"), L.get("wclass", "hth")
    T = SHEET_TILE
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for mode in modes:
            mm = m["modes"][mode]
            nf = int(mm["frames"])
            ev = sorted(int(k) for k in mm.get("events", {}))
            f = ev[0] if ev else nf // 2
            vdir = Path(tmp) / mode
            cmd = [sys.executable, "-m", "assetkit.view", "render", "data/%s" % common.UNIT_JSON, "--root", str(stage / "overlay"),
                   "--facings", "8", "--clip", mm["clip"], "--time", "%.4f" % (mode_length(mm) * f / nf), "--out", str(vdir)]
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
            d = dcc.decode((data / "global/monsters" / token / comp / ("%s%s%s%s%s.dcc" % (token, comp, style, mode.lower(), wc))).read_bytes())
            hd_row, lg_row = [], []
            for k in range(8):
                hd = Image.open(sorted(vdir.glob("*_k%d.png" % VIEW_KEY[k]))[0]).convert("RGB")
                hd.thumbnail((T, T))
                t = Image.new("RGB", (T, T), (40, 40, 40))
                t.paste(hd, ((T - hd.width) // 2, (T - hd.height) // 2))
                ImageDraw.Draw(t).text((3, 3), "HD %s f%d d%d" % (mode, f, k), fill=(255, 255, 0))
                hd_row.append(np.asarray(t))
                x, y, w, h, px = d[k][4][min(f, len(d[k][4]) - 1)]
                im = np.full((T, T, 3), SHEET_LEGACY_BG, np.uint8)
                a_ = np.frombuffer(px, np.uint8).reshape(h, w)
                ox, oy = T // 2 + x, int(T * 0.85) + y
                ys, xs = np.nonzero(a_)
                ok = (ys + oy >= 0) & (ys + oy < T) & (xs + ox >= 0) & (xs + ox < T)
                im[ys[ok] + oy, xs[ok] + ox] = pal[a_[ys[ok], xs[ok]]]
                t = Image.fromarray(im)
                ImageDraw.Draw(t).text((3, 3), "Legacy %s f%d d%d" % (mode, f, k), fill=(255, 255, 0))
                lg_row.append(np.asarray(t))
            rows += [np.hstack(hd_row), np.hstack(lg_row)]
    Image.fromarray(np.vstack(rows)).save(out)
    print("sheet:", out)


def _sha(path: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _toolkit_commit() -> dict:
    import subprocess
    root = Path(__file__).resolve().parents[2]
    try:
        head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, check=True)
        dirty = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--", "assetkit"], capture_output=True,
                               text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return {"commit": None, "dirty": None}
    return {"commit": head.stdout.strip(), "dirty": bool(dirty.stdout.strip())}


def cmd_manifest(a):
    """The build's provenance: inputs and tools by hash, every output file by path, size and hash."""
    if len(a) != 5:
        raise SystemExit(__doc__)
    common.need_monster()
    master, exp, stage, data, out = (Path(p) for p in a)
    for d in (stage / "overlay", data):
        if not d.is_dir():
            raise SystemExit("manifest: no folder %s" % d)
    monster = Path(common.MONSTER_FILE) if common.MONSTER_FILE else None
    export = json.loads((exp / "export.json").read_text(encoding="utf-8"))
    files = []
    for label, root in (("overlay", stage / "overlay"), ("data", data)):
        for f in sorted(p for p in root.rglob("*") if p.is_file() and p.resolve() != out.resolve()):
            files.append({"path": f.relative_to(root).as_posix(), "root": label,
                          "bytes": f.stat().st_size, "sha256": _sha(f)})
    man = {"monster": common.NAME, "unit": common.UNIT, "token": common.TOKEN, "donor": common.MONSTER["donor"],
           "toolkit": _toolkit_commit(), "blender": export.get("blender"),
           "inputs": {"monster.json": _sha(monster) if monster else None, "master.blend": _sha(master),
                      "export.json": _sha(exp / "export.json")},
           "outputs": files}
    prov = master.parent / "image3d" / "provenance.json"     # written by the image3d phase: mesh adapter and licence
    if prov.is_file():
        man["mesh_generation"] = json.loads(prov.read_text(encoding="utf-8"))
    game = master.parent / "game"                           # testing/monster_check.py: a crop per mode, HD and Legacy
    if (game / "check.json").is_file():
        check = json.loads((game / "check.json").read_text(encoding="utf-8"))
        passes = [k for k in ("hd", "legacy") if k in check]
        crops = []
        for k in passes:                                     # only this report's crops, each hash checked
            for mode, c in check[k]["captured"].items():
                f = game / k / c["crop"]
                crops.append({"path": "%s/%s" % (k, c["crop"]), "mode": mode,
                              "sha256": _sha(f) if f.is_file() else None,
                              "matches_check": f.is_file() and _sha(f) == c.get("sha256")})
        man["game_check"] = {"check.json": _sha(game / "check.json"),
                             "missing": {k: check[k]["missing"] for k in passes}, "crops": crops}
    out.write_text(json.dumps(man, indent=1), encoding="utf-8")
    print("manifest: %d files, toolkit %s%s" % (len(files), (man["toolkit"]["commit"] or "?")[:10],
                                                  " (dirty)" if man["toolkit"]["dirty"] else ""))


def main():
    a = sys.argv[1:]
    if a[:1] in (["run"], ["approve"], ["preview-export"]):
        from assetkit.monster3d import run
        return run.main(a)
    cmds = {"rig": cmd_rig, "hd": cmd_hd, "index": cmd_index, "legacy": cmd_legacy, "check": cmd_check, "sheet": cmd_sheet,
            "manifest": cmd_manifest}
    if not a or a[0] not in cmds:
        raise SystemExit(__doc__)
    cmds[a[0]](a[1:])


if __name__ == "__main__":
    main()
