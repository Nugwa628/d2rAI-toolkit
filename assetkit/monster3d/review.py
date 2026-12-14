"""Review renders: see the model and every clip the way the game shows them, before any game run.

  python -m assetkit.monster3d review look    --work W --unit <asset json> --native <asset json> --root R [--root ...]
        [--facings 0,16,40] [--clip neutral] [--time 0] [--size 160] [--round N]
  python -m assetkit.monster3d review clips   --work W --unit <asset json> --monster <monster.json> --root R [--root ...]
        [--clips walk,A1,...] [--hide part:<name>] [--incremental] [--facings 0,16,40] [--scale 2] [--size 320] [--round N]
  python -m assetkit.monster3d review stages  --work W <stage dir> [<stage dir> ...] [--round N]
  python -m assetkit.monster3d review stretch --work W <stage overlay> --clip walk [--time T]
        [--reference-clip CLIP] [--folder F] [--part-bone B] [--facings 0,16,40] [--round N]

Every command writes into <work>/review/<n>/: a new round n unless --round names one, so each round stays as provenance.

look: the unit at game size (x1, shown x4 without smoothing) and at x4, the given facings, next to a native unit
  (`--native`, e.g. hd/character/enemy/skeleton1.json) with the same rig, light and background: look.png.
clips: per clip (monster.json modes, by clip name or mode code; default all; each mode's clip as the exported state
  machine binds it; an "hd_length" clip at its classic frame count over that length), every gameplay frame at the game's time (frame x 256 / (25 x speed), as the game plays the mode)
  for each facing: <clip>_grid.png (a row per facing, cropped to the figure) and <clip>.gif at game speed (the facings
  side by side). A mode the state machine does not bind, a clip missing from the animations, and a frame that touches
  the canvas edge are printed.
stages: the stage-gate contact sheet: a row per stage folder (label = folder name, the loss note from its note.txt),
  a column per view (each PNG's stem, in first-seen order): stages.png.
stretch: the clip frame with the most stretch (s5_stretch's worst sample, or --time), each triangle coloured by its
  largest posed / reference edge length ratio (blue 1.0, yellow 1.5, red 2.0 and up, gray with no usable edges):
  stretch_<clip>.png.

Renders go through `python -m assetkit.view render --rig game`; nothing here judges the result.
"""
import argparse
from collections import Counter
import json
import math

import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

BG = (32, 32, 36)
LABEL = (225, 225, 225)


def round_dir(work, n=None) -> Path:
    """<work>/review/<n>: the given round, else one more than the highest there."""
    root = Path(work) / "review"
    if n is None:
        have = [int(p.name) for p in root.glob("*") if p.is_dir() and p.name.isdigit()]
        n = max(have, default=0) + 1
    d = root / str(n)
    d.mkdir(parents=True, exist_ok=True)
    return d


def render_cmd(asset, roots, out, name, dirs, clip=None, t=0.0, scale=1.0, size="300x300"):
    cmd = [sys.executable, "-m", "assetkit.view", "render", asset, "--dir64", ",".join(map(str, dirs)),
           "--time", "%.4f" % t, "--scale", str(scale), "--size", size, "--rig", "game", "--out", str(out), "--name", name]
    for r in roots:
        cmd += ["--root", r]
    if clip:
        cmd += ["--clip", clip]
    return cmd


def run_all(cmds, jobs=4):
    """Run the `assetkit.view render` commands in `jobs` processes, each loading its unit once (`view batch`); stop at
    the first failure with its error."""
    if not cmds:
        return
    n = -(-len(cmds) // jobs)
    with tempfile.TemporaryDirectory() as tmp:
        live = []
        try:
            for i in range(0, len(cmds), n):
                f = Path(tmp) / ("batch%d.json" % i)
                f.write_text(json.dumps([c[3:] for c in cmds[i:i + n]]), encoding="utf-8")   # drop python -m assetkit.view
                live.append(subprocess.Popen([sys.executable, "-m", "assetkit.view", "batch", str(f)],
                                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE))
            for p in live:
                err = p.communicate()[1]
                if p.returncode:
                    raise SystemExit("render failed: %s" % err.decode(errors="replace")[-800:])
        finally:
            for p in live:
                if p.poll() is None:
                    p.kill()
                    p.wait()


def load(path) -> Image.Image:
    with Image.open(path) as im:
        return im.convert("RGBA")


def on_ground(im, size=None, nearest=False):
    if size:
        im = im.resize(size, Image.NEAREST if nearest else Image.LANCZOS)
    g = Image.new("RGBA", im.size, BG + (255,))
    g.alpha_composite(im)
    return g.convert("RGB")


def union_box(images):
    box = None
    for im in images:
        b = im.getchannel("A").getbbox()
        if b:
            box = b if box is None else (min(box[0], b[0]), min(box[1], b[1]), max(box[2], b[2]), max(box[3], b[3]))
    return box


def grid(rows, labels, col_labels=None, pad=4, left=90, top=0):
    """rows: lists of equal-size RGB images; one label per row, optional column labels."""
    w, h = rows[0][0].size
    cols = max(len(r) for r in rows)
    top = top or (20 if col_labels else 0)
    o = Image.new("RGB", (left + cols * (w + pad), top + len(rows) * (h + pad)), BG)
    d = ImageDraw.Draw(o)
    for j, t in enumerate(col_labels or []):
        d.text((left + j * (w + pad) + 4, 4), str(t), fill=LABEL)
    for i, (r, lab) in enumerate(zip(rows, labels)):
        d.text((6, top + i * (h + pad) + 6), str(lab), fill=LABEL)
        for j, im in enumerate(r):
            o.paste(im, (left + j * (w + pad), top + i * (h + pad)))
    return o


# ---- look ---------------------------------------------------------------------------------------------------------

def look(a, render=run_all):
    out = round_dir(a.work, a.round)
    tmp = out / "look_renders"
    dirs = [int(x) for x in a.facings.split(",")]
    units = [("unit", a.unit), ("native", a.native)]
    n = int(getattr(a, "size", None) or 160)   # a boss (diablo stands 258 px at x1) needs a bigger canvas
    scales = [(1, "%dx%d" % (n, n)), (4, "%dx%d" % (4 * n, 4 * n))]
    render([render_cmd(asset, a.root, tmp, "%s_x%d" % (tag, s), dirs, a.clip, a.time, s, size)
            for tag, asset in units for s, size in scales])
    rows, labels = [], []
    for s, _size in scales:
        for tag, asset in units:
            ims = [load(tmp / ("%s_x%d_d%02d.png" % (tag, s, d))) for d in dirs]
            rows.append([on_ground(im, (640, 640), nearest=True) for im in ims])
            labels.append("%s x%d%s\n%s" % (tag, s, " (shown x4)" if s == 1 else "", Path(asset).stem))
    p = out / "look.png"
    grid(rows, labels, ["facing %d" % d for d in dirs], left=170).save(p)
    look_form(out, p)
    print("look", p)
    return p


STILL_ITEMS = ("head_face_sharpness", "colour_match", "seams", "speckle", "floating_islands")   # qa.RUBRIC minus the clips


def look_form(out, image):
    """<out>/look.json for the look review (docs/monster-authoring.md): the rubric items a still can answer, a score
    each, notes. Kept when it exists (a reviewer's scores are never overwritten). Nothing reads it as a gate: the
    artist reads it and decides."""
    f = Path(out) / "look.json"
    if f.exists():
        return f
    from assetkit.monster3d.qa import RUBRIC
    f.write_text(json.dumps({"image": Path(image).name, "scored_by": "reviewer",
                             "scale": "1 (bad) .. 5 (matches the concept)",
                             "scores": {k: {"question": RUBRIC[k][0], "score": None} for k in STILL_ITEMS},
                             "notes": ""}, indent=1), encoding="utf-8")
    return f


# ---- clips --------------------------------------------------------------------------------------------------------

def clip_plan(monster, wanted=None):
    """[(mode code, clip, times)] from monster.json's modes, picked by clip name or mode code (case ignored): times are
    the seconds the review samples, every gameplay frame (i x 256 / (25 x speed)), or for an "hd_length" clip (an idle
    the donor paces slower than its classic frames plays its whole HD length in game) the mode's classic frame count
    spread over that length (12.5 per second for an HD-only clip). Every 1/25 s rendered 157 frames a facing for five of
    Lucion's clips (#570), more than a reviewer needs to judge the motion."""
    from assetkit.monster3d.clips import hd_modes
    modes = hd_modes(json.loads(Path(monster).read_text(encoding="utf-8")))
    want = {w.lower() for w in wanted} if wanted else None
    plan = []
    for code, m in modes.items():
        clip = m.get("clip", code)
        if want is None or code.lower() in want or clip.lower() in want:
            if "hd_length" in m:
                L = float(m["hd_length"])
                n = int(m.get("frames") or 0) or max(2, math.ceil(L * 12.5 - 1e-6))
                times = [i * L / n for i in range(n)] + [L]
            else:
                n, speed = int(m["frames"]), int(m.get("speed", 256))
                times = [frame_time(i, speed) for i in range(n + 1)]
            plan.append((code, clip, times))
    if want is not None and not plan:
        raise SystemExit("no mode or clip named %s in %s" % (",".join(sorted(want)), monster))
    return plan


def resolve_clips(unit, roots, plan, *, fs=None, animation=None, state=None):
    """Each mode's clip as the exported unit plays it: its state machine's binding (<unit folder>/*_state_machine.json
    under a root) when there is one, else monster.json's name. Returns (plan with resolved names, notes): a note for
    every mode the state machine does not bind, or whose clip is not in combined.animations (the viewer would show the
    rest pose)."""
    from assetkit.view import gr2, player, vfs
    fs = fs if fs is not None else vfs.Layered(vfs.parse_roots(roots))
    folder = Path(vfs.normalise(unit)).with_suffix("")
    stem = folder.as_posix()
    declared = player.state_machine_path(fs, unit)
    if declared:
        sm_hit = fs.resolve(declared)
    else:
        sm_hit = fs.resolve("%s/%s_state_machine.json" % (stem, folder.name))
        if sm_hit is None:
            sm_hit = next((h for h in fs.walk(stem, "_state_machine.json") if Path(h.logical).parent == folder), None)
    sm_bytes = sm_hit.path.read_bytes() if sm_hit is not None else None
    sm = player.StateMachine.from_json(sm_bytes) if sm_bytes is not None else None
    if state is not None:
        import hashlib
        state.append(hashlib.sha256(sm_bytes).hexdigest() if sm_bytes is not None else None)
    anim = fs.resolve(stem + "/animation/combined.animations")
    anims = (animation(anim.path) if animation is not None else gr2.load_clips(anim.path.read_bytes())) if anim else None
    hosted = {}
    for r in roots:
        f = Path(r.split("=", 1)[-1]).parent / "author.json"
        if f.is_file():
            hosted = json.loads(f.read_text(encoding="utf-8")).get("clips", {})
            break
    out, notes = [], []
    for code, clip, times in plan:
        bound = None
        if sm is not None and not code.startswith("hd:"):    # an HD-only clip has no mode state: a skill's binds it
            try:
                bound = sm.clip_name(code) or None
            except KeyError:
                notes.append("%s: the state machine has no state for this mode" % code)
        if bound and bound != clip:
            notes.append("%s: monster.json says %s, the exported state machine plays %s" % (code, clip, bound))
        name = bound or clip
        if code.startswith("hd:") and anims is not None and name not in anims:   # carried in a spare slot (author hd)
            name = next((slot for slot, v in hosted.items() if v.get("from") == clip), name)
        if anims is not None and name not in anims:
            notes.append("%s: no clip %s in combined.animations: the render shows the rest pose" % (code, name))
        out.append((code, name, times))
    return out, notes


def gif_durations(times):
    """Per-frame GIF delays (ms, 10 ms steps) whose running sum follows the frame times (the last one is the clip's
    end), so the loop lasts the clip's length instead of n rounded delays."""
    edges = [round(t * 100) * 10 for t in times]
    return [max(10, b - a) for a, b in zip(edges, edges[1:])]


def touches_edge(im):
    b = im.getchannel("A").getbbox()
    return bool(b) and (b[0] == 0 or b[1] == 0 or b[2] == im.size[0] or b[3] == im.size[1])


def frame_time(i, speed):
    """Seconds into the clip for gameplay frame i: the game steps a mode by speed/256 frames per 1/25 s."""
    return i * 256.0 / (25.0 * speed)


def clips(a, render=run_all):
    out = round_dir(a.work, a.round)
    dirs = [int(x) for x in a.facings.split(",")]
    from assetkit.view import vfs
    fs = vfs.Layered(vfs.parse_roots(a.root))
    cache = None
    if getattr(a, "incremental", False):
        if any(not isinstance(root, Path) for _, root in fs.roots):
            print("review clips: rendering without frame reuse for CASC roots")
        else:
            from assetkit.monster3d import review_cache
            cache = review_cache.Frames(Path(a.work) / "review-cache", fs)
    state = []
    plan, notes = resolve_clips(a.unit, a.root, clip_plan(a.monster, a.clips.split(",") if a.clips else None),
                                fs=fs, animation=cache.animation if cache else None, state=state)
    for m in notes:
        print("review clips: " + m)
    size = "%dx%d" % (int(a.size * a.scale), int(a.size * a.scale))
    hide = [arg for selector in getattr(a, "hide", []) for arg in ("--hide", selector)]
    counts = Counter(clip.lower() for _, clip, _ in plan)
    previews = [(clip if counts[clip.lower()] == 1 else "%s_%s" % (clip, code), clip, times)
                for code, clip, times in plan]
    cmds, misses = [], []
    for label, clip, times in previews:
        tmp = out / ("r_" + label)
        batch = [render_cmd(a.unit, a.root, tmp, "f%02d" % i, dirs, clip, t, a.scale, size) + hide
                 for i, t in enumerate(times[:-1])]
        if cache and batch:
            # Scratch roots and output folders move between rounds. Frames.restore checks the current layered inputs.
            signature = render_cmd(a.unit, [], "", "f00", dirs, clip, times[0], a.scale, size)[3:] + hide
            token = review_cache.key([cache.tool, signature, times, state])
            names = {"f%02d_d%02d.png" % (i, d) for i in range(len(batch)) for d in dirs}
            if cache.restore(token, clip, tmp, names):
                print("review clips: reused frames for " + label)
                continue
            misses.append((token, clip, tmp, names, len(batch)))
            batch = [cmd + ["--track-inputs"] for cmd in batch]
        cmds += batch
    render(cmds)
    for miss in misses:
        cache.save(*miss)
    written = []
    for label, clip, times in previews:
        n = len(times) - 1
        tmp = out / ("r_" + label)
        ims = [[load(tmp / ("f%02d_d%02d.png" % (i, d))) for i in range(n)] for d in dirs]
        cut_off = ["f%d facing %d" % (i, d) for d, r in zip(dirs, ims) for i, im in enumerate(r) if touches_edge(im)]
        if cut_off:
            print("review clips: %s touches the canvas edge (%s): raise --size" % (clip, ", ".join(cut_off[:6])))
        box = union_box([im for r in ims for im in r]) or (0, 0) + ims[0][0].size
        cut = [[on_ground(im.crop(box)) for im in r] for r in ims]
        g = out / ("%s_grid.png" % label)
        grid(cut, ["facing %d" % d for d in dirs], ["f%d" % i for i in range(n)], left=80).save(g)
        w, h = cut[0][0].size
        frames = []
        for i in range(n):
            f = Image.new("RGB", (w * len(dirs), h), BG)
            for k in range(len(dirs)):
                f.paste(cut[k][i], (w * k, 0))
            frames.append(f)
        gif = out / ("%s.gif" % label)
        frames[0].save(gif, save_all=True, append_images=frames[1:], duration=gif_durations(times), loop=0)
        print("clip", clip, n, "frames", g.name, gif.name)
        written += [g, gif]
    return written


# ---- stages -------------------------------------------------------------------------------------------------------

def stages(a):
    out = round_dir(a.work, a.round)
    folders = [Path(s) for s in a.stage_dirs]
    views = []
    for f in folders:
        if not f.is_dir():
            raise SystemExit("no stage folder %s" % f)
        for p in sorted(f.glob("*.png")):
            if p.stem not in views:
                views.append(p.stem)
    cell = a.cell
    note_w = 300
    rows, labels = [], []
    for f in folders:
        r = []
        for v in views:
            p = f / (v + ".png")
            r.append(on_ground(load(p), (cell, cell)) if p.exists() else Image.new("RGB", (cell, cell), BG))
        rows.append(r)
        note = (f / "note.txt").read_text(encoding="utf-8").strip() if (f / "note.txt").exists() else ""
        labels.append(f.name + ("\n" + wrap(note, 44) if note else ""))
    p = out / "stages.png"
    grid(rows, labels, views, left=note_w).save(p)
    print("stages", p, len(folders), "stages x", len(views), "views")
    return p


def wrap(text, width):
    import textwrap
    return "\n".join(textwrap.wrap(text, width))


# ---- stretch ------------------------------------------------------------------------------------------------------

def heat(r):
    """1.0 blue, 1.5 yellow, 2.0 and up red."""
    x = np.clip((np.asarray(r) - 1.0) / 1.0, 0, 1)[..., None]
    lo, mid, hi = np.array([60, 90, 200]), np.array([235, 215, 60]), np.array([220, 40, 30])
    return np.where(x < 0.5, lo + (mid - lo) * (x * 2), mid + (hi - mid) * (x * 2 - 1)).astype(np.uint8)


def tri_stretch(bind, posed, tris, body=None):
    """Per triangle: the largest usable posed / reference edge length ratio, or -inf."""
    from assetkit.monster3d import s5_stretch
    pairs = np.asarray(tris)[:, [[0, 1], [1, 2], [2, 0]]]
    lb, lp, usable = s5_stretch.edge_lengths(bind, posed, pairs, body)
    return np.divide(lp, lb, out=np.full_like(lb, -np.inf), where=usable).max(axis=1)


def heat_view(meshes, dir64, size=420):
    """Orthographic game-camera view with (reference verts, posed verts, tris[, body mask]) per mesh."""
    from assetkit.view import camera
    R = camera.rot_y(camera.facing_yaw(dir64))
    r, u, w = camera.basis(camera.GAME_AZ, camera.EL_MAPS)
    tri_xy, tri_z, tri_c = [], [], []
    for B, P, T, *body in meshes:
        Q = np.asarray(P) @ R.T
        xy = np.stack([Q @ r, -(Q @ u)], 1)
        T = np.asarray(T)
        tri_xy.append(xy[T])
        tri_z.append((Q @ w)[T].mean(1))
        ratios = tri_stretch(np.asarray(B), np.asarray(P), T, *body)
        tri_c.append(np.where(np.isfinite(ratios)[:, None], heat(ratios), (128, 128, 128)))
    xy, z, c = np.concatenate(tri_xy), np.concatenate(tri_z), np.concatenate(tri_c)
    lo, hi = xy.reshape(-1, 2).min(0), xy.reshape(-1, 2).max(0)
    k = (size - 20) / max(float((hi - lo).max()), 1e-6)
    pix = (xy - lo) * k + 10 + ((size - 20) - (hi - lo) * k) / 2
    im = Image.new("RGB", (size, size), BG)
    d = ImageDraw.Draw(im)
    for i in np.argsort(z):
        d.polygon([tuple(p) for p in pix[i]], fill=tuple(int(v) for v in c[i]))
    return im


def stretch(a):
    from assetkit.monster3d import common, s5_stretch
    from assetkit.view import gr2
    out = round_dir(a.work, a.round)
    meshes, sk, clip_set = s5_stretch.load(a.overlay, a.folder)
    if a.clip not in clip_set:
        raise SystemExit("no clip %s; clips: %s" % (a.clip, ", ".join(sorted(clip_set))))
    part_bone = a.part_bone if a.part_bone is not None else common.MONSTER.get("part_bone") or ""
    t = a.time
    if t is None:
        report = s5_stretch.check_loaded(meshes, sk, clip_set, [a.clip], 0.05, part_bone,
                                         reference_clip=a.reference_clip)
        t = report[a.clip]["worst"]["t"]
    ref_pose = s5_stretch.reference_pose(sk, clip_set, a.reference_clip)
    pose = gr2.pose_at(sk, clip_set[a.clip], float(t))
    parts, worst = [], -np.inf
    for m in meshes:
        if m.joints is None:
            continue
        P, _n, _t = gr2.skin(m, sk, pose)
        reference, _n, _t = gr2.skin(m, sk, ref_pose)
        body = s5_stretch.body_vertices(m, part_bone)
        ratios = tri_stretch(reference, P, m.tris, body)
        worst = max(worst, float(ratios.max(initial=-np.inf)))
        parts.append((reference, P, m.tris, body))
    if not np.isfinite(worst):
        raise SystemExit(s5_stretch.NO_USABLE_EDGES)
    dirs = [int(x) for x in a.facings.split(",")]
    views = [heat_view(parts, d) for d in dirs]
    o = grid([views], ["%s\nt %.3f\nmax %.2f" % (a.clip, t, worst)], ["facing %d" % d for d in dirs], left=110)
    p = out / ("stretch_%s.png" % a.clip)
    o.save(p)
    print("stretch", a.clip, "t %.3f max %.2f" % (t, worst), p)
    return p


def build_parser():
    ap = argparse.ArgumentParser(prog="python -m assetkit.monster3d review", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--work", required=True, help="the run folder; output goes to <work>/review/<n>/")
        p.add_argument("--round", type=int, default=None, help="write into this round (default: a new one)")
        p.add_argument("--facings", default="0,16,40", help="dir64 facings, comma list")
    lk = sub.add_parser("look", help="the unit at x1 and x4 next to a native unit")
    common(lk)
    lk.add_argument("--unit", required=True)
    lk.add_argument("--native", required=True)
    lk.add_argument("--root", action="append", default=[])
    lk.add_argument("--size", type=int, help="canvas side at x1, px (default 160; x4 is four times it)")
    lk.add_argument("--clip", default="neutral")
    lk.add_argument("--time", type=float, default=0.0)
    cl = sub.add_parser("clips", help="a frame grid and a GIF per clip")
    common(cl)
    cl.add_argument("--unit", required=True)
    cl.add_argument("--monster", required=True)
    cl.add_argument("--root", action="append", default=[])
    cl.add_argument("--clips", default=None)
    cl.add_argument("--hide", action="append", default=[], help="hide part:<name>, mesh:<name>, material:<text> or layer:<name>")
    cl.add_argument("--incremental", action="store_true", help="reuse matching preview frames from previous rounds")
    cl.add_argument("--scale", type=float, default=2.0)
    cl.add_argument("--size", type=int, default=320, help="canvas side at scale 1, px (a frame that touches it is named)")
    st = sub.add_parser("stages", help="the stage-gate contact sheet")
    common(st)
    st.add_argument("stage_dirs", nargs="+")
    st.add_argument("--cell", type=int, default=230)
    sr = sub.add_parser("stretch", help="the worst-stretch heat render of one clip")
    common(sr)
    sr.add_argument("overlay")
    sr.add_argument("--clip", required=True)
    sr.add_argument("--time", type=float, default=None)
    sr.add_argument("--reference-clip", help="use this clip's frame 0 as the reference (default: skinned rest pose)")
    sr.add_argument("--folder", default=None)
    sr.add_argument("--part-bone", help="exclude this rigid bone (default: monster config's part_bone)")
    return ap


def main(argv=None):
    a = build_parser().parse_args(argv)
    {"look": look, "clips": clips, "stages": stages, "stretch": stretch}[a.cmd](a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
