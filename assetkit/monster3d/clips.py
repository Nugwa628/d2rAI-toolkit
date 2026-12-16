"""Parametric clips for any skeleton (numpy-free, no Blender): the pure half of blender/clips_bl.py.

The rig fit's classification (rigfit.py, schema 1: chains with a role and a side, bones with a role) says what is a
limb, the axial chain, a tail or a wing; this module turns it, with the rest pose (parents and bone heads), into a rig
description, and a clip template (blender/clip_templates.json) into keyed poses at fractions of the clip:

  describe(cls, parents, heads)         -> rig: root, spine, neck, jaw, tails, limbs (upper/lower/end joints), posture, gait
  clip_keys(templates, rig, name, ...)  -> [(t, pose, ground)] with pose = {bone: {"rot": [(axis, deg)], "loc": (x, y, z)}}
  event_fraction(T, kind, modes, clip) -> where the contact / release key goes (a moved one is noted)

No bone name is read: a chain's order comes from the parents, its tip from the bone farthest from its root, and a
limb's joints skip a short root segment (a clavicle). A rotation is about a rest axis of the rig (the Blender side
turns it into the bone's own frame with M^-1 q M); a chain move is a tip total spread down the chain, so nothing
accumulates into a lift.
"""
import fnmatch
import json
import math
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parent / "blender" / "clip_templates.json"
SCHEMA = 1


def load_templates(path=None):
    return json.loads(Path(path or TEMPLATES).read_text(encoding="utf-8"))


# --- rig description ---------------------------------------------------------------------------------------------------

def _dist(a, b):
    return math.dist(a, b)


def _path(root, members, parents, heads):
    """The chain's main line from its root: at every fork the child whose subtree reaches farthest from the root;
    trailing bones that add (almost) no length (end markers, lids) are dropped."""
    kids = {}
    for b in members:
        p = parents.get(b)
        if p in members:
            kids.setdefault(p, []).append(b)

    def reach(b):
        return max([_dist(heads[b], heads[root])] + [reach(k) for k in kids.get(b, [])])
    out, b = [root], root
    while kids.get(b):
        b = max(kids[b], key=reach)
        out.append(b)
    seg = [_dist(heads[out[i]], heads[out[i + 1]]) for i in range(len(out) - 1)]
    if seg:
        ref = max(seg)
        while len(out) > 2 and seg[-1] < 0.12 * ref:
            out.pop()
            seg.pop()
    return out


def _joints(path, heads):
    """upper / lower / end bones of a limb: a short first segment (a clavicle) is skipped."""
    seg = [_dist(heads[path[i]], heads[path[i + 1]]) for i in range(len(path) - 1)]
    s = 0
    while len(seg) - s >= 3 and seg[s] < 0.35 * max(seg[s:]):
        s += 1
    names = ("upper", "lower", "end")
    return {n: path[s + i] for i, n in enumerate(names) if s + i < len(path)}


def describe(cls, parents, heads, present=None):
    """cls: classification.json; present: landmarks.json "chains" (a chain it marks absent stays at rest and is left out); parents {bone: parent or None}; heads {bone: (x, y, z)} at rest, Blender space (z up,
    forward -y, +x its left). Returns the rig description the poses are resolved on."""
    if cls.get("schema") != SCHEMA:
        raise ValueError("classification schema %r, expected %d" % (cls.get("schema"), SCHEMA))
    allh = list(heads.values())
    height = (max(h[2] for h in allh) - min(h[2] for h in allh)) or 1.0
    rig = {"height": height, "spine": [], "neck": [], "root": None, "jaw": None, "tails": [], "limbs": []}
    for ch in cls["chains"]:
        if present is not None and ch["role"] != "axial" and not present.get(ch["id"], {}).get("present", True):
            continue
        members = set(ch["bones"])
        path = _path(ch["root"], members, parents, heads)
        role = ch["role"]
        if role == "axial":
            rig["root"] = path[0]
            rest = path[1:]
            k = max(1, math.ceil(len(rest) / 3)) if len(rest) > 1 else 0
            rig["spine"], rig["neck"] = rest[:len(rest) - k], rest[len(rest) - k:]
            rig["axial"] = path
            rig["axial_members"] = members
        elif role == "tail":
            rig["tails"].append(path)
        elif role in ("arm", "leg", "wing"):
            x = heads[ch["root"]][0]
            side = ch.get("side") or "C"
            if side == "C":
                side = "L" if x >= 0 else "R"
            rig["limbs"].append({"role": role, "side": side, "root": ch["root"], "joints": _joints(path, heads),
                                 "y": heads[ch["root"]][1]})
    if rig["root"] is None:
        raise ValueError("classification has no axial chain")
    # the centre of gravity moves the whole body: every parentless bone (legs may hang off a root that is not the axial one)
    rig["cog"] = sorted((b for b, p in parents.items() if p is None), key=lambda b: b != rig["root"])
    # each cog bone turns about its own head; resolve shifts it so all turn together about the axial root's head
    rig["cog_arm"] = {b: [heads[rig["root"]][i] - heads[b][i] for i in range(3)] for b in rig["cog"]}
    # the jaw: a skin-weighted extra under the axial chain whose own parent is not such an extra (not the tongue)
    ex = [b for b, v in cls["bones"].items() if v["role"] == "extra" and v.get("weighted") and v.get("follows") == "axial_C"]
    ex = [b for b in ex if parents.get(b) not in ex and parents.get(b) in rig["axial_members"]]
    if ex:
        top = heads[rig["axial"][-1]]
        rig["jaw"] = min(ex, key=lambda b: _dist(heads[b], top))
    ax = rig["axial"]
    v = [heads[ax[-1]][i] - heads[ax[0]][i] for i in range(3)]
    legs = [l for l in rig["limbs"] if l["role"] == "leg"]
    rig["posture"] = "floating" if not legs else ("horizontal" if abs(v[2]) < math.hypot(v[0], v[1]) else "upright")
    ground = legs + ([l for l in rig["limbs"] if l["role"] == "arm"] if rig["posture"] == "horizontal" else [])
    rig["gait"] = ("floating" if not legs else "biped" if len(ground) <= 2 else
                   "quadruped" if len(ground) == 4 and rig["posture"] == "horizontal" else "many")
    rows = sorted({round(l["y"] / (0.05 * height)) for l in ground})
    for l in rig["limbs"]:
        l["row"] = rows.index(round(l["y"] / (0.05 * height))) if l in ground else None
    return rig


# --- poses -------------------------------------------------------------------------------------------------------------

def weights(kind, n):
    if n == 1:
        return [1.0]
    w = {"even": [1.0] * n, "tip": [(i + 1) ** 1.5 for i in range(n)],
         "root": [0.6] + [0.4 / (n - 1)] * (n - 1)}[kind]
    s = sum(w)
    return [x / s for x in w]


def spread(total, n, kind="even"):
    """A tip total over n bones: the parts add up to the total."""
    return [total * w for w in weights(kind, n)]


def _add(pose, bone, rot=(), loc=None):
    o = pose.setdefault(bone, {"rot": []})
    o["rot"] = o["rot"] + list(rot)
    if loc is not None:
        o["loc"] = tuple(a + b for a, b in zip(o.get("loc", (0, 0, 0)), loc))


def rotate(rots, v):
    """v turned by a rot list [(axis, degrees)], applied in order about world axes (as clips_bl.apply composes them)."""
    x, y, z = v
    for ax, deg in rots:
        c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
        if ax == "x":
            y, z = c * y - s * z, s * y + c * z
        elif ax == "y":
            z, x = c * z - s * x, s * z + c * x
        else:
            x, y = c * x - s * y, s * x + c * y
    return [x, y, z]


def merge(*poses):
    out = {}
    for p in poses:
        for b, s in p.items():
            _add(out, b, s.get("rot", []), s.get("loc"))
    return out


def _mir(rots, sign):
    """A pose written for the left side on side `sign` (+1 left, -1 right): y and z turns flip."""
    return [(a, d if a == "x" else d * sign) for a, d in rots]


def chain_pose(bones, spec, k=1.0):
    out = {}
    for ax, deg, *kind in spec.get("rot", []):
        for b, d in zip(bones, spread(deg * k, len(bones), (kind or ["even"])[0])):
            _add(out, b, [(ax, d)])
    return out


def limb_pose(limb, spec, sign, k=1.0):
    out = {}
    for j, rots in spec.items():
        if j in limb["joints"]:
            _add(out, limb["joints"][j], _mir([(a, d * k) for a, d in rots], sign))
    return out


def resolve(rig, spec, kr=1.0, kl=1.0):
    """A template pose (target -> spec) on this rig; targets the rig has no bones for are skipped."""
    h = rig["height"] / 10
    out = {}
    strike = None
    arms = [l for l in rig["limbs"] if l["role"] == "arm"]
    if arms:
        strike = next((a for a in arms if a["side"] == "R"), arms[0])
    for tgt, s in spec.items():
        if tgt == "cog":
            rot = [(a, d * kr) for a, d in s.get("rot", [])]
            loc = [v * h * kl for v in s.get("loc", (0, 0, 0))]
            for b in rig["cog"]:
                arm = rig["cog_arm"][b]       # (p - h_b) - R (p - h_b): the pivot is the axial root's head
                _add(out, b, rot, [l + a - r for l, a, r in zip(loc, arm, rotate(rot, arm))])
        elif tgt in ("spine", "neck"):
            out = merge(out, chain_pose(rig[tgt], s, kr))
        elif tgt == "tail":
            for t in rig["tails"]:
                out = merge(out, chain_pose(t, s, kr))
        elif tgt == "jaw":
            if rig["jaw"]:
                _add(out, rig["jaw"], [(a, d * kr) for a, d in s["rot"]])
        elif tgt == "arm.strike":
            if strike:
                out = merge(out, limb_pose(strike, s, 1 if strike["side"] == "R" else -1, kr))   # written for the right
        elif tgt == "arm.other":
            for a in arms:
                if a is not strike:
                    out = merge(out, limb_pose(a, s, 1 if a["side"] == "L" else -1, kr))
        else:
            role = tgt.split(".")[0]
            for l in rig["limbs"]:
                if l["role"] == role:
                    out = merge(out, limb_pose(l, s, 1 if l["side"] == "L" else -1, kr))
    return out


# --- generators --------------------------------------------------------------------------------------------------------

def idle(rig, T, ph, kl=1.0):
    P = T["idle"]
    s = math.sin(2 * math.pi * ph)
    legsw = {"upper": [["x", -P["leg"][0]]], "lower": [["x", P["leg"][1]]], "end": [["x", -P["leg"][2]]]}
    spec = {"cog": {"loc": [0, 0, -P["cog"] * (1 + s)]}, "spine": {"rot": [["x", -P["breath"] * s]]},
            "neck": {"rot": [["x", P["neck"] * s, "tip"]]}, "jaw": {"rot": [["x", P["jaw"][0] + P["jaw"][1] * s]]},
            "arm.*": {"upper": [["y", -2 * s]], "lower": [["x", -P["arm"][1] - P["arm"][2] * s]]},
            "leg.*": legsw, "wing.*": {"upper": [["y", -P["wing"] * s]], "lower": [["y", -P["wing"] * s]]},
            "tail": {"rot": [["z", P["tail"] * math.sin(2 * math.pi * ph - 0.8), "tip"]]}}
    return resolve(rig, spec, 1.0, kl)


def gait(rig, T, ph, kr=1.0, kl=1.0):
    """Cycle pose at phase ph (0..1): every ground limb swings on a phase of its row and side, arms of an upright
    body counter-swing the leg on their side, wings flap, the tail sways."""
    G = T["gaits"][rig["gait"]]
    two_pi = 2 * math.pi
    out = {}
    for l in rig["limbs"]:
        sign = 1 if l["side"] == "L" else -1
        if l["row"] is not None:
            phi = 0.5 * ((l["row"] + (l["side"] == "R")) % 2)
            th = two_pi * (ph - phi)
            spec = {"upper": [["x", -G["upper"] * kr * math.cos(th)]],
                    "lower": [["x", G["lower"] * kr * max(0.0, -math.sin(th))]],
                    "end": [["x", G["end"] * kr * math.cos(th)]]}
            out = merge(out, limb_pose(l, spec, sign))
        elif l["role"] == "arm":
            th = two_pi * (ph - (0.5 if l["side"] == "L" else 0.0))      # against the leg on its side
            out = merge(out, limb_pose(l, {"upper": [["x", -G["arm"] * kr * math.cos(th)]], "lower": [["x", -12]]}, 1))
        elif l["role"] == "wing":
            f = G["flap"] * kr * math.sin(two_pi * ph)
            out = merge(out, limb_pose(l, {"upper": [["y", -f]], "lower": [["y", -f]]}, sign))
    sw = math.sin(two_pi * ph)
    spec = {"cog": {"loc": [0, 0, -G["bob"] * math.cos(2 * two_pi * ph)]},
            "spine": {"rot": [["x", G["lean"] * kr], ["z", G["twist"] * kr * sw]]},
            "tail": {"rot": [["z", -G["tail"] * kr * sw, "tip"]]}}
    return merge(out, resolve(rig, spec, 1.0, kl))


# --- loop seam ---------------------------------------------------------------------------------------------------------

def loop_slopes(ts, vs):
    """Tangent (value per unit t) at each key of a loop channel whose last key repeats the first (ts[-1] - ts[0] is the
    period): a central difference over the wrapped neighbours, so the first and last key share one slope and the
    motion does not slow at the seam. A Bezier with handles at a third of each span and these slopes is a cubic Hermite."""
    n = len(ts) - 1
    period = ts[-1] - ts[0]
    out = []
    for i in range(n):
        t0, v0 = (ts[n - 1] - period, vs[n - 1]) if i == 0 else (ts[i - 1], vs[i - 1])
        out.append((vs[i + 1] - v0) / (ts[i + 1] - t0))
    return out + out[:1]


# --- clips -------------------------------------------------------------------------------------------------------------

def clip_kind(T, name):
    for kind, pats in T["match"].items():
        if any(fnmatch.fnmatch(name.lower(), p) for p in pats):
            return kind
    return None


def event_fraction(T, kind, modes, clip, notes=None):
    """The fraction of the clip the contact / release key goes at: the first event kind (in the template's order) that a
    mode playing the clip has, as frame / frames; the template's default when none does. Modes that share the clip must
    agree on the fraction (the clip has one key); `notes` collects the events that had to be moved."""
    spec = T["events"].get(kind)
    if not spec:
        return None
    for want in spec["kinds"]:
        found = {}
        for mode, m in modes.items():
            if m["clip"] == clip:
                for f, k in m.get("events", {}).items():
                    if int(k) == want:
                        found[mode] = event_check(int(f), int(m["frames"]), clip, notes)
        if found:
            if max(found.values()) - min(found.values()) > 1e-6:
                raise ValueError("modes %s share clip %s but put event %d at different fractions %s"
                                 % (sorted(found), clip, want, {k: round(v, 4) for k, v in found.items()}))
            return next(iter(found.values()))
    return spec["default"]


def event_check(frame, frames, clip="", notes=None):
    """An event frame must be inside the clip; the key sits at frame / frames, kept inside 0.2..0.9 so there is a wind-up
    and a follow-through. A moved key is reported (printed by clips_bl.py, in its --report)."""
    if not 0 <= frame < frames:
        raise ValueError("event frame %d outside clip %s (%d frames)" % (frame, clip, frames))
    t = min(max(frame / frames, 0.2), 0.9)
    if abs(t - frame / frames) > 1e-9 and notes is not None:
        notes.append({"clip": clip, "frame": frame, "frames": frames, "wanted": round(frame / frames, 4), "key": t})
    return t


KNOB_RANGE = (0.5, 2.0)


def knobs(style=None):
    """weight, speed (stride/sway amplitude, not tempo: tempo is frames / speed of the mode) and aggression, each in
    KNOB_RANGE (out-of-range values are clamped; zero, negative or non-numbers are an error); lightness = 1 / weight."""
    s = {"weight": 1.0, "speed": 1.0, "aggression": 1.0}
    for k, v in (style or {}).items():
        if k not in s:
            raise ValueError("unknown style knob %r (weight, speed, aggression)" % k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not v > 0:
            raise ValueError("style %s must be a positive number, got %r" % (k, v))
        s[k] = min(max(float(v), KNOB_RANGE[0]), KNOB_RANGE[1])
    s["lightness"] = 1.0 / s["weight"]
    return s


def _tval(t, c):
    if isinstance(t, dict):
        return t["of"] * c if "of" in t else c + t["after"] * (1 - c)
    return float(t)


def _named(T, rig, spec, kr, kl, variant, clip_t, bounce=0.0):
    """A key's pose: a spec dict, or 'neutral', 'gethit' (the flinch) or 'down_B' (the variant's final pose, B degrees
    off its fall)."""
    if isinstance(spec, dict):
        return resolve(rig, spec, kr, kl)
    if spec == "neutral":
        return idle(rig, T, 0.0, kl)
    if spec == "gethit":
        return resolve(rig, T["clips"]["gethit"]["keys"][1]["pose"], kr, kl)
    if spec.startswith("down_"):
        down = json.loads(json.dumps(variant["down"]))
        tg, ax, _ = variant["bounce"]
        down[tg]["rot"] = [[a, d - float(spec[5:])] if a == ax else [a, d] for a, d in down[tg]["rot"]]
        return resolve(rig, down, kr, kl)
    raise KeyError(spec)


def clip_keys(T, rig, name, modes=None, style=None, notes=None):
    """[(t, pose, ground)] for clip `name`; loop clips end on their first pose. The template comes from the name
    (`match`; knockback and sequence match gethit and neutral), else neutral. `notes` collects moved event keys."""
    modes = modes or {}
    kind = clip_kind(T, name)
    kn = knobs(style)
    if kind is None:
        kind = "neutral"
    spec = T["clips"][kind]
    if "from" in spec:                       # dead: the last pose of death, held
        last = clip_keys(T, rig, spec["from"], modes, style)[-1]
        return [(0.0, last[1], True), (1.0, last[1], True)]
    ks = spec.get("knobs", {})
    kr, kl = kn.get(ks.get("rot"), 1.0), kn.get(ks.get("loc"), 1.0)
    if spec.get("gen") == "idle":
        keys = [(p / 4, idle(rig, T, p / 4, kl), False) for p in range(4)]
    elif spec.get("gen") == "gait":
        keys = [(p / 8, gait(rig, T, p / 8, kr, kl), False) for p in range(8)]
    else:
        variant = spec.get("variants", {}).get(rig["posture"]) or spec.get("variants", {}).get("upright") or spec
        c = event_fraction(T, kind, modes, name, notes) if "event" in spec else 0.5
        stance = resolve(rig, spec["stance"], kr, kl) if "stance" in spec else {}
        keys = []
        for k in variant["keys"]:
            pose = _named(T, rig, k["pose"], kr, kl, variant, c)
            if k.get("with") == "stance":
                pose = merge(stance, pose)
            keys.append((_tval(k["t"], c), pose, bool(k.get("ground"))))
    if spec.get("loop", False):
        keys.append((1.0, keys[0][1], False))
    return keys


# --- native donor clips (clips_bl.py clips --native) ---------------------------------------------------------------------

def hd_modes(monster):
    """monster.json's modes plus its "hd_clips" ({clip: {"from", "hd_length", "donor"?, "span"?}}), HD-only clips no
    classic mode plays (a skill's sequence state, such as Lucion's dash, binds one through "skills"), keyed "hd:<clip>".
    Classic tools (legacy, check, sheet) read "modes" only."""
    out = dict(monster.get("modes", {}))
    for clip, v in monster.get("hd_clips", {}).items():
        if "hd_length" not in v:
            raise ValueError("hd_clips %s: an HD-only clip needs \"hd_length\" (it has no classic frames)" % clip)
        out["hd:" + clip] = {**v, "clip": clip}
    return out


def reserved_slots(monster):
    """Donor clip slots the monster plays: its mode clips, its skills' clips and its alias keys. Every other donor slot
    is spare (author hd hosts clips the donor has no slot for there), including one named like an alias's source action
    for a mode the monster does not have (an exported `walk` with no WL mode still feeds `run`, but not from its slot)."""
    return ({m["clip"] for m in hd_modes(monster).values()} | set(monster.get("aliases", {}))
            | {c for skill in monster.get("skills", {}).values() for c in skill["clips"]})


def native_orientation(monster):
    mode = monster.get("native", {}).get("orientation", "donor")
    if mode not in ("donor", "delta", "rebind"):
        raise ValueError("native.orientation must be donor, delta or rebind")
    return mode


def native_plan(monster):
    """{clip: {"from", "span", "anchor", "donor", "orientation"}} for every clip a mode plays from a native clip ("from"; "donor"
    names another monster whose clip it is, retargeted by chains, default the monster's donor): the native
    motion is the foundation (retargeted, then the clip's own timing), the parametric template only a fallback.
    span: the part of the donor clip used, as fractions [a, b] (default [0, 1]). anchor: (donor fraction, clip
    fraction) when the mode has an event and "from_event" says where the donor's contact is (the donor's own event
    frame / frames), so the contact lands on the mode's event frame; None keeps the donor's timing."""
    plan = {}
    for mode, m in hd_modes(monster).items():
        if "from" not in m:
            continue
        span = [float(x) for x in m.get("span", (0.0, 1.0))]
        if not 0.0 <= span[0] < span[1] <= 1.0:
            raise ValueError("%s: span %s must be 0 <= a < b <= 1" % (mode, span))
        anchor = None
        if "from_event" in m and m.get("events"):
            f = min(int(k) for k in m["events"])
            anchor = (float(m["from_event"]), f / int(m["frames"]))
        p = {"from": m["from"], "span": span, "anchor": anchor, "donor": m.get("donor", monster.get("donor"))}
        p["orientation"] = native_orientation(monster)
        if "hd_length" not in m:        # a one-shot the classic timing sets: never fast-forward the native motion
            p["fit"] = (mode_length(m), float(m.get("max_rate", monster.get("native", {}).get("max_rate", MAX_RATE))))
        if plan.get(m["clip"], p) != p:
            raise ValueError("modes playing clip %s disagree on its native source" % m["clip"])
        plan[m["clip"]] = p
    return plan


MAX_RATE = 1.25     # vanilla's own: diablo's 0.77 s attack1 clip on its 0.64 s A1 mode


def fit_span(span, anchor, native_len, length, max_rate=MAX_RATE):
    """The span narrowed around the contact so no part of a native clip of native_len seconds plays faster than
    max_rate in `length` seconds: before the contact (or the span's middle without an anchor) the clip shows at most
    max_rate x its time of the native lead-in, after it the same of the follow-through; the slow wind-up start and the
    settle are what is dropped. A span that already fits is kept."""
    a, b = span
    if native_len <= 0 or length <= 0:
        return [a, b]
    c, e = (anchor if anchor and a < anchor[0] < b and 0 < anchor[1] < 1 else ((a + b) / 2, 0.5))
    r = max_rate * length / native_len          # native fraction allowed per clip fraction
    return [max(a, c - r * e), min(b, c + r * (1 - e))]


def warp(u, span, anchor=None):
    """Donor-clip fraction shown at clip fraction u: piecewise linear through (0, a), (anchor) and (1, b), so the
    donor's contact pose plays at the mode's event fraction (an anchor outside the span is ignored)."""
    a, b = span
    pts = [(0.0, a), (1.0, b)]
    if anchor and a < anchor[0] < b and 0.0 < anchor[1] < 1.0:
        pts.insert(1, (anchor[1], anchor[0]))
    for (u0, s0), (u1, s1) in zip(pts, pts[1:]):
        if u <= u1 or (u1, s1) == pts[-1]:
            return s0 + (s1 - s0) * (min(max(u, u0), u1) - u0) / (u1 - u0)
    return b


def soft_clamp(deg, limit):
    """limit x tanh(deg / limit): small swings unchanged, big ones capped (Leoric's cloth flipped 170 degrees)."""
    return limit * math.tanh(deg / limit) if limit > 0 else deg


def chain_phase(name):
    """A stable 0..1 offset per chain, so no two appendages move in step."""
    h = 0
    for ch in name:
        h = (h * 131 + ord(ch)) % 1000003
    return (h % 997) / 997.0


def wave_deg(t, length, cycles, amp, k, phase_step, phase0):
    """Bone k's angle of a travelling wave down a chain at time t of a clip `length` seconds long: `cycles` whole
    periods per clip (a loop stays seamless), each bone `phase_step` degrees behind its parent."""
    return amp * math.sin(2 * math.pi * (cycles * t / length + phase0) - math.radians(phase_step) * k)


def mode_length(m):
    """Seconds a mode's HD clip lasts: "hd_length" when given (a loop the donor paces slower than its classic frames,
    as diablo's 3.9 s idle over 1.28 s of classic frames), else the classic frames / fps."""
    if "hd_length" in m:
        return float(m["hd_length"])
    return int(m["frames"]) / (25.0 * int(m["speed"]) / 256)


def clip_length(monster, clip):
    """The HD length of a clip: the first mode playing it (an alias plays its source's)."""
    src = monster.get("aliases", {}).get(clip, clip)
    for m in hd_modes(monster).values():
        if m["clip"] == src:
            return mode_length(m)
    raise ValueError("no mode plays clip %s" % clip)


def whip_share(depth):
    """{bone: share} of a chain's tip total per bone, (d + 1) / sum over the chain's depths: a bone at depth d (0 at the
    root) moves d + 1 times the root's part, so the root stays on the body and the tip whips; the shares down any one
    path from the root to the deepest tip sum to 1."""
    n = max(depth.values()) + 1
    total = n * (n + 1) / 2.0
    return {b: (d + 1) / total for b, d in depth.items()}


CALM = {"neutral": (0.3, 0.3), "fidget": (0.3, 0.3), "dead": (1.0, 0.0), "death": (1.0, (1.0, 0.0))}


def calm(monster, clip):
    """(donor, secondary) motion factors for `clip`: how much of the chain donors' motion (native.chains) and of the
    springs and waves it keeps. An idle keeps the posture but not constant flapping (#570: Lucion's wings and tails
    beat while he stood); death ramps the springs to still and dead holds them. A factor is a number or (start, end)
    over the clip. monster.json "calm" ({clip: [donor, secondary]}) overrides CALM."""
    src = monster.get("aliases", {}).get(clip, clip)
    v = monster.get("calm", {}).get(clip) or monster.get("calm", {}).get(src) or CALM.get(clip) or CALM.get(src)
    return tuple(v) if v else (1.0, 1.0)


def by_clip(table, aliases, clip, default):
    """A per-clip setting ({clip: value}) for `clip`, else for the clip it aliases (monster.json "aliases"), else
    `default`."""
    return table.get(clip, table.get((aliases or {}).get(clip, clip), default))


def chain_rest_pull(monster, clip):
    """How much of a chain donor's mean pose (native.chains) `clip` keeps, the rest turned back to the master's rest:
    monster.json "native": {"chain_pose": {clip: f}}, default 1. Venom Lord's run sweeps the wings far behind the
    body; on Lucion's dash, seen from the game camera, they hung above his shoulders as if cut off (#570)."""
    return float(by_clip(monster.get("native", {}).get("chain_pose", {}), monster.get("aliases"), clip, 1.0))


def ground_lift(lows, width=7):
    """How far to lift the body in each frame whose lowest point is `lows` (z, the floor at 0): never under the floor, the
    larger of that and its moving average over `width` frames so the lift eases in and out (native.ground)."""
    raw, h, n = [max(0.0, -float(z)) for z in lows], width // 2, len(lows)
    return [max(raw[i], sum(raw[min(max(j, 0), n - 1)] for j in range(i - h, i + h + 1)) / width) for i in range(n)]


def calm_at(f, u):
    """A calm factor (number or (start, end)) at clip fraction u."""
    return float(f) if not isinstance(f, (list, tuple)) else float(f[0]) + (float(f[1]) - float(f[0])) * u


def drape_dir(d, k, drop=0.0):
    """Bone direction `d` (world, z up) turned a fraction `k` toward lying on the ground: its own heading, falling by
    `drop` (its head's height over the floor, at most 0.9 of its length) and level once on the floor. A chain's rest
    curve carried by a body lying on its back stands up in arches (#570: Lucion's tails in death); draped bone by bone
    from the root, the chain falls to the floor and lies along it. A vertical bone has no heading: kept."""
    n = math.sqrt(sum(x * x for x in d))
    hn = math.hypot(d[0], d[1])
    if k <= 0 or hn < 1e-6 * n:
        return tuple(d)
    dz = min(max(float(drop), 0.0), 0.9 * n)
    r = math.sqrt(n * n - dz * dz)
    t = (d[0] / hn * r, d[1] / hn * r, -dz)
    k = min(float(k), 1.0)
    out = [a + (b - a) * k for a, b in zip(d, t)]
    on = math.sqrt(sum(x * x for x in out))
    return tuple(x * n / on for x in out)


def chain_donor_clip(clip, have):
    """The donor clip that drives a chain role (native.chains) in `clip`: the same name, else by kind (fidget and idle
    -> neutral, block -> gethit, attack/run attack -> attack1, cast/skill -> skill1, else attack1), else neutral."""
    if clip in have:
        return clip
    c = clip.lower()
    want = (["neutral"] if c.startswith(("fidget", "neutral")) else ["gethit"] if c in ("block", "knockback")
            else ["dead", "death"] if c == "dead" else ["skill1", "attack1"] if c.startswith(("skill", "cast"))
            else ["attack1", "skill1"] if "attack" in c else ["run", "walk"] if c.startswith(("run", "dash", "charge"))
            else [])
    return next((w for w in want + ["neutral"] if w in have), sorted(have)[0])


def chain_donor_for_role(monster, role, clip, have):
    """Resolve a destination clip's source for a selector in native.chains."""
    native = monster.get("native", {})
    overrides = native.get("chain_clips", {}).get(role, {})
    missing = object()
    source = by_clip(overrides, monster.get("aliases"), clip, missing)
    if source is missing:
        return chain_donor_clip(clip, have)
    if not isinstance(source, str) or source not in have:
        donor = native["chains"][role]
        raise ValueError("native.chain_clips: %s clip %s requests %r, which donor %s lacks" % (role, clip, source, donor))
    return source


def native_donors(monster):
    """The donors whose native clips the modes use: the monster's own donor (name-matched) and others (by chains),
    and the donors that drive whole chain roles (native.chains, such as {"wing": "megademon1"})."""
    ds = {m.get("donor", monster.get("donor")) for m in hd_modes(monster).values() if "from" in m}
    ds |= set(monster.get("native", {}).get("chains", {}).values())
    if None in ds:
        raise ValueError("a mode plays a native clip (\"from\") but neither it nor the monster names a \"donor\"")
    return sorted(ds)
