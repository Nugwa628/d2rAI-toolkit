# MCP server: assetkit.view for agents

`assetkit.view` (the offline D2R HD viewer, [knowledge/hd-viewer.md](../knowledge/hd-viewer.md)) also runs as a local
[MCP](https://modelcontextprotocol.io) server, so an agent can render a model, a sheet or a map, look at the picture,
change something and render again, in one warm process (the GPU device and parsed files stay loaded).

The server is one file over the library, `assetkit/view/mcp_server.py`. It holds no rendering or measuring code of its own:
every tool builds the CLI's argument list and calls the CLI's function. `mcp/assetkit_view_server.py` is only the entry
point an MCP client starts.

## Set up

1. A venv with assetkit's packages and the MCP SDK (official Python SDK, MIT):

   ```powershell
   py -3 -m venv .venv-hd
   .venv-hd/Scripts/python -m pip install -r mcp/requirements.txt
   ```

2. A config: copy `assetkit/assetkit.example.toml` to `assetkit.toml` and set at least `[game] dir` (a D2R folder whose CASC
   storage is read, read only; best a test copy), `[paths] work` (where renders go) and, if `[game] dir` is a test
   slot, its lock in `[locks]` (CASC reads of it then wait while a run holds the slot). For CASC and local-extract setup, see [assetkit setup](../docs/assetkit.md#windows-setup).

3. Tell your MCP client how to start it. For Claude Code, add this to the project's `.mcp.json` (paths are yours;
   `mcp.example.json` has the same block):

   ```json
   {
     "mcpServers": {
       "assetkit-view": {
         "command": "C:/path/to/d2rAI-toolkit/.venv-hd/Scripts/python.exe",
         "args": ["C:/path/to/d2rAI-toolkit/mcp/assetkit_view_server.py"],
         "env": {
           "ASSETKIT_CONFIG": "C:/path/to/assetkit.toml",
           "ASSETKIT_VIEW_ROOTS": "mod=C:/path/to/your-mod/out/data;casc"
         }
       }
     }
   }
   ```

   `ASSETKIT_VIEW_ROOTS` lists the default roots, first wins, separated by `:` on Linux and `;` on Windows: your built mod's
   data folder, then `casc` (the base game through the capped cache). A tool's own `roots` argument replaces them.

   In Codex, add the equivalent block to the trusted project's `.codex/config.toml` or your user configuration:

   ```toml
   [mcp_servers.assetkit-view]
   command = "C:/path/to/d2rAI-toolkit/.venv-hd/Scripts/python.exe"
   args = ["C:/path/to/d2rAI-toolkit/mcp/assetkit_view_server.py"]

   [mcp_servers.assetkit-view.env]
   ASSETKIT_CONFIG = "C:/path/to/assetkit.toml"
   ASSETKIT_VIEW_ROOTS = "mod=C:/path/to/your-mod/out/data;casc"
   ```

   A registration made before the rename (`hdkit-view`, `mcp/hdkit_view_server.py`, `HDKIT_*` variables) still works
   for one release, deprecated ([the old name](../docs/assetkit.md#the-old-name-hdkit)): rename the key to
   `assetkit-view`, the script to `mcp/assetkit_view_server.py` and the variables to `ASSETKIT_*`.

4. Check it: `.venv-hd/Scripts/python mcp/assetkit_view_server.py` must start and wait on stdin (Ctrl+C stops it). In the client, call
   `view_camera`; it needs no GPU.

## Tools

| Group | Tools | Returns |
|-|-|-|
| Look (read only) | `view_assets` (units, models, a unit's clips and parts), `view_resolve` (which root answers a game path), `view_camera` (the game camera's numbers), `view_rig_load` | data |
| Render (GPU) | `view_render` (one frame or a pass: lit, albedo, normals, ORM, glow, wire ...), `view_sheet` (modes x facings), `view_turntable`, `view_export_web` (a browser page of one unit) | PNG paths, one small PNG inline, metrics |
| Judge | `view_compare` (a render against a game capture: silhouette IoU, luma, colour), `view_signoff_sheet` (game, viewer and outlines side by side after an in-game sign-off) | data, PNG path |
| Maps | `map_list`, `map_info`, `map_cell`, `map_render` (classic, HD or both side by side, a whole map or a cell range) | data, PNG |
| Map working copy | `map_edit_init`, `map_edit` (ops `tile`, `obj-add` / `obj-move` / `obj-remove`, `ent-add` / `ent-move` / `ent-remove`, `show`, on a copy in the work folder) | data |
| Rigs | `view_rig_save` (save a light rig with changes) | path |

## Rules built in

- **stdio only.** No port, no listener, nothing reachable from the network.
- **Protected game sources.** Configure your actual game folders, extracts and caches in the site configuration.
  Renders and map copies use the configured work folders by default. Where a tool accepts a destination, use a
  dedicated local work folder. Export edited effects to a separate mod directory.
- **No game control.** Starting, driving and stopping a game stays with the testing tools (`testing/`) and
  `python -m assetkit.signoff`, under their locks.
- **Large outputs** (16 MB and up, `ASSETKIT_MCP_STORE_MB`) move into the art store by content hash when one is configured.
- **Pictures by path.** Only one PNG of at most 256 KiB (`ASSETKIT_MCP_INLINE_KB`) is sent inline per call.

## Map editing for classic maps

This server covers the HD side and the join between classic and HD (render both, compare, a working copy of the .ds1
and its HD preset). A full classic map editor with its own MCP (painting cells, objects, NPC paths) is a separate tool;
the two meet at files.
