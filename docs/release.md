# Releasing a mod

How a finished mod gets to players: pack it, upload only what changed, let the server check it, and tell people. The
tools are in `release/`. They are Python 3.12+ (standard library only) plus 7-Zip, `sftp` and bash. The player's end is
the [downloader](./downloader.md). Testing what players get is in [testing.md](./testing.md). Serving the files from
GitHub Releases or Nexus Mods instead, or as well, is in [distribution.md](./distribution.md).

Contents: [Quick start](#quick-start) · [The flow](#the-flow) · [Before you release](#before-you-release) ·
[release.sh](#releasesh) · [The steps by hand](#the-steps-by-hand) · [Release notes](#release-notes) ·
[Release manifest](#release-manifest) · [Hosting layout](#hosting-layout) · [The download host](#the-download-host) ·
[CDN mirror](#cdn-mirror) · [The config file](#the-config-file) · [Lessons](#lessons) · [Troubleshooting](#troubleshooting)

## Quick start

Once per project:

```sh
cp release/release.example.toml release.toml       # then edit: mod.*, site.*, repos.*, downloader.*
python release/release_config.py check             # lists the settings that are still placeholders
```

Set up the download host once ([The download host](#the-download-host)). Then, for every release:

```sh
# 1. Bump the version where the project keeps it, and rename "### Unreleased" in CHANGELOG.md to "### 1.0.1 (<date>)"
#    (the PRs added changelog.d/ fragments; the stager folds them in). Commit both.
# 2. One script does the rest. It stops at the first error.
bash release/release.sh 1.0.1 --mod-dir path/to/MyMod --plugin build/my-plugin.dll --plugin-version 1.0.1 \
    --downloader build/MyMod-Downloader.exe
```

It packs the mod, uploads it to the `test` channel, waits until the server has published it, checks it over HTTPS like a
player, moves the `stable` channel to it, checks again, and only then creates the release pages on GitHub and Forgejo.
Run it from a clean checkout and do not switch branches while it runs ([Lessons](#lessons)).

## The flow

```mermaid
flowchart TB
    subgraph PC["Your PC"]
        direction TB
        A["1. Bump version<br/>write CHANGELOG section<br/>commit"] --> B["2. package_release.py<br/>7z + manifest + notes + SHA256SUMS<br/>in dist/"]
        B --> C["3. publish_release.py publish<br/>pack only the objects the host lacks<br/>upload by SFTP, READY last"]
    end
    subgraph HOST["Download host"]
        direction TB
        D[("incoming/&lt;version&gt;/")] --> E["dl_ingest.py<br/>check every byte<br/>objects into objects/<br/>build the player 7z<br/>write releases/&lt;version&gt;/"]
        E --> F["channels/test.json<br/>written LAST"]
        F --> G["dl_sync.py + rclone<br/>.sync/wanted"]
    end
    subgraph CDN["Optional CDN"]
        H[("S3-compatible bucket")] --> I["Cloudflare Worker<br/>files.example.com"]
    end
    C -- SFTP --> D
    G --> H
    F --> V
    I --> V
    V{"4. publish_release.py verify<br/>channel, manifest, every object,<br/>Range, the 7z"}
    V -- ok --> P["5. promote: channels/stable.json<br/>6. verify again, sample of 20"]
    P --> R["7. github_release.py<br/>tag + release page from the CHANGELOG<br/>GitHub and Forgejo"]
    V -- fails --> X(["STOP: no promote,<br/>no release pages"])
    PL(["Player's downloader"]) -- "reads channel,<br/>manifest, objects" --> I
```

Three ideas carry the whole design:

- **Files are stored by their hash.** Every file of a release is stored once as `objects/<aa>/<sha256>`, shared by all
  versions. An update uploads and downloads only the files that changed.
- **The channel file is written last.** A channel (`stable`, `test`) is a tiny JSON that names a version. Players read
  it first. Everything it points at is on the host *before* it changes, so a half-finished release is never visible.
- **The server checks, not the uploader.** The uploader only sends bytes. A separate program on the host verifies every
  size and hash, rebuilds the player's 7z from the verified objects, and publishes. A damaged or odd upload is refused
  and leaves the live site as it was.

## Before you release

| Need | Where |
|---|---|
| A finished mod folder | The folder that goes to `<D2R>/mods/<folder>`: `<folder>.mpq/data`, `modinfo.json`, `d2rloader/...`. `package_release.py` never changes it. |
| `release.toml` | Copy of `release/release.example.toml`. Pass `--config PATH` if it is not in the current folder. |
| 7-Zip on your PC | `7z.exe` under Program Files, or `7z`, `7zz`, `7za`, `7zr` on `PATH`. The run stops early without it. |
| `sftp` and a key | OpenSSH `sftp` on `PATH` (`MODKIT_SFTP` replaces the command, for example `sftp -F my_ssh_config`), and a private key for the upload user: `site.identity`. |
| The host | Set up once ([The download host](#the-download-host)). |
| A release plugin DLL (optional) | Built with the test harness compiled out. See [testing.md](./testing.md#the-harness-protocol). |
| A built downloader (optional but wanted) | `downloader/` builds it. Pass it to every release ([Lessons](#lessons)). |
| Tokens for the release pages | Environment variables `MODKIT_GITHUB_TOKEN` / `MODKIT_FORGEJO_TOKEN`, or the token files `~/.d2r-modkit/github_token` / `forgejo_token`. Never in the repo, never in chat. |
| Permission | Publishing is outward-facing. Ask the owner the first time, and whenever the target or channel changes. |

1. **Bump the version** in the one place your project keeps it (plugin version, mod metadata, and the downloader's
   `downloader/VERSION` if the downloader changed). A version is `1.2.3`, or `1.2.3-rc1` for a pre-release. A leading
   `v` is dropped.
2. **Name the changelog section** `### <version>`: rename `### Unreleased`; the content comes from the `changelog.d/` fragments, never from a hand-written section ([Release notes](#release-notes)).
3. **Commit.** `release.sh` refuses a checkout with uncommitted changes to tracked files (`--allow-dirty` skips this).
   A pure line-ending change in a generated file is not a reason to block, but a real content change must be committed.
4. **Check the config:** `python release/release_config.py check`. It lists settings that still hold placeholder text.
   `python release/release_config.py get site.url` prints one value.
5. **Rehearse it (optional).** `python release/release_validate.py dist` runs the launcher's validate-release
   (`RESURRECTED_VALIDATE_RELEASE`) on a staged `dist/` before any upload: exit 0 valid, 2 not set up, else refused.
   `python release/release_rehearsal.py apply --src <unpacked folder> --manifest M [--old-manifest OLD] --mod-dir DIR`
   installs, upgrades or rolls back a test slot the way the launcher's Update does (player-edited `shipped_default`
   files stay); `verify` with the same manifests exits 1 and lists every missing, changed or stale file.

## release.sh

```sh
bash release/release.sh <version> --mod-dir <finished mod folder> [options]
```

| Option | Meaning |
|---|---|
| `--config FILE` | The release config (default `./release.toml`). |
| `--mod-dir DIR` | **Required.** The finished mod folder. |
| `--plugin DLL` | A release plugin DLL, copied into the mod folder (`package.plugin_dir`). A DLL that contains a string from `package.plugin_forbidden_strings` is refused. |
| `--plugin-version V` | The version text that must be inside that DLL (the DLL has to carry `V` followed by a zero byte). Goes into the manifest as `pluginVersion`. |
| `--game-extract DIR` | The game's own extracted files. A mod file that is a byte copy of the same path there is left out: the game reads its own copy anyway. |
| `--downloader EXE` | The downloader to publish. Default: `downloader.exe` from the config, if that file exists. |
| `--commit-github SHA`, `--commit-forgejo SHA` | The commit to tag. Default: `HEAD`, read at the start. |
| `--no-github`, `--no-forgejo` | Skip that release page. A service whose repo setting still contains `your-name` is skipped too. |
| `--wait SECONDS` | How long to wait for the public site to show the new version (default 1200). |
| `--allow-dirty` | Do not insist on a clean checkout. |
| `-h`, `--help` | Show the header of the script. |

It sets `set -euo pipefail` and runs these steps in order. The first failure ends the script with a non-zero status.

| # | Step | Command | Stops when |
|---|---|---|---|
| 1 | Checks | `release_config.py check` and shell tests | The version is not `1.2.3` / `1.2.3-rc1`; `--mod-dir` is missing; the config does not load; `site.url` is not `https://...` ending in `/`, or still contains `example.com`; the changelog is missing or has no `### <version>` section; the downloader file does not exist; tracked files are modified. |
| 2 | Package | `package_release.py` | There is no 7-Zip; a forbidden file is in the mod folder; the plugin DLL is wrong. **Clears `package.dist` first.** |
| 3 | Publish | `publish_release.py publish --channel <site.publish_channel>` | Any upload error after the built-in retries. |
| 4 | Verify live | `publish_release.py verify --expect-version V --wait N` on the publish channel | The version does not show up on the public URL within the wait: **no promote, no release pages**. |
| 5 | Promote | `publish_release.py promote V --channel <site.promote_channel>`, then `verify --sample 20` | The version is not on the promote channel: no release pages. |
| 6 | Release pages | `github_release.py V --service github` (with `--latest`), then `--service forgejo` | An API error. |

Re-running after a failure is safe: `publish` resumes (it sends only what is missing), `promote` writes the same file
again, and `github_release.py` updates a release instead of creating a second one. It uses `$PYTHON`, else `python3`
(3.12+), else `py -3`, else `python`.

## The steps by hand

Each step is a script you can run alone. All take `--config FILE`; for `publish_release.py` it goes before the
subcommand (`publish_release.py --config FILE publish ...`).

### 1. Package: `package_release.py`

```sh
python release/package_release.py --mod-dir path/to/MyMod --version 1.0.1 [--plugin DLL [--plugin-version V]] \
    [--game-extract DIR] [--incomplete] [--nexus] [--out dist] [--game-exe D2R.exe] [--notes notes.md]
```

Writes into `dist/` (`package.dist`):

| File | Content |
|---|---|
| `<Folder>-<version>.7z` (for example `MyMod-1.0.1-rc1.7z` for a pre-release) | The manual download. Solid LZMA2 7z (`-mx7`) with the mod folder at the top. Time stamps are left out and file times are fixed, so one 7-Zip build always makes the same archive from the same folder. |
| `downloader-manifest.json` | The self-hosted downloader's manifest ([schema below](#release-manifest)) with every file's size and sha256. `publish_release.py` uploads it to the host as `releases/<v>/release-manifest.json`. |
| `release-manifest.json`, `feed.json` | Only with `[catalog]` set: schema 3 for the Resurrected launcher ([below](#launcher-release-schema-3)). |
| `RELEASE_NOTES-1.0.1.md` | A skeleton: requirements and install steps. Fill in the `TODO` parts if you ship it. |
| `SHA256SUMS` | sha256 of the files above (`sha256sum -c` format). With `[catalog]` set, only of the GitHub release assets: the 7z, `release-manifest.json` and `feed.json`. |

It copies the folder to `dist/stage/` first and works on the copy (a pack run of a folder named `mod.folder`,
without `--plugin`, `--game-extract`, `--nexus` or links in it, only reads it and makes no copy). A `--mod-dir` inside
`<out>/stage/`, or an `--out` inside the mod folder or a folder linked from it (for `stage.py`: inside `out/data/`, or
`generated/companions/` when `stage.companions` is on, or a folder linked from them), is refused before anything is
written, and so is a link in those folders back to a folder above it (the copy would never end). It **refuses** to
package files that match `package.forbidden`: test-harness files, `imgui.ini`, `debugsettings.json`,
`input-bindings.toml`, saves and their sidecars (`.d2s .d2i .d2x ...`), logs and dumps. `--incomplete` makes a CI
package without the game data: the manifest says `complete: false`, the 7z gets `-incomplete` in its name, and
publishing it to `stable` is refused.
`--nexus` also writes `<Folder>-<version>-nexus.7z`: the same folder plus an `INSTALL.txt` for players who extract it by
hand, ready to upload to Nexus Mods ([distribution.md](./distribution.md#a-nexus-ready-archive)).

### 2. Publish: `publish_release.py publish`

```sh
python release/publish_release.py publish --version 1.0.1 --channel test --downloader build/MyMod-Downloader.exe
```

| Option | Meaning |
|---|---|
| `--version V` | **Required.** Must match the manifest in `--dist`. |
| `--channel C` | The channel the server points at this version when it is done (default `site.publish_channel`). `--no-channel` uploads without touching a channel. |
| `--dist DIR` | The packager's output (default `package.dist`). |
| `--downloader EXE`, `--downloader-version V` | Publish this downloader with the release. The version is read from the exe's version resource; a different `--downloader-version` is refused. An exe with no version resource needs `--downloader-version`. |
| `--target T`, `--identity KEY` | Where to upload: `dir:<path>` (a local folder, for tests) or `sftp://user@host[:port]/path`. Default: `MODKIT_PUBLISH_TARGET`, then `site.target`. Give the path the way the server sees it, that is inside the chroot. `/~/x` means `x` under the login home. A target that still contains `<` (like `<your-server>`) is refused. |
| `--stage DIR` | Read file bytes from this mod folder instead of from the 7z. |
| `--work DIR` | Folder for the objects 7z, kept for a re-run (default `<dist>/upload/<version>`). |
| `--allow-incomplete` | Accept an `--incomplete` package (test channel or `--no-channel` only). |
| `--force` | Replace a waiting or refused upload, or a published version. |
| `--retries N` | Tries again after a dropped connection (default 5; waits 20 s times the attempt number). |

What it does:

1. A single SFTP login reads which objects are on the host and whether this version is already there.
2. Objects the host lacks are packed into **one** solid 7z, with each entry named by its sha256. The file stays in
   `dist/upload/`, so a second run sends exactly the same bytes.
3. That 7z, the manifest (plus `objectsBase` and, with `--downloader`, the `launcher` entry), the notes and the
   downloader go to `incoming/<version>.uploading/`. This folder is next to the site root, so it is never served. Each
   file goes up under a temporary name and is renamed. A dropped line resumes the big file (`reput`).
4. A `READY` file is written **last**, then the folder is renamed to `incoming/<version>/`. That rename is what the
   server reacts to.

The same command run again resumes. If the version is already published with the same contents it only rewrites the
channel file. If the contents differ it refuses: **a published version never changes**; build a new version, or use
`--force`.

### 3. Promote, list, collect, verify

```sh
python release/publish_release.py promote 1.0.1 --channel stable   # point a channel at a published version
python release/publish_release.py list                             # channels, releases, waiting uploads, last mirror sync
python release/publish_release.py gc --keep 3 --dry-run            # then without --dry-run
python release/publish_release.py verify --url https://files.example.com/mymod/ --channel stable \
    [--sample 200] [--expect-version 1.0.1 [--wait 1200]]
```

- **promote** checks that the release is on the host, that none of its objects is missing, and that it is not
  `complete: false` for `stable`. Then it writes the channel file and asks for a mirror sync.
- **gc** keeps the newest N releases and every release a channel points at. It removes the other releases, the
  downloaders only they used, and the objects no kept release uses. It deletes the manifests first, so a stopped run
  leaves unused objects, never a release with holes. It refuses to run if it cannot read a manifest it needs.
- **verify** does what a downloader does, over the public URL: channel, manifest (its sha256 must equal the channel's),
  every object (size and sha256), a `Range` request on the largest object (the answer must be 206), and the 7z (full
  sha256, or only the length when `--sample` is given). `--expect-version V --wait N` polls the channel until it names `V`,
  because a mirror or CDN can take a while.

Exit status of every script is 0 on success and 1 on failure, with the reason on stderr.

### 4. Release pages: `github_release.py`

```sh
python release/github_release.py 1.0.1 --service github --commit <sha> --downloader build/MyMod-Downloader.exe --latest
python release/github_release.py 1.0.1 --service forgejo --commit <sha> --dry-run
```

Creates or updates the release `v<version>` from the changelog section ([next section](#release-notes)), with
install links to the downloader and the 7z on your site. The 7z is **not** attached; players get it from the download host.
`--downloader` attaches the small exe. A version with `-` in it (`1.0.1-rc1`) becomes a pre-release. `--dry-run` prints
the tag and body and needs no token. Repositories and tokens come from `[repos]`; the token is never printed.

### Launcher release (schema 3)

The Resurrected launcher reads a schema 3 `release-manifest.json` and a `feed.json` from GitHub release assets (wire
format: the launcher's `docs/specs/release-manifest.md`).

**Once per project**, in `release.toml` (`product_id` turns schema 3 on):

```toml
[repos]
github = "your-name/your-mod"      # the GitHub repository the releases go to
[package]
preserve = ["d2rloader/config/d2rloader.toml", "d2rloader/config/filter.json"]   # become shipped_default
[catalog]
product_id = "mymod"               # stable machine ID, never changes
upcoming = []                      # other product IDs the feed lists as upcoming
required_settings = [{file = "d2rloader/config/d2rloader.toml", key = "d2rcore.save_format.mode", value = "extended"}]
loader_series = ["1.4"]            # the D2RLoader series the release supports: every 1.4.x patch and prerelease
```

`loader_series` is the [loader-series contract](#loader-series) the launcher reads from the release after 0.2.0
(launcher #313). Older releases pinned exact versions instead: `loader_versions` and `loader_files` (or
`stage.loader_from_game`), which `loader_series` replaces.

The launcher's feed URL is then `https://github.com/<repos.github>/releases/latest/download/feed.json`, unless the
products share one feed ([Shared catalog feed](#shared-catalog-feed)).

**Every release**, with the game closed and `gh` signed in to an account that can create releases there:

1. Write the patch notes for players into a file (or a `### <version>` section in `repos.changelog`, the default).
2. Package, with the real `D2R.exe` the release was tested with:
   ```sh
   python release/package_release.py --mod-dir path/to/MyMod --version 0.2.0-alpha --game-exe "<D2R folder>/D2R.exe" --notes notes.md
   ```
   It prints every problem and writes nothing if the launcher would refuse the release.
   **One release for several game builds** (for example 3.4 and 3.3): repeat `--game-exe`, once per game folder
   (`stage.py`: the `--game` folder's exe plus `--extra-game-exe D2R.exe`, repeatable). `compatibility.game_builds` then
   holds one entry per exe, and the launcher accepts a D2R.exe that matches any of them. With several exes each entry's
   `build` label is the `Version` in the `.build.info` beside that exe (an exe without one is refused), not `[game]`;
   the notes and README name every build ("build 95032 or 93847"). One exe works as before, labelled from `[game]`.
   The folders are only read.
3. Build the launcher's validator once (and again after launcher updates), in a checkout of the launcher:
   ```sh
   cd resurrected-launcher/src-tauri
   cargo build --example validate-release
   ```
   and point `RESURRECTED_VALIDATE_RELEASE` at `target/debug/examples/validate-release.exe`. A real publish refuses to
   run without it unless you pass `--skip-launcher-validation`.
4. Dry run: all checks, read-only `gh release view` calls (it fails the same way as a real run when the tag is already
   public or older than the current Latest), the remaining gh commands printed, nothing sent.
   ```sh
   python release/github_release.py 0.2.0-alpha --assets dist --dry-run
   ```
5. Publish:
   ```sh
   python release/github_release.py 0.2.0-alpha --assets dist
   ```
   On success the release is public and Latest, and the launcher offers it. On failure it stays a draft that only you
   can see: fix the cause and run step 5 again (the draft is reused), or delete the draft on GitHub. A version older
   than the current Latest is refused, because Latest is where the launcher's feed comes from; `--allow-older` makes
   it Latest anyway.

A version that is public never changes. To fix a published release, package a new version.

- The manifest: every file of the 7z is `managed`, except `package.preserve`, which are `shipped_default`;
  `install_root` is `mods/<folder>`; `compatibility.game_builds` holds the exe's size and sha256;
  `compatibility.loader_series` lists `catalog.loader_series`; without it (exact pins), `loader_versions` and
  `compatibility.loader_builds`, which pins each `catalog.loader_files` entry (the official D2RLoader files, e.g.
  `[{path = "<D2R folder>/D2RLoader.exe"}]`) by version, size and sha256; `required_settings`
  and `saves` come from `[catalog]`. There is no loader installer pin: the launcher links to the D2RLoader download page.
- `previous_default_sha256` (launcher #134): each `shipped_default` lists the sha256 values earlier releases shipped
  for it, so the launcher's clean install can tell an older release's untouched default from a player edit. The
  values come from the manifest the shared feed recommends now (checked against its pointer), which carries the earlier
  history, plus any `--previous-manifest FILE|URL` (repeatable). Its own current hash is left out, and so is the key
  when nothing remains.
- The archive URL is `https://github.com/<repos.github>/releases/download/v<version>/<7z>`; the feed's `recommended`
  points at the `release-manifest.json` asset next to it, with its exact size and sha256.
- The packager checks everything the launcher would refuse before it writes anything: placeholder or zero hashes,
  non-HTTPS URLs, unsafe or case-duplicate paths, counts, command keys, size limits (manifest 8 MiB, 64 MiB for schema 4; feed 1 MiB), the
  7z's own size and sha256 against `archive`, its top folder against `install_root`, and its entry list against
  `files` + `empty_dirs`. One problem and nothing is written. An `--incomplete` build gets no schema 3 files.
- `--assets` (needs `gh`, signed in): creates `v<version>` as a **draft**, uploads the 7z, `release-manifest.json`,
  `feed.json` (not with a [shared catalog feed](#shared-catalog-feed)) and `SHA256SUMS`, downloads them back and checks them again with the same checks and the launcher's
  `validate-release <manifest> <feed> [<archive>...] [--reused <content_id>...]` (`RESURRECTED_VALIDATE_RELEASE`). Only then is the
  release made public and Latest, which moves `releases/latest/download/feed.json`, the launcher's feed URL, to it.
  Any failure leaves the draft (a rerun reuses it) and exits 1. A public release is never changed: a new release ID
  needs a new version. The release is not marked pre-release, since GitHub's Latest skips pre-releases.

#### Shared catalog feed

Several products (several mods, each with its own repository and releases) can share **one** feed that lists them
all. Each product release then carries only its own `release-manifest.json`; the feed lives on one release of its
own, and every product's release replaces it there. In every product's `release.toml`:

```toml
[catalog]
feed_url = "https://github.com/your-name/your-catalog/releases/download/catalog/feed.json"   # what launchers read
feed_repo = "your-name/your-catalog"   # the repository whose release holds feed.json ...
feed_tag = "catalog"                   # ... and that release's tag
```

Create that release once, by hand, as a **pre-release that is never Latest**, so it never takes the place of the
repository's own Latest release (a launcher's self-update, for example, may read `releases/latest`). For the same
reason `feed_repo` must not be the product's own `repos.github`: every product release is made Latest, and the config
is refused.

```sh
gh release create catalog -R your-name/your-catalog --prerelease --latest=false --title "Catalog feed" --notes "The launcher's catalog feed."
```

What changes with `feed_url` set:

- `package_release.py` reads the shared feed as it is now (`feed_url`, or `--feed-in FILE` for a saved copy; none yet
  is fine) and writes `dist/feed.json` with this release merged in: this product's entry is replaced where it stood
  (an `upcoming` entry becomes `available`), every other product keeps its entry, and `catalog.upcoming` adds the IDs
  the feed does not list yet. `SHA256SUMS` lists only the product release's assets: the 7z and the manifest.
- `github_release.py --assets dist` publishes the product release without `feed.json`, draft first as above. Once it
  is public, the feed step runs:
  1. It downloads the public `release-manifest.json` of the product release and requires it to be byte-equal to
     `dist/release-manifest.json`, so the feed only ever points at bytes players can download.
  2. It takes the feed lock: it uploads `feed.lock` to the feed release without `--clobber`, so a second publish at
     the same time fails there.
  3. It downloads the shared feed, merges this release into it and checks the result (every launcher rule and
     `RESURRECTED_VALIDATE_RELEASE`).
  4. It downloads the feed once more; if it changed in the meantime it stops without uploading.
  5. It replaces `feed.json` (`gh release upload --clobber`), downloads it back, compares, and deletes `feed.lock`.

  So the order is always: the manifest is public first, then the feed points at it.
- It refuses when the feed release is missing, a draft or not a pre-release; when the product release is not public or
  its manifest is not the one in `dist/`; when another publish holds the lock or changed the feed meanwhile; when the
  feed already recommends this release ID with another manifest; and when it recommends a newer release of this
  product (`--allow-older` to go back on purpose). The dry run (`--dry-run`) takes no lock and prints the merge and
  the upload.
- `python release/github_release.py <version> --feed dist` runs only the feed step, for example after it failed. Run
  it with the same `dist/` that was published.

A run that dies between steps 2 and 5 (power cut, killed process) leaves `feed.lock` behind, and every later publish
stops with the command that removes it: `gh release delete-asset <feed_tag> feed.lock -R <feed_repo> -y`. Delete it
only when no other publish is running, then run `--feed dist` again.

#### Content-addressed packs (schema 4)

For a large mod, one 7z per release means players download everything for every update. Pack mode splits the release
into 7z **packs**, each holding a fixed group of files, and names each pack by its content. An update downloads only
the packs whose files changed; an unchanged pack is not built or uploaded again but reused by URL from the earlier
release that published it, even several releases back. Wire format: the launcher's `docs/specs/release-packs.md`
(manifest `schema_version: 4`; the feed stays schema 3). It is opt-in: without `packs.fallback` the output is schema 3,
byte for byte as before. **Do not publish a schema-4 release before a launcher that reads it has shipped and the
owner has approved**: older launchers show "update the launcher" for that product. Pack mode needs
`catalog.min_launcher_version` 0.2.0 or later (`LAUNCHER_PACKS`, the first launcher that installs packs; the contract
fixtures in `tests/fixtures/launcher-packs/` use 0.1.0 and are not releases): with it missing or lower, packaging and
publishing (`--assets` and `--feed`) refuse. A `validate-release` built from a launcher older than 0.2.0 refuses a 0.2.0
minimum, so `--skip-launcher-validation` is needed only until launcher 0.2.0 is released.

```toml
[packs]
fallback = "core"                  # turns pack mode on: the group of every file no rule matches
budget = 1073741824                # uncompressed bytes per pack (default 1 GiB)
max_archive_size = 1073741824      # a built 7z must stay below this (default 1 GiB, always below 2 GiB)
complete_archive = false           # true: also the complete <folder>-<version>.7z, for manual installs

[[packs.groups]]                   # ordered: a file joins the FIRST group with a matching pattern
name = "layouts"
paths = ["MyMod.mpq/data/global/tiles/"]          # "dir/" is a path prefix
[[packs.groups]]
name = "art-act1"
paths = ["MyMod.mpq/data/hd/env/act1/*"]          # anything else is a glob; * also crosses /
```

- **Grouping.** Patterns match the file's path in the mod folder, case-sensitively. Each file lands in exactly one
  pack. Keep group names stable: the name is informational, but a file that moves to another group changes both packs.
  A group over `budget` is split in path order (UTF-8 bytes) into `name.1`, `name.2`, ...; only uncompressed sizes
  decide, so a 7-Zip update never reshuffles packs. A file added early in a split group shifts the later parts, which
  are then new packs: give big, often-changing areas their own groups. A built pack that still reaches
  `max_archive_size` fails the run: lower `budget`.
- **Identity.** `content_id` is the SHA-256 of `d2r-pack-content-v1\n` plus `path TAB size TAB sha256\n` per member,
  sorted by path bytes: timestamps, archive bytes, group name and version do not count. The asset is
  `pack-<content_id>.7z`.
- **Reuse.** `package_release.py` reads the earlier manifests (the shared feed's recommended manifest, plus every
  `--previous-manifest FILE|URL`; `stage.py` passes `--previous-manifest` on). Without a shared feed, pass the last
  published manifest, `https://github.com/<repos.github>/releases/download/v<last>/release-manifest.json`: it carries
  the URLs of every pack it reused, so skipped releases are covered. A pack whose `content_id` (and `install_root`) an
  earlier manifest has is checked against that manifest's size and sha256 through the GitHub release API (one call
  per referenced tag: the release is public and the asset is `uploaded` with that size and `digest` `sha256:<sha256>`);
  if it matches, its `archive` object is copied verbatim. Only an asset without a digest (older uploads) or on another
  host is downloaded and hashed, once, here. Set `GH_TOKEN` (or `GITHUB_TOKEN`; read-only is enough, the Package step's
  `${{ github.token }}`) where packaging runs: without it the API allows 60 calls an hour and sees no private
  repository (packaging warns). Only a definite answer (no such public release, asset missing, not uploaded, other size or digest)
  rebuilds a pack; a rate limit, a server error or no network fails the run instead, on another host too (there only
  HTTP 404 / 410 or other bytes mean absent). If not (deleted, changed, unreachable), the pack is built again from the staged
  files and goes up under this release's tag (a warning says so). Never delete an old release whose packs a published
  manifest references.
- **Dry run.** `package_release.py ... --dry-run` (or `stage.py ... --dry-run`) prints, per pack, its name,
  `content_id`, file count, unpacked bytes, 7z bytes (`-` when not built) and whether it is reused or new, plus the
  upload total. It builds, downloads and writes nothing (without `--plugin`, `--game-extract` or links in the mod
  folder it does not even stage a copy of the mod); reuse is by `content_id` alone there. A real run prints the
  same table with the built sizes.
- **Output.** `dist/` holds the new `pack-<content_id>.7z` files, `release-manifest.json` (compact JSON, so ~30k files
  stay under 8 MiB; the limit is 64 MiB, and above 8 MiB the build prints one non-failing warning: launchers 0.1.9
  and older show a generic refresh or offline error for every product until they self-update), `feed.json`, notes and `SHA256SUMS` (the new packs, the manifest and the per-release
  feed). Pack-only by default: no complete 7z and no `downloader-manifest.json` (schema 2 needs the 7z); with
  `complete_archive = true` both come back. Every check of schema 3 runs, plus the pack rules, and each new pack's
  own 7z listing must be exactly its members under `<folder>/`.
- **Publish.** `github_release.py <version> --assets dist [--dry-run]` as above. First it checks every reused pack
  on its earlier release through the release API again (state, size and digest; no download): one missing or changed
  and nothing is uploaded (package again, which rebuilds it). Then the new packs go up without `--clobber`. On a draft
  rerun a pack already uploaded with the same size and digest is kept, and a broken one (half uploaded) is deleted from
  that unpublished draft and uploaded again. After the upload the new packs are checked by the draft's size and digest
  against `dist/` (one without a digest is downloaded back), the other assets are downloaded back and checked,
  `validate-release` runs once for the release (the manifest, the feed, every new pack, then one `--reused` followed by every other pack's content_id), and only then is the release made public, which moves the feed. The dry run prints the new and reused packs and the upload bytes.
- **Disk.** Packs are built straight from the staged folder through 7-Zip list files; nothing is copied per pack.
  A pack run reads the folder it is given in place (with `release/stage.py`, its `.stage-mod/` copy), so peak use
  is one unpacked copy plus the new packs and, with `packs.complete_archive`, the complete 7z; only `--nexus` adds the
  `dist/stage/` copy back. Nothing outside `dist/` is written, so a project's build caches are untouched.

### Loader series

A release declares the D2RLoader **series** it supports (`catalog.loader_series = ["1.4"]`), not exact patches. The
launcher accepts any `MAJOR.MINOR.PATCH[-prerelease]` loader of a listed series (1.4.0-beta, 1.4.0, 1.4.7) and refuses
others (1.3.1-beta, 1.5.0) or invalid versions. Players install and update D2RLoader themselves from the official page,
and a new loader patch needs no new release and no config change. The manifest carries no exact loader version,
loader hash or download data. The contract and the shared fixtures (`tests/fixtures/launcher-loader-series/`) are the
launcher's `docs/specs/release-manifest.md`, "Loader series".

Four separate things, not to be mixed:

- **Supported series** (`loader_series`): what the publisher promises, checked by the launcher before Play.
- **Tested builds**: the loader builds the release was actually run on. Name them in the release notes
  ("tested on 1.4.0-beta"); they are evidence, not a requirement.
- **Build-time SDK pins**: the PluginSDK and ABI the plugins are compiled against (the plugin template's pin). They stay
  exact.
- **Runtime safety gates**: a plugin's own image and ABI checks at load (the `d2r-engine` skill). They still refuse an
  incompatible loader or game image on any patch of the series.

Rollout: launchers up to 0.2.0 refuse the unknown field and keep that product's last valid release. Set
`min_launcher_version` to the first launcher release that reads `loader_series` before publishing one. Published
releases keep their exact pins. `loader_series` cannot be combined with `loader_versions`, `loader_files` or
`stage.loader_from_game`: the config check refuses that.

The series is the launcher's: the downloader and its release-page and NOTES text still name the exact
`[d2rloader] version`, which the downloader checks as before. Keep it at the tested build.

## Companion plugins

A mod can ship community plugins next to its own (a loot filter, a stash search). `release/companions.py` fetches them
from a manifest that pins each one by SHA-256, so a release never contains a binary nobody checked, and installs them
with the mod. `release/companions.example.json` shows the manifest (default place: `companions/manifest.json`).

```sh
py -3 release/companions.py fetch   --root path/to/mod          # download, check, unpack into generated/companions/
py -3 release/companions.py install --root path/to/mod --game <D2R folder>   # modkit install + overlay
```

An entry names a GitHub release asset (`repo` + `tag` + `asset`), a file at a commit (`repo` + `commit` + `asset`), or a
URL (`url` + `asset`), the `sha256` of that download, and `files`: which files to take and where they go in the mod
folder. Options per entry, for what only some companions need:

| Option | Meaning |
|---|---|
| `filter_tables` | Vanilla tables the plugin reads from `<mod>.mpq/data/global/excel/`. The union over all entries is copied from the game's files when the build did not ship them. |
| `loader_settings` | `{"section": {"key": value}}` written into `d2rloader/config/d2rloader.toml` unless the key is set already, for example `{"d2rcore.items": {"item_stat_ranges": true}}`. |

The project's own settings for a companion (a filter file, plugin configs) are listed in the manifest's top-level
`config` (default `["companions/config/"]`; a folder entry copies its subfolders too, e.g. `config/filter/*.json`) and replace the zip's defaults; `install` also overwrites a player's edits to
those files in `d2rloader/config/`. `d2rloader.toml` is refused there and as a companion's `files` target, in any casing, separators, trailing dots or spaces, or as an 8.3 alias (`D2RLOA~1.TOM`): use `loader_settings`, which merges. The
top-level `project_files` (`{"companions/x/settings.txt": "{mod}.mpq/data/global/excel/x/settings.txt"}`) copies project
files to other places in the mod folder (`{mod}` is its name) when `install` or the stager overlays the companions; a
missing source file is an error. A top-level
or per-entry `game` (`"3.3"`, major.minor only, never a build number) is compared with the Version in
`<game>/.build.info` before `install` copies anything; a mismatch refuses, and an unreadable `.build.info` (Steam) only
warns. `install` records the companion files it copies in `d2rloader/companions-installed.json` and deletes, on the next
run, the recorded files the manifest no longer produces (a dropped companion), except a path a `mod.json` plugin now
uses. The record knows only what an install copied: other files, and everything in a mod folder without a record, are
left alone, except the top-level `retired` list. It names the files former companions put in the mod folder
(`"d2rloader/plugins/old.dll"`, `"d2rloader/config/<plugin id>.toml"`); `install` moves each one present that the
manifest no longer gives to a backup outside the game (`--backup-dir`, else `MODKIT_BACKUPS`, else
`~/.d2r-modkit/stray-plugins`). Neither step ever acts on a path through a junction or symlink; with `retired`, a mod
folder or backup folder that is itself a link is refused before anything moves. The launcher prunes removed
companions using the previous release's file list. During an update, the
[downloader](./downloader.md#install-update-and-repair) deletes local files, including former companions, whose paths
are absent from the incoming manifest's `files` and `preserve` lists. D2RLoader logs and crashes and the downloader's
marker and download folder are excluded from this pruning. Bump one companion per change, after a coexistence check
in a test slot. `fetch` never commits anything:
`generated/` stays out of the repository. The [release stager](#changelog-fragments-and-the-stager) installs the same
companions into the staged folder.

## Release notes

`release.sh` and `github_release.py` read the **`### <version>` section** of `CHANGELOG.md` (`repos.changelog`). The
heading may carry a date after the version (`### 1.0.1 (2026-01-12)`). `### 1.0.1-rc1` is not the section of `1.0.1`.
The section ends at the next `###` or `##` heading, so use `####` category headings (or bold labels) inside it:

```markdown
## Releases

### 1.0.1 (2026-01-12)

**Restart the game after updating.**

#### Fixes

- Fixed a crash when entering the Den of Evil (#17).

#### Changed

- The downloader now warns when another mod is the loader's default.
```

Write for the person playing: one line per change, start with a verb, give the bug number, put what the player must do
first in bold. No file names, no internal names.

### Changelog fragments and the stager

Pull requests do not edit `CHANGELOG.md`: each adds a small file to `changelog.d/` (format and rules in
`templates/changelog.d/README.md`), so two PRs never conflict on the changelog. The changelog keeps a `### Unreleased`
section; in the release commit rename it to `### <version> (<date>)`. `release/stage.py` then does the project half of
a release in one fail-fast run:

```sh
py -3 release/stage.py --root path/to/mod --game <D2R folder> [--version 1.2.3] [--out dist]
```

It folds the fragments in memory and checks the version's section exists, checks the game image (D2RLoader.exe's PE
timestamp against `game.image_timestamp`, when set) and the item type ids of `out/data`, lays out the installed mod
folder (`out/data`, modinfo, loader metadata, `stage.plugins` from `stage.plugin_build_dir`, and with
`stage.companions` the [companion plugins](#companion-plugins) and the vanilla tables they read, plus the project's
`LICENSE`, `LICENSE.md`, `LICENSE.txt`, `NOTICE`, `NOTICE.md`, `NOTICE.txt` and `COPYING` that exist, at the mod
folder's root), runs
`package_release.py`, and writes the changelog section as the release notes. The fragments are deleted only after all of
that succeeded. The `[stage]` and `repos.fragments` keys are in `release/release.example.toml`.
`--notes FILE` (or `stage.notes = "docs/release-notes/{version}.md"` in release.toml, `{version}` filled in, `--notes` relative to the current folder, `stage.notes` relative to
the project) ships a condensed player notes file instead of the changelog section: it is passed to `package_release.py
--notes` (so it is the catalog manifest's `release_notes`) and is the release notes file. The changelog section must
still exist. Without either, nothing changes.
Two optional extras for a mod that ships a plugin built elsewhere or pins the official loader. `--extra-plugin
PATH[@SOURCE]` (repeatable) ships one more prebuilt DLL next to `stage.plugins` and adds the line
`<dll name>: <SOURCE>, sha256 <hash>` to the release notes, so the release stays traceable to that exact file.
`stage.loader_from_game = true` pins `<--game>/D2RLoader.exe` in `catalog.loader_files` at the `[d2rloader]` version
(through a copy of release.toml in the staging folder; release.toml must then not set `catalog.loader_files`).

The stager refuses a `mod.json` `name` that is not a single plain folder name or differs from `mod.folder`, and it
runs `package_release.py` in the project folder, so `--root` works from any folder. It leaves only the release assets
in the output folder (the staged mod folder is removed). `repos.fragments` must be a folder below the project, not the
changelog's own folder. Fragments fold into the `### <version> (<date>)` section when it exists, else into
`### Unreleased`.

To fold the fragments into the changelog yourself (for example before the release commit, or because a workflow
refuses to run while `changelog.d/` has fragments), run:

```sh
py -3 release/changelog.py fold --root path/to/mod --version 1.2.3
```

It adds each fragment to the version's section (else `### Unreleased`) and deletes the fragments; commit the result.

## Release manifest

`release-manifest.json`, `schemaVersion` **2**. The packager writes it; the publisher adds `objectsBase` and `launcher`;
the server adds `archive.path` and replaces `archive` with the 7z it builds.

```json
{
 "schemaVersion": 2,
 "name": "My Mod",
 "version": "1.0.1",
 "released": "2026-01-12",
 "complete": true,
 "d2r": { "build": "93847", "version": "3.3.0" },
 "d2rloader": { "version": "1.3.1-beta", "url": "https://example.com/loader/", "size": 0, "sha256": "000...0", "signerThumbprint": "" },
 "launch": { "default_mod": "MyMod", "launch_arguments": "" },
 "modFolder": "MyMod",
 "saveFolder": "MyMod/",
 "preserve": ["d2rloader/config/d2rloader.toml"],
 "emptyDirs": ["d2rloader/plugins"],
 "fileCount": 3,
 "totalSize": 45,
 "files": [
  { "path": "MyMod.mpq/data/a.txt", "size": 3, "sha256": "98ea6e4f...7be4" }
 ],
 "objectsBase": "objects/",
 "launcher": { "version": "1.0.0", "path": "downloader/1.0.0/MyMod-Downloader.exe", "size": 123456, "sha256": "..." },
 "archive": { "format": "7z", "name": "MyMod-<version>.7z", "size": 268, "sha256": "...", "path": "releases/<version>/MyMod-<version>.7z" }
}
```

| Field | Meaning |
|---|---|
| `schemaVersion` | `2`. The tools refuse another number. |
| `name`, `version`, `released` | Shown to players; `released` is the packaging date (`SOURCE_DATE_EPOCH` is honoured). |
| `complete` | `false` for an `--incomplete` CI package. Such a package never reaches `stable`. |
| `d2r` | `build`, `version` the plugin needs; optional `imageTimestamp`. With several `--game-exe`, also `versions`: every accepted major.minor (`["3.3", "3.4"]`); the downloader accepts a game on any of them, `version` stays for older downloaders. |
| `d2rloader` | The pinned loader: `version`, `url`, informational `size` and `sha256`, `signerThumbprint`. The downloader compares the version and links to the site. It never downloads the loader. |
| `launch` | What the player's loader config needs so the mod starts by itself (`default_mod`, `launch_arguments`). |
| `modFolder`, `saveFolder` | Folder under `<D2R>/mods/`, and the `savepath` for characters. All `files` paths are relative to `mods/<modFolder>/`. |
| `preserve` | Files the player may edit. The downloader writes them only when missing and never overwrites or deletes them. |
| `emptyDirs` | Empty folders the release holds, so the server builds the same 7z. |
| `fileCount`, `totalSize`, `files[]` | Every file: `path` (`/`, no `..`), `size`, `sha256` (lower-case hex). Files with equal bytes share one object. |
| `pluginVersion` | Present when `--plugin-version` was given. |
| `launcherMin` | Present when `downloader.min_version` is set: the oldest downloader that can install this release. |
| `objectsBase` | Always `objects/`. A file's bytes are at `<objectsBase><sha[0:2]>/<sha>`. |
| `launcher` | The downloader published with this release: `version`, `path`, `size`, `sha256`. The running downloader updates itself from the newest one. |
| `archive` | The player's 7z, built by the server: `format`, `name`, `size`, `sha256`, `path`. |

Two manifests are "the same release" when they are equal after leaving out `released` and `archive`.

### Channel file

`channels/<channel>.json`, `schemaVersion` **1**. This is the only file players read without a hash to check, so it is
tiny, never cached, and written last.

```json
{
 "schemaVersion": 1,
 "version": "1.0.1",
 "manifest": "releases/1.0.1/release-manifest.json",
 "manifestSha256": "637714b1ce1c7f21f75eed215cd3a1a6801bcde437c0cff3d38c6f285cec5449",
 "publishedAt": "2026-01-12T15:44:48Z"
}
```

A reader checks `sha256(manifest bytes) == manifestSha256`. If they differ it is a stale cache or a half-published
release: wait and retry.

### READY file

The upload's trigger and checklist, written by the publisher into `incoming/<version>/READY`:

```json
{
 "schemaVersion": 1, "version": "1.0.1", "channel": "test", "force": false,
 "objectsPack": "objects-5acefa290ef520ce.7z", "objectCount": 3, "launcher": "MyMod-Downloader.exe",
 "files": { "release-manifest.json": { "size": 1800, "sha256": "..." }, "objects-5acefa290ef520ce.7z": { "size": 400, "sha256": "..." } }
}
```

The server refuses an upload whose folder holds a file that `READY` does not list, or whose files do not match it.

## Hosting layout

One folder on the host is the **site root**. Players' downloaders read it over HTTPS (`site.url`, which ends in `/`).

```
<site root>/
  channels/stable.json, test.json          the pointers; Cache-Control: no-cache
  releases/<v>/release-manifest.json       the manifest
  releases/<v>/<Folder>-<v>.7z             the manual download; the server builds it from objects/
  releases/<v>/SHA256SUMS, RELEASE_NOTES-<v>.md
  objects/<sha[0:2]>/<sha256>              raw file bytes, shared by all versions; immutable
  downloader/<v>/<exe>, <exe>.sha256       the downloader published with a release
  .sync/wanted, status.json                server-only (dot folder: never served, never mirrored)
<root>/incoming/<v>/                       uploads waiting for the server (a sibling of the site root, never served)
```

Why it is built this way:

| Choice | Reason |
|---|---|
| Objects named by sha256 | A file that did not change is never uploaded or downloaded again. A half-written file cannot pass for a good one. |
| The 7z is built on the server | The big archive never has to cross your slow uplink. Only the changed files do. |
| Channel file last | Players never see a pointer to something that is not there yet. |
| `incoming/` outside the site root | A half upload can never be downloaded. |

## The download host

A small Linux server. It needs `python3` (3.9+), `7zip` (`apt install 7zip` gives `7zz`), `openssh-server`, and any
web server that serves static files. The commands below are an example for Debian or Ubuntu; change names and paths to
match `release.toml` (`[server]`: `root`, `site_dir`, `user`).

**1. The upload user and the folders.** The user can only upload files by SFTP: no shell.

```sh
useradd --system --home-dir /srv/mod-files --shell /usr/sbin/nologin modrelease
install -d -o root  -g root  -m 0755 /srv/mod-files            # a chroot must belong to root
install -d -o modrelease -g modrelease -m 0755 /srv/mod-files/incoming /srv/mod-files/mymod
install -d -m 0755 /etc/ssh/authorized_keys
echo "ssh-ed25519 AAAA... publish key" > /etc/ssh/authorized_keys/modrelease      # the PUBLIC half of site.identity
```

`/etc/ssh/sshd_config` (then `systemctl reload ssh`):

```
Match User modrelease
    ChrootDirectory /srv/mod-files
    ForceCommand internal-sftp
    AuthorizedKeysFile /etc/ssh/authorized_keys/%u
    PasswordAuthentication no
    AllowTcpForwarding no
    X11Forwarding no
```

Inside the chroot the site is `/mymod` and incoming is `/incoming`, so `site.target = "sftp://modrelease@<your-server>/mymod"`
and `site.incoming = "../incoming"`.

**2. The web server.** Serve `/srv/mod-files/mymod` at `site.url`. It must support `Range` requests, must not list folders, and
must not serve dot files (`.sync/`). Channel files must not be cached, objects can be cached forever:

```nginx
location /mymod/          { root /srv/mod-files; autoindex off; }
location ~ /\.            { return 404; }
location /mymod/channels/ { root /srv/mod-files; add_header Cache-Control "no-cache"; }
location /mymod/objects/  { root /srv/mod-files; add_header Cache-Control "public, max-age=31536000, immutable"; }
```

**3. The ingest** (`release/dl_ingest.py`). One file, standard library only. It runs as the upload user and checks and
publishes whatever waits in `incoming/`.

```sh
install -d -m 0755 /opt/mod-release
install -m 0755 release/dl_ingest.py /opt/mod-release/dl_ingest.py
cp release/server/mod-release-ingest.service release/server/mod-release-ingest.path release/server/mod-release-ingest.timer /etc/systemd/system/
# edit mod-release-ingest.service: User/Group, --root, --site (server.site_dir), --channels (site.channels)
systemctl daemon-reload
systemctl enable --now mod-release-ingest.path mod-release-ingest.timer
```

| Unit | What it does |
|---|---|
| `mod-release-ingest.path` | `PathChanged=/srv/mod-files/incoming`. Starts the service when the publisher renames `<v>.uploading` to `<v>`. |
| `mod-release-ingest.timer` | A safety net: 5 minutes after boot, then 15 minutes after each run, in case an upload finished while a run was busy. |
| `mod-release-ingest.service` | `Type=oneshot` as the upload user: `python3 -I /opt/mod-release/dl_ingest.py --root /srv/mod-files --site mymod --channels stable,test`. Low priority, up to 3 hours, hardened: read-only system, writes only `/srv/mod-files`, **no network**, no new privileges. |

Run by hand with `python3 -I /opt/mod-release/dl_ingest.py --root /srv/mod-files --site mymod [--channels stable,test] [--7z PATH]
[--retry VERSION]`. Two runs never overlap (a lock on `incoming/`).

For every waiting folder, in version order, it does:

1. Checks `READY` and every file it lists (size, sha256). A file `READY` does not list is refused.
2. Checks the manifest: `schemaVersion` 2, the right version, `objectsBase` is `objects/`, safe paths, no duplicate
   paths, no same sha256 with two sizes, counts and sizes add up, a `launcher` entry only if an exe came with it, and no
   `complete: false` for `stable`.
3. Reads the list of the objects 7z before extracting anything (only plain files, each named by a sha256 from the
   manifest, each with the right size), extracts it to a scratch folder, hashes every file, and moves them to `objects/`.
4. Checks the host has every object the manifest needs. Reads each one again while it links the player's mod folder
   together, and builds `releases/<v>/<Folder>-<v>.7z`. The manifest gets its `archive` entry.
5. Writes the release folder (7z, notes, `release-manifest.json`, `SHA256SUMS`) and `downloader/<v>/`.
6. Writes `channels/<channel>.json` **last**.
7. Deletes the upload and the scratch folder, and removes `*.part-*` leftovers older than an hour.
8. Writes `<site>/.sync/wanted` to start the mirror.

Every file is written under a temporary name and renamed. When a check fails, the reason goes into
`incoming/<v>/REFUSED`, the folder stays for a look, and later runs skip it. Read the reason with
`journalctl -u mod-release-ingest -n 50 --no-pager`. After you fix the cause on the host, run `dl_ingest.py --retry <v>`; if
the upload itself was damaged, `publish --force` uploads again.

## CDN mirror

Optional. Use it when players should download from a bucket behind a CDN instead of from your own server (more
bandwidth, nearer to players). The host stays the origin and the backup. The step-by-step setup is
[release/CDN.md](../release/CDN.md); this is the idea.

```mermaid
flowchart LR
    H["Download host<br/>/srv/mod-files/mymod"] -- "dl_sync.py + rclone" --> B[("S3-compatible bucket<br/>my-mod-files/mymod/")]
    B -- fetch --> W["Cloudflare Worker<br/>cloudflare-worker.js"]
    W -- HTTPS --> P(["Player's downloader<br/>files.example.com/mymod/"])
```

- **The bucket** is any S3-compatible provider, with file listing off and objects publicly readable. An access key
  limited to that bucket goes into the host's `rclone.conf` (`/etc/mod-release/rclone.conf`) and nowhere else.
- **`release/dl_sync.py`** runs on the host as the upload user, started by `mod-release-sync.path` (it watches
  `<site>/.sync/wanted`, which the ingest, `promote` and `gc` rewrite) and by `mod-release-sync.timer` (every 30 minutes).
  Order of one pass: objects first, then `releases/` and `downloader/`, then the manifests, then `channels/*.json`
  **last**, and deletions only at the very end (never an object a release on the site still uses, and never more than
  half the bucket at once without `--allow-mass-delete`). Dot files, `*.part-*` and links are never uploaded.
  Options: `--dry-run`, `--no-delete`, `--acl ""` (a provider without object ACLs), `--check [--sample N | --full]`.
- **Headers per prefix:** `objects/` gets `public, max-age=31536000, immutable`; `channels/` gets `no-cache` and
  `application/json`; `releases/` and `downloader/` get `public, max-age=3600`.
- **`release/cloudflare-worker.js`** serves the bucket under your own domain. It answers `GET` and `HEAD` only, serves
  only paths under `SITE_PREFIX`, refuses dot and encoded-dot segments, forwards `Range`, turns the bucket's 403 into
  404 and drops its `x-amz-*` headers. It holds no secrets. Two plain-text variables: `BUCKET_URL` and `SITE_PREFIX`.
  If a check gets HTTP 403 from Cloudflare, switch off "Browser Integrity Check" for that host: the downloader is a
  program, not a browser.
- **Units:** `mod-release-sync.service` (`ExecStart=python3 -I /opt/mod-release/dl_sync.py --site /srv/mod-files/mymod --remote
  mirror:my-mod-files/mymod --config /etc/mod-release/rclone.conf`; edit the three options), `mod-release-sync.path`,
  `mod-release-sync.timer`. The service can read the site but write only `.sync/`.

Check it:

```sh
curl -sI https://files.example.com/mymod/channels/stable.json       # 200, cache-control: no-cache
curl -sI https://files.example.com/mymod/objects/ab/<some sha256>   # immutable, accept-ranges: bytes
curl -sI https://files.example.com/mymod/.sync/status.json          # 404: dot files are never uploaded
python release/publish_release.py verify --url https://files.example.com/mymod/ --channel stable
python release/publish_release.py list                              # last line: Mirror sync: ok at ...
```

If the bucket is lost, `systemctl start mod-release-sync` fills it again from the host. When a large `gc` removed more
than half of the files, the sync refuses to delete them; run `dl_sync.py --allow-mass-delete` by hand that one time.

## The config file

One file, `release.toml`, for every script (`release/release.example.toml` has all keys with placeholder values).
A command-line option beats an environment variable, which beats the file, which beats the built-in default.

| Section | Keys |
|---|---|
| `[mod]` | `name` (shown to players), `folder` (one plain word: the folder under `mods/` and the 7z's top folder), `save_folder` (`savepath`), `website`. |
| `[game]` | `version`, `build`, optional `image_timestamp` (PE TimeDateStamp of D2RLoader.exe, the image plugins check; the stager reads it from `--game`). |
| `[d2rloader]` | `version`, `url`, `size`, `sha256`, `signerThumbprint`. Informational: the downloader never downloads the loader. |
| `[launch]` | `default_mod`, `launch_arguments`: written into the manifest's `launch`. |
| `[package]` | `dist`, `plugin_dir`, `plugin_forbidden_strings`, `preserve`, `forbidden` (regular expressions on the path in the mod folder), `data_dir`, `keep_identical`. |
| `[downloader]` | `exe_name` (the file name players get), `exe` (the built file `release.sh` publishes), `min_version`. |
| `[site]` | `url` (HTTPS, ends in `/`), `target`, `identity`, `incoming`, `channels`, `publish_channel`, `promote_channel`. |
| `[server]` | `root`, `site_dir`, `user`. Not read by your PC's scripts: values to copy into the units and the ingest command line. |
| `[mirror]` | `enabled`, `endpoint`, `bucket`, `prefix`, `rclone_remote`, `rclone_config`, `acl`. Also for the host. |
| `[repos]` | `changelog`, `github`, `github_token_env`, `github_token_file`, `forgejo_url`, `forgejo`, `forgejo_token_env`, `forgejo_token_file`. |

Environment variables: `MODKIT_PUBLISH_TARGET` (replaces `site.target`), `MODKIT_SFTP` (replaces the `sftp` command),
`MODKIT_GITHUB_TOKEN`, `MODKIT_FORGEJO_TOKEN`, `PYTHON` (for `release.sh`).

## Lessons

These were paid for in real releases.

- **Never pipe publish output through `tail`, `head` or `grep`.** A pipe hides the exit code of the command that failed,
  and an upload that died was reported as a success. Run the publish steps bare. To keep a shorter log, write it to a
  file (`... > release.log 2>&1`) and read the file afterwards. `release.sh` has no pipes on its publish steps for this
  reason, and its `set -euo pipefail` needs that.
- **Do not switch branches, rebase or edit in the checkout a release is running from.** The package is read from the
  working tree while the job runs, and a tag points at a commit. One release got its tag on the wrong commit this way.
  `release.sh` reads `HEAD` once at the start and tags that; do other work in a separate worktree
  (`git worktree add ../work`).
- **Always publish the downloader entry.** The downloader updates itself from the `launcher` entry of the newest
  manifest. A release published without `--downloader` has no entry, so players keep the downloader they have, and
  `gc` can remove a downloader that no kept release names. A published version never changes, so you cannot add the
  entry to the same version afterwards: it has to be in the first publish. `release.sh` prints a note when no downloader
  is given; treat it as a warning. The exe's own version resource is the version, so build the downloader with its
  version bumped when it changed, or every downloader will offer itself the same exe forever.
- **Release pages come last.** A release page for a version players cannot download is a bug. `release.sh` creates them
  only after the version is live on both channels.
- **A published version never changes.** To fix a release, publish a new version. `--force` exists for a broken upload,
  not for edits.
- **`test` first, `stable` second.** Publish to `test`, look at it with `verify` and a [release
  install](./testing.md#test-what-players-get) on a slot, then promote.
- **Compare the server's copy of `dl_ingest.py` with the repo's before you publish.** An old ingest refuses a newer
  manifest. After you change a server script, copy it to `/opt/mod-release/` and `diff` the two.
- **Ask first.** Publishing, a new target and a new channel are outward-facing. Ask the owner.
- **Keep secrets out.** Keys and tokens live in files in your home folder. `python tools/check_public.py` must print
  nothing before you push.

## Recover a failed publication

Stop at the first failure and inspect the captured log. Repair and rerun the whole release script without
skipping ahead or changing branches. A failed upload or launcher validation may leave a private draft.
If a page escaped before the version went live, unpublish it and inform the owner. If the wrong commit
was tagged, get owner approval before retagging from the captured SHA. Never force-push a public repo
without explicit approval. Fix an already published release with a new version. For a public mirror,
use [the scrub-and-mirror procedure](../tools/publish_mirror.md) after scanning; carry direct owner edits back first.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `bad version '...'` | Use `1.2.3` or `1.2.3-rc1`. |
| `site.url is still the example` | Edit `site.url` in `release.toml`. `release_config.py check` lists every placeholder. |
| `the target '...<your-server>...' still has a placeholder` | Set `site.target` or `MODKIT_PUBLISH_TARGET`. |
| `<changelog> has no '### 1.0.1' section` | Add the section. Three `#`, then the version. |
| `no 7-Zip found` | Install 7-Zip (`apt install 7zip` on Debian or Ubuntu). |
| `refusing to package test or player files: ...` | A file matches `package.forbidden`. Remove it from the mod folder; do not weaken the pattern. |
| `... contains 'testharness' (a release build must compile the test harness out)` | The plugin DLL is a harness build. Use the release build. |
| `sftp ... failed` | Key, user, host or path wrong. Try `sftp -i <key> modrelease@<your-server>` by hand. The path is as the chroot sees it. |
| `upload failed 6 times ... Run the same command again: it resumes` | A bad line. Run the same command again; the big file resumes. |
| `already published with different contents` | Published versions are immutable. Release the change as a new version. |
| `the server refused the earlier upload` | Read `incoming/<v>/REFUSED` and `journalctl -u mod-release-ingest`. Fix the cause, then `dl_ingest.py --retry <v>` on the host, or `publish --force`. |
| `incoming/<v> holds another upload ... waits for the server` | The ingest has not run yet, or does not run. `systemctl status mod-release-ingest.path`; `systemctl start mod-release-ingest`. |
| `channel stable shows 1.0.0, not 1.0.1` | The ingest or the mirror is not finished. `verify --wait` keeps polling. If a CDN keeps an old channel file, purge `channels/*` in it. |
| `Range requests are not served` | The web server or CDN ignores `Range`. The downloader needs it to resume. |
| `manifest sha256 does not match the channel file` | A stale cache or a half-published release. Wait; purge the cache; check `list`. |
| `Mirror sync: FAILED ...` (last line of `list`) | `journalctl -u mod-release-sync`; check `rclone.conf` and the bucket key. The host stays correct; the timer retries. |
| `complete=false ... not for the stable channel` | You packaged with `--incomplete`. Package again with the full game data. |
| `release pages` fail with 401 or 404 | Token or repository setting wrong. `github_release.py <v> --dry-run` shows the body without a token. |

## Try it without a server

The whole pipeline runs on one machine with local folders. The host's `incoming/` is a sibling of the site folder:

```sh
mkdir -p demo/site demo/incoming
python release/package_release.py --mod-dir path/to/MyMod --version 1.0.0
python release/publish_release.py publish --target dir:demo/site --version 1.0.0 --channel test
python release/dl_ingest.py --root demo --site site
python release/publish_release.py promote 1.0.0 --channel stable --target dir:demo/site
python release/publish_release.py list --target dir:demo/site
```

Point a [release install](./testing.md#test-what-players-get) at it with `--site dir:demo/site`.
