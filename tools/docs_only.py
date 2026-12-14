"""Print true when every changed path on stdin is docs-only, so a CI gate can pass at once.

    git diff --no-renames --name-only <base> <head> | py -3 -I docs_only.py [--docs PAT ...] [--gate-input PAT ...]

A path is docs-only when it matches a docs pattern and no gate-input pattern. Docs patterns default to `*.md` (any
folder) and `docs/*`; each `--docs` adds one. A gate input (`--gate-input`, none by default) is a docs file the gate
reads, such as a deviation list, so a change to it still runs the gate. Patterns are fnmatch globs (`*` also matches
`/`), matched case-insensitively against `/`-separated paths. Empty input prints false: when unsure, the gate runs.

The file is standard library only and imports nothing from the toolkit, so CI can copy it from the base commit and run
it with `-I` (a PR then cannot make its own check pass). `docs_only(paths, docs, gate_inputs)` is the classifier.
"""
from __future__ import annotations

import argparse
import sys
from fnmatch import fnmatchcase

DEFAULT_DOCS = ("*.md", "docs/*")


def docs_only(paths, docs=DEFAULT_DOCS, gate_inputs=()):
    """True when paths is non-empty and every path is a docs path that is not a gate input."""
    docs = [d.lower() for d in docs]
    gate_inputs = [g.lower() for g in gate_inputs]
    paths = [p.strip().replace("\\", "/").lower() for p in paths if p.strip()]
    return bool(paths) and all(
        any(fnmatchcase(p, d) for d in docs) and not any(fnmatchcase(p, g) for g in gate_inputs) for p in paths
    )


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--docs", action="append", default=[], metavar="PAT", help="extra docs pattern (repeatable)")
    ap.add_argument("--gate-input", action="append", default=[], metavar="PAT",
                    help="docs path that still runs the gate (repeatable)")
    args = ap.parse_args(argv)
    print("true" if docs_only(sys.stdin.read().splitlines(), DEFAULT_DOCS + tuple(args.docs), args.gate_input)
          else "false")


if __name__ == "__main__":
    main()
