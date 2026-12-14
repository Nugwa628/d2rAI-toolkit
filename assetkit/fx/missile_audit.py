"""Which missiles a mod draws in legacy but not (or only partly) in HD: a table-driven audit (assetkit.fx.missile_audit).

For every missile in scope it follows the game's lookup (`context.effects_of_missile`: missiles.txt name -> normalised key ->
hd/missiles/missiles.json -> hd/missiles/<model>.json) and the skills that fire it (skills.txt srv/cltmissile* columns,
missiles.txt `Skill`, inherited down explosion / sub-missile chains), then reports:

  no-hd-key        error  legacy art, no missiles.json key and no hd/missiles/<key>.json (info `no-key-in-base` when the
                         base game has no key for this art either)
  hd-file-missing  error  the key names a definition no root holds
  filtered-out     error  the definition draws, but every drawing entity is skill-filtered away for a skill that fires it
  hd-null          warn   legacy art, the key maps to `null` (info `null-in-base` when the base game does the same for this art)
  effect-missing   error  an entity names an effect or model file no root holds
  effect-empty     warn   an entity's .particles file has no enabled renderer (effect-unreadable: not a particle file);
                         `-in-base` info variants when the definition is the base game's own, unchanged
  hd-empty         warn   the definition has no drawing entity (info `empty-in-base` when a base-game missile with art uses it)
  chained-attack-filter warn  no skill names the missile (another missile makes it) and its definition has a layer
                           filtered on skill 0 (Attack): seen in game to hide the whole definition (ZharNovaOrbHitMissile);
                           info `chained-attack-filter-in-base` when the base game does the same
  skill-layer-missing warn  a firing skill gets only the unfiltered layers while the skill it was cloned from has its own:
                           the clone was never added to the filter (PR 1405 pattern). A clone is a mod skill (not in the
                           base game) with the template's srv/clt st/do functions and a name built on it; when a base
                           skill names it better (Meteor for RadamentBossMeteor) it is that skill's clone instead

  live-missing-hd    error  in game, legacy drew it and HD did not (--live: testing/missile_sweep.py's result, per owner)
  live-inconclusive  info   the live sweep could not tell (not created, never on the client, noisy frames, a crash)

A missile without legacy art (CelFile empty or `null`) is intentionally invisible and is not reported; a stand-in model
(any drawing definition) is accepted. Only static data is read (an engine path that drops a missile's visual is out
of scope until --live merges the game sweep), and effects driven by events (timelines) count as drawing. `--fixes` writes
proposals for review under <out>/fixes (never into the mod): copied filtered entities for `skill-layer-missing`, and
`missiles.json` additions that point a missing or null key at the base game's model for the same CelFile.

  python -m assetkit.fx.missile_audit --root mod=<mod data> --root casc --tables <mod excel> [--base casc]
         [--monster ID ...] [--skill NAME ...] [--missile NAME ...] --out <dir> [--fixes] [--live <sweep.json>]

Writes <out>/missile_audit.json (every audited missile) and <out>/missile_audit.md (the findings).
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import sys
import zlib
from pathlib import Path

from assetkit.formats import hd_particles as hp

from . import api
from . import context as C
from . import coverage

SKILL_MISSILE = re.compile(r"(srv|clt)missile[a-d]?")
CHILD = re.compile(r"explosionmissile|(clt)?(hit)?submissile\d")
MON_MISSILE = re.compile(r"miss\w+")
DO_FUNCS = ("srvstfunc", "srvdofunc", "cltstfunc", "cltdofunc")
DRAW_KINDS = ("vfx", "objecteffect", "model")


def has_art(row: dict | None) -> bool:
    return bool(row) and (row.get("celfile") or "").strip().lower() not in ("", "null", "0")


def drawing(bindings: list) -> list:
    return [b for b in bindings if b.kind in DRAW_KINDS and b.file]


_EFFECTS: dict = {}


def effect_state(fs, b) -> str:
    """ok | missing (no root has the file) | empty (a .particles file with no enabled renderer the effect reaches: it
    draws nothing) | unreadable (not a particle file)."""
    k = (id(fs), b.kind, b.file.lower())
    if k not in _EFFECTS or _EFFECTS[k][0] is not fs:
        if b.kind != "vfx" and not b.file.lower().endswith(".particles"):
            stem = re.sub(r"\.model$", "", b.file, flags=re.I)    # models ship per LOD (view.scene._model_path)
            st = "ok" if fs.exists(b.file) or fs.exists(stem + "_lod0.model") else "missing"
        else:
            p = C.resolve_particle(fs, b.file)
            if p is None:
                st = "missing"
            else:
                try:
                    pf = hp.ParticleFile(fs.read(p))
                    gone = coverage._orphans(bytes(pf.raw))
                    st = "ok" if any(r.enabled and r.obj + 1 not in gone for r in pf.renderers()) else "empty"
                except Exception:  # noqa: BLE001  (any parse failure: the game cannot draw it either)
                    st = "unreadable"
        _EFFECTS[k] = (fs, st)
    return _EFFECTS[k][1]


class Index:
    """Firing skills per missile and the missiles a scope reaches, from one set of tables."""

    def __init__(self, tables: C.Tables):
        self.t = tables
        self.skills: dict[str, set] = {}
        self.direct: set = set()        # missiles a skill column or the missile's own Skill names
        self.attack = (tables.row("skills", "#0") or {}).get("skill") or "Attack"   # skill 0: a source skill of none
        for s in tables.rows("skills"):
            for c, v in s.items():
                if v and SKILL_MISSILE.fullmatch(c):
                    self.skills.setdefault(v.lower(), set()).add(s["skill"])
                    self.direct.add(v.lower())
        for m in tables.rows("missiles"):
            if m.get("skill"):
                self.skills.setdefault(m["missile"].lower(), set()).add(m["skill"])
                self.direct.add(m["missile"].lower())
        for m in tables.rows("missiles"):          # children are drawn for their parent's source skill
            self._inherit(m["missile"], set(self.skills.get(m["missile"].lower(), ())), set())

    def _inherit(self, name: str, skills: set, seen: set):
        if name.lower() in seen or not skills:
            return
        seen.add(name.lower())
        for kid in self.children(name):
            self.skills.setdefault(kid.lower(), set()).update(skills)
            self._inherit(kid, skills, seen)

    def children(self, name: str) -> list:
        r = self.t.row("missiles", name) or {}
        return [v for c, v in r.items() if v and CHILD.fullmatch(c) and self.t.row("missiles", v)]

    def chain(self, names) -> list:
        out, todo = [], list(names)
        while todo:
            n = todo.pop(0)
            if n.lower() in {x.lower() for x in out} or not self.t.row("missiles", n):
                continue
            out.append(self.t.row("missiles", n)["missile"])
            todo += self.children(n)
        return out

    def of_skill(self, skill: str) -> list:
        r = self.t.row("skills", skill) or {}
        return [v for c, v in r.items() if v and SKILL_MISSILE.fullmatch(c)]

    def of_monster(self, mon: str) -> list:
        r = self.t.row("monstats", mon)
        if r is None:
            raise SystemExit("monster %r: no monstats row" % mon)
        names = [v for c, v in r.items() if v and MON_MISSILE.fullmatch(c)]
        for c in ("skill%d" % i for i in range(1, 9)):
            if r.get(c):
                names += self.of_skill(r[c])
        return names


class Base:
    """The base game's view: which model it gives each CelFile, and which models it leaves empty or null on purpose."""

    def __init__(self, fs, tables: C.Tables):
        self.fs, self.t = fs, tables
        self.by_cel: dict[str, str] = {}
        self.art_models: set = set()
        self.null_cels: set = set()
        self.keyless_cels: set = set()
        self.chained_models: set = set()    # models the base game gives a missile no skill names directly
        if fs is None or not tables.has("missiles"):
            return
        direct = Index(tables).direct if tables.has("skills") else None
        for r in tables.rows("missiles"):
            if not has_art(r):
                continue
            me = C.effects_of_missile(fs, r["missile"], tables)
            cel = r["celfile"].lower()
            if me.model is None and me.path is None:
                self.keyless_cels.add(cel)
            elif me.model == "null":
                self.null_cels.add(cel)
            elif me.model:
                self.art_models.add(me.model.lower())
                if me.path and drawing(me.bindings):
                    self.by_cel.setdefault(cel, me.model)
                if direct is not None and r["missile"].lower() not in direct:
                    self.chained_models.add(me.model.lower())


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _tokens(name: str) -> list:
    return [w.lower() for w in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+", name) if len(w) >= 4]


def _name_score(skill: str, other: str) -> int:
    """2: `other` is part of `skill`'s name (Armageddon in ZharArmageddon); 1: a word of one starts a word of the other
    (Immo / Immolation); 0: unrelated."""
    if _norm(other) in _norm(skill):
        return 2
    a, b = _tokens(skill), _tokens(other)
    return int(any(x.startswith(y) or y.startswith(x) for x in a for y in b))


def _template(t: C.Tables, skill: str, filtered: set, base_skills: C.Tables | None = None) -> str | None:
    """The filtered skill that `skill` was cloned from, or None. A clone runs the same do-functions as its template and is
    named after it; the best-named candidate wins among the filtered skills and the base game's skills (Meteor beats
    VampireMeteor for RadamentBossMeteor, and Meteor itself draws the unfiltered layers on purpose). A base-game skill
    is never a clone: the base game chose its layers."""
    mine = t.row("skills", skill)
    if not mine or not any(mine.get(c) for c in DO_FUNCS):
        return None
    if base_skills is not None and base_skills.has("skills") and base_skills.row("skills", skill):
        return None
    same = lambda r: r and all((r.get(c) or "") == (mine.get(c) or "") for c in DO_FUNCS)
    pool = {s for s in filtered if same(t.row("skills", s))}
    if base_skills is not None and base_skills.has("skills"):
        pool |= {r["skill"] for r in base_skills.rows("skills") if same(r)}
    pool.discard(skill)
    best = max(sorted(pool), key=lambda s: _name_score(skill, s), default=None)
    if best is None or _name_score(skill, best) == 0:
        return None
    return best if best.lower() in {f.lower() for f in filtered} else None


def audit(fs, tables: C.Tables, names: list, base: Base, index: Index) -> list[dict]:
    out = []
    for name in names:
        row = tables.row("missiles", name)
        me = C.effects_of_missile(fs, name, tables)
        rec = {"missile": name, "key": me.key, "model": me.model, "path": me.path, "celfile": (row or {}).get("celfile", ""),
               "skills": sorted(index.skills.get(name.lower(), ())), "findings": []}
        out.append(rec)
        add = lambda code, sev, msg, **kw: rec["findings"].append(dict(code=code, severity=sev, message=msg, **kw))
        if not has_art(row):
            rec["status"] = "intentional"   # no legacy art: an invisible control missile
            continue
        cel = row["celfile"].lower()
        stand_in = base.by_cel.get(cel)
        if me.model is None and me.path is None:
            if cel in base.keyless_cels and not stand_in:
                add("no-key-in-base", "info", "no HD key, as in the base game for %s" % row["celfile"])
            else:
                add("no-hd-key", "error", "legacy art %s, no HD key %r" % (row["celfile"], me.key), stand_in=stand_in)
        elif me.model == "null":
            if cel in base.null_cels:
                add("null-in-base", "info", "maps to null, as the base game does for %s" % row["celfile"])
            else:
                add("hd-null", "warn", "legacy art %s, HD key maps to null" % row["celfile"], stand_in=stand_in)
        elif me.path is None:
            add("hd-file-missing", "error", "hd/missiles/%s.json is in no root" % me.model)
        else:
            draw = drawing(me.bindings)
            if not draw:
                if me.model.lower() in base.art_models:
                    add("empty-in-base", "info", "%s draws nothing, as in the base game" % me.model)
                else:
                    add("hd-empty", "warn", "%s has no drawing entity" % me.model)
            same_as_base = bool(base.fs and base.fs.exists(me.path) and base.fs.read(me.path) == fs.read(me.path))
            for b in draw:
                st = effect_state(fs, b)
                if st != "ok":
                    sev = "info" if same_as_base else ("error" if st == "missing" else "warn")
                    add("effect-%s%s" % (st, "-in-base" if same_as_base else ""), sev,
                        "%s entity %s: %s is %s" % (me.model, b.entity, b.file, st), entity=b.entity)
            filtered = {b.source_skill for b in draw if b.source_skill}
            for k in rec["skills"]:
                mine = C.skill_pick([b for b in draw if b.applies(k)], k)
                if draw and not mine:
                    add("filtered-out", "error", "every layer of %s is filtered away for skill %r" % (me.model, k), skill=k)
                elif filtered and not any(b.source_skill for b in mine):
                    tpl = _template(tables, k, filtered, base.t)
                    if tpl:
                        add("skill-layer-missing", "warn",
                            "%r draws only the unfiltered layers of %s; %r (same do-functions) has its own: %s" % (
                                k, me.model, tpl, ", ".join(b.entity for b in draw if b.source_skill.lower() == tpl.lower())),
                            skill=k, template=tpl)
            if name.lower() not in index.direct and any(b.source_skill.lower() == index.attack.lower() for b in draw):
                if me.model.lower() in base.chained_models:
                    add("chained-attack-filter-in-base", "info", "%s has a %r layer; the base game also uses it for a "
                        "missile no skill names" % (me.model, index.attack))
                else:
                    add("chained-attack-filter", "warn",
                        "no skill names this missile (another missile makes it) and %s has a layer filtered on %r (skill 0): "
                        "proven to hide ZharNovaOrbHitMissile in game (d2rAI-toolkit#467)" % (me.model, index.attack),
                        attack=index.attack)
        rec["status"] = max((f["severity"] for f in rec["findings"]), key=["info", "warn", "error"].index, default="ok")
    return out


def add_filtered_copies(defn: dict, template: str, skill: str) -> dict:
    """`defn` with each entity filtered on `template` copied after itself, filtered on `skill` (names and ids new)."""
    d = copy.deepcopy(defn)
    ids = {e.get("id") for e in d.get("entities", [])}
    ents = []
    for e in d.get("entities", []):
        ents.append(e)
        f = C._comps(e).get("UnitSourceSkillFilterComponent")
        if not f or (f.get("sourceSkill") or "").lower() != template.lower():
            continue
        n = copy.deepcopy(e)
        old, new = e["name"], "%s_%s" % (e["name"], re.sub(r"\W", "", skill).lower())
        n["name"] = new
        nid = zlib.crc32(new.encode())
        while nid in ids:
            nid = (nid + 1) & 0xFFFFFFFF
        ids.add(nid)
        n["id"] = nid
        for c in n.get("components", []):
            if c.get("name", "").startswith(old):
                c["name"] = new + c["name"][len(old):]
            if c.get("type") == "UnitSourceSkillFilterComponent":
                c["sourceSkill"] = skill
        ents.append(n)
    d["entities"] = ents
    return d


def without_filters(defn: dict, name: str) -> dict:
    """`defn` renamed, with only its default layers (no skill filter, or an empty one) and no filter left: what a
    chained missile should draw whatever source skill it gets."""
    d = copy.deepcopy(defn)
    d["name"] = name
    keep = []
    for e in d.get("entities", []):
        f = C._comps(e).get("UnitSourceSkillFilterComponent")
        if f and f.get("sourceSkill"):
            continue
        e["components"] = [c for c in e.get("components", []) if c.get("type") != "UnitSourceSkillFilterComponent"]
        keep.append(e)
    d["entities"] = keep
    return d


def write_fixes(fs, recs: list, out: Path) -> list[str]:
    written, keys, defs = [], {}, {}
    for r in recs:
        for f in r["findings"]:
            if f["code"] in ("no-hd-key", "hd-null") and f.get("stand_in"):
                keys[r["key"]] = f["stand_in"]
                if r["missile"] != r["key"]:
                    keys[r["missile"]] = f["stand_in"]
            elif f["code"] == "chained-attack-filter":
                p = "hd/missiles/%s_chained.json" % r["model"]
                defs.setdefault(p, without_filters(json.loads(fs.read(r["path"])), r["model"] + "_chained"))
                keys[r["key"]] = keys[r["missile"]] = r["model"] + "_chained"
            elif f["code"] == "skill-layer-missing":
                p = r["path"]
                d = defs.get(p) or json.loads(fs.read(p))
                defs[p] = add_filtered_copies(d, f["template"], f["skill"])
    root = out / "fixes"
    for p, d in defs.items():
        t = root / p
        t.parent.mkdir(parents=True, exist_ok=True)
        t.write_text(json.dumps(d, indent=4) + "\n", encoding="utf-8")
        written.append(p)
    if keys:
        t = root / "hd/missiles/missiles.json.additions.json"
        t.parent.mkdir(parents=True, exist_ok=True)
        t.write_text(json.dumps(keys, indent=4, sort_keys=True) + "\n", encoding="utf-8")
        written.append("hd/missiles/missiles.json.additions.json")
    return written


LIVE_CODES = {"missing-hd": ("live-missing-hd", "error"), "inconclusive": ("live-inconclusive", "info")}


def merge_live(recs: list, sweep: dict) -> int:
    """Adds testing/missile_sweep.py's results (its missile_sweep.json) to the audit: live-missing-hd (error) where
    legacy drew the missile in game and HD did not, live-inconclusive (info) where the sweep could not tell. A swept
    missile the audit did not list gets its own record. Returns the findings added."""
    by_name = {r["missile"].lower(): r for r in recs}
    added = 0
    for res in sweep.get("results", []):
        code = LIVE_CODES.get(res.get("status"))
        if code is None:
            continue
        rec = by_name.get(res["missile"].lower())
        if rec is None:
            rec = {"missile": res["missile"], "key": None, "model": None, "path": None,
                   "celfile": res.get("celfile", ""), "skills": res.get("skills", []), "findings": []}
            recs.append(rec)
            by_name[res["missile"].lower()] = rec
        msg = "in game, owner %s: %s" % (res["owner"], res.get("reason") or res["status"])
        rec["findings"].append(dict(code=code[0], severity=code[1], message=msg, owner=res["owner"], row=res.get("row")))
        rec["status"] = max((f["severity"] for f in rec["findings"]), key=["info", "warn", "error"].index)
        added += 1
    return added


def report_md(recs: list, fixes: list, live: bool = False) -> str:
    n = {s: sum(r["status"] == s for r in recs) for s in ("error", "warn", "info", "ok", "intentional")}
    lines = ["# Missile HD audit", "", "%d missiles: %s." % (len(recs), ", ".join("%d %s" % (v, k) for k, v in n.items())),
             "", "Static data and a live sweep (live-* codes: testing/missile_sweep.py)." if live else
             "Static data only: an engine path that drops a visual is not seen here (--live adds the game sweep).", ""]
    for sev in ("error", "warn", "info"):
        rows = [(r, f) for r in recs for f in r["findings"] if f["severity"] == sev]
        if rows:
            lines += ["## %s (%d)" % (sev, len(rows)), "", "| Missile | Skills | Code | Finding |", "|---|---|---|---|"]
            lines += ["| %s | %s | %s | %s |" % (r["missile"], ", ".join(r["skills"]) or "-", f["code"],
                                                 f["message"].replace("|", "/")) for r, f in rows]
            lines.append("")
    if fixes:
        lines += ["## Proposed fixes (for review, not applied)", ""] + ["- fixes/%s" % p for p in fixes] + [""]
    return "\n".join(lines)


def _base_tables(fs) -> C.Tables:
    src = {}
    for t in ("missiles", "skills"):
        p = "global/excel/%s.txt" % t
        if fs.exists(p):
            src[t] = fs.read(p)
    return C.Tables(src)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m assetkit.fx.missile_audit", description=__doc__.split("\n")[0])
    ap.add_argument("--root", action="append", help="name=folder or casc; first wins (default ASSETKIT_VIEW_ROOTS)")
    ap.add_argument("--tables", required=True, help="the mod's excel folder (missiles.txt, skills.txt, monstats.txt)")
    ap.add_argument("--base", action="append", default=None, help="base-game roots for the stand-in and 'as in base' checks "
                    "(default casc; 'none' for no base)")
    ap.add_argument("--monster", action="append", default=[])
    ap.add_argument("--skill", action="append", default=[])
    ap.add_argument("--missile", action="append", default=[])
    ap.add_argument("--out", required=True)
    ap.add_argument("--fixes", action="store_true", help="write proposed fixes under <out>/fixes")
    ap.add_argument("--live", help="testing/missile_sweep.py's missile_sweep.json: adds live-missing-hd and "
                    "live-inconclusive findings")
    a = ap.parse_args(argv)
    fs = api.make_fs(a.root)
    tables = C.Tables.from_dir(a.tables)
    if not tables.has("missiles"):
        raise SystemExit("%s: no missiles.txt" % a.tables)
    base_roots = a.base or ["casc"]
    bfs = None if base_roots == ["none"] else api.make_fs(base_roots)
    base = Base(bfs, _base_tables(bfs) if bfs else C.Tables({}))
    index = Index(tables)
    seeds = list(a.missile)
    for s in a.skill:
        seeds += index.of_skill(s)
    for m in a.monster:
        seeds += index.of_monster(m)
    names = index.chain(seeds) if (a.missile or a.skill or a.monster) else [r["missile"] for r in tables.rows("missiles")]
    recs = audit(fs, tables, names, base, index)
    if a.live:
        merge_live(recs, json.loads(Path(a.live).read_text(encoding="utf-8")))
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    fixes = write_fixes(fs, recs, out) if a.fixes else []
    (out / "missile_audit.json").write_text(json.dumps(recs, indent=1) + "\n", encoding="utf-8")
    md = report_md(recs, fixes, bool(a.live))
    (out / "missile_audit.md").write_text(md, encoding="utf-8")
    print(md.split("\n")[2])
    return 0


if __name__ == "__main__":
    sys.exit(main())
