# Strings

## Files

`data/local/lng/strings/*.json` (HD) and `data/local/lng/strings-legacy/*.json` (legacy mode text; a subset of the
same files). 93847 files in `strings/`: `bnet`, `chinese-overlay`, `commands`, `item-gems`, `item-modifiers`,
`item-nameaffixes`, `item-names`, `item-runes`, `keybinds`, `levels`, `mercenaries`, `monsters`, `npcs`,
`objects`, `presence-states`, `quests`, `shrines`, `skills`, `ui-controller`, `ui`, `vo` (+ `metadata/`). Also
per-language folders (`eng`, `deu`, ...) and `subtitles/`.

Each file is a JSON array (UTF-8 **with BOM**, CRLF line ends in D2R's files):

```json
{ "id": 1296, "Key": "Eskillname0", "enUS": "...", "zhTW": "...", "deDE": "...", "esES": "...", "frFR": "...",
  "itIT": "...", "koKR": "...", "plPL": "...", "esMX": "...", "jaJP": "...", "ptBR": "...", "ruRU": "...", "zhCN": "..." }
```

13 languages: enUS zhTW deDE esES frFR itIT koKR plPL esMX jaJP ptBR ruRU zhCN. Tables reference strings by `Key`
(e.g. items `namestr`, skilldesc `str name`, levels `LevelName`); layouts by `@Key`. Numeric keys (`"115"`) are
legal keys and stay as they are.

## Native loading (default): rules

1. **A mod's string file replaces the game's whole file of that name.** Ship complete copies of every file you
   touch (D2R's records + your changes + your new records), in both `strings/` and `strings-legacy/` where D2R has
   that file. A missing record shows its key in game.
2. **IDs**: `id` values are shared across all files and must be unique. **D2R matches string IDs by their low 16
   bits.** Use `data/local/lng/next_string_id.txt` ("NEXT VALID ID", **28106** in 93847) and count up, **skipping
   every value whose low 16 bits are already used** by any D2R string, and stay **below 65,536**. D2R's highest ID
   is 251780 (a single entry in `commands.json`; its low 16 bits are 55172, so skip 55172), its highest below
   65,536 is 28105 (12,245 strings in `strings/`).
   - Do **not** number new strings above 251780: a mod that does gets thousands of IDs that collide with D2R
     strings in their low 16 bits (an NPC's first greeting shows a skill name: an ID of 4 x 65536 + 45 answers
     for string 45).
   - That gives roughly 37,000 free IDs (28106..65535 minus used 16-bit values). Table string references use a
     two-byte pool (65,535) shared by all strings.
   - Use the same ID for a key in both `strings/` and `strings-legacy/`.
   - **Budget, counted in build 93847** (the `strings/` and `strings-legacy/` records): 21,904 records carry 12,138
     distinct ids. The ids have 12,138 distinct low-16-bit values and **no two distinct ids share them**, so D2R
     itself never relies on the collision. Only one id is 65,536 or more (251780). Free values from 28106 to 65535:
     37,429 (55172 is taken by the low bits of 251780). So appending numeric ids is safe **while they stay below
     65,536 and skip used low-16 values**; an id of 65,536 or more is the one that collides. (Older advice
     to avoid appending numeric ids at all was too broad: the hazard is the high ids.)
   - A key may keep a numeric name (`"115"`); that is the key, not the id, and has no limit.
3. **printf placeholders are a contract.** D2R formats some strings itself with `sprintf`-style calls, e.g.
   `sysmsg7-9` (the "was slain by" fragments joined to unit names), tooltip lines ("Durability: %d of %d",
   "Required Strength: %d"). When overriding a D2R key keep **the same placeholder list in the same order**
   (`%d`, `%s`, `%+d`, `%%` literal). A changed `%s` count reads a missing argument and **crashes** (the death
   message crash in an overhaul). Check with a regex over `%[flags][width][.prec][len]conv`; keep D2R's text
   where they differ.
4. Keys that the engine fills in (`%s` the skill name in a synergy header, etc.) need their placeholders even if
   your text doesn't want them.
5. Overriding a D2R key: change every occurrence (some keys appear in several files) in every language you
   support. Filling all 13 languages with your text stops non-English clients showing vanilla text that
   contradicts the mod.
6. Duplicate keys: D2R itself ships 121 duplicate IDs; don't add more.
7. **Multi-line skill text is stored in reverse line order.** Compared with the stock 1.13c string tables (found
   in the stock archives: `string.tbl` in d2data.mpq, `expansionstring.tbl` in d2exp.mpq, `patchstring.tbl` in
   Patch_D2.mpq), 195 multi-line strings in D2R's
   `skills.json` that stock also has: **162 are exactly stock's lines in reverse order**, none has the same order, and
   31 of the other 33 are an edited text with the first and last lines swapped. Other files with multi-line text
   (`item-gems`) keep stock order (6 of 7 identical). So when a classic skill description (lines separated by `\n`)
   is put into `skills.json`, reverse its lines or the description reads upside down. Check one description in game
   after the first import.

## D2RLoader namespaces (alternative, not used by the port)

From the PluginSDK's `LOCALIZATION.md`:

- Opt in with a top-level `"namespace": "<name>"` in `<mod>/d2rloader/metadata.json` (next to `schemaVersion`).
  Without it, mod strings use native loading (rules above). `modkit install` (and the release stager) writes it when
  `mod.json` has `"namespace": "<name>"`; without that key it writes none. Both rewrite `metadata.json` every time, so a
  `namespace` added to it by hand is overwritten on the next install: keep it in `mod.json`. The name is 1-256 ASCII
  letters, digits, `-`, `_` or `.`; `d2r` and `d2rloader` are reserved (the toolkit refuses other values).
- Namespaced string files: any filename under `data/local/lng/strings/`, records `{ "Key": ..., "enUS": ... }`
  without `id` (ignored). No fallback to English for missing languages.
- Table cells: unqualified keys always mean `d2r:<key>`; your own strings must be written `namespace:Key` in table
  cells, and the full `namespace:key` must fit fixed-size fields (affix names). Layouts: `@Key` (own) or
  `@d2r:strCancel`.
- Override any existing text with `{ "Key": "d2r:strCancel", "enUS": "..." }`; only the supplied languages change.
- The loader assigns two-byte references when tables load; the shared pool is finite (an error when full).
- Rebuild BINs after changing the namespace; packed MPQs need a `(listfile)` for arbitrary string filenames.
- Plugins own the namespace equal to their `PluginInfo.id`.

Namespaces avoid ID management and the complete-file rule; native loading keeps plain keys in tables (simplest
when converting existing data).


### Namespaced string IDs

On D2RLoader 1.3.1 and build 93847, upstream observed that keys referenced by table cells took temporary
16-bit IDs in load order. Key usage changes can move the IDs. Use full keys via the SDK's localization
service for plugin lookups and persistence. Upstream observed a missing table key stopping startup,
and a missing translation showing a placeholder. Fixed-width table keys need room for the namespace
prefix. Long-key handling remains unverified. See the [upstream audit](upstream-engine-research.md).
