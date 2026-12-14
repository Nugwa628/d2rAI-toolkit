#!/usr/bin/env python
"""Live missile HD sweep: fire every missile in a running test slot and report each one legacy draws and HD does not.

The live layer of assetkit.fx.missile_audit (its static checks cannot see an engine path that drops a visual). For each
missile row in scope (default: every row with legacy art, missile_audit.has_art) and each owner (the player, and a
monster: owner-dependent engine paths exist), the test-only plugin testing/plugins/missile-sweep creates the missile
next to the player (`msweep <row> <owner> <skill>`), flying screen-right. Two passes, all HD then all legacy (key g once
between them), then an HD recheck of every missing-hd candidate. Per spawn:

  baseline   4 frames just before the command; pixels that change between them (an aura, rain, a torch) are masked
  spawn      the plugin's reply in its log (OK + missile id) and unit_probe's read of the client's missiles: a spawn the
             client never had is never reported as a missing visual
  after      ~12 frames over ~1 s; a frame shows the missile when enough unmasked pixels (or 4 px block means) of the play area
             changed against the last baseline frame

and per missile and owner: visible (both draw), missing-hd (legacy draws, HD did not in any of its trials), no-legacy
(legacy draws nothing: invisible by design or not drawable here) or inconclusive (not created, not seen on the client,
a noisy baseline, or a leftover missile still flying).

Set the slot up first (a locked slot 2+ with the plugin installed, in a game outside town, monsters frozen with
`cheat monfreeze 1`, HD view on), then:

  python testing/missile_sweep.py --slot 3 --tables <mod>/global/excel --out <dir> [--missile NAME ...] [--rows 1,2]
         [--owners player,monster] [--save-frames]

Writes <out>/missile_sweep.json; the state is kept in <out>/missile_sweep.state.json after every trial, so a rerun with
the same --out resumes (a trial the game crashed on is recorded as such and skipped). `python -m assetkit.fx.missile_audit ... --live <out>/missile_sweep.json` merges it.
Needs numpy (the detector, and assetkit for the scope). Both layers: docs/missile-audit.md.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

ROI = (0.13, 0.08, 0.87, 0.78)  # the play area inside the legacy bars, above the HUD (a fast missile leaves a small box)
PIX_DELTA = 24                  # a pixel changed: its largest channel moved this much
BLOCK = 8                       # pixels are counted per BLOCK x BLOCK block...
BLOCK_MIN = 6                   # ...and only blocks with this many changed pixels count (scattered noise drops out;
                                # a 2 px arrow crossing a block changes 16)
MIN_PIXELS = 40                 # counted pixels for a frame that shows the missile, plus 3x the noise left
MIN_FRAMES = 2                  # frames that must show it: a one-frame blip is noise
MEAN_DELTA = 14                 # block-mean detector: grey levels a 4 px cell's mean must move
MIN_BLOCKS = 8                  # ... and cells for a frame that shows the missile, plus 3x the noise left
NOISY = 0.20                    # a baseline masking this share of the region is too noisy to judge
LEGACY_BAR = (0.02, 0.30, 0.10, 0.60)  # legacy view: black pillarbox bar at 16:9
PLAYER = (0.45, 0.30, 0.545, 0.53)  # the player and the test character's animated aura, never judged (missiles start
                                    # 5 subtiles screen-right of it, outside this box)


# ---------------------------------------------------------------- frame maths (pure, tested without a game)
# numpy: already needed by the scope (assetkit); per-pixel maths in pure Python is too slow for ~12 frames a trial

def grid(img, roi=ROI):
    """The region of a frame as an int16 (h, w, 3) array, cropped to whole blocks."""
    import numpy as np
    l, t, r, b = img.box(*roi)
    a = np.frombuffer(img.rgb, np.uint8).reshape(img.height, img.width, 3)
    h, w = (b - t) // BLOCK * BLOCK, (r - l) // BLOCK * BLOCK
    return a[t:t + h, l:l + w].astype(np.int16)


def changed(a, b):
    """Pixels whose largest channel moved by more than PIX_DELTA."""
    import numpy as np
    return np.abs(a - b).max(axis=2) > PIX_DELTA


def dilate(m, n: int = 2):
    """The mask grown by n pixels each way."""
    import numpy as np
    out = m.copy()
    for dy in range(-n, n + 1):
        for dx in range(-n, n + 1):
            out[max(dy, 0):m.shape[0] + min(dy, 0), max(dx, 0):m.shape[1] + min(dx, 0)] |=                 m[max(-dy, 0):m.shape[0] + min(-dy, 0), max(-dx, 0):m.shape[1] + min(-dx, 0)]
    return out


def counted(m) -> int:
    """Changed pixels in blocks that hold at least BLOCK_MIN of them."""
    h, w = m.shape
    per = m.reshape(h // BLOCK, BLOCK, w // BLOCK, BLOCK).sum(axis=(1, 3))
    return int(per[per >= BLOCK_MIN].sum())


def player_cells(img, roi=ROI):
    """Mask (region-sized, True = never judged) of the PLAYER box."""
    import numpy as np
    l, t, r, b = img.box(*roi)
    pl, pt, pr, pb = img.box(*PLAYER)
    h, w = (b - t) // BLOCK * BLOCK, (r - l) // BLOCK * BLOCK
    m = np.zeros((h, w), bool)
    m[max(pt - t, 0):max(pb - t, 0), max(pl - l, 0):max(pr - l, 0)] = True
    return m


def judge(baselines: list, posts: list, fixed=None) -> dict:
    """baselines (4+), posts: grid() arrays; fixed: a mask never judged. Pixels that change between the first baselines
    are masked (grown by 2 px); the last baseline pair, against that mask, estimates the noise left, and a post frame
    shows the missile when its counted unmasked changes reach MIN_PIXELS plus three times that noise; MIN_FRAMES such
    frames draw it. drawn True/False, or None when the baseline is too noisy to say."""
    import numpy as np
    mask = np.zeros(baselines[-1].shape[:2], bool) if fixed is None else fixed.copy()
    for a, b in zip(baselines[:-1], baselines[1:-1]):
        mask |= changed(a, b)
    mask = dilate(mask)
    last = changed(baselines[-1], baselines[-2])
    noise = counted(last & ~mask)
    mask |= dilate(last)
    ref = baselines[-1]
    scores = [counted(changed(p, ref) & ~mask) for p in posts]
    need = MIN_PIXELS + 3 * noise
    free = mask.size - (0 if fixed is None else int(fixed.sum()))
    masked = (int(mask.sum()) - (0 if fixed is None else int(fixed.sum()))) / max(free, 1)
    hits = sum(x >= need for x in scores)
    # second detector, block means: robust where per-pixel noise is high (legacy's dithered light), blind to thin lines
    means = [blocks(x) for x in baselines + posts]
    bm = np.zeros(means[0].shape, bool) if fixed is None else blocks(fixed.astype(np.int16)[..., None]) > 0
    for a, b in zip(means[:len(baselines) - 1], means[1:len(baselines) - 1]):
        bm |= np.abs(a - b) > MEAN_DELTA
    bnoise = int(((np.abs(means[len(baselines) - 1] - means[len(baselines) - 2]) > MEAN_DELTA) & ~bm).sum())
    bm |= np.abs(means[len(baselines) - 1] - means[len(baselines) - 2]) > MEAN_DELTA
    bref = means[len(baselines) - 1]
    bscores = [int(((np.abs(m - bref) > MEAN_DELTA) & ~bm).sum()) for m in means[len(baselines):]]
    bneed = MIN_BLOCKS + 3 * bnoise
    bhits = sum(x >= bneed for x in bscores)
    shown = hits >= MIN_FRAMES or bhits >= MIN_FRAMES
    drawn = True if shown else (None if masked > NOISY else False)
    return {"drawn": drawn, "signal": max(scores, default=0), "hits": hits, "need": need,
            "blocks": max(bscores, default=0), "block_need": bneed, "masked": round(masked, 3)}


def blocks(a):
    """Grey mean (channel sum / 3) per BLOCK/2 square: the block-mean detector's cells."""
    c = BLOCK // 2
    g = a.sum(axis=2) / a.shape[2]
    h, w = g.shape
    return g[:h // c * c, :w // c * c].reshape(h // c, c, w // c, c).mean(axis=(1, 3))


def is_legacy(img) -> bool:
    """The legacy view leaves black bars beside its 4:3 picture."""
    v = img.grey_values(img.box(*LEGACY_BAR))
    return bool(v) and max(v) < 6


def classify(hd: list[dict], legacy: list[dict]) -> tuple[str, str]:
    """Trials of one missile and owner: each {created, seen, dirty, drawn}. (status, reason)."""
    if any(t.get("crash") for t in hd + legacy):
        return "inconclusive", "the game crashed on it (skipped on resume)"

    def usable(t):
        return t["created"] and t["seen"]
    if not any(t["created"] for t in hd + legacy):
        return "inconclusive", "the plugin did not create it"
    if not any(usable(t) for t in hd + legacy):
        return "inconclusive", "never seen in the client's missiles"
    leg = [t for t in legacy if usable(t)]
    hdu = [t for t in hd if usable(t)]
    if any(t["drawn"] and not t["dirty"] for t in hdu):
        return ("visible", "") if any(t["drawn"] for t in leg) else ("visible", "HD draws, legacy not seen drawing")
    if any(t["drawn"] for t in hdu):
        return "inconclusive", "HD drew only with a leftover missile in flight"
    clean_leg = [t for t in leg if t["drawn"] and not t["dirty"]]
    if not leg or not any(t["drawn"] for t in leg):
        if leg and all(t["drawn"] is False and not t["dirty"] for t in leg):
            return "no-legacy", "legacy draws nothing here"
        return "inconclusive", "legacy trial noisy or missing"
    if not clean_leg:
        return "inconclusive", "legacy drew only with a leftover missile in flight"
    clean_hd = [t for t in hdu if t["drawn"] is False and not t["dirty"]]
    if not clean_hd:
        return "inconclusive", "no clean HD trial"
    return "missing-hd", "legacy draws; %d clean HD trial(s) drew nothing" % len(clean_hd)


# ---------------------------------------------------------------- scope

def scope(tables_dir: str, names: list[str] | None = None, rows: list[int] | None = None) -> list[dict]:
    """[{row, missile, skill}] of the rows to fire: every row with legacy art, or the named ones. `skill` is the
    skills.txt row of the first skill that fires it (0: none), so skill-filtered HD layers apply as in play."""
    sys.path.insert(0, os.path.dirname(HERE))
    from assetkit.fx import context as C
    from assetkit.fx import missile_audit as ma
    t = C.Tables.from_dir(tables_dir)
    index = ma.Index(t)
    skill_rows = {s["skill"].lower(): i for i, s in enumerate(t.rows("skills"))}
    want = {n.lower() for n in names or ()}
    out = []
    for i, m in enumerate(t.rows("missiles")):
        name = m["missile"]
        if rows is not None or want:
            if not (rows is not None and i in rows) and name.lower() not in want:
                continue
        elif not ma.has_art(m):
            continue
        skills = sorted(index.skills.get(name.lower(), ()))
        out.append({"row": i, "missile": name, "celfile": m.get("celfile", ""),
                    "skill": skill_rows.get(skills[0].lower(), 0) if skills else 0, "skills": skills})
    return out


# ---------------------------------------------------------------- the live run

class Sweep:
    def __init__(self, game, probe, log_path: str, frames_dir: str | None, say=print):
        self.g, self.probe, self.log_path, self.frames_dir, self.say = game, probe, log_path, frames_dir, say
        self.ambient = set(probe.missiles())  # missiles alive before the sweep (frozen monsters: none expected)

    def ours_alive(self) -> set[int]:
        return set(self.probe.missiles()) - self.ambient

    def wait_clear(self, limit: float) -> bool:
        end = time.monotonic() + limit
        while time.monotonic() < end:
            if not self.ours_alive():
                return True
            time.sleep(0.05)
        return not self.ours_alive()

    def reply(self, mark: int, row: int, timeout: float = 2.0) -> tuple[bool, str]:
        import game_ctl
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            for line in game_ctl.read_from(self.log_path, mark).splitlines():
                if "msweep: " in line and f" row {row} " in line:
                    return " msweep: OK " in line, line.split("msweep: ", 1)[1]
            time.sleep(0.03)
        return False, "no reply in the plugin log"

    def trial(self, item: dict, owner: str, tag: str) -> dict:
        import game_ctl
        dirty = not self.wait_clear(2.5) and not self.wait_clear(8.0)
        if not self.g.is_running():
            raise RuntimeError("the game is not running")
        shots = [self.g.screenshot() for _ in range(4)]
        base = [grid(s) for s in shots]
        fixed = player_cells(shots[0])
        mark = game_ctl.file_size(self.log_path)
        before = set(self.probe.missiles())
        if not self.g.console(f"msweep {item['row']} {owner} {item['skill']}", timeout=5.0):
            return {"created": False, "seen": False, "dirty": dirty, "drawn": None, "reply": "console did not answer"}
        posts, grids, seen, t0 = [], [], False, time.monotonic()
        while time.monotonic() - t0 < 1.0:
            posts.append(self.g.screenshot())
            grids.append(grid(posts[-1]))
            seen = seen or any(r == item["row"] and u not in before for u, r in self.probe.missiles().items())
            if seen and judge(base, grids, fixed)["drawn"]:
                break  # drawn and on the client: nothing more to learn from this trial
            if len(posts) >= 8:
                time.sleep(0.1)
        created, text = self.reply(mark, item["row"])
        res = judge(base, grids, fixed)
        res.update(created=created, seen=seen, dirty=dirty, reply=text)
        if self.frames_dir and (res["drawn"] is not True or os.environ.get("MSWEEP_SAVE_ALL")):
            self.save_strip(shots[-1], posts, f"{tag}_{item['row']}_{owner}")
        return res

    def save_strip(self, base, posts, name: str) -> None:
        """Baseline and three frames after, cropped to the region, side by side (PNG, for review)."""
        import game_ctl
        picks = [base] + [posts[i] for i in (1, len(posts) // 2, len(posts) - 1) if i < len(posts)]
        l, t, r, b = base.box(*ROI)
        w, h = r - l, b - t
        rows = []
        for y in range(t, b):
            rows.append(b"".join(p.rgb[(y * p.width + l) * 3:(y * p.width + r) * 3] for p in picks))
        game_ctl.Image(w * len(picks), h, b"".join(rows)).save(os.path.join(self.frames_dir, name + ".png"))

    def set_view(self, legacy: bool) -> None:
        for _ in range(2):
            if is_legacy(self.g.screenshot()) == legacy:
                return
            self.g.key("g")
            time.sleep(2.0)
        raise RuntimeError("could not switch the view to %s" % ("legacy" if legacy else "HD"))

    def run(self, items: list[dict], owners: list[str], state_path: str | None = None) -> list[dict]:
        """All passes. With state_path, the state is saved after every trial and a rerun resumes from it; a trial
        that was running when the last run stopped (the game crashed on it) is recorded as a crash and not retried."""
        state = {"results": {}, "done": [], "running": None}
        if state_path and os.path.exists(state_path):
            with open(state_path, encoding="utf-8") as f:
                state = json.load(f)
        results = state["results"]
        for it in items:
            for o in owners:
                results.setdefault(f"{it['row']}/{o}", {**it, "owner": o, "hd": [], "legacy": []})
        done = set(state["done"])
        if state["running"]:
            job = state["running"]
            stage, key = job.split(":", 1)
            results[key]["legacy" if stage == "legacy" else "hd"].append({"crash": True})
            done.add(job)
            self.say(f"{key}: the game stopped during its {stage} trial; recorded as a crash")

        def save(running=None):
            if state_path:
                state.update(done=sorted(done), running=running)
                with open(state_path + ".tmp", "w", encoding="utf-8") as f:
                    json.dump(state, f)
                os.replace(state_path + ".tmp", state_path)

        def job(stage: str, key: str):
            name = f"{stage}:{key}"
            if name in done:
                return
            r = results[key]
            save(name)
            t = self.trial(r, r["owner"], stage)
            r["legacy" if stage == "legacy" else "hd"].append(t)
            done.add(name)
            save()

        for stage in ("hd", "legacy"):
            if any(f"{stage}:{k}" not in done for k in results):
                self.set_view(stage == "legacy")
            for n, key in enumerate(results):
                job(stage, key)
                r = results[key]
                # one more HD try before a legacy pass can make it missing-hd
                if stage == "hd" and r["hd"] and r["hd"][-1].get("drawn") is not True and r["hd"][-1].get("created"):
                    job("hd2", key)
                if n % 50 == 0:
                    self.say(f"{stage} {n + 1}/{len(results)}")
        # HD recheck of every candidate, now that the legacy pass is done
        cands = [k for k, r in results.items() if classify(r["hd"], r["legacy"])[0] == "missing-hd"]
        if any(f"hd3:{k}" not in done for k in cands):
            self.set_view(False)
        for k in cands:
            job("hd3", k)
        out = []
        for r in results.values():
            r["status"], r["reason"] = classify(r["hd"], r["legacy"])
            out.append(r)
        return out


def main(argv=None) -> int:
    import game_ctl
    import testing_config as tc
    import unit_probe as up
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--slot", type=int, required=True)
    ap.add_argument("--tables", required=True, help="the mod's excel folder (missiles.txt, skills.txt)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--missile", action="append", default=[])
    ap.add_argument("--rows", help="comma-separated missiles.txt rows")
    ap.add_argument("--owners", default="player,monster")
    ap.add_argument("--save-frames", action="store_true", help="PNG strips of every trial that did not draw")
    a = ap.parse_args(argv)
    cfg = tc.load()
    items = scope(a.tables, a.missile, [int(x) for x in a.rows.split(",")] if a.rows else None)
    owners = [o for o in a.owners.split(",") if o]
    if not items or any(o not in ("player", "monster") for o in owners):
        raise SystemExit("nothing in scope, or an owner other than player/monster")
    os.makedirs(a.out, exist_ok=True)
    frames = os.path.join(a.out, "frames") if a.save_frames else None
    if frames:
        os.makedirs(frames, exist_ok=True)
    g = game_ctl.Game(cfg, a.slot, log=lambda *_: None)
    log_path = os.path.join(cfg.mod_dir(a.slot), "d2rloader", "logs", "missile-sweep.log")
    probe = None
    for layout in up.LAYOUTS.values():
        try:
            probe = up.UnitProbe.for_slot(cfg, a.slot, layout=layout)
            break
        except RuntimeError:
            continue
    if probe is None:
        raise SystemExit("unit_probe knows no layout for this image")
    started = time.time()
    with probe:
        results = Sweep(g, probe, log_path, frames).run(items, owners, os.path.join(a.out, "missile_sweep.state.json"))
    counts: dict[str, int] = {}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    doc = {"slot": a.slot, "tables": a.tables, "owners": owners, "seconds": round(time.time() - started),
           "counts": counts, "results": results}
    with open(os.path.join(a.out, "missile_sweep.json"), "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1)
    print(json.dumps(counts))
    for r in results:
        if r["status"] == "missing-hd":
            print(f"missing-hd: {r['missile']} (row {r['row']}) owner {r['owner']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
