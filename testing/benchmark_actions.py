"""Compare separate driver invocations with batches against an already-running, locked offline game.

Start in town with the character idle and panels closed. The replay opens and closes panels only.
The exploratory case replays two groups separated by a screenshot checkpoint. For a live agent
comparison, inspect the first screenshot before choosing the second group.
"""

from __future__ import annotations

import argparse
import json
import shlex
import statistics
import subprocess
import sys
import time
from pathlib import Path

import game_ctl
import testing_config as tc


CASES = {
    "repetitive": (("key i", "shot {name}-inventory", "key i", "key c", "shot {name}-stats", "key c",
                    "key s", "shot {name}-skills", "key s", "key i", "key i"),),
    "exploratory-replay": (("key i", "shot {name}-inventory"),
                            ("key i", "key c", "shot {name}-stats", "key c")),
}


def replay(driver, slot, groups, name, *, config, batch):
    cli = [sys.executable, str(driver), "--config", config, "--slot", str(slot)]
    commands = []
    for group in groups:
        lines = [line.format(name=name) for line in group]
        if batch:
            commands.append((cli + ["run", "-"], "\n".join(lines)))
        else:
            commands.extend((cli + shlex.split(line), None) for line in lines)

    started = time.perf_counter()
    for command, script in commands:
        completed = subprocess.run(command, input=script, text=True, capture_output=True)
        if completed.returncode:
            raise RuntimeError(completed.stderr.strip() or completed.stdout.strip() or
                               f"driver exited {completed.returncode}")
    return {"active_s": round(time.perf_counter() - started, 3), "cli_invocations": len(commands)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path, required=True, help="game_ctl.py from the baseline checkout")
    parser.add_argument("--after-config", help="candidate testing TOML, defaulting to the same config as before")
    parser.add_argument("--slot", type=int, required=True)
    parser.add_argument("--trials", type=int, default=3)
    options = parser.parse_args()
    if options.trials < 1:
        parser.error("--trials must be positive")
    before = tc.load()
    after = tc.load(options.after_config) if options.after_config else before
    if (before.slot_dir(options.slot), before.lock_path(options.slot)) != (
            after.slot_dir(options.slot), after.lock_path(options.slot)):
        parser.error("both configs must refer to the same slot and lock")
    owner = tc.env_run()
    if not owner:
        parser.error("set MODKIT_RUN to the slot lock owner")
    game = game_ctl.Game(before, options.slot, owner=owner)
    game.require_lock()
    if not game.is_running():
        parser.error("start the game and enter town before running the benchmark")

    cases = {}
    candidate = Path(game_ctl.__file__).resolve()
    for case, groups in CASES.items():
        trials = {"before": [], "after": []}
        for trial in range(options.trials):
            # Alternate the order to reduce systematic cache and background-load effects.
            profiles = ("before", "after") if trial % 2 == 0 else ("after", "before")
            for profile in profiles:
                if profile == "before":
                    result = replay(options.before, options.slot, groups, f"{case}-before-{trial + 1}",
                                    config=before.source, batch=False)
                else:
                    result = replay(candidate, options.slot, groups, f"{case}-after-{trial + 1}",
                                    config=after.source, batch=True)
                trials[profile].append(result)
        cases[case] = {profile: {"median_active_s": statistics.median(t["active_s"] for t in values),
                                 "trials": values} for profile, values in trials.items()}
    print(json.dumps(cases, indent=2))


if __name__ == "__main__":
    main()
