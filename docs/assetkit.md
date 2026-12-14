# assetkit

assetkit adds offline tools for particle effects, models, map overlays, automap art and classic sprite-to-3D conversion.
The viewer and the optional stdio MCP server share the same asset loaders and renderer.

## The old name hdkit

The package was called `hdkit` until it was renamed to `assetkit` (issue #463), because it holds classic formats
(DCC, COF, DC6, the classic map view) as well as HD art. The old names still work for one release, with a
DeprecationWarning, and are removed in the release after it:

- `import hdkit`, `import hdkit.x.y`, `from hdkit.x import y` and `python -m hdkit.<package>` (the `hdkit/` alias
  package; it gives the same module objects as `assetkit`). The Blender scripts also keep their old paths under
  `hdkit/monster3d/blender/`, and `mcp/hdkit_view_server.py` still starts the MCP server.
- `HDKIT_*` environment variables: each `ASSETKIT_*` variable falls back to its `HDKIT_*` spelling.
- `hdkit.toml`: read when there is no `assetkit.toml`. The site adapter module `hdkit_site` is used when there is no
  `assetkit_site`.
- The default work folder `~/hdkit-work` is still used when `~/assetkit-work` does not exist.

To migrate, rename imports and `-m` arguments to `assetkit`, `HDKIT_` variables to `ASSETKIT_`, `hdkit.toml` to
`assetkit.toml`, and the MCP registration `hdkit-view` to `assetkit-view` with `mcp/assetkit_view_server.py`
([mcp/README.md](../mcp/README.md)).

## Windows setup

From the toolkit root, install into a dedicated Python 3.12+ environment.

```powershell
py -3 -m venv .venv-hd
.venv-hd/Scripts/python -m pip install -r assetkit/requirements.txt
.venv-hd/Scripts/python -m assetkit.view camera
```

Install from `mcp/requirements.txt` to add the server. Its [setup guide](../mcp/README.md) covers Claude Code and Codex.
The canonical [d2r-hd skill](../.agents/skills/d2r-hd/SKILL.md) lives in `.agents/skills/`, the single source of
truth for Claude Code, Codex, and Antigravity. Claude Code loads it through the toolkit plugin. In a mod workspace,
point the project's agent instructions at the skill in its toolkit checkout.

Copy [the example](../assetkit/assetkit.example.toml) to `assetkit.toml` in the toolkit root or point `ASSETKIT_CONFIG` to your
copy. Keep work and caches outside Git. If `[game] dir` is a test slot, map it to its lock in `[locks]`
(`"<slot folder>" = "<runs.dir>/game.lock.<slot>"`): CASC reads of that folder then wait while a run holds the slot.
Reads of other folders never wait, and there is no GPU/CPU load gate.

Use a local extract or your built mod as an asset root. For on-demand CASC on Windows, build
[CascLib](../README.md#quick-start-5-minutes) and give `[game].dir` a read-only asset source. Set `[game].casclib` or
`MODKIT_CASCLIB` for a DLL outside the toolkit's build folder. On Linux, use extracted data folders with this
fork or supply a site adapter with its own CASC opener. Blender, Real-ESRGAN and FFmpeg are optional external tools
for specific pipelines. Linux calibration and memory watching have their own platform requirements.

## Workflows

| Task | Start here |
|---|---|
| Inspect, edit, render or script effects | [FX guide](hdfx.md), [web editor](hdfx-web.md), [FX MCP tools](hdfx-mcp.md) |
| Render models or compare frames | [Viewer guide](../knowledge/hd-viewer.md) |
| Convert classic maps and edit automap | [Map tools](../assetkit/maps/README.md) |
| Build a model from classic monster sprites | [Sprite-to-3D guide](monster-sprite-to-3d.md) and [example](../examples/monster3d/README.md) |
| Pick the image-to-3D and concept-image providers | [Provider benchmark and defaults](monster-providers.md) |
| Compare native skeleton, clip, state and LOD coverage for monster donors | [Donor advisor](monster-donor-advisor.md) |
| Author an original monster for HD and Legacy from one Blender master | [Authoring guide](monster-authoring.md) |
| Check and fix an authored monster against native ones (materials, luminance, islands, weights, grip, head) | [Fidelity tools](monster-fidelity-tools.md) |
| Try the viewer with locally installed D2R assets | [Vanilla example](../examples/hd-vanilla/README.md) |

Live sign-off is optional. Its built-in backends need project-supplied runners, lock handling and a test harness
with the [sign-off verbs](../assetkit/signoff/HARNESS.md). Use the fork's [slot workflow](testing.md) for live checks
and capture before calling the offline sign-off comparison. A project can configure a compatible sign-off backend
and seat hook. The upstream `seats = "testing"` adapter requires a shared seat API supplied by that framework.

## Preview an authored monster

Use the current Blender master and choose the output you want to inspect. An HD preview builds the complete HD
overlay because clips share its rig, materials, animation file and state machine. A Legacy preview can render and
encode individual mode codes. Each command prints a fresh directory under `<work>/preview-export`.

```text
python -m assetkit.monster3d author preview-export <work> hd
python -m assetkit.monster3d author preview-export <work> legacy --modes WL,A1
```

Use the HD preview's `stage/overlay` as the first root for clip review. Pick mode codes or clip names with
`--clips`. Repeat `--hide part:<name>`, `--hide mesh:<name>`, or `--hide material:<text>` to focus on parts.
With `--incremental`, local extracted roots reuse matching frames from `<work>/review-cache` in each new review
round. Per-clip motion and timing edits rerender the affected clips. Shared geometry, rig, material or state
changes rerender affected previews together. The cache contains generated files and can be removed to reclaim space.

```text
python -m assetkit.monster3d review clips --work <work> --monster <work>/monster.json --unit <unit.json> --root <preview>/stage/overlay --root <base-data> --clips WL,A1 --incremental
```

For the full export, run the ordinary export phase. For fresh, complete clip grids and GIFs, use the final stage
overlay as the first root and omit the clip filters and `--incremental`. See the [authoring guide](monster-authoring.md)
for the rest of the review and integration workflow.

```text
python -m assetkit.monster3d author run <work> --only export
python -m assetkit.monster3d review clips --work <work> --monster <work>/monster.json --unit <unit.json> --root <work>/stage/overlay --root <base-data>
```

## Upstream synchronization

Source snapshot: [Nugwa628/d2rAI-toolkit at 4029d2d](https://github.com/Nugwa628/d2rAI-toolkit/tree/4029d2dc6c986243fab55fab569c3ea61d7c4018).
See [upstream MIT license](../assetkit/LICENSE.upstream) and [third-party notices](../assetkit/THIRD_PARTY.md).
The synthetic particle fixtures were generated by [the fixture script](../tests/make_hdfx_fixtures.py).

From a clean ticket lane, fetch `upstream` and choose a reviewed commit. Preview the full range with
`git diff --name-status OLD NEW` so new dependencies and files are visible. Use this PowerShell path list
with the recorded full SHA as `OLD` and the selected full SHA as `NEW`.

```powershell
$old = '4029d2dc6c986243fab55fab569c3ea61d7c4018'
$new = '<reviewed upstream SHA>'
$paths = @(
  'hdkit', 'mcp', 'examples/hd-vanilla', 'examples/monster3d',
  ':(glob)docs/hdfx*.md', 'docs/monster-sprite-to-3d.md',
  'knowledge/hd-effects.md', 'knowledge/hd-graphics.md', 'knowledge/hd-maps.md',
  'knowledge/hd-monsters.md', 'knowledge/hd-viewer.md',
  ':(glob)tests/test_hdfx*.py', ':(glob)tests/test_hdkit*.py', ':(glob)tests/fx*.mjs',
  ':(glob)tests/data/hdfx*', 'tests/make_hdfx_fixtures.py', 'tests/fixtures/hdfx'
)
git diff --stat $old $new -- @paths
$patch = Join-Path $env:TEMP "assetkit-sync-$new.patch"
git diff --binary "--output=$patch" $old $new -- @paths
if ((Get-Item -LiteralPath $patch).Length) { git apply --3way $patch }
```

Upstream still names the package `hdkit`, so the path list above uses its names. Before `git apply`, rewrite the patch's
paths and imports to `assetkit` (`hdkit/` to `assetkit/`, `tests/test_hdkit_` to `tests/test_assetkit_`, `hdkit.` to
`assetkit.`, `HDKIT_` to `ASSETKIT_`), and keep the upstream credits as they are.

Audit changed imports, runtime tools and documentation links before staging new supporting paths. Resolve conflicts
on top of local safety and Windows fixes. Review upstream changes to the HD skill and `LICENSE` separately,
carrying procedure details into the referenced guides and keeping the canonical `.agents/skills/d2r-hd/SKILL.md`
short. Update the recorded SHA and path list with the sync. Run the default suite, then run it with the optional
MCP requirements installed. Check context budgets, privacy, the CLI and stdio tools, and render an edited synthetic
particle offline. Use `git diff --check` and verify that the existing slot, plugin, release and CI code still uses
the fork's implementations.
