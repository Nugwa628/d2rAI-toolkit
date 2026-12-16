"""The monster-author runner's phases after `refine`, as glue over the merged tools (no pipeline logic of their own):

  image3d    gen.generate_mesh (after gen.crop.crop_rgba when a box is given) per entry of <work>/image3d.json
  rig        `author rig` (donor rig.json), author_bl.py rig, rig_bl.py on refine's mesh.npz (with monster.json `absent` as --absent) -> rig/fit.blend
  texture    rig/fit.blend + refine's UVs (texture_bl.py uv) -> texproj texture with <work>/texture.json -> texture/master.blend;
             the tangent normal map and AO are baked from refine/body_high.npz (the generated surface cut and grafted like the game mesh, full resolution) onto the game mesh
  clips      texture/master.blend -> clips_bl.py clips -> <work>/master.blend (the master every later step reads)
  export     author_bl.py export and render, `author hd` and `author legacy` -> export/, stage/overlay, render/, data/
  integrate  stage/overlay and data/ copied into the project's data folder, the unit in its hd/character/monsters.json,
             `author index` on its hd/model_lod_desc.bin, `author manifest` -> manifest.json; gated by `author check`

Each phase writes its own files (a later phase copies a .blend before changing it), so the runner's hashes skip a phase
whose inputs are unchanged. A failing tool raises RuntimeError; the runner stops with a line naming the phase.

<work>/image3d.json: {"meshes": [{"image": "concept/front.png", "out": "image3d/body.glb", "box": [x0, y0, x1, y1],
  "seed": 42, "quality": "high", "thr": 28, "blue_glow": false}]}: without "box" the image must already be RGBA.
<work>/texture.json: the texproj spec (texproj.py docstring), paths relative to the work folder.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from assetkit.monster3d import motion

BL = Path(__file__).with_name("blender")


def _sh(cmd: list, ok=(0,)) -> subprocess.CompletedProcess:
    from assetkit.monster3d import common
    cmd = [str(c) for c in cmd]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=common.child_env())
    if r.returncode not in ok:
        detail = "\n".join(filter(None, (r.stdout, r.stderr)))
        raise RuntimeError("exit %d from %s\n%s" % (r.returncode, " ".join(cmd), detail[-1500:]))
    return r


def _blender(blend, script: str, *args, ok=(0,)):
    from assetkit.monster3d import common
    head = [common.BLENDER, "-b", "--factory-startup"] if blend is None else [common.BLENDER, "-b", blend]
    return _sh([*head, "-noaudio", "--python-exit-code", "1", "--python", BL / script, "--", *args], ok)  # a traceback fails


def _author(w, cmd: str, *args):
    return _sh([sys.executable, "-m", "assetkit.monster3d", "author", cmd, "--monster", w.dir / "monster.json", *args])


def _json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _files(w, *dirs) -> list:
    return [p.relative_to(w.dir).as_posix() for d in dirs for p in sorted((w.dir / d).rglob("*")) if p.is_file()]


# ---- image3d ------------------------------------------------------------------------------------------------------

GEN_KEYS = ("mesh", "trellis2_python", "trellis2_repo", "trellis2_weights", "trellis2_dino",
            "triposg_python", "triposg_repo", "triposg_weights")     # the settings that pick and run the mesh provider


def image3d_inputs(w) -> list:
    from assetkit.monster3d import gen
    f = w.dir / "image3d.gen.json"      # a file, so the runner's hashes see the provider settings change
    s = json.dumps({k: v for k, v in sorted(gen.settings().items()) if k in GEN_KEYS}, indent=1)
    if not f.is_file() or f.read_text(encoding="utf-8") != s:
        f.write_text(s, encoding="utf-8")
    return [w.dir / "image3d.json", f, *(w.dir / m["image"] for m in _json(w.dir / "image3d.json")["meshes"])]


def image3d_run(w) -> list:
    from assetkit.monster3d import gen
    outs, seeds = [], {}
    sf = w.dir / "image3d" / "seeds.json"
    old = _json(sf) if sf.is_file() else {}
    for m in _json(w.dir / "image3d.json")["meshes"]:
        src, out = w.dir / m["image"], w.dir / m["out"]
        if m.get("box"):
            from assetkit.monster3d.gen.crop import crop_rgba
            src = crop_rgba(src, m["box"], out.with_name(out.stem + "_rgba.png"), m.get("thr", 28.0), m.get("blue_glow", False))
            outs.append(Path(src).relative_to(w.dir).as_posix())
        # a retry (a later gate failed) takes the last seed plus 1, so no seed repeats; a fresh run starts at the base
        seed = int(old[m["out"]]) + 1 if getattr(w, "round", 0) and m["out"] in old else int(m.get("seed", 42))
        gen.generate_mesh(src, seed, m.get("quality", "high"), out)
        outs.append(out.relative_to(w.dir).as_posix())
        seeds[m["out"]] = seed
    (w.dir / "image3d").mkdir(exist_ok=True)
    (w.dir / "image3d" / "seeds.json").write_text(json.dumps(seeds, indent=1), encoding="utf-8")    # provenance
    (w.dir / "image3d" / "provenance.json").write_text(json.dumps(gen.mesh_provenance(), indent=1), encoding="utf-8")
    return [*outs, "image3d/seeds.json", "image3d/provenance.json"]


# ---- rig ----------------------------------------------------------------------------------------------------------

def rig_inputs(w) -> list:
    inputs = [w.dir / "monster.json", w.dir / "mesh.npz"]
    if _fit(w):
        fit = w.dir / "refine.json"
        inputs.append(fit)
        inputs.extend(w.dir / q["mesh"] for q in _json(fit).get("props", []) if q.get("mesh"))
    return inputs


def _fit(w) -> bool:
    """refine.json hand-fits joints or props: the rig fit reads them too (--fit)."""
    f = w.dir / "refine.json"
    return f.is_file() and bool({"joints", "props"} & set(_json(f)))


def rig_run(w) -> list:
    d = w.dir / "rig"
    d.mkdir(exist_ok=True)
    (d / "gate.json").unlink(missing_ok=True)
    _author(w, "rig", d / "rig.json")
    _blender(None, "author_bl.py", "rig", d / "rig.json", d / "rig.blend")
    absent = _json(w.dir / "monster.json").get("absent")      # spec's anatomy (#507): chain roles the fit leaves at rest
    _blender(d / "rig.blend", "rig_bl.py", d / "rig.json", w.dir / "mesh.npz", d,
             *(["--absent", ",".join(absent)] if absent else []),
             *(["--fit", w.dir / "refine.json"] if _fit(w) else []), ok=(0, 1))   # exit 1 = gate failed
    if not (d / "gate.json").is_file():
        raise RuntimeError("rig_bl.py wrote no gate.json")
    return ["rig/" + n for n in ("rig.json", "fit.blend", "classification.json", "landmarks.json", "joints.json", "gate.json")]


def rig_gate(w):
    g = _json(w.dir / "rig" / "gate.json")
    if g.get("pass"):
        return None
    why = g.get("error") or ", ".join("%s %s" % (k, g[k]) for k in ("joints_outside", "snaps") if g.get(k)) or "failed"
    return ("rig gate: %s (see rig/overlay.png); edit refine.json (the mesh), monster.json `absent` (chains the body lacks) "
            "or the donor rig, then run again" % why)


# ---- texture ------------------------------------------------------------------------------------------------------

def texture_inputs(w) -> list:
    views = [w.dir / v["file"] for v in _json(w.dir / "texture.json")["views"]]
    high = w.dir / "refine" / "body_high.npz"
    return [w.dir / "texture.json", *views, w.dir / "rig" / "fit.blend", w.dir / "refine" / "body.npz", *([high] if high.is_file() else [])]


def texture_run(w) -> list:
    from assetkit.monster3d import texproj
    d = w.dir / "texture"
    d.mkdir(exist_ok=True)
    master = d / "master.blend"
    shutil.copyfile(w.dir / "rig" / "fit.blend", master)
    _blender(master, "texture_bl.py", "uv", w.dir / "refine" / "body.npz")
    try:
        spec_path = w.dir / "texture.json"
        spec = _json(spec_path)
        if "high" not in spec and "high_npz" not in spec and (w.dir / "refine" / "body_high.npz").is_file():
            spec = {**spec, "high_npz": str(w.dir / "refine" / "body_high.npz")}   # the standard bake: refine's raw high-poly
            spec_path = d / "texture.spec.json"
            spec_path.write_text(json.dumps(spec, indent=1), encoding="utf-8")
        texproj.main(["texture", str(master), str(spec_path), str(d)])
    except subprocess.CalledProcessError as e:
        raise RuntimeError("texproj: Blender failed (exit %d)" % e.returncode) from e
    return ["texture/master.blend", "texture/albedo.png", "texture/texture.json"]


def texture_gate(w):
    bad = ["view %s overlap %.2f < %.2f" % (r["view"], r.get("overlap", 0), r.get("min_overlap", 0))
           for r in _json(w.dir / "texture" / "texture.json")["views"] if not r.get("used")]
    return ("texture: %s, not projected; edit the texture.json views (a better silhouette match) or lower `min_overlap`, "
            "then run again" % "; ".join(bad)) if bad else None


# ---- clips --------------------------------------------------------------------------------------------------------

def clips_inputs(w) -> list:
    return [w.dir / "monster.json", w.dir / "texture" / "master.blend", w.dir / "rig" / "classification.json",
            w.dir / "rig" / "landmarks.json"]


def clips_run(w) -> list:
    m = _json(w.dir / "monster.json")
    motion.exceptions(w.dir, m)
    (w.dir / "clips").mkdir(exist_ok=True)
    shutil.copyfile(w.dir / "texture" / "master.blend", w.dir / "master.blend")
    native = []
    from assetkit.monster3d import clips as _clips
    for d in _clips.native_donors(m):     # native clips are the foundation (clips.native_plan): own donor by name, others by chains
        src = w.dir / "clips" / ("%s_src.npz" % d)
        if d == m["donor"]:
            _sh([sys.executable, "-m", "assetkit.monster3d", "reapply", "donor", d, src])
        else:                             # the master's own bind, so a re-fit rig is never mapped against a stale one
            bind = w.dir / "clips" / "bind.npz"
            _blender(w.dir / "master.blend", "clips_bl.py", "bind", bind)
            _sh([sys.executable, "-m", "assetkit.monster3d", "reapply", "chains", d, src, "--onto", bind,
                 "--classification", w.dir / "rig" / "classification.json"])
        native += ["--native", "%s=%s" % (d, src)]
    _blender(w.dir / "master.blend", "clips_bl.py", "clips", w.dir / "monster.json",
             w.dir / "rig" / "classification.json", "--report", w.dir / "clips" / "report.json",
             "--landmarks", w.dir / "rig" / "landmarks.json", *native)
    return ["master.blend", "clips/report.json"]


# ---- export -------------------------------------------------------------------------------------------------------

def export_inputs(w) -> list:
    # master.blend links its maps by path, so a repainted texture/*.png must re-run the export too
    return [w.dir / "monster.json", w.dir / "master.blend", *sorted((w.dir / "texture").glob("*.png"))]


def export_hd(w, dest):
    _blender(w.dir / "master.blend", "author_bl.py", "export", dest / "export")
    _author(w, "hd", dest / "export", dest / "stage")


def export_legacy(w, dest, modes=()):
    only = ["--only", ",".join(modes)] if modes else []
    _blender(w.dir / "master.blend", "author_bl.py", "render", w.dir / "monster.json", dest / "render", *only)
    _author(w, "legacy", dest / "render", dest / "data", *only)


def export_outputs(w):
    return ["export/export.json", *_files(w, "stage/overlay", "data")]


def export_run(w) -> list:
    for n in ("export", "stage", "render", "data"):
        shutil.rmtree(w.dir / n, ignore_errors=True)       # phase-owned folders: no stale file reaches qa or the project
    export_hd(w, w.dir)
    export_legacy(w, w.dir)
    return export_outputs(w)


def preview_export(w, target, modes=()) -> Path:
    """Build just the requested output in a fresh folder outside the runner's final export and state."""
    if modes:
        configured = {m.upper(): m for m in _json(w.dir / "monster.json")["modes"]}
        unknown = set(modes) - configured.keys()
        if unknown:
            raise ValueError("unknown legacy mode(s): " + ", ".join(sorted(unknown)))
        modes = [configured[m] for m in modes]
    motion.check(w.dir, _blender)
    root = w.dir / "preview-export"
    root.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".pending-", dir=root) as tmp:
        pending = Path(tmp) / "output"
        pending.mkdir()
        if target == "hd":
            export_hd(w, pending)
        else:
            export_legacy(w, pending, modes)
        out = root / (target + "-" + Path(tmp).name.removeprefix(".pending-"))
        pending.rename(out)
    return out


# ---- integrate ----------------------------------------------------------------------------------------------------

def integrate_inputs(w) -> list:
    return [w.dir / "monster.json", w.dir / "master.blend", w.dir / "export" / "export.json",
            *(w.dir / f for f in _files(w, "stage/overlay", "data"))]


def integrate_run(w) -> list:
    from assetkit.monster3d import run as R
    dest = R.project_data(R._project(w))
    idx, table = dest / "hd" / "model_lod_desc.bin", dest / "hd" / "character" / "monsters.json"
    for f in (idx, table):
        if not f.is_file():
            raise RuntimeError("the project has no %s (build the mod once, then run again)" % f)
    copied = []
    for src in (w.dir / "stage" / "overlay", w.dir / "data"):
        for sub in (p for p in src.iterdir() if p.is_dir()):      # folders only: data/legacy_*.json is a build note
            shutil.copytree(sub, dest / sub.name, dirs_exist_ok=True)
            copied += [str(dest / sub.name / f.relative_to(sub)) for f in sub.rglob("*") if f.is_file()]
    m = _json(w.dir / "monster.json")
    try:
        mid = next(iter(R.table_row(dest / "global" / "excel" / "monstats.txt", m["name"]).values()))   # the exact Id
    except SystemExit as e:                                       # a missing row must stop with a phase line
        raise RuntimeError(str(e)) from e
    t = _json(table)
    t[mid] = m["unit"]
    txt = table.read_text(encoding="utf-8")                       # keep the project's layout: one changed line in its diff
    ind, nl = re.search(r"\n([ \t]+)\"", txt), "\r\n" if "\r\n" in txt else "\n"
    out = json.dumps(t, indent=ind.group(1) if ind else 4, ensure_ascii=False) + ("\n" if txt.endswith("\n") else "")
    table.write_text(out.replace("\n", nl), encoding="utf-8", newline="")
    _author(w, "index", w.dir / "stage", idx)
    _author(w, "manifest", w.dir / "master.blend", w.dir / "export", w.dir / "stage", w.dir / "data",
            w.dir / "manifest.json")
    return ["manifest.json", str(idx), str(table), *copied]   # copied files are outputs: delete one and integrate re-runs
