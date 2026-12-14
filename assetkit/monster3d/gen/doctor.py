"""`gen doctor`: which configured image and mesh providers are usable on this machine.

For each adapter in gen.MESH and gen.IMAGE it checks what the adapter needs, from `[monster3d.gen]`: the local
models' interpreter, repository and weights paths (each set and present), `codex` on PATH or configured for the codex
adapter, `files_dir` for the files adapter (optional: it also takes a direct image path). It runs nothing and loads no model. The adapter `[monster3d.gen]` picks
(mesh / image, else the first) is marked. Nothing fails: it reports, the agent chooses.
"""
from __future__ import annotations

import importlib
import shutil
from pathlib import Path


def needs(name: str, kind: str) -> list:
    """The settings keys one adapter needs (its module's _KEYS), or the codex / files ones."""
    from assetkit.monster3d import gen
    if kind == "image" and name == "codex":
        return ["codex"]
    if kind == "image" and name == "files":
        return ["files_dir"]
    mod = importlib.import_module("assetkit.monster3d.gen." + (gen.MESH if kind == "mesh" else gen.IMAGE)[name])
    return list(getattr(mod, "_KEYS", ()))


def check(name: str, kind: str, cfg: dict, which=shutil.which) -> list:
    """[(key, value or None, problem or "")] for one adapter."""
    rows = []
    for k in needs(name, kind):
        v = cfg.get(k)
        if k == "codex":                         # a configured name or path, resolved like the adapter runs it
            exe = which(str(v or "codex")) or (str(v) if v and Path(v).exists() else None)
            rows.append((k, exe or v, "" if exe else "not on PATH and not configured"))
        elif not v and k == "files_dir":
            rows.append((k, None, ""))           # optional: gen image PATH OUT --adapter files takes a direct path
        elif not v:
            rows.append((k, None, "not set"))
        else:
            rows.append((k, str(v), "" if Path(v).exists() else "missing on disk"))
    return rows


def report(cfg: dict | None = None, which=shutil.which) -> list:
    """[(kind, adapter, selected, ok, rows)] for every adapter."""
    from assetkit.monster3d import gen
    cfg = gen.settings() if cfg is None else cfg
    out = []
    for kind, table in (("image", gen.IMAGE), ("mesh", gen.MESH)):
        pick = cfg.get(kind) or next(iter(table))
        for name in table:
            rows = check(name, kind, cfg, which)
            out.append((kind, name, name == pick, all(not p for _k, _v, p in rows), rows))
    return out


def main() -> int:
    from assetkit.monster3d import gen
    for kind, name, sel, ok, rows in report():
        lic = gen.LICENCE.get(name)
        print("%-5s %-10s %s%s%s" % (kind, name, "usable" if ok else "NOT usable", "  (selected)" if sel else "",
                                     "  licence: " + lic if lic else ""))
        for k, v, p in rows:
            print("        %-18s %s%s" % (k, v or "-", "  <- " + p if p else ""))
    return 0
