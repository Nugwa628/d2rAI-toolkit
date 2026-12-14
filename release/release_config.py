"""The one config file every release script reads (release.toml, see release.example.toml and docs/release.md).

Python 3.12+, standard library only (tomllib). Nothing about a mod is written into the scripts: its name, its folder, the
site URL, the upload target, the pinned D2RLoader, the files a player may edit and the files that must never ship all come
from here. A command-line option beats an environment variable, which beats the file, which beats the defaults below.

  python release/release_config.py [--config release.toml] get site.url          print one value (release.sh uses this)
  python release/release_config.py [--config release.toml] check                  load it and list what is still a placeholder
"""
import argparse
import copy
import re
import sys
import tomllib
from pathlib import Path

DEFAULT_CONFIG_NAME = "release.toml"
ENV_TARGET = "MODKIT_PUBLISH_TARGET"
ENV_SFTP = "MODKIT_SFTP"

# Files that never go into a release: the test harness, a player's saves and their sidecars, logs, dumps. Regular
# expressions, matched case-insensitively against the path inside the mod folder ('/' separators).
DEFAULT_FORBIDDEN = [
    r"(^|/)[^/]*testharness[^/]*$",
    r"(^|/)(imgui\.ini|debugsettings\.json|input-bindings\.toml)$",
    r"\.(d2s|d2i|d2x|d2rl|ctc|ctl|key|map|ma\d|log|dmp|pdb|orig)$",
]

DEFAULTS = {
    "mod": {
        "name": "My Mod",            # shown to players
        "folder": "MyMod",           # the folder under <D2R>/mods/ and the 7z's top folder
        "save_folder": "MyMod/",     # modinfo.json "savepath": characters live under Saved Games/.../mods/<this>
        "website": "https://example.com/your-name/your-mod",
    },
    "game": {
        "version": "3.3.0",          # D2R's version, shown in the notes
        "build": "93847",            # the D2R build the plugin needs
        "image_timestamp": "",       # optional: PE TimeDateStamp of D2RLoader.exe (the image plugins check), e.g. "0x6ab3782c"
    },
    "d2rloader": {                   # the pinned D2RLoader: informational for the downloader (it never downloads it)
        "version": "1.3.1-beta",
        "url": "https://d2rloader.net/",
        "size": 0,
        "sha256": "0" * 64,
        "signerThumbprint": "",
    },
    "launch": {"default_mod": "MyMod", "launch_arguments": ""},
    "package": {
        "dist": "dist",
        "plugin_dir": "d2rloader/plugins",          # --plugin DLL is copied here
        "plugin_forbidden_strings": ["testharness"],  # a release DLL must not contain these
        "preserve": ["d2rloader/config/d2rloader.toml"],  # the player's own files: written only when missing
        "forbidden": DEFAULT_FORBIDDEN,
        "data_dir": "{folder}.mpq/data",             # where --game-extract copies are looked for
        "keep_identical": [],                        # files --game-extract must not remove even when identical
    },
    "downloader": {
        "exe_name": "MyMod-Downloader.exe",
        "exe": "",                    # default path of the built exe for `publish --downloader` (release.sh)
        "min_version": "",            # optional: manifest "launcherMin", the oldest downloader that can install the release
    },
    "catalog": {                      # schema 3 for the Resurrected launcher (package_release.py); off while product_id is ""
        "product_id": "",             # stable machine ID, e.g. "mymod"; release_id is <product_id>-<version>
        "min_launcher_version": "0.1.0",
        "loader_series": [],          # supported D2RLoader MAJOR.MINOR series, e.g. ["1.4"]: any patch or prerelease;
                                      # replaces loader_versions and loader_files (launcher #313)
        "loader_versions": [],        # allowed D2RLoader versions; [] = [d2rloader.version]
        "loader_files": [],           # [{path, version}]: the official D2RLoader files to pin by sha256 (version = d2rloader.version)
        "required_settings": [],      # [{file, key, value}]; file must be in package.preserve (shipped_default)
        "loader_save_format": {},     # optional {file, key, value}, same rule
        "save_breaking": False,       # true: characters of the previous release may not load ...
        "incompatibility_notice": "",  # ... and this text says so (required exactly then)
        "save_format_version": 0,     # >= 1: the save format this release reads, raised with each save break; 0 = not emitted
        "unnumbered_compatible_versions": [],  # versions from before numbering whose saves this release reads (launcher #290)
        "upcoming": [],               # other product IDs feed.json lists as upcoming
        "header_image": "",           # optional Patch Notes banner: an https URL on github.com or objects.githubusercontent.com
        "game_exe": "",               # the real D2R.exe the release was tested with (--game-exe beats it)
        "feed_url": "",               # the shared catalog feed every product's releases update ("" = feed.json on this release)
        "feed_repo": "",              # with feed_url: the GitHub repository whose release holds the shared feed.json ...
        "feed_tag": "",               # ... and that release's tag
    },
    "packs": {                        # schema 4 for the launcher: content-addressed packs (package_release.py); off while fallback is ""
        "fallback": "",               # the group of every file no [[packs.groups]] pattern matches; setting it turns pack mode on
        "groups": [],                 # [{name, paths}] in order: a file joins the first group with a matching pattern
        "budget": 1 << 30,            # uncompressed bytes per pack: a bigger group is split, in path order, into name.1, name.2, ...
        "max_archive_size": 1 << 30,  # a built pack (and the complete archive) must stay below this; always below 2 GiB
        "complete_archive": False,    # also build the complete <folder>-<version>.7z (manual installs); default pack-only
    },
    "stage": {                        # release/stage.py: how the installed mod folder is laid out for the release
        "plugins": [],                # built plugin names (no .dll) copied into d2rloader/plugins/
        "plugin_build_dir": "plugin/build/Release",   # where those DLLs are built, relative to the project
        "companions": False,          # install generated/companions/ (release/companions.py fetch) with the mod
        "companions_manifest": "",    # "" = companions/manifest.json
        "item_type_check": True,      # run plugin-template/tools/item_type_ids.py on out/data's itemtypes.txt
        "notes": "",                  # player notes file shipped instead of the changelog section, {version} filled in
        "loader_from_game": False,    # pin --game's official D2RLoader.exe in the catalog (catalog.loader_files must not be set)
    },
    "site": {
        "url": "https://files.example.com/mymod/",   # what players' downloaders read (HTTPS, ends in '/')
        "target": "sftp://modrelease@<your-server>/mymod",  # where publish uploads (or dir:<path> for a local test)
        "identity": "",               # ssh private key for the sftp target
        "incoming": "../incoming",    # next to the site root, never served
        "channels": ["stable", "test"],
        "publish_channel": "test",
        "promote_channel": "stable",
    },
    "server": {                       # the download host (docs/release.md "The download host"); used by the examples
        "root": "/srv/mod-files",
        "site_dir": "mymod",
        "user": "modrelease",
    },
    "mirror": {                       # optional S3-compatible copy of the site (docs/release.md "CDN mirror")
        "enabled": False,
        "endpoint": "s3.example.com",
        "bucket": "my-mod-files",
        "prefix": "mymod",
        "rclone_remote": "mirror",
        "rclone_config": "/etc/mod-release/rclone.conf",
        "acl": "public-read",         # "" for providers without object ACLs
    },
    "repos": {                        # release pages
        "changelog": "CHANGELOG.md",
        "fragments": "changelog.d",   # release/stage.py folds the *.md files here into the changelog
        "github": "your-name/your-mod",
        "github_token_env": "MODKIT_GITHUB_TOKEN",
        "github_token_file": "~/.d2r-modkit/github_token",
        "forgejo_url": "https://forge.example.com",
        "forgejo": "your-name/your-mod",
        "forgejo_token_env": "MODKIT_FORGEJO_TOKEN",
        "forgejo_token_file": "~/.d2r-modkit/forgejo_token",
    },
}


class ConfigError(Exception):
    pass


def deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def defaults() -> dict:
    return copy.deepcopy(DEFAULTS)


def load(path=None, required=False) -> dict:
    """The defaults overlaid with the TOML file at `path` (default ./release.toml). A missing default file is fine unless
    `required`; a missing file that was asked for by name is always an error."""
    explicit = path is not None
    p = Path(path) if explicit else Path(DEFAULT_CONFIG_NAME)
    if not p.is_file():
        if explicit or required:
            raise ConfigError(f"no config file {p}: copy release/release.example.toml to {DEFAULT_CONFIG_NAME} and edit it")
        return defaults()
    try:
        data = tomllib.loads(p.read_text("utf-8"))
    except (tomllib.TOMLDecodeError, OSError) as e:
        raise ConfigError(f"{p}: {e}")
    cfg = deep_merge(DEFAULTS, data)
    validate(cfg, p)
    return cfg


def check_fragments(fragments, changelog, where="config"):
    """repos.fragments (or changelog.py's --fragments) must be a folder below the project and not the changelog's own."""
    frag = str(fragments).replace("\\", "/")
    parts = [x for x in frag.split("/") if x not in ("", ".")]
    if not parts or frag.startswith("/") or ".." in parts or ":" in frag:
        raise ConfigError(f"{where}: repos.fragments {frag!r} must be a folder below the project, like \"changelog.d\"")
    log_dir = [x for x in str(changelog).replace("\\", "/").split("/")[:-1] if x not in ("", ".")]
    if parts == log_dir:
        raise ConfigError(f"{where}: repos.fragments {frag!r} is the changelog's own folder: use a folder of its own")


PACK_NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,59}")  # the manifest allows 64; 4 left for a split's ".NNN"
MAX_GITHUB_ASSET = 2 << 30


def check_packs(cfg: dict, where="config"):
    """[packs]: pack mode needs [catalog], a fallback group, named groups with path patterns and sane size limits."""
    p = cfg["packs"]
    if not p["fallback"]:
        if p["groups"]:
            raise ConfigError(f"{where}: [[packs.groups]] needs packs.fallback, the group of every file no pattern matches")
        return
    if not cfg["catalog"]["product_id"]:
        raise ConfigError(f"{where}: packs.fallback (pack mode, schema 4) needs catalog.product_id")
    names = [g.get("name") if isinstance(g, dict) else None for g in p["groups"]]
    for n in [*names, p["fallback"]]:
        if not isinstance(n, str) or not PACK_NAME.fullmatch(n):
            raise ConfigError(f"{where}: pack group name {n!r} must be 1-60 of a-z 0-9 . _ - starting with a letter or digit")
    if len(set(names)) != len(names):
        raise ConfigError(f"{where}: [[packs.groups]] names must be unique: {names}")
    for n in [*names, p["fallback"]]:  # a group over packs.budget splits into <name>.1, <name>.2, ...
        base = re.fullmatch(r"(.+)\.\d+", n)
        if base and base[1] in {*names, p["fallback"]}:
            raise ConfigError(f"{where}: pack group name {n!r} can collide with the split parts of {base[1]!r}")
    for g in p["groups"]:
        if set(g) != {"name", "paths"} or not isinstance(g["paths"], list) or not g["paths"] or \
                not all(isinstance(x, str) and x and not x.startswith("/") and "\\" not in x for x in g["paths"]):
            raise ConfigError(f"{where}: [[packs.groups]] {g.get('name')!r} must be {{name, paths}} with a non-empty list of "
                              "relative '/' patterns")
    for k in ("budget", "max_archive_size"):
        if type(p[k]) is not int or p[k] <= 0:
            raise ConfigError(f"{where}: packs.{k} must be a positive number of bytes")
    if p["max_archive_size"] >= MAX_GITHUB_ASSET:
        raise ConfigError(f"{where}: packs.max_archive_size must stay below 2 GiB (GitHub's per-asset limit)")


def validate(cfg: dict, where="config"):
    mod = cfg["mod"]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", str(mod["folder"])):
        raise ConfigError(f"{where}: mod.folder {mod['folder']!r} must be one plain word (letters, digits, - _ .)")
    if not str(mod["name"]).strip():
        raise ConfigError(f"{where}: mod.name is empty")
    exe = str(cfg["downloader"]["exe_name"])
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*\.exe", exe):
        raise ConfigError(f"{where}: downloader.exe_name {exe!r} must be a plain file name ending in .exe")
    chans = cfg["site"]["channels"]
    if not chans or not all(re.fullmatch(r"[a-z0-9][a-z0-9_-]*", str(c)) for c in chans):
        raise ConfigError(f"{where}: site.channels must be lower-case names like [\"stable\", \"test\"]")
    for key in ("publish_channel", "promote_channel"):
        if cfg["site"][key] not in chans:
            raise ConfigError(f"{where}: site.{key} {cfg['site'][key]!r} is not in site.channels")
    inc = str(cfg["site"]["incoming"])
    if inc.startswith("/") or not inc:
        raise ConfigError(f"{where}: site.incoming must be a path relative to the site root, like \"../incoming\"")
    pid = str(cfg["catalog"]["product_id"])
    if pid and not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", pid):
        raise ConfigError(f"{where}: catalog.product_id {pid!r} must be 1-64 of a-z 0-9 . _ - (a machine ID, not a name)")
    cat = cfg["catalog"]
    if cat["feed_url"]:
        if not str(cat["feed_url"]).startswith("https://"):
            raise ConfigError(f"{where}: catalog.feed_url {cat['feed_url']!r} must be an https:// URL")
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", str(cat["feed_repo"])) or not str(cat["feed_tag"]).strip():
            raise ConfigError(f"{where}: catalog.feed_url needs catalog.feed_repo (owner/repo) and catalog.feed_tag: "
                              "the GitHub release that holds the shared feed.json")
        if str(cat["feed_repo"]).lower() == str(cfg["repos"]["github"]).lower():
            raise ConfigError(f"{where}: catalog.feed_repo {cat['feed_repo']!r} is repos.github: each product release is "
                              "made Latest, which would take Latest from that repository's own releases (for example a "
                              "launcher's self-update); keep the feed in another repository")
    elif cat["feed_repo"] or cat["feed_tag"]:
        raise ConfigError(f"{where}: catalog.feed_repo and catalog.feed_tag need catalog.feed_url (the launchers' feed URL)")
    check_loader_series(cfg, where)
    check_packs(cfg, where)
    check_fragments(cfg["repos"]["fragments"], cfg["repos"]["changelog"], where)
    for p in cfg["stage"]["plugins"]:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", str(p)) or str(p).lower().endswith(".dll"):
            raise ConfigError(f"{where}: stage.plugins entry {p!r} must be a plain plugin name without .dll")
    for pat in cfg["package"]["forbidden"]:
        try:
            re.compile(pat)
        except re.error as e:
            raise ConfigError(f"{where}: package.forbidden has a bad regular expression {pat!r}: {e}")


SERIES_RE = re.compile(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)")  # canonical MAJOR.MINOR: "1.4", not "1.04" or "1.4.0"


def check_loader_series(cfg: dict, where="config"):
    """catalog.loader_series: unique canonical MAJOR.MINOR, and none of the exact-version pins it replaces."""
    series = cfg["catalog"]["loader_series"]
    if series == []:
        return
    if not isinstance(series, list) or not all(isinstance(s, str) and SERIES_RE.fullmatch(s) for s in series):
        raise ConfigError(f"{where}: catalog.loader_series {series!r} must be a list of MAJOR.MINOR like [\"1.4\"]")
    if len(set(series)) != len(series):
        raise ConfigError(f"{where}: catalog.loader_series {series!r} lists a series twice")
    for key, on in (("catalog.loader_versions", cfg["catalog"]["loader_versions"]),
                    ("catalog.loader_files", cfg["catalog"]["loader_files"]),
                    ("stage.loader_from_game", cfg["stage"]["loader_from_game"])):
        if on:
            raise ConfigError(f"{where}: catalog.loader_series replaces {key}: remove it (any patch of the series is "
                              "accepted, so no exact version or loader hash is pinned)")


def loader_label(cfg: dict) -> str:
    """The D2RLoader a release needs, for player text: "1.4.x" per series, else [d2rloader] version."""
    series = cfg["catalog"]["loader_series"]
    return " or ".join(f"{s}.x" for s in series) if series else str(cfg["d2rloader"]["version"])


def get(cfg: dict, dotted: str, default=None):
    cur = cfg
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def placeholders(cfg: dict) -> list:
    """Settings that still hold the example's placeholder text (so a release would carry or hit made-up values)."""
    found = []

    def walk(prefix, node):
        for k, v in node.items():
            if isinstance(v, dict):
                walk(f"{prefix}{k}.", v)
            elif isinstance(v, str) and ("<your-" in v or "example.com" in v or v == "0" * 64):
                found.append(f"{prefix}{k} = {v!r}")
            elif isinstance(v, list):
                for item in v:
                    if isinstance(item, str) and ("<your-" in item or "example.com" in item):
                        found.append(f"{prefix}{k} has {item!r}")

    walk("", cfg)
    return found


def add_config_arg(ap: argparse.ArgumentParser):
    ap.add_argument("--config", help=f"the release config (default ./{DEFAULT_CONFIG_NAME}; see release/release.example.toml)")


def early_config(argv=None, required=False) -> dict:
    """Read only --config from argv (before the real parser is built, since its choices come from the config)."""
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--config")
    known, _ = pre.parse_known_args(argv)
    return load(known.config, required=required)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_config_arg(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("get", help="print one setting, e.g. site.url (lists are printed one item per line)")
    g.add_argument("key")
    sub.add_parser("check", help="load the config and list the settings that are still placeholders")
    a = ap.parse_args(argv)
    try:
        cfg = load(a.config)
    except ConfigError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if a.cmd == "get":
        value = get(cfg, a.key)
        if value is None:
            print(f"error: no setting {a.key}", file=sys.stderr)
            return 1
        if isinstance(value, bool):
            print("true" if value else "false")
        elif isinstance(value, list):
            print("\n".join(str(v) for v in value))
        else:
            print(value)
        return 0
    left = placeholders(cfg)
    for line in left:
        print("placeholder: " + line)
    print(f"{len(left)} placeholders left" if left else "no placeholders left")
    return 0


if __name__ == "__main__":
    sys.exit(main())
