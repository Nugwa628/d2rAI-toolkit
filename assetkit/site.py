"""The site adapter of assetkit: every place, folder and lock rule comes from one config file, never from the code.

assetkit's modules ask this module (through `adapter()`) where things are: the game folder whose CASC storage is read, the
CASC cache, the art store for large outputs, the work folder for renders, the mod's classic files and built data,
and which lock file means "a game run is using this game folder, do not read its CASC storage now".

Where the config is looked for:
  1. the environment variable ASSETKIT_CONFIG (a .toml or .json file; the old HDKIT_CONFIG still works, deprecated)
  2. ./assetkit.toml in the current folder, else the old ./hdkit.toml (deprecated)
  3. none: the defaults below (a work folder under the home folder, no game, no locks)
Copy `assetkit/assetkit.example.toml` to `assetkit.toml` and edit it. Relative paths are relative to the config file; `~` and
$ENV / %ENV% are expanded.

A project that wants its own rules can still put a module `assetkit_site` (old name `hdkit_site`) on sys.path: `adapter()` returns it instead of this
module, and it must offer the same functions (store_root, signoff_settings, casc_game_dir, casc_cache_dir,
casc_cache_gb, casc_seeds, casc_opener, game_dir_free; optional: work_root, mod_classic, d2r_extract, mod_data,
preset_subdir, rounds_dir, forbidden_roots).

This module only reads its config and does path math. It never writes a file and never touches a game.
"""
from __future__ import annotations

import copy
import glob
import importlib
import json
import os
import re
from pathlib import Path
from assetkit._compat import env_get, legacy_dir

ENV_CONFIG = "ASSETKIT_CONFIG"
DEFAULT_FILE = "assetkit.toml"
OLD_FILE = "hdkit.toml"         # deprecated name, read when assetkit.toml is missing

DEFAULTS: dict = {
    "paths": {
        "work": "~/assetkit-work",     # renders, map working copies, sign-off evidence, the CASC cache (default)
        "art_store": "",            # content-addressed store for large outputs ("" = none, outputs stay where written)
        "rounds": "",               # folder of review rounds for the map page (default <work>/rounds)
    },
    "game": {
        "dir": "",                  # a D2R folder whose CASC storage is read (best a test copy; read only, never written)
        "casc_cache": "",           # default <work>/cache/casc
        "casc_cache_gb": 4.0,
        "casc_seeds": [],           # read-only folders with game files extracted earlier (looked at before CASC)
        "casclib": "",              # CascLib library (CascLib.dll / libcasc.so); default: modkit's (MODKIT_CASCLIB)
    },
    "locks": {},                    # game folder -> the lock file (or glob) a test run holds while it uses that folder
    "mod": {
        "classic": "",              # the mod's classic files: a folder holding data/global/tiles and data/global/excel
        "data": "",                 # the built mod's data folder (holding hd/...), e.g. <project>/out/data
        "d2r_extract": "",          # D2R's own extracted files (holding data/global/...); default modkit's d2r-data/<build>
        "preset_subdir": "",        # the build moves the mod's own map presets to hd/env/preset/<subdir>/<map>.json
    },
    "signoff": {},                  # assetkit.signoff settings (see assetkit/signoff/config.py), merged over its defaults
}

_cache: dict = {}


def _expand(s: str) -> str:
    s = os.path.expandvars(os.path.expanduser(str(s)))
    return re.sub(r"%([A-Za-z_][A-Za-z0-9_]*)%", lambda m: os.environ.get(m.group(1), m.group(0)), s)


def merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def config_path(env=None, cwd=None) -> str | None:
    env = os.environ if env is None else env
    path = env_get(ENV_CONFIG, environ=env)
    if path:
        return path
    for name in (DEFAULT_FILE, OLD_FILE):
        p = Path(cwd or os.getcwd()) / name
        if p.is_file():
            return str(p)
    return None


def read_file(path: str) -> dict:
    text = Path(path).read_text(encoding="utf-8")
    if str(path).lower().endswith(".json"):
        return json.loads(text)
    import tomllib
    return tomllib.loads(text)


def load(path: str | None = None, refresh: bool = False) -> dict:
    """The merged config: DEFAULTS, then the file. `_base` holds the folder relative paths are resolved against."""
    path = path or config_path()
    key = path or ""
    if key in _cache and not refresh:
        return _cache[key]
    data = merge(DEFAULTS, read_file(path) if path else {})
    data["_base"] = str(Path(path).resolve().parent) if path else os.getcwd()
    data["_source"] = path
    _cache[key] = data
    return data


def _path(value, cfg=None) -> str:
    """'' stays ''; otherwise expanded and made absolute against the config file's folder."""
    if not value:
        return ""
    cfg = cfg or load()
    p = Path(_expand(value))
    return str(p if p.is_absolute() else Path(cfg["_base"]) / p)


def adapter():
    """A project's own `assetkit_site` (else the old `hdkit_site`) module when one is importable, else this module."""
    for name in ("assetkit_site", "hdkit_site"):
        try:
            return importlib.import_module(name)
        except ImportError:
            pass
    import sys
    return sys.modules[__name__]


# ---- places --------------------------------------------------------------------------------------------------------------

def work_root() -> str:
    w = _path(env_get("ASSETKIT_WORK") or load()["paths"]["work"])
    if w == _path(DEFAULTS["paths"]["work"]):     # the default: a work folder made before the rename is still used
        w = str(legacy_dir(w, Path(w).with_name("hdkit-work")))
    return w


def store_root() -> str:
    return _path(load()["paths"]["art_store"])


def rounds_dir() -> str:
    return _path(load()["paths"]["rounds"]) or str(Path(work_root()) / "rounds")


def mod_classic() -> str:
    return _path(load()["mod"]["classic"])


def mod_data() -> str:
    return _path(load()["mod"]["data"])


def preset_subdir() -> str:
    return str(load()["mod"]["preset_subdir"] or "").strip("/")


def d2r_extract() -> str:
    """D2R's own extract: the config's, else modkit's cache d2r-data/<newest build> (python -m modkit fetches into it)."""
    p = _path(load()["mod"]["d2r_extract"])
    if p:
        return p
    root = Path(os.environ.get("MODKIT_CACHE") or Path(__file__).resolve().parents[1] / "d2r-data")
    builds = sorted((d for d in root.glob("*") if d.is_dir()), key=lambda d: d.name) if root.is_dir() else []
    return str(builds[-1]) if builds else ""


def forbidden_roots() -> list:
    """Folders a map working copy may never be made in or written to: the game folder, the CASC cache and seeds, the
    extracts and the art store (edits go to the work folder only)."""
    cfg = load()
    out = [_path(cfg["game"]["dir"]), casc_cache_dir(), store_root(), mod_classic(), d2r_extract()]
    out += [_path(s) for s in cfg["game"]["casc_seeds"]]
    out += [env_get(key) for key in ("ASSETKIT_CASC_GAME", "ASSETKIT_CASC_CACHE", "MODKIT_GAME")]
    return [p for p in out if p]


def writable_path(path, roots=()) -> Path:
    """Resolve an offline output and refuse configured game, extract and asset-source paths."""
    resolved = Path(path).resolve()
    protected = forbidden_roots()
    custom = adapter()
    custom_roots = getattr(custom, "forbidden_roots", None)
    if custom_roots and custom_roots is not forbidden_roots:
        protected += list(custom_roots())
    protected += [getattr(root, "game_dir", None) if hasattr(root, "find") else root for _, root in roots]
    if any(resolved.is_relative_to(Path(root).resolve()) for root in protected if root):
        raise PermissionError(f"refusing to write {resolved}: a protected game or asset-source path")
    return resolved


# ---- slot locks ----------------------------------------------------------------------------------------------------------

def _same_dir(a, b) -> bool:
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def locks_of(game_dir) -> list:
    """The held locks of this game folder: [locks] maps a folder to its lock, and other folders' locks do not count."""
    locks = load()["locks"]
    if locks.get("globs"):
        raise RuntimeError("assetkit.toml [locks] globs was removed: map each game folder to its own lock, "
                           'e.g. "D:/d2r-slots/slot-5" = "~/modkit-runs/game.lock.5" (see assetkit/assetkit.example.toml)')
    return [p for d, g in locks.items() if g and d != "globs" and _same_dir(_path(d), game_dir) for p in glob.glob(_path(g))]


# ---- in-game sign-off ----------------------------------------------------------------------------------------------------

def signoff_settings() -> dict:
    s = copy.deepcopy(load()["signoff"])
    s.setdefault("runs_root", str(Path(work_root()) / "signoff"))
    if store_root():
        s.setdefault("art_store", store_root())
    return s


# ---- CASC on demand (assetkit.view.casc.from_site) --------------------------------------------------------------------------

def casc_game_dir() -> str:
    g = env_get("ASSETKIT_CASC_GAME") or _path(load()["game"]["dir"])
    if not g:
        raise RuntimeError("no game folder for CASC reads: set [game] dir in assetkit.toml (or ASSETKIT_CASC_GAME)")
    return g


def casc_cache_dir() -> str:
    return _path(load()["game"]["casc_cache"]) or str(Path(work_root()) / "cache" / "casc")


def casc_cache_gb() -> float:
    return float(load()["game"]["casc_cache_gb"])


def casc_seeds() -> list:
    return [p for p in (_path(s) for s in load()["game"]["casc_seeds"]) if p and Path(p).is_dir()]


def casc_opener(game_dir):
    """Use this fork's Windows CASC wrapper. Other platforms can supply a site adapter."""
    if os.name != "nt":
        raise RuntimeError("CASC needs the Windows toolkit or a custom site opener; use an extracted asset root")
    lib = _path(load()["game"]["casclib"])
    if lib:
        os.environ.setdefault("MODKIT_CASCLIB", lib)
    from modkit import casc
    return casc.Storage(game_dir)


def game_dir_free(game_dir) -> bool:
    """No run holds this game folder: its own lock file does not exist."""
    return not locks_of(game_dir)
