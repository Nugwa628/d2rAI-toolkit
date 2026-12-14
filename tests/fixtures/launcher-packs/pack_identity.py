"""Reference implementation of the pack content identity and the pack rules of
docs/specs/release-packs.md, plus a self-check of the fixtures in this folder.

    py -3 pack_identity.py     check every fixture here; prints one line per fixture, exits 1 on any mismatch

It only covers the pack rules and the few schema-3 rules the invalid fixtures here exercise. The full
schema-3 rules stay with the launcher (ReleaseManifest::parse) and the toolkit's catalog_problems.
"""
import hashlib
import json
import re
import sys
from pathlib import Path

HEADER = b"d2r-pack-content-v1\n"
MAX_ASSET_SIZE = 2 * 1024 ** 3  # GitHub's per-asset limit; an archive must be smaller
NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
HEX64 = re.compile(r"[0-9a-f]{64}")


def canonical(files) -> bytes:
    """The bytes the content identity hashes: header, then one `path TAB size TAB sha256 LF` line per file,
    sorted by the UTF-8 bytes of the path (Python str order is code point order, the same thing)."""
    rows = sorted(files, key=lambda f: f["path"].encode("utf-8"))
    return HEADER + b"".join(f"{f['path']}\t{int(f['size'])}\t{f['sha256'].lower()}\n".encode("utf-8") for f in rows)


def content_id(files) -> str:
    return hashlib.sha256(canonical(files)).hexdigest()


def placeholder(size, sha) -> bool:
    return not isinstance(size, int) or size <= 0 or not isinstance(sha, str) or not HEX64.fullmatch(sha.lower()) \
        or set(sha) == {"0"}


def unsafe(path: str) -> bool:
    parts = path.split("/")
    return not path or path.startswith("/") or "\\" in path or ":" in path or any(p in ("", ".", "..") for p in parts)


def problems(m: dict) -> list:
    """Rule ids (the invalid fixtures' file names) this manifest breaks, in check order; [] when it passes."""
    out = []
    files = m.get("files", [])
    seen = set()
    for f in files:
        if unsafe(f["path"]):
            out.append("unsafe-path")
        elif f["path"].upper() in seen:
            out.append("duplicate-path")
        seen.add(f["path"].upper())
    archive = m.get("archive")
    if m["schema_version"] == 3:
        return out + (["schema-3-with-packs"] if "packs" in m or any("pack" in f for f in files) else [])
    if "packs" not in m:
        return out + ["packs-missing"]
    packs = m["packs"]
    if not packs:
        return out + ["packs-empty"]
    members = [[] for _ in packs]
    for f in files:
        if "pack" not in f:
            out.append("pack-missing")
        elif type(f["pack"]) is not int or not 0 <= f["pack"] < len(packs):
            out.append("pack-unknown")
        else:
            members[f["pack"]].append(f)
    names = [p["name"] for p in packs]
    for i, p in enumerate(packs):
        a, cid = p["archive"], p.get("content_id")
        if not isinstance(p["name"], str) or not NAME.fullmatch(p["name"]):
            out.append("pack-name-invalid")
        if names.index(p["name"]) != i:
            out.append("pack-name-duplicate")
        if not members[i]:
            out.append("pack-empty")
            continue
        if not isinstance(cid, str) or set(cid) == {"0"}:
            out.append("content-id-placeholder")
        elif cid != content_id(members[i]):  # a string compare: uppercase is a mismatch
            out.append("content-id-mismatch")
        if a.get("format") != "7z":
            out.append("pack-format")
        if not a["url"].startswith("https://github.com/"):  # shortcut: stricter than the spec's HTTPS rules; never port it, use the full rules
            out.append("pack-url-not-https")
        elif "?" in a["url"] or "#" in a["url"] or not a["url"].endswith(f"/pack-{cid}.7z"):  # byte for byte
            out.append("pack-asset-name")
        if placeholder(a.get("size"), a.get("sha256")):
            out.append("pack-archive-placeholder")
        elif a["size"] >= MAX_ASSET_SIZE:
            out.append("pack-too-large")
        if a.get("file_count") != len(members[i]) or a.get("total_size") != sum(f["size"] for f in members[i]):
            out.append("pack-totals")
    if archive is not None:
        if archive.get("file_count") != len(files) or archive.get("total_size") != sum(f["size"] for f in files):
            out.append("archive-totals")
        if isinstance(archive.get("size"), int) and archive["size"] >= MAX_ASSET_SIZE:
            out.append("archive-too-large")
    return out


def listing_problems(m: dict, pack: str, rows: list) -> list:
    """How a pack archive's listing (kind, size, path) differs from its exact membership under the one top folder."""
    top = m["install_root"].split("/")[1]
    i = [p["name"] for p in m["packs"]].index(pack)
    want = {f"{top}/{f['path']}": f["size"] for f in m["files"] if f["pack"] == i}
    dirs = {top} | {p[:j] for p in want for j in range(len(p)) if p[j] == "/"}
    out = []
    for kind, size, path in rows:
        if unsafe(path) or path.startswith("\\") or (len(path) > 1 and path[1] == ":"):
            out.append("listing-unsafe")
        elif kind == "D":
            if path not in dirs:
                out.append("listing-unlisted")
        elif path not in want:
            out.append("listing-unlisted")
        elif want.pop(path) != size:
            out.append("listing-size")
    return out + ["listing-missing"] * len(want)


def read_listing(path: Path) -> list:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            kind, size, _sha, p = line.split("\t")
            rows.append((kind, int(size) if size else None, p))
    return rows


def main() -> int:
    here = Path(__file__).resolve().parent
    load = lambda p: json.loads(p.read_bytes())
    bad = 0

    def report(name, ok, detail=""):
        nonlocal bad
        bad += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {name}{': ' + detail if detail else ''}")

    for v in load(here / "identity-vectors.json")["vectors"]:
        got_c, got = canonical(v["files"]).decode("utf-8"), content_id(v["files"])
        report(f"vector {v['name']}", got_c == v["canonical"] and got == v["content_id"], got)
    for p in sorted((here / "valid").glob("*.json")):
        m = load(p)
        if "products" in m:
            ptr = m["products"][0]["recommended"]
            target = here / "valid" / p.name.replace("feed-", "")
            raw = target.read_bytes()
            ok = ptr["manifest_size"] == len(raw) and ptr["manifest_sha256"] == hashlib.sha256(raw).hexdigest()
            report(f"valid/{p.name} -> {target.name}", ok)
            continue
        report(f"valid/{p.name}", not problems(m), ", ".join(problems(m)))
    for p in sorted((here / "invalid").glob("*.json")):
        got = problems(load(p))
        report(f"invalid/{p.name}", got[:1] == [p.stem.split("_")[0]], ", ".join(got) or "passed")
    for p in sorted((here / "listings").glob("*.tsv")):
        release, pack, case = p.stem.split(".")
        got = listing_problems(load(here / "valid" / f"sequence-{release}.json"), pack, read_listing(p))
        report(f"listings/{p.name}", got == [] if case == "ok" else got[:1] == [f"listing-{case.split('_')[0]}"], ", ".join(got))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
