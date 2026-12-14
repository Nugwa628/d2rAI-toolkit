# Missile audit: missiles that draw in classic but not in HD

Two layers. The offline audit reads data only and explains most misses. The live sweep fires each missile in a test
slot and compares HD with legacy frames, so it also sees causes no data check can see (an engine path that drops a
visual, an owner-dependent path).

| Layer | Tool | Catches | Misses |
|-|-|-|-|
| Offline | `python -m assetkit.fx.missile_audit` | no HD key, missing or empty HD definition, `null` maps, skill-filtered-away layers, missing effect files, cloned skills left out of a filter, Attack-filtered chained missiles | anything decided at run time by the engine |
| Live | `testing/missile_sweep.py` + `testing/plugins/missile-sweep` | a missile the client really has that legacy draws and HD does not, per owner (player and monster) | see [Known limits](#known-limits) |

## Offline audit

```powershell
python -m assetkit.fx.missile_audit --root mod=<mod data> --root casc --tables <mod>/global/excel --out <dir>
       [--missile NAME ...] [--skill NAME ...] [--monster ID ...] [--fixes] [--live <dir>/missile_sweep.json]
```

Writes `<dir>/missile_audit.json` (every missile) and `<dir>/missile_audit.md` (findings by severity). The finding
codes are listed in the module docstring. `--fixes` writes proposals under `<dir>/fixes`, never into the mod.
A missile without legacy art (`CelFile` empty or `null`) is invisible by design and not reported.

## Live sweep

### Build and install the test plugin

The plugin is TEST ONLY: never ship it, install it only into a locked test slot, and remove it afterwards.

```powershell
cd testing/plugins/missile-sweep
powershell -ExecutionPolicy Bypass -File ..\..\..\plugin-template\build.ps1 -Source . -Name missile-sweep -Sdk <main checkout>\third_party\PluginSDK -Tests
copy build\Release\missile-sweep.dll <slot>\mods\<Mod>\d2rloader\plugins\
```

`build/` is git-ignored. The plugin accepts only the build 93847 image and the loader 1.4.0 image of the same compile
(`0x69a774a9`); on any other image it loads, logs it and leaves its command off. Every engine address is a signature.

Console command: `msweep <missile row> [player|monster] [skill id] [flags]`. It calls `ClientCreateMissile` on the UI
thread (the function a skill's cltdofunc calls in play), 5 subtiles screen-right of the player, flying screen-right.
`monster` uses the nearest living client monster, preferring one off screen. The reply goes to the console and one
line to `mods/<Mod>/d2rloader/logs/missile-sweep.log` (one line per command; no per-event logging). The server's
`CreateMissile` is not used: a missile it makes never reaches the client (checked live with flags 0x21, 0x820, 0x821).

### Run it

1. Lock a slot (never slot 1), install the plugin, start the game with the shared toolkit's `game_ctl.py start`.
2. Enter a game outside town (client missiles do not tick in town), e.g. Hell Blood Moor: `debug_mode`, `god 1`,
   `cheat nogethit 1`, `goto 2`, then `cheat monfreeze 1` (frozen monsters keep the frames still), and walk to open
   ground with nothing screen-right of the player. Start in the HD view.
3. Run:

```powershell
python testing/missile_sweep.py --slot 3 --tables <mod>/global/excel --out <dir> [--rows 944,947] [--missile NAME]
       [--owners player,monster] [--save-frames]
```

Default scope: every row with legacy art (`missile_audit.has_art`). Two passes (all HD, then all legacy, key `g` once),
then an HD recheck of every candidate. Each trial: 4 baseline frames (what changes between them is masked, plus a fixed
box around the player and its aura), the command, ~1 s of frames; `unit_probe` confirms the row appeared in the
client's missile table, and the plugin log confirms creation. The state is saved after every trial in
`<dir>/missile_sweep.state.json`: rerun with the same `--out` to resume; a trial the game crashed on is recorded and
skipped.

4. Stop the game, remove the DLL, restore and unlock the slot.

### Read and merge the results

`<dir>/missile_sweep.json`: `counts` and one result per missile and owner with every trial (`drawn`, `signal`/`need`
for the pixel detector, `blocks`/`block_need` for the block-mean detector, `seen`, `created`, `dirty`).

| Status | Meaning |
|-|-|
| `visible` | HD drew it in a clean trial |
| `missing-hd` | legacy drew it; every clean HD trial (3) drew nothing |
| `no-legacy` | legacy drew nothing (invisible by design, or not drawable here) |
| `inconclusive` | not created, never in the client's missiles, a noisy baseline, a leftover missile in flight, or a crash |

`--save-frames` writes PNG strips (baseline and three later frames) of every trial that did not draw: check each
`missing-hd` by eye before acting on it. Merge into the offline report with `missile_audit ... --live
<dir>/missile_sweep.json`: `live-missing-hd` (error) and `live-inconclusive` (info), per owner.

## Known limits

- **Status: the offline audit is the tool to trust; the live sweep is experimental.** Don't treat sweep verdicts as
  results until calibration is clean (below). The sweep's proven use today is the plugin alone: `msweep <row>
  [player|monster]` fires one missile on the client on demand. That makes it a fast harness for bisecting one missile:
  edit a column in the slot's copy of `missiles.txt`, restart, fire the missile, and look at HD.
- What the sweep suggests, not yet confirmed by eye: both detector versions called ZharBolts, fired through
  `ClientCreateMissile` by the player, missing in HD. If a frame pair confirms that, the port's ZharBolts miss comes
  from its missiles.txt row, not from Zhar as the caster. Its HD definition, release-point
  tracking and the caster's animation clips were all ruled out in game (the port's `docs/research/hd/zhar-missiles-hd.md`).

- Calibration (Hell Blood Moor, loader 1.4.0, 2026-12-08) is not clean yet. Ground truth: ZharBolts and
  ZharNovaOrbHitMissile draw in legacy but not HD; firebolt, fireball and nova draw in both. The per-pixel detector
  that made thin, dim HD missiles (arrow, javelin, spike1) visible also gave one false HD `drawn` for ZharBolts
  (monster) and ZharNovaOrbHitMissile (player) with the full-screen region: dim missiles and frame noise overlap at
  `MIN_PIXELS` 40. Until that is settled, a `visible` result is not proof for a dim missile, and a `missing-hd` result
  needs its frames checked.
- The missile is made by `ClientCreateMissile` with the params the plugin sets, not by the firing skill's own client
  function: a miss inside a cltdofunc, or one that needs the skill's target, is not reproduced.
- Fast missiles cross the screen in a few frames (~45 ms a screenshot); very short-lived ones may never be seen in the
  client table (`inconclusive`).
- Single player only; monsters must be frozen; weather and light flicker raise the noise floor.
- A full sweep of the port (938 rows x 2 owners) takes several hours and has not been run.
