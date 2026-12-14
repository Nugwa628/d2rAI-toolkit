# D2RLoader plugin template

A minimal mod-scoped D2RLoader plugin for Diablo II: Resurrected. Copy this folder into your mod project and extend
it. It is the part of an overhaul that data files alone cannot do: new skill functions, formula codes, hooks on
engine functions.

Target: **D2RLoader 1.4.0-beta with PluginSDK ABI 5.** The engine addresses are found by signature
(see [Engine addresses by signature](#engine-addresses-by-signature)): on build 93847 from its cache, on
another build by a scan of the image. A part gated on its addresses runs wherever all of them are found exactly once,
and stays off, naming the address, where one is not. A part that reads fixed `d2r::rva::` values runs only on build
93847's image (PE timestamp `0x6ab3782c`).

| File | What it is |
| --- | --- |
| `src/plugin.cpp` | Entry point: `PluginInfo`, the parts table (`g_parts`), the status console command |
| `src/plugin.rc` | Plugin manifest resource (RCDATA 1001 stores ABI 5 from the SDK). D2RLoader reads it before loading; without it the DLL is rejected as "an old alpha plugin". Keep it in every plugin |
| `../shared/plugin-common` | The toolkit's shared plugin library, linked as `plugin_common`: log, image check (`build_guard.h`), off switch, environment guard, crash guard, the build 93847 bindings (`rvas_93847.h`, `d2r.h`). See its README |
| `src/sound_guard.*` | Sound-table guard: catches sound ids past the loaded table (the first-start cache) and asks for a restart |
| `src/item_type_check.*`, `src/item_type_ids.h` | Item type id self-check: the ids D2R.exe tests by number, against the mod's |
| `tools/item_type_ids.py` | Checks a built itemtypes.txt and writes `item_type_ids.h` |
| `src/skill_functions.*` | Example of a new server skill function (`srvdofunc` 172, a missile fan) |
| `src/skill_router.*` | One srvdofunc slot (190) shared by any number of skills by skill id (`skill_router::Add`, `InstallRouter`), and the signatures of D2R's missile function tables |
| `src/hook_example.*` | Example inline hook (Whirlwind's hit delay `0x56ac00`, passed through and counted) |
| `CMakeLists.txt`, `build.ps1` | Build |

## Build

You need CMake 3.29 or newer and Visual Studio with the C++ workload. The toolkit is found with the shared finder
(`cmake/FindD2rToolkit.cmake`, `docs/toolkit-finder.md`): `-DMODKIT_TOOLKIT_DIR` / `build.ps1 -Toolkit`, else the
`D2R_TOOLKIT` environment variable, else the toolkit around the template, else a `d2rAI-toolkit` folder up the tree. The
PluginSDK comes from its `third_party/PluginSDK` (a git submodule: in a fresh clone or worktree run
`git submodule update --init third_party/PluginSDK` first, or pass `build.ps1 -Sdk <main checkout>/third_party/PluginSDK`) and the shared library from its `shared/plugin-common`.

```powershell
powershell -ExecutionPolicy Bypass -File build.ps1                    # -> build\Release\mod-core.dll
powershell -ExecutionPolicy Bypass -File build.ps1 -Name my-mod-core  # another DLL / plugin id / command name
powershell -ExecutionPolicy Bypass -File build.ps1 -Mod MyMod -SoundRows 5100  # turn on the mod and sound checks
powershell -ExecutionPolicy Bypass -File build.ps1 -Source C:\mymod\plugin -Toolkit C:\tools\d2rAI-toolkit
powershell -ExecutionPolicy Bypass -File build.ps1 -Tests              # also build and run the game-free tests (skill router) with ctest
powershell -ExecutionPolicy Bypass -File build.ps1 -Name my-mod-core,my-mod-ui   # a project with two plugins (below)
```

### Several plugins in one project

`modkit_add_plugin(<id> [VERSION v] [MOD folder] [SOUND_ROWS n] SOURCES ...)` (defined in `cmake/ModkitPlugin.cmake`: a mod's own plugin project calls `include(ModkitPlugin)` after `find_package(D2rToolkit)` and `add_subdirectory(<toolkit>/shared/plugin-common)`, and `build.ps1 -Source <its folder> -Name a,b` builds it) builds one DLL
`<id>.dll` that links `plugin_common`; call it once per plugin (each with its own `plugin.cpp`, `plugin.rc` and parts
table). `build.ps1 -Name a,b` (also under `-File`, where the list arrives as one string and is split) checks that every DLL was produced. `-Mod` and `-SoundRows` reach only the first plugin; the others take theirs from their own `modkit_add_plugin(... MOD ... SOUND_ROWS ...)` call. Each plugin has its own off file, log and console
command, named by its id.

`build.ps1` does the same as these commands:

```powershell
cmake -S . -B build -A x64 -DMODKIT_PLUGIN_NAME=mod-core -DMODKIT_MOD_NAME= -DMODKIT_SOUND_ROWS=0 [-DMODKIT_SDK_DIR=<PluginSDK>]
cmake --build build --config Release
```

CMake variables: `MODKIT_PLUGIN_NAME` (default `mod-core`) sets the DLL name, plugin id, console command and
off-file name. `MODKIT_PLUGIN_VERSION` (default `0.1.0`) is the plugin version; bump it with every release, because
shared plugins must match between host and client in multiplayer. `MODKIT_MOD_NAME` is the mod folder the plugin
ships in (`mods\<name>`); empty skips the mod checks. `MODKIT_SOUND_ROWS` is the row count of the mod's sounds.txt;
0 means the mod adds no sounds. `MODKIT_SDK_DIR` and
`MODKIT_COMMON_DIR` override the PluginSDK and shared library paths (normally they come from the toolkit found). The
build uses the static CRT, so the DLL does not need the VC++ redistributable, and compiles with `/W4 /permissive-
/utf-8`. `build/` is git-ignored.

## Install and loading

Copy `build\Release\<name>.dll` to:

```text
<game>\mods\<Mod>\d2rloader\plugins\
```

The plugin declares `Shared | ModScopedOnly | NativeHooks`:

- **Shared**: it runs on both server and client. It is recorded in the character's plugin history and must match in
  TCP/IP games.
- **ModScopedOnly**: it loads only from the mod's own plugin folder, and only while that mod is active
  (`-mod <Mod>`). Your hooks never touch the unmodded game or other mods.
- **NativeHooks**: it may patch game code.

Fully restart the game after replacing the DLL.

### ABI 5 smoke check

Install the built template in a D2RLoader 1.4.0-beta test slot for the active mod. To exercise only the SDK
listener and environment guard, put `soundguard typeids skills hook` in `<name>-off.txt` beside the DLL.
Start the slot and confirm it reaches the menu. Check the plugin log for the version's `loaded` line and
`lifecycle on: GameJoined listener registered`. Join a single-player game with a test character and look for
`lifecycle: GameJoined listener fired` in the same log. Save and Exit, then stop the slot.

## Logs and status

- The plugin's log is `<game>\mods\<Mod>\d2rloader\logs\<name>.log`, rewritten each launch. The first line has the
  plugin version, the mod, the D2R version, the image stamp and the DLL's path. Then one line per part, such as
  `mod-core: skills 1/1 installed: srvdofunc 172 missile fan` or `mod-core: typeids ok: 25 of 25 sites`.
- The loader's log is `<game>\d2rloader\logs\d2rloader.log`. Game asserts appear after "startup complete". Crash
  reports go to `<game>\d2rloader\crashes\*.log`, and D2R's own log is `blz-log.txt` in the game folder. Crash
  dumps go to `%LOCALAPPDATA%\CrashDumps\D2RLoader.exe.<pid>.dmp`.
- In game, type the console command `<name>` (by default `mod-core`). It prints the version, the image check, the
  off-file contents, the live status of every part and the other plugins loaded.

## Diagnosis switch

You can create `<name>-off.txt` next to the DLL (for example `mods\<Mod>\d2rloader\plugins\mod-core-off.txt`) and
list feature words to leave out. Separate the words with spaces, commas or new lines. Case does not matter.

```text
skills hook
```

The template's parts and their words:

| Word | Part | Runs on |
| --- | --- | --- |
| `envguard` | Environment guard | any image (no game address) |
| `soundguard` | Sound-table guard | build 93847 (fixed RVAs) |
| `typeids` | Item type id self-check | build 93847 (fixed RVAs) |
| `skills` | Server skill functions | any build where its entries are found (`SkillFunctionUses`) |
| `hook` | Example inline hook | any build where its entry is found (`HookExampleUses`) |

When the game crashes or misbehaves, leave out half of the parts, restart, and repeat until you find the cause.
Delete the file for normal play. Each part you add gets its own word (a row in `g_parts` in `plugin.cpp`). You can
also add opt-in words, such as a trace that is only on when its word is listed.

## Guards

The guards change nothing in the game. They find the setups that break a mod and say so in the log and the status
command. Keep them in every release: they turn "it crashes" into one log line.

| Guard | What it catches | What it does |
| --- | --- | --- |
| Build (`build_guard.h`, `d2r::Bind`) | Another D2R or D2RLoader image (TimeDateStamp is not `0x6ab3782c`), or an engine address its signature does not find exactly once | Parts with fixed RVAs stay off; a part gated on signatures stays off only if one of its entries is not found, and its line names it. Logs the stamp, D2R's version string and how many addresses resolved |
| Environment (`env_guard.*`) | D2RLoader runs another mod (`default_mod`), this DLL sits outside `mods\<Mod>`, a second copy is loaded, other plugins | Warns at load and again 15 s later. Lists other plugins. It does not try to work with them |
| Sound table (`sound_guard.*`) | The first start after an install builds D2R's cache and loads only D2R's sounds; the mod's sound ids are past the table | Makes the read return "no sound" instead of crashing; logs once and asks for a restart |
| Item type ids (`item_type_check.*`) | The mod's itemtypes.txt moved a row D2R.exe tests by number (for example rune 75) | Logs each mismatch. Fix the data |

Background: [knowledge/d2rloader.md](../knowledge/d2rloader.md) and
[knowledge/porting-classic-mods.md](../knowledge/porting-classic-mods.md).

### Item type ids

`src/item_type_ids.h` holds the mod's ids for the codes D2R tests by number. It ships with D2R's values. Regenerate
it from the mod's built itemtypes.txt after every change, and fail the build when it exits 1:

```powershell
python plugin-template/tools/item_type_ids.py <project>\out\data\global\excel\itemtypes.txt plugin-template\src\item_type_ids.h
```

It prints `item type ids ok: 10 of 10 as D2R` or one line per wrong code.

## Engine addresses by signature

A D2R patch moves every address. So a part names its addresses as **signature entries** (`sigscan::Entry`, the
format is in [plugin-common's README](../shared/plugin-common/README.md#engine-addresses-by-signature)): a byte
pattern that matches only there, with `??` over what changes between builds, and how to get the address from the
match. At load, `d2r::Bind()` resolves the shared ones (`d2r::sig::<Name>`, every address in the toolkit's
`rvas_93847/`), and the plugin resolves its own (`ResolveHookExample`). A known build takes the RVAs from its cache
and scans nothing; another build is scanned.

Each part lists the entries it reads in its `uses` (the fifth field of its `g_parts` row). It installs only when
all of them resolved; otherwise only that part stays off, and its line says which one:
`skills off: engine address CreateMissile not found on this game image`.

- **Shared addresses:** read them through the entry: `d2r::sig::SrvDoTable.rva`, `d2r::Engine<Fn>(d2r::sig::X)`.
  `d2r::api` is bound from the entries of the same names, so list those you call (`skill_functions.cpp`'s `Uses`).
- **Record offsets** (`rva::SkCalc1`, `rva::UnitType`, ...) are known for build 93847 only. A part that reads any
  lists `d2r::sig::RecordOffsets`, so it stays off on a build whose offsets nobody has checked.
- **Your own addresses** stay in your plugin: declare an entry and its RVA on each build you know, as
  `hook_example.cpp` does, and resolve them after `d2r::Bind()`. Make the pattern from the dump: the function's
  first instructions, longer until it is unique, `??` over rip-relative displacements and call / jump targets
  (`tools/make_signatures.py` shows the rules). An address only valid on one build, with no pattern, is an entry
  with the pattern `""` and a row in that build's cache: it resolves there and stays off elsewhere.
- **A part that reads fixed `rva::` values** (yours or the toolkit's) has no `uses` and runs on build 93847 only,
  as `soundguard` and `typeids` do here. Never list `uses` on a part that still reads one.

## Adding a server skill function (srvdofunc)

When a skill reaches its cast frame, the server calls `srvdofunc` from a table of 191 pointers (RVA `0x238ea00`).
D2R 3.3 uses slots up to 171, so **slots 172-190 are free**.

1. In `src/skill_functions.cpp`, write a function with this signature:
   `int64_t Fn(d2r::Game* game, d2r::Unit* unit, int32_t skillId, int32_t level) noexcept`.
   Return non-zero when the skill ran. Check every pointer, and never throw.
2. Build it from `d2r::api`:
   - `getSkillRecord` gives the skills.txt row. Read its columns with `At<T>(skill, d2r::rva::Sk...)`.
   - `d2r::EvalCalc(game, unit, skill, d2r::rva::SkCalc1, skillId, level)` evaluates a formula column.
   - `skillTargetXY` and `skillTargetUnit` give the target.
   - Fill a `d2r::MissileParams` and call `createMissile`.
   - Fill a `d2r::SummonParams` and call `summonPet`, then `setPetLevel`, `petSkillStats` and `addPetToParty`, as
     D2R's own summons do.
   - Use `unitStat` / `unitStatNoParam` for stats, and `api.unitSeed` + `d2r::RandomBelow` for D2's RNG.
   - Call `setUnitSkillFlag(unit, 1)` first, like D2R's own do functions.
   - Add the entry of every `d2r::api` function you call (`&d2r::sig::SummonPet`, ...) to `Uses` in the same file:
     the part is gated on them.
3. Add a row `{slot, Function, "name"}` to `Functions[]`.
4. In skills.txt, set the skill's **`srvdofunc` to the slot number** (for example `172`). Set `cltdofunc` to a client
   function that fits the animation, or 0. Missiles created on the server are sent to clients by the game.
5. Build, install, and check the log line `skills N/N installed`.

The slot is written with `PatchWriteU64(slot rva, 8 zero bytes, 8, function)`. The expected value of zero means the
write is refused, and reported as `FAILED`, if the slot is not empty. That way you never overwrite a D2R function or
another plugin's function.

## Adding an inline hook

1. Find the function in the dumped image (`tools/dump_image.py`, `tools/ghidra_analyze.ps1`), then decompile and
   disassemble it: `tools/ghidra_query.ps1 Decompile.java 0x<rva>` and `Disasm.java 0x<rva>`. Work out its
   arguments and its return type.
2. **Check whether D2RLoader already hooks it.** If the function entry is `FF 25 ...` (`jmp [rip+x]`), it is already
   hooked. Do not stack a hook on it. Use the D2RLoader service or D2RCore export for that function, or hook a
   caller or callee instead. `hook_example.cpp` checks this at runtime. The PluginSDK's `DiagnosticsService` can
   tell you who owns a patch.
3. Copy the entry bytes: **whole instructions, REX prefixes included** (for example
   `40 53` is `push rbx`, not just `53`), ending on an instruction boundary. There is no 14-byte minimum: the
   sound guard's hooks use 8-, 11- and 12-byte signatures and run in game. The bytes are checked against live
   code; give whole instructions. How D2RLoader covers its 14-byte jump beyond a shorter signature is not
   documented here, but the 8-byte signatures ran in game. If the bytes do not match the live code (wrong image, or someone else patched it), the hook
   is refused and nothing changes.
4. Declare the function type `noexcept`, and keep an `original` pointer:
   ```cpp
   using Fn = int32_t (*)(void* unit, void* weapon) noexcept;
   Fn g_original = nullptr;
   auto Hook(void* unit, void* weapon) noexcept -> int32_t { return g_original(unit, weapon); }
   context->InstallInlineHook(Rva, EntryBytes, sizeof(EntryBytes), Hook, &g_original);
   ```
5. Declare the function's address as a signature entry with its 93847 RVA in a cache, resolve it at load and list
   it in the part's `uses`, as `hook_example.cpp` does ([Engine addresses by signature](#engine-addresses-by-signature)).
   The hook reads the resolved `entry.rva`.
6. Give the hook a part word and a row in `g_parts` in `plugin.cpp`.

## Building a new game system

A system such as a mapping system or a new crafting bench is several parts in one plugin, next to a lot of data.
Plan it with [knowledge/new-game-systems.md](../knowledge/new-game-systems.md) before you write code. In the plugin:

- **One part per hook**, each in its own file with an `Install<Part>` function, a row in `g_parts` and an off-switch
  word (for example `mapportal`, `mapmods`, `maplevel`). Then a crash can be narrowed down by turning parts off.
- **Shared state in one place**, for example a per-game table ("this portal leads to that level, with these
  modifiers") that the parts read. Clear it when the game ends. Anything that must outlive the game belongs in item
  stats or the save, not in plugin memory.
- **Read the data, don't copy it.** Take tiers, modifiers and limits from the mod's tables (item stats, levels.txt
  columns) so the data lane can tune them without a new DLL.
- **Hooks from the registry first.** The [93847 registry](../knowledge/d2r-93847-addresses.md) already lists, for
  example, the portal maker, the cube's `Red Portal` output (`0x5da800`), the spawn-monster function and room to level. Confirm each
  one in Ghidra (signature, callers, entry bytes) before you hook it, and add what you find.
- **Count and report.** Every part shows its counters in the status command (`mapmods: 412 monsters changed`). That
  is how a test check or a player's report proves the part ran.

## Rules

- Fixed RVAs, record offsets and entry byte sequences are for build 93847 only; signature entries find the
  addresses on other builds. After a game or D2RLoader update, dump the image again, check which entries resolve
  (plugin-common's `sig_dump_test` against the new dump) and what each part's checks say, then add the new build's
  cache.
- Inline hooks need whole instructions with REX prefixes included (no fixed minimum length; the sound guard's 8-byte
  signatures run in game). Hook function types must be `noexcept`.
- Check for an existing D2RLoader hook (`jmp [rip+x]` at the entry) before you patch any engine function.
- **Never patch or move the unit state arrays.** D2RLoader 1.3.1 already syncs more than 512 states
  ("wide states") and reads D2R's own layout. A plugin that moved them broke all client state sync (monster hover,
  overlays).
- Prefer data over code. Many effects are an existing D2R function with different TXT values. Add only what D2R
  lacks.
- Use table slots only with an expected value (`PatchWriteU64` with zero bytes for empty slots, or the old pointer
  when you replace one).
- Keep every part switchable through the off-file.
- Log with `plog`. In a hot path, log only when `plog::Sample(counter)` is true.
