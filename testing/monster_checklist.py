"""Build an offline reviewer checklist from monster.json and game/check.json."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from html import escape
from pathlib import Path
from urllib.parse import quote

from monster_check import wanted_modes


RENDERERS = ("hd", "legacy")


def expected_rows(monster):
    review = monster.get("mode_review", {})
    disabled = {}
    exclusions = review.get("disabled", {})
    modes = dict.fromkeys(monster["modes"])
    modes.update(dict.fromkeys(key for key in exclusions if ":" not in key))
    rows = {mode: mode for mode in wanted_modes(modes)}
    for mode, name in (("DT", "DT (death)"), ("DD", "DD (corpse)")):
        if mode in rows:
            rows[mode] = name

    steps = review.get("sequence_steps", {})
    skills = monster.get("skills", {})
    for skill in dict.fromkeys([*skills, *steps]):
        name = skills.get(skill, {}).get("name", f"skill {skill}")
        for step, description in steps.get(skill, {"0": ""}).items():
            key = f"SQ:{skill}:{step}"
            rows[key] = f"{key} ({name})" + (f" — {description}" if description else "")

    for key, reasons in exclusions.items():
        if key not in rows:
            raise ValueError(f"disabled evidence label {key!r} must be an uppercase mode or a declared sequence step")
        if isinstance(reasons, str):
            reasons = dict.fromkeys(RENDERERS, reasons)
        if not isinstance(reasons, dict) or not reasons or any(
            renderer not in RENDERERS or not isinstance(reason, str) or not reason.strip()
            for renderer, reason in reasons.items()
        ):
            raise ValueError(f"disabled {key!r} needs a reason for HD, Legacy, or both")
        disabled[key] = reasons
    return rows, disabled


def markdown(value):
    return escape(" ".join(str(value).splitlines()), quote=False).replace("|", "&#124;")


def capture_path(folder, name):
    if not isinstance(name, str) or not name or any(c in name for c in "/\\:") or name in {".", ".."}:
        raise ValueError("expected a capture filename in the renderer folder")
    path = folder / name
    if not path.resolve().is_relative_to(folder.parent.resolve() / folder.name):
        raise ValueError("capture resolves outside the renderer folder")
    return path


def capture_link(renderer, filename, label):
    return f"[{label}]({renderer}/{quote(filename)})"


def evidence_cell(game, renderer, key, check, disabled_reason):
    if disabled_reason:
        return f"Not applicable — {markdown(disabled_reason)}"
    if renderer not in check:
        return "Missing — renderer pass not recorded"
    results = check[renderer]
    capture = results.get("captured", {}).get(key)
    if capture is None:
        reason = results.get("missing_reasons", {}).get(key)
        if not reason:
            reason = "pass reported no capture" if key in results.get("missing", []) else "no capture listed"
        return f"Missing — {markdown(reason)}"
    if not isinstance(capture, dict):
        raise ValueError(f"check.json {renderer} capture for {key} must be an object")
    if any(entry.get("source", "live") != "live" for entry in (check, results, capture)):
        return "Missing — capture is not live evidence"
    try:
        path = capture_path(game / renderer, capture.get("crop"))
    except (OSError, ValueError) as exc:
        return f"Missing — {markdown(exc)}"

    crop = capture_link(renderer, path.name, "crop")
    try:
        data = path.read_bytes()
    except OSError:
        return f"Missing — cannot read {crop}"
    if hashlib.sha256(data).hexdigest() != capture.get("sha256"):
        return f"Missing — {crop} has no matching recorded SHA-256"
    try:
        from PIL import Image
    except ImportError as exc:
        raise ValueError("Pillow is required to check recorded PNGs") from exc

    try:
        with Image.open(io.BytesIO(data), formats=("PNG",)) as image:
            image.load()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return f"Missing — {crop} is not a readable PNG"

    links = [crop]
    if capture.get("full"):
        try:
            full = capture_path(game / renderer, capture["full"])
        except (OSError, ValueError):
            links.append("invalid full frame reference")
        else:
            links.append(capture_link(renderer, full.name, "full frame"))
    return "Verified — " + ", ".join(links)


def render_checklist(monster, game, *, build_sha=None, loader_version=None, monster_row=None):
    rows, disabled = expected_rows(monster)
    report = game / "check.json"
    has_report = report.is_file()
    check = json.loads(report.read_text(encoding="utf-8")) if has_report else {}
    for field in ("name", "unit"):
        if check.get(field) and monster.get(field) and check[field] != monster[field]:
            raise ValueError(f"check.json {field} does not match monster.json")

    provenance = (
        ("Build SHA", "build_sha", build_sha),
        ("Loader version", "loader_version", loader_version),
        ("Monster row", "monster_row", monster_row),
    )
    lines = [f"# Mode evidence for {markdown(monster['name'])}", ""]
    for label, key, value in provenance:
        recorded = check.get(key)
        if value is not None and recorded is not None and str(value) != str(recorded):
            raise ValueError(f"{label} does not match check.json")
        value = value if value is not None else recorded
        if value is None and key == "monster_row":
            value = monster["name"]
        lines.append(f"- **{label}** {markdown(value) if value is not None else 'unrecorded'}")
    lines += [f"- **Capture report** {'[check.json](check.json)' if has_report else 'unrecorded'}", "",
              "Verified cells have a matching, readable crop. Inspect the pose, unit, renderer and trace before signoff.",
              "", "| Mode or required step | HD | Legacy |", "| --- | --- | --- |"]
    for key, name in rows.items():
        cells = [evidence_cell(game, renderer, key, check, disabled.get(key, {}).get(renderer))
                 for renderer in RENDERERS]
        lines.append(f"| {markdown(name)} | {' | '.join(cells)} |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--monster", required=True, type=Path)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--build-sha")
    parser.add_argument("--loader-version")
    parser.add_argument("--monster-row")
    args = parser.parse_args(argv)
    game = args.work / "game"
    try:
        monster = json.loads(args.monster.read_text(encoding="utf-8"))
        checklist = render_checklist(monster, game, build_sha=args.build_sha, loader_version=args.loader_version,
                                     monster_row=args.monster_row)
        game.mkdir(parents=True, exist_ok=True)
        out = game / "checklist.md"
        out.write_text(checklist, encoding="utf-8")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.exit(1, f"monster_checklist: {exc}\n")
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
