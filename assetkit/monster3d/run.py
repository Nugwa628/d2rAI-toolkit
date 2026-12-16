"""Resumable runner for the monster-author phases (docs/monster-authoring.md, "The runner").

  python -m assetkit.monster3d author run <work dir> [--from PHASE] [--only PHASE]
  python -m assetkit.monster3d author approve <work dir>      the owner's concept sign-off
  python -m assetkit.monster3d author preview-export <work dir> hd|legacy [--modes A1,WL]

<work dir>/state.json records per phase the sha256 of its inputs and outputs, the gate result and the round count; a phase
whose inputs and outputs still match (and whose gate still passes) is skipped. A failing gate stops the run with one report
line, and so does a tool that fails inside a phase (STOP <phase>: ...): fix it and run again, or `--from <phase>`. A phase
is `run(w)` (build the outputs under w.dir, return their paths relative to it), optionally `gate(w)` (None = pass, else a
report string), and `inputs(w)`, the files it reads; refine.py and phases.py hold them.

<work dir>/author.json (optional): {"max_rounds": 0, "project": "<mod project folder>"}.
<work dir>/brief.md: lines `key: value` (name, donor, size, project, optional unit, body_material and holds).
The concept sheets are <work dir>/concept/*; the owner's approval is <work dir>/concept.approved, holding the sha256 of
those sheets. Every phase after `concept` refuses without a matching marker; a changed sheet invalidates it.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from assetkit.view import classic

STATE, MARKER = "state.json", "concept.approved"


def sha(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@dataclass
class Work:
    dir: Path
    cfg: dict = field(default_factory=dict)

    def sheets(self) -> list:
        return sorted(p for p in (self.dir / "concept").glob("*") if p.is_file())

    def concept_hash(self) -> str:
        h = hashlib.sha256()
        for p in self.sheets():
            h.update(p.name.encode() + b"\0" + sha(p).encode() + b"\0")
        return h.hexdigest()

    def approval(self) -> str | None:
        """None when the owner's marker matches the current sheets, else why not."""
        m = self.dir / MARKER
        if not self.sheets():
            return "no concept sheets in %s" % (self.dir / "concept")
        if not m.is_file() or m.read_text().strip() != self.concept_hash():
            return "concept awaiting owner approval: review the sheets, then run `author approve %s`" % self.dir
        return None


@dataclass
class Phase:
    name: str
    inputs: Callable[[Work], list]
    run: Callable[[Work], list]
    gate: Callable[[Work], str | None] = lambda w: None
    owner: str | Callable | None = None   # a failing gate re-runs this phase first, then this one, up to max_rounds;
                                          # a callable (w) -> name | None picks it per failure (None = just stop)
    needs_approval: bool = True


# ---- phase 1: spec ------------------------------------------------------------------------------------------------

# classic mode -> the donor clip slot it fills; with ALIAS_MODES it covers every monstats2 mode token (NU WL RN GH A1 A2 BL SC
# S1-S4 DT DD KB SQ); a mode without a slot fails the spec
CLIPS = {"NU": "neutral", "WL": "walk", "A1": "attack1", "A2": "attack2", "S1": "skill1", "S2": "skill2", "S3": "skill3",
         "S4": "skill4", "GH": "gethit", "DT": "death", "DD": "dead", "SC": "cast", "BL": "block"}
ALIASES = {"walk2": "walk", "run": "walk", "knockback": "gethit", "sequence": "neutral"}
ALIAS_MODES = ("KB", "SQ", "RN")      # no COF of their own: the aliases above fill their slots
LEGACY = {"comp": "tr", "style": "lit", "dirs": 8}   # pipeline choices; canvas, anchor, palette only from the brief


def brief_keys(path: Path) -> dict:
    """The brief's `key: value` lines (keys lower-case); {} without a brief."""
    if not Path(path).is_file():
        return {}
    text = Path(path).read_text(encoding="utf-8-sig")       # a byte-order mark (Notepad) is not part of `name`
    return {m[1].lower(): m[2] for m in re.finditer(r"^[ \t]*[-*]?[ \t]*(\w+):[ \t]*(.+?)[ \t]*$", text, re.M)}


def read_brief(path: Path) -> dict:
    b = brief_keys(path)
    for k in ("name", "donor", "size", "project"):
        if k not in b:
            raise SystemExit("spec: brief has no `%s:` line" % k)
    return b


def table_row(path: Path, row: str) -> dict:
    """One row of a tab-separated game table, by its first column (case-insensitive), as {column: cell}."""
    lines = Path(path).read_text(encoding="latin-1").splitlines()
    head = lines[0].split("\t")
    for ln in lines[1:]:
        cells = ln.split("\t")
        if cells[0].lower() == row.lower():
            return dict(zip(head, cells + [""] * (len(head) - len(cells))))
    raise SystemExit("spec: no row %r in %s" % (row, path))


def sequence_frames(row: dict, roots):
    """({mode: [frames]}, monseq.txt or None) for the monster's Sk1mode..Sk8mode `seq_` names (first data folder holding
    monseq.txt). A name the table does not hold is an error, never skipped."""
    names = {row.get("Sk%dmode" % i, "").strip().lower() for i in range(1, 9)} - {""}
    names = {n for n in names if n.startswith("seq_")}
    f = next((Path(r) / "global/excel/monseq.txt" for r in roots if (Path(r) / "global/excel/monseq.txt").is_file()), None)
    out = {}
    if not names:
        return out, f
    if f is None:
        raise SystemExit("spec: sequences %s are used but no monseq.txt is in any data folder" % ",".join(sorted(names)))
    lines = f.read_text(encoding="latin-1").splitlines()
    head = lines[0].split("	")
    found = set()
    for ln in lines[1:]:
        r = dict(zip(head, ln.split("	")))
        n = r.get("sequence", "").strip().lower()
        if n in names:
            found.add(n)
            if r.get("frame", "").strip().isdigit():
                out.setdefault(r["mode"].strip().upper(), []).append(int(r["frame"]))
    if names - found:
        raise SystemExit("spec: sequence %s is used in monstats but has no row in %s" % (",".join(sorted(names - found)), f))
    return out, f


def project_data(project: Path) -> Path:
    for p in (Path(project) / "files" / "data", Path(project) / "data"):
        if (p / "global").is_dir():
            return p
    raise SystemExit("spec: no files/data/global under project %s" % project)


def build_spec(brief: dict, extra_roots=()) -> dict:
    return load_spec(brief, extra_roots)[0]


def load_spec(brief: dict, extra_roots=()):
    """(monster.json dict, the COF files read) from the brief plus the project's tables and COFs. Modes, frames, speeds
    and events are read, never invented; extra_roots are further data folders searched for a COF the project does not
    hold. Legacy canvas, anchor and palette come only from the optional brief keys `canvas` ("w,h"), `anchor` ("x,y") and
    `palette`; when absent the author tool's own defaults apply."""
    data = project_data(brief["project"])
    name = brief["name"]
    row = table_row(data / "global/excel/monstats.txt", name)
    token = row["Code"]
    if not token:
        raise SystemExit("spec: monstats row %s has no Code" % name)
    row2 = table_row(data / "global/excel/monstats2.txt", row.get("MonStatsEx") or name)
    wclass = row2["BaseW"].strip()
    if not wclass:
        raise SystemExit("spec: monstats2 row %s has no BaseW" % name)
    on = [k[1:] for k, v in row2.items() if re.fullmatch(r"m[A-Z][A-Z0-9]", k) and v.strip() == "1"
          and k[1:] not in ALIAS_MODES]
    if [m for m in on if m not in CLIPS]:
        raise SystemExit("spec: modes %s are on in monstats2 but no clip slot is known for them"
                         % ",".join(m for m in on if m not in CLIPS))
    if not on:
        raise SystemExit("spec: monstats2 row %s turns no mode on" % name)
    seq, seqfile = sequence_frames(row, (data, *extra_roots))
    seq = {m: fr for m, fr in seq.items() if m not in ALIAS_MODES}
    if [m for m in seq if m not in CLIPS]:
        raise SystemExit("spec: monseq plays modes %s with no clip slot" % ",".join(m for m in seq if m not in CLIPS))
    row2_on = set(on)
    on += [m for m in seq if m not in on]      # a sequence replays its mode's clip, so that mode is required
    modes, files = {}, ([Path(seqfile)] if seqfile else [])
    for mode in CLIPS:
        if mode not in on:
            continue
        rel = Path("global/monsters") / token / "cof" / ("%s%s%s.cof" % (token, mode.lower(), wclass))
        f = next((r / rel for r in (data, *extra_roots) if (Path(r) / rel).is_file()), None)
        if f is None:
            raise SystemExit("spec: mode %s is %s but %s is in no data folder"
                             % (mode, "on in monstats2" if mode in row2_on else "played by a monseq sequence", rel.as_posix()))
        files.append(Path(f))
        c = classic.read_cof(Path(f).read_bytes())
        if seq.get(mode) and max(seq[mode]) >= c.frames:
            raise SystemExit("spec: a monseq sequence plays frame %d of %s but its COF has %d frames"
                             % (max(seq[mode]), mode, c.frames))
        m = {"clip": CLIPS[mode], "frames": c.frames, "speed": c.speed}
        ev = {str(i): e for i, e in enumerate(c.events) if e}
        if ev:
            m["events"] = ev
        modes[mode] = m
    unit = brief.get("unit", name)
    spec = {"name": name, "unit": unit, "folder": "hd/character/enemy/" + unit, "donor": brief["donor"], "token": token}
    if brief.get("body_material"):
        spec["body_material"] = brief["body_material"]
    if brief.get("absent"):   # chain roles the monster does not have ("wing, tail"): the rig fit leaves them at rest
        spec["absent"] = [w.strip().lower() for w in brief["absent"].split(",") if w.strip()]
    if brief.get("rig_ignore"):   # bone-name words the rig fit leaves out ("spirit, bendy"): a brief key, or spec drops it
        spec["rig_ignore"] = [w.strip() for w in brief["rig_ignore"].split(",") if w.strip()]
    legacy = {**LEGACY, "wclass": wclass}
    for k in ("canvas", "anchor"):
        if k in brief:
            legacy[k] = [int(x) for x in brief[k].split(",")]
    if "palette" in brief:
        legacy["palette"] = brief["palette"]
    spec.update(scale=float(brief["size"]), modes=modes, aliases=ALIASES, legacy=legacy)
    if "hd_walk" in brief:
        from assetkit.monster3d import hd_walk
        config = json.loads(brief["hd_walk"])
        config["velocity"] = hd_walk.positive(row["Velocity"])
        config["run"] = hd_walk.run_speed(row.get("Run"), config["velocity"])
        spec = hd_walk.with_duration(dict(spec, hd_walk=config))
    if "vfx" in brief:
        spec["vfx"] = json.loads(brief["vfx"])
    skills = project_skills(data / spec["folder"], wclass)
    if skills:
        spec["skills"] = skills
    return spec, files


def project_skills(unit_dir: Path, wclass: str) -> dict:
    """The monster's own sequence-mode skill states in the project's current state machine (the port's LucionDash,
    PrimeBolt): {skill index: {"name", "clips", "state", "loop"}}. The new export starts from the donor's machine,
    which has none of them; without these the unit glides through the skill. A skill shown by a locomotion clip
    (run, walk) wants an "hd_clips" clip of its own (a dash: docs/monster-authoring.md)."""
    out = {}
    for f in sorted(Path(unit_dir).glob("*_state_machine.json")):
        for st in json.loads(f.read_text(encoding="utf-8-sig"))["states"]:
            b = st.get("animationBindings") or {}
            if st.get("modeId") == 14 and st.get("skillIndex", -1) >= 0 and b:
                out[str(st["skillIndex"])] = {"name": st["_name"], "clips": list(b.get(wclass) or next(iter(b.values()))),
                                              "state": st["stateId"], "loop": st.get("loopCount") == 0}
    return out


def _project(w: Work) -> Path:
    return Path(w.cfg.get("project") or read_brief(w.dir / "brief.md")["project"])


def _spec(w: Work):
    brief = {**read_brief(w.dir / "brief.md"), "project": str(_project(w))}
    try:
        from assetkit.monster3d import common
        roots = [Path(common.D2R)]
    except (ImportError, OSError, ValueError) as e:       # no usable game data: the project must hold every COF
        print("spec: game data folder not usable (%s); reading the project only" % e, file=sys.stderr)
        roots = []
    extra = [Path(p.strip()) for p in brief.get("extra_data", "").split(";") if p.strip()]
    return load_spec(brief, extra + roots)     # search order: project, extra_data folders, game


def spec_run(w: Work) -> list:
    (w.dir / "monster.json").write_text(json.dumps(_spec(w)[0], indent=1) + "\n", encoding="utf-8")
    return ["monster.json"]


def spec_inputs(w: Work) -> list:
    d = project_data(_project(w))
    return [w.dir / "brief.md", d / "global/excel/monstats.txt", d / "global/excel/monstats2.txt", *_spec(w)[1]]


# ---- phase 2: concept (the owner's stop) ----------------------------------------------------------------------------

from assetkit.monster3d import phases as _ph, refine as _refine   # noqa: E402

# rig and texture gates have no retry owner: they STOP, naming the file the author edits
# rig comes before texture: the rig fit makes the master (armature + LOD0) the projection textures
_REAL = {"image3d": Phase("image3d", _ph.image3d_inputs, _ph.image3d_run),
         "refine": Phase("refine", _refine.inputs, _refine.run, _refine.gate),
         "rig": Phase("rig", _ph.rig_inputs, _ph.rig_run, _ph.rig_gate),
         "texture": Phase("texture", _ph.texture_inputs, _ph.texture_run, _ph.texture_gate),
         "clips": Phase("clips", _ph.clips_inputs, _ph.clips_run),
         "export": Phase("export", _ph.export_inputs, _ph.export_run),
         "integrate": Phase("integrate", _ph.integrate_inputs, _ph.integrate_run)}
PHASES = [
    Phase("spec", spec_inputs, spec_run, needs_approval=False),
    Phase("concept", lambda w: w.sheets(), lambda w: [], lambda w: w.approval(), needs_approval=False),
] + [_REAL.get(n) or Phase(n, lambda w: [], lambda w: []) for n in
     ("image3d", "refine", "rig", "texture", "clips", "export", "qa", "integrate")]


def _lazy(fn: str) -> Callable:
    """qa.py needs numpy and Pillow: import it only when a gate runs, so this module imports without them."""
    import importlib
    return lambda w: getattr(importlib.import_module("assetkit.monster3d.qa"), fn)(w)


def _wire_qa() -> None:
    """The visual QA phase and the gates other phases get from assetkit.monster3d.qa (a phase's own gate runs first):
    phase -> (gate function, the earlier phase a failure retries)."""
    extra = {"refine": ("mesh_gate", "image3d"), "export": ("export_gate", "clips"), "integrate": ("export_gate", None)}
    for i, p in enumerate(PHASES):
        if p.name == "qa":
            PHASES[i] = Phase("qa", lambda w: [*(w.dir / "stage" / "overlay").rglob("*"), *(w.dir / "data").rglob("*")],
                              _lazy("run"), _lazy("gate"), _lazy("owner"))
        elif p.name in extra:
            g, own = extra[p.name]
            PHASES[i] = Phase(p.name, p.inputs, p.run, lambda w, a=p.gate, b=_lazy(g): a(w) or b(w), p.owner or own)


_wire_qa()


# ---- the runner ---------------------------------------------------------------------------------------------------

def _hashes(files) -> dict:
    return {Path(p).as_posix(): sha(p) for p in files if Path(p).is_file()}


def _outputs(w: Work, outs) -> dict:
    return {o: sha(w.dir / o) for o in outs}


def _fresh(w: Work, p: Phase, ph: dict) -> bool:
    return (ph.get("gate") == "ok" and ph.get("inputs") == _hashes(p.inputs(w))
            and all((w.dir / o).is_file() and sha(w.dir / o) == h for o, h in ph.get("outputs", {}).items())
            and p.gate(w) is None)


def _motion_guard(w, p, st):
    """Before cache hits, --only integrate, export cleanup or any project writes."""
    exported = st.get("export", {})
    same_export = (exported.get("gate") == "ok"
                   and exported.get("inputs") == _hashes(_ph.export_inputs(w))
                   and set(exported.get("outputs", {})) == set(_ph.export_outputs(w))
                   and all((w.dir / f).is_file() and sha(w.dir / f) == h
                           for f, h in exported["outputs"].items()))
    # Completed pre-receipt work may be read unchanged, never re-exported on that basis.
    if (same_export and "motion" not in exported and st.get("integrate", {}).get("gate") == "ok"
            and _fresh(w, p, st[p.name])):
        return
    _ph.motion.check(w.dir, _ph._blender)
    if p.run == _ph.integrate_run and not same_export:
        raise ValueError("stale or missing reviewed export, rerun export before integration")


def _step(w: Work, p: Phase, st: dict, by_name: dict) -> str | None:
    """Run p and gate it; a failing gate with an owner re-runs owner then p, up to max_rounds. None = passed."""
    if p.needs_approval and (bad := w.approval()):
        return "refused: " + bad
    ph = st.setdefault(p.name, {})
    if p.run in (_ph.export_run, _ph.integrate_run):
        _motion_guard(w, p, st)
    if _fresh(w, p, ph):
        print("%s: skipped (inputs and outputs unchanged)" % p.name)
        return None
    max_rounds, rounds, own = int(w.cfg.get("max_rounds", 0)), 0, None   # a reroll is the artist's call, never the default
    names = list(by_name)
    while True:
        if rounds and own:                  # the owner and every phase after it, so p sees new inputs
            chain = names[names.index(own):names.index(p.name)]
            for n in chain:
                st[n] = {}
            prev, w.round = getattr(w, "round", 0), rounds     # image3d adds it to its seed: a retry makes a different mesh
            try:
                for n in chain:
                    if err := _step(w, by_name[n], st, by_name):
                        return err
            finally:
                w.round = prev
        if rounds and p.run == _ph.export_run:
            _motion_guard(w, p, st)
        ins = _hashes(p.inputs(w))
        outs = p.run(w)
        if p.run == _ph.export_run:
            ph["motion"] = 1
        bad = p.gate(w)
        ph.update(inputs=ins, outputs=_outputs(w, outs), rounds=rounds, gate=bad or "ok")
        if bad is None:
            print("%s: done" % p.name)
            return None
        own = p.owner(w) if callable(p.owner) else p.owner
        if own and (own not in names or names.index(own) >= names.index(p.name)):
            raise SystemExit("phase %s: owner %r must be an earlier phase" % (p.name, own))
        if not own or rounds >= max_rounds:
            return "gate failed after %d round(s): %s" % (rounds, bad)
        rounds += 1


def check_phases() -> None:
    """An owner must be an earlier phase (no self or forward retry, so no recursion)."""
    names = [p.name for p in PHASES]
    for i, p in enumerate(PHASES):
        if isinstance(p.owner, str) and (p.owner not in names or names.index(p.owner) >= i):
            raise SystemExit("phase %s: owner %r must be an earlier phase" % (p.name, p.owner))


def run(work: Path, start: str | None = None, only: str | None = None) -> int:
    work = Path(work).resolve()   # every phase hands paths under it to Blender, which does not run in the caller's folder
    cfgf = work / "author.json"
    w = Work(work, json.loads(cfgf.read_text(encoding="utf-8")) if cfgf.is_file() else {})
    check_phases()
    names = [p.name for p in PHASES]
    for n in (start, only):
        if n and n not in names:
            raise SystemExit("unknown phase %r; phases: %s" % (n, " ".join(names)))
    sf = work / STATE
    st = json.loads(sf.read_text(encoding="utf-8")) if sf.is_file() else {}
    by_name = {p.name: p for p in PHASES}
    first = names.index(start) if start else 0
    for p in PHASES:
        if (p.name != only) if only else names.index(p.name) < first:
            continue
        try:
            err = _step(w, p, st, by_name)
        except (NotImplementedError, RuntimeError, OSError, KeyError, ValueError) as e:   # a tool failed: name the phase
            err = "%s: %s" % (type(e).__name__, e)
        sf.write_text(json.dumps(st, indent=1), encoding="utf-8")
        if err:
            print("STOP %s: %s" % (p.name, err), file=sys.stderr)
            return 1
    return 0


HOLDS_NOTHING = ("nothing", "none", "no")


IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp")


def missing_sheets(w: Work) -> list:
    """Concept sheets the approval must cover that the folder lacks: `hold*` (the rest pose with the weapon held as in
    game) unless the brief says `holds: nothing`, and `readability*` (the front view at game height on a dark ground
    next to a native monster of the same family)."""
    names = [p.name.lower() for p in w.sheets() if p.suffix.lower() in IMAGE_EXT]   # not the .png.json provenance
    return [n for n in _needed(w) if not any(x.startswith(n) for x in names)]


def _needed(w: Work) -> list:
    holds = brief_keys(w.dir / "brief.md").get("holds", "").strip().lower()
    return ([] if holds in HOLDS_NOTHING else ["hold"]) + ["readability"]


def unreadable_sheet(w: Work):
    """The first required sheet (see missing_sheets) that does not open as an image, such as an empty or partial write."""
    from PIL import Image
    need = _needed(w)
    for p in w.sheets():
        if p.suffix.lower() in IMAGE_EXT and any(p.name.lower().startswith(n) for n in need):
            try:
                with Image.open(p) as im:
                    im.verify()
                with Image.open(p) as im:   # verify() passes some truncated JPEGs: decode it all too
                    im.load()
            except (OSError, SyntaxError, ValueError) as e:   # Pillow reports a broken image as any of these
                return p, e
    return None


def approve(work: Path) -> None:
    w = Work(Path(work))
    if not w.sheets():
        raise SystemExit("approve: no concept sheets in %s" % (w.dir / "concept"))
    if miss := missing_sheets(w):
        raise SystemExit("approve: %s has no %s sheet: the approval must cover them (docs/monster-authoring.md, "
                         "the concept set); a monster that holds nothing says `holds: nothing` in brief.md"
                         % (w.dir / "concept", " or ".join(miss)))
    if bad := unreadable_sheet(w):
        raise SystemExit("approve: %s is not a readable image (%s): regenerate it" % bad)
    (w.dir / MARKER).write_text(w.concept_hash() + "\n", encoding="utf-8")
    print("approved %d sheet(s): %s" % (len(w.sheets()), w.concept_hash()[:12]))


def main(a: list) -> None:
    if a[:1] == ["preview-export"]:
        import argparse
        from assetkit.monster3d.phases import preview_export

        p = argparse.ArgumentParser(prog="python -m assetkit.monster3d author preview-export")
        p.add_argument("work", type=Path)
        p.add_argument("target", choices=("hd", "legacy"))
        p.add_argument("--modes", help="only these legacy mode codes, comma separated")
        args = p.parse_args(a[1:])
        if args.modes is not None and args.target != "legacy":
            p.error("--modes requires the legacy target")
        modes = [m.strip().upper() for m in args.modes.split(",")] if args.modes is not None else []
        try:
            out = preview_export(Work(args.work.resolve()), args.target, modes)
        except (OSError, ValueError, RuntimeError, KeyError) as e:
            raise SystemExit("preview export: %s" % e) from e
        print("preview export", out)
        return

    if not a or a[0] not in ("run", "approve") or len(a) < 2:
        raise SystemExit(__doc__)
    if a[0] == "approve":
        return approve(Path(a[1]))
    opt = dict(zip(a[2::2], a[3::2]))
    if set(opt) - {"--from", "--only"} or len(a) % 2:
        raise SystemExit(__doc__)
    sys.exit(run(Path(a[1]), opt.get("--from"), opt.get("--only")))
