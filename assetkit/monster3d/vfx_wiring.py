"""Wire native SpawnVFX events and their preloads into an author export."""
import math
from pathlib import PurePosixPath


def asset(path, suffix):
    p = PurePosixPath(path)
    if not path.startswith("data/") or ".." in p.parts or "\\" in path or p.suffix.lower() != "." + suffix:
        raise ValueError(f"expected data/... .{suffix} path")
    return path


def wire_events(unit, timelines, specs, lengths, bones, host):
    """Merge named events in place. A spare slot can host a logical clip."""
    slots = {clip: slot for slot, clip in host.items()}
    seen = set()
    states = {}
    for spec in specs:
        clip = slots.get(spec["clip"], spec["clip"])
        state = spec.get("state", clip)
        name = spec["name"]
        if not name or not state or clip not in lengths or (state, name) in seen:
            raise ValueError("unknown clip, empty state/name or duplicate event")
        if states.setdefault(state, clip) != clip:
            raise ValueError("a timeline state cannot have two clips")
        seen.add((state, name))
        length = lengths[clip]
        start = float(spec.get("start", 0))
        duration = float(spec["duration"])
        if not duration > 0 or not 0 <= start <= length - duration + 1e-6:
            raise ValueError("VFX outside clip")
        bone = spec["bone"]
        if bone not in bones:
            raise ValueError(f"unknown attachment bone {bone}")
        offset = list(map(float, spec.get("offset", (0, 0, 0))))
        if len(offset) != 3 or not all(map(math.isfinite, offset)):
            raise ValueError("expected finite xyz offset")
        particle = asset(spec["particle"], "particles")
        paths = {"particles": [particle], "models": [asset(p, "model") for p in spec.get("models", [])],
                 "textures": [asset(p, "texture") for p in spec.get("textures", [])]}
        for doc in (unit, timelines):
            for group, items in paths.items():
                deps = doc.setdefault("dependencies", {}).setdefault(group, [])
                for path in items:
                    if not any(d["path"].lower() == path.lower() for d in deps):
                        deps.append({"path": path})
        line = timelines.setdefault("timelines", {}).setdefault(state, {
            "type": "AnimationTimeline", "name": state, "timeStep": 1 / 30})
        line["duration"] = length
        events = line.setdefault("animationEvents", [])
        events[:] = [e for e in events if (e["type"], e.get("name")) != ("SpawnVFX", name)]
        params = [
            ("VFXSource", "filename", particle), ("AttachToEntity", "attachToEntity", True),
            ("BoneName", "boneName", bone), ("OrientationBoneName", "orientationBoneName", ""),
            ("TranslationOffset", "translationOffset", dict(zip("xyz", offset))),
            ("RotationOffset", "rotationOffset", dict.fromkeys("xyz", 0.0)),
            ("HardKillVFX", "hardKillOnTimeout", False)]
        events.append({"type": "SpawnVFX", "name": name, "eventTimestamp": start,
                       "duration": duration, "isCritical": False,
                       "eventParams": [{"type": kind + "AnimationEventParameter",
                                        "name": "SpawnVFX_Track_eventParams_" + key + "001",
                                        "parameterName": key, "value": value}
                                       for kind, key, value in params]})
        events.sort(key=lambda e: e.get("eventTimestamp", 0))


def check_events(unit, timelines, specs, lengths, host):
    """Verify both preload lists and the configured events against the staged native clips."""
    expected = {}
    wire_events({}, expected, specs, lengths, {s["bone"] for s in specs}, host)
    for doc in (unit, timelines):
        for group, items in expected["dependencies"].items():
            have = {d["path"].lower() for d in doc["dependencies"].get(group, [])}
            if any(d["path"].lower() not in have for d in items):
                raise ValueError(f"missing VFX {group} dependency")
    for state, line in expected["timelines"].items():
        actual = timelines["timelines"].get(state)
        if not actual or not math.isclose(actual["duration"], line["duration"], abs_tol=1e-6):
            raise ValueError(f"missing or mistimed VFX timeline {state}")
        for event in line["animationEvents"]:
            matches = [e for e in actual["animationEvents"]
                       if e["type"] == "SpawnVFX" and e.get("name") == event["name"]]
            if matches != [event]:
                raise ValueError(f"incorrect SpawnVFX event in {state}")
