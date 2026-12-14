"""Optional helper for the game check of an authored monster (docs/testing.md, Check a monster's modes): a crop of every
mode, in HD and in Legacy, that a reviewer reads without the game. The agent drives the check and reads every crop;
this only catches each mode's first frame and writes the files.

    python testing/monster_check.py --slot N --monster <monster.json> --work <run folder> [--modes NU,WL,A1,A2,GH,DT,DD]
        [--seconds 45] [--spawn "cheat monster <name> @ {x},{y}"] [--offset 6,-6] [--goto 3,4] [--alt] [--box 640x600] [--no-legacy]

Needs: MODKIT_RUN set, the slot locked by it, the game running with the test character in a game (docs/testing.md,
the d2r-in-game-testing skill). For each graphics mode (HD, then Legacy after the `g` toggle, pressed back at the end):

1. spawn the unit (`cheat monster <monster.json name> @ {x},{y}` unless --spawn; {x},{y} = the player's subtile plus
   --offset, default 6,-6: to the player's right on screen, where it does not hide behind the player), after `debug_mode` and `god 1` (bare on loader
   1.4.0, knowledge/cheat-commands.md) so the character survives; the new unit nearest the player is the one watched (unit_probe, read-only);
2. watch its mode (monmode: NU, WL, A1, A2, GH, DT, DD ...). The first time it is in a wanted mode, take a screenshot
   and save the window and a crop around the unit's feet; after half the time the nearest living monster is
   shift-clicked for GH, and from 60% of the time `cheat killmonster` (every 2 s: it kills any nearby monster) gives DT and DD;
3. write <work>/game/<hd|legacy>/<MODE>.png (crop) and <MODE>_full.png (the whole window).

Then <work>/game/check.json: per graphics mode the captured and missing modes with each crop's sha256, and the lines of
the slot's blz-log.txt that name the unit's folder (a missing file shows there). `author manifest` lists the crops.

The check advises: missing modes are listed, nothing fails the call but a refused slot or no spawned unit. Hazards
(docs/testing.md, Practical hazards): `cheat mongod 1` kills spawned monsters on 95032; an empty skill slot in the
unit's AI makes it spawn dying (mode 0); summons pile up, so kill between passes; open ground in daylight reads best (in town a monster idles).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

MODES = ("NU", "WL", "A1", "A2", "BL", "SC", "S1", "S2", "S3", "S4", "GH", "KB", "RN", "SQ", "DT", "DD")


def wanted_modes(modes: dict) -> list:
    """Every mode monster.json lists, in the order the check meets them (unknown codes last, as written)."""
    up = [m.upper() for m in modes]
    return [m for m in MODES if m in up] + [m for m in up if m not in MODES]


def crop_box(fx, fy, size, box):
    """Pixel box (l, t, r, b) around a unit whose feet aim at window fractions (fx, fy): the feet 70% down the box (the
    aim is off by tens of pixels with the camera and in Legacy), clamped to the window."""
    W, H = size
    bw, bh = box
    x, y = int(fx * W), int(fy * H) + 20            # unit_probe.aim aims 20 px above the feet
    l, t = x - bw // 2, y - int(bh * 0.7)
    l, t = max(0, min(l, W - bw)), max(0, min(t, H - bh))
    return l, t, min(W, l + bw), min(H, t + bh)


def crop(img, box):
    """A game_ctl.Image cut to box."""
    from game_ctl import Image
    l, t, r, b = box
    rows = [img.rgb[(y * img.width + l) * 3:(y * img.width + r) * 3] for y in range(t, b)]
    return Image(r - l, b - t, b"".join(rows))


def pick_unit(before: dict, after: dict, me):
    """The new unit nearest the player: id of `after` not in `before` (unit_probe.modes rows: row, mode, x, y)."""
    new = [(max(abs(v[2] - me[0]), abs(v[3] - me[1])), uid) for uid, v in after.items() if uid not in before]
    return min(new)[1] if new else None


def log_lines(slot_dir, needle, limit=40):
    """Lines of the slot's blz-log.txt (any under the slot folder, newest first) that name `needle`."""
    logs = sorted(Path(slot_dir).rglob("blz-log.txt"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not logs:
        return []
    text = logs[0].read_text(encoding="utf-8", errors="replace").splitlines()
    return [l for l in text if needle.lower() in l.lower()][-limit:]


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class Pass:
    """One graphics mode's capture; `game` and `probe` are game_ctl.Game and unit_probe.UnitProbe (or fakes)."""

    def __init__(self, game, probe, out, wanted, spawn, seconds, box, clock=time.monotonic, sleep=time.sleep, log=print,
                 offset=(6, -6)):
        self.g, self.p, self.out, self.wanted, self.offset = game, probe, Path(out), list(wanted), offset
        self.spawn, self.seconds, self.box = spawn, seconds, box
        self.clock, self.sleep, self.log = clock, sleep, log

    def me(self):
        from unit_probe import PLAYER
        return next(((v[2], v[3]) for v in self.p.modes(PLAYER).values() if v[2] or v[3]), None)

    def run(self) -> dict:
        from unit_probe import MODE_NAMES, MONSTER, MONSTER_GONE, aim
        self.out.mkdir(parents=True, exist_ok=True)
        before, me = self.p.modes(MONSTER), self.me()
        line = self.spawn.format(x=me[0] + self.offset[0], y=me[1] + self.offset[1]) if me else self.spawn
        if not self.g.console(line):
            raise SystemExit("the console did not take %r" % line)
        uid, t0 = None, self.clock()
        while uid is None and self.clock() - t0 < 5:
            me = self.me()
            uid = pick_unit(before, self.p.modes(MONSTER), me) if me else None
            self.sleep(0.05)
        if uid is None:
            raise SystemExit("no new monster after %r" % line)
        got, t0, next_kill, next_hit = {}, self.clock(), 0.0, 0.0
        while self.clock() - t0 < self.seconds and len(got) < len(self.wanted):
            el = self.clock() - t0
            me, units = self.me(), self.p.modes(MONSTER)
            u = units.get(uid)
            if u is None or me is None:
                self.sleep(0.05)
                continue
            name = MODE_NAMES.get(u[1], str(u[1]))
            if name in self.wanted and name not in got:
                fx, fy = aim(me, (u[2], u[3]))
                img = self.g.screenshot()
                full = self.out / ("%s_full.png" % name)
                img.save(str(full))
                c = self.out / ("%s.png" % name)
                crop(img, crop_box(fx, fy, (img.width, img.height), self.box)).save(str(c))
                got[name] = {"crop": c.name, "full": full.name, "t": round(el, 2), "sha256": sha(c),
                             "player": me, "unit": (u[2], u[3])}
                self.log("  %s at %.1f s" % (name, el))
            alive = u[1] not in MONSTER_GONE
            if alive and el > self.seconds * 0.4 and "GH" in self.wanted and "GH" not in got and el >= next_hit:
                self.g.click(*aim(me, (u[2], u[3])), "left", mods=("shift",))
                next_hit = el + 0.8
            if alive and el > self.seconds * 0.6 and el >= next_kill:   # it kills *a* nearby monster: again until ours dies
                self.g.console("cheat killmonster")
                next_kill = el + 2.0
            self.sleep(0.03)
        return {"captured": got, "missing": [m for m in self.wanted if m not in got]}


def main(argv=None) -> int:
    import game_ctl
    import testing_config as tc
    from unit_probe import UnitProbe
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--slot", type=int, default=tc.env_slot())
    ap.add_argument("--monster", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--modes", default=None, help="default: the modes monster.json lists, in the order of MODES")
    ap.add_argument("--seconds", type=float, default=45.0)
    ap.add_argument("--spawn", default=None)
    ap.add_argument("--offset", default="6,-6", help="spawn point from the player, subtiles")
    ap.add_argument("--goto", default=None, help="level(s) to go to before each pass (bare `goto`; HD,Legacy): in town a "
                    "monster idles, and a fresh level has no loot labels from the last pass's kills")
    ap.add_argument("--alt", action="store_true", help="press left Alt once first: it toggles the ground item labels "
                    "(a loot filter can leave them on, covering a death pose); the toggle persists, so check a shot")
    ap.add_argument("--box", default="640x600")
    ap.add_argument("--no-legacy", action="store_true")
    a = ap.parse_args(argv)
    m = json.loads(Path(a.monster).read_text(encoding="utf-8"))
    wanted = a.modes.split(",") if a.modes else wanted_modes(m["modes"])
    spawn = a.spawn or "cheat monster %s @ {x},{y}" % m["name"]
    off = tuple(int(v) for v in a.offset.split(","))
    box = tuple(int(v) for v in a.box.split("x"))
    cfg = tc.load()
    import game_slots
    why = game_slots.holds_lock(cfg, a.slot, os.environ.get("MODKIT_RUN"))
    if why:                                           # before any console line: never drive another lane's game
        raise SystemExit("monster_check: " + why)
    g = game_ctl.Game(cfg, a.slot)
    out = Path(a.work) / "game"
    rep = {"unit": m.get("unit"), "name": m["name"], "spawn": spawn, "slot": a.slot, "modes": wanted}
    levels = a.goto.split(",") if a.goto else []

    def go(i):
        if levels:
            g.console("goto %s" % levels[min(i, len(levels) - 1)])
            time.sleep(4)                             # the level loads

    for line in ("debug_mode", "god 1"):
        g.console(line)
    if a.alt:
        g.key("alt")
    go(0)
    with UnitProbe.for_slot(cfg, a.slot) as probe:
        print("HD:")
        rep["hd"] = Pass(g, probe, out / "hd", wanted, spawn, a.seconds, box, offset=off).run()
        if not a.no_legacy:
            g.console("cheat killmonster")
            g.key("g")
            go(1)
            time.sleep(1.5)
            try:
                print("Legacy:")
                rep["legacy"] = Pass(g, probe, out / "legacy", wanted, spawn, a.seconds, box, offset=off).run()
            finally:
                g.key("g")
    rep["blz_log"] = log_lines(cfg.slot_dir(a.slot), m.get("unit") or m["name"])
    (out / "check.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")
    for k in ("hd", "legacy"):
        if k in rep:
            print("%s: captured %s, missing %s" % (k, ",".join(rep[k]["captured"]) or "-", ",".join(rep[k]["missing"]) or "-"))
    print("check:", out / "check.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
