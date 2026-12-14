"""assetkit: a general library for D2R's HD art (models, skeletons, clips, textures, cards, maps) and its offline rendering.

The package holds code only: no game art, no mod-specific rules. Paths to game files come from the caller (a list of local
roots, see `assetkit.view.vfs`) or from the config file read by `assetkit.site` (assetkit.toml, see assetkit/assetkit.example.toml).
A project can replace the site rules with its own module `assetkit_site` on sys.path.
The old name `hdkit` (the `hdkit/` alias package, HDKIT_* variables, hdkit.toml, hdkit_site) still works for one
release with a DeprecationWarning; it is removed the release after (docs/assetkit.md#the-old-name-hdkit).

  assetkit.site      the config: work folder, art store, game folder for CASC reads, lock files, the mod's folders
  assetkit.memwatch  run a command under a resident-memory cap (`python -m assetkit.memwatch --gb 9 -- ...`; Linux)
  assetkit.store     the content-addressed art store for large outputs
  assetkit.formats   D2R file formats: GR2 models and clips, glTF, textures, the model index, DCC, COF, particles
  assetkit.view      the offline viewer and renderer (`python -m assetkit.view ...`), the map viewer (`... map ...`), the browser
                     pages and the MCP server
  assetkit.fx        D2R's HD particle effects (`.particles`): read, simulate, draw, edit, author (`python -m assetkit.fx ...`,
                     `python -m assetkit.view fx ...`; knowledge/hd-effects.md, docs/hdfx.md)
  assetkit.maps      classic maps in HD: mod data overlays and minimap (automap) rows (`python -m assetkit.maps ...`)
  assetkit.signoff   the in-game sign-off of a 3D unit against the viewer (`python -m assetkit.signoff ...`); its game half
                     goes through a backend and a seat hook (assetkit/signoff/backend.py, HARNESS.md)
  assetkit.sprite3d  the fitting camera, the no-GPU renderer, the rig carry and the frame upscale the 3D routes share
  assetkit.monster3d the sprite-to-3D monster scripts (`python -m assetkit.monster3d <script> --monster <monster.json>`,
                     docs/monster-sprite-to-3d.md)
"""
