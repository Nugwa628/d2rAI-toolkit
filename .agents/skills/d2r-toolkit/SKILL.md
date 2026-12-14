---
name: d2r-toolkit
description: Route Diablo II Resurrected mod work to the toolkit, craft skills and rules. Use before starting mod work, resolving tools or pins, or contributing reusable tools, templates and engine facts.
---

# Using the D2R toolkit from a mod

1. Find the toolkit with the [finder](../../../docs/toolkit-finder.md#the-rules) (`D2R_TOOLKIT`, normally latest main) for Modkit. Gates and CI's tests run at the `toolkit.version` pin. Update the pin only with owner approval, after rebuilding and re-testing, in a pin-only commit (`chore: pin d2rAI-toolkit to <sha>`).
2. Load the domain skill. HD: [d2r-hd](../d2r-hd/SKILL.md); new monsters: [d2r-monster-author](../d2r-monster-author/SKILL.md). Start from vanilla rows; prefer data to code. For unfamiliar limits: `python -m modkit knowledge search "<topic>" --limit 2`, then `knowledge get <document> --section <heading> --format text`. If that toolkit has no `knowledge` command, read that heading in the plugin's `knowledge/` or `docs/` file.
3. Put reusable tools and engine findings in the toolkit with build provenance; keep mod-specific work in the mod. Use the [documentation map](../../../docs/README.md) to find a tool or guide.
4. Build to zero errors and read warnings. Use `d2r-in-game-testing` before slot work; record each installed change in TESTING.md. Back up saves and use `modkit save-set` for stat edits. Gear: [test characters](../d2r-test-characters/SKILL.md). Route failures to `d2r-debug` and player reports to `d2r-crash`.
5. After itemtypes changes, preserve D2R row IDs and run [the ID checker](../../../plugin-template/README.md#item-type-ids). Engine changes use `d2r-engine`; creator-approved classic ports use `d2r-port`.
6. Treat indexed rows as append-only, leave numeric strings below 65,536, and follow the formula and HD limits for your change.
7. Keep game data, build outputs, saves, dumps, screenshots, logs and private data out of Git. Before every commit run the privacy scan with `--root <mod repo>`; use a noreply identity. Get approval for public, paid or destructive actions. Leave the owner's game and saves untouched and keep secrets out of chat.
