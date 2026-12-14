# Game check: PR #<N>, issue #<N>

Read `AGENTS.md`, `d2r-in-game-testing` and the project's game-check doc; they own slot policy, character and procedure. Do not restate or change them, and do not implement or merge. Write this brief fresh for each PR; never copy another PR's brief.

Test: PR #<N>, issue #<N>, SHA `<full sha>`, slot `<slot>`, save `<save>`. Setup/console lines: `<lines>`, from [cheat-commands.md](../knowledge/cheat-commands.md) for the loader in use; confirm each line's successful acknowledgement while still in town, then, only if the check needs another level and the slot permits it, leave with bare `goto <level>`. If a line is refused or unacknowledged, stay in town and report FAIL.

HEAD: test exactly `<full sha>`. If the PR head moves, do not reinstall or rerun; finish on this sha and report. The orchestrator decides re-checks.

TOOLKIT: use the commit in the tested head's `toolkit.version`; resolve it from that file, never from a hard-coded sha or path.

INSTALL NOTE: `<project-specific facts, e.g. "install never builds maps; a missing map-cache key is harmless", or none>`.

## Already proven statically (do not re-prove)

`<reference-DLL disassembly match, native host checks, signature uniqueness, table gate>`. The run proves only the rest.

## Proof steps (this PR's own code paths only)

Group predictable setup and proof actions into one tool call per sequence. Use the execution controls in
`d2r-in-game-testing` and inspect a screenshot when it determines the next action.

1. `<action>`. Pass: `<the one observation that passes>`.

Pass/fail on asserts counts only this PR's paths and combat. Known pre-existing asserts, noted and not failed: `<issue numbers, or none>`.

Combat checks: keep god mode with `cheat mongod 0`; turn debug on with `debug_mode` first; freeze the target (`cheat monfreeze 1`); spawn only the one weapon or item needed by console command (no save edits, no full gear); read exact numbers from the debug Combat Log (`game_ctl copylog`); hold buttons with `game_ctl hold`; confirm charges and states on a zoomed screenshot.

RUNS: one. Stop after it, pass or fail; never repeat a pass.

STOP: proof done, `<N>` minutes without progress, or any crash. Then stop only your own PIDs through `game_ctl`, remove lane-owned temporary overrides, and follow [the project's closeout policy](../docs/testing.md#close-out-a-test-build). Where the project retains verified source builds, record the actual installed SHA and whether it is a candidate or merged. Verify the slot is unlocked and report.

REPORT: one PR comment in words: PASS/FAIL, SHA tested, one line per step with its evidence, crash yes/no, and short findings (what worked or failed in the harness). Send the verdict straight to the orchestrator, not only in a batched done report, then end the turn; never wait for further instructions.
