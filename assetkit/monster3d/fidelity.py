"""Fidelity tools for an authored monster: the checks and fixes that bring a generated model to the look of D2R's own
monsters after assembly. docs/monster-fidelity-tools.md is the guide (what each does, when to run it, its flags).

  python -m assetkit.monster3d fidelity calib   --ref skeleton1[,mummy1] [--albedo A] [--orm O] [--normal N] [--json out]
                                                [--recal --gen-ao AO --gen-rough R --gen-metal M --out orm.png [...]]
  python -m assetkit.monster3d fidelity lumcmp  --ref skeleton1 --root <stage>/overlay [--asset A] [--dir64 0,16,32,48]
                                                [--scale 1] [--bg #202020] [--out dir]
  python -m assetkit.monster3d fidelity material --ref skeleton1 --ref-set SET --albedo A --orm O --out dir [--role ROLE ...]
  python -m assetkit.monster3d fidelity lift    <albedo.png> [...] (--factor F | --to-concept a.png[,b.png]) [--knee 0.85]
  python -m assetkit.monster3d fidelity tint    <albedo.png> --lod lod0.npz --classification c.json --role wing=561e20 [...]
                                                [--material NAME] [--mix 0.75]
  python -m assetkit.monster3d fidelity islands <master.blend> --min-faces N [--keep 3] [--object NAME] [--report r.json] [--save out.blend]
  python -m assetkit.monster3d fidelity weights <master.blend> --save out.blend [--wrist R_Wrist --wrist-radius R]
                                                [--arm-reach R --cloth-bone chest] [--to-rest] [--max-hops 2] [--cut-bridges]
  python -m assetkit.monster3d fidelity grip    <master.blend> --hand R_Wrist --weapon-material sword [--min-sectors 7] [--max-gap G]
                                                [--reach R] [--grip-half H] [--seat [--save out.blend]] [--report r.json]
  python -m assetkit.monster3d fidelity gripframes <master.blend> --hand R_Wrist --weapon-material sword --thumb x,y,z
                                                [--tip x,y,z] [--max-angle 30] [--off-hand L_Wrist --off-centre x,y,z [--off-tol 0.1]]
                                                [--actions a,b] [--step 1] [--report r.json]
  python -m assetkit.monster3d fidelity headcheck --root <stage>/overlay [--asset A] [--dir64 0,16,32,48] [--top 0.18 | --box x0,y0,x1,y1]
  python -m assetkit.monster3d fidelity colbake <master.blend> --high NAME --out dir [--size 2048] [--cage 0.06] [--ray 0.12]
  python -m assetkit.monster3d fidelity pbrbake <master.blend> --high NAME --out dir [--kinds albedo,roughness,metal] [--size 2048]
  python -m assetkit.monster3d fidelity grip    <master.blend> --two-hand --hand R_Wrist --off-hand L_Wrist --weapon-material sword
                                                --spacing D --toward x,y,z --actions a,b [--pole dx,dy,dz] [--tol 0.02] [--save out.blend]
  python -m assetkit.monster3d fidelity place   --part part.npz|.glb --body body.npz|.glb --out xf.npz [--box x0,y0,z0,x1,y1,z1]
                                                [--no-scale] [--iters 60] [--init xf.npz] [--json r.json]

calib, lumcmp, material, lift, tint, headcheck and place run here (numpy); islands, weights, grip, gripframes, colbake and pbrbake run
blender/fidelity_bl.py.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

LUMA = np.array([0.2126, 0.7152, 0.0722], np.float32)
KINDS = ("alb", "nrm", "orm")
LIMB_WORDS = ("arm", "hand", "wrist", "thigh", "calf", "leg", "foot", "knee", "elbow", "shin", "toe", "finger")


def smooth(x, a, b):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def luma(rgb):
    """Rec. 709 luminance of sRGB values in 0..1 (as stored; no linearisation, like the run's measurements)."""
    return np.asarray(rgb, np.float32)[..., :3] @ LUMA


def pct(x) -> dict:
    x = np.asarray(x, np.float32).ravel()
    if not len(x):
        return {"p10": None, "p50": None, "p90": None}
    p = np.percentile(x, [10, 50, 90])
    return {"p10": round(float(p[0]), 3), "p50": round(float(p[1]), 3), "p90": round(float(p[2]), 3)}


# ---------------------------------------------------------------- material calibration
def fit(x, hw):
    """x resampled (nearest texel) to hw = (h, w): native maps of one set can differ in size (a 512 ORM beside a 1024
    albedo), and the measurements compare them texel by texel."""
    x = np.asarray(x)
    if x.shape[:2] == tuple(hw):
        return x
    return x[np.arange(hw[0]) * x.shape[0] // hw[0]][:, np.arange(hw[1]) * x.shape[1] // hw[1]]


def measure(alb, orm, coverage=None) -> dict:
    """Albedo luminance and ORM channel ranges over the covered texels (default: albedo not black). alb (h, w, 3+) and orm (h, w, 3|4)
    in 0..1, same size. ORM: R occlusion, G roughness, B metal, A specular level (absent = not measured)."""
    cov = (np.asarray(alb)[..., :3].max(-1) > 0.004) if coverage is None else coverage
    L = luma(alb)
    orm = None if orm is None else fit(orm, cov.shape)
    out = {"texels": int(cov.sum()), "albedo_L": pct(L[cov])}
    if orm is not None:
        orm = np.asarray(orm, np.float32)
        for i, k in enumerate(("occlusion", "roughness", "metal")):
            out[k] = pct(orm[..., i][cov])
        met = cov & (orm[..., 2] > 0.5)
        out["metal_share"] = round(float(met.sum() / max(cov.sum(), 1)), 4)
        out["metal_albedo_L"] = pct(L[met])["p50"]
        out["nonmetal_roughness"] = pct(orm[..., 1][cov & (orm[..., 2] <= 0.5)])
        out["spec_alpha"] = pct(orm[..., 3][cov] * 255) if orm.shape[-1] > 3 else None
    return out


def packing(kind: str, fmt: int, px) -> dict:
    """Channel facts of one decoded .texture (uint8 RGBA): format, and per channel the median, for the packing check."""
    med = [int(np.median(px[..., c])) for c in range(4)]
    return {"kind": kind, "format": fmt, "median_rgba": med}


def packing_diff(cand: dict, ref: dict) -> list:
    """What differs from the native packing: the format, DXT5nm's fixed R 255 / B 0, the ORM alpha level."""
    bad = []
    if cand["format"] != ref["format"]:
        bad.append("%s format %d, native %d" % (cand["kind"], cand["format"], ref["format"]))
    c, r = cand["median_rgba"], ref["median_rgba"]
    if cand["kind"] == "nrm" and (abs(c[0] - r[0]) > 8 or abs(c[2] - r[2]) > 8):
        bad.append("nrm R/B medians %d/%d, native %d/%d (DXT5nm: R 255, G y, B 0, A x)" % (c[0], c[2], r[0], r[2]))
    if cand["kind"] == "orm" and abs(c[3] - r[3]) > 16:
        bad.append("orm alpha (specular level) median %d, native %d" % (c[3], r[3]))
    return bad


def _casc():
    from assetkit.view import casc
    return casc.from_site()


def ref_textures(name: str, root=None) -> dict:
    """{set stem: {kind: path}} of a native monster's HD textures (alb, nrm, orm), from its unit json's dependencies."""
    root = root or _casc()

    def find(logical):
        if hasattr(root, "find"):
            return root.find(logical)
        hit = root.resolve(logical)
        return hit.path if hit else None

    unit = find("data/hd/character/enemy/%s.json" % name)
    if unit is None:
        raise SystemExit("no native unit %s (data/hd/character/enemy/%s.json) in the reference roots" % (name, name))
    sets = {}
    for d in json.loads(Path(unit).read_text(encoding="utf-8"))["dependencies"].get("textures", []):
        stem = Path(d["path"]).stem
        base, _, kind = stem.rpartition("_")
        if kind.lower() in KINDS and "/enemy/" in d["path"]:
            p = find(d["path"])
            if p is not None:
                sets.setdefault(base, {})[kind.lower()] = Path(p)
    return sets


def read_tex(path, most=512):
    """(format, uint8 RGBA) of a .texture (its largest mip no wider than `most`) or (None, RGBA) of an image file."""
    from PIL import Image
    path = Path(path)
    if path.suffix.lower() == ".texture":
        from assetkit.formats import d2r_texture
        data = path.read_bytes()
        return d2r_texture.parse_texture(data)[0], d2r_texture.small_mip(data, most)
    im = Image.open(path).convert("RGBA")
    im.thumbnail((most, most))
    return None, np.asarray(im)


def ref_measure(names, root=None) -> dict:
    """The reference monsters' maps measured per set and pooled, plus their channel packing (per kind, first set)."""
    sets, pool_a, pool_o, pack = {}, [], [], {}
    for name in names:
        for stem, k in ref_textures(name, root).items():
            if "alb" not in k or "orm" not in k:
                continue
            fa, a = read_tex(k["alb"])
            fo, o = read_tex(k["orm"])
            o = fit(o, a.shape[:2])
            sets["%s/%s" % (name, stem)] = measure(a / 255.0, o / 255.0)
            pool_a.append((a / 255.0).reshape(-1, 4)); pool_o.append((o / 255.0).reshape(-1, 4))
            pack.setdefault("alb", packing("alb", fa, a)); pack.setdefault("orm", packing("orm", fo, o))
            if "nrm" in k and "nrm" not in pack:
                fn, n = read_tex(k["nrm"])
                pack["nrm"] = packing("nrm", fn, n)
    if not sets:
        raise SystemExit("no albedo + ORM set found for %s" % ",".join(names))
    pooled = measure(np.concatenate(pool_a)[None], np.concatenate(pool_o)[None])
    return {"names": list(names), "sets": sets, "pooled": pooled, "packing": pack}


def recalibrate(alb, ao, rough, metal, ref: dict, rough_floor=None, metal_rough=0.40, metal_band=(0.45, 0.75),
                metal_lum=None, occ_floor=None):
    """ORM (h, w, 3, 0..1) pulled into the reference's ranges from the generator's baked AO, roughness and metal:
    - metal only where the generator marks metal (smoothstep over metal_band) AND the albedo is light enough to read as metal
      (smoothstep over metal_lum, by default a third to nine tenths of the reference's metal albedo L): a dark metal texel
      shows only the dim game environment, so it stays dielectric and the scene light reaches it;
    - roughness of non-metals at least rough_floor (default the reference's non-metal roughness p10), metal at metal_rough;
    - occlusion lifted: occ_floor + (1 - occ_floor) x AO, occ_floor by default putting the candidate's median on the
      reference's. Returns (orm, settings used)."""
    lum = luma(alb)
    cov = np.asarray(alb)[..., :3].max(-1) > 0.004
    ao, rough, metal = (fit(x, cov.shape) for x in (ao, rough, metal))
    ao = np.where(ao <= 0, 1.0, ao)                      # unbaked texels (outside every chart) are open, not black
    pooled = ref["pooled"]
    if rough_floor is None:
        rough_floor = pooled["nonmetal_roughness"]["p10"] or pooled["roughness"]["p10"]
    if metal_lum is None:
        ml = pooled.get("metal_albedo_L") or 0.45       # shortcut: no metal in the reference -> 0.45 (skeleton armour), pass --metal-lum
        metal_lum = (ml / 3, ml * 0.9)
    if occ_floor is None:
        a50, r50 = float(np.median(ao[cov])) if cov.any() else 1.0, pooled["occlusion"]["p50"]
        occ_floor = float(np.clip((r50 - a50) / max(1 - a50, 1e-3), 0, 0.9))
    met = smooth(metal, *metal_band) * smooth(lum, *metal_lum)
    r = np.maximum(rough, rough_floor * (1 - met) + metal_rough * met)
    occ = occ_floor + (1 - occ_floor) * ao
    used = {"rough_floor": round(float(rough_floor), 3), "metal_rough": metal_rough, "metal_band": list(metal_band),
            "metal_lum": [round(float(x), 3) for x in metal_lum], "occ_floor": round(occ_floor, 3),
            "specular": round((pooled["spec_alpha"] or {}).get("p50", 255) / 255, 3)}
    return np.dstack([occ, r, met]).astype(np.float32), used


def _img(path, mode="RGB"):
    """An image file or a .texture (its full mip 0) in 0..1: RGB, RGBA or L (a .texture's L is its R channel)."""
    if Path(path).suffix.lower() == ".texture":
        px = read_tex(path, 1 << 14)[1].astype(np.float32) / 255
        return {"RGB": px[..., :3], "RGBA": px, "L": px[..., 0]}[mode]
    from PIL import Image
    return np.asarray(Image.open(path).convert(mode)).astype(np.float32) / 255


def cmd_calib(a):
    ref = ref_measure(a.ref.split(","))
    rep = {"reference": ref}
    print("reference %s pooled: %s" % (a.ref, json.dumps({k: ref["pooled"][k] for k in ("albedo_L", "roughness", "occlusion", "metal", "spec_alpha")})))
    if a.albedo:
        cand = {}
        alb = _img(a.albedo)
        # a PNG ORM has no specular level (monster.json "specular" sets it at export); a .texture's alpha is measured
        orm = _img(a.orm, "RGBA" if Path(a.orm).suffix.lower() == ".texture" else "RGB") if a.orm else None
        cand["measure"] = measure(alb, orm)
        tex = [(k, p) for k, p in (("alb", a.albedo), ("orm", a.orm), ("nrm", a.normal)) if p and Path(p).suffix.lower() == ".texture"]
        bad = [x for k, p in tex if k in ref["packing"] for x in packing_diff(packing(k, *read_tex(p)), ref["packing"][k])]
        cand["packing"] = (bad or ["matches"]) if tex else ["not checked (PNG inputs; give the stage's .texture files)"]
        rep["candidate"] = cand
        m, r = cand["measure"], ref["pooled"]
        for k in ("albedo_L", "occlusion", "roughness", "metal"):
            if k in m:
                print("%-10s candidate p10/p50/p90 %s   reference %s" % (k, _fmt(m[k]), _fmt(r[k])))
        print("packing:", "; ".join(cand["packing"]))
    if a.recal:
        need = [x for x in ("albedo", "gen_ao", "gen_rough", "gen_metal", "out") if not getattr(a, x)]
        if need:
            raise SystemExit("--recal needs --" + ", --".join(n.replace("_", "-") for n in need))
        orm, used = recalibrate(_img(a.albedo), _img(a.gen_ao, "L"), _img(a.gen_rough, "L"), _img(a.gen_metal, "L"), ref,
                                a.rough_floor, a.metal_rough, _pair(a.metal_band), _pair(a.metal_lum) if a.metal_lum else None,
                                a.occ_floor)
        from PIL import Image
        Image.fromarray((orm.clip(0, 1) * 255 + .5).astype(np.uint8)).save(a.out)
        rep["recal"] = {"out": a.out, "settings": used, "after": measure(_img(a.albedo), orm)}
        print("recal -> %s %s; set monster.json \"specular\": %s (native ORM alpha)" % (a.out, json.dumps(used), used["specular"]))
    if a.json:
        Path(a.json).write_text(json.dumps(rep, indent=1), encoding="utf-8")
    return rep


def _fmt(d):
    return "/".join("-" if d[k] is None else "%.2f" % d[k] for k in ("p10", "p50", "p90"))


def _pair(s):
    x, y = (float(v) for v in s.split(","))
    return x, y


# ---------------------------------------------------------------- renders (luminance compare, head check)
def render(asset, out: Path, name: str, roots=(), dir64="0,16,32,48", scale=1.0, bg="transparent", rig="game", size="300x300",
           casc_fallback=True):
    """assetkit.view render of one asset over `roots`, with optional CASC fallback; returns {dir64: RGBA uint8}."""
    cmd = [sys.executable, "-m", "assetkit.view", "render", asset, "--dir64", dir64, "--scale", str(scale), "--rig", rig,
           "--bg", bg, "--size", size, "--out", str(out), "--name", name]
    for r in [*roots, *(["casc"] if casc_fallback else [])]:
        cmd += ["--root", str(r)]
    from assetkit.monster3d import common
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=common.child_env())
    if r.returncode:
        raise RuntimeError("assetkit.view render failed:\n" + (r.stderr or r.stdout)[-1500:])
    from PIL import Image
    return {int(d): np.asarray(Image.open(out / ("%s_d%02d.png" % (name, int(d)))).convert("RGBA")) for d in dir64.split(",")}


def figure_luma(rgb_on_bg, alpha) -> dict:
    """Mean luminance of the figure pixels (alpha > 0 in the transparent render) and of the whole crop, both from the
    render on the chosen background (0..255 RGB)."""
    L = luma(np.asarray(rgb_on_bg, np.float32)[..., :3] / 255)
    fig = np.asarray(alpha) > 0
    return {"figure": round(float(L[fig].mean()), 4) if fig.any() else None, "crop": round(float(L.mean()), 4),
            "figure_px": int(fig.sum())}


def _unit(a):
    if a.asset:
        return a.asset
    from assetkit.monster3d import common
    return "data/" + common.UNIT_JSON


def cmd_lumcmp(a):
    rep = {"settings": {"dir64": a.dir64, "scale": a.scale, "bg": a.bg, "rig": "game", "size": a.size}}
    out = Path(a.out or tempfile.mkdtemp(prefix="lumcmp"))
    for who, asset, roots in (("candidate", _unit(a), a.root), ("reference", "data/hd/character/enemy/%s.json" % a.ref, [])):
        on = render(asset, out, who, roots, a.dir64, a.scale, a.bg, size=a.size)
        cut = render(asset, out, who + "_mask", roots, a.dir64, a.scale, "transparent", size=a.size)
        per = {d: figure_luma(on[d], cut[d][..., 3]) for d in on}
        figs = [v["figure"] for v in per.values() if v["figure"] is not None]
        rep[who] = {"per_dir64": per, "figure": round(float(np.mean(figs)), 4) if figs else None,
                    "crop": round(float(np.mean([v["crop"] for v in per.values()])), 4)}
    c, r = rep["candidate"], rep["reference"]
    rep["figure_ratio"] = round(c["figure"] / r["figure"], 3) if c["figure"] and r["figure"] else None
    print("figure luminance candidate %.3f reference %.3f (x%s); whole crop %.3f vs %.3f; renders in %s"
          % (c["figure"] or 0, r["figure"] or 0, rep["figure_ratio"], c["crop"], r["crop"], out))
    if a.json:
        Path(a.json).write_text(json.dumps(rep, indent=1), encoding="utf-8")
    return rep


SKIN_DEFAULTS = {"pale_L": 0.55, "pale_sat": 0.25, "skin_hue": (5.0, 50.0), "skin_sat": (0.15, 0.65), "skin_val": (0.35, 0.97)}


def pale_or_skin(rgb, t=SKIN_DEFAULTS):
    """Mask of pale (light, unsaturated: bone, bare skull) or skin-tone (warm hue, R > G > B) pixels, RGB 0..1."""
    rgb = np.asarray(rgb, np.float32)[..., :3]
    mx, mn = rgb.max(-1), rgb.min(-1)
    sat = (mx - mn) / np.maximum(mx, 1e-4)
    R, G, B = np.moveaxis(rgb, -1, 0)
    d = np.maximum(mx - mn, 1e-4)
    hue = np.where(mx == R, (60 * (G - B) / d) % 360, np.where(mx == G, 60 * (B - R) / d + 120, 60 * (R - G) / d + 240))
    pale = (luma(rgb) >= t["pale_L"]) & (sat <= t["pale_sat"])
    skin = (R >= G) & (G >= B) & (hue >= t["skin_hue"][0]) & (hue <= t["skin_hue"][1]) & (sat >= t["skin_sat"][0]) \
        & (sat <= t["skin_sat"][1]) & (mx >= t["skin_val"][0]) & (mx <= t["skin_val"][1])
    return pale | skin


def head_region(alpha, top=0.18, box=None):
    """The crown / helmet region: an explicit pixel box, else the top `top` share of the figure's height, figure pixels only."""
    fig = np.asarray(alpha) > 0
    m = np.zeros_like(fig)
    if box:
        x0, y0, x1, y1 = box
        m[y0:y1, x0:x1] = True
    elif fig.any():
        ys = np.nonzero(fig.any(1))[0]
        m[ys[0]:ys[0] + max(1, int(round((ys[-1] - ys[0] + 1) * top)))] = True
    return m & fig


def cmd_headcheck(a):
    out = Path(a.out or tempfile.mkdtemp(prefix="headcheck"))
    imgs = render(_unit(a), out, "head", a.root, a.dir64, a.scale, "transparent", size=a.size)
    box = [int(v) for v in a.box.split(",")] if a.box else None
    from PIL import Image
    rep, worst = {"per_dir64": {}}, 0.0
    for d, px in imgs.items():
        reg = head_region(px[..., 3], a.top, box)
        hit = reg & pale_or_skin(px[..., :3] / 255.0)
        frac = float(hit.sum() / max(reg.sum(), 1))
        worst = max(worst, frac)
        ov = px.copy(); ov[reg & ~hit, :3] = (ov[reg & ~hit, :3] * 0.6 + np.array([0, 80, 160]) * 0.4).astype(np.uint8)
        ov[hit] = (255, 0, 255, 255)
        p = out / ("head_flag_d%02d.png" % d)
        Image.fromarray(ov).save(p)
        rep["per_dir64"][d] = {"region_px": int(reg.sum()), "flagged_px": int(hit.sum()), "flagged_frac": round(frac, 4), "overlay": str(p)}
    rep["worst_frac"] = round(worst, 4)
    rep["flag"] = worst > a.max_frac
    print("head check: worst flagged share %.3f (limit %.3f) -> %s; overlays (magenta = flagged) in %s"
          % (worst, a.max_frac, "FLAG: pale or skin-tone pixels in the head region, fix by hand" if rep["flag"] else "ok", out))
    if a.json:
        Path(a.json).write_text(json.dumps(rep, indent=1), encoding="utf-8")
    return rep


# ---------------------------------------------------------------- albedo lift
def knee(x, k):
    """Identity below k, then a soft shoulder that approaches 1 without reaching it (no clipped highlight)."""
    return np.where(x < k, x, k + (1 - k) * (1 - np.exp(-(x - k) / (1 - k))))


def lift(rgb, factor, k=0.85):
    """Every texel's RGB scaled by one factor (hue and detail kept); its brightest channel runs through the knee."""
    rgb = np.asarray(rgb, np.float32)
    m = rgb.max(-1, keepdims=True)
    return rgb * (knee(m * factor, k) / np.maximum(m, 1e-6))


def cmd_place(a):
    """Rigid ICP of a separately generated part onto the matching region of the body: a transform file (s, R, t with
    body = s R part + t) the artist adjusts by hand. It prints the residual; it decides nothing."""
    from assetkit.monster3d import place
    part, body = place.load_vertices(a.part), place.load_vertices(a.body)
    if a.box:
        b = np.array([float(x) for x in a.box.split(",")]).reshape(2, 3)
        body = body[np.all((body >= b.min(0)) & (body <= b.max(0)), axis=1)]
        if len(body) < 10:
            raise SystemExit("place: fewer than 10 body vertices inside --box")
    init = None
    if a.init:
        with np.load(a.init) as z:
            init = (float(z["s"]), z["R"], z["t"])
    s, R, t, rep = place.icp(part, body, a.iters, not a.no_scale, init)
    np.savez(a.out, s=s, R=R, t=t)
    rep.update(out=a.out, R=np.round(R, 5).tolist(), t=np.round(t, 5).tolist())
    if a.json:
        Path(a.json).write_text(json.dumps(rep, indent=1), encoding="utf-8")
    print("place: scale %.4f, residual median %.4f p90 %.4f -> %s" % (s, rep["median"], rep["p90"], a.out))


def concept_luma(paths, tol=40) -> float:
    """Median Rec. 709 L (0..1) of the figure on concept sheets: the pixels unlike the sheet's corner (its background)."""
    vals = []
    for p in paths:
        c = _img(p)
        vals.append(luma(c)[np.abs(c - c[0, 0]).sum(-1) > tol / 255])
    return float(np.median(np.concatenate(vals)))


def _from_base(p: Path, tag: str):
    """Open the saved base and return its path and the mark path. If the tool last wrote the input, reuse its
    base to avoid compounding edits. For lift, undo a known tint first to recover the latest bake or lift output.
    """
    from PIL import Image
    base = p.with_name(p.stem + "." + tag + p.suffix)
    mark = p.with_name(p.stem + "." + ("lift" if tag == "base" else "tint") + ".json")
    previous = json.loads(mark.read_text(encoding="utf-8")).get("out_sha256") if mark.is_file() else None
    source, source_sha = p, _sha(p)
    if tag == "base" and source_sha != previous:
        tint_mark = p.with_name(p.stem + ".tint.json")
        tint_base = p.with_name(p.stem + ".tintbase" + p.suffix)
        if (tint_base.is_file() and tint_mark.is_file()
                and source_sha == json.loads(tint_mark.read_text(encoding="utf-8")).get("out_sha256")):
            source, source_sha = tint_base, _sha(tint_base)
    if not base.is_file() or source_sha != previous:
        shutil.copy2(source, base)
    return Image.open(base), base, mark


def _save_rgb(p: Path, im, out, mark: Path, info: dict):
    from PIL import Image
    alpha = im.getchannel("A") if "A" in im.getbands() else None
    o = Image.fromarray((np.clip(out, 0, 1) * 255 + .5).astype(np.uint8))
    if alpha is not None:
        o.putalpha(alpha)
    o.save(p)
    mark.write_text(json.dumps({"out_sha256": _sha(p), **info}), encoding="utf-8")


def cmd_lift(a):
    if (a.factor is None) == (not a.to_concept):
        raise SystemExit("lift: give --factor or --to-concept")
    target = concept_luma(a.to_concept.split(",")) if a.to_concept else None
    for p in map(Path, a.images):
        im, base, mark = _from_base(p, "base")
        c = np.asarray(im.convert("RGB")).astype(np.float32) / 255
        cov = c.max(-1) > 0.01
        f = a.factor if target is None else target / max(float(np.median(luma(c)[cov])), 1e-3)
        out = lift(c, f, a.knee)
        _save_rgb(p, im, out, mark, {"factor": round(f, 4), "knee": a.knee, "to_concept": a.to_concept})
        print("%s: factor %.3f, L median %.3f -> %.3f, clipped texels %d (base %s)" % (
            p.name, f, np.median(luma(c)[cov]), np.median(luma(out)[cov]), int((out >= 0.999).any(-1).sum()), base.name))


def role_mask(lod: dict, chains: list, role: str | None, size, material=None, *, bones=(), reject_tiled=False):
    """Texels (h, w bool) of the triangles skinned mostly (> half their weight) to a rig chain role ("wing", or
    "wing_L" for one side) in an export LOD (lod*.npz: uv with row = v x height, tris, mat, bones, bone_idx, weights);
    `material` limits it to one material's triangles (its texture set). With no role, use all selected material triangles."""
    from PIL import Image, ImageDraw
    T = np.asarray(lod["tris"])
    sel = np.ones(len(T), dtype=bool)
    if role is not None or bones:
        idx = {str(n): i for i, n in enumerate(lod["bones"])}
        if bones:
            missing = set(bones) - idx.keys()
            if missing:
                raise SystemExit("material: unknown export bones: %s" % ", ".join(sorted(missing)))
            want = {idx[b] for b in bones}
        else:
            want = {idx[b] for c in chains if role in (c["role"], "%s_%s" % (c["role"], c.get("side")))
                    for b in c["bones"] if b in idx}
            if not want:
                raise SystemExit("no chain of role %s in the rig" % role)
        share = (np.asarray(lod["weights"]) * np.isin(lod["bone_idx"], list(want))).sum(1)
        sel = share[T].mean(1) > 0.5
    if material is not None:
        names = [str(n) for n in lod["materials"]]
        if material not in names:
            raise SystemExit("material %s not in %s" % (material, names))
        sel &= np.asarray(lod["mat"]) == names.index(material)
    w, h = size
    im = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(im)
    triangles = np.asarray(lod["uv"])[T[sel]]
    if reject_tiled and (not np.isfinite(triangles).all() or ((triangles < 0) | (triangles > 1)).any()):
        raise SystemExit("material: selected UVs must lie in 0..1. Repack the selected charts or profile the complete texture set.")
    for uv in triangles:
        d.polygon([(float(u * w), float(v * h)) for u, v in uv], fill=255)
    return np.asarray(im) > 0


def tint(rgb, mask, colour, mix=0.75):
    """`rgb` (0..1) with the `mask` texels pulled `mix` of the way to `colour` (0..1 RGB) shaded by their own
    luminance about its median there, so folds and veins stay: a generated part painted the wrong colour (#570:
    Lucion's wing membranes came out grey where the concept has dark red)."""
    rgb = np.asarray(rgb, np.float32)
    m = mask & (rgb.max(-1) > 0.004)
    if not m.any():
        return rgb.copy()
    L = luma(rgb)
    t = np.asarray(colour, np.float32) * np.clip(L / max(float(np.median(L[m])), 1e-3), 0.4, 1.8)[..., None]
    out = rgb.copy()
    out[m] = (1 - mix) * rgb[m] + mix * t[m]
    return out


def cmd_tint(a):
    lod = dict(np.load(a.lod))
    chains = json.loads(Path(a.classification).read_text(encoding="utf-8"))["chains"]
    p = Path(a.image)
    im, base, mark = _from_base(p, "tintbase")
    c = np.asarray(im.convert("RGB")).astype(np.float32) / 255
    out, info = c, {}
    for spec in a.role:
        role, hexc = spec.split("=")
        col = [int(hexc.lstrip("#")[k:k + 2], 16) / 255 for k in (0, 2, 4)]
        m = role_mask(lod, chains, role, im.size, a.material)
        out = tint(out, m, col, a.mix)
        info[role] = {"colour": hexc, "texels": int(m.sum())}
        print("%s: %s -> #%s on %d texels (base %s)" % (p.name, role, hexc.lstrip("#"), int(m.sum()), base.name))
    _save_rgb(p, im, out, mark, {"roles": info, "mix": a.mix, "material": a.material})


def _sha(p) -> str:
    import hashlib
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


# ---------------------------------------------------------------- material diagnostics
def material_profile(alb, orm, mask=None):
    lum = luma(alb)
    coverage = mask if mask is not None else alb.max(-1) > 0.004
    edges = np.concatenate([
        np.abs(np.diff(lum, axis=0))[coverage[:-1] & coverage[1:]],
        np.abs(np.diff(lum, axis=1))[coverage[:, :-1] & coverage[:, 1:]],
    ])
    result = measure(alb, orm, coverage)
    result["size"] = list(lum.shape[::-1])
    result["albedo_neighbor_L_delta_mean"] = round(float(edges.mean()), 5) if edges.size else None
    result["black_texel_share"] = round(float((alb[mask].max(-1) == 0).mean()), 5) if mask is not None and mask.any() else None
    return result


def material_advice(stats, native, bake, nonmetal):
    if not stats["texels"]:
        return ["No covered texels. Check the export, material and UV selection."]
    advice = []
    if stats["black_texel_share"]:
        advice.append("Inspect black texels in the selected UV area against the source bake. Check projection rays, cage and UV seams before painting.")
    if native["texels"] and stats["albedo_L"]["p10"] < native["albedo_L"]["p10"]:
        advice.append("The low albedo tail is darker than the chosen native set. If the matched view loses form, inspect shadowed texels on this part.")
    if native["texels"] and stats["occlusion"]["p10"] < native["occlusion"]["p10"]:
        advice.append("The low AO tail is darker than the chosen native set. Check whether the part's occlusion adds useful contact shading in the lit view.")
    if (nonmetal and native["texels"] and stats["metal_share"] > native["metal_share"]
            and stats["roughness"]["p50"] < native["roughness"]["p50"]):
        advice.append("More texels are packed as metal and median roughness is lower than the native set. Inspect the intended nonmetal locally in both maps.")
    detail = "albedo_neighbor_L_delta_mean"
    if (bake and stats["size"] == bake["size"] and stats[detail] is not None
            and bake[detail] is not None and stats[detail] < bake[detail]):
        advice.append("Adjacent albedo texels vary less than in the same-size PBR bake. Check this part for lost detail at export and game scale.")
    return advice


def _material_tiles(alb, channels, mask):
    from PIL import Image

    keep = mask if mask is not None else np.ones(alb.shape[:2], dtype=bool)
    y, x = keep.nonzero()
    if not len(x):
        return [None] * 4
    box = np.s_[y.min():y.max() + 1, x.min():x.max() + 1]
    alpha = keep[box]
    cells = []
    for pixels in (alb, *channels):
        if pixels is None:
            cells.append(None)
            continue
        crop = pixels[box]
        if crop.ndim == 2:
            crop = np.repeat(crop[..., None], 3, axis=-1)
        im = Image.fromarray(np.round(np.dstack((crop, alpha)) * 255).astype(np.uint8))
        im.thumbnail((320, 320), Image.Resampling.NEAREST)
        cells.append(np.asarray(im))
    return cells


def _crop_box(value):
    try:
        x0, y0, x1, y1 = (int(v) for v in value.split(","))
        if 0 <= x0 < x1 and 0 <= y0 < y1:
            return x0, y0, x1, y1
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("expected x0,y0,x1,y1 with nonnegative origin and positive width and height")


def _read_orm(path):
    from PIL import Image
    from assetkit.formats import d2r_texture

    path = Path(path)
    if path.suffix.lower() == ".texture":
        fmt, w, h, mips = d2r_texture.parse_texture(path.read_bytes())
        if fmt == d2r_texture.FMT_RGBA8 or (fmt in d2r_texture.BCN and fmt != d2r_texture.FMT_BC4):
            return d2r_texture.decode(fmt, w, h, mips[0]).astype(np.float32) / 255
    else:
        with Image.open(path) as im:
            if im.mode in ("RGB", "RGBA"):
                return np.asarray(im, dtype=np.float32) / 255
    raise SystemExit("material: %s needs separate RGB channels for occlusion, roughness and metal" % path.name)


def _material_binding(unit, fs, alb, orm):
    """Check the measured pair and any declared textures missing from the visible groups."""
    expected = {"AlbedoTexture": Path(alb).resolve(), "ORMTexture": Path(orm).resolve()}
    matched = False
    missing = set()
    for part in unit.parts:
        if part.track_only:
            continue
        for mesh, loaded in zip(part.meshes, part.mesh_textures):
            groups = mesh.groups or [(0, len(mesh.tris), mesh.maps, {})]
            for (_, count, declared, _), own in zip(groups, loaded):
                if not count:
                    continue
                missing.update((usage, path) for usage, path in declared.items() if usage not in own)
                if not matched:
                    bound = {usage: fs.resolve(tex.logical).path.resolve() for usage, tex in own.items() if usage in expected}
                    matched = bound == expected
    if not matched:
        return "The supplied packed albedo and ORM did not bind as a pair on any rendered material group."
    if missing:
        maps = ", ".join("%s (%s)" % item for item in sorted(missing))
        return "Drawn material groups are missing declared textures: %s. The renderer may substitute fallback textures." % maps
    return None


def _material_views(a, out, inputs):
    from assetkit.view import scene, sheets, vfs
    from assetkit.view.cli import parse_size

    ref_asset = "data/hd/character/enemy/%s.json" % a.ref
    versions = [("before", _unit(a), a.root), ("native", ref_asset, [])]
    if a.after_root:
        versions.insert(1, ("after", _unit(a), a.after_root))
    cells, labels, results, incomplete = [], [], {}, {}
    directions = [int(d) for d in a.dir64.split(",")]
    for version, asset, roots in versions:
        box = (a.ref_box or a.box) if version == "native" else a.box
        roots = [*roots, *a.ref_root]
        fs = vfs.Layered(vfs.parse_roots(roots if a.ref_root else [*roots, "casc"]))
        gap = _material_binding(scene.load_unit(fs, asset), fs, *inputs[version])
        if gap:
            incomplete[version] = gap
            print("%s preview omitted: %s" % (version, gap))
            w, h = (box[2] - box[0], box[3] - box[1]) if box else parse_size(a.size)
            cells.extend([np.zeros((h, w, 4), np.uint8)] * len(directions))
            labels.extend("%s d%02d unavailable" % (version, direction) for direction in directions)
            continue
        images = render(asset, out / version, version, roots, a.dir64, a.scale, size=a.size,
                        casc_fallback=not a.ref_root)
        results[version] = {}
        for direction, image in images.items():
            if box:
                x0, y0, x1, y1 = box
                if x1 > image.shape[1] or y1 > image.shape[0]:
                    raise SystemExit("material: focus box lies outside the rendered image")
                image = image[y0:y1, x0:x1]
            alpha = image[..., 3]
            result = figure_luma(sheets.over(image), alpha)
            result["figure_L"] = pct(luma(image[..., :3] / 255)[alpha > 0])
            results[version][direction] = result
            cells.append(image)
            labels.append("%s d%02d" % (version, direction))
    sheets.grid(cells, len(directions), labels=labels, cell_bg=sheets.BG).save(out / "material_views.png")
    return results, incomplete


def cmd_material(a):
    from assetkit.view import sheets, vfs

    if bool(a.lod) != bool(a.material) or bool(a.role) != bool(a.classification) or ((a.role or a.bones) and not a.lod):
        raise SystemExit("material: use --lod with --material and add --role with --classification for a rig part")
    if bool(a.after_albedo) != bool(a.after_orm) or bool(a.after_root) != bool(a.after_albedo and not a.maps_only):
        raise SystemExit("material: after needs both --after-albedo and --after-orm, plus --after-root for renders")
    if not a.maps_only and not a.root:
        raise SystemExit("material: give a candidate --root for views, or use --maps-only")
    if a.ref_box and (not a.box or tuple(np.subtract(a.ref_box[2:], a.ref_box[:2])) != tuple(np.subtract(a.box[2:], a.box[:2]))):
        raise SystemExit("material: --ref-box needs a same-size --box")
    if a.bake_set < 0 or (a.bake_set and not a.bake):
        raise SystemExit("material: --bake-set needs --bake and a nonnegative material index")

    ref_root = vfs.Layered(vfs.parse_roots(a.ref_root)) if a.ref_root else None
    sets = ref_textures(a.ref, ref_root)
    native = sets.get(a.ref_set, {})
    if not {"alb", "orm"} <= native.keys():
        raise SystemExit("material: native set %s needs albedo and ORM. Available sets: %s" % (a.ref_set, ", ".join(sets)))
    lod = None
    if a.lod:
        with np.load(a.lod) as data:
            lod = dict(data)
    chains = json.loads(Path(a.classification).read_text(encoding="utf-8"))["chains"] if a.classification else []
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    bones = [b.strip() for b in a.bones.split(",")] if a.bones else []
    report = {"selection": {"material": a.material, "role": a.role, "bones": bones, "nonmetal": a.nonmetal,
                            "native_unit": a.ref, "native_texture_set": a.ref_set},
              "maps": {}}
    rows, tiles, inputs = [], [], {}

    def selection(alb):
        if lod is not None:
            return role_mask(lod, chains, a.role, alb.shape[:2][::-1], a.material, bones=bones, reject_tiled=True)

    for version, alb_path, orm_path in (("before", a.albedo, a.orm), ("after", a.after_albedo, a.after_orm),
                                        ("native", native["alb"], native["orm"])):
        if alb_path is None:
            continue
        alb = _img(alb_path)
        orm = _read_orm(orm_path)
        inputs[version] = (alb_path, orm_path)
        mask = selection(alb) if version != "native" else None
        report["maps"][version] = {
            **material_profile(alb, orm, mask),
            "inputs": {k: {"name": Path(p).name, "sha256": _sha(p)}
                       for k, p in (("albedo", alb_path), ("orm", orm_path))},
            "coverage": "export UV selection" if mask is not None else "nonblack texels in complete set",
        }
        rows.append(version)
        tiles.extend(_material_tiles(alb, np.moveaxis(fit(orm, alb.shape[:2]), -1, 0)[:3], mask))

    if a.bake:
        prefix = "set%d_" % a.bake_set if a.bake_set else ""
        files = [Path(a.bake) / (prefix + kind + ".png") for kind in ("albedo", "roughness", "metal")]
        alb = _img(files[0])
        mask = selection(alb)
        rough, metal = (fit(_img(path, "L"), alb.shape[:2]) for path in files[1:])
        stats = material_profile(alb, None, mask)
        coverage = mask if mask is not None else alb.max(-1) > 0.004
        report["maps"]["bake"] = {**stats, "roughness": pct(rough[coverage]), "metal": pct(metal[coverage]),
                                  "inputs": {path.name: _sha(path) for path in files}}
        rows.append("bake")
        tiles.extend(_material_tiles(alb, (None, rough, metal), mask))

    maps = report["maps"]
    for version in ("before", "after"):
        if version in maps:
            maps[version]["advice"] = material_advice(maps[version], maps["native"], maps.get("bake"), a.nonmetal)
    if any(tile is not None for tile in tiles):
        sheets.grid(tiles, 4, row_labels=rows, col_labels=["Albedo", "AO", "Roughness", "Metal"]).save(out / "material_maps.png")
    if not a.maps_only:
        report["render_settings"] = {"dir64": a.dir64, "scale": a.scale, "size": a.size, "rig": "game",
                                     "box": a.box, "native_box": a.ref_box or a.box}
        report["views"], report["incomplete_views"] = _material_views(a, out, inputs)
    (out / "material.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("Material diagnostics in %s" % out)
    return report


# ---------------------------------------------------------------- Blender tools
def trim_hops(W, names, parent: dict, K: int, limb_words=LIMB_WORDS, rows=None) -> int:
    """`weights --max-hops K` on a weight matrix W (vertices x groups, column j the group `names[j]`), in place: weights on
    bones more than K hops from the vertex's main bone are dropped and the row renormalised. `weights` runs it again after
    --smooth, whose passes spread weight back onto far bones (an arm onto the robe beside it). rows: the vertices to trim
    (default all). Returns how many rows lost a weight."""
    n = 0
    for i in (range(len(W)) if rows is None else rows):
        nz = np.flatnonzero(W[i])
        if len(nz) < 2:
            continue
        main = names[nz[np.argmax(W[i, nz])]]
        far = [j for j in nz if main in parent and names[j] in parent and hops(main, names[j], parent, limb_words) > K]
        if far:
            W[i, far] = 0
            W[i] /= max(W[i].sum(), 1e-9)
            n += 1
    return n


def hops(x: str, y: str, parent: dict, limb_words=LIMB_WORDS) -> int:
    """Steps between bones x and y through their nearest common ancestor; 0 unless one of them is a limb bone (spine,
    neck and head bones move together in the clips, so they never count). parent: bone -> parent bone or None."""
    if not any(w in n.lower() for n in (x, y) for w in limb_words):
        return 0

    def chain(n):
        out = []
        while n is not None:
            out.append(n); n = parent.get(n)
        return out
    cx, cy = chain(x), chain(y)
    com = next((n for n in cx if n in cy), None)
    return 99 if com is None else cx.index(com) + cy.index(com)


PATH_OPTS = ("--out", "--save", "--report", "--json")


def abs_paths(extra: list) -> list:
    """Path options made absolute: Blender does not run in the caller's folder, so a relative --out landed in the drive root."""
    out, it = [], iter(extra)
    for x in it:
        k, eq, v = x.partition("=")
        if k in PATH_OPTS and eq:
            out += [k, str(Path(v).resolve())]  # fidelity_bl.py reads separate option and value tokens
        elif x in PATH_OPTS:
            out += [x, str(Path(next(it)).resolve())]
        else:
            out.append(x)
    return out


def cmd_blender(a, sub, extra):
    from assetkit.monster3d.phases import _blender
    r = _blender(str(Path(a.blend).resolve()) if a.blend else None, "fidelity_bl.py", sub, *abs_paths(extra), ok=(0, 1))
    lines = [l for l in r.stdout.splitlines() if l.startswith("FID")]
    print("\n".join(lines) if lines else ((r.stderr or "") + r.stdout)[-1500:])
    return r.returncode


def main(argv=None):
    p = argparse.ArgumentParser(prog="assetkit.monster3d fidelity", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="cmd", required=True)
    c = s.add_parser("calib", help="material calibration against native monsters")
    c.add_argument("--ref", required=True, help="native monster unit name(s), comma list (skeleton1,mummy1)")
    c.add_argument("--albedo"); c.add_argument("--orm"); c.add_argument("--normal")
    c.add_argument("--recal", action="store_true", help="write a recalibrated ORM (needs --albedo, --gen-*, --out)")
    c.add_argument("--gen-ao"); c.add_argument("--gen-rough"); c.add_argument("--gen-metal"); c.add_argument("--out")
    c.add_argument("--rough-floor", type=float); c.add_argument("--metal-rough", type=float, default=0.40)
    c.add_argument("--metal-band", default="0.45,0.75"); c.add_argument("--metal-lum"); c.add_argument("--occ-floor", type=float)
    c.add_argument("--json")
    m = s.add_parser("material", help="advisory material statistics and matched before/after game-rig views")
    for opt in ("ref", "ref-set", "albedo", "orm", "out"):
        m.add_argument("--" + opt, required=True)
    for opt in ("asset", "lod", "material", "classification", "after-albedo", "after-orm", "bake"):
        m.add_argument("--" + opt)
    mask = m.add_mutually_exclusive_group()
    mask.add_argument("--role")
    mask.add_argument("--bones", help="comma-separated exact export bone names, for example Head,Jaw")
    for opt in ("root", "ref-root", "after-root"):
        m.add_argument("--" + opt, action="append", default=[])
    m.add_argument("--nonmetal", action="store_true", help="the selected part is intended to read as nonmetal")
    m.add_argument("--maps-only", action="store_true")
    m.add_argument("--bake-set", type=int, default=0, help="pbrbake material index (default 0)")
    m.add_argument("--dir64", default="0,16,32,48")
    m.add_argument("--size", default="300x300")
    m.add_argument("--scale", type=float, default=1.0)
    m.add_argument("--box", type=_crop_box); m.add_argument("--ref-box", type=_crop_box)
    for n, h in (("lumcmp", "figure and crop luminance, candidate vs reference"), ("headcheck", "pale / skin pixels in the head region")):
        r = s.add_parser(n, help=h)
        if n == "lumcmp":
            r.add_argument("--ref", required=True)
            r.add_argument("--bg", default="#202020")
        else:
            r.add_argument("--top", type=float, default=0.18); r.add_argument("--box")
            r.add_argument("--max-frac", type=float, default=0.02)
        r.add_argument("--root", action="append", default=[]); r.add_argument("--asset")
        r.add_argument("--dir64", default="0,16,32,48"); r.add_argument("--scale", type=float, default=1.0)
        r.add_argument("--size", default="300x300"); r.add_argument("--out"); r.add_argument("--json")
    li = s.add_parser("lift", help="opt-in uniform albedo lift with a soft highlight cap")
    li.add_argument("images", nargs="+"); li.add_argument("--factor", type=float)
    li.add_argument("--to-concept", help="concept sheet(s), comma list: the factor puts the albedo median on their figure's")
    li.add_argument("--knee", type=float, default=0.85)
    ti = s.add_parser("tint", help="tint the texels of a rig chain role (wing membranes) keeping their shading")
    ti.add_argument("image"); ti.add_argument("--lod", required=True, help="export/lod0.npz")
    ti.add_argument("--classification", required=True, help="rig/classification.json")
    ti.add_argument("--role", action="append", required=True, help="role=RRGGBB (wing=561e20), repeatable")
    ti.add_argument("--material", help="only this material's triangles (the image's texture set)")
    ti.add_argument("--mix", type=float, default=0.75)
    pl = s.add_parser("place", help="rigid ICP of a part onto the body region: a transform file")
    pl.add_argument("--part", required=True); pl.add_argument("--body", required=True); pl.add_argument("--out", required=True)
    pl.add_argument("--box", help="body region x0,y0,z0,x1,y1,z1"); pl.add_argument("--no-scale", action="store_true")
    pl.add_argument("--iters", type=int, default=60); pl.add_argument("--init"); pl.add_argument("--json")
    for n in ("islands", "weights", "grip", "gripframes", "colbake", "pbrbake"):
        b = s.add_parser(n, help="Blender: see docs/monster-fidelity-tools.md")
        b.add_argument("blend")
    a, extra = p.parse_known_args(argv)
    if a.cmd in ("islands", "weights", "grip", "gripframes", "colbake", "pbrbake"):
        return cmd_blender(a, a.cmd, extra)
    if extra:
        p.error("unknown arguments: %s" % " ".join(extra))
    {"calib": cmd_calib, "lumcmp": cmd_lumcmp, "headcheck": cmd_headcheck, "material": cmd_material,
     "lift": cmd_lift, "tint": cmd_tint, "place": cmd_place}[a.cmd](a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
