---
name: d2r-monster-author
description: Author a new Diablo II Resurrected monster from a short brief to shipped HD and Legacy art with the AssetKit monster3d runner. Use for "make a monster that looks like ...", concept art, image-to-3D, rig, clips, texture, QA judge and integration.
---

# Authoring a monster from a brief

[Sprite rebuilds](../../../docs/monster-authoring.md) also need owner texture approval after look review.

If you received a phase or reviewer brief, do that role per [the authoring guide](../../../docs/monster-authoring.md#the-orchestrated-run).
Otherwise delegate art and research to fresh authors. First read only [the orchestrator template](../../../templates/monster-orchestrator.md) and the
phase-author template it links. Fill `<work>/ORCHESTRATOR.md` (`<work>` = `[monster3d] work`/`<name>`
from `ASSETKIT_CONFIG`), open any missing issue, note toolkit path and commit, use the `.d2r-project.toml` base
and dispatch with the quoted brief.

1. Concept: pick the donor with the donor advisor, write `brief.md`, run `gen doctor` and `author run --only spec`,
   then `gen image`. Show the design, hold, game-size
   readability and per-mode motion intent. Run `author approve` only with explicit owner approval.
2. Mesh and texture: generate the body and separate close-ups, including the weapon. Use TRELLIS.2 for free
   non-commercial mods or TripoSG as the fallback. [Repair open meshes](../../../docs/monster-authoring.md#open-mesh-repair)
   and bake the generator's PBR onto the game mesh. Fit the body and asymmetry to the brief.
3. Rig and animate: compare the [native donors](../../../docs/monster-donor-advisor.md) and fit the rig by hand.
   Retarget actual native D2R HD curves for every compatible mode and channel. Hand-key unmatched anatomy and fit.
   Follow the [motion review](../../../docs/monster-authoring.md#motion-receipts) before export and integration.
   A fresh agent checks synchronized playback beside stock at normal speed and game scale. For a no-donor mode
   get that agent's explicit exception on a representative game-scale sample before building the full set.
4. Export and integrate. Render Legacy from the authored HD. Use the in-game-testing skill to check every mode
   in HD and Legacy, close the game, record provenance and get the mod PR reviewed and merged.

- Keep [`HANDOFF.md`](../../../templates/monster-handoff.md) current. Judge by eye. Record defects after two fixes.
- Each round run `review clips`. Give reviewers full-size grids. Send GIFs after addressing notes. Use [fidelity tools](../../../docs/monster-fidelity-tools.md) for diagnosis.
