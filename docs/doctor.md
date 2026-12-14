# Setting up a mod checkout: `tools/doctor.py`

The [downstream setup guide](downstream-setup.md) explains each prerequisite. One command checks what a contributor needs for the work they will do, and with `--install` sets up the toolkit
side. It finds the toolkit with the [finder rules](toolkit-finder.md#the-rules) (env `D2R_TOOLKIT`, else a walk up
from the project), so the doctor and the mod's own tools always agree on which checkout is used.

```
git clone <toolkit url> <repos>\d2rAI-toolkit          # once, beside the mod (or set D2R_TOOLKIT)
py -3 <repos>\d2rAI-toolkit\tools\doctor.py --project <repos>\<mod> --capability plugin --install
```

When the toolkit is not at the mod's `toolkit.version` pin, the doctor stops and prints the two commands for the
pinned worktree (the default route; the found checkout is never moved):

```
git -C "<repos>\d2rAI-toolkit" worktree add --detach "<repos>\d2rAI-toolkit-<sha12>" <pin>
set "D2R_TOOLKIT=<repos>\d2rAI-toolkit-<sha12>"                 (cmd)
$env:D2R_TOOLKIT = '<repos>\d2rAI-toolkit-<sha12>'             (PowerShell)
```

Run them, then rerun the doctor in the same shell. Rerunning is safe: a second run changes nothing and prints the
same lines.

## Capabilities

`--capability` is repeatable (default `docs`). Every capability needs Python 3.12+, Git, the toolkit and a
matching `toolkit.version` pin. On top of that:

| Capability | Work | Also needs |
|---|---|---|
| `docs` | docs, issues, reviews | nothing |
| `data` | building tables (`modkit build`) | a vanilla data cache (`MODKIT_CACHE`), or a D2R install plus CascLib to fill it; CMake and the CascLib submodule to build CascLib |
| `plugin` | building D2RLoader plugins | the PluginSDK submodule, CMake, MSVC x64 C++ tools. No game install |
| `game` | in-game checks | a testing config (`MODKIT_TESTING_CONFIG` or `modkit-testing.toml` in the project, see [testing.md](testing.md)) and a D2R install |
| `re` | reverse engineering | Ghidra (`MODKIT_GHIDRA`), an analysed D2R project (`MODKIT_GHIDRA_WORK`), CascLib |

## Output

One line per item: `OK: <item>`, `MISSING: <item> - <fix>` for an item a chosen capability needs, or
`OPTIONAL: <item> - <fix> (needed for: ...)` for an item only other capabilities need. `NOTE:` lines report a failed
submodule update or a bad testing config. Exit code 1 when anything is `MISSING`, else 0. No pin is `OPTIONAL` (the finder allows it).

## What `--install` does, and never does

- **Pin.** It fetches a pin the found toolkit does not have yet, so the printed worktree command works. It never
  checks the pin out in the found toolkit: that folder is shared by every project and worktree beside it.
- **Submodules.** `git submodule update --init` for empty submodules the chosen capabilities need (PluginSDK for
  `plugin`, CascLib for `data`). A submodule at another commit than the toolkit records may hold local work, so it is
  reported `MISSING` with the update command, never moved.
- It never clones, moves, renames or deletes a checkout, and never touches a game install, slot or cache.
  Builds (CascLib, plugins, data) stay their own commands: the doctor prints them.

Tests: `tests/test_doctor.py` (a clean setup through a pinned worktree and its rerun in temp folders with no game
install, the found checkout and a moved submodule left alone, a project with no pin).
