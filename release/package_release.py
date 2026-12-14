"""Package a finished mod folder as a player release: a .7z for manual installs and the manifest the downloader reads.

The script does not build anything. You give it the finished mod folder (the folder that goes into <D2R>\\mods\\<folder>)
and it writes into dist/:

  <Folder>-<version>.7z        the archive for manual installs: solid LZMA2 7z (-mx7) with the mod folder at the top,
                               no time stamps and fixed file times, so it is reproducible with a given 7-Zip build.
                               7-Zip is required; without it the run stops before it changes anything.
  downloader-manifest.json     schemaVersion 2 for the self-hosted downloader: the release's metadata and every file with
                               size and sha256 (docs/release.md "Release manifest"); publish_release.py uploads it to the
                               download host as releases/<v>/release-manifest.json
  release-manifest.json        with [catalog] set: schema 3 for the Resurrected launcher (see "Schema 3" below)
  feed.json                    with [catalog] set: the schema 3 feed that recommends this release
  RELEASE_NOTES-<version>.md   a skeleton to fill in: requirements and install steps
  SHA256SUMS                   sha256 of the 7z(s), the manifest and the notes; with [catalog] only of the GitHub assets (7z, manifest, feed)
  <Folder>-<version>-nexus.7z  with --nexus: the same mod folder plus <Folder>/INSTALL.txt (install steps for players who
                               download by hand or with a mod manager), for an upload to Nexus Mods (docs/distribution.md)

downloader-manifest.json, schemaVersion 2 (the publisher adds objectsBase and launcher, the server adds archive.path):

  schemaVersion  2                         name         mod.name              version   as given
  pluginVersion  --plugin-version (opt.)   released     date, SOURCE_DATE_EPOCH honoured
  complete       false for --incomplete    modFolder    mod.folder            saveFolder mod.save_folder
  d2r            {build, version[, imageTimestamp][, versions]}  the game build the release was made for; versions: every
                 accepted major.minor (only with several --game-exe)
  d2rloader      {version, url, size, sha256, signerThumbprint}   the pinned loader (informational: never downloaded)
  launch         {default_mod, launch_arguments}         what the downloader writes into the loader config
  preserve       files a player edits; never overwritten after the first install (package.preserve)
  archive        {format: "7z", name, size, sha256}      the manual download (the server rebuilds it, same bytes)
  emptyDirs      folders that exist but hold no file     fileCount, totalSize   counts over files[]
  files          [{path, size, sha256}] sorted by path   path is relative to the mod folder, "/" separators
  launcherMin    downloader.min_version (opt.)           older downloaders are told to update first

Schema 3 (release-manifest.json and feed.json, written only when catalog.product_id is set; the wire format is the
launcher's docs/specs/release-manifest.md). Everything is checked against the launcher's rules before a file is written,
including the 7z's own entry list against files + empty_dirs; one problem and the run stops with nothing written. The
archive URL is https://github.com/<repos.github>/releases/download/v<version>/<7z>, so publish with
`github_release.py --assets dist` (draft first, verified, then public). Inputs: the [catalog] config, --game-exe (the
real D2R.exe the release was tested with: its size and sha256 go in compatibility.game_builds) and --notes (the patch
notes text; default: the version's section of repos.changelog). An --incomplete build writes neither file.
With catalog.feed_url (one catalog feed shared by several products) feed.json is the shared feed as it is now
(catalog.feed_url, or --feed-in FILE) with this release merged in, every other product kept, and SHA256SUMS covers only
the 7z and the manifest; github_release.py --assets merges it again into the live feed once the release is public.

Schema 4 (with [packs] set as well, docs/release.md "Content-addressed packs"; the wire format is the launcher's
docs/specs/release-packs.md): the files are grouped by packs.groups (first match, else packs.fallback), groups over
packs.budget are split in path order, and each pack is pack-<content_id>.7z, built straight from the staged folder.
A pack an earlier manifest (--previous-manifest, the shared feed's) already has with the same content_id is reused by
URL once the release API shows its asset uploaded with the recorded size and sha256 digest (a full download only for an
asset without a digest); otherwise it is built for this tag. No complete 7z and
no downloader-manifest.json unless packs.complete_archive. --dry-run prints the pack table and writes nothing.

Nothing else goes in: no test harness files, saves or logs (the run stops if one is in the folder; the patterns are
package.forbidden in the config). The folder you give is never changed: it is copied to dist/stage/ first, except in
a pack-only run of a folder named mod.folder without --plugin, --game-extract, --nexus or links in it, with --out
outside it, which only reads it.

  py -3 release/package_release.py --mod-dir path/to/MyMod --version 1.0.0 [--config release.toml]
        [--plugin build/mymod-core.dll [--plugin-version 1.0.0]] [--game-extract DIR] [--incomplete] [--nexus] [--out dist]
        [--game-exe "C:/Program Files (x86)/Diablo II Resurrected/D2R.exe"] [--notes notes.md]

--plugin DLL        copy a plugin DLL into <mod>/<package.plugin_dir>/ (it is checked: a DLL that contains one of
                    package.plugin_forbidden_strings is refused, and with --plugin-version it must carry that version text)
--game-extract DIR  the game's own files, extracted (DIR/data/... or DIR/...): a mod file that is a byte copy of the
                    same path there is left out of the release, because the game reads its own copy anyway
--incomplete        a CI package without the game data: the manifest says complete=false and the 7z is named
                    <Folder>-<version>-incomplete.7z. Publishing it to the stable channel is refused.
--nexus             also write <Folder>-<version>-nexus.7z: players extract it into <D2R>\\mods\\ and read INSTALL.txt
"""
import argparse
import copy
import datetime
import fnmatch
import hashlib
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_config  # noqa: E402

SCHEMA = 2  # 2: the 7z ("archive") replaced the zip; the downloader installs from it or from the objects
STAMP = (2026, 1, 1, 0, 0, 0)  # the staged files' mtime
# 7z: LZMA2, one solid block, multithreaded. No time stamps go in the archive (-mtm/-mtc/-mta off) and the staged files get
# STAMP as mtime anyway; the same input gives the same bytes with the same 7-Zip build.
SEVENZ_ARGS = ["a", "-t7z", "-m0=lzma2", "-mx=7", "-ms=on", "-mmt=on", "-mtm=off", "-mtc=off", "-mta=off", "-bd", "-y"]
SEVENZ_NAMES = ("7z", "7zz", "7za", "7zr")
NO_7Z = ("no 7-Zip found (Program Files\\7-Zip\\7z.exe, or 7z / 7zz / 7za / 7zr on PATH). A release is a .7z only: install "
         "7-Zip (https://www.7-zip.org; Debian / Ubuntu: apt install 7zip) and run again")

DOWNLOADER_MANIFEST = "downloader-manifest.json"  # schema 2; the host's name for it stays release-manifest.json
CATALOG_MANIFEST = "release-manifest.json"  # schema 3, the launcher's asset name
FEED = "feed.json"
CATALOG_SCHEMA = 3  # the feed always, and the manifest in legacy mode
PACK_SCHEMA = 4  # the manifest in pack mode ([packs]): the launcher's docs/specs/release-packs.md
EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()
# The first launcher that parses saves.save_format_version and saves.unnumbered_compatible_releases (launcher #290)
LAUNCHER_SAVE_FORMAT = "0.1.9"
# The first launcher that installs schema 4 (packs): docs/release.md "Content-addressed packs". The contract fixtures
# (tests/fixtures/launcher-packs/) use 0.1.0; a real pack release with a lower minimum breaks on older launchers.
LAUNCHER_PACKS = "0.2.0"


def launcher_packs_problems(minimum) -> list:
    """[] when min_launcher_version is at least LAUNCHER_PACKS, else the pack-mode refusal."""
    m = str(minimum or "")
    if VERSION_RE.fullmatch(m) and tuple(map(int, m.split("."))) >= tuple(map(int, LAUNCHER_PACKS.split("."))):
        return []
    return [f"pack mode needs catalog.min_launcher_version {LAUNCHER_PACKS} or later, not {minimum!r}: "
            "older launchers cannot install packs"]
LOADER_PAGE = "https://d2rloader.net/download.html"  # the launcher links here; schema 3 carries no installer pin

FORBIDDEN = re.compile("|".join(f"(?:{p})" for p in release_config.DEFAULT_FORBIDDEN), re.I)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def forbidden_regex(patterns=None):
    return re.compile("|".join(f"(?:{p})" for p in patterns), re.I) if patterns else FORBIDDEN


def forbidden_files(mod: Path, patterns=None) -> list:
    """Paths (relative, '/') in the folder that must not ship. `patterns`: regular expressions, default the built-in list."""
    rx = forbidden_regex(patterns)
    return [p.relative_to(mod).as_posix() for p in sorted(mod.rglob("*")) if p.is_file() and rx.search(p.relative_to(mod).as_posix())]


def file_list(mod: Path) -> list:
    return [{"path": p.relative_to(mod).as_posix(), "size": p.stat().st_size, "sha256": sha256(p)}
            for p in sorted(mod.rglob("*"), key=lambda q: q.relative_to(mod).as_posix()) if p.is_file()]


def empty_dirs(mod: Path) -> list:
    """Folders with nothing in them (for example d2rloader/patches): listed in the manifest, so the server builds the same 7z."""
    return sorted(p.relative_to(mod).as_posix() for p in mod.rglob("*") if p.is_dir() and not any(p.iterdir()))


def find_7z():
    """The 7-Zip command line: 7-Zip\\7z.exe under Program Files, else 7z / 7zz / 7za / 7zr on PATH. None when there is none."""
    for var in ("ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(var)
        exe = Path(base) / "7-Zip" / "7z.exe" if base else None
        if exe and exe.is_file():
            return str(exe)
    for name in SEVENZ_NAMES:
        found = shutil.which(name)
        if found:
            return found
    return None


def fix_mtimes(mod: Path) -> None:
    """Every file and folder of the staged copy gets STAMP as its mtime."""
    t = time.mktime(STAMP + (0, 0, -1))
    for p in [mod, *mod.rglob("*")]:
        os.utime(p, (t, t))
    if os.name != "nt":
        # 7-Zip on Linux stores each entry's Unix mode, so the umask (002 on some distributions) would change the
        # archive's bytes: files 0644 and folders 0755, the modes dl_ingest.py rebuilds the server's copy with
        for p in [mod, *mod.rglob("*")]:
            if not p.is_symlink():
                os.chmod(p, archive_mode(p))


def archive_mode(p: Path) -> int:
    return 0o755 if p.is_dir() else 0o644


def modes_as_archived(mod: Path) -> bool:
    """True when every entry already has the mode fix_mtimes gives it (always on Windows, where 7-Zip stores none),
    so the folder can be archived in place without changing its bytes."""
    if os.name == "nt":
        return True
    return all(p.is_symlink() or (p.stat().st_mode & 0o7777) == archive_mode(p) for p in [mod, *mod.rglob("*")])


def write_7z(mod: Path, out: Path, sevenzip=None, stamp=True) -> None:
    """Solid LZMA2 7z of the folder, its own name as the top folder (empty folders kept). Sets the folder's file times to
    STAMP unless `stamp` is False (a folder read in place is not written to; -mtm=off keeps times out of the archive
    either way). Raises RuntimeError when there is no 7-Zip or it fails; nothing is left behind then."""
    mod, out = Path(mod), Path(out)
    exe = sevenzip or find_7z()
    if not exe:
        raise RuntimeError(NO_7Z)
    if stamp:
        fix_mtimes(mod)
    out.unlink(missing_ok=True)  # `7z a` would add to an existing archive
    r = subprocess.run([exe, *SEVENZ_ARGS, str(out.resolve()), mod.name], cwd=mod.parent, capture_output=True, text=True,
                       errors="replace")
    if r.returncode != 0 or not out.is_file():
        out.unlink(missing_ok=True)
        raise RuntimeError(f"7-Zip failed ({r.returncode}): {(r.stdout + r.stderr).strip()[-600:]}")


def check_release_plugin(dll: Path, version=None, forbidden_strings=()) -> list:
    """Problems of a plugin DLL for a release: none of `forbidden_strings` inside it (a test harness must be compiled
    out), and, when `version` is given, that version text followed by a NUL byte (the plugin carries its own version)."""
    b = Path(dll).read_bytes()
    problems = []
    for s in forbidden_strings:
        if s.encode() in b:
            problems.append(f"{dll} contains {s!r} (a release build must compile the test harness out)")
    if version and version.encode() + b"\0" not in b:
        problems.append(f"{dll} does not carry the version {version}")
    return problems


def drop_game_copies(mod: Path, extract: Path, data_dir: str, keep=()) -> int:
    """Remove mod files that are byte copies of the game's own: same path under `extract` (`extract/data` when it has a
    data folder). `data_dir` is where those files sit inside the mod folder. -> number removed."""
    data = mod.joinpath(*data_dir.split("/"))
    base = extract / "data" if (extract / "data").is_dir() else extract
    if not base.is_dir() or not data.is_dir():
        return 0
    keep = {k.lower() for k in keep}
    n = 0
    for p in sorted(data.rglob("*")):
        rel = p.relative_to(data).as_posix()
        if not p.is_file() or rel.lower() in keep:
            continue
        twin = base.joinpath(*rel.split("/"))
        if twin.is_file() and twin.stat().st_size == p.stat().st_size and twin.read_bytes() == p.read_bytes():
            p.unlink()
            n += 1
    return n


def copy_problem(out: Path, tree: Path):
    """Why a copy of `tree` to `out` that follows links (copytree does) would never end, or None: `out` is inside a
    folder the copy reads, or a link leads back to a folder the copy is already in."""
    out, root = out.resolve(), tree.resolve()
    todo = [(root, (root,))]  # (a real folder the copy reads, the real folders it is inside on the way there)
    while todo:
        d, path = todo.pop()
        if out.is_relative_to(d):
            return f"--out {out} is inside {d}, which is copied from {root}: pick an output folder outside it"
        if not d.is_dir():
            continue
        with os.scandir(d) as it:
            for e in it:
                if not e.is_dir():
                    continue
                p = Path(e.path)
                if e.is_symlink() or e.is_junction():
                    t = p.resolve()
                    if any(c.is_relative_to(t) for c in path):
                        return f"{p} links back to {t}, so the copy of {root} would never end: remove the link"
                    p = t
                todo.append((p, (*path, p)))
    return None


def stage(mod_dir: Path, stage_dir: Path, plugin: Path = None, plugin_dir="d2rloader/plugins") -> Path:
    """Copy the finished mod folder to stage_dir (named like the mod folder), then the plugin DLL in. -> the staged folder."""
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    shutil.copytree(mod_dir, stage_dir)
    if plugin is not None:
        dest = stage_dir.joinpath(*plugin_dir.split("/"))
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(plugin, dest / plugin.name)
    return stage_dir


def archive_name(cfg: dict, version: str, complete=True) -> str:
    return f"{cfg['mod']['folder']}-{version}{'' if complete else '-incomplete'}.7z"


def released() -> str:
    """The packaging date, YYYY-MM-DD; SOURCE_DATE_EPOCH honoured."""
    epoch = os.environ.get("SOURCE_DATE_EPOCH")
    day = datetime.datetime.fromtimestamp(int(epoch), datetime.timezone.utc).date() if epoch else datetime.date.today()
    return day.isoformat()


def manifest(cfg: dict, version: str, files: list, archive_path: Path, complete: bool, dirs=(), plugin_version="", game_builds=()) -> dict:
    """The release manifest, schemaVersion 2. archive_path: the .7z. The downloader installs from the objects
    (docs/release.md), the 7z is the manual download. publish_release.py adds objectsBase and launcher; the server's
    ingest adds archive.path and replaces archive by the 7z it builds."""
    mod, game = cfg["mod"], cfg["game"]
    d2r = {"build": str(game["build"]), "version": game["version"]}
    if game.get("image_timestamp"):
        d2r["imageTimestamp"] = game["image_timestamp"]
    if len(game_builds) > 1:  # several exes: every accepted major.minor; `version` stays for older downloaders
        d2r["versions"] = list(dict.fromkeys(".".join(b["build"].split(".")[:2]) for b in game_builds))
    man = {
        "schemaVersion": SCHEMA,
        "name": mod["name"],
        "version": version,
        "released": released(),
        "complete": complete,  # false: an --incomplete build (no game data); not for players
        "d2r": d2r,
        "d2rloader": dict(cfg["d2rloader"]),
        "launch": dict(cfg["launch"]),
        "modFolder": mod["folder"],  # the paths below are relative to <D2R>/mods/<modFolder>/
        "saveFolder": mod["save_folder"],
        "preserve": list(cfg["package"]["preserve"]),
        "archive": {"format": "7z", "name": archive_path.name, "size": archive_path.stat().st_size,
                    "sha256": sha256(archive_path)},  # the manual download
        "emptyDirs": list(dirs),  # folders the 7z holds although no file is in them
        "fileCount": len(files),
        "totalSize": sum(f["size"] for f in files),
        "files": files,
    }
    if plugin_version:
        man["pluginVersion"] = plugin_version
    if cfg["downloader"].get("min_version"):
        man["launcherMin"] = cfg["downloader"]["min_version"]
    return man


# ------------------------------------------------------------------------------------- schema 3 (the Resurrected launcher)
def release_tag(version: str) -> str:
    return f"v{version}"


def asset_url(cfg: dict, version: str, name: str) -> str:
    """Where a GitHub release asset of this version is downloaded from."""
    return f"https://github.com/{cfg['repos']['github']}/releases/download/{release_tag(version)}/{name}"


def release_status(version: str) -> str:
    """alpha for an -alpha version, beta for any other pre-release (-beta, -rc1), release otherwise."""
    pre = version.partition("-")[2].lower()
    return "alpha" if "alpha" in pre else "beta" if pre else "release"


def game_build(cfg: dict, exe: Path, from_build_info=False) -> dict:
    """compatibility.game_builds entry from the real D2R.exe: its bytes identify the build, not the version label.
    from_build_info (several exes in one release): the label is the Version in the .build.info beside the exe."""
    major_minor = ".".join(str(cfg["game"]["version"]).split(".")[:2])
    label = f"{major_minor}.{cfg['game']['build']}"
    if from_build_info:
        from companions import build_info_version
        try:
            label = build_info_version((exe.parent / ".build.info").read_text("utf-8-sig")) or ""
        except OSError:
            label = ""
        if not re.fullmatch(r"\d+\.\d+\.\d+", label):
            raise ValueError(f"{exe}: no major.minor.build Version in {exe.parent / '.build.info'}, needed to label it")
    return {"build": label, "platform": "windows_x64", "executable": exe.name,
            "size": exe.stat().st_size, "sha256": sha256(exe)}


def loader_builds(cfg: dict) -> list:
    """compatibility.loader_builds from catalog.loader_files: each official loader file pinned by version and bytes."""
    out = []
    for e in cfg["catalog"]["loader_files"]:
        f = Path(e["path"])
        out.append({"version": e.get("version") or cfg["d2rloader"]["version"], "file": f.name,
                    "size": f.stat().st_size, "sha256": sha256(f)})
    return out


def setting(s: dict) -> dict:
    return {"file": s.get("file", ""), "key": s.get("key", ""), "value": s.get("value", "")}


def previous_defaults(earlier) -> dict:
    """{upper-cased path: [sha256, ...]} of every shipped_default in the earlier published manifests `earlier`: each
    one's own hash and the previous_default_sha256 it carries, so one earlier manifest brings the whole history."""
    out = {}
    for man in earlier:
        for f in man.get("files") or []:
            if f.get("ownership") != "shipped_default":
                continue
            known = out.setdefault(str(f["path"]).upper(), [])
            for h in [*(f.get("previous_default_sha256") or []), f["sha256"]]:
                if h not in known:
                    known.append(h)
    return out


def shipped_file(f: dict, previous: dict) -> dict:
    """A shipped_default files[] entry; previous_default_sha256 lists the earlier releases' other hashes (launcher #134)."""
    prev = [h for h in previous.get(f["path"].upper(), []) if h != f["sha256"]]
    return {**f, "ownership": "shipped_default", **({"previous_default_sha256": prev} if prev else {})}


def catalog_manifest(cfg: dict, version: str, files: list, archive_path: Path, dirs, game_builds: list, notes: str,
                     previous: dict = None, packs: list = None, pack_of: dict = None) -> dict:
    """The release manifest, schema 3 (the launcher's docs/specs/release-manifest.md). Files in package.preserve are
    shipped_default, every other file is managed. No loader installer pin: the launcher links to LOADER_PAGE.
    `previous`: previous_defaults() of the earlier published manifests, so the launcher tells an older release's
    untouched default from a player edit. With `packs` (build_packs) it is schema 4: `packs`, each file's `pack` index
    from `pack_of` {path: index}, and the complete archive only when `archive_path` is given."""
    mod, cat = cfg["mod"], cfg["catalog"]
    preserve = {p.upper() for p in cfg["package"]["preserve"]}
    previous = previous or {}
    breaking = bool(cat["save_breaking"])
    saves = {"folder": str(mod["save_folder"]).strip("/"), "save_breaking": breaking,
             "incompatibility_notice": (cat["incompatibility_notice"] or "") if breaking else None}
    if cat.get("save_format_version"):
        saves["save_format_version"] = int(cat["save_format_version"])
    if cat.get("unnumbered_compatible_versions"):
        if not isinstance(cat["unnumbered_compatible_versions"], list):
            raise ValueError("[catalog] unnumbered_compatible_versions must be a list of versions")
        saves["unnumbered_compatible_releases"] = [f"{cat['product_id']}-{v}" for v in cat["unnumbered_compatible_versions"]]
    if cat.get("loader_save_format"):
        saves["loader_save_format"] = setting(cat["loader_save_format"])
    in_pack = (lambda f: {**f, "pack": pack_of[f["path"]]}) if packs is not None else (lambda f: f)
    return {
        "schema_version": CATALOG_SCHEMA if packs is None else PACK_SCHEMA,
        "product_id": cat["product_id"],
        "release_id": f"{cat['product_id']}-{version}",
        "display_version": version,
        "release_date": released(),
        "status": release_status(version),
        "release_notes": notes,
        "min_launcher_version": cat["min_launcher_version"],
        "install_root": f"mods/{mod['folder']}",
        **({} if archive_path is None else {"archive": {
            "url": asset_url(cfg, version, archive_path.name), "format": "7z", "size": archive_path.stat().st_size,
            "sha256": sha256(archive_path), "file_count": len(files), "total_size": sum(f["size"] for f in files)}}),
        **({} if packs is None else {"packs": packs}),
        "files": [in_pack(shipped_file(f, previous) if f["path"].upper() in preserve else {**f, "ownership": "managed"})
                  for f in files],
        "empty_dirs": list(dirs),
        "compatibility": {
            "game_builds": game_builds,
            # launcher #313: a series accepts any loader patch, so no exact version or loader hash is pinned
            **({"loader_series": list(cat["loader_series"])} if cat["loader_series"] else {
                "loader_versions": list(cat["loader_versions"] or [cfg["d2rloader"]["version"]]),
                "loader_builds": loader_builds(cfg)}),
            "required_settings": [setting(s) for s in cat["required_settings"]],
        },
        "saves": saves,
        # Optional Patch Notes banner (launcher #179); absent = the launcher shows the product's hero art.
        **({"release_notes_header_image": cat["header_image"]} if cat.get("header_image") else {}),
    }


# ------------------------------------------------- schema 4: content-addressed packs (the launcher's docs/specs/release-packs.md)
PACK_HEADER = b"d2r-pack-content-v1\n"
MAX_ASSET = 2 << 30  # GitHub's per-asset limit: every archive in a schema-4 manifest is smaller


def content_id(files) -> str:
    """The pack's content identity: SHA-256 of the header and one `path TAB size TAB sha256 LF` line per member, sorted by
    the UTF-8 bytes of the path. Only paths, sizes and file hashes count: not times, archive bytes, group or release."""
    rows = sorted(files, key=lambda f: f["path"].encode("utf-8"))
    return hashlib.sha256(PACK_HEADER + b"".join(
        f"{f['path']}\t{int(f['size'])}\t{f['sha256'].lower()}\n".encode("utf-8") for f in rows)).hexdigest()


def pack_asset_name(cid: str) -> str:
    return f"pack-{cid}.7z"


def _pattern_matches(pattern: str, path: str) -> bool:
    """A pattern ending in '/' is a path prefix; anything else is an fnmatch glob (case-sensitive; `*` also crosses '/')."""
    return path.startswith(pattern) if pattern.endswith("/") else fnmatch.fnmatchcase(path, pattern)


def group_files(files: list, packs_cfg: dict) -> list:
    """[(pack name, members)] sorted by name. Each file joins the first [[packs.groups]] entry with a matching pattern, else
    packs.fallback, so it is in exactly one pack. A group over packs.budget uncompressed bytes is split in path order (the
    identity's sort) into name.1, name.2, ...: each part takes files while they fit (a part takes at least one file).
    Only uncompressed sizes decide, so a 7-Zip change never reshuffles membership."""
    by = {}
    for f in files:
        name = next((g["name"] for g in packs_cfg["groups"] if any(_pattern_matches(p, f["path"]) for p in g["paths"])),
                    packs_cfg["fallback"])
        by.setdefault(name, []).append(f)
    out = []
    for name, members in by.items():
        members = sorted(members, key=lambda f: f["path"].encode("utf-8"))
        parts, size = [[]], 0
        for f in members:
            if parts[-1] and size + f["size"] > packs_cfg["budget"]:
                parts.append([])
                size = 0
            parts[-1].append(f)
            size += f["size"]
        out += [(name, parts[0])] if len(parts) == 1 else [(f"{name}.{i}", p) for i, p in enumerate(parts, 1)]
    return sorted(out, key=lambda x: x[0])


def earlier_packs(earlier, install_root: str) -> dict:
    """{content_id: [pack archive objects]} of the earlier schema-4 manifests with the same install_root (a pack's top
    folder is the install_root's folder, so a pack never crosses an install_root change)."""
    out = {}
    for man in earlier:
        if man.get("schema_version") != PACK_SCHEMA or man.get("install_root") != install_root:
            continue
        for p in man.get("packs") or []:
            if isinstance(p, dict) and isinstance(p.get("archive"), dict) and isinstance(p.get("content_id"), str):
                known = out.setdefault(p["content_id"], [])
                if p["archive"] not in known:
                    known.append(p["archive"])
    return out


GITHUB_ASSET = re.compile(r"https://github\.com/([^/]+)/([^/]+)/releases/download/([^/]+)/([^/]+)")


def _release_by_tag(owner, repo, tag, opener, releases) -> dict:
    """GET /repos/<owner>/<repo>/releases/tags/<tag> once per tag (memo in `releases`); {"error": why} when GitHub
    says there is no such public release (404). Any other failure (rate limit, 5xx, no network) is a RuntimeError: only
    a definite answer may make the caller build a pack again. $GH_TOKEN or $GITHUB_TOKEN (read-only is enough) is sent
    as a bearer token when set: 5000 calls an hour instead of 60, and private repositories."""
    key = (owner, repo, tag)
    if key not in releases:
        import urllib.parse
        import urllib.request
        from github_release import USER_AGENT
        api = f"https://api.github.com/repos/{owner}/{repo}/releases/tags/{urllib.parse.quote(tag, safe='')}"
        import urllib.error
        headers = {"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"}
        token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
        # shortcut: without a token, 60 calls an hour per IP (one per referenced tag); set GH_TOKEN on the build job
        req = urllib.request.Request(api, headers=headers)
        if token:  # only to api.github.com, never logged; unredirected: urllib passes other headers on to any redirect
            req.add_unredirected_header("Authorization", f"Bearer {token}")
        try:
            with (opener or urllib.request.urlopen)(req, timeout=60) as r:
                releases[key] = json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise RuntimeError(f"{api}: HTTP {e.code} {e.reason}: cannot tell whether the earlier packs of {tag} "
                                   "are there; nothing is rebuilt on a guess (set GH_TOKEN for the rate limit, retry)")
            releases[key] = {"error": f"{api}: no public release {tag} (404)"}
        except (OSError, ValueError) as e:
            raise RuntimeError(f"{api}: {e}: cannot tell whether the earlier packs of {tag} are there; retry")
    return releases[key]


def asset_problem(url, size, sha, opener=None, full=True, releases=None) -> str:
    """Why the published asset at `url` is not `size` bytes with SHA-256 `sha` ("" when it is).

    A GitHub release asset is checked through the release API (one call per tag, memo in `releases`): the release is
    public and has an asset of that name in state "uploaded" with that size and digest "sha256:<sha>". Only an asset
    without a digest (older uploads) or on another host is downloaded and hashed in full, and only when `full`;
    otherwise its size (from the API, or the Content-Length) is enough, for a caller that has hashed it before. A
    download that fails with anything but HTTP 404 / 410 (5xx, timeout, no network) is a RuntimeError, as in the API."""
    if not isinstance(size, int) or not isinstance(sha, str) or url_problem(url):
        return f"{url!r}: no usable url / size / sha256"
    import urllib.error
    import urllib.parse
    import urllib.request
    from github_release import USER_AGENT
    m = GITHUB_ASSET.fullmatch(url)
    if m:
        rel = _release_by_tag(m[1], m[2], urllib.parse.unquote(m[3]), opener, {} if releases is None else releases)
        if "error" in rel:
            return rel["error"]
        if rel.get("draft") is not False:
            return f"{url}: release {m[3]} is not public"
        name = urllib.parse.unquote(m[4])
        a = next((a for a in rel.get("assets") or [] if isinstance(a, dict) and a.get("name") == name), None)
        if a is None or a.get("state") != "uploaded" or a.get("size") != size:
            return f"{url}: release {m[3]} has no uploaded asset {name} of {size} B"
        if a.get("digest"):
            return "" if a["digest"] == f"sha256:{sha}" else f"{url}: digest {a['digest']}, the manifest says sha256:{sha}"
        if not full:
            return ""
    h, n = hashlib.sha256(), 0
    try:
        with (opener or urllib.request.urlopen)(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}),
                                                timeout=120) as r:
            if not full and not m:
                got = (getattr(r, "headers", None) or {}).get("Content-Length")
                return "" if got == str(size) else f"{url}: Content-Length {got}, the manifest says {size} B"
            for chunk in iter(lambda: r.read(1 << 20), b""):
                n += len(chunk)
                h.update(chunk)
                if n > size:
                    return f"{url}: more than {size} B"
    except urllib.error.HTTPError as e:
        if e.code not in (404, 410):  # only a definite "not there" may make the caller build the pack again
            raise RuntimeError(f"{url}: HTTP {e.code} {e.reason}: cannot tell whether the asset is there; retry")
        return f"{url}: HTTP {e.code} {e.reason}"
    except (OSError, ValueError, http.client.HTTPException) as e:  # HTTPException: IncompleteRead mid-body and the like
        raise RuntimeError(f"{url}: {e}: cannot tell whether the asset is there; retry")
    if n != size or h.hexdigest() != sha:
        return f"{url}: {n} B with sha256 {h.hexdigest()}, the manifest says {size} B with {sha}"
    return ""


def write_pack(mod: Path, members: list, out: Path, sevenzip=None) -> None:
    """7z of exactly `members` (paths relative to the staged folder `mod`) under mod's name as the top folder, read
    straight from the staged tree through a list file: nothing is copied. Raises RuntimeError; nothing is left then."""
    mod, out = Path(mod), Path(out)
    exe = sevenzip or find_7z()
    if not exe:
        raise RuntimeError(NO_7Z)
    out.unlink(missing_ok=True)
    listing = out.with_name(out.name + ".list")
    listing.write_text("".join(f"{mod.name}/{f['path']}\n" for f in members), encoding="utf-8", newline="\n")
    try:
        r = subprocess.run([exe, *SEVENZ_ARGS, "-scsUTF-8", str(out.resolve()), f"@{listing.resolve()}"], cwd=mod.parent,
                           capture_output=True, text=True, errors="replace")
    finally:
        listing.unlink(missing_ok=True)
    if r.returncode != 0 or not out.is_file():
        out.unlink(missing_ok=True)
        raise RuntimeError(f"7-Zip failed ({r.returncode}): {(r.stdout + r.stderr).strip()[-600:]}")


def build_packs(cfg: dict, version: str, mod: Path, files: list, earlier, out: Path, sevenzip=None, dry_run=False,
                opener=None, log=print) -> tuple:
    """(packs for the manifest, {path: pack index}, report rows) for the staged folder `mod`.

    A pack whose content_id an earlier manifest (`earlier`, same install_root) already has reuses that pack's archive
    object verbatim once its asset still has that size and SHA-256 (asset_problem: the release API's digest, a full
    download only for an asset without one). Otherwise (new content, or no earlier asset verifies)
    pack-<content_id>.7z is built into `out` for this release's tag. A built pack at or over packs.max_archive_size
    is a RuntimeError: lower packs.budget. `dry_run`: nothing is built or downloaded; reuse is
    by content_id alone. Report rows: (name, content_id, files, unpacked bytes, 7z bytes or None, state)."""
    prior = earlier_packs(earlier, f"mods/{cfg['mod']['folder']}")
    limit = cfg["packs"]["max_archive_size"]
    packs, pack_of, rows, releases = [], {}, [], {}
    for i, (name, members) in enumerate(group_files(files, cfg["packs"])):
        cid, total = content_id(members), sum(f["size"] for f in members)
        archive, state = None, "new"
        for cand in prior.get(cid, []):
            why = "" if dry_run else asset_problem(cand.get("url"), cand.get("size"), cand.get("sha256"), opener,
                                                    releases=releases)
            if not why:
                archive, state = copy.deepcopy(cand), "reuse (not verified: dry run)" if dry_run else "reused"
                break
            log(f"warning: pack {name}: the earlier asset is not available ({why}); building it again for v{version}")
        if archive is None and not dry_run:
            path = out / pack_asset_name(cid)
            write_pack(mod, members, path, sevenzip)
            size = path.stat().st_size
            if size >= limit:
                path.unlink()
                raise RuntimeError(f"pack {name} is {size} B as 7z, not below packs.max_archive_size {limit}: lower "
                                   "packs.budget (the split never depends on the compressed size)")
            archive = {"url": asset_url(cfg, version, path.name), "format": "7z", "size": size, "sha256": sha256(path),
                       "file_count": len(members), "total_size": total}
        packs.append({"name": name, "content_id": cid, "archive": archive})
        pack_of.update((f["path"], i) for f in members)
        rows.append((name, cid, len(members), total, archive["size"] if archive else None, state))
    return packs, pack_of, rows


def pack_report(rows, other_uploads=0) -> str:
    """The pack table and the upload total: new packs plus `other_uploads` (the manifest, the complete archive, ...)."""
    lines = [f"{'pack':<28} {'content_id':<64} {'files':>7} {'unpacked B':>14} {'7z B':>14}  state"]
    lines += [f"{n:<28} {cid} {k:>7} {t:>14} {'-' if s is None else s:>14}  {st}" for n, cid, k, t, s, st in rows]
    new = [r for r in rows if r[5] == "new"]
    known = sum(r[4] or 0 for r in new)
    unbuilt = [r for r in new if r[4] is None]
    lines.append(f"{len(rows)} packs: {len(rows) - len(new)} reused, {len(new)} new; upload {known + other_uploads} B"
                 + (f" plus {len(unbuilt)} unbuilt new packs ({sum(r[3] for r in unbuilt)} B unpacked)" if unbuilt else ""))
    return "\n".join(lines)


def catalog_feed(cfg: dict, man: dict, man_bytes: bytes, manifest_url: str, current: dict = None) -> dict:
    """feed.json, schema 3: this product recommends this release; catalog.upcoming are listed without artifacts.

    `current`: the shared catalog feed as it is now (catalog.feed_url). Every other product keeps its entry and its
    place; this product's entry is replaced where it was (an upcoming product becomes available) or added at the end;
    catalog.upcoming adds the IDs the feed does not list yet. Without it the feed lists only this product and
    catalog.upcoming."""
    mine = {"product_id": man["product_id"], "availability": "available",
            "recommended": {"release_id": man["release_id"], "manifest_url": manifest_url, "manifest_size": len(man_bytes),
                            "manifest_sha256": hashlib.sha256(man_bytes).hexdigest()}}
    products = [copy.deepcopy(p) for p in (current or {}).get("products") or []]
    at = next((i for i, p in enumerate(products) if p.get("product_id") == mine["product_id"]), None)
    if at is None:
        products.insert(next((i for i, p in enumerate(products) if p.get("availability") == "upcoming"), len(products))
                        if current else 0, mine)
    else:
        products[at] = mine
    listed = {p.get("product_id") for p in products}
    products += [{"product_id": p, "availability": "upcoming"} for p in cfg["catalog"]["upcoming"] if p not in listed]
    return {"schema_version": CATALOG_SCHEMA, "products": products}


def shared_feed(cfg: dict) -> bool:
    """True when the products share one catalog feed (catalog.feed_url) instead of a feed.json on each release."""
    return bool(cfg["catalog"].get("feed_url"))


def read_feed(src, opener=None):
    """The shared catalog feed now: (feed dict, its bytes), or (None, None) when it does not exist yet (HTTP 404, or no
    such file). `src`: a local file or an https:// URL. Raises ValueError for a feed the launcher would refuse."""
    src = str(src)
    if src.startswith("https://"):
        import urllib.error
        import urllib.request
        from github_release import USER_AGENT
        try:
            with (opener or urllib.request.urlopen)(urllib.request.Request(src, headers={"User-Agent": USER_AGENT}),
                                                    timeout=60) as r:
                data = r.read(MAX_FEED + 1)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None, None
            raise ValueError(f"{src}: HTTP {e.code}")
        except OSError as e:
            raise ValueError(f"{src}: {e}")
    else:
        p = Path(src)
        if not p.is_file():
            return None, None
        data = p.read_bytes()
    if len(data) > MAX_FEED:
        raise ValueError(f"{src}: over the launcher's {MAX_FEED} B")
    try:
        feed = json.loads(data)
    except ValueError as e:
        raise ValueError(f"{src}: not JSON: {e}")
    bad = feed_problems(feed) if isinstance(feed, dict) else ["not a JSON object"]
    if bad:
        raise ValueError(f"{src}: the current feed is not valid: " + "; ".join(bad[:10]))
    return feed, data


def read_manifest(src, opener=None, size=None, sha=None) -> dict:
    """An earlier published release-manifest.json: a local file or an https:// URL. `size`/`sha` (a feed pointer's
    manifest_size/manifest_sha256) must match when given. Raises ValueError when it cannot be read or used."""
    src = str(src)
    if src.startswith("https://"):
        import urllib.request
        from github_release import USER_AGENT
        try:
            with (opener or urllib.request.urlopen)(urllib.request.Request(src, headers={"User-Agent": USER_AGENT}),
                                                    timeout=60) as r:
                data = r.read(MAX_MANIFEST + 1)
        except OSError as e:
            raise ValueError(f"{src}: {e}")
    else:
        try:
            data = Path(src).read_bytes()
        except OSError as e:
            raise ValueError(f"{src}: {e}")
    if len(data) > MAX_MANIFEST:
        raise ValueError(f"{src}: over the launcher's {MAX_MANIFEST} B")
    if (size is not None and len(data) != size) or (sha is not None and hashlib.sha256(data).hexdigest() != sha):
        raise ValueError(f"{src}: not the bytes the feed pins")
    try:
        man = json.loads(data)
    except ValueError as e:
        raise ValueError(f"{src}: not JSON: {e}")
    if not isinstance(man, dict) or not isinstance(man.get("files"), list):
        raise ValueError(f"{src}: not a release manifest")
    if man.get("schema_version") != PACK_SCHEMA and len(data) > MAX_SCHEMA3_MANIFEST:
        raise ValueError(f"{src}: over the launcher's {MAX_SCHEMA3_MANIFEST} B")
    return man


def recommended_manifest(feed: dict, product_id: str, opener=None):
    """The manifest the feed recommends for `product_id`, checked against its pointer; None when there is none."""
    for p in (feed or {}).get("products") or []:
        rec = p.get("recommended") if p.get("product_id") == product_id else None
        if rec:
            return read_manifest(rec["manifest_url"], opener, rec["manifest_size"], rec["manifest_sha256"])
    return None


def json_bytes(obj, compact=False) -> bytes:
    """compact: no indent (schema 4, so a ~30k-file product stays under 8 MiB, which launchers up to 0.1.9 read)."""
    text = json.dumps(obj, separators=(",", ":"), ensure_ascii=False) if compact else json.dumps(obj, indent=1, ensure_ascii=False)
    return (text + "\n").encode("utf-8")


def archive_entries(archive: Path, sevenzip=None):
    """The 7z's entries below its top folder: ({path: size} of the files, {path} of the folders, [entries outside it],
    the top folder's name). Raises RuntimeError when 7-Zip cannot list it."""
    exe = sevenzip or find_7z()
    if not exe:
        raise RuntimeError(NO_7Z)
    r = subprocess.run([exe, "l", "-slt", str(archive)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0 or "\n----------" not in r.stdout.replace("\r", ""):
        raise RuntimeError(f"7-Zip cannot list {archive} ({r.returncode}): {(r.stdout + r.stderr).strip()[-300:]}")
    files, folders, top, outside = {}, set(), None, []
    for block in r.stdout.replace("\r", "").split("\n----------", 1)[1].split("\n\n"):
        props = dict(ln.split(" = ", 1) for ln in block.splitlines() if " = " in ln)
        if "Path" not in props:
            continue
        path = props["Path"].replace("\\", "/")
        is_dir = props.get("Folder") == "+" or "D" in props.get("Attributes", "").split(" ")[0]
        head, _, rel = path.partition("/")
        top = top or head
        if head != top:
            outside.append(path)
        elif rel and is_dir:
            folders.add(rel)
        elif rel:
            files[rel] = int(props.get("Size") or 0)
    return files, folders, outside, top


# The launcher's rules (src-tauri/src/catalog/ and contract/inventory.rs), so nothing it would reject is written.
IDENT_RE = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
SHA_RE = re.compile(r"[0-9a-f]{64}")
VERSION_RE = re.compile(r"\d+\.\d+\.\d+")
SEMVER_RE = re.compile(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?")
DATE_RE = re.compile(r"\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])")
EXECUTABLE_KEYS = ("command", "cmd", "script", "execute", "shell", "hook", "argument")
RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
# The launcher's read limits (its docs/specs/release-packs.md): MAX_MANIFEST_SIZE for schema 4 (packs),
# MAX_SCHEMA3_MANIFEST_SIZE for schema 3; launchers up to 0.1.9 refuse any feed pointing at more than 8 MiB.
MAX_MANIFEST = 64 << 20
MAX_SCHEMA3_MANIFEST = 8 << 20
MAX_FEED = 1 << 20
OLD_LAUNCHER_WARNING = ("warning: the manifest is {} B, over 8 MiB: launchers 0.1.9 and older show a generic refresh or "
                        "offline error for every product until they self-update")
MANIFEST_KEYS = {"schema_version", "product_id", "release_id", "display_version", "release_date", "status", "release_notes",
                 "min_launcher_version", "install_root", "archive", "files", "empty_dirs", "compatibility", "saves"}
OPTIONAL_MANIFEST_KEYS = {"release_notes_header_image"}
HEADER_IMAGE_HOSTS = ("github.com", "objects.githubusercontent.com")  # the launcher's allowlist (#179), exact match


def header_image_problem(u) -> str:
    """Why the launcher would refuse `u` as release_notes_header_image ("" when it is fine)."""
    why = url_problem(u)
    if why:
        return why
    host = re.split(r"[/?#]", u[len("https://"):])[0].lower()
    return "" if host in HEADER_IMAGE_HOSTS else f"host {host} is not github.com or objects.githubusercontent.com"


def path_problem(p) -> str:
    """Why the launcher's RelativePath would refuse `p` ("" when it is fine)."""
    if not isinstance(p, str) or not p:
        return "empty"
    if "\\" in p or p.startswith("/") or ":" in p:
        return "backslash, absolute or drive path"
    for c in p.split("/"):
        if c in ("", ".", ".."):
            return "empty, . or .. component"
        if any(ch < " " or ch in '<>"|?*' for ch in c):
            return "forbidden character"
        if c[-1] in ". ":
            return "trailing dot or space"
        stem = c.split(".")[0].rstrip().upper()
        if stem in RESERVED or re.fullmatch(r"(COM|LPT)[0-9¹²³]", stem):
            return "Windows device name"
        if re.search(r"~\d", c):
            return "8.3 short-name alias"
    return ""


def url_problem(u) -> str:
    """Why the launcher's HTTPS check would refuse `u` ("" when it is fine)."""
    if not isinstance(u, str) or not u.startswith("https://"):
        return "not https://"
    rest = u[len("https://"):]
    m = re.search(r"[/?#]", rest)
    host, path = (rest[:m.start()], rest[m.start():]) if m else (rest, "")
    host = host.lower()
    if (not host or re.search(r"[@:\[\]]", host) or "." not in host or re.fullmatch(r"[\d.]+", host) or host == "localhost"
            or host.endswith(".localhost") or not re.fullmatch(r"[a-z0-9.-]+", host)):
        return "not a public DNS host name (no port, IP, user info or localhost)"
    if any(ch.isspace() or ord(ch) < 32 or 127 <= ord(ch) < 160 for ch in u):
        return "whitespace or control character"
    path = re.split(r"[?#]", path)[0]
    if "%2e" in path.lower() or any(s in (".", "..") for s in path.split("/")):
        return "dot segment in the path"
    return ""


def executable_keys(v, where="") -> list:
    if isinstance(v, dict):
        return [f"{where}{k}" for k in v if any(b in k.lower() for b in EXECUTABLE_KEYS)] + \
            [x for k, sub in v.items() for x in executable_keys(sub, f"{where}{k}.")]
    if isinstance(v, list):
        return [x for i, sub in enumerate(v) for x in executable_keys(sub, f"{where}[{i}].")]
    return []


def verification_problem(field, size, sha, allow_empty=False) -> str:
    """Sizes and hashes must be real: present, not zero (except an empty file with the empty hash), not all zeros."""
    if not isinstance(sha, str) or not SHA_RE.fullmatch(sha) or set(sha) == {"0"}:
        return f"{field}.sha256 {sha!r} is missing, not 64 lower-case hex digits or a placeholder"
    if not isinstance(size, int) or isinstance(size, bool) or size < 0:
        return f"{field}.size {size!r} is missing"
    if size == 0 and not allow_empty:
        return f"{field}.size is 0"
    if (size == 0) != (sha == EMPTY_SHA256):
        return f"{field}: size {size} with sha256 {sha[:12]}... is a placeholder (only an empty file has the empty hash)"
    return ""


def _setting_problems(where, s, shipped) -> list:
    if not isinstance(s, dict) or set(s) != {"file", "key", "value"}:
        return [f"{where}: must be {{file, key, value}}"]
    bad = []
    if path_problem(s["file"]) or str(s["file"]).upper() not in shipped:
        bad.append(f"{where}.file {s['file']!r} is not a shipped_default file of this release (package.preserve)")
    if not str(s["key"]).strip():
        bad.append(f"{where}.key is empty")
    if not isinstance(s["value"], str):
        bad.append(f"{where}.value must be text")
    return bad


def _inventory_problems(files, dirs, optional=()) -> tuple:
    """(problems, the shipped_default paths upper-cased) of files[] and empty_dirs. `optional`: more allowed file keys."""
    bad, shipped = [], set()
    if not files:
        bad.append("files is empty")
    for i, f in enumerate(files):
        where = f"files[{i}] {f.get('path')!r}"
        if set(f) - {"previous_default_sha256", *optional} != {"path", "size", "sha256", "ownership"}:
            bad.append(f"{where}: keys {sorted(f)}")
        if "previous_default_sha256" in f:
            prev = f["previous_default_sha256"]
            if f.get("ownership") != "shipped_default":
                bad.append(f"{where}: previous_default_sha256 is only for a shipped_default")
            elif not isinstance(prev, list) or not prev:
                bad.append(f"{where}: previous_default_sha256 must be a non-empty list")
            else:
                bad += [f"{where}.previous_default_sha256 {h!r} is not 64 lower-case hex digits or is a placeholder"
                        for h in prev if not isinstance(h, str) or not SHA_RE.fullmatch(h) or set(h) == {"0"}]
        if path_problem(f.get("path")):
            bad.append(f"{where}: {path_problem(f.get('path'))}")
        v = verification_problem(where, f.get("size"), f.get("sha256"), allow_empty=True)
        if v:
            bad.append(v)
        if f.get("ownership") not in ("managed", "shipped_default"):
            bad.append(f"{where}: ownership {f.get('ownership')!r} is not managed or shipped_default")
        elif f["ownership"] == "shipped_default":
            shipped.add(str(f.get("path")).upper())
    bad += [f"empty_dirs {d!r}: {path_problem(d)}" for d in dirs if path_problem(d)]
    folded = [str(f.get("path")).upper() for f in files] + [str(d).upper() for d in dirs]
    seen, dup = set(), set()
    for p in folded:
        (dup if p in seen else seen).add(p)
    bad += [f"duplicate path (ignoring case): {p}" for p in sorted(dup)]
    bad += [f"{p} lies under {p[:i]}, which is a file or an empty dir" for p in folded for i in range(len(p))
            if p[i] == "/" and p[:i] in seen]
    return bad, shipped


def _archive_listing_problems(entries, files, dirs, folder) -> list:
    in7z, folders, outside, top = entries
    bad = [f"7z entry outside the top folder: {p}" for p in outside]
    if top != folder:
        bad.append(f"the 7z's top folder is {top!r}, install_root names {folder!r}")
    want = {f.get("path"): f.get("size") for f in files}
    bad += [f"7z holds {p}, which files does not list" for p in sorted(set(in7z) - set(want))]
    bad += [f"files lists {p}, which the 7z does not hold" for p in sorted(set(want) - set(in7z))]
    bad += [f"{p}: {in7z[p]} B in the 7z, {want[p]} in files" for p in sorted(set(in7z) & set(want)) if in7z[p] != want[p]]
    parents = {q[:i] for q in [*in7z, *folders] for i in range(len(q)) if q[i] == "/"}
    empty = set(folders) - parents
    if empty != set(dirs):
        bad.append(f"the 7z's empty folders {sorted(empty)} are not empty_dirs {sorted(dirs)}")
    return bad


def feed_problems(feed) -> list:
    """Everything the launcher would refuse in a feed on its own, whatever product recommends what. [] = good."""
    return _feed_problems(feed, None, None)


def _feed_problems(feed, man, man_bytes) -> list:
    bad = []
    if set(feed) != {"schema_version", "products"} or feed.get("schema_version") != CATALOG_SCHEMA:
        bad.append(f"feed: must be {{schema_version: {CATALOG_SCHEMA}, products}}")
    if not isinstance(feed.get("products"), list) or not all(isinstance(p, dict) for p in feed["products"]):
        return bad + ["feed: products must be a list of objects"]
    ids = [p.get("product_id") for p in feed.get("products") or []]
    bad += [f"feed: product_id {i!r} is duplicated or not a machine ID" for i in ids
            if ids.count(i) > 1 or not IDENT_RE.fullmatch(str(i))]
    mine = None
    for p in feed.get("products") or []:
        if p.get("availability") == "upcoming":
            if set(p) != {"product_id", "availability"}:
                bad.append(f"feed: upcoming {p.get('product_id')!r} carries {sorted(p)}")
        elif p.get("availability") == "available" and set(p) == {"product_id", "availability", "recommended"}:
            r = p["recommended"]
            if set(r) != {"release_id", "manifest_url", "manifest_size", "manifest_sha256"}:
                bad.append(f"feed: recommended keys {sorted(r)}")
            if url_problem(r.get("manifest_url")):
                bad.append(f"feed: manifest_url {r.get('manifest_url')!r}: {url_problem(r.get('manifest_url'))}")
            v = verification_problem("feed manifest", r.get("manifest_size"), r.get("manifest_sha256"))
            if v:
                bad.append(v)
            if man is not None and p.get("product_id") == man.get("product_id"):
                mine = r
        else:
            bad.append(f"feed: product {p.get('product_id')!r} is neither upcoming nor available with a recommended release")
    if man is None:
        return bad
    if mine is None:
        bad.append(f"feed: does not recommend a release of {man.get('product_id')!r}")
    elif mine.get("release_id") != man.get("release_id"):
        bad.append(f"feed recommends {mine.get('release_id')!r}, the manifest is {man.get('release_id')!r}")
    elif man_bytes is not None and (mine.get("manifest_size"), mine.get("manifest_sha256")) != \
            (len(man_bytes), hashlib.sha256(man_bytes).hexdigest()):
        bad.append("feed: manifest_size / manifest_sha256 do not match the manifest bytes")
    return bad


def _pack_problems(man: dict, files: list) -> list:
    """The schema-4 pack rules (release-packs.md "Validation"); each problem starts with the launcher fixture's rule id."""
    if "packs" not in man:
        return ["packs-missing: a schema 4 manifest needs packs"]
    packs = man["packs"]
    if not isinstance(packs, list) or not packs:
        return ["packs-empty: packs must be a non-empty list"]
    bad, members = [], [[] for _ in packs]
    for i, f in enumerate(files):
        k = f.get("pack")
        if "pack" not in f:
            bad.append(f"pack-missing: files[{i}] {f.get('path')!r} has no pack")
        elif type(k) is not int or not 0 <= k < len(packs):
            bad.append(f"pack-unknown: files[{i}] {f.get('path')!r} names pack {k!r}, not an index into packs")
        else:
            members[k].append(f)
    names = [p.get("name") if isinstance(p, dict) else None for p in packs]
    for i, p in enumerate(packs):
        where = f"packs[{i}] {names[i]!r}"
        if not isinstance(p, dict) or set(p) != {"name", "content_id", "archive"} or not isinstance(p.get("archive"), dict):
            bad.append(f"pack-format: {where} must be {{name, content_id, archive}}")
            continue
        a, cid = p["archive"], p["content_id"]
        if not isinstance(p["name"], str) or not IDENT_RE.fullmatch(p["name"]):
            bad.append(f"pack-name-invalid: {where}: 1-64 of a-z 0-9 . _ - starting with a letter or digit")
        elif names.index(p["name"]) != i:
            bad.append(f"pack-name-duplicate: {where}")
        if not members[i]:
            bad.append(f"pack-empty: {where} has no member file")
            continue
        if not isinstance(cid, str) or not cid or set(cid) == {"0"}:
            bad.append(f"content-id-placeholder: {where}: content_id {cid!r}")
        elif cid != content_id(members[i]):  # a string compare: uppercase is a mismatch
            bad.append(f"content-id-mismatch: {where}: content_id is not the identity of its members")
        if set(a) != {"url", "format", "size", "sha256", "file_count", "total_size"} or a.get("format") != "7z":
            bad.append(f"pack-format: {where}.archive must be {{url, format: 7z, size, sha256, file_count, total_size}}")
        if url_problem(a.get("url")):
            bad.append(f"pack-url-not-https: {where}.archive.url {a.get('url')!r}: {url_problem(a.get('url'))}")
        elif "?" in a["url"] or "#" in a["url"] or not a["url"].endswith(f"/{pack_asset_name(cid)}"):
            bad.append(f"pack-asset-name: {where}.archive.url must end with /pack-<content_id>.7z (no query or fragment)")
        v = verification_problem(f"{where}.archive", a.get("size"), a.get("sha256"))
        if v:
            bad.append(f"pack-archive-placeholder: {v}")
        elif a["size"] >= MAX_ASSET:
            bad.append(f"pack-too-large: {where}.archive.size {a['size']} is not below 2 GiB")
        total = sum(f["size"] for f in members[i] if isinstance(f.get("size"), int))
        if a.get("file_count") != len(members[i]) or a.get("total_size") != total or total >= 1 << 64:
            bad.append(f"pack-totals: {where}.archive file_count / total_size are not {len(members[i])} / {total}")
    return bad


def catalog_problems(man: dict, feed: dict = None, man_bytes: bytes = None, archive: Path = None, feed_bytes: bytes = None,
                     sevenzip=None, packs_dir: Path = None) -> list:
    """Everything the launcher would refuse in this manifest, plus the feed and the 7z file itself when given: its size
    and sha256 against archive.size / archive.sha256, its top folder against install_root, its entries against files +
    empty_dirs. Schema 4 (packs): the pack rules, and with `packs_dir` each pack-<content_id>.7z found there gets the
    same byte and listing checks against exactly its members (no empty folders). [] = good."""
    bad = []
    add = bad.append
    schema = man.get("schema_version")
    keys, optional = MANIFEST_KEYS, OPTIONAL_MANIFEST_KEYS
    if schema == PACK_SCHEMA:  # the complete archive is optional, packs are required
        keys, optional = MANIFEST_KEYS - {"archive"} | {"packs"}, OPTIONAL_MANIFEST_KEYS | {"archive"}
    cap = MAX_MANIFEST if schema == PACK_SCHEMA else MAX_SCHEMA3_MANIFEST
    if man_bytes is not None and len(man_bytes) > cap:
        add(f"the manifest is {len(man_bytes)} B, over the launcher's {cap} B")
    if feed_bytes is not None and len(feed_bytes) > MAX_FEED:
        add(f"the feed is {len(feed_bytes)} B, over the launcher's {MAX_FEED} B")
    if not keys <= set(man) <= keys | optional:
        add(f"manifest keys: missing {sorted(keys - set(man))}, unknown {sorted(set(man) - keys - optional)}")
    if "release_notes_header_image" in man and header_image_problem(man["release_notes_header_image"]):
        add(f"release_notes_header_image: {header_image_problem(man['release_notes_header_image'])}")
    bad += [f"command, script, hook or argument key: {k}" for k in executable_keys(man) + executable_keys(feed or {})]
    if schema not in (CATALOG_SCHEMA, PACK_SCHEMA):
        add(f"schema_version {schema!r} is not {CATALOG_SCHEMA} (or {PACK_SCHEMA} with packs)")
    if schema == CATALOG_SCHEMA and ("packs" in man or any(isinstance(f, dict) and "pack" in f for f in man.get("files") or [])):
        add("schema-3-with-packs: packs / pack need schema_version 4")
    for k in ("product_id", "release_id"):
        if not IDENT_RE.fullmatch(str(man.get(k, ""))):
            add(f"{k} {man.get(k)!r} must be 1-64 of a-z 0-9 . _ - starting with a letter or digit")
    for k in ("display_version", "release_notes"):
        if not str(man.get(k) or "").strip():
            add(f"{k} is empty")
    if not DATE_RE.fullmatch(str(man.get("release_date", ""))):
        add(f"release_date {man.get('release_date')!r} is not YYYY-MM-DD")
    if man.get("status") not in ("alpha", "beta", "release"):
        add(f"status {man.get('status')!r} is not alpha, beta or release")
    if not VERSION_RE.fullmatch(str(man.get("min_launcher_version", ""))):
        add(f"min_launcher_version {man.get('min_launcher_version')!r} is not MAJOR.MINOR.PATCH")
    root = str(man.get("install_root", ""))
    if path_problem(root) or root.count("/") != 1 or root.split("/")[0].lower() != "mods":
        add(f"install_root {root!r} must be mods/<folder>")

    files, dirs = man.get("files") or [], man.get("empty_dirs") or []
    inv, shipped = _inventory_problems(files, dirs, ("pack",) if schema == PACK_SCHEMA else ())
    bad += inv
    if schema == PACK_SCHEMA:
        bad += _pack_problems(man, files)

    a = man.get("archive") or {}
    whole = []  # the complete archive's problems; a schema-4 pack-only release has none
    if set(a) != {"url", "format", "size", "sha256", "file_count", "total_size"}:
        whole.append(f"archive keys {sorted(a)}")
    if url_problem(a.get("url")):
        whole.append(f"archive.url {a.get('url')!r}: {url_problem(a.get('url'))}")
    if a.get("format") != "7z":
        whole.append(f"archive.format {a.get('format')!r} is not 7z")
    v = verification_problem("archive", a.get("size"), a.get("sha256"))
    if v:
        whole.append(v)
    elif schema == PACK_SCHEMA and a["size"] >= MAX_ASSET:
        whole.append(f"archive.size {a['size']} is not below 2 GiB")
    if a.get("file_count") != len(files):
        whole.append(f"archive.file_count {a.get('file_count')} but files has {len(files)}")
    total = sum(f["size"] for f in files if isinstance(f.get("size"), int))
    if a.get("total_size") != total or total >= 1 << 64:
        whole.append(f"archive.total_size {a.get('total_size')} but the files add up to {total}")
    if not (schema == PACK_SCHEMA and man.get("archive") is None):
        bad += whole

    c = man.get("compatibility") or {}
    if set(c) not in ({"game_builds", "loader_versions", "loader_builds", "required_settings"},
                      {"game_builds", "loader_series", "required_settings"}):
        add(f"compatibility keys {sorted(c)}")
    if "loader_series" in c:
        series = c["loader_series"]
        if not isinstance(series, list) or not series:
            add("compatibility.loader_series is empty")
        else:
            bad += [f"loader series {s!r} is not MAJOR.MINOR" for s in series
                    if not (isinstance(s, str) and release_config.SERIES_RE.fullmatch(s))]
            if len({str(s) for s in series}) != len(series):
                add("compatibility.loader_series lists a series twice")
    if not c.get("game_builds"):
        add("compatibility.game_builds is empty")
    for i, g in enumerate(c.get("game_builds") or []):
        where = f"compatibility.game_builds[{i}]"
        if set(g) != {"build", "platform", "executable", "size", "sha256"}:
            add(f"{where}: keys {sorted(g)}")
        if not str(g.get("build") or "").strip():
            add(f"{where}.build is empty")
        if g.get("platform") != "windows_x64":
            add(f"{where}.platform {g.get('platform')!r} is not windows_x64")
        if path_problem(g.get("executable")):
            add(f"{where}.executable {g.get('executable')!r}: {path_problem(g.get('executable'))}")
        v = verification_problem(where, g.get("size"), g.get("sha256"))
        if v:
            add(v)
    if "loader_series" not in c and not c.get("loader_versions"):
        add("compatibility.loader_versions is empty")
    bad += [f"loader version {v!r} is not MAJOR.MINOR.PATCH[-prerelease]" for v in c.get("loader_versions") or []
            if not SEMVER_RE.fullmatch(str(v))]
    versions, pinned = list(c.get("loader_versions") or []), set()
    for i, lb in enumerate(c.get("loader_builds") or []):
        where = f"compatibility.loader_builds[{i}]"
        if set(lb) != {"version", "file", "size", "sha256"}:
            add(f"{where}: keys {sorted(lb)}")
        if lb.get("version") not in versions:
            add(f"{where}.version {lb.get('version')!r} is not in compatibility.loader_versions")
        if path_problem(lb.get("file")):
            add(f"{where}.file {lb.get('file')!r}: {path_problem(lb.get('file'))}")
        key = (lb.get("version"), str(lb.get("file")).upper())
        if key in pinned:
            add(f"{where}.file {lb.get('file')!r} is pinned twice for {lb.get('version')!r}")
        pinned.add(key)
        v = verification_problem(where, lb.get("size"), lb.get("sha256"))
        if v:
            add(v)
    if pinned:
        bad += [f"loader version {v!r} has no pinned build in compatibility.loader_builds" for v in versions
                if v not in {p[0] for p in pinned}]
    for i, s in enumerate(c.get("required_settings") or []):
        bad += _setting_problems(f"compatibility.required_settings[{i}]", s, shipped)

    sv = man.get("saves") or {}
    if not {"folder", "save_breaking", "incompatibility_notice"} <= set(sv) <= \
            {"folder", "save_breaking", "incompatibility_notice", "save_format_version",
             "unnumbered_compatible_releases", "loader_save_format"}:
        add(f"saves keys {sorted(sv)}")
    fmt, same = sv.get("save_format_version"), sv.get("unnumbered_compatible_releases")
    if fmt is not None and (type(fmt) is not int or not 1 <= fmt <= 0xFFFFFFFF):
        add(f"saves.save_format_version {fmt!r} must be an integer from 1 to 4294967295")
    if same is not None and (fmt is None or not isinstance(same, list) or not same or
                             any(not isinstance(i, str) or not IDENT_RE.fullmatch(i) for i in same)):
        add("saves.unnumbered_compatible_releases must be release ids, and only with save_format_version")
    minimum = str(man.get("min_launcher_version", ""))
    if (fmt is not None or same is not None) and VERSION_RE.fullmatch(minimum) and (
            tuple(map(int, minimum.split("."))) < tuple(map(int, LAUNCHER_SAVE_FORMAT.split(".")))):
        add(f"saves.save_format_version needs min_launcher_version {LAUNCHER_SAVE_FORMAT} or later (older launchers reject it)")
    if path_problem(sv.get("folder")) or "/" in str(sv.get("folder")):
        add(f"saves.folder {sv.get('folder')!r} must be one folder name")
    notice = sv.get("incompatibility_notice")
    if not isinstance(sv.get("save_breaking"), bool) or sv.get("save_breaking") != (notice is not None) or \
            (notice is not None and not str(notice).strip()):
        add("saves.incompatibility_notice must be non-empty text exactly when save_breaking is true, else null")
    if sv.get("loader_save_format") is not None:
        bad += _setting_problems("saves.loader_save_format", sv["loader_save_format"], shipped)

    if archive is not None:
        archive = Path(archive)
        if not archive.is_file():
            add(f"no archive at {archive}")
        else:
            if archive.stat().st_size != a.get("size") or sha256(archive) != a.get("sha256"):
                add(f"{archive.name}: its size / sha256 are not archive.size / archive.sha256")
            try:
                bad += _archive_listing_problems(archive_entries(archive, sevenzip), files, dirs, root.partition("/")[2])
            except RuntimeError as e:
                add(str(e))
    if packs_dir is not None and schema == PACK_SCHEMA and isinstance(man.get("packs"), list):
        for i, p in enumerate(man["packs"]):
            path = Path(packs_dir) / pack_asset_name(str((p or {}).get("content_id")))
            if not isinstance(p, dict) or not isinstance(p.get("archive"), dict) or not path.is_file():
                continue
            if path.stat().st_size != p["archive"].get("size") or sha256(path) != p["archive"].get("sha256"):
                add(f"{path.name}: its size / sha256 are not packs[{i}].archive.size / sha256")
            members = [f for f in files if f.get("pack") == i]
            try:
                bad += [f"{path.name}: {x}" for x in
                        _archive_listing_problems(archive_entries(path, sevenzip), members, [], root.partition("/")[2])]
            except RuntimeError as e:
                add(str(e))
    if feed is not None:
        bad += _feed_problems(feed, man, man_bytes)
    return bad


def catalog_inputs(cfg: dict, version: str, game_exe=None, notes_file=None) -> tuple:
    """(game_builds, notes text, problems) for schema 3, checked before the long 7z run."""
    problems, builds, notes = [], [], ""
    cat = cfg["catalog"]
    if not IDENT_RE.fullmatch(str(cat["product_id"])):
        problems.append(f"catalog.product_id {cat['product_id']!r} must be 1-64 of a-z 0-9 . _ -")
    repo = str(cfg["repos"]["github"])
    if "your-name" in repo or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        problems.append(f"repos.github {repo!r} is not the GitHub repository the release goes to")
    exes = [Path(e) for e in (game_exe if isinstance(game_exe, (list, tuple)) else [game_exe]) if e]         or [Path(cat["game_exe"] or "-")]
    if not all(e.is_file() for e in exes):
        problems.append("schema 3 needs the real D2R.exe the release was tested with: --game-exe or catalog.game_exe")
    else:
        try:  # more than one exe: one release accepts several game builds, each labelled from its own folder
            builds = [game_build(cfg, e, len(exes) > 1) for e in exes]
        except ValueError as e:
            problems.append(str(e))
    if cat.get("header_image") and header_image_problem(cat["header_image"]):
        problems.append(f"catalog.header_image: {header_image_problem(cat['header_image'])}")
    loaders = cat["loader_files"]
    if not loaders and not cat["loader_series"]:  # a series pins no loader file (launcher #313)
        problems.append("schema 3 needs the official D2RLoader files to pin: catalog.loader_files")
    problems += [f"catalog.loader_files: no file at {e.get('path')!r}" for e in loaders
                 if not Path(str(e.get("path") or "-")).is_file()]
    if notes_file:
        notes = Path(notes_file).read_text("utf-8").strip()
    else:
        from github_release import changelog_section
        try:
            notes = changelog_section(Path(cfg["repos"]["changelog"]).read_text("utf-8"), version)
        except (OSError, SystemExit) as e:
            problems.append(f"no patch notes: --notes FILE, or a '### {version}' section in {cfg['repos']['changelog']} ({e})")
    if not notes and not problems:
        problems.append("the patch notes are empty")
    return builds, notes, problems


UNPACK_7Z = ("Unpack `{archive}` into `<D2R folder>\\mods\\` so that `<D2R folder>\\mods\\{folder}\\{folder}.mpq\\modinfo.json` "
             "exists\n   (Windows 11 opens .7z files; otherwise use 7-Zip, https://www.7-zip.org).")

NOTES = """# {name} {version}

{name} for Diablo II: Resurrected. TODO: one sentence about what this release is.

## Requirements

- Diablo II: Resurrected **build {build}** (D2R {d2rver}).
- D2RLoader **{loader}** ({loader_url}).

## Install

1. Install D2RLoader {loader} into your D2R folder (build {build}).
2. Run `{exe}` ({site}) and choose **Install** (or **Update**). The mod goes into
   `<D2R folder>\\mods\\{folder}`; nothing else is changed.
3. Make {folder} D2RLoader's default mod (once): in D2RLoader's settings, or with
   `default_mod = "{folder}"` in `<D2R folder>\\d2rloader\\config\\d2rloader.toml`. Then start `D2RLoader.exe`.

By hand (offline), into a D2R folder at build {build} that has D2RLoader {loader}:

1. {unpack}
2. Make {folder} the default mod, as in step 3 above.
3. Start `D2RLoader.exe`. Saves go to `Saved Games\\Diablo II Resurrected\\mods\\{folder}\\`.
   To update by hand, remove `mods\\{folder}\\{folder}.mpq\\data` before unpacking the new release, and keep
   `mods\\{folder}\\d2rloader\\config\\d2rloader.toml` if you edited it.

## Changes

- TODO

## Known issues

- TODO

## Checksums

See SHA256SUMS.
"""


def notes_cfg(cfg: dict, builds: list) -> dict:
    """cfg whose [game] names every accepted build (for the notes and README text) when the release lists several."""
    if len(builds) < 2:
        return cfg
    parts = [b["build"].rpartition(".") for b in builds]
    uniq = lambda xs: " or ".join(dict.fromkeys(xs))  # noqa: E731
    return {**cfg, "game": {**cfg["game"], "version": uniq(p[0] for p in parts), "build": uniq(p[2] for p in parts)}}


def release_notes(cfg: dict, version: str, archive_name_: str) -> str:
    mod = cfg["mod"]
    return NOTES.format(
        name=mod["name"], folder=mod["folder"], version=version, build=cfg["game"]["build"], d2rver=cfg["game"]["version"],
        loader=cfg["d2rloader"]["version"], loader_url=cfg["d2rloader"]["url"], exe=cfg["downloader"]["exe_name"],
        site=cfg["site"]["url"], unpack=UNPACK_7Z.format(archive=archive_name_, folder=mod["folder"]))


NEXUS_INSTALL = r"""{head}
{rule}

Requirements
- Diablo II: Resurrected {d2rver} (made for build {build}).
- {loader_line}

Install
1. Close the game.
2. Extract this archive into <D2R folder>\mods\ (for example
   C:\Program Files (x86)\Diablo II Resurrected\mods\). Afterwards this file is
   <D2R folder>\mods\{folder}\INSTALL.txt and <D2R folder>\mods\{folder}\{folder}.mpq\modinfo.json exists.
   If you see mods\{folder}\{folder}\, you extracted one folder too deep: move it up one level.
3. {start}

Update
- Delete <D2R folder>\mods\{folder}\{folder}.mpq\data, then extract the new version the same way.
  Keep mods\{folder}\d2rloader\config\d2rloader.toml if you changed it.

Uninstall
- Delete <D2R folder>\mods\{folder}\. Your characters stay in
  Saved Games\Diablo II Resurrected\mods\{folder}\.

Modded games are offline games: do not use the mod on Battle.net.
"""

LOADER_NEEDED = "D2RLoader {loader} ({loader_url}): this mod ships an engine plugin and does not run without it."
LOADER_OPTIONAL = "D2RLoader is not needed: this mod is data only."
START_LOADER = ("Start D2RLoader.exe in your D2R folder. The first time, click the gear on the character screen, set\n"
                "   Default Mod to {folder}, Apply, and start D2RLoader again (its first start builds a cache).")
START_PLAIN = ("Start the game with the arguments -mod {folder} -txt (Battle.net: Game Settings, Additional command\n"
               "   line arguments; Steam: Properties, Launch Options).")


def has_plugin(mod: Path, plugin_dir="d2rloader/plugins") -> bool:
    """True when the staged mod folder holds a plugin DLL, i.e. players need D2RLoader."""
    d = Path(mod).joinpath(*plugin_dir.split("/"))
    return d.is_dir() and any(p.suffix.lower() == ".dll" for p in d.iterdir())


def nexus_install_text(cfg: dict, version: str, plugin: bool) -> str:
    """INSTALL.txt of the Nexus archive (CRLF, for Notepad): requirements, install, update and uninstall steps. It does not
    mention the downloader: Nexus Mods does not allow executables that download updates (docs/distribution.md)."""
    mod, loader = cfg["mod"], cfg["d2rloader"]
    head = f"{mod['name']} {version} for Diablo II: Resurrected"
    text = NEXUS_INSTALL.format(
        head=head, rule="=" * len(head), d2rver=cfg["game"]["version"], build=cfg["game"]["build"], folder=mod["folder"],
        loader_line=(LOADER_NEEDED if plugin else LOADER_OPTIONAL).format(loader=release_config.loader_label(cfg),
                                                                          loader_url=loader["url"]),
        start=(START_LOADER if plugin else START_PLAIN).format(folder=mod["folder"]))
    return text.replace("\n", "\r\n")


def nexus_archive_name(cfg: dict, version: str) -> str:
    return f"{cfg['mod']['folder']}-{version}-nexus.7z"


def write_nexus_7z(mod: Path, out: Path, cfg: dict, version: str, plugin_dir="d2rloader/plugins", sevenzip=None) -> None:
    """The Nexus Mods archive: the staged mod folder as the top folder, plus <folder>/INSTALL.txt. The INSTALL.txt is
    removed from the stage again, so the manifest and the main 7z never see it."""
    readme = Path(mod) / "INSTALL.txt"
    readme.write_bytes(nexus_install_text(cfg, version, has_plugin(mod, plugin_dir)).encode("utf-8"))
    try:
        write_7z(mod, out, sevenzip)
    finally:
        readme.unlink(missing_ok=True)


def main(argv=None) -> int:
    cfg = release_config.early_config(argv)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    release_config.add_config_arg(ap)
    ap.add_argument("--mod-dir", type=Path, required=True, help="the finished mod folder (what goes into <D2R>/mods/<folder>)")
    ap.add_argument("--version", required=True, help="release version, e.g. 1.0.0 or 1.0.0-rc1")
    ap.add_argument("--plugin", type=Path, help="a release plugin DLL to copy into the mod folder (package.plugin_dir)")
    ap.add_argument("--plugin-version", default="", help="the plugin's own version: must be inside the DLL; goes in the manifest")
    ap.add_argument("--game-extract", type=Path, help="the game's own extracted files: byte copies are left out")
    ap.add_argument("--incomplete", action="store_true", help="a package without game data (CI): complete=false, not for players")
    ap.add_argument("--nexus", action="store_true", help="also write <Folder>-<version>-nexus.7z with INSTALL.txt (Nexus Mods)")
    ap.add_argument("--out", type=Path, help=f"output folder (default package.dist = {cfg['package']['dist']})")
    ap.add_argument("--game-exe", type=Path, action="append",
                    help="schema 3: the real D2R.exe the release was tested with (catalog.game_exe); repeat it to accept "
                         "several game builds (each labelled from the .build.info beside it)")
    ap.add_argument("--notes", type=Path, help="schema 3: the patch notes text (default: the version's changelog section)")
    ap.add_argument("--previous-manifest", action="append", default=[], metavar="SRC",
                    help="schema 3: an earlier published release-manifest.json (file or https:// URL), repeatable; its "
                         "shipped defaults' hashes go in previous_default_sha256, and in pack mode its packs are "
                         "reused (after their assets verify). The shared feed's recommended manifest for this product "
                         "is always read too")
    ap.add_argument("--feed-in", help="schema 3 with catalog.feed_url: the shared feed as it is now, a file or an https:// "
                                      "URL (default catalog.feed_url); this release is merged into it")
    ap.add_argument("--dry-run", action="store_true",
                    help="pack mode ([packs]): print the packs (content_id, files, sizes, reused or new) and the upload "
                         "size; builds, downloads and writes nothing")
    a = ap.parse_args(argv)

    version = a.version.lstrip("v")
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?", version):
        print(f"error: bad version {version!r} (expected 1.2.3 or 1.2.3-rc1)")
        return 1
    folder, pkg = cfg["mod"]["folder"], cfg["package"]
    sevenzip = find_7z()
    if not sevenzip:  # before the long part of the run
        print(f"error: {NO_7Z}")
        return 1
    if not a.mod_dir.is_dir() or not any(a.mod_dir.rglob("*")):
        print(f"error: {a.mod_dir} is not a mod folder with files in it")
        return 1
    if not any(a.mod_dir.glob("*.mpq/modinfo.json")) and not (a.mod_dir / "modinfo.json").is_file():
        print(f"warning: {a.mod_dir} has no <name>.mpq/modinfo.json; D2R will not load it as a mod")
    if a.plugin:
        if not a.plugin.is_file():
            print(f"error: no plugin at {a.plugin}")
            return 1
        problems = check_release_plugin(a.plugin, a.plugin_version or None, pkg["plugin_forbidden_strings"])
        if problems:
            print("\n".join(problems))
            return 1
    catalog = bool(cfg["catalog"]["product_id"]) and not a.incomplete  # an --incomplete build is never recommended
    packs_on = catalog and bool(cfg["packs"]["fallback"])  # schema 4: content-addressed packs
    if a.dry_run and not packs_on:
        print("error: --dry-run is for pack mode: set packs.fallback (and catalog.product_id; not with --incomplete)")
        return 1
    if packs_on and (old := launcher_packs_problems(cfg["catalog"]["min_launcher_version"])):
        print("error: " + old[0])
        return 1
    builds = []
    if catalog:
        builds, catalog_notes, problems = catalog_inputs(cfg, version, a.game_exe, a.notes)
        current = None
        if shared_feed(cfg):  # the shared feed now, before the long part of the run
            try:
                current, _ = read_feed(a.feed_in or cfg["catalog"]["feed_url"])
            except ValueError as e:
                problems.append(f"the shared feed: {e} (--feed-in FILE reads a saved copy)")
            if current is None and not problems:
                print(f"note: no shared feed at {a.feed_in or cfg['catalog']['feed_url']} yet: feed.json starts with this product")
        earlier = []
        try:  # earlier published manifests: what the launcher must not mistake for player edits (launcher #134)
            rec = recommended_manifest(current, cfg["catalog"]["product_id"])
            earlier = [*([rec] if rec else []), *(read_manifest(m) for m in a.previous_manifest)]
        except (ValueError, KeyError) as e:
            problems.append(f"an earlier release manifest: {e}")
        previous = previous_defaults(earlier)
        if problems:
            print("error: schema 3 (catalog):\n  " + "\n  ".join(problems))
            return 1
    elif cfg["catalog"]["product_id"]:
        print("note: --incomplete: no release-manifest.json or feed.json (schema 3) for the launcher")

    if packs_on and not a.dry_run and earlier_packs(earlier, f"mods/{folder}") and \
            not (os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")):
        print("warning: no GH_TOKEN or GITHUB_TOKEN: a private repository's earlier packs look absent and are built again")
    out = a.out or Path(pkg["dist"])
    if Path(a.mod_dir).resolve().is_relative_to((out / "stage").resolve()):
        print(f"error: {a.mod_dir} is inside {out / 'stage'}, which this run empties and removes: copy it elsewhere first")
        return 1
    problem = copy_problem(out, Path(a.mod_dir))  # the stage copy would copy itself without end
    if problem:
        print(f"error: {problem}")
        return 1
    out.mkdir(parents=True, exist_ok=True)
    whole = not packs_on or cfg["packs"]["complete_archive"]  # pack mode is pack-only unless the complete 7z is asked for
    # the mod folder is read in place when staging would change nothing and nothing writes to the tree (the Nexus 7z
    # adds a file; the complete 7z skips its mtimes then): a dry run, or a pack run of a folder named mod.folder
    reads_only = a.dry_run or (packs_on and not a.nexus and Path(a.mod_dir).name == folder)
    plain = reads_only and not a.plugin and not a.game_extract and \
        not any(p.is_symlink() or p.is_junction() for p in Path(a.mod_dir).rglob("*")) and \
        (a.dry_run or modes_as_archived(Path(a.mod_dir)))  # the copy follows links; a stage copy gets the archive's
    # file modes (Linux: 7-Zip stores them), so a folder with other modes is staged unless nothing is archived
    mod = Path(a.mod_dir) if plain else stage(a.mod_dir, out / "stage" / folder, a.plugin, pkg["plugin_dir"])
    if a.game_extract:
        dropped = drop_game_copies(mod, a.game_extract, pkg["data_dir"].format(folder=folder), pkg["keep_identical"])
        if dropped:
            print(f"left out {dropped} files that are byte copies of the game's own ({a.game_extract})")
    bad = forbidden_files(mod, pkg["forbidden"])
    if bad:
        print("refusing to package test or player files: " + ", ".join(bad[:20]))
        shutil.rmtree(out / "stage", ignore_errors=True)
        return 1

    complete = not a.incomplete
    if not a.dry_run:
        for old in [*out.glob(f"{folder}-*.7z"), *out.glob("pack-*.7z"),
                    *(out / n for n in (CATALOG_MANIFEST, FEED, DOWNLOADER_MANIFEST, "SHA256SUMS"))]:
            old.unlink(missing_ok=True)  # an earlier release must not sit next to this one
    seven_path = out / archive_name(cfg, version, complete)
    t7 = time.time()
    try:
        if whole and not a.dry_run:
            write_7z(mod, seven_path, sevenzip, stamp=not plain)
    except RuntimeError as e:
        print(f"error: {e}")
        shutil.rmtree(out / "stage", ignore_errors=True)
        return 1
    t7 = time.time() - t7
    files = file_list(mod)
    dirs = empty_dirs(mod)
    written, new_packs, packs, pack_of = [], [], None, None
    if packs_on:
        try:
            packs, pack_of, rows = build_packs(cfg, version, mod, files, earlier, out, sevenzip, a.dry_run)
        except RuntimeError as e:
            print(f"error: {e}")
            for p in [seven_path, *out.glob("pack-*.7z")]:
                p.unlink(missing_ok=True)
            shutil.rmtree(out / "stage", ignore_errors=True)
            return 1
        new_packs = [out / pack_asset_name(p["content_id"]) for p, r in zip(packs, rows) if r[5] == "new"]
        if a.dry_run:
            print(pack_report(rows))
            print(f"dry run: nothing was built, downloaded or written{' (the complete 7z is not counted)' if whole else ''}")
            shutil.rmtree(out / "stage", ignore_errors=True)
            return 0
    if catalog:  # every launcher rule, the 7z's own listing included, before anything else is written
        cman = catalog_manifest(cfg, version, files, seven_path if whole else None, dirs, builds, catalog_notes, previous,
                                packs, pack_of)
        cman_bytes = json_bytes(cman, compact=packs_on)
        cfeed = catalog_feed(cfg, cman, cman_bytes, asset_url(cfg, version, CATALOG_MANIFEST), current)
        problems = catalog_problems(cman, cfeed, cman_bytes, seven_path if whole else None, json_bytes(cfeed), sevenzip,
                                    out if packs_on else None)
        if problems:
            print("error: the launcher would refuse this release; nothing written:\n  " + "\n  ".join(problems[:40]))
            for p in [seven_path, *new_packs]:
                p.unlink(missing_ok=True)
            shutil.rmtree(out / "stage", ignore_errors=True)
            return 1
        if len(cman_bytes) > MAX_SCHEMA3_MANIFEST:  # only schema 4 gets here; allowed, the exit code stays 0
            print(OLD_LAUNCHER_WARNING.format(len(cman_bytes)))
        (out / CATALOG_MANIFEST).write_bytes(cman_bytes)
        (out / FEED).write_bytes(json_bytes(cfeed))
        written = [out / CATALOG_MANIFEST, out / FEED]
    sums = [seven_path] if whole else []
    if a.nexus:
        nexus_path = out / nexus_archive_name(cfg, version)
        try:
            write_nexus_7z(mod, nexus_path, notes_cfg(cfg, builds), version, pkg["plugin_dir"], sevenzip)
        except RuntimeError as e:
            print(f"error: {e}")
            shutil.rmtree(out / "stage", ignore_errors=True)
            return 1
        sums.append(nexus_path)
    man_path = out / DOWNLOADER_MANIFEST
    if whole:  # schema 2 needs the complete 7z; a pack-only release has none
        man_path.write_text(json.dumps(manifest(cfg, version, files, seven_path, complete, dirs, a.plugin_version, builds),
                                       indent=1) + "\n", encoding="utf-8", newline="\n")
    notes = out / f"RELEASE_NOTES-{version}.md"
    notes.write_text(release_notes(notes_cfg(cfg, builds), version, seven_path.name), encoding="utf-8", newline="\n")
    # with [catalog], SHA256SUMS covers exactly the GitHub release assets (github_release.py --assets uploads those);
    # a shared feed (catalog.feed_url) is not one of them: it lives on its own release and changes with every product
    bundles = [*([seven_path] if whole else []), *sorted(new_packs)]  # reused packs are assets of earlier releases
    assets = [*bundles, *written[:1]] if shared_feed(cfg) else [*bundles, *written]
    summed = assets if catalog else [*sums, man_path, notes]
    (out / "SHA256SUMS").write_text("".join(f"{sha256(p)}  {p.name}\n" for p in summed),
                                    encoding="utf-8", newline="\n")
    shutil.rmtree(out / "stage", ignore_errors=True)  # none when the mod folder was read in place
    if packs_on:
        print(pack_report(rows, sum(p.stat().st_size for p in assets if p not in new_packs)))
    print(f"{seven_path.name if whole else 'packs'}: {len(files)} files, {sum(f['size'] for f in files) / 1e6:.0f} MB unpacked"
          + (f", {seven_path.stat().st_size / 1e6:.0f} MB as 7z ({t7:.0f} s)" if whole else "") + "; "
          f"{', '.join(p.name for p in (*written, *([man_path] if whole else []), notes))}, SHA256SUMS"
          f"{', ' + sums[-1].name if a.nexus else ''} in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
