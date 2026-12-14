"""Character sheet from a version-6 save: what the game's character screen shows from gear, plus breakpoints.

    py -3 -m modkit.save_items --sheet <char.d2s> --excel <mod>/out/data/global/excel [--text]

Built on save_items' decoder and the mod's tables (itemstatcost, properties, gems, sets, setitems, charstats,
skills, skilldesc, elemtypes, difficultylevels, plrtype) and the mod's animdata.d2 next to the excel folder. Counted:
equipped items (not the weapon swap), their socket fillers, charms in the inventory, corruptions (stored in the
item's own list), runeword lists, set item bonuses and partial/full set bonuses, and Anya's resist scroll (quest
flags). Not counted (listed in the output as `not_counted`): auras, skill-granted passives and temporary buffs,
item requirements, and the mercenary.

JSON field names are stable (schema "modkit.char_sheet/1") so a catalogue can index them. Raw gear stats are under
"stats" as "<itemstatcost Stat>" or "<Stat>[<param>]".
"""
from __future__ import annotations

import json
import struct
from collections import Counter
from math import ceil
from pathlib import Path

from .save_items import (ETHEREAL, RUNEWORD, SLOTS, Sections, Tables, _prop_stats, _types, item_name,
                         read_progress)

SCHEMA = "modkit.char_sheet/1"
NOT_COUNTED = ["auras", "skill-granted passives", "temporary buffs", "item requirements", "weapon swap",
               "mercenary"]
QUALITY = {1: "low", 2: "normal", 3: "superior", 4: "magic", 5: "set", 6: "rare", 7: "unique", 8: "crafted"}
ELEMENTS = {"fire": "fireresist", "lightning": "lightresist", "cold": "coldresist", "poison": "poisonresist"}
RATES = {"fcr": "item_fastercastrate", "ias": "item_fasterattackrate", "fhr": "item_fastergethitrate",
         "fbr": "item_fasterblockrate", "frw": "item_fastermovevelocity", "mf": "item_magicbonus",
         "gf": "item_goldbonus"}
NAMES = {v: k for k, v in SLOTS.items()}
GEM_MODS = ("weaponMod", "helmMod", "shieldMod")  # by the parent's gemapplytype: 0 weapon, 1 armor, 2 shield


def _rows(t: Tables, name: str) -> list[dict]:
    cache = t.__dict__.setdefault("_sheet_rows", {})
    if name not in cache:
        cache[name] = t.rows(name)
    return cache[name]


def _to_stats(t: Tables, entries, cls: int, notes: list) -> list[tuple]:
    """(stat, param, value) for table property entries (code, par, min, max) at their maximum roll."""
    out = []
    for e in entries:
        try:
            out += [s for s in _prop_stats(t, *e, None, cls, {}) if s[0] is not None]
        except (ValueError, KeyError) as x:
            notes.append(f"not counted: property {e[0]} ({x})")
    return out


def _gem_stats(t: Tables, child: dict, parent_row: dict, cls: int, notes: list) -> list[tuple]:
    gem = next((r for r in _rows(t, "gems") if r.get("code") == child["code"]), None)
    if gem is None:
        return []
    m = GEM_MODS[int(parent_row.get("gemapplytype") or 0)]
    return _to_stats(t, [tuple(gem.get(f"{m}{j}{k}", "") for k in ("Code", "Param", "Min", "Max"))
                         for j in range(1, 4) if gem.get(f"{m}{j}Code")], cls, notes)


def active_items(t: Tables, items: list[dict]) -> list[dict]:
    """Equipped items (slots 1-10, not the swap) and charms on the inventory page."""
    return [it for it in items if it["location"] == 1 and it["equip"] in NAMES
            or it["location"] == 0 and it["page"] == 1 and "char" in _types(t, t.items[it["code"]][1])]


def _set_counts(t: Tables, items: list[dict]) -> Counter:
    rows = _rows(t, "setitems")
    return Counter(rows[it["qid"]]["set"] for it in items if it.get("quality") == 5)


def _set_lists(t: Tables, it: dict, worn: set[int]) -> list[int]:
    """The active set lists of a set item, by setitems 'add func': 2 = list i with i + 2 items of the set worn;
    1 = list i with the set's i-th other item worn (setitems order)."""
    rows = _rows(t, "setitems")
    row = rows[it["qid"]]
    mates = [i for i, r in enumerate(rows) if r.get("set") == row["set"] and i != it["qid"]]
    if row.get("add func") == "1":
        return [i for i, q in enumerate(mates) if q in worn]
    n = 1 + sum(q in worn for q in mates)
    return [i for i in range(5) if n >= i + 2]


def item_stats(t: Tables, it: dict, cls: int, worn: set[int], notes: list) -> list[tuple]:
    """Every stat an active item adds: its lists, its active set lists and its socket fillers. `worn`: the qids of
    the worn set items."""
    out = [tuple(p) for k in ("props", "rw_props") for p in it.get(k) or []]
    if it.get("quality") == 5:
        out += [tuple(p) for i in _set_lists(t, it, worn) for p in it.get(f"set_props{i}") or []]
    row = t.items[it["code"]][1]
    for c in it.get("children", ()):
        out += [tuple(p) for p in c.get("props") or []] + _gem_stats(t, c, row, cls, notes)
    return out


def _sum(stats) -> Counter:
    total = Counter()
    for s, par, v in stats:
        total[(s, par or 0)] += v
    return total


def _named(t: Tables, total: Counter) -> dict:
    return {(t.stats[s]["Stat"] if not par else f"{t.stats[s]['Stat']}[{par}]"): v
            for (s, par), v in sorted(total.items()) if v}


def _apply_ops(t: Tables, total: Counter, level: int) -> None:
    """itemstatcost op 2 (value * base >> op param into the op stats; op base 'level'): the per-level stats."""
    for (s, par), v in list(total.items()):
        r = t.stats[s]
        if r.get("op") == "2" and r.get("op base") == "level":
            for k in ("op stat1", "op stat2", "op stat3"):
                if r.get(k):
                    total[(t.stat_ids[r[k].lower()], 0)] += v * level >> int(r.get("op param") or 0)


# ---- breakpoints

def animdata(data: bytes) -> dict[str, tuple[int, int]]:
    """animdata.d2 -> {COF name: (frames per direction, speed)} (256 buckets: uint32 count, 160-byte records)."""
    out, o = {}, 0
    for _ in range(256):
        n = struct.unpack_from("<I", data, o)[0]
        o += 4
        for _k in range(n):
            out[data[o:o + 8].split(b"\0")[0].decode("latin-1").upper()] = struct.unpack_from("<II", data, o + 8)
            o += 160
    return out


def frames(f: int, speed: int, pct: int, base: int, cap: int | None = None, minus: int = 0) -> int:
    """Animation frames at a rate bonus. Effective bonus = 120 * pct / (120 + pct) (minus the weapon speed for
    attacks), frames = ceil(256 * f / (speed * (base + effective) / 100)) - 1; base 100 for casting and attacks, 50
    for hit recovery and block (those animations play at half speed). Sources: f and speed from the mod's
    animdata.d2 (no table is hard-coded); the formula is the community breakpoint method, reproducing the published
    vanilla Sorceress, Amazon, Druid and Necromancer FCR, FHR and block tables (tests/test_char_sheet.py,
    knowledge/combat-formulas.md#breakpoints)."""
    e = 120 * pct // (120 + pct) - minus
    if cap is not None:
        e = min(e, cap)
    return ceil(256 * f / (speed * (base + max(e, -85)) // 100)) - 1


def breakpoints(f: int, speed: int, value: int, base: int, cap=None, minus: int = 0, top: int = 1000) -> dict:
    table, last = [], None
    for pct in range(top + 1):
        n = frames(f, speed, pct, base, cap, minus)
        if n != last:
            table.append([pct, n])
            last = n
    cur = max((p for p in table if p[0] <= value), key=lambda p: p[0])
    nxt = next((p for p in table if p[0] > value), None)
    return {"value": value, "frames": cur[1], "current": cur[0], "next": nxt[0] if nxt else None,
            "next_frames": nxt[1] if nxt else None, "table": table}


def _breakpoints(t: Tables, cls: int, rates: dict, weapon: dict | None, anim: dict) -> dict:
    token = _rows(t, "plrtype")[cls]["Token"].upper()
    wrow = t.items[weapon["code"]][1] if weapon else {}
    wclass = (wrow.get("wclass") or "hth").upper()
    out = {"token": token, "weapon_class": wclass}

    def rec(mode):
        return anim.get(f"{token}{mode}{wclass}") or anim.get(f"{token}{mode}HTH")

    # (mode, rate, base, cap): FCR stops at 75 effective (the last published entries of every class)
    for key, mode, rate, base, cap in (("fcr", "SC", "fcr", 100, 75), ("fhr", "GH", "fhr", 50, None),
                                       ("block", "BL", "fbr", 50, None)):
        r = rec(mode)
        out[key] = breakpoints(*r, rates[rate], base, cap) if r else None
    r = anim.get(f"{token}A1{wclass}")
    wsm = int(wrow.get("speed") or 0)
    # shortcut: the standard attack (A1) of the main weapon; skill attacks, dual wield and two-handed swords held in
    # two hands use other animations
    out["ias"] = {**breakpoints(*r, rates["ias"], 100, 75, wsm, 300), "weapon_speed": wsm} if r else None
    return out


# ---- the sheet

def sheet(t: Tables, data: bytes, name: object = "save", anim: dict | None = None) -> dict:
    s = Sections(t, data, name)
    cls, level = data[0x18], data[0x1B]
    cs = t.classes[cls]
    notes: list[str] = []
    items = active_items(t, s.items)
    counts = _set_counts(t, items)
    worn = {it["qid"] for it in items if it.get("quality") == 5}
    gear, total = [], Counter()
    for it in items:
        st = item_stats(t, it, cls, worn, notes)
        total.update(_sum(st))
        gear.append({"slot": NAMES[it["equip"]] if it["location"] == 1 else "charm", "name": item_name(t, it),
                     "code": it["code"], "quality": QUALITY.get(it.get("quality"), "normal"),
                     "runeword": bool(it["flags"] & RUNEWORD), "ethereal": bool(it["flags"] & ETHEREAL),
                     "position": [it["x"], it["y"]], "sockets": [item_name(t, c) for c in it.get("children", ())],
                     "stats": _named(t, _sum(st))})
    # partial and full set bonuses (sets.txt)
    sets = []
    for row in _rows(t, "sets"):
        n = counts.get(row["index"], 0)
        if not n:
            continue
        size = sum(r.get("set") == row["index"] for r in _rows(t, "setitems"))
        e = [tuple(row.get(f"{k}{j}{c}", "") for k in ("PCode", "PParam", "PMin", "PMax"))
             for j in range(2, n + 1) for c in "ab" if row.get(f"PCode{j}{c}")]
        if n >= size:
            e += [tuple(row.get(f"{k}{j}", "") for k in ("FCode", "FParam", "FMin", "FMax"))
                  for j in range(1, 9) if row.get(f"FCode{j}")]
        st = _to_stats(t, e, cls, notes)
        total.update(_sum(st))
        sets.append({"set": row["index"], "items": n, "of": size, "full": n >= size, "stats": _named(t, _sum(st))})
    _apply_ops(t, total, level)

    def g(stat, par=0):
        return total.get((t.stat_ids.get(stat), par), 0)  # 0 for a stat the mod does not define

    hard = {k: s.stats.get(t.stat_ids.get(k), 0) for k in ("strength", "dexterity", "vitality", "energy")}
    attrs = {k: {"base": v, "gear": g(k), "total": v + g(k)} for k, v in hard.items()}
    life_base, mana_base = (s.stats.get(t.stat_ids.get(k), 0) >> 8 for k in ("maxhp", "maxmana"))
    # charstats LifePerVitality / ManaPerMagic are quarter points per point (itemstatcost op 9 and op 8)
    life_flat = g("vitality") * int(cs["LifePerVitality"]) // 4 + g("maxhp")
    mana_flat = g("energy") * int(cs["ManaPerMagic"]) // 4 + g("maxmana")
    # shortcut: op 11 (item_maxhp_percent) taken on the saved base value; check against the game when it matters
    life = {"base": life_base, "gear": life_flat, "percent": g("item_maxhp_percent"),
            "total": life_base + life_flat + life_base * g("item_maxhp_percent") // 100}
    mana = {"base": mana_base, "gear": mana_flat, "percent": g("item_maxmana_percent"),
            "total": mana_base + mana_flat + mana_base * g("item_maxmana_percent") // 100}
    diffs = [(r["Name"].lower(), int(r.get("ResistPenalty") or 0)) for r in _rows(t, "difficultylevels")]
    # Anya's scroll (Prison of Ice word, bit 0x80): +10 all resists per difficulty it was read in (seen in game)
    try:
        anya = 10 * sum(bool(q[37] & 0x80) for q in read_progress(data)["quests"])
    except ValueError as x:  # quests not at the known offsets: the sheet without the scroll, as before #449
        anya = 0
        notes.append(f"not counted: Anya's resist scroll ({x})")
    resists = {}
    for el, stat in ELEMENTS.items():
        cap = 75 + g("max" + stat)  # the engine's 75% cap, raised by max resist
        base = g(stat) + anya
        resists[el] = {"gear": g(stat), "quests": anya, "max": cap, **{d: min(cap, base + p) for d, p in diffs},
                       "uncapped": {d: base + p for d, p in diffs}}
    rates = {k: g(v) for k, v in RATES.items()}

    # skills: hard points + all, class, tab, element and single-skill bonuses. The tab layer in a game-written save is
    # class << 3 | (skilldesc page - 1) (Burning, table param 3: layer 8); a raw table param gives no bonus in game
    pages = {r["skilldesc"]: int(r.get("SkillPage") or 0) for r in _rows(t, "skilldesc")}
    etypes = [r.get("Code", "") for r in _rows(t, "elemtypes")]
    own = sorted((r for r in t.skills if r.get("charclass") == cs["Code"]), key=lambda r: int(r["*Id"]))
    skills = []
    for r, hard_pts in zip(own, s.skills()):
        sid, page, et = int(r["*Id"]), pages.get(r.get("skilldesc"), 0), r.get("EType", "")
        bonus = (g("item_allskills") + g("item_addclassskills", cls) + g("item_singleskill", sid)
                 + (g("item_addskill_tab", cls << 3 | page - 1) if page else 0)
                 + (g("item_elemskill", etypes.index(et)) if et in etypes else 0))
        # item bonuses only raise skills with a hard point (oskills are listed separately)
        skills.append({"id": sid, "name": r["skill"], "tree": page, "hard": hard_pts, "bonus": bonus,
                       "level": hard_pts + bonus if hard_pts else 0})
    names = {int(r["*Id"]): r["skill"] for r in t.skills}
    oskills = [{"id": par, "name": names.get(par, str(par)), "level": v}
               for (st, par), v in sorted(total.items()) if st == t.stat_ids.get("item_nonclassskill") and v]

    weapon = next((it for it in items if it["location"] == 1 and it["equip"] in (4, 5)
                   and t.items[it["code"]][0] == "weapons"), None)
    if anim is None:
        bps = {"error": "no animdata.d2 next to the excel folder"}
    else:
        bps = _breakpoints(t, cls, rates, weapon, anim)
    return {"schema": SCHEMA, "name": data[0x12B:0x13B].rstrip(bytes(1)).decode("latin-1"), "class": cs["class"],
            "class_id": cls, "level": level, "not_counted": NOT_COUNTED, "attributes": attrs, "life": life,
            "mana": mana, "resists": resists, "rates": rates, "skills": skills, "oskills": oskills,
            "breakpoints": bps, "gear": gear, "sets": sets, "stats": _named(t, total), "notes": notes,
            # hook for #440: the mercenary's sheet (its items from the save's mercenary list) goes here
            "mercenary": None}


def load(t: Tables, d2s: str | Path) -> dict:
    p = t.dir.parent / "animdata.d2"
    return sheet(t, Path(d2s).read_bytes(), d2s, animdata(p.read_bytes()) if p.is_file() else None)


def text(sh: dict) -> str:
    def bp(k):
        b = sh["breakpoints"].get(k)
        if not b:
            return f"{k.upper()} -"
        nxt = f", next {b['next']}% ({b['next_frames']}f)" if b["next"] is not None else ", max"
        return f"{k.upper()} {b['value']}%: {b['frames']} frames at {b['current']}%{nxt}"

    a, r = sh["attributes"], sh["resists"]
    lines = [f"{sh['name']}: level {sh['level']} {sh['class']}",
             "  " + ", ".join(f"{k} {v['total']} ({v['base']}+{v['gear']})" for k, v in a.items()),
             f"  life {sh['life']['total']}, mana {sh['mana']['total']}",
             "  resists " + "; ".join(f"{d}: " + "/".join(str(r[e][d]) for e in ELEMENTS)
                                      for d in r["fire"]["uncapped"]) + " (fire/light/cold/poison)",
             "  " + ", ".join(f"{k.upper()} {v}" for k, v in sh["rates"].items())]
    if "error" in sh["breakpoints"]:
        lines.append(f"  breakpoints: {sh['breakpoints']['error']}")
    else:
        lines.append(f"  breakpoints ({sh['breakpoints']['weapon_class']}): "
                     + "; ".join(bp(k) for k in ("fcr", "fhr", "block", "ias")))
    lines.append("  skills: " + ", ".join(f"{s['name']} {s['level']} ({s['hard']}+{s['bonus']})"
                                          for s in sh["skills"] if s["hard"]))
    if sh["oskills"]:
        lines.append("  oskills: " + ", ".join(f"{s['name']} {s['level']}" for s in sh["oskills"]))
    for s in sh["sets"]:
        lines.append(f"  set {s['set']}: {s['items']}/{s['of']}" + (" (full)" if s["full"] else ""))
    for it in sh["gear"]:
        lines.append(f"  {it['slot']}: {it['name']}" + (f" [{', '.join(it['sockets'])}]" if it["sockets"] else ""))
    lines += [f"  note: {n}" for n in sh["notes"]]
    lines.append("  not counted: " + ", ".join(sh["not_counted"]))
    return "\n".join(lines)


def dumps(sh: dict) -> str:
    return json.dumps(sh, indent=1)
