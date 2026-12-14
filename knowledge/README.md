# Knowledge base

What a D2R overhaul mod runs into, learned from a large classic-to-D2R overhaul port. Target: **D2R 3.3.0
build 93847** with **D2RLoader 1.3.1** (PluginSDK 0.4.0, ABI 4). Everything here uses only D2R's own files and engine;
reading a classic mod's own archives is `shared/classic_import`'s job (its README). Bringing a classic mod over (its tables, its engine DLL's
rules) is covered in [porting-classic-mods.md](porting-classic-mods.md).

Use [on-demand search and section retrieval](../docs/context-tooling.md#retrieve-knowledge) for individual topics.
Most historical findings below concern build 93847 and loader 1.3.1. For the current plugin target see
[SDK coverage](sdk-gaps.md).

| File | What it covers |
|---|---|
| [engine-limits.md](engine-limits.md) | Every hard-coded limit a mod hits: rule, symptom when broken, fix (data or plugin) |
| [new-game-systems.md](new-game-systems.md) | Planning a new game system (for example a mapping system): data vs plugin, finding the hooks, where state lives, multiplayer, UI, lanes |
| [tables.md](tables.md) | How D2R reads its `.txt` tables: banks, indexed vs keyed, IDs, adding rows safely, per-table cheat sheet |
| [hd-effects.md](hd-effects.md) | HD particles, scripting and preview accuracy |
| [hd-maps.md](hd-maps.md) | Classic tiles, HD map overlays and automap |
| [hd-monsters.md](hd-monsters.md) | Classic sprite cards and sprite-to-3D models |
| [hd-viewer.md](hd-viewer.md) | Offline viewer, camera, rendering and calibration |
| [hd-graphics.md](hd-graphics.md) | HD assets: `.sprite` format, item/skill/panel art, HD json maps, overlays, player state machines, monsters, presets for new DS1 levels (generated, override ops) |
| [ui-layouts.md](ui-layouts.md) | `data/global/ui/layouts/*hd.json`: widget tree, grids, panels, tabs, stash/inventory/cube/skill tree |
| [strings.md](strings.md) | String JSON files, complete-file replacement, safe new IDs and the id budget, reversed multi-line skill text, printf placeholder hazard |
| [saves.md](saves.md) | `.d2s` v105 essentials, checksum, D2RLoader `.d2rl` sidecar, safe and unsafe hand edits |
| [save-editing.md](save-editing.md) | Offline `.d2s`/`.d2rl` editing under the extended format: procedure, version-6 item fields, failure signatures, limits |
| [test-characters.md](test-characters.md) | Gear tier and purpose words, where each choice comes from, and a worked example for geared test characters |
| [engine-re.md](engine-re.md) | Finding and hooking D2R code: memory dump, Ghidra headless, query scripts, hook rules, logs |
| [d2r-93847-addresses.md](d2r-93847-addresses.md) | Address registry for build 93847: functions, tables, record and unit offsets, entry bytes |
| [debugging.md](debugging.md) | Symptom -> cause -> fix table from real bugs, and where every log lives |
| [crash-triage.md](crash-triage.md) | From a player's crash report to a fix: RVA from RIP, stack return addresses, Ghidra, which logs to ask for, a worked example |
| [d2rloader.md](d2rloader.md) | D2RLoader facts and traps: default mod, the cache-building first start, other plugins and how to check their hooks, plugin flags and splitting, loader gaps, version checks, its files |
| [d2rloader-capabilities.md](d2rloader-capabilities.md) | Capability matrix for D2RLoader 1.3.1 / PluginSDK 0.4.0: what each system gets (yes, plugin, data, limit), multiplayer, loader vs SDK vs game versions |
| [charged-items.md](charged-items.md) | Reusable or charged items: triggers, the not-used-up flag, where charges can live (quantity, stat 204, a new stat), recharge, effects, runtime checks |
| [porting-classic-mods.md](porting-classic-mods.md) | Porting a classic 1.13c-era mod: decisions to make first, inventory and DLL triage, table-by-table conversion, ids that must not move, function numbers and slot-collision checklist, hook list, events, deviation statuses, art order |
| [classic-113c-tables.md](classic-113c-tables.md) | Stock 1.13c against D2R 3.3: tables, columns, events, saves v96 vs v105, function-number ranges, `immed`, reading a mod's patch table |
| [classic-109d-tables.md](classic-109d-tables.md) | Starting from Lord of Destruction 1.09d: 75 against 92 tables, number against name references, `SrcDam` x16, row shifts, `.bin` as the widened `.txt` |
| [classic-109d-engine.md](classic-109d-engine.md) | 1.09d skill and missile code charts against D2R's function tables, class row ranges, loader-thunked slots, the monster AI table and the moved `AIParam` slots |
| [classic-109d-vs-d2r.md](classic-109d-vs-d2r.md) | Rules the engine code changed since 1.09d, with addresses: leech, damage reduction cap, gambling, item generation, breakpoints, crushing blow, open wounds |
| [classic-reference-installs.md](classic-reference-installs.md) | Which 1.09d files are stock: hashes, the version tool's store, the NoCD `Game.exe` trap, how to recognise a code-cave patch |
| [modkit-ops.md](modkit-ops.md) | The modkit's patch operations (JSON ops applied by `modkit build`) and the validation errors with their causes |
| [d2r-conveniences.md](d2r-conveniences.md) | D2R 3.3 comforts a classic port can keep or turn off (stash, gold pickup, Quick Cast, Chronicle, Terror Zones): where each lives, what to verify |
| [cheat-commands.md](cheat-commands.md) | Setting up an in-game test from D2RLoader's console: what the cheats did in game, item spawn lines, warps; the full command list is cheat-commands-all.md (grep it) |
| [cube.md](cube.md) | Recipe matching, consumption and Red Portal output |
| [endgame-events.md](endgame-events.md) | Pandemonium, Uber Tristram and Colossal Summit |
| [engine-server.md](engine-server.md) | Room population, waypoints, objects, quest state and hirelings |
| [monster-ai.md](monster-ai.md) | Population order, AIP parameters, think intervals and bosses |
| [combat-formulas.md](combat-formulas.md) | Fixed point, calc evaluation, stat refresh and skill timing |
| [multiplayer-behavior.md](multiplayer-behavior.md) | TCP/IP trade, party and retail item serialization |
| [sdk-gaps.md](sdk-gaps.md) | Historical native workarounds assessed against the pinned ABI 5 headers |
| [upstream-engine-research.md](upstream-engine-research.md) | Source revision, selections, conflicts and deferred findings |

### Full pages kept from Nugwa628/d2rAI-toolkit

These pages came from the original repository and are not condensed into the pages above. They are older, mostly build
93847 with loader 1.3.1, and carry their own confidence labels. Where one disagrees with a maintained page, the
maintained page wins (see the audit above).

| File | What it covers |
|---|---|
| [monster-ai-routines.md](monster-ai-routines.md) | Every AI routine, one by one |
| [monsters-spawn.md](monsters-spawn.md), [movement-modes.md](movement-modes.md), [map-generation.md](map-generation.md) | Spawning, movement modes, level and room generation |
| [objects.md](objects.md), [quests-acts.md](quests-acts.md), [hirelings.md](hirelings.md) | Objects, quest flow per act, hirelings |
| [items-inventory.md](items-inventory.md), [item-format.md](item-format.md), [units-stats.md](units-stats.md), [skills-missiles.md](skills-missiles.md) | Items and their bit format, unit stats, skills and missiles |
| [network-messages.md](network-messages.md), [trade-party.md](trade-party.md) | Wire messages, trade, party and hostility |
| [plugin-techniques.md](plugin-techniques.md) | Plugin patterns learned in the port |
| [reference/](reference/) | Full texts of [cube](reference/cube.md), [endgame events](reference/endgame-events.md), [server loop](reference/engine-server.md), [monster AI](reference/monster-ai.md), [combat formulas](reference/combat-formulas.md) and [SDK gaps](reference/sdk-gaps.md), which the pages above condense |

## Rules that apply to every file

- **RVAs are for build 93847 only** (D2R image under D2RLoader 1.3.1, PE timestamp `0x6ab3782c`). Before using an RVA
  on any other build, **verify it in Ghidra** against a fresh dump (the function's shape, its callers, its entry
  bytes). Parts using fixed RVAs require that image stamp. New hooks use unique signatures. Signature-only parts rely on exact-one matches for their declared signatures and fail closed individually.
- Every hook and table write is byte-checked (`InstallInlineHook` / `PatchWriteU64` with the expected bytes); a
  mismatch must refuse, never patch blind.
- Data before code: many "new" behaviours are an existing D2R function with different table values.
- **PluginSDK service before a native hook.** Read the SDK's `README.md` and `include/D2RLPlugin/` for a service that
  does the job (items: `createItem`, `executeTransaction`, `executeExistingItemTransaction`, `splitStack`; inventory;
  game rules; and others). Hook D2R code only when no service covers it, and say in the code why. A byte patch goes
  through the SDK's MutationService.
- Facts marked "observed" or "unverified" were seen once in one port and not proven in general.
