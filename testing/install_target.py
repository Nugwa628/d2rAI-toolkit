"""The gate of a mod's install script: what --game is to the testing config, and where its backups go.

    python testing/install_target.py --game DIR [--backup-dir DIR] [--config FILE]

Reads only; writes nothing. Prints `slot=<N>` (empty: a manual development install, not a test slot),
`config=<file>` and `backup=<folder>`, or `refused: <why>` and exits 2. The slot comes from the testing config
(--config, MODKIT_TESTING_CONFIG, ./modkit-testing.toml), never from the folder's name, so a slot may live anywhere.
Refused, before the install script writes anything:
- a config that does not load: it alone says which folders are slots (the toolkit refuses junctioned or shared slots)
- the config's install_dir (slot 1, the source game), also when --game reaches it through a junction
- a slot that MODKIT_RUN has not locked, or that still runs a game (release_install.check_slot)
- a folder holding a slot's loader copy (D2RLoader-s<N>.exe) that the config does not name: a slot of another config
- a backup folder inside --game (it would load with the game, or move again as a stray)
The backup folder is --backup-dir, else MODKIT_BACKUPS, else <config folder>/backups, else ~/.d2r-modkit/backups;
strays go to <it>/stray-plugins-<date>/<game folder name>.
"""
from __future__ import annotations

import argparse
import datetime
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import release_install  # noqa: E402
import testing_config as tc  # noqa: E402


class Refused(Exception):
    pass


def _key(p: str) -> str:
    return os.path.normcase(os.path.realpath(p))


def _within(path: str, folder: str) -> bool:
    p, f = _key(path), _key(folder)
    return p == f or p.startswith(f.rstrip("\\/") + os.sep)


def resolve(game: str, backup_dir: str = "", config: str | None = None, env: dict | None = None,
            cwd: str | None = None, today: datetime.date | None = None) -> tuple[int | None, str]:
    env = os.environ if env is None else env
    game = os.path.abspath(game)
    path = tc.find_config_path(config, env, cwd)
    cfg = None
    if path:
        try:
            cfg = tc.load(path, env=env, cwd=cwd)
        except tc.ConfigError as e:
            raise Refused(f"the testing config {path} does not load ({e}): fix it before installing") from None
    slot = None
    if cfg:
        try:
            source = cfg.install_dir
        except tc.ConfigError as e:  # without it the source game cannot be told apart from a manual install
            raise Refused(f"the testing config {path}: {e}") from None
        if _within(game, source) or _within(source, game):
            raise Refused(f"{game} is the source game (install_dir of {path}): it is never written")
        slot = cfg.slot_of_dir(game)
        for n in range(2, cfg.slot_count + 1):  # a slot named through a junction, or its junction's target
            if slot is None:
                try:
                    slot = n if _key(cfg.slot_dir(n)) == _key(game) else None
                except tc.ConfigError:
                    continue
        if slot is not None:
            try:
                release_install.check_slot(cfg, slot, env=env)
            except (release_install.ReleaseError, tc.ConfigError) as e:
                raise Refused(f"{game} is test slot {slot}: {e}") from None
    if slot is None and any(Path(game).glob("D2RLoader-s*.exe")):
        raise Refused(f"{game} holds a slot's loader copy (D2RLoader-s<N>.exe) but no testing config names it as a slot: "
                      "set MODKIT_TESTING_CONFIG to the config that owns it")
    base = backup_dir or env.get("MODKIT_BACKUPS") or (
        os.path.join(os.path.dirname(os.path.abspath(path)), "backups") if path else
        os.path.join(os.path.expanduser("~"), ".d2r-modkit", "backups"))
    backup = os.path.join(os.path.abspath(base), f"stray-plugins-{(today or datetime.date.today()):%Y-%m-%d}",
                          os.path.basename(game.rstrip("\\/")))
    if _within(backup, game):
        raise Refused(f"backup folder {backup} is inside {game}: pick one outside it (--backup-dir or MODKIT_BACKUPS)")
    return slot, backup


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--game", required=True)
    ap.add_argument("--backup-dir", default="")
    ap.add_argument("--config")
    a = ap.parse_args(argv)
    try:
        slot, backup = resolve(a.game, a.backup_dir, a.config)
    except Refused as e:
        print(f"refused: {e}")
        return 2
    print(f"slot={slot or ''}")
    print(f"config={tc.find_config_path(a.config) or ''}")
    print(f"backup={backup}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
