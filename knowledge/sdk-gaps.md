# SDK coverage for historical engine gaps

The upstream gap inventory described ports compiled against SDK 0.3.0 and audited headers for SDK 0.4.0 ABI 4. The fork's PluginSDK gitlink is [27491caea045acb3b1715ac13a95508c665163be](https://github.com/D2RLoader/PluginSDK/tree/27491caea045acb3b1715ac13a95508c665163be/include/D2RLPlugin). Its `version.h` reports SDK **0.4.0**, plugin **ABI 5**. The plugin template targets D2RLoader **1.4.0-beta**. The assessments below come from the pinned headers. Runtime availability depends on the loader and service. Check the service version, size and function pointer before use, then qualify on the actual loader.

## Stats, combat and encounters

| Upstream gap | Prefer the pinned SDK for | Remaining scope |
|---|---|---|
| T1 unit stats | `stats.h` provides `readUnitStat`, `setUnitStat`, `refreshUnitStat` and effective-value rules. Rules can run on each process that calculates the stat. | Effective rules leave base values and saves alone. Direct writes have their own restrictions. |
| T2–T3 state tracking and timed states | `combat.h` compact timed-state notifications through `registerTimedStateListener`. | Arbitrary state enumeration, expiry queries and application are separate needs. |
| S4, C1, I1 skill cost, damage and item effects | `combat.h` listeners for skill cost, damage, crushing blow, item effects, proc casts and reflected damage. Read the individual event phase and mutable fields. | Coverage is specific to the supplied events. Calc-code registration, generic dispatch slots, cooldown groups and every step of damage resolution remain outside that surface. |
| M2–M3, I8 creation and drops | `encounters.h` providers for herald and boss decisions, including the ABI 5 aura decision, and a test-spawn API. | An encounter provider and an explicit test spawn cover narrower use cases than a general spawn or treasure-class override. |

## Lifecycle, transactions and interfaces

| Upstream gap | Prefer the pinned SDK for | Remaining scope |
|---|---|---|
| L1–L6, W1 lifecycle and quest events | `lifecycle_events.h` for gameplay events, monster deaths, character creation and table loads. `threads.h` for queued game/UI work. | These are scoped callbacks. Per-frame scheduling, host save walks and arbitrary quest event or reward replacement need separate evidence. Never wait on the UI thread for game work. |
| I3–I7, I9–I11 items and cube | `item.h`, `item_interactions.h`, `inventory.h`, `game_rules.h` and the UI message listener in `shared_events.h` cover supported creation, edits, transactions, grid moves, page policies, stack/socket rules and UI interception. | Generic item-spell registration, native recipe matching and arbitrary item-move veto or vendor decisions are separate operations. |
| V1–V4 stash, belt and inventory | `inventory.h` registers player pages and supports page configuration, local moves and inventory queries. `item.h` handles supported transaction endpoints. | Check endpoint and role restrictions. Do not assume the SDK supplies a belt slot selection API or a general inventory change event. |
| U1–U8 panels, tooltips and input | `widgets.h` supplies text, tooltip, sprite, event and rectangle operations. `item.h` includes the details and tooltip getters. `input.h` supplies key listeners. | A header field does not establish runtime behavior. `overlay.h` draws text and primitives. Sprite drawing in the overlay, arbitrary stock layout changes and general mouse hooks are separate. |
| G1–G2, D1–D3 localization and tables | `localization.h` supports lookup by key or ID. `data_tables.h` reads compiled data; `custom_tables.h` covers plugin-owned tables. | The SDK's numeric lookup accepts original game IDs. Use full keys for namespaced text. Compiled table access does not expose arbitrary mutation. |
| N1–N4 networking | `network.h` supplies private plugin channels and both client and server command observers and wrappers. An observer is read-only. Wrappers compose in plugin load order and do not edit command bytes. | Arbitrary queuing and fabricating stock messages are outside this documented coverage. Thread and multiplayer role restrictions still apply. |
| X1–X6, A1–A3, W2–W7, R1 low-level and world features | `diagnostics.h` for hook status and modified ranges. `mutations.h` for checked transactional patches. | Service-level chaining for supported operations does not make arbitrary native hooks composable. Dedicated automap, travel, NPC/waypoint and renderer changes still require feature-specific evidence. |

The [1.3.1 capability matrix](d2rloader-capabilities.md) and [loader gaps](d2rloader.md#loader-gaps-d2rloader-131-beta-build-93847) record historical runtime behavior. Follow [runtime qualification](../docs/runtime-qualification.md) and the [engine safeguards](engine-re.md#5-before-hooking-is-d2rloader-already-there) when a feature still needs native code.
