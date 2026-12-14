# Saves (.d2s v105) and the D2RLoader sidecar

Edit test characters only while the game is closed, and **back up first** (copy the `.d2s` and its `.d2rl` to a
folder of your own, e.g. `Saved Games/Diablo II Resurrected/<mod>-manual-backups/<name>-before-<change>/`).

Save folder for a mod with `"savepath": "<Mod>/"` in its modinfo.json: `%USERPROFILE%\Saved Games\Diablo II
Resurrected\mods\<Mod>\` (kept apart from retail saves). D2RLoader also writes its own backups to
`Saved Games\Diablo II Resurrected\D2RLoader Backups\`.

`modkit.saves.finalize` writes the `.d2s` and `.d2rl` as one pair: on a failure it puts the old pair back or leaves
it as `<file>.modkit-bak` (restore with `modkit.saves.recover`), and it refuses to write while such backups exist.

## Header

| Offset | Size | Field |
|---|---|---|
| 0x00 | u32 | signature `0xaa55aa55` |
| 0x04 | u16 / u32 | retail: u16 version `0x69` (105) in 3.3, bytes 0x06-0x07 zero. D2RLoader extended format: u32 `0x44520000 \| extended version`, so bytes 0x06-0x07 read `RD`. Saves written by loader 1.3.1 here carry `0x44520005`; the PluginSDK 0.4.0 README documents `0x44520006` for a loader that carries its custom-page change ([the marker](#the-extended-save-marker)) |
| 0x08 | u32 | file size |
| 0x0c | u32 | checksum |
| 0x15 | u8 | progression: 5 per finished difficulty in the expansion (`0x05` opens Nightmare, `0x0a` Hell, `0x0f` = all done; observed on 3.3 and 3.4; used by `testing/save_edit.py` and `modkit.save_items`) |
| 0x18 | u8 | class |
| 0x1b | u8 | level (display) |
| 0x28 | u32[16] | skill hotkeys F1-F16: skill id, `0xffff` = none, `| 0x8000` = bound to the left button (observed) |
| 0x12b | char[] | character name |
| 0x98-0x9a | u8[3] | current location of Normal, Nightmare, Hell: `0x80 | (act - 1)` for the active difficulty, 0 for the others (observed on 3.3: `00 00 80` = Hell, act 1) |
| 0xa1 | u16 | mercenary dead (1 = dead; the game flips it between saves) |
| 0xa3 | u32 | mercenary id (random; 0 = none hired, and then no merc item list follows `jf`) |
| 0xa7 | u16 | mercenary name: index into the hireling.txt row's `NameFirst`..`NameLast` strings |
| 0xa9 | u16 | mercenary type: hireling.txt `Id` (the expansion, `Version` 100, rows) |
| 0xab | u32 | mercenary experience: `Exp/Lvl` x L^2 x (L + 1) at level L (every game-written level-98 mercenary seen) |

**Checksum**: set the size field, zero the checksum field, then over every byte: `c = rotl32(c, 1) + byte`
(32-bit). Write `c` at 0x0c.

```python
def fix_checksum(d: bytearray) -> bytearray:
    d[8:12] = len(d).to_bytes(4, "little"); d[12:16] = b"\0\0\0\0"
    c = 0
    for b in d:
        c = (((c << 1) | (c >> 31)) + b) & 0xffffffff
    d[12:16] = c.to_bytes(4, "little"); return d
```

## Quests and waypoints ("Woo!", "WS")

Same offsets in retail (`0x69`) and extended (`0x44520005`, `0x44520006`) saves: 931 local saves read and re-encoded
byte for byte with `modkit.save_items.read_progress`/`write_progress` (3.4, loader 1.3.1 and 1.4.0; two saves of
another mod's format were refused).

| Offset | Size | Field |
|---|---|---|
| 0x193 | 10 | `Woo!`, u32 6, u16 298 (section size) |
| 0x19d | 3 x 96 | quest words, u16 x 48 per difficulty (Normal, Nightmare, Hell) |
| 0x2bd | 8 | `WS`, u32 1, u16 80 |
| 0x2c5 | 3 x 24 | waypoints per difficulty: `02 01`, 5 bytes of bits (39 waypoints, bit 0 = Rogue Encampment), 17 zero bytes |
| 0x30d | | `01`, then the NPC section (`w4`) |

A new character: every quest word 0, waypoints `01` (the Rogue Encampment) in all three. Quest words by index
(37 checked in game, the rest inferred from saves): 1-6 act 1 quests (3 Charsi's imbue), 9-14 act 2, 17-22 act 3,
25-27 act 4, 35-40 act 5 (35 Larzuk's socket, 37 Prison of Ice, 38 Anya's personalize); the words between are act
starts and ends. Bits: `0x0001` done, `0x0002` reward waiting (`0x8002` on 3, 35 and 38: the NPC service not yet
used), `0x1000` added by the game in the difficulty being played.

One difficulty of a game-written character that finished it (copied by `save_items` for `"progress"`): words 0-28
`0x0001`, 29-31 `0`, 32 `0x0001`, 33-34 `0`, 35-40 `0x0001 0x0001 0x0081 0x0001 0x0001 0x0401`, 41 `0x8001`, the
rest `0`. Loaded in game (the port, Slot3, 3.4, loader 1.4.0): all three difficulties selectable, every quest in
the log "completed in a previous game", all 39 waypoints in the menu, the same after Save and Exit and a reload.

Side effects, checked in game on that load:
- **Anya's resist scroll** is not a saved stat: the game adds +10 to every resistance for each difficulty whose
  Prison of Ice word has bit `0x80`. All three set: -70% in Hell with no gear; the same character with `0x0001` there
  shows -100%. `modkit/char_sheet.py` counts it.
- **Points and life** are not granted on load (unspent points and life were the same after Save and Exit), so a
  writer that marks quests done adds their rewards to the totals itself, once per difficulty: 5 stat points (Lam
  Esen's Tome), 4 skill points (Den of Evil, Radament, 2 from Izual) and 20 life (Golden Bird). These are the
  retail rewards; a mod that changes them needs its own numbers.
- **NPC services** (Charsi's imbue, Larzuk's socket, Anya's personalize) count as used with `0x0001`; `0x8002`
  leaves one waiting.

## D2RLoader sidecar `<name>.d2rl`

| Offset | Size | Field |
|---|---|---|
| 0x00 | char[4] | `D2RL` |
| 0x04 | u16 | version 2 |
| 0x06 | u16 | header size `0x2c` |
| 0x08 | u32 | body length |
| 0x0c | 32 | SHA-256 of the body (file offset 0x2c to the end) |
| 0x2c | | body |
| 0x34 | u32 | copy of the `.d2s` checksum |
| 0x38 | u32 | copy of the `.d2s` file size |
| 0x3c | 32 | SHA-256 of the whole `.d2s` |

All offsets are file offsets (verified on real sidecars: version 2, header 0x2c, body 529 bytes, file 573 bytes).
**After any `.d2s` edit, update in this order**: `.d2s` size and checksum, sidecar
checksum copy (0x34) and size copy (0x38), sidecar `.d2s` hash (0x3c), then the body hash (0x0c). A mismatch makes
the character **silently disappear** from character select (a sidecar-only mismatch greys it out, per the D2RLoader
guide's "Environment badges").

## Character stats ("gf")

After the marker `gf`: a bit-packed list (LSB first) of `stat id`, then the parameter (itemstatcost `CSvParam`
bits, if any), then the value in itemstatcost **`CSvBits`** bits. Under D2RLoader's **extended** save format the
stat id is **16 bits** and the list ends with `0xffff` (retail D2: 9-bit ids, end `0x1ff`). Life/mana/stamina are
stored `<< 8`. Pad to a byte at the end.

Useful rules: experience.txt row L is the experience at which level L+1 starts; charstats
`LifePerLevel`/`ManaPerLevel`/`StaminaPerLevel` are quarter points per level; `StatPerLevel` and
`SkillsPerLevel` give unspent points.

## Class skills ("if")

After `if`: **one byte per class skill** (hard points), in the order of that class's skills by skill ID. Retail:
30 bytes (30 class skills). With D2RLoader's extended format a class can have more (an overhaul ran several times 30).
Setting a byte works with the checksum and sidecar updates.

## Items ("JM" + u16 count)

Bit-packed (LSB first), each item padded to a byte. Retail 3.3 layout, as decoded:

| Field | Bits | Notes |
|---|---|---|
| flags | 32 | 0x10 identified, 0x800 socketed, 0x10000 ear, 0x20000 starter, 0x200000 simple, 0x400000 ethereal, 0x1000000 personalized, 0x4000000 runeword |
| (3.3) | 8 | 0x05 on every item seen |
| version | 3 | 5 |
| location, equip slot, x, y, page | 3, 4, 4, 4, 3 | |
| code | Huffman, 4 chars | D2R's item-code tree |
| simple items | 1 + 128, then 1 | unique-id flag + 128-bit id, socket bit; done |
| sockets filled | 3 | |
| item id | 32 | |
| item level, quality | 7, 4 | |
| picture flag, class-specific flag | +3, +16 | auto-affix id is 16 bits in 3.3 (11 in 2.x) |
| quality fields | | set/unique id, affixes, rare names (3.3 widths not verified) |
| defense / durability | itemstatcost `Save Bits` / `Save Add` | |
| stats | 16-bit id, `Save Param Bits`, `Save Bits` (value + `Save Add`) | end `0xffff` |

### Extended items, version 6 (D2RLoader 1.4.0)

Save version word `0x44520006`, item version 6. Read and written by `modkit/save_items.py`
(`python -m modkit.save_items --help`). Evidence: 218 game-written saves from a mod's test slots (all eight classes,
D2R 3.4 build 95032, D2RLoader 1.4.0-beta) decode and re-encode byte for byte, and eight characters written from loadouts loaded in game with full gear,
kept it through Save and Exit and a reload (#435). LSB-first, as above; differences from the retail table:

| Field | Bits | Notes |
|---|---|---|
| flags, version, mode | 32, 8, 4 | version `6`; mode `10` on every record seen. `0x10000000` adds a trailing field (below) |
| location, equip slot, column, row, page | 3, 4, 4, 4, 3 | equipped records repeat the slot as the column; socket children use location **6** (location 4 made the engine drop them) |
| simple records | quest difficulty 2 (quest items with `questdiffcheck`), GUID flag + 128, 1 bit, then a 9-bit quantity when misc `stackable` or `AdvancedStashStackable` is 1 | gems and runes in sockets are simple records |
| quality fields | | magic: prefix 16 + suffix 16, ids count every magicprefix/magicsuffix row, the `Expansion` row too. Set/unique: 16 (zero-based record). Rare/crafted: name 16 + name 16, then **8** affix slots (flag + 16) |
| runeword | 16 | the game writes `0x5000 \| (runes.txt record + 27)`; `0x2000 \| ...` also loaded |
| tome | 5 | before the GUID, for `tbk`/`ibk` |
| GUID | 1 + 128 | |
| quantity flag | 1 | |
| defense, durability | `Save Bits` of armorclass, maxdurability, durability | current durability only when the maximum is not 0 |
| quantity | 9 | when `stackable` is 1, or `AdvancedStashStackable` is 1 and the quantity flag is set |
| stash-stack bit | 1 | when `AdvancedStashStackable` is 1 (gems, runes, some keys; not quivers or tomes) |
| sockets | 4 | when flag `0x800` is set; may exceed the base's `gemsockets` (a mod's socket corruption) |
| set mask, lists | 5, then one stat list per set bit | quality 5 |
| stats | 16-bit id, **32-bit** param when `Save Param Bits` is set, `Save Bits` | sorted by id; then a runeword list when flag `0x4000000` |
| flag `0x10000000` field | 52 | a time-like value; the records seen bound the width to 51-53 bits |
| end | 1 zero bit (8 when the stash-stack bit is 1), then zero padding to a byte | so a record ending on a byte boundary still gets a zero byte: without it the next item's header was read wrong and the gear corrupted |

A mod's item corruption is ordinary stats: a cube recipe adds `corrupted` (param 0, value = the outcome number),
`corruptor`, and the outcome's mods; a socket outcome sets the socket count. Game-written corrupted items carry
`corruptor` values above the recipe's 1001 (observed 1312-1901).

Set lists: set list *i* holds setitems `aprop{i+1}a/b` (a Tal Rasha amulet stores its 3-piece `cast2` in list 2). With
`add func` 2 list *i* is active with *i*+2 pieces worn, with 1 when the set's *i*-th other item is worn; a decoded
item's merged stat lines therefore overstate a partial set (the Combustor's FCR is 155, not 175).
`python -m modkit.save_items --sheet <char.d2s> --excel <excel> [--text]` (`modkit/char_sheet.py`) totals a save's
gear into the character sheet with breakpoints, as JSON (schema `modkit.char_sheet/1`) or text (#439).

### Corpse, mercenary and golem (version 6)

After the character's `JM` list, in order (saves the port's game wrote, D2RLoader 1.4.0):

| Part | Layout |
|---|---|
| corpses | `JM`, u16 count (0 or 1), then per corpse 12 bytes (u32 unknown, u32 x, u32 y) and the corpse's own `JM` item list |
| mercenary | `jf`; while one is hired (header merc id not 0), its `JM` item list with the same records as the character's: equipped (location 1) with the character's slot numbers, socket children after their parent and not counted. With none: nothing, `kf` follows |
| golem | `kf`, a u8 (1 = an item follows), then the trailer (`01 00 6c 66 00 00` seen) |

The merc item records round-trip byte for byte with the character's codec. Which item a mercenary can hold comes from
data: the type's `Class` is a monstats row (counted without the `Expansion` divider), its `rightArmItemType` and
`leftArmItemType` are the item types for the two arms (`none`: nothing) and `canNotUseTwoHandedItems` refuses
two-handers. The other slots are the ones the mod's `hirelinginventorypanelhd.json` shows (D2R's own: head, torso and
the two arms); the port's panel adds neck, rings, belt, boots and gloves, and its mercenaries wear all ten.
`modkit.save_items` writes all of this from a loadout's `mercenary` block.

In game (the port, D2R 3.4 build 95032, D2RLoader 1.4.0, 2026-12-06): a level 99 Sorceress written with an
Act 2 Might mercenary (type 35) wearing ten items loaded in Hell, showed "Level 98 Desert Mercenary" with all ten
items, and kept them through Save and Exit and a reload. A type whose hireling.txt rows have **`Act` 0** (the port
Resurrected's Holy Freeze, types 10 and 34) cannot be loaded: the game asserts `mc != 0` in
`D2Game\src\Unit\SUnitProxy.cpp` line 46 and crashes as the character enters the game. Only Act 1-5 types are
hirable mercenaries.

## What is safe to hand-edit

| Edit | Safe? |
|---|---|
| Level (header + stat 12), experience, stat points, skill points, base stats | Yes (fix checksum, size, sidecar) |
| Class skill bytes ("if") | Yes |
| Gold | Likely (not tested) |
| Progression, waypoints, quests | Yes, with `modkit.save_items` `"progress"` ([layout above](#quests-and-waypoints-woo-ws)) |
| **Items under the extended format** | **Version 6 only:** with `modkit.save_items` ([layout above](#extended-items-version-6-d2rloader-140)), or by the verified procedure in [save-editing.md](save-editing.md) (game-written template, byte-exact round trip first, one loader version and schema). Personalized items and custom pages are unverified; rare, crafted and set items decode and re-encode byte for byte but have not been written and loaded in game. Hand-built items without that procedure made characters vanish even with correct checksums and hashes |
| Item widths after changing itemstatcost `Save Bits`/`CSvBits` | Existing saves break: decide widths before release |
| Quest words, for test characters | Yes, closed save. Reset the quests a test needs: D2R runs a quest's kill handler only while the quest is open in that difficulty, so a test that passed once fails on the same character later |

For quick test items, D2RLoader's debug-mode **Item Spawner** is still the lowest-risk source. To write items offline,
use `python -m modkit.save_items` (a whole version-6 character from a loadout, loaded once in game afterwards) or
follow [save-editing.md](save-editing.md), and respect its limits.

## Notes

- Retail starter items may not decode with the retail Huffman table under the extended format (a Paladin starter
  item did not), another sign the extended item layout differs.
- **Item stats must fit their save widths.** A property with function 28 (stat layer = param) on a stat that has
  no `Save Param Bits` makes D2R's item writer assert (`Items.cpp` `ptItemStats`) and write nothing: the item packet
  is an empty header and the client crashes (`BC_ASSERT: hUnit`, then a null read in the item packet handler) the
  moment such an item drops, is gambled or comes out of the cube. 1.13c's writer skipped the layer instead. Fix the
  data: clear the parameter, or give the stat param bits before players have saves.
- Files next to `<name>.d2s`: `<name>.d2rl` (D2RLoader sidecar), `<name>.key` (key bindings), `<name>.map` and
  `.ma0`-`.ma3` (explored automap per level `Layer`; a cel above the atlas's 1,498 or a `Layer` of 100+ corrupts it,
  [engine-limits.md](engine-limits.md)). The mod's save folder also holds its own `Settings.json` (Quick Cast and
  the other options are per mod).
- The shared stash is a separate file per mod save folder (`SharedStashSoftCoreV2.d2i`); it must stay valid (an
  empty valid stash is fine). The folder also holds `Settings.json` and loot-filter files (`*.fltr`).

## The extended-save marker

The first four bytes after the signature tell the formats apart.

| Source | What it says |
|---|---|
| PluginSDK 0.4.0 README ("Inventory and Custom Player Pages") | Extended character version `0x44520006` and item version 6. Earlier extended saves (`0x44520005`, item version 5) still load and use the new format after their next save |
| A scan of the first 8 bytes of 1,051 `.d2s` files (test-slot characters and loader backups, written up to 2026-11-12 by loader 1.3.0-1.3.1) | 844 read `69 00 00 00` (retail: u16 `0x69`, then zero). 207 read `05 00 52 44` (u32 `0x44520005`, extended). **None** read `0x44520069` or `0x44520006` |

So the u32 at 0x04 is `0x44520000 | extended version`: `RD` (`0x52 0x44`) in bytes 0x06-0x07, the version in the low
16 bits. Both numbers are right for their loader version: **5** on saves written by loader 1.3.1, which ships SDK 0.3.0
services ([d2rloader-capabilities.md](d2rloader-capabilities.md), "Loader and SDK differ"); **6** is documented by the
SDK 0.4.0 README for a loader that carries its custom-page change, and the scan above found none. Version 6 has since been written and round-tripped by hand ([save-editing.md](save-editing.md)). A tool must not compare the whole u32 to one constant. Test
bytes 0x06-0x07 for `RD` to tell extended from retail, and read the low 16 bits as the extended version
(`testing/lod_checks.py` does the first).

`0x44520069` was an earlier note, never seen in a scan. It is most likely the retail version value `0x69` read
together with the `RD` bytes (inference). If a save ever shows `0x06`, it was rewritten by a newer loader, one-way
(below).

## Retail and extended compared

The format is chosen per mod with `[d2rcore.save_format] mode = "extended"` in the mod's
`d2rloader/config/d2rloader.toml` ([tables.md](tables.md)); retail is the default. Source tags: **doc** = the loader's
changelog (1.3.0-beta, 1.1.0-beta), guide or the PluginSDK README; **code** = read in this toolkit or in a public
Rust `.d2s` parser (v96-v105); **observed** = seen in this toolkit's own tests, not root-caused; **unverified** = not tested in game.

| Fact | Retail (`.d2s` v105) | D2RLoader extended | Source |
|---|---|---|---|
| Loads where | Retail D2R and D2RLoader | D2RLoader with extended mode on, nowhere else ("cannot load in retail D2R or with extended mode disabled") | doc |
| Character stat id ("gf") | 9 bits, list ends `0x1ff` (ids 0-510) | 16 bits, ends `0xffff` | code |
| Item stat id | 9 bits, ends `0x1ff` | 16 bits, ends `0xffff` (item version 6, one tested schema; other schemas unverified) | observed ([save-editing.md](save-editing.md)); code |
| Class skills ("if") | exactly 30 bytes, one per class skill | more than 30 allowed | doc |
| Skill ids inside items (oskill, charges, chance-to-cast) | bounded by the stat's `Save Param Bits` | full skill id up to 32,767 | doc |
| Magic prefix / suffix id | 11 bits (rows 0-2047) | wider ("preserve the wider affix IDs") | code; doc |
| Rare name ids | 8 bits each | not stated | code |
| Unique / set id | 12 bits, shared field (rows 0-4095) | high ids need extended (tables go to 32,768 rows) | code; doc |
| Runeword id | 16-bit field | not stated | code |
| Item x / y | 4 bits per axis, so a grid is at most 16 x 16 | same | doc |
| Character file size | 65,535 bytes | **1 MiB** | doc |
| Custom player pages (plugin inventories) | 1, and the save does not record which plugin owns it | **up to 247**, each identified by plugin scope + plugin id + `logicalId` | doc |
| Hand-built items | retail layout decoded here | Early history: two hand-built items were rejected and the characters vanished with correct checksums and hashes (root cause unconfirmed). Later, items written by the scoped procedure in [save-editing.md](save-editing.md) loaded and survived a Save and Exit | observed |
| Public parsers | read v96-v105, widths from `itemstatcost` | none found | code; unverified |

Retail D2R character stat ids in 3.3 use ids 0-367 (build 93847 `itemstatcost` has 368 rows), well inside 510.

**The sidecar** `<name>.d2rl` (written beside both formats) records the saved mod, plugins, native save identity and
the `itemstatcost` schema (changelog 1.1.0-beta), plus the hashes above. A save from a missing, different, older or
incompatible environment gets one combined warning. The body layout beyond the hashes is not documented.

**Format is permanent per character.** Nothing documents a retail-to-extended or extended-to-retail conversion, and
the loader guide says changing the default mod does not convert a character. Turning extended on after players made
characters is therefore unverified at best: decide before the first release. The toolkit installer writes the extended
`d2rloader.toml` only when the file is missing, and never overwrites an edited one. The validator checks the 30-class-
skill rule only when extended saves are allowed; it does not check ids above the retail widths (511 stats, 2047
affixes, 4095 uniques and sets).

## Loader updates and extended saves

| Fact | Source |
|---|---|
| The extended format first shipped in loader 1.3.0-beta (2026-09-15); 1.3.1-beta followed on 2026-09-24. Every release is labelled beta | doc |
| The save tools (`modkit/saves.py`, `testing/save_edit.py`) refuse any version word but `0x69` and `0x44520005`, so the pinned stat editor cannot open a loader 1.4.0 save (`0x44520006`). Manual byte edits plus `modkit.saves.finalize` do work on one: see [save-editing.md](save-editing.md). `modkit/save_items.py` reads and writes only `0x44520006` (item version 6) | code; observed |
| It has changed once (not yet in saves written by loader 1.3.1): SDK 0.4.0 moved the character version `0x44520005` to `0x44520006` and the item version 5 to 6. Older saves still load and **are rewritten in the new format on their next save**. Old custom-page items do not name their plugin: load and save them once with only their original page active | doc |
| Whether an older loader reads a save written by a newer one is not documented: assume one-way | unverified |
| Multiplayer checks the save format; TCP/IP also checks loader version, mod, shared plugins and the `itemstatcost` schema | doc |
| Server and shared plugins are recorded in the character's plugin history; client-only plugins are not | doc |
| A missing custom-page provider: the loader copies the save to `D2RLoader Backups\Recovery`, loads the character **without those items** and warns. If the copy fails the load stops; other placement errors also stop it | doc |
| The loader backs up offline characters and shared stashes before each session's first save, keeping 1-100 snapshots in `D2RLoader Backups` (one folder for every mod, not per savepath) | doc |

The extended layout belongs to the loader's authors: a loader update can migrate saves forward without asking. Keep a
corpus of test characters and load them in every candidate loader before a release.

## When the host writes a save

Upstream static reading of D2R 3.3 build 93847, with high confidence for the timer and forced saves. The
host records the last write on a millisecond clock. After strictly more than 30 seconds the save walk writes
every player with a unit, including unchanged players. NPC buying, selling and identifying, scroll decipher,
and hardcore death can force a save and restart the timer. A player's departure also saves the other players.
See the [registry](d2r-93847-addresses.md#host-save-and-client-ui-research-build-93847) and
[upstream audit](upstream-engine-research.md). Retail and extended serialization rules still apply.

## Savepath

`"savepath": "<X>/"` in modinfo.json sets the folder (`...\Saved Games\Diablo II Resurrected\mods\<X>\`), apart from
retail. It holds the mod's shared stash, `Settings.json`, loot filters, and beside each character its `.d2rl`, `.key`,
`.map` and `.ma0`-`.ma3`. **Changing `savepath` hides the old characters**: nothing moves or converts them, and
character select shows only the new folder. The same savepath under another mod loads these characters against
foreign tables (unverified; the default-mod trap is in [d2rloader.md](d2rloader.md)). Treat the value as frozen with
the tables ([tables.md](tables.md), "Freeze before release"). If a project's install step rewrites both modinfo files
from `mod.json`'s `savepath` on every install, `mod.json` is the value to freeze.
