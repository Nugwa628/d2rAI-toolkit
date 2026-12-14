# Combat formulas, stat refresh and skill timing

Selected upstream D2R 3.3 build 93847 static research (`0x6ab3782c`), with observations labeled where available. See [source and audit](upstream-engine-research.md). For leech, damage reduction and classic differences, use the fork's [address registry](d2r-93847-addresses.md#rules-the-engine-hard-codes-damage-reduction-cap-leech-rounding-level-packets-build-93847) and [classic comparison](classic-109d-vs-d2r.md).

## Fixed point and formula evaluation

- Life, mana and stamina use eight fractional bits internally. Converting to whole points at every step loses information needed to reproduce the server's math.
- The calc evaluator runs both ternary branches, including `rand` calls. A rewrite can preserve the returned value while changing the seed stream. Unknown calc names can resolve to zero, so validate keys against the referenced table.
- Use the fork's [verified gambling thresholds](classic-109d-vs-d2r.md#item-generation-gambling-and-breakpoints-verified) for the 93847 quality roll. The set test adds the unique threshold, and the rare test uses `GambleRare` directly.

## Stat refresh and timed states

- The server and client have separate stat copies. A change on the server becomes visible to the client when the game sends the relevant update. Check [SDK coverage](sdk-gaps.md#stats-combat-and-encounters) before working with native stat lists.
- Equipment is rechecked on load and after spending attribute points. Upstream observed a worn-item-dependent passive briefly reading zero while the item stats were rebuilt. Compare the value after the equip operation completes.
- On 93847 the server timed-state stat list stores an end frame. Upstream did not find the corresponding expiry on the remote client. A host HUD working with a timer is insufficient evidence for a joining client. When expiry is needed on both sides, use the available SDK events and plugin-channel sync as appropriate.

## Skill and missile timing

- The server cooldown uses state `0xb9` and stat 359, layered by skill ID, with a server-frame expiry. The client timer is in milliseconds. Shared cooldown groups are a separate feature from a vanilla per-skill delay.
- On 93847 the missile hit handler checks `NextHit` through a per-game table keyed by skill and target (upstream static). Classic 1.14d used the target's just-hit state. In the classic trace, `LastCollide` excludes the previous collision target during the missile search. Keep these checks distinct when testing missile timing.
- Upstream found that reapplying a timed list with matching state, skill and level extends its expiry with the original stats. This matched live open-wounds cases. Generalizing to other buffs and curses rests on the static 93847 trace.
- Some corpses cannot be used even in a dead mode. Skills use their own corpse predicates, so test the actual skill with corpses made under the relevant states and monster flags.

## Breakpoints

- Frames at a rate bonus: effective = floor(120 x bonus / (120 + bonus)) (minus the weapon's `speed` for attacks),
  frames = ceil(256 x F / floor(S x (base + effective) / 100)) - 1, where F and S are the frames per direction and speed
  of the class's animdata.d2 record (`<plrtype Token><mode><weapon wclass>`: SC cast, GH hit recovery, BL block, A1
  attack). Base is 100 for casting and attacks (effective capped at 75) and 50 for hit recovery and block. This
  reproduces the published vanilla Sorceress, Amazon, Druid and Necromancer tables (`tests/test_char_sheet.py`).
- A mod's animdata.d2 can change the frames; read it from the mod (`data/global/animdata.d2`). The Warlock's token is
  `WK` (plrtype.txt; cast 16, hit 7, block 6 frames, read from a mod's animdata.d2 on D2R 3.4 build 95032): the
  Necromancer's FCR and FHR breakpoints, matching the cast frames of eight game-verified Warlock loadouts.
