"""Visual QA gates of the monster-author runner (phase `qa`) and the gates that wrap other phases.

run(w) renders, into <work>/qa/<round>/:  look.png (concept | render per view), anim.png (each mode over its clip),
hdleg.png (`author sheet`), result.json (numbers + failures) and, when the numeric pre-check passed, judge.json.
Numeric pre-check (no model): silhouette overlap per concept view (texproj.overlap, strict IoU too; advice, never a failure), speckle and island counts, colour difference (texproj.colour_match)
to the concept, HD vs Legacy silhouette match. A failure there never reaches the judge; it names the phase that owns it.

Vision judge = a contract: judge.json holds the sheet paths and a fixed rubric with `score` null. The running agent
(Claude Code, Codex) looks at the sheets and fills each score 1..5. Missing scores stop the run asking for them (never
a pass); a score under `min` fails the round and routes to the rubric item's owner phase, within max_rounds.

Thresholds: <work>/author.json {"qa": {...}} over DEFAULTS. Concept sheets are concept/<view>.<ext> on a flat background
(the view name is a substring of the file stem). A round is reused while the stage and data files are unchanged.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi
from PIL import Image, ImageDraw

DEFAULTS = {"overlap_min": 0.85, "overlap_tol": 0.01, "hdleg_min": 0.70, "colour_max": 20.0, "speckle_frac": 0.002, "speckle_max": 20,
            "islands_max": 3, "judge_min": 3, "tri_budget": 52000, "n": 128,
            "views": {"front": [0], "side": [2, 6], "back": [4], "threequarter": [1, 7]}}
RUBRIC = {  # item -> (question, owner phase)
    "head_face_sharpness": ("Is the head and face as sharp and detailed as the concept?", "image3d"),
    "colour_match": ("Do the colours and materials match the concept?", "texture"),
    "seams": ("Are texture seams and projection smears invisible?", "texture"),
    "speckle": ("Free of stray dots and noise on the surface?", "texture"),
    "floating_islands": ("Free of detached floating pieces and holes?", "refine"),
    "pose_readability": ("Do the clips read clearly (attack, walk, hit, death)?", "clips")}
AWAIT = "judge: not judged"


_warned = []   # the iou_min warning prints once per run
_advised = []  # (work dir, round) whose author-scored advice was printed


def cfg(w) -> dict:
    if "iou_min" in w.cfg.get("qa", {}) and not _warned:
        _warned.append(1)
        print("warning: author.json qa.iou_min is retired and ignored; use qa.overlap_min", file=sys.stderr)
    return {**DEFAULTS, **w.cfg.get("qa", {})}


# ---- numeric measures ---------------------------------------------------------------------------------------------

def silhouette(img: Image.Image) -> np.ndarray:
    """A render's figure: alpha > 8 (renders are transparent). Concept sheets use texproj.sheet_mask instead."""
    return np.asarray(img.convert("RGBA"))[..., 3] > 8


def norm(mask: np.ndarray, n: int = 128) -> np.ndarray:
    """Crop to the bounding box, pad to a square, resize to n x n: scale and position drop out of the comparison."""
    ys, xs = np.nonzero(mask)
    if not len(ys):
        return np.zeros((n, n), bool)
    m = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    s = max(m.shape)
    sq = np.zeros((s, s), np.uint8)
    y0, x0 = (s - m.shape[0]) // 2, (s - m.shape[1]) // 2
    sq[y0:y0 + m.shape[0], x0:x0 + m.shape[1]] = m * 255
    return np.asarray(Image.fromarray(sq).resize((n, n), Image.BILINEAR)) > 127


def iou(a: np.ndarray, b: np.ndarray, n: int = 128) -> float:
    a, b = norm(a, n), norm(b, n)
    u = (a | b).sum()
    return float((a & b).sum() / u) if u else 0.0


def overlap(a: np.ndarray, b: np.ndarray, n: int = 128, tol: float = 0.01) -> float:
    """texproj.overlap on the scale-normalised silhouettes (the same metric the texture phase gates its views with)."""
    from assetkit.monster3d import texproj
    return texproj.overlap(norm(a, n), norm(b, n), tol)


def components(mask: np.ndarray) -> list:
    """Sizes of the 4-connected components, largest first."""
    lab, n = ndi.label(mask)
    return sorted((int(x) for x in np.bincount(lab.ravel())[1:]), reverse=True) if n else []


def speckle_islands(mask: np.ndarray, frac: float, n: int = 256) -> tuple:
    """(speckles, islands) of a silhouette: components under frac of the area are speckle, other non-largest are islands."""
    sizes = components(norm(mask, n))
    if not sizes:
        return 0, 0
    small = frac * sum(sizes)
    return sum(s < small for s in sizes[1:]), sum(s >= small for s in sizes[1:])


def square(img: Image.Image, mask: np.ndarray, n: int = 256) -> np.ndarray:
    """The figure cropped to its bounding box, centred on a grey square of n x n: two images then compare pixel for pixel."""
    ys, xs = np.nonzero(mask)
    out = Image.new("RGB", (n, n), (128, 128, 128))
    if len(ys):
        c = Image.fromarray(np.where(mask[..., None], np.asarray(img.convert("RGB")), 128).astype(np.uint8)).crop(
            (xs.min(), ys.min(), xs.max() + 1, ys.max() + 1))
        c.thumbnail((n, n))
        out.paste(c, ((n - c.width) // 2, (n - c.height) // 2))
    return np.asarray(out)


def colour_delta(img: Image.Image, mask: np.ndarray, ref: Image.Image, ref_mask: np.ndarray) -> float:
    """texproj.colour_match (mean Lab difference, ~10 reads as the same) of two figures after `square`; nan = no overlap."""
    from assetkit.monster3d import texproj
    return texproj.colour_match(square(img, mask), square(ref, ref_mask))


def sheet_match(sheet: Image.Image, cols: int = 8) -> list:
    """Per (HD row, Legacy row) tile silhouette IoU of an `author sheet` image. Silhouettes only, so the Legacy hover
    highlight (a colour) is not a defect; the label strip is ignored. HD background is black, Legacy's is grey."""
    from assetkit.monster3d.author import SHEET_LABEL as L, SHEET_LEGACY_BG as G, SHEET_TILE as tile
    a = np.asarray(sheet.convert("RGB")).astype(int)
    out = []
    for r in range(a.shape[0] // tile // 2):
        for c in range(cols):
            hd = a[2 * r * tile + L:(2 * r + 1) * tile, c * tile:(c + 1) * tile]
            lg = a[(2 * r + 1) * tile + L:(2 * r + 2) * tile, c * tile:(c + 1) * tile]
            out.append(iou(hd.sum(-1) > 30, np.abs(lg - G).sum(-1) > 12))
    return out


# ---- the round ----------------------------------------------------------------------------------------------------

def rounds(w) -> list:
    return sorted((p.parent for p in (w.dir / "qa").glob("*/result.json") if p.parent.name.isdigit()),
                  key=lambda p: int(p.name))


def inputs_sha(w) -> str:
    """The round key: stage and data files, the concept sheets and the qa thresholds (any change starts a new round)."""
    h = hashlib.sha256(json.dumps(cfg(w), sort_keys=True).encode())
    for d, files in (("stage/overlay", sorted((w.dir / "stage/overlay").rglob("*"))), ("data", sorted((w.dir / "data").rglob("*"))),
                     ("concept", w.sheets())):
        for p in files:
            if p.is_file():
                h.update(p.relative_to(w.dir).as_posix().encode() + hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def concept_masks(w) -> dict:
    from assetkit.monster3d import texproj
    out = {}
    for p in (q for q in w.sheets() if q.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")):   # not the .png.json provenance
        for v in cfg(w)["views"]:
            if v in p.stem.lower().replace("_", "").replace("-", ""):
                img = Image.open(p).convert("RGB")
                out[v] = (img, texproj.sheet_mask(np.asarray(img)))     # main figure only: insets are dropped
    return out


def _view(*a, out):
    subprocess.run([sys.executable, "-m", "assetkit.view", *a, "--out", str(out)], check=True, stdout=subprocess.DEVNULL)


def render_all(w, r: Path) -> dict:
    """Render the 8 facings, 4 clip frames per mode and the HD/Legacy sheet into r; returns monster.json."""
    spec = json.loads((w.dir / "monster.json").read_text(encoding="utf-8"))
    base = ["render", "data/hd/character/enemy/%s.json" % spec["unit"], "--root", str(w.dir / "stage" / "overlay")]
    _view(*base, "--facings", "8", "--clip", "neutral", "--time", "0", "--scale", "3", "--size", "768x768", out=r / "views")
    for mode, m in spec["modes"].items():
        length = m["frames"] / (25.0 * m["speed"] / 256)
        for i in range(4):
            _view(*base, "--clip", m["clip"], "--time", "%.4f" % (length * i / 4), "--size", "256x256",
                  out=r / "anim" / mode / str(i))
    subprocess.run([sys.executable, "-m", "assetkit.monster3d", "author", "sheet", "--monster", str(w.dir / "monster.json"),
                    str(w.dir / "stage"), str(w.dir / "data"), str(r / "hdleg.png")], check=True, stdout=subprocess.DEVNULL)
    return spec


def _tile(img, n, label=""):
    img = img.convert("RGBA")
    img.thumbnail((n, n))
    t = Image.new("RGB", (n, n), (40, 40, 40))
    t.paste(img, ((n - img.width) // 2, (n - img.height) // 2), img)
    ImageDraw.Draw(t).text((3, 3), label, fill=(255, 255, 0))
    return np.asarray(t)


def sheets(r: Path, spec: dict, concept: dict, picked: dict) -> None:
    rows = [np.hstack([_tile(concept[v][0], 300, "concept " + v) if v in concept else _tile(Image.new("RGB", (1, 1)), 300),
                       _tile(Image.open(f), 300, "render " + v)]) for v, f in picked.items()]
    Image.fromarray(np.vstack(rows)).save(r / "look.png")
    strip = [np.hstack([_tile(Image.open(next((r / "anim" / m / str(i)).glob("*.png"))), 160, "%s %d/4" % (m, i))
                        for i in range(4)]) for m in spec["modes"]]
    Image.fromarray(np.vstack(strip)).save(r / "anim.png")


def measure(w, r: Path, spec: dict) -> dict:
    """The numeric pre-check. Failures are {owner, msg}."""
    c, concept, bad, num, picked, advice = cfg(w), concept_masks(w), [], {}, {}, []
    for v, keys in c["views"].items():
        if v not in concept:
            continue
        best, m = -1.0, None
        for k in keys:
            f = next((r / "views").glob("*_k%d.png" % k), None)
            if f is None:
                continue
            cand = silhouette(Image.open(f))
            s, i = max((overlap(cand, g, c["n"], c["overlap_tol"]), iou(cand, g, c["n"]))
                       for g in (concept[v][1], concept[v][1][:, ::-1]))   # concept may face either way
            if s > best:
                best, m, picked[v], strict = s, cand, f, i
        if m is None:
            continue
        num["overlap_" + v], num["iou_" + v] = round(best, 3), round(strict, 3)
        num["colour_" + v] = round(colour_delta(Image.open(picked[v]), m, *concept[v]), 3)
        num["speckles_" + v], num["islands_" + v] = speckle_islands(m, c["speckle_frac"])
        if best < c["overlap_min"]:     # advice only: a weapon or loose cloth lowers it on a good model; the artist judges
            advice.append("silhouette overlap %s %.2f < %.2f (IoU %.2f)" % (v, best, c["overlap_min"], strict))
        for ok, owner, msg in (
                (not num["colour_" + v] > c["colour_max"], "texture", "colour difference %s %.1f > %.1f" % (v, num["colour_" + v], c["colour_max"])),
                (num["speckles_" + v] <= c["speckle_max"], "texture", "%d speckles, %s view" % (num["speckles_" + v], v)),
                (num["islands_" + v] <= c["islands_max"], "refine", "%d floating islands, %s view" % (num["islands_" + v], v))):
            if not ok:
                bad.append({"owner": owner, "msg": msg})
    match = sheet_match(Image.open(r / "hdleg.png"))
    num["hdleg_mean"], num["hdleg_min"] = round(float(np.mean(match)), 3), round(float(np.min(match)), 3)
    if num["hdleg_mean"] < c["hdleg_min"]:
        bad.append({"owner": "export", "msg": "HD vs Legacy silhouette match %.2f < %.2f" % (num["hdleg_mean"], c["hdleg_min"])})
    sheets(r, spec, concept, picked)
    for m in advice:
        print("qa advice: " + m)
    return {"numbers": num, "failures": bad, "advice": advice}


SHEETS = ("look", "anim", "hdleg")


def _sheet_hashes(r: Path) -> dict:
    return {n: hashlib.sha256((r / (n + ".png")).read_bytes()).hexdigest() for n in SHEETS}


def _judge_form(r: Path) -> None:
    (r / "judge.json").write_text(json.dumps({
        "round": int(r.name), "scale": "1 (bad) .. 5 (matches the concept)",
        "sheets": {n: (r / (n + ".png")).relative_to(r.parent.parent).as_posix() for n in SHEETS},
        "sha256": _sheet_hashes(r),           # the sheets these scores are for; the rubric items and `min` come from qa.py / config
        "scored_by": None,                    # who filled the scores: "author" or "reviewer"
        "notes": "",
        "rubric": {k: {"question": q, "score": None} for k, (q, o) in RUBRIC.items()}}, indent=1))


def migrate(r: Path, res: dict) -> dict:
    """A round saved when low silhouette overlap still failed it: that failure becomes advice, and a round left with
    no failure gets its judge form (judge scores already given are kept)."""
    moved = [x for x in res["failures"] if x.get("msg", "").startswith("silhouette overlap")]
    if not moved:
        return res
    res = {**res, "failures": [x for x in res["failures"] if x not in moved],
           "advice": res.get("advice", []) + [x["msg"] for x in moved]}
    (r / "result.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    if not res["failures"] and not (r / "judge.json").exists():
        _judge_form(r)
    return res


def run(w) -> list:
    old = rounds(w)
    key = inputs_sha(w)
    last = json.loads((old[-1] / "result.json").read_text()) if old else None
    if last and last["inputs_sha"] == key:
        r = old[-1]                                   # same inputs: keep the round (and the scores the agent gave it)
        migrate(r, last)
    else:
        r = w.dir / "qa" / str(int(old[-1].name) + 1 if old else 1)
        r.mkdir(parents=True)
        res = measure(w, r, render_all(w, r))
        (r / "result.json").write_text(json.dumps({**res, "inputs_sha": key}, indent=1), encoding="utf-8")
        if not res["failures"]:
            _judge_form(r)
    return [p.relative_to(w.dir).as_posix() for p in sorted(r.rglob("*.png")) + [r / "result.json"]]


def _ask(r: Path, why: str) -> tuple:
    return "%s (%s): open %s, look at the sheets in it, fill every `score` (1..5) and `scored_by` (\"author\" or \"reviewer\"), then run again" % (
        AWAIT, why, (r / "judge.json").as_posix()), None


def judged_by(j) -> str:
    """"reviewer" only when the form says so; anything else counts as the author's own scores."""
    return "reviewer" if j.get("scored_by") == "reviewer" else "author"


def evaluate(w) -> tuple:
    """(report, owner phase) of the latest round: None = pass; owner None = stop (judge scores wanted)."""
    old = rounds(w)
    if not old:
        return "qa: no round yet", None
    r = old[-1]
    res = json.loads((r / "result.json").read_text())
    if res["failures"]:
        return "qa round %s: %s" % (r.name, "; ".join(x["msg"] for x in res["failures"])), res["failures"][0]["owner"]
    try:
        j = json.loads((r / "judge.json").read_text())
        rub = j["rubric"]
        if j["round"] != int(r.name) or j["sha256"] != _sheet_hashes(r):
            return _ask(r, "judge.json is for another round or other sheets")
    except (OSError, ValueError, KeyError, TypeError):
        return _ask(r, "judge.json missing or unreadable")
    s = {k: (rub.get(k) or {}).get("score") for k in RUBRIC}        # the items and the threshold are ours, not the file's
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not 1 <= v <= 5 for v in s.values()):
        return _ask(r, "scores missing")
    if judged_by(j) != "reviewer" and (str(w.dir), r.name) not in _advised:   # advice only: nothing is blocked
        _advised.append((str(w.dir), r.name))
        print("qa advice: round %s was judged by the author, not reviewed: start a fresh reviewer agent with the "
              "concept, the sheets and the rubric (docs/monster-authoring.md, the look review)" % r.name)
    low = {k: v for k, v in s.items() if v < cfg(w)["judge_min"]}
    if not low:
        return None, None
    return ("judge round %s: %s" % (r.name, ", ".join("%s=%s" % kv for kv in low.items())), RUBRIC[min(low, key=low.get)][1])


def gate(w):
    return evaluate(w)[0]


def owner(w):
    return evaluate(w)[1]


# ---- gates on other phases ----------------------------------------------------------------------------------------

def export_gate(w):
    """`author check`: every mode's COF, DCC and HD clip agree, events inside the clips."""
    p = subprocess.run([sys.executable, "-m", "assetkit.monster3d", "author", "check", "--monster", str(w.dir / "monster.json"),
                        str(w.dir / "stage"), str(w.dir / "data")], capture_output=True, text=True)
    return None if p.returncode == 0 else (p.stderr.strip().splitlines() or ["author check failed"])[-1]


def mesh_gate(w):
    """meshmath.gate on refine's own output <work>/mesh.npz (`verts`, `faces`, Blender space). No file = failed."""
    from assetkit.monster3d import meshmath
    f = w.dir / "mesh.npz"
    if not f.is_file():
        return "mesh gate: refine wrote no mesh.npz"
    z = np.load(f)
    g = meshmath.gate(z["verts"], z["faces"], cfg(w)["tri_budget"], cfg(w).get("floor", 0.0))
    return None if g["ok"] else "mesh gate: %s" % json.dumps(g)
