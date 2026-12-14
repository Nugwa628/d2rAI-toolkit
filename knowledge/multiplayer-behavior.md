# TCP/IP behavior for gameplay mods

Upstream observations and static reading on D2R 3.3 build 93847 with D2RLoader 1.3.1 in a hosted game and joining client. See [source and audit](upstream-engine-research.md). Use the PluginSDK network service for plugin messages and test a remote client separately from a local host.

## Trade, hostility and rewards

- D2R's trade flow differs from classic. The host validates both offers and rechecks the exchange on acceptance. Keep player-to-player trade separate from NPC transactions when assessing inventory rules.
- In the upstream 93847 hostility trace, a mercenary, summon or missile is resolved to its owner before the relationship is evaluated. Friendship has its own predicate (classic comparison). A portal can separately require party membership.
- Upstream distinguished gold sharing from experience sharing. Gold sharing uses living party members in the area. Experience also has a distance check (classic comparison). Virtual player count used for scaling is distinct from the number of eligible recipients.
- Drops can reach the client before the death notification (93847 capture). A client-side display reacting to deaths should tolerate that ordering.

## Retail item serialization

D2R's retail save and multiplayer item records share field ordering but differ in widths and omissions. Extended saves have a separate contract. Use [Saves](saves.md#retail-and-extended-compared) for save tooling, and check both representations when adding a stat.

Upstream associates an item-appearance crash with a failed retail item serialization. A missing stat save parameter width or an overlong list can produce an empty payload on the send path. When a crash follows a drop, purchase or cube result, inspect the generating item's property and stat definitions. See [engine limits](engine-limits.md#items-inventory-sets-runes-cube).
