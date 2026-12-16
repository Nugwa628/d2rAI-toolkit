# <Monster> (<mod>#<issue>): handoff for <next phase>

Write this in the work folder at each phase handoff and before context fills. The next session reads it with the brief
and provenance. Toolkit main is `<commit>`. Replace every `<...>`; delete what does not apply.

## State

What is finished and what the owner approved
- **Texture for sprite rebuilds** — record approval date and revision.
- **Concept:** approved on <date> (`concept.approved`); sheets in `concept/`.
- **Mesh:** <generator, parts kept separate (head, weapon), cleanup done>.
- **Texture and material:** <baked from the generator / projected; calibrated against <native monster>>.
- **Rig and clips:** <rest pose, grip and thumb check, frame count/speed/event and HD timing, latest review grids>.
  Keep one row per mode and the [motion receipts](../docs/monster-authoring.md#motion-receipts). Replace these examples.

| Mode | Stock donor and source | Native channels | Authored corrections or compatibility gap | Independent playback |
|---|---|---|---|---|
| WL | skeleton1 / walk | pelvis, spine and legs from clips/report.json | unmatched extra arms hand-keyed, grip fitted | clips/review.json, synchronized stock and fitted walk at 1x game scale |
| S2 | no compatible clip | none | radial burrow needs six digging legs absent from candidate rigs | clips/exception-S2.json on burrow.gif before full set, final S2 in clips/review.json |

- **Game check:** <modes captured in HD and Legacy (`<work>/game/check.json`), or not run yet>.

| What | Where |
|---|---|
| Working blend | `<work>/master.blend` (backups `<...>`) |
| Build scripts for this monster | `<work>/src/` |
| Provenance | `<work>/provenance.md` (read it first: every decision and its reason) |
| Latest review renders | `<work>/review/<n>/` (look.png and look.json, clip grids and GIFs) |
| Export and stage | Final `<work>/export/`, `<work>/stage/overlay`; scratch preview `<work>/preview-export/<n>/` when used |
| Mod worktree and branch | `<path>`, branch `<branch>` from `<base>`, <committed / uncommitted> |

## Process steps owed

Carry these across every context summary: a summary keeps the task list and drops the process (the Lucion run lost
them and repeated the Leoric misses). Tick what is done for the current round, by date.
- [ ] Author read the clip resolver output and inspected the frames targeted by this round.
- [ ] Look review by a fresh agent after the first `review look` ([the look review](../docs/monster-authoring.md#the-look-review)).
- [ ] Fresh reviewer read each supplied grid at full size after clip changes and checked current evidence before the
  game check. Author answered the notes in provenance.
- [ ] Owner received the GIF preview after the corresponding review and response, if shown this round.
- [ ] Fresh agent passed current motion before export and integration. Record holds and repeat review after edits.

## Owner rules in force

The owner's words that still bind this run, one per line (hold and grip, clips the owner approved, branch and PR
target, slots allowed for game runs, what not to run again). Quote them, do not paraphrase them.
- <rule>

## Known issues

For each open issue, name the clip, facing, frame or time, and evidence path. Record which fix attempts were used,
what each changed, and what remains open after the two-attempt limit.

## Next steps

1. <step>, with the command or file.
2. Reusable scripts written on the way become toolkit tools in their own PR (`assetkit/monster3d`, a test, a line in
   `docs/monster-fidelity-tools.md`); tuning for this monster stays in `src/`.
3. Game check in a permitted slot, then the mod PR with "Refs <mod>#<issue>"; toolkit PRs merge first.

## Process

Follow the skill `d2r-monster-author`, `docs/monster-authoring.md` ([the orchestrated
run](../docs/monster-authoring.md#the-orchestrated-run)) and `docs/monster-fidelity-tools.md`. Toolkit bugs met on the
way go to the orchestrator for a toolkit lane (in a single-agent run, open the PR yourself); do not stop the run for them.
