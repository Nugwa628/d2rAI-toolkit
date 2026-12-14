# Upstream engine research audit

Reviewed [Nugwa628/d2rAI-toolkit at 4029d2dc6c986243fab55fab569c3ea61d7c4018](https://github.com/Nugwa628/d2rAI-toolkit/tree/4029d2dc6c986243fab55fab569c3ea61d7c4018/knowledge) against the shared base `941da53d7ed733d28510ded4c41e26afd185ca4a` and fork development head `57a3050482814bf5d687849da7825567344def1e` for [issue #409](https://github.com/synpoox/d2rAI-toolkit/issues/409). Source filenames below refer to that pinned upstream tree. Most D2R research targets 93847 (`0x6ab3782c`) with D2RLoader 1.3.1. Classic disassembly, upstream static analysis and upstream runtime observations keep their own confidence. This sync did not rerun game experiments.

## Page dispositions

| Upstream pages | Disposition in this fork |
|---|---|
| `README`, `engine-limits`, `new-game-systems`, `porting-classic-mods`, `cube`, `endgame-events` | Expanded the local index and integrated recipe matching, portal constraints and event layout findings. The fork already had the same-act Red Portal correction. Classic Cow King restrictions stay with the upstream 1.14d trace. |
| `engine-server`, `objects`, `map-generation`, `movement-modes`, `quests-acts`, `hirelings`, `items-inventory` | Imported the map/room split, object and quest behavior, equipment and transaction diagnostics in [Server loop](engine-server.md). Full record layouts, packet recipes and classic-only walkthroughs remain at source. |
| `monster-ai`, `monster-ai-routines`, `monsters-spawn` | Imported spawn and AI findings in [Monster AI](monster-ai.md). The large per-AI catalogue remains at source with its confidence labels. Spotter/fetish movement, arrow-trap aip4 and compendium-only rows need corroboration. |
| `combat-formulas`, `units-stats`, `skills-missiles`, `tables` | Imported focused formula, cooldown, stat refresh and collision guidance. Kept the fork's vetted 93847 slot bounds, dataFlag bank findings, leech, damage reduction and missile result notes. |
| `network-messages`, `trade-party`, `item-format` | Retained the capture-backed gameplay and serialization diagnostics in [TCP/IP behavior](multiplayer-behavior.md). Detailed wire formats and custom host/proxy procedures remain at source. |
| `saves`, `strings`, `ui-layouts`, `debugging` | Added selected host save, namespaced string and panel observations. Existing extended-save markers, widths and compatibility evidence remain canonical. Historical harness and Linux instructions stay with the upstream tooling. |
| `d2rloader`, `d2r-93847-addresses`, `sdk-gaps`, `plugin-techniques` | Retained selected 1.3.1 observations and traced RVAs with evidence. [SDK coverage](sdk-gaps.md) reassesses the historical proposals against the pin. Private loader internals, thunk offsets, raw packet/Win32 techniques and port-specific overlays stay at source. |
| `hd-effects`, `hd-graphics`, `hd-maps`, `hd-monsters`, `hd-viewer` | The merged HDKit integration (#408) owns these pages. Preserved the local versions. |

## Conflicts and qualification

- **Client skill start table.** Upstream's summary conflates the base-bank maximum index of 55 with a table bound. The fork's registry reports 70 entries, base data through 55, expansion data through 61 and slots 62–69 free on 93847. Kept the fork's bound.
- **More skill tabs versus more native skill pages.** Upstream distinguishes a layout with extra widgets from a native page builder processing only three SkillPage values. Updated the UI guidance accordingly.
- **Portal limit key and placement.** Upstream confirms the town and same-act gates statically and identifies the per-game count. It did not trace the origin of the counter key or run the generalized recipe. Separate tests are needed for row independence and a missing destination tile.
- **Gambling thresholds.** Upstream adds the rare column to the first two cutoffs. The fork’s verified 93847 routine uses the rare column directly. Kept the [fork’s rule](classic-109d-vs-d2r.md#item-generation-gambling-and-breakpoints-verified).
- **Loader and SDK observations.** Upstream observed an overlay in one port and save refusal without a page plugin. Fork documentation records different results under its tested setups. Keep those versioned observations and qualify the exact overlay callback and page/save combination before using either behavior as a guarantee.
- **Address evidence.** Imported rows record historical static or upstream-only observations. They are not signature definitions or new hook approval. The fork's exact-image, unique-signature, expected-byte and one-owner rules still govern runtime work. The ABI 5 header review establishes API surface only.
