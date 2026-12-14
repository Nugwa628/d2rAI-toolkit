"""Run the launcher's own validate-release on a staged dist/ (package_release.py --out) before anything is published.

github_release.py --assets runs the same check (same argument shape: the archives, then one --reused and every id) at
publish time; this one lets a build job fail before it uploads a large artifact.

    python release/release_validate.py DIST     (RESURRECTED_VALIDATE_RELEASE = the validate-release executable)

Passes release-manifest.json, feed.json, every 7z this release uploads (SHA256SUMS lists them: the new packs, or the one
schema-3 archive), and --reused for each pack of the manifest it does not upload: those stay on the earlier release
that published them, which packaging checked through the release API. The launcher then requires every pack to be
exactly one of the two, each given 7z to list exactly its members, and the feed to recommend this manifest. The complete
<Folder>-<version>.7z ([packs] complete_archive) is given too and checked as the complete archive."""
import json
import os
import subprocess
import sys
from pathlib import Path

VALIDATOR_ENV = "RESURRECTED_VALIDATE_RELEASE"  # same as github_release.VALIDATOR_ENV


def validator_args(dist: Path) -> list:
    man = json.loads((dist / "release-manifest.json").read_bytes())
    sums = [line.split("  ", 1)[1] for line in (dist / "SHA256SUMS").read_text("utf-8").splitlines() if line.strip()]
    given = [n for n in sums if n.endswith(".7z") and not n.endswith("-nexus.7z")]
    reused = [p["content_id"] for p in man.get("packs") or [] if f"pack-{p['content_id']}.7z" not in given]
    return [str(dist / "release-manifest.json"), str(dist / "feed.json"), *(str(dist / n) for n in given),
            *(["--reused", *reused] if reused else [])]


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    exe = os.environ.get(VALIDATOR_ENV)
    if len(argv) != 1 or not exe:
        print(__doc__, file=sys.stderr)
        return 2
    return subprocess.run([exe, *validator_args(Path(argv[0]))]).returncode


if __name__ == "__main__":
    sys.exit(main())
