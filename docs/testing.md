# Testing a mod in the real game

How to run Diablo II: Resurrected with your mod, check that it works, and take pictures of what happened. No human
needs to sit at the keyboard, and your own game and characters are never touched.

The tools are in `testing/`. They are plain Python 3.12+ (standard library only) and run on Windows, where the game
runs. Everything that needs Windows is behind a function, so the scripts also import and unit-test on other systems.

| Tool | What it does |
|---|---|
| `testing/game_slots.py` | Makes and syncs the game copies ("slots"), shows their state, and handles the queue locks. |
| `testing/game_ctl.py` | Starts and stops the game in a slot, takes screenshots, sends keys, clicks and console lines. |
| `testing/game_checks.py` | Runs named in-game checks and writes the results and screenshots. |
| `testing/release_install.py` | Puts the **published** release into a slot, the way a player gets it. |
| `testing/slot_finish.py` | Records verified source-build provenance and unlocks a stopped slot that follows a retain-build policy. |
| `testing/install_target.py` | A mod install script's gate: prints `slot=`, `config=`, `backup=` for `--game`, or `refused: <why>` (exit 2) for the source game, an unlocked or running slot, another config's slot, or a backup folder inside the game. |
| `testing/warps.py` | Makes `goto` lines for a level's DS1 reference spots, or a markdown doc for a list of levels. |
| `testing/force_ds1.py` | Test-only: pins a level to one DS1 variant in a slot's installed `lvlprest.txt`. |
| `testing/unit_probe.py` | Reads the client's units (monsters, missiles) from the game running in a slot, read-only; see [Reading units](#reading-units-unit_probe). |
| `testing/example_checks.py` | Five example checks. Copy it and make your own. |
| `testing/stock_checks.py` | Stock checks that hold for any mod (`slot-savepath`). Turn on with `modules = ["stock_checks"]`. |
| `testing/testing.example.toml` | The config. Copy it to `modkit-testing.toml`. |

**Agents running a check:** do not read this file whole. Read [Slots, locks](#slots-locks-and-the-queue), [Controlling the game](#controlling-the-game) and
[Practical hazards](#practical-hazards); grep the rest (Troubleshooting by error text) when needed.

Contents: [Quick start](#quick-start) · [Why slots](#why-slots) · [The config file](#the-config-file) ·
[Slots, locks and the queue](#slots-locks-and-the-queue) · [Controlling the game](#controlling-the-game) ·
[The harness protocol](#the-harness-protocol) · [Writing and running checks](#writing-and-running-checks) ·
[Screenshots and results](#screenshots-and-results) · [Test what players get](#test-what-players-get) ·
[Targeted tests and the full suite](#targeted-tests-and-the-full-suite) · [Who runs the check](#who-runs-the-check) ·
[Evidence levels](#evidence-levels) · [Practical hazards](#practical-hazards) · [Troubleshooting](#troubleshooting)

## Quick start

You need: Windows, a normal D2R install, D2RLoader in it, and a mod folder in `<D2R>/mods/<folder>`. For the click,
key and console commands you also need a plugin that implements the [harness protocol](#the-harness-protocol).
Screenshots, starting and stopping, and the first three example checks work without one.

```sh
# 1. Config: copy the example, then set game.install_dir, game.slots_dir and mod.folder.
cp testing/testing.example.toml modkit-testing.toml

# 2. Make the slot copies (slot 2 and 3). Slot 1 is your own game and is only read.
python testing/game_slots.py setup
python testing/game_slots.py status

# 3. Choose a permitted named slot from status. Make one attempt with --wait 0:
#    if none is free, stop, file a `ready-for-agent` issue for the run and report.
python testing/game_slots.py lock 2 my-lane --wait 0           # fails at once if slot 2 is taken

# 4. Put your mod into that slot (the slot copy skips the mods folder by default). Keeps the slot's own savepath.
MODKIT_RUN=my-lane python testing/slot_install.py --slot 2 my-project

# 5. Run the checks on that slot. MODKIT_RUN names you; screenshots and results go to ~/modkit-runs/my-lane/.
MODKIT_RUN=my-lane python testing/game_checks.py run --slot 2

# 6. Give the slot back.
MODKIT_RUN=my-lane python testing/game_slots.py unlock 2 my-lane   # PowerShell: $env:MODKIT_RUN='my-lane'; python ...
```

In PowerShell set the variable first: `$env:MODKIT_RUN = "my-lane"`.

The exit code of `run` is 0 when every check passed (skips are fine), 1 when one failed, 2 when it could not start.

## Why slots

Testing a mod means starting the game, loading characters, writing save files and sometimes crashing. Doing that in
the install you play on is how a character gets lost. Two agents sharing one install also overwrite each other's
files and kill each other's game.

So the tools work on **slots**: separate folders, each a copy of the game install, each with its own save folder.

| Slot | What it is |
|---|---|
| **1** | **Your own game** (`game.install_dir`). The tools read it, to make the copies. They never write to it, start it, stop it or lock it. Every command that would, refuses with exit code 2. |
| 2, 3, ... | Copies in `game.slots_dir` (`slot-2`, `slot-3`, ...). The number of slots is `game.slot_count` (default 3, so slots 1 to 3). Tests run here. |

What makes a slot independent:

- **Own files.** `setup` copies the install (`copy_mode = "copy"`), or hard-links the big read-only folders in
  `game.link_dirs` (`--link`, same drive only). A synced slot copies only files whose size or time changed, and never
  deletes anything.
- **Own saves.** `setup` writes `savepath` in the mod's `modinfo.json` files so slot 2 saves into
  `.../mods/MyMod-s2/`, never into your `.../mods/MyMod/`. The folder is created.
- **Lock guard.** Every `game_ctl.py` command except `status` and `start` (`stop`, `shot`, `key`, `click`, `console`,
  `harness`, `release`, `pair`, `moved`) refuses unless the slot's lock owner is this run (`MODKIT_RUN` or `--owner`), so a run
  whose `lock` failed cannot send input to, screenshot or stop another run's game. `start` refuses when another owner holds
  the lock. `game_slots.py check <N> <owner>` exits 0 only when `<owner>` holds the lock: call it before writing into a slot folder.
- **Own loader.** Slot N copies `D2RLoader.exe` to `D2RLoader-sN.exe`, so its process can be told apart. The tools
  also match a process by the folder its program file lives in, never by name alone, because every slot's game is
  called `D2R.exe`.
- **Owner on screen.** `game_ctl.py start` launches a hard link of the loader named after the slot's lock owner
  (`D2RLoader-s8-agent-492-uberdiab.exe` in Task Manager) and puts the owner in front of the window title
  (`[S8 #492 agent-492-uberdiab] Diablo II: Resurrected` on the taskbar and in alt-tab). `#492` is the owner's first
  all-digit part. `game_slots.py status` prints the names it matches.
- **Own loader config.** `setup` writes `default_mod = <mod.folder>` into the slot's copy of the loader config. A later
  `setup` does not overwrite that file, so edits you make in a slot stay.
- **Straight to character select.** `setup` (and `slot_install.py`, `release_install.py`) writes `"First Time": 1`
  into the slot save folder's `Settings.json`, so the game skips the logo videos and the gamma screen. `setup` also
  turns on D2RLoader's Gameplay > *Enable RotW legacy graphics keybind* in the slot's loader config.
- **Own window.** The window is resized to `game.client_size` and placed at `window_origin + window_step * (slot - 1)`.

`mods_policy = "skip"` (the default) leaves the `mods` folder out of the copy: you or your install script fill it, with
`testing/slot_install.py --slot N <project>` or with [`release_install.py`](#test-what-players-get).
`slot_install.py` runs `modkit install` and writes the slot's own savepath (`saves.slot_name`) into both
`modinfo.json` files, so the slot never plays on the project's save folder. It needs the slot lock held by
`MODKIT_RUN` and refuses while that slot's game runs; games in other slots may keep running. Plain
`python -m modkit --game <slot folder> install` refuses a slot folder of the testing config and points you here.
Set `mods_policy = "copy"` to copy your own mods folder as well.

`tools/install_plugins.ps1 -Game <slot folder> -Project <mod> -Plugins a,b [-Data]` wraps these for a mod with built
plugins. `-Game` must be a test slot (2 and up) whose lock `MODKIT_RUN` holds, and `D2R.exe` must be version 3.3 or 3.4; both
are checked first, before anything changes. It copies `<Project>\plugin\build\Release\<name>.dll` into the slot's
mod-scoped `mods\<Mod>\d2rloader\plugins\` and moves any copy of its DLLs in the game-wide `d2rloader\plugins\` to a
backup folder instead of deleting it. With `-Data` it builds first, installs the project's data and `mod.json` plugins
through `slot_install.py` (which keeps the slot's own savepath), and also moves every other file in the mod's plugin
folder to the backup (stray third-party plugins; not the `<name>-off.txt` toggles or the plugins' own files;
`-KeepExtras` leaves them). Without `-Data` only the named DLLs change: the mod's other plugins and companions stay.

## Slot owners (`~/.d2r-modkit/slots.toml`)

When several projects share one machine's slots, a table says whose slot is whose. It is machine config, outside every
repo: `~/.d2r-modkit/slots.toml` (or `--slots-file F`, or `MODKIT_SLOTS_FILE`). Example:

```toml
[owners]
"2"   = "toolkit"
"3"   = "mod-a"
"4-6" = "mod-b"
```

With the file present, `game_slots.py lock` (and the lock a `game_ctl.py start` or `game_checks.py run` takes) refuses a
slot another project owns, or an owned slot when no project is given. Give your project with `--project NAME` or
`MODKIT_PROJECT`. `lock any` picks the project's own slots first, then unowned ones, and never another project's. Slots
not listed are free for all. No file: nothing is enforced. A file that cannot be read refuses every lock. See
`testing/slot_registry.py`.

## The config file

All names, paths and numbers live in one TOML (or JSON) file. Nothing about your mod is written in the scripts.

Where it is looked for, first match wins: `--config FILE`, the environment variable `MODKIT_TESTING_CONFIG`, then
`./modkit-testing.toml`. With none of the three, every tool that touches a slot refuses (exit 2, "no testing config found"); only `game_checks.py list` runs on the defaults. Relative paths are relative to the config file. `~` and environment variables are expanded.
Every key has a default except `game.install_dir` and `game.slots_dir`. `testing/testing.example.toml` lists all of
them with their defaults. The ones you will change:

| Key | Meaning |
|---|---|
| `game.install_dir` | Slot 1: your own D2R folder. |
| `game.slots_dir` | Where the copies live: `<slots_dir>/<slot_dir_template>` (`slot-{slot}`). `game.slot_dirs = { "2" = "E:/x" }` puts one slot elsewhere. |
| `game.slot_count` | Slots 1 to N. Slot 1 is yours. |
| `game.copy_mode`, `link_dirs`, `exclude`, `mods_policy` | How `setup` copies (see above). `exclude` defaults to `["Logs"]`. |
| `game.client_size`, `window_origin`, `window_step` | The game window's size and position. |
| `mod.name`, `mod.folder` | Your mod, and its folder under `<game>/mods/`. |
| `mod.plugins_subdir`, `plugin_dlls`, `plugin_sources`, `modinfo_files` | Where your plugin DLLs are, and the files that get a `savepath`. `lock` copies a `plugin_dlls` file the slot lacks (the test harness: `setup` never copies plugins, installs do not bring it) from the newest build in the `plugin_sources` folders, and exits 3 when `plugin_sources` is set but none holds the file (you still hold the lock: unlock it). With `plugin_sources` empty, `lock` only warns. |
| `saves.root`, `slot1_name`, `slot_name` | Where saves live, and the per-slot folder name (`{folder}-s{slot}`). |
| `loader.config_file`, `section`, `default_mod_key`, `args_key` | The loader's own config file, inside each slot. |
| `logs.loader_log`, `startup_line`, `crash_dir`, `plugin_log` | Logs the tools read. The game counts as started when `startup_line` appears in `loader_log`. |
| `harness.*` | The plugin's test harness contract. See [the harness protocol](#the-harness-protocol). |
| `runs.dir` | Where locks, run folders and install state go (default `~/modkit-runs`). |
| `checks.modules`, `paths`, `start_timeout` | Which Python modules hold your checks, and how long to wait for startup (default 120 s). |
| `release.site_url`, `channel`, `seven_zip` ... | For [release installs](#test-what-players-get). |

Three environment variables save typing, and matter because a shell does not keep `export` between an agent's tool
calls: put them on the command line.

| Variable | Meaning |
|---|---|
| `MODKIT_TESTING_CONFIG` | The config file. |
| `MODKIT_SLOT` | The slot number, when `--slot` is not given. There is no default slot. |
| `MODKIT_RUN` | The run id: the owner name of the slot lock, and the folder name for results. Letters, digits, `.`, `-`, `_`; at most 64. |

## Slots, locks and the queue

Slots are queued, not multiplied. Two agents must not use one slot at the same time, and a new slot per agent costs
gigabytes. Each slot has a **lock**. An agent takes a lock, works, and gives it back.

A lock is a folder `<runs.dir>/game.lock.N/` containing `owner.txt`:

```
my-lane pid=0 2026-01-12 14:03:55
```

Creating the folder is atomic, so two agents never both win. The rules:

- **Same owner asks again:** succeeds ("already locked by <owner>").
- **pid = 0:** a *manual* lock, made by `game_slots.py lock`. It lasts until `unlock`. A lane keeps one for its whole
  session, and the runs inside it never free it.
- **pid > 0 and that process is dead:** a *stale* lock. The next `lock` replaces it. `status` shows it as `STALE`.
- **Held by somebody else:** `lock` says who, and with `--wait SECONDS` it polls every 5 seconds until the time is up.
- **`lock any`:** tries slots 2, 3, ... in order and takes the first free one. If all are held, it lists the holders.
- **Slot 1:** always refused.

```sh
python testing/game_slots.py status                          # every slot: folder, running processes, lock, savepath
python testing/game_slots.py list                            # tab separated: number, own|free|locked, folder
python testing/game_slots.py setup [N ...] [--link] [--dry-run]    # make or sync slots (default: all of 2..N); alias: sync
python testing/game_slots.py lock N|any [OWNER] [--wait SECONDS]
python testing/game_slots.py unlock N [OWNER] [--force]
```

`OWNER` defaults to `MODKIT_RUN` (then `manual`); the slot defaults to `MODKIT_SLOT`. `unlock` needs the owner, or
`--force` to clear whatever is there (use it for the lock of a lane that has died). Exit codes: 0 ok, 1 the lock is
held by somebody else (or `unlock` refused it), 2 bad usage, bad config, or slot 1.
`status` shows each lock's age. `unlock` refuses a lock younger than 30 min, or whose owner pid still runs, and names
the age and owner; a manual `owner-*` lock is released by its owner with `MODKIT_RUN=<owner>` (otherwise only after 30 min), or by `--force` once you have confirmed no one is playing; `OWNER` equal to your own `MODKIT_RUN` (you free your own lock) and `--force` pass.

### The pattern for several agents

1. Do all offline work first: edit, build, run unit tests. No slot needed.
2. `python testing/game_slots.py lock <N> <lane> --wait 0` (one attempt, no waiting; name a free slot from `status`).
   No slot free: stop, file a `ready-for-agent` issue holding the run's steps, and report.
3. Install, run, look. Put the slot and the run id on **every** command:
   `MODKIT_RUN=<lane> python testing/game_checks.py run --slot 2`.
4. `MODKIT_RUN=<lane> python testing/game_slots.py unlock 2 <lane>` (PowerShell: `$env:MODKIT_RUN='<lane>'` first), also when something failed. Do not end your turn while holding a
   slot or while a game you started is still running.

Only touch a slot you hold the lock for, checked at that moment. Never kill processes by a broad filter such as
"all `D2R.exe`": `game_ctl.py stop` closes the window of its own slot and then kills only the process ids that live in
that slot's folder.

## Controlling the game

`testing/game_ctl.py` drives one slot. The slot comes from `--slot N` or `MODKIT_SLOT`. Slot 1 is refused. `MODKIT_RUN`
(or `--owner`) must be set for every command but `status`: it names the run that holds the lock.

```sh
python testing/game_ctl.py --slot 2 status                 # folder, running pids, lock
python testing/game_ctl.py --slot 2 start                  # lock (if needed), launch the loader, wait, size the window
python testing/game_ctl.py --slot 2 shot menu              # screenshot -> <runs.dir>/<run>/screenshots/menu.png
python testing/game_ctl.py --slot 2 key esc enter ctrl+s   # key presses
python testing/game_ctl.py --slot 2 click 0.5 0.62         # click at 50% across, 62% down the game area
python testing/game_ctl.py --slot 2 click 0.5 0.62 right   # a right click
python testing/game_ctl.py --slot 2 console "some command" # a console line; prints what the plugin wrote back
python testing/game_ctl.py --slot 2 harness on|off         # create / remove the harness word file
python testing/game_ctl.py --slot 2 stop
```

Batch predictable actions in one tool call and inspect screenshots where the next action depends on them.
Set the provider's foreground wait or yield above the expected duration. In Codex, allow at least
30 seconds for an action chain and 180 seconds for startup where supported. If the tool caps its yield,
wait on the returned session. Skip shell sleeps beside driver commands. Use `wait_for` or `wait_log` for
additional conditions.

For example, send this batch over stdin when the character is already in game:

```powershell
@'
key i
shot inventory
'@ | python testing/game_ctl.py --slot 2 run -
```

Inspect the inventory before choosing an item. Use `run actions.txt` to reuse a saved batch. Each
nonblank line uses a driver verb with CLI arguments, such as `click .5 .3 right` or `console help`.
Quote arguments containing spaces. Lines beginning with `#` are comments. The driver requires an
owned slot, prints each line's elapsed time and stops on failure, including an unhandled console
command. A batch also accepts `sleep SECONDS` for cases that need a deliberate delay.

The `[input]` table in [the example config](../testing/testing.example.toml) sets hover, button hold,
key and post-input timings in seconds. If the game misses modifier clicks at the shorter defaults,
restore the earlier timings in the slot config:

```toml
[input]
hover_lead = 0.20
hover = 0.40
button_hold = 0.08
click_settle = 0.40
key_hold = 0.06
key_settle = 0.15
```

`wait_change [TIMEOUT]` waits for frame pixels to change.
`wait_stable [TIMEOUT [LEFT TOP RIGHT BOTTOM]]` waits for a nonblank frame or pixel region to stay
unchanged for 150 ms. Both default to a 0.4-second timeout. Use the game's readiness evidence for
level transitions. A change or a stable image alone cannot establish that streaming has finished.

Take the lock first with `game_slots.py lock`. When the slot is free, `start` takes it for you as a manual (`pid=0`)
lock of `MODKIT_RUN`, so it does not look stale when the command ends. Only `unlock` removes it.

### No real mouse, no real keyboard

The human may be using the computer, so nothing here moves the real cursor, types real keys, or takes the focus.

| Need | How |
|---|---|
| Find the game | By **process id**: the loader and game programs whose file lives in the slot's folder. The window is the biggest visible window of those pids. The title is never used alone. |
| Start | Launches the slot's loader with "show without activating", sends the window to the back, then sizes it. |
| Screenshot | `PrintWindow` with full-content rendering: works behind other windows and does not need the game in front. Saved as PNG by a pure-Python writer. |
| Keys | `WM_KEYDOWN` / `WM_KEYUP` / `WM_CHAR` window messages posted to the game window. Modifiers (`shift`, `ctrl`, `alt`) are also written into the harness block, because the game asks the keyboard state, not the message. |
| Mouse | The game reads a **virtual cursor** (position, buttons, modifiers) from the plugin's shared-memory block. The tool moves it near the target, then onto it, then presses and releases. Window mouse messages are posted too. |
| Console | A text line goes through the same block; the plugin runs it and answers. |
| Stop | `WM_CLOSE`, wait up to 20 s, then `taskkill` of this slot's own pids only. Removes the harness word file and releases a run lock of the same owner. A manual lock (from `lock` or `start`) stays until `unlock`. |

Key names: `esc enter tab space backspace left up right down`, `f1` to `f12`, `a` to `z`, `0` to `9`, and
`` ` - = . , / ; ' ``. A combination is joined with `+`: `ctrl+s`, `shift+f5`. Only `shift`, `ctrl` and `alt` are
modifiers.

A click needs the harness. Everything else except `console` works without it. If the harness is not reachable the
command says so (`the plugin harness of slot 2 is not reachable`) instead of falling back to the real mouse.

## The harness protocol

The game reads its mouse from the operating system, so a tool outside the game cannot click without taking over the
real cursor. The way out is a small **test harness inside your plugin** (`plugin-template/` does not include one): it makes a named shared
memory block, and the game's input code reads the position and buttons from it while the harness is active.
`testing/` is the other end. This section is the contract. You implement the plugin side once; the Python side is
written already.

Compile the harness **out** of release builds. `release/package_release.py` refuses a plugin DLL that still contains
the text `testharness` (config `package.plugin_forbidden_strings`) and refuses harness files in the mod folder, so the
file names and strings you choose should contain it. See [Test what players get](#test-what-players-get).

### The pieces

| Piece | What it is |
|---|---|
| **Word file** | A file `harness.word_file` in the plugin's folder (`<mod>/<plugins_subdir>/`). When the plugin loads and finds it, the harness is on; when it is missing, the harness is off. `game_ctl.py` creates it before the start and removes it at `stop`. Its content is the `harness.words` of the config joined by spaces, with `{slot}` replaced by the slot number (for example `tag=s2`). The plugin can use the words as options. |
| **Shared memory block** | A named file mapping called `harness.shm_name` with `{pid}` replaced by the game's process id (default `Local\my-harness-block-{pid}`). `harness.shm_name_shared` is an optional fallback name without a pid. Size: `harness.block_bytes` (default 576). |
| **Console file** | `harness.console_file` in the plugin's folder. The plugin **appends** the output of console commands to it. The tools read what was added since a byte offset. |

### The block

The first part is an array of little-endian `int32` values. The index of each field is a config key (`harness.idx_*`);
the defaults are:

| Index | Config key | Written by | Meaning |
|---|---|---|---|
| 0 | `idx_magic` | plugin | Must equal `harness.magic` (default `0x4D4B5448`). The tools ignore a block without it. |
| 1 | `idx_active` | tools | 0, or 1 after the tools have taken over. While 1, the game reads the fields below instead of the real mouse. |
| 2, 3 | `idx_x`, `idx_y` | tools | Virtual cursor in **client pixels** of the game window. |
| 4 | `idx_buttons` | tools | Bit 0 (1) left button, bit 1 (2) right button. |
| 5 | `idx_mods` | tools | Bit 0 (1) shift, bit 1 (2) ctrl, bit 2 (4) alt. Answer the game's keyboard-state query from this. |
| 6 | `idx_seq` | (reserved) | Free for the plugin's own use. |
| 7 | `idx_flags` | tools | `harness.flag_background` (1) means: do not bring the game window to the front. |
| 8 | `idx_cmd_seq` | tools | Command counter. The tools write the command text, then increase this by one. |
| 9 | `idx_cmd_ack` | plugin | The plugin sets this to the `cmd_seq` value it has handled. |
| 10 | `idx_cmd_result` | plugin | Result of that command: 1 = handled by the console. |
| (11, 12, 13) | `idx_player_x`, `idx_player_y`, `idx_player_level` | plugin | **Optional**, suggested indexes 11, 12, 13; the config default is `-1` = not offered. The player's position in world subtiles (the same ones `goto` takes) and the level id, refreshed by the plugin at least every 100 ms while a game runs. A position of (0, 0) means "not written yet". `game_ctl.py moved` reads them and refuses (exit 2) without them; a level change during the action also stops it. |

At byte `harness.command_offset` (default 64) is the command text: UTF-8, ending with a zero byte, at most
`harness.command_max` (default 500) bytes. The block must be big enough: `command_offset + command_max + 1` must fit in
`block_bytes`.

### What the tools do

1. Find the block (`shm_name` with the game's pid, then `shm_name_shared`) and check the magic.
2. **Activate:** set `flags`, set the cursor to `harness.cursor_start` (default 800, 450), then set `active = 1`.
3. **Move and click:** write `x`, `y`; write `buttons` (1 or 2) for 80 ms, then 0.
4. **Command:** write the text at `command_offset`, add 1 to `cmd_seq` (it wraps at 2^31), then poll `cmd_ack` for up
   to 10 s until it equals that value. If it does, read `cmd_result`.

### What the plugin must do

- Create the block and set `magic` first, before anything reads it. Create it only when the word file exists.
- While `active` is 1, return the cursor position, button state and modifier state from the block for the game's own
  input queries. When `flags` has the background bit, do not raise or focus the window.
- Watch `cmd_seq`. When it changes: run the text as a console line, append any output to the console file, write
  `cmd_result`, and write `cmd_ack = cmd_seq` **last**, so that the tools never read a result that is not ready.
- Keep the same indexes as your config. The names and numbers are a contract: change them in `[harness]` **and** in the
  plugin, nowhere else.

### Without a harness

Checks can still do a lot: start and stop, screenshots, key presses, reading the logs and the crash folder, and
comparing what the screen looks like. A check that needs the harness calls `ctx.require_harness()` and is **skipped**,
not failed, when it is missing.

## Writing and running checks

A **check** is a Python function with a name and tags. It passes when it returns, fails when it raises
`AssertionError` (or any other error), and is skipped when it calls `ctx.skip("why")`. A broken check never stops the
run: the next one still runs.

```python
# my-checks/my_checks.py
from game_checks import check
import game_ctl


@check("main-menu-looks-right", tags=["smoke", "game"])
def main_menu_looks_right(ctx):
    """The main menu shows the same panel art as the reference picture."""
    ctx.ensure_running()
    img = ctx.game.screenshot()
    box = img.box(0.35, 0.40, 0.65, 0.90)          # fractions of the window: a fixed part of the screen
    ctx.shot("menu")
    got = img.signature(box)                        # a 12 x 16 grid of grey averages
    assert game_ctl.signature_distance(got, REFERENCE) < 6, "the menu looks different"
    return "menu matches"
```

Register the module in the config and run it:

```toml
[checks]
modules = ["example_checks", "stock_checks", "my_checks"]
paths = ["my-checks"]
```

`stock_checks` is the toolkit's own module of checks any mod can use; `slot-savepath` fails when a slot's modinfo.json
`savepath` is not the slot's own save folder.

```sh
python testing/game_checks.py list                                  # name, tags, first line of the doc string
python testing/game_checks.py list smoke
python testing/game_checks.py run --slot 2                          # every check
python testing/game_checks.py run config-sane game-starts --slot 2  # by name
python testing/game_checks.py run tag:smoke --slot 2                # by tag (a bare word that is not a name works too)
python testing/game_checks.py run smoke --slot 2 --run-id before-fix --keep --stop-on-fail
```

Options of `run`: `--slot N` (or `MODKIT_SLOT`), `--run-id ID` (default `MODKIT_RUN`, else `run-<date>-<time>-s<slot>`),
`--keep` (leave the game running at the end), `--stop-on-fail`. Global options, given *before* `run` or `list`: `--config FILE`, `--module NAME` and
`--path DIR` (add a check module or a folder to find it in). Checks run in the order they were registered, each once.

**The `leaves-town` tag.** A check that warps the character out of town (for example `goto`) is tagged
`leaves-town` (`d2r_only.LEAVES_TOWN`) next to `game`. Run those only on a slot you locked for out-of-town checks, never
under a starting-town-only rule. `testing/d2r_only.py` (Terror Zone, Herald and Colossal portal checks) has such
checks; its pixel threshold is calibrated on build 93847 at a 1920x1080 client, default brightness, HDR off.

### What a check gets: `ctx`

| Member | Use |
|---|---|
| `ctx.cfg`, `ctx.slot` | The config and the slot number. `cfg.slot_dir(n)`, `cfg.mod_dir(n)`, `cfg.plugins_dir(n)`, `cfg.loader_log(n)`, ... |
| `ctx.game` | The `game_ctl.Game` of the slot: `is_running()`, `pids()`, `window()`, `screenshot()`, `key("esc")`, `click(fx, fy)`, `console(cmd)`, `console_mark()` / `console_new(mark)`, `log_mark()`, `crash_files()`. |
| `ctx.ensure_running()` | Starts the game if it is not up. If this run started it, the run stops it at the end (unless `--keep`). |
| `ctx.shot(name)` | Screenshot into this run's folder; returns the path. |
| `ctx.require_harness()` | The harness, or skip the check. |
| `ctx.skip(why)`, `ctx.fail(why)` | Skip, or fail with a message. |
| `ctx.log(msg)` | A line kept in `results.json` for this check. |
| `ctx.shared` | A dict shared by all checks of the run. `shared["crash_before"]` is the crash files that existed before it. |

Helpers in `game_ctl`: `wait_for(fn, timeout, interval, desc)` (poll until true, raises `WaitTimeout`), `wait_log(path,
needle, timeout, offset)`, and the picture tools of `Image`: `stats()` (mean and spread of the grey level),
`signature(box)`, `box(fx0, fy0, fx1, fy1)`, `pixel(x, y)`, and `signature_distance(a, b)`.

### Ready-made parts for a mod's checks

Three modules hold parts that are the same for every mod. The plugin, the mod and the character are always parameters;
nothing about a mod is written in them.

| Module | What it gives |
|---|---|
| `check_helpers.plugin_log(ctx, plugin, scope="auto", skip_if_missing=False, since_size=0, prefix=None)` | The text of `<plugin>`'s log since its last `<prefix>: <version> loaded (` line (`prefix` defaults to the plugin name; pass it when the plugin writes its lines under another name than its log file), so an old run does not count. Line ends come back as `\n`. `scope` is `mod` (`<mod>/d2rloader/logs/`), `game` (the slot's `d2rloader/logs/`), `config` (the config's `[logs] plugin_log`) or `auto` (that config key when it names `<plugin>.log`, else the mod log, else the game-wide log). `plugin_log_path` gives the path, `plugin_log_size` the size to pass as `since_size` (taken before the game starts) to ignore everything already in the file. |
| `lod_checks.py` | `assert_plugin_loaded(ctx, plugin, mod, expect=...)`, `read_save` / `check_save` (signature, size field, checksum), `save_and_exit` (Esc, Save and Exit, waits until the whole save is written in the extended format and its `.d2rl` sidecar matches it; a half-written file counts as not yet), `delete_character`, and `create_save_reload(ctx, char, class_name=...)`, which creates a Lord of Destruction character, saves, restarts the game, loads and saves again. Needs the harness; run it only in a slot you locked. |
| `menu_layout.py` | The click positions of the main menu, the create-character screen and the Esc menu as fractions of the window, with the class portraits. Measured for **D2R 3.3 at 1920x1080** (`D2R_VERSION`, `CLIENT`): re-measure them for another D2R version, and add a class by passing `class_pos` and `class_id` to `create_save_reload`. |

### The example checks

| Check | Tags | What it checks |
|---|---|---|
| `config-sane` | offline, smoke | The slot folder, the loader, the mod folder and the plugin DLLs are where the config says. Needs no game. |
| `game-starts` | smoke, game | The game launches in the slot and gets a window. |
| `main-menu-visible` | smoke, game | The window shows a real picture (not black, not flat) within a minute. Tuned by `checks.menu_min_mean` and `menu_min_stddev`. |
| `console-echo` | harness | A console line (`checks.echo_command`) sent through the harness is answered by the plugin. |
| `no-new-crash-files` | smoke | The loader wrote no crash file since the run began. |

Tips for good checks:

- **One thing per check**, with a message that says what was expected: `assert x, "the stash shows 2 tabs"`.
- **Wait for a condition, not for time.** Use `wait_for` or `wait_log`; a fixed `sleep` is too short on a slow day and
  too long on a fast one.
- **Take a screenshot before the assertion**, so a failure comes with a picture.
- **Compare art with `signature`**, not byte by byte. The game draws animated things, and the signature averages them.
- **Read the logs.** The loader log and your plugin's log are often a better proof than a picture.

## Screenshots and results

Everything a run writes goes to `<runs.dir>/<run id>/`:

| File | Content |
|---|---|
| `results.json` | Run metadata, pass/fail/skip counts, check results, and timings. The runner and each check list their Game calls under `actions`, with arguments, duration and exception type on failure. Screenshot paths are relative to the run folder. |
| `summary.txt` | The same in text: `PASS name (1.2 s) message`, one line per check, then its screenshots. |
| `screenshots/<check>-<name>.png` | The game window's client area, as PNG. |

`duration_s` measures active check time. Time spent in `Game.start()` appears separately as
`startup_s`. `elapsed_s` measures the runner from setup through cleanup. When a game is already
running, the caller measures the launcher or cold startup separately. Action timings include work
inside that call, so a screenshot's capture is part of its `shot` timing.

### Compare driver latency

In one locked slot, start the same test character in town with panels closed. Compare a baseline
checkout with the current batch driver using the same slot configuration. To try input timings,
copy the config and pass it as `--after-config`.

```sh
python testing/benchmark_actions.py --slot 2 --before <baseline>/testing/game_ctl.py
```

The replay alternates profiles for three trials per case and reports median active time and driver
invocations. Startup and agent turnaround are outside the replay. Inspect the captured panels and
confirm matching outcomes before comparing times. Pair this with the slot's actual inventory,
modifier-click, dialogue and HD/legacy checks before changing timing defaults.

`game_ctl.py shot NAME` outside a run saves under the run named by `MODKIT_RUN`, else `adhoc`.

Screenshots show the game. Keep the whole `runs.dir` **outside the repository**, and never commit or push a screenshot
of the game (to any branch, an issue-image branch included), a save or a log. `tools/check_public.py` refuses
screenshot-size PNGs. Share a result by its summary text, or by describing what the picture shows.

### Screenshots that settle the question

One shot should answer the question. Before each shot:

- **A quiet spot:** warp to a spot with no monsters, or repeat `cheat killmonster` (or `cheat monfreeze 1`), and shoot
  once nothing casts or burns near you.
- **The dark:** structure shots (walls, edges, floors) need light: `cheat stat item_lightradius,25` (`game_ctl.py pair`
  does it with `--light`). The radius stays raised for the game session, so never raise it for a lighting shot.
- **Pin the DS1 variant** ([Pin a DS1 variant](#pin-a-ds1-variant)) on every level with several.
- **Lighting shots:** take several frames with no combat effects (fire, poison and spells skew the brightness) and use the
  median luma over the frames.
- **Before and after pairs** for a visual change: the same spot and settings, old build and new, or HD and legacy.
- A picture that is not blank is not proof of the effect: say what you expected, then what you saw.

### Check a monster's modes

The agent drives this check step by step and judges every shot; the harness gives it the hands
([Controlling the game](#controlling-the-game), [Reading units](#reading-units-unit_probe)). The goal: a crop of every
mode `monster.json` lists, in HD and in Legacy, that a reviewer reads without the game.

1. Lock the slot, start the game, enter with the test character. `debug_mode`, then `god 1` (bare on loader 1.4.0).
   Never `cheat mongod 1`: on build 95032 spawned monsters died with it.
2. Leave town (bare `goto <level>`, where the project allows it): in town a spawned monster stands idle. Prefer open
   ground in daylight; a dark model disappears at night and among dense props.
3. If ground item labels are on (a loot filter can keep them on), press left Alt once (`game_ctl.py key alt`): it
   toggles them and the state persists. Check a shot.
4. Spawn the unit beside the player, not on it: `cheat monster <MonStats id> @ <x>,<y>` with the player's subtile plus
   about (6, -6) (`probe.modes(PLAYER)` gives it); spawned without a point it stands on the player, hidden. A unit
   that spawns dying (mode DT at once) has an AI skill slot with no skill: fix the skill columns first.
5. Watch the modes (`unit_probe.py --seconds 40 --radius 10`, with `--hit` for GH) and take a `game_ctl.py shot` in
   each mode; crop around the unit (`unit_probe.aim` gives its window point, roughly: the camera moves it by tens of
   pixels). Look at each crop: the unit must be whole and readable.
6. DT and DD, in their own spawn once the other modes are shot: with the labels off (step 3), spawn the unit about
   (10, -10) from the player, so it falls clear of the player's aura, and `cheat killmonster` at once, before it walks
   over. Shoot every ~0.35 s for 4 s: DT starts within about 0.3 s, DD follows about a second later. The debug
   overlay's `ITEM LEVEL: 1` lines stay under the drop, below the corpse; crop above them. killmonster kills *a*
   nearby monster: in a quiet spot that is yours, else repeat it until yours is in DT.
7. Press `g` (Legacy), go to fresh ground or spawn on the other side, (-10, 10), repeat 4 to 6; press `g` again at the end. Stop the game and unlock.
8. Put the crops in `<work>/game/<hd|legacy>/<MODE>.png` with a `check.json` (captured and missing modes, each crop's
   sha256, the `blz-log.txt` lines that name the unit) so `author manifest` lists them. A mode the AI never chose is
   listed as missing with the reason.

[`testing/monster_check.py`](../testing/monster_check.py) can capture the first frame of each requested mode and write
the crops and `check.json`. `--modes` selects what it records. If a pass is still running after 60% of its time budget
and the tracked monster is alive, the helper starts issuing `cheat killmonster` against nearby monsters even when DT
and DD have been omitted. It also issues a nearby kill before switching to Legacy. Use it only where those kills are
acceptable. For controlled living-mode captures, drive the probe and screenshots directly. For death and corpse,
use the fresh spawn in steps 6 and 7. The agent still runs steps 1 to 3 and inspects every crop.

#### Build the reviewer checklist

Generate `<work>/game/checklist.md` from the authored `monster.json` before a run, then regenerate it from the same
spec and work folder after QA. The command runs offline and reads the existing `game/check.json` if present. It uses
Pillow to decode recorded PNGs (`python -m pip install Pillow` in the authoring environment if needed).

```sh
python testing/monster_checklist.py --monster <monster.json> --work <work> --build-sha <tested-build-commit> --loader-version <version> --monster-row <MonStats-id>
```

The build SHA identifies the mod build under review. After the capture helper finishes, add the tested values as
top-level `build_sha`, `loader_version`, and `monster_row` fields in `check.json`. Later regenerations can read
the run's saved metadata without the flags. The row otherwise defaults to the spec's `name`. Before QA,
each required cell is missing until its renderer's pass records a capture. DT (death) and DD (corpse) keep their
own rows whenever the spec lists them. Aliases and extra shipped clips do not add rows.

Each authored `skills` entry gets a sequence row with evidence key `SQ:<skill-id>:0`. When the runtime contract
calls for specific steps, declare their IDs and descriptions in `mode_review.sequence_steps`. The explicit steps
replace that skill's default row. This also works for a sequence with no authored HD binding. Use
`mode_review.disabled` for intentional exclusions, even when the mode is absent from `modes`. A string gives the
reason for both renderers. An object gives the reasons for the named renderers only.

```json
{
  "mode_review": {
    "sequence_steps": {"644": {"0": "Charge starts", "1": "Impact lands"}},
    "disabled": {"S3": "Unused by this variant", "DD": {"legacy": "This variant leaves no Legacy corpse"}}
  }
}
```

Record manually captured steps under their exact evidence keys in the relevant `captured` section, for example
`"SQ:644:1": {"crop": "charge-impact.png", "sha256": "<crop hash>", "full": "charge-impact-full.png"}`.
Each filename is relative to that renderer's folder. A generic SQ capture cannot clear a step. Keep the `missing`
list and add specific explanations as `missing_reasons` keyed by evidence label within a renderer. Keep offline
previews in the run notes. An entry marked `"source": "offline"` cannot clear a missing live capture.

For QA and the PR, use the rendered table to summarize verified, missing and intentionally excluded cells with the
tested build and loader. The reviewer can follow the capture references in the private evidence folder and inspect
the crops and trace. A verified cell means the referenced PNG decodes and matches its recorded hash. Read the
pose, check the renderer, and confirm the unit and trigger from the live evidence before signing off. Keep the
checklist and artifacts with the run, and include the findings and evidence references in the PR handoff.

### Trigger and prove special monster modes

Use the project's [slot setup](#slot-commands-for-a-lane) and a level 99 Hell test character. Before launching, name the
exact MonStats row and mode (or skill ID and sequence step), the trigger, the intended graphics mode, and the build
under test. Match the installed data to the build for both graphics modes. For a sequence, also identify the weapon
class, the HD state binding, and the Legacy sequence rows and referenced COF/DCC frames. One monster can use the same
client mode for several skills.

Work on open, lit ground, away from other monsters. Spawn a fresh unit at a known offset and record its client unit ID and
class row. Start the read-only probe before the trigger, or before spawning if the trigger is immediate. Run the trigger and the initial mode trace in separate shells with the same slot and run environment.

    python testing/unit_probe.py --slot <slot> --seconds 12 --radius 30
    python testing/game_ctl.py --slot <slot> console "<trigger>"

The probe CLI timestamps are elapsed from its own start. A separate screenshot command does not share that clock.
For short modes, use `UnitProbe` and `Game.screenshot()` together in one capture loop. On each candidate frame, record
the elapsed time from the loop's `time.monotonic()` start, the target unit ID, row, and mode immediately before and
after `Game.screenshot()`, and the image filename. Use the screenshot as evidence for that mode when both readings
agree and the pose is readable. A trigger command can run in the other shell while the loop watches. If the mode
changes during the shot, or a separate shot cannot be correlated to the unit and transition, leave the mode missing
and repeat with a fresh spawn.

| Target | Action | Proof |
|---|---|---|
| Charge or other skill sequence | Use a documented encounter condition or a project-supported targeted test command. Set up the target and positioning beforehand and verify them with the probe. Bound the attempt and record the inputs. | A transition for the same unit plus something that identifies that particular skill or step, such as its verified displacement, effect, or a skill-specific encounter log. SQ by itself identifies only a client mode. A command acknowledgement proves delivery. |
| Gethit (GH) | Use one ordinary, nonlethal hit on the isolated unit. Keep the player safe, and disable boosts that make the hit lethal if the build's god cheat includes them. The probe's `--hit` repeats shift-clicks on the nearest living unit; use it only with the target alone and a suitable attack already bound. | The same living unit enters GH and shows a readable hit reaction. If damage lands without GH, check the documented reaction threshold and leave enough life for the next hit. |
| Death (DT) and corpse (DD) | On a fresh spawn 10 or so subtiles away, use the project's targeted kill command if available. Otherwise use `cheat killmonster` only with one monster nearby. Start the capture before killing. | Capture the fall during DT and the body during DD for the same unit. Include the targeted kill log if available. If the corpse leaves the probe table, its disappearance alone is insufficient. |

Repeat the same action on a new spawn after pressing `g` to switch to Legacy. Verify the actual graphics mode in each full
frame. Read each crop at a usable size and keep the full frame and the mode trace privately. Press `g` back, restore any
test-only settings or installed files, stop only the run's game, and release and verify the named lock.

For a native encounter attempt, record the target, stage, measured distance, time limit, and any branch that can
take priority. Use a confirmed encounter condition or targeted command where available. If the conditions only
allow the AI to roll for the action, describe the attempt and leave deterministic triggering unverified. Keep a
follow-up with the exact spawn, trigger prerequisite, and evidence to collect. A Legacy sequence that uses A2
frames proves that part of the sequence when observed. Standalone A2 takes its own transition and capture.

#### Evidence and provenance

Use a fresh work directory per build. Keep the `game/` evidence and raw logs private. Record the run ID, game and loader
build, toolkit commit, mod revision and installed asset hashes, the character difficulty, monster row, unit IDs, exact
actions, and relevant log excerpts alongside the crops. In `game/check.json`, keep separate `hd` and `legacy` sections and use
`captured` only for inspected, attributable crops. Each retained entry has its crop filename and SHA-256, and may include
the full frame, time, and coordinates. Use distinct evidence labels if several different skills share SQ. Put attempted
modes without a proven frame in `missing`, with the reason and follow-up in the run notes. If a pass cannot start, record
the access blocker and expected modes in the notes. Reserve the report for passes you ran.

Run `author manifest` against the same build and work directory. It lists only report-referenced crops and flags a missing or
changed crop with `matches_check: false`. Check the unit and build identity yourself, including any screenshot or report
moved from elsewhere. A matching hash verifies the bytes. The mode trace, trigger evidence, and image identify what ran.
Scan the current run's loader and game log for the unit's path and retain relevant lines (or record that the scan found
none). Stale logs and old crops stay with their original runs.

When runtime access is unavailable, run `author check` on the built files and inspect the specific bindings. Trace the HD
skill ID, mode, and step to the bound clip and confirm it exists in `combined.animations`. For Legacy, follow the skill's
sequence to its individual modes and frame indices, then check that the matching COF and DCC have those frames.
An offline render can show clip or sprite content. Record these checks and any render paths in the offline run notes.
Do not put them under captured or use them to clear a missing runtime mode.


### Slot commands for a lane

The [testing skill](../.agents/skills/d2r-in-game-testing/SKILL.md) sets the sequence and safety rules.
Set `MODKIT_RUN=<lane>` for every run and `MODKIT_PROJECT=<project>` when a slot registry is configured. Set
`MODKIT_TESTING_CONFIG` unless using `./modkit-testing.toml`. PowerShell uses `$env:NAME='value'`.
Run the Python scripts below from `<toolkit>/testing/` or use their full paths.

| Step | Command |
|---|---|
| Choose and lock one allowed slot | `game_slots.py status`, then `game_slots.py lock <N> <lane> --wait 0` |
| Check ownership before installing or stopping | `game_slots.py check <N> <lane>` |
| Back up the slot's mod | [Rename it in place](#back-up-a-slots-mod-by-renaming-it) before installing a whole test build (`slot_install.py`, or `install_plugins.ps1 -Data`). A plugin-only install goes into the existing mod: do not rename it away first. |
| Install built mod | `slot_install.py --slot <N> <project>`. For plugin-only use `powershell -ExecutionPolicy Bypass -File <toolkit>/tools/install_plugins.ps1 -Game <N> -Project <mod> -Plugins <name>`. For releases see [Test what players get](#test-what-players-get). |
| Verify savepath | `game_checks.py --module stock_checks run slot-savepath --slot <N>`. `--module` precedes `run`. Plain `modkit install` writes the project save path, not the slot's. |
| Start and control | `game_ctl.py --slot <N> start`, then `game_ctl.py --slot <N> console "<line>"` (one line at a time). |
| Smoke check of loader output | `game_checks.py run loader-reports --slot <N>`: asserts `checks.expected_plugins`, reads 1.4.0 monitor reports; exit codes of the game are in `exit-codes.json` (from `game_ctl stop`) and in `results.json` of a run that stopped the game. |
| Stop and return the slot | `game_ctl.py --slot <N> stop`, reset any [DS1 pin](#pin-a-ds1-variant) and other lane-owned overrides, then follow [project closeout](#close-out-a-test-build) to unlock. `stop` exits 2 and keeps the lock if a slot process survives. |

### Close out a test build

Hold the manual lock until closeout is complete. Stop only the lane's slot processes and remove or revert exactly the
temporary overrides the lane introduced. Restore a published release test with [`release_install.py restore`](#test-what-players-get).
For source builds, follow the project's policy. Without a retain-build policy, restore the original by the same-parent
renames below and use `game_slots.py unlock <N> <lane>`.

For projects that retain verified source builds, compare the installed files used by the check against the exact built
source revision after removing overrides. Classify the full installed SHA as `merged` only if it is on the fetched
upstream development branch. Otherwise record it as `candidate`. A PR head and its squash-merge commit have different
identities. Use the actual installed SHA even if the PR has since merged.

```sh
python testing/slot_finish.py --slot <N> --sha <full installed SHA> --kind <candidate or merged> --evidence "<file comparisons or private evidence path>"
python testing/game_slots.py status
```

`slot_finish.py` takes the lane's source and file verification as input. It checks lock ownership, stopped state and
savepaths, writes the latest closeout receipt for that slot under the run's folder, then unlocks. It leaves the installed mod and all backup
siblings in place. If verification or cleanup fails, keep the lock while reporting or recovering. Restore the named
backup only for a failed or incomplete installation or an explicit rollback request.

For a forward refresh after merge, fetch the project's development branch and use its verified merged tip. Check that
it advances the slot's known merged baseline and includes the intended changes, including when a candidate was
squash-merged. Build, install and verify that exact SHA under the lock before recording it and unlocking.

#### Back up a slot's mod by renaming it

With the slot locked by your lane and its game closed:

1. Rename `<slot>\mods\<Mod>` to an unused sibling in the same `mods` folder, such as `<Mod>.pre-test-<time>`.
2. Install the test build at `<slot>\mods\<Mod>`.
3. When the closeout policy calls for restore or recovery, with the game closed, rename the test build to an unused
   sibling (`<Mod>.test-<time>`) if present, then rename the original back to `<Mod>`.

Only rename. Never write over an existing folder, never move the mod to Temp or a central backup folder, and never
copy and delete. If a rename fails, stop: report where the original, the test build and `<Mod>` are, and change nothing
more. Leave slot paths, junctions (also those inside the mod) and shared caches as they are; a rename keeps a junction
pointing where it did. `release_install.py` follows these rules on its own.

```powershell
$t = Get-Date -Format yyyyMMdd-HHmmss; $mods = '<slot>\mods'
Rename-Item "$mods\<Mod>" "<Mod>.pre-test-$t" -ErrorAction Stop   # fails, never overwrites, if the name is taken
# ... install the test build, test, stop the game ...
# Run the following renames only when restoring or recovering a slot.
Rename-Item "$mods\<Mod>" "<Mod>.test-$t" -ErrorAction Stop
Rename-Item "$mods\<Mod>.pre-test-$t" '<Mod>' -ErrorAction Stop
```

After reaching the menu with the full plugin set, use the following scan or its shell equivalent.
New disabled parts count as findings even when the named check passes. Existing hooks can obscure the
entry bytes ([signature guidance](../knowledge/engine-re.md#resolve-addresses-by-signature)).

```sh
grep -E -i -h "matches nowhere|skipped [^:]+: ([0-9]+ matches|bad pattern)|off: engine address|not found on this game image" <slot>/mods/<mod>/d2rloader/logs/*.log <slot>/d2rloader/logs/*.log
```

## Reading units (unit_probe)

`testing/unit_probe.py` lists the units the game client holds right now (monsters alive, missiles, by their table row) and
groups missiles that appear together into bursts, so a check can count "how many of this missile did one cast make".
It uses `ReadProcessMemory` only (it never writes to the game), needs no plugin, and works on the **93847 image and
the loader 1.4.0 image (D2R 3.4, build 95032)**, which have the same table RVAs: it picks the layout by the image's PE
stamp and refuses any other. Its addresses are copies of `shared/plugin-common/src/rvas_93847*.h`, and a unit test fails
if they drift.

```python
from unit_probe import UnitProbe, MONSTER, bursts
with UnitProbe.for_slot(cfg, 2) as probe:      # needs: MODKIT_RUN=<lane> and `game_slots.py lock 2 <lane>`
    print(probe.units(MONSTER))
    print(bursts(probe, row=5, seconds=3.0))
```

`probe.modes(MONSTER)` also gives each unit's animation mode and position, and the command line logs mode changes of the
units near the player (`MODKIT_RUN`, slot locked, game running):

```sh
python testing/unit_probe.py --slot 10 --seconds 20 --radius 7 --hit   # t=3.17 id=16 row=5 NU->GH (5704,4742)
```

`--hit` shift-clicks the nearest living monster every 0.8 s (a click takes about a second, so the log has gaps).
Mode names are the monmode.txt ones (NU, WL, GH, A1, DT dying, DD dead). How `testgh` gets a GH is in
[test-characters.md](../knowledge/test-characters.md).

`UnitProbe.for_slot(cfg, n)` is the only way in: it refuses slot 1 (your own game), a slot that is not locked by
`MODKIT_RUN`, and a slot without a running game, and it takes the process id from that slot's own process list.

## Test what players get

A developer install is not what players have. Your install may use loose text tables, debug switches and a test
harness that the release build leaves out. Bugs hide there and show up for players. So for anything player-facing, test
the **published release**: `testing/release_install.py` fetches it from your download site, checks every hash, and
installs it into a slot exactly as the downloader would. The site layout is the one described in
[release.md](./release.md).

```sh
python testing/release_install.py check                          # read the channel and manifest, verify, change nothing
python testing/game_slots.py lock 2 my-lane
MODKIT_RUN=my-lane python testing/release_install.py install --slot 2
MODKIT_RUN=my-lane python testing/game_checks.py run smoke --slot 2
MODKIT_RUN=my-lane python testing/release_install.py restore --slot 2     # your developer install is back
MODKIT_RUN=my-lane python testing/game_slots.py unlock 2 my-lane   # PowerShell: $env:MODKIT_RUN='my-lane'; python ...
```

| Command | What it does |
|---|---|
| `check` | Reads `channels/<channel>.json` and the manifest, verifies the manifest's sha256 and fields. Changes nothing. Needs no slot. |
| `install --slot N` | Needs the slot lock held by `MODKIT_RUN` and no game running in the slot. Downloads **everything first** and verifies every sha256, then renames the slot's mod folder to an unused sibling (`mods/<Mod>.pre-release-<time>`), puts the release in its place, points `modinfo` at the slot's own save folder, and writes the release's launch keys plus `release.extra_launch_args` (default `-w`, windowed, so it can be captured) into the slot's loader config. A failure before the swap changes nothing. |
| `restore --slot N` | Renames the release aside (`mods/<Mod>.release-test-<time>`), renames the original back, and puts the loader config back. A failed rename stops and says where each folder is. Delete the `release-test` folder yourself when you no longer need it. |
| `status --slot N` | Shows what is installed (`release-install.json` in `<runs.dir>/release-install-sN/`). |

Options: `--channel C` (default `release.channel`), `--site S` (`https://host/path/`, `dir:<folder>` or `file:///folder`;
default `release.site_url`; the `dir:` form works on a local copy of the site, with no network),
`--method auto|archive|objects` (the 7z needs 7-Zip; `objects` is file by file in pure Python; `auto` uses the 7z when
7-Zip is found), and `--harness-dll FILE` (repeat for more). Release builds leave the test harness out, so a
`--harness-dll` copies a harness-enabled build of your plugin over the release's one for this test. The release's own
file is kept in the state folder, and `restore` brings back your previous mod folder.

It refuses: slot 1; a manifest with `complete: false`; unsafe paths (`..`, drive letters, backslashes); a manifest
that does not match the channel's `manifestSha256`; a `modFolder` other than `mod.folder`; and a slot mod folder that is
not inside the slot's `mods` folder. It accepts `schemaVersion` 1 for channel files and 2 for manifests (config keys
`release.channel_schema` and `release.manifest_schema`; 0 turns the check off).

Also compare the versions in a player's report with yours before you chase a ghost: game build, loader version and
plugin version. Many "bugs" are a stale plugin copy or a loader that starts another mod.

## Pin a DS1 variant

A level with several DS1 variants rolls one per game. To land on the preset under test, pin the level in the slot's
installed `lvlprest.txt`:

```
MODKIT_RUN=my-lane python testing/force_ds1.py --slot 2 "Dark Temple Map=DarktempleV2.ds1"
MODKIT_RUN=my-lane python testing/force_ds1.py --slot 2 --reset
```

This is test-only. It needs the slot lock held by `MODKIT_RUN`, refuses slot 1 and a slot whose game runs, and touches
only the slot's installed copy (the original is saved beside it as `lvlprest.txt.force-ds1.orig`). `--reset` or a
reinstall of the slot undoes it. The mod must ship its own `lvlprest.txt`.

## Targeted tests and the full suite

The full suite is slow and needs the game. Do not run it after every change. No full local suite is ever a condition
for opening a PR.

| When | Run |
|---|---|
| Every code or data change | The build validator (`python -m modkit build <project>`), the unit tests that cover the change (`python -m unittest discover -s tests -p "test_<area>*.py"`), and `config-sane`. All offline. Docs-only changes need none unless a test reads the changed file. |
| A change that could break startup | The `smoke` tag: `config-sane`, `game-starts`, `main-menu-visible`, `no-new-crash-files`. |
| A change in one area | The checks for that area only. Tag your checks by area (`skills`, `stash`, `ui`), and keep a short table in your project: *source file or data table, then checks that exercise it*. Run those, plus `smoke`. |
| Something player-facing | The same checks on a slot with the **release install**. |
| Milestones: end of a phase, before a big release, before the owner plays after many changes | Everything, one game at a time. |

The unit tests of the tools themselves are in `tests/` (`test_testing_*.py`, `test_release_*.py`) and use fakes, so they
need no game and no server:

```sh
python -m unittest discover -s tests -p "test_testing_*.py"
```

## Who runs the check

Agents run in-game checks themselves, in a slot; the human is asked only when a check needs one (a real-player
judgement, input the harness cannot send, or the human's own game). The required order and safety rules are in the `d2r-in-game-testing` skill (`.agents/skills/d2r-in-game-testing/SKILL.md`).

Hand off only for harness-inaccessible input (for example Item Spawner double-click), real-player judgement,
the owner's game, or 5 minutes without progress. A progressing check may run longer. On a stall, stop your
game, restore and unlock, then file `ready-for-human` (or the project label) with completed and remaining
steps. Create the label with `gh label create ready-for-human` if needed. Include slot, owner and unlock
command in the handoff. Leave the owner's game untouched.

### The test character

Level 99, experience 3520485254, 490 stat points, 98 skill points, **Reign of the Warlock** (Classic/LoD characters play vanilla base tables, not the mod's; `cheat expansion 2` crashed the game). Hell open.
Run checks on Hell, where monsters live long enough to show a skill.
**Each slot keeps one such character per class, with all skills unlocked: reuse the one for your class.** A skill added beyond the class's existing rows still needs `python -m modkit save-set <save.d2s> --skill <SLOT>=<points>`. Only if the character is missing, with the game closed:
1. Create it in the slot's game (RotW is the default), save and exit, `game_ctl.py --slot <N> stop`.
2. `python -m modkit save-set <save.d2s> level=99 experience=3520485254 statpts=490 newskills=98` (backs the folder up; add `--extended` when `mod.json` has `"extendedSaves": true`, `--project <mod>` when the mod changes itemstatcost `CSvBits`; `save-info` shows the result; look at the level in game once).
3. Open Hell: `python -c "import sys; sys.path.insert(0, r'<toolkit>/testing'); from save_edit import unlock_difficulties; unlock_difficulties(r'<save.d2s>')"`.

The level-99 edit command was documented before it had been run on a real save.

### The get-hit (GH) check character

Level-99 characters one-shot monsters, so use `testgh`: a level 99 Barbarian with no items, 30 strength, no skill points allocated (98 unspent), 5000 life, Hell open. Its unarmed hit does 0-2 damage. It exists in slots 10 and 11 (`D2RToolsTest-Slot<N>`). Make it in another slot, game closed, from a retail (`0x69`) save of a Barbarian (the `0x44520005` test characters are not listed by D2R 3.4 with loader 1.4.0):
`python -c "import sys; sys.path.insert(0,'testing'); import save_edit; save_edit.clone_character(r'<cartos.d2s>', 'testgh', bare=True)"`, then `python -m modkit save-set <testgh.d2s> statpts=0 hitpoints=5000 maxhp=5000`.

**Method that showed recoil (D2R 3.4, build 95032, observed, not yet proven):** play on Normal, go to Blood Moor (`goto 2`), turn the saved cheats off (`cheat nogethit 0`, `cheat mongod 0`, `cheat easykill 0`, `cheat god 0`; they persist between sessions and `easykill` kills on the first damaging hit), set the hit with `cheat stat mindamage,N` and `cheat stat maxdamage,N` (N = 1-3), spawn `cheat mspawn zombie1,1` (zombies come alone; fallen bring a pack), shift-click it and take a burst of about 20 frames per second in-process (`Game.screenshot()` in a loop). Normal zombies have 8-12 life; hits of 1, 2 and 3 each left the zombie in an unmoving recoil stance for about 0.9 s. The combat log panel (Combat Log, top bar; Copy to Clipboard) shows `dmg=` and `hp=`. Measurements and caveats: [test-characters.md](../knowledge/test-characters.md#get-hit-gh-check-what-was-measured-d2r-34-build-95032-loader-140-observed-2026-12-08). **Proof by a unit-mode read and a `nogethit 1` control is issue #493.**

## Evidence levels

What a result proves, from weakest to strongest. Say which level you reached.

1. **Offline validation:** the build and the unit tests. Catches data errors; cannot show that a skill renders, an item
   can be used or a portal works.
2. **Startup smoke:** the `smoke` tag. Infrastructure evidence, not feature correctness.
3. **Mechanic checks:** do the action and compare what the game does (and what the plugin's log says) with a stated
   result. A **prepared** character (a save edited with `save-set`, console-spawned gear, god mode, Hell at level 99) is
   an efficient fixture for this. It is not evidence of campaign progression or balance.
4. **Progression checks:** a **fresh** character played through the intended journey. Only this shows that the journey
   works.
5. **Persistence checks:** save, exit, reload, and read the real character and item state. A one-session success says
   nothing about saving.
6. **Packaged checks:** the artifact players get ([Test what players get](#test-what-players-get)). A developer harness
   build is useful, but does not replace a smoke check of the unmodified package.

**Exit 0 does not mean nothing was skipped.** `Context.require_harness()` skips when no harness is reachable, and many
checks skip until a log line exists. The runner counts pass, fail and skip separately and can exit 0 with skips; the
required behaviour is unverified if its check skipped. Read the counts and the skip messages, not the exit code. A check
that reads an accumulated plugin log can pass on a line from an earlier session: mark the log offset, do the action
fresh, and verify the installed data and DLL are the ones under test.

## Practical hazards

What went wrong in real test runs.

- **An acknowledgement is not command output.** The harness's console file says only that the line was handled or
  refused. What the command printed is in the log of the plugin that ran it. Read that log before you say a cheat worked.
- **The background flag.** Some world clicks only reach the game with the harness's background flag off. Menu clicks
  that work do not prove combat clicks do. Check the screenshot after the first world click.
- **Zero durability after a reload.** Items spawned by the console read `Durability: 0` after the game is saved and
  loaded again, and a 0-durability item has its stats switched off. Spawn fresh items after every load and hover them
  before the test. This also means a reload test of spawned gear tests nothing.
- **A held cursor item** (tinted inventory cells) blocks tooltips and the next click. Open the inventory and run
  `game_ctl cursor` before each click (it prints held, empty or unknown); a shot never proves an empty cursor. An unidentified item cannot be equipped: `cheat idall`.
- **`cheat item` and `cheat gold` do not work** as the item or gold source. Use `cheat spawn <code>,inv 0` and
  `cheat uniques <row>`, with codes and rows from the installed mod's built tables
  ([cheat-commands.md](../knowledge/cheat-commands.md)). Turn debug on with `debug_mode` first (`debug mode` toggles it, so it can turn it off); `goto` is typed without the `cheat` prefix.
- **Spawn the one item a check needs** into the inventory with the console (`cheat spawn <code>,inv 0`, or
  `cheat uniques <row>`); do not edit saves for a single item.
- **Hit a moving monster:** `cheat monfreeze 1` freezes monsters so they can be targeted. Holding a button on a ground
  spot walks the character, even with shift, so take a fresh screenshot and hold on the frozen monster's current screen
  position: `game_ctl.py --slot N hold --button left --x FX --y FY --ms 1500 [--shift]` (FX, FY are fractions of the
  client area, like `click`).
- **`cheat monster !<row>`** takes a 0-based data-row index, not the Id; confirm the row by spawning a known monster first.
- **Mephisto** spawns inside his council: clear it, or use another prime evil.
- **The green aura** on a level 99 character is the level aura, not god mode.
- **Monster health bars do not show in screenshots.** For exact life before and after a hit, open the debug Combat
  Log (after `debug_mode`; it shows `dmg=` and `hp=`). Reading it through "Copy to Clipboard" overwrites the person's
  clipboard, so use `game_ctl.py --slot N copylog --x FX --y FY` (FX, FY: the Copy button): it clears the clipboard,
  clicks, prints the text and puts the previous text back (text only; an image or file list is lost). In Python use
  `game_ctl.clipboard_restored()`.
- **A plugin's own log counters** (for example "crushing blows" in a core-rules-style plugin) are useful proof that a
  rule fired; read them with the log offset method above.
- **Wait for conditions, not for time.** Prefer a log event or a screen change to a fixed sleep. Take the screenshot
  before the assertion.
- **`--no-validate` is debt.** An install or build that skips the validator does not prove the validator is clean.
  Record the bypass and the errors it hides in the report as a limitation; do not inherit it silently.
- **A monster check** has its own hazards (town idling, the spawn point, `killmonster`'s target, loot labels,
  `mongod`, empty skill slots): [Check a monster's modes](#check-a-monsters-modes).
- **Do not kill other people's games.** Clean up only the game you started; the check runner stops games it started and
  leaves games and manual locks it did not.

## Troubleshooting

### Offline message after a recent sign-in

If the title screen says you have not been online in the last 30 days, check the launch path first.
A slot can be a directory junction. Launching through its resolved target can produce this message
even when the configured slot path reaches character selection.

1. With your named lock and testing config still in effect, check `python testing/game_ctl.py --slot N status`.
   Replace `N` with your locked slot number. Close only the game you started.
2. Run `python testing/game_ctl.py --slot N start`. The controller uses the configured slot path for the
   loader and its working directory. Keep the junction path in the config. Leave the junction itself alone.
3. If prompted, use `python testing/game_ctl.py --slot N key space`. Confirm the character list and Play
   button are visible. The loader can report `Startup complete` while the title screen is still open.

If only a launcher fails, compare its logged loader command line and working directory with the
[working slot launch](../knowledge/d2rloader.md#offline-message-on-a-junction-backed-slot).
Keep process ownership checks intact. Report the two outcomes separately when testing a launcher.
If both paths fail, the cause is unconfirmed. Leave account, save and security settings alone.

### Other symptoms

| Symptom | Cause and fix |
|---|---|
| `slot 1 is the user's own game ...` | You asked for slot 1. Use a slot from 2 to `game.slot_count`. This is on purpose. |
| `no testing config found` | No config was found, so the tool refused to touch a slot (it never falls back to the built-in defaults). Check `--config`, `MODKIT_TESTING_CONFIG`, or that `./modkit-testing.toml` exists in the current folder. |
| `slot 2 held by <owner> pid=...` | Somebody has the slot. Stop after the failed lane attempt and file a `ready-for-agent` issue. |
| A lock shows `STALE` | Its process died. The next `lock` replaces it. For a `pid=0` lock of a lane that has gone, `unlock N --force`. |
| `slot 2 is not locked by MODKIT_RUN=...` | `release_install.py` needs the lock *and* the same name in `MODKIT_RUN`. Take it with `lock 2 <lane>`, then run with `MODKIT_RUN=<lane>`. |
| `the game of slot 2 is not running` | Run `game_ctl.py --slot 2 start`, or use `ctx.ensure_running()` in the check. |
| `no loader at ...` | The slot is not set up. Run `game_slots.py setup 2`. |
| `timed out ... waiting for 'D2R startup complete.'` | The line is not in the loader log. Look at the log (`logs.loader_log`), fix `logs.startup_line` for your loader version, or raise `checks.start_timeout`. |
| `the plugin harness of slot 2 is not reachable` | The plugin did not make the block. Is the word file there (`game_ctl.py harness on` before the start), is the plugin DLL a harness build, do `harness.shm_name` and `magic` match the plugin? Release builds have no harness. |
| `the game window is minimized or has no size` | The window was minimized. The tool restores it without taking focus; try again. |
| A screenshot is black | The game was still loading, or the window is on a monitor that was switched off. Wait with `wait_for` on a non-blank screen. |
| `modkit install` says the game is running | It refuses while any `D2R.exe` or `D2RLoader.exe` runs on the machine, in any slot. Stop the games, install, start again. |
| `restore` says the install is older and kept its backup in `<slot>.release-backup` | Installed before backups were renamed in place. With the game closed, rename the release in `mods/<Mod>` aside, move `<slot>.release-backup/<Mod>` back, copy `<slot>.release-backup/loader-config.bak` over the slot's loader config, then delete `release-install.json` from the state folder. |
| `could not rename ...` | A release install or restore stopped at a rename. The message says where the original, the release and `<Mod>` are; nothing else changed. Close whatever holds the folder open, then rerun. |
| `the manifest does not match the channel's sha256` | A half-published release or a cache. Wait a minute and retry; see [release.md](./release.md). |
| A check passes on your install and players crash | Your install is not the release package. Use `release_install.py` and run the check again. |
| Crash in a slot | Keep the loader log and the crash file from `logs.crash_dir`. Your plugin's own log may stop silently when the game dies. `no-new-crash-files` catches it. |
