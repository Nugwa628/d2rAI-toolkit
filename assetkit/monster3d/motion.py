"""Native motion receipts and independent playback review for the authored-monster runner."""
from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path

from assetkit.monster3d import clips


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def curves(action, paths=None, hold=False):
    """Fingerprint the keyed components, excluding unanimated bind padding and disabled channels."""
    result = {}
    for fc in action.fcurves:
        if paths is not None and fc.data_path not in paths:
            continue
        if fc.mute or (fc.group and fc.group.mute) or fc.modifiers:
            continue
        points = [(tuple(k.co), k.interpolation, tuple(k.handle_left), tuple(k.handle_right))
                  for k in fc.keyframe_points]
        if not points:
            continue
        values = [p[0][1] for p in points]
        if not hold and max(values) - min(values) < 1e-5:
            continue
        key = "%s[%d]" % (fc.data_path, fc.array_index)
        result[key] = hashlib.sha256(json.dumps(points).encode()).hexdigest()
    return result


def _record(path, mode):
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(obj, dict):
            return obj
    except (OSError, ValueError):
        pass
    raise ValueError("%s: missing or invalid %s" % (mode, path.name))


def _text(value):
    return isinstance(value, str) and value.strip()


def _review(root, mode, record, author, decision):
    reviewer = record.get("reviewer")
    if not _text(author) or not _text(reviewer) or author.strip().casefold() == reviewer.strip().casefold():
        raise ValueError("%s: independent reviewer and distinct author required" % mode)
    if record.get("decision") != decision or not _text(record.get("notes")):
        raise ValueError("%s: missing independent %s decision and playback notes" % (mode, decision))
    sample = root / str(record.get("sample", ""))
    if (sample.suffix.lower() not in (".gif", ".mp4", ".webm", ".mov") or not sample.is_file()
            or not sample.stat().st_size or record.get("sample_sha256") != sha(sample)):
        raise ValueError("%s: missing or stale gameplay-scale motion sample" % mode)


def exceptions(root, monster):
    """Review the representative sample before generating the full set, then recheck at export."""
    plan = clips.native_plan(monster)
    for mode, spec in clips.hd_modes(monster).items():
        if spec["clip"] in plan:  # role overrides never establish a native body transfer
            continue
        if "donor" in spec:
            raise ValueError("%s: declared donor needs a native source clip (from)" % mode)
        path = root / "clips" / ("exception-%s.json" % mode.replace(":", "-"))
        if not path.is_file():
            raise ValueError("%s: no native body transfer or reviewed no-donor exception" % mode)
        record = _record(path, mode)
        if (record.get("mode") != mode or record.get("clip") != spec["clip"] or not _text(record.get("gap"))
                or record.get("spec_sha256") != sha(root / "monster.json")):
            raise ValueError("%s: missing compatibility gap or stale exception" % mode)
        _review(root, mode, record, record.get("author"), "allow-no-donor")


def check(root, blender):
    """Validate the original transfer, surviving keys after fitting, and review of this exact master."""
    monster = json.loads((root / "monster.json").read_text(encoding="utf-8"))
    modes = clips.hd_modes(monster)
    if not modes:
        raise ValueError("no animation modes to review")
    first = next(iter(modes))
    exceptions(root, monster)
    report_path = root / "clips/report.json"
    report = _record(report_path, first)
    state = _record(root / "state.json", first).get("clips", {})
    if state.get("outputs", {}).get("clips/report.json") != sha(report_path):
        raise ValueError("%s: missing or stale clips phase transfer receipt" % first)
    master = root / "master.blend"
    if not master.is_file():
        raise ValueError("%s: missing master.blend" % first)
    current = sha(master)
    spec = sha(root / "monster.json")
    if report.get("spec_sha256") != spec:
        raise ValueError("%s: stale native transfer for monster.json" % first)
    review = _record(root / "clips/review.json", first)
    if (review.get("master_sha256"), review.get("spec_sha256"), review.get("report_sha256")) != (
            current, spec, sha(report_path)):
        raise ValueError("%s: stale motion review for current master, spec or transfer" % first)
    plan = clips.native_plan(monster)
    chains = monster.get("native", {}).get("chains", {})
    live = None
    if state["outputs"].get("master.blend") != current:
        # Hand edits are welcome. Inspect the saved actions again instead of accepting a new hash by itself.
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "curves.json"
            blender(master, "clips_bl.py", "curves", out)
            live = _record(out, first)
    sources = {}
    for mode, config in modes.items():
        name = config["clip"]
        entry = report["clips"].get(name)
        if not isinstance(entry, dict) or (live is not None and name not in live):
            raise ValueError("%s: missing clip %s" % (mode, name))
        expected = dict(chains)
        if name in plan:
            expected["body"] = plan[name]["donor"]
        for role, donor in expected.items():
            transfer = entry.get("transfers", {}).get(role, {})
            source = root / "clips" / ("%s_src.npz" % donor)
            if donor not in sources and source.is_file():
                sources[donor] = sha(source)
            keys = transfer.get("curves")
            if (transfer.get("donor") != donor or not _text(transfer.get("source"))
                    or (role == "body" and transfer["source"] != plan[name]["from"])
                    or donor not in sources or transfer.get("sha256") != sources[donor]):
                raise ValueError("%s: missing or stale %s donor transfer for %s" % (mode, role, donor))
            if not isinstance(keys, dict) or not keys or (live is not None and not keys.items() & live[name].items()):
                raise ValueError("%s: no applied native curves from %s (%s)" % (mode, donor, role))
        item = review.get("modes", {}).get(mode)
        if not isinstance(item, dict) or item.get("clip") != name or not isinstance(item.get("corrections"), list):
            raise ValueError("%s: missing motion review or corrections for %s" % (mode, name))
        if item.get("playback") != ("synchronized-stock-1x-game-scale" if expected else "1x-game-scale"):
            raise ValueError("%s: missing game-speed playback review" % mode)
        _review(root, mode, item, review.get("author"), "pass")
        if name not in plan:
            path = root / "clips" / ("exception-%s.json" % mode.replace(":", "-"))
            if item.get("exception_sha256") != sha(path) or _record(path, mode)["author"] != review["author"]:
                raise ValueError("%s: stale no-donor exception review" % mode)
