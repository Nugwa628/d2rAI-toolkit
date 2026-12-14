---
name: d2r-test-characters
description: Write a geared Diablo II Resurrected test character from a plain request naming a class or build, optionally a gear tier (BiS, endgame, starter) and purpose (mapping, bossing, magic find, pvp).
---

# Geared test character from a request

Do not ask the owner to approve gear. Read [test-characters](../../../knowledge/test-characters.md) for the words, the tables and the worked example.

1. Fix class, build, level (default 99), tier (default endgame) and purpose (default mapping).
2. From the mod's built tables pick hard points, attributes, gear, charms and the mercenary.
3. Write a loadout JSON outside Git, with names as in [Combustor.json](../../../examples/save-loadouts/Combustor.json). Every difficulty, waypoint and quest is open and done by default; set `"progress"` only if the request says otherwise ([test-characters](../../../knowledge/test-characters.md#progress)). Fill the belt: `"belt": "rvl"`. Add the merc as a `"mercenary"` block (hireling, type, items) with an item in every slot of the mod's merc panel (in the port: weapon, shield or offhand if the type allows one, helm, armor, amulet, 2 rings, belt, boots, gloves).
4. Lock a slot via [d2r-in-game-testing](../d2r-in-game-testing/SKILL.md). With the game closed, back up its save folder and run from the toolkit:
   `python -m modkit.save_items <loadout.json> --template <slot save folder> --excel <mod>/out/data/global/excel`
   The template is a game-written character of that class; if none exists, create one in the game, Save and Exit. Fix refusals in the loadout.
5. Load the character once in Hell to inspect: inventory, equipped items, character sheet, merc screen (O), quest log (Q). Count a skill-tab charm only if the skill level rises (#442). Never spawn items. Save and Exit, then `--decode` the rewritten save and compare it with the loadout. A missing item or character is a failure: report it.
6. Report slot, character name, tier and purpose (say which were assumed), the gear list with sockets and corruptions, the mercenary, and what was not verified.

Check resists and breakpoints with `--sheet` (same command, `--sheet <char.d2s>`).

For a get-hit (GH) check (a monster must survive hits and play its hit recovery) use `testgh`, not a geared character: [docs/testing.md](../../../docs/testing.md#the-get-hit-gh-check-character).
