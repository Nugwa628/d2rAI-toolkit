"""Reusable repository layout ratchet rules and baseline helpers (stdlib only).

Implements configurable checks for:
- Markdown file size and line-length caps (`oversized_markdown`, `long_markdown_lines`)
- Dangling repository paths in tracked text (`dangling_paths`)
- Docs missing from a Markdown index (`unindexed_docs`, `markdown_links`)
- Baseline diffing and pruning (`compare`, `prune`, `prune_file`, `scan`, `tracked`, `read_blob`)

A baseline JSON records accepted pre-existing violations. `compare(found, known)` fails on any new
violation and on any baseline entry that has been fixed until `prune` / `prune_file` drops it.
"""
from __future__ import annotations

import collections
import hashlib
import json
import posixpath
import re
import subprocess
from pathlib import Path
from typing import Callable, Iterable, Mapping, Sequence

MD_MAX_BYTES = 60_000  # Git blob bytes: one read stays under roughly 15k tokens
MD_MAX_LINE = 2_000
DEFAULT_TEXT_EXTS = (".md", ".py", ".ps1", ".yml", ".toml", ".cpp", ".h")
DEFAULT_PLACEHOLDER = re.compile(r"[A-Z][A-Z_]*")  # tools/NAME, tests/AI: words, not paths
LIST_GLUE = re.compile(r"[\s`\"',/]*(?:and|or)?[\s`\"',]*")
PUNCT = set("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")

Reader = Callable[[str], bytes]


def tracked(root: Path) -> list[str]:
    """Return all git-tracked relative paths under root (forward-slash separated)."""
    out = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, check=True).stdout
    return [f for f in out.decode("utf-8").split("\0") if f]


def read_blob(root: Path, relpath: str) -> bytes:
    """Read a file under root with CRLF normalized to LF (matches git blob bytes for text files)."""
    return (root / relpath).read_bytes().replace(b"\r\n", b"\n")


def make_reader(root: Path) -> Reader:
    """Return a reader bound to root for passing to rule functions."""
    return lambda relpath: read_blob(root, relpath)


def _markdown(
    files: Iterable[str],
    read: Reader,
    *,
    skip_prefixes: Sequence[str] = (),
    exempt: Iterable[str] = (),
):
    skip = tuple(skip_prefixes)
    exempt_set = set(exempt)
    for f in files:
        if f.endswith(".md") and (not skip or not f.startswith(skip)) and f not in exempt_set:
            yield f, read(f)


def oversized_markdown(
    files: Iterable[str],
    read: Reader,
    *,
    max_bytes: int = MD_MAX_BYTES,
    skip_prefixes: Sequence[str] = (),
    exempt: Iterable[str] = (),
) -> list[str]:
    """Tracked Markdown files larger than max_bytes (excluding skip_prefixes and exempt)."""
    return [f for f, raw in _markdown(files, read, skip_prefixes=skip_prefixes, exempt=exempt) if len(raw) > max_bytes]


def long_markdown_lines(
    files: Iterable[str],
    read: Reader,
    *,
    max_line: int = MD_MAX_LINE,
    skip_prefixes: Sequence[str] = (),
    exempt: Iterable[str] = (),
) -> list[str]:
    """Tracked Markdown lines longer than max_line bytes (excluding skip_prefixes and exempt).

    One entry per long line, keyed by its content hash so inserting other lines does not move it.
    Duplicate long lines in the same file receive a `#2`, `#3`, ... suffix.
    """
    out = []
    for f, raw in _markdown(files, read, skip_prefixes=skip_prefixes, exempt=exempt):
        seen = collections.Counter()
        for line in raw.split(b"\n"):
            if len(line) > max_line:
                key = f"{f}: {hashlib.sha1(line).hexdigest()[:12]}"
                seen[key] += 1
                out.append(key if seen[key] == 1 else f"{key} #{seen[key]}")
    return sorted(out)


def _module_member(p: str, fileset: set[str], read: Reader) -> bool:
    """Match `dir/mod.symbol` when `dir/mod.py` defines `def symbol`, `class symbol`, or `symbol =`."""
    m = re.fullmatch(r"(.+)\.(\w+)", p)
    return bool(m) and m[1] + ".py" in fileset and re.search(
        rf"^(?:def|class)\s+{m[2]}\b|^{m[2]}\s*=", read(m[1] + ".py").decode("utf-8", "replace"), re.M
    ) is not None


def dangling_paths(
    files: Sequence[str],
    read: Reader,
    *,
    root_folders: Sequence[str],
    foreign_repos: str | Sequence[str] = (),
    allowed_missing: Sequence[str] = (),
    skip_sources: Sequence[str] = (),
    skip_files: Iterable[str] = (),
    text_exts: Sequence[str] = DEFAULT_TEXT_EXTS,
    relative_prefixes: Sequence[str] = (),
    placeholder: re.Pattern[str] | str | None = DEFAULT_PLACEHOLDER,
) -> list[str]:
    """Repo paths named in tracked text that do not exist (unless marked as belonging to another repo)."""
    if not root_folders:
        return []
    path_re = re.compile(
        r"(?<![\w/.<>-])((?:" + "|".join(re.escape(f) for f in root_folders) + r")/[\w./<>{}*-]*[\w>}*])"
    )
    if isinstance(foreign_repos, str):
        repos_pat = foreign_repos
    else:
        repos_pat = "|".join(foreign_repos)
    if repos_pat:
        foreign_before = re.compile(rf"(?:{repos_pat})(?:'s)?(?:\s+own(?:\s+finder)?)?:?[\s\[`(\"=]*$", re.I)
        foreign_after = re.compile(rf"[`'\"]?\s*\(?(?:{repos_pat})#\d+", re.I)
    else:
        foreign_before = None
        foreign_after = None

    placeholder_re = re.compile(placeholder) if isinstance(placeholder, str) else placeholder
    skip_src = tuple(skip_sources)
    skip_set = set(skip_files)
    allowed = tuple(allowed_missing)
    exts = tuple(text_exts)
    rel_prefixes = tuple(relative_prefixes)

    fileset = set(files)
    prefixes = {f[:i] for f in files for i, c in enumerate(f) if c == "/"}
    out = set()
    for f in files:
        if (skip_src and f.startswith(skip_src)) or f in skip_set or not f.endswith(exts):
            continue
        for line in read(f).decode("utf-8", "replace").split("\n"):
            matches = list(path_re.finditer(line))
            prev_end, prev_foreign = 0, False
            for i, m in enumerate(matches):
                after = line[m.end():matches[i + 1].start() if i + 1 < len(matches) else len(line)]
                foreign = bool(
                    (foreign_before and foreign_before.search(line[:m.start()]))
                    or (foreign_after and foreign_after.match(after))
                    or (prev_foreign and LIST_GLUE.fullmatch(line[prev_end:m.start()]))
                )
                prev_end, prev_foreign = m.end(), foreign
                p = m.group(1).rstrip(".")
                if p in fileset or p in prefixes or any(c in p for c in "<>*{}") or (allowed and p.startswith(allowed)):
                    continue
                if placeholder_re and any(placeholder_re.fullmatch(part) for part in p.split("/")):
                    continue
                if any(f.startswith(rp) and (rp + p in fileset or rp + p in prefixes) for rp in rel_prefixes):
                    continue
                if p.endswith("_") and any(x.startswith(p) for x in fileset):
                    continue
                if foreign or _module_member(p, fileset, read):
                    continue
                out.add(f"{f}: {p}")
    return sorted(out)


def _skip_ws(s: str, i: int) -> int | None:
    """Spaces and tabs with at most one line ending (CommonMark 6.3); None at a blank line."""
    while i < len(s) and s[i] in " \t":
        i += 1
    if i < len(s) and s[i] == "\n":
        i += 1
        while i < len(s) and s[i] in " \t":
            i += 1
        if i < len(s) and s[i] == "\n":
            return None
    return i


def _inline_link(s: str, i: int) -> str | None:
    """The destination of an inline link whose '(' ends at s[i - 1], or None (CommonMark 0.31 6.3)."""
    i = _skip_ws(s, i)
    if i is None:
        return None
    out = []
    if s.startswith("<", i):  # <dest>: no line ending, no unescaped < or >
        i += 1
        while i < len(s) and s[i] != ">":
            if s[i] in "<\n":
                return None
            if s[i] == "\\" and i + 1 < len(s) and s[i + 1] in PUNCT:
                i += 1
            out.append(s[i])
            i += 1
        if i >= len(s):
            return None
        i += 1
    else:  # bare dest: no space or control character, parentheses balanced to any depth
        depth = 0
        while i < len(s) and not (s[i].isspace() or ord(s[i]) < 0x20 or s[i] == "\x7f"):
            if s[i] == "\\" and i + 1 < len(s) and s[i + 1] in PUNCT:
                i += 1
            elif s[i] == "(":
                depth += 1
            elif s[i] == ")":
                if depth == 0:
                    break
                depth -= 1
            out.append(s[i])
            i += 1
        if depth:
            return None
    j = _skip_ws(s, i)
    if j is not None and j > i and j < len(s) and s[j] in "\"'(":  # a title needs whitespace before it
        close = ")" if s[j] == "(" else s[j]
        j += 1
        while j < len(s) and s[j] != close:
            if s[j] == "\\":
                j += 1
            elif s[j] == "(" and close == ")":
                return None
            elif s[j] == "\n" and _skip_ws(s, j) is None:
                return None  # no blank line in a title
            j += 1
        if j >= len(s):
            return None
        i = j + 1
    i = _skip_ws(s, i)
    return "".join(out) if i is not None and i < len(s) and s[i] == ")" else None


def markdown_links(s: str) -> list[str]:
    """Destinations of inline links `[text](dest)` in s (not images); link text holds no bracket or newline."""
    found = []
    for m in re.finditer(r"(?<![!\\])\[(?:\\.|[^\[\]\\\n])*\]\(", s):
        dest = _inline_link(s, m.end())
        if dest is not None:
            found.append(dest)
    return found


def unindexed_docs(
    files: Iterable[str],
    read: Reader,
    *,
    index_path: str = "docs/README.md",
    docs_dir: str = "docs/",
    skip_prefixes: Sequence[str] = (),
) -> list[str]:
    """Markdown files under docs_dir (excluding index_path and skip_prefixes) not linked from index_path."""
    index = read(index_path).decode("utf-8", "replace")
    index = re.sub(r"`[^`\n]*`", "", re.sub(r"^```.*?^```", "", index, flags=re.M | re.S))  # code renders no link
    base_dir = posixpath.dirname(index_path)
    linked = {posixpath.normpath(posixpath.join(base_dir, d.split("#")[0])) for d in markdown_links(index)}
    skip = tuple(skip_prefixes)
    return sorted(
        f for f in files
        if f.startswith(docs_dir)
        and f.endswith(".md")
        and f != index_path
        and (not skip or not f.startswith(skip))
        and f not in linked
    )


def compare(
    found: Mapping[str, Iterable[str]],
    known: Mapping[str, Iterable[str]],
) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Return ({rule: new violations}, {rule: baseline entries no longer found})."""
    new = {k: sorted(set(v) - set(known.get(k, []))) for k, v in found.items()}
    fixed = {k: sorted(set(known.get(k, [])) - set(v)) for k, v in found.items()}
    return {k: v for k, v in new.items() if v}, {k: v for k, v in fixed.items() if v}


def prune(
    found: Mapping[str, Iterable[str]],
    known: Mapping[str, Iterable[str]],
) -> dict[str, list[str]]:
    """Return a copy of known with entries no longer present in found removed (preserving order)."""
    return {k: [v for v in vs if v in set(found.get(k, []))] for k, vs in known.items()}


def prune_file(baseline_path: Path, found: Mapping[str, Iterable[str]]) -> dict[str, list[str]]:
    """Drop fixed entries from baseline_path in place and return the pruned mapping."""
    known = json.loads(baseline_path.read_text(encoding="utf-8"))
    kept = prune(found, known)
    baseline_path.write_text(json.dumps(kept, indent=1) + "\n", encoding="utf-8")
    return kept


def scan(root: Path, rules: Mapping[str, Callable[[list[str], Reader], list[str]]]) -> dict[str, list[str]]:
    """Run all rules against the git-tracked files under root."""
    files = tracked(root)
    reader = make_reader(root)
    return {name: rule(files, reader) for name, rule in rules.items()}
