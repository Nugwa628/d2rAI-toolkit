"""Record a verified source build and unlock its stopped test slot."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path

import force_ds1
import game_slots
import release_install
import testing_config as tc


def finish(cfg: tc.Config, n: int, sha: str, kind: str, evidence: str, owner: str) -> Path:
    """Record the lane's verification evidence before releasing its manual lock."""
    n = release_install.check_slot(cfg, n, owner)
    if not re.fullmatch(r"[0-9a-f]{40}", sha) or kind not in ("candidate", "merged") or not evidence.strip():
        raise game_slots.SlotError("give a full Git SHA, candidate or merged, and installed-file evidence")
    if Path(release_install.state_file(cfg, n)).exists():
        raise game_slots.SlotError("a release test has pending restore state; use release_install.py restore")
    lvlprest = Path(cfg.slot_dir(n)) / force_ds1.rel_path(cfg.mod_folder())
    if os.path.lexists(lvlprest.with_name(lvlprest.name + force_ds1.BACKUP_SUFFIX)):
        raise game_slots.SlotError("a DS1 override is still present; run force_ds1.py --reset")
    problems = game_slots.savepath_problems(cfg, n)
    if problems:
        raise game_slots.SlotError("; ".join(problems))

    run = Path(cfg.run_dir(owner))
    run.mkdir(parents=True, exist_ok=True)
    receipt = run / f"slot-{n}-retained.json"
    record = {"slot": n, "mod": cfg.mod_folder(), "owner": owner, "sha": sha, "kind": kind, "evidence": evidence}
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=run, delete=False) as f:
            temp = Path(f.name)
            json.dump(record, f, indent=2)
            f.write("\n")
        temp.replace(receipt)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)

    ok, message = game_slots.release(cfg, n, owner, manual=True)
    if not ok:
        raise game_slots.SlotError(message)
    return receipt


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    tc.add_config_arg(ap)
    ap.add_argument("--slot", type=int, default=tc.env_slot(), help="slot number (default MODKIT_SLOT)")
    ap.add_argument("--sha", required=True, help="full SHA of the verified installed source build")
    ap.add_argument("--kind", required=True, choices=("candidate", "merged"))
    ap.add_argument("--evidence", required=True, help="installed-file verification or the path to the run evidence")
    a = ap.parse_args(argv)
    try:
        owner = tc.env_run()
        if not owner or a.slot is None:
            raise game_slots.SlotError("set MODKIT_RUN and pass --slot N or set MODKIT_SLOT")
        receipt = finish(tc.load(a.config), a.slot, a.sha, a.kind, a.evidence, owner)
    except (tc.ConfigError, game_slots.SlotError, release_install.ReleaseError, OSError) as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    print(f"slot {a.slot} unlocked; retained {a.kind} {a.sha}; evidence: {receipt}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
