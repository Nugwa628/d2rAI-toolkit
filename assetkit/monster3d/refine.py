"""The `refine` phase of the monster-author runner: the generated body and its re-generated parts -> one closed, single-island,
in-budget mesh with UVs (<work>/refine/body.npz), with no hand step. numpy, Pillow and scipy are imported inside run(), so the
runner imports this without them.

<work>/refine.json (paths relative to the work folder, the image3d outputs and the reference views):
  body        body .glb (plain glb, see meshmath.read_glb)
  height      body height in the unit's Blender units
  tris        triangle budget: an int, or a donor's exported lod0 npz (its `tris` count)
  forward, offset, voxel, symmetric, neck, min_floor   as blender/mesh_bl.py
  rig         optional donor rig.json (`author rig`): the neck origin and axis come from the donor's neck/head chain measured on
              the body (meshmath.neck_region); without it the upright find_neck is used. A part with a limb `chain` needs one:
              default rig/rig.json, made with `author rig` from <work>/monster.json when it is missing (as the rig phase does)
  views       {"front": image, "side": image}: the reference views (silhouette from alpha or the flat background)
  parts       [{"glb": part.glb, "crop": the part's RGBA crop (`gen crop`), "box": [x0, y0, x1, y1] the crop box in the side
              view, "chain": optional donor chain id the part ends (`arm_R` for a hand, `leg_L` for a foot), default the head
              on the neck, "region": optional graft region overrides}]
              A limb part is grafted at its chain's end joint (the donor's hand/wrist/foot/ankle bone, by its fraction along
              the chain measured on the body) and sized and centred in x on the front silhouette there, leaving out the pixels
              nearer another chain (a thigh the hand touches). The body and every part must be closed (no open edges): an
              open one is refused before Blender runs.
  max_stretch largest over smallest axis scale a placed part may have (default place.MAX_STRETCH): a generated part whose
              proportions differ from its crop's fails the gate instead of being stretched to fit
  blender_timeout  seconds the Blender graft may take (default BLENDER_TIMEOUT)
  joints      optional {chain id: [[x, y, z], ...]}: joint points root to tip in the mesh frame (as landmarks images show
              it) for chains the fit gets wrong; used as given here and by the rig phase (rigfit.measure_landmarks)
  props       optional [{"chain": "arm_R", "box": [[x0, y0, z0], [x1, y1, z1]]}]: a held prop (a sword) whose vertices
              follow that chain's hand bone alone. For surface proximity use {"mode": "bvh", "mesh": "prop.glb",
              "bone": "hand", "max_distance": 0.01}. See bvh_props for guards and bind-space transforms.

Writes <work>/mesh.npz (verts, faces: what the rig and qa phases read), refine/body.npz (verts, faces, uv),
refine/body_high.npz (the generated surface with the game mesh's cuts and grafted parts, before remesh and decimate: the texture phase bakes normals and AO from it), refine/part_<i>.npz (placed parts) and refine/report.json (placements and gate); all deleted first, so a failed run leaves none.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

OUT = "refine"
BL = Path(__file__).with_name("blender") / "mesh_bl.py"


END_WORDS = {"hand", "wrist", "foot", "ankle", "paw", "hoof"}      # the bone a limb part is grafted at
BLENDER_TIMEOUT = 1800   # default refine.json `blender_timeout` (s): the pilot grafts took 8 (a hand) and 9 (a head) minutes


def _spec(w) -> dict:
    f = w.dir / "refine.json"
    if not f.is_file():
        raise ValueError("no refine.json in %s: write it (format in assetkit/monster3d/refine.py)" % w.dir)
    return json.loads(f.read_text(encoding="utf-8"))


def _end_fraction(rig, c, chain) -> float:
    """The fraction along the donor chain (root -> tip) of its first hand/wrist/foot/ankle bone."""
    import numpy as np
    from assetkit.monster3d import rigfit
    i = next((k for k, ch in enumerate(c["chains"]) if ch["id"] == chain), None)
    if i is None:
        raise ValueError("refine.json part chain %r: the donor has no such chain (%s)"
                         % (chain, ", ".join(ch["id"] for ch in c["chains"])))
    end = next((n for n in c["chains"][i]["bones"] if set(rigfit.words(n)) & END_WORDS), None)
    if end is None:
        raise ValueError("refine.json part chain %r: no %s bone in it" % (chain, "/".join(sorted(END_WORDS))))
    bones, P = rig["bones"], rigfit.positions(rig)
    idx = {b["name"]: k for k, b in enumerate(bones)}
    mem = [idx[n] for n in c["chains"][i]["bones"]]           # the tip as rigfit's donor frame: farthest member or its extra
    ext = [k for k, b in enumerate(bones) if b["parent"] in mem and c["bones"][b["name"]]["chain"] is None]
    root = P[idx[c["chains"][i]["root"]]]
    tip = P[mem + ext][np.argmax(np.linalg.norm(P[mem + ext] - root, axis=1))]
    return float((P[idx[end]] - root) @ (tip - root) / ((tip - root) @ (tip - root)))


def _rig_file(s) -> str | None:
    """The donor rig.json refine reads: the spec's `rig`, else rig/rig.json when a part names a limb chain."""
    return s.get("rig") or ("rig/rig.json" if any(p.get("chain") for p in s.get("parts", [])) else None)


def _own_front(fm, front, lm, chain):
    """The front mask without the pixels nearer (in x, z) to another measured chain than to `chain`: a thigh or the trunk a
    hand touches in the front view does not widen it."""
    import numpy as np
    from assetkit.monster3d import meshmath as mm
    ys, xs = np.nonzero(fm)
    x, z = front.world(xs, ys)
    own = mm.nearest_chain(np.stack([x, z], 1), lm, (0, 2)) == chain
    m = np.zeros_like(fm)
    m[ys[own], xs[own]] = True
    return m


def _blender_timeout(s) -> float:
    return float(s.get("blender_timeout", BLENDER_TIMEOUT))


def _files(w, s) -> list:
    rig = _rig_file(s)
    names = [s["body"], *(s.get("views") or {}).values(), *([rig] if rig else []),
             *([s["tris"]] if isinstance(s["tris"], str) else [])]
    for p in s.get("parts", []):
        names += [p["glb"], p["crop"]]
    names.extend(q["mesh"] for q in s.get("props", []) if q.get("mesh"))
    return [w.dir / n for n in names]


def inputs(w) -> list:
    return [w.dir / "refine.json", *_files(w, _spec(w))]


def run(w) -> list:
    import numpy as np
    from PIL import Image
    from assetkit.monster3d import common, meshmath as mm, place, rigfit
    s, out = _spec(w), w.dir / OUT
    out.mkdir(exist_ok=True)
    for f in (w.dir / "mesh.npz", out / "body.npz", out / "body_high.npz", out / "report.json", *out.glob("part_*.npz")):   # nothing stale for the gates
        f.unlink(missing_ok=True)
    H, off, fwd = float(s["height"]), s.get("offset", (0, 0)), s.get("forward", "+z")
    meshes = {"body": mm.read_glb(w.dir / s["body"])}
    for i, p in enumerate(s.get("parts", [])):
        meshes["part %d (%s)" % (i, p["glb"])] = mm.read_glb(w.dir / p["glb"])
    for name, (v, f) in meshes.items():               # a cut of an open mesh can hang Blender: refuse it before any work
        if n := mm.open_edges(v, f):
            raise ValueError("%s has %d open edges: re-generate it or close it" % (name, n))
    body = mm.normalise(meshes["body"][0], H, fwd, off)
    parts, reports = [], []
    region = lm = None
    if rig_f := _rig_file(s):
        if not (w.dir / rig_f).is_file():             # a fresh work folder: the donor rig from monster.json, as the rig phase
            from assetkit.monster3d import phases
            (w.dir / rig_f).parent.mkdir(parents=True, exist_ok=True)
            phases._author(w, "rig", w.dir / rig_f)
        rig = json.loads((w.dir / rig_f).read_text(encoding="utf-8"))
        c = rigfit.classify(rig)
        lm = rigfit.measure_landmarks(body, rig, c, (), s.get("joints"), s.get("props", ()), prop_dir=w.dir)
        region = mm.neck_region(lm, body)
    if s.get("parts"):
        vw = s["views"]
        fm, sm = place.ref_mask(w.dir / vw["front"]), place.ref_mask(w.dir / vw["side"])
        front, side = place.View.from_mask(fm, H, off[0]), place.side_sign(sm, H, body, off[1])
    for i, p in enumerate(s.get("parts", [])):
        v, f = meshes["part %d (%s)" % (i, p["glb"])]
        v = np.stack([v[:, 0], -v[:, 2], v[:, 1]], 1)                       # glTF y up -> Blender z up
        crop = np.asarray(Image.open(w.dir / p["crop"]).convert("RGBA"))[..., 3] > 128
        reg, pm, at_x = region, fm, None
        if p.get("chain") and not p["chain"].startswith("axial"):
            reg = mm.limb_region(lm, body, p["chain"], _end_fraction(rig, c, p["chain"]))
            pm, at_x = _own_front(fm, front, lm, p["chain"]), reg["origin"][0]
        pv, rep = place.place_part(v, crop, p["box"][:2], side, front, pm, at_x)
        np.savez(out / ("part_%d.npz" % i), verts=pv.astype(np.float32), faces=f)
        parts.append({"file": str(out / ("part_%d.npz" % i)), "region": {**(reg or {}), **p.get("region", {})}})
        reports.append(rep)
    tris = s["tris"]
    bl = {k: s[k] for k in ("height", "forward", "offset", "voxel", "symmetric", "neck", "min_floor") if k in s}
    bl.update(body=str((w.dir / s["body"]).resolve()), parts=parts,
              tris=str((w.dir / tris).resolve()) if isinstance(tris, str) else int(tris))
    (out / "blender_spec.json").write_text(json.dumps(bl, indent=1), encoding="utf-8")
    try:
        r = subprocess.run([str(common.BLENDER), "-b", "--factory-startup", "-noaudio", "--python", str(BL), "--", "refine",
                            str(out / "blender_spec.json"), str(out / "body.npz")], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env=common.child_env(), timeout=_blender_timeout(s))
    except subprocess.TimeoutExpired as e:
        raise RuntimeError("refine: Blender did not finish in %.0f s (refine.json `blender_timeout`)" % e.timeout) from e
    line = next((ln for ln in r.stdout.splitlines() if ln.startswith("GATE ")), None)
    if line is None:
        raise RuntimeError("refine: Blender failed (exit %d):\n%s" % (r.returncode, (r.stderr or r.stdout)[-1500:]))
    (out / "report.json").write_text(json.dumps({"gate": json.loads(line[5:]), "parts": reports}, indent=1), encoding="utf-8")
    z = np.load(out / "body.npz")                  # the file the rig and qa phases read: <work>/mesh.npz (verts, faces)
    np.savez(w.dir / "mesh.npz", verts=z["verts"], faces=z["faces"])
    return [OUT + "/body.npz", OUT + "/report.json", "mesh.npz"]


def gate(w) -> str | None:
    """None when every part matched its crop within `max_stretch` and the mesh gate passes (recomputed from body.npz), else one
    report line."""
    import numpy as np
    from assetkit.monster3d import meshmath as mm, place
    f = w.dir / OUT / "report.json"
    if not f.is_file() or not (w.dir / OUT / "body.npz").is_file():
        return "no %s/report.json or body.npz: the refine run did not finish" % OUT
    rep = json.loads(f.read_text(encoding="utf-8"))
    top = float(_spec(w).get("max_stretch", place.MAX_STRETCH))
    bad = ["part %d: silhouette overlap with its crop %.2f (turn %d)" % (i, p["iou"], p["turn"])
           for i, p in enumerate(rep["parts"]) if not p["ok"]]
    bad += ["part %d: stretched %.2fx (x %.3g, y %.3g, z %.3g), over max_stretch %.2f: its proportions differ from its crop's"
            % (i, p["stretch"], p["scale_x"], p["scale_y"], p["scale_z"], top)
            for i, p in enumerate(rep["parts"]) if p.get("stretch", 1.0) > top]
    z = np.load(w.dir / OUT / "body.npz")
    g = rep["gate"]
    g = mm.gate(z["verts"].astype(float), z["faces"], g["budget"], g["floor"])
    if not g["ok"]:
        bad.append("mesh gate: " + ", ".join("%s %s" % (k, g[k]) for k in
                                            ("open_edges", "nonmanifold_edges", "islands", "triangles", "min_z")))
    return "; ".join(bad) or None
