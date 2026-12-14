"""Local frame reuse for opt-in monster clip previews."""
import hashlib
import json
import os
import shutil
import sys
import tempfile
from importlib import metadata
from pathlib import Path

from assetkit.monster3d.run import sha
from assetkit.view import gr2


def key(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def tool_key():
    root = Path(__file__).resolve().parents[1]
    sources = [*root.glob("*.py"), *root.glob("view/*.py"), *root.glob("view/*.wgsl"),
               *root.glob("formats/*.py"), *Path(__file__).parent.glob("*.py")]
    versions = {}
    for name in ("numpy", "pillow", "wgpu"):
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = None
    environment = {k: v for k, v in os.environ.items() if k.startswith(("WGPU_", "VK_", "MESA_"))}
    return key([sys.version, versions, environment, {p.relative_to(root).as_posix(): sha(p) for p in sources}])


def animation_keys(data):
    """Hash each clip's inputs to gr2.load_clips, including every candidate track group."""
    from assetkit.formats.d2r_model import Obj, Variant

    def unpack(o):
        if isinstance(o, Obj):
            return o.f
        if isinstance(o, Variant):
            return o.obj
        raise TypeError(type(o).__name__)

    _, tree = gr2.load_tree(data)
    return {
        a["Name"]: hashlib.sha256(json.dumps([
            a["Duration"],
            [[[t["Name"], t["PositionCurve"], t["OrientationCurve"], t["ScaleShearCurve"]]
              for t in g["TransformTracks"]] for g in a["TrackGroups"]],
        ], default=unpack).encode()).hexdigest()
        for a in tree["Animations"]
    }


def read_json(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def write_json(path, value):
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        draft = Path(tmp) / "json"
        draft.write_text(json.dumps(value), encoding="utf-8")
        draft.replace(path)


class Frames:
    def __init__(self, root, fs):
        self.root, self.fs = root, fs
        self.tool = tool_key()
        self.files = {}
        self.parsed = {}
        root.mkdir(parents=True, exist_ok=True)

    def digest(self, path):
        if path not in self.files:
            self.files[path] = sha(path)
        return self.files[path]

    def animation(self, path):
        raw = self.digest(path)
        if raw not in self.parsed:
            index = self.root / ("animation-" + key([self.tool, raw]) + ".json")
            entry = read_json(index)
            clips = entry.get("clips")
            if not isinstance(clips, dict) or entry.get("digest") != key(clips):
                data = path.read_bytes()
                if hashlib.sha256(data).hexdigest() != raw:
                    raise RuntimeError("animation changed during review: %s" % path)
                try:
                    clips = animation_keys(data)
                except TypeError:
                    # Unknown Granny value: any edit to this file must invalidate its clips.
                    clips = {name: raw for name in gr2.load_clips(data)}
                write_json(index, {"clips": clips, "digest": key(clips)})
            self.parsed[raw] = clips
        return self.parsed[raw]

    def inputs(self, trace, clip):
        resolved = {}
        for logical, need in trace.items():
            hit = self.fs.resolve(logical)
            if hit is None:
                resolved[logical] = None
            elif need is True or need is None:
                resolved[logical] = True
            elif logical.endswith("/combined.animations"):
                resolved[logical] = [self.animation(hit.path).get(clip)]
            else:
                resolved[logical] = self.digest(hit.path)
        return resolved

    def restore(self, args, clip, out, names):
        entry = read_json(self.root / (args + ".json"))
        frames, inputs = entry.get("frames"), entry.get("inputs")
        if not isinstance(frames, dict) or set(frames) != names or not isinstance(inputs, dict) or not inputs:
            return False
        source = self.root / key(entry)
        if (self.inputs(inputs, clip) != inputs
                or not all((source / n).is_file() and sha(source / n) == h for n, h in frames.items())):
            return False
        out.mkdir(parents=True, exist_ok=True)
        for n in names:
            shutil.copyfile(source / n, out / n)
        return True

    def save(self, args, clip, out, names, frames):
        traces = [read_json(out / ("f%02d.metrics.json" % i)).get("input_hashes") for i in range(frames)]
        trace = traces[0]
        if not isinstance(trace, dict) or not trace or any(t != trace for t in traces):
            return
        # Tie the cache to the bytes the batch process read. If an edit raced the render, leave the entry unpublished.
        for logical, value in trace.items():
            hit = self.fs.resolve(logical)
            now = sha(hit.path) if hit and isinstance(value, str) else True if hit else None
            if now != value or (hit and isinstance(value, str) and self.digest(hit.path) != now):
                return
        entry = {"inputs": self.inputs(trace, clip), "frames": {n: sha(out / n) for n in names}}
        dest = self.root / key(entry)
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            draft = Path(tmp) / "frames"
            draft.mkdir()
            for n in names:
                shutil.copyfile(out / n, draft / n)
            try:
                draft.rename(dest)
            except OSError:
                if not dest.is_dir():
                    raise
                # A corrupt payload is repaired before the index is published.
                for n in names:
                    (draft / n).replace(dest / n)
        write_json(self.root / (args + ".json"), entry)
