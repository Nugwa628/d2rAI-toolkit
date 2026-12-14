---
name: d2r-hd
description: Use for D2R HD effects, models, classic-to-HD maps and automap, sprite-to-3D monsters, or offline assetkit rendering, editing and review.
---

# D2R HD assets

1. Resolve the toolkit with the [toolkit finder](../../../docs/toolkit-finder.md#the-rules). Run assetkit from that checkout. Use the [setup guide](../../../docs/assetkit.md) for optional dependencies, work folders and [MCP registration](../../../mcp/README.md).
2. Read only the reference for your task. Get a section with `python -m modkit knowledge get <document> --section "<heading>" --format text`.

| Task | Reference |
|---|---|
| Edit a particle effect or author its scripts | [HD effects](../../../knowledge/hd-effects.md) and the [FX command guide](../../../docs/hdfx.md) |
| Convert a map or check automap cells | [HD maps](../../../knowledge/hd-maps.md). Keep the experimental automap void pass out of releases. |
| Create a new monster from a brief (concept to HD and Legacy) | [d2r-monster-author](../d2r-monster-author/SKILL.md) |
| Use classic monster art in HD | [HD monsters](../../../knowledge/hd-monsters.md) and the [sprite-to-3D workflow](../../../docs/monster-sprite-to-3d.md) |
| Import a model or write textures and model index entries | [HD graphics](../../../knowledge/hd-graphics.md#new-models-and-textures-at-new-paths) |
| Find missiles that draw in classic but not in HD | [Missile audit](../../../docs/missile-audit.md): the offline audit for data causes, then the slot sweep for engine-side misses |
| Render, compare or diagnose an art mismatch | [HD viewer](../../../knowledge/hd-viewer.md). Read the calibration limits for the property you are judging. |

3. Build the change in the mod, then inspect matching offline renders with the same camera, pose and scene. Use classic art as the reference for conversions. Report observed differences and unverified properties. If the viewer reads CASC from a test slot, map that slot folder to its lock in `assetkit.toml` `[locks]`.
4. Keep assets, extracts, outputs and captures local. For live evidence, load [d2r-in-game-testing](../d2r-in-game-testing/SKILL.md) and use the project's owned test slot and capture workflow.
