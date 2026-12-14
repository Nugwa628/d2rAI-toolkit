# Test characters from a plain request

Reference for the [d2r-test-characters skill](../.agents/skills/d2r-test-characters/SKILL.md). The loadout format is
in the docstring of [`modkit/save_items.py`](../modkit/save_items.py).

## Tier words

| Request says | Items | Rolls | Corruptions |
|---|---|---|---|
| "best in slot", "BiS" | the chase items | best (leave `rolls` out: the writer takes the table maximum) | the best outcome each item can have |
| "endgame" (default) | a full endgame set | strong, not perfect: set the main rolls below the maximum | good, common ones |
| "starter" | what it takes to enter the mod's maps: cheap uniques and runewords | ordinary | none (for example an uncorrupted Harlequin Crest) |

## Purpose words

| Request says | Priorities |
|---|---|
| "mapping" (default) | clear speed, Hell resists capped with margin for map modifiers, mobility |
| "bossing" | single-target damage, survival against bosses and ubers |
| "magic find" | magic find as high as it goes while the build still kills and resists stay capped |
| "pvp" | burst damage, life, hit recovery and cast or attack speed; no magic find |

For another purpose word, choose sensible priorities and state them in the report.

## Picking the build and gear

Use the tables of the mod the save belongs to (`<mod>/out/data/global/excel`), not retail knowledge: mods change items.

| Choice | Where |
|---|---|
| Skills, prerequisites | `skills.txt`, `skilldesc.txt`; level 99 has 98 hard points |
| Attributes | `charstats.txt`; enough strength and dexterity for the gear without counting item bonuses, the rest mostly vitality |
| Uniques, sets, runewords | `uniqueitems.txt`, `setitems.txt`, `runes.txt` (bases in `weapons.txt`, `armor.txt`) |
| Charms, rares | `magicprefix.txt`, `magicsuffix.txt`; keep rare and magic values inside affix ranges |
| Corruptions | `cubemain.txt` rows whose `mod 1` is `corrupt`, matched on the item or its type |
| Mercenary | `hireling.txt` |

- **Breakpoints:** reach the class's faster cast, attack speed and hit recovery breakpoints that matter to the build.
  Take them from the mod's documentation or a published calculator and name the source in the report.
- **Inventory:** charms go in rows the mod's inventory grid counts as active. The class's Torch and one Annihilus are
  standard from endgame up; add skill grand charms and resist small charms to fill.
- **Skill-tab grand charms** may give no bonus until [#442](https://github.com/synpoox/d2rAI-toolkit/issues/442) is
  fixed, even though `--decode` shows the stat. In the load check, confirm the skill level really rises before counting it.
- **Belt:** test characters get a full belt of Full Rejuvenation Potions by default: `"belt": "rvl"` fills every
  slot of the equipped belt (the `modkit/save_items.py` docstring).
- **Mercenary:** it is part of the build. Pick type and aura for what the build lacks (for example a mana aura or a
  resistance-breaking runeword), with gear at the same tier in every slot the mod's merc panel has. Write it with the
  loadout's `"mercenary"` block (the `modkit/save_items.py` docstring); only Act 1-5 hireling types load.

## Progress

A written character has finished every quest and waypoint in every difficulty and stands in Hell act 1 (loadout
`"progress"`, default `"all"`). Set `"progress"` only when the request asks otherwise: `"none"` (a new character's
progress), `"nightmare"` or `"hell"` (the difficulties before it finished, that one opened). The quest rewards are in
the totals once per finished difficulty: a level 99 with `"all"` has 505 stat points, 110 skill points and 60 life
from the Golden Bird; spend the extra or leave them unspent. Anya's scroll gives +30 to every resistance
([saves.md](saves.md#quests-and-waypoints-woo-ws)): count it in the resist totals. Charsi's imbue, Larzuk's socket and
Anya's personalize are used up.

## Load check

One load in a slot, as in the skill. It matters most for the shapes the writer has not yet had loaded in game (rare
and crafted items, set items, corruptions, random skill procs, jewels, extra sockets); its docstring keeps that list.
A character on the selection screen proves nothing about its items ([save-editing.md](save-editing.md#failure-signatures)).

## Worked example

"Give me a level 99 Combustion Sorceress with endgame mapping gear":
[`Combustor.json`](../examples/save-loadouts/Combustor.json).

| Part | Choice |
|---|---|
| Assumed | tier endgame and purpose mapping (both stated here) |
| Hard points (98) | Fire Ball, Combustion, Fire Mastery, Meteor 20; Warmth 7; one in prerequisites and utility |
| Attributes | 156 strength, 25 dexterity, 354 vitality, 35 energy |
| Weapon | Mang Song's Lesson, corrupted to 6 sockets: 4 Rainbow Facets (fire), 2 Ist |
| Armor and helm | Ormus' Robes with +Combustion; Harlequin Crest, corrupted to 2 sockets with 2 Um |
| Other slots | Tal Rasha amulet and belt, Magefist, Sandstorm Trek, Stone of Jordan, rare cast-rate ring |
| Charms | Sorceress Hellfire Torch, Annihilus, 3 fire skill grand charms (bonus unconfirmed, [#442](https://github.com/synpoox/d2rAI-toolkit/issues/442)), 2 resist small charms |

The file shows every writer feature; it is not a checked resist setup. Its fire and cold resist from items is low for
Hell, so total the resists and add charms or swap items before reusing it for mapping.

## GH read by unit mode (D2R 3.4, build 95032, loader 1.4.0; observed 2026-12-08, slot 10, Normal Blood Moor zombies)

`python testing/unit_probe.py --slot 10 --radius 7 --hit` (see docs/testing.md) logs the unit mode, so GH (mode 3) is now read, not seen.
Setup: `debug_mode`, `nogethit 0`, `mongod 0`, `easykill 0`, `god 0`, `stat mindamage,1` / `maxdamage,1` (or 2), `mspawn zombie1,1`.

- **GH proof:** a hit zombie goes `NU->GH` (or `A2->GH`, `WL->GH`) and back to `A1`/`A2`/`NU` after 0.3-0.55 s, e.g.
  `t=3.17 id=16 row=5 NU->GH`, `t=3.73 GH->A1`; later `NU->DT`, `DT->DD`. Units that are not hit (same window) show no GH.
- **Not every hit gives GH:** about 1 hit in 3 of the 1-2 damage hits showed a GH. The 1/8-of-max-life rule is not what happens here: a hit of 1 on a zombie of 8-12 life (below 1/8) gave GH. Exact per-hit threshold not measured (no per-hit damage is readable).
- **`nogethit 1` is not a control for monsters on this build:** with `cheat nogethit 1` zombies still went `NU->GH`/`A2->GH` 5 times in 20 s (`GH->NU` after 0.4 s), as with `nogethit 0` (4 in 20 s). The flag does not stop a monster's hit reaction here; what it does is unknown (maybe the player's). The control that works is an unhit monster: no GH.

## Get-hit (GH) check: what was measured (D2R 3.4, build 95032, loader 1.4.0; observed 2026-12-08)

- `testgh` (unarmed, no items) deals 0-2 damage. `cheat stat mindamage,N` and `cheat stat maxdamage,N` (debug mode) raise it at run time: N=6 gave hits of 8, N=1 gave 1, N=2 gave 2-3.
- Normal Blood Moor zombies have 8-12 max life; Hell zombies about 4700 (50% physical resistance, so 0 damage), Hell fallen about 2121.
- With `nogethit 0`, `mongod 0`, `easykill 0`: a hit of 8 killed a Normal zombie; hits of 1, 2 and 3 (8%, 17%, 30% of max life) each left the zombie in an unmoving recoil stance for about 0.9 s in a 20 fps burst, where an unhit zombie keeps walking or swinging. Hits of 2 on a 2121 life Hell fallen and on Hell skeletons showed no clear flinch.
- GH is read from the unit mode, not by eye: see [GH read by unit mode](#gh-read-by-unit-mode-d2r-34-build-95032-loader-140-observed-2026-12-08-slot-10-normal-blood-moor-zombies) (#493).
