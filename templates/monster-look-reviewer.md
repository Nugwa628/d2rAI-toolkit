# <Monster> (<mod>#<issue>): look review, round <n>

Start a fresh agent with this and nothing else ([the look review](../docs/monster-authoring.md#the-look-review)): no
handoff, no provenance, no author's notes.

You review a game monster against its approved concept. You did not make it. Look at every sheet at full size. Change no
file but your own review records and notes.

## Look at

- Approved concept and its hold and motion lines: `<work>/concept/` and <excerpt from `<work>/brief.md`>
- <look sheet: `<work>/review/<n>/look.png` (the model at x1 and x4 next to the native unit)>
- <clips: `<work>/review/<n>/<clip>_grid.png` (a row per facing, every sampled frame), for these clips: <list>>
- <before the game check: the latest look sheet, the complete set of current clip grids, the qa round's sheets>

## Report

- Look sheet: score each item in `review/<n>/look.json` 1 (bad) to 5 (matches the concept), and write one note per item
  on what differs from the concept or the native monster (blur, scale, colour, silhouette, missing parts).
- First look sheet: do tails, wings and limbs stand apart from the body and each other at every facing? Name any fused or
  webbed part: it should be fixed before rigging.
- Clips: read each supplied row at full size, using every frame in the grid. GIFs go to the owner for playback. Compare the performance
  with the approved motion: weight transfer and foot plants, anticipation/contact/recovery, silhouette, loop seam,
  and how wings, tails or cloth lag and settle. Check grip, rest pose, missing parts, stretch and floating pieces.
  Give a readability judgment even for a clean clip. Name the clip, facing and frame or time of each issue in
  `look.json` `notes` or `review/<n>/review.md`.
- State the clips, facings and frame ranges reviewed and any gaps. Distinguish offline evidence from modes or render
  paths the supplied sheets do not cover, including HD or Legacy in game.

Look scores advise. The separate [motion review](../docs/monster-authoring.md#motion-receipts) blocks export and integration.

## Motion decision

Inspect the transfer report and current master for this step. Before the full set, inspect each claimed compatibility
gap and representative gameplay-scale motion sample. Explicitly allow only that mode when the reason holds.
Reject reference-only keys where a usable stock donor exists. Require native D2R HD curves on every compatible
channel and identify hand-keyed fit, creature-specific motion and unmatched limbs separately.

Watch synchronized playback beside the stock donor at normal speed and in-game scale for each mode. Grids and
event counts alone cannot pass. Hold stiff weight transfer, a frozen upper body, missing follow-through, poor
grounding, changed event timing or a jump from death to corpse. Record the current hashes, sample and decision
in the motion records yourself. A hold remains blocking after two attempts. Sprite rebuilds require owner approval of the texture after look review.
